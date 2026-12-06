"""O que a DOI de 11/2026 achou no Registro de Imóveis — pedido do titular, 04/12/2026.

«Garanta que esses erros não aconteçam mais. Inclusive a revisão por IA deve ver isso.»

1. Registro de transmissão lavrado com o cadastro da matrícula vazio ou errado: rural
   tratado como urbano, sem área, INCRA nem município; urbana com a área igual à frente.
2. A partilha do inventário saía como 70 (separação/divórcio), e não 69.
3. A data do negócio saía com a data do registro, e não a do título.
4. A matrícula encerrada no mês (transporte para a nova) deixava o ato sem endereço.
5. A revisão por IA não via nada disso.

Tudo aqui é fictício: números de matrícula, nomes, endereços e datas inventados.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import ri_ctp as CTP  # noqa: E402

SENHA = "Senha#12345"

URBANA_COMPLETA = {"numero": "9001", "rural_urbano": "URBANO", "cidade": "CIDADE EXEMPLO",
                   "uf": "MA", "logradouro": "RUA EXEMPLO", "bairro": "CENTRO",
                   "cep": "65000-000", "area_valor": "360,00", "area_unidade": "m2"}
RURAL_COMPLETA = {"numero": "9002", "rural_urbano": "RURAL", "cidade": "CIDADE EXEMPLO",
                  "uf": "MA", "incra": "0000000000000", "descricao_perimetro": "GLEBA EXEMPLO",
                  "area_valor": "12,5000", "area_unidade": "ha"}


# ------------------------------------------------------------ 2. a operação da partilha

@pytest.mark.parametrize("ato", [
    {"modelo_codigo": "R-PARTILHA",
     "teor": "<p>Por força da escritura pública de inventário e partilha lavrada em …</p>"},
    {"modelo_codigo": "R-PARTILHA", "teor": "coube aos herdeiros do espólio de FULANO …"},
    {"natureza_titulo": "Partilha", "teor": "formal de partilha extraído do arrolamento"},
])
def test_a_partilha_do_inventario_e_69(ato):
    assert CTP.operacao_sugerida(ato)[0] == "69"


@pytest.mark.parametrize("ato", [
    {"modelo_codigo": "R-PARTILHA",
     "teor": "da escritura pública de divórcio; os bens havidos por herança não se comunicam"},
    {"modelo_codigo": "R-PARTILHA", "teor": "partilha dos bens do casal"},
])
def test_a_partilha_do_divorcio_continua_70(ato):
    assert CTP.operacao_sugerida(ato)[0] == "70"


def test_a_compra_e_venda_nao_muda():
    assert CTP.operacao_sugerida({"modelo_codigo": "R-COMPRA-VENDA",
                                  "teor": "inventário"})[0] == "11"


# ------------------------------------------------------------ 3. a data do negócio

@pytest.mark.parametrize("teor, data", [
    ("Protocolo de 30/11/2026. Pela escritura pública lavrada em 12/11/2026, no Livro 9",
     "2026-11-12"),
    ("do formal de partilha expedido em 5 de março de 2026 nos autos", "2026-03-05"),
    ("instrumento particular datado de 1º de outubro de 2026", "2026-10-01"),
])
def test_a_data_do_negocio_e_a_do_titulo(teor, data):
    assert CTP.data_do_titulo(teor) == data


def test_sem_data_do_titulo_nao_inventa():
    assert CTP.data_do_titulo("Protocolo nº 1, de 30/11/2026.") == ""
    assert CTP.data_do_titulo("lavrada em 31/02/2026") == ""


# ------------------------------------------------------------ 1. o cadastro

def test_o_cadastro_completo_passa():
    assert CTP.faltas_do_cadastro(URBANA_COMPLETA) == []
    assert CTP.faltas_do_cadastro(RURAL_COMPLETA) == []


def test_o_cadastro_vazio_nao_vira_urbano():
    faltas = CTP.faltas_do_cadastro({"numero": "9003"})
    assert "o cadastro não diz se o imóvel é rural ou urbano" in faltas
    assert "município do imóvel não identificado" in faltas
    assert "área do imóvel não informada" in faltas
    assert not any("logradouro" in f for f in faltas), "tratou o imóvel como urbano"


def test_o_rural_sem_incra_para():
    faltas = CTP.faltas_do_cadastro(dict(RURAL_COMPLETA, incra=None))
    assert faltas == ["imóvel rural sem código do INCRA"]


def test_o_urbano_sem_endereco_para():
    faltas = CTP.faltas_do_cadastro(dict(URBANA_COMPLETA, logradouro="", bairro="", cep=""))
    assert faltas == ["imóvel urbano sem logradouro", "imóvel urbano sem bairro",
                      "imóvel urbano sem CEP"]


def test_o_cib_com_tamanho_errado_para():
    assert CTP.faltas_do_cadastro(dict(URBANA_COMPLETA, cib="123")) == [
        "o CIB do imóvel não tem oito caracteres"]


def test_a_area_igual_a_frente_avisa():
    m = dict(URBANA_COMPLETA, area_valor="11",
             descricao_perimetro="terreno medindo 11,00 m de frente por 30,00 m de fundos")
    avisos = CTP.avisos_do_cadastro(m)
    assert any("igual à medida da frente" in a for a in avisos)
    assert any("menor que 20 m²" in a for a in avisos)
    assert CTP.avisos_do_cadastro(URBANA_COMPLETA) == []
    assert CTP.avisos_do_cadastro(dict(RURAL_COMPLETA, area_valor="8")) == []


# ------------------------------------------------------------ 4. a matrícula transportada

def test_a_matricula_encerrada_le_o_endereco_da_nova():
    encerrada = {"numero": "9004", "encerrada": 1, "logradouro": "", "bairro": None,
                 "cep": "", "cidade": "CIDADE EXEMPLO"}
    nova = {"logradouro": "RUA NOVA EXEMPLO", "bairro": "BAIRRO EXEMPLO", "cep": "65000-001",
            "cidade": "OUTRA CIDADE"}
    m = CTP.cadastro_para_a_ctp(encerrada, nova, {})
    assert (m["logradouro"], m["bairro"], m["cep"]) == ("RUA NOVA EXEMPLO", "BAIRRO EXEMPLO",
                                                        "65000-001")
    assert m["cidade"] == "CIDADE EXEMPLO", "o que a matrícula tem não se troca"
    # o endereço digitado no próprio ato vence os dois
    m = CTP.cadastro_para_a_ctp(encerrada, nova, {"logradouro": "AVENIDA DIGITADA"})
    assert m["logradouro"] == "AVENIDA DIGITADA"


# ------------------------------------------------------------ 5. a revisão por IA

def test_a_instrucao_da_revisao_cobra_a_doi_e_a_ctp():
    import revisao_previa as RV
    for trecho in ("CONFERÊNCIA FIXA DA DOI/CTP", "inventário é 69", "falecido",
                   "data do negócio", "ITCMD", "cadastro do imóvel"):
        assert trecho in RV.INSTRUCAO, trecho


# ------------------------------------------------------------ na casa

def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


@pytest.fixture()
def casa(cg_casa):
    cg_casa["db"].create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    cg_casa["db"].set_settings({"ri_cns": "000000", "ri_codigo_ibge": "2198765"})
    c = cg_casa["cliente"]
    c.post("/login", data={"username": "mario", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return cg_casa


def _con(casa):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    return con


def _matricula(casa, **campos) -> int:
    campos = {"livro": "2", "livro_norm": "2", "situacao": "ATIVA",
              "tipo_ficha": "ESTRUTURADA", "criado_em": "2026-11-01T09:00", **campos}
    con = _con(casa)
    with con:
        cur = con.execute(
            f"INSERT INTO ri_matriculas ({', '.join(campos)}) "
            f"VALUES ({', '.join('?' for _ in campos)})", tuple(campos.values()))
    return int(cur.lastrowid)


TEOR_DA_VENDA = ("<p>COMPRA E VENDA. Pela escritura pública lavrada em 12/11/2026, no "
                 "Livro 9, folhas 10, do Tabelionato Exemplo, FULANO EXEMPLO vendeu a "
                 "BELTRANA EXEMPLO o imóvel objeto desta matrícula.</p>")


def _lavrar(casa, mid, tipo="R", **extra) -> str:
    html = casa["cliente"].get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    dados = {"csrf_token": _token(html), "tipo": tipo, "natureza_titulo": "Compra e venda",
             "modelo_codigo": "R-COMPRA-VENDA", "teor": TEOR_DA_VENDA,
             "data_ato": "2026-11-30", **extra}
    r = casa["cliente"].post(f"/registro-imoveis/{mid}/atos", data=dados,
                             follow_redirects=True)
    return " ".join(r.get_data(as_text=True).split())


def _atos(casa, mid) -> int:
    return _con(casa).execute("SELECT COUNT(*) c FROM ri_atos WHERE matricula_id=?",
                              (mid,)).fetchone()["c"]


def test_registro_de_transmissao_com_cadastro_vazio_nao_lavra(casa):
    mid = _matricula(casa, numero="9101")
    html = _lavrar(casa, mid)
    assert "Registro de transmissão NÃO lavrado" in html
    assert "não diz se o imóvel é rural ou urbano" in html
    assert "Editar cadastro" in html
    assert _atos(casa, mid) == 0
    assert _con(casa).execute(
        "SELECT 1 FROM audit_logs WHERE action=? AND entity_id=?",
        ("RI_LAVRAR_RECUSADO_CADASTRO", mid)).fetchone()


def test_a_averbacao_nao_passa_pela_trava_do_cadastro(casa):
    mid = _matricula(casa, numero="9102")
    html = _lavrar(casa, mid, tipo="AV", natureza_titulo="Averbação de construção",
                   modelo_codigo="", teor="<p>AVERBAÇÃO de construção exemplo.</p>")
    assert "Registro de transmissão NÃO lavrado" not in html


def test_cadastro_completo_passa_e_a_area_suspeita_avisa(casa):
    mid = _matricula(casa, **dict(URBANA_COMPLETA, numero="9103", area_valor="11",
                                  descricao_perimetro="medindo 11,00 m de frente"))
    html = _lavrar(casa, mid)
    assert "Registro de transmissão NÃO lavrado" not in html
    assert "igual à medida da frente" in html


def test_a_revisao_do_registro_recebe_a_conferencia_fixa(casa):
    import revisao_previa as RV
    mid = _matricula(casa, numero="9104")
    con = _con(casa)
    dossie = RV.dossie_ri(con, mid, "R", TEOR_DA_VENDA, "Compra e venda", "R-COMPRA-VENDA")
    assert RV.MARCA_DA_CONFERENCIA in dossie
    assert "Operação que a DOI/CTP vai declarar: 11" in dossie
    assert "Data do negócio (data do título, lida do teor): 2026-11-12" in dossie
    assert "PENDÊNCIA do cadastro do imóvel: o cadastro não diz se o imóvel é rural" in dossie
    assert dossie.index(RV.MARCA_DA_CONFERENCIA) < dossie.index("=== ATO A LAVRAR ===")
    # a averbação não transmite, e não recebe o bloco
    assert RV.MARCA_DA_CONFERENCIA not in RV.dossie_ri(con, mid, "AV", "<p>x</p>", "Averbação")


def test_a_revisao_da_escritura_ve_o_lado_de_cada_parte(casa):
    import revisao_previa as RV
    con = _con(casa)
    with con:
        aid = con.execute(
            """INSERT INTO nt_atos (tipo, data, natureza, situacao, origem, criado_em,
                   valor_transacao, com_imovel, teor)
               VALUES ('ESCRITURA', '2026-11-19', 'INVENTÁRIO E PARTILHA', 'EM_LAVRATURA',
                       'MANUAL', '2026-11-19T09:00', 10000000, 1, '<p>inventário</p>')"""
        ).lastrowid
        for qualificacao, nome in (("FALECIDO", "FULANO EXEMPLO"),
                                   ("CESSIONÁRIA", "BELTRANA EXEMPLO")):
            con.execute("""INSERT INTO nt_ato_partes (ato_id, qualificacao, nome, documento,
                               criado_em) VALUES (?,?,?, '00000000191', '2026-11-19T09:00')""",
                        (aid, qualificacao, nome))
    dossie = RV.dossie_notas(_con(casa), aid)
    assert RV.MARCA_DA_CONFERENCIA in dossie
    assert "«FALECIDO» → ALIENANTE" in dossie
    assert "«CESSIONÁRIA» → ADQUIRENTE" in dossie
    assert "PENDÊNCIA: falta a operação imobiliária" in dossie
    assert dossie.index(RV.MARCA_DA_CONFERENCIA) < dossie.index("=== ATO A LAVRAR ===")


def test_a_ctp_le_a_data_do_titulo_e_o_endereco_da_matricula_nova(casa):
    velha = _matricula(casa, numero="9105", encerrada=1, situacao="ENCERRADA",
                       rural_urbano="URBANO", cidade="CIDADE EXEMPLO", uf="MA",
                       area_valor="360", area_unidade="m2")
    _matricula(casa, **dict(URBANA_COMPLETA, numero="9106",
                            registro_anterior="Matrícula nº 9105 deste Registro",
                            logradouro="RUA TRANSPORTADA EXEMPLO"))
    con = _con(casa)
    with con:
        con.execute(
            """INSERT INTO ri_atos (matricula_id, tipo, numero, data_ato, natureza_titulo,
                   teor, hash_ato, lavrado_em, modelo_codigo)
               VALUES (?, 'R', 2, '2026-11-30', 'Compra e venda', ?, 'h', '2026-11-30T10:00',
                       'R-COMPRA-VENDA')""", (velha, TEOR_DA_VENDA))
    html = casa["cliente"].get(
        "/registro-imoveis/ctp?competencia=2026-11").get_data(as_text=True)
    assert 'value="2026-11-12"' in html, "a data do negócio não é a do título"
    assert "RUA TRANSPORTADA EXEMPLO" in html
    assert "para onde foi transportada" in html
    assert "imóvel urbano sem logradouro" not in html
