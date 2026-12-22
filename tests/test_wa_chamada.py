"""O cartório não diz «não sei», e o que falta é buscado no escrevente (22/12/2026).

O titular: «nao podemos mais ter respostas imprecisas (…) Ele deve entrar em contato
com os esccreventes com chamadas bem chamativas para receber a informacao que falta».

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import wa_balcao as WA  # noqa: E402
import wa_chamada as CHAMADA  # noqa: E402
import wa_escrevente as WE  # noqa: E402
import wa_fila as FILA  # noqa: E402
import wa_pedido as PEDIDO  # noqa: E402
from test_wa_atendente import (AGORA, SENHA, Graph, _entrada, _entrar, _rodar,  # noqa: E402,F401
                               _sem_rede, casa)
from test_wa_escrevente_conversa import Roteiro, _ligar, _pedir, _textos  # noqa: E402
from test_wa_pedido_aviso import _gente, _pedido  # noqa: E402

DAI_A_POUCO = "2026-10-26T10:02:00"
BEM_DEPOIS = "2026-10-26T10:20:00"


def _chamadas(db, agora=DAI_A_POUCO):
    with db.connect() as con:
        return CHAMADA.pendentes(con, agora=agora)


def _responder(db, cid, texto="Pode ser a cópia simples.", quando="2026-10-26T10:03:00"):
    with db.transaction() as con:
        WA.gravar_saida(con, cid, texto, "wamid.esc", autor="BEATRIZ EXEMPLO", agora=quando)
        FILA.escrevente_entrou(con, cid, por="BEATRIZ EXEMPLO", quando=quando)


@pytest.mark.parametrize("frase", [
    "Sobre isso não quero te dizer errado.",
    "Não sei dizer se ela serve.",
    "Não tenho essa informação aqui.",
    "Não consigo confirmar se o cartório está aberto hoje.",
    "Desculpa, me perdi aqui.",
])
def test_a_conferencia_nao_deixa_o_cartorio_dizer_que_nao_sabe(frase):
    assert "não sabe" in WE.conferir(frase, frase)


@pytest.mark.parametrize("frase", [
    "Vou confirmar com o escrevente e já te respondo por aqui.",
    "Não consigo prometer o dia da entrega.",
    "Não precisa do original: a cópia basta.",
])
def test_a_conferencia_deixa_passar_o_que_nao_e_ignorancia(frase):
    assert WE.conferir(frase, frase) == ""


def test_perfil_de_empresa_nao_vira_nome_de_gente():
    assert WE.nome_de_tratamento("Cartório do Exemplo") == ""
    assert WE.nome_de_tratamento("Conta") == ""
    assert WE.nome_de_tratamento("maria exemplo") == "Maria"


def test_a_ia_que_insiste_em_nao_saber_chama_o_escrevente(casa):
    db = casa["db"]
    gente = _gente(db)
    _ligar(db)
    cid = _entrada(db, "serve a cópia simples do documento?", meta_id="wamid.ns1")
    graph = Graph()
    _rodar(db, casa["pasta"], conversar=Roteiro("Não sei dizer se ela serve."),
           http_post=graph)
    assert _textos(graph) == [WE.RESPOSTA_SEM_TEXTO]
    assert _pedido(db, cid)["situacao"] == PEDIDO.ABERTO
    (chamada,) = _chamadas(db)
    assert chamada["conversa_id"] == cid and chamada["dono"]
    assert "cópia simples" in " ".join(chamada["mensagens"])


def test_prometer_confirmar_sem_chamar_abre_o_pedido_por_regra(casa):
    db = casa["db"]
    _gente(db)
    _ligar(db)
    cid = _entrada(db, "serve a cópia simples do documento?", meta_id="wamid.pc1")
    _rodar(db, casa["pasta"], http_post=Graph(),
           conversar=Roteiro("Vou confirmar com o escrevente e já te respondo por aqui."))
    assert "Falta responder ao cliente" in _pedido(db, cid)["resumo"]
    assert [c["conversa_id"] for c in _chamadas(db)] == [cid]


def test_chama_o_responsavel_primeiro_e_depois_todo_mundo(casa):
    db = casa["db"]
    gente = _gente(db)
    outra = db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")
    _ligar(db)
    _entrada(db, "preciso da segunda via da certidão", meta_id="wamid.esc1")
    _rodar(db, casa["pasta"], http_post=Graph(), conversar=Roteiro(
        _pedir("certidao_civil", "Segunda via de certidão."), "Ficou encaminhado."))
    cedo = _chamadas(db)
    assert CHAMADA.da_pessoa(cedo, gente["beatriz"]) and not CHAMADA.da_pessoa(cedo, outra)
    assert CHAMADA.da_pessoa(_chamadas(db, BEM_DEPOIS), outra)


def test_a_chamada_so_acaba_quando_uma_pessoa_responde(casa):
    db = casa["db"]
    _gente(db)
    _ligar(db)
    cid = _entrada(db, "preciso da segunda via da certidão", meta_id="wamid.so1")
    _rodar(db, casa["pasta"], http_post=Graph(), conversar=Roteiro(
        _pedir("certidao_civil", "Segunda via de certidão."), "Ficou encaminhado."))
    assert _chamadas(db)                        # a resposta da IA não encerra
    _responder(db, cid)
    assert _chamadas(db) == []
    # o cliente volta a perguntar com a IA calada: chama de novo; «obrigada», não
    _entrada(db, "obrigada!", meta_id="wamid.so2", quando="2026-10-26T10:04:00")
    assert _chamadas(db, "2026-10-26T10:06:00") == []
    _entrada(db, "e quanto custa?", meta_id="wamid.so3", quando="2026-10-26T10:05:00")
    (volta,) = _chamadas(db, "2026-10-26T10:06:00")
    assert volta["mensagens"][-1] == "e quanto custa?"


def test_a_rota_chama_quem_atende_e_nao_o_auditor(casa):
    db, app = casa["db"], casa["app"]
    _gente(db)
    db.create_user("olga", "OLGA EXEMPLO", SENHA, "AUDITOR")
    agora = db.now()
    cid = _entrada(db, "vocês fazem procuração?", meta_id="wamid.rt1", quando=agora)
    with db.transaction() as con:
        PEDIDO.abrir(con, cid, setor="RCPN", servico="certidao_civil",
                     resumo="Falta responder.", quando=agora)
    beatriz = _entrar(app, "beatriz")
    lista = beatriz.get("/whatsapp/chamadas.json").get_json()["chamadas"]
    assert [c["conversa_id"] for c in lista] == [cid]
    assert "data-wa-chamada" in beatriz.get("/").get_data(as_text=True)
    assert _entrar(app, "olga").get("/whatsapp/chamadas.json").get_json() == {"chamadas": []}


def test_a_resposta_escrita_na_chamada_vai_ao_cliente_e_a_encerra(casa, monkeypatch):
    """O mesmo pedido que o `wa_chamada.js` faz: a rota de envio de sempre, em JSON."""
    db, app = casa["db"], casa["app"]
    _gente(db)
    _ligar(db)
    agora = db.now()
    cid = _entrada(db, "serve a cópia simples?", meta_id="wamid.env1", quando=agora)
    with db.transaction() as con:
        PEDIDO.abrir(con, cid, setor="RCPN", servico="certidao_civil",
                     resumo="Falta: serve a cópia simples?", quando=agora)
    saiu = []
    monkeypatch.setattr(WA, "postar_envio", lambda pedido, *a: saiu.append(pedido) or "wamid.x")
    c = _entrar(app, "beatriz")
    pagina = c.get("/").get_data(as_text=True)
    csrf = pagina.split("data-wa-chamada", 1)[1].split('data-csrf="', 1)[1].split('"', 1)[0]
    r = c.post(f"/whatsapp/{cid}/enviar", headers={"Accept": "application/json",
                                                  "X-CSRF-Token": csrf},
               data={"csrf_token": csrf, "rascunho": "Serve, sim.", "envio_token": "abc-123"})
    assert r.get_json()["ok"] and len(saiu) == 1
    assert c.get("/whatsapp/chamadas.json").get_json() == {"chamadas": []}


def test_depois_do_modelo_de_retomar_a_vez_e_do_cliente(casa):
    db = casa["db"]
    _gente(db)
    cid = _entrada(db, "preciso da segunda via", meta_id="wamid.md1")
    with db.transaction() as con:
        PEDIDO.abrir(con, cid, setor="RCPN", servico="certidao_civil",
                     resumo="Segunda via.", quando=AGORA)
    with db.transaction() as con:
        WA.gravar_saida(con, cid, "Podemos retomar?", "wamid.md2", autor="BEATRIZ EXEMPLO",
                        agora="2026-10-26T10:01:00", tipo="modelo")
    assert _chamadas(db) == []
    # ele respondeu: a pergunta continua sem resposta, e a chamada volta
    _entrada(db, "pode, sim", meta_id="wamid.md3", quando="2026-10-26T10:01:30")
    assert [c["conversa_id"] for c in _chamadas(db)] == [cid]
