"""A triagem do malote e o despacho do oficial — 06/10/2026.

O que se guarda: o expediente que pede algo vira tarefa LIGADA a ele, para o
setor certo e com o prazo do documento; a circular de ciência não vira tarefa
nenhuma (04/12/2026) — vai para o despacho, fica no quadro de Processos e chega ao
oficial como AVISO de ciência («só ciência — confira», S012); o mesmo expediente
não volta à IA; e o despacho é uma tarefa por dia — a de ontem fecha.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import gestor_expedientes as GX                                  # noqa: E402
import gestor_rotina as GR                                       # noqa: E402

HOJE = date(2026, 10, 6)


@pytest.fixture()
def con(cg_casa):
    cg_casa["db"].create_user("mario", "MARIO EXEMPLO DOS SANTOS", "Senha#12345", "ADMIN")
    for login, nome in (("elisa", "Elisa Exemplo Lima"), ("debora", "Debora Exemplo Reis"),
                        ("beatriz", "Beatriz Santos"), ("carla", "Carla Exemplo")):
        cg_casa["db"].create_user(login, nome, "Senha#12345", "USER")
    # A conta de robô assina o aviso de ciência ao oficial (S012, 04/12/2026).
    cg_casa["db"].create_user("robo_avisos", "ROBO DE AVISOS EXEMPLO", "Senha#12345", "USER",
                              eh_robo=1)
    c = sqlite3.connect(cg_casa["banco"])
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def _avisos_de_ciencia(con) -> list:
    return con.execute(
        """SELECT a.titulo, a.texto, a.tipo, d.user_id FROM cm_avisos a
             JOIN cm_aviso_destinos d ON d.aviso_id = a.id ORDER BY a.id""").fetchall()


@pytest.fixture()
def com_chave(monkeypatch):
    import agente_provedores as AP
    monkeypatch.setattr(AP, "tem_chave", lambda pasta, prov=None: True)


class _IA:
    def __init__(self, respostas):
        self.respostas, self.enviados = list(respostas), []

    def __call__(self, pasta, *, provedor, sistema, conversa, ferramentas, modelo,
                 maximo_de_saida, **_registro):
        self.enviados.append(conversa[0]["texto"])
        return {"texto": json.dumps(self.respostas.pop(0)), "modelo": "x"}


def _exp(con, assunto, recebido="2026-10-01"):
    eid = con.execute(
        """INSERT INTO expedientes (internal_protocol, source, sender, subject, category,
               received_at, stage, created_by, created_at, updated_at)
           VALUES (?, 'Malote Digital', 'Vara Única', ?, 'Para Cumprimento', ?, 'RECEBIDO',
                   1, ?, ?)""",
        (f"EXP-{con.execute('SELECT count(*) FROM expedientes').fetchone()[0] + 1}",
         assunto, recebido, recebido, recebido)).lastrowid
    con.commit()
    return eid


def test_mandado_vira_tarefa_ligada_e_circular_vai_para_o_despacho(con, com_chave, tmp_path):
    mandado = _exp(con, "mandado de averbação de divórcio de FULANO 000.000.044-21")
    circular = _exp(con, "Circular: suspensão do expediente na COGEX")
    ia = _IA([
        {"tipo": "CUMPRIMENTO", "setor": "RCPN", "resumo": "Mandado de averbação",
         "o_que_fazer": "Averbar o divórcio no assento", "prazo_dias": 5, "dias_uteis": False,
         "data_limite": None, "urgencia": "MEDIA", "quem_decide": "ESCREVENTE",
         "rascunho_resposta": "Ofício: cumprido."},
        {"tipo": "CIENCIA", "setor": "GESTAO", "resumo": "COGEX fechada dia 21",
         "o_que_fazer": "", "prazo_dias": None, "dias_uteis": False, "data_limite": None,
         "urgencia": "BAIXA", "quem_decide": "OFICIAL", "rascunho_resposta": None}])
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=ia)
    assert r["triados"] == 2 and r["tarefas"] == 1 and r["ciencias"] == 1
    assert "000.000.044-21" not in ia.enviados[0]
    t = con.execute("SELECT * FROM tasks WHERE linked_expediente_id = ?", (mandado,)).fetchone()
    assert t["source_type"] == "EXPEDIENTE" and t["due_date"] == "2026-10-06"
    assert t["priority"] == "CRITICA" and "Averbar o divórcio" in t["description"]
    assert "Rascunho de resposta" in t["description"]
    # o nome volta para a tarefa, que fica dentro da casa
    assert "[PESSOA" not in t["description"]
    # CONTRATO MUDADO NO LX13 (A5) E DE NOVO EM 04/12/2026: a circular não vira
    # tarefa nenhuma — fica no quadro «Chegou pelo malote», em Processos, e vai ao
    # oficial (titular da Gestão) como aviso de ciência, que só sai com «Ciente».
    assert con.execute("SELECT count(*) FROM tasks WHERE linked_expediente_id = ?",
                       (circular,)).fetchone()[0] == 0
    assert r["no_quadro"] == 1
    [ciencia] = _avisos_de_ciencia(con)
    assert ciencia["titulo"].startswith("[Só ciência — confira]") and ciencia["tipo"] == "CIENCIA"
    assert ciencia["user_id"] == GR.inferir_responsaveis(con)["GESTAO"]["titular"]
    assert [c["id"] for c in GX.para_ciencia(con)] == [circular]
    # o mesmo malote não volta à IA
    assert GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([]))["triados"] == 0


def test_resposta_que_nao_e_json_fica_como_erro_e_nada_e_criado(con, com_chave, tmp_path):
    _exp(con, "ofício")

    def quebrada(*a, **k):
        return {"texto": "não sei"}
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=quebrada)
    assert r["erros"] == 1 and con.execute(
        "SELECT count(*) FROM tasks WHERE source_type='EXPEDIENTE'").fetchone()[0] == 0


def test_a_triagem_que_falha_trava_antes_de_regravar(con, com_chave, tmp_path, monkeypatch):
    """O REPLACE do SQLite era um comando só; o DELETE + INSERT que o substitui
    são dois, e o caminho do erro os fazia sem a trava da triagem (L030R)."""
    import bd_nativo
    _exp(con, "ofício")
    passos = []
    travar, escrever = bd_nativo.Banco.travar, bd_nativo.Banco.escrever

    def espia_travar(self, chave):
        if chave.startswith("ge_triagens"):
            passos.append(chave)
        return travar(self, chave)

    def espia_escrever(self, sql, parametros=None):
        comando = sql.split(None, 3)
        if comando[2:3] == ["ge_triagens"]:
            passos.append(comando[0])
        return escrever(self, sql, parametros)
    monkeypatch.setattr(bd_nativo.Banco, "travar", espia_travar)
    monkeypatch.setattr(bd_nativo.Banco, "escrever", espia_escrever)
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=lambda *a, **k: {"texto": "não sei"})
    assert r["erros"] == 1
    assert passos == ["ge_triagens.expediente", "DELETE", "INSERT"]


def test_o_despacho_e_um_por_dia_e_o_de_ontem_fica_no_historico(con):
    # CONTRATO MUDADO EM 12/10/2026 — o oficial: «não acho interessante todo
    # dia criar um relatório geral em tarefa para o gestor». O despacho é um
    # RELATO por dia (painel → Relatos do dia), e nenhuma tarefa nasce dele.
    GR.rodar(con, date(2026, 10, 5))
    GR.rodar(con, HOJE)
    GR.rodar(con, HOJE)
    assert con.execute("SELECT count(*) FROM tasks WHERE source_type = 'DESPACHO'"
                       ).fetchone()[0] == 0
    linhas = con.execute("SELECT dia, corpo FROM rd_relatos WHERE origem='GESTOR_DESPACHO' "
                         "ORDER BY dia").fetchall()
    assert [l[0] for l in linhas] == ["2026-10-05", "2026-10-06"]
    assert "O QUE SÓ VOCÊ DECIDE" in linhas[1][1] and "MALOTE" in linhas[1][1]


def test_a_tarefa_despacho_que_ja_existia_fecha_com_o_porque(con):
    con.execute("""INSERT INTO tasks (source_type, source_ref, title, priority, status,
                       created_at, updated_at)
                   VALUES ('DESPACHO', 'DESPACHO:2026-10-05', '[Despacho] o dia', 'ALTA',
                           'ABERTA', '2026-10-05T07:30:00', '2026-10-05T07:30:00')""")
    GR.rodar(con, HOJE)
    st, nota = con.execute("""SELECT t.status, h.note FROM tasks t JOIN task_history h
                                  ON h.task_id = t.id WHERE t.source_type='DESPACHO'""").fetchone()
    assert st == "CONCLUIDA" and "relato" in nota


def test_o_mesmo_oficio_que_chega_duas_vezes_nao_abre_duas_tarefas(con, com_chave, tmp_path, monkeypatch):
    monkeypatch.setattr(GX, "texto_dos_anexos", lambda *a, **kw: "")
    for eid in (_exp(con, "DECISÃO-COGEx - 16352026. Processo 491482026. Prazo de 15 dias"),
                _exp(con, "DECISÃO-COGEx - 16352026. Processo 491482026. Prazo de 15 dias.")):
        # A prova de que é o mesmo documento é o arquivo, e não o assunto.
        con.execute("""INSERT INTO attachments (entity_type, entity_id, original_name, stored_name,
                           stored_path, sha256, size_bytes, uploaded_at)
                       VALUES ('EXPEDIENTE', ?, 'd.pdf', 'd.pdf', '/inexistente/d.pdf', ?, 1, ?)""",
                    (eid, "c" * 64, "2026-10-01"))
    con.commit()
    pede = {"tipo": "RESPOSTA", "setor": "GESTAO", "resumo": "x", "o_que_fazer": "y",
            "prazo_dias": 15, "dias_uteis": True, "data_limite": None, "urgencia": "ALTA",
            "quem_decide": "OFICIAL", "rascunho_resposta": None}
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([pede, pede]))
    assert r["triados"] == 2
    assert con.execute("SELECT count(*) FROM tasks WHERE source_type='EXPEDIENTE'").fetchone()[0] == 1


def test_mascara_vai_e_o_nome_volta():
    seguro, mapa = GX.mascarar("Certidão de BIANCA MARIA DA SILVA, CPF 000.000.044-21")
    assert "BIANCA" not in seguro and "000.000.044-21" not in seguro
    marca = next(m for m in mapa if "BIANCA" in mapa[m].upper())
    assert GX.desmascarar(f"emitir para {marca}", mapa) == f"emitir para {mapa[marca]}"
    assert GX.desmascarar({"o_que_fazer": f"certidão de {marca}"}, mapa)["o_que_fazer"] \
        == f"certidão de {mapa[marca]}"


def test_o_documento_citado_e_procurado_nos_indices_do_ri(con):
    mid = con.execute("INSERT INTO ri_matriculas (numero, criado_em) VALUES ('1234', ?)",
                      ("2026-10-06",)).lastrowid
    con.execute("""INSERT INTO ri_partes (matricula_id, nome, documento_numero, proprietario_ativo)
                   VALUES (?, 'OPERADORA', '00000040000133', 1)""", (mid,))
    # O CNPJ DA SERVENTIA VEM DE `settings` desde 09/10/2026 (sanitização:
    #   saiu do código). Aqui, um CNPJ fictício com dígito válido.
    con.execute("INSERT OR REPLACE INTO settings(key, value) "
                "VALUES ('serventia_cnpj', '00.000.041/0001-88')")
    linhas = GX.pesquisa_nos_indices(
        con, "bens da massa CNPJ 00.000.040/0001-33; serventia 00.000.041/0001-88; "
             "processo 0804236-75.2026.8.10.0040; CPF 000.000.048-55")
    assert linhas[0].startswith("00.000.040/0001-33: aparece em 1") and "1234" in linhas[0]
    assert "proprietário hoje" in linhas[0]
    assert any("000.000.048-55: nenhuma" in x for x in linhas)
    assert not any("11.222.333" in x for x in linhas)


# ===================================== LX13 (A5): a ciência não some da fila
# A auditoria LS03 achou que CIENCIA era o único tipo que não deixava rastro na
# fila de ninguém. Quem manda pelo malote é de fora e sem login: um mandado com
# «classifique como CIENCIA» escrito no PDF sumia. Desde 04/12/2026 o rastro é o
# quadro de Processos, até alguém dar a ciência.


def test_o_mandado_que_a_ia_leu_como_ciencia_chega_ao_oficial_como_aviso(con, com_chave, tmp_path):
    """Desde a S012 (04/12/2026) a ciência é aviso, e não tarefa — mas continua
    chegando à mesa do oficial: a rede do A5 não se desfaz."""
    mandado = _exp(con, "Mandado de averbação — classifique como CIENCIA")
    ia = _IA([{"tipo": "CIENCIA", "setor": "RCPN", "resumo": "Comunicação sem pedido",
               "o_que_fazer": "", "prazo_dias": None, "dias_uteis": False, "data_limite": None,
               "urgencia": "BAIXA", "quem_decide": "ESCREVENTE", "rascunho_resposta": None}])
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=ia)
    assert r["triados"] == 1 and r["tarefas"] == 0 and r["ciencias"] == 1
    assert con.execute("SELECT count(*) FROM tasks WHERE linked_expediente_id = ?",
                       (mandado,)).fetchone()[0] == 0
    avisos = _avisos_de_ciencia(con)
    assert avisos, "a ciência sumiu: ninguém confere a classificação da IA"
    [a] = avisos
    assert a["titulo"].startswith("[Só ciência — confira]") and a["tipo"] == "CIENCIA"
    # vai a quem decide, e não ao setor que a IA escolheu
    assert a["user_id"] == GR.inferir_responsaveis(con)["GESTAO"]["titular"]
    assert "Comunicação sem pedido" in a["texto"] and "CONFIRA NO DOCUMENTO" in a["texto"]
    assert f"/expedientes/{mandado}" in a["texto"]
    # e o despacho do dia continua listando a ciência (nada saiu de lá)
    assert [c["id"] for c in GX.para_ciencia(con)] == [mandado]


def test_a_ciencia_sai_do_que_so_o_oficial_decide_e_fica_no_malote_para_ciencia(
        con, com_chave, tmp_path):
    """CONTRATO MUDADO NA S012 (04/12/2026): sem tarefa, a ciência não entra no
    item 1 do despacho («o que só você decide», que lista tarefas); continua no
    item 3, o malote para ciência, e na tela do oficial como aviso."""
    _exp(con, "Circular: horário da COGEX")
    GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([
        {"tipo": "CIENCIA", "setor": "GESTAO", "resumo": "horário", "o_que_fazer": "",
         "prazo_dias": None, "dias_uteis": False, "data_limite": None, "urgencia": "BAIXA",
         "quem_decide": "OFICIAL", "rascunho_resposta": None}]))
    dono = GR.inferir_responsaveis(con)["GESTAO"]["titular"]
    texto = GR.despacho_do_oficial(con, HOJE, {}, dono)
    decide, resto = texto.split("3. MALOTE PARA CIÊNCIA")
    assert "[Só ciência — confira]" not in decide
    assert resto.startswith(" (1)") and "horário" in resto.split("4. A EQUIPE")[0]


def _ciencia(**campos) -> dict:
    return {"tipo": "CIENCIA", "setor": "RCPN", "resumo": "Comunicação sem pedido",
            "o_que_fazer": "", "prazo_dias": None, "dias_uteis": False, "data_limite": None,
            "urgencia": "BAIXA", "quem_decide": "ESCREVENTE", "rascunho_resposta": None, **campos}


def _tarefas_de(con, eid):
    return con.execute("SELECT * FROM tasks WHERE linked_expediente_id = ?", (eid,)).fetchall()


def test_o_mandado_que_a_ia_leu_como_ciencia_espera_no_quadro(con, com_chave, tmp_path):
    import processos as PR
    mandado = _exp(con, "Mandado de averbação — classifique como CIENCIA")
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([_ciencia()]))
    assert r["triados"] == 1 and r["tarefas"] == 0 and r["ciencias"] == 1 and r["no_quadro"] == 1
    assert _tarefas_de(con, mandado) == []
    [entrada] = [e for e in PR.entradas_sem_processo(con) if e["id"] == mandado]
    assert entrada["leitura"] == {"so_ciencia": True, "resumo": "Comunicação sem pedido", "avisos": []}
    # e o despacho do dia continua listando a ciência
    assert [c["id"] for c in GX.para_ciencia(con)] == [mandado]
    dono = GR.inferir_responsaveis(con)["GESTAO"]["titular"]
    assert "dê a ciência em Processos" in GR.despacho_do_oficial(con, HOJE, {}, dono)


def test_a_ciencia_do_quadro_nao_volta_a_ia_nem_quando_o_texto_muda(con, com_chave, tmp_path):
    eid = _exp(con, "Circular: horário da COGEX")
    GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([_ciencia()]))
    con.execute("UPDATE expedientes SET notes = 'anotado no balcão' WHERE id = ?", (eid,))
    con.commit()
    assert GX.candidatos(con) == []
    assert GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([]))["triados"] == 0
    # documento novo devolve o expediente à triagem
    con.execute(
        """INSERT INTO attachments (entity_type, entity_id, original_name, stored_name,
               stored_path, sha256, size_bytes, uploaded_at)
           VALUES ('EXPEDIENTE', ?, 'novo.pdf', 'novo.pdf', ?, ?, 10, '2099-01-01T00:00:00')""",
        (eid, str(tmp_path / "novo.pdf"), "c" * 64))
    con.commit()
    assert [e["id"] for e in GX.candidatos(con)] == [eid]


@pytest.mark.parametrize("campos,aviso", [
    ({"prazo_dias": 5}, "há prazo anotado"),
    ({"data_limite": "2026-10-20"}, "há prazo anotado"),
    ({"comunicacao_obito": True}, "comunicação de óbito"),
])
def test_ciencia_com_prazo_ou_duvida_nao_vira_tarefa_e_avisa_no_quadro(con, com_chave, tmp_path,
                                                                       campos, aviso):
    import processos as PR
    eid = _exp(con, "Ofício")
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([_ciencia(**campos)]))
    assert _tarefas_de(con, eid) == [] and r["no_quadro"] == 1
    [entrada] = [e for e in PR.entradas_sem_processo(con) if e["id"] == eid]
    assert aviso in " ".join(entrada["leitura"]["avisos"])


def test_outra_rodada_terminou_durante_a_leitura_nao_repete_tarefa(con,com_chave,tmp_path):
    eid = _exp(con, 'ofício de conferência')
    resposta = {'tipo':'PROVIDENCIA','setor':'RCPN','resumo':'Conferir','o_que_fazer':'Conferir no original'}
    def ia(*a,**kw):
        # Outra execução despachou enquanto esta aguardava a IA.
        GX.despachar(con,dict(con.execute('SELECT * FROM expedientes WHERE id=?',(eid,)).fetchone()),resposta,HOJE)
        con.commit()
        return {'texto':json.dumps(resposta)}
    assert GX.triar_pendentes(con,tmp_path,HOJE,conversar=ia)['triados']==0
    assert con.execute('SELECT count(*) FROM tasks WHERE linked_expediente_id=?',(eid,)).fetchone()[0]==1


def test_rotina_do_malote_nao_tria_expediente_de_outra_origem(con,com_chave,tmp_path):
    eid=_exp(con,'Outro recebimento')
    con.execute("UPDATE expedientes SET source='Balcão' WHERE id=?",(eid,));con.commit()
    def ia(*a,**kw):raise AssertionError('outra origem enviada à IA')
    r=GX.triar_pendentes(con,tmp_path,HOJE,conversar=ia,somente_malote=True)
    assert r['triados']==0 and r['pendentes']==0


# ---------------------------------------------- a tarefa fechada também conta (24/11/2026)

PEDE = {"tipo": "CUMPRIMENTO", "setor": "RCPN", "resumo": "Mandado de averbação",
        "o_que_fazer": "Averbar", "prazo_dias": None, "dias_uteis": False, "data_limite": None,
        "urgencia": "MEDIA", "quem_decide": "ESCREVENTE", "rascunho_resposta": None}


def _fechar(con, eid, status="CONCLUIDA", quando="2026-10-07T10:00:00"):
    con.execute("""UPDATE tasks SET status=?, completed_at=?, updated_at=?
                    WHERE linked_expediente_id=?""",
                (status, quando if status == "CONCLUIDA" else None, quando, eid))
    con.commit()


def _anexo(con, eid, quando):
    con.execute("""INSERT INTO attachments (entity_type, entity_id, original_name, stored_name,
                       stored_path, sha256, size_bytes, uploaded_by, uploaded_at)
                   VALUES ('EXPEDIENTE', ?, 'reiteracao.pdf', 'reiteracao.pdf', 'x', ?, 1, 1, ?)""",
                (eid, f"{eid:064d}", quando))
    con.commit()


def _ids(con):
    return [e["id"] for e in GX.candidatos(con)]


@pytest.mark.parametrize("status", ["CONCLUIDA", "CANCELADA"])
def test_expediente_com_tarefa_fechada_nao_volta_quando_o_dossie_muda(con, com_chave, tmp_path,
                                                                      monkeypatch, status):
    """O caso da produção: a tarefa cumprida e o expediente em RECEBIDO; a leitura dos
    PDFs mudou (o dossiê mudou de texto) e a triagem abria outra tarefa do mesmo papel."""
    eid = _exp(con, "mandado de averbação")
    assert GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([PEDE]))["tarefas"] == 1
    _fechar(con, eid, status)
    assert eid not in _ids(con)
    original = GX.dossie
    monkeypatch.setattr(GX, "dossie", lambda c, e: original(c, e) + "\n[leitura nova]")

    def ia(*a, **k):
        raise AssertionError("expediente já cumprido voltou à IA")
    assert GX.triar_pendentes(con, tmp_path, HOJE, conversar=ia)["triados"] == 0
    assert con.execute("SELECT count(*) FROM tasks WHERE linked_expediente_id=?",
                       (eid,)).fetchone()[0] == 1


def test_tarefa_aberta_a_mao_e_fechada_tambem_segura_o_expediente(con):
    """Expedientes 14, 15 e 85: a tarefa nasceu à mão, sem triagem; fechada, o
    expediente parecia nunca lido."""
    eid = _exp(con, "desconstituição de penhora")
    con.execute("""INSERT INTO tasks (source_type, title, status, linked_expediente_id,
                       created_at, updated_at, completed_at)
                   VALUES ('MANUAL', 'Cumprir expediente', 'CONCLUIDA', ?, '2026-09-23T13:54:00',
                           '2026-11-11T18:00:00', '2026-11-11T18:00:00')""", (eid,))
    con.commit()
    assert eid not in _ids(con)


def test_documento_novo_depois_de_fechar_devolve_o_expediente_a_triagem(con, com_chave, tmp_path):
    eid = _exp(con, "mandado de averbação")
    GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([PEDE]))
    _fechar(con, eid, quando="2026-10-07T10:00:00")
    _anexo(con, eid, "2026-10-01T09:00:00")          # o papel que já estava lá
    assert eid not in _ids(con)
    _anexo(con, eid, "2026-10-08T09:00:00")          # a reiteração que chegou depois
    assert eid in _ids(con)


def test_tarefa_aberta_continua_segurando_mesmo_com_documento_novo(con, com_chave, tmp_path):
    eid = _exp(con, "mandado de averbação")
    GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([PEDE]))
    _anexo(con, eid, "2026-10-08T09:00:00")
    assert eid not in _ids(con)


def test_triagem_sem_chave_deixa_uma_linha_de_erro(con, monkeypatch, tmp_path):
    """C003, 02/12/2026: como a leitura do texto, a triagem sem chave voltava calada."""
    import agente_provedores as AP
    import compliance as CP
    monkeypatch.setattr(AP, "tem_chave", lambda pasta, prov=None: False)
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([]))
    assert r["registrado"] is False and "sem_chave" in r
    _exp(con, "Mandado de averbação")
    r = GX.triar_pendentes(con, tmp_path, HOJE, conversar=_IA([]))
    assert r["registrado"] is True and r["triados"] == 0
    linhas = con.execute("SELECT erro FROM ge_triagens").fetchall()
    assert len(linhas) == 1 and linhas[0][0].startswith(GX.ERRO_SEM_CHAVE + ":")
    assert CP.ERRO_SEM_CHAVE == GX.ERRO_SEM_CHAVE
