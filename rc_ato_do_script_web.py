"""A tela de tirar da ficha o ato que o script da margem gravou por engano (T088).

As regras moram em `rc_ato_do_script`. Aqui ficam as três rotas, só do ADMIN:
    - `/rcpn/ato/<id>/tirar-do-script` (GET): o ato, o que impede e o que
      avisa, e o formulário com o motivo e o número do ato digitado; (POST)
      tira — a auditoria com a linha inteira vai na mesma transação;
    - `/rcpn/<assento>/atos-tirados-do-script` (GET): o que já se tirou deste
      assento, com o botão de devolver;
    - `/rcpn/atos-tirados-do-script/<auditoria>/desfazer` (POST): devolve o
      ato com o mesmo id.
A ficha mostra o link pelo `ato_do_script_tiravel` (a regra que se vê na
linha) e o total já tirado pelo `atos_tirados_do_script`.
"""
from __future__ import annotations

from flask import abort, flash, redirect, render_template, request, url_for

import rc_ato_do_script as RAS
from bd_nativo import ERROS_DO_BANCO, banco


def registrar_rotas(app, db, login_required, roles_required, audit,
                    fmt_date=str):
    """A ASSINATURA É A DA CASA — ver `ajuda_web.registrar_rotas`."""

    def _quem():
        return app.extensions["current_user"]()

    def _ficha(assento_id: int):
        return redirect(url_for("rcpn_assento", assento_id=assento_id) + "#averbacoes")

    def _tirados(assento_id: int) -> int:
        try:
            with db.connect() as con:
                return RAS.contar_tirados(con, int(assento_id))
        except ERROS_DO_BANCO:   # a ficha não cai por causa do link
            return 0

    app.jinja_env.globals["ato_do_script_tiravel"] = RAS.pode_oferecer
    app.jinja_env.globals["atos_tirados_do_script"] = _tirados

    @app.route("/rcpn/ato/<int:ato_id>/tirar-do-script", methods=["GET", "POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_ato_tirar_do_script(ato_id: int):
        """Mostra o ato do script antes (GET) e o tira, com motivo (POST)."""
        with db.connect() as con:
            conferido = RAS.conferir(con, ato_id)
        if conferido is None:
            abort(404)
        assento_id = conferido["ato"]["assento_id"]
        if request.method == "POST":
            try:
                with db.transaction() as con:
                    r = RAS.tirar(con, ato_id, motivo=request.form.get("motivo"),
                                  confirmacao=request.form.get("confirmacao"),
                                  quem=_quem(), agora=db.now(),
                                  ip=request.remote_addr)
            except RAS.AtoDoScriptError as erro:
                flash(str(erro), "danger")
                return redirect(url_for("rcpn_ato_tirar_do_script", ato_id=ato_id))
            for aviso in r["avisos"]:
                flash(f"Atenção: {aviso}.", "warning")
            flash(f"Ato {r['ato_id']} tirado da ficha. Motivo: {r['motivo']}. "
                  "Para devolvê-lo, veja «Atos tirados do script» nesta ficha.",
                  "success")
            return _ficha(assento_id)
        return render_template("rcpn_ato_tirar_do_script.html", c=conferido,
                               minimo=RAS.MINIMO_DE_LETRAS,
                               recusa_de_quem=RAS._recusa_de_quem(_quem()))

    @app.route("/rcpn/<int:assento_id>/atos-tirados-do-script")
    @login_required
    @roles_required("ADMIN")
    def rcpn_atos_tirados_do_script(assento_id: int):
        """Os atos do script tirados deste assento, com o botão de devolver."""
        with db.connect() as con:
            if not banco(con).um("SELECT id FROM rc_assentos WHERE id = %s",
                                 (int(assento_id),)):
                abort(404)
            tirados = RAS.tirados_do_assento(con, assento_id)
        return render_template("rcpn_atos_tirados_do_script.html",
                               assento_id=assento_id, tirados=tirados,
                               minimo=RAS.MINIMO_DE_LETRAS)

    @app.route("/rcpn/atos-tirados-do-script/<int:auditoria_id>/desfazer",
               methods=["POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_ato_do_script_desfazer(auditoria_id: int):
        """Devolve à ficha, com o mesmo id, o ato tirado."""
        volta = request.form.get("assento_id") or ""
        try:
            with db.transaction() as con:
                r = RAS.desfazer(con, auditoria_id, motivo=request.form.get("motivo"),
                                 quem=_quem(), agora=db.now(), ip=request.remote_addr)
        except RAS.AtoDoScriptError as erro:
            flash(str(erro), "danger")
            if volta.isdigit():
                return redirect(url_for("rcpn_atos_tirados_do_script",
                                        assento_id=int(volta)))
            return redirect(url_for("rcpn_assentos"))
        flash(f"Ato {r['ato_id']} devolvido à ficha. Motivo: {r['motivo']}", "success")
        return _ficha(r["assento_id"])
