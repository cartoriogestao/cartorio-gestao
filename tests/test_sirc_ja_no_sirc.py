"""«Já existe registro civil com a mesma matrícula» — o registro já estava no SIRC (T057).

    O SIRC recusa a inclusão do que ele já tem (a CRC repassa o que recebe). Até
    aqui o envio automático gravava isso só na auditoria, como RECUSADO, e a
    cobrança (`verificar_sirc`) seguia cobrando para sempre.

O QUE ESTES TESTES GUARDAM
    · uma função só reconhece a frase, sem ligar para acento e caixa;
    · o envio automático grava em `ge_envios` com a situação `JA_NO_SIRC`,
      avisa no relato, e a cobrança para;
    · outra recusa continua recusa: sem baixa, e cobrada.

Matrículas e nomes daqui são inventados.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import automacao_processos as PROC                               # noqa: E402
import automacao_schema as SCH                                   # noqa: E402
import gestor_envios as GENV                                     # noqa: E402
import sirc_cliente as SC                                        # noqa: E402
import sirc_envio_auto as AUTO                                   # noqa: E402
from test_sirc_envio_auto import (                               # noqa: E402,F401
    _assento, _envios, _relatorio, _rodar, casa)

FRASE = "Já existe registro civil com a mesma matrícula"


# ------------------------------------------------ a frase, numa função só


@pytest.mark.parametrize("texto", [
    FRASE,
    "JA EXISTE REGISTRO CIVIL COM A MESMA MATRICULA",
    "já existe registro civil com a mesma matrícula.",
    "  Já  existe   registro civil com a MESMA matrícula  ",
    "Já existe um registro civil com a mesma matrícula",
    f"Registro 1: {FRASE}; outra coisa",
])
def test_a_frase_e_reconhecida_sem_acento_nem_caixa(texto):
    assert SC.ja_estava_no_sirc(texto)


@pytest.mark.parametrize("texto", [
    "", None, "Já existe", "mesma matrícula",
    "Filiação 1: O nome deve ser marcado como especial.",
    "Não existe registro civil com a mesma matrícula",
])
def test_outra_recusa_nao_e_ja_no_sirc(texto):
    assert not SC.ja_estava_no_sirc(texto)


def test_a_situacao_ja_no_sirc_so_vale_para_o_sirc(casa):
    with pytest.raises(GENV.EnvioError):
        GENV.registrar(casa["con"], "FUNAI", protocolo="x", registrado_por="t",
                       referencias=["rc_assentos:1"], situacao=GENV.JA_NO_SIRC)
    with pytest.raises(GENV.EnvioError):
        GENV.registrar(casa["con"], "SIRC", protocolo="x", registrado_por="t",
                       referencias=["rc_assentos:1"], situacao="QUALQUER")


# ------------------------------------------------ o envio automático e a cobrança


def _ctx(casa):
    return PROC.Contexto(db=casa["db"], agora=datetime(2026, 11, 30, 16, 0),
                         pasta_dados=casa["pasta"], raiz=RAIZ,
                         processo={"codigo": "T", "parametros": {}})


def test_ja_no_sirc_tem_baixa_propria_avisa_e_para_de_cobrar(casa):
    i = _assento(casa, 1)
    assert PROC.verificar_sirc(_ctx(casa))["situacao"] != SCH.OK
    casa["sirc"].resposta = lambda m: _relatorio(
        m, "false", "JÁ EXISTE REGISTRO CIVIL COM A MESMA MATRÍCULA")
    r = _rodar(casa, modo="GERAL")
    assert [a["desfecho"] for a in r["acoes"]] == [AUTO.JA_NO_SIRC]
    assert r["situacao"] == SCH.AVISO
    assert "já estava" in r["relato"] and "SIRC-Web" in r["relato"]
    envios = _envios(casa)
    assert len(envios) == 1
    assert envios[0]["situacao"] == GENV.JA_NO_SIRC
    assert envios[0]["canal"] == "API"
    assert envios[0]["referencia"].startswith(f"rc_assentos:{i}:")
    # a cobrança para: o registro conta como comunicado
    assert PROC.verificar_sirc(_ctx(casa))["situacao"] == SCH.OK
    # e a rodada seguinte não o manda de novo
    casa["sirc"].resposta = None
    assert _rodar(casa, modo="GERAL")["acoes"] == []


def test_outra_recusa_continua_recusa_e_cobrada(casa):
    _assento(casa, 1)
    casa["sirc"].resposta = lambda m: _relatorio(
        m, "false", "Filiação 1: O nome deve ser marcado como especial.")
    r = _rodar(casa, modo="GERAL")
    assert [a["desfecho"] for a in r["acoes"]] == ["RECUSADO"]
    assert _envios(casa) == []
    assert PROC.verificar_sirc(_ctx(casa))["situacao"] != SCH.OK
