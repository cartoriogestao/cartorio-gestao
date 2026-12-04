"""A GUIA DE REPASSE NO HUB DA AUTOMAÇÃO — a relação do dia nasce sozinha.

Pedido do oficial (29/10/2026): «precisa também emitir automático a guia de
repasse do título pago no cartório pela CRA e CENPROT».

O QUE SE MEDIU ANTES, E QUE DECIDE O DESENHO
    Nenhuma das duas Centrais tem por onde EMITIR a guia: a API da CENPROT
    para o cartório não tem guia, boleto nem liquidação; a da Intimação
    Digital só fala do pagamento do devedor; o WSDL da CRA-MA não tem
    operação de repasse. A guia sai do PORTAL (a liquidação dos títulos pagos
    da CENPROT; o boleto de repasse da CRA-MA). O detalhe está no docstring de
    `protesto_repasse`.

O PROCESSO
    O BOLETO DA CRA NASCE DO RETORNO (lido no portal da CRA-MA em 29/10/2026,
    menu Retorno → «Boletos de repasse»): o pagamento da CRA só entra na
    relação depois que o retorno com o «pago» foi aceito; antes, ele é contado
    como «esperando o retorno».

    PROTESTO_REPASSE_GUIA — no horário da agenda (de fábrica, 08:00 e 17:00
    nos dias úteis; o oficial muda na central de automação), gera a RELAÇÃO
    de cada Central com os pagamentos que ainda não estão em guia
    (`protesto_repasse.gerar_guias_do_dia`), e conta o que espera o portal.
    A das 17:00 põe na relação o pagamento do dia, no próprio dia; a das
    08:00 apanha o que entrou depois — e o prazo é o primeiro dia útil
    seguinte (Lei 9.492/1997, art. 19, § 2º).

    Gerar a relação é «o que é da casa», e por isso só com `pode_agir`:
    desligado, ele lê e conta, e diz o que faria. NUNCA fala com o banco nem
    com a Central, e não tem credencial nenhuma.

    A RELAÇÃO NÃO É O REPASSE. Ela é o que o escrevente leva ao portal. O
    pagamento continua cobrado — no roteiro, na tela e aqui — até a guia ser
    registrada e paga; por isso a rodada termina em AVISO enquanto houver guia
    esperando o portal, e em ERRO, com o motivo, quando não conseguiu gerar.
    Nunca em silêncio.

A GUIA DA CENPROT VIRA DESPESA (pedido do oficial, 04/12/2026): «preciso que
    as guias de repasse sejam cadastradas automaticamente em despesas». Uma guia
    ficou semanas vencida avisando só como «deu problema», no meio dos outros
    processos, porque o dinheiro dela não aparecia onde o oficial paga.
    Agora cada guia da CENPROT aberta (GERADA ou REGISTRADA) tem a sua despesa
    em Despesas, esperando a autorização dele (`cadastrar_despesas_das_guias`),
    com o vencimento no prazo do repasse:
      - a forma é «pago fora do banco»: a CENPROT liquida no portal dela, e o
        único precedente medido (27/10/2026) foi uma TED — o módulo de
        despesas não paga TED, e um código inventado seria pior;
      - a da CRA não entra aqui: o robô do boleto (`protesto_repasse_portal`)
        já cadastra a despesa dela COM a linha digitável, e uma segunda
        despesa da mesma guia seria pagar duas vezes;
      - a rodada faz o que falta a cada vez, e a despesa é uma por guia
        (`despesas.cadastrar` é idempotente pela chave): a guia que já existia
        antes desta regra ganha a despesa na primeira rodada.

O PAGAMENTO SE REGISTRA UMA VEZ, EM DESPESAS (o mesmo pedido, 04/12/2026). A
    despesa da guia paga — à mão («pago fora do banco», com ou sem o débito do
    extrato) ou pelo banco — dá a guia por paga na rodada seguinte
    (`acertar_guias_pelas_despesas`): a guia ainda sem número se registra com
    a referência da despesa, e o repasse dos títulos se cumpre no dia em que a
    despesa foi paga. O caminho de volta não se faz sozinho: dar despesa por
    paga e cancelar despesa são do oficial (`despesas.registrar_pago_fora`,
    `cancelar`), e o robô não age por ele. A guia paga ou cancelada direto em
    Repasses, com a despesa ainda aberta, é dita no relato da rodada.

O RELATO FALA EM NÚMEROS (o contrato do hub): número da guia, Central,
quantidade, valor e prazo. Nome de apresentante e de devedor ficam no banco.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import protesto_repasse as REP
from bd_nativo import banco
from caixa_schema import reais

CODIGO = "PROTESTO_REPASSE_GUIA"
#: Quem aparece em `gerada_por` da guia que a rotina gerou.
QUEM_GERA = "automação (rotina da guia de repasse)"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — guia de repasse do Protesto"

#: A despesa da guia da CENPROT (04/12/2026). A chave é a da guia, e por ela
#: `despesas.cadastrar` não repete.
ORIGEM_DA_DESPESA = "AUTOMACAO:PROTESTO_REPASSE_GUIA"
CATEGORIA_DA_DESPESA = "REPASSE_APRESENTANTE"
FAVORECIDO_DA_DESPESA = "IEPTB-MA — CENPROT (liquidação dos títulos pagos)"
SITUACOES_QUE_PEDEM_DESPESA = ("GERADA", "REGISTRADA")
#: A despesa que já saiu da casa — e que, por isso, paga a guia.
DESPESA_PAGA = ("PAGA", "CONCILIADA", "PAGA_FORA")
#: A despesa ainda aberta, que a guia paga ou cancelada deixa para trás.
DESPESA_ABERTA = ("AGUARDANDO_AUTORIZACAO", "AUTORIZADA", "FALHOU")

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — relação da guia de repasse (CRA e CENPROT)",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_repasse_automacao.gerar_a_relacao_do_dia",
     "timeout_s": 120,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["08:00", "17:00"]},
     "descricao": (
         "Gera sozinha, no dia do pagamento, a relação da guia de repasse ao "
         "IEPTB — uma por Central (CRA e CENPROT) — com os títulos pagos que "
         "ainda não estão em guia, e conta o que espera o portal. A guia em si "
         "se emite no portal da Central (nenhuma das duas tem API para isso). "
         "Só gera com «pode agir»; desligado, conta.")},
)


def _br(dia: Any) -> str:
    texto = str(dia or "")[:10]
    return f"{texto[8:10]}/{texto[5:7]}/{texto[:4]}" if len(texto) == 10 else "—"


def _auditar(contexto, g: dict) -> None:
    """A guia que a rodada gerou entra em `audit_logs`, fora de transação.

    O ROBÔ DIZ QUEM É E A MANDO DE QUEM AGE (a regra de 26/10/2026): sem
    usuário, com `agente` e `a_mando_de` = o responsável pelas rotinas.
    """
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", "PROTESTO_REPASSE_GUIA_GERADA", "pt_repasse_guias",
        int(g["guia_id"]),
        {"numero": g["numero"], "ano": g["ano"], "central": g["central"],
         "titulos": g["titulos"], "total_centavos": g["total_centavos"],
         "prazo": g["prazo"], "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def _quadro(pendencias: list[dict]) -> dict[str, Any]:
    """O que espera, por etapa, só dos títulos da Central."""
    da_central = [p for p in pendencias if p["canal"] == "IEPTB"]
    por_etapa = {e: [p for p in da_central if p["etapa"] == e]
                 for e in (REP.SEM_GUIA, REP.GUIA_GERADA, REP.GUIA_REGISTRADA)}
    guias: dict[str, dict] = {}
    for p in da_central:
        if not p.get("guia"):
            continue
        g = guias.setdefault(p["guia"], {
            "tipo": p["etapa"], "guia": p["guia"], "central": p["central"],
            "titulos": 0, "total": 0, "prazo": p["prazo"], "vencida": False,
            "desfeito": False})
        g["titulos"] += 1
        g["total"] += int(p["valor_centavos"] or 0)
        g["prazo"] = min(str(g["prazo"]), str(p["prazo"]))
        g["vencida"] = g["vencida"] or bool(p["vencido"])
        g["desfeito"] = g["desfeito"] or bool(p.get("desfeito"))
    achados = [{**g, "total": reais(g["total"])} for g in guias.values()]
    sem_guia = por_etapa[REP.SEM_GUIA]
    if sem_guia:
        achados.insert(0, {"tipo": REP.SEM_GUIA, "titulos": len(sem_guia),
                           "total": reais(sum(int(p["valor_centavos"] or 0)
                                              for p in sem_guia)),
                           "vencidos": sum(1 for p in sem_guia if p["vencido"])})
    return {"por_etapa": {e: len(v) for e, v in por_etapa.items()},
            "vencidos": sum(1 for p in da_central if p["vencido"]),
            "desfeitos": sum(1 for p in da_central if p.get("desfeito")),
            "do_balcao": sum(1 for p in pendencias if p["canal"] != "IEPTB"),
            # O BOLETO DA CRA NASCE DO RETORNO: sem ele aceito, não há relação.
            "cra_sem_retorno": sum(1 for p in sem_guia if p.get("central") == "CRA"
                                   and not p.get("retorno_aceito")),
            "achados": achados}


def _chave_da_despesa(g: dict) -> str:
    return f"CENPROT:GUIA:{int(g['numero'])}/{int(g['ano'])}"


def guias_da_cenprot_sem_despesa(con) -> list[dict]:
    """As guias da CENPROT abertas que ainda não têm a despesa. Só LÊ.

    A Central da guia é a dos títulos dela (`pt_repasses` → `pt_titulos`): a
    guia nasce de uma Central só (`gerar_guias_do_dia`). Sem a tabela das
    despesas, não há onde cadastrar — e a lista sai vazia, sem fingir.
    """
    bd = banco(con)
    if not bd.tem_tabela("dp_despesas"):
        return []
    linhas = bd.ler(
        """SELECT g.id, g.numero, g.ano, g.total_centavos, g.situacao,
                  r.prazo, t.origem, t.protocolo, t.numero_titulo
             FROM pt_repasse_guias g
             JOIN pt_repasses r ON r.guia_id = g.id AND r.situacao <> 'CANCELADO'
             JOIN pt_titulos t ON t.id = r.titulo_id
            WHERE g.situacao IN ('GERADA', 'REGISTRADA')
            ORDER BY g.id, t.protocolo""")
    guias: dict[int, dict] = {}
    for r in linhas:
        g = guias.setdefault(int(r["id"]), {
            "guia_id": int(r["id"]), "numero": int(r["numero"]),
            "ano": int(r["ano"]), "total_centavos": int(r["total_centavos"]),
            "situacao": r["situacao"], "prazo": str(r["prazo"])[:10],
            "centrais": set(), "titulos": []})
        g["prazo"] = min(g["prazo"], str(r["prazo"])[:10])
        g["centrais"].add(REP.central_do_titulo(r["origem"]))
        g["titulos"].append(f"{r['protocolo']} ({r['numero_titulo']})")
    saida = []
    for g in guias.values():
        if g.pop("centrais") != {"CENPROT"}:
            continue
        if bd.um("SELECT id FROM dp_despesas WHERE origem = %s AND chave_origem = %s",
                 (ORIGEM_DA_DESPESA, _chave_da_despesa(g))):
            continue
        saida.append(g)
    return saida


def cadastrar_despesas_das_guias(con, *, agora: datetime) -> tuple[list[dict], list[str]]:
    """Cadastra em Despesas a guia da CENPROT que ainda não está lá. ESCREVE.

    A despesa nasce esperando a autorização do oficial — nunca paga, e a
    regra que autoriza sozinha só vale para as guias dos fundos. Devolve as
    cadastradas e, por guia, o motivo de não ter cadastrado: a falha de uma
    não cala a outra.
    """
    import despesas as DP
    feitas: list[dict] = []
    falhas: list[str] = []
    for g in guias_da_cenprot_sem_despesa(con):
        nome = f"{g['numero']}/{g['ano']}"
        try:
            despesa_id = DP.cadastrar(
                con, agora=agora, por=QUEM_GERA, origem=ORIGEM_DA_DESPESA,
                chave_origem=_chave_da_despesa(g),
                beneficiario_nome=FAVORECIDO_DA_DESPESA, beneficiario_documento="",
                valor_centavos=g["total_centavos"], vencimento=g["prazo"],
                forma=DP.MANUAL, codigo="",
                descricao=(f"Repasse ao apresentante dos títulos pagos pela CENPROT — "
                           f"guia {nome}, {len(g['titulos'])} título(s): "
                           f"{', '.join(g['titulos'])}. Paga-se pela liquidação "
                           f"dos títulos pagos no portal da CENPROT, conferindo o "
                           f"pedido de cada título; depois, registre o pagamento "
                           f"só aqui, como pago fora do banco — a guia em Repasses "
                           f"se dá por paga sozinha na rodada seguinte da rotina."),
                categoria=CATEGORIA_DA_DESPESA,
                documento_especie="Guia de repasse ao IEPTB (CENPROT)",
                documento_numero=nome,
                valor_esperado_centavos=g["total_centavos"])
        except (DP.DespesaError, ValueError) as erro:
            falhas.append(f"guia {nome}: {erro}")
            continue
        feitas.append({"guia_id": g["guia_id"], "guia": nome,
                       "despesa_id": int(despesa_id),
                       "total_centavos": g["total_centavos"], "vencimento": g["prazo"]})
    return feitas, falhas


def _despesas_das_guias(con) -> list[dict]:
    """As despesas que esta rotina cadastrou, com a guia de cada uma. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("dp_despesas"):
        return []
    saida = []
    for d in bd.ler(
            """SELECT id, situacao, valor, paga_em, extrato_id, chave_origem
                 FROM dp_despesas WHERE origem = %s ORDER BY id""", (ORIGEM_DA_DESPESA,)):
        chave = str(d["chave_origem"] or "")
        if not chave.startswith("CENPROT:GUIA:"):
            continue
        numero, _, ano = chave.split(":")[-1].partition("/")
        if not (numero.isdigit() and ano.isdigit()):
            continue
        g = bd.um("""SELECT id, numero, ano, dia, situacao, total_centavos
                       FROM pt_repasse_guias WHERE numero = %s AND ano = %s""",
                  (int(numero), int(ano)))
        if g:
            saida.append({"despesa": dict(d), "guia": dict(g)})
    return saida


def acertar_guias_pelas_despesas(con, *, agora: datetime) -> tuple[list[dict], list[str], list[str]]:
    """A despesa paga dá a guia por paga. ESCREVE.

    Devolve as guias acertadas, as falhas (por guia) e os avisos do caminho de
    volta — a guia paga ou cancelada em Repasses com a despesa ainda aberta,
    que só o oficial fecha. Valor que não confere não acerta nada: a despesa
    paga diferente da guia é uma pergunta, e não um repasse feito.
    """
    feitas: list[dict] = []
    falhas: list[str] = []
    avisos: list[str] = []
    instante = agora.isoformat(timespec="seconds")
    for par in _despesas_das_guias(con):
        d, g = par["despesa"], par["guia"]
        nome = f"{g['numero']}/{g['ano']}"
        aberta = d["situacao"] in DESPESA_ABERTA
        if g["situacao"] in ("PAGA", "CONCILIADA") and aberta:
            avisos.append(f"a guia {nome} foi paga em Repasses e a despesa {d['id']} "
                          f"continua aberta — em Despesas, registre-a como paga fora "
                          f"do banco")
            continue
        if g["situacao"] == "CANCELADA" and aberta:
            avisos.append(f"a guia {nome} foi cancelada e a despesa {d['id']} continua "
                          f"aberta — cancele-a em Despesas")
            continue
        if d["situacao"] not in DESPESA_PAGA or g["situacao"] not in SITUACOES_QUE_PEDEM_DESPESA:
            continue
        if int(d["valor"]) != int(g["total_centavos"]):
            falhas.append(f"guia {nome}: a despesa {d['id']} foi paga com R$ "
                          f"{reais(int(d['valor']))} e a guia é de R$ "
                          f"{reais(int(g['total_centavos']))} — confira antes de dar a "
                          f"guia por paga")
            continue
        dia = str(d["paga_em"] or "")[:10]
        if not dia:
            falhas.append(f"guia {nome}: a despesa {d['id']} está paga, mas sem a "
                          f"data do pagamento")
            continue
        referencia = f"despesa {d['id']}" + (
            f", débito {d['extrato_id']} do extrato" if d.get("extrato_id") else "")
        try:
            if g["situacao"] == "GERADA":
                REP.registrar_guia(con, int(g["id"]), identificador=referencia,
                                   vencimento=None, agora=instante, usuario=QUEM_GERA)
            REP.pagar_guia(con, int(g["id"]), paga_em=dia,
                           comprovante=f"{referencia}, paga em {_br(dia)} (Despesas)",
                           agora=instante, usuario=QUEM_GERA, prova="COMPROVANTE")
        except REP.RepasseError as erro:
            falhas.append(f"guia {nome}: {erro}")
            continue
        feitas.append({"guia_id": int(g["id"]), "guia": nome, "despesa_id": int(d["id"]),
                       "paga_em": dia, "total_centavos": int(g["total_centavos"])})
    return feitas, falhas, avisos


def _auditar_acerto(contexto, a: dict) -> None:
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", "PROTESTO_REPASSE_GUIA_PAGA_PELA_DESPESA", "pt_repasse_guias",
        int(a["guia_id"]),
        {"guia": a["guia"], "despesa_id": a["despesa_id"], "paga_em": a["paga_em"],
         "total_centavos": a["total_centavos"], "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def _frase_dos_acertos(feitas: list[dict], falhas: list[str], avisos: list[str]) -> str:
    partes = []
    if feitas:
        partes.append("Guia(s) dada(s) por paga(s) pela despesa paga: " + "; ".join(
            f"guia {a['guia']}, despesa {a['despesa_id']}, paga em {_br(a['paga_em'])}"
            for a in feitas) + ".")
    if falhas:
        partes.append("A guia NÃO foi dada por paga: " + "; ".join(falhas) + ".")
    if avisos:
        partes.append("Falta fechar em Despesas: " + "; ".join(avisos) + ".")
    return " ".join(partes)


def _auditar_despesa(contexto, d: dict) -> None:
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", "DESPESA_CADASTRADA_PELO_ROBO", "dp_despesas",
        int(d["despesa_id"]),
        {"guia": d["guia"], "central": "CENPROT", "total_centavos": d["total_centavos"],
         "vencimento": d["vencimento"], "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def _frase_das_despesas(feitas: list[dict], falhas: list[str]) -> str:
    partes = []
    if feitas:
        partes.append("Cadastrada(s) em Despesas, esperando a autorização do "
                      "oficial: " + "; ".join(
                          f"guia {d['guia']} (CENPROT), R$ "
                          f"{reais(d['total_centavos'])}, vence "
                          f"{_br(d['vencimento'])} — despesa {d['despesa_id']}"
                          for d in feitas) + ".")
    if falhas:
        partes.append("A despesa NÃO foi cadastrada — lance à mão em Despesas: "
                      + "; ".join(falhas) + ".")
    return " ".join(partes)


def _relato(q: dict, geradas: list[dict], *, pode_agir: bool) -> str:
    n = q["por_etapa"]
    partes = []
    if geradas:
        partes.append("Relação gerada agora: " + "; ".join(
            f"guia {g['numero']}/{g['ano']} ({g['central']}), {g['titulos']} "
            f"título(s), R$ {reais(g['total_centavos'])}, repasse até "
            f"{_br(g['prazo'])}" for g in geradas) + ".")
    prontos = n[REP.SEM_GUIA] - q["cra_sem_retorno"]
    if prontos:
        partes.append(
            f"{prontos} pagamento(s) da Central ainda sem relação"
            + ("." if pode_agir else
               " — «pode agir» está desligado: a rotina só conta; ligue-o "
               "para ela gerar a relação."))
    if q["cra_sem_retorno"]:
        partes.append(f"{q['cra_sem_retorno']} pagamento(s) da CRA esperando o "
                      f"retorno com o «pago» aceito — o boleto de repasse nasce "
                      f"dele.")
    if n[REP.GUIA_GERADA]:
        partes.append(f"{n[REP.GUIA_GERADA]} pagamento(s) em relação que ainda "
                      f"não foi emitida no portal da Central nem registrada.")
    if n[REP.GUIA_REGISTRADA]:
        partes.append(f"{n[REP.GUIA_REGISTRADA]} pagamento(s) em guia "
                      f"registrada e ainda não paga.")
    if q["vencidos"]:
        partes.append(f"{q['vencidos']} com o prazo do repasse vencido.")
    if q["desfeitos"]:
        partes.append(f"{q['desfeitos']} pagamento(s) desfeito(s) dentro de "
                      f"guia não paga — cancele a guia antes de emiti-la.")
    if not partes:
        partes.append("Nenhum pagamento da Central esperando guia.")
    if q["do_balcao"]:
        partes.append(f"({q['do_balcao']} do balcão esperam o repasse direto.)")
    return " ".join(partes)


def gerar_a_relacao_do_dia(contexto) -> dict:
    """O processo PROTESTO_REPASSE_GUIA. Gera (com `pode_agir`) e conta."""
    agora: datetime = contexto.agora
    hoje = agora.date().isoformat()
    pode_agir = bool((getattr(contexto, "processo", None) or {}).get("pode_agir"))
    geradas: list[dict] = []
    if pode_agir:
        try:
            with contexto.db.transaction() as con:
                geradas = REP.gerar_guias_do_dia(
                    con, hoje=hoje, agora=agora.isoformat(timespec="seconds"),
                    usuario=QUEM_GERA, feriados=REP.feriados_da_casa(con))
        except Exception as erro:  # noqa: BLE001 — a falha vira ERRO com o motivo
            return {"situacao": "ERRO",
                    "relato": (f"A relação da guia de repasse NÃO foi gerada: "
                               f"{type(erro).__name__}: {erro}. Gere-a à mão em "
                               f"Protesto → Repasses ao apresentante.")[:600],
                    "erro": f"{type(erro).__name__}: {erro}"[:500],
                    "achados": [], "acoes": []}
        for g in geradas:
            _auditar(contexto, g)
    feitas: list[dict] = []
    falhas: list[str] = []
    if pode_agir:
        try:
            with contexto.db.transaction() as con:
                feitas, falhas = cadastrar_despesas_das_guias(con, agora=agora)
        except Exception as erro:  # noqa: BLE001 — a falha vira ERRO com o motivo
            falhas = [f"{type(erro).__name__}: {erro}"]
        for d in feitas:
            _auditar_despesa(contexto, d)
    acertos: list[dict] = []
    falhas_do_acerto: list[str] = []
    avisos_do_acerto: list[str] = []
    if pode_agir:
        try:
            with contexto.db.transaction() as con:
                acertos, falhas_do_acerto, avisos_do_acerto = (
                    acertar_guias_pelas_despesas(con, agora=agora))
        except Exception as erro:  # noqa: BLE001 — a falha vira ERRO com o motivo
            falhas_do_acerto = [f"{type(erro).__name__}: {erro}"]
        for a in acertos:
            _auditar_acerto(contexto, a)
    try:
        with contexto.db.connect() as con:
            pend = REP.pendencias_do_repasse(con, hoje=hoje)
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «zero»
        return {"situacao": "ERRO",
                "relato": (f"Não deu para medir o que espera o repasse: "
                           f"{type(erro).__name__}: {erro}")[:600],
                "erro": f"{type(erro).__name__}: {erro}"[:500],
                "achados": [], "acoes": [
                    {"acao": "gerou a relação da guia",
                     "guia": f"{g['numero']}/{g['ano']}", "central": g["central"]}
                    for g in geradas]}
    q = _quadro(pend)
    acoes = [{"acao": "gerou a relação da guia", "guia": f"{g['numero']}/{g['ano']}",
              "central": g["central"], "titulos": g["titulos"],
              "total": reais(g["total_centavos"]), "prazo": g["prazo"]}
             for g in geradas]
    acoes += [{"acao": "cadastrou a despesa da guia", "guia": d["guia"],
               "central": "CENPROT", "despesa_id": d["despesa_id"],
               "total": reais(d["total_centavos"]), "vencimento": d["vencimento"]}
              for d in feitas]
    acoes += [{"acao": "deu a guia por paga pela despesa", "guia": a["guia"],
               "despesa_id": a["despesa_id"], "paga_em": a["paga_em"]}
              for a in acertos]
    esperando = sum(q["por_etapa"].values())
    relato = " ".join(x for x in (
        _relato(q, geradas, pode_agir=pode_agir), _frase_das_despesas(feitas, falhas),
        _frase_dos_acertos(acertos, falhas_do_acerto, avisos_do_acerto)) if x)
    falhas = falhas + falhas_do_acerto
    # A DESPESA QUE NÃO SE CADASTROU É ERRO: é o dinheiro de terceiro sumindo
    # da lista de quem paga — exatamente o que este pedido veio impedir. O
    # acerto que falhou também: a guia paga ficaria cobrada como não paga.
    situacao = ("ERRO" if falhas else
                "AVISO" if esperando or avisos_do_acerto else "OK")
    return {"situacao": situacao, "relato": relato[:3500],
            "achados": q["achados"], "acoes": acoes,
            **({"erro": "; ".join(falhas)[:500]} if falhas else {})}


def situacao_da_rotina(con, codigo: str = CODIGO) -> dict:
    """A rotina na central de automação: ligada? pode agir? e a última rodada.
    Só LÊ. É o que a tela de repasses mostra — a falha da rotina aparece onde
    o escrevente trabalha, e não só na central. `codigo` serve também ao robô
    do boleto da CRA (`protesto_repasse_portal`)."""
    bd = banco(con)
    if not bd.tem_tabela("au_processos"):
        return {"existe": False,
                "motivo": "a central de automação não está instalada nesta casa"}
    import automacao as AU
    p = AU.por_codigo(con, codigo)
    if not p:
        return {"existe": False,
                "motivo": ("a rotina ainda não aparece na central de automação — "
                           "abra Automação para ela ser cadastrada (desligada)")}
    ultimas = AU.execucoes(con, p["id"], limite=1)
    return {"existe": True, "processo_id": p["id"], "ativo": p["ativo"],
            "pode_agir": p["pode_agir"], "agenda": AU.descrever_agenda(p["agenda"]),
            "ultima": ultimas[0] if ultimas else None}
