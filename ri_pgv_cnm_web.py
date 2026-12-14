"""A tela do PGV-CNM, no painel do RI/ONR (RI028, 14/12/2026).

O QUE ELA MOSTRA, PARA QUEM TEM ACESSO (ADMIN e MANAGER)
    Quantas matrículas do livro 2 faltam no PGV-CNM, o que ficou pendente (e
    por quê), a fila do envio contínuo, o último envio e as falhas.

O QUE SÓ O ADMIN FAZ, E SÓ POR CLIQUE
    Colar a credencial (`clientId` + `hash`, gravada fora do banco, como as
    das outras Centrais), testar a credencial (consulta), disparar a CARGA
    INICIAL, consultar o andamento dela, baixar o XML do portal, mandar a fila
    agora, devolver à fila o que falhou, conferir na ONR o que já estava lá.

    A carga inicial nunca sai sem este clique: o processo da central não a
    dispara. O envio contínuo é o processo `RI_PGV_CNM_ENVIO`, que nasce
    desligado e se liga na central de automação.
"""
from __future__ import annotations

from flask import Response, flash, redirect, render_template, request, url_for

import centrais_cred as CRED
import ri_pgv_cnm as PGV
import ri_pgv_cnm_envios as ENV

QUEM_VE = ("ADMIN", "MANAGER")
QUEM_AGE = ("ADMIN",)


def registrar_rotas(app, db, login_required, roles_required, audit, fmt_date=str):
    usuario_nome = app.extensions["usuario_nome"]

    with db.connect() as con:
        ENV.init_schema(con)

    def _cns() -> str:
        return str(db.get_setting("ri_cns", "") or "").strip()

    def _voltar():
        return redirect(url_for("ri_pgv_cnm"))

    def _cliente() -> PGV.Cliente:
        return PGV.Cliente(PGV.credencial_guardada())

    def _processo() -> dict | None:
        try:
            import automacao as AU
            with db.connect() as con:
                p = AU.por_codigo(con, ENV.CODIGO)
            return dict(p) if p else None
        except Exception:                                   # noqa: BLE001
            return None

    @app.route("/registro-imoveis/onr/pgv-cnm")
    @login_required
    @roles_required(*QUEM_VE)
    def ri_pgv_cnm():
        cns = _cns()
        with db.connect() as con:
            r = ENV.resumo(con, cns)
            historico = ENV.envios(con)
            fila = ENV.falhas_da_fila(con)
            recusados = ENV.itens_com_falha(con)
        return render_template(
            "ri_pgv_cnm.html", r=r, historico=historico, fila=fila, recusados=recusados,
            cns_ok=len("".join(c for c in cns if c.isdigit())) == 6,
            tem_credencial=PGV.tem_credencial(),
            client_id=CRED.usuario(CRED.PGVCNM, CRED.PRODUCAO),
            processo=_processo(), fmt_date=fmt_date,
            nome_modo=ENV.NOME_DO_MODO, nome_situacao=ENV.NOME_DA_SITUACAO_DO_ENVIO,
            nome_resultado=PGV.NOME_DO_RESULTADO, nome_evento=ENV.NOME_DO_EVENTO,
            nome_situacao_pgv=PGV.NOME_DA_SITUACAO, limite_do_numero=PGV.LIMITE_DO_NUMERO)

    @app.route("/registro-imoveis/onr/pgv-cnm/credencial", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_credencial():
        """Guarda ou retira o par. ESCREVE EM DISCO, fora do banco; a auditoria não leva o segredo."""
        acao = (request.form.get("acao") or "gravar").strip().lower()
        try:
            if acao == "apagar":
                tirou = CRED.apagar(CRED.PGVCNM, CRED.PRODUCAO)
                flash("Credencial do PGV-CNM retirada." if tirou else "Não havia credencial gravada.",
                      "success" if tirou else "warning")
            else:
                CRED.gravar(CRED.PGVCNM, ambiente=CRED.PRODUCAO,
                            usuario=request.form.get("client_id") or "",
                            senha=request.form.get("hash") or "")
                flash("Credencial do PGV-CNM guardada fora do banco. Use «Testar a credencial» "
                      "para conferir com a ONR.", "success")
        except CRED.CredencialError as erro:
            flash(str(erro), "danger")
        audit("CENTRAL_CREDENCIAL", "CENTRAIS", None, {"central": CRED.PGVCNM, "acao": acao})
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/testar", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_testar():
        """`apiValidaCNM` com o CNM da primeira matrícula válida. Só consulta: nada se registra."""
        try:
            with db.connect() as con:
                itens = PGV.montar_lote(con, _cns())["itens"]
            if not itens:
                raise PGV.PgvCnmError("Não há matrícula válida no livro 2 para montar um CNM de teste.")
            cnm = itens[0]["cnm"]
            valido = _cliente().validar(cnm)
        except PGV.PgvCnmError as erro:
            flash(str(erro), "danger")
        else:
            flash(f"A ONR respondeu à credencial: o CNM {cnm} é "
                  f"{'válido para este cartório' if valido else 'INVÁLIDO, segundo a ONR'}. Nada foi registrado.",
                  "success" if valido else "warning")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/carga", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_carga():
        """A CARGA INICIAL. Só por este clique, com a confirmação marcada."""
        if request.form.get("confirmo") != "1":
            flash("Marque a confirmação antes de mandar a carga inicial.", "warning")
            return _voltar()
        try:
            feito = ENV.carga_inicial(db, _cliente(), cns=_cns(), por=usuario_nome(), agora=db.now())
        except (ENV.EnvioError, PGV.PgvCnmError) as erro:
            flash(str(erro), "danger")
            audit("RI_PGV_CNM_CARGA_FALHOU", "RI_PGV_CNM", None, {"erro": str(erro)[:300]})
            return _voltar()
        audit("RI_PGV_CNM_CARGA", "RI_PGV_CNM", feito["id"],
              {"qtde": feito["qtde"], "hash_importacao": feito["hash"], "pendencias": feito["pendencias"]})
        flash(f"Carga inicial enviada: {feito['qtde']} matrícula(s), hash da importação {feito['hash']}. "
              "A ONR processa em fila; use «Consultar o andamento» daqui a pouco.", "success")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/carga/<int:envio_id>/consultar", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_carga_consultar(envio_id: int):
        try:
            r = ENV.consultar_carga(db, _cliente(), envio_id, agora=db.now(), por=usuario_nome())
        except (ENV.EnvioError, PGV.PgvCnmError) as erro:
            flash(str(erro), "danger")
            return _voltar()
        if r["situacao"] == ENV.CONCLUIDO:
            audit("RI_PGV_CNM_CARGA_RESULTADO", "RI_PGV_CNM", envio_id, r)
            flash(f"Carga {envio_id} concluída na ONR ({r['status_onr']}): {r.get('ok', 0)} registrada(s) "
                  f"ou já presentes; {r.get('refazer_como_a', 0) + r.get('refazer_como_i', 0)} na fila para "
                  f"acertar; {r.get('falhas', 0) + r.get('transitorios', 0)} com falha.", "success")
        else:
            flash(f"A carga {envio_id} ainda está na ONR: {r['status_onr']}.", "info")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/xml", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_xml():
        """O lote no XML do portal («Importar Arquivo XML»). Não envia nada."""
        try:
            envio_id, conteudo = ENV.gerar_xml(db, cns=_cns(), por=usuario_nome(), agora=db.now())
        except ENV.EnvioError as erro:
            flash(str(erro), "warning")
            return _voltar()
        audit("RI_PGV_CNM_XML", "RI_PGV_CNM", envio_id, {"bytes": len(conteudo)})
        nome = f"pgv-cnm-lote-{envio_id}.xml"
        return Response(conteudo, mimetype="application/xml",
                        headers={"Content-Disposition": f'attachment; filename="{nome}"'})

    @app.route("/registro-imoveis/onr/pgv-cnm/fila/enviar", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_fila_enviar():
        """Manda a fila agora, sem esperar o processo da central."""
        try:
            feito = ENV.processar_fila(db, _cliente(), cns=_cns(), por=usuario_nome(), agora=db.now())
        except PGV.PgvCnmError as erro:
            flash(str(erro), "danger")
            return _voltar()
        audit("RI_PGV_CNM_FILA", "RI_PGV_CNM", None,
              {k: feito[k] for k in ("enviados", "registrados", "falhas", "voltaram", "envios")})
        if not feito["enviados"]:
            flash("Nada na fila para enviar.", "info")
        else:
            flash(f"{feito['enviados']} matrícula(s) enviada(s): {feito['registrados']} registrada(s), "
                  f"{feito['falhas']} com falha, {feito['voltaram']} de volta à fila."
                  + (f" {feito['erro']}" if feito["erro"] else ""),
                  "warning" if feito["erro"] or feito["falhas"] else "success")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/fila/<int:fila_id>/reenviar", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_fila_reenviar(fila_id: int):
        try:
            with db.transaction() as con:
                ENV.reenviar_fila(con, fila_id, agora=db.now())
        except ENV.EnvioError as erro:
            flash(str(erro), "warning")
        else:
            flash("De volta à fila. Nada foi enviado agora.", "success")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/envio/<int:envio_id>/reenviar", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_envio_reenviar(envio_id: int):
        with db.transaction() as con:
            n = ENV.reenviar_falhas_do_envio(con, envio_id, agora=db.now(), por=usuario_nome())
        flash(f"{n} matrícula(s) do envio {envio_id} de volta à fila. Nada foi enviado agora.",
              "success" if n else "info")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/falta/enfileirar", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_falta_enfileirar():
        """Põe na fila o que a conta diz que falta. Para depois da carga; não envia."""
        if request.form.get("confirmo") != "1":
            flash("Marque a confirmação antes de pôr na fila o que falta.", "warning")
            return _voltar()
        with db.transaction() as con:
            n = ENV.enfileirar_o_que_falta(con, cns=_cns(), agora=db.now(), por=usuario_nome())
        audit("RI_PGV_CNM_FALTA_NA_FILA", "RI_PGV_CNM", None, {"qtde": n})
        flash(f"{n} matrícula(s) na fila. Elas saem no envio contínuo ou no botão «Enviar a fila agora».",
              "success" if n else "info")
        return _voltar()

    @app.route("/registro-imoveis/onr/pgv-cnm/conferir", methods=["POST"])
    @login_required
    @roles_required(*QUEM_AGE)
    def ri_pgv_cnm_conferir():
        """Consulta na ONR a situação do que já estava lá (até 200 por clique). Não registra nada."""
        try:
            r = ENV.conferir_na_onr(db, _cliente(), cns=_cns(), agora=db.now(), por=usuario_nome())
        except PGV.PgvCnmError as erro:
            flash(str(erro), "danger")
            return _voltar()
        flash(f"{r['conferidos']} de {r['restavam']} conferida(s) na ONR; {r['divergentes']} com situação "
              f"diferente da daqui (aparecem em «falta enviar»)."
              + (f" {len(r['erros'])} sem resposta: {'; '.join(r['erros'][:3])}" if r["erros"] else ""),
              "warning" if r["erros"] else "success")
        return _voltar()
