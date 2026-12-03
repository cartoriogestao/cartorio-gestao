# -*- coding: utf-8 -*-
"""A venda de um cliente não dá por paga a cobrança de outro (30/11/2026).

Na maquininha, a venda que o service_id não acha se procura pelo dia e pelo
valor. Com o preço repetido do balcão, a cobrança de um cliente tomava a
venda de outro e aparecia paga sem ninguém ter pago. Aqui, quem grava a
resposta do banco (`cobranca.gravar_resposta`) recusa a venda que já está
noutra cobrança e não escolhe entre duas cobranças abertas iguais. E quem
cadastra (`cobranca.cadastrar`) não repete uma cobrança em aberto sem motivo.

Dados todos fictícios.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest

import cobranca as CB
from bd_nativo import banco

FUSO = timezone(timedelta(hours=-3))
CEDO = datetime(2031, 3, 4, 9, 0, tzinfo=FUSO)
VALOR = 4321
PAGADOR = {"nome": "Cliente Ficticio", "documento": "00000000191", "logradouro": "Rua Um",
           "numero": "1", "bairro": "Centro", "cidade": "Cidade Exemplo", "uf": "MA",
           "cep": "65000000"}


def _protocolo(db, numero: str) -> int:
    with db.transaction() as con:
        b = banco(con)
        p = b.escrever("""INSERT INTO cx_protocolos (numero, data_abertura, interessado, criado_em)
                          VALUES (%s, '2031-03-04', 'Cliente Ficticio', %s) RETURNING id""",
                       (numero, CEDO.isoformat()))[0]["id"]
        b.escrever("""INSERT INTO cx_protocolo_atos (protocolo_id, descricao, valor_total)
                      VALUES (%s, 'Certidao ficticia', %s)""", (p, CB.reais(VALOR)))
    return int(p)


def _cobranca(db, protocolo_id, *, minuto: int, forma="PIX", valor=VALOR, **mais) -> int:
    with db.transaction() as con:
        i = CB.cadastrar(con, agora=CEDO + timedelta(minutes=minuto), por="Atendente Ficticio",
                         banco_codigo=CB.PARCELA, ambiente="sandbox", protocolo_id=protocolo_id,
                         valor_centavos=valor, vencimento="2031-03-10", pagador=PAGADOR,
                         forma_pedida=forma, **mais)
        banco(con).escrever("UPDATE cb_cobrancas SET situacao = 'ABERTA', banco_id = %s "
                            "WHERE id = %s", (f"pos:CG{i}", i))
    return i


def _paga(venda: str, **mais) -> dict:
    return {"situacao": CB.RECEBIDA, "banco_id": f"pos:{venda}", "banco_pagamento_id": venda,
            "valor_recebido": VALOR, "forma_recebida": "PIX", "data_pagamento": "2031-03-04",
            "banco_status": "SUCCEEDED", **mais}


def _gravar(db, i, r, *, minuto=90) -> str:
    with db.transaction() as con:
        return CB.gravar_resposta(con, i, r, por="automação",
                                  agora=CEDO + timedelta(minutes=minuto))


def _c(db, i) -> dict:
    with db.connect() as con:
        return CB.cobranca(con, i)


def _eventos(db, i, operacao="CONFERIR_VENDA") -> list[dict]:
    with db.connect() as con:
        return [e for e in CB.eventos(con, i) if e["operacao"] == operacao]


def _depositos(db, protocolo_id) -> int:
    with db.connect() as con:
        return int(banco(con).valor("SELECT count(*) FROM cx_depositos WHERE protocolo_id = %s",
                                    (protocolo_id,)))


@pytest.fixture
def db(cg_casa_logada):
    return cg_casa_logada["db"]


# ------------------------------------------- a venda que já é de outra

def test_venda_ja_lancada_noutra_cobranca_nao_da_esta_por_paga(db):
    p1, p2 = _protocolo(db, "9999.11.1"), _protocolo(db, "9999.11.2")
    dona = _cobranca(db, p1, minuto=0)
    assert _gravar(db, dona, _paga("venda-a"), minuto=1) == CB.LANCADA
    outra = _cobranca(db, p2, minuto=60)
    assert _gravar(db, outra, _paga("venda-a")) == CB.ABERTA
    c = _c(db, outra)
    assert c["situacao"] == CB.ABERTA and c["banco_status"] == CB.CONFERIR_A_VIA
    assert not c["banco_pagamento_id"] and c["valor_recebido"] is None
    assert c["banco_id"] == f"pos:CG{outra}"
    assert f"CG{dona}" in c["banco_motivo"] and "venda-a" in c["banco_motivo"]
    assert _depositos(db, p2) == 0
    assert [e["resultado"] for e in _eventos(db, outra)] == ["RECUSADA"]


def test_a_recusa_nao_se_repete_a_cada_rodada(db):
    p1, p2 = _protocolo(db, "9999.11.3"), _protocolo(db, "9999.11.4")
    dona = _cobranca(db, p1, minuto=0)
    _gravar(db, dona, _paga("venda-b"), minuto=1)
    outra = _cobranca(db, p2, minuto=60)
    for minuto in (90, 120, 150):
        _gravar(db, outra, _paga("venda-b"), minuto=minuto)
    assert len(_eventos(db, outra)) == 1


def test_venda_de_outra_ainda_recebida_e_sem_protocolo_tambem_recusa(db):
    dona = _cobranca(db, None, minuto=0)
    _gravar(db, dona, _paga("venda-c"), minuto=1)
    with db.transaction() as con:   # a dona confirmada, mas presa antes do caixa
        banco(con).escrever("UPDATE cb_cobrancas SET situacao = 'RECEBIDA', deposito_id = NULL "
                            "WHERE id = %s", (dona,))
    outra = _cobranca(db, None, minuto=60)
    assert _gravar(db, outra, _paga("venda-c")) == CB.ABERTA


def test_mesma_venda_da_maquininha_sem_id_de_pagamento_tambem_recusa(db):
    dona = _cobranca(db, None, minuto=0)
    _gravar(db, dona, _paga("venda-d"), minuto=1)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cb_cobrancas SET banco_pagamento_id = '' WHERE id = %s",
                            (dona,))
    outra = _cobranca(db, None, minuto=60)
    assert _gravar(db, outra, {**_paga("venda-d"), "banco_pagamento_id": ""}) == CB.ABERTA


def test_emitindo_recusada_fica_aberta(db):
    dona = _cobranca(db, None, minuto=0)
    _gravar(db, dona, _paga("venda-e"), minuto=1)
    outra = _cobranca(db, None, minuto=60)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cb_cobrancas SET situacao = 'EMITINDO' WHERE id = %s", (outra,))
    assert _gravar(db, outra, _paga("venda-e")) == CB.ABERTA
    assert _c(db, outra)["situacao"] == CB.ABERTA


def test_a_ja_gravada_como_recebida_nao_muda(db):
    """As cobranças de 30/11 que já constam pagas ficam como estão."""
    dona = _cobranca(db, None, minuto=0)
    _gravar(db, dona, _paga("venda-f"), minuto=1)
    antiga = _cobranca(db, None, minuto=60)
    with db.transaction() as con:
        banco(con).escrever(
            """UPDATE cb_cobrancas SET situacao = 'RECEBIDA', banco_id = 'pos:venda-f',
                   banco_pagamento_id = 'venda-f', valor_recebido = %s, forma_recebida = 'PIX',
                   data_pagamento = '2031-03-04' WHERE id = %s""", (VALOR, antiga))
    assert _gravar(db, antiga, _paga("venda-f")) == CB.RECEBIDA
    assert _eventos(db, antiga) == []


def test_a_venda_que_e_so_desta_confirma_e_entra_no_caixa(db):
    p = _protocolo(db, "9999.11.5")
    i = _cobranca(db, p, minuto=0)
    assert _gravar(db, i, _paga("venda-g")) == CB.LANCADA
    assert _depositos(db, p) == 1 and _eventos(db, i) == []


def test_duas_rodadas_ao_mesmo_tempo_dao_a_venda_a_uma_so(db):
    a, b = _cobranca(db, None, minuto=0), _cobranca(db, None, minuto=1)
    barreira = Barrier(2)

    def gravar(i):
        barreira.wait(timeout=15)
        return _gravar(db, i, _paga("venda-h"))

    with ThreadPoolExecutor(max_workers=2) as pool:
        resultado = sorted(pool.map(gravar, (a, b)))
    assert resultado == sorted([CB.ABERTA, CB.LANCADA])


# ------------------------------- duas abertas iguais e a venda do dia

def test_achada_pelo_dia_com_outra_aberta_igual_nao_escolhe(db):
    p1, p2 = _protocolo(db, "9999.11.6"), _protocolo(db, "9999.11.7")
    a, b = _cobranca(db, p1, minuto=0), _cobranca(db, p2, minuto=5)
    pelo_dia = _paga("venda-i", **{CB.ACHADA_POR_DIA_E_VALOR: True,
                                    CB.HORA_DA_VENDA: "2031-03-04T09:07:00"})
    assert _gravar(db, a, pelo_dia) == CB.ABERTA
    assert _gravar(db, b, pelo_dia) == CB.ABERTA
    assert f"CG{b}" in _c(db, a)["banco_motivo"] and f"CG{a}" in _c(db, b)["banco_motivo"]
    assert _depositos(db, p1) == _depositos(db, p2) == 0


def test_achada_pelo_service_id_confirma_mesmo_com_outra_aberta_igual(db):
    p1, p2 = _protocolo(db, "9999.11.8"), _protocolo(db, "9999.11.9")
    a, _b = _cobranca(db, p1, minuto=0), _cobranca(db, p2, minuto=5)
    assert _gravar(db, a, _paga("venda-j")) == CB.LANCADA


def test_outra_aberta_criada_depois_da_venda_nao_disputa(db):
    p1, p2 = _protocolo(db, "9999.11.10"), _protocolo(db, "9999.11.11")
    a, _b = _cobranca(db, p1, minuto=0), _cobranca(db, p2, minuto=30)
    pelo_dia = _paga("venda-k", **{CB.ACHADA_POR_DIA_E_VALOR: True,
                                    CB.HORA_DA_VENDA: "2031-03-04T09:10:00"})
    assert _gravar(db, a, pelo_dia) == CB.LANCADA


def test_outra_aberta_do_mesmo_protocolo_nao_disputa(db):
    p = _protocolo(db, "9999.11.12")
    a = _cobranca(db, p, minuto=0)
    _cobranca(db, p, minuto=2, repetir_motivo="maquininha recusou o primeiro",
              repetir_ciencia=True)
    pelo_dia = _paga("venda-l", **{CB.ACHADA_POR_DIA_E_VALOR: True,
                                    CB.HORA_DA_VENDA: "2031-03-04T09:05:00"})
    assert _gravar(db, a, pelo_dia) == CB.LANCADA


@pytest.mark.parametrize("mudanca", [{"valor": VALOR + 1}, {"forma": "DEBITO"}])
def test_outra_aberta_de_outro_valor_ou_forma_nao_disputa(db, mudanca):
    p1, p2 = _protocolo(db, "9999.11.13"), _protocolo(db, "9999.11.14")
    a = _cobranca(db, p1, minuto=0)
    _cobranca(db, p2, minuto=5, **mudanca)
    pelo_dia = _paga("venda-m", **{CB.ACHADA_POR_DIA_E_VALOR: True,
                                    CB.HORA_DA_VENDA: "2031-03-04T09:07:00"})
    assert _gravar(db, a, pelo_dia) == CB.LANCADA


def test_a_ficha_avisa_o_balcao(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    dona = _cobranca(db, None, minuto=0)
    _gravar(db, dona, _paga("venda-n"), minuto=1)
    outra = _cobranca(db, None, minuto=60)
    _gravar(db, outra, _paga("venda-n"))
    html = c.get(f"/caixa/cobranca/{outra}").get_data(as_text=True)
    assert 'id="cg-conferir-via"' in html and "Pagamento não aceito" in html
    assert "o banco diz CONFERIR_VIA" not in html


# ---------------------------------------- a cobrança repetida no cadastro

def test_cobranca_repetida_em_aberto_pede_motivo(db):
    p = _protocolo(db, "9999.11.20")
    primeira = _cobranca(db, p, minuto=0)
    with pytest.raises(CB.CobrancaRepetida) as erro:
        _cobranca(db, p, minuto=1)
    assert [o["id"] for o in erro.value.outras] == [primeira]
    assert f"CG{primeira}" in str(erro.value)


@pytest.mark.parametrize("motivo,ciencia", [("curto", True), ("a maquininha recusou", False),
                                            ("", False)])
def test_motivo_curto_ou_sem_ciencia_nao_repete(db, motivo, ciencia):
    p = _protocolo(db, "9999.11.21")
    _cobranca(db, p, minuto=0)
    with pytest.raises(CB.CobrancaRepetida):
        _cobranca(db, p, minuto=1, repetir_motivo=motivo, repetir_ciencia=ciencia)


def test_com_motivo_e_ciencia_repete_e_o_rastro_guarda(db):
    p = _protocolo(db, "9999.11.22")
    primeira = _cobranca(db, p, minuto=0)
    segunda = _cobranca(db, p, minuto=1, repetir_motivo="cliente trocou para o boleto",
                        repetir_ciencia=True)
    cadastro = _eventos(db, segunda, "CADASTRAR")[0]["mensagem"]
    assert f"repete CG{primeira}" in cadastro and "trocou para o boleto" in cadastro


@pytest.mark.parametrize("situacao", ["FALHOU", "CANCELADA", "BAIXADA", "RECEBIDA", "LANCADA"])
def test_a_anterior_que_nao_esta_em_aberto_nao_barra(db, situacao):
    p = _protocolo(db, "9999.11.23")
    primeira = _cobranca(db, p, minuto=0)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cb_cobrancas SET situacao = %s WHERE id = %s",
                            (situacao, primeira))
    assert _cobranca(db, p, minuto=1)


def test_outro_valor_ou_sem_protocolo_nao_barra(db):
    p = _protocolo(db, "9999.11.24")
    _cobranca(db, p, minuto=0)
    assert _cobranca(db, p, minuto=1, valor=VALOR + 100)
    _cobranca(db, None, minuto=2)
    assert _cobranca(db, None, minuto=3)


def test_duas_abas_ao_mesmo_tempo_nao_repetem(db):
    p = _protocolo(db, "9999.11.25")
    barreira = Barrier(2)

    def cadastrar(minuto):
        barreira.wait(timeout=15)
        try:
            return _cobranca(db, p, minuto=minuto)
        except CB.CobrancaRepetida:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        feitos = list(pool.map(cadastrar, (0, 0)))
    assert sum(f is not None for f in feitos) == 1


def _token(c, url):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                     c.get(url).get_data(as_text=True)).group(1)


def test_a_tela_pede_o_motivo_e_depois_repete(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    p = _protocolo(db, "9999.11.26")
    primeira = _cobranca(db, p, minuto=0)
    tela = f"/caixa/cobranca/nova?protocolo_id={p}"
    campos = {"protocolo_id": p, "valor": CB.reais(VALOR), "vencimento": "2099-12-31",
              "forma_maquina": "PIX", **PAGADOR}
    r = c.post("/caixa/cobranca/nova", data={"csrf_token": _token(c, tela), **campos})
    html = r.get_data(as_text=True)
    assert 'id="cobranca-repetida"' in html and 'name="repetir_motivo"' in html
    assert f"CG{primeira}" in html
    with db.connect() as con:
        antes = banco(con).valor("SELECT count(*) FROM cb_cobrancas WHERE protocolo_id = %s", (p,))
    assert antes == 1
    r = c.post("/caixa/cobranca/nova", data={
        "csrf_token": _token(c, tela), **campos,
        "repetir_motivo": "a maquininha recusou o primeiro", "repetir_ciencia": "1"},
        follow_redirects=True)
    assert r.status_code == 200
    with db.connect() as con:
        depois = banco(con).valor("SELECT count(*) FROM cb_cobrancas WHERE protocolo_id = %s", (p,))
    assert depois == 2
