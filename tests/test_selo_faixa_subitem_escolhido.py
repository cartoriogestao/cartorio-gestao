"""O selo da faixa com várias faixas no protocolo usa a que o ato escolheu (T085, 15/12/2026).

Desde o T082 o selo do RI vai ao TJ pelo item da faixa (16.9), e não pelo
subitem que o caixa cobra (16.9.30). No R-07 o protocolo tinha três faixas do
16.9 pagas (16.9.30, 16.9.29 e 16.9.26): a trava procurava pelo 16.9, achava
três subitens diferentes e, de propósito, não escolhia nenhum. O ato era
suspenso com «O protocolo ... não tem item 16.9 com unidade sobrando».

O QUE ESTES TESTES PROTEGEM
    - o ato do RI que escolheu o 16.9.30 é coberto pelo item 16.9.30 do
      protocolo em atendimento, e o envelope continua indo ao TJ como 16.9;
    - na fila de vários selos, a faixa vem da referência de cada selo;
    - sem faixa escolhida, várias faixas continuam sem cobertura (não adivinha);
    - com uma faixa só no protocolo, tudo segue como antes;
    - o selo que falha no aparelho devolve a unidade ao item;
    - o 16.45 do RI segue a mesma régua, e o Protesto (17.1) não muda.

Dados fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import ato_selado as AS                         # noqa: E402
import caixa_protocolo as CXP                   # noqa: E402
from bd_nativo import banco as _banco           # noqa: E402
from test_selo_e_caixa import (                 # noqa: E402,F401
    AGORA, CNS, ESCREVENTE, _Db, _casa, _fechar_as_conexoes, _item, _protocolo,
    aparelho)

CAMINHO_RI = "/selo/imovel/ato-com-valor"


def _envelope(codigo="16.9"):
    """O que o envelope do RI leva do item: o código do TJ, já reduzido."""
    return {"codigoTipoAto": codigo,
            "selo": {"escrevente": ESCREVENTE, "protocolo": "1"}}


def _ato_do_ri(con, ato_id, codigo_tj):
    """O ato lavrado do RI, com o `codigo_tj` que a tela gravou."""
    bd = _banco(con)
    bd.escrever("""CREATE TABLE IF NOT EXISTS ri_atos (
        id INTEGER PRIMARY KEY, codigo_tj TEXT, selo_texto TEXT)""")
    bd.escrever("INSERT INTO ri_atos (id, codigo_tj) VALUES (%s, %s)",
                (ato_id, codigo_tj))
    con.commit()


def _selar_ri(con, *, ato_id, codigo="16.9", referencia=None):
    return AS.selar_o_ato_lavrado(
        _Db(con), "/tmp", tabela="ri_atos", ato_id=ato_id, tipo="R",
        atribuicao="IMOVEL", agora=AGORA, cns=CNS, usuario=ESCREVENTE,
        dados=_envelope(codigo), caminho=CAMINHO_RI, referencia=referencia)


def _usadas(con, item_id) -> int:
    return int(_banco(con).valor(
        "SELECT coalesce(quantidade_usada, 0) FROM cx_protocolo_atos WHERE id = %s",
        (item_id,)) or 0)


def _tres_faixas(con) -> dict:
    """O protocolo do caso: três faixas do 16.9 pagas, e outro item qualquer."""
    p = _protocolo(con, atribuicao="RI")
    p["30"] = _item(con, p["protocolo_id"], codigo="16.9.30", valor="100,00", quitado=1)
    p["29"] = _item(con, p["protocolo_id"], codigo="16.9.29", valor="90,00", quitado=1)
    p["26"] = _item(con, p["protocolo_id"], codigo="16.9.26", valor="80,00", quitado=1)
    p["39"] = _item(con, p["protocolo_id"], codigo="16.39", valor="5,00", quitado=1,
                    quantidade=10)
    CXP.atender(con, usuario=ESCREVENTE, protocolo=p["numero"], agora=AGORA)
    con.commit()
    return p


def test_o_ato_que_escolheu_o_16_9_30_e_coberto_por_ele(aparelho):
    con = _casa()
    p = _tres_faixas(con)
    _ato_do_ri(con, 1, "16.9.30")
    r = _selar_ri(con, ato_id=1)
    assert r["selado"] is True, r.get("motivo")
    assert len(aparelho) == 1
    # o TJ continua recebendo o item, e não o subitem
    assert AS.codigo_do_envelope(aparelho[0]["dados"]) == "16.9"
    assert _usadas(con, p["30"]) == 1
    assert (_usadas(con, p["29"]), _usadas(con, p["26"]), _usadas(con, p["39"])) == (0, 0, 0)
    item = _banco(con).valor(
        "SELECT item_id FROM cx_selo_coberturas WHERE tabela='ri_atos' AND ato_id=1")
    assert int(item) == p["30"]


def test_na_fila_de_varios_selos_a_faixa_vem_da_referencia(aparelho):
    con = _casa()
    p = _tres_faixas(con)
    # o ato grava o primeiro código da fila; o segundo selo diz o seu
    _ato_do_ri(con, 1, "16.9.30")
    r = _selar_ri(con, ato_id=1, referencia="ri_atos:1:16.9.26:1")
    assert r["selado"] is True, r.get("motivo")
    assert _usadas(con, p["26"]) == 1
    assert (_usadas(con, p["30"]), _usadas(con, p["29"])) == (0, 0)


def test_sem_faixa_escolhida_varias_faixas_continuam_sem_cobertura(aparelho):
    con = _casa()
    p = _tres_faixas(con)
    _ato_do_ri(con, 1, "16.9")
    r = _selar_ri(con, ato_id=1)
    assert r["selado"] is False and aparelho == []
    assert "não tem item 16.9" in r["motivo"]
    assert sum(_usadas(con, p[k]) for k in ("30", "29", "26", "39")) == 0


def test_faixa_que_o_protocolo_nao_tem_nao_e_coberta(aparelho):
    con = _casa()
    _tres_faixas(con)
    _ato_do_ri(con, 1, "16.9.12")
    r = _selar_ri(con, ato_id=1)
    assert r["selado"] is False and aparelho == []


def test_uma_faixa_so_no_protocolo_segue_como_antes(aparelho):
    con = _casa()
    p = _protocolo(con, atribuicao="RI")
    so = _item(con, p["protocolo_id"], codigo="16.9.29", valor="90,00", quitado=1)
    CXP.atender(con, usuario=ESCREVENTE, protocolo=p["numero"], agora=AGORA)
    con.commit()
    _ato_do_ri(con, 1, None)
    r = _selar_ri(con, ato_id=1)
    assert r["selado"] is True, r.get("motivo")
    assert _usadas(con, so) == 1


def test_o_selo_que_falha_devolve_a_unidade_ao_item(aparelho, monkeypatch):
    """O ato suspenso volta a ser minuta; a unidade que a trava gastou tem de
    voltar junto, senão o cliente pagou o 16.9.30 e o protocolo não o oferece
    mais."""
    import selador_cliente as CL
    falhar = {"agora": True}
    do_aparelho = CL.selar

    def talvez_recuse(*a, **k):
        if falhar["agora"]:
            raise RuntimeError("recusa de exemplo do aparelho")
        return do_aparelho(*a, **k)

    monkeypatch.setattr(CL, "selar", talvez_recuse)
    con = _casa()
    p = _tres_faixas(con)
    _ato_do_ri(con, 1, "16.9.30")
    r = _selar_ri(con, ato_id=1)
    assert r["selado"] is False and aparelho == []
    assert _usadas(con, p["30"]) == 0
    # e o ato relavrado (outro id) acha a mesma unidade
    falhar["agora"] = False
    _ato_do_ri(con, 2, "16.9.30")
    assert _selar_ri(con, ato_id=2)["selado"] is True
    assert _usadas(con, p["30"]) == 1


def test_o_16_45_do_ri_segue_a_mesma_regua(aparelho):
    con = _casa()
    p = _protocolo(con, atribuicao="RI")
    a = _item(con, p["protocolo_id"], codigo="16.45.22", valor="100,00", quitado=1)
    b = _item(con, p["protocolo_id"], codigo="16.45.20", valor="90,00", quitado=1)
    CXP.atender(con, usuario=ESCREVENTE, protocolo=p["numero"], agora=AGORA)
    con.commit()
    _ato_do_ri(con, 1, "16.45.22")
    r = _selar_ri(con, ato_id=1, codigo="16.45")
    assert r["selado"] is True, r.get("motivo")
    assert (_usadas(con, a), _usadas(con, b)) == (1, 0)


def test_o_subitem_do_ato_so_vale_no_ri():
    con = _casa()
    _ato_do_ri(con, 1, "16.9.30")
    bd = _banco(con)
    assert AS.subitem_escolhido_do_ato(bd, tabela="ri_atos", ato_id=1,
                                       codigo="16.9") == "16.9.30"
    assert AS.subitem_escolhido_do_ato(bd, tabela="ri_atos", ato_id=1,
                                       codigo="16.45") is None
    assert AS.subitem_escolhido_do_ato(bd, tabela="ri_atos", ato_id=1,
                                       codigo="16.9.30") is None
    assert AS.subitem_escolhido_do_ato(bd, tabela="pt_atos", ato_id=1,
                                       codigo="17.1",
                                       referencia="pt_atos:1:17.1.5:1") is None
    assert AS.subitem_escolhido_do_ato(bd, tabela="ri_atos", ato_id=1, codigo="16.9",
                                       referencia="ri_atos:1:16.9.26:1") == "16.9.26"
    assert AS.subitem_escolhido_do_ato(bd, tabela="ri_atos", ato_id=1, codigo="16.9",
                                       referencia="ri_atos:1:16.39:1") is None


def test_o_protesto_com_duas_faixas_continua_sem_cobertura(aparelho):
    """O 17.1 do Protesto não ganha o subitem: a régua dele é outra
    (`protesto_selo_previo.codigo_para_o_selo`)."""
    con = _casa()
    p = _protocolo(con)
    _item(con, p["protocolo_id"], codigo="17.1.5", quitado=1)
    _item(con, p["protocolo_id"], codigo="17.1.7", quitado=1)
    CXP.atender(con, usuario=ESCREVENTE, protocolo=p["numero"], agora=AGORA)
    con.commit()
    r = AS.selar_o_ato_lavrado(
        _Db(con), "/tmp", tabela="pt_atos", ato_id=1, tipo="APONTAMENTO",
        atribuicao="PROTESTO", agora=AGORA, cns=CNS, usuario=ESCREVENTE,
        dados={"ato": {"codigo": "17.1"}, "selo": {"escrevente": ESCREVENTE}},
        caminho="/selo/protesto/titulo", referencia="pt_atos:1:17.1.5:1")
    assert r["selado"] is False and aparelho == []
