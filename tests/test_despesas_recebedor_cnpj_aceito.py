"""A GUIA DO FUNDO NÃO TRAVA TODA SEMANA PELO NOME DA CHAVE PIX (04/12/2026, G017/T050).

A guia do Portal do Selo grava o cedente do PDF do TJMA; o Inter devolve o nome da chave Pix
do CNPJ, e os dois nunca batem. O recebedor passa como conferido só quando o CNPJ do banco,
inteiro e sem máscara, é o do cadastro E o mesmo nome do banco já foi aceito pelo oficial
para esse CNPJ em outra despesa. Não se presume razão social (oficial, 31/10). Tudo aqui é
fictício.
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

AGORA = datetime(2026, 12, 7, 12, 0, tzinfo=timezone(timedelta(hours=-3)))
DIA = "2026-12-07"
CNPJ = "00000010000127"            # fictícios, com dígito válido
OUTRO_CNPJ = "00000020000162"
CPF = "00000000191"
NOME_DA_GUIA = "Fundo Ficticio de Exemplo do Judiciario - FERJ"
NOME_DO_BANCO = "BANCO FICTICIO Fundo Exemplo"
ARRECADACAO = "82670000000653301602023123106000000002830894"      # exemplo do sandbox, R$ 65,33


class Banco:
    ambiente = "sandbox"

    def __init__(self):
        self.transacoes = []

    def pagou(self, i, *, nome=NOME_DO_BANCO, documento=CNPJ):
        with self._db.connect() as con:
            d = DP.despesa(con, i)
        self.transacoes.append({
            "idTransacao": f"T{i}", "valor": f"{int(d['valor']) / 100:.2f}", "dataTransacao": DIA,
            "detalhes": {"codigoSolicitacao": d["banco_codigo"], "endToEndId": f"E{i}",
                         "nomeRecebedor": nome, "cpfCnpjRecebedor": documento}})

    def extrato(self, inicio, fim):
        return list(self.transacoes)


@pytest.fixture
def db(cg_casa_logada):
    return cg_casa_logada["db"]


@pytest.fixture
def inter(db):
    b = Banco()
    b._db = db
    return b


def _guia(db, n, *, origem=DP.ORIGEM_PORTAL_SELO, documento=CNPJ):
    """A guia já paga pelo Pix do QR code e à espera da conferência do extrato."""
    with db.transaction() as con:
        i = DP.cadastrar(
            con, agora=AGORA, por="automação", origem=origem,
            chave_origem=f"FERJ:{n}" if origem == DP.ORIGEM_PORTAL_SELO else None,
            beneficiario_nome=NOME_DA_GUIA, beneficiario_documento=documento,
            valor_centavos=10000 + n, vencimento=DIA, forma=DP.MANUAL, codigo="",
            descricao=f"Guia fictícia do FERJ, semana {n}", categoria="FUNDO_FERJ",
            documento_especie="Guia")
        banco(con).escrever(
            "UPDATE dp_despesas SET forma = %s, situacao = %s, banco_codigo = %s, ambiente = %s, "
            "enviada_em = %s WHERE id = %s",
            (DP.PIX_COPIA_E_COLA, DP.ENVIADA, f"sol-{n}", "sandbox", f"{DIA}T09:00:00", i))
    return i


def _conciliar(db, cliente):
    return INTER.conciliar(db, cliente=cliente, por="automação", agora=AGORA)["conciliadas"]


def _aceitar(db, i, *, papel="ADMIN", por="mario"):
    with db.transaction() as con:
        DP.aceitar_recebedor(con, i, agora=AGORA, por=por, papel=papel,
                             motivo="Conferi no banco: a chave Pix é do fundo da guia.")


def _d(db, i):
    with db.connect() as con:
        return DP.despesa(con, i)


def _recebedor(db, i):
    with db.connect() as con:
        return [(e["resultado"], e["mensagem"]) for e in DP.eventos(con, i)
                if e["operacao"] == "RECEBEDOR"]


def _travada(db, i):
    d = _d(db, i)
    return d["situacao"] == DP.PAGA and bool(d["recebedor_divergente"]) and not d["recebedor_aceito_em"]


def _aceite_anterior(db, inter, *, documento=CNPJ, nome=NOME_DO_BANCO):
    """A primeira guia trava, o oficial aceita, e ela concilia: o caso de 30/11."""
    a = _guia(db, 1, documento=documento)
    inter.pagou(a, nome=nome, documento=documento)
    assert _conciliar(db, inter) == [] and _travada(db, a)
    _aceitar(db, a)
    assert _conciliar(db, inter) == [a]
    return a


# ------------------------------------------------------------- trava

def test_a_primeira_vez_trava_como_hoje(db, inter):
    a = _guia(db, 1)
    inter.pagou(a)
    assert _conciliar(db, inter) == []
    assert _travada(db, a)
    assert [r for r, _ in _recebedor(db, a)] == ["não confere"]


def test_cnpj_diferente_trava_mesmo_com_o_nome_aceito(db, inter):
    _aceite_anterior(db, inter)
    b = _guia(db, 2, documento=OUTRO_CNPJ)
    inter.pagou(b, documento=OUTRO_CNPJ)
    assert b not in _conciliar(db, inter)
    assert _travada(db, b) and "conferido" not in [r for r, _ in _recebedor(db, b)]


def test_o_banco_diz_outro_cnpj_que_o_do_cadastro_trava(db, inter):
    _aceite_anterior(db, inter)
    b = _guia(db, 2)
    inter.pagou(b, documento=OUTRO_CNPJ)
    assert b not in _conciliar(db, inter) and _travada(db, b)


def test_outro_nome_do_banco_trava(db, inter):
    _aceite_anterior(db, inter)
    b = _guia(db, 2)
    inter.pagou(b, nome="OUTRO BANCO FICTICIO Recebedor")
    assert b not in _conciliar(db, inter)
    assert _travada(db, b) and [r for r, _ in _recebedor(db, b)] == ["não confere"]


def test_cpf_mascarado_trava_mesmo_com_o_nome_aceito(db, inter):
    _aceite_anterior(db, inter, documento=CPF, nome=NOME_DO_BANCO)
    b = _guia(db, 2, documento=CPF)
    inter.pagou(b, documento="***.000.001-**")
    assert b not in _conciliar(db, inter) and _travada(db, b)


def test_cnpj_mascarado_pelo_banco_trava(db, inter):
    _aceite_anterior(db, inter)
    b = _guia(db, 2)
    inter.pagou(b, documento="00.000.***/0001-27")
    assert b not in _conciliar(db, inter) and _travada(db, b)


def test_quem_nao_e_oficial_nao_aceita_e_a_proxima_guia_trava(db, inter):
    a = _guia(db, 1)
    inter.pagou(a)
    assert _conciliar(db, inter) == []
    for papel in ("MANAGER", "ESCREVENTE", ""):
        with pytest.raises(DP.DespesaError, match="Só o oficial"):
            _aceitar(db, a, papel=papel, por="carla")
    assert _travada(db, a) and [r for r, _ in _recebedor(db, a)] == ["não confere"]
    b = _guia(db, 2)
    inter.pagou(b)
    assert _conciliar(db, inter) == []
    assert _travada(db, b)


def test_a_duvida_que_nao_foi_aceita_nao_vale_como_aceite(db, inter):
    a = _guia(db, 1)
    inter.pagou(a)
    _conciliar(db, inter)                   # trava, e o oficial ainda não disse nada
    b = _guia(db, 2)
    inter.pagou(b)
    assert _conciliar(db, inter) == [] and _travada(db, a) and _travada(db, b)


# ------------------------------------------------------------- passa

def test_com_o_aceite_do_oficial_passa_e_grava_o_evento(db, inter):
    a = _aceite_anterior(db, inter)
    b = _guia(db, 2)
    inter.pagou(b, nome="Banco Fictício FUNDO exemplo")      # só caixa e acento mudam
    assert _conciliar(db, inter) == [b]
    d = _d(db, b)
    assert d["situacao"] == DP.CONCILIADA and d["recebedor_divergente"] == ""
    assert _recebedor(db, b) == [
        ("conferido", f"CNPJ igual e nome já aceito pelo oficial em 07/12 (despesa {a})")]
    with db.connect() as con:
        assert DP.recebedor_em_duvida(con) == []


def test_o_evento_conferido_nao_se_repete(db, inter):
    _aceite_anterior(db, inter)
    b = _guia(db, 2)
    with db.transaction() as con:
        bd = banco(con)
        for _ in range(3):
            assert INTER._anotar_recebedor(bd, DP._prender(bd, b), NOME_DO_BANCO,
                                           "00.000.010/0001-27", por="automação",
                                           quando=AGORA) is False
    assert [r for r, _ in _recebedor(db, b)] == ["conferido"]


# ------------------------------------------------------------- fora das guias

def test_o_pix_fora_das_guias_continua_travando(db, inter):
    _aceite_anterior(db, inter)
    b = _guia(db, 2, origem="MANUAL")
    inter.pagou(b)
    assert b not in _conciliar(db, inter)
    assert _travada(db, b) and [r for r, _ in _recebedor(db, b)] == ["não confere"]


def test_o_boleto_fora_das_guias_nao_muda(db, inter):
    _aceite_anterior(db, inter)
    with db.transaction() as con:
        i = DP.cadastrar(
            con, agora=AGORA, por="beatriz", origem="MANUAL", chave_origem=None,
            beneficiario_nome="RECEITA FICTICIA", beneficiario_documento=CNPJ,
            valor_centavos=6533, vencimento="2026-12-10", forma=DP.ARRECADACAO,
            codigo=ARRECADACAO, descricao="DARF fictício de teste", categoria="ENCARGOS",
            documento_especie="DARF", documento_numero="n1")
        banco(con).escrever(
            "UPDATE dp_despesas SET situacao = %s, banco_status = %s, ambiente = %s, "
            "enviada_em = %s, data_pagamento = %s WHERE id = %s",
            (DP.PAGA, "REALIZADO", "sandbox", f"{DIA}T09:00:00", DIA, i))
    inter.transacoes.append({"idTransacao": "D1", "dataTransacao": DIA, "valor": "65.33",
                             "tipoTransacao": "OUTROS", "titulo": "Darf Numerado",
                             "detalhes": {"codBarras": ARRECADACAO,
                                          "nomeRecebedor": NOME_DO_BANCO,
                                          "cpfCnpjRecebedor": CNPJ}})
    assert _conciliar(db, inter) == [i]
    assert _recebedor(db, i) == [] and _d(db, i)["situacao"] == DP.CONCILIADA


# ------------------------------------------------------------- o CNPJ nos quatro lados
# (revisão do #705): o cadastro e o banco desta guia, e o cadastro e o banco da aceita.

def _aceite_com_cnpj_trocado(db, inter):
    """A guia 1 é de CNPJ, mas o banco diz OUTRO_CNPJ; o oficial aceita assim mesmo."""
    a = _guia(db, 1)
    inter.pagou(a, documento=OUTRO_CNPJ)
    assert _conciliar(db, inter) == [] and _travada(db, a)
    _aceitar(db, a)
    assert _conciliar(db, inter) == [a]
    return a


def test_o_banco_diz_o_cnpj_de_outro_fundo_com_nome_ja_aceito_trava(db, inter):
    """Cadastro CNPJ; o banco diz OUTRO_CNPJ, cujo nome já foi aceito noutra guia de OUTRO_CNPJ."""
    _aceite_anterior(db, inter, documento=OUTRO_CNPJ)
    b = _guia(db, 2)
    inter.pagou(b, documento=OUTRO_CNPJ)
    assert b not in _conciliar(db, inter) and _travada(db, b)


def test_aceite_de_cadastro_com_outro_cnpj_nao_vale(db, inter):
    """O aceite da guia de cadastro CNPJ paga a OUTRO_CNPJ não serve à guia de OUTRO_CNPJ."""
    _aceite_com_cnpj_trocado(db, inter)
    b = _guia(db, 2, documento=OUTRO_CNPJ)
    inter.pagou(b, documento=OUTRO_CNPJ)
    assert b not in _conciliar(db, inter) and _travada(db, b)


def test_aceite_pago_a_outro_cnpj_nao_vale_para_o_mesmo_cadastro(db, inter):
    """O aceite da guia de CNPJ paga a OUTRO_CNPJ não serve à guia de CNPJ paga a CNPJ."""
    _aceite_com_cnpj_trocado(db, inter)
    b = _guia(db, 2)
    inter.pagou(b)
    assert b not in _conciliar(db, inter) and _travada(db, b)
