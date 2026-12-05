"""Conferência contra a produção, tirada de `tests/test_qr_do_selo.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício e o contrato do selador em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_qr_do_selo.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_qr_do_selo_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import sqlite3  # noqa: E402
from test_qr_do_selo import SELO_MEDIDO, TOKEN_MEDIDO  # noqa: E402


ACERVO = Path(r"C:\ProgramData\CartorioGestao\acervo_eoficio.sqlite3")


def test_o_contrato_de_2017_nao_devolve_o_token():
    """Continua verdade, e **deixou de importar para o QR** — 24/09/2026.

    Para o selo novo o aparelho responde só data, número, saldo e texto. Como
    o QR passou a levar o endereço da consulta pelo NÚMERO, o token não faz
    falta a papel nenhum; o teste fica porque a afirmação sobre o contrato
    continua sendo medida.
    """
    import html
    import re
    doc = Path(r"C:\ProgramData\CartorioGestao\arquivos\eoficio\Selo Eletrônico\selador-doc\civil\index.html")
    if not doc.exists():
        pytest.skip("o contrato do selador não está nesta máquina")
    plano = html.unescape(re.sub(r"\s+", " ", re.sub(
        r"<[^>]+>", " ", doc.read_text(encoding="utf-8", errors="replace"))))
    i = plano.find("ResumoSeloGerado Name Description Schema")
    trecho = plano[i:i + 300]
    assert "numeroSelo" in trecho and "textoSelo" in trecho
    for palavra in ("qrcode", "qrCode", "valorQR", "token"):
        assert palavra not in trecho, (
            f"o contrato passou a devolver «{palavra}» — se ele agora traz o "
            f"token do QR, o selo NOVO pode ter QR de verdade, e vale medir de "
            f"novo em vez de manter esta anotação")


@pytest.mark.skipif(not ACERVO.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_token_medido_e_o_que_o_acervo_guarda():
    """A prova de que a decodificação estava certa: o que saiu da IMAGEM é o
    que está no BANCO, para o mesmo selo.

    Duas fontes independentes — uma imagem PNG e uma coluna de tabela — dizendo
    a mesma coisa. Onde a igualdade importa, ela se constrói.
    """
    con = sqlite3.connect(f"file:{ACERVO}?mode=ro", uri=True)
    # O CNS do código foi trocado pelo fictício (B3): o selo se acha no acervo
    # pelo prefixo e pela identificação, que são dele, e não pelo CNS.
    achado = con.execute(
        "SELECT strvalorQRCode FROM tbSeloIndividual WHERE strSelo LIKE ?",
        (SELO_MEDIDO[:6] + "______" + SELO_MEDIDO[12:],)).fetchone()
    assert achado, "o selo que foi decodificado sumiu do acervo"
    assert achado[0].strip() == TOKEN_MEDIDO


@pytest.mark.skipif(not ACERVO.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_quase_todos_os_selos_tem_token_e_ele_tem_24_caracteres():
    con = sqlite3.connect(f"file:{ACERVO}?mode=ro", uri=True)
    total, com = con.execute(
        """SELECT COUNT(*), SUM(CASE WHEN TRIM(COALESCE(strvalorQRCode,'')) <> ''
                                     THEN 1 ELSE 0 END)
             FROM tbSeloIndividual""").fetchone()
    assert total == 26130
    assert com == 25642, "o número mudou — meça de novo antes de mexer"

    tamanhos = {len(r[0].strip()) for r in con.execute(
        "SELECT strvalorQRCode FROM tbSeloIndividual"
        " WHERE TRIM(COALESCE(strvalorQRCode,'')) <> ''")}
    assert tamanhos == {24, 28}, (
        "o token tinha 24 caracteres em 25.626 selos e 28 em dezesseis")


@pytest.mark.skipif(not ACERVO.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_token_nao_e_o_numero_do_selo_nem_uma_url():
    """As duas coisas que o sistema supunha, e que a medição desmentiu."""
    con = sqlite3.connect(f"file:{ACERVO}?mode=ro", uri=True)
    for numero, token in con.execute(
            "SELECT strSelo, strvalorQRCode FROM tbSeloIndividual"
            " WHERE TRIM(COALESCE(strvalorQRCode,'')) <> '' LIMIT 200"):
        t = token.strip()
        assert t != (numero or "").strip(), "o token não é o número do selo"
        assert "://" not in t and "." not in t, "o token não é uma URL"
