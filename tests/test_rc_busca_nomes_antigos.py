"""A pesquisa ampla acha a pessoa por QUALQUER nome que ela já teve — RC009.

Pedido do titular (02/12/2026): «preciso que a busca pegue tudo». Uma
conferência só achou o nascimento pelo nome de solteira, porque o de casada
morava só na anotação; outra achou um prenome trocado por correção no banco.

UM TESTE POR FONTE, e cada um prova as duas coisas: que a busca de antes NÃO
achava (a palavra procurada não está em nome atual nenhum) e que a de agora
acha, dizendo POR ONDE achou.
    1. `rc_pessoas.nome_pos` — o nome após o casamento;
    2. o texto das averbações, anotações e retificações (`rc_atos.teor`);
    3. os nomes do `dados_json` e o teor do assento (este, só no campo livre,
       salvo o nome depois de «passará a assinar-se …», que vale nos dois);
    4. o nome que a correção sobrescreveu (`audit_logs.details`) — inclusive
       o que a tela de correção passa a guardar.

Todos os nomes são de mentira. Os testes de banco são do PostgreSQL
(CG_TEST_BACKEND=pg), como os de `test_rc_busca`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_busca as B                                             # noqa: E402
from test_rc_busca import _acervo, _ids, _pessoa, con           # noqa: E402,F401

AGORA = "2026-08-26T09:00:00"


# ------------------------------------------------------------ puro


def test_no_texto_as_palavras_vem_na_ordem_e_perto():
    import re
    p = B.padrao_no_texto(["maria", "silva"])
    assert re.search(p, "a requerente MARIA DO SOCORRO DOS SANTOS SILVA, brasileira")
    assert re.search(p, "Maria Sílva")                       # acento e caixa
    assert not re.search(p, "MARIA, filha de JOSÉ SILVA")    # vírgula quebra
    assert not re.search(p, "SILVA MARIA")                   # fora de ordem
    assert not re.search(p, "MARIA A B C D E SILVA")         # longe demais
    assert not re.search(p, "ROSEMARIA SILVA")               # começo de palavra
    assert re.search(B.padrao_no_texto(["conceicao"]), "da CONCEIÇÃO")


def test_o_trecho_mostra_o_nome_com_a_vizinhanca():
    texto = ("Averbo, por mandado, que a registrada voltou a usar o nome de "
             "solteira, CLARICE EXEMPLO VIANA, conforme sentença.")
    t = B.trecho(texto, B.padrao_no_texto(["clarice", "viana"]), largura=10)
    assert "CLARICE EXEMPLO VIANA" in t
    assert t.startswith("…") and t.endswith("…")
    assert B.trecho("<p>CLARICE <b>X</b></p>", B.padrao_no_texto(["clarice"]))


def test_a_correcao_entrega_o_nome_de_antes_para_a_auditoria():
    mudancas = {
        "nome": {"de": "BENEDITO ANTIGO", "para": "BENEDITO NOVO"},
        "pessoa:REGISTRADO": {"nome": {"de": "BENEDITO ANTIGO",
                                       "para": "BENEDITO NOVO"}},
        "pessoa:MAE": {"nome": {"de": "ROSA VELHA", "para": "ROSA NOVA"},
                       "profissao": {"de": None, "para": "X"}},
        "pessoa:PAI": {"removido": True, "de": "LANCADO POR ENGANO",
                       "para": None},
        "data_fato": {"de": "2001-01-01", "para": "2001-01-02"},
    }
    assert B.nomes_sobrescritos(mudancas) == [
        {"papel": "", "de": "BENEDITO ANTIGO", "para": "BENEDITO NOVO"},
        {"papel": "MAE", "de": "ROSA VELHA", "para": "ROSA NOVA"},
    ]
    assert B.nomes_sobrescritos({"data_fato": {"de": 1, "para": 2}}) == []


def test_a_auditoria_se_le_nos_tres_jeitos_em_uso():
    ler = B._nomes_antes_da_auditoria
    assert ler("RCPN_ASSENTO_CORRIGIDO_DADOS",
               json.dumps({"nome_antes": "ANA VELHA", "nome_depois": "ANA"})
               ) == [("", "ANA VELHA")]
    assert ler("RCPN_ASSENTO_CORRIGIDO_DADOS",
               json.dumps({"nome_antes": "ANA VELHA", "papel": "registrado"})
               ) == [("REGISTRADO", "ANA VELHA")]
    assert ler("RCPN_ASSENTO_CORRIGIDO_NOME_MAE",
               json.dumps({"de": "ROSA VELHA", "para": "ROSA"})
               ) == [("MAE", "ROSA VELHA")]
    # a hora do nascimento também tem «de», e não é nome
    assert ler("RCPN_ASSENTO_CORRIGIDO_HORA_NASCIMENTO",
               json.dumps({"de": "10:00", "para": "11:00"})) == []
    assert ler("RCPN_ASSENTO_CORRIGIDO",
               json.dumps({"nomes_antes": [{"papel": "MAE", "de": "ROSA VELHA"}]})
               ) == [("MAE", "ROSA VELHA")]
    assert ler("RCPN_ASSENTO_CORRIGIDO", "isto não é json") == []


@pytest.mark.parametrize("acao, detalhes, esperado", [
    # o nome do titular, com outros nomes de chave
    ("RCPN_ASSENTO_CORRIGIDO_DADOS", {"nome_registrado_antes": "ANA VELHA"},
     [("", "ANA VELHA")]),
    ("RCPN_ASSENTO_CORRIGIDO", {"nome_de": "ANA VELHA", "nome_para": "ANA"},
     [("", "ANA VELHA")]),
    # `de` é nome quando `campos` cita o nome do assento ou uma pessoa...
    ("RCPN_ASSENTO_CORRIGIDO_DADOS",
     {"campos": ["nome", "teor", "rc_pessoas REGISTRADO"], "de": "ANA VELHA"},
     [("", "ANA VELHA")]),
    ("RCPN_ASSENTO_CORRIGIDO_DADOS",
     {"campos": ["teor", "dados_json.filiacao2", "rc_pessoas MAE 123"],
      "de": "ROSA VELHA"}, [("MAE", "ROSA VELHA")]),
    # ...e não é quando `campos` só fala do teor ou do local
    ("RCPN_ASSENTO_CORRIGIDO", {"campos": "rc_atos.teor", "de": "trecho do teor"},
     []),
    ("RCPN_ASSENTO_CORRIGIDO",
     {"campos": ["dados_json.local_fato_nome"], "de": "HOSPITAL X"}, []),
    # `pessoa_id` diz de quem é, pelo papel gravado
    ("RCPN_ASSENTO_CORRIGIDO_DADOS", {"pessoa_id": 7, "de": "JOSE VELHO"},
     [("PAI", "JOSE VELHO")]),
    ("RCPN_ASSENTO_CORRIGIDO_DADOS", {"pessoa_id": 8, "de": "JOSE VELHO"},
     [("PESSOA", "JOSE VELHO")]),
    # correção de avô: `antes`/`depois`
    ("RCPN_ASSENTO_AVO_CORRIGIDO", {"campos": ["teor"], "antes": "AVO VELHO"},
     [("AVO", "AVO VELHO")]),
    # `mudancas` dos scripts que chamaram `corrigir_informacoes`
    ("RCPN_ASSENTO_CORRIGIDO", {"mudancas": {
        "nome": {"de": "ANA VELHA", "para": "ANA"},
        "rc_pessoas[id=41].nome (MAE)": {"de": "ROSA VELHA", "para": "ROSA"},
        "pessoa:DECLARANTE": {"de": {"nome": "LUIS VELHO", "sexo": "M"},
                              "para": {"nome": "LUIZ", "sexo": "M"}},
        "teor": {"de": "a", "para": "b"}}},
     [("", "ANA VELHA"), ("MAE", "ROSA VELHA"), ("DECLARANTE", "LUIS VELHO")]),
])
def test_a_auditoria_dos_scripts_de_correcao(acao, detalhes, esperado):
    assert B._nomes_antes_da_auditoria(
        acao, json.dumps(detalhes), {7: "PAI"}) == esperado


# ------------------------------------------------------- no banco (PG)


def _ato(con, assento_id, tipo, teor, data_ato):
    con.execute(
        """INSERT INTO rc_atos(assento_id, tipo, data_ato, teor, criado_em)
           VALUES (?,?,?,?,?)""", (assento_id, tipo, data_ato, teor, AGORA))


def _auditoria(con, assento_id, acao, detalhes, ts="2026-11-17T10:21:00"):
    con.execute("""CREATE TABLE IF NOT EXISTS audit_logs (
        id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        ts TEXT NOT NULL, user_id INTEGER, username_snapshot TEXT,
        action TEXT NOT NULL, entity_type TEXT, entity_id INTEGER,
        details TEXT, ip_address TEXT)""")
    con.execute(
        """INSERT INTO audit_logs(ts, action, entity_type, entity_id, details)
           VALUES (?,?,?,?,?)""",
        (ts, acao, "rc_assentos", assento_id,
         json.dumps(detalhes, ensure_ascii=False)))


def _achado(resultado, assento_id):
    linha = next(r for r in resultado["linhas"] if r["id"] == assento_id)
    return " | ".join(linha["achado_em"])


def _velha_nao_achava(con, filtros):
    """A regra de antes: só o nome ATUAL. A palavra não está em nenhum."""
    original = B.nomes_historicos
    try:
        B.nomes_historicos = lambda *a, **k: {}
        return B.pesquisar(con, B.ler_filtros(filtros))["total"] == 0
    finally:
        B.nomes_historicos = original


def test_fonte_1_o_nome_apos_o_casamento(con):
    aid = _acervo(con, "PAULO EXEMPLO e ANA CLARA PEREIRA", especie="CASAMENTO",
                  serie="RC_B", livro="B-2")
    _pessoa(con, aid, "NUBENTE1", "PAULO EXEMPLO")
    _pessoa(con, aid, "NUBENTE2", "ANA CLARA PEREIRA", 2)
    con.execute("UPDATE rc_pessoas SET nome_pos = ? WHERE assento_id = ? "
                "AND papel = 'NUBENTE2'", ("ANA CLARA PEREIRA LOPES", aid))
    assert _velha_nao_achava(con, {"q": "clara lopes"})
    for filtros in ({"q": "clara lopes"}, {"nome": "Clara Lopes"}):
        r = B.pesquisar(con, B.ler_filtros(filtros))
        assert _ids(r) == [aid], filtros
        assert ("Nome após o casamento (Nubente): ANA CLARA PEREIRA LOPES"
                in _achado(r, aid))


def test_fonte_1_o_nome_pos_da_mae_nao_entra_no_campo_do_registrado(con):
    aid = _acervo(con, "FILHO EXEMPLO", pais=[("MAE", "ROSA PEREIRA")])
    con.execute("UPDATE rc_pessoas SET nome_pos = 'ROSA PEREIRA LOPES' "
                "WHERE assento_id = ?", (aid,))
    assert B.pesquisar(con, B.ler_filtros({"nome": "rosa lopes"}))["total"] == 0
    assert _ids(B.pesquisar(con, B.ler_filtros({"q": "rosa lopes"}))) == [aid]


def test_fonte_2_a_anotacao_do_casamento_acha_o_nascimento(con):
    """O caso da RC007: o nascimento só tinha o nome de solteira."""
    aid = _acervo(con, "JOANA EXEMPLO SOUSA")
    _pessoa(con, aid, "REGISTRADO", "JOANA EXEMPLO SOUSA")
    _ato(con, aid, "ANOTACAO",
         "Anoto que a registrada contraiu casamento no Livro B-9, e passou a "
         "assinar-se JOANA EXEMPLO SOUSA BRAGA.", "2019-03-12")
    _ato(con, aid, "AVERBACAO",
         "Averbo o divórcio; a registrada voltou a usar o nome de solteira.",
         "2023-06-01")
    assert _velha_nao_achava(con, {"q": "joana braga"})
    for filtros in ({"q": "joana braga"}, {"nome": "joana braga"}):
        r = B.pesquisar(con, B.ler_filtros(filtros))
        assert _ids(r) == [aid], filtros
        achado = _achado(r, aid)
        assert "Anotação de 12/03/2019" in achado
        assert "JOANA EXEMPLO SOUSA BRAGA" in achado
        assert "Averbação de 01/06/2023" not in achado


def test_fonte_2_a_retificacao_e_a_virgula_que_separa_pessoas(con):
    aid = _acervo(con, "CAIO EXEMPLO")
    _ato(con, aid, "RETIFICACAO",
         "Retifico o assento para constar o prenome CAIO, e não GAIO EXEMPLO.",
         "2024-02-29")
    outro = _acervo(con, "OUTRO EXEMPLO", numero=101)
    _ato(con, outro, "AVERBACAO", "Averbo: JOAQUIM, filho de PEDRO BRAGA.",
         "2020-01-01")
    r = B.pesquisar(con, B.ler_filtros({"q": "gaio exemplo"}))
    assert _ids(r) == [aid]
    assert "Retificação de 29/02/2024" in _achado(r, aid)
    assert B.pesquisar(con, B.ler_filtros({"q": "joaquim braga"}))["total"] == 0


def test_fonte_3_o_dados_json_e_o_indice_que_a_busca_usa(con):
    aid = _acervo(con, "IRENE EXEMPLO e MARCOS EXEMPLO", especie="CASAMENTO",
                  serie="RC_B", livro="B-2")
    corrigido = _acervo(con, "LUIZ EXEMPLO NOVAIS", numero=101)
    con.execute("UPDATE rc_assentos SET dados_json = ? WHERE id = ?",
                (json.dumps({"nome_pos_conjuge1": "IRENE EXEMPLO TAVARES",
                             "regime": "x"}), aid))
    con.execute("UPDATE rc_assentos SET dados_json = ? WHERE id = ?",
                (json.dumps({"corrigido_nome": {
                    "de": "LUIS EXEMPLO NOVAES", "para": "LUIZ EXEMPLO NOVAIS",
                    "em": "2026-11-17T10:00:00"}}), corrigido))
    assert _velha_nao_achava(con, {"nome": "irene tavares"})
    r = B.pesquisar(con, B.ler_filtros({"nome": "irene tavares"}))
    assert _ids(r) == [aid]
    assert "Nome após o casamento: IRENE EXEMPLO TAVARES" in _achado(r, aid)
    r = B.pesquisar(con, B.ler_filtros({"q": "novaes"}))
    assert _ids(r) == [corrigido]
    assert ("Nome anterior à correção de 17/11/2026: LUIS EXEMPLO NOVAES"
            in _achado(r, corrigido))
    # O índice parcial existe e a consulta da busca o alcança: o predicado
    # tem de ser o mesmo, ao pé da letra.
    from rc_schema import INDICE_NOMES_NO_DADOS_JSON, NOMES_NO_DADOS_JSON_SQL
    con.execute("SET enable_seqscan = off")
    plano = " ".join(str(tuple(x)[0]) for x in con.execute(
        f"EXPLAIN SELECT id, dados_json FROM rc_assentos "
        f"WHERE {NOMES_NO_DADOS_JSON_SQL}").fetchall())
    assert INDICE_NOMES_NO_DADOS_JSON in plano


def test_fonte_3_o_teor_do_assento_so_no_campo_livre(con):
    aid = _acervo(con, "CRIANCA EXEMPLO")
    con.execute("UPDATE rc_assentos SET teor = ? WHERE id = ?",
                ("Foram testemunhas TEODORO EXEMPLO FURTADO e outra.", aid))
    assert _velha_nao_achava(con, {"q": "teodoro furtado"})
    r = B.pesquisar(con, B.ler_filtros({"q": "teodoro furtado"}))
    assert _ids(r) == [aid]
    assert "Teor do assento: «" in _achado(r, aid)
    assert "TEODORO EXEMPLO FURTADO" in _achado(r, aid)
    # No campo do registrado, o teor (que cita testemunhas e pais) não entra.
    r = B.pesquisar(con, B.ler_filtros({"nome": "teodoro furtado"}))
    assert r["total"] == 0


def test_fonte_3_o_nome_de_casada_que_so_esta_no_teor_do_casamento(con):
    """«O buscador tem que ser capaz de localizar todos os nomes, inclusive
    de casada» (titular, 02/12/2026): o nome de casada que só está na frase
    do termo de casamento acha também pelo campo «nome»."""
    aid = _acervo(con, "OTAVIO EXEMPLO e LUCIA EXEMPLO RAMOS",
                  especie="CASAMENTO", serie="RC_B", livro="B-2")
    _pessoa(con, aid, "NUBENTE1", "OTAVIO EXEMPLO")
    _pessoa(con, aid, "NUBENTE2", "LUCIA EXEMPLO RAMOS", 2)
    con.execute(
        "UPDATE rc_assentos SET teor = ? WHERE id = ?",
        ("Aos dez dias, OTAVIO EXEMPLO e LUCIA EXEMPLO RAMOS, que passará "
         "assinar-se LUCIA EXEMPLO RAMOS QUEIROZ. Foram testemunhas TEODORO "
         "EXEMPLO FURTADO e outra. O declarante não sabendo escrever "
         "assinará a seu rogo GERVASIO EXEMPLO PRADO.", aid))
    assert _velha_nao_achava(con, {"nome": "lucia queiroz"})
    for filtros in ({"nome": "lucia queiroz"}, {"q": "lucia queiroz"}):
        r = B.pesquisar(con, B.ler_filtros(filtros))
        assert _ids(r) == [aid], filtros
        achado = _achado(r, aid)
        assert "Teor do assento: nome após o casamento — «" in achado
        assert "LUCIA EXEMPLO RAMOS QUEIROZ" in achado
    # O resto do teor continua fora do campo «nome»: a testemunha e quem
    # assinou a rogo — «assinará» sem o verbo da troca não é troca de nome.
    for nome in ("teodoro furtado", "gervasio prado"):
        assert B.pesquisar(con, B.ler_filtros({"nome": nome}))["total"] == 0
        assert _ids(B.pesquisar(con, B.ler_filtros({"q": nome}))) == [aid]
    # A frase só se confere nas linhas do índice parcial do verbo do nome.
    from rc_schema import (INDICE_TEOR_COM_VERBO_DO_NOME,
                           TEOR_COM_VERBO_DO_NOME_SQL)
    con.execute("SET enable_seqscan = off")
    plano = " ".join(str(tuple(x)[0]) for x in con.execute(
        f"EXPLAIN SELECT id, especie FROM rc_assentos "
        f"WHERE {TEOR_COM_VERBO_DO_NOME_SQL} AND teor ~ 'x'").fetchall())
    assert INDICE_TEOR_COM_VERBO_DO_NOME in plano


def test_fonte_3_a_anotacao_escrita_no_teor_do_nascimento(con):
    """No livro antigo a anotação do casamento vem no próprio teor do
    nascimento, e não em `rc_atos`: o nome de casada acha pelo campo «nome»
    do mesmo jeito (o da anotação em `rc_atos` é o da fonte 2)."""
    aid = _acervo(con, "ROSANA EXEMPLO DIAS")
    _pessoa(con, aid, "REGISTRADO", "ROSANA EXEMPLO DIAS")
    con.execute(
        "UPDATE rc_assentos SET teor = ? WHERE id = ?",
        ("Nasceu ROSANA EXEMPLO DIAS, filha de MARTA EXEMPLO. Anotação: "
         "casou-se no Livro B-4 e passou a assinar-se ROSANA DIAS VILELA.",
         aid))
    assert _velha_nao_achava(con, {"nome": "rosana vilela"})
    r = B.pesquisar(con, B.ler_filtros({"nome": "rosana vilela"}))
    assert _ids(r) == [aid]
    achado = _achado(r, aid)
    assert "Teor do assento: troca de nome — «" in achado
    assert "passou a assinar-se ROSANA DIAS VILELA.»" in achado


def test_fonte_4_o_nome_que_a_correcao_sobrescreveu(con):
    """O caso da RC008: o nome de antes só ficou na auditoria."""
    aid = _acervo(con, "EDNA EXEMPLO RAMOS")
    _pessoa(con, aid, "REGISTRADO", "EDNA EXEMPLO RAMOS")
    _auditoria(con, aid, "RCPN_ASSENTO_CORRIGIDO_DADOS",
               {"nome_antes": "EDINA EXEMPLO RAMOS",
                "nome_depois": "EDNA EXEMPLO RAMOS"})
    mae = _acervo(con, "OUTRA CRIANCA", numero=101,
                  pais=[("MAE", "GLORIA EXEMPLO")])
    _auditoria(con, mae, "RCPN_ASSENTO_CORRIGIDO_NOME_MAE",
               {"de": "GLORIA EXEMPLO FONTES", "para": "GLORIA EXEMPLO"},
               ts="2026-10-27T13:00:15")
    assert _velha_nao_achava(con, {"q": "edina"})
    for filtros in ({"q": "edina"}, {"nome": "edina ramos"}):
        r = B.pesquisar(con, B.ler_filtros(filtros))
        assert _ids(r) == [aid], filtros
        assert ("Nome anterior à correção de 17/11/2026: EDINA EXEMPLO RAMOS"
                in _achado(r, aid))
    # O nome antigo da MÃE acha pelo campo livre, e diz que é da mãe...
    r = B.pesquisar(con, B.ler_filtros({"q": "gloria fontes"}))
    assert _ids(r) == [mae]
    assert "correção de 27/10/2026 (Mãe): GLORIA EXEMPLO FONTES" in _achado(r, mae)
    # ...mas não pelo campo do registrado.
    assert B.pesquisar(con, B.ler_filtros({"nome": "gloria fontes"}))["total"] == 0


def test_fonte_4_o_papel_vem_da_pessoa_quando_a_auditoria_so_tem_o_id(con):
    aid = _acervo(con, "MENINO EXEMPLO", pais=[("PAI", "ABEL EXEMPLO")])
    pid = con.execute("SELECT id FROM rc_pessoas WHERE assento_id = ? "
                      "AND papel = 'PAI'", (aid,)).fetchone()[0]
    _auditoria(con, aid, "RCPN_ASSENTO_CORRIGIDO_DADOS",
               {"pessoa_id": pid, "de": "ABEL EXEMPLO VELHO",
                "para": "ABEL EXEMPLO"})
    r = B.pesquisar(con, B.ler_filtros({"q": "abel velho"}))
    assert _ids(r) == [aid]
    assert "(Pai): ABEL EXEMPLO VELHO" in _achado(r, aid)
    assert B.pesquisar(con, B.ler_filtros({"nome": "abel velho"}))["total"] == 0


def test_a_ordem_poe_o_nome_atual_e_o_antigo_antes_do_texto(con):
    registrado = _acervo(con, "VERA EXEMPLO DUTRA", numero=1)
    casada = _acervo(con, "VERA EXEMPLO LIMA", numero=2)
    _pessoa(con, casada, "REGISTRADO", "VERA EXEMPLO LIMA")
    _auditoria(con, casada, "RCPN_ASSENTO_CORRIGIDO_DADOS",
               {"nome_antes": "VERA EXEMPLO DUTRA"})
    filha = _acervo(con, "FILHA EXEMPLO", numero=3,
                    pais=[("MAE", "VERA EXEMPLO DUTRA")])
    averbada = _acervo(con, "ALGUEM EXEMPLO", numero=4)
    _ato(con, averbada, "AVERBACAO", "o cônjuge VERA EXEMPLO DUTRA", "2020-01-01")
    testemunha = _acervo(con, "OUTRO EXEMPLO", numero=5)
    con.execute("UPDATE rc_assentos SET teor = 'testemunha VERA DUTRA' "
                "WHERE id = ?", (testemunha,))
    r = B.pesquisar(con, B.ler_filtros({"q": "vera dutra"}))
    assert _ids(r) == [registrado, casada, filha, averbada, testemunha]


def test_o_filtro_de_especie_vale_tambem_para_o_nome_antigo(con):
    aid = _acervo(con, "JOANA EXEMPLO SOUSA")
    _ato(con, aid, "ANOTACAO", "passou a assinar JOANA EXEMPLO BRAGA", "2019-03-12")
    assert B.pesquisar(con, B.ler_filtros(
        {"q": "joana braga", "especie": "OBITO"}))["total"] == 0
    assert B.pesquisar(con, B.ler_filtros(
        {"q": "joana braga", "especie": "NASCIMENTO"}))["total"] == 1


# ------------------------------------------------------------- a tela


@pytest.fixture
def tela(cg_casa_logada):
    import os
    if os.environ.get("CG_TEST_BACKEND", "").strip().lower() != "pg":
        pytest.skip("o app é PostgreSQL nativo: rode com CG_TEST_BACKEND=pg")
    return cg_casa_logada


def test_a_tela_diz_por_onde_achou(tela):
    with tela["db"].transaction() as c:
        aid = _acervo(c, "JOANA EXEMPLO SOUSA")
        _ato(c, aid, "ANOTACAO", "e passou a assinar-se JOANA EXEMPLO BRAGA.",
             "2019-03-12")
    html = tela["c"].get("/rcpn/pesquisa?q=joana+braga").get_data(as_text=True)
    assert "JOANA EXEMPLO SOUSA" in html
    assert "Anotação de 12/03/2019" in html
    assert "também um nome que ela já teve" in html


def test_a_correcao_pela_tela_guarda_o_nome_e_a_busca_o_acha(tmp_path):
    """Ponta a ponta: corrigir o nome na ficha e achar pelo nome de antes."""
    import os
    if os.environ.get("CG_TEST_BACKEND", "").strip().lower() != "pg":
        pytest.skip("o app é PostgreSQL nativo: rode com CG_TEST_BACKEND=pg")
    import glob
    import sqlite3

    import rc_assento as RC
    from app import create_app
    from database import Database
    from test_rcpn_editar_ficha import AGORA as AG, EXTENSO, SENHA, SV, _token

    dados = tmp_path / "dados"
    dados.mkdir()
    app = create_app({"DATA_DIR": str(dados)})
    caminho = Path(glob.glob(f"{dados}/*.sqlite3")[0])
    Database(caminho).create_user(
        "tabeliao", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    client = app.test_client()
    client.post("/login", data={
        "username": "tabeliao", "password": SENHA,
        "csrf_token": _token(client.get("/login").get_data(as_text=True)),
    }, follow_redirects=True)
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    with con:
        aid = RC.lavrar_assento(
            con, especie="NASCIMENTO", nome="BENEDITO ANTIGO EXEMPLO", sv=SV,
            agora=AG, data_extenso=EXTENSO, data_fato="2026-09-01",
            origem="EOFICIO", origem_chave="ACERVO-RC009", dados={"sexo": "M"},
            usuario="carga",
            pessoas=[{"papel": "REGISTRADO", "nome": "BENEDITO ANTIGO EXEMPLO",
                      "sexo": "M"}])["assento_id"]
    con.close()
    body = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    client.post(f"/rcpn/{aid}/editar", data={
        "csrf_token": _token(body), "motivo": "Conferido com a DNV original",
        "nome": "BENEDITO NOVO EXEMPLO", "data_fato": "2026-09-01",
        "sexo": "M"}, follow_redirects=True)
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    detalhes = [json.loads(x["details"]) for x in con.execute(
        "SELECT details FROM audit_logs WHERE action = 'RCPN_ASSENTO_CORRIGIDO'"
        " AND entity_id = ?", (aid,)).fetchall()]
    con.close()
    assert detalhes and detalhes[-1]["nomes_antes"][0]["de"] == \
        "BENEDITO ANTIGO EXEMPLO"
    html = client.get("/rcpn/pesquisa?nome=benedito+antigo").get_data(as_text=True)
    assert "BENEDITO NOVO EXEMPLO" in html
    assert "Nome anterior à correção de" in html
    assert "BENEDITO ANTIGO EXEMPLO" in html
