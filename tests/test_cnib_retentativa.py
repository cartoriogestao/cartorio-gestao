"""Recuperação da leitura automática após uma falha segura de repetir."""
import errno
import socket
from datetime import datetime, timedelta
from threading import Lock
from types import SimpleNamespace

import pytest

import cadeias_automaticas as CA
import centrais_http as HTTP
import cnib_api as API
import cnib_atualizador as ATZ
import cnib_web as WEB
from tests.test_cnib_fila import CPF, ordens, pagina

INICIO = datetime(2026, 11, 23, 8)


class AgendaControlada:
    def __init__(self):
        self.agora = INICIO
        self.rodadas = []
        self.retentativas = []

    def thread(self, *, target, **_):
        return SimpleNamespace(start=lambda: self.rodadas.append(target))

    def timer(self, segundos, acao):
        quando = self.agora + timedelta(seconds=segundos)
        return SimpleNamespace(start=lambda: self.retentativas.append((quando, acao)))

    def executar(self):
        self.rodadas.pop(0)()

    def despertar(self):
        self.agora, acao = self.retentativas.pop(0)
        acao()


@pytest.fixture
def rotina(cg_casa, monkeypatch):
    app, db = cg_casa["app"], cg_casa["db"]
    agenda = AgendaControlada()
    monkeypatch.setattr(WEB, "threading",
                        SimpleNamespace(Thread=agenda.thread, Timer=agenda.timer, Lock=Lock))
    monkeypatch.setattr(db, "now", lambda: agenda.agora.isoformat(timespec="seconds"))
    monkeypatch.setattr(ATZ, "esta_pronto", lambda con: {"pronto": True})
    db.set_settings({ATZ.CHAVE_DO_CPF: CPF, ATZ.CHAVE_DA_FILA: "1", ATZ.CHAVE_DA_ROTINA: "1"})
    app.extensions.pop("cnib_verificado", None)
    return db, agenda, app.extensions["cnib_uma_vez_por_dia"]


def _historico(db):
    with db.connect() as con:
        return list(reversed(ATZ.leituras(con)))


def test_dns_falha_duas_vezes_e_recupera_sem_outra_tela(rotina, monkeypatch):
    db, agenda, iniciar = rotina
    respostas = iter((API.CnibFalhaTransitoria("DNS"), API.CnibFalhaTransitoria("DNS"),
                      pagina(ordens("ORDEM-EXEMPLO", dia="23/11/2026 08:00:00"), mais=False)))

    def pedir(**_):
        resposta = next(respostas)
        if isinstance(resposta, Exception):
            raise resposta
        return resposta

    monkeypatch.setattr(API, "uma_pagina_da_fila", pedir)
    iniciar()
    iniciar()
    assert len(agenda.rodadas) == 1
    agenda.executar()
    assert [r["falha_transitoria"] for r in _historico(db)] == [1]
    assert agenda.retentativas[0][0] == INICIO + timedelta(minutes=15)
    iniciar()
    assert not agenda.rodadas
    agenda.despertar()
    agenda.executar()
    assert agenda.retentativas[0][0] == INICIO + timedelta(minutes=30)

    agenda.despertar()
    agenda.executar()
    assert [r["situacao"] for r in _historico(db)] == [ATZ.ERRO, ATZ.ERRO, ATZ.OK]
    assert not agenda.retentativas
    with db.connect() as con:
        assert ATZ.data_da_base(con, hoje=agenda.agora.date()) == "2026-11-23"
        assert CA._elos_da_leitura(con, agenda.agora.date()) == []


@pytest.mark.parametrize("erro", ["credencial recusada", "resposta da fila perdida"])
def test_falha_sem_retentativa_fica_no_historico(rotina, monkeypatch, erro):
    db, agenda, iniciar = rotina

    def pedir(**_):
        raise API.CnibError(erro)

    monkeypatch.setattr(API, "uma_pagina_da_fila", pedir)
    iniciar()
    agenda.executar()
    [falha] = _historico(db)
    assert falha["situacao"] == ATZ.ERRO and falha["falha_transitoria"] == 0
    assert not agenda.retentativas


def test_reinicio_respeita_intervalo_e_pausa_da_rotina(rotina, monkeypatch):
    db, agenda, iniciar = rotina
    dia = INICIO.date().isoformat()
    with db.transaction() as con:
        ATZ.anotar(con, de=dia, ate=dia, situacao=ATZ.ERRO, agora=db.now(),
                   mensagem="Não consegui falar com o CNIB: getaddrinfo failed.")
    agenda.agora += timedelta(minutes=10)
    iniciar()
    assert not agenda.rodadas
    assert agenda.retentativas[0][0] == INICIO + timedelta(minutes=15)
    db.set_settings({ATZ.CHAVE_DA_ROTINA: "0"})
    agenda.despertar()
    assert not agenda.rodadas and not agenda.retentativas


def test_sucesso_manual_enquanto_espera_cancela_nova_ida(rotina):
    db, agenda, iniciar = rotina
    dia = INICIO.date().isoformat()
    with db.transaction() as con:
        ATZ.anotar(con, de=dia, ate=dia, situacao=ATZ.ERRO, agora=db.now(), falha_transitoria=True)
    iniciar()
    agenda.agora += timedelta(minutes=5)
    with db.transaction() as con:
        ATZ.anotar(con, de=dia, ate=dia, situacao=ATZ.OK, agora=db.now())
    agenda.despertar()
    assert not agenda.rodadas and not agenda.retentativas


def test_busca_por_janela_tambem_reagenda_falha_transitoria(rotina, monkeypatch):
    db, agenda, iniciar = rotina
    db.set_settings({ATZ.CHAVE_DA_FILA: "0"})

    def ler(*_, **__):
        raise API.CnibFalhaTransitoria("DNS")

    monkeypatch.setattr(ATZ, "ler_da_central", ler)
    iniciar()
    agenda.executar()
    assert _historico(db)[0]["falha_transitoria"] == 1
    assert agenda.retentativas[0][0] == INICIO + timedelta(minutes=15)


def test_alerta_preserva_inicio_de_uma_interrupcao_longa(rotina):
    db, _, _ = rotina
    inicio = INICIO - timedelta(days=1)
    with db.transaction() as con:
        for i in range(61):
            quando = inicio + timedelta(minutes=15 * i)
            dia = quando.date().isoformat()
            ATZ.anotar(con, de=dia, ate=dia, situacao=ATZ.ERRO, agora=quando.isoformat(),
                       falha_transitoria=True, mensagem="DNS")
    with db.connect() as con:
        [erro] = [e for e in CA._elos_da_leitura(con, INICIO.date()) if e["elo"] == "LEITURA_COM_ERRO"]
    assert erro["desde"] == inicio.date().isoformat()
    assert "61 seguidas" in erro["titulo"]


@pytest.mark.parametrize(("causa", "autenticacao", "repetir"), [
    (socket.gaierror(11001, "getaddrinfo failed"), False, True),
    (ConnectionRefusedError("conexão recusada"), False, True),
    (TimeoutError("tempo esgotado"), True, True),
    (OSError(errno.ENETUNREACH, "sem rota de rede"), True, True),
    (TimeoutError("tempo esgotado da fila"), False, False),
    (ConnectionResetError("conexão perdida após envio"), False, False),
])
def test_so_classifica_falhas_seguras_de_repetir(monkeypatch, causa, autenticacao, repetir):
    def falhar(*_, **__):
        raise HTTP.CentralHttpError("falha de rede", causa=causa)

    monkeypatch.setattr(HTTP, "requisitar", falhar)
    with pytest.raises(API.CnibError) as erro:
        API._bater_cru("POST", API.AUTENTICACAO if autenticacao else "/fila",
                       base="https://cnib.example.test", url_absoluta=autenticacao)
    assert isinstance(erro.value, API.CnibFalhaTransitoria) is repetir
