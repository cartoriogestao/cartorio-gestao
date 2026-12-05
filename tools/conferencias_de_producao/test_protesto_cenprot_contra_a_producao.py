"""Conferência contra a produção, tirada de `tests/test_protesto_cenprot.py` em 04/12/2026.

Estes testes leem dado real da casa (os arquivos da CENPROT de verdade em `~/Downloads`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_protesto_cenprot.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_protesto_cenprot_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import protesto_cenprot as CP  # noqa: E402
from test_protesto_cenprot import CHAVE, banco, banco_com_custas, protestado, tem_producao, titulo  # noqa: E402


def _arquivo_real(padrao: str) -> Path:
    """O arquivo real do oficial, achado pela FORMA do nome em Downloads — o
    código IBGE da casa, que está no nome, não se escreve aqui (B3)."""
    achados = sorted((Path.home() / "Downloads").glob(padrao))
    return achados[0] if achados else Path.home() / "Downloads" / ("_inexistente_" + padrao)


ARQUIVO_REAL = _arquivo_real("MA-???????-01-P-20260831-01.xml")


@pytest.mark.skipif(not ARQUIVO_REAL.exists(),
                    reason="o XML do CENPROT so existe na maquina do oficial")
def test_ensaio_o_arquivo_real_de_31_08_2026():
    """O QUE PROVA O LEITOR E O ARQUIVO DE VERDADE, e nao o boneco.

    Os 175 titulos, a versao, e a conferencia que fecha a chave: a data que ela
    carrega tem de ser a mesma que o proprio XML declara no `<data_protocolo>`.
    Sao duas fontes dentro do mesmo arquivo, e e por isso que a leitura da
    chave se sustenta sem ninguem ter documentado o formato.
    """
    lido = CP.ler(ARQUIVO_REAL.read_bytes())
    assert lido["versao"] == CP.VERSAO_MEDIDA
    # A comarca é a da casa de verdade, e sai do próprio arquivo (B3): o que se
    # prova é que ela tem sete dígitos e que TODA chave começa por ela.
    comarca_real = lido["comarca"]
    assert comarca_real.isdigit() and len(comarca_real) == 7
    assert lido["cartorio"] == "01"
    assert len(lido["titulos"]) == 175

    decompoem = bate_a_data = tem_protocolo = 0
    for t in lido["titulos"]:
        partes = CP.decompor_chave(t["chave"])
        if not partes:
            continue
        decompoem += 1
        assert partes["ibge"] == comarca_real
        assert partes["cartorio"] == "01"
        if CP.data_do_protocolo(t["chave"]) == t["data_protocolo"]:
            bate_a_data += 1
        if t["protocolo"]:
            tem_protocolo += 1

    assert decompoem == 175, "as 175 chaves tem a forma medida"
    assert bate_a_data == 175, "a data da chave e a data do protocolo"
    assert tem_protocolo == 175, "todo titulo traz o nosso protocolo ao lado"


@pytest.mark.skipif(not ARQUIVO_REAL.exists(),
                    reason="o XML do CENPROT so existe na maquina do oficial")
def test_ensaio_os_175_do_arquivo_real_casariam_com_os_titulos_desta_casa():
    """Com o protocolo preenchido, os 175 entram — e e a carga que o preenche.

    Na producao de hoje o `conferir` devolve **175 fora**, e esta certo: o
    `protocolo` esta vazio em 1.366 de 1.366, porque a passada da carga que o
    traz ainda nao rodou no servidor. O teste monta o que a carga vai montar.
    """
    con = banco()
    lido = CP.ler(ARQUIVO_REAL.read_bytes())
    for i, t in enumerate(lido["titulos"]):
        titulo(con, protocolo=t["protocolo"], nosso=t["nosso_numero"],
               valor=CP._centavos(t["valor"]) or 0, numero=f"T{i}")
    # A casa, aqui, é a do arquivo real (a comarca não se escreve no teste).
    c = CP.conferir(con, ARQUIVO_REAL.read_bytes(),
                    comarca=lido["comarca"], cartorio=lido["cartorio"])
    assert len(c["entram"]) == 175, (
        "fora: {} · divergem: {}".format(len(c["fora"]), len(c["divergem"])))


ARQUIVO_EMOLUMENTOS = _arquivo_real("MA-???????-01-E-20260831-01.txt")


@tem_producao
@pytest.mark.skipif(not ARQUIVO_EMOLUMENTOS.exists(),
                    reason="o arquivo do CENPROT so existe na maquina do oficial")
def test_ensaio_o_arquivo_de_emolumentos_real():
    """O ENSAIO CONTRA O ARQUIVO DE VERDADE — 375 linhas do ano de 2025.

    Ele nao compara linha a linha: os valores dos titulos vem do acervo, e o
    casamento entre a chave da Central e o titulo daqui so e CERTO nos dias com
    um titulo so. O que se prova aqui e o **formato** e a **conta**.
    """
    linhas = ARQUIVO_EMOLUMENTOS.read_text(encoding="utf-8").splitlines()
    assert linhas[0] == CP.CABECALHO_EMOLUMENTOS, "o cabecalho que a casa gera"

    con = banco_com_custas()
    reais = {}
    comarcas = set()
    for linha in linhas[1:]:
        if not linha.strip():
            continue
        c = linha.split("|")
        assert len(c) == 6
        reais[c[0]] = (c[1], c[2])
        assert CP.decompor_chave(c[0]), "toda chave tem a forma medida"
        # A comarca é a da casa de verdade e sai do próprio arquivo (B3): o
        # que se prova é que ela tem sete dígitos e que a chave começa por ela.
        assert c[3].isdigit() and len(c[3]) == 7 and c[0].startswith(c[3])
        assert c[4] == "01" and c[5] == "20260831"
        comarcas.add(c[3])
    assert len(reais) == 375
    assert len(comarcas) == 1, "o arquivo é de uma casa só"

    # A CONTA: todo par (retirada, cancelamento) do arquivo tem de ser
    # produzivel por alguma faixa — se um par nao for, a formula esta errada.
    possiveis = set()
    for centavos in (5000, 10160, 30000, 50000, 100000, 200000, 400000,
                     800000, 1600000, 3000000, 6000000, 12000000, 25000000,
                     50000000, 100000000):
        p = CP.precos_do_titulo(con, centavos, vigencia=CP.VIGENCIA_MEDIDA)
        if p["retirada"]:
            possiveis.add((CP._reais(p["retirada"]),
                           CP._reais(p["cancelamento"])))
    achados = sum(1 for v in reais.values() if v in possiveis)
    assert achados >= 300, (
        f"so {achados} de 375 pares saem da formula — ela nao explica o "
        f"arquivo")


@tem_producao
@pytest.mark.skipif(not ARQUIVO_EMOLUMENTOS.exists(),
                    reason="o arquivo do CENPROT so existe na maquina do oficial")
def test_o_que_a_casa_gera_tem_os_MESMOS_bytes_de_forma_do_real():
    """Cabecalho, separador, fim de linha e ausencia de BOM — conferidos
    contra o arquivo que a Central aceitou."""
    real = ARQUIVO_EMOLUMENTOS.read_bytes()
    con = banco_com_custas()
    protestado(con, valor=10160, chave=CHAVE)
    meu = CP.gerar_emolumentos(con, comarca="2198765", cartorio="01", uf="MA",
                               data="2026-08-31")["conteudo"].encode("utf-8")
    assert meu.split(b"\r\n")[0] == real.split(b"\r\n")[0], "o cabecalho"
    assert real.startswith(b"nm_") and meu.startswith(b"nm_")
    assert real.count(b"\r\n") and meu.count(b"\r\n")
    assert len(meu.split(b"\r\n")[1].split(b"|")) == \
        len(real.split(b"\r\n")[1].split(b"|")) == 6
