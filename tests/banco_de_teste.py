"""O banco solto de um teste de unidade — o substituto do `:memory:`.

Módulo já convertido para PostgreSQL nativo não roda num `sqlite3` em
memória. Este arquivo temporário é «banco da casa» para a ponte: no modo
PostgreSQL (CG_TEST_BACKEND=pg) ele vira um schema próprio no servidor de
teste; sem a variável, continua um SQLite comum.
"""
from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import banco_pg

# O `tmp_path_factory` da sessão do pytest, que o `conftest` põe aqui.
_FABRICA: list = []


def pasta_temporaria(prefixo: str = "cg_teste_") -> Path:
    """Uma pasta nova, DENTRO da pasta temporária do pytest — 04/12/2026.

    O `tempfile.mkdtemp` solto deixava uma pasta por chamada no `/tmp`, para
    sempre (relatório de adequação da suíte, achado S4). Dentro da pasta do
    pytest, ela é por rodada e por processo do xdist, e o pytest mesmo apaga as
    rodadas velhas. Ajudante que não recebe `tmp_path` chama esta. Fora do
    pytest (um script que importe este módulo), cai no `mkdtemp` de antes.
    """
    if _FABRICA:
        return _FABRICA[0].mktemp(prefixo.rstrip("_") or "cg", numbered=True)
    return Path(tempfile.mkdtemp(prefix=prefixo))


def conexao_de_teste() -> sqlite3.Connection:
    arquivo = pasta_temporaria("cg_teste_") / "teste.sqlite3"
    banco_pg.registrar_banco(arquivo)
    return sqlite3.connect(str(arquivo))
