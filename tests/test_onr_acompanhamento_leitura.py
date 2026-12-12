"""A leitura no ONR — o diagnóstico da prova recusada (09/12/2026).

    A segunda prova do Acompanhamento voltou com «código 0 — Não foi possível
    prosseguir» («Erro de sistema» no manual). `ler_titulos_no_onr` chama só
    `ListTitulosAT`: se a leitura também falha, o problema é do serviço para a
    serventia, e não dos dados do título. Nada se grava. Dados inventados.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import onr_acompanhamento as A                                     # noqa: E402
import onr_wsoficio as W                                           # noqa: E402
from bd_nativo import banco                                        # noqa: E402
from test_onr_acompanhamento import CERT, _soap, _token, pasta     # noqa: E402,F401


class Leitura:
    """O ONR de mentira que só responde a leitura."""

    def __init__(self, corpo: str):
        self.corpo, self.chamadas = corpo, []

    def __call__(self, url, corpo, acao):
        metodo = acao.rsplit("/", 1)[-1]
        self.chamadas.append((metodo, corpo.decode("utf-8")))
        if metodo == "LoginUsuarioCertificado":
            toks = "".join(f"<string>TK{i}</string>" for i in range(5))
            return 200, _soap(metodo, "<RETORNO>true</RETORNO><Tokens>" + toks + "</Tokens>")
        assert metodo == "ListTitulosAT", metodo                    # nunca escreve
        return 200, _soap(metodo, self.corpo)


def _sessao(pasta, onr):
    return W.Sessao(ambiente=W.HOMOLOGACAO, pasta=pasta, transporte=onr, certificado=CERT)


def _titulo(id_titulo, protocolo, tipo):
    return (f"<ListTitulosAT_Titulos_WSResp><IDTitulo>{id_titulo}</IDTitulo>"
            f"<Apresentante>FULANO DE TESTE</Apresentante><Protocolo>{protocolo}</Protocolo>"
            f"<DataUltimoStatus>2026-12-09 10:00:00</DataUltimoStatus><IDStatus>7</IDStatus>"
            f"<IDTipoStatus>{tipo}</IDTipoStatus></ListTitulosAT_Titulos_WSResp>")


def test_a_leitura_responde_com_os_titulos(pasta):
    onr = Leitura("<RETORNO>true</RETORNO><QtdeRegistros>2</QtdeRegistros><QtdePaginas>1"
                  "</QtdePaginas><Titulos>" + _titulo(901, "99001", 4) + _titulo(902, "99002", 6)
                  + "</Titulos>")
    lido = A.ler_titulos_no_onr(_sessao(pasta, onr), de="2026-08-01", ate="2026-12-09",
                                protocolo="99.001")
    assert lido["ok"] and lido["qtde"] == 2
    assert [(t["Protocolo"], t["IDTitulo"], t["status"]) for t in lido["titulos"]] == [
        ("99001", "901", "Título prenotado"), ("99002", "902", "Título registrado")]
    (_, xml), = [c for c in onr.chamadas if c[0] == "ListTitulosAT"]
    assert "<Protocolo>99001</Protocolo>" in xml
    assert "<DataProtocoloInicio>2026-08-01</DataProtocoloInicio>" in xml


def test_a_leitura_com_um_titulo_so_e_sem_nenhum(pasta):
    um = A.ler_titulos_no_onr(_sessao(pasta, Leitura(
        "<RETORNO>true</RETORNO><QtdeRegistros>1</QtdeRegistros><Titulos>"
        + _titulo(901, "99001", 4) + "</Titulos>")), de="2026-08-01", ate="2026-12-09")
    assert um["qtde"] == 1 and um["titulos"][0]["IDTitulo"] == "901"
    nenhum = A.ler_titulos_no_onr(_sessao(pasta, Leitura(
        "<RETORNO>true</RETORNO><QtdeRegistros>0</QtdeRegistros><Titulos />")),
        de="2026-08-01", ate="2026-12-09")
    assert nenhum == {"ok": True, "codigo": "", "descricao": "", "qtde": 0, "titulos": []}


def test_a_leitura_recusada_vem_com_o_codigo(pasta):
    lido = A.ler_titulos_no_onr(_sessao(pasta, Leitura(
        "<RETORNO>false</RETORNO><CODIGOERRO>0</CODIGOERRO><ERRODESCRICAO>Não foi possível "
        "prosseguir.</ERRODESCRICAO>")), de="2026-08-01", ate="2026-12-09")
    assert (lido["ok"], lido["codigo"], lido["qtde"]) == (False, "0", 0)
    assert "prosseguir" in lido["descricao"]


def test_a_tela_le_audita_e_nao_grava(cg_casa_logada, monkeypatch):
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    import selo_robo as SR
    assert SR.rota_vedada_ao_robo("onr_acompanhamento_prova_leitura")
    chamadas = []

    class SessaoFalsa:
        def __init__(self, **_):
            pass

        def titulos_no_acompanhamento(self, **k):
            chamadas.append(k)
            return {"RETORNO": True, "QtdeRegistros": "0", "Titulos": ""}

        def cadastrar_titulo_no_acompanhamento(self, campos):
            raise AssertionError("a leitura escreveu no ONR")

    import onr_acompanhamento_web as AW
    monkeypatch.setattr(AW.WS, "Sessao", SessaoFalsa)
    tela = c.get("/ri/onr/acompanhamento/prova").get_data(as_text=True)
    assert "Testar a leitura no ONR" in tela
    r = c.post("/ri/onr/acompanhamento/prova/leitura",
               data={"csrf_token": _token(tela), "protocolo": "99001"},
               follow_redirects=True).get_data(as_text=True)
    assert "o serviço RESPONDEU" in r and "0 título(s)" in r
    assert chamadas and chamadas[0]["protocolo"] == "99001"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", chamadas[0]["de"])
    with db.connect() as cx:
        bd = banco(cx)
        assert bd.valor("SELECT COUNT(*) FROM audit_logs WHERE action='ONR_ACOMPANHAMENTO_LEITURA'") == 1
        assert bd.valor("SELECT COUNT(*) FROM onr_at_titulos") == 0
    r = c.post("/ri/onr/acompanhamento/prova/leitura",
               data={"csrf_token": _token(tela), "de": "09/12/2026"},
               follow_redirects=True).get_data(as_text=True)
    assert "AAAA-MM-DD" in r and len(chamadas) == 1


def test_a_tela_da_prova_oferece_as_variantes_e_as_audita(cg_casa_logada, monkeypatch):
    """09/12/2026: as variantes da prova (senha só com algarismos, texto sem
    acento) aparecem na tela, chegam ao envio e ficam na auditoria."""
    import json
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    html = c.get("/registro-imoveis/protocolo").get_data(as_text=True)
    c.post("/registro-imoveis/protocolo", data={
        "apresentante": "MARIO DE TESTE", "natureza_titulo": "COMPRA E VENDA",
        "objeto": "escritura", "livro_destino": "2", "telefone": "(99) 90000-0000",
        "csrf_token": _token(html)}, follow_redirects=True)
    with db.connect() as cx:
        bd = banco(cx)
        pid = bd.valor("SELECT MAX(id) FROM ri_protocolos")
        numero = bd.valor("SELECT numero FROM ri_protocolos WHERE id=%s", (pid,))
        ev_id = bd.valor("SELECT id FROM onr_at_eventos WHERE protocolo_id=%s", (pid,))
    enviados = []

    class SessaoFalsa:
        def __init__(self, **_):
            pass

        def cadastrar_titulo_no_acompanhamento(self, campos):
            enviados.append(campos)
            return {"RETORNO": True, "IDTitulo": "900", "IDStatus": "1"}

    import onr_acompanhamento_web as AW
    monkeypatch.setattr(AW.WS, "Sessao", SessaoFalsa)
    previa = c.get(f"/ri/onr/acompanhamento/prova?protocolo_id={pid}").get_data(as_text=True)
    assert "data-variantes" in previa and 'value="SENHA_NUMERICA"' in previa
    tok = _token(previa)
    c.post("/ri/onr/acompanhamento/ligar", data={"csrf_token": tok, "ligar": "1"})
    r = c.post("/ri/onr/acompanhamento/prova", data={
        "csrf_token": tok, "protocolo_id": pid, "evento_id": ev_id, "confirmacao": str(numero),
        "variante": ["SENHA_NUMERICA", "TEXTO_SEM_ACENTO"]},
        follow_redirects=True).get_data(as_text=True)
    assert "Prova enviada ao ONR" in r and "algarismos" in r
    (campos,) = enviados
    assert campos["CodigoVerificador"].isdigit()
    with db.connect() as cx:
        det = banco(cx).valor("""SELECT details FROM audit_logs
                                  WHERE action='ONR_ACOMPANHAMENTO_PROVA' ORDER BY id DESC LIMIT 1""")
    det = det if isinstance(det, dict) else json.loads(det)
    assert det["variantes"] == ["SENHA_NUMERICA", "TEXTO_SEM_ACENTO"]
