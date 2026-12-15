"""O ROBÔ DA ALTERAÇÃO DO ACERVO NO SIRC — só o CPF averbado do nascimento, e DESLIGADO.

POR QUE EXISTE (T075-C, decisões D4 a D7 do titular de 14/12/2026)
    A averbação de CPF lavrada aqui sobre um nascimento que já subiu na nossa
    carga vai ao SIRC como «Alteração» do registro, um assento por vez, pela
    tela do ADMIN (`sirc_alteracao_acervo`). São uns 2 por dia útil, e todos
    iguais: o arquivo da carga levou o CPF «ignorado», e a alteração leva o
    número. Este processo manda SÓ esses, sozinho — e para em qualquer dúvida.

NÃO HÁ SEGUNDO CAMINHO DE ENVIO
    A preparação, a comparação com o `.mrc` guardado, a linha INCERTO em
    `ge_envios` ANTES da chamada, a chamada, o `ler_desfecho` e a trava são os
    da tela (`sirc_alteracao_acervo.preparar` e `.enviar`). A régua deste robô
    (`por_que_nao_vai`) faz o papel das caixas que o ADMIN marca: `enviar` a
    aplica de novo ao registro refeito no clique (`enviar(conferir=)`), e o que
    ela recusar não sai. A linha do robô é linha da tela (mesma origem), com o
    robô como quem registrou: o INCERTO dele bloqueia o assento e se resolve no
    mesmo botão da tela.

O QUE PODE IR SOZINHO (D4) — todas as condições
    - NASCIMENTO, com TODOS os atos pendentes de CPF, e o bloco só com atos de
      CPF (ato antigo no bloco é outra coisa que vai ao SIRC);
    - a inclusão é nossa, por arquivo da carga, e o `.mrc` guardado daquele
      lote existe e abre;
    - a ÚNICA diferença de dado entre a ficha de hoje e o arquivo é o par do
      CPF do registrado: o número entra (`PORQUE_CPF_AVERBADO`) e o marcador de
      CPF ignorado sai (`PORQUE_MARCA_DO_CPF`). Além dele, só o que a tela
      deixa passar sem caixa e não é dado: o bloco do ato e a marca do nome
      especial (#770) em `false` — a carga de 04/12 subiu sem ela, e o SIRC
      aceitou aqueles nomes como não especiais. A marca em `true`, e qualquer
      outra coisa, fica na tela;
    - o número que vai é o do teor da averbação (dígito conferido);
    - o assento não está barrado pelo T075-B (matrícula mudada depois do
      envio), não tem tentativa anterior pela API (tela ou robô), nada retido,
      nada recusado, achado CRÍTICO aberto nem «CPF a conferir»;
    - passadas 2 horas da lavratura do ato (D6), para a escrevente corrigir o
      teor se precisar.
    O resto fica na tela, com o ADMIN, e o motivo aparece na lista da tela.

«CPF JÁ FOI NA INCLUSÃO» (D5)
    O assento da lista do gestor (`gestor_conferencia.alteracoes_de_cpf_ja_na_
    inclusao`) nunca vai por aqui e nunca é fechado por aqui: a tela o lista,
    e quem dá a baixa é o ADMIN, pela dispensa que já existe em «Envios às
    Centrais», com o motivo e a auditoria.

AS TRAVAS (as do robô das inclusões, `sirc_envio_auto`)
    1. o processo LIGADO na central (nasce desligado);
    2. «pode agir» (nasce sem; só o ADMIN dá, com auditoria);
    3. o `modo`: nasce «PILOTO», que só manda os assentos escritos em
       `piloto_ids` (nasce vazio). «GERAL» é decisão do titular;
    4. nenhuma rodada PAROU antes.
    Sem as três primeiras, só mede: diz quantos iriam e por que os outros não.

RODADA (D7)
    Às 11:00 e às 16:00 dos dias úteis (desencontrado das 10:30 e 15:30 das
    inclusões), no máximo 3 por rodada, e pelo menos 60 s entre dois envios ao
    SIRC de QUALQUER um — a tela, este e o das inclusões —, contados pelo banco
    (`sirc_intervalo`).

UMA TENTATIVA POR ATO
    A marca `SIRC_ALTERACAO_AUTO_TENTATIVA` vai à auditoria antes; a linha
    INCERTO vai a `ge_envios` antes da chamada (é `enviar` que grava). Quem tem
    tentativa não é mandado de novo sozinho, dê no que der: o INCERTO, o
    RECUSADO e o «não consta» são com o ADMIN, na tela. A exceção é a recusa
    ANTES da linha INCERTO (nada saiu): ela desfaz a marca.

QUANDO PARA
    Qualquer desfecho que não é ACEITO acaba a rodada. INCERTO (resposta que
    não se lê, rede que caiu), RECUSADO, sem credencial ou erro no meio: as
    rodadas seguintes também não mandam, até o ADMIN desligar e ligar o «pode
    agir». A recusa antes de sair (a régua mudou entre a triagem e o clique,
    outra diferença além do CPF) só acaba esta rodada.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from typing import Any

import automacao_schema as SCH
import centrais_cred as CRED
import gestor_conferencia as GC
import identidade_do_robo as IDR
import sirc_alteracao_acervo as ALTA
import sirc_envio_auto as INCLUSAO
import sirc_intervalo as SINT
import sirc_remessa as SIRC
from bd_nativo import banco

CODIGO = "RCPN_SIRC_ALTERACAO"
TENTATIVA, RESULTADO = "SIRC_ALTERACAO_AUTO_TENTATIVA", "SIRC_ALTERACAO_AUTO_RESULTADO"
ENTIDADE = "rc_assentos"
PILOTO, GERAL = "PILOTO", "GERAL"
AGENTE = "robô da alteração do acervo no SIRC"
#: D7: no máximo 3 por rodada. D6: ao menos 2 horas depois da lavratura.
LIMITE_POR_RODADA = 3
CARENCIA_HORAS = 2
#: O desfecho de quem não saiu: a régua recusou antes da linha INCERTO.
NAO_VAI = "NAO_VAI"
ERRO = "ERRO"

CATALOGO = ({
    "codigo": CODIGO,
    "nome": "SIRC — alteração do acervo: CPF averbado do nascimento (nasce desligado)",
    "descricao": "ESTE ENVIA ao SIRC, com «pode agir»: só a alteração do nascimento cuja única "
                 "diferença para o arquivo guardado da carga é o CPF averbado (o número entra, o "
                 "marcador de ignorado sai), pelo mesmo caminho da tela da alteração. Até 3 por "
                 "rodada, uma tentativa por ato, 2 h depois da lavratura. Nasce no modo PILOTO, "
                 "que só manda os assentos escritos em `piloto_ids`. Para em qualquer dúvida. "
                 "O «CPF já foi na inclusão» só se lista, para a baixa do ADMIN.",
    "setor": "RCPN", "funcao": "sirc_alteracao_auto.rodar",
    "robo_oficial": "CARGAS_RCPN",
    "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["11:00", "16:00"]},
    "timeout_s": 900,
    "parametros": {"modo": PILOTO, "piloto_ids": [], "limite_por_rodada": LIMITE_POR_RODADA,
                   "carencia_horas": CARENCIA_HORAS},
},)

# Os motivos de quem não vai sozinho, na ordem em que se conferem. Só o motivo
# vai para a rodada (com os ids); o detalhe fica na tela do ADMIN.
FORA_D5 = "CPF já foi na inclusão: lista para a baixa do ADMIN (D5)"
FORA_NAO_NASCIMENTO = "não é nascimento (casamento e óbito seguem na tela)"
FORA_NAO_SO_CPF = "há ato pendente que não é de CPF"
FORA_JA_TENTADO = "já teve a tentativa automática"
FORA_CRITICO = "achado crítico aberto no gestor"
FORA_CARENCIA = "dentro da carência da lavratura"
FORA_MATRICULA_MUDADA = "a matrícula mudou depois do envio (T075-B)"
FORA_TENTATIVA_DA_API = "já houve envio pela API (tela ou robô): o reenvio é pela tela"
FORA_SEM_INCLUSAO = "sem inclusão nossa por arquivo da carga"
FORA_RECUSA = "a tela recusa"
FORA_RETIDO = "retida na montagem"
FORA_SEM_ARQUIVO = "sem o arquivo da carga guardado (ou ele não abre)"
FORA_ARQUIVO = "o arquivo guardado não confere"
FORA_BLOCO = "o bloco leva ato que não é de CPF"
FORA_COMPARACAO = "a comparação recusa (campo a mais, a menos ou valor diferente)"
FORA_CPF_NO_ARQUIVO = "o CPF já estava no arquivo da inclusão"
FORA_OUTRA_DIFERENCA = "outra diferença além do par do CPF"
FORA_CPF_DO_TEOR = "o CPF que vai não é o do teor do ato"
FORA_CPF_A_CONFERIR = "CPF a conferir"
FORA_NAO_PODE = "a tela não deixa enviar"

#: O par do CPF averbado do registrado: o ÚNICO a confirmar que o robô aceita.
PAR_DO_CPF = frozenset({("cpf", ALTA.PORQUE_CPF_AVERBADO),
                        ("cpfIgnorado", ALTA.PORQUE_MARCA_DO_CPF)})


def _numero(valor: Any, padrao: int, menor: int, maior: int) -> int:
    try:
        return max(menor, min(maior, int(valor)))
    except (TypeError, ValueError):
        return padrao


def _auditar(db, acao: str, assento_id: int, detalhes: dict, agora: datetime) -> None:
    with db.transaction() as con:
        IDR.registrar(con, ts=agora.isoformat(timespec="seconds"),
                      user_id=None, username="robo-alteracao-sirc", action=acao,
                      entity_type=ENTIDADE, entity_id=int(assento_id),
                      details=json.dumps(detalhes, ensure_ascii=False, default=str),
                      agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def ja_tentados(con) -> set[int]:
    """Os assentos com tentativa deste robô que não se desfez (a recusa antes de
    sair desfaz). Só lê."""
    contagem: dict[int, int] = {}
    for r in banco(con).ler(
            "SELECT action, entity_id, details FROM audit_logs "
            "WHERE action IN (%s, %s) AND entity_type = %s", (TENTATIVA, RESULTADO, ENTIDADE)):
        ident = int(r["entity_id"] or 0)
        if r["action"] == TENTATIVA:
            contagem[ident] = contagem.get(ident, 0) + 1
        elif '"desfaz": true' in str(r["details"] or ""):
            contagem[ident] = contagem.get(ident, 0) - 1
    return {i for i, n in contagem.items() if n > 0}


def tentativas_sem_desfecho(con, desde: str) -> list[int]:
    """Os assentos com TENTATIVA deste robô sem o RESULTADO dela, a partir de
    `desde` (a última mudança do processo na central). É a marca de uma rodada
    que caiu no meio — morta pelo tempo, a máquina desligada, o banco fora
    depois do INCERTO —, e então o `parado` não chegou a ser gravado. Só lê."""
    contagem: dict[int, int] = {}
    for r in banco(con).ler(
            "SELECT action, entity_id FROM audit_logs "
            "WHERE action IN (%s, %s) AND entity_type = %s AND ts > %s",
            (TENTATIVA, RESULTADO, ENTIDADE, str(desde or ""))):
        ident = int(r["entity_id"] or 0)
        contagem[ident] = contagem.get(ident, 0) + (1 if r["action"] == TENTATIVA else -1)
    return sorted(i for i, n in contagem.items() if n > 0)


#: O achado do gestor preso a UM ato (`MARCADOR:rc_atos:<ato>`, o modelo não
#: preenchido no teor). As chaves `SIRC:rc_atos:<assento>:<data>` levam o
#: assento e a data depois, e por isso não casam aqui.
_ACHADO_DO_ATO = re.compile(r":rc_atos:(\d+)$")


def atos_com_achado_critico(con) -> set[int]:
    """Os atos com achado CRITICO aberto do gestor. O filtro das inclusões
    (`sirc_envio_auto._com_achado_critico`) só lê o achado do assento; o da
    averbação de CPF com marcador de modelo no teor fica no ato. Só lê."""
    bd = banco(con)
    if not bd.tem_tabela("ge_achados"):
        return set()
    saida = set()
    for r in bd.ler("SELECT chave FROM ge_achados WHERE resolvido_em IS NULL "
                    "AND gravidade = 'CRITICO'"):
        achado = _ACHADO_DO_ATO.search(str(r["chave"] or ""))
        if achado:
            saida.add(int(achado.group(1)))
    return saida


def _assentos_das_chaves(chaves) -> set[int]:
    """`SIRC:rc_atos:<assento>:<data>` → os ids dos assentos."""
    saida = set()
    for c in chaves or ():
        partes = str(c).split(":")
        if len(partes) >= 3 and partes[2].isdigit():
            saida.add(int(partes[2]))
    return saida


def _quando(texto: Any) -> datetime | None:
    bruto = str(texto or "").strip().replace(" ", "T")
    try:
        return datetime.fromisoformat(bruto[:19] if "T" in bruto else bruto[:10])
    except ValueError:
        return None


def lavrado_em(con, atos: list[dict]) -> datetime | None:
    """A lavratura mais nova dos atos: o registro no sistema (`criado_em`) ou a
    data do ato, a que vier depois. None se alguma não se lê. Só lê."""
    ids = [int(a["id"]) for a in atos if a.get("id") is not None]
    if not ids:
        return None
    marcas = ",".join(["%s"] * len(ids))
    datas = []
    for r in banco(con).ler(
            f"SELECT criado_em, data_ato FROM rc_atos WHERE id IN ({marcas})", tuple(ids)):
        for valor in (r["criado_em"], r["data_ato"]):
            d = _quando(valor)
            if d is None:
                return None
            datas.append(d)
    return max(datas) if datas else None


# ------------------------------------------------ a régua (D4)


def por_que_nao_vai(p: dict) -> tuple[str, str]:
    """(motivo, detalhe) de a alteração preparada (`sirc_alteracao_acervo.
    preparar`, sem upload) NÃO ir sozinha; ("", "") quando vai. Só calcula.

    É a régua D4 inteira sobre o registro que vai, e por isso `enviar` a aplica
    de novo no clique (`conferir`)."""
    a = p.get("assento")
    if a is None:
        return FORA_RECUSA, "o assento não existe"
    if p.get("especie") != "NASCIMENTO":
        return FORA_NAO_NASCIMENTO, ""
    pendentes = p.get("pendentes") or []
    if not pendentes or not all(ALTA.eh_ato_de_cpf(x) for x in pendentes):
        return FORA_NAO_SO_CPF, ""
    if p.get("matricula_mudada"):
        return FORA_MATRICULA_MUDADA, ALTA.MATRICULA_MUDADA
    if p.get("tentativas"):
        ultima = p["tentativas"][-1]
        return FORA_TENTATIVA_DA_API, (f"{ALTA.estado(ultima)} em "
                                       f"{ALTA._texto(ultima.get('registrado_em'))[:16]}")
    if not p.get("inclusao"):
        return FORA_SEM_INCLUSAO, "; ".join(p.get("recusas") or [])[:300]
    if p.get("recusas"):
        return FORA_RECUSA, "; ".join(p["recusas"])[:300]
    if p.get("retidos"):
        return FORA_RETIDO, "; ".join(p["retidos"])[:300]
    if p.get("mrc_de_onde") != "guardado":
        return FORA_SEM_ARQUIVO, ""
    comparacao = p.get("comparacao")
    if p.get("erro_do_mrc") or comparacao is None:
        return FORA_ARQUIVO, ALTA._texto(p.get("erro_do_mrc"))[:300]
    if not all(ALTA.eh_ato_de_cpf(x) for x in p.get("atos") or []):
        return FORA_BLOCO, ""
    if comparacao["recusas"]:
        return FORA_COMPARACAO, "; ".join(
            f"«{x['campo']}»: {x['porque']}" for x in comparacao["recusas"][:5])
    if not comparacao["a_confirmar"]:
        return FORA_CPF_NO_ARQUIVO, ""
    pares = [(x["campo"], x["porque"]) for x in comparacao["a_confirmar"]]
    outras = [x for x in comparacao["permitidas"] if not _permitida_sem_dado(x)]
    if len(pares) != len(PAR_DO_CPF) or set(pares) != PAR_DO_CPF or outras:
        return FORA_OUTRA_DIFERENCA, "; ".join(
            f"«{x['campo']}»: {x['porque']}" for x in
            [x for x in comparacao["a_confirmar"] if (x["campo"], x["porque"]) not in PAR_DO_CPF]
            + outras)[:300]
    cpf = (p.get("cpf_do_ato") or {}).get("REGISTRADO") or {}
    vai = next((x["alteracao"] for x in comparacao["a_confirmar"] if x["campo"] == "cpf"), "")
    if (cpf.get("problema") or not cpf.get("numero")
            or ALTA._so_digitos(vai).zfill(11) != cpf["numero"].zfill(11)):
        return FORA_CPF_DO_TEOR, ALTA._texto(cpf.get("problema"))
    if not p.get("pode_enviar"):
        return FORA_NAO_PODE, ""
    return "", ""


def _permitida_sem_dado(item: dict) -> bool:
    """A diferença que a tela deixa passar sem caixa e que não é dado: o bloco
    do ato, e a marca do nome especial (#770) em `false`. Só calcula."""
    if ALTA._do_bloco_de_ato(item["campo"]):
        return True
    return (item["campo"].split("/")[-1] in ALTA._ESPECIAIS
            and ALTA._texto(item.get("alteracao")).lower() == "false"
            and item.get("inclusao") is None)


def _regua_no_clique(p: dict) -> str:
    """A régua D4 para `enviar(conferir=)`: o motivo, ou "" para seguir."""
    motivo, detalhe = por_que_nao_vai(p)
    return f"{motivo} ({detalhe})" if motivo and detalhe else motivo


def candidatos(con, *, agora: datetime, cns: str, carencia_h: int = CARENCIA_HORAS) -> dict:
    """Quem o robô mandaria e por que os outros não vão. Só lê.

    `{"prontos": [{assento_id, titulo, desde, referencia, tokens}…], "fora":
    {motivo: [assento_id…]}, "detalhes": {assento_id: texto}, "titulos":
    {assento_id: titulo}, "d5": [chave…]}`. Os prontos vêm na ordem do envio: o
    ato pendente mais antigo primeiro. O que se lê de todos (as referências já
    enviadas, as inclusões, a lista D5) se lê uma vez só."""
    itens = sorted(ALTA.pendentes(con), key=lambda x: (x["desde"], x["assento_id"]))
    chaves_d5 = GC.alteracoes_de_cpf_ja_na_inclusao(con)
    ja_lidos = {"d5": _assentos_das_chaves(chaves_d5),
                "criticos": INCLUSAO._com_achado_critico(con),
                "atos_criticos": atos_com_achado_critico(con),
                "tentados": ja_tentados(con),
                "inclusoes": GC._inclusoes_no_sirc(con),
                "enviados": (GC._referencias_enviadas(con, ALTA.CENTRAL)
                             if banco(con).tem_tabela("ge_envios") else set())}
    ate = agora - timedelta(hours=carencia_h)
    prontos: list[dict] = []
    fora: dict[str, list[int]] = {}
    detalhes: dict[int, str] = {}
    for x in itens:
        aid = int(x["assento_id"])
        motivo, detalhe, p = _triagem(con, aid, ja_lidos, ate=ate, cns=cns)
        if motivo:
            fora.setdefault(motivo, []).append(aid)
            if detalhe:
                detalhes[aid] = detalhe
            continue
        prontos.append({"assento_id": aid, "titulo": x["titulo"], "desde": x["desde"],
                        "referencia": p["referencia"],
                        "tokens": [c["token"] for c in p["comparacao"]["a_confirmar"]]})
    return {"prontos": prontos, "fora": fora, "detalhes": detalhes,
            "titulos": {int(x["assento_id"]): x["titulo"] for x in itens}, "d5": chaves_d5}


def _triagem(con, aid: int, ja_lidos: dict, *, ate: datetime,
             cns: str) -> tuple[str, str, dict | None]:
    """O motivo de um assento não ir (o mais barato primeiro), ou a preparação
    dele quando vai. A preparação confere tudo de novo. Só lê."""
    if aid in ja_lidos["d5"]:
        return FORA_D5, "", None
    a = ALTA._assento(con, aid) or {}
    if ALTA._texto(a.get("especie")).upper() != "NASCIMENTO":
        return FORA_NAO_NASCIMENTO, "", None
    if aid not in ja_lidos["inclusoes"]:
        return FORA_SEM_INCLUSAO, "nenhuma inclusão registrada: sobe inteiro pela carga", None
    pendentes = ALTA._pendentes(con, aid, ALTA.atos_do_assento(con, aid),
                                ja_lidos["enviados"])
    if not pendentes or not all(ALTA.eh_ato_de_cpf(x) for x in pendentes):
        return FORA_NAO_SO_CPF, "", None
    if aid in ja_lidos["tentados"]:
        return FORA_JA_TENTADO, "", None
    if aid in ja_lidos["criticos"]:
        return FORA_CRITICO, "", None
    atos_criticos = {int(x["id"]) for x in ALTA.atos_do_assento(con, aid)
                     if int(x["id"]) in ja_lidos["atos_criticos"]}
    if atos_criticos:
        return FORA_CRITICO, "no ato " + ", ".join(str(x) for x in sorted(atos_criticos)), None
    lavrado = lavrado_em(con, pendentes)
    if lavrado is None or lavrado > ate:
        return FORA_CARENCIA, (f"lavrado em {lavrado:%d/%m/%Y %H:%M}" if lavrado
                               else "a data da lavratura não se lê"), None
    p = ALTA.preparar(con, aid, cns=cns)
    motivo, detalhe = por_que_nao_vai(p)
    if motivo:
        return motivo, detalhe, None
    if SIRC.cpf_a_conferir(con, {"tipo": "NASCIMENTO", "assento_id": aid}):
        return FORA_CPF_A_CONFERIR, "", None
    return "", "", p


# ------------------------------------------------ o envio


def _enviar_um(db, pronto: dict, *, cns: str, pasta: Any,
               agora: datetime) -> tuple[str, str, int | None]:
    """Manda UMA alteração pelo `enviar` da tela. Devolve (desfecho, motivo, envio_id).

    Desfechos: os de `ler_desfecho` (ACEITO, RECUSADO, INCERTO), NÃO ENVIADO (sem
    credencial), `NAO_VAI` (recusada antes da linha INCERTO: nada saiu) e `ERRO`
    (falha depois da linha: o INCERTO fica)."""
    aid = int(pronto["assento_id"])
    _auditar(db, TENTATIVA, aid, {"referencia": pronto["referencia"]}, agora)
    try:
        r = ALTA.enviar(db, aid, mrc=None, cns=cns, marcado=True, digitado=str(aid),
                        registrado_por=AGENTE, agora=agora, confirmados=pronto["tokens"],
                        conferir=_regua_no_clique, pasta=pasta)
    except ALTA.AlteracaoAcervoError as erro:
        _auditar(db, RESULTADO, aid, {"desfecho": NAO_VAI, "desfaz": True,
                                      "motivo": str(erro)[:300]}, agora)
        return NAO_VAI, str(erro), None
    except Exception as erro:                 # noqa: BLE001 — na dúvida, para
        motivo = f"{type(erro).__name__}: {erro}"[:300]
        _auditar(db, RESULTADO, aid, {"desfecho": ERRO, "motivo": motivo}, agora)
        return ERRO, motivo, None
    _auditar(db, RESULTADO, aid, {"desfecho": r["desfecho"], "envio_id": r["envio_id"],
                                  "referencia": r["referencia"], "xml_md5": r["xml_md5"]},
             agora)
    return r["desfecho"], ("" if r["desfecho"] == ALTA.ACEITO else r["resumo"]), r["envio_id"]


def _parametros(par: dict) -> dict:
    modo = GERAL if str(par.get("modo") or "").strip().upper() == GERAL else PILOTO
    ids = par.get("piloto_ids")
    # Só a LISTA vale: o texto "4521" viraria os assentos 4, 5, 2 e 1.
    ids = ids if isinstance(ids, (list, tuple)) else []
    piloto = {int(x) for x in ids if str(x).strip().isdigit()}
    return {"modo": modo, "piloto": piloto,
            "limite": _numero(par.get("limite_por_rodada"), LIMITE_POR_RODADA, 1,
                              LIMITE_POR_RODADA),
            "carencia_h": _numero(par.get("carencia_horas"), CARENCIA_HORAS, CARENCIA_HORAS,
                                  240)}


def _cns(setting) -> str:
    return setting("serventia_cns").strip() or setting("ri_cns").strip()


def rodar(ctx, *, dormir=time.sleep, relogio=datetime.now) -> dict:
    """A rodada do processo na central. Sem as travas abertas, só mede."""
    par = _parametros(ctx.parametros)
    modo = par["modo"]
    cns = _cns(ctx.setting)
    with ctx.db.connect() as con:
        c = candidatos(con, agora=ctx.agora, cns=cns, carencia_h=par["carencia_h"])
    prontos = [p for p in c["prontos"] if modo == GERAL or p["assento_id"] in par["piloto"]]
    achados = [{"modo": modo, "prontos": [p["assento_id"] for p in c["prontos"]],
                "fora": c["fora"]}]
    medida = (f"{len(c['prontos'])} alteração(ões) de CPF pronta(s)"
              + "".join(f"; {len(v)} {k}" for k, v in sorted(c["fora"].items())))

    def fim(situacao, texto, acoes=(), **extra):
        return {"situacao": situacao, "relato": f"Alteração automática ({modo}): {texto}"[:3000],
                "achados": achados, "acoes": list(acoes), **extra}

    if not ctx.pode_agir:
        return fim(SCH.OK, f"sem «pode agir»: só medi. {medida}.")
    parado = ctx.estado.get("parado")
    if parado and str(ctx.processo.get("alterado_em") or "") <= str(parado.get("em") or ""):
        return fim(SCH.ERRO, "PARADO desde " + str(parado.get("em")) + f": {parado.get('motivo')}. "
                   "Nada foi enviado. Confira e, para retomar, desligue e ligue o «pode agir». "
                   + medida + ".", estado=ctx.estado, erro="alteração automática parada")
    with ctx.db.connect() as con:
        caidas = tentativas_sem_desfecho(con, str(ctx.processo.get("alterado_em") or ""))
    if caidas:
        parou = {"em": relogio().isoformat(timespec="seconds"),
                 "motivo": ("rodada anterior caiu no meio: tentativa sem desfecho no(s) "
                            "assento(s) " + ", ".join(str(x) for x in caidas[:10]))[:300]}
        return fim(SCH.ERRO, f"PAREI: {parou['motivo']}. Nada foi enviado. Confira no "
                   "SIRC-Web e diga o que achou na tela da alteração do assento; para "
                   "retomar, desligue e ligue o «pode agir». " + medida + ".",
                   estado={"parado": parou}, erro=parou["motivo"])
    if not prontos:
        return fim(SCH.OK, f"nada a enviar neste modo. {medida}.", estado={})
    if not cns:
        return fim(SCH.AVISO, "o CNS da serventia não está cadastrado. Nada foi enviado.",
                   estado={})
    if not CRED.tem(CRED.SIRC, CRED.PRODUCAO, ctx.pasta_dados):
        return fim(SCH.AVISO, "a credencial do SIRC não está cadastrada (Administrativo → "
                   "Configurações → Centrais). Nada foi enviado.", estado={},
                   erro="credencial não cadastrada")
    acoes, contas, parou, recusa = [], {}, None, ""
    for i, p in enumerate(prontos[:par["limite"]]):
        with ctx.db.connect() as con:
            faltam = SINT.segundos_que_faltam(con, relogio())
        if i or faltam:
            dormir(max(SINT.INTERVALO_SEGUNDOS + 1 if i else 0, faltam + 1 if faltam else 0))
        desfecho, motivo, envio_id = _enviar_um(ctx.db, p, cns=cns, pasta=ctx.pasta_dados,
                                                agora=relogio())
        contas[desfecho] = contas.get(desfecho, 0) + 1
        acoes.append({"acao": "alteração ao SIRC", "assento_id": p["assento_id"],
                      "envio_id": envio_id, "desfecho": desfecho, "motivo": motivo[:300]})
        if desfecho == NAO_VAI:
            recusa = motivo[:300]
            break
        if desfecho != ALTA.ACEITO:
            parou = {"em": relogio().isoformat(timespec="seconds"),
                     "motivo": f"{desfecho}: {motivo}"[:300]}
            break
    texto = ", ".join(f"{n} {k}" for k, n in sorted(contas.items()))
    if parou:
        return fim(SCH.ERRO, f"PAREI: {parou['motivo']}. {texto}. Confira no SIRC-Web e diga o "
                   "que achou na tela da alteração do assento antes de qualquer reenvio.",
                   acoes, estado={"parado": parou}, erro=parou["motivo"])
    if recusa:
        return fim(SCH.AVISO, f"a rodada parou antes de enviar: {recusa}. {texto}. "
                   f"{medida} antes da rodada.", acoes, estado={})
    return fim(SCH.OK, f"{texto}. {medida} antes da rodada.", acoes, estado={})


# ------------------------------------------------ para a tela da lista


def painel(con, *, agora: datetime, cns: str, rodadas: int = 8) -> dict:
    """O que a lista da alteração mostra do robô: o processo, os próximos, por
    que os outros não vão, as últimas rodadas e a lista D5. Só lê."""
    import automacao as AU
    import gestor_envios as GE
    # Sem a automação instalada (a tabela), sem o quadro do processo.
    processo = (AU.por_codigo(con, CODIGO) if banco(con).tem_tabela("au_processos")
                else None)
    par =_parametros((processo or {}).get("parametros") or CATALOGO[0]["parametros"])
    c = candidatos(con, agora=agora, cns=cns, carencia_h=par["carencia_h"])
    proximos = [p for p in c["prontos"]
                if par["modo"] == GERAL or p["assento_id"] in par["piloto"]][:par["limite"]]
    fora = [{"motivo": motivo, "itens": [
                {"assento_id": aid, "titulo": c["titulos"].get(aid, f"assento {aid}"),
                 "detalhe": c["detalhes"].get(aid, "")} for aid in ids]}
            for motivo, ids in c["fora"].items()]
    execucoes = AU.execucoes(con, int(processo["id"]), limite=rodadas) if processo else []
    # A LISTA DO BOTÃO é a de `gestor_envios.cpf_ja_na_inclusao` — o achado aberto,
    # sem registro, que a régua do gestor propõe —, com a régua já lida acima
    # (abri-la de novo abriria de novo os arquivos guardados). A dispensa refaz
    # a conta no clique, e o número tem de bater.
    propostas = set(c["d5"])
    chaves = [i["chave"] for i in GE.pendentes(con)
              if i["chave"] in propostas and not i["ja_registrado"]]
    d5 = [{"chave": k, "assento_id": aid, "titulo": c["titulos"].get(aid, f"assento {aid}")}
          for k in chaves for aid in _assentos_das_chaves([k])]
    return {"processo": processo, "modo": par["modo"], "piloto": sorted(par["piloto"]),
            "limite": par["limite"], "prontos": c["prontos"], "proximos": proximos,
            "fora": fora, "rodadas": execucoes, "cpf_na_inclusao": d5,
            "parado": ((processo or {}).get("estado") or {}).get("parado")}
