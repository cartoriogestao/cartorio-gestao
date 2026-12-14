"""O item 16.36 (usucapião no RI) — T073, medido na produção em 14/12/2026.

O TEXTO DO ITEM: «50% do valor previsto na tabela para o registro (item
16.3)». É a metade do VALOR da faixa 16.3 achada pela base cheia — e não a
faixa 16.3 da metade da base. As faixas não são proporcionais.

O CASO (com base inventada, na mesma faixa): imóvel de R$ 480.000,00, faixa
16.3.21 (R$ 427.023,15 a R$ 533.778,91), Total R$ 8.736,26. O Portal do Selo
declarou Total R$ 4.368,13 — a metade —, com cada fundo pela metade (FERC
R$ 234,01 → R$ 117,01; FEMP e FADEP R$ 312,01 → R$ 156,01; FERRFIS R$ 78,00 →
R$ 39,00) e o emolumento como sobra (R$ 3.900,10). A metade da base
(R$ 240.000,00) cairia na 16.3.18 e daria R$ 4.474,29: errado.

O QUE DEU ERRADO, E ESTES TESTES GUARDAM
    a. O caixa: pela busca o 16.36 entrava a R$ 0,00 (o cadastro não tem preço).
       Agora ele sai pela caixa «Tabela», com o valor do imóvel, e a busca recusa.
    b. Antes do selo: o Total previsto do 16.36 é a metade da faixa 16.3, e o
       selo pago por item que não bate não é pedido.
    c. Ficha e conferência: o selo certo com o item errado continua no alarme,
       mas o recado diz que o errado é o item — e não manda emitir retificador.

Os valores das faixas são os da tabela (tests/custas_reais.json, vigência
10022); bases, nomes e números de selo são inventados.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ato_selado as AS                                              # noqa: E402
import caixa_protocolo as CXP                                        # noqa: E402
import emolumentos as EMOL                                           # noqa: E402
from bd_nativo import banco                                          # noqa: E402
from seguranca_web import numero_digitado                            # noqa: E402

from banco_de_teste import conexao_de_teste                          # noqa: E402

CODIGO = "16.36"
ATALHO = "tj:16.36"
SERVICO = 90636
DESCRICAO = "Usucapião (50% do valor previsto para o registro)"
BASE = "480.000,00"
BASE_CENTAVOS = 48000000
COM_VALOR = AS.CAMINHO_DO_ATO_DO_RI_COM_VALOR
AGORA = "2026-12-14T10:00:00"
QUEM = "MARIO EXEMPLO DOS SANTOS"
CNS = "000000"
SELO_NUMERO = "USUCAP000000EXEMPLO0000001"

# Faixas da vigência 10022, copiadas de tests/custas_reais.json.
# (código, de, até, emolumento, FERC, FEMP, FADEP, FERRFIS, total)
FAIXA_16_3_21 = (
    "16.3.21", "427.023,15", "533.778,91",
    "7.800,23", "234,01", "312,01", "312,01", "78,00", "8.736,26",
)
# A da METADE da base (R$ 240.000,00): se o 16.36 cair nela, a conta está errada.
FAIXA_16_3_18 = (
    "16.3.18", "218.635,84", "273.294,81",
    "3.994,89", "119,85", "159,80", "159,80", "39,95", "4.474,29",
)
# A do cabeçalho de R$ 0,00 do 16.3 (decisão de 03/12/2026).
FAIXA_16_3_14 = (
    "16.3.14", "89.553,27", "111.941,56",
    "1.636,01", "49,08", "65,44", "65,44", "16,36", "1.832,33",
)
FAIXAS = (FAIXA_16_3_14, FAIXA_16_3_18, FAIXA_16_3_21)


def _faixa_dict(f):
    cod, de, ate, emol, ferc, femp, fadep, ferrfis, total = f
    return {"codigo_tj": cod, "de": de, "ate": ate, "emolumentos": emol,
            "ferc": ferc, "femp": femp, "fadep": fadep, "ferrfis": ferrfis,
            "total": total}


# ------------------------------------------------------- a. a conta do caixa


def test_a_metade_da_faixa_e_a_do_portal_do_selo():
    metade = EMOL.metade_da_faixa(_faixa_dict(FAIXA_16_3_21))
    assert metade["total"] == "4.368,13"
    assert metade["ferc"] == "117,01"
    assert metade["femp"] == "156,01"
    assert metade["fadep"] == "156,01"
    assert metade["ferrfis"] == "39,00"
    assert metade["emolumentos"] == "3.900,10"
    assert metade["codigo_tj"] == "16.3.21"


def _tabela(*, descricao: str = DESCRICAO):
    con = conexao_de_teste()
    con.execute("""CREATE TABLE cx_vigencias (
                       codigo INTEGER PRIMARY KEY,
                       vigente INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE cx_faixas (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       tabela INTEGER, vigencia INTEGER, de TEXT, ate TEXT,
                       codigo_tj TEXT, emolumentos TEXT, ferc TEXT, femp TEXT,
                       fadep TEXT, ferrfis TEXT, total TEXT)""")
    con.execute("""CREATE TABLE cx_servicos (
                       codigo INTEGER PRIMARY KEY, codigo_tj TEXT,
                       descricao TEXT, descricao_norm TEXT,
                       ativo INTEGER NOT NULL DEFAULT 1)""")
    con.execute("""CREATE TABLE cx_servico_valores (
                       servico INTEGER, vigencia INTEGER, emolumentos TEXT,
                       ferc TEXT, femp TEXT, fadep TEXT, ferrfis TEXT,
                       total TEXT)""")
    con.execute("INSERT INTO cx_vigencias (codigo, vigente) VALUES (10022, 1)")
    for faixa in FAIXAS:
        con.execute(
            """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj,
                                      emolumentos, ferc, femp, fadep, ferrfis,
                                      total)
               VALUES (?, 10022, ?,?,?,?,?,?,?,?,?)""",
            (EMOL.TABELA_RI,) + faixa[1:3] + (faixa[0],) + faixa[3:])
    con.execute(
        """INSERT INTO cx_servicos (codigo, codigo_tj, descricao,
                                    descricao_norm, ativo)
           VALUES (?,?,?,?,1)""",
        (SERVICO, CODIGO, descricao, EMOL._norm(descricao)))
    con.execute(
        """INSERT INTO cx_servico_valores
               (servico, vigencia, emolumentos, ferc, femp, fadep, ferrfis, total)
           VALUES (?, 10022, '0,00','0,00','0,00','0,00','0,00','0,00')""",
        (SERVICO,))
    con.commit()
    return con


def test_o_16_36_e_a_metade_do_valor_da_faixa_da_base_cheia():
    con = _tabela()
    item = EMOL.calcular_item(con, servico=SERVICO, base=BASE)
    assert item["codigo_tj"] == CODIGO
    assert item["origem_valor"] == EMOL.ORIGEM_METADE_DO_VALOR_16_3
    assert item["total"] == "4.368,13"
    assert item["emolumentos"] == "3.900,10"
    assert (item["ferc"], item["femp"], item["fadep"], item["ferrfis"]) == (
        "117,01", "156,01", "156,01", "39,00")
    # a base gravada é a do imóvel inteiro: é ela que o selo manda ao TJ
    assert item["base_calculo"] == BASE
    assert "427.023,15" in item["faixa"]
    assert item["descricao"].startswith(DESCRICAO)
    assert "16.3.21" in item["descricao"]
    # a faixa da metade da base não é a conta do item
    assert item["total"] != "4.474,29"


def test_quantidade_multiplica_a_metade():
    con = _tabela()
    item = EMOL.calcular_item(con, servico=SERVICO, base=BASE, quantidade=2)
    assert item["total"] == "8.736,26"
    assert item["quantidade"] == 2


def test_sem_descricao_no_cadastro_o_item_diz_o_que_e():
    con = _tabela(descricao="")
    item = EMOL.calcular_item(con, servico=SERVICO, base=BASE)
    assert item["descricao"].startswith("Usucapião")


def test_sem_base_fica_o_zero_do_cadastro_e_a_tela_recusa():
    con = _tabela()
    item = EMOL.calcular_item(con, servico=SERVICO)
    assert item["origem_valor"] == "TABELA"
    assert item["total"] == "0,00"


def test_os_atalhos_da_caixa_tabela():
    assert EMOL.codigo_tj_do_atalho(ATALHO) == CODIGO
    assert ATALHO in EMOL.TODOS_OS_ATALHOS_NA_FAIXA
    assert "tj:16.22.4.1" in EMOL.TODOS_OS_ATALHOS_NA_FAIXA
    assert ATALHO not in EMOL.ATALHOS_NA_FAIXA
    assert numero_digitado(ATALHO) is None
    assert CODIGO in EMOL.SERVICOS_TJ_PEDEM_O_VALOR_DO_IMOVEL
    assert "16.22.4.1" in EMOL.SERVICOS_TJ_PEDEM_O_VALOR_DO_IMOVEL
    # o 16.36 não é base pela metade: o envelope vai com a base cheia
    assert CODIGO not in EMOL.SERVICOS_TJ_BASE_METADE_NA_16_9
    assert CODIGO not in AS.CODIGOS_TJ_BASE_METADE


# ------------------------------------------------------------------ a tela


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _protocolo(arquivo) -> int:
    con = sqlite3.connect(str(arquivo))
    try:
        cur = con.execute(
            """INSERT INTO cx_protocolos (numero, data_abertura, interessado,
                                          situacao, criado_em)
               VALUES ('2026.12.000136', '2026-12-14', ?, 'ABERTO',
                       '2026-12-14T10:00:00')""",
            ("PESSOA DE TESTE",))
        protocolo_id = int(cur.lastrowid)
        con.execute("""INSERT INTO cx_vigencias (codigo, descricao, vigente,
                                                 servicos, faixas, importado_em)
                       VALUES (10022, 'Vigência de ensaio', 1, 0, 0,
                               '2026-12-14')""")
        for faixa in FAIXAS:
            con.execute(
                """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj,
                                          emolumentos, ferc, femp, fadep,
                                          ferrfis, total)
                   VALUES (5, 10022, ?,?,?,?,?,?,?,?,?)""",
                faixa[1:3] + (faixa[0],) + faixa[3:])
        con.execute(
            """INSERT INTO cx_servicos (codigo, codigo_tj, descricao,
                                        descricao_norm, ativo)
               VALUES (?,?,?,?,1)""",
            (SERVICO, CODIGO, DESCRICAO, EMOL._norm(DESCRICAO)))
        con.execute(
            """INSERT INTO cx_servico_valores
                   (servico, vigencia, emolumentos, ferc, femp, fadep,
                    ferrfis, total)
               VALUES (?, 10022, '0,00','0,00','0,00','0,00','0,00','0,00')""",
            (SERVICO,))
        con.commit()
        return protocolo_id
    finally:
        con.close()


def _itens(arquivo, protocolo_id) -> list[dict]:
    con = sqlite3.connect(str(arquivo))
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            """SELECT codigo_ato, quantidade, base_calculo, emolumentos, ferc,
                      femp, fadep, ferrfis, valor_total, origem_valor,
                      servico_codigo
               FROM cx_protocolo_atos WHERE protocolo_id=? ORDER BY id""",
            (protocolo_id,)).fetchall()]
    finally:
        con.close()


def test_o_seletor_de_tabela_oferece_o_16_36(cg_casa_logada):
    protocolo_id = _protocolo(cg_casa_logada["banco"])
    html = cg_casa_logada["c"].get(
        f"/caixa/protocolos/{protocolo_id}").get_data(as_text=True)
    assert f'value="{ATALHO}"' in html
    assert 'value="tj:16.22.4.1"' in html
    assert f'value="{ATALHO}" selected' not in html


def test_acrescentar_pela_tabela_cobra_a_metade_do_valor(cg_casa_logada):
    arquivo = cg_casa_logada["banco"]
    protocolo_id = _protocolo(arquivo)
    c = cg_casa_logada["c"]
    token = _token(c.get(f"/caixa/protocolos/{protocolo_id}").get_data(as_text=True))
    resposta = c.post(
        f"/caixa/protocolos/{protocolo_id}/itens",
        data={"acao": "acrescentar", "tabela": ATALHO, "base_calculo": BASE,
              "csrf_token": token},
        follow_redirects=True).get_data(as_text=True)
    assert "4.368,13" in resposta
    itens = _itens(arquivo, protocolo_id)
    assert len(itens) == 1
    item = itens[0]
    assert item["codigo_ato"] == CODIGO
    assert item["valor_total"] == "4.368,13"
    assert item["emolumentos"] == "3.900,10"
    assert (item["ferc"], item["femp"], item["fadep"], item["ferrfis"]) == (
        "117,01", "156,01", "156,01", "39,00")
    assert item["origem_valor"] == EMOL.ORIGEM_METADE_DO_VALOR_16_3
    assert item["base_calculo"] == BASE
    assert item["servico_codigo"] == SERVICO


def test_o_atalho_sem_valor_do_imovel_nao_grava(cg_casa_logada):
    arquivo = cg_casa_logada["banco"]
    protocolo_id = _protocolo(arquivo)
    c = cg_casa_logada["c"]
    token = _token(c.get(f"/caixa/protocolos/{protocolo_id}").get_data(as_text=True))
    resposta = c.post(
        f"/caixa/protocolos/{protocolo_id}/itens",
        data={"acao": "acrescentar", "tabela": ATALHO, "csrf_token": token},
        follow_redirects=True).get_data(as_text=True)
    assert "Informe o valor do imóvel" in resposta
    c.post(f"/caixa/protocolos/{protocolo_id}/itens",
           data={"acao": "acrescentar", "tabela": ATALHO, "base_calculo": "0,00",
                 "csrf_token": token}, follow_redirects=True)
    assert _itens(arquivo, protocolo_id) == []


def test_a_busca_nao_acrescenta_o_16_36_a_zero(cg_casa_logada):
    """O caso de 14/12/2026: o 16.36 da busca entrava a R$ 0,00."""
    arquivo = cg_casa_logada["banco"]
    protocolo_id = _protocolo(arquivo)
    c = cg_casa_logada["c"]
    html = c.get(f"/caixa/protocolos/{protocolo_id}?busca_ato={CODIGO}"
                 ).get_data(as_text=True)
    assert "depende do valor do imóvel" in html
    assert f'name="servico" value="{SERVICO}"' not in html
    fragmento = c.get(f"/caixa/protocolos/{protocolo_id}/atos-da-tabela?busca={CODIGO}"
                      ).get_data(as_text=True)
    assert f'name="servico" value="{SERVICO}"' not in fragmento

    resposta = c.post(
        f"/caixa/protocolos/{protocolo_id}/itens",
        data={"acao": "acrescentar", "servico": str(SERVICO),
              "csrf_token": _token(html)},
        follow_redirects=True).get_data(as_text=True)
    assert "não entra a R$ 0,00" in resposta
    assert "caixa «Tabela»" in resposta
    assert _itens(arquivo, protocolo_id) == []


# ------------------------------------------------------- b. antes do selo


def test_o_envelope_do_16_36_vai_com_a_base_cheia():
    """Conferido antes de decidir (b): o 16.36 não é base pela metade, e o
    Portal achou a faixa pela base cheia."""
    assert AS.base_calculo_do_selo_ri(CODIGO, 480000.0) == 480000.0
    env = AS.envelope_do_ato_do_ri(
        matricula="9136", numero_do_ato=3, escrevente=QUEM,
        versao_tabela="2026-01-01", descricao_natureza="Usucapião", livro="2-Q",
        codigo_tj=CODIGO, base_calculo=480000.0,
        partes=[{"nome": "FULANA DE EXEMPLO"}])
    assert env["baseCalculo"] == 480000.0
    assert env["dadosSelo"]["codigoTipoAto"] == CODIGO
    assert AS.tabela_da_faixa_do_selo_ri(CODIGO) == 5
    # os vizinhos de código não viram 16.36
    assert AS.tabela_da_faixa_do_selo_ri("16.3") == 5
    assert AS.tabela_da_faixa_do_selo_ri("16.37") is None


def _faixas(con):
    """A 16.3 com as faixas do caso, numa vigência só do teste."""
    bd = banco(con)
    bd.escrever("UPDATE cx_vigencias SET vigente = 0")
    bd.escrever("""INSERT INTO cx_vigencias (codigo, descricao, vigente)
                   VALUES (99036, 'teste', 1)
                   ON CONFLICT (codigo) DO UPDATE SET vigente = 1""")
    bd.escrever("DELETE FROM cx_faixas WHERE vigencia = 99036")
    for cod, de, ate, emol, ferc, femp, fadep, ferrfis, total in FAIXAS:
        bd.escrever(
            """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj,
                   emolumentos, ferc, femp, fadep, ferrfis, total)
               VALUES (5, 99036, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (de, ate, cod, emol, ferc, femp, fadep, ferrfis, total))


def _envelope(codigo=CODIGO, base=480000.0):
    return AS.envelope_do_ato_do_ri(
        matricula="9136", numero_do_ato=3, escrevente=QUEM,
        versao_tabela="2026-01-01", descricao_natureza="Usucapião", livro="2-Q",
        codigo_tj=codigo, base_calculo=base,
        partes=[{"nome": "FULANA DE EXEMPLO"}])


def _item(con, protocolo_id, codigo, valor, base=None, origem="TABELA"):
    return int(banco(con).escrever(
        """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
               quantidade, valor_total, quitado, origem_valor, base_calculo)
           VALUES (%s, 'Item de teste', %s, 1, %s, 1, %s, %s) RETURNING id""",
        (protocolo_id, codigo, valor, origem, base))[0]["id"])


@pytest.fixture()
def casa(cg_casa_logada):
    db = cg_casa_logada["db"]
    db.set_settings({"ri_cns": CNS, "selo_tabela_custas_em": "2026-01-01"})
    with db.transaction() as con:
        _faixas(con)
        bd = banco(con)
        mid = bd.escrever(
            """INSERT INTO ri_matriculas (numero, livro, livro_norm, situacao,
                   tipo_ficha, criado_em)
               VALUES ('9136', '2-Q', '2-Q', 'ATIVO', 'ESTRUTURADA',
                       '2026-12-01T10:00') RETURNING id""")[0]["id"]
        p = CXP.abrir(con, data_abertura="2026-12-14", agora=AGORA, atribuicao="RI",
                      interessado="CLIENTE DE EXEMPLO")
    return cg_casa_logada | {"mid": int(mid), "protocolo": p}


def test_o_total_previsto_do_16_36_e_a_metade_da_faixa(casa):
    with casa["db"].connect() as con:
        previsto = AS.total_previsto_do_selo(con, caminho=COM_VALOR,
                                             dados=_envelope())
    assert previsto["total"] == 436813
    assert previsto["faixa"] == "16.3.21"
    assert previsto["metade_do_valor"] is True
    assert previsto["total_da_faixa"] == 873626
    assert previsto["base"] == BASE_CENTAVOS


def test_o_16_36_pago_por_item_de_zero_nao_e_pedido(casa):
    pid = casa["protocolo"]["protocolo_id"]
    with casa["db"].transaction() as con:
        zero = _item(con, pid, CODIGO, "0,00")
        recado = AS.total_diverge_do_item(con, caminho=COM_VALOR,
                                          dados=_envelope(), item_id=zero)
    assert "NÃO foi pedido" in recado
    assert "50%" in recado and "4.368,13" in recado and "8.736,26" in recado
    assert "16.36 de R$ 0,00" in recado
    assert "caixa «Tabela»" in recado


def test_o_16_36_pela_faixa_da_metade_da_base_nao_e_pedido(casa):
    pid = casa["protocolo"]["protocolo_id"]
    with casa["db"].transaction() as con:
        errado = _item(con, pid, CODIGO, "4.474,29", base="240.000,00")
        assert "NÃO foi pedido" in AS.total_diverge_do_item(
            con, caminho=COM_VALOR, dados=_envelope(), item_id=errado)


def test_o_16_36_certo_passa_inclusive_com_o_centavo_do_sistema_antigo(casa):
    pid = casa["protocolo"]["protocolo_id"]
    with casa["db"].transaction() as con:
        certo = _item(con, pid, CODIGO, "4.368,13", base=BASE,
                      origem=EMOL.ORIGEM_METADE_DO_VALOR_16_3)
        antigo = _item(con, pid, CODIGO, "4.368,12", base=BASE)
        for item_id in (certo, antigo):
            assert AS.total_diverge_do_item(con, caminho=COM_VALOR,
                                            dados=_envelope(),
                                            item_id=item_id) == ""


def test_o_cabecalho_de_zero_do_16_3_continua_contando_pela_faixa_irma(casa):
    """Decisão de 03/12/2026, que o 16.36 não pode desfazer: o «16.3» de R$ 0,00
    com o 16.3.x da faixa no mesmo protocolo não alarma — nem antes do selo,
    nem na conferência. E o «16.3» não vira irmão do «16.36»."""
    pid = casa["protocolo"]["protocolo_id"]
    with casa["db"].transaction() as con:
        cabecalho = _item(con, pid, "16.3", "0,00")
        _item(con, pid, "16.3.14", "1.832,33", base="100.000,00", origem="FAIXA")
        assert AS.total_diverge_do_item(
            con, caminho=COM_VALOR, dados=_envelope("16.3", 100000.0),
            item_id=cabecalho) == ""
        item = banco(con).um("SELECT * FROM cx_protocolo_atos WHERE id=%s",
                             (cabecalho,))
        assert AS.total_do_selo_contra_o_item(
            con, _texto(SELO_NUMERO, "1.832,33", ato="16.3"), item,
            codigo_tj="16.3", base_centavos=10000000) is None
        # o «16.36» de zero não acha irmão no 16.3.x
        zero_36 = _item(con, pid, CODIGO, "0,00")
        item_36 = banco(con).um("SELECT * FROM cx_protocolo_atos WHERE id=%s",
                                (zero_36,))
        assert [v for _, v in AS.valores_que_pagam_o_selo(con, item_36)] == [0]


# ------------------------------------------------- c. ficha e conferência


def _texto(numero, total, ato=CODIGO):
    return (f"Poder Judiciário – TJMA. Selo: {numero}, 14/12/2026 10:00:00, "
            f"Ato: {ato}, Parte(s): FULANA DE EXEMPLO, Total R$ {total} "
            f"Emol R$ 1,00 FERC R$ 0,03 FADEP R$ 0,04 FEMP R$ 0,04 FERRFIS R$ 0,01 "
            f"Consulte em https://site-exemplo.invalid")


def _selado(casa, *, total_do_selo, valor_do_item, codigo_do_item=CODIGO,
            base_do_item=None):
    """O estado da produção: ato 16.36 com o selo no razão, coberto por um item."""
    from ri_schema import hash_ato
    import selador
    teor = "R-3/9136 — Usucapião (teste)."
    with casa["db"].transaction() as con:
        bd = banco(con)
        h = hash_ato("9136", "R", 3, "2026-12-14", teor, None)
        ato_id = int(bd.escrever(
            """INSERT INTO ri_atos (matricula_id, tipo, numero, data_ato, teor,
                   teor_formato, cancelado, acervo, origem, hash_ato, lavrado_em,
                   selo_texto, codigo_tj, natureza_titulo, base_calculo_centavos)
               VALUES (%s, 'R', 3, '2026-12-14', %s, 'texto', 0, 0, 'MANUAL', %s,
                       %s, %s, %s, 'Usucapião', %s) RETURNING id""",
            (casa["mid"], teor, h, AGORA, SELO_NUMERO, CODIGO,
             BASE_CENTAVOS))[0]["id"])
        ref = f"ri_atos:{ato_id}"
        item = _item(con, casa["protocolo"]["protocolo_id"], codigo_do_item,
                     valor_do_item, base=base_do_item)
        bd.escrever(
            """INSERT INTO sd_selos(numero, texto, sid, caminho, atribuicao,
                   referencia, tabela, ato_id, ambiente, obtido_em, obtido_por,
                   usado_em)
               VALUES (%s,%s,%s,%s,'IMOVEL',%s,'ri_atos',%s,'HOMOLOGACAO',%s,%s,%s)""",
            (SELO_NUMERO, _texto(SELO_NUMERO, total_do_selo),
             selador.sid(CNS, "IMOVEL", ref, 1), COM_VALOR, ref, ato_id, AGORA,
             QUEM, AGORA))
        CXP.consumir_item(con, item, ato_id=ato_id, tabela="ri_atos",
                          agora=AGORA, origem=CXP.ORIGEM_SELO, quem=QUEM)
        bd.escrever(
            """INSERT INTO cx_selo_coberturas (referencia, tabela, ato_id, forma,
                   protocolo_id, item_id, valor_centavos, usuario, criado_em,
                   situacao, unidades_gastas, confirmada_em)
               VALUES (%s,'ri_atos',%s,'ITEM_PAGO',%s,%s,0,%s,%s,'CONFIRMADA',1,%s)""",
            (ref, ato_id, casa["protocolo"]["protocolo_id"], item, QUEM, AGORA,
             AGORA))
    return ato_id


def test_a_conferencia_diz_que_o_selo_certo_tem_o_item_errado(casa):
    import gestor_conferencia as GC
    _selado(casa, total_do_selo="4.368,13", valor_do_item="0,00")
    with casa["db"].connect() as con:
        achados = GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 12, 14))
    # o alarme continua: o caixa não cobrou o que o selo declarou
    assert len(achados) == 1
    a = achados[0]
    assert a["regra"] == "SELO_TOTAL_DIVERGE_DO_COBRADO"
    assert "4.368,13" in a["titulo"] and "0,00" in a["titulo"]
    assert "O selo parece certo" in a["detalhe"]
    assert "O errado é o item do caixa" in a["detalhe"]
    assert "16.3.21" in a["detalhe"] and "8.736,26" in a["detalhe"]
    assert "emita o selo retificador" not in a["detalhe"]


def test_a_conferencia_com_item_diferente_tambem_aponta_o_item(casa):
    import gestor_conferencia as GC
    _selado(casa, total_do_selo="4.368,13", valor_do_item="4.474,29",
            base_do_item="240.000,00")
    with casa["db"].connect() as con:
        a = GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 12, 14))[0]
    assert "O errado é o item do caixa" in a["detalhe"]
    assert "emita o selo retificador" not in a["detalhe"]


def test_o_selo_do_16_36_errado_continua_pedindo_o_retificador(casa):
    """O selo que NÃO declarou a metade da faixa da base do ato: o recado de
    sempre."""
    import gestor_conferencia as GC
    _selado(casa, total_do_selo="4.474,29", valor_do_item="4.368,13",
            base_do_item=BASE)
    with casa["db"].connect() as con:
        a = GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 12, 14))[0]
    assert "emita o selo retificador" in a["detalhe"]
    assert "O selo parece certo" not in a["detalhe"]


def test_o_16_36_certo_e_pago_nao_alarma(casa):
    import gestor_conferencia as GC
    _selado(casa, total_do_selo="4.368,13", valor_do_item="4.368,12",
            base_do_item=BASE)
    with casa["db"].connect() as con:
        assert GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 12, 14)) == []


def test_a_ficha_mantem_o_alerta_e_aponta_o_item(casa):
    ato_id = _selado(casa, total_do_selo="4.368,13", valor_do_item="0,00")
    html = casa["c"].get(f"/registro-imoveis/{casa['mid']}").get_data(as_text=True)
    marca = f'id="retificar-selo-{ato_id}"'
    i = html.index(marca)
    quadro = html[html.rindex("<details", 0, i):html.index("</details>", i)]
    assert " open" in quadro and "notice danger" in quadro
    assert "declarou Total de" in quadro and "4.368,13" in quadro
    assert "O selo parece certo" in quadro
    assert "O errado é o item do caixa" in quadro
    assert "emita o selo retificador abaixo" not in quadro
