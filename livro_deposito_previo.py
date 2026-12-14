"""O Livro de Controle de Depósito Prévio — arts. 188, III, e 195 a 202 do Código
de Normas do MA.

POR QUE EXISTE (LG08, 19/10/2026)
    «No Livro de Controle de Depósito Prévio, o delegatário deverá indicar, no
    mínimo: I - o número do protocolo do título ou do pedido de serviço; II - a
    data do depósito; III - o valor depositado; IV - a data da conversão do
    depósito em emolumentos, com a identificação do ato praticado; V - a data
    da devolução do valor depositado, com a justificativa, quando o ato não for
    praticado; e VI - a descrição completa do orçamento, inclusive seus
    acréscimos» (art. 198).

    O depósito já existe — Caixa → Depósito prévio (`cx_depositos`) —, mas
    como CADASTRO DE SALDO. Medido em 19/10/2026: usar o depósito só baixa o
    saldo (e lança no caixa SE o caixa estiver aberto); devolver acrescenta a
    data e o motivo ao fim da `observacao`. Não há coluna para a data da
    conversão nem para a da devolução, e o orçamento é, no máximo, um item do
    catálogo.

LER, E NÃO MUDAR O CAIXA
    Este módulo NÃO muda o caixa: muda-lo é outra conversa (regra de dinheiro
    que já entrou, e telas que três atribuições usam). Ele monta o livro com o
    que existe — o cadastro e o RASTRO: cada uso e cada devolução feitos pela
    tela gravam `DEPOSITO_PREVIO_USADO` / `DEPOSITO_PREVIO_DEVOLVIDO` em
    `audit_logs`, com a data, o valor e o protocolo ou o motivo, ainda que o
    caixa esteja fechado; o débito que o selo faz no depósito do protocolo
    fica em `cx_deposito_usos` (LT06). E diz, depósito a depósito, o que falta para o art.
    198 — em vez de imprimir a coluna vazia como se estivesse cheia.

    O que o rastro não explica (depósito trazido do E-Ofício, uso anterior ao
    rastro) aparece como DIFERENÇA: valor depositado, menos o convertido, menos
    o devolvido, contra o saldo do cadastro.

O ORÇAMENTO (LD06, 21/10/2026)
    O depósito passou a guardar o orçamento congelado no dia em que entrou —
    os itens com os emolumentos e cada fundo (`caixa_depositos.
    orcamento_do_deposito`) —, e a coluna VI o lê. O depósito de antes disso
    continua com a falta dita por extenso.

Só LÊ. PostgreSQL nativo, pelo `bd_nativo`.
"""
from __future__ import annotations

import json
import re
from typing import Any

import caixa_depositos as DEP
from bd_nativo import banco
from caixa_schema import centavos, reais

USADO, DEVOLVIDO = "DEPOSITO_PREVIO_USADO", "DEPOSITO_PREVIO_DEVOLVIDO"


def _detalhes(texto: Any) -> dict:
    try:
        lido = json.loads(texto or "{}")
    except (TypeError, ValueError):
        return {}
    return lido if isinstance(lido, dict) else {}


# ------------------------------------------------- a identificação do ato
#
# «IV - a data da conversão do depósito em emolumentos, COM A IDENTIFICAÇÃO DO
#  ATO PRATICADO» (art. 198). O rastro guarda a tabela e o id da linha, que só
#  o banco entende: o livro dizia «ato nt_atos nº 121» e «prenotação do RI nº
#  3» para a prenotação 5003 (D1 da verificação do PR #607, 01/12/2026). Aqui o
#  id vira o que está escrito no ato: matrícula e R/AV, livro e folha, número
#  da certidão; o balcão, que não tem número próprio, sai pelo selo. O id
#  interno não aparece em lugar nenhum.

#: Atos com número e ano próprios: tabela -> como se chama.
_NUMERO_E_ANO = {
    "ri_certidoes": "Certidão do RI", "rc_certidoes": "Certidão do Registro Civil",
    "at_certidoes": "Certidão", "nt_certidoes": "Certidão de Notas",
    "pt_certidoes": "Certidão de Protesto",
    "rg_notificacao_certidoes": "Certidão de notificação",
    "hc_habilitacoes": "Habilitação de casamento",
    "rg_livros_contabeis": "Autenticação de livro", "nt_publicas_formas": "Pública forma",
}

_ATOS_DE_LIVRO = {"pt_atos": "Protesto", "rc_atos": "Registro Civil", "rg_atos": "RCPJ/RTD"}


def _onde(livro: Any, folha: Any, *, termo: Any = None, ordem: Any = None) -> str:
    """«, Livro 12, folha 34v, termo 5», só com o que houver."""
    return "".join(f", {nome} {valor}" for nome, valor in (
        ("Livro", livro), ("folha", folha), ("termo", termo), ("nº de ordem", ordem))
        if str(valor or "").strip())


def _nome_do_tipo(tipo: Any) -> str:
    return str(tipo or "Ato").strip().replace("_", " ").capitalize()


def _identificar(bd, tabela: str, ids: list[int]) -> dict[int, str]:
    """id -> o ato por extenso, para uma tabela de `TABELAS_DE_ATO`. Só LÊ.

    O nome da tabela vem da lista fechada do código, e nunca do banco.
    """
    import ato_selado as AS
    from notas_schema import TIPOS_ATO
    if tabela not in AS.TABELAS_DE_ATO or not bd.tem_tabela(tabela):
        return {}
    if tabela == "ri_atos":
        return {int(r["id"]): f"matrícula {r['mat']}, {str(r['tipo'] or '').upper()}-"
                              f"{int(r['numero'] or 0):02d}"
                for r in bd.ler("""SELECT a.id, a.tipo, a.numero, m.numero AS mat
                                     FROM ri_atos a JOIN ri_matriculas m ON m.id = a.matricula_id
                                    WHERE a.id = ANY(%s) ORDER BY a.id""", (ids,))}
    if tabela == "ri_matriculas":
        return {int(r["id"]): f"matrícula {r['numero']}, abertura" for r in bd.ler(
            "SELECT id, numero FROM ri_matriculas WHERE id = ANY(%s) ORDER BY id", (ids,))}
    if tabela == "ri_protocolos":
        return {int(r["id"]): f"prenotação {r['numero']}/{r['livro'] or '1A'}" for r in bd.ler(
            "SELECT id, numero, livro FROM ri_protocolos WHERE id = ANY(%s) ORDER BY id", (ids,))}
    if tabela == "ra_atos":
        return {int(r["id"]): f"Livro {r['livro'] or '3'}, registro {r['reg']}, "
                              f"{str(r['tipo'] or '').upper()}-{int(r['numero'] or 0):02d}"
                for r in bd.ler("""SELECT a.id, a.tipo, a.numero, r.numero AS reg, r.livro
                                     FROM ra_atos a JOIN ra_registros r ON r.id = a.registro_id
                                    WHERE a.id = ANY(%s) ORDER BY a.id""", (ids,))}
    if tabela == "nt_atos":
        # Sem livro ainda (minuta) não há número que o identifique, e o livro o diz.
        return {int(r["id"]): (TIPOS_ATO.get(str(r["tipo"] or "").upper())
                               or _nome_do_tipo(r["tipo"]))
                + (_onde(r["livro"], r["folha"], termo=r["termo"])
                   if r["livro"] else ", ainda sem livro e folha")
                for r in bd.ler("""SELECT id, tipo, livro, folha, termo FROM nt_atos
                                    WHERE id = ANY(%s) ORDER BY id""", (ids,))}
    if tabela in _ATOS_DE_LIVRO:
        return {int(r["id"]): f"{_ATOS_DE_LIVRO[tabela]}: {_nome_do_tipo(r['tipo']).lower()}"
                + _onde(r["livro"], r["rotulo"] or r["folha"], ordem=r["numero_ordem"])
                for r in bd.ler(
                    f"""SELECT a.id, a.tipo, a.folha, a.rotulo, a.numero_ordem,
                               l.numero AS livro
                          FROM {tabela} a LEFT JOIN nu_livros l ON l.id = a.livro_id
                         WHERE a.id = ANY(%s) ORDER BY a.id""", (ids,))}
    if tabela in _NUMERO_E_ANO:
        return {int(r["id"]): f"{_NUMERO_E_ANO[tabela]} nº {r['numero']}/{r['ano']}"
                for r in bd.ler(f"""SELECT id, numero, ano FROM {tabela}
                                     WHERE id = ANY(%s) AND numero IS NOT NULL
                                     ORDER BY id""", (ids,))}
    nome = AS.TABELAS_DE_ATO[tabela]
    if not bd.tem_coluna(tabela, "selo"):
        return {i: nome for i in ids}
    return {int(r["id"]): nome + (f", selo {r['selo']}" if str(r["selo"] or "").strip() else "")
            for r in bd.ler(f"SELECT id, selo FROM {tabela} WHERE id = ANY(%s) ORDER BY id",
                            (ids,))}


def identificar_atos(bd, pares) -> dict[tuple[str, int], str]:
    """(tabela, id) -> o ato por extenso. O ato que não se acha diz isso, e não
    some: a conversão foi amarrada a um ato. Só LÊ."""
    por_tabela: dict[str, set[int]] = {}
    for tabela, ato_id in pares:
        por_tabela.setdefault(str(tabela), set()).add(int(ato_id))
    saida = {}
    for tabela, ids in sorted(por_tabela.items()):
        achados = _identificar(bd, tabela, sorted(ids))
        for i in ids:
            saida[(tabela, i)] = achados.get(i) or "ato não localizado no cadastro"
    return saida


def _movimentos(bd) -> dict[int, list[dict]]:
    """Os usos e as devoluções do rastro, por depósito, na ordem em que
    aconteceram."""
    saida: dict[int, list[dict]] = {}
    for x in bd.ler(
            """SELECT ts, action, entity_id, details FROM audit_logs
                WHERE entity_type = 'DEPOSITO' AND action IN (%s, %s)
                  AND entity_id IS NOT NULL
                ORDER BY ts, id""", (USADO, DEVOLVIDO)):
        d = _detalhes(x["details"])
        if x["action"] == USADO:
            mov = {"tipo": "CONVERSAO", "data": str(x["ts"])[:10],
                   "valor": centavos(d.get("usado")),
                   "protocolo": str(d.get("protocolo") or "").strip()}
        else:
            mov = {"tipo": "DEVOLUCAO", "data": str(x["ts"])[:10],
                   "valor": centavos(d.get("valor")),
                   "motivo": str(d.get("motivo") or "").strip()}
        saida.setdefault(int(x["entity_id"]), []).append(mov)
    for deposito, movs in _debitos_do_selo(bd).items():
        saida.setdefault(deposito, []).extend(movs)
    for movs in saida.values():
        movs.sort(key=lambda m: m["data"])
    return saida


def _debitos_do_selo(bd) -> dict[int, list[dict]]:
    """As conversões que quitam item: o selo, o quadro «Selo e caixa» e, desde
    o LD06, o «usar» da tela do caixa com o protocolo. Só LÊ.

    A TELA DO CAIXA NÃO É O ÚNICO LUGAR QUE CONVERTE O DEPÓSITO (LT06,
    20/10/2026). O selo pago e o quadro «Para selar este ato falta» quitam o
    item com o depósito do protocolo (`caixa_depositos.pagar_item`), e o
    rastro desse débito é `cx_deposito_usos` — com a data, o valor, o
    protocolo, o item e o ato —, e não `audit_logs`. Sem lê-lo, o livro
    mostrava a conversão como dinheiro que «saiu do saldo sem uso nem
    devolução», e o art. 198, IV, ficava sem a data e sem o ato.

    O estorno de uma reserva do selo que não saiu é a linha de valor NEGATIVO
    (`ato_selado._devolver_ao_deposito`): entra com o sinal, e a soma dos
    usos chega ao saldo do cadastro. A volta do SELO CANCELADO (F016,
    `selo_credito.devolver_ao_caixa`) é a mesma linha negativa, e o livro diz
    qual das duas foi pelo motivo gravado nela.
    """
    if not bd.tem_tabela("cx_deposito_usos"):
        return {}
    saida: dict[int, list[dict]] = {}
    usos = bd.ler(
            """SELECT u.deposito_id, u.valor_centavos, u.criado_em, u.tabela, u.ato_id,
                      u.motivo, p.numero AS protocolo_numero, i.codigo_ato
                 FROM cx_deposito_usos u
                 LEFT JOIN cx_protocolos p ON p.id = u.protocolo_id
                 LEFT JOIN cx_protocolo_atos i ON i.id = u.item_id
                ORDER BY u.criado_em, u.id""")
    atos = identificar_atos(bd, {(u["tabela"], u["ato_id"]) for u in usos
                                 if u["tabela"] and u["ato_id"] is not None})
    for u in usos:
        ato = []
        if u["codigo_ato"]:
            ato.append(f"item {u['codigo_ato']}")
        if u["tabela"] and u["ato_id"] is not None:
            ato.append(atos[(str(u["tabela"]), int(u["ato_id"]))])
        if int(u["valor_centavos"] or 0) < 0:
            selo_cancelado = re.search(r"selo (\S+) cancelado", str(u["motivo"] or ""))
            ato.append(f"volta do selo {selo_cancelado.group(1)} cancelado (crédito do "
                       f"protocolo)" if selo_cancelado
                       else "estorno do selo que não saiu")
        saida.setdefault(int(u["deposito_id"]), []).append({
            "tipo": "CONVERSAO", "data": str(u["criado_em"])[:10],
            "valor": int(u["valor_centavos"] or 0),
            "protocolo": str(u["protocolo_numero"] or "").strip(),
            "ato": ", ".join(ato)})
    return saida


def livro(con, *, ano: Any = None) -> dict:
    """O livro: um depósito por linha, com as seis colunas do art. 198 e o que
    falta em cada uma. Só LÊ."""
    bd = banco(con)
    filtro, params = "", ()
    # Só quatro dígitos ASCII: `isdigit()` aceitava «²», e o `int()` estourava.
    if re.fullmatch(r"[0-9]{4}", str(ano or "").strip()):
        filtro, params = " WHERE d.data >= %s AND d.data < %s", (
            f"{int(ano):04d}-01-01", f"{int(ano) + 1:04d}-01-01")
    depositos = bd.ler(
        """SELECT d.*, p.numero AS protocolo_numero, s.descricao AS servico_descricao,
                  r.numero AS ri_numero, r.livro AS ri_livro
             FROM cx_depositos d
             LEFT JOIN cx_protocolos p ON p.id = d.protocolo_id
             LEFT JOIN ri_protocolos r ON r.id = d.ri_protocolo_id
             LEFT JOIN cx_servicos s ON s.codigo = d.servico_codigo""" + filtro
        + " ORDER BY d.data, d.id", params)
    movimentos = _movimentos(bd)
    de_notas = identificar_atos(bd, {("nt_atos", d["nt_ato_id"]) for d in depositos
                                     if d["nt_ato_id"]})
    linhas = []
    for d in depositos:
        movs = movimentos.get(int(d["id"]), [])
        conversoes = [m for m in movs if m["tipo"] == "CONVERSAO"]
        devolucoes = [m for m in movs if m["tipo"] == "DEVOLUCAO"]
        valor, saldo = centavos(d["valor"]), centavos(d["saldo"])
        # O NÚMERO É O DO LIVRO 1-A, COMO NO CAIXA («Título 5003/1A»), e nunca o
        # id da linha; a chave interna só serve para casar dois depósitos do
        # mesmo vínculo, e não se imprime.
        titulo = (f"Título {d['ri_numero']}/{d['ri_livro'] or '1A'} - RI"
                  if d["ri_numero"] is not None else "")
        do_ato = (f"Notas: {de_notas[('nt_atos', int(d['nt_ato_id']))]}"
                  if d["nt_ato_id"] else "")
        protocolo = d["protocolo_numero"] or titulo or do_ato
        vinculo = (str(d["protocolo_numero"]).strip() if d["protocolo_numero"]
                   else f"ri:{d['ri_protocolo_id']}" if titulo
                   else f"nt:{d['nt_ato_id']}" if do_ato else "")
        referencias = [str(x) for x in (
            d["protocolo_numero"], titulo, do_ato,
            *((d["ri_numero"], f"{d['ri_numero']}/{d['ri_livro'] or '1A'}") if titulo else ()))
            if x]
        # O ORÇAMENTO CONGELADO NO DEPÓSITO (LD06): os itens com os fundos — os
        # acréscimos do art. 198, VI. O depósito de antes dele (ou o que entrou
        # sem serviço nem protocolo) continua dizendo a falta, e o que tem só
        # o nome do serviço mostra o nome, sem fingir que é o orçamento.
        congelado = DEP.orcamento_gravado(d)
        orcamento_linhas = DEP.linhas_do_orcamento(congelado)
        orcamento = ("; ".join(orcamento_linhas) if orcamento_linhas
                     else d["servico_descricao"] or "")
        faltas = []
        if not protocolo:
            faltas.append("I — o depósito não aponta protocolo nem pedido de serviço")
        if not congelado:
            faltas.append("VI — orçamento só pelo serviço; os acréscimos não são guardados"
                          if orcamento else
                          "VI — sem orçamento: o cadastro não aponta nem o serviço")
        elif not int((congelado.get("soma") or {}).get("total_centavos") or 0):
            faltas.append("VI — o orçamento guardado não tem valor")
        if any(not m["protocolo"] for m in conversoes):
            faltas.append("IV — conversão sem a identificação do ato praticado")
        if any(not m["motivo"] for m in devolucoes):
            faltas.append("V — devolução sem justificativa")
        explicado = valor - sum(m["valor"] for m in movs)
        diferenca = explicado - saldo
        if diferenca:
            faltas.append(
                f"IV/V — R$ {reais(diferenca)} saíram do saldo sem uso nem "
                f"devolução no rastro (depósito anterior ao rastro ou trazido "
                f"do E-Ofício)")
        linhas.append({
            "id": int(d["id"]), "numero": d["numero"] or f"id {d['id']}",
            "data": d["data"], "depositante": d["depositante"],
            "protocolo": protocolo, "vinculo": vinculo, "referencias": referencias,
            "valor": valor, "saldo": saldo,
            "conversoes": conversoes, "devolucoes": devolucoes,
            "orcamento": orcamento, "orcamento_linhas": orcamento_linhas,
            "encerrado": bool(d["encerrado"]),
            "diferenca": diferenca, "faltas": faltas,
        })
    return {"linhas": linhas, **totais(linhas)}


def totais(linhas: list[dict]) -> dict:
    """Os totais das linhas dadas. Só calcula.

    Uma conta só para a tela, o relatório, a planilha e o papel (F015): o
    recorte do período muda as LINHAS, e nunca a forma de somar.
    """
    return {
        "total_depositado": sum(x["valor"] for x in linhas),
        "total_convertido": sum(m["valor"] for x in linhas for m in x["conversoes"]),
        "total_devolvido": sum(m["valor"] for x in linhas for m in x["devolucoes"]),
        "total_diferenca": sum(x["diferenca"] for x in linhas),
        "saldo": sum(x["saldo"] for x in linhas),
        "com_falta": sum(1 for x in linhas if x["faltas"]),
    }
