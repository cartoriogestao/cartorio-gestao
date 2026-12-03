"""O PAPEL, O RELATÓRIO E AS PENDÊNCIAS DO LIVRO DE DEPÓSITO PRÉVIO (F015).

O QUE SE PROVA AQUI
    - os totais do relatório, da planilha e do papel são os da tela, com e sem
      recorte, e o movimento do período fecha;
    - a folha é contada pelo sistema: todo depósito sai uma vez, na ordem, o que
      não cabe numa folha continua na seguinte e nada se perde;
    - o mês vazio também se imprime, e os acentos chegam inteiros;
    - a possível repetição aparece como «a conferir», e só com o mesmo
      protocolo e o valor igual ou muito próximo;
    - o balcão não entra, e cada emissão fica na auditoria sem nome nem valor;
    - nada disto escreve no depósito.

Depositantes, protocolos e valores fictícios.
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import impressao_pdf as PDFIMP                       # noqa: E402
import livro_deposito_previo as LDP                  # noqa: E402
import livro_deposito_previo_relatorio as LDR        # noqa: E402
from bd_nativo import banco                          # noqa: E402

SENHA = "Senha#12345"
BASE = "/livros-obrigatorios/deposito-previo"
TELAS = (BASE + "/relatorio", BASE + "/pendencias", BASE + "/imprimir",
         BASE + "/relatorio?formato=csv", BASE + "/pendencias?formato=csv")


# ------------------------------------------------------------- linhas de mesa


def _linha(n: int, **dados) -> dict:
    """Uma linha como a do `LDP.livro`, sem banco."""
    x = {"id": n, "numero": f"DP2026.05.9{n}", "data": "2026-09-01",
         "depositante": "DEPOSITANTE FICTÍCIO", "protocolo": f"2026.05.9{n}",
         "valor": 10000, "saldo": 10000, "conversoes": [], "devolucoes": [],
         "orcamento": "", "orcamento_linhas": [], "encerrado": False,
         "diferenca": 0, "faltas": []} | dados
    return {"vinculo": x["protocolo"],
            "referencias": [x["protocolo"]] if x["protocolo"] else []} | x


def _conv(valor: int, data: str = "2026-09-10", protocolo: str = "2026.05.91",
          ato: str | None = "item 13.23") -> dict:
    m = {"tipo": "CONVERSAO", "data": data, "valor": valor, "protocolo": protocolo}
    return m | ({"ato": ato} if ato else {})


def _dev(valor: int, data: str = "2026-09-20") -> dict:
    return {"tipo": "DEVOLUCAO", "data": data, "valor": valor, "motivo": "Desistência."}


def _livro(*linhas) -> dict:
    return {"linhas": list(linhas), **LDP.totais(list(linhas))}


TUDO = LDR.filtro({})


# ------------------------------------------------------------------ o filtro


def test_o_intervalo_vale_sobre_o_mes_e_o_mes_sobre_o_ano():
    f = LDR.filtro({"ano": "2025", "mes": "2026-02"})
    assert (f["de"], f["ate"], f["rotulo"]) == ("2026-02-01", "2026-02-28", "02/2026")
    assert f["periodo"] == {"mes": "2026-02"}
    f = LDR.filtro({"mes": "2026-02", "de": "2026-03-05"})
    assert (f["de"], f["ate"]) == ("2026-03-05", "") and f["rotulo"] == "desde 05/03/2026"
    f = LDR.filtro({"ano": "2026"})
    assert (f["de"], f["ate"]) == ("2026-01-01", "2026-12-31")
    assert (TUDO["de"], TUDO["ate"], TUDO["args"]) == ("", "", {})
    assert LDR.filtro({"mes": "2028-02"})["ate"] == "2028-02-29"


@pytest.mark.parametrize("args", [
    {"ano": "²026"}, {"ano": "0000"}, {"mes": "2026-13"}, {"mes": "setembro"},
    {"mes": "0000-01"}, {"de": "2026-02-30"}, {"ate": "01/02/2026"},
    {"de": "2026-02-02", "ate": "2026-02-01"}, {"situacao": "PERDIDO"},
    {"protocolo": "9" * 61}])
def test_filtro_que_nao_se_entende_e_recusado(args):
    with pytest.raises(LDR.FiltroError):
        LDR.filtro(args)


def test_a_situacao_filtra_sem_excluir_uma_a_outra():
    livro = _livro(
        _linha(1),
        _linha(2, conversoes=[_conv(4000)], saldo=6000),
        _linha(3, conversoes=[_conv(4000)], devolucoes=[_dev(6000)], saldo=0, encerrado=True),
        _linha(4, conversoes=[_conv(5000), _conv(-5000)]))      # estornada: não é conversão

    def ids(situacao):
        f = LDR.filtro({"situacao": situacao})
        return [x["id"] for x in LDR.recortar(livro, f)["linhas"]]

    assert ids("aberto") == [1, 2, 4] and ids("encerrado") == [3]
    assert ids("convertido") == [2, 3] and ids("devolvido") == [3]
    rotulos = [x["situacao"] for x in LDR.recortar(livro, TUDO)["linhas"]]
    assert rotulos == ["aberto", "aberto, convertido em parte",
                       "encerrado, convertido em parte, devolvido em parte", "aberto"]


def test_o_protocolo_e_o_numero_inteiro():
    livro = _livro(_linha(1, protocolo="2026.05.1"), _linha(2, protocolo="2026.05.12"),
                   _linha(4, protocolo="", conversoes=[_conv(1, protocolo="2026.05.1")]))

    def ids(numero):
        return [x["id"] for x in
                LDR.recortar(livro, LDR.filtro({"protocolo": numero}))["linhas"]]

    assert ids("2026.05.1") == [1, 4] and ids("2026.05.12") == [2] and ids("12") == []


# ------------------------------------------------------- os totais e o movimento


def test_os_totais_do_recorte_sao_os_das_linhas_dele():
    livro = _livro(_linha(1, conversoes=[_conv(4000)], saldo=6000),
                   _linha(2, data="2026-10-01", devolucoes=[_dev(10000, "2026-10-02")],
                          saldo=0, encerrado=True),
                   _linha(3, data="2026-10-31", saldo=9000, diferenca=1000))
    inteiro = LDR.recortar(livro, TUDO)
    assert {k: v for k, v in inteiro.items() if k != "linhas"} == \
        {k: v for k, v in livro.items() if k != "linhas"}
    outubro = LDR.recortar(livro, LDR.filtro({"mes": "2026-10"}))
    assert [x["id"] for x in outubro["linhas"]] == [2, 3]
    assert (outubro["total_depositado"], outubro["total_convertido"],
            outubro["total_devolvido"], outubro["total_diferenca"], outubro["saldo"]) == \
        (20000, 0, 10000, 1000, 9000)
    for r in (inteiro, outubro):
        assert (r["total_depositado"] - r["total_convertido"] - r["total_devolvido"]
                - r["total_diferenca"]) == r["saldo"]


def test_o_movimento_do_periodo_fecha_de_um_mes_para_o_outro():
    livro = _livro(_linha(1, conversoes=[_conv(4000, "2026-10-05")], saldo=6000),
                   _linha(2, data="2026-10-01", devolucoes=[_dev(10000, "2026-11-02")],
                          saldo=0, encerrado=True),
                   _linha(3, data="2026-11-30", saldo=9000, diferenca=1000))
    meses = [LDR.movimento(livro, LDR.filtro({"mes": m}))
             for m in ("2026-09", "2026-10", "2026-11")]
    assert [m["final"] for m in meses] == [10000, 16000, 16000]
    assert [m["anterior"] for m in meses] == [0, 10000, 16000]
    assert meses[1]["convertido"] == 4000 and meses[2]["devolvido"] == 10000
    # A saída sem rastro não tem data: fica de fora, dita ao lado.
    tudo = LDR.movimento(livro, TUDO)
    assert tudo["final"] - tudo["sem_rastro"] == livro["saldo"]


def test_a_planilha_traz_a_linha_do_total_e_numero_que_a_planilha_soma():
    livro = _livro(_linha(1, valor=123456, conversoes=[_conv(23456)], saldo=100000),
                   _linha(2, conversoes=[_conv(-500)], saldo=10500))
    linhas = LDR.planilha(LDR.recortar(livro, TUDO))
    assert all(len(x) == len(LDR.CABECALHO) for x in linhas)
    assert linhas[0][4] == "1234,56" and linhas[1][5] == "-5,00"
    assert linhas[-1][:2] == ["TOTAL", "2 depósito(s)"] and linhas[-1][4] == "1334,56"
    assert LDR.planilha(LDR.recortar(_livro(), TUDO))[-1][4] == "0,00"


# ------------------------------------------------------------- as pendências


def _notas(livro, recebidos=None, **args):
    return LDR.pendencias(livro, LDR.recortar(livro, LDR.filtro(args)), recebidos)


def test_o_deposito_em_ordem_nao_tem_pendencia():
    assert _notas(_livro(_linha(1, conversoes=[_conv(10000)], saldo=0, encerrado=True))) == []


def test_sem_protocolo_conversao_sem_ato_e_diferenca():
    notas = _notas(_livro(
        _linha(1, protocolo=""),
        _linha(2, conversoes=[_conv(3000, ato=None), _conv(2000)], saldo=5000),
        _linha(3, saldo=4000, diferenca=6000)))
    assert [(n["especie"], n["id"]) for n in notas] == \
        [("SEM_PROTOCOLO", 1), ("SEM_ATO", 2), ("DIFERENCA", 3)]
    assert notas[1]["valor"] == 3000 and "2026.05.91" in notas[1]["texto"]
    assert notas[2]["valor"] == 6000 and "40,00" in notas[2]["texto"]


@pytest.mark.parametrize("a,b,sim", [
    (120010, 120120, True), (150000, 150000, True), (10000, 10200, False),
    (500, 600, False), (100000, 100201, False), (100000, 100200, True),
    (0, 0, False), (0, 100, False)])
def test_valor_igual_ou_muito_proximo(a, b, sim):
    assert LDR.parecidos(a, b) is sim and LDR.parecidos(b, a) is sim


def test_possivel_repeticao_so_no_mesmo_protocolo_e_a_conferir():
    livro = _livro(
        _linha(1, protocolo="2026.05.1", valor=120010, saldo=120010),
        _linha(2, protocolo="2026.05.1", valor=120120, saldo=120120, data="2026-10-01"),
        _linha(3, protocolo="2026.05.9", valor=120010, saldo=120010),
        _linha(4, protocolo="2026.05.1", valor=90000, saldo=90000))
    notas = _notas(livro)
    assert [(n["especie"], n["id"]) for n in notas] == [("REPETICAO", 1), ("REPETICAO", 2)]
    assert all("A conferir" in n["texto"] for n in notas)
    assert not any("duplic" in n["texto"].lower() for n in notas)
    # O par de outro mês aparece mesmo quando só um dos dois está no período.
    assert [n["id"] for n in _notas(livro, mes="2026-10")] == [2]


def test_o_deposito_devolvido_por_inteiro_nao_e_repeticao():
    livro = _livro(
        _linha(1, protocolo="2026.05.1"),
        _linha(2, protocolo="2026.05.1", devolucoes=[_dev(10000)], saldo=0, encerrado=True))
    assert _notas(livro) == []


def test_o_par_se_acha_tambem_pelo_protocolo_da_conversao():
    livro = _livro(
        _linha(1, protocolo="2026.05.1"),
        _linha(2, protocolo="", conversoes=[_conv(10000, protocolo="2026.05.1")], saldo=0))
    assert [n["id"] for n in _notas(livro) if n["especie"] == "REPETICAO"] == [1, 2]


def test_o_que_o_caixa_recebeu_no_protocolo_tambem_se_confere():
    livro = _livro(_linha(1, protocolo="2026.05.1", valor=400000, saldo=400000))
    recebidos = {"2026.05.1": [{"quando": "12/05/2026", "valor": 399900},
                               {"quando": "todos os dias", "valor": 900000}]}
    notas = _notas(livro, recebidos)
    assert [(n["especie"], n["valor"]) for n in notas] == [("REPETICAO", 399900)]
    assert _notas(livro, {"2026.05.2": [{"quando": "x", "valor": 400000}]}) == []


# ------------------------------------------------------------------ as folhas


def _numeros(folhas) -> list[int]:
    return [p["id"] for f in folhas if f["tipo"] == "LIVRO" for p in f["linhas"]]


def test_todo_deposito_sai_uma_vez_na_ordem_e_cabe_na_folha():
    linhas = [_linha(n, orcamento_linhas=["13.23 Escritura fictícia: total R$ 100,00"] * (n % 5))
              for n in range(1, 120)]
    folhas = LDR.folhas(_livro(*linhas))
    assert _numeros(folhas) == list(range(1, 120))
    assert [f["numero"] for f in folhas] == list(range(1, len(folhas) + 1))
    for f in folhas:
        assert sum(p["altura"] + 1 for p in f["linhas"]) <= LDR.LINHAS_POR_FOLHA
    assert [f["fecho"] for f in folhas].count(True) == 1 and folhas[-1]["fecho"]


def test_o_deposito_maior_que_a_folha_continua_na_seguinte_sem_perder_linha():
    itens = [f"item fictício {n:03d}" for n in range(1, 131)]
    folhas = LDR.folhas(_livro(_linha(1), _linha(2, orcamento_linhas=itens), _linha(3)))
    do_2 = [p for f in folhas for p in f["linhas"] if p["id"] == 2]
    assert len(do_2) > 2
    assert [x for p in do_2 for x in p["celulas"]["orcamento"]] == itens
    assert [p["continua"] for p in do_2] == [True] * (len(do_2) - 1) + [False]
    assert "continuação" in " ".join(do_2[1]["celulas"]["deposito"])
    for f in folhas:
        assert sum(p["altura"] + 1 for p in f["linhas"]) <= LDR.LINHAS_POR_FOLHA


@pytest.mark.parametrize("itens", range(1, 100))
def test_nenhum_tamanho_de_deposito_estoura_a_folha(itens):
    linhas = [f"linha {n}" for n in range(itens)]
    folhas = LDR.folhas(_livro(*[_linha(n, orcamento_linhas=linhas) for n in range(1, 6)]))
    for f in folhas:
        assert sum(p["altura"] + 1 for p in f["linhas"]) <= LDR.LINHAS_POR_FOLHA
    for n in range(1, 6):
        assert [x for f in folhas for p in f["linhas"] if p["id"] == n
                for x in p["celulas"]["orcamento"]] == linhas


def test_palavra_maior_que_a_coluna_nao_invade_a_do_lado():
    x = _linha(1, protocolo="P" * 90, depositante="ÇÃO " * 30, devolucoes=[_dev(1) | {
        "motivo": "motivo-" * 20}])
    larguras = {c: n for c, _, n in LDR.COLUNAS}
    for c, linhas in LDR._celulas(x).items():
        assert max(map(len, linhas)) <= larguras[c], c
    assert "".join(LDR._celulas(x)["protocolo"]) == "P" * 90


def test_a_coluna_vazia_do_art_198_sai_escrita():
    c = LDR._celulas(_linha(1, protocolo="", diferenca=2500, conversoes=[_conv(100, ato=None)],
                            orcamento="Certidão"))
    texto = {k: " ".join(v) for k, v in c.items()}
    assert texto["protocolo"] == "não consta"
    assert "ato não identificado" in texto["conversao"] and "25,00" in texto["conversao"]
    assert "sem os acréscimos" in texto["orcamento"]
    assert " ".join(LDR._celulas(_linha(1))["orcamento"]) == "não consta"


def test_mes_vazio_tem_uma_folha_e_os_termos_sao_opcao():
    assert [f["tipo"] for f in LDR.folhas(_livro())] == ["LIVRO"]
    com = LDR.folhas(_livro(), termos=True)
    assert [(f["tipo"], f["numero"]) for f in com] == \
        [("ABERTURA", 1), ("LIVRO", 2), ("ENCERRAMENTO", 3)]


# ------------------------------------------------------------------ as telas


def _entrar(casa, usuario: str, papel: str):
    casa["db"].create_user(usuario, f"OPERADOR {papel} DE TESTE", SENHA, papel)
    c = casa["app"].test_client()
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                      c.get("/login").get_data(as_text=True)).group(1)
    c.post("/login", data={"username": usuario, "password": SENHA, "csrf_token": token},
           follow_redirects=True)
    return c


def _rastro(casa, parte: str) -> list[dict]:
    with casa["db"].connect() as con:
        return banco(con).ler("SELECT action, details FROM audit_logs "
                              "WHERE starts_with(action, %s) ORDER BY id", (parte,))


@pytest.fixture
def casa(cg_casa):
    """Três depósitos fictícios: dois quase iguais no mesmo protocolo (um com o
    caixa recebendo o mesmo valor), e um de outro mês, sem protocolo."""
    with cg_casa["db"].transaction() as con:
        bd = banco(con)
        p = bd.escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, criado_em)
               VALUES ('2026.09.907', '2026-09-01', 'NOTAS', '2026-09-01T09:00:00')
               RETURNING id""")[0]["id"]
        ids = []
        for numero, dia, nome, valor, saldo, prot, fim in (
                ("DP2026.09.901", "2026-09-01", "JOSÉ ÇÂNDIDO FICTÍCIO", "1.200,10", "0,00", p, 1),
                ("DP2026.09.902", "2026-09-02", "ANTÔNIA AÇAÍ <b>FICTÍCIA</b>", "1.201,20",
                 "1.201,20", p, 0),
                ("DP2026.10.901", "2026-10-05", "=SOMA(A1) FICTÍCIA", "300,00", "100,00", None, 0)):
            ids.append(bd.escrever(
                """INSERT INTO cx_depositos (numero, data, depositante, valor, saldo,
                       protocolo_id, encerrado, criado_em)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, '2026-09-01T09:00:00') RETURNING id""",
                (numero, dia, nome, valor, saldo, prot, fim))[0]["id"])
        bd.escrever(
            """INSERT INTO cx_deposito_usos (deposito_id, valor_centavos,
                   saldo_depois_centavos, protocolo_id, tabela, ato_id, criado_em)
               VALUES (%s, 120010, 0, %s, 'nt_atos', 9, '2026-09-03T10:00:00')""", (ids[0], p))
        for valor, forma, estornado in (("1.200,00", "PIX", 0), ("1.201,20", "PIX", 1),
                                        ("1.200,10", "DEPOSITO_PREVIO", 0)):
            bd.escrever(
                """INSERT INTO cx_lancamentos (protocolo_id, data, natureza, sentido,
                       forma_pagamento, descricao, valor, estornado, criado_em)
                   VALUES (%s, '2026-09-04', 'RECEBIMENTO', 'ENTRADA', %s, 'Item fictício', %s,
                           %s, '2026-09-04T10:00:00')""", (p, forma, valor, estornado))
    return cg_casa


def test_o_balcao_nao_entra_e_quem_ve_o_livro_ve_o_resto(casa):
    balcao = _entrar(casa, "balcao", "USER")
    for url in TELAS + (BASE + "/imprimir?formato=pdf",):
        assert balcao.get(url).status_code == 403, url
    assert not _rastro(casa, "LIVRO_DEPOSITO_PREVIO")
    anonimo = casa["app"].test_client()
    for url in TELAS:
        r = anonimo.get(url)
        assert r.status_code == 302 and "/login" in r.headers["Location"], url
    for usuario, papel in (("oficial", "ADMIN"), ("gerente", "MANAGER"),
                           ("auditor", "AUDITOR")):
        c = _entrar(casa, usuario, papel)
        for url in TELAS:
            assert c.get(url).status_code == 200, (papel, url)


def _os_quatro_totais(html: str) -> list[str]:
    texto = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    return list(re.search(r"Depositado R\$ ([\d.,-]+) .*?convertido em emolumentos R\$ ([\d.,-]+)"
                          r" .*?devolvido R\$ ([\d.,-]+) .*?saldo R\$ ([\d.,-]+)",
                          texto, re.I).groups())


@pytest.mark.parametrize("ano", ["", "2026", "2025"])
def test_os_totais_da_tela_do_relatorio_do_papel_e_da_planilha_sao_os_mesmos(casa, ano):
    c = _entrar(casa, "oficial", "ADMIN")
    q = f"?ano={ano}" if ano else "?"
    tela = _os_quatro_totais(c.get(BASE + q).get_data(as_text=True))
    assert tela == _os_quatro_totais(c.get(BASE + "/relatorio" + q).get_data(as_text=True))
    assert tela == _os_quatro_totais(c.get(BASE + "/imprimir" + q).get_data(as_text=True))
    corpo = c.get(BASE + "/relatorio" + q + "&formato=csv").data.decode("utf-8-sig")
    total = list(csv.reader(io.StringIO(corpo), delimiter=";"))[-1]
    assert [total[4], total[5], total[6], total[7]] == [t.replace(".", "") for t in tela]
    if ano != "2025":
        assert tela == ["2.701,30", "1.200,10", "0,00", "1.301,20"]


def test_a_planilha_sai_com_acento_e_sem_formula(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    r = c.get(BASE + "/relatorio?formato=csv")
    assert r.mimetype == "text/csv" and r.data.startswith("﻿".encode())
    linhas = list(csv.reader(io.StringIO(r.data.decode("utf-8-sig")), delimiter=";"))
    assert linhas[1][1] == "JOSÉ ÇÂNDIDO FICTÍCIO"
    assert linhas[3][1] == "'=SOMA(A1) FICTÍCIA"
    assert len(linhas) == 1 + 3 + 1


def test_o_papel_tem_as_seis_indicacoes_folha_emissao_e_acento(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    html = c.get(BASE + "/imprimir?mes=2026-09").get_data(as_text=True)
    for coluna in ("I - protocolo", "II - data", "III - valor", "IV - conversão",
                   "V - devolução", "VI - orçamento"):
        assert coluna in html
    assert "JOSÉ ÇÂNDIDO" in html and "ato não localizado no cadastro" in re.sub(r"\s+", " ", html)
    assert "nt_atos" not in html
    assert "&lt;b&gt;" in html and "<b>FICT" not in html
    assert "DP2026.10.901" not in html                        # outro mês
    assert "Folha 1 de 1" in html and "09/2026" in html
    assert re.search(r"Emitido em \d\d/\d\d/\d{4} às \d\d:\d\d por OPERADOR ADMIN", html)
    assert "Termo de abertura" not in html and "Rubrica" not in html
    assert 'charset="utf-8"' in html


def test_o_papel_ignora_situacao_e_protocolo(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    html = c.get(BASE + "/imprimir?mes=2026-09&situacao=encerrado&protocolo=x")
    assert "DP2026.09.901" in html.get_data(as_text=True)
    assert "DP2026.09.902" in html.get_data(as_text=True)


def test_os_termos_so_saem_se_pedidos_e_o_numero_e_so_digito(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    html = c.get(BASE + "/imprimir?ano=2026&termos=1&numero=3").get_data(as_text=True)
    assert "Termo de abertura" in html and "Termo de encerramento" in html
    assert "Depósito Prévio nº 3" in html and "Folha 1 de 3" in html and "Rubrica" in html
    assert "Contém 3 folha(s)" in html
    html = c.get(BASE + "/imprimir?termos=1&numero=3%3Cx").get_data(as_text=True)
    assert "nº ________" in html and "3&lt;x" not in html


def test_mes_vazio_abre_nas_tres_telas(casa):
    c = _entrar(casa, "auditor", "AUDITOR")
    q = "?mes=2026-07"
    assert "Nenhum depósito prévio" in c.get(BASE + "/relatorio" + q).get_data(as_text=True)
    assert "0 ponto(s) a conferir" in c.get(BASE + "/pendencias" + q).get_data(as_text=True)
    papel = c.get(BASE + "/imprimir" + q).get_data(as_text=True)
    assert "Nenhum depósito prévio no período" in papel and "Folha 1 de 1" in papel


def test_as_pendencias_mostram_as_quatro_especies_sem_afirmar_duplicidade(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    html = c.get(BASE + "/pendencias").get_data(as_text=True)
    assert "A conferir com o depósito DP2026.09.902" in html
    # o estornado e o uso do próprio depósito ficam fora: só os 1.200,00 do Pix
    assert "A conferir com o que o caixa recebeu no protocolo 2026.09.907 (04/09/2026): " \
           "R$ 1.200,00" in html
    assert "não aponta protocolo" in html                    # DP2026.10.901
    assert "o saldo do cadastro é R$ 100,00" in html
    assert "duplicid" not in html.lower() and "duplicad" not in html.lower()
    corpo = c.get(BASE + "/pendencias?formato=csv&mes=2026-10").data.decode("utf-8-sig")
    linhas = list(csv.reader(io.StringIO(corpo), delimiter=";"))
    assert linhas[0] == list(LDR.CABECALHO_DAS_PENDENCIAS) and len(linhas) == 3


def test_cada_emissao_fica_na_auditoria_sem_nome_nem_valor(casa):
    c = _entrar(casa, "gerente", "MANAGER")
    c.get(BASE + "/relatorio?mes=2026-09")                   # ver não é emitir
    c.get(BASE + "/pendencias")
    assert not _rastro(casa, "LIVRO_DEPOSITO_PREVIO")
    c.get(BASE + "/imprimir?mes=2026-09&termos=1")
    c.get(BASE + "/relatorio?formato=csv&situacao=aberto")
    c.get(BASE + "/pendencias?formato=csv")
    rastro = _rastro(casa, "LIVRO_DEPOSITO_PREVIO")
    assert [x["action"] for x in rastro] == [
        "LIVRO_DEPOSITO_PREVIO_EMITIDO", "LIVRO_DEPOSITO_PREVIO_EXPORTADO",
        "LIVRO_DEPOSITO_PREVIO_PENDENCIAS_EXPORTADAS"]
    assert json.loads(rastro[0]["details"]) == {"mes": "2026-09", "formato": "html",
                                                "folhas": 3, "termos": True}
    for x in rastro:
        assert "FICT" not in x["details"] and "1.20" not in x["details"]


def test_o_pdf_sai_pelo_chrome_e_a_falha_volta_com_a_frase(casa, monkeypatch):
    c = _entrar(casa, "oficial", "ADMIN")
    vistos = []
    monkeypatch.setattr(PDFIMP, "pdf_de_html_chrome",
                        lambda html, **k: vistos.append(html) or b"%PDF-1.4 ensaio")
    r = c.get(BASE + "/imprimir?formato=pdf&ano=2026")
    assert r.mimetype == "application/pdf" and r.data.startswith(b"%PDF")
    assert r.headers["Content-Disposition"].startswith("inline")
    assert "DP2026.09.901" in vistos[0]
    assert len(_rastro(casa, "LIVRO_DEPOSITO_PREVIO_EMITIDO")) == 1

    def falha(html, **k):
        raise PDFIMP.PdfError("O Chrome nao devolveu o PDF desta vez.")

    monkeypatch.setattr(PDFIMP, "pdf_de_html_chrome", falha)
    r = c.get(BASE + "/imprimir?formato=pdf&ano=2026")
    assert r.status_code == 302 and "ano=2026" in r.headers["Location"]
    assert "Abrir para imprimir" in c.get(r.headers["Location"]).get_data(as_text=True)
    assert len(_rastro(casa, "LIVRO_DEPOSITO_PREVIO_EMITIDO")) == 1   # não saiu, não anota


@pytest.mark.parametrize("tela", ["relatorio", "pendencias", "imprimir"])
def test_filtro_invalido_volta_com_a_frase_e_nao_gira(casa, tela):
    c = _entrar(casa, "oficial", "ADMIN")
    r = c.get(f"{BASE}/{tela}?mes=2026-13")
    assert r.status_code == 302 and "2026-13" not in r.headers["Location"]
    assert "AAAA-MM" in c.get(r.headers["Location"]).get_data(as_text=True)


def test_nada_disto_escreve_no_deposito_nem_no_caixa(casa):
    def retrato():
        with casa["db"].connect() as con:
            bd = banco(con)
            return [bd.ler(f"SELECT * FROM {t} ORDER BY id") for t in (
                "cx_depositos", "cx_deposito_usos", "cx_lancamentos", "cx_protocolos")]

    c = _entrar(casa, "oficial", "ADMIN")
    antes = retrato()
    for url in TELAS:
        assert c.get(url).status_code == 200
    assert retrato() == antes


def test_a_tela_do_livro_leva_ao_relatorio_e_as_pendencias(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    html = c.get(BASE + "?ano=2026").get_data(as_text=True)
    assert f'{BASE}/relatorio?ano=2026' in html and f'{BASE}/pendencias?ano=2026' in html
    rel = c.get(BASE + "/relatorio?ano=2026").get_data(as_text=True)
    assert f'action="{BASE}/imprimir"' in rel and 'name="ano" value="2026"' in rel


# ------------------------------------------- o número, e nunca o id (D1 do #607)


@pytest.fixture
def com_vinculos(cg_casa):
    """Prenotações e atos cujo NÚMERO não é o id da linha, como na vida: o id da
    prenotação 5003 é pequeno, e existe outra com o número dela."""
    with cg_casa["db"].transaction() as con:
        bd = banco(con)

        def novo(sql, *params):
            return int(bd.escrever(sql + " RETURNING id", params)[0]["id"])

        def prenotacao(numero):
            return novo("""INSERT INTO ri_protocolos (numero, livro, data_prenotacao, criado_em)
                           VALUES (%s, '1A', '2026-09-01', '2026-09-01T09:00:00')""", numero)

        ids = {"p5003": prenotacao(5003), "p5004": prenotacao(5004)}
        ids["do_id"] = prenotacao(ids["p5003"])      # o número dela é o id da 5003
        ids["escritura"] = novo(
            """INSERT INTO nt_atos (tipo, livro, folha, termo, data, criado_em)
               VALUES ('ESCRITURA', '77', '41', 8, '2026-09-01', '2026-09-01T09:00:00')""")
        ids["minuta"] = novo("INSERT INTO nt_atos (tipo, data, criado_em) "
                             "VALUES ('PROCURACAO', '2026-09-01', '2026-09-01T09:00:00')")
        ids["minuta2"] = novo("INSERT INTO nt_atos (tipo, data, criado_em) "
                              "VALUES ('PROCURACAO', '2026-09-01', '2026-09-01T09:00:00')")
        mat = novo("INSERT INTO ri_matriculas (numero, criado_em) VALUES ('88123', '2026-09-01T09:00:00')")
        ids["registro"] = novo("INSERT INTO ri_atos (matricula_id, tipo, numero, lavrado_em, hash_ato) "
                               "VALUES (%s, 'R', 4, '2026-09-01T09:00:00', '2026-09-01T09:00:00')", mat)
        ids["certidao"] = novo(
            """INSERT INTO ri_certidoes (numero, ano, tipo, data_emissao, emitida_em)
               VALUES (9012, 2026, 'INTEIRO_TEOR', '2026-09-01', '2026-09-01T09:00:00')""")
        ids["firma"] = novo("INSERT INTO nt_reconhecimentos (data, selo, criado_em) "
                            "VALUES ('2026-09-01', 'SELOFICTICIO01', '2026-09-01T09:00:00')")

        def deposito(numero, valor, **colunas):
            nomes = ", ".join(colunas)
            return novo(
                f"""INSERT INTO cx_depositos (numero, data, depositante, valor, saldo,
                        criado_em, {nomes})
                    VALUES (%s, '2026-09-05', 'DEPOSITANTE FICTÍCIO', %s, %s, '2026-09-01T09:00:00',
                            {", ".join(["%s"] * len(colunas))})""",
                numero, valor, valor, *colunas.values())

        ids["dep"] = deposito("DP2026.09.951", "90,00", ri_protocolo_id=ids["p5003"])
        deposito("DP2026.09.952", "90,00", ri_protocolo_id=ids["p5003"])
        deposito("DP2026.09.953", "70,00", ri_protocolo_id=ids["do_id"])
        deposito("DP2026.09.954", "60,00", nt_ato_id=ids["escritura"])
        # duas minutas diferentes, com o mesmo texto e o mesmo valor
        deposito("DP2026.09.955", "50,00", nt_ato_id=ids["minuta"])
        deposito("DP2026.09.956", "50,00", nt_ato_id=ids["minuta2"])
        for tabela, chave in (("ri_atos", "registro"), ("ri_certidoes", "certidao"),
                              ("nt_reconhecimentos", "firma"), ("ri_protocolos", "p5004"),
                              ("nt_atos", "escritura")):
            bd.escrever(
                """INSERT INTO cx_deposito_usos (deposito_id, valor_centavos,
                       saldo_depois_centavos, tabela, ato_id, criado_em)
                   VALUES (%s, 100, 0, %s, %s, '2026-09-06T10:00:00')""",
                (ids["dep"], tabela, ids[chave]))
    return cg_casa | {"ids": ids}


def _depositos_do_csv(c, q: str) -> list[list[str]]:
    corpo = c.get(BASE + "/relatorio?formato=csv" + q).data.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(corpo), delimiter=";"))[1:-1]


ATOS_ESCRITOS = ("matrícula 88123, R-04", "Certidão do RI nº 9012/2026",
                 "Notas — reconhecimento de firma, selo SELOFICTICIO01",
                 "prenotação 5004/1A", "Escritura pública, Livro 77, folha 41, termo 8")


def test_o_papel_o_csv_e_a_tela_mostram_o_numero_e_nao_o_id(com_vinculos):
    c = _entrar(com_vinculos, "oficial", "ADMIN")
    papel = re.sub(r"\s+", " ", c.get(BASE + "/imprimir").get_data(as_text=True))
    tela = re.sub(r"\s+", " ", c.get(BASE).get_data(as_text=True))
    linhas = {x[0]: x for x in _depositos_do_csv(c, "")}
    assert linhas["DP2026.09.951"][2] == "Título 5003/1A - RI"
    assert linhas["DP2026.09.953"][2] == f"Título {com_vinculos['ids']['p5003']}/1A - RI"
    assert linhas["DP2026.09.954"][2] == "Notas: Escritura pública, Livro 77, folha 41, termo 8"
    assert linhas["DP2026.09.955"][2].endswith("ainda sem livro e folha")
    for texto in (papel, tela, linhas["DP2026.09.951"][10]):
        for ato in ATOS_ESCRITOS:
            assert ato in texto, ato
    for texto in (papel, tela, str(linhas)):
        assert "Título 5003/1A" in texto
        assert "prenotação do RI nº" not in texto and "ato de Notas nº" not in texto
        for tabela in ("nt_atos", "ri_atos", "ri_certidoes", "nt_reconhecimentos",
                       "ri_protocolos"):
            assert tabela not in texto, tabela


def test_o_filtro_acha_pelo_numero_da_prenotacao_e_nunca_pelo_id(com_vinculos):
    c = _entrar(com_vinculos, "oficial", "ADMIN")
    assert com_vinculos["ids"]["p5003"] != 5003

    def achados(pedido):
        return [x[0] for x in _depositos_do_csv(c, f"&protocolo={pedido}")]

    assert achados("5003") == achados("5003/1A") == ["DP2026.09.951", "DP2026.09.952"]
    # o id da 5003 é o NÚMERO de outra prenotação: só o depósito dela aparece
    assert achados(com_vinculos["ids"]["p5003"]) == ["DP2026.09.953"]
    assert achados("5004") == [] and achados("ri:%d" % com_vinculos["ids"]["p5003"]) == []


def test_as_pendencias_casam_pelo_vinculo_e_escrevem_o_numero(com_vinculos):
    c = _entrar(com_vinculos, "oficial", "ADMIN")
    html = c.get(BASE + "/pendencias").get_data(as_text=True)
    assert "no mesmo protocolo ou título: Título 5003/1A - RI." in html
    assert f"ri:{com_vinculos['ids']['p5003']}" not in html
    corpo = c.get(BASE + "/pendencias?formato=csv").data.decode("utf-8-sig")
    repete = [x for x in csv.reader(io.StringIO(corpo), delimiter=";")
              if x[0] == LDR.ESPECIES["REPETICAO"]]
    # as duas minutas têm o mesmo texto e o mesmo valor, e não são o mesmo ato
    assert [(x[1], x[4]) for x in repete] == [("DP2026.09.951", "Título 5003/1A - RI"),
                                             ("DP2026.09.952", "Título 5003/1A - RI")]
    # o ato identificado continua valendo como identificado
    assert LDR.ESPECIES["SEM_ATO"] not in corpo


def test_a_prenotacao_do_deposito_com_protocolo_do_caixa_tambem_filtra(com_vinculos):
    with com_vinculos["db"].transaction() as con:
        bd = banco(con)
        p = bd.escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, criado_em)
               VALUES ('2026.09.977', '2026-09-01', 'RI', '2026-09-01T09:00:00') RETURNING id""")[0]["id"]
        bd.escrever("UPDATE cx_depositos SET protocolo_id = %s WHERE numero = 'DP2026.09.952'",
                    (p,))
    c = _entrar(com_vinculos, "oficial", "ADMIN")
    for pedido in ("5003", "2026.09.977"):
        assert "DP2026.09.952" in [x[0] for x in _depositos_do_csv(c, f"&protocolo={pedido}")]
    linha = [x for x in _depositos_do_csv(c, "&protocolo=2026.09.977")][0]
    assert linha[2] == "2026.09.977"


def test_toda_tabela_de_ato_se_identifica_sem_o_nome_da_tabela(com_vinculos):
    """A tabela nova em `TABELAS_DE_ATO` entra aqui sozinha: a consulta tem de
    rodar e o texto não pode trazer o nome da tabela."""
    import ato_selado as AS
    with com_vinculos["db"].connect() as con:
        textos = LDP.identificar_atos(banco(con), [
            (t, i) for t in [*AS.TABELAS_DE_ATO, "tabela_que_nao_existe"] for i in range(1, 8)])
    for (tabela, _), texto in textos.items():
        assert texto and tabela not in texto, (tabela, texto)
    assert textos[("tabela_que_nao_existe", 1)] == "ato não localizado no cadastro"


def test_protocolo_sem_fim_e_recusado_e_nao_chega_a_auditoria(casa):
    c = _entrar(casa, "oficial", "ADMIN")
    r = c.get(BASE + "/relatorio?formato=csv&protocolo=" + "9" * 5000)
    assert r.status_code == 302 and "999" not in r.headers["Location"]
    assert not _rastro(casa, "LIVRO_DEPOSITO_PREVIO")
