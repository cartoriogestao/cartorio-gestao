"""As listas de Notas e o painel: lavrar direto e as vistas.

O QUE ELES DEFENDEM
    O pedido que abriu este trabalho: «ausencia de click facil para lavrar procuracoes
    publicas». Lavrar na lista abre o ato da espécie, sem tela de escolher no meio; e o que
    está em lavratura vem primeiro.

    A primeira parte lê arquivo. A segunda usa o sistema de pé, e roda na máquina do balcão.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import navegacao as NAV  # noqa: E402
import notas_familias as NF  # noqa: E402
import notas_modelos as NMOD  # noqa: E402
from notas_schema import TIPOS_ATO  # noqa: E402

LISTA = (RAIZ / "templates" / "notas_atos.html").read_text(encoding="utf-8")
PAINEL = (RAIZ / "templates" / "notas_painel.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("tipo,codigo", sorted(NAV.LAVRAR_DIRETO.items()))
def test_a_especie_abre_o_modelo_dela(tipo, codigo):
    """Modelo de outra espécie abriria o livro errado: `notas_ato_novo` obedece ao modelo."""
    assert tipo in TIPOS_ATO
    modelo = NMOD.por_codigo(codigo)
    assert modelo, codigo
    assert NF.tipo_ato_do_modelo(modelo["tipo"]) == tipo


def test_toda_lista_de_especie_do_menu_lavra_direto():
    tipos = {i["args"]["tipo"] for m in NAV.MODULOS_DA_BARRA if m["chave"] == "NOTAS"
             for _n, itens in m["secoes"] for i in itens if i["endpoint"] == "notas_atos" and "tipo" in i["args"]}
    assert tipos == set(NAV.LAVRAR_DIRETO), tipos ^ set(NAV.LAVRAR_DIRETO)


def test_a_lista_tem_o_nome_que_o_menu_da_a_ela():
    assert NAV.titulo_da_lista("PROCURACAO") == "Procurações"
    assert NAV.titulo_da_lista("RENUNCIA") == "Renúncias"
    assert NAV.titulo_da_lista("") == ""


def test_as_listas_das_familias_estao_no_menu():
    """As escrituras e as atas são filtros da mesma lista, cada um com a sua entrada."""
    filtros = {tuple(sorted(i["args"].items())) for m in NAV.MODULOS_DA_BARRA
               for _n, itens in m["secoes"] for i in itens if i["endpoint"] == "notas_atos"}
    assert (("familia", "escrituras"),) in filtros
    assert (("familia", "atas"),) in filtros


def test_a_lista_lavra_no_alto_e_o_painel_tem_as_portas():
    corpo = LISTA[LISTA.index("{% block content %}"):]
    assert corpo.index('class="cg-vistas"') < corpo.index("{% for a in rows %}")
    assert "{% from '_portas_de_lavrar.html' import portas %}" in PAINEL
    assert "layout_novo" not in LISTA and "layout_novo" not in PAINEL


def test_as_vistas_nao_se_perdem_ao_mudar_de_pagina_nem_ao_filtrar():
    assert LISTA.count("vista=vista or none") == 2
    assert '<input type="hidden" name="vista" value="{{ vista }}">' in LISTA


# ------------------------------------------------------------- com o sistema de pé

def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _entrar(app, usuario: str, papel: str = "ADMIN"):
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


def test_na_lista_das_procuracoes_lavrar_abre_o_ato_direto(cg_app):
    c = _entrar(cg_app, "lista_a")
    html = c.get("/notas/atos?tipo=PROCURACAO").get_data(as_text=True)
    assert 'name="modelo_codigo" value="NT-PROC-PUBLICA"' in html
    assert "Lavrar procuração" in html
    r = c.post("/notas/atos/novo", data={"tipo": "PROCURACAO", "modelo_codigo": "NT-PROC-PUBLICA",
                                         "csrf_token": _token(html)})
    assert re.search(r"/notas/atos/\d+$", r.headers["Location"])


def test_o_que_esta_em_lavratura_abre_primeiro(cg_app):
    c = _entrar(cg_app, "lista_b")
    html = c.get("/").get_data(as_text=True)
    c.post("/notas/atos/novo", data={"tipo": "RENUNCIA", "modelo_codigo": "NT-RENUNCIA-MANDATO",
                                     "csrf_token": _token(html)})
    html = c.get("/notas/atos?tipo=RENUNCIA").get_data(as_text=True)
    assert re.search(r'cg-vista atual"[^>]*aria-current="true"\s+href="[^"]*vista=em_lavratura', html)
    assert "Continuar" in html
    assert "Continuar" not in c.get("/notas/atos?tipo=RENUNCIA&vista=lavrados").get_data(as_text=True)


def test_o_painel_tem_as_portas_e_o_que_espera(cg_app):
    c = _entrar(cg_app, "lista_d")
    html = c.get("/notas").get_data(as_text=True)
    assert "Lavrar agora" in html and "O que espera você" in html
    assert 'value="NT-PROC-PUBLICA"' in html


def test_quem_so_confere_nao_recebe_porta_de_lavrar(cg_app):
    c = _entrar(cg_app, "lista_e", "AUDITOR")
    assert 'value="NT-PROC-PUBLICA"' not in c.get("/notas").get_data(as_text=True)
    assert 'value="NT-PROC-PUBLICA"' not in c.get("/notas/atos?tipo=PROCURACAO").get_data(as_text=True)
