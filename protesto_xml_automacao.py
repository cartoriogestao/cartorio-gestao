"""O XML DIÁRIO DA CENPROT PRONTO SEM O CLIQUE — PR012, fase 2, 09/12/2026.

POR QUE EXISTE
    O ato lavrado num dia vai à CENPROT no XML do mesmo dia (art. 4º da
    Resolução n. 1 do IEPTB-BR): P para os protestos, D para pago, retirado e
    cancelado. Medido em 01/12/2026: o P chegou a atrasar 5 dias úteis, e houve
    protesto sem XML nenhum. Gerar o arquivo é regra pura — a fila e a montagem
    já moram em `protesto_cenprot_xml` —; quem esquecia era o clique.

    Esta rotina dá o clique de «Gerar» da tela «XML da CENPROT». **Subir o
    arquivo no portal continua com o escrevente** (decisão D9 do titular,
    02/12/2026: a API da CENPROT não tem caminho para o XML diário), com o
    comprovante de sempre. O roteiro já cobra o arquivo sem comprovante.

A MESMA RÉGUA DA TELA
    `protesto_cenprot_xml.gerar`: só entra o ato pronto — o P com o
    instrumento assinado no A3, o apresentante cadastrado, a chave da Central;
    o que falta fica fora **com o motivo**, na mesma tela, e a rodada conta.
    Cada ato vai a UM arquivo só: a marca (`cenprot_xml_id`) se grava na mesma
    transação do arquivo, sob a trava da sequência. Duas rodadas, ou a rodada
    e a tela ao mesmo tempo, não levam o mesmo ato duas vezes.

    O arquivo gerado e ainda sem comprovante pode ser recusado pela tela, que
    devolve os atos à fila (`recusar_arquivo`), como o gerado à mão.

AS TRAVAS
    - **Só em dia útil**: o arquivo leva a data de hoje, como pela tela.
    - **Sem «pode agir», só conta.**
    - Sem os códigos da casa (IBGE da UF, do município e da serventia), não
      gera: a rodada é ERRO com a frase de onde se informa.

O RELATO FALA EM NÚMEROS: letra, arquivo, quantos títulos. Nome fica no banco.
"""
from __future__ import annotations

from typing import Any

CODIGO = "PROTESTO_GERAR_XML_CENPROT"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — XML diário da CENPROT"
#: O `gerado_por` do arquivo: a tela mostra quem gerou.
GERADO_PELA_AUTOMACAO = "automação (XML da CENPROT)"
#: Até quando o arquivo do dia sobe (Resolução n. 1 do IEPTB-BR).
HORA_LIMITE = "23:59"
LETRAS = ("P", "D")
NOME_DA_LETRA = {"P": "protesto(s)", "D": "pago(s), retirado(s) ou cancelado(s)"}

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — gerar o XML diário da CENPROT (P e D)",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_xml_automacao.gerar_os_xml",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["11:00", "16:00"]},
     "descricao": (
         "Gera o XML P (protestos com o instrumento assinado) e o D (pagos, "
         "retirados e cancelados) do que está pronto — o mesmo que «Gerar» da tela "
         "XML da CENPROT —, para o escrevente só baixar, subir no portal até as "
         "23h59 e anexar o comprovante. Não sobe nada. Só em dia útil. Só gera com "
         "«pode agir»; desligada, conta.")},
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


def _abrir_acervo(contexto):
    """O acervo do E-Ofício em só leitura, ou None — como a tela
    (`_acervo_se_houver`). É dele o registro da CRA dos títulos de antes da
    virada; sem ele, esses ficam fora com o motivo."""
    import acervo_carga as AC
    try:
        return AC.abrir_acervo(contexto.pasta_dados / AC.NOME_ACERVO)
    except AC.CargaError:
        return None


def medir(con, *, acervo=None) -> dict:
    """O que espera o XML, por letra: `{letra: {"entram": n, "fora": [motivos]}}`.
    SÓ LÊ (a mesma `pendentes` da tela)."""
    import protesto_cenprot_xml as PCXML
    medida = {}
    for letra in LETRAS:
        lista = PCXML.pendentes(con, letra, acervo=acervo)
        medida[letra] = {"entram": len(lista["entram"]),
                         "fora": [str(f.get("motivo") or "") for f in lista["fora"]]}
    return medida


def _frase_de_fora(medida: dict) -> str:
    partes = []
    for letra in LETRAS:
        fora = medida[letra]["fora"]
        if not fora:
            continue
        primeiro = fora[0].strip().rstrip(".")
        partes.append(f"{len(fora)} ato(s) do {letra} esperam o que falta "
                      f"(o primeiro: {primeiro[:140]})")
    return "; ".join(partes)


def _frase_da_fila(medida: dict) -> str:
    prontos = [f"{medida[l]['entram']} {NOME_DA_LETRA[l]} prontos para o {l}"
               for l in LETRAS if medida[l]["entram"]]
    fora = _frase_de_fora(medida)
    return "; ".join([p for p in ("; ".join(prontos), fora) if p])


def _maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _identidade(contexto) -> tuple[str, dict]:
    """A UF e os códigos da casa, como a tela. Levanta `CenprotError`."""
    import protesto_cenprot as PCEN
    config = {k: contexto.setting(k, "") for k in
              ("ibge_uf", "ibge_municipio", "ibge_cartorio")}
    casa = PCEN.identidade_da_casa(config)
    return (str(contexto.setting("ri_uf", "") or "MA").strip(), casa)


def _gerar_uma_letra(contexto, letra: str, *, uf: str, casa: dict, acervo) -> dict:
    """O arquivo de uma letra. ESCREVE (no banco; nada sai da casa).

    Devolve `{"gerou": bool, "acao" | "motivo", "inesperado"?}`."""
    import protesto_cenprot_xml as PCXML
    momento = contexto.agora.replace(microsecond=0).isoformat()  # o formato de `db.now()`
    try:
        with contexto.db.transaction() as con:
            feito = PCXML.gerar(con, letra, uf=uf, dia=contexto.hoje.isoformat(),
                                agora=momento, usuario=GERADO_PELA_AUTOMACAO,
                                acervo=acervo, **casa)
    except PCXML.CenprotXmlError as erro:
        # «Não há ato pronto» depois da medida: a tela gerou no meio. A
        # transação se desfez; nada foi gravado.
        return {"gerou": False, "motivo": f"{letra}: {erro}"}
    except Exception as erro:  # noqa: BLE001 — a transação também se desfez
        return {"gerou": False, "inesperado": True,
                "motivo": f"{letra}: {type(erro).__name__}: {erro}"}
    _log(contexto, "PROTESTO_CENPROT_XML_GERADO", "pt_cenprot_xml", feito["id"],
         {"arquivo": feito["nome"], "titulos": feito["titulos"]})
    return {"gerou": True,
            "acao": {"acao": "gerou o XML (não subiu ao portal)", "letra": letra,
                     "xml_id": feito["id"], "arquivo": feito["nome"],
                     "titulos": feito["titulos"], "fora": len(feito["fora"])}}


def gerar_os_xml(contexto) -> dict:
    """O processo PROTESTO_GERAR_XML_CENPROT. Gera (com «pode agir») e conta."""
    from ri_schema import eh_dia_util

    acervo = _abrir_acervo(contexto)
    try:
        return _rodar(contexto, acervo, eh_dia_util)
    finally:
        if acervo is not None:
            acervo.close()


def _rodar(contexto, acervo, eh_dia_util) -> dict:
    try:
        with contexto.db.connect() as con:
            medida = medir(con, acervo=acervo)
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a informar»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": (f"Não deu para ler a fila do XML da CENPROT: {erro}. "
                           "Confira em Protesto → XML da CENPROT.")[:600]}

    achados = [{"letra": l, "prontos": medida[l]["entram"], "fora": len(medida[l]["fora"])}
               for l in LETRAS if medida[l]["entram"] or medida[l]["fora"]]
    fila = _frase_da_fila(medida)
    prontos = [l for l in LETRAS if medida[l]["entram"]]
    if not fila:
        return {"situacao": "OK", "relato": "Nenhum ato esperando o XML da CENPROT.",
                "achados": [], "acoes": []}
    if not prontos:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}. Veja o motivo de cada um em Protesto → "
                           "XML da CENPROT.")[:600]}
    if not contexto.pode_agir:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}. «Pode agir» está desligado: a rotina "
                           "só conta; ligue-o para ela gerar o arquivo.")[:600]}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}. Hoje ({contexto.hoje:%d/%m/%Y}) não é "
                           "dia útil: a rotina não gera arquivo com data de dia sem "
                           "expediente.")[:600]}
    try:
        uf, casa = _identidade(contexto)
    except Exception as erro:  # noqa: BLE001 — CenprotError traz a frase de balcão
        return {"situacao": "ERRO", "erro": str(erro)[:500], "achados": achados,
                "acoes": [], "relato": (f"{_maiuscula(fila)}. Não gerou: {erro}")[:600]}

    acoes, nao, inesperados = [], [], 0
    for letra in prontos:
        feito = _gerar_uma_letra(contexto, letra, uf=uf, casa=casa, acervo=acervo)
        if feito["gerou"]:
            acoes.append(feito["acao"])
        else:
            nao.append(feito["motivo"])
            inesperados += 1 if feito.get("inesperado") else 0
    partes = []
    if acoes:
        partes.append(
            "Gerado(s) agora, à espera de subir no portal da CENPROT até as "
            f"{HORA_LIMITE} com o comprovante: " + "; ".join(
                f"{a['arquivo']} (#{a['xml_id']}), {a['titulos']} título(s)"
                for a in acoes) + ". Baixe em Protesto → XML da CENPROT.")
    if nao:
        partes.append("Não gerado(s): " + "; ".join(nao) + ".")
    fora = _frase_de_fora(medida)
    if fora:
        partes.append(_maiuscula(fora) + ".")
    # O arquivo gerado é AVISO: falta alguém subi-lo. ERRO só no inesperado.
    return {"situacao": "ERRO" if inesperados else "AVISO",
            "relato": " ".join(partes)[:600], "achados": achados, "acoes": acoes}
