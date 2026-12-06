"""Conferência contra a produção, tirada de `tests/test_selo_do_casamento.py` em 04/12/2026.

Estes testes leem dado real da casa (o contrato do selador em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_selo_do_casamento.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_selo_do_casamento_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import html  # noqa: E402
import re  # noqa: E402
import ato_selado as AS  # noqa: E402
import selador as S  # noqa: E402


DOC = Path(r"C:\ProgramData\CartorioGestao\arquivos\eoficio\Selo Eletrônico\selador-doc\civil\index.html")


pytestmark = pytest.mark.skipif(
    not DOC.exists(), reason="o contrato do selador não está nesta máquina")


def _plano() -> str:
    texto = DOC.read_text(encoding="utf-8", errors="replace")
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", texto)))


def _blocos() -> dict[str, str]:
    """Cada schema do contrato e o seu corpo."""
    plano = _plano()
    achados = {}
    for m in re.finditer(r"([A-Za-z0-9]+) Name Description Schema ", plano):
        achados[m.group(1)] = m.start()
    ordem = sorted(achados.items(), key=lambda par: par[1])
    corpo = {}
    for i, (nome, inicio) in enumerate(ordem):
        fim = ordem[i + 1][1] if i + 1 < len(ordem) else len(plano)
        corpo[nome] = plano[inicio:fim]
    return corpo


def _campos_do_contrato(schema: str) -> dict[str, str]:
    """Os campos de um schema, com o «required/optional» de cada."""
    corpo = _blocos().get(schema)
    assert corpo, f"não achei {schema} no contrato"
    return {m.group(1): m.group(2)
            for m in re.finditer(r"(\w+) (required|optional) ", corpo)}


def _conferir(schema: str, envelope: dict) -> None:
    campos = _campos_do_contrato(schema)
    sobrando = set(envelope) - set(campos)
    assert not sobrando, f"{schema}: campos que o contrato não tem: {sobrando}"
    obrigatorios = {n for n, q in campos.items() if q == "required"}
    faltando = obrigatorios - set(envelope)
    assert not faltando, f"{schema}: faltam obrigatórios: {faltando}"


def test_o_envelope_da_habilitacao_cabe_no_schema_do_contrato():
    _conferir("DadosSeloHabilitacaoCasamento", AS.envelope_da_habilitacao(
        escrevente="MARIO", versao_tabela="0120260101", tipo="CIVIL",
        numero_processo="12/2026",
        nubente1={"nome": "FULANO", "documento": "000.000.010-82"},
        nubente2={"nome": "BELTRANA"}))


def test_o_envelope_da_conversao_cabe_no_schema_dela():
    _conferir("DadosSeloHabilitacaoCasamentoConversao",
              AS.envelope_da_habilitacao(
                  escrevente="MARIO", versao_tabela="0120260101",
                  tipo="CONVERSAO", numero_processo="ESCRITURA 123",
                  nubente1={"nome": "FULANO"}, nubente2={"nome": "BELTRANA"}))


def test_o_envelope_de_fora_cita_o_selo_e_o_cartorio_de_la():
    """Os dois campos existem no contrato exatamente para este caso."""
    e = AS.envelope_do_casamento(
        escrevente="MARIO", versao_tabela="0120260101", tipo="CIVIL",
        livro="B-4", folha="39", termo="40", papel="725061",
        selo_da_habilitacao="DELA0000000000000000000AAAA",
        local_da_habilitacao="CARTÓRIO DE IMPERATRIZ/MA",
        nubente1={"nome": "FULANO"})
    assert e["seloReferencia"] == "DELA0000000000000000000AAAA"
    assert e["localRealizacaoHabilitacao"] == "CARTÓRIO DE IMPERATRIZ/MA"
    _conferir("DadosSeloCasamento", e)


def test_a_folha_se_gasta_exatamente_onde_o_contrato_pede():
    """Lido do contrato, e não transcrito: são 19 dos 100 caminhos do civil."""
    corpo = _blocos()
    do_contrato = {
        caminho for caminho, e in S.ENDPOINTS.items()
        if e.get("atribuicao") == "civil"
        and "papelMoeda" in corpo.get(e.get("schema", ""), "")}
    assert do_contrato == set(AS.CAMINHOS_QUE_GASTAM_FOLHA)
    assert len(do_contrato) == 19
