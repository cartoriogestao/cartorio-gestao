"""A DESPESA REGISTRADA COMO PAGA POR ENGANO SE CANCELA (31/12/2026, pedido do oficial).

A mesma nota lançada duas vezes ficava «paga fora do banco» para sempre e contava no
relatório do mês. Valores e nomes fictícios.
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
import livro_diario as LD  # noqa: E402
from bd_nativo import banco  # noqa: E402

AGORA = datetime(2026, 12, 2, 16, 0, tzinfo=timezone(timedelta(hours=-3)))
HOJE = AGORA.date().isoformat()
DIA = "2026-11-30"
MOTIVO = "Nota lançada duas vezes: é a mesma da outra despesa."
FICHA = "/administrativo/despesas"


@pytest.fixture
def db(cg_casa_logada):
    return cg_casa_logada["db"]


def _paga(db, *, categoria="OUTRAS", pagar=True):
    with db.transaction() as con:
        i = DP.cadastrar(
            con, agora=AGORA, por="mario", origem="MANUAL", chave_origem=None,
            beneficiario_nome="FORNECEDOR EXEMPLO", beneficiario_documento="00000000191",
            valor_centavos=100000, vencimento=DIA, forma=DP.MANUAL, codigo="",
            descricao="Suporte técnico fictício", categoria=categoria,
            documento_especie="Nota Fiscal")
        if pagar:
            DP.registrar_pago_fora(con, i, agora=AGORA, hoje=HOJE, por="mario", papel="ADMIN",
                                   data_pagamento=DIA)
    return i


def _cancelar(db, i, *, papel="ADMIN", motivo=MOTIVO):
    with db.transaction() as con:
        return DP.cancelar_paga_por_engano(con, i, agora=AGORA, por="mario", papel=papel,
                                           motivo=motivo)


def _d(db, i):
    with db.connect() as con:
        return DP.despesa(con, i)


def _ids_do_mes(db):
    with db.connect() as con:
        return ([d["id"] for d in DP.relatorio_do_mes(con, "2026-11")["linhas"]],
                [d["id"] for d in LD.despesas_do_mes(con, "2026-11")])


def test_cancela_sai_do_relatorio_e_anula_so_a_linha_dela(db):
    boa, repetida = _paga(db), _paga(db)
    assert _ids_do_mes(db)[0] == [boa, repetida]
    d = _cancelar(db, repetida)
    assert d["situacao"] == DP.CANCELADA and not d["paga_em"]
    assert d["motivo_cancelamento"] == MOTIVO and d["cancelada_por"] == "mario"
    assert _ids_do_mes(db) == ([boa], [_d(db, boa)["ld_despesa_id"]])
    with db.connect() as con:
        linha = banco(con).um("SELECT * FROM ld_despesas WHERE id = %s", (d["ld_despesa_id"],))
        evento = DP.eventos(con, repetida)[-1]
    assert linha["anulada_em"] and MOTIVO in linha["motivo_anulacao"]
    assert evento["operacao"] == "CANCELAR_PAGA" and "30/11/2026" in evento["mensagem"]


def test_a_linha_ja_anulada_no_livro_nao_impede(db):
    i = _paga(db)
    linha = _d(db, i)["ld_despesa_id"]
    with db.transaction() as con:
        LD.anular_despesa(con, linha, agora="2026-12-01T10:00:00", por="mario",
                          motivo="Anulada antes, pela tela do livro.")
    assert _cancelar(db, i)["situacao"] == DP.CANCELADA
    with db.connect() as con:
        assert banco(con).um("SELECT motivo_anulacao FROM ld_despesas WHERE id = %s",
                             (linha,))["motivo_anulacao"] == "Anulada antes, pela tela do livro."


def test_repasse_de_fundo_sem_linha_no_livro_tambem_se_cancela(db):
    i = _paga(db, categoria="FUNDO_FERJ")
    assert not _d(db, i)["ld_despesa_id"]
    assert _cancelar(db, i)["situacao"] == DP.CANCELADA


@pytest.mark.parametrize("papel, motivo, erro", [
    ("MANAGER", MOTIVO, "Só o oficial"), ("USER", MOTIVO, "Só o oficial"),
    ("ADMIN", "curto", "Diga por que"), ("ADMIN", None, "Diga por que")])
def test_so_o_oficial_e_com_motivo(db, papel, motivo, erro):
    i = _paga(db)
    with pytest.raises(DP.DespesaError, match=erro):
        _cancelar(db, i, papel=papel, motivo=motivo)
    assert _d(db, i)["situacao"] == DP.PAGA_FORA and len(_ids_do_mes(db)[1]) == 1


@pytest.mark.parametrize("mudanca, erro", [
    ("situacao = 'PAGA'", "registrada à mão"), ("situacao = 'CONCILIADA'", "registrada à mão"),
    ("situacao = 'ENVIADA'", "registrada à mão"), ("extrato_id = 'PIX-1'", "débito do extrato"),
    ("categoria = 'REPASSE_APRESENTANTE'", "outro módulo"),
    ("categoria = 'REPASSE_SERVENTIA_CRC'", "outro módulo")])
def test_o_que_o_banco_pagou_ou_outro_modulo_usa_nao_se_cancela(db, mudanca, erro):
    i = _paga(db)
    with db.transaction() as con:
        banco(con).escrever(f"UPDATE dp_despesas SET {mudanca} WHERE id = %s", (i,))
    with pytest.raises(DP.DespesaError, match=erro):
        _cancelar(db, i)
    with db.connect() as con:
        assert len(LD.despesas_do_mes(con, "2026-11")) == 1


def test_nao_se_cancela_duas_vezes(db):
    i = _paga(db)
    _cancelar(db, i)
    with pytest.raises(DP.DespesaError, match="registrada à mão"):
        _cancelar(db, i)


def test_pela_tela(cg_casa_logada, db):
    c, i, aberta = cg_casa_logada["c"], _paga(db), _paga(db, pagar=False)
    assert "cancelar_paga" not in c.get(f"{FICHA}/{aberta}").get_data(as_text=True)
    html = c.get(f"{FICHA}/{i}").get_data(as_text=True)
    assert f"{FICHA}/{i}/cancelar_paga" in html
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post(f"{FICHA}/{i}/cancelar_paga", data={"csrf_token": token, "motivo": MOTIVO},
               follow_redirects=True)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and MOTIVO in pagina and "cancelar_paga" not in pagina
    assert _d(db, i)["situacao"] == DP.CANCELADA
