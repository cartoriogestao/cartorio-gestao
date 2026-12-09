"""O INSTRUMENTO EMITIDO SEM O CLIQUE, À ESPERA DO A3 — PR012, fase 2, 09/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina só conta: nenhum instrumento
        nasce;
      - ligada, emite o instrumento do protesto selado pela mesma
        `emitir_lote` da tela, diz quem emitiu, deixa-o na fila do A3 e se
        identifica como robô na auditoria; a rodada seguinte não emite outro;
      - o protesto sem selo não ganha instrumento;
      - o teto por rodada vale;
      - não emite em dia sem expediente;
      - o processo nasce no catálogo com o teto.

Dado fictício em tudo, o mesmo título dos testes da tela do XML.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

import automacao_processos as PROC
import protesto as PT
import protesto_instrumento as PI
import protesto_instrumento_automacao as PIA
from bd_nativo import banco
from prova_de_intimacao import juntar_prova
from test_protesto_aviso_web import _con, s, titulo_apontado  # noqa: F401
from test_protesto_cenprot_xml_tela import CHAVE
from test_protesto_emissao_lote import _db
from test_protesto_instrumento_assinado import SV

RAIZ = Path(__file__).resolve().parent.parent

#: Quinta, 15/10/2026, 09:00; o protesto foi lavrado na quarta.
AGORA = datetime(2026, 10, 15, 9, 0)


def _protestado(s, *, selo: str | None = "SELO-EXEMPLO-0001") -> int:
    """Um protesto lavrado por edital, com ou sem selo, sem instrumento."""
    tid = titulo_apontado(s)
    con = _con(s)
    with con:
        PT.lancar_intimacao(con, tid, modo="EDITAL", codigo_edital="1/2026",
                            agora="2026-10-10T10:00:00")
        con.execute("UPDATE pt_titulos SET motivo_protesto='1', chave_cenprot=? "
                    "WHERE id=?", (CHAVE, tid))
        juntar_prova(con, tid)
        PT.lancar_protesto(con, tid, sv=SV, agora="2026-10-14T10:00:00",
                           data_extenso="x")
        con.execute("UPDATE pt_atos SET selo=? WHERE titulo_id=? AND tipo='PROTESTO'",
                    (selo, tid))
    con.close()
    return tid


@pytest.fixture
def selado(s):
    db = _db(s)
    # O robô responde pelo responsável das rotinas: sem ADMIN, a auditoria
    # acusa «sem mandante».
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    return _protestado(s)


def _ctx(s, tmp_path, *, pode_agir=True, agora=AGORA, teto=None):
    parametros = {} if teto is None else {PIA.PARAMETRO_DO_TETO: teto}
    return PROC.Contexto(db=_db(s), agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PIA.CODIGO, "parametros": parametros,
                                   "pode_agir": pode_agir})


def _instrumentos(s) -> list[dict]:
    with _db(s).connect() as con:
        return [dict(r) for r in banco(con).ler(
            "SELECT id, titulo_id, emitido_por FROM pt_instrumentos ORDER BY id")]


def test_desligada_so_conta(selado, s, tmp_path):
    r = PIA.emitir_os_instrumentos(_ctx(s, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "1 protesto(s) selado(s) sem instrumento" in r["relato"]
    assert r["acoes"] == [] and _instrumentos(s) == []


def test_ligada_emite_o_do_selado_e_nao_repete(selado, s, tmp_path):
    r = PIA.emitir_os_instrumentos(_ctx(s, tmp_path))
    [ins] = _instrumentos(s)
    assert ins["titulo_id"] == selado and ins["emitido_por"] == PIA.EMITIDO_PELA_AUTOMACAO
    [acao] = r["acoes"]
    assert acao["titulo_id"] == selado and acao["instrumento_id"] == ins["id"]
    assert r["situacao"] == "AVISO" and "esperando a assinatura com o A3" in r["relato"]
    with _db(s).connect() as con:
        assert PI.falta_do_titulo(con, selado) == PI.FALTA_ASSINAR
        assert [a["id"] for a in PI.a_assinar(con)] == [ins["id"]]
        audit = banco(con).um("SELECT agente, a_mando_de FROM audit_logs "
                              "WHERE action = 'PROTESTO_INSTRUMENTO'")
        assert audit["agente"] == PIA.AGENTE and audit["a_mando_de"]
    de_novo = PIA.emitir_os_instrumentos(_ctx(s, tmp_path, agora=AGORA.replace(minute=30)))
    assert de_novo["acoes"] == [] and len(_instrumentos(s)) == 1
    assert de_novo["situacao"] == "AVISO" and "1 instrumento(s) esperando" in de_novo["relato"]


def test_sem_selo_nao_emite(s, tmp_path):
    _protestado(s, selo=None)
    r = PIA.emitir_os_instrumentos(_ctx(s, tmp_path))
    assert r["situacao"] == "AVISO" and "sem selo" in r["relato"]
    assert r["acoes"] == [] and _instrumentos(s) == []


def test_o_teto_por_rodada_vale(selado, s, tmp_path):
    r = PIA.emitir_os_instrumentos(_ctx(s, tmp_path, teto=0))
    assert r["acoes"] == [] and "teto" in r["relato"]
    assert _instrumentos(s) == []


def test_nao_emite_em_dia_sem_expediente(selado, s, tmp_path):
    r = PIA.emitir_os_instrumentos(_ctx(s, tmp_path, agora=datetime(2026, 10, 17, 9, 0)))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"]
    assert _instrumentos(s) == []


def test_sem_protesto_e_ok(s, tmp_path):
    r = PIA.emitir_os_instrumentos(_ctx(s, tmp_path))
    assert r["situacao"] == "OK" and r["acoes"] == []


def test_o_processo_nasce_no_catalogo_com_o_teto():
    [semente] = [x for x in PROC.sementes_de_outros_modulos() if x["codigo"] == PIA.CODIGO]
    assert semente["alvo"] == "protesto_instrumento_automacao:emitir_os_instrumentos"
    assert semente["parametros"][PIA.PARAMETRO_DO_TETO] == PIA.TETO_DE_FABRICA
