"""
O modulo do Protesto — cadastrar o titulo e lancar o apontamento.

COMO SE USA
    with db.transaction() as con:
        titulo_id = cadastrar_titulo(con, dados, origem="CRA",
                                     origem_chave=chave, agora=agora)
        lugar = lancar_apontamento(con, titulo_id, sv=sv, agora=agora,
                                   data_extenso=hoje, usuario=usuario)
    audit(...)                      # FORA da transacao, como no resto da casa

    `dados` esta no vocabulario que `protesto_arquivo.para_apontamento()`
    produz a partir do arquivo da CRA — o mesmo formato serve para montar o
    titulo a mao, para os sete que chegam pelo balcao.

CARGA REPETIVEL POR CONSTRUCAO
    Reapresentar o mesmo (origem, origem_chave) devolve o id ja cadastrado em
    vez de duplicar. E a mesma decisao que rege o resto da casa: a remessa da
    CRA pode ser processada de novo sem medo.

SOBRE A INTIMACAO
    `lancar_intimacao()` registra o modo (pessoal ou edital), a diligencia e
    o comprovante — e nao calcula prazo nenhum. O acervo do E-Oficio nunca
    controlou data de intimacao (ver pt_schema.py), e contar o prazo de 3
    dias e decisao juridica do oficial, ainda nao tomada. Um titulo pode ser
    intimado mais de uma vez — pessoal sem exito, depois edital.

SOBRE O PROTESTO E A DESISTENCIA
    `lancar_protesto()` lavra o protesto no Livro de Registro de Protestos —
    exige que o titulo ja tenha sido intimado, mas NAO confere se o prazo da
    intimacao venceu, pela mesma razao de `lancar_intimacao()`: essa conta
    ainda nao foi decidida pelo oficial. `lancar_desistencia()` registra a
    desistencia do CREDOR antes de o protesto ser lavrado — depois de
    lavrado, tirar o protesto e cancelamento, com o catalogo de hipoteses da
    Lei 9.492/1997, e nao esta neste modulo ainda.

SOBRE O PAGAMENTO
    `lancar_pagamento()` cabe em QUALQUER ponto do ciclo — apontado,
    intimado ou ja protestado —, decisao do oficial em 24/08/2026: o
    devedor nem sempre espera o protesto ser lavrado para pagar. Ocupa lugar
    no Livro de Registro de Pagamentos (PT_PAGAMENTO) de todo jeito, porque
    a serie exige registrar o pagamento tenha ou nao havido protesto antes.
    Nao confere o valor pago contra o saldo do titulo: decidir o que fazer
    com pagamento parcial e do oficial, nao deste modulo.

    PIX SO E PAGAMENTO COM O CREDITO CONFERIDO (29/10/2026, ordem do
    oficial). Pagamento por PIX nao se lavra direto: o PIX se registra em
    `protesto_pix` (com o comprovante, AGUARDANDO_CREDITO), e
    `lancar_pagamento` so o aceita com `pix_id` de um PIX de credito
    conferido — pelo extrato do banco, ou a mao pelo oficial ou pelo gerente
    com afirmacao expressa. Enquanto o PIX espera, o titulo nao se protesta,
    nao se desiste e nao recebe outro pagamento.

SOBRE O CANCELAMENTO
    O acervo tem UM cadastro so de motivo — "Erro Material" — e os 56
    cancelamentos reais saíram todos dele ou de campo livre: metade não diz
    por quê. `lancar_cancelamento()` exige uma hipótese de
    `CATALOGO_CANCELAMENTO`, com o fundamento legal já escrito, e um
    fundamento PRÓPRIO do caso, redigido por quem cancela — não basta
    escolher a hipótese, tem de dizer o que aconteceu neste título.

O QUE ESTE MODULO NAO FAZ, AINDA
    Nao emite selo, nao gera certidao e nao faz o retorno ao CRA. Sao os
    proximos passos de LEVANTAMENTO_PROTESTO.md. `TIPOS_ATO` lista o ciclo
    inteiro porque ele esta medido no acervo, nao porque este modulo o
    implemente — so `APONTAMENTO`, `INTIMACAO`, `PROTESTO`, `DESISTENCIA`,
    `PAGAMENTO` e `CANCELAMENTO` tem funcao que grava.

FUNDAMENTO
    Lei 9.492/1997, arts. 1o, 3o, 33 e 34.
    LEVANTAMENTO_PROTESTO.md e LAYOUT_CRA_MEDIDO.md — o acervo e o arquivo,
        medidos, e nao supostos.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import escrituracao as ESC
import protesto_cenprot as PCEN
import protesto_cra as CRA
import protesto_grupo as PG
import protesto_termo as TERMO
from bd_nativo import banco
from caixa_schema import centavos
from cpf_cnpj import documento_valido, mensagem_documento_invalido, so_digitos
from pt_schema import normalizar_nome


class ProtestoError(ValueError):
    """Impedimento de regra, com mensagem pronta para a tela."""


# O titulo anda RECEBIDO -> APONTADO -> INTIMADO -> PROTESTADO -> CANCELADO,
# e pode receber PAGAMENTO em qualquer ponto ANTES do protesto; ou para em
# DESISTIDO antes do protesto. RETIRADO continua documentado em
# LEVANTAMENTO_PROTESTO.md e por construir.
#
# DEVOLVIDO (decisao do oficial, 30/10/2026): o titulo devolvido por
# irregularidade (codigo 5 da CRA), ou a segunda entrada do mesmo titulo. Nao
# vai a protesto, intimacao, repasse nem XML. Quem o marca e a fila de correcoes
# de oficio (`correcoes_de_oficio.TituloDevolvido`), com o ato DEVOLUCAO: sem
# selo, sem livro e sem folha, so para a situacao ter o ato que a sustente.
SITUACOES_TITULO = ("RECEBIDO", "APONTADO", "INTIMADO", "PROTESTADO",
                    "DESISTIDO", "PAGO", "CANCELADO", "DEVOLVIDO")

# Situacoes finais: nao ha mais o que fazer com o titulo por este modulo.
SITUACOES_FINAIS = ("DESISTIDO", "PAGO", "CANCELADO", "DEVOLVIDO")

# O PROTESTO LAVRADO NÃO SE PAGA MAIS NA SERVENTIA — o oficial, 21/10/2026
# (LH13, pergunta 17, letra c): «protesto nao pode ser pago na serventia
# depois de lavrar». Ele voltou atrás na decisão de 24/08/2026, que admitia o
# pagamento em qualquer ponto do ciclo: o título pago depois do protesto ficava
# PAGO, e o cancelamento — que só cabia no PROTESTADO — não o alcançava mais;
# o protesto continuava para sempre na certidão positiva. Depois do protesto,
# o devedor paga ao CREDOR e pede o cancelamento com a carta de anuência (Lei
# 9.492/1997, art. 26, § 1º; CN-MA art. 942, § 2º).
SITUACOES_SEM_PAGAMENTO = SITUACOES_FINAIS + ("PROTESTADO",)

# O LEGADO DA REGRA ANTIGA: o título PAGO na serventia depois de protestado,
# entre 24/08 e 21/10/2026, tem o protesto em pé e nenhum caminho de baixa.
# Para ele o cancelamento cabe pelo caminho que a decisão de 21/10 manda — a
# anuência do credor — e pela ordem judicial, que vale sempre. A hipótese
# PAGAMENTO, não: usar o pagamento lançado aqui como prova da quitação era a
# letra (a) da pergunta 17, que o oficial não escolheu.
HIPOTESES_DO_PAGO_DEPOIS_DO_PROTESTO = ("ANUENCIA_CREDOR", "ORDEM_JUDICIAL")

# As hipoteses de cancelamento do registro do protesto. O acervo tinha UM
# cadastro so — "Erro Material" — e os 56 cancelamentos reais saíram todos
# dele ou de campo livre, sem dizer qual das quatro coisas realmente
# aconteceu. `fundamento` e o texto legal, fixo; o CHAMADOR ainda escreve o
# fundamento PROPRIO do caso, em `lancar_cancelamento(fundamento=...)`.
CATALOGO_CANCELAMENTO: dict[str, dict[str, str]] = {
    "PAGAMENTO": {
        "rotulo": "Pagamento do título",
        "fundamento_legal": (
            "Lei 9.492/1997, art. 26 — apresentação do título ou documento "
            "de dívida protestado, com prova da quitação."),
    },
    "ANUENCIA_CREDOR": {
        "rotulo": "Anuência do credor ou do apresentante",
        "fundamento_legal": (
            "Lei 9.492/1997, art. 26, § 1º; Código de Normas do TJMA, art. "
            "942, § 2º — declaração de anuência, com identificação completa e "
            "firma reconhecida, de quem figurou como credor (ou endossatário, "
            "no endosso translativo), na impossibilidade de apresentar o "
            "título original. O pedido de cancelamento do APRESENTANTE entra "
            "por aqui (decisão do oficial em 14/10/2026)."),
    },
    "ORDEM_JUDICIAL": {
        "rotulo": "Ordem judicial",
        "fundamento_legal": (
            "Decisão judicial determinando o cancelamento do registro do "
            "protesto."),
    },
}
# «ERRO DO APRESENTANTE» SAIU DO CATÁLOGO EM 14/10/2026 — decisão do oficial:
# «pedido do apresentante entra como anuência». O Código de Normas do TJMA,
# art. 943: «o cancelamento do protesto fundado em motivo diverso do pagamento
# somente será realizado mediante ordem judicial»; a hipótese cancelava sem
# anuência e sem ordem. O apresentante pede pela ANUENCIA_CREDOR (art. 942,
# § 2º); o erro material da própria serventia se corrige de ofício (art. 940).
# Nenhum cancelamento gravado a usava (medido na produção em 14/10/2026: zero).

# Como o titulo foi intimado. Diligencia (pessoal, por preposto ou correio
# com AR) primeiro; edital so quando a diligencia nao teve exito — mas este
# modulo nao impõe a ordem, so registra o que o balcao diz que aconteceu.
MODOS_INTIMACAO = ("PESSOAL", "EDITAL")

# As formas de pagamento do Livro de Pagamentos (CN-MA art. 930, III, e os
# meios do art. 925, §§ 1º e 2º). Espécie e cheque são as que o artigo nomeia.
FORMAS_DE_PAGAMENTO = {
    "ESPECIE": "em espécie",
    "CHEQUE": "por cheque",
    "PIX": "por PIX",
    "TRANSFERENCIA": "por transferência bancária",
    "BOLETO": "por boleto",
    "CARTAO": "por cartão",
    "PG_ONR": "PG feito pela ONR",
    "PG_CRC": "PG feito pela CRC",
}

# O TETO DO PAGAMENTO EM ESPÉCIE — CN-MA art. 925, § 1º: em dinheiro, só o
# título que não passa de DOIS SALÁRIOS-MÍNIMOS; acima disso, meio eletrônico
# (§ 2º). O sistema não guardava o salário-mínimo em lugar nenhum (06/12/2026):
# o valor de 2026 é o do Decreto nº 12.797, de 23/12/2025 (R$ 1.621,00, desde
# 1º/01/2026). Quando o mínimo mudar, grava-se o novo em `settings`, chave
# `SALARIO_MINIMO_CHAVE`, em reais («1.700,00») — e ele vale sem nova versão.
SALARIO_MINIMO_PADRAO_CENTAVOS = 162100
SALARIO_MINIMO_CHAVE = "salario_minimo"

# A DECLARAÇÃO DE ANUÊNCIA — CN-MA art. 942, § 2º, e Lei 9.492/1997, art. 26,
# § 1º: firmada pelo credor originário ou pelo endossatário (endosso
# translativo), com a identificação completa do anuente e a firma reconhecida.
# O APRESENTANTE entra aqui pela decisão do oficial de 14/10/2026 (ver
# `CATALOGO_CANCELAMENTO`). A anuência ELETRÔNICA recebida pela CENPROT vale
# no lugar da firma (CNN art. 358; CN-MA arts. 889 e 891, III): é a assinatura
# eletrônica, e não a firma, que a autentica.
QUALIDADES_DO_ANUENTE = {
    "CREDOR": "credor originário",
    "ENDOSSATARIO": "endossatário (endosso translativo)",
    "APRESENTANTE": "apresentante (decisão do oficial de 14/10/2026)",
}
AUTENTICACOES_DA_ANUENCIA = {
    "FIRMA_RECONHECIDA": "declaração com firma reconhecida",
    "ELETRONICA": "anuência eletrônica (CENPROT, assinada eletronicamente)",
}

# O vocabulario inteiro dos atos da vida de um titulo — de tbAvisoProtesto e
# de atribuicoes.ATOS (atribuicao 2). So APONTAMENTO tem funcao nesta versao.
TIPOS_ATO = ("APONTAMENTO", "INTIMACAO", "PROTESTO", "PAGAMENTO",
             "CANCELAMENTO", "ARQUIVAMENTO", "CERTIDAO", "DESISTENCIA",
             "RETIRADA", "SUSTACAO", "REVOGACAO_SUSTACAO",
             "EFEITO_SUSPENSIVO", "REVOGACAO_EFEITO_SUSPENSIVO",
             # 29/10/2026: a averbação de retificação de erro material, de
             # ofício (Lei 9.492/1997, art. 25) — `protesto_averbacao`.
             "AVERBACAO_RETIFICACAO",
             # 30/10/2026: a devolução (código 5 da CRA, ou a entrada em
             # duplicidade). Não vai a retorno nem a XML: não é ato lavrado.
             "DEVOLUCAO")

# OS DOIS INSTITUTOS, e o E-Oficio guarda os dois na mesma tabela:
# `tbProtesto_TipoEfeitoTitulo` tem `1 = Suspensivo` e `2 = Sustado`.
#
#   SUSTACAO ......... a ordem chega ANTES: o protesto nao se lavra.
#   EFEITO_SUSPENSIVO  a ordem chega DEPOIS: o registro fica, e a
#                      publicidade dele para.
#
# MEDIDO NO ACERVO: **uma** sustacao e **zero** efeitos suspensivos — o caso
# de 18/08/2025, protocolo 7792040002, «PROTESTADO POR ENGANO».
#
# E EU ATRIBUI ESSE CASO AO INSTITUTO ERRADO na primeira leitura. O texto e o
# nome da tabela (`tbProtesto_EfeitoSuspensivo`) me fizeram concluir que o
# titulo ja estava protestado. O dado do titulo diz o contrario:
# `snProtestado = 0`, sem livro nem folha, ocorrencia `3` (Retirado) na mesma
# data, e hoje PAGO. **O protesto nunca foi lavrado** — ordem que impede o ato
# e SUSTACAO. Bate com `intTipoEfeito = 2` (Sustado); o `id_tipoEfeito = 1` e
# que esta errado na linha.
#
# **Nome de tabela e afirmacao de quem a criou; o estado do titulo e o fato.**
ORDEM_JUDICIAL_E_A_REVOGACAO = {
    "SUSTACAO": "REVOGACAO_SUSTACAO",
    "EFEITO_SUSPENSIVO": "REVOGACAO_EFEITO_SUSPENSIVO",
}

# O CARÁTER DA DECISÃO QUE SUSPENDE OS EFEITOS DO PROTESTO — CNN art. 263-K
# (Prov. CN 253, de 18/08/2026), seguido por decisão do oficial em 21/10/2026
# (LH13, pergunta 18, letra a), no lugar da sua decisão de 14/10/2026 pelo
# CN-MA arts. 944 e 948. É o que decide a certidão a terceiro:
#   PROVISORIA — «CONSTA COM SUSTAÇÃO JUDICIAL PRECÁRIA», com os dados do
#                registro, o número da ação e o caráter provisório (III);
#   DEFINITIVA — «NADA CONSTA»: o protesto fica fora da certidão (I).
# A decisão que manda EXPRESSAMENTE emitir negativa cumpre-se nos exatos
# limites, e no segredo de justiça a certidão diz só a sustação e o número do
# processo (§ 1º) — as duas outras marcas da ordem.
#
# SÓ O EFEITO SUSPENSIVO TEM A MARCA, e não a sustação: a sustação chega antes
# do protesto, e título sem protesto lavrado não entra em certidão nenhuma.
CARATER_DA_ORDEM = {
    "PROVISORIA": "provisória (liminar, tutela de urgência)",
    "DEFINITIVA": "definitiva (sentença ou decisão final)",
}

# OS ATOS QUE A SUSTACAO JUDICIAL BLOQUEIA — Lei 9.492/1997, art. 17, § 1o:
# o titulo sustado «so podera ser PAGO, PROTESTADO ou RETIRADO com autorizacao
# judicial».
#
# SAO TRES, E NAO UM. Ao construir isto eu ia bloquear so o protesto — e o
# paragrafo bloqueia tambem o pagamento e a retirada. Receber o dinheiro de um
# titulo que o juiz mandou parar e tao grave quanto lavrar o ato.
#
# `DESISTENCIA` entra como a RETIRADA do artigo: e o pedido do credor de tirar
# o titulo antes do protesto, e o proprio art. 17, § 1o o condiciona a
# autorizacao judicial quando ha sustacao (Gentil, cap. 7, [p. 2566]).
ATOS_QUE_A_SUSTACAO_BLOQUEIA = ("PROTESTO", "PAGAMENTO", "DESISTENCIA",
                                "RETIRADA")

ORIGENS_TITULO = ("CRA", "CENPROT", "MANUAL")

# A ORIGEM DO ATO QUE A AUTOMACAO LAVRAR (PR012, 02/12/2026). O selo em lote
# do protesto e da intimacao so aceitava `origem = 'MANUAL'`: o ato que o
# robo lavrar com a propria marca cairia em «fora do que a casa lavrou» e
# ficaria sem selo. O robo nao sela — quem sela e o escrevente, no lote —,
# mas o ato dele e da casa. Quem lavrar por automacao grava esta origem; o
# acervo (EOFICIO) e qualquer outra continuam de fora.
ORIGEM_DA_AUTOMACAO = "AUTOMACAO"
ORIGENS_DO_ATO_DA_CASA = ("MANUAL", ORIGEM_DA_AUTOMACAO)

# A GRATUIDADE NO PROTESTO (05/11/2026, decisao do oficial): NAO HA — so o
# diferimento. A unica excecao e o cumprimento de mandado judicial de gratuidade
# da justica (CPC art. 98, par. 1o, IX; Tabela XVII, item 17.8), com o motivo
# escrito (que `_gratuidade_do_form` ja exige) e o mandado anexado.
CODIGOS_DA_GRATUIDADE_NO_PROTESTO = ("ASSISTENCIA_JUDICIARIA", "17.8")


def conferir_gratuidade(codigo: Any, *, marcado: bool, tem_mandado: bool) -> None:
    """Recusa a gratuidade no Protesto, salvo a do mandado anexado. So calcula."""
    if not marcado:
        return
    if str(codigo or "").strip().upper() not in CODIGOS_DA_GRATUIDADE_NO_PROTESTO:
        raise ProtestoError(
            "No Protesto não há gratuidade — só o diferimento (decisão do oficial, "
            "05/11/2026). A única exceção é o cumprimento de mandado judicial de "
            "gratuidade da justiça (CPC art. 98, § 1º, IX; Tabela XVII, item 17.8), "
            "com o motivo escrito e o mandado anexado.")
    if not tem_mandado:
        raise ProtestoError(
            "A gratuidade da justiça no Protesto exige o mandado judicial anexado "
            "(CPC art. 98, § 1º, IX). Anexe o arquivo do mandado.")

# O CHEQUE QUE NAO SE APONTA (05/11/2026, decisao do oficial, item i «u»).
# CN-MA art. 883, § 1o (e CNN art. 390): os motivos de devolucao 20, 25, 28, 30
# e 35 do BACEN — furto, roubo, extravio, fraude. O § 2o admite o protesto
# quando o cheque circulou por endosso ou tem aval, com o emitente
# «desconhecido» e indice proprio (§ 3o); o oficial decidiu RECUSAR POR ORA
# tambem nesse caso, porque essa excecao nao esta no sistema.
MOTIVOS_DE_CHEQUE_VEDADOS = ("20", "25", "28", "30", "35")
ESPECIE_CHEQUE = "CH"


def _conferir_cheque(dados: dict) -> dict:
    """O que o cheque do balcao precisa ter, e o que se grava dele. Levanta quando falta.

    Lei 9.492/1997, art. 6o, e CN-MA art. 910: a prova da apresentacao ao banco
    sacado e o motivo da recusa — salvo quando o protesto e para instruir medida
    contra o proprio banco. O motivo vedado (art. 883, § 1o) se recusa sempre.
    """
    cheque = dados.get("cheque") or {}
    banco_sacado = str(cheque.get("banco_sacado") or "").strip()
    motivo = so_digitos(cheque.get("motivo_devolucao")).lstrip("0")
    apresentado = str(cheque.get("apresentado_em") or "").strip()
    contra_o_banco = bool(cheque.get("contra_o_banco"))
    if motivo in MOTIVOS_DE_CHEQUE_VEDADOS:
        raise ProtestoError(
            f"Cheque devolvido pelo motivo {motivo} (furto, roubo, extravio ou fraude) não se "
            f"aponta: CN-MA art. 883, § 1º, e art. 911 (CNN art. 390). O CN-MA, art. 883, "
            f"§§ 2º e 3º, admite o protesto quando o cheque circulou por endosso ou tem aval, "
            f"com o emitente «desconhecido» e índice próprio — essa exceção ainda não está no "
            f"sistema. Leve o caso ao oficial.")
    if not contra_o_banco:
        faltam = [rotulo for valor, rotulo in ((banco_sacado, "o banco sacado"),
                                               (motivo, "o motivo da devolução"),
                                               (apresentado, "a data da apresentação ao banco"))
                  if not valor]
        if faltam:
            raise ProtestoError(
                "Cheque: falta " + ", ".join(faltam) + ". A prova da apresentação ao banco "
                "sacado e o motivo da recusa são exigidos (Lei 9.492/1997, art. 6º; CN-MA "
                "art. 910), salvo quando o protesto é para instruir medida contra o próprio "
                "banco — marque isso, se for o caso.")
    if apresentado:
        try:
            date.fromisoformat(apresentado)
        except ValueError:
            raise ProtestoError(
                f"A data da apresentação do cheque não é uma data: veio {apresentado!r}.") from None
    return {"cheque_banco_sacado": banco_sacado or None,
            "cheque_motivo_devolucao": motivo or None,
            "cheque_apresentado_em": apresentado or None,
            "cheque_contra_o_banco": 1 if contra_o_banco else 0}


def aviso_da_moeda_emitida_no_brasil(dados: dict) -> str:
    """O titulo emitido no Brasil em moeda estrangeira: confira a estipulacao. So calcula.

    Lei 9.492/1997, art. 10, § 3o: o tabeliao observa o Decreto-lei 857/1969 —
    revogado pela Lei 14.286/2021 (art. 28, XIV, em vigor desde 30/12/2022),
    cujo art. 13 lista quando se admite pagar em moeda estrangeira obrigacao
    exequivel no Brasil. Avisa, e nao barra: quem qualifica e o balcao.
    """
    if not (str(dados.get("moeda_estrangeira") or "").strip()
            and dados.get("moeda_emitido_no_brasil")):
        return ""
    return ("Título emitido no Brasil em moeda estrangeira: a tradução não se exige "
            "(Lei 9.492/1997, art. 10, caput), mas confira se a estipulação em moeda "
            "estrangeira é admitida — o § 3º remete ao Decreto-lei 857/1969, revogado "
            "pela Lei 14.286/2021, cujo art. 13 diz hoje quando ela vale.")


def aviso_do_cheque_antigo(dados: dict, hoje: date) -> str:
    """CN-MA art. 883, § 5o: cheque apresentado mais de um ano depois da emissão.

    Avisa, e nao barra: a comprovacao do endereco do emitente e do
    apresentante, e quem confere o papel e o balcao.
    """
    if str(dados.get("especie") or "").upper() != ESPECIE_CHEQUE:
        return ""
    try:
        emissao = date.fromisoformat(str(dados.get("data_emissao") or ""))
    except ValueError:
        return ""
    try:
        um_ano_depois = emissao.replace(year=emissao.year + 1)
    except ValueError:                     # 29 de fevereiro
        um_ano_depois = emissao.replace(year=emissao.year + 1, day=28)
    if hoje <= um_ano_depois:
        return ""
    return ("Cheque apresentado mais de um ano depois da emissão: o apresentante tem de "
            "comprovar o endereço do emitente (CN-MA art. 883, § 5º; CNN art. 391). "
            "Confira o comprovante antes do apontamento.")

# AS ESPECIES QUE ESTA CASA USOU, e quantas vezes cada uma. Medido em
# 25/08/2026 nos 1.366 titulos do acervo (`tbAvisoProtesto.strEspecie`).
#
# NAO E RESTRICAO: o contrato da CRA tem 64 especies e todas continuam
# valendo. Isto ORDENA a lista da tela, para o balcao achar primeiro o que
# usa todo dia — dois tercos dos titulos desta serventia sao DMI, e procurar
# "duplicata mercantil por indicacao" no meio de 64 linhas alfabeticas custa
# tempo em toda apresentacao.
#
# ATC e CTI estao aqui e NAO estao no esquema oficial; quem trata disso e
# `protesto_cra.ESPECIES_FORA_DO_ESQUEMA`, que as aceita com observacao.
ESPECIES_USADAS_POR_ESTA_CASA: dict[str, int] = {
    "DMI": 911, "CDA": 353, "CBI": 62, "DSI": 16, "DM": 6, "ATC": 6,
    "NP": 4, "CTI": 4, "SJ": 3, "FPS": 1,
}


def especies_para_escolher() -> list[dict]:
    """As especies para a tela: as desta casa primeiro, o resto depois.

    Nao le banco nenhum. Cada item traz `vezes` — quantas vezes a casa usou —
    e `no_esquema`, que e falso nas duas que o contrato oficial nao tem.
    """
    saida = []
    for codigo, vezes in ESPECIES_USADAS_POR_ESTA_CASA.items():
        d = CRA.especie(codigo)
        saida.append({**d, "vezes": vezes, "desta_casa": True})
    for codigo, rotulo in sorted(CRA.ESPECIES.items()):
        if codigo not in ESPECIES_USADAS_POR_ESTA_CASA:
            saida.append({"codigo": codigo, "rotulo": rotulo, "vezes": 0,
                          "no_esquema": True, "observacao": None,
                          "desta_casa": False})
    return saida

SERIE_APONTAMENTO = "PT_APONTAMENTO"
SERIE_PROTESTO = "PT_PROTESTO"
SERIE_PAGAMENTO = "PT_PAGAMENTO"


# --------------------------------------------------------------- consultas


def titulo(con, titulo_id: int) -> dict | None:
    """O titulo, com tudo que foi cadastrado. So LE."""
    return banco(con).um(
        "SELECT * FROM pt_titulos WHERE id=%s", (int(titulo_id),))


def titulo_para_gravar(con, titulo_id: int) -> dict | None:
    """O titulo, com a linha PRESA ate o fim da transacao (FOR UPDATE).

    Para quem confere a situacao do titulo — ou a ordem judicial em vigor —
    e grava em cima dela. Sem a linha presa, a desistencia e a intimacao do
    mesmo titulo, ao mesmo tempo, passariam as duas na conferencia; com ela,
    a segunda espera a primeira e le a situacao ja gravada. Abre a escrita:
    nao e para tela que so mostra (essa usa `titulo`).
    """
    bd = banco(con)
    bd._escrita()
    return bd.um("SELECT * FROM pt_titulos WHERE id=%s FOR UPDATE",
                 (int(titulo_id),))


def devedores_do(con, titulo_id: int) -> list[dict]:
    """Os devedores do titulo, na ordem em que entraram. So LE."""
    return banco(con).ler(
        "SELECT * FROM pt_devedores WHERE titulo_id=%s ORDER BY id",
        (int(titulo_id),))


def atos_do(con, titulo_id: int) -> list[dict]:
    """Os atos ja lancados para o titulo, na ordem em que aconteceram. So LE."""
    return banco(con).ler(
        "SELECT * FROM pt_atos WHERE titulo_id=%s ORDER BY id",
        (int(titulo_id),))


def titulo_por_origem(con, origem: str,
                      origem_chave: str) -> dict | None:
    """O titulo de uma chave de origem, ou None. So LE."""
    return banco(con).um(
        "SELECT * FROM pt_titulos WHERE origem=%s AND origem_chave=%s "
        "ORDER BY id LIMIT 1",
        (origem, origem_chave))


def apresentante_do_titulo(con, titulo: Any) -> dict:
    """Quem apresentou o titulo: nome, CPF/CNPJ e endereco. So LE.

    A NORMA PEDE OS TRES, E O ARQUIVO DA CRA TRAZ UM (LD08, 21/10/2026). O
    aviso leva o apresentante «com respectivos CPF e/ou CNPJ» (CN-MA art.
    923; CNN art. 356, § 4o); o registro e o instrumento, o nome «e
    endereco» (Lei 9.492/1997, art. 22, II; CN-MA art. 914, III). O
    cabecalho da remessa da CRA tem so o codigo (3) e o nome (40) — medido em
    01/09/2026 (`protesto_instrumento.ITENS_DO_ART_22`).

    DE ONDE VEM CADA UM, nesta ordem:
      - do proprio titulo: o balcao os pede a quem traz o titulo (CN-MA art.
        884, I), e eles ficam em `pt_titulos`;
      - do cadastro dos apresentantes (`pt_apresentantes`), pelo codigo da
        CRA — o mesmo que o XML da CENPROT ja le para o CNPJ. O banco
        apresentante e um so para milhares de titulos: o endereco dele se
        escreve uma vez, na tela do XML, e nao titulo a titulo;
      - sem nenhum dos dois, o nome cai para o codigo, e o documento e o
        endereco vem vazios: o papel os omite, e a conferencia do
        instrumento diz o que falta. Nao se inventa.
    """
    t = dict(titulo or {})
    codigo = str(t.get("apresentante_codigo") or "").strip()
    # O «TAB» NÃO TEM CADASTRO QUE SIRVA (28/10/2026): é um apresentante por
    # título — quem pediu na Gestão de Pedidos da CENPROT —, e a linha TAB de
    # `pt_apresentantes` é de UMA pessoa. Cair nela poria no aviso e no
    # instrumento o CPF/CNPJ e o endereço de outro ao lado do nome deste.
    # Medido nos XML reais do E-Ofício: 18 títulos TAB, 8 apresentantes.
    from protesto_cenprot_xml import APRESENTANTES_DO_TITULO
    cadastro = (banco(con).um(
        "SELECT nome, documento, endereco FROM pt_apresentantes WHERE codigo = %s",
        (codigo,)) if codigo and codigo not in APRESENTANTES_DO_TITULO
        else None) or {}

    def _primeiro(*valores: Any) -> str:
        return next((str(v).strip() for v in valores
                     if v is not None and str(v).strip()), "")

    # O NÚMERO GRAVADO NO LUGAR DO NOME (30/10/2026) não é nome: vale o cadastro.
    from protesto_arquivo import nome_de_apresentante
    return {"codigo": codigo,
            "nome": _primeiro(nome_de_apresentante(t.get("apresentante_nome")),
                              cadastro.get("nome"), codigo),
            "documento": _primeiro(so_digitos(t.get("apresentante_documento")),
                                   so_digitos(cadastro.get("documento"))),
            "endereco": _primeiro(t.get("apresentante_endereco"),
                                  cadastro.get("endereco"))}


# ------------------------------------------------------------- o cadastro


def valor_legivel(valor: Any) -> bool:
    """O texto é um valor em dinheiro? SÓ CALCULA.

    `caixa_schema.centavos` tira as letras e devolve zero, o que serve à conta do caixa. Aqui o valor
    vai ao aviso, ao instrumento e à guia, e por isso é preciso recusar antes de ler.

    SEM EXPRESSÃO REGULAR (alertas #289 e #295 do CodeQL): «R$» seguido de muitos espaços
    deixava a conferência lenta, e a regra cabe em quatro passos — «R$», o sinal, e depois
    só algarismo, ponto e vírgula, começando por algarismo.
    """
    texto = ("" if valor is None else str(valor)).strip()
    if texto.startswith("R$"):
        texto = texto[2:].lstrip()
    if texto[:1] in ("+", "-"):
        texto = texto[1:].lstrip()
    return texto[:1].isdecimal() and all(c.isdecimal() or c in ".," for c in texto)


def cadastrar_titulo(con, dados: dict, *, origem: str,
                     origem_chave: str | None = None,
                     importacao_id: int | None = None,
                     usuario: str | None = None, agora: str) -> int:
    """Cadastra o titulo. ESCREVE. Devolve o id.

    `dados` esta no vocabulario de `protesto_arquivo.para_apontamento()`.
    Recusa o que o contrato oficial da CRA recusa — `protesto_cra.
    conferir_titulo()` — porque um titulo com codigo que a Central nao
    reconhece nao sai daqui para lugar nenhum.

    Reapresentar a mesma (origem, origem_chave) devolve o id ja cadastrado:
    carga repetivel por construcao, como o resto da casa.
    """
    if origem not in ORIGENS_TITULO:
        raise ProtestoError(
            f"Origem de título desconhecida: {origem!r}. As que existem são "
            f"{', '.join(ORIGENS_TITULO)}.")
    chave = (origem_chave or "").strip() or None
    if origem in ("CRA", "CENPROT") and not chave:
        raise ProtestoError(
            f"Título de origem {origem} precisa de uma chave de origem, para "
            f"a carga poder ser repetida sem duplicar.")
    faltas = CRA.conferir_titulo(dados)
    if faltas:
        raise ProtestoError(
            "O título não passa no contrato da CRA: " + "; ".join(faltas))
    # O VALOR QUE NÃO É NÚMERO ERA LIDO COMO ZERO, e o título nascia de R$ 0,00 sem ninguém ver.
    for campo, rotulo in (("valor", "O valor"), ("saldo", "O saldo")):
        if not valor_legivel(dados.get(campo)):
            raise ProtestoError(f"{rotulo} do título não é um número: veio {dados.get(campo)!r}. "
                                f"Escreva como 1.234,56.")
    # O TITULO EM MOEDA ESTRANGEIRA (05/11/2026, decisao do oficial, item j;
    # Lei 9.492/1997, art. 10): a moeda e o valor de origem vao juntos, e o
    # valor em REAIS e obrigatorio — e o convertido, o que se cobra e se
    # intima. Um sem o outro e titulo que ninguem sabe quanto vale.
    moeda = str(dados.get("moeda_estrangeira") or "").strip()
    na_moeda = str(dados.get("valor_na_moeda") or "").strip()
    if moeda or na_moeda:
        if not (moeda and na_moeda):
            raise ProtestoError(
                "Título em moeda estrangeira: informe a moeda e o valor na moeda "
                "de origem, os dois (Lei 9.492/1997, art. 10).")
        if not valor_legivel(na_moeda) or centavos(na_moeda) <= 0:
            raise ProtestoError(
                f"O valor na moeda de origem não é um número: veio {na_moeda!r}. "
                f"Escreva como 1.234,56.")
        if centavos(dados.get("valor")) <= 0 or centavos(dados.get("saldo")) <= 0:
            raise ProtestoError(
                "Título em moeda estrangeira: o valor e o saldo vão em REAIS, "
                "convertidos — é o que se cobra e se intima (Lei 9.492/1997, "
                "art. 10). Informe os dois.")
        # A TRADUCAO POR TRADUTOR PUBLICO (05/11/2026, decisao do oficial, item
        # 4): Lei 9.492/1997, art. 10, caput e § 1o — o titulo vem acompanhado
        # dela, e o registro do protesto a descreve. A CRA recusa sem ela (55).
        #
        # O EMITIDO NO BRASIL NAO TRAZ TRADUCAO (07/11/2026, o oficial: «segue a
        # lei de protesto»): o caput pede a traducao do titulo «emitido fora do
        # Brasil»; o emitido aqui segue o § 3o, que remete ao Decreto-lei
        # 857/1969 — revogado pela Lei 14.286/2021 (art. 28, XIV), cujo art. 13
        # diz hoje quando se admite pagar em moeda estrangeira obrigacao
        # exequivel no Brasil. A tela avisa para conferir isso.
        traducao = dados.get("traducao") or {}
        emitido_no_brasil = bool(dados.get("moeda_emitido_no_brasil"))
        faltam = [] if emitido_no_brasil else [
            rotulo for chave, rotulo in (("tradutor", "o tradutor público"),
                                         ("matricula", "a matrícula dele"),
                                         ("data", "a data da tradução"))
            if not str(traducao.get(chave) or "").strip()]
        if faltam:
            raise ProtestoError(
                "Título em moeda estrangeira: falta " + ", ".join(faltam) + " da "
                "tradução por tradutor público juramentado (Lei 9.492/1997, art. "
                "10, caput e § 1º).")
        if str(traducao.get("data") or "").strip():
            try:
                date.fromisoformat(str(traducao["data"]).strip())
            except ValueError:
                raise ProtestoError(
                    f"A data da tradução não é uma data: veio {traducao['data']!r}.") from None
    # O CHEQUE DO BALCAO (05/11/2026, item i): o da CRA e o da CENPROT vem
    # pelo contrato deles, que nao traz estes campos.
    do_cheque = {"cheque_banco_sacado": None, "cheque_motivo_devolucao": None,
                 "cheque_apresentado_em": None, "cheque_contra_o_banco": None}
    if origem == "MANUAL" and str(dados.get("especie") or "").upper() == ESPECIE_CHEQUE:
        do_cheque = _conferir_cheque(dados)
    # O CPF/CNPJ DO APRESENTANTE VAI AO AVISO (CN-MA art. 923), e número que
    # não fecha o dígito é documento de ninguém num papel que a casa assina.
    # Vazio não é erro: quem exige ou não é o oficial (LD08.perguntas, 1).
    doc_apresentante = so_digitos(dados.get("apresentante_documento"))
    if documento_valido(doc_apresentante) is False:
        raise ProtestoError("CPF/CNPJ do apresentante: "
                            + mensagem_documento_invalido(doc_apresentante))
    bd = banco(con)
    if chave:
        existente = titulo_por_origem(bd, origem, chave)
        if existente:
            return int(existente["id"])

    cedente = dados.get("cedente") or {}
    # O `ON CONFLICT` e a mesma regra de cima para quem chega AO MESMO TEMPO:
    # a conferencia nao ve o cadastro que outro atendimento ainda nao
    # confirmou, e o INSERT puro estouraria o UNIQUE(origem, origem_chave).
    # Com ele, o segundo espera o primeiro e devolve o id que ficou.
    novo = bd.escrever(
        """INSERT INTO pt_titulos(
               especie, numero_titulo, nosso_numero, chave_cenprot,
               data_emissao, data_vencimento, tipo_moeda, valor_centavos,
               saldo_centavos, praca_protesto, tipo_protesto, tipo_endosso,
               aceite, motivo_protesto, irregularidades_json,
               apresentante_codigo, apresentante_nome,
               apresentante_documento, apresentante_endereco,
               cra_identificacao,
               cedente_nome, cedente_documento, cedente_endereco,
               cedente_cep, cedente_cidade, cedente_uf,
               situacao, origem, origem_chave, importacao_id,
               criado_em, criado_por, moeda_estrangeira, valor_na_moeda,
               cheque_banco_sacado, cheque_motivo_devolucao,
               cheque_apresentado_em, cheque_contra_o_banco,
               traducao_tradutor, traducao_matricula, traducao_data,
               moeda_emitido_no_brasil)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (origem, origem_chave) DO NOTHING
           RETURNING id""",
        (dados.get("especie"), dados.get("numero_titulo"), dados.get("nosso_numero"),
         dados.get("chave_cenprot"), dados.get("data_emissao"),
         dados.get("data_vencimento"), dados.get("tipo_moeda") or "1",
         centavos(dados.get("valor")), centavos(dados.get("saldo")),
         dados.get("praca_protesto"), dados.get("tipo_protesto"),
         dados.get("tipo_endosso"), dados.get("aceite"), dados.get("motivo_protesto"),
         json.dumps(dados.get("irregularidades") or [], ensure_ascii=False),
         (dados.get("apresentante_codigo") or None),
         (dados.get("apresentante_nome") or None),
         doc_apresentante or None,
         (str(dados.get("apresentante_endereco") or "").strip() or None),
         (str(dados.get("cra_identificacao") or "").strip() or None),
         cedente.get("nome"), cedente.get("documento"), cedente.get("endereco"),
         cedente.get("cep"), cedente.get("cidade"), cedente.get("uf"),
         "RECEBIDO", origem, chave, importacao_id, agora, usuario,
         moeda or None, na_moeda or None,
         do_cheque["cheque_banco_sacado"], do_cheque["cheque_motivo_devolucao"],
         do_cheque["cheque_apresentado_em"], do_cheque["cheque_contra_o_banco"],
         *(((str((dados.get("traducao") or {}).get(c) or "").strip() or None)
            if moeda else None) for c in ("tradutor", "matricula", "data")),
         (1 if moeda and dados.get("moeda_emitido_no_brasil") else None)))
    if not novo:
        return int(titulo_por_origem(bd, origem, chave)["id"])
    titulo_id = int(novo[0]["id"])

    for devedor in dados.get("devedores") or []:
        documento_tipo = ("CNPJ" if devedor.get("CNPJ")
                          else "CPF" if devedor.get("CPF") else None)
        documento_numero = devedor.get("CNPJ") or devedor.get("CPF")
        endereco = (devedor.get("enderecos") or [{}])[0]
        bd.escrever(
            """INSERT INTO pt_devedores(titulo_id, nome, nome_norm,
                   documento_tipo, documento_numero, endereco, bairro, cep,
                   cidade, uf)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (titulo_id, devedor.get("nome"),
             normalizar_nome(devedor.get("nome")),
             documento_tipo, documento_numero,
             endereco.get("endereco"), endereco.get("bairro"),
             endereco.get("cep"), endereco.get("cidade"), endereco.get("uf")))
    return titulo_id


# ----------------------------------------------------------- o protocolo


def numero_do_protocolo(con, dia: str) -> str:
    """O protocolo da casa: AAMMDD mais o sequencial do dia, com 4 digitos.

    E A FORMA QUE ESTA CASA USA HOJE, medida em 25/08/2026 no acervo. No
    E-Oficio o protocolo e `intProtocolo`, igual a `strCB` nos 1.365 (100%), e
    desde 2024 ele e a data de entrada em AAMMDD seguida do sequencial do dia:
    928 dos 931. Antes de 2024 havia outro esquema — `7797140001` para
    14/02/2022 —, que nao se reproduz: o que vale e o que a casa faz agora.

    O NUMERO E O MAIOR DO DIA MAIS UM, e nao a contagem do dia (30/10/2026).
    Contar repetia numero: com `0001` e `0003` gravados, a conta dava `0003`
    outra vez, e o titulo de uma pessoa ficava com o protocolo do de outra. Na
    producao ha um dia assim na forma de hoje, o 02/06/2025, e nove no esquema
    antigo. O maior olha os titulos E os protocolos ja emitidos, para o numero
    nao voltar depois que um titulo sair. O Livro de Protocolo do Protesto tem
    numeracao diaria, e por isso nao ha contador em `nu_numeracao`: a geometria
    dele (quantos por face) e pendencia em aberto.

    SO LE. Quem grava trava antes e chama `_emitir_protocolo`.
    """
    d = str(dia)[:10]
    prefixo = d[2:4] + d[5:7] + d[8:10]
    bd = banco(con)
    numeros = [
        linha["protocolo"].strip()[len(prefixo):]
        for sql in ("SELECT protocolo FROM pt_titulos WHERE protocolo LIKE %s",
                    "SELECT protocolo FROM pt_protocolos_emitidos "
                    "WHERE protocolo LIKE %s")
        for linha in bd.ler(sql, (f"{prefixo}%",))]
    maior = max((int(n) for n in numeros if n.isdigit()), default=0)
    return f"{prefixo}{maior + 1:04d}"


def _emitir_protocolo(bd, titulo_id: int, agora: str) -> str:
    """Emite o protocolo do titulo. ESCREVE. Trava na transacao de quem chama.

    A TRAVA VEM ANTES DA LEITURA: e ela que faz dois apontamentos ao mesmo tempo
    nao lerem o mesmo maior. A chave primaria de `pt_protocolos_emitidos` e a
    protecao no banco, se um dia alguem emitir sem passar por aqui.
    """
    bd.travar("pt_titulos.protocolo")
    protocolo = numero_do_protocolo(bd, agora)
    bd.escrever(
        """INSERT INTO pt_protocolos_emitidos(protocolo, titulo_id, emitido_em)
           VALUES (%s,%s,%s)""", (protocolo, titulo_id, agora))
    bd.escrever("UPDATE pt_titulos SET protocolo=%s WHERE id=%s",
                (protocolo, titulo_id))
    return protocolo


# ----------------------------------------------------------- o apontamento


def _primeiro_devedor(bd, tit: dict) -> dict | None:
    """O titulo do primeiro devedor, ja apontado, se este for o devedor seguinte.

    Recusa apontar o seguinte antes do primeiro: o protocolo e o lugar no livro
    sao os dele. Se o primeiro saiu sem ser apontado, nao ha o que herdar, e o
    seguinte se aponta sozinho.
    """
    primeiro_id = tit.get("titulo_principal_id")
    if not primeiro_id:
        return None
    primeiro = bd.um(
        "SELECT id, numero_titulo, situacao, protocolo FROM pt_titulos WHERE id=%s",
        (int(primeiro_id),))
    if not primeiro:
        return None
    if primeiro["situacao"] == "RECEBIDO":
        raise ProtestoError(
            f"Este título é o devedor seguinte do título "
            f"{primeiro['numero_titulo']}, que ainda não foi apontado. Aponte "
            f"aquele primeiro: os dois ficam com o mesmo protocolo.")
    ato = bd.um(
        """SELECT id, livro_id, folha, verso, numero_ordem, rotulo FROM pt_atos
            WHERE titulo_id=%s AND tipo='APONTAMENTO' AND cancelado=0
            ORDER BY id LIMIT 1""", (int(primeiro_id),))
    if not ato or not (primeiro["protocolo"] or "").strip():
        return None
    return {**primeiro, "lugar": ato}


def _lugar_do_primeiro(bd, ato: dict) -> dict:
    """O lugar do apontamento do primeiro devedor, na forma de `ESC.reservar`.

    O E-OFICIO NAO ABRE LINHA NOVA NO LIVRO para o devedor seguinte: ele fica com
    o livro, a folha e a ordem do primeiro (nos 34 pares do acervo).
    """
    livro = bd.um("SELECT numero FROM nu_livros WHERE id=%s", (ato["livro_id"],))
    return {"livro_id": ato["livro_id"],
            "livro_numero": livro["numero"] if livro else None,
            "folha": ato["folha"], "verso": bool(ato["verso"]),
            "rotulo": ato["rotulo"], "faces": [], "sobra": [],
            "numero_ordem": ato["numero_ordem"], "paginas": 0}


#: O que faz de dois títulos o MESMO título apresentado duas vezes. O credor não entra: o cedente gravado
#: não é confiável no acervo da CRA (ver `protesto_titulos_irmaos`), e espécie, número, vencimento, valor
#: e o documento do devedor já separam um título de outro.
SITUACOES_DO_DUPLICADO = ("APONTADO", "INTIMADO", "PROTESTADO")


def _so_digitos(texto) -> str:
    return "".join(c for c in str(texto or "") if c.isdigit())


def duplicados(con, titulo_id: int) -> list[dict]:
    """Os outros títulos iguais a este que estão em pé: apontados, intimados ou protestados. Só LÊ.

    Mesma espécie, número, vencimento e valor, e um devedor com o mesmo documento. O devedor seguinte do
    mesmo título (o corresponsável) tem outro documento, e não é duplicado.
    """
    bd = banco(con)
    tit = bd.um("SELECT * FROM pt_titulos WHERE id=%s", (int(titulo_id),))
    if not tit:
        return []
    meus = {_so_digitos(d["documento_numero"]) for d in bd.ler(
        "SELECT documento_numero FROM pt_devedores WHERE titulo_id=%s", (int(titulo_id),))} - {""}
    if not meus:
        return []
    candidatos = bd.ler(
        """SELECT id, protocolo, situacao, numero_titulo FROM pt_titulos
            WHERE id <> %s AND especie = %s AND numero_titulo = %s
              AND COALESCE(data_vencimento, '') = %s AND valor_centavos = %s
              AND situacao IN ('APONTADO', 'INTIMADO', 'PROTESTADO')
            ORDER BY id""",
        (int(titulo_id), tit["especie"], tit["numero_titulo"],
         str(tit["data_vencimento"] or ""), int(tit["valor_centavos"] or 0)))
    saida = []
    for c in candidatos:
        deles = {_so_digitos(d["documento_numero"]) for d in bd.ler(
            "SELECT documento_numero FROM pt_devedores WHERE titulo_id=%s", (int(c["id"]),))}
        if meus & deles:
            saida.append(dict(c))
    return saida


def conferir_duplicidade(con, titulo_id: int, *, afirmo: bool = False, afirmacao=None,
                         robo: bool = False) -> dict | None:
    """O TÍTULO APRESENTADO DUAS VEZES (Lei 9.492/1997, art. 9º; a CRA tem as recusas 52 e 53). Só LÊ.

    Decisão do oficial, 03/11/2026 (ensaio de atos do Protesto, defeito 1, «g1»): se o outro está
    PROTESTADO, barra; se está só apontado ou intimado, avisa e pede a afirmação expressa, que pode ser
    a reapresentação de um título retirado. Devolve `{"outros", "afirmacao_expressa"}` quando passou
    afirmando, None quando não há duplicado; recusa com `ProtestoError`.
    """
    outros = duplicados(con, titulo_id)
    if not outros:
        return None
    lista = "; ".join(f"protocolo {o['protocolo'] or '—'} ({o['situacao'].lower()})" for o in outros)
    protestados = [o for o in outros if o["situacao"] == "PROTESTADO"]
    if protestados:
        raise ProtestoError(
            f"Este título já foi apresentado e está PROTESTADO: {lista}. O mesmo título não se protesta "
            f"duas vezes (Lei 9.492/1997, art. 9º; recusa 53 da CRA, «Título já protestado»). Devolva-o "
            f"ao apresentante.")
    import afirmacoes_expressas as AFX
    texto = AFX.validar(
        afirmo, afirmacao, robo=robo, erro=ProtestoError,
        por_que=(f"Este título já está apontado nesta casa: {lista}. Apontá-lo de novo é apresentá-lo em "
                 f"duplicidade (recusa 52 da CRA). Se é a reapresentação de um título retirado, ou outro "
                 f"título com os mesmos dados, diga por quê."))
    return {"outros": outros,
            "afirmacao_expressa": {"regra": "PROTESTO_TITULO_EM_DUPLICIDADE", "afirmacao": texto,
                                   "o_que_faltava": f"título igual já apontado: {lista}"}}


def lancar_apontamento(con, titulo_id: int, *, sv: dict,
                       agora: str, data_extenso: str,
                       usuario: str | None = None,
                       origem: str = "MANUAL",
                       conferir_dobrado: bool = False,
                       afirmo_dobrado: bool = False,
                       afirmacao_dobrado=None,
                       robo: bool = False) -> dict:
    """Lanca o apontamento no Livro de Apontamento. ESCREVE.

    E o primeiro ato da vida do titulo — Lei 9.492/1997, art. 3o. Recusa
    apontar de novo o que ja foi apontado: um titulo tem um apontamento, nao
    dois. O lugar sai de `escrituracao.reservar()`, na serie
    PT_APONTAMENTO — 52 registros por face, sem verso, medido no acervo.

    O ato entra PRIMEIRO na tabela e o lugar depois, como em toda a casa: se
    a reserva falhar por falta de folha, a transacao volta atras inteira e
    nao sobra ato sem lugar.

    A CHAVE DO CENPROT DO TITULO DA CRA NASCE AQUI (30/10/2026): este e o ponto
    unico, tanto do lote recebido (`protesto_remessa._receber_lote`) quanto do
    apontamento pela ficha. Titulo que ja tem chave fica com ela; o de origem
    CENPROT recebe a da Central. Ver `protesto_cenprot.chave_do_apontamento`.

    O DEVEDOR SEGUINTE DO MESMO TITULO fica com o protocolo, a chave e o lugar no
    livro do primeiro, como no E-Oficio. Ver `_primeiro_devedor`.
    """
    bd = banco(con)
    tit = titulo_para_gravar(bd, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    if tit["situacao"] != "RECEBIDO":
        raise ProtestoError(
            f"O título {tit['numero_titulo']} está com situação "
            f"{tit['situacao']} — não se aponta de novo.")
    # O MESMO TÍTULO DUAS VEZES (decisão do oficial, 03/11/2026, «g1»). Só pela ficha
    # (`conferir_dobrado`): o lote da CRA não pode parar a remessa inteira por um título, e lá o
    # caminho é devolver com a irregularidade — pergunta em aberto ao oficial.
    dobrado = (conferir_duplicidade(con, titulo_id, afirmo=afirmo_dobrado,
                                    afirmacao=afirmacao_dobrado, robo=robo)
               if conferir_dobrado else None)
    primeiro = _primeiro_devedor(bd, tit)
    protocolo_de_antes = (tit["protocolo"] or "").strip()

    ato_id = int(bd.escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, origem, criado_em,
               criado_por)
           VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, "APONTAMENTO", agora, origem, agora, usuario))[0]["id"])

    # O PROTOCOLO NASCE AQUI, com o apontamento — e o numero que volta para a
    # CRA na posicao 448 do retorno. Titulo que ja tem protocolo (veio do
    # acervo com ele) fica com o que tinha: renumerar apagaria o que a Central
    # ja conhece.
    if not protocolo_de_antes and primeiro:
        protocolo_de_antes = primeiro["protocolo"].strip()
        bd.escrever("UPDATE pt_titulos SET protocolo=%s WHERE id=%s",
                    (protocolo_de_antes, titulo_id))
    elif not protocolo_de_antes:
        _emitir_protocolo(bd, titulo_id, agora)

    # A TRAVA VEM ANTES DA LEITURA: e ela que faz o sequencial crescer sem
    # repetir, e o segundo devedor do protocolo ver a chave do primeiro.
    # TODA ORIGEM, E NAO SO A CRA - correcao de 03/11/2026. O titulo de origem
    # CENPROT (pedido da Central) e o MANUAL ficavam sem chave, a espera de uma
    # "chave da Central" que nunca chega: a consulta de pedidos nao traz
    # `cd_chave_unica`, e o protocolar a exige. Medido no acervo do E-Oficio:
    # as 91 chaves de titulos de origem CENPROT sao da MESMA sequencia da casa
    # (89 encaixam na ordem cronologica das da CRA, nenhuma repete), com a data
    # do apontamento no fim - a casa e quem as compunha.
    chave = (tit["chave_cenprot"] or "").strip() or None
    if not chave:
        bd.travar("pt_titulos.chave_cenprot")
        chave = PCEN.chave_do_apontamento(
            bd, titulo_id, protocolo_de_antes=protocolo_de_antes, data=agora)
        if chave:
            bd.escrever("UPDATE pt_titulos SET chave_cenprot=%s WHERE id=%s",
                        (chave, titulo_id))

    lugar = (_lugar_do_primeiro(bd, primeiro["lugar"]) if primeiro
             else ESC.reservar(con, SERIE_APONTAMENTO, "pt_atos", ato_id, sv=sv,
                               agora=agora, data_extenso=data_extenso, paginas=1,
                               usuario=usuario))
    bd.escrever(
        """UPDATE pt_atos SET livro_id=%s, folha=%s, verso=%s, numero_ordem=%s,
                              rotulo=%s WHERE id=%s""",
        (lugar["livro_id"], lugar["folha"], int(lugar["verso"]),
         lugar["numero_ordem"], lugar["rotulo"], ato_id))
    # O APONTAMENTO DO DEVEDOR SEGUINTE RESPONDE PELO DO PRIMEIRO (T049): o
    # lugar é o dele, e a coluna o diz.
    if primeiro and bd.tem_coluna("pt_atos", "ato_principal_id"):
        bd.escrever("UPDATE pt_atos SET ato_principal_id=%s WHERE id=%s",
                    (int(primeiro["lugar"]["id"]), ato_id))
    bd.escrever("UPDATE pt_titulos SET situacao='APONTADO' WHERE id=%s",
               (titulo_id,))
    return {"ato_id": ato_id, "titulo_id": titulo_id, "chave_cenprot": chave,
            **lugar, "dobrado": dobrado}


# ------------------------------------------------------------ a intimacao


def lancar_intimacao(con, titulo_id: int, *, modo: str,
                     agora: str, usuario: str | None = None,
                     digital: bool = False, codigo_edital: str | None = None,
                     comprovante: str | None = None,
                     origem: str = "MANUAL") -> dict:
    """Registra uma intimação do título. ESCREVE. NÃO calcula prazo.

    Só registra o que aconteceu — modo, diligência, comprovante —, porque o
    acervo do E-Ofício nunca controlou data de intimação (ver o cabeçalho de
    `pt_schema.py`) e contar o prazo é decisão jurídica do oficial, ainda
    não tomada. Não há trava de "uma só": intimação pessoal sem êxito,
    seguida de edital, são duas linhas, não um erro.

    Não ocupa lugar em livro — o acervo não guarda Livro de Intimação
    separado, só o selo e a taxa de diligência ou de edital.
    """
    if modo not in MODOS_INTIMACAO:
        raise ProtestoError(
            f"Modo de intimação desconhecido: {modo!r}. Os que existem são "
            f"{', '.join(MODOS_INTIMACAO)}.")
    bd = banco(con)
    tit = titulo_para_gravar(bd, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    # A DESISTÊNCIA PENDENTE TRAVA A INTIMAÇÃO (T040, 02/12/2026): um título
    # com DP da CRA aberto foi intimado quatro dias depois, porque só a
    # lavratura do protesto perguntava. Toda intimação passa por aqui — a da
    # ficha, a do aviso entregue, a do edital, a digital e a do AR.
    recusar_se_desistencia_pendente(bd, titulo_id, "INTIMACAO",
                                    numero=tit["numero_titulo"])
    if tit["situacao"] not in ("APONTADO", "INTIMADO"):
        raise ProtestoError(
            f"O título {tit['numero_titulo']} está com situação "
            f"{tit['situacao']} — só se intima título já apontado.")
    if modo == "EDITAL" and not (codigo_edital or "").strip():
        raise ProtestoError(
            "Intimação por edital exige o código do edital.")

    detalhe = {"modo": modo, "digital": bool(digital)}
    if codigo_edital:
        detalhe["codigo_edital"] = codigo_edital.strip()
    if comprovante:
        detalhe["comprovante"] = comprovante.strip()
    # O 17.2 É «POR TÍTULO» (T049, 04/12/2026; Tabela XVII, item 17.2, Lei
    # estadual 9.490/2011): no título com mais de um devedor, cada devedor tem a
    # sua intimação, mas o item e o selo saem uma vez, no primeiro ato de
    # intimação do grupo. Este, se não é o primeiro, aponta para ele e não leva
    # item (`sem_selo_proprio`): a rota não cobra, não difere e não sela.
    com_o_item = PG.intimacao_com_o_item(bd, titulo_id)
    if com_o_item:
        detalhe["item_no_ato"] = int(com_o_item["id"])

    ato_id = int(bd.escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, "INTIMACAO", agora, json.dumps(detalhe, ensure_ascii=False),
         origem, agora, usuario))[0]["id"])
    if com_o_item and bd.tem_coluna("pt_atos", "ato_principal_id"):
        bd.escrever("UPDATE pt_atos SET ato_principal_id=%s WHERE id=%s",
                    (int(com_o_item["id"]), ato_id))
    bd.escrever("UPDATE pt_titulos SET situacao='INTIMADO' WHERE id=%s",
               (titulo_id,))
    return {"ato_id": ato_id, "titulo_id": titulo_id, **detalhe,
            "sem_selo_proprio": bool(com_o_item)}


# --------------------------------------------------- o protesto e a desistencia


def esperando_protesto(con, *, hoje: str,
                       limite: int = 300) -> list[dict]:
    """Os títulos intimados e SEM MOVIMENTAÇÃO desde a intimação. Só LÊ.

    É o passo da tarde do roteiro do oficial: «gerar protesto, sem
    movimentação, calcular, listar, gerar». Até 31/08/2026 ele não tinha tela
    nenhuma, e o título intimado ficava esperando alguém lembrar dele.

    O PRAZO NÃO SE CALCULA AQUI: a lista devolve `dias_desde_a_intimacao`, que
    é contagem. O tríduo — termo inicial e final — é de `protesto_triduo`
    desde a tarefa 56 (23/10/2026), e a tela o acrescenta a cada linha.

    SEM MOVIMENTAÇÃO QUER DIZER SEM ATO POSTERIOR. Não basta a situação estar
    `INTIMADO`: um pagamento lançado hoje muda a situação, mas o que importa é
    que **nenhum ato entrou depois da intimação** — e é assim que a consulta
    pergunta, olhando o `id` do ato, que é a ordem em que eles foram lavrados.
    """
    bd = banco(con)
    linhas = bd.ler(
        """SELECT t.id, t.numero_titulo, t.nosso_numero, t.protocolo,
                  t.especie, t.valor_centavos, t.saldo_centavos, t.situacao,
                  i.data_ato AS data_da_intimacao, i.detalhe_json,
                  i.numero_ordem AS numero_da_intimacao
             FROM pt_titulos t
             JOIN pt_atos i ON i.id = (
                    SELECT MAX(a.id) FROM pt_atos a
                     WHERE a.titulo_id = t.id AND a.tipo = 'INTIMACAO')
            WHERE t.situacao = 'INTIMADO'
              AND NOT EXISTS (SELECT 1 FROM pt_atos d
                               WHERE d.titulo_id = t.id AND d.id > i.id)
              -- A DESISTENCIA PENDENTE NAO ENTRA (T040, 02/12/2026): da
              -- CRA (DP em aberto; a AD nao trava) ou registrada na ficha (balcao,
              -- e-mail, CENPROT). A regua e `SQL_SEM_DESISTENCIA_PENDENTE`.
              AND {SEM_DESISTENCIA}
              -- O DEVEDOR SEGUINTE NAO ENTRA (T049): o protesto e do titulo,
              -- e se lavra no principal, que traz todos os devedores.
              AND NOT {ACESSORIO}
              -- O SUSTADO NAO ENTRA NESTA FILA. O `NOT EXISTS` de cima ja o
              -- tiraria quando a ordem chega DEPOIS da intimacao — mas ela
              -- pode chegar antes, e ai o titulo continuaria aqui. Lei
              -- 9.492/1997, art. 17: sustado nao se protesta.
              AND NOT EXISTS (
                    SELECT 1 FROM pt_atos s
                     WHERE s.titulo_id = t.id AND s.cancelado = 0
                       AND s.tipo = 'SUSTACAO'
                       AND s.id > COALESCE((SELECT MAX(r.id) FROM pt_atos r
                                             WHERE r.titulo_id = t.id
                                               AND r.cancelado = 0
                                               AND r.tipo = 'REVOGACAO_SUSTACAO'
                                            ), 0))
            ORDER BY i.data_ato, t.id
            LIMIT %s""".replace("{SEM_DESISTENCIA}", SQL_SEM_DESISTENCIA_PENDENTE)
          .replace("{ACESSORIO}", PG.SQL_E_ACESSORIO),
        (int(limite),))

    saida = []
    for linha in linhas:
        d = dict(linha)
        d["dias_desde_a_intimacao"] = _dias_entre(d.get("data_da_intimacao"),
                                                  hoje)
        # O MODO DA INTIMAÇÃO — pessoal ou por edital — mora no `detalhe_json`,
        # e não em coluna: `pt_atos` guarda o que varia de um tipo de ato para
        # outro ali. Saber qual dos dois foi importa na tela, porque o edital é
        # a rotina desta casa (1.092 de 1.618 avisos foram publicados).
        try:
            d["modo_da_intimacao"] = (json.loads(d.get("detalhe_json") or "{}")
                                      .get("modo") or "")
        except (TypeError, ValueError):
            d["modo_da_intimacao"] = ""
        # TODOS OS DEVEDORES DO TÍTULO (T049): os do principal e os seguintes.
        d["devedores"] = PG.devedores(bd, d["id"], "nome, documento_numero")
        saida.append(d)
    return saida


def sustacao_revogada(con, *, hoje: str,
                      limite: int = 300) -> list[dict]:
    """Os títulos cuja sustação foi revogada e que ainda não foram protestados.

    **É A LISTA MAIS URGENTE DO PROTESTO**, e até 01/09/2026 ela não existia —
    pior, esses títulos eram invisíveis: depois de sustar e revogar há dois
    atos posteriores à intimação, e a fila do «A protestar» os excluía para
    sempre.

    Lei 9.492/1997, art. 17, § 2º: *«Revogada a ordem de sustação, não há
    necessidade de se proceder a nova intimação do devedor, sendo a lavratura
    e o registro do protesto efetivados até o PRIMEIRO DIA ÚTIL SUBSEQUENTE ao
    do recebimento da revogação (...)»*

    **NÃO HÁ NOVA INTIMAÇÃO**, e isso é do parágrafo: o devedor já sabia da
    apresentação quando entrou com a ação. Por isso o título volta a protestar
    direto, sem repetir o aviso.

    `dias_desde_a_revogacao` é **contagem, e não juízo** — a mesma regra do
    tríduo, que o oficial fixou em 24/08/2026. E conta-se do **recebimento**
    da revogação, que é o que o parágrafo manda, e não da data da decisão.
    """
    bd = banco(con)
    linhas = bd.ler(
        """SELECT t.id, t.numero_titulo, t.nosso_numero, t.protocolo,
                  t.especie, t.valor_centavos, t.saldo_centavos, t.situacao,
                  r.data_ato AS data_da_revogacao, r.detalhe_json
             FROM pt_titulos t
             JOIN pt_atos r ON r.id = (
                    SELECT MAX(a.id) FROM pt_atos a
                     WHERE a.titulo_id = t.id AND a.cancelado = 0
                       AND a.tipo IN ('SUSTACAO','REVOGACAO_SUSTACAO'))
            WHERE r.tipo = 'REVOGACAO_SUSTACAO'
              AND t.situacao NOT IN ('PROTESTADO','PAGO','CANCELADO',
                                     'DESISTIDO','RETIRADO','DEVOLVIDO')
              -- a desistencia pendente tambem nao se protesta (T040)
              AND {SEM_DESISTENCIA}
            ORDER BY r.data_ato, t.id
            LIMIT %s""".replace("{SEM_DESISTENCIA}", SQL_SEM_DESISTENCIA_PENDENTE),
        (int(limite),))

    saida = []
    for linha in linhas:
        d = dict(linha)
        d["dias_desde_a_revogacao"] = _dias_entre(d.get("data_da_revogacao"),
                                                  hoje)
        try:
            ordem = json.loads(d.get("detalhe_json") or "{}")
        except (TypeError, ValueError):
            ordem = {}
        d["juizo"] = ordem.get("juizo") or ""
        d["processo"] = ordem.get("processo") or ""
        d["devedores"] = [dict(x) for x in bd.ler(
            "SELECT nome, documento_numero FROM pt_devedores WHERE titulo_id=%s "
            "ORDER BY id",
            (d["id"],))]
        saida.append(d)
    return saida


def sustados(con, limite: int = 300) -> list[dict]:
    """Os títulos com o protesto sustado por ordem judicial. Só LÊ.

    Eles ficam **à disposição do Juízo** (art. 17, caput), e não se pagam, não
    se protestam e não se retiram sem autorização judicial (§ 1º). Uma lista
    própria existe porque eles não aparecem em nenhuma outra: saíram da fila
    do «A protestar» de propósito, e sem esta tela ninguém sabe que existem.
    """
    bd = banco(con)
    linhas = bd.ler(
        """SELECT t.id, t.numero_titulo, t.nosso_numero, t.protocolo,
                  t.especie, t.saldo_centavos, t.situacao,
                  s.data_ato AS data_da_sustacao, s.detalhe_json
             FROM pt_titulos t
             JOIN pt_atos s ON s.id = (
                    SELECT MAX(a.id) FROM pt_atos a
                     WHERE a.titulo_id = t.id AND a.cancelado = 0
                       AND a.tipo IN ('SUSTACAO','REVOGACAO_SUSTACAO'))
            WHERE s.tipo = 'SUSTACAO'
            ORDER BY s.data_ato, t.id
            LIMIT %s""", (int(limite),))
    saida = []
    for linha in linhas:
        d = dict(linha)
        try:
            ordem = json.loads(d.get("detalhe_json") or "{}")
        except (TypeError, ValueError):
            ordem = {}
        d["juizo"] = ordem.get("juizo") or ""
        d["processo"] = ordem.get("processo") or ""
        d["devedores"] = [dict(x) for x in bd.ler(
            "SELECT nome, documento_numero FROM pt_devedores WHERE titulo_id=%s "
            "ORDER BY id",
            (d["id"],))]
        saida.append(d)
    return saida


def _dias_entre(de: Any, ate: Any) -> int | None:
    """Quantos dias correram. CONTAGEM, e não juízo sobre o prazo.

    Devolve None quando falta uma das datas — e None não vira zero na tela:
    zero diria «foi intimado hoje», que é afirmação, e não saber é outra coisa.
    """
    try:
        a = date.fromisoformat(str(de or "")[:10])
        b = date.fromisoformat(str(ate or "")[:10])
    except ValueError:
        return None
    return (b - a).days


def _ordem_em_vigor(con, titulo_id: int,
                    ordem: str) -> dict | None:
    """A ordem judicial daquele tipo que está valendo, ou None. Só LÊ.

    VALE A ÚLTIMA PALAVRA DO JUÍZO, e é por isso que se olha o ato mais
    recente entre os dois — a ordem e a revogação dela — e não se conta
    quantos há de cada. A mesma ordem pode ser dada, revogada e dada de novo;
    somar daria a resposta errada na segunda vez.
    """
    revogacao = ORDEM_JUDICIAL_E_A_REVOGACAO[ordem]
    linha = banco(con).um(
        """SELECT id, tipo, data_ato, detalhe_json, ordem_carater,
                  ordem_manda_negativa, ordem_segredo_de_justica,
                  ordem_marcada_em, ordem_marcada_por
             FROM pt_atos
            WHERE titulo_id = %s AND tipo IN (%s, %s) AND cancelado = 0
            ORDER BY id DESC LIMIT 1""",
        (int(titulo_id), ordem, revogacao))
    if linha is None or linha["tipo"] != ordem:
        return None
    d = dict(linha)
    try:
        d.update(json.loads(d.get("detalhe_json") or "{}"))
    except (TypeError, ValueError):
        pass
    # A MARCA DO CNN art. 263-K vem das colunas (LH13), e o detalhe não a
    # sobrepõe: o que se marcou depois é o que vale.
    for coluna in ("ordem_carater", "ordem_manda_negativa",
                   "ordem_segredo_de_justica", "ordem_marcada_em",
                   "ordem_marcada_por"):
        d[coluna] = linha[coluna]
    return d


def sustacao_em_vigor(con, titulo_id: int) -> dict | None:
    """A ordem que IMPEDE o protesto — art. 17. Só LÊ."""
    return _ordem_em_vigor(con, titulo_id, "SUSTACAO")


def efeito_suspensivo_em_vigor(con,
                               titulo_id: int) -> dict | None:
    """A ordem que SUSPENDE OS EFEITOS de um protesto já lavrado. Só LÊ.

    É o outro instituto, e **esta casa nunca o usou**: o único caso do acervo,
    de 18/08/2025, é uma SUSTAÇÃO — o título nunca chegou a ser protestado.

    Ele existe assim mesmo, e por razão que não depende de frequência: o
    registro fica no livro, e o que para é a **publicidade** dele — quem lê
    isto é a certidão, o papel que faz o banco negar crédito.
    """
    return _ordem_em_vigor(con, titulo_id, "EFEITO_SUSPENSIVO")


def _recusar_se_sustado(con, titulo_id: int,
                        que_ato: str) -> None:
    """Lei 9.492/1997, art. 17, § 1º. Recusa com a ordem na mensagem.

    A MENSAGEM DIZ QUAL É A ORDEM, e não só que existe uma: quem está no
    balcão com o cliente na frente precisa do juízo e do processo para
    explicar, e para pedir a autorização judicial que o parágrafo exige.
    """
    ordem = sustacao_em_vigor(con, titulo_id)
    if not ordem:
        return
    # O PARTICÍPIO CONCORDA COM O ATO (ensaio de atos do Protesto, 03/11/2026, observação O6): saía
    # «a desistência não pode ser lançado». O ato chega com o artigo, e é ele que diz o gênero.
    lancado = "lançada" if que_ato.strip().lower().startswith("a ") else "lançado"
    onde = " ".join(x for x in (str(ordem.get("juizo") or "").strip(),
                                str(ordem.get("processo") or "").strip()) if x)
    raise ProtestoError(
        f"Este título está com o protesto SUSTADO por ordem judicial"
        f"{(' — ' + onde) if onde else ''}, recebida em "
        f"{ordem.get('data_ato') or 'data não informada'}. "
        f"Pela Lei 9.492/1997, art. 17, § 1º, ele só pode ser pago, "
        f"protestado ou retirado COM AUTORIZAÇÃO JUDICIAL — e por isso "
        f"{que_ato} não pode ser {lancado} aqui. Se a ordem foi revogada, "
        f"registre a revogação antes.")


def lancar_sustacao(con, titulo_id: int, *,
                    juizo: str, processo: str, agora: str,
                    recebido_em: str | None = None,
                    observacao: str | None = None,
                    usuario: str | None = None,
                    origem: str = "MANUAL") -> dict:
    """Registra a ordem judicial que susta o protesto. ESCREVE.

    Lei 9.492/1997, art. 17: *«Permanecerão no Tabelionato, à disposição do
    Juízo respectivo, os títulos ou documentos de dívida cujo protesto for
    judicialmente sustado.»*

    O JUÍZO E O PROCESSO SÃO OBRIGATÓRIOS, e não é burocracia: a sustação só
    se levanta por ordem do mesmo juízo, e sem o número do processo o balcão
    não tem como conferir a procedência do mandado nem como pedir a
    autorização que o § 1º exige. **Um campo em branco aqui vira, meses
    depois, um título parado que ninguém sabe por quê.**

    E O SISTEMA NÃO JULGA A ORDEM. Ela vem do juiz; ao tabelião cabe cumprir.
    Este módulo não pergunta se ela procede — pergunta apenas de quem é.

    **NÃO SE SUSTA DUAS VEZES.** Se já há ordem em vigor, a segunda seria um
    registro que não muda nada e que faz a ficha contar duas.
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    acessorios = _acessorios_do_ato(con, titulo_id, "a ordem de sustação")
    if sustacao_em_vigor(con, titulo_id):
        raise ProtestoError(
            f"O título {tit['numero_titulo']} já está sustado por ordem "
            f"judicial. Para mudar a ordem, registre primeiro a revogação.")
    quem = str(juizo or "").strip()
    autos = str(processo or "").strip()
    if not quem or not autos:
        raise ProtestoError(
            "Informe o juízo e o número do processo da ordem de sustação. "
            "Sem eles não há como conferir a procedência do mandado, nem "
            "como pedir depois a autorização judicial que o art. 17, § 1º, "
            "da Lei 9.492/1997 exige para pagar, protestar ou retirar.")

    detalhe = json.dumps({"juizo": quem, "processo": autos,
                          "observacao": str(observacao or "").strip()},
                         ensure_ascii=False)
    ato_id = int(banco(con).escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,'SUSTACAO',%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, recebido_em or agora, detalhe, origem, agora, usuario))[0]["id"])
    PG.espelhar(con, ato_id, _em_aberto(con, acessorios), situacao=None)
    return {"ato_id": ato_id, "titulo_id": titulo_id,
            "juizo": quem, "processo": autos}


def lancar_revogacao_sustacao(con, titulo_id: int, *,
                              agora: str, recebido_em: str | None = None,
                              observacao: str | None = None,
                              usuario: str | None = None,
                              origem: str = "MANUAL") -> dict:
    """Registra a revogação da ordem de sustação. ESCREVE.

    Lei 9.492/1997, art. 17, § 2º: *«Revogada a ordem de sustação, não há
    necessidade de se proceder a nova intimação do devedor, sendo a lavratura
    e o registro do protesto efetivados até o primeiro dia útil subsequente ao
    do recebimento da revogação (...)»*

    **A DATA DO RECEBIMENTO É O QUE CONTA**, e não a da decisão: é dela que o
    parágrafo faz correr o prazo. Por isso ela é campo próprio — o mandado
    pode levar dias para chegar, e o prazo é de um dia útil.

    **NÃO SE PROTESTA SOZINHO.** O prazo é curto e está na lei, mas quem lavra
    é quem assina — a mesma regra do tríduo, que o oficial fixou em
    24/08/2026. O sistema conta e mostra; a tela «A protestar» destaca.

    E NÃO SE REVOGA O QUE NÃO ESTÁ SUSTADO: seria registrar o levantamento de
    uma ordem que não existe.
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    acessorios = _acessorios_do_ato(con, titulo_id, "a revogação da sustação")
    ordem = sustacao_em_vigor(con, titulo_id)
    if not ordem:
        raise ProtestoError(
            f"O título {tit['numero_titulo']} não está sustado — não há "
            f"ordem de sustação em vigor para revogar.")

    detalhe = json.dumps({"juizo": ordem.get("juizo", ""),
                          "processo": ordem.get("processo", ""),
                          "sustacao_ato_id": ordem.get("id"),
                          "observacao": str(observacao or "").strip()},
                         ensure_ascii=False)
    ato_id = int(banco(con).escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,'REVOGACAO_SUSTACAO',%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, recebido_em or agora, detalhe, origem, agora, usuario))[0]["id"])
    PG.espelhar(con, ato_id, [a for a in _em_aberto(con, acessorios)
                              if sustacao_em_vigor(con, a)], situacao=None)
    return {"ato_id": ato_id, "titulo_id": titulo_id,
            "recebido_em": recebido_em or agora}


def _marca_da_ordem(carater: Any) -> str:
    """O caráter da decisão, validado (CNN art. 263-K). Só calcula.

    OBRIGATÓRIO NA ORDEM NOVA (LH13, 21/10/2026): é ele que decide se o
    protesto sai na certidão a terceiro como sustação precária ou se fica
    fora, e o escrevente que lança a ordem é quem tem o mandado na mão. Sem a
    marca, a certidão faria a escolha por ele.
    """
    c = str(carater or "").strip().upper()
    if c not in CARATER_DA_ORDEM:
        raise ProtestoError(
            "Informe o caráter da decisão judicial: provisória (liminar, tutela "
            "de urgência) ou definitiva. Pelo Código Nacional de Normas, art. "
            "263-K, é ele que decide a certidão: a provisória sai como «CONSTA "
            "COM SUSTAÇÃO JUDICIAL PRECÁRIA», e a definitiva fica fora dela.")
    return c


def lancar_efeito_suspensivo(con, titulo_id: int, *,
                            juizo: str, processo: str, agora: str,
                            carater: str | None = None,
                            manda_negativa: Any = False,
                            segredo_de_justica: Any = False,
                            recebido_em: str | None = None,
                            observacao: str | None = None,
                            usuario: str | None = None,
                            origem: str = "MANUAL") -> dict:
    """Suspende os EFEITOS de um protesto já lavrado, por ordem judicial.

    **E A ORDEM VEM MARCADA** (LH13, 21/10/2026 — CNN art. 263-K): o
    `carater` (PROVISORIA × DEFINITIVA, obrigatório), se ela manda
    expressamente emitir certidão negativa e se o processo corre em segredo
    de justiça. A marca mora nas colunas `ordem_*` do ato, e é a certidão que
    a lê (`protesto_certidao.buscar`).

    A sustação impede o ato; esta ordem chega **depois** dele.

    **E esta casa nunca a usou**: o único caso do acervo, de 18/08/2025, é uma
    sustação — o título nunca foi protestado, e hoje está PAGO. Ela existe
    porque o dano que evita não depende de frequência.

    **O REGISTRO NÃO SAI DO LIVRO.** O que para é a publicidade: o
    cumprimento da ordem recebida depois da lavratura se dá por **averbação,
    de ofício, no respectivo registro**, consignando que os efeitos do
    protesto foram suspensos por determinação judicial. Apagar o protesto
    seria fazer sumir um ato lavrado; deixá-lo publicando é o dano que o juiz
    mandou parar.

    **SÓ CABE SOBRE TÍTULO PROTESTADO.** Antes do protesto o instituto é
    outro — a sustação —, e usar um pelo outro faria a certidão dizer que há
    efeito suspenso sobre um protesto que não existe.
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    acessorios = _acessorios_do_ato(con, titulo_id, "a ordem judicial")
    protestado = banco(con).um(
        """SELECT 1 AS um FROM pt_atos WHERE titulo_id=%s AND tipo='PROTESTO'
            AND cancelado = 0 ORDER BY id LIMIT 1""", (int(titulo_id),))
    if not protestado:
        raise ProtestoError(
            f"O título {tit['numero_titulo']} não tem protesto lavrado — não "
            f"há efeito a suspender. Antes do protesto a ordem judicial é de "
            f"SUSTAÇÃO, que impede o ato: registre-a como sustação.")
    if efeito_suspensivo_em_vigor(con, titulo_id):
        raise ProtestoError(
            f"Os efeitos do protesto do título {tit['numero_titulo']} já "
            f"estão suspensos por ordem judicial. Para mudar a ordem, "
            f"registre primeiro a revogação.")
    quem = str(juizo or "").strip()
    autos = str(processo or "").strip()
    if not quem or not autos:
        raise ProtestoError(
            "Informe o juízo e o número do processo da ordem. Sem eles a "
            "certidão não tem como dizer de quem é a determinação que "
            "suspendeu os efeitos deste protesto.")
    marca = _marca_da_ordem(carater)

    detalhe = json.dumps({"juizo": quem, "processo": autos,
                          "observacao": str(observacao or "").strip()},
                         ensure_ascii=False)
    ato_id = int(banco(con).escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por, ordem_carater,
               ordem_manda_negativa, ordem_segredo_de_justica,
               ordem_marcada_em, ordem_marcada_por)
           VALUES (%s,'EFEITO_SUSPENSIVO',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (titulo_id, recebido_em or agora, detalhe, origem, agora, usuario,
         marca, int(bool(manda_negativa)), int(bool(segredo_de_justica)),
         agora, usuario))[0]["id"])
    PG.espelhar(con, ato_id, [a for a in acessorios if protesto_em_pe(con, a)],
                situacao=None)
    return {"ato_id": ato_id, "titulo_id": titulo_id,
            "juizo": quem, "processo": autos, "carater": marca}


def marcar_ordem_judicial(con, ato_id: int, *, carater: str,
                          manda_negativa: Any = False,
                          segredo_de_justica: Any = False, agora: str,
                          usuario: str | None = None) -> dict:
    """Marca (ou corrige a marca de) uma ordem de efeito suspensivo. ESCREVE.

    É A PORTA DAS ORDENS LANÇADAS ANTES DE 21/10/2026 (LH13): elas não têm a
    marca do CNN art. 263-K, e por isso continuam como sempre — o protesto
    fora da certidão — até alguém ler o mandado e dizer se a decisão é
    provisória ou definitiva. A mesma porta corrige a marca posta errada.

    O ATO NÃO SE REESCREVE: o juízo, o processo e a data de recebimento
    ficam como foram lançados; muda só a marca, com quem a pôs e quando. A
    certidão já emitida também não muda — o teor dela congelou na emissão.

    AS TRAVAS NA ORDEM DA CASA: o título primeiro (`titulo_para_gravar`), o
    ato depois — a mesma ordem de todo `lancar_*`.
    """
    bd = banco(con)
    ato = bd.um("SELECT id, titulo_id FROM pt_atos WHERE id = %s",
                (int(ato_id),))
    if not ato:
        raise ProtestoError(f"Ordem judicial {ato_id} não encontrada.")
    tit = titulo_para_gravar(con, int(ato["titulo_id"]))
    bd._escrita()
    ordem = bd.um(
        """SELECT id, tipo, cancelado FROM pt_atos WHERE id = %s FOR UPDATE""",
        (int(ato_id),))
    if ordem["tipo"] != "EFEITO_SUSPENSIVO" or int(ordem["cancelado"] or 0):
        raise ProtestoError(
            "Só a ordem judicial que suspendeu os efeitos de um protesto "
            "lavrado leva a marca do art. 263-K do Código Nacional de Normas "
            "— e esta não é uma, ou foi anulada.")
    marca = _marca_da_ordem(carater)
    bd.escrever(
        """UPDATE pt_atos SET ordem_carater = %s, ordem_manda_negativa = %s,
                  ordem_segredo_de_justica = %s, ordem_marcada_em = %s,
                  ordem_marcada_por = %s
            WHERE id = %s""",
        (marca, int(bool(manda_negativa)), int(bool(segredo_de_justica)),
         agora, usuario, int(ato_id)))
    return {"ato_id": int(ato_id), "titulo_id": int(ato["titulo_id"]),
            "numero_titulo": (tit or {}).get("numero_titulo"),
            "carater": marca, "manda_negativa": bool(manda_negativa),
            "segredo_de_justica": bool(segredo_de_justica)}


def ordens_sem_marca(con, limite: int = 300) -> list[dict]:
    """As ordens de efeito suspensivo EM VIGOR que ainda não têm a marca do
    CNN art. 263-K. Só LÊ.

    Elas são as lançadas antes de 21/10/2026 (LH13), e o protesto delas fica
    FORA da certidão, como ficava — mas se a decisão for provisória, o certo
    hoje é a certidão dizer «CONSTA COM SUSTAÇÃO JUDICIAL PRECÁRIA». A lista
    existe para a tela avisar: sem ela, ninguém sabe que há ordem a marcar.

    EM VIGOR é a última palavra do juízo (a ordem, e não a revogação dela), e
    só sobre protesto em pé — o cancelado não sai em certidão nenhuma.
    """
    return banco(con).ler(
        """SELECT a.id AS ato_id, a.titulo_id, a.data_ato, a.detalhe_json,
                  t.numero_titulo, t.protocolo
             FROM pt_atos a
             JOIN pt_titulos t ON t.id = a.titulo_id
            WHERE a.tipo = 'EFEITO_SUSPENSIVO' AND a.cancelado = 0
              AND a.ordem_carater IS NULL
              AND a.id = (SELECT max(b.id) FROM pt_atos b
                           WHERE b.titulo_id = a.titulo_id AND b.cancelado = 0
                             AND b.tipo IN ('EFEITO_SUSPENSIVO',
                                            'REVOGACAO_EFEITO_SUSPENSIVO'))
              AND NOT EXISTS (SELECT 1 FROM pt_atos c
                               WHERE c.titulo_id = a.titulo_id
                                 AND c.tipo = 'CANCELAMENTO' AND c.cancelado = 0)
            ORDER BY a.data_ato, a.id
            LIMIT %s""", (int(limite),))


def lancar_revogacao_efeito_suspensivo(
        con, titulo_id: int, *, agora: str,
        recebido_em: str | None = None, observacao: str | None = None,
        usuario: str | None = None, origem: str = "MANUAL") -> dict:
    """Revoga a suspensão dos efeitos: o protesto volta a publicar. ESCREVE.

    E é por isso que ela é ato próprio, e não um `UPDATE`: o dia em que o
    protesto voltou a valer é fato que a certidão de amanhã pode ter de
    explicar.
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    acessorios = _acessorios_do_ato(con, titulo_id, "a revogação da ordem")
    ordem = efeito_suspensivo_em_vigor(con, titulo_id)
    if not ordem:
        raise ProtestoError(
            f"O protesto do título {tit['numero_titulo']} não está com os "
            f"efeitos suspensos — não há o que revogar.")
    detalhe = json.dumps({"juizo": ordem.get("juizo", ""),
                          "processo": ordem.get("processo", ""),
                          "efeito_ato_id": ordem.get("id"),
                          "observacao": str(observacao or "").strip()},
                         ensure_ascii=False)
    ato_id = int(banco(con).escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,'REVOGACAO_EFEITO_SUSPENSIVO',%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, recebido_em or agora, detalhe, origem, agora, usuario))[0]["id"])
    PG.espelhar(con, ato_id, [a for a in acessorios
                              if efeito_suspensivo_em_vigor(con, a)], situacao=None)
    return {"ato_id": ato_id, "titulo_id": titulo_id}


ATOS_SO_DEPOIS_DO_CAIXA = frozenset({"DESISTENCIA", "CANCELAMENTO"})


def tem_pagamento_no_caixa(con, ato_id: int) -> bool:
    """O ato já tem lançamento de emolumento VIVO no caixa? Só LÊ.

    Estornado ou excluído não é pagamento (verificação do #652, A4).
    """
    return banco(con).um(
        """SELECT id FROM cx_lancamentos
            WHERE origem = 'ATO' AND origem_chave LIKE %s
              AND COALESCE(estornado, 0) = 0 AND COALESCE(excluido, 0) = 0
            LIMIT 1""",
        (f"pt_atos:{int(ato_id)}:%",)) is not None


def pago_no_protocolo(con, protocolo_id: int | None, itens: list[int]) -> bool:
    """O ato vem de um item JÁ QUITADO do protocolo geral do caixa? Só LÊ.

    É o caminho de todo dia: o cliente paga no protocolo, e a ficha lança o ato com o item
    marcado. Sem item marcado, vale qualquer item quitado e ainda não usado do protocolo —
    o mesmo critério com que o selo escolhe os itens (`_itens_para_selar`).
    """
    if protocolo_id is None or not banco(con).tem_tabela("cx_protocolo_atos"):
        return False
    sql = """SELECT id FROM cx_protocolo_atos
              WHERE protocolo_id = %s AND usado_em IS NULL
                AND COALESCE(quitado, 0) = 1"""
    parametros: list = [int(protocolo_id)]
    if itens:
        sql += " AND id IN (" + ",".join(["%s"] * len(itens)) + ")"
        parametros += [int(i) for i in itens]
    return banco(con).um(sql + " LIMIT 1", parametros) is not None


# ------------------------------------------ a desistência pendente (T040)
#
# OS TRÊS FUROS DE 02/12/2026. Até aqui só `lancar_protesto` olhava a
# desistência, e só a da CRA (`desistencia_aguardando_caixa`, #373, que esta
# régua substituiu): o título com DP aberto pôde ser INTIMADO (a
# intimação não perguntava), e a desistência que chega pelo balcão, por
# e-mail ou pela CENPROT não era vista por trava nenhuma até a escrevente
# aplicá-la. A régua agora é UMA — `desistencia_pendente` —, e a lavratura,
# a intimação (pessoal, por edital, digital, pelo AR), o aviso e as filas do
# «a intimar» e do «a protestar» perguntam a ela.
#
# DE ONDE PODE VIR
#   CRA     `pt_cra_pedidos` em aberto, tipo DP (a desistência) — o mesmo que
#           o gestor cobra em `gestor_protesto._cra_desistencia_sem_baixa`.
#           A AD (o credor AUTORIZOU a desistência) NÃO TRAVA — decisão do
#           titular, 02/12/2026: «Só o DP trava». Na AD a desistência depende
#           de o devedor pagar as custas (Lei 9.492/1997, art. 16): sem o
#           pagamento não houve desistência, e o título segue. Ela continua
#           na ficha e em «Pedidos da CRA», e o gestor a mostra como aviso.
#   o resto `pt_desistencias_recebidas`: o pedido que a escrevente registrou
#           na ficha (balcão, e-mail, CENPROT, outro meio), PENDENTE
#           (`protesto_desistencia_recebida`).
# FECHA quando o título fica DESISTIDO — pelo fluxo de desistência que já
# existe —, ou quando alguém registra por que ela não se aplica (TRATADO na
# lista da CRA, RECUSADO na ficha).

TIPOS_DA_CRA_QUE_SAO_DESISTENCIA = ("DP",)
# Os estados em aberto de `protesto_cra_pedidos.ESTADOS_ABERTOS`, escritos
# aqui porque aquele módulo importa este.
_ABERTOS_DA_CRA = ("PENDENTE", "AGUARDANDO_DEVEDOR")
FRASE_NAO_SE_INTIMA = "tem desistência pendente; não se intima"
FRASE_NAO_SE_PROTESTA = "tem desistência pendente; não se protesta"
#: Os atos que a desistência pendente tira da ficha — o domínio os recusa.
ATOS_QUE_A_DESISTENCIA_PENDENTE_BLOQUEIA = ("INTIMACAO", "PROTESTO")
#: O nome de cada canal do pedido registrado na ficha.
CANAIS_DA_DESISTENCIA = {"BALCAO": "no balcão", "EMAIL": "por e-mail",
                         "CENPROT": "pela CENPROT", "OUTRO": "por outro meio"}

#: O pedaço de SQL das filas: o título `t` SEM desistência pendente. As duas
#: tabelas nascem com o esquema do Protesto (`pt_schema`).
SQL_SEM_DESISTENCIA_PENDENTE = (
    "NOT EXISTS (SELECT 1 FROM pt_cra_pedidos dp_ "
    "WHERE dp_.titulo_id = t.id AND dp_.tipo = 'DP' "
    "AND dp_.estado IN ('PENDENTE', 'AGUARDANDO_DEVEDOR')) "
    "AND NOT EXISTS (SELECT 1 FROM pt_desistencias_recebidas dr_ "
    "WHERE dr_.titulo_id = t.id AND dr_.estado = 'PENDENTE')")


def _dia_br(iso: Any) -> str:
    s = str(iso or "")[:10]
    return f"{s[8:10]}/{s[5:7]}/{s[:4]}" if len(s) == 10 else "data não lida"


def desistencias_pendentes(con, titulo_ids: Any = None) -> dict[int, dict]:
    """As desistências pendentes, por título — de todos, ou dos `titulo_ids`.
    Só LÊ. É a régua de `desistencia_pendente`, para as listas.

    Cada título traz a mais antiga (`origem`, `tipo`, `tabela`, `pedido_id`,
    `recebido_em`, `descricao`) e `todas`. Título já DESISTIDO não tem
    pendência: o pedido se cumpriu pelo ato.
    """
    bd = banco(con)
    filtro, args = "", []
    if titulo_ids is not None:
        ids = sorted({int(i) for i in titulo_ids})
        if not ids:
            return {}
        filtro = f" AND t.id IN ({','.join(['%s'] * len(ids))})"
        args = ids
    achadas: list[dict] = []
    if bd.tem_tabela("pt_cra_pedidos"):
        for p in bd.ler(
                f"""SELECT p.id, p.tipo, p.titulo_id, p.recebido_em,
                          c.nome_pedido AS arquivo
                     FROM pt_cra_pedidos p
                     JOIN pt_titulos t ON t.id = p.titulo_id
                     LEFT JOIN pt_cra_consultas c ON c.id = p.consulta_id
                    WHERE p.tipo = %s AND p.estado IN (%s, %s)
                      AND t.situacao <> 'DESISTIDO'{filtro}
                    ORDER BY p.recebido_em, p.id""",
                (*TIPOS_DA_CRA_QUE_SAO_DESISTENCIA, *_ABERTOS_DA_CRA, *args)):
            nome = "desistência"
            achadas.append({
                "titulo_id": int(p["titulo_id"]), "origem": "CRA",
                "tipo": p["tipo"], "tabela": "pt_cra_pedidos",
                "pedido_id": int(p["id"]), "recebido_em": p["recebido_em"],
                "descricao": (f"{nome} da CRA ({p['tipo']}"
                              + (f", arquivo {p['arquivo']}" if p["arquivo"]
                                 else "")
                              + f") recebida em {_dia_br(p['recebido_em'])}")})
    if bd.tem_tabela("pt_desistencias_recebidas"):
        for p in bd.ler(
                f"""SELECT p.id, p.titulo_id, p.recebido_em, p.canal,
                          p.quem_pediu
                     FROM pt_desistencias_recebidas p
                     JOIN pt_titulos t ON t.id = p.titulo_id
                    WHERE p.estado = 'PENDENTE'
                      AND t.situacao <> 'DESISTIDO'{filtro}
                    ORDER BY p.recebido_em, p.id""", args):
            como = CANAIS_DA_DESISTENCIA.get(str(p["canal"] or ""),
                                             "por outro meio")
            achadas.append({
                "titulo_id": int(p["titulo_id"]), "origem": str(p["canal"]),
                "tipo": "FICHA", "tabela": "pt_desistencias_recebidas",
                "pedido_id": int(p["id"]), "recebido_em": p["recebido_em"],
                "descricao": (f"pedido de desistência recebido {como} em "
                              f"{_dia_br(p['recebido_em'])}, registrado na "
                              f"ficha")})
    saida: dict[int, dict] = {}
    for d in sorted(achadas, key=lambda x: (str(x["recebido_em"] or ""),
                                            x["tabela"], x["pedido_id"])):
        if d["titulo_id"] in saida:
            saida[d["titulo_id"]]["todas"].append(d)
        else:
            saida[d["titulo_id"]] = {**d, "todas": [d]}
    return saida


def desistencia_pendente(con, titulo_id: int) -> dict | None:
    """O título tem desistência pendente, e de onde ela veio? Só LÊ.

    A RÉGUA ÚNICA (T040, 02/12/2026): a lavratura do protesto, a intimação,
    o aviso, o edital, o AR, a Intimação Digital e as filas perguntam aqui —
    duas réguas para a mesma pergunta divergiriam no primeiro conserto.
    Devolve None, ou a mais antiga (ver `desistencias_pendentes`).
    """
    return desistencias_pendentes(con, [int(titulo_id)]).get(int(titulo_id))


def frase_da_desistencia_pendente(numero: Any, d: dict, ato: str) -> str:
    """A recusa, com a frase do balcão e de onde veio. Só calcula."""
    frase = (FRASE_NAO_SE_PROTESTA if ato == "PROTESTO"
             else FRASE_NAO_SE_INTIMA)
    outras = len(d.get("todas") or []) - 1
    return (f"O título {numero} {frase} — {d['descricao']}"
            + (f" (e mais {outras})" if outras > 0 else "")
            + ". A desistência se aplica na ficha do título, com o caixa "
              "aberto; se ela não cabe, registre ali o motivo.")


def recusar_se_desistencia_pendente(con, titulo_id: int, ato: str, *,
                                    numero: Any = None) -> None:
    """Levanta `ProtestoError` se há desistência pendente. Só LÊ."""
    d = desistencia_pendente(con, titulo_id)
    if d:
        raise ProtestoError(frase_da_desistencia_pendente(
            numero if numero is not None else titulo_id, d, ato))


# ------------------------------------------- o título com mais de um devedor
#
# T049 (ordem do titular, 04/12/2026, «caminho B»). O devedor seguinte é
# ACESSÓRIO do principal: o protesto, o pagamento, a desistência, o
# cancelamento e as ordens judiciais se lançam no principal e valem para o
# grupo, com um ato, um lugar no livro, um selo e um devido. O acessório
# recebe a cópia (`protesto_grupo.espelhar`). Lançado direto no acessório, o
# ato é recusado com a frase que diz onde lançar. Ver `protesto_grupo`.


def _acessorios_do_ato(con, titulo_id: int, o_ato: str) -> list[int]:
    """Recusa o ato lançado no acessório; no principal, prende e devolve os
    acessórios do grupo (vazio no título de um devedor)."""
    g = PG.grupo(con, titulo_id)
    if not g:
        return []
    if g["e_acessorio"]:
        raise ProtestoError(PG.frase_do_acessorio(g, o_ato))
    for acc in g["acessorios"]:
        titulo_para_gravar(con, acc)
    return list(g["acessorios"])


def _em_aberto(con, acessorios: list[int]) -> list[int]:
    """Os acessórios que ainda não chegaram a uma situação final. Só LÊ."""
    return [a for a in acessorios
            if (titulo(con, a) or {}).get("situacao") not in SITUACOES_FINAIS]


def _nome_do_devedor(con, titulo_id: int) -> str:
    d = banco(con).um("SELECT nome FROM pt_devedores WHERE titulo_id=%s "
                      "ORDER BY id LIMIT 1", (int(titulo_id),))
    return str((d or {}).get("nome") or f"título {titulo_id}")


def _conferir_acessorios_para_o_protesto(con, acessorios: list[int], *,
                                          hoje: str, conferir_triduo: bool) -> None:
    """O protesto do título nomeia todos os devedores: cada devedor seguinte tem
    de estar intimado, com a prova, fora do prazo de pagar e sem ordem ou
    desistência que o impeça. Só LÊ; recusa com a frase do devedor."""
    import protesto_pix as PIX
    import protesto_prova as PROVA
    import protesto_triduo as TRIDUO
    for acc in acessorios:
        t = titulo(con, acc) or {}
        nome = _nome_do_devedor(con, acc)
        recusar_se_desistencia_pendente(con, acc, "PROTESTO",
                                        numero=t.get("numero_titulo"))
        _recusar_se_sustado(con, acc, "o protesto")
        if t.get("situacao") != "INTIMADO":
            raise ProtestoError(
                f"O devedor seguinte deste título, {nome}, está com situação "
                f"{t.get('situacao')}. O protesto é um só e nomeia todos os "
                f"devedores (Lei 9.492/1997, art. 21, § 4º): intime-o antes — "
                f"cada devedor recebe a sua intimação.")
        PIX.recusar_se_esperando(con, acc, "o protesto")
        if conferir_triduo:
            conta = TRIDUO.contar(con, acc)
            if TRIDUO.situacao(conta, hoje) == TRIDUO.ANTES:
                raise TRIDUO.TriduoError(
                    f"O devedor seguinte deste título, {nome}, ainda pode pagar "
                    f"até o final de {TRIDUO.br(conta['prazo_limite'])}; o "
                    f"protesto do título só se lavra a partir de "
                    f"{TRIDUO.br(conta['termo_inicial'])}.")
        try:
            PROVA.exigir(con, acc, hoje=hoje)
        except PROVA.ProvaError as erro:
            raise PROVA.ProvaError(
                f"Devedor seguinte, {nome}: {erro}") from erro


def lancar_protesto(con, titulo_id: int, *, sv: dict,
                    agora: str, data_extenso: str,
                    usuario: str | None = None,
                    origem: str = "MANUAL",
                    modelo_do_termo: str | None = None,
                    conferir_triduo: bool = False,
                    motivo_atraso: str | None = None,
                    afirmo_falimentar: bool = False,
                    afirmacao_falimentar: str | None = None,
                    robo: bool = False) -> dict:
    """Lavra o protesto no Livro de Registro de Protestos. ESCREVE.

    Exige que o título já tenha sido intimado (Lei 9.492/1997, art. 14).
    Recusa protestar de novo o que já foi protestado ou desistido.

    A PROVA DA INTIMAÇÃO É CONFERIDA SEMPRE (ordem do oficial, 29/10/2026:
    «nao deixar protestar sem aviso de que foi intimado (com comprovante
    juntado) ou comprovacao do envio do edital na cenprot»). Não há chave
    para desligar, ao contrário do tríduo: guarda que se pode esquecer de
    pedir é guarda que um dia não é pedido, e em outubro de 2026 os 21
    protestos que o sistema lavrou não a teriam passado. A régua é
    `protesto_prova.exigir`; sem a prova, NÃO lavra, e não há afirmação
    expressa que a vença (ordem do oficial, 02/12/2026: «bloquear a
    afirmação expressa no protesto, precisa de comprovante»). Por isso esta
    função não recebe mais a `afirmacao` da prova.

    O TRÍDUO (tarefa 56, 23/10/2026): com `conferir_triduo`, recusa antes do
    termo inicial e, depois do termo final, exige `motivo_atraso` — a conta é
    `protesto_triduo`, e ela fica gravada no `detalhe_json` do ato, de onde o
    instrumento tira a menção do atraso (CN-MA art. 913, § 1º). As duas rotas
    que protestam passam `True`, e há teste que exige isso delas; o padrão
    `False` é o das montagens de cenário dos testes, que lavram tudo no mesmo
    instante. Desde 27/10/2026 (decisão do oficial, «no dia útil seguinte») o
    termo inicial é o dia útil SEGUINTE ao prazo-limite do devedor: no próprio
    prazo-limite a recusa diz até quando ele paga e a partir de quando se
    protesta, e o protesto do dia útil seguinte é no prazo, sem motivo.

    O lugar sai de `escrituracao.reservar()` na série PT_PROTESTO — um
    protesto por FACE, frente e verso (decisão do oficial em 14/10/2026; ver
    `livro_nucleo`).
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    # O TÍTULO COM MAIS DE UM DEVEDOR (T049): o protesto se lavra no principal.
    acessorios = _acessorios_do_ato(con, titulo_id, "o protesto")
    # QUALQUER DESISTÊNCIA PENDENTE, DA CRA OU REGISTRADA NA FICHA (T040).
    recusar_se_desistencia_pendente(con, titulo_id, "PROTESTO",
                                    numero=tit["numero_titulo"])
    # Art. 17, § 1o: sustado so se protesta com autorizacao judicial.
    _recusar_se_sustado(con, titulo_id, "o protesto")
    if tit["situacao"] != "INTIMADO":
        raise ProtestoError(
            f"O título {tit['numero_titulo']} está com situação "
            f"{tit['situacao']} — só se protesta título já intimado.")
    # O DEVEDOR DIZ QUE PAGOU POR PIX (29/10/2026): enquanto o crédito não for
    # conferido — ou dado por não confirmado —, o protesto não se lavra.
    import protesto_pix as PIX
    PIX.recusar_se_esperando(con, titulo_id, "o protesto")
    triduo = None
    if conferir_triduo:
        import protesto_triduo as TRIDUO
        triduo = TRIDUO.conferir_lavratura(con, titulo_id, hoje=str(agora)[:10],
                                           motivo_atraso=motivo_atraso)
    # A PROVA DEPOIS DO TRÍDUO: a recusa de quem nem poderia protestar hoje
    # diz primeiro o dia. Nenhuma das duas se vence por afirmação.
    import protesto_prova as PROVA
    prova = PROVA.exigir(con, titulo_id, hoje=str(agora)[:10])
    _conferir_acessorios_para_o_protesto(con, acessorios, hoje=str(agora)[:10],
                                         conferir_triduo=conferir_triduo)
    detalhe: dict = {"prova": PROVA.resumo_para_o_ato(prova)}
    if triduo:
        detalhe["triduo"] = triduo
    # O FALIMENTAR POR EDITAL (decisão do oficial, 03/11/2026, ensaio de atos do Protesto, «k»): a CRA o
    # recusa (69) e o STJ quer saber quem recebeu (Súmula 361); a jurisprudência o admite quando a empresa
    # não é achada. Aqui se lavra só com a afirmação de que a procura se esgotou.
    falimentar = None
    if falimentar_por_edital(con, titulo_id):
        import afirmacoes_expressas as AFX
        texto = AFX.validar(
            afirmo_falimentar, afirmacao_falimentar, robo=robo, erro=ProtestoError,
            por_que=("Este protesto é PARA FINS FALIMENTARES e a intimação foi por EDITAL. A CRA recusa "
                     "este caso (irregularidade 69), e a Súmula 361 do STJ exige a identificação de quem "
                     "recebeu a intimação. Só se lavra se a procura pelo devedor se esgotou: diga onde se "
                     "procurou."))
        falimentar = {"regra": "PROTESTO_FALIMENTAR_POR_EDITAL", "afirmacao": texto,
                      "o_que_faltava": "intimação pessoal no protesto para fins falimentares"}
        detalhe["afirmacao_falimentar"] = falimentar
    # DEPOIS DO VENCIMENTO, SEMPRE POR FALTA DE PAGAMENTO (Lei 9.492/1997, art. 21, §§ 1º e 2º). Decisão
    # do oficial, 03/11/2026 (ensaio de atos do Protesto, defeito 2, «h2»): a falta de aceite ou de
    # devolução vencida se troca para falta de pagamento, e a tela avisa. O motivo de antes fica no ato.
    motivo_trocado = _motivo_depois_do_vencimento(con, tit, hoje=str(agora)[:10])
    if motivo_trocado:
        detalhe["motivo_trocado"] = motivo_trocado
        for acc in acessorios:
            bd_ = banco(con)
            bd_.escrever("UPDATE pt_titulos SET motivo_protesto='1' WHERE id=%s",
                         (int(acc),))

    # O TEXTO QUE VAI NO LIVRO, montado dos fatos deste titulo — e ele
    # CONGELA aqui: e o que foi escrito naquele dia. Medido: o E-Oficio o
    # escreveu em 1.132 dos 1.164 protestos, e este sistema nao escrevia
    # nenhum. Ver `protesto_termo`.
    #
    # `modelo` e `base` vem do catalogo que o oficial edita quando a rota os
    # passa; sem eles vale o texto desta casa, copiado do E-Oficio.
    #
    # AS FRASES DA INTIMACAO E AS PALAVRAS DO MOTIVO E DO TIPO SAEM DO PADRAO,
    # e por isso nao se passa `con`. Ate o LF06E (19/10/2026) eram constantes
    # do codigo, e o ajuste da casa nao as alcancava; desde entao sao pecas
    # que a tela de Modelos edita (`PT_TERMO_INTIMACAO_*`, `PT_TERMO_MOTIVOS`,
    # `PT_TERMO_TIPOS`). Fazer o livro segui-las mudaria o que se lavra no
    # Livro de Registro de Protestos (Lei 9.492/1997, art. 22, IV) — regra de
    # negocio, que espera a decisao do oficial. Se ele confirmar, basta
    # passar `con=con` aqui.
    #
    # A QUALIFICAÇÃO DO REGISTRO (LD04, 21/10/2026) — Lei 9.492/1997, art. 22,
    # e CN-MA art. 914: o número de ordem e a data do registro, o protocolo, o
    # apresentante, o título e os devedores. O NÚMERO DE ORDEM SÓ EXISTE DEPOIS
    # DE `reservar`, e por isso o termo se monta duas vezes: a primeira, antes
    # de gravar qualquer coisa, para o modelo quebrado ou o título sem motivo
    # recusarem aqui (e não com o ato e o lugar já tomados); a segunda, com o
    # lugar, é a que se grava. Os fatos são os mesmos — `dados_do_titulo` os
    # relê do banco, e é com eles que o teor se confere depois.
    # O DIFERIDO DECIDE A FRASE DO PAGAMENTO A POSTERIORI (decisão do oficial, 03/11/2026, «l»): é um dos
    # fatos do título (`dados_do_titulo`).
    def _termo() -> str:
        fatos = TERMO.dados_do_titulo(con, titulo_id)
        return TERMO.montar(modelo=modelo_do_termo, posteriori=fatos["posteriori"],
                            edital_data=fatos["edital_data"],
                            edital_motivo=fatos["edital_motivo"],
                            motivo_protesto=fatos["motivo_protesto"],
                            tipo_protesto=fatos["tipo_protesto"],
                            pessoal_data=fatos.get("pessoal_data"),
                            pessoal_digital=bool(fatos.get("pessoal_digital")),
                            qualificacao_do_registro=fatos.get(
                                "qualificacao_do_registro"))
    texto = _termo()
    bd = banco(con)
    ato_id = int(bd.escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, teor, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, "PROTESTO", agora, texto,
         json.dumps(detalhe, ensure_ascii=False),
         origem, agora, usuario))[0]["id"])

    lugar = ESC.reservar(con, SERIE_PROTESTO, "pt_atos", ato_id, sv=sv,
                         agora=agora, data_extenso=data_extenso, paginas=1,
                         usuario=usuario)
    bd.escrever(
        """UPDATE pt_atos SET livro_id=%s, folha=%s, verso=%s, numero_ordem=%s,
                              rotulo=%s WHERE id=%s""",
        (lugar["livro_id"], lugar["folha"], int(lugar["verso"]),
         lugar["numero_ordem"], lugar["rotulo"], ato_id))
    bd.escrever("UPDATE pt_atos SET teor=%s WHERE id=%s", (_termo(), ato_id))
    bd.escrever("UPDATE pt_titulos SET situacao='PROTESTADO' WHERE id=%s",
               (titulo_id,))
    # UM REGISTRO NO LIVRO, COM TODOS OS DEVEDORES (T049): o devedor seguinte
    # fica com a cópia do ato, no mesmo lugar, sem selo, item nem devido.
    copias = PG.espelhar(con, ato_id, acessorios, situacao="PROTESTADO")
    return {"ato_id": ato_id, "titulo_id": titulo_id, **lugar,
            "falimentar_por_edital": falimentar,
            "motivo_trocado": motivo_trocado, "acessorios": acessorios,
            "copias": copias}


def falimentar_por_edital(con, titulo_id: int) -> bool:
    """O protesto PARA FINS FALIMENTARES cuja intimação válida foi por EDITAL. Só LÊ.

    Uma régua só, para a lavratura e para a ficha (decisão do oficial, 03/11/2026, «k»).
    """
    bd = banco(con)
    tit = bd.um("SELECT tipo_protesto FROM pt_titulos WHERE id=%s", (int(titulo_id),))
    if not tit or str(tit["tipo_protesto"] or "").strip().upper()[:1] != "F":
        return False
    intimacao = bd.um(
        """SELECT detalhe_json FROM pt_atos WHERE titulo_id=%s AND tipo='INTIMACAO' AND cancelado=0
            ORDER BY id DESC LIMIT 1""", (int(titulo_id),))
    if not intimacao:
        return False
    try:
        modo = json.loads(intimacao["detalhe_json"] or "{}").get("modo")
    except (TypeError, ValueError):
        modo = None
    return str(modo or "").upper() == "EDITAL"


#: Os motivos que só cabem ANTES do vencimento (Lei 9.492/1997, art. 21, § 1º; o § 3º, da devolução,
#: só muda a base do protesto, e não a regra do § 2º).
MOTIVOS_SO_ANTES_DO_VENCIMENTO = {"2": "falta de aceite", "3": "falta de devolução"}


def _motivo_depois_do_vencimento(con, tit: dict, *, hoje: str) -> dict | None:
    """Troca a falta de aceite ou de devolução para falta de pagamento, se o título já venceu. ESCREVE.

    Devolve o que trocou (para o ato e para o aviso da tela), ou None. No dia do vencimento já não é
    «antes do vencimento». Título sem vencimento (à vista) não se troca: não há data para comparar.
    """
    motivo = str(tit.get("motivo_protesto") or "").strip()
    vencimento = str(tit.get("data_vencimento") or "").strip()[:10]
    if motivo not in MOTIVOS_SO_ANTES_DO_VENCIMENTO or not vencimento or hoje < vencimento:
        return None
    banco(con).escrever("UPDATE pt_titulos SET motivo_protesto='1' WHERE id=%s", (int(tit["id"]),))
    return {"de": motivo, "de_extenso": MOTIVOS_SO_ANTES_DO_VENCIMENTO[motivo], "para": "1",
            "vencimento": vencimento,
            "fundamento": "Lei 9.492/1997, art. 21, § 2º: depois do vencimento, o protesto "
                          "sempre será efetuado por falta de pagamento"}


def lancar_desistencia(con, titulo_id: int, *,
                       motivo: str, agora: str, usuario: str | None = None,
                       origem: str = "MANUAL") -> dict:
    """Registra a desistência do CREDOR, antes de o protesto ser lavrado. ESCREVE.

    Só cabe enquanto o título não foi protestado: tirar protesto já lavrado
    é cancelamento, com o catálogo de hipóteses da Lei 9.492/1997 — ainda
    por construir neste módulo, e não é a mesma coisa. Não ocupa lugar em
    livro: a desistência não tem série própria no acervo.
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    # O TÍTULO COM MAIS DE UM DEVEDOR (T049): a desistência é do título todo.
    acessorios = _em_aberto(con, _acessorios_do_ato(con, titulo_id,
                                                    "a desistência"))
    # Art. 17, § 1o: sustado so se retira com autorizacao judicial — e a
    # desistencia e a retirada do titulo pelo credor, antes do protesto.
    _recusar_se_sustado(con, titulo_id, "a desistência")
    for acc in acessorios:
        _recusar_se_sustado(con, acc, "a desistência")
    if tit["situacao"] not in ("RECEBIDO", "APONTADO", "INTIMADO"):
        raise ProtestoError(
            f"O título {tit['numero_titulo']} está com situação "
            f"{tit['situacao']} — só se desiste antes do protesto lavrado.")
    # O PIX QUE ESPERA O CRÉDITO (29/10/2026): o dinheiro do devedor pode
    # estar na conta; desistir por cima dele o deixaria sem destino.
    import protesto_pix as PIX
    PIX.recusar_se_esperando(con, titulo_id, "a desistência")
    for acc in acessorios:
        PIX.recusar_se_esperando(con, acc, "a desistência")
    razao = (motivo or "").strip()
    if len(razao) < 5:
        raise ProtestoError("Escreva o motivo da desistência.")

    detalhe = {"motivo": razao}
    bd = banco(con)
    ato_id = int(bd.escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, "DESISTENCIA", agora, json.dumps(detalhe, ensure_ascii=False),
         origem, agora, usuario))[0]["id"])
    bd.escrever("UPDATE pt_titulos SET situacao='DESISTIDO' WHERE id=%s",
               (titulo_id,))
    # O PEDIDO REGISTRADO NA FICHA SE CUMPRE COM ESTE ATO (T040): fica
    # APLICADO, com o ato ao lado. O da CRA fecha pela situação, na leitura.
    copias = PG.espelhar(con, ato_id, acessorios, situacao="DESISTIDO")
    if bd.tem_tabela("pt_desistencias_recebidas"):
        for tid in [int(titulo_id), *acessorios]:
            bd.escrever(
                """UPDATE pt_desistencias_recebidas
                      SET estado = 'APLICADO', ato_id = %s, tratado_em = %s,
                          tratado_por = %s
                    WHERE titulo_id = %s AND estado = 'PENDENTE'""",
                (ato_id, agora, usuario, tid))
    return {"ato_id": ato_id, "titulo_id": titulo_id, "motivo": razao,
            "acessorios": acessorios, "copias": copias}


# ------------------------------------------------------------- o pagamento


def recusar_pagamento_na_situacao(tit: dict) -> None:
    """Recusa o pagamento que a situação do título não comporta. Só calcula.

    Uma régua só para as duas portas do pagamento — `lancar_pagamento` e o
    registro do PIX (`protesto_pix.registrar`): se as duas divergissem, o PIX
    entraria esperando o crédito num título em que o pagamento nunca caberia.
    """
    if tit["situacao"] == "PROTESTADO":
        raise ProtestoError(
            f"O título {tit['numero_titulo']} já está PROTESTADO, e protesto "
            f"lavrado não se paga mais nesta serventia (decisão do oficial de "
            f"21/10/2026). O devedor paga diretamente ao credor e pede o "
            f"CANCELAMENTO do protesto com a carta de anuência do credor, com "
            f"firma reconhecida (Lei 9.492/1997, art. 26, § 1º; Código de "
            f"Normas do TJMA, art. 942, § 2º).")
    if tit["situacao"] in SITUACOES_FINAIS:
        raise ProtestoError(
            f"O título {tit['numero_titulo']} está com situação "
            f"{tit['situacao']} — não há como registrar pagamento.")


def salario_minimo_centavos(con) -> int:
    """O salário-mínimo vigente, em centavos: o de `settings` quando gravado,
    senão o de 2026 (`SALARIO_MINIMO_PADRAO_CENTAVOS`). Só LÊ."""
    bd = banco(con)
    if bd.tem_tabela("settings"):
        linha = bd.um("SELECT value FROM settings WHERE key=%s",
                      (SALARIO_MINIMO_CHAVE,))
        gravado = centavos(str((linha or {}).get("value") or "").strip())
        if gravado > 0:
            return gravado
    return SALARIO_MINIMO_PADRAO_CENTAVOS


def _reais_br(valor_centavos: int) -> str:
    inteiro, resto = divmod(abs(int(valor_centavos)), 100)
    return f"{inteiro:,}".replace(",", ".") + f",{resto:02d}"


def _recusar_especie_acima_do_teto(con, tit: dict, forma: str) -> None:
    """CN-MA art. 925, § 1º: em dinheiro, só o título que não ultrapassa o
    equivalente a dois salários-mínimos. O valor que conta é o do título (o
    do documento apresentado), e não o que se está pagando."""
    if forma != "ESPECIE":
        return
    valor = int(tit.get("valor_centavos") or 0) or int(tit.get("saldo_centavos") or 0)
    teto = 2 * salario_minimo_centavos(con)
    if valor > teto:
        raise ProtestoError(
            f"Pagamento em espécie recusado: o título {tit['numero_titulo']} é "
            f"de R$ {_reais_br(valor)}, acima de dois salários-mínimos (R$ "
            f"{_reais_br(teto)}). Em dinheiro, só até esse valor (Código de "
            f"Normas do TJMA, art. 925, § 1º); acima dele, o pagamento é por "
            f"meio eletrônico — boleto, transferência, PIX ou cartão (§ 2º).")


def _recusar_acima_do_principal(tit: dict, valor_pago: Any,
                                emolumentos: Any) -> None:
    """CN-MA art. 925, §§ 9º e 10: o tabelião não recebe juros; o valor
    recebido se limita ao principal do título (o saldo apresentado), mais os
    emolumentos e despesas. O que passa do saldo só se aceita até o que se
    lançou em `emolumentos`. Pagamento a menor não se recusa aqui."""
    if valor_pago in (None, ""):
        return
    principal = int(tit.get("saldo_centavos") or 0) or int(tit.get("valor_centavos") or 0)
    if principal <= 0:
        return
    pago = centavos(valor_pago)
    emol = centavos(emolumentos) if str(emolumentos or "").strip() else 0
    if pago > principal + max(emol, 0):
        raise ProtestoError(
            f"Valor pago acima do principal: R$ {_reais_br(pago)} para o "
            f"título {tit['numero_titulo']}, de saldo R$ "
            f"{_reais_br(principal)}"
            + (f" (mais R$ {_reais_br(emol)} de emolumentos lançados)"
               if emol else "")
            + ". O tabelião não recebe juros e o valor recebido se limita ao "
              "principal do título, mais os emolumentos e despesas (Código de "
              "Normas do TJMA, art. 925, §§ 9º e 10). Lance os emolumentos e "
              "despesas recebidos no campo «Emolumentos» (no PIX, o valor pago "
              "é o crédito inteiro: o que passa do saldo tem de estar lá); o "
              "que passar do principal mais emolumentos e despesas se devolve "
              "a quem pagou.")


def lancar_pagamento(con, titulo_id: int, *, sv: dict,
                     agora: str, data_extenso: str,
                     valor_pago: Any = None, usuario: str | None = None,
                     origem: str = "MANUAL", forma_pagamento: Any = None,
                     forma_identificacao: Any = None,
                     emolumentos: Any = None, pix_id: Any = None) -> dict:
    """Registra o pagamento do título, com baixa. ESCREVE.

    PIX SÓ COM O CRÉDITO CONFERIDO (29/10/2026). Forma PIX exige `pix_id`:
    o PIX registrado em `protesto_pix` e com o crédito conferido (pelo
    extrato do banco, ou à mão com afirmação expressa). Sem ele, recusa — e a
    frase diz o caminho. O valor é o do crédito conferido, a identificação no
    Livro sai do PIX quando ninguém a escreveu, e o PIX fica amarrado ao ato.
    Com PIX do título ainda esperando o crédito, nenhum OUTRO pagamento entra.

    O LIVRO DE PAGAMENTOS TEM COLUNAS QUE O ATO NÃO GUARDAVA — Código de
    Normas do TJMA (Prov. 28/2026), art. 930: valor do pagamento, valor dos
    EMOLUMENTOS, e nas ocorrências «se o pagamento se dará em espécie ou por
    cheque, com a correspondente identificação». Até 14/10/2026 só o valor
    entrava, e opcional. `forma_pagamento` é do vocabulário
    `FORMAS_DE_PAGAMENTO`; forma desconhecida recusa.

    Cabe ANTES DO PROTESTO — recebido, apontado ou intimado. Até 21/10/2026
    cabia também no título já protestado (decisão do oficial de 24/08/2026);
    desde então, por decisão dele (LH13, pergunta 17, letra c), «protesto nao
    pode ser pago na serventia depois de lavrar»: o PROTESTADO se recusa com a
    frase que diz o caminho — o credor, a carta de anuência e o cancelamento
    (Lei 9.492/1997, art. 26, § 1º; CN-MA art. 942, § 2º). Ver
    `SITUACOES_SEM_PAGAMENTO`. Também recusa título que já chegou a uma
    situação final (`SITUACOES_FINAIS`): pago de novo, ou pago depois de
    desistido, não fazem sentido.

    Ocupa lugar no Livro de Registro de Pagamentos (PT_PAGAMENTO) — 120 por
    folha, sem verso, medido no acervo — de todo jeito: a série exige
    registrar o pagamento, tenha ou não havido protesto antes.

    `valor_pago`, quando informado, fica no detalhe do ato. O pagamento
    PARCIAL não se recusa aqui — decidir o que fazer com ele é do oficial, não
    deste módulo. O pagamento ACIMA do principal, sim (06/12/2026): CN-MA art.
    925, §§ 9º e 10 — o tabelião não recebe juros, e o valor recebido se
    limita ao principal mais os emolumentos e despesas. Passa do saldo só o
    que se lançou em `emolumentos` (`_recusar_acima_do_principal`).

    EM ESPÉCIE, SÓ ATÉ DOIS SALÁRIOS-MÍNIMOS (06/12/2026): CN-MA art. 925,
    § 1º — título de valor maior se paga por meio eletrônico (§ 2º). Ver
    `_recusar_especie_acima_do_teto`.
    """
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    # O TÍTULO COM MAIS DE UM DEVEDOR (T049): o pagamento quita o título todo.
    acessorios = _em_aberto(con, _acessorios_do_ato(con, titulo_id,
                                                    "o pagamento"))
    # Art. 17, § 1o: sustado so se PAGA com autorizacao judicial.
    # Receber o dinheiro de um titulo que o juiz mandou parar e tao
    # grave quanto lavrar o ato.
    _recusar_se_sustado(con, titulo_id, "o pagamento")
    for acc in acessorios:
        _recusar_se_sustado(con, acc, "o pagamento")
    recusar_pagamento_na_situacao(tit)

    forma = str(forma_pagamento or "").strip().upper()
    if forma and forma not in FORMAS_DE_PAGAMENTO:
        raise ProtestoError(
            f"Forma de pagamento desconhecida: {forma!r}. As que existem "
            f"são: {', '.join(FORMAS_DE_PAGAMENTO.values())}.")
    # PIX NÃO É PAGAMENTO ATÉ O CRÉDITO SER CONFERIDO — 29/10/2026. O PIX
    # entrou em 16/10/2026 e foi lançado só em 21/10, «por PIX», sem
    # comprovante e sem item marcado; o selo falhou, o ato se desfez, o título
    # ficou PAGO e a CRA foi informada com a data do lançamento — e o oficial
    # levou 8 dias para conseguir confirmar se o dinheiro tinha entrado. A
    # recusa vale para toda tela que chame esta função.
    import protesto_pix as PIX
    pix = None
    if forma in PIX.FORMAS_QUE_ESPERAM_O_CREDITO:
        if pix_id in (None, ""):
            raise ProtestoError(
                "PIX NÃO É PAGAMENTO ATÉ O CRÉDITO SER CONFERIDO (ordem do "
                "oficial, 29/10/2026). Registre o PIX em «Pagamento por PIX», na "
                "ficha do título, com o COMPROVANTE anexado: ele fica aguardando "
                "o crédito, o título não vira PAGO, e o pagamento se lavra quando "
                "o crédito for localizado no banco — ou confirmado pelo oficial "
                "ou pelo gerente, com afirmação expressa.")
        pix = PIX.para_o_pagamento(con, titulo_id, pix_id)
        if (valor_pago not in (None, "")
                and centavos(valor_pago) != int(pix["valor_centavos"])):
            raise ProtestoError(
                f"O valor pago tem de ser o do crédito conferido: R$ "
                f"{PIX.reais(int(pix['valor_centavos']))}.")
        valor_pago = PIX.reais(int(pix["valor_centavos"]))
        if not str(forma_identificacao or "").strip():
            forma_identificacao = PIX.identificacao_para_o_livro(pix)
    elif pix_id not in (None, ""):
        raise ProtestoError(
            "O crédito conferido é de um PIX: lance o pagamento com a forma "
            "«por PIX».")
    PIX.recusar_se_esperando(con, titulo_id, "outro pagamento",
                             exceto_pix_id=pix["id"] if pix else None)
    for acc in acessorios:
        PIX.recusar_se_esperando(con, acc, "o pagamento")
    # CN-MA art. 925, § 1º (espécie até dois salários-mínimos) e §§ 9º e 10
    # (nada de juros: o principal, mais emolumentos e despesas) — 06/12/2026.
    _recusar_especie_acima_do_teto(con, tit, forma)
    _recusar_acima_do_principal(tit, valor_pago, emolumentos)

    detalhe: dict[str, Any] = {}
    if valor_pago is not None:
        detalhe["valor_pago_centavos"] = centavos(valor_pago)
    if forma:
        detalhe["forma_pagamento"] = forma
        ident = str(forma_identificacao or "").strip()
        if forma == "CHEQUE" and not ident:
            raise ProtestoError(
                "Pagamento em cheque: informe o banco e o número do cheque — "
                "o Livro de Pagamentos exige a identificação (Código de "
                "Normas, art. 930, III).")
        if ident:
            detalhe["forma_identificacao"] = ident
    if emolumentos is not None and str(emolumentos).strip():
        detalhe["emolumentos_centavos"] = centavos(emolumentos)
    if pix:
        detalhe["pix"] = PIX.para_o_detalhe(pix)
        # A DATA DO PAGAMENTO É A DO CRÉDITO, e não a do lançamento (ordem do
        # oficial, 29/10/2026). `data_ato` continua a do assentamento (CN-MA
        # art. 930, b); esta sai no Livro de Pagamentos e no D da CENPROT.
        detalhe["data_do_pagamento"] = PIX.data_do_pagamento(pix)

    bd = banco(con)
    ato_id = int(bd.escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
               origem, criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, "PAGAMENTO", agora, json.dumps(detalhe, ensure_ascii=False),
         origem, agora, usuario))[0]["id"])
    if pix:
        PIX.vincular_ao_ato(con, int(pix["id"]), ato_id)

    lugar = ESC.reservar(con, SERIE_PAGAMENTO, "pt_atos", ato_id, sv=sv,
                         agora=agora, data_extenso=data_extenso, paginas=1,
                         usuario=usuario)
    bd.escrever(
        """UPDATE pt_atos SET livro_id=%s, folha=%s, verso=%s, numero_ordem=%s,
                              rotulo=%s WHERE id=%s""",
        (lugar["livro_id"], lugar["folha"], int(lugar["verso"]),
         lugar["numero_ordem"], lugar["rotulo"], ato_id))
    bd.escrever("UPDATE pt_titulos SET situacao='PAGO' WHERE id=%s",
               (titulo_id,))
    copias = PG.espelhar(con, ato_id, acessorios, situacao="PAGO")
    return {"ato_id": ato_id, "titulo_id": titulo_id, **lugar,
            "acessorios": acessorios, "copias": copias}


# ---------------------------------------------------------- o cancelamento


def protesto_em_pe(con, titulo_id: int) -> bool:
    """Se o título tem protesto lavrado (e não anulado) que não se cancelou.
    Só LÊ."""
    return banco(con).um(
        """SELECT 1 AS um FROM pt_atos p
            WHERE p.titulo_id = %s AND p.tipo = 'PROTESTO' AND p.cancelado = 0
              AND NOT EXISTS (SELECT 1 FROM pt_atos c
                               WHERE c.titulo_id = p.titulo_id
                                 AND c.tipo = 'CANCELAMENTO' AND c.cancelado = 0)
            ORDER BY p.id LIMIT 1""", (int(titulo_id),)) is not None


def hipoteses_que_cabem(con, tit: dict) -> dict[str, dict[str, str]]:
    """As hipóteses de cancelamento que cabem no título AGORA. Só LÊ.

    No PROTESTADO, o catálogo inteiro. No PAGO com protesto em pé — o legado
    da regra de 24/08/2026, que deixava pagar depois do protesto —, só
    `HIPOTESES_DO_PAGO_DEPOIS_DO_PROTESTO` (LH13, 21/10/2026): sem isso ele
    ficava para sempre na certidão positiva, sem caminho de baixa. Nos outros,
    nenhuma. É a mesma conta na ficha (o que se oferece) e em
    `lancar_cancelamento` (o que se aceita).
    """
    situacao = (tit or {}).get("situacao")
    if situacao == "PROTESTADO":
        return dict(CATALOGO_CANCELAMENTO)
    if situacao == "PAGO" and protesto_em_pe(con, int(tit["id"])):
        return {k: v for k, v in CATALOGO_CANCELAMENTO.items()
                if k in HIPOTESES_DO_PAGO_DEPOIS_DO_PROTESTO}
    return {}


def _conferir_anuencia(nome: Any, documento: Any, qualidade: Any,
                       autenticacao: Any) -> dict:
    """CN-MA art. 942, § 2º: a declaração de anuência, firmada pelo credor
    originário ou pelo endossatário, com a identificação completa do anuente e
    a firma reconhecida (ou a assinatura eletrônica da anuência recebida pela
    CENPROT). Devolve o que vai ao detalhe do ato; recusa o que falta. Só
    confere."""
    nome = " ".join(str(nome or "").split())
    doc = so_digitos(documento)
    qual = str(qualidade or "").strip().upper()
    aut = str(autenticacao or "").strip().upper()
    faltas = []
    if len(nome) < 3:
        faltas.append("o nome completo de quem anuiu")
    if not doc:
        faltas.append("o CPF ou CNPJ de quem anuiu")
    if qual not in QUALIDADES_DO_ANUENTE:
        faltas.append("em que qualidade anuiu ("
                      + ", ".join(QUALIDADES_DO_ANUENTE.values()) + ")")
    if aut not in AUTENTICACOES_DA_ANUENCIA:
        faltas.append("como a declaração se autentica ("
                      + " ou ".join(AUTENTICACOES_DA_ANUENCIA.values()) + ")")
    if faltas:
        raise ProtestoError(
            "Cancelamento pela anuência sem a declaração de anuência completa: "
            "falta " + "; ".join(faltas) + ". A declaração é firmada pelo "
            "credor originário ou pelo endossatário, com a identificação "
            "completa do anuente e a firma reconhecida (Código de Normas do "
            "TJMA, art. 942, § 2º; Lei 9.492/1997, art. 26, § 1º) — ou "
            "recebida assinada eletronicamente pela CENPROT. Sem ela, o "
            "cancelamento se faz com o título ou a certidão do protesto, ou "
            "por ordem judicial.")
    if documento_valido(doc) is False or len(doc) not in (11, 14):
        raise ProtestoError(
            "Anuência com documento do anuente que não confere: "
            + (mensagem_documento_invalido(doc) if len(doc) in (11, 14)
               else f"{doc!r} não tem 11 (CPF) nem 14 (CNPJ) dígitos.")
            + " A identificação completa do anuente é exigida (Código de "
              "Normas do TJMA, art. 942, § 2º).")
    return {"anuente_nome": nome, "anuente_documento": doc,
            "anuente_qualidade": qual, "autenticacao": aut}


def lancar_cancelamento(con, titulo_id: int, *,
                        hipotese: str, fundamento: str, agora: str,
                        usuario: str | None = None,
                        origem: str = "MANUAL",
                        modelo_do_termo: str | None = None,
                        anuente_nome: str | None = None,
                        anuente_documento: str | None = None,
                        anuente_qualidade: str | None = None,
                        anuencia_autenticacao: str | None = None) -> dict:
    """Cancela o registro do protesto, com hipótese do catálogo. ESCREVE.

    PELA ANUÊNCIA, SÓ COM A DECLARAÇÃO (06/12/2026): CN-MA art. 942, § 2º —
    a hipótese ANUENCIA_CREDOR exige quem anuiu (`anuente_nome`, o CPF/CNPJ
    em `anuente_documento`, a qualidade em `QUALIDADES_DO_ANUENTE`) e como a
    declaração se autentica (`AUTENTICACOES_DA_ANUENCIA`: firma reconhecida,
    ou a anuência eletrônica da CENPROT). Vão ao detalhe do ato. Ver
    `_conferir_anuencia`.

    Só cabe título PROTESTADO — cancelar o que nunca foi protestado não faz
    sentido; para isso há a desistência (antes do protesto) ou não há nada
    a fazer (título pago sem protesto). A EXCEÇÃO É O LEGADO (LH13,
    21/10/2026): o título PAGO aqui depois de protestado, pela regra que valeu
    de 24/08 a 21/10/2026, tem o protesto em pé, e se cancela pela anuência do
    credor ou por ordem judicial (`hipoteses_que_cabem`). Recusa hipótese
    fora do catálogo, e recusa fundamento vazio: o defeito medido no acervo
    foi exatamente 56 cancelamentos com o mesmo motivo genérico, "Erro
    Material", metade sem dizer por quê.

    Não ocupa lugar em livro próprio — o cancelamento é anotação no próprio
    registro do protesto, e o acervo não tem Livro de Cancelamento.

    **E LAVRA O TERMO** (LD04, 21/10/2026): Lei 9.492/1997, art. 26, § 6º —
    no registro eletrônico, «o termo do cancelamento será lançado em
    documento apartado». Ele vai a `pt_atos.teor` do próprio ato, e congela
    ali como o termo do protesto. `modelo_do_termo` é o que o oficial editou
    no catálogo (`PT_TERMO_CANCELAMENTO`); sem ele, o padrão.
    """
    if hipotese not in CATALOGO_CANCELAMENTO:
        raise ProtestoError(
            f"Hipótese de cancelamento desconhecida: {hipotese!r}. As que "
            f"existem são: {', '.join(CATALOGO_CANCELAMENTO)}.")
    razao = (fundamento or "").strip()
    if len(razao) < 10:
        raise ProtestoError(
            "Escreva o fundamento do cancelamento com pelo menos dez "
            "letras — ele sai impresso na certidão e é o que a inspeção lê.")
    tit = titulo_para_gravar(con, titulo_id)
    if not tit:
        raise ProtestoError(f"Título {titulo_id} não encontrado.")
    # O TÍTULO COM MAIS DE UM DEVEDOR (T049): o cancelamento é do registro, que é
    # um só; o devedor seguinte com protesto em pé sai junto.
    acessorios = [a for a in _acessorios_do_ato(con, titulo_id, "o cancelamento")
                  if protesto_em_pe(con, a)]
    cabem = hipoteses_que_cabem(con, tit)
    if not cabem:
        raise ProtestoError(
            f"O título {tit['numero_titulo']} está com situação "
            f"{tit['situacao']} — só se cancela protesto já lavrado.")
    if hipotese not in cabem:
        raise ProtestoError(
            f"O título {tit['numero_titulo']} foi PAGO nesta serventia depois "
            f"de protestado, pela regra que valeu até 21/10/2026, e o protesto "
            f"continua em pé. Para ele o cancelamento cabe pela "
            f"{' ou pela '.join(v['rotulo'].lower() for v in cabem.values())} "
            f"— e não pela hipótese «{CATALOGO_CANCELAMENTO[hipotese]['rotulo']}»: "
            f"protesto lavrado não se paga mais na serventia, e o caminho é a "
            f"carta de anuência do credor (Lei 9.492/1997, art. 26, § 1º; "
            f"Código de Normas do TJMA, art. 942, § 2º).")
    anuencia = (_conferir_anuencia(anuente_nome, anuente_documento,
                                   anuente_qualidade, anuencia_autenticacao)
                if hipotese == "ANUENCIA_CREDOR" else None)

    catalogo = CATALOGO_CANCELAMENTO[hipotese]
    detalhe = {"hipotese": hipotese, "rotulo": catalogo["rotulo"],
              "fundamento_legal": catalogo["fundamento_legal"]}
    if anuencia:
        detalhe["anuencia"] = anuencia
    # O TERMO SE MONTA ANTES DE GRAVAR: o modelo quebrado recusa aqui, sem
    # ato nenhum lançado. O protesto que ele identifica é o que está em pé.
    bd = banco(con)
    termo = TERMO.montar_cancelamento(
        modelo=modelo_do_termo, data=agora, hipotese=catalogo["rotulo"],
        fundamento_legal=catalogo["fundamento_legal"], fundamento=razao,
        qualificacao_do_registro=TERMO.fatos_da_qualificacao(bd, int(titulo_id)))
    ato_id = int(bd.escrever(
        """INSERT INTO pt_atos(titulo_id, tipo, data_ato, observacao,
               detalhe_json, teor, origem, criado_em, criado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (titulo_id, "CANCELAMENTO", agora, razao,
         json.dumps(detalhe, ensure_ascii=False), termo, origem, agora,
         usuario))[0]["id"])
    bd.escrever("UPDATE pt_titulos SET situacao='CANCELADO' WHERE id=%s",
               (titulo_id,))
    copias = PG.espelhar(con, ato_id, acessorios, situacao="CANCELADO")
    return {"ato_id": ato_id, "titulo_id": titulo_id,
           "fundamento": razao, **detalhe, "acessorios": acessorios,
           "copias": copias}
