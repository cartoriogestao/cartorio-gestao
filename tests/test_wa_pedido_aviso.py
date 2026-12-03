"""O pedido do WhatsApp chega ao escrevente (02/12/2026).

Queixa do titular: «não dá para confirmar se alguma escrevente recebeu aviso dos
pedidos abertos pelo WhatsApp» e «parece repetir número de protocolo». Na réplica,
os sete pedidos viraram tarefa, nenhum virou aviso, e ninguém respondeu a nenhum.

Aqui: o pedido gera UMA tarefa e UM aviso da Comunicação para o responsável, com o
número «WA-AAAA-NNNNN»; o balcão sem dono cai na gestão; o aviso se encerra sozinho
quando o pedido é atendido; e a IA diz o número uma vez só.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import comunicacao_avisos as CA  # noqa: E402
import wa_atendente as AT  # noqa: E402
import wa_balcao as WA  # noqa: E402
import wa_cobranca as COBRANCA  # noqa: E402
import wa_pedido as PEDIDO  # noqa: E402
import wa_escrevente as WE  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_wa_atendente import (AGORA, SENHA, Graph, _entrada, _ler, _rodar,  # noqa: E402,F401
                               _um, casa, _token)
from test_wa_escrevente_conversa import Roteiro, _ligar, _pedir, MAIS_TARDE  # noqa: E402


def _gente(db, *, robo=True, setores=("RCPN",)):
    beatriz = db.create_user("beatriz", "BEATRIZ EXEMPLO", SENHA, "USER")
    gestora = db.create_user("helena", "HELENA EXEMPLO", SENHA, "MANAGER")
    if robo:
        db.create_user("atendente_robo", "ATENDENTE AUTOMATICO", SENHA, "USER", eh_robo=1)
    with db.transaction() as con:
        for setor in setores:
            banco(con).escrever(
                """INSERT INTO ge_responsaveis (setor, user_id, origem, definido_em, definido_por)
                   VALUES (%s, %s, 'OFICIAL', %s, 'teste')""", (setor, beatriz, AGORA))
        banco(con).escrever(
            """INSERT INTO ge_responsaveis (setor, user_id, origem, definido_em, definido_por)
               VALUES ('GESTAO', %s, 'OFICIAL', %s, 'teste')""", (gestora, AGORA))
    return {"beatriz": beatriz, "helena": gestora}


def _pedido(db, cid):
    return _um(db, "SELECT * FROM wa_pedido WHERE conversa_id=%s ORDER BY id DESC LIMIT 1", (cid,))


def _avisos(db):
    return _ler(db, """SELECT a.*, d.user_id FROM cm_avisos a
                         JOIN cm_aviso_destinos d ON d.aviso_id = a.id ORDER BY a.id""")


def test_o_numero_e_unico_real_e_tem_o_ano_de_quando_nasceu():
    assert PEDIDO.numero({"id": 5, "aberto_em": "2026-12-01T10:19:29"}) == "WA-2026-00005"
    assert PEDIDO.numero({"id": 12, "aberto_em": None, "quando": "2027-01-02T08:00:00"}) \
        == "WA-2027-00012"


def test_o_pedido_vira_tarefa_e_aviso_para_o_responsavel(casa):
    db = casa["db"]
    gente = _gente(db)
    _ligar(db)
    cid = _entrada(db, "preciso da segunda via da certidão de nascimento", meta_id="wamid.av1")
    modelo = Roteiro(_pedir("certidao_civil", "Segunda via de certidão de nascimento."),
                     "Deixei encaminhado ao Registro Civil.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    pedido = _pedido(db, cid)
    numero = PEDIDO.numero(pedido)
    tarefa = _um(db, "SELECT * FROM tasks WHERE source_ref=%s", (f"wa_pedido:{pedido['id']}",))
    assert numero in tarefa["title"] and tarefa["assigned_user_id"] == gente["beatriz"]
    (aviso,) = _avisos(db)
    assert aviso["id"] == pedido["aviso_id"] and aviso["user_id"] == gente["beatriz"]
    assert numero in aviso["titulo"] and f"/whatsapp/{cid}" in aviso["texto"]
    assert aviso["urgencia"] == CA.NORMAL and aviso["encerrado_em"] is None
    robo = _um(db, "SELECT username FROM users WHERE id=%s", (aviso["criado_por"],))
    assert robo["username"] == "atendente_robo"
    # o escrevente vê o aviso na tela dele
    with db.connect() as con:
        assert CA.da_pessoa(con, gente["beatriz"], agora=MAIS_TARDE)[CA.ESPERANDO]
    devolvido = modelo.idas[1]["conversa"][-1]["resultados"][0]["conteudo"]
    assert f"Pedido {numero} aberto" in devolvido and "Diga este número" in devolvido


def test_completar_o_pedido_nao_abre_outra_tarefa_nem_outro_aviso_e_nao_repete_o_numero(casa):
    db = casa["db"]
    _gente(db)
    _ligar(db)
    cid = _entrada(db, "segunda via da certidão de casamento", meta_id="wamid.av2")
    _rodar(db, casa["pasta"], http_post=Graph(), conversar=Roteiro(
        _pedir("certidao_civil", "Segunda via de certidão de casamento."), "Encaminhei."))
    _entrada(db, "o casamento foi em 1998, na sede", meta_id="wamid.av3", quando=MAIS_TARDE)
    modelo = Roteiro(_pedir("certidao_civil", "Casamento de 1998, na sede."), "Anotei.")
    AT.rodada(db, agora="2026-10-26T10:06:00", pasta_de_dados=casa["pasta"],
              conversar=modelo, http_post=Graph())
    pedido = _pedido(db, cid)
    assert len(_ler(db, "SELECT id FROM tasks WHERE source_ref=%s",
                    (f"wa_pedido:{pedido['id']}",))) == 1
    assert len(_avisos(db)) == 1
    devolvido = modelo.idas[1]["conversa"][-1]["resultados"][0]["conteudo"]
    assert "completado" in devolvido and "não o repita" in devolvido
    assert "é dito UMA vez" in WE.instrucao_fixa({})


def test_balcao_sem_dono_vai_para_a_gestao(casa):
    db = casa["db"]
    gente = _gente(db, setores=())
    cid = _entrada(db, "oi, uma dúvida", meta_id="wamid.av4")
    with db.transaction() as con:
        gravado = PEDIDO.abrir(con, cid,
                               setor="ATENDIMENTO", servico="orientacao",
                               resumo="Dúvida de balcão.", por="teste", quando=AGORA)
    AT._tarefa_do_pedido(db, gravado["id"], setor="ATENDIMENTO", servico="orientacao",
                         resumo="Dúvida de balcão.", relato="", quando=AGORA)
    tarefa = _um(db, "SELECT assigned_user_id FROM tasks WHERE source_ref=%s",
                 (f"wa_pedido:{gravado['id']}",))
    assert tarefa["assigned_user_id"] == gente["helena"]
    (aviso,) = _avisos(db)
    assert aviso["user_id"] == gente["helena"]


def test_sem_conta_de_robo_a_tarefa_sai_e_o_aviso_nao(casa):
    db = casa["db"]
    _gente(db, robo=False)
    cid = _entrada(db, "certidão", meta_id="wamid.av5")
    with db.transaction() as con:
        gravado = PEDIDO.abrir(con, cid,
                               setor="RCPN", servico="certidao_civil", resumo="Certidão.",
                               por="teste", quando=AGORA)
    assert AT._tarefa_do_pedido(db, gravado["id"], setor="RCPN", servico="certidao_civil",
                                resumo="Certidão.", relato="", quando=AGORA)
    assert _avisos(db) == []
    assert _um(db, "SELECT aviso_id FROM wa_pedido WHERE id=%s", (gravado["id"],))["aviso_id"] is None


def test_a_tarefa_antiga_ganha_o_titulo_novo_sem_duplicar(casa):
    db = casa["db"]
    gente = _gente(db)
    cid = _entrada(db, "certidão", meta_id="wamid.av6")
    with db.transaction() as con:
        gravado = PEDIDO.abrir(con, cid,
                               setor="RCPN", servico="certidao_civil", resumo="Certidão.",
                               por="teste", quando=AGORA)
    velha = db.create_task({"source_type": "WHATSAPP", "source_ref": f"wa_pedido:{gravado['id']}",
                            "title": f"WhatsApp — Certidão do registro civil (pedido {gravado['id']})",
                            "description": "antes", "sector": "Registro Civil",
                            "system_name": "WhatsApp", "priority": "MEDIA", "status": "ABERTA",
                            "assigned_user_id": gente["beatriz"], "evidence_required": 0}, None)
    AT.acertar_pedidos_abertos(db)
    (tarefa,) = _ler(db, "SELECT id, title FROM tasks WHERE source_ref=%s",
                     (f"wa_pedido:{gravado['id']}",))
    pedido = _um(db, "SELECT * FROM wa_pedido WHERE id=%s", (gravado["id"],))
    assert tarefa["id"] == velha and PEDIDO.numero(pedido) in tarefa["title"]
    assert len(_avisos(db)) == 1          # o pedido aberto de antes ganha o aviso, uma vez
    AT.acertar_pedidos_abertos(db)
    assert len(_avisos(db)) == 1


def test_o_aviso_se_encerra_quando_uma_pessoa_responde_ao_cliente(casa):
    db = casa["db"]
    _gente(db)
    cid = _entrada(db, "certidão", meta_id="wamid.av7")
    with db.transaction() as con:
        gravado = PEDIDO.abrir(con, cid, setor="RCPN", servico="certidao_civil",
                               resumo="Certidão.", por="teste", quando=AGORA)
    AT._tarefa_do_pedido(db, gravado["id"], setor="RCPN", servico="certidao_civil",
                         resumo="Certidão.", relato="", quando=AGORA)
    assert COBRANCA.encerrar_avisos_atendidos(db, agora=MAIS_TARDE) == 0   # ninguém mexeu
    with db.transaction() as con:
        WA.gravar_saida(con, cid, "Bom dia! Já vou ver.", "wamid.out-av7",
                        autor="BEATRIZ EXEMPLO", agora=MAIS_TARDE)
    assert COBRANCA.encerrar_avisos_atendidos(db, agora="2026-10-26T10:10:00") == 1
    (aviso,) = _avisos(db)
    assert aviso["encerrado_em"] == "2026-10-26T10:10:00"
    evento = _um(db, "SELECT detalhe FROM cm_aviso_eventos WHERE aviso_id=%s AND evento='ENCERRADA'",
                 (aviso["id"],))
    assert "respondeu ao cliente" in evento["detalhe"]


def test_o_escrevente_fez_encerra_o_aviso(casa):
    db, app = casa["db"], casa["app"]
    _gente(db)
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    cid = _entrada(db, "certidão", meta_id="wamid.av8")
    with db.transaction() as con:
        gravado = PEDIDO.abrir(con, cid, setor="RCPN", servico="certidao_civil",
                               resumo="Certidão.", por="teste", quando=AGORA)
    AT._tarefa_do_pedido(db, gravado["id"], setor="RCPN", servico="certidao_civil",
                         resumo="Certidão.", relato="", quando=AGORA)
    c = app.test_client()
    c.post("/login", data={"username": "mario", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))})
    html = c.get(f"/whatsapp/{cid}").get_data(as_text=True)
    assert PEDIDO.numero({"id": gravado["id"], "aberto_em": AGORA}) in html
    r = c.post(f"/whatsapp/pedido/{gravado['id']}/feito",
               data={"csrf_token": _token(html), "volta": str(cid)})
    assert r.status_code in (302, 303)
    (aviso,) = _avisos(db)
    assert aviso["encerrado_em"]
