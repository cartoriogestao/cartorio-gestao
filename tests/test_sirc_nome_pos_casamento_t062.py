"""O nome depois do casamento no SIRC (T062, 12/2026).

`nomeConjugePosCasamento` não saía no XML do casamento: o cônjuge que passou a
assinar outro nome ficava no SIRC só com o de solteiro(a). Decisão do titular
(item (a) do #781): mandar. Estes testes guardam:

    · o campo sai só de quem MUDOU de nome (`nome_pos` preenchido e diferente
      do nome; «O MESMO» e a ausência declarada não são troca), logo depois de
      `nomeEspecial` e com a marca `nomeConjugePosCasamentoEspecial` — e o
      lote continua válido contra o XSD de `schemas/sirc`, com e sem o campo;
    · na alteração do acervo, a inclusão subida sem o campo não recusa por
      «campo a mais»: o nome novo vai para confirmar, com a caixa dele; a troca
      de valor segue a régua das outras diferenças; e o ato sobre o nome de
      casado(a) com a ficha como antes fica retido dizendo onde corrigir.

**O SIRC nunca é chamado**: `sirc_cliente.enviar` é trocado no teste que
envia. Nomes, datas e matrículas daqui são inventados.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from lxml import etree

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_matricula as RCM                                       # noqa: E402
import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    AGORA, CNS, _con, _matricula, _preparar, _relatorio, _sirc, _subiu, casa)
from test_sirc_alteracao_acervo_muda_dado import _postar          # noqa: E402

pytestmark = pytest.mark.lento

NUBENTE1 = "PEDRO FICTICIO NUNES"
NUBENTE2 = "CLARA EXEMPLO DIAS"
CASADA = "CLARA EXEMPLO DIAS NUNES"
ESPECIAL = "CLARA EXEMPLO DIAS FALECIDA"           # palavra especial do manual
NOME_DE_CASADA = ("Retificação do nome de casada da contraente, art. 110 da "
                  "Lei 6.015/1973, a requerimento da interessada")
ART_110_OUTRO = ("Retificação administrativa da naturalidade do contraente, "
                 "art. 110 da Lei 6.015/1973")
NOTA = ("Averbação de nota administrativa à margem do termo, a requerimento "
        "das partes, sem alteração dos dados do registro")
XSD = RAIZ / "schemas" / "sirc" / "MovimentoCasamentoTO.xsd"


# ------------------------------------------------ a regra: quem mudou de nome


@pytest.mark.parametrize("nome_pos, sai", [
    (None, ""),
    ("", ""),
    ("   ", ""),
    ("O MESMO", ""),
    ("o mesmo.", ""),
    ("A MESMA", ""),
    ("IGNORADO", ""),
    ("NÃO DECLARADO", ""),
    (NUBENTE2, ""),
    ("Clara Exemplo Dias", ""),                    # só a caixa
    ("CLARA EXEMPLO DIÁS", ""),                    # só o acento
    (CASADA, CASADA),
    (f"  {CASADA} ", CASADA),
])
def test_so_sai_de_quem_mudou_de_nome(nome_pos, sai):
    assert SIRC.nome_pos_casamento({"nome": NUBENTE2, "nome_pos": nome_pos}) == sai


def test_sem_pessoa_nao_sai():
    assert SIRC.nome_pos_casamento({}) == ""
    assert SIRC.nome_pos_casamento(None) == ""


# ------------------------------------------------ o XML da remessa, contra o XSD


def _casamento(con, *, numero, nome_pos1=None, nome_pos2=None, origem="SISTEMA",
               ano=2023, data_ato=AGORA[:10]):
    matricula = RCM.compor(cns=CNS, ano=ano, livro_tipo="2", livro=4,
                           folha=10 + numero, termo=700 + numero)
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato,
               data_fato, situacao, origem, criado_em, matricula, regime_bens)
           VALUES ('RC_B','CASAMENTO',?,?,?,?,'ATIVO',?,?,?,?)""",
        (numero, f"{NUBENTE1} e {NUBENTE2}", data_ato, data_ato, origem, AGORA,
         matricula, "Comunhão Parcial de Bens"))
    aid = int(cur.lastrowid)
    for papel, nome, sexo, pos in (
            ("NUBENTE1", NUBENTE1, "M", nome_pos1),
            ("NUBENTE2", NUBENTE2, "F", nome_pos2),
            ("MAE_NUBENTE1", "MARTA FICTICIA NUNES", "F", None),
            ("PAI_NUBENTE1", "JOAO FICTICIO NUNES", "M", None),
            ("MAE_NUBENTE2", "ROSA EXEMPLO DIAS", "F", None),
            ("PAI_NUBENTE2", "PAULO EXEMPLO DIAS", "M", None)):
        con.execute(
            """INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, nome_pos,
                   sexo, criado_em) VALUES (?,?,?,?,?,?,?)""",
            (aid, papel, nome, nome.lower(), pos, sexo, AGORA))
    con.commit()
    return aid


def _registro(con, aid):
    return dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, regime_bens FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())


def _lote_valido(con, aid) -> str:
    m = SIRC.montar(con, [_registro(con, aid)], cns=CNS)
    assert not m["retidos"], m["retidos"]
    xml = m["lotes"][0]["xml"]
    esquema = etree.XMLSchema(etree.parse(str(XSD)))
    assert esquema.validate(etree.fromstring(xml.encode("utf-8"))), \
        [str(e) for e in esquema.error_log]
    assert SIRC.conferir_marcadores(xml) == []
    return xml


def _conjuge(xml, n):
    bloco = xml.split(f"<conjuge{n}>")[1].split(f"</conjuge{n}>")[0]
    return re.sub(r"<filiacoesConjuge>.*?</filiacoesConjuge>", "", bloco)


def test_sem_nome_pos_o_xml_e_valido_e_nao_leva_o_campo(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, numero=1))
    # T063-C: sem troca, só o marcador — nem o campo nem a marca do especial.
    assert "<nomeConjugePosCasamento>" not in xml
    assert "nomeConjugePosCasamentoEspecial" not in xml
    assert xml.count("<nomeConjugePosCasamentoIgnorado>true</nomeConjugePosCasamentoIgnorado>") == 2


def test_o_mesmo_nome_vai_repetido_no_campo(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, numero=2, nome_pos1="O MESMO",
                                       nome_pos2=NUBENTE2))
    # T063-C (11/12/2026): quem não mudou leva o próprio nome, sem marcador.
    assert (f"<nome>{NUBENTE1}</nome><nomeEspecial>false</nomeEspecial>"
            f"<nomeConjugePosCasamento>{NUBENTE1}</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>false</nomeConjugePosCasamentoEspecial>"
            ) in _conjuge(xml, 1)
    assert (f"<nome>{NUBENTE2}</nome><nomeEspecial>false</nomeEspecial>"
            f"<nomeConjugePosCasamento>{NUBENTE2}</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>false</nomeConjugePosCasamentoEspecial>"
            ) in _conjuge(xml, 2)
    assert "MESMO" not in xml
    assert "nomeConjugePosCasamentoIgnorado" not in xml


def test_com_nome_pos_sai_logo_depois_de_nome_especial(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, numero=3, nome_pos2=CASADA))
    # T063-C: o primeiro não mudou de nome — só o marcador.
    assert "<nomeConjugePosCasamento>" not in _conjuge(xml, 1)
    assert "nomeConjugePosCasamentoEspecial" not in _conjuge(xml, 1)
    assert "<nomeConjugePosCasamentoIgnorado>true</nomeConjugePosCasamentoIgnorado>" in _conjuge(xml, 1)
    # T063-C: entre a marca e o sexo vem `numeroLogradouroConjuge(Ignorado)`.
    assert (f"<nome>{NUBENTE2}</nome><nomeEspecial>false</nomeEspecial>"
            f"<nomeConjugePosCasamento>{CASADA}</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>false</nomeConjugePosCasamentoEspecial>"
            "<numeroLogradouroConjugeIgnorado>true</numeroLogradouroConjugeIgnorado>"
            "<sexo>FEMININO</sexo>") in _conjuge(xml, 2)
    assert "nomeConjugePosCasamentoIgnorado" not in _conjuge(xml, 2)


def test_os_dois_mudaram_e_a_marca_segue_a_regua_do_nome_especial(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, numero=4, nome_pos1="PEDRO NUNES DIAS",
                                       nome_pos2=ESPECIAL))
    assert ("<nomeConjugePosCasamento>PEDRO NUNES DIAS</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>false</nomeConjugePosCasamentoEspecial>"
            in _conjuge(xml, 1))
    assert (f"<nomeConjugePosCasamento>{ESPECIAL}</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>true</nomeConjugePosCasamentoEspecial>"
            in _conjuge(xml, 2))


# ------------------------------------------------ a régua da alteração do acervo


def test_a_regua_o_nome_novo_vai_a_confirmar_e_a_marca_passa():
    inc = {"conjuge2[1]/nome": NUBENTE2, "conjuge2[1]/nomeEspecial": "false"}
    alt = {**inc, "conjuge2[1]/nomeConjugePosCasamento": CASADA,
           "conjuge2[1]/nomeConjugePosCasamentoEspecial": "false"}
    for muda in (False, True):
        r = ALTA.comparar(inc, alt, muda_dado=muda)
        assert r["recusas"] == []
        [novo] = r["a_confirmar"]
        assert (novo["campo"], novo["inclusao"], novo["alteracao"]) == (
            "conjuge2[1]/nomeConjugePosCasamento", None, CASADA)
        assert novo["porque"] == ALTA.PORQUE_NOME_POS_NOVO
        assert novo["token"] == ALTA.token_da_diferenca(novo)
        assert [x["campo"] for x in r["permitidas"]] == [
            "conjuge2[1]/nomeConjugePosCasamentoEspecial"]


def test_a_regua_a_troca_do_nome_pos_e_diferenca():
    inc = {"conjuge2[1]/nomeConjugePosCasamento": CASADA}
    alt = {"conjuge2[1]/nomeConjugePosCasamento": "CLARA EXEMPLO NUNES"}
    com = ALTA.comparar(inc, alt, muda_dado=True)
    assert [x["campo"] for x in com["a_confirmar"]] == ["conjuge2[1]/nomeConjugePosCasamento"]
    assert com["a_confirmar"][0]["porque"] != ALTA.PORQUE_NOME_POS_NOVO
    sem = ALTA.comparar(inc, alt)
    assert [x["porque"] for x in sem["recusas"]] == ["valor diferente"]
    igual = ALTA.comparar(inc, dict(inc))
    assert igual["iguais"] == 1 and not igual["a_confirmar"] and not igual["recusas"]


def test_a_regua_o_nome_pos_que_some_recusa():
    r = ALTA.comparar({"conjuge2[1]/nomeConjugePosCasamento": CASADA}, {}, muda_dado=True)
    assert [x["porque"] for x in r["recusas"]] == ["campo a menos: o SIRC o apagaria"]


def _do_acervo(casa, numero, *, ato, nome_pos2=None):
    """Um casamento do acervo, a inclusão subida SEM o nome depois do casamento
    (como a carga subiu), e a ficha com `nome_pos2`."""
    con = _con(casa)
    aid = _casamento(con, numero=numero, origem="IMPORTACAO", ano=1980,
                     data_ato="1980-05-10")
    con.execute("INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, origem, "
                "criado_em) VALUES (?,?,?,?,?,?)",
                (aid, "AVERBACAO", "2026-10-20", ato, "MANUAL", AGORA))
    con.commit()
    mrc = _subiu(casa, aid)
    # T063-C: a inclusão sobe sem o campo, só com o marcador.
    xml = SIRC.montar(con, [_registro(con, aid)], cns=CNS)["lotes"][0]["xml"]
    assert "<nomeConjugePosCasamento>" not in xml
    assert "nomeConjugePosCasamentoEspecial" not in xml
    assert xml.count("<nomeConjugePosCasamentoIgnorado>true</nomeConjugePosCasamentoIgnorado>") == 2
    con.execute("UPDATE rc_pessoas SET nome_pos=? WHERE assento_id=? AND papel='NUBENTE2'",
                (nome_pos2, aid))
    con.commit()
    return aid, mrc


def test_o_nome_de_casada_corrigido_na_ficha_vai_a_confirmar(casa):
    aid, mrc = _do_acervo(casa, 11, ato=NOME_DE_CASADA, nome_pos2=CASADA)
    p = _preparar(casa, aid, mrc)
    assert p["erro_do_mrc"] == "" and p["mudam_dado"]
    assert ALTA.fora_do_xsd("CASAMENTO", p["xml"]) == []
    assert p["comparacao"]["recusas"] == [], p["comparacao"]["recusas"]
    assert [(x["campo"], x["alteracao"]) for x in p["comparacao"]["a_confirmar"]] == [
        ("conjuge2[1]/nomeConjugePosCasamento", CASADA)]
    assert p["retidos"] == [] and p["pode_enviar"]


def test_o_nome_de_casada_com_a_ficha_como_antes_fica_retido_e_diz_onde(casa):
    aid, mrc = _do_acervo(casa, 12, ato=NOME_DE_CASADA)
    p = _preparar(casa, aid, mrc)
    assert p["comparacao"]["a_confirmar"] == [] and p["comparacao"]["recusas"] == []
    [regua] = [x for x in p["retidos"] if ALTA.FICHA_COMO_ANTES in x]
    assert f"/rcpn/{aid}/editar" in regua and "nomeConjugePosCasamento" in regua
    assert "NÃO vai" not in regua
    assert not p["pode_enviar"]


def test_o_nome_novo_nao_disfarca_a_ficha_como_antes_de_outro_ato(casa):
    """Ato que muda OUTRO dado (a naturalidade), ficha igual à inclusão: o nome
    depois do casamento que a inclusão não levava aparece para confirmar, mas não
    prova que a ficha foi corrigida — fica retido."""
    aid, mrc = _do_acervo(casa, 13, ato=ART_110_OUTRO, nome_pos2=CASADA)
    p = _preparar(casa, aid, mrc)
    assert [x["porque"] for x in p["comparacao"]["a_confirmar"]] == [
        ALTA.PORQUE_NOME_POS_NOVO]
    assert any(ALTA.FICHA_COMO_ANTES in x for x in p["retidos"])
    assert not p["pode_enviar"]


def test_ato_que_nao_muda_dado_leva_o_nome_novo_com_a_caixa(casa, monkeypatch):
    aid, mrc = _do_acervo(casa, 14, ato=NOTA, nome_pos2=CASADA)
    p = _preparar(casa, aid, mrc)
    assert p["mudam_dado"] == [] and p["retidos"] == [] and p["pode_enviar"]
    [novo] = p["comparacao"]["a_confirmar"]
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    html = _postar(casa, aid, mrc).get_data(as_text=True)
    assert "confirme, uma a uma, as diferenças de valor" in html and s.chamadas == []
    html = _postar(casa, aid, mrc, [novo["token"]]).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in html and len(s.chamadas) == 1
    assert (f"<nomeConjugePosCasamento>{CASADA}</nomeConjugePosCasamento>"
            in s.chamadas[0][1])
