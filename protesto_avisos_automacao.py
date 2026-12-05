"""OS AVISOS DE INTIMAÇÃO EMITIDOS SOZINHOS, PRONTOS PARA IMPRIMIR — PR012, fase 2 (PR7), 04/12/2026.

POR QUE EXISTE
    O aviso sai até o 1º dia útil depois do apontamento (CN-MA art. 919). Os
    28 avisos da remessa de 26/11/2026 só foram emitidos em 30/11, um a um. O
    lote de emissão (`protesto_emissao_lote`, 01/12/2026) juntou o clique; esta
    rotina dá o clique: emite o aviso de cada título apontado **limpo**, e o
    papel fica em Protesto → Avisos → «Emitir e imprimir», no quadro da
    impressão. **Imprimir e entregar continuam com gente** (decisão D4 do
    titular; o aviso é entregue pelo cartório, D10).

O QUE ELA EMITE: SÓ O CASO COMUM, PELA RÉGUA DO LOTE
    Título apontado, sem aviso, com o endereço inteiro e sem impedimento —
    sustação, pedido da CRA em aberto (a desistência pendente entra aqui),
    desistência registrada na ficha, pago por liquidação na CENPROT. Tudo o
    que pede decisão fica para a ficha, e a rodada conta. `emitir_um` confere
    tudo de novo, com o título preso, como pela tela.

AS TRAVAS
    - **Só em dia útil**: o aviso leva a data de hoje.
    - **Com a cobrança do aviso ligada, não emite**: o lote não a cria, e a
      tela pede que alguém diga que os avisos saem sem ela. A rodada avisa.
    - **Uma vez por título** (`protesto_passos`): emitir e o «feito» gravam na
      mesma transação. E `emitir_um` recusa o título que já tem aviso.
    - **Teto do dia** (`teto_do_dia`; de fábrica, o do lote: 50).
    - **Sem «pode agir», só conta.**

O RELATO FALA EM NÚMEROS: número do aviso, protocolo, id do título.
Nome de devedor fica no banco.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import protesto_emissao_lote as PELOTE
import protesto_passos as PP

CODIGO = "PROTESTO_EMITIR_AVISOS"
#: O passo em `pt_passos`; um por título (o primeiro aviso).
PASSO = "EMITIR_AVISO"
VERSAO = "primeiro-aviso"
#: Quem aparece em `pt_avisos.emitido_por`.
QUEM_EMITE = "automação (avisos do protesto)"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — avisos do protesto"
TETO_DE_FABRICA = PELOTE.LIMITE

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — emitir os avisos de intimação dos apontados",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_avisos_automacao.emitir_os_avisos",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 30,
                "janela": ["08:00", "17:00"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Emite o aviso de intimação de cada título apontado sem aviso, com o "
         "endereço inteiro e sem impedimento — o mesmo que «Emitir e imprimir» —, "
         "para o escrevente só imprimir e entregar. O que pede decisão fica para a "
         "ficha. Não imprime, não sela, não cobra; com a cobrança do aviso ligada, "
         "não emite. Só em dia útil. Só emite com «pode agir»; desligada, conta.")},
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


def _pagos(con) -> dict[int, str]:
    import cenprot_conferencia as CCONF
    return CCONF.pagos_por_liquidacao(con)


def medir(con, hoje: str, pagos: dict[int, str]) -> dict:
    """O que o lote emitiria, e o que fica para a ficha. SÓ LÊ."""
    limpos, para_a_ficha = [], []
    for t in PELOTE.a_emitir(con, hoje, pagos):
        (para_a_ficha if t["faltas"] or t["impedimentos"] else limpos).append(t)
    return {"limpos": limpos, "para_a_ficha": para_a_ficha}


def _emitir_um(contexto, titulo: dict, *, teto: int | None,
               pagos: dict[int, str]) -> dict:
    """O aviso de um título. ESCREVE (no banco; nada sai da casa)."""
    import protesto as PT
    import protesto_aviso as AV
    from serventia import dados as dados_serventia

    agora: datetime = contexto.agora
    momento = agora.replace(microsecond=0).isoformat()   # o formato de `db.now()`
    tid = int(titulo["titulo_id"])
    quem = f"protocolo {titulo.get('protocolo') or '—'} (título {tid})"
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=tid,
                           versao=VERSAO, teto=teto, agora=agora, quem=QUEM_EMITE)
    if not passo["pode"]:
        return {"emitiu": False, "motivo": f"{quem}: {passo['motivo']}"}
    chave = passo["chave"]
    try:
        # EMITIR E O «FEITO» NA MESMA TRANSAÇÃO. `emitir_um` confere tudo de
        # novo e monta o papel: o aviso que não se imprime não se emite.
        with contexto.db.transaction() as con:
            r = PELOTE.emitir_um(con, tid, hoje=contexto.hoje.isoformat(),
                                 agora=momento, sv=dados_serventia(contexto.db.get_settings),
                                 usuario=QUEM_EMITE, pagos=pagos)
            PP.terminar(con, chave, PP.FEITO, agora=agora,
                        resultado=f"aviso {r['numero']}/{r['ano']}",
                        referencia=str(r["aviso_id"]))
    except (AV.AvisoError, PT.ProtestoError) as erro:
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=agora, resultado=str(erro))
        return {"emitiu": False, "falhou": True, "motivo": f"{quem}: {erro}"}
    except Exception as erro:  # noqa: BLE001 — a transação também se desfez
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=agora,
                        resultado=f"{type(erro).__name__}: {erro}")
        return {"emitiu": False, "falhou": True, "inesperado": True,
                "motivo": f"{quem}: {type(erro).__name__}: {erro}"}
    _log(contexto, "PROTESTO_AVISO", "pt_avisos", r["aviso_id"],
         {"titulo_id": tid, "numero": r["numero"], "ano": r["ano"], "em_lote": True})
    return {"emitiu": True, "acao": {
        "acao": "emitiu o aviso (não impresso)", "titulo_id": tid,
        "protocolo": titulo.get("protocolo"), "aviso_id": r["aviso_id"],
        "aviso": f"{r['numero']}/{r['ano']}"}}


def _frase(medida: dict) -> str:
    partes = []
    if medida["limpos"]:
        partes.append(f"{len(medida['limpos'])} título(s) apontado(s) sem aviso, "
                      "prontos para o lote")
    if medida["para_a_ficha"]:
        partes.append(f"{len(medida['para_a_ficha'])} título(s) sem aviso que pedem "
                      "decisão na ficha (endereço incompleto ou impedimento)")
    return "; ".join(partes)


def emitir_os_avisos(contexto) -> dict:
    """O processo PROTESTO_EMITIR_AVISOS. Emite (com «pode agir») e conta."""
    from ri_schema import eh_dia_util

    hoje = contexto.hoje.isoformat()
    try:
        with contexto.db.connect() as con:
            pagos = _pagos(con)
            medida = medir(con, hoje, pagos)
            cobranca = PELOTE.cobranca_vai_com_o_aviso(con)
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a emitir»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": (f"Não deu para ler os apontados sem aviso: {erro}. "
                           "Confira em Protesto → Avisos.")[:600]}

    frase = _frase(medida)
    achados = ([{"limpos": [int(t["titulo_id"]) for t in medida["limpos"]]}]
               if medida["limpos"] else [])
    if medida["para_a_ficha"]:
        achados.append({"para_a_ficha": [int(t["titulo_id"]) for t in medida["para_a_ficha"]]})
    if not frase:
        return {"situacao": "OK", "relato": "Nenhum título apontado esperando aviso.",
                "achados": [], "acoes": []}
    frase = frase[:1].upper() + frase[1:]
    if not medida["limpos"]:
        return {"situacao": "AVISO", "relato": f"{frase}."[:600],
                "achados": achados, "acoes": []}
    if not contexto.pode_agir:
        return {"situacao": "AVISO",
                "relato": (f"{frase}. «Pode agir» está desligado: a rotina só conta; "
                           "ligue-o para ela emitir os avisos.")[:600],
                "achados": achados, "acoes": []}
    if cobranca:
        return {"situacao": "AVISO",
                "relato": (f"{frase}. A cobrança que vai com o aviso está ligada, e a "
                           "rotina não a cria: emita pela tela «Emitir e imprimir».")[:600],
                "achados": achados, "acoes": []}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO",
                "relato": (f"{frase}. Hoje ({contexto.hoje:%d/%m/%Y}) não é dia útil: "
                           "a rotina não emite aviso com data de dia sem expediente.")[:600],
                "achados": achados, "acoes": []}

    teto = PP.teto_do_processo(contexto.processo)
    acoes, nao, inesperados = [], [], 0
    for titulo in medida["limpos"]:
        feito = _emitir_um(contexto, titulo, teto=teto, pagos=pagos)
        if feito["emitiu"]:
            acoes.append(feito["acao"])
        else:
            nao.append(feito["motivo"])
            inesperados += 1 if feito.get("inesperado") else 0
    partes = []
    if acoes:
        partes.append(f"Emitido(s) agora {len(acoes)} aviso(s): "
                      + ", ".join(a["aviso"] for a in acoes)
                      + ". Imprima em Protesto → Avisos → «Emitir e imprimir».")
    if nao:
        partes.append("Não emitido(s): " + "; ".join(nao) + ".")
    if medida["para_a_ficha"]:
        partes.append(f"{len(medida['para_a_ficha'])} título(s) ficam para a ficha.")
    # ERRO SÓ NA FALHA INESPERADA. O aviso emitido também é aviso: falta
    # imprimir e entregar.
    situacao = "ERRO" if inesperados else "AVISO"
    return {"situacao": situacao, "relato": " ".join(partes)[:600],
            "achados": achados, "acoes": acoes}
