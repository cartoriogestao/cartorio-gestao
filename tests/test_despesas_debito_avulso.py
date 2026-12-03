"""O débito do extrato que o sistema não conhecia — anotado pela conferência, reconhecido pelo oficial.

O caso de 11/2026: um Pix feito no aplicativo do banco, para outra conta do titular, voltou
como «débito sem despesa» em toda rodada da conferência, e o aviso só sumiria quando o
débito saísse da janela de dez dias, sem registro do que era. Valores e nomes fictícios.
"""
from __future__ import annotations

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import despesas as DP  # noqa: E402
import despesas_extrato as DX  # noqa: E402
import despesas_inter as INTER  # noqa: E402
from bd_nativo import banco  # noqa: E402

AGORA = datetime(2026, 12, 2, 16, 0, tzinfo=timezone(timedelta(hours=-3)))
HOJE = AGORA.date().isoformat()
DIA = "2026-11-30"
PAGINA = "/administrativo/despesas/extrato"
ROTA = "/administrativo/despesas/extrato/reconhecer"


class Banco:
    ambiente = "sandbox"

    def __init__(self, transacoes=()):
        self.transacoes = list(transacoes)

    def extrato(self, inicio, fim):
        return [t for t in self.transacoes if inicio <= t["dataTransacao"] <= fim]


def _pix(ident="PIX-AVULSO-1", *, valor="1234.56", dia=DIA):
    return {"idTransacao": ident, "dataTransacao": dia, "tipoTransacao": "PIX",
            "titulo": "Pix enviado", "descricao": "Fulano Exemplo", "valor": valor,
            "detalhes": {"endToEndId": "E000000002026113000000000000000"}}


def _conciliar(db, *transacoes):
    return INTER.conciliar(db, cliente=Banco(transacoes), por="automação", agora=AGORA)


def _reconhecer(db, ident="PIX-AVULSO-1", **campos):
    campos = {"classe": DX.TRANSFERENCIA_TITULAR, "por": "mario", "papel": "ADMIN", **campos}
    with db.transaction() as con:
        return DX.reconhecer(con, ident, ambiente="sandbox", agora=AGORA, hoje=HOJE, **campos)


def _despesa(db, *, valor=123456, natureza_categoria="OUTRAS"):
    with db.transaction() as con:
        return DP.cadastrar(
            con, agora=AGORA, por="mario", origem="MANUAL", chave_origem=None,
            beneficiario_nome="FORNECEDOR EXEMPLO", beneficiario_documento="00000000191",
            valor_centavos=valor, vencimento=DIA, forma=DP.MANUAL, codigo="",
            descricao="Material de escritório fictício", categoria=natureza_categoria,
            documento_especie="Recibo")


def _livro(db):
    with db.connect() as con:
        return banco(con).ler("SELECT data, valor FROM ld_despesas ORDER BY id")


def _pendentes(db):
    with db.connect() as con:
        return DX.pendentes(con, "sandbox")


@pytest.fixture
def db(cg_casa_logada):
    return cg_casa_logada["db"]


# ------------------------------------------------------- a conferência só anota

def test_o_debito_sem_despesa_fica_anotado_sem_classe(db):
    r = _conciliar(db, _pix())
    assert [(s["id"], s["valor"]) for s in r["sem_despesa"]] == [("PIX-AVULSO-1", 123456)]
    [p] = _pendentes(db)
    assert (p["extrato_id"], p["data"], p["valor"], p["classe"]) == ("PIX-AVULSO-1", DIA, 123456, None)
    _conciliar(db, _pix())
    assert len(_pendentes(db)) == 1, "a segunda rodada não anota de novo"


def test_o_robo_nao_reconhece(db):
    _conciliar(db, _pix())
    with pytest.raises(DP.DespesaError, match="robô"):
        _reconhecer(db, por="automação")
    with pytest.raises(DP.DespesaError, match="ADMIN"):
        _reconhecer(db, papel="MANAGER")
    assert len(_pendentes(db)) == 1


# ------------------------------------------------------- o oficial reconhece

def test_a_transferencia_ao_titular_sai_do_aviso_e_fica_fora_do_livro(db):
    _conciliar(db, _pix())
    linha = _reconhecer(db, motivo="retirada para a conta pessoal")
    assert linha["classe"] == DX.TRANSFERENCIA_TITULAR and linha["reconhecido_por"] == "mario"
    r = _conciliar(db, _pix())
    assert r["sem_despesa"] == [] and _pendentes(db) == [] and _livro(db) == []


def test_o_reconhecido_nao_esconde_outro_debito(db):
    _conciliar(db, _pix())
    _reconhecer(db)
    r = _conciliar(db, _pix(), _pix("PIX-AVULSO-2", valor="10.00"))
    assert [s["id"] for s in r["sem_despesa"]] == ["PIX-AVULSO-2"]


def test_outra_pede_o_motivo(db):
    _conciliar(db, _pix())
    with pytest.raises(DP.DespesaError, match="Diga o que foi"):
        _reconhecer(db, classe=DX.OUTRA, motivo="curto")
    assert _reconhecer(db, classe=DX.OUTRA, motivo="tarifa avulsa do banco")["motivo"]


def test_nao_se_reconhece_duas_vezes_nem_o_que_nao_foi_anotado(db):
    _conciliar(db, _pix())
    _reconhecer(db)
    with pytest.raises(DP.DespesaError, match="já foi reconhecido"):
        _reconhecer(db, classe=DX.OUTRA, motivo="mudei de ideia agora")
    with pytest.raises(DP.DespesaError, match="não está entre"):
        _reconhecer(db, "NAO-EXISTE")


# ------------------------------------------------- a despesa, pelo caminho de sempre

def test_a_despesa_aberta_vira_paga_fora_e_vai_ao_livro_no_dia_do_debito(db):
    i = _despesa(db)
    _conciliar(db, _pix())
    linha = _reconhecer(db, classe=DX.DESPESA, despesa_id=i)
    assert linha["despesa_id"] == i
    with db.connect() as con:
        d = DP.despesa(con, i)
        eventos = [e["operacao"] for e in DP.eventos(con, i)]
    assert (d["situacao"], d["paga_em"], d["extrato_id"]) == (DP.PAGA_FORA, DIA, "PIX-AVULSO-1")
    assert "PAGO_FORA" in eventos
    assert _livro(db) == [{"data": DIA, "valor": 123456}]
    assert _conciliar(db, _pix())["sem_despesa"] == []


def test_a_despesa_ja_paga_fora_so_ganha_o_debito(db):
    i = _despesa(db)
    with db.transaction() as con:
        DP.registrar_pago_fora(con, i, agora=AGORA, hoje=HOJE, por="mario", papel="ADMIN",
                               data_pagamento=DIA)
    _conciliar(db, _pix())
    _reconhecer(db, classe=DX.DESPESA, despesa_id=i)
    with db.connect() as con:
        assert DP.despesa(con, i)["extrato_id"] == "PIX-AVULSO-1"
        assert "DEBITO_DO_EXTRATO" in [e["operacao"] for e in DP.eventos(con, i)]
    assert len(_livro(db)) == 1, "o livro já tinha a despesa: não lança de novo"


def test_valor_diferente_nao_liga(db):
    i = _despesa(db, valor=99999)
    _conciliar(db, _pix())
    with pytest.raises(DP.DespesaError, match="mesmo valor"):
        _reconhecer(db, classe=DX.DESPESA, despesa_id=i)
    with pytest.raises(DP.DespesaError, match="Escolha a despesa"):
        _reconhecer(db, classe=DX.DESPESA)
    assert len(_pendentes(db)) == 1 and _livro(db) == []


def test_o_mesmo_debito_nao_paga_duas_despesas(db):
    a, b = _despesa(db), _despesa(db)
    with db.transaction() as con:
        DP.registrar_pago_fora(con, a, agora=AGORA, hoje=HOJE, por="mario", papel="ADMIN",
                               data_pagamento=DIA, extrato_id="PIX-AVULSO-1")
        with pytest.raises(DP.DespesaError, match="já está na despesa"):
            DP.registrar_pago_fora(con, b, agora=AGORA, hoje=HOJE, por="mario", papel="ADMIN",
                                   data_pagamento=DIA, extrato_id="PIX-AVULSO-1")


# ------------------------------------------------------------------- a tela

def test_a_tela_mostra_o_pendente_e_o_reconhecimento_fica_na_auditoria(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    _conciliar(db, _pix())
    assert "Débitos do extrato sem despesa (1)" in c.get("/administrativo/despesas").get_data(as_text=True)
    html = c.get(PAGINA).get_data(as_text=True)
    assert "1.234,56" in html and "PIX-AVULSO-1" in html
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post(ROTA, data={"csrf_token": token, "extrato_id": "PIX-AVULSO-1",
                           "classe": DX.TRANSFERENCIA_TITULAR, "motivo": "retirada"},
               follow_redirects=True)
    assert "reconhecido" in r.get_data(as_text=True)
    assert _pendentes(db) == []
    acoes = [l["action"] for l in db.list_logs(20)]
    assert "DESPESA_DEBITO_RECONHECIDO" in acoes
