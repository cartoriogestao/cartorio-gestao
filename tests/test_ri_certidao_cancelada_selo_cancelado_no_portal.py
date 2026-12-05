"""A CERTIDÃO DO RI JÁ CANCELADA CUJO SELO SAIU NO TRIBUNAL — 04/12/2026.

    No fechamento de novembro, três certidões do RI tinham sido canceladas pela
    própria emissão («Selo não emitido: …»), mas o selo tinha saído no Tribunal
    e seguia vivo no razão. O titular cancelou os três no Portal do Selo, e o
    sistema não tinha onde registrar: a rota de cancelar recusa a certidão já
    cancelada. O Livro Diário conta a receita pelos selos vivos, e contava a
    das três.

O QUE ESTES TESTES PROVAM
    1. com a declaração e o motivo, o selo da certidão cancelada sai das contas
       (o razão e o Livro Diário), e o motivo do cancelamento da certidão fica;
    2. certidão viva não passa por aqui (o caminho dela é «cancelar»);
    3. sem a declaração, ou com motivo curto, nada muda;
    4. sem selo vivo, não grava declaração;
    5. a tela oferece o formulário para a cancelada sem declaração, e não o
       oferece depois de registrada.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_relato_81_cancelar_certidao_do_ri import (  # noqa: E402
    _abrir, _con, _emitir, _linha, _token)

import livro_diario as LD  # noqa: E402

SELO_DO_TJ = "CERINT000000TESTEPORTALCANC1"
MOTIVO_DA_EMISSAO = "Selo não emitido: O selo não foi pedido — o ato está aguardando cobertura."


def _certidao_cancelada_com_selo_vivo(casa) -> dict:
    """A certidão que a emissão cancelou, com o selo vivo no razão."""
    mid = _abrir(casa)
    certidao = _emitir(casa, mid)
    con = _con(casa)
    with con:
        con.execute(
            """UPDATE ri_certidoes SET cancelada=1, motivo_cancelamento=?,
                   cancelada_em='2026-11-13T09:55:44', cancelada_por='Fulana'
                WHERE id=?""", (MOTIVO_DA_EMISSAO, certidao["id"]))
        con.execute(
            """INSERT INTO sd_selos (numero, texto, atribuicao, referencia, tabela,
                   ato_id, ambiente, obtido_em, usado_em)
               VALUES (?, ?, 'RI', 'certidão de teste', 'ri_certidoes', ?,
                       'PRODUCAO', '2026-11-13T09:55:40', '2026-11-13T09:55:45')""",
            (SELO_DO_TJ, "Emolumentos: R$ 90,96", certidao["id"]))
    con.close()
    return _linha(casa, certidao["id"])


def _selo(casa) -> dict:
    con = _con(casa)
    linha = con.execute("SELECT * FROM sd_selos WHERE numero=?", (SELO_DO_TJ,)).fetchone()
    con.close()
    return dict(linha)


def _registrar(casa, certidao_id, *, motivo="Selo cancelado no Portal do Selo em 04/12/2026.",
               declaracao=True):
    mid = _linha(casa, certidao_id)["matricula_id"]
    tela = casa["c"].get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    dados = {"csrf_token": _token(tela), "motivo": motivo, "voltar": "ficha"}
    if declaracao:
        dados["selo_cancelado_tjma"] = "1"
    return casa["c"].post(
        f"/registro-imoveis/certidoes/{certidao_id}/selo-cancelado-no-portal",
        data=dados, follow_redirects=True)


def _no_livro(casa) -> bool:
    con = _con(casa)
    try:
        return any(r["selo"] == SELO_DO_TJ for r in LD.receitas_do_mes(con, "2026-11"))
    finally:
        con.close()


def test_registra_o_selo_cancelado_e_ele_sai_do_livro(cg_casa_logada):
    casa = cg_casa_logada
    certidao = _certidao_cancelada_com_selo_vivo(casa)
    assert _no_livro(casa), "o selo vivo da certidão cancelada devia contar no livro"

    r = _registrar(casa, certidao["id"])
    assert r.status_code == 200, r.status_code
    assert "registrado(s) como cancelado(s)" in r.get_data(as_text=True)

    selo = _selo(casa)
    assert selo["cancelado_em"], "o razão não marcou o selo como cancelado"
    assert "Portal do Selo" in (selo["motivo_cancelamento"] or "")
    assert not _no_livro(casa), "o Livro Diário continua contando o selo cancelado"

    depois = _linha(casa, certidao["id"])
    assert depois["declaracao_selo_tjma_em"], "a declaração não ficou na certidão"
    assert depois["motivo_cancelamento"] == MOTIVO_DA_EMISSAO, (
        "o motivo do cancelamento da certidão foi reescrito")
    assert depois["cancelada_em"] == certidao["cancelada_em"]
    assert depois["cancelada_por"] == certidao["cancelada_por"]


def test_certidao_viva_nao_passa_por_aqui(cg_casa_logada):
    casa = cg_casa_logada
    mid = _abrir(casa)
    certidao = _emitir(casa, mid)
    r = _registrar(casa, certidao["id"])
    assert "não está cancelada" in r.get_data(as_text=True)
    depois = _linha(casa, certidao["id"])
    assert not depois["cancelada"]
    assert not depois["declaracao_selo_tjma_em"]


def test_sem_declaracao_ou_com_motivo_curto_nada_muda(cg_casa_logada):
    casa = cg_casa_logada
    certidao = _certidao_cancelada_com_selo_vivo(casa)

    _registrar(casa, certidao["id"], declaracao=False)
    assert not _selo(casa)["cancelado_em"], "cancelou sem a declaração"

    _registrar(casa, certidao["id"], motivo="curto")
    assert not _selo(casa)["cancelado_em"], "cancelou com motivo curto"
    assert not _linha(casa, certidao["id"])["declaracao_selo_tjma_em"]


def test_sem_selo_vivo_nao_grava_declaracao(cg_casa_logada):
    casa = cg_casa_logada
    certidao = _certidao_cancelada_com_selo_vivo(casa)
    _registrar(casa, certidao["id"])
    primeira = _linha(casa, certidao["id"])["declaracao_selo_tjma_em"]

    # a segunda vez: o formulário sumiu, e o POST direto não regrava nada
    r = _registrar(casa, certidao["id"])
    assert "não tem selo vivo" in r.get_data(as_text=True)
    assert _linha(casa, certidao["id"])["declaracao_selo_tjma_em"] == primeira


def test_a_ficha_oferece_o_formulario_so_antes_de_registrar(cg_casa_logada):
    casa = cg_casa_logada
    certidao = _certidao_cancelada_com_selo_vivo(casa)
    mid = certidao["matricula_id"]
    acao = f"/registro-imoveis/certidoes/{certidao['id']}/selo-cancelado-no-portal"

    antes = casa["c"].get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    assert acao in antes, "a ficha não oferece o registro do selo cancelado"
    lista = casa["c"].get("/registro-imoveis/certidoes").get_data(as_text=True)
    assert acao in lista, "a lista de certidões não oferece o registro"

    _registrar(casa, certidao["id"])
    depois = casa["c"].get(f"/registro-imoveis/{mid}").get_data(as_text=True)
    assert acao not in depois, "o formulário continua depois de registrado"
    assert "Declaração registrada em" in depois
