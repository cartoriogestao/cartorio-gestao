"""A nota devolutiva IMPRESSA: uma exigência por parágrafo, com o número em negrito.

Até 30/11/2026 a rota `ri_nota_odt` convertia as exigências para ODF e depois
passava o documento inteiro pelo conversor de novo. A segunda passada lê HTML e
joga fora a marcação ODF: todas as exigências saíam num parágrafo só, sem o
negrito do número.
"""
from __future__ import annotations

import io
import json
import sqlite3
import zipfile
from xml.etree import ElementTree as ET

import pytest

import modelos_da_casa as MODELOS

_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
TRES = ["Apresentar a guia do ITBI quitada.",
        "Juntar a procuração. Como cumprir: (a) no balcão; (b) pelo portal.",
        "Reconhecer a firma do outorgante."]


@pytest.fixture()
def casa(cg_casa_logada):
    return cg_casa_logada


def _con(casa):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    return con


def _nota(casa, exigencias, fundamentacao=None) -> int:
    """Protocolo e nota fictícios, gravados direto: o que se prova é a impressão."""
    con = _con(casa)
    try:
        protocolo = con.execute(
            """INSERT INTO ri_protocolos (numero, data_prenotacao, apresentante, objeto,
                                          data_limite, situacao, criado_em)
               VALUES (90001, '2026-11-02', 'MARIA EXEMPLO DA SILVA', 'escritura',
                       '2026-12-01', 'DEVOLVIDO', '2026-11-02 09:00:00')""").lastrowid
        nota = con.execute(
            """INSERT INTO ri_notas_devolutivas (protocolo_id, numero, data_nota, exigencias,
                                                 fundamentacao, prazo_ate, situacao, emitida_em)
               VALUES (?, 1, '2026-11-03', ?, ?, '2026-12-01', 'ABERTA',
                       '2026-11-03 10:00:00')""",
            (protocolo, json.dumps(exigencias, ensure_ascii=False), fundamentacao)).lastrowid
        con.commit()
        return nota
    finally:
        con.close()


def _paragrafos(casa, nota_id):
    """Cada parágrafo do papel: (texto inteiro, textos em negrito)."""
    resp = casa["cliente"].get(f"/registro-imoveis/notas/{nota_id}.odt?formato=odt")
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.data)) as z:
        raiz = ET.fromstring(z.read("content.xml"))
    saida = []
    for p in raiz.iter(f"{_TEXT}p"):
        negrito = ["".join(s.itertext()) for s in p.iter(f"{_TEXT}span")
                   if s.get(f"{_TEXT}style-name") == "T-negrito"]
        saida.append((" ".join("".join(p.itertext()).split()), negrito))
    return saida


def _confere_uma_por_paragrafo(paragrafos, exigencias):
    textos = [t for t, _ in paragrafos]
    posicoes = []
    for i, exigencia in enumerate(exigencias, 1):
        assert textos.count(f"{i}. {exigencia}") == 1, textos
        posicoes.append(textos.index(f"{i}. {exigencia}"))
        assert paragrafos[posicoes[-1]][1] == [f"{i}."]
    assert posicoes == sorted(posicoes)


def test_cada_exigencia_sai_no_seu_paragrafo_com_o_numero_em_negrito(casa):
    paragrafos = _paragrafos(casa, _nota(casa, TRES, "Qualificação do título."))
    _confere_uma_por_paragrafo(paragrafos, TRES)
    # a lista não engole o que vem antes nem o que vem depois dela
    textos = [t for t, _ in paragrafos]
    antes = next(i for i, t in enumerate(textos)
                 if t.endswith("Ficam formuladas as seguintes exigências:"))
    assert textos[antes + 1].startswith("1. ")
    assert textos.index("FUNDAMENTAÇÃO: Qualificação do título.") == antes + 4


def test_uma_exigencia_so(casa):
    _confere_uma_por_paragrafo(_paragrafos(casa, _nota(casa, TRES[:1])), TRES[:1])


def test_o_texto_da_exigencia_e_texto_e_nao_marcacao(casa):
    """`&`, `<` e `>` saem como foram digitados — sem sumir com pedaço da frase."""
    dificeis = ["Rerratificar a área < 20 ha & > 2 ha da gleba de EXEMPLO & FILHOS.",
                "Informar o campo <matrícula> e o valor <b>exato</b>; ver &lt;anexo&gt;."]
    _confere_uma_por_paragrafo(_paragrafos(casa, _nota(casa, dificeis)), dificeis)


def test_nota_cadastrada_pelo_arquivo_diz_onde_estao_as_exigencias(casa):
    textos = [t for t, _ in _paragrafos(casa, _nota(casa, []))]
    assert textos.count("As exigências constam da nota devolutiva assinada, anexada ao "
                        "protocolo.") == 1
    assert not any(t.startswith("1.") for t in textos)


@pytest.mark.parametrize("variavel", [
    "{{ exigencias_odf }}",
    "{{ exigencias_odf|safe }}",
    "<p>{{ exigencias_odf }}</p>",
    "<div>{{ exigencias_odf }}</div>",
])
def test_modelo_ajustado_pela_casa_com_a_mesma_variavel(casa, variavel):
    """O modelo já salvo usa `exigencias_odf` — o nome fica, e o papel sai certo.

    O ajuste da casa passa por `sem_o_que_executa`; o texto que parece marcação
    tem de sobreviver também a esse filtro.
    """
    corpo = (f"<p><b>NOTA DA CASA</b> {{{{ nota.numero }}}}</p>\n{variavel}\n"
             "<p>{{ serventia.cidade }}</p>")
    with casa["db"].transaction() as con:
        MODELOS.salvar(con, "RI_NOTA", corpo=corpo, quem="MARIO", agora="2026-11-03 10:00:00")
    exigencias = [TRES[0], "Corrigir a área < 20 ha & o campo <matrícula>."]
    paragrafos = _paragrafos(casa, _nota(casa, exigencias))
    assert any(t.startswith("NOTA DA CASA") for t, _ in paragrafos)
    _confere_uma_por_paragrafo(paragrafos, exigencias)
