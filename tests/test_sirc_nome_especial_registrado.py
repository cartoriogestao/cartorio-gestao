"""O nome especial no registrado, no cônjuge e no declarante (T057).

    O #766 pôs `nomeEspecial` nas filiações e no falecido. Faltavam o nome do
    REGISTRADO (nascimento), o do CÔNJUGE (casamento) e o do DECLARANTE do óbito
    (`nomeDeclaranteEspecial`) — com a MESMA régua (`nome_especial`, escrita só
    por `_tag_nome_especial`) e na posição do `xs:sequence` de cada XSD, que o
    teste confere validando o lote inteiro contra o XSD de `schemas/sirc`.

    E a alteração sem ato (`sirc_alteracao`) passa a ler a ausência pela régua
    da remessa (`nome_ausente`), e não pela antiga.

Todos os nomes e matrículas daqui são inventados.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from lxml import etree

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao as ALT                                     # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_remessa import (                                  # noqa: E402,F401
    _assento, _assento_casamento, _assento_obito, _con, _registro_obito, casa)

COMUM = "LUCAS INVENTADO ROCHA"
ESPECIAL = "MARIA DA SILVA FALECIDA"
XSD = {"NASCIMENTO": "MovimentoNascimentoTO.xsd",
       "CASAMENTO": "MovimentoCasamentoTO.xsd",
       "OBITO": "MovimentoObitoTO.xsd"}


def _lote_valido(con, registro, especie):
    """Monta o lote como a remessa monta, e valida contra o XSD — é isso que
    prova a POSIÇÃO da tag nova no `xs:sequence`."""
    m = SIRC.montar(con, [registro], cns="000000")
    assert not m["retidos"], m["retidos"]
    xml = m["lotes"][0]["xml"]
    esquema = etree.XMLSchema(etree.parse(str(RAIZ / "schemas" / "sirc" / XSD[especie])))
    assert esquema.validate(etree.fromstring(xml.encode("utf-8"))), \
        [str(e) for e in esquema.error_log]
    assert SIRC.conferir_marcadores(xml) == []
    return xml


def _sem_filiacoes(xml):
    return re.sub(r"<filiacoes\w+>.*?</filiacoes\w+>", "", xml)


# ------------------------------------------------ o registrado do nascimento


def _nascimento(con, nome, numero):
    aid = _assento(con, nome=nome, numero=numero)
    for papel, pessoa, sexo in (("PAI", "JOSE CARLOS SOUZA", "M"),
                                ("MAE", "ANA OLIVEIRA LIMA", "F")):
        con.execute("INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, "
                    "sexo, criado_em) VALUES (?,?,?,?,?,'2026-08-20T09:00')",
                    (aid, papel, pessoa, pessoa.lower(), sexo))
    con.commit()
    return dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, hora_fato, dnv FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())


@pytest.mark.parametrize("nome, marca", [(COMUM, "false"), (ESPECIAL, "true")])
def test_o_registrado_leva_nome_especial(casa, nome, marca):
    con = _con(casa)
    xml = _lote_valido(con, _nascimento(con, nome, 41), "NASCIMENTO")
    assert (f"<nome>{nome}</nome><nomeEspecial>{marca}</nomeEspecial>"
            in _sem_filiacoes(xml))


# ------------------------------------------------ o cônjuge do casamento


def _casamento(con, nubente1, nubente2, numero):
    aid = _assento_casamento(con, numero=numero, nubente1=nubente1,
                             nubente2=nubente2)
    con.commit()
    return dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, regime_bens FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())


def test_os_dois_conjuges_levam_nome_especial(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, COMUM, ESPECIAL, 42), "CASAMENTO")
    c1 = _sem_filiacoes(xml.split("<conjuge1>")[1].split("</conjuge1>")[0])
    c2 = _sem_filiacoes(xml.split("<conjuge2>")[1].split("</conjuge2>")[0])
    assert f"<nome>{COMUM}</nome><nomeEspecial>false</nomeEspecial>" in c1
    assert f"<nome>{ESPECIAL}</nome><nomeEspecial>true</nomeEspecial>" in c2


# ------------------------------------------------ o declarante do óbito


@pytest.mark.parametrize("nome, marca", [(COMUM, "false"), (ESPECIAL, "true")])
def test_o_declarante_leva_nome_declarante_especial(casa, nome, marca):
    con = _con(casa)
    aid = _assento_obito(con, numero=43, falecido="JOSE FICTICIO DE TAL",
                         declarante=nome)
    con.commit()
    xml = _lote_valido(con, _registro_obito(con, aid), "OBITO")
    assert (f"<nomeDeclarante>{nome}</nomeDeclarante>"
            f"<nomeDeclaranteEspecial>{marca}</nomeDeclaranteEspecial>") in xml
    assert "<nomeDeclaranteIgnorado>" not in xml


@pytest.mark.parametrize("texto", ["NÃO DECLARADO", "Ignorado.", "DESCONHECIDO"])
def test_o_declarante_ausente_sai_ignorado(casa, texto):
    con = _con(casa)
    aid = _assento_obito(con, numero=44, falecido="JOSE FICTICIO DE TAL",
                         declarante=texto)
    con.commit()
    xml = _lote_valido(con, _registro_obito(con, aid), "OBITO")
    assert "<nomeDeclaranteIgnorado>true</nomeDeclaranteIgnorado>" in xml
    assert "<nomeDeclarante>" not in xml
    assert "<nomeDeclaranteEspecial>" not in xml


# ------------------------------------------------ a alteração sem ato


@pytest.mark.parametrize("texto", ["NÃO DECLARADO", "PAI DESCONHECIDO",
                                   "Não consta no termo", "IGNORADO"])
def test_a_alteracao_le_a_ausencia_pela_regua_da_remessa(texto):
    assert SIRC.nome_ausente(texto)
    assert ALT._limpo(texto) == ""


@pytest.mark.parametrize("nome", [COMUM, ESPECIAL, "IGNACIO DECLARADO EXEMPLO"])
def test_a_alteracao_nao_engole_nome_de_gente(nome):
    assert ALT._limpo(nome) == nome
