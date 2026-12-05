"""A casca, com o sistema de pé: é a única moldura, e o que sai na página.

O QUE ELES DEFENDEM
    Que toda pessoa abre na casca, sem escolha e sem aviso de troca: o layout antigo
    saiu do código em 04/12/2026, por ordem do titular («tirar o menu antigo do
    codigo»). Quem tinha gravado a preferência pelo antigo, ou o padrão da casa no
    antigo, vê a casca como todo mundo, sem erro. E que a página não desenha nada antes
    do <!doctype>: foi o primeiro defeito desta casca, quando as duas molduras
    conviviam e o `include` de `base.html` não obedecia ao `extends` dentro de `if`.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest
from flask import url_for

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import navegacao as NAV  # noqa: E402


@pytest.fixture(scope="module")
def app(cg_app):
    return cg_app


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _entrar(app, usuario: str, papel: str):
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


def test_a_pagina_e_a_casca_e_nao_desenha_nada_antes(app):
    c = _entrar(app, "casca_b", "ADMIN")
    html = c.get("/").get_data(as_text=True)
    assert html.lstrip().lower().startswith("<!doctype"), "algo saiu antes da moldura"
    assert 'class="cg-corpo"' in html and "cg-app" in html
    assert 'id="app-sidebar"' not in html
    assert html.count("data-prod-rapida") == 1
    assert html.count("data-ajuda-gaveta") <= 1


def test_nao_ha_mais_aviso_de_troca_nem_botao_de_voltar_ao_antigo(app):
    c = _entrar(app, "casca_padrao_a", "USER")
    html = c.get("/").get_data(as_text=True)
    assert "data-cg-troca" not in html
    assert "layout antigo" not in html.lower() and "Voltar ao antigo" not in html
    assert "/preferencias/layout" not in html


@pytest.mark.parametrize("chave", ["layout_usuario", "layout_padrao"])
def test_a_preferencia_antiga_gravada_no_banco_nao_muda_nada(app, chave):
    """Quem escolheu o antigo antes da limpeza abre na casca, sem erro."""
    d = app.extensions["db"]
    c = _entrar(app, f"casca_gravou_{chave}", "USER")
    uid = next(u["id"] for u in d.list_users() if u["username"] == f"casca_gravou_{chave}")
    nome = f"layout_usuario_{uid}" if chave == "layout_usuario" else "layout_padrao"
    d.set_settings({nome: "antigo"})
    try:
        resposta = c.get("/")
        html = resposta.get_data(as_text=True)
        assert resposta.status_code == 200
        assert 'class="cg-corpo"' in html and 'id="app-sidebar"' not in html
    finally:
        d.set_settings({nome: ""})


@pytest.mark.parametrize("rota", ["/preferencias/layout", "/preferencias/layout/padrao"])
def test_a_rota_de_escolher_o_layout_nao_existe_mais(app, rota):
    c = _entrar(app, "casca_h", "ADMIN")
    pagina = c.get("/").get_data(as_text=True)
    resposta = c.post(rota, data={"layout": "antigo", "csrf_token": _token(pagina)})
    assert resposta.status_code in (404, 405)


def test_a_tela_de_entrar_e_o_cartao_sem_a_casca(app):
    """Sem ninguém logado não há menu, e o `cg-corpo` (altura presa à janela) fica de fora."""
    html = app.test_client().get("/login").get_data(as_text=True)
    assert html.lstrip().lower().startswith("<!doctype")
    assert "auth-card" in html and 'name="password"' in html
    assert "cg-corpo" not in html and "cg-app" not in html


def test_a_lista_das_procuracoes_marca_a_secao_e_a_subaba(app):
    """O filtro da lista diz onde a pessoa está: a barra não abre sem nada marcado."""
    c = _entrar(app, "casca_i", "ADMIN")
    html = c.get("/notas/atos?tipo=PROCURACAO").get_data(as_text=True)
    assert 'class="cg-sec atual"' in html
    assert ">Procurações</a>" in html
    assert "cg-subaba atual" in html


def test_o_botao_novo_abre_a_procuracao_direto(app):
    """O clique fácil do pedido do oficial: sem tela de escolher no meio."""
    c = _entrar(app, "casca_j", "ADMIN")
    html = c.get("/").get_data(as_text=True)
    assert 'name="modelo_codigo" value="NT-PROC-PUBLICA"' in html
    assert 'name="tipo" value="PROCURACAO"' in html


@pytest.mark.parametrize("onde", NAV.PROCURAR_EM, ids=lambda p: p["endpoint"])
def test_a_lista_le_o_campo_que_a_busca_manda(app, onde):
    """A lista devolve o termo no campo dela: é o que prova que leu.

    A primeira versão mandava `busca` a duas listas que leem `q`. A tela abria, sem
    erro nenhum, com a lista inteira, e a pessoa concluía que o nome não existia.
    """
    c = _entrar(app, "casca_l", "ADMIN")
    with app.test_request_context():
        endereco = url_for(onde["endpoint"])
    html = c.get(endereco, query_string={onde["campo"]: "MARCADOR9"}).get_data(as_text=True)
    assert 'value="MARCADOR9"' in html, f'{endereco} não leu ?{onde["campo"]}='


def test_o_auditor_nao_ve_o_que_nao_pode_fazer(app):
    c = _entrar(app, "casca_k", "AUDITOR")
    html = c.get("/").get_data(as_text=True)
    assert 'value="NT-PROC-PUBLICA"' not in html
