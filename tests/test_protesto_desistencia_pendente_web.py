"""
A desistência pendente NA TELA (T040, 02/12/2026).

O pedido de desistência que chega pelo balcão, por e-mail ou pela CENPROT se
registra na ficha do título, com o papel anexo; enquanto ele está pendente a
ficha não oferece a intimação, e o lançamento pela rota é recusado com a frase
«tem desistência pendente; não se intima». Recusar o pedido pede o motivo e
devolve o título ao fluxo.

Os dados são fictícios.
"""
from __future__ import annotations

import io
import json

from test_protesto_aviso_web import (_con, _sessao, _token, s,  # noqa: F401
                                     titulo_apontado)

FRASE = "tem desistência pendente; não se intima"


def _ficha(s, tid) -> str:
    return s["c"].get(f"/protesto/{tid}").get_data(as_text=True)


def _registrar(s, tid, *, com_token=True, anexo=True, **troca):
    dados = {"recebido_em": "2026-08-25", "canal": "EMAIL",
             "quem_pediu": "LOJA CENTRAL LTDA",
             "observacao": "pedido do credor por e-mail"}
    if com_token:
        dados["csrf_token"] = _token(_ficha(s, tid))
    if anexo:
        dados["anexo"] = (io.BytesIO(b"%PDF-1.4 pedido de teste"),
                          "pedido-desistencia.pdf")
    dados.update(troca)
    return s["c"].post(f"/protesto/{tid}/desistencia-recebida", data=dados,
                       content_type="multipart/form-data",
                       follow_redirects=True)


def _pedidos(s, tid):
    return _con(s).execute(
        "SELECT id, estado, motivo, canal FROM pt_desistencias_recebidas "
        "WHERE titulo_id=? ORDER BY id", (tid,)).fetchall()


def test_registrar_com_o_papel_trava_a_ficha_e_a_rota(s):
    tid = titulo_apontado(s)
    ficha = _ficha(s, tid)
    assert "data-registrar-desistencia" in ficha
    assert 'id="lancar-INTIMACAO"' in ficha

    html = " ".join(_registrar(s, tid).get_data(as_text=True).split())
    assert "Pedido de desistência registrado" in html
    [p] = _pedidos(s, tid)
    assert (p["estado"], p["canal"]) == ("PENDENTE", "EMAIL")
    con = _con(s)
    [anexo] = con.execute(
        "SELECT original_name FROM attachments WHERE entity_type=? "
        "AND entity_id=?", ("PT_DESISTENCIA_RECEBIDA", p["id"])).fetchall()
    assert anexo["original_name"] == "pedido-desistencia.pdf"
    [log] = con.execute(
        "SELECT details FROM audit_logs WHERE action=?",
        ("PROTESTO_DESISTENCIA_RECEBIDA",)).fetchall()
    detalhes = json.loads(log["details"])
    assert detalhes["titulo_id"] == tid and detalhes["canal"] == "EMAIL"
    # O nome de quem pediu fica na linha do pedido, e não na auditoria.
    assert "LOJA CENTRAL" not in log["details"]

    ficha = " ".join(_ficha(s, tid).split())
    assert 'data-desistencia-pendente="EMAIL"' in ficha
    assert "não se intima nem se protesta" in ficha
    assert 'id="lancar-INTIMACAO"' not in ficha
    assert "data-registrar-desistencia" not in ficha      # um pendente por vez
    assert "pedido-desistencia.pdf" in ficha

    r = s["c"].post(f"/protesto/{tid}/lancar",
                    data={"csrf_token": _token(_ficha(s, tid)),
                          "ato": "INTIMACAO", "modo": "PESSOAL"},
                    follow_redirects=True)
    assert FRASE in " ".join(r.get_data(as_text=True).split())
    assert con.execute("SELECT COUNT(*) c FROM pt_atos WHERE titulo_id=? "
                       "AND tipo='INTIMACAO'", (tid,)).fetchone()["c"] == 0


def test_o_registro_com_dado_faltando_volta_com_a_frase(s):
    tid = titulo_apontado(s)
    html = " ".join(_registrar(s, tid, quem_pediu="", anexo=False)
                    .get_data(as_text=True).split())
    assert "Escreva de quem é o pedido" in html
    assert _pedidos(s, tid) == []


def test_recusar_pede_o_motivo_e_libera_o_titulo(s):
    tid = titulo_apontado(s)
    _registrar(s, tid, anexo=False)
    [p] = _pedidos(s, tid)

    curto = s["c"].post(f"/protesto/desistencia-recebida/{p['id']}/recusar",
                        data={"csrf_token": _token(_ficha(s, tid)),
                              "motivo": "não"}, follow_redirects=True)
    assert "15 letras" in curto.get_data(as_text=True)
    assert _pedidos(s, tid)[0]["estado"] == "PENDENTE"

    s["c"].post(f"/protesto/desistencia-recebida/{p['id']}/recusar",
                data={"csrf_token": _token(_ficha(s, tid)),
                      "motivo": "O e-mail não veio do credor do título"},
                follow_redirects=True)
    [p] = _pedidos(s, tid)
    assert p["estado"] == "RECUSADO" and "credor" in p["motivo"]
    assert _con(s).execute(
        "SELECT COUNT(*) c FROM audit_logs WHERE action=?",
        ("PROTESTO_DESISTENCIA_RECUSADA",)).fetchone()["c"] == 1
    ficha = " ".join(_ficha(s, tid).split())
    assert "data-desistencia-pendente" not in ficha
    assert 'id="lancar-INTIMACAO"' in ficha
    assert 'data-desistencia-recebida-resolvida="RECUSADO"' in ficha


def test_sem_csrf_nada_se_grava(s):
    tid = titulo_apontado(s)
    r = _registrar(s, tid, com_token=False, anexo=False)
    assert r.status_code in (400, 403)
    assert _pedidos(s, tid) == []


def test_o_auditor_ve_a_ficha_mas_nao_registra_nem_recusa(cg_casa):
    s = _sessao(cg_casa, papel="AUDITOR")
    tid = titulo_apontado(s)
    tela = s["c"].get(f"/protesto/{tid}")
    assert tela.status_code == 200
    token = _token(tela.get_data(as_text=True))
    r = s["c"].post(f"/protesto/{tid}/desistencia-recebida",
                    data={"csrf_token": token, "recebido_em": "2026-08-25",
                          "canal": "BALCAO", "quem_pediu": "LOJA CENTRAL LTDA"})
    assert r.status_code in (302, 403)
    assert _pedidos(s, tid) == []
    r = s["c"].post("/protesto/desistencia-recebida/1/recusar",
                    data={"csrf_token": token,
                          "motivo": "motivo qualquer bem comprido"})
    assert r.status_code in (302, 403)
