"""Conferência contra a produção, tirada de `tests/test_protesto_edital_cenprot.py` em 04/12/2026.

Estes testes leem dado real da casa (o edital eletrônico de verdade em `~/Downloads`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_protesto_edital_cenprot.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_protesto_edital_cenprot_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import xml.etree.ElementTree as ET  # noqa: E402
import protesto_cenprot as CP  # noqa: E402
from test_protesto_edital_cenprot import banco, campos, gerar, titulo_com_edital  # noqa: E402


# O arquivo real, achado pela forma do nome (o código IBGE da casa está nele).
_REAIS = sorted((Path.home() / "Downloads").glob("Edital_Eletronico_*_14082026_001.xml"))


ARQUIVO_REAL = _REAIS[0] if _REAIS else Path.home() / "Downloads" / "_inexistente_edital.xml"


@pytest.mark.skipif(not ARQUIVO_REAL.exists(),
                    reason="o edital do CENPROT so existe na maquina do oficial")
def test_ensaio_a_forma_do_arquivo_real():
    """Os 18 campos, a ordem, e as duas formas do valor — no arquivo que a
    Central aceitou."""
    raiz = ET.parse(ARQUIVO_REAL).getroot()
    eds = list(raiz.iter("edital"))
    assert raiz.tag == "editais"
    assert len(eds) == 6
    for e in eds:
        assert [c.tag for c in e] == list(CP.CAMPOS_DO_EDITAL)
        assert "," in (e.findtext("valortitulo") or "")
        assert "." in (e.findtext("valorfinal") or "")
        assert "." in (e.findtext("documento") or ""), "o documento vai com mascara"


@pytest.mark.skipif(not ARQUIVO_REAL.exists(),
                    reason="o edital do CENPROT so existe na maquina do oficial")
def test_ensaio_a_casa_reproduz_um_registro_do_arquivo_real():
    """Montado o titulo como o arquivo real o descreve, o registro que sai
    daqui tem de ser o mesmo — campo a campo."""
    real = next(ET.parse(ARQUIVO_REAL).getroot().iter("edital"))
    con = banco()
    # A PESSOA VEM DO PRÓPRIO ARQUIVO REAL, e não de um literal aqui: o que
    # este ensaio prova é o formato, e o devedor de verdade não vai ao
    # repositório público (sanitização B3, 10/10/2026).
    so_digitos = lambda s: "".join(c for c in (s or "") if c.isdigit())
    titulo_com_edital(con, nome=real.findtext("nome") or "",
                      documento=so_digitos(real.findtext("documento")),
                      bairro=real.findtext("bairro") or "",
                      cep=so_digitos(real.findtext("cep")),
                      cidade=real.findtext("cidade") or "")
    meu = campos(gerar(con)["conteudo"])
    for campo in ("nome", "documento", "cep", "bairro", "cidade", "estado",
                  "numerotitulo", "valortitulo", "emissaotitulo",
                  "vencimentotitulo", "Especie", "Protocolo", "valorfinal",
                  "finalidade"):
        assert meu[campo] == (real.findtext(campo) or ""), campo
