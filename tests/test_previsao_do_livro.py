"""
A previsão do lugar do próximo ato (RC018, 15/12/2026).

O DEFEITO
    O Livro C (óbito) tinha 300 folhas e a 300 já estava ocupada. A tela de
    conferência da lavratura lia `nu_livros.folha_atual` e mostrava o próximo
    óbito na «folha 301» do mesmo livro. A lavratura, pela reserva, encerra o
    livro esgotado e abre o seguinte na folha 1. A tela dizia uma coisa e o
    livro outra — e a folha 301 ia também para os dados do pedido de CPF.

O QUE SE CONFERE
    `escrituracao.previsao` faz as contas da reserva sem escrever nada, e a
    reserva que vem depois cai exatamente onde a previsão disse:
      - livro com folha livre: mesmo livro, mesma folha, mesmo termo;
      - livro esgotado: livro novo, folha 1, com o aviso; a reserva confirma;
      - série que transborda (Livro A do RCPJ): passa do fim, mesmo livro;
      - livro diário: o do dia, e o cheio é recusado (sem inventar folha);
      - sem livro aberto: o primeiro, na folha 1.
    E a tela de conferência do óbito mostra o aviso e o lugar certo.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import escrituracao as E                        # noqa: E402
from test_escrituracao import AGORA, EXTENSO, SV, banco, reservar  # noqa: E402

SENHA = "Senha#12345"


def _contagens(con) -> tuple:
    return tuple(
        con.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"]
        for t in ("nu_livros", "nu_lugares", "nu_numeracao", "nu_inutilizacoes"))


def _confere(prev: dict, lugar: dict) -> None:
    """A reserva caiu onde a previsão disse."""
    assert lugar["livro_numero"] == prev["livro_numero"]
    assert lugar["folha"] == prev["folha"]
    assert lugar["verso"] == prev["verso"]
    assert lugar["ordem"] == prev["ordem"]
    assert lugar["rotulo"] == prev["rotulo"]
    assert lugar["numero_ordem"] == prev["termo"]
    if not prev["livro_novo"]:
        assert lugar["livro_id"] == prev["livro_id"]


# ------------------------------------------------------- livro com folha livre

def test_livro_com_folha_livre_a_previsao_e_a_reserva():
    con = banco()
    E.abrir_livro(con, "RC_C", sv=SV, agora=AGORA, data_extenso=EXTENSO, folhas=5)
    reservar(con, "RC_C", 1)
    reservar(con, "RC_C", 2)
    prev = E.previsao(con, "RC_C")
    assert (prev["livro_numero"], prev["folha"], prev["termo"]) == ("1", 3, 3)
    assert not prev["livro_novo"] and not prev["encerra_livro"]
    assert prev["aviso"] == ""
    _confere(prev, reservar(con, "RC_C", 3))


def test_varios_por_face_a_previsao_acompanha_a_face_e_a_ordem():
    # Livro de Apontamento: 52 por face, sem verso.
    con = banco()
    for i in range(1, 4):
        reservar(con, "PT_APONTAMENTO", i)
    prev = E.previsao(con, "PT_APONTAMENTO")
    assert (prev["folha"], prev["ordem"], prev["termo"]) == (1, 4, 4)
    _confere(prev, reservar(con, "PT_APONTAMENTO", 4))


def test_a_previsao_nao_escreve_nada():
    con = banco()
    E.abrir_livro(con, "RC_C", sv=SV, agora=AGORA, data_extenso=EXTENSO, folhas=1)
    reservar(con, "RC_C", 1)
    con.execute("DELETE FROM nu_numeracao")
    antes = _contagens(con)
    for serie in ("RC_C", "RC_A", "PJ_A"):
        E.previsao(con, serie)
    E.previsao(con, "PT_PROTOCOLO", dia="2026-08-21")
    E.panorama(con)
    assert _contagens(con) == antes
    livro = con.execute("SELECT encerrado FROM nu_livros").fetchone()
    assert livro["encerrado"] == 0


# ------------------------------------------------------------ livro esgotado

def test_livro_esgotado_a_previsao_diz_livro_novo_na_folha_1():
    # O caso do balcão em miniatura: livro de 3 folhas com a 3 ocupada, e
    # `folha_atual` já passado do fim (4), como o C-5 ficou em 301.
    con = banco()
    livro = E.abrir_livro(con, "RC_C", sv=SV, agora=AGORA,
                          data_extenso=EXTENSO, folhas=3)
    for i in range(1, 4):
        reservar(con, "RC_C", i)
    assert con.execute("SELECT folha_atual FROM nu_livros WHERE id=?",
                       (livro,)).fetchone()["folha_atual"] == 4
    prev = E.previsao(con, "RC_C")
    assert prev["livro_novo"] and prev["encerra_livro"]
    assert prev["livro_id"] is None
    assert (prev["livro_numero"], prev["folha"], prev["rotulo"]) == ("2", 1, "1")
    assert prev["termo"] == 4                    # o termo segue a série
    assert prev["aviso"] == (
        "O Livro C nº 1 está esgotado; ao registrar, o sistema encerra o "
        "livro e abre o Livro C nº 2, que começa na folha 1.")

    lugar = reservar(con, "RC_C", 4)
    _confere(prev, lugar)
    assert lugar["livro_id"] != livro
    velho = con.execute("SELECT encerrado, motivo_encerramento FROM nu_livros "
                        "WHERE id=?", (livro,)).fetchone()
    assert velho["encerrado"] == 1
    assert velho["motivo_encerramento"] == "livro esgotado"


def test_livro_esgotado_o_numero_do_livro_novo_segue_o_acervo():
    # O acervo trouxe o livro como '5': o próximo é o 6, como a reserva abre.
    con = banco()
    livro = E.abrir_livro(con, "RC_C", sv=SV, agora=AGORA,
                          data_extenso=EXTENSO, folhas=1)
    con.execute("UPDATE nu_livros SET numero='5' WHERE id=?", (livro,))
    reservar(con, "RC_C", 1)
    prev = E.previsao(con, "RC_C")
    assert prev["livro_numero"] == "6" and prev["folha"] == 1
    assert "Livro C nº 5 está esgotado" in prev["aviso"]
    assert "Livro C nº 6, que começa na folha 1" in prev["aviso"]
    _confere(prev, reservar(con, "RC_C", 2))


# --------------------------------------------- transborda, diário e sem livro

def test_serie_que_transborda_passa_do_fim_no_mesmo_livro():
    con = banco()
    livro = E.abrir_livro(con, "PJ_A", sv=SV, agora=AGORA,
                          data_extenso=EXTENSO, folhas=2)
    reservar(con, "PJ_A", 1)
    reservar(con, "PJ_A", 2)
    prev = E.previsao(con, "PJ_A")
    assert prev["transborda"] and not prev["livro_novo"]
    assert prev["livro_id"] == livro and prev["folha"] == 3
    assert "passa do fim do livro" in prev["aviso"]
    _confere(prev, reservar(con, "PJ_A", 3))


def test_livro_diario_a_previsao_e_o_do_dia_e_o_cheio_e_recusado():
    con = banco()
    dia = "2026-08-21"
    # Sem livro do dia: a reserva abre o do dia, folha 1, número 1.
    prev = E.previsao(con, "PT_PROTOCOLO", dia=dia)
    assert prev["livro_novo"] and prev["folha"] == 1 and prev["termo"] == 1
    assert f"do dia {dia}" in prev["aviso"]
    _confere(prev, reservar(con, "PT_PROTOCOLO", 1, dia=dia))
    # Com folha livre: o mesmo livro do dia.
    prev = E.previsao(con, "PT_PROTOCOLO", dia=dia)
    assert not prev["livro_novo"] and prev["termo"] == 2 and prev["aviso"] == ""
    _confere(prev, reservar(con, "PT_PROTOCOLO", 2, dia=dia))
    # Cheio: a reserva recusa, e a previsão não inventa folha.
    livro = con.execute("SELECT id FROM nu_livros WHERE dia=?", (dia,)).fetchone()["id"]
    con.execute("UPDATE nu_livros SET folhas=1 WHERE id=?", (livro,))
    for i in range(3, 101):                     # 50 por face, frente e verso
        reservar(con, "PT_PROTOCOLO", i, dia=dia)
    prev = E.previsao(con, "PT_PROTOCOLO", dia=dia)
    assert prev["recusa"] and prev["folha"] is None and prev["rotulo"] == ""
    assert "não tem mais folha livre" in prev["aviso"]
    with pytest.raises(E.LivroError):
        reservar(con, "PT_PROTOCOLO", 101, dia=dia)


def test_sem_livro_aberto_a_previsao_e_o_primeiro_livro():
    con = banco()
    prev = E.previsao(con, "RC_A")
    assert prev["livro_novo"] and not prev["encerra_livro"]
    assert (prev["livro_numero"], prev["folha"], prev["termo"]) == ("1", 1, 1)
    assert prev["aviso"].startswith("Não há Livro A aberto")
    _confere(prev, reservar(con, "RC_A", 1))


def test_o_panorama_avisa_o_livro_esgotado():
    con = banco()
    E.abrir_livro(con, "RC_C", sv=SV, agora=AGORA, data_extenso=EXTENSO, folhas=1)
    reservar(con, "RC_C", 1)
    linha = next(x for x in E.panorama(con, 6) if x["serie"] == "RC_C")
    assert "está esgotado" in linha["aviso"]
    outra = next(x for x in E.panorama(con, 6) if x["serie"] == "RC_A")
    assert outra["aviso"] == ""


def test_a_aba_dos_livros_do_rcpj_rtd_usa_a_mesma_previsao():
    import rg_livros as RGL
    con = banco()
    E.abrir_livro(con, "PJ_A", sv=SV, agora=AGORA, data_extenso=EXTENSO, folhas=1)
    reservar(con, "PJ_A", 1)
    lugar = RGL.lugar_do_livro(con, "PJ_A", dia="2026-08-21")
    assert (lugar["numero"], lugar["folha"], lugar["folhas"]) == ("1", "2", 1)
    assert lugar["dia"] is None                  # o Livro A não é diário
    assert "passa do fim do livro" in lugar["aviso"]
    # O protocolo é do dia: sem o de hoje, a aba diz que a reserva o abre.
    proto = RGL.lugar_do_livro(con, "PJ_PROTOCOLO", dia="2026-08-21")
    assert proto["livro_novo"] and proto["folha"] == "1"
    assert "do dia 2026-08-21" in proto["aviso"]
    assert RGL.lugar_do_livro(con, None) is None


# ------------------------------------------------------------- as telas

def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela nao trouxe csrf_token"
    return achado.group(1)


@pytest.fixture()
def c(cg_casa):
    cg_casa["db"].create_user("tabeliao", "MARIO EXEMPLO DOS SANTOS",
                              SENHA, "ADMIN")
    cliente = cg_casa["app"].test_client()
    cliente.post("/login",
                 data={"username": "tabeliao", "password": SENHA,
                       "csrf_token": _token(
                           cliente.get("/login").get_data(as_text=True))},
                 follow_redirects=True)
    return cliente, cg_casa["db"]


def test_a_conferencia_do_obito_mostra_o_livro_novo_e_o_aviso(c):
    cliente, db = c
    with db.transaction() as con:
        E.abrir_livro(con, "RC_C", sv=SV, agora=AGORA, data_extenso=EXTENSO,
                      folhas=1)
        livro = E.livro_da_vez(con, "RC_C")
        con.execute("UPDATE nu_livros SET numero='5' WHERE id=?", (livro["id"],))
        E.reservar(con, "RC_C", "atos_de_teste", 1, sv=SV, agora=AGORA,
                   data_extenso=EXTENSO)
    token = _token(cliente.get("/rcpn/novo/obito").get_data(as_text=True))
    r = cliente.post("/rcpn/novo/obito", data={
        "csrf_token": token, "especie": "OBITO", "acao": "conferir",
        "pessoa_nome": "FULANO DE TAL", "pessoa_sexo": "M",
        "data_fato": "2026-09-20", "numero_do": "123456789",
        "causa_morte": "natural", "atestante": "Dr Teste",
        "local_sepultamento": "Cemiterio",
        "filiacao1_nome": "MAE", "filiacao2_nome": "PAI",
        "declarante_nome": "SOBRINHO",
    }, follow_redirects=True)
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert ("O Livro C nº 5 está esgotado; ao registrar, o sistema encerra o "
            "livro e abre o Livro C nº 6, que começa na folha 1.") in html
    assert re.search(r"Folha do livro:</strong>\s*1\s*<", html)
    assert re.search(r"RC_C\s+n\.º 6", html)
    assert "Folha do livro:</strong> 2" not in html
    # Nada mudou no livro: a tela só lê.
    with db.transaction() as con:
        assert E.livro_da_vez(con, "RC_C")["numero"] == "5"
