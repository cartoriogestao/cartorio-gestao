"""
Fluxo de caixa, recibo e protocolo geral — rotas.

Registrado a partir de create_app(), no mesmo padrao do modulo de RI: recebe
os decoradores e utilitarios que ja existem, para nao duplicar autenticacao
nem auditoria.
"""
from __future__ import annotations

import papeis as PAP
import json
import sqlite3
from datetime import date, datetime
from pathlib import Path

from flask import Response, abort, flash, redirect, render_template, request, url_for

import emolumentos as EMOL
import emolumentos_exercicio as EXERC
import fraude as FR
import caixa_depositos as DEP
import caixa_exigencia as CXEX
import caixa_abas as CXABAS
import caixa_protocolo as CXP
import impressao_web as IMPW
import nfse as NFSE
# O PORTAL DO CLIENTE (26/10/2026): o código de acompanhamento no recibo e na
# recepção, e o envio do retrato dos protocolos para a VPS.
import acompanhamento_cliente as ACOMP
import portal_cliente as PORTAL
import contato_do_cliente as CONTATO
import protocolo_documentos as PDOC
import modelos_da_casa as MODELOS
import protesto_a_receber_cra as PAR
import rc_materializacao_repasse as RMR
from bd_nativo import banco
from caixa_import import importar as importar_caixa
from caixa_schema import (FORMAS_PAGAMENTO, FUNCOES, NATUREZAS,
                          FORMAS_SO_DO_SISTEMA, FRASE_DA_FORMA_SO_DO_SISTEMA,
                          NATUREZAS_DO_BALCAO, NATUREZAS_SO_DO_SISTEMA,
                          PECA_DO_AVISO_ORCAMENTO,
                          TIPOS_DOCUMENTO, TIPOS_PROTOCOLO, CaixaError,
                          centavos, cobrar_item_do_protocolo, conferir_pagamento_anterior,
                          hash_lancamento,
                          hash_recibo, por_extenso, reais, resumo_caixa)
from ri_odt import gerar_odt, html_para_odf
import seguranca_web as SEGWEB  # B2 (LX11): exceção inesperada não vai para a tela
# O número que a tela mandou (LD13): o que não é número de id vira None, e o
# `WHERE id=%s` com None não acha nada — no PostgreSQL o texto cru («abc», 30
# dígitos) comparado com a coluna `bigint` derrubava a consulta.
from seguranca_web import MAIOR_INTEGER, PAGINA_MAIS_ALTA, numero_digitado
from serventia import (dados as dados_serventia, mascarar_documento,
                       mascarar_email, mascarar_telefone, mascarar_texto)

POR_PAGINA = 50

# QUANTOS ATOS DA TABELA A BUSCA DEVOLVE, NUM SO LUGAR.
#
# A lista aparece em dois caminhos — a pagina do protocolo, que ja abre com o
# resultado quando se recarrega com `?busca_ato=`, e o fragmento que a busca
# enquanto se digita pede (RELATO #53). Com o numero escrito duas vezes, um
# deles mostraria trinta e o outro sessenta no dia em que alguem mexesse num so.
LIMITE_DA_BUSCA_DE_ATOS = 30

# AS DUAS ULTIMAS ESTAVAM AQUI DESDE SEMPRE, E NADA AS PRODUZIA. Medido em
# 28/08/2026: em 21.348 protocolos so existem `ABERTO`, `A_PAGAR` e `PAGO`. O
# comentario do `SCHEMA` as declarava, o rotulo as nomeava, e `_atualizar_
# situacao` ja tinha uma guarda para nao sobrescreve-las — havia uma trava
# esperando um estado que nenhuma rota criava. Agora `caixa_protocolo.encerrar`
# as escreve, e o texto delas diz o que cada uma quer dizer no balcao.
SITUACOES = {
    "ABERTO": "Aberto — nada cobrado ainda",
    "A_PAGAR": "Custas lançadas, aguardando pagamento",
    "PAGO": "Pago",
    **CXP.ENCERRAMENTOS,
}

# `MODELO_RECIBO` — o texto de fábrica do papel CAIXA_RECIBO — saiu daqui no LF06A
# (19/10/2026): mora em `modelos_padrao/caixa/CAIXA_RECIBO.txt`, com os mesmos bytes, e
# chega pela base dos padrões (`modelos_da_casa.padrao_de`). O nome antigo
# continua respondendo — ver `__getattr__` no fim deste módulo.

# `MODELO_ORCAMENTO` — o texto de fábrica do papel CAIXA_ORCAMENTO — saiu daqui no LF06A
# (19/10/2026): mora em `modelos_padrao/caixa/CAIXA_ORCAMENTO.txt`, com os mesmos bytes, e
# chega pela base dos padrões (`modelos_da_casa.padrao_de`). O nome antigo
# continua respondendo — ver `__getattr__` no fim deste módulo.

# `MODELO_RECEPCAO` — o texto de fábrica do papel CAIXA_RECEPCAO — saiu daqui no LF06A
# (19/10/2026): mora em `modelos_padrao/caixa/CAIXA_RECEPCAO.txt`, com os mesmos bytes, e
# chega pela base dos padrões (`modelos_da_casa.padrao_de`). O nome antigo
# continua respondendo — ver `__getattr__` no fim deste módulo.


#: O bloco do valor de terceiro (F010, 25/11/2026) — o MESMO do padrão do
#: recibo (`modelos_padrao/caixa/CAIXA_RECIBO.txt`). Só se usa quando o modelo
#: ajustado pela casa não o tem: o papel não pode dizer «recebemos R$ X» sem
#: dizer que parte é do outro cartório. O teste confere que os dois são iguais.
BLOCO_DE_TERCEIROS_DO_RECIBO = (
    "<p><b>VALORES DE TERCEIROS — não são emolumentos nem fundos desta serventia</b></p>\n"
    "<p>Recebidos para repasse ao cartório que emitiu a certidão materializada nesta "
    "serventia:</p>\n"
    "<table border=\"1\" cols=\"5.4cm,2.6cm,2.4cm,2.2cm,2.0cm,2.2cm\">\n"
    "<tr><td><b>Cartório de origem</b></td><td><b>Pedido CRC</b></td>"
    "<td><b>Emolumentos de lá</b></td><td><b>Fundos de lá</b></td>"
    "<td><b>Taxa CRC</b></td><td><b>Total</b></td></tr>\n"
    "{% for t in terceiros %}<tr><td>{{ t.cartorio }}</td><td>{{ t.pedido_crc }}</td>"
    "<td>{{ t.emolumentos_origem }}</td><td>{{ t.fundos_origem }}</td>"
    "<td>{{ t.taxa_crc }}</td><td>{{ t.valor }}</td></tr>\n{% endfor %}"
    "</table>\n"
    "<p><b>Desta serventia:</b> R$ {{ total_serventia }}. <b>De terceiros, a repassar:</b> "
    "R$ {{ total_terceiros }}.</p>\n")


def _outro_pagamento_do_form() -> str | None:
    """O «é outro pagamento, não o da cobrança» do depósito à mão (G020): o
    motivo só vale com a caixa marcada."""
    if request.form.get("outro_pagamento") != "1":
        return None
    return (request.form.get("outro_pagamento_motivo") or "").strip() or None


def html_do_recibo(con, r, *, settings, emitido_por, funcao, data_extenso,
                   agora, acompanhamento=None) -> str:
    """O recibo como ele sai no papel, em HTML. SÓ LÊ.

    SAIU DE DENTRO DA ROTA (26/10/2026) porque passou a ter dois chamadores: a
    reimpressão do balcão (`caixa_recibo_odt`) e o PDF que sobe para o portal do
    cliente (`portal_cliente.pdf_do_recibo`), que roda fora de requisição. Dois
    jeitos de montar o mesmo recibo divergiriam no primeiro conserto, e o
    cliente baixaria no portal um papel diferente do que levou do balcão.

    `acompanhamento` é o bloco do código (`acompanhamento_cliente.
    codigo_para_o_papel`) — None no PDF do portal, onde o código não pode ir.
    """
    from jinja2.sandbox import SandboxedEnvironment
    dados = json.loads(r["discriminacao"] or "{}")
    env = SandboxedEnvironment(autoescape=False)
    fundos = dados.get("fundos", {})
    tem_fundos = any(centavos(v) for v in fundos.values())
    modelo = MODELOS.corpo_de(con, "CAIXA_RECIBO")
    # O recibo sai do cartorio com o cliente: CPF e telefone vao mascarados,
    # na forma do art. 6, VII e VIII da Lei 13.709/2018 — o que identifica o
    # titular basta, o resto nao precisa viajar no papel.
    html = env.from_string(modelo).render(
        r=dict(r), itens=dados.get("itens", []), fundos=fundos,
        tem_fundos=tem_fundos, lancamento=dados.get("lancamento"),
        terceiros=dados.get("terceiros") or [],
        total_serventia=dados.get("total_serventia"),
        total_terceiros=dados.get("total_terceiros"),
        # a discriminação do recibo do depósito prévio é ORÇAMENTO (art. 197)
        orcamento=bool(dados.get("orcamento")),
        sv=dados_serventia(settings),
        documento=mascarar_documento(dados.get("documento")),
        telefone=mascarar_telefone(dados.get("telefone")),
        observacao=mascarar_texto(r["observacao"]),
        data_extenso=data_extenso,
        emitido_por=emitido_por, funcao=funcao, agora=agora,
        acompanhamento=acompanhamento)
    # O MODELO AJUSTADO PELA CASA ANTES DO F010 não conhece o bloco do valor
    # de terceiro. Sem ele, o papel diria «recebemos R$ X» sem dizer que parte
    # é do outro cartório — então o bloco vai no fim, do jeito do padrão.
    if dados.get("terceiros") and "terceiros" not in modelo:
        html += env.from_string(BLOCO_DE_TERCEIROS_DO_RECIBO).render(
            terceiros=dados["terceiros"], total_serventia=dados.get("total_serventia"),
            total_terceiros=dados.get("total_terceiros"))
    # O AJUSTE DA CASA SAI SEM O QUE EXECUTA (22/10/2026, A7); o padrão,
    # como saía.
    return MODELOS.sem_o_que_executa(modelo, html)


def _atos_da_tabela(db, busca, limite=LIMITE_DA_BUSCA_DE_ATOS, protocolo_id=None):
    """Os atos da tabela do tribunal que casam com a busca. **SO LE.**

    E' a MESMA consulta para os dois caminhos que mostram a lista: a pagina do
    protocolo, que ja abre com o resultado quando se recarrega com
    `?busca_ato=`, e o fragmento que a busca enquanto se digita pede (RELATO
    #53). Duas consultas parecidas divergiriam no primeiro conserto, e a lista
    que aparece ao digitar deixaria de ser a que aparece ao clicar.

    `None`/vazio devolve lista vazia, e nao a tabela inteira: quem quer a
    tabela inteira sao 1.317 atos, e isso o balcao nao pede ao abrir a tela.
    """
    termo = (busca or "").strip()
    if not termo:
        return []
    with db.connect() as con:
        # O preço da lista é o que o clique lança: o da tabela do protocolo.
        return EMOL.buscar(con, termo, limite=limite,
                           vigencia=EMOL.vigencia_do_protocolo(con, protocolo_id))


def segunda_assinatura_do_estorno(db, *, papel: str, usuario_id: int,
                                  aprovador: str | None, senha: str | None) -> str:
    """O estorno de lançamento de caixa JÁ FECHADO é de duas pessoas. Só lê.

    Revisão de segurança da 3.7.0 (22/10/2026, M2): qualquer USER estornava
    lançamento de caixa fechado — e até conferido — com um motivo de uma
    palavra, e o item estornado voltava a poder ser quitado: o laço
    quitar/estornar/quitar sem segunda assinatura. Agora quem estorna é
    oficial ou gerente, e OUTRA pessoa com o mesmo papel aprova com a senha
    dela, na hora. Devolve "" quando pode, ou a frase da recusa.
    """
    if str(papel or "").upper() not in ("ADMIN", "MANAGER"):
        return ("Estorno de lançamento de caixa já fechado é do oficial ou do "
                "gerente, com a aprovação de outra pessoa.")
    if not str(aprovador or "").strip() or not senha:
        return ("Estorno de caixa fechado precisa da aprovação de OUTRA pessoa: "
                "informe o usuário e a senha do aprovador (oficial ou gerente).")
    return aprovacao_de_outra_pessoa(db, usuario_id=usuario_id, aprovador=aprovador, senha=senha,
                                     quem_pede="quem está estornando")[1]


def aprovacao_de_outra_pessoa(db, *, usuario_id: int, aprovador: str | None, senha: str | None,
                              quem_pede: str) -> tuple[str, str]:
    """(nome do aprovador, "") quando outra pessoa, oficial ou gerente, aprova com a senha dela — ou
    ("", a frase da recusa). Só lê. A regra do estorno de caixa fechado (M2, 22/10/2026), que vale
    também para o pagamento de ano anterior (03/11/2026)."""
    nome = str(aprovador or "").strip()
    if not nome or not senha:
        return "", ("Falta a aprovação de OUTRA pessoa: informe o usuário e a senha do aprovador "
                    "(oficial ou gerente).")
    quem = db.authenticate(nome, str(senha))
    if not quem or not PAP.equivale_a(quem, "ADMIN", "MANAGER"):  # o TI segue o ADMIN (T015)
        return "", "Aprovador não reconhecido, ou sem perfil de oficial ou gerente."
    if int(quem["id"]) == int(usuario_id or 0):
        return "", f"O aprovador tem de ser outra pessoa — não {quem_pede}."
    return str(quem["full_name"] or quem["username"] or nome), ""


def registrar_rotas(app, db, login_required, roles_required, audit, fmt_date=str):
    """Pendura as rotas do caixa no app ja construido."""

    # Vem do modulo de RI: procura o arquivo nas pastas de trabalho das contas
    # da maquina, e nao a partir de Path.home() — no servico, que roda como
    # SYSTEM, home() devolve o perfil do sistema, onde nunca ha exportacao.
    from ri_web import procurar_arquivos

    def q(sql, params=()):
        with db.connect() as con:
            return banco(con).ler(sql, params)

    def q1(sql, params=()):
        linhas = q(sql, params)
        return linhas[0] if linhas else None

    # Quem emitiu e em que qualidade — implementacao unica, em `app.py`.
    #
    # Quem assina por delegacao tem de dizer em que qualidade o faz. A copia
    # que vivia aqui lia `getattr(request, "usuario_nome", None)`, atributo
    # que nada no sistema definia: todo recibo, orcamento e protocolo de
    # recepcao saia com o nome da substituta do registro de imoveis e a funcao
    # "Escrevente", qualquer que fosse quem estivesse no caixa.
    usuario_nome = app.extensions["usuario_nome"]
    usuario_funcao = app.extensions["usuario_funcao"]
    # QUEM É, e não só como se chama: `fechado_por` e `conferido_por` são
    # chaves para `users(id)`, e o nome não serve para elas.
    usuario_id = app.extensions["usuario_id"]

    # O PAPEL, para o que a tela oferece e o servidor recusa. É implementação
    # única em `app.py`, como `usuario_nome` logo acima — a mesma que
    # `notas_web` e `ri_web` usam.
    usuario_papel = app.extensions["usuario_papel"]

    def bloco_serventia() -> dict:
        return dados_serventia(db.get_settings)

    def _caixas_com_problema() -> set[int]:
        import gestor_caixa
        with db.connect() as con:
            return gestor_caixa.com_problema(con)

    def caixa_aberto(operador: str):
        return q1("""SELECT * FROM cx_caixas
                     WHERE operador_nome=%s AND situacao='ABERTO'
                     ORDER BY data DESC LIMIT 1""", (operador,))

    def lancamentos_do_caixa(caixa_id):
        return [dict(r) for r in
                q("""SELECT l.*, p.numero protocolo_numero
                     FROM cx_lancamentos l
                     LEFT JOIN cx_protocolos p ON p.id = l.protocolo_id
                     WHERE l.caixa_id=%s ORDER BY l.id""", (caixa_id,))]

    # ------------------------------------------------------------- caixa

    @app.route("/caixa", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa():
        """O caixa do dia de quem está usando o sistema."""
        operador = usuario_nome()
        aberto = caixa_aberto(operador)

        if request.method == "POST":
            acao = request.form.get("acao")

            if acao == "abrir":
                if aberto:
                    flash("Já existe um caixa aberto para você.", "warning")
                    return redirect(url_for("caixa"))
                hoje = date.today().isoformat()
                saldo = reais(centavos(request.form.get("saldo_inicial")))
                # O CAIXA FECHADO POR ENGANO (T079, 15/12/2026). Um caixa por
                # pessoa por dia (`UNIQUE(data, operador_nome)`): depois do
                # fechamento, o INSERT não grava nada — e a tela dizia «Caixa
                # aberto.» assim mesmo. O Enter que fechou o caixa um minuto
                # depois de abrir deixou a pessoa o dia inteiro sem caixa, com
                # seis «Caixa aberto.» que não abriram nada.
                #
                #   Fechado SEM NENHUM lançamento e SEM conferência, o caixa
                #   de hoje é reaberto: é a mesma linha, e não há dinheiro nem
                #   conferência a desfazer. O fechamento anterior fica na
                #   auditoria (CAIXA_REABERTO). Com lançamento ou conferido,
                #   não se reabre por aqui: a tela diz que nada foi aberto.
                novo = reaberto = None
                recusa = ""
                with db.transaction() as con:
                    bd = banco(con)
                    novo = bd.escrever(
                        """INSERT INTO cx_caixas
                           (data, operador_nome, saldo_inicial, aberto_em, situacao)
                           VALUES (%s,%s,%s,%s, 'ABERTO')
                           ON CONFLICT DO NOTHING RETURNING id""",
                        (hoje, operador, saldo, db.now()))
                    if not novo:
                        antigo = bd.um(
                            """SELECT * FROM cx_caixas
                                WHERE data=%s AND operador_nome=%s FOR UPDATE""",
                            (hoje, operador))
                        movimento = int(bd.valor(
                            "SELECT count(*) FROM cx_lancamentos WHERE caixa_id=%s",
                            (antigo["id"],)) or 0) if antigo else 0
                        conferido = bool(antigo) and (
                            antigo["conferido_por"] is not None
                            or antigo["conferido_em"] is not None)
                        if not antigo:
                            recusa = ("Nenhum caixa foi aberto: o sistema não "
                                      "conseguiu criar o seu caixa de hoje. Peça "
                                      "ao ADMIN para resolver.")
                        elif str(antigo["situacao"] or "") == "ABERTO":
                            recusa = "Já existe um caixa aberto para você."
                        elif (str(antigo["situacao"] or "") == "FECHADO"
                              and not movimento and not conferido):
                            if bd.escrever(
                                    """UPDATE cx_caixas
                                          SET situacao='ABERTO', fechado_em=NULL,
                                              fechado_por=NULL, saldo_inicial=%s,
                                              valor_esperado=NULL, valor_contado=NULL,
                                              diferenca=NULL, justificativa=NULL
                                        WHERE id=%s AND situacao='FECHADO'
                                          AND conferido_por IS NULL
                                          AND conferido_em IS NULL
                                          AND NOT EXISTS (SELECT 1 FROM cx_lancamentos
                                                           WHERE caixa_id=%s)
                                    RETURNING id""",
                                    (saldo, antigo["id"], antigo["id"])):
                                reaberto = antigo
                        if not reaberto and not recusa:
                            motivo = []
                            if movimento:
                                motivo.append(f"com movimento ({movimento} "
                                              f"lançamento(s))")
                            if conferido:
                                motivo.append("e conferido")
                            recusa = ("Nenhum caixa foi aberto. O seu caixa de hoje "
                                      "já foi fechado "
                                      + (" ".join(motivo) or "com movimento")
                                      + " e não pode ser reaberto por aqui: é um "
                                        "caixa por pessoa por dia. Peça ao ADMIN "
                                        "para resolver.")
                if novo:
                    audit("CAIXA_ABERTO", "CAIXA", None, {"operador": operador, "data": hoje})
                    flash("Caixa aberto.", "success")
                elif reaberto:
                    audit("CAIXA_REABERTO", "CAIXA", reaberto["id"],
                          {"operador": operador, "data": hoje,
                           "fechado_em": reaberto["fechado_em"],
                           "fechado_por": reaberto["fechado_por"],
                           "esperado": reaberto["valor_esperado"],
                           "contado": reaberto["valor_contado"],
                           "diferenca": reaberto["diferenca"],
                           "justificativa": reaberto["justificativa"],
                           "saldo_inicial_anterior": reaberto["saldo_inicial"],
                           "saldo_inicial": saldo})
                    flash(f"Caixa de hoje reaberto. Ele tinha sido fechado às "
                          f"{str(reaberto['fechado_em'] or '')[11:16]} sem nenhum "
                          f"lançamento; saldo inicial agora R$ {saldo}.", "success")
                else:
                    flash(recusa, "warning")
                return redirect(url_for("caixa"))

            if acao == "abrir_geral":
                # O caixa da serventia, não o de quem clicou. A Parcela paga
                # espera este caixa; ao abrir, o que já estava pendente entra.
                import cobranca as CB
                hoje_d = date.today()
                criado = None
                with db.transaction() as con:
                    ja = CB.caixa_geral_de_hoje(con, hoje_d)
                    if not ja:
                        # Já fechado hoje, o INSERT não grava nada (T079): a
                        # tela não diz «aberto» sem ter aberto.
                        criado = banco(con).escrever(
                            """INSERT INTO cx_caixas
                               (data, operador_nome, saldo_inicial, aberto_em, situacao)
                               VALUES (%s,%s,%s,%s, 'ABERTO')
                               ON CONFLICT DO NOTHING RETURNING id""",
                            (hoje_d.isoformat(), CB.OPERADOR_DO_CAIXA_GERAL,
                             "0,00", db.now()))
                    feitos = CB.recolher_no_caixa_geral(
                        con, por=operador, agora=datetime.now())
                audit("CAIXA_GERAL_ABERTO", "CAIXA", None,
                      {"data": hoje_d.isoformat(), "entraram": len(feitos)})
                if ja:
                    flash(f"O caixa geral de hoje já está aberto. "
                          f"{len(feitos)} pagamento(s) da Parcela entraram agora.",
                          "warning" if not feitos else "success")
                elif not criado:
                    flash(f"Nenhum caixa geral foi aberto: o de hoje já foi fechado "
                          f"e não se reabre por aqui. Peça ao ADMIN para resolver. "
                          f"{len(feitos)} pagamento(s) da Parcela entraram agora.",
                          "warning")
                else:
                    flash(f"Caixa geral aberto. {len(feitos)} pagamento(s) da Parcela "
                          f"entraram como depósito prévio. Os itens do protocolo "
                          f"não foram quitados.", "success")
                return redirect(url_for("caixa"))

            if acao == "fechar_geral":
                import cobranca as CB
                geral = q1(
                    """SELECT * FROM cx_caixas
                        WHERE operador_nome=%s AND situacao='ABERTO' AND data=%s
                        ORDER BY id DESC LIMIT 1""",
                    (CB.OPERADOR_DO_CAIXA_GERAL, date.today().isoformat()))
                if not geral:
                    flash("O caixa geral de hoje não está aberto.", "warning")
                    return redirect(url_for("caixa"))
                lanc_geral = lancamentos_do_caixa(geral["id"])
                res_geral = resumo_caixa(lanc_geral, geral["saldo_inicial"])
                contado = centavos(request.form.get("valor_contado_geral"))
                diferenca = contado - res_geral["em_especie"]
                justificativa = (request.form.get("justificativa_geral") or "").strip()
                if diferenca and not justificativa:
                    flash(f"Há diferença de R$ {reais(abs(diferenca))} no caixa geral. "
                          f"Explique antes de fechar.", "danger")
                    return redirect(url_for("caixa"))
                with db.transaction() as con:
                    banco(con).escrever(
                        """UPDATE cx_caixas SET situacao='FECHADO', valor_esperado=%s,
                           valor_contado=%s, diferenca=%s, justificativa=%s,
                           fechado_em=%s, fechado_por=%s WHERE id=%s""",
                        (reais(res_geral["em_especie"]), reais(contado), reais(diferenca),
                         justificativa or None, db.now(), usuario_id(), geral["id"]))
                audit("CAIXA_GERAL_FECHADO", "CAIXA", geral["id"],
                      {"esperado": reais(res_geral["em_especie"]), "contado": reais(contado),
                       "diferenca": reais(diferenca)})
                flash(f"Caixa geral fechado. Esperado em espécie R$ "
                      f"{reais(res_geral['em_especie'])}, contado R$ {reais(contado)}.",
                      "warning" if diferenca else "success")
                return redirect(url_for("caixa"))

            if acao == "conferir":
                # A CONFERÊNCIA DO CAIXA FECHADO — um ato que não existia.
                #
                #   `conferido_por` e `conferido_em` estavam no esquema desde o
                #   começo e **nunca foram escritos**: NULL em 2.758 de 2.758.
                #   Não era esquecimento de preencher um campo — era um ato que
                #   o sistema não tinha.
                #
                #   FECHAR NÃO É CONFERIR, e são duas pessoas: quem atende
                #   fecha o próprio caixa e conta o próprio dinheiro; quem
                #   confere é o oficial ou o gerente, depois. Se fossem a mesma
                #   coisa, a conferência não valeria nada.
                #
                #   E por isso ela **não pode ser do próprio operador**: o
                #   sistema recusa, com a frase que diz por quê.
                alvo = q1("SELECT * FROM cx_caixas WHERE id=%s",
                          (numero_digitado(request.form.get("caixa_id")),))
                if not alvo:
                    flash("Não achei esse caixa.", "danger")
                    return redirect(url_for("caixa"))
                if str(alvo["situacao"] or "") != "FECHADO":
                    flash("Só se confere caixa fechado — este ainda está "
                          "aberto.", "danger")
                    return redirect(url_for("caixa"))
                if (alvo["operador_nome"] or "") == usuario_nome():
                    flash("Quem atendeu não confere o próprio caixa. A "
                          "conferência é do oficial ou do gerente — se fosse "
                          "da mesma pessoa, não valeria nada.", "danger")
                    return redirect(url_for("caixa"))
                # QUEM CONFERE É O OFICIAL OU O GERENTE (revisão de segurança
                # de 22/10/2026, M2): a regra estava escrita no texto acima e
                # não na rota — qualquer USER conferia o caixa do colega. Vem
                # depois da recusa do próprio caixa, que é a que fala de quem
                # clicou.
                if usuario_papel() not in ("ADMIN", "MANAGER"):
                    flash("A conferência do caixa é do oficial ou do gerente.",
                          "danger")
                    return redirect(url_for("caixa"))
                with db.transaction() as con:
                    banco(con).escrever(
                        """UPDATE cx_caixas SET conferido_por=%s, conferido_em=%s
                           WHERE id=%s AND conferido_em IS NULL""",
                        (usuario_id(), db.now(), alvo["id"]))
                audit("CAIXA_CONFERIDO", "CAIXA", alvo["id"],
                      {"data": alvo["data"], "operador": alvo["operador_nome"],
                       "diferenca": alvo["diferenca"]})
                flash(f"Caixa de {alvo['data']} conferido. Fica registrado "
                      f"quem conferiu e quando — é o que a correição pergunta.",
                      "success")
                return redirect(url_for("caixa"))

            # A CONFERÊNCIA VEM ANTES DESTA GUARDA, e é de propósito: ela é do
            # caixa de OUTRA pessoa, e quem confere não precisa ter caixa
            # aberto. O oficial que chega no fim do dia para conferir não abriu
            # caixa nenhum — e, com a guarda na frente, a tela mandava ele
            # abrir um para poder conferir o dos outros.
            if not aberto:
                flash("Abra o caixa antes de lançar.", "danger")
                return redirect(url_for("caixa"))

            if acao == "lancar":
                natureza = request.form.get("natureza") or "RECEBIMENTO"
                # O VALOR DE TERCEIRO NÃO SE DIGITA AQUI (F010, 25/11/2026): ele
                # nasce na tela da materialização, ligado ao pedido da CRC e ao
                # cartório de origem. Avulso, seria dinheiro alheio sem dono no caixa.
                if natureza in NATUREZAS_SO_DO_SISTEMA:
                    flash("«Valor de terceiro» se recebe na tela da materialização "
                          "(Registro Civil → Materializar certidão → valor do outro "
                          "cartório), que o liga ao pedido e ao cartório de origem. "
                          "Lançamento não feito.", "danger")
                    return redirect(url_for("caixa"))
                sentido = NATUREZAS.get(natureza, ("ENTRADA", ""))[0]
                # «Outra entrada»: quem lança diz se é receita do titular
                # (carnê-leão). Ordem do oficial, 26/10/2026.
                receita_titular = None
                if natureza == "OUTRA_ENTRADA":
                    resposta = request.form.get("receita_do_titular") or ""
                    if resposta not in ("0", "1"):
                        flash("«Outra entrada»: diga se é receita do titular (entra no "
                              "carnê-leão) ou não. Lançamento não feito.", "danger")
                        return redirect(url_for("caixa"))
                    receita_titular = int(resposta)
                valor = centavos(request.form.get("valor"))
                if valor <= 0:
                    flash("Informe um valor maior que zero.", "danger")
                    return redirect(url_for("caixa"))
                # O «A RECEBER PELA CRA» NÃO SE LANÇA AVULSO (T041): ele só
                # nasce na desistência da CRA, ligado ao ato.
                if (request.form.get("forma_pagamento") or "").strip().upper() \
                        in FORMAS_SO_DO_SISTEMA:
                    flash(f"{FRASE_DA_FORMA_SO_DO_SISTEMA} Lançamento não feito.",
                          "danger")
                    return redirect(url_for("caixa"))
                # Duas coisas diferentes que ja se chamaram "numero" aqui: o do
                # protocolo, que o usuario digita, e o de ordem do lancamento,
                # que o sistema gera. Nomes distintos para nao trocar um pelo outro.
                numero_protocolo = (request.form.get("protocolo") or "").strip()
                prot = (q1("SELECT id FROM cx_protocolos WHERE numero=%s",
                           (numero_protocolo,)) if numero_protocolo else None)
                if numero_protocolo and not prot:
                    flash(f"O protocolo {numero_protocolo} não existe. "
                          f"Lançamento não feito.", "danger")
                    return redirect(url_for("caixa"))
                with db.transaction() as con:
                    bd = banco(con)
                    bd.travar("cx_lancamentos.numero")
                    # O anterior se lê DEPOIS da trava: lido antes, dois
                    # lançamentos ao mesmo tempo encadeavam no mesmo hash.
                    anterior = bd.um(
                        """SELECT hash_lancamento FROM cx_lancamentos
                           WHERE caixa_id=%s ORDER BY id DESC LIMIT 1""",
                        (aberto["id"],))
                    h = hash_lancamento(aberto["id"], date.today().isoformat(), natureza,
                                        reais(valor), request.form.get("descricao") or "",
                                        anterior["hash_lancamento"] if anterior else None)
                    ano = date.today().year
                    ultimo = bd.valor(
                        "SELECT MAX(numero) AS n FROM cx_lancamentos WHERE ano=%s",
                        (ano,))
                    numero_ordem = int((ultimo or 0)) + 1
                    bd.escrever(
                        """INSERT INTO cx_lancamentos
                           (numero, ano, caixa_id, protocolo_id, data, hora,
                            natureza, sentido,
                            forma_pagamento, descricao, pagador, pagador_documento,
                            valor, emolumentos, ferc, fadep, femp, ferrfis, selo,
                            hash_lancamento, criado_em, receita_do_titular)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (numero_ordem, ano, aberto["id"], prot["id"] if prot else None,
                         date.today().isoformat(), datetime.now().strftime("%H:%M"),
                         natureza, sentido,
                         request.form.get("forma_pagamento"),
                         (request.form.get("descricao") or "").strip() or None,
                         (request.form.get("pagador") or "").strip() or None,
                         (request.form.get("pagador_documento") or "").strip() or None,
                         reais(valor),
                         *[reais(centavos(request.form.get(f))) if request.form.get(f)
                           else None
                           for f in ("emolumentos", "ferc", "fadep", "femp", "ferrfis")],
                         (request.form.get("selo") or "").strip() or None,
                         h, db.now(), receita_titular))
                audit("CAIXA_LANCAMENTO", "CAIXA", aberto["id"],
                      {"numero": f"{numero_ordem}/{ano}", "natureza": natureza,
                       "valor": reais(valor)})
                flash(f"Lançamento nº {numero_ordem}/{ano} — R$ {reais(valor)}.", "success")
                _avisar_separacao(natureza, request.form.get("forma_pagamento"),
                                  request.form, f"{numero_ordem}/{ano}")
                return redirect(url_for("caixa"))

            if acao == "estornar":
                lid = numero_digitado(request.form.get("lancamento_id"))
                motivo = (request.form.get("motivo") or "").strip()
                if not motivo:
                    flash("O estorno precisa de motivo.", "danger")
                    return redirect(url_for("caixa"))
                with db.transaction() as con:
                    bd = banco(con)
                    # A marca `estornado` se lê e se grava aqui dentro, com a
                    # linha presa: lida antes, dois cliques estornavam o mesmo
                    # lançamento duas vezes.
                    bd._escrita()
                    orig = bd.um("SELECT * FROM cx_lancamentos WHERE id=%s FOR UPDATE",
                                 (lid,))
                    if not orig or orig["estornado"]:
                        flash("Lançamento não encontrado ou já estornado.", "danger")
                        return redirect(url_for("caixa"))
                    # O VALOR DE TERCEIRO JÁ REPASSADO não se estorna (F010):
                    # o dinheiro já está no outro cartório.
                    recusa = (RMR.recusa_ao_desfazer(con, lid)
                              or PAR.recusa_do_estorno(con, orig))
                    if recusa:
                        flash(recusa, "danger")
                        return redirect(url_for("caixa"))
                    # ESTORNO DE CAIXA JÁ FECHADO É DE DUAS PESSOAS (22/10/2026,
                    # M2) — ver `segunda_assinatura_do_estorno`.
                    if int(orig["caixa_id"] or 0) != int(aberto["id"]):
                        recusa = segunda_assinatura_do_estorno(
                            db, papel=usuario_papel(), usuario_id=usuario_id(),
                            aprovador=request.form.get("aprovador"),
                            senha=request.form.get("aprovador_senha"))
                        if recusa:
                            flash(recusa, "danger")
                            return redirect(url_for("caixa"))
                    estorno_id = bd.escrever(
                        """INSERT INTO cx_lancamentos
                           (caixa_id, protocolo_id, data, hora, natureza, sentido,
                            descricao, valor, estorna_id, motivo_estorno, criado_em)
                           VALUES (%s,%s,%s,%s, 'ESTORNO','ESTORNO', %s,%s,%s,%s,%s)
                           RETURNING id""",
                        (aberto["id"], orig["protocolo_id"], date.today().isoformat(),
                         datetime.now().strftime("%H:%M"),
                         f"Estorno do lançamento {lid}: {motivo}",
                         orig["valor"], lid, motivo, db.now()))[0]["id"]
                    bd.escrever(
                        """UPDATE cx_lancamentos SET estornado=1, estornado_por_id=%s,
                           motivo_estorno=%s WHERE id=%s""",
                        (int(estorno_id), motivo, lid))
                    # O DEVIDO VOLTA (T041): o devido a posteriori que este
                    # lançamento fechou (`pt_emolumentos_diferidos`) volta a
                    # PENDENTE — o título deve de novo o que o caixa devolveu.
                    devidos_devolvidos = PAR.devolver_o_devido(con, lid)
                    # F13: o estorno desfaz a quitacao do item e devolve o
                    # protocolo a A_PAGAR quando ainda houver item em aberto.
                    bd.escrever(
                        """UPDATE cx_protocolo_atos
                              SET quitado=0, quitado_em=NULL, quitado_por=NULL,
                                  lancamento_id=NULL
                            WHERE lancamento_id=%s""",
                        (lid,))
                    if orig["protocolo_id"]:
                        pendente = bd.um(
                            """SELECT COUNT(*) AS n FROM cx_protocolo_atos
                               WHERE protocolo_id=%s AND COALESCE(quitado,0)=0""",
                            (orig["protocolo_id"],))
                        n_pend = int((pendente["n"] if pendente else 0) or 0)
                        if n_pend > 0:
                            bd.escrever(
                                """UPDATE cx_protocolos SET situacao='A_PAGAR'
                                   WHERE id=%s AND situacao='PAGO'""",
                                (orig["protocolo_id"],))
                audit("CAIXA_ESTORNO", "CAIXA", aberto["id"],
                      {"lancamento": lid, "motivo": motivo,
                       "devidos_devolvidos": devidos_devolvidos,
                       "caixa_do_lancamento": orig["caixa_id"],
                       "aprovador": (request.form.get("aprovador") or "").strip() or None})
                flash("Estornado. A quitação do item foi desfeita; o lançamento "
                      "original continua na lista, marcado.",
                      "success")
                return redirect(url_for("caixa"))

            if acao == "editar":
                lid = numero_digitado(request.form.get("lancamento_id"))
                l = q1("SELECT * FROM cx_lancamentos WHERE id=%s", (lid,))
                if not l or l["excluido"] or l["estornado"]:
                    flash("Lançamento não encontrado, já excluído ou estornado.", "danger")
                    return redirect(url_for("caixa"))
                if l["caixa_id"] != aberto["id"]:
                    flash("Só se edita lançamento do caixa aberto. Em caixa fechado, "
                          "a correção é por estorno.", "danger")
                    return redirect(url_for("caixa"))
                # O que havia antes fica guardado. Editar sem historico e o
                # mesmo que apagar.
                antes = {c: l[c] for c in ("valor", "natureza", "forma_pagamento",
                                           "descricao", "pagador", "pagador_documento",
                                           "emolumentos", "ferc", "fadep", "femp",
                                           "ferrfis", "selo")}
                historico = json.loads(l["historico"] or "[]")
                historico.append({"em": db.now(), "por": usuario_nome(), "antes": antes})
                novo_valor = centavos(request.form.get("valor"))
                if novo_valor <= 0:
                    flash("Informe um valor maior que zero.", "danger")
                    return redirect(url_for("caixa"))
                natureza = request.form.get("natureza") or l["natureza"]
                # O VALOR DE TERCEIRO NÃO SE EDITA NEM SE CRIA POR EDIÇÃO (F010):
                # o valor e o pedido moram no registro do pedido da CRC, e mudar só o
                # lançamento deixaria os dois dizendo coisas diferentes.
                if (l["natureza"] in NATUREZAS_SO_DO_SISTEMA
                        or natureza in NATUREZAS_SO_DO_SISTEMA):
                    flash("Valor de terceiro não se altera no caixa: estorne-o e "
                          "receba de novo na tela da materialização. Alteração não "
                          "feita.", "danger")
                    return redirect(url_for("caixa"))
                # O «A RECEBER PELA CRA» (T041) não se cria nem se desfaz por
                # edição: ele é do ato, e o devido que ele fechou só volta pelo
                # estorno.
                if ((l["forma_pagamento"] or "") in FORMAS_SO_DO_SISTEMA
                        or (request.form.get("forma_pagamento") or "").strip().upper()
                        in FORMAS_SO_DO_SISTEMA):
                    flash("«A receber pela CRA» não se altera no caixa: a correção "
                          "é por estorno, que devolve o devido ao título. "
                          "Alteração não feita.", "danger")
                    return redirect(url_for("caixa"))
                receita_titular = None
                if natureza == "OUTRA_ENTRADA":
                    anterior = dict(l).get("receita_do_titular")
                    resposta = (request.form.get("receita_do_titular")
                                or ("" if anterior is None else str(anterior)))
                    if resposta not in ("0", "1"):
                        flash("«Outra entrada»: diga se é receita do titular (entra no "
                              "carnê-leão) ou não. Alteração não feita.", "danger")
                        return redirect(url_for("caixa"))
                    receita_titular = int(resposta)
                antes["receita_do_titular"] = dict(l).get("receita_do_titular")
                with db.transaction() as con:
                    banco(con).escrever(
                        """UPDATE cx_lancamentos SET valor=%s, natureza=%s, sentido=%s,
                           forma_pagamento=%s, descricao=%s, pagador=%s,
                           pagador_documento=%s, emolumentos=%s, ferc=%s, fadep=%s,
                           femp=%s, ferrfis=%s, selo=%s, editado_em=%s, editado_por=%s,
                           historico=%s, receita_do_titular=%s WHERE id=%s""",
                        (reais(novo_valor), natureza,
                         NATUREZAS.get(natureza, (l["sentido"], ""))[0],
                         request.form.get("forma_pagamento") or l["forma_pagamento"],
                         (request.form.get("descricao") or "").strip() or None,
                         (request.form.get("pagador") or "").strip() or None,
                         (request.form.get("pagador_documento") or "").strip() or None,
                         *[reais(centavos(request.form.get(f))) if request.form.get(f)
                           else None
                           for f in ("emolumentos", "ferc", "fadep", "femp", "ferrfis")],
                         (request.form.get("selo") or "").strip() or None,
                         db.now(), usuario_nome(),
                         json.dumps(historico, ensure_ascii=False), receita_titular, lid))
                audit("CAIXA_LANCAMENTO_EDITADO", "CAIXA", aberto["id"],
                      {"lancamento": lid, "antes": antes,
                       "depois": reais(novo_valor)})
                flash("Lançamento alterado. O valor anterior ficou guardado no "
                      "histórico do próprio lançamento.", "success")
                _avisar_separacao(natureza, request.form.get("forma_pagamento")
                                  or l["forma_pagamento"], request.form)
                return redirect(url_for("caixa"))

            if acao == "excluir":
                lid = numero_digitado(request.form.get("lancamento_id"))
                motivo = (request.form.get("motivo") or "").strip()
                if not motivo:
                    flash("A exclusão precisa de motivo.", "danger")
                    return redirect(url_for("caixa"))
                l = q1("SELECT * FROM cx_lancamentos WHERE id=%s", (lid,))
                if not l or l["excluido"]:
                    flash("Lançamento não encontrado ou já excluído.", "danger")
                    return redirect(url_for("caixa"))
                if l["caixa_id"] != aberto["id"]:
                    flash("Só se exclui lançamento do caixa aberto. Em caixa fechado, "
                          "a correção é por estorno.", "danger")
                    return redirect(url_for("caixa"))
                if l["recibo_id"]:
                    flash("Este lançamento tem recibo emitido. Cancele o recibo antes — "
                          "o cliente tem uma via na mão.", "danger")
                    return redirect(url_for("caixa"))
                if (l["forma_pagamento"] or "") in FORMAS_SO_DO_SISTEMA:
                    flash("«A receber pela CRA» não se exclui: a correção é por "
                          "estorno, que devolve o devido ao título.", "danger")
                    return redirect(url_for("caixa"))
                with db.connect() as con:
                    recusa = RMR.recusa_ao_desfazer(con, lid)
                if recusa:
                    flash(recusa, "danger")
                    return redirect(url_for("caixa"))
                with db.transaction() as con:
                    banco(con).escrever(
                        """UPDATE cx_lancamentos SET excluido=1, motivo_exclusao=%s,
                           excluido_em=%s, excluido_por=%s WHERE id=%s""",
                        (motivo, db.now(), usuario_nome(), lid))
                audit("CAIXA_LANCAMENTO_EXCLUIDO", "CAIXA", aberto["id"],
                      {"lancamento": lid, "valor": l["valor"], "motivo": motivo})
                flash("Lançamento excluído. Sai das contas e some da lista, mas o "
                      "registro fica guardado com o motivo — caixa que perde linha "
                      "sem rastro não se explica em correição.", "success")
                return redirect(url_for("caixa"))

            if acao == "fechar":
                lanc = lancamentos_do_caixa(aberto["id"])
                res = resumo_caixa(lanc, aberto["saldo_inicial"])
                contado = centavos(request.form.get("valor_contado"))
                diferenca = contado - res["em_especie"]
                justificativa = (request.form.get("justificativa") or "").strip()
                if diferenca and not justificativa:
                    flash(f"Há diferença de R$ {reais(abs(diferenca))}. "
                          f"Explique antes de fechar.", "danger")
                    return redirect(url_for("caixa"))
                with db.transaction() as con:
                    # QUEM FECHOU, E NÃO SÓ QUANDO — a coluna existia desde
                    # sempre e ninguém a preenchia. Medido: `fechado_por` NULL
                    # em 2.755 de 2.755 caixas fechados.
                    #
                    #   Fechamento de caixa é ato de dinheiro, e a pergunta que
                    #   a correição faz é «quem fechou este dia». A auditoria
                    #   guardava o nome, mas quem lê o caixa não abre a
                    #   auditoria: lê o caixa.
                    banco(con).escrever(
                        """UPDATE cx_caixas SET situacao='FECHADO', valor_esperado=%s,
                           valor_contado=%s, diferenca=%s, justificativa=%s,
                           fechado_em=%s, fechado_por=%s WHERE id=%s""",
                        (reais(res["em_especie"]), reais(contado), reais(diferenca),
                         justificativa or None, db.now(), usuario_id(),
                         aberto["id"]))
                audit("CAIXA_FECHADO", "CAIXA", aberto["id"],
                      {"esperado": reais(res["em_especie"]), "contado": reais(contado),
                       "diferenca": reais(diferenca)})
                flash(f"Caixa fechado. Esperado R$ {reais(res['em_especie'])}, "
                      f"contado R$ {reais(contado)}, diferença R$ {reais(diferenca)}.",
                      "warning" if diferenca else "success")
                return redirect(url_for("caixa"))

        lanc = lancamentos_do_caixa(aberto["id"]) if aberto else []
        res = resumo_caixa(lanc, aberto["saldo_inicial"] if aberto else 0)
        anteriores = q("""SELECT * FROM cx_caixas WHERE operador_nome=%s
                          ORDER BY data DESC LIMIT 15""", (operador,))
        # SÓ O QUE A VERIFICAÇÃO AUTOMÁTICA APONTOU (30/11/2026): o caixa que
        # fecha não pede a conferência de ninguém.
        #
        # O QUE ESPERA CONFERÊNCIA — e nunca o do próprio operador.
        #
        #   Quem atende fecha o próprio caixa e conta o próprio dinheiro; quem
        #   confere é outro. Mostrar aqui o caixa de quem está olhando faria a
        #   tela oferecer o que a rota recusa.
        #
        #   E a lista é dos **não conferidos**: caixa já conferido sai dela, ou
        #   ela cresce até ninguém olhar mais — a lição do alarme que soa
        #   sempre.
        a_conferir = q("""SELECT * FROM cx_caixas
                           WHERE situacao='FECHADO' AND conferido_em IS NULL
                             AND operador_nome <> %s AND id = ANY(%s)
                           ORDER BY data DESC, id DESC LIMIT 30""",
                       (operador, sorted(_caixas_com_problema())))
        import cobranca as CB
        caixa_geral = q1(
            """SELECT * FROM cx_caixas
                WHERE operador_nome=%s AND situacao='ABERTO' AND data=%s
                ORDER BY id DESC LIMIT 1""",
            (CB.OPERADOR_DO_CAIXA_GERAL, date.today().isoformat()))
        lanc_geral = lancamentos_do_caixa(caixa_geral["id"]) if caixa_geral else []
        resumo_geral = resumo_caixa(lanc_geral, caixa_geral["saldo_inicial"] if caixa_geral else 0)
        return render_template("caixa.html", aberto=aberto, lancamentos=lanc,
                               resumo=res, anteriores=anteriores,
                               a_conferir=a_conferir, operador=operador,
                               caixa_geral=caixa_geral, resumo_geral=resumo_geral,
                               FORMAS=FORMAS_PAGAMENTO, NATUREZAS=NATUREZAS,
                               NATUREZAS_DO_BALCAO=NATUREZAS_DO_BALCAO,
                               NATUREZAS_SO_DO_SISTEMA=NATUREZAS_SO_DO_SISTEMA,
                               reais=reais, hoje=date.today().isoformat())

    # -------------------------------------------------- depósito prévio

    @app.route("/caixa/depositos", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_depositos():
        """Dinheiro que entra antes do ato e vai sendo consumido.

        O saldo é sempre recalculado a partir do que entrou menos o que foi
        usado — nunca guardado como número solto que alguém edita. Assim ele
        não pode divergir do movimento que o sustenta.

        O TIPO DO SERVIÇO — a segunda metade do relato #50, «informações do
        tipo de serviço». A data do depósito foi a primeira, feita em 15/09.
        São DOIS campos, porque são duas perguntas: a **atribuição** («de que
        cartório é este dinheiro», o que se soma num relatório) e o **serviço**
        (qual item do catálogo da casa ele adianta, o que se confere contra o
        que foi cobrado).

        Os dois são OPCIONAIS, e isso é decisão do oficial em 17/09/2026:
        medido, **8 dos 14 depósitos não têm vínculo nenhum**, e o dinheiro
        deixado «para quando o título chegar» é legítimo. A lista declara
        quantos estão sem tipo em vez de recusar o que a casa sempre fez.

        E eles não se perguntam quando o vínculo já responde: o protocolo do
        balcão grava a própria atribuição, a prenotação é do Registro de
        Imóveis e o ato de livro é das Notas. Por isso as telas que criam
        depósito com vínculo não têm campo nenhum — só esta, onde o dinheiro
        costuma chegar solto.
        """
        operador = usuario_nome()

        if request.method == "POST":
            acao = request.form.get("acao")

            if acao == "novo":
                valor = centavos(request.form.get("valor"))
                depositante = (request.form.get("depositante") or "").strip()
                if valor <= 0 or not depositante:
                    flash("Informe o depositante e um valor maior que zero.", "danger")
                    return redirect(url_for("caixa_depositos"))
                aberto = caixa_aberto(operador)
                # RELATO #50: a data do depósito é a do PAPEL, e pode não ser
                # hoje — dinheiro deixado na sexta e registrado na segunda.
                #
                # Ela vale só para `cx_depositos.data`. A numeração e o
                # lançamento no caixa continuam de hoje, porque a gaveta conta
                # o dinheiro quando ele entra; lançar com a data do papel
                # mexeria no caixa de um dia já conferido, que é o defeito que
                # a conferência do caixa existe para impedir.
                informada = (request.form.get("data") or "").strip()
                try:
                    data_do_deposito = (date.fromisoformat(informada)
                                        if informada else None)
                except ValueError:
                    flash("A data do depósito não é uma data válida.",
                          "danger")
                    return redirect(url_for("caixa_depositos"))
                # O PROTOCOLO DO ORÇAMENTO (LD06; CN-MA art. 198, I e VI). O
                # orçamento de mais de um ato se monta no protocolo — o «mero
                # cálculo» é um protocolo —, e o depósito que aponta para ele
                # guarda os itens com os fundos. Número que não existe é
                # recusado antes de gravar: depósito apontado para o nada é a
                # coluna I vazia que o livro acusa.
                numero_protocolo = (request.form.get("protocolo") or "").strip()
                protocolo_id = None
                if numero_protocolo:
                    achado = q1("""SELECT id FROM cx_protocolos WHERE numero=%s
                                   ORDER BY id LIMIT 1""", (numero_protocolo,))
                    if not achado:
                        flash(f"O protocolo {numero_protocolo} não existe.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    protocolo_id = int(achado["id"])
                # A CRIAÇÃO DO DEPÓSITO VIVE EM `caixa_depositos.py`, e não aqui.
                #
                #   Ela passou a ser chamada também pela tela do título do
                #   Registro de Imóveis — é lá que o apresentante deixa o
                #   adiantamento. Copiar as trinta linhas para o `ri_web` seria
                #   a mesma armadilha que produziu o defeito da função do
                #   usuário: a mesma regra em dois arquivos, e um deles
                #   divergindo em silêncio.
                with db.transaction() as con:
                    try:
                        feito = DEP.criar(
                            con, valor_centavos=valor, depositante=depositante,
                            agora=db.now(),
                            documento=request.form.get("depositante_documento"),
                            observacao=request.form.get("observacao"),
                            forma_pagamento=request.form.get("forma_pagamento"),
                            caixa_id=aberto["id"] if aberto else None,
                            protocolo_id=protocolo_id,
                            # O TIPO DO SERVIÇO — relato #50, segunda metade.
                            # Opcional, e o que vier é conferido lá dentro: uma
                            # atribuição fora do vocabulário ou um serviço que
                            # não está no catálogo viram uma linha que nenhum
                            # filtro acha depois, que é justamente o que o
                            # relato pediu para poder achar.
                            atribuicao=request.form.get("atribuicao"),
                            servico_codigo=(request.form.get("servico_codigo")
                                            or None),
                            data_do_deposito=data_do_deposito,
                            outro_pagamento_motivo=_outro_pagamento_do_form())
                    except ValueError as erro:
                        flash(str(erro), "danger")
                        return redirect(url_for("caixa_depositos"))
                audit("DEPOSITO_PREVIO_CRIADO", "DEPOSITO", feito["id"],
                      {"numero": feito["numero"], "depositante": depositante,
                       "valor": feito["valor"], "data": feito["data"],
                       "atribuicao": feito["atribuicao"],
                       "servico": feito["servico_codigo"],
                       **({"outro_pagamento": feito["outro_pagamento"]}
                          if feito.get("outro_pagamento") else {})})
                # A data informada aparece na frase: quem registra o papel de
                # sexta na segunda precisa ver que o sistema entendeu, e não
                # que gravou a data de hoje.
                quando = (f" com a data de {feito['data'][8:10]}/{feito['data'][5:7]}"
                          f"/{feito['data'][:4]}"
                          if data_do_deposito
                          and data_do_deposito != date.today() else "")
                # E o tipo sai na frase pelo mesmo motivo: quem escolheu precisa
                # ver que foi entendido, e não descobrir na lista depois.
                de_que = (f" — {DEP.ATRIBUICOES[feito['atribuicao']]}"
                          if feito["atribuicao"] else "")
                orcamento = feito.get("orcamento")
                flash(f"Depósito {feito['numero']} — R$ {feito['valor']} registrado"
                      f"{quando}{de_que}"
                      + (" e lançado no caixa." if feito["lancado_no_caixa"]
                         else ". Abra o caixa para que ele entre no movimento do dia.")
                      + (f" Orçamento de R$ {orcamento['soma']['total']} guardado, "
                         f"pelos valores de {orcamento['de_onde']}."
                         if orcamento else ""),
                      "success")
                # SEM ORÇAMENTO O DEPÓSITO ENTRA — o oficial decidiu em
                # 17/09/2026 que o tipo é opcional —, mas a tela diz o que o
                # livro vai cobrar (art. 198, VI) e o recibo não vai trazer
                # (art. 197).
                if not orcamento:
                    flash("Este depósito ficou sem orçamento: informe o serviço ou o "
                          "protocolo do orçamento, senão o recibo sai sem a "
                          "discriminação dos valores previstos (CN-MA art. 197) e o "
                          "livro aponta a falta (art. 198, VI).", "warning")
                # A DIVERGÊNCIA SAI DEPOIS, e em aviso: o depósito foi
                # registrado — o vínculo manda —, mas alguém precisa conferir
                # qual dos dois está certo. Some-la seria gravar dinheiro
                # classificado de um jeito que a tela não mostrou.
                if feito.get("aviso"):
                    flash(feito["aviso"], "warning")
                return redirect(url_for("caixa_depositos"))

            if acao == "gravar_tipos":
                # RELATO #50: preencher o tipo dos depósitos ANTIGOS que têm
                # vínculo. É fato lido do protocolo/prenotação, não palpite —
                # decisão do oficial em 17/09/2026 —, e por isso o botão não
                # pergunta nada: o que não tem vínculo fica sem tipo, e a lista
                # declara isso em vez de inventar um.
                #
                # Só ADMIN e MANAGER: muda a classificação de dinheiro que já
                # entrou, e é o tipo de coisa que se faz uma vez, com o número
                # do que mudou na tela.
                if usuario_papel() not in ("ADMIN", "MANAGER"):
                    flash("Preencher o tipo dos depósitos antigos é do oficial "
                          "ou do gerente.", "danger")
                    return redirect(url_for("caixa_depositos"))
                with db.transaction() as con:
                    feito = DEP.gravar_tipos_do_vinculo(con)
                if feito["gravados"]:
                    audit("DEPOSITO_PREVIO_TIPO_DO_VINCULO", "DEPOSITO", 0, feito)
                flash(f"Tipo preenchido pelo vínculo em {feito['gravados']} "
                      f"depósito(s)"
                      + (f", {feito['com_servico']} também com o serviço do "
                         f"protocolo" if feito["com_servico"] else "")
                      + f". {feito['sem_tipo']} continuam sem tipo — o vínculo "
                        f"não os declara, e é um a um.",
                      "success" if feito["gravados"] else "warning")
                return redirect(url_for("caixa_depositos"))

            if acao == "usar":
                did = numero_digitado(request.form.get("deposito_id"))
                usar = centavos(request.form.get("valor_usar"))
                numero = (request.form.get("protocolo") or "").strip()
                aberto = caixa_aberto(operador)
                with db.transaction() as con:
                    bd = banco(con)
                    bd._escrita()
                    prot = bd.um("""SELECT id FROM cx_protocolos WHERE numero=%s
                                    ORDER BY id LIMIT 1""",
                                 (numero,)) if numero else None
                    if numero and not prot:
                        flash(f"O protocolo {numero} não existe.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    # OS ITENS A PAGAR DO PROTOCOLO SE PRENDEM ANTES DO
                    # DEPÓSITO (LD06), na ordem do selo (item → depósito): o
                    # «usar» passou a quitá-los, e o selo do mesmo protocolo
                    # prende nessa ordem.
                    a_pagar = DEP.prender_itens_a_pagar(bd, prot["id"]) if prot else []
                    # O SALDO SE LÊ AQUI DENTRO, COM A LINHA PRESA (FOR
                    # UPDATE): lido antes da transação, dois cliques no mesmo
                    # depósito gastavam o mesmo saldo duas vezes.
                    d = bd.um("SELECT * FROM cx_depositos WHERE id=%s FOR UPDATE",
                              (did,))
                    if not d or d["encerrado"]:
                        flash("Depósito não encontrado ou já encerrado.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    saldo = centavos(d["saldo"])
                    if usar <= 0 or usar > saldo:
                        flash(f"O depósito tem saldo de R$ {reais(saldo)}. "
                              f"Não dá para usar R$ {reais(usar)}.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    # PROTOCOLO JÁ QUITADO NÃO RECEBE «USAR» (verificação do
                    # #686, 04/12/2026). Sem item a pagar, o valor inteiro
                    # virava um lançamento de uso solto — receita nova de um
                    # ato já pago. Foi o caminho da receita em dobro de
                    # novembro/2026 (G020): o boleto baixado à mão no item e,
                    # depois, o depósito do mesmo boleto «usado» no protocolo.
                    if prot and not a_pagar and bd.valor(
                            "SELECT count(*) FROM cx_protocolo_atos WHERE protocolo_id=%s",
                            (prot["id"],)):
                        flash(f"O protocolo {numero} já está quitado: usar o depósito nele "
                              f"contaria a mesma receita duas vezes. Se o cliente pagou a "
                              f"mais, devolva o saldo; se o dinheiro é de outro serviço, use-o "
                              f"no protocolo desse serviço.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    # «USAR» NO PROTOCOLO QUITA O ITEM (LD06; CN-MA art. 202).
                    # Baixava o saldo e deixava o item a pagar: a trava do selo
                    # pedia o pagamento de novo e o caixa o cobrava em dinheiro.
                    # Agora o valor quita os itens inteiros que ele cobre, pelo
                    # mesmo débito do quadro «Selo e caixa».
                    quitados = DEP.quitar_itens_com_o_deposito(
                        bd, int(d["id"]), a_pagar, usar, agora=db.now(),
                        quem=operador)
                    pelos_itens = sum(int(f["valor_centavos"]) for f in quitados)
                    novo = saldo - usar
                    bd.escrever(
                        """UPDATE cx_depositos SET saldo=%s, encerrado=%s,
                           protocolo_id=COALESCE(%s, protocolo_id), atualizado_em=%s
                           WHERE id=%s""",
                        (reais(novo), 1 if novo == 0 else 0,
                         prot["id"] if prot else None, db.now(), did))
                    if aberto:
                        # Consumir depósito NÃO é entrada nova de dinheiro: o
                        # valor já entrou quando foi depositado. Lança-se o uso
                        # para deixar rastro, sem mexer no saldo em espécie.
                        bd.escrever(
                            """INSERT INTO cx_lancamentos
                               (caixa_id, protocolo_id, data, hora, natureza,
                                sentido, forma_pagamento, descricao, pagador,
                                valor, criado_em)
                               VALUES (%s,%s,%s,%s, 'RECEBIMENTO','ENTRADA',
                                       'DEPOSITO_PREVIO', %s,%s,%s,%s)""",
                            (aberto["id"], prot["id"] if prot else None,
                             date.today().isoformat(), datetime.now().strftime("%H:%M"),
                             f"Uso do depósito prévio nº {did}"
                             + (f" no protocolo {numero}" if numero else ""),
                             d["depositante"], reais(usar), db.now()))
                # O RASTRO DE CADA PARTE NUM LUGAR SÓ. O que quitou item já
                # está em `cx_deposito_usos`, com o item — é de lá que o livro
                # lê a conversão com o ato (art. 198, IV); só o resto vai como
                # uso solto. Escrito nos dois, o livro contaria o mesmo
                # dinheiro duas vezes.
                resto = usar - pelos_itens
                if quitados:
                    audit("DEPOSITO_PREVIO_ITENS_QUITADOS", "DEPOSITO", did,
                          {"protocolo": numero, "valor": reais(pelos_itens),
                           "itens": [{"item": int(f["item"]["id"]),
                                      "codigo": f["item"]["codigo_ato"],
                                      "valor": reais(f["valor_centavos"])}
                                     for f in quitados]})
                if resto:
                    audit("DEPOSITO_PREVIO_USADO", "DEPOSITO", did,
                          {"usado": reais(resto), "saldo": reais(novo),
                           "protocolo": numero})
                quais = ", ".join(str(f["item"]["codigo_ato"] or f["item"]["id"])
                                  for f in quitados)
                flash(f"R$ {reais(usar)} consumidos. Saldo do depósito: R$ {reais(novo)}."
                      + (f" Quitado(s) com o depósito no protocolo {numero}: {quais}"
                         f" — R$ {reais(pelos_itens)}." if quitados else "")
                      + (" Depósito encerrado." if novo == 0 else ""), "success")
                # O ITEM QUE O VALOR NÃO COBRE CONTINUA A PAGAR, e a tela diz:
                # é o item que o balcão cobraria de novo sem saber que parte do
                # dinheiro do cliente já foi usada neste protocolo.
                if a_pagar and len(quitados) < len(a_pagar):
                    flash(f"{len(a_pagar) - len(quitados)} item(ns) do protocolo "
                          f"{numero} continua(m) a pagar: o valor usado não cobre "
                          f"o preço inteiro dele(s).", "warning")
                return redirect(url_for("caixa_depositos"))

            if acao == "devolver":
                did = numero_digitado(request.form.get("deposito_id"))
                motivo = (request.form.get("motivo") or "").strip()
                aberto = caixa_aberto(operador)
                with db.transaction() as con:
                    bd = banco(con)
                    # FOR UPDATE, como no `usar`: o que se devolve é o saldo
                    # de agora, e não o de antes de outro clique gastar parte.
                    bd._escrita()
                    d = bd.um("SELECT * FROM cx_depositos WHERE id=%s FOR UPDATE",
                              (did,))
                    if not d or d["encerrado"]:
                        flash("Depósito não encontrado ou já encerrado.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    saldo = centavos(d["saldo"])
                    if not aberto:
                        flash("Abra o caixa para devolver: o dinheiro sai da gaveta.", "danger")
                        return redirect(url_for("caixa_depositos"))
                    bd.escrever(
                        """UPDATE cx_depositos SET saldo='0,00', encerrado=1,
                           observacao=COALESCE(observacao,'') || %s, atualizado_em=%s
                           WHERE id=%s""",
                        (f" | Devolvido em {date.today().isoformat()}: {motivo}",
                         db.now(), did))
                    bd.escrever(
                        """INSERT INTO cx_lancamentos
                           (caixa_id, data, hora, natureza, sentido, descricao,
                            pagador, valor, criado_em)
                           VALUES (%s,%s,%s, 'DEVOLUCAO','SAIDA', %s,%s,%s,%s)""",
                        (aberto["id"], date.today().isoformat(),
                         datetime.now().strftime("%H:%M"),
                         f"Devolução do depósito prévio nº {did}: {motivo}",
                         d["depositante"], reais(saldo), db.now()))
                audit("DEPOSITO_PREVIO_DEVOLVIDO", "DEPOSITO", did,
                      {"valor": reais(saldo), "motivo": motivo})
                flash(f"R$ {reais(saldo)} devolvidos ao depositante.", "success")
                return redirect(url_for("caixa_depositos"))

        busca = (request.args.get("busca") or "").strip()
        mostrar = (request.args.get("mostrar") or "ABERTOS").upper()
        # O FILTRO POR TIPO — a segunda metade do relato #50, e a razão de os
        # dois campos existirem: «régua que erra o endereço acusa quem está
        # certo», e aqui é a régua que não somava. O `SEM` é o que faz a lista
        # prestar contas: sem ele, os 8 depósitos sem tipo sumiriam de qualquer
        # filtro e ninguém saberia que faltam.
        filtro = (request.args.get("atribuicao") or "").strip().upper()
        if filtro and filtro != "SEM" and filtro not in DEP.ATRIBUICOES:
            filtro = ""
        # As colunas vão qualificadas com `d.` desde aqui: a consulta agora tem
        # quatro tabelas, e `encerrado` sem dono é ambíguo para o SQLite no dia
        # em que outra delas ganhar uma coluna de mesmo nome.
        onde, params = ["1=1"], []
        if mostrar == "ABERTOS":
            onde.append("d.encerrado=0")
        if busca:
            onde.append("(d.depositante ILIKE %s OR d.depositante_documento ILIKE %s)")
            params += [f"%{busca}%", f"%{busca}%"]
        if filtro == "SEM":
            onde.append("d.atribuicao IS NULL")
        elif filtro:
            onde.append("d.atribuicao=%s")
            params.append(filtro)

        # O ESPELHO: cada depósito diz a que título ou ato pertence, e leva até
        # ele. Nascendo em três telas diferentes, sem isto o dinheiro ficaria no
        # caixa sem dizer a que veio — e quem confere no fim do dia não teria
        # como saber.
        rows = [dict(r) for r in
                q(f"""{DEP.SQL_COM_VINCULO}
                      WHERE {' AND '.join(onde)}
                      ORDER BY d.encerrado, d.data DESC, d.id LIMIT 300""", params)]
        # A BUSCA DO SERVIÇO É DO SERVIDOR, e não do navegador. A do protocolo
        # (relato #53) é instantânea porque o formulário dela não recarrega ao
        # digitar; aqui o formulário **é** o cadastro do depósito, e uma busca
        # que sequestrasse o Enter faria o balcão registrar depósito sem querer.
        # Então quem não lembra o código escreve uma palavra, manda procurar, e
        # escolhe da lista — que é a mesma promessa sem depender de JavaScript.
        termo_servico = (request.args.get("servico_termo") or "").strip()
        servico_escolhido = (request.args.get("servico_codigo") or "").strip()
        achados_servico = []
        # UMA CONEXÃO DE LEITURA PARA A TELA INTEIRA — abrir uma por depósito
        # faria trezentas conexões para desenhar uma lista.
        with db.connect() as con_leitura:
            if termo_servico:
                achados_servico = DEP.buscar_servicos(con_leitura, termo_servico)
            # A SUGESTÃO DO FORMULÁRIO é a mesma régua do cadastro: com o
            # serviço já escolhido, o grupo dele pode declarar a atribuição — e
            # é isso que a tela mostra antes de a pessoa gravar. Um segundo
            # caminho para responder a mesma pergunta seria a segunda régua.
            sugestao = DEP.sugerir_tipo(
                con_leitura, servico_codigo=(servico_escolhido or None))
            for d in rows:
                d["vinculo"] = DEP.vinculo(d)
                # O TIPO DE CADA LINHA. **O que está gravado manda**; o que não
                # estiver é lido do vínculo e mostrado com a procedência — assim
                # quem confere sabe se aquilo alguém escolheu ou o sistema
                # deduziu. A leitura só toca o banco nos depósitos com vínculo e
                # sem tipo gravado, que são os seis antigos até o botão da tela
                # ser apertado uma vez.
                d["tipo"] = DEP.tipo_do_deposito(con_leitura, d)
                # O ORÇAMENTO CONGELADO (LD06): o total à vista na lista, e o
                # «sem orçamento» do depósito que o livro vai cobrar.
                orcamento = DEP.orcamento_gravado(d)
                d["orcamento_total"] = (orcamento["soma"].get("total")
                                        if orcamento else None)
        total = q1("""SELECT COUNT(*) n,
                      COALESCE(SUM(COALESCE(substring(
                          replace(replace(saldo,'.',''),',','.')
                          FROM '^[+-]{0,1}[0-9]*[.]{0,1}[0-9]+')::float8, 0)),0) AS s
                      FROM cx_depositos WHERE encerrado=0""")
        # QUANTOS ESTÃO SEM TIPO — é a lista que se declara, e não a que se
        # esconde: são os que o vínculo não respondeu, e o número fica à vista
        # ao lado do botão que preenche os que têm vínculo.
        sem_tipo = q1("""SELECT COUNT(*) n FROM cx_depositos
                          WHERE atribuicao IS NULL""")["n"]
        por_atribuicao = [dict(r) for r in q(
            """SELECT atribuicao, COUNT(*) n FROM cx_depositos
                WHERE atribuicao IS NOT NULL GROUP BY atribuicao
                ORDER BY n DESC, atribuicao""")]
        return render_template("caixa_depositos.html", rows=rows, busca=busca,
                               mostrar=mostrar, total=total, FORMAS=FORMAS_PAGAMENTO,
                               ATRIBUICOES=DEP.ATRIBUICOES, filtro=filtro,
                               sem_tipo=sem_tipo, por_atribuicao=por_atribuicao,
                               # Quem pode preencher o tipo dos antigos vê o
                               # botão; a rota recusa de novo, porque o menu não
                               # oferece o que o operador não pode fazer e é a
                               # rota que faz.
                               pode_gravar_tipos=usuario_papel() in ("ADMIN", "MANAGER"),
                               # A busca do serviço: o que se procurou, o que se
                               # achou e o código já escolhido — que volta
                               # preenchido no campo, para o caminho sem
                               # JavaScript terminar em um clique.
                               termo_servico=termo_servico,
                               achados_servico=achados_servico,
                               servico_escolhido=servico_escolhido,
                               sugestao=sugestao,
                               # A data de hoje abre o campo da data do depósito:
                               # quem registra o papel de hoje não digita nada.
                               hoje=date.today().isoformat())

    # ----------------------------------------------------------- recibos

    def _avisar_nfse_do_recibo(recibo_id: int, numero: int, ano: int) -> None:
        """P1 (23/11/2026): o recibo nasce sabendo se dá nota, e o balcão vê.

        Depois que o recibo já está gravado, e em transação à parte: nada daqui
        impede o recibo nem muda o teor dele. Com a NFS-e desligada não faz
        nada. Faltando CPF/CNPJ (ou dígito que não fecha), nome ou endereço do
        tomador, o recibo SEGUE — a decisão é conservadora: o balcão não é
        travado —, mas fica marcado «sem condição de gerar nota» (ficha e
        lista de recibos) e o aviso sai na tela, e não calado. O endereço vem
        do cadastro `nfse_tomadores` pelo CPF/CNPJ, quando já houve uma nota
        ou uma correção para a mesma pessoa.
        """
        try:
            with db.transaction() as con:
                faltas = NFSE.marcar_condicao_do_recibo(con, recibo_id)
        except Exception:  # noqa: BLE001 — o recibo já saiu; o aviso é ajuda, não trava
            flash(f"Recibo {numero}/{ano} emitido, mas não deu para conferir se ele "
                  f"tem os dados da NFS-e. Veja em Caixa → NFS-e.", "warning")
            return
        if faltas:
            flash(f"Recibo {numero}/{ano} emitido SEM CONDIÇÃO DE GERAR NFS-e: "
                  f"{' '.join(faltas)} Complete em Caixa → NFS-e → recibo "
                  f"{numero}/{ano} (o teor do recibo não muda).", "warning")

    def _avisar_separacao(natureza, forma, form, numero=None) -> None:
        """P3 (23/11/2026): lançamento de ato sem emolumento/fundos separados.

        Só AVISA — o balcão não é travado: o lançamento é gravado, e a NFS-e
        o recusará depois. Quem lança vê agora, com o caminho: editar o
        lançamento e separar as parcelas, ou marcar «Ato gratuito».
        """
        if NFSE.lancamento_sem_separacao(natureza, forma, form):
            nome = f"O lançamento {numero}" if numero else "Este lançamento"
            flash(f"{nome} não separa o emolumento dos fundos (FERC, FADEP, FEMP, "
                  f"FERRFIS). Sem a separação a NFS-e não calcula a base e o recibo "
                  f"ficará sem nota: edite o lançamento e preencha as parcelas — "
                  f"ou marque «Ato gratuito», se for o caso.", "warning")

    @app.route("/caixa/recibo/<int:lancamento_id>", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_recibo(lancamento_id):
        """Emite o recibo de um lançamento. Numeração própria por exercício."""
        l = q1("""SELECT l.*, p.numero protocolo_numero, p.interessado,
                         p.interessado_documento, p.telefone, p.tipo tipo_protocolo
                  FROM cx_lancamentos l
                  LEFT JOIN cx_protocolos p ON p.id = l.protocolo_id
                  WHERE l.id=%s""", (lancamento_id,))
        if not l:
            abort(404)

        ano = date.today().year
        # SÓ OS ITENS QUE ESTE LANÇAMENTO PAGOU (LT06, 20/10/2026). A lista era
        # a do protocolo inteiro, pagos ou não, e os fundos somavam todos: o
        # recibo dizia «R$ 6,21» e discriminava R$ 51,57. Recibo é prova de
        # pagamento — a frase de `caixa_recibo_do_protocolo` —, e o do
        # atendimento inteiro continua sendo aquele. Lançamento que não quitou
        # item (o do ato, o avulso) fica sem lista, e os fundos saem dele.
        itens = [dict(r) for r in
                 q("""SELECT * FROM cx_protocolo_atos
                       WHERE protocolo_id=%s AND lancamento_id=%s ORDER BY id""",
                   (l["protocolo_id"], lancamento_id))] if l["protocolo_id"] else []
        fundos = {f: reais(sum(centavos(i.get(f)) for i in itens) or centavos(l[f]))
                  for f in ("emolumentos", "ferc", "fadep", "femp", "ferrfis")}
        # O RECIBO DO DEPÓSITO PRÉVIO TRAZ O ORÇAMENTO (LD06). «A escrituração
        # do Livro de Controle de Depósito Prévio não exime o delegatário da
        # obrigação de fornecer ao usuário o respectivo recibo, que deverá
        # incluir a discriminação orçamentária de todos os valores previstos
        # para o serviço requerido» (CN-MA art. 197). A discriminação é a do
        # orçamento congelado no depósito, com os fundos, e a observação diz
        # com todas as letras que é ORÇAMENTO: o dinheiro é adiantamento, e só
        # vira emolumento quando o ato for praticado (art. 202).
        observacao = None  # recibo de pagamento: sem aviso de orçamento
        deposito = (q1("""SELECT numero, orcamento FROM cx_depositos
                           WHERE lancamento_id=%s ORDER BY id LIMIT 1""",
                       (lancamento_id,))
                    if l["natureza"] == "DEPOSITO_PREVIO" else None)
        orcamento = DEP.orcamento_gravado(deposito) if deposito else None
        if deposito:
            observacao = (f"Depósito prévio nº {deposito['numero']}: adiantamento "
                          f"para a prática futura do ato (CN-MA art. 195).")
        if orcamento:
            itens = list(orcamento["itens"])
            fundos = {f: orcamento["soma"].get(f) or "0,00"
                      for f in ("emolumentos", "ferc", "fadep", "femp", "ferrfis")}
            observacao += (" A discriminação acima é o ORÇAMENTO de todos os valores "
                           "previstos para o serviço requerido (CN-MA art. 197), no "
                           f"total de R$ {orcamento['soma'].get('total')}, e não "
                           "recibo de emolumentos de ato praticado: o depósito se "
                           "converte em emolumentos quando o ato for praticado "
                           "(art. 202), e o que sobrar é devolvido.")
        pagador = (l["pagador"] or l["interessado"] or "").strip() or "Não informado"
        # O RECIBO DO VALOR DE TERCEIRO SOZINHO (F010): sem emolumento nem
        # fundo desta casa, e com o bloco de terceiro — é a prova do que o
        # cliente pagou para o outro cartório.
        terceiros = []
        if l["natureza"] in NATUREZAS_SO_DO_SISTEMA:
            with db.connect() as con:
                registro = RMR.do_lancamento(con, lancamento_id)
            if registro:
                terceiros = [RMR.bloco_do_recibo(registro)]
                itens = []
                fundos = {f: "0,00" for f in fundos}

        with db.transaction() as con:
            bd = banco(con)
            bd.travar("cx_recibos.numero")
            # A MARCA DO RECIBO SE CONFERE DEPOIS DA TRAVA: lida antes, dois
            # cliques passavam juntos e o mesmo lançamento saía em dois recibos.
            marca = bd.um("SELECT recibo_id FROM cx_lancamentos WHERE id=%s FOR UPDATE",
                          (lancamento_id,))
            if marca and marca["recibo_id"]:
                flash("Este lançamento já tem recibo.", "warning")
                return redirect(url_for("caixa"))
            ultimo = bd.valor("SELECT MAX(numero) AS n FROM cx_recibos WHERE ano=%s",
                              (ano,))
            numero = int((ultimo or 0)) + 1
            r = {"numero": numero, "ano": ano, "pagador": pagador,
                 "pagador_documento": l["pagador_documento"],
                 "protocolo_numero": l["protocolo_numero"],
                 "valor_total": l["valor"], "valor_extenso": por_extenso(centavos(l["valor"])),
                 "forma_pagamento": FORMAS_PAGAMENTO.get(l["forma_pagamento"] or "", ""),
                 "observacao": observacao}
            # O contato do cliente fica gravado inteiro no recibo (e prova de
            # quem pagou); a mascara so acontece na hora de imprimir.
            corpo = json.dumps(
                {"itens": itens, "fundos": fundos,
                 "documento": l["pagador_documento"] or l["interessado_documento"],
                 "telefone": l["telefone"],
                 "lancamento": f"{l['numero']}/{l['ano']}" if l["numero"] else None,
                 **({"orcamento": True} if orcamento else {}),
                 **({"terceiros": terceiros, "total_serventia": "0,00",
                     "total_terceiros": l["valor"]} if terceiros else {})},
                ensure_ascii=False)
            h = hash_recibo(numero, ano, pagador, l["valor"],
                            date.today().isoformat(), corpo)
            recibo_id = int(bd.escrever(
                """INSERT INTO cx_recibos
                   (numero, ano, data_emissao, protocolo_id, protocolo_numero,
                    pagador, pagador_documento, valor_total, valor_extenso,
                    forma_pagamento, discriminacao, corpo, observacao,
                    hash_recibo, criado_em)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id""",
                (numero, ano, date.today().isoformat(), l["protocolo_id"],
                 l["protocolo_numero"], pagador,
                 l["pagador_documento"] or l["interessado_documento"],
                 l["valor"], r["valor_extenso"], r["forma_pagamento"],
                 corpo, corpo, r["observacao"], h, db.now()))[0]["id"])
            bd.escrever("UPDATE cx_lancamentos SET recibo_id=%s WHERE id=%s",
                        (recibo_id, lancamento_id))
            # O CÓDIGO DE ACOMPANHAMENTO NASCE AQUI, no POST que emite o
            # recibo (portal do cliente, 26/10/2026): a impressão logo abaixo
            # é um GET, e GET não abre transação de escrita. Lançamento sem
            # protocolo não tem o que acompanhar; protesto não ganha código.
            if l["protocolo_id"]:
                ACOMP.codigo_para_o_papel(con, l["protocolo_id"])

        audit("RECIBO_EMITIDO", "RECIBO", recibo_id,
              {"numero": numero, "ano": ano, "valor": l["valor"]})
        _avisar_nfse_do_recibo(recibo_id, numero, ano)
        return redirect(url_for("caixa_recibo_odt", recibo_id=recibo_id))

    def _pago_e_registrado(itens) -> str | None:
        """«Pago em dd/mm/aaaa, registrado em dd/mm/aaaa.» dos itens pagos em dia anterior."""
        datas = sorted({(str(i["data_pagamento"])[:10], str(i["registrado_em"])[:10])
                        for i in itens if i.get("data_pagamento")})
        return " ".join(f"Pago em {fmt_date(pago)}, registrado em {fmt_date(registro)}."
                        for pago, registro in datas) or None

    @app.route("/caixa/protocolos/<int:protocolo_id>/recibo", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_recibo_do_protocolo(protocolo_id):
        """Um recibo só, do atendimento inteiro. ESCREVE.

        A DECISÃO DO OFICIAL, EM 27/08/2026: quando o cliente pede três cópias
        autenticadas e uma certidão na mesma ida ao balcão, ele espera **um
        papel**, e não quatro.

        O RECIBO É DO QUE JÁ ENTROU NO CAIXA, e não do que foi orçado. Item
        que ainda não foi quitado não entra: recibo é prova de pagamento, e
        dizer que se recebeu o que não se recebeu é o tipo de papel que volta.

        A FORMA É A DO RECIBO QUE JÁ EXISTE — numeração por exercício, teor
        congelado e hash. Duas formas de recibo na mesma casa seria uma a mais
        para conferir.
        """
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        # O ITEM PAGO PELO DEPÓSITO PRÉVIO TAMBÉM ENTRA (F005, 24/11/2026). O
        # JOIN no lançamento deixava de fora o que a cobrança da Parcela, a do
        # Inter ou o «usar» do depósito quitaram — o cliente que pagou parte
        # em dinheiro e parte no cartão saía com dois papéis, e nenhum era o
        # recibo do ato. O pago pelo depósito não tem lançamento: a forma e o
        # valor de cada parte vêm dos usos do depósito (`partes_do_item`).
        itens = [dict(i) for i in q(
            """SELECT a.*, l.forma_pagamento, l.pagador, l.pagador_documento,
                      l.recibo_id, l.data AS registrado_em, l.data_pagamento
                 FROM cx_protocolo_atos a
                 LEFT JOIN cx_lancamentos l ON l.id = a.lancamento_id
                WHERE a.protocolo_id=%s
                  AND ((l.id IS NOT NULL AND COALESCE(l.excluido, 0) = 0)
                       OR (a.lancamento_id IS NULL AND COALESCE(a.quitado, 0) = 1
                           AND starts_with(COALESCE(a.quitado_por, ''),
                                           'DEPÓSITO PRÉVIO')))
                ORDER BY a.id""", (protocolo_id,))]
        pelo_deposito = [i for i in itens if not i["lancamento_id"]]
        if pelo_deposito:
            with db.connect() as con:
                for i in pelo_deposito:
                    partes = DEP.partes_do_item(con, i["id"])
                    i["formas"] = [{"forma": pt["rotulo"], "valor": reais(pt["valor"]),
                                    "deposito": pt["numero"]} for pt in partes]
                    i["forma_pagamento"] = "DEPOSITO_PREVIO"
                    i["registrado_em"] = str(i["quitado_em"] or "")[:10] or None
                    i["pagador"] = next((pt["depositante"] for pt in partes
                                         if pt["depositante"]), None)
                    i["pagador_documento"] = next(
                        (pt["depositante_documento"] for pt in partes
                         if pt["depositante_documento"]), None)
                    i["_partes"] = partes
        # O VALOR DE TERCEIRO VAI NO MESMO PAPEL, EM BLOCO PRÓPRIO (F010,
        # 25/11/2026): o cliente da materialização paga o 14.5.1 desta casa e a
        # certidão do outro cartório, e leva a prova do total — com o que é de
        # terceiro dito com todas as letras, fora dos emolumentos e dos fundos.
        with db.connect() as con:
            terceiros = RMR.terceiros_para_o_recibo(con, protocolo_id)
        if not itens and not terceiros:
            flash("Nenhum serviço deste protocolo entrou no caixa ainda. "
                  "Recibo é prova de pagamento — quite os itens primeiro.",
                  "warning")
            return redirect(url_for("caixa_protocolo",
                                    protocolo_id=protocolo_id))

        ano = date.today().year
        total_serventia = sum(centavos(i["valor_total"]) for i in itens)
        total_terceiros = sum(centavos(t["valor"]) for t in terceiros)
        total = total_serventia + total_terceiros
        fundos = {f: reais(sum(centavos(i[f]) for i in itens))
                  for f in ("emolumentos", "ferc", "fadep", "femp", "ferrfis")}
        primeiro = itens[0] if itens else {}
        pagador = ((primeiro.get("pagador") or p["interessado"] or "").strip()
                   or "Não informado")
        documento = (primeiro.get("pagador_documento")
                     or p["interessado_documento"])
        # TODAS AS FORMAS, COM O VALOR DE CADA UMA (F005): «Dinheiro R$ 400,00;
        # Cartão (Parcela Express) R$ 600,00». A forma do primeiro item só
        # dizia a verdade quando o protocolo inteiro foi pago de um jeito — e,
        # nesse caso, o recibo continua dizendo só a forma, como antes.
        por_forma: dict[str, int] = {}
        for i in itens:
            if i["lancamento_id"]:
                rotulo = FORMAS_PAGAMENTO.get(i["forma_pagamento"] or "", "")
                por_forma[rotulo] = por_forma.get(rotulo, 0) + centavos(i["valor_total"])
            else:
                for pt in i.pop("_partes"):
                    por_forma[pt["rotulo"]] = por_forma.get(pt["rotulo"], 0) + pt["valor"]
        for t in terceiros:
            rotulo = FORMAS_PAGAMENTO.get(t["forma_pagamento"] or "", "")
            por_forma[rotulo] = por_forma.get(rotulo, 0) + centavos(t["valor"])
        if len(por_forma) == 1:
            forma = next(iter(por_forma))
        else:
            forma = "; ".join(f"{rotulo or 'Forma não informada'} R$ {reais(valor)}"
                              for rotulo, valor in por_forma.items())

        with db.transaction() as con:
            bd = banco(con)
            bd.travar("cx_recibos.numero")
            # A MARCA DO RECIBO SE CONFERE DEPOIS DA TRAVA, como no recibo do
            # lançamento: lida antes, dois cliques passavam juntos e o mesmo
            # dinheiro saía em dois recibos.
            com_recibo = {r["id"] for r in bd.ler(
                """SELECT id, recibo_id FROM cx_lancamentos
                    WHERE id = ANY(%s) ORDER BY id FOR UPDATE""",
                ([int(i["lancamento_id"]) for i in itens if i["lancamento_id"]]
                 + [t["lancamento_id"] for t in terceiros],))
                if r["recibo_id"]}
            # O item pago pelo depósito leva a marca nele mesmo (não tem
            # lançamento), conferida do mesmo jeito: presa, depois da trava.
            itens_com_recibo = {r["id"] for r in bd.ler(
                """SELECT id, recibo_id FROM cx_protocolo_atos
                    WHERE id = ANY(%s) ORDER BY id FOR UPDATE""",
                ([int(i["id"]) for i in pelo_deposito],)) if r["recibo_id"]}
            ja = [i for i in itens if i["lancamento_id"] in com_recibo
                  or (not i["lancamento_id"] and i["id"] in itens_com_recibo)]
            ja += [t for t in terceiros if t["lancamento_id"] in com_recibo]
            if ja:
                flash(f"{len(ja)} serviço(s) deste protocolo já estão num recibo. "
                      f"Dois recibos do mesmo dinheiro é o que ninguém consegue "
                      f"conferir depois.", "danger")
                return redirect(url_for("caixa_protocolo",
                                        protocolo_id=protocolo_id))
            ultimo = bd.valor(
                "SELECT MAX(numero) AS n FROM cx_recibos WHERE ano=%s",
                (ano,))
            numero = int(ultimo or 0) + 1
            extenso = por_extenso(total)
            corpo = json.dumps(
                {"itens": [dict(i) for i in itens], "fundos": fundos,
                 "documento": documento, "telefone": p["telefone"],
                 "protocolo": p["numero"], "de_protocolo": True,
                 **({"terceiros": terceiros,
                     "total_serventia": reais(total_serventia),
                     "total_terceiros": reais(total_terceiros)} if terceiros else {})},
                ensure_ascii=False, default=str)
            h = hash_recibo(numero, ano, pagador, reais(total),
                            date.today().isoformat(), corpo)
            recibo_id = int(bd.escrever(
                """INSERT INTO cx_recibos
                   (numero, ano, data_emissao, protocolo_id, protocolo_numero,
                    pagador, pagador_documento, valor_total, valor_extenso,
                    forma_pagamento, discriminacao, corpo, observacao,
                    hash_recibo, criado_em)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   RETURNING id""",
                (numero, ano, date.today().isoformat(), protocolo_id,
                 p["numero"], pagador, documento, reais(total), extenso, forma,
                 corpo, corpo,
                 # recibo quitado: sem aviso de mero cálculo — e, do que o cliente pagou noutro dia,
                 # as duas datas (pedido do oficial, 03/11/2026)
                 _pago_e_registrado(itens),
                 h, db.now()))[0]["id"])
            # TODOS OS LANÇAMENTOS DO RECIBO FICAM MARCADOS. Sem isso, o mesmo
            # dinheiro sairia num segundo recibo — e dois recibos do mesmo
            # pagamento é o que ninguém consegue conferir depois.
            for i in itens:
                if i["lancamento_id"]:
                    bd.escrever("UPDATE cx_lancamentos SET recibo_id=%s WHERE id=%s",
                                (recibo_id, i["lancamento_id"]))
                else:
                    bd.escrever("UPDATE cx_protocolo_atos SET recibo_id=%s WHERE id=%s",
                                (recibo_id, i["id"]))
            for t in terceiros:
                bd.escrever("UPDATE cx_lancamentos SET recibo_id=%s WHERE id=%s",
                            (recibo_id, t["lancamento_id"]))
            # O código de acompanhamento nasce no POST, como no recibo do
            # lançamento — a impressão é o GET seguinte.
            ACOMP.codigo_para_o_papel(con, protocolo_id)

        audit("RECIBO_DO_PROTOCOLO", "RECIBO", recibo_id,
              {"numero": numero, "ano": ano, "protocolo": p["numero"],
               "itens": len(itens), "valor": reais(total),
               "terceiros": reais(total_terceiros)})
        _avisar_nfse_do_recibo(recibo_id, numero, ano)
        return redirect(url_for("caixa_recibo_odt", recibo_id=recibo_id))

    @app.route("/caixa/recibo/<int:recibo_id>/odt")
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_recibo_odt(recibo_id):
        r = q1("SELECT * FROM cx_recibos WHERE id=%s", (recibo_id,))
        if not r:
            abort(404)
        s = db.get_settings()
        with db.connect() as _c:
            # O CÓDIGO DE ACOMPANHAMENTO, SÓ LIDO: a impressão é GET, e o
            # código nasceu no POST que emitiu o recibo. Recibo de antes do
            # portal sai sem ele — o botão da ficha do protocolo o cria.
            acompanhamento = ACOMP.codigo_para_o_papel(
                _c, r["protocolo_id"], endereco_do_portal=s.get(PORTAL.CHAVE_URL),
                criar=False)
            html = html_do_recibo(
                _c, r, settings=s, emitido_por=usuario_nome(),
                funcao=usuario_funcao(), data_extenso=fmt_date(r["data_emissao"]),
                agora=datetime.now().strftime("%d/%m/%Y %H:%M"),
                acompanhamento=acompanhamento)
        arquivo = gerar_odt(html_para_odf(html), titulo=f"Recibo {r['numero']}/{r['ano']}")
        audit("RECIBO_IMPRESSO", "RECIBO", recibo_id, {"numero": r["numero"]})
        return Response(arquivo, mimetype="application/vnd.oasis.opendocument.text",
                        headers={"Content-Disposition":
                                 f'attachment; filename="recibo-{r["numero"]}-{r["ano"]}.odt"'})

    @app.route("/caixa/recibos")
    @roles_required("ADMIN", "MANAGER", "AUDITOR")
    def caixa_recibos():
        busca = (request.args.get("busca") or "").strip()
        onde, params = ["1=1"], []
        if busca:
            onde.append("(pagador ILIKE %s OR protocolo_numero ILIKE %s OR numero::text ILIKE %s)")
            params += [f"%{busca}%", f"%{busca}%", f"%{busca}%"]
        rows = q(f"""SELECT * FROM cx_recibos WHERE {' AND '.join(onde)}
                     ORDER BY ano DESC, numero DESC LIMIT 200""", params)
        return render_template("caixa_recibos.html", rows=rows, busca=busca)

    # -------------------------------------------------------- protocolos

    @app.route("/caixa/protocolos", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    # O AUDITOR ve a tela; o que ela GRAVA (POST) exige papel que pratica ato.
    @roles_required("ADMIN", "MANAGER", "USER", metodos=("POST",))
    def caixa_protocolos():
        """Protocolo geral. Por padrão mostra o que continua em aberto."""
        if request.method == "POST" and request.form.get("acao") == "novo":
            interessado = (request.form.get("interessado") or "").strip()
            if not interessado:
                flash("Informe o interessado.", "danger")
                return redirect(url_for("caixa_protocolos"))
            # TELEFONE OU E-MAIL, PELO MENOS UM — ordem do oficial, 10/10/2026.
            # Só ao ABRIR: a edição da ficha antiga não trava por isso.
            try:
                CONTATO.exigir(request.form.get("telefone"), request.form.get("email"))
            except CONTATO.ContatoError as e:
                flash(str(e), "danger")
                return redirect(url_for("caixa_protocolos"))
            # SEM ATRIBUIÇÃO O PROTOCOLO NÃO ABRE. O formulário vinha com RI
            # já marcado (a primeira opção), e a firma paga ficava fora da
            # lista do selo, que só aceita FIRMAS, NOTAS ou vazio.
            try:
                atribuicao = CXP.atribuicao_escolhida(request.form.get("atribuicao"))
            except CXP.ProtocoloError as e:
                flash(str(e), "danger")
                return redirect(url_for("caixa_protocolos"))
            hoje = date.today()
            # Numeracao no formato do E-Oficio: AAAA.MM.sequencial do mes.
            # Manter o mesmo padrao evita ter dois jeitos de citar protocolo
            # na mesma serventia.
            prefixo = f"{hoje.year}.{hoje.month:02d}."
            try:
                with db.transaction() as con:
                    bd = banco(con)
                    bd.travar("cx_protocolos.numero")
                    # O sufixo e' lido pelo prefixo numerico, como o CAST do
                    # SQLite lia (sem numero nenhum, conta como zero).
                    ultimo = bd.um(
                        """SELECT numero FROM cx_protocolos
                            WHERE starts_with(numero, %(prefixo)s)
                            ORDER BY COALESCE(substring(substring(numero FROM %(inicio)s)
                                                        FROM '^[0-9]+')::bigint, 0) DESC
                            LIMIT 1""",
                        {"prefixo": prefixo, "inicio": len(prefixo) + 1})
                    seq = (int(ultimo["numero"].split(".")[-1]) + 1) if ultimo else 1
                    numero = f"{prefixo}{seq}"
                    novo = bd.escrever(
                        """INSERT INTO cx_protocolos
                           (numero, data_abertura, hora, atribuicao, interessado,
                            interessado_documento, telefone, email, assunto,
                            observacao, previsao_entrega, tipo,
                            documento_tipo, documento_numero, documento_descricao,
                            situacao, criado_em, criado_por)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, 'ABERTO', %s, %s)
                           RETURNING id""",
                        (numero, hoje.isoformat(), datetime.now().strftime("%H:%M"),
                         atribuicao, interessado,
                         (request.form.get("interessado_documento") or "").strip() or None,
                         (request.form.get("telefone") or "").strip() or None,
                         (request.form.get("email") or "").strip() or None,
                         (request.form.get("assunto") or "").strip() or None,
                         (request.form.get("observacao") or "").strip() or None,
                         (request.form.get("previsao_entrega") or "").strip() or None,
                         "ORCAMENTO" if request.form.get("tipo") == "ORCAMENTO"
                         else "SERVICO",
                         (request.form.get("documento_tipo") or "").strip() or None,
                         (request.form.get("documento_numero") or "").strip() or None,
                         (request.form.get("documento_descricao") or "").strip() or None,
                         # Quem ABRIU o protocolo (26/10/2026): a coluna existia
                         # e esta tela não a gravava. A pesquisa de satisfação
                         # põe no convite quem atendeu — e quem atendeu é este.
                         db.now(), usuario_id()))
                    pid = int(novo[0]["id"])
                    # A chave do acompanhamento nasce aqui também, como em
                    # CXP.abrir: impressa no recibo, é a prova do cliente no WhatsApp.
                    CXP.chave_de_acompanhamento(bd, pid)
                    # Ponte com a prenotacao do RI: so quando o balcao escolheu.
                    # Sem escolha, a coluna fica vazia — lavrar nao adivinha.
                    ri_pid = (request.form.get("ri_protocolo_id") or "").strip()
                    ligacao = None
                    if atribuicao == "RI" and ri_pid.isdigit():
                        # Número que não é de prenotação nenhuma («²», dígitos
                        # demais) é o mesmo «não achei» do número que não existe.
                        ri_numero = numero_digitado(ri_pid)
                        if ri_numero is None:
                            raise CXP.ProtocoloError(
                                f"Não achei a prenotação {ri_pid[:20]}. Confira o "
                                f"número no Livro 1 antes de vincular.")
                        ligacao = CXP.vincular_ri(con, pid, ri_numero)
            except CXP.ProtocoloError as e:
                flash(str(e), "danger")
                return redirect(url_for("caixa_protocolos"))
            audit("PROTOCOLO_ABERTO", "PROTOCOLO", pid,
                  {"numero": numero, "interessado": interessado,
                   "ri_protocolo_id": (ligacao or {}).get("ri_protocolo_id")})
            if ligacao:
                flash(f"Protocolo {numero} aberto e vinculado à prenotação "
                      f"{ligacao['prenotacao_numero']}/"
                      f"{ligacao.get('prenotacao_livro') or '1A'}.", "success")
            else:
                flash(f"Protocolo {numero} aberto.", "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=pid))

        # Por padrao: o que AINDA anda no balcao — ABERTO e A_PAGAR.
        # So ABERTO escondia OP com custas lancadas (ex.: 2026.09.23 Edilson,
        # situacao A_PAGAR): a busca por nome na lista padrao devolvia zero,
        # e o balcao achava que o protocolo nao existia.
        situacao = (request.args.get("situacao") or "ANDAMENTO").strip().upper()
        atribuicao = (request.args.get("atribuicao") or "").strip().upper()
        busca = (request.args.get("busca") or "").strip()
        # A página que não é número, ou que o OFFSET não aguenta, é a primeira.
        pagina = max(1, numero_digitado(request.args.get("pagina"),
                                        maximo=PAGINA_MAIS_ALTA) or 1)

        onde, params = ["1=1"], []
        if situacao == "ANDAMENTO":
            onde.append("situacao IN ('ABERTO', 'A_PAGAR')")
        elif situacao and situacao != "TODAS":
            onde.append("situacao=%s")
            params.append(situacao)
        if atribuicao:
            onde.append("atribuicao=%s")
            params.append(atribuicao)
        if busca:
            onde.append("(numero ILIKE %s OR interessado ILIKE %s OR assunto ILIKE %s)")
            params += [f"%{busca}%", f"%{busca}%", f"%{busca}%"]
        filtro = " AND ".join(onde)

        total = q1(f"SELECT COUNT(*) n FROM cx_protocolos WHERE {filtro}", params)["n"]
        rows = q(f"""SELECT * FROM cx_protocolos WHERE {filtro}
                     ORDER BY data_abertura DESC, numero DESC
                     LIMIT %s OFFSET %s""", params + [POR_PAGINA, (pagina - 1) * POR_PAGINA])
        resumo = q("""SELECT situacao, COUNT(*) n FROM cx_protocolos
                      GROUP BY situacao ORDER BY n DESC, situacao""")
        por_atrib = q("""SELECT atribuicao, COUNT(*) n FROM cx_protocolos
                         WHERE situacao IN ('ABERTO', 'A_PAGAR')
                         GROUP BY atribuicao ORDER BY n DESC, atribuicao""")
        with db.connect() as con_ri:
            prenotacoes_ri = CXP.prenotacoes_abertas(con_ri)
            calculos_quitados = len(CXP.calculos_quitados(con_ri))
        return render_template("caixa_protocolos.html", rows=rows, resumo=resumo,
                               calculos_quitados=calculos_quitados,
                               por_atrib=por_atrib, situacao=situacao,
                               atribuicao=atribuicao, busca=busca, total=total,
                               pagina=pagina,
                               paginas=max(1, (total + POR_PAGINA - 1) // POR_PAGINA),
                               SITUACOES=SITUACOES,
                               TIPOS_DOCUMENTO=TIPOS_DOCUMENTO,
                               atribuicoes_do_balcao=CXP.ATRIBUICOES_DO_BALCAO,
                               prenotacoes_ri=prenotacoes_ri)

    def _rotulo_do_consumidor(con, tabela: str | None, ato_id) -> str:
        """Quem consumiu este item do protocolo, em texto para a ficha.

        `tabela` (`rg_atos` ou `at_certidoes`) veio de `usado_por_tabela`,
        gravada por `atribuicoes_web._marcar_itens_do_protocolo_como_usados`
        — sem ela, os dois IDs colidem (há `rg_atos` id=2 e `at_certidoes`
        id=2 sem relação nenhuma), e mostrar "ato nº 2" sem saber de qual
        tabela apontaria para o registro errado com a mesma confiança do
        certo. Item marcado antes desta coluna existir (sem `tabela`) sai
        com um rótulo genérico, em vez de arriscar a tabela errada.
        """
        if not ato_id:
            return ""
        if tabela == "rg_atos":
            linha = banco(con).um(
                """SELECT tipo, numero_ordem, rotulo FROM rg_atos
                    WHERE id=%s""", (int(ato_id),))
            if not linha:
                return ""
            tipo = str(linha["tipo"] or "").strip().upper()
            numero = linha["numero_ordem"] or linha["rotulo"] or ""
            nomes = {"AVERBACAO": "Averbação", "REGISTRO": "Registro",
                     "CANCELAMENTO": "Cancelamento"}
            return f"{nomes.get(tipo, tipo.title())} nº {numero}".strip()
        if tabela == "at_certidoes":
            linha = banco(con).um(
                """SELECT numero, ano FROM at_certidoes
                    WHERE id=%s""", (int(ato_id),))
            if not linha:
                return ""
            return f"Certidão nº {linha['numero']}/{linha['ano']}"
        return "já consumido em outro ato"

    @app.route("/caixa/protocolos/<int:protocolo_id>", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    # O AUDITOR ve a tela; o que ela GRAVA (POST) exige papel que pratica ato.
    @roles_required("ADMIN", "MANAGER", "USER", metodos=("POST",))
    def caixa_protocolo(protocolo_id):
        if request.method == "POST" and request.form.get("acao") == "pronto_para_lavrar":
            pronto = request.form.get("pronto_para_lavrar") == "1"
            try:
                with db.transaction() as con:
                    mudou = CXP.definir_pronto_para_lavrar(con, protocolo_id, pronto=pronto)
            except CXP.ProtocoloError as erro:
                flash(str(erro), "danger")
            else:
                if mudou:
                    audit("PROTOCOLO_PRONTO_PARA_LAVRAR", "PROTOCOLO", protocolo_id,
                          {"pronto_para_lavrar": pronto})
                flash("Opção Pronto para Lavrar atualizada.", "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id, _anchor="itens"))

        if request.method == "POST" and request.form.get("acao") == "contato":
            # Telefone e e-mail mudam com frequencia e nao sao ato: podem ser
            # corrigidos direto, com registro na auditoria.
            with db.transaction() as con:
                banco(con).escrever(
                    """UPDATE cx_protocolos SET telefone=%s, email=%s,
                       interessado_documento=%s, previsao_entrega=%s,
                       documento_tipo=%s, documento_numero=%s,
                       documento_descricao=%s WHERE id=%s""",
                    ((request.form.get("telefone") or "").strip() or None,
                     (request.form.get("email") or "").strip() or None,
                     (request.form.get("interessado_documento") or "").strip() or None,
                     (request.form.get("previsao_entrega") or "").strip() or None,
                     (request.form.get("documento_tipo") or "").strip() or None,
                     (request.form.get("documento_numero") or "").strip() or None,
                     (request.form.get("documento_descricao") or "").strip() or None,
                     protocolo_id))
            audit("PROTOCOLO_CONTATO_ATUALIZADO", "PROTOCOLO", protocolo_id,
                  {"telefone": request.form.get("telefone"),
                   "email": request.form.get("email")})
            flash("Contato atualizado.", "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        # O CÓDIGO DE ACOMPANHAMENTO — portal do cliente, 26/10/2026. «Gerar»
        # cria o código do protocolo que ainda não tem (o de antes do portal,
        # ou o que só teve orçamento); «trocar» faz um novo e o de antes deixa
        # de valer — o cliente perdeu o papel, ou o código foi visto por quem
        # não devia. A regra mora em `acompanhamento_cliente`.
        if request.method == "POST" and request.form.get("acao") in (
                "acompanhamento_gerar", "acompanhamento_trocar"):
            acao = request.form.get("acao")
            try:
                with db.transaction() as con:
                    if acao == "acompanhamento_trocar":
                        ACOMP.trocar_codigo(con, protocolo_id)
                    else:
                        ACOMP.codigo_do_protocolo(con, protocolo_id)
            except (ACOMP.AcompanhamentoError, ValueError, RuntimeError) as e:
                flash(f"O código de acompanhamento não foi gravado: {e}", "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # Sem o código na auditoria: ele é a senha do cliente.
            audit("PROTOCOLO_ACOMPANHAMENTO_" + ("TROCADO" if acao.endswith("trocar")
                                                 else "GERADO"),
                  "PROTOCOLO", protocolo_id, {})
            flash("Código novo gravado. O de antes deixou de valer — imprima o "
                  "recibo ou a recepção de novo para o cliente."
                  if acao.endswith("trocar") else
                  "Código de acompanhamento gravado. Ele sai no recibo e no "
                  "protocolo de recepção.", "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        # ENCERRAR E REABRIR — o débito «encerrar protocolo», de agosto.
        #
        # A regra inteira mora em `caixa_protocolo`, e a rota só liga os fios:
        # é ele quem recusa encerrar protocolo com dinheiro dentro, quem exige
        # o motivo escrito e quem recalcula a situação na volta.
        if request.method == "POST" and request.form.get("acao") in (
                "encerrar", "reabrir"):
            acao = request.form.get("acao")
            try:
                with db.transaction() as con:
                    if acao == "encerrar":
                        feito = CXP.encerrar(
                            con, protocolo_id,
                            situacao=request.form.get("encerramento"),
                            motivo=request.form.get("motivo"),
                            quem=_quem_esta_no_balcao(), agora=db.now())
                    else:
                        feito = CXP.reabrir(
                            con, protocolo_id,
                            motivo=request.form.get("motivo"),
                            quem=_quem_esta_no_balcao(), agora=db.now())
            except CXP.ProtocoloError as e:
                flash(str(e), "danger")
                return redirect(url_for("caixa_protocolo",
                                        protocolo_id=protocolo_id))
            audit(f"PROTOCOLO_{acao.upper()}", "PROTOCOLO", protocolo_id, feito)
            flash(
                f"Protocolo {feito['numero']} encerrado como "
                f"{CXP.ENCERRAMENTOS[feito['situacao']].split(' —')[0].lower()}."
                if acao == "encerrar" else
                f"Protocolo {feito['numero']} reaberto. A situação voltou a "
                f"sair dos itens, e o encerramento anterior ficou registrado.",
                "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        # VINCULAR / DESVINCULAR A PRENOTACAO DO RI — o debito «faca o vinculo».
        #
        # A ponte `cx_protocolos.ri_protocolo_id` e o que faz o lavrar do RI
        # achar sozinho os itens do caixa. Sem ela, 0 de ~21 mil protocolos
        # tem ligacao; o escrevente precisa apontar a prenotacao na tela.
        if request.method == "POST" and request.form.get("acao") in (
                "vincular_ri", "desvincular_ri"):
            acao = request.form.get("acao")
            try:
                with db.transaction() as con:
                    if acao == "vincular_ri":
                        ri_pid = (request.form.get("ri_protocolo_id") or "").strip()
                        if not ri_pid.isdigit():
                            raise CXP.ProtocoloError(
                                "Escolha a prenotação do Livro 1 para vincular.")
                        ri_numero = numero_digitado(ri_pid)
                        if ri_numero is None:
                            raise CXP.ProtocoloError(
                                f"Não achei a prenotação {ri_pid[:20]}. Confira o "
                                f"número no Livro 1 antes de vincular.")
                        feito = CXP.vincular_ri(con, protocolo_id, ri_numero)
                    else:
                        feito = CXP.desvincular_ri(con, protocolo_id)
            except CXP.ProtocoloError as e:
                flash(str(e), "danger")
                return redirect(url_for("caixa_protocolo",
                                        protocolo_id=protocolo_id))
            audit(f"PROTOCOLO_{acao.upper()}", "PROTOCOLO", protocolo_id, feito)
            if acao == "vincular_ri":
                flash(
                    f"Protocolo {feito['protocolo_numero']} vinculado à "
                    f"prenotação {feito['prenotacao_numero']}/"
                    f"{feito.get('prenotacao_livro') or '1A'}.", "success")
            else:
                flash(
                    f"Protocolo {feito['protocolo_numero']}: vínculo com a "
                    f"prenotação removido.", "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        # com as duas datas do pagamento (pedido do oficial, 03/11/2026)
        atos = [dict(r) for r in
                q("""SELECT a.*, l.data AS data_lancamento, l.data_pagamento
                       FROM cx_protocolo_atos a
                       LEFT JOIN cx_lancamentos l ON l.id = a.lancamento_id
                      WHERE a.protocolo_id=%s ORDER BY a.id""",
                  (protocolo_id,))]
        lanc = q("""SELECT * FROM cx_lancamentos WHERE protocolo_id=%s
                    ORDER BY data, id""", (protocolo_id,))
        soma = EMOL.somar_itens(atos)
        pendente = EMOL.somar_itens([a for a in atos if not a["quitado"]])
        busca = (request.args.get("busca_ato") or "").strip()
        achados = _atos_da_tabela(db, busca, protocolo_id=protocolo_id)
        # O TETO DO ART. 37 SOBRE OS REGISTROS DE GARANTIA (item 16.31).
        # **Só mede.** Como o teto se conta — por tipo de garantia ou pela soma
        # de todos os registros do título — está em disputa entre os colegas,
        # com ofício na corregedoria; quem decide é quem assina.
        with db.connect() as con:
            acima_do_teto = EMOL.garantias_acima_do_teto(
                atos, EMOL.teto_geral(
                    con, EMOL.vigencia_do_protocolo(con, protocolo_id)))
        # QUANTOS FALTAM QUITAR — RELATO #52. A contagem vem daqui, e nao de uma
        # conta no modelo: o botao de quitar tudo diz o numero no proprio rotulo,
        # e rotulo que conta errado e' pior que rotulo nenhum.
        faltam = len([a for a in atos if not a["quitado"]])
        with db.connect() as con:
            # **O QUE JÁ FOI LAVRADO COM ESTE ITEM** — achado do oficial em
            # 12/09/2026: «por que eu não vejo no protocolo menção às
            # averbações feitas?». O item marcava `usado_em`/
            # `usado_por_ato_id` desde que um ato o consome (RCPJ/RTD), mas
            # a ficha do protocolo nunca lia essas duas colunas — o
            # escrevente via o item como "quitado" ou não, sem saber que
            # ele já tinha virado a averbação nº 378. `usado_por_tabela`
            # (rg_atos ou at_certidoes) diz onde procurar; sem ela (item
            # marcado antes desta correção) o rótulo fica genérico.
            for a in atos:
                a["usado_rotulo"] = (
                    _rotulo_do_consumidor(con, a.get("usado_por_tabela"),
                                          a.get("usado_por_ato_id"))
                    if a.get("usado_em") else "")
            # A LISTA DE ATENCAO PARA FRAUDES, sobre o interessado.
            #
            # O PROTOCOLO E O "ATO REQUERIDO" do pedido do oficial: e aqui que
            # o cliente chega, da o nome e pede o ato. Avisar so quando o ato
            # for lavrado seria avisar depois de a casa ter trabalhado.
            #
            # So LE: o rastro se grava quando o operador reconhece o alerta.
            fraudes = FR.conferir_pessoas(con, [
                {"nome": p["interessado"],
                 "documento": p["interessado_documento"],
                 "papel_no_ato": "interessado"},
            ])
        prenotacao_ligada = None
        prenotacoes_ri = []
        atrib_p = (p["atribuicao"] or "") if "atribuicao" in p.keys() else ""
        ri_fk = p["ri_protocolo_id"] if "ri_protocolo_id" in p.keys() else None
        if atrib_p.upper() == "RI" or ri_fk:
            with db.connect() as con_ri:
                if ri_fk:
                    prenotacao_ligada = CXP.prenotacao_por_id(con_ri, int(ri_fk))
                prenotacoes_ri = CXP.prenotacoes_abertas(con_ri)
                # Se a ligada ja nao esta aberta, ainda assim aparece na lista
                # para o balcao ver o que esta gravado (e poder trocar).
                if prenotacao_ligada and all(
                        int(x["id"]) != int(prenotacao_ligada["id"])
                        for x in prenotacoes_ri):
                    prenotacoes_ri = [prenotacao_ligada] + prenotacoes_ri
        # OS DOCUMENTOS PARA QUALIFICACAO — relato #135, 15/10/2026. Os
        # retirados vêm junto, com o motivo: sumir da tela seria o DELETE
        # com outra cara.
        with db.connect() as con_doc:
            docs_qualificacao = PDOC.documentos(con_doc, protocolo_id)
            # AS EXIGÊNCIAS ABERTAS DE TODA ATRIBUIÇÃO — 26/10/2026. A ficha
            # pergunta à MESMA leitura que o portal do cliente e os avisos de
            # andamento: a geral deste protocolo, a nota devolutiva da
            # prenotação ligada e a qualificação negativa do título ligado.
            exigencias_abertas = CXEX.exigencias_abertas_do_protocolo(
                con_doc, protocolo_id)
            # O código só aparece para quem pratica ato (o AUDITOR vê a ficha,
            # mas o código é a senha do cliente). SÓ LÊ: a ficha é GET.
            acompanhamento = {
                "elegivel": ACOMP.elegivel(dict(p)),
                "codigo": (ACOMP.formatar_codigo(ACOMP.codigo_ja_gravado(
                    con_doc, protocolo_id) or "") or None)
                if usuario_papel() in ("ADMIN", "MANAGER", "USER") else None,
                "tem": bool(p["acompanhamento_hash"]),
                "situacao": ACOMP.situacao_publica(con_doc, dict(p)),
            }
        # AS TAREFAS DO PROTOCOLO — 26/10/2026, o oficial: «precisamos poder
        # criar uma tarefa a partir do protocolo e precisamos poder linkar um
        # protocolo a uma tarefa nova ou preexistente». O vínculo é o da pasta
        # do processo (`processo_pasta`), visto daqui.
        import json as _json
        import processo_pasta as PASTA
        with db.connect() as con_tar:
            tarefas_do_protocolo = PASTA.processos_da_peca(con_tar, "cx_protocolos", protocolo_id)
            tarefas_abertas = PASTA.tarefas_abertas(con_tar)
        try:
            setores = _json.loads(db.get_setting("sectors", "[]") or "[]")
        except ValueError:
            setores = []
        def abas_da_ficha() -> dict:
            """A régua do layout novo. Só ele chama."""
            return CXABAS.abas_do_protocolo(
                dict(p), atos=atos, faltam=faltam,
                encerrado=CXP.esta_encerrado(p["situacao"]),
                documentos=docs_qualificacao["ativos"],
                exigencias=exigencias_abertas, tarefas=tarefas_do_protocolo,
                lancamentos=lanc, acompanhamento=acompanhamento)
        quitados = sum(1 for a in atos if a["quitado"])
        # O PAGAMENTO QUE AINDA NÃO FECHA (F005). O dinheiro do cliente que
        # está nos depósitos do protocolo — a parte em espécie ou Pix, ou o
        # que a cobrança trouxe a menos — não quita item enquanto a soma não
        # fecha, e a ficha diz quanto falta em vez de deixar só o saldo.
        with db.connect() as con:
            abertos = [a for a in atos if not a["quitado"] and not a.get("gratuito")]
            pagos = DEP.pago_dos_itens(con, [a["id"] for a in abertos])
            saldo_dos_depositos = DEP.saldo_do_protocolo(con, protocolo_id)
            # As formas que pagaram cada item pelo depósito — é por elas que o
            # oficial estorna UMA parte (`estornar_parte`).
            if usuario_papel() in ("ADMIN", "MANAGER"):
                for a in atos:
                    if (str(a.get("quitado_por") or "").startswith("DEPÓSITO PRÉVIO")
                            or pagos.get(int(a["id"]))):
                        a["partes"] = [{"deposito_id": pt["deposito_id"],
                                        "numero": pt["numero"], "rotulo": pt["rotulo"],
                                        "valor": reais(pt["valor"])}
                                       for pt in DEP.partes_do_item(con, a["id"])
                                       if pt["valor"] > 0]
        for a in abertos:
            a["pago_parcial"] = pagos.get(int(a["id"]), 0)
            a["falta_parcial"] = max(0, centavos(a["valor_total"]) - a["pago_parcial"])
            a["pago_parcial_rs"] = reais(a["pago_parcial"])
            a["falta_parcial_rs"] = reais(a["falta_parcial"])
        devido = sum(a["falta_parcial"] for a in abertos)
        parcial = None
        if abertos and (saldo_dos_depositos or any(a["pago_parcial"] for a in abertos)) \
                and devido > saldo_dos_depositos:
            parcial = {"falta": reais(devido - saldo_dos_depositos),
                       "nos_depositos": reais(saldo_dos_depositos),
                       "pago_nos_itens": reais(sum(a["pago_parcial"] for a in abertos))}

        def _pagamento_integrado() -> str:
            import cobranca as CB
            with db.connect() as con:
                return CB.instituicao_ligada(CB.configuracao(con))

        with db.connect() as con:
            terceiros_do_protocolo = RMR.do_protocolo(con, protocolo_id)
            import cobranca as CB
            # A cobrança que paga o protocolo sozinha (G020): a tela avisa ao
            # lado do «quitar», e a rota recusa a baixa à mão como Boleto.
            cobrancas_do_protocolo = CB.cobrancas_que_pagam(con, protocolo_id)
            # O pagamento de selo cancelado que voltou ao protocolo (F016).
            import selo_credito as SCR
            creditos_de_selo = SCR.do_protocolo(con, protocolo_id)
        return render_template("caixa_protocolo.html", p=p, atos=atos,
                               cobrancas_do_protocolo=cobrancas_do_protocolo,
                               creditos_de_selo=creditos_de_selo,
                               terceiros_do_protocolo=terceiros_do_protocolo,
                               terceiros_sem_recibo=[t for t in terceiros_do_protocolo
                                                     if t["lancamento_vivo"]
                                                     and not t.get("recibo_id")
                                                     and t["situacao"] in RMR.VIVAS],
                               abas_da_ficha=abas_da_ficha,
                               quitados=quitados,
                               servico_desde_sugerido=CXP.data_do_servico_sugerida(
                                   p, quitados, db.now(),
                                   pago_em=min((str(a["data_pagamento"])[:10] for a in atos
                                                if a.get("data_pagamento")), default=None)),
                               tarefas_do_protocolo=tarefas_do_protocolo,
                               tarefas_abertas=tarefas_abertas,
                               usuarios_da_tarefa=db.list_users(active_only=True),
                               setores_da_tarefa=setores if isinstance(setores, list) else [],
                               docs_qualificacao=docs_qualificacao,
                               exigencias_abertas=exigencias_abertas,
                               TIPOS_DE_DOCUMENTO=PDOC.TIPOS_DE_DOCUMENTO,
                               PAPEIS_QUE_ANEXAM=PDOC.PAPEIS_QUE_ANEXAM,
                               fraudes=fraudes,
                               lancamentos=lanc, SITUACOES=SITUACOES,
                               soma=soma, pendente=pendente, busca_ato=busca,
                               achados=achados, TABELAS=EMOL.TABELAS_FAIXA,
                               ATALHOS_FAIXA=EMOL.TODOS_OS_ATALHOS_NA_FAIXA,
                               SERVICOS_BASE_METADE=EMOL.SERVICOS_TJ_PEDEM_O_VALOR_DO_IMOVEL,
                               # RELATO #52: o rótulo do botão diz quantos
                               # faltam, e a forma de pagamento do lote é
                               # escolhida uma vez só — o pagamento é um.
                               faltam=faltam, FORMAS=FORMAS_PAGAMENTO,
                               TIPOS=TIPOS_PROTOCOLO,
                               ENCERRAMENTOS=CXP.ENCERRAMENTOS,
                               encerrado=CXP.esta_encerrado(p["situacao"]),
                               TIPOS_DOCUMENTO=TIPOS_DOCUMENTO,
                               prenotacao_ligada=prenotacao_ligada,
                               prenotacoes_ri=prenotacoes_ri,
                               acima_do_teto=acima_do_teto,
                               acompanhamento=acompanhamento,
                               parcial=parcial,
                               pagamento_integrado=_pagamento_integrado())

    # ---------------------------------------- o crédito do selo cancelado (F016)

    @app.route("/caixa/protocolos/<int:protocolo_id>/creditos-de-selo/<int:credito_id>/devolvido",
               methods=["POST"])
    @roles_required("ADMIN", "MANAGER")
    def caixa_credito_de_selo_devolvido(protocolo_id, credito_id):
        """O crédito do selo cancelado foi devolvido ao cliente: fecha. ESCREVE.

        Só REGISTRA o que o caixa fez (o estorno ou a saída, com recibo): o
        dinheiro não se move aqui. A unidade devolvida sai do saldo do item,
        para o próximo selo não usar um pagamento que já voltou ao cliente
        (`selo_credito.devolver_ao_cliente`). Só ADMIN e gerente.
        """
        import selo_credito as SCR
        volta = redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id)
                         + "#creditos-de-selo")
        with db.connect() as con:
            c = banco(con).um("SELECT protocolo_id FROM cx_selo_creditos WHERE id = %s",
                              (int(credito_id),)) \
                if banco(con).tem_tabela("cx_selo_creditos") else None
        if not c or int(c["protocolo_id"] or 0) != int(protocolo_id):
            abort(404)
        try:
            with db.transaction() as con:
                feito = SCR.devolver_ao_cliente(con, credito_id,
                                                motivo=request.form.get("motivo"),
                                                usuario=usuario_nome(), agora=db.now())
        except SCR.CreditoError as e:
            flash(str(e), "danger")
            return volta
        audit("SELO_CREDITO_DEVOLVIDO_AO_CLIENTE", "PROTOCOLO", protocolo_id,
              {"credito_id": feito["id"], "selo": feito["selo_numero"],
               "valor_centavos": feito["valor_centavos"],
               "motivo": feito["nota_encerramento"]})
        flash(f"Crédito do selo {feito['selo_numero']} fechado como devolvido ao cliente.",
              "success")
        return volta

    # ---------------------------------------- o cálculo que vira serviço

    @app.route("/caixa/protocolos/<int:protocolo_id>/virar-servico", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_protocolo_virar_servico(protocolo_id):
        """O cliente que só perguntou o valor volta para fazer o serviço. A regra mora em `CXP.virar_servico`."""
        try:
            with db.transaction() as con:
                feito = CXP.virar_servico(
                    con, protocolo_id, servico_desde=request.form.get("servico_desde"),
                    motivo=request.form.get("motivo"), quem=usuario_nome(), agora=db.now())
        except CXP.ProtocoloError as e:
            flash(str(e), "danger")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
        audit("PROTOCOLO_VIROU_SERVICO", "PROTOCOLO", protocolo_id, feito)
        flash(f"Protocolo {feito['numero']} agora é de serviço. O número, os itens e os pagamentos "
              f"continuam os mesmos.", "success")
        return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

    @app.route("/caixa/protocolos/calculos-quitados", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER")
    def caixa_calculos_quitados():
        """Os protocolos de só cálculo com dinheiro no caixa, para corrigir de uma vez.

        Cada um passa pela mesma regra do botão da ficha, com a data da abertura, e fica com
        a própria linha na auditoria. Quem desmarca é quem conhece o caso.
        """
        if request.method == "POST":
            feitos, recusas = 0, []
            for digitado in request.form.getlist("protocolo_id"):
                protocolo_id = numero_digitado(digitado)
                if protocolo_id is None:
                    continue
                try:
                    with db.transaction() as con:
                        feito = CXP.virar_servico(con, protocolo_id, motivo=request.form.get("motivo"),
                                                  quem=usuario_nome(), agora=db.now())
                except CXP.ProtocoloError as e:
                    recusas.append(str(e))
                    continue
                audit("PROTOCOLO_VIROU_SERVICO", "PROTOCOLO", protocolo_id, feito)
                feitos += 1
            if feitos:
                flash(f"{feitos} protocolo(s) agora são de serviço. O número, os itens e os pagamentos "
                      f"continuam os mesmos.", "success")
            elif not recusas:
                flash("Marque ao menos um protocolo. Nada foi alterado.", "warning")
            for recusa in recusas[:5]:
                flash(recusa, "danger")
            return redirect(url_for("caixa_calculos_quitados"))
        with db.connect() as con:
            linhas = CXP.calculos_quitados(con)
        return render_template("caixa_calculos_quitados.html", linhas=linhas)

    # ---------------------------------------- documentos para qualificação
    #
    # RELATO #135, 15/10/2026, aberto da tarefa 386: «criar no protocolo geral
    # ou em notas aba de anexar documentos para fim de qualificação». A tarefa
    # guardava os papéis numa pasta sincronizada, fora do backup e fora da
    # tela de quem qualifica. A regra mora em `protocolo_documentos`; aqui só
    # se ligam os fios.

    def _pasta_dos_documentos_do_protocolo(numero) -> Path:
        """Dentro da pasta de arquivos que o backup varre — a régua da prenotação."""
        raiz = Path(db.get_setting("archive_root", "").strip()
                    or (Path(db.db_path).parent / "arquivos"))
        return PDOC.pasta_de_qualificacao(raiz, numero)

    @app.route("/caixa/protocolos/<int:protocolo_id>/documentos", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_protocolo_documentos(protocolo_id):
        """Anexa um ou mais documentos para qualificação ao protocolo. ESCREVE."""
        from storage import save_upload
        volta = url_for("caixa_protocolo", protocolo_id=protocolo_id) + "#documentos-qualificacao"
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        enviados = [f for f in request.files.getlist("documento") if f and f.filename]
        if not enviados:
            flash("Escolha o arquivo antes de anexar.", "danger")
            return redirect(volta)
        tipo = request.form.get("tipo") or ""
        descricao = request.form.get("descricao") or ""
        # O LOTE INTEIRO SE CONFERE ANTES DE UM BYTE IR AO DISCO: um arquivo
        # ruim no meio de cinco não deixa os quatro bons gravados pela metade.
        try:
            for f in enviados:
                PDOC.conferir_arquivo(*PDOC.medir_envio(f))
        except PDOC.DocumentoError as e:
            flash(str(e), "danger")
            return redirect(volta)
        pasta = _pasta_dos_documentos_do_protocolo(p["numero"])
        salvos = [save_upload(f, pasta) for f in enviados]
        ids = []
        try:
            with db.transaction() as con:
                for info in salvos:
                    ids.append(PDOC.registrar(
                        con, protocolo_id, info, tipo=tipo, descricao=descricao,
                        usuario_id=usuario_id(), agora=db.now()))
        except PDOC.DocumentoError as e:
            # A transação voltou atrás; os arquivos gravados há pouco saem do
            # disco junto, senão ficariam órfãos sem linha nenhuma que os cite.
            for info in salvos:
                try:
                    Path(info["stored_path"]).unlink()
                except OSError:
                    pass
            flash(str(e), "danger")
            return redirect(volta)
        audit("PROTOCOLO_DOCUMENTO_ANEXADO", "PROTOCOLO", protocolo_id,
              {"anexos": ids, "tipo": tipo,
               "arquivos": [i["original_name"] for i in salvos],
               "sha256": [i["sha256"] for i in salvos]})
        flash(f"{len(ids)} documento(s) anexado(s) ao protocolo {p['numero']}.",
              "success")
        return redirect(volta)

    @app.route("/caixa/protocolos/<int:protocolo_id>/documentos/<int:anexo_id>/retirar",
               methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_protocolo_documento_retirar(protocolo_id, anexo_id):
        """Retira o documento da lista, com motivo. Não apaga nada. ESCREVE."""
        volta = url_for("caixa_protocolo", protocolo_id=protocolo_id) + "#documentos-qualificacao"
        if not q1("SELECT id FROM cx_protocolos WHERE id=%s", (protocolo_id,)):
            abort(404)
        try:
            with db.transaction() as con:
                r = PDOC.retirar(con, protocolo_id, anexo_id,
                                 motivo=request.form.get("motivo") or "",
                                 por=usuario_nome(), agora=db.now())
        except PDOC.DocumentoError as e:
            flash(str(e), "danger")
            return redirect(volta)
        audit("PROTOCOLO_DOCUMENTO_RETIRADO", "PROTOCOLO", protocolo_id,
              {"anexo": anexo_id, "arquivo": r["original_name"],
               "sha256": r["sha256"], "motivo": r["retirado_motivo"]})
        flash(f"«{r['original_name']}» retirado da lista. O arquivo continua "
              "guardado, e o motivo fica registrado.", "success")
        return redirect(volta)

    # ------------------------------------------- nota de exigência geral
    #
    # «precisamos que todas as atribuições tenham nota de exigência» — o
    # oficial, 26/10/2026. Notas, Registro Civil e Protesto não tinham nota
    # nenhuma; o RI e o RCPJ/RTD continuam com as deles. A regra mora em
    # `caixa_exigencia`; aqui só se ligam os fios.
    #
    # O CONFERIDOR DO PAPEL na tela de Modelos e em quem grava o ajuste: o
    # boneco geral só tem `hoje`, `agora` e `sv`, e reprovaria todo ajuste.
    import modelos_elementos as ELEM
    app.extensions.setdefault("conferidores_de_modelo", {})[
        CXEX.CHAVE_DO_PAPEL] = CXEX.conferir_modelo
    ELEM.CONFERIDORES[CXEX.CHAVE_DO_PAPEL] = CXEX.conferir_modelo

    def _tela_das_exigencias(p, *, form=None, avisos=()):
        """A tela da nota de exigência do protocolo. Só LÊ."""
        with db.connect() as con:
            notas = CXEX.do_protocolo(con, p["id"])
            abertas = CXEX.exigencias_abertas_do_protocolo(con, p["id"])
        return render_template(
            "caixa_exigencias.html", p=p, notas=notas,
            # As das atribuições com nota própria aparecem aqui só para LER:
            # quem as abre e as dá por cumpridas é a tela delas.
            de_outras_atribuicoes=[x for x in abertas if x["origem"] != "GERAL"],
            ATRIBUICOES=CXEX.ATRIBUICOES_DA_EXIGENCIA,
            COM_NOTA_PROPRIA=CXEX.ATRIBUICOES_COM_NOTA_PROPRIA,
            SITUACOES_DA_NOTA=CXEX.SITUACOES,
            sugerida=CXEX.atribuicao_sugerida(p),
            atribuicao_do_protocolo=(p["atribuicao"] or "").upper(),
            encerrado=CXP.esta_encerrado(p["situacao"]),
            form=form or {}, avisos=list(avisos),
            hoje=date.today().isoformat())

    @app.route("/caixa/protocolos/<int:protocolo_id>/exigencias",
               methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    # O AUDITOR vê; abrir a nota (POST) exige papel que pratica ato.
    @roles_required("ADMIN", "MANAGER", "USER", metodos=("POST",))
    def caixa_exigencias(protocolo_id):
        """A nota de exigência do protocolo geral: abrir, ver e imprimir.

        **A REGRA DO BALCÃO (o oficial, 26/10/2026):** o texto da exigência
        não leva nome de terceiros, porque ele pode subir ao portal do
        cliente. Quando o texto traz CPF/CNPJ ou o que parece nome em
        maiúsculas, a tela AVISA e devolve o formulário preenchido; quem
        escreveu confere e confirma. Não é recusa: falso positivo existe, e
        a decisão é de quem está no balcão.
        """
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        if request.method == "GET":
            return _tela_das_exigencias(p)

        form = {k: (request.form.get(k) or "").strip()
                for k in ("texto", "atribuicao", "fundamento", "prazo_ate")}
        avisos = CXEX.avisos_do_texto(form["texto"])
        confirmou = request.form.get("revisei_o_texto") == "1"
        if avisos and not confirmou:
            return _tela_das_exigencias(p, form=form, avisos=avisos)
        try:
            with db.transaction() as con:
                nova = CXEX.abrir(
                    con, protocolo_id, texto=form["texto"],
                    atribuicao=form["atribuicao"],
                    fundamento=form["fundamento"],
                    prazo_ate=form["prazo_ate"], quem=usuario_nome(),
                    usuario_id=usuario_id(), agora=db.now())
        except CXEX.ExigenciaError as e:
            flash(str(e), "danger")
            return _tela_das_exigencias(p, form=form)
        # O TEXTO NÃO VAI À AUDITORIA: ele está na linha da nota, e a
        # auditoria é lida por quem confere o sistema, e não o atendimento.
        audit("PROTOCOLO_EXIGENCIA_ABERTA", "PROTOCOLO", protocolo_id,
              {"protocolo": p["numero"], "exigencia": nova["id"],
               "numero": nova["numero"], "atribuicao": nova["atribuicao"],
               "itens": len(nova["itens"]),
               "aviso_de_terceiro_confirmado": bool(avisos)})
        flash(f"Nota de exigência nº {nova['numero']} aberta no protocolo "
              f"{p['numero']}, com {len(nova['itens'])} exigência(s). Imprima "
              "a nota para entregar ao interessado.", "success")
        return redirect(url_for("caixa_exigencias", protocolo_id=protocolo_id)
                        + f"#exigencia-{nova['id']}")

    @app.route("/caixa/protocolos/<int:protocolo_id>/exigencias/"
               "<int:exigencia_id>/cumprida", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_exigencia_cumprida(protocolo_id, exigencia_id):
        """Dá a nota por cumprida: quem e quando. ESCREVE."""
        volta = url_for("caixa_exigencias", protocolo_id=protocolo_id)
        try:
            with db.transaction() as con:
                e = CXEX.dar_por_cumprida(
                    con, protocolo_id, exigencia_id, quem=usuario_nome(),
                    observacao=request.form.get("observacao"), agora=db.now())
        except CXEX.ExigenciaError as erro:
            flash(str(erro), "danger")
            return redirect(volta)
        audit("PROTOCOLO_EXIGENCIA_CUMPRIDA", "PROTOCOLO", protocolo_id,
              {"exigencia": int(exigencia_id), "numero": e["numero"]})
        flash(f"Nota de exigência nº {e['numero']} dada por cumprida.", "success")
        return redirect(volta + f"#exigencia-{exigencia_id}")

    @app.route("/caixa/protocolos/<int:protocolo_id>/exigencias/"
               "<int:exigencia_id>/cancelar", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_exigencia_cancelar(protocolo_id, exigencia_id):
        """Cancela a nota, com motivo escrito. Não apaga nada. ESCREVE."""
        volta = url_for("caixa_exigencias", protocolo_id=protocolo_id)
        try:
            with db.transaction() as con:
                e = CXEX.cancelar(
                    con, protocolo_id, exigencia_id, quem=usuario_nome(),
                    motivo=request.form.get("motivo"), agora=db.now())
        except CXEX.ExigenciaError as erro:
            flash(str(erro), "danger")
            return redirect(volta)
        audit("PROTOCOLO_EXIGENCIA_CANCELADA", "PROTOCOLO", protocolo_id,
              {"exigencia": int(exigencia_id), "numero": e["numero"],
               "motivo": e["cancelada_motivo"]})
        flash(f"Nota de exigência nº {e['numero']} cancelada. Ela continua à "
              "vista, com o motivo.", "success")
        return redirect(volta + f"#exigencia-{exigencia_id}")

    @app.route("/caixa/protocolos/<int:protocolo_id>/exigencias/"
               "<int:exigencia_id>/papel")
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    def caixa_exigencia_papel(protocolo_id, exigencia_id):
        """O papel da nota — PDF, e o `.odt` com `?formato=odt`. Só LÊ o banco.

        O modelo é o do catálogo (`CAIXA_EXIGENCIA`), que o oficial edita em
        Modelos. A data do papel é a da NOTA, e não a de hoje: reimprimir
        semanas depois não pode mudar a data do que se exigiu.
        """
        from ri_web import data_por_extenso
        volta = url_for("caixa_exigencias", protocolo_id=protocolo_id)
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        with db.connect() as con:
            e = CXEX.uma(con, exigencia_id)
            corpo = MODELOS.corpo_de(con, CXEX.CHAVE_DO_PAPEL)
        if not p or not e or int(e["protocolo_id"]) != int(protocolo_id):
            abort(404)
        dia = str(e["aberta_em"] or "")[:10]
        try:
            html = CXEX.montar_papel(
                modelo=corpo, sv=bloco_serventia(), p=dict(p), e=e,
                itens=e["itens"],
                documento=mascarar_documento(p["interessado_documento"]),
                nome_da_atribuicao=e["atribuicao_nome"],
                aberto_em=fmt_date(p["data_abertura"]),
                emitida_em=fmt_date(dia),
                prazo_ate=fmt_date(e["prazo_ate"]) if e["prazo_ate"] else "",
                data_extenso=data_por_extenso(date.fromisoformat(dia)),
                emitido_por=usuario_nome(),
                funcao=usuario_funcao())
        except Exception as erro:                       # noqa: BLE001 — o recado
            flash("O modelo da nota de exigência tem um erro: "
                  f"{SEGWEB.erro_do_modelo(erro, CXEX.CHAVE_DO_PAPEL)}", "danger")
            return redirect(volta)
        arquivo = gerar_odt(html_para_odf(html),
                            titulo=f"Nota de exigência {p['numero']}-{e['numero']}")
        audit("PROTOCOLO_EXIGENCIA_IMPRESSA", "PROTOCOLO", protocolo_id,
              {"exigencia": int(exigencia_id), "numero": e["numero"]})
        return IMPW.resposta_do_papel(
            arquivo, nome=f"nota-de-exigencia-{p['numero']}-{e['numero']}",
            get_setting=db.get_setting, voltar_para=volta)

    @app.route("/caixa/protocolos/novo", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_protocolos_novo():
        """Atalho: o formulário de abrir protocolo mora em /caixa/protocolos.

        Robôs e links antigos pediam /caixa/protocolos/novo e levavam 404.
        """
        if request.method == "POST":
            # Reaproveita o mesmo POST da lista (acao=novo).
            return caixa_protocolos()
        return redirect(url_for("caixa_protocolos") + "#novo")

    @app.route("/caixa/emolumentos/buscar")
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    def caixa_emolumentos_buscar():
        """Busca de atos da tabela — JSON para quem digita na hora.

        Era 404: a busca sempre existiu em /caixa/emolumentos?busca=, mas o
        atalho /buscar é o que a tela e os testes esperam.
        """
        termo = (request.args.get("q") or request.args.get("busca") or "").strip()
        limite = 30
        try:
            limite = min(100, max(1, int(request.args.get("limite") or 30)))
        except (TypeError, ValueError):
            limite = 30
        with db.connect() as con:
            linhas = EMOL.buscar(con, termo, limite=limite) if termo else []
        if request.args.get("formato") == "html":
            return render_template("_atos_da_tabela_fragmento.html",
                                   achados=linhas, busca=termo, protocolo_id=None)
        return {
            "ok": True,
            "busca": termo,
            "total": len(linhas),
            "itens": [dict(r) if hasattr(r, "keys") else r for r in linhas],
        }

    @app.route("/caixa/protocolos/<int:protocolo_id>/atos-da-tabela")
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    def caixa_protocolo_atos_da_tabela(protocolo_id):
        """A lista de atos da tabela, sozinha — para a busca que não recarrega.

        RELATO #53 do oficial: «itens da tabela ao procurar o ato poderiam ser
        listados automaticamente — para procurar um item para acrescentar da
        tabela no protocolo precisa clicar em pesquisar, daí recarrega a página
        e vai lá pra cima, fazendo perder tempo».

        **SÓ LÊ.** Não grava, não muda situação e não lança nada: é a mesma
        consulta que a tela do protocolo já faz ao abrir com `?busca_ato=`.

        E devolve o fragmento do **mesmo** `_atos_da_tabela.html` que a tela
        usa — duas montagens da mesma lista divergiriam no primeiro conserto, e
        a lista que aparece ao digitar deixaria de ser a que aparece ao clicar.
        """
        if not q1("SELECT id FROM cx_protocolos WHERE id=%s", (protocolo_id,)):
            abort(404)
        busca = (request.args.get("busca") or "").strip()
        achados = (_atos_da_tabela(db, busca, protocolo_id=protocolo_id)
                   if busca else [])
        # Sem termo: devolve fragmento explicito (antes saiam ~5 bytes vazios).
        return render_template("_atos_da_tabela_fragmento.html",
                               achados=achados,
                               busca=busca, protocolo_id=protocolo_id,
                               vazio_sem_busca=not bool(busca),
                               SERVICOS_BASE_METADE=EMOL.SERVICOS_TJ_PEDEM_O_VALOR_DO_IMOVEL)

    def _quem_esta_no_balcao() -> str | None:
        """O nome de quem esta logado, pelo mesmo caminho da auditoria.

        Nao se digita: campo que o operador tem de preencher para o rastro
        ficar bom e campo que fica vazio.
        """
        uid = usuario_id()
        if not uid:
            return None
        u = db.get_user(int(uid))
        return (u["username"] if u else None)

    @app.route("/caixa/protocolos-parados")
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    def caixa_protocolos_parados():
        """Os protocolos abertos que nunca ganharam item — os de encerrar.

        SEM ESTA TELA A FUNCAO NAO EXISTIRIA NA PRATICA: sao 640 no acervo
        desta casa, perdidos numa lista de 21.348. Procurar um a um seria o
        mesmo que nao ter por onde encerrar.
        """
        with db.connect() as con:
            parados = CXP.abertos_sem_item(con)
            total = CXP.quantos_abertos_sem_item(con)
        return render_template("caixa_protocolos_parados.html",
                               parados=parados, total=total)

    @app.route("/caixa/protocolos/<int:protocolo_id>/recepcao", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_recepcao(protocolo_id):
        """Protocolo de recepção: o comprovante que fica com o cliente.

        É o documento que prova o que entrou no balcão — quem trouxe, o que
        trouxe e para quê. Sai do cartório, então CPF, telefone e e-mail vão
        mascarados (Lei 13.709/2018, art. 6º, III — só o necessário).

        POST COM O TOKEN (M8 do LS01, lote LX11). Era GET, e GET que grava
        não passa pelo CSRF da casa: o `SameSite=Lax` manda o cookie em link
        vindo de fora, e bastava um link ou `<img>` com o id para gravar em
        nome de quem estivesse logado. O botão da tela manda o formulário. Aqui grava a
        hora da recepção (`recepcao_em`).
        """
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        itens = [dict(r) for r in
                 q("SELECT * FROM cx_protocolo_atos WHERE protocolo_id=%s ORDER BY id",
                   (protocolo_id,))]
        soma = EMOL.somar_itens(itens)
        pendente = EMOL.somar_itens([i for i in itens if not i["quitado"]])

        from jinja2.sandbox import SandboxedEnvironment
        env = SandboxedEnvironment(autoescape=False)
        # O CÓDIGO DE ACOMPANHAMENTO no comprovante de abertura (portal do
        # cliente, 26/10/2026). Esta rota é POST e já grava a hora da
        # recepção: o código nasce aqui na primeira vez, e nas outras é lido.
        endereco_do_portal = db.get_setting(PORTAL.CHAVE_URL, "")
        with db.transaction() as _t:
            acompanhamento = ACOMP.codigo_para_o_papel(
                _t, protocolo_id, endereco_do_portal=endereco_do_portal)
        with db.connect() as _c:
            _modelo = MODELOS.corpo_de(_c, "CAIXA_RECEPCAO")
        # O PAPEL DIZ QUANDO O SERVIÇO ENTROU, E NÃO QUANDO O CÁLCULO ABRIU. A hora é a da
        # abertura: em outro dia, ela afirmaria um momento que ninguém anotou.
        servico_desde = p["servico_desde"] or str(p["data_abertura"])[:10]
        hora_vale = servico_desde == str(p["data_abertura"])[:10]
        html = env.from_string(_modelo).render(
            p={**dict(p), "hora": p["hora"] if hora_vale else None}, itens=itens, soma=soma, pendente=pendente,
            acompanhamento=acompanhamento,
            sv=bloco_serventia(),
            documento=mascarar_documento(p["interessado_documento"]),
            telefone=mascarar_telefone(p["telefone"]),
            email=mascarar_email(p["email"]),
            observacao=mascarar_texto(p["observacao"]),
            data=fmt_date(servico_desde),
            previsao=fmt_date(p["previsao_entrega"]) if p["previsao_entrega"] else "",
            emitido_por=usuario_nome(), funcao=usuario_funcao())
        arquivo = gerar_odt(html_para_odf(html),
                            titulo=f"Protocolo de recepção {p['numero']}")
        with db.transaction() as con:
            banco(con).escrever("UPDATE cx_protocolos SET recepcao_em=%s WHERE id=%s",
                        (db.now(), protocolo_id))
        audit("RECEPCAO_EMITIDA", "PROTOCOLO", protocolo_id, {"numero": p["numero"]})
        return Response(arquivo, mimetype="application/vnd.oasis.opendocument.text",
                        headers={"Content-Disposition":
                                 f'attachment; filename="recepcao-{p["numero"]}.odt"'})

    # ------------------------------------------------- portal do cliente
    #
    # «Portal do cliente para acompanhar o pedido e baixar o recibo», no VPS
    # do WhatsApp — o oficial, 26/10/2026. O servidor EMPURRA o retrato para a
    # VPS (saída, HTTPS, token no cofre); a VPS não alcança a casa. A regra
    # mora em `portal_cliente`; aqui só se ligam os fios.

    @app.route("/caixa/portal-do-cliente", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER")
    def caixa_portal_cliente():
        if request.method == "POST":
            # GRAVAR É SÓ DO ADMIN: a tela grava o endereço para onde o token
            # vai. Aberta a mais gente, trocar o endereço pelo de fora
            # entregaria o token no próximo envio — a regra do WhatsApp (LS01).
            if usuario_papel() != "ADMIN":
                abort(403)
            acao = request.form.get("acao") or "gravar"
            if acao == "enviar":
                resumo = PORTAL.enviar(db)
                audit("PORTAL_CLIENTE_ENVIO", "PORTAL", None, resumo)
                if resumo.get("ok"):
                    flash(f"Portal atualizado: {resumo['enviados']} protocolo(s) "
                          f"enviado(s), {resumo['removidos']} retirado(s)"
                          + (f", {resumo['incompletos']} sem o PDF do recibo "
                             f"(sobe na próxima rodada)" if resumo["incompletos"]
                             else "") + ".", "success")
                else:
                    flash(f"Nada subiu: {resumo.get('motivo')}.", "warning")
                return redirect(url_for("caixa_portal_cliente"))
            try:
                with db.transaction() as con:
                    PORTAL.gravar_configuracao(
                        con, url=request.form.get("url"),
                        ligado=bool(request.form.get("ligado")),
                        token=request.form.get("token"),
                        apagar_token=bool(request.form.get("apagar_token")))
            except (PORTAL.PortalError, ValueError, RuntimeError) as e:
                flash(f"A configuração não foi gravada: {e}", "danger")
                return redirect(url_for("caixa_portal_cliente"))
            # O token não vai para a auditoria — só se ele mudou.
            audit("PORTAL_CLIENTE_CONFIG", "PORTAL", None,
                  {"url": (request.form.get("url") or "").strip(),
                   "ligado": bool(request.form.get("ligado")),
                   "token_trocado": bool((request.form.get("token") or "").strip()),
                   "token_apagado": bool(request.form.get("apagar_token"))})
            flash("Configuração do portal gravada. O token não aparece na tela "
                  "nem no log.", "success")
            return redirect(url_for("caixa_portal_cliente"))
        with db.connect() as con:
            cfg = PORTAL.configuracao(con)
        return render_template("caixa_portal_cliente.html", cfg=cfg,
                               pode_gravar=usuario_papel() == "ADMIN",
                               DIAS_DEPOIS_DE_ENCERRADO=PORTAL.DIAS_DEPOIS_DE_ENCERRADO,
                               DIAS_DO_ABERTO=PORTAL.DIAS_DO_ABERTO,
                               SEM_RECIBO=sorted(PORTAL.SEM_RECIBO_NO_PORTAL),
                               LIBERADO=sorted(PORTAL.RECIBO_LIBERADO_NO_PORTAL),
                               FORA=sorted(ACOMP.FORA_DO_ACOMPANHAMENTO))

    # ------------------------------------------------- itens e orçamento

    @app.route("/caixa/protocolos/<int:protocolo_id>/itens", methods=["POST"])
    @roles_required("ADMIN", "MANAGER", "USER")
    def caixa_protocolo_itens(protocolo_id):
        SEM_FORMA_DE_PAGAMENTO = (
            "Escolha a forma de pagamento: sem ela o lançamento entra no caixa "
            "sem dizer como o cliente pagou. Nada foi quitado.")

        def _ciencia_do_por_fora(forma: str) -> dict | None:
            import cobranca as CB
            with db.connect() as con:
                cfg = CB.configuracao(con)
            try:
                return CB.conferir_pagamento_por_fora(
                    forma, cfg,
                    afirmo=request.form.get("afirmo") == "1",
                    afirmacao=request.form.get("afirmacao"),
                    ciencia=request.form.get("afirmo_ciencia") == "1")
            except CB.CobrancaError as erro:
                raise CaixaError(str(erro)) from erro
        """Acrescenta, quita ou remove um item do protocolo.

        O valor NÃO é digitado: vem da tabela do tribunal. Ou o ato tem valor
        fixo, e se escolhe pelo código; ou depende do valor do negócio, e se
        informa a base para achar a faixa.
        """
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        # ENCERRADO NÃO MEXE EM ITEM NEM EM DINHEIRO: a regra é a de `CXP.encerrar`, da nota de exigência
        # e do documento. Quem precisa mudar reabre primeiro, e ficam o rastro das duas coisas. Sem isto,
        # o dinheiro entrava no caixa com a situação ainda em ENTREGUE ou CANCELADO.
        if CXP.esta_encerrado(p["situacao"]):
            flash(f"O protocolo {p['numero']} está encerrado: reabra-o para mexer nos itens. "
                  "Nada foi alterado.", "warning")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
        acao = request.form.get("acao")

        if acao == "acrescentar":
            servico = (request.form.get("servico") or "").strip()
            tabela = (request.form.get("tabela") or "").strip()
            base = (request.form.get("base_calculo") or "").strip()
            # O 16.22.4.1 (e os irmãos de SERVICOS_TJ_BASE_METADE_NA_16_9) não
            # é faixa numerada: o cadastro tem total zero e o preço sai da
            # 16.9 com metade da base. Sem o valor do imóvel não há conta.
            codigo_atalho = EMOL.codigo_tj_do_atalho(tabela)
            if codigo_atalho and not base:
                # O 16.36 (T073) é 50% do valor do registro pelo valor do
                # imóvel inteiro — não é a área, como no 16.22.4.1.
                qual_valor = ("o valor do imóvel"
                              if codigo_atalho in EMOL.SERVICOS_TJ_METADE_DO_VALOR_NA_16_3
                              else "o valor da área")
                flash(
                    f"O item {codigo_atalho} depende do valor do imóvel. "
                    f"Informe {qual_valor} na caixa «Tabela».",
                    "danger",
                )
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # Sem base, faixa_por_valor(0) cai na PRIMEIRA faixa do RI (16.3.1) —
            # errado para 2ª via / certidão e para qualquer ato que não dependa
            # do valor do negócio. Exige a base quando o caminho é a faixa.
            if tabela and not servico and not base:
                flash(
                    "Informe o valor do negócio para acrescentar pela faixa. "
                    "Sem valor, o sistema cairia na primeira faixa do RI "
                    "(errada para certidão / 2ª via).",
                    "danger",
                )
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # A QUANTIDADE VAI PARA `cx_protocolo_atos.quantidade` (`integer`):
            # o número que não cabe nela derrubava o INSERT (LD13).
            quantidade = numero_digitado(request.form.get("quantidade") or "1",
                                         maximo=MAIOR_INTEGER)
            if quantidade is None:
                flash("A quantidade precisa ser um numero inteiro.", "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # O ITEM 16.31: a MESMA garantia estipulada em mais de um imóvel.
            # A base de cada registro é o valor do negócio dividido por eles, e
            # são N registros. Quem informa é quem leu a cédula — o sistema não
            # tem como contar os imóveis de um título que não está aqui dentro.
            try:
                imoveis = int(request.form.get("imoveis") or 1)
            except (TypeError, ValueError):
                flash("O numero de imoveis precisa ser um numero inteiro.", "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            with db.connect() as con:
                # A TABELA É A DO DIA DO PROTOCOLO: o ato protocolizado em 2026
                # não leva o reajuste de 2027 (Resolução-GP 120/2026, art. 1º).
                vigencia = EMOL.vigencia_do_protocolo(con, protocolo_id)
                de_outro_ano = vigencia != EMOL.vigencia_em_vigor(con)
                if codigo_atalho:
                    cod = EMOL.servico_pelo_codigo_tj(con, codigo_atalho, vigencia)
                    if cod is None:
                        flash(
                            f"Não encontrei o item {codigo_atalho} na tabela "
                            "vigente.",
                            "danger",
                        )
                        return redirect(url_for(
                            "caixa_protocolo", protocolo_id=protocolo_id))
                    servico, tabela = str(cod), ""
                item = EMOL.calcular_item(
                    con, servico=numero_digitado(servico),
                    tabela=numero_digitado(tabela),
                    base=base, quantidade=quantidade, imoveis=imoveis,
                    vigencia=vigencia)
            if not item:
                flash("Não encontrei esse ato na tabela vigente. "
                      "Confira o código ou o valor do negócio.", "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # Item revogado nao entra no protocolo: entraria com 0,00 e sem
            # cobrar o ato que o cliente pediu (caso do 16.30 x 16.39).
            if item.get("origem_valor") == "TABELA":
                aviso = EMOL.aviso_do_revogado(item.get("codigo_tj"),
                                               item.get("descricao"))
                if aviso:
                    flash(f"O item {str(item.get('codigo_tj') or '').strip()} "
                          f"está {aviso} e não foi acrescentado.", "danger")
                    return redirect(url_for("caixa_protocolo",
                                            protocolo_id=protocolo_id))
            # Pela busca o 16.22.4.1 entra sem base e o cadastro diz R$ 0,00.
            # O preço certo pede o valor do imóvel, que só a caixa «Tabela» tem.
            if (item.get("origem_valor") == "TABELA"
                    and str(item.get("codigo_tj") or "").strip()
                    in EMOL.SERVICOS_TJ_BASE_METADE_NA_16_9):
                flash(
                    f"O item {str(item.get('codigo_tj') or '').strip()} depende "
                    "do valor do imóvel: escolha-o na caixa «Tabela» e informe "
                    "o valor.",
                    "danger",
                )
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # O 16.36 (USUCAPIÃO, T073 de 14/12/2026): o mesmo zero do cadastro.
            # Pela busca ele entrava a R$ 0,00 e o selo saía pago por um item
            # de nada. O preço é 50% do valor da faixa 16.3 do valor do imóvel
            # (`EMOL.metade_da_faixa`), e só a caixa «Tabela» pede o valor.
            if (item.get("origem_valor") == "TABELA"
                    and str(item.get("codigo_tj") or "").strip()
                    in EMOL.SERVICOS_TJ_METADE_DO_VALOR_NA_16_3):
                flash(
                    f"O item {str(item.get('codigo_tj') or '').strip()} "
                    "(usucapião) não entra a R$ 0,00: ele custa 50% do valor do "
                    "registro (tabela 16.3) pelo valor do imóvel. Escolha-o na "
                    "caixa «Tabela» e informe o valor do imóvel. Nada foi "
                    "acrescentado.",
                    "danger",
                )
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # No 16.31 a quantidade é multiplicada pelos imóveis: cada um cabe,
            # e o produto pode não caber na coluna (LD13).
            if int(item["quantidade"]) > MAIOR_INTEGER:
                flash("A quantidade vezes o número de imóveis passa do que o "
                      "protocolo guarda. Confira os dois campos.", "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            # «N LINHAS DE 1, UMA PARA CADA ATO» (T023, 27/11/2026). As regras
            # de cima valem antes da divisão; com «uma linha com N», que é o
            # padrão, nada abaixo muda. A divisão grava N linhas do item de
            # quantidade 1 — e só quando a soma delas é a da linha com N,
            # fundo a fundo, e nenhuma regra do item a contraria
            # (`CXP.por_que_nao_dividir`). Recusada, nada se grava.
            if request.form.get("separar") == "linhas" and quantidade > 1:
                with db.connect() as con:
                    de_um = EMOL.calcular_item(
                        con, servico=numero_digitado(servico),
                        tabela=numero_digitado(tabela),
                        base=base, quantidade=1, imoveis=imoveis,
                        vigencia=vigencia)
                motivo = (CXP.por_que_nao_dividir(de_um, item, quantidade)
                          if de_um else "o item de uma unidade não foi achado")
                if motivo:
                    flash(f"Não dividi o item {str(item.get('codigo_tj') or '').strip()} "
                          f"em {quantidade} linhas: {motivo}. Lance uma linha com "
                          f"{quantidade}. Nada foi acrescentado.", "danger")
                    return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
                with db.transaction() as con:
                    bd = banco(con)
                    ids_da_divisao = []
                    for _ in range(quantidade):
                        ids_da_divisao.append(int(bd.escrever(
                            """INSERT INTO cx_protocolo_atos
                               (protocolo_id, descricao, codigo_ato, quantidade,
                                valor_total, emolumentos, ferc, fadep, femp, ferrfis,
                                servico_codigo, base_calculo, origem_valor)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                               RETURNING id""",
                            (protocolo_id, de_um["descricao"], de_um["codigo_tj"],
                             de_um["quantidade"], de_um["total"], de_um["emolumentos"],
                             de_um["ferc"], de_um["fadep"], de_um["femp"],
                             de_um["ferrfis"], de_um["servico_codigo"],
                             de_um["base_calculo"], de_um["origem_valor"]))[0]["id"]))
                    # A ORIGEM: as N linhas guardam o id da primeira, e a tela de
                    # lavrar pré-marca uma só (`CXP.pre_marcar_uma_de_cada_divisao`).
                    if bd.tem_coluna("cx_protocolo_atos", CXP.COLUNA_DA_DIVISAO):
                        lugares = ",".join(["%s"] * len(ids_da_divisao))
                        bd.escrever(
                            f"""UPDATE cx_protocolo_atos
                                   SET {CXP.COLUNA_DA_DIVISAO} = %s
                                 WHERE id IN ({lugares})""",
                            [ids_da_divisao[0]] + ids_da_divisao)
                    _atualizar_total(bd, protocolo_id)
                audit("PROTOCOLO_ITEM_ACRESCENTADO", "PROTOCOLO", protocolo_id,
                      {"codigo_tj": item["codigo_tj"], "total": item["total"],
                       "imoveis": item.get("imoveis"),
                       "base_do_negocio": item.get("base_do_negocio"),
                       "separado_em": quantidade, "total_de_cada": de_um["total"]})
                flash(f"Item {item['codigo_tj']} acrescentado em {quantidade} linhas "
                      f"de 1, uma para cada ato — R$ {de_um['total']} cada, "
                      f"R$ {item['total']} ao todo.", "success")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            with db.transaction() as con:
                bd = banco(con)
                bd.escrever(
                    """INSERT INTO cx_protocolo_atos
                       (protocolo_id, descricao, codigo_ato, quantidade,
                        valor_total, emolumentos, ferc, fadep, femp, ferrfis,
                        servico_codigo, base_calculo, origem_valor)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (protocolo_id, item["descricao"], item["codigo_tj"],
                     item["quantidade"], item["total"], item["emolumentos"],
                     item["ferc"], item["fadep"], item["femp"], item["ferrfis"],
                     item["servico_codigo"], item["base_calculo"],
                     item["origem_valor"]))
                _atualizar_total(bd, protocolo_id)
            audit("PROTOCOLO_ITEM_ACRESCENTADO", "PROTOCOLO", protocolo_id,
                  {"codigo_tj": item["codigo_tj"], "total": item["total"],
                   "imoveis": item.get("imoveis"),
                   "base_do_negocio": item.get("base_do_negocio")})
            aviso = (" O valor ficou acima do teto da tabela: confira, porque daí "
                     "em diante o cálculo costuma ter regra própria."
                     if item.get("acima_do_teto") else "")
            if de_outro_ano:
                aviso += (" O preço é o da tabela do ano em que este protocolo foi "
                          "aberto; serviço novo se pede em protocolo novo.")
            # A DIVISÃO APARECE NA FRASE, e não só na coluna da tabela: quem
            # acabou de digitar «3 imóveis» precisa ver que a base que valeu foi
            # um terço, para conferir antes de fechar o orçamento.
            if item.get("imoveis", 1) > 1:
                aviso += (f" A base de cada registro é R$ {item['base_calculo']}"
                          f" — o negócio de R$ {item['base_do_negocio']}"
                          f" dividido por {item['imoveis']} imóveis (item 16.31).")
                if item.get("sobra_centavos"):
                    aviso += (f" A divisão deixou {item['sobra_centavos']} centavo(s)"
                              " de sobra, que não entraram em registro nenhum.")
            flash(f"Item {item['codigo_tj']} acrescentado — R$ {item['total']}.{aviso}",
                  "warning" if item.get("acima_do_teto") else "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        def pagamento_anterior(forma: str, hoje: str) -> dict | None:
            """O «pagamento feito em data anterior» do formulário, conferido — ou None, quando a
            opção não foi marcada (pedido do oficial, 03/11/2026). A data de ano anterior pede a
            aprovação de outra pessoa, como o estorno de caixa fechado."""
            if not request.form.get("pago_antes"):
                return None
            data = str(request.form.get("data_pagamento") or "").strip()[:10]
            aprovado = None
            if data[:4].isdigit() and int(data[:4]) < int(hoje[:4]):
                aprovado, recusa = aprovacao_de_outra_pessoa(
                    db, usuario_id=usuario_id(), aprovador=request.form.get("aprovador"),
                    senha=request.form.get("senha_aprovador"), quem_pede="quem está quitando")
                if recusa:
                    raise CaixaError(f"Pagamento de ano anterior: {recusa}")
            return conferir_pagamento_anterior(
                data_pagamento=data, hoje=hoje, forma=forma,
                comprovante=request.form.get("comprovante"),
                justificativa=request.form.get("justificativa"), aprovado_por=aprovado)

        def auditoria_do_pagamento(anterior: dict | None, hoje: str) -> dict:
            """As duas datas, e o comprovante, para o rastro do item quitado."""
            if not anterior:
                return {}
            return {"data_pagamento": anterior["data_pagamento"], "registrado_em": hoje,
                    "comprovante": anterior["comprovante_pagamento"],
                    "justificativa": anterior["justificativa_pagamento"],
                    "aprovado_por": anterior["pagamento_aprovado_por"]}

        if acao == "quitar":
            # QUITAR PASSOU A LANÇAR NO CAIXA — decisão do oficial em
            # 27/08/2026: «juntemos protocolo geral com o caixa».
            #
            # Antes, quitar só marcava uma bandeira, e o dinheiro entrava por
            # outro caminho — o botão «cobrar» da ficha do ato. Dois trilhos
            # para o mesmo dinheiro é como eles divergem: o protocolo dizia que
            # o cliente pagou e o caixa não tinha o lançamento.
            #
            # SEM FORMA NÃO SE QUITA — 30/10/2026. O botão de um item não
            # mandava forma nenhuma: medido na produção, os 12 lançamentos
            # quitados por ele estão sem forma, e os 5 do protocolo 21572 são
            # desses. A tela agora a pergunta, e a rota recusa o vazio.
            item_id = numero_digitado(request.form.get("item_id"))
            aberto = caixa_aberto(usuario_nome())
            agora = db.now()
            forma = str(request.form.get("forma_pagamento") or "").strip()
            try:
                if item_id is None:
                    raise CaixaError("Escolha o item do protocolo a quitar.")
                if aberto and not forma:
                    raise CaixaError(SEM_FORMA_DE_PAGAMENTO)
                anterior = pagamento_anterior(forma, agora[:10])
                ciencia = _ciencia_do_por_fora(forma)
                with db.transaction() as con:
                    r = cobrar_item_do_protocolo(
                        con, item_id,
                        caixa_id=int(aberto["id"]) if aberto else 0,
                        agora=agora, hoje=agora[:10], hora=agora[11:16],
                        forma_pagamento=forma,
                        usuario=usuario_nome(), pagamento_anterior=anterior)
                    _atualizar_situacao(con, protocolo_id)
            except CaixaError as erro:
                flash(str(erro), "danger")
                return redirect(url_for("caixa_protocolo",
                                        protocolo_id=protocolo_id))
            audit("PROTOCOLO_ITEM_QUITADO", "PROTOCOLO", protocolo_id,
                  {"item": item_id, "lancamento": r["lancamento_id"],
                   "forma": forma, "valor": r["valor"],
                   **auditoria_do_pagamento(anterior, agora[:10])})
            if ciencia:
                audit("AFIRMACAO_EXPRESSA", "PROTOCOLO", protocolo_id, {
                    "regra": "PAGAMENTO_POR_FORA", "forma": forma,
                    "afirmacao": ciencia["afirmacao"],
                    "ciencia": ciencia["ciencia"],
                    "instituicao": ciencia["instituicao"]})
            flash(f"Item quitado e lançado no caixa: R$ {r['valor']}."
                  + (f" Pago em {fmt_date(anterior['data_pagamento'])}, registrado hoje."
                     if anterior else "")
                  + (f" Baixa ligada à cobrança {r['cobranca']}: informada, aguardando a "
                     f"compensação do banco." if r.get("cobranca") else ""), "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        if acao == "quitar_todos":
            # RELATO #52 do oficial: «caixa, permitir que um botao quite todos os
            # itens — permitir quitar tudo com um botao so».
            #
            # MEDIDO antes de construir: nesta casa ha protocolo em `A_PAGAR`
            # com 37 itens, e cada um deles e' um clique mais uma ida e volta de
            # pagina. Quem atende cinco pedidos de uma vez no mesmo balcao
            # pagava esse preco cinco vezes.
            #
            # O QUE ESTE BOTAO NAO E': nao e' um INSERT em lote. Cada item passa
            # por `cobrar_item_do_protocolo`, que e' a MESMA funcao do botao de
            # um item — e' ela que monta o lancamento com os quatro fundos
            # separados, que recusa cobrar duas vezes e que exige o caixa
            # aberto. **Um caminho so para o dinheiro**: se este botao montasse
            # os lancamentos por conta propria, os dois divergiriam no primeiro
            # conserto, e a conferencia de fundos deixaria de fechar sem
            # ninguem saber qual dos dois estava certo.
            #
            # **CADA ITEM NA SUA PROPRIA TRANSACAO**, como o lote do protesto:
            # um que falhe nao desfaz os outros, e a resposta diz quais ficaram.
            # Quitar em lote que volta atras inteira faria o balcao nao saber o
            # que foi cobrado — e o cliente ja foi embora com o papel na mao.
            #
            # A FORMA DE PAGAMENTO DO LOTE VALE PARA TODOS OS ITENS: o pagamento
            # e' um so. Em branco, o lote recusa (30/10/2026): nao se adivinha
            # como o cliente pagou, e lancamento sem forma nao fecha a conferencia.
            forma = str(request.form.get("forma_pagamento") or "").strip()
            pendentes_id = [int(r["id"]) for r in q(
                """SELECT id FROM cx_protocolo_atos
                   WHERE protocolo_id=%s AND quitado=0 ORDER BY id""",
                (protocolo_id,))]
            aberto = caixa_aberto(usuario_nome())
            if not pendentes_id:
                # Rodar de novo nao cobra de novo, e a frase diz isso em vez de
                # repetir 37 recusas iguais: quem clica duas vezes por duvida
                # precisa saber que nada foi cobrado a mais.
                flash("Não há item a quitar neste protocolo — os que existem já "
                      "foram quitados.", "warning")
            elif not aberto:
                # A RECUSA VEM ANTES DE TENTAR. O mesmo erro repetido N vezes nao
                # ensina nada a mais: enche a tela de avisos iguais e esconde a
                # unica coisa que resolve — abrir o caixa.
                flash("Você não tem caixa aberto, e sem caixa o lançamento não "
                      "aparece na conferência do dia. Abra o caixa em "
                      "Administrativo → Caixa.", "danger")
            elif not forma:
                flash(SEM_FORMA_DE_PAGAMENTO, "danger")
            else:
                agora = db.now()
                try:
                    anterior = pagamento_anterior(forma, agora[:10])
                except CaixaError as erro:
                    flash(str(erro), "danger")
                    return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
                try:
                    ciencia_lote = _ciencia_do_por_fora(forma)
                except CaixaError as erro:
                    flash(str(erro), "danger")
                    return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
                quitados, soma_quitada, recusados = 0, 0, []
                ligada = None
                for item_id in pendentes_id:
                    try:
                        with db.transaction() as con:
                            r = cobrar_item_do_protocolo(
                                con, item_id,
                                caixa_id=int(aberto["id"]),
                                agora=agora, hoje=agora[:10], hora=agora[11:16],
                                forma_pagamento=forma, usuario=usuario_nome(),
                                pagamento_anterior=anterior)
                            _atualizar_situacao(con, protocolo_id)
                    except CaixaError as erro:
                        recusados.append((item_id, str(erro)))
                        continue
                    except sqlite3.IntegrityError:
                        # O ITEM JÁ TEM LANÇAMENTO PELA CHAVE DE ORIGEM, e a
                        # marca `lancamento_id` ficou para trás — é o estado que
                        # a carga repetida do E-Ofício deixa. A frase é a do
                        # domínio, e não o texto cru do SQLite: «UNIQUE
                        # constraint failed» na cara de quem atende não diz o
                        # que fazer, e num lote ela interromperia os itens
                        # seguintes por causa de um.
                        recusados.append((item_id,
                                          "Este item já entrou no caixa — "
                                          "confira o lançamento dele antes de "
                                          "quitar de novo."))
                        continue
                    # A AUDITORIA DO LOTE E' A DO ITEM, com a marca de que veio
                    # num lote: quem for ler o rastro depois precisa achar cada
                    # item quitado pelo mesmo caminho de sempre, e saber por que
                    # ele entrou sem um clique proprio.
                    audit("PROTOCOLO_ITEM_QUITADO", "PROTOCOLO", protocolo_id,
                          {"item": item_id, "lancamento": r["lancamento_id"],
                           "forma": forma, "valor": r["valor"],
                           "em_lote": True, **auditoria_do_pagamento(anterior, agora[:10])})
                    quitados += 1
                    soma_quitada += centavos(r["valor"])
                    ligada = r.get("cobranca") or ligada
                if quitados and ciencia_lote:
                    audit("AFIRMACAO_EXPRESSA", "PROTOCOLO", protocolo_id, {
                        "regra": "PAGAMENTO_POR_FORA", "forma": forma,
                        "afirmacao": ciencia_lote["afirmacao"],
                        "ciencia": ciencia_lote["ciencia"],
                        "instituicao": ciencia_lote["instituicao"],
                        "em_lote": True, "itens": quitados})
                if quitados:
                    flash(f"{quitados} "
                          f"{'item quitado' if quitados == 1 else 'itens quitados'}"
                          f" e lançado{'s' if quitados > 1 else ''} no caixa — "
                          f"R$ {reais(soma_quitada)}."
                          + (f" Baixa ligada à cobrança {ligada}: informada, aguardando a "
                             f"compensação do banco." if ligada else ""), "success")
                # O QUE NAO ENTROU APARECE COM O MOTIVO, e nao como uma lista de
                # numeros soltos: e' o motivo que diz o que fazer.
                for item_id, motivo in recusados[:5]:
                    flash(f"Item {item_id} não foi quitado: {motivo}", "danger")
                if len(recusados) > 5:
                    flash(f"Mais {len(recusados) - 5} itens não foram quitados, "
                          f"pelo mesmo motivo — confira a lista antes de tentar "
                          f"de novo.", "danger")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        if acao == "estornar_parte":
            # O ESTORNO DE UMA DAS FORMAS (F005). O item pago por dois depósitos
            # — o dinheiro do balcão e a Parcela, por exemplo — não se reabre
            # pelo «reabrir»: o valor ficaria gasto no depósito. Aqui a parte
            # de UM depósito volta ao saldo dele, com o rastro, e o item fica
            # a pagar; a outra parte continua paga. A devolução ao cliente, se
            # houver, é a do depósito (Caixa → Depósito prévio → devolver).
            if usuario_papel() not in ("ADMIN", "MANAGER"):
                flash("Estornar a parte de um depósito é do oficial ou do gerente.",
                      "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            item_id = numero_digitado(request.form.get("item_id"))
            deposito_id = numero_digitado(request.form.get("deposito_id"))
            motivo = (request.form.get("motivo") or "").strip()
            if item_id is None or deposito_id is None:
                flash("Escolha o item e o depósito da parte a estornar.", "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            try:
                with db.transaction() as con:
                    dono = banco(con).valor(
                        "SELECT protocolo_id FROM cx_protocolo_atos WHERE id=%s",
                        (item_id,))
                    if dono is None or int(dono) != int(protocolo_id):
                        raise ValueError("Este item não é deste protocolo.")
                    feito = DEP.estornar_parte(con, item_id, deposito_id,
                                               agora=db.now(), quem=usuario_nome(),
                                               motivo=motivo)
            except ValueError as erro:
                flash(str(erro), "danger")
                return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
            audit("DEPOSITO_PREVIO_PARTE_ESTORNADA", "PROTOCOLO", protocolo_id,
                  {"item": item_id, "deposito": deposito_id, "motivo": motivo,
                   "valor": reais(feito["valor_centavos"])})
            flash(f"R$ {reais(feito['valor_centavos'])} voltaram ao depósito. O item "
                  f"está a pagar: falta R$ {reais(feito['falta_centavos'])}.", "warning")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        if acao == "desquitar":
            # DESQUITAR NAO APAGA O LANCAMENTO. Dinheiro que entrou no caixa
            # sai por ESTORNO, que deixa rastro — apagar a linha faria a
            # conferência do dia fechar sem que ninguém soubesse por quê. Aqui
            # se desfaz só a marca; o estorno é na tela do caixa.
            item_id = numero_digitado(request.form.get("item_id"))
            with db.transaction() as con:
                bd = banco(con)
                # A CONFERÊNCIA SE FAZ COM A LINHA PRESA (LD06): lida fora da
                # transação, o «usar» do depósito ou a quitação em dinheiro do
                # outro balcão cabiam entre a leitura e a gravação, e o item
                # pago se reabria — o cliente pagaria de novo.
                bd._escrita()
                ja = bd.um("""SELECT lancamento_id, quitado_por FROM cx_protocolo_atos
                               WHERE id=%s FOR UPDATE""", (item_id,))
                if ja and ja["lancamento_id"]:
                    flash("Este item já entrou no caixa. Para desfazer, estorne o "
                          f"lançamento {ja['lancamento_id']} na tela do caixa — "
                          "dinheiro que entrou sai por estorno, e não apagando.",
                          "danger")
                    return redirect(url_for("caixa_protocolo",
                                            protocolo_id=protocolo_id))
                # O ITEM PAGO PELO DEPÓSITO PRÉVIO NÃO SE REABRE AQUI (LD06):
                # reabrir só a marca deixaria o dinheiro gasto no depósito e o
                # item a pagar — e o cliente pagaria duas vezes o mesmo serviço.
                if ja and str(ja["quitado_por"] or "").startswith("DEPÓSITO PRÉVIO"):
                    qual = ja["quitado_por"][len("DEPÓSITO PRÉVIO"):].strip()
                    flash(f"Este item foi pago com o depósito prévio {qual}. "
                          "Reabrir a quitação deixaria o valor gasto no depósito e "
                          "o item a pagar de novo; se o uso do depósito foi engano, "
                          "leve ao oficial — a correção é no depósito, com o rastro.",
                          "danger")
                    return redirect(url_for("caixa_protocolo",
                                            protocolo_id=protocolo_id))
                bd.escrever(
                    """UPDATE cx_protocolo_atos SET quitado=0, quitado_em=NULL,
                       quitado_por=NULL WHERE id=%s AND protocolo_id=%s""",
                    (item_id, protocolo_id))
                _atualizar_situacao(bd, protocolo_id)
            audit("PROTOCOLO_ITEM_DESQUITADO", "PROTOCOLO", protocolo_id,
                  {"item": item_id})
            flash("Item marcado como não quitado.", "warning")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        if acao == "remover":
            item_id = numero_digitado(request.form.get("item_id"))
            with db.transaction() as con:
                bd = banco(con)
                # O ITEM COM PARTE PAGA PELO DEPÓSITO (F005) NÃO SE REMOVE: o
                # uso do depósito apontaria para um item que não existe, e o
                # dinheiro do cliente sumiria da conta do protocolo.
                ja_pago = 0
                if item_id is not None:
                    bd._escrita()
                    bd.um("SELECT id FROM cx_protocolo_atos WHERE id=%s FOR UPDATE",
                          (item_id,))
                    ja_pago = DEP.pago_do_item(bd, item_id)
                if ja_pago > 0:
                    flash(f"Este item já tem R$ {reais(ja_pago)} pagos pelo depósito "
                          f"prévio e não se remove. Se o pagamento foi engano, leve ao "
                          f"oficial — a correção é no depósito, com o rastro.", "danger")
                    return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
                bd.escrever("""DELETE FROM cx_protocolo_atos
                               WHERE id=%s AND protocolo_id=%s AND quitado=0""",
                            (item_id, protocolo_id))
                _atualizar_total(bd, protocolo_id)
            audit("PROTOCOLO_ITEM_REMOVIDO", "PROTOCOLO", protocolo_id, {"item": item_id})
            flash("Item removido. Item já quitado não se remove.", "success")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

        return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))

    def _atualizar_total(con, protocolo_id):
        """Recalcula o total do protocolo a partir dos itens."""
        bd = banco(con)
        itens = bd.ler("SELECT * FROM cx_protocolo_atos WHERE protocolo_id=%s ORDER BY id",
                       (protocolo_id,))
        soma = EMOL.somar_itens(itens)
        bd.escrever("UPDATE cx_protocolos SET valor_total=%s WHERE id=%s",
                    (soma["total"], protocolo_id))
        _atualizar_situacao(bd, protocolo_id)

    def _atualizar_situacao(con, protocolo_id):
        """A situação vem dos itens: todos quitados, protocolo pago.

        É a mesma regra da carga do E-Ofício — a situação se deduz do que
        aconteceu, não de um campo que alguém marca à mão e esquece.
        """
        bd = banco(con)
        linha = bd.um(
            """SELECT COUNT(*) AS total, COALESCE(SUM(quitado),0)::bigint AS quitados
               FROM cx_protocolo_atos WHERE protocolo_id=%s""",
            (protocolo_id,))
        atual = bd.um("SELECT situacao, tipo FROM cx_protocolos WHERE id=%s",
                      (protocolo_id,))
        if atual and atual["situacao"] in ("CANCELADO", "ENTREGUE"):
            return
        if not linha["total"]:
            nova = "ABERTO"
        elif linha["quitados"] >= linha["total"]:
            nova = "PAGO"
        else:
            nova = "A_PAGAR"
        bd.escrever("UPDATE cx_protocolos SET situacao=%s, finalizado=%s WHERE id=%s",
                    (nova, 1 if nova == "PAGO" else 0, protocolo_id))

    @app.route("/caixa/protocolos/<int:protocolo_id>/orcamento")
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    def caixa_orcamento(protocolo_id):
        """Gera o orçamento em .odt, com os itens e a composição dos fundos."""
        p = q1("SELECT * FROM cx_protocolos WHERE id=%s", (protocolo_id,))
        if not p:
            abort(404)
        itens = [dict(r) for r in
                 q("SELECT * FROM cx_protocolo_atos WHERE protocolo_id=%s ORDER BY id",
                   (protocolo_id,))]
        if not itens:
            flash("O protocolo não tem itens para orçar.", "warning")
            return redirect(url_for("caixa_protocolo", protocolo_id=protocolo_id))
        soma = EMOL.somar_itens(itens)
        s = db.get_settings()
        with db.connect() as con:
            vig = EMOL.vigencia_do_protocolo(con, protocolo_id)

        from jinja2.sandbox import SandboxedEnvironment
        env = SandboxedEnvironment(autoescape=False)
        with db.connect() as _c:
            _modelo = MODELOS.corpo_de(_c, "CAIXA_ORCAMENTO")
            # o aviso de «mero cálculo» é peça do orçamento desde o LF06F
            _aviso = MODELOS.texto_do_papel(_c, PECA_DO_AVISO_ORCAMENTO)
        html = env.from_string(_modelo).render(
            p=dict(p), itens=itens, soma=soma,
            extenso=por_extenso(soma["total_centavos"]),
            orcamento=(p["tipo"] == "ORCAMENTO"), aviso=_aviso,
            vigencia=vig or "—",
            sv=bloco_serventia(),
            documento=mascarar_documento(p["interessado_documento"]),
            telefone=mascarar_telefone(p["telefone"]),
            email=mascarar_email(p["email"]),
            data=fmt_date(date.today().isoformat()),
            emitido_por=usuario_nome(), funcao=usuario_funcao())
        arquivo = gerar_odt(html_para_odf(html),
                            titulo=f"Orçamento {p['numero']}")
        audit("ORCAMENTO_EMITIDO", "PROTOCOLO", protocolo_id,
              {"numero": p["numero"], "total": soma["total"]})
        return Response(arquivo, mimetype="application/vnd.oasis.opendocument.text",
                        headers={"Content-Disposition":
                                 f'attachment; filename="orcamento-{p["numero"]}.odt"'})

    # ------------------------------------------------------ emolumentos

    @app.route("/caixa/emolumentos", methods=["GET", "POST"])
    @roles_required("ADMIN", "MANAGER", "USER", "AUDITOR")
    # O AUDITOR ve a tela; o que ela GRAVA (POST) exige papel que pratica ato.
    @roles_required("ADMIN", "MANAGER", "USER", metodos=("POST",))
    def caixa_emolumentos():
        """Consulta da tabela do TJMA, importada do E-Ofício."""
        with db.connect() as con:
            acao = request.form.get("acao") if request.method == "POST" else None
            if acao in ("receber_exercicio", "carregar_exercicio", "versao_do_selo"):
                # Tabela de preço e versão do selo valem para a casa inteira.
                if usuario_papel() != "ADMIN":
                    abort(403)
                if acao == "versao_do_selo":
                    valor = "1" if request.form.get("pelo_protocolo") == "1" else "0"
                    db.set_settings({EXERC.VERSAO_PELO_PROTOCOLO: valor})
                    audit("SELO_VERSAO_DA_TABELA", "EMOLUMENTO", None,
                          {"pelo_protocolo": valor})
                    flash("Versão da tabela no selo: "
                          + ("a do ano do protocolo." if valor == "1"
                             else "a do dia do selo."), "success")
                    return redirect(url_for("caixa_emolumentos"))
                if acao == "receber_exercicio":
                    enviado = request.files.get("pdf")
                    pdf = enviado.read(EXERC.ANEXO.LIMITE_BYTES + 1) if enviado else b""
                    try:
                        with db.transaction() as tcon:
                            rel = EXERC.receber(
                                tcon, pdf, agora=db.now(), por=usuario_nome(),
                                arquivo=enviado.filename if enviado else "",
                                informado={c: request.form.get(c)
                                           for c in EXERC.ANEXO.ROTULOS})
                    except EXERC.ExercicioError as erro:
                        flash(str(erro), "danger")
                        return redirect(url_for("caixa_emolumentos"))
                    audit("EMOLUMENTOS_TABELA_RECEBIDA", "EMOLUMENTO", None, rel)
                    flash(f"{rel['descricao']}: PDF lido. Nenhum preço mudou ainda — confira "
                          "abaixo e carregue.", "success")
                    return redirect(url_for("caixa_emolumentos"))
                try:
                    with db.transaction() as tcon:
                        rel = EXERC.carregar(
                            tcon, agora=db.now(), por=usuario_nome(),
                            aceitar=request.form.get("aceitar") == "1",
                            sha256=request.form.get("sha256") or "")
                except EXERC.ExercicioError as erro:
                    flash(str(erro), "danger")
                    return redirect(url_for("caixa_emolumentos"))
                audit("EMOLUMENTOS_EXERCICIO_CARREGADO", "EMOLUMENTO", None, rel)
                flash(rel["frase"], "success")
                return redirect(url_for("caixa_emolumentos"))
            if acao == "importar":
                # A pasta e a do arquivo achado, nao a pasta de trabalho.
                achados = procurar_arquivos("dom_servico.jsonl")
                caixa_dir = achados[0].parent if achados else None
                faixas = procurar_arquivos("dom_tabelas.jsonl")
                ri_dir = faixas[0].parent if faixas else None
                if not caixa_dir:
                    flash("Não encontrei a pasta EXPORT_CAIXA_EOFICIO. "
                          "Rode o EXPORTAR_CAIXA.cmd.", "danger")
                    return redirect(url_for("caixa_emolumentos"))
                try:
                    with db.transaction() as tcon:
                        rel = EMOL.importar(tcon, caixa_dir, ri_dir)
                except ValueError as erro:
                    flash(str(erro), "danger")
                    return redirect(url_for("caixa_emolumentos"))
                audit("EMOLUMENTOS_IMPORTADOS", "EMOLUMENTO", None, rel)
                conf = rel.get("conferencia", {})
                flash(f"Tabela importada: {rel['servicos']} atos, {rel['valores']} "
                      f"valores e {rel['faixas']} faixas. Vigência atual: "
                      f"{rel['vigente']}. Conferência dos fundos: "
                      f"{conf.get('divergentes', 0)} divergência(s) em "
                      f"{conf.get('conferidos', 0)}.", "success")
                return redirect(url_for("caixa_emolumentos"))

            vigencias = [dict(r) for r in
                         banco(con).ler("SELECT * FROM cx_vigencias ORDER BY codigo DESC")]
            vigente = EMOL.vigencia_em_vigor(con) if vigencias else None
            exercicio = EXERC.situacao(con) if vigencias else None
            busca = (request.args.get("busca") or "").strip()
            resultados = EMOL.buscar(con, busca) if busca else []
            valor = (request.args.get("valor") or "").strip()
            tabela = numero_digitado(request.args.get("tabela"))
            if tabela is None:      # vazio ou que não é número: a tabela do RI
                tabela = EMOL.TABELA_RI
            faixa = EMOL.faixa_por_valor(con, valor, tabela) if valor else None

        return render_template("caixa_emolumentos.html", vigencias=vigencias,
                               vigente=vigente, exercicio=exercicio, TABELA_NOVA_MB=EXERC.ANEXO.LIMITE_BYTES // 1024 // 1024,
                               selo_do_protocolo=db.get_setting(
                                   EXERC.VERSAO_PELO_PROTOCOLO, "1") != "0",
                               busca=busca, resultados=resultados,
                               valor=valor, tabela=tabela, faixa=faixa,
                               TABELAS=EMOL.TABELAS_FAIXA,
                               PERCENTUAIS=EMOL.PERCENTUAIS)

    # --------------------------------------------------------- importar

    @app.route("/caixa/importar", methods=["GET", "POST"])
    @roles_required("ADMIN")
    def caixa_importar():
        # O marcador e um arquivo que so a exportacao do caixa produz.
        achados = procurar_arquivos("protocolo_geral.jsonl")
        pasta = achados[0].parent if achados else None

        if request.method == "POST" and pasta:
            # Copia de seguranca antes de mexer, como na carga do RI.
            # Fora da pasta do banco — ordem do oficial em 11/10/2026.
            import pasta_das_copias
            marca = datetime.now().strftime("%Y-%m-%d_%H%M%S")
            copia = pasta_das_copias.destino_da_copia(Path(f"antes_carga_caixa_{marca}.sqlite3"), Path(db.db_path))
            with db.connect() as origem_con:
                alvo = sqlite3.connect(copia)
                origem_con.backup(alvo)
                alvo.close()
            try:
                with db.transaction() as con:
                    rel = importar_caixa(con, pasta, None)
            except Exception as erro:
                flash(SEGWEB.recado_de_erro(
                    erro, "caixa_importar", "A importação falhou e nada foi "
                    "gravado; o detalhe ficou no registro do servidor.")
                      + f" Cópia de segurança em {copia.name}.", "danger")
                return redirect(url_for("caixa_importar"))
            audit("CAIXA_IMPORTADO", "CAIXA", None, rel)
            ja = (rel.get("protocolos_ja_existentes", 0)
                  + rel.get("custas_ja_existentes", 0)
                  + rel.get("lancamentos_ja_existentes", 0))
            flash(f"Entraram agora: {rel['protocolos']} protocolo(s), "
                  f"{rel['custas']} custa(s) e {rel['lancamentos']} movimento(s) de caixa. "
                  + (f"{ja} registro(s) já estavam no sistema e foram ignorados. "
                     if ja else "")
                  + f"{rel['quarentena']} em quarentena. "
                  f"Cópia de segurança: {copia.name}.", "success")
            return redirect(url_for("caixa_protocolos"))

        ja = q1("SELECT COUNT(*) AS n FROM cx_protocolos")["n"]
        return render_template("caixa_importar.html", pasta=str(pasta) if pasta else None,
                               ja_importado=ja)


def __getattr__(nome: str):
    """Os nomes antigos do texto de fábrica, lidos da base dos padrões.

    O TEXTO SAIU DESTE MÓDULO NO LF06A (19/10/2026) e mora em `modelos_padrao/`.
    Quem ainda importa o nome antigo recebe o padrão da base — o MESMO que o
    papel imprime, e não uma cópia que ficou para trás. Nome que não é de papel
    continua sendo `AttributeError`.
    """
    if nome.startswith("__"):
        raise AttributeError(nome)
    import modelos_da_casa as _MODELOS
    return _MODELOS.constante_antiga(__name__, nome)
