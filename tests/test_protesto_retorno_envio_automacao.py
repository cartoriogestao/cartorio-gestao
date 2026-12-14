"""O RETORNO DA AUTOMAÇÃO ENVIADO À CRA ANTES DAS 11h30 — PR012, fase 4, 09/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina conta e não chama a CRA;
      - ligada, envia o retorno que a automação gerou, pela mesma
        `enviar_arquivo` da tela (o arquivo fica enviado), grava como robô e
        não manda de novo; o andamento em par não vai pela API;
      - o arquivo gerado à mão não é dela;
      - a recusa da CRA fica FALHOU, o arquivo fica recusado e passa a uma
        pessoa;
      - a falha de rede fica INCERTO, e a rotina não manda aquele arquivo de
        novo;
      - não envia em dia sem expediente;
      - o processo nasce no catálogo com o teto.

A CRA É SEMPRE SIMULADA na rede (`protesto_cra_envio._transmitir`): nenhuma
chamada sai. O resto do envio é o de verdade. Dado fictício em tudo.
"""
from __future__ import annotations

from datetime import datetime

import pytest

import centrais_cred as CRED
import cra21_api as CRA
import protesto_cra_envio as PCE
import protesto_passos as PP
import protesto_retorno as PRE
import protesto_retorno_automacao as PRA
import protesto_retorno_envio_automacao as PREA
from bd_nativo import banco
import automacao_processos as PROC
from test_protesto_retorno_automacao import AGORA, RAIZ, _protestado, casa  # noqa: F401
from test_protesto_retorno_automacao import _ctx as _ctx_do_gerar

ACEITO = {"ok": True, "codigo": "0000", "resposta": "<relatorio><codigo>0000</codigo></relatorio>"}


@pytest.fixture
def gerados(casa, tmp_path):
    """O retorno (e o andamento em par) que a rotina do PR7 gerou, não enviados.
    Devolve o id do retorno."""
    db = casa["db"]
    _protestado(db, "7101/1")
    r = PRA.gerar_os_retornos(_ctx_do_gerar(db, tmp_path))
    [acao] = r["acoes"]
    return casa, [acao["retorno_id"]]


def _cra(monkeypatch, *respostas) -> list:
    """A rede da CRA simulada: cada transmissão leva a próxima resposta."""
    chamadas: list = []
    fila = list(respostas)

    def transmitir(preparado, qual, pasta=None):
        chamadas.append(preparado["retorno_id"])
        r = fila.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r
    monkeypatch.setattr(PCE, "_transmitir", transmitir)
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)
    for qual in ("enviar_retorno", "enviar_confirmacao", "chamar"):
        monkeypatch.setattr(CRA, qual, lambda *a, **k: pytest.fail(
            "a rotina chamou a CRA de verdade"))
    return chamadas


def _ctx(db, tmp_path, *, pode_agir=True, agora=AGORA):
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PREA.CODIGO, "pode_agir": pode_agir,
                                   "parametros": {PP.PARAMETRO_DO_TETO:
                                                  PREA.TETO_DE_FABRICA}})


def _arquivo(db, rid) -> dict:
    with db.connect() as con:
        return dict(PRE.retorno(con, rid))


def test_desligada_conta_e_nao_chama(gerados, tmp_path, monkeypatch):
    casa, ids = gerados
    chamadas = _cra(monkeypatch)
    r = PREA.enviar_os_retornos(_ctx(casa["db"], tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "1 arquivo(s) da automação" in r["relato"] and chamadas == []


def test_ligada_envia_o_retorno_grava_como_robo_e_nao_repete(gerados, tmp_path, monkeypatch):
    casa, ids = gerados
    db = casa["db"]
    chamadas = _cra(monkeypatch, ACEITO)
    r = PREA.enviar_os_retornos(_ctx(db, tmp_path))
    assert chamadas == ids and r["situacao"] == "OK"
    assert [a["retorno_id"] for a in r["acoes"]] == ids
    assert _arquivo(db, ids[0])["cra_enviado_em"]
    with db.connect() as con:
        [andamento] = banco(con).ler(
            "SELECT cra_enviado_em FROM pt_retornos WHERE tipo = 'SDTBFOAND'")
    assert andamento["cra_enviado_em"] is None      # sobe pelo portal, com a pessoa
    with db.connect() as con:
        agentes = {l["agente"] for l in banco(con).ler(
            "SELECT agente FROM audit_logs WHERE action = 'PROTESTO_ENVIO_CRA'")}
    assert agentes == {PREA.AGENTE}
    de_novo = PREA.enviar_os_retornos(_ctx(db, tmp_path, agora=AGORA.replace(minute=15)))
    assert de_novo["situacao"] == "OK" and chamadas == ids


def test_o_gerado_a_mao_nao_e_dela(gerados, tmp_path, monkeypatch):
    casa, ids = gerados
    db = casa["db"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE pt_retornos SET gerado_por = 'escrevente.teste'")
    chamadas = _cra(monkeypatch)
    r = PREA.enviar_os_retornos(_ctx(db, tmp_path))
    assert r["situacao"] == "OK" and chamadas == []


def test_a_recusa_fica_falhou_e_passa_a_uma_pessoa(gerados, tmp_path, monkeypatch):
    casa, ids = gerados
    db = casa["db"]
    recusa = CRA.CraRecusou("A CRA recusou (código 2161).", codigo="2161",
                            motivo="NENHUM REGISTRO FOI GRAVADO")
    chamadas = _cra(monkeypatch, recusa, ACEITO)
    r = PREA.enviar_os_retornos(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "a CRA recusou" in r["relato"]
    assert _arquivo(db, ids[0])["cra_recusado_em"]
    with db.connect() as con:
        assert PP.ler(con, PP.chave_de_operacao(PREA.PASSO, None, str(ids[0])))[
            "situacao"] == PP.FALHOU
    de_novo = PREA.enviar_os_retornos(_ctx(db, tmp_path, agora=AGORA.replace(minute=15)))
    assert chamadas == ids          # o recusado não foi de novo
    assert de_novo["situacao"] == "AVISO" and "esperam uma pessoa" in de_novo["relato"]


def test_a_falha_de_rede_fica_incerta_e_nao_se_repete(gerados, tmp_path, monkeypatch):
    casa, ids = gerados
    db = casa["db"]
    chamadas = _cra(monkeypatch, CRA.CraError("a CRA não respondeu em 60 s"), ACEITO)
    r = PREA.enviar_os_retornos(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "confira no portal" in r["relato"]
    with db.connect() as con:
        assert PP.ler(con, PP.chave_de_operacao(PREA.PASSO, None, str(ids[0])))[
            "situacao"] == PP.INCERTO
    PREA.enviar_os_retornos(_ctx(db, tmp_path, agora=AGORA.replace(minute=15)))
    assert chamadas == ids and not _arquivo(db, ids[0])["cra_enviado_em"]


def test_nao_envia_em_dia_sem_expediente(gerados, tmp_path, monkeypatch):
    casa, ids = gerados
    chamadas = _cra(monkeypatch)
    r = PREA.enviar_os_retornos(_ctx(casa["db"], tmp_path, agora=datetime(2026, 12, 5, 9, 0)))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"] and chamadas == []


def test_o_processo_nasce_no_catalogo_com_o_teto():
    [semente] = [x for x in PROC.sementes_de_outros_modulos() if x["codigo"] == PREA.CODIGO]
    assert semente["alvo"] == "protesto_retorno_envio_automacao:enviar_os_retornos"
    assert semente["parametros"][PP.PARAMETRO_DO_TETO] == PREA.TETO_DE_FABRICA
