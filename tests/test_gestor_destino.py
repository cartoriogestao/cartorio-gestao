"""Para onde vai cada regra do gestor — e a checklist do dia só com a TI e o admin.

Pedido do oficial em 25/11/2026 (G007): «limpar o checklist do dia e deixar
apenas tarefas que podem ser feitas pela TI ou por admin [...] Digitalizacao so
pode ser feito por quem esta no cartorio, ou seja, os escreventes». Os testes
provam:

  * a tabela `gestor_destino.DESTINO` classifica TODA regra que o gestor rotula,
    com destino conhecido e motivo; regra nova fica na checklist;
  * as cargas das centrais ficam com a TI; a digitalização vai ao escrevente;
  * nenhuma regra de escrevente fica sem tarefa (P1 do G007, «pode» do titular);
  * a checklist só lista TI_ADMIN; o de escrevente sai, aparece no quadro «Fora
    da checklist» com a tarefa do gestor; o débito passado, à parte (compliance);
  * a COR OFICIAL não muda: o semáforo conta os achados de todos os destinos;
  * S012 (ordem do titular de 04/12/2026): aviso não vira tarefa — só o grupo
    de escrevente (ou a gratuidade indeferida) com achado que pede ato; a
    tarefa que virou aviso fecha com a nota verdadeira e não reabre.

Datas fixas: terça 10/11/2026 é «hoje». Dados inventados.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import conformidade as CF                     # noqa: E402
import gestor_checklist as CK                 # noqa: E402
import gestor_destino as GDS                  # noqa: E402
import gestor_rotina as GR                    # noqa: E402
from bd_nativo import banco                   # noqa: E402

HOJE = date(2026, 11, 10)


def _rodada_de_hoje(db) -> None:
    hoje = date.today().isoformat()
    with db.transaction() as con:
        banco(con).escrever(
            "INSERT INTO ge_execucoes(iniciada_em, terminada_em, hoje, erro) "
            "VALUES (%s,%s,%s,%s)", (hoje + "T07:30:00", hoje + "T07:35:00", hoje, None))


def _achado(db, chave, regra, gravidade, setor, titulo="Achado de teste") -> None:
    visto = date.today().isoformat() + "T07:30:00"
    with db.transaction() as con:
        banco(con).escrever(
            "INSERT INTO ge_achados(chave, regra, gravidade, setor, titulo, prazo, "
            "primeiro_visto_em, ultimo_visto_em, resolvido_em) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (chave, regra, gravidade, setor, titulo, None, visto, visto, None))


def _tarefa(db, ref, titulo="Tarefa do gestor", status="ABERTA") -> int:
    with db.transaction() as con:
        return banco(con).escrever(
            "INSERT INTO tasks (source_type, source_ref, title, status, priority, "
            "created_at, updated_at) VALUES ('GESTOR', %s, %s, %s, 'ALTA', %s, %s) "
            "RETURNING id",
            (ref, titulo, status, "2026-11-10T07:30:00", "2026-11-10T07:30:00"))[0]["id"]


# ------------------------------------------------------------ a tabela


def test_toda_regra_do_gestor_tem_destino_e_motivo():
    faltam = sorted(set(GR.ROTULOS) - set(GDS.DESTINO))
    assert faltam == [], f"regra do gestor sem destino na tabela: {faltam}"
    for regra, (destino, motivo) in GDS.DESTINO.items():
        assert destino in GDS.DESTINOS, regra
        assert motivo.strip(), regra
    assert set(GDS.ROTULO_DO_DESTINO) == set(GDS.DESTINOS)


def test_regra_que_a_tabela_nao_conhece_fica_na_checklist():
    assert GDS.destino("REGRA_QUE_NASCEU_ONTEM") == GDS.TI_ADMIN
    assert GDS.destino(None) == GDS.TI_ADMIN
    assert GDS.destino("sirc") == GDS.TI_ADMIN          # caixa não importa


def test_as_centrais_ficam_com_a_ti_e_a_digitalizacao_vai_ao_escrevente():
    # 13/10/2026: «as centrais e cargas automático [...] eu vou centralizar elas
    # com envio automático por agentes» — e 25/11/2026: a checklist é delas.
    # (a carga inicial e o acervo inteiro do ONR são débito passado; nenhuma é do escrevente)
    for regra in GR.REGRAS_DAS_CENTRAIS:
        assert GDS.destino(regra) != GDS.ESCREVENTE, regra
    for regra in ("SIRC", "CRC", "CENSEC", "DOI", "IBGE", "OBITO_MENSAL", "CARGAS_RCPN_PRONTA",
                  "ONR_ENVIO_FALHOU"):
        assert GDS.destino(regra) == GDS.TI_ADMIN, regra
    for regra in ("BACKUP", "DISCO", "IDENTIDADE_DOS_ROBOS",
                  "CAIXA_PRONTO_PARA_VISTO", "PLD_COAF"):
        assert GDS.destino(regra) == GDS.TI_ADMIN, regra
    # A006 (26/11/2026): o CNIB roda sozinho; quando para, quem avisa é a faixa.
    assert GDS.destino("CNIB_PARADO") == GDS.AVISO
    # «Digitalizacao so pode ser feito por quem esta no cartorio»
    for regra in ("DIGITALIZACAO_DA_FICHA", "DIGITALIZACAO_ATRASADA", "CAIXA_DO_DIA_ABERTO",
                  "RCPN_ANOTACAO", "NOTAS_PDF", "PRENOTACAO_VENCIDA", "PROTESTO_TITULO_PARADO"):
        assert GDS.destino(regra) == GDS.ESCREVENTE, regra
    for regra in ("ONR_ACERVO_DECISAO", "ONR_CARGA_INICIAL", "PROTESTO_ANTES_DO_CORTE"):
        assert GDS.destino(regra) == GDS.COMPLIANCE, regra


def test_toda_regra_de_escrevente_vira_tarefa():
    """P1 do G007 («pode» do titular, 25/11/2026): fora da checklist e sem
    tarefa, o achado do escrevente não chegaria a ninguém."""
    escrevente = {r for r, (d, _) in GDS.DESTINO.items() if d == GDS.ESCREVENTE}
    assert not escrevente & GR.REGRAS_SEM_TAREFA
    for regra in ("DIGITALIZACAO_DA_FICHA", "CAIXA_DO_DIA_ABERTO", "NOTAS_PDF",
                  "PROTESTO_PAGAMENTO_SEM_LIVRO", "RCPN_FOLHA_SEGURANCA", "RTDPJ_LIVRO"):
        assert regra not in GR.REGRAS_SEM_TAREFA, regra


# ------------------------------------------------------------ a checklist


def test_a_checklist_so_lista_ti_admin_e_o_resto_vai_ao_quadro(cg_casa):
    db = cg_casa["db"]
    _rodada_de_hoje(db)
    _achado(db, "T:1", "SIRC", "VENCIDO", "RCPN")
    _achado(db, "T:2", "RCPN_ANOTACAO", "VENCIDO", "RCPN")
    _achado(db, "T:3", "RCPN_ANOTACAO", "PRAZO", "RCPN")
    _achado(db, "T:4", "DIGITALIZACAO_DA_FICHA", "CRITICO", "RI")
    _achado(db, "T:5", "ONR_ACERVO_DECISAO", "ATENCAO", "RI")
    _achado(db, "T:6", "REGRA_NOVA", "ATENCAO", "TI")
    anotacao = _tarefa(db, "GESTOR:RCPN_ANOTACAO:RCPN")
    _tarefa(db, "GESTOR:RCPN_ANOTACAO:NOTAS", status="CONCLUIDA")   # fechada não conta
    ck = CK.montar(db, date.today(), papel="ADMIN")
    regras = {a: [x["regra"] for x in v] for a, v in ck["achados"].items()}
    assert regras == {"RCPN": ["SIRC"], "ADMINISTRACAO": ["REGRA_NOVA"]}
    assert ck["total_achados"] == 2
    assert ck["total_fora"] == {GDS.ESCREVENTE: 3, GDS.COMPLIANCE: 1, GDS.AVISO: 0}
    linhas = {x["regra"]: x for x in ck["fora"][GDS.ESCREVENTE]}
    assert linhas["RCPN_ANOTACAO"]["n"] == 2 and linhas["RCPN_ANOTACAO"]["area"] == "RCPN"
    assert linhas["RCPN_ANOTACAO"]["tarefas"] == [{"id": anotacao, "setor": "RCPN"}]
    assert linhas["RCPN_ANOTACAO"]["rotulo"] == GR.ROTULOS["RCPN_ANOTACAO"]
    digi = linhas["DIGITALIZACAO_DA_FICHA"]
    assert digi["tarefas"] == []          # nasce na próxima rodada do gestor
    assert [x["regra"] for x in ck["fora"][GDS.COMPLIANCE]] == ["ONR_ACERVO_DECISAO"]


def test_a_cor_oficial_conta_todos_os_destinos(cg_casa):
    db = cg_casa["db"]
    _rodada_de_hoje(db)
    _achado(db, "T:1", "DIGITALIZACAO_ATRASADA", "CRITICO", "RI")
    ck = CK.montar(db, date.today(), papel="ADMIN")
    assert ck["achados"] == {}                       # saiu da lista...
    assert ck["medicao"]["areas"]["RI"]["abertos"] == 1
    assert ck["medicao"]["areas"]["RI"]["cor"] == CF.AMARELO   # ...e não da cor
    with db.connect() as con:
        assert CF.medir(con, date.today())["areas"]["RI"] == ck["medicao"]["areas"]["RI"]


def test_a_tela_mostra_o_quadro_fora_da_checklist(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    _rodada_de_hoje(db)
    _achado(db, "T:1", "CENSEC", "VENCIDO", "NOTAS", titulo="CENSEC: quinzena sem envio")
    _achado(db, "T:2", "NOTAS_PDF_30_DIAS", "CRITICO", "NOTAS",
            titulo="Procuração 12 sem o PDF assinado")
    _achado(db, "T:3", "DIGITALIZACAO_DA_FICHA", "CRITICO", "RI",
            titulo="Ficha 77 sem digitalizar")
    tarefa = _tarefa(db, "GESTOR:NOTAS_PDF_30_DIAS:PESSOA:3")
    html = c.get("/administrativo/gestor/checklist").get_data(as_text=True)
    lista = html[html.index('id="achados"'):html.index('id="fora"')]
    quadro = html[html.index('id="fora"'):html.index('id="conferencias"')]
    assert "CENSEC: quinzena sem envio" in lista
    assert "Procuração 12" not in html and "Ficha 77" not in html   # título do ato não sai
    assert "Achados abertos da TI e da administração" in html and "(1)" in lista
    assert GR.ROTULOS["NOTAS_PDF_30_DIAS"] in quadro
    assert f'href="/tarefas/{tarefa}"' in quadro
    assert GR.ROTULOS["DIGITALIZACAO_DA_FICHA"] in quadro
    assert "a tarefa nasce na próxima rodada" in quadro
    assert "contam na cor oficial" in quadro
    # filtrado pela área, o quadro também filtra
    so_ri = c.get("/administrativo/gestor/checklist?area=RI").get_data(as_text=True)
    quadro_ri = so_ri[so_ri.index('id="fora"'):so_ri.index('id="conferencias"')]
    assert GR.ROTULOS["DIGITALIZACAO_DA_FICHA"] in quadro_ri
    assert GR.ROTULOS["NOTAS_PDF_30_DIAS"] not in quadro_ri
    assert "Nenhum achado aberto em Registro de Imóveis para a TI" in so_ri


def test_o_auditor_ve_o_quadro_sem_link_que_recusa(cg_casa):
    db = cg_casa["db"]
    _rodada_de_hoje(db)
    _achado(db, "T:1", "ONR_CARGA_INICIAL", "ATENCAO", "RI")
    from conftest import cg_login
    db.create_user("carla", "CARLA EXEMPLO LIMA", "Senha#12345", "AUDITOR")
    c = cg_casa["c"]
    cg_login(c, "carla", "Senha#12345")
    html = c.get("/administrativo/gestor/checklist").get_data(as_text=True)
    quadro = html[html.index('id="fora"'):html.index('id="conferencias"')]
    assert GR.ROTULOS["ONR_CARGA_INICIAL"] in quadro
    assert "agente de compliance" in quadro


def test_tarefas_do_gestor_le_so_as_abertas_do_gestor(cg_casa):
    db = cg_casa["db"]
    a = _tarefa(db, "GESTOR:SIRC:RCPN")
    _tarefa(db, "GESTOR:SIRC:NOTAS", status="CANCELADA")
    b = _tarefa(db, "GESTOR:CAIXA_DO_DIA_ABERTO:PESSOA:2")
    _tarefa(db, "TORTA")
    with db.connect() as con:
        t = GDS.tarefas_do_gestor(con)
    assert t == {"SIRC": [{"id": a, "setor": "RCPN"}],
                 "CAIXA_DO_DIA_ABERTO": [{"id": b, "setor": "PESSOA:2"}]}


# ------------------------------------------------ aviso não é tarefa (S012)
#
# Ordem do titular, 04/12/2026: «Quero uma revisão e baixa de tudo que não é
# efetivamente uma tarefa necessária. Avisos e possíveis falhas futuras [...]
# não deveriam estar lá». Um grupo (regra, setor) só vira tarefa se a regra é
# de escrevente (ou decisão do oficial com prazo) E algum achado pede ato.

import gestor_conferencia as GC               # noqa: E402

DIA = date(2026, 12, 7)


def _a(chave, regra, gravidade, setor="RCPN", prazo=None) -> dict:
    return {"chave": chave, "regra": regra, "gravidade": gravidade, "setor": setor,
            "titulo": f"Achado de teste {chave}", "detalhe": "", "prazo": prazo,
            "fundamento": ""}


def _sincronizar(db, achados) -> dict:
    with db.transaction() as con:
        return GR.sincronizar_tarefas(con, achados, {}, DIA)


def _tarefas(db) -> dict[str, dict]:
    with db.connect() as con:
        return {r["source_ref"]: r for r in banco(con).ler(
            "SELECT id, source_ref, status, priority, title FROM tasks "
            "WHERE source_type = 'GESTOR' ORDER BY id")}


def _historico(db, tid) -> list[dict]:
    with db.connect() as con:
        return banco(con).ler(
            "SELECT action, note FROM task_history WHERE task_id = %s ORDER BY id", (tid,))


def test_o_criterio_do_aviso_e_explicito():
    assert GDS.GRAVIDADES_DE_ATO == set(GC.GRAVIDADES) - {"ATENCAO"}
    assert GDS.REGRAS_TI_ADMIN_COM_TAREFA == {"FISCAL_GRATUIDADE_INDEFERIDA",
                                              "CAIXA_COM_PONTOS"}
    assert GDS.REGRAS_EM_QUE_ATENCAO_PEDE_ATO == {"CAIXA_COM_PONTOS"}
    assert "NOTAS_RASCUNHO_QUINZENA_FECHADA" in GDS.REGRAS_DE_AVISO
    assert GR.REGRAS_DE_AVISO is GDS.REGRAS_DE_AVISO
    # conceito próprio: o aviso não volta a REGRAS_SEM_TAREFA calado
    assert not GDS.REGRAS_DE_AVISO & GR.REGRAS_SEM_TAREFA
    assert GDS.abre_tarefa("RCPN_ANOTACAO", ["VENCIDO"])
    assert not GDS.abre_tarefa("RCPN_ANOTACAO", ["ATENCAO", "ATENCAO"])
    assert GDS.abre_tarefa("RCPN_ANOTACAO", ["ATENCAO", "NAO_MEDIU"])
    assert not GDS.abre_tarefa("NOTAS_RASCUNHO_QUINZENA_FECHADA", ["CRITICO"])
    for regra in ("BACKUP", "PASTA_DO_BANCO", "IDENTIDADE_DOS_ROBOS", "SELO_ORFAO",
                  "SELO_TOTAL_DIVERGE_DO_COBRADO", "REGRA_QUE_NASCEU_ONTEM", "CNIB_PARADO",
                  "ONR_CARGA_INICIAL"):
        assert not GDS.abre_tarefa(regra, ["CRITICO"]), regra
    assert GDS.abre_tarefa("FISCAL_GRATUIDADE_INDEFERIDA", ["PRAZO"])
    assert not GDS.abre_tarefa("FISCAL_GRATUIDADE_INDEFERIDA", ["ATENCAO"])
    # 30/11/2026, decisão do titular: o caixa com ponto continua virando tarefa
    assert GDS.abre_tarefa("CAIXA_COM_PONTOS", ["CRITICO"])
    assert GDS.abre_tarefa("CAIXA_COM_PONTOS", ["ATENCAO"])
    assert not GDS.abre_tarefa("CAIXA_COM_PONTOS", [])
    assert "não há mais pendência" not in GDS.NOTA_DO_AVISO
    assert GDS.nota_do_aviso("NOTAS_RASCUNHO_QUINZENA_FECHADA") == GDS.NOTA_DA_REGRA_DE_AVISO
    assert "revisão" in GDS.NOTA_DA_REGRA_DE_AVISO
    assert GDS.nota_do_aviso("BACKUP") == GDS.NOTA_DO_AVISO


def test_grupo_so_com_atencao_nao_abre_tarefa(cg_casa):
    db = cg_casa["db"]
    r = _sincronizar(db, [_a("A:1", "RCPN_ANOTACAO", "ATENCAO"),
                          _a("A:2", "RCPN_ANOTACAO", "ATENCAO")])
    assert r["criadas"] == 0 and _tarefas(db) == {}


def test_grupo_com_atencao_e_critico_abre_uma_tarefa(cg_casa):
    db = cg_casa["db"]
    r = _sincronizar(db, [_a("A:1", "RCPN_ANOTACAO", "ATENCAO"),
                          _a("A:2", "RCPN_ANOTACAO", "CRITICO")])
    t = _tarefas(db)
    assert r["criadas"] == 1 and list(t) == ["GESTOR:RCPN_ANOTACAO:RCPN"]
    assert "(2)" in t["GESTOR:RCPN_ANOTACAO:RCPN"]["title"]      # leva o aviso junto
    assert t["GESTOR:RCPN_ANOTACAO:RCPN"]["priority"] == "CRITICA"


def test_regra_de_escrevente_vencida_continua_abrindo(cg_casa):
    db = cg_casa["db"]
    _sincronizar(db, [_a("P:1", "PRENOTACAO_VENCIDA", "VENCIDO", setor="RI",
                         prazo="2026-12-01")])
    t = _tarefas(db)
    assert t["GESTOR:PRENOTACAO_VENCIDA:RI"]["status"] == "ABERTA"
    assert t["GESTOR:PRENOTACAO_VENCIDA:RI"]["priority"] == "CRITICA"


def test_ti_admin_nao_abre_tarefa_salvo_a_gratuidade_e_o_caixa_com_ponto(cg_casa):
    """O caixa com ponto fica com tarefa por decisão do titular de 30/11/2026:
    sem a revisão manual, a tarefa é o aviso de problema que ele pediu."""
    db = cg_casa["db"]
    _sincronizar(db, [
        _a("B:1", "BACKUP", "CRITICO", setor="TI"),
        _a("D:1", "PASTA_DO_BANCO", "VENCIDO", setor="TI"),
        _a("I:1", "IDENTIDADE_DOS_ROBOS", "CRITICO", setor="TI"),
        _a("S:1", "SELO_TOTAL_DIVERGE_DO_COBRADO", "CRITICO", setor="RI"),
        _a("N:1", "REGRA_QUE_NASCEU_ONTEM", "VENCIDO", setor="TI"),
        _a("G:1", "FISCAL_GRATUIDADE_INDEFERIDA", "PRAZO", setor="GESTAO",
           prazo="2026-12-10"),
        _a("C:1", "CAIXA_COM_PONTOS", "CRITICO", setor="GESTAO")])
    assert set(_tarefas(db)) == {"GESTOR:FISCAL_GRATUIDADE_INDEFERIDA:GESTAO",
                                 "GESTOR:CAIXA_COM_PONTOS:GESTAO"}


def test_regra_de_aviso_nao_abre_e_a_aberta_fecha_com_a_nota_sem_reabrir(cg_casa):
    db = cg_casa["db"]
    tid = _tarefa(db, "GESTOR:NOTAS_RASCUNHO_QUINZENA_FECHADA:NOTAS_QUALIFICACAO")
    rascunho = _a("R:1", "NOTAS_RASCUNHO_QUINZENA_FECHADA", "VENCIDO",
                  setor="NOTAS_QUALIFICACAO", prazo="2026-11-20")
    r = _sincronizar(db, [rascunho])
    assert r == {"criadas": 0, "fechadas": 1, "reabertas": 0}
    t = _tarefas(db)
    assert list(t) == ["GESTOR:NOTAS_RASCUNHO_QUINZENA_FECHADA:NOTAS_QUALIFICACAO"]
    assert t["GESTOR:NOTAS_RASCUNHO_QUINZENA_FECHADA:NOTAS_QUALIFICACAO"]["status"] == "CONCLUIDA"
    nota = _historico(db, tid)[-1]["note"]
    assert nota == GDS.NOTA_DA_REGRA_DE_AVISO and "04/12/2026" in nota
    assert "não há mais pendência" not in nota
    # a rodada seguinte, com o achado ainda lá, não reabre
    r = _sincronizar(db, [rascunho])
    assert r == {"criadas": 0, "fechadas": 0, "reabertas": 0}
    assert _tarefas(db)[
        "GESTOR:NOTAS_RASCUNHO_QUINZENA_FECHADA:NOTAS_QUALIFICACAO"]["status"] == "CONCLUIDA"
    assert not [h for h in _historico(db, tid) if h["action"] == "REABERTA"]


def test_a_tarefa_da_ti_que_virou_aviso_fecha_mesmo_sem_medir(cg_casa):
    """A regra que é só aviso fecha a tarefa mesmo segurada por NAO_MEDIU: ela
    não existiria de jeito nenhum."""
    db = cg_casa["db"]
    tid = _tarefa(db, "GESTOR:BACKUP:TI")
    r = _sincronizar(db, [_a("NAO_MEDIU:BACKUP", "BACKUP", "NAO_MEDIU", setor="TI")])
    assert r["fechadas"] == 1 and _historico(db, tid)[-1]["note"] == GDS.NOTA_DO_AVISO


def test_a_tarefa_de_escrevente_que_ficou_so_com_atencao_fecha_e_volta_com_o_grave(cg_casa):
    db = cg_casa["db"]
    _sincronizar(db, [_a("A:1", "RCPN_ANOTACAO", "VENCIDO")])
    tid = _tarefas(db)["GESTOR:RCPN_ANOTACAO:RCPN"]["id"]
    r = _sincronizar(db, [_a("A:2", "RCPN_ANOTACAO", "ATENCAO")])
    assert r["fechadas"] == 1
    assert _tarefas(db)["GESTOR:RCPN_ANOTACAO:RCPN"]["status"] == "CONCLUIDA"
    assert _historico(db, tid)[-1]["note"] == GDS.NOTA_DO_AVISO
    # o grave de volta pede ato de novo: a mesma tarefa reabre
    r = _sincronizar(db, [_a("A:2", "RCPN_ANOTACAO", "ATENCAO"),
                          _a("A:3", "RCPN_ANOTACAO", "PRAZO")])
    assert r["reabertas"] == 1
    assert _tarefas(db)["GESTOR:RCPN_ANOTACAO:RCPN"]["status"] == "ABERTA"


def test_a_tarefa_de_escrevente_sem_achado_fecha_dizendo_que_nao_ha_pendencia(cg_casa):
    db = cg_casa["db"]
    tid = _tarefa(db, "GESTOR:RCPN_ANOTACAO:RCPN")
    _sincronizar(db, [])
    assert _historico(db, tid)[-1]["note"] == "Fechada pela conferência: não há mais pendência."


def test_o_quadro_diz_que_e_aviso_e_nao_promete_tarefa(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    _rodada_de_hoje(db)
    _achado(db, "T:1", "RCPN_ANOTACAO", "ATENCAO", "RCPN")
    _achado(db, "T:2", "NOTAS_RASCUNHO_QUINZENA_FECHADA", "VENCIDO", "NOTAS_QUALIFICACAO")
    _achado(db, "T:3", "DIGITALIZACAO_DA_FICHA", "CRITICO", "RI")
    tarefa = _tarefa(db, "GESTOR:NOTAS_RASCUNHO_QUINZENA_FECHADA:NOTAS_QUALIFICACAO")
    ck = CK.montar(db, date.today(), papel="ADMIN")
    linhas = {x["regra"]: x for x in ck["fora"][GDS.ESCREVENTE]}
    assert linhas["RCPN_ANOTACAO"]["aviso"] is True
    assert linhas["NOTAS_RASCUNHO_QUINZENA_FECHADA"]["aviso"] is True
    assert linhas["DIGITALIZACAO_DA_FICHA"]["aviso"] is False
    html = c.get("/administrativo/gestor/checklist").get_data(as_text=True)
    quadro = html[html.index('id="fora"'):html.index('id="conferencias"')]
    assert "aviso, sem tarefa (ordem do titular de 04/12/2026)" in quadro
    assert "é aviso: fecha na próxima rodada do gestor" in quadro
    assert f'href="/tarefas/{tarefa}"' in quadro
    assert "a tarefa nasce na próxima rodada" in quadro        # a digitalização
