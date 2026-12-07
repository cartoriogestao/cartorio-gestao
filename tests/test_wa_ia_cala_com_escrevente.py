"""A IA não responde enquanto o escrevente atende (07/12/2026).

Ordem do titular: «desativar a resposta da IA durante o atendimento pelo
escrevente». Antes, o escrevente escrevia ao cliente pela tela e a IA seguia
respondendo na mesma conversa, por cima dele, com informação cruzada. Agora a
mensagem dele (texto, arquivo ou o modelo de retomar) e o «assumir» tiram a
conversa da IA até alguém a devolver ou a conversa ser resolvida; e a resposta
que a IA terminava de escrever quando ele entrou não sai.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import wa_atendente as AT  # noqa: E402
import wa_balcao as WA  # noqa: E402
import wa_fila as FILA  # noqa: E402
import wa_schema as SCH  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_wa_atendente import AGORA, Graph, _entrada, _rodar, _sem_rede, casa  # noqa: E402,F401
from test_wa_atendente import _um as _um_casa  # noqa: E402
from test_wa_balcao import (TOKEN, _com_token, _csrf, _enviar_json, _entrar,  # noqa: E402,F401
                            _um, s)
from test_wa_escrevente_conversa import Roteiro, _ligar, _textos  # noqa: E402

MAIS_TARDE = "2026-10-26T10:05:00"


def _modo(um, alvo, cid):
    return (um(alvo, "SELECT modo FROM wa_conversa WHERE id=%s", (cid,))["modo"]
            or SCH.MODO_IA)


# ---------------------------------------------- a tela


def test_a_mensagem_do_escrevente_tira_a_ia_e_a_conversa_fica_respondida(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.cala-1")
    assert _modo(_um, s, cid) == SCH.MODO_IA
    r = _enviar_json(s, cid, monkeypatch, lambda pedido: "wamid.cala-1-out")
    assert r.status_code == 200 and r.get_json()["ok"]
    c = _um(s, "SELECT modo, status, passagem_motivo FROM wa_conversa WHERE id=%s", (cid,))
    assert (c["modo"], c["passagem_motivo"]) == (SCH.MODO_PESSOA, FILA.MOTIVO_ESCREVENTE_ATENDE)
    # quem acabou de responder deixou a conversa respondida: ela não volta ao alerta
    assert c["status"] == SCH.AGUARDANDO
    ev = _um(s, "SELECT tipo, nota FROM wa_evento WHERE conversa_id=%s ORDER BY id DESC "
                "LIMIT 1", (cid,))
    assert (ev["tipo"], ev["nota"]) == (FILA.EV_PASSAGEM, FILA.MOTIVO_ESCREVENTE_ATENDE)


def test_o_envio_pelo_formulario_tambem_tira_a_ia(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.cala-2")
    monkeypatch.setattr(WA, "postar_envio", lambda pedido: "wamid.cala-2-out")
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    s["c"].post(f"/whatsapp/{cid}/enviar", data={"csrf_token": csrf, "rascunho": "Já vejo."})
    assert _modo(_um, s, cid) == SCH.MODO_PESSOA


def test_o_envio_que_nao_saiu_nao_tira_a_ia(s, monkeypatch):
    _com_token(s)
    cid = _entrar(s, meta_id="wamid.cala-3")

    def recusa(pedido):
        raise WA.EnvioErro("a Meta recusou")
    _enviar_json(s, cid, monkeypatch, recusa)
    assert _modo(_um, s, cid) == SCH.MODO_IA


def test_assumir_tira_a_ia_e_resolver_devolve(s):
    cid = _entrar(s, meta_id="wamid.cala-4")
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    assert s["c"].post(f"/whatsapp/{cid}/assumir", data={"csrf_token": csrf}).status_code == 302
    assert _modo(_um, s, cid) == SCH.MODO_PESSOA
    csrf = _csrf(s["c"], f"/whatsapp/{cid}")
    s["c"].post(f"/whatsapp/{cid}/resolver", data={"csrf_token": csrf})
    assert _modo(_um, s, cid) == SCH.MODO_IA


def test_entrar_de_novo_nao_repete_o_evento(s):
    cid = _entrar(s, meta_id="wamid.cala-5")
    with s["bd"].transaction() as con:
        assert FILA.escrevente_entrou(con, cid, por="MARIO", quando=AGORA) is True
        assert FILA.escrevente_entrou(con, cid, por="MARIO", quando=AGORA) is False
    n = _um(s, "SELECT count(*) AS n FROM wa_evento WHERE conversa_id=%s AND nota=%s",
            (cid, FILA.MOTIVO_ESCREVENTE_ATENDE))["n"]
    assert n == 1


# ---------------------------------------------- o atendente


def test_com_o_escrevente_atendendo_a_ia_nao_responde_o_cliente(casa):
    db = casa["db"]
    _ligar(db)
    cid = _entrada(db, "quero registrar uma associação", meta_id="wamid.cala-6")
    _rodar(db, casa["pasta"], conversar=Roteiro("Deixei encaminhado ao escrevente."),
           http_post=Graph())
    with db.transaction() as con:
        WA.gravar_saida(con, cid, "Fazemos, sim. Pode trazer a ata.", "wamid.cala-6-esc",
                        autor="MARIO EXEMPLO", agora=AGORA)
        FILA.escrevente_entrou(con, cid, por="MARIO EXEMPLO", quando=AGORA)
    _entrada(db, "e o RG pode ser digital?", meta_id="wamid.cala-6b", quando=AGORA)
    modelo, graph = Roteiro("não devia ser chamado"), Graph()
    AT.rodada(db, agora=MAIS_TARDE, pasta_de_dados=casa["pasta"], conversar=modelo,
              http_post=graph)
    assert modelo.idas == [] and _textos(graph) == []
    msg = _um_casa(db, "SELECT ia_situacao FROM wa_mensagem WHERE meta_id=%s",
                   ("wamid.cala-6b",))
    assert msg["ia_situacao"] == SCH.IA_FORA


def test_o_escrevente_que_entra_enquanto_a_ia_escreve_cala_a_resposta(casa):
    db = casa["db"]
    _ligar(db)
    cid = _entrada(db, "o RG pode ser em PDF?", meta_id="wamid.cala-7")

    def escrevente_entra_no_meio(pasta, **k):
        with db.transaction() as con:
            FILA.escrevente_entrou(con, cid, por="MARIO EXEMPLO", quando=AGORA)
        return {"entrada": 300, "saida": 80, "cache_escrita": 0, "cache_lida": 0,
                "modelo": "claude-sonnet-5", "parou": "end_turn", "conteudo_original": [],
                "texto": "Essa regra eu não tenho nas minhas fontes.", "chamadas": []}
    graph = Graph()
    _rodar(db, casa["pasta"], conversar=escrevente_entra_no_meio, http_post=graph)
    assert _textos(graph) == []
    msg = _um_casa(db, "SELECT ia_situacao FROM wa_mensagem WHERE meta_id=%s",
                   ("wamid.cala-7",))
    assert msg["ia_situacao"] == SCH.IA_FORA
    reg = _um_casa(db, "SELECT enviado, erro FROM wa_ia_registro WHERE conversa_id=%s", (cid,))
    assert reg["enviado"] == 0 and "escrevente entrou" in reg["erro"]
    with db.connect() as con:
        saidas = banco(con).ler("SELECT id FROM wa_mensagem WHERE conversa_id=%s "
                                "AND direcao='out'", (cid,))
    assert saidas == []
