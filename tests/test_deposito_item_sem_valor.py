"""O item de R$ 0,00 não trava o depósito prévio (T068).

O CASO DO BALCÃO
    No registro com valor declarado, o dinheiro está na faixa (16.3.x) e a
    operadora lança também o título do item («16.3», R$ 0,00), para o selo
    achar o item do código. A cobrança paga virava depósito e não quitava
    nada (nenhum item podia valer zero); o «usar» quitava a faixa e pulava o
    cabeçalho, e o protocolo ficava A_PAGAR.

Dados fictícios; a Parcela não é chamada (a resposta do banco é gravada direto).
"""
import re
from datetime import datetime, timedelta, timezone

import pytest

import caixa_depositos as DEP
import caixa_protocolo as CXP
import cobranca as CB
from bd_nativo import banco

AGORA = datetime(2026, 12, 10, 15, 30, tzinfo=timezone(timedelta(hours=-3)))
CARIMBO = "2026-12-10T15:30:00"
PAGADOR = {"nome": "Cliente Ficticio", "documento": "00000000191", "logradouro": "Rua Um",
           "numero": "1", "bairro": "Centro", "cidade": "Cidade Exemplo", "uf": "MA",
           "cep": "65000000"}
NUMERO = "2026.12.90001"

#: O protocolo do registro: o cabeçalho de R$ 0,00, a faixa e a prenotação.
ITENS = (("16.3", "0,00"), ("16.3.21", "100,00"), ("16.1", "23,45"))
TOTAL = 12345


@pytest.fixture(autouse=True)
def _versao_instalada_antes(cg_casa_logada):
    """O corte das tarefas (a instalação da versão) antes dos dias fictícios."""
    with cg_casa_logada["db"].transaction() as con:
        banco(con).escrever("UPDATE settings SET value = %s WHERE key = %s",
                            ("2026-12-01T00:00:00", CB.CORTE_DAS_TAREFAS))


def _protocolo(bd, itens=ITENS, *, gratuito_no_zero=False):
    p = bd.escrever("""INSERT INTO cx_protocolos (numero, data_abertura, interessado, criado_em)
                       VALUES (%s, '2026-12-10', 'Cliente Ficticio', %s) RETURNING id""",
                    (NUMERO, CARIMBO))[0]["id"]
    ids = {}
    for codigo, valor in itens:
        gratuito = 1 if (gratuito_no_zero and valor == "0,00") else 0
        ids[codigo] = int(bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   valor_total, gratuito)
               VALUES (%s, 'Servico ficticio', %s, %s, %s) RETURNING id""",
            (p, codigo, valor, gratuito))[0]["id"])
    return int(p), ids


def _cobranca_paga(con, pid, valor):
    i = CB.cadastrar(con, agora=AGORA, por="balcao", banco_codigo=CB.PARCELA,
                     ambiente="sandbox", protocolo_id=pid, valor_centavos=valor,
                     vencimento="2026-12-20", pagador=PAGADOR, mensagem="Servico ficticio")
    CB.gravar_resposta(con, i, {"banco_id": f"link-ficticio-{pid}",
                                "situacao": CB.ABERTA}, por="automacao", agora=AGORA)
    banco(con).escrever("""UPDATE cb_cobrancas SET situacao = 'RECEBIDA', valor_recebido = %s,
                               forma_recebida = 'BOLETO', data_pagamento = '2026-12-10'
                            WHERE id = %s""", (valor, i))
    return i


def _itens(db, pid):
    with db.connect() as con:
        return {r["codigo_ato"]: r for r in banco(con).ler(
            "SELECT * FROM cx_protocolo_atos WHERE protocolo_id = %s ORDER BY id", (pid,))}


def _situacao(db, pid):
    with db.connect() as con:
        return banco(con).valor("SELECT situacao FROM cx_protocolos WHERE id = %s", (pid,))


def _usos_do_item(db, item_id):
    with db.connect() as con:
        return banco(con).ler("SELECT * FROM cx_deposito_usos WHERE item_id = %s",
                              (item_id,))


def _usar(cg, did, valor):
    c = cg["c"]
    html = c.get("/caixa/depositos").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/caixa/depositos", follow_redirects=True,
               data={"csrf_token": token, "acao": "usar", "deposito_id": str(did),
                     "valor_usar": valor, "protocolo": NUMERO})
    import html as _html
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", r.get_data(as_text=True))).split())


# ------------------------------------------------- 1. a cobrança paga

def test_cobranca_paga_com_o_cabecalho_de_zero_quita_tudo_e_o_protocolo_fica_pago(
        cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
        i = _cobranca_paga(con, pid, TOTAL)
        feito = CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
        assert feito
    itens = _itens(db, pid)
    assert all(int(r["quitado"]) == 1 for r in itens.values())
    marca = f"DEPÓSITO PRÉVIO {feito['numero']}"
    assert {r["quitado_por"] for r in itens.values()} == {marca}
    assert _situacao(db, pid) == "PAGO"
    # O zero sai sem débito: nenhum uso de R$ 0,00.
    assert _usos_do_item(db, ids["16.3"]) == []
    assert int(_usos_do_item(db, ids["16.3.21"])[0]["valor_centavos"]) == 10000
    with db.connect() as con:
        assert DEP.saldo_do_protocolo(con, pid) == 0
        # O selo do 16.3 acha o cabeçalho pago, pelo código exato.
        assert [r["id"] for r in CXP.itens_para_o_selo(con, pid, "16.3")] == [ids["16.3"]]


def test_pagamento_dividido_com_o_cabecalho_de_zero_tambem_o_quita(cg_casa_logada):
    """F005: R$ 40,00 em dinheiro antes, o resto pela Parcela. A soma fecha, e
    o cabeçalho sai junto — a regra da soma é a de sempre."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
        DEP.criar(con, valor_centavos=4000, depositante="Cliente Ficticio",
                  documento="00000000191", agora=CARIMBO, forma_pagamento="DINHEIRO",
                  protocolo_id=pid)
        i = _cobranca_paga(con, pid, TOTAL - 4000)
        assert CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
    itens = _itens(db, pid)
    assert all(int(r["quitado"]) == 1 for r in itens.values())
    assert itens["16.3"]["quitado_por"].startswith("DEPÓSITO PRÉVIO")
    assert _usos_do_item(db, ids["16.3"]) == []
    assert _situacao(db, pid) == "PAGO"


@pytest.mark.parametrize("valor", [TOTAL - 1, TOTAL + 1])
def test_cobranca_que_nao_fecha_deixa_tudo_aberto_como_antes(cg_casa_logada, valor):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
        i = _cobranca_paga(con, pid, valor)
        feito = CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
        assert feito
    assert all(int(r["quitado"] or 0) == 0 for r in _itens(db, pid).values())
    assert _situacao(db, pid) != "PAGO"
    with db.connect() as con:
        assert DEP.saldo_do_protocolo(con, pid) == valor


def test_item_gratuito_de_zero_segue_a_regra_de_antes(cg_casa_logada):
    """O gratuito não é cabeçalho: a gratuidade tem a sua quitação."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con), gratuito_no_zero=True)
        i = _cobranca_paga(con, pid, TOTAL)
        assert CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
    assert all(int(r["quitado"] or 0) == 0 for r in _itens(db, pid).values())


# ------------------------------------------------- 2. o «usar» da tela

def _deposito(db, pid, valor):
    with db.transaction() as con:
        return DEP.criar(con, valor_centavos=valor, depositante="Cliente Ficticio",
                         documento="00000000191", agora=CARIMBO,
                         forma_pagamento="DINHEIRO", protocolo_id=pid)


def test_usar_com_o_cabecalho_de_zero_quita_junto_e_diz_quantos(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
    d = _deposito(db, pid, TOTAL)
    texto = _usar(cg_casa_logada, d["id"], "123,45")
    assert "1 item(ns) de R$ 0,00 quitado(s) junto" in texto
    assert "continua(m) a pagar" not in texto
    itens = _itens(db, pid)
    assert all(int(r["quitado"]) == 1 for r in itens.values())
    assert itens["16.3"]["quitado_por"] == f"DEPÓSITO PRÉVIO {d['numero']}"
    assert _usos_do_item(db, ids["16.3"]) == []
    assert _situacao(db, pid) == "PAGO"
    with db.connect() as con:
        assert DEP.saldo_do_protocolo(con, pid) == 0


def test_usar_que_nao_cobre_os_itens_com_valor_deixa_o_zero_aberto(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
    d = _deposito(db, pid, TOTAL)
    texto = _usar(cg_casa_logada, d["id"], "100,00")
    assert "quitado(s) junto" not in texto
    itens = _itens(db, pid)
    assert int(itens["16.3.21"]["quitado"]) == 1
    assert int(itens["16.1"]["quitado"] or 0) == 0
    assert int(itens["16.3"]["quitado"] or 0) == 0
    assert _situacao(db, pid) == "A_PAGAR"


def test_quitar_itens_com_o_deposito_devolve_o_zero_no_fim_sem_debito(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
    d = _deposito(db, pid, TOTAL)
    with db.transaction() as con:
        feitos = DEP.quitar_itens_com_o_deposito(
            con, int(d["id"]), DEP.prender_itens_a_pagar(con, pid), TOTAL, agora=CARIMBO)
    assert [(int(f["item"]["id"]), int(f["valor_centavos"]), bool(f.get("sem_valor")))
            for f in feitos] == [(ids["16.3.21"], 10000, False), (ids["16.1"], 2345, False),
                                 (ids["16.3"], 0, True)]


# ------------------------- 3. a baixa «Depósito prévio» com o depósito cheio

def _gaveta(db, operador="Atendente Ficticia"):
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO cx_caixas (data, operador_nome, aberto_em, situacao)
               VALUES ('2026-12-10', %s, %s, 'ABERTO') RETURNING id""",
            (operador, CARIMBO))[0]["id"])


def _baixar(db, item_id, gaveta, forma):
    from caixa_schema import cobrar_item_do_protocolo
    with db.transaction() as con:
        return cobrar_item_do_protocolo(con, item_id, caixa_id=gaveta, agora=CARIMBO,
                                        hoje="2026-12-10", hora="15:30",
                                        forma_pagamento=forma, usuario="Atendente Ficticia")


def test_baixa_com_a_forma_deposito_previo_e_recusada_com_o_deposito_cheio(cg_casa_logada):
    """A receita sairia lançada e o saldo do depósito ficaria inteiro: o mesmo
    dinheiro poderia ser usado de novo ou devolvido. O caminho é o «Usar»."""
    from caixa_schema import CaixaError
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
    d = _deposito(db, pid, TOTAL)
    gaveta = _gaveta(db)
    with pytest.raises(CaixaError, match="«Usar» do depósito"):
        _baixar(db, ids["16.3.21"], gaveta, "DEPOSITO_PREVIO")
    assert int(_itens(db, pid)["16.3.21"]["quitado"] or 0) == 0
    with db.connect() as con:
        assert DEP.saldo_do_protocolo(con, pid) == TOTAL
        assert banco(con).valor("SELECT count(*) FROM cx_lancamentos WHERE protocolo_id = %s "
                                "AND natureza = 'RECEBIMENTO'", (pid,)) == 0
    assert d["numero"]


def test_baixa_deposito_previo_sem_deposito_com_saldo_segue_como_antes(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
    gaveta = _gaveta(db)
    _baixar(db, ids["16.3.21"], gaveta, "DEPOSITO_PREVIO")
    assert int(_itens(db, pid)["16.3.21"]["quitado"]) == 1


def test_outra_forma_com_o_deposito_cheio_segue_como_antes(cg_casa_logada):
    """A trava é só da forma «Depósito prévio»: o cliente que paga em dinheiro
    um item avulso continua podendo, e o depósito fica para o resto."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, ids = _protocolo(banco(con))
    _deposito(db, pid, 10000)
    gaveta = _gaveta(db)
    _baixar(db, ids["16.1"], gaveta, "DINHEIRO")
    assert int(_itens(db, pid)["16.1"]["quitado"]) == 1
