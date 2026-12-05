"""Conferência contra a produção, tirada de `tests/test_assinatura_digital.py` em 04/12/2026.

Estes testes leem dado real da casa (os instrumentos assinados de verdade em `~/Downloads`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_assinatura_digital.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_assinatura_digital_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import assinatura_digital as AD  # noqa: E402


PASTA_REAL = Path.home() / "Downloads" / "2025-06-13" / "2025-06-13"


tem_os_reais = pytest.mark.skipif(
    not PASTA_REAL.is_dir(),
    reason="os instrumentos assinados so existem na maquina do oficial")


def um_real() -> tuple[bytes, bytes]:
    """O primeiro par (documento, assinado) da pasta do oficial."""
    p7s = min(PASTA_REAL.glob("*.p7s"))
    return p7s.with_suffix("").read_bytes(), p7s.read_bytes()


@tem_os_reais
def test_le_o_p7s_real_e_acha_o_documento_dentro():
    """A ASSINATURA E ANEXADA, e nao destacada: o PDF vem embrulhado."""
    pdf, p7s = um_real()
    lido = AD.ler(p7s)
    assert lido["documento"] == pdf
    assert lido["sha256_do_documento"] == AD.sha256(pdf)


@tem_os_reais
def test_quem_assinou_sai_do_sid_e_nao_do_primeiro_certificado():
    """O PACOTE REAL TRAZ TRES CERTIFICADOS, e a pessoa e a do MEIO.

    Pegar o primeiro diria que quem assinou foi «AC SOLUTI v5», que e a
    autoridade certificadora e nao o tabeliao.
    """
    _, p7s = um_real()
    lido = AD.ler(p7s)
    assert len(lido["certificados"]) == 3
    assert lido["certificados"][0].startswith("AC "), "o primeiro e a AC"
    q = lido["quem_assinou"]
    # QUEM ASSINOU É UMA PESSOA DE VERDADE (o tabelião de outra serventia), e
    # o nome e o CPF dele saem do próprio arquivo — não se escrevem aqui
    # (sanitização B3, 10/10/2026). O que se prova é que é a PESSOA, e não a AC.
    assert q["nome"] and not q["nome"].startswith("AC ")
    assert q["cpf"].isdigit() and len(q["cpf"]) == 11


@tem_os_reais
def test_o_documento_assinado_e_o_que_a_casa_emitiu():
    pdf, p7s = um_real()
    r = AD.conferir(p7s, documento=pdf)
    assert r["confere"] is True
    assert r["serve"] is True
    assert r["problemas"] == []


@tem_os_reais
def test_documento_TROCADO_e_apanhado():
    """A CONFERENCIA QUE PROTEGE, e ela nao precisa de criptografia.

    Assinar o arquivo errado e o caso real: o balcao gera dois papeis e
    assina o de cima.
    """
    _, p7s = um_real()
    outro = sorted(PASTA_REAL.glob("*.pdf"))[1].read_bytes()
    r = AD.conferir(p7s, documento=outro)
    assert r["confere"] is False and r["serve"] is False
    assert "NAO e o que a casa emitiu" in AD.por_que_nao_serve(r)


@tem_os_reais
def test_documento_ALTERADO_depois_de_gerado_e_apanhado():
    """Um byte a mais e outro documento — e o sha256 diz isso."""
    pdf, p7s = um_real()
    r = AD.conferir(p7s, documento=pdf + b" ")
    assert r["confere"] is False


@tem_os_reais
def test_cpf_diferente_do_esperado_e_apanhado():
    pdf, p7s = um_real()
    r = AD.conferir(p7s, documento=pdf, cpf_esperado="000.000.042-60")
    assert r["serve"] is False
    assert "00000004260" in AD.por_que_nao_serve(r)


@tem_os_reais
def test_cpf_esperado_com_mascara_bate_com_o_do_certificado():
    """O CPF chega mascarado da tela e cru do certificado."""
    pdf, p7s = um_real()
    cru = AD.ler(p7s)["quem_assinou"]["cpf"]
    mascarado = f"{cru[:3]}.{cru[3:6]}.{cru[6:9]}-{cru[9:]}"
    r = AD.conferir(p7s, documento=pdf, cpf_esperado=mascarado)
    assert r["serve"] is True


@tem_os_reais
def test_sem_cpf_esperado_o_modulo_NAO_inventa_dono():
    """Ele diz quem assinou e deixa a comparacao para quem sabe."""
    pdf, p7s = um_real()
    r = AD.conferir(p7s, documento=pdf)
    assert r["serve"] is True
    assert r["quem_assinou"]["cpf"]


@tem_os_reais
def test_ensaio_os_SEIS_instrumentos_reais():
    """O ENSAIO CONTRA O ARQUIVO DE VERDADE — o que prova o leitor.

    Os seis sao de Carira/SE, do acervo que o oficial trouxe: **layout, sim;
    convencao, nao.** A forma do documento assinado e nacional.
    """
    p7s_todos = sorted(PASTA_REAL.glob("*.p7s"))
    assert len(p7s_todos) == 6
    quem = set()
    for p7s in p7s_todos:
        pdf = p7s.with_suffix("").read_bytes()
        r = AD.conferir(p7s.read_bytes(), documento=pdf)
        assert r["serve"] is True, p7s.name
        quem.add(r["quem_assinou"]["cpf"])
        # O PDF SOZINHO NAO TEM FIRMA: quem guardar so ele guardou papel sem
        # assinatura. Medido — nenhum dos seis traz `/Sig` dentro.
        assert b"Adobe.PPKLite" not in pdf
    # Os seis foram assinados pela MESMA pessoa (o CPF vem do arquivo).
    assert len(quem) == 1 and len(next(iter(quem))) == 11
