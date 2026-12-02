"""A conferência do extrato: a despesa liberada tarde e o DARF que chega sem código de barras.

Os dois casos reais de 11/2026 (competência 10/2026): o FGTS pago em 19/11, com o recebedor
aceito em 30/11, fora da janela fixa de dez dias; e o DCTFWeb, que o extrato do Inter trouxe
como «Darf Numerado», sem código. Os dois ficavam fora do Livro Diário.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import despesas as DP  # noqa: E402
import despesas_inter as INTER  # noqa: E402
from bd_nativo import banco  # noqa: E402

AGORA = datetime(2026, 11, 30, 21, 23, tzinfo=timezone(timedelta(hours=-3)))
PAGO_EM = "2026-11-19"
ARRECADACAO = "82670000000653301602023123106000000002830894"      # exemplo do sandbox, R$ 65,33
OUTRA = "81670000001283647972020063000000000294909999"            # exemplo do sandbox, R$ 128,36


class Banco:
    ambiente = "sandbox"

    def __init__(self, transacoes=()):
        self.transacoes, self.pedidos = list(transacoes), []

    def extrato(self, inicio, fim):
        self.pedidos.append((inicio, fim))
        return [t for t in self.transacoes if inicio <= t["dataTransacao"] <= fim]


def _darf(ident="D1", *, valor="65.33", dia=PAGO_EM, detalhes=None):
    return {"idTransacao": ident, "dataTransacao": dia, "tipoTransacao": "OUTROS",
            "titulo": "Darf Numerado", "descricao": "Darf Numerado", "valor": valor,
            "detalhes": detalhes or {}}


def _despesa(db, *, codigo=ARRECADACAO, valor=6533, descricao="DARF DCTFWeb fictício", **campos):
    with db.transaction() as con:
        i = DP.cadastrar(
            con, agora=AGORA, por="beatriz", origem="MANUAL", chave_origem=None, beneficiario_nome="RECEITA FICTICIA",
            beneficiario_documento="00000010000127", valor_centavos=valor,
            vencimento="2026-12-10", forma=DP.ARRECADACAO, codigo=codigo, descricao=descricao,
            categoria="ENCARGOS", documento_especie="DARF", documento_numero=f"n{codigo[:12]}")
        estado = {"situacao": DP.PAGA, "banco_status": "REALIZADO", "ambiente": "sandbox",
                  "enviada_em": "2026-11-16T18:39:36", "data_pagamento": PAGO_EM, **campos}
        banco(con).escrever(
            "UPDATE dp_despesas SET " + ", ".join(f"{c} = %s" for c in estado) + " WHERE id = %s",
            (*estado.values(), i))
    return i


def _livro(db):
    with db.connect() as con:
        return banco(con).ler("SELECT data, valor FROM ld_despesas ORDER BY id")


def _conciliar(db, cliente):
    return INTER.conciliar(db, cliente=cliente, por="automação", agora=AGORA)


@pytest.fixture
def db(cg_casa_logada):
    return cg_casa_logada["db"]


# ------------------------------------------------------------- a janela

def test_o_pagamento_de_onze_dias_atras_ainda_e_conferido(db):
    i = _despesa(db)
    r = _conciliar(db, Banco([_darf(detalhes={"codBarras": ARRECADACAO})]))
    assert r["conciliadas"] == [i] and _livro(db) == [{"data": PAGO_EM, "valor": 6533}]


def test_sem_despesa_aberta_a_janela_continua_a_de_dez_dias(db):
    cliente = Banco()
    _conciliar(db, cliente)
    assert cliente.pedidos == [("2026-11-20", "2026-11-30")]


def test_a_janela_comeca_na_despesa_aberta_e_nao_passa_do_limite_do_banco(db):
    cliente = Banco()
    i = _despesa(db)
    _conciliar(db, cliente)
    with db.transaction() as con:
        banco(con).escrever("UPDATE dp_despesas SET enviada_em = %s WHERE id = %s",
                            ("2026-01-05T10:00:00", i))
    _conciliar(db, cliente)
    limite = (AGORA.date() - timedelta(days=INTER.MAXIMO_DE_EXTRATO)).isoformat()
    assert [p[0] for p in cliente.pedidos] == ["2026-11-15", limite]


def test_a_despesa_de_outro_ambiente_nao_estica_a_janela(db):
    _despesa(db, ambiente="producao")
    cliente = Banco()
    _conciliar(db, cliente)
    assert cliente.pedidos == [("2026-11-20", "2026-11-30")]


def test_o_aviso_de_debito_sem_despesa_continua_so_dos_dez_dias(db):
    _despesa(db)      # aberta: estica a leitura até 15/11
    velho = {"idTransacao": "V", "dataTransacao": "2026-11-17", "valor": "9.99", "detalhes": {}}
    novo = {"idTransacao": "N", "dataTransacao": "2026-11-28", "valor": "8.88", "detalhes": {}}
    assert [s["valor"] for s in _conciliar(db, Banco([velho, novo]))["sem_despesa"]] == [888]


# ------------------------------------------------------------- o DARF

def test_o_darf_sem_codigo_e_conferido_por_valor_dia_e_a_palavra_do_banco(db):
    i = _despesa(db)
    r = _conciliar(db, Banco([_darf()]))
    assert r["conciliadas"] == [i] and r["sem_despesa"] == []
    assert _livro(db) == [{"data": PAGO_EM, "valor": 6533}]
    assert _conciliar(db, Banco([_darf()]))["conciliadas"] == []     # não lança de novo
    assert len(_livro(db)) == 1


@pytest.mark.parametrize("campos", [
    {"data_pagamento": "2026-11-18"}, {"data_pagamento": None},
    {"situacao": DP.ENVIADA, "banco_status": "AGENDADO"}, {"banco_status": "APROVADO"},
    {"ambiente": "producao"}, {"descricao": "Conta de água", "documento_especie": "Fatura"},
])
def test_o_darf_sem_codigo_que_nao_bate_em_tudo_fica_para_o_oficial(db, campos):
    _despesa(db, **campos)
    assert _conciliar(db, Banco([_darf()]))["conciliadas"] == [] and _livro(db) == []


def test_o_valor_diferente_nao_casa(db):
    _despesa(db)
    assert _conciliar(db, Banco([_darf(valor="65.34")]))["conciliadas"] == []


def test_o_codigo_de_barras_de_outra_guia_nao_casa_pelo_valor(db):
    _despesa(db)
    assert _conciliar(db, Banco([_darf(detalhes={"codBarras": OUTRA})]))["conciliadas"] == []


def test_o_debito_que_nao_e_darf_nao_casa_pelo_valor(db):
    _despesa(db)
    t = {**_darf(), "titulo": "Pagamento", "descricao": "Pagamento de convênio"}
    assert _conciliar(db, Banco([t]))["conciliadas"] == []


def test_dois_debitos_ou_duas_despesas_iguais_no_dia_ficam_para_o_oficial(db):
    i = _despesa(db)
    assert _conciliar(db, Banco([_darf("D1"), _darf("D2")]))["conciliadas"] == []
    with db.transaction() as con:
        banco(con).escrever(
            "INSERT INTO dp_despesas (" + (cols := ", ".join(
                c for c in DP.despesa(con, i) if c not in ("id", "chave_origem")))
            + f") SELECT {cols} FROM dp_despesas WHERE id = %s", (i,))
    assert _conciliar(db, Banco([_darf()]))["conciliadas"] == [] and _livro(db) == []


def test_a_guia_ja_registrada_a_mao_no_mesmo_dia_impede_o_palpite(db):
    _despesa(db)
    _despesa(db, codigo=ARRECADACAO, situacao=DP.PAGA_FORA, paga_em=PAGO_EM)
    assert _conciliar(db, Banco([_darf()]))["conciliadas"] == [] and _livro(db) == []
