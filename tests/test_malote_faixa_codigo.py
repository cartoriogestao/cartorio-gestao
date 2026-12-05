"""O Malote esperando o código de dois fatores: faixa vermelha para o administrador, sem tarefa.

04/12/2026, pedido do oficial: o aviso tem de aparecer no alto da tela dele, e a
espera do código não abre tarefa. O erro de verdade continua abrindo.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

import automacao as AU
import automacao_schema as SCH
import malote_robo as MR
from bd_nativo import banco

SENHA = "Senha#12345"
CODIGO = MR.CATALOGO[0]["codigo"]
SEG = datetime(2026, 10, 26, 8, 0)
ESPERA = {"situacao": SCH.AVISO, "relato": "O Malote Digital pediu o código.",
          "erro": MR.ESPERA_DO_CODIGO, "sem_tarefa": True}


@pytest.fixture
def casa(cg_casa, monkeypatch, tmp_path_factory):
    db = cg_casa["db"]
    monkeypatch.setenv("CG_COFRE_AUTOMACAO", str(tmp_path_factory.mktemp("cofre") / "cofre.json"))
    cg_casa["app"].extensions["backup_checked"] = True
    db.create_user("mario", "Mario Exemplo", SENHA, "ADMIN")
    db.create_user("gerente", "Gerente Exemplo", SENHA, "MANAGER")
    with db.transaction() as con:
        AU.semear(con, SEG)
        banco(con).escrever("UPDATE au_processos SET ativo=1, canais=%s WHERE codigo=%s",
                            ('{"PAINEL": true, "TAREFA": true}', CODIGO))
    return cg_casa


def _rodada(db, resultado, quando=SEG, situacao_inicial=SCH.RODANDO):
    with db.transaction() as con:
        p = AU.por_codigo(con, CODIGO)
        i = AU._criar_execucao(con, p, disparo=SCH.AGENDA, agendada_para=quando, quem="AGENDA",
                               agora=quando, situacao=situacao_inicial)
    if resultado is not None:
        AU.finalizar(db, i, resultado, agora=quando)


def _tarefas(db):
    with db.connect() as con:
        return banco(con).ler("SELECT status FROM tasks WHERE source_type='AUTOMACAO'")


def _processo(db):
    with db.connect() as con:
        return AU.por_codigo(con, CODIGO)


def _tela(casa, usuario="mario", layout=None):
    from conftest import cg_login
    c = casa["app"].test_client()
    cg_login(c, usuario, SENHA)
    if layout:
        with c.session_transaction() as s:
            csrf = s["csrf_token"]
        c.post("/preferencias/layout", data={"csrf_token": csrf, "layout": layout, "next": "/automacao"})
    r = c.get("/automacao")
    assert r.status_code == 200
    return r.get_data(as_text=True)


@pytest.mark.parametrize("canais", ['{"PAINEL": true, "TAREFA": true}', "{}"])
def test_esperar_o_codigo_nao_abre_tarefa_nem_no_lembrete(casa, canais):
    db = casa["db"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET canais=%s WHERE codigo=%s", (canais, CODIGO))
    antes = _processo(db)["canais"]
    _rodada(db, dict(ESPERA))
    _rodada(db, dict(ESPERA), SEG + timedelta(days=3))
    assert _tarefas(db) == []
    p = _processo(db)
    assert p["alerta_situacao"] == SCH.AVISO and p["aviso_id"]   # o alerta e o painel continuam
    assert p["canais"] == antes                                   # o cadastro não é mexido


def test_o_erro_de_verdade_continua_abrindo_tarefa(casa):
    db = casa["db"]
    _rodada(db, dict(ESPERA))
    _rodada(db, {"situacao": SCH.ERRO, "relato": "Quebrou.", "erro": "x"}, SEG + timedelta(days=1))
    assert [t["status"] for t in _tarefas(db)] == ["ABERTA"]


def test_o_aviso_de_verdade_logo_depois_da_espera_ganha_tarefa(casa):
    """Digitado o código, a rodada entra e acha pendência meia hora depois: dentro do
    prazo do lembrete, e mesmo assim tem de abrir a tarefa (uma só)."""
    db = casa["db"]
    _rodada(db, dict(ESPERA))
    pendencia = {"situacao": SCH.AVISO, "relato": "Há documento por cadastrar.", "erro": None}
    _rodada(db, pendencia, SEG + timedelta(minutes=30))
    assert [t["status"] for t in _tarefas(db)] == ["ABERTA"]
    _rodada(db, pendencia, SEG + timedelta(minutes=40))
    assert len(_tarefas(db)) == 1


def test_a_marca_sobrevive_ao_caminho_do_corredor():
    """O resultado é normalizado no filho, relido pelo despachante e normalizado de novo."""
    assert AU.normalizar_resultado(AU.normalizar_resultado(ESPERA))["sem_tarefa"] is True
    assert AU.normalizar_resultado({"situacao": "AVISO", "relato": "x"})["sem_tarefa"] is False


def test_a_faixa_aparece_so_para_o_administrador_e_some_quando_o_robo_entra(casa):
    db = casa["db"]
    assert "data-malote-codigo" not in _tela(casa)
    _rodada(db, dict(ESPERA))
    tela = _tela(casa)
    assert "data-malote-codigo" in tela and "26/10 às 08:00" in tela
    assert "/automacao/malote/codigo" in tela
    assert "@media print{[data-malote-codigo]{display:none!important}}" in tela
    assert "data-malote-codigo" not in _tela(casa, "gerente")
    # rodada em curso ou pulada não apaga a faixa, e o «desde» é o da primeira espera
    _rodada(db, dict(ESPERA), SEG + timedelta(days=1))
    _rodada(db, None, SEG + timedelta(days=2), SCH.PULADA)
    _rodada(db, None, SEG + timedelta(days=2, hours=1))
    assert "26/10 às 08:00" in _tela(casa)
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_execucoes SET situacao=%s WHERE situacao=%s",
                            (SCH.PULADA, SCH.RODANDO))
    _rodada(db, {"situacao": SCH.OK, "relato": "Entrou."}, SEG + timedelta(days=3))
    assert "data-malote-codigo" not in _tela(casa)


def test_processo_desligado_nao_mostra_a_faixa(casa):
    db = casa["db"]
    _rodada(db, dict(ESPERA))
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET ativo=0 WHERE codigo=%s", (CODIGO,))
    assert "data-malote-codigo" not in _tela(casa)


def test_a_faixa_esta_nos_dois_layouts_uma_vez_so(casa):
    _rodada(casa["db"], dict(ESPERA))
    for layout in ("antigo", "novo"):
        assert _tela(casa, layout=layout).count('<div role="alert" data-malote-codigo') == 1, layout
