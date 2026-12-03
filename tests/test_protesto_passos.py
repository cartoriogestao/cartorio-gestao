"""OS PASSOS DA AUTOMAÇÃO DO PROTESTO — PR012, 02/12/2026.

O QUE ESTES TESTES GUARDAM
      - a mesma operação sobre o mesmo fato só começa uma vez (chave UNIQUE);
        fato novo (outra versão) é outra operação;
      - o FEITO não se repete; a resposta INCERTA não se repete sozinha:
        vira «conferir na Central», e só a pessoa a resolve;
      - a falha CERTA volta, até o limite de tentativas;
      - reiniciar a máquina não refaz: o EM_CURSO esquecido vira INCERTO;
      - processo sem teto escrito não começa nada, e o teto do dia conta cada
        operação uma vez.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste  # noqa: E402

import protesto_passos as PP  # noqa: E402
from nucleo_schema import init_nucleo_schema  # noqa: E402
from pt_schema import init_pt_schema  # noqa: E402

AGORA = datetime(2026, 12, 2, 10, 0, 0)
PROC = "PROTESTO_TESTE"


@pytest.fixture
def con():
    c = conexao_de_teste()
    init_nucleo_schema(c)
    init_pt_schema(c)
    return c


def comecar(con, *, titulo=7, versao="v1", teto=10, agora=AGORA, passo="CENPROT_ANUENCIA"):
    return PP.comecar(con, processo=PROC, passo=passo, titulo_id=titulo, versao=versao,
                      teto=teto, agora=agora, quem="robo")


def test_a_chave_e_passo_titulo_e_versao():
    assert PP.chave_de_operacao("cenprot_anuencia", 7, "abc123") == "CENPROT_ANUENCIA:7:abc123"
    assert PP.chave_de_operacao("RETORNO", None, "2026-12-02") == "RETORNO:-:2026-12-02"
    # O que não é letra, número ou separador simples vira `_`: a chave não
    # carrega texto livre.
    assert PP.chave_de_operacao("CRA", 1, "a b;c") == "CRA:1:a_b_c"
    with pytest.raises(PP.PassoError, match="versão"):
        PP.chave_de_operacao("CRA", 1, "  ")


def test_a_mesma_operacao_so_comeca_uma_vez(con):
    r = comecar(con)
    assert r["pode"] and r["passo"]["situacao"] == PP.EM_CURSO
    assert r["passo"]["tentativas"] == 1
    de_novo = comecar(con)
    assert not de_novo["pode"] and "em curso" in de_novo["motivo"]
    PP.terminar(con, r["chave"], PP.FEITO, agora=AGORA, referencia="PROTOCOLO-1")
    feito = comecar(con)
    assert not feito["pode"] and "não se repete" in feito["motivo"]
    # Fato novo é outra operação.
    assert comecar(con, versao="v2")["pode"]


def test_a_resposta_incerta_nao_se_repete_e_a_pessoa_resolve(con):
    r = comecar(con)
    PP.terminar(con, r["chave"], PP.INCERTO, agora=AGORA, resultado="tempo esgotado")
    assert not comecar(con)["pode"]
    assert [p["chave"] for p in PP.a_conferir(con, processo=PROC)] == [r["chave"]]
    with pytest.raises(PP.PassoError, match="cinco letras"):
        PP.conferir(con, r["chave"], feito=False, quem="mario", nota="", agora=AGORA)
    PP.conferir(con, r["chave"], feito=False, quem="mario",
                nota="a Central não tem o pedido", agora=AGORA)
    assert PP.a_conferir(con) == []
    volta = comecar(con, agora=AGORA + timedelta(minutes=5))
    assert volta["pode"] and volta["passo"]["tentativas"] == 2


def test_conferido_como_feito_nao_volta(con):
    r = comecar(con)
    PP.terminar(con, r["chave"], PP.INCERTO, agora=AGORA)
    p = PP.conferir(con, r["chave"], feito=True, quem="mario",
                    nota="a Central mostra o pedido aceito", agora=AGORA)
    assert p["situacao"] == PP.FEITO and p["conferido_por"] == "mario"
    assert not comecar(con)["pode"]


def test_a_falha_certa_volta_ate_o_limite(con):
    for n in range(PP.LIMITE_DE_TENTATIVAS):
        r = comecar(con, agora=AGORA + timedelta(minutes=n))
        assert r["pode"], r["motivo"]
        PP.terminar(con, r["chave"], PP.FALHOU, agora=AGORA, resultado="recusado: 400")
    fim = comecar(con, agora=AGORA + timedelta(minutes=10))
    assert not fim["pode"] and "passa a uma pessoa" in fim["motivo"]


def test_so_se_termina_o_que_esta_em_curso(con):
    r = comecar(con)
    PP.terminar(con, r["chave"], PP.FEITO, agora=AGORA)
    with pytest.raises(PP.PassoError, match="em curso"):
        PP.terminar(con, r["chave"], PP.FEITO, agora=AGORA)
    with pytest.raises(PP.PassoError, match="Desfecho"):
        PP.terminar(con, r["chave"], "TALVEZ", agora=AGORA)


def test_reiniciar_nao_refaz_o_em_curso_vira_incerto(con):
    esquecido = comecar(con, titulo=1)
    feito = comecar(con, titulo=2)
    PP.terminar(con, feito["chave"], PP.FEITO, agora=AGORA)
    recente = comecar(con, titulo=3, agora=AGORA + timedelta(minutes=50))
    mudaram = PP.retomar(con, agora=AGORA + timedelta(hours=1))
    assert [m["chave"] for m in mudaram] == [esquecido["chave"]]
    assert PP.ler(con, esquecido["chave"])["situacao"] == PP.INCERTO
    assert PP.ler(con, feito["chave"])["situacao"] == PP.FEITO
    assert PP.ler(con, recente["chave"])["situacao"] == PP.EM_CURSO
    assert not comecar(con, titulo=1, agora=AGORA + timedelta(hours=2))["pode"]


def test_sem_teto_escrito_nao_age(con):
    r = comecar(con, teto=None)
    assert not r["pode"] and "teto do dia" in r["motivo"]
    assert PP.ler(con, r["chave"])["situacao"] == PP.PREPARADO
    assert PP.teto_do_processo({"parametros": {}}) is None
    assert PP.teto_do_processo({"parametros": {"teto_do_dia": "0"}}) is None
    assert PP.teto_do_processo({"parametros": {"teto_do_dia": "abc"}}) is None
    assert PP.teto_do_processo({"parametros": {"teto_do_dia": 25}}) == 25


def test_o_teto_do_dia_conta_cada_operacao_uma_vez(con):
    a = comecar(con, titulo=1, teto=2)
    PP.terminar(con, a["chave"], PP.FALHOU, agora=AGORA)
    b = comecar(con, titulo=2, teto=2)
    assert b["pode"]
    c = comecar(con, titulo=3, teto=2)
    assert not c["pode"] and "teto do dia (2)" in c["motivo"]
    # A falha que volta no mesmo dia não come outra vaga.
    assert comecar(con, titulo=1, teto=2, agora=AGORA + timedelta(minutes=1))["pode"]
    # No dia seguinte o teto zera; outro processo tem o seu.
    assert comecar(con, titulo=3, teto=2, agora=AGORA + timedelta(days=1))["pode"]
    assert PP.comecar(con, processo="OUTRO", passo="X", titulo_id=9, versao="v1",
                      teto=1, agora=AGORA)["pode"]
