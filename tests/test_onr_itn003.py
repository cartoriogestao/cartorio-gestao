"""O arquivo mensal da ITN 003 do ONR: o leiaute oficial, o que vai pelo Anexo III e o que fica de fora.

O risco que estes testes defendem: sair arquivo que o Mapa recusa, sair ato que o Anexo III não pede
(hipoteca, urbano comum), ou sair campo que ninguém escreveu — o gerador não completa nada sozinho.
Os dados são fictícios.
"""
from __future__ import annotations

import json

import pytest

import onr_itn003 as ITN
import onr_itn003_mes as MES
import onr_itn003_schema as S
import onr_ir_json as J
from bd_nativo import banco

CASA = J.Serventia(cns="000000", uf="SP", uf_codigo=35, municipios={"cidade exemplo": 3500001})
CAR = "SP-3500001-" + "A1B2C3D4" * 4
SNCR = "9500000000001"

# ------------------------------------------------------------------ o schema oficial


def test_os_schemas_sao_os_do_onr_byte_a_byte():
    for tipo in (S.URBANO, S.RURAL):
        assert S.sha256_do_schema(tipo) == S.SHA256_DOS_SCHEMAS[tipo]
        assert S.schema(tipo)["properties"]["version"]["const"] == "1.3.0"


def test_o_schema_editado_deixa_de_ser_o_do_onr(monkeypatch):
    S.schema.cache_clear()
    monkeypatch.setitem(S.SHA256_DOS_SCHEMAS, S.URBANO, "0" * 64)
    with pytest.raises(S.SchemaDesconhecido):
        S.schema(S.URBANO)


def test_o_validador_recusa_palavra_que_nao_sabe_conferir():
    with pytest.raises(S.SchemaDesconhecido):
        S._conferir_palavras({"type": "object", "properties": {"x": {"$ref": "#/y"}}}, "#")


def test_o_validador_segue_o_json_e_nao_o_python():
    assert S.erros(True, {"type": "number"})  # booleano não é número
    assert not S.erros(2, {"type": "number", "const": 2.0})
    assert S.erros(1, {"const": True})
    assert S.erros("123\n", {"type": "string", "pattern": "^\\d+$"})  # «$» é o fim do texto
    assert not S.erros(None, {"anyOf": [{"type": "string"}, {"type": "null"}]})
    assert S.erros({"a": 1}, {"type": "object", "properties": {}, "additionalProperties": False})
    assert S.erros({}, {"type": "object", "required": ["a"]})


def test_o_erro_do_anyof_aponta_o_caso_que_o_arquivo_tentou():
    no = {"anyOf": [
        {"type": "object", "properties": {"decisao_jud": {"const": True}}, "required": ["decisao_jud"]},
        {"type": "object", "properties": {"cif": {"type": "string"}, "x": {"type": "number"}}, "required": ["cif", "x"]},
    ]}
    erro = S.erros({"cif": None, "x": 1}, no)[0]
    assert "cif" in erro and "decisao_jud" not in erro


# ------------------------------------------------------------------ o Anexo III


@pytest.mark.parametrize("tipo, natureza, esperado", [
    ("R", "COMPRA E VENDA", (ITN.TRANSMISSAO, 1, None)),
    ("R", "Doação com reserva", (ITN.TRANSMISSAO, 6, None)),
    ("R", "FORMAL DE PARTILHA — INVENTÁRIO", (ITN.TRANSMISSAO, 9, None)),
    ("R", "ALIENAÇÃO FIDUCIÁRIA EM GARANTIA", (ITN.ALTERACAO_DA_RELACAO, None, None)),
    ("AV", "DESMEMBRAMENTO", (ITN.ALTERACAO_DO_IMOVEL, None, 4)),
    ("AV", "ENCERRAMENTO DE OFÍCIO DA MATRÍCULA", (ITN.OUTRO, None, None)),
    ("AV", "CLÁUSULA DE INCOMUNICABILIDADE", (ITN.OUTRO, None, None)),
])
def test_o_que_o_anexo_iii_pede_e_o_codigo_do_manual(tipo, natureza, esperado):
    c = ITN.classificar(tipo, natureza, "", tipo_imovel=ITN.RURAL)
    assert (c.ato, c.alteracao_titularidade, c.alteracao_imovel) == esperado


@pytest.mark.parametrize("tipo, natureza", [
    ("R", "HIPOTECA EM GARANTIA DE CÉDULA"),
    ("AV", "Cancelamento de Alienação Fiduciária"),
    ("AV", "CANCELAMENTO DE HIPOTECA"),
    ("AV", "Averbação de Indisponibilidade de Bens"),
    ("AV", "LEVANTAMENTO DE PENHORA (cancela a AV-3)"),
    ("AV", "NOTÍCIA DE PENHOR RURAL"),
])
def test_a_nota_do_anexo_iii_tira_garantia_e_constricao(tipo, natureza):
    c = ITN.classificar(tipo, natureza, "", tipo_imovel=ITN.RURAL)
    assert not c.vai and "Anexo III" in c.fora


def test_o_urbano_comum_nao_vai_e_o_da_uniao_vai_para_pessoa():
    assert "União" in ITN.classificar("R", "COMPRA E VENDA", "", tipo_imovel=ITN.URBANO).fora
    assert ITN.parece_da_uniao("TRANSPORTE DO AFORAMENTO")
    assert ITN.classificar("R", "COMPRA E VENDA", "", tipo_imovel=ITN.URBANO, uniao=True).vai


@pytest.mark.parametrize("tipo, natureza", [
    ("R", "TÍTULO DE DOMÍNIO sob Condições Resolutivas (INCRA)"),
    ("R", "LEGITIMAÇÃO FUNDIÁRIA - REURB-E"),
    ("AV", "DESTAQUE DE ÁREA E ABERTURA DE MATRÍCULA"),
    ("AV", "CERTIFICAÇÃO DO GEORREFERENCIAMENTO - SIGEF/INCRA"),
    ("R", ""),
])
def test_o_que_o_manual_nao_resolve_sem_ler_o_titulo_vai_para_pessoa(tipo, natureza):
    c = ITN.classificar(tipo, natureza, "", tipo_imovel=ITN.RURAL)
    assert not c.vai and not c.fora and c.pessoa


# ------------------------------------------------------------------ o item


def _matricula(**mudar):
    m = {"id": 1, "numero": "123", "complemento": "", "cnm": "000000.2.0000123-00", "data_abertura": "2001-02-03",
         "situacao": "ATIVA", "encerrada": 0, "rural_urbano": "R", "logradouro": "Fazenda Boa Vista",
         "cidade": "Cidade Exemplo", "uf": "SP", "cep": "", "car": CAR, "incra": "950.000.000.000-1",
         "nirf": "", "ccir": "", "sigef": "", "area_valor": "10,5000", "area_unidade": "ha", "teor": ""}
    m.update(mudar)
    return m


ATO = {"id": 7, "tipo": "R", "numero": 4, "data_ato": "2026-03-17", "natureza_titulo": "COMPRA E VENDA",
       "protocolo": "11.454", "teor": ""}
PARTES = [
    {"id": 70, "nome": "Vendedor Exemplo", "documento_numero": "529.982.247-25", "papel": "transmitente",
     "qualificacao": "brasileiro, solteiro", "participacao": "100"},
    {"id": 71, "nome": "Compradora Exemplo", "documento_numero": "111.444.777-35", "papel": "adquirente",
     "qualificacao": "brasileira", "participacao": "100"},
]
COMPLETO = {"ato": {}, "partes": {"70": {"estado_civil": 1}, "71": {"estado_civil": 2, "regime_bens": 1}}}


def _montar(ato=ATO, m=None, partes=PARTES, donos=(), complemento=COMPLETO, textos=()):
    m = m or _matricula()
    classe = ITN.classificar(ato["tipo"], ato.get("natureza_titulo"), ato.get("teor"), tipo_imovel=ITN.RURAL)
    return ITN.montar_item(ato, m, partes, donos, CASA, classe=classe, textos_da_matricula=textos,
                           complemento=complemento)


def test_a_compra_e_venda_rural_completa_sai_valida_no_leiaute_oficial():
    r = _montar()
    assert r.faltas == [] and r.item is not None
    item = r.item
    assert (item["tipo_imovel"], item["motivo_envio"], item["ato"], item["alteracao_titularidade"]) == (2, 1, 4, 1)
    assert (item["numero_ato"], item["data_ato"], item["protocolo_prenotacao"]) == ("R.4", "17/03/2026", 11454)
    assert item["cod_sncr"] == SNCR and item["car"] == CAR
    assert item["area_terreno_total"] == {"valor": 10.5, "unidade": ITN.HECTARE}
    vendedor, compradora = item["dados_pessoa"]
    assert (vendedor["condicao_parte"], vendedor["relacao_juridica"]) == (ITN.ALIENANTE, None)
    assert (compradora["condicao_parte"], compradora["relacao_juridica"]) == (ITN.ADQUIRENTE, ITN.PROPRIETARIO)
    assert compradora["data_inicio_rel_juridica"] == "17/03/2026" and compradora["cpf_cnpj"] == "11144477735"
    conteudo = ITN.arquivo_json([item], CASA)
    doc = json.loads(conteudo)
    assert doc["version"] == "1.3.0" and doc["cns"] == "000000"
    assert ITN.conferir_documento(doc) == []
    # O valor e o imposto o sistema não guarda: vão vazios, com aviso, e não inventados.
    assert item["valor_transacao"] is None and any("valor da transação" in a for a in r.avisos)


def test_sem_o_que_a_pessoa_nao_disse_o_ato_nao_sai_e_diz_o_campo():
    r = _montar(complemento=None)
    assert r.item is None
    assert any("estado civil" in f for f in r.faltas)
    assert r.precisa["partes"]["70"] >= {"estado_civil"}
    assert "regime_bens" in r.precisa["partes"]["71"]


def test_casado_sem_regime_nao_sai():
    r = _montar(complemento={"partes": {"70": {"estado_civil": 1}, "71": {"estado_civil": 2}}})
    assert r.item is None and any("regime de bens" in f for f in r.faltas)


def test_o_car_vem_da_ficha_ou_de_um_valor_so_no_teor():
    sem = _matricula(car="")
    assert any("CAR não consta" in f for f in _montar(m=sem).faltas)
    teor_com_um = f"<p>Imóvel com CAR nº {CAR[:11]}{CAR[11:15]}.{CAR[15:19]}{CAR[19:]}.</p>"
    r = _montar(m=sem, textos=[teor_com_um])
    assert r.item is not None and r.item["car"] == CAR and "CAR lido do teor" in r.avisos
    outro = "SP-3500001-" + "F" * 32
    r = _montar(m=sem, textos=[f"CAR {CAR} e CAR {outro}"])
    assert r.item is None and any("2 CAR diferentes" in f for f in r.faltas)


def test_o_rural_sem_codigo_sncr_nao_sai():
    r = _montar(m=_matricula(incra=""))
    assert r.item is None and "cod_sncr" in r.precisa["ato"]


def test_o_complemento_classifica_o_que_a_tabela_nao_classifica():
    ato = dict(ATO, natureza_titulo="TÍTULO DE DOMÍNIO sob Condições Resolutivas (INCRA)")
    assert _montar(ato=ato).item is None
    comp = {"ato": {"ato": ITN.TRANSMISSAO, "alteracao_titularidade": 17}, "partes": COMPLETO["partes"]}
    r = _montar(ato=ato, complemento=comp)
    assert r.item is not None and r.item["alteracao_titularidade"] == 17


def test_averbacao_leva_os_donos_atuais_com_a_data_da_aquisicao():
    ato = {"id": 8, "tipo": "AV", "numero": 5, "data_ato": "2026-04-01", "natureza_titulo": "CLÁUSULA DE INALIENABILIDADE"}
    dono = dict(PARTES[1], data_aquisicao="2020-05-06")
    r = _montar(ato=ato, partes=[], donos=[dono], complemento={"partes": {"71": {"estado_civil": 1}}})
    assert r.faltas == [] and r.item["ato"] == ITN.OUTRO
    assert r.item["dados_pessoa"][0]["data_inicio_rel_juridica"] == "06/05/2020"
    sem_dono = _montar(ato=ato, partes=[], donos=[], complemento={})
    assert any("nenhuma pessoa" in f for f in sem_dono.faltas)


AVERBACAO = {"id": 8, "tipo": "AV", "numero": 5, "data_ato": "2026-04-01",
             "natureza_titulo": "CLÁUSULA DE INALIENABILIDADE"}


def test_o_mesmo_dono_em_varias_linhas_vai_uma_vez_so():
    # O sistema grava uma linha de ri_partes por ato; o Mapa recusa o CPF repetido.
    linhas = [dict(PARTES[1], id=71, participacao="", data_aquisicao="2021-07-08"),
              dict(PARTES[1], id=75, participacao="100", data_aquisicao="2019-01-02"),
              dict(PARTES[1], id=79, participacao="", data_aquisicao="2024-03-04", documento_numero="11144477735")]
    r = _montar(ato=AVERBACAO, partes=[], donos=linhas, complemento={"partes": {"79": {"estado_civil": 1}}})
    assert r.faltas == [], r.faltas
    [pessoa] = r.item["dados_pessoa"]
    assert pessoa["data_inicio_rel_juridica"] == "02/01/2019"  # a mais antiga
    assert pessoa["percentual"] == 100 and pessoa["estado_civil"] == 1
    # Quem falta fica no id da primeira linha, e o modelo diz quais linhas são a mesma pessoa.
    sem = _montar(ato=AVERBACAO, partes=[], donos=linhas, complemento={})
    assert set(sem.precisa["partes"]) == {"71"}


def test_linhas_do_mesmo_dono_que_se_contradizem_nao_saem():
    a = dict(PARTES[1], id=71, participacao="50", data_aquisicao="2021-07-08")
    b = dict(PARTES[1], id=75, participacao="100", data_aquisicao="2019-01-02")
    r = _montar(ato=AVERBACAO, partes=[], donos=[a, b], complemento={"partes": {"71": {"estado_civil": 1}}})
    assert r.item is None and any("percentuais diferentes" in f for f in r.faltas)
    # O percentual do complemento resolve: não se soma nem se escolhe.
    ok = _montar(ato=AVERBACAO, partes=[], donos=[a, b],
                 complemento={"partes": {"71": {"estado_civil": 1, "percentual": 100}}})
    assert ok.faltas == [] and ok.item["dados_pessoa"][0]["percentual"] == 100
    briga = _montar(ato=AVERBACAO, partes=[], donos=[a, b],
                    complemento={"partes": {"71": {"estado_civil": 1, "percentual": 100}, "75": {"estado_civil": 2}}})
    assert any("estado_civil diferente" in f for f in briga.faltas)
    outro_nome = _montar(ato=AVERBACAO, partes=[], donos=[a, dict(b, nome="Outra Pessoa")],
                         complemento={"partes": {"71": {"estado_civil": 1, "percentual": 100}}})
    assert any("nomes diferentes" in f for f in outro_nome.faltas)


def test_pessoa_juridica_nao_tem_estado_civil_nem_e_estrangeira():
    banco_pj = {"id": 72, "nome": "Banco Exemplo S.A.", "documento_numero": "00.000.010/0001-27", "papel": "credor",
                "participacao": "100"}
    ato = dict(ATO, natureza_titulo="ALIENAÇÃO FIDUCIÁRIA EM GARANTIA")
    devedor = dict(PARTES[1], papel="devedor fiduciante")
    r = _montar(ato=ato, partes=[devedor, banco_pj], complemento={"partes": {"71": {"estado_civil": 1}}})
    assert r.faltas == [], r.faltas
    pj = r.item["dados_pessoa"][1]
    assert (pj["estado_civil"], pj["estrangeiro"], pj["relacao_juridica"]) == (7, False, ITN.FIDUCIARIO)


def test_as_regras_do_mapa_que_o_schema_nao_cobre():
    item = _montar().item
    gemeo = json.loads(json.dumps(item))
    gemeo["dados_pessoa"][1]["cpf_cnpj"] = gemeo["dados_pessoa"][0]["cpf_cnpj"]
    assert any("mesmo CPF/CNPJ" in e for e in ITN.regras_do_mapa([gemeo]))
    sem_car = dict(item, car=None)
    assert any("CAR obrigatório" in e for e in ITN.regras_do_mapa([sem_car]))
    data_que_nao_existe = dict(item, data_ato="31/02/2026")
    assert any("calendário" in e for e in ITN.regras_do_mapa([data_que_nao_existe]))


def test_arquivo_sem_ato_nao_sai():
    with pytest.raises(ITN.ArquivoInvalido):
        ITN.arquivo_json([], CASA)
    with pytest.raises(ITN.ArquivoInvalido):
        ITN.arquivo_json([dict(_montar().item, cnm="123")], CASA)


def test_o_complemento_so_acrescenta_campos_conhecidos():
    atos, partes = MES.ler_complemento({"atos": {"7": {"_matricula": "123", "car": None, "cod_sncr": SNCR}},
                                        "partes": {"70": {"_nome": "x", "estado_civil": None}}})
    assert atos == {"7": {"cod_sncr": SNCR}} and partes == {}
    with pytest.raises(ValueError):
        MES.ler_complemento({"partes": {"70": {"cpf_cnpj": "123"}}})


# ------------------------------------------------------------------ a competência, com banco


CONFIG = {"ri_cns": "000000", "ri_uf": "SP", "ri_cidade": "Cidade Exemplo", "ibge_uf": "35", "ibge_municipio": "00001"}


def _inserir(db, tabela, **campos):
    nomes = ", ".join(campos)
    marcas = ", ".join(["%s"] * len(campos))
    return db.valor(f"INSERT INTO {tabela} ({nomes}) VALUES ({marcas}) RETURNING id", list(campos.values()))


def _ficha(db, numero, **mudar):
    campos = dict(numero=str(numero), livro="2", livro_norm="2", tipo_ficha="ESTRUTURADA", situacao="ATIVA",
                  rural_urbano="R", logradouro="Fazenda Boa Vista", cidade="Cidade Exemplo", uf="SP",
                  cnm=f"000000.2.{int(numero):07d}-00", data_abertura="2001-02-03", car=CAR,
                  incra="950.000.000.000-1", area_valor="10", area_unidade="ha", teor="", encerrada=0,
                  origem="TESTE", criado_em="2026-01-01 10:00:00")
    campos.update(mudar)
    return _inserir(db, "ri_matriculas", **campos)


def _ato(db, matricula_id, tipo, numero, data, natureza, **mudar):
    campos = dict(matricula_id=matricula_id, tipo=tipo, numero=numero, data_ato=data, natureza_titulo=natureza,
                  teor="", origem="TESTE", hash_ato=f"h{matricula_id}{tipo}{numero}", lavrado_em=data)
    campos.update(mudar)
    return _inserir(db, "ri_atos", **campos)


@pytest.fixture
def casa(cg_casa_logada):
    cg_casa_logada["db"].set_settings(CONFIG)
    return cg_casa_logada


def test_a_competencia_separa_o_que_vai_o_que_falta_e_o_que_nao_vai(casa):
    db = casa["db"]
    with db.transaction() as con:
        b = banco(con)
        b.escrever("CREATE TABLE IF NOT EXISTS onr_ir_fichas_fora (numero TEXT PRIMARY KEY, motivo TEXT NOT NULL, "
                   "por TEXT NOT NULL, em TEXT NOT NULL)")
        boa = _ficha(b, 101)
        a1 = _ato(b, boa, "R", 3, "2026-03-17", "COMPRA E VENDA")
        for pid, (nome, doc, papel) in enumerate((("Vendedor Exemplo", "52998224725", "transmitente"),
                                                  ("Compradora Exemplo", "11144477735", "adquirente"))):
            _inserir(b, "ri_partes", matricula_id=boa, ato_id=a1, nome=nome, documento_numero=doc, papel=papel,
                     qualificacao="brasileiro(a)", participacao="100")
        _ato(b, boa, "R", 4, "2026-03-20", "HIPOTECA CEDULAR")
        _ato(b, boa, "R", 5, "2026-04-01", "COMPRA E VENDA")  # outro mês
        urbana = _ficha(b, 102, rural_urbano="U")
        _ato(b, urbana, "R", 2, "2026-03-05", "COMPRA E VENDA")
        de_fora = _ficha(b, 103)
        _ato(b, de_fora, "AV", 1, "2026-03-06", "CLÁUSULA DE INALIENABILIDADE")
        b.escrever("INSERT INTO onr_ir_fichas_fora (numero, motivo, por, em) VALUES ('103', 'outro município', 't', 'x')")
        sem_selo = _ficha(b, 104, origem="MANUAL", data_abertura="2026-03-10")
        _ato(b, sem_selo, "R", 1, "2026-03-10", "COMPRA E VENDA")
        recusado = _ficha(b, 105)
        _ato(b, recusado, "AV", 1, "2026-03-11", "CLÁUSULA", cancelado=1, motivo_cancelamento="selo recusado")
    with db.connect() as con:
        ids = [str(r["id"]) for r in banco(con).ler("SELECT id FROM ri_partes ORDER BY id")]
        sem_complemento = MES.competencia(con, 2026, 3)
        completo = MES.competencia(con, 2026, 3, complemento={"partes": {
            ids[0]: {"estado_civil": 1}, ids[1]: {"estado_civil": 1}}})

    assert sem_complemento.itens == []
    pend = {p["matricula"]: p["motivos"] for p in sem_complemento.pendentes}
    assert "estado civil" in pend["101"]
    assert set(sem_complemento.a_completar["partes"]) == set(ids)
    fora = {(p["matricula"], p["ato"]): p["motivos"] for p in sem_complemento.fora}
    assert "Anexo III" in fora[("101", "R.4")]
    assert "União" in fora[("102", "R.2")]
    assert "circunscrição" in fora[("103", "Av.1")]
    assert "selo da abertura" in fora[("104", "R.1")] and "selo da abertura" in fora[("104", "abertura")]
    assert "não foi praticado" in fora[("105", "Av.1")]
    assert ("101", "R.5") not in fora and all(p["matricula"] != "101" or p["ato"] != "R.5" for p in sem_complemento.pendentes)

    assert [i["numero_ato"] for i in completo.itens] == ["R.3"]
    assert ITN.conferir_documento(ITN.documento(completo.itens, CASA)) == []


def test_o_modelo_do_complemento_diz_quais_linhas_sao_o_mesmo_dono(casa):
    db = casa["db"]
    with db.transaction() as con:
        b = banco(con)
        b.escrever("CREATE TABLE IF NOT EXISTS onr_ir_fichas_fora (numero TEXT PRIMARY KEY, motivo TEXT NOT NULL, "
                   "por TEXT NOT NULL, em TEXT NOT NULL)")
        ficha = _ficha(b, 106)
        compra = _ato(b, ficha, "R", 1, "2020-05-06", "COMPRA E VENDA")
        _ato(b, ficha, "AV", 2, "2026-03-17", "CLÁUSULA DE INALIENABILIDADE")
        for doc in ("11144477735", "111.444.777-35"):  # uma linha por ato, o mesmo dono
            _inserir(b, "ri_partes", matricula_id=ficha, ato_id=compra, nome="Compradora Exemplo",
                     documento_numero=doc, papel="adquirente", proprietario_ativo=1, participacao="100")
    with db.connect() as con:
        ids = [str(r["id"]) for r in banco(con).ler("SELECT id FROM ri_partes ORDER BY id")]
        c = MES.competencia(con, 2026, 3)
    assert list(c.a_completar["partes"]) == [ids[0]]
    assert c.a_completar["partes"][ids[0]]["_mesma_pessoa_nas_partes"] == [ids[1]]
