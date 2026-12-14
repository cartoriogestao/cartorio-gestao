"""O nascimento de CPF incerto sobe sem o CPF na carga do acervo (etapa 7A).

Decisão do titular (14/12/2026): o nascimento retido com «o CPF do registrado
não se pode afirmar» sobe com `cpfIgnorado` true; o CPF vai depois pela
alteração do acervo, quando a escrevente confirmar o número no livro. Estes
testes guardam:

    · a exceção — vai COM o CPF só com o número de 11 dígitos, dígito que
      confere e a marca de transcrição em outra palavra, e não no número;
    · a DNV anotada segue retida; o CPF incerto do óbito também;
    · a remessa do dia não muda.

A proteção da alteração do acervo para esse nascimento (D5 da T075: a
averbação de CPF dele não é «CPF que já foi na inclusão») vai no PR da
T075-C, com os testes dela.

**O SIRC nunca é chamado.** Nomes, matrículas e CPFs são inventados.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_carga_acervo_fase7 import (                       # noqa: E402
    CPF_BOM, CPF_RUIM, _acervo, _carga, _con, _ids, _retido)

pytestmark = pytest.mark.lento

FORMATADO = f"{CPF_BOM[:3]}.{CPF_BOM[3:6]}.{CPF_BOM[6:9]}-{CPF_BOM[9:]}"


# ------------------------------------------------ a exceção

@pytest.mark.parametrize("texto", [
    FORMATADO + " (averbado [?])", FORMATADO + " [ilegível]",
    "[?] " + CPF_BOM])
def test_marca_em_outra_palavra_vai_com_o_cpf(texto):
    assert SIRC.cpf_incerto(texto)
    assert SIRC.cpf_da_averbacao_com_marca(texto) == CPF_BOM
    assert SIRC.cpf_da_carga(texto) == CPF_BOM
    assert not SIRC.cpf_vai_ignorado_na_carga(texto)


@pytest.mark.parametrize("texto", [
    FORMATADO + "[?]", f"{CPF_BOM[:6]}[?]{CPF_BOM[6:]}",
    f"[{CPF_BOM[0]}]{CPF_BOM[1:]}", f"{CPF_BOM[:9]}-[ilegível]",
    CPF_RUIM + " [?]", CPF_RUIM, CPF_BOM[:10] + " (averbado)",
    FORMATADO + " ou " + CPF_RUIM + " [?]", "não consta [?]",
    # outra palavra com dígito (a data da nota): na dúvida, ignorado
    FORMATADO + " (averbado em [?]/2010)"])
def test_o_resto_vai_ignorado(texto):
    assert SIRC.cpf_da_averbacao_com_marca(texto) == ""
    assert SIRC.cpf_da_carga(texto) == ""
    assert SIRC.cpf_vai_ignorado_na_carga(texto)


def test_o_cpf_certo_nao_muda():
    assert SIRC.cpf_da_carga(FORMATADO + " (averbado)") == CPF_BOM
    assert not SIRC.cpf_vai_ignorado_na_carga(FORMATADO)
    assert not SIRC.cpf_vai_ignorado_na_carga("")


# ------------------------------------------------ a carga

def _bloco_do_registrado(xml: str) -> str:
    """O registro sem as filiações (o `cpfIgnorado` delas é outro)."""
    import re
    return re.sub(r"<filiacoesNascimento>.*?</filiacoesNascimento>", "", xml)


def test_o_cpf_incerto_sobe_ignorado_e_a_excecao_com_o_cpf(cg_casa):
    con = _con(cg_casa)
    ruim = _acervo(con, termo=1, cpf=CPF_RUIM)
    marca_fora = _acervo(con, termo=2, cpf=FORMATADO + " (averbado [?])")
    marca_dentro = _acervo(con, termo=3, cpf=FORMATADO + "[?]")
    c = _carga(con)
    assert sorted(_ids(c["prontos"])) == sorted([ruim, marca_fora, marca_dentro])
    assert c["retidos"] == []
    assert sorted(c["cpf_incerto_sem_cpf"]) == sorted([ruim, marca_dentro])
    xml = _bloco_do_registrado(c["lotes"][0]["xml"])
    assert xml.count("<cpfIgnorado>true</cpfIgnorado>") == 2
    assert xml.count("<cpf>") == 1 and f"<cpf>{CPF_BOM}</cpf>" in xml
    assert CPF_RUIM not in c["lotes"][0]["xml"]
    assert "[?]" not in c["lotes"][0]["xml"]


def test_a_dnv_anotada_segue_retida(cg_casa):
    con = _con(cg_casa)
    aid = _acervo(con, termo=1, cpf=CPF_RUIM, dnv="1234567[?]")
    c = _carga(con)
    assert _retido(c, aid)["categorias"] == [SIRC.V2_DNV]
    assert c["lotes"] == [] or aid not in _ids(c["prontos"])


def test_o_cpf_incerto_do_obito_segue_retido(cg_casa):
    con = _con(cg_casa)
    aid = _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO",
                  cpf=CPF_RUIM)
    c = _carga(con, conferidos=str(aid))
    assert SIRC.V2_CPF in _retido(c, aid)["categorias"]


def test_a_remessa_do_dia_nao_muda(cg_casa):
    """Só a carga põe a marca; no registro do dia o CPF segue como estava."""
    con = _con(cg_casa)
    _acervo(con, cpf=CPF_RUIM, origem="SISTEMA", data_ato="2026-08-20")
    con.commit()
    pendentes = SIRC.pendentes_de_remessa(con)
    assert not any(r.get(SIRC.CPF_INCERTO_NA_CARGA) for r in pendentes)
    xml = SIRC.montar(con, pendentes, cns="000000")["lotes"][0]["xml"]
    assert f"<cpf>{CPF_RUIM}</cpf>" in xml

