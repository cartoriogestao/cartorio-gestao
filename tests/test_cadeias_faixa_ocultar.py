"""Ocultar e mostrar cada cadeia da faixa do alto pela tela /admin/cadeias-faixa.

Pedido do oficial em 30/12/2026: poder mexer nisso direto pelo sistema, tanto
para ocultar quanto para voltar a mostrar. Dados inventados.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import cadeias_automaticas_web as CAW      # noqa: E402
from bd_nativo import banco                # noqa: E402
from conftest import cg_login              # noqa: E402

SENHA = "Senha#12345"

def _elo(cadeia, elo, vermelho):
    # O molde da faixa usa endpoint, args, onde e titulo.
    return {"cadeia": cadeia, "elo": elo, "vermelho": vermelho,
            "rotulo_da_cadeia": cadeia, "titulo": "parou", "desde": None,
            "endpoint": "dashboard", "args": {}, "onde": "a tela da cadeia"}


FICTICIO = {"quantos": 3, "vermelho": True, "elos": [
    _elo("CNIB", "LEITURA", True),
    _elo("CENSEC", "ENVIO", False),
    _elo("CONSTRIJUD", "LEITURA", False),
]}


def _ler(db, sql, args=()):
    with db.connect() as con:
        return banco(con).ler(sql, args)


def _entrar(casa, login, papel):
    casa["db"].create_user(login, f"PESSOA TESTE {papel}", SENHA, papel)
    c = casa["app"].test_client()
    cg_login(c, login, SENHA)
    return c


def _csrf(c):
    with c.session_transaction() as s:
        return s.get("csrf_token")


def _gravar(c, cadeia, acao, motivo="teste"):
    return c.post("/admin/cadeias-faixa", data={
        "csrf_token": _csrf(c), "cadeia": cadeia, "acao": acao, "motivo": motivo})


def _faixa(casa, c):
    casa["app"].extensions["cadeias_automaticas_esquecer"]()
    return c.get("/").get_data(as_text=True)


def test_filtro_esconde_so_as_cadeias_ocultas_e_nao_altera_o_original():
    f = CAW.filtrar_aviso_da_faixa(FICTICIO, frozenset({"CNIB"}))
    assert [e["cadeia"] for e in f["elos"]] == ["CENSEC", "CONSTRIJUD"]
    assert f["quantos"] == 2 and f["vermelho"] is False
    assert CAW.filtrar_aviso_da_faixa(FICTICIO, frozenset()) is FICTICIO
    assert FICTICIO["quantos"] == 3


def test_sem_configuracao_todas_as_cadeias_aparecem(cg_casa):
    assert CAW.ler_ocultas(cg_casa["db"]) == frozenset()


def test_admin_oculta_e_volta_a_mostrar_com_auditoria(cg_casa):
    db = cg_casa["db"]
    c = _entrar(cg_casa, "teste_admin_faixa", "ADMIN")
    assert c.get("/admin/cadeias-faixa").status_code == 200

    r = _gravar(c, "CNIB", "ocultar", motivo="ocupa a tela")
    assert r.status_code == 302
    assert CAW.ler_ocultas(db) == frozenset({"CNIB"})
    linhas = _ler(db, "SELECT username_snapshot, ts, details FROM audit_logs "
                      "WHERE action = %s ORDER BY id DESC", ("CADEIAS_FAIXA_OCULTAR",))
    assert linhas and linhas[0]["username_snapshot"] == "teste_admin_faixa" and linhas[0]["ts"]
    d = json.loads(linhas[0]["details"])
    assert d["cadeia"] == "CNIB" and d["antes"] == [] and d["depois"] == ["CNIB"]
    assert d["motivo"] == "ocupa a tela"

    r = _gravar(c, "CNIB", "mostrar", motivo="voltar ao normal")
    assert r.status_code == 302
    assert CAW.ler_ocultas(db) == frozenset()
    linhas = _ler(db, "SELECT details FROM audit_logs WHERE action = %s ORDER BY id DESC",
                  ("CADEIAS_FAIXA_MOSTRAR",))
    d = json.loads(linhas[0]["details"])
    assert d["antes"] == ["CNIB"] and d["depois"] == [] and d["motivo"] == "voltar ao normal"


def test_gerente_tambem_pode(cg_casa):
    c = _entrar(cg_casa, "teste_gerente_faixa", "MANAGER")
    assert c.get("/admin/cadeias-faixa").status_code == 200
    assert _gravar(c, "CENSEC", "ocultar").status_code == 302
    assert "CENSEC" in CAW.ler_ocultas(cg_casa["db"])
    _gravar(c, "CENSEC", "mostrar")


def test_usuario_comum_nao_entra_nem_grava(cg_casa):
    db = cg_casa["db"]
    antes = CAW.ler_ocultas(db)
    c = _entrar(cg_casa, "teste_comum_faixa", "USER")
    assert c.get("/admin/cadeias-faixa").status_code == 403
    assert _gravar(c, "CNIB", "ocultar").status_code == 403
    assert CAW.ler_ocultas(db) == antes


def test_motivo_e_obrigatorio(cg_casa):
    db = cg_casa["db"]
    antes = CAW.ler_ocultas(db)
    c = _entrar(cg_casa, "teste_admin_motivo", "ADMIN")
    r = _gravar(c, "CNIB", "ocultar", motivo="   ")
    assert r.status_code == 302
    assert CAW.ler_ocultas(db) == antes


def test_a_faixa_deixa_de_mostrar_a_cadeia_oculta_e_volta(cg_casa, monkeypatch):
    import cadeias_automaticas as CA
    monkeypatch.setattr(CA, "aviso", lambda abrir, agora: json.loads(json.dumps(FICTICIO)))
    casa = cg_casa
    c = _entrar(casa, "teste_admin_ve_faixa", "ADMIN")
    html = _faixa(casa, c)
    assert 'data-elo="CNIB:LEITURA"' in html and 'data-elo="CENSEC:ENVIO"' in html

    _gravar(c, "CNIB", "ocultar", motivo="ocupa a tela")
    html = _faixa(casa, c)
    assert 'data-elo="CNIB:LEITURA"' not in html
    assert 'data-elo="CENSEC:ENVIO"' in html and 'data-elo="CONSTRIJUD:LEITURA"' in html

    _gravar(c, "CNIB", "mostrar", motivo="voltar")
    assert 'data-elo="CNIB:LEITURA"' in _faixa(casa, c)


def test_so_cnib_parado_e_oculto_a_faixa_some(cg_casa, monkeypatch):
    import cadeias_automaticas as CA
    so = {"quantos": 1, "vermelho": True,
          "elos": [_elo("CNIB", "LEITURA", True)]}
    monkeypatch.setattr(CA, "aviso", lambda abrir, agora: json.loads(json.dumps(so)))
    c = _entrar(cg_casa, "teste_admin_so_cnib", "ADMIN")
    assert "data-cadeias-aviso" in _faixa(cg_casa, c)
    _gravar(c, "CNIB", "ocultar", motivo="ocupa a tela")
    assert "data-cadeias-aviso" not in _faixa(cg_casa, c)
    _gravar(c, "CNIB", "mostrar", motivo="voltar")
