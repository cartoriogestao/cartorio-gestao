"""O lote de emissão dos avisos e a desistência pendente (T040, 02/12/2026).

A REGRA DA CASA É A DO #604: o título impedido APARECE no lote, sem caixa de
marcar, com o motivo e a ficha à vista — como o sustado e o pago na CENPROT.
As outras filas do «a intimar» escondem o título com desistência pendente; o
lote não, para ninguém procurar o título que sumiu.

    - DP da CRA pendente: a frase do pedido da CRA (o teste do #604 guarda).
    - Pedido registrado na ficha: a sua frase, que diz por onde chegou.
    - AD: não é desistência («Só o DP trava»), não impede.
    - O POST forjado não emite: o lote recusa, e o domínio recusa de novo.

Dados fictícios.
"""
from __future__ import annotations

import pytest

import protesto as PT
import protesto_aviso as AV
import protesto_desistencia_recebida as DSR
import protesto_emissao_lote as LOTE
from bd_nativo import banco
from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_emissao_lote import (TELA, _auditoria, _avisos, _caixa,  # noqa: F401
                                        _db, _emitir, _pedido_da_cra, _preso,
                                        _tela, _titulo, casa)


def _da_ficha(s, tid: int, canal: str = "EMAIL") -> str:
    """Registra o pedido na ficha e devolve o dia, como a frase o escreve."""
    db = _db(s)
    agora = db.now()
    with db.transaction() as con:
        DSR.registrar(con, tid, recebido_em=agora[:10],
                      quem_pediu="LOJA EXEMPLO LTDA", canal=canal,
                      agora=agora, usuario="escrevente.teste")
    dia = agora[:10]
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}"


@pytest.mark.parametrize("canal, como", [
    ("EMAIL", "por e-mail"),
    ("BALCAO", "no balcão"),
])
def test_o_pedido_da_ficha_aparece_impedido_e_diz_de_onde_veio(casa, canal, como):
    tid = _titulo(casa, 1)
    dia = _da_ficha(casa, tid, canal)
    _preso(casa, tid, f"pedido de desistência registrado na ficha: "
                      f"recebido {como} em {dia}")


def test_a_tela_dos_avisos_continua_escondendo_e_o_lote_mostra(casa):
    tid = _titulo(casa, 1)
    _da_ficha(casa, tid)
    hoje = _db(casa).now()[:10]
    with _db(casa).connect() as con:
        bd = banco(con)
        assert tid not in [t["titulo_id"] for t in AV.apontados_sem_aviso(bd, hoje)]
        no_lote = {t["titulo_id"]: t for t in LOTE.a_emitir(bd, hoje)}
        assert no_lote[tid]["impedimentos"]


def test_o_dp_e_o_pedido_da_ficha_juntos_dao_as_duas_frases(casa):
    tid = _titulo(casa, 1)
    _pedido_da_cra(casa, tid, "DP", "PENDENTE")
    dia = _da_ficha(casa, tid)
    html = _tela(casa)
    assert _caixa(html, tid) is None
    assert "pedido da CRA em aberto: desistência" in html
    assert f"registrado na ficha: recebido por e-mail em {dia}" in html


@pytest.mark.parametrize("pedido", ["DP", "FICHA"])
def test_o_post_forjado_esbarra_no_dominio_mesmo_sem_o_impedimento_do_lote(
        casa, monkeypatch, pedido):
    tid = _titulo(casa, 1)
    if pedido == "DP":
        _pedido_da_cra(casa, tid, "DP", "PENDENTE")
    else:
        _da_ficha(casa, tid)
    # o lote "esquece" o impedimento: quem segura é a régua do domínio
    monkeypatch.setattr(LOTE, "impedimentos", lambda *a, **k: [])
    html = _emitir(casa, tid)
    assert "NÃO emitido" in html and "aviso(s) emitido" not in html
    assert PT.FRASE_NAO_SE_INTIMA in html
    assert _avisos(casa, tid) == []
    assert _auditoria(casa, "PROTESTO_AVISO") == {}


@pytest.mark.parametrize("estado", ["PENDENTE", "AGUARDANDO_DEVEDOR"])
def test_a_ad_nao_impede_o_lote(casa, estado):
    tid = _titulo(casa, 1)
    _pedido_da_cra(casa, tid, "AD", estado)
    html = _tela(casa)
    assert "checked" in _caixa(html, tid)
    assert "autorização de desistência" not in html
    assert "1 aviso(s) emitido(s)" in _emitir(casa, tid)


def test_a_regua_se_le_uma_vez_por_tela(casa, monkeypatch):
    def contar() -> int:
        chamadas = []
        original = PT.desistencias_pendentes

        def espia(con, titulo_ids=None):
            chamadas.append(titulo_ids)
            return original(con, titulo_ids)
        monkeypatch.setattr(PT, "desistencias_pendentes", espia)
        assert casa["c"].get(TELA).status_code == 200
        monkeypatch.setattr(PT, "desistencias_pendentes", original)
        return len(chamadas)

    a = _titulo(casa, 1)
    _da_ficha(casa, a)
    uma = contar()
    for n in (2, 3, 4):
        _da_ficha(casa, _titulo(casa, n))
    assert contar() == uma
