# -*- coding: utf-8 -*-
"""O dinheiro se recebe sem declaração; as outras formas por fora, não — P015.

A declaração do pagamento por fora nasceu em 06/11/2026, na transição para a
Parcela Express. O titular a tirou SÓ do dinheiro em 22/12/2026. Aqui se prova
pela tela: um item, o lote, o protocolo dividido entre formas, e que Pix,
cartão, transferência e as demais seguem pedindo a afirmação e a ciência.

Os nomes e os valores são fictícios.
"""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime

import pytest

import caixa_depositos as DEP
import cobranca as CB
from bd_nativo import banco

MOTIVO = "a maquininha estava sem rede e o cliente pagou por outro meio no balcão"
DECLARADO = {"afirmo": "1", "afirmacao": MOTIVO, "afirmo_ciencia": "1"}
PEDEM = ("PIX", "DEBITO", "CREDITO", "TRANSFERENCIA", "DEPOSITO", "BOLETO")


@pytest.fixture
def casa(cg_casa_logada):
    """Parcela ligada, caixa aberto e um protocolo com três itens de R$ 100,00."""
    agora = datetime.now()
    with cg_casa_logada["db"].transaction() as con:
        bd = banco(con)
        CB.gravar_configuracao(con, {**CB.PADRAO, "cobranca_ligada": "1",
                                     "cobranca_banco": "PARCELA", "cobranca_ambiente": "sandbox"})
        pid = int(bd.escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, interessado, criado_em)
               VALUES ('2026.12.901', %s, 'PESSOA EXEMPLO', %s) RETURNING id""",
            (agora.date().isoformat(), agora.isoformat()))[0]["id"])
        itens = [int(bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   valor_total, emolumentos, ferc, fadep, femp, ferrfis)
               VALUES (%s, 'Ato de exemplo', '16.1', '100,00', '80,00',
                       '10,00', '4,00', '4,00', '2,00') RETURNING id""",
            (pid,))[0]["id"]) for _ in range(3)]
        bd.escrever(
            """INSERT INTO cx_caixas (data, operador_nome, aberto_em, situacao)
               VALUES (%s, 'MARIO EXEMPLO DOS SANTOS', %s, 'ABERTO') RETURNING id""",
            (agora.date().isoformat(), agora.isoformat()))
    return {**cg_casa_logada, "pid": pid, "itens": itens, "url": f"/caixa/protocolos/{pid}"}


def _ler(casa, sql, params=()):
    with casa["db"].connect() as con:
        return banco(con).ler(sql, params)


def _ficha(casa) -> str:
    r = casa["c"].get(casa["url"])
    assert r.status_code == 200
    return r.get_data(as_text=True)


def _postar(casa, acao, forma, **campos) -> str:
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', _ficha(casa)).group(1)
    r = casa["c"].post(casa["url"] + "/itens", follow_redirects=True,
                       data={"csrf_token": token, "acao": acao, "forma_pagamento": forma, **campos})
    assert r.status_code == 200
    return r.get_data(as_text=True)


def _lancamentos(casa):
    return _ler(casa, "SELECT * FROM cx_lancamentos WHERE protocolo_id = %s ORDER BY id",
                (casa["pid"],))


def _auditoria(casa, acao):
    return [{**json.loads(l["details"]), "quem": l["username_snapshot"]} for l in _ler(
        casa, "SELECT details, username_snapshot FROM audit_logs WHERE action = %s "
              "AND entity_type = 'PROTOCOLO' ORDER BY id", (acao,))]


def test_um_item_em_dinheiro_quita_sem_declaracao(casa):
    html = _postar(casa, "quitar", "DINHEIRO", item_id=str(casa["itens"][0]))
    assert "Item quitado e lançado no caixa" in html
    lanc = _lancamentos(casa)
    assert [(l["forma_pagamento"], l["valor"]) for l in lanc] == [("DINHEIRO", "100,00")]
    # Sem a declaração, a auditoria normal diz quem recebeu, quanto e como.
    feito, = _auditoria(casa, "PROTOCOLO_ITEM_QUITADO")
    assert (feito["quem"], feito["forma"], feito["valor"], feito["lancamento"]) == (
        "mario", "DINHEIRO", "100,00", lanc[0]["id"])
    assert _auditoria(casa, "AFIRMACAO_EXPRESSA") == []


def test_o_lote_em_dinheiro_quita_sem_declaracao(casa):
    assert "3 itens quitados" in _postar(casa, "quitar_todos", "DINHEIRO")
    assert [l["forma_pagamento"] for l in _lancamentos(casa)] == ["DINHEIRO"] * 3
    feitos = _auditoria(casa, "PROTOCOLO_ITEM_QUITADO")
    assert [(f["forma"], f["valor"], f["em_lote"]) for f in feitos] == [
        ("DINHEIRO", "100,00", True)] * 3
    assert _auditoria(casa, "AFIRMACAO_EXPRESSA") == []


@pytest.mark.parametrize("forma", PEDEM)
@pytest.mark.parametrize("acao", ["quitar", "quitar_todos"])
def test_as_outras_formas_por_fora_continuam_pedindo(casa, acao, forma):
    item = {"item_id": str(casa["itens"][0])}
    _postar(casa, acao, forma, **item)
    assert _lancamentos(casa) == [], "quitou sem declaração nenhuma"
    _postar(casa, acao, forma, **item, **{**DECLARADO, "afirmo_ciencia": ""})
    assert _lancamentos(casa) == [], "quitou sem a ciência"
    _postar(casa, acao, forma, **item, **{**DECLARADO, "afirmacao": "curto"})
    assert _lancamentos(casa) == [], "quitou com menos de 30 letras"
    _postar(casa, acao, forma, **item, **DECLARADO)
    assert {l["forma_pagamento"] for l in _lancamentos(casa)} == {forma}
    dita, = _auditoria(casa, "AFIRMACAO_EXPRESSA")
    assert (dita["regra"], dita["forma"]) == ("PAGAMENTO_POR_FORA", forma)
    assert dita["afirmacao"].endswith(MOTIVO)


def test_dividido_por_item_so_a_parte_que_nao_e_dinheiro_pede(casa):
    um, dois, _tres = map(str, casa["itens"])
    _postar(casa, "quitar", "DINHEIRO", item_id=um)
    _postar(casa, "quitar", "PIX", item_id=dois)
    assert [l["forma_pagamento"] for l in _lancamentos(casa)] == ["DINHEIRO"]
    _postar(casa, "quitar", "PIX", item_id=dois, **DECLARADO)
    assert [l["forma_pagamento"] for l in _lancamentos(casa)] == ["DINHEIRO", "PIX"]
    assert [a["forma"] for a in _auditoria(casa, "AFIRMACAO_EXPRESSA")] == ["PIX"]


def test_depois_da_parte_em_dinheiro_no_deposito_o_resto_em_pix_ainda_pede(casa):
    """Dentro de um item, a parte em dinheiro entra como depósito prévio, que
    nunca pediu declaração; o Pix dos outros itens continua pedindo."""
    agora = datetime.now()
    with casa["db"].transaction() as con:
        DEP.criar(con, valor_centavos=4000, depositante="Pessoa Exemplo",
                  documento="00000000191", agora=agora.isoformat(timespec="seconds"),
                  forma_pagamento="DINHEIRO", protocolo_id=casa["pid"], hoje=agora.date())
    antes = len(_lancamentos(casa))
    _postar(casa, "quitar_todos", "PIX")
    assert len(_lancamentos(casa)) == antes
    assert _auditoria(casa, "AFIRMACAO_EXPRESSA") == []


def test_a_tela_esconde_o_bloco_so_no_dinheiro(casa):
    """No navegador: o `:has()` de `app.css` segue a forma escolhida, por formulário."""
    sync_api = pytest.importorskip("playwright.sync_api")
    from werkzeug.serving import make_server
    srv = make_server("127.0.0.1", 0, casa["app"], threaded=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        with sync_api.sync_playwright() as p:
            nav = None
            for pedido in ({"channel": "chrome"}, {}):
                try:
                    nav = p.chromium.launch(headless=True, **pedido)
                    break
                except Exception:  # noqa: BLE001 — sem este navegador, tenta o outro
                    continue
            if nav is None:
                pytest.skip("sem navegador nesta máquina")
            tela = nav.new_page(viewport={"width": 1366, "height": 900})
            tela.goto(url + "/login")
            tela.fill('input[name="username"]', "mario")
            tela.fill('input[name="password"]', "Senha#12345")
            tela.press('input[name="password"]', "Enter")
            tela.wait_for_url(lambda u: "/login" not in u)
            tela.goto(url + casa["url"])
            lote = tela.locator("form", has=tela.locator('button[value="quitar_todos"]'))
            item = tela.locator("form", has=tela.locator('button[value="quitar"]')).first
            for form, outro in ((lote, item), (item, lote)):
                for forma in PEDEM:
                    form.locator('select[name="forma_pagamento"]').select_option(forma)
                    assert form.locator(".declaracao-por-fora").is_visible(), forma
                form.locator('select[name="forma_pagamento"]').select_option("DINHEIRO")
                assert not form.locator(".declaracao-por-fora").is_visible()
                assert outro.locator(".declaracao-por-fora").is_visible()
                form.locator('select[name="forma_pagamento"]').select_option("PIX")
            nav.close()
    finally:
        srv.shutdown()
