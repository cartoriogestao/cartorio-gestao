"""O REGISTRO DA NAVEGAÇÃO (`navegacao.py`) É O ÚNICO MENU, e não pode mentir.

O QUE ESTE TESTE GUARDA
    Que toda entrada leva a uma rota que existe, com os argumentos que ela exige; que a
    busca só procura onde a pessoa entra; que toda página tem lugar na barra; e que a
    casca (`base_novo.html`) mantém os avisos que não fecham e a coluna de apoio.

O QUE SAIU, E POR QUÊ (04/12/2026)
    Até a troca de layout, este arquivo comparava, papel por papel, o registro com o
    menu lateral de `base.html`: «nenhum destino do menu antigo se perde no layout
    novo». A comparação cumpriu o papel — nenhum se perdeu — e saiu com o menu antigo,
    que o titular mandou tirar do código. Os nomes do menu antigo continuam valendo na
    busca (`antigo=` de cada entrada).

SÓ LÊ O CÓDIGO: não importa o app e não abre banco.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import navegacao as NAV  # noqa: E402

BASE = (RAIZ / "templates" / "base.html").read_text(encoding="utf-8")
BASE_NOVO = (RAIZ / "templates" / "base_novo.html").read_text(encoding="utf-8")
PAPEIS = ("ADMIN", "MANAGER", "USER", "AUDITOR")

def menu_novo(papel: str, escondidos=(), ajuda_liberada=True, agente_no_menu=True, e_o_titular=True) -> set[tuple[str, tuple]]:
    flags = NAV._flags(ajuda_liberada, agente_no_menu, escondidos, e_o_titular)
    return {(e["endpoint"], tuple(sorted((k, str(v)) for k, v in e["args"].items())))
            for e in NAV.entradas(papel, flags)} | {("dashboard", ())}


def test_o_carne_leao_so_aparece_para_o_titular():
    """A rota recusa o ADMIN que não é o titular: opção que leva à recusa é clique perdido."""
    alvo = ("carne_leao", ())
    assert alvo in menu_novo("ADMIN")
    assert alvo not in menu_novo("ADMIN", e_o_titular=False)


@pytest.mark.parametrize("papel", PAPEIS)
@pytest.mark.parametrize("flags, fora", [
    ({"escondidos": ["PROTESTO"]}, "protesto_titulos"),
    ({"ajuda_liberada": False}, "ajuda_consultar"),
])
def test_o_que_esta_escondido_sai_do_menu(papel, flags, fora):
    """O Protesto escondido e a ajuda fechada tiram as entradas deles, para todo papel."""
    assert fora not in {e for e, _ in menu_novo(papel, **flags)}


def test_o_menu_novo_pergunta_a_rota_se_a_pessoa_entra():
    """A lista de papéis do registro envelhece: quem decide é a rota, e o menu pergunta a ela."""
    def endereco(rota, **args):
        return f"/{rota}"

    def so_o_caixa_recusa(rota, _papel):
        return rota != "caixa"

    livre = NAV.montar("dashboard", {}, "AUDITOR", endereco)
    barrado = NAV.montar("dashboard", {}, "AUDITOR", endereco, abre=so_o_caixa_recusa)
    assert "/caixa" in {x["u"] for x in livre["indice"]}
    assert "/caixa" not in {x["u"] for x in barrado["indice"]}


def _rotas() -> dict[str, list[str]]:
    """Endpoint -> regras, lidos do código sem importar o app."""
    rotas: dict[str, list[str]] = {}
    for arquivo in RAIZ.glob("*.py"):
        try:
            arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for no in ast.walk(arvore):
            if isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for d in no.decorator_list:
                    if (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                            and d.func.attr == "route" and d.args
                            and isinstance(d.args[0], ast.Constant)):
                        rotas.setdefault(no.name, []).append(d.args[0].value)
    # Os seis submódulos de modelos: `add_url_rule` com o nome numa tabela.
    fonte = (RAIZ / "modelos_elementos_web.py").read_text(encoding="utf-8")
    for nome in re.findall(r'"(\w+_modelos_papeis)"', fonte):
        rotas.setdefault(nome, [])
    return rotas


def _todas_as_entradas():
    yield NAV.ENTRADA_DO_INICIO
    for m in NAV.MODULOS_DA_BARRA:
        for _, itens in m["secoes"]:
            yield from itens
    for grupo in NAV.NOVO:
        yield from grupo["itens"]


def test_todo_endereco_do_registro_existe():
    rotas = _rotas()
    faltam = sorted({e["endpoint"] for e in _todas_as_entradas()
                     if e.get("endpoint") and e["endpoint"] not in rotas}
                    | {e for e in NAV.PAI if e not in rotas and e not in NAV_ROTAS_DINAMICAS})
    assert not faltam, f"o registro cita rotas que não existem: {faltam}"


NAV_ROTAS_DINAMICAS: frozenset[str] = frozenset()


def test_toda_entrada_traz_os_argumentos_que_a_rota_exige():
    """Sem o argumento, o `url_for` falha e a entrada some em silêncio do menu."""
    rotas = _rotas()
    erradas = []
    for e in _todas_as_entradas():
        if not e.get("endpoint") or not rotas.get(e["endpoint"]):
            continue
        for regra in rotas[e["endpoint"]][:1]:
            exigidos = set(re.findall(r"<(?:\w+:)?(\w+)>", regra))
            if not exigidos <= set(e.get("args", {})):
                erradas.append((e["endpoint"], sorted(exigidos)))
    assert not erradas, erradas


def test_toda_secao_citada_em_pai_existe():
    secoes = {(m["chave"], nome) for m in NAV.MODULOS_DA_BARRA for nome, _ in m["secoes"]}
    erradas = sorted(v for v in NAV.PAI.values() if v not in secoes)
    assert not erradas, f"PAI aponta para seção que não existe: {erradas}"


def _paginas_com_moldura() -> dict[str, str]:
    """As rotas que desenham uma página com `base.html`, com a tela de cada uma."""
    telas = {}
    for p in (RAIZ / "templates").glob("*.html"):
        if re.search(r"\{%-?\s*extends\s+['\"]base\.html['\"]", p.read_text(encoding="utf-8", errors="replace")):
            telas[p.name] = True
    paginas: dict[str, str] = {}
    for arquivo in RAIZ.glob("*.py"):
        try:
            arvore = ast.parse(arquivo.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for no in ast.walk(arvore):
            if not isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if not any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                       and d.func.attr == "route" for d in no.decorator_list):
                continue
            for c in ast.walk(no):
                if (isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                        and c.func.id == "render_template" and c.args
                        and isinstance(c.args[0], ast.Constant)
                        and c.args[0].value in telas):
                    paginas[no.name] = c.args[0].value
    return paginas


# A TELA DE ENTRAR NÃO TEM MODULO: quem a vê ainda não está na casca.
SEM_LUGAR_NA_BARRA = frozenset({"login", "login_dois_fatores", "login_dois_fatores_cadastrar", "setup",
                                "minha_senha", "dois_fatores", "dois_fatores_codigos", "dois_fatores_confirmar"})


def test_a_busca_so_procura_onde_a_pessoa_entra():
    """Opção que leva à recusa é clique perdido: Protesto fechado tira os títulos da busca."""
    def endereco(rota, **args):
        return f"/{rota}"
    aberto = NAV.montar("dashboard", {}, "ADMIN", endereco)
    fechado = NAV.montar("dashboard", {}, "USER", endereco, escondidos=("PROTESTO",))
    assert "protesto_titulos" in {p["u"].strip("/") for p in aberto["procurar"]}
    assert "protesto_titulos" not in {p["u"].strip("/") for p in fechado["procurar"]}
    assert "ri_matriculas" in {p["u"].strip("/") for p in fechado["procurar"]}


def test_toda_pagina_tem_lugar_na_barra():
    """Tela sem lugar abre com a barra fechada: quem chega nela não sabe onde está."""
    conhecidas = {e["endpoint"] for e in _todas_as_entradas() if e.get("endpoint")} | set(NAV.PAI)
    conhecidas |= {"dashboard", "notas_ato"} | SEM_LUGAR_NA_BARRA
    sem_lugar = sorted(set(_paginas_com_moldura()) - conhecidas)
    assert not sem_lugar, "ponha em `navegacao.PAI` (módulo, seção):\n  " + "\n  ".join(sem_lugar)


def test_a_busca_acha_pelo_nome_antigo():
    """Quem decorou o menu antigo continua achando: o nome de lá vale na busca."""
    def endereco(rota, **args):
        return f"/{rota}"
    indice = NAV.montar("dashboard", {}, "ADMIN", endereco)["indice"]
    textos = {x["u"]: x["t"] for x in indice}
    assert "protocolo geral" in textos["/at_lista"]
    assert "visao geral" in textos["/dashboard"]
    com_nome_antigo = [e for e in _todas_as_entradas() if e.get("antigo")]
    assert len(com_nome_antigo) >= 60, "os nomes do menu antigo sumiram da busca"


def test_base_so_estende_a_casca():
    """O menu lateral saiu do código (04/12/2026): `base.html` não desenha nada sozinho."""
    sem_comentario = re.sub(r"\{#.*?#\}", "", BASE, flags=re.S).strip()
    assert sem_comentario == '{% extends "base_novo.html" %}'
    assert "layout_novo" not in BASE_NOVO


def test_os_avisos_que_nao_fecham_continuam_a_vista_na_moldura_nova():
    """Ordens do oficial: estes não vão para o sino, e não se fecham."""
    area = BASE_NOVO[BASE_NOVO.index('class="cg-area"'):BASE_NOVO.index('class="cg-topo"')]
    for parcial in ("_caixa_aviso.html", "_digi_aviso.html", "_rc_digi_aviso.html",
                    "_selo_trava_aviso.html", "_gratuidade_aviso.html",
                    "_selo_cancelamento_aviso.html"):
        assert parcial in area, parcial


def test_a_coluna_de_apoio_leva_as_tres_ferramentas_de_sempre():
    # A gaveta do agente saiu com o console (14/11/2026): o superusuário tem tela própria.
    apoio = BASE_NOVO[BASE_NOVO.index('class="cg-apoio"'):BASE_NOVO.index("</aside>")]
    for parcial in ("_whatsapp_atalho.html", "_produtividade_rapida.html", "_ajuda.html",
                    "_superusuario_atalho.html"):
        assert parcial in apoio, parcial


def test_a_casca_nao_escreve_cor_de_modulo_a_mao():
    css = (RAIZ / "static" / "casca.css").read_text(encoding="utf-8")
    for m in NAV.POR_CHAVE.values():
        assert m["cor"].lower() not in css.lower(), m["chave"]
