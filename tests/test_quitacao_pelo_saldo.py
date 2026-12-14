# -*- coding: utf-8 -*-
"""A quitação quando entra o valor completo do protocolo — 09/12/2026.

O CASO
    Um protocolo do RI foi pago com três Pix da Parcela Express, no mesmo dia,
    que somavam o protocolo ao centavo. Nada foi quitado: havia dois itens
    abertos de R$ 0,00 (a linha do registro antes do cálculo), e a conta da
    cobrança saía calada diante de qualquer item sem valor. E ninguém olhava
    de novo: a cobrança só tenta quitar no momento em que entra.

A DECISÃO DO TITULAR
    «Deixemos a quitação automática para acontecer quando entrar o valor
    completo do protocolo.» O item sem valor não cala a conta, mas segura o
    «pago» e fica à vista; a rodada da cobrança quita quando o saldo dos
    depósitos do protocolo é exatamente o que falta dos itens com valor — nem
    parte, nem a mais.

Dados fictícios: «Pessoa Exemplo», documento de teste, protocolo inventado.
"""
from __future__ import annotations

from datetime import timedelta

import caixa_depositos as DEP
import cobranca as CB
from bd_nativo import banco
from caixa_schema import resumo_caixa
from tests.test_pagamento_dividido import (  # noqa: F401  (casa é fixture)
    AGORA, CARIMBO, _deposito, _ficha, _item, _ler, _parcela_paga, _texto, casa)


def _mais_item(db, pid, valor, *, codigo="16.3", gratuito=0) -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   valor_total, gratuito) VALUES (%s, 'Item de exemplo', %s, %s, %s)
               RETURNING id""", (pid, codigo, valor, gratuito))[0]["id"])


def _situacao(db, pid) -> str:
    return _ler(db, "SELECT situacao FROM cx_protocolos WHERE id = %s", (pid,))[0]["situacao"]


def _varrer(db, quando=AGORA) -> list[dict]:
    with db.transaction() as con:
        return CB.quitar_pelo_saldo(con, por="automação", agora=quando)


def _usos_lancados(db, pid) -> list[dict]:
    return _ler(db, """SELECT * FROM cx_lancamentos WHERE protocolo_id = %s
                        AND natureza = 'RECEBIMENTO' AND forma_pagamento = 'DEPOSITO_PREVIO'
                        ORDER BY id""", (pid,))


def _eventos(db, pid, resultado) -> list[dict]:
    return _ler(db, """SELECT e.* FROM cb_eventos e JOIN cb_cobrancas c ON c.id = e.cobranca_id
                        WHERE c.protocolo_id = %s AND e.operacao = 'APLICAR_NO_PROTOCOLO'
                          AND e.resultado = %s ORDER BY e.id""", (pid, resultado))


# ------------------------------------------------------- o caso do protocolo

def test_item_sem_valor_nao_cala_a_conta_das_cobrancas(casa):
    """Três Pix que somam o protocolo: os itens com valor quitam, o sem valor
    fica à vista e segura o «pago»."""
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    zero = _mais_item(db, pid, "0,00")
    outro = _mais_item(db, pid, "500,00", codigo="16.2")
    for n, cent in enumerate((70000, 50000, 30000)):
        _parcela_paga(db, pid, cent, ref=f"tok-saldo-{n}")
    assert _item(db, item)["quitado"] == 1
    assert _item(db, outro)["quitado"] == 1
    assert _item(db, zero)["quitado"] == 0
    assert _situacao(db, pid) == "A_PAGAR"
    with db.connect() as con:
        assert DEP.saldo_do_protocolo(con, pid) == 0
    # O item sem valor é dito no rastro de cada cobrança e na ficha.
    assert len(_eventos(db, pid, "SEM_VALOR")) == 3
    assert "1 item(ns) sem valor (16.3)" in _eventos(db, pid, "SEM_VALOR")[0]["mensagem"]
    assert 'id="cg-item-sem-valor"' in _ficha(casa)
    ficha = _texto(_ficha(casa))
    assert "1 item(ns) sem valor (16.3)" in ficha and "calcule o valor ou remova" in ficha
    # A receita do uso: um lançamento por depósito, a soma do protocolo.
    assert sum(CB.centavos(l["valor"]) for l in _usos_lancados(db, pid)) == 150000


def test_o_item_sem_valor_removido_deixa_o_protocolo_pago(casa):
    db, pid = casa["db"], casa["pid"]
    zero = _mais_item(db, pid, "0,00")
    _parcela_paga(db, pid, 100000)
    assert _situacao(db, pid) == "A_PAGAR"
    tok = __import__("re").search(r'name="csrf_token"[^>]*value="([^"]+)"',
                                  _ficha(casa)).group(1)
    casa["c"].post(f"/caixa/protocolos/{pid}/itens",
                   data={"csrf_token": tok, "acao": "remover", "item_id": str(zero)},
                   follow_redirects=True)
    assert _item(db, zero) is None
    assert _situacao(db, pid) == "PAGO"
    assert 'id="cg-item-sem-valor"' not in _ficha(casa)


def test_o_gratuito_nao_entra_na_conta_nem_e_pago_pelo_deposito(casa):
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    gratis = _mais_item(db, pid, "80,00", codigo="16.9", gratuito=1)
    _parcela_paga(db, pid, 100000)
    assert _item(db, item)["quitado"] == 1
    assert _item(db, gratis)["quitado"] == 0
    assert _ler(db, "SELECT id FROM cx_deposito_usos WHERE item_id = %s", (gratis,)) == []


# ------------------------------------------- a rodada: quitar pelo saldo

def test_os_depositos_parados_quitam_na_rodada_com_o_valor_completo(casa):
    """Os depósitos que entraram sem quitar (o item sem valor, a versão
    antiga) quitam na rodada seguinte, quando somam o valor completo."""
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    d1 = _deposito(db, pid, 60000, forma="PIX", caixa_id=casa["gaveta"])
    d2 = _deposito(db, pid, 40000, caixa_id=casa["gaveta"])
    assert _item(db, item)["quitado"] == 0
    feitos = _varrer(db)
    assert [f["protocolo_id"] for f in feitos] == [pid] and feitos[0]["valor"] == 100000
    linha = _item(db, item)
    assert linha["quitado"] == 1 and linha["quitado_por"].startswith("DEPÓSITO PRÉVIO")
    assert _situacao(db, pid) == "PAGO"
    usos = _ler(db, """SELECT deposito_id, valor_centavos, motivo FROM cx_deposito_usos
                        WHERE item_id = %s ORDER BY id""", (item,))
    assert sorted((int(u["deposito_id"]), int(u["valor_centavos"])) for u in usos) == sorted(
        [(int(d1["id"]), 60000), (int(d2["id"]), 40000)])
    assert all(u["motivo"] == CB.MOTIVO_DO_SALDO for u in usos)
    # A gaveta continua só com o dinheiro que entrou nela; o uso vai ao caixa
    # bancário, como o da cobrança, e não é espécie.
    gaveta = _ler(db, "SELECT * FROM cx_lancamentos WHERE caixa_id = %s", (casa["gaveta"],))
    assert resumo_caixa(gaveta)["por_forma"] == {"PIX": 60000, "DINHEIRO": 40000}
    usos_lancados = _usos_lancados(db, pid)
    assert sorted(CB.centavos(l["valor"]) for l in usos_lancados) == [40000, 60000]
    assert all(l["caixa_id"] != casa["gaveta"] for l in usos_lancados)
    bancario = _ler(db, "SELECT * FROM cx_lancamentos WHERE caixa_id = %s",
                    (usos_lancados[0]["caixa_id"],))
    assert resumo_caixa(bancario)["em_especie"] == 0
    assert all(l["descricao"].startswith(f"Uso do depósito prévio nº ") for l in usos_lancados)


def test_o_complemento_no_balcao_quita_na_rodada(casa):
    """Parte pela Parcela, o resto em dinheiro no balcão, depois."""
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    i = _parcela_paga(db, pid, 60000)
    assert _item(db, item)["quitado"] == 0
    _deposito(db, pid, 40000, caixa_id=casa["gaveta"])
    assert _varrer(db)
    assert _item(db, item)["quitado"] == 1
    assert _situacao(db, pid) == "PAGO"
    # O rastro da cobrança diz que o protocolo fechou.
    with db.connect() as con:
        rastro = CB.eventos(con, i)
    assert any(e["operacao"] == "APLICAR_NO_PROTOCOLO" and e["resultado"] == "OK"
               and "valor completo" in e["mensagem"] for e in rastro)


def test_parte_nao_quita_nada(casa):
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    outro = _mais_item(db, pid, "200,00", codigo="16.2")
    _deposito(db, pid, 100000, caixa_id=casa["gaveta"])
    # R$ 1.000 cobririam o item de R$ 1.000 sozinho, mas o protocolo é R$ 1.200.
    assert _varrer(db) == []
    assert _item(db, item)["quitado"] == 0 and _item(db, outro)["quitado"] == 0
    assert _ler(db, "SELECT id FROM cx_deposito_usos") == []
    assert _usos_lancados(db, pid) == []


def test_a_mais_nao_quita_nada(casa):
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    _deposito(db, pid, 60000, caixa_id=casa["gaveta"])
    _deposito(db, pid, 50000, caixa_id=casa["gaveta"])
    assert _varrer(db) == []
    assert _item(db, item)["quitado"] == 0
    with db.connect() as con:
        assert DEP.saldo_do_protocolo(con, pid) == 110000


def test_a_rodada_repetida_nao_quita_nem_lanca_duas_vezes(casa):
    db, pid = casa["db"], casa["pid"]
    _deposito(db, pid, 60000, caixa_id=casa["gaveta"])
    _deposito(db, pid, 40000, caixa_id=casa["gaveta"])
    assert _varrer(db)
    assert _varrer(db, AGORA + timedelta(minutes=30)) == []
    assert len(_usos_lancados(db, pid)) == 2
    assert len(_ler(db, "SELECT id FROM cx_deposito_usos")) == 2


def test_o_estorno_de_parte_nao_e_desfeito_pela_rodada(casa):
    """Quem estornou uma parte vai devolver ou decidir: a rodada não quita
    de novo com o dinheiro que voltou ao depósito."""
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    d1 = _deposito(db, pid, 40000, caixa_id=casa["gaveta"])
    _parcela_paga(db, pid, 60000)
    assert _item(db, item)["quitado"] == 1
    with db.transaction() as con:
        DEP.estornar_parte(con, item, int(d1["id"]), agora=CARIMBO, quem="oficial",
                           motivo="dinheiro devolvido ao cliente no balcão")
    assert _item(db, item)["quitado"] == 0
    assert _varrer(db) == []
    assert _item(db, item)["quitado"] == 0


def test_cobranca_recebida_fora_do_caixa_espera(casa):
    """A cobrança paga que ainda não entrou (vínculo a conferir) segura a
    rodada: ela pode ser o mesmo dinheiro do depósito."""
    db, pid, item = casa["db"], casa["pid"], casa["item"]
    _deposito(db, pid, 100000, caixa_id=casa["gaveta"])
    with db.transaction() as con:
        i = CB.cadastrar(
            con, agora=AGORA, por="balcao", banco_codigo=CB.PARCELA, ambiente="sandbox",
            protocolo_id=pid, valor_centavos=100000, vencimento="2026-11-20",
            pagador=__import__("tests.test_pagamento_dividido",
                               fromlist=["PAGADOR"]).PAGADOR, mensagem="x")
        banco(con).escrever(
            """UPDATE cb_cobrancas SET situacao = %s, valor_recebido = 100000,
                      data_pagamento = '2026-11-05', forma_recebida = 'PIX'
                WHERE id = %s""", (CB.RECEBIDA, i))
    assert _varrer(db) == []
    assert _item(db, item)["quitado"] == 0


def test_a_rodada_da_cobranca_chama_a_quitacao(monkeypatch, casa):
    import cobranca_automacao as CA
    chamadas = []
    monkeypatch.setattr(CB, "recolher_no_caixa_geral", lambda con, **kw: [])
    monkeypatch.setattr(CB, "quitar_pelo_saldo", lambda con, **kw: chamadas.append(kw) or [])

    class _Ctx:
        db = casa["db"]
        agora = AGORA
        processo = {"pode_agir": True}

    try:
        CA.acompanhar(_Ctx())
    except Exception:
        pass  # o resto da rodada (bancos, contagens) não é o que se mede aqui
    assert chamadas and chamadas[0]["por"] == "automação"
