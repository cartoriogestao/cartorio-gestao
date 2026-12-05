"""A declaração da escritura contra o SCHEMA do DOI-Web, e não só contra a régua da casa.

    Em 05/12/2026 o DOI-Web recusou como INAPTAS as três escrituras da DOI de
    11/2026, gerada pelo sistema na v3.7.23. As quatro do Registro de Imóveis,
    no mesmo arquivo, passaram. Dois defeitos, nas palavras do validador:

      «O campo codigoNacionalMatricula não deve estar preenchido, quando o
       campo tipoServico não for 2 - Registro de Imóveis, ou o tipoLivro não
       for 1 - Lv.2-Registro Geral(matrícula)»   (escritura de duas matrículas)
      «/tipoImovel: integer encontrado, string esperado»   (imóvel rural, o 69
       que `nt_ato_imoveis.tipo_imovel`, coluna INTEGER, devolveu)

    A régua da casa (`ri_doi._conferir`) deixou os dois passarem: comparava
    `str(v)` com a tabela, e não sabia que o CNM é só do RI. Estes testes
    validam as escrituras — rural e urbana, com e sem CNM — contra o próprio
    `ri_doi_layout.json` (o `/api/layout-doiweb.json` da Receita) e contra as
    regras «Este campo somente deve ser incluído se…» do Manual de Importação.

    Os dados são inventados.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tools"))

import notas_doi as NDOI                                         # noqa: E402
import ri_doi                                                    # noqa: E402
import doi_so_escrituras as FERR                                # noqa: E402

CNS, IBGE = "999999", "2198765"
CPF_A, CPF_B = "52998224725", "11144477735"
# CNM fictício de 16 dígitos: é o que basta para o montador da CTP pô-lo no registro.
CNM = "000000.2.0004101-00"


def _ato(**c):
    return {"id": 900, "tipo": "ESCRITURA", "data": "2026-11-12", "livro": "30",
            "folha": "194", "doi_transacao": 11, "valor_transacao": 22500000,
            "doi_matricula": "4101", **c}


def _partes():
    return [{"id": 1, "nome": "MARIA", "documento": CPF_A, "qualificacao": "VENDEDOR",
             "participacao": "100,00"},
            {"id": 2, "nome": "JOSE", "documento": CPF_B, "qualificacao": "COMPRADOR",
             "participacao": "100,00"}]


def _rural(**c):
    # `tipo_imovel` INTEIRO, como a coluna de `nt_ato_imoveis` devolve.
    return {"matricula": "4101", "rural": 1, "tipo_imovel": 69,
            "denominacao": "Chácara Boa Vista", "localizacao": "zona rural do município",
            "area": "12,3456", "cib": "9.AB1.CD2-E", "codigo_incra": "950.000.111.222-3",
            "cnm": CNM, "valor_centavos": 5000000, "base_itbi_centavos": 5000000, **c}


def _urbano(**c):
    return {"matricula": "4102", "rural": 0, "tipo_imovel": 67,
            "denominacao": "RUA DAS FLORES, 10", "area": "360",
            "cnm": CNM.replace("4101", "4102"), "valor_centavos": 17500000,
            "base_itbi_centavos": 17500000, **c}


def _escritura(imoveis):
    decls = NDOI.declaracoes_da_escritura(_ato(), _partes(), imoveis, CNS, IBGE)
    assert [d["problemas"] for d in decls] == [[] for _ in decls]
    return [d["registro"] for d in decls]


def _arquivo(registros) -> str:
    """O arquivo como a tela da DOI o gera."""
    return NDOI.gerar_carga(registros, CNS, "2026-11")


# ------------------------------------------------------------ o validador do schema

def test_o_validador_diz_o_erro_do_doi_web_com_as_palavras_dele():
    (reg,) = _escritura([_rural()])
    reg = dict(reg, tipoImovel=69)
    assert "/tipoImovel: integer encontrado, string esperado" in \
        ri_doi.validar_no_schema(reg, ri_doi.DEFS["DeclaracaoDadosBasicosDTO"])
    assert any(e.startswith("/declaracoes/0/tipoImovel: integer encontrado")
               for e in FERR.validar_arquivo({"declaracoes": [reg]}))


@pytest.mark.parametrize("mexer, trecho", [
    (lambda r: r.update(campoQueNaoExiste=1), "/campoQueNaoExiste: campo que o layout não tem"),
    (lambda r: r.update(tipoImovel="70"), "/tipoImovel: '70' fora da tabela"),
    (lambda r: r.update(dataNegocioJuridico="12/11/2026"), "/dataNegocioJuridico: data inválida"),
    (lambda r: r.update(dataNegocioJuridico="2026-02-30"), "/dataNegocioJuridico: data inválida"),
    (lambda r: r.update(valorOperacaoImobiliaria="225000"), "/valorOperacaoImobiliaria: string encontrado"),
    (lambda r: r.update(indicadorPermutaBens=0), "/indicadorPermutaBens: integer encontrado, boolean"),
    (lambda r: r.update(adquirentes=[]), "/adquirentes: precisa de 1"),
    (lambda r: r.pop("destinacao"), ": falta destinacao"),
    (lambda r: r.update(cib="123456789"), "/cib: passa de 8"),
    (lambda r: r["alienantes"][0].update(ni="123"), "/alienantes/0/ni: tem menos de 11"),
    (lambda r: r["alienantes"][0].update(regimeBens=2), "/alienantes/0/regimeBens: integer encontrado"),
])
def test_o_validador_pega_o_que_o_schema_recusa(mexer, trecho):
    (reg,) = _escritura([_rural()])
    assert ri_doi.validar_no_schema(reg, ri_doi.DEFS["DeclaracaoDadosBasicosDTO"]) == []
    reg = copy.deepcopy(reg)
    mexer(reg)
    erros = ri_doi.validar_no_schema(reg, ri_doi.DEFS["DeclaracaoDadosBasicosDTO"])
    assert any(trecho in e for e in erros), erros


def test_o_arquivo_inteiro_nao_aceita_nada_alem_das_declaracoes():
    assert FERR.validar_arquivo('{"declaracoes": [], "cns": "999999"}') == [
        "/cns: campo que o layout não tem"]


def test_palavra_nova_no_layout_para_a_conferencia(monkeypatch):
    # Um layout novo da Receita com regra que esta conferência não lê não
    # pode passar calado: seria a régua dizendo «passa» sem ter olhado.
    defs = copy.deepcopy(ri_doi.DEFS)
    defs["TipoImovel"]["exclusiveMinimum"] = 1
    monkeypatch.setattr(ri_doi, "DEFS", defs)
    with pytest.raises(ValueError, match="exclusiveMinimum"):
        ri_doi.validar_no_schema({"tipoImovel": "69"}, defs["DeclaracaoDadosBasicosDTO"])


# ------------------------------------------------------------ as escrituras

@pytest.mark.parametrize("imovel", [
    _rural(), _rural(cnm=None), _urbano(), _urbano(cnm=None),
], ids=["rural-com-cnm", "rural-sem-cnm", "urbana-com-cnm", "urbana-sem-cnm"])
def test_a_escritura_passa_no_schema_do_doi_web(imovel):
    (reg,) = _escritura([imovel])
    assert reg["tipoServico"] == "1" and reg["tipoAto"] == "1"
    assert "codigoNacionalMatricula" not in reg
    assert isinstance(reg["tipoImovel"], str)
    assert reg["tipoImovel"] == str(imovel["tipo_imovel"])
    assert ri_doi.conferir_layout(reg) == []
    assert FERR.validar_arquivo(_arquivo([reg])) == []


def test_escritura_de_duas_matriculas_com_cnm_sai_sem_o_cnm_nas_duas():
    # O caso da escritura de duas matrículas: as duas declarações traziam o CNM.
    a, b = _escritura([_rural(), _rural(matricula="4103", cnm=CNM.replace("4101", "4103"),
                                         tipo_imovel=None)])
    assert "codigoNacionalMatricula" not in a and "codigoNacionalMatricula" not in b
    assert (a["tipoImovel"], b["tipoImovel"]) == ("69", "69")   # sem tipo: rural padrão
    assert (a["matricula"], b["matricula"]) == ("0004101", "0004103")
    assert FERR.validar_arquivo(_arquivo([a, b])) == []


def test_o_quadro_antigo_tambem_sai_com_o_tipo_em_texto():
    ato = _ato(doi_tipo_imovel=67, doi_endereco="RUA DAS FLORES, 10", doi_area="360")
    reg, prob = NDOI.declaracao_da_escritura(ato, _partes(), CNS, IBGE)
    assert prob == [] and reg["tipoImovel"] == "67"
    assert FERR.validar_arquivo(_arquivo([reg])) == []


def test_a_regua_da_casa_recusa_o_que_o_doi_web_recusou():
    (reg,) = _escritura([_rural()])
    com_cnm = dict(reg, codigoNacionalMatricula="0000002000410100")
    assert any("codigoNacionalMatricula vai só no Registro de Imóveis" in e
               for e in ri_doi.conferir_layout(com_cnm))
    inteiro = dict(reg, tipoImovel=69)
    assert any("tipoImovel tem de ser texto" in e for e in ri_doi.conferir_layout(inteiro))


@pytest.mark.parametrize("campo, valor", [
    ("tipoLivro", "1"), ("naturezaTitulo", "2"), ("existeDoiAnterior", False),
    ("numeroRegistroAverbacao", "0000001"), ("numeroRegistro", "12"),
])
def test_campo_de_outro_servico_nao_vai_na_escritura(campo, valor):
    (reg,) = _escritura([_urbano()])
    posto = dict(reg, **{campo: valor})
    assert campo not in ri_doi.no_layout_do_doiweb(posto)       # o normalizador tira
    assert any(campo in e for e in ri_doi.conferir_servico(posto))  # a régua acusa


# ------------------------------------------------------------ o RI não muda

def _do_ri():
    ato = {"id": 1, "tipo": "R", "numero": 7, "data_ato": "2026-11-05",
           "teor": "R-07 – COMPRA E VENDA. Escritura pública de compra e venda.",
           "natureza_titulo": ""}
    m = {"numero": "4019", "rural_urbano": "URBANO", "area_valor": "360",
         "logradouro": "RUA DAS FLORES", "numero_predial": "10", "bairro": "CENTRO",
         "cep": "99999999", "cnm": ""}
    partes = [{"id": 1, "papel": "transmitente", "nome": "A",
               "documento_numero": CPF_A, "participacao": "100"},
              {"id": 2, "papel": "adquirente", "nome": "B",
               "documento_numero": CPF_B, "participacao": "100"}]
    dados = {"operacao": "11", "data_negocio": "2026-11-01", "valor_operacao": "1000,00",
             "valor_base_itbi": "1000,00", "forma_pagamento": "5", "folha_ato": "1v-2",
             "tipo_imovel": 71}
    return ri_doi.montar(ato, m, partes, dados, CNS, IBGE)


def test_o_ri_com_livro_2_continua_com_o_cnm_e_passa_no_schema():
    reg = _do_ri()
    assert reg["tipoServico"] == "2" and reg["tipoLivro"] == "1"
    assert len(reg["codigoNacionalMatricula"]) == 16
    assert reg["tipoImovel"] == "71"
    assert ri_doi.conferir_layout(reg) == []
    assert FERR.validar_arquivo(_arquivo([reg])) == []


def test_o_arquivo_do_mes_com_escrituras_e_ri_passa_inteiro():
    escrituras = _escritura([_rural(), _urbano()])
    assert FERR.validar_arquivo(_arquivo(escrituras + [_do_ri()])) == []


# ------------------------------------------------------------ refazer o arquivo gerado

def _arquivo_como_saiu_na_v3_7_23():
    """Escrituras com CNM e `tipoImovel` inteiro, e o RI correto, juntos."""
    a, b = _escritura([_rural(), _urbano()])
    a = dict(a, codigoNacionalMatricula="0000002000410100", tipoImovel=69)
    b = dict(b, codigoNacionalMatricula="0000002000410200")
    return json.dumps({"declaracoes": [a, b, _do_ri()]}, ensure_ascii=False, indent=2)


def test_do_arquivo_gerado_saem_so_as_escrituras_corrigidas():
    gerado = _arquivo_como_saiu_na_v3_7_23()
    assert len(FERR.validar_arquivo(gerado)) == 3   # 2 CNM fora do RI + 1 tipo
    doc, mudancas = FERR.declaracoes_do_servico(gerado, "1")
    assert [r["tipoServico"] for r in doc["declaracoes"]] == ["1", "1"]
    assert mudancas == [
        {"indice": 0, "folha": "194", "tirados": ["codigoNacionalMatricula"],
         "virou_texto": ["tipoImovel"]},
        {"indice": 1, "folha": "194", "tirados": ["codigoNacionalMatricula"],
         "virou_texto": []}]
    assert FERR.validar_arquivo(doc) == []
    # Fora o que se corrigiu, é a MESMA declaração do arquivo gerado.
    original = json.loads(gerado)["declaracoes"]
    for antes, depois in zip(original, doc["declaracoes"]):
        antes = {k: v for k, v in antes.items() if k != "codigoNacionalMatricula"}
        assert depois == dict(antes, tipoImovel=str(antes["tipoImovel"]))


def test_o_ri_que_ja_passou_nao_muda_ao_ser_refeito():
    gerado = _arquivo_como_saiu_na_v3_7_23()
    doc, mudancas = FERR.declaracoes_do_servico(gerado, "2")
    assert doc["declaracoes"] == [json.loads(gerado)["declaracoes"][2]]
    assert mudancas[0]["tirados"] == [] and mudancas[0]["virou_texto"] == []


def test_a_ferramenta_escreve_ao_lado_e_nao_sobrescreve(tmp_path, capsys):
    entrada = tmp_path / "DOI_999999_202611.json"
    entrada.write_text(_arquivo_como_saiu_na_v3_7_23(), encoding="utf-8")
    antes = entrada.read_bytes()

    assert FERR.main([str(entrada)]) == 0
    saida = tmp_path / "DOI_999999_202611_escrituras.json"
    doc = json.loads(saida.read_text(encoding="utf-8"))
    assert len(doc["declaracoes"]) == 2
    assert FERR.validar_arquivo(doc) == []
    assert entrada.read_bytes() == antes                     # o gerado não muda
    relato = capsys.readouterr().out
    assert "sha256" in relato and "codigoNacionalMatricula" in relato
    assert CPF_A not in relato and "0004101" not in relato   # nomes de campo, nunca valores

    assert FERR.main([str(entrada)]) == 2                    # já existe: não escreve
    assert FERR.main([str(entrada), "--saida", str(entrada)]) == 2
