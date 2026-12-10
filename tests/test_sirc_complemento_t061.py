"""A referência interna do sistema não vai ao SIRC (T061, decisão do titular
de 10/12/2026).

O QUE ESTES TESTES GUARDAM
    · o corte, num lugar só (`sirc_remessa.complemento_para_o_sirc`), tira só
      «(assento N)», «; pendência rc_anotacoes N» e o «(alvo …)» colado a ela,
      e a pontuação solta das pontas — o caso no formato do assento 8458 passa
      de 218 para 177 caracteres;
    · o que NÃO se corta: parêntese de lei, «assento» no texto jurídico,
      «pendência» sem «rc_anotacoes N», parêntese que não começa com «alvo » e
      o «(alvo …)» que não vem logo depois da pendência;
    · a alteração do acervo: o XML sai cortado, a tela mostra «cortado do
      complemento», o aviso some quando o corte resolve e fica quando sobra
      algo interno, o complemento curto depois do corte fica RETIDO, e
      `rc_atos.fundamento` não muda.

Textos e matrículas daqui são inventados.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    _ato, _con, _nascimento, _preparar, _subiu, casa)

#: Matrícula inventada (CNS 000000), com os 32 dígitos da real.
MATRICULA = "00000001551980400001123000456722"
#: No formato do caso medido (rc_atos 496 / assento 8458): 218 → 177.
INICIO = ("Anotação do óbito comunicado pela serventia de origem, nos termos do "
          "art. 106 da Lei n.º 6.015/1973: no Livro C-1 fls. 123 termo 4567, "
          f"matrícula {MATRICULA}")
COMO_O_8458 = f"{INICIO} (assento 8315); pendência rc_anotacoes 3"
#: No formato do 501 / 8461: a compartilhada, com o «(alvo …)» colado.
COMO_O_8461 = (f"{INICIO} (assento 8316); pendência rc_anotacoes 7 "
               "(alvo NASCIMENTO, compartilhada com o nascimento do cônjuge)")


def test_o_caso_no_formato_do_8458():
    assert len(COMO_O_8458) == 218 and len(INICIO) == 177
    depois, cortado = SIRC.complemento_para_o_sirc(COMO_O_8458)
    assert depois == INICIO and len(depois) == 177
    assert cortado == ["(assento 8315)", "; pendência rc_anotacoes 3"]


def test_o_caso_no_formato_do_8461_corta_o_alvo_colado():
    depois, cortado = SIRC.complemento_para_o_sirc(COMO_O_8461)
    assert depois == INICIO
    assert cortado[-1] == ("; pendência rc_anotacoes 7 (alvo NASCIMENTO, "
                           "compartilhada com o nascimento do cônjuge)")


@pytest.mark.parametrize("texto", [
    # parêntese de lei
    "Averbação da retificação (art. 106 da Lei 6.015/73; arts. 367-372 do CN-TJMA)",
    # «assento» no texto jurídico, sem o parêntese «(assento N)»
    "Anotação à margem do assento de nascimento 1234, termo 12 do livro A-3",
    "Anotação feita conforme o assento 8315 do livro C-1, folha 12",
    # «pendência» sem «rc_anotacoes N»
    "Anotação de casamento; pendência de documentos supridos pelo oficial",
    "Anotação de casamento; pendência rc_anotacoes sem número",
    # parêntese que não começa com «alvo »
    "Anotação de óbito, livro C-1 (conforme ofício 12 do juízo da comarca)",
    "Anotação de óbito, livro C-1 (o alvo NASCIMENTO foi conferido)",
    # «(alvo …)» que não vem logo depois da pendência
    "Anotação de óbito (alvo NASCIMENTO, compartilhada) no livro C-1, folha 12",
    "Anotação de óbito; pendência resolvida (alvo NASCIMENTO, compartilhada)",
])
def test_o_que_nao_e_a_referencia_do_sistema_fica(texto):
    assert SIRC.complemento_para_o_sirc(texto) == (texto, [])


def test_o_alvo_que_nao_vem_colado_a_pendencia_fica():
    texto = (f"{INICIO}; pendência rc_anotacoes 7; observação "
             "(alvo NASCIMENTO, compartilhada)")
    depois, cortado = SIRC.complemento_para_o_sirc(texto)
    assert cortado == ["; pendência rc_anotacoes 7"]
    assert depois == f"{INICIO}; observação (alvo NASCIMENTO, compartilhada)"


def test_o_parentese_que_nao_e_alvo_fica_depois_da_pendencia():
    texto = f"{INICIO}; pendência rc_anotacoes 7 (conforme ofício 12)"
    depois, cortado = SIRC.complemento_para_o_sirc(texto)
    assert cortado == ["; pendência rc_anotacoes 7"]
    assert depois == f"{INICIO} (conforme ofício 12)"


def test_o_bloco_da_remessa_sai_cortado():
    xml = SIRC._bloco_dos_atos("NASCIMENTO", [
        {"tipo": "ANOTACAO", "data_ato": "2026-10-20", "fundamento": COMO_O_8458}])
    assert f"<dadosComplementares>{INICIO}</dadosComplementares>" in xml
    assert "rc_anotacoes" not in xml and "(assento" not in xml


# ------------------------------------------------ a alteração do acervo


def _com_anotacao(casa, texto):
    aid = _nascimento(casa, ato=None)
    con = _con(casa)
    _ato(con, aid, tipo="ANOTACAO", fundamento=texto)
    con.commit()
    _subiu(casa, aid)
    return aid


def _fundamento(casa, aid):
    return _con(casa).execute("SELECT fundamento FROM rc_atos WHERE assento_id=?",
                              (aid,)).fetchone()[0]


@pytest.mark.parametrize("texto", [COMO_O_8458, COMO_O_8461])
def test_a_alteracao_vai_cortada_sem_aviso_e_o_fundamento_nao_muda(casa, texto):
    aid = _com_anotacao(casa, texto)
    p = _preparar(casa, aid)
    assert p["retidos"] == [], p["retidos"]
    assert p["blocos"][0]["complemento"] == INICIO
    assert p["blocos"][0]["cortado"]
    assert "rc_anotacoes" not in p["xml"] and "(assento" not in p["xml"]
    assert not any("referência interna" in x for x in p["avisos"]), p["avisos"]
    assert _fundamento(casa, aid) == texto                     # o banco fica


def test_o_que_sobra_interno_continua_avisando(casa):
    texto = f"{INICIO} (assento 8316); pendência rc_averbacoes 4"
    aid = _com_anotacao(casa, texto)
    p = _preparar(casa, aid)
    assert p["blocos"][0]["complemento"] == f"{INICIO}; pendência rc_averbacoes 4"
    assert any("referência interna" in x and "pendência rc_averbacoes" in x
               for x in p["avisos"]), p["avisos"]
    assert _fundamento(casa, aid) == texto


def test_o_complemento_curto_depois_do_corte_fica_retido(casa):
    texto = "Óbito (assento 8315); pendência rc_anotacoes 3"
    aid = _com_anotacao(casa, texto)
    p = _preparar(casa, aid)
    assert SIRC.complemento_para_o_sirc(texto)[0] == "Óbito"
    # desde o C+A (T061), quem retém é a remessa (`o_que_falta`), antes do bloco
    assert any("o mínimo é 10" in x for x in p["retidos"]), p["retidos"]
    assert not p["pode_enviar"]
    assert _fundamento(casa, aid) == texto


def test_a_tela_mostra_o_que_foi_cortado(casa):
    aid = _com_anotacao(casa, COMO_O_8461)
    html = casa["c"].get(f"/rcpn/{aid}/sirc-alteracao-acervo").get_data(as_text=True)
    assert "cortado do complemento:" in html
    assert "(alvo NASCIMENTO, compartilhada com o nascimento do cônjuge)" in html
