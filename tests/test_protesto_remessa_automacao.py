"""A REMESSA DA CRA JÁ BAIXADA ENTRA SOZINHA — PR012, fase 2 (PR5), 02/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina só conta: nada entra;
      - ligada, recebe a cópia esquecida uma vez — aponta, gera confirmação e
        andamento, e se identifica como robô na auditoria; a rodada seguinte
        não tem o que receber;
      - não aponta em dia sem expediente, nem sem teto do dia escrito;
      - a falha no recebimento não deixa nada gravado, e o passo fica FALHOU;
      - a cópia que o leitor não abre não é «recebida» por ninguém;
      - o processo nasce no catálogo com o teto de fábrica.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import automacao_processos as PROC  # noqa: E402
import protesto_passos as PP  # noqa: E402
import protesto_remessa_automacao as PRAUTO  # noqa: E402
from bd_nativo import banco  # noqa: E402

#: Segunda, 30/11/2026, 13:40 — a remessa das 13:12 ainda não entrou.
AGORA = datetime(2026, 11, 30, 13, 40)
BAIXADA = datetime(2026, 11, 30, 13, 12)


@pytest.fixture
def casa(cg_casa):
    db = cg_casa["db"]
    db.set_settings({"livro_apontamento": "1", "folha_apontamento": "1"})
    # O robô responde pelo responsável das rotinas: sem ADMIN, a auditoria
    # acusa «sem mandante».
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    return cg_casa


def _copia(tmp_path, quando=BAIXADA, bruto=None):
    """A cópia que «Trazer e conferir» guarda antes de ler, com a hora do download."""
    import protesto_cra_imagens as PCIMG
    from test_protesto_cra_xml import _arquivo_xml
    bruto = _arquivo_xml() if bruto is None else bruto
    token = PCIMG.guardar_xml(tmp_path / "arquivos", bruto)
    arquivo = tmp_path / "arquivos" / "Protesto" / "RemessasCRA" / f"{token}.xml"
    os.utime(arquivo, (quando.timestamp(), quando.timestamp()))
    return token


def _ctx(db, tmp_path, *, pode_agir=True, agora=AGORA, teto=PRAUTO.TETO_DE_FABRICA):
    parametros = {} if teto is None else {PP.PARAMETRO_DO_TETO: teto}
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PRAUTO.CODIGO, "parametros": parametros,
                                   "pode_agir": pode_agir})


def _remessas(db) -> int:
    with db.connect() as con:
        return int(banco(con).valor("SELECT COUNT(*) FROM pt_remessas") or 0)


def test_desligada_so_conta(casa, tmp_path):
    db = casa["db"]
    _copia(tmp_path)
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO"
    assert "NÃO RECEBIDA" in r["relato"] and "só conta" in r["relato"]
    assert r["acoes"] == [] and _remessas(db) == 0
    assert "token" not in str(r["achados"])


def test_ligada_recebe_a_copia_uma_vez(casa, tmp_path):
    db = casa["db"]
    token = _copia(tmp_path)
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path))
    [acao] = r["acoes"]
    assert acao["copia"] == token[:12] and acao["titulos"] == 1 and acao["apontados"] == 1
    assert _remessas(db) == 1
    with db.connect() as con:
        bd = banco(con)
        rem = bd.um("SELECT recebida_por, confirmacao_id FROM pt_remessas")
        assert rem["recebida_por"] == PRAUTO.QUEM_RECEBE and rem["confirmacao_id"]
        assert bd.valor("SELECT situacao FROM pt_titulos") == "APONTADO"
        passo = PP.ler(con, PP.chave_de_operacao(PRAUTO.PASSO, None, token))
        assert passo["situacao"] == PP.FEITO and passo["referencia"]
        audit = bd.um("SELECT agente, a_mando_de FROM audit_logs "
                      "WHERE action='PROTESTO_REMESSA'")
        assert audit["agente"] == PRAUTO.AGENTE and audit["a_mando_de"]
        assert bd.valor("SELECT COUNT(*) FROM audit_logs WHERE action='PROTESTO_ANDAMENTO'") == 1
    # O envio automático à CRA está desligado na casa de teste: confirmação e
    # andamento ficam pendentes, e a rodada diz isso.
    assert r["situacao"] == "AVISO" and "não foram entregues" in r["relato"]
    de_novo = PRAUTO.receber_as_copias(_ctx(db, tmp_path, agora=AGORA.replace(minute=55)))
    assert de_novo["situacao"] == "OK" and de_novo["acoes"] == [] and _remessas(db) == 1


def test_nao_aponta_em_dia_sem_expediente(casa, tmp_path):
    db = casa["db"]
    _copia(tmp_path, quando=datetime(2026, 11, 14, 9, 0))
    sabado = datetime(2026, 11, 14, 10, 0)
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path, agora=sabado))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"]
    assert _remessas(db) == 0


def test_sem_teto_escrito_nao_recebe(casa, tmp_path):
    db = casa["db"]
    _copia(tmp_path)
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path, teto=None))
    assert r["situacao"] == "AVISO" and "teto do dia" in r["relato"]
    assert _remessas(db) == 0


def test_a_falha_nao_deixa_nada_e_o_passo_fica_falhou(casa, tmp_path, monkeypatch):
    import protesto_remessa as PRM
    db = casa["db"]
    token = _copia(tmp_path)
    original = PRM._receber_visto

    def quebra_depois_de_gravar(*a, **k):
        original(*a, **k)
        raise PRM.RemessaError("o disco encheu")

    monkeypatch.setattr(PRM, "_receber_visto", quebra_depois_de_gravar)
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "o disco encheu" in r["relato"]
    assert _remessas(db) == 0
    with db.connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM pt_titulos") == 0
        passo = PP.ler(con, PP.chave_de_operacao(PRAUTO.PASSO, None, token))
    assert passo["situacao"] == PP.FALHOU and passo["tentativas"] == 1
    # A falha certa volta na rodada seguinte.
    monkeypatch.setattr(PRM, "_receber_visto", original)
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path, agora=AGORA.replace(minute=55)))
    assert len(r["acoes"]) == 1 and _remessas(db) == 1


def test_copia_ilegivel_nao_e_recebida(casa, tmp_path):
    db = casa["db"]
    _copia(tmp_path, bruto=b"<?xml version='1.0'?><remessa><quebrada>")
    r = PRAUTO.receber_as_copias(_ctx(db, tmp_path))
    assert r["situacao"] == "AVISO" and "não recebe sozinha" in r["relato"]
    assert r["acoes"] == [] and _remessas(db) == 0


def test_sem_nada_baixado_e_ok(casa, tmp_path):
    r = PRAUTO.receber_as_copias(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == "OK" and r["acoes"] == []


def test_o_processo_nasce_no_catalogo_com_o_teto(casa):
    [semente] = [s for s in PROC.sementes_de_outros_modulos() if s["codigo"] == PRAUTO.CODIGO]
    assert semente["alvo"] == "protesto_remessa_automacao:receber_as_copias"
    assert semente["parametros"] == {PP.PARAMETRO_DO_TETO: PRAUTO.TETO_DE_FABRICA}
    assert semente["setor"] == "PROTESTO"
