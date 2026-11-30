"""O P DO ACERVO (PR006): o protesto do E-Ofício que a Central só tem como
apontado sai pela lista conferida do oficial, e só ele.

Dados fictícios: a chave e o título são os de `test_protesto_cenprot_xml_tela`.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

import protesto_cenprot_acervo as AC
import protesto_cenprot_xml as X

from test_protesto_aviso_web import _con, _token, s  # noqa: F401
from test_protesto_cenprot_xml_tela import (CHAVE, _codigos_da_casa,  # noqa: F401
                                            chave_e_cert, pronto)

CASA = {"uf": "MA", "comarca": "2199999", "cartorio": "01"}
DIA = "2026-10-15"
AFIRMACAO = "conferi um por um na Consulta de Títulos e lá só há o apontamento"


@pytest.fixture()
def herdado(pronto, s):  # noqa: F811
    con = _con(s)
    with con:
        con.execute("UPDATE pt_atos SET origem='EOFICIO' WHERE tipo='PROTESTO'")
    protocolo = con.execute("SELECT protocolo FROM pt_titulos WHERE id=?",
                            (pronto,)).fetchone()[0]
    con.close()
    return {"titulo": pronto, "protocolo": "".join(c for c in protocolo if c.isdigit()),
            "linha": {"protocolo": protocolo, "chave": CHAVE}}


def _muda(s, sql, *valores):  # noqa: F811
    con = _con(s)
    with con:
        con.execute(sql, valores)
    con.close()


def _gera(con, linhas, **extra):
    return AC.gerar(con, linhas, **{"conferido_em": DIA, "dia": DIA,
                                    "agora": DIA + "T13:00:00", **CASA, **extra})


def _sem_arquivo(s):  # noqa: F811
    con = _con(s)
    try:
        return con.execute("SELECT COUNT(*) FROM pt_cenprot_xml").fetchone()[0] == 0
    finally:
        con.close()


def test_gera_o_p_marca_o_ato_e_nao_repete(herdado, s):  # noqa: F811
    con = _con(s)
    assert X.pendentes(con, "P") == {"entram": [], "fora": []}
    with con:
        r = _gera(con, [herdado["linha"]])
    assert r["titulos"] == 1 and len(r["atos"]) == 1
    raiz = ET.fromstring(bytes(X.arquivo(con, r["id"])["conteudo"]))
    t = raiz.find(".//titulo")
    assert t.get("id") == CHAVE and t.findtext("ocorrencia") == "2"
    assert t.findtext("acervo_herdado") == "false"
    assert t.findtext("instrumento_eletronico")
    assert "já foi no arquivo" in AC.conferir(con, [herdado["linha"]])["fora"][0]["motivo"]
    with pytest.raises(AC.PDoAcervoError, match="Nenhum arquivo"):
        _gera(con, [herdado["linha"]])


def test_recusado_pela_central_pode_ir_de_novo_e_nao_cai_no_arquivo_diario(herdado, s):  # noqa: F811
    con = _con(s)
    with con:
        r = _gera(con, [herdado["linha"]])
    with con:
        X.recusar_arquivo(con, r["id"], motivo="a Central recusou o arquivo",
                          agora=DIA + "T14:00:00", usuario="oficial.exemplo")
    assert X.pendentes(con, "P") == {"entram": [], "fora": []}
    assert len(AC.conferir(con, [herdado["linha"]])["entram"]) == 1


@pytest.mark.parametrize("sql,trecho", [
    ("UPDATE pt_atos SET origem='SISTEMA' WHERE tipo='PROTESTO'", "nenhum protesto vivo"),
    ("UPDATE pt_atos SET cancelado=1 WHERE tipo='PROTESTO'", "nenhum protesto vivo"),
    ("UPDATE pt_titulos SET situacao='CANCELADO'", "e não PROTESTADO"),
    ("INSERT INTO pt_atos(titulo_id, tipo, data_ato, origem, criado_em) SELECT id, "
     "'CANCELAMENTO', '2026-10-15', 'EOFICIO', '2026-10-15' FROM pt_titulos", "outro ato vivo"),
    ("DELETE FROM pt_apresentantes", "apresentante 001"),
    ("UPDATE as_documentos SET caminho_assinado=NULL", "assinado"),
    ("UPDATE pt_titulos SET motivo_protesto=NULL", "motivo do protesto"),
])
def test_o_que_impede_fica_dito_e_nada_e_gerado(herdado, s, sql, trecho):  # noqa: F811
    _muda(s, sql)
    con = _con(s)
    lista = AC.conferir(con, [herdado["linha"]])
    assert not lista["entram"] and trecho in lista["fora"][0]["motivo"]
    with pytest.raises(X.CenprotXmlError, match="Nenhum arquivo"):
        _gera(con, [herdado["linha"]])
    con.close()
    assert _sem_arquivo(s)


@pytest.mark.parametrize("linha", [
    {"protocolo": "9999999999", "chave": CHAVE},
    {"protocolo": None, "chave": CHAVE[:-1] + "9"},
])
def test_protocolo_ou_chave_diferente_da_nossa_nao_entra(herdado, s, linha):  # noqa: F811
    linha = dict(linha, protocolo=linha["protocolo"] or herdado["linha"]["protocolo"])
    lista = AC.conferir(_con(s), [linha])
    assert not lista["entram"] and "nenhum protesto vivo" in lista["fora"][0]["motivo"]


def test_uma_linha_ruim_segura_o_arquivo_inteiro(herdado, s):  # noqa: F811
    con = _con(s)
    with pytest.raises(AC.PDoAcervoError, match="9999999999"):
        _gera(con, [herdado["linha"], {"protocolo": "9999999999", "chave": "1" * 23}])
    con.close()
    assert _sem_arquivo(s)


def test_irmao_da_mesma_chave_fora_do_protesto_segura(herdado, s):  # noqa: F811
    _muda(s, "INSERT INTO pt_titulos(protocolo, chave_cenprot, situacao, especie, "
             "numero_titulo, valor_centavos, origem, origem_chave, criado_em) VALUES "
             "('2610130099', ?, 'PAGO', 'DMI', '78/1', 100, 'CRA', 'LOTE:IRMAO', '2026-10-15')",
          CHAVE)
    assert "mesma chave" in AC.conferir(_con(s), [herdado["linha"]])["fora"][0]["motivo"]


def test_ordem_judicial_em_vigor_segura(herdado, s, monkeypatch):  # noqa: F811
    import protesto as PT
    monkeypatch.setattr(PT, "efeito_suspensivo_em_vigor", lambda con, tid: {"id": 1})
    assert "ordem judicial" in AC.conferir(_con(s), [herdado["linha"]])["fora"][0]["motivo"]


@pytest.mark.parametrize("quando,trecho", [
    ("", "Informe"), ("2026-10-16", "futura"), ("2026-10-07", "8 dias")])
def test_a_conferencia_tem_de_ser_recente(herdado, s, quando, trecho):  # noqa: F811
    with pytest.raises(AC.PDoAcervoError, match=trecho):
        _gera(_con(s), [herdado["linha"]], conferido_em=quando)


def test_le_as_linhas():
    assert AC.ler_linhas(f"2610130001;{CHAVE}\n\n 2610130002\t{CHAVE}\n") == [
        {"protocolo": "2610130001", "chave": CHAVE},
        {"protocolo": "2610130002", "chave": CHAVE}]
    for ruim in ("", "2610130001", "2610130001;123", f"a;{CHAVE}",
                 f"1;{CHAVE}\n1;{CHAVE}",
                 "\n".join(f"{n};{CHAVE}" for n in range(1, AC.LIMITE + 2))):
        with pytest.raises(AC.PDoAcervoError):
            AC.ler_linhas(ruim)


# ------------------------------------------------------------- a tela


def test_a_tela_confere_sem_gravar_e_so_gera_com_a_afirmacao(herdado, s):  # noqa: F811
    from datetime import date
    _codigos_da_casa(s)
    url = "/protesto/cenprot-xml/acervo"
    token = _token(s["c"].get(url).get_data(as_text=True))
    dados = {"csrf_token": token, "conferido_em": date.today().isoformat(),
             "linhas": f"{herdado['linha']['protocolo']};{CHAVE}"}
    tela = s["c"].post(url, data=dict(dados, acao="conferir")).get_data(as_text=True)
    assert "1 pronto(s)" in tela and "Gerar o arquivo P (1)" in tela
    assert _sem_arquivo(s)

    tela = s["c"].post(url, data=dict(dados, acao="gerar", afirmo="1",
                                      afirmacao="sim")).get_data(as_text=True)
    assert "letras" in tela and _sem_arquivo(s)
    tela = s["c"].post(url, data=dict(dados, acao="gerar",
                                      afirmacao=AFIRMACAO)).get_data(as_text=True)
    assert _sem_arquivo(s)

    tela = s["c"].post(url, data=dict(dados, acao="gerar", afirmo="1",
                                      afirmacao=AFIRMACAO),
                       follow_redirects=True).get_data(as_text=True)
    assert "do acervo" in tela
    con = _con(s)
    acoes = [r[0] for r in con.execute(
        "SELECT action FROM audit_logs WHERE entity_type='pt_cenprot_xml' ORDER BY id")]
    assert acoes == ["PROTESTO_CENPROT_XML_GERADO", "AFIRMACAO_EXPRESSA"]


def test_quem_nao_e_administrador_nao_entra(herdado, s):  # noqa: F811
    _muda(s, "UPDATE users SET role='MANAGER'")
    r = s["c"].get("/protesto/cenprot-xml/acervo")
    assert r.status_code in (302, 303, 403)
    assert "P do acervo" not in s["c"].get("/protesto/cenprot-xml").get_data(as_text=True)
