"""Conferência contra a produção, tirada de `tests/test_ri_cnm.py` em 04/12/2026.

Estes testes leem dado real da casa (o banco SQLite antigo da produção em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_ri_cnm.py`, e é de lá que vêm os ajudantes importados abaixo.

O banco SQLite da produção é retrato parado desde 22/10/2026 (a casa foi para o PostgreSQL):
estas duas conferências envelheceram, e o relatório sugeria apagá-las. Ficaram aqui para não
perder o código; apague quando não servirem mais.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_ri_cnm_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import sqlite3  # noqa: E402
import ri_cnm as CNM  # noqa: E402


PRODUCAO = Path(r"C:\ProgramData\CartorioGestao\cartorio_gestao.sqlite3")


@pytest.mark.skipif(not PRODUCAO.exists(),
                    reason="o banco de produção não está nesta máquina")
def test_o_modulo_reproduz_todos_os_cnm_que_a_casa_emitiu():
    """O ensaio que autoriza gerar.

    Se algum dia isto falhar, é porque o padrão mudou — e aí o certo é medir de
    novo, e não ajustar o teste.
    """
    con = sqlite3.connect(f"file:{PRODUCAO}?mode=ro", uri=True)
    reais = [(r[0], r[1], r[2].strip()) for r in con.execute(
        "SELECT numero, livro_norm, cnm FROM ri_matriculas"
        " WHERE COALESCE(cnm,'') <> ''")]
    assert len(reais) >= 1600, "o acervo tem menos CNM do que quando se mediu"

    # O CNS sai dos próprios códigos da produção, e não se escreve aqui (B3).
    cns = reais[0][2][:6]
    errados = [(numero, cnm) for numero, livro, cnm in reais
               if CNM.montar(cns, livro, numero) != cnm]
    assert not errados, (
        f"{len(errados)} de {len(reais)} não fecham — o primeiro é "
        f"{errados[0]}. Meça antes de mexer no módulo.")


@pytest.mark.skipif(not PRODUCAO.exists(),
                    reason="o banco de produção não está nesta máquina")
def test_todos_os_cnm_reais_passam_na_conferencia():
    con = sqlite3.connect(f"file:{PRODUCAO}?mode=ro", uri=True)
    ruins = [r[0] for r in con.execute(
        "SELECT cnm FROM ri_matriculas WHERE COALESCE(cnm,'') <> ''")
        if not CNM.confere(r[0].strip())]
    assert not ruins, ruins[:5]
