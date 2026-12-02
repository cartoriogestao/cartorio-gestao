"""A receita do carnê-leão pelos selos: opção do oficial (01/12/2026), desligada de fábrica.

Pessoas, selos e valores fictícios.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import carne_leao as CL  # noqa: E402
from bd_nativo import banco  # noqa: E402

FONTE = "Contador, por e-mail de 01/12/2026"


@pytest.fixture
def casa(cg_casa_logada):
    return cg_casa_logada


def _preparar(db, monkeypatch, receita: int = 25000):
    """Um recebimento no caixa e um Livro Diário com um dia de receita."""
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO cx_lancamentos (data, natureza, sentido, forma_pagamento, descricao, valor,
                   emolumentos, estornado, criado_em)
               VALUES ('2026-10-06', 'RECEBIMENTO', 'ENTRADA', 'PIX', 'Certidão', '112,00', '100,00', 0,
                       '2026-10-06T10:00:00')""")
    real = CL.LD.apurar

    def com_selos(con, comp):
        livro = real(con, comp)
        livro["receita_bruta"] = receita
        livro["dias"] = [{"dia": f"{comp}-06", "receita_dia": receita}]
        return livro
    monkeypatch.setattr(CL.LD, "apurar", com_selos)


def _outubro(db):
    with db.connect() as con:
        return CL.apurar(con, "2026-10")


def test_nasce_desligada_e_a_receita_continua_pelo_caixa(casa, monkeypatch):
    _preparar(casa["db"], monkeypatch)
    a = _outubro(casa["db"])
    assert a["receita"] == 10000 and a["pelos_selos"] is False and a["criterio"] == CL.CRITERIO


def test_sem_a_fonte_nao_liga(casa):
    with casa["db"].transaction() as con, pytest.raises(CL.CarneLeaoError, match="receita pelos selos"):
        CL.gravar_configuracao(con, {"carne_leao_selo_desde": "2026-10"})


def test_ligada_usa_o_livro_diario_e_deixa_o_caixa_de_fora(casa, monkeypatch):
    _preparar(casa["db"], monkeypatch)
    with casa["db"].transaction() as con:
        CL.gravar_configuracao(con, {"carne_leao_selo_desde": "2026-10", "carne_leao_selo_fonte": FONTE})
    a = _outubro(casa["db"])
    assert a["pelos_selos"] and a["receita"] == 25000 and a["caixa"] == 10000
    assert {r["origem"] for r in a["receitas"]} == {"Selos"}
    assert any("Pelo caixa e pelo depósito seria R$ 100,00" in x for x in a["avisos"])
    assert any("Primeiro mês pelos selos" in x for x in a["avisos"])


def test_mes_anterior_ao_escolhido_nao_muda(casa, monkeypatch):
    _preparar(casa["db"], monkeypatch)
    with casa["db"].transaction() as con:
        CL.gravar_configuracao(con, {"carne_leao_selo_desde": "2026-11", "carne_leao_selo_fonte": FONTE})
    assert _outubro(casa["db"])["receita"] == 10000


def test_a_tela_abre_ligada(casa, monkeypatch):
    _preparar(casa["db"], monkeypatch)
    with casa["db"].transaction() as con:
        CL.gravar_configuracao(con, {"carne_leao_selo_desde": "2026-10", "carne_leao_selo_fonte": FONTE})
    html = casa["c"].get("/administrativo/carne-leao?mes=2026-10").get_data(as_text=True)
    assert "Receita pelos selos" in html
    assert "carne_leao_selo_desde" in casa["c"].get("/administrativo/carne-leao/configuracao").get_data(as_text=True)
