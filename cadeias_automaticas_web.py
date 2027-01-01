"""A faixa das cadeias automáticas no alto de toda tela (A006). Só LÊ.

Mora no `base.html` e no `base_novo.html` pela razão da faixa da gratuidade:
ligada tela a tela, a próxima tela nasceria sem ela. Quem calcula é
`cadeias_automaticas.aviso`; aqui só se decide QUEM vê e se guarda a conta por
um minuto — ela é a mesma para todos, e a TI abre dezenas de telas por hora.

OCULTAR E MOSTRAR CADA CADEIA PELA TELA (30/12/2026, pedido do oficial).
    Em /admin/cadeias-faixa o administrador, o gerente e a TI escondem ou
    voltam a mostrar, na faixa, os elos de cada cadeia (CNIB, CENSEC,
    Constrijud). A escolha fica em `settings` (`cadeias_faixa_ocultas`), o
    depósito de configuração da casa, e cada troca vai para a auditoria com
    quem, quando, como era, como ficou e o motivo. Sem configuração, todas aparecem.
    Só a faixa muda: `cadeias_automaticas.aviso` e `elos_parados`, as rotinas
    e as demais telas de cada cadeia continuam como estavam.
"""
from __future__ import annotations

import json
import time
from datetime import datetime

from flask import abort, flash, redirect, render_template, request, session, url_for

import cadeias_automaticas as CA
import papeis as PAP
from bd_nativo import banco
from gratuidade_comprovante_web import _uma_vez_por_requisicao

#: Por quantos segundos a conta vale. A faixa some até um minuto depois de a
#: cadeia voltar — e não a cada tela, que pagaria a conta toda vez.
GUARDA_S = 60
VAZIO = {"cadeias_aviso": None}

#: A chave em `settings`: lista JSON das cadeias ocultas na faixa, ex. ["CNIB"].
#: Ausente ou vazia = todas as cadeias aparecem (o comportamento de sempre).
CHAVE_OCULTAS = "cadeias_faixa_ocultas"
#: Quem mexe na tela: administrador (e o oficial), gerente e TI (que equivale ao ADMIN).
QUEM_CONFIGURA = ("ADMIN", "MANAGER")


def cadeias_conhecidas() -> tuple[str, ...]:
    return tuple(CA.ROTULO_DA_CADEIA)


def ler_ocultas(db) -> frozenset[str]:
    """As cadeias que a faixa não mostra hoje. Sem configuração, nenhuma."""
    try:
        bruto = db.get_setting(CHAVE_OCULTAS, "") or ""
        lista = json.loads(bruto) if bruto.strip() else []
    except Exception:                                   # noqa: BLE001 — configuração ruim não derruba tela
        return frozenset()
    if not isinstance(lista, list):
        return frozenset()
    return frozenset(str(c).strip().upper() for c in lista if str(c).strip())


def gravar_ocultas(db, ocultas) -> None:
    db.set_settings({CHAVE_OCULTAS: json.dumps(sorted(set(ocultas)), ensure_ascii=False)})


def filtrar_aviso_da_faixa(aviso: dict | None, ocultas) -> dict | None:
    """O aviso da faixa sem os elos das cadeias ocultas. Não altera o recebido."""
    if not aviso or not ocultas:
        return aviso
    elos = [e for e in aviso.get("elos") or []
            if str(e.get("cadeia") or "").upper() not in ocultas]
    return {"quantos": len(elos), "elos": elos,
            "vermelho": any(e.get("vermelho") for e in elos)}


def registrar_rotas(app, db, login_required, roles_required, audit, fmt_date=str):
    guardado: dict = {"em": 0.0, "aviso": None}

    def _conta() -> dict:
        if time.monotonic() - guardado["em"] < GUARDA_S and guardado["aviso"] is not None:
            return guardado["aviso"]
        aviso = CA.aviso(db.connect, datetime.now())   # noqa: DTZ005 — relógio da casa
        guardado.update(em=time.monotonic(), aviso=aviso)
        return aviso

    app.extensions["cadeias_automaticas_esquecer"] = lambda: guardado.update(em=0.0, aviso=None)

    @app.context_processor
    def _cadeias_aviso() -> dict:
        try:
            onde = request.endpoint or ""
        except RuntimeError:
            return VAZIO
        if not session.get("user_id") or onde in ("static", "login", "logout"):
            return VAZIO

        def calcular() -> dict:
            try:
                with db.connect() as con:
                    quem = banco(con).um("SELECT role FROM users WHERE id = %s",
                                         (session.get("user_id"),)) or {}
                if not PAP.equivale_a(quem, *CA.QUEM_VE):
                    return VAZIO
                aviso = filtrar_aviso_da_faixa(_conta(), ler_ocultas(db))
            except Exception:                           # noqa: BLE001 — tela não cai por aviso
                return VAZIO
            return {"cadeias_aviso": aviso if aviso["quantos"] else None}
        return _uma_vez_por_requisicao("_cg_cadeias_aviso", calcular)

    def _tela():
        ocultas = ler_ocultas(db)
        linhas = [{"cadeia": c, "rotulo": CA.ROTULO_DA_CADEIA[c], "oculta": c in ocultas}
                  for c in cadeias_conhecidas()]
        return render_template("admin_cadeias_faixa.html", linhas=linhas)

    @app.route("/admin/cadeias-faixa")
    @login_required
    @roles_required(*QUEM_CONFIGURA)
    def admin_cadeias_faixa():
        return _tela()

    @app.route("/admin/cadeias-faixa", methods=["POST"])
    @login_required
    @roles_required(*QUEM_CONFIGURA)
    def admin_cadeias_faixa_gravar():
        cadeia = (request.form.get("cadeia") or "").strip().upper()
        acao = (request.form.get("acao") or "").strip().lower()
        motivo = " ".join((request.form.get("motivo") or "").split())[:500]
        if cadeia not in cadeias_conhecidas() or acao not in ("ocultar", "mostrar"):
            abort(400)
        if not motivo:
            flash("Informe o motivo para ocultar ou mostrar a cadeia na faixa.", "danger")
            return redirect(url_for("admin_cadeias_faixa"))
        antes = ler_ocultas(db)
        depois = set(antes)
        if acao == "ocultar":
            depois.add(cadeia)
        else:
            depois.discard(cadeia)
        if depois == set(antes):
            flash("Nada mudou: a cadeia já estava assim na faixa.", "info")
            return redirect(url_for("admin_cadeias_faixa"))
        gravar_ocultas(db, depois)
        guardado.update(em=0.0, aviso=None)
        audit("CADEIAS_FAIXA_OCULTAR" if acao == "ocultar" else "CADEIAS_FAIXA_MOSTRAR",
              "settings", None,
              {"chave": CHAVE_OCULTAS, "cadeia": cadeia,
               "antes": sorted(antes), "depois": sorted(depois), "motivo": motivo})
        rotulo = CA.ROTULO_DA_CADEIA[cadeia]
        flash(f"{rotulo}: " + ("oculta na faixa do alto das telas." if acao == "ocultar"
                               else "volta a aparecer na faixa do alto das telas."), "success")
        return redirect(url_for("admin_cadeias_faixa"))
