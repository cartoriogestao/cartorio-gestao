"""A carga da CRC e o que já está no SIRC (T057).

    A CRC repassa ao SIRC o que recebe, e o SIRC recusa a matrícula repetida.
    O que já tem envio ao SIRC registrado CONTINUA na carga (a obrigação com a
    CRC é própria), mas `montar` o devolve em `ja_no_sirc`, e a tela avisa para
    tirá-lo, depois da carga, da fila «a enviar» ou da «Duplicidade» da CRC.

Nomes e matrículas daqui são inventados.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

import pytest
from werkzeug.datastructures import MultiDict

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import crc_carga as CRC                                          # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
from gestor_schema import init_gestor_schema                     # noqa: E402
from test_crc_carga import CNS, _con, _nascimento, casa          # noqa: E402,F401

AGORA = "2026-08-20T09:00"
SENHA = "Senha#12345"


def _mat(termo):
    return RCM.compor(cns="000000", ano=2026, livro_tipo="1", livro=24,
                      folha=166, termo=termo)


def _enviado_ao_sirc(con, referencia):
    init_gestor_schema(con)
    con.execute(
        "INSERT INTO ge_envios (central, referencia, canal, situacao, protocolo, "
        "enviado_em, registrado_em, registrado_por) "
        "VALUES ('SIRC', ?, 'API', 'ENVIADO', 'protocolo de teste', ?, ?, 'teste')",
        (referencia, AGORA, AGORA))
    con.commit()


def test_o_que_ja_esta_no_sirc_vai_na_carga_e_vem_marcado(casa):
    con = _con(casa)
    with con:
        no_sirc = _nascimento(con, nome="JA NO SIRC EXEMPLO", matricula=_mat(31))
        fora = _nascimento(con, numero=2, nome="SO NA CRC EXEMPLO",
                           matricula=_mat(32))
    _enviado_ao_sirc(con, f"rc_assentos:{no_sirc}:2026-08-20")
    r = CRC.montar(con, [no_sirc, fora], cns=CNS)
    assert r["quantos"] == 2, "não sai da carga: a obrigação com a CRC é própria"
    assert r["lotes"][0]["assentos"] == [no_sirc, fora]
    assert [x["assento_id"] for x in r["ja_no_sirc"]] == [no_sirc]
    assert r["ja_no_sirc"][0]["nome"] == "JA NO SIRC EXEMPLO"


def test_so_a_inclusao_e_o_rejeitado_nao_contam(casa):
    """A alteração (`rc_atos:`) não diz que a inclusão está lá; e o REJEITADO
    não é envio — a mesma régua de `sirc_remessa.ja_enviados`."""
    con = _con(casa)
    with con:
        a = _nascimento(con, nome="SO ALTERACAO EXEMPLO", matricula=_mat(33))
        b = _nascimento(con, numero=2, nome="REJEITADO EXEMPLO",
                        matricula=_mat(34))
    _enviado_ao_sirc(con, f"rc_atos:{a}:2026-08-21")
    _enviado_ao_sirc(con, f"rc_assentos:{b}")
    con.execute("UPDATE ge_envios SET situacao='REJEITADO' WHERE referencia=?",
                (f"rc_assentos:{b}",))
    con.commit()
    assert CRC.montar(con, [a, b], cns=CNS)["ja_no_sirc"] == []


def test_sem_envio_nenhum_a_lista_e_vazia(casa):
    con = _con(casa)
    with con:
        a = _nascimento(con, nome="NADA NO SIRC EXEMPLO", matricula=_mat(35))
    assert CRC.montar(con, [a], cns=CNS)["ja_no_sirc"] == []


# ------------------------------------------------ a tela da carga


def _token(html):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


@pytest.fixture()
def tela(cg_casa):
    db, c = cg_casa["db"], cg_casa["cliente"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    db.set_settings({"serventia_cns": "000000"})
    c.post("/login", data={"username": "mario", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return cg_casa


def test_a_tela_da_carga_avisa_o_que_ja_esta_no_sirc(tela):
    con = sqlite3.connect(tela["banco"])
    con.row_factory = sqlite3.Row
    with con:
        aid = _nascimento(con, nome="AVISO DA TELA EXEMPLO", matricula=_mat(36))
    _enviado_ao_sirc(con, f"rc_assentos:{aid}:2026-08-20")
    html = tela["cliente"].get("/rcpn/crc").get_data(as_text=True)
    campos = MultiDict([("csrf_token", _token(html)), ("assento", str(aid))])
    r = tela["cliente"].post("/rcpn/crc", data=campos, follow_redirects=True)
    texto = " ".join(r.get_data(as_text=True).split())
    assert "1 registro(s) já estão no SIRC" in texto
    assert "tire-os da fila «a enviar» ao SIRC da CRC, ou da «Duplicidade»" in texto
    assert "AVISO DA TELA EXEMPLO" in texto
