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
      - no lote com PIN, um de cada vez, e para na primeira falha;
      - sem HTTPS e de fora do servidor, o PIN é recusado e a tela nem mostra
        o campo; com HTTPS, vale (leitura do 07, bloco F);
      - dois PINs errados seguidos param a tela, sem 3ª tentativa; PIN
        bloqueado para na hora; a janela do token no servidor solta de novo.
"""
from __future__ import annotations

import base64

import pytest

import protesto_instrumento as PI

from test_protesto_aviso_web import SENHA, _con, _token, s  # noqa: F401
from test_protesto_instrumento_assinado import (PDF, _assinar,  # noqa: F401
                                                _instrumento, chave_e_cert)
from test_protesto_instrumentos_em_lote import _instrumento as _do_lote  # noqa: E402

THUMB = "AB12CD"


@pytest.fixture()
def servico(monkeypatch, chave_e_cert):  # noqa: F811
    import assinar_com_a3 as A3
    import impressao_pdf as IMPPDF
    monkeypatch.setattr(IMPPDF, "pdf_de_odt", lambda odt, **k: PDF)
    chamadas = {"pin": [], "windows": [], "falha_no": None, "recusa": None}

    def pelo_pin(pdf, pin, *, thumbprint=None):
        chamadas["pin"].append((pin, thumbprint))
        if chamadas["recusa"]:
            raise A3.AssinarComA3Error(chamadas["recusa"])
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


def _post(s, url, _rede=None, **dados):  # noqa: F811
    """`_rede`: o que o pedido traz de fora (`base_url`, `environ_base`); sem
    ele, o cliente de teste chega como 127.0.0.1 e sem HTTPS."""
    rede = _rede or {}
    tela = s["c"].get("/protesto/instrumentos", **rede).get_data(as_text=True)
    return s["c"].post(url, data={"csrf_token": _token(tela), **dados},
                       follow_redirects=True, **rede)


DE_FORA = {"environ_base": {"REMOTE_ADDR": "192.168.0.20"}}
DE_FORA_COM_HTTPS = {"environ_base": {"REMOTE_ADDR": "192.168.0.20"},
                     "base_url": "https://localhost"}
PIN_INCORRETO = "C_Login falhou: PIN incorreto (código 0x000000A0)"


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


def test_de_outra_maquina_por_http_o_pin_vale(s, servico):  # noqa: F811
    """O titular, 03/12/2026: o sistema não funciona no https, e o PIN tem de
    funcionar nas outras máquinas logadas pelo administrador."""
    iid = _instrumento(s)
    tela = s["c"].get("/protesto/instrumentos", **DE_FORA).get_data(as_text=True)
    assert 'name="pin"' in tela and "conexão segura" not in tela
    r = _post(s, f"/protesto/instrumentos/{iid}/assinar", DE_FORA, pin="1234")
    assert "assinado por" in r.get_data(as_text=True)
    assert servico["pin"] == [("1234", THUMB)] and _assinado(s, iid)


def test_de_outra_maquina_por_http_o_lote_com_pin_vale(s, servico):  # noqa: F811
    ids = [_do_lote(s, n) for n in (1, 2)]
    _post(s, "/protesto/instrumentos/assinar-lote", DE_FORA, pin="1234",
          instrumento_id=[str(i) for i in ids])
    assert len(servico["pin"]) == 2 and servico["windows"] == []
    assert all(_assinado(s, i) for i in ids)


def test_com_https_de_fora_o_pin_vale(s, servico):  # noqa: F811
    iid = _instrumento(s)
    # O HTTPS tem sessão própria (cookie `__Host-cg_sessao`, #847): entra por ele.
    login = s["c"].get("/login", **DE_FORA_COM_HTTPS).get_data(as_text=True)
    s["c"].post("/login", data={"username": "tabeliao", "password": SENHA,
                                "csrf_token": _token(login)}, **DE_FORA_COM_HTTPS)
    tela = s["c"].get("/protesto/instrumentos", **DE_FORA_COM_HTTPS).get_data(as_text=True)
    assert 'name="pin"' in tela
    r = _post(s, f"/protesto/instrumentos/{iid}/assinar", DE_FORA_COM_HTTPS, pin="1234")
    assert "assinado por" in r.get_data(as_text=True)
    assert servico["pin"] == [("1234", THUMB)] and _assinado(s, iid)


def test_dois_pins_errados_param_a_tela_sem_terceira_tentativa(s, servico):  # noqa: F811
    iid = _instrumento(s)
    servico["recusa"] = PIN_INCORRETO
    url = f"/protesto/instrumentos/{iid}/assinar"
    assert "Tentativa 1 de 2" in _post(s, url, pin="1111").get_data(as_text=True)
    assert "parou de mandar PIN" in _post(s, url, pin="2222").get_data(as_text=True)
    r = _post(s, url, pin="3333")
    assert "2 vezes" in r.get_data(as_text=True)
    assert "não foi enviado" in r.get_data(as_text=True)
    # A 3ª não foi ao token: só as duas primeiras.
    assert [p for p, _ in servico["pin"]] == ["1111", "2222"]
    assert not _assinado(s, iid)


def test_a_janela_do_token_no_servidor_solta_o_pin_da_tela(s, servico):  # noqa: F811
    primeiro, segundo = _instrumento(s), _do_lote(s, 9)
    servico["recusa"] = PIN_INCORRETO
    for pin in ("1111", "2222"):
        _post(s, f"/protesto/instrumentos/{primeiro}/assinar", pin=pin)
    # Assinado pela janela do token no servidor: a conta se zera.
    _post(s, f"/protesto/instrumentos/{primeiro}/assinar")
    assert _assinado(s, primeiro) and len(servico["windows"]) == 1
    servico["recusa"] = None
    r = _post(s, f"/protesto/instrumentos/{segundo}/assinar", pin="1234")
    assert "assinado por" in r.get_data(as_text=True) and _assinado(s, segundo)


def test_pin_bloqueado_para_a_tela_na_hora(s, servico):  # noqa: F811
    iid = _instrumento(s)
    servico["recusa"] = "C_Login falhou: PIN bloqueado — o token exige desbloqueio (código 0x000000A4)"
    url = f"/protesto/instrumentos/{iid}/assinar"
    assert "parou de mandar PIN" in _post(s, url, pin="1111").get_data(as_text=True)
    _post(s, url, pin="2222")
    assert len(servico["pin"]) == 1


def test_o_lote_com_pin_errado_conta_uma_tentativa_so(s, servico):  # noqa: F811
    ids = [_do_lote(s, n) for n in (1, 2, 3)]
    servico["recusa"] = PIN_INCORRETO
    r = _post(s, "/protesto/instrumentos/assinar-lote", pin="1111",
              instrumento_id=[str(i) for i in ids])
    assert "Tentativa 1 de 2" in r.get_data(as_text=True)
    assert len(servico["pin"]) == 1


def test_erro_que_nao_e_de_pin_nao_conta(s, servico):  # noqa: F811
    iid = _instrumento(s)
    servico["recusa"] = "o serviço A3 demorou demais para responder"
    url = f"/protesto/instrumentos/{iid}/assinar"
    for _ in range(3):
        r = _post(s, url, pin="1234")
    assert "Tentativa" not in r.get_data(as_text=True)
    assert len(servico["pin"]) == 3
