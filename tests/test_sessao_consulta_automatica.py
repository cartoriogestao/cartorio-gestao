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
def test_a_consulta_automatica_recusa_a_vencida_sem_gastar_nada(casa, endpoint, metodo, url):
    """Diz que venceu, em JSON, sem renovar nem limpar (N6); e não mostra nada de quem estava."""
    c = casa["c"]
    marca = _marcar(c, 24 * 60)
    for _ in range(2):
        r = _pedir(c, metodo, url)
        if endpoint == "senhas_tv_estado":      # público: segue, sem renovar
            assert r.status_code != 401
        else:
            assert r.status_code == 401 and r.mimetype == "application/json"
            assert r.headers["X-CG-Sessao"] == "vencida" and r.get_json()["sessao"] == "vencida"
            assert "ESTER" not in r.get_data(as_text=True)
        assert _lida(c) == marca
    # a tela da pessoa é que encerra, e diz por quê
    r = c.get("/minha-rotina", follow_redirects=True)
    assert "Sessão encerrada por inatividade." in r.get_data(as_text=True)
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
    """Um ato longo, numa tela só: a consulta da sessão leva `ativo=1` quando houve gente."""
    c = casa["c"]
    marca = _marcar(c, 50)
    r = c.get("/sessao/estado?ativo=1")
    assert r.status_code == 200 and r.get_json()["viva"] and _lida(c) > marca
    marca = _marcar(c, 50)
    for outro in ("", "?ativo=0", "?ativo=", "?ativo=2"):
        assert c.get("/sessao/estado" + outro).get_json()["viva"]
        assert _lida(c) == marca
    # e não ressuscita a vencida
    marca = _marcar(c, 24 * 60)
    assert c.get("/sessao/estado?ativo=1").get_json()["viva"] is False and _lida(c) == marca
    # a do cronômetro não segura mais, com parâmetro nenhum
    marca = _marcar(c, 50)
    c.get("/administrativo/produtividade/api/cronometro/status?ativo=1")
    assert _lida(c) == marca


def test_quem_volta_no_ultimo_minuto_nao_cai(casa):
    """N5: a atividade segue na hora; a 10 s do fim ainda renova."""
    c = casa["c"]
    marca = _marcar(c, 59.8)
    assert c.get("/sessao/estado?ativo=1").get_json()["viva"] and _lida(c) > marca
    js = _js()
    assert "MINIMO_ENTRE_AVISOS = 30000" in js
    corpo = js[js.index("function atividade()"):js.index("function ouvir(doc)")]
    assert corpo.index("if (falta <= 0)") < corpo.index("perguntar();")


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


def test_a_cobranca_pergunta_dizendo_que_e_a_tela():
    tela = (RAIZ / "templates" / "cobranca_ficha.html").read_text(encoding="utf-8")
    assert 'fetch(location.pathname + "?andamento=1"' in tela


# ------------------------------------------------- a sessão vencida e o que se digitou (N6)

def _js() -> str:
    return (RAIZ / "static" / "sessao.js").read_text(encoding="utf-8")


DIGITADO = {"nome": "Grupo digitado antes", "observacao": "linha 1\nlinha <b>2</b>", "senha_atual": "SEGREDO-1"}
CASA = {"Origin": "http://localhost"}


def _estado(c) -> dict:
    r = c.get("/sessao/estado")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store"
    return r.get_json()


def test_o_estado_diz_de_quem_e_e_quanto_falta(casa):
    c = casa["c"]
    e = _estado(c)
    with casa["db"].connect() as con:
        uid = banco(con).valor("SELECT id FROM users WHERE username='ester'")
    assert e["viva"] and e["usuario"] == uid and e["csrf"] == _csrf(c) and 3500 < e["restam"] <= 3600
    anonimo = casa["app"].test_client()
    e = _estado(anonimo)
    assert e == {"viva": False, "usuario": None, "motivo": "Sua sessão foi encerrada."}


def test_quanto_falta_e_o_primeiro_dos_dois_prazos():
    import sessao_web as SW
    agora = datetime(2026, 11, 29, 12, 0, 0)
    iso = lambda m: (agora - timedelta(minutes=m)).isoformat(timespec="seconds")   # noqa: E731
    assert SW.segundos_que_restam(agora, iso(50), iso(60), 60, 12) == 600
    assert SW.segundos_que_restam(agora, iso(0), iso(12 * 60 - 1), 60, 12) == 60
    assert SW.segundos_que_restam(agora, iso(90), iso(90), 60, 12) == 0
    assert SW.segundos_que_restam(agora, None, None, 60, 12) == 0


def test_o_post_com_a_sessao_vencida_recebe_pagina_clara_e_nada_grava(casa):
    c = casa["c"]
    token = _csrf(c)
    _marcar(c, 24 * 60)
    c.get("/comunicacao/estado.json")           # a tela já perguntou, sozinha
    r = c.post("/comunicacao/grupos/novo", data={"csrf_token": token, **DIGITADO}, headers=CASA)
    html = r.get_data(as_text=True)
    assert r.status_code == 401 and r.headers["Cache-Control"] == "no-store"
    assert "Sessão encerrada por inatividade." in html and "Nada foi gravado" in html
    assert "Entre de novo, em outra aba" in html and 'href="/login?next=/sessao/entrei"' in html
    # NADA do que veio volta (N7): ali vêm senha, PIN e chave
    assert "Grupo digitado" not in html and "linha 1" not in html and "linha &lt;b" not in html
    assert "SEGREDO-1" not in html and token not in html
    assert "Voltar" in html
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM cm_conversas") == 0


def test_o_token_velho_continua_recusado_e_a_pagina_explica(casa):
    """A proteção CSRF não afrouxa: com a sessão boa e o token de antes, nada se grava."""
    c = casa["c"]
    r = c.post("/comunicacao/grupos/novo", data={"csrf_token": "token-velho", **DIGITADO}, headers=CASA)
    html = r.get_data(as_text=True)
    assert r.status_code == 400 and "A página estava desatualizada" in html and "Nada foi gravado" in html
    assert "Grupo digitado" not in html
    for pedido in ({"csrf_token": ""}, {}):
        assert c.post("/comunicacao/grupos/novo", data=pedido).status_code == 400
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM cm_conversas") == 0
    # quem manda por script recebe JSON
    r = c.post("/comunicacao/grupos/novo", data={"csrf_token": "token-velho"},
               headers={"X-Requested-With": "fetch"})
    assert r.status_code == 400 and r.get_json()["sessao"] == "token" and r.headers["X-CG-Sessao"] == "token"


def _campos_de_segredo() -> list[str]:
    """Todo campo de senha, chave, PIN, código ou frase que as telas da casa mandam."""
    nomes = set()
    for tela in (RAIZ / "templates").glob("*.html"):
        html = tela.read_text(encoding="utf-8-sig", errors="replace")
        for marca in re.findall(r"<(?:input|textarea)\b[^>]*>", html):
            nome = re.search(r"""name=["']([A-Za-z0-9_\-]+)""", marca)
            if nome and (re.search(r"""type=["']password""", marca)
                         or re.search(r"senha|chave|pin$|^pin|secret|token|api_?key|frase|codigo|atual|nova|confirm|"
                                      r"credencial|passw|segredo|certificado", nome.group(1), re.I)):
                nomes.add(nome.group(1))
    return sorted(nomes - {"csrf_token"})


SENTINELA = "SENTINELA-9f3a"


def test_nenhuma_rota_devolve_na_recusa_o_que_veio(casa, caplog):
    """N7: a página de recusa mostrava de volta senha, PIN e chave. Varre TODA rota de POST com
    todos os campos de segredo das telas, nas duas recusas e nas duas formas de resposta."""
    import logging
    caplog.set_level(logging.DEBUG)
    campos = _campos_de_segredo()
    assert len(campos) > 25 and {"pin", "confirmacao", "client_secret", "frase"} <= set(campos), campos
    corpo = {c: f"{SENTINELA}-{c}" for c in campos}
    corpo["csrf_token"] = f"{SENTINELA}-velho"
    c = casa["c"]
    rotas = []
    adaptador = casa["app"].url_map.bind("localhost")
    for regra in casa["app"].url_map.iter_rules():
        if "POST" in regra.methods and regra.endpoint not in ("whatsapp_webhook", "ccn_ponte_resultado", "static"):
            valores = {a: 1 if type(regra._converters.get(a)).__name__ == "IntegerConverter" else "x"
                       for a in regra.arguments}
            valores.update(regra.defaults or {})
            try:
                rotas.append((regra.endpoint, adaptador.build(regra.endpoint, valores, method="POST")))
            except Exception:                                      # noqa: BLE001
                continue
    assert len(rotas) > 700, len(rotas)
    json_ = {"X-Requested-With": "fetch", **CASA}
    vistos = {400: 0, 401: 0}
    with c.session_transaction() as s:
        guardada = dict(s)
    for n, (endpoint, url) in enumerate(rotas):
        # o token velho em todas; a vencida, na página e no JSON, alternadas
        vencida = n % 2 == 0
        with c.session_transaction() as s:
            s.clear()
            s.update(guardada)
            s["last_activity"] = (datetime.now() - timedelta(days=1 if vencida else 0)).isoformat(timespec="seconds")
        for cabecalhos in ((CASA, json_) if n % 40 == 0 else ((json_,) if n % 4 else (CASA,))):
            r = c.post(url, data=corpo, headers=cabecalhos)
            assert SENTINELA not in r.get_data(as_text=True), endpoint
            assert SENTINELA not in str(r.headers), endpoint
            vistos[r.status_code] = vistos.get(r.status_code, 0) + 1
    assert vistos[400] > 250 and vistos[401] > 250, vistos
    assert SENTINELA not in caplog.text
    with casa["db"].connect() as con:
        for tabela in ("audit_logs", "problemas"):
            if banco(con).valor("SELECT to_regclass(%s)", (tabela,)):
                assert not banco(con).valor(f"SELECT COUNT(*) FROM {tabela} t WHERE t::text LIKE %s",
                                            (f"%{SENTINELA}%",)), tabela
    fonte = (RAIZ / "sessao_web.py").read_text(encoding="utf-8") + (
        RAIZ / "templates" / "sessao_encerrada.html").read_text(encoding="utf-8")
    assert "request.form" not in fonte and "request.files" not in fonte and "digitado" not in fonte


def test_entrar_de_novo_com_a_mesma_pessoa_da_o_token_novo_que_salva(casa):
    """O caminho da tela: venceu, entrou em outra aba, o token novo chega e o salvar passa."""
    from conftest import cg_login
    c = casa["c"]
    antes = _csrf(c)
    eu = _estado(c)["usuario"]
    _marcar(c, 24 * 60)
    assert _estado(c) == {"viva": False, "usuario": None, "motivo": "Sessão encerrada por inatividade."}
    cg_login(c, "ester", SENHA)
    e = _estado(c)
    assert e["viva"] and e["usuario"] == eu and e["csrf"] != antes
    assert c.post("/comunicacao/grupos/novo", data={"csrf_token": antes, "nome": "Balcão"}).status_code == 400
    with casa["db"].connect() as con:
        ana = banco(con).valor("SELECT id FROM users WHERE username='ana'")
    r = c.post("/comunicacao/grupos/novo", data={"csrf_token": e["csrf"], "nome": "Balcão", "membros": str(ana)})
    assert r.status_code == 302
    # outra pessoa: o estado diz que é outra, e a tela não troca token nem descobre
    cg_login(c, "ana", SENHA)
    assert _estado(c)["usuario"] == ana != eu


def test_a_entrada_diz_por_que_caiu_ate_alguem_entrar(casa):
    c = casa["c"]
    _marcar(c, 24 * 60)
    r = c.get("/minha-rotina")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login?next=/minha-rotina")
    for _ in range(3):                           # o recado não se gasta
        assert "Sessão encerrada por inatividade." in c.get("/login").get_data(as_text=True)
    from conftest import cg_login
    cg_login(c, "ester", SENHA)
    with c.session_transaction() as s:
        assert "fim" not in s


@pytest.mark.parametrize("motivo, frase", [
    ("prazo", "passou do prazo de 12 horas"), ("senha", "a senha desta conta foi trocada"),
    ("desativado", "este usuário foi desativado")])
def test_o_teto_a_senha_trocada_e_a_desativacao_encerram_de_vez(casa, motivo, frase):
    c = casa["c"]
    token = _csrf(c)
    with c.session_transaction() as s:
        uid = s["user_id"]
        if motivo == "prazo":
            s["inicio"] = (datetime.now() - timedelta(hours=13)).isoformat(timespec="seconds")
    if motivo == "senha":
        casa["db"].reset_password(uid, "Outra#98765")
    if motivo == "desativado":
        with casa["db"].transaction() as con:
            banco(con).escrever("UPDATE users SET active=0 WHERE id=%s", (uid,))
    for _ in range(2):                           # atividade nenhuma a traz de volta
        e = c.get("/sessao/estado?ativo=1").get_json()
        assert e["viva"] is False and frase in e["motivo"]
    assert c.get("/comunicacao/estado.json").status_code == 401
    r = c.post("/comunicacao/grupos/novo", data={"csrf_token": token, **DIGITADO}, headers=CASA)
    assert r.status_code == 401 and frase in r.get_data(as_text=True)
    with c.session_transaction() as s:
        assert not s.get("user_id")


@pytest.mark.parametrize("motivo", ["inatividade", "prazo", "desativado"])
def test_a_vencida_que_a_consulta_viu_nao_volta_a_valer(casa, motivo):
    """Aumentar o prazo ou reativar o usuário não ressuscita a sessão sem senha."""
    from conftest import cg_login
    c, db = casa["c"], casa["db"]
    with c.session_transaction() as s:
        uid, antes = s["user_id"], dict(s)
    if motivo == "inatividade":
        _marcar(c, 90)
    elif motivo == "prazo":
        with c.session_transaction() as s:
            s["inicio"] = (datetime.now() - timedelta(hours=13)).isoformat(timespec="seconds")
    else:
        with db.transaction() as con:
            banco(con).escrever("UPDATE users SET active=0 WHERE id=%s", (uid,))
    assert c.get("/comunicacao/estado.json").status_code == 401
    # o prazo aumenta, o usuário volta
    db.set_settings({"session_timeout_minutes": "1440", "session_absolute_hours": "100"})
    with db.transaction() as con:
        banco(con).escrever("UPDATE users SET active=1 WHERE id=%s", (uid,))
    e = c.get("/sessao/estado?ativo=1").get_json()
    assert e["viva"] is False
    assert c.get("/comunicacao/estado.json").status_code == 401
    # a entrada nova vale, e a marca da velha sai
    cg_login(c, "ester", SENHA)
    assert _estado(c)["viva"] and c.get("/minha-rotina").status_code == 200
    assert c.get_cookie("cg_fim") is None
    assert antes["csrf_token"] != _csrf(c)


def test_a_resposta_atrasada_de_uma_aba_nao_derruba_a_entrada_de_outra(casa):
    """A corrida: a consulta da aba velha sai antes e responde depois da entrada nova. A marca é
    outro cookie e é da entrada velha: a nova continua valendo."""
    from conftest import cg_login
    c = casa["c"]
    _marcar(c, 90)
    atrasada = c.get("/comunicacao/estado.json")
    assert atrasada.status_code == 401
    # a resposta da consulta automática não escreve o cookie da sessão, só o da marca
    postos = [v.split("=")[0] for v in atrasada.headers.getlist("Set-Cookie")]
    assert postos == ["cg_fim"]
    marca = c.get_cookie("cg_fim").value
    c.delete_cookie("cg_fim")
    cg_login(c, "ester", SENHA)
    c.set_cookie("cg_fim", marca)                  # chegou agora, atrasada
    assert _estado(c)["viva"] and c.get("/minha-rotina").status_code == 200


def test_a_marca_do_fim_e_assinada_e_presa_a_entrada():
    import sessao_web as SW
    s = {"user_id": 7, "inicio": "2026-11-29T08:00:00", "csrf_token": "abc"}
    m = SW.marca_do_fim("chave", "inatividade", s)
    assert SW.motivo_marcado("chave", m, s) == "inatividade"
    assert "abc" not in m
    for ruim in (None, "", "inatividade", "inatividade.x", "senha." + m.split(".")[1], "outro." + m.split(".")[1]):
        assert SW.motivo_marcado("chave", ruim, s) is None
    assert SW.motivo_marcado("outra", m, s) is None
    for outra in ({**s, "csrf_token": "nova"}, {**s, "user_id": 8}, {**s, "inicio": "2026-11-29T09:00:00"}):
        assert SW.motivo_marcado("chave", m, outra) is None


def test_a_pagina_diz_quanto_falta_e_o_envio_normal_nao_espera(casa):
    """N8: salvar e sair perdia o envio, porque ele esperava a consulta. Contrato do script (o
    comportamento foi visto no Chrome, com o servidor a 1, 3 e 6 s)."""
    html = casa["c"].get("/minha-rotina").get_data(as_text=True)
    restam = int(re.search(r'<meta name="cg-sessao" content="\d+" data-restam="(\d+)">', html).group(1))
    assert 3590 <= restam <= 3600
    js = _js()
    assert "VALE_POR" not in js and "MARGEM = 30000" in js and "SALTO = 5000" in js
    envio = js[js.index('window.addEventListener("submit"'):js.index("var submitCru")]
    assert envio.index("if (aindaHaSessao()) { return; }") < envio.index("ev.preventDefault();")
    assert "|| abreOutraJanela(form, null) || aindaHaSessao()) {" in js
    corpo = js[js.index("window.fetch = function"):js.index("function olhar(r)")]
    assert corpo.index("if (aindaHaSessao())") < corpo.index("return conferir()")
    conta = js[js.index("function aindaHaSessao()"):js.index("var emVoo")]
    for parte in ("coberta", "incerta", "minha(ultimoEstado)", "Math.abs(peloRelogio - corrido) > SALTO",
                  "ultimoEstado.restam * 1000 - MARGEM"):
        assert parte in conta
    for evento in ('"visibilitychange"', '"resume"', '"pageshow"', "BroadcastChannel"):
        assert evento in js
    assert 'nav.type === "back_forward"' in js and "!nav.transferSize" in js
    assert 'window.addEventListener("beforeunload", avisarSaida)' in js


def test_a_volta_da_entrada_avisa_a_outra_aba_e_exige_estar_dentro(casa):
    html = casa["c"].get("/sessao/entrei").get_data(as_text=True)
    assert 'BroadcastChannel("cg-sessao").postMessage("entrei")' in html and "window.close()" in html
    assert "ESTER" not in html
    r = casa["app"].test_client().get("/sessao/entrei")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_o_auditor_tambem_tem_o_vigia_e_a_gaveta_tambem(casa):
    """N4: todo papel, nas duas molduras e no quadro da gaveta."""
    from conftest import cg_login
    casa["db"].create_user("carla", "CARLA DE TESTE", SENHA, "AUDITOR")
    c = casa["app"].test_client()
    cg_login(c, "carla", SENHA)
    with casa["db"].connect() as con:
        uid = banco(con).valor("SELECT id FROM users WHERE username='carla'")
    for url in ("/minha-rotina", "/comunicacao/painel"):
        html = c.get(url, follow_redirects=True).get_data(as_text=True)
        assert f'<meta name="cg-sessao" content="{uid}" data-restam="' in html and "sessao.js" in html, url
    marca = _marcar(c, 50)
    assert c.get("/sessao/estado?ativo=1").get_json()["viva"] and _lida(c) > marca
    assert 'name="cg-sessao"' not in casa["app"].test_client().get("/login").get_data(as_text=True)


def test_o_script_da_sessao_nao_guarda_nada_e_confere_antes_de_enviar():
    """Contrato do script (não há navegador na suíte; o comportamento foi visto na tela)."""
    js = _js()
    for proibido in ("localStorage", "sessionStorage", "document.cookie", "indexedDB", "mousemove", "innerHTML"):
        assert proibido not in js
    for ev in ("keydown", "pointerdown", "wheel", "beforeinput", "input", "paste", "drop"):
        assert f'"{ev}"' in js
    assert "e.isTrusted" in js
    # a mesma pessoa, e só ela, descobre a tela e recebe o token
    assert "return !!e && e.viva && e.usuario === EU;" in js
    assert "if (minha(e)) { trocarToken(e.csrf); descobrir(); return; }" in js
    assert 'window.addEventListener("submit"' in js and "HTMLFormElement.prototype.submit = " in js
    assert "window.fetch = function" in js and "showModal" in js
    # o envio que abre outra janela vai direto: esperar a consulta o entregava ao bloqueador
    assert js.count("|| abreOutraJanela(form, botao)) { return; }") == 1
    assert js.count("|| abreOutraJanela(form, null) || aindaHaSessao()) {") == 1
    assert 'botao.getAttribute("formtarget")' in js and "cgSessaoConferindo" in js
    prod = (RAIZ / "static" / "produtividade_rapida.js").read_text(encoding="utf-8")
    assert "sessionStorage" not in prod


def test_entrar_de_novo_com_as_duas_etapas_termina_na_volta(casa, monkeypatch):
    """A entrada da tela coberta é a de sempre: senha e código, e só então `/sessao/entrei`."""
    import dois_fatores as DF
    tempo = [1_800_000_000.0]
    monkeypatch.setattr(DF, "relogio", lambda: tempo[0])
    with casa["db"].transaction() as con:
        uid = banco(con).valor("SELECT id FROM users WHERE username='ester'")
        segredo = DF.iniciar(con, uid, pasta=casa["dados"])
        DF.confirmar(con, uid, DF.totp(segredo, tempo[0]), pasta=casa["dados"], instante=tempo[0])
    tempo[0] += 30
    c = casa["c"]
    _marcar(c, 24 * 60)
    c.get("/login?next=/sessao/entrei")
    r = c.post("/login?next=/sessao/entrei", data={"csrf_token": _csrf(c), "username": "ester", "password": SENHA})
    assert r.status_code == 302 and "/login/dois-fatores" in r.headers["Location"]
    assert _estado(c)["viva"] is False           # só a senha não descobre a tela
    r = c.post("/login/dois-fatores", data={"csrf_token": _csrf(c), "codigo": DF.totp(segredo, tempo[0])})
    assert r.status_code == 302 and r.headers["Location"].endswith("/sessao/entrei")
    assert _estado(c)["usuario"] == uid
