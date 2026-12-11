"""A idade da filiação que a carga levou como ignorada (11/12/2026).

A carga do acervo subiu a idade da mãe como «ignorada» quando a ficha a
escrevia com texto («32 anos»): o montador só leva a idade que é número.
Arrumada a ficha («32»), a alteração leva a idade e tira `idadeIgnorada` e
`dataNascimentoIgnorada`. Era «campo a mais» e «campo a menos», e o assento
ficava sem caminho. Agora os três vão a confirmar, uma a uma, só nesse caso.
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    _con, _linhas_da_tela, _matricula, _nascimento, _preparar, _relatorio,
    _sirc, _subiu, _token, _xml_da_inclusao, casa)

F = "filiacoesNascimento[2]/"


def _inc(**extra):
    return {f"{F}nome": "ANA", f"{F}idadeIgnorada": "true",
            f"{F}dataNascimentoIgnorada": "true", **extra}


def _alt(idade="32", **extra):
    return {f"{F}nome": "ANA", f"{F}idade": idade, **extra}


# ------------------------------------------------ só o comparar (sem banco)


def test_a_idade_e_os_dois_marcadores_vao_a_confirmar():
    c = ALTA.comparar(_inc(), _alt())
    assert c["recusas"] == []
    assert sorted((x["campo"], x["inclusao"], x["alteracao"], x["porque"])
                  for x in c["a_confirmar"]) == [
        (f"{F}dataNascimentoIgnorada", "true", None, ALTA.PORQUE_MARCA_DA_DATA),
        (f"{F}idade", None, "32", ALTA.PORQUE_IDADE_IGNORADA),
        (f"{F}idadeIgnorada", "true", None, ALTA.PORQUE_MARCA_DA_IDADE)]
    assert all(x["token"] for x in c["a_confirmar"])
    assert c["iguais"] == 1


@pytest.mark.parametrize("inclusao, alteracao, recusados", [
    # a inclusão já tinha idade: a régua de sempre (valor diferente recusa)
    ({f"{F}idade": "31"}, _alt(), {f"{F}idade"}),
    # a inclusão não dizia idadeIgnorada true
    ({f"{F}nome": "ANA"}, _alt(), {f"{F}idade"}),
    # idade que não é número de 1 a 3 dígitos
    (_inc(), _alt("1000"), {f"{F}idade", f"{F}idadeIgnorada", f"{F}dataNascimentoIgnorada"}),
    (_inc(), _alt("32 anos"), {f"{F}idade", f"{F}idadeIgnorada", f"{F}dataNascimentoIgnorada"}),
    # com data de nascimento, não é este caso
    (_inc(), _alt(**{f"{F}dataNascimento": "1950-01-01T00:00:00"}),
     {f"{F}idade", f"{F}idadeIgnorada", f"{F}dataNascimentoIgnorada", f"{F}dataNascimento"}),
])
def test_fora_do_caso_recusa_como_antes(inclusao, alteracao, recusados):
    c = ALTA.comparar(inclusao, alteracao)
    assert {x["campo"] for x in c["recusas"]} >= recusados
    assert not {x["campo"] for x in c["a_confirmar"]} & recusados


def test_so_na_filiacao():
    inc = {"idadeIgnorada": "true", "conjuge1[1]/idadeIgnorada": "true"}
    alt = {"idade": "32", "conjuge1[1]/idade": "32"}
    c = ALTA.comparar(inc, alt)
    assert c["a_confirmar"] == []
    assert {x["campo"] for x in c["recusas"]} == set(inc) | set(alt)


def test_outro_campo_a_mais_continua_recusando():
    c = ALTA.comparar(_inc(), _alt(**{f"{F}nacionalidade": "10"}))
    assert [x["campo"] for x in c["recusas"]] == [f"{F}nacionalidade"]
    assert len(c["a_confirmar"]) == 3


# ------------------------------------------------ de ponta a ponta


pytest_lento = pytest.mark.lento


def _mae_com_idade(casa, aid, idade):
    con = _con(casa)
    con.execute("UPDATE rc_pessoas SET idade_no_fato=? WHERE assento_id=? AND papel='MAE'",
                (idade, aid))
    con.commit()


def _subiu_com_texto_e_arrumou(casa, numero):
    aid = _nascimento(casa, numero=numero)
    _mae_com_idade(casa, aid, "32 anos")
    xml = _xml_da_inclusao(casa, aid)
    assert "<idadeIgnorada>true</idadeIgnorada>" in xml.split("<filiacoesNascimento>")[2]
    mrc = _subiu(casa, aid, xml)
    _mae_com_idade(casa, aid, "32")
    return aid, mrc


@pytest_lento
def test_a_idade_arrumada_na_ficha_vai_com_as_tres_caixas(casa, monkeypatch):
    aid, mrc = _subiu_com_texto_e_arrumou(casa, 91)
    p = _preparar(casa, aid, mrc)
    c = p["comparacao"]
    assert c["recusas"] == [], c["recusas"]
    assert len(c["a_confirmar"]) == 3 and p["pode_enviar"]
    assert ALTA.fora_do_xsd("NASCIMENTO", p["xml"]) == []
    tokens = [x["token"] for x in c["a_confirmar"]]
    html = " ".join(casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo",
        data={"csrf_token": _token(casa),
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data").get_data(as_text=True).split())
    assert "Diferenças que recusam (0)" in html
    assert "como está na ficha (a carga a levou como ignorada)" in html
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    for caixas in ([], tokens[:2]):
        r = casa["c"].post(
            f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
            data={"csrf_token": _token(casa), "confirmo": "1",
                  "matricula_digitada": str(aid), "confirmo_campo": caixas,
                  "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
            content_type="multipart/form-data", follow_redirects=True)
        assert "confirme, uma a uma" in r.get_data(as_text=True)
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []
    r = casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
        data={"csrf_token": _token(casa), "confirmo": "1",
              "matricula_digitada": str(aid), "confirmo_campo": tokens,
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data", follow_redirects=True)
    assert "O SIRC aceitou a alteração" in r.get_data(as_text=True)
    mae = s.chamadas[0][1].split("<filiacoesNascimento>")[2]
    assert "<idade>32</idade>" in mae and "<dataNascimentoIgnorada>" not in mae
    assert "<idadeIgnorada>" not in mae
    assert ALTA.fora_do_xsd("NASCIMENTO", s.chamadas[0][1]) == []
