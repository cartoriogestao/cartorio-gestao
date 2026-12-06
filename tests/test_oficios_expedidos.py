"""A série única dos ofícios expedidos (decisão do titular de 06/12/2026, RC014).

    «numeração precisamos ter um padrão para o sistema todo»

O QUE ESTES TESTES GUARDAM
    - uma série por ano, para a casa inteira, no formato «NNN/AAAA»;
    - o número é do documento: pedir de novo devolve o mesmo;
    - o cancelado não devolve o número à série, e o documento ganha outro;
    - a série recomeça no ano novo.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import oficios_expedidos as OF  # noqa: E402


def test_o_formato_e_tres_algarismos_barra_ano():
    assert OF.formatar(7, 2026) == "007/2026"
    assert OF.formatar(1234, 2027) == "1234/2027"


def test_a_serie_e_da_casa_e_o_numero_e_do_documento(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="rc_termos_paternidade", origem_id=10,
                       assunto="Averiguação", destinatario="Juízo Exemplo",
                       agora="2026-12-06T09:00:00", usuario="CARLA EXEMPLO")
        b = OF.numerar(con, origem="rc_funai", origem_id=10, assunto="FUNAI",
                       agora="2026-12-06T09:05:00")
        de_novo = OF.numerar(con, origem="rc_termos_paternidade", origem_id=10,
                             assunto="Averiguação", agora="2026-12-06T10:00:00")
    assert (a["numero"], a["novo"]) == ("001/2026", True)
    assert (b["numero"], b["novo"]) == ("002/2026", True)        # outra atribuição, mesma série
    assert (de_novo["numero"], de_novo["novo"]) == ("001/2026", False)
    assert a["numerado_por"] == "CARLA EXEMPLO" and a["destinatario"] == "Juízo Exemplo"
    with db.connect() as con:
        assert [o["numero"] for o in OF.do_ano(con, 2026)] == ["001/2026", "002/2026"]


def test_o_cancelado_nao_volta_a_serie(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="Teste",
                       agora="2026-12-06T09:00:00")
        with pytest.raises(OF.OficioError, match="motivo"):
            OF.cancelar(con, a["id"], motivo=" ", agora="2026-12-06T09:01:00", usuario="C")
        OF.cancelar(con, a["id"], motivo="saiu com erro", agora="2026-12-06T09:01:00",
                    usuario="CARLA EXEMPLO")
        with pytest.raises(OF.OficioError, match="já foi cancelado"):
            OF.cancelar(con, a["id"], motivo="de novo", agora="2026-12-06T09:02:00",
                        usuario="C")
        b = OF.numerar(con, origem="x", origem_id=1, assunto="Teste",
                       agora="2026-12-06T09:03:00")
        assert OF.do_documento(con, "x", 1)["id"] == b["id"]
    assert b["numero"] == "002/2026"


def test_o_ano_novo_recomeca_a_serie_e_o_assunto_e_obrigatorio(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        OF.numerar(con, origem="x", origem_id=1, assunto="T", agora="2026-12-31T23:00:00")
        novo = OF.numerar(con, origem="x", origem_id=2, assunto="T",
                          agora="2027-01-02T08:00:00")
        with pytest.raises(OF.OficioError, match="assunto"):
            OF.numerar(con, origem="x", origem_id=3, assunto="", agora="2027-01-02T08:00:00")
    assert novo["numero"] == "001/2027"
