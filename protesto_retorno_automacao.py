"""O RETORNO À CRA PRONTO ANTES DAS 11h30 — PR012, fase 2 (PR7), 04/12/2026.

POR QUE EXISTE
    O ato lavrado num dia tem de entrar na CRA até as 11h30 do dia útil
    seguinte. De 14/10 a 16/11/2026, 22 de 25 retornos saíram fora da hora: o
    escrevente gera e envia à mão, quando lembra. Esta rotina faz a metade que
    não decide nada: **gera** o retorno (e o andamento em par, regra da casa)
    de cada apresentante que tem ato **selado** esperando arquivo. O arquivo
    fica em «Arquivos gerados», na tela do retorno, com o botão «Enviar à
    CRA». **Ela não envia**: na fase 2 nada sai da casa (o envio por regra é a
    fase 4, com sombra própria e «pode agir» do titular).

SÓ ATO SELADO (decisão D2 do titular, 01/12/2026: o selo é a porta do ato)
    A fila do retorno da tela não olha o selo; a da rotina olha
    (`protesto_retorno.pendentes(so_selados=True)`). O ato sem selo fica na
    fila, esperando o escrevente — e a rodada diz quantos são e de quando.

O ARQUIVO DA ROTINA É RASCUNHO
    Ele leva `gerado_por` = `protesto_retorno.GERADO_PELA_AUTOMACAO`. Enquanto
    ninguém o envia, o balcão pode devolver os atos à fila
    (`protesto_retorno.devolver_atos_do_recusado`) e gerar à mão. Devolvido, a
    rotina não refaz o mesmo arquivo no mesmo dia: a chave do passo é o
    apresentante, o dia e os atos.

AS TRAVAS
    - **Só em dia útil**, dentro da janela da agenda (de fábrica, 08:00 às
      11:00, a cada 30 minutos): o arquivo leva a data de hoje como dia do
      movimento, como pela tela.
    - **Uma vez por arquivo** (`protesto_passos`): gerar e dar o passo por
      feito gravam na mesma transação. E a marcação dos atos (`retorno_id`)
      impede o mesmo ato em dois arquivos, como pela tela.
    - **Teto do dia** (`teto_do_dia` nos parâmetros; de fábrica, 10 arquivos).
    - **Sem «pode agir», só conta.**

O RELATO FALA EM NÚMEROS: apresentante (código), atos, ids de arquivo.
Nome de devedor fica no banco.
"""
from __future__ import annotations

import hashlib
from datetime import date, datetime, time
from typing import Any

import protesto_passos as PP

CODIGO = "PROTESTO_GERAR_RETORNO"
#: O passo em `pt_passos`; a versão é apresentante, dia e atos.
PASSO = "GERAR_RETORNO"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — retorno à CRA"
#: Quantos arquivos (retorno com o seu andamento) a rotina gera por dia.
TETO_DE_FABRICA = 10
#: Até quando o ato vai à CRA: no dia útil seguinte ao ato (`protesto_roteiro`).
HORA_DO_RETORNO = "11:30"

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — gerar o retorno à CRA dos atos selados",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_retorno_automacao.gerar_os_retornos",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 30,
                "janela": ["08:00", "11:00"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Gera o retorno e o andamento à CRA de cada apresentante com ato selado "
         "esperando arquivo — o mesmo que «Gerar retorno e andamento» da tela —, "
         "para o escrevente só conferir e enviar até as 11h30. Só põe no arquivo "
         "ato com selo. Não envia à CRA. Só em dia útil. Só gera com «pode "
         "agir»; desligada, conta.")},
)


def _log(contexto, acao: str, entidade: str, ident: Any, detalhes: dict) -> None:
    """Auditoria do robô, fora de transação: sem usuário, com `agente` e
    `a_mando_de` (a regra de 26/10/2026)."""
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", acao, entidade, ident, {**detalhes, "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def _dia_do_ato(texto: Any) -> date | None:
    try:
        return date.fromisoformat(str(texto or "")[:10])
    except ValueError:
        return None


def prazo_do_ato(data_ato: Any, feriados: set | None) -> datetime | None:
    """11h30 do dia útil seguinte ao ato. Só calcula."""
    from ri_schema import soma_dias_uteis
    dia = _dia_do_ato(data_ato)
    if dia is None:
        return None
    hora, minuto = (int(x) for x in HORA_DO_RETORNO.split(":"))
    return datetime.combine(soma_dias_uteis(dia, 1, feriados), time(hora, minuto))


def medir(con, *, agora: datetime, feriados: set | None) -> dict:
    """O que espera retorno, separado por selo. SÓ LÊ.

    `{"selados": {apresentante: [atos]}, "sem_selo": [atos], "vencidos": n,
    "vencem_hoje": n}`. Vencido e «vence hoje» contam todos os atos da fila,
    com ou sem selo: é o prazo da CRA, e não o da rotina.
    """
    import protesto_retorno as PRE
    todos = [dict(a) for a in PRE.pendentes(con, tipo="SDTBFORTP")]
    selados_ids = {int(a["ato_id"]) for a in
                   PRE.pendentes(con, tipo="SDTBFORTP", so_selados=True)}
    selados: dict[str, list[dict]] = {}
    sem_selo: list[dict] = []
    vencidos = vencem_hoje = 0
    for a in todos:
        prazo = prazo_do_ato(a.get("data_ato"), feriados)
        a["prazo"] = prazo
        if prazo is not None and agora > prazo:
            vencidos += 1
        elif prazo is not None and prazo.date() == agora.date():
            vencem_hoje += 1
        if int(a["ato_id"]) in selados_ids:
            selados.setdefault(str(a.get("apresentante_codigo") or "").strip(), []).append(a)
        else:
            sem_selo.append(a)
    return {"selados": selados, "sem_selo": sem_selo, "vencidos": vencidos,
            "vencem_hoje": vencem_hoje}


def _versao(apresentante: str, dia: str, atos: list[dict]) -> str:
    """Apresentante, dia e os atos: o mesmo arquivo não se refaz no mesmo dia."""
    ids = ",".join(str(i) for i in sorted(int(a["ato_id"]) for a in atos))
    marca = hashlib.sha256(ids.encode()).hexdigest()[:12]
    return f"{apresentante}-{dia}-{marca}"


def _gerar_um(contexto, apresentante: str, atos: list[dict], *,
              teto: int | None) -> dict:
    """O arquivo de um apresentante. ESCREVE (no banco; nada sai da casa).

    Devolve `{"gerou": bool, "falhou": bool, "motivo", "acao"}`.
    """
    import protesto_arquivo as PA
    import protesto_retorno as PRE

    agora: datetime = contexto.agora
    momento = agora.replace(microsecond=0).isoformat()   # o formato de `db.now()`
    dia = contexto.hoje.isoformat()
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=None,
                           versao=_versao(apresentante, dia, atos), teto=teto,
                           agora=agora, quem=PRE.GERADO_PELA_AUTOMACAO)
    if not passo["pode"]:
        return {"gerou": False, "motivo": f"apresentante {apresentante}: {passo['motivo']}"}
    chave = passo["chave"]
    try:
        # GERAR E O «FEITO» NA MESMA TRANSAÇÃO: se a máquina cair no meio, os
        # dois se desfazem juntos, e os atos continuam na fila.
        with contexto.db.transaction() as con:
            r = PRE.gerar(con, apresentante_codigo=apresentante, dia=dia,
                          agora=momento, usuario=PRE.GERADO_PELA_AUTOMACAO,
                          so_selados=True)
            PP.terminar(con, chave, PP.FEITO, agora=agora,
                        resultado=f"{len(r['atos'])} ato(s) no retorno",
                        referencia=",".join(str(x) for x in
                                            (r["retorno_id"], r["andamento_id"]) if x))
    except (PRE.RetornoError, PA.ArquivoError) as erro:
        # A TRANSAÇÃO SE DESFEZ: nada foi gerado, e os atos seguem na fila.
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=agora, resultado=str(erro))
        return {"gerou": False, "falhou": True,
                "motivo": f"apresentante {apresentante}: {erro}"}
    except Exception as erro:  # noqa: BLE001 — a transação também se desfez
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=agora,
                        resultado=f"{type(erro).__name__}: {erro}")
        return {"gerou": False, "falhou": True, "inesperado": True,
                "motivo": f"apresentante {apresentante}: {type(erro).__name__}: {erro}"}

    _log(contexto, "PROTESTO_RETORNO", "pt_retornos", r["retorno_id"],
         {"apresentante": apresentante, "titulos": len(r["atos"]),
          "andamento_id": r["andamento_id"], "hash": r["hash"]})
    acao = {"acao": "gerou o retorno (não enviado)", "apresentante": apresentante,
            "retorno_id": r["retorno_id"], "andamento_id": r["andamento_id"],
            "atos": len(r["atos"]), "arquivo": r.get("nome_arquivo")}
    if r.get("pulados"):
        acao["pulados"] = len(r["pulados"])
    return {"gerou": True, "acao": acao}


def _maiuscula(texto: str) -> str:
    """A primeira letra em maiúscula, sem mexer no resto (`str.capitalize` mexe)."""
    return texto[:1].upper() + texto[1:]


def _frase_da_fila(medida: dict) -> str:
    selados = sum(len(v) for v in medida["selados"].values())
    partes = []
    if selados:
        partes.append(f"{selados} ato(s) selado(s) esperando retorno "
                      f"({len(medida['selados'])} apresentante(s))")
    if medida["sem_selo"]:
        mais_velho = min((str(a.get("data_ato") or "")[:10] for a in medida["sem_selo"]),
                         default="")
        partes.append(f"{len(medida['sem_selo'])} ato(s) sem selo, que a rotina não "
                      f"põe no retorno (o mais antigo de {mais_velho}); quem sela é o "
                      f"escrevente")
    if medida["vencidos"]:
        partes.append(f"{medida['vencidos']} já passaram das {HORA_DO_RETORNO} do dia "
                      f"útil seguinte ao ato")
    if medida["vencem_hoje"]:
        partes.append(f"{medida['vencem_hoje']} vencem hoje às {HORA_DO_RETORNO}")
    return "; ".join(partes)


def gerar_os_retornos(contexto) -> dict:
    """O processo PROTESTO_GERAR_RETORNO. Gera (com «pode agir») e conta."""
    from ri_schema import eh_dia_util

    try:
        with contexto.db.connect() as con:
            medida = medir(con, agora=contexto.agora, feriados=contexto.feriados())
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a informar»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": (f"Não deu para ler a fila do retorno à CRA: {erro}. "
                           "Confira em Protesto → Retorno à CRA.")[:600]}

    fila = _frase_da_fila(medida)
    achados = [{"apresentante": k, "selados": len(v)} for k, v in medida["selados"].items()]
    if medida["sem_selo"]:
        achados.append({"sem_selo": [int(a["ato_id"]) for a in medida["sem_selo"]]})
    if not fila:
        return {"situacao": "OK", "relato": "Nenhum ato esperando retorno à CRA.",
                "achados": [], "acoes": []}
    if not medida["selados"]:
        return {"situacao": "AVISO", "relato": f"{_maiuscula(fila)}."[:600],
                "achados": achados, "acoes": []}
    if not contexto.pode_agir:
        return {"situacao": "AVISO",
                "relato": (f"{_maiuscula(fila)}. «Pode agir» está desligado: a rotina "
                           "só conta; ligue-o para ela gerar o retorno dos selados.")[:600],
                "achados": achados, "acoes": []}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO",
                "relato": (f"{_maiuscula(fila)}. Hoje ({contexto.hoje:%d/%m/%Y}) não é "
                           "dia útil: a rotina não gera arquivo com data de dia sem "
                           "expediente.")[:600],
                "achados": achados, "acoes": []}

    teto = PP.teto_do_processo(contexto.processo)
    acoes, nao, inesperados = [], [], 0
    for apresentante, atos in sorted(medida["selados"].items()):
        feito = _gerar_um(contexto, apresentante, atos, teto=teto)
        if feito["gerou"]:
            acoes.append(feito["acao"])
        else:
            nao.append(feito["motivo"])
            inesperados += 1 if feito.get("inesperado") else 0
    partes = []
    if acoes:
        partes.append("Gerado(s) agora, à espera de «Enviar à CRA» até as "
                      f"{HORA_DO_RETORNO}: " + "; ".join(
                          f"apresentante {a['apresentante']}, {a['atos']} ato(s), "
                          f"arquivo #{a['retorno_id']}" for a in acoes) + ".")
    if nao:
        partes.append("Não gerado(s): " + "; ".join(nao) + ".")
    if medida["sem_selo"]:
        partes.append(f"{len(medida['sem_selo'])} ato(s) sem selo ficaram na fila.")
    # ERRO SÓ NA FALHA INESPERADA; recusa de regra (sem custa, sem protocolo),
    # teto e arquivo já feito são aviso. O arquivo gerado também é aviso:
    # falta alguém enviá-lo.
    situacao = "ERRO" if inesperados else "AVISO"
    if not partes:
        partes.append(f"{_maiuscula(fila)}.")
    return {"situacao": situacao, "relato": " ".join(partes)[:600],
            "achados": achados, "acoes": acoes}
