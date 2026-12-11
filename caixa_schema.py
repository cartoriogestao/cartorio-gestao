"""
Esquema do fluxo de caixa e do protocolo geral.

O QUE ESTE MODULO GUARDA
    O dinheiro que entra e sai da serventia, quem recebeu, por qual ato, com
    qual selo, e o recibo entregue ao cliente. E tambem o protocolo geral —
    o numero unico que acompanha o servico desde o balcao ate a entrega,
    valendo para todas as atribuicoes, nao so para o Registro de Imoveis.

DUAS DECISOES DE ESTRUTURA, E O PORQUE DELAS

    1. CAIXA POR OPERADOR E POR DIA.
       Cada pessoa abre o seu caixa, lanca, e fecha conferindo o que tem em
       maos contra o que o sistema diz. Sem isso nao ha como responsabilizar
       ninguem por diferenca, e a correicao pergunta exatamente isso. O
       fechamento guarda o valor CONTADO ao lado do valor ESPERADO — a
       diferenca fica registrada, nao corrigida por cima.

    2. LANCAMENTO NAO SE APAGA.
       Erro se conserta por estorno, que e outro lancamento apontando para o
       primeiro. Mesmo principio do ato registral: o que foi lancado fica, e a
       correcao aparece ao lado. Um caixa que se edita nao prova nada.

O QUE ESTE MODULO NAO FAZ
    Nao calcula emolumentos. A tabela do TJMA muda por ato normativo e por
    exercicio; quem sabe o valor e o selo emitido pelo tribunal. Aqui se
    guarda o que foi cobrado, com a discriminacao que veio do selo.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from bd_nativo import banco

# Formas de pagamento aceitas no balcao.
FORMAS_PAGAMENTO = {
    "DINHEIRO": "Dinheiro",
    "PIX": "PIX",
    "DEBITO": "Cartão de débito",
    "CREDITO": "Cartão de crédito",
    "TRANSFERENCIA": "Transferência bancária",
    "DEPOSITO": "Depósito bancário",
    "BOLETO": "Boleto",
    "GRATUITO": "Ato gratuito",
    "DEPOSITO_PREVIO": "Depósito prévio",
    "PG_ONR": "PG feito pela ONR",
    "PG_CRC": "PG feito pela CRC",
    "A_RECEBER_CRA": "A receber pela CRA (desistência do banco)",
}

# A RECEBER PELA CRA (T041, 02/12/2026) — a desistência que o banco pede pela
# CRA se cobra pelo arquivo de retorno, e não no balcão (CNN art. 370). O
# lançamento com esta forma NÃO é dinheiro: não entra no saldo, nem no
# esperado × contado, nem pede contagem no fechamento. Ele fica na lista «a
# receber da CRA» até o dinheiro chegar (`protesto_a_receber_cra`).
FORMA_A_RECEBER_CRA = "A_RECEBER_CRA"
#: As formas que só nascem pelo caminho que as liga ao que elas são — aqui, a
#: desistência da CRA na ficha do título. Os outros caminhos as recusam.
FORMAS_SO_DO_SISTEMA = frozenset({FORMA_A_RECEBER_CRA})
#: As formas que o balcão escolhe nas telas do caixa e dos depósitos.
FORMAS_DO_BALCAO = {k: v for k, v in FORMAS_PAGAMENTO.items()
                    if k not in FORMAS_SO_DO_SISTEMA}
#: O que entra na lista do caixa sem ser dinheiro que entrou.
FORMAS_QUE_NAO_SAO_DINHEIRO = frozenset({FORMA_A_RECEBER_CRA})
FRASE_DA_FORMA_SO_DO_SISTEMA = (
    "«A receber pela CRA» só serve para a desistência pedida pelo banco pela "
    "CRA (DP), lançada na ficha do título que veio da CRA. Aqui não: escolha a "
    "forma em que o dinheiro entrou de verdade.")


def recusar_forma_so_do_sistema(forma: Any) -> None:
    """Recusa, no balcão, a forma que só nasce na desistência da CRA. Só calcula.

    Sobe `ValueError` (quem chama já trata: `CaixaError` e o `ValueError` do
    depósito prévio são filhos dele).
    """
    if str(forma or "").strip().upper() in FORMAS_SO_DO_SISTEMA:
        raise ValueError(FRASE_DA_FORMA_SO_DO_SISTEMA)

# Natureza do lancamento. ENTRADA e SAIDA movimentam; ESTORNO desfaz.
NATUREZAS = {
    "RECEBIMENTO": ("ENTRADA", "Recebimento de ato"),
    "DEPOSITO_PREVIO": ("ENTRADA", "Depósito prévio"),
    "COMPLEMENTO": ("ENTRADA", "Complemento de emolumentos"),
    "OUTRA_ENTRADA": ("ENTRADA", "Outra entrada"),
    # O VALOR DE TERCEIRO (F010, 25/11/2026): o dinheiro do outro cartório na
    # materialização pedida pela CRC. Entra na gaveta e forma o saldo de
    # repasse da CRC — não é receita do titular, nem base do ISS, nem receita
    # do Livro Diário. Só nasce pela tela da materialização
    # (`rc_materializacao_repasse`), que o liga ao protocolo, ao pedido e ao
    # cartório de origem: digitado no lançamento avulso, ficaria sem nada disso.
    "VALOR_DE_TERCEIRO": ("ENTRADA", "Valor de terceiro (certidão de outro cartório, pela CRC)"),
    "DEVOLUCAO": ("SAIDA", "Devolução ao cliente"),
    "SANGRIA": ("SAIDA", "Sangria / retirada"),
    "DESPESA": ("SAIDA", "Despesa da serventia"),
    "OUTRA_SAIDA": ("SAIDA", "Outra saída"),
    "ESTORNO": ("ESTORNO", "Estorno de lançamento"),
}

#: As naturezas que o lançamento avulso do balcão NÃO oferece: nascem só pelo
#: caminho que as liga ao que elas são (ver `VALOR_DE_TERCEIRO` acima).
NATUREZAS_SO_DO_SISTEMA = frozenset({"VALOR_DE_TERCEIRO"})
NATUREZAS_DO_BALCAO = {k: v for k, v in NATUREZAS.items()
                       if k not in NATUREZAS_SO_DO_SISTEMA}

# Fundos do selo do TJMA, na ordem em que aparecem no proprio selo.
FUNDOS = ("emolumentos", "ferc", "fadep", "femp", "ferrfis", "fermoju", "outros")

# Para que serve o protocolo.
TIPOS_PROTOCOLO = {
    "SERVICO": "Serviço — ato a ser praticado",
    "ORCAMENTO": "Mero cálculo de emolumentos — orçamento, sem prática de ato",
}

# Frase que vai no recibo do protocolo de orcamento. Fica fora do molde
# porque e afirmacao juridica: o cliente nao pode sair do balcao com um
# papel que pareca comprovante de ato praticado.
#
# DESDE O LF06F (19/10/2026) ELA NAO MORA MAIS AQUI: e a peca
# CAIXA_ORCAMENTO__aviso (`modelos_padrao/caixa/`), separada do molde do
# orcamento como sempre foi, e lida na hora do papel
# (`caixa_web.caixa_orcamento`). O nome antigo `AVISO_ORCAMENTO` continua
# respondendo pelo `__getattr__` no fim deste modulo.
PECA_DO_AVISO_ORCAMENTO = "CAIXA_ORCAMENTO__aviso"


SCHEMA = """
-- Protocolo geral: o numero que acompanha o servico do balcao ate a entrega.
-- Vale para todas as atribuicoes. Nao confundir com ri_protocolos, que e a
-- prenotacao do Registro de Imoveis (Livro 1) e tem prazo e efeito proprios.
CREATE TABLE IF NOT EXISTS cx_protocolos (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    numero TEXT NOT NULL,
    data_abertura TEXT NOT NULL,
    hora TEXT,
    atribuicao TEXT,                 -- RI | NOTAS | PROTESTO | RCPN | RTD | RCPJ | FIRMAS
    interessado TEXT,
    interessado_documento TEXT,
    telefone TEXT,
    email TEXT,
    assunto TEXT,
    observacao TEXT,
    prazo TEXT,
    previsao_entrega TEXT,
    situacao TEXT NOT NULL DEFAULT 'ABERTO',   -- ABERTO | ENTREGUE | CANCELADO
    finalizado INTEGER NOT NULL DEFAULT 0,
    data_finalizacao TEXT,
    gratuito INTEGER NOT NULL DEFAULT 0,
    motivo_gratuidade TEXT,
    deposito_previo INTEGER NOT NULL DEFAULT 0,
    base_calculo TEXT,
    valor_total TEXT,
    valor_pago TEXT,
    ri_protocolo_id INTEGER,          -- ponte com a prenotacao do RI, quando houver
    ri_matricula_id INTEGER,
    origem TEXT NOT NULL DEFAULT 'MANUAL',
    origem_chave TEXT,
    importacao_id INTEGER,
    criado_em TEXT NOT NULL,
    criado_por INTEGER,
    UNIQUE(numero),
    FOREIGN KEY(ri_protocolo_id) REFERENCES ri_protocolos(id),
    FOREIGN KEY(ri_matricula_id) REFERENCES ri_matriculas(id),
    FOREIGN KEY(criado_por) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_prot_situacao ON cx_protocolos(situacao, data_abertura);
CREATE INDEX IF NOT EXISTS ix_cx_prot_interessado ON cx_protocolos(interessado);
-- Ponte com a prenotacao: o lavrar do RI consulta por ri_protocolo_id.
CREATE INDEX IF NOT EXISTS ix_cx_prot_ri ON cx_protocolos(ri_protocolo_id);

-- Os atos de um protocolo: e aqui que mora o selo e a discriminacao do que
-- foi cobrado. Um protocolo pode ter varios atos selados.
CREATE TABLE IF NOT EXISTS cx_protocolo_atos (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    protocolo_id INTEGER NOT NULL,
    descricao TEXT,
    codigo_ato TEXT,                  -- codigo da tabela do TJMA (ex.: 16.3)
    quantidade INTEGER NOT NULL DEFAULT 1,
    selo TEXT,
    selo_texto TEXT,
    valor_total TEXT,
    emolumentos TEXT,
    ferc TEXT, fadep TEXT, femp TEXT, ferrfis TEXT, fermoju TEXT, outros TEXT,
    gratuito INTEGER NOT NULL DEFAULT 0,
    origem TEXT NOT NULL DEFAULT 'MANUAL',
    origem_chave TEXT,
    FOREIGN KEY(protocolo_id) REFERENCES cx_protocolos(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_prot_atos ON cx_protocolo_atos(protocolo_id);
-- Impede que a mesma custa do E-Oficio entre duas vezes quando a carga for
-- repetida para trazer o movimento recente. Indice PARCIAL: vale so para o
-- que veio de fora; item digitado aqui nao tem chave de origem e nao entra
-- na regra.
CREATE UNIQUE INDEX IF NOT EXISTS ux_cx_prot_atos_origem
    ON cx_protocolo_atos(origem, origem_chave)
    WHERE origem <> 'MANUAL' AND origem_chave IS NOT NULL;

-- Caixa de uma pessoa num dia. Fecha conferindo o contado contra o esperado.
CREATE TABLE IF NOT EXISTS cx_caixas (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    data TEXT NOT NULL,
    operador_id INTEGER,
    operador_nome TEXT NOT NULL,
    saldo_inicial TEXT NOT NULL DEFAULT '0',
    aberto_em TEXT NOT NULL,
    aberto_por INTEGER,
    situacao TEXT NOT NULL DEFAULT 'ABERTO',   -- ABERTO | FECHADO
    -- O que o sistema calculou e o que a pessoa contou. A diferenca fica
    -- gravada; nao se ajusta o esperado para bater com o contado.
    valor_esperado TEXT,
    valor_contado TEXT,
    diferenca TEXT,
    justificativa TEXT,
    fechado_em TEXT,
    fechado_por INTEGER,
    conferido_por INTEGER,
    conferido_em TEXT,
    UNIQUE(data, operador_nome),
    FOREIGN KEY(operador_id) REFERENCES users(id),
    FOREIGN KEY(aberto_por) REFERENCES users(id),
    FOREIGN KEY(fechado_por) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_caixas_data ON cx_caixas(data, situacao);

-- Cada entrada e cada saida. Nao se apaga: erro se conserta por estorno.
CREATE TABLE IF NOT EXISTS cx_lancamentos (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    caixa_id INTEGER,
    protocolo_id INTEGER,
    data TEXT NOT NULL,
    hora TEXT,
    natureza TEXT NOT NULL,           -- ver NATUREZAS
    sentido TEXT NOT NULL,            -- ENTRADA | SAIDA | ESTORNO
    forma_pagamento TEXT,
    descricao TEXT,
    pagador TEXT,
    pagador_documento TEXT,
    valor TEXT NOT NULL,
    emolumentos TEXT,
    ferc TEXT, fadep TEXT, femp TEXT, ferrfis TEXT, fermoju TEXT, outros TEXT,
    selo TEXT,
    recibo_id INTEGER,
    -- Estorno aponta para o lancamento que desfaz, e o original recebe a marca.
    estorna_id INTEGER,
    estornado INTEGER NOT NULL DEFAULT 0,
    estornado_por_id INTEGER,
    motivo_estorno TEXT,
    hash_lancamento TEXT,
    origem TEXT NOT NULL DEFAULT 'MANUAL',
    origem_chave TEXT,
    importacao_id INTEGER,
    criado_em TEXT NOT NULL,
    criado_por INTEGER,
    FOREIGN KEY(caixa_id) REFERENCES cx_caixas(id),
    FOREIGN KEY(protocolo_id) REFERENCES cx_protocolos(id),
    FOREIGN KEY(estorna_id) REFERENCES cx_lancamentos(id),
    FOREIGN KEY(estornado_por_id) REFERENCES cx_lancamentos(id),
    FOREIGN KEY(criado_por) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_lanc_caixa ON cx_lancamentos(caixa_id);
CREATE INDEX IF NOT EXISTS ix_cx_lanc_data ON cx_lancamentos(data);
CREATE INDEX IF NOT EXISTS ix_cx_lanc_prot ON cx_lancamentos(protocolo_id);
-- Mesma razao: recarregar o caixa nao pode dobrar o movimento ja importado.
CREATE UNIQUE INDEX IF NOT EXISTS ux_cx_lanc_origem
    ON cx_lancamentos(origem, origem_chave)
    WHERE origem <> 'MANUAL' AND origem_chave IS NOT NULL;

-- Recibo entregue ao cliente. Numeracao propria por exercicio, e o teor fica
-- congelado: reimpressao anos depois tem de sair identica a primeira via.
CREATE TABLE IF NOT EXISTS cx_recibos (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    numero INTEGER NOT NULL,
    ano INTEGER NOT NULL,
    data_emissao TEXT NOT NULL,
    protocolo_id INTEGER,
    protocolo_numero TEXT,
    pagador TEXT NOT NULL,
    pagador_documento TEXT,
    endereco TEXT,
    valor_total TEXT NOT NULL,
    valor_extenso TEXT,
    forma_pagamento TEXT,
    discriminacao TEXT,               -- JSON com os atos e os fundos
    corpo TEXT,                       -- teor congelado na emissao
    observacao TEXT,
    cancelado INTEGER NOT NULL DEFAULT 0,
    motivo_cancelamento TEXT,
    cancelado_em TEXT,
    cancelado_por TEXT,
    hash_recibo TEXT,
    vias INTEGER NOT NULL DEFAULT 1,
    emitido_por INTEGER,
    criado_em TEXT NOT NULL,
    UNIQUE(numero, ano),
    FOREIGN KEY(protocolo_id) REFERENCES cx_protocolos(id),
    FOREIGN KEY(emitido_por) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_recibos_data ON cx_recibos(data_emissao);
CREATE INDEX IF NOT EXISTS ix_cx_recibos_pagador ON cx_recibos(pagador);

-- Depósito prévio: dinheiro que entra antes do ato e vai sendo consumido.
CREATE TABLE IF NOT EXISTS cx_depositos (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    data TEXT NOT NULL,
    depositante TEXT NOT NULL,
    depositante_documento TEXT,
    valor TEXT NOT NULL,
    saldo TEXT NOT NULL,
    protocolo_id INTEGER,
    observacao TEXT,
    encerrado INTEGER NOT NULL DEFAULT 0,
    origem TEXT NOT NULL DEFAULT 'MANUAL',
    origem_chave TEXT,
    criado_em TEXT NOT NULL,
    criado_por TEXT,
    FOREIGN KEY(protocolo_id) REFERENCES cx_protocolos(id)
);

-- ------------------------------------------------ tabela de emolumentos
--
-- Vem do E-Oficio, que a mantem atualizada. Nao se digita aqui: a tabela do
-- TJMA muda por ato normativo e por exercicio, e manter uma copia editavel a
-- mao seria criar uma segunda verdade.
--
-- `codigo` (aqui e em `cx_servicos`) e o numero do E-Oficio, gravado como
-- veio: sem IDENTITY, que o banco geraria por conta propria e que nao anda
-- com o numero gravado a mao.
CREATE TABLE IF NOT EXISTS cx_vigencias (
    codigo bigint PRIMARY KEY,
    descricao TEXT,
    vigente INTEGER NOT NULL DEFAULT 0,
    servicos INTEGER NOT NULL DEFAULT 0,
    faixas INTEGER NOT NULL DEFAULT 0,
    importado_em TEXT
);

-- O catalogo de atos: descricao e codigo do TJ. O VALOR nao mora aqui.
CREATE TABLE IF NOT EXISTS cx_servicos (
    codigo bigint PRIMARY KEY,
    codigo_tj TEXT,
    descricao TEXT,
    descricao_norm TEXT,
    grupo INTEGER,
    tipo_selo INTEGER,
    id_tj INTEGER,
    ativo INTEGER NOT NULL DEFAULT 1,
    emolumento INTEGER NOT NULL DEFAULT 1,
    selo_fiscal INTEGER NOT NULL DEFAULT 1,
    observacao TEXT
);
CREATE INDEX IF NOT EXISTS ix_cx_serv_tj ON cx_servicos(codigo_tj);
CREATE INDEX IF NOT EXISTS ix_cx_serv_norm ON cx_servicos(descricao_norm);

-- O valor de cada ato em cada vigencia, com os fundos ja discriminados.
CREATE TABLE IF NOT EXISTS cx_servico_valores (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    servico INTEGER NOT NULL,
    vigencia INTEGER NOT NULL,
    emolumentos TEXT,
    ferc TEXT,          -- FERMOJU na origem; FERC no selo do TJMA
    femp TEXT,          -- curValor_MP  — Ministerio Publico
    fadep TEXT,         -- curValor_DP  — Defensoria Publica
    ferrfis TEXT,
    total TEXT,
    id_tj INTEGER,
    UNIQUE(servico, vigencia),
    FOREIGN KEY(servico) REFERENCES cx_servicos(codigo),
    FOREIGN KEY(vigencia) REFERENCES cx_vigencias(codigo)
);

-- Atos cobrados por faixa de valor do negocio (compra e venda, hipoteca...).
CREATE TABLE IF NOT EXISTS cx_faixas (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    tabela INTEGER NOT NULL,
    vigencia INTEGER NOT NULL,
    de TEXT NOT NULL,
    ate TEXT NOT NULL,
    codigo_tj TEXT,
    emolumentos TEXT,
    ferc TEXT, femp TEXT, fadep TEXT, ferrfis TEXT,
    total TEXT,
    id_tj INTEGER,
    FOREIGN KEY(vigencia) REFERENCES cx_vigencias(codigo)
);
CREATE INDEX IF NOT EXISTS ix_cx_faixas ON cx_faixas(vigencia, tabela);

-- Vem antes de `cx_rejeitados`: a chave estrangeira de la aponta para ca, e o
-- PostgreSQL so a aceita com a tabela-alvo ja criada.
CREATE TABLE IF NOT EXISTS cx_importacoes (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    arquivo TEXT,
    executada_em TEXT NOT NULL,
    executada_por INTEGER,
    relatorio TEXT
);

-- Quarentena propria. A do Registro de Imoveis fica so com o que e do RI:
-- misturar as duas faria a tela de importacao do acervo mostrar problema de
-- caixa, e ninguem saberia de onde veio.
CREATE TABLE IF NOT EXISTS cx_rejeitados (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    importacao_id INTEGER,
    entidade TEXT NOT NULL,
    chave_origem TEXT,
    motivo TEXT NOT NULL,
    conteudo TEXT,
    FOREIGN KEY(importacao_id) REFERENCES cx_importacoes(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_rej ON cx_rejeitados(entidade);

-- ------------------------------------------- a nota de exigencia geral
--
-- «precisamos que todas as atribuicoes tenham nota de exigencia» — o
-- oficial, 26/10/2026. O RI tem a sua (`ri_notas_devolutivas`, presa a
-- prenotacao) e o RCPJ/RTD tem a sua (a qualificacao NEGATIVA do titulo,
-- `rg_qualificacoes`); Notas, Registro Civil e Protesto nao tinham nenhuma.
-- Esta e a deles, presa ao PROTOCOLO GERAL, que e a porta das seis
-- atribuicoes. A regra mora em `caixa_exigencia.py`.
--
-- UMA LINHA E UMA NOTA, com uma ou mais exigencias (uma por linha do
-- texto), como a do RI. NAO SE APAGA: nasce ABERTA e sai CUMPRIDA (quem e
-- quando) ou CANCELADA (com motivo). O numero e por protocolo, e o UNIQUE
-- impede duas notas nº 1 no mesmo atendimento.
CREATE TABLE IF NOT EXISTS cx_exigencias (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    protocolo_id INTEGER NOT NULL,
    numero INTEGER NOT NULL,
    atribuicao TEXT NOT NULL,          -- NOTAS | FIRMAS | RCPN | PROTESTO | OUTROS
    texto TEXT NOT NULL,               -- o que falta o interessado trazer ou fazer
    fundamento TEXT,
    prazo_ate TEXT,
    situacao TEXT NOT NULL DEFAULT 'ABERTA',   -- ABERTA | CUMPRIDA | CANCELADA
    aberta_em TEXT NOT NULL,
    aberta_por TEXT,
    aberta_por_id INTEGER,
    cumprida_em TEXT,
    cumprida_por TEXT,
    cumprida_observacao TEXT,
    cancelada_em TEXT,
    cancelada_por TEXT,
    cancelada_motivo TEXT,
    UNIQUE(protocolo_id, numero),
    FOREIGN KEY(protocolo_id) REFERENCES cx_protocolos(id),
    FOREIGN KEY(aberta_por_id) REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS ix_cx_exigencias_protocolo
    ON cx_exigencias(protocolo_id, situacao);
"""

MIGRACOES: tuple[tuple[str, str, str], ...] = (
    # ENCERRAR O PROTOCOLO DO BALCAO — o debito que estava no `CLAUDE.md`.
    #
    #   Medido em 28/08/2026: **640 protocolos ABERTOS**, todos vindos do
    #   E-Oficio e **nenhum com um unico item**. Sao atendimentos que
    #   comecaram e nunca viraram servico — «orcamento», «CERTIDAO», «2a VIA
    #   NASCIMENTO». O cliente perguntou o preco e nao voltou.
    #
    #   O MOTIVO E COLUNA, E NAO UM `1`: quem ler daqui a dois anos precisa
    #   saber POR QUE aquele protocolo ficou em branco — a mesma razao pela
    #   qual `rc_assentos.livro_a_confirmar` guarda texto.
    ("cx_protocolos", "encerramento_motivo", "TEXT"),
    ("cx_protocolos", "encerrado_por", "TEXT"),
    # O PERIODO de cada vigencia da tabela de emolumentos.
    #
    # A tabela nascia so com a marca `vigente`, e por isso o sistema so sabia
    # responder "quanto custa hoje". Quem relavra ato de marco de 2023, ou
    # reimprime recibo de 2024, precisa de "quanto custava naquele dia" — e
    # cobrar pela tabela de outro ano e devolucao de emolumento. O E-Oficio
    # tem os periodos em `tbVigencia`, com data de inicio e fim; sao eles que
    # entram aqui.
    ("cx_vigencias", "inicio", "TEXT"),
    ("cx_vigencias", "fim", "TEXT"),
    # O deposito previo passou a poder ser lancado direto na tela do titulo do
    # Registro de Imoveis — e la que o apresentante deixa o adiantamento. Sem
    # esta coluna, o dinheiro ficaria no caixa sem dizer a que titulo pertence,
    # e a pergunta "quanto ja foi pago neste titulo?" nao teria resposta.
    ("cx_depositos", "ri_protocolo_id", "INTEGER"),
    # E o ato de livro do Tabelionato de Notas: escritura tambem tem
    # adiantamento, e o dinheiro precisa dizer a que ato pertence — senao a
    # pergunta "quanto ja foi pago nesta escritura?" nao tem resposta.
    ("cx_depositos", "nt_ato_id", "INTEGER"),
    # (declarada uma vez so: ela estava repetida mais abaixo ate
    #  25/08/2026 — o `init_*` a ignorava, mas lista de migracao com
    #  linha repetida faz quem le contar errado)
    ("cx_depositos", "atualizado_em", "TEXT"),
    # Edicao e exclusao de lancamento, pedidas pela serventia. O lancamento
    # sai das contas e das listas, mas o registro fica: quem excluiu, quando e
    # por que. Caixa que perde linha sem deixar rastro nao se defende em
    # correicao — e quem pergunta nao aceita "sumiu".
    ("cx_lancamentos", "excluido", "INTEGER NOT NULL DEFAULT 0"),
    ("cx_lancamentos", "motivo_exclusao", "TEXT"),
    ("cx_lancamentos", "excluido_em", "TEXT"),
    ("cx_lancamentos", "excluido_por", "TEXT"),
    ("cx_lancamentos", "editado_em", "TEXT"),
    ("cx_lancamentos", "editado_por", "TEXT"),
    ("cx_lancamentos", "historico", "TEXT"),   # JSON com os valores anteriores
    # Deposito previo: quanto ainda resta e a que protocolo foi consumido.
    # Numero de ordem do lancamento, continuo por exercicio. O id interno nao
    # serve para isso: ele nao reinicia no ano, nao aparece em relatorio e nao
    # e o que se cita quando alguem pergunta "qual lancamento?".
    ("cx_lancamentos", "numero", "INTEGER"),
    ("cx_lancamentos", "ano", "INTEGER"),
    # Protocolo de mero calculo de emolumentos: nasce so para orcar, e o
    # recibo tem de dizer isso com todas as letras, para nao ser confundido
    # com pagamento de ato.
    ("cx_protocolos", "tipo", "TEXT NOT NULL DEFAULT 'SERVICO'"),
    # «OUTRA ENTRADA» DIZ SE É RECEITA DO TITULAR (26/10/2026, ordem do oficial:
    # «pergunta pra quem cadastra dizer se é ou não»). 1 entra no carnê-leão, 0
    # fica fora, NULL é a antiga, sem resposta.
    ("cx_lancamentos", "receita_do_titular", "INTEGER"),
    # O PAGAMENTO FEITO EM DATA ANTERIOR — pedido do oficial, 03/11/2026: quitar o item do cliente que
    # pagou dias antes (o PIX de anteontem) para poder lavrar o selo. `data` continua sendo o dia em que
    # se registra — o caixa fechado não reabre, e a numeração, o hash e a conferência ficam como estão;
    # `data_pagamento` é só informação (NULL = no mesmo dia), com o comprovante e a justificativa. O
    # carnê-leão não a lê: «o recebimento efetivo ocorre apenas com a emissão do selo do ato».
    ("cx_lancamentos", "data_pagamento", "TEXT"),
    ("cx_lancamentos", "comprovante_pagamento", "TEXT"),
    ("cx_lancamentos", "justificativa_pagamento", "TEXT"),
    ("cx_lancamentos", "pagamento_aprovado_por", "TEXT"),
    # Quitacao item a item. Um protocolo pode ter tres atos e so um pago; sem
    # isto, "a pagar" e "pago" so existem no protocolo inteiro, e o balcao
    # perde a conta do que falta.
    ("cx_protocolo_atos", "quitado", "INTEGER NOT NULL DEFAULT 0"),
    ("cx_protocolo_atos", "quitado_em", "TEXT"),
    ("cx_protocolo_atos", "quitado_por", "TEXT"),
    ("cx_protocolo_atos", "lancamento_id", "INTEGER"),
    ("cx_protocolo_atos", "servico_codigo", "INTEGER"),
    ("cx_protocolo_atos", "base_calculo", "TEXT"),
    ("cx_protocolo_atos", "origem_valor", "TEXT"),   # TABELA | FAIXA | MANUAL
    # O RECIBO DO ITEM PAGO PELO DEPÓSITO PRÉVIO (F005, 24/11/2026). O item
    # quitado no caixa leva a marca no lançamento (`cx_lancamentos.recibo_id`);
    # o pago pelo depósito não tem lançamento, e sem a marca aqui o mesmo
    # dinheiro sairia em dois recibos do protocolo. Coluna nova, vazia: os
    # recibos já emitidos ficam como estão.
    ("cx_protocolo_atos", "recibo_id", "INTEGER"),
    # Numero de controle do deposito, no mesmo padrao do protocolo.
    ("cx_depositos", "numero", "TEXT"),
    # O que foi recebido no balcao. O protocolo de recepcao e o comprovante de
    # que o papel entrou: sem descrever o documento, o cartorio nao consegue
    # provar o que recebeu nem o cliente cobrar o que entregou (Codigo de
    # Normas CGJ/MA, dever de recibo da documentacao apresentada).
    ("cx_protocolos", "documento_tipo", "TEXT"),
    ("cx_protocolos", "documento_numero", "TEXT"),
    ("cx_protocolos", "documento_descricao", "TEXT"),
    ("cx_protocolos", "recepcao_em", "TEXT"),
    # Funcao de quem atende. Vai impressa embaixo da assinatura no orcamento e
    # no protocolo de recepcao: quem assina por delegacao tem de dizer em que
    # qualidade assina.
    ("users", "funcao", "TEXT"),
    # Conta de robo (Grok Bot): nao sela automaticamente. 05/10/2026.
    ("users", "eh_robo", "INTEGER NOT NULL DEFAULT 0"),
    # **UM PROTOCOLO, VÁRIOS ATOS — pedido do oficial em 11/09/2026: "o
    # normal é um protocolo para todo o trabalho pedido pelo cliente".**
    #
    # Até aqui, escolher um protocolo na tela de lançar pegava TODOS os
    # itens dele de uma vez — certo quando o protocolo cobre um ato só
    # (a maioria: 101 de 120 medidos), errado quando cobre vários (duas
    # averbações do mesmo pacote RCPJ/RTD, por exemplo): a segunda
    # averbação pediria de novo os selos da primeira.
    #
    # `usado_em` marca que aquele item JÁ foi apontado a um ato — fica
    # fora da lista na próxima vez que o mesmo protocolo for escolhido.
    # `usado_por_ato_id` é o rastro de qual ato o consumiu, para quem for
    # conferir depois. Sem coluna nenhuma marcada, o item continua
    # disponível — exatamente como sempre foi.
    # **O ITEM TEM QUANTIDADE, E ELA SE GASTA POR UNIDADE** — relato do
    # oficial em 15/09/2026: «a prenotacao 11571 e o protocolo 2026.09.23 nao
    # estao permitindo que eu use um selo de averbacao para o ato que preciso,
    # ainda que conste no protocolo 5 atos de averbacao sem valor».
    #
    #   `usado_em` é um SIM/NÃO, e o item do protocolo dele tem
    #   **quantidade 5**: a primeira averbação marcou a linha inteira, e as
    #   outras quatro sumiram da tela. Medido na produção no mesmo dia: **4
    #   itens** com quantidade > 1 já marcados, e **83 unidades perdidas** —
    #   uma delas de quantidade **66** (arquivamento do RTD/RCPJ), consumida
    #   por um ato só.
    #
    #   E A REGRA DA CASA JÁ DIZIA ISSO: «a conta é por unidade — o protocolo
    #   2026.08.103 abriu um item 13.18 com quantidade 10, e saíram 10 selos».
    #   O contador é que faltava.
    #
    #   `usado_em` FICA, e passa a querer dizer «a última unidade foi gasta».
    #   Apagá-lo perderia a data de quem já consumiu, e a ficha do protocolo o
    #   mostra.
    ("cx_protocolo_atos", "quantidade_usada", "INTEGER"),
    ("cx_protocolo_atos", "usado_em", "TEXT"),
    ("cx_protocolo_atos", "usado_por_ato_id", "INTEGER"),
    # **`usado_por_ato_id` SOZINHO É AMBÍGUO** — achado em 12/09/2026, ao
    # tentar mostrar na ficha do protocolo QUEM consumiu cada item: o
    # mesmo protocolo RCPJ/RTD grava aí tanto o `id` de `rg_atos` (quando
    # uma averbação consome o item) quanto o `id` de `at_certidoes` (quando
    # uma certidão consome — `_selar_a_certidao_rtdpj`), e os dois IDs
    # colidem (existe `rg_atos` id=2 E `at_certidoes` id=2, sem relação
    # nenhuma um com o outro). `usado_por_tabela` diz em qual das duas
    # tabelas procurar — sem ela, mostrar "consumido pelo ato nº 2" corre
    # o risco de apontar para o ato errado.
    ("cx_protocolo_atos", "usado_por_tabela", "TEXT"),
    # **O TIPO DE SERVIÇO DO DEPÓSITO — RELATO #50, SEGUNDA METADE.**
    #
    # A frase do oficial, de 11/09/2026, na tela do depósito prévio: «neste
    # campo de depósito prévio deve conter data do depósito. **informações do
    # tipo de serviço**». A data foi a primeira metade (feita em 15/09); esta
    # é a segunda.
    #
    # MEDIDO na produção em 17/09/2026, nos 14 depósitos: **8 não têm vínculo
    # nenhum** — nem protocolo, nem prenotação, nem ato —, e nesses o serviço
    # foi escrito à mão na observação: «REGISTRO ESCRITURA DE COMPRA E VENDA
    # LAVRADA NESTA», «AVERBAÇÕES CADASTROS RURAIS», «GEORREFERENCIAMENTO
    # AGUARDANDO CUMPRIMENTO DE NOTA». **Texto livre não se soma, não se
    # filtra e não se confere** — foi por isso que o pedido veio.
    #
    # `atribuicao` fala a MESMA língua de `cx_protocolos.atribuicao`, que é a
    # que esta casa já usa para dizer de que atribuição é o atendimento. O
    # vocabulário é medido, e são oito valores em 17/09/2026: FIRMAS 13.168 ·
    # RCPN 4.882 · RI 2.848 · NOTAS 235 · PROTESTO 212 · RTD 38 · OUTROS 3 ·
    # RCPJ 1. Escrever menos do que isso faria a tela recusar atendimento que
    # a casa faz todos os dias.
    #
    # `servico_codigo` é o item do catálogo da casa (`cx_servicos`), com o
    # mesmo nome e o mesmo tipo de `cx_protocolo_atos.servico_codigo`: a mesma
    # palavra quer dizer a mesma coisa nos dois lugares.
    #
    # AS DUAS SÃO OPCIONAIS, e é decisão do oficial: **8 dos 14 depósitos são
    # soltos**, e o dinheiro deixado «para quando o título chegar» é legítimo.
    # A lista declara quantos estão sem tipo em vez de recusar o que a casa
    # sempre fez.
    ("cx_depositos", "atribuicao", "TEXT"),
    ("cx_depositos", "servico_codigo", "INTEGER"),
    # **O ORÇAMENTO DO DEPÓSITO — CN-MA art. 198, VI, e art. 197 (LD06,
    # 21/10/2026).** O livro tem de trazer «a descrição completa do orçamento,
    # inclusive seus acréscimos», e o recibo do depósito, «a discriminação
    # orçamentária de todos os valores previstos». O cadastro guardava, no
    # máximo, UM serviço do catálogo, sem valor nem fundo — o próprio livro
    # declarava a falta.
    #
    #   `orcamento` é o orçamento CONGELADO no dia do depósito (JSON: os itens
    #   com o código do TJ, os emolumentos e cada fundo, e a soma), como o teor
    #   do recibo: tabela nova ou item mexido depois não muda o que foi dito ao
    #   cliente quando ele deixou o dinheiro.
    #
    #   `lancamento_id` é o lançamento de caixa que o depósito gerou. Sem ele,
    #   o recibo daquele lançamento não tinha como achar o depósito — e era lá
    #   que o orçamento tinha de sair.
    ("cx_depositos", "orcamento", "TEXT"),
    ("cx_depositos", "lancamento_id", "bigint"),
    # **O PORTAL DO CLIENTE — «código no recibo» (o oficial, 26/10/2026).**
    #
    #   Cada protocolo ganha um código de acompanhamento aleatório, impresso no
    #   recibo e no protocolo de recepção; com NÚMERO + CÓDIGO o cliente vê o
    #   andamento sem entrar no servidor da casa. O código é senha do cliente:
    #   `acompanhamento_hash` é o hash que confere (PBKDF2, e é ele que vai à
    #   VPS); `acompanhamento_cifra` é o código cifrado com a chave do cofre,
    #   FORA do banco, para reimprimir. Em claro, ele não fica em lugar nenhum.
    #   Ver `acompanhamento_cliente.py`.
    ("cx_protocolos", "acompanhamento_hash", "TEXT"),
    ("cx_protocolos", "acompanhamento_cifra", "TEXT"),
    ("cx_protocolos", "acompanhamento_em", "TEXT"),
    #   O que já foi empurrado para a VPS (`portal_cliente.py`): a impressão
    #   digital do último retrato aceito, para o mesmo retrato não subir de novo
    #   a cada rodada, e quando subiu.
    ("cx_protocolos", "portal_marca", "TEXT"),
    ("cx_protocolos", "portal_enviado_em", "TEXT"),
    # PRONTO PARA RETIRAR — o acompanhamento do protocolo (26/10/2026).
    #
    #   «quero que implementemos o acompanhamento de protocolo com notificacao
    #    automatica para o cliente» — o oficial, 25/10/2026.
    #
    #   O protocolo geral tinha ABERTO, A_PAGAR, PAGO, ENTREGUE e CANCELADO, e
    #   nenhuma palavra para «o serviço está pronto, falta o cliente buscar».
    #   É MARCA, e não situação nova: `situacao` sai dos itens
    #   (`_atualizar_situacao`) e um sexto valor ali faria as listas e o
    #   painel dos inacabados lerem errado o que já leem certo. A marca guarda
    #   quando e quem; desmarcar a apaga (o rastro fica na auditoria). Quem a
    #   lê é a tela do protocolo e o aviso de andamento (`andamento_avisos`).
    ("cx_protocolos", "pronto_retirar_em", "TEXT"),
    ("cx_protocolos", "pronto_retirar_por", "TEXT"),
    # O CÁLCULO QUE VIROU SERVIÇO — pedido do oficial, 01/11/2026. Medido na
    #   produção: 56 protocolos abertos como «só cálculo» foram quitados, com 109
    #   itens no caixa, porque as duas opções pareciam a mesma. `data_abertura`
    #   não se regrava: é quando o cálculo foi aberto. `servico_desde` é quando o
    #   serviço entrou, e é essa a data que a recepção afirma.
    ("cx_protocolos", "servico_desde", "TEXT"),
    ("cx_protocolos", "virou_servico_em", "TEXT"),
    ("cx_protocolos", "virou_servico_por", "TEXT"),
    ("cx_protocolos", "virou_servico_motivo", "TEXT"),
)

# Funcoes possiveis de quem atende ao balcao, na nomenclatura da Lei 8.935/94
# (arts. 20 e 21) e do Codigo de Normas.
#
# **AS QUATRO FORMAS FEMININAS ENTRARAM EM 15/09/2026, e o relato #45 e' a
# razao.** A Lei nomeia o cargo no masculino, e ate 12/09/2026 esta lista era
# a UNICA que a tela oferecia — de modo que a Beatriz, substituta desta casa,
# so' podia ser cadastrada como «Substituto», e foi: medido na auditoria de
# 14/08/2026 19:37, `USER_FUNCAO_ALTERADA {"funcao": "Substituto"}`, e o oficial
# relatou em 09/09 que a funcao saia no protocolo do caixa no masculino.
#
# Ele corrigiu isso na tela em 12/09/2026 01:47 (`CARGOS_ALTERADOS`, com as
# oito formas) — e a correcao ficou SO' na instalacao dele, porque
# `DEFAULT_SETTINGS` semeia esta lista sem sobrescrever (chave existente fica): o que ja esta
# gravado nao se corrige, e o que e' semeado e' o de fabrica. **Instalacao nova
# nascia oferecendo o masculino para todas as mulheres da casa**, e o defeito
# que ele relatou voltaria — pelo mesmo caminho e sem ninguem ver.
#
# A lista daqui passa a ser a DELE, na ordem em que ele a deixou: e' o piso de
# quem instala, e a tela continua mandando depois.
FUNCOES = (
    "Tabelião e Oficial de Registro",
    "Tabeliã e Oficial de Registro",
    "Substituto",
    "Substituta",
    "Escrevente Autorizado",
    "Escrevente Autorizada",
    "Escrevente",
    "Auxiliar",
)

TIPOS_DOCUMENTO = (
    "Escritura pública", "Instrumento particular", "Contrato", "Procuração",
    "Formal de partilha", "Carta de sentença", "Mandado judicial",
    "Ofício", "Certidão", "Requerimento", "Título de crédito",
    "Documento pessoal", "Outro",
)


def init_caixa_schema(con) -> None:
    """Cria as tabelas do caixa. Idempotente, como o resto do sistema."""
    bd = banco(con)
    for comando in re.split(r";[ \t]*\n", SCHEMA):
        if re.sub(r"--[^\n]*", "", comando).strip():
            bd.escrever(comando)
    for tabela, coluna, tipo in MIGRACOES:
        if not bd.tem_coluna(tabela, coluna):
            bd.escrever(f"ALTER TABLE {tabela} ADD COLUMN {coluna} {tipo}")
    marcar_usuarios_robo_por_nome(bd)


def marcar_usuarios_robo_por_nome(con) -> list:
    """Marca eh_robo=1 quem o nome/login indica (Robo/Robô/grok). Idempotente.

    So preenche quem ainda esta em 0: o ADMIN pode desmarcar a mao.
    """
    import nome_humano as NOMEHUM
    bd = banco(con)
    # Banco minimo (testes de custas/caixa) tem `users` sem login/nome:
    # sem as tres colunas nao ha o que marcar, e o caixa sobe assim mesmo.
    if not all(bd.tem_coluna("users", c)
               for c in ("eh_robo", "username", "full_name")):
        return []
    marcados = []
    rows = bd.ler(
        "SELECT id, username, full_name, COALESCE(eh_robo,0) AS eh_robo "
        "FROM users ORDER BY id")
    for row in rows:
        uid = row["id"]
        login = row["username"]
        nome = row["full_name"]
        ja = row["eh_robo"]
        if int(ja or 0) == 1:
            continue
        nome_s = (nome or "").strip()
        login_s = (login or "").strip()
        forma = (login_s + " " + nome_s).casefold()
        if (NOMEHUM.eh_rotulo_de_maquina(nome_s)
                or NOMEHUM.eh_rotulo_de_maquina(login_s)
                or "grok" in forma):
            bd.escrever("UPDATE users SET eh_robo=1 WHERE id=%s", (uid,))
            marcados.append((uid, login_s, nome_s))
    return marcados


# ------------------------------------------------------------- dinheiro

def centavos(valor: Any) -> int:
    """Le valor a brasileira e devolve CENTAVOS, como inteiro.

    Dinheiro em ponto flutuante erra: 0,1 + 0,2 nao da 0,3. Aqui tudo o que e
    conta acontece em centavos inteiros, e a virgula so aparece na tela.
    """
    if valor is None:
        return 0
    if isinstance(valor, int):
        return valor * 100 if abs(valor) < 10 ** 7 else valor
    s = str(valor).strip()
    if not s:
        return 0
    negativo = s.startswith("-") or "(" in s
    s = "".join(c for c in s if c.isdigit() or c in ",.")
    if not s:
        return 0
    if "," in s:                      # 1.234,56
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:            # 1.234.567
        s = s.replace(".", "")
    try:
        total = int(round(float(s) * 100))
    except ValueError:
        return 0
    return -total if negativo else total


def reais(cents: int) -> str:
    """Centavos -> '1.234,56'."""
    sinal = "-" if cents < 0 else ""
    c = abs(int(cents))
    inteiro, resto = divmod(c, 100)
    return f"{sinal}{inteiro:,}".replace(",", ".") + f",{resto:02d}"


class ValorAmbiguo(ValueError):
    """O valor digitado admite duas leituras: a tela recusa e diz como escrever."""


# BASE DE CÁLCULO SEM ADIVINHAR — selo 27717, AV-5 da matrícula 2874 (17/11/2026).
# `centavos()` é tolerante de propósito (lê o caixa importado, o E-Ofício e o
# número que vem de outro programa) e lê «553.298.87» e «55329887» como
# R$ 55.329.887,00: o ato foi selado com a base cem vezes maior e o selo saiu
# de R$ 11.977,56 em vez de R$ 2.795,50. Para o valor DIGITADO que vai ao
# Tribunal (a base do selo), a leitura é esta, que recusa o que tem duas
# leituras e diz o que entendeu.
_BR_COM_MILHAR = re.compile(r"^\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?$")   # 553.298,87 / 1.234.567
_BR_SEM_MILHAR = re.compile(r"^\d+(?:,\d{1,2})?$")                  # 553298,87 / 70000
_PONTO_DECIMAL = re.compile(r"^\d+\.\d{1,2}$")                       # 553298.87
#: Só dígitos, sem vírgula, a partir daqui (R$ 1 milhão) é o caso que dobra
#: de sentido: «55329887» são 55 milhões, ou 553 mil com os centavos colados?
DIGITOS_SEM_SEPARADOR_AMBIGUOS = 7


def centavos_estrito(valor: Any) -> int:
    """Lê a base de cálculo digitada e devolve CENTAVOS. Sobe `ValorAmbiguo`.

    Aceita: «553.298,87», «553298,87», «553298.87» (um ponto e um ou dois
    dígitos), «1.234.567» (grupos de três), «70000» e «R$ 1.234,56».
    Recusa: mais de um ponto com o último grupo fora de três dígitos
    («553.298.87»), vírgula antes de ponto («553,298.87»), duas vírgulas,
    letras, valor negativo e dígitos sem separador a partir de sete
    («55329887»). Vazio é zero — quem exige o valor é o item.
    """
    if valor is None:
        return 0
    bruto = str(valor).strip()
    s = bruto.replace("R$", "").replace(" ", "").replace(" ", "")
    if not s:
        return 0
    exemplo = "use vírgula para os centavos e ponto só no milhar, como 553.298,87"
    if s.startswith("-"):
        raise ValorAmbiguo(f"Valor «{bruto}» negativo: a base de cálculo não é negativa.")
    if _BR_COM_MILHAR.match(s) or _BR_SEM_MILHAR.match(s):
        if "," not in s and "." not in s and len(s) >= DIGITOS_SEM_SEPARADOR_AMBIGUOS:
            inteiro = int(s)
            raise ValorAmbiguo(
                f"Valor «{bruto}» sem vírgula nem ponto: são R$ {reais(inteiro * 100)} "
                f"ou R$ {reais(inteiro)}? Escreva com a vírgula dos centavos "
                f"({reais(inteiro)} ou {reais(inteiro * 100)}).")
        inteiro, _, cents = s.replace(".", "").partition(",")
        return int(inteiro) * 100 + int((cents + "00")[:2])
    if _PONTO_DECIMAL.match(s):
        inteiro, _, cents = s.partition(".")
        return int(inteiro) * 100 + int((cents + "00")[:2])
    if "," in s and "." in s and s.rfind(",") < s.rfind("."):
        raise ValorAmbiguo(f"Valor «{bruto}» no formato americano: {exemplo}.")
    if s.count(".") > 1:
        raise ValorAmbiguo(
            f"Valor «{bruto}» ambíguo: com mais de um ponto, o último grupo "
            f"tem de ter três dígitos. Se os dois últimos são centavos, {exemplo}.")
    raise ValorAmbiguo(f"Valor «{bruto}» não é um valor em reais: {exemplo}.")


_UNIDADES = ("", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove",
             "dez", "onze", "doze", "treze", "quatorze", "quinze", "dezesseis",
             "dezessete", "dezoito", "dezenove")
_DEZENAS = ("", "", "vinte", "trinta", "quarenta", "cinquenta", "sessenta",
            "setenta", "oitenta", "noventa")
_CENTENAS = ("", "cento", "duzentos", "trezentos", "quatrocentos", "quinhentos",
             "seiscentos", "setecentos", "oitocentos", "novecentos")


def _ate_999(n: int) -> str:
    if n == 100:
        return "cem"
    partes = []
    c, resto = divmod(n, 100)
    if c:
        partes.append(_CENTENAS[c])
    if resto < 20:
        if resto:
            partes.append(_UNIDADES[resto])
    else:
        d, u = divmod(resto, 10)
        partes.append(_DEZENAS[d] + (f" e {_UNIDADES[u]}" if u else ""))
    return " e ".join(p for p in partes if p)


def por_extenso(cents: int) -> str:
    """'R$ 1.234,56' -> 'mil, duzentos e trinta e quatro reais e cinquenta e seis centavos'.

    O recibo precisa do valor por extenso: e o que impede alteracao do
    algarismo depois de entregue.
    """
    cents = int(cents)
    inteiro, centavos_ = divmod(abs(cents), 100)
    blocos = []
    for divisor, singular, plural in ((10 ** 9, "bilhão", "bilhões"),
                                      (10 ** 6, "milhão", "milhões"),
                                      (1000, "mil", "mil")):
        quant, inteiro = divmod(inteiro, divisor)
        if quant:
            nome = singular if quant == 1 else plural
            prefixo = "" if (divisor == 1000 and quant == 1) else _ate_999(quant) + " "
            blocos.append(f"{prefixo}{nome}".strip())
    if inteiro:
        blocos.append(_ate_999(inteiro))
    inteiros = abs(cents) // 100
    if not inteiros:
        # Valor de centavos apenas: "cinquenta centavos", nao "zero reais e
        # cinquenta centavos".
        if not centavos_:
            return "zero reais"
        return f"{_ate_999(centavos_)} {'centavo' if centavos_ == 1 else 'centavos'}"

    texto = ", ".join(blocos)
    # "dois milhoes DE reais": a preposicao entra quando o valor termina em
    # milhao ou bilhao redondo, sem parcela menor depois.
    redondo = len(blocos) == 1 and blocos[0].endswith(("milhão", "milhões",
                                                       "bilhão", "bilhões"))
    moeda = "real" if inteiros == 1 else "reais"
    reais_txt = f"{texto} {'de ' if redondo else ''}{moeda}"
    if centavos_:
        reais_txt += (f" e {_ate_999(centavos_)} "
                      f"{'centavo' if centavos_ == 1 else 'centavos'}")
    return reais_txt


def hash_recibo(numero: int, ano: int, pagador: str, valor: str,
                data: str, corpo: str) -> str:
    """Impressao digital do recibo, para provar que a via reimpressa e a mesma."""
    bruto = f"{numero}|{ano}|{pagador}|{valor}|{data}|{corpo or ''}"
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


def hash_lancamento(caixa_id: Any, data: str, natureza: str, valor: str,
                    descricao: str, anterior: str | None) -> str:
    """Encadeia os lancamentos, como se faz com os atos da matricula."""
    bruto = f"{caixa_id}|{data}|{natureza}|{valor}|{descricao or ''}|{anterior or ''}"
    return hashlib.sha256(bruto.encode("utf-8")).hexdigest()


class CaixaError(ValueError):
    """Impedimento de regra do caixa, com a mensagem pronta para o balcao."""


# --------------------------- o protocolo e o caixa sao a mesma coisa
#
# A DECISAO DO OFICIAL, EM 27/08/2026
#     «Juntemos protocolo geral com o caixa. No caixa/protocolo geral colocamos
#     os servicos prestados.»
#
# O QUE HAVIA ANTES, E POR QUE ERA DEFEITO
#     O protocolo guardava os servicos com os valores da tabela do tribunal, e
#     quitar um item **so marcava uma bandeira**: `quitado=1`. O dinheiro
#     entrava no caixa por OUTRO caminho — o botao «cobrar» da ficha do ato.
#
#     Dois trilhos para o mesmo dinheiro e como eles divergem: o protocolo dizia
#     que o cliente pagou, o caixa nao tinha o lancamento, e a conferencia do
#     dia fechava com uma diferenca que ninguem sabia de onde vinha.
#
#     Medido em 27/08/2026: `cx_protocolo_atos.lancamento_id` era NULL em
#     **32.416 de 32.416**. Nenhum item de protocolo jamais virou dinheiro.
#
# O VALOR NAO SE RECALCULA AQUI
#     Ele ja foi calculado quando o item entrou no protocolo, pela tabela
#     vigente na data. Recalcular na quitacao faria o cliente pagar um preco
#     diferente do que lhe foi dito no balcao — e tabela nova entre uma coisa e
#     outra e exatamente o caso em que isso aconteceria.


#: As formas em que o pagamento de dia anterior se prova por comprovante — decisão do oficial,
#: 03/11/2026: PIX, TED, depósito e cartão. ESPÉCIE NÃO: o dinheiro que entrou na gaveta noutro dia se
#: acerta na conferência daquele dia.
FORMAS_DE_PAGAMENTO_ANTERIOR = ("PIX", "TRANSFERENCIA", "DEPOSITO", "DEBITO", "CREDITO")


def conferir_pagamento_anterior(*, data_pagamento: Any, hoje: str, forma: Any, comprovante: Any,
                                justificativa: Any, aprovado_por: Any = None) -> dict:
    """O pagamento de dia anterior que se pode registrar, ou a recusa (CaixaError). So calcula.

    Dentro do ano corrente, qualquer pessoa do caixa, com o comprovante e a justificativa; de ano
    anterior, só com a aprovação de outra pessoa (`aprovado_por`, conferido pela rota); data futura,
    nunca — decisões do oficial de 03/11/2026.
    """
    from datetime import date as _date
    texto = str(data_pagamento or "").strip()[:10]
    try:
        pago = _date.fromisoformat(texto)
    except ValueError:
        raise CaixaError("Informe a data em que o cliente pagou (dd/mm/aaaa).") from None
    dia = _date.fromisoformat(str(hoje)[:10])
    if pago > dia:
        raise CaixaError("A data do pagamento não pode ser futura.")
    if pago == dia:
        raise CaixaError("O pagamento foi hoje: quite sem marcar «pagamento feito em data anterior».")
    if str(forma or "").strip().upper() not in FORMAS_DE_PAGAMENTO_ANTERIOR:
        raise CaixaError("Pagamento de dia anterior só por PIX, TED, depósito ou cartão. Dinheiro que "
                         "entrou na gaveta noutro dia se acerta na conferência daquele dia.")
    comprovante = " ".join(str(comprovante or "").split())
    justificativa = " ".join(str(justificativa or "").split())
    if not comprovante:
        raise CaixaError("Informe a identificação do comprovante (o E2E do PIX, o número da TED ou "
                         "do depósito, a autorização do cartão).")
    if len(justificativa) < 10:
        raise CaixaError("Escreva a justificativa do pagamento em data anterior.")
    aprovado = " ".join(str(aprovado_por or "").split()) or None
    if pago.year < dia.year and not aprovado:
        raise CaixaError("Pagamento de ano anterior só com a aprovação de outra pessoa (oficial ou "
                         "gerente), com a senha dela.")
    return {"data_pagamento": pago.isoformat(), "comprovante_pagamento": comprovante,
            "justificativa_pagamento": justificativa, "pagamento_aprovado_por": aprovado}


def cobrar_item_do_protocolo(con, item_id: int, *,
                             caixa_id: int, agora: str, hoje: str, hora: str,
                             pagador: Any = None, pagador_documento: Any = None,
                             forma_pagamento: Any = None,
                             usuario_id: Any = None,
                             usuario: str | None = None,
                             pagamento_anterior: dict | None = None) -> dict:
    """Quita o item do protocolo E lanca no caixa. ESCREVE.

    UM LANCAMENTO POR ITEM, e nao um pelo protocolo inteiro: e o item que tem
    o valor da tabela, os fundos separados e o selo. Somar tudo num lancamento
    so faria a conferencia de fundos deixar de fechar.

    RECUSA COBRAR DUAS VEZES, e a trava mora no banco: `UNIQUE(origem,
    origem_chave)` em `cx_lancamentos`. Aqui a mensagem so diz o que houve, em
    vez de deixar estourar.

    `pagamento_anterior`: o que `conferir_pagamento_anterior` devolveu, quando o cliente pagou em dia
    anterior. O lançamento continua com a data de hoje; a do pagamento vai ao lado (03/11/2026).
    """
    anterior = pagamento_anterior or {}
    # O «A RECEBER PELA CRA» NÃO QUITA ITEM DE PROTOCOLO (T041): ele só nasce
    # na desistência da CRA, pela ficha do título.
    if str(forma_pagamento or "").strip().upper() in FORMAS_SO_DO_SISTEMA:
        raise CaixaError(FRASE_DA_FORMA_SO_DO_SISTEMA)
    bd = banco(con)
    # Le e grava a mesma linha (a marca `lancamento_id`): FOR UPDATE, para
    # duas cobrancas do mesmo item nao passarem juntas pela conferencia.
    bd._escrita()
    item = bd.um(
        "SELECT * FROM cx_protocolo_atos WHERE id=%s FOR UPDATE", (int(item_id),))
    if not item:
        raise CaixaError(f"Item {item_id} não está em protocolo nenhum.")
    if item["lancamento_id"]:
        raise CaixaError(
            f"Este item já entrou no caixa (lançamento "
            f"{item['lancamento_id']}). Cobrar duas vezes o mesmo serviço é o "
            f"que o cliente descobre no extrato.")
    # QUITADO SEM LANÇAMENTO TAMBÉM JÁ ESTÁ PAGO (LD06). O depósito prévio
    # quita o item sem lançamento próprio — pelo selo ou pelo «usar» da tela
    # do caixa —, e a marca `lancamento_id` sozinha deixava a tela velha (ou
    # outra aba) cobrar em dinheiro o item que o depósito já pagou.
    if int(item["quitado"] or 0):
        raise CaixaError(
            f"Este item já está quitado ({item['quitado_por'] or 'sem lançamento'}"
            f"). Cobrar de novo faria o cliente pagar duas vezes o mesmo serviço.")
    # O ITEM COM PARTE PAGA PELO DEPÓSITO (F005) NÃO SE COBRA INTEIRO: o
    # lançamento leva o valor do item todo, e a parte já paga sairia duas
    # vezes do bolso do cliente. O resto entra como depósito do protocolo.
    import caixa_depositos as DEP
    ja_pago = DEP.pago_do_item(bd, int(item_id))
    if ja_pago > 0:
        raise CaixaError(
            f"Este item já tem R$ {reais(ja_pago)} pagos pelo depósito prévio. "
            f"Receba o que falta (R$ {reais(max(0, centavos(item['valor_total']) - ja_pago))})"
            f" como depósito prévio do protocolo ou numa cobrança: o item quita quando "
            f"a soma fechar.")
    # A BAIXA «DEPÓSITO PRÉVIO» COM O DEPÓSITO AINDA CHEIO (T068, 11/12/2026).
    # Quitar o item à mão com essa forma lança a receita, mas não tira nada do
    # depósito: o saldo fica inteiro, sem uso em `cx_deposito_usos`, e o mesmo
    # dinheiro ainda pode ser usado em outro item ou devolvido ao cliente. Com
    # depósito do protocolo com saldo, o caminho é o «Usar» do depósito, que
    # quita os itens e debita o saldo juntos — o espírito da G020
    # (`cobranca.baixa_manual_da_cobranca`). Sem depósito com saldo, a forma
    # segue como antes.
    if str(forma_pagamento or "").strip().upper() == "DEPOSITO_PREVIO":
        com_saldo = DEP.do_protocolo(bd, item["protocolo_id"])
        if com_saldo:
            d = com_saldo[0]
            raise CaixaError(
                f"O protocolo tem o depósito prévio {d['numero'] or d['id']} com saldo de "
                f"R$ {reais(centavos(d['saldo']))}. Quite os itens pelo «Usar» do depósito "
                f"(Caixa → Depósito prévio): a baixa com a forma «Depósito prévio» "
                f"lançaria a receita e deixaria o saldo do depósito cheio, e o mesmo "
                f"dinheiro poderia sair de novo.")
    # A BAIXA À MÃO DO QUE A COBRANÇA PAGA (G020, tarefa 846, 03/12/2026, e o
    # ajuste do titular do mesmo dia). Em novembro/2026 três protocolos com
    # boleto da Parcela tiveram os itens quitados à mão como «Boleto», e o
    # mesmo boleto entrou de novo como depósito: R$ 13,4 mil de receita
    # contados duas vezes. A baixa continua possível — o ato não espera a
    # compensação —, mas fica LIGADA à cobrança, «informada, aguardando
    # compensação», e a cobrança a reconhece quando o banco confirmar.
    import cobranca as CB
    try:
        da_cobranca = CB.baixa_manual_da_cobranca(bd, item["protocolo_id"], forma_pagamento)
    except CB.CobrancaError as erro:
        raise CaixaError(str(erro)) from erro
    if not caixa_id:
        raise CaixaError(
            "Você não tem caixa aberto, e sem caixa o lançamento não aparece "
            "na conferência do dia. Abra o caixa em Administrativo → Caixa.")

    chave = f"cx_protocolo_atos:{int(item_id)}"
    # O ESTORNO DEVOLVE O ITEM AO ABERTO, E A CHAVE FICAVA PRESA — problema
    # #137, 22/10/2026. O estorno (caixa_web, F13) zera `quitado` e
    # `lancamento_id` do item, mas o lançamento estornado continua no livro com
    # esta mesma chave, e `ux_cx_lanc_origem` não distingue estornado: quitar de
    # novo estourava IntegrityError, e o balcão levou HTTP 500 quatro vezes no
    # protocolo 2026.10.62. O índice fica como está — ele é a trava da
    # importação —; a quitação nova leva a chave com o número da vez
    # (`…:32704#2`). Lançamento VIVO com a chave e item aberto não é estorno: é
    # o elo quebrado por outro caminho, e cobrar de novo cobraria duas vezes.
    anteriores = bd.ler(
        """SELECT origem_chave, COALESCE(estornado, 0) AS estornado
             FROM cx_lancamentos
            WHERE origem='PROTOCOLO' AND (origem_chave=%s OR origem_chave LIKE %s)""",
        (chave, chave + "#%"))
    vivo = [a for a in anteriores if not int(a["estornado"] or 0)]
    if vivo:
        raise CaixaError(
            f"Este item já entrou no caixa por um lançamento que não foi "
            f"estornado ({vivo[0]['origem_chave']}), mas aparece em aberto. "
            f"Cobrar de novo faria o cliente pagar duas vezes; peça ao oficial "
            f"para conferir o lançamento antes de quitar.")
    if anteriores:
        chave = f"{chave}#{len(anteriores) + 1}"
    protocolo = bd.um("SELECT * FROM cx_protocolos WHERE id=%s",
                      (item["protocolo_id"],))
    descricao = (item["descricao"] or item["codigo_ato"] or "Serviço")
    # Numero de ordem + hash: a tela promete numeracao continua no ano, e a
    # quitacao pelo protocolo tambem precisa cumprir (F07 Beatriz 05/10/2026).
    ano = int(str(hoje)[:4]) if hoje else int(__import__('datetime').date.today().year)
    bd.travar("cx_lancamentos.numero")
    ultimo = bd.valor(
        "SELECT MAX(numero) AS n FROM cx_lancamentos WHERE ano=%s", (ano,))
    numero_ordem = int(ultimo or 0) + 1
    hash_ant = bd.valor(
        """SELECT hash_lancamento FROM cx_lancamentos
           WHERE ano=%s AND hash_lancamento IS NOT NULL
           ORDER BY id DESC LIMIT 1""", (ano,))
    h = hash_lancamento(
        int(caixa_id), hoje, 'RECEBIMENTO',
        str(item['valor_total'] or ''), str(descricao or ''), hash_ant)
    novo = bd.escrever(
        """INSERT INTO cx_lancamentos(caixa_id, protocolo_id, data, hora,
               natureza, sentido, forma_pagamento, descricao, pagador,
               pagador_documento, valor, emolumentos, ferc, fadep, femp,
               ferrfis, selo, origem, origem_chave, criado_em, criado_por,
               numero, ano, hash_lancamento, data_pagamento, comprovante_pagamento,
               justificativa_pagamento, pagamento_aprovado_por)
           VALUES (%s,%s,%s,%s, 'RECEBIMENTO','ENTRADA',
                   %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
                   'PROTOCOLO', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING id""",
        (int(caixa_id), item["protocolo_id"], hoje, hora,
         (str(forma_pagamento or "").strip() or None),
         f"{descricao} (protocolo {protocolo['numero'] if protocolo else ''})",
         (str(pagador or "").strip()
          or (protocolo["interessado"] if protocolo else None)),
         (str(pagador_documento or "").strip()
          or (protocolo["interessado_documento"] if protocolo else None)),
         item["valor_total"], item["emolumentos"], item["ferc"],
         item["fadep"], item["femp"], item["ferrfis"],
         (str(item["selo"] or "").strip() or None), chave, agora, usuario_id,
         numero_ordem, ano, h, anterior.get("data_pagamento"), anterior.get("comprovante_pagamento"),
         anterior.get("justificativa_pagamento"), anterior.get("pagamento_aprovado_por")))
    lancamento_id = int(novo[0]["id"])
    bd.escrever(
        """UPDATE cx_protocolo_atos SET quitado=1, quitado_em=%s, quitado_por=%s,
               lancamento_id=%s WHERE id=%s""",
        (agora, usuario, lancamento_id, int(item_id)))
    for cobranca in da_cobranca:
        CB.ligar_baixa_informada(bd, int(cobranca["id"]), lancamento_id=lancamento_id,
                                 item=item, por=usuario or "", agora=agora)
    return {"lancamento_id": lancamento_id, "item_id": int(item_id),
            "valor": item["valor_total"], "data_pagamento": anterior.get("data_pagamento") or hoje,
            "registrado_em": hoje,
            # A cobrança a que a baixa ficou ligada, aguardando compensação.
            "cobranca": ", ".join(str(c.get("seu_numero") or c["id"])
                                  for c in da_cobranca) or None}


def itens_do_protocolo(con, protocolo_id: int) -> list[dict]:
    """Os servicos daquele protocolo, com o que ja entrou no caixa. So LE."""
    return banco(con).ler(
        """SELECT a.*, l.id AS lancamento, l.data AS data_lancamento,
                  l.data_pagamento AS data_pagamento
             FROM cx_protocolo_atos a
             LEFT JOIN cx_lancamentos l ON l.id = a.lancamento_id
            WHERE a.protocolo_id=%s ORDER BY a.id""", (int(protocolo_id),))


def resumo_caixa(lancamentos: list[dict], saldo_inicial: Any = 0) -> dict:
    """Soma o caixa: entradas, saidas, saldo e quebra por forma de pagamento.

    Lancamento estornado nao entra na conta — nem ele, nem o estorno. Os dois
    continuam visiveis na tela; o que sai e o efeito, nao o registro.

    O QUE NAO E DINHEIRO (T041) — o «a receber pela CRA» — fica em `a_receber`
    e em `por_forma`, e fora das entradas, do saldo e da especie.
    """
    entradas = saidas = a_receber = 0
    por_forma: dict[str, int] = {}
    for l in lancamentos:
        # Fora da conta: o estornado, o proprio estorno e o excluido. Os tres
        # continuam na tela, marcados — o que sai e o efeito, nao o registro.
        if l.get("estornado") or l.get("sentido") == "ESTORNO" or l.get("excluido"):
            continue
        v = centavos(l.get("valor"))
        if l.get("sentido") == "SAIDA":
            saidas += v
        elif (l.get("forma_pagamento") or "") in FORMAS_QUE_NAO_SAO_DINHEIRO:
            a_receber += v
            por_forma[l["forma_pagamento"]] = por_forma.get(l["forma_pagamento"], 0) + v
        else:
            entradas += v
            forma = l.get("forma_pagamento") or "OUTROS"
            por_forma[forma] = por_forma.get(forma, 0) + v
    inicial = centavos(saldo_inicial)
    return {
        "saldo_inicial": inicial,
        "entradas": entradas,
        "saidas": saidas,
        "saldo": inicial + entradas - saidas,
        # Só o dinheiro vivo fica na gaveta: PIX e cartão não se conferem
        # contando cédula.
        "em_especie": inicial + por_forma.get("DINHEIRO", 0) - saidas,
        "por_forma": por_forma,
        "a_receber": a_receber,
    }


def __getattr__(nome: str):
    """`AVISO_ORCAMENTO`, lido da base dos padroes (LF06F). So le.

    Quem ainda importa o nome antigo recebe o MESMO texto que o orcamento
    imprime. Nome que nao e este continua sendo `AttributeError`.
    """
    if nome == "AVISO_ORCAMENTO":
        import modelos_da_casa as _MODELOS
        return _MODELOS.padrao_de(PECA_DO_AVISO_ORCAMENTO)
    raise AttributeError(f"module {__name__!r} has no attribute {nome!r}")
