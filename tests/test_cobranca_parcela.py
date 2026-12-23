# -*- coding: utf-8 -*-
"""A Parcela Express emite um link de Pix, boleto e cartão. Sem rede."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

import cobranca as CB
import cobranca_parcela as PX
from bd_nativo import banco
from despesas_inter import Resposta

AGORA = datetime(2026, 11, 5, 15, 0, tzinfo=timezone(timedelta(hours=-3)))
PAGADOR = {"nome": "FULANA DE TAL", "documento": "000.000.001-91", "email": "",
           "logradouro": "Rua Um", "numero": "10", "complemento": "", "bairro": "Centro",
           "cidade": "Cidade Exemplo", "uf": "MA", "cep": "65000-000"}

CAMPOS = {"email": "caixa@exemplo.test", "senha": "segredo-ficticio",
          "seller_id": "seller-de-teste"}
COBRANCA = {
    "seu_numero": "2026.11.1", "valor": 15000, "vencimento": "2026-11-10",
    "pagador_nome": "Cliente Exemplo", "pagador_documento": "04785512388",
    "pagador_email": "cliente@exemplo.test",
    "pagador_endereco": '{"logradouro":"Rua de Exemplo","numero":"10",'
                        '"cep":"65936000","cidade":"Cidade Exemplo","uf":"MA",'
                        '"bairro":"Centro"}',
    "mensagem": "Emolumentos do protocolo 2026.11.1",
    "banco_id": "tok-1",
}


class Transporte:
    def __init__(self, respostas: dict):
        self.respostas = respostas
        self.chamadas = []

    def __call__(self, metodo, url, *, json_corpo=None, cabecalhos=None):
        self.chamadas.append((metodo, url, json_corpo, cabecalhos or {}))
        for trecho, resposta in self.respostas.items():
            if trecho in url:
                if isinstance(resposta, Exception):
                    raise resposta
                return resposta
        return Resposta(404, {"message": url})


def _cliente(respostas) -> tuple[PX.ClienteCobrancaParcela, Transporte]:
    t = Transporte(respostas)
    return PX.ClienteCobrancaParcela("sandbox", t, CAMPOS), t


def test_a_emissao_pede_pix_boleto_e_cartao_em_centavos():
    cliente, t = _cliente({
        PX.CAMINHO_DO_TOKEN: Resposta(200, {"access_token": "jwt", "expires_in": 3600}),
        "/v1/payment-links": Resposta(201, {"id": "id-1", "token": "tok-1",
                                            "url": "https://sandbox.parcelaexpress.com.br/l/tok-1",
                                            "status": "active"}),
    })
    assert cliente.emitir(COBRANCA) == "tok-1"
    corpo = t.chamadas[1][2]
    assert corpo["amount"] == 15000
    assert corpo["payment_methods"] == ["pix", "billet", "card"]
    assert corpo["seller_id"] == CAMPOS["seller_id"]
    assert t.chamadas[0][1].startswith(PX.ENDERECOS["sandbox"])
    assert "Bearer jwt" in t.chamadas[1][3]["Authorization"]


def test_o_cartao_pago_vira_recebida():
    lido = PX.ler({
        "token": "tok-1", "url": "https://pay.exemplo/tok-1", "status": "active",
        "sale": {"id": "venda-ficticia", "status": "paid", "form_payment": "credit", "amount": 15000,
                 "updated_at": "2026-11-10T15:00:00Z"},
    })
    assert lido["situacao"] == CB.RECEBIDA
    assert lido["forma_recebida"] == "CARTAO"
    assert lido["valor_recebido"] == 15000
    assert lido["link_pagamento"] == "https://pay.exemplo/tok-1"


def test_o_link_aberto_nao_vira_pago():
    lido = PX.ler({"token": "tok-1", "url": "https://pay.exemplo/tok-1",
                   "status": "active", "sale": {"status": "pending"}})
    assert lido["situacao"] == CB.ABERTA
    assert "forma_recebida" not in lido


def test_o_cancelamento_usa_o_id_do_link():
    cliente, t = _cliente({
        PX.CAMINHO_DO_TOKEN: Resposta(200, {"access_token": "jwt", "expires_in": 3600}),
        "/v1/sellers/seller-de-teste/payment-links": Resposta(200, {
            "results": [{"id": "id-real", "token": "tok-1", "status": "active"}],
            "has_more": False}),
        "/cancel": Resposta(200, {}),
    })
    cliente.cancelar(COBRANCA, "cliente desistiu do ato")
    assert any(c[0] == "POST" and c[1].endswith("/id-real/cancel") for c in t.chamadas)


def test_o_pix_vai_para_a_maquininha():
    t = Transporte({
        PX.CAMINHO_DO_TOKEN: Resposta(200, {"access_token": "jwt", "expires_in": 3600}),
        "/v1/pos/payments/": Resposta(201, {"id": "venda-1"}),
    })
    cliente = PX.ClienteCobrancaParcela(
        "sandbox", t, {**CAMPOS, "terminal_id": "S1F2-TESTE"})
    assert cliente.emitir({**COBRANCA, "forma_pedida": "PIX"}) == "pos:venda-1"
    corpo = t.chamadas[1][2]
    assert corpo["terminal_id"] == "S1F2-TESTE"
    assert corpo["is_pix"] is True
    assert corpo["is_debit"] is False
    assert corpo["amount"] == 150.0
    assert t.chamadas[1][1].endswith("/v1/pos/payments/" + CAMPOS["seller_id"])


def test_o_credito_leva_a_taxa_para_o_cliente_e_o_debito_nao():
    """R$ 224,04 no crédito à vista: a Parcela tirou R$ 6,47 dos emolumentos.
    Enviado R$ 230,71, a taxa de 2,89% deixa o líquido nos R$ 224,04."""
    assert PX._taxa_arredondada(22404, PX.TAXA_CREDITO_AVISTA_BPS) == 647
    assert PX.valor_na_maquina("CREDITO", 22404) == 23071
    assert 23071 - PX._taxa_arredondada(23071, PX.TAXA_CREDITO_AVISTA_BPS) == 22404
    for forma in ("PIX", "DEBITO"):
        assert PX.valor_na_maquina(forma, 22404) == 22404
    cliente, t = _maquina({"/v1/pos/payments/": Resposta(201, {"id": "venda-1"})})
    cliente.emitir({**NA_MAQUINA, "forma_pedida": "CREDITO", "valor": 22404})
    assert t.chamadas[1][2]["amount"] == 230.71


def test_sem_codigo_a_maquininha_recusa():
    cliente, _t = _cliente({
        PX.CAMINHO_DO_TOKEN: Resposta(200, {"access_token": "jwt", "expires_in": 3600}),
    })
    with pytest.raises(PX.Recusa) as erro:
        cliente.emitir({**COBRANCA, "forma_pedida": "CREDITO"})
    assert "maquininha" in str(erro.value)


def test_pagamento_por_fora_pede_afirmacao_e_ciencia():
    cfg = {"cobranca_ligada": "1", "cobranca_banco": "PARCELA"}
    assert CB.instituicao_ligada(cfg).startswith("Parcela")
    motivo = ("o cliente pagou por fora neste atendimento de transicao "
              "porque a maquininha estava sem rede no balcao")
    for forma in ("PIX", "DEBITO", "CREDITO", "TRANSFERENCIA", "DEPOSITO", "BOLETO", ""):
        with pytest.raises(CB.CobrancaError):
            CB.conferir_pagamento_por_fora(
                forma, cfg, afirmo=False, afirmacao="", ciencia=False)
        with pytest.raises(CB.CobrancaError, match="ciência"):
            CB.conferir_pagamento_por_fora(
                forma, cfg, afirmo=True, afirmacao=motivo, ciencia=False)
        feito = CB.conferir_pagamento_por_fora(
            forma, cfg, afirmo=True, afirmacao=motivo, ciencia=True)
        assert "dentro do sistema" in feito["ciencia"]
    assert CB.conferir_pagamento_por_fora(
        "GRATUITO", cfg, afirmo=False, afirmacao="", ciencia=False) is None
    assert CB.conferir_pagamento_por_fora(
        "PIX", {"cobranca_ligada": "0", "cobranca_banco": "PARCELA"},
        afirmo=False, afirmacao="", ciencia=False) is None


def test_dinheiro_nao_pede_declaracao():
    """O titular, 22/12/2026: «pode tirar a declaração só do dinheiro»."""
    cfg = {"cobranca_ligada": "1", "cobranca_banco": "PARCELA"}
    assert CB.conferir_pagamento_por_fora(
        "DINHEIRO", cfg, afirmo=False, afirmacao="", ciencia=False) is None
    assert CB.FORMAS_SEM_DECLARACAO == {"DINHEIRO"}


def test_o_codigo_da_maquininha_e_opcional():
    sem = PX.conferir_credencial(CAMPOS)
    assert sem["terminal_id"] == ""
    com = PX.conferir_credencial({**CAMPOS, "terminal_id": " POS-01 "})
    assert com["terminal_id"] == "POS-01"
    with pytest.raises(CB.CobrancaError):
        PX.conferir_credencial({**CAMPOS, "terminal_id": "com espaço"})


def test_a_producao_e_a_base_do_portal():
    assert PX.ENDERECOS["producao"] == "https://api-prod.parcelaexpress.com.br"
    assert PX.ENDERECOS["sandbox"].startswith("https://sandbox.")


def test_login_inexistente_diz_o_caminho():
    cliente, _t = _cliente({
        PX.CAMINHO_DO_TOKEN: Resposta(404, {"message": "not found"}),
    })
    with pytest.raises(PX.Recusa) as erro:
        cliente.emitir(COBRANCA)
    assert PX.CAMINHO_DO_TOKEN in str(erro.value)


# ------------------------------------- o caixa geral (oficial, 05/11/2026)

def _abrir_caixa(con, operador: str, dia: str) -> int:
    return int(banco(con).escrever(
        """INSERT INTO cx_caixas (data, operador_nome, aberto_em, situacao)
           VALUES (%s, %s, %s, 'ABERTO') RETURNING id""",
        (dia, operador, f"{dia}T08:00:00"))[0]["id"])


def _cobranca_paga(db, protocolo_id: int) -> int:
    with db.transaction() as con:
        i = CB.cadastrar(
            con, agora=AGORA, por="balcao", banco_codigo=CB.PARCELA, ambiente="sandbox",
            protocolo_id=protocolo_id, valor_centavos=12345, vencimento="2026-11-20",
            pagador=PAGADOR, mensagem="Emolumentos.", forma_pedida="PIX")
        CB.gravar_resposta(con, i, {
            "situacao": CB.RECEBIDA, "banco_id": "pos:venda-1", "valor_recebido": 12345,
            "data_pagamento": "2026-11-05", "forma_recebida": "PIX",
            "banco_status": "PAID"}, por="automação", agora=AGORA)
    return i


@pytest.fixture
def protocolo(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        p = banco(con).escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, interessado,
                   interessado_documento, criado_em, pronto_para_lavrar)
               VALUES ('2026.11.900', '2026-11-05', 'FULANA DE TAL', '00000000191',
                       '2026-11-05T09:00:00', 1) RETURNING id""", ())
        protocolo_id = int(p[0]["id"])
        banco(con).escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, valor_total)
               VALUES (%s, 'Certidão', '123,45')""", (protocolo_id,))
    return {**cg_casa_logada, "protocolo_id": protocolo_id}


def _quitado(db, protocolo_id: int) -> int:
    with db.connect() as con:
        linha = banco(con).um(
            "SELECT COALESCE(quitado, 0) AS quitado FROM cx_protocolo_atos WHERE protocolo_id = %s",
            (protocolo_id,))
    return int(linha["quitado"])


def test_paga_com_caixa_geral_aberto_entra_no_bancario_e_quita(protocolo):
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    with db.transaction() as con:
        geral = _abrir_caixa(con, CB.OPERADOR_DO_CAIXA_GERAL, "2026-11-05")
        escrevente = _abrir_caixa(con, "ESCREVENTE EXEMPLO", "2026-11-05")
    i = _cobranca_paga(db, pid)
    with db.connect() as con:
        c = CB.cobranca(con, i)
        dep = banco(con).um("SELECT * FROM cx_depositos WHERE id = %s", (c["deposito_id"],))
        lanc = banco(con).um("SELECT * FROM cx_lancamentos WHERE id = %s", (dep["lancamento_id"],))
        no_escrevente = banco(con).um(
            "SELECT id FROM cx_lancamentos WHERE caixa_id = %s", (escrevente,))
    assert c["situacao"] == CB.LANCADA
    assert lanc["caixa_id"] != geral and lanc["forma_pagamento"] == "PIX"
    assert dep["protocolo_id"] == pid
    assert no_escrevente is None
    assert _quitado(db, pid) == 1


def test_sem_caixa_geral_cria_bancario_separado_do_escrevente(protocolo):
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    with db.transaction() as con:
        escrevente = _abrir_caixa(con, "ESCREVENTE EXEMPLO", "2026-11-05")
        ontem = _abrir_caixa(con, CB.OPERADOR_DO_CAIXA_GERAL, "2026-11-04")
    i = _cobranca_paga(db, pid)
    with db.connect() as con:
        c = CB.cobranca(con, i)
        depositos = banco(con).ler("SELECT id FROM cx_depositos WHERE protocolo_id = %s", (pid,))
        lancamentos = banco(con).ler(
            "SELECT id FROM cx_lancamentos WHERE caixa_id IN (%s, %s)", (escrevente, ontem))
    assert c["situacao"] == CB.LANCADA and c["deposito_id"]
    assert len(depositos) == 1 and lancamentos == []
    assert _quitado(db, pid) == 1
    with db.transaction() as con, pytest.raises(CB.CobrancaError, match="já foi lançada"):
        CB.lancar_no_caixa(con, i, por="balcao", agora=AGORA, caixa_id=escrevente)


def test_abrir_caixa_geral_nao_duplica_recebimento_bancario(protocolo):
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    i = _cobranca_paga(db, pid)
    with db.transaction() as con:
        assert CB.recolher_no_caixa_geral(con, por="balcao", agora=AGORA) == []
        _abrir_caixa(con, CB.OPERADOR_DO_CAIXA_GERAL, "2026-11-05")
        feitos = CB.recolher_no_caixa_geral(con, por="balcao", agora=AGORA)
        de_novo = CB.recolher_no_caixa_geral(con, por="balcao", agora=AGORA)
    assert feitos == [] and de_novo == []
    with db.connect() as con:
        assert CB.cobranca(con, i)["situacao"] == CB.LANCADA
    assert _quitado(db, pid) == 1


def test_a_tela_abre_o_caixa_geral_e_recolhe_o_pendente(protocolo):
    db, pid, c = protocolo["db"], protocolo["protocolo_id"], protocolo["c"]
    i = _cobranca_paga(db, pid)
    pagina = c.get("/caixa").get_data(as_text=True)
    assert "Abrir o caixa geral de hoje" in pagina
    assert "Lançar no meu caixa" not in c.get(f"/caixa/cobranca/{i}").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', pagina).group(1)
    r = c.post("/caixa", data={"csrf_token": token, "acao": "abrir_geral"}, follow_redirects=True)
    assert r.status_code == 200
    assert "Caixa geral aberto" in r.get_data(as_text=True)
    with db.connect() as con:
        cobranca = CB.cobranca(con, i)
        caixa = CB.caixa_geral_de_hoje(con, datetime.now().date())
    assert cobranca["situacao"] == CB.LANCADA and caixa
    assert _quitado(db, pid) == 1


# ------------- a recusa da maquininha com o motivo (10/11/2026, OpenAPI V1)

LOGIN = {PX.CAMINHO_DO_TOKEN: Resposta(200, {"id_token": "jwt", "refresh_token": "r"})}
NA_MAQUINA = {**COBRANCA, "forma_pedida": "PIX", "seu_numero": "CG9"}


def _maquina(respostas) -> tuple[PX.ClienteCobrancaParcela, Transporte]:
    t = Transporte({**LOGIN, **respostas})
    return PX.ClienteCobrancaParcela("sandbox", t, {**CAMPOS, "terminal_id": "S1F2-TESTE"}), t


def _venda(ident, status, **mais):
    return {"id": ident, "service_id": "CG9", "status": status, "form_payment": "pix_pos",
            "amount": 15000, "updated_at": "2026-11-10T14:00:00Z", **mais}


@pytest.mark.parametrize("forma", ["PIX", "DEBITO", "CREDITO"])
def test_a_maquininha_recebe_ao_menos_uma_parcela(forma):
    """A Parcela recusa instalments 0: «instalments must not be less than 1»."""
    cliente, t = _maquina({"/v1/pos/payments/": Resposta(201, {"id": "venda-1"})})
    assert cliente.emitir({**NA_MAQUINA, "forma_pedida": forma}) == "pos:venda-1"
    corpo = t.chamadas[1][2]
    assert corpo["instalments"] == 1
    assert corpo["is_pix"] is (forma == "PIX")
    assert corpo["is_debit"] is (forma == "DEBITO")


@pytest.mark.parametrize("forma", ["PIX", "DEBITO", "CREDITO"])
@pytest.mark.parametrize("centavos,reais", [(5358, 53.58), (8214, 82.14), (1, 0.01), (10000, 100.0)])
def test_pos_recebe_reais_e_preserva_centavos_no_registro(forma, centavos, reais):
    import json
    cliente, t = _maquina({"/v1/pos/payments/": Resposta(201, {})})
    c = {**NA_MAQUINA, "valor": centavos, "forma_pedida": forma}
    cliente.emitir(c)
    corpo = json.loads(json.dumps(t.chamadas[1][2]))
    # Reais, e não centavos. No crédito à vista vai a taxa por cima (#455).
    assert corpo["amount"] == PX.valor_na_maquina(forma, centavos) / 100
    if forma != "CREDITO":
        assert corpo["amount"] == reais
    assert c["valor"] == centavos


def test_a_resposta_fora_do_json_chega_a_tela():
    cliente, _t = _maquina({"/v1/pos/payments/": Resposta(
        400, b"<html><body><h1>Terminal inativo</h1></body></html>", "text/html")})
    with pytest.raises(PX.Recusa) as erro:
        cliente.emitir(NA_MAQUINA)
    assert "HTTP 400" in str(erro.value)
    assert "Terminal inativo" in str(erro.value)
    assert "<h1>" not in str(erro.value)


def test_a_venda_recusada_na_maquininha_vira_falhou_com_o_motivo():
    cliente, _t = _maquina({
        "/service-id": Resposta(200, [_venda("venda-1", "refused",
                                             refused_reason="Pix expirado no terminal")]),
        "/sales/venda-1": Resposta(200, _venda("venda-1", "refused",
                                               refused_reason="Pix expirado no terminal")),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:venda-1"})
    assert lido["situacao"] == CB.FALHOU
    assert "Pix expirado no terminal" in lido["erro"]
    assert "refused" in lido["erro"] and "venda-1" in lido["erro"]


def test_a_venda_abortada_sem_motivo_diz_que_a_parcela_nao_informou():
    cliente, _t = _maquina({
        "/service-id": Resposta(404, {"message": "not found"}),
        "/sales/venda-1": Resposta(200, _venda("venda-1", "abort")),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:venda-1"})
    assert lido["situacao"] == CB.FALHOU
    assert "sem motivo informado pela Parcela" in lido["erro"]


def test_recusada_e_depois_paga_no_mesmo_service_id_vale_a_paga():
    cliente, _t = _maquina({
        "/service-id": Resposta(200, [_venda("venda-1", "failed"),
                                      _venda("venda-2", "succeeded")]),
        "/sales/venda-1": Resposta(200, _venda("venda-1", "failed")),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:venda-1"})
    assert lido["situacao"] == CB.RECEBIDA
    assert lido["banco_id"] == "pos:venda-2"
    assert lido["forma_recebida"] == "PIX" and lido["valor_recebido"] == 15000


def test_sem_id_no_envio_a_venda_se_acha_pelo_service_id():
    cliente, t = _maquina({
        "/service-id": Resposta(200, [_venda("venda-9", "succeeded")]),
        "/sales/CG9": Resposta(404, {"message": "Sale not found"}),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9"})
    assert lido["situacao"] == CB.RECEBIDA
    assert lido["banco_id"] == "pos:venda-9"
    assert any(c[1].endswith("/sales/CG9/service-id") for c in t.chamadas)
    assert not any(c[1].endswith("/sales/CG9") for c in t.chamadas)


#: A cobrança destes testes nasce às 12:40 do dia 4 (hora da casa); a
#: venda, um minuto depois, em UTC, como a Parcela a devolve.
CRIADA = "2031-03-04T12:40:00"
DEPOIS = {"created_at": "2031-03-04T15:41:00Z"}


def test_sem_service_id_a_venda_paga_do_dia_no_terminal_confirma():
    cliente, t = _maquina({
        "/service-id": Resposta(200, []),
        "/sales?": Resposta(200, {"results": [
            _venda("venda-paga", "succeeded", amount=15000, **DEPOIS),
            _venda("outra", "succeeded", amount=999, **DEPOIS),
        ], "has_more": False}),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9",
                              "criada_em": "2031-03-04T12:40:00"})
    assert lido["situacao"] == CB.RECEBIDA
    assert lido["banco_id"] == "pos:venda-paga"
    assert lido["valor_recebido"] == 15000
    assert any("amount=15000" in url for _m, url, _c, _h in t.chamadas)
    assert not any("/sales/pos/" in url for _m, url, _c, _h in t.chamadas)


def test_o_pix_do_link_nao_esconde_o_pix_da_maquininha():
    cliente, _t = _maquina({
        "/service-id": Resposta(200, []),
        "/sales?": Resposta(200, {"results": [
            _venda("link", "succeeded", form_payment="pix", **DEPOIS),
            _venda("maquina", "succeeded", form_payment="pix_pos", **DEPOIS),
            _venda("abortada", "abort", form_payment="pix_pos", **DEPOIS),
        ], "has_more": False}),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9",
                              "criada_em": "2031-03-04T12:40:00"})
    assert lido["situacao"] == CB.RECEBIDA
    assert lido["banco_id"] == "pos:maquina"


def test_duas_vendas_do_mesmo_valor_no_terminal_nao_escolhe():
    cliente, _t = _maquina({
        "/service-id": Resposta(404, {"message": "not found"}),
        "/sales?": Resposta(200, {"results": [
            _venda("uma", "succeeded", **DEPOIS),
            _venda("duas", "succeeded", **DEPOIS),
        ], "has_more": False}),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9",
                              "criada_em": "2031-03-04T12:40:00"})
    assert lido["situacao"] == CB.ABERTA and lido["banco_status"] == "AGUARDANDO_TERMINAL"


# ---- a venda do dia e do valor que não é desta cobrança (30/11/2026) ----

def _pelo_dia(*vendas):
    return _maquina({
        "/service-id": Resposta(200, []),
        "/sales?": Resposta(200, {"results": list(vendas), "has_more": False}),
    })[0].consultar({**NA_MAQUINA, "banco_id": "pos:CG9", "criada_em": CRIADA})


def test_venda_paga_antes_da_cobranca_nao_e_dela():
    # Paga às 11:00 da casa; a cobrança nasceu às 12:40. Era de outro cliente.
    lido = _pelo_dia(_venda("de-outro", "succeeded", created_at="2031-03-04T14:00:00Z"))
    assert lido["situacao"] == CB.ABERTA and lido["banco_status"] == "AGUARDANDO_TERMINAL"
    assert "banco_pagamento_id" not in lido


def test_venda_sem_hora_nao_confirma():
    lido = _pelo_dia(_venda("sem-hora", "succeeded", updated_at=None))
    assert lido["situacao"] == CB.ABERTA


@pytest.mark.parametrize("hora,confirma", [
    ("2031-03-04T15:39:11Z", True),    # 49 s «antes»: o relógio da Parcela adiantado
    ("2031-03-04T15:36:41Z", False),   # 3 min 19 s antes: passa da folga
])
def test_a_folga_do_relogio_e_de_dois_minutos(hora, confirma):
    lido = _pelo_dia(_venda("perto", "succeeded", created_at=hora))
    assert (lido["situacao"] == CB.RECEBIDA) is confirma


def test_sem_created_at_vale_a_hora_da_ultima_mudanca():
    lido = _pelo_dia(_venda("so-updated", "succeeded", updated_at="2031-03-04T15:52:00Z"))
    assert lido["situacao"] == CB.RECEBIDA and lido["banco_pagamento_id"] == "so-updated"


def test_a_venda_velha_nao_impede_a_nova_e_a_leitura_leva_a_marca():
    lido = _pelo_dia(
        _venda("de-outro", "succeeded", created_at="2031-03-04T13:10:00Z"),
        _venda("desta", "succeeded", created_at="2031-03-04T15:55:00Z"))
    assert lido["situacao"] == CB.RECEBIDA and lido["banco_pagamento_id"] == "desta"
    assert lido[CB.ACHADA_POR_DIA_E_VALOR] is True
    assert lido[CB.HORA_DA_VENDA] == "2031-03-04T12:55:00"


def test_o_pix_do_link_de_outra_cobranca_nao_vira_pix_da_maquininha():
    # Sem Pix da maquininha no dia, a busca aceita o Pix de link. O link de
    # outra cobrança nasceu antes desta, e a venda dele também.
    lido = _pelo_dia(_venda("link-alheio", "succeeded", form_payment="pix",
                            type="payment_link", created_at="2031-03-04T14:20:00Z"))
    assert lido["situacao"] == CB.ABERTA


def test_achada_pelo_service_id_nao_leva_a_marca():
    cliente, _t = _maquina({"/service-id": Resposta(200, [_venda("venda-9", "succeeded")])})
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9", "criada_em": CRIADA})
    assert lido["situacao"] == CB.RECEBIDA
    assert CB.ACHADA_POR_DIA_E_VALOR not in lido


def test_sem_venda_alguma_continua_aguardando():
    cliente, _t = _maquina({
        "/service-id": Resposta(404, {"message": "not found"}),
        "/sales/CG9": Resposta(404, {"message": "Sale not found"}),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9"})
    assert lido["situacao"] == CB.ABERTA and lido["banco_status"] == "AGUARDANDO_TERMINAL"
    assert "ainda não localizado" in lido["banco_motivo"]


def test_pos_aceito_sem_sale_id_consulta_direto_o_servico_como_na_producao():
    cliente, t = _maquina({
        "/v1/pos/payments/": Resposta(201, {}),
        "/service-id": Resposta(200, []),
        "/sales/CG9": Resposta(400, {"message": "Sale not found"}),
    })
    ident = cliente.emitir(NA_MAQUINA)
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": ident})
    assert ident == "pos:CG9" and lido["situacao"] == CB.ABERTA
    assert not any(c[1].endswith("/sales/CG9") for c in t.chamadas)
    assert sum(c[0] == "POST" and "/pos/payments/" in c[1] for c in t.chamadas) == 1


def test_sale_id_nao_encontrado_com_http400_tambem_busca_por_servico():
    cliente, _t = _maquina({
        "/service-id": Resposta(200, [_venda("venda-9", "succeeded")]),
        "/sales/venda-antiga": Resposta(400, {"message": "Sale not found"}),
    })
    lido = cliente.consultar({**NA_MAQUINA, "banco_id": "pos:venda-antiga"})
    assert lido["banco_id"] == "pos:venda-9" and lido["situacao"] == CB.RECEBIDA


def test_outro_erro_http400_nao_e_tratado_como_venda_ausente():
    cliente, t = _maquina({
        "/sales/venda-antiga": Resposta(400, {"message": "Seller blocked"}),
    })
    with pytest.raises(PX.Recusa, match="Seller blocked"):
        cliente.consultar({**NA_MAQUINA, "banco_id": "pos:venda-antiga"})
    assert not any(c[1].endswith("/service-id") for c in t.chamadas)


def test_duas_vendas_pagas_no_mesmo_service_id_nao_escolhe():
    cliente, _t = _maquina({
        "/service-id": Resposta(200, [_venda("venda-1", "succeeded"),
                                      _venda("venda-2", "succeeded")]),
        "/sales/CG9": Resposta(404, {}),
    })
    with pytest.raises(PX.Recusa, match="mais de uma venda"):
        cliente.consultar({**NA_MAQUINA, "banco_id": "pos:CG9"})


def test_venda_de_outro_estabelecimento_e_recusada():
    cliente, _t = _maquina({
        "/service-id": Resposta(200, [_venda("venda-1", "succeeded",
                                             seller={"id": "outro-seller"})]),
    })
    with pytest.raises(PX.Recusa, match="outro estabelecimento"):
        cliente.procurar(NA_MAQUINA, data_inicial="2026-11-09", data_final="2026-11-10")


def test_procurar_acha_a_venda_da_maquininha_e_nao_o_link():
    cliente, t = _maquina({"/service-id": Resposta(200, [_venda("venda-9", "pending")])})
    assert cliente.procurar(NA_MAQUINA, data_inicial="2026-11-09",
                            data_final="2026-11-10") == "pos:venda-9"
    antes = len(t.chamadas)
    assert cliente.procurar(COBRANCA, data_inicial="2026-11-09", data_final="2026-11-10") is None
    assert len(t.chamadas) == antes


def test_no_link_a_tentativa_recusada_nao_encerra_a_cobranca():
    lido = PX.ler({"token": "tok-1", "status": "active",
                   "sale": {"id": "v", "status": "refused", "refused_reason": "cartao negado"}})
    assert lido["situacao"] == CB.ABERTA


def test_a_recusa_da_maquininha_fica_no_rastro_da_cobranca(protocolo):
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    with db.transaction() as con:
        i = CB.cadastrar(
            con, agora=AGORA, por="balcao", banco_codigo=CB.PARCELA, ambiente="sandbox",
            protocolo_id=pid, valor_centavos=12345, vencimento="2026-11-20",
            pagador=PAGADOR, mensagem="Emolumentos.", forma_pedida="PIX")
        CB.gravar_resposta(con, i, {"banco_id": "pos:venda-1", "situacao": CB.ABERTA},
                           por="automação", agora=AGORA, operacao="EMITIR")
    with db.connect() as con:
        c = CB.cobranca(con, i)
    cliente, _t = _maquina({
        "/service-id": Resposta(200, [{**_venda("venda-1", "refused",
                                                 refused_reason="Pix nao concluido"),
                                       "service_id": c["seu_numero"]}]),
        "/sales/venda-1": Resposta(200, _venda("venda-1", "refused",
                                               refused_reason="Pix nao concluido")),
    })
    import cobranca_banco as CBB
    assert CBB.atualizar(db, i, cliente=cliente, por="automação", agora=AGORA) == CB.FALHOU
    with db.connect() as con:
        c = CB.cobranca(con, i)
        rastro = CB.eventos(con, i)
    assert "Pix nao concluido" in c["erro"]
    assert rastro[-1]["resultado"] == CB.FALHOU and "Pix nao concluido" in rastro[-1]["mensagem"]
    assert c["deposito_id"] is None


# ---- BAIXADA que ainda pode ser paga (12/11/2026, boleto gerado no link) -------

def test_link_expirado_com_venda_pendente_continua_aberta():
    lido = PX.ler({"token": "tok-1", "status": "expired", "url": "https://pay.exemplo/tok-1",
                   "sale": {"id": "v", "status": "pending", "form_payment": "billet"}})
    assert lido["situacao"] == CB.ABERTA
    assert lido["banco_status"] == "PENDING"


@pytest.mark.parametrize("venda", [{}, {"id": "v", "status": "expired"}, {"id": "v", "status": "canceled"}])
def test_link_expirado_sem_venda_viva_continua_baixada_ou_cancelada(venda):
    lido = PX.ler({"token": "tok-1", "status": "expired", "sale": venda})
    assert lido["situacao"] in (CB.BAIXADA, CB.CANCELADA)
    assert lido["situacao"] != CB.ABERTA


def test_a_evidencia_nao_leva_token_link_pagador_nem_contato():
    corpo = {"id": "id-1", "token": "tok-SECRETO", "url": "https://pay.exemplo/tok-SECRETO",
             "status": "expired", "amount": 15000, "payer_name": "FULANO", "payer_document": "00000000191",
             "email": "a@b.test", "phone": "99999", "payer": {"name": "FULANO"},
             "seller": {"id": "seller-de-teste"},
             "sale": {"id": "v1", "status": "pending", "form_payment": "billet", "amount": 15000,
                      "original_amount": 15050, "updated_at": "2026-11-10T15:00:00Z"}}
    texto = PX.evidencia(corpo)
    for proibido in ("SECRETO", "pay.exemplo", "FULANO", "00000000191", "a@b.test", "99999", "seller-de-teste"):
        assert proibido not in texto
    assert '"status":"expired"' in texto and '"status":"pending"' in texto and "15050" in texto


def _link_pago(valor=12345):
    return {"results": [{"id": "id-1", "token": "tok-1", "status": "paid", "amount": valor,
                         "seller": {"id": CAMPOS["seller_id"]},
                         "sale": {"id": "venda-boleto", "status": "succeeded", "form_payment": "billet",
                                  "amount": valor, "original_amount": valor,
                                  "updated_at": "2026-11-05T14:00:00Z"}}],
            "has_more": False}


def _link_expirado_pendente(valor=12345):
    return {"results": [{"id": "id-1", "token": "tok-1", "status": "expired", "amount": valor,
                         "seller": {"id": CAMPOS["seller_id"]},
                         "sale": {"id": "venda-boleto", "status": "pending", "form_payment": "billet",
                                  "amount": valor, "original_amount": valor,
                                  "updated_at": "2026-11-05T14:00:00Z"}}],
            "has_more": False}


def _baixada(db, protocolo_id, *, vencimento="2026-11-13", dias=30):
    with db.transaction() as con:
        i = CB.cadastrar(
            con, agora=AGORA, por="balcao", banco_codigo=CB.PARCELA, ambiente="sandbox",
            protocolo_id=protocolo_id, valor_centavos=12345, vencimento=vencimento,
            pagador=PAGADOR, mensagem="Emolumentos.", forma_pedida="BOLETO",
            dias_apos_vencimento=dias)
        CB.gravar_resposta(con, i, {"banco_id": "tok-1", "situacao": CB.BAIXADA,
                                    "banco_status": "PENDING"}, por="automacao", agora=AGORA)
    return i


def _consulta(corpo):
    t = Transporte({**LOGIN, "/payment-links": Resposta(200, corpo)})
    return PX.ClienteCobrancaParcela("sandbox", t, CAMPOS), t


def test_baixada_no_prazo_volta_a_ser_consultada_e_a_paga_entra_no_caixa_uma_vez(protocolo):
    import cobranca_banco as CBB
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    i = _baixada(db, pid)
    with db.connect() as con:
        assert [c["id"] for c in CB.para_acompanhar(
            con, banco_codigo=CB.PARCELA, ambiente="sandbox", hoje=AGORA.date())] == [i]
        assert CB.para_acompanhar(con, banco_codigo=CB.PARCELA, ambiente="sandbox") == []
    cliente, _t = _consulta(_link_pago())
    assert CBB.atualizar(db, i, cliente=cliente, por="automacao", agora=AGORA) == CB.LANCADA
    assert CBB.atualizar(db, i, cliente=cliente, por="automacao", agora=AGORA) == CB.LANCADA
    with db.connect() as con:
        depositos = banco(con).ler("SELECT id FROM cx_depositos WHERE protocolo_id = %s", (pid,))
        c = CB.cobranca(con, i)
        rastro = CB.eventos(con, i)
    assert len(depositos) == 1 and c["deposito_id"] and c["forma_recebida"] == "BOLETO"
    assert _quitado(db, pid) == 1
    respostas = [e for e in rastro if e["operacao"] == "RESPOSTA_BANCO"]
    assert len(respostas) == 1 and "venda-boleto" in respostas[0]["mensagem"]
    assert "tok-1" not in respostas[0]["mensagem"] and "https" not in respostas[0]["mensagem"]


def test_baixada_no_prazo_com_link_expirado_e_venda_pendente_volta_a_aberta(protocolo):
    import cobranca_banco as CBB
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    i = _baixada(db, pid)
    cliente, _t = _consulta(_link_expirado_pendente())
    assert CBB.atualizar(db, i, cliente=cliente, por="automacao", agora=AGORA) == CB.ABERTA


def test_baixada_fora_do_prazo_nao_e_consultada(protocolo):
    import cobranca_banco as CBB
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    i = _baixada(db, pid, vencimento="2026-11-13", dias=30)
    depois = AGORA + timedelta(days=60)
    with db.connect() as con:
        assert CB.para_acompanhar(con, banco_codigo=CB.PARCELA, ambiente="sandbox",
                                  hoje=depois.date()) == []
    cliente, t = _consulta(_link_pago())
    assert CBB.atualizar(db, i, cliente=cliente, por="automacao", agora=depois) == CB.BAIXADA
    assert t.chamadas == []


def test_baixada_de_outro_banco_ou_da_maquininha_nunca_e_reconsultada():
    base = {"situacao": CB.BAIXADA, "vencimento": "2026-11-13", "dias_apos_vencimento": 30,
            "banco_id": "tok-1", "banco": CB.PARCELA}
    assert CB.baixada_a_reconsultar(base, AGORA.date())
    assert not CB.baixada_a_reconsultar({**base, "banco": CB.INTER}, AGORA.date())
    assert not CB.baixada_a_reconsultar({**base, "banco_id": "pos:venda-1"}, AGORA.date())
    assert not CB.baixada_a_reconsultar({**base, "banco_id": ""}, AGORA.date())
    assert not CB.baixada_a_reconsultar({**base, "situacao": CB.CANCELADA}, AGORA.date())


def test_baixada_paga_em_protocolo_ja_quitado_fica_recebida_sem_entrar_no_caixa(protocolo):
    import cobranca_banco as CBB
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_protocolo_atos SET quitado = 1 WHERE protocolo_id = %s", (pid,))
        banco(con).escrever("UPDATE cx_protocolos SET situacao = 'PAGO' WHERE id = %s", (pid,))
    i = _baixada(db, pid)
    cliente, _t = _consulta(_link_pago())
    assert CBB.atualizar(db, i, cliente=cliente, por="automacao", agora=AGORA) == CB.RECEBIDA
    with db.connect() as con:
        c = CB.cobranca(con, i)
        depositos = banco(con).ler("SELECT id FROM cx_depositos WHERE protocolo_id = %s", (pid,))
        rastro = CB.eventos(con, i)
    assert c["deposito_id"] is None and depositos == []
    assert any(e["operacao"] == "LANCAR_NO_CAIXA" and e["resultado"] == "PENDENTE" for e in rastro)


class _Ctx:
    def __init__(self, db, pasta):
        self.db, self.agora, self.pasta_dados = db, AGORA, pasta
        self.processo = {"pode_agir": True}


def test_a_rodada_sai_quando_so_ha_baixada_no_prazo(protocolo, tmp_path, monkeypatch):
    import cobranca_automacao as AUT
    import cobranca_banco as CBB
    db, pid = protocolo["db"], protocolo["protocolo_id"]
    with db.transaction() as con:
        CB.gravar_configuracao(con, {**CB.PADRAO, "cobranca_ligada": "1", "cobranca_banco": "PARCELA",
                                     "cobranca_ambiente": "sandbox"})
    i = _baixada(db, pid)
    cliente, t = _consulta(_link_pago())
    monkeypatch.setattr(CBB, "cliente_da_casa", lambda cfg, **kw: cliente)
    r = AUT.acompanhar(_Ctx(db, tmp_path))
    assert r["relato"] != "Nada esperando o banco." and t.chamadas
    with db.connect() as con:
        assert CB.cobranca(con, i)["situacao"] == CB.LANCADA
