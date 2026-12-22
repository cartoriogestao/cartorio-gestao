"""Telas e webhook do Balcao WhatsApp.

GET/POST /whatsapp/webhook — teste local e reenvio da caixa-postal.
  Sem login. CSRF isento. Em producao o inbound NAO chega direto aqui:
  o SERVIDOR do Cartorio Gestao nao expoe 8765 e nao roda tunel.

GET /whatsapp e as demais — mesmo login do resto do app.

A TELA DE CONVERSA (27/10/2026): `/whatsapp` e `/whatsapp/<id>` são a MESMA
tela, como num aplicativo — a lista à esquerda e a conversa em balões à
direita (`whatsapp_chat.html`). O `/novas` e o `/lista-parcial` só leem o
banco e devolvem o mesmo parcial da primeira carga: a tela mostra o que a
caixa-postal já trouxe, e nenhuma das duas fala com a Meta.

UM RELOGIO SO PARA A CASA INTEIRA: as rotas passam `db.now()`, o mesmo que
grava o resto do sistema.

O ATENDENTE COM IA, AS ETIQUETAS, O SETOR E O PAINEL (26/10/2026)
    /whatsapp/atendente — a configuracao do atendente (so o ADMIN grava) e o
    registro das respostas automaticas; /whatsapp/painel — o prazo por setor;
    na conversa, etiquetas, transferencia, assumir, passar para pessoa e
    devolver a IA. NENHUMA rota fala com a rede dentro de `db.transaction()`:
    o puxar busca fora e aplica dentro; o enviar monta, posta e grava.
"""
from __future__ import annotations

import re
import threading
from datetime import date, timedelta
from pathlib import Path

from flask import (abort, flash, jsonify, make_response, redirect, render_template, request,
                   send_file, url_for)

import agente_provedores as PROV
import papeis as PAP
import serventia as SERV
import tetos_de_entrada as TETO
import wa_atendente as ATENDENTE
import wa_balcao as WA
import wa_chamada as CHAMADA
import wa_conhecimento as CONHEC
import wa_contato as CONTATO
import wa_anexos as ANEXOS
import wa_fila as FILA
import wa_manual as MANUAL
import wa_pedido as PEDIDO
import wa_midia as MIDIA
import wa_modelos as MODELOS
import wa_puxar as PUXAR
import wa_rotina as ROTINA
import wa_schema as SCH
import wa_transcricao_local as LOCAL
from seguranca_web import PRATICA  # M2 (LX11): o AUDITOR vê e não grava
import wa_vigia as VIGIA


#: Quantas enviadas o `/novas` devolve com o estado da entrega (29/10/2026).
ENTREGAS_NO_NOVAS = 30

#: O cabeçalho que marca a resposta do `/whatsapp/lista-parcial` (o JS confere).
CABECALHO_DO_PARCIAL = "X-Wa-Parcial"

#: Quantos balões pendentes o `/novas` confere de uma vez (30/10/2026).
BALOES_PENDENTES_NO_NOVAS = 30

#: «id:estado» de um balão pendente, como o `whatsapp_chat.js` manda ao `/novas`.
BALAO_PENDENTE_VALIDO = re.compile(r"(\d{1,18}):([a-z]{2})")

#: O token que o navegador gera para cada envio (`whatsapp_chat.js`).
ENVIO_TOKEN_VALIDO = re.compile(r"[A-Za-z0-9-]{1,64}")


def registrar_rotas(app, db, login_required, roles_required, audit):
    """Pendura a fila do WhatsApp no app ja construido."""
    # O texto da entrega no balão sai da mesma regra do `/novas`.
    app.jinja_env.globals["wa_rotulo_da_entrega"] = WA.rotulo_da_entrega

    def _serventia() -> dict:
        return SERV.dados(db.get_settings)

    # Os rascunhos são o papel CAIXA_WHATSAPP do catálogo desde o LF06F; a
    # tela de Modelos os confere com os claros deles, e não com o boneco geral.
    app.extensions.setdefault("conferidores_de_modelo", {})[
        WA.TEXTOS.MODELO] = WA.TEXTOS.conferir
    import modelos_elementos as ELEM
    ELEM.CONFERIDORES[WA.TEXTOS.MODELO] = WA.TEXTOS.conferir

    def _con():
        return db.connect()

    def _quem() -> str:
        try:
            return app.extensions["usuario_nome"]() or ""
        except Exception:                               # noqa: BLE001
            return ""

    def _pasta() -> Path:
        return Path(app.config["DATA_DIR"])

    @app.route("/whatsapp/webhook", methods=["GET", "POST"])
    def whatsapp_webhook():
        """Callback da Cloud API. Sem login. CSRF isento neste endpoint.

        Producao: a Meta aponta para o worker na VPS (equipetextual.com.br), nao para aqui.
        Este POST so vale com X-Wa-Test (dev, e so da propria maquina) ou HMAC
        se app_secret gravado.
        """
        if request.method == "GET":
            modo = (request.args.get("hub.mode") or "").strip()
            token = (request.args.get("hub.verify_token") or "").strip()
            challenge = request.args.get("hub.challenge") or ""
            with _con() as con:
                esperado = WA.verify_token_salvo(con)
            if modo == "subscribe" and token and token == esperado:
                return challenge, 200, {"Content-Type": "text/plain; charset=utf-8"}
            abort(403)

        # O POST DE TESTE SÓ VALE DA PRÓPRIA MÁQUINA (LS02, 19/10/2026).
        #
        #   Sem `app_secret` gravado — e a casa não o grava, porque a entrada
        #   de verdade vem pela caixa-postal (`/whatsapp/puxar`) —, bastava o
        #   cabeçalho `X-Wa-Test: 1` para qualquer máquina da rede, SEM LOGIN,
        #   pôr na fila do balcão a conversa que quisesse, com o número e o
        #   nome que quisesse: a resposta do escrevente iria para o número de
        #   quem forjou. O teste de desenvolvimento roda no próprio servidor;
        #   é a mesma régua da ponte do CCN (`ccn_web.LOCAIS`).
        # O CORPO TEM TETO, E A RECUSA VEM ANTES DE LER (LX12, LS02 M5,
        # 19/10/2026). Esta rota não tem login, e o teto geral do app é de
        # 200 MB: qualquer máquina mandava 200 MB que o servidor lia inteiros
        # para a memória antes de o HMAC dizer não. A entrada da Meta é JSON
        # de poucos KB; 2 MB (`corpo_anonimo_bytes`) é folga de sobra. O
        # `Content-Length` declarado se recusa já; o corpo sem ele (chunked)
        # é cortado na leitura pelo `max_content_length` desta requisição.
        teto = TETO.valor("corpo_anonimo_bytes")
        if (request.content_length or 0) > teto:
            abort(413)
        request.max_content_length = teto
        header_teste = (request.headers.get("X-Wa-Test", "")
                        if request.remote_addr in ("127.0.0.1", "::1") else "")
        sig = request.headers.get("X-Hub-Signature-256", "")
        bruto = request.get_data(cache=True) or b""
        payload = request.get_json(silent=True)
        if payload is None:
            payload = {}
        with db.transaction() as con:
            if not WA.post_permitido(con, header_teste, bruto, sig):
                abort(403)
            resultado = WA.aplicar_entrada(con, payload,
                                           serventia=_serventia(),
                                           agora=db.now())
        try:
            audit("wa_entrada", "wa_conversa",
                  (resultado.get("conversa_ids") or [None])[0],
                  {"criadas": resultado.get("criadas"),
                   "repetidas": resultado.get("repetidas")})
        except Exception:                       # noqa: BLE001
            app.logger.exception(
                "a entrada do WhatsApp foi gravada, e a auditoria dela falhou")
        return ("", 200)

    def _filtro() -> dict:
        """A aba e os filtros pedidos. A aba que abre é «Sem responsável»."""
        aba = request.args.get("aba", "")
        # SEM O FILTRO «ETIQUETA» (segunda revisão do #73): as etiquetas saíram
        # da tela; os dados de `wa_etiqueta` ficam.
        return {"aba": aba if aba in dict(FILA.ABAS) else FILA.ABA_PADRAO,
                "setor": request.args.get("setor", ""),
                "vencidas": "1" if request.args.get("vencidas") == "1" else ""}

    def _lista(con, filtro: dict) -> tuple[list[dict], bool]:
        """As conversas da aba, filtradas NO BANCO, e se sobrou alguma além do
        limite das resolvidas. Cada linha leva a cor do setor e as iniciais."""
        linhas = FILA.listar(con, agora=db.now(), setor=filtro["setor"],
                             so_vencidas=bool(filtro["vencidas"]), aba=filtro["aba"],
                             usuario_id=app.extensions["usuario_id"]())
        ha_mais = len(linhas) > FILA.LIMITE_DAS_RESOLVIDAS
        linhas = linhas[:FILA.LIMITE_DAS_RESOLVIDAS]
        for r in linhas:
            r["cor_setor"] = FILA.cor_do_setor(r["setor"])
            r["iniciais"] = FILA.iniciais(r.get("nome"), r.get("wa_id"))
            r["iniciais_resp"] = (FILA.iniciais(r.get("responsavel_nome"))
                                  if r.get("responsavel_id") else "")
        return linhas, ha_mais

    def _contagens(con, filtro: dict) -> dict:
        return FILA.contar_por_aba(con, agora=db.now(),
                                   usuario_id=app.extensions["usuario_id"](),
                                   setor=filtro["setor"],
                                   so_vencidas=bool(filtro["vencidas"]))

    def _com_dias(mensagens: list[dict], dia_anterior: str = "") -> list[dict]:
        """Põe o separador de dia («hoje», «ontem», `dd/mm`) na mensagem em
        que o dia muda. `dia_anterior` é o da última que a tela já tem: o
        `/novas` não repete o separador do dia que já está na tela."""
        hoje = str(db.now())[:10]
        try:
            ontem = (date.fromisoformat(hoje) - timedelta(days=1)).isoformat()
        except ValueError:
            ontem = ""
        anterior = dia_anterior
        for m in mensagens:
            dia = str(m.get("criado_em") or "")[:10]
            m["separador"] = ""
            if dia and dia != anterior:
                m["separador"] = ("hoje" if dia == hoje else "ontem" if dia == ontem
                                  else f"{dia[8:10]}/{dia[5:7]}")
            anterior = dia or anterior
            m["pendente"] = _pendencia(m)
        return mensagens

    def _pendencia(m: dict) -> str:
        """O BALÃO QUE AINDA VAI MUDAR (30/10/2026): o arquivo que o cliente mandou
        ainda baixando, ou o áudio ainda sem transcrição. Duas letras, a do arquivo e
        a da transcrição, que dizem o que o balão mostra agora; vazio é balão pronto.
        Passadas as 24 h em que o atendente transcreve, nada mais vai chegar, e o
        navegador não precisa perguntar para sempre."""
        if m.get("direcao") != WA.DIR_IN:
            return ""
        baixando = bool(m.get("midia_id")) and not MIDIA.como_mostrar(m) and (
            m.get("midia_situacao") != SCH.MIDIA_ERRO)
        transcricao = m.get("transcricao")
        sem_texto = m.get("tipo") == "audio" and not transcricao
        if not (baixando or sem_texto):
            return ""
        agora = FILA._dt(db.now())
        if agora and str(m.get("criado_em") or "")[:19] < (
                agora - timedelta(hours=ATENDENTE.JANELA_HORAS)).strftime("%Y-%m-%dT%H:%M:%S"):
            return ""
        arquivo = "b" if baixando else "e" if m.get("midia_situacao") == SCH.MIDIA_ERRO else "a"
        return arquivo + ("x" if not sem_texto else "n" if transcricao is None else "v")

    def _da_lista(filtro: dict) -> dict:
        """O que o parcial da lista precisa além das linhas: o filtro só com o
        que foi escolhido (para os endereços não levarem `?setor=&vencidas=`),
        quantos filtros estão ligados e o dia de hoje (a hora sem a data)."""
        escolhido = {k: v for k, v in filtro.items() if v and k != "aba"}
        manter = dict(escolhido)
        if filtro["aba"] != FILA.ABA_PADRAO:
            manter["aba"] = filtro["aba"]
        return {"filtro": filtro, "hoje": str(db.now())[:10], "abas": FILA.ABAS,
                "filtros_ligados": len(escolhido), "filtros_url": escolhido,
                "filtro_url": manter, "limite_resolvidas": FILA.LIMITE_DAS_RESOLVIDAS}

    @app.route("/whatsapp")
    @login_required
    def whatsapp_lista():
        return _tela(None)

    # O ATALHO COM O ALERTA (27/10/2026): o botão flutuante de toda tela logada
    # (`_whatsapp_atalho.html`) mostra quantas conversas esperam resposta.
    # Fica fora da própria tela do WhatsApp, onde seria redundante e cobriria
    # a caixa de escrever, e só para quem pode abrir o `/whatsapp`.
    TELAS_SEM_ATALHO = frozenset({"whatsapp_lista", "whatsapp_conversa"})

    def _pode_abrir_o_whatsapp() -> bool:
        """A mesma régua da guarda do `before_request` (o módulo da tela, o
        papel e a função cadastrada de quem está logado)."""
        import modulos as MOD
        import modulos_ligados as MODLIG
        u = app.extensions["current_user"]()
        if not u:
            return False
        funcao = u["funcao"] if "funcao" in u.keys() else None
        return MODLIG.pode_entrar(db.get_setting, MOD.modulo_da_tela("whatsapp_lista"),
                                  u["role"], funcao)

    @app.context_processor
    def _atalho_do_whatsapp():
        """Devolve uma FUNÇÃO, e não a contagem (revisão do #74): o
        `_whatsapp_atalho.html` a chama, e a contagem só roda quando o
        `base.html` desenha o atalho — nunca nos parciais, no `/novas` nem na
        lista que a tela pede a cada poucos segundos."""
        def wa_atalho():
            try:
                if (not app.extensions["usuario_id"]()
                        or not _pode_abrir_o_whatsapp()):
                    return None
                if request.endpoint in TELAS_SEM_ATALHO:
                    # O AVISO DE MENSAGEM NOVA VALE AQUI TAMBÉM (29/10/2026):
                    # sem o atalho, e sem contar — o JS pergunta sozinho.
                    return {"escondido": True}
                with _con() as con:
                    n = FILA.nao_respondidas(con, usuario_id=app.extensions["usuario_id"]())
                return FILA.rotulo_do_atalho(n)
            except Exception:                           # noqa: BLE001
                # uma contagem nunca derruba a tela: o atalho some, e o log diz
                app.logger.exception("o atalho do WhatsApp não conseguiu contar")
                return None
        return {"wa_atalho": wa_atalho}

    @app.route("/whatsapp/nao-respondidas")
    @login_required
    def whatsapp_nao_respondidas():
        """O número do alerta do atalho. SÓ LÊ, e nunca fala com a Meta. É
        pergunta automática: não renova a sessão (`app.py`)."""
        with _con() as con:
            n = FILA.nao_respondidas(con, usuario_id=app.extensions["usuario_id"]())
            ultima = FILA.ultima_entrada(con, usuario_id=app.extensions["usuario_id"]())
        resposta = FILA.rotulo_do_atalho(n)
        # A ÚLTIMA MENSAGEM DE CLIENTE (29/10/2026): é por ela que o navegador
        # sabe que chegou coisa nova e avisa pelo Windows (`whatsapp_atalho.js`).
        resposta["ultima"] = ultima
        return jsonify(resposta)

    @app.route("/whatsapp/chamadas.json")
    @login_required
    def whatsapp_chamadas():
        """Quem está esperando resposta de pessoa e chama quem está logado
        (`wa_chamada`). SÓ LÊ, e é pergunta automática: não renova a sessão. Quem
        não abre o WhatsApp ou só confere (auditor) não é chamado."""
        usuario = app.extensions["current_user"]()
        if not _pode_abrir_o_whatsapp() or not PAP.equivale_a(usuario, PRATICA):
            return jsonify(chamadas=[])
        with _con() as con:
            todas = CHAMADA.pendentes(con, agora=db.now())
        return jsonify(chamadas=CHAMADA.da_pessoa(todas, app.extensions["usuario_id"]()))

    @app.route("/whatsapp/lista-parcial")
    @login_required
    def whatsapp_lista_parcial():
        """A lista desenhada de novo, com os mesmos filtros. SÓ LÊ.

        O cabeçalho `X-Wa-Parcial` diz ao JS que veio a lista, e não outra
        página: a do login também é HTML, e não pode ir parar dentro da lista
        (revisão do #72)."""
        VIGIA.marcar_tela_aberta()
        bruto = (request.args.get("aberta") or "").strip()
        with _con() as con:
            linhas, ha_mais = _lista(con, _filtro())
        resposta = make_response(render_template(
            "_whatsapp_lista.html", linhas=linhas, ha_mais=ha_mais,
            aberta=int(bruto) if bruto.isdigit() else None, **_da_lista(_filtro())))
        resposta.headers[CABECALHO_DO_PARCIAL] = "lista"
        return resposta

    @app.route("/whatsapp/painel")
    @login_required
    def whatsapp_painel():
        with _con() as con:
            p = FILA.painel(con, agora=db.now())
            hoje = ATENDENTE.resumo_do_dia(con, agora=db.now())
            ia = ATENDENTE.configuracao(con)
        return render_template("whatsapp_painel.html", p=p, hoje=hoje, ia=ia)

    @app.route("/whatsapp/atendente", methods=["GET", "POST"])
    @login_required
    def whatsapp_atendente():
        """O atendente com IA: ver é de todos; gravar é só do ADMIN — é ele que
        liga a resposta automática e aprova o texto-base (26/10/2026)."""
        if request.method == "POST":
            if app.extensions["usuario_papel"]() != "ADMIN":
                abort(403)
            try:
                with db.transaction() as con:
                    avisos = ATENDENTE.gravar_configuracao(
                        con, request.form, por=_quem(), agora=db.now())
            except ATENDENTE.AtendenteErro as erro:
                flash(str(erro), "danger")
                return redirect(url_for("whatsapp_atendente"))
            audit("wa_atendente_config", "wa_config", None,
                  {"ia_ligada": request.form.get("ia_ligada") == "1",
                   "ia_escrevente": request.form.get("ia_escrevente") == "1",
                   "ler_documento": request.form.get("ler_documento") == "1",
                   "audio_ligado": request.form.get("audio_ligado") == "1"})
            for aviso in avisos:
                flash(aviso, "warning")
            flash("Configuração do atendente guardada.", "success")
            return redirect(url_for("whatsapp_atendente"))
        return _tela_do_atendente()

    def _tela_do_atendente(ensaio: dict | None = None, ensaio_texto: str = "",
                           ensaio_conversa: bool = False):
        with _con() as con:
            ia = ATENDENTE.configuracao(con)
            linhas = ATENDENTE.registros(con, limite=100)
            hoje = ATENDENTE.resumo_do_dia(con, agora=db.now())
            por_que = ATENDENTE.por_que_passou(con, agora=db.now())
            pedidos = PEDIDO.abertos(con)
            pode_enviar = WA.pode_enviar_meta(con)
            rotina = ROTINA.config(con)
            manual = MANUAL.config(con)
            dono_do_balcao = WA.ler_config(con, SCH.CHAVE_DONO_DO_BALCAO)
        pessoas = [u for u in db.list_users(active_only=True) if not u.get("eh_robo")]
        return render_template(
            "whatsapp_atendente.html", ia=ia, linhas=linhas, hoje=hoje,
            manual=manual, manual_padrao=MANUAL.PADRAO,
            pessoas=pessoas, dono_do_balcao=dono_do_balcao,
            valores_sugeridos=MANUAL.VALORES_SUGERIDOS,
            pode_enviar=pode_enviar,
            # SÓ O NOME E SE HÁ CHAVE: nenhum pedaço da chave chega ao HTML
            # desta tela, que todo login vê.
            provedores=[{"id": p["id"], "nome": p["nome"], "tem_chave": p["tem_chave"]}
                        for p in PROV.catalogo_para_tela(_pasta())],
            transcricao=LOCAL.situacao(_pasta()), escolhas_de_transcricao=LOCAL.ESCOLHAS,
            motivo_para_nao_ligar=LOCAL.pode_ligar(_pasta(), ia["audio_conferencia"]),
            rotina=rotina, texto_fora_padrao=ROTINA.TEXTO_FORA_PADRAO,
            vigia_padrao=ROTINA.VIGIA_PADRAO_S, encerrar_padrao=ROTINA.ENCERRAR_PADRAO_DIAS,
            rotulos=ATENDENTE.ROTULO_DO_CASO, exemplo=ATENDENTE.TEXTO_BASE_EXEMPLO,
            tentativas=ATENDENTE.TENTATIVAS_POR_DIA,
            por_que=por_que, pedidos=pedidos, panorama=CONHEC.panorama(),
            ensaio=ensaio, ensaio_conversa=ensaio_conversa,
            ensaio_texto=ensaio_texto or ATENDENTE.PERGUNTAS_DE_EXEMPLO,
            limite_do_ensaio=ATENDENTE.LINHAS_DO_ENSAIO,
            pode_ensaiar=app.extensions["usuario_papel"]() in ("ADMIN", "MANAGER"),
            e_admin=app.extensions["usuario_papel"]() == "ADMIN")

    @app.route("/whatsapp/pedido/<int:pedido_id>/feito", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_pedido_feito(pedido_id: int):
        """O escrevente marcou o pedido como feito. A conversa continua com a IA."""
        with db.transaction() as con:
            ok = PEDIDO.concluir(con, pedido_id, por=_quem(), quando=db.now())
            if ok:
                # 02/12/2026: o aviso que insistia na tela do escrevente sai junto
                import wa_cobranca as COBRANCA
                from bd_nativo import banco
                feito = banco(con).um("SELECT * FROM wa_pedido WHERE id=%s", (int(pedido_id),))
                if feito:
                    COBRANCA.encerrar_aviso_do_pedido(
                        con, dict(feito), agora=db.now(),
                        motivo=f"o escrevente marcou feito ({_quem()})")
        if ok:
            audit("wa_pedido_feito", "wa_pedido", pedido_id, {})
            flash("Pedido marcado como feito. O ato, se houver, segue no atendimento.",
                  "success")
        else:
            flash("Esse pedido já estava feito ou não existe.", "warning")
        volta = (request.form.get("volta") or "").strip()
        if volta.isdigit():
            return redirect(url_for("whatsapp_conversa", conversa_id=int(volta)))
        return redirect(url_for("whatsapp_atendente") + "#pedidos")

    def _volta_do_pedido(pedido_id: int):
        volta = (request.form.get("volta") or "").strip()
        if volta.isdigit():
            return redirect(url_for("whatsapp_conversa", conversa_id=int(volta)))
        return redirect(url_for("whatsapp_atendente") + "#pedidos")

    @app.route("/whatsapp/pedido/<int:pedido_id>/protocolo", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_pedido_protocolo(pedido_id: int):
        """O escrevente liga o pedido ao protocolo do Caixa que abriu (15/11/2026).
        A IA passa a ver a situação pública dele. Número vazio desfaz o vínculo."""
        try:
            with db.transaction() as con:
                r = PEDIDO.vincular_protocolo(con, pedido_id, request.form.get("numero"),
                                              por=_quem(), quando=db.now())
        except PEDIDO.PedidoErro as erro:
            flash(str(erro), "danger")
            return _volta_do_pedido(pedido_id)
        audit("wa_pedido_protocolo", "wa_pedido", pedido_id,
              {"protocolo_id": r["protocolo_id"]})
        flash(f"Pedido ligado ao protocolo {r['numero']}." if r["numero"]
              else "O pedido não está mais ligado a protocolo.", "success")
        return _volta_do_pedido(pedido_id)

    @app.route("/whatsapp/midia/<int:mensagem_id>/anexar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_midia_anexar(mensagem_id: int):
        """Leva uma CÓPIA do arquivo do cliente à tarefa ou ao protocolo do pedido."""
        pedido = str(request.form.get("pedido_id") or "")
        if not pedido.isdigit():
            abort(400)
        try:
            r = ANEXOS.anexar(db, mensagem_id, int(pedido),
                              destino=str(request.form.get("destino") or ""),
                              usuario_id=int(app.extensions["current_user"]()["id"]),
                              raiz=app.extensions["archive_root"](), agora=db.now())
        except ANEXOS.AnexoErro as erro:
            flash(str(erro), "danger")
            return _volta_do_pedido(int(pedido))
        audit("wa_midia_anexada", "wa_mensagem", mensagem_id,
              {"pedido_id": int(pedido), "destino": r["destino"], "anexo_id": r["anexo_id"]})
        flash(f"«{r['nome']}» anexado " + ("à tarefa do pedido." if r["destino"] == "tarefa"
              else f"ao protocolo {r['protocolo']}."), "success")
        return _volta_do_pedido(int(pedido))

    def _volta_da_transcricao():
        return redirect(url_for("whatsapp_atendente") + "#transcricao")

    @app.route("/whatsapp/transcricao/onde", methods=["POST"])
    @login_required
    def whatsapp_transcricao_onde():
        """Onde o áudio se transcreve (30/10/2026, `wa_transcricao_local`). Só do ADMIN."""
        if app.extensions["usuario_papel"]() != "ADMIN":
            abort(403)
        onde = (request.form.get("onde") or "").strip()
        try:
            with db.transaction() as con:
                ATENDENTE.escolher_onde_transcrever(con, onde, pasta_de_dados=_pasta())
        except ATENDENTE.AtendenteErro as erro:
            flash(str(erro), "danger")
            return _volta_da_transcricao()
        audit("wa_transcricao_onde", "wa_config", None, {"onde": onde})
        flash(f"Os áudios passam a ser transcritos em: {LOCAL.ESCOLHAS[onde]}.", "success")
        return _volta_da_transcricao()

    @app.route("/whatsapp/transcricao/baixar", methods=["POST"])
    @login_required
    def whatsapp_transcricao_baixar():
        """Solta o download do modelo, que roda sozinho. Só do ADMIN."""
        if app.extensions["usuario_papel"]() != "ADMIN":
            abort(403)
        try:
            LOCAL.iniciar_download(_pasta())
        except LOCAL.TranscricaoLocalErro as erro:
            flash(str(erro), "danger")
            return _volta_da_transcricao()
        audit("wa_transcricao_download", "wa_config", None, {"modelo": LOCAL.MODELO})
        flash("O download começou e roda sozinho. Volte a esta tela para ver quando terminar.",
              "success")
        return _volta_da_transcricao()

    @app.route("/whatsapp/transcricao/conferir", methods=["POST"])
    @login_required
    def whatsapp_transcricao_conferir():
        """A conferência antes de ligar. Espera o áudio, e por isso pode levar minutos."""
        if app.extensions["usuario_papel"]() != "ADMIN":
            abort(403)
        arquivo = request.files.get("audio")
        audio = arquivo.read(LOCAL.TETO_DE_BYTES + 1) if arquivo else b""
        conferencia = LOCAL.conferir(_pasta(), audio, arquivo.mimetype if arquivo else "",
                                     agora=db.now(), por=_quem())
        with db.transaction() as con:
            ATENDENTE.guardar_conferencia(con, conferencia)
        audit("wa_transcricao_conferencia", "wa_config", None,
              {"ok": conferencia["ok"], "memoria_livre_mb": conferencia["memoria_livre_mb"],
               "segundos": conferencia["segundos"], "trabalho_s": conferencia["trabalho_s"]})
        flash(LOCAL.recado_da_conferencia(conferencia),
              "success" if conferencia["ok"] else "danger")
        return _volta_da_transcricao()

    @app.route("/whatsapp/atendente/rodar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_atendente_rodar():
        r = ATENDENTE.rodada(db, pasta_de_dados=_pasta(),
                             limite=ATENDENTE.CONVERSAS_NA_TELA)
        audit("wa_atendente_rodada", "wa_conversa", None,
              {"audios": r.get("audios"), "conversas": len(r.get("conversas") or [])})
        if r.get("desligado"):
            flash("O atendente e a transcrição estão desligados. Nada foi feito.",
                  "warning")
        else:
            flash(f"Atendente: {len(r.get('conversas') or [])} conversa(s) "
                  f"atendida(s), {r.get('audios') or 0} áudio(s) transcrito(s).",
                  "success")
        return redirect(url_for("whatsapp_lista"))

    @app.route("/whatsapp/atendente/ensaio", methods=["POST"])
    @login_required
    @roles_required("ADMIN", "MANAGER")
    def whatsapp_atendente_ensaio():
        """O ENSAIO (30/10/2026): mostra o que a IA faria, com o texto-base gravado. NÃO
        ENVIA E NÃO GRAVA EM CONVERSA NENHUMA. Fala com o provedor, fora de transação, e
        conta no uso e no teto de IA. A auditoria leva só a contagem, sem o texto."""
        texto = request.form.get("perguntas") or ""
        alternada = request.form.get("conversa") == "1"
        with _con() as con:
            cfg = ATENDENTE.configuracao(con)
        r = ATENDENTE.ensaiar(db, cfg, texto, agora=db.now(), pasta_de_dados=_pasta(),
                              conversa_alternada=alternada)
        audit("wa_atendente_ensaio", "wa_config", None, {"mensagens": len(r["resultados"])})
        return _tela_do_atendente(ensaio=r, ensaio_texto=texto, ensaio_conversa=alternada)

    @app.route("/whatsapp/balcao", methods=["POST"])
    @login_required
    def whatsapp_balcao_config():
        """A ROTINA DO BALCÃO (29/10/2026): a busca do vigia, o horário, o aviso de
        fora do horário, as respostas prontas e o encerramento da conversa
        parada. Gravar é só do ADMIN, como o resto da configuração do WhatsApp."""
        if app.extensions["usuario_papel"]() != "ADMIN":
            abort(403)
        try:
            with db.transaction() as con:
                avisos = ROTINA.gravar(con, request.form)
        except ROTINA.RotinaErro as erro:
            flash(f"Nada foi guardado: {erro}", "danger")
            return redirect(url_for("whatsapp_atendente") + "#balcao")
        audit("wa_balcao_config", "wa_config", None,
              {"vigia_segundos": request.form.get("vigia_segundos", ""),
               "fora_ligado": request.form.get("fora_ligado") == "1",
               "encerrar_dias": request.form.get("encerrar_dias", "")})
        for aviso in avisos:
            flash(aviso, "warning")
        flash("Rotina do balcão guardada.", "success")
        return redirect(url_for("whatsapp_atendente") + "#balcao")

    def _mensagem(mensagem_id: int) -> dict:
        with _con() as con:
            from bd_nativo import banco
            m = banco(con).um("SELECT * FROM wa_mensagem WHERE id=%s", (int(mensagem_id),))
        if not m:
            abort(404)
        return dict(m)

    @app.route("/whatsapp/midia/<int:mensagem_id>")
    @login_required
    def whatsapp_midia(mensagem_id: int):
        """O ARQUIVO DA CONVERSA (29/10/2026): a foto, o PDF, o áudio e o vídeo
        abrem na tela; o resto baixa (`wa_midia.MOSTRA_NA_TELA`, a razão de
        `arquivo_visivel`). `?baixar=1` baixa sempre. A guarda é a do módulo:
        quem não abre o WhatsApp recebe 404, pelo `before_request`."""
        if not _pode_abrir_o_whatsapp():
            abort(404)
        m = _mensagem(mensagem_id)
        caminho = Path(m.get("arquivo_caminho") or "")
        if not m.get("arquivo_caminho") or not caminho.is_file():
            abort(404)
        mime, em_linha = MIDIA.tipo_para_servir(m)
        baixar = request.args.get("baixar") == "1" or not em_linha
        audit("wa_midia_aberta", "wa_mensagem", int(mensagem_id),
              {"conversa_id": m.get("conversa_id"), "baixou": baixar})
        resposta = send_file(caminho, mimetype=mime, as_attachment=baixar,
                             download_name=m.get("arquivo_nome") or caminho.name,
                             max_age=0)
        # Os MESMOS cabeçalhos de quem mostra anexo (`arquivo_visivel`): nada de
        # adivinhar o tipo, e nenhum script na página servida.
        import arquivo_visivel as ARQVIS
        for chave, valor in ARQVIS.cabecalhos_para_mostrar().items():
            resposta.headers[chave] = valor
        return resposta

    @app.route("/whatsapp/midia/<int:mensagem_id>/tentar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_midia_tentar(mensagem_id: int):
        """O arquivo que não baixou volta à fila do vigia."""
        m = _mensagem(mensagem_id)
        with db.transaction() as con:
            voltou = MIDIA.tentar_de_novo(con, mensagem_id)
        flash("O arquivo volta a ser baixado em alguns segundos." if voltou
              else "Este arquivo não estava com erro.", "success" if voltou else "info")
        return redirect(url_for("whatsapp_conversa", conversa_id=int(m["conversa_id"])))

    ARQUIVO_FORA_DA_JANELA = (
        "Não enviado: passaram 24 horas da última mensagem do cliente, e a Meta não "
        "entrega arquivo fora da janela (código 131047). A legenda, se havia, ficou no "
        "rascunho; reabra com o modelo e mande o arquivo de novo quando o cliente "
        "responder.")

    @app.route("/whatsapp/<int:conversa_id>/arquivo", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_enviar_arquivo(conversa_id: int):
        """MANDAR UM ARQUIVO AO CLIENTE (29/10/2026): foto, PDF, documento,
        planilha, áudio ou vídeo, com legenda. Guardar (a casa fica com a cópia
        do que mandou), subir à Meta e mandar — a rede fora da transação — e
        gravar a saída com o arquivo, para o balão mostrá-lo."""
        enviado = request.files.get("arquivo")
        legenda = (request.form.get("legenda") or "").strip()
        if not enviado or not enviado.filename:
            flash("Escolha o arquivo.", "warning")
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        dados = enviado.read(MIDIA.TETO_DE_BYTES + 1)
        nome = Path(enviado.filename).name
        salvo = None
        try:
            if len(dados) > MIDIA.TETO_DE_BYTES:
                raise MIDIA.MidiaErro("O arquivo passa de 25 MB.")
            tipo, mime = MIDIA.conferir_envio(nome, len(dados))
            with _con() as con:
                d = WA.conversa(con, conversa_id)
                if not d:
                    abort(404)
                fora = MODELOS.conversa_fora_da_janela(con, conversa_id, db.now())
                token = WA.ler_config(con, SCH.CHAVE_TOKEN)
                phone = WA.ler_config(con, SCH.CHAVE_PHONE)
            if fora:
                # 02/12/2026: como o texto, o arquivo fora da janela a Meta aceita e
                # recusa depois. Nada sobe nem se guarda; a legenda vai ao rascunho.
                if legenda:
                    _guardar_no_rascunho(conversa_id, legenda)
                raise WA.EnvioErro(ARQUIVO_FORA_DA_JANELA)
            salvo = MIDIA.guardar(MIDIA.pasta_do_mes(app.extensions["archive_root"](),
                                                     db.now()), nome, dados)
            midia_id = MIDIA.subir(token, phone, dados, mime, salvo["nome"])
            with _con() as con:
                pedido = MIDIA.montar_envio(con, d["wa_id"], tipo, midia_id,
                                            legenda=legenda, nome=salvo["nome"])
            meta_id = WA.postar_envio(pedido)
            with db.transaction() as con:
                WA.gravar_saida(con, conversa_id, legenda, meta_id, autor=_quem(),
                                agora=db.now(), tipo=tipo,
                                arquivo={**salvo, "mime": mime})
                FILA.escrevente_entrou(con, conversa_id, por=_quem(), quando=db.now())
        except (MIDIA.MidiaErro, WA.EnvioErro) as erro:
            # O que não saiu não fica guardado como se tivesse saído.
            if salvo and salvo.get("novo"):
                Path(salvo["caminho"]).unlink(missing_ok=True)
            flash(str(erro), "danger")
            if "131047" in str(erro):
                flash("Passaram as 24 horas da última mensagem do cliente: a Meta só "
                      "aceita um modelo aprovado. Use «Reabrir com o modelo».", "warning")
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        audit("wa_enviar_arquivo", "wa_conversa", conversa_id,
              {"tipo": tipo, "bytes": salvo["bytes"], "sha256": salvo["sha256"]})
        flash(f"Arquivo «{salvo['nome']}» enviado no WhatsApp.", "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/config", methods=["GET", "POST"])
    @login_required
    def whatsapp_config():
        if request.method == "POST":
            # GRAVAR É SÓ DO ADMIN (LS01, 19/10/2026); ver a tela segue de todos.
            # Esta tela grava o token da Meta e a `caixa_url` — e o «puxar»
            # manda o segredo da caixa-postal, como `Bearer`, para a URL que
            # estiver gravada. Aberta a qualquer login, o balcão trocava a URL
            # pela de fora e o próximo «puxar» entregava o segredo; trocava o
            # token e as respostas aos clientes saíam pela conta de outro. É a
            # regra de `configuracoes_central`: credencial de central, só ADMIN.
            if app.extensions["usuario_papel"]() != "ADMIN":
                abort(403)
            try:
                with db.transaction() as con:
                    # OS MODELOS DA META PRIMEIRO (27/10/2026): eles conferem
                    # tudo antes de gravar, e a recusa desfaz a transação antes
                    # de o token ir ao cofre.
                    MODELOS.gravar_tela(con, request.form)
                    WA.gravar_tela_config(con, request.form)
            except MODELOS.ModeloRecusado as erro:
                flash(f"Nada foi guardado: {erro}", "danger")
                return redirect(url_for("whatsapp_config"))
            audit("wa_config", "wa_config", None,
                  {"ok": True,
                   "modelos_aprovados": request.form.get(SCH.CHAVE_MODELOS_APROVADOS) == "1",
                   "um_a_um": [q for q in MODELOS.ORDEM
                               if request.form.get(f"aprovado_{q}") == "1"]})
            flash("Configuracao do WhatsApp guardada. O token nao aparece no log.",
                  "success")
            return redirect(url_for("whatsapp_config"))
        with _con() as con:
            cfg = WA.config_para_tela(con)
            modelos = MODELOS.config_para_tela(con, _serventia())
        return render_template("whatsapp_config.html", cfg=cfg, modelos=modelos,
                               SCH=SCH,
                               e_admin=app.extensions["usuario_papel"]() == "ADMIN")

    @app.route("/whatsapp/puxar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_puxar():
        # A REDE FORA DA TRANSAÇÃO (26/10/2026): busca com a conexão de
        # leitura, e só a aplicação abre a transação de escrita.
        with _con() as con:
            achado = PUXAR.buscar_pendentes(con)
        if achado.get("ok"):
            with db.transaction() as con:
                r = PUXAR.aplicar_itens(con, achado["itens"],
                                        serventia=_serventia(), agora=db.now())
            # A CONFIRMAÇÃO À CAIXA-POSTAL (27/10/2026) depois de aplicar e fora
            # da transação: o ack também é rede.
            with _con() as con:
                PUXAR.confirmar(con, r.get("ids"))
        else:
            r = achado
        audit("wa_puxar", "wa_conversa", None,
              {"ok": r.get("ok"), "aplicadas": r.get("aplicadas")})
        if r.get("ok"):
            flash(
                f"Caixa-postal: {r.get('aplicadas') or 0} nova(s), "
                f"{r.get('repetidas') or 0} ja vista(s).",
                "success")
            # O ATENDENTE RODA DEPOIS, FORA DA TRANSAÇÃO, e com poucas
            # conversas: quem clicou espera a tela, e o resto fica para a
            # rodada seguinte. Desligado, não faz nada.
            atendeu = ATENDENTE.rodada(db, pasta_de_dados=_pasta(),
                                       limite=ATENDENTE.CONVERSAS_NA_TELA)
            if not atendeu.get("desligado") and (
                    atendeu.get("conversas") or atendeu.get("audios")):
                flash(f"Atendente: {len(atendeu.get('conversas') or [])} "
                      f"conversa(s) atendida(s), {atendeu.get('audios') or 0} "
                      "áudio(s) transcrito(s).", "success")
        else:
            flash(
                "Nao puxei a caixa-postal: "
                f"{r.get('motivo') or 'falhou'}. "
                "Cole https://equipetextual.com.br/pendentes em Configuracao.",
                "danger")
        return redirect(url_for("whatsapp_lista"))

    def _vista(d: dict, historico: bool) -> dict:
        """A VISTA DA CONVERSA RETOMADA (27/10/2026). Com `atendimento_desde_id`,
        a vista curta mostra só o atendimento atual e conta o que ficou oculto;
        com `historico`, mostra tudo e marca onde o atendimento foi retomado.
        Sem `atendimento_desde_id`, mostra tudo, como antes. Nada se apaga."""
        todas = d["mensagens"]
        desde = int(d.get("atendimento_desde_id") or 0)
        retomadas = [e for e in d.get("eventos") or []
                     if e.get("tipo") == FILA.EV_RETOMADA]
        quando = str((retomadas[-1].get("quando") if retomadas else "") or "")
        vista = {"desde": desde, "historico": historico, "ocultas": 0,
                 "retomada_em": f"{quando[8:10]}/{quando[5:7]}" if quando else "",
                 # o /novas parte do maior id da conversa, MESMO OCULTO: depois
                 # de um «Reativar», a tela vazia não puxa o histórico de volta
                 "ultimo": max([int(m["id"]) for m in todas] or [0]),
                 "todas": todas}
        if not desde:
            return vista
        vista["ocultas"] = sum(1 for m in todas if int(m["id"]) < desde)
        if historico:
            primeira = next((m for m in todas if int(m["id"]) >= desde), None)
            if primeira:
                primeira["retomada"], primeira["retomada_em"] = True, vista["retomada_em"]
        else:
            d["mensagens"] = [m for m in todas if int(m["id"]) >= desde]
        return vista

    def _tela(conversa_id: int | None):
        """A tela única: a lista e, se houver, a conversa aberta."""
        filtro = _filtro()
        d = janela = vista = None
        usuarios: list = []
        with _con() as con:
            linhas, ha_mais = _lista(con, filtro)
            contagens = _contagens(con, filtro)
            busca_automatica = PUXAR.busca_automatica_ligada(con)
            cfg = WA.config_para_tela(con)
            ia = ATENDENTE.configuracao(con)
            pode = WA.pode_enviar_meta(con)
            rotina = ROTINA.config(con)
            if conversa_id is not None:
                d = WA.conversa(con, conversa_id)
                if not d:
                    abort(404)
                d["eventos"] = FILA.eventos(con, conversa_id)
                d["setor"] = FILA.setor_valido(d.get("setor")) or SCH.SETOR_PADRAO
                d["modo"] = d.get("modo") or SCH.MODO_IA
                d["registros"] = ATENDENTE.registros(con, conversa_id=conversa_id,
                                                     limite=20)
                d["cor_setor"] = FILA.cor_do_setor(d["setor"])
                # QUEM É (29/10/2026): a Meta não manda a foto do cliente; o
                # que a casa tem é o cartão de firma e o protocolo com o
                # mesmo telefone (`wa_contato`).
                d["contato"] = CONTATO.quem_e(con, d.get("wa_id"))
                d["pedidos"] = PEDIDO.da_conversa(con, conversa_id)
                # 15/11/2026: os arquivos do cliente, para o escrevente levar à tarefa
                # ou ao protocolo do pedido (`wa_anexos`)
                d["arquivos"] = ANEXOS.da_conversa(con, conversa_id)
                d["iniciais"] = FILA.iniciais(d.get("nome"), d.get("wa_id"))
                vista = _vista(d, request.args.get("historico") == "1")
                d["sugestao_na_caixa"] = WA.sugestao_visivel(con, conversa_id, d.get("sugestao"))
                _com_dias(d["mensagens"])
                usuarios = FILA.usuarios_ativos(con)
                # A JANELA DE 24 H (27/10/2026): passada ela, a Meta recusa o
                # texto livre, e o caminho é o modelo de retomar.
                # a janela conta a última mensagem do cliente, MESMO OCULTA
                # 02/12/2026: o «retomar» vale com a marca um a um, sem o geral.
                janela = {"fora": MODELOS.fora_da_janela(vista["todas"], db.now()),
                          "ligado": MODELOS.aprovado(con, MODELOS.RETOMAR),
                          "falta": MODELOS.falta_para_enviar(con, _serventia(),
                                                             MODELOS.RETOMAR),
                          "modelo": MODELOS.nome_do_modelo(con, MODELOS.RETOMAR)}
        return render_template("whatsapp_chat.html", linhas=linhas, cfg=cfg, ia=ia,
                               setores=SCH.SETORES,
                               ha_mais=ha_mais, contagens=contagens,
                               busca_automatica=busca_automatica, vista=vista,
                               **_da_lista(filtro), aberta=conversa_id, c=d,
                               pode_enviar=pode, usuarios=usuarios,
                               janela=janela, rotina=rotina,
                               usuario_id=app.extensions["usuario_id"](),
                               respostas=rotina["respostas"],
                               aceitos_no_envio=", ".join(sorted(MIDIA.ENVIO_POR_EXTENSAO)),
                               como_mostrar=MIDIA.como_mostrar,
                               rotulos_evento=FILA.ROTULO_DO_EVENTO,
                               rotulos_caso=ATENDENTE.ROTULO_DO_CASO)

    @app.route("/whatsapp/<int:conversa_id>")
    @login_required
    def whatsapp_conversa(conversa_id: int):
        return _tela(conversa_id)

    @app.route("/whatsapp/<int:conversa_id>/novas")
    @login_required
    def whatsapp_novas(conversa_id: int):
        """SÓ AS MENSAGENS NOVAS, desenhadas pelo mesmo parcial da primeira
        carga, e o estado da conversa. SÓ LÊ O BANCO: nunca fala com a Meta nem
        com a caixa-postal — quem traz a mensagem é o «puxar» ou a automação."""
        # A TELA ESTÁ ABERTA (30/10/2026): a busca do vigia fica mais atenta.
        VIGIA.marcar_tela_aberta()
        bruto = (request.args.get("depois") or "").strip()
        depois = int(bruto) if bruto.isdigit() else 0
        # O BALÃO QUE MUDOU (30/10/2026): a tela diz quais balões dela estão pendentes
        # e em que estado, e cada aba recebe de volta o que mudou desde o que ela mostra.
        pendentes = {}
        for pedido in (request.args.get("pendentes") or "").split(",")[:BALOES_PENDENTES_NO_NOVAS]:
            achado = BALAO_PENDENTE_VALIDO.fullmatch(pedido)
            if achado:
                pendentes[int(achado.group(1))] = achado.group(2)
        # UMA CONEXÃO SÓ, E SEM LER A CONVERSA INTEIRA (30/10/2026).
        with _con() as con:
            d = WA.cabecalho_da_conversa(con, conversa_id)
            if not d:
                abort(404)
            # O ATENDIMENTO ATUAL É O PISO (27/10/2026): fora da vista do histórico,
            # nada de antes de `atendimento_desde_id` volta à tela — nem com
            # `depois=0`, nem depois de um «Reativar».
            desde = int(d.get("atendimento_desde_id") or 0)
            piso = depois
            if desde and request.args.get("historico") != "1":
                piso = max(depois, desde - 1)
            novas = WA.mensagens_depois(con, conversa_id, piso)
            # o dia da última mensagem que a tela tem; com o piso subido, ela não
            # tem nenhuma do atendimento atual, e o primeiro balão leva o seu dia
            dia_anterior = (WA.dia_da_mensagem(con, conversa_id, depois)
                            if novas and piso == depois else "")
            enviadas = WA.ultimas_enviadas(con, conversa_id, ENTREGAS_NO_NOVAS)
            ultima = WA.ultima_do_cliente(con, conversa_id)
            sugestao = WA.sugestao_visivel(con, conversa_id, d.get("sugestao"))
            conferidas = (WA.mensagens_por_ids(con, conversa_id, list(pendentes))
                          if pendentes else [])
        novas = _com_dias(novas, dia_anterior)
        html = (render_template("_whatsapp_baloes.html", mensagens=novas,
                                como_mostrar=MIDIA.como_mostrar) if novas else "")
        # A ENTREGA AO VIVO (29/10/2026): o estado das últimas enviadas, pronto
        # pelo `rotulo_da_entrega`, para o JS atualizar os balões que já estão
        # na tela.
        entregas = [{"id": int(m["id"]), "token": m.get("envio_token") or "",
                     **WA.rotulo_da_entrega(m.get("entrega"), m.get("entrega_erro"))}
                    for m in enviadas]
        resposta = {"html": html, "entregas": entregas,
                    "ultimo": max([depois] + [int(m["id"]) for m in novas]),
                    "status": d.get("status") or "",
                    "modo": d.get("modo") or SCH.MODO_IA,
                    "sugestao": sugestao,
                    "janela_fora": MODELOS.fora_da_janela(ultima, db.now())}
        baloes = []
        for m in conferidas:
            m["pendente"] = _pendencia(m)
            if m["pendente"] != pendentes[int(m["id"])]:
                baloes.append({"id": int(m["id"]), "html": render_template(
                    "_whatsapp_baloes.html", mensagens=[m], como_mostrar=MIDIA.como_mostrar)})
        if baloes:
            resposta["baloes"] = baloes
        return jsonify(resposta)

    @app.route("/whatsapp/<int:conversa_id>/reativar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_reativar(conversa_id: int):
        """«REATIVAR CONVERSA» (27/10/2026): a resolvida volta aberta sem esperar o
        cliente. A mesma regra da entrada (`FILA.retomar`): os 7 dias do
        responsável e o histórico oculto, que começa no próximo id — a tela abre
        vazia, com o «Ver histórico», e a próxima mensagem já aparece. Não é o
        «Reabrir com o modelo», que é a janela de 24 h da Meta."""
        with db.transaction() as con:
            d = WA.conversa(con, conversa_id)
            if not d:
                abort(404)
            if d.get("status") != SCH.RESOLVIDA:
                flash("Esta conversa não está resolvida: não há o que reativar.",
                      "warning")
                return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
            proximo = max([int(m["id"]) for m in d["mensagens"]] or [0]) + 1
            r = FILA.retomar(con, d, desde_id=proximo, quando=db.now(), por=_quem(),
                             motivo="reativada pela tela")
        audit("wa_reativar", "wa_conversa", conversa_id,
              {"saiu_o_responsavel": r["saiu_o_responsavel"]})
        flash("Conversa reativada. O atendimento anterior está em «Ver histórico».",
              "success")
        if r["saiu_o_responsavel"]:
            flash(f"Ela voltou sem responsável: estava resolvida havia mais de "
                  f"{FILA.DIAS_COM_O_MESMO_RESPONSAVEL} dias.", "warning")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    def _na_conversa(conversa_id: int, acao, auditoria: str, detalhe=None):
        """Faz `acao(con)` na transação; ValueError vira aviso na tela."""
        try:
            with db.transaction() as con:
                if not WA.conversa(con, conversa_id):
                    abort(404)
                acao(con)
        except ValueError as erro:
            flash(str(erro), "danger")
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        audit(auditoria, "wa_conversa", conversa_id, detalhe)
        return None

    @app.route("/whatsapp/<int:conversa_id>/detalhes", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_detalhes(conversa_id: int):
        """O «OK» DA JANELINHA DE DETALHES (segunda revisão do #73, 27/10/2026):
        setor, responsável e «Usa IA» de uma vez. Compara com o BANCO e aplica
        só o que mudou, pelas funções de sempre — `FILA.transferir` (sem nota),
        `FILA.passar_para_pessoa` e `FILA.devolver_a_ia` —, com a auditoria
        com os nomes de sempre. Nada mudou: volta sem gravar."""
        setor = FILA.setor_valido(request.form.get("setor", ""))
        bruto = (request.form.get("responsavel_id") or "").strip()
        responsavel = int(bruto) if bruto.isdigit() else None
        usa_ia = request.form.get("usa_ia") == "1"
        feitas: list[tuple[str, dict | None]] = []
        try:
            with db.transaction() as con:
                c = WA.conversa(con, conversa_id)
                if not c:
                    abort(404)
                setor_antes = FILA.setor_valido(c.get("setor")) or SCH.SETOR_PADRAO
                setor = setor or setor_antes
                resp_antes = c.get("responsavel_id")
                resp_antes = int(resp_antes) if resp_antes else None
                ia_antes = (c.get("modo") or SCH.MODO_IA) != SCH.MODO_PESSOA
                if setor != setor_antes or responsavel != resp_antes:
                    FILA.transferir(con, conversa_id, setor, responsavel_id=responsavel,
                                    por=_quem(), nota="", quando=db.now())
                    feitas.append(("wa_transferir",
                                   {"setor": setor, "responsavel_id": responsavel}))
                if usa_ia != ia_antes:
                    if usa_ia:
                        FILA.devolver_a_ia(con, conversa_id, por=_quem(), quando=db.now())
                        feitas.append(("wa_devolver", None))
                    else:
                        FILA.passar_para_pessoa(con, conversa_id, setor=setor,
                                                motivo="passada pela tela",
                                                por=_quem(), quando=db.now())
                        feitas.append(("wa_passar", None))
        except ValueError as erro:
            flash(str(erro), "danger")
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        if not feitas:
            flash("Nada mudou.", "info")
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        for acao, detalhe in feitas:
            audit(acao, "wa_conversa", conversa_id, detalhe)
        flash("Detalhes da conversa atualizados.", "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/etiqueta", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_etiqueta(conversa_id: int):
        etiqueta = request.form.get("etiqueta", "")
        tirar = request.form.get("acao") == "tirar"
        if not FILA.normalizar_etiqueta(etiqueta):
            flash("Escreva a etiqueta.", "warning")
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

        def acao(con):
            if tirar:
                FILA.tirar_etiqueta(con, conversa_id, etiqueta, por=_quem(),
                                    quando=db.now())
            else:
                FILA.por_etiqueta(con, conversa_id, etiqueta, por=_quem(),
                                  quando=db.now())
        volta = _na_conversa(conversa_id, acao, "wa_etiqueta",
                             {"etiqueta": FILA.normalizar_etiqueta(etiqueta),
                              "tirar": tirar})
        return volta or redirect(url_for("whatsapp_conversa",
                                         conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/transferir", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_transferir(conversa_id: int):
        bruto = (request.form.get("responsavel_id") or "").strip()
        responsavel = int(bruto) if bruto.isdigit() else None
        setor = request.form.get("setor", "")

        def acao(con):
            FILA.transferir(con, conversa_id, setor, responsavel_id=responsavel,
                            por=_quem(), nota=request.form.get("nota", ""),
                            quando=db.now())
        volta = _na_conversa(conversa_id, acao, "wa_transferir",
                             {"setor": setor, "responsavel_id": responsavel})
        if volta:
            return volta
        flash(f"Conversa transferida para {FILA.nome_do_setor(setor)}.", "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/assumir", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_assumir(conversa_id: int):
        uid = app.extensions["usuario_id"]()

        def acao(con):
            FILA.assumir(con, conversa_id, uid, por=_quem(), quando=db.now())
            FILA.escrevente_entrou(con, conversa_id, por=_quem(), quando=db.now())
        volta = _na_conversa(conversa_id, acao, "wa_assumir", None)
        return volta or redirect(url_for("whatsapp_conversa",
                                         conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/passar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_passar(conversa_id: int):
        volta = _na_conversa(
            conversa_id, lambda con: FILA.passar_para_pessoa(
                con, conversa_id, setor=request.form.get("setor", ""),
                motivo=request.form.get("motivo", "") or "passada pela tela",
                por=_quem(), quando=db.now()),
            "wa_passar", None)
        if volta:
            return volta
        flash("A IA não responde mais nesta conversa até alguém a devolver.",
              "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/devolver", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_devolver(conversa_id: int):
        volta = _na_conversa(
            conversa_id, lambda con: FILA.devolver_a_ia(
                con, conversa_id, por=_quem(), quando=db.now()),
            "wa_devolver", None)
        if volta:
            return volta
        flash("Conversa devolvida ao atendente com IA (se ele estiver ligado).",
              "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/rascunho", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_salvar_rascunho(conversa_id: int):
        texto = (request.form.get("rascunho") or "").strip()
        with db.transaction() as con:
            if not WA.conversa(con, conversa_id):
                abort(404)
            WA.salvar_rascunho(con, conversa_id, texto, agora=db.now())
        audit("wa_rascunho", "wa_conversa", conversa_id, None)
        flash("Rascunho guardado. Nao foi enviado ao WhatsApp.", "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    # O TOKEN EM CURSO (30/10/2026): o «tentar de novo» de uma resposta perdida
    # pode chegar com o primeiro POST ainda falando com a Graph. Nada está gravado,
    # e sem esta trava a mensagem sairia duas vezes. O servidor é um processo só.
    tokens_em_curso: set[tuple[int, str]] = set()
    trava_dos_tokens = threading.Lock()

    def _enviar_em_json(conversa_id: int):
        """O ENVIO DA FILA DA TELA (30/10/2026): o mesmo caminho, montar lendo,
        postar fora da transação e gravar, com JSON no lugar do `flash`. Não
        guarda rascunho: a fila manda uma mensagem atrás da outra, e o texto vem
        do pedido."""
        token = request.form.get("envio_token") or ""
        if not ENVIO_TOKEN_VALIDO.fullmatch(token):
            return jsonify({"ok": False, "motivo": "Envio recusado: identificador inválido."}), 400
        texto = (request.form.get("rascunho") or "").strip()
        if not texto:
            return jsonify({"ok": False, "token": token, "motivo": "Escreva a mensagem."}), 400
        chave = (conversa_id, token)
        with trava_dos_tokens:
            if chave in tokens_em_curso:
                return jsonify({"ok": False, "token": token, "em_curso": True,
                                "motivo": "A mensagem ainda está indo."}), 409
            tokens_em_curso.add(chave)
        try:
            with _con() as con:
                d = WA.cabecalho_da_conversa(con, conversa_id)
                if not d:
                    abort(404)
                gravada = WA.mensagem_por_token(con, conversa_id, token)
                fora = not gravada and MODELOS.conversa_fora_da_janela(con, conversa_id,
                                                                       db.now())
                pedido = None if gravada or fora else WA.montar_envio(con, d["wa_id"], texto)
            if fora:
                # 02/12/2026: fora da janela a Meta aceita o pedido e recusa depois,
                # pelo aviso de entrega; o texto se perdia no «não entregue». Agora
                # nada vai à rede, e o texto fica no rascunho para depois do retomar.
                _guardar_no_rascunho(conversa_id, texto)
                raise WA.EnvioErro(MODELOS.FORA_DA_JANELA)
            if gravada:
                return jsonify({"ok": True, "id": int(gravada["id"]), "token": token,
                                **WA.rotulo_da_entrega(gravada.get("entrega"),
                                                       gravada.get("entrega_erro"))})
            meta_id = WA.postar_envio(pedido)
            with db.transaction() as con:
                mid = WA.gravar_saida(con, conversa_id, texto, meta_id, autor=_quem(),
                                      agora=db.now(), envio_token=token)
                FILA.escrevente_entrou(con, conversa_id, por=_quem(), quando=db.now())
        except WA.EnvioErro as e:
            texto = e.texto
            return jsonify({"ok": False, "token": token, "erro": texto,
                            **WA.recusa_do_envio(texto)}), 422
        finally:
            with trava_dos_tokens:
                tokens_em_curso.discard(chave)
        audit("wa_enviar", "wa_conversa", conversa_id, {"ok": True})
        return jsonify({"ok": True, "id": mid, "token": token, **WA.rotulo_da_entrega("", "")})

    def _guardar_no_rascunho(conversa_id: int, texto: str) -> None:
        """Junta o texto que não pôde sair ao rascunho da conversa. ESCREVE.
        O que já estava lá fica, e o mesmo texto não entra duas vezes."""
        with db.transaction() as con:
            d = WA.conversa(con, conversa_id) or {}
            antes = (d.get("rascunho") or "").strip()
            novo = texto if not antes else (antes if texto in antes else f"{antes}\n\n{texto}")
            WA.salvar_rascunho(con, conversa_id, novo, agora=db.now())

    @app.route("/whatsapp/<int:conversa_id>/enviar", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_enviar(conversa_id: int):
        if "application/json" in (request.headers.get("Accept") or ""):
            return _enviar_em_json(conversa_id)
        # MONTAR, POSTAR E GRAVAR (26/10/2026): o POST na Graph ficava dentro
        # da transação, com a trava de escrita da casa presa até oito segundos.
        #
        # O TEXTO DA CAIXA (27/10/2026): a tela de conversa manda o que está
        # escrito, no campo `rascunho` (o mesmo do «guardar rascunho», que
        # usa o mesmo formulário). Ele é guardado como rascunho, numa transação
        # só dele, e daí em diante o caminho é o de sempre. Sem o campo, envia
        # o rascunho guardado, como antes.
        if "rascunho" in request.form:
            escrito = (request.form.get("rascunho") or "").strip()
            if not escrito:
                flash("Escreva a mensagem.", "warning")
                return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
            with db.transaction() as con:
                if not WA.conversa(con, conversa_id):
                    abort(404)
                WA.salvar_rascunho(con, conversa_id, escrito, agora=db.now())
        try:
            with _con() as con:
                d = WA.conversa(con, conversa_id)
                if not d:
                    abort(404)
                texto = (d.get("rascunho") or "").strip()
                if not texto:
                    raise WA.EnvioErro("Nao ha rascunho para enviar.")
                if MODELOS.conversa_fora_da_janela(con, conversa_id, db.now()):
                    raise WA.EnvioErro(MODELOS.FORA_DA_JANELA)    # nada vai à rede
                pedido = WA.montar_envio(con, d["wa_id"], texto)
            meta_id = WA.postar_envio(pedido)
            with db.transaction() as con:
                WA.gravar_saida(con, conversa_id, texto, meta_id, autor=_quem(),
                                agora=db.now())
                FILA.escrevente_entrou(con, conversa_id, por=_quem(), quando=db.now())
        except WA.EnvioErro as e:
            flash(str(e), "danger")
            if "131047" in str(e):
                # A Meta recusou por janela de 24 h vencida: o caminho é o modelo.
                with _con() as con:
                    falta = MODELOS.falta_para_enviar(con, _serventia(), MODELOS.RETOMAR)
                flash("Passaram as 24 horas da última mensagem do cliente: a Meta só "
                      "aceita um modelo aprovado. "
                      + ("Use «Reabrir com o modelo» e, quando o cliente responder, envie "
                         "o rascunho." if not falta else
                         f"O modelo de retomar ainda não pode sair: {falta}."), "warning")
            # Sem o `, 400`: redirecionamento com status 400 o navegador não
            # segue, e o balcão via a página «Redirecting…» (27/10/2026).
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        audit("wa_enviar", "wa_conversa", conversa_id, {"ok": True})
        flash("Mensagem enviada no WhatsApp.", "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/reabrir", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_reabrir(conversa_id: int):
        """REABRIR COM O MODELO (27/10/2026): fora da janela de 24 h, manda o
        `cartorio_retomar_atendimento` — só o nome do cartório. A resposta de
        verdade (o rascunho) vai em texto livre depois que o cliente responder,
        porque é a resposta dele que reabre a janela. Montar (lê), postar (rede,
        FORA da transação) e gravar."""
        try:
            with _con() as con:
                d = WA.conversa(con, conversa_id)
                if not d:
                    abort(404)
                falta = MODELOS.falta_para_enviar(con, _serventia(), MODELOS.RETOMAR)
                if falta:
                    raise MODELOS.ModeloRecusado(f"Não dá para reabrir: {falta}.")
                pedido = MODELOS.montar_envio_modelo(
                    con, d["wa_id"], MODELOS.RETOMAR,
                    [MODELOS.nome_no_modelo(con, _serventia())])
            meta_id = WA.postar_envio(pedido)
            with db.transaction() as con:
                WA.gravar_saida(con, conversa_id, pedido["texto"], meta_id,
                                autor=_quem(), agora=db.now(), tipo="modelo")
                FILA.escrevente_entrou(con, conversa_id, por=_quem(), quando=db.now())
        except WA.EnvioErro as e:
            flash(str(e), "danger")
            # Sem o `, 400`, pelo mesmo motivo do envio: o navegador não segue.
            return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))
        audit("wa_reabrir_modelo", "wa_conversa", conversa_id,
              {"ok": True, "modelo": pedido["modelo"]})
        flash("Modelo de retomar enviado. Quando o cliente responder, a janela de 24 h "
              "reabre e o rascunho pode ser enviado.", "success")
        return redirect(url_for("whatsapp_conversa", conversa_id=conversa_id))

    @app.route("/whatsapp/<int:conversa_id>/resolver", methods=["POST"])
    @login_required
    @roles_required(*PRATICA)
    def whatsapp_resolver(conversa_id: int):
        with db.transaction() as con:
            if not WA.conversa(con, conversa_id):
                abort(404)
            WA.resolver(con, conversa_id, agora=db.now())
        audit("wa_resolver", "wa_conversa", conversa_id, None)
        flash("Conversa marcada como resolvida.", "success")
        return redirect(url_for("whatsapp_lista"))
