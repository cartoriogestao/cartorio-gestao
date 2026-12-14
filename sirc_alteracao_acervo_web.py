"""A tela da alteração do acervo pela API (ver `sirc_alteracao_acervo`).

Só o ADMIN. Um assento por vez: a página mostra o que impede, o que vai nos
blocos dos atos e — com o `.mrc` da inclusão — a comparação campo a campo, e só
então o botão. O envio confere tudo de novo: nada do primeiro clique é guardado
(nem o XML aberto). A correção da carga (T067-B), declarada no conferir, vai de
novo no envio.

O ARQUIVO GUARDADO (T075, 14/12/2026): com o `.mrc` do lote guardado no banco
(`sirc_carga_arquivo`), a tela compara sem pedir o upload, e o envio confere de
novo com o guardado. Sem ele, o upload segue como antes. A tela «Arquivos da
carga» (`/rcpn/sirc/carga/arquivos`, só o ADMIN) importa UMA vez o `.mrc` que
subiu antes desta versão: confere o MD5 com o protocolo do lote, abre com o CNS
da casa e acha os registros do lote, e só então o guarda, cifrado. O arquivo
não vai a disco, e nada fala com o SIRC.

O ROBÔ DA ALTERAÇÃO (T075-C, 14/12/2026): a lista mostra o que o processo
RCPN_SIRC_ALTERACAO (`sirc_alteracao_auto`) mandaria a seguir, por que cada um
dos outros não vai sozinho, as últimas rodadas e a lista «CPF já foi na
inclusão» (D5), com o botão da dispensa que já existe em «Envios às Centrais»
(`gestor_web`, com o motivo e a auditoria). Só lê; quem manda é a rodada.

E a tela «SIRC: data do motivo» (09/12/2026): a data da sentença da averbação
judicial, que o SIRC exige (`sirc_remessa.data_do_motivo`). Essa é aberta também
à escrevente, porque a remessa do dia retém por ela e manda informar ali.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from flask import flash, redirect, render_template, request, url_for

import sirc_alteracao_acervo as ALTA
import sirc_alteracao_auto as AALT


def registrar_rotas(app, db, login_required, roles_required, audit,
                    fmt_date=str):
    """A ASSINATURA É A DA CASA — ver `ajuda_web.registrar_rotas`."""

    def _cns() -> str:
        # A mesma régua de `atribuicoes_web._cns_rcpn`: a produção não tem
        # `serventia_cns`, e o CNS mora em `ri_cns`.
        return (str(db.get_setting("serventia_cns", "") or "").strip()
                or str(db.get_setting("ri_cns", "") or "").strip())

    def _quem() -> str:
        nome = app.extensions["usuario_nome"]()
        if nome:
            return nome
        user = app.extensions["current_user"]()
        return str(user["username"]) if user else ""

    def _mrc() -> bytes | None:
        arquivo = request.files.get("mrc")
        if not arquivo or not arquivo.filename:
            return None
        # Lido para a memória e só: o arquivo não se grava em lugar nenhum.
        return arquivo.read(ALTA.MAXIMO_DO_MRC + 1)

    def _correcao_da_carga() -> str | None:
        # A correção da carga (T067-B): só vale marcada; o motivo vem junto.
        if not request.form.get("correcao_da_carga"):
            return None
        return str(request.form.get("motivo_da_correcao") or "")

    def _voltar(assento_id: int):
        return redirect(url_for("rcpn_sirc_alteracao_acervo", assento_id=assento_id))

    @app.route("/rcpn/sirc/alteracao-acervo")
    @login_required
    @roles_required("ADMIN")
    def rcpn_sirc_alteracao_acervo_lista():
        """Os assentos do acervo com ato lavrado aqui por mandar, e o quadro do
        robô da alteração (T075-C). Só LÊ."""
        with db.connect() as con:
            itens = ALTA.pendentes(con)
            robo = AALT.painel(con, agora=datetime.now(), cns=_cns())
        return render_template("rcpn_sirc_alteracao_acervo_lista.html", itens=itens,
                               robo=robo)

    @app.route("/rcpn/<int:assento_id>/sirc-alteracao-acervo", methods=["GET", "POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_sirc_alteracao_acervo(assento_id: int):
        """O que impede, o que vai, e — com o `.mrc` — a comparação. Só LÊ."""
        mrc = _mrc() if request.method == "POST" else None
        correcao = _correcao_da_carga() if request.method == "POST" else None
        with db.connect() as con:
            p = ALTA.preparar(con, assento_id, cns=_cns(), mrc=mrc,
                              correcao_da_carga=correcao)
        # Sem upload e sem arquivo guardado (T075), o conferir pede o arquivo.
        if request.method == "POST" and not p["mrc_de_onde"]:
            flash("Escolha o arquivo .mrc da inclusão.", "warning")
        if p["assento"] is None:
            flash("O assento não existe.", "danger")
            return redirect(url_for("rcpn_sirc_alteracao_acervo_lista"))
        return render_template("rcpn_sirc_alteracao_acervo.html", p=p,
                               assento=p["assento"], conferiu=bool(p["mrc_de_onde"]),
                               intervalo=ALTA.INTERVALO_SEGUNDOS)

    @app.route("/rcpn/<int:assento_id>/sirc-alteracao-acervo/enviar", methods=["POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_sirc_alteracao_acervo_enviar(assento_id: int):
        """Manda a alteração DESTE assento ao SIRC pela API. Uma por vez.
        Sem upload, vale o arquivo guardado da inclusão (T075); sem os dois,
        `enviar` recusa antes de tudo."""
        mrc = _mrc()
        try:
            r = ALTA.enviar(db, assento_id, mrc=mrc, cns=_cns(),
                            marcado=request.form.get("confirmo"),
                            digitado=request.form.get("matricula_digitada"),
                            registrado_por=_quem(),
                            confirmados=request.form.getlist("confirmo_campo"),
                            correcao_da_carga=_correcao_da_carga())
        except ALTA.AlteracaoAcervoError as erro:
            flash(str(erro), "danger")
            return _voltar(assento_id)
        except sqlite3.Error as erro:
            flash(f"Não deu para gravar o envio ({erro}). Se a tela já tinha "
                  "chamado o SIRC, confira no SIRC-Web antes de qualquer reenvio.",
                  "danger")
            return _voltar(assento_id)
        audit("RCPN_SIRC_ALTERACAO_ACERVO_ENVIO", "ge_envios", r["envio_id"],
              {"assento_id": assento_id, "desfecho": r["desfecho"],
               "referencia": r["referencia"], "xml_md5": r["xml_md5"],
               **({"correcao_da_carga": r["correcao_da_carga"],
                   "correcao_declarada_por": _quem()}
                  if r["correcao_da_carga"] else {})})
        if r["desfecho"] == ALTA.ACEITO:
            flash(f"O SIRC aceitou a alteração. Ficou registrada em Envios às "
                  f"Centrais ({r['referencia']}). Lido: {r['resumo']}", "success")
        elif r["desfecho"] == ALTA.RECUSADO:
            flash(f"O SIRC RECUSOU a alteração, e ela segue devida. Lido: "
                  f"{r['resumo']}. Novo envio por esta tela só com o XML "
                  "corrigido.", "danger")
        elif r["desfecho"] == ALTA.NAO_ENVIADO:
            flash(f"Nada foi enviado: {r['resumo']}", "danger")
        else:
            flash("NÃO SE SABE se o SIRC recebeu a alteração "
                  f"({r['resumo']}). Ela NÃO teve baixa e esta tela está "
                  "bloqueada para este assento: confira no SIRC-Web e diga aqui "
                  "o que achou antes de qualquer reenvio.", "warning")
        return _voltar(assento_id)

    @app.route("/rcpn/<int:assento_id>/sirc-alteracao-acervo/resolver", methods=["POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_sirc_alteracao_acervo_resolver(assento_id: int):
        """O ADMIN diz o que o SIRC-Web mostra da tentativa sem desfecho."""
        desfecho = request.form.get("desfecho")
        if desfecho not in ("CONSTA", "NAO_CONSTA", "RECUSADO"):
            flash("Diga se a alteração consta, não consta ou foi recusada no "
                  "SIRC-Web.", "danger")
            return _voltar(assento_id)
        try:
            envio_id = int(request.form.get("envio_id") or 0)
            with db.transaction() as con:
                e = ALTA.elegibilidade(con, assento_id)["incerto"]
                if not e or int(e["id"]) != envio_id:
                    raise ALTA.AlteracaoAcervoError(
                        "Essa tentativa não é a que está sem desfecho neste assento.")
                feito = ALTA.resolver_incerto(
                    con, envio_id, consta=desfecho == "CONSTA",
                    recusado=desfecho == "RECUSADO",
                    nota=request.form.get("nota"), registrado_por=_quem(),
                    digitado=request.form.get("matricula_digitada"))
        except (ALTA.AlteracaoAcervoError, ValueError) as erro:
            flash(str(erro), "danger")
            return _voltar(assento_id)
        audit("RCPN_SIRC_ALTERACAO_ACERVO_CONFERIDA", "ge_envios", envio_id,
              {"assento_id": assento_id, "desfecho": feito})
        flash("Registrado: a alteração consta no SIRC, e a cobrança fecha."
              if feito == ALTA.ACEITO else
              "Registrado: o SIRC recusou a alteração (relatório). Ela segue "
              "devida, e só volta por esta tela com o XML corrigido."
              if feito == ALTA.RECUSADO else
              "Registrado: a alteração não consta no SIRC-Web. A tela volta a "
              "deixar mandar.", "success")
        return _voltar(assento_id)

    @app.route("/rcpn/sirc/carga/arquivos", methods=["GET", "POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_sirc_carga_arquivos():
        """Os arquivos dos lotes da carga (T075, D2): a lista dos lotes
        registrados, com o arquivo guardado ou não, e a importação, UMA vez, do
        `.mrc` que subiu antes desta versão. Cada arquivo se confere sozinho
        (`sirc_alteracao_acervo.conferir_arquivo_da_carga`) e o que não bate é
        recusado. Lido para a memória e só; não vai a disco nem ao SIRC."""
        if request.method == "POST":
            arquivos = [a for a in request.files.getlist("mrc") if a and a.filename]
            if not arquivos:
                flash("Escolha um ou mais arquivos .mrc.", "warning")
            for arquivo in arquivos:
                nome = arquivo.filename[:80]
                conteudo = arquivo.read(ALTA.MAXIMO_DO_MRC + 1)
                try:
                    with db.transaction() as con:
                        feito = ALTA.importar_arquivo_da_carga(
                            con, conteudo, cns=_cns(), registrado_por=_quem())
                except ALTA.AlteracaoAcervoError as erro:
                    flash(f"«{nome}» recusado: {erro}", "danger")
                    continue
                except sqlite3.Error as erro:
                    flash(f"«{nome}» não foi guardado ({erro}).", "danger")
                    continue
                carga = feito["lote"]["carga"]
                if feito["ja_estava"]:
                    flash(f"«{nome}»: o arquivo da {carga} já estava guardado.", "info")
                    continue
                mudadas = [x["assento"] for x in feito["matricula_mudada"]]
                audit("SIRC_CARGA_ARQUIVO_IMPORTADO", "sirc_carga_arquivos", None,
                      {"carga": carga, "md5": feito["md5"], "especie": feito["especie"],
                       "quantos": feito["quantos"], "conferidos": feito["conferidos"],
                       **({"matricula_mudada": mudadas} if mudadas else {})})
                flash(f"«{nome}» guardado como o arquivo da {carga}: "
                      f"{feito['quantos']} registro(s), os {feito['conferidos']} "
                      "assento(s) do lote conferidos dentro dele.", "success")
                # T075-B: aceitos pela matrícula de antes, e marcados.
                if mudadas:
                    flash(f"«{nome}»: {len(mudadas)} assento(s) do lote estão no arquivo "
                          "pela matrícula de antes (refeita depois do envio, com a "
                          "correção na auditoria) e ficaram marcados: a alteração "
                          "deles não vai por esta tela (assento "
                          + ", ".join(str(x) for x in mudadas[:10])
                          + ("…" if len(mudadas) > 10 else "") + ").", "warning")
            return redirect(url_for("rcpn_sirc_carga_arquivos"))
        with db.connect() as con:
            lotes = ALTA.lotes_da_carga(con)
        return render_template("rcpn_sirc_carga_arquivos.html", lotes=lotes,
                               faltam=sum(1 for x in lotes if not x["guardado"]))

    @app.route("/rcpn/<int:assento_id>/sirc-data-do-motivo", methods=["GET", "POST"])
    @login_required
    @roles_required("ADMIN", "MANAGER", "USER")
    def rcpn_sirc_data_do_motivo(assento_id: int):
        """A data da sentença de cada averbação judicial do assento (o SIRC exige
        a data do motivo). Grava só `rc_atos.data_motivo`, com auditoria."""
        if request.method == "POST":
            try:
                ato_id = int(request.form.get("ato_id") or 0)
                with db.transaction() as con:
                    feito = ALTA.gravar_data_do_motivo(
                        con, assento_id, ato_id, request.form.get("data_motivo"))
            except (ALTA.AlteracaoAcervoError, ValueError) as erro:
                flash(str(erro), "danger")
            else:
                audit("RCPN_SIRC_DATA_DO_MOTIVO", "rc_atos", ato_id,
                      {"assento_id": assento_id, **feito})
                flash("Data da sentença gravada. Ela vai ao SIRC como a data do "
                      "motivo da averbação.", "success")
            return redirect(url_for("rcpn_sirc_data_do_motivo", assento_id=assento_id))
        with db.connect() as con:
            assento = ALTA._assento(con, assento_id)
            if assento is None:
                flash("O assento não existe.", "danger")
                return redirect(url_for("rcpn_assentos"))
            averbacoes = ALTA.averbacoes_e_motivo(con, assento_id)
        return render_template("rcpn_sirc_data_do_motivo.html", assento=assento,
                               averbacoes=averbacoes, JUDICIAL=ALTA.SIRC.JUDICIAL)

    @app.route("/rcpn/<int:assento_id>/sirc-fundamento-do-ato", methods=["GET", "POST"])
    @login_required
    @roles_required("ADMIN")
    def rcpn_sirc_fundamento_do_ato(assento_id: int):
        """O fundamento do ato que vai ao SIRC sem ele (T061): vazio, curto ou só a
        marca da importação do acervo. Grava só `rc_atos.fundamento`, e só nesses
        casos, com auditoria do antes e do depois; o fundamento válido não se
        sobrescreve aqui (é correção de ofício, pela fila)."""
        if request.method == "POST":
            try:
                ato_id = int(request.form.get("ato_id") or 0)
                with db.transaction() as con:
                    feito = ALTA.gravar_fundamento_do_ato(
                        con, assento_id, ato_id, request.form.get("fundamento"))
            except (ALTA.AlteracaoAcervoError, ValueError) as erro:
                flash(str(erro), "danger")
            else:
                audit("RCPN_SIRC_FUNDAMENTO_DO_ATO", "rc_atos", ato_id,
                      {"assento_id": assento_id, **feito})
                flash("Fundamento gravado. Ele vai ao SIRC como o complemento do ato.",
                      "success")
            return redirect(url_for("rcpn_sirc_fundamento_do_ato", assento_id=assento_id))
        with db.connect() as con:
            assento = ALTA._assento(con, assento_id)
            if assento is None:
                flash("O assento não existe.", "danger")
                return redirect(url_for("rcpn_assentos"))
            atos = ALTA.atos_e_fundamento(con, assento_id)
        return render_template("rcpn_sirc_fundamento_do_ato.html", assento=assento,
                               atos=atos, minimo=ALTA.MINIMO_DO_COMPLEMENTO,
                               maximo=ALTA.MAXIMO_DO_COMPLEMENTO)
