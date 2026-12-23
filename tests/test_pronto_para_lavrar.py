"""A confirmação do boleto só quita automaticamente um protocolo pronto."""
from __future__ import annotations

import json
import re

import pytest

import caixa_protocolo as CXP
import cobranca as CB
from bd_nativo import banco
from tests.test_pagamento_dividido import AGORA, CARIMBO, HOJE, PAGADOR, _ler, _token

VALORES_ITENS = (420000, 2100, 20800, 10200, 10100, 13400, 10200, 10100, 8100)
TOTAL = sum(VALORES_ITENS)


@pytest.fixture
def protocolo(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        p = CXP.abrir(con, data_abertura=HOJE.isoformat(), agora=CARIMBO,
                      atribuicao="RI", interessado="Pessoa Exemplo")
        pid = p["protocolo_id"]
        for valor in VALORES_ITENS:
            banco(con).escrever(
                """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, valor_total)
                   VALUES (%s, 'Serviço fictício', %s)""", (pid, CB.reais(valor)))
        assert CXP.atualizar_situacao(con, pid) == "A_PAGAR"
    return cg_casa_logada["c"], db, pid


def _ficha(c, pid):
    resposta = c.get(f"/caixa/protocolos/{pid}")
    assert resposta.status_code == 200
    return resposta.get_data(as_text=True)


def _caixa_marcada(c, pid):
    entrada = re.search(r'<input\b[^>]*name="pronto_para_lavrar"[^>]*>', _ficha(c, pid))
    assert entrada
    return "checked" in entrada.group()


def _salvar(c, pid, *, pronto):
    form = {"acao": "pronto_para_lavrar", "csrf_token": _token(_ficha(c, pid))}
    if pronto:
        form["pronto_para_lavrar"] = "1"
    assert c.post(f"/caixa/protocolos/{pid}", data=form).status_code == 302
    assert _caixa_marcada(c, pid) == pronto


def _boleto_pago(db, pid, valor):
    with db.transaction() as con:
        i = CB.cadastrar(con, agora=AGORA, por="balcao", banco_codigo=CB.PARCELA,
                         ambiente="sandbox", protocolo_id=pid, valor_centavos=valor,
                         vencimento="2026-11-20", pagador=PAGADOR, forma_pedida="BOLETO",
                         mensagem="Emolumentos do protocolo fictício.")
        retorno = {"situacao": CB.RECEBIDA, "banco_id": f"boleto-ficticio-{i}",
                   "valor_recebido": valor, "data_pagamento": HOJE.isoformat(),
                   "forma_recebida": "BOLETO", "banco_status": "SUCCEEDED"}
    for _ in range(2):
        with db.transaction() as con:
            assert CB.gravar_resposta(con, i, retorno, por="automacao", agora=AGORA) == CB.LANCADA
    return i


def _rodada(db):
    with db.transaction() as con:
        return CB.quitar_pelo_saldo(con, por="automacao", agora=AGORA)


def _conferir(db, pid, cobranca_id, *, recebido, quitado):
    with db.connect() as con:
        bd = banco(con)
        c = CB.cobranca(con, cobranca_id)
        depositos = bd.ler("SELECT * FROM cx_depositos WHERE protocolo_id = %s", (pid,))
        assert len(depositos) == 1
        dep = depositos[0]
        assert c["deposito_id"] == dep["id"]
        assert CB.centavos(dep["saldo"]) == (0 if quitado else recebido)
        itens = bd.ler("SELECT quitado FROM cx_protocolo_atos WHERE protocolo_id = %s", (pid,))
        assert [a["quitado"] for a in itens] == [int(quitado)] * len(VALORES_ITENS)
        assert bd.valor("SELECT situacao FROM cx_protocolos WHERE id = %s", (pid,)) == (
            "PAGO" if quitado else "A_PAGAR")
        usos = bd.ler(
            "SELECT valor_centavos FROM cx_deposito_usos WHERE deposito_id = %s ORDER BY item_id",
            (dep["id"],))
        assert tuple(u["valor_centavos"] for u in usos) == (VALORES_ITENS if quitado else ())
        movimentos = bd.ler(
            "SELECT id, natureza, forma_pagamento, valor FROM cx_lancamentos "
            "WHERE protocolo_id = %s ORDER BY id", (pid,))
        assert len(movimentos) == (2 if quitado else 1)
        entrada = movimentos[0]
        assert entrada["id"] == dep["lancamento_id"]
        assert entrada["natureza"] == "DEPOSITO_PREVIO" and entrada["forma_pagamento"] == "BOLETO"
        assert CB.centavos(entrada["valor"]) == recebido
        if quitado:
            uso = movimentos[1]
            assert uso["natureza"] == "RECEBIMENTO" and uso["forma_pagamento"] == "DEPOSITO_PREVIO"
            assert CB.centavos(uso["valor"]) == TOTAL


@pytest.mark.parametrize("pronto", [False, True], ids=["desmarcada", "marcada"])
def test_boleto_integral(protocolo, pronto):
    c, db, pid = protocolo
    assert not _caixa_marcada(c, pid)
    if pronto:
        _salvar(c, pid, pronto=True)

    i = _boleto_pago(db, pid, TOTAL)
    _conferir(db, pid, i, recebido=TOTAL, quitado=pronto)
    assert _rodada(db) == []
    if not pronto:
        _conferir(db, pid, i, recebido=TOTAL, quitado=False)
        _salvar(c, pid, pronto=True)
        feitos = _rodada(db)
        assert [(f["protocolo_id"], f["valor"], f["itens"]) for f in feitos] == [
            (pid, TOTAL, len(VALORES_ITENS))]

    _salvar(c, pid, pronto=False)
    assert _rodada(db) == []
    _conferir(db, pid, i, recebido=TOTAL, quitado=True)
    auditoria = _ler(db, """
        SELECT details FROM audit_logs
         WHERE action = 'PROTOCOLO_PRONTO_PARA_LAVRAR' AND entity_id = %s ORDER BY id
    """, (pid,))
    assert [json.loads(e["details"])["pronto_para_lavrar"] for e in auditoria] == [True, False]


def test_boleto_parcial_fica_como_deposito_mesmo_marcada(protocolo):
    c, db, pid = protocolo
    _salvar(c, pid, pronto=True)
    parcial = TOTAL - VALORES_ITENS[-1]
    i = _boleto_pago(db, pid, parcial)
    assert _rodada(db) == []
    _conferir(db, pid, i, recebido=parcial, quitado=False)
