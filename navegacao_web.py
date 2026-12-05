"""O contexto da casca e as preferências de aparência. O registro mora em `navegacao.py`.

UMA MOLDURA SÓ (04/12/2026). O layout antigo, com o menu lateral, saiu do código por ordem
do titular: «tirar o menu antigo do codigo». Ele já tinha decidido em 02/11/2026 que ninguém
o usava. A escolha por pessoa e o padrão da casa saíram com ele. Quem tinha gravado
`layout_usuario_N = antigo` em `settings` vê a casca nova como todo mundo: a chave velha
fica no banco e ninguém mais a lê.

AS PREFERÊNCIAS QUE FICAM moram em `settings`, e não numa coluna nova: o tamanho da letra
e as colunas da esquerda, de cada pessoa.
"""
from __future__ import annotations

from flask import flash, g, redirect, request, session, url_for

import caixa_protocolo as CXP
import navegacao as NAV
import papeis as PAP
import titular_privado as TITULAR
from seguranca_web import destino_interno

# O TAMANHO DA LETRA E AS COLUNAS DA ESQUERDA — pedidos do oficial, 02/11/2026: «alguém que não enxerga
# tão bem poder aumentar as fontes e logos do sistema» e «recolher as colunas da esquerda para deixar mais
# campo pra tela». São da pessoa, e moram em `settings` pelo mesmo motivo. O tamanho é um
# `zoom` da página inteira — o CSS da casa é todo em pixels, e só o zoom aumenta letra, ícone e logo juntos.
ESCALAS = {"100": "1", "115": "1.15", "130": "1.3", "150": "1.5"}
COLUNAS = ("abertas", "recolhidas")


def chave_da_escala(usuario_id) -> str:
    return f"escala_usuario_{int(usuario_id)}"


def chave_das_colunas(usuario_id) -> str:
    return f"colunas_usuario_{int(usuario_id)}"


def escala_de(db, usuario_id) -> str:
    """O tamanho que a pessoa escolheu, «100» a «150». Só lê."""
    escolha = db.get_setting(chave_da_escala(usuario_id), "100")
    return escolha if escolha in ESCALAS else "100"


def colunas_recolhidas(db, usuario_id) -> bool:
    return db.get_setting(chave_das_colunas(usuario_id), "abertas") == "recolhidas"


def registrar_rotas(app, db, login_required, roles_required, audit):
    """Pendura a chave e o contexto da casca no app já construído."""
    usuario_nome = app.extensions["usuario_nome"]

    def _destino() -> str:
        """Volta para a tela de onde veio. Só caminho interno: a régua é a da casa."""
        return destino_interno((request.form.get("next") or "").strip(), url_for("dashboard"))

    @app.route("/preferencias/aparencia", methods=["POST"])
    @login_required
    def preferencia_aparencia():
        """O tamanho da letra e as colunas da esquerda, da pessoa.

        O botão de recolher manda pelo `fetch` e não recarrega a tela: a resposta é vazia. Sem script, é
        um formulário como os outros, e volta para a tela de onde veio."""
        uid = session.get("user_id")
        escala = (request.form.get("escala") or "").strip()
        colunas = (request.form.get("colunas") or "").strip()
        if (escala and escala not in ESCALAS) or (colunas and colunas not in COLUNAS) or not (escala or colunas):
            flash("Essa preferência não existe.", "danger")
            return redirect(_destino())
        if escala:
            db.set_settings({chave_da_escala(uid): escala})
        if colunas:
            db.set_settings({chave_das_colunas(uid): colunas})
        audit("APARENCIA_ESCOLHIDA", "users", uid, {"escala": escala, "colunas": colunas})
        if request.headers.get("X-Requested-With") == "fetch":
            return "", 204
        return redirect(_destino())

    def _em_atendimento():
        """O protocolo que esta pessoa está atendendo, para o alto da tela. Só lê."""
        with db.connect() as con:
            return CXP.em_atendimento(con, usuario_nome())

    def _e_o_titular() -> bool:
        """A rota do titular recusa os outros ADMIN: o menu não oferece o que vai ser recusado."""
        if "cg_titular" not in g:
            g.cg_titular = TITULAR.e_o_titular(db, usuario_nome(), app.extensions["usuario_papel"]())
        return g.cg_titular

    def _abre(endpoint: str, papel: str) -> bool:
        """A rota deixa esta pessoa abrir? O menu pergunta a ela, e não mantém uma segunda lista.

        Havia 46 opções no menu do auditor que levavam à recusa: cada lista de papéis tinha envelhecido
        por conta própria. Quem manda é `roles_required`, e ela deixa a resposta à vista na função.
        """
        funcao = app.view_functions.get(endpoint)
        exigidos = getattr(funcao, "papeis_exigidos", None)
        metodos = getattr(funcao, "metodos_exigidos", None)
        return (exigidos is None or (metodos is not None and "GET" not in metodos)
                or PAP.equivale_a(papel, exigidos))

    def nav_da_tela(*, papel="", escondidos=(), ajuda_liberada=False,
                    agente_no_menu=False, tipo_do_ato="", superusuario_no_menu=False):
        args = dict(request.args.to_dict())
        args.update(request.view_args or {})
        return NAV.montar(request.endpoint or "", args, papel, url_for,
                          escondidos=escondidos, ajuda_liberada=ajuda_liberada,
                          agente_no_menu=agente_no_menu, tipo_do_ato=tipo_do_ato,
                          e_o_titular=_e_o_titular(), abre=_abre,
                          superusuario_no_menu=superusuario_no_menu)

    def portas_de_lavrar(grupo: str) -> list[dict]:
        """As portas de um módulo, do mesmo registro do botão Novo: quem vê uma vê a outra."""
        nav = nav_da_tela(papel=app.extensions["usuario_papel"]())
        return next((g["itens"] for g in nav["novo"] if g["grupo"] == grupo), [])

    @app.context_processor
    def contexto_da_casca():
        uid = session.get("user_id")
        if not uid:
            return {}
        escala = escala_de(db, uid)
        return {"cg_escala": escala, "cg_zoom": ESCALAS[escala], "cg_escalas": tuple(ESCALAS),
                "cg_colunas_recolhidas": colunas_recolhidas(db, uid),
                "timbre_na_tela": request.endpoint in NAV.TELAS_COM_TIMBRE,
                "e_o_titular": _e_o_titular(),
                "nav_da_tela": nav_da_tela, "portas_de_lavrar": portas_de_lavrar,
                "protocolo_em_atendimento": _em_atendimento}
