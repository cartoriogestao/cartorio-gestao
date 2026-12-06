"""
Testes do menu por módulo.

O QUE ELES DEFENDEM
    Que nenhuma tela fique órfã: cada rota do sistema cai em exatamente um
    módulo, e o que o menu filtra na URL existe de verdade.

    A primeira versão do menu listava as rotas de cada módulo à mão, e estes
    testes pegaram a lista errada no mesmo dia: nove nomes supostos que não
    existiam e vinte e três rotas reais de fora. Agora o módulo sai do PREFIXO
    da rota, e o teste percorre TODAS as rotas do sistema para garantir que
    cada uma cai em exatamente um módulo.

O MENU LATERAL SAIU DO CÓDIGO (04/12/2026)
    Este arquivo lia o menu antigo em `base.html`: os grupos abertos, as seções
    de cada grupo, os links e a regra do módulo escrita no template. O titular
    mandou tirar o menu antigo, e as provas que só valiam para ele saíram junto.
    O menu de hoje é o registro de `navegacao.py`, e quem o guarda é
    `test_navegacao_registro.py`; a regra do módulo mora em `modulos.py`
    (`test_modulos.py`).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento  # abre todas as rotas; fica na suite completa

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import navegacao as NAV  # noqa: E402

# Rotas que não são tela de menu: download, POST de formulário, arquivo. Não
# precisam abrir módulo nenhum, e várias nem respondem a GET.
NAO_SAO_TELA = ("static", "login", "logout", "saude", "health")


# O APP E O DO `conftest` (`cg_app`, um por modulo) — 26/10/2026.
@pytest.fixture(scope="module")
def app(cg_app):
    return cg_app


def _entradas():
    yield NAV.ENTRADA_DO_INICIO
    for m in NAV.MODULOS_DA_BARRA:
        for _secao, itens in m["secoes"]:
            yield from itens
    for grupo in NAV.NOVO:
        yield from grupo["itens"]


# ------------------------------------------------------------ os módulos


def test_toda_rota_cai_em_exatamente_um_modulo(app):
    # Percorre TODAS as rotas do sistema, e não uma lista escrita à mão.
    def classifica(e: str) -> list[str]:
        m = []
        if e.startswith("ri_") or e.startswith("usucapiao") or e.startswith("livro3"):
            m.append("ri")
        if e.startswith("notas_"):
            m.append("notas")
        if e.startswith("protesto"):
            m.append("protesto")
        if e.startswith("rcpn"):
            m.append("rcpn")
        if e.startswith("rcpj_rtd") or e.startswith("atribuicoes_certid"):
            m.append("rcpj_rtd")
        if e.startswith("nucleo_") or e.startswith("implantacao")                 or e == "atribuicoes_importar":
            m.append("livros")
        if e.split("_")[0] in ("expediente", "expedientes", "task", "tasks",
                               "inspection", "inspections"):
            m.append("malote")
        if not m and e != "dashboard":
            m.append("adm")
        return m

    for regra in app.url_map.iter_rules():
        e = regra.endpoint
        if e in NAO_SAO_TELA or e == "dashboard":
            continue
        assert len(classifica(e)) == 1, f"{e} caiu em {classifica(e)}"


# ------------------------------------- os filtros que o menu leva na URL
#
# ACRESCENTADO EM 30/08/2026, com o menu reorganizado por ato. As tres etapas
# do casamento sao tres links para a MESMA lista, filtrada por situacao. Se a
# chave da situacao tiver um erro de digitacao, a lista volta **vazia** — e
# lista vazia le-se como «nada a fazer nesta fase», que e a mentira mais cara
# que uma tela de prazo pode contar.


def test_as_situacoes_que_o_menu_filtra_existem_de_verdade():
    """Cada `situacao=` do menu tem de estar em `hc_schema.SITUACOES`."""
    import hc_schema as HC
    pedidas = {str(e["args"]["situacao"]) for e in _entradas() if "situacao" in e.get("args", {})}
    assert pedidas, "o menu deixou de filtrar por situacao — o teste envelheceu"
    desconhecidas = pedidas - set(HC.SITUACOES)
    assert not desconhecidas, (
        f"o menu filtra por situacoes que nao existem: {sorted(desconhecidas)}. "
        f"As que existem: {sorted(HC.SITUACOES)}. Link assim devolve lista "
        f"vazia, e lista vazia le-se como «nada a fazer».")


def test_as_tres_etapas_do_casamento_estao_no_menu_e_numeradas():
    """A ordem e a que a lei impoe (arts. 67 a 69 da Lei 6.015/1973), e um
    casamento registrado sem o edital ter corrido e nulo de origem. Os numeros
    no rotulo sao o que faz a ordem aparecer sem ninguem explicar."""
    rotulos = [e["rotulo"] for e in _entradas()]
    for n in ("1 ·", "2 ·", "3 ·"):
        assert any(r.startswith(n) for r in rotulos), f"faltou a etapa «{n}» do casamento no menu"


def test_o_menu_do_rcpn_tem_secao_por_ato():
    """**REORGANIZADO POR ORDEM DO OFICIAL EM 30/08/2026**, depois dos prints
    do E-Oficio: la o menu e por ATO, e o nosso era por fase do trabalho."""
    rcpn = next(m for m in NAV.MODULOS_DA_BARRA if m["chave"] == "RCPN")
    secoes = {nome for nome, _itens in rcpn["secoes"]}
    for secao in ("Nascimento", "Casamento", "Óbito"):
        assert secao in secoes, f"o RCPN perdeu a secao «{secao}» — o menu voltou a ser por fase"


def test_nenhuma_secao_fica_vazia():
    """Título com nada embaixo faz a pessoa procurar o que não está ali. O nome
    que começa com «·» é o cabeçalho de um grupo de seções, e não tem itens."""
    vazias = [f"{m['nome']} → {nome}" for m in NAV.MODULOS_DA_BARRA
              for nome, itens in m["secoes"] if not itens and not nome.startswith("·")]
    assert not vazias, "Estas seções do menu não têm link nenhum: " + ", ".join(vazias)


def test_o_registro_nao_tem_html():
    """O menu é dado, e não marcação: o rótulo que trouxer tag sai cru na barra e na busca."""
    com_tag = [e["rotulo"] for e in _entradas() if re.search(r"[<>{}]", e["rotulo"])]
    assert not com_tag, com_tag
