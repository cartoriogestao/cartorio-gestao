"""A TELA «MEU DIA» DO REGISTRO CIVIL — fatia 1, «Ver» (22/12/2026). SÓ LÊ.

O cálculo mora em `meu_dia.py`, com o porquê de cada regra. Aqui só a porta:

- `/meu-dia` abre para o oficial (ADMIN, e o TI que equivale a ele) e para o
  escrevente cujo login esteja na chave `meu_dia_rcpn_usuarios`. A chave nasce
  vazia: para os escreventes a tela está DESLIGADA até o oficial dizer para quem.
- O oficial escolhe de quem ver (`?pessoa=<id>`, ou a casa inteira); o
  escrevente vê só o próprio, e o parâmetro dele é ignorado.
- Não há POST: nenhum botão grava, envia ou dá baixa. Cada item leva à tela
  onde isso já se faz hoje.
"""
from __future__ import annotations

from datetime import date

from flask import abort, render_template, request

import meu_dia as MD


def registrar_rotas(app, db, login_required, roles_required, audit, fmt_date=str):
    current_user = app.extensions["current_user"]

    @app.route("/meu-dia")
    @login_required
    def meu_dia():
        """O que nasceu dos atos do RCPN e ainda falta, por pessoa. SÓ LÊ."""
        u = current_user()
        papel, login, uid = u["role"], u["username"], int(u["id"])
        hoje = date.today()
        with db.connect() as con:
            if not MD.pode_abrir(con, papel=papel, login=login):
                abort(403)
            oficial = MD.ve_os_outros(papel)
            pessoa: int | None = uid
            if oficial:
                escolha = (request.args.get("pessoa") or "todos").strip()
                pessoa = int(escolha) if escolha.isdigit() else None
            dia = MD.montar(con, hoje, usuario_id=pessoa)
            habilitados = sorted(MD.habilitados(con)) if oficial else []
        nome_da_pessoa = ""
        if pessoa is not None:
            nome_da_pessoa = (dia["pessoas"].get(pessoa) or {}).get("nome") or (
                u.get("full_name") if pessoa == uid else f"usuário {pessoa}")
        lista_pessoas = sorted(((k, v) for k, v in dia["pessoas"].items() if k is not None),
                               key=lambda kv: str(kv[1]["nome"]))
        return render_template(
            "meu_dia.html", dia=dia, lista_pessoas=lista_pessoas, oficial=oficial, pessoa=pessoa,
            nome_da_pessoa=nome_da_pessoa, eu=uid, habilitados=habilitados,
            anterior_util=MD.dia_anterior_util(hoje), hoje=hoje,
            HOJE=MD.HOJE, ANTERIOR=MD.ANTERIOR, EXTRA=MD.EXTRAORDINARIO,
            chave=MD.CHAVE_DOS_HABILITADOS)
