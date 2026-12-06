"""Corrigir o teor da matrícula só sem selo de abertura e sem atos."""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import rotas_do_robo as RR  # noqa: E402
from ri_web import (  # noqa: E402
    MSG_TEOR_SO_POR_AVERBACAO,
    matricula_sem_selo_nem_ato,
)

SENHA = "Senha#12345"


def _token(html):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _criar_matricula(casa, *, teor="Teor original do lote errado.",
                    selo=None, com_ato=False):
    con = sqlite3.connect(casa["banco"])
    with con:
        mid = con.execute(
            """INSERT INTO ri_matriculas
               (numero, livro, livro_norm, situacao, tipo_ficha, origem,
                teor, selo_abertura_texto, atualizado_em, criado_em)
               VALUES ('990053', '2', '2', 'ATIVO', 'ESTRUTURADA', 'MANUAL',
                       ?, ?, '2026-12-04T20:00:00', '2026-12-04T19:00:00')""",
            (teor, selo),
        ).lastrowid
        if com_ato:
            con.execute(
                """INSERT INTO ri_atos
                   (matricula_id, tipo, numero, data_ato, teor, teor_formato,
                    cancelado, acervo, origem, hash_ato, lavrado_em)
                   VALUES (?, 'R', 1, '2026-12-04', 'Registro de abertura.',
                           'texto', 0, 0, 'MANUAL', 'hash-teste',
                           '2026-12-04T20:00:00')""",
                (mid,),
            )
    con.close()
    return mid


def _entrar(casa, username, role, *, eh_robo=0, full_name=None):
    nome = full_name or username.upper()
    casa["db"].create_user(username, nome, SENHA, role, eh_robo=eh_robo)
    c = casa["app"].test_client()
    tela = c.get("/login").get_data(as_text=True)
    c.post("/login", data={"username": username, "password": SENHA,
                           "csrf_token": _token(tela)}, follow_redirects=True)
    return c


def _post_teor(cliente, mid, teor, motivo):
    html = cliente.get(f"/registro-imoveis/{mid}/editar-teor").get_data(as_text=True)
    return cliente.post(
        f"/registro-imoveis/{mid}/editar-teor",
        data={"csrf_token": _token(html), "teor": teor, "motivo": motivo},
        follow_redirects=True,
    )


def _dados(casa, mid):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    m = con.execute("SELECT * FROM ri_matriculas WHERE id=?", (mid,)).fetchone()
    logs = con.execute(
        """SELECT * FROM audit_logs
           WHERE action='RI_TEOR_EDITADO' AND entity_id=?
           ORDER BY id""",
        (mid,),
    ).fetchall()
    con.close()
    return m, logs


def test_helper_exige_sem_selo_e_zero_atos():
    assert matricula_sem_selo_nem_ato({"selo_abertura_texto": None}, 0)
    assert matricula_sem_selo_nem_ato({"selo_abertura_texto": "  "}, 0)
    assert not matricula_sem_selo_nem_ato({"selo_abertura_texto": "ABC"}, 0)
    assert not matricula_sem_selo_nem_ato({"selo_abertura_texto": None}, 1)
    assert "averbação" in MSG_TEOR_SO_POR_AVERBACAO


def test_rota_nao_entra_na_lista_do_robo():
    assert "ri_editar_teor" not in RR.ROTAS_PERMITIDAS_AO_ROBO


def test_admin_edita_teor_sem_selo_e_audita(cg_casa):
    mid = _criar_matricula(cg_casa)
    c = _entrar(cg_casa, "oficial", "ADMIN", full_name="OFICIAL EXEMPLO")
    ficha = c.get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    assert "Editar teor" in ficha
    tela = c.get(f"/registro-imoveis/{mid}/editar-teor").get_data(as_text=True)
    assert "Teor da ficha" in tela and 'name="motivo"' in tela
    r = _post_teor(c, mid, "Teor corrigido do Lote 18.",
                   "Envio duplicado — teor trocado na abertura")
    assert r.status_code == 200
    assert "Teor corrigido" in r.get_data(as_text=True)
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Teor corrigido do Lote 18."
    assert len(logs) == 1
    det = json.loads(logs[0]["details"])
    assert det["motivo"] == "Envio duplicado — teor trocado na abertura"
    assert det["teor_antes"] == "Teor original do lote errado."
    assert det["teor_depois"] == "Teor corrigido do Lote 18."
    assert logs[0]["username_snapshot"] == "oficial"


def test_manager_tambem_edita(cg_casa):
    mid = _criar_matricula(cg_casa, teor="Antes.")
    c = _entrar(cg_casa, "gerente", "MANAGER", full_name="GERENTE EXEMPLO")
    r = _post_teor(c, mid, "Depois.", "Correção do teor sem selo ainda")
    assert "Teor corrigido" in r.get_data(as_text=True)
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Depois." and len(logs) == 1


def test_com_selo_de_abertura_recusa(cg_casa):
    mid = _criar_matricula(cg_casa, selo="SELOABERTURA123")
    c = _entrar(cg_casa, "oficial", "ADMIN")
    ficha = c.get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    assert "Editar teor" not in ficha
    r = _post_teor(c, mid, "Não pode.", "Tentativa com selo de abertura")
    html = r.get_data(as_text=True)
    assert "averbação" in html
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Teor original do lote errado."
    assert not logs


def test_com_ato_recusa(cg_casa):
    mid = _criar_matricula(cg_casa, com_ato=True)
    c = _entrar(cg_casa, "oficial", "ADMIN")
    r = _post_teor(c, mid, "Não pode.", "Tentativa com ato lavrado já")
    assert "averbação" in r.get_data(as_text=True)
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Teor original do lote errado."
    assert not logs


def test_user_recebe_403(cg_casa):
    mid = _criar_matricula(cg_casa)
    c = _entrar(cg_casa, "balcao", "USER", full_name="BALCAO EXEMPLO")
    r = c.get(f"/registro-imoveis/{mid}/editar-teor")
    assert r.status_code == 403
    ficha = c.get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    assert "Editar teor" not in ficha
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Teor original do lote errado." and not logs


def test_robo_recebe_403(cg_casa):
    mid = _criar_matricula(cg_casa)
    # Conta de robô só pode ser USER/AUDITOR; a lista fechada e a trava na
    # rota barram mesmo se alguém tentar liberar a rota depois.
    c = _entrar(cg_casa, "agente", "USER", eh_robo=1,
                full_name="Agente Robo Exemplo")
    r = c.get(f"/registro-imoveis/{mid}/editar-teor")
    assert r.status_code == 403
    post = c.post(
        f"/registro-imoveis/{mid}/editar-teor",
        data={"csrf_token": "x", "teor": "hack", "motivo": "tentativa do robô"},
        follow_redirects=False,
    )
    assert post.status_code in (403, 400)
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Teor original do lote errado." and not logs


def test_motivo_curto_nao_grava(cg_casa):
    mid = _criar_matricula(cg_casa)
    c = _entrar(cg_casa, "oficial", "ADMIN")
    r = _post_teor(c, mid, "Novo teor.", "curto")
    assert "pelo menos 10 caracteres" in r.get_data(as_text=True)
    m, logs = _dados(cg_casa, mid)
    assert m["teor"] == "Teor original do lote errado." and not logs


def test_selo_so_pelo_qr_tambem_conta_como_selo():
    assert not matricula_sem_selo_nem_ato(
        {"selo_abertura_texto": None, "selo_abertura_qr": "QRDOSELO"}, 0)
    assert matricula_sem_selo_nem_ato(
        {"selo_abertura_texto": None, "selo_abertura_qr": ""}, 0)
