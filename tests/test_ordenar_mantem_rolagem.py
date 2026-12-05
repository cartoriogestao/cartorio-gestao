"""Ordenar pelo título da coluna sem voltar ao topo (of-0143).

Estes testes defendem a ligação: quem ordena carrega o script, e quem não ordena não
carrega. Eles NÃO provam a rolagem, que só existe num navegador: essa conferência fica registrada no PR.
"""
from __future__ import annotations

import re

import pytest

SCRIPT = re.compile(r'<script defer src="[^"]*/ordenar_rolagem\.js\?v=([^"]*)"></script>')
TELAS = ["/processos?vista=TODOS", "/tarefas","/administrativo/produtividade"]


def _pagina(c, endereco: str) -> str:
    r = c.get(endereco)
    assert r.status_code == 200, endereco
    html = r.get_data(as_text=True)
    assert "cg-app" in html, "a tela não veio na moldura"
    return html


@pytest.mark.parametrize("tela", TELAS)
def test_a_tela_que_ordena_carrega_o_script_com_a_versao(cg_casa_logada, tela):
    c = cg_casa_logada["c"]
    achados = SCRIPT.findall(_pagina(c, tela))
    assert len(achados) == 1, "o script deve vir uma vez"
    # A macro importada não enxerga o VERSION da tela: sem o argumento, sairia `?v=` vazio.
    assert re.fullmatch(r"\d+\.\d+\.\d+", achados[0]), achados[0]


@pytest.mark.parametrize("tela", TELAS)
def test_o_titulo_continua_link_e_a_ordem_continua_no_endereco(cg_casa_logada, tela):
    c = cg_casa_logada["c"]
    links = re.findall(r'<a href="([^"]*)" class="ordenar[^"]*"', _pagina(c, tela))
    assert links, "sumiram os títulos que ordenam"
    assert all("ordem=" in h for h in links)


def test_tela_sem_ordenacao_nao_carrega_o_script(cg_casa_logada):
    c = cg_casa_logada["c"]
    assert "ordenar_rolagem" not in _pagina(c, "/selos")
