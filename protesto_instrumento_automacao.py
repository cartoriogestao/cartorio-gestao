"""O INSTRUMENTO EMITIDO SEM O CLIQUE, À ESPERA DO A3 — PR012, fase 2, 09/12/2026.

POR QUE EXISTE
    Depois de lavrado e selado o protesto, o instrumento tem de sair (Lei
    9.492/1997, arts. 20 e 22) e, assinado com o A3 do delegatário, ir dentro
    do XML P da CENPROT. Medido em 01/12/2026: o de 25/11 ficou 5 dias sem
    A3, e a emissão também era um clique que se esquecia. **Emitir é regra**
    (`protesto_instrumento.emitir`: número do exercício, teor congelado, hash,
    fila de assinatura); **assinar continua com o titular** (decisão D4,
    01/12/2026: a pessoa assina o instrumento).

SÓ PROTESTO SELADO (decisão D2: o selo é a porta do ato)
    O ato sem selo não está concluído (CN-MA art. 130, § 2º), e o instrumento
    afirma que o ato existe. A rotina só emite o do protesto com selo; o sem
    selo fica na fila, e a rodada diz quantos são.

A MESMA RÉGUA DA TELA
    `protesto_instrumento.emitir_lote`, o «Emitir os marcados» da tela
    Instrumentos: uma transação por título, um que falha não derruba os
    outros, título que já tem instrumento não ganha segunda via, e o protesto
    do acervo do E-Ofício não entra (a rotina não o escolhe, e o lote o recusa
    sem afirmação). O texto ajustado da casa vale, como na tela.

AS TRAVAS
    - **Só em dia útil.**
    - **Teto por rodada** (`teto_por_rodada` nos parâmetros; de fábrica, 30):
      cada instrumento gasta um número do exercício.
    - **Sem «pode agir», só conta.**

O RELATO FALA EM NÚMEROS: título (id), número do instrumento. Nome fica no banco.
"""
from __future__ import annotations

from typing import Any

CODIGO = "PROTESTO_EMITIR_INSTRUMENTOS"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — instrumentos de protesto"
#: O `emitido_por` do instrumento.
EMITIDO_PELA_AUTOMACAO = "automação (instrumentos de protesto)"
PARAMETRO_DO_TETO = "teto_por_rodada"
TETO_DE_FABRICA = 30

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — emitir o instrumento dos protestos selados",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_instrumento_automacao.emitir_os_instrumentos",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 30,
                "janela": ["08:00", "18:00"]},
     "parametros": {PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Emite o instrumento de cada protesto lavrado e selado que ainda não o "
         "tem — o mesmo que «Emitir os marcados» da tela Instrumentos —, e o deixa "
         "na fila de assinatura com o A3. Não assina. Só emite com selo. Só em dia "
         "útil. Só emite com «pode agir»; desligada, conta.")},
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


def medir(con) -> dict:
    """Os protestos deste sistema que ainda não foram ao XML, pelo que falta.
    SÓ LÊ.

    `{"a_emitir": [titulo_id], "sem_selo": [titulo_id], "a_assinar":
    [titulo_id]}` — `a_emitir` é o selado sem instrumento; `sem_selo`, o sem
    instrumento e sem selo; `a_assinar`, o que tem instrumento sem o A3."""
    import protesto_instrumento as PI
    import protesto_retorno as PRE
    from bd_nativo import banco
    bd = banco(con)
    if not bd.tem_tabela("pt_instrumentos"):
        return {"a_emitir": [], "sem_selo": [], "a_assinar": []}
    linhas = bd.ler(
        f"""SELECT a.titulo_id,
                   MAX(CASE WHEN {PRE.SQL_ATO_SELADO} THEN 1 ELSE 0 END) AS selado
              FROM pt_atos a
             WHERE {PI._sql_do_protesto_que_espera_o_xml(bd)}
             GROUP BY a.titulo_id ORDER BY a.titulo_id""")
    medida: dict[str, list[int]] = {"a_emitir": [], "sem_selo": [], "a_assinar": []}
    for linha in linhas:
        tid = int(linha["titulo_id"])
        falta = PI.falta_do_titulo(con, tid)
        if falta == PI.FALTA_EMITIR:
            medida["a_emitir" if int(linha["selado"] or 0) else "sem_selo"].append(tid)
        elif falta == PI.FALTA_ASSINAR:
            medida["a_assinar"].append(tid)
    return medida


def _frase_da_fila(medida: dict) -> str:
    partes = []
    if medida["a_emitir"]:
        partes.append(f"{len(medida['a_emitir'])} protesto(s) selado(s) sem instrumento")
    if medida["sem_selo"]:
        partes.append(f"{len(medida['sem_selo'])} protesto(s) sem selo, que a rotina "
                      "não emite (quem sela é o escrevente)")
    if medida["a_assinar"]:
        partes.append(f"{len(medida['a_assinar'])} instrumento(s) esperando a "
                      "assinatura com o A3 em Protesto → Instrumentos")
    return "; ".join(partes)


def _maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _teto(contexto) -> int:
    try:
        n = int((contexto.parametros or {}).get(PARAMETRO_DO_TETO, TETO_DE_FABRICA))
    except (TypeError, ValueError):
        n = TETO_DE_FABRICA
    return max(0, n)


def _modelo_da_casa(con) -> str | None:
    """O texto ajustado da casa, como a tela; sem ele vale o padrão."""
    try:
        import modelos_da_casa as MODELOS
        return MODELOS.corpo_de(con, "PT_INSTRUMENTO_PROTESTO") or None
    except Exception:  # noqa: BLE001 — padrão
        return None


def emitir_os_instrumentos(contexto) -> dict:
    """O processo PROTESTO_EMITIR_INSTRUMENTOS. Emite (com «pode agir») e conta."""
    import protesto_instrumento as PI
    from ri_schema import eh_dia_util

    try:
        with contexto.db.connect() as con:
            medida = medir(con)
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a informar»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": (f"Não deu para ler a fila dos instrumentos: {erro}. "
                           "Confira em Protesto → Instrumentos.")[:600]}

    fila = _frase_da_fila(medida)
    achados = [{k: v} for k, v in medida.items() if v]
    if not fila:
        return {"situacao": "OK", "relato": "Nenhum protesto esperando instrumento.",
                "achados": [], "acoes": []}
    if not medida["a_emitir"]:
        return {"situacao": "AVISO", "relato": f"{_maiuscula(fila)}."[:600],
                "achados": achados, "acoes": []}
    if not contexto.pode_agir:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}. «Pode agir» está desligado: a rotina "
                           "só conta; ligue-o para ela emitir os dos selados.")[:600]}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}. Hoje ({contexto.hoje:%d/%m/%Y}) não é "
                           "dia útil: a rotina não emite.")[:600]}
    teto = _teto(contexto)
    escolhidos = medida["a_emitir"][:teto]
    if not escolhidos:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}. O teto por rodada é zero: a rotina "
                           "não emite.")[:600]}
    serventia = (contexto.setting("unit_name", "") or "").strip() or "Serventia"
    momento = contexto.agora.replace(microsecond=0).isoformat()  # o formato de `db.now()`
    try:
        r = PI.emitir_lote(contexto.db.transaction, escolhidos, serventia=serventia,
                           agora=momento, usuario=EMITIDO_PELA_AUTOMACAO,
                           modelo_de=_modelo_da_casa, robo=True)
    except PI.InstrumentoError as erro:
        return {"situacao": "ERRO", "erro": str(erro)[:500], "achados": achados,
                "acoes": [], "relato": f"{_maiuscula(fila)}. Não emitiu: {erro}"[:600]}

    acoes = []
    for feito in r["feitos"]:
        _log(contexto, "PROTESTO_INSTRUMENTO", "pt_instrumentos", feito.get("id"),
             {"titulo_id": feito["titulo_id"], "numero": feito.get("numero"),
              "ano": feito.get("ano"), "em_lote": True})
        acoes.append({"acao": "emitiu o instrumento (não assinado)",
                      "titulo_id": feito["titulo_id"], "instrumento_id": feito.get("id"),
                      "numero": f"{feito.get('numero')}/{feito.get('ano')}"})
    partes = []
    if acoes:
        partes.append(f"{len(acoes)} instrumento(s) emitido(s) agora, esperando a "
                      "assinatura com o A3 em Protesto → Instrumentos: "
                      + ", ".join(a["numero"] for a in acoes) + ".")
    if r["falharam"]:
        partes.append("Não emitido(s): " + "; ".join(
            f"título {f['titulo_id']}: {f['motivo']}" for f in r["falharam"]) + ".")
    restantes = len(medida["a_emitir"]) - len(escolhidos)
    if restantes:
        partes.append(f"{restantes} ficam para a próxima rodada (teto de {teto}).")
    resto = _frase_da_fila(dict(medida, a_emitir=[]))
    if resto:
        partes.append(_maiuscula(resto) + ".")
    inesperado = any("erro inesperado" in f["motivo"] for f in r["falharam"])
    # O emitido é AVISO: falta o titular assinar. ERRO só no inesperado.
    return {"situacao": "ERRO" if inesperado else "AVISO",
            "relato": " ".join(partes)[:600], "achados": achados, "acoes": acoes}
