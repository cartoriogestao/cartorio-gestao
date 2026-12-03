"""Os ajustes da trava da desistência pendente (T040, verificação de 02/12/2026).

O QUE A VERIFICAÇÃO DO #647 ACHOU, E O QUE ESTES TESTES GUARDAM
    1. A rotina das desistências e o clique do dia chamavam `Desistencia` ao
       mesmo tempo: duas chamadas numa operação que escreve na CRA, e a
       leitura que chegava em segundo ficava NAO_LIDO (IntegrityError no hash
       de `pt_desistencias`), com a rotina em ERRO. Agora quem chama pega a
       VEZ da operação (`pt_cra_vez`); quem chega em segundo não chama. E a
       mesma leitura que chega duas vezes é a mesma, e não NAO_LIDO.
    2. O pedido registrado na ficha não era cobrado por ninguém com a rotina
       desligada: o gestor o acusa, no prazo de `PROTESTO_DESISTENCIA_SEM_BAIXA`.
    3. A ficha dava o motivo errado para não emitir o aviso.
    4. A fila «esperando entrega» mostrava o título com desistência pendente.
    5. A lista do protesto perguntava a desistência linha a linha.
    6. As mutações que sobreviveram: o filtro de `sustacao_revogada`, o dos
       editais do roteiro e a porta da rotina que aceitaria outra operação.
    7. O ato de desistência que fica sem efeito devolve o pedido da ficha.

E A AD NÃO TRAVA («Só o DP trava», o titular, 02/12/2026). Na autorização de
desistência a desistência depende de o devedor pagar as custas (Lei
9.492/1997, art. 16): sem o pagamento, o título segue — intima, vai a edital,
protesta e aparece nas filas. O DP e o pedido da ficha continuam travando.

A REDE É SEMPRE SIMULADA: nenhuma chamada sai para a CRA. Dados fictícios.
"""
from __future__ import annotations

from datetime import date, datetime
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from banco_de_teste import conexao_de_teste  # noqa: E402,F401
from prova_de_intimacao import garantir_anexos, juntar_prova  # noqa: E402
from test_protesto_aviso import AGORA, HOJE, SV, con, titulo  # noqa: E402,F401
from test_protesto_cra_pedidos import NADA_CP, transacao_de  # noqa: E402
from test_protesto_desistencia_pendente import (FRASE, _Db, _ctx, _da_ficha,  # noqa: E402
                                                _dp, _dp_do_titulo, _intimado,
                                                _intimar, _protestar)

import banco_pg  # noqa: E402
import cra21_api as CRA  # noqa: E402
import protesto as PT  # noqa: E402
import protesto_aviso as AV  # noqa: E402
import protesto_cra_pedidos as PCP  # noqa: E402
import protesto_desistencia as DS  # noqa: E402
import protesto_desistencia_recebida as DSR  # noqa: E402
import protesto_desistencia_rotina as ROT  # noqa: E402
import protesto_lista as PL  # noqa: E402
from nucleo_schema import init_nucleo_schema  # noqa: E402
from pt_schema import init_pt_schema  # noqa: E402

DIA = date(2026, 8, 25)


def _pedido_tratado(con, pedido_id):
    PCP.tratar_pedido(con, pedido_id, motivo="Credor confirmou por escrito que não desiste",
                      agora=AGORA, usuario="escrevente.teste", papel="USER")


def _ato(con, titulo_id, tipo, data="2026-08-20"):
    return con.execute(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json, origem,
               cancelado, criado_em) VALUES (?, ?, ?, '{}', 'MANUAL', 0, ?)""",
        (titulo_id, tipo, data, AGORA)).lastrowid


# ================================================ a AD não trava (titular)


def test_a_ad_nao_trava_intima_vai_a_edital_e_protesta(con):
    """«Só o DP trava»: o título com AD aberta segue o fluxo inteiro."""
    a = titulo(con, numero="AD-1/1")
    _dp(con, a, tipo="AD")
    assert PT.desistencia_pendente(con, a) is None
    assert a in {x["titulo_id"] for x in AV.apontados_sem_aviso(con, HOJE)}
    aviso = AV.emitir(con, a, hoje=HOJE, agora=AGORA)
    assert a in {x["titulo_id"] for x in AV.esperando_entrega(con)}
    AV.registrar_entrega(con, aviso["aviso_id"], entregue=False, motivo=11,
                         agora=AGORA)
    assert a in [x["titulo_id"] for x in AV.esperando_edital(con)]
    AV.publicar_edital(con, aviso["aviso_id"], sv=SV, hoje=HOJE, agora=AGORA,
                       justificativa="Devedor não localizado")
    assert con.execute("SELECT COUNT(*) FROM pt_editais").fetchone()[0] == 1

    b = _intimado(con, "AD-2/1")
    _dp(con, b, tipo="AD")
    assert b in [x["id"] for x in PT.esperando_protesto(con, hoje=HOJE)]
    assert _protestar(con, b)["ato_id"]

    c = titulo(con, numero="AD-3/1")
    _dp(con, c, tipo="AD")
    assert _intimar(con, c)["ato_id"]                      # a intimação pessoal
    passo = PL.proximo_passo(con, {"id": c, "situacao": "INTIMADO"}, hoje=HOJE,
                             na_fila=set(), revogados={})
    assert (passo or {}).get("passo") != "desistencia"


def test_o_dp_e_o_pedido_da_ficha_continuam_travando(con):
    dp, ficha, ad = (_intimado(con, n) for n in ("TR-1/1", "TR-2/1", "TR-3/1"))
    _dp(con, dp)
    _da_ficha(con, ficha)
    _dp(con, ad, tipo="AD")
    assert set(PT.desistencias_pendentes(con)) == {dp, ficha}
    assert [x["id"] for x in PT.esperando_protesto(con, hoje=HOJE)] == [ad]
    for tid in (dp, ficha):
        with pytest.raises(PT.ProtestoError, match="não se protesta"):
            _protestar(con, tid)


# ============================================== a vez de chamar (defeito 1)


def _dois_bancos():
    """Duas conexões no MESMO banco de teste — a rotina e o clique."""
    arquivo = Path(tempfile.mkdtemp(prefix="cg_teste_")) / "teste.sqlite3"
    banco_pg.registrar_banco(arquivo)
    c1 = sqlite3.connect(str(arquivo))
    c1.row_factory = sqlite3.Row
    init_nucleo_schema(c1)
    init_pt_schema(c1)
    c1.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    c1.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)",
                   [("ibge_uf", "21"), ("ibge_municipio", "98765")])
    garantir_anexos(c1)
    c1.commit()
    c2 = sqlite3.connect(str(arquivo))
    c2.row_factory = sqlite3.Row
    return c1, c2


@pytest.fixture()
def dois():
    c1, c2 = _dois_bancos()
    yield c1, c2
    for c in (c1, c2):
        try:
            c.rollback()
            c.close()
        except Exception:  # noqa: BLE001
            pass


def _sem_cra_de_verdade(monkeypatch):
    monkeypatch.setattr(ROT, "_tem_credencial", lambda _ctx: True)
    monkeypatch.setattr(CRA, "desistencias", lambda *a, **k: pytest.fail(
        "chamou a CRA de verdade"))


def test_rotina_e_clique_ao_mesmo_tempo_chamam_a_cra_uma_vez(dois, tmp_path,
                                                             monkeypatch):
    """A corrida da verificação: duas conexões, uma barreira, a rotina e
    `trazer_do_dia` no mesmo instante, a CRA simulada devolvendo o mesmo DP.
    Antes: duas chamadas `Desistencia`, a segunda leitura NAO_LIDO e a rotina
    em ERRO. Agora: UMA chamada, e nenhum ERRO nem NAO_LIDO."""
    c1, c2 = dois
    tid = titulo(c1, numero="CO-1/1")
    db1 = _Db(c1)                                    # cria `tasks` antes das threads
    c1.commit()
    bruto = _dp_do_titulo(c1, tid, "CO-1/1")
    c1.commit()
    _sem_cra_de_verdade(monkeypatch)

    chamadas: list[str] = []
    tentativas: list[bool] = []
    os_dois_tentaram = threading.Event()
    real = PCP.pegar_a_vez

    def pegar_contando(transacao, operacao, **kw):
        r = real(transacao, operacao, **kw)
        if operacao == "Desistencia":
            tentativas.append(r["pegou"])
            if len(tentativas) >= 2:
                os_dois_tentaram.set()
        return r
    monkeypatch.setattr(PCP, "pegar_a_vez", pegar_contando)

    def trazer(o_que, nome, com_imagem):
        chamadas.append(o_que)
        if o_que == "desistencias":
            # QUEM PEGOU A VEZ SEGURA A CHAMADA ATÉ O OUTRO TENTAR — sem a
            # vez, os dois passariam por aqui (e o prazo só evita a espera eterna).
            os_dois_tentaram.wait(timeout=10)
            return bruto
        return NADA_CP
    monkeypatch.setattr(ROT, "_porta", lambda _ctx: trazer)

    largada = threading.Barrier(2, timeout=20)
    saida: dict = {}

    def rotina():
        try:
            largada.wait()
            saida["rotina"] = ROT.rodar(_ctx(c1, tmp_path, pode_agir=True, db=db1))
        except BaseException as erro:  # noqa: BLE001
            saida["rotina_erro"] = erro

    def clique():
        try:
            largada.wait()
            saida["clique"] = PCP.trazer_do_dia(
                transacao_de(c2), trazer, dia=DIA, agora=AGORA,
                usuario="escrevente.teste", pasta_reserva=tmp_path)
        except BaseException as erro:  # noqa: BLE001
            saida["clique_erro"] = erro

    linhas = [threading.Thread(target=rotina), threading.Thread(target=clique)]
    for t in linhas:
        t.start()
    for t in linhas:
        t.join(timeout=60)
    assert not any(t.is_alive() for t in linhas)
    assert "rotina_erro" not in saida and "clique_erro" not in saida, saida

    assert chamadas.count("desistencias") == 1, chamadas      # UMA chamada
    assert sorted(tentativas) == [False, True]
    assert saida["rotina"]["situacao"] != "ERRO", saida["rotina"]["relato"]
    dp_do_clique = next(x for x in saida["clique"] if x["tipo"] == "DP")
    assert dp_do_clique["resultado"] in (PCP.RECEBIDO, PCP.EM_ANDAMENTO)
    c1.rollback()
    resultados = [r[0] for r in c1.execute(
        "SELECT resultado FROM pt_cra_consultas WHERE tipo='DP' ORDER BY id")]
    assert resultados == [PCP.RECEBIDO]
    assert PCP.consultas_dp_que_pedem_acao(c1) == []
    assert c1.execute("SELECT COUNT(*) FROM pt_desistencias").fetchone()[0] == 1
    assert c1.execute("SELECT COUNT(*) FROM pt_cra_pedidos WHERE tipo='DP'"
                      ).fetchone()[0] == 1
    assert PT.desistencia_pendente(c1, tid)["origem"] == "CRA"
    # A VEZ FICOU LIVRE, e a rodada seguinte chama — e recebe o MESMO arquivo
    # como já lido, sem virar NAO_LIDO nem ERRO.
    assert c1.execute("SELECT COUNT(*) FROM pt_cra_vez WHERE dono IS NOT NULL"
                      ).fetchone()[0] == 0
    c1.commit()
    os_dois_tentaram.set()
    r = ROT.rodar(_ctx(c1, tmp_path, pode_agir=True, db=db1))
    assert chamadas.count("desistencias") == 2
    assert r["situacao"] != "ERRO", r["relato"]
    assert [x[0] for x in c1.execute(
        "SELECT resultado FROM pt_cra_consultas WHERE tipo='DP' ORDER BY id")
            ] == [PCP.RECEBIDO, PCP.RECEBIDO]
    assert "já tinha chegado" in c1.execute(
        "SELECT mensagem FROM pt_cra_consultas WHERE tipo='DP' ORDER BY id DESC"
    ).fetchone()[0]


def test_a_mesma_leitura_ao_mesmo_tempo_e_a_mesma_e_nao_um_erro(dois,
                                                                monkeypatch):
    """O SELECT pelo hash e o INSERT não são uma coisa só: as duas leituras
    passavam pelo SELECT vazio, e a segunda caía no índice único."""
    c1, c2 = dois
    tid = titulo(c1, numero="HS-1/1")
    c1.commit()
    visto = DS.conferir(c1, _dp_do_titulo(c1, tid, "HS-1/1"))
    c1.commit()
    junto = threading.Barrier(2, timeout=20)
    real = DS.pelo_hash
    vez = threading.local()

    def pelo_hash_juntos(c, assinatura):
        r = real(c, assinatura)
        if not getattr(vez, "ja", False):      # o primeiro SELECT de cada um
            vez.ja = True
            junto.wait()
        return r
    monkeypatch.setattr(DS, "pelo_hash", pelo_hash_juntos)
    saida: dict = {}

    def ler(nome, c):
        try:
            with transacao_de(c)():
                saida[nome] = DS.guardar_arquivo_uma_vez(
                    c, visto, nome_arquivo="DP0012508.261", agora=AGORA,
                    usuario=nome)
        except BaseException as erro:  # noqa: BLE001
            saida[nome + "_erro"] = erro

    linhas = [threading.Thread(target=ler, args=("um", c1)),
              threading.Thread(target=ler, args=("outro", c2))]
    for t in linhas:
        t.start()
    for t in linhas:
        t.join(timeout=60)
    assert "um_erro" not in saida and "outro_erro" not in saida, saida
    assert saida["um"][0] == saida["outro"][0]              # o MESMO arquivo
    assert sorted([saida["um"][1], saida["outro"][1]]) == [False, True]
    c1.rollback()
    assert c1.execute("SELECT COUNT(*) FROM pt_desistencias").fetchone()[0] == 1


def test_com_a_vez_de_outro_o_clique_nao_chama_a_desistencia(con, tmp_path):
    vez = PCP.pegar_a_vez(transacao_de(con), "Desistencia",
                          quem="rotina de teste", agora=AGORA)
    assert vez["pegou"]
    chamadas = []

    def trazer(o_que, nome, com_imagem):
        chamadas.append(o_que)
        return NADA_CP
    linhas = {x["tipo"]: x for x in PCP.trazer_do_dia(
        transacao_de(con), trazer, dia=DIA, agora=AGORA, pasta_reserva=tmp_path)}
    assert chamadas == ["cancelamentos", "autorizacoes"]
    dp = linhas["DP"]
    assert dp["resultado"] == PCP.EM_ANDAMENTO and dp["consulta_id"] is None
    assert "outra consulta já está chamando a CRA (rotina de teste" in dp["frase"]
    assert con.execute("SELECT COUNT(*) FROM pt_cra_consultas WHERE tipo='DP'"
                       ).fetchone()[0] == 0
    # Solta a vez: o clique seguinte chama.
    PCP.soltar_a_vez(transacao_de(con), vez)
    PCP.trazer_do_dia(transacao_de(con), trazer, dia=DIA, agora=AGORA,
                      pasta_reserva=tmp_path)
    assert chamadas.count("desistencias") == 1


def test_com_a_vez_de_outro_a_rotina_nao_chama_e_nao_e_erro(con, tmp_path,
                                                          monkeypatch):
    _sem_cra_de_verdade(monkeypatch)
    monkeypatch.setattr(ROT, "_porta", lambda _ctx: lambda *a: pytest.fail(
        "a rotina chamou a CRA com a vez de outro"))
    PCP.pegar_a_vez(transacao_de(con), "Desistencia", quem="escrevente.teste",
                    agora=AGORA)
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert r["situacao"] == "AVISO"
    assert "não chamou a CRA agora" in r["relato"]
    assert "escrevente.teste" in r["relato"]


def test_a_vez_de_quem_morreu_vence_sozinha(con):
    primeira = PCP.pegar_a_vez(transacao_de(con), "Desistencia", quem="a",
                               agora=AGORA)
    assert not PCP.pegar_a_vez(transacao_de(con), "Desistencia", quem="b",
                               agora=AGORA)["pegou"]
    # outra operação não espera esta
    assert PCP.pegar_a_vez(transacao_de(con), "Cancelamento", quem="b",
                           agora=AGORA)["pegou"]
    con.execute("UPDATE pt_cra_vez SET vence_em = vence_em - interval '1 hour' "
                "WHERE operacao = 'Desistencia'")
    con.commit()
    assert PCP.pegar_a_vez(transacao_de(con), "Desistencia", quem="b",
                           agora=AGORA)["pegou"]
    # o dono antigo não solta a vez do novo
    PCP.soltar_a_vez(transacao_de(con), primeira)
    assert con.execute("SELECT quem FROM pt_cra_vez WHERE operacao='Desistencia' "
                       "AND dono IS NOT NULL").fetchone()[0] == "b"


def test_a_porta_da_rotina_so_traz_desistencias(monkeypatch, tmp_path):
    """Mutação que sobreviveu (M21): a porta aceitar outra operação."""
    import centrais_cred as CRED
    pedidas = []
    monkeypatch.setattr(CRA, "desistencias",
                        lambda nome, ambiente, pasta=None:
                        pedidas.append((nome, ambiente)) or "<sustacao/>")
    trazer = ROT._porta(SimpleNamespace(pasta_dados=tmp_path))
    for outra in ("cancelamentos", "autorizacoes", "remessas"):
        with pytest.raises(CRA.CraError, match="só traz desistências"):
            trazer(outra, "CP0002508.261", True)
    assert pedidas == []
    assert trazer("desistencias", "DP0002508.261", False) == "<sustacao/>"
    assert pedidas == [("DP0002508.261", CRED.PRODUCAO)]


# ============================================== as filas (defeitos 4 e 6)


def test_a_fila_esperando_entrega_nao_mostra_a_desistencia_pendente(con):
    dp, ficha, livre = (titulo(con, numero=n) for n in ("EE-1/1", "EE-2/1",
                                                        "EE-3/1"))
    for tid in (dp, ficha, livre):
        AV.emitir(con, tid, hoje=HOJE, agora=AGORA)
    pedido = _dp(con, dp)
    _da_ficha(con, ficha)
    assert {a["titulo_id"] for a in AV.esperando_entrega(con)} == {livre}
    assert {a["titulo_id"] for a in AV.esperando_entrega(con, hoje=HOJE)} == {livre}
    _pedido_tratado(con, pedido)
    assert {a["titulo_id"] for a in AV.esperando_entrega(con)} == {dp, livre}


def test_a_sustacao_revogada_nao_mostra_a_desistencia_pendente(con):
    """Mutação que sobreviveu (M04): o filtro de `sustacao_revogada`."""
    tid = titulo(con, numero="SR-1/1")
    _ato(con, tid, "SUSTACAO", "2026-08-20")
    _ato(con, tid, "REVOGACAO_SUSTACAO", "2026-08-21")
    assert [x["id"] for x in PT.sustacao_revogada(con, hoje=HOJE)] == [tid]
    pedido = _dp(con, tid)
    assert PT.sustacao_revogada(con, hoje=HOJE) == []
    _pedido_tratado(con, pedido)
    assert [x["id"] for x in PT.sustacao_revogada(con, hoje=HOJE)] == [tid]
    _dp(con, tid, tipo="AD")                         # a AD não tira da fila
    assert [x["id"] for x in PT.sustacao_revogada(con, hoje=HOJE)] == [tid]
    _da_ficha(con, tid)
    assert PT.sustacao_revogada(con, hoje=HOJE) == []


def test_os_editais_do_roteiro_nao_mostram_a_desistencia_pendente(con):
    """Mutação que sobreviveu (M09): o filtro dos editais do roteiro."""
    import protesto_roteiro as PRT

    def esperando():
        [o] = [x for x in PRT._cobrar_editais(
                   con, {"agora": datetime(2026, 8, 25, 11), "hoje": DIA,
                         "dia": HOJE})
               if x["chave"] == "avisos_esperando_edital"]
        return {i["args"]["titulo_id"] for i in o["lista"]}
    dp, ficha, ad = (titulo(con, numero=n) for n in ("ED-1/1", "ED-2/1",
                                                     "ED-3/1"))
    for tid in (dp, ficha, ad):
        aviso = AV.emitir(con, tid, hoje=HOJE, agora=AGORA)
        AV.registrar_entrega(con, aviso["aviso_id"], entregue=False, motivo=11,
                             agora=AGORA)
    assert esperando() == {dp, ficha, ad}
    _dp(con, dp)
    _da_ficha(con, ficha)
    _dp(con, ad, tipo="AD")
    assert esperando() == {ad}


# ============================================= a lista do protesto (defeito 5)


def test_a_lista_le_as_desistencias_da_pagina_numa_consulta_so(con, monkeypatch):
    import rs_schema
    rs_schema.init_rs_schema(con)          # a lista lê a Intimação Digital
    ids = [titulo(con, numero=f"LI-{i}/1") for i in range(6)]
    _dp(con, ids[1])
    _da_ficha(con, ids[4])
    _dp(con, ids[5], tipo="AD")
    lidas = []
    real = PT.desistencias_pendentes

    def uma_vez(c, titulo_ids=None):
        lidas.append(sorted(titulo_ids or []))
        return real(c, titulo_ids)
    monkeypatch.setattr(PT, "desistencias_pendentes", uma_vez)
    monkeypatch.setattr(PT, "desistencia_pendente", lambda *a, **k: pytest.fail(
        "a lista perguntou a desistência linha a linha"))
    r = PL.listar(con, PL.ler_filtro({}), hoje=HOJE)
    assert len(lidas) == 1 and set(lidas[0]) == set(ids)
    passos = {int(l["id"]): (l["proximo"] or {}).get("passo") for l in r["linhas"]}
    assert {t for t, p in passos.items() if p == "desistencia"} == {ids[1], ids[4]}


# ================================================== o gestor (defeito 2 e AD)


def test_o_gestor_cobra_o_pedido_da_ficha_no_prazo_da_desistencia():
    import gestor_destino as GDS
    import gestor_protesto as GP
    import gestor_rotina as GR
    from test_gestor_protesto import _banco, _regras, _titulo_da_cra
    con = _banco()
    tid = _titulo_da_cra(con, "2611109901", "APONTADO")
    pedido = DSR.registrar(con, tid, recebido_em="2026-11-13",
                           quem_pediu="LOJA CENTRAL LTDA", canal="BALCAO",
                           agora="2026-11-13T10:00:00", usuario="escrevente.teste")
    # O MESMO PRAZO DE `PROTESTO_DESISTENCIA_SEM_BAIXA`: o dia útil seguinte.
    assert "PROTESTO_DESISTENCIA_DA_FICHA" not in _regras(
        GP.conferir(con, date(2026, 11, 16)))
    [a] = _regras(GP.conferir(con, date(2026, 11, 17)))["PROTESTO_DESISTENCIA_DA_FICHA"]
    assert a["gravidade"] == "VENCIDO" and a["prazo"] == "2026-11-16"
    assert a["chave"] == f"PT_DESIST_FICHA:{pedido['pedido_id']}"
    assert "no balcão" in a["titulo"] and "2611109901" in a["titulo"]
    assert "LOJA CENTRAL" not in a["titulo"] + a["detalhe"]
    # vira tarefa do escrevente, com rótulo, como a vizinha
    assert GDS.destino("PROTESTO_DESISTENCIA_DA_FICHA") == GDS.ESCREVENTE
    assert "PROTESTO_DESISTENCIA_DA_FICHA" not in GR.REGRAS_SEM_TAREFA
    assert "PROTESTO_DESISTENCIA_DA_FICHA" in GR.ROTULOS
    # resolvido (recusado), sai
    DSR.recusar(con, pedido["pedido_id"], motivo="Pedido de quem não é o credor",
                agora="2026-11-17T09:00:00", usuario="escrevente.teste")
    assert "PROTESTO_DESISTENCIA_DA_FICHA" not in _regras(
        GP.conferir(con, date(2026, 11, 17)))


def test_a_parte_do_pedido_da_ficha_que_quebra_segura_os_achados(monkeypatch):
    import gestor_conferencia as GC
    import gestor_protesto as GP
    from test_gestor_protesto import _banco, _regras

    def quebra(*a, **k):
        raise RuntimeError("coluna errada")
    monkeypatch.setattr(GP, "_desistencias_da_ficha", quebra)
    [a] = _regras(GP.conferir(_banco(), date(2026, 11, 17)))[
        "PROTESTO_DESISTENCIA_DA_FICHA"]
    assert a["gravidade"] == "NAO_MEDIU"
    assert GC.esta_segurado(a["segura"], "PROTESTO_DESISTENCIA_DA_FICHA", "x")


def test_a_ad_no_gestor_e_so_aviso():
    import gestor_destino as GDS
    import gestor_rotina as GR
    from test_gestor_protesto import _cra, _banco, _pedido, _titulo_da_cra
    con = _banco()
    tid = _titulo_da_cra(con, "2611109902", "APONTADO")
    _pedido(con, "AD", "PENDENTE", "2026-11-13T13:16:00", tid, "2611109902")
    regras = _cra(con, date(2026, 11, 17))
    assert "PROTESTO_DESISTENCIA_SEM_BAIXA" not in regras
    [a] = regras["PROTESTO_AUTORIZACAO_DE_DESISTENCIA"]
    assert a["gravidade"] == "ATENCAO" and a["prazo"] is None
    assert "não trava" in a["detalhe"].lower() or "NÃO trava" in a["detalhe"]
    assert "PROTESTO_AUTORIZACAO_DE_DESISTENCIA" in GR.REGRAS_SEM_TAREFA
    assert GDS.destino("PROTESTO_AUTORIZACAO_DE_DESISTENCIA") != GDS.ESCREVENTE
    # o DP continua VENCIDO
    _pedido(con, "DP", "PENDENTE", "2026-11-13T13:16:00", tid, "2611109902")
    [d] = _cra(con, date(2026, 11, 17))["PROTESTO_DESISTENCIA_SEM_BAIXA"]
    assert d["gravidade"] == "VENCIDO"


# ================================================= a ficha (defeito 3 e AD)


def test_a_ficha_diz_que_o_aviso_nao_sai_por_causa_da_desistencia(s):
    from test_protesto_aviso_web import titulo_apontado
    from test_protesto_desistencia_pendente_web import _ficha, _registrar
    tid = titulo_apontado(s)
    _registrar(s, tid, anexo=False)
    ficha = " ".join(_ficha(s, tid).split())
    assert "data-aviso-barrado-pela-desistencia" in ficha
    assert "tem desistência pendente; não se emite aviso" in ficha
    assert "Só se emite aviso de título" not in ficha


def test_a_ficha_mostra_a_ad_e_continua_intimando(s):
    from test_protesto_aviso_web import _con, titulo_apontado
    from test_protesto_desistencia_pendente_web import _ficha
    tid = titulo_apontado(s)
    c = _con(s)
    _dp(c, tid, tipo="AD")
    c.commit()
    c.close()
    ficha = " ".join(_ficha(s, tid).split())
    assert "data-ad-nao-trava" in ficha and "Lei 9.492/1997, art. 16" in ficha
    assert 'id="lancar-INTIMACAO"' in ficha
    assert "data-desistencia-pendente" not in ficha


# ======================================= o ato sem efeito (caso de canto 7)


def test_o_ato_de_desistencia_sem_efeito_devolve_o_pedido_da_ficha(cg_casa):
    from bd_nativo import banco
    from test_correcoes_de_oficio import (_aprovar, _ato as _ato_cdo, _pessoas,
                                          _propor, _titulo)
    db = cg_casa["db"]
    p = _pessoas(db)
    tid = _titulo(db, "APONTADO", "CF-1/1")
    _ato_cdo(db, tid, "APONTAMENTO")
    with db.transaction() as c:
        pedido = DSR.registrar(c, tid, recebido_em=AGORA[:10],
                               quem_pediu="LOJA CENTRAL LTDA", canal="EMAIL",
                               agora=AGORA, usuario="escrevente.teste")["pedido_id"]
        ato = PT.lancar_desistencia(c, tid, motivo="Pedido do credor por e-mail",
                                    agora=AGORA, usuario="escrevente.teste")["ato_id"]
    with db.connect() as c:
        assert PT.desistencia_pendente(c, tid) is None
    r = _propor(db, p["carla"], "PT_ATO_SEM_EFEITO", {"ato_ids": [ato]})
    assert r["ok"], r
    assert any(f"pedido de desistência {pedido}" in x for x in r.get("avisos", []))
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    with db.connect() as c:
        linha = banco(c).um("SELECT estado, ato_id FROM pt_desistencias_recebidas "
                            "WHERE id = %s", (pedido,))
        assert (linha["estado"], linha["ato_id"]) == ("PENDENTE", None)
        assert banco(c).valor("SELECT situacao FROM pt_titulos WHERE id = %s",
                              (tid,)) == "APONTADO"
        # A TRAVA VOLTOU: não se intima.
        assert PT.desistencia_pendente(c, tid)["tabela"] == "pt_desistencias_recebidas"
        with pytest.raises(PT.ProtestoError, match=FRASE):
            _intimar(c, tid)


@pytest.fixture()
def s(cg_casa):
    from test_protesto_aviso_web import _sessao
    return _sessao(cg_casa)


_ = juntar_prova  # usado pelos auxiliares importados
