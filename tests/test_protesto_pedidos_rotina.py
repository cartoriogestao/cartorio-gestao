"""OS CANCELAMENTOS E AS AUTORIZAÇÕES DA CRA SEM ESPERAR O CLIQUE — PR012, fase 2 (PR6), 04/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina não chama a CRA e diz se
        alguém trouxe hoje;
      - ligada, traz CP e AC pelo mesmo caminho do clique, grava como robô, e o
        pedido novo acende a rodada;
      - o «nada» medido da autorização (código 0008) é NADA, e não AVISO;
      - com a vez de outro numa operação, não chama aquela, e chama a outra;
      - depois de falha incerta, não chama aquela operação de novo: é ERRO;
      - a porta só traz CP e AC;
      - em dia sem expediente, não chama;
      - o processo nasce no catálogo.

A REDE É SEMPRE SIMULADA: nenhuma chamada sai para a CRA. Dados fictícios.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_protesto_cra_pedidos import (NADA_CP, con, falha_de_rede, relatorio,  # noqa: E402,F401
                                       titulo, transacao_de, xml_de_atributos)
from test_protesto_desistencia_pendente import _Db  # noqa: E402

import automacao_processos as PROC  # noqa: E402
import cra21_api as CRA  # noqa: E402
import protesto_cra_pedidos as PCP  # noqa: E402
import protesto_pedidos_rotina as ROT  # noqa: E402

#: Terça, 25/08/2026, 09:30.
AGORA = datetime(2026, 8, 25, 9, 30)
NADA_AC = relatorio("0008", "NÃO EXISTEM AUTORIZAÇÕES PARA OS PARÂMETROS INFORMADOS.")


def _ctx(con, tmp_path, *, pode_agir, agora=AGORA, db=None):
    return SimpleNamespace(
        db=db or _Db(con), agora=agora, pasta_dados=tmp_path,
        processo={"codigo": ROT.CODIGO, "pode_agir": pode_agir},
        feriados=lambda: set(), setting=lambda chave, padrao="": padrao)


def _a_cra(monkeypatch, respostas: dict) -> list:
    """A CRA simulada: `o_que` -> texto ou exceção. Nenhuma chamada sai."""
    chamadas: list = []

    def porta(_ctx):
        def trazer(o_que, nome, com_imagem):
            chamadas.append(o_que)
            r = respostas[o_que]
            if isinstance(r, BaseException):
                raise r
            return r
        return trazer
    monkeypatch.setattr(ROT, "_porta", porta)
    monkeypatch.setattr(ROT.PDR, "_tem_credencial", lambda _ctx: True)
    for qual in ("cancelamentos", "autorizacoes", "desistencias"):
        monkeypatch.setattr(CRA, qual, lambda *a, **k: pytest.fail(
            "a rotina chamou a CRA de verdade"))
    return chamadas


def _consultas(con) -> list:
    return [dict(r) for r in con.execute(
        "SELECT tipo, resultado, pedida_por FROM pt_cra_consultas ORDER BY id").fetchall()]


def test_desligada_nao_chama_e_conta(con, tmp_path, monkeypatch):
    chamadas = _a_cra(monkeypatch, {})
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=False))
    assert chamadas == [] and _consultas(con) == []
    assert r["situacao"] == "AVISO" and "não consultou a CRA" in r["relato"]
    assert "ninguém trouxe" in r["relato"] and r["acoes"] == []


def test_ligada_traz_cp_e_ac_e_o_pedido_novo_acende(con, tmp_path, monkeypatch):
    titulo(con, protocolo="2608200001", numero="AC-1")
    ac = xml_de_atributos("sustacao", "AC0012508.261",
                          [("2608200001", "AC-1", "EMPRESA DE EXEMPLO LTDA", 22100)])
    chamadas = _a_cra(monkeypatch, {"cancelamentos": NADA_CP, "autorizacoes": ac})
    db = _Db(con)
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True, db=db))
    assert chamadas == ["cancelamentos", "autorizacoes"]
    assert [c["tipo"] for c in _consultas(con)] == ["CP", "AC"]
    assert {c["pedida_por"] for c in _consultas(con)} == {ROT.QUEM}
    assert [a["tipo"] for a in r["acoes"]] == ["CP", "AC"]
    assert r["situacao"] == "AVISO" and "Autorizações de cancelamento" in r["relato"]
    # Título só apontado: a autorização é de DESISTÊNCIA (AD).
    assert "Em aberto em Protesto → Pedidos da CRA: 1 autorização(ões) de desistência" in r["relato"]
    assert ".." not in r["relato"]
    # O robô diz quem é na auditoria.
    agentes = {k.get("agente") for _a, k in db.rastro}
    assert agentes == {ROT.AGENTE}
    # A rodada seguinte, com nada novo, não acende pelo pedido antigo.
    _a_cra(monkeypatch, {"cancelamentos": NADA_CP, "autorizacoes": NADA_AC})
    de_novo = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert de_novo["situacao"] == "OK" and "1 autorização(ões) de desistência" in de_novo["relato"]


def test_o_nada_da_autorizacao_e_nada(con, tmp_path, monkeypatch):
    _a_cra(monkeypatch, {"cancelamentos": NADA_CP, "autorizacoes": NADA_AC})
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert [c["resultado"] for c in _consultas(con)] == [PCP.NADA, PCP.NADA]
    assert r["situacao"] == "OK"
    assert PCP.classificar("AC", NADA_AC)[0] == PCP.NADA


def test_com_a_vez_de_outro_nao_chama_aquela_operacao(con, tmp_path, monkeypatch):
    chamadas = _a_cra(monkeypatch, {"cancelamentos": NADA_CP, "autorizacoes": NADA_AC})
    PCP.pegar_a_vez(transacao_de(con), "Cancelamento", quem="escrevente.teste",
                    agora="2026-08-25T09:29:00")
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert chamadas == ["autorizacoes"]
    assert r["situacao"] == "AVISO" and "escrevente.teste" in r["relato"]


def test_depois_da_falha_incerta_nao_chama_de_novo(con, tmp_path, monkeypatch):
    _a_cra(monkeypatch, {"cancelamentos": falha_de_rede(), "autorizacoes": NADA_AC})
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert r["situacao"] == "ERRO" and "Cancelamentos (CP)" in r["relato"]
    chamadas = _a_cra(monkeypatch, {"cancelamentos": NADA_CP, "autorizacoes": NADA_AC})
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True,
                       agora=AGORA.replace(hour=14, minute=30)))
    assert chamadas == ["autorizacoes"]
    assert r["situacao"] == "ERRO" and "não chama a CRA de novo" in r["relato"]


def test_a_porta_so_traz_cp_e_ac(monkeypatch, tmp_path):
    import centrais_cred as CRED
    pedidas = []
    monkeypatch.setattr(CRA, "cancelamentos", lambda nome, amb, com_imagem=False, pasta=None:
                        pedidas.append(("CP", nome, amb, com_imagem)) or "<a/>")
    monkeypatch.setattr(CRA, "autorizacoes", lambda nome, amb, com_imagem=False, pasta=None:
                        pedidas.append(("AC", nome, amb, com_imagem)) or "<b/>")
    monkeypatch.setattr(CRA, "desistencias", lambda *a, **k: pytest.fail("trouxe DP"))
    trazer = ROT._porta(SimpleNamespace(pasta_dados=tmp_path))
    for outra in ("desistencias", "remessa", "ordem"):
        with pytest.raises(CRA.CraError, match="só traz CP e AC"):
            trazer(outra, "X", True)
    assert trazer("cancelamentos", "CP1", True) == "<a/>"
    assert trazer("autorizacoes", "AC1", True) == "<b/>"
    assert pedidas == [("CP", "CP1", CRED.PRODUCAO, True), ("AC", "AC1", CRED.PRODUCAO, True)]


def test_em_dia_sem_expediente_nao_chama(con, tmp_path, monkeypatch):
    chamadas = _a_cra(monkeypatch, {})
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True, agora=datetime(2026, 8, 29, 9, 30)))
    assert chamadas == [] and r["situacao"] == "OK" and "não é dia útil" in r["relato"]


def test_o_processo_nasce_no_catalogo():
    [semente] = [s for s in PROC.sementes_de_outros_modulos() if s["codigo"] == ROT.CODIGO]
    assert semente["alvo"] == "protesto_pedidos_rotina:rodar"
    assert semente["setor"] == "PROTESTO"
