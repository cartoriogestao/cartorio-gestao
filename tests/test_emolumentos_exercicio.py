"""A virada da tabela de emolumentos: carga de 2027 e a escolha pelo protocolo.

`emolumentos_2026.json` é a tabela de 2026 INTEIRA da casa (571 itens e 270
faixas, valores públicos do Tribunal). A de 2027 vem do PDF da Resolução-GP
120/2026; conferir uma contra a outra vezes o índice é conferir duas fontes
independentes.

A regra que mais importa: o ato PROTOCOLIZADO em 2026 não leva o reajuste
(art. 1º, parágrafo único), mesmo cobrado e selado em 2027.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste      # noqa: E402

import ato_selado as AS                           # noqa: E402
import custas                                     # noqa: E402
import emolumentos as EMOL                        # noqa: E402
import emolumentos_2027 as T27                    # noqa: E402
import emolumentos_exercicio as EXERC             # noqa: E402
from bd_nativo import banco                       # noqa: E402
from caixa_schema import centavos, init_caixa_schema  # noqa: E402

BASE = json.loads((Path(__file__).parent / "emolumentos_2026.json").read_text("utf-8"))
AGORA = "2027-01-04T08:00:00"
V26, V27 = 10022, T27.CODIGO


def semear_2026(bd) -> None:
    """A tabela como está na produção: uma vigência marcada, SEM período."""
    bd.escrever("INSERT INTO cx_vigencias(codigo, descricao, vigente, servicos, faixas) "
                "VALUES (10021,'Vigência 10021',0,0,0), (%s,'Vigência 10022',1,571,270)", (V26,))
    for cod, tj, desc, ativo, e, ferc, femp, fadep, ferrfis, total in BASE["servicos"]:
        bd.escrever("INSERT INTO cx_servicos(codigo, codigo_tj, descricao, descricao_norm, ativo) "
                    "VALUES (%s,%s,%s,%s,%s)", (cod, tj, desc, EMOL._norm(desc), ativo))
        bd.escrever("INSERT INTO cx_servico_valores(servico, vigencia, emolumentos, ferc, femp, "
                    "fadep, ferrfis, total) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (cod, V26, e, ferc, femp, fadep, ferrfis, total))
    for tab, tj, de, ate, e, ferc, femp, fadep, ferrfis, total in BASE["faixas"]:
        bd.escrever("INSERT INTO cx_faixas(tabela, vigencia, de, ate, codigo_tj, emolumentos, ferc, "
                    "femp, fadep, ferrfis, total) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tab, V26, de, ate, tj, e, ferc, femp, fadep, ferrfis, total))


@pytest.fixture()
def con():
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    for t in ("users", "ri_protocolos", "ri_matriculas"):
        c.execute(f"CREATE TABLE IF NOT EXISTS {t} (id INTEGER PRIMARY KEY)")
    init_caixa_schema(c)
    semear_2026(banco(c))
    c.commit()
    return c


@pytest.fixture()
def hoje(monkeypatch):
    """Põe o relógio das custas no dia pedido."""
    def por(dia: str):
        class Dia(date):
            @classmethod
            def today(cls):
                return cls.fromisoformat(dia)
        monkeypatch.setattr(custas, "date", Dia)
        monkeypatch.setattr(EMOL, "date", Dia)
    return por


@pytest.fixture()
def casa(cg_casa_logada, hoje):
    with cg_casa_logada["db"].transaction() as c:
        bd = banco(c)
        for t in ("cx_servico_valores", "cx_faixas", "cx_servicos", "cx_vigencias"):
            bd.escrever(f"DELETE FROM {t}")
        semear_2026(bd)
    hoje("2027-01-04")
    return cg_casa_logada


def protocolo(con, abertura: str, *, tipo="SERVICO", desde=None) -> int:
    return int(banco(con).escrever(
        "INSERT INTO cx_protocolos(numero, data_abertura, tipo, servico_desde, criado_em) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (f"P{abertura}{tipo}{desde}", abertura, tipo, desde, AGORA))[0]["id"])


def servico(tj: str) -> int:
    return next(s[0] for s in BASE["servicos"] if s[1] == tj)


# ------------------------------------------------------------------- a carga

def test_a_tabela_de_2027_e_a_de_2026_vezes_o_indice_em_todos_os_itens(con):
    s = EXERC.situacao(con)
    assert s["divergencias"] == []
    assert (s["itens"], s["faixas"], s["carregada"]) == (430, 270, False)


def test_a_carga_so_acrescenta_e_nao_toca_na_de_2026(con, hoje):
    hoje("2026-12-31")
    bd = banco(con)
    ler = lambda v: (bd.ler("SELECT * FROM cx_servico_valores WHERE vigencia=%s ORDER BY id", (v,)),
                     bd.ler("SELECT * FROM cx_faixas WHERE vigencia=%s ORDER BY id", (v,)))
    antes, servicos = ler(V26), bd.ler("SELECT * FROM cx_servicos ORDER BY codigo")
    rel = EXERC.carregar(con, agora=AGORA)
    assert ler(V26) == antes
    assert bd.ler("SELECT * FROM cx_servicos ORDER BY codigo") == servicos
    novos, faixas = ler(V27)
    assert (len(novos), len(faixas), rel["itens"], rel["faixas"]) == (571, 270, 430, 270)
    # só o FERC do 15.17, que o Tribunal arredonda assim também em 2026
    assert [d["servico"] for d in EMOL.conferir_fundos(con, V27)["exemplos"]] == [servico("15.17")]
    for r in novos + faixas:
        assert centavos(r["total"]) == sum(
            centavos(r[c]) for c in ("emolumentos", "ferc", "femp", "fadep", "ferrfis"))


def test_carregar_duas_vezes_nao_duplica(con, hoje):
    hoje("2026-12-31")
    EXERC.carregar(con, agora=AGORA)
    assert EXERC.carregar(con, agora=AGORA)["ja_carregada"] is True
    assert banco(con).valor("SELECT count(*) FROM cx_faixas WHERE vigencia=%s", (V27,)) == 270


def test_um_valor_que_nao_fecha_recusa_a_tabela_inteira(con):
    bd = banco(con)
    bd.escrever("UPDATE cx_servico_valores SET emolumentos='99,99' WHERE servico=%s AND vigencia=%s",
                (servico("16.1"), V26))
    with pytest.raises(EXERC.ExercicioError, match="16.1.*Nada foi gravado"):
        EXERC.carregar(con, agora=AGORA)
    assert bd.valor("SELECT count(*) FROM cx_vigencias WHERE codigo=%s", (V27,)) == 0


@pytest.mark.parametrize("sql", [
    "DELETE FROM cx_servico_valores WHERE servico=%s" % servico("16.1"),
    "DELETE FROM cx_faixas WHERE codigo_tj='16.3.4'",
    "UPDATE cx_faixas SET de='9.000,00' WHERE codigo_tj='16.3.4'"])
def test_item_ou_faixa_faltando_ou_deslocada_recusa(con, sql):
    banco(con).escrever(sql)
    with pytest.raises(EXERC.ExercicioError):
        EXERC.carregar(con, agora=AGORA)


def test_importar_do_sistema_antigo_nao_apaga_a_tabela_de_2027(con, tmp_path):
    EXERC.carregar(con, agora=AGORA)
    for nome in ("dom_servico.jsonl", "dom_servico_tabela.jsonl"):
        (tmp_path / nome).write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="Nada foi alterado"):
        EMOL.importar(con, tmp_path)
    assert banco(con).valor("SELECT count(*) FROM cx_faixas WHERE vigencia=%s", (V27,)) == 270


# ----------------------------------------------------- quem escolhe é a data

def test_sem_a_carga_nada_muda(con, hoje):
    hoje("2027-01-04")
    assert EMOL.vigencia_em_vigor(con) == V26
    assert EMOL.valor_do_servico(con, servico("16.1"))["vigencia"] == V26


def test_a_tabela_vira_sozinha_em_1_de_janeiro(con, hoje):
    hoje("2026-12-31")
    EXERC.carregar(con, agora=AGORA)
    assert EMOL.vigencia_em_vigor(con) == V26
    assert EMOL.teto_geral(con) == 2138093
    hoje("2027-01-01")                      # ninguém tocou no banco
    assert EMOL.vigencia_em_vigor(con) == V27
    assert EMOL.valor_do_servico(con, servico("16.1"))["total"] == "45,48"
    assert EMOL.teto_geral(con) == 2242618  # art. 2º da Resolução
    achado = [r for r in EMOL.buscar(con, "16.1") if r["codigo_tj"] == "16.1"][0]
    assert achado["total"] == "45,48"


def test_o_ato_de_antes_de_2026_nao_salta_para_a_tabela_de_2027(con, hoje):
    hoje("2027-01-04")
    antes = custas.vigencia_do_dia(con, "2025-06-10")["codigo"]
    EXERC.carregar(con, agora=AGORA)
    v = custas.vigencia_do_dia(con, "2025-06-10")
    assert (v["codigo"], v["exata"]) == (antes, False) == (V26, False)


@pytest.mark.parametrize("abertura,tipo,desde,vigencia,total", [
    ("2026-12-30", "SERVICO", None, V26, "43,37"),
    ("2027-01-04", "SERVICO", None, V27, "45,48"),
    ("2026-12-30", "ORCAMENTO", None, V27, "45,48"),
    ("2026-12-20", "SERVICO", "2027-01-04", V27, "45,48"),
    ("2026-12-20", "SERVICO", "2026-12-22", V26, "43,37")])
def test_o_protocolo_escolhe_a_tabela(con, hoje, abertura, tipo, desde, vigencia, total):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    v = EMOL.vigencia_do_protocolo(con, protocolo(con, abertura, tipo=tipo, desde=desde))
    assert v == vigencia
    assert EMOL.calcular_item(con, servico=servico("16.1"), vigencia=v)["total"] == total


def test_a_faixa_tambem_e_a_do_ano_do_protocolo(con, hoje):
    """R$ 7.500,00: a 1ª faixa do 13.1 em 2027, e a 2ª em 2026."""
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    de = lambda dia: EMOL.faixa_por_valor(
        con, "7.500,00", 3, EMOL.vigencia_do_protocolo(con, protocolo(con, dia)))["codigo_tj"]
    assert (de("2026-12-30"), de("2027-01-04")) == ("13.1.2", "13.1.1")


# ------------------------------------------------------------- a versão no selo

def _envelopes():
    return ({"dadosSelo": {"versaoTabelaDeCustas": "0220260101", "codigoTipoAto": "16.1"}},
            {"ato": {"codigo": "13.17.2", "codigoTabelaCusta": "0520260101"}},
            {"x": [{"versaoTabelaDeCustas": "0120260101"}]})


@pytest.mark.parametrize("abertura,data", [("2026-12-30", "20260101"), ("2027-01-04", "20270101"),
                                           (None, "20270101")])
def test_o_selo_leva_a_versao_da_tabela_que_cobrou(con, hoje, abertura, data):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    pid = protocolo(con, abertura) if abertura else None
    for dados in _envelopes():
        copia = json.dumps(dados)
        novo = json.dumps(EXERC.versao_no_envelope(con, dados, protocolo_id=pid, hoje=AGORA))
        assert re.findall(r'"0[125](\d{8})"', novo) == [data]
        assert json.dumps(dados) == copia, "o envelope recebido não se altera"
        assert novo.replace(data, "20260101") == copia, "só a data muda"


def test_antes_da_virada_o_selo_sai_como_veio_sem_ler_o_banco():
    envelope = _envelopes()[0]
    assert EXERC.versao_no_envelope(None, envelope, protocolo_id=1,
                                    hoje="2026-12-31T23:59:00") is envelope


def test_no_protesto_a_versao_e_a_da_protocolizacao_do_titulo(con, hoje):
    """Apontado em 2026 e retirado em 2027: vale a protocolização. O cancelamento,
    não: o CN-MA (art. 925, § 11, II) manda a tabela do dia do pedido."""
    from nucleo_schema import init_nucleo_schema
    from pt_schema import init_pt_schema
    hoje("2027-01-04")
    init_nucleo_schema(con)
    init_pt_schema(con)
    EXERC.carregar(con, agora=AGORA)
    bd = banco(con)
    tit = bd.escrever("INSERT INTO pt_titulos(especie, numero_titulo, situacao, origem, criado_em) "
                      "VALUES ('DMI','1/1','APONTADO','CRA',%s) RETURNING id",
                      ("2026-12-28T09:00:00",))[0]["id"]
    datas = {}
    for tipo, dia in (("APONTAMENTO", "2026-12-28"), ("DESISTENCIA", "2027-01-04"),
                      ("CANCELAMENTO", "2027-01-04")):
        ato = bd.escrever("INSERT INTO pt_atos(titulo_id, tipo, data_ato, origem, criado_em) "
                          "VALUES (%s,%s,%s,'MANUAL',%s) RETURNING id", (tit, tipo, dia, AGORA))[0]["id"]
        envelope = {"ato": {"codigo": "17.4", "codigoTabelaCusta": "0320260101"}}
        datas[tipo] = EXERC.versao_no_envelope(con, envelope, tabela="pt_atos", ato_id=ato,
                                               hoje=AGORA)["ato"]["codigoTabelaCusta"]
    assert datas == {"APONTAMENTO": "0320260101", "DESISTENCIA": "0320260101",
                     "CANCELAMENTO": "0320270101"}


@pytest.mark.parametrize("abertura,data", [("2026-12-30", "20260101"), ("2027-01-04", "20270101")])
def test_obter_selo_manda_ao_aparelho_a_versao_do_protocolo_que_pagou(casa, monkeypatch, abertura, data):
    """O caminho inteiro, com o item pago no protocolo. O aparelho é dublê."""
    import selador_cliente as CL
    import caixa_protocolo as CXP
    db, visto = casa["db"], {}
    monkeypatch.setattr(AS, "barrar_quem_nao_sela", lambda: None)
    monkeypatch.setattr(CL, "selar", lambda con, pasta, caminho, dados, **k: visto.update(dados) or [])
    with db.transaction() as con:
        EXERC.carregar(con, agora=AGORA)
        bd = banco(con)
        pid = protocolo(con, abertura)
        item = bd.escrever("INSERT INTO cx_protocolo_atos(protocolo_id, descricao, codigo_ato, quantidade, "
                           "valor_total, quitado) VALUES (%s,'Item','16.1',1,'43,37',1) RETURNING id",
                           (pid,))[0]["id"]
        assert CXP.consumir_item(con, item, ato_id=77, tabela="ri_atos", agora=AGORA) == 1
    AS.obter_selo(db, "/tmp", caminho="/selo/imovel/prenotacao", dados=_envelopes()[0],
                  referencia="ri_atos:77", atribuicao="imovel", agora=AGORA, cns="000000",
                  usuario="FULANA DE EXEMPLO", tabela="ri_atos", ato_id=77)
    assert visto["dadosSelo"]["versaoTabelaDeCustas"] == f"02{data}"


@pytest.mark.parametrize("abertura,total", [("2026-12-30", 4337), ("2027-01-04", 4548)])
def test_cobrar_o_ato_segue_o_ano_do_protocolo(casa, abertura, total):
    with casa["db"].transaction() as con:
        EXERC.carregar(con, agora=AGORA)
        pid = protocolo(con, abertura)
        r = AS.cobrar(con, tabela="rc_atos", ato_id=1, servico=servico("16.1"), agora=AGORA,
                      hoje="2027-01-04", hora="08:00", protocolo_id=pid)
    assert r["total_centavos"] == total


def test_a_chave_do_admin_manda_a_versao_do_dia(con, hoje):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    pid = protocolo(con, "2026-12-30")
    banco(con).escrever("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    banco(con).escrever("INSERT INTO settings VALUES (%s, '0')", (EXERC.VERSAO_PELO_PROTOCOLO,))
    novo = EXERC.versao_no_envelope(con, _envelopes()[0], protocolo_id=pid, hoje=AGORA)
    assert novo["dadosSelo"]["versaoTabelaDeCustas"] == "0220270101"


def test_sem_periodo_gravado_a_versao_fica_como_veio(con):
    for dados in _envelopes():
        assert EXERC.versao_no_envelope(con, dados, hoje=AGORA) == dados


def test_o_total_previsto_segue_a_versao_do_envelope(con, hoje):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    def previsto(versao):
        return AS.total_previsto_do_selo(con, caminho=AS.CAMINHO_DO_ATO_DO_RI_COM_VALOR, dados={
            "baseCalculo": 150000.0,
            "dadosSelo": {"codigoTipoAto": "16.3", "versaoTabelaDeCustas": versao}})
    a, b = previsto("0220260101"), previsto("0220270101")
    assert (a["vigencia"], b["vigencia"]) == (V26, V27)
    assert a["total"] < b["total"]


# --------------------------------------------------------------------- na tela

def _post(c, url, **dados):
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                      c.get("/caixa/emolumentos").get_data(as_text=True)).group(1)
    return c.post(url, data={"csrf_token": token, **dados}, follow_redirects=True)


def test_o_admin_carrega_pela_tela_e_o_item_entra_pelo_ano_do_protocolo(casa):
    c, db = casa["c"], casa["db"]
    antes = c.get("/caixa/emolumentos").get_data(as_text=True)
    assert "Carregar a tabela nova" in antes and "430 itens" in antes
    depois = _post(c, "/caixa/emolumentos", acao="carregar_exercicio").get_data(as_text=True)
    assert "carregada: 430 itens com preço e 270 faixas" in depois
    assert "Carregar a tabela nova" not in depois
    with db.transaction() as con:
        velho, novo = protocolo(con, "2026-12-30"), protocolo(con, "2027-01-04")
    for pid, total in ((velho, "43,37"), (novo, "45,48")):
        lista = c.get(f"/caixa/protocolos/{pid}/atos-da-tabela?busca=16.1").get_data(as_text=True)
        assert total in lista
        r = _post(c, f"/caixa/protocolos/{pid}/itens", acao="acrescentar",
                  servico=str(servico("16.1")), quantidade="1")
        assert r.status_code == 200
        with db.connect() as con:
            assert banco(con).valor("SELECT valor_total FROM cx_protocolo_atos "
                                    "WHERE protocolo_id=%s", (pid,)) == total
        assert ("tabela do ano em que este protocolo" in r.get_data(as_text=True)) is (pid == velho)


def test_quem_nao_e_admin_nao_carrega(casa):
    from conftest import cg_login
    casa["db"].create_user("carla", "CARLA EXEMPLO DE SOUSA", "Senha#12345", "USER")
    c = casa["app"].test_client()
    cg_login(c, "carla", "Senha#12345")
    assert "Carregar a tabela nova" not in c.get("/caixa/emolumentos").get_data(as_text=True)
    for acao in ("carregar_exercicio", "versao_do_selo"):
        assert _post(c, "/caixa/emolumentos", acao=acao).status_code == 403


def test_a_chave_da_versao_do_selo_se_troca_na_tela(casa):
    c, db = casa["c"], casa["db"]
    _post(c, "/caixa/emolumentos", acao="carregar_exercicio")
    for valor in ("0", "1"):
        _post(c, "/caixa/emolumentos", acao="versao_do_selo", pelo_protocolo=valor)
        assert db.get_setting(EXERC.VERSAO_PELO_PROTOCOLO, "1") == valor
