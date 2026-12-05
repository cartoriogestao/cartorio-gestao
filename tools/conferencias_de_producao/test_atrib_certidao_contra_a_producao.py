"""Conferência contra a produção, tirada de `tests/test_atrib_certidao.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_atrib_certidao.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_atrib_certidao_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import atrib_certidao as CE  # noqa: E402
from test_atrib_certidao import AGORA, HOJE, banco  # noqa: E402


ACERVO_REAL = Path(r"C:\ProgramData\CartorioGestao") / "acervo_eoficio.sqlite3"


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_real():
    """A certidao sobre os registros que a casa realmente lavrou."""
    import acervo_carga as AC
    from pt_schema import init_pt_schema
    from rc_schema import init_rc_schema

    con = banco()
    init_pt_schema(con)
    init_rc_schema(con)
    acervo = AC.abrir_acervo(ACERVO_REAL.parent)
    AC.carregar_rcpj_rtd(con, acervo, agora=AGORA)
    AC.carregar_registro_auxiliar(con, acervo, agora=AGORA)

    # O ato de REGISTRO que a carga passou a lavrar em 25/08/2026 — foi a
    # certidao que o cobrou, porque ela precisa da folha e da data.
    assert con.execute("SELECT COUNT(*) FROM rg_atos").fetchone()[0] == 72
    assert con.execute(
        "SELECT COUNT(*) FROM rg_atos WHERE folha IS NOT NULL").fetchone()[0] == 72
    assert con.execute(
        "SELECT COUNT(*) FROM rg_registros WHERE volume IS NOT NULL"
        ).fetchone()[0] == 72

    emitidas = recusadas = 0
    for atribuicao, tabela in (("RCPJ_RTD", "rg_registros"),
                               ("LIVRO3", "ra_registros")):
        for linha in con.execute(f"SELECT id FROM {tabela}"):
            try:
                CE.emitir(con, atribuicao, int(linha["id"]), hoje=HOJE,
                          agora=AGORA)
                emitidas += 1
            except CE.CertidaoError:
                recusadas += 1
    # Remedido em 19/09/2026: 62 emitem (antes 60 em 25/08/2026). 48 dos 72 do RCPJ/RTD e 12 dos 14 do Livro 3 tem
    # teor. Os outros 26 constam do livro e nao geram inteiro teor.
    assert emitidas == 62
    assert recusadas == 24
