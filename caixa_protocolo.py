"""Encerrar o protocolo do balcao — o atendimento que nao vai virar ato.

O DEBITO, QUE ESTAVA NO `CLAUDE.md` DESDE AGOSTO
    «encerrar protocolo».

O QUE SE MEDIU EM 28/08/2026, ANTES DE CONSTRUIR
    Sao **640 protocolos ABERTOS**, todos de 2026 e **todos vindos do
    E-Oficio** (`origem = 'EOFICIO'`): 250 do Registro de Imoveis, 226 do
    Registro Civil, 101 de firmas, 30 das Notas, 30 do Protesto, 3 do RTD.

    E **nenhum deles tem um unico item**, nem valor, nem nada quitado. Sao
    atendimentos que comecaram e nunca viraram servico: «orcamento registro
    TITULO DE DOMINIO», «CERTIDAO», «2a VIA NASCIMENTO». O cliente perguntou o
    preco e nao voltou, ou resolveu por outro caminho.

O DEFEITO ERA O CONTRARIO DO DE COSTUME
    Neste projeto a forma repetida do defeito e «funcao pronta que nenhuma tela
    chama». Aqui e o inverso: **a situacao terminal ja estava declarada em tres
    lugares** — no comentario do `SCHEMA` (`ABERTO | ENTREGUE | CANCELADO`), no
    rotulo de `caixa_web.SITUACOES`, e ate na guarda de `_atualizar_situacao`,
    que respeita `("CANCELADO", "ENTREGUE")` para nao sobrescrever —, **e
    nenhuma rota conseguia produzi-la**. Medido: em 21.348 protocolos so
    existem `ABERTO`, `A_PAGAR` e `PAGO`.

    Havia uma trava esperando um estado que nada criava.

POR QUE DUAS PALAVRAS, E NAO UMA
    Elas dizem coisas diferentes, e a diferenca importa na correicao:
    `ENTREGUE` e o atendimento que foi resolvido; `CANCELADO` e o que nao virou
    servico. Juntar as duas num «encerrado» faria a lista de um mes nao
    distinguir o trabalho feito do trabalho que nao houve.

    As duas ja estavam escritas na casa. Inventar uma terceira palavra seria
    criar vocabulario novo tendo o antigo a mao — e ele ja esta em tela.
"""
from __future__ import annotations

# POSTGRESQL NATIVO DESDE O PILOTO DE 16/10/2026: o SQL deste módulo é o do
# PostgreSQL e vai pelo `bd_nativo`, sem tradução. O `con` que as funções
# recebem continua sendo o da rota.
import logging
import re
from datetime import date

from bd_nativo import Banco, banco

ENTREGUE = "ENTREGUE"
CANCELADO = "CANCELADO"

# O que cada encerramento quer dizer, no balcao. E o texto que aparece na
# tela: quem escolhe precisa saber o que esta declarando.
ENCERRAMENTOS: dict[str, str] = {
    ENTREGUE: "Entregue — o atendimento foi resolvido",
    CANCELADO: "Cancelado — não virou serviço",
}

# Dez caracteres nao e formalidade: e o minimo para uma frase dizer alguma
# coisa. «ok», «nao veio» e «-» nao explicam nada a quem ler daqui a dois anos.
MINIMO_DO_MOTIVO = 10

#: O que o formulário de abrir protocolo oferece, na ordem do balcão.
#: A primeira opção da tela não pode ser uma atribuição de verdade: o
#: navegador manda a primeira marcada, e RI (que era a primeira) deixava o
#: reconhecimento de firma invisível na lista do selo — ela só aceita
#: FIRMAS, NOTAS ou atribuição em branco.
ATRIBUICOES_DO_BALCAO = ("RI", "NOTAS", "PROTESTO", "RCPN", "RTD", "RCPJ",
                         "FIRMAS", "OUTROS")


class ProtocoloError(ValueError):
    """Erro de regra, com mensagem pronta para o balcao."""


def atribuicao_escolhida(valor) -> str:
    """A atribuição que a pessoa escolheu ao abrir o protocolo. Só calcula.

    Vazio não vira RI nem OUTROS. Sem a escolha, o protocolo de firma abria
    como Registro de Imóveis e sumia da lista «Protocolo que paga o selo».
    """
    atrib = str(valor or "").strip().upper()
    if atrib in ATRIBUICOES_DO_BALCAO:
        return atrib
    raise ProtocoloError(
        "Escolha a atribuição do protocolo (RI, Notas, Protesto, RCPN, RTD, "
        "RCPJ, Firmas ou Outros). Sem essa escolha o protocolo não abre.")


def proximo_numero(con, data_abertura: str) -> str:
    """Próximo ``AAAA.MM.N`` do protocolo geral. Só calcula.

    A numeração é a medida no E-Ofício e é comum a todas as atribuições. A
    chamada acontece dentro da mesma transação do INSERT, para o número não
    ser escolhido numa conexão e gravado em outra — e `abrir` trava a
    numeração ANTES de ler o maior, senão dois balcões leem o mesmo.
    """
    try:
        dia = date.fromisoformat(str(data_abertura or "")[:10])
    except ValueError as erro:
        raise ProtocoloError("Informe uma data válida para abrir o protocolo.") from erro
    prefixo = f"{dia.year}.{dia.month:02d}."
    # O sufixo é lido pelo prefixo numérico, como o CAST do SQLite lia: um
    # número com lixo depois do último ponto não derruba a numeração.
    maior = banco(con).valor(
        """SELECT max(substring(substring(numero FROM %(inicio)s) FROM '^[0-9]+')::bigint)
             FROM cx_protocolos
            WHERE starts_with(numero, %(prefixo)s)""",
        {"prefixo": prefixo, "inicio": len(prefixo) + 1})
    return f"{prefixo}{int(maior or 0) + 1}"


def abrir(con, *, data_abertura: str, agora: str,
          atribuicao: str | None = None, hora: str | None = None,
          interessado: str | None = None,
          interessado_documento: str | None = None,
          telefone: str | None = None, email: str | None = None,
          assunto: str | None = None, observacao: str | None = None,
          previsao_entrega: str | None = None, tipo: str = "SERVICO",
          documento_tipo: str | None = None,
          documento_numero: str | None = None,
          documento_descricao: str | None = None,
          criado_por: int | None = None,
          ri_protocolo_id: int | None = None) -> dict:
    """Abre o protocolo geral do balcão. ESCREVE.

    O interessado pode estar em branco porque o art. 12 da LRP não deixa a
    falta de informação impedir a apresentação do título. A tela geral do
    caixa continua exigindo o nome; RTD/RCPJ pode completá-lo depois.
    """
    dia = str(data_abertura or "")[:10]
    bd = banco(con)
    bd.travar("cx_protocolos.numero")
    numero = proximo_numero(bd, dia)
    novo = bd.escrever(
        """INSERT INTO cx_protocolos
           (numero, data_abertura, hora, atribuicao, interessado,
            interessado_documento, telefone, email, assunto, observacao,
            previsao_entrega, tipo, documento_tipo, documento_numero,
            documento_descricao, situacao, criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, 'ABERTO', %s,%s)
           RETURNING id""",
        (numero, dia, str(hora or "").strip() or None,
         str(atribuicao or "").strip().upper() or None,
         str(interessado or "").strip() or None,
         str(interessado_documento or "").strip() or None,
         str(telefone or "").strip() or None,
         str(email or "").strip() or None,
         str(assunto or "").strip() or None,
         str(observacao or "").strip() or None,
         str(previsao_entrega or "").strip() or None,
         "ORCAMENTO" if str(tipo or "").upper() == "ORCAMENTO" else "SERVICO",
         str(documento_tipo or "").strip() or None,
         str(documento_numero or "").strip() or None,
         str(documento_descricao or "").strip() or None,
         agora, criado_por))
    feito = {"protocolo_id": int(novo[0]["id"]), "numero": numero}
    chave_de_acompanhamento(bd, feito["protocolo_id"])
    # Ponte com a prenotacao do RI, quando o balcao (ou a OP de titulo) ja
    # apontou qual e. Sem escolha humana aqui, a coluna fica vazia — o lavrar
    # nao adivinha.
    if ri_protocolo_id is not None and str(ri_protocolo_id).strip().isdigit():
        ligacao = vincular_ri(bd, feito["protocolo_id"], int(ri_protocolo_id))
        feito.update({
            "ri_protocolo_id": ligacao["ri_protocolo_id"],
            "prenotacao_numero": ligacao["prenotacao_numero"],
            "ri_matricula_id": ligacao["ri_matricula_id"],
        })
    return feito


def chave_de_acompanhamento(bd: Banco, protocolo_id: int) -> None:
    """A chave de segurança do protocolo nasce com ele (02/12/2026). ESCREVE.

    Chamada por `abrir` e pela tela do Caixa (`POST /caixa/protocolos`), que abre
    o protocolo por conta própria. O cálculo que vira serviço NÃO a ganha aqui
    (`test_virar_nao_manda_nada_ao_cliente`): a conversão em lote publicaria
    dezenas no portal de uma vez; a chave dele nasce na impressão.

    É o código de acompanhamento (`acompanhamento_cliente`): sorteado, guardado só
    em hash e cifra, impresso no recibo e no protocolo de recepção. Até aqui nascia
    na primeira impressão, e 84% dos protocolos desde outubro não o tinham — o
    cliente não tinha como se identificar pelo WhatsApp. Falha aqui (o cofre sem
    chave, por exemplo) não impede a abertura: a impressão tenta de novo."""
    try:
        import acompanhamento_cliente as AC
        with bd.ponto_de_retorno("chave_do_protocolo"):
            p = bd.um("SELECT * FROM cx_protocolos WHERE id=%s", (int(protocolo_id),))
            if p and AC.elegivel(dict(p)):
                AC.codigo_do_protocolo(bd, int(protocolo_id))
    except Exception:                               # noqa: BLE001
        logging.getLogger("cartorio.caixa_protocolo").warning(
            "a chave de acompanhamento do protocolo %s não nasceu na abertura",
            protocolo_id, exc_info=True)


def _protocolo(con, protocolo_id: int) -> dict:
    p = banco(con).um("SELECT * FROM cx_protocolos WHERE id = %s",
                      (int(protocolo_id),))
    if not p:
        raise ProtocoloError(
            f"Não achei o protocolo {protocolo_id}. Ele pode ter sido aberto "
            f"em outra máquina e ainda não ter chegado aqui.")
    return p


def esta_encerrado(situacao) -> bool:
    return str(situacao or "").upper() in ENCERRAMENTOS


def definir_pronto_para_lavrar(con, protocolo_id: int, *, pronto: bool) -> bool:
    """Salva a marca de quitação automática e diz se ela mudou. ESCREVE."""
    bd = banco(con)
    p = bd.um(
        """SELECT situacao, pronto_para_lavrar FROM cx_protocolos
            WHERE id = %s FOR NO KEY UPDATE""", (int(protocolo_id),))
    if not p:
        raise ProtocoloError("Protocolo não encontrado.")
    if esta_encerrado(p["situacao"]):
        raise ProtocoloError("Reabra o protocolo para alterar a opção Pronto para Lavrar.")
    if p["pronto_para_lavrar"] == int(pronto):
        return False
    bd.escrever("UPDATE cx_protocolos SET pronto_para_lavrar = %s WHERE id = %s",
                (int(pronto), int(protocolo_id)))
    return True


def encerrar(con, protocolo_id: int, *, situacao: str,
             motivo: str, quem: str | None, agora: str) -> dict:
    """Fecha o protocolo sem pagamento, com motivo escrito. So o dominio decide.

    AS TRES RECUSAS, E CADA UMA PROTEGE ALGUEM:

    1. **Dinheiro que entrou nao se esconde.** Protocolo com item ja quitado
       tem lancamento no caixa; encerra-lo faria a conferencia do dia fechar
       com um servico que sumiu da lista e um valor que ficou. O caminho certo
       e o **estorno**, que deixa rastro — a mesma regra de `desquitar`.

    2. **Motivo escrito e obrigatorio.** «Dispensar e decisao do oficial;
       ignorar nao e» — a mesma regra do usucapiao, da pendencia de numeracao
       e da ordem do CNIB. Numa correicao a pergunta e exatamente por que
       aquele atendimento nao virou ato.

    3. **Encerrado nao se encerra de novo.** O segundo clique trocaria o
       motivo e a data do primeiro, e o rastro passaria a contar outra
       historia.
    """
    escolha = str(situacao or "").upper()
    if escolha not in ENCERRAMENTOS:
        raise ProtocoloError(
            f"«{situacao}» não é um jeito de encerrar que eu saiba registrar. "
            f"Escolha entre: {', '.join(ENCERRAMENTOS.values())}.")

    bd = banco(con)
    p = _protocolo(bd, protocolo_id)
    if esta_encerrado(p["situacao"]):
        raise ProtocoloError(
            f"O protocolo {p['numero']} já foi encerrado como "
            f"{ENCERRAMENTOS.get(p['situacao'], p['situacao'])}. Para mudar "
            f"isso, reabra primeiro — assim fica o rastro das duas coisas.")

    quitados = int(bd.valor(
        """SELECT count(*) FROM cx_protocolo_atos
            WHERE protocolo_id = %s AND coalesce(quitado, 0) = 1""",
        (int(protocolo_id),)))
    if quitados:
        raise ProtocoloError(
            f"O protocolo {p['numero']} tem {quitados} "
            f"{'item quitado' if quitados == 1 else 'itens quitados'}: esse "
            f"dinheiro já entrou no caixa. Encerrar aqui faria o serviço sumir "
            f"da lista e o valor ficar. Estorne o lançamento primeiro — o "
            f"estorno deixa rastro, e apagar não.")

    limpo = (motivo or "").strip()
    if len(limpo) < MINIMO_DO_MOTIVO:
        raise ProtocoloError(
            "Escreva por que este atendimento está sendo encerrado — foi só um "
            "orçamento, o cliente não voltou, foi resolvido por outro caminho. "
            "Daqui a dois anos essa frase é a única coisa que vai explicar o "
            "protocolo em branco.")

    bd.escrever(
        """UPDATE cx_protocolos
              SET situacao = %s, finalizado = 1, data_finalizacao = %s,
                  encerramento_motivo = %s, encerrado_por = %s
            WHERE id = %s""",
        (escolha, agora, limpo, quem, int(protocolo_id)))
    return {"numero": p["numero"], "situacao": escolha, "motivo": limpo}


def reabrir(con, protocolo_id: int, *, motivo: str,
            quem: str | None, agora: str) -> dict:
    """Desfaz o encerramento, e a situacao volta a sair dos itens.

    REABRIR EXISTE PORQUE ENCERRAR ERRADO ACONTECE, e um encerramento sem
    volta faria o balcao abrir um protocolo novo para o mesmo atendimento — e
    aí o numero de protocolo deixaria de dizer quantos atendimentos houve.

    A SITUACAO NAO SE ESCOLHE NA VOLTA: ela e recalculada dos itens, que e a
    regra da casa («a situacao vem dos itens»). Deixar quem reabre escolher
    permitiria devolver como PAGO um protocolo que ninguem pagou.

    E O MOTIVO DO ENCERRAMENTO **FICA GRAVADO**, com a marca de que foi
    reaberto. Apaga-lo faria o rastro dizer que aquele encerramento nunca
    existiu — e engano se conserta a vista, nao se esconde.
    """
    bd = banco(con)
    p = _protocolo(bd, protocolo_id)
    if not esta_encerrado(p["situacao"]):
        raise ProtocoloError(
            f"O protocolo {p['numero']} não está encerrado — ele está "
            f"{p['situacao']}. Não há o que reabrir.")

    limpo = (motivo or "").strip()
    if len(limpo) < MINIMO_DO_MOTIVO:
        raise ProtocoloError(
            "Escreva por que este protocolo está sendo reaberto. Encerramento "
            "que vai e volta sem explicação é o que faz ninguém confiar na "
            "lista depois.")

    anterior = (p["encerramento_motivo"] or "").strip()
    historia = (f"{anterior}\n[reaberto em {agora}"
                f"{' por ' + quem if quem else ''}: {limpo}]").strip()
    bd.escrever(
        """UPDATE cx_protocolos
              SET situacao = %s, finalizado = 0, data_finalizacao = NULL,
                  encerramento_motivo = %s
            WHERE id = %s""",
        (situacao_pelos_itens(bd, protocolo_id), historia, int(protocolo_id)))
    return {"numero": p["numero"], "motivo": limpo}


def _quitados(bd, protocolo_id: int) -> int:
    return int(bd.valor(
        """SELECT count(*) FROM cx_protocolo_atos
            WHERE protocolo_id = %s AND coalesce(quitado, 0) = 1""",
        (int(protocolo_id),)))


def data_do_servico_sugerida(p, quitados: int, hoje: str, *, pago_em: str | None = None) -> str:
    """Em que dia o serviço entrou, se ninguém disser outra coisa. Só calcula.

    Com dinheiro no caixa, ele já estava lá quando o protocolo abriu: é a correção
    de um engano. Sem dinheiro, o cliente voltou hoje para fazer o que só tinha
    perguntado, e a recepção não pode dizer que recebeu o título no dia do cálculo.

    PAGO EM DIA ANTERIOR (decisão do oficial, 03/11/2026): a data do pagamento é só a SUGESTÃO —
    quem vira o cálculo em serviço confirma ou corrige; o pagamento sozinho não muda prazo.
    """
    if pago_em:
        return str(pago_em)[:10]
    return str(p["data_abertura"])[:10] if quitados else str(hoje)[:10]


def virar_servico(con, protocolo_id: int, *, quem: str | None, agora: str,
                  servico_desde: str | None = None, motivo: str | None = None) -> dict:
    """O cálculo vira serviço: o mesmo número, os mesmos itens, o mesmo dinheiro. ESCREVE.

    NÃO HÁ O QUE RECALCULAR, E É POR ISSO QUE PODE SER UM BOTÃO. O que muda com o
    tipo é a leitura: a ficha passa a oferecer recepção e recibo, o painel conta o
    serviço, e o cliente pode acompanhar. Nada sai para o cliente por causa disto:
    o portal só publica o protocolo que já tem código, e o código nasce na recepção.

    AS RECUSAS: já é serviço (o segundo clique trocaria o rastro do primeiro);
    encerrado se reabre antes; o serviço não entra antes do cálculo nem depois de
    hoje. E, com dinheiro no caixa, o motivo é obrigatório: é a correção de um
    registro, e daqui a dois anos essa frase é o que explica a mudança.
    """
    bd = banco(con)
    p = _protocolo(bd, protocolo_id)
    if str(p["tipo"] or "SERVICO").upper() != "ORCAMENTO":
        raise ProtocoloError(f"O protocolo {p['numero']} já é de serviço. Nada foi alterado.")
    if esta_encerrado(p["situacao"]):
        raise ProtocoloError(
            f"O protocolo {p['numero']} está encerrado. Reabra-o primeiro: assim fica "
            f"o rastro das duas coisas.")
    quitados = _quitados(bd, protocolo_id)
    limpo = (motivo or "").strip()
    if quitados and len(limpo) < MINIMO_DO_MOTIVO:
        raise ProtocoloError(
            f"O protocolo {p['numero']} já tem dinheiro no caixa. Escreva por que ele era "
            f"serviço: é a correção de um registro. Nada foi alterado.")
    hoje = str(agora)[:10]
    dia = str(servico_desde or "").strip()[:10] or data_do_servico_sugerida(p, quitados, hoje)
    try:
        date.fromisoformat(dia)
    except ValueError as erro:
        raise ProtocoloError("Informe uma data válida para a entrada do serviço. Nada foi alterado.") from erro
    if dia > hoje or dia < str(p["data_abertura"])[:10]:
        raise ProtocoloError(
            f"O serviço entra entre a abertura do protocolo, em "
            f"{str(p['data_abertura'])[:10]}, e hoje. Nada foi alterado.")
    bd.escrever(
        """UPDATE cx_protocolos
              SET tipo = 'SERVICO', servico_desde = %s, virou_servico_em = %s,
                  virou_servico_por = %s, virou_servico_motivo = %s
            WHERE id = %s""",
        (dia, agora, quem, limpo or None, int(protocolo_id)))
    return {"numero": p["numero"], "servico_desde": dia, "motivo": limpo, "itens_quitados": quitados}


def calculos_quitados(con) -> list[dict]:
    """Os protocolos de só cálculo com dinheiro no caixa, do mais antigo para o mais novo. Só LÊ.

    Encerrado fica de fora: ele se reabre antes, e `virar_servico` recusaria.
    """
    encerra = tuple(ENCERRAMENTOS)
    return [dict(x) for x in banco(con).ler(
        f"""SELECT p.id, p.numero, p.data_abertura, p.atribuicao, p.interessado, p.assunto,
                   p.valor_total, count(a.id) AS itens
              FROM cx_protocolos p
              JOIN cx_protocolo_atos a ON a.protocolo_id = p.id AND coalesce(a.quitado, 0) = 1
             WHERE p.tipo = 'ORCAMENTO' AND p.situacao NOT IN ({', '.join(['%s'] * len(encerra))})
             GROUP BY p.id ORDER BY p.data_abertura, p.id""", encerra)]


def situacao_pelos_itens(con, protocolo_id: int) -> str:
    """A situacao que os itens do protocolo produzem. So calcula.

    E A MESMA CONTA DE `caixa_web._atualizar_situacao`, e ela mora aqui para
    `reabrir` nao a escrever de novo com outras palavras. Duas versoes da conta
    que decide se um protocolo esta pago e como elas divergem — e a divergencia
    apareceria no dia em que uma delas fosse corrigida.
    """
    linha = banco(con).um(
        """SELECT count(*)::int AS total, coalesce(sum(quitado), 0)::int AS quitados
             FROM cx_protocolo_atos WHERE protocolo_id = %s""",
        (int(protocolo_id),))
    if not linha["total"]:
        return "ABERTO"
    return "PAGO" if linha["quitados"] >= linha["total"] else "A_PAGAR"


def abertos_sem_item(con, limite: int = 200) -> list[dict]:
    """Os protocolos abertos que nunca ganharam item — os candidatos a encerrar.

    E A LISTA QUE FAZ O DEBITO CABER NUMA TELA. Sao 640 no acervo desta casa, e
    procurar um a um na lista geral de 21.348 seria o mesmo que nao ter a
    funcao. Ordenados do mais antigo para o mais novo: quem esta parado ha mais
    tempo e quem menos vai voltar.
    """
    return banco(con).ler(
        """SELECT p.* FROM cx_protocolos p
            WHERE p.situacao = 'ABERTO'
              AND NOT EXISTS (SELECT 1 FROM cx_protocolo_atos a
                               WHERE a.protocolo_id = p.id)
            ORDER BY p.data_abertura, p.id
            LIMIT %s""", (int(limite),))


def quantos_abertos_sem_item(con) -> int:
    """O total, para a tela dizer quantos ficaram de fora do limite.

    Lista cortada que nao diz que cortou faz quem a le achar que acabou — e
    este projeto ja pagou por isso: «varredor que deixa de achar passa calado».
    """
    return int(banco(con).valor(
        """SELECT count(*) FROM cx_protocolos p
            WHERE p.situacao = 'ABERTO'
              AND NOT EXISTS (SELECT 1 FROM cx_protocolo_atos a
                               WHERE a.protocolo_id = p.id)"""))

def _tem_coluna(con, tabela: str, coluna: str) -> bool:
    """A coluna existe nesta base? So le — bases antigas podem nao ter migrado."""
    return banco(con).tem_coluna(tabela, coluna)


def prenotacao_por_id(con, ri_protocolo_id: int) -> dict | None:
    """A prenotacao do RI pelo id interno. So le. Nao inventa."""
    if not _tem_tabela(con, "ri_protocolos"):
        return None
    return banco(con).um(
        """SELECT id, numero, livro, situacao, apresentante, natureza_titulo,
                  matricula_id, matricula_numero, data_prenotacao
             FROM ri_protocolos WHERE id = %s""",
        (int(ri_protocolo_id),))


def _tem_tabela(con, nome: str) -> bool:
    return banco(con).tem_tabela(nome)


def prenotacoes_abertas(con, *, limite: int = 80,
                        busca: str | None = None) -> list[dict]:
    """Prenotacoes do Livro 1 para o balcao escolher o vinculo. So le.

    A lista e humana: o escrevente aponta a prenotacao; o sistema nao junta
    por nome do interessado nem por coincidencia de numero do caixa.
    """
    if not _tem_tabela(con, "ri_protocolos"):
        return []
    # A busca não liga para maiúscula (ILIKE), como o LIKE do SQLite não
    # ligava; e o termo vai como parâmetro — nunca dentro do texto do SQL.
    onde = ["situacao = 'ABERTO'"]
    params: dict = {"limite": int(limite)}
    termo = (busca or "").strip()
    if termo:
        onde.append(
            "(numero::text ILIKE %(termo)s OR apresentante ILIKE %(termo)s "
            "OR matricula_numero::text ILIKE %(termo)s "
            "OR natureza_titulo ILIKE %(termo)s)")
        params["termo"] = f"%{termo}%"
    return banco(con).ler(
        f"""SELECT id, numero, livro, situacao, apresentante, natureza_titulo,
                   matricula_id, matricula_numero, data_prenotacao
              FROM ri_protocolos
             WHERE {' AND '.join(onde)}
             ORDER BY numero DESC
             LIMIT %(limite)s""", params)


def vincular_ri(con, protocolo_id: int,
                ri_protocolo_id: int) -> dict:
    """Grava a ponte cx_protocolos.ri_protocolo_id -> ri_protocolos. ESCREVE.

    O vinculo so nasce de escolha humana (ou de evidencia ja gravada em outro
    lugar da casa). Aqui a prenotacao tem de existir; a matricula so entra se
    a propria prenotacao ja trouxer matricula_id — nao se inventa matrícula
    a partir do texto.
    """
    bd = banco(con)
    if not _tem_coluna(bd, "cx_protocolos", "ri_protocolo_id"):
        raise ProtocoloError(
            "Esta base ainda nao tem a coluna ri_protocolo_id no protocolo "
            "geral. Atualize o esquema do caixa antes de vincular.")
    p = _protocolo(bd, protocolo_id)
    prenot = prenotacao_por_id(bd, ri_protocolo_id)
    if not prenot:
        raise ProtocoloError(
            f"Nao achei a prenotacao id {ri_protocolo_id}. Confira o numero "
            f"no Livro 1 antes de vincular.")

    matricula_id = prenot.get("matricula_id")
    tem_mat = _tem_coluna(bd, "cx_protocolos", "ri_matricula_id")
    if tem_mat:
        bd.escrever(
            """UPDATE cx_protocolos
                  SET ri_protocolo_id = %s, ri_matricula_id = %s
                WHERE id = %s""",
            (int(ri_protocolo_id),
             int(matricula_id) if matricula_id else None,
             int(protocolo_id)))
    else:
        bd.escrever(
            """UPDATE cx_protocolos SET ri_protocolo_id = %s WHERE id = %s""",
            (int(ri_protocolo_id), int(protocolo_id)))
    return {
        "protocolo_id": int(protocolo_id),
        "protocolo_numero": p["numero"],
        "ri_protocolo_id": int(ri_protocolo_id),
        "prenotacao_numero": prenot["numero"],
        "prenotacao_livro": prenot.get("livro"),
        "ri_matricula_id": int(matricula_id) if matricula_id else None,
    }


def desvincular_ri(con, protocolo_id: int) -> dict:
    """Tira a ponte com a prenotacao. ESCREVE.

    Desvincular nao apaga a prenotacao nem o protocolo: so desfaz a ligacao
    que o balcao tinha apontado. Erro se conserta a vista.
    """
    bd = banco(con)
    p = _protocolo(bd, protocolo_id)
    anterior = p.get("ri_protocolo_id")
    if _tem_coluna(bd, "cx_protocolos", "ri_matricula_id"):
        bd.escrever(
            """UPDATE cx_protocolos
                  SET ri_protocolo_id = NULL, ri_matricula_id = NULL
                WHERE id = %s""", (int(protocolo_id),))
    else:
        bd.escrever(
            """UPDATE cx_protocolos SET ri_protocolo_id = NULL WHERE id = %s""",
            (int(protocolo_id),))
    return {
        "protocolo_id": int(protocolo_id),
        "protocolo_numero": p["numero"],
        "ri_protocolo_id_anterior": anterior,
    }


def backfill_por_deposito(con, *, dry_run: bool = True) -> dict:
    """Propaga ri_protocolo_id do deposito para o protocolo de caixa. So evidencia.

    Unico caminho seguro automatico: o deposito ja aponta para a prenotacao
    (`cx_depositos.ri_protocolo_id`) E para o protocolo de caixa
    (`cx_depositos.protocolo_id`), e o protocolo ainda esta sem a ponte.
    Nao junta por interessado, numero ou assunto.
    """
    bd = banco(con)
    if not _tem_coluna(bd, "cx_protocolos", "ri_protocolo_id"):
        return {"candidatos": 0, "aplicados": 0, "dry_run": dry_run,
                "motivo": "coluna ausente"}
    if not _tem_coluna(bd, "cx_depositos", "ri_protocolo_id"):
        return {"candidatos": 0, "aplicados": 0, "dry_run": dry_run,
                "motivo": "deposito sem coluna"}
    # ORDER BY: sem ele o PostgreSQL devolve em qualquer ordem, e o relatório
    # do backfill mudaria de uma rodada para outra.
    rows = bd.ler(
        """SELECT d.id AS deposito_id, d.protocolo_id, d.ri_protocolo_id,
                  c.ri_protocolo_id AS cx_ri
             FROM cx_depositos d
             JOIN cx_protocolos c ON c.id = d.protocolo_id
            WHERE d.ri_protocolo_id IS NOT NULL
              AND d.protocolo_id IS NOT NULL
              AND c.ri_protocolo_id IS NULL
            ORDER BY d.id""")
    aplicados = 0
    detalhes = []
    for r in rows:
        item = {
            "deposito_id": r["deposito_id"],
            "protocolo_id": r["protocolo_id"],
            "ri_protocolo_id": r["ri_protocolo_id"],
        }
        if not dry_run:
            feito = vincular_ri(bd, int(r["protocolo_id"]),
                                int(r["ri_protocolo_id"]))
            item["prenotacao_numero"] = feito["prenotacao_numero"]
            aplicados += 1
        detalhes.append(item)
    return {
        "candidatos": len(rows),
        "aplicados": aplicados,
        "dry_run": dry_run,
        "detalhes": detalhes,
    }


# ------------------------------------------- as unidades do item do protocolo
#
# «a prenotacao 11571 e o protocolo 2026.09.23 nao estao permitindo que eu use
#  um selo de averbacao para o ato que preciso, ainda que conste no protocolo
#  5 atos de averbacao sem valor» — o oficial, 15/09/2026
#
# O item do protocolo tem QUANTIDADE, e ela se gasta **por unidade**. Até aqui
# o sistema marcava `usado_em` na linha inteira depois do primeiro ato: o item
# «De ato sem valor declarado × 5» do protocolo dele saiu da tela assim que a
# AV-04 foi lavrada, e as outras quatro averbações ficaram sem item.
#
# MEDIDO NA PRODUÇÃO NO MESMO DIA: **4 itens** com quantidade > 1 já marcados,
# e **83 unidades perdidas** — uma delas de quantidade **66**, o arquivamento
# do RTD/RCPJ, consumida por um ato só.
#
# E A REGRA DA CASA JÁ DIZIA ISSO, em `CLAUDE.md`: «a conta é por unidade — o
# protocolo 2026.08.103 abriu um item 13.18 com quantidade 10, e saíram 10
# selos». O que faltava era o contador.


def _quantidade(item) -> int:
    """Quantas unidades o item tem. Um item sem quantidade vale uma."""
    try:
        n = int(item["quantidade"])
    except (TypeError, ValueError, KeyError, IndexError):
        return 1
    return n if n > 0 else 1


def _usadas(item) -> int:
    """Quantas já se gastaram. Coluna nova: em banco antigo vem NULL.

    **`usado_em` PREENCHIDO COM `quantidade_usada` VAZIO É O ITEM ANTIGO**,
    marcado antes de existir o contador — ele conta como UMA unidade gasta, e
    não como o item inteiro. É isso que devolve ao oficial as 83 unidades que
    tinham sumido, sem apagar o rastro de quem consumiu a primeira.
    """
    try:
        bruto = item["quantidade_usada"]
    except (KeyError, IndexError):
        bruto = None
    if bruto is None:
        try:
            return 1 if str(item["usado_em"] or "").strip() else 0
        except (KeyError, IndexError):
            return 0
    try:
        return max(0, int(bruto))
    except (TypeError, ValueError):
        return 0


def saldo_do_item(item) -> int:
    """Quantas unidades ainda podem ser apontadas a um ato. Só calcula."""
    return max(0, _quantidade(item) - _usadas(item))


def itens_disponiveis(con, protocolo_id) -> list[dict]:
    """Os itens do protocolo com saldo, já com `saldo` dentro. Só LÊ.

    **A LISTA É POR SALDO, E NÃO POR `usado_em IS NULL`** — era essa condição
    que fazia o item de cinco averbações desaparecer depois da primeira.
    """
    if protocolo_id is None or not str(protocolo_id).strip().isdigit():
        return []
    saida = []
    for r in banco(con).ler(
            """SELECT * FROM cx_protocolo_atos
                WHERE protocolo_id = %s
                  AND codigo_ato IS NOT NULL AND btrim(codigo_ato) <> ''
                ORDER BY id""", (int(protocolo_id),)):
        sobra = saldo_do_item(r)
        if sobra > 0:
            saida.append(r | {"saldo": sobra, "quantidade_usada": _usadas(r)})
    return saida


def consumir_item(con, item_id: int, *, ato_id: int,
                  tabela: str, agora: str, quantas: int = 1,
                  origem: str = "CONSUMO", quem: str | None = None) -> int:
    """Gasta unidades de um item e devolve quantas foram. ESCREVE.

    `usado_em` E `usado_por_ato_id` GUARDAM O PRIMEIRO, e não o último: eles
    são o rastro de quando o item começou a ser consumido, e a ficha do
    protocolo os mostra. Sobrescrevê-los a cada ato faria a data andar e o
    primeiro ato sumir do rastro.

    **NÃO GASTA MAIS DO QUE HÁ.** Pedir três de um item com saldo dois gasta
    dois e devolve dois — quem chama decide o que fazer com a diferença; e
    negativo em contador de unidade é o tipo de erro que só aparece meses
    depois, quando alguém soma.
    """
    bd = banco(con)
    # FOR UPDATE: o saldo é lido e gravado na mesma transação, com a linha
    # presa — dois atos lavrados ao mesmo tempo não gastam a mesma unidade.
    bd._escrita()
    linha = bd.um("SELECT * FROM cx_protocolo_atos WHERE id = %s FOR UPDATE",
                  (int(item_id),))
    if not linha:
        return 0
    sobra = saldo_do_item(linha)
    gastar = max(0, min(int(quantas or 0), sobra))
    if not gastar:
        return 0
    usadas = _usadas(linha) + gastar
    # A última unidade fecha o item — e é aí que `usado_em` passa a querer
    # dizer «acabou», que é o que a ficha do protocolo já lê.
    fechou = usadas >= _quantidade(linha)
    bd.escrever(
        """UPDATE cx_protocolo_atos
              SET quantidade_usada = %s,
                  usado_em = CASE WHEN %s THEN coalesce(usado_em, %s) ELSE usado_em END,
                  usado_por_ato_id = coalesce(usado_por_ato_id, %s),
                  usado_por_tabela = coalesce(usado_por_tabela, %s)
            WHERE id = %s""",
        (usadas, fechou, agora, int(ato_id), tabela, int(item_id)))
    # O RASTRO DE CADA ATO, E NÃO SÓ DO PRIMEIRO (LX16, 19/10/2026). A trava
    # do selo pergunta «este ato está ligado a que item?», e `usado_por_ato_id`
    # só guarda quem abriu o item: no item de cinco averbações, a segunda em
    # diante ficaria sem protocolo aos olhos da trava, e sem selo.
    _anotar_item_do_ato(bd, linha, tabela=tabela, ato_id=ato_id,
                        unidades=gastar, origem=origem, agora=agora, quem=quem)
    return gastar


def devolver_item(con, item_id: int, *,
                  quantas: int = 1) -> int:
    """Devolve ao item as unidades que um ato desfeito havia gasto. ESCREVE.

    NASCEU DA ORDEM DO OFICIAL EM 16/09/2026: «selo recusado suspende ato
    (fica salvo como minuta para lavrar de novo)». O ato suspenso ja tinha
    consumido a unidade do protocolo — e se ela nao voltasse, o cliente teria
    pago cinco averbacoes e o balcao so conseguiria lavrar quatro.

    **ELA E O ESPELHO DE `consumir_item`, E MORA AQUI PELO MESMO MOTIVO:** a
    regra do saldo e uma so. Escrever a devolucao na rota daria duas versoes
    da conta que decide quantas averbacoes o cliente ainda tem.

    NUNCA DEVOLVE MAIS DO QUE FOI GASTO — `quantidade_usada` nao desce
    abaixo de zero. E quando o consumo zera, o rastro de quem abriu o item
    sai junto: item sem unidade gasta com `usado_em` preenchido e o carimbo
    que mente, e `_usadas` o leria como uma unidade gasta.

    Devolve quantas unidades de fato voltaram.
    """
    bd = banco(con)
    bd._escrita()
    item = bd.um("SELECT * FROM cx_protocolo_atos WHERE id = %s FOR UPDATE",
                 (int(item_id),))
    if item is None:
        return 0
    usadas = _usadas(item)
    voltam = max(0, min(int(quantas or 0), usadas))
    if not voltam:
        return 0
    fica = usadas - voltam
    zerou = (fica == 0)
    bd.escrever(
        """UPDATE cx_protocolo_atos
              SET quantidade_usada = %(fica)s,
                  usado_em = CASE WHEN %(zerou)s THEN NULL ELSE usado_em END,
                  usado_por_ato_id = CASE WHEN %(zerou)s THEN NULL
                                          ELSE usado_por_ato_id END,
                  usado_por_tabela = CASE WHEN %(zerou)s THEN NULL
                                          ELSE usado_por_tabela END
            WHERE id = %(id)s""",
        {"fica": fica, "zerou": zerou, "id": int(item_id)})
    return voltam


def soltar_itens_do_ato(con, tabela: str, ato_id: int) -> int:
    """Devolve ao protocolo os itens marcados para um ato cancelado. ESCREVE.

    O ESPELHO DA MARCA DAS TELAS — `atribuicoes_web.
    _marcar_itens_do_protocolo_como_usados`, que liga o item ao ato ANTES do
    selo, e é por ela que a trava do selo acha o item pago daquele ato. Quando
    o selo não saía e a certidão era cancelada, a marca ficava: o item seguia
    «usado» por uma certidão que não existe, e o pedido seguinte do mesmo
    protocolo não o achava — a certidão do RTD saía EMITIDA, SEM SELO e sem
    aviso (LT05; CN-MA art. 130, § 2º).

    Só solta a marca inteira, a que não conta unidade (`quantidade_usada`
    vazio ou zero); o consumo por unidade tem o seu espelho, `devolver_item`.
    Presos na ordem do id, como o resto do caixa. Devolve quantos voltaram.
    """
    bd = banco(con)
    bd._escrita()
    presos = [int(r["id"]) for r in bd.ler(
        """SELECT id FROM cx_protocolo_atos
            WHERE usado_por_tabela = %s AND usado_por_ato_id = %s
              AND coalesce(quantidade_usada, 0) = 0
            ORDER BY id FOR UPDATE""", (str(tabela), int(ato_id)))]
    if presos:
        bd.escrever(
            """UPDATE cx_protocolo_atos
                  SET usado_em = NULL, usado_por_ato_id = NULL, usado_por_tabela = NULL
                WHERE id = ANY(%s)""", (presos,))
    return len(presos)


# ------------------------------------------- a cobertura do selo (LX16)
#
# «os selos pagos precisam estar sempre vinculados a um protocolo geral e à
#  confirmação da entrada de um dinheiro» — o oficial, 19/10/2026
#
# O CAIXA RESPONDE, O SELO PERGUNTA. A trava mora em `ato_selado.obter_selo`,
# o ponto por onde todo selo passa; o que ela pergunta — «este ato tem item de
# protocolo? o item foi pago? o Protesto diferiu?» — é conta do caixa, e mora
# aqui para haver UMA régua do que é «pago». Escrita na trava, ela divergiria
# da ficha do protocolo no primeiro conserto.

#: De onde veio o rastro em `cx_item_do_ato`. `CONSUMO` é a tela do ato que
#: gastou a unidade (RTD, RI, apostila); `QUADRO` é o escrevente que ligou o
#: ato ao item no quadro «Para selar este ato falta»; `SELO` é a própria
#: trava, que gasta UMA UNIDADE POR SELO quando acha o item no protocolo em
#: atendimento — a conta da casa é por unidade («item 13.18 com quantidade 10,
#: e saíram 10 selos»).
ORIGEM_CONSUMO = "CONSUMO"
ORIGEM_QUADRO = "QUADRO"
ORIGEM_SELO = "SELO"

#: Onde o emolumento é DIFERIDO por lei, sem dinheiro antes: o Protesto
#: «a posteriori» e os títulos da CRA, em que quem paga é o devedor, no fim.
#: Diferir em qualquer outra atribuição seria selo pago sem pagamento — que é
#: exatamente o que a trava existe para impedir.
ATRIBUICOES_QUE_DIFEREM = frozenset({"PROTESTO"})
TABELAS_QUE_DIFEREM = frozenset({"pt_atos"})

SCHEMA_COBERTURA = """
CREATE TABLE IF NOT EXISTS cx_item_do_ato (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    item_id bigint NOT NULL,
    protocolo_id bigint NOT NULL,
    tabela TEXT NOT NULL,
    ato_id bigint NOT NULL,
    unidades integer NOT NULL DEFAULT 0,
    origem TEXT NOT NULL DEFAULT 'CONSUMO',
    criado_em TEXT NOT NULL,
    criado_por TEXT,
    UNIQUE (tabela, ato_id, item_id, origem)
);
CREATE INDEX IF NOT EXISTS ix_cx_item_do_ato_item ON cx_item_do_ato (item_id);
CREATE TABLE IF NOT EXISTS cx_atendimento (
    usuario TEXT PRIMARY KEY,
    protocolo_id bigint NOT NULL,
    desde TEXT NOT NULL
)
"""

#: As N linhas de 1 de uma divisão guardam aqui o id da primeira delas
#: (`caixa_web`, «N linhas de 1, uma para cada ato»).
COLUNA_DA_DIVISAO = "dividido_de"

# O diferimento é do ITEM, e não do protocolo: um protocolo do Protesto pode
# ter a certidão paga no balcão e o protesto «a posteriori» no mesmo papel.
COLUNAS_DO_DIFERIMENTO = ("diferido_quem", "diferido_quando",
                          "diferido_motivo", "diferido_em", "diferido_por")


def init_cobertura_schema(con) -> None:
    """O rastro ato↔item, o protocolo em atendimento e o diferimento.

    Idempotente, como o resto. Vem DEPOIS do esquema do caixa: as colunas do
    diferimento entram em `cx_protocolo_atos`.
    """
    bd = banco(con)
    for comando in SCHEMA_COBERTURA.split(";\n"):
        if comando.strip():
            bd.escrever(comando)
    for coluna in COLUNAS_DO_DIFERIMENTO:
        if not bd.tem_coluna("cx_protocolo_atos", coluna):
            bd.escrever(f"ALTER TABLE cx_protocolo_atos ADD COLUMN {coluna} TEXT")
    # A ORIGEM DA LINHA DIVIDIDA (27/11/2026): as N linhas de 1 de uma divisão
    # guardam o id da primeira delas. Vazia nas linhas de sempre e nas de «uma
    # linha com N», que seguem exatamente como antes.
    if not bd.tem_coluna("cx_protocolo_atos", COLUNA_DA_DIVISAO):
        bd.escrever(f"ALTER TABLE cx_protocolo_atos ADD COLUMN {COLUNA_DA_DIVISAO} bigint")


def _anotar_item_do_ato(bd: Banco, item, *, tabela: str, ato_id: int,
                        unidades: int, origem: str, agora: str,
                        quem: str | None) -> None:
    """Grava que este ato gastou unidades deste item. ESCREVE.

    Banco montado à mão (há testes assim) não tem a tabela, e o consumo vale
    do mesmo jeito: o rastro é a mais, não a condição do consumo.
    """
    if not bd.tem_tabela("cx_item_do_ato"):
        return
    bd.escrever(
        """INSERT INTO cx_item_do_ato
               (item_id, protocolo_id, tabela, ato_id, unidades, origem,
                criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (tabela, ato_id, item_id, origem)
           DO UPDATE SET unidades = cx_item_do_ato.unidades + EXCLUDED.unidades""",
        (int(item["id"]), int(item["protocolo_id"]), str(tabela), int(ato_id),
         int(unidades), str(origem or ORIGEM_CONSUMO), agora, quem))


def itens_do_ato(con, tabela: str, ato_id: int) -> list[dict]:
    """Os itens de protocolo a que este ato já está ligado. Só LÊ.

    Ligado é: a tela do ato gastou a unidade (`cx_item_do_ato`, ou o rastro
    antigo `usado_por_*`, que guarda só o primeiro ato) ou o escrevente ligou
    no quadro. **O que a própria trava gastou (`SELO`) não conta aqui** — ali
    a conta é por selo, e contar o item como «já ligado» deixaria a segunda
    folha autenticada sair sem gastar a segunda unidade.
    """
    bd = banco(con)
    if not bd.tem_tabela("cx_protocolo_atos"):
        return []
    if bd.tem_tabela("cx_item_do_ato"):
        extra = """ OR i.id IN (SELECT v.item_id FROM cx_item_do_ato v
                                 WHERE v.tabela = %(t)s AND v.ato_id = %(a)s
                                   AND v.origem <> %(selo)s)"""
        # O RASTRO ANTIGO TAMBÉM NÃO VALE QUANDO QUEM O ESCREVEU FOI A
        # TRAVA (LX22A3, 20/10/2026). `consumir_item` grava `usado_por_*`
        # em todo consumo, inclusive no do selo: a primeira folha
        # autenticada deixava o item «ligado» por ali, e a segunda saía por
        # ele sem gastar a segunda unidade — duas folhas, dois selos, uma
        # unidade paga.
        antigo = """ AND NOT EXISTS (SELECT 1 FROM cx_item_do_ato s
                                      WHERE s.item_id = i.id AND s.tabela = %(t)s
                                        AND s.ato_id = %(a)s
                                        AND s.origem = %(selo)s)"""
    else:
        extra = antigo = ""
    return bd.ler(
        f"""SELECT i.*, p.numero AS protocolo_numero,
                   p.situacao AS protocolo_situacao,
                   p.atribuicao AS protocolo_atribuicao
              FROM cx_protocolo_atos i
              JOIN cx_protocolos p ON p.id = i.protocolo_id
             WHERE (i.usado_por_tabela = %(t)s AND i.usado_por_ato_id = %(a)s{antigo}){extra}
             ORDER BY i.id""",
        {"t": str(tabela), "a": int(ato_id), "selo": ORIGEM_SELO})


def item_do_protocolo(con, item_id: int) -> dict | None:
    """Um item do protocolo, com o número e a situação do protocolo. Só LÊ."""
    return banco(con).um(
        """SELECT i.*, p.numero AS protocolo_numero,
                  p.situacao AS protocolo_situacao,
                  p.atribuicao AS protocolo_atribuicao
             FROM cx_protocolo_atos i
             JOIN cx_protocolos p ON p.id = i.protocolo_id
            WHERE i.id = %s""", (int(item_id),))


def _sim(valor) -> bool:
    try:
        return bool(int(valor or 0))
    except (TypeError, ValueError):
        return str(valor or "").strip().lower() in ("true", "sim", "s")


def item_pago(linha) -> bool:
    """O item tem registro de que foi pago? Só calcula.

    Quitado item a item (`quitado`), protocolo inteiro pago (a situação que o
    caixa deduz dos itens — e a que veio do E-Ofício já assim) ou item
    GRATUITO, em que não há o que pagar. O item quitado pelo depósito prévio
    também fica `quitado` — ver `caixa_depositos.pagar_item`.
    """
    return (_sim(linha.get("quitado"))
            or str(linha.get("protocolo_situacao") or "").upper() == "PAGO"
            or _sim(linha.get("gratuito")))


#: A forma de pagamento do lançamento que quita um item sem dinheiro.
FORMA_GRATUITA = "GRATUITO"


def item_gratuito(linha, con=None) -> bool:
    """O item é gratuito — não há dinheiro nele? Só LÊ.

    `item_pago` conta o gratuito como «pago» (não há o que receber), e é certo
    para a ficha do protocolo. Para o SELO não é (28/10/2026, o oficial: «evitar
    que item gratuito pague selo pago»): item gratuito só cobre selo isento.

    SÃO DUAS MARCAS, E A SEGUNDA É A DO BALCÃO. O item tem `gratuito`; mas
    quitar «em lote» com a forma «Ato gratuito» grava a gratuidade só no
    LANÇAMENTO (`cx_lancamentos.forma_pagamento = 'GRATUITO'`) e deixa
    `gratuito = 0` no item. Medido no protocolo 2026.10.121 (INCRA,
    28/10/2026): oito itens quitados assim, e o selo da AV-9/2 saiu pago
    «coberto» por um deles. Com `con`, a forma do lançamento também conta.
    """
    if _sim(linha.get("gratuito")):
        return True
    forma = linha.get("lancamento_forma")
    if forma is None and con is not None and linha.get("lancamento_id"):
        bd = banco(con)
        if bd.tem_tabela("cx_lancamentos"):
            forma = bd.valor("SELECT forma_pagamento FROM cx_lancamentos WHERE id = %s",
                             (int(linha["lancamento_id"]),))
    return str(forma or "").strip().upper() == FORMA_GRATUITA


def item_cobrado(linha, con=None) -> bool:
    """O item foi cobrado — há dinheiro registrado nele? Só LÊ.

    É o pago que não é gratuito (nas duas marcas de `item_gratuito`). Ligado a
    ato ISENTO, quer dizer que o cliente pagou por um ato que não se paga."""
    return item_pago(linha) and not item_gratuito(linha, con)


def item_diferido(linha) -> bool:
    """O item tem o registro do diferimento — quem paga e quando? Só calcula."""
    return bool(str(linha.get("diferido_quem") or "").strip()
                and str(linha.get("diferido_quando") or "").strip())


def registrar_diferimento(con, item_id: int, *, quem_paga: str, quando: str,
                          motivo: str, por: str | None, agora: str) -> dict:
    """O emolumento que a lei manda pagar DEPOIS: quem paga e quando. ESCREVE.

    Só do Protesto («a posteriori» e títulos da CRA). Não é desconto nem
    gratuidade: o valor continua devido, e o item continua aparecendo como
    não quitado na ficha do protocolo até o devedor pagar.
    """
    bd = banco(con)
    linha = item_do_protocolo(bd, item_id)
    if not linha:
        raise ProtocoloError("Não achei este item do protocolo.")
    if str(linha["protocolo_atribuicao"] or "").upper() not in ATRIBUICOES_QUE_DIFEREM:
        raise ProtocoloError(
            "Só o Protesto difere o emolumento (a posteriori e títulos da "
            "CRA). Nas outras atribuições o selo pago espera o pagamento.")
    quem_paga = str(quem_paga or "").strip()
    if len(quem_paga) < 3:
        raise ProtocoloError("Diga quem vai pagar (o devedor, o banco...).")
    try:
        dia = date.fromisoformat(str(quando or "").strip()[:10])
    except ValueError:
        raise ProtocoloError("Diga quando o pagamento vence (uma data).") from None
    motivo = str(motivo or "").strip()
    if len(motivo) < MINIMO_DO_MOTIVO:
        raise ProtocoloError(
            "Escreva o fundamento do diferimento (a posteriori, CRA...), "
            "com pelo menos dez letras.")
    bd.escrever(
        """UPDATE cx_protocolo_atos
              SET diferido_quem = %s, diferido_quando = %s, diferido_motivo = %s,
                  diferido_em = %s, diferido_por = %s
            WHERE id = %s""",
        (quem_paga, dia.isoformat(), motivo, agora, por, int(item_id)))
    return {"item_id": int(item_id), "quem": quem_paga, "quando": dia.isoformat()}


def atualizar_situacao(con, protocolo_id: int) -> str:
    """Regrava a situação do protocolo pelos itens. ESCREVE.

    Protocolo encerrado (ENTREGUE/CANCELADO) não se move — é a mesma guarda de
    `caixa_web._atualizar_situacao`.
    """
    bd = banco(con)
    atual = bd.um("SELECT situacao FROM cx_protocolos WHERE id = %s",
                  (int(protocolo_id),))
    if not atual or esta_encerrado(atual["situacao"]):
        return str((atual or {}).get("situacao") or "")
    nova = situacao_pelos_itens(bd, protocolo_id)
    bd.escrever(
        "UPDATE cx_protocolos SET situacao = %s, finalizado = %s WHERE id = %s",
        (nova, 1 if nova == "PAGO" else 0, int(protocolo_id)))
    return nova


# O PROTOCOLO EM ATENDIMENTO — o escrevente diz UMA VEZ «estou atendendo o
# 2026.10.15», e todo selo pago que ele tirar a seguir procura o item ali.
#
#   Sem isto, cada tela que sela precisaria de um campo de protocolo, e o
#   reconhecimento de firma — metade dos selos da casa — desfaz o ato quando
#   o selo não sai: não haveria «depois» para ligar o ato ao item. O item é
#   achado pelo CÓDIGO da tabela (o item 13.1 paga o selo do 13.1, e não o do
#   14.5.1); o envelope sem código só usa o item se ele for o único com saldo.


def _usuario(usuario) -> str:
    return " ".join(str(usuario or "").split()).upper()


def atender(con, *, usuario: str, protocolo, agora: str) -> dict:
    """Marca o protocolo que este escrevente está atendendo. ESCREVE.

    `protocolo` é o número (`2026.10.15`) ou o id. Protocolo encerrado não se
    atende: o atendimento terminou.
    """
    bd = banco(con)
    quem = _usuario(usuario)
    if not quem:
        raise ProtocoloError("Entre com o seu usuário para atender um protocolo.")
    bruto = str(protocolo or "").strip()
    p = bd.um("SELECT id, numero, situacao FROM cx_protocolos WHERE numero = %s "
              "ORDER BY id LIMIT 1", (bruto,))
    if not p and bruto.isdigit():
        p = bd.um("SELECT id, numero, situacao FROM cx_protocolos WHERE id = %s",
                  (int(bruto),))
    if not p:
        raise ProtocoloError(
            f"Não achei o protocolo «{bruto}». Confira o número no papel do "
            f"balcão (ano.mês.número) ou abra um protocolo novo no caixa.")
    if esta_encerrado(p["situacao"]):
        raise ProtocoloError(
            f"O protocolo {p['numero']} já foi encerrado ({p['situacao']}). "
            f"Abra um protocolo novo para este atendimento.")
    bd.escrever(
        """INSERT INTO cx_atendimento (usuario, protocolo_id, desde)
           VALUES (%s, %s, %s)
           ON CONFLICT (usuario) DO UPDATE
              SET protocolo_id = EXCLUDED.protocolo_id, desde = EXCLUDED.desde""",
        (quem, int(p["id"]), agora))
    return {"protocolo_id": int(p["id"]), "numero": p["numero"]}


def em_atendimento(con, usuario) -> dict | None:
    """O protocolo que este escrevente está atendendo, ou None. Só LÊ."""
    bd = banco(con)
    quem = _usuario(usuario)
    if not quem or not bd.tem_tabela("cx_atendimento"):
        return None
    return bd.um(
        """SELECT p.*, a.desde AS atendendo_desde
             FROM cx_atendimento a JOIN cx_protocolos p ON p.id = a.protocolo_id
            WHERE a.usuario = %s""", (quem,))


def encerrar_atendimento(con, usuario) -> None:
    """Tira o protocolo em atendimento deste escrevente. ESCREVE."""
    banco(con).escrever("DELETE FROM cx_atendimento WHERE usuario = %s",
                        (_usuario(usuario),))


#: HOTFIX R-8/3359 (27/10/2026): itens do TJMA cobrados no caixa por FAIXA de
#: valor (16.45.1 ... 16.45.N), mas que o selador do TJ so conhece pelo item
#: (16.45). Mandar "16.45.33" ao TJ da «Nao foi encontrado um ato para o
#: codigo informado». Lista fechada: so entra item medido.
#:
#: O 17.1 E O 17.4 DO PROTESTO ENTRARAM EM 29/10/2026, pela mesma medicao: o
#: aparelho recusou o 17.1.7 e o 17.4.5 com a mesma frase (ato 4127, titulo
#: 1353, reservas estornadas 2 vezes cada), e o E-Oficio mandava o item — 17.1
#: em 70 selos de protesto, 17.4 em 190 de pagamento e retirada —, com o valor
#: do titulo no envelope. Quem decide quando a faixa vira o item no selo do
#: Protesto e `protesto_selo_previo.codigo_para_o_selo`.
#:
#: O 16.9 DO RI ENTROU EM 15/12/2026 (T082): no R-07 o selo mandou o
#: subitem 16.9.30 como `codigoTipoAto`, e o TJMA recusou com a mesma frase.
#: O TJ so conhece o item 16.9 e acha a faixa pela base de calculo
#: (`ato_selado._FAIXA_DO_ITEM_DO_RI` ja tem o 16.9). O 16.3, o 16.11 e o
#: 16.16 ficam de fora ate confirmacao propria.
CODIGOS_TJ_DE_FAIXA = frozenset({"16.45", "17.1", "17.4", "16.9"})


def subitem_da_faixa(codigo) -> str | None:
    """"16.45.33" -> "16.45" quando o pai e item de faixa; senao None. So calcula."""
    cod = str(codigo or "").strip()
    pai, _, faixa = cod.rpartition(".")
    if pai in CODIGOS_TJ_DE_FAIXA and faixa.isdigit():
        return pai
    return None


# «N LINHAS DE 1, UMA PARA CADA ATO» — T023, pedido da operadora em 27/11/2026.
#
# O mesmo «item × N» quer dizer coisas diferentes conforme a atribuição: no RI
# são N atos, cada um gastando uma unidade do saldo; nas atribuições de folhas
# (RTD, RCPJ, Protesto, certidões) é UM ato com N folhas, e o primeiro ato
# marca a linha inteira; na autenticação de cópia são N selos. Uma linha de
# quantidade 1 funciona igual em todas as telas de lavrar, e por isso o balcão
# passa a escolher, ao acrescentar, se quer «uma linha com N» (como sempre) ou
# «N linhas de 1». NENHUMA REGRA MUDA: a escolha só acrescenta linhas.
#
# A DIVISÃO É RECUSADA quando mudaria o total ou contrariaria uma regra que já
# existe, mesmo com o total igual. Na dúvida, não se divide (decisão do
# titular): a recusa diz o porquê e manda lançar «uma linha com N».

#: O máximo de linhas de uma divisão (decisão do titular, 27/11/2026).
LIMITE_DE_LINHAS_DA_DIVISAO = 50

_FOLHA_ACRESCIDA = ("é folha acrescida: a quantidade são as folhas de UMA "
                    "certidão, e cada linha iria para um ato")

#: Os itens em que a quantidade tem regra própria, com a regra que a divisão
#: contrariaria. A lista das folhas acrescidas é a de
#: `ato_selado.ITEM_DA_FOLHA_ACRESCIDA_DO_RI`, `notas_certidao.
#: ITEM_FOLHA_ACRESCIDA` e `emolumentos.CODIGOS_ALIAS_CERTIDAO_RCPN` (14.5.2);
#: o teste confere que ela não se desencontra delas.
ITENS_QUE_NAO_SE_DIVIDEM: dict[str, str] = {
    # Correção do oficial de 11/09/2026 (`atribuicoes_web.
    # CODIGO_TJ_AUTENTICACAO_COPIA`): na autenticação, N no item já são N selos.
    "13.18": ("é autenticação de cópia: nela a quantidade já são selos "
              "(«13.18 × N» sai em N selos)"),
    # Decisão do oficial de 19/11/2026 (`ato_selado.TIPOS_DO_RI_COM_DOIS_SELOS`):
    # a certidão de ônus leva dois 16.24.4 num papel só, e o segundo só se cobre
    # com o seu próprio item.
    "16.24.4": ("é a certidão do RI: a de ônus leva dois 16.24.4 num papel só, "
                "e o segundo se cobre com o próprio item"),
    "16.24.4.1": _FOLHA_ACRESCIDA,
    "16.24.2": _FOLHA_ACRESCIDA,
    "13.12.3": _FOLHA_ACRESCIDA,
    "14.5.2": _FOLHA_ACRESCIDA,
}

#: Os itens com teto («limitado ao valor máximo»), que a tabela importada do
#: E-Ofício traz com a descrição cortada e por isso não se acham pelo texto.
#: O 16.5 é o do loteamento (o do vídeo da operadora). O 16.45 é o registro de
#: garantia, com o teto do art. 37 (`emolumentos.ITENS_DE_GARANTIA_REAL`).
ITENS_COM_TETO = frozenset({"16.5", "16.45"})

#: O teto escrito na descrição, quando ela vem inteira (sem acento).
_TEXTO_DE_TETO = re.compile(r"\b(limitad[oa]s?|valor maximo|teto)\b")


def _sem_acento(texto) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or "").lower())
                   if unicodedata.category(c) != "Mn")


def por_que_nao_dividir(de_um: dict, de_n: dict, quantas: int) -> str | None:
    """Por que este item NÃO se divide em `quantas` linhas de 1 — ou None,
    quando pode. Só calcula.

    `de_um` e `de_n` são o mesmo item calculado por `emolumentos.calcular_item`
    com quantidade 1 e com quantidade `quantas`. A frase que volta completa
    «Não dá para dividir: …» e é a que a tela mostra.
    """
    from caixa_schema import centavos
    quantas = int(quantas or 0)
    if quantas > LIMITE_DE_LINHAS_DA_DIVISAO:
        return (f"a divisão vai até {LIMITE_DE_LINHAS_DA_DIVISAO} linhas, e "
                f"pediu-se {quantas}")
    codigo = str(de_n.get("codigo_tj") or de_um.get("codigo_tj") or "").strip()
    regra = ITENS_QUE_NAO_SE_DIVIDEM.get(codigo)
    if regra:
        return f"o item {codigo} {regra}"
    # O 16.31: a quantidade já foi multiplicada pelos imóveis, e a linha «de 1»
    # sairia com a quantidade dos imóveis.
    if int(de_n.get("imoveis") or 1) > 1:
        return ("o item tem a garantia em mais de um imóvel (16.31): a quantidade "
                "já é a dos imóveis")
    # O 16.22.4.1 e os irmãos (base pela metade na 16.9) e as faixas do tribunal
    # (16.45.x, 17.1.x, 17.4.x), que viram o item no selo.
    if str(de_n.get("origem_valor") or "") not in ("TABELA", "FAIXA"):
        return "o preço do item sai de outra faixa, pela metade da base"
    if subitem_da_faixa(codigo) or codigo in CODIGOS_TJ_DE_FAIXA:
        return (f"o item {codigo} é faixa de um item do tribunal, e a faixa vira "
                "o item no selo")
    if (codigo in ITENS_COM_TETO or codigo.rpartition(".")[0] in ITENS_COM_TETO
            or de_n.get("acima_do_teto") or de_um.get("acima_do_teto")
            or _TEXTO_DE_TETO.search(_sem_acento(de_n.get("descricao")))):
        return "este item tem teto: dividido em linhas, o total mudaria"
    if int(de_um.get("quantidade") or 0) != 1:
        return "o item calculado para uma unidade não saiu com quantidade 1"
    # A CONTA TEM DE FECHAR, fundo a fundo: N linhas de 1 somam o mesmo que
    # uma linha com N. Item por faixa ou com base que não feche cai aqui.
    for campo in ("emolumentos", "ferc", "fadep", "femp", "ferrfis", "total"):
        if centavos(de_um.get(campo)) * quantas != centavos(de_n.get(campo)):
            return ("este item tem teto ou faixa: dividido em linhas, o total "
                    "mudaria")
    return None


def divisao_da_linha(linha) -> int | None:
    """De que divisão a linha do protocolo veio, ou None. Só lê a linha.

    None nas linhas de sempre, nas de «uma linha com N» e na linha lida sem a
    coluna (banco montado à mão, consulta que não a pediu).
    """
    try:
        valor = linha[COLUNA_DA_DIVISAO]
    except (KeyError, IndexError, TypeError):
        return None
    return int(valor) if valor not in (None, "") else None


def uma_de_cada_divisao(linhas) -> list:
    """As linhas, com UMA SÓ de cada divisão: a primeira livre. Só filtra.

    Decisão do titular em 27/11/2026: lavrado sem marcar, o ato leva uma linha
    da divisão, e não todas. As linhas que não vieram de divisão passam todas,
    como sempre. `linhas` vem na ordem do id, como todas as leituras do
    protocolo.
    """
    vistas: set[int] = set()
    saida = []
    for linha in linhas:
        grupo = divisao_da_linha(linha)
        if grupo is not None:
            if grupo in vistas:
                continue
            vistas.add(grupo)
        saida.append(linha)
    return saida


def pre_marcar_uma_de_cada_divisao(con, linhas) -> list:
    """As linhas da tela de lavrar, com `marcado` falso nas linhas da divisão
    além da primeira. Só LÊ.

    A linha que não veio de divisão sai como entrou — sem `marcado` se não o
    tinha —, e a tela a marca como sempre. A primeira de cada divisão guarda o
    `marcado` que tinha. Linha lida sem a coluna da divisão é procurada pelo id.
    """
    linhas = [dict(linha) for linha in linhas]
    if not linhas:
        return linhas
    if not any(COLUNA_DA_DIVISAO in linha for linha in linhas):
        bd = banco(con)
        if not bd.tem_coluna("cx_protocolo_atos", COLUNA_DA_DIVISAO):
            return linhas
        ids = [int(linha["id"]) for linha in linhas]
        lugares = ",".join(["%s"] * len(ids))
        grupos = {int(r["id"]): r[COLUNA_DA_DIVISAO] for r in bd.ler(
            f"""SELECT id, {COLUNA_DA_DIVISAO} FROM cx_protocolo_atos
                 WHERE id IN ({lugares}) AND {COLUNA_DA_DIVISAO} IS NOT NULL""", ids)}
    else:
        grupos = {int(linha["id"]): linha.get(COLUNA_DA_DIVISAO) for linha in linhas}
    ficam = {int(linha["id"]) for linha in uma_de_cada_divisao(
        [{"id": linha["id"], COLUNA_DA_DIVISAO: grupos.get(int(linha["id"]))}
         for linha in linhas])}
    for linha in linhas:
        if int(linha["id"]) not in ficam:
            linha["marcado"] = False
    return linhas


def itens_para_o_selo(con, protocolo_id, codigo: str | None,
                      subitem: str | None = None) -> list[dict]:
    """Os itens do protocolo que podem pagar o selo deste código. Só LÊ.

    Com código, só o item do MESMO código. Sem código (envelope que não o
    leva), só se houver um item com saldo — escolher entre dois seria
    adivinhar qual serviço o cliente pagou.

    `subitem` é a faixa que o ATO escolheu (16.9.30) quando o selo vai ao TJ
    pelo item (16.9). Ele só decide quando o protocolo tem mais de um
    subitem da faixa, e aí vale só o item do subitem escolhido, pelo código
    exato (T085, 15/12/2026).
    """
    candidatos = [
        r | {"protocolo_situacao": None}
        for r in itens_disponiveis(con, protocolo_id)]
    if not candidatos:
        return []
    p = banco(con).um("SELECT numero, situacao, atribuicao FROM cx_protocolos "
                      "WHERE id = %s", (int(protocolo_id),))
    for r in candidatos:
        r["protocolo_situacao"] = (p or {}).get("situacao")
        r["protocolo_numero"] = (p or {}).get("numero")
        r["protocolo_atribuicao"] = (p or {}).get("atribuicao")
    codigo = str(codigo or "").strip()
    if codigo:
        iguais = [r for r in candidatos
                  if str(r.get("codigo_ato") or "").strip() == codigo]
        if iguais or codigo not in CODIGOS_TJ_DE_FAIXA:
            return iguais
        # Subitem de faixa (16.45.33) paga o selo do item do TJ (16.45) so
        # quando o prefixo bate e ha UM subitem so: escolher entre duas
        # faixas seria adivinhar qual servico o cliente pagou.
        da_faixa = [r for r in candidatos
                    if subitem_da_faixa(r.get("codigo_ato")) == codigo]
        codigos = {str(r.get("codigo_ato") or "").strip() for r in da_faixa}
        if len(codigos) == 1:
            return da_faixa
        # VARIAS FAIXAS NO PROTOCOLO: VALE A QUE O ATO ESCOLHEU (T085,
        # 15/12/2026). No R-07 o protocolo tinha 16.9.30, 16.9.29 e 16.9.26,
        # o ato escolheu o 16.9.30 e o selo foi ao TJ como 16.9: sem o
        # subitem a lista saia vazia e o ato era suspenso «aguardando
        # cobertura». Continua sem adivinhar: sem subitem, nada.
        escolhido = str(subitem or "").strip()
        if escolhido and subitem_da_faixa(escolhido) == codigo:
            return [r for r in da_faixa
                    if str(r.get("codigo_ato") or "").strip() == escolhido]
        return []
    return candidatos if len(candidatos) == 1 else []


# ------------------------------------------- o protocolo que o escrevente ESCOLHE
#
# A TRAVA DE 19/10 SÓ ENXERGAVA O PROTOCOLO «EM ATENDIMENTO», e o passo de
# atender morava escondido em «Selo e caixa». Em 22/10/2026, primeiro dia na
# 3.7.0, nenhum selo saiu: a firma com o item 13.17.4 pago no protocolo
# 2026.10.60 e as certidões do RI com o 16.24.4 pago no 2026.10.61 ficaram
# «aguardando cobertura», porque ninguém tinha marcado o atendimento.
#
#   A SAÍDA É MOSTRAR OS CANDIDATOS NA TELA DO ATO, e não escolher por ele.
#   Decisão do oficial, 22/10/2026: «escrevente confirma». Com um protocolo
#   pago só na casa, escolher sozinho faria o selo do cliente que não pagou
#   gastar o pagamento do cliente que pagou — e ninguém veria. O candidato
#   único vem marcado; quem confirma é a pessoa que está com o cliente.

#: Até quantos dias para trás um protocolo aberto ainda é candidato.
DIAS_DOS_CANDIDATOS = 30


# ------------------------------------- a atribuição do protocolo só INFORMA
#
# O PROTOCOLO DA CASA É DO SERVIÇO, E NÃO DE UMA ATRIBUIÇÃO. Um só protocolo
# reúne todos os atos e certidões do atendimento, de qualquer atribuição: o
# de NOTAS da escritura leva também as certidões do RI (16.24.4) e as folhas
# acrescidas (16.24.4.1), pagas. A lista do selo recusava esse protocolo com
# «atribuição incompatível (NOTAS; este ato aceita RI)», mesmo com o item
# pago e com saldo — e o selo da certidão não saía.
#
#   O QUE DECIDE É O ITEM PAGO (decisão do titular, 03/12/2026, «Aprovo»).
#   Tendo o item pedido (o código exato ou a família, como «14.*») com saldo,
#   o protocolo serve, seja qual for a atribuição. Continuam fora o protocolo
#   encerrado, o sem item do grupo pedido e o sem saldo. A atribuição vai à
#   tela só como informação («protocolo de NOTAS»), e nunca como aviso.
#
# O protocolo de firma aberto como RI (#84) também se resolve pelo item: com
# o 13.17.2 pago ele serve à firma; o protocolo do RI que só tem item do
# grupo 16 continua fora da firma, por «sem item do grupo pedido».


def outra_atribuicao(atribuicao_do_protocolo, atribuicoes) -> str | None:
    """A atribuição do protocolo quando ela não é a do ato; senão None. Só calcula.

    É informação para a tela («protocolo de NOTAS»), e NUNCA motivo de ficar
    fora. Protocolo sem atribuição, ou ato sem atribuição conhecida
    (`atribuicoes` None), não informa nada.
    """
    atrib = str(atribuicao_do_protocolo or "").strip().upper()
    if not atrib or atribuicoes is None:
        return None
    aceitas = {str(a).strip().upper() for a in atribuicoes}
    return None if atrib in aceitas else atrib


def pedidos_do_selo(pedidos) -> list[tuple[str, int]]:
    """[(código, quantidade), ...] limpo e somado por código. Só calcula.

    Aceita só o código (`"13.17.4"`) ou o par. A certidão do RI manda dois
    selos de códigos diferentes (16.24.4 e 16.24.4.1, folhas − 1); o mesmo
    código repetido soma, porque o saldo do item é um só.
    """
    soma: dict[str, int] = {}
    for p in pedidos or ():
        if isinstance(p, (list, tuple)):
            codigo, quantidade = (list(p) + [1])[:2]
        else:
            codigo, quantidade = p, 1
        codigo = str(codigo or "").strip()
        if not codigo:
            continue
        try:
            q = int(quantidade or 1)
        except (TypeError, ValueError):
            q = 1
        soma[codigo] = soma.get(codigo, 0) + max(1, q)
    return list(soma.items())


def candidatos_para_o_selo(con, pedidos, *, atribuicoes=None,
                           dias: int = DIAS_DOS_CANDIDATOS, hoje=None,
                           pre_marcar_protocolo_id=None,
                           limite: int = 20) -> list[dict]:
    """Os protocolos que podem pagar estes selos, para o escrevente escolher. Só LÊ.

    `pedidos` é `[(código, quantidade), ...]`. Entram os protocolos não
    encerrados, abertos nos últimos `dias` (ou o de `pre_marcar_protocolo_id`,
    seja de quando for) e com ao menos um item do código pedido com unidade
    sobrando — SEJA QUAL FOR A ATRIBUIÇÃO DO PROTOCOLO (decisão do titular de
    03/12/2026; ver `outra_atribuicao`). `atribuicoes`, as do ato (um
    conjunto; None não diz nada), só ordenam e informam: entre os que cobrem,
    o protocolo da atribuição do ato vem antes, e o de outra traz
    `outra_atribuicao` («NOTAS») para a tela dizer «protocolo de NOTAS».

    Cada candidato traz, por código pedido, o saldo PAGO e o saldo total, e
    `cobre_tudo` diz se ele paga todos os selos na quantidade pedida. O que
    não cobre continua na lista com `faltam` dizendo quanto — é isso que a
    tela mostra antes do clique («faltam 2 unidades do 16.24.4.1»).
    """
    from datetime import date, timedelta
    pedidos = pedidos_do_selo(pedidos)
    bd = banco(con)
    if not pedidos or not bd.tem_tabela("cx_protocolo_atos"):
        return []
    hoje = hoje or date.today()
    if isinstance(hoje, str):
        hoje = date.fromisoformat(hoje[:10])
    desde = (hoje - timedelta(days=int(dias))).isoformat()
    try:
        pre = int(pre_marcar_protocolo_id)
    except (TypeError, ValueError):
        pre = -1
    atribuicoes = ({str(a).upper() for a in atribuicoes}
                   if atribuicoes is not None else None)
    # O CÓDIGO TERMINADO EM «*» É FAMÍLIA (22/10/2026): a tela que ainda não
    # sabe o item exato — a habilitação, o assento, antes de escolher a
    # espécie — pede «14.*», e entram os itens do grupo da tabela do TJ.
    exatos = [c for c, _ in pedidos if not c.endswith("*")]
    familias = [c[:-1] for c, _ in pedidos if c.endswith("*")]
    filtro = ["btrim(i.codigo_ato) = ANY(%s)"]
    parametros: list = [exatos]
    for f in familias:
        filtro.append("starts_with(btrim(i.codigo_ato), %s)")
        parametros.append(f)
    linhas = bd.ler(
        f"""SELECT i.*, p.numero AS protocolo_numero,
                  p.situacao AS protocolo_situacao,
                  p.atribuicao AS protocolo_atribuicao,
                  p.interessado AS protocolo_interessado,
                  p.data_abertura AS protocolo_data
             FROM cx_protocolo_atos i
             JOIN cx_protocolos p ON p.id = i.protocolo_id
            WHERE ({' OR '.join(filtro)})
              AND (p.data_abertura >= %s OR p.id = %s)
            ORDER BY p.id DESC, i.id""", tuple(parametros) + (desde, pre))
    por_protocolo: dict[int, dict] = {}
    for r in linhas:
        if esta_encerrado(r.get("protocolo_situacao")):
            continue
        # A atribuição do protocolo NÃO filtra (03/12/2026): só informa.
        atrib = str(r.get("protocolo_atribuicao") or "").upper()
        sobra = saldo_do_item(r)
        if sobra <= 0:
            continue
        c = por_protocolo.setdefault(int(r["protocolo_id"]), {
            "protocolo_id": int(r["protocolo_id"]),
            "numero": r.get("protocolo_numero"),
            "interessado": r.get("protocolo_interessado"),
            "atribuicao": atrib or None,
            "outra_atribuicao": outra_atribuicao(atrib, atribuicoes),
            "data_abertura": r.get("protocolo_data"),
            "situacao": r.get("protocolo_situacao"),
            "itens": [], "por_codigo": {},
            "selecionavel": True, "motivo": None})
        pago = item_pago(r)
        c["itens"].append({"id": int(r["id"]), "codigo": str(r["codigo_ato"]).strip(),
                           "descricao": r.get("descricao"), "saldo": sobra,
                           "pago": pago})
        conta = c["por_codigo"].setdefault(str(r["codigo_ato"]).strip(),
                                           {"saldo_pago": 0, "saldo": 0})
        conta["saldo"] += sobra
        if pago:
            conta["saldo_pago"] += sobra
    saida = []
    for c in por_protocolo.values():
        faltam = []
        for codigo, quantidade in pedidos:
            if codigo.endswith("*"):
                prefixo = codigo[:-1]
                casam = [v for k, v in c["por_codigo"].items() if k.startswith(prefixo)]
                conta = {"saldo_pago": sum(v["saldo_pago"] for v in casam),
                         "saldo": sum(v["saldo"] for v in casam)}
            else:
                conta = c["por_codigo"].get(codigo, {"saldo_pago": 0, "saldo": 0})
            if conta["saldo_pago"] < quantidade:
                faltam.append({"codigo": codigo, "pedidas": quantidade,
                               "saldo_pago": conta["saldo_pago"],
                               "saldo": conta["saldo"],
                               "faltam": quantidade - conta["saldo_pago"]})
        c["faltam"] = faltam
        c["cobre_tudo"] = not faltam
        c["pre_marcado"] = c["protocolo_id"] == pre
        saida.append(c)
    saida.sort(key=lambda c: (not c["pre_marcado"], not c["cobre_tudo"],
                              bool(c["outra_atribuicao"]), -c["protocolo_id"]))
    return saida[:max(1, int(limite))]


def _item_do_pedido(codigo_item, pedidos) -> bool:
    """Este código de item casa com algum pedido (exato ou família «13.*»)? Só calcula."""
    cod = str(codigo_item or "").strip()
    for pedido, _q in pedidos:
        pedido = str(pedido or "").strip()
        if not pedido:
            continue
        if pedido.endswith("*"):
            if cod.startswith(pedido[:-1]):
                return True
        elif cod == pedido:
            return True
    return False


def motivo_de_ficar_fora(protocolo, itens, pedidos, atribuicoes) -> str | None:
    """Por que este protocolo não entra na lista do selo, ou None se entra. Só calcula.

    A ordem é a que o balcão corrige: encerrado primeiro, depois a falta do
    item do grupo, depois o saldo zerado. A ATRIBUIÇÃO DO PROTOCOLO NÃO É
    MOTIVO (decisão do titular, 03/12/2026): o protocolo de NOTAS com o
    16.24.4 pago e com saldo serve à certidão do RI. `atribuicoes` fica na
    assinatura para quem chama; quem quiser dizer a atribuição na tela usa
    `outra_atribuicao`.
    """
    if not protocolo:
        return None
    situacao = str(protocolo.get("situacao") or "").upper()
    if esta_encerrado(situacao):
        rotulo = "Entregue" if situacao == ENTREGUE else (
            "Cancelado" if situacao == CANCELADO else situacao)
        return f"encerrado ({rotulo})"
    pedidos = pedidos_do_selo(pedidos)
    que_casam = [i for i in (itens or [])
                 if _item_do_pedido(i.get("codigo_ato"), pedidos)]
    if not que_casam:
        return "sem item do grupo pedido"
    if all(saldo_do_item(i) <= 0 for i in que_casam):
        return "sem saldo do item"
    return None


def acrescentar_o_atendimento_de_fora(con, candidatos, *, protocolo_id,
                                      pedidos, atribuicoes=None) -> list:
    """Põe no topo da lista o protocolo em atendimento que ficou de fora. Só LÊ.

    A linha vem com `selecionavel` falso e `motivo` em português. Não é
    candidato: a tela mostra o motivo e não oferece o botão de escolher.
    Quem já está na lista não se repete. Sem pedidos, não há o que explicar.
    """
    pedidos = pedidos_do_selo(pedidos)
    if not pedidos:
        return list(candidatos or [])
    try:
        pid = int(protocolo_id)
    except (TypeError, ValueError):
        return list(candidatos or [])
    candidatos = list(candidatos or [])
    if any(int(c["protocolo_id"]) == pid for c in candidatos):
        return candidatos
    bd = banco(con)
    protocolo = bd.um("SELECT * FROM cx_protocolos WHERE id = %s", (pid,))
    if not protocolo:
        return candidatos
    itens = bd.ler(
        "SELECT * FROM cx_protocolo_atos WHERE protocolo_id = %s ORDER BY id",
        (pid,))
    motivo = motivo_de_ficar_fora(protocolo, itens, pedidos, atribuicoes)
    if not motivo:
        return candidatos
    visiveis = []
    for it in itens:
        sobra = saldo_do_item(it)
        visiveis.append({
            "id": int(it["id"]),
            "codigo": str(it.get("codigo_ato") or "").strip(),
            "descricao": it.get("descricao"),
            "saldo": sobra,
            "pago": item_pago(it)})
    atrib = str(protocolo.get("atribuicao") or "").strip().upper()
    candidatos.insert(0, {
        "protocolo_id": pid,
        "numero": protocolo.get("numero"),
        "interessado": protocolo.get("interessado"),
        "atribuicao": atrib or None,
        "outra_atribuicao": outra_atribuicao(atrib, atribuicoes),
        "data_abertura": protocolo.get("data_abertura"),
        "situacao": protocolo.get("situacao"),
        "itens": visiveis,
        "por_codigo": {},
        "faltam": [],
        "cobre_tudo": False,
        "pre_marcado": False,
        "selecionavel": False,
        "motivo": motivo,
    })
    return candidatos
