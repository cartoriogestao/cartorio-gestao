"""«ONDE NASCEU» PELA FILA DE CORREÇÕES DE OFÍCIO (22/12/2026).

O SIRC recusa o nascimento sem dizer se foi em unidade de saúde ou fora dela, e
milhares de assentos do acervo vieram sem o dado. `RC_DADOS_DO_ASSENTO` passa a
propô-lo, conferido com o livro, e o oficial aprova em lote.

O QUE ESTES TESTES GUARDAM
    - propor não muda nada; aprovar grava só o código, e a auditoria leva o
      antes e o depois por extenso;
    - só o código do catálogo, e só no nascimento;
    - o lugar que a ficha já escreve aparece, e a divergência avisa;
    - a proposta aberta antes deste campo continua aprovável;
    - o campo vai junto com outro na mesma proposta;
    - o dado que mudou depois da proposta faz a aprovação falhar.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import correcoes_de_oficio as CDO  # noqa: E402
import ibge_remessa as IBGE  # noqa: E402
import sirc_remessa as SIRC  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_correcoes_rcpn_t061 import (  # noqa: E402
    AFIRMACAO, AGORA, DADOS, _aprovar, _assento, _auditoria, _foto, _pessoas, _propor, _um)


def _por(db, aid: int, **colunas) -> None:
    with db.transaction() as con:
        for coluna, valor in colunas.items():
            banco(con).escrever(f"UPDATE rc_assentos SET {coluna} = %s WHERE id = %s",
                                (valor, aid))


def _codigo(db, aid: int):
    return _um(db, "SELECT ibge_local_nascimento FROM rc_assentos WHERE id = %s",
               (aid,))["ibge_local_nascimento"]


def test_o_formulario_oferece_o_campo_com_os_codigos_do_catalogo():
    tipo = next(t for t in CDO.tipos_disponiveis() if t["chave"] == DADOS)
    [campo] = [c for c in tipo["campos"] if c["nome"] == "local_nascimento"]
    assert all(str(c) in campo["ajuda"] for c in IBGE.LOCAL_DO_NASCIMENTO)


@pytest.mark.parametrize("codigo,extenso", [
    ("1", "1 (hospital)"), (2, "2 (outros estabelecimentos de saúde sem internação)"),
    ("3", "3 (domicílio)"), ("5", "5 (outros)")])
def test_propor_nao_muda_e_aprovar_grava_o_codigo(cg_casa, codigo, extenso):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)["assento"]
    antes = _foto(db)
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"local_nascimento": codigo})
    assert r["ok"], r["recusas"]
    assert "onde nasceu" in r["resumo"]
    assert _foto(db) == antes
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    assert _codigo(db, a) == int(codigo)
    assert int(codigo) in SIRC.LOCAL_NASCIMENTO_SIRC        # e a remessa o aceita
    [aud] = _auditoria(db, "rc_assentos", a)
    assert (aud["antes"], aud["depois"]) == ({"local_nascimento": None},
                                             {"local_nascimento": extenso})


@pytest.mark.parametrize("especie,pedido,trecho", [
    ("NASCIMENTO", "4", "não é um dos códigos"),            # o catálogo pula o 4
    ("NASCIMENTO", "hospital", "não é um dos códigos"),
    ("CASAMENTO", "1", "não tem «Onde nasceu»"),
    ("OBITO", "1", "não tem «Onde nasceu»"),
])
def test_o_que_se_recusa(cg_casa, especie, pedido, trecho):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, especie=especie)["assento"]
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"local_nascimento": pedido})
    assert not r["ok"] and any(trecho in f for f in r["recusas"]), r["recusas"]


def test_o_que_ja_esta_gravado_se_recusa(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)["assento"]
    _por(db, a, ibge_local_nascimento=1)
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"local_nascimento": "1"})
    assert not r["ok"] and any("já é o que está" in f for f in r["recusas"])


@pytest.mark.parametrize("escrito,codigo,trecho", [
    ("Povoado Exemplo", "5", "O lugar escrito na ficha: «Povoado Exemplo»"),
    ("Hospital Exemplo", "3", "que o sistema lê como 1 (hospital)"),
    (None, "9", "não destrava a remessa"),
])
def test_os_avisos_de_quem_aprova(cg_casa, escrito, codigo, trecho):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)["assento"]
    _por(db, a, local_fato_nome=escrito)
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"local_nascimento": codigo})
    assert r["ok"], r["recusas"]
    assert any(trecho in f for f in r["avisos"]), r["avisos"]


def test_a_proposta_sem_o_campo_nao_o_guarda_no_antes(cg_casa):
    """A proposta aberta antes desta mudança não tem o campo no «antes»: se a
    releitura o trouxesse, ela falharia na aprovação sem nada ter mudado."""
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)["assento"]
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"cor_raca": "PARDA"})
    assert r["ok"] and "local_nascimento" not in r["antes"]["valores"]
    assert _aprovar(db, p["mario"], r["id"])["ok"]


@pytest.mark.parametrize("outro,coluna,valor", [
    ({"cor_raca": "PARDA"}, "cor_raca", "PARDA"),
    ({"data_fato": "2005-03-02"}, "data_fato", "2005-03-02")])
def test_o_campo_vai_junto_com_outro(cg_casa, outro, coluna, valor):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)["assento"]
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"local_nascimento": "1", **outro})
    assert r["ok"], r["recusas"]
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    assert {"local_nascimento", *outro} <= set(feito["resultado"]["campos"])
    assert _codigo(db, a) == 1
    assert str(_um(db, f"SELECT {coluna} AS v FROM rc_assentos WHERE id = %s",
                   (a,))["v"])[:10] == valor


def test_o_que_mudou_depois_da_proposta_falha(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)["assento"]
    r = _propor(db, p["carla"], DADOS, assento_id=a, campos={"local_nascimento": "1"})
    _por(db, a, ibge_local_nascimento=3)
    feito = _aprovar(db, p["mario"], r["id"])
    assert not feito["ok"] and feito["situacao"] == CDO.FALHOU
    assert _codigo(db, a) == 3


def test_o_lote_aprova_todas_e_mostra_o_codigo_por_extenso(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    assentos = [_assento(db)["assento"] for _ in range(3)]
    ids = [_propor(db, p["carla"], DADOS, assento_id=a,
                   campos={"local_nascimento": "1"})["id"] for a in assentos]
    with db.connect() as con:
        lote = CDO.lote_para_aprovar(con, tipo=DADOS)
    assert [i["linhas"][0]["depois"] for i in lote["itens"]] == [
        {"local_nascimento": "1 (hospital)"}] * 3
    CDO.aprovar_em_lote(db.transaction, ids, tipo=DADOS, aprovador=p["mario"], afirmo=True,
                        afirmacao=AFIRMACAO, agora=AGORA)
    assert [_codigo(db, a) for a in assentos] == [1, 1, 1]
