"""Os pais dos cônjuges e a idade da criança na carga da CRC — 30/11/2026.

A ficha grava `PAI_NUBENTE1`, `MAE_NUBENTE2`… (`rc_assento.PAPEIS_DA_ESPECIE`),
e o montador procurava `PAI1`/`MAE2`: NOMEPAICONJUGE e NOMEMAECONJUGE subiam
vazios. E o óbito de criança com meses de vida subia «0 A».
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from lxml import etree

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import crc_carga as CRC                                          # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
from test_crc_carga import _assento, _con, _pessoa, casa         # noqa: E402,F401

CNS = "000000"


def _xsd():
    return etree.XMLSchema(etree.parse(
        str(RAIZ / "schemas" / "cargaRegistrosCompleto.xsd")))


def _casamento(con, *filiacao):
    """Um casamento com os dois nubentes e a filiação dada: (papel, nome)."""
    aid = _assento(
        con, especie="CASAMENTO", serie="RC_B", nome="FULANO E SICRANA",
        data_ato="2026-08-20", data_fato="2026-08-18",
        regime_bens="Comunhão Parcial de Bens",
        matricula=RCM.compor(cns=CNS, ano=2026, livro_tipo="2", livro=4,
                             folha=4, termo=900))
    _pessoa(con, aid, "NUBENTE1", "FULANO EXEMPLO", sexo="M")
    _pessoa(con, aid, "NUBENTE2", "SICRANA EXEMPLO", sexo="F")
    for papel, nome in filiacao:
        _pessoa(con, aid, papel, nome)
    con.commit()
    return aid


def _reg(con, aid):
    r = CRC.montar(con, [aid], cns=CNS)
    assert not r["retidos"], r["retidos"]
    doc = etree.fromstring(r["xml"].encode("utf-8"))
    xsd = _xsd()
    assert xsd.validate(doc), [str(e) for e in xsd.error_log]
    return doc


def _valor(doc, tag):
    achado = doc.findall(f".//{tag}")
    return (achado[0].text or "") if achado else None


def test_os_pais_gravados_pela_ficha_sobem(casa):
    con = _con(casa)
    doc = _reg(con, _casamento(
        con, ("PAI_NUBENTE1", "PAI UM"), ("MAE_NUBENTE1", "MAE UM"),
        ("PAI_NUBENTE2", "PAI DOIS"), ("MAE_NUBENTE2", "MAE DOIS")))
    assert _valor(doc, "NOMEPAICONJUGE1") == "PAI UM"
    assert _valor(doc, "SEXOPAICONJUGE1") == "M"
    assert _valor(doc, "NOMEMAECONJUGE1") == "MAE UM"
    assert _valor(doc, "SEXOMAECONJUGE1") == "F"
    assert _valor(doc, "NOMEPAICONJUGE2") == "PAI DOIS"
    assert _valor(doc, "SEXOPAICONJUGE2") == "M"
    assert _valor(doc, "NOMEMAECONJUGE2") == "MAE DOIS"
    assert _valor(doc, "SEXOMAECONJUGE2") == "F"


def test_o_jeito_antigo_continua_valendo(casa):
    """Os 12 casamentos do acervo têm `PAI`/`MAE`: valem para o primeiro."""
    con = _con(casa)
    doc = _reg(con, _casamento(con, ("PAI", "PAI ANTIGO"),
                               ("MAE", "MAE ANTIGA"), ("PAI2", "PAI DOIS")))
    assert _valor(doc, "NOMEPAICONJUGE1") == "PAI ANTIGO"
    assert _valor(doc, "NOMEMAECONJUGE1") == "MAE ANTIGA"
    assert _valor(doc, "NOMEPAICONJUGE2") == "PAI DOIS"
    assert _valor(doc, "NOMEMAECONJUGE2") == ""


def test_o_papel_da_ficha_vence_o_recuo(casa):
    con = _con(casa)
    doc = _reg(con, _casamento(con, ("PAI", "OUTRO"),
                               ("PAI_NUBENTE1", "PAI UM")))
    assert _valor(doc, "NOMEPAICONJUGE1") == "PAI UM"


@pytest.mark.parametrize("palavra", ["IGNORADO", "Ignorada", "Não tem"])
def test_ausencia_declarada_nao_vira_nome_nem_puxa_o_recuo(casa, palavra):
    con = _con(casa)
    doc = _reg(con, _casamento(con, ("PAI", "OUTRO"),
                               ("PAI_NUBENTE1", palavra),
                               ("MAE_NUBENTE2", palavra)))
    assert _valor(doc, "NOMEPAICONJUGE1") == ""
    assert _valor(doc, "SEXOPAICONJUGE1") is None
    assert _valor(doc, "NOMEMAECONJUGE2") == ""
    assert _valor(doc, "SEXOMAECONJUGE2") is None


@pytest.mark.parametrize("nascimento, obito, esperado", [
    ("1950-03-10", "2026-03-09", ("75", "A")),   # adultos: nada muda
    ("1950-03-10", "2026-03-10", ("76", "A")),
    ("2025-03-10", "2026-03-10", ("1", "A")),
    ("2025-03-11", "2026-03-10", ("11", "M")),
    ("2026-08-18", "2026-11-09", ("2", "M")),
    ("2026-08-10", "2026-11-10", ("3", "M")),
    ("2026-10-10", "2026-11-09", ("30", "D")),
    ("2026-10-10", "2026-11-10", ("1", "M")),
    ("2026-11-08", "2026-11-09", ("1", "D")),
    ("2026-11-09", "2026-11-09", ("0", "D")),
    ("2026-01-31", "2026-02-28", ("28", "D")),
    ("2026-01-31", "2026-03-01", ("1", "M")),
    ("2025-12-20", "2026-01-05", ("16", "D")),
    ("2026-11-10", "2026-11-09", ("", "")),      # nasceu depois de morrer
    ("", "2026-11-09", ("", "")),
    ("2026-11", "2026-11-09", ("", "")),
])
def test_a_idade_da_crianca_em_meses_ou_dias(nascimento, obito, esperado):
    assert CRC._idade_do_falecido(nascimento, obito) == esperado
