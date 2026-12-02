"""A tela do «a receber pela CRA» — a lista e a baixa (T041, 02/12/2026).

O domínio mora em `protesto_a_receber_cra`; aqui só o pedido, a resposta, o
papel de quem pede e o rastro em `audit_logs`, FORA da transação, como no
resto da casa.

QUEM FAZ O QUÊ
    - Ver a lista: o balcão e a auditoria (ADMIN, MANAGER, USER, AUDITOR).
    - Registrar que o dinheiro chegou (a baixa): o oficial e o gerente
      (`PAR.QUEM_DA_BAIXA`), que conferem o caixa.
"""
from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for

import protesto_a_receber_cra as PAR

QUEM_VE = ("ADMIN", "MANAGER", "USER", "AUDITOR")


def registrar_rotas(app, db, login_required, roles_required, audit):
    """Pendura a lista e a baixa do recebível da CRA no app já construído."""

    usuario_nome = app.extensions["usuario_nome"]
    usuario_papel = app.extensions["usuario_papel"]

    def agora() -> str:
        return db.now()

    def hoje() -> str:
        return agora()[:10]

    def _campo(nome: str) -> str:
        return (request.form.get(nome) or "").strip()

    @app.route("/protesto/a-receber-cra")
    @login_required
    @roles_required(*QUEM_VE)
    def protesto_cra_a_receber():
        """O que a CRA deve à casa pelas desistências do banco. Só LÊ."""
        with db.connect() as con:
            dados = PAR.recebiveis(con, hoje=hoje())
        return render_template(
            "protesto_a_receber_cra.html", dados=dados, hoje=hoje(),
            dias_do_aviso=PAR.DIAS_PARA_O_AVISO,
            formas_da_baixa=PAR.FORMAS_DA_BAIXA,
            pode_dar_baixa=usuario_papel() in PAR.QUEM_DA_BAIXA)

    @app.route("/protesto/a-receber-cra/<int:ato_id>/baixa", methods=["POST"])
    @login_required
    @roles_required(*PAR.QUEM_DA_BAIXA)
    def protesto_cra_a_receber_baixa(ato_id: int):
        """O dinheiro da CRA chegou: data, forma e comprovante. ESCREVE.

        Não lança no caixa — o lançamento do recebível já está lá, desde a
        desistência."""
        try:
            with db.transaction() as con:
                r = PAR.registrar_recebimento(
                    con, ato_id=ato_id, recebido_em=_campo("recebido_em"),
                    forma=_campo("forma"), comprovante=_campo("comprovante"),
                    valor=_campo("valor") or None,
                    observacao=_campo("observacao") or None,
                    hoje=hoje(), agora=agora(), usuario=usuario_nome())
        except PAR.AReceberError as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_cra_a_receber"))
        audit("PROTESTO_CRA_A_RECEBER_BAIXA", "pt_atos", ato_id, r)
        flash(f"Baixa registrada: o título {r['numero_titulo'] or r['titulo_id']} "
              f"recebido em {r['recebido_em']}.", "success")
        return redirect(url_for("protesto_cra_a_receber"))
