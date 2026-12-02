"""O encerramento automático do dia, a junção do mês e o «Assinar todos» — 01/12/2026."""
from __future__ import annotations

import base64
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import assinar_com_a3 as A3  # noqa: E402
import automacao_processos as PROC  # noqa: E402
import encerramento_automatico as EA  # noqa: E402
import encerramento_mensal as EM  # noqa: E402
import escrituracao as ESC  # noqa: E402
import impressao_pdf as IMPPDF  # noqa: E402
import livro_nucleo as LN  # noqa: E402

from test_encerramento_mensal import (  # noqa: E402,F401
    PDF, SV, _assinar, chave_e_cert)
from test_nucleo_web import _con, _post, _sessao, _token  # noqa: E402

SERIES = EM.SERIES_PADRAO
TITULAR = "MARIO EXEMPLO DOS SANTOS"


@pytest.fixture()
def s(cg_casa):
    return {**_sessao(cg_casa), "db": cg_casa["db"]}


def _ctx(s, quando: str, agir: bool = True):
    return SimpleNamespace(
        db=s["db"], agora=datetime.fromisoformat(quando),
        processo={"pode_agir": 1 if agir else 0, "alterado_por": "mario"},
        feriados=lambda: set())


def _desde(s, comp: str) -> None:
    s["db"].set_settings({EM.CHAVE_DESDE: comp})


def _termo(s, serie: str, dia: str):
    return _con(s).execute(
        "SELECT * FROM nu_encerramentos_diarios WHERE serie=? AND dia=?",
        (serie, dia)).fetchone()


def _apontar(s, protocolo: str, dia: str, n: int = 1, cancelado: int = 0) -> None:
    from bd_nativo import banco
    with s["db"].transaction() as con:
        bd = banco(con)
        for _ in range(n):
            tid = bd.escrever(
                """INSERT INTO pt_titulos(especie, numero_titulo, protocolo, situacao,
                          origem, criado_em, criado_por, valor_centavos, saldo_centavos)
                   VALUES ('DMI','1',%s,'APONTADO','MANUAL',%s,'t',100,100) RETURNING id""",
                (protocolo, f"{dia}T10:00:00"))[0]["id"]
            bd.escrever(
                """INSERT INTO pt_atos(titulo_id, tipo, data_ato, cancelado, criado_em, criado_por)
                   VALUES (%s,'APONTAMENTO',%s,%s,%s,'t')""",
                (tid, f"{dia}T10:00:00", cancelado, f"{dia}T10:00:00"))


# ------------------------------------------------------------- o movimento


def test_o_protesto_conta_o_apontamento_e_nao_diz_que_nao_houve_movimento(s):
    """Medido na produção: 27 apontamentos num dia e nenhum livro PT_PROTOCOLO."""
    _apontar(s, "2612010001", "2026-12-01")
    _apontar(s, "2612010002", "2026-12-01", n=2)       # dois títulos, um protocolo
    _apontar(s, "2612010009", "2026-12-01", cancelado=1)
    con = _con(s)
    with con:
        r = ESC.encerrar_o_dia(con, "PT_PROTOCOLO", "2026-12-01", sv=SV,
                               agora="2026-12-01T23:40:00", dia_extenso="1 de dezembro de 2026")
    assert r["quantidade"] == 3
    assert "3 (três) títulos" in r["teor"] and "Não houve movimento" not in r["teor"]
    assert "protocolos n. 2612010001 a n. 2612010002" in r["teor"]


def test_protocolo_que_nao_se_le_nao_vira_termo(s):
    _apontar(s, "", "2026-12-01")
    con = _con(s)
    with pytest.raises(LN.LivroError, match="sem número"):
        ESC.encerrar_o_dia(con, "PT_PROTOCOLO", "2026-12-01", sv=SV,
                           agora="2026-12-01T23:40:00", dia_extenso="x")
    assert _termo(s, "PT_PROTOCOLO", "2026-12-01") is None


# ------------------------------------------------------------- o processo


def test_esta_na_central_e_nasce_desligado():
    semente = {x["codigo"]: x for x in PROC.todas_as_sementes()}[EA.CODIGO]
    assert semente["alvo"] == "encerramento_automatico:encerrar_e_juntar"
    assert semente["agenda"]["horarios"] == ["07:30", "23:40"]


def test_encerra_hoje_so_depois_do_expediente_e_sem_ressalva(s):
    _desde(s, "2026-12")
    r = EA.encerrar_e_juntar(_ctx(s, "2026-12-01T07:30:00"))
    assert r["situacao"] == "OK" and _termo(s, "PJ_PROTOCOLO", "2026-12-01") is None
    r = EA.encerrar_e_juntar(_ctx(s, "2026-12-01T23:40:00"))
    assert r["situacao"] == "OK" and len(r["acoes"]) == 3
    for serie in SERIES:
        t = _termo(s, serie, "2026-12-01")
        assert t["encerrado_por"] == EA.QUEM and "data de referência" not in t["teor"]
        assert "1 de dezembro de 2026" in t["teor"]
    assert EA.encerrar_e_juntar(_ctx(s, "2026-12-01T23:41:00"))["acoes"] == []


def test_o_dia_que_faltou_sai_com_a_ressalva_e_nada_antes_do_mes_configurado(s):
    _desde(s, "2026-12")
    EA.encerrar_e_juntar(_ctx(s, "2026-12-03T07:30:00"))
    t = _termo(s, "TD_PROTOCOLO", "2026-12-02")
    assert "elaborado automaticamente pelo sistema em 03/12/2026" in t["teor"]
    assert "data de referência: 02/12/2026" in t["teor"]
    assert _con(s).execute("SELECT COUNT(*) FROM nu_encerramentos_diarios "
                           "WHERE dia < '2026-12-01'").fetchone()[0] == 0


def test_sabado_so_se_encerra_com_movimento(s):
    _desde(s, "2026-12")
    _apontar(s, "2612050001", "2026-12-05")
    EA.encerrar_e_juntar(_ctx(s, "2026-12-07T07:30:00"))
    assert _termo(s, "PT_PROTOCOLO", "2026-12-05")["quantidade"] == 1
    assert _termo(s, "PJ_PROTOCOLO", "2026-12-05") is None
    assert _termo(s, "PT_PROTOCOLO", "2026-12-06") is None


def test_sem_pode_agir_nao_grava(s):
    _desde(s, "2026-12")
    r = EA.encerrar_e_juntar(_ctx(s, "2026-12-02T23:40:00", agir=False))
    assert r["situacao"] == "AVISO" and len(r["achados"]) == 6
    assert _con(s).execute("SELECT COUNT(*) FROM nu_encerramentos_diarios").fetchone()[0] == 0


def test_um_dia_que_nao_encerra_nao_para_os_outros(s):
    _desde(s, "2026-12")
    _apontar(s, "", "2026-12-01")
    r = EA.encerrar_e_juntar(_ctx(s, "2026-12-02T07:30:00"))
    assert [a["tipo"] for a in r["achados"]] == ["NAO_ENCERROU"]
    assert _termo(s, "PJ_PROTOCOLO", "2026-12-01") is not None


def test_o_mes_terminado_se_junta_sozinho_com_os_tres_livros_e_uma_vez(s):
    _desde(s, "2026-11")
    _apontar(s, "2611260001", "2026-11-26", n=2)
    r = EA.encerrar_e_juntar(_ctx(s, "2026-12-01T07:30:00"))
    assert r["situacao"] == "OK", r
    m = EM.mensal(_con(s), "2026-11")
    assert m["series_lista"] == SERIES and m["assinado_em"] is None
    assert "Livro de Protocolo do Protesto" in m["html"]
    # os termos não foram lavrados no dia, e o fecho não diz que foram
    assert "lavrados no sistema nos dias" not in m["html"]
    assert EA.encerrar_e_juntar(_ctx(s, "2026-12-01T07:31:00"))["acoes"] == []


def test_o_protesto_nao_se_cobra_antes_do_mes_configurado(s):
    _desde(s, "2026-12")
    assert EM.series(s["db"].get_setting, "2026-11") == ("PJ_PROTOCOLO", "TD_PROTOCOLO")
    assert EM.series(s["db"].get_setting, "2026-12") == SERIES


# ------------------------------------------------------------- a tela


def _juntar_dois_meses(s) -> None:
    s["db"].set_settings({"serventia_titular": TITULAR})
    _desde(s, "2026-07")
    EA.encerrar_e_juntar(_ctx(s, "2026-09-01T07:30:00"))
    assert len(EM.esperando(_con(s))) == 2


@pytest.fixture
def a3(monkeypatch, chave_e_cert):  # noqa: F811
    chamadas: list[tuple] = []

    def _assina(pdf, pin, *, thumbprint=None):
        chamadas.append((pin, thumbprint))
        if pin == "errado":
            raise A3.AssinarComA3Error("o PIN foi recusado pelo token")
        return {"cms_b64": base64.b64encode(_assinar(chave_e_cert, pdf)).decode()}
    monkeypatch.setattr(A3, "assinar_pdf", _assina)
    monkeypatch.setattr(A3, "listar_certificados",
                        lambda: [{"thumbprint": "AB12", "subject": f"Common Name: {TITULAR}:00000000191, Country: BR"}])
    monkeypatch.setattr(IMPPDF, "pdf_de_odt", lambda *_a, **_k: PDF)
    return chamadas


def _vistos(s) -> list[str]:
    return [f"{m['id']}:{m['sha256']}" for m in EM.esperando(_con(s))]


def test_assinar_todos_assina_cada_mes_com_um_pin_que_nao_fica_guardado(s, a3):
    _juntar_dois_meses(s)
    origem = "/nucleo/encerramento-diario?mes=2026-08"
    assert "Assinar todos (2)" in s["c"].get(origem).get_data(as_text=True)
    html = _post(s, "/nucleo/encerramento-mensal/assinar-todos", origem=origem,
                 pin="segredo-4321", visto=_vistos(s))
    assert "julho de 2026, agosto de 2026" in html
    assert a3 == [("segredo-4321", "AB12")] * 2
    assert EM.esperando(_con(s)) == []
    con = _con(s)
    for linha in con.execute("SELECT details FROM audit_logs").fetchall():
        assert "segredo-4321" not in str(linha[0])
    for linha in con.execute("SELECT key, value FROM settings").fetchall():
        assert "segredo-4321" not in str(linha[1])
    assert "segredo-4321" not in html


def test_pin_recusado_para_na_primeira_tentativa(s, a3):
    _juntar_dois_meses(s)
    html = _post(s, "/nucleo/encerramento-mensal/assinar-todos",
                 origem="/nucleo/encerramento-diario", pin="errado", visto=_vistos(s))
    assert "PIN foi recusado" in html and len(a3) == 1
    assert len(EM.esperando(_con(s))) == 2


@pytest.mark.parametrize("papel", ["MANAGER", "USER", "AUDITOR"])
def test_so_o_admin_assina_todos_e_muda_o_mes(cg_casa, papel):
    sessao = _sessao(cg_casa, papel=papel)
    token = _token(sessao["c"].get("/nucleo/livros").get_data(as_text=True))
    for rota in ("/nucleo/encerramento-mensal/assinar-todos", "/nucleo/encerramento-automatico"):
        assert sessao["c"].post(rota, data={"csrf_token": token, "pin": "1", "desde": "2026-11"}
                                ).status_code == 403
    assert EM.desde(cg_casa["db"].get_setting) == EM.DESDE_PADRAO


def test_papel_que_mudou_depois_de_visto_nao_se_assina(s, a3):
    _juntar_dois_meses(s)
    vistos = _vistos(s)
    with s["db"].transaction() as con:      # um sábado de julho, depois da tela aberta
        ESC.encerrar_o_dia(con, "TD_PROTOCOLO", "2026-07-04", sv=SV,
                           agora="2026-09-01T08:00:00", dia_extenso="4 de julho de 2026")
    html = _post(s, "/nucleo/encerramento-mensal/assinar-todos",
                 origem="/nucleo/encerramento-diario", pin="1234", visto=vistos)
    assert "julho de 2026: o papel mudou" in html
    assert len(a3) == 1                      # agosto, que não mudou, foi assinado
    assert [m["competencia"] for m in EM.esperando(_con(s))] == ["2026-07"]


def test_sem_ter_visto_nada_se_assina(s, a3):
    _juntar_dois_meses(s)
    _post(s, "/nucleo/encerramento-mensal/assinar-todos",
          origem="/nucleo/encerramento-diario", pin="1234")
    assert a3 == [] and len(EM.esperando(_con(s))) == 2


def test_mes_com_pendencia_nao_segura_os_outros(s, a3):
    _juntar_dois_meses(s)
    with s["db"].transaction() as con:
        from bd_nativo import banco
        banco(con).escrever("DELETE FROM nu_encerramentos_diarios WHERE dia='2026-07-01'")
    html = _post(s, "/nucleo/encerramento-mensal/assinar-todos",
                 origem="/nucleo/encerramento-diario", pin="1234", visto=_vistos(s))
    assert "Faltam 3" in html
    assert [m["competencia"] for m in EM.esperando(_con(s))] == ["2026-07"]


def test_certificado_de_outra_pessoa_nao_recebe_o_pin(s, a3, monkeypatch):
    _juntar_dois_meses(s)
    monkeypatch.setattr(A3, "listar_certificados", lambda: [
        {"thumbprint": "ZZ", "subject": "Common Name: BEATRIZ EXEMPLO:1, Country: BR",
         "label": TITULAR}])
    html = _post(s, "/nucleo/encerramento-mensal/assinar-todos",
                 origem="/nucleo/encerramento-diario", pin="1234", visto=_vistos(s))
    assert "não é o do titular" in html and a3 == []


def test_o_mes_de_inicio_tem_limite(s):
    EM.desde_permitido("2026-11", hoje="2026-12-01", atual="2026-12")
    EM.desde_permitido("2026-09", hoje="2026-12-01", atual="2026-09")   # o já gravado
    for mes, frase in (("2014-01", "no máximo até novembro"), ("2026-10", "no máximo até"),
                       ("2027-01", "futuro")):
        with pytest.raises(EM.EncerramentoMensalError, match=frase):
            EM.desde_permitido(mes, hoje="2026-12-01", atual="2026-12")
    origem = "/nucleo/encerramento-diario"
    _post(s, "/nucleo/encerramento-automatico", origem=origem, desde="2014-01")
    assert EM.desde(s["db"].get_setting) == EM.DESDE_PADRAO
    passado = EM.mes_anterior(s["db"].now()[:10])
    _post(s, "/nucleo/encerramento-automatico", origem=origem, desde=passado)
    assert EM.desde(s["db"].get_setting) == passado


def test_o_certificado_tem_de_ser_da_pessoa(monkeypatch):
    def lista(*pares):
        monkeypatch.setattr(A3, "listar_certificados", lambda: [
            {"thumbprint": t, "subject": s_, "label": TITULAR} for t, s_ in pares])
    meu = f"Serial Number: 1, Common Name: {TITULAR}, Country: BR"
    outro = "Common Name: BEATRIZ EXEMPLO:2, Country: BR"
    lista(("A", meu), ("B", outro))
    assert A3.certificado_de("Mário Exemplo dos Santos") == "A"
    for pares, frase in (((("B", outro),), "não é o do titular"),
                         ((("C", f"Common Name: {TITULAR} JUNIOR:3"),), "não é o do titular"),
                         ((("D", "(assunto não lido)"),), "não é o do titular"),
                         ((("A", meu), ("E", meu)), "mais de um certificado seu"),
                         ((), "plugado")):
        lista(*pares)
        with pytest.raises(A3.AssinarComA3Error, match=frase):
            A3.certificado_de(TITULAR)
    lista(("A", meu))
    with pytest.raises(A3.AssinarComA3Error, match="configuração"):
        A3.certificado_de("")
