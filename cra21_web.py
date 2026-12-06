"""A tela da API da CRA — testar, e trazer o arquivo pelo nome.

Ordem do oficial em 02/09/2026: *«vamos integrar a api da cra21»*.

**ESTA TELA É MENOS DO QUE ELA PODERIA SER, E ISSO É DELIBERADO.** O contrato
da CRA está medido no WSDL — 21 operações, os parâmetros de cada uma —, mas
**duas coisas não estão**: o que vai em `userDados` e o que exatamente volta no
`return`. O manual não descreve nem uma nem outra, e o exemplo em PHP passa um
argumento só.

**Construir a corrente inteira em cima disso seria inventar o meio dela.** Um
botão «baixar a remessa e apontar tudo» que lesse errado o que a Central manda
apontaria títulos que ninguém apresentou — e apontamento não se desfaz.

**Então esta tela faz o que dá para fazer com verdade, e é bastante:** ela
testa a conexão e **traz o arquivo cru**, para o oficial ver o que a Central
responde. É exatamente isso que vai permitir medir as duas coisas que faltam —
e a P21 ofereceu liberar a homologação para isso. **No dia em que o formato
estiver medido, o resto se liga em poucas linhas**, porque
`protesto_arquivo`, `protesto_remessa` e `protesto_desistencia` já leem os
cinco layouts.

**O TESTE DE CONEXÃO USA A ÚNICA OPERAÇÃO SEM PARÂMETRO NENHUM** —
`BuscarApresentante`. Um teste que pedisse uma remessa **marcaria a remessa
como baixada** do lado de lá, e o dia seguinte começaria com o arquivo
faltando.
"""
from __future__ import annotations

from flask import Response, flash, redirect, render_template, request, url_for

import centrais_cred as CENTCRED
import cra21_api as CRA
import protesto_cra_custas as CUSTAS

# QUEM ENTRA. Falar com a CRA é ato de quem responde pela serventia — o balcão
# baixa arquivo pela tela de remessa, que já existe; **aqui se fala direto com
# a Central**, e a operação de consulta pode MARCAR coisa lá dentro.
#
# 21/10/2026 — ORDEM DO OFICIAL: «dar acesso às escreventes operarem todo o
# protesto, em especial operar as API, CRA etc.». Era ("ADMIN", "MANAGER").
# A consulta de autorização continua NÃO marcando como baixada por padrão
# (ver `consultar`), que é o que protegia a Central do clique de olhar.
QUEM_FALA_COM_A_CRA = ("ADMIN", "MANAGER", "USER")

# O QUE VOLTA COMO FRASE, E NÃO COMO HTTP 500. A falta de credencial estoura
# `centrais_cred.CredencialError`, que não é `CraError` — foi assim que a
# tela da CENPROT devolveu 500 na cara do escrevente antes do teste pegar.
RECUSAS_DO_BALCAO = (CRA.CraError, CENTCRED.CredencialError)

# AS OPERAÇÕES QUE ESTA TELA OFERECE, e **só as que têm sentido medido**. As
# dez que dependem de `userDados` ficam de fora até alguém medir o que vai
# nele — elas existem em `cra21_api.OPERACOES` e se alcançam por `chamar()`.
O_QUE_SE_TRAZ: tuple[tuple[str, str, str], ...] = (
    ("pendentes", "Todas as remessas disponíveis",
     "não precisa informar nome nem número; traz todas as pendentes"),
    ("remessa", "Remessa de uma data (mais as pendentes anteriores)",
     "o nome do arquivo, no formato FEBRABAN — ex.: B2370508.261"),
    ("desistencias", "Desistências do dia e as pendentes",
     "o nome começa com DP"),
    ("cancelamentos", "Cancelamentos do dia e os pendentes", "o nome do arquivo"),
    ("autorizacoes", "Autorizações de retirada e de cancelamento",
     "o nome começa com AC ou AD"),
    ("ordem", "Ordem de cancelamento", "o nome do arquivo"),
    ("apresentantes", "A lista de apresentantes", "não precisa de nome"),
)


def registrar_rotas(app, db, login_required, roles_required, audit):
    """Pendura a tela da CRA no app já construído."""

    def ambiente_pedido() -> str:
        """**Sempre PRODUÇÃO, desde 14/10/2026** — ordem do oficial: «tire a
        opção de funcionar na homologação, agora é tudo produção». Até 13/10
        a tela lia `ambiente` do pedido e caía na homologação por padrão; o
        que vier no endereço agora não muda nada."""
        return CENTCRED.PRODUCAO

    def usuario_nome() -> str | None:
        quem = app.extensions.get("usuario_nome")
        return quem() if quem else None

    def quadro_das_custas(filtro_txt: str = "") -> dict:
        """O que o quadro das custas mostra. SÓ LÊ — e não derruba a tela.

        Falha de tabela (sem emolumentos importados, por exemplo) vira a
        frase no quadro, e o resto da tela continua de pé. A RODADA é a mesma
        que o botão manda (T039, 02/12/2026): o teto do processo e o filtro
        do quadro; `vao` é o que a confirmação diz e o que o POST confere.
        """
        from datetime import date
        vazio = {"itens": [], "fora": [], "em_dia": 0, "ultimos": [], "vao": [],
                 "ficam": 0, "limite": CUSTAS.LIMITE_PADRAO_POR_RODADA,
                 "so_titulos": None, "filtro_sem_pendencia": [],
                 "livres_hoje": CUSTAS.SEQUENCIA_MAXIMA,
                 "sequencia_maxima": CUSTAS.SEQUENCIA_MAXIMA,
                 "filtro_txt": filtro_txt, "erro_filtro": None}
        try:
            CUSTAS.ler_filtro(filtro_txt or None)
        except CUSTAS.CustasCraError as erro:
            vazio["erro_filtro"] = str(erro)
            filtro_txt = ""
        try:
            with db.connect() as con:
                p = CUSTAS.rodada(con, hoje=date.today().isoformat(),
                                  so_titulos=filtro_txt or None)
                ultimos = CUSTAS.ultimos_envios(con, limite=8)
                livres = CUSTAS.arquivos_livres_no_dia(con, date.today())
        except Exception as erro:  # noqa: BLE001 — a tela mostra o motivo
            return {**vazio, "erro": f"{type(erro).__name__}: {erro}"}
        if vazio["erro_filtro"]:
            # O filtro ilegível não vira «sem filtro» no botão.
            p = {**p, "vao": []}
        return {**vazio, **p, "ultimos": ultimos, "livres_hoje": livres,
                "filtro_txt": ", ".join(str(t) for t in p["so_titulos"] or [])
                              or vazio["filtro_txt"]}

    @app.route("/protesto/cra/api")
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_api():
        """O estado da ligação com a CRA, e o que dá para trazer."""
        ambiente = ambiente_pedido()
        filtro_custas = str(request.args.get("custas_titulos") or "").strip()
        return render_template(
            "protesto_cra_api.html",
            ambiente=ambiente,
            fora_de_uso=CENTCRED.fora_de_uso(CENTCRED.CRA),
            tem_credencial=CENTCRED.tem(CENTCRED.CRA, ambiente),
            usuario=CENTCRED.usuario(CENTCRED.CRA, ambiente),
            endereco=CRA.endereco_do_ambiente(ambiente),
            o_que_se_traz=O_QUE_SE_TRAZ,
            operacoes=sorted(CRA.OPERACOES),
            sem_sentido_medido=sorted(CRA.OPERACOES_SEM_SENTIDO_MEDIDO),
            custas=quadro_das_custas(filtro_custas),
            nome_do_tipo=CUSTAS.NOME_DO_TIPO,
            como_liberar_custas=CUSTAS.COMO_LIBERAR)

    @app.route("/protesto/cra/api/custas/previa")
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_custas_previa():
        """O XML que a próxima rodada mandaria — com o teto e o filtro do
        quadro, o mesmo arquivo que o botão mandaria agora. **Não envia nada.**"""
        from datetime import date
        filtro = str(request.args.get("custas_titulos") or "").strip()
        try:
            with db.connect() as con:
                p = CUSTAS.rodada(con, hoje=date.today().isoformat(),
                                  so_titulos=filtro or None)
            if p["erro"]:
                raise CUSTAS.CustasCraError(p["erro"])
            xml = CUSTAS.montar_xml(p["vao"])
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "info")
            return redirect(url_for("protesto_cra_api"))
        return Response(
            xml.encode("iso-8859-1", errors="replace"),
            mimetype="application/xml; charset=iso-8859-1",
            headers={"Content-Disposition":
                     'attachment; filename="custas-cra-previa.xml"'})

    @app.route("/protesto/cra/api/custas/<int:envio_id>/arquivo")
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_custas_arquivo(envio_id: int):
        """Um arquivo de custas já gerado, como foi à CRA."""
        with db.connect() as con:
            linha = CUSTAS.envio(con, envio_id)
        if not linha:
            flash("Esse arquivo de custas não existe.", "danger")
            return redirect(url_for("protesto_cra_api"))
        nome = str(linha["nome_arquivo"])
        return Response(
            str(linha["conteudo"]).encode("iso-8859-1", errors="replace"),
            mimetype="application/xml; charset=iso-8859-1",
            headers={"Content-Disposition":
                     f'attachment; filename="{nome}.xml"'})

    @app.route("/protesto/cra/api/custas/enviar", methods=["POST"])
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_custas_enviar():
        """Manda à CRA UMA RODADA das custas novas ou mudadas. ESCREVE (banco
        e Central).

        A rede corre fora de transação (`protesto_cra_custas.enviar`), e
        reenviar não faz mal: a `CustasTitulo` atualiza o que a CRA tem.

        A RODADA TEM TETO E PEDE CONFIRMAÇÃO (T039, 02/12/2026). O teto é o
        do processo `PROTESTO_CRA_CUSTAS`; o filtro, o do quadro. A tela diz
        quantos vão e manda essa quantidade (`quantidade_vista`); aqui ela se
        confere de novo, na mesma leitura que monta o arquivo, e a que mudou
        entre a tela e o clique volta para a tela sem enviar nada. Sem a
        quantidade (POST que não veio da tela), não vai.
        """
        filtro = str(request.form.get("custas_titulos") or "").strip()
        vista = str(request.form.get("quantidade_vista") or "").strip()
        voltar = redirect(url_for("protesto_cra_api",
                                  custas_titulos=filtro or None,
                                  _anchor="cra-custas"))
        if not (vista.isascii() and vista.isdigit()):
            flash("Confirme o envio pelo quadro «Custas dos títulos»: ele diz "
                  "quantos títulos vão nesta rodada.", "danger")
            return voltar
        try:
            r = CUSTAS.enviar(db.transaction, usuario=usuario_nome(),
                              so_titulos=filtro or None,
                              quantidade_vista=int(vista))
        except CUSTAS.QuantidadeMudou as aviso:
            flash(str(aviso), "warning")
            return voltar
        except RECUSAS_DO_BALCAO as erro:
            audit("cra_custas_falhou", None, None,
                  {"codigo": getattr(erro, "codigo", None),
                   "erro": str(erro)[:300]})
            flash(f"As custas não foram à CRA: {erro}", "danger")
            return voltar
        audit("cra_custas_enviadas", "pt_cra_custas_envios", r.get("envio_id"),
              {"nome": r.get("nome_arquivo"), "titulos": r.get("titulos"),
               "informados": r.get("informados"),
               "recusas": len(r.get("recusas") or []),
               "ficam": r.get("ficam"), "limite": r.get("limite"),
               "filtro": filtro[:300] or None})
        flash(r["motivo"], "warning" if (r.get("recusas") or r.get("esgotado")) else
              ("success" if r.get("enviado") else "info"))
        return voltar

    @app.route("/protesto/cra/api/testar", methods=["POST"])
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_api_testar():
        """Fala com a CRA e diz o que aconteceu. **Não baixa nem envia nada.**"""
        ambiente = ambiente_pedido()
        try:
            # SÓ PRODUÇÃO, E DIRETO (14/10/2026). Até 13/10 a homologação
            # passava pela fila comum das Centrais (marco b, 05/10/2026), que
            # não fala com produção; com a homologação fora da tela, o teste
            # é o `BuscarApresentante` de produção, direto, como já era.
            d = CRA.diagnostico(ambiente)
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_cra_api", ambiente=ambiente))
        audit("cra_diagnostico", None, None,
              {"ambiente": ambiente, "ok": d["ok"],
               "fila_id": d.get("fila_id")})
        flash(d["motivo"], "success" if d["ok"] else "danger")
        return redirect(url_for("protesto_cra_api", ambiente=ambiente))

    @app.route("/protesto/cra/api/baixar", methods=["POST"])
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_api_baixar():
        """Traz o arquivo da CRA e entrega **cru**, como ela mandou.

        **NÃO SE APONTA NADA A PARTIR DAQUI**, e é a decisão de fundo desta
        tela: o formato exato do que a Central devolve não está medido, e
        alimentar o leitor com um palpite apontaria títulos que ninguém
        apresentou. O arquivo baixa; quem o recebe é o escrevente, que o
        confere na tela de remessa que já existe.

        **E BAIXAR MARCA DO LADO DE LÁ.** O manual diz que a `Remessa` traz a
        do dia mais as pendentes; pedir duas vezes não é o mesmo que pedir uma.
        Por isso este botão não é automático e não roda por relógio.
        """
        ambiente = ambiente_pedido()
        qual = str(request.values.get("o_que") or "").strip()
        nome = str(request.values.get("nome") or "").strip()
        com_imagem = str(request.values.get("com_imagem") or "") == "1"
        try:
            texto = _trazer(qual, nome, ambiente, com_imagem=com_imagem)
        except CRA.CraSemRemessa as aviso:
            audit("cra_baixar", None, None,
                  {"ambiente": ambiente, "o_que": qual, "nome": nome,
                   "resultado": "SEM_REMESSA", "codigo": aviso.codigo,
                   "mensagem": aviso.motivo, "tamanho": len(aviso.bruto)})
            flash(str(aviso), "info")
            return redirect(url_for("protesto_cra_api", ambiente=ambiente))
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_cra_api", ambiente=ambiente))
        audit("cra_baixar", None, None,
              {"ambiente": ambiente, "o_que": qual, "nome": nome,
               "tamanho": len(texto)})
        # **O NOME DO ARQUIVO QUE BAIXA DIZ DE ONDE ELE VEIO** — arquivo de
        # homologação com nome de arquivo de produção é o carimbo que mente na
        # pasta de downloads de alguém.
        rotulo = f"cra-{ambiente.lower()}-{qual}-{nome or 'sem-nome'}.txt"
        return Response(
            texto.encode("utf-8"),
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{rotulo}"'})

    @app.route("/protesto/cra/api/consultar", methods=["POST"])
    @roles_required(*QUEM_FALA_COM_A_CRA)
    def protesto_cra_api_consultar():
        """As quatro consultas do contrato. Devolve a resposta crua.

        **UMA DELAS MUDA COISA DO LADO DE LA, e por isso tem caixa propria:**
        o manual diz que consultar autorizacao **marca como baixada salvo se
        se disser que nao**. O padrao aqui e NAO marcar — uma consulta que
        muda o estado da Central nao pode ser o comportamento silencioso de um
        botao de olhar.
        """
        ambiente = ambiente_pedido()
        qual = str(request.values.get("consulta") or "").strip()
        v = request.values
        try:
            if qual == "slip":
                texto = CRA.consultar_slip(
                    v.get("protocolo", ""), v.get("data_protocolo", ""),
                    ambiente)
            elif qual == "autorizacao":
                texto = CRA.consultar_autorizacao(
                    v.get("nome", ""), v.get("protocolo", ""),
                    v.get("data_protocolo", ""), ambiente,
                    marcar_baixado=(v.get("marcar_baixado") == "1"))
            elif qual == "imagem":
                texto = CRA.consultar_imagem(
                    nosso_numero=v.get("nosso_numero", ""),
                    numero_titulo=v.get("numero_titulo", ""),
                    documento_devedor=v.get("documento_devedor", ""),
                    saldo=v.get("saldo", ""), vencimento=v.get("vencimento", ""),
                    remessa_=v.get("remessa", ""), ambiente=ambiente)
            elif qual == "autorizacoes_periodo":
                texto = CRA.autorizacoes_do_periodo(
                    solicitacao_de=v.get("solicitacao_de", ""),
                    solicitacao_ate=v.get("solicitacao_ate", ""),
                    remessa_de=v.get("remessa_de", ""),
                    remessa_ate=v.get("remessa_ate", ""), ambiente=ambiente)
            else:
                raise CRA.CraError(
                    "Escolha o que consultar. As quatro consultas do contrato "
                    "sao o slip, a autorizacao, a imagem de um titulo e as "
                    "autorizacoes de um periodo.")
        except RECUSAS_DO_BALCAO as erro:
            flash(str(erro), "danger")
            return redirect(url_for("protesto_cra_api", ambiente=ambiente))
        audit("cra_consultar", None, None,
              {"ambiente": ambiente, "consulta": qual,
               "marcou_baixado": (qual == "autorizacao"
                                  and v.get("marcar_baixado") == "1"),
               "tamanho": len(texto)})
        return Response(
            texto.encode("utf-8"),
            mimetype="text/plain; charset=utf-8",
            headers={"Content-Disposition":
                     f'attachment; filename="cra-{ambiente.lower()}-'
                     f'consulta-{qual}.txt"'})


# `_quem_esta` e `_nota_da_fila` FORAM APAGADAS EM 14/10/2026, e não
# desligadas: só serviam ao teste de homologação pela fila comum das
# Centrais, que saiu da tela com a ordem «agora é tudo produção». Função sem
# chamador é a peça que alguém religa sem saber por que existia.


def _trazer(qual: str, nome: str, ambiente: str, *, com_imagem: bool) -> str:
    """Chama a operação escolhida. **Uma linha por opção, e nenhuma inventada.**"""
    if qual == "remessa":
        return CRA.remessa(nome, ambiente, com_imagem=com_imagem)
    if qual == "pendentes":
        return CRA.remessas_pendentes(nome, ambiente, com_imagem=com_imagem)
    if qual == "desistencias":
        return CRA.desistencias(nome, ambiente)
    if qual == "cancelamentos":
        return CRA.cancelamentos(nome, ambiente, com_imagem=com_imagem)
    if qual == "autorizacoes":
        return CRA.autorizacoes(nome, ambiente, com_imagem=com_imagem)
    if qual == "ordem":
        return CRA.ordem_de_cancelamento(nome, ambiente)
    if qual == "apresentantes":
        return CRA.apresentantes(ambiente)
    raise CRA.CraError(
        "Escolha o que trazer da CRA. As opções são as da lista — e as demais "
        "operações do contrato ainda não têm sentido medido: o manual não diz "
        "o que vai em `userDados`.")
