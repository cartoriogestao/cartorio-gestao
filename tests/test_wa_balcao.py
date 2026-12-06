"""Fatia 2 do Balcao WhatsApp — config, HMAC, envio mockado, puxar.

Nao fala com a Meta de verdade. Nao abre tunel. Nao instala worker no Windows.
"""
from __future__ import annotations

import glob
import hashlib
import hmac
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import wa_balcao as WA
import wa_fila as FILA
import wa_puxar as PUXAR
import wa_schema as SCH

SENHA = "Senha#12345"


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela nao trouxe csrf_token"
    return achado.group(1)


def _sessao(cg_casa):
    app = cg_casa['app']
    banco = cg_casa['banco']
    dados = cg_casa['dados']
    bd = cg_casa['db']
    bd.create_user("tabeliao", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    # O `X-Wa-Test` destes testes só entra com o modo de teste LIGADO (LX11,
    # M6 do LS01): de fábrica ele nasce desligado e o webhook recusa.
    with bd.transaction() as con:
        WA.gravar_config(con, SCH.CHAVE_MODO_TESTE, "1")
    c = app.test_client()
    c.post("/login",
           data={"username": "tabeliao", "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return {"app": app, "c": c, "banco": banco, "bd": bd}


@pytest.fixture()
def s(cg_casa):
    return _sessao(cg_casa)


def _payload(texto: str, meta_id: str = "wamid.teste-1",
             wa_id: str = "5599988887777") -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{
            "changes": [{
                "value": {
                    "contacts": [{
                        "profile": {"name": "Fulano da Silva"},
                        "wa_id": wa_id,
                    }],
                    "messages": [{
                        "from": wa_id,
                        "id": meta_id,
                        "type": "text",
                        "text": {"body": texto},
                    }],
                }
            }]
        }],
    }


def _csrf(c, path="/whatsapp"):
    return _token(c.get(path).get_data(as_text=True))


# ------------------------------------------- classificar


def test_classificar_horario():
    assert WA.classificar("Qual o horario que o cartorio abre?") == "horario"
    assert WA.classificar("Que horas fecha?") == "horario"


def test_classificar_certidao():
    assert WA.classificar("Preciso de certidao de nascimento") == "certidao"
    assert WA.classificar("certidão de casamento") == "certidao"
    assert WA.classificar("certidao de obito") == "certidao"


def test_classificar_protesto():
    assert WA.classificar("Tem protesto no meu nome?") == "protesto"
    assert WA.classificar("saiu o edital de intimacao") == "protesto"


def test_rascunho_nao_inventa_horario():
    texto = WA.rascunhar("abre que horas?", "horario", None)
    assert "confirmar horario de balcao" in texto
    assert "08:" not in texto and "8h" not in texto.lower()


def test_rascunho_sensivel_nao_traz_dado_de_livro():
    t = WA.rascunhar("certidao", "certidao", None)
    assert "livro" in t.lower()
    assert "nao enviamos" in t.lower() or "não enviamos" in t.lower()


# ------------------------------------------- webhook GET


def test_webhook_get_verify(s):
    r = s["c"].get(
        "/whatsapp/webhook",
        query_string={
            "hub.mode": "subscribe",
            "hub.verify_token": SCH.VERIFY_TOKEN_DEV,
            "hub.challenge": "desafio-123",
        },
    )
    assert r.status_code == 200
    assert r.get_data(as_text=True) == "desafio-123"


def test_webhook_get_token_errado(s):
    r = s["c"].get(
        "/whatsapp/webhook",
        query_string={
            "hub.mode": "subscribe",
            "hub.verify_token": "nao-e-este",
            "hub.challenge": "x",
        },
    )
    assert r.status_code == 403


# ------------------------------------------- webhook POST + idempotencia


def test_webhook_post_cria_conversa_mensagem_rascunho_e_e_idempotente(s):
    corpo = _payload("Qual o horario de voces?", meta_id="wamid.abc")
    r1 = s["c"].post(
        "/whatsapp/webhook",
        data=json.dumps(corpo),
        content_type="application/json",
        headers={"X-Wa-Test": "1"},
    )
    assert r1.status_code == 200

    r2 = s["c"].post(
        "/whatsapp/webhook",
        data=json.dumps(corpo),
        content_type="application/json",
        headers={"X-Wa-Test": "1"},
    )
    assert r2.status_code == 200

    import sqlite3
    con = sqlite3.connect(s["banco"])
    con.row_factory = sqlite3.Row
    convs = list(con.execute("SELECT * FROM wa_conversa"))
    msgs = list(con.execute("SELECT * FROM wa_mensagem"))
    assert len(convs) == 1
    assert len(msgs) == 1
    assert convs[0]["etiqueta"] == "horario"
    assert convs[0]["sugestao"] and not convs[0]["rascunho"]
    assert convs[0]["auto_ok"] == 0
    assert msgs[0]["meta_id"] == "wamid.abc"
    assert msgs[0]["direcao"] == "in"
    con.close()


# ------------------------------------------- GET /whatsapp


def test_get_whatsapp_lista(s):
    corpo = _payload("preciso de certidao de casamento", meta_id="wamid.lista")
    s["c"].post(
        "/whatsapp/webhook",
        data=json.dumps(corpo),
        content_type="application/json",
        headers={"X-Wa-Test": "1"},
    )
    r = s["c"].get("/whatsapp")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "WhatsApp" in html
    assert "Fulano da Silva" in html
    assert "certidao" in html
    assert "preciso de certidao" in html.lower() or "certidao de casamento" in html.lower()
    assert "Configura" in html


# ------------------------------------------- config (login + verify_token)


def test_get_config_exige_login(tmp_path):
    """A tela de configuracao nao abre para quem nao entrou.

    **A CASA PRECISA DE UM USUARIO PARA O TESTE PROVAR O QUE ELE DIZ.** Sem
    nenhum, o sistema manda para `/setup` — que e o certo, e e a primeira
    coisa que ele faz numa instalacao nova. So que `/setup` **nao prova que a
    tela exige login**: prova que a casa ainda nao existe.

    Este teste passava a afirmar o contrario do proprio nome; agora ele cria o
    usuario, sai do setup, e ai confere o que se quer conferir.
    """
    import glob

    from app import create_app
    from database import Database

    dados = tmp_path / "dados"
    dados.mkdir()
    app = create_app({"DATA_DIR": str(dados)})
    Database(Path(glob.glob(f"{dados}/*.sqlite3")[0])).create_user(
        "tabeliao", "MARIO EXEMPLO DOS SANTOS", "Senha#12345", "ADMIN")
    r = app.test_client().get("/whatsapp/config", follow_redirects=False)
    assert r.status_code in (301, 302, 303, 307, 308)
    assert "login" in (r.headers.get("Location") or "").lower()


def test_post_config_grava_verify_token_e_webhook_usa(s):
    csrf = _csrf(s["c"], "/whatsapp/config")
    r = s["c"].post(
        "/whatsapp/config",
        data={"csrf_token": csrf, "verify_token": "token-oficial-casa",
              "phone_number_id": "", "access_token": "", "app_secret": "",
              "caixa_url": "", "caixa_segredo": ""},
        follow_redirects=False,
    )
    assert r.status_code in (200, 302, 303)

    ok = s["c"].get(
        "/whatsapp/webhook",
        query_string={
            "hub.mode": "subscribe",
            "hub.verify_token": "token-oficial-casa",
            "hub.challenge": "desafio-oficial",
        },
    )
    assert ok.status_code == 200
    assert ok.get_data(as_text=True) == "desafio-oficial"

    antigo = s["c"].get(
        "/whatsapp/webhook",
        query_string={
            "hub.mode": "subscribe",
            "hub.verify_token": SCH.VERIFY_TOKEN_DEV,
            "hub.challenge": "nao",
        },
    )
    assert antigo.status_code == 403

    errado = s["c"].get(
        "/whatsapp/webhook",
        query_string={
            "hub.mode": "subscribe",
            "hub.verify_token": "outro",
            "hub.challenge": "nao",
        },
    )
    assert errado.status_code == 403


# ------------------------------------------- HMAC


def _assinado(secret: str, corpo: bytes) -> str:
    hx = hmac.new(secret.encode("utf-8"), corpo, hashlib.sha256).hexdigest()
    return "sha256=" + hx


def test_hmac_secret_correto_aceita_errado_403(s):
    import sqlite3
    con = sqlite3.connect(s["banco"])
    WA.gravar_config(con, SCH.CHAVE_APP_SECRET, "segredo-de-teste")
    con.commit()
    con.close()

    corpo_obj = _payload("horario de vocês?", meta_id="wamid.hmac-ok")
    bruto = json.dumps(corpo_obj).encode("utf-8")

    r_ok = s["c"].post(
        "/whatsapp/webhook",
        data=bruto,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _assinado("segredo-de-teste", bruto)},
    )
    assert r_ok.status_code == 200

    corpo2 = json.dumps(_payload("outra", meta_id="wamid.hmac-bad")).encode()
    r_bad = s["c"].post(
        "/whatsapp/webhook",
        data=corpo2,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _assinado("segredo-errado", corpo2)},
    )
    assert r_bad.status_code == 403

    r_teste = s["c"].post(
        "/whatsapp/webhook",
        data=corpo2,
        content_type="application/json",
        headers={"X-Wa-Test": "1"},
    )
    assert r_teste.status_code == 403


# ------------------------------------------- enviar


class _Resp:
    def __init__(self, status, body):
        self.status = status
        self._body = body.encode("utf-8") if isinstance(body, str) else body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _entrar(s, texto="oi", meta_id="wamid.in-env"):
    s["c"].post(
        "/whatsapp/webhook",
        data=json.dumps(_payload(texto, meta_id=meta_id)),
        content_type="application/json",
        headers={"X-Wa-Test": "1"},
    )
    import sqlite3
    con = sqlite3.connect(s["banco"])
    cid = con.execute("SELECT id FROM wa_conversa").fetchone()[0]
    con.close()
    return cid


def test_enviar_mock_graph_cria_mensagem_out(s):
    import sqlite3
    con = sqlite3.connect(s["banco"])
    WA.gravar_config(con, SCH.CHAVE_TOKEN, "EAAB-teste")
    WA.gravar_config(con, SCH.CHAVE_PHONE, "123456789")
    con.commit()
    con.close()
    cid = _entrar(s)

    def fake_urlopen(req, timeout=None):
        assert "graph.facebook.com/v21.0/123456789/messages" in req.full_url
        return _Resp(200, json.dumps({"messages": [{"id": "wamid.out-1"}]}))

    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    csrf = _token(html)
    with patch("urllib.request.urlopen", side_effect=fake_urlopen) as m:
        # a sugestão nunca sai sozinha (30/10/2026): o texto vem da caixa
        r = s["c"].post(
            f"/whatsapp/{cid}/enviar",
            data={"csrf_token": csrf, "rascunho": "Bom dia."},
            follow_redirects=False,
        )
        assert m.called
    assert r.status_code in (200, 302, 303)

    con = sqlite3.connect(s["banco"])
    con.row_factory = sqlite3.Row
    outs = list(con.execute(
        "SELECT * FROM wa_mensagem WHERE direcao='out'"))
    conv = con.execute("SELECT * FROM wa_conversa WHERE id=?", (cid,)).fetchone()
    assert len(outs) == 1
    assert outs[0]["texto"]
    assert conv["status"] == "aguardando"
    con.close()


def test_enviar_sem_token_4xx_nao_chama_rede(s):
    cid = _entrar(s, meta_id="wamid.in-sem-token")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    csrf = _token(html)
    with patch("urllib.request.urlopen") as m:
        r = s["c"].post(
            f"/whatsapp/{cid}/enviar",
            data={"csrf_token": csrf},
            follow_redirects=False,
        )
        assert not m.called
    # 27/10/2026: a recusa volta à conversa com o aviso (302). Com o status 400
    # o navegador não seguia o redirecionamento e mostrava «Redirecting…».
    assert r.status_code == 302
    assert f"/whatsapp/{cid}" in r.headers["Location"]
    import sqlite3
    con = sqlite3.connect(s["banco"])
    n_out = con.execute(
        "SELECT COUNT(*) FROM wa_mensagem WHERE direcao='out'").fetchone()[0]
    con.close()
    assert n_out == 0


# ------------------------------------------- puxar (mock, sem rede)


def test_puxar_mock_aplica_pendente(s):
    import sqlite3
    con = sqlite3.connect(s["banco"])
    con.row_factory = sqlite3.Row
    WA.gravar_config(con, SCH.CHAVE_CAIXA_URL, "https://exemplo.invalid/pendentes")
    con.commit()

    def http_get(url, segredo):
        assert url.endswith("/pendentes")
        corpo = _payload("qual o horario?", meta_id="wamid.caixa-1")
        return 200, json.dumps({"pendentes": [corpo]})

    achado = PUXAR.buscar_pendentes(con, http_get=http_get)
    assert achado["ok"] is True
    r = PUXAR.aplicar_itens(con, achado["itens"])
    assert r["ok"] is True
    assert r["aplicadas"] == 1
    n = con.execute("SELECT COUNT(*) FROM wa_conversa").fetchone()[0]
    assert n == 1
    con.close()


# ------------------------------------------- revisao do L023 (PostgreSQL nativo)


def test_segunda_mensagem_sem_nome_guarda_o_nome_e_com_nome_troca(cg_casa):
    """`COALESCE(NULLIF(%s, ''), nome)` no UPDATE da conversa que ja existe:
    nome vazio nao apaga o que havia; nome novo troca."""
    import sqlite3
    con = sqlite3.connect(cg_casa["banco"])
    try:
        WA.aplicar_entrada(con, _payload("oi", meta_id="wamid.nome-1"))
        sem_nome = {"messages": [{"from": "5599988887777", "id": "wamid.nome-2",
                                  "text": {"body": "oi de novo"}}]}
        assert WA.aplicar_entrada(con, sem_nome)["criadas"] == 1
        con.commit()
        assert [c["nome"] for c in FILA.listar(con, agora=WA.agora_iso())] == ["Fulano da Silva"]

        com_nome = _payload("sou eu", meta_id="wamid.nome-3")
        contato = com_nome["entry"][0]["changes"][0]["value"]["contacts"][0]
        contato["profile"]["name"] = "Ciclano de Tal"
        WA.aplicar_entrada(con, com_nome)
        con.commit()
        convs = FILA.listar(con, agora=WA.agora_iso())
        assert [c["nome"] for c in convs] == ["Ciclano de Tal"]
        assert len(WA.conversa(con, convs[0]["id"])["mensagens"]) == 3
    finally:
        con.close()


def test_a_entrada_confere_se_ja_chegou_dentro_da_trava(cg_casa, monkeypatch):
    """No SQLite, o BEGIN IMMEDIATE do webhook punha em fila duas entradas
    iguais (a Meta reenvia; duas pessoas puxam a caixa-postal juntas), e a
    segunda contava como repetida. Sem a ponte, "ja chegou?" e "ja tem
    conversa deste numero?" so valem se conferidos dentro da trava."""
    import sqlite3

    import banco_pg
    if not banco_pg.ativo():
        pytest.skip("modulo nativo: so roda com o PostgreSQL ligado (CG_PG_DSN)")
    import psycopg

    def livre() -> bool:
        with psycopg.connect(banco_pg.dsn(), autocommit=True) as outra:
            return bool(outra.execute(
                "SELECT pg_try_advisory_xact_lock(hashtext(%s))",
                ("wa_mensagem.meta_id",)).fetchone()[0])

    vistas = []
    ja_tem_meta, conversa_por_wa = WA._ja_tem_meta, WA._conversa_por_wa

    def espia_meta(con, meta_id):
        vistas.append(("meta_id", livre()))
        return ja_tem_meta(con, meta_id)

    def espia_wa(con, wa_id):
        vistas.append(("wa_id", livre()))
        return conversa_por_wa(con, wa_id)

    monkeypatch.setattr(WA, "_ja_tem_meta", espia_meta)
    monkeypatch.setattr(WA, "_conversa_por_wa", espia_wa)
    con = sqlite3.connect(cg_casa["banco"])
    try:
        r = WA.aplicar_entrada(con, _payload("oi", meta_id="wamid.trava-1"))
        con.commit()
    finally:
        con.close()
    assert r["criadas"] == 1
    assert vistas == [("meta_id", False), ("wa_id", False)], \
        "a conferencia rodou com a trava livre"


# ===================================================================
# A TELA DE CONVERSA (27/10/2026)
#
# `/whatsapp` e `/whatsapp/<id>` são a mesma tela: a lista à esquerda e a
# conversa em balões à direita. O `/novas` só lê o banco. O envio manda o que
# está na caixa: guarda como rascunho e segue o caminho de sempre.
# ===================================================================

from contextlib import contextmanager  # noqa: E402

from bd_nativo import banco as _banco  # noqa: E402

SCRIPT = "<script>alert(1)</script>"
ESCAPADO = "&lt;script&gt;alert(1)&lt;/script&gt;"


def _um(s, sql, args=()):
    with s["bd"].connect() as con:
        return _banco(con).um(sql, args)


def _mensagens(s, cid):
    with s["bd"].connect() as con:
        return _banco(con).ler(
            "SELECT * FROM wa_mensagem WHERE conversa_id=%s ORDER BY id", (cid,))


def _saidas(s, cid):
    return [m for m in _mensagens(s, cid) if m["direcao"] == "out"]


def _mais_uma(s, texto, meta_id):
    s["c"].post("/whatsapp/webhook", data=json.dumps(_payload(texto, meta_id=meta_id)),
                content_type="application/json", headers={"X-Wa-Test": "1"})


def _logar(app, usuario):
    c = app.test_client()
    c.post("/login",
           data={"username": usuario, "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return c


def _com_token(s):
    with s["bd"].transaction() as con:
        WA.gravar_config(con, SCH.CHAVE_TOKEN, "EAAB-teste")
        WA.gravar_config(con, SCH.CHAVE_PHONE, "123456789")


def _saida(s, cid, texto, autor, meta_id):
    with s["bd"].transaction() as con:
        WA.gravar_saida(con, cid, texto, meta_id, autor=autor)


def test_a_lista_pede_para_escolher_e_a_conversa_abre_na_mesma_tela(s):
    cid = _entrar(s, texto="e a certidao?", meta_id="wamid.tela-1")
    html = s["c"].get("/whatsapp").get_data(as_text=True)
    assert "Escolha uma conversa" in html
    assert "Fulano da Silva" in html and 'class="wa-item' in html
    assert "wa-balao" not in html
    r = s["c"].get(f"/whatsapp/{cid}")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Escolha uma conversa" not in html
    assert 'class="wa-item' in html and 'aria-current="true"' in html
    assert "wa-balao wa-in" in html and "e a certidao?" in html
    assert s["c"].get("/whatsapp/999999").status_code == 404


def test_recebida_a_esquerda_enviada_a_direita_e_a_ia_marcada(s):
    cid = _entrar(s, meta_id="wamid.lados")
    _saida(s, cid, "Bom dia! Já saiu.", "ia", "wamid.saida-ia")
    _saida(s, cid, "Pode retirar no balcão.", "MARIO EXEMPLO DOS SANTOS", "wamid.saida-p")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    assert html.count("wa-balao wa-in") == 1 and html.count("wa-balao wa-out") == 2
    assert "resposta automática (IA)" in html
    assert "enviada por MARIO EXEMPLO DOS SANTOS" in html
    # o id da Meta vai no `title`, ao passar o mouse, e não no texto do balão
    assert 'title="wamid.saida-ia"' in html and ">wamid.saida-ia<" not in html


def test_os_baloes_tem_dois_tons_de_azul_do_sistema_e_nada_de_verde():
    css = (RAIZ / "static" / "app.css").read_text(encoding="utf-8")
    assert "--balao-recebido:#e7f1fc" in css and "--balao-enviado:var(--accent2)" in css
    regras = "\n".join(linha for linha in css.splitlines() if linha.startswith(".wa-"))
    assert "var(--balao-recebido)" in regras and "var(--balao-enviado)" in regras
    for verde in ("#d9fdd3", "#25d366", "#dcf8c6", "#075e54", "green"):
        assert verde not in regras.lower(), verde


def test_o_texto_do_cliente_sai_escapado_na_tela_e_no_novas(s):
    cid = _entrar(s, texto="primeira", meta_id="wamid.esc-0")
    ultimo = _mensagens(s, cid)[-1]["id"]
    _mais_uma(s, SCRIPT, "wamid.esc-1")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    assert SCRIPT not in html and ESCAPADO in html
    novas = s["c"].get(f"/whatsapp/{cid}/novas?depois={ultimo}").get_json()
    assert SCRIPT not in novas["html"] and ESCAPADO in novas["html"]
    assert SCRIPT not in s["c"].get("/whatsapp/lista-parcial").get_data(as_text=True)


def test_novas_traz_so_o_que_veio_depois(s, cg_casa):
    cid = _entrar(s, texto="um", meta_id="wamid.nv-1")
    _mais_uma(s, "msg 2", "wamid.nv-2")
    _mais_uma(s, "msg 3", "wamid.nv-3")
    ids = [m["id"] for m in _mensagens(s, cid)]
    assert len(ids) == 3
    r = s["c"].get(f"/whatsapp/{cid}/novas?depois={ids[0]}")
    assert r.status_code == 200
    d = r.get_json()
    assert re.findall(r'data-id="(\d+)"', d["html"]) == [str(i) for i in ids[1:]]
    assert d["ultimo"] == ids[-1] and d["status"] and d["modo"]
    assert "janela_fora" in d
    # o separador do dia que já está na tela não se repete
    assert "wa-dia" not in d["html"]
    vazio = s["c"].get(f"/whatsapp/{cid}/novas?depois={ids[-1]}").get_json()
    assert vazio["html"] == "" and vazio["ultimo"] == ids[-1]
    assert s["c"].get("/whatsapp/999999/novas?depois=0").status_code == 404
    r = cg_casa["app"].test_client().get(f"/whatsapp/{cid}/novas?depois=0")
    assert r.status_code in (302, 303) and "login" in r.headers["Location"]


def test_novas_e_a_lista_so_leem_o_banco_e_nao_falam_com_a_rede(s, monkeypatch):
    cid = _entrar(s, meta_id="wamid.nv-rede")

    def sem_escrita():
        raise AssertionError("o /novas ou a lista abriu transação de escrita")
    monkeypatch.setattr(s["bd"], "transaction", sem_escrita)
    with patch("urllib.request.urlopen") as rede:
        assert s["c"].get(f"/whatsapp/{cid}/novas?depois=0").status_code == 200
        assert s["c"].get("/whatsapp/lista-parcial").status_code == 200
    assert not rede.called


def _transacao_vigiada(s, monkeypatch):
    original = s["bd"].transaction
    aberta = []

    @contextmanager
    def vigiada():
        with original() as con:
            aberta.append(1)
            try:
                yield con
            finally:
                aberta.pop()
    monkeypatch.setattr(s["bd"], "transaction", vigiada)
    return aberta


def test_enviar_o_texto_da_caixa_guarda_posta_fora_da_transacao_e_grava(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.caixa")
    aberta = _transacao_vigiada(s, monkeypatch)
    postados = []

    def postar(pedido):
        postados.append(bool(aberta))
        return "wamid.caixa-out"
    monkeypatch.setattr(WA, "postar_envio", postar)
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    r = s["c"].post(f"/whatsapp/{cid}/enviar",
                    data={"csrf_token": csrf, "rascunho": "  A certidão já saiu.  "})
    assert r.status_code == 302 and f"/whatsapp/{cid}" in r.headers["Location"]
    assert postados == [False], "o postar_envio rodou dentro da transação"
    # a saída limpa (30/10/2026): o que foi enviado não volta à caixa
    assert not _um(s, "SELECT rascunho FROM wa_conversa WHERE id=%s", (cid,))["rascunho"]
    assert [(m["texto"], m["meta_id"]) for m in _saidas(s, cid)] == [
        ("A certidão já saiu.", "wamid.caixa-out")]


def test_enviar_com_a_caixa_vazia_e_recusado_sem_rede(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.vazia")
    monkeypatch.setattr(WA, "postar_envio",
                        lambda pedido: pytest.fail("a caixa vazia chamou a rede"))
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    r = s["c"].post(f"/whatsapp/{cid}/enviar", data={"csrf_token": csrf, "rascunho": "   "})
    assert r.status_code == 302 and f"/whatsapp/{cid}" in r.headers["Location"]
    assert not _saidas(s, cid)
    assert "Escreva a mensagem." in s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)


def test_enviar_sem_o_campo_manda_o_rascunho_guardado(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.guardado")
    with s["bd"].transaction() as con:
        WA.salvar_rascunho(con, cid, "Rascunho guardado antes.")
    monkeypatch.setattr(WA, "postar_envio", lambda pedido: "wamid.guardado-out")
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    assert s["c"].post(f"/whatsapp/{cid}/enviar", data={"csrf_token": csrf}).status_code == 302
    assert [m["texto"] for m in _saidas(s, cid)] == ["Rascunho guardado antes."]


def test_o_auditor_ve_a_tela_e_o_novas_e_nao_envia(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.auditor")
    s["bd"].create_user("fiscal", "Auditor Exemplo", SENHA, "AUDITOR")
    fiscal = _logar(s["app"], "fiscal")
    tela = fiscal.get(f"/whatsapp/{cid}")
    assert tela.status_code == 200 and "wa-balao" in tela.get_data(as_text=True)
    assert fiscal.get(f"/whatsapp/{cid}/novas?depois=0").status_code == 200
    monkeypatch.setattr(WA, "postar_envio",
                        lambda pedido: pytest.fail("o AUDITOR chegou à rede"))
    r = fiscal.post(f"/whatsapp/{cid}/enviar",
                    data={"csrf_token": _token(tela.get_data(as_text=True)),
                          "rascunho": "não pode sair"})
    assert r.status_code == 403
    assert not _saidas(s, cid)


def test_o_formulario_de_envio_usa_a_fila_e_o_de_arquivo_mantem_a_trava(s):
    cid = _entrar(s, meta_id="wamid.dobro")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    form = re.search(r'<form[^>]*action="/whatsapp/%d/enviar"[^>]*>' % cid, html)
    assert form and "data-wa-fila" in form.group(0)
    assert "data-wa-envio-unico" not in form.group(0)
    arquivo = re.search(r'<form[^>]*action="/whatsapp/%d/arquivo"[^>]*>' % cid, html)
    assert arquivo and "data-wa-envio-unico" in arquivo.group(0)
    assert "/whatsapp_chat.js" in html
    js = (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")
    assert "form[data-wa-fila]" in js and "enviando…" not in js


def test_as_acoes_de_antes_continuam_e_voltam_para_a_conversa(s):
    cid = _entrar(s, meta_id="wamid.acoes")
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    for rota, dados in (("etiqueta", {"etiqueta": "retorno"}),
                        ("transferir", {"setor": "NOTAS"}),
                        ("assumir", {})):
        r = s["c"].post(f"/whatsapp/{cid}/{rota}", data={"csrf_token": csrf, **dados})
        assert r.status_code == 302, rota
        assert r.headers["Location"].endswith(f"/whatsapp/{cid}"), rota
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    # as etiquetas saíram da tela (segunda revisão do #73): a rota ficou, e a
    # etiqueta posta está no banco
    assert "Histórico da conversa" in html
    assert _um(s, "SELECT count(*) AS n FROM wa_etiqueta WHERE conversa_id=%s "
                  "AND etiqueta='retorno'", (cid,))["n"] == 1
    # o resolver volta à lista, como antes
    r = s["c"].post(f"/whatsapp/{cid}/resolver", data={"csrf_token": csrf})
    assert r.status_code == 302 and r.headers["Location"].endswith("/whatsapp")
    assert _um(s, "SELECT status FROM wa_conversa WHERE id=%s",
               (cid,))["status"] == "resolvida"


# -------------------------------------------- as perguntas automáticas e a sessão
#
# Revisão do #72: o `/novas` e a lista parcial são perguntas que a tela faz
# sozinha. Elas conferem o prazo de inatividade como qualquer rota, mas não o
# renovam: a tela aberta sem ninguém mexendo expira no prazo normal.

from datetime import datetime, timedelta  # noqa: E402


def _inatividade(s, minutos_atras):
    marca = (datetime.now() - timedelta(minutes=minutos_atras)).isoformat(timespec="seconds")
    with s["c"].session_transaction() as sessao:
        sessao["last_activity"] = marca
    return marca


def _ultima_atividade(s):
    with s["c"].session_transaction() as sessao:
        return sessao.get("last_activity")


def test_as_perguntas_automaticas_sao_rotas_de_verdade(s):
    """O conjunto do `app.py` fala de endpoints pelo nome: um nome trocado
    deixaria a pergunta renovar a sessão calada."""
    endpoints = {regra.endpoint for regra in s["app"].url_map.iter_rules()}
    assert {"whatsapp_novas", "whatsapp_lista_parcial"} <= endpoints
    app_py = (RAIZ / "app.py").read_text(encoding="utf-8")
    assert "ENDPOINTS_QUE_NAO_RENOVAM_A_SESSAO" in app_py
    assert '"whatsapp_novas", "whatsapp_lista_parcial"' in app_py


def test_novas_com_a_sessao_vencida_por_inatividade_vai_ao_login(s):
    cid = _entrar(s, meta_id="wamid.sessao-vencida")
    _inatividade(s, 24 * 60)
    r = s["c"].get(f"/whatsapp/{cid}/novas?depois=0")
    assert r.status_code in (302, 303) and "login" in r.headers["Location"]
    assert s["c"].get(f"/whatsapp/{cid}").status_code in (302, 303)


def test_uma_sequencia_de_novas_nao_adia_a_expiracao(s):
    cid = _entrar(s, meta_id="wamid.sessao-seq")
    marca = _inatividade(s, 50)
    for _ in range(3):
        assert s["c"].get(f"/whatsapp/{cid}/novas?depois=0").status_code == 200
        assert s["c"].get("/whatsapp/lista-parcial").status_code == 200
    assert _ultima_atividade(s) == marca, "a pergunta automática renovou a sessão"
    # a mesma sessão, passado o prazo, é recusada: as perguntas não a seguraram
    _inatividade(s, 24 * 60)
    r = s["c"].get(f"/whatsapp/{cid}/novas?depois=0")
    assert r.status_code in (302, 303) and "login" in r.headers["Location"]


def test_abrir_a_conversa_renova_a_sessao(s):
    cid = _entrar(s, meta_id="wamid.sessao-clique")
    marca = _inatividade(s, 50)
    assert s["c"].get(f"/whatsapp/{cid}").status_code == 200
    assert _ultima_atividade(s) != marca


def test_a_lista_parcial_se_identifica_e_o_js_para_na_resposta_estranha(s):
    r = s["c"].get("/whatsapp/lista-parcial")
    assert r.headers.get("X-Wa-Parcial") == "lista"
    js = (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")
    assert "r.redirected" in js and "window.location.reload()" in js
    assert '"X-Wa-Parcial"' in js and "application/json" in js
    assert "clearInterval" in js


# ===================================================================
# A LISTA FINAL E O HISTÓRICO OCULTO NA RETOMADA (27/10/2026)
#
# As abas filtram no banco (Sem responsável · Minhas · Todas · Resolvidas); a
# resolvida fica guardada, nada se apaga, e quando volta (o cliente escreve ou
# «Reativar conversa») a tela retoma pela mensagem nova. O responsável fica até
# 7 dias depois de resolvida.
# ===================================================================

import wa_fila as _FILA  # noqa: E402


def _chegar(s, wa_id, nome, texto, meta_id):
    corpo = _payload(texto, meta_id=meta_id, wa_id=wa_id)
    corpo["entry"][0]["changes"][0]["value"]["contacts"][0]["profile"]["name"] = nome
    s["c"].post("/whatsapp/webhook", data=json.dumps(corpo),
                content_type="application/json", headers={"X-Wa-Test": "1"})
    return int(_um(s, "SELECT id FROM wa_conversa WHERE wa_id=%s", (wa_id,))["id"])


def _sql(s, comando, args=()):
    with s["bd"].transaction() as con:
        _banco(con).escrever(comando, args)


def _eu(s):
    return int(_um(s, "SELECT id FROM users WHERE username='tabeliao'")["id"])


def _dias_atras(dias):
    return (datetime.now() - timedelta(days=dias)).replace(microsecond=0).isoformat()


def _resolver(s, cid):
    r = s["c"].post(f"/whatsapp/{cid}/resolver", data={"csrf_token": _csrf(s["c"])})
    assert r.status_code == 302


def _nomes_da_aba(s, aba):
    html = s["c"].get(f"/whatsapp?aba={aba}" if aba else "/whatsapp").get_data(as_text=True)
    return re.findall(r'class="wa-item-nome">([^<]+)<', html), html


def _conta(html, aba):
    achado = re.search(r'data-wa-aba="%s".*?class="wa-conta">(\d+)<' % aba, html, re.S)
    return int(achado.group(1))


def test_as_abas_trazem_so_o_que_devem_e_sem_responsavel_abre(s):
    s["bd"].create_user("beatriz", "Beatriz Exemplo", SENHA, "USER")
    outra = int(_um(s, "SELECT id FROM users WHERE username='beatriz'")["id"])
    sem = _chegar(s, "5511900000001", "Mario Exemplo dos Santos", "oi", "wamid.aba-1")
    minha = _chegar(s, "5511900000002", "Cidade Exemplo", "oi", "wamid.aba-2")
    dela = _chegar(s, "5511900000003", "Lúcia Exemplo", "oi", "wamid.aba-3")
    resolvida = _chegar(s, "5511900000004", "Rafael Exemplo", "oi", "wamid.aba-4")
    _sql(s, "UPDATE wa_conversa SET responsavel_id=%s WHERE id=%s", (_eu(s), minha))
    _sql(s, "UPDATE wa_conversa SET responsavel_id=%s WHERE id=%s", (outra, dela))
    _resolver(s, resolvida)
    assert sem
    nomes, html = _nomes_da_aba(s, "")
    assert nomes == ["Mario Exemplo dos Santos"]
    assert re.search(r'data-wa-aba="sem"[^>]*aria-current="true"', html)
    assert [_conta(html, a) for a in ("sem", "minhas", "todas", "resolvidas")] == [1, 1, 3, 1]
    assert _nomes_da_aba(s, "minhas")[0] == ["Cidade Exemplo"]
    assert sorted(_nomes_da_aba(s, "todas")[0]) == sorted(
        ["Mario Exemplo dos Santos", "Cidade Exemplo", "Lúcia Exemplo"])
    assert _nomes_da_aba(s, "resolvidas")[0] == ["Rafael Exemplo"]
    # «Abertas» e «Na fila» saíram
    assert "Na fila" not in html and ">Abertas" not in html


def test_as_resolvidas_vem_da_mais_recente_e_as_antigas_contam_pelo_atualizado_em(s):
    velha = _chegar(s, "5511900000011", "Mario Exemplo dos Santos", "oi", "wamid.ord-1")
    nova = _chegar(s, "5511900000012", "Cidade Exemplo", "oi", "wamid.ord-2")
    antiga_sem_coluna = _chegar(s, "5511900000013", "Lúcia Exemplo", "oi", "wamid.ord-3")
    _sql(s, "UPDATE wa_conversa SET status='resolvida', resolvida_em=%s, atualizado_em=%s WHERE id=%s",
         (_dias_atras(5), _dias_atras(5), velha))
    _sql(s, "UPDATE wa_conversa SET status='resolvida', resolvida_em=%s, atualizado_em=%s WHERE id=%s",
         (_dias_atras(1), _dias_atras(1), nova))
    _sql(s, "UPDATE wa_conversa SET status='resolvida', resolvida_em=NULL, atualizado_em=%s WHERE id=%s",
         (_dias_atras(3), antiga_sem_coluna))
    assert _nomes_da_aba(s, "resolvidas")[0] == [
        "Cidade Exemplo", "Lúcia Exemplo", "Mario Exemplo dos Santos"]


def test_o_responsavel_vem_antes_do_setor_e_sem_responsavel_aparece(s):
    com = _chegar(s, "5511900000021", "Mario Exemplo dos Santos", "oi", "wamid.etq-1")
    _chegar(s, "5511900000022", "Cidade Exemplo", "oi", "wamid.etq-2")
    _sql(s, "UPDATE wa_conversa SET responsavel_id=%s, setor='NOTAS' WHERE id=%s", (_eu(s), com))
    html = s["c"].get("/whatsapp?aba=todas").get_data(as_text=True)
    cartoes = re.findall(r'<a class="wa-item.*?</a>', html, re.S)
    assert len(cartoes) == 2
    for cartao in cartoes:
        assert cartao.index('data-wa-etq="responsavel"') < cartao.index('data-wa-etq="setor"')
    com_resp = next(c for c in cartoes if "Mario Exemplo dos Santos" in c)
    assert "MARIO EXEMPLO DOS SANTOS" in com_resp and "Notas" in com_resp
    sem_resp = next(c for c in cartoes if "Cidade Exemplo" in c)
    assert "sem responsável" in sem_resp
    # as iniciais no círculo tingido da cor do setor
    assert "--cor-setor:#70701f" in com_resp and 'class="wa-avatar"' in com_resp


def test_resolver_grava_a_data_e_nao_apaga_mensagem(s):
    cid = _chegar(s, "5511900000031", "Mario Exemplo dos Santos", "um", "wamid.res-1")
    _chegar(s, "5511900000031", "Mario Exemplo dos Santos", "dois", "wamid.res-2")
    antes = int(_um(s, "SELECT count(*) AS n FROM wa_mensagem")["n"])
    _resolver(s, cid)
    linha = _um(s, "SELECT status, resolvida_em FROM wa_conversa WHERE id=%s", (cid,))
    assert linha["status"] == "resolvida" and linha["resolvida_em"]
    assert int(_um(s, "SELECT count(*) AS n FROM wa_mensagem")["n"]) == antes


def _pagina(s, cid, completo=False):
    return s["c"].get(f"/whatsapp/{cid}" + ("?historico=1" if completo else "")).get_data(as_text=True)


def _historico(s, cid, completo=False):
    """Só a área das mensagens: o último texto também aparece no resumo da
    lista, e o rascunho na caixa de escrever."""
    html = _pagina(s, cid, completo)
    return html[html.index('id="wa-mensagens"'):html.index('class="wa-escrever"')]


def test_a_resolvida_que_volta_pelo_cliente_retoma_com_o_historico_oculto(s):
    cid = _chegar(s, "5511900000041", "Mario Exemplo dos Santos", "pedido antigo", "wamid.volta-1")
    _sql(s, "UPDATE wa_conversa SET modo='pessoa' WHERE id=%s", (cid,))
    _resolver(s, cid)
    _chegar(s, "5511900000041", "Mario Exemplo dos Santos", "pedido novo", "wamid.volta-2")
    c = _um(s, "SELECT * FROM wa_conversa WHERE id=%s", (cid,))
    nova = _mensagens(s, cid)[-1]
    assert c["status"] != "resolvida" and c["resolvida_em"] is None
    assert int(c["atendimento_desde_id"]) == int(nova["id"])
    assert c["modo"] is None, "a resolvida que volta, volta para a IA"
    curta = _historico(s, cid)
    assert "pedido novo" in curta and "pedido antigo" not in curta
    assert "Ver histórico" in curta and "atendimento retomado em" in curta
    tudo = _historico(s, cid, completo=True)
    assert "pedido antigo" in tudo and "pedido novo" in tudo
    assert "— atendimento retomado em" in tudo and "Ocultar histórico" in tudo
    assert tudo.index("pedido antigo") < tudo.index("— atendimento retomado") < tudo.index("pedido novo")
    assert int(_um(s, "SELECT count(*) AS n FROM wa_mensagem WHERE conversa_id=%s",
                   (cid,))["n"]) == 2


def _resolvida_ha(s, wa_id, meta, dias, *, pela_coluna=True):
    cid = _chegar(s, wa_id, "Mario Exemplo dos Santos", "antes", meta)
    _sql(s, "UPDATE wa_conversa SET responsavel_id=%s, setor='RI' WHERE id=%s", (_eu(s), cid))
    _resolver(s, cid)
    if pela_coluna:
        _sql(s, "UPDATE wa_conversa SET resolvida_em=%s WHERE id=%s", (_dias_atras(dias), cid))
    else:
        _sql(s, "UPDATE wa_conversa SET resolvida_em=NULL, atualizado_em=%s WHERE id=%s",
             (_dias_atras(dias), cid))
    return cid


def _eventos(s, cid):
    with s["bd"].connect() as con:
        return [e["tipo"] for e in _FILA.eventos(con, cid)]


def test_resolvida_ha_6_dias_volta_com_o_mesmo_responsavel(s):
    cid = _resolvida_ha(s, "5511900000051", "wamid.r6-1", 6)
    _chegar(s, "5511900000051", "Mario Exemplo dos Santos", "voltei", "wamid.r6-2")
    assert _um(s, "SELECT responsavel_id FROM wa_conversa WHERE id=%s", (cid,))["responsavel_id"] == _eu(s)
    assert "Mario Exemplo dos Santos" in _nomes_da_aba(s, "minhas")[0]
    assert _FILA.EV_SEM_RESPONSAVEL_NA_VOLTA not in _eventos(s, cid)


def test_resolvida_ha_8_dias_volta_sem_responsavel_com_o_setor_e_o_evento(s):
    cid = _resolvida_ha(s, "5511900000061", "wamid.r8-1", 8)
    _chegar(s, "5511900000061", "Mario Exemplo dos Santos", "voltei", "wamid.r8-2")
    c = _um(s, "SELECT responsavel_id, setor FROM wa_conversa WHERE id=%s", (cid,))
    assert c["responsavel_id"] is None and c["setor"] == "RI"
    assert "Mario Exemplo dos Santos" in _nomes_da_aba(s, "")[0]
    assert _FILA.EV_SEM_RESPONSAVEL_NA_VOLTA in _eventos(s, cid)
    assert "resolvida havia mais de 7 dias" in _pagina(s, cid)


def test_a_resolvida_antiga_sem_a_coluna_conta_pelo_atualizado_em(s):
    cid = _resolvida_ha(s, "5511900000071", "wamid.ra-1", 8, pela_coluna=False)
    _chegar(s, "5511900000071", "Mario Exemplo dos Santos", "voltei", "wamid.ra-2")
    assert _um(s, "SELECT responsavel_id FROM wa_conversa WHERE id=%s", (cid,))["responsavel_id"] is None


def test_o_reativar_segue_a_mesma_regra_dos_7_dias(s):
    perto = _resolvida_ha(s, "5511900000081", "wamid.rr-1", 6)
    longe = _resolvida_ha(s, "5511900000082", "wamid.rr-2", 8)
    for cid in (perto, longe):
        r = s["c"].post(f"/whatsapp/{cid}/reativar", data={"csrf_token": _csrf(s["c"])})
        assert r.status_code == 302 and r.headers["Location"].endswith(f"/whatsapp/{cid}")
    assert _um(s, "SELECT responsavel_id FROM wa_conversa WHERE id=%s", (perto,))["responsavel_id"] == _eu(s)
    assert _um(s, "SELECT responsavel_id FROM wa_conversa WHERE id=%s", (longe,))["responsavel_id"] is None
    assert _FILA.EV_SEM_RESPONSAVEL_NA_VOLTA in _eventos(s, longe)


def test_reativar_abre_vazia_e_o_novas_nao_puxa_o_historico_de_volta(s):
    cid = _chegar(s, "5511900000091", "Mario Exemplo dos Santos", "antiga um", "wamid.re-1")
    _chegar(s, "5511900000091", "Mario Exemplo dos Santos", "antiga dois", "wamid.re-2")
    _resolver(s, cid)
    maior = max(int(m["id"]) for m in _mensagens(s, cid))
    assert s["c"].post(f"/whatsapp/{cid}/reativar",
                       data={"csrf_token": _csrf(s["c"])}).status_code == 302
    c = _um(s, "SELECT status, atendimento_desde_id FROM wa_conversa WHERE id=%s", (cid,))
    assert c["status"] != "resolvida" and int(c["atendimento_desde_id"]) == maior + 1
    tela = _historico(s, cid)
    assert "antiga um" not in tela and "antiga dois" not in tela
    assert "Ver histórico" in tela and f'data-ultimo="{maior}"' in tela
    # o /novas nunca devolve o atendimento anterior fora da vista do histórico
    for depois in (0, maior - 1, maior):
        assert s["c"].get(f"/whatsapp/{cid}/novas?depois={depois}").get_json()["html"] == ""
    # e a mensagem seguinte aparece, no /novas e na tela
    _chegar(s, "5511900000091", "Mario Exemplo dos Santos", "nova depois", "wamid.re-3")
    novas = s["c"].get(f"/whatsapp/{cid}/novas?depois={maior}").get_json()
    assert "nova depois" in novas["html"] and "antiga" not in novas["html"]
    assert "nova depois" in _historico(s, cid)
    # a vista do histórico continua trazendo tudo
    tudo = s["c"].get(f"/whatsapp/{cid}/novas?depois=0&historico=1").get_json()["html"]
    assert "antiga um" in tudo and "nova depois" in tudo


def test_conversa_sem_inicio_de_atendimento_mostra_tudo(s):
    cid = _chegar(s, "5511900000101", "Mario Exemplo dos Santos", "primeira", "wamid.st-1")
    _chegar(s, "5511900000101", "Mario Exemplo dos Santos", "segunda", "wamid.st-2")
    assert _um(s, "SELECT atendimento_desde_id FROM wa_conversa WHERE id=%s",
               (cid,))["atendimento_desde_id"] is None
    tela = _historico(s, cid)
    assert "primeira" in tela and "segunda" in tela and "Ver histórico" not in tela


def test_a_aba_resolvidas_mostra_as_100_mais_recentes_e_conta_todas(s):
    with s["bd"].transaction() as con:
        for n in range(103):
            _banco(con).escrever(
                "INSERT INTO wa_conversa (wa_id, nome, status, atualizado_em, resolvida_em, auto_ok) "
                "VALUES (%s, %s, 'resolvida', %s, %s, 0)",
                (f"55119{n:08d}", f"Cidade Exemplo {n:03d}", _dias_atras(1),
                 (datetime.now() - timedelta(minutes=n)).replace(microsecond=0).isoformat()))
    nomes, html = _nomes_da_aba(s, "resolvidas")
    assert len(nomes) == 100 and nomes[0] == "Cidade Exemplo 000"
    assert "Cidade Exemplo 102" not in nomes
    assert _conta(html, "resolvidas") == 103
    assert "mostrando as 100 mais recentes" in html
    with s["bd"].connect() as con:
        contagens = _FILA.contar_por_aba(con, agora=s["bd"].now(), usuario_id=_eu(s))
    assert contagens == {"sem": 0, "minhas": 0, "todas": 0, "resolvidas": 103}
    assert "mostrando as" not in s["c"].get("/whatsapp?aba=todas").get_data(as_text=True)


def test_o_botao_de_atualizar_so_aparece_com_a_busca_automatica_desligada(s):
    html = s["c"].get("/whatsapp").get_data(as_text=True)
    assert "data-wa-atualizar" in html
    assert "A busca automática está desligada: clique para buscar agora" in html
    import automacao as AU
    with s["bd"].transaction() as con:
        AU.semear(con)
        _banco(con).escrever("UPDATE au_processos SET ativo=1 WHERE codigo='WHATSAPP_CAIXA_POSTAL'")
    assert "data-wa-atualizar" not in s["c"].get("/whatsapp").get_data(as_text=True)


def test_o_auditor_ve_o_historico_e_nao_resolve_nem_reativa(s):
    cid = _chegar(s, "5511900000111", "Mario Exemplo dos Santos", "antes", "wamid.au-1")
    _resolver(s, cid)
    _chegar(s, "5511900000111", "Mario Exemplo dos Santos", "depois", "wamid.au-2")
    s["bd"].create_user("fiscal", "Auditor Exemplo", SENHA, "AUDITOR")
    fiscal = _logar(s["app"], "fiscal")
    curta = fiscal.get(f"/whatsapp/{cid}")
    assert curta.status_code == 200 and "Ver histórico" in curta.get_data(as_text=True)
    tudo = fiscal.get(f"/whatsapp/{cid}?historico=1")
    assert tudo.status_code == 200 and "antes" in tudo.get_data(as_text=True)
    csrf = _token(curta.get_data(as_text=True))
    assert fiscal.post(f"/whatsapp/{cid}/resolver", data={"csrf_token": csrf}).status_code == 403
    _resolver(s, cid)
    assert fiscal.post(f"/whatsapp/{cid}/reativar", data={"csrf_token": csrf}).status_code == 403
    assert _um(s, "SELECT status FROM wa_conversa WHERE id=%s", (cid,))["status"] == "resolvida"


# -------------------------------------------------- revisão do #73 (27/10/2026)


def _janelinha(html):
    ini = html.index('<div class="wa-menu" id="wa-detalhes"')
    return html[ini:html.index('id="wa-mensagens"')]


def test_a_janelinha_abre_pela_seta_e_tem_so_os_campos_pedidos(s):
    """Segunda revisão do #73: a seta no centro do topo abre uma janelinha com
    Setor, Responsável, «Usa IA» e «OK» (que nasce desligado), mais os dois
    recolhidos. O nome deixou de ser botão."""
    cid = _chegar(s, "5511900000121", "Mario Exemplo dos Santos", "oi", "wamid.menu-1")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    # 06/12/2026: a tela virou a de um aplicativo de mensagem, e o botão («⋮») foi para
    # o canto do cabeçalho; a janelinha segue abrindo por cima das mensagens.
    seta = re.search(r'<button type="button" class="[^"]*\bwa-abrir-detalhes\b[^"]*" data-wa-detalhes[^>]*>', html)
    assert seta and 'aria-label="detalhes da conversa"' in seta.group(0)
    assert 'aria-expanded="false"' in seta.group(0)
    cabecalho = html.index('<header class="wa-cabecalho">')
    assert cabecalho < seta.start() < html.index("</header>", cabecalho)
    assert '<strong class="wa-nome">' in html and "data-wa-detalhes-nome" not in html
    janela = _janelinha(html)
    assert f'action="/whatsapp/{cid}/detalhes"' in janela
    assert 'name="setor"' in janela and 'name="responsavel_id"' in janela
    assert 'type="checkbox" name="usa_ia"' in janela
    assert re.search(r"<option value=\"\">ninguém \(sem responsável\)</option>", janela)
    ok = re.search(r"<button[^>]*data-wa-detalhes-ok[^>]*>OK</button>", janela)
    assert ok and "disabled" in ok.group(0)
    for bloco in ("ia", "historico"):
        tag = re.search(r'<details class="wa-menu-mais" data-wa-bloco="%s"[^>]*>' % bloco, janela)
        assert tag and " open" not in tag.group(0), bloco
    assert re.search(r"Histórico da conversa <span class=\"wa-conta\">\d+</span>", janela)
    # o que saiu: nota, Assumir, Transferir e as etiquetas
    for fora in ('name="nota"', ">Assumir<", ">Transferir<", 'name="etiqueta"', "/etiqueta\"",
                 "data-wa-bloco=\"etiquetas\""):
        assert fora not in janela, fora
    assert "o atendente com IA está desligado" in janela      # a IA nasce desligada
    # o «assumir» continua no cabeçalho
    assert f'action="/whatsapp/{cid}/assumir"' in html


def _postar_detalhes(s, cid, **campos):
    dados = {"csrf_token": _csrf(s["c"], f"/whatsapp/{cid}")}
    dados.update({k: v for k, v in campos.items() if v is not None})
    return s["c"].post(f"/whatsapp/{cid}/detalhes", data=dados)


def _auditorias(s, cid):
    return int(_um(s, "SELECT count(*) AS n FROM audit_logs WHERE entity_id=%s "
                      "AND entity_type='wa_conversa' AND action IN "
                      "('wa_transferir','wa_passar','wa_devolver')", (cid,))["n"])


def test_o_ok_so_o_setor_transfere_sem_nota(s):
    cid = _chegar(s, "5511900000131", "Mario Exemplo dos Santos", "oi", "wamid.ok-1")
    r = _postar_detalhes(s, cid, setor="NOTAS", responsavel_id="", usa_ia="1")
    assert r.status_code == 302 and r.headers["Location"].endswith(f"/whatsapp/{cid}")
    c = _um(s, "SELECT setor, modo FROM wa_conversa WHERE id=%s", (cid,))
    assert c["setor"] == "NOTAS" and (c["modo"] or "ia") == "ia"
    with s["bd"].connect() as con:
        ev = [e for e in _FILA.eventos(con, cid) if e["tipo"] == _FILA.EV_TRANSFERENCIA]
    assert len(ev) == 1 and ev[0]["para_setor"] == "NOTAS" and not ev[0]["nota"]
    assert _auditorias(s, cid) == 1


def test_o_ok_so_a_caixa_passa_para_pessoa_e_devolve_a_ia(s):
    cid = _chegar(s, "5511900000141", "Mario Exemplo dos Santos", "oi", "wamid.ok-2")
    _postar_detalhes(s, cid, setor="ATENDIMENTO", responsavel_id="", usa_ia=None)
    assert _um(s, "SELECT modo FROM wa_conversa WHERE id=%s", (cid,))["modo"] == "pessoa"
    _postar_detalhes(s, cid, setor="ATENDIMENTO", responsavel_id="", usa_ia="1")
    assert _um(s, "SELECT modo FROM wa_conversa WHERE id=%s", (cid,))["modo"] == "ia"
    tipos = _eventos(s, cid)
    assert _FILA.EV_PASSAGEM in tipos and _FILA.EV_DEVOLUCAO in tipos
    assert _FILA.EV_TRANSFERENCIA not in tipos


def test_o_ok_sem_mudanca_nao_grava_nada(s):
    cid = _chegar(s, "5511900000151", "Mario Exemplo dos Santos", "oi", "wamid.ok-3")
    antes = _eventos(s, cid)
    r = _postar_detalhes(s, cid, setor="ATENDIMENTO", responsavel_id="", usa_ia="1")
    assert r.status_code == 302
    assert _eventos(s, cid) == antes and _auditorias(s, cid) == 0


def test_o_auditor_nao_aplica_os_detalhes(s):
    cid = _chegar(s, "5511900000161", "Mario Exemplo dos Santos", "oi", "wamid.ok-4")
    s["bd"].create_user("fiscal", "Auditor Exemplo", SENHA, "AUDITOR")
    fiscal = _logar(s["app"], "fiscal")
    tela = fiscal.get(f"/whatsapp/{cid}").get_data(as_text=True)
    r = fiscal.post(f"/whatsapp/{cid}/detalhes",
                    data={"csrf_token": _token(tela), "setor": "NOTAS", "usa_ia": "1"})
    assert r.status_code == 403
    assert _um(s, "SELECT setor FROM wa_conversa WHERE id=%s", (cid,))["setor"] != "NOTAS"


def test_as_etiquetas_sairam_da_tela_e_nao_nascem_mais(s):
    cid = _chegar(s, "5511900000171", "Mario Exemplo dos Santos",
                  "tenho um protesto para pagar", "wamid.etq-fim-1")
    # nenhuma linha nova em wa_etiqueta, e o assunto do rascunho continua gravado
    assert int(_um(s, "SELECT count(*) AS n FROM wa_etiqueta WHERE conversa_id=%s",
                   (cid,))["n"]) == 0
    assert _um(s, "SELECT etiqueta FROM wa_conversa WHERE id=%s", (cid,))["etiqueta"]
    # uma posta à mão (pela rota antiga, que ficou) não aparece na tela
    s["c"].post(f"/whatsapp/{cid}/etiqueta",
                data={"csrf_token": _csrf(s["c"]), "etiqueta": "urgente_hoje"})
    html = s["c"].get(f"/whatsapp/{cid}?aba=todas").get_data(as_text=True)
    lista = html[html.index("data-wa-lista"):html.index('aria-label="Conversa"')]
    campos = html[html.index("data-wa-detalhes-form"):html.index('class="wa-menu-mais"')]
    assert "urgente_hoje" not in lista and "urgente_hoje" not in campos
    # (o histórico da conversa ainda registra quem a pôs: é o que aconteceu)
    assert 'name="etiqueta"' not in html, "o filtro «etiqueta» saiu"


def test_a_palavra_define_o_setor_da_conversa_nova(s):
    cid = _chegar(s, "5511900000181", "Mario Exemplo dos Santos",
                  "quero fazer uma escritura", "wamid.sp-1")
    assert _um(s, "SELECT setor FROM wa_conversa WHERE id=%s", (cid,))["setor"] == "NOTAS"
    with s["bd"].connect() as con:
        ev = [e for e in _FILA.eventos(con, cid) if e["tipo"] == _FILA.EV_SETOR_PELO_ASSUNTO]
    assert len(ev) == 1 and "escritura" in ev[0]["nota"] and ev[0]["para_setor"] == "NOTAS"


def test_dois_setores_ou_so_certidao_nao_escolhem_setor(s):
    dois = _chegar(s, "5511900000191", "Mario Exemplo dos Santos",
                   "a escritura do imóvel da matrícula", "wamid.sp-2")
    certidao = _chegar(s, "5511900000192", "Cidade Exemplo", "preciso de uma certidão",
                       "wamid.sp-3")
    for cid in (dois, certidao):
        assert not _um(s, "SELECT setor FROM wa_conversa WHERE id=%s", (cid,))["setor"]
        assert _FILA.EV_SETOR_PELO_ASSUNTO not in _eventos(s, cid)


def test_a_palavra_nao_muda_o_setor_escolhido(s):
    cid = _chegar(s, "5511900000201", "Mario Exemplo dos Santos", "bom dia", "wamid.sp-4")
    _postar_detalhes(s, cid, setor="RI", responsavel_id="", usa_ia="1")
    _chegar(s, "5511900000201", "Mario Exemplo dos Santos", "e o protesto?", "wamid.sp-5")
    assert _um(s, "SELECT setor FROM wa_conversa WHERE id=%s", (cid,))["setor"] == "RI"
    assert _FILA.EV_SETOR_PELO_ASSUNTO not in _eventos(s, cid)


def test_na_retomada_a_palavra_da_mensagem_nova_vale(s):
    """Acréscimo do oficial (27/10/2026): a resolvida que volta abre outro atendimento, e o
    setor da mensagem nova vale mesmo que a conversa tivesse outro."""
    cid = _chegar(s, "5511900000211", "Mario Exemplo dos Santos", "tenho um protesto",
                  "wamid.sp-6")
    assert _um(s, "SELECT setor FROM wa_conversa WHERE id=%s", (cid,))["setor"] == "PROTESTO"
    _resolver(s, cid)
    _chegar(s, "5511900000211", "Mario Exemplo dos Santos", "quero fazer uma escritura",
            "wamid.sp-7")
    assert _um(s, "SELECT setor FROM wa_conversa WHERE id=%s", (cid,))["setor"] == "NOTAS"
    with s["bd"].connect() as con:
        ev = [e for e in _FILA.eventos(con, cid) if e["tipo"] == _FILA.EV_SETOR_PELO_ASSUNTO]
    assert (ev[-1]["de_setor"], ev[-1]["para_setor"]) == ("PROTESTO", "NOTAS")
    assert "Protesto → Notas" in ev[-1]["nota"]


def test_as_quatro_abas_cabem_com_o_nome_inteiro_no_title(s):
    html = s["c"].get("/whatsapp").get_data(as_text=True)
    assert re.search(r'data-wa-aba="sem"[^>]*title="Sem responsável"', html, re.S)
    assert ">Sem resp. <span" in html
    css = (RAIZ / "static" / "app.css").read_text(encoding="utf-8")
    # medido com a Segoe UI semibold: as quatro, com 3 dígitos, somam ~306 px
    # numa trilha de 312 px (340 menos borda, margem e trilha)
    assert ".wa-aba .wa-conta{" in css and "font-size:11px" in css


def test_a_caixa_de_marcacao_do_filtro_tem_tamanho_natural_e_alinhada():
    css = (RAIZ / "static" / "app.css").read_text(encoding="utf-8")
    regra = re.search(r"\.wa-chat input\[type=checkbox\]\{([^}]*)\}", css).group(1)
    assert "width:16px" in regra and "min-height:0" in regra and "padding:0" in regra
    rotulo = re.search(r"\.wa-chat label\.check\{([^}]*)\}", css).group(1)
    assert "display:flex" in rotulo and "align-items:center" in rotulo and "gap:" in rotulo


# ===================================================================
# A SUGESTÃO NÃO É TEXTO ESCRITO (30/10/2026)
# ===================================================================


def _colunas(s, cid):
    return _um(s, "SELECT rascunho, sugestao FROM wa_conversa WHERE id=%s", (cid,))


def _caixa(html):
    return re.search(r"<textarea[^>]*data-wa-caixa[^>]*>([^<]*)</textarea>", html)


def test_mensagem_nova_grava_a_sugestao_e_nao_toca_no_rascunho(s):
    cid = _entrar(s, texto="qual o horario?", meta_id="wamid.sug-1")
    assert _colunas(s, cid)["sugestao"] and not _colunas(s, cid)["rascunho"]
    with s["bd"].transaction() as con:
        WA.salvar_rascunho(con, cid, "Escrito por uma pessoa.")
    _mais_uma(s, "e o endereco?", "wamid.sug-2")
    assert _colunas(s, cid)["rascunho"] == "Escrito por uma pessoa."


def test_a_caixa_nasce_vazia_e_a_sugestao_vai_no_atributo_proprio(s):
    cid = _entrar(s, texto="qual o horario?", meta_id="wamid.sug-tela")
    with s["bd"].transaction() as con:
        _banco(con).escrever("UPDATE wa_conversa SET sugestao='Abrimos cedo.' WHERE id=%s", (cid,))
    caixa = _caixa(s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True))
    assert caixa.group(1) == ""
    assert 'data-wa-sugestao="Abrimos cedo."' in caixa.group(0)
    assert 'placeholder="Abrimos cedo."' in caixa.group(0)
    assert 'autocomplete="off"' in caixa.group(0)
    js = (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")
    assert 'evento.key !== "Tab"' in js and "evento.shiftKey" in js


def test_a_sugestao_so_aparece_com_a_ultima_mensagem_do_cliente(s):
    cid = _entrar(s, texto="qual o horario?", meta_id="wamid.sug-ultima")
    with s["bd"].transaction() as con:
        WA.gravar_saida(con, cid, "Fora do horário.", "wamid.sug-av", autor="aviso", tipo="aviso")
    novas = s["c"].get(f"/whatsapp/{cid}/novas?depois=0").get_json()
    assert novas["sugestao"], "o aviso automático não é resposta"
    with s["bd"].transaction() as con:
        _banco(con).escrever("UPDATE wa_conversa SET sugestao='Sobrou.' WHERE id=%s", (cid,))
        WA.gravar_saida(con, cid, "O modelo.", "wamid.sug-mod", autor="MARIO", tipo="modelo")
    assert s["c"].get(f"/whatsapp/{cid}/novas?depois=0").get_json()["sugestao"] == ""


@pytest.mark.parametrize("autor", ["MARIO EXEMPLO DOS SANTOS", "ia"])
def test_a_resposta_de_pessoa_ou_da_ia_limpa_as_duas_colunas(s, autor):
    cid = _entrar(s, meta_id="wamid.sug-limpa")
    with s["bd"].transaction() as con:
        WA.salvar_rascunho(con, cid, "Guardado.")
    _saida(s, cid, "Respondido.", autor, "wamid.sug-limpa-out")
    assert not _colunas(s, cid)["sugestao"] and not _colunas(s, cid)["rascunho"]


@pytest.mark.parametrize("tipo", ["aviso", "modelo"])
def test_o_aviso_e_o_modelo_nao_limpam(s, tipo):
    cid = _entrar(s, meta_id=f"wamid.sug-{tipo}")
    with s["bd"].transaction() as con:
        WA.salvar_rascunho(con, cid, "Guardado.")
        WA.gravar_saida(con, cid, "Automático.", f"wamid.sug-{tipo}-out", autor="x", tipo=tipo)
    assert _colunas(s, cid)["sugestao"] and _colunas(s, cid)["rascunho"] == "Guardado."


def test_a_passagem_das_linhas_antigas_roda_uma_vez_so(s):
    def _de(wa_id, meta_id):
        s["c"].post("/whatsapp/webhook", data=json.dumps(_payload("oi", meta_id, wa_id)),
                    content_type="application/json", headers={"X-Wa-Test": "1"})
        return int(_um(s, "SELECT id FROM wa_conversa WHERE wa_id=%s", (wa_id,))["id"])
    enviado = _de("5599900000001", "wamid.ant-1")
    antigo = _de("5599900000002", "wamid.ant-2")
    _saida(s, enviado, "Já foi enviado.", "MARIO", "wamid.ant-1-out")
    with s["bd"].transaction() as con:
        bd = _banco(con)
        bd.escrever("UPDATE wa_conversa SET rascunho=' Já foi enviado. ' WHERE id=%s", (enviado,))
        bd.escrever("UPDATE wa_conversa SET rascunho='Texto antigo.' WHERE id=%s", (antigo,))
        bd.escrever("ALTER TABLE wa_conversa DROP COLUMN sugestao")
        SCH.init_wa_schema(con)
    assert not _colunas(s, enviado)["rascunho"] and not _colunas(s, enviado)["sugestao"]
    assert not _colunas(s, antigo)["rascunho"]
    assert _colunas(s, antigo)["sugestao"] == "Texto antigo."
    # rodar de novo não muda nada, nem o que uma pessoa guardou depois
    with s["bd"].transaction() as con:
        WA.salvar_rascunho(con, antigo, "Agora é de uma pessoa.")
        SCH.init_wa_schema(con)
    assert _colunas(s, antigo)["rascunho"] == "Agora é de uma pessoa."
    assert _colunas(s, antigo)["sugestao"] == "Texto antigo."


def test_o_novas_traz_a_sugestao_e_o_script_sai_como_texto(s):
    cid = _entrar(s, texto="qual o horario?", meta_id="wamid.sug-xss")
    with s["bd"].transaction() as con:
        _banco(con).escrever("UPDATE wa_conversa SET sugestao=%s WHERE id=%s", (SCRIPT, cid))
    assert s["c"].get(f"/whatsapp/{cid}/novas?depois=0").get_json()["sugestao"] == SCRIPT
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    assert SCRIPT not in html and ESCAPADO in html
    js = (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")
    assert "texto.placeholder = sugestaoDaCaixa()" in js
    assert "innerHTML = sugest" not in js


# ===================================================================
# O BALÃO SOBE NA HORA (30/10/2026)
# ===================================================================

JSON_ACCEPT = {"Accept": "application/json"}
TOKEN = "11111111-2222-4333-8444-555555555555"


def _enviar_json(s, cid, monkeypatch, postar, token=TOKEN, texto="A certidão já saiu."):
    monkeypatch.setattr(WA, "postar_envio", postar)
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    return s["c"].post(f"/whatsapp/{cid}/enviar", headers=JSON_ACCEPT,
                       data={"csrf_token": csrf, "rascunho": texto, "envio_token": token})


def test_com_accept_json_devolve_o_id_e_o_token_e_posta_fora_da_transacao(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-1")
    aberta = _transacao_vigiada(s, monkeypatch)
    postados = []

    def postar(pedido):
        postados.append(bool(aberta))
        return "wamid.j-1-out"
    r = _enviar_json(s, cid, monkeypatch, postar)
    assert r.status_code == 200 and r.headers["Content-Type"].startswith("application/json")
    d = r.get_json()
    saida = _saidas(s, cid)[0]
    assert d["ok"] and d["id"] == saida["id"] and d["token"] == TOKEN
    assert saida["envio_token"] == TOKEN and postados == [False]
    novas = s["c"].get(f"/whatsapp/{cid}/novas?depois=0").get_json()
    assert f'data-wa-token="{TOKEN}"' in novas["html"]
    assert [e["token"] for e in novas["entregas"]] == [TOKEN]


def test_o_mesmo_token_duas_vezes_posta_uma_vez_e_grava_uma_saida(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-2")
    postados = []

    def postar(pedido):
        postados.append(1)
        return "wamid.j-2-out"
    um = _enviar_json(s, cid, monkeypatch, postar).get_json()
    dois = _enviar_json(s, cid, monkeypatch, postar).get_json()
    assert len(postados) == 1 and len(_saidas(s, cid)) == 1
    assert um["id"] == dois["id"] and dois["ok"]


def test_o_token_em_curso_nao_posta_em_dobro(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-curso")
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    respostas = []

    def postar(pedido):
        # o «tentar de novo» chega com o primeiro POST ainda falando com a Graph
        outro = s["app"].test_client()
        with outro.session_transaction() as novo, s["c"].session_transaction() as antigo:
            novo.update(antigo)
        respostas.append(outro.post(f"/whatsapp/{cid}/enviar", headers=JSON_ACCEPT, data={
            "csrf_token": csrf, "rascunho": "Texto.", "envio_token": TOKEN}))
        return "wamid.j-curso-out"
    assert _enviar_json(s, cid, monkeypatch, postar, texto="Texto.").get_json()["ok"]
    assert respostas[0].status_code == 409 and respostas[0].get_json()["em_curso"]
    assert len(_saidas(s, cid)) == 1


def test_a_falha_da_meta_vem_em_json_sem_saida_e_com_a_frase_pronta(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-3")

    def recusa(pedido):
        raise WA.EnvioErro("A Graph recusou (400, código 131047): Re-engagement message")
    r = _enviar_json(s, cid, monkeypatch, recusa)
    d = r.get_json()
    assert r.status_code == 422 and d["ok"] is False
    assert d["motivo"] == WA.MOTIVO_DA_ENTREGA["131047"] and "131047" in d["erro"]
    assert not _saidas(s, cid)


def test_sem_o_accept_a_rota_continua_redirecionando(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-4")
    monkeypatch.setattr(WA, "postar_envio", lambda pedido: "wamid.j-4-out")
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    r = s["c"].post(f"/whatsapp/{cid}/enviar", data={"csrf_token": csrf, "rascunho": "Oi."})
    assert r.status_code == 302 and f"/whatsapp/{cid}" in r.headers["Location"]
    assert "Mensagem enviada no WhatsApp" in s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)


def test_o_auditor_recebe_403_tambem_no_caminho_json(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-5")
    s["bd"].create_user("fiscal", "Auditor Exemplo", SENHA, "AUDITOR")
    fiscal = _logar(s["app"], "fiscal")
    tela = fiscal.get(f"/whatsapp/{cid}").get_data(as_text=True)
    monkeypatch.setattr(WA, "postar_envio", lambda pedido: pytest.fail("o AUDITOR chegou à rede"))
    r = fiscal.post(f"/whatsapp/{cid}/enviar", headers=JSON_ACCEPT, data={
        "csrf_token": _token(tela), "rascunho": "não pode", "envio_token": TOKEN})
    assert r.status_code == 403 and not _saidas(s, cid)


def test_a_caixa_vazia_e_recusada_em_json_e_a_sugestao_nao_sai(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, texto="qual o horario?", meta_id="wamid.j-vazia")
    r = _enviar_json(s, cid, monkeypatch, lambda pedido: pytest.fail("a caixa vazia postou"),
                     texto="   ")
    assert r.status_code == 400 and r.get_json()["ok"] is False and not _saidas(s, cid)


@pytest.mark.parametrize("token", ["", "x" * 65, "abc def", "abc_def", "<script>", "abc/../d",
                                   "çãõ"])
def test_o_envio_token_invalido_e_recusado_em_json_sem_postar(s, monkeypatch, token):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-token")
    r = _enviar_json(s, cid, monkeypatch, lambda pedido: pytest.fail("o token inválido postou"),
                     token=token)
    assert r.status_code == 400 and r.get_json()["ok"] is False
    assert not _saidas(s, cid)


def test_o_envio_token_de_64_caracteres_e_aceito(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.j-64")
    r = _enviar_json(s, cid, monkeypatch, lambda pedido: "wamid.j-64-out", token="a-1" * 21 + "b")
    assert r.get_json()["ok"]


def test_o_js_monta_o_balao_com_textcontent_e_tem_a_fila(s):
    js = (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")
    assert "filaDeEnvio" in js and "keepalive: true" in js and "beforeunload" in js
    assert 'querySelector("[data-wa-prov-texto]").textContent = item.texto' in js
    # o único innerHTML é o do parcial que o servidor já escapou
    assert js.count("innerHTML") == 1 and "molde.innerHTML = html" in js
    assert "crypto.randomUUID" in js and "getRandomValues" in js
    cid = _entrar(s, meta_id="wamid.j-molde")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    assert "<template data-wa-molde-balao>" in html
    assert "tentar de novo" in html and "descartar" in html


def test_o_texto_guardado_tem_o_usuario_na_chave_e_o_de_outro_e_descartado(s):
    cid = _entrar(s, meta_id="wamid.j-sessao")
    usuario = _um(s, "SELECT id FROM users WHERE username='tabeliao'")["id"]
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    assert f'data-wa-usuario="{usuario}"' in html and f'data-wa-conversa="{cid}"' in html
    assert f'data-wa-usuario="{usuario}"' in s["c"].get("/whatsapp").get_data(as_text=True)
    js = (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")
    assert ('PREFIXO_DA_CAIXA + usuarioDaTela + "-" + '
            'formulario.getAttribute("data-wa-conversa")') in js
    # a chave de outro usuário é apagada antes de qualquer leitura
    limpeza = js.index("guardadas.removeItem(chave)")
    assert 'chave.indexOf(PREFIXO_DA_CAIXA + usuarioDaTela + "-") !== 0' in js
    assert limpeza < js.index("guardadas.getItem(chaveDaCaixa())")


# ===================================================================
# REVISÃO DO #141 (30/10/2026): a fila guardada, o «tentar de novo» e a etiqueta do TAB
# ===================================================================


def _js():
    return (RAIZ / "static" / "whatsapp_chat.js").read_text(encoding="utf-8")


def _corpo_da_funcao(js, nome):
    inicio = js.index(f"function {nome}(")
    fim = js.index("\n  }\n", inicio)
    return js[inicio:fim]


def test_a_fila_e_guardada_com_token_texto_e_motivo_e_nao_ha_innerhtml():
    js = _js()
    gravar = _corpo_da_funcao(js, "gravarGuardado")
    for campo in ("token: item.token", "texto: item.texto", "motivo: item.motivo",
                  "chaveDaCaixa()", "JSON.stringify"):
        assert campo in gravar, campo
    assert js.count("innerHTML") == 1 and "molde.innerHTML = html" in js
    # a cada mudança da fila, e não só ao sair
    for funcao in ("tirarDaFila", "falhar", "enfileirar"):
        assert "guardarFila()" in _corpo_da_funcao(js, funcao), funcao


def test_a_restauracao_nao_reenvia_e_descarta_o_que_ja_saiu():
    js = _js()
    restaurar = _corpo_da_funcao(js, "restaurarDaFila")
    assert 'estado: "falhou"' in restaurar and "balaoDoServidor(salvo.token)" in restaurar
    assert "postarOProximo" not in restaurar and "fetch" not in restaurar
    recuperar = _corpo_da_funcao(js, "recuperarACaixa")
    assert "dados.fila.forEach(restaurarDaFila)" in recuperar
    assert "postarOProximo" not in recuperar
    assert "balaoDoServidor(e.token)" in _corpo_da_funcao(js, "conferirTokens")


def test_a_sessao_vencida_guarda_na_caixa_so_o_que_estava_na_caixa():
    guardar = _corpo_da_funcao(_js(), "guardarACaixa")
    assert "filaDeEnvio" not in guardar and "texto.value =" not in guardar


def test_o_aviso_do_navegador_nao_vale_para_a_saida_interna():
    js = _js()
    assert "filaDeEnvio.length && !parado && !saidaInterna" in js
    assert 'closest("a[href]")' in js and "marcarSaidaInterna" in js


@pytest.mark.parametrize("codigo, definitivo, reabrir", [
    (131047, True, True), (131026, True, False), (131016, False, False)])
def test_a_recusa_diz_se_repetir_adianta(s, monkeypatch, codigo, definitivo, reabrir):
    _com_token(s)
    cid = _entrar(s, meta_id=f"wamid.d-{codigo}")

    def recusa(pedido):
        raise WA.EnvioErro(f"A Graph recusou (400, código {codigo}): falso")
    d = _enviar_json(s, cid, monkeypatch, recusa).get_json()
    assert d["ok"] is False and d["definitivo"] is definitivo and d["reabrir"] is reabrir


@pytest.mark.parametrize("erro", ["A Graph recusou (503). Fora do ar",
                                  "Nao consegui falar com a Graph: tempo. Nada foi enviado."])
def test_a_falha_passageira_continua_com_tentar_de_novo(s, monkeypatch, erro):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.d-pass")

    def recusa(pedido):
        raise WA.EnvioErro(erro)
    assert _enviar_json(s, cid, monkeypatch, recusa).get_json()["definitivo"] is False


def test_o_tentar_de_novo_posta_de_novo_com_a_recusa_rapida(s, monkeypatch):
    """A causa do «não faz nada»: o clique posta, e a recusa volta em milissegundos."""
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.d-repete")
    postados = []

    def recusa(pedido):
        postados.append(1)
        raise WA.EnvioErro("A Graph recusou (503). Fora do ar")
    _enviar_json(s, cid, monkeypatch, recusa)
    _enviar_json(s, cid, monkeypatch, recusa)
    assert len(postados) == 2 and not _saidas(s, cid)
    js = _js()
    assert "RELOGIO_MINIMO_MS = 1000" in js and "tentou às" in js
    assert 'querySelector("[data-wa-tentar]").hidden = item.definitivo' in js


def test_a_etiqueta_do_tab_fica_na_caixa_e_faz_o_mesmo_que_o_tab(s):
    cid = _entrar(s, texto="qual o horario?", meta_id="wamid.d-etiqueta")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    campo = re.search(r'<div class="wa-caixa-campo">.*?</div>', html, re.S).group(0)
    assert "<textarea" in campo and "usar sugestão" in campo
    assert re.search(r'<button type="button"[^>]*data-wa-sugestao-aviso[^>]*hidden', campo)
    assert "TAB para usar" not in html
    js = _js()
    assert 'avisoDaSugestao.addEventListener("click", aceitarSugestao)' in js
    assert "aceitarSugestao();" in js and "innerHTML" not in _corpo_da_funcao(js, "aceitarSugestao")
    css = (RAIZ / "static" / "app.css").read_text(encoding="utf-8")
    # 06/12/2026: a caixa tem uma linha; com a etiqueta à vista, o texto em cinza
    # deixa espaço à direita para ela, em vez de embaixo.
    assert ".wa-caixa-campo{position:relative" in css
    assert ".wa-caixa-campo:has(.wa-sugestao-aviso:not([hidden])) textarea{padding-right:" in css


def test_o_caminho_do_modelo_vem_no_molde_do_balao(s):
    cid = _entrar(s, meta_id="wamid.d-molde")
    html = s["c"].get(f"/whatsapp/{cid}").get_data(as_text=True)
    molde = html[html.index("<template data-wa-molde-balao>"):html.index("</template>")]
    assert "data-wa-reabrir" in molde and "modelo de retomar" in molde
