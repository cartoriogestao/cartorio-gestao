"""O 200 DA CENTRAL É DO LOTE; QUEM DIZ SE O ITEM ENTROU É O ITEM (PR012, 02/12/2026).

Em 26/11/2026 a pendência 9 ficou ENVIADA com a resposta
`[{"cd_anuencia": ..., "status": "falha", "mensagem": "Anuência já foi cotada"}]`.
Os testes provam:

  * o item recusado continua DECIDIDO, com a resposta gravada;
  * no lote, só o recusado fica; o que entrou vira ENVIADA;
  * a recusa que não se liga a nenhum item segura o lote inteiro;
  * o protocolar (`data.processados`, `successo` por item) é lido item a item;
  * o cancelamento, que sobe um por vez, grava cada um logo depois da resposta,
    e o erro no segundo não deixa o primeiro por mandar de novo;
  * a resposta sem item e sem falha vale para o lote, como antes.

Dados fictícios.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cenprot_pendencias as P  # noqa: E402
import cn_schema as CN  # noqa: E402
from test_cenprot_pendencias import (AGORA, BancoDeMesa, anuencia,  # noqa: E402
                                     api_devolve, banco)


def _decididas(db, monkeypatch, codigos, especie=CN.ANUENCIA):
    api_devolve(monkeypatch, [anuencia(c) for c in codigos], db=db)
    P.baixar(db, CN.ANUENCIA)
    ids = [r[0] for r in db.con.execute("SELECT id FROM cn_pendencias ORDER BY id")]
    with db.transaction() as con:
        for pid, c in zip(ids, codigos):
            P.decidir(con, pid, decisao={"cd_anuencia": c, "ic_aprovado": True},
                      quem="o", agora=AGORA)
    if especie != CN.ANUENCIA:
        with db.transaction() as con:
            con.execute("UPDATE cn_pendencias SET especie = ?", (especie,))
    return ids


def _situacoes(db):
    return [(r["id"], r["situacao"]) for r in db.con.execute(
        "SELECT id, situacao FROM cn_pendencias ORDER BY id")]


def test_a_anuencia_que_a_central_recusa_continua_decidida(monkeypatch):
    db = BancoDeMesa(banco())
    (pid,) = _decididas(db, monkeypatch, [29])
    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.ANUENCIA, lambda c, a, *, pasta=None: [
        {"cd_anuencia": "29", "status": "falha", "mensagem": "Anuência já foi cotada"}])
    r = P.enviar(db, CN.ANUENCIA, quem="o")
    assert r["enviadas"] == 0 and r["recusadas"] == [pid]
    linha = db.con.execute("SELECT situacao, enviada_em, resposta FROM cn_pendencias").fetchone()
    assert linha["situacao"] == CN.DECIDIDA
    assert linha["enviada_em"] is None
    assert "já foi cotada" in linha["resposta"]


def test_no_lote_so_o_recusado_fica(monkeypatch):
    db = BancoDeMesa(banco())
    a, b, c = _decididas(db, monkeypatch, [1, 2, 3])
    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.ANUENCIA, lambda corpos, amb, *, pasta=None: [
        {"cd_anuencia": 1, "status": "sucesso"},
        {"cd_anuencia": 2, "status": "falha", "mensagem": "Anuência já foi cotada"},
        {"cd_anuencia": 3, "status": "processada"}])
    r = P.enviar(db, CN.ANUENCIA, quem="o")
    assert (r["enviadas"], r["recusadas"]) == (2, [b])
    assert _situacoes(db) == [(a, CN.ENVIADA), (b, CN.DECIDIDA), (c, CN.ENVIADA)]


def test_a_recusa_sem_dono_segura_o_lote_inteiro(monkeypatch):
    db = BancoDeMesa(banco())
    ids = _decididas(db, monkeypatch, [1, 2])
    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.ANUENCIA, lambda corpos, amb, *, pasta=None: [
        {"status": "falha", "mensagem": "erro no processamento"}])
    r = P.enviar(db, CN.ANUENCIA, quem="o")
    assert r["enviadas"] == 0 and r["recusadas"] == ids
    assert {s for _, s in _situacoes(db)} == {CN.DECIDIDA}


def test_o_lote_que_a_central_recusa_inteiro(monkeypatch):
    db = BancoDeMesa(banco())
    _decididas(db, monkeypatch, [1])
    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.ANUENCIA, lambda corpos, amb, *, pasta=None: {
        "successo": False, "menssagem": "Lote inválido"})
    r = P.enviar(db, CN.ANUENCIA, quem="o")
    assert r["enviadas"] == 0
    assert "Lote inválido" in P.resultado_por_item(
        CN.ANUENCIA, [{"cd_anuencia": 1}], {"successo": False, "menssagem": "Lote inválido"})[0]


def test_o_protocolar_e_lido_item_a_item():
    resposta = {"successo": True, "data": {"total": 2, "sucesso": 1, "com_erro": 1,
                "processados": [{"cd_pedido_protesto": 10, "successo": True}],
                "erros": [{"cd_pedido_protesto": 11, "successo": False,
                           "menssagem": "Chave única não confere"}]}}
    corpos = [{"cd_pedido_protesto": 10}, {"cd_pedido_protesto": 11}]
    assert P.resultado_por_item(CN.PEDIDO_PROTESTO, corpos, resposta) == [
        CN.ENVIADA, "Chave única não confere"]


def test_a_renegociacao_com_status_http_de_erro_no_item():
    corpos = [{"cd_renegociacao_divida": 5}, {"cd_renegociacao_divida": 6}]
    resposta = [{"cd_renegociacao_divida": 5, "status_http": 200},
                {"cd_renegociacao_divida": 6, "status_http": 422, "message": "valor"}]
    assert P.resultado_por_item(CN.RENEGOCIACAO, corpos, resposta) == [CN.ENVIADA, "valor"]


def test_a_resposta_sem_item_e_sem_falha_vale_para_o_lote():
    """O «Processamento realizado com sucesso» continua valendo, como antes."""
    corpos = [{"cd_anuencia": 1}, {"cd_anuencia": 2}]
    assert P.resultado_por_item(CN.ANUENCIA, corpos, {
        "message": "Processamento realizado com sucesso"}) == [CN.ENVIADA, CN.ENVIADA]


def test_o_cancelamento_grava_cada_um_e_o_erro_no_segundo_nao_perde_o_primeiro(monkeypatch):
    db = BancoDeMesa(banco())
    a, b, c = _decididas(db, monkeypatch, [1, 2, 3], especie=CN.CANCELAMENTO)
    chamadas = []

    def mandar(corpos, amb, *, pasta=None):
        assert not db.dentro, "o envio aconteceu DENTRO da transação"
        assert len(corpos) == 1, "o cancelamento é unitário"
        chamadas.append(corpos[0]["cd_anuencia"])
        if len(chamadas) == 2:
            raise RuntimeError("a Central não respondeu.")
        return {"message": "ok"}

    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.CANCELAMENTO, mandar)
    with pytest.raises(P.PendenciaError) as erro:
        P.enviar(db, CN.CANCELAMENTO, quem="o")
    assert "recebeu 1" in str(erro.value)
    assert _situacoes(db) == [(a, CN.ENVIADA), (b, CN.DECIDIDA), (c, CN.DECIDIDA)]
    chamadas.clear()
    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.CANCELAMENTO,
                        lambda corpos, amb, *, pasta=None: chamadas.append(1) or {"message": "ok"})
    assert P.enviar(db, CN.CANCELAMENTO, quem="o")["enviadas"] == 2
    assert len(chamadas) == 2, "o primeiro, que já tinha subido, não foi de novo"


def test_o_primeiro_cancelamento_que_falha_sobe_o_erro_como_era(monkeypatch):
    db = BancoDeMesa(banco())
    _decididas(db, monkeypatch, [1], especie=CN.CANCELAMENTO)

    def mandar(corpos, amb, *, pasta=None):
        raise P.PendenciaError("A Central recusou o certificado.")

    monkeypatch.setitem(P._MANDA_DA_ESPECIE, CN.CANCELAMENTO, mandar)
    with pytest.raises(P.PendenciaError) as erro:
        P.enviar(db, CN.CANCELAMENTO, quem="o")
    assert "certificado" in str(erro.value)
    assert {s for _, s in _situacoes(db)} == {CN.DECIDIDA}
