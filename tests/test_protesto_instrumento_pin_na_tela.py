"""O PIN DIGITADO NA TELA para assinar o instrumento de outro computador —
02/12/2026, ordem do oficial: «pra eu assinar daqui».

O botão de sempre abre a janela do token na sessão do Windows do servidor. Com
o PIN digitado, o PDF vai à rota `/assinar/pdf` do serviço A3 (CAdES-BES com o
PDF dentro), só com o certificado do titular.

O QUE ESTES TESTES GUARDAM
      - com PIN, o administrador assina pela rota do PIN e com o certificado
        do titular; a janela do Windows não é chamada;
      - sem PIN, nada muda: a janela do Windows;
      - quem não é administrador não assina com PIN, e nada vai ao token;
      - certificado que não é do titular: nada vai ao token;
      - no lote com PIN, um de cada vez, e para na primeira falha.
"""
from __future__ import annotations

import base64

import pytest

import protesto_instrumento as PI

from test_protesto_aviso_web import _con, _token, s  # noqa: F401
from test_protesto_instrumento_assinado import (PDF, _assinar,  # noqa: F401
                                                _instrumento, chave_e_cert)
from test_protesto_instrumentos_em_lote import _instrumento as _do_lote  # noqa: E402

THUMB = "AB12CD"


@pytest.fixture()
def servico(monkeypatch, chave_e_cert):  # noqa: F811
    import assinar_com_a3 as A3
    import impressao_pdf as IMPPDF
    monkeypatch.setattr(IMPPDF, "pdf_de_odt", lambda odt, **k: PDF)
    chamadas = {"pin": [], "windows": [], "falha_no": None}

    def pelo_pin(pdf, pin, *, thumbprint=None):
        chamadas["pin"].append((pin, thumbprint))
        if len(chamadas["pin"]) == chamadas["falha_no"]:
            raise A3.AssinarComA3Error("o PIN não foi aceito pelo token.")
        return {"ok": True, "cms_b64": base64.b64encode(
            _assinar(chave_e_cert, pdf)).decode("ascii")}

    def pelo_windows(pdf, *, thumbprint=None):
        chamadas["windows"].append(pdf)
        return {"ok": True, "cms_b64": base64.b64encode(
            _assinar(chave_e_cert, pdf)).decode("ascii")}

    monkeypatch.setattr(A3, "assinar_pdf", pelo_pin)
    monkeypatch.setattr(A3, "assinar_pdf_pelo_windows", pelo_windows)
    monkeypatch.setattr(A3, "certificado_de", lambda nome: THUMB)
    return chamadas


def _assinado(s, iid) -> bool:  # noqa: F811
    con = _con(s)
    try:
        return bool(con.execute(
            "SELECT assinado_em FROM as_documentos WHERE entidade=? AND entidade_id=?",
            (PI.ENTIDADE_DA_ASSINATURA, iid)).fetchone()[0])
    finally:
        con.close()


def _post(s, url, **dados):  # noqa: F811
    tela = s["c"].get("/protesto/instrumentos").get_data(as_text=True)
    return s["c"].post(url, data={"csrf_token": _token(tela), **dados},
                       follow_redirects=True)


def test_com_pin_vai_pela_rota_do_pin_com_o_certificado_do_titular(s, servico):  # noqa: F811
    iid = _instrumento(s)
    assert 'name="pin"' in s["c"].get("/protesto/instrumentos").get_data(as_text=True)
    r = _post(s, f"/protesto/instrumentos/{iid}/assinar", pin="1234")
    assert "assinado por" in r.get_data(as_text=True)
    assert servico["pin"] == [("1234", THUMB)] and servico["windows"] == []
    assert _assinado(s, iid)


def test_sem_pin_nada_muda(s, servico):  # noqa: F811
    iid = _instrumento(s)
    _post(s, f"/protesto/instrumentos/{iid}/assinar", pin="  ")
    assert servico["pin"] == [] and len(servico["windows"]) == 1


def test_quem_nao_e_administrador_nao_assina_com_pin(s, servico):  # noqa: F811
    iid = _instrumento(s)
    con = _con(s)
    with con:
        con.execute("UPDATE users SET role='MANAGER'")
    con.close()
    r = _post(s, f"/protesto/instrumentos/{iid}/assinar", pin="1234")
    assert "Só o administrador" in r.get_data(as_text=True)
    assert servico["pin"] == [] and servico["windows"] == [] and not _assinado(s, iid)


def test_certificado_que_nao_e_do_titular_nao_recebe_o_pin(s, servico, monkeypatch):  # noqa: F811
    import assinar_com_a3 as A3

    def outro(nome):
        raise A3.AssinarComA3Error("o certificado que está no servidor não é o do "
                                   "titular da serventia. O PIN não foi enviado")

    monkeypatch.setattr(A3, "certificado_de", outro)
    iid = _instrumento(s)
    r = _post(s, f"/protesto/instrumentos/{iid}/assinar", pin="1234")
    assert "não é o do titular" in r.get_data(as_text=True)
    assert servico["pin"] == [] and not _assinado(s, iid)


def test_o_lote_com_pin_vai_um_por_um_e_para_na_falha(s, servico):  # noqa: F811
    ids = [_do_lote(s, n) for n in (1, 2, 3)]
    servico["falha_no"] = 2
    r = _post(s, "/protesto/instrumentos/assinar-lote", pin="1234",
              instrumento_id=[str(i) for i in ids])
    html = r.get_data(as_text=True)
    assert len(servico["pin"]) == 2 and servico["windows"] == []
    assert "PIN não foi aceito" in html
    assert [_assinado(s, i) for i in ids].count(True) == 1
