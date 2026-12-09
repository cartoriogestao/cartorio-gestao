"""A automação — a agenda, as travas, o corredor, os avisos, o cofre e as telas.

O QUE ESTES TESTES PROVAM
    - a conta da agenda: dia da semana, janela, horário que venceu e não roda
      duas vezes, horário perdido há mais de 12 h que não roda;
    - as travas: a global, a por processo (PULADA uma vez por horário) e a
      recuperação da rodada que morreu (INTERROMPIDA) ou passou do prazo;
    - o prazo de verdade, com um script de mentira que dorme;
    - os avisos sem spam: alerta na transição, lembrete a cada N horas, a
      tarefa que nasce no problema e se fecha sozinha quando ele acaba;
    - «pode agir» só do ADMIN, e auditado; a escrita do agente segue o processo;
    - o cofre não guarda o segredo em claro e recusa devolvê-lo à tela;
    - as telas abrem, mandam o token e «rodar agora» só enfileira.
"""
from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import automacao as AU  # noqa: E402
import automacao_avisos as AV  # noqa: E402
import automacao_processos as PROC  # noqa: E402
import automacao_schema as SCH  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
SEG = datetime(2026, 10, 26, 9, 0)        # uma segunda-feira


def _com_alerta(con) -> int:
    """Processos com alerta em aberto. O painel conta pelos quadros do aviso; o teste olha a coluna."""
    return int(banco(con).valor(
        "SELECT COUNT(*) FROM au_processos WHERE alerta_desde IS NOT NULL") or 0)


# ------------------------------------------------------------------ a agenda (sem banco)


def test_a_agenda_respeita_o_dia_da_semana_e_os_horarios():
    a = AU.normalizar_agenda({"dias": [0, 1, 2, 3, 4], "horarios": "14:10, 11:30"})
    assert a == {"dias": [0, 1, 2, 3, 4], "horarios": ["11:30", "14:10"]}
    sabado = datetime(2026, 10, 24, 12, 0)
    assert AU.proximo_disparo(a, sabado) == datetime(2026, 10, 26, 11, 30)
    assert AU.ultimo_slot(a, SEG) == datetime(2026, 10, 23, 14, 10)   # a sexta
    assert AU.descrever_agenda(a) == "seg a sex, às 11:30 e 14:10"


def test_o_intervalo_fica_dentro_da_janela():
    a = AU.normalizar_agenda({"intervalo_min": 60, "janela": ["08:00", "17:00"]})
    assert AU.ultimo_slot(a, datetime(2026, 10, 26, 18, 30)) == datetime(2026, 10, 26, 17, 0)
    assert AU.ultimo_slot(a, datetime(2026, 10, 26, 9, 59)) == datetime(2026, 10, 26, 9, 0)
    assert AU.proximo_disparo(a, datetime(2026, 10, 26, 17, 30)) == datetime(2026, 10, 27, 8, 0)


@pytest.mark.parametrize("ruim", [
    {"dias": [], "horarios": ["10:00"]},
    {"horarios": ["25:00"]},
    {"horarios": ["10:00"], "intervalo_min": 5},
    {"dias": [7], "horarios": ["10:00"]},
    {},
    {"intervalo_min": 30, "janela": ["10:00", "09:00"]},
])
def test_a_agenda_que_nao_fecha_e_recusada(ruim):
    with pytest.raises(AU.AutomacaoError):
        AU.normalizar_agenda(ruim)


def test_o_horario_vence_uma_vez_e_o_perdido_ha_muito_nao_roda():
    a = AU.normalizar_agenda({"dias": list(range(7)), "horarios": ["11:30"]})
    # o horário de ontem passou da tolerância de 12 h: não roda ao ligar hoje cedo
    assert AU.vencido(a, datetime(2026, 10, 26, 11, 29), None) is None
    antes = datetime(2026, 10, 26, 11, 29)
    assert AU.vencido(a, antes, datetime(2026, 10, 25, 11, 30)) is None      # não chegou ainda
    slot = AU.vencido(a, datetime(2026, 10, 26, 11, 31), datetime(2026, 10, 25, 11, 30))
    assert slot == datetime(2026, 10, 26, 11, 30)
    assert AU.vencido(a, datetime(2026, 10, 26, 11, 32), slot) is None      # já atendido
    # perdido há mais de 12 horas: o dia já passou
    assert AU.vencido(a, datetime(2026, 10, 27, 0, 30), datetime(2026, 10, 25, 11, 30)) is None


def test_o_resultado_fora_do_contrato_nao_vira_ok():
    assert AU.normalizar_resultado(None)["situacao"] == SCH.ERRO
    assert AU.normalizar_resultado({"situacao": "TALVEZ"})["situacao"] == SCH.ERRO
    assert AU.normalizar_resultado({"situacao": "RODANDO"})["situacao"] == SCH.ERRO
    assert AU.normalizar_resultado({"situacao": "ok", "relato": "x"})["situacao"] == SCH.OK


def test_o_prazo_mata_o_trabalho_que_nao_termina(tmp_path):
    inicio = datetime.now()
    r = AU.rodar_com_prazo([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=1, cwd=tmp_path)
    assert r["esgotou"] is True
    assert (datetime.now() - inicio).total_seconds() < 20


def test_a_saida_marcada_e_lida_e_o_segredo_sai_mascarado():
    p = {"tipo": SCH.SCRIPT, "timeout_s": 10}
    linha = AU.MARCA_DO_RESULTADO + json.dumps({"situacao": "AVISO", "relato": "dois pendentes"})
    r = AU.interpretar(p, {"codigo": 0, "saida": "senha=SEGREDO123\n" + linha, "erro": "", "esgotou": False,
                           "segundos": 1}, segredos=["SEGREDO123"])
    assert r["situacao"] == SCH.AVISO and r["relato"] == "dois pendentes"
    assert "SEGREDO123" not in r["detalhe_tecnico"] and AU.OMITIDO in r["detalhe_tecnico"]
    sem = AU.interpretar({"tipo": SCH.FUNCAO, "timeout_s": 10},
                         {"codigo": 1, "saida": "", "erro": "boom", "esgotou": False, "segundos": 1})
    assert sem["situacao"] == SCH.ERRO


# ------------------------------------------------------------------ o banco


@pytest.fixture
def casa(cg_casa, monkeypatch, tmp_path_factory):
    db = cg_casa["db"]
    # O cofre dos testes mora no tmp — a tela e o despachante nunca tocam o da casa.
    monkeypatch.setenv("CG_COFRE_AUTOMACAO", str(tmp_path_factory.mktemp("cofre") / "cofre.json"))
    # O backup automático da primeira requisição não é assunto destes testes,
    # e no PostgreSQL de teste ele custa minutos (pg_dump do schema inteiro).
    cg_casa["app"].extensions["backup_checked"] = True
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", SENHA, "ADMIN")
    with db.transaction() as con:
        AU.semear(con, SEG)
    return cg_casa


def _tique(db, **k):
    """O tique dos testes: NUNCA mata processo de verdade (os pids são de mentira)."""
    k.setdefault("matar", lambda pid: None)
    k.setdefault("vivo", lambda pid: True)
    return AU.tique(db, **k)


def _processo(db, codigo):
    with db.connect() as con:
        return AU.por_codigo(con, codigo)


def _ligar(db, codigo, quando):
    p = _processo(db, codigo)
    with db.transaction() as con:
        AU.definir_ativo(con, p["id"], True, usuario="mario", agora=quando)
    return _processo(db, codigo)


def test_o_cadastro_vazio_recebe_o_robo_de_fabrica_e_recusa_codigo_estranho(casa):
    db = casa["db"]
    disco = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET robo_oficial=NULL WHERE codigo='CASA_DISCO'")
        banco(con).escrever("UPDATE au_processos SET robo_oficial='RI' WHERE codigo='CASA_BACKUP'")
        assert AU.semear(con) == 0
    assert _processo(db, "CASA_DISCO")["robo_oficial"] == "CASA"
    assert _processo(db, "CASA_BACKUP")["robo_oficial"] == "RI"
    with db.transaction() as con, pytest.raises(AU.AutomacaoError):
        AU.salvar(con, disco["id"], {"robo_oficial": "NAO_EXISTE"}, usuario="mario")
    assert _processo(db, "CASA_DISCO")["robo_oficial"] == "CASA"
    with db.transaction() as con:
        AU.salvar(con, disco["id"], {"robo_oficial": ""}, usuario="mario")
    assert _processo(db, "CASA_DISCO")["robo_oficial"] == "CASA"


def test_os_processos_de_fabrica_nascem_desligados_e_nao_duplicam(casa):
    db = casa["db"]
    with db.transaction() as con:
        assert AU.semear(con, SEG) == 0
        todos = AU.listar(con)
    # As de fábrica MAIS as que outros módulos trazem (`MODULOS_COM_PROCESSOS`):
    # contar só `SEMENTES` ficaria vermelho no primeiro módulo (as despesas).
    assert len(todos) == len(PROC.todas_as_sementes())
    assert not any(p["ativo"] or p["pode_agir"] for p in todos)
    codigos = {p["codigo"] for p in todos}
    assert {"PROTESTO_CRA", "PROTESTO_CENPROT", "RI_ONR_FILA", "RI_WSOFICIO", "RI_CNIB", "RCPN_SIRC",
            "RCPN_CRC", "CASA_MALOTE", "CASA_CENSEC", "CASA_BACKUP", "CASA_DISCO", "CASA_SELADOR",
            "ROTINA_CONFERENCIA_DIARIA", "ROTINA_COMPLIANCE", "ROTINA_CENSEC_ENVIO"} <= codigos
    cra = next(p for p in todos if p["codigo"] == "PROTESTO_CRA")
    assert cra["agenda"]["horarios"] == ["11:30", "14:10"]
    por = {p["codigo"]: p["robo_oficial"] for p in todos}
    assert por["PROTESTO_CRA"] == "PROTESTO"
    assert por["DESPESAS_PAGAR"] == "FINANCEIRO"
    assert por["RI_CNIB_MINUTAS"] == "RI"
    assert por["RI_ONR_CERTIDOES"] == "CARGAS_RI"
    assert por["RCPN_EPROTOCOLO"] == "CARGAS_RCPN"
    assert por["CASA_DISCO"] == "CASA"
    assert por["MALOTE_CIENCIA_DIARIA"] == "MALOTE"
    assert por["AVISOS_ANDAMENTO"] == "ATENDIMENTO"
    assert por["ROTINA_CONFERENCIA_DIARIA"] == "GESTOR"
    de_fora = {s["alvo"] for s in PROC.sementes_de_outros_modulos()}
    assert all(p["alvo"] in PROC.CATALOGO or p["alvo"] in de_fora
               for p in todos if p["tipo"] == SCH.FUNCAO)
    # O alvo de quem vem de fora tem de existir — senão o processo nasce quebrado.
    import importlib
    for alvo in de_fora:
        modulo, nome = alvo.split(":", 1)
        assert callable(getattr(importlib.import_module(modulo), nome)), alvo


def test_o_tique_lanca_o_que_venceu_e_so_uma_vez(casa):
    db = casa["db"]
    p = _ligar(db, "CASA_DISCO", SEG - timedelta(hours=3))
    lancados = []
    r = _tique(db, agora=SEG.replace(minute=1), lancar=lambda i: lancados.append(i) or 4242)
    assert "CASA_DISCO" in r["lancadas"] and len(lancados) == 1
    with db.connect() as con:
        e = AU.execucao(con, lancados[0])
        assert e["situacao"] == SCH.RODANDO and e["pid"] == 4242 and e["disparo"] == SCH.AGENDA
    # o minuto seguinte, com a rodada de pé e o mesmo horário: nada
    r2 = _tique(db, agora=SEG.replace(minute=2), lancar=lambda i: lancados.append(i) or 4243,
                  vivo=lambda pid: True)
    assert r2["lancadas"] == [] and r2["puladas"] == [] and len(lancados) == 1
    with db.connect() as con:
        assert AU.batida_do_despachante(con, SEG.replace(minute=3))["parado"] is False


def test_a_rodada_que_vence_com_a_anterior_de_pe_vira_pulada_uma_vez(casa):
    db = casa["db"]
    _ligar(db, "CASA_DISCO", SEG - timedelta(hours=3))
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET timeout_s=7200 WHERE codigo='CASA_DISCO'")
    _tique(db, agora=SEG.replace(minute=1), lancar=lambda i: 1)
    vivo = lambda pid: True  # noqa: E731
    r = _tique(db, agora=SEG.replace(hour=10, minute=0), lancar=lambda i: 2, vivo=vivo)
    assert r["puladas"] == ["CASA_DISCO"]
    r = _tique(db, agora=SEG.replace(hour=10, minute=1), lancar=lambda i: 3, vivo=vivo)
    assert r["puladas"] == []
    with db.connect() as con:
        hist = AU.execucoes(con, _processo(db, "CASA_DISCO")["id"])
    assert [e["situacao"] for e in hist] == [SCH.PULADA, SCH.RODANDO]


# ------------------------------------------- a trava geral por setor (PR012)


def _parar(db, codigo, motivo="conferência da remessa"):
    setor = _processo(db, codigo)["setor"]
    with db.transaction() as con:
        AU.parar_setor(con, setor, usuario="mario", motivo=motivo, agora=SEG)
    return setor


def test_setor_parado_nao_comeca_rodada_e_fica_no_historico_uma_vez(casa):
    db = casa["db"]
    _ligar(db, "CASA_DISCO", SEG - timedelta(hours=3))
    setor = _parar(db, "CASA_DISCO")
    lancados = []
    r = _tique(db, agora=SEG.replace(minute=1), lancar=lambda i: lancados.append(i) or 1)
    assert lancados == [] and r["puladas"] == ["CASA_DISCO"]
    # O horário fica consumido: o minuto seguinte não repete a pulada.
    r = _tique(db, agora=SEG.replace(minute=2), lancar=lambda i: lancados.append(i) or 1)
    assert lancados == [] and r["puladas"] == []
    with db.connect() as con:
        [e] = AU.execucoes(con, _processo(db, "CASA_DISCO")["id"])
        linha = next(l for l in AU.painel(con) if l["codigo"] == "CASA_DISCO")
    assert e["situacao"] == SCH.PULADA
    assert f"setor {setor} está PARADA" in e["relato"]
    assert "conferência da remessa" in e["relato"] and "mario" in e["relato"]
    assert linha["setor_parado"] is True
    # Retomado, o próximo horário roda.
    with db.transaction() as con:
        AU.retomar_setor(con, setor, usuario="mario")
    _tique(db, agora=SEG.replace(hour=10, minute=0), lancar=lambda i: lancados.append(i) or 2)
    assert len(lancados) == 1


def test_setor_parado_segura_tambem_o_rodar_agora(casa):
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        AU.pedir_rodada(con, p["id"], usuario="mario", agora=SEG)
    _parar(db, "CASA_DISCO")
    lancados = []
    _tique(db, agora=SEG.replace(minute=1), lancar=lambda i: lancados.append(i) or 1)
    assert lancados == []
    with db.connect() as con:
        [e] = AU.execucoes(con, p["id"])
    assert e["situacao"] == SCH.PULADA and e["disparo"] == SCH.MANUAL
    assert not _processo(db, "CASA_DISCO")["pedido_manual_em"], "o pedido não fica pendurado"


def test_parar_o_setor_pede_motivo_e_setor_que_existe(casa):
    db = casa["db"]
    setor = _processo(db, "CASA_DISCO")["setor"]
    with db.transaction() as con:
        with pytest.raises(AU.AutomacaoError, match="motivo"):
            AU.parar_setor(con, setor, usuario="mario", motivo="  ")
        with pytest.raises(AU.AutomacaoError, match="Não há processo"):
            AU.parar_setor(con, "SETOR_QUE_NAO_EXISTE", usuario="mario", motivo="teste de parada")
        with pytest.raises(AU.AutomacaoError, match="não está parada"):
            AU.retomar_setor(con, setor, usuario="mario")
        AU.parar_setor(con, setor.lower(), usuario="mario", motivo="teste de parada")
        with pytest.raises(AU.AutomacaoError, match="já está parada"):
            AU.parar_setor(con, setor, usuario="mario", motivo="teste de parada")
        assert set(AU.setores_parados(con)) == {setor.upper()}


def test_o_gerente_para_o_setor_e_so_o_oficial_retoma(casa):
    db = casa["db"]
    setor = _processo(db, "PROTESTO_CENPROT")["setor"]
    g = _entrar(casa, "beatriz", "MANAGER")
    html = g.get("/automacao").get_data(as_text=True)
    assert f"Parar a automação do setor {setor}" in html
    r = g.post("/automacao/setor/parar", data={"setor": setor, "motivo": "conferir a fila",
                                               "csrf_token": _token(html)},
               follow_redirects=True)
    assert "PARADA" in r.get_data(as_text=True)
    with db.connect() as con:
        assert setor in AU.setores_parados(con)
    html = g.get("/automacao").get_data(as_text=True)
    assert f"Retomar a automação do setor {setor}" not in html
    r = g.post("/automacao/setor/retomar", data={"setor": setor, "csrf_token": _token(html)})
    assert r.status_code == 403
    a = _entrar(casa, "mario", "ADMIN")
    html = a.get("/automacao").get_data(as_text=True)
    assert f"Retomar a automação do setor {setor}" in html and "conferir a fila" in html
    a.post("/automacao/setor/retomar", data={"setor": setor, "csrf_token": _token(html)})
    with db.connect() as con:
        assert AU.setores_parados(con) == {}
        assert banco(con).valor("SELECT COUNT(*) FROM audit_logs WHERE action IN "
                                "('AUTOMACAO_SETOR_PARADO','AUTOMACAO_SETOR_RETOMADO')") == 2


def test_despacho_imediato_so_lanca_o_pedido_e_preserva_batida(casa):
    db = casa["db"]
    p = _processo(db, "COBRANCA_ACOMPANHAR")
    _ligar(db, "CASA_DISCO", SEG - timedelta(hours=3))
    with db.transaction() as con:
        AU.pedir_rodada(con, p["id"], usuario="mario", agora=SEG)
        banco(con).escrever("UPDATE au_trava SET ultimo_tique_em=%s WHERE id=1",
                            (AU._iso(SEG - timedelta(hours=1)),))
    lancados = []
    assert AU.despachar_pedido(db, p["id"], agora=SEG,
                               lancar=lambda i: lancados.append(i) or 4242)
    with db.connect() as con:
        e = AU.execucao(con, lancados[0])
        assert e["disparo"] == SCH.MANUAL and e["quem"] == "mario"
        assert e["pid"] == 4242
        assert not AU.obter(con, p["id"])["pedido_manual_em"]
        assert AU.batida_do_despachante(con, SEG)["parado"]
        assert not AU.execucoes(con, _processo(db, "CASA_DISCO")["id"])
    assert not AU.despachar_pedido(db, p["id"], agora=SEG,
                                   lancar=lambda i: pytest.fail("duplicou o envio"))


def test_despacho_ocupado_preserva_pedido_para_retomada(casa):
    db = casa["db"]
    p = _processo(db, "COBRANCA_ACOMPANHAR")
    with db.transaction() as con:
        AU.pedir_rodada(con, p["id"], usuario="mario", agora=SEG)
        assert AU.adquirir_trava(con, "tique", SEG)
    assert not AU.despachar_pedido(db, p["id"], agora=SEG,
                                   lancar=lambda i: pytest.fail("ignorou trava"))
    with db.connect() as con:
        assert AU.obter(con, p["id"])["pedido_manual_em"]
    with db.transaction() as con:
        AU.soltar_trava(con, "tique", SEG)
    assert AU.despachar_pedido(db, p["id"], agora=SEG, lancar=lambda i: 4242)
    with db.transaction() as con:
        AU.pedir_rodada(con, p["id"], usuario="mario", agora=SEG)
    assert not AU.despachar_pedido(db, p["id"], agora=SEG,
                                   lancar=lambda i: pytest.fail("duplicou rodada em andamento"))
    with db.connect() as con:
        assert AU.obter(con, p["id"])["pedido_manual_em"]


def test_a_trava_global_e_de_um_tique_so(casa):
    db = casa["db"]
    with db.transaction() as con:
        assert AU.adquirir_trava(con, "a", SEG)
        assert not AU.adquirir_trava(con, "b", SEG + timedelta(minutes=1))
    assert _tique(db, agora=SEG + timedelta(minutes=2), lancar=lambda i: 1) == {"trava": "ocupada"}
    with db.transaction() as con:     # o tique morto larga a trava depois de 10 minutos
        assert AU.adquirir_trava(con, "c", SEG + timedelta(minutes=11))
        AU.soltar_trava(con, "c", SEG + timedelta(minutes=11))


def _com_tarefa(db, codigo):
    """Marca o canal tarefa no processo. Desde 04/12/2026 (S012) o processo novo nasce sem ele."""
    p = _processo(db, codigo)
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET canais=%s WHERE id=%s",
                            (json.dumps({**p["canais"], SCH.TAREFA: True}), p["id"]))


def test_a_rodada_que_morreu_vira_interrompida_e_abre_tarefa(casa):
    db = casa["db"]
    _ligar(db, "CASA_DISCO", SEG - timedelta(hours=3))
    _com_tarefa(db, "CASA_DISCO")
    lancados = []
    _tique(db, agora=SEG.replace(minute=1), lancar=lambda i: lancados.append(i) or 99999)
    r = _tique(db, agora=SEG.replace(minute=5), lancar=lambda i: 1, vivo=lambda pid: False)
    assert r["recuperadas"] == [{"execucao_id": lancados[0], "situacao": SCH.INTERROMPIDA}]
    with db.connect() as con:
        tarefas = banco(con).ler("SELECT * FROM tasks WHERE source_type='AUTOMACAO'")
        p = _processo(db, "CASA_DISCO")
    assert len(tarefas) == 1 and p["alerta_situacao"] == SCH.INTERROMPIDA


def test_a_rodada_muito_alem_do_prazo_e_encerrada_a_forca(casa):
    db = casa["db"]
    _ligar(db, "CASA_DISCO", SEG - timedelta(hours=3))
    lancados, mortos = [], []
    _tique(db, agora=SEG.replace(minute=1), lancar=lambda i: lancados.append(i) or 777)
    AU.recuperar(db, SEG + timedelta(hours=2), vivo=lambda pid: True, matar=mortos.append)
    assert mortos == [777]
    with db.connect() as con:
        assert AU.execucao(con, lancados[0])["situacao"] == SCH.TEMPO_ESGOTADO


def test_o_corredor_mata_o_script_que_passa_do_prazo(casa, tmp_path):
    db = casa["db"]
    # desde 26/10/2026 (revisão de segurança, M2) só roda script da pasta própria
    (tmp_path / AU.PASTA_DOS_SCRIPTS).mkdir()
    (tmp_path / AU.PASTA_DOS_SCRIPTS / "dorme.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET tipo=%s, alvo=%s, timeout_s=2 WHERE id=%s",
                            (SCH.SCRIPT, f"{AU.PASTA_DOS_SCRIPTS}/dorme.py", p["id"]))
        e = AU._criar_execucao(con, AU.obter(con, p["id"]), disparo=SCH.MANUAL, agendada_para=None,
                               quem="mario", agora=SEG)
    final = AU.executar(db, e, raiz=tmp_path, pasta_dados=tmp_path)
    assert final["situacao"] == SCH.TEMPO_ESGOTADO and "prazo" in final["relato"]


def test_o_corredor_le_o_resultado_e_tenta_de_novo_quem_falhou(casa):
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET max_tentativas=2 WHERE id=%s", (p["id"],))
        e = AU._criar_execucao(con, AU.obter(con, p["id"]), disparo=SCH.MANUAL, agendada_para=None,
                               quem="mario", agora=SEG)
    respostas = [{"codigo": 1, "saida": "", "erro": "caiu", "esgotou": False, "segundos": 0},
                 {"codigo": 0, "saida": AU.MARCA_DO_RESULTADO + json.dumps(
                     {"situacao": "OK", "relato": "tudo certo"}), "erro": "", "esgotou": False, "segundos": 0}]
    final = AU.executar(db, e, rodar=lambda *a, **k: respostas.pop(0), pausa=lambda s: None)
    assert final["situacao"] == SCH.OK and final["tentativas"] == 2


def test_o_trabalho_roda_a_verificacao_no_mesmo_contrato(casa, tmp_path):
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        e = AU._criar_execucao(con, p, disparo=SCH.MANUAL, agendada_para=None, quem="mario", agora=SEG)
    r = AU.trabalho(db, e, pasta_dados=tmp_path)
    assert r["situacao"] in (SCH.OK, SCH.AVISO, SCH.ERRO) and "GB livres" in r["relato"]


def _finalizar(db, codigo, situacao, quando, relato="x"):
    p = _processo(db, codigo)
    with db.transaction() as con:
        e = AU._criar_execucao(con, p, disparo=SCH.MANUAL, agendada_para=None, quem="t", agora=quando)
    return AU.finalizar(db, e, {"situacao": situacao, "relato": relato}, agora=quando)


def _avisos(db, codigo):
    with db.connect() as con:
        return banco(con).ler("SELECT * FROM au_avisos WHERE processo_id=%s ORDER BY id",
                              (_processo(db, codigo)["id"],))


def _com_email(db, codigo):
    """Marca o canal e-mail no processo. Desde 28/10/2026 o processo novo nasce sem ele."""
    p = _processo(db, codigo)
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET canais=%s WHERE id=%s",
                            (json.dumps({**p["canais"], SCH.EMAIL: True}), p["id"]))


def test_o_aviso_sai_na_transicao_e_lembra_a_cada_n_horas(casa, monkeypatch):
    db = casa["db"]
    enviados = []
    monkeypatch.setitem(AV.ENVIO, "email", lambda cfg, senha, **k: enviados.append(k["assunto"]))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_LEMBRAR, "4")
    _com_email(db, "CASA_BACKUP")
    _com_tarefa(db, "CASA_BACKUP")                            # S012: tarefa só com o canal marcado
    _ligar(db, "CASA_BACKUP", SEG - timedelta(hours=3))       # e com o processo ligado
    _finalizar(db, "CASA_BACKUP", SCH.ERRO, SEG, "o backup falhou")
    primeiro = _avisos(db, "CASA_BACKUP")
    assert {a["canal"] for a in primeiro} == {SCH.PAINEL, SCH.TAREFA, SCH.EMAIL, SCH.WHATSAPP}
    assert {a["motivo"] for a in primeiro} == {SCH.ALERTA}
    whats = next(a for a in primeiro if a["canal"] == SCH.WHATSAPP)
    assert whats["situacao"] == SCH.PENDENTE_CONFIG
    assert len(enviados) == 1
    # um minuto depois, de novo: NADA (sem spam)
    _finalizar(db, "CASA_BACKUP", SCH.ERRO, SEG + timedelta(minutes=1))
    assert len(_avisos(db, "CASA_BACKUP")) == len(primeiro) and len(enviados) == 1
    # cinco horas depois: o lembrete
    _finalizar(db, "CASA_BACKUP", SCH.ERRO, SEG + timedelta(hours=5))
    assert {a["motivo"] for a in _avisos(db, "CASA_BACKUP")} == {SCH.ALERTA, SCH.LEMBRETE}
    with db.connect() as con:
        abertas = banco(con).ler("SELECT * FROM tasks WHERE source_type='AUTOMACAO' AND status='ABERTA'")
    assert len(abertas) == 1                                  # o lembrete virou nota, não outra tarefa
    # voltou a rodar bem: a tarefa se fecha e o alerta some
    _finalizar(db, "CASA_BACKUP", SCH.OK, SEG + timedelta(hours=6))
    with db.connect() as con:
        t = banco(con).um("SELECT status FROM tasks WHERE id=%s", (abertas[0]["id"],))
        p = AU.por_codigo(con, "CASA_BACKUP")
        assert _com_alerta(con) == 0
    assert t["status"] == "CONCLUIDA" and p["alerta_desde"] is None
    assert SCH.NORMALIZOU in {a["motivo"] for a in _avisos(db, "CASA_BACKUP")}


def test_o_email_sem_configuracao_fica_pendente_e_nao_se_da_por_enviado(casa):
    db = casa["db"]
    _com_email(db, "CASA_DISCO")
    _finalizar(db, "CASA_DISCO", SCH.AVISO, SEG)
    email = next(a for a in _avisos(db, "CASA_DISCO") if a["canal"] == SCH.EMAIL)
    assert email["situacao"] == SCH.PENDENTE_CONFIG



def test_o_processo_novo_nao_manda_um_email_por_aviso(casa, monkeypatch):
    # 28/10/2026: «não gostei de receber tantos e-mails dos robôs; não precisa me
    # avisar cada detalhe» — 21 e-mails em 13 horas na produção. O processo novo
    # nasce sem o canal e-mail; o painel continua avisando na hora. E, desde
    # 04/12/2026 (S012), sem o canal tarefa: aviso fica no painel.
    db = casa["db"]
    enviados = []
    monkeypatch.setitem(AV.ENVIO, "email", lambda cfg, senha, **k: enviados.append(k["assunto"]))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
    assert AU.CANAIS_PADRAO[SCH.EMAIL] is False
    assert _processo(db, "CASA_BACKUP")["canais"][SCH.EMAIL] is False
    _finalizar(db, "CASA_BACKUP", SCH.ERRO, SEG, "o backup falhou")
    canais = {a["canal"] for a in _avisos(db, "CASA_BACKUP")}
    assert SCH.PAINEL in canais and not {SCH.EMAIL, SCH.TAREFA} & canais
    assert enviados == []


def _avisos_do_resumo(db):
    with db.connect() as con:
        return banco(con).ler("SELECT * FROM au_avisos WHERE motivo=%s ORDER BY id", (SCH.RESUMO,))


def test_o_resumo_do_dia_sai_uma_vez_a_partir_da_hora_e_so_com_problema(casa, monkeypatch):
    db = casa["db"]
    enviados = []
    monkeypatch.setitem(AV.ENVIO, "email",
                        lambda cfg, senha, **k: enviados.append((k["assunto"], k["corpo"])))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, "8")
    dia = SEG.replace(hour=7, minute=0)
    _ligar(db, "CASA_BACKUP", dia - timedelta(days=1))
    _ligar(db, "CASA_DISCO", dia - timedelta(days=1))
    _finalizar(db, "CASA_DISCO", SCH.AVISO, dia - timedelta(hours=2), "2 GB livres")
    _finalizar(db, "CASA_BACKUP", SCH.ERRO, dia - timedelta(hours=1), "o backup falhou")
    # antes da hora: nada
    AU._resumo_do_dia(db, dia.replace(hour=7, minute=59), None)
    assert enviados == []
    # na hora: UM e-mail, com os dois, o pior primeiro
    AU._resumo_do_dia(db, dia.replace(hour=8, minute=0), None)
    assert len(enviados) == 1
    assunto, corpo = enviados[0]
    assert "1 parou, 1 pendência" in assunto
    assert "Parou" in corpo and "Pede gente hoje" in corpo
    nome_backup = _processo(db, "CASA_BACKUP")["nome"]
    nome_disco = _processo(db, "CASA_DISCO")["nome"]
    assert corpo.index(nome_backup) < corpo.index(nome_disco)       # o erro antes do aviso
    assert "o backup falhou" in corpo and "2 GB livres" in corpo
    r = _avisos_do_resumo(db)
    assert len(r) == 1 and r[0]["situacao"] == SCH.ENVIADO and r[0]["processo_id"] is None
    # o resto do dia: nada mais
    AU._resumo_do_dia(db, dia.replace(hour=8, minute=1), None)
    AU._resumo_do_dia(db, dia.replace(hour=23, minute=59), None)
    assert len(enviados) == 1
    # no dia seguinte, com tudo normalizado: nenhum e-mail
    _finalizar(db, "CASA_BACKUP", SCH.OK, dia + timedelta(hours=10))
    _finalizar(db, "CASA_DISCO", SCH.OK, dia + timedelta(hours=10))
    AU._resumo_do_dia(db, dia.replace(hour=8) + timedelta(days=1), None)
    assert len(enviados) == 1


def test_falta_de_cadastro_nao_vira_e_mail_de_pane(casa, monkeypatch):
    # 11/11/2026: credencial ou caminho faltando, todo dia, lia-se como «está
    # tudo errado». Continua no painel e na tarefa; o e-mail do dia não leva.
    db = casa["db"]
    enviados = []
    monkeypatch.setitem(AV.ENVIO, "email", lambda cfg, senha, **k: enviados.append(k["assunto"]))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, "8")
    _ligar(db, "RI_WSOFICIO", SEG - timedelta(days=1))
    p = _processo(db, "RI_WSOFICIO")
    with db.transaction() as con:
        e = AU._criar_execucao(con, p, disparo=SCH.MANUAL, agendada_para=None, quem="t", agora=SEG)
    AU.finalizar(db, e, {"situacao": SCH.AVISO, "erro": "credencial não cadastrada",
                         "relato": "A credencial da WSOfício não está cadastrada."}, agora=SEG)
    AU._resumo_do_dia(db, SEG.replace(hour=8), None)
    assert enviados == []
    with db.connect() as con:
        assert _com_alerta(con) == 1
        assert AV.quadros(con, so_ligados=True)[AV.SEM_ARRANJO][0]["codigo"] == "RI_WSOFICIO"


def test_o_cofre_trancado_sai_como_um_aviso_so(casa, monkeypatch):
    db = casa["db"]
    enviados = []
    monkeypatch.setitem(AV.ENVIO, "email",
                        lambda cfg, senha, **k: enviados.append((k["assunto"], k["corpo"])))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, "8")
    dia = SEG.replace(hour=8)
    for codigo in ("CASA_BACKUP", "DESPESAS_PAGAR"):
        _ligar(db, codigo, dia - timedelta(days=1))
        _finalizar(db, codigo, SCH.AVISO, dia - timedelta(hours=1),
                   "Cofre trancado: a senha-mestra não foi digitada desde que a máquina ligou.")
    AU._resumo_do_dia(db, dia, None)
    assert len(enviados) == 1
    assunto, corpo = enviados[0]
    assert "cofre está trancado" in assunto
    assert "parou" not in assunto and "Parou" not in corpo
    assert _processo(db, "CASA_BACKUP")["nome"] in corpo
    assert _processo(db, "DESPESAS_PAGAR")["nome"] in corpo


def test_o_resumo_agrupa_pelo_robo_e_nao_soma_como_se_tudo_tivesse_parado(casa, monkeypatch):
    db = casa["db"]
    enviados = []
    monkeypatch.setitem(AV.ENVIO, "email",
                        lambda cfg, senha, **k: enviados.append((k["assunto"], k["corpo"])))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, "8")
        banco(con).escrever("UPDATE au_processos SET robo_oficial=NULL WHERE codigo='PROTESTO_CRA'")
    dia = SEG.replace(hour=8)
    _ligar(db, "PROTESTO_CRA", dia - timedelta(days=1))
    _ligar(db, "PROTESTO_CENPROT", dia - timedelta(days=1))
    _finalizar(db, "PROTESTO_CRA", SCH.AVISO, dia - timedelta(hours=2),
               "Ninguém baixou a remessa da CRA hoje até as 14:10.")
    _finalizar(db, "PROTESTO_CENPROT", SCH.ERRO, dia - timedelta(hours=1),
               "A CENPROT não respondeu.")
    assert PROC.robo_que_responde(_processo(db, "PROTESTO_CRA")) == "PROTESTO"
    AU._resumo_do_dia(db, dia, None)
    assunto, corpo = enviados[0]
    assert "1 parou, 1 pendência" in assunto
    assert PROC.nome_do_robo("PROTESTO") in corpo
    assert corpo.index("Parou") < corpo.index("A CENPROT não respondeu") < corpo.index("Pede gente hoje")
    assert corpo.index("Pede gente hoje") < corpo.index("Ninguém baixou a remessa")
    import oficial_robos
    with db.connect() as con:
        batida = oficial_robos.ultima_batida(con, "PROTESTO")
    assert batida and batida["situacao"] == "ERRO" and batida["resumo"]["processo"] == "PROTESTO_CENPROT"


def test_o_resumo_desligado_nao_sai_e_a_falha_nao_repete_a_cada_minuto(casa, monkeypatch):
    db = casa["db"]
    tentativas = []

    def falha(cfg, senha, **k):
        tentativas.append(1)
        raise OSError("o servidor SMTP não respondeu")
    monkeypatch.setitem(AV.ENVIO, "email", falha)
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, "desligado")
    _ligar(db, "CASA_BACKUP", SEG - timedelta(days=1))
    _finalizar(db, "CASA_BACKUP", SCH.ERRO, SEG, "o backup falhou")
    AU._resumo_do_dia(db, SEG.replace(hour=12), None)
    assert tentativas == []
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, "8")
    AU._resumo_do_dia(db, SEG.replace(hour=12), None)
    AU._resumo_do_dia(db, SEG.replace(hour=12, minute=1), None)
    assert len(tentativas) == 1
    assert _avisos_do_resumo(db)[0]["situacao"] == SCH.FALHOU


def test_a_hora_do_resumo_le_numero_palavra_e_volta_ao_padrao(casa):
    db = casa["db"]
    with db.transaction() as con:
        assert SCH.hora_do_resumo(con) == int(SCH.PADROES[SCH.CHAVE_RESUMO_HORA])
        for valor, esperado in (("7", 7), ("0", 0), ("Desligado", None), ("25", 8), ("sete", 8)):
            SCH.gravar_config(con, SCH.CHAVE_RESUMO_HORA, valor)
            assert SCH.hora_do_resumo(con) == esperado, valor


def test_a_senha_do_email_mora_fora_do_cofre_e_sai_com_ele_trancado(casa, tmp_path, monkeypatch):
    """O aviso «o cofre está trancado» precisa sair por e-mail com o cofre trancado."""
    import automacao_cofre as AC
    db = casa["db"]
    AV.gravar_senha_do_smtp(tmp_path, "token-smtp-de-teste")
    assert b"token-smtp-de-teste" not in (tmp_path / SCH.ARQUIVO_SMTP).read_bytes()   # cifrado
    assert AV.tem_senha_do_smtp(tmp_path)

    def trancado(*a, **k):
        raise AC.CofreTrancado("o cofre está trancado")
    monkeypatch.setattr(AC, "ler", trancado)            # o cofre da senha-mestra não é consultado
    senhas = []
    monkeypatch.setitem(AV.ENVIO, "email", lambda cfg, senha, **k: senhas.append(senha))
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_SMTP_HOST, "smtp.exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_SMTP_USUARIO, "alertas@exemplo.invalid")
        SCH.gravar_config(con, SCH.CHAVE_EMAIL_DESTINO, "oficial@exemplo.invalid")
    r = AV.enviar_teste(db, agora=SEG, pasta_dados=tmp_path, pedido_por="mario")
    assert senhas == ["token-smtp-de-teste"]
    assert r["situacao"] == SCH.ENVIADO


def test_remetente_com_nome_e_acento_sai_com_o_endereco_do_usuario():
    # 27/10/2026: o nome da serventia no campo «Remetente» (com acento, sem «@»)
    # ia como ENDEREÇO, e o Proton recusava com SMTPNotSupportedError.
    import email.utils

    class _Smtp:
        enviados: list = []

        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **k):
            pass

        def login(self, *a):
            pass

        def send_message(self, msg):
            de = email.utils.getaddresses([msg["From"]])[0][1]
            de.encode("ascii")                       # o que o smtplib exige
            _Smtp.enviados.append((de, str(msg["From"])))

    cfg = {"host": "smtp.exemplo.invalid", "porta": "587", "seguranca": "STARTTLS",
           "usuario": "alertas@exemplo.invalid", "remetente": "Cartório de Exemplo",
           "destinos": ["oficial@exemplo.invalid"]}
    AV.mandar_email(cfg, "x", assunto="teste", corpo="teste", smtp_classe=_Smtp)
    (de, cabecalho), = _Smtp.enviados
    assert de == "alertas@exemplo.invalid"
    assert "Exemplo" in cabecalho
    assert AV.remetente({**cfg, "remetente": ""}) == "alertas@exemplo.invalid"
    assert AV.remetente({**cfg, "remetente": "outro@exemplo.invalid"}) == "outro@exemplo.invalid"
    with pytest.raises(ValueError, match="usuário do SMTP"):
        AV.remetente({**cfg, "usuario": ""})


def test_a_tela_grava_a_senha_do_email_no_arquivo_e_nao_no_cofre(casa):
    import automacao_cofre as AC
    c = _entrar(casa, "mario", "ADMIN")
    html = c.get("/automacao/configuracao").get_data(as_text=True)
    assert "conta de e-mail só para os alertas" in html
    r = c.post("/automacao/configuracao", data={
        "csrf_token": _token(html), SCH.CHAVE_SMTP_HOST: "smtp.exemplo.invalid",
        SCH.CHAVE_SMTP_SEGURANCA: "STARTTLS", "smtp_senha": "token-pela-tela"})
    assert r.status_code == 302
    pasta = Path(str(casa["db"].db_path.parent))
    assert AV._senha_do_smtp(pasta, {"usuario": "x"}) == "token-pela-tela"
    assert not AC.tem("smtp", caminho=AC.caminho_do_cofre(pasta))
    assert "guardada — digite só para trocar" in c.get("/automacao/configuracao").get_data(as_text=True)


def test_o_problema_que_piora_avisa_de_novo(casa):
    db = casa["db"]
    _finalizar(db, "CASA_DISCO", SCH.AVISO, SEG)
    _finalizar(db, "CASA_DISCO", SCH.ERRO, SEG + timedelta(minutes=1))
    assert SCH.PIOROU in {a["motivo"] for a in _avisos(db, "CASA_DISCO")}


def test_a_rodada_bate_o_ponto_no_quadro_antigo_dos_robos(casa):
    db = casa["db"]
    _finalizar(db, "RCPN_SIRC", SCH.AVISO, SEG)
    import oficial_robos
    with db.connect() as con:
        b = oficial_robos.ultima_batida(con, "CARGAS_RCPN")
    assert b and b["situacao"] == "AVISO" and b["resumo"]["processo"] == "RCPN_SIRC"


def test_pode_agir_e_so_do_admin(casa):
    db = casa["db"]
    p = _processo(db, "PROTESTO_CENPROT")
    with db.transaction() as con:
        with pytest.raises(AU.AutomacaoRecusada):
            AU.definir_pode_agir(con, p["id"], True, papel="MANAGER", usuario="beatriz")
        with pytest.raises(AU.AutomacaoRecusada):
            AU.salvar(con, p["id"], {"pode_agir": True}, usuario="beatriz")
        assert AU.definir_pode_agir(con, p["id"], True, papel="ADMIN", usuario="mario")["pode_agir"]


def test_processo_de_ia_nao_leva_credencial(casa):
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        with pytest.raises(AU.AutomacaoRecusada):
            AU.salvar(con, p["id"], {"tipo": SCH.AGENTE_IA, "alvo": "confira a casa",
                                     "usa_credencial": "sirc_certificado"}, usuario="mario")


def test_a_escrita_do_agente_segue_o_pode_agir(casa, monkeypatch, tmp_path):
    import agente as AGT
    import agente_schema as AGS
    vistos = []

    def falso_pedir(db, **k):
        vistos.append((AGS.escrita_ligada(None), AGS.escrita_sem_confirmacao(None)))
        return {"sessao": {"id": 1, "estado": AGS.CONCLUIDA, "turnos": 2},
                "passos": [{"tipo": AGS.TEXTO, "conteudo": "conferi e anotei"}],
                "mudancas": [{"ferramenta": "anotar_no_problema", "alvo": "#3", "reversivel": 1,
                              "situacao": "APLICADA"}]}
    monkeypatch.setattr(AGT, "pedir", falso_pedir)
    base = {"codigo": "IA_TESTE", "alvo": "confira a casa", "parametros": {}}
    for pode in (False, True):
        ctx = PROC.Contexto(db=casa["db"], agora=SEG, pasta_dados=tmp_path, raiz=RAIZ,
                            processo={**base, "pode_agir": pode})
        r = PROC.rodar_agente(ctx)
        assert r["situacao"] == SCH.OK and r["relato"] == "conferi e anotei"
        assert r["acoes"][0]["ferramenta"] == "anotar_no_problema"
    assert vistos == [(False, False), (True, True)]
    with casa["db"].connect() as con:      # fora do processo, volta a valer a config
        assert AGS.escrita_ligada(con) is False


# ------------------------------------------------------------------ as verificações


def _ctx(db, tmp_path, parametros=None, **extra):
    return PROC.Contexto(db=db, agora=SEG, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": "T", "parametros": parametros or {}, **extra})


def test_o_disco_tem_as_duas_faixas(casa, tmp_path):
    db = casa["db"]
    assert PROC.verificar_disco(_ctx(db, tmp_path, {"aviso_gb": 1e9, "critico_gb": 0}))["situacao"] == SCH.AVISO
    assert PROC.verificar_disco(_ctx(db, tmp_path, {"aviso_gb": 1e9, "critico_gb": 1e8}))["situacao"] == SCH.ERRO
    assert PROC.verificar_disco(_ctx(db, tmp_path, {"aviso_gb": 0, "critico_gb": 0}))["situacao"] == SCH.OK


def test_o_backup_do_servidor_e_julgado_pelo_arquivo_de_estado(casa, tmp_path):
    """O estado do servidor continua lido — agora como informação do `CASA_BACKUP`."""
    db = casa["db"]
    assert PROC._backup_do_servidor(_ctx(db, tmp_path))["situacao"] == SCH.AVISO     # sem caminho
    estado = tmp_path / "ESTADO_DO_BACKUP.json"
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_BACKUP_ESTADO, str(estado))
    assert PROC._backup_do_servidor(_ctx(db, tmp_path))["situacao"] == SCH.ERRO      # não existe: não mediu
    estado.write_text(json.dumps({"ok": True, "ok_local": True, "ok_fora": True, "avisos": [],
                                  "terminou": (SEG - timedelta(hours=3)).isoformat()}), encoding="utf-8")
    assert PROC._backup_do_servidor(_ctx(db, tmp_path))["situacao"] == SCH.OK
    estado.write_text(json.dumps({"ok": True, "terminou": (SEG - timedelta(hours=40)).isoformat()}),
                      encoding="utf-8")
    assert PROC._backup_do_servidor(_ctx(db, tmp_path))["situacao"] == SCH.ERRO      # velho
    estado.write_text(json.dumps({"ok": False, "ok_local": True,
                                  "terminou": (SEG - timedelta(hours=2)).isoformat()}), encoding="utf-8")
    assert PROC._backup_do_servidor(_ctx(db, tmp_path))["situacao"] == SCH.AVISO


# O CASA_BACKUP JULGA O BACKUP DO MAC (02/12/2026). Desde 15/11/2026 o backup
# sai no Mac, que deixa o recibo em `<backups>/mac/` do servidor; o processo
# lia só o estado do backup do servidor e saía em AVISO todo dia.


def _recibo_do_mac(pasta_dados: Path, *, banco_ha_h: float | None = 13, completo_ha_d: float = 3,
                   texto: str | None = None, com_fuso: bool = False,
                   ensaio_ha_d: float | None = 2, ensaio_ok: bool = True, **extra) -> Path:
    import gestor_conferencia as GC
    alvo = pasta_dados / "backups" / GC.PASTA_DO_RECIBO / GC.NOME_DO_RECIBO
    alvo.parent.mkdir(parents=True, exist_ok=True)
    if texto is None:
        def hora(quando: datetime) -> str:
            # com fuso, como o Mac grava; `astimezone()` lê a hora como local
            return quando.astimezone().isoformat() if com_fuso else quando.isoformat()
        corpo: dict = {"gerado_em": hora(SEG - timedelta(hours=13)), "origem": "backup_mac.py"}
        if banco_ha_h is not None:
            corpo["banco"] = {"arquivo": "backup_banco_2026-10-25.zip",
                              "terminou": hora(SEG - timedelta(hours=banco_ha_h)),
                              "bytes": 1000, "sha256": "a" * 64}
        corpo["completo"] = {"arquivo": "backup_completo_2026-10-23.zip",
                             "terminou": hora(SEG - timedelta(days=completo_ha_d)),
                             "bytes": 2000, "sha256": "b" * 64}
        if ensaio_ha_d is not None:
            corpo["ensaio"] = {"terminou": hora(SEG - timedelta(days=ensaio_ha_d)), "ok": ensaio_ok}
        corpo.update(extra)
        texto = json.dumps(corpo)
    alvo.write_text(texto, encoding="utf-8")
    return alvo


def _servidor_com_copia_fora_pendente(db, pasta_dados: Path) -> None:
    """O estado do servidor que deixava o processo em AVISO todo dia."""
    estado = pasta_dados / "ESTADO_DO_BACKUP.json"
    estado.write_text(json.dumps({"ok": False, "ok_local": True, "ok_fora": False,
                                  "terminou": (SEG - timedelta(hours=2)).isoformat()}), encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_BACKUP_ESTADO, str(estado))


def test_casa_backup_com_o_recibo_do_mac_em_dia_fica_ok_mesmo_com_o_servidor_pendente(
        casa, tmp_path, monkeypatch):
    monkeypatch.delenv("CARTORIO_GESTAO_COPIAS", raising=False)
    db = casa["db"]
    _servidor_com_copia_fora_pendente(db, tmp_path)
    _recibo_do_mac(tmp_path, com_fuso=True, campo_que_ainda_nao_existe={"qualquer": 1})
    r = PROC.verificar_backup(_ctx(db, tmp_path, {"horas": 26}))
    assert r["situacao"] == SCH.OK, r["relato"]
    assert r["relato"].startswith("Backup do Mac OK (o banco terminou há 13 h")
    mac, servidor = r["achados"]
    assert mac["banco"] == "backup_banco_2026-10-25.zip" and mac["horas"] == 13.0
    # o servidor vai junto, só como informação
    assert servidor["backup_do_servidor"] == SCH.AVISO and servidor["so_informacao"] is True
    assert "cópia fora da casa ficou pendente" in servidor["relato"]


def test_casa_backup_sem_recibo_velho_ou_ilegivel_e_erro(casa, tmp_path, monkeypatch):
    monkeypatch.delenv("CARTORIO_GESTAO_COPIAS", raising=False)
    db = casa["db"]
    ctx = _ctx(db, tmp_path, {"horas": 26})
    r = PROC.verificar_backup(ctx)                                    # ausente
    assert r["situacao"] == SCH.ERRO and r["relato"].startswith("Não há recibo do backup do Mac")
    assert "RECIBO_DO_BACKUP.json" in r["relato"]
    _recibo_do_mac(tmp_path, banco_ha_h=27)                           # velho: passou das 26 h
    r = PROC.verificar_backup(ctx)
    assert r["situacao"] == SCH.ERRO and "terminou há 27 h" in r["relato"]
    assert "o limite é 26 h" in r["relato"]
    _recibo_do_mac(tmp_path, banco_ha_h=None)                         # sem a hora do banco
    assert PROC.verificar_backup(ctx)["situacao"] == SCH.ERRO
    _recibo_do_mac(tmp_path, texto="{ quebrado")                      # ilegível
    r = PROC.verificar_backup(ctx)
    assert r["situacao"] == SCH.ERRO and "não se leu" in r["relato"]
    # o servidor em dia não salva o recibo velho: quem vale é o Mac
    estado = tmp_path / "ESTADO_DO_BACKUP.json"
    estado.write_text(json.dumps({"ok": True, "ok_local": True, "ok_fora": True,
                                  "terminou": (SEG - timedelta(hours=1)).isoformat()}), encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_BACKUP_ESTADO, str(estado))
    _recibo_do_mac(tmp_path, banco_ha_h=50)
    r = PROC.verificar_backup(ctx)
    assert r["situacao"] == SCH.ERRO and r["achados"][1]["backup_do_servidor"] == SCH.OK


@pytest.mark.parametrize("extra, trecho", [
    ({"replica_atrasada": True}, "a réplica estava atrasada"),
    ({"replica": {"atrasada": True, "atraso_s": 5400}}, "a réplica estava atrasada"),
    ({"avisos": ["réplica 90 min atrás do servidor"]}, "réplica 90 min atrás do servidor"),
    ({"aviso": "réplica atrasada"}, "réplica atrasada"),
    ({"ok": False}, "não terminou bem"),
])
def test_casa_backup_com_aviso_no_recibo_e_aviso(casa, tmp_path, monkeypatch, extra, trecho):
    monkeypatch.delenv("CARTORIO_GESTAO_COPIAS", raising=False)
    db = casa["db"]
    _recibo_do_mac(tmp_path, **extra)
    r = PROC.verificar_backup(_ctx(db, tmp_path, {"horas": 26}))
    assert r["situacao"] == SCH.AVISO, r["relato"]
    assert r["relato"].startswith("Backup do Mac em dia, com aviso(s): ") and trecho in r["relato"]
    assert r["relato"].count("réplica estava atrasada") <= 1


def test_casa_backup_com_o_completo_fora_da_semana_e_aviso(casa, tmp_path, monkeypatch):
    monkeypatch.delenv("CARTORIO_GESTAO_COPIAS", raising=False)
    db = casa["db"]
    _recibo_do_mac(tmp_path, completo_ha_d=9)
    r = PROC.verificar_backup(_ctx(db, tmp_path, {"horas": 26}))
    assert r["situacao"] == SCH.AVISO and "o último completo é de 17/10/2026" in r["relato"]


@pytest.mark.parametrize("como, situacao, trecho", [
    ({"ensaio_ha_d": None}, "AVISO", "não há ensaio de restauração registrado"),
    ({"ensaio_ha_d": 9}, "AVISO", "o último ensaio de restauração é de 17/10/2026"),
    ({"ensaio_ha_d": -2}, "AVISO", "data adiante de agora"),
    ({"ensaio_ha_d": None, "ensaio": {"terminou": "2026-10-25T10:00:00"}}, "AVISO", "não diz se o ensaio"),
    ({"ensaio_ha_d": None, "ensaio": "ontem"}, "AVISO", "não há ensaio de restauração registrado"),
    ({"ensaio_ok": False}, "ERRO", "REPROVOU"),
    ({"ensaio_ha_d": 8}, "OK", "ensaio de restauração de 18/10/2026"),
])
def test_casa_backup_so_fica_ok_com_ensaio_de_restauracao_aprovado_e_recente(
        casa, tmp_path, monkeypatch, como, situacao, trecho):
    """Banco e completo em dia não bastam: sem ensaio medido, não fica verde."""
    monkeypatch.delenv("CARTORIO_GESTAO_COPIAS", raising=False)
    db = casa["db"]
    _recibo_do_mac(tmp_path, **como)
    r = PROC.verificar_backup(_ctx(db, tmp_path, {"horas": 26}))
    assert r["situacao"] == getattr(SCH, situacao), r["relato"]
    assert trecho in r["relato"]


def test_o_log_da_rotina_de_fora(casa, tmp_path):
    db = casa["db"]
    log = tmp_path / "rotina.log"
    log.write_text("lendo\nFEITO: 0 minutas e tarefas.\n", encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_CNIB_LOG, str(log))
    params = {"chave_config": SCH.CHAVE_CNIB_LOG, "nome": "as minutas", "horas": 10 ** 6,
              "padrao_ok": "FEITO:", "padrao_erro": "Traceback"}
    assert PROC.verificar_log(_ctx(db, tmp_path, params))["situacao"] == SCH.OK
    log.write_text("Traceback (most recent call last)\n", encoding="utf-8")
    assert PROC.verificar_log(_ctx(db, tmp_path, params))["situacao"] == SCH.ERRO


def test_central_sem_credencial_e_aviso_e_nao_queda(casa, tmp_path):
    db = casa["db"]
    for funcao in (PROC.verificar_cra, PROC.verificar_cenprot, PROC.verificar_onr_fila):
        r = funcao(_ctx(db, tmp_path))
        assert r["situacao"] == SCH.AVISO and "credencial" in r["relato"]


def test_cra_em_feriado_nao_cobra_a_remessa(casa, tmp_path):
    """02/11/2026 (Finados) gerou «Ninguém baixou a remessa da CRA hoje» às
    11:30 e às 14:10. Em dia sem expediente a verificação responde OK antes de
    olhar credencial ou Central."""
    db = casa["db"]
    finados = PROC.Contexto(db=db, agora=datetime(2026, 11, 2, 11, 30), pasta_dados=tmp_path,
                            raiz=RAIZ, processo={"codigo": "T", "parametros": {}})
    r = PROC.verificar_cra(finados)
    assert r["situacao"] == SCH.OK and "não é dia útil" in r["relato"]
    sabado = PROC.Contexto(db=db, agora=datetime(2026, 10, 31, 11, 30), pasta_dados=tmp_path,
                           raiz=RAIZ, processo={"codigo": "T", "parametros": {}})
    assert PROC.verificar_cra(sabado)["situacao"] == SCH.OK
    # dia útil continua cobrando (aqui, pela falta da credencial)
    assert PROC.verificar_cra(_ctx(db, tmp_path))["situacao"] == SCH.AVISO


# ---------------------------- PR004: os prazos da casa com a CRA, no banco


def _protesto_sem_retorno(db, dia="2026-10-22"):
    """Um título da CRA protestado num dia, sem arquivo de retorno."""
    with db.transaction() as con:
        bd = banco(con)
        tid = bd.escrever(
            """INSERT INTO pt_titulos(especie, numero_titulo, protocolo, situacao, origem,
                   apresentante_codigo, criado_em)
               VALUES ('DMI', 'T', '2610209901', 'PROTESTADO', 'CRA', '001', %s)
               RETURNING id""", (dia,))[0]["id"]
        bd.escrever("""INSERT INTO pt_atos(titulo_id, tipo, data_ato, criado_em)
                       VALUES (%s, 'PROTESTO', %s, %s)""", (tid, dia, dia))


def _confirmacao_nao_aceita(db, gerada="2026-10-26T08:00:00"):
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO pt_retornos(tipo, apresentante_codigo, dia, nome_arquivo,
                   conteudo, gerado_em) VALUES ('SDTBFOCRT', '001', %s, 'C001.261', 'x', %s)""",
            (gerada[:10], gerada))


def _com_credencial(monkeypatch):
    import centrais_cred as CRED
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)


def _remessa_baixada(db, quando="2026-10-26T08:30:00"):
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO centrais_log(quando, central, operacao, nivel, evento)
               VALUES (%s, 'CRA', 'Remessa', 'INFO', 'REQUISICAO')""", (quando,))


def test_cra_cobra_o_ato_sem_arquivo_aceito_depois_das_11h30(casa, tmp_path, monkeypatch):
    """Auditoria PR003, P6 e P14: retornos fora do prazo passaram sem alarme,
    porque a verificação só olhava a baixa da remessa."""
    db = casa["db"]
    _com_credencial(monkeypatch)
    _remessa_baixada(db)
    sem_teste = {"testar_conexao": False}
    r = PROC.verificar_cra(_ctx(db, tmp_path, sem_teste))
    assert r["situacao"] == SCH.OK and "Nenhum prazo" in r["relato"]
    _protesto_sem_retorno(db)                       # 22/10; o prazo era 23/10, 11:30
    r = PROC.verificar_cra(_ctx(db, tmp_path, sem_teste))
    assert r["situacao"] == SCH.AVISO and "Passaram da hora" in r["relato"]
    [prazo] = [a for a in r["achados"] if a.get("obrigacao")]
    assert prazo["obrigacao"] == "atos_sem_retorno" and prazo["atrasados"] == 1
    assert "2610209901" not in r["relato"]          # o relato fala em números


def test_cra_cobra_a_confirmacao_depois_das_14h10(casa, tmp_path, monkeypatch):
    db = casa["db"]
    _com_credencial(monkeypatch)
    _remessa_baixada(db)
    _confirmacao_nao_aceita(db)
    sem_teste = {"testar_conexao": False}
    antes = PROC.Contexto(db=db, agora=datetime(2026, 10, 26, 11, 30), pasta_dados=tmp_path,
                          raiz=RAIZ, processo={"codigo": "T", "parametros": sem_teste})
    assert PROC.verificar_cra(antes)["situacao"] == SCH.OK
    depois = PROC.Contexto(db=db, agora=datetime(2026, 10, 26, 14, 11), pasta_dados=tmp_path,
                           raiz=RAIZ, processo={"codigo": "T", "parametros": sem_teste})
    r = PROC.verificar_cra(depois)
    assert r["situacao"] == SCH.AVISO
    assert [a["obrigacao"] for a in r["achados"] if a.get("obrigacao")] \
        == ["confirmacoes_nao_aceitas"]


def test_cra_sem_credencial_ainda_diz_o_prazo_vencido(casa, tmp_path):
    db = casa["db"]
    _protesto_sem_retorno(db)
    r = PROC.verificar_cra(_ctx(db, tmp_path))
    assert r["situacao"] == SCH.AVISO
    assert "credencial" in r["relato"] and "Passaram da hora" in r["relato"]


def test_cra_em_feriado_cobra_so_o_prazo_que_ja_passou(casa, tmp_path):
    db = casa["db"]
    _protesto_sem_retorno(db, "2026-10-29")
    finados = PROC.Contexto(db=db, agora=datetime(2026, 11, 2, 11, 30), pasta_dados=tmp_path,
                            raiz=RAIZ, processo={"codigo": "T", "parametros": {}})
    r = PROC.verificar_cra(finados)
    assert r["situacao"] == SCH.AVISO and "não é dia útil" in r["relato"]


def test_cra_que_nao_mede_os_prazos_e_erro(casa, tmp_path, monkeypatch):
    import protesto_roteiro as PRT

    def quebra(con, ctx):
        raise RuntimeError("coluna errada")
    monkeypatch.setattr(PRT, "_cobrar_retorno", quebra)
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.ERRO and "coluna errada" in r["relato"]


# ---------------------------- PR012: remessa baixada × recebida


def _copia_da_cra(tmp_path, quando, bruto=None):
    """A cópia que «Trazer e conferir» guarda antes de ler — com a hora do download."""
    import protesto_cra_imagens as PCIMG
    from test_protesto_cra_xml import _arquivo_xml
    bruto = _arquivo_xml() if bruto is None else bruto
    token = PCIMG.guardar_xml(tmp_path / "arquivos", bruto)
    arquivo = tmp_path / "arquivos" / "Protesto" / "RemessasCRA" / f"{token}.xml"
    os.utime(arquivo, (quando.timestamp(), quando.timestamp()))
    return bruto


def _receber_a_copia(db, bruto, quando):
    import protesto_remessa as PRM
    with db.transaction() as con:
        PRM.receber_xml(con, bruto, ambiente="PRODUCAO", agora=quando, data_extenso="hoje",
                        sv={"livro_apontamento": "1", "folha_apontamento": "1"},
                        apontar=False, confirmar=False, usuario="teste")


def _auditar_download(db, quando, acao="cra_baixar_e_conferir", **detalhe):
    with db.transaction() as con:
        banco(con).escrever(
            "INSERT INTO audit_logs(ts, action, details) VALUES (%s, %s, %s)",
            (quando, acao, json.dumps({"o_que": "pendentes", "tamanho": 1194, **detalhe})))


def _ctx_cra(db, tmp_path, agora):
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": "T", "parametros": {"testar_conexao": False}})


def test_cra_de_30_11_baixada_e_nao_recebida_nao_fica_verde(casa, tmp_path, monkeypatch):
    """30/11/2026: baixada às 13:12, o OK das 14:10 foi falso; entrou às 16:45."""
    db = casa["db"]
    _com_credencial(monkeypatch)
    _remessa_baixada(db, "2026-11-30T13:12:18")
    bruto = _copia_da_cra(tmp_path, datetime(2026, 11, 30, 13, 12))
    r = PROC.verificar_cra(_ctx_cra(db, tmp_path, datetime(2026, 11, 30, 14, 10)))
    assert r["situacao"] == SCH.AVISO
    assert "NÃO RECEBIDA" in r["relato"] and "há 58 min" in r["relato"]
    [m] = [a for a in r["achados"] if "remessas_nao_recebidas" in a]
    [copia] = m["remessas_nao_recebidas"]
    assert (copia["minutos"], copia["lotes"], copia["titulos"]) == (58, 1, 1)
    _receber_a_copia(db, bruto, "2026-11-30T14:11:00")
    r = PROC.verificar_cra(_ctx_cra(db, tmp_path, datetime(2026, 11, 30, 14, 12)))
    assert "NÃO RECEBIDA" not in r["relato"] and "remessas_nao_recebidas" not in str(r["achados"])


def test_cra_de_05_11_continua_cobrada_nos_dias_seguintes(casa, tmp_path, monkeypatch):
    """05/11/2026: consulta «sem remessa» depois do download e nos dias seguintes
    não apaga a que ficou por receber — nem em dia sem expediente."""
    db = casa["db"]
    _com_credencial(monkeypatch)
    _copia_da_cra(tmp_path, datetime(2026, 11, 5, 13, 16))
    _auditar_download(db, "2026-11-05T13:16:28")
    _auditar_download(db, "2026-11-06T12:39:05", resultado="SEM_REMESSA")
    _remessa_baixada(db, "2026-11-06T12:39:05")
    r = PROC.verificar_cra(_ctx_cra(db, tmp_path, datetime(2026, 11, 6, 14, 10)))
    assert r["situacao"] == SCH.AVISO and "há 1 dia" in r["relato"]
    sabado = PROC.verificar_cra(_ctx_cra(db, tmp_path, datetime(2026, 11, 7, 14, 10)))
    assert sabado["situacao"] == SCH.AVISO and "por receber" in sabado["relato"]
    assert PROC.verificar_cra(_ctx_cra(db, tmp_path, datetime(2026, 11, 10, 11, 30)))[
        "situacao"] == SCH.AVISO


def test_cra_recebida_fica_verde_e_diz_o_que_conferiu(casa, tmp_path, monkeypatch):
    db = casa["db"]
    _com_credencial(monkeypatch)
    _remessa_baixada(db)
    bruto = _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 30))
    _receber_a_copia(db, bruto, "2026-10-26T08:35:00")
    with db.transaction() as con:        # o apontamento e o envio não são assunto deste teste
        banco(con).escrever("UPDATE pt_titulos SET situacao='PROTOCOLIZADO'")
    r = PROC.verificar_cra(_ctx(db, tmp_path, {"testar_conexao": False}))
    assert r["situacao"] == SCH.OK and "1 cópia(s) conferida(s)" in r["relato"]


def test_cra_o_mesmo_lote_em_duas_copias_conta_uma_vez(casa, tmp_path):
    import protesto_cra_recebidas as CREC
    bruto = _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 0))
    _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 20), bruto + b"\n")
    with casa["db"].connect() as con:
        m = CREC.medir(con, tmp_path / "arquivos", agora=SEG)
    assert m["copias"] == 2 and len(m["nao_recebidas"]) == 1


def test_cra_copia_ilegivel_avisa_e_relatorio_nao(casa, tmp_path):
    import protesto_cra_recebidas as CREC
    _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 0), b"<?xml version=\"1.0\"?><remessa><hd")
    _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 1),
                  b"<?xml version=\"1.0\"?><relatorio><codigo>0003</codigo></relatorio>")
    with casa["db"].connect() as con:
        m = CREC.medir(con, tmp_path / "arquivos", agora=SEG)
    assert [x["ilegivel"] for x in m["nao_recebidas"]] == ["RemessaXmlError"]
    assert "não abriu" in CREC.frase(m)


def test_cra_baixada_sem_copia_avisa_ate_o_arquivo_entrar(casa, tmp_path):
    """O download da tela da API vai para o computador de quem clicou."""
    import protesto_cra_recebidas as CREC
    db = casa["db"]
    _auditar_download(db, "2026-10-26T08:00:00", "cra_baixar")
    _auditar_download(db, "2026-10-26T08:01:00", "cra_baixar", o_que="desistencias")
    with db.connect() as con:
        m = CREC.medir(con, tmp_path / "arquivos", agora=SEG)
    assert len(m["sem_copia"]) == 1 and "sem cópia" in CREC.frase(m)
    bruto = _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 5))
    _receber_a_copia(db, bruto, "2026-10-26T08:06:00")
    with db.connect() as con:
        assert CREC.frase(CREC.medir(con, tmp_path / "arquivos", agora=SEG)) == ""


def test_cra_sem_a_pasta_das_copias_e_com_download_nao_mediu(casa, tmp_path, monkeypatch):
    """Pasta errada não é «tudo recebido»."""
    db = casa["db"]
    _com_credencial(monkeypatch)
    _remessa_baixada(db)
    _auditar_download(db, "2026-10-26T08:30:00")
    r = PROC.verificar_cra(_ctx(db, tmp_path, {"testar_conexao": False}))
    assert r["situacao"] == SCH.ERRO and "RemessasCRA" in r["relato"]


def test_cra_a_medida_das_remessas_so_le(casa, tmp_path, monkeypatch):
    import cra21_api as CRA
    import protesto_cra_recebidas as CREC

    def nunca(*a, **k):
        raise AssertionError("falou com a CRA")
    monkeypatch.setattr(CRA, "chamar", nunca)
    _copia_da_cra(tmp_path, datetime(2026, 10, 26, 8, 0))
    db = casa["db"]
    with db.connect() as con:
        CREC.medir(con, tmp_path / "arquivos", agora=SEG)
        assert banco(con).valor("SELECT COUNT(*) FROM pt_remessas") == 0
        assert banco(con).valor("SELECT COUNT(*) FROM pt_titulos") == 0
    assert len(list((tmp_path / "arquivos" / "Protesto" / "RemessasCRA").iterdir())) == 1


# ---------------------------- G018: a rodada morta aos 120 s, calada (01/12/2026)


def test_cra_com_a_central_lenta_diz_a_remessa_dentro_do_prazo(casa, tmp_path, monkeypatch):
    """03/11, 24/11 e 01/12/2026 (terças): o teste de ligação baixava a lista de
    apresentantes sem teto, a rodada foi morta aos 120 s sem relato, e o «ninguém
    baixou a remessa» das 11:30 e das 14:10 não chegou a ninguém — a remessa só
    foi baixada depois das 14:10 nos dois dias."""
    import threading
    import time
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    solta, pedidos = threading.Event(), []

    def lenta(ambiente, **k):
        pedidos.append((k.get("prazo"), k.get("tentativas")))
        solta.wait(10)
        return {"ok": True, "motivo": "chegou tarde demais"}

    monkeypatch.setattr(CRA, "diagnostico", lenta)
    inicio = time.monotonic()
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=2))
    gasto = time.monotonic() - inicio
    solta.set()
    assert gasto < 2, f"o teste de ligação segurou a rodada {gasto:.1f} s"
    # T052 (08/12/2026), com a palavra do titular: sem retentativa, e a CRA que
    # estoura o relógio sem ficar calada está LENTA — o veredito é o do banco
    # (aqui, ninguém baixou: AVISO), e não mais ERRO.
    assert pedidos == [(1, 0)]
    assert r["situacao"] == SCH.AVISO
    assert "não chegou inteira em 1 s" in r["relato"]
    assert "Ninguém baixou a remessa da CRA hoje até as 09:00" in r["relato"]
    assert any(a.get("baixadas_hoje") == 0 and a.get("ultima") is None
               for a in r["achados"])


def test_cra_o_teste_de_ligacao_tem_metade_da_rodada_e_no_maximo_45_s(casa, tmp_path,
                                                                        monkeypatch):
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    pedidos = []
    monkeypatch.setattr(CRA, "diagnostico",
                        lambda ambiente, **k: pedidos.append(k) or {"ok": True, "motivo": "ok"})
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=120))
    assert r["situacao"] == SCH.OK
    assert pedidos[-1]["prazo"] == PROC.PRAZO_DO_TESTE_DA_CRA_S == 45
    PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=60))
    assert pedidos[-1]["prazo"] == 30
    # a ordem dos achados de antes: a ligação, depois a baixa
    chaves = [next(iter(a)) for a in r["achados"]]
    assert chaves.index("ligacao") < chaves.index("baixadas_hoje")


def test_cra_que_estoura_dentro_do_teste_vira_nao_respondeu(casa, tmp_path, monkeypatch):
    import cra21_api as CRA
    _com_credencial(monkeypatch)

    def quebra(ambiente, **k):
        raise TimeoutError("timed out")

    monkeypatch.setattr(CRA, "diagnostico", quebra)
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.ERRO and "TimeoutError" in r["relato"]
    assert "Ninguém baixou a remessa" in r["relato"]


# ------------------------- T052: a CRA lenta não é a CRA fora do ar (08/12/2026)


def _cra_que_manda_devagar(monkeypatch, pedidos):
    """A lista que não termina no relógio. Em 07/12 (11:30 e 14:10) e 08/12
    (11:30) ela não chegou inteira em 45 s; às 12:48 de 07/12, chegou em 16,7 s."""
    import threading
    import cra21_api as CRA
    solta = threading.Event()

    def devagar(ambiente, **k):
        pedidos.append(k)
        solta.wait(10)
        return {"ok": True, "motivo": "chegou tarde demais"}

    monkeypatch.setattr(CRA, "diagnostico", devagar)
    return solta


def test_cra_o_relogio_tem_folga_sobre_o_silencio_e_nao_passa_de_3_4_da_rodada(casa, tmp_path):
    assert PROC.FOLGA_DA_CRA_LENTA_S == 15
    for rodada, silencio, teto in ((120, 45, 60), (60, 30, 45), (300, 45, 60),
                                   (2, 1, 1), (4, 2, 3)):
        ctx = _ctx(casa["db"], tmp_path, timeout_s=rodada)
        assert PROC._prazo_do_teste_da_cra(ctx) == silencio, rodada
        assert PROC._teto_do_teste_da_cra(ctx, silencio) == teto, rodada


def test_cra_o_socket_e_o_silencio_sem_retentativa(casa, tmp_path, monkeypatch):
    """Com retentativa, a CRA calada na primeira tentativa chegaria ao fim do
    relógio e passaria por lenta."""
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    pedidos = []
    monkeypatch.setattr(CRA, "diagnostico",
                        lambda ambiente, **k: pedidos.append(k) or {"ok": True, "motivo": "ok"})
    assert PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=120))["situacao"] == SCH.OK
    assert (pedidos[-1]["prazo"], pedidos[-1]["tentativas"]) == (45, 0)


def test_cra_lenta_com_tudo_em_dia_fica_ok_e_diz_que_a_cra_esta_lenta(casa, tmp_path,
                                                                         monkeypatch):
    """07/12/2026 às 14:10: a remessa tinha sido baixada às 12:46 e nada passou
    da hora, mas a rodada deu ERRO só porque a lista não chegou em 45 s."""
    import time
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    pedidos = []
    solta = _cra_que_manda_devagar(monkeypatch, pedidos)
    inicio = time.monotonic()
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=4))
    gasto = time.monotonic() - inicio
    solta.set()
    assert gasto < 4, f"o teste de ligação segurou a rodada {gasto:.1f} s"
    assert (pedidos[0]["prazo"], pedidos[0]["tentativas"]) == (2, 0)
    assert r["situacao"] == SCH.OK, r["relato"]
    assert "A CRA foi consultada hoje" in r["relato"]
    assert ("A CRA respondeu devagar: a lista de apresentantes não chegou inteira em 3 s, "
            "sem ficar 2 s calada.") in r["relato"]
    assert {"ligacao": "lenta", "motivo": "a lista de apresentantes não chegou inteira em 3 s",
            "silencio_s": 2, "teto_s": 3} in r["achados"]
    assert not r.get("erro")


def test_cra_lenta_com_prazo_vencido_continua_aviso(casa, tmp_path, monkeypatch):
    db = casa["db"]
    _com_credencial(monkeypatch)
    _remessa_baixada(db)
    _protesto_sem_retorno(db)
    solta = _cra_que_manda_devagar(monkeypatch, [])
    r = PROC.verificar_cra(_ctx(db, tmp_path, timeout_s=2))
    solta.set()
    assert r["situacao"] == SCH.AVISO
    assert "Passaram da hora" in r["relato"] and "respondeu devagar" in r["relato"]


def test_cra_lenta_conta_a_chamada_fora_do_banco_e_diz_as_duas_coisas(casa, tmp_path,
                                                                        monkeypatch):
    """Com o #746 (T051): a baixa que ficou no arquivo ao lado do banco conta,
    e a lentidão da CRA entra no mesmo relato."""
    import json
    import centrais_log as CLOG
    _com_credencial(monkeypatch)
    arquivo = tmp_path / "fora.log"
    monkeypatch.setattr(CLOG, "registro_fora_do_banco", lambda _db: arquivo)
    arquivo.write_text(json.dumps({
        "quando": SEG.replace(hour=8, minute=39).isoformat(timespec="seconds"),
        "central": "CRA", "operacao": "RemessaPendente", "nivel": "INFO",
        "erro": "OperationalError: database is locked"}) + "\n", encoding="utf-8")
    solta = _cra_que_manda_devagar(monkeypatch, [])
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=2))
    solta.set()
    assert r["situacao"] == SCH.OK, r["relato"]
    assert "1 chamada(s), a última às 08:39" in r["relato"]
    assert CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO in r["relato"]
    assert "A CRA respondeu devagar" in r["relato"]
    assert any(a.get("ligacao") == "lenta" for a in r["achados"])
    assert any(a.get("fora_do_banco") == 1 and a.get("ultima") == "2026-10-26T08:39:00"
               for a in r["achados"])


def test_cra_calada_continua_erro(casa, tmp_path, monkeypatch):
    """O socket estoura antes do relógio (silêncio de `_prazo_do_teste_da_cra`):
    `diagnostico` volta «não consegui falar», e isso é ERRO como antes."""
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    monkeypatch.setattr(CRA, "diagnostico", lambda ambiente, **k: {
        "ok": False, "motivo": "Não consegui falar com a CRA em cra.invalid: timed out."})
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.ERRO
    assert r["relato"].startswith("A CRA não respondeu como devia: Não consegui falar")
    assert "timed out" in r["erro"]
    assert not any(a.get("ligacao") == "lenta" for a in r["achados"])


# ------------------- T053: calada depois de aceitar o pedido é lenta (08/12/2026)

_LEITURA_PAROU = ("Não consegui falar com a CRA em crama.crabr.com.br: The read operation "
                  "timed out. Confira a internet da serventia antes de tentar de novo.")


def test_cra_que_aceitou_e_ficou_calada_esta_lenta_e_nao_fora_do_ar(casa, tmp_path,
                                                                   monkeypatch):
    """08/12/2026 às 13:25, com o T052 já na produção: ERRO «The read operation
    timed out» depois de as chamadas pequenas das 13:00 voltarem 200 em 0,3 s."""
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    monkeypatch.setattr(CRA, "diagnostico",
                        lambda ambiente, **k: {"ok": False, "motivo": _LEITURA_PAROU})
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path, timeout_s=120))
    assert r["situacao"] == SCH.OK, r["relato"]
    assert ("A CRA respondeu devagar: aceitou o pedido da lista de apresentantes e "
            "ficou 45 s sem mandar nada.") in r["relato"]
    assert "Confira a internet" not in r["relato"]
    assert not r.get("erro")
    assert {"ligacao": "lenta", "motivo": _LEITURA_PAROU, "silencio_s": 45, "teto_s": 60,
            "parou_na_leitura": True} in r["achados"]


def test_cra_que_aceitou_e_ficou_calada_sem_baixa_continua_aviso(casa, tmp_path,
                                                                 monkeypatch):
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    monkeypatch.setattr(CRA, "diagnostico",
                        lambda ambiente, **k: {"ok": False, "motivo": _LEITURA_PAROU})
    r = PROC.verificar_cra(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.AVISO
    assert "Ninguém baixou a remessa" in r["relato"] and "respondeu devagar" in r["relato"]


def test_cra_que_parou_antes_do_pedido_chegar_continua_erro(casa, tmp_path, monkeypatch):
    """Sem ligação, sem TLS ou sem conseguir mandar o pedido, a CRA não está ao
    alcance: isso segue ERRO, com o texto do transporte."""
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    for causa in ("timed out", "_ssl.c:1011: The handshake operation timed out",
                  "The write operation timed out", "[Errno 61] Connection refused",
                  "[Errno 8] nodename nor servname provided, or not known"):
        motivo = f"Não consegui falar com a CRA em crama.crabr.com.br: {causa}."
        monkeypatch.setattr(CRA, "diagnostico",
                            lambda ambiente, _m=motivo, **k: {"ok": False, "motivo": _m})
        r = PROC.verificar_cra(_ctx(casa["db"], tmp_path))
        assert r["situacao"] == SCH.ERRO, causa
        assert not any(a.get("ligacao") == "lenta" for a in r["achados"]), causa


def test_cra_que_recusou_a_credencial_nao_vira_lenta(casa, tmp_path, monkeypatch):
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    _remessa_baixada(casa["db"])
    monkeypatch.setattr(CRA, "diagnostico", lambda ambiente, **k: {
        "ok": False, "motivo": "A CRA recusou a credencial. Confira o usuário e a senha."})
    assert PROC.verificar_cra(_ctx(casa["db"], tmp_path))["situacao"] == SCH.ERRO


# ------------- T054: lenta rodada após rodada e nada da CRA certo nelas é ERRO

_LENTA = {"ligacao": "lenta", "motivo": _LEITURA_PAROU, "silencio_s": 45, "teto_s": 60,
          "parou_na_leitura": True}
# As rodadas anteriores sem hora vão de 3 em 3 h antes de SEG (09:00 de 26/10):
# com três antes, 00:00, 03:00 e 06:00 — e a janela das 3 lentas começa às 03:00.
_TRAVADA = ("A CRA aceita o pedido e não responde há 3 rodadas seguidas, e nenhuma chamada "
            "à CRA deu certo desde a rodada de 26/10 às 03:00 (nesta rodada, aceitou o "
            "pedido da lista de apresentantes e ficou 45 s sem mandar nada).")


def _rodadas_antes(db, *rodadas, agora=SEG):
    """As rodadas anteriores do PROTESTO_CRA, a mais velha primeiro, e a de
    agora (RODANDO, às `agora`). Cada rodada é a lista de achados (de 3 em 3 h
    antes de `agora`) ou (hora de início, achados). Devolve o id da de agora."""
    p = _processo(db, "PROTESTO_CRA")
    with db.transaction() as con:
        bd = banco(con)
        for i, rodada in enumerate(rodadas):
            inicio, achados = (rodada if isinstance(rodada, tuple)
                               else (agora - timedelta(hours=3 * (len(rodadas) - i)), rodada))
            bd.escrever(
                """INSERT INTO au_execucoes(processo_id, iniciada_em, terminada_em, situacao,
                                            achados) VALUES (%s, %s, %s, %s, %s)""",
                (p["id"], inicio.isoformat(timespec="seconds"),
                 (inicio + timedelta(minutes=1)).isoformat(timespec="seconds"),
                 SCH.OK, json.dumps(achados)))
        [nova] = bd.escrever(
            """INSERT INTO au_execucoes(processo_id, iniciada_em, situacao)
               VALUES (%s, %s, %s) RETURNING id""",
            (p["id"], agora.isoformat(timespec="seconds"), SCH.RODANDO))
    return nova["id"]


def _ctx_da_rodada(db, tmp_path, execucao_id, timeout_s=120, agora=SEG):
    p = _processo(db, "PROTESTO_CRA")
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"id": p["id"], "codigo": "PROTESTO_CRA", "parametros": {},
                                   "timeout_s": timeout_s},
                         execucao_id=int(execucao_id))


def _chamada_da_cra(db, quando, operacao, status, nivel="INFO"):
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO centrais_log(quando, central, operacao, nivel, evento, status_http)
               VALUES (%s, 'CRA', %s, %s, 'REQUISICAO', %s)""",
            (quando, operacao, nivel, status))


def _calada_depois_de_aceitar(monkeypatch):
    import cra21_api as CRA
    _com_credencial(monkeypatch)
    monkeypatch.setattr(CRA, "diagnostico",
                        lambda ambiente, **k: {"ok": False, "motivo": _LEITURA_PAROU})


def test_cra_lenta_em_n_menos_1_rodadas_seguidas_continua_lenta(casa, tmp_path, monkeypatch):
    """Duas lentas seguidas (esta e a anterior; a de antes foi OK) não bastam."""
    db = casa["db"]
    assert PROC.RODADAS_LENTAS_PARA_ERRO == 3
    _calada_depois_de_aceitar(monkeypatch)
    rodada = _rodadas_antes(db, [_LENTA], [{"ligacao": "ok"}], [_LENTA])
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada))
    assert r["situacao"] == SCH.AVISO, r["relato"]       # ninguém baixou; não é ERRO
    assert "A CRA respondeu devagar: aceitou o pedido" in r["relato"]
    assert "não responde há" not in r["relato"] and not r.get("erro")
    assert _LENTA in r["achados"]


def test_cra_lenta_em_n_rodadas_seguidas_sem_nada_certo_nelas_e_erro(casa, tmp_path,
                                                                    monkeypatch):
    """A CRA travada de vez: aceita o pedido, nunca entrega, e nada dela deu
    certo desde a primeira das 3 rodadas. O 200 de antes da janela (ontem, ou
    hoje às 02:00) e as chamadas da janela que falharam não contam."""
    db = casa["db"]
    _calada_depois_de_aceitar(monkeypatch)
    _chamada_da_cra(db, (SEG - timedelta(days=1)).isoformat(), "RemessaPendente", 200)
    _chamada_da_cra(db, SEG.replace(hour=2).isoformat(), "Cancelamento", 200)
    _chamada_da_cra(db, SEG.replace(hour=8).isoformat(), "Desistencia", None, "ERRO")
    _chamada_da_cra(db, SEG.replace(hour=8, minute=5).isoformat(), "Autorizacao", 503, "ERRO")
    rodada = _rodadas_antes(db, [{"ligacao": "ok"}], [_LENTA], [_LENTA])
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada))
    assert r["situacao"] == SCH.ERRO, r["relato"]
    assert r["relato"].startswith(_TRAVADA), r["relato"]
    assert "Ninguém baixou a remessa da CRA hoje" in r["relato"]
    assert "Confira a internet" not in r["relato"]
    assert r["erro"] == ("CRA travada: lenta em 3 rodadas seguidas e nenhuma chamada 2xx "
                         "desde 2026-10-26T03:00:00")
    [lenta] = [a for a in r["achados"] if a.get("ligacao") == "lenta"]
    assert lenta["travada"] is True and lenta["rodadas_lentas_seguidas"] == 3
    assert lenta["chamadas_certas_desde"] == "2026-10-26T03:00:00"
    assert lenta["parou_na_leitura"] is True
    # A próxima rodada continua a conta (o ERRO também é «lenta»): 4 seguidas.
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_execucoes SET situacao=%s, achados=%s WHERE id=%s",
                            (SCH.ERRO, json.dumps(r["achados"]), rodada))
    seguinte = _rodadas_antes(db)
    r2 = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, seguinte))
    assert r2["situacao"] == SCH.ERRO and "há 4 rodadas seguidas" in r2["relato"]


def test_cra_lenta_em_n_rodadas_com_um_200_hoje_continua_lenta(casa, tmp_path, monkeypatch):
    """Qualquer operação da CRA que deu 200 hoje mostra a CRA de pé."""
    db = casa["db"]
    _calada_depois_de_aceitar(monkeypatch)
    _chamada_da_cra(db, SEG.replace(hour=8).isoformat(), "Desistencia", 200)
    rodada = _rodadas_antes(db, [_LENTA], [_LENTA])
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada))
    assert r["situacao"] == SCH.AVISO, r["relato"]
    assert "A CRA respondeu devagar" in r["relato"] and "não responde há" not in r["relato"]
    assert not r.get("erro")
    assert not any(a.get("travada") for a in r["achados"])


def test_cra_lenta_em_n_rodadas_com_o_200_so_fora_do_banco_continua_lenta(casa, tmp_path,
                                                                         monkeypatch):
    """A chamada que deu certo e o banco não aceitou no log (#746) também conta;
    a recusada que falhou, não."""
    import centrais_log as CLOG
    db = casa["db"]
    _calada_depois_de_aceitar(monkeypatch)
    arquivo = tmp_path / "fora.log"
    monkeypatch.setattr(CLOG, "registro_fora_do_banco", lambda _db: arquivo)

    def linha(operacao, status, nivel):
        return json.dumps({"quando": SEG.replace(hour=8).isoformat(timespec="seconds"),
                           "central": "CRA", "operacao": operacao, "nivel": nivel,
                           "status_http": status,
                           "erro": "OperationalError: database is locked"}) + "\n"

    arquivo.write_text(linha("Autorizacao", None, "ERRO"), encoding="utf-8")
    rodada = _rodadas_antes(db, [_LENTA], [_LENTA])
    assert PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada))["situacao"] == SCH.ERRO
    arquivo.write_text(linha("Autorizacao", None, "ERRO") + linha("Cancelamento", 200, "INFO"),
                       encoding="utf-8")
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada))
    assert r["situacao"] == SCH.AVISO, r["relato"]
    assert "A CRA respondeu devagar" in r["relato"] and not r.get("erro")


def test_cra_que_manda_devagar_em_n_rodadas_sem_nada_certo_hoje_tambem_e_erro(
        casa, tmp_path, monkeypatch):
    """A outra lenta do T052 (manda aos pedaços e não termina no relógio) entra
    na mesma conta."""
    db = casa["db"]
    _com_credencial(monkeypatch)
    rodada = _rodadas_antes(db, [_LENTA], [{"ligacao": "lenta", "silencio_s": 45}])
    solta = _cra_que_manda_devagar(monkeypatch, [])
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada, timeout_s=2))
    solta.set()
    assert r["situacao"] == SCH.ERRO, r["relato"]
    assert r["relato"].startswith(
        "A CRA aceita o pedido e não responde há 3 rodadas seguidas, e nenhuma chamada à "
        "CRA deu certo desde a rodada de 26/10 às 03:00 (nesta rodada, a lista de "
        "apresentantes não chegou inteira em 1 s, sem ficar 1 s calada).")


@pytest.mark.parametrize("dia1, dia2", [
    (datetime(2026, 10, 27), datetime(2026, 10, 28)),     # terça → quarta
    (datetime(2026, 10, 23), datetime(2026, 10, 26)),     # sexta → segunda
])
def test_cra_que_respondeu_na_vespera_nao_e_travada_as_11h30(casa, tmp_path, monkeypatch,
                                                              dia1, dia2):
    """Verificação do #755 (R1): de 28/11 a 08/12, as chamadas da CRA que deram
    certo caíram entre 12:36 e 19:15, e às 11:30 «nada deu certo hoje» vale
    quase sempre. Lenta às 11:30 e às 14:10 do dia 1 (com 200 às 13:00) e
    lenta às 11:30 do dia 2 não é CRA travada; numa janela de 24 h, a
    segunda-feira depois da sexta também daria ERRO. Às 14:10 do dia 2, sem
    nada certo desde as 14:10 do dia 1, é."""
    db = casa["db"]
    _calada_depois_de_aceitar(monkeypatch)
    _chamada_da_cra(db, dia1.replace(hour=13).isoformat(), "RemessaPendente", 200)
    as_11h30 = dia2.replace(hour=11, minute=30)
    rodada = _rodadas_antes(db, (dia1.replace(hour=11, minute=30), [_LENTA]),
                            (dia1.replace(hour=14, minute=10), [_LENTA]), agora=as_11h30)
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, rodada, agora=as_11h30))
    assert r["situacao"] == SCH.AVISO, r["relato"]
    assert "A CRA respondeu devagar" in r["relato"] and not r.get("erro")
    assert not any(a.get("travada") for a in r["achados"])
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_execucoes SET situacao=%s, achados=%s WHERE id=%s",
                            (r["situacao"], json.dumps(r["achados"]), rodada))
    as_14h10 = dia2.replace(hour=14, minute=10)
    seguinte = _rodadas_antes(db, agora=as_14h10)
    r = PROC.verificar_cra(_ctx_da_rodada(db, tmp_path, seguinte, agora=as_14h10))
    assert r["situacao"] == SCH.ERRO, r["relato"]
    assert (f"nenhuma chamada à CRA deu certo desde a rodada de {dia1:%d/%m} às 14:10"
            in r["relato"])


def test_o_sirc_vazio_esta_em_dia(casa, tmp_path):
    assert PROC.verificar_sirc(_ctx(casa["db"], tmp_path))["situacao"] == SCH.OK


# ------------------------------------------------------------------ o cofre trancado no hub


def test_processo_com_credencial_e_cofre_trancado_vira_aviso_e_os_outros_rodam(casa, tmp_path):
    """Máquina reiniciou e ninguém digitou a senha: AVISO «cofre trancado», sem erro técnico."""
    db = casa["db"]
    (tmp_path / AU.PASTA_DOS_SCRIPTS).mkdir()
    (tmp_path / AU.PASTA_DOS_SCRIPTS / "usa_cred.py").write_text("print('nao devia rodar')\n", encoding="utf-8")
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET tipo=%s, alvo=%s, usa_credencial=%s WHERE id=%s",
                            (SCH.SCRIPT, f"{AU.PASTA_DOS_SCRIPTS}/usa_cred.py", "banco_cobranca", p["id"]))
        e = AU._criar_execucao(con, AU.obter(con, p["id"]), disparo=SCH.MANUAL, agendada_para=None,
                               quem="mario", agora=SEG)
    final = AU.executar(db, e, raiz=tmp_path, pasta_dados=tmp_path,
                        rodar=lambda *a, **k: pytest.fail("rodou sem a credencial"))
    assert final["situacao"] == SCH.AVISO and "Cofre trancado" in final["relato"] and not final["erro"]
    assert {a["motivo"] for a in _avisos(db, "CASA_DISCO")} == {SCH.ALERTA}       # pede ao oficial
    # a verificação do sistema que usa credencial também
    q = _processo(db, "CASA_BACKUP")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET usa_credencial='smtp' WHERE id=%s", (q["id"],))
        e2 = AU._criar_execucao(con, AU.obter(con, q["id"]), disparo=SCH.MANUAL, agendada_para=None,
                                quem="mario", agora=SEG)
    assert AU.trabalho(db, e2, pasta_dados=tmp_path)["situacao"] == SCH.AVISO
    # e a sem credencial roda normalmente
    with db.transaction() as con:
        e3 = AU._criar_execucao(con, _processo(db, "CASA_SELADOR"), disparo=SCH.MANUAL, agendada_para=None,
                                quem="mario", agora=SEG)
    assert "Cofre trancado" not in AU.trabalho(db, e3, pasta_dados=tmp_path)["relato"]


def test_a_validade_do_cofre_avisa_90_dias_antes(casa, tmp_path):
    import automacao_cofre as C
    caminho = C.caminho_do_cofre(tmp_path)
    chave = C.criar(caminho, "senha-mestra-de-teste-1", kdf={"nome": "scrypt", "n": 2 ** 10, "r": 8, "p": 1})
    from datetime import date
    hoje = date.today()
    C.gravar_com_chave(caminho, chave, "longe", {"senha": "a1"}, tipo=C.SENHA,
                       validade=(hoje + timedelta(days=300)).isoformat(), por="mario")
    ctx = _ctx(casa["db"], tmp_path, {"dias_antes": 90})
    assert PROC.verificar_validade_do_cofre(ctx)["situacao"] == SCH.OK
    C.gravar_com_chave(caminho, chave, "perto", {"senha": "a1"}, tipo=C.CERTIFICADO,
                       validade=(hoje + timedelta(days=60)).isoformat(), por="mario")
    r = PROC.verificar_validade_do_cofre(ctx)
    assert r["situacao"] == SCH.AVISO and "perto" in r["relato"]
    C.gravar_com_chave(caminho, chave, "velho", {"senha": "a1"}, tipo=C.SENHA,
                       validade=(hoje - timedelta(days=1)).isoformat(), por="mario")
    assert PROC.verificar_validade_do_cofre(ctx)["situacao"] == SCH.ERRO


# ------------------------------------------------------------------ as telas


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _entrar(casa, usuario, papel):
    from tests.conftest import cg_login
    if usuario != "mario":
        casa["db"].create_user(usuario, f"{usuario.title()} Exemplo", SENHA, papel)
    c = casa["app"].test_client()
    cg_login(c, usuario, SENHA)
    return c


def test_as_telas_abrem_para_o_admin(casa):
    c = _entrar(casa, "mario", "ADMIN")
    db = casa["db"]
    _finalizar(db, "CASA_DISCO", SCH.AVISO, SEG, "disco apertado")
    p = _processo(db, "CASA_DISCO")
    with db.connect() as con:
        e = AU.execucoes(con, p["id"])[0]
    for url in ("/automacao", f"/automacao/{p['id']}", f"/automacao/execucoes/{e['id']}",
                "/automacao/configuracao", "/automacao/cofre", "/automacao/cofre/desbloquear"):
        r = c.get(url)
        assert r.status_code == 200, url
    assert "disco apertado" in c.get(f"/automacao/execucoes/{e['id']}").get_data(as_text=True)
    lista = c.get("/automacao").get_data(as_text=True)
    assert "5. Protesto" in lista and "Casa" in lista
    assert lista.index("5. Protesto") < lista.index("CRA — a remessa do dia foi baixada?")
    assert "Pede gente hoje" in lista and "Parou" not in lista
    assert "Automação (rotinas)" in c.get("/").get_data(as_text=True)
    ficha = c.get(f"/automacao/{p['id']}").get_data(as_text=True)
    assert '<select name="robo_oficial">' in ficha and 'value="CASA"' in ficha
    cfg = c.get("/automacao/configuracao").get_data(as_text=True)
    assert "Os robôs" in cfg and "5. Protesto" in cfg and "Casa" in cfg
    assert "agrupado pelo robô da casa" in cfg


def test_o_painel_avisa_o_cofre_trancado_mesmo_sem_processo_de_credencial(casa, monkeypatch):
    # 27/10/2026, pedido do oficial: «muito ruim de chegar e saber que está
    # trancado». O aviso só saía com processo de `usa_credencial`, e nenhum
    # dos de fábrica marca esse campo — o painel ficava calado.
    import automacao_cofre as C
    c = _entrar(casa, "mario", "ADMIN")
    monkeypatch.setattr(C, "estado", lambda **k: {"existe": True, "aberto": False,
                                                  "desde": "2026-10-27T18:06:34"})
    html = c.get("/").get_data(as_text=True)
    assert "cofre trancado" in html and "Abrir o cofre" in html
    monkeypatch.setattr(C, "estado", lambda **k: {"existe": True, "aberto": True,
                                                  "desde": "2026-10-27T18:09:39"})
    assert "cofre trancado" not in c.get("/").get_data(as_text=True)
    monkeypatch.setattr(C, "estado", lambda **k: {"existe": False, "aberto": False, "desde": ""})
    assert "cofre trancado" not in c.get("/").get_data(as_text=True)   # instalação sem cofre


def test_o_gerente_ve_e_nao_mexe(casa):
    c = _entrar(casa, "beatriz", "MANAGER")
    p = _processo(casa["db"], "PROTESTO_CENPROT")
    assert c.get("/automacao").status_code == 200
    assert c.get(f"/automacao/{p['id']}").status_code == 200
    assert c.get("/automacao/configuracao").status_code == 403
    assert c.get("/automacao/cofre").status_code == 403
    assert c.get("/automacao/cofre/desbloquear").status_code == 403
    html = c.get("/automacao").get_data(as_text=True)
    r = c.post(f"/automacao/{p['id']}/pode-agir", data={"pode_agir": "1", "csrf_token": _token(html)})
    assert r.status_code == 403
    assert not _processo(casa["db"], "PROTESTO_CENPROT")["pode_agir"]


def test_o_escrevente_nao_entra(casa):
    c = _entrar(casa, "carla", "USER")
    assert c.get("/automacao").status_code == 403


def test_pode_agir_pela_tela_vai_a_auditoria(casa):
    c = _entrar(casa, "mario", "ADMIN")
    p = _processo(casa["db"], "PROTESTO_CENPROT")
    html = c.get(f"/automacao/{p['id']}").get_data(as_text=True)
    r = c.post(f"/automacao/{p['id']}/pode-agir", data={"pode_agir": "1", "csrf_token": _token(html)},
               follow_redirects=True)
    assert r.status_code == 200 and _processo(casa["db"], "PROTESTO_CENPROT")["pode_agir"]
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM audit_logs WHERE action='AUTOMACAO_PODE_AGIR'") == 1


def test_rodar_agora_so_enfileira(casa):
    c = _entrar(casa, "mario", "ADMIN")
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    html = c.get(f"/automacao/{p['id']}").get_data(as_text=True)
    assert c.post(f"/automacao/{p['id']}/rodar", data={}).status_code == 400        # sem token
    r = c.post(f"/automacao/{p['id']}/rodar", data={"csrf_token": _token(html)}, follow_redirects=True)
    assert "próximo minuto" in r.get_data(as_text=True)
    with db.connect() as con:
        assert AU.execucoes(con, p["id"]) == []                                   # não rodou na tela
    assert _processo(db, "CASA_DISCO")["pedido_manual_em"]
    lancados = []
    _tique(db, lancar=lambda i: lancados.append(i) or 1)                       # o despachante pega
    with db.connect() as con:
        e = AU.execucoes(con, p["id"])[0]
    assert e["disparo"] == SCH.MANUAL and lancados == [e["id"]]
    assert not _processo(db, "CASA_DISCO")["pedido_manual_em"]


def test_editar_a_agenda_pela_tela(casa):
    c = _entrar(casa, "mario", "ADMIN")
    p = _processo(casa["db"], "CASA_DISCO")
    html = c.get(f"/automacao/{p['id']}").get_data(as_text=True)
    dados = {"csrf_token": _token(html), "nome": p["nome"], "descricao": "", "setor": "TI",
             "tipo": SCH.FUNCAO, "alvo": p["alvo"], "parametros": '{"aviso_gb": 30}',
             "dias": ["0", "2"], "forma": "horarios", "horarios": "07:00, 19:00",
             "timeout_s": "60", "max_tentativas": "1", "canal_PAINEL": "1"}
    c.post(f"/automacao/{p['id']}/salvar", data=dados, follow_redirects=True)
    novo = _processo(casa["db"], "CASA_DISCO")
    assert novo["agenda"] == {"dias": [0, 2], "horarios": ["07:00", "19:00"]}
    assert novo["parametros"] == {"aviso_gb": 30} and novo["canais"][SCH.PAINEL] is True
    assert novo["canais"][SCH.EMAIL] is False


def test_desbloquear_pela_tela_so_da_propria_maquina(casa):
    c = _entrar(casa, "mario", "ADMIN")
    assert c.get("/automacao/cofre/desbloquear").status_code == 200
    assert c.get("/automacao/cofre/desbloquear", environ_base={"REMOTE_ADDR": "192.0.2.10"}).status_code == 403


def test_outro_modulo_traz_processos_e_ausente_nao_quebra(monkeypatch):
    """O módulo das despesas (outro PR) traz DESPESAS_PAGAR e DESPESAS_CONCILIAR
    pelo `CATALOGO` dele; se ele não estiver instalado, nada é semeado."""
    import sys
    import types
    import automacao_processos as PROC

    monkeypatch.setattr(PROC, "MODULOS_COM_PROCESSOS", ("modulo_que_nao_existe_xyz",))
    assert PROC.sementes_de_outros_modulos() == []

    falso = types.ModuleType("despesas_falso_teste")
    falso.CATALOGO = [
        {"codigo": "DESPESAS_PAGAR", "nome": "Pagar", "setor": "GESTAO",
         "funcao": "despesas_falso_teste.pagar"},
        {"codigo": "PROTESTO_CRA", "nome": "repetido", "funcao": "x.y"},
        {"codigo": "", "funcao": "sem.codigo"},
    ]
    monkeypatch.setitem(sys.modules, "despesas_falso_teste", falso)
    monkeypatch.setattr(PROC, "MODULOS_COM_PROCESSOS", ("despesas_falso_teste",))
    trazidas = PROC.sementes_de_outros_modulos()
    assert [s["codigo"] for s in trazidas] == ["DESPESAS_PAGAR", "PROTESTO_CRA"]
    assert trazidas[0]["alvo"] == "despesas_falso_teste:pagar"
    assert trazidas[0]["agenda"]["intervalo_min"] == 15

    todas = PROC.todas_as_sementes()
    codigos = [s["codigo"] for s in todas]
    assert codigos.count("PROTESTO_CRA") == 1
    assert "DESPESAS_PAGAR" in codigos


# ------------------------------------------- revisão de segurança de 26/10/2026 (PR #11)


def test_a_tela_so_manda_rodar_funcao_da_lista_e_script_da_pasta_propria(casa, tmp_path):
    """M2: o ADMIN da tela não ganha execução de código no sistema operacional."""
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    raiz = tmp_path / "programa"
    (raiz / AU.PASTA_DOS_SCRIPTS).mkdir(parents=True)
    (raiz / "automacao_processos.py").write_text("", encoding="utf-8")
    (raiz / "tools").mkdir()
    (raiz / "tools" / "migrar.py").write_text("print('perigo')\n", encoding="utf-8")
    (raiz / AU.PASTA_DOS_SCRIPTS / "conferir.py").write_text("print('ok')\n", encoding="utf-8")
    (raiz / AU.PASTA_DOS_SCRIPTS / "lancar.ps1").write_text("Write-Output 1\n", encoding="utf-8")
    (raiz / AU.PASTA_DOS_SCRIPTS / "lancar.cmd").write_text("echo 1\n", encoding="utf-8")
    recusados = [
        (SCH.FUNCAO, "automacao_processos:resultado"),        # existe, mas não é verificação
        (SCH.FUNCAO, "os:system"),
        (SCH.SCRIPT, "tools/migrar.py"),                     # script do pacote, fora da pasta própria
        (SCH.SCRIPT, f"{AU.PASTA_DOS_SCRIPTS}/../tools/migrar.py"),
        (SCH.SCRIPT, f"{AU.PASTA_DOS_SCRIPTS}/lancar.ps1"),
        (SCH.SCRIPT, f"{AU.PASTA_DOS_SCRIPTS}/lancar.cmd"),
        (SCH.SCRIPT, f"{AU.PASTA_DOS_SCRIPTS}/nao_existe.py"),
    ]
    for tipo, alvo in recusados:
        with db.transaction() as con, pytest.raises(AU.AutomacaoError):
            AU.salvar(con, p["id"], {"tipo": tipo, "alvo": alvo}, usuario="mario", raiz=raiz)
    with db.transaction() as con:
        assert AU.salvar(con, p["id"], {"tipo": SCH.FUNCAO, "alvo": "automacao_processos:verificar_disco"},
                         usuario="mario", raiz=raiz)["alvo"] == "automacao_processos:verificar_disco"
        assert AU.salvar(con, p["id"], {"tipo": SCH.SCRIPT, "alvo": f"{AU.PASTA_DOS_SCRIPTS}/conferir.py"},
                         usuario="mario", raiz=raiz)["tipo"] == SCH.SCRIPT
    # toda semente de fábrica continua aceita
    assert all(s["alvo"] in AU.funcoes_permitidas() for s in PROC.todas_as_sementes()
               if s.get("tipo", SCH.FUNCAO) == SCH.FUNCAO)


def test_alvo_gravado_por_fora_da_tela_tambem_nao_roda(casa, tmp_path):
    """M2: a régua vale na hora de rodar — script fora da pasta não roda nem
    recebe o segredo do cofre, e função fora da lista não importa módulo."""
    db = casa["db"]
    (tmp_path / "solto.py").write_text("print('nao devia rodar')\n", encoding="utf-8")
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET tipo=%s, alvo=%s, usa_credencial=%s WHERE id=%s",
                            (SCH.SCRIPT, "solto.py", "banco_cobranca", p["id"]))
        e = AU._criar_execucao(con, AU.obter(con, p["id"]), disparo=SCH.MANUAL, agendada_para=None,
                               quem="mario", agora=SEG)
    final = AU.executar(db, e, raiz=tmp_path, pasta_dados=tmp_path,
                        rodar=lambda *a, **k: pytest.fail("rodou script fora da pasta própria"))
    assert final["situacao"] == SCH.ERRO and AU.PASTA_DOS_SCRIPTS in final["relato"]
    q = _processo(db, "CASA_SELADOR")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET alvo=%s WHERE id=%s", ("os:getcwd", q["id"]))
        e2 = AU._criar_execucao(con, AU.obter(con, q["id"]), disparo=SCH.MANUAL, agendada_para=None,
                                quem="mario", agora=SEG)
    r = AU.trabalho(db, e2, pasta_dados=tmp_path)
    assert r["situacao"] == SCH.ERRO and "não está na lista" in r["relato"]


def test_a_auditoria_da_edicao_leva_os_parametros(casa):
    c = _entrar(casa, "mario", "ADMIN")
    p = _processo(casa["db"], "CASA_DISCO")
    html = c.get(f"/automacao/{p['id']}").get_data(as_text=True)
    dados = {"csrf_token": _token(html), "nome": p["nome"], "descricao": "", "setor": "TI",
             "tipo": SCH.FUNCAO, "alvo": p["alvo"], "parametros": '{"aviso_gb": 31}',
             "dias": ["0"], "forma": "horarios", "horarios": "07:00", "timeout_s": "60",
             "max_tentativas": "1"}
    c.post(f"/automacao/{p['id']}/salvar", data=dados, follow_redirects=True)
    with casa["db"].connect() as con:
        detalhe = banco(con).valor("SELECT details FROM audit_logs WHERE action='AUTOMACAO_ALTERADO' "
                                   "ORDER BY id DESC LIMIT 1")
    assert "aviso_gb" in str(detalhe) and "31" in str(detalhe)


def test_a_verificacao_so_le_arquivo_das_pastas_da_casa_e_nao_mostra_o_texto(casa, tmp_path):
    """M3: o caminho da configuração não abre qualquer arquivo da máquina, e o
    texto do log não vai para `detalhe_tecnico` (que o gerente lê)."""
    db = casa["db"]
    dados = tmp_path / "dados"
    fora = tmp_path / "fora"
    (dados / "logs").mkdir(parents=True)
    fora.mkdir()
    segredo = "linha-secreta-do-arquivo-xyz"
    params = {"chave_config": SCH.CHAVE_CNIB_LOG, "nome": "as minutas", "horas": 10 ** 6,
              "padrao_erro": "."}
    # fora da pasta de dados: não lê
    (fora / "pgpass.log").write_text(segredo + "\n", encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_CNIB_LOG, str(fora / "pgpass.log"))
    r = PROC.verificar_log(_ctx(db, dados, params))
    assert r["situacao"] == SCH.AVISO and "fora da pasta" in r["relato"]
    assert segredo not in json.dumps(r, ensure_ascii=False)
    # dentro da pasta do cofre: não lê
    (dados / "cofre_automacao").mkdir()
    (dados / "cofre_automacao" / "guardiao.log").write_text(segredo + "\n", encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_CNIB_LOG, str(dados / "cofre_automacao" / "guardiao.log"))
    assert PROC.verificar_log(_ctx(db, dados, params))["situacao"] == SCH.AVISO
    # sufixo que não é de log: não lê
    (dados / "logs" / "pgpass.conf").write_text(segredo + "\n", encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_CNIB_LOG, str(dados / "logs" / "pgpass.conf"))
    assert PROC.verificar_log(_ctx(db, dados, params))["situacao"] == SCH.AVISO
    # o log de verdade: lê, julga, e o texto NÃO sai
    (dados / "logs" / "rotina.log").write_text("ERRO: " + segredo + "\n", encoding="utf-8")
    with db.transaction() as con:
        SCH.gravar_config(con, SCH.CHAVE_CNIB_LOG, str(dados / "logs" / "rotina.log"))
    r = PROC.verificar_log(_ctx(db, dados, params))
    assert r["situacao"] == SCH.ERRO
    assert segredo not in json.dumps(r, ensure_ascii=False) and "1 linha" in r["detalhe_tecnico"]
    # o estado do backup: só com o nome dele, e só nas pastas da casa
    (fora / "ESTADO_DO_BACKUP.json").write_text(json.dumps({"ok": True, "terminou": SEG.isoformat()}),
                                                encoding="utf-8")
    (dados / "outro.json").write_text(json.dumps({"ok": True, "terminou": SEG.isoformat()}), encoding="utf-8")
    for caminho in (fora / "ESTADO_DO_BACKUP.json", dados / "outro.json"):
        with db.transaction() as con:
            SCH.gravar_config(con, SCH.CHAVE_BACKUP_ESTADO, str(caminho))
        assert PROC._backup_do_servidor(_ctx(db, dados))["situacao"] == SCH.AVISO, caminho


def test_o_robo_nao_alcanca_a_central_da_automacao(casa):
    """M4: nem a conta de robô que tenha ficado com papel de ADMIN (cadastro antigo)."""
    import selo_robo as SR
    app = casa["app"]
    rotas = [r.endpoint for r in app.url_map.iter_rules() if r.endpoint.startswith("automacao")]
    assert rotas and all(SR.rota_vedada_ao_robo(e) for e in rotas)
    db = casa["db"]
    db.create_user("robo_central", "Robo de Exemplo da Central", SENHA, "USER", eh_robo=1)
    with db.transaction() as con:
        banco(con).escrever("UPDATE users SET role='ADMIN' WHERE username=%s", ("robo_central",))
    from tests.conftest import cg_login
    c = app.test_client()
    cg_login(c, "robo_central", SENHA)
    for url in ("/automacao", "/automacao/configuracao", "/automacao/cofre"):
        assert c.get(url).status_code == 403, url


# ------------------------------------------------------------------ o portal e a caixa-postal no horário


class _Bd:
    """O `connect()`/`transaction()` mínimo, para as rotinas que só os repassam."""

    def __init__(self):
        self.logs = []

    def connect(self):
        from contextlib import nullcontext
        return nullcontext(None)

    transaction = connect

    def get_settings(self):
        return {}

    def log(self, *a, **k):
        self.logs.append((a, k))


def _ctx_falso():
    from types import SimpleNamespace
    return SimpleNamespace(db=_Bd(), agora=SEG, hoje=SEG.date(), processo={})


def test_o_portal_e_a_caixa_postal_entram_na_central_desligados():
    # 27/10/2026: os dois só rodavam no botão — o portal esperava uma tarefa do
    # Agendador que ninguém instalou, e a caixa-postal nem isso.
    sementes = {s["codigo"]: s for s in PROC.todas_as_sementes()}
    assert sementes["PORTAL_ENVIO"]["alvo"] == "portal_cliente:rodar_automacao"
    assert sementes["PORTAL_ENVIO"]["agenda"]["intervalo_min"] == 15
    assert sementes["WHATSAPP_CAIXA_POSTAL"]["alvo"] == "wa_puxar:rodar_automacao"
    assert sementes["WHATSAPP_CAIXA_POSTAL"]["agenda"]["intervalo_min"] == 2


def test_a_rodada_do_portal_diz_o_que_subiu_e_o_que_impediu(monkeypatch):
    import portal_cliente as PC
    monkeypatch.setattr(PC, "enviar", lambda db, **k: {
        "ok": True, "enviados": 3, "removidos": 1, "incompletos": 0, "motivo": ""})
    r = PC.rodar_automacao(_ctx_falso())
    assert r["situacao"] == SCH.OK and "3 protocolo(s) enviado(s)" in r["relato"]
    monkeypatch.setattr(PC, "enviar", lambda db, **k: {
        "ok": False, "enviados": 0, "removidos": 0, "incompletos": 0,
        "motivo": "envio ao portal desligado nas configurações"})
    assert PC.rodar_automacao(_ctx_falso())["situacao"] == SCH.AVISO
    monkeypatch.setattr(PC, "enviar", lambda db, **k: {
        "ok": False, "enviados": 0, "removidos": 0, "incompletos": 0,
        "motivo": "a VPS respondeu HTTP 401: token"})
    assert PC.rodar_automacao(_ctx_falso())["situacao"] == SCH.ERRO


def _sem_os_passos_do_vigia(monkeypatch, feitos=None):
    """Os passos depois da busca (arquivos, IA, aviso, cobrança, paradas) trocados por
    falsos: aqui só se mede a busca, a aplicação, a confirmação e a auditoria.
    29/10/2026: a rodada da automação passou a ser a volta do vigia."""
    import wa_atendente as AT
    import wa_balcao as BALCAO
    import wa_cobranca as COBRANCA
    import wa_midia as MIDIA
    import wa_rotina as ROTINA
    feitos = feitos if feitos is not None else []
    monkeypatch.setattr(BALCAO, "arrumar_entregas_pendentes", lambda db, **k: 0)
    monkeypatch.setattr(MIDIA, "baixar_pendentes",
                        lambda db, **k: feitos.append("arquivos") or {"baixados": 0})
    monkeypatch.setattr(AT, "rodada",
                        lambda db, **k: feitos.append("ia") or {"conversas": []})
    monkeypatch.setattr(ROTINA, "avisar_fora_do_horario",
                        lambda db, **k: feitos.append("avisos") or 0)
    monkeypatch.setattr(COBRANCA, "cobrar",
                        lambda db, **k: feitos.append("cobrados") or 0)
    monkeypatch.setattr(COBRANCA, "encerrar_avisos_atendidos", lambda db, **k: 0)
    monkeypatch.setattr(ROTINA, "encerrar_paradas",
                        lambda db, **k: feitos.append("encerradas") or 0)
    return feitos


def test_a_rodada_da_caixa_postal_busca_aplica_confirma_e_so_audita_o_que_entrou(monkeypatch,
                                                                                 tmp_path):
    import wa_puxar as PX
    import wa_vigia as VIGIA
    feitos = _sem_os_passos_do_vigia(monkeypatch)
    monkeypatch.setattr(VIGIA, "pasta_de_arquivos", lambda db, pasta: tmp_path)
    monkeypatch.setattr(_Bd, "db_path", str(tmp_path / "banco.sqlite3"), raising=False)
    confirmados = []
    monkeypatch.setattr(PX, "buscar_pendentes", lambda con: {"ok": True, "itens": [{"id": "a"}]})
    monkeypatch.setattr(PX, "aplicar_itens", lambda con, itens, **k: {
        "ok": True, "aplicadas": 1, "repetidas": 0, "ids": ["a"]})
    monkeypatch.setattr(PX, "confirmar", lambda con, ids: confirmados.append(ids))
    ctx = _ctx_falso()
    r = PX.rodar_automacao(ctx)
    assert r["situacao"] == SCH.OK and "1 mensagem(ns) nova(s)" in r["relato"]
    assert confirmados == [["a"]] and len(ctx.db.logs) == 1
    assert ctx.db.logs[0][1].get("agente")                   # o robô diz quem é
    monkeypatch.setattr(PX, "aplicar_itens", lambda con, itens, **k: {
        "ok": True, "aplicadas": 0, "repetidas": 0, "ids": []})
    ctx = _ctx_falso()
    PX.rodar_automacao(ctx)
    assert ctx.db.logs == []                                  # vazia não vira linha
    # A VOLTA INTEIRA (29/10/2026): depois da busca vêm os arquivos, a IA, o
    # aviso de fora do horário e as paradas — o atendente com IA não rodava
    # sozinho em lugar nenhum.
    assert feitos[:5] == ["arquivos", "ia", "avisos", "cobrados", "encerradas"]
    monkeypatch.setattr(PX, "buscar_pendentes", lambda con: {"ok": False, "motivo": "caixa HTTP 401"})
    assert PX.rodar_automacao(_ctx_falso())["situacao"] == SCH.AVISO


# ------------------------------------------------- a janela do python (29/10)


@pytest.mark.skipif(sys.platform != "win32", reason="flags de processo do Windows")
def test_o_corredor_nasce_com_console_sem_janela_e_nao_desacoplado():
    """«pq esta abrindo toda hora janelas pyton» — o oficial, 29/10/2026.

    DETACHED_PROCESS faz o Windows ignorar o CREATE_NO_WINDOW; o lançador do
    venv abre o python de verdade como filho, e ele ganhava console visível.
    """
    import subprocess

    flags = AU._flags_desacoplado()
    assert flags & 0x08000000, "sem CREATE_NO_WINDOW"
    assert not flags & 0x00000008, "DETACHED_PROCESS volta a abrir a janela do python filho"
    assert flags & subprocess.CREATE_NEW_PROCESS_GROUP


# --------------------------------------------- o roteiro do protesto (PR012, PR2)


def _obrig(chave, situacao, *, faltam=0, atrasados=0, rotulo=None):
    return {"chave": chave, "rotulo": rotulo or chave, "regra": "r", "situacao": situacao,
            "faltam": faltam, "atrasados": atrasados,
            "lista": [{"texto": f"item de {chave}", "atrasado": bool(atrasados)}],
            "motivo": "sem tabela" if situacao == "SEM_MEDIDA" else ""}


def _roteiro(monkeypatch, *obrigacoes):
    import protesto_roteiro as PRT
    monkeypatch.setattr(PRT, "cobrar_o_dia", lambda con, *, agora, papel=None: [
        {"n": 1, "chave": "c", "titulo": "Conduta", "obrigacoes": list(obrigacoes)}])


def test_roteiro_atrasado_vira_aviso_com_numeros(casa, tmp_path, monkeypatch):
    _roteiro(monkeypatch, _obrig("repasse_do_dia", "ATRASADO", faltam=2, atrasados=2,
                                 rotulo="Repasse"),
             _obrig("cenprot_pendencias", "PENDENTE", faltam=1))
    r = PROC.verificar_roteiro_do_protesto(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.AVISO
    assert "Passaram da hora" in r["relato"] and "2 em «Repasse»" in r["relato"]
    assert [a["situacao"] for a in r["achados"]] == ["ATRASADO", "PENDENTE"]


def test_roteiro_so_pendente_e_ok_e_conta(casa, tmp_path, monkeypatch):
    _roteiro(monkeypatch, _obrig("cenprot_pendencias", "PENDENTE", faltam=3, rotulo="CENPROT"),
             _obrig("edital", "FEITO"))
    r = PROC.verificar_roteiro_do_protesto(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.OK and "3 em «CENPROT»" in r["relato"]


def test_roteiro_nao_repete_o_que_a_cra_ja_cobra(casa, tmp_path, monkeypatch):
    _roteiro(monkeypatch, _obrig("atos_sem_retorno", "ATRASADO", faltam=1, atrasados=1),
             _obrig("edital", "FEITO"))
    r = PROC.verificar_roteiro_do_protesto(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.OK, "o retorno é do PROTESTO_CRA; não toca duas vezes"


def test_roteiro_sem_medida_em_tudo_e_erro(casa, tmp_path, monkeypatch):
    """Não medir não é estar em dia."""
    _roteiro(monkeypatch, _obrig("edital", "SEM_MEDIDA"))
    r = PROC.verificar_roteiro_do_protesto(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.ERRO and "sem tabela" in r["relato"]


def test_roteiro_que_estoura_e_erro_e_nao_ok(casa, tmp_path, monkeypatch):
    import protesto_roteiro as PRT

    def estoura(con, *, agora, papel=None):
        raise RuntimeError("tabela sumiu")

    monkeypatch.setattr(PRT, "cobrar_o_dia", estoura)
    r = PROC.verificar_roteiro_do_protesto(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == SCH.ERRO and "tabela sumiu" in r["relato"]


def test_roteiro_roda_na_casa_de_verdade(casa, tmp_path):
    """Sem dublê: a conta do roteiro roda no banco de teste e não vira ERRO."""
    r = PROC.verificar_roteiro_do_protesto(_ctx(casa["db"], tmp_path))
    assert r["situacao"] in (SCH.OK, SCH.AVISO), r["relato"]


def test_roteiro_nasce_desligado_nos_horarios_do_papel():
    [s] = [s for s in PROC.SEMENTES if s["codigo"] == "PROTESTO_ROTEIRO"]
    assert s["agenda"]["horarios"] == ["08:00", "10:30", "13:30", "17:00"]
    assert PROC.CATALOGO[s["alvo"]] is PROC.verificar_roteiro_do_protesto
    assert "ativo" not in s and "pode_agir" not in s


# ------------------------------------------- o agendador (PR012, 2.3, 02/12/2026)


def test_quem_age_nao_tenta_de_novo_a_rodada_inteira(casa):
    """A segunda volta de quem age mandaria de novo o que saiu antes do erro."""
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET max_tentativas=3, pode_agir=1 WHERE id=%s",
                            (p["id"],))
        e = AU._criar_execucao(con, AU.obter(con, p["id"]), disparo=SCH.MANUAL,
                               agendada_para=None, quem="mario", agora=SEG)
    voltas = []

    def rodar(*a, **k):
        voltas.append(1)
        return {"codigo": 1, "saida": "", "erro": "caiu", "esgotou": False, "segundos": 0}

    final = AU.executar(db, e, rodar=rodar, pausa=lambda s: None)
    assert final["situacao"] == SCH.ERRO and len(voltas) == 1 and final["tentativas"] == 1


def test_quem_so_le_ainda_tenta_de_novo():
    assert AU.tentativas_da_rodada({"max_tentativas": 3, "pode_agir": 0}) == 3
    assert AU.tentativas_da_rodada({"max_tentativas": 3, "pode_agir": 1}) == 1
    assert AU.tentativas_da_rodada({"max_tentativas": None}) == 1


def test_rodar_agora_no_desligado_so_mede(casa, tmp_path, monkeypatch):
    import automacao_processos as PROC_
    db = casa["db"]
    p = _processo(db, "CASA_DISCO")
    with db.transaction() as con:
        banco(con).escrever("UPDATE au_processos SET ativo=0, pode_agir=1 WHERE id=%s", (p["id"],))
        e = AU._criar_execucao(con, AU.obter(con, p["id"]), disparo=SCH.MANUAL,
                               agendada_para=None, quem="mario", agora=SEG)
    visto = {}

    def verificacao(ctx):
        visto["pode_agir"] = ctx.pode_agir
        return {"situacao": "OK", "relato": "medi"}

    monkeypatch.setattr(PROC_, "verificar_disco", verificacao)
    r = AU.trabalho(db, e, pasta_dados=tmp_path)
    assert visto["pode_agir"] is False
    assert r["relato"].startswith("Processo desligado") and "medi" in r["relato"]


def test_rodar_agora_no_ligado_age_como_sempre():
    ligado = {"ativo": 1, "pode_agir": 1}
    assert AU.processo_da_rodada(ligado, {"disparo": SCH.MANUAL}) is ligado
    desligado = {"ativo": 0, "pode_agir": 1}
    assert AU.processo_da_rodada(desligado, {"disparo": SCH.AGENDA}) is desligado
    assert AU.processo_da_rodada(desligado, {"disparo": SCH.MANUAL})["pode_agir"] == 0


# ---------------------------- G018: o log do despachante, com data que o compliance lê


def test_o_tique_escreve_no_log_do_lancador_com_a_data_inteira():
    """Tarefa 859 (03/12/2026): o resumo saía com `dd/mm` e o erro como
    traceback cru, sem data; o compliance não sabia de quando era."""
    import io
    import banco_pg
    import compliance as CP
    log = io.StringIO()
    feito = {"lancadas": [3], "recuperadas": [], "erros": []}
    assert AU.tique_no_log(None, None, saida=log, rodar=lambda db, **k: feito) == 0

    def travado(db, **k):
        raise banco_pg.OperationalError("database is locked")

    def quebrado(db, **k):
        raise KeyError("processo")

    assert AU.tique_no_log(None, None, saida=log, rodar=travado) == 0
    assert AU.tique_no_log(None, None, saida=log, rodar=quebrado) == 1
    linhas = log.getvalue().splitlines()
    assert re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \{", linhas[0])
    assert "tique adiado" in linhas[1] and not linhas[1].startswith(("ERRO", "Traceback"))
    assert re.match(r"ERRO \d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} tique: KeyError", linhas[2])
    assert "Traceback (most recent call last)" in log.getvalue()
    quando = CP.quando_do_erro_no_log(log.getvalue())
    assert quando is not None and abs((datetime.now() - quando).total_seconds()) < 60
    assert CP.gravidade_do_erro_do_servico(log.getvalue(), datetime.now())[0] == "CRITICO"
