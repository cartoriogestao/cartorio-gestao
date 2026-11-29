"""A SESSÃO QUE VENCE SEM LEVAR O QUE SE DIGITOU (T028, 29/11/2026).

O prazo de inatividade voltou a valer com a tela aberta: a consulta automática deixou de o
renovar. Sem isto aqui, quem deixasse um formulário meio preenchido além do prazo perderia o
texto ao salvar («400 Token CSRF inválido»). São três peças:

    a CONSULTA AUTOMÁTICA com a sessão vencida responde 401 em JSON, sem limpar nada: o
    motivo fica para a tela e para a entrada;

    o POST de formulário com a sessão vencida, ou com o token velho, recebe uma página que
    diz o que houve, como voltar e o que se digitou. Nada é gravado, e O TOKEN VELHO
    CONTINUA RECUSADO;

    a tela (`static/sessao.js`) pergunta `/sessao/estado`, cobre o conteúdo quando a sessão
    acaba e, depois de a MESMA pessoa entrar de novo em outra aba, troca o token dos
    formulários abertos.

Nada de dado pessoal em cookie, endereço ou memória do navegador: o que se digitou continua
só na página aberta.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from flask import jsonify, make_response, render_template, request, session

from security import new_csrf_token

#: Motivo -> a frase. A chave vai no cookie (`fim`); a frase, não.
FRASES = {
    "inatividade": "Sessão encerrada por inatividade.",
    "prazo": "Sessão encerrada: passou do prazo de {horas} horas desde a entrada. Entre de novo.",
    "senha": "Sessão encerrada: a senha desta conta foi trocada. Entre de novo.",
    "desativado": "Sessão encerrada: este usuário foi desativado.",
}
CABECALHO = "X-CG-Sessao"

#: O que a página de recusa nunca mostra de volta.
_SEGREDO = re.compile(r"senha|password|token|csrf|codigo_2|segredo|chave", re.I)
#: Só se lê de volta o corpo até este tamanho: a sessão vencida não abre a porta do anexo.
CORPO_QUE_SE_MOSTRA = 2 * 1024 * 1024


def frase(motivo: str | None, horas: int = 12) -> str:
    return FRASES.get(motivo or "", "").format(horas=horas)


def segundos_que_restam(agora: datetime, ultima: str | None, inicio: str | None,
                        minutos: int, horas: int) -> int:
    """Quanto falta para a sessão vencer, pelo primeiro dos dois prazos. Só calcula."""
    fins = []
    for marca, prazo in ((ultima, timedelta(minutes=minutos)), (inicio, timedelta(hours=horas))):
        try:
            fins.append(datetime.fromisoformat(marca or "") + prazo)
        except ValueError:
            pass
    return max(0, int((min(fins) - agora).total_seconds())) if fins else 0


def pedido_por_script() -> bool:
    """O pedido veio de um `fetch` da casa, que espera JSON, e não de uma página."""
    if request.headers.get("X-Requested-With") or request.headers.get("X-CSRF-Token"):
        return True
    aceita = request.headers.get("Accept", "")
    return "application/json" in aceita and "text/html" not in aceita


def _da_propria_casa() -> bool:
    origem = request.headers.get("Origin") or request.headers.get("Referer") or ""
    return bool(origem) and urlsplit(origem).netloc == request.host


def _digitado() -> list[tuple[str, str]]:
    """O que a pessoa acabou de mandar, para ela copiar. Só se a página era da casa."""
    if request.method != "POST" or not _da_propria_casa():
        return []
    if (request.content_length or 0) > CORPO_QUE_SE_MOSTRA:
        return []
    saida = []
    for campo, valor in request.form.items(multi=True):
        valor = (valor or "").strip()
        if valor and not _SEGREDO.search(campo):
            saida.append((campo, valor))
    return saida[:300]


def recusa(motivo_frase: str, *, status: int, situacao: str, so_json: bool = False):
    """A resposta a quem manda sem sessão ou com token velho. Nada é gravado.

    `so_json`: a consulta automática nunca recebe página — a sessão vencida dela continua no
    cookie, e a página sairia com o menu e o nome de quem já não está dentro.
    """
    if so_json or pedido_por_script():
        resposta = jsonify(ok=False, sessao=situacao,
                           erro=motivo_frase + " Nada foi gravado: entre de novo e repita.")
    else:
        resposta = make_response(render_template(
            "sessao_encerrada.html", motivo=motivo_frase, situacao=situacao,
            digitado=_digitado(), tem_arquivo=bool(request.method == "POST" and "multipart" in
                                                   (request.content_type or ""))))
    resposta.status_code = status
    resposta.headers[CABECALHO] = situacao
    resposta.headers["Cache-Control"] = "no-store"
    return resposta


def registrar_rotas(app, *, login_required, motivo_do_fim, prazos, horas) -> None:

    @app.route("/sessao/estado")
    def sessao_estado():
        """O que a tela pergunta sozinha: a sessão vive, de quem é e quanto falta.

        Não renova (salvo `ativo=1`, que é a pessoa mexendo) nem limpa a vencida.
        """
        motivo = motivo_do_fim() if session.get("user_id") else session.get("fim")
        if session.get("user_id") and not motivo:
            minutos, h = prazos()
            corpo = {"viva": True, "usuario": int(session["user_id"]),
                     "csrf": session.setdefault("csrf_token", new_csrf_token()),
                     "restam": segundos_que_restam(datetime.now(), session.get("last_activity"),
                                                   session.get("inicio"), minutos, h)}
        else:
            corpo = {"viva": False, "usuario": None,
                     "motivo": frase(motivo, horas()) or "Sua sessão foi encerrada."}
        resposta = jsonify(corpo)
        resposta.headers["Cache-Control"] = "no-store"
        return resposta

    @app.route("/sessao/entrei")
    @login_required
    def sessao_entrei():
        """Onde termina a entrada aberta pela tela coberta: avisa a outra aba e se fecha."""
        resposta = make_response(render_template("sessao_entrei.html"))
        resposta.headers["Cache-Control"] = "no-store"
        return resposta
