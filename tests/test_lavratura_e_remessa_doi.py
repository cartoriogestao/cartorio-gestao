"""Casos fictícios, sem acesso a serviços externos."""
import json
from test_trava_doi_na_lavratura import CPF_A, CPF_B

import pytest
from werkzeug.datastructures import MultiDict

import doi_lavratura as trava
import ri_ctp
import ri_doi
from test_doi_ctp_do_registro import casa, _lavrar, _matricula, _atos, _con, URBANA_COMPLETA
from selador_de_bancada import ligar_o_selador


M = dict(URBANA_COMPLETA, numero_predial="11")
A = dict(numero=1, tipo="R", data_ato="2026-11-30")
D = dict(operacao="11", natureza_titulo="2", data_negocio="2026-11-12",
         forma_pagamento="5", valor_operacao="1.000,00", valor_base_itbi="1000",
         folha_ato="1v-2", doi_anterior="0", pagamento_dinheiro="0",
         tipo_parte="1", valor_parte="100", tipo_imovel="71", tipo_logradouro="Rua")
P = [dict(nome="FULANO EXEMPLO", documento_numero=CPF_A, papel="vendedor", participacao="100"),
     dict(nome="BELTRANA EXEMPLO", documento_numero=CPF_B, papel="adquirente", participacao="100")]


def conferir(d=D, p=P, m=M):
    return trava.conferir(A, m, p, d, "000000", "2198765")


def formulario():
    return dict(parte_nome=[p["nome"] for p in P], parte_documento=[p["documento_numero"] for p in P],
                parte_papel=[p["papel"] for p in P], doi_fracao=["100", "100"],
                codigo_tj="16.22.2", **{"doi_" + k: v for k, v in D.items()})


def test_exemplo_completo():
    assert conferir() == []


@pytest.mark.parametrize("campo", list(D))
def test_omitir_campo_impede(campo):
    d = D.copy()
    del d[campo]
    assert conferir(d)


@pytest.mark.parametrize("campos", [dict(operacao="39"), dict(forma_pagamento="7"),
    dict(valor_operacao="abc1"), dict(valor_parte="0"), dict(valor_operacao_nao_consta="1"),
    dict(data_negocio="2026-12-01"), dict(pagamento_dinheiro="1"), dict(folha_ato="000")])
def test_inconsistencia(campos):
    assert conferir(dict(D, **campos))


def test_sem_numero_precisa_ser_explicito():
    assert conferir(m=URBANA_COMPLETA)
    assert not conferir(m=dict(M, numero_predial="S/N"))


def test_partes():
    assert conferir(p=P[:1])
    assert conferir(p=P[1:])
    assert conferir(p=[P[0],dict(P[1], documento_numero="invalido")])
    assert conferir(p=[P[0],dict(P[1], participacao="100,01")])
    assert trava.partes_com_fracoes(MultiDict(dict(formulario(),doi_fracao=["100"])),P) is None


def test_fracoes_no_arquivo():
    fr = ["14,2857", "14,2857", "42,8571", "28,5714"]
    assert [ri_ctp._pessoa(dict(P[1], participacao=x), {})["participacao"] for x in fr] == [
        14.2857, 14.2857, 42.8571, 28.5714]


def test_ausencia_nao_presume_venda_nem_dispensa(casa):
    mid = _matricula(casa, **M)
    for dados in ({},dict(doi_operacao="fora",doi_justificativa="sem transmissão"),
                  dict(formulario(), doi_folha_ato=""),dict(formulario(),doi_fracao=["10","100"])):
        html = _lavrar(casa, mid, **dados)
        assert "DOI incompleta" in html
        assert _atos(casa,mid)==0
    assert not _con(casa).execute("SELECT * FROM ri_ctp_itens WHERE matricula_id=?", (mid,)).fetchone()


def test_lavrar_guarda_uma_declaracao_apta(casa):
    mid = _matricula(casa, **M)
    with ligar_o_selador(casa):
        html = _lavrar(casa, mid, **formulario())
    import re
    assert _atos(casa,mid)==1, re.findall(r'.{0,35}(?:lavrado|recusado|obrigatório|incompleta|NÃO|não foi|informe|revisão|necessário).{0,105}',html,re.I)[:8]
    con = _con(casa)
    ato = dict(con.execute("SELECT * FROM ri_atos WHERE matricula_id=?", (mid,)).fetchone())
    item = con.execute("SELECT * FROM ri_ctp_itens WHERE ato_id=?", (ato["id"],)).fetchone()
    assert item["incluir"] and item["competencia"] == "2026-11"
    partes = [dict(x) for x in con.execute("SELECT * FROM ri_partes WHERE ato_id=?", (ato["id"],)).fetchall()]
    dados = json.loads(item["dados"])
    assert conferir(p=partes, d=dados) == []
    assert ri_doi.montar(ato,M,partes,dados,"000000","2198765")["existeDoiAnterior"] is False
    c = casa["cliente"]
    pagina = c.get("/registro-imoveis/doi?competencia=2026-11")
    assert pagina.status_code == 200
    assert "1</strong> declaração pronta" in " ".join(pagina.get_data(as_text=True).split())
    assert c.get("/registro-imoveis/ctp?competencia=2026-11").status_code == 200


def test_reurb_exige_conferencia():
    assert ri_ctp.operacao_sugerida({"natureza_titulo": "Legitimação fundiária"})[0]
    assert not conferir(dict(D, operacao="39", descricao_outras="Legitimação fundiária",
                              natureza_titulo="4", forma_pagamento="9"))


def test_titulo_sem_valor_exige_indicacao_expressa():
    d = dict(D,valor_operacao="",valor_base_itbi="")
    assert conferir(d)
    assert not conferir(dict(d,valor_operacao_nao_consta="1",valor_base_itbi_nao_consta="1"))


def test_remessa_fechada_nao_admite_registro(casa):
    mid = _matricula(casa, **M)
    con = _con(casa)
    with con:
        con.execute("INSERT INTO ri_doi_remessas(competencia,situacao) VALUES ('2026-11','ENTREGUE')")
    with ligar_o_selador(casa):
        html = _lavrar(casa, mid, **formulario())
    assert "competência da DOI já foi entregue" in html
    assert _atos(casa,mid) == 0
    assert not con.execute("SELECT * FROM ri_ctp_itens WHERE matricula_id=?", (mid,)).fetchone()


def test_sem_necessidade_de_doi_exige_justificativa_no_registro(casa):
    mid = _matricula(casa, **M)
    sem = dict(modelo_codigo="",natureza_titulo="Hipoteca",teor="<p>Garantia hipotecária</p>",
               doi_operacao="fora", codigo_tj="16.22.2")
    assert "justifique" in _lavrar(casa,mid,**sem)
    assert _atos(casa,mid)==0
    with ligar_o_selador(casa):
        _lavrar(casa,mid,doi_justificativa="Garantia sem transmissão",**sem)
    assert _atos(casa,mid)==1
    item = _con(casa).execute("SELECT * FROM ri_ctp_itens WHERE matricula_id=?", (mid,)).fetchone()
    assert not item["incluir"] and json.loads(item["dados"])["justificativa_doi"]


def test_erro_no_item_desfaz_registro_e_partes(casa,monkeypatch):
    mid = _matricula(casa, **M)
    def falhar(bd, *args):
        bd.valor("SELECT 1/0")
    monkeypatch.setattr(trava, "guardar", falhar)
    html = _lavrar(casa,mid,**formulario())
    assert "não foi possível guardar os dados da DOI no banco" in html
    assert _atos(casa,mid)==0
    assert not _con(casa).execute("SELECT * FROM ri_partes WHERE matricula_id=?", (mid,)).fetchone()
