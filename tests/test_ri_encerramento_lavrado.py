"""RI015 — o encerramento que está no livro e não fechou a ficha.

O QUE ESTES TESTES PROTEGEM
    1. A regra reconhece o ato pela natureza ou pelo título do teor, e não por menção solta.
    2. A ficha ativa com esse ato avisa todo perfil; o caminho de encerrar é do oficial e da gestão.
    3. A ficha encerrada, a reaberta e a de ato cancelado não avisam.
    4. O motivo gravado cita o ato; o destino que não existe avisa e não bloqueia.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import ri_encerramento_lavrado as E  # noqa: E402
from tests.test_ri_encerrar_pelo_ato_tela import (  # noqa: E402,F401
    MOTIVO, _ato, _con, _ficha, _post, casa)

AVISO = "Esta ficha tem encerramento lavrado e continua aberta"
BOTAO = "Encerrar a ficha pelo ato já lavrado"


def _linha(teor="", natureza=None, **k):
    return {"id": 1, "tipo": "AV", "numero": 2, "cancelado": 0, "lavrado_em": "2026-11-10T10:00",
            "teor": teor, "natureza_titulo": natureza, **k}


# -------------------------------------------------------------- a regra

@pytest.mark.parametrize("teor", [
    "AV-02/9.900 - ENCERRAMENTO DE OFÍCIO E TRANSPORTE PARA NOVA MATRÍCULA.",
    "<p><b>AV-02/9.900</b> &mdash; <b>ENCERRAMENTO DA MATRÍCULA</b>. Protocolo nº 100.</p>",
    "AV-02/9.900 (PROTOCOLO Nº 100):- Cidade Exemplo, 13 de abril de 2022. ENCERRAMENTO . Em razão da "
    "área georreferenciada acima, procedo à abertura de nova matrícula.",
    "AV-02/9.900. (ENCERRAMENTO PROTOCOLO 100). Cidade Exemplo.",
    "AV-02/9.900. Data: 24/10/2022. Encerramento de matrícula: procede-se a esta averbação.",
    "AV-02/9.900 - ENCERRAMENTO DA ESCRITURAÇÃO NO LIVRO E TRANSPORTE PARA FICHA.",
    "AV-02/9.900 - CANCELAMENTO DO R-01/9.900, ENCERRAMENTO DA MATRÍCULA E REMISSÃO.",
    "AV-02/9.900. Certifico que esta matrícula fica encerrada em razão de sua transferência.",
    "AV-02/9.900 - ENCERRAMENTO DE OFÍCIO DA MATRÍCULA Nº 9.900.",
])
def test_reconhece_pelo_titulo_do_teor(teor):
    assert E.e_encerramento(_linha(teor), "9900")


def test_reconhece_pela_natureza():
    assert E.e_encerramento(_linha("Teor sem título.", "ENCERRAMENTO DE OFÍCIO"), "9900")
    assert E.e_encerramento(
        _linha("", "Averbação de cancelamento do R-01/9.900 e encerramento — mandado"), "9900")


@pytest.mark.parametrize("teor,natureza", [
    ("AV-02/9.900 - AVERBAÇÃO DO ENCERRAMENTO DO INVENTÁRIO.", None),
    ("AV-02/9.900 - ENCERRAMENTO DA LIQUIDAÇÃO DA EMPRESA.", None),
    ("AV-02/9.900 - CONSTRUÇÃO. Na originária será averbado o encerramento.", None),
    ("AV-02/9.900 - CONSTRUÇÃO. " + "Texto. " * 60 + "ENCERRAMENTO DA MATRÍCULA.", None),
    ("AV-02/9.900 - REMISSÃO. ENCERRAMENTO DA MATRÍCULA Nº 8.800.", None),
    ("AV-02/9.900 - ENCERRAMENTO DE OFÍCIO DA MATRÍCULA Nº 8.800.", None),
    ("AV-02/9.900 - CANCELAMENTO DO ENCERRAMENTO DA MATRÍCULA.", None),
    ("AV-02/9.900 - REABERTURA DA MATRÍCULA.", "REABERTURA DA MATRÍCULA"),
    ("AV-02/9.900 - CÉDULA com encerramento final previsto para 31/10/2005.", None),
    ("", None),
])
def test_nao_confunde_mencao_com_o_ato(teor, natureza):
    assert not E.e_encerramento(_linha(teor, natureza), "9900")


@pytest.mark.parametrize("muda", [{"tipo": "R"}, {"cancelado": 1}, {"lavrado_em": None}])
def test_so_averbacao_lavrada_e_nao_cancelada(muda):
    assert not E.e_encerramento(_linha("ENCERRAMENTO DA MATRÍCULA", **muda), "9900")


def test_cancelamento_posterior_derruba_o_encerramento():
    enc = _linha("AV-02/9.900 - ENCERRAMENTO DA MATRÍCULA.", id=1, numero=2)
    desfaz = _linha("AV-03/9.900 - CANCELAMENTO DO ENCERRAMENTO.", id=2, numero=3)
    novo = _linha("AV-04/9.900 - ENCERRAMENTO DA MATRÍCULA.", id=3, numero=4)
    ficha = {"numero": "9900", "encerrada": 0}
    assert [a["id"] for a in E.pendentes(ficha, [enc])] == [1]
    assert E.pendentes(ficha, [enc, desfaz]) == []
    assert [a["id"] for a in E.pendentes(ficha, [novo, desfaz, enc])] == [3]
    assert E.pendentes({"numero": "9900", "encerrada": 1}, [enc]) == []


@pytest.mark.parametrize("destino,numero", [
    ("9901", "9901"), ("9.901", "9901"), ("matrícula nº 9.901", "9901"), ("M-9901", "9901"),
    ("Ofício de Riacho Fundo, matrícula 128", None), ("", None), (None, None),
])
def test_numero_do_destino(destino, numero):
    assert E.numero_do_destino(destino) == numero


# -------------------------------------------------------------- a tela

def _html(cliente, mid):
    return cliente.get(f"/registro-imoveis/{mid}").get_data(as_text=True)


def _caso(casa, **ato):
    con = _con(casa)
    with con:
        mid = _ficha(con)
        a = _ato(con, mid, numero=7, **{
            "teor": "AV-07/9.900 - ENCERRAMENTO DE OFÍCIO E TRANSPORTE PARA NOVA MATRÍCULA.", **ato})
    con.close()
    return mid, a


def test_aviso_para_todo_perfil_e_botao_so_da_gestao(casa):
    mid, _a = _caso(casa)
    for quem in ("admin", "manager"):
        html = _html(casa[quem], mid)
        assert AVISO in html and BOTAO in html
        assert re.search(BOTAO + r" \(AV-07 de 10/11/2026\)", html)
    html = _html(casa["balcao"], mid)
    assert AVISO in html
    assert BOTAO not in html and "encerrar-pelo-ato" not in html


def test_avisa_e_mostra_ato_lavrado_depois(casa):
    mid, _a = _caso(casa)
    con = _con(casa)
    with con:
        _ato(con, mid, tipo="R", numero=8, teor="R-08/9.900 - COMPRA E VENDA.")
    con.close()
    assert "Há ato lavrado depois dele" in _html(casa["admin"], mid)


def test_sem_aviso_quando_o_ato_esta_cancelado(casa):
    mid, _a = _caso(casa, cancelado=1)
    assert AVISO not in _html(casa["admin"], mid)


def test_sem_aviso_na_encerrada_nem_na_reaberta(casa):
    con = _con(casa)
    with con:
        enc = _ficha(con, encerrada=1, situacao="ENCERRADA", data_encerramento="2026-11-01")
        _ato(con, enc, teor="AV-01/9.900 - ENCERRAMENTO DA MATRÍCULA.")
        rea = _ficha(con, numero="9902", reaberta_em="2026-11-15T10:00",
                     data_encerramento="2026-11-10")
        _ato(con, rea, teor="AV-01/9.902 - ENCERRAMENTO DA MATRÍCULA.", matricula_numero="9902")
    con.close()
    assert AVISO not in _html(casa["admin"], enc)
    assert AVISO not in _html(casa["admin"], rea)


def test_encerra_grava_o_ato_no_motivo_e_o_aviso_some(casa):
    mid, a = _caso(casa)
    _post(casa["manager"], mid, {"ato_id": str(a), "motivo": MOTIVO})
    con = _con(casa)
    m = con.execute("SELECT * FROM ri_matriculas WHERE id=?", (mid,)).fetchone()
    con.close()
    assert m["encerrada"] == 1 and m["data_encerramento"] == "2026-11-10"
    assert "Encerrada pela AV-07, de 10/11/2026, já lavrada." in m["motivo_encerramento"]
    assert AVISO not in _html(casa["admin"], mid)


NAO_ABERTA = "A matrícula de destino ainda não foi aberta"


def test_destino_inexistente_avisa_e_nao_bloqueia(casa):
    mid, a = _caso(casa)
    html = _post(casa["admin"], mid, {"ato_id": str(a), "motivo": MOTIVO,
                                      "destino": "9.909"}).get_data(as_text=True)
    assert NAO_ABERTA in html
    con = _con(casa)
    assert con.execute("SELECT encerrada FROM ri_matriculas WHERE id=?",
                       (mid,)).fetchone()["encerrada"] == 1
    con.close()


@pytest.mark.parametrize("destino", ["9.903", "matrícula 9903", "", "Ofício de Riacho Fundo, 128"])
def test_destino_existente_vazio_ou_externo_nao_avisa(casa, destino):
    mid, a = _caso(casa)
    con = _con(casa)
    with con:
        _ficha(con, numero="9903")
    con.close()
    html = _post(casa["admin"], mid, {"ato_id": str(a), "motivo": MOTIVO,
                                      "destino": destino}).get_data(as_text=True)
    assert NAO_ABERTA not in html
