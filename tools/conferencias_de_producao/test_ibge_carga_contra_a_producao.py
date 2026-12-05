"""Conferência contra a produção, tirada de `tests/test_ibge_carga.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_ibge_carga.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_ibge_carga_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import sqlite3  # noqa: E402
import acervo_carga as AC  # noqa: E402
from test_ibge_carga import AGORA, acervo, banco  # noqa: E402


ACERVO_REAL = Path(r"C:\ProgramData\CartorioGestao\acervo_eoficio.sqlite3")


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_real(banco):
    """Teste sobre acervo falso prova a REGRA; sobre o real prova o DADO.

    São 5.570 municípios — o número de municípios do Brasil — e 27 UFs. Se um
    dia isso mudar, é aqui que se vê, e não numa remessa recusada pelo IBGE.
    """
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    r = AC.carregar_ibge(banco, acervo, agora=AGORA).como_dict()
    assert r["inseridos"] == 5570
    assert r["rejeitados"] == 68
    assert r["lidos"] == r["inseridos"] + r["repetidos"] + r["rejeitados"]
    assert banco.execute(
        "SELECT COUNT(DISTINCT uf) n FROM ib_municipios").fetchone()["n"] == 27
    # E a serventia se acha nela (o nome vem do acervo, e não se escreve aqui:
    # sanitização B3, 10/10/2026).
    cab = acervo.execute(
        "SELECT strUF, strMunicipio FROM tbIBGE_Propriedades LIMIT 1").fetchone()
    codigo = int(str(cab[0]).strip().zfill(2) + str(cab[1]).strip().zfill(5))
    achado = banco.execute(
        "SELECT nome FROM ib_municipios WHERE codigo_ibge=?", (codigo,)).fetchone()
    assert achado and achado["nome"].strip()


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_acervo_guarda_os_nomes_em_utf8(banco):
    """Conferido nos BYTES, e não no que o console mostra.

    O console desta máquina mangia acento, e por duas vezes me fez ler o
    contrário do que estava no banco. `c3a1` é «á» em UTF-8; em latin-1 seria
    `e1`. Sem isso, «São Luís» entraria como «SÃ£o LuÃ­s» e a busca por nome
    não acharia nunca.
    """
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.text_factory = bytes
    cru = acervo.execute(
        "SELECT strMunicipio FROM tbMunicipio WHERE intMunicipioIBGE=2111300"
    ).fetchone()[0]
    assert cru.decode("utf-8") == "São Luís"
