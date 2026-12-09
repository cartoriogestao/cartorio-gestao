"""As ferramentas do escrevente do WhatsApp: o que a IA consulta e deixa pronto no sistema.

Pedido do oficial em 14/11/2026: o WhatsApp «abre tarefas e encaminha ao
escrevente responsável», «recebe documentos e dá protocolo (criando tarefa)
quando o cliente expressamente requerer» e «prepara encaminhamentos no sistema,
deixando para o escrevente revisar e finalizar».

SÃO QUATRO, E NENHUMA LAVRA
    `abrir_pedido`     grava ou completa o pedido (`wa_pedido`) e a tarefa do
                       escrevente do setor; com `protocolo`, devolve o número do
                       protocolo de atendimento. Não abre protocolo do Caixa,
                       não prenota, não cobra e não sela.
    `consultar_valor`  a estimativa pela tabela de emolumentos da casa, só para
                       o item da lista que o oficial aprovou. O número sai do
                       cálculo de custas, e nunca do modelo.
    `consultar_norma`  os artigos da base normativa da casa, com a citação.
    `pedir_urgencia`   (02/12/2026) aviso URGENTE ao responsável de um protocolo
                       já identificado nesta conversa (`wa_andamento`).

O QUE A FERRAMENTA ALCANÇA É SÓ ESTA CONVERSA
    Nenhuma recebe número de conversa ou de cliente por argumento; o número de
    protocolo de `pedir_urgencia` só vale se estiver em `Contexto.protocolos`:
    o alcance vem do `Contexto`, montado por quem atende. O pior que um texto
    malicioso consegue é abrir pedido nesta conversa — que uma pessoa lê.

NO ENSAIO NADA SE GRAVA
    `abrir_pedido` devolve o que diria, sem escrever. As outras duas só leem.

ESTE MÓDULO NÃO IMPORTA O ATENDENTE
    Quem abre a tarefa é `wa_atendente._tarefa_do_pedido`, que chega aqui pelo
    `Contexto`. Importá-lo fecharia um círculo com `wa_escrevente`.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from bd_nativo import banco

import ajuda_privacidade as PRIV
import wa_fila as FILA
import wa_horario as HORARIO
import wa_oficio as OFICIO
import wa_pedido as PEDIDO
import wa_schema as WA
import wa_valores as VALORES
import wa_vocabulario as VOCAB

LOG = logging.getLogger("cartorio.wa_ferramentas")

POR = "atendente com IA"
TAMANHO_DO_RESUMO = 300
TAMANHO_DO_QUE_FALTA = 300
TETO_DA_NORMA = 10_000
ARTIGOS = 5

ABRIR_PEDIDO = "abrir_pedido"
CONSULTAR_VALOR = "consultar_valor"
CONSULTAR_NORMA = "consultar_norma"
PEDIR_URGENCIA = "pedir_urgencia"


def definicoes() -> list[dict]:
    """As ferramentas como o transporte as recebe. Só calcula, e é ESTÁVEL: elas
    vão no prefixo que o provedor guarda, e mudar um caractere o invalida."""
    servicos = "; ".join(f"{s['id']} = {s['nome']} ({s['quando']})" for s in OFICIO.SERVICOS)
    return [
        {"nome": ABRIR_PEDIDO,
         "descricao": (
             "Deixa o caso encaminhado ao escrevente responsável: grava o pedido e abre a "
             "tarefa dele no sistema. Use quando a pessoa quer o serviço feito, pede para "
             "falar com alguém, traz caso concreto, manda documento para conferir, ou "
             "quando a resposta não está nas suas fontes. Chamar de novo com o mesmo "
             "serviço COMPLETA o pedido que já existe (não duplica): use só quando a pessoa "
             "trouxer fato novo (não para agradecimento ou confirmação). O resumo é para o escrevente, e o cliente não "
             "o vê: escreva o fato (o que ela quer, de quem ou de qual imóvel, o que já "
             "tem em mãos), sem dado pessoal além do que ela mesma escreveu. A resposta "
             "diz o número do pedido, o setor, quem é o responsável e quando o cartório "
             "volta a atender. Serviços: " + servicos + "."),
         "schema": {
             "type": "object",
             "properties": {
                 "servico": {"type": "string", "enum": [s["id"] for s in OFICIO.SERVICOS],
                             "description": "O serviço que a pessoa quer feito. Arquivo para "
                                            "registrar uma escritura é registro_imovel; "
                                            "conferir_arquivo só quando ainda não se sabe "
                                            "para que serve o arquivo."},
                 "resumo": {"type": "string",
                            "description": "O fato para o escrevente, em até três frases."},
                 "falta": {"type": "string",
                           "description": "O que ainda falta a pessoa informar ou trazer, "
                                          "se você souber. Opcional."},
                 "urgente": {"type": "boolean",
                             "description": "Verdadeiro só com prazo que vence hoje ou "
                                            "amanhã, sepultamento, viagem marcada ou "
                                            "risco de protesto."},
                 "protocolo": {"type": "boolean",
                               "description": "Verdadeiro só quando a pessoa pediu "
                                              "expressamente protocolo ou comprovante de "
                                              "que entregou os documentos."},
             },
             "required": ["servico", "resumo"],
         }},
        {"nome": CONSULTAR_VALOR,
         "descricao": (
             "Calcula a estimativa de um ato pela tabela de emolumentos, do jeito que o "
             "cartório cobra aquele ato (todos os itens dele: prenotação, folhas, dois "
             "selos da certidão de ônus etc.). `ato` é a chave da lista ATOS COM "
             "ESTIMATIVA; `item`, o número da LISTA DE VALORES, só quando o ato não está "
             "naquela lista. Ato que pede o valor do negócio precisa de `valor_do_negocio`, "
             "em reais: pergunte ao cliente antes, se ele não disse. `quantidade` são "
             "assinaturas, páginas ou destinatários; `folhas`, as da certidão. Nunca "
             "escreva valor em dinheiro que não tenha saído desta ferramenta nesta "
             "conversa."),
         "schema": {
             "type": "object",
             "properties": {
                 "ato": {"type": "string", "enum": [a.chave for a in VALORES.ATOS]},
                 "item": {"type": "integer"},
                 "valor_do_negocio": {"type": "number"},
                 "quantidade": {"type": "integer", "minimum": 1, "maximum": 50},
                 "folhas": {"type": "integer", "minimum": 1, "maximum": 50},
             },
         }},
        {"nome": PEDIR_URGENCIA,
         "descricao": (
             "Avisa como URGENTE o escrevente responsável por um protocolo do Caixa. Só "
             "para protocolo que o ESTADO mostra como identificado nesta conversa (pelo "
             "telefone cadastrado ou pelo número com a chave do recibo). Use quando a "
             "pessoa pede pressa; pergunte o motivo antes, se ela não disse. Não promete "
             "prazo. Um aviso por protocolo por dia."),
         "schema": {
             "type": "object",
             "properties": {
                 "protocolo": {"type": "string",
                               "description": "O número do protocolo, como está no ESTADO."},
                 "motivo": {"type": "string",
                            "description": "Por que é urgente, nas palavras da pessoa, "
                                           "sem dado pessoal."},
             },
             "required": ["protocolo"],
         }},
        {"nome": CONSULTAR_NORMA,
         "descricao": (
             "Busca os artigos sobre um assunto no Código de Normas do TJMA (CN-MA), no "
             "Código Nacional de Normas do CNJ (CNN) e na Lei 6.015/1973 (LRP); só "
             "quando eles não têm nada, nas outras leis da base (Código Civil, Lei de "
             "Protesto, Lei dos Cartórios…). Use para toda pergunta de regra que o "
             "manual não responde: documentos exigidos, prazo, quem pode pedir, se dá "
             "para fazer no cartório, se vale documento digital, gratuidade. Escreva o "
             "termo com as palavras que a norma usaria («habilitação casamento "
             "documentos», «registro tardio nascimento», «autenticação documento "
             "digital»), e não a frase do cliente. Não achou? Busque de novo com outras "
             "palavras antes de desistir. Para ler um artigo citado, mande norma e "
             "artigo («CN-MA», «259»)."),
         "schema": {
             "type": "object",
             "properties": {
                 "termo": {"type": "string",
                           "description": "O assunto, em poucas palavras, como a norma diz."},
                 "norma": {"type": "string",
                           "description": "Para ler um artigo pelo número: CN-MA, CNN ou "
                                          "LRP (ou outra lei da base)."},
                 "artigo": {"type": "string",
                            "description": "O número do artigo, com «norma»."},
             },
         }},
    ]


@dataclass
class Contexto:
    """O alcance das ferramentas nesta resposta. Quem monta é `wa_escrevente`."""
    db: Any
    conversa: dict
    cfg: dict
    agora: str
    ensaio: bool = False
    # (pedido_id, *, setor, servico, resumo, relato, quando, urgente, arquivos) -> id | None
    abrir_tarefa: Callable | None = None
    relato: str = ""               # o que a pessoa contou, sem dado pessoal
    arquivos: int = 0              # quantos arquivos ela mandou neste atendimento
    rotina: dict = field(default_factory=dict)
    abertos: list[dict] = field(default_factory=list)   # o que ESTA resposta abriu
    protocolos: list[str] = field(default_factory=list)  # identificados nesta conversa
    urgencias: list[str] = field(default_factory=list)  # pedidas nesta resposta
    valores: list[str] = field(default_factory=list)    # as estimativas desta resposta


# ------------------------------------------------------------- o que se lê


def primeiro_nome(nome: Any) -> str:
    return str(nome or "").strip().split(" ")[0][:30]


def responsavel_do_setor(con: Any, setor: str) -> dict:
    """{user_id, nome} de quem responde pelo setor, ou vazio. SÓ LÊ.

    O balcão geral (ATENDIMENTO) não tem linha em `ge_responsaveis`: vale quem a
    tela do atendente diz que responde pelo balcão (15/11/2026), e o mesmo para o
    setor que ficou sem responsável. Sem ninguém, a tarefa nasce sem dono."""
    try:
        linha = banco(con).um(
            """SELECT r.user_id, u.full_name FROM ge_responsaveis r
                 LEFT JOIN users u ON u.id = r.user_id
                WHERE r.setor=%s""", (setor,))
    except Exception:                               # noqa: BLE001
        LOG.exception("o responsável do setor não foi lido")
        return {}
    if linha and linha.get("user_id"):
        return {"user_id": int(linha["user_id"]),
                "nome": primeiro_nome(linha.get("full_name"))}
    return dono_do_balcao(con)


def quem_recebe_o_aviso(con: Any, setor: str) -> dict:
    """{user_id, nome} de quem recebe a tarefa e o aviso do pedido. SÓ LÊ.

    O responsável do setor (ou o dono do balcão). Sem nenhum dos dois, o
    responsável pela gestão (02/12/2026): até aqui a tarefa nascia sem dono e
    ninguém a via — o pedido 7 de 01/12/2026 ficou assim. Ao cliente continua se
    dizendo «o escrevente do balcão» (`responsavel_do_setor`)."""
    dono = responsavel_do_setor(con, setor)
    if dono.get("user_id") or setor == "GESTAO":
        return dono
    return responsavel_do_setor(con, "GESTAO")


def dono_do_balcao(con: Any) -> dict:
    """{user_id, nome} de quem responde pelo balcão geral, gravado na tela do
    atendente; vazio se ninguém foi escolhido ou se a pessoa não está ativa. SÓ LÊ."""
    import wa_balcao as BALCAO
    valor = BALCAO.ler_config(con, WA.CHAVE_DONO_DO_BALCAO)
    if not valor.isdigit():
        return {}
    linha = banco(con).um("SELECT id, full_name FROM users WHERE id=%s AND active=1",
                          (int(valor),))
    if not linha:
        return {}
    return {"user_id": int(linha["id"]), "nome": primeiro_nome(linha.get("full_name"))}


def quando_responde(rotina: dict, agora: str) -> str:
    """«o cartório está aberto agora» ou quando reabre. Só calcula.

    Sem horário gravado não se promete nada: a frase sai vazia."""
    regra = (rotina or {}).get("regra")
    if not regra:
        return ""
    quando = FILA._dt(agora) or datetime.now()
    if HORARIO.aberto(regra, quando):
        return "O cartório está aberto agora."
    abre = HORARIO.quando_abre(regra, quando)
    return f"O cartório está fechado agora e reabre {abre}." if abre else ""


def numero_do_protocolo(pedido_id: int, quando: str) -> str:
    """O protocolo de atendimento do WhatsApp. Só calcula.

    NÃO É O PROTOCOLO DO CAIXA NEM A PRENOTAÇÃO: é o número do pedido, com o ano
    e o prefixo que o distingue dos dois («2026.11.4» é do Caixa). Desde
    02/12/2026 é o MESMO número do pedido (`wa_pedido.numero`), dito sempre."""
    return PEDIDO.numero({"id": pedido_id, "aberto_em": quando})


# ------------------------------------------------------------- abrir_pedido


def _texto(valor: Any, teto: int) -> str:
    return " ".join(str(valor or "").split())[:teto]


def _sem_dado(texto: str) -> str:
    """O resumo que o modelo escreveu, sem CPF, telefone nem e-mail. Só calcula.

    O modelo só viu o que subiu mascarado: o resumo dele não traz nome de cliente
    para esconder. A máscara inteira aqui (até 15/11/2026) trocava a cidade e a
    «Justiça Federal» por [PESSOA_01], e o escrevente lia um enigma (achado no
    ensaio com o modelo de verdade). Fica a barreira dos identificadores
    inequívocos, para o caso de o modelo escrever um número que pareça um."""
    try:
        return " ".join(PRIV.sanitizar_para_modelo(texto, nomes_livres=False,
                                                   texto_publico=True).split())
    except PRIV.PrivacidadeError:
        return ""


def abrir_pedido(ctx: Contexto, args: dict) -> tuple[str, bool]:
    servico = OFICIO.servico_valido(args.get("servico"))
    if not servico:
        return ("Serviço fora da lista. Escolha um dos ids da descrição da ferramenta.", True)
    resumo = _sem_dado(_texto(args.get("resumo"), TAMANHO_DO_RESUMO))
    if len(resumo) < 8:
        return ("O resumo veio vazio ou só com dado pessoal. Escreva o fato para o "
                "escrevente em uma frase.", True)
    falta = _sem_dado(_texto(args.get("falta"), TAMANHO_DO_QUE_FALTA))
    urgente = bool(args.get("urgente"))
    quer_protocolo = bool(args.get("protocolo"))
    setor = OFICIO.setor_do_servico(servico)
    if setor == WA.SETOR_PADRAO:
        # orientação e conferência seguem o setor que a conversa já tem
        setor = FILA.setor_valido(ctx.conversa.get("setor")) or WA.SETOR_PADRAO
        if setor == "GESTAO":
            setor = WA.SETOR_PADRAO
    nome_setor = WA.SETORES.get(setor, setor)
    texto = resumo + (f" Falta: {falta}" if falta else "")
    if ctx.ensaio:
        ctx.abertos.append({"id": 0, "setor": setor, "servico": servico, "resumo": texto,
                            "novo": True, "urgente": urgente})
        return (f"(ensaio) O pedido seria aberto para {nome_setor} — "
                f"{OFICIO.nome_do_servico(servico)}. Nada foi gravado.", False)
    try:
        with ctx.db.transaction() as con:
            gravado = PEDIDO.abrir(con, int(ctx.conversa["id"]), setor=setor, servico=servico,
                                   resumo=texto, orientacao="", por=POR, quando=ctx.agora)
        with ctx.db.connect() as con:
            dono = responsavel_do_setor(con, setor)
    except Exception:                               # noqa: BLE001
        LOG.exception("o pedido do WhatsApp não abriu")
        return ("O pedido não pôde ser gravado agora. Diga ao cliente que o recado será "
                "passado ao escrevente, sem prometer número.", True)
    pid = int(gravado["id"])
    numero = gravado.get("numero") or numero_do_protocolo(pid, ctx.agora)
    tarefa = None
    if ctx.abrir_tarefa:
        tarefa = ctx.abrir_tarefa(pid, setor=setor, servico=servico, resumo=texto,
                                  relato=ctx.relato, quando=ctx.agora, urgente=urgente,
                                  arquivos=ctx.arquivos)
    ctx.abertos.append({"id": pid, "setor": setor, "servico": servico, "resumo": texto,
                        "novo": bool(gravado.get("novo")), "urgente": urgente,
                        "tarefa": tarefa})
    # 02/12/2026: o número é dito UMA vez. Até aqui a ferramenta devolvia «Pedido nº 5
    # completado» a cada volta, e a IA repetia o número em todas as respostas.
    if gravado.get("novo"):
        partes = [f"Pedido {numero} aberto para {nome_setor} — "
                  f"{OFICIO.nome_do_servico(servico)}. Diga este número à pessoa nesta "
                  "resposta: é o número do atendimento, que a equipe acha no sistema."]
    else:
        partes = [f"Pedido {numero} completado ({nome_setor} — "
                  f"{OFICIO.nome_do_servico(servico)}). O número já foi dito: não o repita, "
                  "a não ser que a pessoa pergunte."]
    partes.append(f"Responsável: {dono['nome']}." if dono.get("nome")
                  else "Responsável: o escrevente do balcão (ainda sem nome definido).")
    if ctx.arquivos:
        partes.append(f"O escrevente vê na conversa o(s) {ctx.arquivos} arquivo(s) enviado(s).")
    volta = quando_responde(ctx.rotina, ctx.agora)
    if volta:
        partes.append(volta)
    if quer_protocolo:
        partes.append(
            f"Comprovante pedido: o número {numero} serve de comprovante do recebimento "
            "para análise do escrevente. Informe-o e diga que é o recebimento para análise, e "
            "não o protocolo oficial do título.")
    partes.append("Não prometa data de entrega.")
    return (" ".join(partes), False)


# ------------------------------------------------------------- consultar_valor


def tabela_de_faixa(codigo_tj: str) -> int | None:
    """O número da tabela de faixas daquele item, ou None se é de valor fixo.

    Lê os rótulos de `emolumentos.TABELAS_FAIXA` («13.1 — Notas: ...»): a
    correspondência mora lá, e não numa segunda lista aqui."""
    import emolumentos as EMOL
    for numero, rotulo in EMOL.TABELAS_FAIXA.items():
        if str(rotulo).split(" ")[0].strip() == str(codigo_tj).strip():
            return int(numero)
    return None


def valores_para_o_modelo(valores: list[dict]) -> str:
    """A lista de valores como vai na instrução. Só calcula."""
    linhas = []
    for v in valores:
        faixa = " (pelo valor do negócio)" if tabela_de_faixa(v["codigo_tj"]) else ""
        linhas.append(f"{v['id']} | {v['nome']}{faixa}")
    return "\n".join(linhas) or "(vazia — use os ATOS COM ESTIMATIVA)"


def estimar(con: Any, item: dict, *, hoje: str, valor_do_negocio: Any = None,
            quantidade: int = 1) -> tuple[str, str]:
    """(texto da estimativa, motivo de não dar). O número sai do cálculo. SÓ LÊ."""
    import ato_selado as ATO
    import custas as CUSTAS
    from caixa_schema import reais
    quantidade = max(1, min(int(quantidade or 1), 50))
    tabela = tabela_de_faixa(item["codigo_tj"])
    try:
        if tabela:
            if valor_do_negocio in (None, "") or float(valor_do_negocio) <= 0:
                return "", ("este item depende do valor do negócio: pergunte o valor ao "
                            "cliente e consulte de novo com `valor_do_negocio`")
            conta = CUSTAS.calcular(con, tabela=tabela, base=float(valor_do_negocio),
                                    data=hoje[:10])
        else:
            servico = ATO.servico_do_codigo_tj(con, item["codigo_tj"])
            if not servico:
                return "", f"o item {item['codigo_tj']} não está na tabela importada"
            conta = ATO.calcular_custas(con, servico=servico["codigo"], data=hoje[:10],
                                        quantidade=quantidade)
    except (ATO.AtoError, CUSTAS.CustasError, ValueError) as erro:
        return "", f"o cálculo de custas recusou: {erro}"
    total = int(conta.get("total_devido_centavos") or 0)
    if total == 0:
        return "", "o valor depende do caso (gratuidade ou item sem preço fixo)"
    vig = conta.get("vigencia_descricao") or "tabela vigente"
    de_que = item["nome"]
    if tabela:
        de_que += f", para negócio de R$ {reais(int(round(float(valor_do_negocio) * 100)))}"
        if conta.get("acima_do_teto"):
            de_que += " (acima da última faixa da tabela)"
    elif quantidade > 1:
        de_que += f", {quantidade} unidades"
    return (f"ESTIMATIVA pela tabela de emolumentos ({vig}): {de_que} — R$ {reais(total)}, "
            "com os fundos. É estimativa: o valor final é conferido pelo escrevente e pode "
            "mudar conforme o caso (quantidade, gratuidade, documentos, imposto à parte)."), ""


def consultar_valor(ctx: Contexto, args: dict) -> tuple[str, bool]:
    if args.get("ato"):
        with ctx.db.connect() as con:
            texto, porque = VALORES.estimar(
                con, str(args.get("ato")), hoje=ctx.agora,
                valor_do_negocio=args.get("valor_do_negocio"),
                quantidade=args.get("quantidade") or 1, folhas=args.get("folhas") or 1)
        if not texto:
            return (f"Não deu para estimar: {porque}.", True)
        ctx.valores.append(texto)
        return (texto, False)
    item = next((v for v in ctx.cfg.get("valores") or []
                 if str(v["id"]) == str(args.get("item"))), None)
    if not item:
        return ("Esse ato não está nos ATOS COM ESTIMATIVA nem na LISTA DE VALORES. Sem "
                "ato que sirva, não informe valor: encaminhe a pergunta ao escrevente.", True)
    with ctx.db.connect() as con:
        texto, porque = estimar(con, item, hoje=ctx.agora,
                                valor_do_negocio=args.get("valor_do_negocio"),
                                quantidade=args.get("quantidade") or 1)
    if not texto:
        return (f"Não deu para estimar: {porque}.", True)
    ctx.valores.append(texto)
    return (texto, False)


# ------------------------------------------------------------- consultar_norma


COMO_USAR_A_NORMA = (
    "=== DA BASE NORMATIVA DA CASA (texto oficial; cite o artigo como veio na citação) ===\n"
    "Se algum artigo abaixo responde à pergunta, responda você, em palavras simples, "
    "dizendo de onde vem («pelo art. 259 do Código de Normas do TJMA…»). O que a norma "
    "diz em geral você pode dizer; se o caso da pessoa depende de conferir documento ou "
    "de decisão, diga a regra e que o escrevente confere o caso dela.\n\n")


def consultar_norma(ctx: Contexto, args: dict) -> tuple[str, bool]:
    import normativa as NORMA
    import ajuda_privacidade as PRIV
    qual, numero = _texto(args.get("norma"), 60), _texto(args.get("artigo"), 20)
    termo = _texto(args.get("termo"), 200)
    try:
        if numero:
            if not qual:
                return ("Para ler um artigo, diga a norma também: CN-MA, CNN ou LRP.", True)
            a = NORMA.artigo(qual, numero)
            achados = [a]
        else:
            if len(termo) < 3:
                return ("Diga o assunto em poucas palavras.", True)
            achados = NORMA.busca_do_balcao(termo, limite=ARTIGOS)
    except NORMA.NormaError as erro:
        return (str(erro), True)
    except Exception:                               # noqa: BLE001
        LOG.exception("a base normativa não respondeu ao atendimento")
        return ("A base normativa não respondeu agora. Não cite artigo: encaminhe.", True)
    if not achados:
        return ("Nada achado com essas palavras. Busque de novo com outras (o nome do ato "
                "como a norma o chama). Se ainda assim não achar, não afirme nada: "
                "encaminhe ao escrevente.", False)
    corpo = PRIV.sanitizar_para_modelo(NORMA.para_o_modelo(achados), nomes_livres=False,
                                       texto_publico=True)
    if len(corpo) > TETO_DA_NORMA:
        corpo = corpo[:TETO_DA_NORMA] + "\n[…]"
    return (COMO_USAR_A_NORMA + corpo, False)


# ------------------------------------------------------------- pedir_urgencia


def pedir_urgencia(ctx: Contexto, args: dict) -> tuple[str, bool]:
    numero = _texto(args.get("protocolo"), 40)
    if numero not in ctx.protocolos:
        return ("Esse protocolo não está identificado nesta conversa: urgência só para "
                "protocolo do ESTADO (telefone cadastrado ou número com a chave do recibo). "
                "Diga à pessoa como se identificar.", True)
    motivo = _sem_dado(_texto(args.get("motivo"), 300))
    if ctx.ensaio:
        ctx.urgencias.append(numero)
        return (f"(ensaio) A urgência do protocolo {numero} seria avisada. Nada foi "
                "gravado.", False)
    import wa_andamento as ANDAMENTO
    try:
        with ctx.db.transaction() as con:
            r = ANDAMENTO.pedir_urgencia(con, numero, motivo=motivo,
                                         conversa_id=int(ctx.conversa["id"]), agora=ctx.agora)
            if r.get("ok") and not r.get("repetido"):
                FILA.registrar_evento(con, int(ctx.conversa["id"]), FILA.EV_PEDIDO,
                                      quando=ctx.agora, por=POR,
                                      nota=f"Urgência pedida no protocolo {numero}")
    except Exception:                               # noqa: BLE001
        LOG.exception("a urgência do protocolo %s não foi avisada", numero)
        return ("O aviso de urgência não pôde sair agora. Abra o pedido ao escrevente "
                "com abrir_pedido, marcado urgente.", True)
    if not r.get("ok"):
        return ("Não há quem receba a urgência deste protocolo. Abra o pedido ao "
                "escrevente com abrir_pedido, marcado urgente.", True)
    ctx.urgencias.append(numero)
    quem = r.get("nome") or "o escrevente responsável"
    if r.get("repetido"):
        return (f"A urgência do protocolo {numero} já foi avisada hoje a {quem}. Diga isso "
                "à pessoa, sem prometer prazo.", False)
    return (f"Urgência do protocolo {numero} avisada a {quem}, como aviso urgente na tela. "
            "Diga isso à pessoa, sem prometer prazo: quem decide é o escrevente.", False)


EXECUTORES: dict[str, Callable[[Contexto, dict], tuple[str, bool]]] = {
    PEDIR_URGENCIA: pedir_urgencia,
    ABRIR_PEDIDO: abrir_pedido,
    CONSULTAR_VALOR: consultar_valor,
    CONSULTAR_NORMA: consultar_norma,
}


def executar(ctx: Contexto, nome: str, argumentos: Any) -> tuple[str, bool]:
    """(o que a ferramenta devolve ao modelo, se é erro). Nunca levanta."""
    fn = EXECUTORES.get(str(nome or ""))
    if not fn:
        return (f"A ferramenta «{nome}» não existe.", True)
    try:
        return fn(ctx, argumentos if isinstance(argumentos, dict) else {})
    except Exception:                               # noqa: BLE001
        LOG.exception("a ferramenta %s do WhatsApp falhou", nome)
        return ("A ferramenta falhou agora. Siga sem ela: não invente o que ela diria.", True)
