"""O depósito «usado» sem item que pode repetir o item pago é AVISADO, e não sai sozinho da receita.

Medido em 30/11/2026: protocolo com os itens já pagos e um segundo depósito convertido sem ato.
Pessoas, protocolos e valores fictícios.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import caixa_depositos as DEP  # noqa: E402
import carne_leao as CL  # noqa: E402
from bd_nativo import banco  # noqa: E402

AGORA = "2026-10-05T09:00:00"


@pytest.fixture
def casa(cg_casa_logada):
    return cg_casa_logada


def _protocolo(bd, numero: str, total: str, *, forma: str | None, selado: bool = True) -> int:
    """Um protocolo com um item de `total`; com `forma`, o item foi pago no caixa por ela."""
    pid = bd.escrever(
        """INSERT INTO cx_protocolos (numero, interessado, data_abertura, situacao, criado_em)
           VALUES (%s, 'FULANA DE TESTE', '2026-10-05', 'PAGO', %s) RETURNING id""",
        (numero, AGORA))[0]["id"]
    lan = None
    if forma:
        lan = bd.escrever(
            """INSERT INTO cx_lancamentos (data, natureza, sentido, forma_pagamento, descricao, valor,
                   emolumentos, estornado, criado_em)
               VALUES ('2026-10-05', 'RECEBIMENTO', 'ENTRADA', %s, 'Certidão', %s, '100,00', 0, %s)
               RETURNING id""", (forma, total, AGORA))[0]["id"]
    bd.escrever(
        """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato, quantidade, valor_total,
               emolumentos, quitado, lancamento_id, quantidade_usada, usado_em, usado_por_tabela, usado_por_ato_id)
           VALUES (%s, 'Certidão', '14.5.1', 1, %s, '100,00', 1, %s, %s, %s, %s, %s)""",
        (pid, total, lan, 1 if selado else 0, AGORA if selado else None,
         "nt_atos" if selado else None, pid if selado else None))
    return int(pid)


def _usar_solto(bd, valor: int, protocolo: int | None, quando: str = AGORA) -> int:
    """O depósito ligado ao protocolo e «usado» sem item, como a tela do caixa grava."""
    d = DEP.criar(bd, valor_centavos=valor, depositante="BEATRIZ EXEMPLO",
                  agora=quando, hoje=date(2026, 10, 5), protocolo_id=protocolo)
    bd.escrever("""INSERT INTO audit_logs (ts, action, entity_type, entity_id, details)
                   VALUES (%s, 'DEPOSITO_PREVIO_USADO', 'DEPOSITO', %s, %s)""",
                (quando, d["id"], json.dumps({"usado": f"{valor // 100},{valor % 100:02d}",
                                              "protocolo": ""})))
    return d["id"]


def _outubro(db):
    with db.connect() as con:
        return CL.apurar(con, "2026-10")


def test_o_deposito_solto_de_protocolo_ja_pago_no_caixa_e_avisado_e_continua_na_receita(casa):
    with casa["db"].transaction() as con:
        bd = banco(con)
        DEP.init_usos_schema(con)
        _usar_solto(bd, 11200, _protocolo(bd, "2026.10.900", "112,00", forma="PIX"))
    a = _outubro(casa["db"])
    assert a["deposito_na_conta"] == 10000 and a["caixa"] == 10000
    assert a["deposito"]["convertido"] == 11200 and a["deposito"]["em_dobro"] == 11200
    assert any("PODEM repetir" in x and "2026.10.900" in x for x in a["avisos"])


def test_item_pago_com_a_forma_deposito_nao_desconta_porque_o_caixa_nao_o_conta(casa):
    with casa["db"].transaction() as con:
        bd = banco(con)
        DEP.init_usos_schema(con)
        _usar_solto(bd, 11200, _protocolo(bd, "2026.10.901", "112,00", forma="DEPOSITO_PREVIO"))
    a = _outubro(casa["db"])
    assert a["caixa"] == 0 and a["deposito_na_conta"] == 10000 and a["deposito"]["em_dobro"] == 0


def test_segundo_deposito_do_mesmo_protocolo_e_avisado_pelo_que_passa_do_total(casa):
    with casa["db"].transaction() as con:
        bd = banco(con)
        DEP.init_usos_schema(con)
        pid = _protocolo(bd, "2026.10.902", "112,00", forma=None)
        item = bd.valor("SELECT id FROM cx_protocolo_atos WHERE protocolo_id = %s", (pid,))
        primeiro = DEP.criar(bd, valor_centavos=11200, depositante="BEATRIZ EXEMPLO",
                             agora=AGORA, hoje=date(2026, 10, 5), protocolo_id=pid)
        DEP.debitar(bd, primeiro["id"], 11200, agora=AGORA, quem="carla", protocolo_id=pid,
                    item_id=int(item), motivo="Quitação do item pelo depósito prévio (selo)")
        _usar_solto(bd, 11310, pid, "2026-10-06T09:00:00")
    a = _outubro(casa["db"])
    assert a["deposito_na_conta"] == 10000 + 10098 and a["deposito"]["em_dobro"] == 11310


def test_sem_protocolo_ou_sem_item_conta_como_antes_e_avisa(casa):
    with casa["db"].transaction() as con:
        bd = banco(con)
        DEP.init_usos_schema(con)
        _usar_solto(bd, 11200, None)
    a = _outubro(casa["db"])
    assert a["deposito_na_conta"] == 10000 and a["deposito"]["em_dobro"] == 0
    assert any("convertido sem ato foram contados" in x for x in a["avisos"])
