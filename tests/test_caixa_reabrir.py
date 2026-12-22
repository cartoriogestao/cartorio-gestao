"""«Abrir caixa» depois do caixa de hoje fechado — T079 (15/12/2026).

O CASO
    Um caixa por pessoa por dia (`UNIQUE(data, operador_nome)` em
    `cx_caixas`). A operadora abriu o caixa com R$ 3,00 e, um minuto depois,
    um Enter sem querer o fechou — sem lançamento e sem conferência. Dali em
    diante, cada «abrir» fazia `INSERT ... ON CONFLICT DO NOTHING`, não gravava
    nada, escrevia CAIXA_ABERTO na auditoria e dizia «Caixa aberto.». O
    protocolo recusava o pagamento: «Você não tem caixa aberto».

O QUE A ROTA FAZ AGORA
    - Fechado SEM lançamento e SEM conferência: reabre a mesma linha, com o
      saldo inicial novo, e o fechamento anterior vai para a auditoria
      (CAIXA_REABERTO).
    - Com lançamento ou conferido: não reabre, e a tela diz que nada foi
      aberto e que o ADMIN resolve.
    - Em nenhum caso «Caixa aberto.» sem caixa aberto.

As pessoas e os valores são fictícios.
"""
from __future__ import annotations

import html as _html
import json
import re
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from bd_nativo import banco  # noqa: E402

#: O operador é o ADMIN que `cg_casa_logada` cria (nome fictício).
OPERADOR = "MARIO EXEMPLO DOS SANTOS"


# ------------------------------------------------------------- ferramentas

def _token(c, rota: str) -> str:
    html = c.get(rota).get_data(as_text=True)
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, f"a tela {rota} não trouxe csrf_token"
    return achado.group(1)


def _post(c, dados: dict) -> str:
    r = c.post("/caixa", data={"csrf_token": _token(c, "/caixa"), **dados},
               follow_redirects=True)
    assert r.status_code == 200
    return _html.unescape(r.get_data(as_text=True))


def _abrir(c, saldo: str = "3,00") -> str:
    return _post(c, {"acao": "abrir", "saldo_inicial": saldo})


def _fechar(c, contado: str = "3,00") -> str:
    return _post(c, {"acao": "fechar", "valor_contado": contado,
                     "justificativa": "Fechado sem querer"})


def _lancar(c, valor: str = "50,00") -> str:
    return _post(c, {"acao": "lancar", "natureza": "RECEBIMENTO", "valor": valor,
                     "forma_pagamento": "DINHEIRO", "descricao": "ENSAIO"})


def _caixas_de_hoje(db) -> list[dict]:
    with db.connect() as con:
        return banco(con).ler(
            "SELECT * FROM cx_caixas WHERE data=%s AND operador_nome=%s",
            (date.today().isoformat(), OPERADOR))


def _auditoria(db, acao: str) -> list[dict]:
    with db.connect() as con:
        linhas = banco(con).ler(
            "SELECT entity_id, details FROM audit_logs WHERE action=%s ORDER BY id",
            (acao,))
    for linha in linhas:
        if isinstance(linha["details"], str):
            linha["details"] = json.loads(linha["details"])
    return linhas


# ------------------------------------------------------------------ testes

def test_caixa_fechado_sem_lancamento_e_sem_conferencia_reabre(cg_casa_logada):
    """O Enter que fechou o caixa vazio: o «abrir» seguinte reabre a mesma
    linha, com o saldo novo, e o próximo fechamento conta do zero."""
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    _abrir(c, "3,00")
    _fechar(c, "3,00")
    [fechado] = _caixas_de_hoje(db)
    assert fechado["situacao"] == "FECHADO"

    tela = _abrir(c, "5,00")

    assert "Caixa aberto." not in tela
    assert "Caixa de hoje reaberto" in tela
    [caixa] = _caixas_de_hoje(db)
    assert caixa["id"] == fechado["id"], "um caixa por pessoa por dia"
    assert caixa["situacao"] == "ABERTO"
    assert caixa["saldo_inicial"] == "5,00"
    for coluna in ("fechado_em", "fechado_por", "valor_esperado",
                   "valor_contado", "diferenca", "justificativa"):
        assert caixa[coluna] is None, coluna

    # o fechamento anterior fica só na auditoria
    [reaberto] = _auditoria(db, "CAIXA_REABERTO")
    assert reaberto["entity_id"] == caixa["id"]
    d = reaberto["details"]
    assert d["fechado_em"] == fechado["fechado_em"]
    assert d["esperado"] == "3,00" and d["contado"] == "3,00"
    assert d["justificativa"] == "Fechado sem querer"
    assert d["saldo_inicial_anterior"] == "3,00"
    assert d["saldo_inicial"] == "5,00"
    assert len(_auditoria(db, "CAIXA_ABERTO")) == 1

    # reaberto, ele lança e fecha de novo com o esperado recalculado
    _lancar(c, "10,00")
    _fechar(c, "15,00")
    [refechado] = _caixas_de_hoje(db)
    assert refechado["situacao"] == "FECHADO"
    assert refechado["valor_esperado"] == "15,00"
    assert refechado["diferenca"] == "0,00"


def test_caixa_fechado_com_lancamento_nao_reabre(cg_casa_logada):
    """Com dinheiro lançado, reabrir mexeria em caixa contado: recusa, e diz
    que nada foi aberto e que é o ADMIN quem resolve."""
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    _abrir(c, "3,00")
    _lancar(c, "50,00")
    _fechar(c, "53,00")
    [antes] = _caixas_de_hoje(db)

    tela = _abrir(c, "5,00")

    assert "Caixa aberto." not in tela
    assert "Nenhum caixa foi aberto" in tela
    assert "com movimento (1 lançamento(s))" in tela
    assert "ADMIN" in tela
    [depois] = _caixas_de_hoje(db)
    assert depois == antes, "o caixa fechado com movimento não muda"
    assert len(_auditoria(db, "CAIXA_ABERTO")) == 1
    assert not _auditoria(db, "CAIXA_REABERTO")


def test_caixa_fechado_e_conferido_nao_reabre(cg_casa_logada):
    """Conferido, mesmo sem lançamento, o caixa não se reabre pela tela."""
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    _abrir(c, "3,00")
    _fechar(c, "3,00")
    [fechado] = _caixas_de_hoje(db)
    with db.transaction() as con:
        banco(con).escrever(
            "UPDATE cx_caixas SET conferido_por=%s, conferido_em=%s WHERE id=%s",
            (fechado["fechado_por"], f"{date.today().isoformat()}T18:00:00",
             fechado["id"]))
    [antes] = _caixas_de_hoje(db)

    tela = _abrir(c, "5,00")

    assert "Caixa aberto." not in tela
    assert "Nenhum caixa foi aberto" in tela
    assert "conferido" in tela
    assert "ADMIN" in tela
    [depois] = _caixas_de_hoje(db)
    assert depois == antes
    assert depois["situacao"] == "FECHADO"
    assert not _auditoria(db, "CAIXA_REABERTO")


def test_abrir_que_nao_abre_nada_nao_diz_caixa_aberto(cg_casa_logada):
    """As seis tentativas do caso real: nenhuma diz «Caixa aberto.», nenhuma
    escreve CAIXA_ABERTO, e não aparece caixa aberto."""
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    _abrir(c, "3,00")
    _lancar(c, "50,00")
    _fechar(c, "53,00")

    for _ in range(6):
        tela = _abrir(c, "3,00")
        assert "Caixa aberto." not in tela
        assert "Nenhum caixa foi aberto" in tela

    assert len(_auditoria(db, "CAIXA_ABERTO")) == 1
    assert [x["situacao"] for x in _caixas_de_hoje(db)] == ["FECHADO"]


def test_abrir_geral_ja_fechado_hoje_nao_diz_aberto(cg_casa_logada):
    """O caixa geral tem o mesmo INSERT: fechado hoje, a tela não diz
    «Caixa geral aberto.» e nenhuma linha nova nasce."""
    import cobranca as CB
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    hoje = date.today().isoformat()
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO cx_caixas (data, operador_nome, saldo_inicial,
                                      aberto_em, situacao, fechado_em)
               VALUES (%s, %s, '0,00', %s, 'FECHADO', %s)""",
            (hoje, CB.OPERADOR_DO_CAIXA_GERAL, f"{hoje}T08:00:00",
             f"{hoje}T08:01:00"))

    tela = _post(c, {"acao": "abrir_geral"})

    assert "Caixa geral aberto." not in tela
    assert "Nenhum caixa geral foi aberto" in tela
    with db.connect() as con:
        linhas = banco(con).ler(
            "SELECT situacao FROM cx_caixas WHERE data=%s AND operador_nome=%s",
            (hoje, CB.OPERADOR_DO_CAIXA_GERAL))
    assert [x["situacao"] for x in linhas] == ["FECHADO"]
