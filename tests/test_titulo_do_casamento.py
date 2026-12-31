"""O TÍTULO DO CASAMENTO são os dois nubentes — 31/12/2026.

A carga de 13/09/2026 gravou 660 casamentos com o pai (ou a mãe) do primeiro
nubente no lugar do segundo. O que estes testes guardam:

    - o importador recusa o casamento com esse título, e diz o certo;
    - a certidão e a parte do selo saem com os nubentes, mesmo que o título
      do assento esteja errado;
    - a ferramenta que corrige os já gravados simula por padrão, só grava o
      conjunto que a simulação mostrou e não inventa o nubente que falta.

Nomes fictícios.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import banco_pg                                                     # noqa: E402
import importar_padrao as IMP                                       # noqa: E402
import rc_certidao as CE                                            # noqa: E402
import rc_titulo_casamento as TITULO                                # noqa: E402
from bd_nativo import banco                                         # noqa: E402
from tools import titulos_dos_casamentos_importados as FERRAMENTA   # noqa: E402
from test_certidao_eletronica_crc_selo import (                     # noqa: E402,F401
    _emitir_selo_crc, bancada)
from test_rc_certidao import AGORA, HOJE, SV                        # noqa: E402

pytestmark = pytest.mark.skipif(
    not banco_pg.ativo(),
    reason="o RCPN é nativo: só roda com o PostgreSQL ligado (CG_PG_DSN)")

NOIVO, NOIVA = "ADÃO EXEMPLO DA SILVA", "BRUNA MODELO DE SOUZA"
PAI, MAE = "CARLOS EXEMPLO DA SILVA", "DALVA EXEMPLO DA SILVA"
CERTO = f"{NOIVO} e {NOIVA}"


def _pessoas(*, noivo=NOIVO, noiva=NOIVA, pai=PAI, mae=MAE) -> list[dict]:
    return [{"papel": papel, "nome": nome} for papel, nome in (
        ("NUBENTE1", noivo), ("PAI_NUBENTE1", pai), ("MAE_NUBENTE1", mae),
        ("NUBENTE2", noiva)) if nome]


def _gravar(con, *, titulo, termo, pessoas=None, origem="IMPORTACAO",
            situacao="ATIVO", especie="CASAMENTO") -> int:
    bd = banco(con)
    aid = bd.escrever(
        """INSERT INTO rc_assentos(serie, especie, numero, matricula, nome, data_ato,
                 data_fato, dados_json, situacao, origem, origem_chave, criado_em)
           VALUES ('RC_B',%s,%s,%s,%s,'1990-05-10','1990-05-10','{}',%s,%s,%s,%s)
           RETURNING id""",
        (especie, termo, f"{termo:032d}", titulo, situacao, origem,
         f"teste:{termo}", AGORA))[0]["id"]
    for ordem, p in enumerate(_pessoas() if pessoas is None else pessoas, 1):
        bd.escrever(
            """INSERT INTO rc_pessoas(assento_id, papel, nome, ordem, origem,
                     origem_chave, criado_em) VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (aid, p["papel"], p["nome"], ordem, origem, f"{termo}:{ordem}", AGORA))
    return int(aid)


# ------------------------------------------------------------- a regra


@pytest.mark.parametrize("titulo, intruso", [
    (f"{NOIVO} e {PAI}", PAI),
    (f"{NOIVO} e {MAE}", MAE),
    (f"{PAI} e {NOIVA}", PAI),
    ("Adao Exemplo da Silva E Carlos Exemplo da Silva", PAI),
    (CERTO, ""),
    (NOIVO, ""),
    (f"{NOIVO} e BRUNA MODELO EXEMPLO", ""),
])
def test_acha_a_filiacao_no_titulo(titulo, intruso):
    assert TITULO.filiacao_no_titulo(titulo, _pessoas()) == intruso


def test_nubente_homonimo_do_pai_nao_e_filiacao():
    pessoas = _pessoas(pai=NOIVO)
    assert TITULO.filiacao_no_titulo(CERTO, pessoas) == ""


def test_sem_um_dos_nubentes_nao_ha_titulo():
    assert TITULO.titulo_dos_nubentes(_pessoas()) == CERTO
    assert TITULO.titulo_dos_nubentes(_pessoas(noiva="")) == ""
    assert TITULO.titulo_dos_nubentes(
        [*_pessoas(), {"papel": "NUBENTE2", "nome": "OUTRA EXEMPLO"}]) == ""


# -------------------------------------------------------- o importador


def _arquivo(titulo, pessoas) -> str:
    return json.dumps({
        "formato": IMP.FORMATO, "versao": IMP.VERSAO, "especie": "RCPN_ASSENTO",
        "registros": [{"chave": "teste-1", "serie": "RC_B", "especie": "CASAMENTO",
                       "nome": titulo, "numero": "39", "data_ato": "1990-05-10",
                       "pessoas": pessoas}]}, ensure_ascii=False)


def test_o_importador_recusa_o_titulo_com_a_filiacao(cg_db):
    with cg_db.connect() as con:
        q = IMP.importar(con, _arquivo(f"{NOIVO} e {PAI}", _pessoas()), agora=AGORA)
        assert q["entraram"] == 0
        assert PAI in q["recusados"][0]["porque"]
        assert CERTO in q["recusados"][0]["porque"]
        assert banco(con).valor("SELECT COUNT(*) FROM rc_assentos") == 0


def test_o_importador_aceita_o_titulo_dos_nubentes(cg_db):
    with cg_db.connect() as con:
        q = IMP.importar(con, _arquivo(CERTO, _pessoas()), agora=AGORA)
        assert q["entraram"] == 1, q["recusados"]


# ---------------------------------------------------- a certidão e o selo


def test_a_certidao_sai_com_os_nubentes_mesmo_com_o_titulo_errado(cg_db):
    with cg_db.connect() as con:
        CE.init_rc_certidao_schema(con)
        aid = _gravar(con, titulo=f"{NOIVO} e {PAI}", termo=1)
        r = CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)
        gravada = CE.ler(con, r["certidao_id"])
    cabeca = r["teor"].split("MATRÍCULA")[0]
    assert CERTO in cabeca and PAI not in cabeca
    assert gravada["nome"] == CERTO
    assert gravada["hash_teor"] == CE.hash_certidao(
        r["numero"], r["ano"], CERTO, r["teor"], AGORA)


def test_sem_o_segundo_nubente_a_certidao_fica_com_o_titulo():
    assento = {"especie": "CASAMENTO", "nome": NOIVO}
    assert CE.nome_na_certidao(assento, _pessoas(noiva="")) == NOIVO


def test_nas_outras_especies_vale_o_titulo():
    assert CE.nome_na_certidao(
        {"especie": "NASCIMENTO", "nome": "EVA EXEMPLO"}, _pessoas()) == "EVA EXEMPLO"


def test_a_parte_do_selo_eletronico_sao_os_nubentes(bancada):      # noqa: F811
    with bancada["db"].transaction() as con:
        aid = _gravar(con, titulo=f"{NOIVO} e {PAI}", termo=2)
    _emitir_selo_crc(bancada["s"], aid)
    selos = [p for p in bancada["aparelho"].pedidos if p["caminho"].startswith("/selo/")]
    assert len(selos) == 1
    partes = json.loads(selos[0]["corpo"])["nomesPartes"]
    assert partes["nomePartes"] == [CERTO]
    assert partes["parteAto"][0]["nome"] == CERTO


# --------------------------------------------- a correção dos já gravados


@pytest.fixture()
def acervo(cg_db, monkeypatch, tmp_path):
    monkeypatch.setenv("CARTORIO_GESTAO_COPIAS", str(tmp_path / "copias"))

    def copia(_banco, destino):
        Path(destino).parent.mkdir(parents=True, exist_ok=True)
        Path(destino).write_bytes(b"copia de teste")
        return Path(destino)

    monkeypatch.setattr(banco_pg, "copiar_para_arquivo", copia)
    with cg_db.transaction() as con:
        ids = {
            "pai": _gravar(con, titulo=f"{NOIVO} e {PAI}", termo=11),
            "mae": _gravar(con, titulo=f"{NOIVO} e {MAE}", termo=12,
                           especie="CASAMENTO_RELIGIOSO"),
            "sem_noiva": _gravar(con, titulo=f"{NOIVO} e {PAI}", termo=13,
                                 pessoas=_pessoas(noiva="")),
            "certo": _gravar(con, titulo=CERTO, termo=14),
            "lavrado": _gravar(con, titulo=f"{NOIVO} e {PAI}", termo=15,
                               origem="MANUAL"),
            "cancelado": _gravar(con, titulo=f"{NOIVO} e {PAI}", termo=16,
                                 situacao="CANCELADO"),
        }
    return {"db": cg_db, "ids": ids}


def _titulos(acervo) -> dict:
    with acervo["db"].connect() as con:
        por_id = {r["id"]: r["nome"] for r in banco(con).ler(
            "SELECT id, nome FROM rc_assentos")}
    return {k: por_id[i] for k, i in acervo["ids"].items()}


def test_a_simulacao_mostra_e_nao_grava(acervo, cg_db_path, tmp_path, capsys):
    antes = _titulos(acervo)
    tsv = tmp_path / "antes_depois.tsv"
    assert FERRAMENTA.main(["--banco", str(cg_db_path), "--relatorio", str(tsv)]) == 0
    assert "nada foi alterado" in capsys.readouterr().out
    assert _titulos(acervo) == antes
    m = FERRAMENTA.medir(Path(cg_db_path))
    ids = acervo["ids"]
    assert [x["id"] for x in m["corrigir"]] == [ids["pai"], ids["mae"]]
    assert [x["id"] for x in m["listar"]] == [ids["sem_noiva"]]
    assert len(tsv.read_text(encoding="utf-8-sig").splitlines()) == 4


def test_grava_so_o_que_a_simulacao_mostrou(acervo, cg_db_path):
    antes = _titulos(acervo)
    m = FERRAMENTA.medir(Path(cg_db_path))
    r = FERRAMENTA.aplicar(Path(cg_db_path), esperados=2, assinatura=m["assinatura"])
    assert r["gravados"] == 2
    assert _titulos(acervo) == {**antes, "pai": CERTO, "mae": CERTO}
    assert r["copia"].is_file()
    assert [x["antes"] for x in json.loads(r["anterior"].read_text(encoding="utf-8"))] \
        == [antes["pai"], antes["mae"]]
    with acervo["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM audit_logs WHERE action=%s",
                                (FERRAMENTA.ACAO,)) == 2
    assert FERRAMENTA.medir(Path(cg_db_path))["corrigir"] == []


@pytest.mark.parametrize("esperados, assinatura", [(3, None), (2, "outra")])
def test_total_ou_assinatura_diferente_recusa(acervo, cg_db_path, esperados, assinatura):
    antes = _titulos(acervo)
    m = FERRAMENTA.medir(Path(cg_db_path))
    with pytest.raises(FERRAMENTA.Recusa):
        FERRAMENTA.aplicar(Path(cg_db_path), esperados=esperados,
                           assinatura=assinatura or m["assinatura"])
    assert _titulos(acervo) == antes


def test_o_separado_fica_fora_e_aparece_no_relatorio(acervo, cg_db_path, tmp_path):
    antes, ids = _titulos(acervo), acervo["ids"]
    lista, tsv = tmp_path / "ids.txt", tmp_path / "antes_depois.tsv"
    lista.write_text(f"{ids['mae']}\n{ids['certo']}\n", encoding="utf-8")
    chamada = ["--banco", str(cg_db_path), "--separar", str(lista)]
    assert FERRAMENTA.main([*chamada, "--relatorio", str(tsv)]) == 0
    linhas = [x.split("\t") for x in tsv.read_text(encoding="utf-8-sig").splitlines()]
    assert [(x[0], x[1]) for x in linhas[1:]] == [
        ("CORRIGIR", str(ids["pai"])), ("SEPARADO", str(ids["mae"])),
        ("CONFERIR NO LIVRO", str(ids["sem_noiva"]))]
    m = FERRAMENTA.medir(Path(cg_db_path), separar=frozenset({ids["mae"]}))
    gravar = ["--confirmar", "--esperados", "1", "--assinatura", m["assinatura"]]
    # Esquecer o arquivo na gravação recusa, em vez de levar o separado junto.
    assert FERRAMENTA.main(["--banco", str(cg_db_path), *gravar]) == 1
    assert _titulos(acervo) == antes
    assert FERRAMENTA.main([*chamada, *gravar]) == 0
    assert _titulos(acervo) == {**antes, "pai": CERTO}


@pytest.mark.parametrize("texto", ["", "12;Fulano\n", "12\nabc\n"])
def test_lista_de_separados_ilegivel_recusa(tmp_path, texto):
    lista = tmp_path / "ids.txt"
    lista.write_text(texto, encoding="utf-8")
    assert FERRAMENTA.main(["--banco", "nao-existe", "--separar", str(lista)]) == 1


def test_confirmar_sem_o_total_nem_abre_o_banco():
    with pytest.raises(SystemExit):
        FERRAMENTA.main(["--confirmar"])
