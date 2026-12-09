"""As telas do que a CENPROT manda — a fila do balcão.

Ordem do oficial em 02/09/2026: *«pode seguir na construção»*.

**MÓDULO PRÓPRIO, e não mais um pedaço de `atribuicoes_web`.** Aquele arquivo
já passa de quatro mil e quinhentas linhas e serve as telas das quatro
atribuições; este serve **uma integração**, com a sua fila e a sua
configuração. É a razão pela qual `nucleo_web` também nasceu à parte.

**UMA PORTA NO MENU, E AS ESPÉCIES EM ABAS.** São cinco coisas que chegam da
Central — anuência, pedido de certidão, pedido de cancelamento, decisão
judicial e pedido de protesto —, e cinco itens de menu fariam o Protesto
passar de seis para onze numa coluna. É a lição das firmas: *«reconhecimento e
reconhecer firma estão injustificadamente separados»*.

**O NOME DAS ROTAS COMEÇA COM `protesto`, E ISSO NÃO É ESTILO.** A guarda de
módulo do sistema inteiro pergunta a `modulos.modulo_da_tela(request.endpoint)`
de que módulo é a tela, e ela decide pelo prefixo. Rota que fugisse do prefixo
**ficaria de fora do alcance do Protesto** — aberta a todos no dia em que o
oficial fechasse o módulo, sem ninguém ver.

**DECIDIR E ENVIAR SÃO DOIS BOTÕES**, e o domínio é quem recusa. A tela só
oferece o que cabe; quem recusa por dever é `cenprot_pendencias`.
"""
from __future__ import annotations

import base64
import json
import logging
import sqlite3

from flask import Response, flash, redirect, render_template, request, url_for

import cenprot_api as API
import cenprot_conferencia as CONF
import cenprot_pendencias as PEND
import centrais_cred as CENTCRED
import cn_schema as CN
import protesto_cenprot as PCEN
import selo_robo as SR
from seguranca_web import numero_digitado

# QUEM ENTRA. É o mesmo trio das outras telas do Protesto — a guarda de
# alcance do módulo vem antes, no `before_request`, e é ela que decide se o
# Protesto abre para o balcão ou só para o oficial.
QUEM_OPERA = ("ADMIN", "MANAGER", "USER")

# QUEM CONFIGURA E QUEM MANDA. **Enviar muda coisa na Central** — aprova
# anuência, orça certidão, cancela protesto —, e por isso não é do balcão.
# É a mesma separação da ajuda do Claude: consultar abre, configurar não.
#
# 21/10/2026 — ORDEM DO OFICIAL: «dar acesso às escreventes operarem todo o
# protesto, em especial operar as API, CRA etc.». Era ("ADMIN", "MANAGER"); o
# balcão passou a enviar. Quem decide se o Protesto é do balcão continua sendo
# o alcance do módulo (`modulos_ligados`), que vem antes desta guarda.
QUEM_ENVIA = ("ADMIN", "MANAGER", "USER")

# O QUE VOLTA COMO FRASE, E NAO COMO HTTP 500 — e **o teste de tela me pegou
# sem a terceira**. A falta de credencial estoura `centrais_cred.
# CredencialError`, que nao e nem `PendenciaError` nem `CenprotError`: a rota
# nao a apanhava, e o escrevente levava um 500 por nao ter configurado a
# senha. **Erro de regra nao e HTTP 500** — a regra da casa, quebrada por mim
# em cinco rotas de uma vez.
#
# **E HA DUAS CLASSES COM O MESMO NOME NESTA CASA**, o que torna a lista mais
# necessaria ainda: `cenprot_api.CenprotError` e `RuntimeError` (falha de
# transporte) e `protesto_cenprot.CenprotError` e `ValueError` (regra do
# arquivo). Quem apanhar uma achando que apanha a outra deixa passar a que
# importa — «a mesma palavra em dois lugares nao quer dizer a mesma coisa»,
# pela quinta vez.
RECUSAS_DO_BALCAO = (PEND.PendenciaError, API.CenprotError,
                     CENTCRED.CredencialError)


def registrar_rotas(app, db, login_required, roles_required, audit):
    """Pendura as telas da CENPROT no app já construído."""

    usuario_nome = app.extensions["usuario_nome"]

    def ambiente_pedido() -> str:
        """Qual ambiente a tela usa: **sempre PRODUÇÃO, desde 14/10/2026**.

        Ordem do oficial no primeiro dia do protesto no sistema: «tire a
        opção de funcionar na homologação, agora é tudo produção». Até 13/10
        a tela lia `ambiente` de `request.values` e caía na homologação por
        padrão; agora **o que vier no endereço ou no formulário não muda
        nada** — um favorito antigo com `?ambiente=HOMOLOGACAO` abre a
        produção, e não o ambiente de teste.
        """
        return CENTCRED.PRODUCAO

    def especie_pedida(padrao: str = CN.ANUENCIA) -> str:
        pedida = str(request.values.get("especie") or "").strip().upper()
        return pedida if pedida in CN.ESPECIES else padrao

    # ------------------------------------------------------------- a fila

    @app.route("/protesto/pendencias")
    @roles_required(*QUEM_OPERA)
    def protesto_pendencias_atalho():
        """Bookmark antigo — a tela mora em `/protesto/cenprot/pendencias`."""
        return redirect(url_for("protesto_pendencias", **request.args))

    @app.route("/protesto/cenprot/pendencias")
    @roles_required(*QUEM_OPERA)
    def protesto_pendencias():
        """O que a CENPROT mandou e ainda espera resposta.

        **A LISTA NÃO JULGA PRAZO**, e isso é a regra do módulo do Protesto
        inteiro: um zero aqui pode ser «nada chegou hoje» ou «ainda não
        baixei», e o sistema não tem como saber qual. Ela mostra o número **e
        a última baixa**, que é o que responde a diferença.
        """
        especie = especie_pedida()
        ambiente = ambiente_pedido()
        with db.connect() as con:
            fila = PEND.abertas(con, especie=especie, ambiente=ambiente)
            quadro = PEND.painel(con)
            decididas = PEND.decididas(con, especie, ambiente)
        return render_template(
            "protesto_pendencias.html",
            fila=fila, quadro=quadro, especie=especie, ambiente=ambiente,
            decididas=len(decididas),
            especies=[{"chave": e, "nome": CN.NOME_DA_ESPECIE[e]}
                      for e in CN.ESPECIES],
            so_baixa=(especie in PEND.ESPECIES_QUE_SO_SE_BAIXAM),
            tem_credencial=CENTCRED.tem(CENTCRED.CENPROT, ambiente),
            fora_de_uso=CENTCRED.fora_de_uso(CENTCRED.CENPROT),
            a_conferir=PEND.CODIGO_DO_CANCELAMENTO_A_CONFERIR)

    @app.route("/protesto/cenprot/pendencias/baixar", methods=["POST"])
    @roles_required(*QUEM_OPERA)
    def protesto_pendencias_baixar():
        """Traz da Central o que está pendente. **Não responde nada.**"""
        especie = especie_pedida()
        ambiente = ambiente_pedido()
        filtros: dict = {}
        inicio = str(request.values.get("inicio") or "").strip()
        fim = str(request.values.get("fim") or "").strip()
        # **CADA ESPÉCIE FILTRA COM O NOME DELA**, e os nomes são três
        # convenções diferentes na mesma API — quem monta o parâmetro é
        # `cenprot_api`, e não esta tela.
        if especie in (CN.ANUENCIA, CN.CERTIDAO, CN.CANCELAMENTO):
            filtros = {"inicio": inicio, "fim": fim}
        elif especie == CN.DECISAO_JUDICIAL:
            filtros = {"de": inicio, "ate": fim}
        elif especie == CN.PEDIDO_PROTESTO:
            filtros = {"data": inicio}
        try:
            r = PEND.baixar(db, especie, ambiente=ambiente,
                            quem=usuario_nome(), **filtros)
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencias",
                                    especie=especie, ambiente=ambiente))
        audit("cenprot_baixar", "cn_pendencias", None,
              {"especie": especie, "ambiente": ambiente, **r})
        # **TRÊS NÚMEROS, E NÃO UM.** Dizer «entraram 50» numa baixa em que 48
        # já estavam faria o balcão procurar 50 linhas novas.
        recado = (f"Vieram {r['vieram']}: {r['entraram']} nova(s) e "
                  f"{r['repetidas']} que já estavam.")
        if r["sem_titulo"]:
            recado += (f" {r['sem_titulo']} não casaram com título desta casa "
                       f"— olhe essas primeiro.")
        if r["sem_codigo"]:
            recado += (f" {r['sem_codigo']} vieram sem código e não entraram: "
                       f"sem ele não há como responder à Central.")
        flash(recado, "success" if r["entraram"] else "info")
        return redirect(url_for("protesto_pendencias",
                                especie=especie, ambiente=ambiente))

    # ------------------------------------------------------- uma pendência

    @app.route("/protesto/cenprot/pendencias/<int:pendencia_id>")
    @roles_required(*QUEM_OPERA)
    def protesto_pendencia(pendencia_id: int):
        """A ficha: o teor que a Central mandou, e o que se pode responder."""
        with db.connect() as con:
            p = PEND.uma(con, pendencia_id)
        if p is None:
            flash("Essa pendência não existe.", "warning")
            return redirect(url_for("protesto_pendencias"))
        # **O VALOR DA RETIRADA NÃO SE DIGITA: A CASA JÁ O CALCULA.** É
        # sugestão, e a tela diz de onde ela veio — a mesma regra da receita
        # de custas e da participação das partes na DOI.
        sugerida = {"centavos": None, "reais": "", "motivo": ""}
        if p["especie"] == CN.PEDIDO_PROTESTO:
            with db.connect() as con:
                sugerida = PEND.retirada_sugerida(con, p, hoje=db.now())
        elif p["especie"] in (CN.RENEGOCIACAO, CN.ANUENCIA):
            # A ANUÊNCIA TAMBÉM COTA PELA CUSTA DE CANCELAMENTO — ordem do
            # oficial em 13/10/2026: «são respondidas conforme tabela de
            # emolumentos, cota cada uma». O título está protestado e o credor
            # consentiu em cancelar; o `vl_custas` é o que custa cancelar.
            # Até aqui o campo vinha em branco, com «82,64» de exemplo.
            # **AQUI É A CUSTA DE CANCELAMENTO, E NÃO A RETIRADA.** São dois
            # números diferentes que a mesma função da casa devolve, e trocá-los
            # mandaria à Central um valor que o devedor paga.
            with db.connect() as con:
                sugerida = PEND.custa_de_cancelamento_sugerida(
                    con, p, hoje=db.now())
        pedido = None
        if p["especie"] == CN.CANCELAMENTO:
            # O PEDIDO CHEGA COM A ANUÊNCIA APROVADA E O VALOR DOS EMOLUMENTOS
            # (contrato, `/cancelamento/pedidos`): a tela os mostra ao lado da
            # cotação da tabela da casa, para quem vai lavrar conferir que é o
            # mesmo número que a casa informou — e leva à ficha já preparada.
            with db.connect() as con:
                sugerida = PEND.custa_de_cancelamento_sugerida(
                    con, p, hoje=db.now())
            teor = p.get("teor_aberto") or {}
            pedido = {
                "nr_anuencia": PEND._procurar(teor, "nr_anuencia"),
                "status": PEND._procurar(teor, "status"),
                "emolumentos": PEND._procurar(teor, "vl_emolumentos_cancelamento"),
            }
            fundamento = (
                f"Pedido de cancelamento nº {p['codigo']} recebido pela CENPROT"
                + (f", com a anuência nº {pedido['nr_anuencia']} do credor"
                   if pedido["nr_anuencia"] else "")
                + (f" ({pedido['status']})" if pedido["status"] else "")
                + (f"; emolumentos de R$ {pedido['emolumentos']}"
                   if pedido["emolumentos"] not in (None, "") else "")
                + ".")
            pedido["ficha"] = (url_for("protesto_titulo",
                                       titulo_id=p["titulo_id"],
                                       hipotese="ANUENCIA_CREDOR",
                                       # A anuência veio eletrônica, pela
                                       # Central (CN-MA art. 942, § 2º; CNN
                                       # art. 358): quem lança completa o
                                       # anuente.
                                       anuencia_autenticacao="ELETRONICA",
                                       fundamento=fundamento)
                               if p.get("titulo_id") else None)
        return render_template(
            "protesto_pendencia.html", p=p,
            nome_da_especie=CN.NOME_DA_ESPECIE.get(p["especie"], p["especie"]),
            so_baixa=(p["especie"] in PEND.ESPECIES_QUE_SO_SE_BAIXAM),
            teor_bonito=json.dumps(p["teor_aberto"], ensure_ascii=False,
                                   indent=2) if p["teor_aberto"] else p["teor"],
            retirada=sugerida, pedido=pedido,
            a_conferir=PEND.CODIGO_DO_CANCELAMENTO_A_CONFERIR)

    @app.route("/protesto/cenprot/pendencias/<int:pendencia_id>/decidir",
               methods=["POST"])
    @roles_required(*QUEM_ENVIA)
    def protesto_pendencia_decidir(pendencia_id: int):
        """Guarda a decisão do oficial. **NÃO MANDA NADA À CENTRAL.**"""
        with db.connect() as con:
            p = PEND.uma(con, pendencia_id)
        if p is None:
            flash("Essa pendência não existe.", "warning")
            return redirect(url_for("protesto_pendencias"))
        try:
            decisao = _decisao_do_formulario(p)
            with db.transaction() as con:
                PEND.decidir(con, pendencia_id, decisao=decisao,
                             quem=usuario_nome(), agora=db.now())
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencia",
                                    pendencia_id=pendencia_id))
        audit("cenprot_decidir", "cn_pendencias", pendencia_id,
              {"especie": p["especie"]})
        flash("Decisão gravada. Ela **ainda não subiu** — use «Enviar as "
              "decididas» na lista quando quiser mandar.", "success")
        return redirect(url_for("protesto_pendencia",
                                pendencia_id=pendencia_id))

    @app.route("/protesto/cenprot/pendencias/<int:pendencia_id>/titulo",
               methods=["POST"])
    @roles_required(*QUEM_OPERA)
    def protesto_pendencia_titulo(pendencia_id: int):
        """Dá entrada no título que veio no pedido de protesto. ESCREVE.

        Pedido do oficial, 27/10/2026: «chegou um título pela CENPROT. nossa
        integração funciona para receber direto pelo sistema?». O título nasce
        RECEBIDO; o apontamento é na ficha dele, como o de todo título.
        """
        try:
            with db.transaction() as con:
                r = PEND.cadastrar_titulo_do_pedido(
                    con, pendencia_id, agora=db.now(), usuario=usuario_nome(),
                    pasta_de_arquivos=app.extensions["archive_root"](),
                    mesmo_assim=request.values.get("mesmo_assim") == "1")
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencia",
                                    pendencia_id=pendencia_id))
        audit("PROTESTO_TITULO_NOVO", "pt_titulos", r["titulo_id"],
              {"origem": "pedido da CENPROT", "pendencia_id": pendencia_id,
               "anexos": r["anexos"]})
        flash(f"O título entrou (RECEBIDO), com {len(r['anexos'])} PDF(s) do "
              f"pedido anexado(s). Agora aponte-o na ficha — e depois devolva "
              f"o protocolo à CENPROT por esta mesma pendência.", "success")
        return redirect(url_for("protesto_titulo", titulo_id=r["titulo_id"]))

    @app.route("/protesto/cenprot/pendencias/<int:pendencia_id>/dispensar",
               methods=["POST"])
    @roles_required(*QUEM_ENVIA)
    def protesto_pendencia_dispensar(pendencia_id: int):
        """Tira da fila, com motivo escrito."""
        try:
            with db.transaction() as con:
                PEND.dispensar(con, pendencia_id,
                               motivo=str(request.values.get("motivo") or ""),
                               quem=usuario_nome(), agora=db.now())
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencia",
                                    pendencia_id=pendencia_id))
        audit("cenprot_dispensar", "cn_pendencias", pendencia_id, None)
        flash("Pendência dispensada, com o motivo registrado.", "success")
        return redirect(url_for("protesto_pendencias"))

    # ------------------------------------------------------------- enviar

    @app.route("/protesto/cenprot/pendencias/enviar", methods=["POST"])
    @roles_required(*QUEM_ENVIA)
    def protesto_pendencias_enviar():
        """Sobe à Central o que foi decidido. **ESCREVE NA CENTRAL.**"""
        especie = especie_pedida()
        ambiente = ambiente_pedido()
        try:
            r = PEND.enviar(db, especie, ambiente=ambiente,
                            quem=usuario_nome())
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencias",
                                    especie=especie, ambiente=ambiente))
        recusadas = r.get("recusadas") or []
        audit("cenprot_enviar", "cn_pendencias", None,
              {"especie": especie, "ambiente": ambiente,
               "enviadas": r["enviadas"], "recusadas": recusadas})
        if r["enviadas"]:
            flash(f"Subiram {r['enviadas']} à CENPROT ({ambiente.lower()}). A "
                  f"resposta dela ficou gravada em cada uma.", "success")
        if recusadas:
            flash(f"A CENPROT recusou {len(recusadas)} (pendência "
                  f"{', '.join(str(i) for i in recusadas)}). Elas continuam "
                  f"decididas, com a resposta da Central gravada: abra cada "
                  f"uma, decida de novo ou dispense com o motivo.", "danger")
        return redirect(url_for("protesto_pendencias",
                                especie=especie, ambiente=ambiente))

    # ------------------------------------- os PDFs assinados da anuência

    @app.route("/protesto/cenprot/pendencias/<int:pendencia_id>/arquivos")
    @roles_required(*QUEM_OPERA)
    def protesto_pendencia_arquivos(pendencia_id: int):
        """Baixa da Central os PDFs daquela anuência. SÓ LÊ.

        **A ANUÊNCIA VEM ASSINADA COM e-CPF DA ICP-BRASIL**, no mesmo formato
        PKCS#7 que `assinatura_digital` já lê dos instrumentos desta casa — e é
        ela que prova que o credor consentiu. Sem este botão o oficial teria de
        ir ao site da Central buscar o papel que fundamenta o cancelamento.

        **PEDE-SE PELO `cd_anuencia`, e não pela chave do protesto** — está
        medido no contrato, e eu havia escrito `nm_chave` na primeira versão.
        """
        with db.connect() as con:
            p = PEND.uma(con, pendencia_id)
        if p is None or p["especie"] != CN.ANUENCIA:
            flash("Os arquivos assinados existem só para a anuência.",
                  "warning")
            return redirect(url_for("protesto_pendencias"))
        try:
            # A PENDÊNCIA DIZ DE QUE AMBIENTE ELA É, e a de homologação não se
            # consulta mais (14/10/2026) — a recusa vem com a frase.
            r = API.arquivos_da_anuencia(
                p["codigo"],
                CENTCRED.ambiente_de_uso(CENTCRED.CENPROT, p["ambiente"]))
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencia",
                                    pendencia_id=pendencia_id))
        audit("cenprot_arquivos_anuencia", "cn_pendencias", pendencia_id, None)
        # **O QUE VOLTA É JSON com base64 dentro**, e não o PDF. Entregar isto
        # como `.pdf` faria o navegador abrir um arquivo quebrado; entregar
        # como texto diz a verdade sobre o que a Central mandou.
        return Response(
            json.dumps(r, ensure_ascii=False, indent=2).encode("utf-8"),
            mimetype="application/json; charset=utf-8",
            headers={"Content-Disposition":
                     f'attachment; filename="anuencia-{p["codigo"]}.json"'})

    # ------------------------- o arquivo de emolumentos, pela API em vez do site

    @app.route("/protesto/cenprot/emolumentos/enviar", methods=["POST"])
    @roles_required(*QUEM_ENVIA)
    def protesto_cenprot_emolumentos_enviar():
        """Sobe o arquivo de emolumentos pela API. **ESCREVE NA CENTRAL.**

        É o **passo 8 do roteiro das Centrais**, que até aqui se fazia à mão no
        site. E ele pesa mais do que parece: o roteiro diz que a aprovação da
        anuência é **automática por meio do arquivo de emolumentos** — mandá-lo
        em dia é o que faz a anuência andar sozinha.

        **O ARQUIVO É O MESMO QUE BAIXA, E PELA MESMA FUNÇÃO.** Uma segunda
        montagem «parecida» divergiria no primeiro conserto, e a casa passaria
        a mandar à Central um arquivo diferente do que ela confere na tela —
        é a lição da prévia da ajuda, que usa a mesma função da consulta.

        **E O NOME BATE POR DUAS FONTES**: a forma medida no arquivo que o
        oficial gerou pelo E-Ofício (`MA-2198765-01-E-20260831-01.txt`) é
        exatamente a que o contrato descreve
        (`UF-CODIGOIBGE-NUMEROCARTORIO-E-YYYYMMDD-SS.txt`).
        """
        ambiente = ambiente_pedido()
        config = db.get_settings()
        try:
            casa = PCEN.identidade_da_casa(config)
            with db.connect() as con:
                con.row_factory = sqlite3.Row
                arquivo = PCEN.gerar_emolumentos(
                    con, uf=str(config.get("ri_uf") or "MA").strip(),
                    data=db.now()[:10], **casa)
        except PCEN.CenprotError as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_cenprot"))
        if not arquivo["linhas"]:
            # ARQUIVO VAZIO NÃO SE MANDA — a mesma recusa da tela que o baixa.
            flash("Nenhum título entra no arquivo, e cabeçalho sozinho subiria "
                  "dizendo «nenhum protesto tem preço», que é diferente de "
                  "«não há protesto vivo».", "warning")
            return redirect(url_for("protesto_cenprot"))
        try:
            r = API.enviar_custas(
                arquivo["nome"],
                base64.b64encode(arquivo["conteudo"].encode("utf-8")).decode(),
                ambiente)
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_cenprot"))
        audit("cenprot_custas_enviadas", "pt_titulos", None,
              {"arquivo": arquivo["nome"], "linhas": arquivo["linhas"],
               "ambiente": ambiente, "resposta": str(r)[:300]})
        flash(f"Arquivo {arquivo['nome']} subiu à CENPROT "
              f"({ambiente.lower()}) com {arquivo['linhas']} título(s).",
              "success")
        # O QUE A CENTRAL DISSE DO ARQUIVO ACEITO vai à vista. Não se conhece a
        # forma do `feedback` com itens (no de 30/11/2026 veio vazio), e por
        # isso ele sai como veio, sem ser interpretado.
        critica = r.get("feedback") if isinstance(r, dict) else None
        if critica:
            flash("A CENPROT aceitou o arquivo com observações: "
                  f"{str(critica)[:300]}", "warning")
        if arquivo["fora"]:
            flash(PCEN.frase_do_que_ficou_fora(arquivo), "warning")
        return redirect(url_for("protesto_cenprot"))

    @app.route("/protesto/cenprot/testar", methods=["POST"])
    @roles_required(*QUEM_ENVIA)
    def protesto_cenprot_testar():
        """O botão «testar a conexão». **Não baixa nem envia nada.**

        Sem ele, a primeira notícia de credencial errada seria no meio de um
        download — com o escrevente achando que a Central está vazia.
        """
        ambiente = ambiente_pedido()
        try:
            # SÓ PRODUÇÃO, E DIRETO (14/10/2026). Até 13/10 a homologação
            # passava pela fila comum das Centrais (marco b, 05/10/2026), que
            # não fala com produção; com a homologação fora da tela, o teste
            # é o de produção, direto, como já era.
            d = API.diagnostico(ambiente)
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_pendencias", ambiente=ambiente))
        nota = ""
        if d.get("fila_id"):
            nota = (f" (teste nº {d['fila_id']} da fila das Centrais — veja "
                    f"em Configurações → Centrais → status.)")
        flash(d["motivo"] + nota, "success" if d["ok"] else "danger")
        return redirect(url_for("protesto_pendencias", ambiente=ambiente))

    # ------------------------------------ a conferência CENPROT × sistema
    #
    # 29/10/2026 — ORDEM DO OFICIAL depois do 350574/1, pago na Central por uma
    # Liquidação feita no portal e protestado aqui no dia seguinte: «o sistema
    # tem de impedir que a mão de obra erre». A tela COMPARA e diz o caminho;
    # não corrige nada. Quem compara é `cenprot_conferencia`.

    def _voltar_a_conferencia(titulo_id=None):
        destino = url_for("protesto_cenprot_conferencia")
        return redirect(destino + (f"#titulo-{int(titulo_id)}" if titulo_id else ""))

    @app.route("/protesto/cenprot/conferencia")
    @roles_required(*QUEM_OPERA)
    def protesto_cenprot_conferencia():
        """CENPROT × sistema: o que a Central disse da última consulta, contra
        a situação do título AGORA. SÓ LÊ — e não fala com a rede."""
        with db.connect() as con:
            q = CONF.quadro(con)
        return render_template(
            "protesto_cenprot_conferencia.html", q=q,
            tem_credencial=CENTCRED.tem(CENTCRED.CENPROT, ambiente_pedido()),
            nome_do_estado=CONF.NOME_DO_ESTADO, DIVERGE=CONF.DIVERGE,
            CONFERIR=CONF.CONFERIR, modelo=CONF.MODELO_DA_AFIRMACAO,
            minimo=CONF.MINIMO_DE_LETRAS_DA_AFIRMACAO)

    @app.route("/protesto/cenprot/conferencia/consultar", methods=["POST"])
    @roles_required(*QUEM_OPERA)
    def protesto_cenprot_conferencia_consultar():
        """Pergunta à CENPROT por todos os pedidos (ou por um) e guarda a
        resposta. **Não muda nada na Central nem no título** — o `GET
        /pedidos/consulta` só lê."""
        bruto = str(request.form.get("titulo_id") or "").strip()
        titulo_id = numero_digitado(bruto) if bruto else None
        if bruto and titulo_id is None:
            flash("O número do título não se lê — use o botão da linha.",
                  "danger")
            return _voltar_a_conferencia()
        try:
            r = CONF.consultar(db, titulo_id=titulo_id, quem=usuario_nome(),
                               ambiente=ambiente_pedido())
        except RECUSAS_DO_BALCAO + (CONF.ConferenciaError,) as erro:
            flash(str(erro), "danger")
            return _voltar_a_conferencia(titulo_id)
        audit("cenprot_conferencia", "pt_titulos", titulo_id,
              {k: v for k, v in r.items() if k != "parou"}
              | {"parou": bool(r.get("parou"))})
        frase = (f"Consultados {r['titulos']} título(s) de origem CENPROT: "
                 f"{r['achados']} pedido(s) achado(s) na Central, "
                 f"{r['nao_achados']} não achado(s), {r['sem_pedido']} sem "
                 f"número de pedido.")
        if r["parou"]:
            flash(frase + f" A CONSULTA PAROU: {r['parou']} "
                  f"{r['nao_perguntados']} ficaram com a resposta anterior.",
                  "danger")
        elif r["com_erro"]:
            flash(frase + f" {r['com_erro']} voltaram com recusa da Central — "
                  f"veja a linha de cada um.", "warning")
        else:
            flash(frase, "success")
        return _voltar_a_conferencia(titulo_id)

    @app.route("/protesto/cenprot/conferencia/liquidacao", methods=["POST"])
    @roles_required(*QUEM_OPERA)
    def protesto_cenprot_conferencia_liquidacao():
        """«Liquidei no portal o pedido N, e ele é do título T.» ESCREVE só
        nesta casa — a Central não fica sabendo de nada por aqui."""
        titulo_id = numero_digitado(request.form.get("titulo_id"))
        if titulo_id is None:
            flash("Informe o número do título desta casa (o da ficha) de que "
                  "a liquidação é.", "danger")
            return _voltar_a_conferencia()
        try:
            with db.transaction() as con:
                r = CONF.registrar_liquidacao(
                    con, pedido=request.form.get("pedido"), titulo_id=titulo_id,
                    liquidada_em=request.form.get("liquidada_em"),
                    afirmo=bool(request.form.get("afirmo")),
                    afirmacao=request.form.get("afirmacao"),
                    quem=usuario_nome(), agora=db.now(),
                    # ROBÔ NÃO AFIRMA (integração de 29/10/2026)
                    robo=SR.usuario_e_robo())
        except CONF.ConferenciaError as erro:
            flash(str(erro), "danger")
            return _voltar_a_conferencia()
        # O CONTRATO COMUM DA AFIRMAÇÃO EXPRESSA — `audit` abre transação
        # própria, e por isso fica FORA do `with`.
        audit(CONF.ACAO_DA_AUDITORIA, "pt_titulos", r["titulo_id"],
              {"regra": CONF.REGRA_LIQUIDACAO, "afirmacao": r["afirmacao"],
               "o_que_faltava": ("a API da CENPROT não informa liquidação: o "
                                 "registro é a afirmação de quem liquidou no "
                                 "portal"),
               "pedido": r["pedido"], "liquidacao_id": r["id"]})
        divergem = [a["frase"] for a in r["achados"]
                    if a["regra"].startswith("LIQUIDACAO")]
        if divergem:
            flash("Liquidação registrada — e ela NÃO BATE: " + " ".join(divergem),
                  "danger")
        else:
            flash(f"Liquidação do pedido {r['pedido']} registrada para o título "
                  f"{r['titulo_id']}.", "success")
        return _voltar_a_conferencia(r["titulo_id"])

    @app.route("/protesto/cenprot/conferencia/liquidacao/<int:liquidacao_id>"
               "/anular", methods=["POST"])
    @roles_required(*QUEM_OPERA)
    def protesto_cenprot_conferencia_liquidacao_anular(liquidacao_id: int):
        """Anula um registro de liquidação feito por engano, com motivo. A
        linha fica; na Central nada muda."""
        try:
            with db.transaction() as con:
                r = CONF.anular_liquidacao(
                    con, liquidacao_id, motivo=request.form.get("motivo"),
                    quem=usuario_nome(), agora=db.now())
        except CONF.ConferenciaError as erro:
            flash(str(erro), "danger")
            return _voltar_a_conferencia()
        audit("cenprot_liquidacao_anulada", "pt_titulos", r["titulo_id"],
              {"liquidacao_id": r["id"], "pedido": r["pedido"],
               "motivo": r["motivo"]})
        flash(f"Registro da liquidação do pedido {r['pedido']} anulado. A "
              f"linha fica, com o motivo.", "success")
        return _voltar_a_conferencia(r["titulo_id"])

    def _conferencia_da_ficha(titulo):
        """O quadro da CENPROT junto do botão de protestar, na ficha. SÓ LÊ.

        É `jinja_env.globals` (a forma de `seletor_do_selo`) para a rota da
        ficha não precisar mudar. **A ficha não cai por causa dele**: sem
        quadro, a trava continua valendo na rota de lançar.
        """
        try:
            if not titulo or not CONF.e_de_origem_cenprot(dict(titulo)):
                return None
            with db.connect() as con:
                return CONF.da_ficha(con, int(titulo["id"]))
        except (sqlite3.Error, KeyError, TypeError, ValueError):
            logging.getLogger(__name__).exception("conferência CENPROT da ficha")
            return None

    app.jinja_env.globals["conferencia_cenprot_da_ficha"] = _conferencia_da_ficha


def _decisao_do_formulario(p: dict) -> dict:
    """O corpo que vai subir, montado do que o oficial marcou na tela.

    **A CONFERÊNCIA DE VERDADE É NO DOMÍNIO E NO TRANSPORTE**, e não aqui: é
    `cenprot_api` que sabe quais campos a Central exige, e ele os confere
    **antes de mandar**. Esta função só traduz o formulário — repetir a regra
    nos dois lugares é como eles divergem.
    """
    teor = p.get("teor_aberto") or {}
    especie = p["especie"]

    # **O TEOR VEM ANINHADO, e a busca tem de ser em qualquer profundidade.**
    # Medido na produção em 13/10/2026: cada anuência chega como
    # `{"dados_anuencia": {cd_anuencia, nm_chave, …, "dados_cartorio": {…}}}`.
    # Esta função lia `teor.get(campo)` — só o primeiro nível —, e com a
    # resposta real o corpo saía sem nenhum dos onze campos que a Central
    # exige de volta: o próprio transporte recusaria, e nenhuma anuência se
    # responderia pela tela. `_procurar` é a mesma régua que a baixa já usa.
    def do_teor(campo: str, padrao=None):
        achado = PEND._procurar(teor, campo)
        return padrao if achado is None else achado

    if especie == CN.ANUENCIA:
        aprovado = str(request.values.get("decisao") or "") == "aprovar"
        # **O CORPO REPETE OS DADOS QUE A CENTRAL MANDOU**, porque ela os
        # exige de volta — são doze campos, e eles vêm do teor congelado, e
        # não de um formulário que alguém redigitaria.
        corpo = {campo: do_teor(campo)
                 for campo, _ in API.CAMPOS_OBRIGATORIOS_DA_ANUENCIA
                 if do_teor(campo) is not None}
        corpo["cd_anuencia"] = do_teor("cd_anuencia", p["codigo"])
        corpo["ic_aprovado"] = aprovado
        if aprovado:
            corpo["vl_custas"] = _numero(request.values.get("vl_custas"))
            # CUSTA ZERO NÃO É RESPOSTA DO PROTESTO (05/11/2026, decisão do
            # oficial): zero, para a Central, é anuência gratuita, e no
            # Protesto não há gratuidade — só o diferimento. O mandado de
            # gratuidade da justiça, a única exceção, se cumpre na ficha do
            # título, com o mandado anexado.
            if corpo["vl_custas"] is not None and corpo["vl_custas"] <= 0:
                raise PEND.PendenciaError(
                    "Custa zero é anuência gratuita, e no Protesto não há "
                    "gratuidade — só o diferimento (decisão do oficial, "
                    "05/11/2026). O mandado judicial de gratuidade da justiça "
                    "(CPC art. 98, § 1º, IX) se cumpre na ficha do título, com o "
                    "mandado anexado.")
        else:
            corpo["motivo_recusa"] = str(
                request.values.get("motivo_recusa") or "").strip()
        return corpo

    if especie == CN.CERTIDAO:
        corpo = {"cd_pedido": do_teor("cd_pedido", p["codigo"]),
                 "vl_orcamento": _numero(request.values.get("vl_orcamento"))}
        arquivo = str(request.values.get("arquivo_certidao") or "").strip()
        if arquivo:
            corpo["arquivo_certidao"] = arquivo
        return corpo

    if especie == CN.CANCELAMENTO:
        # **O NÚMERO QUE SOBE É O `nr_pedido` QUE A CENTRAL DEVOLVEU**, e a
        # escolha está declarada em `CODIGO_DO_CANCELAMENTO_A_CONFERIR`: o
        # contrato o chama de `cd_pedido` no envio e de `nr_pedido` aqui.
        corpo = {"cd_pedido": p["codigo"]}
        certidao = str(
            request.values.get("certidao_cancelamento_b64") or "").strip()
        if certidao:
            corpo["certidao_cancelamento_b64"] = certidao
        return corpo

    if especie == CN.PEDIDO_PROTESTO:
        return {"cd_pedido_protesto": do_teor("cd_pedido_protesto",
                                               p["codigo"]),
                "cd_chave_unica": str(
                    request.values.get("cd_chave_unica")
                    or p.get("chave") or "").strip(),
                "nm_nr_protocolo": str(
                    request.values.get("nm_nr_protocolo")
                    or p.get("titulo_protocolo") or "").strip(),
                "dt_protocolo": str(
                    request.values.get("dt_protocolo") or "").strip(),
                "vl_retirada": _numero(request.values.get("vl_retirada"))}

    if especie == CN.RENEGOCIACAO:
        # **SÃO DOIS CAMPOS SÓ, e o contrato os declara `required`.** O que se
        # decide aqui é o VALOR DA CUSTA DE CANCELAMENTO — a proposta em si é
        # do devedor, e esta casa não a aceita nem a recusa: ela diz quanto
        # custa cancelar. É a regra do CNIB outra vez — preparar, e não
        # decidir pelo outro.
        return {"cd_renegociacao_divida": _numero(
                    do_teor("cd_renegociacao_divida", p["codigo"])),
                "vl_custa": _numero(request.values.get("vl_custa"))}

    raise PEND.PendenciaError(
        f"{CN.NOME_DA_ESPECIE.get(especie, especie)} não se responde por esta "
        f"tela — quem registra a ordem do juiz é o oficial, na ficha do "
        f"título.")


def _numero(valor):
    """Lê o valor do formulário. **`None` quando veio em branco, e não zero.**

    Zero é gratuidade, e branco é campo não preenchido — tratá-los como a mesma
    coisa faria o sistema mandar «custou zero» onde ninguém informou nada, e é
    o domínio que tem de recusar o branco.

    **O PONTO DECIMAL TAMBÉM SE LÊ** (26/11/2026, PR009). A própria tela
    preenche o campo com a sugestão em `retirada_sugerida` («566.19»), e
    esta função apagava todo ponto antes de ler: «566.19» subia à Central como
    56619,00 — cem vezes o valor. O pedido 3925045 (título 9633) subiu assim
    em 18/11, com `vl_retirada` 10073.0. Agora:
      - com vírgula e ponto, o último dos dois é o decimal («1.234,56» e
        «1,234.56» dão 1234.56);
      - só com vírgula, ela é o decimal («566,19»);
      - só com ponto, ele é o decimal quando sobra uma ou duas casas depois
        dele («566.19», «566.1»); com grupos de três, é milhar («1.234» e
        «1.234.567»);
      - o que não se lê com segurança devolve None, e não um número
        inventado: o domínio recusa o branco e pede de novo.
    """
    texto = (str(valor or "").replace("R$", "").replace(" ", "")
             .replace(" ", "").strip())
    if not texto:
        return None
    if "," in texto and "." in texto:
        decimal = "," if texto.rfind(",") > texto.rfind(".") else "."
        milhar = "." if decimal == "," else ","
        inteiro, _, fracao = texto.rpartition(decimal)
        if milhar in fracao or decimal in inteiro:
            return None
        grupos = inteiro.split(milhar)
        if not grupos[0] or any(len(g) != 3 for g in grupos[1:]):
            return None
        texto = "".join(grupos) + "." + fracao
    elif "," in texto:
        if texto.count(",") > 1:
            return None
        texto = texto.replace(",", ".")
    elif "." in texto:
        grupos = texto.split(".")
        if len(grupos) == 2 and 1 <= len(grupos[1]) <= 2:
            pass  # ponto decimal: «566.19»
        elif grupos[0] and all(len(g) == 3 for g in grupos[1:]):
            texto = "".join(grupos)  # milhar: «1.234», «1.234.567»
        else:
            return None
    try:
        return float(texto)
    except ValueError:
        return None
