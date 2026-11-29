"""A SESSÃO QUE VENCE SEM LEVAR O QUE SE DIGITOU (T028, 29/11/2026).

O prazo de inatividade voltou a valer com a tela aberta: a consulta automática deixou de o
renovar. Sem isto aqui, quem deixasse um formulário meio preenchido além do prazo perderia o
texto ao salvar («400 Token CSRF inválido»). São três peças:

    a CONSULTA AUTOMÁTICA com a sessão vencida responde 401 em JSON, sem limpar nada: o
    motivo fica para a tela e para a entrada. Deixa só a marca de que ESTA sessão acabou;

    o POST de formulário com a sessão vencida, ou com o token velho, recebe uma página que
    diz o que houve e como voltar. NADA DO QUE VEIO VOLTA NA RESPOSTA: ali vêm senha, PIN e
    chave. Nada é gravado, e O TOKEN VELHO CONTINUA RECUSADO;

    a tela (`static/sessao.js`) pergunta `/sessao/estado`, cobre o conteúdo quando a sessão
    acaba e, depois de a MESMA pessoa entrar de novo em outra aba, troca o token dos
    formulários abertos.

Nada de dado pessoal em cookie, endereço ou memória do navegador: o que se digitou continua
só na página aberta.
"""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta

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

#: A marca de que ESTA sessão acabou: cookie próprio, assinado e preso à entrada.
COOKIE_DO_FIM = "cg_fim"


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


def _identidade(sessao) -> str:
    """O que distingue esta entrada de qualquer outra (o token nasce nela)."""
    return "|".join(str(sessao.get(k) or "") for k in ("user_id", "inicio", "csrf_token"))


def _assinar(chave, motivo: str, sessao) -> str:
    chave = chave if isinstance(chave, bytes) else str(chave).encode()
    return hmac.new(chave, f"fim:{motivo}:{_identidade(sessao)}".encode(), hashlib.sha256).hexdigest()


def marca_do_fim(chave, motivo: str, sessao) -> str:
    """O valor do cookie que diz que esta sessão acabou, e por quê."""
    return f"{motivo}.{_assinar(chave, motivo, sessao)}"


def motivo_marcado(chave, cookie: str | None, sessao) -> str | None:
    """O motivo já marcado para ESTA sessão, ou None. Só LÊ.

    A CONSULTA AUTOMÁTICA QUE VÊ A SESSÃO VENCIDA DEIXA A MARCA (29/11/2026): sem ela, aumentar
    o prazo ou reativar o usuário faria a sessão vencida valer de novo, sem senha. Vai num cookie
    à parte, e não no da sessão, porque a resposta atrasada de uma aba escreveria o cookie velho
    por cima da entrada nova feita em outra. A marca de uma entrada não vale para outra.
    """
    motivo, _, assinatura = (cookie or "").partition(".")
    if motivo not in FRASES or not assinatura:
        return None
    return motivo if hmac.compare_digest(assinatura.encode(), _assinar(chave, motivo, sessao).encode()) else None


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
            "sessao_encerrada.html", motivo=motivo_frase, situacao=situacao))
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
