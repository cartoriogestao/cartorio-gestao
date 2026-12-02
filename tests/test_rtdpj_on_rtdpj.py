"""O RTD/PJ e o ON-RTDPJ (T035, 01/12/2026): identificadores, acervo e proposta de tabelas.

DADOS INVENTADOS, salvo o NNP do exemplo do manual público da API de Índices
(seção 5.3), que é a prova do dígito. A MN do mesmo exemplo traz o código de uma
serventia e não entra aqui: conferiu à mão em 01/12/2026, com a mesma conta.
"""
from __future__ import annotations

import csv
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tools"))

import rtdpj_acervo as ACV  # noqa: E402
import rtdpj_identificadores as IDN  # noqa: E402
from bd_nativo import banco  # noqa: E402

NNP = "20261013.00000008-05"
MN = "000000.RTD.2.00000003-22"
PROPOSTA = RAIZ / "docs/tecnico/RTDPJ_NNP_PROPOSTA.sql"


# ------------------------------------------------------- os identificadores


def test_o_exemplo_oficial_do_nnp_confere():
    assert IDN.conferir_nnp(NNP) == {"nnp": NNP, "data": "2026-10-13", "sequencial": 8}
    assert IDN.conferir_mn(MN)["livro"] == "B"
    assert len(NNP) == 20 and len(MN) == 24


@pytest.mark.parametrize("errado", [
    "20261013.00000008-06", "20261013.00000009-05", "20261014.00000008-05",
    "2026101300000008-05", "20261332.00000008-05", "", None])
def test_nnp_errado_e_recusado(errado):
    with pytest.raises(IDN.IdentificadorInvalido):
        IDN.conferir_nnp(errado)


@pytest.mark.parametrize("errado", [
    "000000.RTD.2.00000003-00", "000000.RPJ.2.00000003-22", "000000.RTD.4.00000003-22",
    "000000.RTD.7.00000003-22", ""])
def test_mn_errada_e_recusada(errado):
    with pytest.raises(IDN.IdentificadorInvalido):
        IDN.conferir_mn(errado)


def test_a_prioridade_e_o_dia_e_depois_o_sequencial():
    def nnp(dia: str, seq: int) -> str:
        corpo = f"{dia}{seq:08d}"
        dv = 98 - int(corpo + "00") % 97
        return f"{dia}.{seq:08d}-{dv:02d}"
    ordem = [nnp("20270524", 9), nnp("20270524", 10), nnp("20270525", 1)]
    assert sorted(reversed(ordem), key=IDN.prioridade) == ordem


# ------------------------------------------------------- o acervo, Anexo II


def _bruta(**k) -> dict:
    base = {"registro_id": 1, "serie": "TD_B", "numero": 4321, "volume": "3",
            "situacao": "ATIVO", "natureza": "", "tem_nome": True, "tem_documento": False,
            "tem_teor": False, "ato_id": 1, "tipo": "REGISTRO", "numero_ordem": 4321,
            "data_ato": "2019-03-15"}
    return base | k


def test_registro_e_averbacao_na_forma_do_anexo_ii():
    reg, av1, av2 = ACV.linhas([
        _bruta(), _bruta(ato_id=2, tipo="AVERBACAO", numero_ordem=4400, data_ato="2020-01-10"),
        _bruta(ato_id=3, tipo="CANCELAMENTO", numero_ordem=4500, data_ato="2021-02-11")])
    assert (reg["especialidade"], reg["livro"], reg["numero_registro"],
            reg["averbacao_ordem_no_registro"], reg["data_lavratura"]) == (
        "1", "1.1", "4321", "0", "15/03/2019")
    assert reg["averbacao_numero_no_livro"] == "0"
    assert [(x["averbacao_ordem_no_registro"], x["averbacao_numero_no_livro"])
            for x in (av1, av2)] == [("1", "4400"), ("2", "4500")]
    assert not (reg["lacunas"] or av1["lacunas"] or av2["lacunas"])


@pytest.mark.parametrize("serie, esperado", [
    ("TD_B", ("1", "1.1")), ("TD_C", ("1", "1.2")), ("TD_F", ("1", "1.3")),
    ("PJ_A", ("2", "2.1")), ("PJ_B", ("2", "2.2"))])
def test_o_livro_de_cada_serie(serie, esperado):
    (x,) = ACV.linhas([_bruta(serie=serie)])
    assert (x["especialidade"], x["livro"]) == esperado


def test_a_lacuna_aparece_e_nada_se_inventa():
    (x,) = ACV.linhas([_bruta(serie="TD_X", numero=None, data_ato="sem data")])
    assert x["numero_registro"] == "" and x["data_lavratura"] == ""
    assert set(x["lacunas"]) == {"série sem livro no Anexo II", "sem número de registro",
                                 "sem data de lavratura"}
    (y,) = ACV.linhas([_bruta(ato_id=None, tipo=None, numero_ordem=None, data_ato=None)])
    assert "registro sem ato" in y["lacunas"]


def test_o_numero_repetido_no_mesmo_livro_e_acusado_nas_duas():
    duas = ACV.linhas([_bruta(), _bruta(registro_id=2, ato_id=2, volume="1")])
    assert all("número repetido no mesmo livro" in x["lacunas"] for x in duas)
    outras = ACV.linhas([_bruta(), _bruta(registro_id=2, ato_id=2, serie="PJ_A")])
    assert not any(x["lacunas"] for x in outras)


@pytest.mark.parametrize("dia, esperado", [
    (date(2027, 5, 24), "envio diário"), (date(2027, 5, 23), "lote 1 (2020 a 23/05/2027)"),
    (date(2020, 1, 1), "lote 1 (2020 a 23/05/2027)"), (date(2019, 12, 31), "lote 2 (2015-2019)"),
    (date(2014, 12, 31), "lote 3 (2010-2014)"), (date(2005, 1, 1), "lote 4 (2005-2009)"),
    (date(2004, 12, 31), "lote 5 (2000-2004)"), (date(1998, 5, 1), "lote 6 (1995-1999)")])
def test_o_lote_da_portaria(dia, esperado):
    assert ACV.lote(dia) == esperado


def test_os_marcos_batem_com_a_tabela_do_anexo_iii():
    assert [(d - ACV.INICIO_DOS_LOTES).days for _, d in ACV.marcos(180)] == [45, 90, 135, 180]
    assert [(d - ACV.INICIO_DOS_LOTES).days for _, d in ACV.marcos(300)] == [75, 150, 225, 300]


def test_as_duas_leituras_da_classe_continuam_as_vistas():
    provimento, itn = ACV.DIAS_DO_LOTE.values()
    assert provimento == {1: 300, 2: 240, 3: 180} and itn == {1: 180, 2: 240, 3: 300}


def _um_titulo_e_um_ato(bd) -> tuple[int, int, int]:
    titulo = bd.escrever("INSERT INTO rg_titulos(atribuicao, data_apresentacao, criado_em) "
                         "VALUES (4, '2027-05-24', '2027-05-24') RETURNING id")[0]["id"]
    registro = bd.escrever("INSERT INTO rg_registros(atribuicao, serie, numero, requerente_nome, "
                           "criado_em) VALUES (4, 'TD_B', 4321, 'PESSOA EXEMPLO', '2027-05-24') "
                           "RETURNING id")[0]["id"]
    ato = bd.escrever("INSERT INTO rg_atos(registro_id, tipo, numero_ordem, data_ato, criado_em) "
                      "VALUES (%s, 'REGISTRO', 4321, '2027-05-24', '2027-05-24') RETURNING id",
                      (registro,))[0]["id"]
    return int(titulo), int(registro), int(ato)


def test_a_consulta_le_o_banco_e_a_copia_do_acervo_nao_entra(cg_db):
    with cg_db.transaction() as con:
        bd = banco(con)
        _, registro, _ = _um_titulo_e_um_ato(bd)
        bd.escrever("INSERT INTO rg_registros(atribuicao, serie, numero, criado_em, duplicata_de) "
                    "VALUES (4, 'TD_B', 4321, '2027-05-24', %s)", (registro,))
        prontas = ACV.linhas(bd.ler(ACV._SQL))
    assert [(x["livro"], x["numero_registro"], x["lacunas"]) for x in prontas] == [
        ("1.1", "4321", [])]
    r = ACV.resumo(prontas)
    assert r["total"] == 1 and r["campos"]["nome da parte ou denominação"] == 1
    assert "PESSOA EXEMPLO" not in repr(prontas)


def test_o_csv_da_consulta(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ACV, "ler", lambda esquema: [_bruta()])
    saida = tmp_path / "c.csv"
    assert ACV.main(["consulta", "--saida", str(saida)]) == 0
    with saida.open(encoding="utf-8-sig", newline="") as f:
        cabecalho, linha = list(csv.reader(f, delimiter=";"))
    assert tuple(cabecalho) == ACV.COLUNAS
    assert linha[:6] == ["1", "1.1", "4321", "0", "0", "15/03/2019"]
    assert "não envie" in capsys.readouterr().out


# ------------------------------------------------- a proposta de tabelas


def _aplicar(bd) -> None:
    for comando in PROPOSTA.read_text(encoding="utf-8").split("\n-- @@\n"):
        bd.escrever(comando)


def test_a_proposta_e_repetivel_e_o_identificador_e_unico_e_imutavel(cg_db):
    with pytest.raises(_Desfaz), cg_db.transaction() as con:
        bd = banco(con)
        antes = {(x["table_name"], x["column_name"]) for x in bd.ler(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema()")}
        _aplicar(bd)
        _aplicar(bd)
        depois = {(x["table_name"], x["column_name"]) for x in bd.ler(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema()")}
        assert antes <= depois and {t for t, _ in depois - antes} == {"rg_nnp", "rg_mn"}

        titulo, _, ato = _um_titulo_e_um_ato(bd)
        outro, _, _ = _um_titulo_e_um_ato(bd)
        sql = ("INSERT INTO rg_nnp(titulo_id, ambiente, nnp, origem, obtido_em, obtido_por) "
               "VALUES (%s, %s, %s, 'CENTRAL', '2027-05-24', 'EXEMPLO') RETURNING id")
        nnp_id = bd.escrever(sql, (titulo, "PRODUCAO", NNP))[0]["id"]
        bd.escrever(sql, (titulo, "HOMOLOGACAO", NNP))
        bd.escrever("INSERT INTO rg_mn(ato_id, nnp_id, ambiente, mn, obtido_em, obtido_por) "
                    "VALUES (%s, %s, 'PRODUCAO', %s, '2027-05-24', 'EXEMPLO')", (ato, nnp_id, MN))
        recusas = [
            (sql, (outro, "PRODUCAO", NNP)),                       # o mesmo NNP noutro título
            (sql, (titulo, "PRODUCAO", "20261013.00000009-02")),   # segundo NNP do título
            (sql, (outro, "PRODUCAO", "123")),                     # fora da forma
            ("UPDATE rg_nnp SET nnp = nnp WHERE id = %s", (nnp_id,)),
            ("DELETE FROM rg_nnp WHERE id = %s", (nnp_id,)),
            ("DELETE FROM rg_mn WHERE ato_id = %s", (ato,)),
        ]
        for comando, valores in recusas:
            with pytest.raises(Exception) as erro, bd.ponto_de_retorno("recusa"):
                bd.escrever(comando, valores)
            assert not isinstance(erro.value, AssertionError)
        assert bd.um("SELECT count(*) AS n FROM rg_nnp")["n"] == 2
        raise _Desfaz


class _Desfaz(Exception):
    """Desfaz a transação do teste: a proposta não fica no banco."""


def test_nada_do_sistema_carrega_a_proposta():
    quem = [p.name for p in RAIZ.glob("*.py")
            if "RTDPJ_NNP_PROPOSTA" in p.read_text(encoding="utf-8", errors="replace")]
    assert quem == []
