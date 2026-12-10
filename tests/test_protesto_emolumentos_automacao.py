"""O ARQUIVO DE EMOLUMENTOS À CENPROT SEM O CLIQUE — PR012, fase 4, 09/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina conta e não chama a Central;
      - ligada, manda o arquivo da mesma `gerar_emolumentos` da tela, grava
        `cenprot_custas_enviadas` como robô (a ação que o roteiro lê) e não
        manda de novo sem protesto novo;
      - a recusa da Central fica FALHOU, sem auditoria de envio, e a rodada
        seguinte tenta de novo;
      - o mesmo conteúdo não sobe duas vezes no mesmo dia;
      - sem credencial, em dia sem expediente ou com arquivo vazio, não manda;
      - o processo nasce no catálogo com o teto.

A CENTRAL É SEMPRE SIMULADA: nenhuma chamada sai. Dado fictício em tudo.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

import automacao_processos as PROC
import cenprot_api as API
import protesto_cenprot as PCEN
import protesto_emolumentos_automacao as PEA
import protesto_passos as PP
from bd_nativo import banco
from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_cenprot_xml_tela import (_codigos_da_casa, chave_e_cert,  # noqa: F401
                                            pronto)
from test_protesto_emissao_lote import _db

RAIZ = Path(__file__).resolve().parent.parent
#: Quinta, 15/10/2026, 12:00; o protesto foi lavrado na quarta.
AGORA = datetime(2026, 10, 15, 12, 0)
NOME = "MA-2199999-01-E-20261015-01.txt"
ACEITO = {"status": True, "mensagem": "Importação realizada com sucesso", "feedback": []}


@pytest.fixture
def casa(pronto, s, monkeypatch):
    _codigos_da_casa(s)
    db = _db(s)
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    monkeypatch.setattr(PCEN, "gerar_emolumentos", lambda *a, **k: {
        "nome": NOME, "conteudo": "CABECALHO\r\nLINHA\r\n", "linhas": 1, "fora": [],
        "vigencia": 10022})
    monkeypatch.setattr(PEA, "_tem_credencial", lambda ctx: True)
    monkeypatch.setattr(API, "enviar_custas", lambda *a, **k: pytest.fail(
        "a rotina chamou a CENPROT de verdade"))
    return s


def _central(monkeypatch, *respostas) -> list:
    """A CENPROT simulada: cada chamada leva a próxima resposta (ou exceção)."""
    chamadas: list = []
    fila = list(respostas)

    def enviar(nome, conteudo_b64, ctx):
        chamadas.append(nome)
        r = fila.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r
    monkeypatch.setattr(PEA, "_enviar", enviar)
    return chamadas


def _ctx(s, tmp_path, *, pode_agir=True, agora=AGORA):
    return PROC.Contexto(db=_db(s), agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PEA.CODIGO, "pode_agir": pode_agir,
                                   "parametros": {PP.PARAMETRO_DO_TETO: PEA.TETO_DE_FABRICA}})


def _envios(s) -> list[dict]:
    with _db(s).connect() as con:
        return [dict(r) for r in banco(con).ler(
            "SELECT agente, a_mando_de FROM audit_logs WHERE action = %s ORDER BY id",
            (PEA.ACAO_DO_ENVIO,))]


def test_desligada_conta_e_nao_chama(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch)
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "1 protesto(s) com chave" in r["relato"]
    assert chamadas == [] and _envios(casa) == []


def test_ligada_manda_audita_como_robo_e_nao_repete(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch, ACEITO)
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path))
    assert chamadas == [NOME] and r["situacao"] == "OK"
    assert "subiu à CENPROT" in r["relato"] and r["acoes"][0]["arquivo"] == NOME
    [envio] = _envios(casa)
    assert envio["agente"] == PEA.AGENTE and envio["a_mando_de"]
    de_novo = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path, agora=AGORA.replace(hour=17)))
    assert de_novo["situacao"] == "OK" and chamadas == [NOME]


def test_a_recusa_fica_falhou_e_tenta_de_novo(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch, API.CenprotRecusou("Layout inválido"), ACEITO)
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path))
    assert r["situacao"] == "ERRO" and "Layout inválido" in r["relato"]
    assert _envios(casa) == []
    with _db(casa).connect() as con:
        [passo] = banco(con).ler("SELECT situacao, tentativas FROM pt_passos")
    assert passo["situacao"] == PP.FALHOU and passo["tentativas"] == 1
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path, agora=AGORA.replace(hour=17)))
    assert r["situacao"] == "OK" and chamadas == [NOME, NOME]
    assert len(_envios(casa)) == 1


def test_o_mesmo_conteudo_nao_sobe_duas_vezes_no_dia(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch, ACEITO)
    PEA.enviar_os_emolumentos(_ctx(casa, tmp_path))
    # Como se o protesto fosse novo de novo: a versão do passo (dia + hash)
    # segura o segundo envio do mesmo arquivo.
    monkeypatch.setattr(PEA, "pendentes", lambda con: [1])
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path, agora=AGORA.replace(hour=17)))
    assert r["situacao"] == "OK" and "já subiu hoje" in r["relato"]
    assert chamadas == [NOME]


def test_sem_credencial_nao_manda(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch)
    monkeypatch.setattr(PEA, "_tem_credencial", lambda ctx: False)
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path))
    assert r["situacao"] == "ERRO" and "credencial" in r["relato"] and chamadas == []


def test_em_dia_sem_expediente_nao_manda(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch)
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path, agora=datetime(2026, 10, 17, 12, 0)))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"] and chamadas == []


def test_arquivo_vazio_nao_se_manda(casa, tmp_path, monkeypatch):
    chamadas = _central(monkeypatch)
    monkeypatch.setattr(PCEN, "gerar_emolumentos", lambda *a, **k: {
        "nome": NOME, "conteudo": "CABECALHO\r\n", "linhas": 0,
        "fora": [{"id": 1, "motivo": "sem faixa"}], "vigencia": 10022})
    r = PEA.enviar_os_emolumentos(_ctx(casa, tmp_path))
    assert r["situacao"] == "AVISO" and "nenhum entra no arquivo" in r["relato"]
    assert chamadas == []


def test_o_processo_nasce_no_catalogo_com_o_teto():
    [semente] = [x for x in PROC.sementes_de_outros_modulos() if x["codigo"] == PEA.CODIGO]
    assert semente["alvo"] == "protesto_emolumentos_automacao:enviar_os_emolumentos"
    assert semente["parametros"][PP.PARAMETRO_DO_TETO] == PEA.TETO_DE_FABRICA
