"""A resposta da CRA que o banco não aceitou (T051, 07/12/2026).

O CASO. Com o banco ocupado por outra gravação (a trava única de escrita da
ponte, `banco_pg`, que sobe como «database is locked»), o «Baixar todas e
conferir» das 12:39 não gravou a resposta da desistência em
`pt_cra_consultas`. Três coisas saíram erradas:

1. a resposta era só «nada veio» (DP 0006), e a tela disse em vermelho «o
   arquivo veio e ficou guardado, mas não foi lido. Abra Pedidos da CRA» —
   antes de alguém olhar o texto;
2. o arquivo da reserva (`cra_pedidos/`) não aparecia em tela nenhuma: se
   fosse uma desistência de verdade, ninguém seria avisado;
3. a linha da chamada `RemessaPendente` no log das Centrais também não
   entrou (desiste em 800 ms), e a verificação «CRA — a remessa do dia foi
   baixada?» das 12:42 disse que ninguém tinha baixado.

A REDE É SIMULADA — nenhuma chamada sai para a CRA. Dados fictícios.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
import sqlite3
from types import SimpleNamespace

import centrais_http as HTTP
import centrais_log as CLOG
import protesto_cra_pedidos as PCP

from test_automacao import casa  # noqa: F401
from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_cra_pedidos import (AGORA, DIA, NADA_CP, NADA_DP, con,  # noqa: F401
                                       porta, transacao_de)


@contextmanager
def _banco_ocupado():
    raise sqlite3.OperationalError("database is locked")
    yield None  # pragma: no cover


def _trazer_com_o_banco_ocupado(respostas: dict, pasta) -> dict:
    t, _ = porta(respostas)
    return {l["tipo"]: l for l in PCP.trazer_do_dia(
        _banco_ocupado, t, dia=DIA, agora=AGORA, usuario="carla",
        pasta_reserva=pasta)}


# ------------------------------------------------- 1. a frase do clique


def test_nada_veio_com_o_banco_ocupado_nao_e_alarme_de_arquivo_nao_lido(tmp_path):
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": NADA_CP,
         "autorizacoes": NADA_CP}, tmp_path)
    dp = linhas["DP"]
    assert dp["resultado"] == PCP.NADA
    assert dp["codigo"] == "0006"
    assert dp["consulta_id"] is None and dp["fora_do_banco"] is True
    assert "nada veio" in dp["frase"]
    assert "NÃO ficou registrada" in dp["frase"]
    assert "ficou guardado" not in dp["frase"]
    assert dp["cor"] == "warning"
    assert dp.get("bruto_sem_lugar") is None


def test_resposta_com_conteudo_e_o_banco_ocupado_diz_que_nao_entrou(tmp_path):
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": "<sustacao/>", "cancelamentos": NADA_CP,
         "autorizacoes": NADA_CP}, tmp_path)
    dp = linhas["DP"]
    assert dp["resultado"] == PCP.NAO_LIDO and dp["cor"] == "danger"
    assert "NÃO entrou no sistema" in dp["frase"]
    assert "Respostas que não entraram no banco" in dp["frase"]
    assert "ficou guardado" not in dp["frase"]


def test_sem_banco_e_sem_disco_o_nada_veio_nao_vira_download(tmp_path):
    arquivo = tmp_path / "nao_e_pasta"
    arquivo.write_text("x", encoding="utf-8")     # o disco também recusa
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
         "autorizacoes": NADA_CP}, arquivo)
    assert linhas["DP"]["resultado"] == PCP.NADA
    assert linhas["DP"].get("bruto_sem_lugar") is None
    # O conteúdo sem lugar continua indo ao navegador.
    assert linhas["CP"]["resultado"] == PCP.NAO_LIDO
    assert linhas["CP"]["bruto_sem_lugar"] == "<sustacao/>"
    assert "aparece em «Pedidos da CRA»" not in linhas["CP"]["frase"]


# ------------------------------------------ 2. a reserva aparece na tela


def test_a_reserva_em_disco_aparece_e_so_o_conteudo_pede_acao(con, tmp_path):
    _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
         "autorizacoes": NADA_CP}, tmp_path)
    fora = {r["tipo"]: r for r in PCP.respostas_fora_do_banco(con, tmp_path)}
    assert set(fora) == {"DP", "CP", "AC"}
    assert fora["DP"]["resultado"] == PCP.NADA and not fora["DP"]["pede_acao"]
    assert fora["DP"]["conteudo"] == ""
    assert fora["CP"]["com_conteudo"] and fora["CP"]["pede_acao"]
    assert fora["CP"]["conteudo"] == "<sustacao/>"
    assert fora["CP"]["quando"].startswith(AGORA[:16])
    assert fora["CP"]["nome"] == PCP.nome_do_pedido("CP", DIA)


def test_o_conteudo_que_entrou_depois_nao_pede_mais_acao(con, tmp_path):
    _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
         "autorizacoes": NADA_CP}, tmp_path)
    # A consulta seguinte, com o banco livre, grava o MESMO arquivo.
    t, _ = porta({"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
                  "autorizacoes": NADA_CP})
    PCP.trazer_do_dia(transacao_de(con), t, dia=DIA, agora=AGORA,
                      usuario="carla", pasta_reserva=tmp_path)
    cp = next(r for r in PCP.respostas_fora_do_banco(con, tmp_path)
              if r["tipo"] == "CP")
    assert cp["entrou_depois"] is True and cp["pede_acao"] is False


def test_sem_pasta_ou_sem_reserva_nao_ha_resposta_fora_do_banco(con, tmp_path):
    assert PCP.respostas_fora_do_banco(con, None) == []
    assert PCP.respostas_fora_do_banco(con, tmp_path) == []
    (tmp_path / PCP.PASTA_DA_RESERVA).mkdir()
    (tmp_path / PCP.PASTA_DA_RESERVA / "qualquer.txt").write_text("x", encoding="utf-8")
    assert PCP.respostas_fora_do_banco(con, tmp_path) == []


# ------------------------------------- 3. o log das Centrais e a verificação


def _db_ocupado(tmp_path):
    def connect():
        raise sqlite3.OperationalError("database is locked")
    return SimpleNamespace(db_path=tmp_path / "cartorio_gestao.sqlite3", connect=connect)


def test_a_linha_que_o_banco_recusa_fica_no_arquivo_ao_lado_dele(tmp_path, monkeypatch):
    monkeypatch.setattr(CLOG, "_BANCO", _db_ocupado(tmp_path))
    ok = SimpleNamespace(status=200, metodo="POST", duracao_ms=900, tentativas=1,
                         url="https://exemplo.invalid/cra")
    assert CLOG.anotar_resposta("CRA", "RemessaPendente", ok, ambiente="PRODUCAO") is None
    assert CLOG.anotar_resposta("CRA", "Remessa", HTTP.CentralHttpError("caiu")) is None
    arquivo = tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO
    linhas = [json.loads(x) for x in arquivo.read_text(encoding="utf-8").splitlines()]
    assert [(x["operacao"], x["nivel"]) for x in linhas] == [
        ("RemessaPendente", "INFO"), ("Remessa", "ERRO")]
    assert "database is locked" in linhas[0]["erro"]
    hoje = datetime.now().date().isoformat()
    achadas = CLOG.fora_do_banco(CLOG._BANCO, central="cra",
                                 operacoes=("RemessaPendente",), desde=hoje)
    assert [x["operacao"] for x in achadas] == ["RemessaPendente"]
    assert CLOG.fora_do_banco(CLOG._BANCO, central="CRA",
                              operacoes=("RemessaPendente",), desde="2999-01-01") == []


def test_sem_pasta_do_banco_a_linha_recusada_so_vai_ao_logging(monkeypatch):
    def connect():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(CLOG, "_BANCO", SimpleNamespace(connect=connect))
    assert CLOG.anotar_resposta("CRA", "Remessa", HTTP.CentralHttpError("y")) is None
    assert CLOG.fora_do_banco(CLOG._BANCO, central="CRA", operacoes=("Remessa",),
                              desde="2000-01-01") == []


def test_a_verificacao_conta_a_chamada_que_ficou_fora_do_banco(casa, tmp_path, monkeypatch):
    """A rodada das 12:42 de 07/12: a remessa tinha sido baixada às 12:39, e a
    linha do log não entrou. Não é «ninguém baixou»."""
    import automacao_processos as PROC
    import automacao_schema as SCH
    from test_automacao import SEG, _com_credencial, _ctx_cra
    db = casa["db"]
    _com_credencial(monkeypatch)
    agora = SEG.replace(hour=12, minute=42)
    assert "Ninguém baixou" in PROC.verificar_cra(_ctx_cra(db, tmp_path, agora))["relato"]
    arquivo = tmp_path / "fora.log"
    monkeypatch.setattr(CLOG, "registro_fora_do_banco", lambda _db: arquivo)
    arquivo.write_text(json.dumps({
        "quando": SEG.replace(hour=12, minute=39).isoformat(timespec="seconds"),
        "central": "CRA", "operacao": "RemessaPendente", "nivel": "INFO",
        "erro": "OperationalError: database is locked"}) + "\n" + json.dumps({
        "quando": SEG.replace(hour=12, minute=40).isoformat(timespec="seconds"),
        "central": "CRA", "operacao": "Remessa", "nivel": "ERRO",
        "erro": "OperationalError: database is locked"}) + "\n", encoding="utf-8")
    r = PROC.verificar_cra(_ctx_cra(db, tmp_path, agora))
    assert "Ninguém baixou" not in r["relato"]
    assert "1 chamada(s), a última às 12:39" in r["relato"]
    assert CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO in r["relato"]
    assert r["situacao"] == SCH.OK
    assert any(a.get("fora_do_banco") == 1 for a in r["achados"])


# ------------------------------------------------------------- a tela


def _pasta_dos_arquivos(s):
    with s["app"].app_context():
        return s["app"].extensions["archive_root"]()


def test_a_tela_dos_pedidos_mostra_a_resposta_fora_do_banco(s):
    pasta = _pasta_dos_arquivos(s)
    criados = [
        PCP._gravar_em_disco(pasta, {"tipo": "DP"}, "DP0000712.261", NADA_DP,
                             "2026-12-07T12:39:41"),
        PCP._gravar_em_disco(pasta, {"tipo": "CP"}, "CP0000712.261",
                             "<sustacao>conteudo de exemplo</sustacao>",
                             "2026-12-07T12:39:43")]
    try:
        html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        for arquivo in criados:
            arquivo.unlink()
    assert "data-cra-fora-do-banco" in html
    assert "Respostas que não entraram no banco" in html
    assert html.count("data-pede-acao") == 1
    assert "conteudo de exemplo" in html
    assert "2026-12-07 12:39" in html


def test_o_clique_com_o_banco_ocupado_diz_nada_veio_e_nao_registrado(s, monkeypatch):
    from test_protesto_cra_pedidos_web import _a_cra, _clicar
    _a_cra(monkeypatch, {"desistencias": NADA_DP, "cancelamentos": NADA_CP,
                         "autorizacoes": NADA_CP})
    criados = []

    def guardar_no_disco(transacao, consulta, nome, bruto, *, agora, usuario, pasta_reserva):
        criados.append(PCP._gravar_em_disco(pasta_reserva, consulta, nome, bruto, agora))
        return None, str(criados[-1]), "OperationalError: database is locked"
    monkeypatch.setattr(PCP, "_guardar_bruto", guardar_no_disco)
    try:
        html = _clicar(s).get_data(as_text=True)
    finally:
        for arquivo in criados:
            arquivo.unlink()
    assert "NÃO ficou registrada" in html
    assert "ficou guardado, mas não foi lido" not in html
