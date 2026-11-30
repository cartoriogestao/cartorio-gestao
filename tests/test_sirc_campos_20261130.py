"""O que saía errado no arquivo do SIRC — conferência de 30/11/2026.

    · a DNV com hífen virava «DNV inexistente»;
    · a CNH de 11 dígitos saía como CPF;
    · «IGNORADO» / «Não Declarado» saía como o nome do pai do falecido;
    · a natureza do óbito e o estado civil em branco saíam «ignorados», e o
      óbito não era retido.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC                                          # noqa: E402
import rc_centrais_na_lavratura as CENT                          # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_remessa import (                                  # noqa: E402,F401
    _assento_casamento, _assento_obito, _con, _registro_obito,
    _registro_pronto, casa)

CPF_BOM = "52998224725"        # fictício, passa no módulo 11
ONZE_QUE_NAO_E_CPF = "01234567899"


# ------------------------------------------------ a DNV


def _xml_da_dnv(dnv):
    registro = _registro_pronto(1)
    registro["dnv"] = dnv
    return SIRC.montar(None, [registro], cns="000000")["lotes"][0]["xml"]


@pytest.mark.parametrize("dnv, esperado", [
    ("30-12345678-9", "30123456789"),
    ("30 12345678 9", "30123456789"),
    ("30.12345678/9", "30123456789"),
    ("30123456789", "30123456789"),
    ("12345678", "12345678"),          # 1ª geração: oito dígitos, sem DV
])
def test_a_dnv_vai_so_com_os_digitos(dnv, esperado):
    xml = _xml_da_dnv(dnv)
    assert f"<dnv>{esperado}</dnv>" in xml
    assert "dnvInexistente" not in xml


@pytest.mark.parametrize("dnv", [
    "", None,
    "30-12345678-90",                    # 12 dígitos: não se corta
    "DNV 30-12345678-9 digo 8",          # prosa do livro: não se monta número
    "conforme a declaracao 30-12345678-9",
])
def test_a_dnv_que_nao_e_numero_nao_se_inventa(dnv):
    xml = _xml_da_dnv(dnv)
    assert "<dnv>" not in xml
    assert "<dnvInexistente>true</dnvInexistente>" in xml
