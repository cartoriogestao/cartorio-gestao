"""OS AVISOS EMITIDOS SOZINHOS, PRONTOS PARA IMPRIMIR — PR012, fase 2 (PR7), 04/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina só conta: nenhum aviso nasce;
      - ligada, emite o aviso do título apontado limpo, se identifica como robô
        na auditoria, e a rodada seguinte não repete;
      - o endereço incompleto e o pedido de desistência ficam para a ficha;
      - com a cobrança do aviso ligada, não emite;
      - não emite em dia sem expediente;
      - a falha ao montar o papel desfaz a emissão, e o passo fica FALHOU;
      - o processo nasce no catálogo com o teto de fábrica.

Dado fictício em tudo, como nos testes do lote.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

import automacao_processos as PROC
import protesto as PT
import protesto_aviso as AV
import protesto_avisos_automacao as PAA
import protesto_desistencia_recebida as DSR
import protesto_emissao_lote as LOTE
import protesto_passos as PP
from bd_nativo import banco
from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_emissao_lote import ENDERECO, SV, _db, casa  # noqa: F401

RAIZ = Path(__file__).resolve().parent.parent

#: Sexta, 04/12/2026, 09:00; os títulos foram apontados na quinta.
AGORA = datetime(2026, 12, 4, 9, 0)
APONTADO = "2026-12-03T10:00:00"


@pytest.fixture
def casa_robo(casa):
    db = _db(casa)
    # O robô responde pelo responsável das rotinas: sem ADMIN, a auditoria
    # acusa «sem mandante».
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    return casa


def _apontado(s, n: int, **endereco) -> int:
    db = _db(s)
    with db.transaction() as con:
        con.row_factory = sqlite3.Row
        tid = PT.cadastrar_titulo(con, {
            "apresentante_codigo": "001", "apresentante_nome": "BANCO EXEMPLO",
            "especie": "DMI", "numero_titulo": f"77{n}/1",
            "nosso_numero": f"NN77{n}", "data_emissao": "2026-10-05",
            "data_vencimento": "2026-11-05", "valor": "100.00",
            "saldo": "110.00", "praca_protesto": "CIDADE EXEMPLO",
            "cedente": {"nome": "LOJA EXEMPLO LTDA", "documento": "00000043000177"},
            "devedores": [{"nome": f"DEVEDOR EXEMPLO {n}", "CPF": "00000000191",
                           "enderecos": [{**ENDERECO, **endereco}]}],
        }, origem="CRA", origem_chave=f"lote77:{n}", agora=APONTADO)
        PT.lancar_apontamento(con, tid, sv=SV, agora=APONTADO,
                              data_extenso="três de dezembro")
    return tid


def _ctx(s, tmp_path, *, pode_agir=True, agora=AGORA, teto=PAA.TETO_DE_FABRICA):
    parametros = {} if teto is None else {PP.PARAMETRO_DO_TETO: teto}
    return PROC.Contexto(db=_db(s), agora=agora, pasta_dados=tmp_path,
                         raiz=RAIZ,
                         processo={"codigo": PAA.CODIGO, "parametros": parametros,
                                   "pode_agir": pode_agir})


def _avisos(s) -> list[dict]:
    with _db(s).connect() as con:
        return [dict(r) for r in banco(con).ler(
            "SELECT id, titulo_id, emitido_por, situacao FROM pt_avisos ORDER BY id")]


def test_desligada_so_conta(casa_robo, tmp_path):
    _apontado(casa_robo, 1)
    r = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert r["acoes"] == [] and _avisos(casa_robo) == []


def test_ligada_emite_o_limpo_e_deixa_o_resto_para_a_ficha(casa_robo, tmp_path):
    limpo = _apontado(casa_robo, 1)
    sem_numero = _apontado(casa_robo, 2, endereco="RUA EXEMPLO")
    com_pedido = _apontado(casa_robo, 3)
    with _db(casa_robo).transaction() as con:
        DSR.registrar(con, com_pedido, recebido_em="2026-12-03",
                      quem_pediu="LOJA EXEMPLO LTDA", canal="EMAIL",
                      agora="2026-12-03T15:00:00", usuario="escrevente.teste")
    r = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path))
    [acao] = r["acoes"]
    assert acao["titulo_id"] == limpo
    [aviso] = _avisos(casa_robo)
    assert aviso["titulo_id"] == limpo and aviso["emitido_por"] == PAA.QUEM_EMITE
    assert r["situacao"] == "AVISO" and "Imprima" in r["relato"]
    assert "2 título(s) ficam para a ficha" in r["relato"]
    assert {"para_a_ficha": [sem_numero, com_pedido]} in r["achados"]
    with _db(casa_robo).connect() as con:
        bd = banco(con)
        passo = PP.ler(con, PP.chave_de_operacao(PAA.PASSO, limpo, PAA.VERSAO))
        assert passo["situacao"] == PP.FEITO and passo["referencia"] == str(aviso["id"])
        audit = bd.um("SELECT agente, a_mando_de FROM audit_logs "
                      "WHERE action='PROTESTO_AVISO'")
        assert audit["agente"] == PAA.AGENTE and audit["a_mando_de"]
    de_novo = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path, agora=AGORA.replace(minute=30)))
    assert de_novo["acoes"] == [] and len(_avisos(casa_robo)) == 1


def test_com_a_cobranca_ligada_nao_emite(casa_robo, tmp_path, monkeypatch):
    _apontado(casa_robo, 1)
    monkeypatch.setattr(LOTE, "cobranca_vai_com_o_aviso", lambda con: True)
    r = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path))
    assert r["situacao"] == "AVISO" and "cobrança" in r["relato"]
    assert _avisos(casa_robo) == []


def test_nao_emite_em_dia_sem_expediente(casa_robo, tmp_path):
    _apontado(casa_robo, 1)
    r = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path, agora=datetime(2026, 12, 5, 9, 0)))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"]
    assert _avisos(casa_robo) == []


def test_sem_apontado_e_ok(casa_robo, tmp_path):
    r = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path))
    assert r["situacao"] == "OK" and r["acoes"] == []


def test_o_papel_que_nao_monta_desfaz_a_emissao(casa_robo, tmp_path, monkeypatch):
    tid = _apontado(casa_robo, 1)

    def quebra(*a, **k):
        raise AV.AvisoError("sem o horário da casa")

    monkeypatch.setattr(AV, "montar_teor_do_aviso", quebra)
    r = PAA.emitir_os_avisos(_ctx(casa_robo, tmp_path))
    assert r["situacao"] == "AVISO" and "sem o horário da casa" in r["relato"]
    assert _avisos(casa_robo) == []
    with _db(casa_robo).connect() as con:
        passo = PP.ler(con, PP.chave_de_operacao(PAA.PASSO, tid, PAA.VERSAO))
    assert passo["situacao"] == PP.FALHOU


def test_o_processo_nasce_no_catalogo_com_o_teto(casa_robo):
    [semente] = [x for x in PROC.sementes_de_outros_modulos() if x["codigo"] == PAA.CODIGO]
    assert semente["alvo"] == "protesto_avisos_automacao:emitir_os_avisos"
    assert semente["parametros"] == {PP.PARAMETRO_DO_TETO: PAA.TETO_DE_FABRICA}
    assert semente["setor"] == "PROTESTO"
