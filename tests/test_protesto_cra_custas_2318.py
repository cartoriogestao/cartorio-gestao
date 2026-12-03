"""CustasTitulo: o 2318 «Custas atualizadas.» vale como o 2291 (03/12/2026).

Na primeira rodada real, a CRA respondeu título a título, cada mensagem com o
seu `<protocolo>`, o código 2318 e a descrição «Custas atualizadas.», com os
valores certos. O manual de custas só fala do 2291; por isso a execução ficava
ERRO, nada ia para `pt_cra_custas_informadas` e toda rodada reenviava tudo.

Aqui a resposta tem a forma da real, com dados fictícios (protocolos de
exemplo, documento zerado, sem nome). A rede é simulada. O 2291 continua
valendo; 2196, 2292 e o código desconhecido continuam recusa.
"""
from __future__ import annotations

import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste  # noqa: E402

import centrais_cred as CRED  # noqa: E402
import cra21_api as API  # noqa: E402
import protesto_cra_custas as CC  # noqa: E402
from nucleo_schema import init_nucleo_schema  # noqa: E402
from pt_schema import init_pt_schema  # noqa: E402

AGORA = "2026-11-18T09:00:00"
HOJE = date(2026, 11, 18)
#: Seis protocolos de exemplo, como os seis títulos da rodada de 03/12.
PROTOCOLOS = [f"26111700{n:02d}" for n in range(11, 17)]
#: Documento fictício (zerado): o contrato pede um, a resposta o devolve.
DOCUMENTO = "000.000.000-00"
CABECALHO = '<?xml version="1.0" encoding="ISO-8859-1" standalone="no"?>'


def mensagem(protocolo: str, codigo: str, descricao: str) -> str:
    return ("<mensagem>"
            f"<protocolo>{protocolo}</protocolo>"
            "<documento_devedor>00000000000</documento_devedor>"
            f"<codigo>{codigo}</codigo>"
            f"<descricao>{descricao}</descricao>"
            "</mensagem>")


def resposta_por_titulo(pares: list[tuple[str, str]]) -> str:
    descricoes = {"2318": "Custas atualizadas.",
                  "2291": "Custas do título atualizadas com sucesso.",
                  "2196": "Título não encontrado."}
    return (CABECALHO + "<mensagens>"
            + "".join(mensagem(p, c, descricoes.get(c, "Código de exemplo."))
                      for p, c in pares)
            + "</mensagens>")


def resposta_real(protocolos: list[str]) -> str:
    """A forma da resposta de 03/12: uma mensagem 2318 por título."""
    return resposta_por_titulo([(p, "2318") for p in protocolos])


def banco():
    from fixtures.emolumentos_cenprot import carregar
    con = conexao_de_teste()
    con.row_factory = sqlite3.Row
    init_nucleo_schema(con)
    init_pt_schema(con)
    carregar(con)
    con.commit()
    return con


def seis_titulos(con) -> list[int]:
    ids = []
    for n, protocolo in enumerate(PROTOCOLOS, start=1):
        cur = con.execute(
            """INSERT INTO pt_titulos(especie, numero_titulo, nosso_numero,
                   valor_centavos, saldo_centavos, situacao, protocolo,
                   apresentante_codigo, origem, criado_em)
               VALUES ('DMI',?,?,?,?,'APONTADO',?,'237','CRA',?)""",
            (f"DM-{n}", f"90{n}", 10000 + n, 10000 + n, protocolo, AGORA))
        tid = int(cur.lastrowid)
        con.execute(
            "INSERT INTO pt_devedores(titulo_id, nome, documento_numero) VALUES (?,?,?)",
            (tid, "DEVEDOR EXEMPLO", DOCUMENTO))
        ids.append(tid)
    con.commit()
    return ids


def transacao_de(con):
    @contextmanager
    def transacao():
        yield con
        con.commit()
    return transacao


class _Db:
    def __init__(self, con):
        self.con = con
        self.logs = []

    @contextmanager
    def connect(self):
        yield self.con

    def transaction(self):
        return transacao_de(self.con)()

    def log(self, *a, **k):
        self.logs.append((a, k))


class _Ctx:
    def __init__(self, con):
        self.db = _Db(con)
        self.agora = datetime(2026, 11, 18, 12, 0)
        self.pasta_dados = None
        self.processo = {"pode_agir": True}


@pytest.fixture()
def credencial(monkeypatch):
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)


# ------------------------------------------------------------------ a leitura


def test_os_codigos_que_dao_o_titulo_por_informado():
    assert CC.CODIGOS_ATUALIZADO == {"2291", "2318"}
    assert CC.CODIGO_NAO_ENCONTRADO not in CC.CODIGOS_ATUALIZADO
    assert CC.CODIGO_CAMPOS_INVALIDOS not in CC.CODIGOS_ATUALIZADO


def test_a_resposta_real_2318_por_titulo_e_aceita():
    lido = CC.interpretar_resposta(resposta_real(PROTOCOLOS))
    assert lido["ok"] and lido["recusas"] == []
    assert lido["codigo"] == "2318"
    assert lido["protocolos_aceitos"] == set(PROTOCOLOS)


def test_2318_para_o_arquivo_inteiro_e_aceito():
    lido = CC.interpretar_resposta(
        CABECALHO + "<mensagem><codigo>2318</codigo>"
        "<descricao>Custas atualizadas.</descricao></mensagem>")
    assert lido["ok"] and lido["codigo"] == "2318"
    assert lido["protocolos_aceitos"] is None


def test_o_2291_continua_valendo_sozinho_e_ao_lado_do_2318():
    lido = CC.interpretar_resposta(resposta_por_titulo([(PROTOCOLOS[0], "2291")]))
    assert lido["ok"] and lido["codigo"] == "2291"
    lido = CC.interpretar_resposta(resposta_por_titulo(
        [(PROTOCOLOS[0], "2291"), (PROTOCOLOS[1], "2318")]))
    assert lido["ok"] and lido["protocolos_aceitos"] == set(PROTOCOLOS[:2])


def test_codigo_desconhecido_continua_recusa():
    with pytest.raises(API.CraRecusou) as e:
        CC.interpretar_resposta(
            CABECALHO + "<mensagem><codigo>9999</codigo>"
            "<descricao>Código de exemplo.</descricao></mensagem>")
    assert e.value.codigo == "9999"
    with pytest.raises(API.CraRecusou):
        CC.interpretar_resposta(resposta_por_titulo([(PROTOCOLOS[0], "9999")]))


def test_por_titulo_aceita_os_2318_e_recusa_o_resto():
    lido = CC.interpretar_resposta(resposta_por_titulo(
        [(PROTOCOLOS[0], "2318"), (PROTOCOLOS[1], "2196"), (PROTOCOLOS[2], "9999")]))
    assert not lido["ok"] and lido["codigo"] == "2318"
    assert lido["protocolos_aceitos"] == {PROTOCOLOS[0]}
    assert len(lido["recusas"]) == 2
    assert PROTOCOLOS[1] in lido["recusas"][0] and "2196" in lido["recusas"][0]


# ------------------------------------------------------------------ o envio


def test_o_envio_com_2318_grava_os_informados_e_nao_repete(monkeypatch, credencial):
    con = banco()
    ids = seis_titulos(con)
    enviados = []

    def falso(nome, conteudo, ambiente, *, pasta=None):
        enviados.append(nome)
        return resposta_real(PROTOCOLOS)

    monkeypatch.setattr(API, "enviar_custas_titulo", falso)
    r = CC.enviar(transacao_de(con), hoje=HOJE, usuario="OFICIAL")
    assert r["enviado"] and r["titulos"] == 6 and r["informados"] == 6
    assert r["recusas"] == []
    linha = con.execute("SELECT * FROM pt_cra_custas_envios").fetchone()
    assert linha["enviado_em"] and linha["codigo"] == "2318" and not linha["erro"]
    informados = {int(x["titulo_id"]) for x in con.execute(
        "SELECT titulo_id FROM pt_cra_custas_informadas").fetchall()}
    assert informados == set(ids)

    r2 = CC.enviar(transacao_de(con), hoje=HOJE)
    assert not r2["enviado"] and enviados == ["E0001811.261"], "nada mudou, nada vai"


def test_a_rotina_com_2318_fica_ok_e_a_seguinte_nao_reenvia(monkeypatch, credencial):
    import identidade_do_robo  # noqa: F401 — a auditoria do robô o usa
    con = banco()
    seis_titulos(con)
    chamadas = []
    monkeypatch.setattr(API, "enviar_custas_titulo",
                        lambda *a, **k: chamadas.append(1) or resposta_real(PROTOCOLOS))
    ctx = _Ctx(con)
    r = CC.rodar(ctx)
    assert r["situacao"] == "OK", r
    assert r["acoes"][0]["titulos"] == 6 and r["acoes"][0]["informados"] == 6
    segunda = CC.rodar(ctx)
    assert segunda["situacao"] == "OK" and segunda["acoes"] == []
    assert len(chamadas) == 1
