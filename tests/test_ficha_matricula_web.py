"""A ficha da matrícula em abas, com o sistema de pé.

O QUE ELES DEFENDEM
    Que a ficha abre na aba certa e continua mandando os seus formulários. O layout antigo, que
    servia de comparação, saiu do código em 04/12/2026.
"""
from __future__ import annotations

import re

import pytest


@pytest.fixture(scope="module")
def app(cg_app):
    return cg_app


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _entrar(app, usuario: str = "mat_a", papel: str = "ADMIN"):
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


def _matricula(app) -> int:
    d = app.extensions["db"]
    with d.transaction() as con:
        from bd_nativo import banco
        return int(banco(con).escrever(
            """INSERT INTO ri_matriculas (numero, origem, tipo_ficha, teor, criado_em)
               VALUES (%s, 'MANUAL', 'ESTRUTURADA', 'Lote de teste.', %s) RETURNING id""",
            ("90001", d.now()))[0]["id"])


def _formularios(html: str) -> set:
    # A ficha acaba no `</main>`: depois dele a moldura nova põe os formulários
    # de busca de cada módulo (`nav.procurar`), que não são da ficha.
    corpo = html[html.index('class="content"'):]
    fim = corpo.find("</main>")
    corpo = corpo if fim < 0 else corpo[:fim]
    return {e for e in re.findall(r'<form[^>]*\baction="([^"]+)"', corpo) if "/preferencias/" not in e}


def test_a_ficha_abre_no_resumo(app):
    c = _entrar(app, "mat_c")
    html = c.get(f"/registro-imoveis/{_matricula(app)}").get_data(as_text=True)
    assert 'data-inicial="resumo"' in html
    assert 'data-cg-fase="novo-ato"' in html
    assert "Situação jurídica" in html


def test_quem_pede_para_lavrar_abre_em_novo_ato(app):
    c = _entrar(app, "mat_d")
    html = c.get(f"/registro-imoveis/{_matricula(app)}?lavrar=1").get_data(as_text=True)
    assert 'data-inicial="novo-ato"' in html


def test_a_ficha_manda_os_seus_formularios(app):
    c = _entrar(app, "mat_e")
    html = c.get(f"/registro-imoveis/{_matricula(app)}").get_data(as_text=True)
    assert _formularios(html), "o varredor deixou de achar os formulários"
