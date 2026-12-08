"""O ROBÔ DO BOLETO DE REPASSE — emite no portal da CRA, registra a guia, e
deixa o pagamento para o oficial.

Ordem do oficial (29/10/2026): «as guias, configure para a automação emitir.
Posso colocar as senhas no cofre pra entrar.» O boleto de repasse do título
da CRA SÓ sai do portal (menu Retorno → «Boletos de repasse»), e nasce do
RETORNO com a ocorrência «pago», um por data de retorno e conta. O transporte
e a leitura da página moram em `cra_portal`; aqui mora o que se decide e o
que se grava.

O PROCESSO — PROTESTO_REPASSE_BOLETO_CRA (central de automação)
    Nasce DESLIGADO. A agenda de fábrica é 14:30 nos dias úteis — depois do
    retorno do dia (11:30) e da confirmação (14:10); o boleto do retorno
    costuma aparecer em «Boletos pendentes de geração» no dia útil seguinte
    ao envio (o lido em 29/10/2026: retorno enviado numa sexta, boleto com
    retorno da segunda), e a rodada diária o apanha.

    Sem «pode agir», ele ENTRA E LÊ: diz o que está pendente de geração, que
    boleto não tem guia e qual foi pago — e não clica nem grava nada. É assim
    que se confere, na primeira vez, que a leitura do portal está certa.

    A LEITURA olha os boletos gerados nos últimos `JANELA_DA_LEITURA_DIAS`
    dias (a página abre só no dia) e busca a lista dos pendentes, que o portal
    carrega por script. Sem «pode agir», cada pendente sai no relato com a
    conferência da casa feita (confere ou não, e por quê) — é a sombra: o
    que o robô faria, sem fazer.

    Com «pode agir»:
      1. para cada pendente de geração, CONFERE ANTES: os pagamentos da CRA
         daquele retorno, na casa, têm de somar exatamente o repasse que o
         portal mostra (ordem do titular de 30/11/2026). Não bateu, o portal
         diz «aguardando remessa» ou já há boleto daquele retorno: não gera, e
         avisa. Bateu: abre a tela «Gerar boleto» (só lê e confere que é a
         vista em 04/12/2026), grava a marca da geração em curso, preenche
         «Retorno» com a data do movimento e clica «OK» — uma vez. Relê a
         lista: um boleto novo daquele retorno e daquele valor confirma. Nada
         novo? A marca fica, e o robô NUNCA gera de novo sozinho aquele
         retorno: diz para conferir no portal e gerar à mão. O boleto que
         aparecer depois resolve a marca; se o boleto não saiu, o ADMIN
         destrava a marca na tela de Repasses, com o motivo
         (`destravar_marca`), e a rodada seguinte volta a poder gerar;
      2. para cada boleto «AGUARDANDO PAGAMENTO» que ainda não é guia no
         sistema: baixa o PDF, lê a linha digitável (a régua da casa,
         `despesas.ler_codigo_de_barras`), confere o valor do PDF contra o da
         lista, acha os pagamentos daquele retorno e confere a soma. Bateu: a
         guia nasce REGISTRADA, com o nosso número de identificador e o PDF
         anexado, e o boleto vai às despesas AGUARDANDO A AUTORIZAÇÃO do
         oficial — uma vez só: se já há despesa viva do boleto (a do robô, ou
         a lançada à mão, achada pelo código de barras, pela linha digitável
         ou pelo nosso número), não lança outra. Não bateu: ERRO com o motivo,
         e nada se registra. A guia REGISTRADA cujo boleto não tem despesa
         (a rodada que morreu no meio, a despesa recusada) ganha a despesa na
         rodada seguinte; sem «pode agir», vira aviso — e não conta como
         «esperando o pagamento»;
      3. para cada boleto que o portal mostra «PAGO» e é guia no sistema:
         marca a guia paga (prova: a situação no portal; o dia é o da despesa
         paga, quando há) e a concilia pelo valor do portal.

O ROBÔ NUNCA PAGA. Não importa nada do banco, e há teste que confere. O
pagamento é o clique do oficial na despesa — o mesmo de toda despesa.

AS PARADAS
    - CAPTCHA ou segundo fator: para, e a guia vira pendência «emita à mão»;
    - login recusado: para, sem tentar de novo (senha errada repetida
      bloqueia a conta);
    - cofre trancado ou sem o item: AVISO, e a rodada seguinte retoma;
    - sandbox: não entra — o portal não tem simulador;
    - página que mudou: ERRO, com o que faltou.

CADA PASSO VAI A `centrais_log` (central CRA), sem senha e sem corpo de
página; e cada gravação vai à auditoria com `agente` e `a_mando_de`.

A CENPROT FICA DESENHADA, E NÃO FEITA. `PORTAIS` é a mesa dos portais; a
liquidação da CENPROT entra quando se souber onde ela sai (o título liquidado
em 27/10/2026 o foi por TED pelo próprio portal). Só a CRA está aqui.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import cra_portal as CRA
import protesto_repasse as REP
from bd_nativo import banco
from caixa_schema import reais
from ri_schema import dias_uteis_entre

CODIGO = "PROTESTO_REPASSE_BOLETO_CRA"
OPERACAO = "PORTAL_BOLETOS_REPASSE"
AGENTE = "automação — boleto de repasse da CRA"
QUEM = "automação (boleto de repasse da CRA)"
ORIGEM_DA_DESPESA = "AUTOMACAO:CRA_REPASSE"
CATEGORIA_DA_DESPESA = "REPASSE_APRESENTANTE"
ENTIDADE_DO_ANEXO = "pt_repasse_guias"
#: Do envio do retorno à data de retorno que o boleto mostra: o lido em
#: 29/10/2026 foi de sexta a segunda (um dia útil). A janela conta DIAS
#: ÚTEIS pela tabela da casa (nacionais, carnaval, Corpus Christi e os locais
#: de `ri_feriados_locais`), com teto de dias corridos: cobre o carnaval e o
#: feriado com ponte, que os 4 dias corridos de antes recusavam (verificação
#: da 07, 07/12/2026; decisão do titular, 08/12/2026: «Sim, com a janela»).
#: A janela só escolhe quais retornos podem compor o boleto: a soma continua
#: tendo de ser exata, e a dúvida continua sendo recusa.
JANELA_DO_RETORNO_DIAS_UTEIS = 2
JANELA_DO_RETORNO_TETO_DIAS = 7
#: Quanto do passado a leitura olha, pela data de geração do boleto: cobre o
#: boleto que se paga e se concilia dias depois de gerado.
JANELA_DA_LEITURA_DIAS = 90
CHAVE_DO_ESTADO = "geracao_incerta"
#: As marcas que o ADMIN destravou pela tela (`destravar_marca`): quem, quando,
#: por quê. A rodada que já tinha a marca na memória não a devolve ao banco
#: (`_juntar_marcas`). Guarda as últimas `HISTORICO_DE_DESTRAVADAS`.
CHAVE_DAS_DESTRAVADAS = "marcas_destravadas"
HISTORICO_DE_DESTRAVADAS = 30
MOTIVO_MINIMO = 15

#: OS PORTAIS. Hoje um. Cada um diz onde fica, qual item do cofre usa e qual
#: módulo fala com ele. A CENPROT entra aqui quando se souber onde sai a
#: liquidação do título pago no cartório — e com o seu próprio módulo, porque
#: não é a mesma página.
PORTAIS: dict[str, dict[str, Any]] = {
    "CRA": {"modulo": "cra_portal", "cofre": CRA.NOME_NO_COFRE,
            "onde": "portal da CRA-MA, menu Retorno → «Boletos de repasse»",
            "url": CRA.URL_DO_PORTAL},
}

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — emitir o boleto de repasse no portal da CRA",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_repasse_portal.emitir_boletos_da_cra",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["14:30"]},
     "descricao": (
         "Entra no portal da CRA-MA com o usuário e a senha do cofre (item "
         "«cra_portal»), abre Retorno → «Boletos de repasse», gera o boleto de "
         "cada conta pendente, baixa o PDF, registra a guia e lança o boleto "
         "nas despesas para o oficial autorizar. NUNCA paga. Sem «pode agir», "
         "só entra e lê. CAPTCHA ou segundo fator: para.")},
)


class BoletoNaoConfere(ValueError):
    """O boleto não bate com o sistema — a frase diz onde."""


# ------------------------------------------------------------------ o banco


def guias_por_nosso_numero(con) -> dict[str, dict]:
    """As guias vivas, pelo nosso número que as identifica. Só LÊ.

    O identificador pode trazer mais de um nosso número (separados por
    vírgula, espaço ou ponto e vírgula): cada um aponta para a guia.
    """
    saida: dict[str, dict] = {}
    for g in banco(con).ler(
            """SELECT id, numero, ano, situacao, identificador, total_centavos
                 FROM pt_repasse_guias
                WHERE situacao <> 'CANCELADA' AND identificador IS NOT NULL"""):
        for parte in re.split(r"[,;\s]+", str(g["identificador"] or "")):
            numero = CRA.nosso_numero(parte)
            if len(numero) >= 5:
                saida[numero] = dict(g)
    return saida


def _sem_o_p(nosso: str) -> str:
    """O nosso número sem o dígito «P»: o robô já o gravou assim, e quem registra
    à mão pode não o escrever."""
    return str(nosso or "").removesuffix("P")


def guia_do_boleto(registradas: dict[str, dict], nosso: str) -> dict | None:
    """A guia do nosso número, com ou sem o «P» do dígito."""
    sem = _sem_o_p(nosso)
    return registradas.get(nosso) or registradas.get(sem) or registradas.get(sem + "P")


def candidatos_da_cra(con, *, hoje: str) -> list[dict]:
    """Os pagamentos da CRA que um boleto pode pagar. Só LÊ.

    São os da CRA com o retorno do «pago» aceito, ainda sem guia registrada:
    os pendentes e os que estão numa relação GERADA. Cada um com o dia em que
    o retorno foi aceito (`retorno_em`) — é por ele que se casa com a data de
    retorno do boleto.
    """
    feriados = REP.feriados_da_casa(con)
    linhas: dict[int, dict] = {}
    for p in REP.pendentes(con, hoje=hoje, feriados=feriados, canal="IEPTB"):
        if REP.central_do_titulo(p["origem"]) == "CRA" and p["retorno_aceito"]:
            linhas[int(p["ato_id"])] = {
                "ato_id": int(p["ato_id"]), "titulo_id": int(p["titulo_id"]),
                "numero_titulo": p["numero_titulo"], "protocolo": p["protocolo"],
                "valor_centavos": int(p["valor_centavos"]), "guia_id": None}
    for p in REP.em_guia_sem_pagamento(con, hoje=hoje):
        if (p["central"] == "CRA" and p["situacao_da_guia"] == "GERADA"
                and not p["desfeito"]):
            linhas[int(p["ato_id"])] = {
                "ato_id": int(p["ato_id"]), "titulo_id": int(p["titulo_id"]),
                "numero_titulo": p["numero_titulo"], "protocolo": p["protocolo"],
                "valor_centavos": int(p["valor_centavos"]),
                "guia_id": int(p["guia_id"])}
    if not linhas:
        return []
    for d in banco(con).ler(
            """SELECT a.id AS ato_id,
                      ret.cra_enviado_em AS enviado, ret.cra_recusado_em AS recusado,
                      rj.cra_enviado_em AS enviado_antes
                 FROM pt_atos a
                 LEFT JOIN pt_retornos ret ON ret.id = a.retorno_id
                 LEFT JOIN pt_retornos rj ON rj.id = a.cra_ja_informado_retorno_id
                WHERE a.id = ANY(%s)""", (sorted(linhas),)):
        aceito = d["enviado"] if (d["enviado"] and not d["recusado"]) else d["enviado_antes"]
        linhas[int(d["ato_id"])]["retorno_em"] = str(aceito or "")[:10] or None
    return sorted(linhas.values(), key=lambda x: x["ato_id"])


def na_janela_do_retorno(dia: date, limite: date,
                         feriados: set[date] | None = None) -> bool:
    """O retorno aceito em `dia` pode ser o do boleto com retorno em `limite`:
    no máximo `JANELA_DO_RETORNO_DIAS_UTEIS` dias úteis depois (pela tabela da
    casa) e `JANELA_DO_RETORNO_TETO_DIAS` corridos. Nunca depois do boleto."""
    if dia > limite or (limite - dia).days > JANELA_DO_RETORNO_TETO_DIAS:
        return False
    return dias_uteis_entre(dia, limite, feriados or set()) <= JANELA_DO_RETORNO_DIAS_UTEIS


def _inicio_da_janela(limite: date, feriados: set[date] | None = None) -> date:
    """O dia mais antigo que a janela aceita para o boleto de `limite`."""
    dia = limite
    while na_janela_do_retorno(dia - timedelta(days=1), limite, feriados):
        dia -= timedelta(days=1)
    return dia


def titulos_do_boleto(candidatos: list[dict], *, retorno_em: str,
                      repasse_centavos: int,
                      feriados: set[date] | None = None) -> list[dict]:
    """Os pagamentos que o boleto paga: os de um retorno aceito na janela
    (`na_janela_do_retorno`: até dois dias úteis antes da data de retorno do
    boleto, no máximo sete corridos), cuja soma é EXATAMENTE o repasse.

    Um retorno que soma o valor: é ele. Mais de um: o robô não escolhe. Nenhum
    sozinho, mas todos os da janela juntos: são eles. Nenhuma das três:
    `BoletoNaoConfere`, com o que se achou.
    """
    try:
        limite = date.fromisoformat(str(retorno_em)[:10])
    except ValueError:
        raise BoletoNaoConfere("O boleto não traz a data do retorno.") from None
    grupos: dict[str, list[dict]] = {}
    for c in candidatos:
        if not c.get("retorno_em"):
            continue
        dia = date.fromisoformat(c["retorno_em"])
        if na_janela_do_retorno(dia, limite, feriados):
            grupos.setdefault(c["retorno_em"], []).append(c)

    def soma(lista: list[dict]) -> int:
        return sum(int(x["valor_centavos"]) for x in lista)

    iguais = [g for g in grupos.values() if soma(g) == int(repasse_centavos)]
    if len(iguais) == 1:
        return iguais[0]
    if len(iguais) > 1:
        raise BoletoNaoConfere(
            f"Mais de um retorno soma R$ {reais(int(repasse_centavos))}: o robô não "
            f"escolhe — registre a guia à mão.")
    todos = [c for g in grupos.values() for c in g]
    if len(grupos) > 1 and soma(todos) == int(repasse_centavos):
        return todos
    inicio = _inicio_da_janela(limite, feriados)
    raise BoletoNaoConfere(
        f"O boleto diz R$ {reais(int(repasse_centavos))} do retorno de "
        f"{limite.strftime('%d/%m/%Y')}, e os pagamentos da CRA com retorno aceito "
        f"de {inicio.strftime('%d/%m/%Y')} a {limite.strftime('%d/%m/%Y')} somam "
        f"R$ {reais(soma(todos))} ({len(todos)} título(s)). Confira o retorno e os "
        f"pagamentos antes de registrar.")


def conferir_pendente(con, pendente: dict, *, hoje: str,
                      reservados: frozenset[int] | set[int] = frozenset()) -> list[dict]:
    """A conferência ANTES de gerar: os pagamentos da casa que o pendente
    repassa. Só LÊ. Não bate: `BoletoNaoConfere`, e o robô não gera.

    Ordem do titular (30/11/2026): gera o boleto de cada conta pendente cujo
    valor confere; as outras viram aviso. A régua é a mesma do registro
    (`titulos_do_boleto`): o retorno do pendente e o repasse que ele mostra.
    Os pagamentos `reservados` (de outra geração desta rodada ou de uma marca
    incerta) não entram: o mesmo pagamento não sustenta dois boletos.
    """
    candidatos = [c for c in candidatos_da_cra(con, hoje=hoje)
                  if int(c["ato_id"]) not in reservados]
    return titulos_do_boleto(candidatos,
                             retorno_em=pendente.get("movimento_em") or "",
                             repasse_centavos=int(pendente.get("repasse_centavos") or 0),
                             feriados=REP.feriados_da_casa(con))


def _chave_da_geracao(conta: str, movimento: str | None) -> str:
    """A marca da geração é por conta E retorno: a tela gera pela data."""
    return f"{CRA.normalizar(conta)}|{movimento or ''}"


def _dia_br(dia: str | None) -> str:
    try:
        return date.fromisoformat(str(dia)[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return "—"


def registrar_boleto(con, *, atos: list[dict], nosso_numero: str,
                     vencimento: str | None, valor_centavos: int, hoje: str,
                     agora: str, usuario: str) -> dict:
    """A guia do boleto, REGISTRADA com o nosso número. ESCREVE.

    Os pagamentos sem relação ganham uma (`gerar_guia`, só da CRA, só eles);
    os que já estão numa relação GERADA usam a dela — desde que ela tenha
    exatamente estes pagamentos. Relação misturada é recusa: ela não se emite
    como está, e quem a desfaz é gente.
    """
    ids = sorted(int(a["ato_id"]) for a in atos)
    guias = {a.get("guia_id") for a in atos}
    if guias == {None}:
        guia_id = int(REP.gerar_guia(con, hoje=hoje, agora=agora, usuario=usuario,
                                     origem="CRA", ato_ids=ids)["guia_id"])
    elif len(guias) == 1:
        guia_id = int(next(iter(guias)))
        na_guia = sorted(int(r["ato_id"]) for r in banco(con).ler(
            "SELECT ato_id FROM pt_repasses WHERE guia_id=%s AND situacao='EM_GUIA'",
            (guia_id,)))
        if na_guia != ids:
            raise BoletoNaoConfere(
                "A relação gerada para estes pagamentos tem títulos que não são "
                "deste boleto: cancele-a e o robô gera a certa na rodada seguinte.")
    else:
        raise BoletoNaoConfere(
            "Parte dos pagamentos deste boleto já está numa relação e parte não: "
            "cancele a relação e o robô gera a certa na rodada seguinte.")
    guia = REP.guia(con, guia_id)
    if int(guia["total_centavos"]) != int(valor_centavos):
        raise BoletoNaoConfere(
            f"A relação soma R$ {reais(int(guia['total_centavos']))} e o boleto "
            f"R$ {reais(int(valor_centavos))}.")
    REP.registrar_guia(con, guia_id, identificador=nosso_numero,
                       vencimento=vencimento, agora=agora, usuario=usuario)
    return {"guia_id": guia_id, "numero": guia["numero"], "ano": guia["ano"],
            "titulos": len(ids), "total_centavos": int(guia["total_centavos"])}


def anexos(con, guia_id: int) -> list[dict]:
    """Os PDFs de boleto anexados à guia, para a ficha dela. Só LÊ."""
    return banco(con).ler(
        "SELECT * FROM attachments WHERE entity_type = %s AND entity_id = %s "
        "ORDER BY id", (ENTIDADE_DO_ANEXO, int(guia_id)))


def anexar_pdf(con, guia_id: int, conteudo: bytes, *, pasta: Path,
               nosso_numero: str, agora: str) -> int:
    """O PDF do boleto, anexado à guia. ESCREVE (arquivo e `attachments`).

    O arquivo se chama pelo sha256 — nunca por nome que veio de fora.
    """
    sha = hashlib.sha256(conteudo).hexdigest()
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"{sha}.pdf"
    if not destino.exists():
        destino.write_bytes(conteudo)
    bd = banco(con)
    ja = bd.um("SELECT id FROM attachments WHERE entity_type=%s AND entity_id=%s "
               "AND sha256=%s", (ENTIDADE_DO_ANEXO, int(guia_id), sha))
    if ja:
        return int(ja["id"])
    return int(bd.escrever(
        "INSERT INTO attachments(entity_type, entity_id, original_name, stored_name, "
        "stored_path, sha256, size_bytes, description, uploaded_by, uploaded_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (ENTIDADE_DO_ANEXO, int(guia_id),
         f"boleto_repasse_cra_{CRA.nosso_numero(nosso_numero)}.pdf", destino.name,
         str(destino), sha, len(conteudo),
         "Boleto de repasse da CRA-MA, baixado do portal pelo robô", None,
         agora))[0]["id"])


def _despesa_do_boleto(con, nosso_numero: str) -> dict | None:
    bd = banco(con)
    if not bd.tem_tabela("dp_despesas"):
        return None
    return bd.um("SELECT id, situacao, paga_em FROM dp_despesas WHERE origem=%s "
                 "AND chave_origem IN (%s, %s, %s) ORDER BY id LIMIT 1",
                 (ORIGEM_DA_DESPESA, f"CRA:{nosso_numero}",
                  f"CRA:{_sem_o_p(nosso_numero)}", f"CRA:{_sem_o_p(nosso_numero)}P"))


def despesa_viva_do_boleto(con, nosso_numero: str, *, barras: str | None = None,
                           linha: str | None = None) -> dict | None:
    """A despesa não cancelada deste boleto, de quem quer que a tenha lançado.
    Só LÊ.

    A do robô (pela chave) ou a lançada à mão: pelo código de barras, pela
    linha digitável ou pelo nosso número no número do documento — a régua dos
    robôs do Portal do Selo e do FIC. Sem ela, o boleto gerado e lançado à mão
    (como o aviso manda) ganhava uma segunda despesa na rodada seguinte
    (verificação da 07, 07/12/2026, achado A1).
    """
    bd = banco(con)
    if not bd.tem_tabela("dp_despesas"):
        return None
    nossos = sorted({nosso_numero, _sem_o_p(nosso_numero), _sem_o_p(nosso_numero) + "P"})
    condicoes = ["(origem = %s AND chave_origem = ANY(%s))", "documento_numero = ANY(%s)"]
    parametros: list[Any] = [ORIGEM_DA_DESPESA, [f"CRA:{n}" for n in nossos], nossos]
    if barras:
        condicoes.append("codigo_barras = %s")
        parametros.append(barras)
    if linha:
        condicoes.append("codigo = %s")
        parametros.append(linha)
    return bd.um(f"SELECT id, situacao, valor, origem, paga_em FROM dp_despesas "
                 f"WHERE situacao <> 'CANCELADA' AND ({' OR '.join(condicoes)}) "
                 f"ORDER BY id LIMIT 1", parametros)


def _despesa_com_o_dia(con, nosso_numero: str) -> dict | None:
    """A despesa que diz o dia do pagamento: a do robô (em qualquer situação,
    como sempre) ou, sem ela, a lançada à mão que já tem `paga_em`. Só LÊ.

    Sem esta, a guia registrada à mão cuja despesa à mão já está paga pedia
    «informe o dia» — e o dia estava lá (revisão das correções da 07, 08/12/2026).
    """
    despesa = _despesa_do_boleto(con, nosso_numero)
    if despesa:
        return despesa
    viva = despesa_viva_do_boleto(con, nosso_numero)
    return viva if viva and viva.get("paga_em") else None


def conciliar_pelo_portal(con, guia: dict, boleto: dict, *, hoje: str, agora: str,
                          usuario: str) -> dict:
    """O boleto que o portal mostra pago: a guia paga e conciliada. ESCREVE.

    A prova é a situação no portal (`prova="PORTAL"`). O dia do pagamento é o
    da despesa paga, quando o banco já o disse; senão, o dia em que o robô viu
    — e o comprovante diz qual dos dois.
    """
    nosso = boleto["nosso_numero"]
    situacao = boleto.get("situacao") or "PAGO"
    if guia["situacao"] == "REGISTRADA":
        despesa = _despesa_com_o_dia(con, nosso)
        paga_em, de_onde = hoje, "dia em que o robô viu"
        if despesa and despesa.get("paga_em"):
            dia = str(despesa["paga_em"])[:10]
            ficha = REP.guia(con, int(guia["id"]))
            if dia >= str(ficha["dia"])[:10]:
                paga_em, de_onde = dia, f"dia do pagamento da despesa {despesa['id']}"
        REP.pagar_guia(con, int(guia["id"]), paga_em=paga_em, prova="PORTAL",
                       comprovante=(f"{situacao} — nosso número {nosso}, lido no "
                                    f"portal da CRA-MA em {agora[:16]} ({de_onde})"),
                       agora=agora, usuario=usuario)
    REP.conciliar_guia(con, int(guia["id"]),
                       valor_confirmado=reais(int(boleto["valor_centavos"] or 0)),
                       referencia=f"portal da CRA-MA: {situacao}, nosso número {nosso}",
                       agora=agora, usuario=usuario)
    return {"guia_id": int(guia["id"]), "numero": guia["numero"], "ano": guia["ano"]}


# ------------------------------------------------------------------ a rodada


def _credencial(contexto) -> dict:
    """O usuário e a senha do portal, do cofre da automação. Só no despachante."""
    import automacao_cofre as COFRE
    return COFRE.ler(CRA.NOME_NO_COFRE,
                     caminho=COFRE.caminho_do_cofre(getattr(contexto, "pasta_dados", None)),
                     quem="despachante", processo=CODIGO)


def _log(db, evento: str, mensagem: str, *, nivel: str = "INFO",
         detalhe: Any = None) -> None:
    """Um passo em `centrais_log`. Log que falha não derruba a rodada."""
    try:
        import centrais_log as CLOG
        with db.transaction() as con:
            CLOG.registrar(con, "CRA", OPERACAO, evento, nivel=nivel,
                           ambiente="PRODUCAO", mensagem=mensagem, detalhe=detalhe)
    except Exception:  # noqa: BLE001 — o relato da rodada continua dizendo
        pass


def _auditar(contexto, acao: str, tabela: str, ident: int, detalhes: dict) -> None:
    """A gravação do robô em `audit_logs`, fora de transação, identificada."""
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    processo = getattr(contexto, "processo", None) or {}
    mandante = (str(processo.get("alterado_por") or processo.get("criado_por") or "").strip()
                or IDR.PELO_RESPONSAVEL)
    log(None, "automação", acao, tabela, int(ident), {**detalhes, "processo": CODIGO},
        agente=AGENTE, a_mando_de=mandante)


def _onde_o_processo(processo: dict) -> tuple[str, Any]:
    """A linha do processo que roda: pelo `id` do contexto; sem ele, pelo código."""
    pid = processo.get("id")
    return ("id=%s", int(pid)) if pid else ("codigo=%s", CODIGO)


def _estado_no_banco(con, processo: dict, *, prender: bool = False) -> dict | None:
    """O `estado` do processo como está no banco (None sem a linha)."""
    bd = banco(con)
    if not bd.tem_tabela("au_processos"):
        return None
    onde, chave = _onde_o_processo(processo)
    linha = bd.um(f"SELECT estado FROM au_processos WHERE {onde}"
                  + (" FOR UPDATE" if prender else ""), (chave,))
    if not linha:
        return None
    bruto = linha.get("estado")
    if isinstance(bruto, dict):
        return dict(bruto)
    try:
        lido = json.loads(bruto or "{}")
    except (TypeError, ValueError):
        lido = {}
    return lido if isinstance(lido, dict) else {}


def _destravadas(estado: dict | None) -> set[tuple[str, str]]:
    """(chave, desde) de cada marca que o ADMIN destravou."""
    lista = (estado or {}).get(CHAVE_DAS_DESTRAVADAS) or []
    return {(str(d.get("chave")), str(d.get("desde"))) for d in lista
            if isinstance(d, dict)}


def _juntar_marcas(do_banco: dict | None, incertas: dict, resolvidas: set[str]) -> dict:
    """As marcas do banco que esta rodada não resolveu, mais as desta rodada.

    A marca que o ADMIN destravou enquanto esta rodada a tinha na memória não
    volta: ela se reconhece pela chave E pelo instante em que nasceu, e uma
    marca nova da mesma data (outro `desde`) continua valendo.
    """
    marcas = {k: v for k, v in dict((do_banco or {}).get(CHAVE_DO_ESTADO) or {}).items()
              if k not in resolvidas}
    fora = _destravadas(do_banco)
    marcas.update({k: v for k, v in incertas.items()
                   if (k, str(v.get("desde"))) not in fora})
    return marcas


def _gravar_estado(db, processo: dict, incertas: dict, resolvidas: set[str], *,
                   nova: str | None = None) -> dict | None:
    """As marcas da geração, JUNTADAS às do banco, com a linha do processo presa
    (`FOR UPDATE`): a marca de outra rodada não some debaixo desta.

    Com `nova` — a marca gravada ANTES do «OK» —, se o banco já tem marca de
    OUTRA rodada para a mesma data, nada se grava e a resposta é None: o robô
    não clica. Só acontece se o despachante falhar (rodada órfã); a trava é
    do robô, e não só dele (verificação da 07, 07/12/2026, achado M3).
    Devolve as marcas como ficaram.
    """
    with db.transaction() as con:
        atual = _estado_no_banco(con, processo, prender=True)
        if atual is None:
            return dict(incertas)
        marcas = _juntar_marcas(atual, {k: v for k, v in incertas.items() if k != nova},
                                resolvidas)
        if nova is not None:
            dia = incertas[nova].get("movimento")
            if nova in marcas or any(m.get("movimento") == dia for m in marcas.values()):
                return None
            marcas[nova] = incertas[nova]
        atual[CHAVE_DO_ESTADO] = marcas
        onde, chave = _onde_o_processo(processo)
        banco(con).escrever(f"UPDATE au_processos SET estado=%s WHERE {onde}",
                            (json.dumps(atual, ensure_ascii=False), chave))
        return marcas


# ------------------------------------------------- destravar a marca (B2)


class MarcaError(ValueError):
    """O destravar recusado, com a frase para a tela."""


def marcas_da_geracao(con) -> list[dict]:
    """As gerações que não se confirmaram e travam a data. Só LÊ.

    É o que a tela de Repasses mostra ao ADMIN, com o botão de destravar
    (verificação da 07, 07/12/2026, achado B2; ordem do titular, 08/12/2026:
    «Destravar a marca»).
    """
    estado = _estado_no_banco(con, {"codigo": CODIGO}) or {}
    saida = []
    for chave, m in dict(estado.get(CHAVE_DO_ESTADO) or {}).items():
        m = m if isinstance(m, dict) else {}
        saida.append({"chave": chave,
                      "conta": m.get("conta") or ("" if "|" in chave else chave),
                      "movimento": m.get("movimento"),
                      "movimento_br": _dia_br(m.get("movimento")),
                      "desde": str(m.get("desde") or "")[:16],
                      "repasse_centavos": int(m.get("repasse_centavos") or 0),
                      "titulos": len(m.get("titulos") or [])})
    return sorted(saida, key=lambda m: (m["desde"], m["chave"]))


def destravar_marca(con, chave: str, *, motivo: str, conferi: bool,
                    usuario: str | None, agora: str) -> dict:
    """Tira a marca de uma geração não confirmada. ESCREVE.

    DESTRAVAR É PARA O ROBÔ CLICAR DE NOVO. Com a marca fora, a rodada seguinte
    volta a poder gerar o boleto daquela data, com as conferências de sempre
    (pendente na lista, nenhum boleto daquele retorno na lista, valor igual ao
    recebido). Se o primeiro «OK» gerou o boleto e ele não aparece na lista —
    ou aparece com outra data de retorno —, sai um SEGUNDO boleto do mesmo
    repasse. Por isso quem destrava marca que conferiu no portal que não há
    boleto deste retorno (`conferi`), além de escrever o motivo
    (verificação da 07 do #752, 08/12/2026, achado M1).

    Recusa:
      - sem a conferência, ou com motivo de menos de `MOTIVO_MINIMO` letras;
      - com rodada do robô em curso: ela pode estar no meio do «OK»;
      - com a marca mais nova que o prazo de uma rodada mais a folga: a rodada
        que a gravou pode estar viva, órfã do corredor, prestes a clicar
        (achado M2 da mesma verificação).
    A linha do processo fica presa (`FOR UPDATE`), como na gravação da marca.
    """
    if not conferi:
        raise MarcaError("Marque que conferiu no portal da CRA que não há boleto deste "
                         "retorno. Se houver, não destrave: destravar faz o robô gerar "
                         "outro boleto do mesmo repasse.")
    razao = " ".join(str(motivo or "").split())
    if sum(ch.isalpha() for ch in razao) < MOTIVO_MINIMO:
        raise MarcaError("Escreva o motivo: o que você conferiu no portal da CRA "
                         "(por exemplo, que o boleto daquele retorno não saiu).")
    bd = banco(con)
    if not bd.tem_tabela("au_processos"):
        raise MarcaError("A central de automação não está instalada nesta casa.")
    linha = bd.um("SELECT id, estado, timeout_s, max_tentativas FROM au_processos "
                  "WHERE codigo=%s FOR UPDATE", (CODIGO,))
    if not linha:
        raise MarcaError("O robô do boleto da CRA não está cadastrado na automação.")
    if bd.tem_tabela("au_execucoes") and bd.um(
            "SELECT id FROM au_execucoes WHERE processo_id=%s AND situacao='RODANDO'",
            (int(linha["id"]),)):
        raise MarcaError("O robô está rodando agora. Espere a rodada terminar e "
                         "confira a tela de novo antes de destravar.")
    estado = _estado_no_banco(con, {"id": linha["id"]}) or {}
    marcas = dict(estado.get(CHAVE_DO_ESTADO) or {})
    if chave not in marcas:
        raise MarcaError("Esta marca já não existe: a rodada a resolveu ou alguém "
                         "já a destravou. Recarregue a tela.")
    marca = marcas[chave] if isinstance(marcas[chave], dict) else {}
    liberada = _liberada_em(marca, linha)
    if liberada and _instante(agora) and _instante(agora) < liberada:
        raise MarcaError(
            f"A marca é de há pouco ({str(marca.get('desde'))[11:16]}): a rodada que a "
            f"gravou pode ainda estar clicando. Espere até {liberada:%H:%M}, confira o "
            f"portal e só então destrave.")
    marcas.pop(chave)
    registro = {"chave": chave, "desde": str(marca.get("desde")),
                "movimento": marca.get("movimento"), "conta": marca.get("conta"),
                "repasse_centavos": int(marca.get("repasse_centavos") or 0),
                "em": agora, "por": usuario, "motivo": razao[:500]}
    historico = [d for d in (estado.get(CHAVE_DAS_DESTRAVADAS) or [])
                 if isinstance(d, dict)]
    estado[CHAVE_DO_ESTADO] = marcas
    estado[CHAVE_DAS_DESTRAVADAS] = (historico + [registro])[-HISTORICO_DE_DESTRAVADAS:]
    bd.escrever("UPDATE au_processos SET estado=%s WHERE id=%s",
                (json.dumps(estado, ensure_ascii=False), int(linha["id"])))
    return {"processo_id": int(linha["id"]), "chave": chave,
            "movimento": marca.get("movimento"),
            "rotulo": (f"do retorno de {_dia_br(marca.get('movimento'))}"
                       if marca.get("movimento") else f"da conta {marca.get('conta') or chave}"),
            "desde": registro["desde"], "motivo": registro["motivo"]}


def _instante(texto: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto)[:19])
    except ValueError:
        return None


def _liberada_em(marca: dict, processo: dict) -> datetime | None:
    """A partir de quando a marca se destrava: o `desde` mais o prazo de uma
    rodada inteira e a folga do corredor. Marca sem `desde` legível: já."""
    desde = _instante(marca.get("desde"))
    if desde is None:
        return None
    import automacao as AU
    return desde + timedelta(seconds=AU.prazo_total_s(processo) + AU.FOLGA_DO_PRAZO_S)


def destravadas_recentes(con, limite: int = 5) -> list[dict]:
    """As últimas marcas destravadas, da mais nova à mais velha. Só LÊ."""
    estado = _estado_no_banco(con, {"codigo": CODIGO}) or {}
    lista = [d for d in (estado.get(CHAVE_DAS_DESTRAVADAS) or []) if isinstance(d, dict)]
    return [{"retorno": _dia_br(d.get("movimento")) if d.get("movimento") else "—",
             "conta": d.get("conta") or "", "em": str(d.get("em") or "")[:16],
             "por": d.get("por") or "", "motivo": d.get("motivo") or ""}
            for d in reversed(lista[-int(limite):])]


def _pasta_dos_arquivos(contexto) -> Path:
    leitor = getattr(contexto, "setting", None)
    raiz = (leitor("archive_root", "") if callable(leitor)
            else contexto.db.get_setting("archive_root", "")) or ""
    base = Path(str(raiz).strip()).expanduser() if str(raiz).strip() else \
        Path(getattr(contexto, "pasta_dados", ".")) / "arquivos"
    return base


def _vencimento(lido: dict, boleto: dict) -> str | None:
    opcoes = list(lido.get("vencimentos") or [])
    if lido.get("vencimento_impresso") in opcoes:
        return lido["vencimento_impresso"]
    if len(opcoes) == 1:
        return opcoes[0]
    depois = [v for v in opcoes if v >= (boleto.get("geracao_em") or "")]
    return depois[0] if depois else None


def _conferir_pdf(boleto: dict, lido: dict) -> None:
    """O PDF contra a lista do portal. Divergiu: `BoletoNaoConfere`."""
    valor = boleto.get("valor_centavos")
    repasse = boleto.get("repasse_centavos")
    taxa = boleto.get("taxa_centavos") or 0
    if valor is None or repasse is None:
        raise BoletoNaoConfere("A lista do portal não traz o valor e o repasse do boleto.")
    if taxa:
        raise BoletoNaoConfere(
            f"O boleto tem taxa de R$ {reais(int(taxa))}: a regra entre repasse, taxa "
            f"e valor não está medida — registre à mão.")
    if int(valor) != int(repasse):
        raise BoletoNaoConfere(f"O valor do boleto (R$ {reais(int(valor))}) não é o "
                               f"repasse (R$ {reais(int(repasse))}).")
    if lido["valor_centavos"] != int(valor):
        raise BoletoNaoConfere(
            f"A linha digitável do PDF diz R$ {reais(int(lido['valor_centavos'] or 0))} "
            f"e a lista do portal R$ {reais(int(valor))}.")
    if lido.get("valor_impresso_centavos") not in (None, int(valor)):
        raise BoletoNaoConfere("O valor impresso no PDF não é o da linha digitável.")
    nosso, do_pdf = boleto["nosso_numero"], lido.get("nosso_numero") or ""
    if do_pdf and not (nosso in do_pdf or do_pdf in nosso):
        raise BoletoNaoConfere(f"O PDF traz o nosso número {do_pdf} e a lista {nosso}.")


def _baixar_e_conferir(nav, boleto: dict) -> tuple[Any, dict]:
    """Baixa o PDF do boleto e o confere contra a lista. Só LÊ."""
    link = CRA.link_do_pdf(boleto)
    if not link:
        raise BoletoNaoConfere("Não achei o link do PDF na linha do boleto.")
    pdf = nav.abrir(link)
    if not pdf.e_pdf:
        raise BoletoNaoConfere("O link do boleto não devolveu um PDF.")
    lido = CRA.ler_boleto_pdf(pdf.corpo)
    _conferir_pdf(boleto, lido)
    return pdf, lido


def _lancar_despesa(contexto, *, nosso: str, lido: dict, pdf_corpo: bytes,
                    guia: str, total_centavos: int, valor_centavos: int,
                    vencimento: str | None) -> dict:
    """O boleto nas despesas, para o oficial autorizar — uma vez só. ESCREVE.

    Já há despesa viva deste boleto (do robô ou lançada à mão): não lança
    outra (`despesa_existente`); com valor diferente, avisa. A do robô que o
    oficial CANCELOU não volta: o cadastro é idempotente pela chave e
    devolveria o id cancelado como se lançasse. A soma da guia tem de bater
    com o boleto. A busca, a conferência e o cadastro vão na mesma transação.
    Devolve `despesa_id`, `despesa_existente` e/ou `despesa_erro` (a frase
    para o relato). Não levanta: o «OK» da geração pode já ter ido, e o
    relato tem de sair.
    """
    import despesas as DP
    try:
        with contexto.db.transaction() as con:
            existente = despesa_viva_do_boleto(con, nosso, barras=lido.get("barras"),
                                               linha=lido.get("linha_digitavel"))
            if existente:
                saida: dict[str, Any] = {"despesa_existente": int(existente["id"])}
                if int(existente.get("valor") or 0) != int(valor_centavos):
                    saida["despesa_erro"] = (
                        f"já há a despesa {existente['id']} para este boleto, de "
                        f"R$ {reais(int(existente.get('valor') or 0))}, e o boleto é de "
                        f"R$ {reais(int(valor_centavos))} — confira antes de autorizar")
                return saida
            do_robo = _despesa_do_boleto(con, nosso)
            if do_robo and do_robo.get("situacao") == "CANCELADA":
                return {"despesa_erro": (
                    f"a despesa {do_robo['id']} que o robô lançou para este boleto foi "
                    f"cancelada; o robô não a lança de novo — se o boleto é para pagar, "
                    f"lance à mão")}
            if int(total_centavos) != int(valor_centavos):
                return {"despesa_erro": (
                    f"a guia {guia} soma R$ {reais(int(total_centavos))} e o boleto é de "
                    f"R$ {reais(int(valor_centavos))}; a despesa não foi lançada — "
                    f"confira e lance à mão")}
            despesa_id = DP.cadastrar(
                con, agora=contexto.agora, por=QUEM, origem=ORIGEM_DA_DESPESA,
                chave_origem=f"CRA:{nosso}",
                beneficiario_nome=lido.get("beneficiario") or "IEPTB-MA (CRA-MA)",
                beneficiario_documento="", valor_centavos=int(valor_centavos),
                vencimento=vencimento, forma=DP.BOLETO, codigo=lido["linha_digitavel"],
                descricao=(f"Repasse ao apresentante dos títulos pagos — boleto da "
                           f"CRA-MA, guia {guia}, nosso número {nosso}"),
                categoria=CATEGORIA_DA_DESPESA,
                documento_especie="Boleto de repasse (CRA-MA)", documento_numero=nosso,
                valor_esperado_centavos=int(total_centavos),
                anexo=(f"boleto_repasse_cra_{nosso}.pdf", pdf_corpo),
                pasta_anexos=_pasta_dos_arquivos(contexto) / "despesas")
    except (DP.DespesaError, ValueError) as erro:
        return {"despesa_erro": f"a despesa não foi lançada: {erro} — lance à mão"}
    except Exception as erro:  # noqa: BLE001 — depois do «OK», o relato tem de sair
        return {"despesa_erro": (f"a despesa não foi lançada (falha inesperada: "
                                 f"{type(erro).__name__}: {str(erro)[:200]}) — lance à mão")}
    _auditar(contexto, "DESPESA_CADASTRADA_PELO_ROBO", "dp_despesas", despesa_id,
             {"nosso_numero": nosso, "guia": guia})
    return {"despesa_id": int(despesa_id)}


def _registrar_um(contexto, nav, boleto: dict, *, hoje: str, agora: str) -> dict:
    """Baixa, lê, confere e registra um boleto. Devolve o que fez."""
    nosso = boleto["nosso_numero"]
    pdf, lido = _baixar_e_conferir(nav, boleto)
    _log(contexto.db, "PDF_LIDO", f"nosso número {nosso}: linha digitável conferida",
         detalhe={"valor": reais(int(lido["valor_centavos"]))})
    retorno_em = boleto.get("retorno_em") or boleto.get("geracao_em")
    vencimento = _vencimento(lido, boleto)
    with contexto.db.transaction() as con:
        atos = titulos_do_boleto(candidatos_da_cra(con, hoje=hoje),
                                 retorno_em=retorno_em,
                                 repasse_centavos=int(boleto["repasse_centavos"]),
                                 feriados=REP.feriados_da_casa(con))
        g = registrar_boleto(con, atos=atos, nosso_numero=nosso, vencimento=vencimento,
                             valor_centavos=int(boleto["valor_centavos"]), hoje=hoje,
                             agora=agora, usuario=QUEM)
        anexar_pdf(con, g["guia_id"], pdf.corpo,
                   pasta=_pasta_dos_arquivos(contexto) / "protesto" / "repasses",
                   nosso_numero=nosso, agora=agora)
    _auditar(contexto, "PROTESTO_REPASSE_BOLETO_REGISTRADO", "pt_repasse_guias",
             g["guia_id"], {"numero": g["numero"], "ano": g["ano"], "nosso_numero": nosso,
                            "titulos": g["titulos"], "total_centavos": g["total_centavos"]})
    _log(contexto.db, "GUIA_REGISTRADA",
         f"guia {g['numero']}/{g['ano']}: nosso número {nosso}, {g['titulos']} título(s)")
    feito = {"acao": "registrou a guia do boleto", "guia": f"{g['numero']}/{g['ano']}",
             "nosso_numero": nosso, "titulos": g["titulos"],
             "total": reais(g["total_centavos"]), "vencimento": vencimento}
    feito.update(_lancar_despesa(contexto, nosso=nosso, lido=lido, pdf_corpo=pdf.corpo,
                                 guia=feito["guia"], total_centavos=g["total_centavos"],
                                 valor_centavos=int(boleto["valor_centavos"]),
                                 vencimento=vencimento))
    return feito


def _despesa_da_guia(contexto, nav, boleto: dict, guia: dict) -> dict:
    """A guia já REGISTRADA cujo boleto não tem despesa viva: baixa o PDF de
    novo, confere e lança — sem duplicar (`_lancar_despesa`). É o caso da
    rodada que morreu entre gravar a guia e gravar a despesa, ou da despesa
    recusada (verificação da 07, 07/12/2026, achado A2)."""
    nosso = boleto["nosso_numero"]
    pdf, lido = _baixar_e_conferir(nav, boleto)
    return _lancar_despesa(contexto, nosso=nosso, lido=lido, pdf_corpo=pdf.corpo,
                           guia=f"{guia['numero']}/{guia['ano']}",
                           total_centavos=int(guia.get("total_centavos") or 0),
                           valor_centavos=int(boleto["valor_centavos"]),
                           vencimento=_vencimento(lido, boleto))


def _resultado(situacao: str, relato: str, achados=(), acoes=(), **extra) -> dict:
    return {"situacao": situacao, "relato": relato[:3500], "achados": list(achados),
            "acoes": list(acoes), **extra}


def _ler_o_portal(nav, inicio, *, ate: date) -> tuple:
    """A página dos boletos, na janela da leitura, e o quadro dela. Só lê."""
    pagina = CRA.abrir_boletos_de_repasse(
        nav, inicio, desde=ate - timedelta(days=JANELA_DA_LEITURA_DIAS), ate=ate)
    return pagina, CRA.ler_quadro(nav, pagina)


def emitir_boletos_da_cra(contexto) -> dict:
    """O processo PROTESTO_REPASSE_BOLETO_CRA. Ver o docstring do módulo."""
    import centrais_trava_sandbox as TRAVA
    agora_dt: datetime = contexto.agora
    hoje = agora_dt.date().isoformat()
    agora = agora_dt.isoformat(timespec="seconds")
    processo = getattr(contexto, "processo", None) or {}
    pode_agir = bool(processo.get("pode_agir"))
    if TRAVA.e_sandbox():
        return _resultado("AVISO", "No sandbox o robô não entra no portal da CRA: o "
                                   "portal não tem simulador. Nada foi feito.")
    try:
        cred = _credencial(contexto)
    except Exception as erro:  # noqa: BLE001 — cofre trancado, sem o item, canal fora
        if getattr(erro, "cofre_trancado", False):
            return _resultado("AVISO", "O cofre da automação está trancado: o robô não "
                                       "tem a senha do portal da CRA. Destranque o cofre "
                                       "(Automação → Cofre); a rodada seguinte retoma.")
        return _resultado("AVISO", f"Sem a credencial do portal da CRA ({erro}). "
                                   f"Cadastre em Automação → Cofre o item "
                                   f"«{CRA.NOME_NO_COFRE}», do tipo usuário e senha, com "
                                   f"os campos «usuario» e «senha».")
    nav = getattr(contexto, "navegador", None) or CRA.Navegador()
    try:
        inicio = CRA.entrar(nav, cred.get("usuario", ""), cred.get("senha", ""))
        cred = {}
        _log(contexto.db, "ENTROU", "sessão aberta no portal da CRA")
        pagina, quadro = _ler_o_portal(nav, inicio, ate=agora_dt.date())
    except CRA.DesafioNoLogin as erro:
        _log(contexto.db, "DESAFIO_NO_LOGIN", str(erro), nivel="AVISO")
        return _resultado("AVISO", f"{erro} Os boletos de repasse ficam para emitir à "
                                   f"mão no portal.",
                          [{"tipo": "EMITA_A_MAO", "motivo": str(erro)}])
    except CRA.LoginRecusado as erro:
        _log(contexto.db, "LOGIN_RECUSADO", str(erro), nivel="AVISO")
        return _resultado("AVISO", str(erro), [{"tipo": "EMITA_A_MAO", "motivo": str(erro)}])
    except CRA.MensagemPorLer as erro:
        _log(contexto.db, "MENSAGEM_POR_LER", str(erro), nivel="AVISO")
        return _resultado("AVISO", str(erro), [{"tipo": "MENSAGEM_POR_LER",
                                                "motivo": str(erro)}])
    except CRA.PortalError as erro:
        _log(contexto.db, "PORTAL_NAO_RESPONDEU", str(erro), nivel="ERRO")
        return _resultado("ERRO", f"O robô não chegou aos boletos de repasse: {erro}",
                          erro=str(erro)[:500])
    finally:
        cred = {}
    _log(contexto.db, "LEU_BOLETOS",
         f"{len(quadro[CRA.BOLETOS])} boleto(s), {len(quadro[CRA.PENDENTES])} "
         f"pendente(s) de geração, {len(quadro[CRA.EXCLUIDOS])} excluído(s)")

    acoes: list[dict] = []
    achados: list[dict] = []
    erros: list[str] = []
    avisos: list[str] = []
    estado = dict(processo.get("estado") or {})
    incertas: dict[str, dict] = dict(estado.get(CHAVE_DO_ESTADO) or {})
    resolvidas: set[str] = set()

    # A TELA GERA PELA DATA, e não pela conta: o boleto novo, o boleto do
    # retorno e a marca se acham pela data, em qualquer conta. O nome da conta
    # pode vir escrito de um jeito na lista dos pendentes e de outro na tabela
    # (verificação da 07, 07/12/2026, achado B1). Só a marca antiga (antes de
    # 04/12/2026, por conta) ainda se resolve pela conta.
    def boletos() -> list[dict]:
        return [b for b in quadro[CRA.BOLETOS] if b["nosso_numero"]]

    def boletos_da_conta(conta: str) -> list[dict]:
        alvo = CRA.normalizar(conta)
        return [b for b in boletos() if CRA.normalizar(b.get("conta")) == alvo]

    def todos_os_nossos() -> set[str]:
        return {_sem_o_p(b["nosso_numero"]) for b in boletos()}

    def do_retorno(movimento: str | None) -> list[dict]:
        return [b for b in boletos() if movimento and b.get("retorno_em") == movimento]

    def datas_pendentes() -> set[str]:
        return {p.get("movimento_em") for p in quadro[CRA.PENDENTES] if p.get("movimento_em")}

    # 1. A MARCA DA GERAÇÃO INCERTA SE RESOLVE QUANDO O BOLETO APARECE: um boleto
    # novo daquele retorno, ou um boleto novo da conta com o retorno já fora da
    # lista dos pendentes (o portal o consumiu). A marca antiga (antes de
    # 04/12/2026) é só por conta.
    for chave, marca in list(incertas.items()):
        conta = marca.get("conta") or chave
        antes = {_sem_o_p(n) for n in marca.get("nossos_antes") or []}
        dia = marca.get("movimento")
        if "|" in chave:
            novos = [b for b in boletos() if _sem_o_p(b["nosso_numero"]) not in antes]
            resolvida = any(b.get("retorno_em") == dia for b in novos) or (
                bool(novos) and dia not in datas_pendentes())
        else:
            resolvida = bool([b for b in boletos_da_conta(conta)
                              if _sem_o_p(b["nosso_numero"]) not in antes])
        if resolvida:
            incertas.pop(chave)
            resolvidas.add(chave)
            _log(contexto.db, "GERACAO_CONFIRMADA", f"{chave}: o boleto apareceu")

    # 2. GERAR — a tela gera pela DATA do retorno, e só ela. Por isso a trava é
    # por data: retorno com marca, retorno em mais de uma conta ou geração que
    # não se confirmou param a geração daquela data (e, a última, a rodada).
    # Só gera se o valor bate com o que a casa recebeu, uma vez, com a marca
    # gravada antes do «OK».
    datas_travadas = {m.get("movimento") for m in incertas.values() if m.get("movimento")}
    contas_travadas = {CRA.normalizar(k) for k in incertas if "|" not in k}
    reservados = {int(a) for m in incertas.values() for a in (m.get("titulos") or [])}
    por_data: dict[str, int] = {}
    for p in quadro[CRA.PENDENTES]:
        if p.get("movimento_em"):
            por_data[p["movimento_em"]] = por_data.get(p["movimento_em"], 0) + 1
    with contexto.db.connect() as con:
        ja_guias = guias_por_nosso_numero(con)
    sem_guia = [b["nosso_numero"] for b in quadro[CRA.BOLETOS]
                if b["nosso_numero"] and CRA.em_aberto(b)
                and not guia_do_boleto(ja_guias, b["nosso_numero"])]
    gerou_nesta_rodada = False
    for pendente in list(quadro[CRA.PENDENTES]):
        conta = pendente.get("conta") or ""
        movimento = pendente.get("movimento_em")
        repasse = int(pendente.get("repasse_centavos") or 0)
        chave = _chave_da_geracao(conta, movimento)
        rotulo = f"conta {conta}, retorno de {_dia_br(movimento)}, R$ {reais(repasse)}"
        marca = next((m for m in incertas.values()
                      if movimento and m.get("movimento") == movimento), None) or \
            incertas.get(conta)
        if marca or (movimento and movimento in datas_travadas) or \
                CRA.normalizar(conta) in contas_travadas:
            desde = (marca or {}).get("desde") or "—"
            avisos.append(
                f"A geração do boleto do retorno de {_dia_br(movimento)} ({rotulo}) em "
                f"{desde[:16]} não se confirmou: o robô não gera de novo sozinho. Confira "
                f"no portal e, se não saiu, gere à mão — o robô registra o boleto na "
                f"rodada seguinte.")
            achados.append({"tipo": "GERACAO_INCERTA", "conta": conta,
                            "movimento": movimento, "desde": desde})
            continue
        if gerou_nesta_rodada and chave not in {
                _chave_da_geracao(p.get("conta") or "", p.get("movimento_em"))
                for p in quadro[CRA.PENDENTES]}:
            continue  # a lista relida depois da geração já não o traz
        motivo = None
        atos: list[dict] = []
        if movimento:
            try:
                with contexto.db.connect() as con:
                    atos = conferir_pendente(con, pendente, hoje=hoje,
                                             reservados=reservados)
            except BoletoNaoConfere as erro:
                motivo = str(erro)
        else:
            motivo = "A lista do portal não traz a data do retorno deste pendente."
        if not pode_agir:
            achados.append({"tipo": "PENDENTE_DE_GERACAO", "conta": conta,
                            "movimento": movimento, "repasse": reais(repasse),
                            "confere": motivo is None,
                            **({"motivo": motivo[:300]} if motivo
                               else {"titulos": len(atos)})})
            continue
        recusa = None
        if pendente.get("origem") != CRA.DA_LISTA:
            recusa = ("EMITA_A_MAO", "veio da tabela da página, e não da lista que o "
                      "portal carrega: o robô só gera o que conhece. Gere à mão.")
        elif pendente.get("aguarda_remessa"):
            recusa = ("AGUARDA_REMESSA", "o portal diz «aguardando remessa»: o robô não "
                      "gera. Confira no portal.")
        elif por_data.get(movimento or "", 0) > 1:
            recusa = ("RETORNO_EM_MAIS_DE_UM_PENDENTE",
                      "há mais de um pendente com esta data de retorno, e a tela gera "
                      "pela data: o robô não sabe se sairia um boleto ou todos. Gere à "
                      "mão.")
        elif motivo:
            recusa = ("VALOR_NAO_CONFERE",
                      f"o valor não confere com o que a casa recebeu. {motivo}")
        elif do_retorno(movimento):
            recusa = ("JA_HA_BOLETO_DO_RETORNO",
                      "já há boleto deste retorno na lista, e o portal ainda o dá como "
                      "pendente: o robô não gera outro. Confira no portal.")
        elif sem_guia:
            recusa = ("BOLETO_SEM_GUIA_ANTES",
                      f"há boleto em aberto ainda sem guia ({', '.join(sem_guia)}): o "
                      f"robô o registra primeiro e só gera na rodada seguinte.")
        if recusa:
            # A data de um pendente recusado não precisa de trava própria: outro
            # pendente com a mesma data já é recusa (`por_data`).
            avisos.append(f"Não gerei o boleto ({rotulo}): {recusa[1]}")
            achados.append({"tipo": recusa[0], "conta": conta, "movimento": movimento,
                            "repasse": reais(repasse), "motivo": recusa[1][:300]})
            _log(contexto.db, "GERACAO_RECUSADA", f"{rotulo}: {recusa[1]}", nivel="AVISO")
            continue
        antes = todos_os_nossos()
        ids = [int(a["ato_id"]) for a in atos]
        incertas[chave] = {"desde": agora, "conta": conta, "movimento": movimento,
                           "repasse_centavos": repasse, "nossos_antes": sorted(antes),
                           "titulos": ids}
        gravadas = _gravar_estado(contexto.db, processo, incertas, resolvidas, nova=chave)
        if gravadas is None:
            incertas.pop(chave)
            avisos.append(f"Não gerei o boleto ({rotulo}): outra rodada já marcou a "
                          f"geração deste retorno. O robô não clica de novo; confira no "
                          f"portal.")
            achados.append({"tipo": "GERACAO_INCERTA", "conta": conta,
                            "movimento": movimento, "desde": "outra rodada"})
            _log(contexto.db, "GERACAO_DE_OUTRA_RODADA", rotulo, nivel="AVISO")
            break
        incertas = estado[CHAVE_DO_ESTADO] = gravadas
        # COM A MARCA GRAVADA, O PORTAL SE RELÊ ANTES DO «OK»: outra rodada pode
        # ter clicado e confirmado (e tirado a marca dela) entre a leitura desta
        # e a marca. Se a data saiu dos pendentes, se já há boleto do retorno ou
        # se a lista mudou, esta rodada não clica (revisão das correções da 07,
        # 08/12/2026). A tela se abre da lista relida.
        mudou = None
        try:
            pagina, quadro = _ler_o_portal(nav, inicio, ate=agora_dt.date())
            if movimento not in datas_pendentes() or do_retorno(movimento) or \
                    todos_os_nossos() != antes:
                mudou = ("o portal mudou entre a leitura e o clique (o retorno saiu dos "
                         "pendentes ou a lista de boletos mudou): outra rodada ou alguém "
                         "no portal pode ter gerado. O robô não clica; confira no portal.")
            else:
                tela = CRA.abrir_tela_de_geracao(nav, pagina)
        except CRA.PortalError as erro:
            mudou = f"{erro} Nada foi enviado ao portal."
        if mudou:
            # Não houve clique: a marca sai.
            incertas.pop(chave, None)
            resolvidas.add(chave)
            incertas = estado[CHAVE_DO_ESTADO] = (
                _gravar_estado(contexto.db, processo, incertas, resolvidas) or {})
            erros.append(f"Não gerei o boleto ({rotulo}): {mudou}")
            achados.append({"tipo": "EMITA_A_MAO", "conta": conta, "movimento": movimento,
                            "repasse": reais(repasse), "motivo": mudou[:300]})
            _log(contexto.db, "TELA_DE_GERACAO_RECUSADA", mudou, nivel="ERRO")
            break
        reservados |= set(ids) | {int(a) for m in incertas.values()
                                  for a in (m.get("titulos") or [])}
        datas_travadas |= {m.get("movimento") for m in incertas.values()
                           if m.get("movimento")}
        # O clique vai à lista do que o robô fez ANTES de sair: se a resposta
        # não vier, a página da rodada não diz «Nada: esta rodada só leu»
        # (verificação da 07, 07/12/2026, achado M2).
        clique = {"acao": "clicou «OK» em «Gerar boleto» (não confirmado)",
                  "conta": conta, "movimento": movimento, "repasse": reais(repasse)}
        acoes.append(clique)
        try:
            resposta = CRA.enviar_geracao(nav, tela, retorno=date.fromisoformat(movimento))
            _log(contexto.db, "GERAR_BOLETO", f"{rotulo}: «OK» enviado")
            voltou = CRA.tela_de_geracao_voltou(resposta)
            pagina, quadro = _ler_o_portal(nav, inicio, ate=agora_dt.date())
        except CRA.PortalError as erro:
            erros.append(f"Ao gerar o boleto ({rotulo}): {erro} A marca fica — o robô não "
                         f"gera de novo sozinho.")
            _log(contexto.db, "GERAR_BOLETO_FALHOU", str(erro), nivel="ERRO")
            break
        gerou_nesta_rodada = True
        novos = [b for b in boletos() if _sem_o_p(b["nosso_numero"]) not in antes]
        certo = [b for b in novos if b.get("retorno_em") == movimento
                 and b.get("valor_centavos") == repasse]
        if len(novos) == 1 and certo:
            incertas.pop(chave)
            resolvidas.add(chave)
            acoes[acoes.index(clique)] = {
                "acao": "gerou o boleto no portal", "conta": conta,
                "movimento": movimento, "nosso_numero": novos[0]["nosso_numero"]}
            _log(contexto.db, "GERACAO_CONFIRMADA", f"{rotulo}: boleto novo na lista")
        elif novos:
            # O boleto saiu, mas não é o pedido. A marca só sai se o retorno deixou
            # a lista dos pendentes; senão ela fica e trava a data — quem confere é
            # gente. E a rodada para aqui.
            if movimento not in datas_pendentes():
                incertas.pop(chave)
                resolvidas.add(chave)
            erros.append(
                f"Gerei o boleto ({rotulo}) e a lista trouxe {len(novos)} boleto(s) novo(s) "
                f"que não batem com o pedido: "
                f"{', '.join(b['nosso_numero'] for b in novos)}. Confira no portal antes "
                f"de pagar; o robô não gera mais nada nesta rodada.")
            _log(contexto.db, "GERACAO_DIVERGENTE",
                 f"{rotulo}: {', '.join(b['nosso_numero'] for b in novos)}", nivel="ERRO")
            incertas = estado[CHAVE_DO_ESTADO] = (
                _gravar_estado(contexto.db, processo, incertas, resolvidas) or {})
            break
        else:
            nota = (" O portal devolveu a tela «Gerar boleto»: recusou a data ou pede mais "
                    "um passo." if voltou else "")
            avisos.append(f"Cliquei em «OK» para gerar o boleto ({rotulo}) e ele não "
                          f"apareceu na lista: o robô não gera de novo sozinho nem gera "
                          f"outro nesta rodada. Confira no portal.{nota}")
            _log(contexto.db, "GERACAO_NAO_CONFIRMADA", rotulo + nota, nivel="AVISO")
            break
        incertas = estado[CHAVE_DO_ESTADO] = (
            _gravar_estado(contexto.db, processo, incertas, resolvidas) or {})

    # 3. REGISTRAR o boleto em aberto que ainda não é guia.
    with contexto.db.connect() as con:
        registradas = guias_por_nosso_numero(con)
    esperando_pagamento = 0
    for boleto in quadro[CRA.BOLETOS]:
        nosso = boleto["nosso_numero"]
        if not nosso or not CRA.em_aberto(boleto):
            continue
        guia = guia_do_boleto(registradas, nosso)
        if guia:
            rotulo_guia = f"{guia['numero']}/{guia['ano']}"
            if guia["situacao"] == "REGISTRADA":
                with contexto.db.connect() as con:
                    tem_despesa = despesa_viva_do_boleto(con, nosso)
                por_que = ""
                if not tem_despesa and pode_agir:
                    try:
                        lancou = _despesa_da_guia(contexto, nav, boleto, guia)
                    except (BoletoNaoConfere, CRA.PortalError) as erro:
                        lancou = {"despesa_erro": f"{erro} — lance à mão"}
                    except Exception as erro:  # noqa: BLE001 — o relato tem de sair
                        lancou = {"despesa_erro": (
                            f"falha inesperada ({type(erro).__name__}: "
                            f"{str(erro)[:200]}) — lance à mão")}
                    if lancou.get("despesa_erro"):
                        por_que = f" Ao lançar: {lancou['despesa_erro']}."
                    if lancou.get("despesa_id"):
                        acoes.append({"acao": "lançou a despesa da guia", "guia": rotulo_guia,
                                      "nosso_numero": nosso,
                                      "despesa_id": lancou["despesa_id"]})
                        _log(contexto.db, "DESPESA_DA_GUIA",
                             f"guia {rotulo_guia}: despesa {lancou['despesa_id']} lançada")
                    tem_despesa = (lancou.get("despesa_id") or lancou.get("despesa_existente")) \
                        and not lancou.get("despesa_erro")
                    if lancou.get("despesa_existente") and lancou.get("despesa_erro"):
                        avisos.append(f"Boleto {nosso}: {lancou['despesa_erro']}.")
                        achados.append({"tipo": "DESPESA_DIFERENTE", "nosso_numero": nosso,
                                        "guia": rotulo_guia})
                        continue
                if not tem_despesa:
                    # A guia está registrada e o boleto não tem despesa: ninguém
                    # o paga se ninguém disser. Não conta como «esperando o
                    # pagamento» — a frase de lá diria que a despesa existe.
                    avisos.append(
                        f"A guia {rotulo_guia} (boleto {nosso}) está registrada e não "
                        f"achei a despesa do boleto (nem a do robô, nem uma lançada à mão "
                        f"com o nosso número no documento): lance-a à mão em Despesas, ou "
                        f"confira se foi lançada sem o nosso número.{por_que}")
                    achados.append({"tipo": "GUIA_SEM_DESPESA", "nosso_numero": nosso,
                                    "guia": rotulo_guia})
                    continue
            esperando_pagamento += 1
            continue
        if not pode_agir:
            achados.append({"tipo": "BOLETO_SEM_GUIA", "nosso_numero": nosso,
                            "conta": boleto.get("conta"), "retorno": boleto.get("retorno_em"),
                            "valor": reais(int(boleto.get("valor_centavos") or 0))})
            continue
        try:
            feito = _registrar_um(contexto, nav, boleto, hoje=hoje, agora=agora)
        except (BoletoNaoConfere, CRA.PortalError, REP.RepasseError) as erro:
            erros.append(f"Boleto {nosso}: {erro} O boleto NÃO foi registrado.")
            achados.append({"tipo": "BOLETO_NAO_CONFERE", "nosso_numero": nosso,
                            "motivo": str(erro)[:300]})
            _log(contexto.db, "BOLETO_NAO_CONFERE", f"nosso número {nosso}: {erro}",
                 nivel="ERRO")
            continue
        except Exception as erro:  # noqa: BLE001 — o «OK» pode ter ido; o relato sai
            erros.append(f"Boleto {nosso}: falha inesperada ao registrar "
                         f"({type(erro).__name__}: {str(erro)[:200]}). Confira em "
                         f"Repasses se a guia ficou registrada.")
            achados.append({"tipo": "BOLETO_NAO_REGISTRADO", "nosso_numero": nosso,
                            "motivo": f"{type(erro).__name__}: {str(erro)[:250]}"})
            _log(contexto.db, "BOLETO_FALHA_INESPERADA", f"nosso número {nosso}: {erro!r}",
                 nivel="ERRO")
            continue
        acoes.append(feito)
        if feito.get("despesa_erro"):
            avisos.append(f"Boleto {nosso}: {feito['despesa_erro']}.")
            achados.append({"tipo": ("DESPESA_DIFERENTE" if feito.get("despesa_existente")
                                     else "GUIA_SEM_DESPESA"),
                            "nosso_numero": nosso, "guia": feito["guia"]})
        else:
            esperando_pagamento += 1

    # 4. CONCILIAR o boleto que o portal mostra pago.
    for boleto in quadro[CRA.BOLETOS]:
        nosso = boleto["nosso_numero"]
        if not nosso or not CRA.pago(boleto):
            continue
        guia = guia_do_boleto(registradas, nosso)
        if not guia:
            avisos.append(f"O boleto {nosso} está pago no portal e não é guia no sistema: "
                          f"confira os títulos dele e registre a guia à mão.")
            achados.append({"tipo": "PAGO_SEM_GUIA", "nosso_numero": nosso})
            continue
        if guia["situacao"] not in ("REGISTRADA", "PAGA"):
            continue
        if not pode_agir:
            achados.append({"tipo": "PAGO_A_CONCILIAR", "nosso_numero": nosso,
                            "guia": f"{guia['numero']}/{guia['ano']}"})
            continue
        try:
            with contexto.db.transaction() as con:
                if guia["situacao"] == "REGISTRADA" and not _despesa_com_o_dia(con, nosso):
                    # Registrada à mão, sem a despesa do robô nem despesa paga à
                    # mão: o portal diz que pagou e não diz o dia, e é pelo dia que
                    # se mede o prazo do repasse.
                    avisos.append(
                        f"O boleto {nosso} está pago no portal e a guia "
                        f"{guia['numero']}/{guia['ano']} foi registrada à mão: informe o "
                        f"dia do pagamento na guia.")
                    achados.append({"tipo": "PAGO_SEM_DIA", "nosso_numero": nosso,
                                    "guia": f"{guia['numero']}/{guia['ano']}"})
                    continue
                r = conciliar_pelo_portal(con, guia, boleto, hoje=hoje, agora=agora,
                                          usuario=QUEM)
        except (REP.RepasseError, ValueError) as erro:
            erros.append(f"Guia {guia['numero']}/{guia['ano']} (boleto {nosso}): {erro}")
            _log(contexto.db, "CONCILIACAO_FALHOU", f"nosso número {nosso}: {erro}",
                 nivel="ERRO")
            continue
        _auditar(contexto, "PROTESTO_REPASSE_GUIA_CONCILIADA_PELO_ROBO",
                 "pt_repasse_guias", r["guia_id"], {"nosso_numero": nosso})
        _log(contexto.db, "GUIA_CONCILIADA", f"guia {r['numero']}/{r['ano']}: {nosso}")
        acoes.append({"acao": "conciliou a guia pelo portal",
                      "guia": f"{r['numero']}/{r['ano']}", "nosso_numero": nosso})

    if esperando_pagamento:
        avisos.append(f"{esperando_pagamento} boleto(s) de repasse esperando o pagamento: "
                      f"a despesa de cada um está em Despesas, para a sua autorização.")
    partes = []
    if acoes:
        partes.append("Feito: " + "; ".join(
            f"{a['acao']} {a.get('guia') or ''} {a.get('nosso_numero') or ''}".strip()
            for a in acoes) + ".")
    if not pode_agir and achados:
        partes.append("«pode agir» está desligado: o robô entrou, leu e não clicou nem "
                      "gravou nada.")
    partes += erros + avisos
    if not partes:
        partes.append("Nenhum boleto de repasse pendente no portal da CRA.")
    situacao = "ERRO" if erros else ("AVISO" if (avisos or achados) else "OK")
    # O estado que o corredor grava no fim é o do banco JUNTADO ao desta
    # rodada: a marca que outra rodada gravou no meio não some (M3).
    with contexto.db.connect() as con:
        no_banco = _estado_no_banco(con, processo)
    if no_banco is not None:
        incertas = _juntar_marcas(no_banco, incertas, resolvidas)
        # O histórico do destravar é da tela, e não da rodada: vale o do banco.
        if no_banco.get(CHAVE_DAS_DESTRAVADAS):
            estado[CHAVE_DAS_DESTRAVADAS] = no_banco[CHAVE_DAS_DESTRAVADAS]
    if incertas or CHAVE_DO_ESTADO in estado:
        estado[CHAVE_DO_ESTADO] = incertas
    grava = CHAVE_DO_ESTADO in estado or CHAVE_DAS_DESTRAVADAS in estado
    return _resultado(situacao, " ".join(partes), achados, acoes,
                      estado=estado if grava else None,
                      erro=(erros[0][:500] if erros else None))


# A MESA DOS PORTAIS GUARDA A FUNÇÃO DE CADA UM. O catálogo da automação chama
# a da CRA pelo nome (`CATALOGO`); a da CENPROT entra aqui quando existir.
PORTAIS["CRA"]["emitir"] = emitir_boletos_da_cra
