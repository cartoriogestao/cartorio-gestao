"""A ficha do Livro 3 desenhada como a do Livro 2 — RI029, 15/12/2026.

O oficial: «arrumar o modelo do livro 3 para ficar formatado e bonitinho,
condizente com o livro 2. Fizemos um registro agora e o teor saiu totalmente
desformatado e feio.» A ficha saía linha a linha, sem negrito, com o CPF em
dígitos crus, o número do registro repetido debaixo do cabeçalho, o teor num
bloco «TEOR:» longe do R-1 e uma linha de tracinhos até o meio da folha.

Estes testes prendem a FORMA (o texto de cada peça é o de antes): rótulo em
negrito e dado sem; documento pontuado; cada ato com a risca dupla e a cabeça
em negrito; o teor uma vez só, debaixo da cabeça do R; nenhum parágrafo
vazio; o cabeçalho na grade da matrícula. Dados fictícios.
"""
from __future__ import annotations

import io
import os
import re
import zipfile
from unittest import mock

import pytest

import ra_ficha_odt as FICHA

MODELO = FICHA.MODELO_FICHA_LIVRO3_PADRAO

TEOR = ("PRENOTAÇÃO nº 12.345, de 10/11/2026 - PENHOR DE EXEMPLO. Pela Cédula de "
        "Crédito Bancário nº 000.000.001, a EMITENTE MARIA DE EXEMPLO constituiu "
        "penhor em favor do BANCO DE EXEMPLO S.A. O referido é verdade, dou fé. "
        "Cidade Exemplo/MA, 15 de dezembro de 2026.")

REGISTRO = {
    "numero": "905", "folha": "", "livro": "3", "situacao": "ATIVO",
    "natureza": "CEDULA_CREDITO_BANCARIO",
    "titulo_tipo": "Cédula de Crédito Bancário", "titulo_numero": "000.000.001",
    "data_titulo": "2026-11-04", "valor_centavos": 15000000, "parcelas": "8",
    "vencimento_inicial": "2028-09-20", "vencimento_final": "2035-09-20",
    "juros": "1,2% a.m.", "prenotacao": "12345",
    "cnm": "000000.3.000905-00", "teor": TEOR,
    "garantia": "Penhor de dez bovinos, 1º grau.",
    "condicoes": "Valor: R$ 150.000,00\nPraça de pagamento: Cidade Exemplo/MA",
}
PARTES = [
    {"nome": "MARIA DE EXEMPLO", "papel": "EMITENTE",
     "documento_numero": "00000000191"},
    {"nome": "BANCO DE EXEMPLO S.A.", "papel": "CREDOR",
     "documento_numero": "12345678000100"},
]
ATOS = [
    {"id": 7, "tipo": "R", "numero": 1, "data_ato": "2026-12-15T15:30:53",
     "selo": "REGTOR000000TESTE0000000001", "natureza": "CEDULA_CREDITO_BANCARIO",
     "teor": TEOR},
    {"id": 8, "tipo": "AV", "numero": 2, "data_ato": "2026-12-16T09:00:00",
     "selo": "", "teor": "Averbação de exemplo, sem fecho."},
]


@pytest.fixture(autouse=True)
def _sem_pasta_da_instalacao(tmp_path):
    """A etiqueta do selo sem banco procura na pasta de dados: a do teste."""
    with mock.patch.dict(os.environ, {"CARTORIO_GESTAO_DATA": str(tmp_path)}):
        yield


def _claros(registro=REGISTRO, atos=ATOS, partes=PARTES):
    return FICHA.contexto(registro=dict(registro), atos=[dict(a) for a in atos],
                          partes=partes,
                          serventia={"ri_cidade": "Cidade Exemplo", "ri_uf": "MA"},
                          impresso_em="2026-12-15T17:00:24")


def _visivel(html: str) -> str:
    from html import unescape
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


# ------------------------------------------------------------- o HTML

def test_rotulo_do_modelo_em_negrito_e_o_dado_sem():
    html = FICHA.corpo_em_html(MODELO, _claros())
    for rotulo in ("NATUREZA:", "SITUAÇÃO:", "TÍTULO:", "DATA DO TÍTULO:",
                   "VALOR:", "PRENOTAÇÃO:", "PARTES:", "GARANTIA:", "CONDIÇÕES:",
                   "REGISTRO Nº"):
        assert f"<b>{rotulo}</b>" in html, rotulo
    # o dado não entra no negrito do rótulo
    assert "<b>NATUREZA:</b> CÉDULA DE CRÉDITO BANCÁRIO." in html
    assert "<b>DATA DO TÍTULO:</b> 04/11/2026." in html


def test_documento_pontuado_e_prenotacao_com_milhar():
    html = FICHA.corpo_em_html(MODELO, _claros())
    assert "MARIA DE EXEMPLO (EMITENTE), CPF nº 000.000.001-91" in html
    assert "BANCO DE EXEMPLO S.A. (CREDOR), CNPJ nº 12.345.678/0001-00." in html
    assert "00000000191" not in html
    assert "<b>PRENOTAÇÃO:</b> 12.345." in html
    # «a.m.» seguido do ponto do modelo não vira «a.m..»
    assert "1,2% a.m. " in _visivel(html) and "a.m.." not in html


def test_o_teor_vai_uma_vez_debaixo_da_cabeca_do_r():
    html = FICHA.corpo_em_html(MODELO, _claros())
    texto = _visivel(html)
    assert texto.count("PENHOR DE EXEMPLO. Pela Cédula") == 1
    assert "TEOR:" not in texto
    cabeca = ('<p class="ato-cab"><b>R-01/905 – CÉDULA DE CRÉDITO BANCÁRIO. '
              'PROTOCOLO Nº 12.345.</b></p>')
    assert cabeca in html
    assert html.index(cabeca) < html.index("PENHOR DE EXEMPLO. Pela")
    # o teor que já se fecha («dou fé») não ganha data na cabeça
    assert "Em 15/12/2026" not in texto


def test_cada_ato_abre_com_a_risca_e_o_sem_selo_se_diz():
    from ri_odt import SEPARADOR_DE_ATO_HTML
    html = FICHA.corpo_em_html(MODELO, _claros())
    assert html.count(SEPARADOR_DE_ATO_HTML) == 2
    assert ('<p class="ato-cab"><b>AV-02/905 – AVERBAÇÃO.</b> Em 16/12/2026. '
            '<b>(SEM SELO)</b></p>') in html
    # o carimbo do R fica como marca, sozinho no parágrafo, para o ODF
    assert "<p>@@CARIMBO_L3_7@@</p>" in html


def test_sem_paragrafo_vazio_e_rodape_com_data_legivel():
    html = FICHA.corpo_em_html(MODELO, _claros())
    assert "<p></p>" not in html
    assert "Ficha impressa do Livro 3 em 15/12/2026 às 17:00." in html
    assert "2026-12-15T" not in html


def test_registro_sem_r_lancado_tem_cabeca_sem_inventar_r01():
    """O acervo traz o teor e as averbações; o R-1 não foi lançado."""
    html = FICHA.corpo_em_html(MODELO, _claros(atos=[ATOS[1]]))
    assert ('<p class="ato-cab"><b>REGISTRO Nº 905 – CÉDULA DE CRÉDITO '
            'BANCÁRIO.</b></p>') in html
    assert "R-01/" not in html
    assert _visivel(html).count("PENHOR DE EXEMPLO. Pela Cédula") == 1


def test_modelo_sem_o_claro_teor_poe_o_r_no_atos():
    modelo = MODELO.replace("{teor}\n", "")
    html = FICHA.corpo_em_html(modelo, _claros())
    assert _visivel(html).count("PENHOR DE EXEMPLO. Pela Cédula") == 1
    assert "R-01/905" in html


def test_claro_desconhecido_sobe_como_no_format():
    with pytest.raises(KeyError):
        FICHA.corpo_em_html(MODELO + "{claro_que_nao_existe}", _claros())


def test_o_texto_simples_continua_preenchendo_com_os_mesmos_claros():
    """A conferência da tela e do catálogo é o `str.format` de sempre."""
    texto = MODELO.format(**_claros())
    assert "REGISTRO Nº 905." in texto
    assert "não é certidão" in texto


# ------------------------------------------------------------- o papel

def _odt(claros):
    sv = {"ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
          "serventia_titular": "FULANO DE EXEMPLO", "ri_substituta": "BELTRANA DE EXEMPLO"}
    dados = FICHA.montar_odt(modelo=MODELO, sv=sv, claros=claros,
                             usuario="Usuário de Teste", titulo="Livro 3")
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        return (z.read("content.xml").decode("utf-8"),
                z.read("styles.xml").decode("utf-8"), z.namelist())


def test_o_odt_sai_com_negrito_risca_e_cabeca_do_ato():
    corpo, estilos, nomes = _odt(_claros())
    assert 'text:style-name="T-negrito">NATUREZA:</text:span>' in corpo
    assert corpo.count('text:style-name="P-separa-ato"') >= 3   # 2 atos + rodapé
    assert 'text:style-name="P-ato-cab"' in corpo
    assert "@@CARIMBO" not in corpo and "@@" not in corpo
    assert "-----" not in corpo
    assert "<text:p/>" not in corpo                # nenhum parágrafo em branco
    assert "REGTOR000000TESTE0000000001" in corpo  # o carimbo do R


def test_o_cabecalho_e_a_grade_da_matricula():
    _, estilos, nomes = _odt(_claros())
    assert "LIVRO Nº 3 - REGISTRO AUXILIAR" in estilos
    assert "REGISTRO Nº 905" in estilos and "FICHA Nº" in estilos
    assert "Tabelião Registrador" in estilos
    assert "Tabeliã Registradora Substituta" in estilos
    # sem o brasão e a linha da serventia por cima da grade (a matrícula não os tem)
    assert "Pictures/brasao.jpg" not in nomes
    assert "Oficial: " not in estilos


def test_folha_numerica_do_acervo_continua_na_face_do_livro():
    _, estilos, _ = _odt(_claros(registro={**REGISTRO, "folha": "42"}))
    assert "FLS." in estilos and "FICHA Nº" not in estilos


# ------------------------------------------------------------- a prévia

def test_a_previa_da_tela_tem_a_forma_do_papel():
    import modelos_previa as PREVIA

    class _Form(dict):
        pass

    with mock.patch("modelos_elementos.partes_do_documento",
                    lambda con, alvo: [MODELO, "", ""]):
        corpo, codigo = PREVIA.resposta_previa(None, "RI_LIVRO3_FICHA", _Form())
    assert codigo == 200 and corpo["ok"], corpo
    assert 'class="ato-cab"' in corpo["html"]
    assert "<b>NATUREZA:</b>" in corpo["html"]
    assert "@@CARIMBO" not in corpo["html"]
