"""Andamento e urgência pelo WhatsApp para quem prova ser o cliente (02/12/2026).

O telefone da conversa (a Meta garante) igual ao cadastrado no protocolo identifica
a pessoa; a chave do protocolo (código de acompanhamento) nasce na abertura; a
urgência vira aviso URGENTE ao responsável, um por protocolo por dia. Sem telefone
nem chave, nada de andamento.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import caixa_protocolo as CP  # noqa: E402
import comunicacao_avisos as CA  # noqa: E402
import wa_andamento as ANDAMENTO  # noqa: E402
import wa_escrevente as WE  # noqa: E402
import wa_ferramentas as FERR  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_wa_atendente import AGORA, Graph, _entrada, _ler, _rodar, _um, casa  # noqa: E402,F401
from test_wa_escrevente_conversa import Roteiro, _ligar  # noqa: E402
from test_wa_pedido_aviso import _gente  # noqa: E402

TELEFONE = "5500988887777"


def _abrir(db, *, telefone="(00) 98888-7777", atribuicao="RI"):
    with db.transaction() as con:
        return CP.abrir(con, data_abertura=AGORA[:10], agora=AGORA, atribuicao=atribuicao,
                        interessado="BEATRIZ EXEMPLO", telefone=telefone,
                        assunto="REGISTRO DE ESCRITURA")


def _urgencia(numero, motivo="viagem marcada"):
    return [{"nome": FERR.PEDIR_URGENCIA, "argumentos": {"protocolo": numero,
                                                          "motivo": motivo}}]


@pytest.mark.parametrize("cadastro, conversa, igual", [
    ("(00) 98888-7777", "5500988887777", True),
    ("00988887777", "550088887777", True),        # o WhatsApp sem o nono dígito
    ("98888-7777", "5500988887777", True),        # cadastro sem DDD: vale o número
    ("(01) 98888-7777", "5500988887777", False),  # DDD diferente
    ("(00) 98888-7770", "5500988887777", False),
    ("", "5500988887777", False),
    ("...", "5500988887777", False),
])
def test_o_telefone_compara_os_oito_digitos_e_o_ddd(cadastro, conversa, igual):
    assert ANDAMENTO.mesmo_telefone(cadastro, conversa) is igual


def test_a_chave_do_protocolo_nasce_na_abertura_e_o_protesto_fica_sem(casa):
    db = casa["db"]
    feito = _abrir(db)
    linha = _um(db, "SELECT acompanhamento_hash, acompanhamento_cifra FROM cx_protocolos "
                    "WHERE id=%s", (feito["protocolo_id"],))
    assert linha["acompanhamento_hash"] and linha["acompanhamento_cifra"]
    protesto = _abrir(db, atribuicao="PROTESTO")
    assert _um(db, "SELECT acompanhamento_hash FROM cx_protocolos WHERE id=%s",
               (protesto["protocolo_id"],))["acompanhamento_hash"] is None


def test_o_telefone_cadastrado_mostra_o_andamento_sem_pedir_codigo(casa):
    db = casa["db"]
    _ligar(db)
    feito = _abrir(db)
    _abrir(db, telefone="(00) 97777-0000")                 # de outra pessoa
    _abrir(db, atribuicao="PROTESTO")                       # sigilo: nunca aparece
    _entrada(db, "como está o meu registro?", meta_id="wamid.and1", wa_id=TELEFONE)
    modelo = Roteiro("Está em atendimento.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    sistema = modelo.idas[0]["sistema"]
    assert "TELEFONE DESTA CONVERSA" in sistema
    assert f"Protocolo {feito['numero']}" in sistema
    assert sistema.count("- Protocolo ") == 1
    assert "BEATRIZ" not in sistema and "98888-7777" not in sistema   # nada de dado pessoal


def test_sem_telefone_nem_chave_nada_de_andamento(casa):
    db = casa["db"]
    _ligar(db)
    _abrir(db)
    _entrada(db, "como está o meu registro?", meta_id="wamid.and2", wa_id="5501911112222")
    modelo = Roteiro("Para ver o andamento, mande o número e a chave do recibo.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    sistema = modelo.idas[0]["sistema"]
    assert "TELEFONE DESTA CONVERSA" not in sistema
    assert "nenhum identificado nesta conversa" in sistema


def test_a_urgencia_vira_aviso_urgente_ao_responsavel_uma_vez_por_dia(casa):
    db = casa["db"]
    gente = _gente(db, setores=("RI",))
    _ligar(db)
    feito = _abrir(db)
    cid = _entrada(db, "preciso com urgência, viajo amanhã", meta_id="wamid.and3",
                   wa_id=TELEFONE)
    modelo = Roteiro(_urgencia(feito["numero"]), "Avisei o responsável como urgente.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    devolvido = modelo.idas[1]["conversa"][-1]["resultados"][0]["conteudo"]
    assert f"Urgência do protocolo {feito['numero']} avisada" in devolvido
    (aviso,) = _ler(db, """SELECT a.*, d.user_id FROM cm_avisos a
                            JOIN cm_aviso_destinos d ON d.aviso_id = a.id""")
    assert aviso["urgencia"] == CA.URGENTE and aviso["user_id"] == gente["beatriz"]
    assert feito["numero"] in aviso["titulo"] and f"/whatsapp/{cid}" in aviso["texto"]
    assert "viagem marcada" in aviso["texto"]
    # no mesmo dia, o segundo pedido não manda outro aviso
    with db.connect() as con:
        conversa = dict(banco(con).um("SELECT * FROM wa_conversa WHERE id=%s", (cid,)))
    ctx = FERR.Contexto(db=db, conversa=conversa, cfg={}, agora=AGORA,
                        protocolos=[feito["numero"]])
    texto, erro = FERR.pedir_urgencia(ctx, {"protocolo": feito["numero"]})
    assert not erro and "já foi avisada hoje" in texto
    assert len(_ler(db, "SELECT id FROM cm_avisos")) == 1


def test_quem_assumiu_o_protocolo_recebe_a_urgencia(casa):
    db = casa["db"]
    gente = _gente(db, setores=("RI",))
    feito = _abrir(db)
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO at_responsaveis (protocolo_id, usuario_id, assumido_em, alterado_por)
               VALUES (%s, %s, %s, %s)""",
            (feito["protocolo_id"], gente["helena"], AGORA, gente["helena"]))
        r = ANDAMENTO.pedir_urgencia(con, feito["numero"], motivo="", conversa_id=1,
                                     agora=AGORA)
    assert r["ok"] and not r["repetido"]
    (aviso,) = _ler(db, "SELECT d.user_id FROM cm_aviso_destinos d")
    assert aviso["user_id"] == gente["helena"]


def test_urgencia_de_protocolo_nao_identificado_e_recusada(casa):
    db = casa["db"]
    _gente(db, setores=("RI",))
    _ligar(db)
    feito = _abrir(db, telefone="(00) 97777-0000")
    cid = _entrada(db, f"urgência no protocolo {feito['numero']}", meta_id="wamid.and4",
                   wa_id=TELEFONE)
    modelo = Roteiro(_urgencia(feito["numero"]), "Para isso preciso da chave do recibo.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    devolvido = modelo.idas[1]["conversa"][-1]["resultados"][0]
    assert devolvido["erro"] is True and "não está identificado" in devolvido["conteudo"]
    assert _ler(db, "SELECT id FROM cm_avisos") == []
    assert cid


def test_a_instrucao_diz_que_sem_identificacao_nao_ha_andamento():
    fixo = WE.instrucao_fixa({})
    assert "Sem nenhum dos dois, não diga nada do protocolo" in fixo
    assert "pedir_urgencia" in fixo


def _chave(db, pid=None):
    with db.connect() as con:
        sql = ("SELECT id, acompanhamento_hash, acompanhamento_cifra FROM cx_protocolos "
               + ("WHERE id=%s" if pid else "ORDER BY id DESC LIMIT 1"))
        return dict(banco(con).um(sql, (pid,) if pid else ()))


def test_a_chave_nasce_tambem_no_protocolo_aberto_pela_tela_do_caixa(cg_casa_logada):
    """O `POST /caixa/protocolos` abre o protocolo por conta própria, sem `abrir`."""
    import re
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    html = c.get("/caixa/protocolos").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/caixa/protocolos", data={
        "csrf_token": token, "acao": "novo", "interessado": "CLIENTE DE EXEMPLO",
        "telefone": "(00) 90000-0000", "atribuicao": "RCPN"}, follow_redirects=False)
    assert r.status_code == 302
    linha = _chave(db)
    assert linha["acompanhamento_hash"] and linha["acompanhamento_cifra"]

