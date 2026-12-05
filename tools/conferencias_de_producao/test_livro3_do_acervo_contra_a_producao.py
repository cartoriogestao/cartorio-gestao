"""Conferência contra a produção, tirada de `tests/test_livro3_do_acervo.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_livro3_do_acervo.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_livro3_do_acervo_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import acervo_carga as AC  # noqa: E402
from test_livro3_do_acervo import AGORA, _contagem, banco  # noqa: E402


ACERVO_REAL = Path(r"C:\ProgramData\CartorioGestao") / AC.NOME_ACERVO


@pytest.mark.skipif(not ACERVO_REAL.exists(), reason="sem o acervo nesta máquina")
def test_contra_o_acervo_real_do_livro_3():
    """O ensaio que pega mapeamento errado de coluna — medido em 18/09/2026.

    Números medidos na produção naquele dia: 14 registros, 25 partes de
    registro, 5 averbações, e as 10 linhas de parte das averbações nomeando
    pessoas que JÁ estão entre as 25 do registro (por isso nenhuma delas é
    repetida).
    """
    con = banco()
    with AC.abrir_acervo(ACERVO_REAL) as acervo:
        carga = AC.carregar_registro_auxiliar(con, acervo, agora=AGORA)
        assert carga.inseridos == 14
        assert con.execute("SELECT COUNT(*) FROM ra_registros").fetchone()[0] == 14
        assert con.execute("SELECT COUNT(*) FROM ra_partes").fetchone()[0] == 25
        assert _contagem(carga, "não repetidas") == 10
        assert _contagem(carga, "partes do registro") == 25
        assert _contagem(carga, "averbações") == 5
        # As cinco averbações têm texto, e cada uma é AV-1 — é o que o acervo
        # diz no próprio texto dela («AV-01/1.315»).
        avs = [dict(r) for r in con.execute(
            "SELECT * FROM ra_atos WHERE tipo='AV'")]
        assert len(avs) == 5
        assert all(a["numero"] == 1 for a in avs)
        assert all((a["teor"] or "").strip() for a in avs)
        assert all(a["origem"] == "EOFICIO" for a in avs)
        # O CNPJ do Banco do Brasil mantém os zeros à esquerda, e o credor é o
        # do `tbOrtoga` — o `tbPessoa` aponta para outra pessoa no mesmo id.
        bb = con.execute("SELECT * FROM ra_partes WHERE nome='BANCO DO BRASIL S/A'"
                         ).fetchone()
        # (o número em si é do acervo real e não se escreve aqui: o público não o leva)
        assert len(bb["documento_numero"]) == 14
        assert bb["documento_numero"].startswith("0000")
        nomes = [r["nome"] for r in con.execute("SELECT nome FROM ra_partes")]
        # A pessoa que o `tbPessoa` guarda no mesmo id do banco é de verdade, e
        # o nome dela vem do próprio acervo (sanitização B3, 11/10/2026).
        id_do_banco = acervo.execute(
            "SELECT intCodigo FROM tbOrtoga WHERE strNome = 'BANCO DO BRASIL S/A'"
        ).fetchone()[0]
        outro = acervo.execute(
            "SELECT strRazaoSocial FROM tbPessoa WHERE intCodigoPessoa = ?",
            (id_do_banco,)).fetchone()[0]
        assert outro and outro not in nomes
        # E a passada é repetível contra o acervo de verdade.
        AC.carregar_registro_auxiliar(con, acervo, agora=AGORA)
        assert con.execute("SELECT COUNT(*) FROM ra_partes").fetchone()[0] == 25
        assert con.execute("SELECT COUNT(*) FROM ra_atos").fetchone()[0] == 19
