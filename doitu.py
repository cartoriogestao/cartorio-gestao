"""Triagem e controle local de DOITU (SPU). Não transmite nem presume entrega."""
import re
import unicodedata
from html import unescape
from datetime import date, timedelta

from bd_nativo import banco

ESTADOS = {"revisar": "Conferir domínio", "pendente": "Conferir envio",
           "entregue": "Protocolo informado", "fora": "Fora do escopo"}
DOMINIOS = {"uniao": "União, inclusive em parte", "incra": "Patrimônio próprio do Incra",
            "outro": "Outro titular, sem domínio da União"}
PORTAL = "https://www.gov.br/pt-br/servicos/enviar-doitu-exclusivo-para-cartorios"


def normal(texto):
    # `[^<>]` e não `[^>]`: com muitos «<» sem «>» a busca voltava a cada um e ficava
    # quadrática (CodeQL py/polynomial-redos); assim cada «<» só olha até o próximo.
    claro = unescape(re.sub(r"<[^<>]*>", " ", texto or ""))
    return " ".join(unicodedata.normalize("NFKD", claro).encode(
        "ascii", "ignore").decode().upper().split())


def sinal(texto):
    t = normal(texto)
    if re.search(r"\b(UNIAO FEDERAL|TERRENO[S]? DE MARINHA|LAUDEMIO|SPU|DOITU|"
                 r"(?:PATRIMONIO|IMOVEL|TERRENOS?|DOMINIO|PROPRIEDADE|BEM|TERRAS?) DA UNIAO|"
                 r"(?:PROPRIETARI[OA]|TRANSMITENTE|OUTORGANTE|ALIENANTE)\W+(?:A )?UNIAO(?! ESTAVEL)|"
                 r"INCRA\s*/\s*UNIAO|RIP\s*(?:N[O.]?\s*)?\d{4})\b", t):
        return "Indício de patrimônio da União"
    if re.search(r"\b(TITULO (?:DO DOMINIO|DE DOMINIO|DEFINITIVO|DE PROPRIEDADE,? SOB CONDICAO)|"
                 r"R-TITULO-DOMINIO|CDRU|CONCESSAO DE DIREITO REAL DE USO|TERRA LEGAL|SERFAL)\b", t):
        return "Título ou concessão a qualificar"
    if re.search(r"\b(INCRA|INSTITUTO NACIONAL DE COLONIZACAO|GETAT)\b", t) and re.search(
            r"(?:TRANSMITENTE|ALIENANTE|OUTORGANTE|PROPRIETARI[OA]S?)\W+(?:O )?(?:INCRA|INSTITUTO NACIONAL DE COLONIZACAO)|ASSENTAMENTO|AUTARQUIA FEDERAL|"
            r"DESAPROPRIACAO|TITULACAO|CONCESSAO DE USO|\b(?:TD|CCU)\b|"
            r"(?:EXPEDIDO|EMITIDO) PELO INCRA|PROPRIETARI[OA]S?\W+INCRA", t):
        return "Conferir título e titularidade do Incra"
    return ""


def conferir(texto, form, erro=ValueError, origem=""):
    motivo = sinal(texto)
    if not motivo and sinal(origem):
        motivo = "Verificar domínio atual na matrícula de origem"
    dominio = (form.get("doitu_dominio") or "").strip()
    fonte = (form.get("doitu_fonte") or "").strip()
    if not (motivo or dominio or fonte):
        return None
    if dominio not in DOMINIOS or not 10 <= len(fonte) <= 500:
        raise erro("DOITU — confira a titularidade e indique o assento ou título "
                   "que a comprova (10 a 500 caracteres). " + motivo)
    if dominio != "uniao" and re.search(
            r"\b(?:PROPRIETARI[OA]|TRANSMITENTE|ALIENANTE|OUTORGANTE)\W+(?:A )?UNIAO FEDERAL\b",
            normal(texto)):
        raise erro("DOITU — o ato identifica a União Federal como titular. Confira a classificação.")
    return (dominio, fonte, "pendente" if dominio == "uniao" else
            "revisar" if dominio == "incra" else "fora")


def formulario():
    from flask import has_request_context, request
    return request.form if has_request_context() else {}


def gravar(con, decisao, tipo, origem_id, rotulo, data, agora, matricula_id=None):
    if not decisao:
        return
    from flask import has_request_context, session
    usuario = session.get("user_id") if has_request_context() else None
    dominio, fonte, estado = decisao
    dia = date.fromisoformat(str(data)[:10])
    banco(con).escrever(
        """INSERT INTO doitu_itens
           (chave,servico,origem_id,rotulo,dia,dominio,fonte,estado,alterado_em,usuario_id,matricula_id)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (f"{tipo}-{origem_id}", tipo, origem_id, rotulo, dia.isoformat(),
         dominio, fonte, estado, agora, usuario, matricula_id))


def limite_sem_feriados(dia):
    inicio = date.fromisoformat(dia).replace(day=1)
    seguinte = (inicio + timedelta(days=32)).replace(day=1)
    fim = (seguinte + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return fim - timedelta(days=max(0, fim.weekday() - 4))


def atualizar(con, form, usuario, agora):
    chave = form.get("chave", "")
    estado = form.get("estado", "")
    justificativa = form.get("justificativa", "").strip()
    recibo = form.get("recibo", "").strip()
    if estado not in ESTADOS or not 10 <= len(justificativa) <= 500:
        raise ValueError("Informe situação e fundamento de 10 a 500 caracteres.")
    if estado == "entregue" and not 3 <= len(recibo) <= 120:
        raise ValueError("Informe o protocolo de recebimento da SPU.")
    bd = banco(con)
    item = bd.um("SELECT * FROM doitu_itens WHERE chave=%s FOR UPDATE", (chave,))
    if not item or str(item["versao"]) != form.get("versao"):
        raise ValueError("A ficha mudou. Recarregue o painel antes de decidir.")
    if estado == "fora" and item["dominio"] == "uniao":
        raise ValueError("Domínio da União confirmado. A dispensa exige nova qualificação da titularidade.")
    bd.escrever("""UPDATE doitu_itens SET estado=%s, recibo=%s, justificativa=%s,
                   versao=versao+1,usuario_id=%s,alterado_em=%s WHERE chave=%s""",
                (estado, recibo if estado == "entregue" else "", justificativa,
                 usuario, agora, chave))
    bd.escrever("""INSERT INTO doitu_historico
                   (chave,versao,anterior,estado,fundamento,recibo,usuario_id,quando)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (chave, item["versao"]+1, item["estado"], estado, justificativa,
                 recibo if estado == "entregue" else "", usuario, agora))
    return item["id"], estado


def registrar(app, db, roles_required, audit):
    from flask import request, session, render_template, redirect, url_for, flash

    @app.route("/registro-imoveis/doitu", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "AUDITOR")
    @roles_required("ADMIN", "MANAGER", metodos=("POST",))
    def ri_doitu():
        mes = request.values.get("mes", "")
        if not re.fullmatch(r"[0-9]{4}-(?:0[1-9]|1[0-2])", mes):
            mes = ""
        filtro = request.values.get("filtro", "abertos")
        if request.method == "POST":
            try:
                with db.transaction() as con:
                    ident, estado = atualizar(con, request.form, session.get("user_id"), db.now())
            except ValueError as exc:
                flash(str(exc), "danger")
            else:
                audit("DOITU_CONFERIDA", "DOITU", ident, {"estado": estado})
                flash("Conferência salva. Nenhum envio foi realizado.", "success")
            return redirect(url_for("ri_doitu", mes=mes, filtro=filtro))
        with db.connect() as con:
            bd = banco(con)
            itens = bd.ler("""SELECT d.* FROM doitu_itens d
                 WHERE (%s='' OR d.dia LIKE %s)
                 AND (d.servico<>'RI' OR EXISTS
                   (SELECT 1 FROM ri_atos a WHERE a.id=d.origem_id AND a.cancelado=0))
                 ORDER BY d.dia,d.id""", (mes, mes+"%"))
            perfil = bd.valor("SELECT role FROM users WHERE id=%s", (session.get("user_id"),))
        totais = {e: sum(i["estado"] == e for i in itens) for e in ESTADOS}
        linhas = []
        for i in itens:
            if filtro == "abertos" and i["estado"] not in ("pendente","revisar"):
                continue
            if filtro in ESTADOS and i["estado"] != filtro:
                continue
            prazo = limite_sem_feriados(i["dia"]) if i["dia"] else None
            linhas.append(dict(i, prazo=prazo, vencido=prazo and prazo < date.today()
                               and i["estado"] in ("revisar","pendente")))
        return render_template("ri_doitu.html", linhas=linhas, totais=totais, mes=mes,
                               filtro=filtro, estados=ESTADOS, dominios=DOMINIOS,
                               editar=perfil in ("ADMIN","MANAGER"), portal=PORTAL)
