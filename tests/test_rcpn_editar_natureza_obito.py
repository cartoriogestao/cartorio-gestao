"""A natureza do óbito, o tipo do local e a DO na tela de editar — 30/11/2026.

A CRC retém o óbito sem o tipo da morte e manda «Informe na ficha», e a tela de
editar não tinha o campo. Tampouco o tipo do local do óbito e o número da DO.
"""
from __future__ import annotations

import glob
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC                                          # noqa: E402
from test_rcpn_editar_ficha import (                             # noqa: E402
    AGORA, EXTENSO, SENHA, SV, _token)

CAMPOS = ("natureza_obito", "local_obito", "numero_do")


@pytest.fixture()
def casa(tmp_path):
    from app import create_app
    from database import Database

    dados = tmp_path / "dados"
    dados.mkdir()
    app = create_app({"DATA_DIR": str(dados)})
    caminho = Path(glob.glob(f"{dados}/*.sqlite3")[0])
    Database(caminho).create_user(
        "tabeliao", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    client = app.test_client()
    client.post("/login", data={
        "username": "tabeliao", "password": SENHA,
        "csrf_token": _token(client.get("/login").get_data(as_text=True)),
    }, follow_redirects=True)
    return client, caminho


def _con(caminho):
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    return con


def _lavrar(caminho, especie, **colunas):
    papel = {"OBITO": "FALECIDO", "CASAMENTO": "NUBENTE1"}.get(
        especie, "REGISTRADO")
    con = _con(caminho)
    with con:
        aid = RC.lavrar_assento(
            con, especie=especie, nome="JOAO EXEMPLO TESTE", sv=SV,
            agora=AGORA, data_extenso=EXTENSO, data_fato="2026-09-01",
            origem="EOFICIO", origem_chave=f"ACERVO-{especie}-NAT",
            dados={"sexo": "M"}, usuario="carga",
            pessoas=[{"papel": papel, "nome": "JOAO EXEMPLO TESTE",
                      "sexo": "M"}])["assento_id"]
        for coluna, valor in colunas.items():
            con.execute(f"UPDATE rc_assentos SET {coluna}=? WHERE id=?",
                        (valor, aid))
    con.close()
    return aid


def _ler(caminho, aid):
    con = _con(caminho)
    r = con.execute("SELECT ibge_natureza_obito, ibge_local_obito, numero_do "
                    "FROM rc_assentos WHERE id=?", (aid,)).fetchone()
    con.close()
    return tuple(r)


def _salvar(client, aid, *, motivo="Conferido na declaracao de obito", **campos):
    body = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    return client.post(f"/rcpn/{aid}/editar", data={
        "csrf_token": _token(body), "motivo": motivo,
        "nome": "JOAO EXEMPLO TESTE", "data_fato": "2026-09-01", "sexo": "M",
        **campos}, follow_redirects=True).get_data(as_text=True)


@pytest.mark.parametrize("especie", ["OBITO", "NATIMORTO"])
def test_a_tela_tem_os_tres_campos_e_grava(casa, especie):
    client, caminho = casa
    aid = _lavrar(caminho, especie)
    body = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    for campo in CAMPOS:
        assert f'name="{campo}"' in body, campo
    _salvar(client, aid, natureza_obito="2", local_obito="4",
            numero_do="12345678-9")
    assert _ler(caminho, aid) == (2, 4, "12345678-9")


@pytest.mark.parametrize("especie", ["NASCIMENTO", "CASAMENTO"])
def test_a_tela_de_outra_especie_nao_tem(casa, especie):
    client, caminho = casa
    aid = _lavrar(caminho, especie)
    body = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    for campo in CAMPOS:
        assert f'name="{campo}"' not in body, campo


def test_em_branco_nao_apaga_e_a_tela_abre_com_o_gravado(casa):
    client, caminho = casa
    aid = _lavrar(caminho, "OBITO", ibge_natureza_obito=1, ibge_local_obito=3,
                  numero_do="87654321-0")
    body = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    marcado = {
        nome: re.search(rf'name="{nome}".*?</select>', body, re.S).group(0)
        for nome in ("natureza_obito", "local_obito")}
    assert re.search(r'value="1"\s+selected', marcado["natureza_obito"])
    assert re.search(r'value="3"\s+selected', marcado["local_obito"])
    assert 'value="87654321-0"' in body
    _salvar(client, aid, natureza_obito="", local_obito="", numero_do="  ",
            cor_raca="PARDA")
    assert _ler(caminho, aid) == (1, 3, "87654321-0")


def test_mudar_so_a_natureza_grava_com_auditoria(casa):
    client, caminho = casa
    aid = _lavrar(caminho, "OBITO", ibge_natureza_obito=1)
    body = _salvar(client, aid, natureza_obito="2")
    assert "natureza do óbito" in body
    assert _ler(caminho, aid)[0] == 2
    con = _con(caminho)
    linhas = con.execute("SELECT * FROM audit_logs").fetchall()
    con.close()
    achadas = [dict(x) for x in linhas
               if "RCPN_ASSENTO_CORRIGIDO" in json.dumps(dict(x), default=str)]
    assert len(achadas) == 1
    texto = json.dumps(achadas[0], default=str, ensure_ascii=False)
    assert "Conferido na declaracao de obito" in texto
    assert "natureza do" in texto and "ibge_natureza_obito" in texto


def test_salvar_o_mesmo_valor_nao_e_mudanca(casa):
    client, caminho = casa
    aid = _lavrar(caminho, "OBITO", ibge_natureza_obito=1)
    body = _salvar(client, aid, natureza_obito="1")
    assert "natureza do óbito" not in body.split("form-da-correcao")[0]


def test_o_motivo_continua_obrigatorio(casa):
    client, caminho = casa
    aid = _lavrar(caminho, "OBITO")
    _salvar(client, aid, motivo="", natureza_obito="2")
    _salvar(client, aid, motivo="curto", natureza_obito="2")
    assert _ler(caminho, aid)[0] is None


def test_codigo_fora_do_catalogo_recusa_e_nada_grava(casa):
    client, caminho = casa
    aid = _lavrar(caminho, "OBITO")
    body = _salvar(client, aid, natureza_obito="7", numero_do="11111111-1",
                   cor_raca="PARDA")
    assert "não é código do IBGE" in body
    assert _ler(caminho, aid) == (None, None, None)


def test_o_campo_colado_em_outra_especie_nao_grava(casa):
    client, caminho = casa
    aid = _lavrar(caminho, "NASCIMENTO")
    _salvar(client, aid, natureza_obito="2", cor_raca="PARDA")
    assert _ler(caminho, aid)[0] is None
