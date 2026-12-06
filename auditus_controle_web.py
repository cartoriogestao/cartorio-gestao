"""A tela do controle do Auditus — Administrativo → Auditus (COGEX).

O que já se lançou no Auditus, o que falta e a prova de cada lançamento. A tela
NÃO entra no Auditus: registra o que a pessoa lançou lá (com o mesmo PDF) ou lê
a lista que ela copiou de lá. Ver `auditus_controle`.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from flask import abort, flash, redirect, render_template, request, send_file, url_for

import auditus_controle as AU
from bd_nativo import banco

#: Ver é de quem cuida da casa; gravar, do titular e do gerente.
QUEM_VE = ("ADMIN", "MANAGER", "AUDITOR")
QUEM_GRAVA = ("ADMIN", "MANAGER")


def registrar_rotas(app, db, login_required, roles_required, audit):
    usuario_id = app.extensions["usuario_id"]
    archive_root = app.extensions["archive_root"]
    current_user = app.extensions["current_user"]

    def _desde() -> str:
        valor = str(db.get_setting("auditus_controle_desde", "") or "").strip()
        return valor if len(valor) >= 4 and valor[:4].isdigit() else AU.DESDE_PADRAO

    def _pode_gravar() -> bool:
        quem = current_user()
        return bool(quem) and str(quem["role"]) in QUEM_GRAVA

    def _voltar(codigo: str | None = None):
        alvo = url_for("auditus_controle")
        # A âncora sai da lista das obrigações, nunca do que veio na requisição (CodeQL).
        ancora = next((ob["codigo"].lower() for ob in AU.POR_CODIGO.values() if ob["codigo"] == codigo), "")
        return redirect(f"{alvo}#{ancora}" if ancora else alvo)

    @app.route("/administrativo/auditus")
    @login_required
    @roles_required(*QUEM_VE)
    def auditus_controle():
        hoje = date.fromisoformat(str(db.now())[:10])
        with db.connect() as con:
            itens = AU.painel(con, hoje, _desde())
        return render_template("auditus_controle.html", itens=itens, desde=_desde(),
                               hoje=hoje.isoformat(), situacoes=AU.SITUACOES,
                               status_do_auditus=AU.STATUS_DO_AUDITUS,
                               pode_gravar=_pode_gravar())

    @app.route("/administrativo/auditus/lancamento", methods=["POST"])
    @login_required
    @roles_required(*QUEM_GRAVA)
    def auditus_lancamento():
        codigo = (request.form.get("obrigacao") or "").strip()
        competencia = (request.form.get("competencia") or "").strip()
        enviado = request.files.get("arquivo")
        arquivo = (enviado.filename, enviado.read()) if enviado and enviado.filename else None
        try:
            with db.transaction() as con:
                    novo = AU.registrar(
                    con, codigo, competencia, agora=db.now(), usuario_id=usuario_id(),
                    situacao=(request.form.get("situacao") or AU.ENVIADO).strip(),
                    status_auditus=(request.form.get("status_auditus") or "").strip() or None,
                    cadastrado_no_auditus_em=(request.form.get("cadastrado_em") or "").strip() or None,
                    observacao=request.form.get("observacao"),
                    arquivo=arquivo, pasta=archive_root() / "auditus")
        except AU.AuditusError as erro:
            flash(f"{erro} Nada foi gravado.", "danger")
            return _voltar(codigo or None)
        audit("AUDITUS_LANCAMENTO_REGISTRADO", "au_envios", novo,
              {"obrigacao": codigo, "competencia": competencia,
               "com_arquivo": bool(arquivo)})
        flash("Lançamento registrado.", "ok")
        return _voltar(codigo)

    @app.route("/administrativo/auditus/conferencia", methods=["POST"])
    @login_required
    @roles_required(*QUEM_GRAVA)
    def auditus_conferencia():
        codigo = (request.form.get("obrigacao") or "").strip()
        try:
            with db.transaction() as con:
                    lidas = AU.conferir(con, codigo, request.form.get("texto") or "",
                                    agora=db.now(), usuario_id=usuario_id())
        except AU.AuditusError as erro:
            flash(f"{erro} Nada foi gravado.", "danger")
            return _voltar(codigo or None)
        audit("AUDITUS_CONFERENCIA", "au_envios", None,
              {"obrigacao": codigo, "competencias": [r["competencia"] for r in lidas]})
        flash(f"Conferência gravada: {len(lidas)} competência(s) lidas da lista do Auditus.", "ok")
        return _voltar(codigo)

    @app.route("/administrativo/auditus/<int:envio_id>/arquivo")
    @login_required
    @roles_required(*QUEM_VE)
    def auditus_arquivo(envio_id: int):
        with db.connect() as con:
            r = banco(con).um("SELECT arquivo_nome, arquivo_caminho FROM au_envios WHERE id=%s",
                              (envio_id,))
        if not r or not r["arquivo_caminho"]:
            abort(404)
        caminho = Path(r["arquivo_caminho"]).resolve()
        raiz = (archive_root() / "auditus").resolve()
        if raiz not in caminho.parents or not caminho.is_file():
            abort(404)
        return send_file(caminho, mimetype="application/pdf", as_attachment=False,
                         download_name=r["arquivo_nome"] or caminho.name)
