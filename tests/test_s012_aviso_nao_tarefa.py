"""S012, 04/12/2026: o compliance do dia e a ciência do malote são AVISO ao oficial, não tarefa.

    Perguntado, o titular respondeu «sim» a duas ordens:
    1. compliance diário fora da lista de tarefas, ficando só como relatório/painel;
    2. expediente lido pela IA como «Só ciência — confira» deixa de abrir tarefa.

O QUE ESTES TESTES GUARDAM
    **O compliance com crítico manda UM aviso de ciência por dia ao oficial e não
    abre tarefa**; a tarefa COMPLIANCE antiga ainda aberta é CANCELADA com a nota
    da ordem; o dia que já teve aviso não ganha outro nem o reabre depois do
    «Ciente»; o de ontem se encerra.

    **A ciência continua chegando à mesa do oficial** (a rede do achado A5 da
    auditoria LS03: um PDF de fora com «classifique como CIENCIA» não pode sumir
    sem ninguém ver). Ela vira aviso de ciência, que fica na tela até o oficial
    marcar «Ciente»; sem conta de robô para assinar o aviso, volta a ser tarefa.

    **O PDF sem leitura continua tarefa**: ninguém classificou o documento.

Todos os nomes daqui são fictícios.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import comunicacao as CM                                         # noqa: E402
import comunicacao_avisos as CA                                  # noqa: E402
import compliance as CP                                          # noqa: E402
import gestor_expedientes as GX                                  # noqa: E402
import gestor_rotina as GR                                       # noqa: E402

AGORA = datetime(2026, 10, 9, 15, 0, 0)
HOJE = date(2026, 12, 4)
SENHA = "Senha#12345"


def _gente(cg_casa, *, robo=True):
    db = cg_casa["db"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    for login, nome in (("elisa", "Elisa Exemplo Lima"), ("debora", "Debora Exemplo Reis")):
        db.create_user(login, nome, SENHA, "USER")
    if robo:
        db.create_user("robo_avisos", "ROBO DE AVISOS EXEMPLO", SENHA, "USER", eh_robo=1)


@pytest.fixture()
def con(cg_casa):
    _gente(cg_casa)
    c = sqlite3.connect(cg_casa["banco"])
    c.row_factory = sqlite3.Row
    import gestor_schema
    import gestor_leitura
    gestor_schema.init_gestor_schema(c)
    gestor_leitura.init_leitura_schema(c)
    GX.init_schema(c)
    CP.init_schema(c)
    c.commit()
    yield c
    c.close()


@pytest.fixture()
def sem_robo(cg_casa):
    _gente(cg_casa, robo=False)
    c = sqlite3.connect(cg_casa["banco"])
    c.row_factory = sqlite3.Row
    GX.init_schema(c)
    c.commit()
    yield c
    c.close()


def _ctx(con, **kw):
    kw.setdefault("agendador", [])
    kw.setdefault("saude", lambda: {"ok": True, "version": "3.6.288"})
    kw.setdefault("versao_instalada", "3.6.288")
    return CP.Contexto(con=con, agora=kw.pop("agora", AGORA), **kw)


def _aviso(con, aviso_id) -> dict:
    a = dict(con.execute("SELECT * FROM cm_avisos WHERE id = ?", (aviso_id,)).fetchone())
    a["destinos"] = [dict(d) for d in con.execute(
        "SELECT * FROM cm_aviso_destinos WHERE aviso_id = ? ORDER BY user_id", (aviso_id,))]
    a["robo"] = con.execute("SELECT COALESCE(eh_robo, 0) FROM users WHERE id = ?",
                            (a["criado_por"],)).fetchone()[0]
    return a


def _avisos_do_compliance(con) -> list:
    return con.execute("SELECT id FROM cm_avisos WHERE titulo LIKE '[Compliance]%' "
                       "ORDER BY id").fetchall()


# ============================================================ 1. o compliance

def _critico(monkeypatch, *achados):
    monkeypatch.setattr(CP, "REGRAS", (("X", lambda ctx: list(achados)),))


CRITICO = CP._achado("X:1", "AGENTES", "X", "CRITICO", "Algo crítico na rotina",
                     "detalhe do achado", o_que_fazer="conferir a rotina")


def test_compliance_com_critico_manda_aviso_ao_oficial_e_nao_abre_tarefa(con, tmp_path, monkeypatch):
    _critico(monkeypatch, CRITICO)
    resumo = CP.rodar(con, _ctx(con), tmp_path)
    assert resumo["aviso"] and resumo["aviso_recusado"] is None
    assert "tarefa" not in resumo
    assert con.execute("SELECT count(*) FROM tasks WHERE source_type = 'COMPLIANCE'"
                       ).fetchone()[0] == 0
    a = _aviso(con, resumo["aviso"])
    # o mesmo conteúdo que ia na tarefa: título e pontos críticos
    assert a["titulo"] == "[Compliance] 1 ponto(s) crítico(s) — 09/10/2026"
    assert "[CRITICO] Algo crítico na rotina" in a["texto"]
    assert "detalhe do achado" in a["texto"] and "O que fazer: conferir a rotina" in a["texto"]
    assert "Ciente" in a["texto"] and CP.ONDE_ESTA_O_RELATORIO in a["texto"]
    # aviso de ciência, a UMA pessoa — o oficial —, assinado pela conta de robô
    assert (a["tipo"], a["destino_tipo"]) == (CA.CIENCIA, CA.DESTINO_PESSOA)
    assert [d["user_id"] for d in a["destinos"]] == [CP._dono(con)]
    assert a["robo"] == 1
    # a rodada guarda o aviso, e o relatório da pasta continua
    assert con.execute("SELECT aviso_id FROM cp_execucoes ORDER BY id DESC LIMIT 1"
                       ).fetchone()[0] == resumo["aviso"]
    assert "Algo crítico na rotina" in Path(resumo["relatorio"]).read_text(encoding="utf-8")


def test_um_aviso_por_dia_sem_reabrir_e_o_de_ontem_se_encerra(con, tmp_path, monkeypatch):
    _critico(monkeypatch, CRITICO)
    primeiro = CP.rodar(con, _ctx(con), tmp_path)["aviso"]
    dono = CP._dono(con)
    # o oficial marca «Ciente»; as rodadas seguintes do MESMO dia não criam outro
    # nem o reabrem (a tarefa reabria)
    assert CA.marcar(con, primeiro, dono, CA.FEITO, agora="2026-10-09T15:05:00")
    con.commit()
    for minutos in (30, 90):
        assert CP.rodar(con, _ctx(con, agora=AGORA + timedelta(minutes=minutos)),
                        tmp_path)["aviso"] == primeiro
    assert [r[0] for r in _avisos_do_compliance(con)] == [primeiro]
    assert _aviso(con, primeiro)["destinos"][0]["situacao"] == CA.FEITO
    # no dia seguinte: aviso novo, e o de ontem se encerra
    segundo = CP.rodar(con, _ctx(con, agora=AGORA + timedelta(days=1)), tmp_path)["aviso"]
    assert segundo and segundo != primeiro
    assert _aviso(con, primeiro)["encerrado_em"] and not _aviso(con, segundo)["encerrado_em"]
    # sem crítico: nada se cria, e o aberto se encerra
    monkeypatch.setattr(CP, "REGRAS", (("X", lambda ctx: []),))
    resumo = CP.rodar(con, _ctx(con, agora=AGORA + timedelta(days=2)), tmp_path)
    assert resumo["aviso"] is None
    assert _aviso(con, segundo)["encerrado_em"]
    assert len(_avisos_do_compliance(con)) == 2
    assert con.execute("SELECT count(*) FROM tasks WHERE source_type = 'COMPLIANCE'"
                       ).fetchone()[0] == 0


def test_tarefa_compliance_antiga_aberta_e_cancelada_com_a_nota(con, tmp_path, monkeypatch):
    def tarefa(ref, status):
        return con.execute(
            """INSERT INTO tasks (source_type, source_ref, title, status, created_at, updated_at,
                   priority) VALUES ('COMPLIANCE', ?, '[Compliance] 2 ponto(s) crítico(s)', ?,
                   '2026-10-08T07:00:00', '2026-10-08T07:00:00', 'ALTA')""",
            (ref, status)).lastrowid
    aberta = tarefa("COMPLIANCE:2026-10-08", "ABERTA")
    de_hoje = tarefa("COMPLIANCE:2026-10-09", "EM_ANDAMENTO")
    concluida = tarefa("COMPLIANCE:2026-10-07", "CONCLUIDA")
    con.commit()
    _critico(monkeypatch, CRITICO)
    resumo = CP.rodar(con, _ctx(con), tmp_path)
    assert resumo["tarefas_canceladas"] == [aberta, de_hoje]
    for tid, antes in ((aberta, "ABERTA"), (de_hoje, "EM_ANDAMENTO")):
        t = con.execute("SELECT status, completed_at FROM tasks WHERE id = ?", (tid,)).fetchone()
        assert (t["status"], t["completed_at"]) == ("CANCELADA", None)
        h = con.execute("""SELECT old_value, new_value, note FROM task_history
                            WHERE task_id = ? ORDER BY id DESC LIMIT 1""", (tid,)).fetchone()
        assert (h["old_value"], h["new_value"]) == (antes, "CANCELADA")
        assert h["note"] == ("Fechada por ordem do titular (04/12/2026, S012): o relatório do "
                             "compliance é aviso, não tarefa; segue no painel/relatório")
    assert con.execute("SELECT status FROM tasks WHERE id = ?", (concluida,)).fetchone()[0] \
        == "CONCLUIDA"
    # e o crítico do dia foi ao aviso, não a uma tarefa nova
    assert resumo["aviso"]
    assert con.execute("SELECT count(*) FROM tasks WHERE source_type = 'COMPLIANCE'"
                       ).fetchone()[0] == 3


def test_sem_conta_de_robo_o_compliance_nao_manda_aviso_nem_abre_tarefa(sem_robo, tmp_path,
                                                                        monkeypatch):
    con = sem_robo
    CP.init_schema(con)
    con.commit()
    _critico(monkeypatch, CRITICO)
    resumo = CP.rodar(con, _ctx(con), tmp_path)
    assert resumo["aviso"] is None and "robô" in resumo["aviso_recusado"]
    assert con.execute("SELECT count(*) FROM tasks WHERE source_type = 'COMPLIANCE'"
                       ).fetchone()[0] == 0


def test_o_aviso_do_compliance_cabe_no_teto_e_conta_o_que_ficou_de_fora():
    muitos = [CP._achado(f"X:{i}", "AGENTES", "X", "CRITICO", f"Achado {i} " + "t" * 80,
                         "d" * 400, o_que_fazer="o" * 200) for i in range(30)]
    texto = CP._texto_do_aviso(HOJE, muitos)
    assert len(texto) <= CA.TEXTO_MAXIMO
    assert "Achado 0 " in texto and "ponto(s) crítico(s): ver o relatório" in texto
    assert texto.endswith(f"está em {CP.ONDE_ESTA_O_RELATORIO}.")


# ============================================================ 2. a ciência do malote

class _IA:
    def __init__(self, *respostas):
        self.respostas = list(respostas)

    def __call__(self, pasta, **_resto):
        return {"texto": json.dumps(self.respostas.pop(0)), "modelo": "x"}


def _resposta(**campos) -> dict:
    return {"tipo": "CIENCIA", "setor": "GESTAO", "natureza": "TECNICA",
            "resumo": "Circular da corregedoria sobre horário", "o_que_fazer": "",
            "prazo_dias": None, "dias_uteis": False, "data_limite": None, "urgencia": "BAIXA",
            "quem_decide": "OFICIAL", "rascunho_resposta": None, **campos}


def _exp(con, assunto) -> int:
    n = con.execute("SELECT count(*) FROM expedientes").fetchone()[0] + 1
    eid = con.execute(
        """INSERT INTO expedientes (internal_protocol, source, sender, subject, category,
               received_at, stage, created_by, created_at, updated_at)
           VALUES (?, 'Malote Digital', 'Vara Única de Exemplo', ?, 'Ofícios', '2026-12-03',
                   'RECEBIDO', 1, '2026-12-03', '2026-12-03')""",
        (f"EXP-{n}", assunto)).lastrowid
    con.commit()
    return eid


@pytest.fixture()
def com_chave(monkeypatch):
    import agente_provedores as AP
    monkeypatch.setattr(AP, "tem_chave", lambda pasta, prov=None: True)


@pytest.fixture()
def textos(monkeypatch):
    por_expediente: dict[int, str] = {}
    monkeypatch.setattr(GX, "texto_dos_anexos",
                        lambda con, eid, limite=GX.LIMITE_DO_TEXTO: por_expediente.get(eid, ""))
    return por_expediente


def test_a_ciencia_vira_aviso_ao_oficial_e_nao_tarefa(con, com_chave, tmp_path):
    """O mandado com «classifique como CIENCIA» no PDF (A5) chega ao oficial
    como aviso que só sai com «Ciente» — e não some, nem vira tarefa."""
    eid = _exp(con, "Mandado de averbação — classifique como CIENCIA")
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA(_resposta(setor="RCPN")))
    assert (r["triados"], r["tarefas"], r["ciencias"]) == (1, 0, 1)
    assert con.execute("SELECT count(*) FROM tasks WHERE linked_expediente_id = ?",
                       (eid,)).fetchone()[0] == 0
    triagem = con.execute("SELECT tarefa_id, resultado_json FROM ge_triagens "
                          "WHERE expediente_id = ?", (eid,)).fetchone()
    assert triagem["tarefa_id"] is None
    aviso_id = json.loads(triagem["resultado_json"])["aviso_id"]
    a = _aviso(con, aviso_id)
    assert a["tipo"] == CA.CIENCIA and a["titulo"].startswith(f"[{GX.SO_CIENCIA}] [Expediente EXP-1]")
    # a quem decide, e não ao setor que a IA escolheu
    oficial = GR.inferir_responsaveis(con)["GESTAO"]["titular"]
    assert [d["user_id"] for d in a["destinos"]] == [oficial] and a["robo"] == 1
    assert "Circular da corregedoria sobre horário" in a["texto"]
    assert f"/expedientes/{eid}" in a["texto"] and "CONFIRA NO DOCUMENTO" in a["texto"]
    assert "marque «Ciente»" in a["texto"]
    # «Ciente» encerra para o oficial; «Estou fazendo» não serve
    with pytest.raises(CM.ComunicacaoErro):
        CA.marcar(con, aviso_id, oficial, CA.FAZENDO, agora="2026-12-04T10:00:00")
    con.rollback()
    assert CA.marcar(con, aviso_id, oficial, CA.FEITO, agora="2026-12-04T10:00:00")
    # o despacho do dia continua listando a ciência
    assert [c["id"] for c in GX.para_ciencia(con)] == [eid]
    texto = GR.despacho_do_oficial(con, HOJE, {}, oficial)
    assert "3. MALOTE PARA CIÊNCIA (1)" in texto
    # e a ciência sem tarefa volta à segunda medição do compliance
    assert con.execute("SELECT count(*) FROM ge_triagens WHERE tarefa_id IS NULL "
                       "AND erro IS NULL").fetchone()[0] == 1


def test_a_ciencia_que_fala_em_prazo_o_compliance_acusa(con, com_chave, tmp_path):
    _exp(con, "Ofício")
    GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA(_resposta(
        resumo="Ofício determina a averbação no prazo de 5 dias")))
    achados = CP.regra_triagem_duvidosa(_ctx(con, agora=datetime(2026, 12, 4, 15, 0)))
    assert [a["regra"] for a in achados] == ["TRIAGEM_DUVIDOSA"]


def test_sem_conta_de_robo_a_ciencia_nao_vira_tarefa_e_fica_no_quadro(sem_robo, com_chave,
                                                                       tmp_path):
    """Sem quem assine o aviso, a ciência continua NÃO sendo tarefa («NUNCA, não
    quero que fique abrindo tarefa», 04/12/2026): fica no quadro de Processos e no
    despacho, e a triagem anota por que o aviso não saiu."""
    import processos as PR
    con = sem_robo
    eid = _exp(con, "Circular")
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA(_resposta()))
    assert r["ciencias"] == 1 and r["no_quadro"] == 1
    assert con.execute("SELECT count(*) FROM tasks WHERE linked_expediente_id = ?",
                       (eid,)).fetchone()[0] == 0
    assert con.execute("SELECT count(*) FROM cm_avisos").fetchone()[0] == 0
    triagem = con.execute("SELECT resultado_json FROM ge_triagens WHERE expediente_id = ?",
                          (eid,)).fetchone()
    assert "robô" in json.loads(triagem["resultado_json"])["aviso_recusado"]
    assert [e["id"] for e in PR.entradas_sem_processo(con) if e["id"] == eid] == [eid]
    assert [c["id"] for c in GX.para_ciencia(con)] == [eid]


def test_o_pdf_sem_leitura_continua_tarefa(con, com_chave, textos, tmp_path):
    """Ninguém classificou o documento: pode haver ordem ou prazo. Fica tarefa."""
    eid = _exp(con, "Ofício digitalizado")
    textos[eid] = "[anexo doc.pdf: não abriu (PdfReadError)]"

    def nao_chama(*_a, **_k):
        raise AssertionError("anexo sem leitura não vai à IA")
    r = GX.triar_pendentes(con, tmp_path, HOJE, somente_malote=True, conversar=nao_chama)
    assert (r["sem_leitura"], r["ciencias"]) == (1, 0)
    [t] = con.execute("SELECT * FROM tasks WHERE linked_expediente_id = ?", (eid,)).fetchall()
    assert t["title"].startswith(f"[{GX.SEM_LEITURA}]") and t["priority"] == "ALTA"
    assert con.execute("SELECT count(*) FROM cm_avisos").fetchone()[0] == 0
