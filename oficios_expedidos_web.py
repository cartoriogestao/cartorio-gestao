"""A tela dos ofícios expedidos (14/12/2026).

    «sistema tem que ter um meio de controle dos ofícios expedidos» — o
    titular, 14/12/2026, ao preparar o ofício de resposta ao TJMA (RI024).

O QUE A TELA FAZ (o domínio está em `oficios_expedidos`)
    - a série do ano, com busca por número, assunto, destinatário e origem;
    - o registro avulso: o ofício escrito fora do sistema pega o próximo
      número da mesma série;
    - o ponto de partida do ano: o último número que a casa usou no papel;
    - na ficha de cada ofício: o PDF assinado (com o hash), o envio e o
      cancelamento com motivo, que não devolve o número à série.

QUEM VÊ E QUEM ESCREVE
    Veem o oficial, o gerente, o balcão e o auditor (que não grava). O balcão
    registra o avulso, sobe o PDF assinado e anota o envio, como já faz no
    ofício da averiguação. Cancelar é do oficial e do gerente. O ponto de
    partida do ano é do oficial.

Toda escrita é POST, passa pelo token de formulário do app e deixa rastro em
`audit_logs`.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from flask import abort, flash, redirect, render_template, request, session, url_for

import oficios_expedidos as OF
import papeis as PAP
from bd_nativo import banco
from storage import save_upload

VEEM = ("ADMIN", "MANAGER", "USER", "AUDITOR")
REGISTRAM = ("ADMIN", "MANAGER", "USER")
CANCELAM = ("ADMIN", "MANAGER")
INICIO = ("ADMIN",)


def _paternidade(con, origem_id: int) -> str | None:
    assento_id = banco(con).valor(
        "SELECT assento_id FROM rc_termos_paternidade WHERE id=%s", (int(origem_id),))
    if not assento_id:
        return None
    return url_for("rcpn_assento", assento_id=int(assento_id)) + "#paternidade"


def _alteracao_de_prenome(con, origem_id: int) -> str | None:
    assento_id = banco(con).valor(
        "SELECT assento_id FROM rc_alteracoes_prenome WHERE id=%s", (int(origem_id),))
    if not assento_id:
        return None
    return url_for("rcpn_assento", assento_id=int(assento_id)) + "#alteracao-prenome"


#: Onde se reimprime o ofício de cada origem: a ficha do documento. A chave é
#: a origem até a barra («rc_alteracoes_prenome/TSE» → «rc_alteracoes_prenome»).
LINK_DA_ORIGEM = {
    "rc_termos_paternidade": _paternidade,
    "rc_alteracoes_prenome": _alteracao_de_prenome,
}


def registrar_rotas(app, db, login_required, roles_required, audit, fmt_date=str):
    usuario_nome = app.extensions["usuario_nome"]
    usuario_papel = app.extensions["usuario_papel"]

    def _hoje() -> str:
        return date.today().isoformat()

    def _ano_pedido() -> int:
        try:
            ano = int(request.args.get("ano") or 0)
        except ValueError:
            ano = 0
        return ano if 2000 <= ano <= 2100 else date.today().year

    @app.route("/oficios-expedidos")
    @roles_required(*VEEM)
    def oficios_expedidos():
        ano = _ano_pedido()
        busca = (request.args.get("busca") or "").strip()[:200]
        situacao = request.args.get("situacao") or ""
        with db.connect() as con:
            linhas = OF.lista(con, ano=ano, busca=busca, situacao=situacao)
            inicio = OF.inicio_do_ano(con, ano)
            proximo = OF.proximo(con, ano)
            anos = OF.anos(con, hoje=_hoje())
            pendentes = len(OF.lista(con, ano=ano, situacao="pendentes"))
        papel = usuario_papel()
        return render_template(
            "oficios_expedidos.html", linhas=linhas, ano=ano, anos=anos,
            busca=busca, situacao=situacao, inicio=inicio,
            proximo=OF.formatar(proximo, ano), pendentes=pendentes,
            ano_de_hoje=date.today().year, hoje=_hoje(), chave=OF.nova_chave(),
            pode_registrar=PAP.equivale_a(papel, REGISTRAM),
            pode_informar_inicio=PAP.equivale_a(papel, INICIO))

    @app.route("/oficios-expedidos/avulso", methods=["POST"])
    @roles_required(*REGISTRAM)
    def oficios_expedidos_avulso():
        f = request.form
        try:
            with db.transaction() as con:
                oficio = OF.registrar_avulso(
                    con, chave=f.get("chave"), assunto=f.get("assunto"),
                    destinatario=f.get("destinatario"), referencia=f.get("referencia"),
                    data_do_oficio=f.get("data_do_oficio"),
                    observacao=f.get("observacao"), agora=db.now(),
                    usuario=usuario_nome())
        except OF.OficioError as erro:
            flash(str(erro), "danger")
            return redirect(url_for("oficios_expedidos"))
        if oficio["novo"]:
            audit("OFICIO_EXPEDIDO_AVULSO", "oficios_expedidos", oficio["id"],
                  {"numero": oficio["numero"], "referencia": oficio.get("referencia")})
            flash(f"Ofício n.º {oficio['numero']} registrado. Ponha este número no "
                  "documento; depois de assinado, suba o PDF aqui e anote o envio.",
                  "success")
        else:
            flash(f"Este formulário já tinha registrado o ofício n.º {oficio['numero']}.",
                  "info")
        return redirect(url_for("oficios_expedidos_ficha", oficio_id=oficio["id"]))

    @app.route("/oficios-expedidos/inicio", methods=["POST"])
    @roles_required(*INICIO)
    def oficios_expedidos_inicio():
        f = request.form
        try:
            with db.transaction() as con:
                antes = OF.inicio_do_ano(con, int(f.get("ano") or 0))
                feito = OF.informar_inicio(
                    con, f.get("ano"), f.get("ultimo_no_papel"), agora=db.now(),
                    usuario=usuario_nome(), observacao=f.get("observacao"))
        except (OF.OficioError, ValueError) as erro:
            flash(str(erro), "danger")
            return redirect(url_for("oficios_expedidos"))
        audit("OFICIO_EXPEDIDO_INICIO_DO_ANO", "oficios_expedidos_inicio", feito["ano"],
              {"ultimo_no_papel": feito["ultimo_no_papel"],
               "antes": antes["ultimo_no_papel"] if antes else None,
               "colidem": [x["numero"] for x in feito["colidem"]]})
        flash(f"Início de {feito['ano']}: o último número usado fora do sistema foi "
              f"{feito['ultimo_no_papel']}. A série continua dali.", "success")
        if feito["colidem"]:
            flash("Estes ofícios do sistema repetem número já usado no papel: "
                  + ", ".join(x["numero"] for x in feito["colidem"])
                  + ". Cancele cada um com o motivo e gere de novo: sai com número novo.",
                  "warning")
        return redirect(url_for("oficios_expedidos", ano=feito["ano"]))

    # ------------------------------------------------------------ a ficha

    @app.route("/oficios-expedidos/<int:oficio_id>")
    @roles_required(*VEEM)
    def oficios_expedidos_ficha(oficio_id: int):
        with db.connect() as con:
            try:
                oficio = OF.um(con, oficio_id)
            except OF.OficioError:
                abort(404)
            ligar = LINK_DA_ORIGEM.get(oficio["origem"].partition("/")[0])
            link_da_origem = ligar(con, oficio["origem_id"]) if ligar else None
        oficio["origem_nome"] = OF.nome_da_origem(oficio["origem"])
        oficio["falta"] = OF.falta(oficio)
        anexo = db.get_attachment(oficio["assinado_anexo_id"]) \
            if oficio.get("assinado_anexo_id") else None
        papel = usuario_papel()
        return render_template(
            "oficios_expedidos_ficha.html", o=oficio, anexo=anexo,
            link_da_origem=link_da_origem, hoje=_hoje(),
            minimo_do_motivo=OF.MINIMO_DO_MOTIVO,
            pode_registrar=PAP.equivale_a(papel, REGISTRAM),
            pode_cancelar=PAP.equivale_a(papel, CANCELAM))

    @app.route("/oficios-expedidos/<int:oficio_id>/assinado", methods=["POST"])
    @roles_required(*REGISTRAM)
    def oficios_expedidos_assinado(oficio_id: int):
        volta = url_for("oficios_expedidos_ficha", oficio_id=oficio_id)
        enviado = request.files.get("arquivo")
        if not enviado or not enviado.filename:
            flash("Escolha o PDF assinado.", "warning")
            return redirect(volta)
        conteudo = enviado.stream.read(OF.LIMITE_DO_PDF + 1)
        enviado.stream.seek(0)
        try:
            with db.connect() as con:
                oficio = OF.um(con, oficio_id)
            # Antes de gravar o arquivo: o recusado não deixa PDF no acervo.
            OF.aceita_o_assinado(oficio)
            tem_assinatura = OF.conferir_pdf(enviado.filename, conteudo)
        except OF.OficioError as erro:
            flash(str(erro), "danger")
            return redirect(volta)
        acervo = Path(app.extensions["archive_root"]()).resolve()
        pasta = acervo / "OFICIOS_EXPEDIDOS" / f"{int(oficio['ano']):04d}"
        info = save_upload(enviado, pasta)
        anexo_id = db.add_attachment(
            OF.ANEXO, int(oficio["id"]), info, session.get("user_id"),
            f"Ofício n.º {oficio['numero']} — assinado")
        try:
            with db.transaction() as con:
                OF.anexar_assinado(con, oficio_id, anexo_id=anexo_id,
                                   sha256=info["sha256"], agora=db.now(),
                                   usuario=usuario_nome())
        except OF.OficioError as erro:
            db.delete_attachment(anexo_id)
            flash(str(erro), "danger")
            return redirect(volta)
        audit("OFICIO_EXPEDIDO_ASSINADO", "oficios_expedidos", oficio["id"],
              {"numero": oficio["numero"], "anexo_id": anexo_id,
               "sha256": info["sha256"], "assinatura_digital": tem_assinatura})
        if tem_assinatura:
            flash("PDF assinado guardado, com o hash.", "success")
        else:
            flash("PDF guardado, mas ele não traz assinatura digital dentro. Se era "
                  "para vir assinado digitalmente, confira o arquivo.", "warning")
        return redirect(volta)

    @app.route("/oficios-expedidos/<int:oficio_id>/envio", methods=["POST"])
    @roles_required(*REGISTRAM)
    def oficios_expedidos_envio(oficio_id: int):
        f = request.form
        volta = url_for("oficios_expedidos_ficha", oficio_id=oficio_id)
        try:
            with db.transaction() as con:
                oficio = OF.registrar_envio(
                    con, oficio_id, enviado_em=f.get("enviado_em"), meio=f.get("meio"),
                    referencia=f.get("referencia"), agora=db.now(),
                    usuario=usuario_nome())
        except OF.OficioError as erro:
            flash(str(erro), "danger")
            return redirect(volta)
        audit("OFICIO_EXPEDIDO_ENVIADO", "oficios_expedidos", oficio["id"],
              {"numero": oficio["numero"], "enviado_em": oficio["enviado_em"],
               "meio": oficio["enviado_meio"],
               "referencia": oficio["enviado_referencia"]})
        flash("Envio anotado.", "success")
        return redirect(volta)

    @app.route("/oficios-expedidos/<int:oficio_id>/cancelar", methods=["POST"])
    @roles_required(*CANCELAM)
    def oficios_expedidos_cancelar(oficio_id: int):
        volta = url_for("oficios_expedidos_ficha", oficio_id=oficio_id)
        try:
            with db.transaction() as con:
                oficio = OF.cancelar(con, oficio_id, motivo=request.form.get("motivo"),
                                     agora=db.now(), usuario=usuario_nome())
        except OF.OficioError as erro:
            flash(str(erro), "danger")
            return redirect(volta)
        audit("OFICIO_EXPEDIDO_CANCELADO", "oficios_expedidos", oficio["id"],
              {"numero": oficio["numero"], "motivo": oficio["cancelado_motivo"]})
        flash(f"Ofício n.º {oficio['numero']} cancelado. O número continua ocupado "
              "na série.", "success")
        return redirect(volta)
