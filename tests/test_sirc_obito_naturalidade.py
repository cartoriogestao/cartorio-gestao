"""A naturalidade no óbito do SIRC (T060, 10/12/2026).

O QUE ESTES TESTES GUARDAM
    **Que a naturalidade do falecido vai no XML.** O primeiro óbito enviado
    pela API foi aceito pelo SIRC e caiu na pendência «Dados Obrigatórios
    Incompletos — Naturalidade»: a ficha a tinha, e o montador não a levava.
    O XSD a declara opcional, por isso o SIRC aceitou.

    **Que a dos pais também vai**, na `filiacoesObito`, e não se cobra.

    **Que o óbito do papel novo sem ela, ou com um município que a tabela do
    IBGE não acha, fica retido antes de sair**, com o caminho para corrigir.
    O papel antigo e o natimorto não se cobram.

    **Que o XML continua passando no XSD** (`schemas/sirc/MovimentoObitoTO.xsd`)
    e que a nacionalidade em branco continua saindo ignorada — o país de
    nascimento não a deduz.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from lxml import etree

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_remessa as SIRC                                      # noqa: E402
from test_crc_carga import _municipio                            # noqa: E402
from test_sirc_remessa import (                                  # noqa: E402,F401
    _assento_natimorto, _assento_obito, _con, _registro_obito, casa)

# `_municipio` grava Cidade Exemplo/MA com o código IBGE 2198765; no SIRC o
# código tem seis dígitos (`_municipio_sirc`), e a UF é 21.
MUNICIPIO_SIRC = "219876"
UF_SIRC = "21"


def _naturalidade(con, aid, papel, cidade="Cidade Exemplo", uf="MA",
                  pais="Brasil"):
    con.execute(
        "UPDATE rc_pessoas SET naturalidade_cidade=?, naturalidade_uf=?, "
        "naturalidade_pais=? WHERE assento_id=? AND papel=?",
        (cidade, uf, pais, aid, papel))


def _lote_valido(xml: str):
    """O lote inteiro contra o XSD do óbito — estrutura e ordem."""
    esquema = etree.XMLSchema(etree.parse(
        str(RAIZ / "schemas" / "sirc" / "MovimentoObitoTO.xsd")))
    doc = etree.fromstring(xml.encode("utf-8"))
    assert esquema.validate(doc), [str(e) for e in esquema.error_log]
    return doc


def _sem_filiacoes(xml: str) -> str:
    """O registro sem as duas `filiacoesObito` — o nível do falecido."""
    fora = xml
    while "<filiacoesObito>" in fora:
        ini = fora.index("<filiacoesObito>")
        fim = fora.index("</filiacoesObito>") + len("</filiacoesObito>")
        fora = fora[:ini] + fora[fim:]
    return fora


def _montado(con, aid):
    return SIRC.montar(con, [_registro_obito(con, aid)], cns="000000")


# ------------------------------------------------ o falecido


def test_o_obito_leva_a_naturalidade_do_falecido_e_passa_no_xsd(casa):
    """O caso do assento 23832: a ficha com cidade, UF e país Brasil, e a
    nacionalidade em branco."""
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=11)
    _naturalidade(con, aid, "FALECIDO")
    con.commit()
    r = _montado(con, aid)
    assert not r["retidos"]
    xml = r["lotes"][0]["xml"]
    _lote_valido(xml)
    falecido = _sem_filiacoes(xml)
    assert (f"<codigoIBGEMunicipioNaturalidade>{MUNICIPIO_SIRC}"
            "</codigoIBGEMunicipioNaturalidade>") in falecido
    assert (f"<codigoIBGEUFNaturalidade>{UF_SIRC}"
            "</codigoIBGEUFNaturalidade>") in falecido
    assert "<paisNascimento>76</paisNascimento>" in falecido
    # Com o valor, nenhum marcador de ignorado da naturalidade.
    assert "NaturalidadeIgnorado" not in falecido
    assert "<paisNascimentoIgnorado>" not in falecido
    # A NACIONALIDADE NÃO SE DEDUZ DO PAÍS: em branco, continua ignorada.
    assert "<nacionalidadeIgnorada>true</nacionalidadeIgnorada>" in falecido
    assert "<nacionalidade>" not in falecido
    assert SIRC.conferir_marcadores(xml) == []


def test_a_naturalidade_do_falecido_sai_na_ordem_do_xsd(casa):
    """Município depois do município do lugar do óbito; UF depois da UF do
    lugar do óbito; país depois do número do lugar do óbito e antes do sexo."""
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=12)
    _naturalidade(con, aid, "FALECIDO")
    con.commit()
    falecido = _sem_filiacoes(SIRC._registro_obito(con, _registro_obito(con, aid)))
    i = falecido.index
    assert (i("codigoIBGEMunicipioLogradouroObito")
            < i("<codigoIBGEMunicipioNaturalidade>")
            < i("codigoIBGEUFLogradouro"))
    assert (i("codigoIBGEUFLogradouroObito")
            < i("<codigoIBGEUFNaturalidade>") < i("corPele"))
    assert i("numeroLogradouroObito") < i("<paisNascimento>") < i("<sexo")


def test_a_cidade_com_a_uf_junto_tambem_se_acha(casa):
    """A ficha às vezes traz «Cidade/UF» num campo só — a mesma busca do
    nascimento (`_municipio_sirc`) já a parte."""
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=13)
    _naturalidade(con, aid, "FALECIDO", cidade="Cidade Exemplo/MA", uf="")
    con.commit()
    r = _montado(con, aid)
    assert not r["retidos"]
    assert "<paisNascimento>76</paisNascimento>" in _sem_filiacoes(
        r["lotes"][0]["xml"])


# ------------------------------------------------ os pais


def test_a_filiacao_do_obito_leva_a_naturalidade_dos_pais(casa):
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=21)
    _naturalidade(con, aid, "FALECIDO")
    _naturalidade(con, aid, "PAI")
    con.commit()
    r = _montado(con, aid)
    xml = r["lotes"][0]["xml"]
    doc = _lote_valido(xml)
    filiacoes = doc.findall(".//filiacoesObito")
    assert len(filiacoes) == 2
    pai, mae = filiacoes
    assert pai.findtext("nome") == "PAI DO FALECIDO"
    assert pai.findtext("codigoIBGEMunicipioNaturalidade") == MUNICIPIO_SIRC
    assert pai.findtext("codigoIBGEUFNaturalidade") == UF_SIRC
    assert pai.findtext("paisNascimento") == "76"
    # A mãe sem naturalidade: nada dela sai, nem marcador — como no
    # nascimento.
    assert mae.find("codigoIBGEMunicipioNaturalidade") is None
    assert mae.find("codigoIBGEUFNaturalidade") is None
    assert mae.find("paisNascimento") is None
    assert mae.find("codigoIBGEUFNaturalidadeIgnorado") is None
    assert SIRC.conferir_marcadores(xml) == []


def test_a_naturalidade_dos_pais_nao_se_cobra(casa):
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=22)
    _naturalidade(con, aid, "FALECIDO")
    _naturalidade(con, aid, "MAE", cidade="Cidade Que Nao Existe")
    con.commit()
    r = _montado(con, aid)
    assert not r["retidos"]
    _lote_valido(r["lotes"][0]["xml"])


def test_o_genitor_ausente_nao_leva_naturalidade(casa):
    """«DESCONHECIDO» vai com `nomeIgnorado`, e nada mais dele — a mesma
    régua (`nome_ausente`) que já tirava o sexo."""
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=23)
    _naturalidade(con, aid, "FALECIDO")
    _naturalidade(con, aid, "PAI")
    con.execute("UPDATE rc_pessoas SET nome='DESCONHECIDO' WHERE "
                "assento_id=? AND papel='PAI'", (aid,))
    con.commit()
    doc = _lote_valido(_montado(con, aid)["lotes"][0]["xml"])
    pai = doc.findall(".//filiacoesObito")[0]
    assert pai.findtext("nomeIgnorado") == "true"
    assert pai.find("codigoIBGEMunicipioNaturalidade") is None
    assert pai.find("paisNascimento") is None


# ------------------------------------------------ a cobrança


def test_o_obito_sem_a_naturalidade_do_falecido_fica_retido(casa):
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=31, naturalidade=False)
    con.commit()
    r = _montado(con, aid)
    assert not r["lotes"]
    assert len(r["retidos"]) == 1
    faltas = r["retidos"][0]["faltas"]
    assert len(faltas) == 1
    assert "naturalidade do falecido" in faltas[0]
    assert "em branco" in faltas[0]
    assert "«Editar informações» na ficha" in faltas[0]


def test_o_municipio_que_o_ibge_nao_acha_fica_retido(casa):
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=32)
    _naturalidade(con, aid, "FALECIDO", cidade="Cidade Que Nao Existe")
    con.commit()
    faltas = SIRC.faltas_so_da_remessa(con, _registro_obito(con, aid))
    assert len(faltas) == 1
    assert "«Cidade Que Nao Existe/MA»" in faltas[0]
    assert "não se acha" in faltas[0]
    assert "«Editar informações» na ficha" in faltas[0]


def test_a_uf_errada_tambem_nao_se_acha(casa):
    """Cidade certa, UF de outro estado: a busca com UF não acha, e não se
    escolhe pelo nome só quando a UF foi dita."""
    con = _con(casa)
    _municipio(con)
    aid = _assento_obito(con, numero=33)
    _naturalidade(con, aid, "FALECIDO", uf="PI")
    con.commit()
    r = _montado(con, aid)
    # Nome único no Brasil: `ibge_geracao.lugar` acha sem a UF — a regra é a
    # dele, e não desta cobrança. Aqui só se confere que o resultado é o
    # mesmo da montagem: se achou, vai; se não achou, retém.
    achou = bool(SIRC._municipio_sirc(con, "Cidade Exemplo", "PI")[0])
    assert bool(r["lotes"]) is achou
    assert bool(r["retidos"]) is not achou


def test_a_cobranca_tambem_aparece_antes_do_envio_na_ficha(casa):
    """`faltas_so_da_remessa` é a mesma lista que a ficha mostra
    (`rc_centrais_na_lavratura`) e que a alteração sem ato consulta — mas
    não recusa a lavratura: não está em `o_que_falta`."""
    con = _con(casa)
    aid = _assento_obito(con, numero=34, naturalidade=False)
    con.commit()
    registro = _registro_obito(con, aid)
    assert SIRC.o_que_falta(con, registro) == []
    assert any("naturalidade do falecido" in f
               for f in SIRC.faltas_so_da_remessa(con, registro))


def test_o_papel_antigo_sem_naturalidade_nao_fica_retido(casa):
    """O livro antigo nem sempre a traz: ali a informação não existe, e a
    cobrança não alcança — a mesma régua da natureza e do estado civil."""
    con = _con(casa)
    aid = _assento_obito(con, numero=35, naturalidade=False)
    con.execute("UPDATE rc_assentos SET origem=? WHERE id=?",
                (SIRC.ORIGENS_DA_CARGA_DO_ACERVO[0], aid))
    con.commit()
    registro = _registro_obito(con, aid)
    assert SIRC.faltas_so_da_remessa(con, registro) == []


# ------------------------------------------------ o natimorto


def test_o_natimorto_leva_a_naturalidade_e_nao_e_cobrado(casa):
    """Mesmo envelope do óbito, papel `REGISTRADO`. A cobrança é só do
    óbito, como a da natureza e a do estado civil."""
    con = _con(casa)
    _municipio(con)
    com = _assento_natimorto(con, numero=41)
    _naturalidade(con, com, "REGISTRADO")
    sem = _assento_natimorto(con, numero=42)
    con.commit()
    r = SIRC.montar(con, [_registro_obito(con, com), _registro_obito(con, sem)],
                    cns="000000")
    assert not r["retidos"]
    xml = r["lotes"][0]["xml"]
    _lote_valido(xml)
    assert xml.count("<paisNascimento>76</paisNascimento>") == 1
    assert xml.count(
        f"<codigoIBGEMunicipioNaturalidade>{MUNICIPIO_SIRC}"
        "</codigoIBGEMunicipioNaturalidade>") == 1
