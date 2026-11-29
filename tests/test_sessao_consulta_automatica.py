"""O PRAZO DE INATIVIDADE VALE COM A TELA ABERTA (29/11/2026).

A consulta do cronômetro, a cada minuto em toda tela, renovava `last_activity`: nenhum
computador deixado aberto no sistema saía pelo prazo de inatividade. Aqui se prova, uma a
uma, que o que a tela pede SOZINHA não renova, que a sessão vencida cai também nelas, e que
o que a pessoa faz continua renovando — inclusive digitar sem trocar de tela (`ativo=1`).

NOMES: todos fictícios, «de teste», como manda a regra da casa.
"""
from __future__ import annotations

import io
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from bd_nativo import banco         # noqa: E402

SENHA = "Senha#12345"
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
       b"\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef"
       b"\x00\x00\x00\x00IEND\xaeB`\x82")

#: endpoint, método, endereço. O que responde (200, 404) não importa: a renovação é antes da rota.
AUTOMATICAS = [
    ("produtividade_api_crono_status", "get", "/administrativo/produtividade/api/cronometro/status"),
    ("produtividade_api_crono_encerrar_esquecidos", "post",
     "/administrativo/produtividade/api/cronometro/encerrar-esquecidos"),
    ("ri_onus_sugestao", "get", "/registro-imoveis/1/onus/sugestao"),
    ("ri_transcricao_andamento", "get", "/registro-imoveis/1/transcricao/andamento"),
    ("revisao_previa_andamento", "get", "/revisao-previa/1"),
    ("senhas_tv_estado", "get", "/senhas/tv/chave-de-teste/estado"),
    ("minuta_ia_pedido", "get", "/agente-minutas/pedido/1?andamento=1"),
    ("ri_qualificacao_ia_ver", "get", "/registro-imoveis/qualificacao-ia/1?andamento=1"),
    ("cobranca_ficha", "get", "/caixa/cobranca/1?andamento=1"),
]


@pytest.fixture()
def casa(cg_casa):
    from conftest import cg_login
    cg_casa["db"].create_user("ester", "ESTER DE TESTE", SENHA, "USER")
    cg_casa["db"].create_user("ana", "ANA DE TESTE", SENHA, "USER")
    cg_casa["c"] = cg_casa["app"].test_client()
    cg_login(cg_casa["c"], "ester", SENHA)
    cg_casa["c"].get("/minha-rotina")
    return cg_casa


def _csrf(c) -> str:
    with c.session_transaction() as s:
        return s.get("csrf_token") or ""


def _marcar(c, minutos: float) -> str:
    marca = (datetime.now() - timedelta(minutes=minutos)).isoformat(timespec="seconds")
    with c.session_transaction() as s:
        s["last_activity"] = marca
    return marca


def _lida(c):
    with c.session_transaction() as s:
        return s.get("last_activity")


def _pedir(c, metodo: str, url: str):
    if metodo == "post":
        return c.post(url, data={"csrf_token": _csrf(c)})
    return c.get(url)


def test_o_endereco_de_cada_consulta_e_mesmo_o_do_endpoint(casa):
    """A lista fala de endpoints pelo nome: um nome trocado renovaria calado."""
    adaptador = casa["app"].url_map.bind("localhost")
    for endpoint, metodo, url in AUTOMATICAS:
        assert adaptador.match(url.split("?")[0], method=metodo.upper())[0] == endpoint


@pytest.mark.parametrize("endpoint, metodo, url", AUTOMATICAS, ids=[a[0] for a in AUTOMATICAS])
def test_a_consulta_automatica_nao_renova(casa, endpoint, metodo, url):
    c = casa["c"]
    marca = _marcar(c, 50)
    for _ in range(2):
        _pedir(c, metodo, url)
        assert _lida(c) == marca, f"{endpoint} renovou a sessão"


@pytest.mark.parametrize("endpoint, metodo, url", AUTOMATICAS, ids=[a[0] for a in AUTOMATICAS])
def test_a_sessao_vencida_cai_tambem_nela(casa, endpoint, metodo, url):
    c = casa["c"]
    _marcar(c, 24 * 60)
    r = _pedir(c, metodo, url)
    assert r.status_code in (302, 303) and "login" in r.headers["Location"]
    with c.session_transaction() as s:
        assert not s.get("user_id")


@pytest.mark.parametrize("url", ["/minha-rotina", "/agente-minutas/pedido/1",
                                 "/registro-imoveis/qualificacao-ia/1", "/caixa/cobranca/1",
                                 "/administrativo/produtividade/api/contexto"])
def test_o_que_a_pessoa_abre_renova(casa, url):
    c = casa["c"]
    marca = _marcar(c, 50)
    c.get(url)
    assert _lida(c) > marca, f"{url} deixou de renovar"


def test_quem_digita_sem_trocar_de_tela_segura_a_sessao(casa):
    """Um ato longo, numa tela só: a consulta do minuto leva `ativo=1` quando houve tecla ou
    clique. Sem isso, o «Salvar» depois do prazo perderia o que se digitou."""
    c, url = casa["c"], "/administrativo/produtividade/api/cronometro/status"
    marca = _marcar(c, 50)
    assert c.get(url + "?ativo=1").status_code == 200
    assert _lida(c) > marca
    marca = _marcar(c, 50)
    for outro in ("?ativo=0", "?ativo=", "?ativo=2"):
        c.get(url + outro)
        assert _lida(c) == marca
    # e não ressuscita a sessão vencida
    _marcar(c, 24 * 60)
    assert c.get(url + "?ativo=1").status_code in (302, 303)
    js = (RAIZ / "static" / "produtividade_rapida.js").read_text(encoding="utf-8")
    assert 'data-url-status") + (ativo ? "?ativo=1" : "")' in js
    assert "isTrusted" in js and '"keydown", "pointerdown", "wheel"' in js and "mousemove" not in js


def test_a_foto_que_se_carrega_sozinha_nao_renova_e_a_que_se_abre_renova(casa):
    from conftest import cg_login
    with casa["db"].connect() as con:
        ids = {r["username"]: int(r["id"]) for r in banco(con).ler("SELECT id, username FROM users")}
    ana = casa["app"].test_client()
    cg_login(ana, "ana", SENHA)
    ana.get("/minha-rotina")
    r = ana.post(f"/comunicacao/para/{ids['ester']}/enviar", data={
        "csrf_token": _csrf(ana), "texto": "", "token": "t-foto",
        "anexo": (io.BytesIO(PNG), "foto.png")}, content_type="multipart/form-data")
    assert r.status_code == 302
    c = casa["c"]
    with casa["db"].connect() as con:
        cid = banco(con).valor("SELECT id FROM cm_conversas WHERE tipo='DIRETA'")
    html = c.get(f"/comunicacao/painel?c={cid}").get_data(as_text=True)
    sozinha = re.search(r'<img src="(/comunicacao/anexo/\d+\?auto=1)"', html).group(1)
    aberta = re.search(r'class="cm-imagem" href="(/comunicacao/anexo/\d+)"', html).group(1)
    marca = _marcar(c, 50)
    assert c.get(sozinha).status_code == 200 and _lida(c) == marca
    assert c.get(aberta).status_code == 200 and _lida(c) > marca


def test_o_que_se_digitou_na_produtividade_volta_depois_de_entrar_de_novo(casa):
    """Sessão vencida com a atividade digitada: o aviso manda apertar F5, e o digitado volta
    na mesma aba, só para a mesma pessoa."""
    html = casa["c"].get("/minha-rotina").get_data(as_text=True)
    with casa["db"].connect() as con:
        uid = banco(con).valor("SELECT id FROM users WHERE username='ester'")
    assert f'data-prod-rapida data-usuario="{uid}"' in html
    js = (RAIZ / "static" / "produtividade_rapida.js").read_text(encoding="utf-8")
    assert js.index("guardarDigitado();\n        return { ok: false, erro: SESSAO_MUDOU }") > 0
    assert 'd.usuario !== caixa.getAttribute("data-usuario")' in js
    assert "sessionStorage" in js and "devolverDigitado();" in js


def test_a_cobranca_pergunta_dizendo_que_e_a_tela():
    tela = (RAIZ / "templates" / "cobranca_ficha.html").read_text(encoding="utf-8")
    assert 'fetch(location.pathname + "?andamento=1"' in tela
