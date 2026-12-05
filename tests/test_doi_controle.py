"""O controle da DOI por declaração — gerada, no DOI-Web, entregue, ou parada.

O PEDIDO, em 04/12/2026: «o sistema precisa ter um controle das DOIs que foram
geradas e entregues e o que está pendente.»

O CASO QUE O TROUXE: a R-3 de uma compra e venda de janeiro, que nunca tinha
sido declarada. A tela não gerava a declaração (o título não diz a base do
ITBI nem o percentual de cada vendedor, e a tela não aceitava participação
«não consta»); ela foi montada fora da tela e gravada no DOI-Web, e o sistema
recusava o recibo porque o mês não tinha remessa. Estes testes refazem o caso
com dados de mentira: nenhum nome, CPF, matrícula ou valor daqui é real.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import doi_controle as DCTL
import notas_doi as NDOI
import ri_ctp
import ri_doi

SENHA = "Senha#12345"


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


# ================================================================ a regra

def test_o_recibo_se_acrescenta_e_nao_se_repete():
    assert DCTL.acrescentar(None, "111") == "111"
    assert DCTL.acrescentar("111", "222") == "111; 222"
    assert DCTL.acrescentar("111; 222", "222") == "111; 222", "o mesmo número entrou duas vezes"
    assert DCTL.acrescentar("111", "") == "111"
    assert DCTL.acrescentar("111", "333; 444") == "111; 333; 444"


def test_a_declaracao_so_anda_para_a_frente_e_entregue_e_o_fim():
    assert DCTL.pode_mudar(None, DCTL.GRAVADA)
    assert DCTL.pode_mudar(DCTL.GERADA, DCTL.IMPORTADA)
    assert DCTL.pode_mudar(DCTL.IMPORTADA, DCTL.ENTREGUE)
    assert DCTL.pode_mudar(DCTL.GRAVADA, DCTL.GRAVADA)
    assert not DCTL.pode_mudar(DCTL.GRAVADA, DCTL.IMPORTADA)
    assert not DCTL.pode_mudar(DCTL.ENTREGUE, DCTL.GRAVADA)
    assert DCTL.pode_mudar(DCTL.ENTREGUE, DCTL.ENTREGUE)
    # «pendente» e «pronta» se calculam dos atos; não se anotam
    assert not DCTL.pode_mudar(None, DCTL.PENDENTE_DADO)
    assert not DCTL.pode_mudar(None, DCTL.PRONTA)


# ------------------------------------------- participação «não consta»

def _parte(nome, pct):
    return {"nome": nome, "participacao": pct}


def test_o_lado_todo_nao_consta_passa():
    assert NDOI.conferir_participacoes(
        [_parte("UM", ri_ctp.NAO_CONSTA), _parte("DOIS", "nao consta")], "alienantes") == []


def test_o_vazio_continua_parando_e_diz_que_ha_nao_consta():
    p = NDOI.conferir_participacoes([_parte("UM", ""), _parte("DOIS", "")], "alienantes")
    assert p and "não consta" in p[0].motivo


def test_metade_com_numero_e_metade_nao_consta_para():
    p = NDOI.conferir_participacoes(
        [_parte("UM", "50"), _parte("DOIS", ri_ctp.NAO_CONSTA)], "alienantes")
    assert len(p) == 1 and "todas" in p[0].motivo


def test_o_arquivo_leva_o_indicador_e_nenhum_numero():
    reg = ri_ctp._pessoa({"id": 7, "documento_numero": "00000000191",
                          "participacao": ri_ctp.NAO_CONSTA}, {})
    assert reg["indicadorNaoConstaParticipacaoOperacao"] is True
    assert "participacao" not in reg


def test_o_nao_consta_marcado_na_tela_ganha_do_percentual_da_parte():
    """A parte do RI pode trazer um percentual antigo; o «não consta» que
    alguém marcou na tela é a decisão mais nova, e é ele que vale."""
    parte = {"id": 7, "documento_numero": "00000000191", "participacao": "100"}
    reg = ri_ctp._pessoa(parte, {"participacao_7": ri_ctp.NAO_CONSTA})
    assert reg["indicadorNaoConstaParticipacaoOperacao"] is True
    # sem a marca, vale o que havia
    assert ri_ctp._pessoa(parte, {})["participacao"] == 100.0


# ------------------------------------------- as declarações do mês

def _linha(chave, entra=False, incluir=True, problemas=(), origem="RI",
           matricula="1000", data="2026-01-20"):
    return {"chave": chave, "origem": origem, "rotulo": f"R-1/{matricula}",
            "matricula": matricula, "data": data, "entra": entra,
            "incluir": incluir, "problemas": [{"motivo": m} for m in problemas]}


def test_o_que_foi_anotado_ganha_do_que_se_calcula():
    """A declaração montada fora da tela deixa de estar «pendente de dado» no
    sistema quando o DOI-Web a recebeu."""
    linhas = [_linha("RI:1", problemas=["falta a base do ITBI"])]
    anotadas = [{"id": 1, "chave": "RI:1", "situacao": "GRAVADA", "controle": "9926",
                 "recibo": None, "entregue_em": None, "observacao": None}]
    [d] = DCTL.declaracoes("2026-01", linhas, anotadas, None, "2026-12-04")
    assert d["situacao"] == "GRAVADA" and d["controle"] == "9926"
    assert "entregar" in d["falta"] and d["com_quem"] == "titular"
    assert d["vencida"]


def test_parado_pronto_e_excluido():
    linhas = [_linha("RI:1", problemas=["falta a folha"]),
              _linha("RI:2", entra=True, matricula="2000"),
              _linha("RI:3", incluir=False, matricula="3000")]
    por = {d["chave"]: d for d in DCTL.declaracoes("2026-11", linhas, [], None, "2026-12-04")}
    assert por["RI:1"]["situacao"] == "PENDENTE_DADO"
    assert "falta a folha" in por["RI:1"]["falta"] and "CTP" in por["RI:1"]["com_quem"]
    assert por["RI:2"]["situacao"] == "PRONTA"
    assert "RI:3" not in por, "o ato tirado da DOI apareceu como declaração"
    assert not por["RI:1"]["vencida"]


def test_a_remessa_antiga_conta_so_o_que_estava_no_arquivo():
    """Remessa gerada antes deste controle: o que estava no arquivo está
    gerado, e o que não estava continua pronto."""
    conteudo = json.dumps({"declaracoes": [
        {"matricula": "0002000", "dataLavraturaRegistroAverbacao": "2026-01-20"}]})
    linhas = [_linha("RI:2", entra=True, matricula="2000"),
              _linha("RI:4", entra=True, matricula="4000")]
    remessa = {"situacao": "GERADA", "conteudo": conteudo, "recibo": None}
    por = {d["chave"]: d for d in DCTL.declaracoes("2026-01", linhas, [], remessa, "2026-12-04")}
    assert por["RI:2"]["situacao"] == "GERADA" and por["RI:2"]["pela_remessa"]
    assert por["RI:4"]["situacao"] == "PRONTA"


def test_a_declaracao_avulsa_aparece_mesmo_sem_ato_na_tela():
    anotadas = [{"id": 9, "chave": "AVULSA:R-5:1000", "origem": "AVULSA",
                 "rotulo": "R-5/1000", "matricula": "1000", "data_ato": "2026-01-02",
                 "situacao": "ENTREGUE", "controle": "1", "recibo": None,
                 "entregue_em": "2026-02-01", "observacao": None}]
    [d] = DCTL.declaracoes("2026-01", [], anotadas, None, "2026-12-04")
    assert d["origem"] == "AVULSA" and "recibo" in d["falta"]
    assert DCTL.em_aberto(d)
    d["recibo"] = "123"
    assert not DCTL.em_aberto(d)


def test_as_pendentes_vem_da_mais_atrasada_para_a_mais_folgada():
    por_mes = {
        "2026-11": DCTL.declaracoes("2026-11", [_linha("RI:1", problemas=["x"])], [], None, "2026-12-04"),
        "2026-01": DCTL.declaracoes("2026-01", [], [{
            "id": 1, "chave": "AVULSA:A:-", "origem": "AVULSA", "rotulo": "A",
            "situacao": "GRAVADA"}], None, "2026-12-04"),
    }
    assert [d["competencia"] for d in DCTL.pendentes(por_mes)] == ["2026-01", "2026-11"]


# ================================================================ a tela

@pytest.fixture()
def casa(cg_casa):
    db, c = cg_casa["db"], cg_casa["cliente"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    db.set_settings({"ri_cns": "000000", "ri_codigo_ibge": "2198765"})
    c.post("/login", data={"username": "mario", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return cg_casa


def _compra_e_venda(casa, data="2026-01-20", numero_matricula="9001",
                    participacoes=(None, None, "100")) -> int:
    """Uma compra e venda urbana de mentira: dois vendedores, um comprador."""
    con = sqlite3.connect(casa["banco"])
    with con:
        cur = con.execute(
            """INSERT INTO ri_matriculas (numero, livro, livro_norm, situacao, tipo_ficha,
                   cidade, uf, rural_urbano, area_valor, area_unidade, logradouro,
                   bairro, cep, numero_predial, inscricao_municipal, criado_em)
               VALUES (?, '2', '2', 'ATIVA', 'ESTRUTURADA', 'Cidade Exemplo', 'MA',
                       'URBANO', '300', 'm2', 'Rua Exemplo', 'Centro', '65000000',
                       '10', '0001', '2026-01-01T09:00')""", (numero_matricula,))
        mid = int(cur.lastrowid)
        cur = con.execute(
            """INSERT INTO ri_atos (matricula_id, tipo, numero, data_ato, natureza_titulo,
                   teor, teor_formato, cancelado, acervo, origem, hash_ato, hash_anterior,
                   lavrado_em)
               VALUES (?, 'R', 3, ?, 'Escritura pública de compra e venda',
                       '<p>R-3 – COMPRA E VENDA por escritura pública.</p>', 'html', 0, 0,
                       'MANUAL', 'h', NULL, ?)""", (mid, data, data + "T09:00"))
        aid = int(cur.lastrowid)
        for (papel, nome, doc), pct in zip(
                (("transmitente", "VENDEDOR UM EXEMPLO", "00000000191"),
                 ("transmitente", "VENDEDORA DOIS EXEMPLO", "00000000272"),
                 ("adquirente", "COMPRADOR EXEMPLO", "00000000353")), participacoes):
            con.execute("""INSERT INTO ri_partes (matricula_id, ato_id, papel, nome,
                               documento_numero, participacao)
                           VALUES (?,?,?,?,?,?)""", (mid, aid, papel, nome, doc, pct))
    con.close()
    return aid


def _ids_das_partes(casa, aid):
    con = sqlite3.connect(casa["banco"])
    try:
        return [r[0] for r in con.execute(
            "SELECT id FROM ri_partes WHERE ato_id=? ORDER BY id", (aid,))]
    finally:
        con.close()


def _salvar_ctp(casa, aid, competencia="2026-01", **extra):
    """Manda de volta o que a tela da CTP mostrou, mais o que se digitou."""
    c = casa["cliente"]
    html = c.get(f"/registro-imoveis/ctp?competencia={competencia}").get_data(as_text=True)
    campos = {"csrf_token": _token(html), "acao": "salvar", f"incluir_{aid}": "1"}
    for nome, valor in re.findall(rf'name="(i{aid}_[a-z0-9_]+)"[^>]*value="([^"]*)"', html):
        if "_nao_consta_" not in nome:
            campos[nome] = valor
    campos.update({f"i{aid}_operacao": "11", f"i{aid}_forma_pagamento": "11",
                   f"i{aid}_valor_operacao": "1000,00", f"i{aid}_data_negocio": "2026-01-10",
                   f"i{aid}_valor_base_itbi_nao_consta": "1", f"i{aid}_natureza_titulo": "2",
                   f"i{aid}_folha_ato": "1-1v"})
    campos.update(extra)
    r = c.post(f"/registro-imoveis/ctp?competencia={competencia}", data=campos)
    assert r.status_code in (200, 302)
    return html


def _tela(casa, competencia="2026-01"):
    return casa["cliente"].get(
        f"/registro-imoveis/doi?competencia={competencia}").get_data(as_text=True)


def _post(casa, competencia="2026-01", **dados):
    html = _tela(casa, competencia)
    return casa["cliente"].post(f"/registro-imoveis/doi?competencia={competencia}",
                                data={"csrf_token": _token(html), **dados},
                                follow_redirects=True)


def _anotadas(casa, competencia="2026-01"):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            "SELECT * FROM ri_doi_declaracoes WHERE competencia=? ORDER BY id", (competencia,))]
    finally:
        con.close()


def _remessa(casa, competencia="2026-01"):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    try:
        r = con.execute("SELECT * FROM ri_doi_remessas WHERE competencia=?",
                        (competencia,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def test_a_tela_da_ctp_mostra_a_participacao_e_aceita_nao_consta(casa):
    """O título não diz a fração de cada vendedor: marca-se «não consta», em
    vez de inventar 50% para cada um, e a declaração sai com o indicador."""
    aid = _compra_e_venda(casa)
    um, dois, comprador = _ids_das_partes(casa, aid)
    html = _salvar_ctp(casa, aid)
    assert f'name="i{aid}_participacao_{um}"' in html, "a tela da CTP não mostra a participação"
    assert f'name="i{aid}_participacao_nao_consta_{um}"' in html

    # sem a marca, a declaração para no percentual que falta
    assert "sem percentual de participação" in _tela(casa)

    _salvar_ctp(casa, aid, **{f"i{aid}_participacao_nao_consta_{um}": "1",
                              f"i{aid}_participacao_nao_consta_{dois}": "1"})
    tela = _tela(casa)
    assert "sem percentual de participação" not in tela
    # e a CTP devolve a caixa marcada, com o campo vazio
    ctp = casa["cliente"].get("/registro-imoveis/ctp?competencia=2026-01").get_data(as_text=True)
    assert re.search(rf'name="i{aid}_participacao_nao_consta_{um}"\s+value="1"\s+checked', ctp)

    resp = _post(casa, acao="gerar")
    dec = json.loads(resp.get_data(as_text=True))["declaracoes"][0]
    assert [a["indicadorNaoConstaParticipacaoOperacao"] for a in dec["alienantes"]] == [True, True]
    assert all("participacao" not in a for a in dec["alienantes"])
    assert dec["adquirentes"][0]["participacao"] == 100.0
    assert ri_doi.conferir_layout(dec) == []


def test_a_declaracao_feita_fora_da_tela_se_anota_e_recebe_recibo(casa):
    """O caso da R-3 de janeiro: parada na tela, montada à mão, gravada no
    DOI-Web. Agora se anota, aparece entre as pendentes, e o recibo entra
    mesmo sem remessa gerada pelo sistema."""
    aid = _compra_e_venda(casa)               # sem operação: fica parada
    assert _remessa(casa) is None
    html = _tela(casa)
    assert "pendente de dado" in html

    html = _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="GRAVADA",
                 controle="77726").get_data(as_text=True)
    assert "anotada como «gravada no DOI-Web»" in html
    [a] = _anotadas(casa)
    assert a["situacao"] == "GRAVADA" and a["controle"] == "77726" and a["origem"] == "RI"
    assert a["rotulo"] == "R-03/9001"

    # o painel de qualquer competência mostra a pendente, com prazo vencido e com quem
    outro_mes = _tela(casa, "2026-11")
    assert "Declarações em aberto, de todos os meses: " in outro_mes
    trecho = outro_mes[outro_mes.index('id="pendentes"'):]
    assert "R-03/9001" in trecho and "77726" in trecho and "vencido" in trecho
    assert "Assinador SERPRO" in trecho

    # o recibo da competência entra, sem remessa gerada, e a declaração acompanha
    html = _post(casa, acao="recibo", recibo="5550001111",
                 data_entrega="2026-12-01").get_data(as_text=True)
    assert "Recibo 5550001111 guardado" in html
    r = _remessa(casa)
    assert r["situacao"] == "ENTREGUE" and r["recibo"] == "5550001111" and not r["conteudo"]
    [a] = _anotadas(casa)
    assert a["situacao"] == "ENTREGUE" and a["recibo"] == "5550001111"
    assert a["entregue_em"] == "2026-12-01"
    assert 'id="pendentes"' not in _tela(casa, "2026-11"), "a entregue continuou pendente"


def test_sem_remessa_nem_declaracao_anotada_o_recibo_continua_recusado(casa):
    html = _post(casa, "2026-02", acao="recibo", recibo="123").get_data(as_text=True)
    assert "Não há remessa nem declaração anotada" in html
    assert _remessa(casa, "2026-02") is None


def test_o_recibo_novo_nao_apaga_o_antigo(casa):
    """A competência registrada aceitava um recibo só, e o segundo apagava o
    primeiro. Agora os dois ficam, e o mês continua entregue."""
    aid = _compra_e_venda(casa, participacoes=("50", "50", "100"))
    _salvar_ctp(casa, aid)
    assert _post(casa, acao="gerar").mimetype == "application/json"
    [a] = _anotadas(casa)
    assert a["situacao"] == "GERADA" and a["chave"] == f"RI:{aid}"
    assert a["arquivo_hash"] == _remessa(casa)["arquivo_hash"]

    _post(casa, acao="recibo", recibo="1111111111", protocolo="DOI-Web, 1 declaração")
    assert _remessa(casa)["recibo"] == "1111111111"
    [a] = _anotadas(casa)
    assert a["situacao"] == "ENTREGUE" and a["recibo"] == "1111111111"

    html = _post(casa, acao="recibo", recibo="2222222222",
                 protocolo="retificadora").get_data(as_text=True)
    assert "Os recibos anteriores continuam" in html
    r = _remessa(casa)
    assert r["recibo"] == "1111111111; 2222222222"
    assert r["protocolo"] == "DOI-Web, 1 declaração | retificadora"
    assert r["situacao"] == "ENTREGUE"
    # o mesmo número de novo não duplica
    _post(casa, acao="recibo", recibo="2222222222")
    assert _remessa(casa)["recibo"] == "1111111111; 2222222222"


def test_a_declaracao_nao_volta_e_o_controle_nao_se_troca(casa):
    aid = _compra_e_venda(casa)
    _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="GRAVADA", controle="100")
    html = _post(casa, acao="declaracao", chave=f"RI:{aid}",
                 situacao="IMPORTADA").get_data(as_text=True)
    assert "não volta" in html
    html = _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="GRAVADA",
                 controle="200").get_data(as_text=True)
    assert "já tem o número de controle 100" in html
    # o recibo da declaração também se acrescenta
    _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="ENTREGUE", recibo="A1",
          data_entrega="2026-12-02")
    _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="ENTREGUE", recibo="B2")
    [a] = _anotadas(casa)
    assert (a["situacao"], a["controle"], a["recibo"], a["entregue_em"]) == \
        ("ENTREGUE", "100", "A1; B2", "2026-12-02")


def test_a_declaracao_sem_ato_no_sistema_se_anota_por_extenso(casa):
    html = _post(casa, acao="declaracao", rotulo="R-7/8888", matricula="8888",
                 data_ato="2026-01-05", situacao="ENTREGUE", controle="31",
                 recibo="9990009990", data_entrega="2026-02-10").get_data(as_text=True)
    assert "R-7/8888: anotada como «entregue»" in html
    [a] = _anotadas(casa)
    assert a["origem"] == "AVULSA" and a["chave"] == "AVULSA:R-7-8888:8888"
    assert "R-7/8888" in _tela(casa)
    # sem dizer que ato é, não se anota
    html = _post(casa, acao="declaracao", situacao="GRAVADA").get_data(as_text=True)
    assert "Diga que ato é" in html


def test_gerar_de_novo_nao_rebaixa_o_que_ja_esta_no_doiweb(casa):
    aid = _compra_e_venda(casa, participacoes=("50", "50", "100"))
    _salvar_ctp(casa, aid)
    _post(casa, acao="gerar")
    _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="IMPORTADA", controle="42")
    _salvar_ctp(casa, aid, **{f"i{aid}_folha_ato": "2-2v"})
    _post(casa, acao="gerar", regerar="1")
    [a] = _anotadas(casa)
    assert a["situacao"] == "IMPORTADA" and a["controle"] == "42"
    html = _tela(casa)
    assert "não devem ser importadas de novo" in html and "controle 42" in html


def test_a_tela_da_escritura_aceita_nao_consta():
    fonte = (RAIZ / "templates" / "notas_ato.html").read_text(encoding="utf-8")
    assert 'name="participacao_nao_consta_{{ d.p.id }}"' in fonte


# ------------------------------- o início da obrigação desta titularidade

def test_o_mes_anterior_ao_inicio_da_obrigacao_nao_se_cobra():
    """O ato de antes do início da obrigação é da titularidade anterior:
    continua à vista no mês dele, com a situação que tiver, mas não é
    pendência de ninguém aqui."""
    anotadas = [{"id": 1, "chave": "RI:1", "situacao": "GRAVADA", "controle": "7"}]
    [d] = DCTL.declaracoes("2026-01", [_linha("RI:1")], anotadas, None, "2026-12-04",
                           desde="2026-03")
    assert d["fora_do_periodo"] and d["situacao"] == "GRAVADA"
    assert d["com_quem"] == "titularidade anterior" and "03/2026" in d["falta"]
    assert not DCTL.em_aberto(d)
    assert DCTL.pendentes({"2026-01": [d]}) == []
    # do início em diante, cobra como sempre
    [d] = DCTL.declaracoes("2026-03", [_linha("RI:1")], anotadas, None, "2026-12-04",
                           desde="2026-03")
    assert not d["fora_do_periodo"] and DCTL.em_aberto(d)


def test_o_inicio_da_obrigacao_e_mes_e_ano():
    assert DCTL.valida_competencia("2026-03") == "2026-03"
    for ruim in ("", "2026-13", "03/2026", "2026-3", None):
        assert DCTL.valida_competencia(ruim) is None


def test_o_inicio_da_obrigacao_tira_o_mes_antigo_das_pendentes(casa):
    aid = _compra_e_venda(casa)
    _post(casa, acao="declaracao", chave=f"RI:{aid}", situacao="GRAVADA", controle="77726")
    assert 'id="pendentes"' in _tela(casa, "2026-11")

    html = _post(casa, "2026-11", acao="obrigacao_desde",
                 obrigacao_desde="2026-03").get_data(as_text=True)
    assert "conta a partir de 2026-03" in html
    tela = _tela(casa, "2026-11")
    assert 'id="pendentes"' not in tela, "o mês de antes do início continuou cobrado"
    assert "03/2026" in tela
    # no mês dele a declaração continua à vista, e diz de quem é
    mes = _tela(casa, "2026-01")
    trecho = mes[mes.index('id="declaracoes"'):]
    assert "R-03/9001" in trecho and "titularidade anterior" in trecho

    # formato errado não grava; vazio tira o corte
    html = _post(casa, "2026-11", acao="obrigacao_desde",
                 obrigacao_desde="03/2026").get_data(as_text=True)
    assert "AAAA-MM" in html
    _post(casa, "2026-11", acao="obrigacao_desde", obrigacao_desde="")
    assert 'id="pendentes"' in _tela(casa, "2026-11")


def test_so_o_administrador_muda_o_inicio_da_obrigacao(casa):
    db, c = casa["db"], casa["cliente"]
    db.create_user("gerente", "GERENTE EXEMPLO", SENHA, "MANAGER")
    c.post("/logout", data={"csrf_token": _token(_tela(casa))})
    c.post("/login", data={"username": "gerente", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    html = _tela(casa, "2026-11")
    assert 'name="obrigacao_desde"' not in html
    html = _post(casa, "2026-11", acao="obrigacao_desde",
                 obrigacao_desde="2026-03").get_data(as_text=True)
    assert "Só o administrador" in html
    assert not (db.get_setting("doi_obrigacao_desde", "") or "")
