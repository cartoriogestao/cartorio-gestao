"""A ficha do ato em fases, com o sistema de pé.

O QUE ELES DEFENDEM
    Que a ficha abre na fase certa e continua mandando ações e formulários ao servidor. Só o
    papel na DOI sai da procuração, de propósito. O layout antigo, que servia de comparação,
    saiu do código em 04/12/2026.
"""
from __future__ import annotations

import re

import pytest


@pytest.fixture(scope="module")
def app(cg_app):
    return cg_app


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _entrar(app, usuario: str = "fases_a", papel: str = "ADMIN"):
    d = app.extensions["db"]
    try:
        d.create_user(usuario, "Operador Exemplo", "Senha#12345", papel)
    except Exception:                                              # noqa: BLE001
        pass
    c = app.test_client()
    c.post("/login", data={"username": usuario, "password": "Senha#12345",
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return c


def _abrir_ato(c, tipo: str, modelo: str) -> str:
    r = c.post("/notas/atos/novo", data={
        "tipo": tipo, "modelo_codigo": modelo,
        "csrf_token": _token(c.get("/").get_data(as_text=True))})
    assert r.status_code == 302, r.status_code
    return r.headers["Location"]


def _conteudo(html: str) -> str:
    """Só a ficha: a barra, o Novo e o sino têm formulários próprios — e a moldura
    ainda põe, depois do `</main>`, os formulários de busca de cada módulo
    (`nav.procurar`). A ficha acaba no `</main>`."""
    corpo = html[html.index('class="content"'):]
    fim = corpo.find("</main>")
    return corpo if fim < 0 else corpo[:fim]


def _o_que_o_servidor_recebe(html: str) -> tuple[set, set]:
    corpo = _conteudo(html)
    acoes = set(re.findall(r'name="acao"\s+value="([a-z_]+)"', corpo))
    enderecos = set(re.findall(r'<form[^>]*\baction="([^"]+)"', corpo))
    return acoes, {e for e in enderecos if "/preferencias/" not in e}


def test_a_ficha_abre_em_preparar_com_a_regua(app):
    c = _entrar(app, "fases_c")
    html = c.get(_abrir_ato(c, "PROCURACAO", "NT-PROC-PUBLICA")).get_data(as_text=True)
    assert 'data-inicial="preparar"' in html
    assert 'data-cg-fase="teor"' in html
    assert 'data-cg-fase="doi"' not in html
    assert "fases.js" in html


@pytest.mark.parametrize("tipo,modelo", [("PROCURACAO", "NT-PROC-PUBLICA"),
                                         ("SUBSTABELECIMENTO", "NT-SUBSTABELECIMENTO"),
                                         ("REVOGACAO", "NT-REVOGACAO-MANDATO")])
def test_a_ficha_manda_acoes_e_formularios(app, tipo, modelo):
    c = _entrar(app, "fases_d")
    html = c.get(_abrir_ato(c, tipo, modelo)).get_data(as_text=True)
    acoes, formularios = _o_que_o_servidor_recebe(html)
    assert acoes and formularios, "o varredor deixou de achar as ações e os formulários"


def test_a_escritura_tem_a_doi_travada_ate_haver_teor(app):
    c = _entrar(app, "fases_e")
    html = c.get(_abrir_ato(c, "ESCRITURA", "")).get_data(as_text=True)
    assert re.search(r'data-cg-fase="doi"\s+data-travada', html)
    assert "A DOI abre quando a minuta estiver pronta" in html
    assert 'id="doi"' in html
