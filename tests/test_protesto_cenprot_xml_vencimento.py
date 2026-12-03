"""A CDA sem vencimento no XML da CENPROT (02/12/2026, PR006).

A Central recusou o P-20261202-01 inteiro porque `data_vencimento` foi vazio:
a CDA da CRA chega sem vencimento. O E-Ofício a mandava com o vencimento igual
à emissão, e é o que o XML faz agora, sem mexer no título.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET

import protesto_cenprot_xml as X

from test_protesto_aviso_web import _con, s, titulo_apontado  # noqa: F401
from test_protesto_cenprot_xml_tela import pronto  # noqa: F401
from test_protesto_instrumento_assinado import chave_e_cert  # noqa: F401


def _sem_vencimento(s, tid, emissao="2026-10-02"):
    con = _con(s)
    with con:
        con.execute("UPDATE pt_titulos SET data_vencimento=NULL, data_emissao=?"
                    " WHERE id=?", (emissao, tid))
    con.close()


def test_sem_vencimento_vai_a_emissao_e_o_titulo_fica_como_esta(pronto, s):
    _sem_vencimento(s, pronto)
    con = _con(s)
    lista = X.pendentes(con, "P")
    assert len(lista["entram"]) == 1 and not lista["fora"], lista["fora"]
    with con:
        r = X.gerar(con, "P", uf="MA", comarca="2199999", cartorio="01",
                    dia="2026-12-02", agora="2026-12-02T13:00:00")
    raiz = ET.fromstring(bytes(X.arquivo(con, r["id"])["conteudo"]))
    assert raiz.findtext(".//titulo/data_vencimento") == "2026-10-02"
    assert raiz.findtext(".//titulo/data_emissao") == "2026-10-02"
    assert con.execute("SELECT data_vencimento FROM pt_titulos WHERE id=?",
                       (pronto,)).fetchone()[0] is None


def test_com_vencimento_vai_o_vencimento(pronto, s):
    con = _con(s)
    with con:
        con.execute("UPDATE pt_titulos SET data_emissao='2026-09-01', "
                    "data_vencimento='2026-09-30' WHERE id=?", (pronto,))
        r = X.gerar(con, "P", uf="MA", comarca="2199999", cartorio="01",
                    dia="2026-12-02", agora="2026-12-02T13:00:00")
    raiz = ET.fromstring(bytes(X.arquivo(con, r["id"])["conteudo"]))
    assert raiz.findtext(".//titulo/data_vencimento") == "2026-09-30"


def test_sem_vencimento_nem_emissao_fica_fora_com_o_motivo(pronto, s):
    _sem_vencimento(s, pronto, emissao=None)
    con = _con(s)
    lista = X.pendentes(con, "P")
    assert not lista["entram"]
    assert "vencimento" in lista["fora"][0]["motivo"]
