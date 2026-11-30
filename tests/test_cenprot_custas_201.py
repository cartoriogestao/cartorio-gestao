"""O arquivo de emolumentos aceito pela CENPROT com 201 — 30/11/2026 (PR009).

O DEFEITO: `_resposta_ou_erro` só aceitava 200. O `/custas/arquivo` responde
201 com «Importação realizada com sucesso»; a tela mostrava erro, a rota voltava
antes do `audit`, e o roteiro continuava cobrando o arquivo já entregue.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cenprot_api as API  # noqa: E402
import protesto_cenprot as PCEN  # noqa: E402

NOME = "MA-2198765-01-E-20261130-01.txt"
ACEITO = {"status": True, "mensagem": "Importação realizada com sucesso",
          "feedback": []}
SENHA = "Senha#12345"


def _responde(monkeypatch, status, corpo):
    monkeypatch.setattr(API, "_bater", lambda *a, **k: {
        "status": status, "json": corpo, "texto": str(corpo)})


def test_o_201_e_sucesso(monkeypatch):
    _responde(monkeypatch, 201, ACEITO)
    assert API.enviar_custas(NOME, "SGVsbG8=") == ACEITO


@pytest.mark.parametrize("codigo", [200, 201])
def test_status_falso_no_corpo_e_recusa(monkeypatch, codigo):
    _responde(monkeypatch, codigo, {"status": False, "mensagem": "Layout inválido",
                                    "feedback": ["linha 2"]})
    with pytest.raises(API.CenprotRecusou) as e:
        API.enviar_custas(NOME, "SGVsbG8=")
    assert "Layout inválido" in str(e.value) and "linha 2" in str(e.value)


@pytest.mark.parametrize("codigo", [202, 204, 400, 409, 422, 500])
def test_os_outros_codigos_continuam_recusa(monkeypatch, codigo):
    _responde(monkeypatch, codigo, {"message": "não"})
    with pytest.raises(API.CenprotRecusou):
        API.enviar_custas(NOME, "SGVsbG8=")


# ------------------------------------------- a tela e a auditoria


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _enviar(cg_casa, monkeypatch, status, corpo):
    bd = cg_casa["db"]
    bd.create_user("tabeliao", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    bd.set_settings({"ibge_uf": "21", "ibge_municipio": "98765",
                     "ibge_cartorio": "01",
                     "modulo_protesto_alcance": "TODOS"})
    c = cg_casa["app"].test_client()
    c.post("/login", data={
        "username": "tabeliao", "password": SENHA,
        "csrf_token": _token(c.get("/login").get_data(as_text=True))})
    monkeypatch.setattr(PCEN, "gerar_emolumentos", lambda *a, **k: {
        "nome": NOME, "conteudo": "x\r\n", "linhas": 1, "fora": [],
        "vigencia": 10022})
    _responde(monkeypatch, status, corpo)
    t = _token(c.get("/protesto/cenprot").get_data(as_text=True))
    html = c.post("/protesto/cenprot/emolumentos/enviar",
                  data={"csrf_token": t},
                  follow_redirects=True).get_data(as_text=True)
    con = sqlite3.connect(cg_casa["banco"])
    n = con.execute("SELECT COUNT(*) FROM audit_logs "
                    "WHERE action = 'cenprot_custas_enviadas'").fetchone()[0]
    con.close()
    return html, n


def test_a_tela_diz_que_subiu_e_audita(cg_casa, monkeypatch):
    html, n = _enviar(cg_casa, monkeypatch, 201, ACEITO)
    assert "subiu à CENPROT" in html
    assert "respondeu 201" not in html
    assert n == 1


def test_a_observacao_da_central_aparece(cg_casa, monkeypatch):
    html, n = _enviar(cg_casa, monkeypatch, 201,
                      {**ACEITO, "feedback": ["chave desconhecida"]})
    assert "subiu à CENPROT" in html and "chave desconhecida" in html
    assert n == 1


def test_o_recusado_no_corpo_nao_audita(cg_casa, monkeypatch):
    html, n = _enviar(cg_casa, monkeypatch, 201,
                      {"status": False, "mensagem": "Layout inválido"})
    assert "Layout inválido" in html and "subiu à CENPROT" not in html
    assert n == 0
