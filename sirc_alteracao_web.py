"""A tela da alteração do SIRC sem ato. Monta e mostra: não envia, não grava e
não gera arquivo. O domínio mora em `sirc_alteracao`."""
from __future__ import annotations

from datetime import date

from flask import flash, redirect, render_template, request, url_for

import sirc_alteracao as ALT


def _grupo(caminho: str) -> str:
    partes = caminho.split("/")
    return " › ".join(partes[:-1]) or "O registro"


def registrar_rotas(app, db, login_required, roles_required, audit,
                    fmt_date=str):
    """A ASSINATURA É A DA CASA — ver `ajuda_web.registrar_rotas`."""

    @app.route("/rcpn/<int:assento_id>/sirc-alteracao", methods=["GET", "POST"])
    @login_required
    @roles_required("ADMIN", "MANAGER")
    def rcpn_sirc_alteracao(assento_id: int):
        """O XML da alteração deste assento, ou o que falta. Só LÊ."""
        pediu = request.method == "POST"
        la = {k[3:]: v for k, v in request.form.items() if k.startswith("la:")}
        informados = {k[5:]: v for k, v in request.form.items()
                      if k.startswith("info:")}
        outra = (request.form.get("outra") or "").strip()
        retrato = None
        if pediu and request.form.get("conferi"):
            retrato = {**la, **({"outra coisa na SIRC": outra} if outra else {})}
        try:
            with db.connect() as con:
                r = ALT.montar(
                    con, assento_id, retrato=retrato,
                    conferido_em=date.today().isoformat(),
                    matricula_na_sirc=request.form.get("matricula"),
                    informados=informados)
        except ALT.AlteracaoError as erro:
            flash(str(erro), "danger")
            return redirect(url_for("rcpn_sirc"))
        especie = r["assento"]["especie"]
        grupos: dict[str, list[dict]] = {}
        if especie in ALT.ESPECIES:
            for c in ALT.caminhos_da_tela(especie):
                grupos.setdefault(_grupo(c), []).append({
                    "caminho": c, "nome": c.split("/")[-1],
                    "casa": r["valores"].get(c, ""),
                    "perda": r["perdas"].get(c, ""), "la": la.get(c, ""),
                    "info": informados.get(c, "")})
            grupos["Blocos que este XML não leva"] = [
                {"caminho": b, "nome": b, "casa": "", "perda": "",
                 "la": la.get(b, ""), "info": None}
                for b in ALT.blocos_que_nao_leva(especie)]
        return render_template("rcpn_sirc_alteracao.html", r=r, grupos=grupos,
                               pediu=pediu, outra=outra,
                               matricula=request.form.get("matricula") or "",
                               assento=r["assento"])
