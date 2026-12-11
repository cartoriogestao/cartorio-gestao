"""O cônjuge «ignorado» no casamento e o assento segurado fora da carga (T063-C).

O SIRC-Web recusou seis casamentos de 2016 a 2022 do lote 1 da carga, nos dois
cônjuges: «Atributo do primeiro cônjuge ignorado preenchido ou não ignorado
vazio» (data de nascimento, ocupação, nome depois do casamento), documentos sem
CPF, logradouro, número, município e UF. Decisão do titular (11/12/2026):
quando a ficha não tem o dado, vai o marcador «ignorado» do campo. Estes testes
guardam:

    · sem nenhum dado, os oito marcadores nos dois cônjuges, na ordem do
      `xs:sequence` de `conjugeAbstrato`, e o lote válido contra o XSD;
    · com o dado, o dado e nenhum marcador dele (a ocupação é sempre ignorada:
      a casa não tem a tabela CBO-CNIS);
    · com CPF, nenhum marcador de documentos;
    · o nome de casada segue como na T062;
    · na alteração do acervo, o marcador que a inclusão não tinha não é
      mudança de dado; o dado novo do cônjuge vai a confirmar;
    · o ADMIN segura um assento fora da carga, com motivo, e o libera.

**O SIRC nunca é chamado.** Nomes, datas, CPFs e matrículas são inventados.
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

import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import AGORA, _con, casa          # noqa: E402,F401
from test_sirc_carga_acervo_fase7 import (                       # noqa: E402
    _abrir, _acervo, _auditorias, _carga, _cpf, _ids, _retido, _token)
from test_sirc_nome_pos_casamento_t062 import (                  # noqa: E402
    CASADA, ESPECIAL, NUBENTE2, XSD, _casamento, _lote_valido)

pytestmark = pytest.mark.lento

#: Os campos do cônjuge na ordem do `xs:sequence` de `conjugeAbstrato`, como
#: sai sem nenhum dado (as filiações ficam no lugar delas).
SEM_DADO = [
    "codigoIBGEMunicipioLogradouroConjugeIgnorado",
    "codigoIBGEUFLogradouroConjugeIgnorado",
    "codigoOcupacaoSDCIgnorado",
    "dataNascimentoIgnorada",
    "cpfConjugeIgnorado",
    "documentosConjugeIgnorado",
    "filiacoesConjuge", "filiacoesConjuge",
    "logradouroConjugeIgnorado",
    "nome", "nomeEspecial",
    "nomeConjugePosCasamentoIgnorado",
    "numeroLogradouroConjugeIgnorado",
    "sexo",
]
MARCADORES = [n for n in SEM_DADO if n.endswith(("Ignorado", "Ignorada"))
              and n != "cpfConjugeIgnorado"]
CPF1 = _cpf("987650432")


def _sequencia_do_xsd() -> list[str]:
    raiz = etree.parse(str(XSD)).getroot()
    xs = "{http://www.w3.org/2001/XMLSchema}"
    tipo = next(t for t in raiz.iter(f"{xs}complexType")
                if t.get("name") == "conjugeAbstrato")
    return [e.get("name") for e in tipo.find(f"{xs}sequence")]


def _filhos(xml: str, n: int) -> list:
    raiz = etree.fromstring(xml.encode("utf-8"))
    return list(raiz.find(f".//conjuge{n}"))


def _municipio(con):
    con.execute(
        """INSERT INTO ib_municipios (codigo_ibge, codigo_uf, codigo_mun, uf,
               nome, nome_norm, origem, criado_em)
           VALUES (2198765, 21, '98765', 'MA', 'Cidade Exemplo',
                   'cidade exemplo', 'TESTE', ?)""", (AGORA,))


def _com_os_dados(con, aid, *, cpf_no_1=True):
    _municipio(con)
    for papel, data, endereco in (
            ("NUBENTE1", "1990-03-04", "Rua das Flores, 12, Centro"),
            ("NUBENTE2", "1992-07-08", "Avenida Inventada, s/n")):
        con.execute(
            """UPDATE rc_pessoas SET data_nascimento=?, endereco=?,
                   cidade='Cidade Exemplo', uf='MA', profissao='lavrador'
                WHERE assento_id=? AND papel=?""",
            (data, endereco, aid, papel))
    if cpf_no_1:
        con.execute("""UPDATE rc_pessoas SET documento_tipo='CPF',
                           documento_numero=? WHERE assento_id=? AND
                           papel='NUBENTE1'""", (CPF1, aid))
    con.commit()


# ------------------------------------------------ o XML do casamento


def test_os_campos_sao_os_do_xsd_e_o_dicionario_os_conhece():
    seq = _sequencia_do_xsd()
    for nome in (*SIRC.DADOS_DO_CONJUGE, *SIRC.MARCADORES_DO_CONJUGE):
        assert nome in seq, nome
    for dado in SIRC.DADOS_DO_CONJUGE:
        assert SIRC.MARCADOR_IGNORADO[dado] in seq


def test_sem_nenhum_dado_vao_todos_os_marcadores_na_ordem_do_xsd(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, numero=31))      # valida no XSD
    seq = _sequencia_do_xsd()
    for n in (1, 2):
        filhos = _filhos(xml, n)
        nomes = [f.tag for f in filhos]
        assert nomes == SEM_DADO, n
        assert [seq.index(x) for x in nomes] == sorted(seq.index(x) for x in nomes)
        valores = {f.tag: f.text for f in filhos if f.tag in MARCADORES}
        assert valores == {m: "true" for m in MARCADORES}
        assert next(f.text for f in filhos if f.tag == "cpfConjugeIgnorado") == "true"


def test_com_os_dados_vai_o_dado_e_nenhum_marcador_dele(casa):
    con = _con(casa)
    aid = _casamento(con, numero=32, nome_pos1="PEDRO NUNES DIAS", nome_pos2=CASADA)
    _com_os_dados(con, aid)
    xml = _lote_valido(con, aid)                             # valida no XSD
    um = {f.tag: f.text for f in _filhos(xml, 1)}
    dois = {f.tag: f.text for f in _filhos(xml, 2)}
    assert um["codigoIBGEMunicipioLogradouroConjuge"] == "219876"
    assert um["codigoIBGEUFLogradouroConjuge"] == "21"
    assert um["dataNascimento"] == "1990-03-04T00:00:00.000-03:00"
    assert um["logradouroConjuge"] == "Rua das Flores"
    assert um["numeroLogradouroConjuge"] == "12"
    assert dois["logradouroConjuge"] == "Avenida Inventada"
    assert dois["numeroLogradouroConjuge"] == "S/N"
    assert dois["dataNascimento"] == "1992-07-08T00:00:00.000-03:00"
    for bloco in (um, dois):
        marcas = [t for t in bloco if t.endswith(("Ignorado", "Ignorada"))]
        # A ocupação é código CBO-CNIS, que a casa não tem: sempre ignorada.
        # `cpfConjugeIgnorado` já existia e sai `false` com o CPF.
        assert set(marcas) <= {"codigoOcupacaoSDCIgnorado", "cpfConjugeIgnorado",
                               "documentosConjugeIgnorado"}
        assert "codigoOcupacaoSDCIgnorado" in marcas
        assert "nomeConjugePosCasamentoIgnorado" not in marcas


def test_com_cpf_nao_vai_marcador_de_documentos(casa):
    con = _con(casa)
    aid = _casamento(con, numero=33)
    _com_os_dados(con, aid, cpf_no_1=True)
    xml = _lote_valido(con, aid)
    um = [f.tag for f in _filhos(xml, 1)]
    dois = [f.tag for f in _filhos(xml, 2)]
    assert "documentosConjuge" in um and "documentosConjugeIgnorado" not in um
    assert f"<numero>{CPF1}</numero>" in xml
    assert "<cpfConjugeIgnorado>false</cpfConjugeIgnorado>" in xml
    # o segundo cônjuge, sem CPF, leva os dois marcadores
    assert "documentosConjuge" not in dois
    assert "cpfConjugeIgnorado" in dois and "documentosConjugeIgnorado" in dois


def test_o_nome_de_casada_segue_como_na_t062(casa):
    con = _con(casa)
    xml = _lote_valido(con, _casamento(con, numero=34, nome_pos2=CASADA))
    dois = SIRC._texto(xml.split("<conjuge2>")[1].split("</conjuge2>")[0])
    assert (f"<nome>{NUBENTE2}</nome><nomeEspecial>false</nomeEspecial>"
            f"<nomeConjugePosCasamento>{CASADA}</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>false</nomeConjugePosCasamentoEspecial>"
            "<numeroLogradouroConjugeIgnorado>") in dois
    assert "nomeConjugePosCasamentoIgnorado" not in dois
    # o primeiro cônjuge não mudou de nome: o marcador, e não o campo
    um = xml.split("<conjuge1>")[1].split("</conjuge1>")[0]
    assert "<nomeConjugePosCasamentoIgnorado>true</nomeConjugePosCasamentoIgnorado>" in um
    assert "<nomeConjugePosCasamento>" not in um


@pytest.mark.parametrize("nome_pos, sai", [
    # caso 3: a ficha não tem o dado (ou declara que não se sabe)
    (None, ""), ("", ""), ("   ", ""), ("IGNORADO", ""), ("NÃO DECLARADO", ""),
    ("DESCONHECIDO", ""), ("NÃO CONSTA", ""),
    # caso 2: não mudou — vai o próprio nome, nunca «MESMO»
    ("O MESMO", NUBENTE2), ("o mesmo.", NUBENTE2), ("A MESMA", NUBENTE2),
    ("MESMA", NUBENTE2), (NUBENTE2, NUBENTE2),
    ("Clara Exemplo Dias", NUBENTE2), ("CLARA EXEMPLO DIÁS", NUBENTE2),
    # caso 1: mudou — como na T062
    (CASADA, CASADA), (f"  {CASADA} ", CASADA),
])
def test_os_tres_casos_do_nome_depois_do_casamento(nome_pos, sai):
    assert SIRC.nome_pos_do_sirc({"nome": NUBENTE2, "nome_pos": nome_pos}) == sai


def test_sem_o_nome_do_conjuge_nao_ha_o_que_repetir():
    assert SIRC.nome_pos_do_sirc({"nome": "", "nome_pos": "O MESMO"}) == ""
    assert SIRC.nome_pos_do_sirc(None) == ""


def test_o_nome_repetido_leva_a_marca_calculada_sobre_ele(casa):
    """«O MESMO» de quem tem nome especial: vai o nome, com a marca true."""
    con = _con(casa)
    aid = _casamento(con, numero=36, nome_pos2="O MESMO")
    con.execute("UPDATE rc_pessoas SET nome=? WHERE assento_id=? AND papel='NUBENTE2'",
                (ESPECIAL, aid))
    con.commit()
    xml = _lote_valido(con, aid)                             # valida no XSD
    dois = xml.split("<conjuge2>")[1].split("</conjuge2>")[0]
    assert (f"<nomeConjugePosCasamento>{ESPECIAL}</nomeConjugePosCasamento>"
            "<nomeConjugePosCasamentoEspecial>true</nomeConjugePosCasamentoEspecial>"
            "<numeroLogradouroConjugeIgnorado>") in dois
    assert "nomeConjugePosCasamentoIgnorado" not in dois


def test_a_regua_o_nome_repetido_que_a_inclusao_nao_tinha_vai_a_confirmar():
    """Como está a régua (sem mudança na T063-C): o nome repetido do caso 2,
    num casamento que já está no SIRC sem o campo, é diferença com caixa."""
    inc = _inclusao_antiga()
    alt = {**inc, "conjuge1[1]/nomeConjugePosCasamento": "NUBENTE 1 INVENTADO",
           "conjuge1[1]/nomeConjugePosCasamentoEspecial": "false"}
    r = ALTA.comparar(inc, alt)
    assert r["recusas"] == []
    assert [(x["campo"], x["porque"]) for x in r["a_confirmar"]] == [
        ("conjuge1[1]/nomeConjugePosCasamento", ALTA.PORQUE_NOME_POS_NOVO)]


def test_a_alteracao_tambem_leva_os_marcadores(casa):
    """A alteração é a MESMA montagem, com a tag trocada."""
    con = _con(casa)
    aid = _casamento(con, numero=35)
    registro = dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, regime_bens FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())
    xml = SIRC._registro_casamento(con, {**registro, "atos": [{
        "tipo": "ANOTACAO", "data_ato": AGORA[:10], "fundamento":
        "Anotação de teste, inventada, com texto suficiente"}]})
    assert xml.startswith("<registroCasamentoAlteracao>")
    for m in MARCADORES:
        assert xml.count(f"<{m}>true</{m}>") == 2, m


# ------------------------------------------------ a régua da alteração do acervo


def _inclusao_antiga() -> dict:
    """O que a carga subiu antes da T063-C: o cônjuge só com nome e CPF."""
    saida = {}
    for n in (1, 2):
        saida.update({f"conjuge{n}[1]/cpfConjugeIgnorado": "true",
                      f"conjuge{n}[1]/nome": f"NUBENTE {n} INVENTADO",
                      f"conjuge{n}[1]/nomeEspecial": "false",
                      f"conjuge{n}[1]/sexoIgnorado": "true"})
    return saida


def test_a_regua_o_marcador_novo_nao_e_mudanca_de_dado():
    inc = _inclusao_antiga()
    alt = {**inc, **{f"conjuge{n}[1]/{m}": "true" for n in (1, 2)
                     for m in MARCADORES}}
    r = ALTA.comparar(inc, alt)
    assert r["recusas"] == [] and r["a_confirmar"] == []
    assert len(r["permitidas"]) == 2 * len(MARCADORES)
    assert {x["porque"] for x in r["permitidas"]} == {ALTA.PORQUE_MARCADOR_DO_CONJUGE}


def test_a_regua_o_dado_novo_do_conjuge_vai_a_confirmar_com_a_caixa():
    inc = _inclusao_antiga()
    alt = {**inc, "conjuge1[1]/dataNascimento": "1990-03-04T00:00:00.000-03:00",
           "conjuge1[1]/logradouroConjuge": "Rua das Flores"}
    r = ALTA.comparar(inc, alt)
    assert r["recusas"] == []
    assert sorted(x["campo"] for x in r["a_confirmar"]) == [
        "conjuge1[1]/dataNascimento", "conjuge1[1]/logradouroConjuge"]
    assert all(x["porque"] == ALTA.PORQUE_DADO_DO_CONJUGE_NOVO and x["token"]
               for x in r["a_confirmar"])


def test_a_regua_nao_alcanca_a_filiacao_nem_o_marcador_false():
    inc = _inclusao_antiga()
    alt = {**inc,
           "conjuge1[1]/filiacoesConjuge[1]/dataNascimentoIgnorada": "true",
           "conjuge1[1]/logradouroConjugeIgnorado": "false"}
    r = ALTA.comparar(inc, alt)
    assert sorted(x["campo"] for x in r["recusas"]) == [
        "conjuge1[1]/filiacoesConjuge[1]/dataNascimentoIgnorada",
        "conjuge1[1]/logradouroConjugeIgnorado"]


def test_a_regua_o_marcador_que_sai_porque_o_dado_entra_passa():
    """A inclusão feita depois da T063-C já leva o marcador; a ficha ganha o
    dado. O dado vai a confirmar; o marcador que sai, não."""
    inc = {**_inclusao_antiga(),
           "conjuge2[1]/nomeConjugePosCasamentoIgnorado": "true",
           "conjuge2[1]/dataNascimentoIgnorada": "true",
           "conjuge2[1]/logradouroConjugeIgnorado": "true"}
    alt = {**_inclusao_antiga(),
           "conjuge2[1]/nomeConjugePosCasamento": CASADA,
           "conjuge2[1]/nomeConjugePosCasamentoEspecial": "false",
           "conjuge2[1]/dataNascimento": "1992-07-08T00:00:00.000-03:00",
           "conjuge2[1]/logradouroConjugeIgnorado": "true"}
    r = ALTA.comparar(inc, alt)
    assert r["recusas"] == []
    assert sorted(x["campo"] for x in r["a_confirmar"]) == [
        "conjuge2[1]/dataNascimento", "conjuge2[1]/nomeConjugePosCasamento"]
    sai = sorted(x["campo"] for x in r["permitidas"]
                 if x["porque"] == ALTA.PORQUE_MARCADOR_DO_CONJUGE_SAI)
    assert sai == ["conjuge2[1]/dataNascimentoIgnorada",
                   "conjuge2[1]/nomeConjugePosCasamentoIgnorado"]


def test_a_regua_o_marcador_que_sai_sem_o_dado_recusa():
    inc = {**_inclusao_antiga(), "conjuge1[1]/dataNascimentoIgnorada": "true"}
    r = ALTA.comparar(inc, _inclusao_antiga())
    assert [x["campo"] for x in r["recusas"]] == ["conjuge1[1]/dataNascimentoIgnorada"]


def test_a_regua_o_dado_que_a_inclusao_tinha_e_some_recusa():
    inc = {**_inclusao_antiga(), "conjuge1[1]/dataNascimento": "1990-03-04T00:00:00.000-03:00"}
    alt = {**_inclusao_antiga(), "conjuge1[1]/dataNascimentoIgnorada": "true"}
    r = ALTA.comparar(inc, alt)
    assert [x["campo"] for x in r["recusas"]] == ["conjuge1[1]/dataNascimento"]


# ------------------------------------------------ o assento segurado pelo ADMIN

MOTIVO = "matrícula a conferir no livro pelas escreventes"


def test_o_segurado_sai_da_montagem_e_vai_a_retidos_com_o_motivo(casa):
    con = _con(casa)
    a = _acervo(con, termo=1)
    b = _acervo(con, termo=2, data_ato="1980-05-03")
    valor = SIRC.com_o_assento_segurado("", b, MOTIVO)
    con.commit()
    c = SIRC.carga_do_acervo(con, cns="000000", segurados=valor)
    assert _ids(c["prontos"]) == [a]
    assert all(b not in _ids(lote["registros"]) for lote in c["lotes"]
               if "registros" in lote)
    assert all(f":{b}:" not in "|".join(lote.get("referencias") or [])
               for lote in c["lotes"])
    x = _retido(c, b)
    assert x["categoria"] == SIRC.SEGURADO_PELO_ADMIN
    assert x["faltas"][0] == f"segurado pelo ADMIN: {MOTIVO}"
    assert c["segurados"] == [{"assento_id": b, "motivo": MOTIVO}]
    assert c["por_motivo"] == {SIRC.SEGURADO_PELO_ADMIN: 1}


def test_o_liberado_volta(casa):
    con = _con(casa)
    a = _acervo(con, termo=1)
    valor = SIRC.com_o_assento_segurado("", a, MOTIVO)
    valor = SIRC.com_o_assento_segurado(valor, a, None)
    assert SIRC.segurados_da_carga(valor) == {}
    c = _carga(con)
    assert _ids(c["prontos"]) == [a] and c["retidos"] == []
    assert _ids(SIRC.carga_do_acervo(con, cns="000000", segurados=valor)
                ["prontos"]) == [a]


@pytest.mark.parametrize("motivo", [None, "", "   ", "curto", "123456789012",
                                    "a b c d e f g h i"])
def test_o_motivo_curto_e_recusado(motivo):
    with pytest.raises(SIRC.SircError):
        SIRC.com_o_assento_segurado("", 7, motivo if motivo is not None else "")


def test_o_valor_ilegivel_nao_segura_ninguem():
    assert SIRC.segurados_da_carga("") == {}
    assert SIRC.segurados_da_carga("isto não é json") == {}
    assert SIRC.segurados_da_carga("[1, 2]") == {}
    assert SIRC.segurados_da_carga('{"12": "x", "a": "y"}') == {12: "x"}


def _segurar(casa, aid, token, motivo=MOTIVO, acao="segurar", c=None):
    return (c or casa["c"]).post("/rcpn/sirc/carga/segurar", data={
        "csrf_token": token, "acao": acao, "assento_id": str(aid),
        "motivo": motivo})


def test_na_tela_o_admin_segura_e_libera_com_auditoria(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    aid = _acervo(con, termo=1)
    con.commit()
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Segurar fora da carga do SIRC" in html
    assert "Baixar o lote 1" in html
    token = _token(html)
    assert _segurar(casa, aid, token).status_code == 302
    assert SIRC.segurados_da_carga(casa["db"].get_setting(
        SIRC.CHAVE_DOS_SEGURADOS, "")) == {aid: MOTIVO}
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote" not in html
    assert f"segurado pelo ADMIN: {MOTIVO}" in html and "Liberar" in html
    segurou = _auditorias(casa, "SIRC_CARGA_ASSENTO_SEGURADO")
    assert [x["entity_id"] for x in segurou] == [aid]
    assert segurou[0]["username_snapshot"] == "mario"
    assert "matr" in segurou[0]["details"] and "conferir no livro" in segurou[0]["details"]

    assert _segurar(casa, aid, token, acao="liberar").status_code == 302
    assert SIRC.segurados_da_carga(casa["db"].get_setting(
        SIRC.CHAVE_DOS_SEGURADOS, "")) == {}
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote 1" in html and "segurado pelo ADMIN:" not in html
    liberou = _auditorias(casa, "SIRC_CARGA_ASSENTO_LIBERADO")
    assert [x["entity_id"] for x in liberou] == [aid]
    assert "conferir no livro" in liberou[0]["details"]


def test_na_tela_o_motivo_curto_e_recusado_e_nada_se_grava(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    aid = _acervo(con, termo=1)
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    assert _segurar(casa, aid, token, motivo="curto").status_code == 302
    assert casa["db"].get_setting(SIRC.CHAVE_DOS_SEGURADOS, "") == ""
    assert _auditorias(casa, "SIRC_CARGA_ASSENTO_SEGURADO") == []


def test_na_tela_so_se_segura_o_que_falta_na_carga(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    aid = _acervo(con, termo=1, origem="SISTEMA")            # não é do acervo
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    _segurar(casa, aid, token)
    _segurar(casa, 999999, token)
    assert casa["db"].get_setting(SIRC.CHAVE_DOS_SEGURADOS, "") == ""
    assert _auditorias(casa, "SIRC_CARGA_ASSENTO_SEGURADO") == []


@pytest.mark.parametrize("acao", ["segurar", "liberar"])
def test_quem_nao_e_admin_recebe_403(cg_casa, acao):
    from conftest import cg_login
    con = _con(cg_casa)
    aid = _acervo(con, termo=1)
    con.commit()
    antes = SIRC.com_o_assento_segurado("", aid, MOTIVO)
    cg_casa["db"].set_settings({SIRC.CHAVE_DOS_SEGURADOS: antes})
    cg_casa["db"].create_user("balcao", "BALCAO INVENTADO", "Senha#12345", "USER")
    c = cg_casa["c"]
    cg_login(c, "balcao", "Senha#12345")
    token = _token(_abrir(cg_casa))
    r = _segurar(cg_casa, aid, token, acao=acao, c=c)
    assert r.status_code == 403
    assert cg_casa["db"].get_setting(SIRC.CHAVE_DOS_SEGURADOS, "") == antes
    assert _auditorias(cg_casa, "SIRC_CARGA_ASSENTO_SEGURADO") == []
    assert _auditorias(cg_casa, "SIRC_CARGA_ASSENTO_LIBERADO") == []
