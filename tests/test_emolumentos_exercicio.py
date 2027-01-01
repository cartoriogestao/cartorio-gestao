"""A virada da tabela de emolumentos: carga de 2027 e a escolha pelo protocolo.

`emolumentos_2026.json` é a tabela de 2026 INTEIRA da casa (571 itens e 270
faixas, valores públicos do Tribunal). `anexo_tjma_2027.txt` é o texto do PDF da
Resolução-GP 120/2026; conferir uma contra a outra vezes o índice é conferir
duas fontes independentes. Os testes remontam o PDF e o enviam, como na tela.

NENHUM ANO NO PROGRAMA: há um teste que carrega 2028, com uma Resolução
inventada, sem mudar uma linha do sistema.

A regra que mais importa: o ato PROTOCOLIZADO em 2026 não leva o reajuste
(art. 1º, parágrafo único), mesmo cobrado e selado em 2027.
"""
from __future__ import annotations

import functools
import io
import json
import re
import sqlite3
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste      # noqa: E402

import ato_selado as AS                           # noqa: E402
import custas                                     # noqa: E402
import emolumentos as EMOL                        # noqa: E402
import emolumentos_anexo as ANEXO                 # noqa: E402
import emolumentos_exercicio as EXERC             # noqa: E402
from bd_nativo import banco                       # noqa: E402
from caixa_schema import centavos, init_caixa_schema  # noqa: E402

BASE = json.loads((Path(__file__).parent / "emolumentos_2026.json").read_text("utf-8"))
AGORA = "2027-01-04T08:00:00"
V26, V27, V28 = 10022, 20270101, 20280101
TEXTO_2027 = (Path(__file__).parent / "anexo_tjma_2027.txt").read_text("utf-8")


@functools.lru_cache(maxsize=None)
def pdf_de(texto: str) -> bytes:
    """Um PDF com este texto, uma linha por linha."""
    import pymupdf
    linhas, doc = [x.rstrip() for x in texto.split("\n")], pymupdf.open()
    for n in range(0, len(linhas), 60):
        doc.new_page(width=1400, height=800).insert_text(
            (20, 30), linhas[n:n + 60], fontsize=8)
    return doc.tobytes()


def resolucao_de_2028(indice: str = "1.03", **trocas) -> str:
    """Uma Resolução INVENTADA para 2028: a de 2027 com 3% a mais."""
    k, lido = Decimal(indice), ANEXO.ler_texto(TEXTO_2027)
    vezes = lambda c: int((Decimal(c) * k).quantize(Decimal(1), ROUND_HALF_UP))
    br = lambda c: "R$ " + f"{c / 100:,.2f}".replace(",", "x").replace(".", ",").replace("x", ".")
    artigos = TEXTO_2027[:TEXTO_2027.index("TABELA XIII")]
    for velho, novo in (("Nº 120, DE 14 DE DEZEMBRO DE 2026", "Nº 999, DE 10 DE DEZEMBRO DE 2027"),
                        ("monetariamente em 4,888680%", "monetariamente em 3,000000%"),
                        ("1º de janeiro de 2027", "1º de janeiro de 2028"),
                        ("R$ 22.426,18", br(vezes(lido["teto"])))):
        assert velho in artigos
        artigos = artigos.replace(velho, novo)
    linhas = [artigos, "TABELA XIII"]
    for codigo, v in lido["itens"].items():
        novo = trocas.get(codigo) or [vezes(x) for x in v[:5]]
        faixa = ""
        if codigo in lido["limites"]:
            de, ate = lido["limites"][codigo]
            de = vezes(de - 1) + 1 if de else 0
            faixa = (f"A partir de {br(de)}" if ate is None
                     else f"De {br(de)} a {br(vezes(ate))}" if de else f"Até {br(vezes(ate))}")
        linhas.append(" ".join([codigo, "Ato", faixa, *map(br, novo), br(sum(novo))]))
    return "\n".join(linhas)


def receber(con, texto: str = TEXTO_2027, **k) -> dict:
    return EXERC.receber(con, pdf_de(texto), agora=AGORA, **k)


def semear_2026(bd) -> None:
    """A tabela como está na produção: uma vigência marcada, SEM período."""
    bd.escrever("INSERT INTO cx_vigencias(codigo, descricao, vigente, servicos, faixas) "
                "VALUES (10021,'Vigência 10021',0,0,0), (%s,'Vigência 10022',1,571,270)", (V26,))
    for cod, tj, desc, ativo, e, ferc, femp, fadep, ferrfis, total in BASE["servicos"]:
        bd.escrever("INSERT INTO cx_servicos(codigo, codigo_tj, descricao, descricao_norm, ativo) "
                    "VALUES (%s,%s,%s,%s,%s)", (cod, tj, desc, EMOL._norm(desc), ativo))
        bd.escrever("INSERT INTO cx_servico_valores(servico, vigencia, emolumentos, ferc, femp, "
                    "fadep, ferrfis, total) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (cod, V26, e, ferc, femp, fadep, ferrfis, total))
    for tab, tj, de, ate, e, ferc, femp, fadep, ferrfis, total in BASE["faixas"]:
        bd.escrever("INSERT INTO cx_faixas(tabela, vigencia, de, ate, codigo_tj, emolumentos, ferc, "
                    "femp, fadep, ferrfis, total) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (tab, V26, de, ate, tj, e, ferc, femp, fadep, ferrfis, total))


@pytest.fixture()
def con():
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    for t in ("users", "ri_protocolos", "ri_matriculas"):
        c.execute(f"CREATE TABLE IF NOT EXISTS {t} (id INTEGER PRIMARY KEY)")
    init_caixa_schema(c)
    semear_2026(banco(c))
    receber(c)
    c.commit()
    return c


@pytest.fixture()
def hoje(monkeypatch):
    """Põe o relógio das custas no dia pedido."""
    def por(dia: str):
        class Dia(date):
            @classmethod
            def today(cls):
                return cls.fromisoformat(dia)
        monkeypatch.setattr(custas, "date", Dia)
        monkeypatch.setattr(EMOL, "date", Dia)
    return por


@pytest.fixture()
def casa(cg_casa_logada, hoje):
    with cg_casa_logada["db"].transaction() as c:
        bd = banco(c)
        for t in ("cx_servico_valores", "cx_faixas", "cx_servicos", "cx_vigencias",
                  "cx_tabelas_recebidas"):
            bd.escrever(f"DELETE FROM {t}")
        semear_2026(bd)
        receber(c)
    hoje("2027-01-04")
    return cg_casa_logada


def protocolo(con, abertura: str, *, tipo="SERVICO", desde=None) -> int:
    return int(banco(con).escrever(
        "INSERT INTO cx_protocolos(numero, data_abertura, tipo, servico_desde, criado_em) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (f"P{abertura}{tipo}{desde}", abertura, tipo, desde, AGORA))[0]["id"])


def servico(tj: str) -> int:
    return next(s[0] for s in BASE["servicos"] if s[1] == tj)


# ------------------------------------------------------------------- a carga

def test_a_tabela_de_2027_e_a_de_2026_vezes_o_indice_em_todos_os_itens(con):
    s = EXERC.situacao(con)
    assert (s["nova"]["impede"], s["nova"]["confirmar"], s["ultima"]) == ([], [], None)
    assert (s["nova"]["itens"], s["nova"]["faixas"]) == (430, 270)
    assert (s["nova"]["norma"], s["nova"]["inicio"], s["nova"]["indice_br"], s["nova"]["teto_br"]) == (
        "Resolução-GP TJMA nº 120/2026", "2027-01-01", "4,88868%", "22.426,18")


def test_receber_o_pdf_nao_muda_preco_nenhum(con, hoje):
    hoje("2027-01-04")
    bd = banco(con)
    assert bd.valor("SELECT count(*) FROM cx_vigencias") == 2
    assert bd.valor("SELECT count(*) FROM cx_servico_valores") == 571
    assert EMOL.valor_do_servico(con, servico("16.1"))["total"] == "43,37"


def test_o_ano_seguinte_entra_so_com_o_pdf(con, hoje):
    """2028 com uma Resolução inventada: nenhuma linha do programa fala nesse ano."""
    EXERC.carregar(con, agora=AGORA)
    receber(con, resolucao_de_2028())
    nova = EXERC.situacao(con)["nova"]
    assert (nova["codigo"], nova["impede"], nova["confirmar"]) == (V28, [], [])
    rel = EXERC.carregar(con, agora=AGORA)
    assert (rel["vigencia"], rel["anterior"], rel["itens"], rel["faixas"]) == (V28, V27, 430, 270)
    periodos = [tuple(r.values()) for r in banco(con).ler(
        "SELECT codigo, inicio, fim FROM cx_vigencias WHERE inicio IS NOT NULL ORDER BY inicio")]
    assert periodos == [(V26, "2026-01-01", "2026-12-31"), (V27, "2027-01-01", "2027-12-31"),
                        (V28, "2028-01-01", None)]
    hoje("2028-01-03")
    for dia, vig, total in (("2026-12-30", V26, "43,37"), ("2027-12-30", V27, "45,48"),
                            ("2028-01-03", V28, "46,85")):
        pid = protocolo(con, dia)
        v = EMOL.vigencia_do_protocolo(con, pid)
        assert (v, EMOL.calcular_item(con, servico=servico("16.1"), vigencia=v)["total"]) == (vig, total)
        selo = EXERC.versao_no_envelope(con, _envelopes()[0], protocolo_id=pid, hoje="2028-01-03")
        assert selo["dadosSelo"]["versaoTabelaDeCustas"] == "02" + dia[:4] + "0101"


def test_item_que_o_tribunal_mudou_fora_do_indice_so_entra_com_o_aceite(con):
    EXERC.carregar(con, agora=AGORA)
    receber(con, resolucao_de_2028(**{"16.1": [5000, 150, 200, 200, 50]}))
    nova = EXERC.situacao(con)["nova"]
    assert nova["impede"] == [] and [x[:5] for x in nova["confirmar"]] == ["16.1:"]
    with pytest.raises(EXERC.ExercicioError, match="16.1.*Nada foi gravado"):
        EXERC.carregar(con, agora=AGORA)
    rel = EXERC.carregar(con, agora=AGORA, aceitar=True, por="FULANA DE EXEMPLO")
    assert len(rel["aceitos"]) == 1
    guardado = banco(con).um("SELECT * FROM cx_tabelas_recebidas WHERE codigo=%s", (V28,))
    assert guardado["carregada_por"] == "FULANA DE EXEMPLO" and "16.1" in guardado["aceitos"]
    assert EMOL.valor_do_servico(con, servico("16.1"), V28)["total"] == "56,00"


@pytest.mark.parametrize("trocar,por,diz", [
    ("monetariamente em 4,888680%", "monetariamente em 6,888680%", "índice está errado"),
    ("16.1 Prenotações de título levado a registro R$ 40,61",
     "16.1 Prenotações de título levado a registro R$ 40,71", "16.1: no PDF, a soma"),
    ("16.3.3 De R$ 8.068,65 a", "16.3.3 De R$ 8.100,00 a", "buraco ou sobra"),
    ("estabelecido em R$ 22.426,18", "estabelecido em R$ 22.000,00", "limite máximo"),
    ("16.3.4 De", "16.3.99 De", "faixa 16.3.4: só existe em uma")])
def test_tabela_quebrada_nao_entra_nem_com_o_aceite(con, trocar, por, diz):
    assert TEXTO_2027.count(trocar) == 1
    receber(con, TEXTO_2027.replace(trocar, por))
    assert any(diz in x for x in EXERC.situacao(con)["nova"]["impede"])
    with pytest.raises(EXERC.ExercicioError, match="Nada foi gravado"):
        EXERC.carregar(con, agora=AGORA, aceitar=True)
    assert banco(con).valor("SELECT count(*) FROM cx_vigencias") == 2


def test_o_valor_sem_cifrao_do_pdf_do_malote_e_lido(con):
    """No PDF do malote, o «R$» de alguns valores some (visto no 16.3.8 e no 16.45.16)."""
    linha = "16.3.8 De R$ 24.623,53 a R$ 30.779,38 R$ 451,07 R$ 13,53 R$ 18,04"
    assert TEXTO_2027.count(linha) == 1
    receber(con, TEXTO_2027.replace(linha, linha.replace("R$ 13,53 R$", "13,53 ")))
    nova = EXERC.situacao(con)["nova"]
    assert (nova["impede"], nova["confirmar"]) == ([], [])


def test_linha_que_perdeu_numeros_impede_e_a_tela_diz_onde_baixar(casa):
    """O 13.1.23 do malote veio sem os limites da faixa e sem o FERC."""
    linha = next(x for x in TEXTO_2027.split("\n") if x.startswith("13.1.23 "))
    quebrada = "13.1.23 De R$ a R$ R$ 16.201,22 R$ R$ 648,05 R$ 648,05 R$ 162,01 R$ 18.145,37"
    with casa["db"].transaction() as con:
        receber(con, TEXTO_2027.replace(linha, quebrada))
        assert "13.1.23: no PDF, só li parte dos valores" in EXERC.situacao(con)["nova"]["impede"]
        with pytest.raises(EXERC.ExercicioError, match="Nada foi gravado"):
            EXERC.carregar(con, agora=AGORA, aceitar=True)
    html = casa["c"].get("/caixa/emolumentos").get_data(as_text=True)
    assert "baixe a Resolução no site do Tribunal" in html and "Carregar a tabela nova" not in html


def test_item_que_sumiu_do_anexo_avisa_que_fica_sem_preco(con):
    linha = next(x for x in TEXTO_2027.split("\n") if x.startswith("16.1 "))
    receber(con, TEXTO_2027.replace(linha, ""))
    nova = EXERC.situacao(con)["nova"]
    assert nova["confirmar"] == ["16.1: custa 43,37 hoje e não está no anexo; ficará SEM PREÇO (0,00)"]
    with pytest.raises(EXERC.ExercicioError, match="SEM PREÇO.*Nada foi gravado"):
        EXERC.carregar(con, agora=AGORA)


def test_sem_a_regra_do_protocolado_a_tela_pede_o_aceite(con):
    receber(con, TEXTO_2027.replace("não será aplicado", "será aplicado"))
    nova = EXERC.situacao(con)["nova"]
    assert nova["impede"] == [] and len(nova["confirmar"]) == 1 and "protocolizado" in nova["confirmar"][0]


def test_redacao_nova_o_admin_digita_o_que_faltou_e_nao_contraria_o_pdf(con):
    outra = TEXTO_2027.replace("entra em vigor no dia 1º de janeiro de 2027", "produz efeitos já")
    with pytest.raises(EXERC.ExercicioError, match="entra em vigor"):
        receber(con, outra)
    assert receber(con, outra, informado={"inicio": "2027-01-01", "indice": ""})["codigo"] == V27
    with pytest.raises(EXERC.ExercicioError, match="não é o que o PDF diz"):
        receber(con, informado={"indice": "5,10"})
    assert receber(con, informado={"indice": "4,88868", "teto": "R$ 22.426,18"})["codigo"] == V27
    for errado in ({"inicio": "ontem"}, {"indice": "x"}, {"teto": "mil"}):
        with pytest.raises(EXERC.ExercicioError, match="não serve"):
            receber(con, outra, informado=errado)


@pytest.mark.parametrize("arquivo,diz", [(b"", "Escolha o PDF"), (b"PK zip", "não é um PDF"),
                                         (b"%PDF-1.4 quebrado", "não abre"),
                                         (pdf_de("curto"), "não tem texto"),
                                         (pdf_de("Outro ofício qualquer. " * 20), "Não achei no PDF")],
                         # nome fixo: o /ID do PDF gerado muda a cada segundo, e os processos do xdist
                         # coletavam casos de nome diferente («Different tests were collected»)
                         ids=["vazio", "zip", "pdf_quebrado", "pdf_sem_texto", "outro_pdf"])
def test_arquivo_errado_e_recusado_em_portugues(con, arquivo, diz):
    with pytest.raises(EXERC.ExercicioError, match=diz + ".*Nada foi gravado"):
        EXERC.receber(con, arquivo, agora=AGORA)
    assert EXERC.situacao(con)["nova"]["codigo"] == V27, "a que esperava continua"


def test_outro_pdf_troca_o_que_esperava_e_o_carregado_nao_volta(con):
    receber(con, TEXTO_2027 + "\n")
    assert banco(con).valor("SELECT count(*) FROM cx_tabelas_recebidas") == 1
    with pytest.raises(EXERC.ExercicioError, match="mudou depois"):
        EXERC.carregar(con, agora=AGORA, sha256="de-outro-arquivo")
    EXERC.carregar(con, agora=AGORA, sha256=EXERC.situacao(con)["nova"]["sha256"])
    with pytest.raises(EXERC.ExercicioError, match="Já há tabela carregada"):
        receber(con)


def test_sem_pdf_enviado_nao_ha_o_que_carregar(con):
    banco(con).escrever("DELETE FROM cx_tabelas_recebidas")
    assert EXERC.situacao(con) == {"nova": None, "ultima": None}
    with pytest.raises(EXERC.ExercicioError, match="Envie primeiro"):
        EXERC.carregar(con, agora=AGORA)


def test_a_carga_so_acrescenta_e_nao_toca_na_de_2026(con, hoje):
    hoje("2026-12-31")
    bd = banco(con)
    ler = lambda v: (bd.ler("SELECT * FROM cx_servico_valores WHERE vigencia=%s ORDER BY id", (v,)),
                     bd.ler("SELECT * FROM cx_faixas WHERE vigencia=%s ORDER BY id", (v,)))
    antes, servicos = ler(V26), bd.ler("SELECT * FROM cx_servicos ORDER BY codigo")
    rel = EXERC.carregar(con, agora=AGORA)
    assert ler(V26) == antes
    assert bd.ler("SELECT * FROM cx_servicos ORDER BY codigo") == servicos
    novos, faixas = ler(V27)
    assert (len(novos), len(faixas), rel["itens"], rel["faixas"]) == (571, 270, 430, 270)
    # só o FERC do 15.17, que o Tribunal arredonda assim também em 2026
    assert [d["servico"] for d in EMOL.conferir_fundos(con, V27)["exemplos"]] == [servico("15.17")]
    for r in novos + faixas:
        assert centavos(r["total"]) == sum(
            centavos(r[c]) for c in ("emolumentos", "ferc", "femp", "fadep", "ferrfis"))


def test_carregar_duas_vezes_nao_duplica(con, hoje):
    hoje("2026-12-31")
    EXERC.carregar(con, agora=AGORA)
    assert EXERC.carregar(con, agora=AGORA)["ja_carregada"] is True
    assert banco(con).valor("SELECT count(*) FROM cx_faixas WHERE vigencia=%s", (V27,)) == 270


def test_um_valor_que_nao_fecha_recusa_a_tabela_inteira(con):
    bd = banco(con)
    bd.escrever("UPDATE cx_servico_valores SET emolumentos='99,99' WHERE servico=%s AND vigencia=%s",
                (servico("16.1"), V26))
    with pytest.raises(EXERC.ExercicioError, match="16.1.*Nada foi gravado"):
        EXERC.carregar(con, agora=AGORA)
    assert bd.valor("SELECT count(*) FROM cx_vigencias WHERE codigo=%s", (V27,)) == 0


@pytest.mark.parametrize("sql", [
    "DELETE FROM cx_servico_valores WHERE servico=%s" % servico("16.1"),
    "DELETE FROM cx_faixas WHERE codigo_tj='16.3.4'",
    "UPDATE cx_faixas SET de='9.000,00' WHERE codigo_tj='16.3.4'"])
def test_item_ou_faixa_faltando_ou_deslocada_recusa(con, sql):
    banco(con).escrever(sql)
    with pytest.raises(EXERC.ExercicioError):
        EXERC.carregar(con, agora=AGORA)


def test_importar_do_sistema_antigo_nao_apaga_a_tabela_de_2027(con, tmp_path):
    EXERC.carregar(con, agora=AGORA)
    for nome in ("dom_servico.jsonl", "dom_servico_tabela.jsonl"):
        (tmp_path / nome).write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="Nada foi alterado"):
        EMOL.importar(con, tmp_path)
    assert banco(con).valor("SELECT count(*) FROM cx_faixas WHERE vigencia=%s", (V27,)) == 270


# ----------------------------------------------------- quem escolhe é a data

def test_sem_a_carga_nada_muda(con, hoje):
    hoje("2027-01-04")
    assert EMOL.vigencia_em_vigor(con) == V26
    assert EMOL.valor_do_servico(con, servico("16.1"))["vigencia"] == V26


def test_a_tabela_vira_sozinha_em_1_de_janeiro(con, hoje):
    hoje("2026-12-31")
    EXERC.carregar(con, agora=AGORA)
    assert EMOL.vigencia_em_vigor(con) == V26
    assert EMOL.teto_geral(con) == 2138093
    hoje("2027-01-01")                      # ninguém tocou no banco
    assert EMOL.vigencia_em_vigor(con) == V27
    assert EMOL.valor_do_servico(con, servico("16.1"))["total"] == "45,48"
    assert EMOL.teto_geral(con) == 2242618  # art. 2º da Resolução
    achado = [r for r in EMOL.buscar(con, "16.1") if r["codigo_tj"] == "16.1"][0]
    assert achado["total"] == "45,48"


def test_o_ato_de_antes_de_2026_nao_salta_para_a_tabela_de_2027(con, hoje):
    hoje("2027-01-04")
    antes = custas.vigencia_do_dia(con, "2025-06-10")["codigo"]
    EXERC.carregar(con, agora=AGORA)
    v = custas.vigencia_do_dia(con, "2025-06-10")
    assert (v["codigo"], v["exata"]) == (antes, False) == (V26, False)


@pytest.mark.parametrize("abertura,tipo,desde,vigencia,total", [
    ("2026-12-30", "SERVICO", None, V26, "43,37"),
    ("2027-01-04", "SERVICO", None, V27, "45,48"),
    ("2026-12-30", "ORCAMENTO", None, V27, "45,48"),
    ("2026-12-20", "SERVICO", "2027-01-04", V27, "45,48"),
    ("2026-12-20", "SERVICO", "2026-12-22", V26, "43,37")])
def test_o_protocolo_escolhe_a_tabela(con, hoje, abertura, tipo, desde, vigencia, total):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    v = EMOL.vigencia_do_protocolo(con, protocolo(con, abertura, tipo=tipo, desde=desde))
    assert v == vigencia
    assert EMOL.calcular_item(con, servico=servico("16.1"), vigencia=v)["total"] == total


def test_a_faixa_tambem_e_a_do_ano_do_protocolo(con, hoje):
    """R$ 7.500,00: a 1ª faixa do 13.1 em 2027, e a 2ª em 2026."""
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    de = lambda dia: EMOL.faixa_por_valor(
        con, "7.500,00", 3, EMOL.vigencia_do_protocolo(con, protocolo(con, dia)))["codigo_tj"]
    assert (de("2026-12-30"), de("2027-01-04")) == ("13.1.2", "13.1.1")


# ------------------------------------------------------------- a versão no selo

def _envelopes():
    return ({"dadosSelo": {"versaoTabelaDeCustas": "0220260101", "codigoTipoAto": "16.1"}},
            {"ato": {"codigo": "13.17.2", "codigoTabelaCusta": "0520260101"}},
            {"x": [{"versaoTabelaDeCustas": "0120260101"}]})


@pytest.mark.parametrize("abertura,data", [("2026-12-30", "20260101"), ("2027-01-04", "20270101"),
                                           (None, "20270101")])
def test_o_selo_leva_a_versao_da_tabela_que_cobrou(con, hoje, abertura, data):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    pid = protocolo(con, abertura) if abertura else None
    for dados in _envelopes():
        copia = json.dumps(dados)
        novo = json.dumps(EXERC.versao_no_envelope(con, dados, protocolo_id=pid, hoje=AGORA))
        assert re.findall(r'"0[125](\d{8})"', novo) == [data]
        assert json.dumps(dados) == copia, "o envelope recebido não se altera"
        assert novo.replace(data, "20260101") == copia, "só a data muda"


def test_antes_da_virada_o_selo_sai_como_veio_sem_ler_o_banco():
    envelope = _envelopes()[0]
    assert EXERC.versao_no_envelope(None, envelope, protocolo_id=1,
                                    hoje="2026-12-31T23:59:00") is envelope


def test_no_protesto_a_versao_e_a_da_protocolizacao_do_titulo(con, hoje):
    """Apontado em 2026 e retirado em 2027: vale a protocolização. O cancelamento,
    não: o CN-MA (art. 925, § 11, II) manda a tabela do dia do pedido."""
    from nucleo_schema import init_nucleo_schema
    from pt_schema import init_pt_schema
    hoje("2027-01-04")
    init_nucleo_schema(con)
    init_pt_schema(con)
    EXERC.carregar(con, agora=AGORA)
    bd = banco(con)
    tit = bd.escrever("INSERT INTO pt_titulos(especie, numero_titulo, situacao, origem, criado_em) "
                      "VALUES ('DMI','1/1','APONTADO','CRA',%s) RETURNING id",
                      ("2026-12-28T09:00:00",))[0]["id"]
    datas = {}
    for tipo, dia in (("APONTAMENTO", "2026-12-28"), ("DESISTENCIA", "2027-01-04"),
                      ("CANCELAMENTO", "2027-01-04")):
        ato = bd.escrever("INSERT INTO pt_atos(titulo_id, tipo, data_ato, origem, criado_em) "
                          "VALUES (%s,%s,%s,'MANUAL',%s) RETURNING id", (tit, tipo, dia, AGORA))[0]["id"]
        envelope = {"ato": {"codigo": "17.4", "codigoTabelaCusta": "0320260101"}}
        datas[tipo] = EXERC.versao_no_envelope(con, envelope, tabela="pt_atos", ato_id=ato,
                                               hoje=AGORA)["ato"]["codigoTabelaCusta"]
    assert datas == {"APONTAMENTO": "0320260101", "DESISTENCIA": "0320260101",
                     "CANCELAMENTO": "0320270101"}


@pytest.mark.parametrize("abertura,data", [("2026-12-30", "20260101"), ("2027-01-04", "20270101")])
def test_obter_selo_manda_ao_aparelho_a_versao_do_protocolo_que_pagou(casa, monkeypatch, abertura, data):
    """O caminho inteiro, com o item pago no protocolo. O aparelho é dublê."""
    import selador_cliente as CL
    import caixa_protocolo as CXP
    db, visto = casa["db"], {}
    monkeypatch.setattr(AS, "barrar_quem_nao_sela", lambda: None)
    monkeypatch.setattr(CL, "selar", lambda con, pasta, caminho, dados, **k: visto.update(dados) or [])
    with db.transaction() as con:
        EXERC.carregar(con, agora=AGORA)
        bd = banco(con)
        pid = protocolo(con, abertura)
        item = bd.escrever("INSERT INTO cx_protocolo_atos(protocolo_id, descricao, codigo_ato, quantidade, "
                           "valor_total, quitado) VALUES (%s,'Item','16.1',1,'43,37',1) RETURNING id",
                           (pid,))[0]["id"]
        assert CXP.consumir_item(con, item, ato_id=77, tabela="ri_atos", agora=AGORA) == 1
    AS.obter_selo(db, "/tmp", caminho="/selo/imovel/prenotacao", dados=_envelopes()[0],
                  referencia="ri_atos:77", atribuicao="imovel", agora=AGORA, cns="000000",
                  usuario="FULANA DE EXEMPLO", tabela="ri_atos", ato_id=77)
    assert visto["dadosSelo"]["versaoTabelaDeCustas"] == f"02{data}"


@pytest.mark.parametrize("abertura,total", [("2026-12-30", 4337), ("2027-01-04", 4548)])
def test_cobrar_o_ato_segue_o_ano_do_protocolo(casa, abertura, total):
    with casa["db"].transaction() as con:
        EXERC.carregar(con, agora=AGORA)
        pid = protocolo(con, abertura)
        r = AS.cobrar(con, tabela="rc_atos", ato_id=1, servico=servico("16.1"), agora=AGORA,
                      hoje="2027-01-04", hora="08:00", protocolo_id=pid)
    assert r["total_centavos"] == total


def test_a_chave_do_admin_manda_a_versao_do_dia(con, hoje):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    pid = protocolo(con, "2026-12-30")
    banco(con).escrever("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    banco(con).escrever("INSERT INTO settings VALUES (%s, '0')", (EXERC.VERSAO_PELO_PROTOCOLO,))
    novo = EXERC.versao_no_envelope(con, _envelopes()[0], protocolo_id=pid, hoje=AGORA)
    assert novo["dadosSelo"]["versaoTabelaDeCustas"] == "0220270101"


def test_sem_periodo_gravado_a_versao_fica_como_veio(con):
    for dados in _envelopes():
        assert EXERC.versao_no_envelope(con, dados, hoje=AGORA) == dados


def test_o_total_previsto_segue_a_versao_do_envelope(con, hoje):
    hoje("2027-01-04")
    EXERC.carregar(con, agora=AGORA)
    def previsto(versao):
        return AS.total_previsto_do_selo(con, caminho=AS.CAMINHO_DO_ATO_DO_RI_COM_VALOR, dados={
            "baseCalculo": 150000.0,
            "dadosSelo": {"codigoTipoAto": "16.3", "versaoTabelaDeCustas": versao}})
    a, b = previsto("0220260101"), previsto("0220270101")
    assert (a["vigencia"], b["vigencia"]) == (V26, V27)
    assert a["total"] < b["total"]


# --------------------------------------------------------------------- na tela

def _post(c, url, **dados):
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                      c.get("/caixa/emolumentos").get_data(as_text=True)).group(1)
    return c.post(url, data={"csrf_token": token, **dados}, follow_redirects=True)


def test_o_admin_carrega_pela_tela_e_o_item_entra_pelo_ano_do_protocolo(casa):
    c, db = casa["c"], casa["db"]
    with db.transaction() as con:
        banco(con).escrever("DELETE FROM cx_tabelas_recebidas")
    vazia = c.get("/caixa/emolumentos").get_data(as_text=True)
    assert "Enviar o PDF da Resolução" in vazia and "Carregar a tabela nova" not in vazia
    antes = _post(c, "/caixa/emolumentos", acao="receber_exercicio",
                  pdf=(io.BytesIO(pdf_de(TEXTO_2027)), "resolucao.pdf")).get_data(as_text=True)
    assert "Nenhum preço mudou ainda" in antes
    assert "Carregar a tabela nova" in antes and "430 itens" in antes
    sha = re.search(r'name="sha256" value="([0-9a-f]+)"', antes).group(1)
    depois = _post(c, "/caixa/emolumentos", acao="carregar_exercicio", sha256=sha).get_data(as_text=True)
    assert "carregada: 430 itens com preço e 270 faixas" in depois
    assert "Carregar a tabela nova" not in depois
    with db.transaction() as con:
        velho, novo = protocolo(con, "2026-12-30"), protocolo(con, "2027-01-04")
    for pid, total in ((velho, "43,37"), (novo, "45,48")):
        lista = c.get(f"/caixa/protocolos/{pid}/atos-da-tabela?busca=16.1").get_data(as_text=True)
        assert total in lista
        r = _post(c, f"/caixa/protocolos/{pid}/itens", acao="acrescentar",
                  servico=str(servico("16.1")), quantidade="1")
        assert r.status_code == 200
        with db.connect() as con:
            assert banco(con).valor("SELECT valor_total FROM cx_protocolo_atos "
                                    "WHERE protocolo_id=%s", (pid,)) == total
        assert ("tabela do ano em que este protocolo" in r.get_data(as_text=True)) is (pid == velho)


def test_quem_nao_e_admin_nao_carrega(casa):
    from conftest import cg_login
    casa["db"].create_user("carla", "CARLA EXEMPLO DE SOUSA", "Senha#12345", "USER")
    c = casa["app"].test_client()
    cg_login(c, "carla", "Senha#12345")
    assert "Carregar a tabela nova" not in c.get("/caixa/emolumentos").get_data(as_text=True)
    for acao in ("receber_exercicio", "carregar_exercicio", "versao_do_selo"):
        assert _post(c, "/caixa/emolumentos", acao=acao).status_code == 403


def test_a_chave_da_versao_do_selo_se_troca_na_tela(casa):
    c, db = casa["c"], casa["db"]
    with db.transaction() as con:
        EXERC.carregar(con, agora=AGORA)
    for valor in ("0", "1"):
        _post(c, "/caixa/emolumentos", acao="versao_do_selo", pelo_protocolo=valor)
        assert db.get_setting(EXERC.VERSAO_PELO_PROTOCOLO, "1") == valor
