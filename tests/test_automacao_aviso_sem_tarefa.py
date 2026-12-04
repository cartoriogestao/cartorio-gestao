"""Aviso fica no painel; tarefa só quando pede gente — S012, 04/12/2026.

    «avisos e possíveis falhas futuras [...] não deveriam estar lá» — o
     titular, sobre a lista de tarefas

O QUE ESTES TESTES PROVAM
    - o processo novo nasce sem o canal tarefa, e o alerta dele vai ao painel;
    - com o canal marcado e o processo ligado, PAROU e PEDE GENTE viram tarefa;
      COFRE e SEM ARRANJO nunca (são configuração);
    - o canal desmarcado depois cancela a tarefa que tinha aberto;
    - o processo desligado não abre tarefa na rodada à mão, e desligar cancela
      a tarefa e apaga o aviso do painel, com a nota que diz por quê;
    - o responsável que muda leva a MESMA tarefa, e as duplicadas se cancelam;
    - os processos que já existiam perdem a tarefa que ninguém escolheu, uma
      vez só, e o que tem responsável escolhido a mantém.

NOMES: `mario` é o ADMIN (o oficial), `beatriz` a MANAGER — sem nome real.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import automacao as AU  # noqa: E402
import automacao_avisos as AV  # noqa: E402
import automacao_schema as SCH  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
SEG = datetime(2026, 10, 26, 9, 0)        # uma segunda-feira
CODIGO = "CASA_DISCO"


@pytest.fixture
def casa(cg_casa, monkeypatch, tmp_path_factory):
    db = cg_casa["db"]
    monkeypatch.setenv("CG_COFRE_AUTOMACAO", str(tmp_path_factory.mktemp("cofre") / "cofre.json"))
    cg_casa["app"].extensions["backup_checked"] = True
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", SENHA, "ADMIN")
    with db.transaction() as con:
        AU.semear(con, SEG)
    return cg_casa


def _processo(db, codigo=CODIGO):
    with db.connect() as con:
        return AU.por_codigo(con, codigo)


def _canais(db, codigo=CODIGO, **trocas):
    p = _processo(db, codigo)
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET canais=%s WHERE id=%s",
                            (json.dumps({**p["canais"], **trocas}), p["id"]))


def _ligar(db, codigo=CODIGO, ligar=True, quando=SEG - timedelta(hours=3)):
    p = _processo(db, codigo)
    with db.transaction() as con:
        AU.definir_ativo(con, p["id"], ligar, usuario="mario", agora=quando)


def _finalizar(db, situacao, quando, relato="x", codigo=CODIGO):
    p = _processo(db, codigo)
    with db.transaction() as con:
        e = AU._criar_execucao(con, p, disparo=SCH.MANUAL, agendada_para=None, quem="t", agora=quando)
    return AU.finalizar(db, e, {"situacao": situacao, "relato": relato}, agora=quando)


def _tarefas(db, codigo=CODIGO):
    with db.connect() as con:
        return banco(con).ler("SELECT * FROM tasks WHERE source_type=%s AND source_ref=%s ORDER BY id",
                              (AV.SOURCE_TYPE, f"{AV.SOURCE_TYPE}:{codigo}"))


def _abertas(db, codigo=CODIGO):
    return [t for t in _tarefas(db, codigo) if t["status"] not in ("CONCLUIDA", "CANCELADA")]


def _notas(db, tarefa_id):
    with db.connect() as con:
        return [h["note"] or "" for h in banco(con).ler(
            "SELECT note FROM task_history WHERE task_id=%s ORDER BY id", (tarefa_id,))]


def _com_tarefa_ligado(db):
    _canais(db, **{SCH.TAREFA: True})
    _ligar(db)


# ------------------------------------------------------------------ o padrão


def test_o_processo_novo_nasce_sem_tarefa_e_o_alerta_fica_no_painel(casa):
    db = casa["db"]
    assert AU.CANAIS_PADRAO[SCH.TAREFA] is False and AU.CANAIS_PADRAO[SCH.PAINEL] is True
    assert _processo(db)["canais"][SCH.TAREFA] is False
    _ligar(db)
    _finalizar(db, SCH.ERRO, SEG, "o disco não respondeu")
    p = _processo(db)
    assert p["alerta_desde"] and p["aviso_id"] and p["tarefa_id"] is None
    assert _tarefas(db) == []


# ------------------------------------------------------------------ a classe do alerta


@pytest.mark.parametrize("situacao,relato,abre", [
    (SCH.ERRO, "o disco não respondeu", True),                                   # parou
    (SCH.AVISO, "3 comunicações vencidas", True),                                # pede gente
    (SCH.AVISO, "a credencial não está cadastrada nesta instalação", False),     # sem arranjo
    (SCH.AVISO, "o cofre está trancado: digite a senha-mestra", False),          # cofre
])
def test_com_o_canal_marcado_so_abre_tarefa_o_que_pede_gente(casa, situacao, relato, abre):
    db = casa["db"]
    _com_tarefa_ligado(db)
    _finalizar(db, situacao, SEG, relato)
    assert bool(_abertas(db)) is abre
    assert _processo(db)["aviso_id"], "o painel avisa sempre"


def test_a_classe_que_abre_tarefa_e_parou_ou_pede_gente():
    assert AV.CLASSES_QUE_ABREM_TAREFA == (AV.PAROU, AV.PEDE_GENTE)
    assert AV.COFRE not in AV.CLASSES_QUE_ABREM_TAREFA
    assert AV.SEM_ARRANJO not in AV.CLASSES_QUE_ABREM_TAREFA


def test_o_canal_desmarcado_cancela_a_tarefa_no_proximo_aviso(casa):
    db = casa["db"]
    _com_tarefa_ligado(db)
    _finalizar(db, SCH.ERRO, SEG, "o disco não respondeu")
    [aberta] = _abertas(db)
    _canais(db, **{SCH.TAREFA: False})
    _finalizar(db, SCH.ERRO, SEG + timedelta(hours=5))                     # o lembrete
    assert _abertas(db) == []
    [t] = _tarefas(db)
    assert t["id"] == aberta["id"] and t["status"] == "CANCELADA" and not t["completed_at"]
    assert any("segue no painel" in n for n in _notas(db, t["id"]))
    assert _processo(db)["tarefa_id"] is None and _processo(db)["alerta_desde"]


def test_a_rodada_a_mao_do_processo_desligado_nao_abre_tarefa(casa):
    db = casa["db"]
    _canais(db, **{SCH.TAREFA: True})
    assert not _processo(db)["ativo"]
    _finalizar(db, SCH.ERRO, SEG, "o disco não respondeu")
    assert _tarefas(db) == [] and _processo(db)["aviso_id"]


# ------------------------------------------------------------------ desligar


def test_desligar_cancela_a_tarefa_e_apaga_o_aviso_do_alerta(casa):
    db = casa["db"]
    _com_tarefa_ligado(db)
    _finalizar(db, SCH.ERRO, SEG, "o disco não respondeu")
    antes = _processo(db)
    [aberta] = _abertas(db)
    _ligar(db, ligar=False, quando=SEG + timedelta(hours=1))
    p = _processo(db)
    assert not p["ativo"] and p["alerta_desde"] is None and p["aviso_id"] is None
    assert p["tarefa_id"] is None
    [t] = _tarefas(db)
    assert t["id"] == aberta["id"] and t["status"] == "CANCELADA"
    assert AV.NOTA_DO_DESLIGADO in _notas(db, t["id"])
    assert AV.NOTA_DO_DESLIGADO == "processo desligado na tela — o alerta deixou de valer"
    with db.connect() as con:
        assert not int(banco(con).valor("SELECT ativo FROM nu_avisos WHERE id=%s", (antes["aviso_id"],)))
    # religado, o problema que voltar é um alerta novo
    _ligar(db, quando=SEG + timedelta(hours=2))
    _finalizar(db, SCH.ERRO, SEG + timedelta(hours=3), "o disco não respondeu")
    assert len(_abertas(db)) == 1 and _abertas(db)[0]["id"] != aberta["id"]


# ------------------------------------------------------------------ uma tarefa só


def test_o_responsavel_que_muda_leva_a_mesma_tarefa_e_as_duplicadas_se_cancelam(casa):
    db = casa["db"]
    gerente = db.create_user("beatriz", "Beatriz Exemplo", SENHA, "MANAGER")
    _com_tarefa_ligado(db)
    _finalizar(db, SCH.ERRO, SEG, "o disco não respondeu")
    [primeira] = _abertas(db)
    assert primeira["assigned_user_id"] != gerente
    # a duplicada de antes da S012: a mesma referência, aberta, com outro responsável
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO tasks (source_type, source_ref, title, status, assigned_user_id,
                   created_at, updated_at)
               VALUES (%s,%s,%s,'ABERTA',%s,%s,%s)""",
            (AV.SOURCE_TYPE, f"{AV.SOURCE_TYPE}:{CODIGO}", "[Automação] nome antigo",
             primeira["assigned_user_id"], SEG.isoformat(), SEG.isoformat()))
        banco(con).escrever("UPDATE au_processos SET responsavel_user_id=%s WHERE codigo=%s",
                            (gerente, CODIGO))
    _finalizar(db, SCH.ERRO, SEG + timedelta(hours=5))                     # o lembrete
    abertas = _abertas(db)
    assert [t["id"] for t in abertas] == [primeira["id"]]
    assert abertas[0]["assigned_user_id"] == gerente
    assert any("passou ao responsável novo" in n for n in _notas(db, primeira["id"]))
    duplicada = next(t for t in _tarefas(db) if t["id"] != primeira["id"])
    assert duplicada["status"] == "CANCELADA"
    assert any(f"#{primeira['id']}" in n for n in _notas(db, duplicada["id"]))
    assert _processo(db)["tarefa_id"] == primeira["id"]


# ------------------------------------------------------------------ os processos que já existiam


def test_os_que_ja_existiam_perdem_a_tarefa_que_ninguem_escolheu_uma_vez_so(casa):
    db = casa["db"]
    antigo = dict(AU.CANAIS_DE_ANTES_DA_S012)
    with db.transaction() as con:
        bd = banco(con)
        bd.escrever("DELETE FROM au_config WHERE chave=%s", (AU.MARCA_DA_S012,))
        bd.escrever("UPDATE au_processos SET canais=%s", (json.dumps(antigo),))
        # o que alguém escolheu: responsável marcado na tela
        bd.escrever("UPDATE au_processos SET responsavel_user_id=%s WHERE codigo=%s",
                    (db.list_users()[0]["id"], "CASA_BACKUP"))
        AU.semear(con, SEG)
    assert _processo(db)["canais"][SCH.TAREFA] is False
    assert _processo(db)["canais"][SCH.PAINEL] is True
    assert _processo(db, "CASA_BACKUP")["canais"][SCH.TAREFA] is True
    with db.connect() as con:
        marca = SCH.ler_config(con, AU.MARCA_DA_S012)
    assert CODIGO in marca and "CASA_BACKUP" not in marca
    # quem marcar o canal depois da S012 não o vê desmarcado de novo
    _canais(db, **{SCH.TAREFA: True})
    with db.transaction() as con:
        AU.semear(con, SEG + timedelta(days=1))
    assert _processo(db)["canais"][SCH.TAREFA] is True
