"""As travas da própria suíte: o ambiente que ela recusa e a rede que ela barra — 04/12/2026.

`tests/conftest.py` recusa, antes de qualquer conexão, o `CG_PG_DSN` na porta 5434 da
produção e o `CG_MODO_RESERVA=1` herdado (`tools/trava_producao.exigir_ambiente_da_suite`),
e liga a trava de rede (`tests/trava_de_rede.py`): só o loopback.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from tools.trava_producao import ProducaoProtegida, exigir_ambiente_da_suite  # noqa: E402

import trava_de_rede as TR  # noqa: E402

DSN_DESCARTAVEL = "host=127.0.0.1 port=55432 user=cgtest dbname=cg_teste"
DSN_DA_PRODUCAO = "host=127.0.0.1 port=5434 user=cg dbname=cartorio"


# ------------------------------------------------------------ o ambiente

def test_a_porta_da_producao_e_recusada_no_postgresql():
    with pytest.raises(ProducaoProtegida, match="5434"):
        exigir_ambiente_da_suite({"CG_TEST_BACKEND": "pg", "CG_PG_DSN": DSN_DA_PRODUCAO})
    with pytest.raises(ProducaoProtegida, match="5434"):
        exigir_ambiente_da_suite({"CG_TEST_BACKEND": "pg",
                                  "CG_PG_DSN": "postgresql://cg@127.0.0.1:5434/cartorio"})


def test_o_schema_da_producao_continua_recusado():
    with pytest.raises(ProducaoProtegida, match="producao"):
        exigir_ambiente_da_suite({"CG_TEST_BACKEND": "pg", "CG_PG_DSN": DSN_DESCARTAVEL,
                                  "CG_PG_SCHEMA": "producao"})


def test_o_modo_reserva_herdado_e_recusado_nos_dois_bancos():
    for backend in ("pg", ""):
        with pytest.raises(ProducaoProtegida, match="CG_MODO_RESERVA"):
            exigir_ambiente_da_suite({"CG_TEST_BACKEND": backend, "CG_PG_DSN": DSN_DESCARTAVEL,
                                      "CG_MODO_RESERVA": "1"})


def test_o_ambiente_de_teste_passa():
    exigir_ambiente_da_suite({"CG_TEST_BACKEND": "pg", "CG_PG_DSN": DSN_DESCARTAVEL})
    exigir_ambiente_da_suite({"CG_MODO_RESERVA": "0"})
    exigir_ambiente_da_suite({})


def test_o_conftest_recusa_a_porta_da_producao_antes_de_conectar():
    """O `conftest` de verdade, num processo à parte: cai na recusa, e não na conexão."""
    ambiente = {k: v for k, v in os.environ.items()
                if k not in ("CG_PG_SCHEMA", "CG_MODO_RESERVA", "PYTEST_XDIST_WORKER")}
    ambiente.update(CG_TEST_BACKEND="pg", CG_PG_DSN=DSN_DA_PRODUCAO)
    r = subprocess.run([sys.executable, "-c", "import conftest"], cwd=str(RAIZ / "tests"),
                       env=ambiente, capture_output=True, text=True, timeout=120)
    assert r.returncode != 0
    assert "porta 5434" in r.stderr, r.stderr[-2000:]


# ------------------------------------------------------------ a rede

def test_a_trava_de_rede_esta_ligada_na_suite():
    assert TR._ligada[0]


def test_a_rede_fora_do_loopback_e_barrada_como_maquina_sem_rede():
    antes = len(TR.TENTATIVAS)
    with socket.socket() as s, pytest.raises(OSError) as erro:
        s.connect(("192.0.2.1", 9))           # TEST-NET-1: não é de ninguém
    assert isinstance(erro.value, TR.RedeBarrada)
    with pytest.raises(socket.gaierror):
        socket.getaddrinfo("exemplo.invalid", 443)
    assert len(TR.TENTATIVAS) == antes + 2
    del TR.TENTATIVAS[antes:]                  # o resumo do fim da suíte é dos outros testes


def test_o_loopback_e_o_socket_unix_continuam_liberados(tmp_path):
    with socket.socket() as servidor:
        servidor.bind(("127.0.0.1", 0))
        servidor.listen(1)
        with socket.create_connection(("localhost", servidor.getsockname()[1]), timeout=5):
            pass
    assert socket.getaddrinfo("192.0.2.1", 443)           # número escrito não consulta DNS
    if hasattr(socket, "AF_UNIX"):
        caminho = str(tmp_path / "s")
        if len(caminho) < 100:
            with socket.socket(socket.AF_UNIX) as servidor:
                servidor.bind(caminho)
                servidor.listen(1)
                with socket.socket(socket.AF_UNIX) as cliente:
                    cliente.connect(caminho)
