"""AS DESPESAS DA SERVENTIA — do cadastro ao Livro Diário, passando pelo banco.

POR QUE EXISTE (24/10/2026)
    Pedido do oficial: «cadastro de despesas do cartório e, depois de
    autorizadas dentro do sistema, o pagamento sair automático; com isso o
    sistema já geraria o relatório das despesas, poderia cadastrar no SIAFERJ
    e gerar o livro caixa». O Livro Diário Auxiliar (`livro_diario`) já
    existia, mas a despesa só entrava nele à mão, depois de paga. Faltava o
    caminho de antes: cadastrar, autorizar, pagar e conferir no extrato.

O CICLO, E QUEM FAZ CADA PASSO
    AGUARDANDO_AUTORIZACAO → AUTORIZADA → ENVIADA → PAGA → CONCILIADA
        cadastrar         autorizar     pagar     banco    extrato
    Fora do caminho: FALHOU (o banco recusou; o ADMIN devolve à autorização
    ou cancela), CANCELADA, e PAGA_FORA (paga em dinheiro ou noutra conta,
    registrada à mão pelo ADMIN).

    - CADASTRAR nunca autoriza nem paga — com uma exceção decidida pelo
      oficial (abaixo).
    - AUTORIZAR é do ADMIN, e de mais ninguém (decisão de 24/10/2026: «só
      você»). Quem cadastrou não autoriza pelo fato de ter cadastrado.
    - PAGAR é de `despesas_inter` e roda no despachante da automação.
    - O LIVRO DIÁRIO só recebe a despesa quando o débito aparece no EXTRATO
      (art. 190, II: «no dia do efetivo pagamento»). Pagamento pedido não é
      pagamento feito: um boleto pode ficar agendado, aguardando aprovação no
      banco, ou voltar com erro.

A REGRA DAS GUIAS (decisão do oficial, 24/10/2026)
    Somente FERJ e FERC que o robô baixa do Portal do Selo podem nascer
    AUTORIZADAS sem ele, quando as três condições
    se cumprem juntas: a origem é o robô do Portal do Selo, o valor da guia é
    igual ao que o sistema calculou dos selos (`valor_esperado_centavos`), e
    fica dentro do teto das guias. Falhou uma, a guia espera o oficial. O
    robô nunca chama `autorizar`: quem aplica a regra é este módulo.
    FADEP, FEMP e FERRFIS só são cadastrados; o pagamento é no Banco do Brasil.

GUIA DE FUNDO NÃO É DESPESA (decisão do oficial, 24/10/2026)
    O fundo não é receita da serventia (art. 191 do CN-MA; `livro_diario`
    deixa os fundos fora da receita bruta). Pagar a guia é REPASSE: entra no
    relatório e na contabilidade, é conciliado no extrato como qualquer
    pagamento, e NÃO vira linha de despesa no Livro Diário. A natureza sai
    da categoria, e não de quem cadastra.

AS TRAVAS DO DINHEIRO
    A API do Inter paga sem perguntar ao banco (conforme a configuração da
    conta), e por isso as travas moram aqui:
    - o pagamento automático nasce DESLIGADO e no ambiente de TESTE;
    - teto por pagamento e teto por dia, que nascem baixos e o oficial ajusta;
      despesa acima do teto só sai se o ADMIN marcou, ao autorizar, que
      autoriza acima do teto;
    - o código de pagamento é LIDO e conferido: o boleto traz valor e
      vencimento dentro da linha digitável, e o Pix copia e cola traz o valor
      e um CRC — valor que não bate é recusa, e não aviso;
    - a despesa autorizada não muda: mudar valor, código ou favorecido
      devolve à autorização.

PostgreSQL nativo, pelo `bd_nativo`. Dinheiro em centavos, `bigint`. Data e
hora se calculam no Python (regra da casa).
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Mapping

import cpf_cnpj
from bd_nativo import banco
from caixa_schema import reais

AGUARDANDO = "AGUARDANDO_AUTORIZACAO"
AUTORIZADA = "AUTORIZADA"
ENVIADA = "ENVIADA"
PAGA = "PAGA"
CONCILIADA = "CONCILIADA"
FALHOU = "FALHOU"
CANCELADA = "CANCELADA"
PAGA_FORA = "PAGA_FORA"

SITUACOES = {
    AGUARDANDO: "Aguardando a autorização do oficial",
    AUTORIZADA: "Autorizada — o pagamento sai na próxima rodada",
    ENVIADA: "Enviada ao banco",
    PAGA: "Paga pelo banco — falta conferir no extrato",
    CONCILIADA: "Paga e conferida no extrato",
    FALHOU: "O banco não pagou — veja o motivo",
    CANCELADA: "Cancelada",
    PAGA_FORA: "Paga fora do banco (registrada à mão)",
}

DESPESA, REPASSE = "DESPESA", "REPASSE_DE_FUNDO"
NATUREZAS = {DESPESA: "Despesa da serventia (vai ao Livro Diário)",
             REPASSE: "Repasse de fundo (fora do Livro Diário)"}

# AS CATEGORIAS, e a natureza de cada uma. As de despesa seguem o art. 8º do
# Provimento CNJ 45/2015 (despesas do serviço delegado); as de repasse são os
# fundos do selo (`atribuicoes.FUNDOS`).
CATEGORIAS: dict[str, tuple[str, str]] = {
    "LOCACAO": ("Locação do imóvel", DESPESA),
    "CONCESSIONARIAS": ("Energia, água, telefone e internet", DESPESA),
    "PESSOAL": ("Salários dos prepostos", DESPESA),
    "ENCARGOS": ("Encargos trabalhistas e previdenciários dos prepostos", DESPESA),
    "PLANO_SAUDE": ("Plano de saúde coletivo", DESPESA),
    "MATERIAIS": ("Material de expediente e consumo", DESPESA),
    "INFORMATICA": ("Informática, sistemas e certificados", DESPESA),
    "MOVEIS_EQUIPAMENTOS": ("Móveis e equipamentos", DESPESA),
    "OBRAS": ("Obras e manutenção do imóvel", DESPESA),
    "LIMPEZA_SEGURANCA": ("Limpeza e segurança", DESPESA),
    "ARQUIVO_SEGURANCA": ("Arquivo de segurança e digitalização", DESPESA),
    "CURSOS": ("Cursos e treinamento", DESPESA),
    "ASSESSORIA": ("Assessoria jurídica, contábil e de engenharia", DESPESA),
    "ISS": ("ISS sobre os emolumentos", DESPESA),
    "TARIFAS": ("Tarifas bancárias", DESPESA),
    "OUTRAS": ("Outras despesas do serviço", DESPESA),
    "FUNDO_FERJ": ("Guia do FERJ", REPASSE),
    "FUNDO_FERC": ("Guia do FERC", REPASSE),
    "FUNDO_FADEP": ("Guia do FADEP", REPASSE),
    "FUNDO_FEMP": ("Guia do FEMP", REPASSE),
    "FUNDO_FERRFIS": ("Guia do FERRFIS", REPASSE),
    # AS COTAS DO FIC (24/11/2026, `despesas_fic`): a cota de participação sai dos
    # emolumentos do oficial (CNN, art. 218, § 2º) — não é cobrada do usuário,
    # como o FERJ e o FERC —, e por isso é despesa da serventia, e não repasse.
    "FIC_SREI": ("Cota do FIC/SREI (ONR)", DESPESA),
    "FIC_RCPN": ("Cota do FIC-RCPN (ON-RCPN)", DESPESA),
    "FIC_RTDPJ": ("Cota do FIC-RTDPJ (ON-RTDPJ)", DESPESA),
    # O DARF DO TITULAR (31/10/2026): imposto pessoal dele, e por isso fora do Livro
    # Diário da serventia. É por esta categoria que `despesas_previsao` sabe que saiu.
    "CARNE_LEAO": ("DARF do carnê-leão do titular", REPASSE),
    # O REPASSE AO APRESENTANTE DO TÍTULO PAGO (29/10/2026): o boleto que o robô
    # emite no portal da CRA (`protesto_repasse_portal`). É dinheiro de
    # terceiro que passou pela casa — não é despesa da serventia —, e por isso
    # fica fora do Livro Diário e do SIAFERJ, como o repasse de fundo.
    "REPASSE_APRESENTANTE": ("Repasse ao apresentante — título pago no Protesto",
                             REPASSE),
    # O ENVIO À CRC DO SALDO DE REPASSE DA MATERIALIZAÇÃO (F010, 25/11/2026):
    # o que o cliente pagou pela certidão que outro cartório emite, mandado à
    # CRC para completar o saldo com que ela paga o outro cartório. Dinheiro de
    # terceiro que passou pela casa (`rc_materializacao_repasse`): fora do
    # Livro Diário e do SIAFERJ, como o repasse ao apresentante.
    "REPASSE_SERVENTIA_CRC": ("Repasse a outra serventia — CRC (materialização)",
                              REPASSE),
}

BOLETO, ARRECADACAO, PIX_COPIA_E_COLA, PIX_CHAVE, MANUAL = (
    "BOLETO", "ARRECADACAO", "PIX_COPIA_E_COLA", "PIX_CHAVE", "MANUAL")
FORMAS = {
    BOLETO: "Boleto bancário (linha digitável de 47 dígitos)",
    ARRECADACAO: "Conta, guia ou tributo (código de 48 dígitos começando por 8)",
    PIX_COPIA_E_COLA: "Pix copia e cola",
    PIX_CHAVE: "Pix por chave",
    MANUAL: "Pago fora do banco (dinheiro, outra conta)",
}

ORIGEM_PORTAL_SELO = "AUTOMACAO:PORTAL_SELO"
FUNDOS_AUTORIZACAO_AUTOMATICA = frozenset(("FUNDO_FERJ", "FUNDO_FERC"))
FUNDOS_SOMENTE_BANCO_DO_BRASIL = frozenset(("FUNDO_FADEP", "FUNDO_FEMP", "FUNDO_FERRFIS"))

# A CONFIGURAÇÃO, COM O PADRÃO DE QUEM NUNCA MEXEU. Mora em `settings`. O
# pagamento automático nasce DESLIGADO e no SANDBOX, e os tetos nascem baixos
# (decisão do oficial: «eu defino na tela depois»).
PADRAO: dict[str, str] = {
    "despesas_pagamento_ligado": "0",
    "despesas_ambiente": "sandbox",
    "despesas_teto_por_pagamento": "1000,00",
    "despesas_teto_por_dia": "3000,00",
    "despesas_teto_guia": "1000,00",
    "despesas_regra_guias_ligada": "1",
    # O ISS É DO MUNICÍPIO E CADA UM TEM A SUA ALÍQUOTA (oficial, 01/11/2026): 5% é o de
    # fábrica, e outra serventia troca na tela. Não é cobrado do cliente.
    "despesas_aliquota_iss": "5,00",
    # O RECEBEDOR DO PIX DE CADA FUNDO (10/11/2026): FERJ e FERC se pagam pelo Pix do
    # QR code da guia, e não pelo código de barras («demora muito e se der erro não dá
    # tempo de pagar no dia», oficial). O oficial confere UMA vez a chave do fundo (QR
    # estático) ou o domínio do banco que gera o QR dinâmico; vazio, nada sai sozinho.
    "despesas_pix_ferj": "",
    "despesas_pix_ferc": "",
    # O QR dinâmico do Banco do Brasil (guia real do FERRFIS, 11/11/2026) não traz chave:
    # o domínio só prova que a cobrança é do BB. Exige-se também que ele se apresente
    # como o fundo (campo 59) e na cidade do Tribunal (campo 60) — ver
    # `pix_do_fundo_confere`.
    "despesas_pix_cidade": "",
    # O nome com que o QR dinâmico se apresenta (campo 59), por fundo. Nasce com o
    # código do fundo — a guia real do FERRFIS vem «FERRFIS» — e se troca na tela.
    "despesas_pix_nome_ferj": "FERJ",
    "despesas_pix_nome_ferc": "FERC",
    # A MARGEM DAS GUIAS (oficial, 11/11/2026): a guia FERJ/FERC pode vir até 10% acima
    # do que o sistema calculou dos selos — selos emitidos fora do sistema entram na
    # guia e não no cálculo. Só PARA CIMA: guia abaixo do calculado espera o oficial.
    "despesas_margem_guias": "10,00",
}
ROTULOS: dict[str, str] = {
    "despesas_pagamento_ligado": "Pagamento automático ligado",
    "despesas_ambiente": "Ambiente do banco",
    "despesas_teto_por_pagamento": "Teto por pagamento (R$)",
    "despesas_teto_por_dia": "Teto por dia (R$)",
    "despesas_teto_guia": "Teto das guias autorizadas pela regra (R$)",
    "despesas_regra_guias_ligada": "FERJ e FERC do Portal do Selo com valor conferido nascem autorizados",
    "despesas_aliquota_iss": "Alíquota do ISS do município (%), para a estimativa do balanço",
    "despesas_pix_ferj": "Recebedor do Pix do FERJ (chave conferida, ou domínio do QR dinâmico)",
    "despesas_pix_ferc": "Recebedor do Pix do FERC (chave conferida, ou domínio do QR dinâmico)",
    "despesas_pix_cidade": "Cidade que o QR dinâmico das guias informa (a do Tribunal)",
    "despesas_pix_nome_ferj": "Nome com que o QR dinâmico do FERJ se apresenta",
    "despesas_pix_nome_ferc": "Nome com que o QR dinâmico do FERC se apresenta",
    "despesas_margem_guias": "Margem do FERJ/FERC acima do calculado dos selos (%), para selos emitidos fora do sistema",
}
NOMES_DO_PIX_DOS_FUNDOS = {"FUNDO_FERJ": "despesas_pix_nome_ferj", "FUNDO_FERC": "despesas_pix_nome_ferc"}
PIX_DOS_FUNDOS = {"FUNDO_FERJ": "despesas_pix_ferj", "FUNDO_FERC": "despesas_pix_ferc"}
AMBIENTES = {"sandbox": "Teste (sandbox do Inter, sem dinheiro de verdade)",
             "producao": "Produção (dinheiro de verdade)"}

ENTIDADE_DO_ANEXO = "DESPESA"
EXTENSOES = (".pdf", ".png", ".jpg", ".jpeg", ".xml")
MINIMO_DA_DESCRICAO = 10

SCHEMA: tuple[tuple[str, str], ...] = (
    ("dp_despesas", """
        CREATE TABLE IF NOT EXISTS dp_despesas (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            situacao TEXT NOT NULL CHECK (situacao IN (
                'AGUARDANDO_AUTORIZACAO', 'AUTORIZADA', 'ENVIADA', 'PAGA',
                'CONCILIADA', 'FALHOU', 'CANCELADA', 'PAGA_FORA')),
            natureza TEXT NOT NULL CHECK (natureza IN ('DESPESA', 'REPASSE_DE_FUNDO')),
            categoria TEXT NOT NULL,
            descricao TEXT NOT NULL,
            beneficiario_nome TEXT NOT NULL,
            beneficiario_documento TEXT NOT NULL DEFAULT '',
            valor bigint NOT NULL CHECK (valor > 0),
            vencimento TEXT NOT NULL,
            forma TEXT NOT NULL,
            codigo TEXT NOT NULL DEFAULT '',
            codigo_barras TEXT NOT NULL DEFAULT '',
            documento_especie TEXT NOT NULL,
            documento_numero TEXT NOT NULL DEFAULT '',
            origem TEXT NOT NULL,
            chave_origem TEXT,
            valor_esperado bigint,
            divergencia TEXT NOT NULL DEFAULT '',
            cadastrada_em TEXT NOT NULL,
            cadastrada_por TEXT NOT NULL,
            autorizada_em TEXT,
            autorizada_por TEXT,
            autorizada_pela_regra TEXT NOT NULL DEFAULT '',
            acima_do_teto integer NOT NULL DEFAULT 0,
            ambiente TEXT,
            enviada_em TEXT,
            data_pagamento TEXT,
            tentativas integer NOT NULL DEFAULT 0,
            banco_codigo TEXT,
            banco_status TEXT NOT NULL DEFAULT '',
            banco_e2e TEXT,
            mensagem TEXT NOT NULL DEFAULT '',
            paga_em TEXT,
            extrato_id TEXT,
            ld_despesa_id bigint,
            cancelada_em TEXT,
            cancelada_por TEXT,
            motivo_cancelamento TEXT NOT NULL DEFAULT ''
        )"""),
    # A MESMA GUIA NÃO ENTRA DUAS VEZES, e a trava mora no banco: o robô roda
    # toda segunda, e a segunda rodada do mesmo dia acha a primeira.
    ("ux_dp_despesas_origem", """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_dp_despesas_origem
            ON dp_despesas (origem, chave_origem) WHERE chave_origem IS NOT NULL"""),
    ("ix_dp_despesas_situacao",
     "CREATE INDEX IF NOT EXISTS ix_dp_despesas_situacao ON dp_despesas (situacao, id)"),
    ("dp_eventos", """
        CREATE TABLE IF NOT EXISTS dp_eventos (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            despesa_id bigint NOT NULL REFERENCES dp_despesas(id),
            quando TEXT NOT NULL,
            operacao TEXT NOT NULL,
            resultado TEXT NOT NULL,
            mensagem TEXT NOT NULL DEFAULT '',
            usuario TEXT NOT NULL DEFAULT ''
        )"""),
    ("ix_dp_eventos_despesa",
     "CREATE INDEX IF NOT EXISTS ix_dp_eventos_despesa ON dp_eventos (despesa_id, id)"),
)


class DespesaError(ValueError):
    """Impedimento de regra, com a frase pronta para a tela."""


def init_despesas_schema(con) -> None:
    """Cria as tabelas e os índices que faltarem. Idempotente."""
    bd = banco(con)
    for nome, comando in SCHEMA:
        if not bd.tem_tabela(nome):
            bd.escrever(comando)
    for coluna, tipo in (("recebedor_divergente", "TEXT NOT NULL DEFAULT ''"),
                         ("recebedor_previo", "TEXT NOT NULL DEFAULT ''"),
                         ("recebedor_aceito_em", "TEXT"),
                         ("banco_recebedor_nome", "TEXT NOT NULL DEFAULT ''"),
                         ("banco_recebedor_documento", "TEXT NOT NULL DEFAULT ''"),
                         ("banco_recebedor_instituicao", "TEXT NOT NULL DEFAULT ''")):
        if not bd.tem_coluna("dp_despesas", coluna):
            bd.escrever(f"ALTER TABLE dp_despesas ADD COLUMN {coluna} {tipo}")
    import despesas_extrato  # o débito do extrato reconhecido pelo oficial (02/12/2026)
    despesas_extrato.init_schema(con)


# ------------------------------------------------------------- auxiliares

def digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _texto(valor: Any, limite: int = 500) -> str:
    limpo = re.sub(r"[\x00-\x1f\x7f]", " ", str(valor or ""))
    return " ".join(limpo.split())[:limite]


def conferir_contato(email: Any, whatsapp: Any) -> tuple[str, str]:
    """O e-mail e o WhatsApp de quem recebe o comprovante, no formato de envio. Só calcula."""
    import wa_modelos
    email = _texto(email, 150).lower()
    # `nome@dominio.tld` sem expressão regular, como `contato_do_cliente`
    # (CodeQL py/polynomial-redos): um só `@`, nenhum branco, e no domínio um
    # ponto com algo dos dois lados.
    nome, arroba, dominio = email.partition("@")
    if email and not (nome and arroba and "@" not in dominio
                      and not any(c.isspace() for c in email)
                      and "." in dominio[1:-1]):
        raise DespesaError("O e-mail do contato não confere.")
    whatsapp = _texto(whatsapp, 30)
    try:
        return email, wa_modelos.telefone_e164(whatsapp) if whatsapp else ""
    except wa_modelos.TelefoneInvalido as erro:
        raise DespesaError(str(erro)) from erro


def _carimbo(quando: datetime) -> str:
    return quando.replace(tzinfo=None, microsecond=0).isoformat(timespec="seconds")


def _data(valor: Any, rotulo: str) -> str:
    texto = str(valor or "").strip()[:10]
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as erro:
        raise DespesaError(f"{rotulo} não é uma data válida (AAAA-MM-DD).") from erro


def _so_digitos(texto: str) -> bool:
    return bool(texto) and all("0" <= c <= "9" for c in texto)


def _parte_inteira(texto: str) -> str | None:
    """«1.234.567» ou «1234567» → «1234567»; o resto, None. Só calcula."""
    grupos = texto.split(".")
    if len(grupos) == 1:
        return texto if _so_digitos(texto) else None
    if not (_so_digitos(grupos[0]) and len(grupos[0]) <= 3):
        return None
    if not all(_so_digitos(g) and len(g) == 3 for g in grupos[1:]):
        return None
    return "".join(grupos)


def centavos_da_tela(valor: Any) -> int:
    """«1.234,56» → 123456. Recusa o que não é dinheiro em vez de adivinhar.

    Aceita «1.234,56», «1234,56», «1234.56» e «1.234». **SEM EXPRESSÃO
    REGULAR** (27/10/2026): a que havia aqui recuava em polinômio com uma fila
    de zeros (alerta do CodeQL), e o valor vem do formulário."""
    if isinstance(valor, int):
        return valor
    texto = str(valor or "").strip().replace("R$", "").strip()
    if not texto:
        return 0
    inteiro, virgula, frac = texto.partition(",")
    if virgula:
        ok = _so_digitos(frac) and len(frac) <= 2
    else:
        antes, ponto, depois = texto.partition(".")
        if (ponto and "." not in depois and _so_digitos(antes)
                and _so_digitos(depois) and len(depois) <= 2):
            inteiro, frac = antes, depois          # «1234.56»
        ok = True
    inteiro = _parte_inteira(inteiro) if ok else None
    if inteiro is None:
        raise DespesaError(f"Valor ilegível: «{valor}». Use 1.234,56.")
    return int(inteiro) * 100 + int((frac + "00")[:2])


# ------------------------------------------------- o boleto e a guia de convênio
#
# A LINHA DIGITÁVEL DIZ O VALOR, e às vezes o vencimento: conferir isso antes
# de pagar é o que impede pagar o boleto de outro valor colado por engano. As
# regras são as do padrão FEBRABAN (boleto bancário: 47 dígitos na linha, 44
# no código de barras; arrecadação — contas, guias, tributos: 48 e 44,
# começando por 8). Conferidas contra os códigos de exemplo do sandbox do
# Inter (especificação da API Banking, 24/10/2026), em `tests/test_despesas.py`.

# O FATOR DE VENCIMENTO conta dias desde 07/10/1997 e chegou a 9999 em
# 21/02/2025; a partir de 22/02/2025 recomeçou em 1000. O mesmo fator aponta
# para duas datas, e quem decide é o vencimento informado.
_BASE_FATOR = date(1997, 10, 7)
_BASE_FATOR_NOVA = date(2025, 2, 22) - timedelta(days=1000)


def _mod10(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        p = int(d) * peso
        soma += p // 10 + p % 10
        peso = 1 if peso == 2 else 2
    return (10 - soma % 10) % 10


def _mod11_bancario(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    dv = 11 - soma % 11
    return 1 if dv in (0, 10, 11) else dv


def _mod11_arrecadacao(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    if resto in (0, 1):
        return 0
    if resto == 10:
        return 1
    return 11 - resto


def _dv_arrecadacao(numero: str, ident: str) -> int:
    return _mod10(numero) if ident in "67" else _mod11_arrecadacao(numero)


def _barras_do_bancario(linha: str) -> str:
    """47 dígitos da linha → 44 do código de barras, conferindo os DV dos campos."""
    c1, c2, c3 = linha[0:10], linha[10:21], linha[21:32]
    for campo in (c1, c2, c3):
        if _mod10(campo[:-1]) != int(campo[-1]):
            raise DespesaError("A linha digitável do boleto tem um dígito errado "
                               "(confira a digitação).")
    return linha[0:4] + linha[32] + linha[33:47] + c1[4:9] + c2[0:10] + c3[0:10]


def _barras_da_arrecadacao(linha: str) -> str:
    ident = linha[2]
    blocos = [linha[i:i + 12] for i in range(0, 48, 12)]
    for b in blocos:
        if _dv_arrecadacao(b[:11], ident) != int(b[11]):
            raise DespesaError("O código da conta/guia tem um dígito errado "
                               "(confira a digitação).")
    return "".join(b[:11] for b in blocos)


def ler_codigo_de_barras(texto: Any) -> dict:
    """O que a linha digitável (ou o código de barras) diz. Só calcula.

    Devolve `tipo` (BOLETO ou ARRECADACAO), `barras` (44 dígitos),
    `valor_centavos` (None quando o código não traz valor) e `vencimentos`
    (as datas que o fator pode querer dizer; vazio quando não há fator).
    """
    d = digitos(texto)
    if len(d) == 48 and d[0] == "8":
        barras = _barras_da_arrecadacao(d)
    elif len(d) == 47:
        barras = _barras_do_bancario(d)
    elif len(d) == 44:
        barras = d
    else:
        raise DespesaError("O código de pagamento tem de ter 47 dígitos (boleto), 48 "
                           "(conta, guia ou tributo) ou 44 (código de barras lido).")
    if barras[0] == "8":
        ident = barras[2]
        if ident not in "6789":
            raise DespesaError("Código de arrecadação com identificador de valor desconhecido.")
        if _dv_arrecadacao(barras[:3] + barras[4:], ident) != int(barras[3]):
            raise DespesaError("O código da conta/guia não confere (dígito verificador geral).")
        valor = int(barras[4:15]) if ident in "68" else None
        return {"tipo": ARRECADACAO, "barras": barras, "valor_centavos": valor or None,
                "vencimentos": []}
    if _mod11_bancario(barras[:4] + barras[5:]) != int(barras[4]):
        raise DespesaError("O código do boleto não confere (dígito verificador geral).")
    fator, valor = int(barras[5:9]), int(barras[9:19])
    vencimentos = []
    if fator >= 1000:
        vencimentos = sorted({_BASE_FATOR + timedelta(days=fator),
                              _BASE_FATOR_NOVA + timedelta(days=fator)})
    return {"tipo": BOLETO, "barras": barras, "valor_centavos": valor or None,
            "vencimentos": [v.isoformat() for v in vencimentos]}


# ------------------------------------------------------------ o Pix copia e cola

def _crc16(dados: bytes) -> str:
    """CRC16-CCITT (0x1021, início 0xFFFF): o do padrão EMV do Pix (BR Code)."""
    crc = 0xFFFF
    for byte in dados:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return f"{crc:04X}"


def _tlv(texto: str) -> dict[str, str]:
    campos, i = {}, 0
    while i + 4 <= len(texto):
        tag, tam = texto[i:i + 2], texto[i + 2:i + 4]
        if not tam.isdigit():
            raise DespesaError("O Pix copia e cola está corrompido.")
        n = int(tam)
        campos[tag] = texto[i + 4:i + 4 + n]
        i += 4 + n
    if i != len(texto):
        raise DespesaError("O Pix copia e cola está corrompido.")
    return campos


def ler_pix_copia_e_cola(texto: Any) -> dict:
    """Confere o CRC e devolve `valor_centavos` (None se em aberto), nome e cidade."""
    payload = str(texto or "").strip()
    if len(payload) < 30 or not payload.startswith("000201"):
        raise DespesaError("Isto não parece um Pix copia e cola (deve começar por 000201).")
    corpo, crc = payload[:-4], payload[-4:].upper()
    if not corpo.endswith("6304") or _crc16(corpo.encode("utf-8")) != crc:
        raise DespesaError("O Pix copia e cola não confere (CRC): copie de novo, inteiro.")
    campos = _tlv(payload)
    conta = _tlv(campos.get("26", "")) if campos.get("26") else {}
    if conta.get("00", "").lower() != "br.gov.bcb.pix":
        raise DespesaError("O copia e cola não é de um Pix.")
    valor = None
    if campos.get("54"):
        try:
            valor = round(float(campos["54"]) * 100)
        except ValueError as erro:
            raise DespesaError("O valor dentro do Pix copia e cola está ilegível.") from erro
    return {"valor_centavos": valor, "nome": campos.get("59", ""),
            "cidade": campos.get("60", ""), "chave": conta.get("01", ""),
            "dinamico": bool(conta.get("25")), "url": conta.get("25", "")}


_ROTULO_DO_DOMINIO = re.compile(r"[a-z0-9-]{1,63}")


def _eh_dominio(texto: str) -> bool:
    """`banco.exemplo.com.br`: rótulo a rótulo, sem expressão aninhada (CodeQL
    py/polynomial-redos, 10/11/2026 — a versão de uma expressão só retrocedia)."""
    partes = texto.split(".")
    return (len(texto) <= 253 and len(partes) >= 2 and partes[-1].isalpha() and len(partes[-1]) >= 2
            and all(_ROTULO_DO_DOMINIO.fullmatch(p) and p[0] != "-" and p[-1] != "-" for p in partes))


def _dominio_do_qr(url: Any) -> str:
    """O domínio do endereço de um QR dinâmico (campo 26/25), sem esquema nem porta."""
    texto = str(url or "").strip().lower()
    for prefixo in ("https://", "http://"):
        texto = texto.removeprefix(prefixo)
    return re.split(r"[/:?#]", texto, maxsplit=1)[0]


def valor_confere_com_o_calculado(valor: int, esperado: int | None, cfg: Mapping[str, str]) -> bool:
    """A guia FERJ/FERC confere com o calculado dos selos? Só calcula.

    Igual, ou ACIMA até a margem da Configuração (selos emitidos fora do sistema
    entram na guia e não no cálculo). Abaixo do calculado, ou sem cálculo, não.
    Conta em inteiros: centésimos de ponto percentual, sem arredondamento.
    """
    if esperado is None or int(esperado) <= 0:
        return False
    valor, esperado = int(valor), int(esperado)
    margem = centavos_da_tela(cfg.get("despesas_margem_guias") or "0")   # 10,00% → 1000
    return esperado <= valor and (valor - esperado) * 10000 <= esperado * margem


def recebedor_pix_configurado(valor: Any) -> str:
    """O recebedor do Pix de um fundo, como o oficial o escreve na tela. Só calcula.

    Vazio é «não conferido». Domínio (`qrcodepix.exemplo.com.br`) vale para QR
    dinâmico; o resto é chave Pix, gravada na forma que o banco usa.
    """
    texto = _texto(valor, 100)
    if not texto:
        return ""
    if "@" not in texto and _eh_dominio(texto.lower()):
        return texto.lower()
    try:
        return normalizar_chave_pix(texto)
    except DespesaError as erro:
        raise DespesaError(f"Recebedor do Pix do fundo: {erro}") from erro


def pix_do_fundo_confere(cfg: Mapping[str, str], categoria: str, payload: Any) -> str:
    """Por que o Pix da guia NÃO pode sair sozinho; vazio quando confere. Só calcula.

    O nome dentro do Pix quem escreve é o emissor do QR — não prova nada. O que
    prova é o que o oficial conferiu uma vez: a chave do fundo (QR estático) ou
    o domínio do banco que gera a cobrança (QR dinâmico, em que a chave fica no
    banco). O valor, quando o QR o traz, já foi conferido com o da guia.
    """
    chave = PIX_DOS_FUNDOS.get(categoria)
    if not chave:
        return "Só FERJ e FERC se pagam pelo Pix da guia."
    configurado = str(cfg.get(chave) or "")
    if not configurado:
        return (f"Falta conferir o recebedor do Pix do {categoria.removeprefix('FUNDO_')} "
                f"(Despesas → Configuração).")
    try:
        lido = ler_pix_copia_e_cola(payload)
    except DespesaError as erro:
        return str(erro)
    if lido["chave"]:
        try:
            if normalizar_chave_pix(lido["chave"]) == configurado:
                return ""
        except DespesaError:
            pass
        return "A chave do Pix da guia não é a conferida para o fundo."
    if lido["url"]:
        if _dominio_do_qr(lido["url"]) != configurado:
            return "O QR dinâmico da guia é de outro domínio que não o conferido para o fundo."
        # O domínio é do BANCO, e qualquer cliente dele gera QR ali (11/11/2026). O QR
        # do fundo se apresenta como o fundo e na cidade do Tribunal: o de outra conta
        # do mesmo banco, colado numa guia, não. Não é a prova final (o recebedor só
        # vem assinado pelo banco na hora de pagar, e a casa o confere depois), mas
        # barra o QR trocado.
        fundo = categoria.removeprefix("FUNDO_")
        nome = nome_do_recebedor(cfg.get(NOMES_DO_PIX_DOS_FUNDOS[categoria]))
        if not nome:
            return f"Falta conferir o nome do QR dinâmico do {fundo} (Despesas → Configuração)."
        if nome_do_recebedor(lido["nome"]) != nome:
            return f"O QR dinâmico da guia não se apresenta com o nome conferido do {fundo}."
        cidade = nome_do_recebedor(cfg.get("despesas_pix_cidade"))
        if not cidade:
            return "Falta conferir a cidade do QR dinâmico das guias (Despesas → Configuração)."
        if nome_do_recebedor(lido["cidade"]) != cidade:
            return "O QR dinâmico da guia é de outra cidade que não a conferida."
        return ""
    return "O Pix da guia não traz chave nem endereço de cobrança."


# ----------------------------------------------------------- a configuração

def configuracao(con) -> dict[str, str]:
    """O que está gravado, sobre o padrão. Só LÊ."""
    gravado = {r["key"]: r["value"] for r in banco(con).ler(
        "SELECT key, value FROM settings WHERE key = ANY(%s) ORDER BY key", (list(PADRAO),))}
    return {k: (gravado.get(k) if gravado.get(k) is not None else v) for k, v in PADRAO.items()}


def tetos(cfg: Mapping[str, str]) -> dict[str, int]:
    return {"pagamento": centavos_da_tela(cfg.get("despesas_teto_por_pagamento") or "0"),
            "dia": centavos_da_tela(cfg.get("despesas_teto_por_dia") or "0"),
            "guia": centavos_da_tela(cfg.get("despesas_teto_guia") or "0")}


def gravar_configuracao(con, valores: Mapping[str, Any]) -> dict[str, tuple[str, str]]:
    """Grava a configuração (só ADMIN, na rota). ESCREVE. Devolve o que mudou."""
    novo = {k: _texto(valores.get(k, PADRAO[k]), 40) for k in PADRAO}
    for chave in PIX_DOS_FUNDOS.values():
        novo[chave] = recebedor_pix_configurado(valores.get(chave, PADRAO[chave]))
    for chave in ("despesas_pagamento_ligado", "despesas_regra_guias_ligada"):
        novo[chave] = "1" if str(valores.get(chave) or "") in ("1", "on") else "0"
    if novo["despesas_ambiente"] not in AMBIENTES:
        raise DespesaError("Ambiente desconhecido.")
    for chave in ("despesas_teto_por_pagamento", "despesas_teto_por_dia", "despesas_teto_guia"):
        if centavos_da_tela(novo[chave]) <= 0:
            raise DespesaError(f"{ROTULOS[chave]}: informe um valor maior que zero.")
        novo[chave] = reais(centavos_da_tela(novo[chave]))
    if not 0 < centavos_da_tela(novo["despesas_aliquota_iss"]) <= 10000:
        raise DespesaError(f"{ROTULOS['despesas_aliquota_iss']}: informe um percentual entre 0 e 100.")
    novo["despesas_aliquota_iss"] = reais(centavos_da_tela(novo["despesas_aliquota_iss"]))
    if not 0 <= centavos_da_tela(novo["despesas_margem_guias"]) <= 5000:
        raise DespesaError(f"{ROTULOS['despesas_margem_guias']}: informe um percentual entre 0 e 50.")
    novo["despesas_margem_guias"] = reais(centavos_da_tela(novo["despesas_margem_guias"]))
    bd = banco(con)
    antes = configuracao(bd)
    for chave, valor in novo.items():
        bd.escrever("INSERT INTO settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (chave, valor))
    return {k: (antes[k], v) for k, v in novo.items() if antes[k] != v}


# ----------------------------------------------------------------- o rastro

def _evento(bd, despesa_id: int, operacao: str, resultado: str, mensagem: str,
            usuario: str, quando: str) -> None:
    bd.escrever(
        """INSERT INTO dp_eventos (despesa_id, quando, operacao, resultado, mensagem, usuario)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (int(despesa_id), quando, operacao, resultado, _texto(mensagem, 1000), usuario or ""))


def despesa(con, despesa_id: int) -> dict | None:
    return banco(con).um("SELECT * FROM dp_despesas WHERE id = %s", (int(despesa_id),))


def eventos(con, despesa_id: int) -> list[dict]:
    return banco(con).ler("SELECT * FROM dp_eventos WHERE despesa_id = %s ORDER BY id",
                          (int(despesa_id),))


# ---------------------------------------------------------------- cadastrar

def normalizar_chave_pix(chave: Any) -> str:
    """A chave Pix na forma que o banco aceita. Só calcula. Recusa a que não se decide.

    O Inter pede o celular como +55DD9XXXXXXXX e o CPF/CNPJ só com dígitos
    (`DestinatarioChave`, API Banking), e a casa escreve «(99)98527-4255» e
    «000.000.001-91». Sem isto o banco recusaria o Pix no dia de pagar.

    ONZE DÍGITOS SOLTOS PODEM SER AS DUAS COISAS, e chave errada é dinheiro na
    conta de outra pessoa: CPF válido que também tem cara de celular é RECUSA,
    com a frase que manda escrever de um jeito só.
    """
    texto = _texto(chave, 77)
    if not texto:
        raise DespesaError("Informe a chave Pix do favorecido.")
    if "@" in texto:
        return texto.lower()
    if re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", texto):
        return texto.lower()
    so = digitos(texto)
    if texto.startswith("+"):
        if re.fullmatch(r"55\d{2}9\d{8}", so):
            return "+" + so
        raise DespesaError("A chave de celular é +55, o DDD e os nove dígitos.")
    if re.fullmatch(r"\d{3}\.\d{3}\.\d{3}-\d{2}|\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto):
        if cpf_cnpj.documento_valido(so) is not True:
            raise DespesaError("O CPF/CNPJ da chave Pix não confere.")
        return so
    if len(so) == 14 and so == texto and cpf_cnpj.documento_valido(so) is True:
        return so
    if len(so) == 13 and so.startswith("55") and so[4] == "9":
        return "+" + so
    if len(so) == 11 and so[2] == "9":
        if so == texto and cpf_cnpj.documento_valido(so) is True:
            raise DespesaError("Estes 11 dígitos podem ser CPF ou celular. Escreva o CPF com "
                               "pontos e traço, ou o celular com +55.")
        return "+55" + so
    if len(so) == 11 and so == texto and cpf_cnpj.documento_valido(so) is True:
        return so
    raise DespesaError("Não reconheço esta chave Pix: use e-mail, CPF, CNPJ, celular com DDD "
                       "ou a chave aleatória completa.")


def _palavras_do_nome(nome: Any) -> list[str]:
    sem_acento = unicodedata.normalize("NFKD", str(nome or ""))
    limpo = "".join(c for c in sem_acento if not unicodedata.combining(c)).upper()
    return re.sub(r"[^A-Z0-9 ]", " ", limpo).split()


def mesmo_nome(um: Any, outro: Any) -> bool:
    """Parecem a mesma pessoa? Só calcula. Compara o primeiro nome.

    O banco e o cadastro abreviam o resto de jeitos diferentes, e há nome gravado
    sem espaço: por isso o começo de um basta contra o primeiro nome do outro.
    """
    a, b = _palavras_do_nome(um), _palavras_do_nome(outro)
    if not a or not b:
        return False
    return "".join(a).startswith(b[0]) or "".join(b).startswith(a[0])


def documento_confere(esperado: Any, recebido: Any) -> bool | None:
    """O documento do banco é o esperado? None quando não há como dizer. Só calcula.

    O Inter mascara o CPF («***.777.888-**», `DadosConta`): só os dígitos à vista contam.
    """
    esperado = digitos(esperado)
    recebido = re.sub(r"[^\d*]", "", str(recebido or ""))
    if not esperado or not recebido:
        return None
    if len(esperado) != len(recebido):
        return False
    return all(r in ("*", e) for r, e in zip(recebido, esperado))


def recebedor_diverge(d: Mapping[str, Any], nome: Any, documento: Any) -> str:
    """A frase de quando o dinheiro foi para outra pessoa. Vazia se confere. Só calcula.

    Vai ao rastro e à tela, e por isso traz o nome e não o documento.
    """
    bate = documento_confere(d.get("beneficiario_documento"), documento)
    nome = _texto(nome, 150)
    if bate is False or (nome and nome_do_recebedor(nome) != nome_do_recebedor(d.get("beneficiario_nome"))
                         and not nome_contido_no_do_banco(d.get("beneficiario_nome"), nome)):
        return (f"O banco informa que este pagamento foi para {nome or 'outro CPF/CNPJ'}, e o "
                f"favorecido cadastrado é {d.get('beneficiario_nome')}.")
    return ""


# Sozinhas não dizem de quem é o nome.
_PALAVRAS_SEM_NOME = frozenset("A E O DA DE DI DO DU DAS DOS LTDA ME EPP EIRELI MEI SA S CIA".split())


def nome_contido_no_do_banco(cadastrado: Any, do_banco: Any) -> bool:
    """O nome do cadastro está dentro do nome que o banco informa? Só calcula.

    Pedido do oficial (30/12/2026): «Mario» no cadastro e «Mario Exemplo da Silva» no
    banco são a mesma pessoa. Toda palavra do cadastro tem de estar, inteira, no nome do banco; o
    contrário não vale. CPF/CNPJ diferente continua travando, em `recebedor_diverge`.
    """
    palavras = set(_palavras_do_nome(cadastrado)) - _PALAVRAS_SEM_NOME
    return (any(len(p) >= 3 for p in palavras)
            and palavras <= set(_palavras_do_nome(do_banco)))


def nome_do_recebedor(nome: Any) -> str:
    """Só ignora caixa, acentos e pontuação; não presume razão social/apelido."""
    texto = unicodedata.normalize("NFKD", str(nome or "")).casefold()
    return "".join(c for c in texto if c.isalnum() and not unicodedata.combining(c))


def _assinatura_do_destino(d: Mapping[str, Any], ambiente: str, dia: str) -> str:
    campos = ("id", "forma", "codigo", "codigo_barras", "valor", "vencimento",
              "beneficiario_nome", "beneficiario_documento")
    valores = {k: d.get(k) for k in campos}
    valores.update(ambiente=ambiente, data_pagamento=dia)
    return hashlib.sha256(json.dumps(valores, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def conferir_destino_antes_de_autorizar(d: Mapping[str, Any], dados: Mapping[str, Any] | None,
                                      *, por: str, agora: datetime, ambiente: str) -> str:
    """Grava para quem vale esta autorização. Só calcula o JSON; quem grava é `autorizar`.

    Pedido do oficial (13/11/2026): autorizar não pede nome, CPF nem fonte digitados
    de novo. A autorização vale para o favorecido que a despesa já tem, e a
    conferência de quem recebeu é na hora do pagamento, com esses dados
    (`recebedor_diverge`, depois que o banco responde). Quem informa outro nome ou
    outro documento continua precisando da autorização expressa da divergência.
    """
    dados = dict(dados or {})
    nome, documento = _texto(dados.get("nome"), 150), _texto(dados.get("documento"), 30)
    fonte = _texto(dados.get("evidencia"), 500)
    if not (nome or documento or fonte):
        nome = _texto(d.get("beneficiario_nome"), 150)
        documento = _texto(d.get("beneficiario_documento"), 30)
        fonte = "cadastro da despesa"
        dados["ciencia"] = True
    if not por or dados.get("ciencia") is not True or not nome or len(fonte) < 10:
        raise DespesaError("A autorização usa o favorecido já cadastrado na despesa. "
                           "Não há favorecido para autorizar.")
    if documento and (len(digitos(documento)) not in (11, 14)
                      or cpf_cnpj.documento_valido(digitos(documento)) is not True):
        raise DespesaError("O CPF/CNPJ do favorecido não confere.")
    divergencia = recebedor_diverge(d, nome, documento)
    motivo = _texto(dados.get("motivo"), 500)
    if divergencia and (dados.get("autoriza_divergencia") is not True or len(motivo) < 10):
        raise DespesaError("O destinatário conferido diverge do favorecido cadastrado. "
                           "É necessária autorização expressa e justificativa antes do pagamento.")
    dia = max(str(d["vencimento"]), agora.date().isoformat())
    return json.dumps({"nome": nome, "documento": documento, "evidencia": fonte,
                       "divergencia": divergencia, "motivo": motivo, "por": por,
                       "em": _carimbo(agora), "dia": dia,
                       "assinatura": _assinatura_do_destino(d, ambiente, dia)}, ensure_ascii=False)


def destino_autorizado(d: Mapping[str, Any], *, ambiente: str, hoje: str) -> bool:
    """Última trava antes do POST, inclusive no reenvio. Só calcula."""
    try:
        dados = json.loads(d.get("recebedor_previo") or "{}")
        return bool(dados.get("por") and dados["por"] == d.get("autorizada_por") and
                    dados.get("em") == d.get("autorizada_em") and
                    dados.get("assinatura") == _assinatura_do_destino(
                        d, ambiente, max(str(d["vencimento"]), hoje)))
    except (TypeError, ValueError, AttributeError, KeyError):
        return False


def destinatario_conferido(d: Mapping[str, Any]) -> dict:
    """Dados declarados pelo ordenador; não são resposta de consulta à API."""
    try:
        dados = json.loads(d.get("recebedor_previo") or "{}")
        return dados if isinstance(dados, dict) else {}
    except (ValueError, TypeError):
        return {}


def conferir_favorecido_pix(con, *, chave: Any, documento: Any, nome: Any,
                            sem_despesa: int | None = None,
                            sem_recorrente: int | None = None) -> None:
    """Recusa o Pix por chave cujo favorecido não confere com o que a casa sabe. Só LÊ.

    A API do Inter não diz de quem é a chave antes de pagar: o que se confere aqui é
    a casa contra ela mesma. O que já foi conciliado fica de fora: uma linha antiga
    errada não pode impedir para sempre o dono verdadeiro da chave.
    """
    bd = banco(con)
    documento = digitos(documento)
    if not documento:
        raise DespesaError("O Pix por chave exige o CPF/CNPJ do favorecido: é com ele que a "
                           "casa confere para quem vai o dinheiro.")
    if re.fullmatch(r"\d{11}|\d{14}", str(chave or "")) and chave != documento:
        raise DespesaError("A chave Pix é um CPF/CNPJ diferente do documento do favorecido. "
                           "Confira os dois antes de pagar.")
    despesas = bd.ler(
        "SELECT id, beneficiario_nome, beneficiario_documento, codigo AS chave FROM dp_despesas "
        "WHERE forma = %s AND situacao IN (%s, %s, %s, %s, %s) "
        "AND (codigo = %s OR beneficiario_documento = %s)",
        (PIX_CHAVE, AGUARDANDO, AUTORIZADA, ENVIADA, PAGA, FALHOU, chave, documento))
    recorrentes = bd.ler(
        "SELECT id, beneficiario_nome, beneficiario_documento, chave_pix AS chave "
        "FROM dp_recorrentes WHERE forma = %s AND ativa = 1 "
        "AND (chave_pix = %s OR beneficiario_documento = %s)", (PIX_CHAVE, chave, documento))
    outras = [o for o in despesas if o["id"] != sem_despesa]
    outras += [o for o in recorrentes if o["id"] != sem_recorrente]
    for outra in outras:
        dele = digitos(outra["beneficiario_documento"])
        if dele == documento and not mesmo_nome(outra["beneficiario_nome"], nome):
            raise DespesaError("Este CPF/CNPJ já está cadastrado para outro favorecido. Confira "
                               "o documento e o nome antes de gravar.")
        outra_pessoa = dele != documento if dele else not mesmo_nome(outra["beneficiario_nome"], nome)
        if outra["chave"] == chave and outra_pessoa:
            raise DespesaError("Esta chave Pix já está cadastrada para outro favorecido. Confira "
                               "a chave e o nome antes de gravar.")


def conferir_pagamento(forma: str, codigo: Any, valor_centavos: int,
                       vencimento: str) -> dict:
    """O código de pagamento lido e conferido contra o valor e o vencimento. Só calcula."""
    if forma == MANUAL:
        return {"codigo": "", "barras": "", "avisos": []}
    if forma in (BOLETO, ARRECADACAO):
        lido = ler_codigo_de_barras(codigo)
        if lido["tipo"] != forma:
            raise DespesaError(f"O código informado é de {FORMAS[lido['tipo']].lower()}, "
                               f"e não de {FORMAS[forma].lower()}.")
        if lido["valor_centavos"] is not None and lido["valor_centavos"] != valor_centavos:
            raise DespesaError(
                f"O código de pagamento diz R$ {reais(lido['valor_centavos'])} e a despesa "
                f"diz R$ {reais(valor_centavos)}. Confira qual dos dois está certo.")
        if lido["vencimentos"] and vencimento not in lido["vencimentos"]:
            raise DespesaError(
                "O vencimento informado não bate com o que o boleto diz "
                f"({' ou '.join(_br(v) for v in lido['vencimentos'])}).")
        return {"codigo": digitos(codigo), "barras": lido["barras"], "avisos": []}
    if forma == PIX_COPIA_E_COLA:
        lido = ler_pix_copia_e_cola(codigo)
        if lido["valor_centavos"] is not None and lido["valor_centavos"] != valor_centavos:
            raise DespesaError(
                f"O Pix diz R$ {reais(lido['valor_centavos'])} e a despesa diz "
                f"R$ {reais(valor_centavos)}.")
        return {"codigo": str(codigo).strip(), "barras": "", "avisos": [], "pix": lido}
    if forma == PIX_CHAVE:
        return {"codigo": normalizar_chave_pix(codigo), "barras": "", "avisos": []}
    raise DespesaError("Forma de pagamento desconhecida.")


def _br(dia: str) -> str:
    try:
        return date.fromisoformat(dia).strftime("%d/%m/%Y")
    except ValueError:
        return dia


def cadastrar(con, *, agora: datetime, por: str, origem: str, chave_origem: str | None,
              beneficiario_nome: Any, beneficiario_documento: Any, valor_centavos: int,
              vencimento: Any, forma: str, codigo: Any, descricao: Any, categoria: str,
              documento_especie: Any, documento_numero: Any = "",
              valor_esperado_centavos: int | None = None,
              anexo: tuple[str, bytes] | None = None, pasta_anexos: Path | None = None,
              usuario_id: int | None = None, contato_email: Any = "",
              contato_whatsapp: Any = "") -> int:
    """Cadastra a despesa. ESCREVE. Devolve o id. Nunca paga.

    Idempotente por (origem, chave_origem): a mesma guia cadastrada duas
    vezes devolve o id da primeira, sem mexer nela.

    Nasce AGUARDANDO a autorização do oficial — salvo a regra das guias
    (docstring do módulo), que só vale para a origem do robô do Portal do Selo.
    """
    bd = banco(con)
    origem = _texto(origem, 60) or "MANUAL"
    chave_origem = _texto(chave_origem, 120) or None
    if chave_origem:
        ja = bd.um("SELECT id FROM dp_despesas WHERE origem = %s AND chave_origem = %s",
                   (origem, chave_origem))
        if ja:
            return int(ja["id"])
    if categoria not in CATEGORIAS:
        raise DespesaError("Escolha a categoria da despesa.")
    natureza = CATEGORIAS[categoria][1]
    descricao = _texto(descricao)
    if len(descricao) < MINIMO_DA_DESCRICAO:
        raise DespesaError("Descreva a despesa em detalhe (art. 190, II, b do CN-MA): o que "
                           "é e a que se refere.")
    nome = _texto(beneficiario_nome, 150)
    if not nome:
        raise DespesaError("Informe o favorecido (quem recebe o pagamento).")
    documento = digitos(beneficiario_documento)
    if documento and cpf_cnpj.documento_valido(documento) is not True:
        raise DespesaError("O CPF/CNPJ do favorecido não confere.")
    valor = int(valor_centavos)
    if valor <= 0:
        raise DespesaError("Informe um valor maior que zero.")
    vencimento = _data(vencimento, "O vencimento")
    especie = _texto(documento_especie, 80)
    if not especie:
        raise DespesaError("Informe a espécie do documento que comprova a despesa (nota "
                           "fiscal, recibo, guia, boleto…) — art. 190, II, c do CN-MA.")
    if forma not in FORMAS:
        raise DespesaError("Escolha a forma de pagamento.")
    lido = conferir_pagamento(forma, codigo, valor, vencimento)
    if forma == PIX_CHAVE:
        conferir_favorecido_pix(bd, chave=lido["codigo"], documento=documento, nome=nome)
    cfg = configuracao(bd)
    guia_com_margem = origem == ORIGEM_PORTAL_SELO and categoria in FUNDOS_AUTORIZACAO_AUTOMATICA
    divergencia = ""
    if valor_esperado_centavos is not None and not (
            valor_confere_com_o_calculado(valor, valor_esperado_centavos, cfg) if guia_com_margem
            else int(valor_esperado_centavos) == valor):
        divergencia = (f"O sistema calculou R$ {reais(int(valor_esperado_centavos))} e a "
                       f"guia traz R$ {reais(valor)}.")
    quando = _carimbo(agora)
    regra = ""
    # A regra só vale para o Pix da guia com o recebedor conferido (10/11/2026): a guia
    # sem QR, ou com QR de outro recebedor, espera o oficial como qualquer despesa.
    if (origem == ORIGEM_PORTAL_SELO and categoria in FUNDOS_AUTORIZACAO_AUTOMATICA
            and cfg.get("despesas_regra_guias_ligada") == "1"
            and valor_esperado_centavos is not None and not divergencia
            and valor <= tetos(cfg)["guia"]
            and forma == PIX_COPIA_E_COLA and not pix_do_fundo_confere(cfg, categoria, lido["codigo"])):
        acima = valor - int(valor_esperado_centavos)
        regra = (f"Regra das guias: valor conferido com o calculado dos selos"
                 + (f" (R$ {reais(acima)} acima, dentro da margem de "
                    f"{cfg.get('despesas_margem_guias')}% para selos emitidos fora do sistema)"
                    if acima else "")
                 + f", Pix da guia para o recebedor conferido do fundo e dentro do teto de "
                   f"R$ {reais(tetos(cfg)['guia'])}.")
    situacao = AUTORIZADA if regra else AGUARDANDO
    contato = conferir_contato(contato_email, contato_whatsapp)
    novo = bd.escrever(
        """INSERT INTO dp_despesas (situacao, natureza, categoria, descricao, beneficiario_nome,
               beneficiario_documento, valor, vencimento, forma, codigo, codigo_barras,
               documento_especie, documento_numero, origem, chave_origem, valor_esperado,
               divergencia, cadastrada_em, cadastrada_por, autorizada_em, autorizada_por,
               autorizada_pela_regra, contato_email, contato_whatsapp)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                   %s, %s, %s, %s, %s, %s) RETURNING id""",
        (situacao, natureza, categoria, descricao, nome, documento, valor, vencimento, forma,
         lido["codigo"], lido["barras"], especie, _texto(documento_numero, 80), origem,
         chave_origem, valor_esperado_centavos, divergencia, quando, _texto(por, 120) or "?",
         quando if regra else None, "regra das guias" if regra else None, regra, *contato))
    despesa_id = int(novo[0]["id"])
    _evento(bd, despesa_id, "CADASTRAR", "ok",
            f"{CATEGORIAS[categoria][0]} — R$ {reais(valor)}"
            + (f" — {divergencia}" if divergencia else ""), por, quando)
    if regra:
        _evento(bd, despesa_id, "AUTORIZAR", "ok", regra, "regra das guias", quando)
    if anexo and anexo[1]:
        guardar_anexo(con, despesa_id, nome_arquivo=anexo[0], conteudo=anexo[1],
                      pasta=pasta_anexos, usuario_id=usuario_id, agora=quando)
    return despesa_id


def guardar_anexo(con, despesa_id: int, *, nome_arquivo: str, conteudo: bytes,
                  pasta: Path | None, usuario_id: int | None, agora: str) -> int:
    """O documento da despesa (nota, guia, boleto, recibo), em `attachments`. ESCREVE."""
    if pasta is None:
        raise DespesaError("Não há pasta de arquivos configurada para guardar o documento.")
    nome_arquivo = Path(nome_arquivo or "").name
    # A EXTENSÃO DO DISCO É A DA LISTA, e não a que veio no nome (CodeQL #285,
    # py/path-injection, 29/10/2026): o nome do arquivo chega do navegador e
    # dos robôs, e só o item de `EXTENSOES` que ele confere vai ao caminho.
    extensao = next((e for e in EXTENSOES if nome_arquivo.lower().endswith(e)), None)
    if extensao is None:
        raise DespesaError("Documento em PDF, imagem (JPG, PNG) ou XML.")
    sha = hashlib.sha256(conteudo).hexdigest()
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / f"despesa_{int(despesa_id)}_{sha[:10]}{extensao}"
    destino.write_bytes(conteudo)
    novo = banco(con).escrever(
        "INSERT INTO attachments(entity_type, entity_id, original_name, stored_name, "
        "stored_path, sha256, size_bytes, description, uploaded_by, uploaded_at) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (ENTIDADE_DO_ANEXO, int(despesa_id), nome_arquivo, destino.name, str(destino), sha,
         len(conteudo), f"Documento da despesa {int(despesa_id)}", usuario_id, agora))
    return int(novo[0]["id"])


def anexos(con, despesa_id: int) -> list[dict]:
    return banco(con).ler(
        "SELECT * FROM attachments WHERE entity_type = %s AND entity_id = %s ORDER BY id",
        (ENTIDADE_DO_ANEXO, int(despesa_id)))


# ------------------------------------------------- autorizar, cancelar, corrigir

def _prender(bd, despesa_id: int) -> dict:
    bd._escrita()
    linha = bd.um("SELECT * FROM dp_despesas WHERE id = %s FOR UPDATE", (int(despesa_id),))
    if not linha:
        raise DespesaError("Despesa não encontrada.")
    return linha


def autorizar(con, despesa_id: int, *, agora: datetime, por: str, papel: str,
              acima_do_teto: bool = False, motivo_divergencia: Any = "",
              valor_visto: int | None = None, recebedor_previo: Mapping[str, Any] | None = None) -> dict:
    """Autoriza o pagamento. Só ADMIN (decisão do oficial, 24/10/2026). ESCREVE.

    `valor_visto` é o valor que estava na tela de quem marcou a despesa na lista:
    se ele mudou depois, a autorização não vale para o valor novo.
    """
    if papel != "ADMIN":
        raise DespesaError("Só o oficial (ADMIN) autoriza despesa.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if d["situacao"] != AGUARDANDO and not (
            d["situacao"] == AUTORIZADA and not d.get("enviada_em") and not d.get("tentativas")
            and not d.get("banco_codigo") and not d.get("banco_e2e") and not d.get("paga_em")
            and not d.get("extrato_id")):
        raise DespesaError(f"Esta despesa está «{SITUACOES[d['situacao']]}» e não espera "
                           f"autorização.")
    if d["forma"] == MANUAL:
        raise DespesaError("Despesa paga fora do banco não se autoriza: registre o pagamento.")
    if d["forma"] == PIX_CHAVE:
        conferir_favorecido_pix(bd, chave=d["codigo"], documento=d["beneficiario_documento"],
                                nome=d["beneficiario_nome"], sem_despesa=int(despesa_id))
    if valor_visto is not None and int(d["valor"]) != int(valor_visto):
        raise DespesaError(f"O valor mudou para R$ {reais(int(d['valor']))} depois que a lista "
                           f"abriu. Confira e autorize de novo.")
    motivo = _texto(motivo_divergencia, 500)
    if d["divergencia"] and len(motivo) < MINIMO_DA_DESCRICAO:
        raise DespesaError(f"Há divergência de valor ({d['divergencia']}). Diga por que o "
                           f"pagamento está certo assim.")
    cfg = configuracao(bd)
    previo = conferir_destino_antes_de_autorizar(
        d, recebedor_previo, por=por, agora=agora, ambiente=cfg.get("despesas_ambiente", "sandbox"))
    if int(d["valor"]) > tetos(cfg)["pagamento"] and not acima_do_teto:
        raise DespesaError(
            f"R$ {reais(int(d['valor']))} passa do teto por pagamento "
            f"(R$ {reais(tetos(cfg)['pagamento'])}). Marque «autorizo acima do teto» "
            f"para este pagamento, ou mude o teto na configuração.")
    quando = _carimbo(agora)
    bd.escrever(
        """UPDATE dp_despesas SET situacao = 'AUTORIZADA', autorizada_em = %s,
                  autorizada_por = %s, acima_do_teto = %s, recebedor_previo = %s WHERE id = %s""",
        (quando, _texto(por, 120), 1 if acima_do_teto else 0, previo, int(despesa_id)))
    conferido = json.loads(previo)
    _evento(bd, despesa_id, "AUTORIZAR_DESTINATARIO", "expressa" if conferido["divergencia"] else "conferido",
            f"Destinatário: {conferido['nome']}. Fonte: {conferido['evidencia']}. "
            f"{conferido['divergencia']} {conferido['motivo']}", por, quando)
    _evento(bd, despesa_id, "AUTORIZAR", "ok",
            ("acima do teto; " if acima_do_teto else "") + (motivo or ""), por, quando)
    return despesa(bd, despesa_id)


def ajustar_valor(con, despesa_id: int, *, valor_centavos: int, agora: datetime, por: str,
                  papel: str) -> dict:
    """Muda o valor da despesa que ainda espera a autorização. ESCREVE.

    Pedido do oficial (30/10/2026), sobre a folha: «valores podem mudar, mas
    deixemos sempre pré-carregado». A despesa autorizada não muda: é este o
    momento de corrigir. O código de pagamento é conferido de novo, e por isso
    o boleto, que traz o valor dentro dele, não aceita valor diferente. Muda só
    esta despesa: o valor dos próximos meses é o da recorrente.
    """
    if papel not in ("ADMIN", "MANAGER"):
        raise DespesaError("Só o oficial ou o gerente ajustam o valor da despesa.")
    valor = int(valor_centavos or 0)
    if valor <= 0:
        raise DespesaError("Informe um valor maior que zero.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if d["situacao"] != AGUARDANDO:
        raise DespesaError("Só se ajusta o valor da despesa que espera a autorização. Se já "
                           "está autorizada, devolva à autorização antes.")
    conferir_pagamento(d["forma"], d["codigo"], valor, d["vencimento"])
    esperado = d["valor_esperado"]
    divergencia = ""
    if esperado is not None and int(esperado) != valor:
        divergencia = (f"O sistema calculou R$ {reais(int(esperado))} e a guia traz "
                       f"R$ {reais(valor)}.")
    bd.escrever("UPDATE dp_despesas SET valor = %s, divergencia = %s WHERE id = %s",
                (valor, divergencia, int(despesa_id)))
    _evento(bd, despesa_id, "AJUSTAR_VALOR", "ok",
            f"de R$ {reais(int(d['valor']))} para R$ {reais(valor)}", por, _carimbo(agora))
    return despesa(bd, despesa_id)


def gravar_dados_do_banco(con, despesa_id: int, *, e2e: Any = "", nome: Any = "",
                          documento: Any = "", instituicao: Any = "") -> None:
    """O que o banco informou do Pix, para o demonstrativo. ESCREVE. Vazio não apaga.

    O extrato traz o CPF do recebedor inteiro, e aqui ele só se guarda mascarado.
    """
    import serventia
    documento = str(documento or "").strip()
    if "*" not in documento:
        documento = serventia.mascarar_documento(documento)
    valores = {"banco_e2e": _texto(e2e, 80), "banco_recebedor_nome": _texto(nome, 150),
               "banco_recebedor_documento": _texto(documento, 30),
               "banco_recebedor_instituicao": _texto(instituicao, 150)}
    valores = {coluna: valor for coluna, valor in valores.items() if valor}
    if valores:
        sets = ", ".join(f"{coluna} = %s" for coluna in valores)
        banco(con).escrever(f"UPDATE dp_despesas SET {sets} WHERE id = %s",
                            (*valores.values(), int(despesa_id)))


def aceitar_recebedor(con, despesa_id: int, *, agora: datetime, por: str, papel: str,
                      motivo: Any) -> dict:
    """O oficial conferiu o recebedor que não batia e diz o que houve. ESCREVE.

    Só depois disto a despesa vai ao Livro Diário. A frase do banco fica gravada.
    """
    if papel != "ADMIN":
        raise DespesaError("Só o oficial (ADMIN) resolve o recebedor que não confere.")
    motivo = _texto(motivo, 500)
    if len(motivo) < MINIMO_DA_DESCRICAO:
        raise DespesaError("Diga o que você conferiu e o que aconteceu com este pagamento.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if not d["recebedor_divergente"]:
        raise DespesaError("O recebedor desta despesa não está em dúvida.")
    quando = _carimbo(agora)
    bd.escrever("UPDATE dp_despesas SET recebedor_aceito_em = %s WHERE id = %s",
                (quando, int(despesa_id)))
    _evento(bd, despesa_id, "RECEBEDOR", "aceito", motivo, por, quando)
    return despesa(bd, despesa_id)


def recebedor_em_duvida(con) -> list[dict]:
    """O que o banco diz ter pago a outra pessoa, e ninguém resolveu ainda. Só LÊ."""
    return banco(con).ler("SELECT * FROM dp_despesas WHERE recebedor_divergente <> '' "
                          "AND recebedor_aceito_em IS NULL ORDER BY id")


def devolver(con, despesa_id: int, *, agora: datetime, por: str, papel: str,
             motivo: Any) -> dict:
    """Devolve à autorização (desautoriza, ou recoloca a que FALHOU). ESCREVE."""
    if papel != "ADMIN":
        raise DespesaError("Só o oficial (ADMIN) mexe na autorização.")
    motivo = _texto(motivo, 500)
    if len(motivo) < MINIMO_DA_DESCRICAO:
        raise DespesaError("Diga o motivo.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if d["situacao"] not in (AUTORIZADA, FALHOU):
        raise DespesaError("Só volta à autorização a despesa autorizada e ainda não enviada, "
                           "ou a que o banco não pagou.")
    quando = _carimbo(agora)
    bd.escrever("""UPDATE dp_despesas SET situacao = 'AGUARDANDO_AUTORIZACAO',
                          autorizada_em = NULL, autorizada_por = NULL,
                          autorizada_pela_regra = '', recebedor_previo = '', acima_do_teto = 0 WHERE id = %s""",
                (int(despesa_id),))
    _evento(bd, despesa_id, "DEVOLVER", "ok", motivo, por, quando)
    return despesa(bd, despesa_id)


def cancelar(con, despesa_id: int, *, agora: datetime, por: str, papel: str,
             motivo: Any) -> dict:
    """Cancela a despesa que ainda não foi ao banco. A linha fica. ESCREVE."""
    if papel not in ("ADMIN", "MANAGER"):
        raise DespesaError("Só o oficial ou o gerente cancelam despesa.")
    motivo = _texto(motivo, 500)
    if len(motivo) < MINIMO_DA_DESCRICAO:
        raise DespesaError("Diga por que a despesa está sendo cancelada.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if d["situacao"] not in (AGUARDANDO, AUTORIZADA, FALHOU):
        raise DespesaError("Despesa enviada ao banco não se cancela aqui: cancele o "
                           "agendamento no banco e registre o que aconteceu.")
    quando = _carimbo(agora)
    bd.escrever("""UPDATE dp_despesas SET situacao = 'CANCELADA', cancelada_em = %s,
                          cancelada_por = %s, motivo_cancelamento = %s WHERE id = %s""",
                (quando, _texto(por, 120), motivo, int(despesa_id)))
    _evento(bd, despesa_id, "CANCELAR", "ok", motivo, por, quando)
    return despesa(bd, despesa_id)


def registrar_pago_fora(con, despesa_id: int, *, agora: datetime, hoje: str, por: str,
                        papel: str, data_pagamento: Any, extrato_id: str | None = None) -> dict:
    """A despesa paga sem o banco (dinheiro, outra conta). ESCREVE, e lança no Livro Diário.

    Com `extrato_id` (02/12/2026, `despesas_extrato`), o pagamento foi um débito da conta
    que a conferência do extrato não reconheceu (o Pix feito no aplicativo do banco): o
    débito fica ligado à despesa, e a conferência não o avisa mais.
    """
    import livro_diario as LD
    if papel != "ADMIN":
        raise DespesaError("Só o oficial (ADMIN) registra pagamento feito fora do banco.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if d["situacao"] not in (AGUARDANDO, AUTORIZADA, FALHOU):
        raise DespesaError("Esta despesa já foi ao banco ou foi encerrada.")
    dia = _data(data_pagamento, "A data do pagamento")
    extrato_id = str(extrato_id or "").strip() or None
    if extrato_id:
        outra = bd.um("SELECT id FROM dp_despesas WHERE extrato_id = %s", (extrato_id,))
        if outra:
            raise DespesaError(f"Este débito do extrato já está na despesa {outra['id']}.")
    quando = _carimbo(agora)
    ld_id = None
    if d["natureza"] == DESPESA:
        try:
            ld_id = LD.lancar_despesa(
                con, hoje=hoje, agora=quando, por=por, data=dia,
                descricao=f"{d['descricao']} — {d['beneficiario_nome']}",
                documento_especie=d["documento_especie"], valor=reais(int(d["valor"])),
                documento_numero=d["documento_numero"])
        except LD.DiarioError as erro:
            raise DespesaError(str(erro)) from erro
    bd.escrever("""UPDATE dp_despesas SET situacao = 'PAGA_FORA', paga_em = %s,
                          ld_despesa_id = %s, extrato_id = %s WHERE id = %s""",
                (dia, ld_id, extrato_id, int(despesa_id)))
    _evento(bd, despesa_id, "PAGO_FORA", "ok",
            f"pago em {_br(dia)}" + (" — débito do extrato, ligado pelo oficial" if extrato_id else ""),
            por, quando)
    return despesa(bd, despesa_id)


#: A baixa destas chega a outro módulo (Protesto e Registro Civil), que não a desfaz.
REPASSES_DE_OUTRO_MODULO = ("REPASSE_APRESENTANTE", "REPASSE_SERVENTIA_CRC")


def cancelar_paga_por_engano(con, despesa_id: int, *, agora: datetime, por: str, papel: str,
                             motivo: Any) -> dict:
    """Cancela a despesa registrada à mão como paga, e anula a linha do Livro Diário. ESCREVE.

    Pedido do oficial (31/12/2026): a mesma nota tinha sido lançada duas vezes, e a
    repetida contava no relatório do mês. Só a PAGA_FORA sem débito do extrato: o que o
    banco pagou não se desfaz aqui. A linha fica, com o motivo e o dia que estava gravado.
    """
    import livro_diario as LD
    if papel != "ADMIN":
        raise DespesaError("Só o oficial (ADMIN) cancela despesa registrada como paga.")
    motivo = _texto(motivo, 500)
    if len(motivo) < MINIMO_DA_DESCRICAO:
        raise DespesaError("Diga por que a despesa está sendo cancelada.")
    bd = banco(con)
    d = _prender(bd, despesa_id)
    if d["situacao"] != PAGA_FORA:
        raise DespesaError("Só se cancela assim a despesa registrada à mão como paga fora do banco.")
    if d["extrato_id"]:
        raise DespesaError("Esta despesa está ligada a um débito do extrato: o dinheiro saiu da "
                           "conta, e ela não se cancela.")
    if d["categoria"] in REPASSES_DE_OUTRO_MODULO:
        raise DespesaError("O pagamento deste repasse já pode ter dado baixa em outro módulo: "
                           "ele não se cancela por aqui.")
    quando, livro = _carimbo(agora), ""
    if d["ld_despesa_id"]:
        linha = int(d["ld_despesa_id"])
        ja = bd.um("SELECT anulada_em FROM ld_despesas WHERE id = %s", (linha,))
        if ja and ja["anulada_em"]:
            livro = f"; a linha {linha} do Livro Diário já estava anulada"
        else:
            try:
                LD.anular_despesa(con, linha, agora=quando, por=por,
                                  motivo=f"Despesa {int(despesa_id)} cancelada: {motivo}")
            except LD.DiarioError as erro:
                raise DespesaError(str(erro)) from erro
            livro = f"; linha {linha} do Livro Diário anulada"
    bd.escrever("""UPDATE dp_despesas SET situacao = 'CANCELADA', paga_em = NULL, cancelada_em = %s,
                          cancelada_por = %s, motivo_cancelamento = %s WHERE id = %s""",
                (quando, _texto(por, 120), motivo, int(despesa_id)))
    _evento(bd, despesa_id, "CANCELAR_PAGA", "ok",
            f"estava paga fora do banco em {_br(d['paga_em'])}{livro}. {motivo}", por, quando)
    return despesa(bd, despesa_id)


# --------------------------------------------------------------- as listas

def listar(con, *, situacao: str | None = None, mes: str | None = None,
           limite: int = 300, cadastrada_por: str | None = None) -> list[dict]:
    """As despesas, as mais novas primeiro. Só LÊ.

    `cadastrada_por` é a lista de quem só cadastra (o perfil USER, 28/10/2026):
    ele vê as que cadastrou, e não a folha de pagamento da casa.
    """
    filtros, parametros = [], []
    if cadastrada_por is not None:
        filtros.append("cadastrada_por = %s")
        parametros.append(cadastrada_por)
    if situacao:
        filtros.append("situacao = %s")
        parametros.append(situacao)
    if mes:
        inicio, fim = _limites_do_mes(mes)
        filtros.append("vencimento >= %s AND vencimento < %s")
        parametros += [inicio, fim]
    onde = (" WHERE " + " AND ".join(filtros)) if filtros else ""
    return banco(con).ler(f"SELECT * FROM dp_despesas{onde} ORDER BY id DESC LIMIT %s",
                          (*parametros, int(limite)))


def para_autorizar(con) -> list[dict]:
    """As que esperam o oficial, a de vencimento mais próximo primeiro. Só LÊ.

    `pendencia` diz por que a despesa só se autoriza na ficha: a divergência pede
    o motivo por escrito, e o teto pede a marca daquele pagamento.
    """
    bd = banco(con)
    teto = tetos(configuracao(bd))["pagamento"]
    linhas = bd.ler("SELECT * FROM dp_despesas WHERE situacao = %s AND forma <> %s "
                    "ORDER BY vencimento, id", (AGUARDANDO, MANUAL))
    for d in linhas:
        d["pendencia"] = ("valor divergente" if d["divergencia"]
                          else "acima do teto" if int(d["valor"]) > teto else "")
        if d["forma"] == PIX_CHAVE:
            try:
                conferir_favorecido_pix(bd, chave=d["codigo"], documento=d["beneficiario_documento"],
                                        nome=d["beneficiario_nome"], sem_despesa=int(d["id"]))
            except DespesaError:
                d["pendencia"] = "favorecido não confere"
    return linhas


def balanco(con, hoje: str, recorrentes: Any = ()) -> dict:
    """Quanto ainda falta sair da conta, para saber quanto ela precisa ter. Só LÊ.

    A despesa «pago fora do banco» não entra, porque não sai desta conta, e o que
    o banco já pagou também não. `recorrentes` são as do mês ainda sem despesa
    (`despesas_recorrentes.do_mes`): a de valor em branco só se conta.
    """
    grupos = ((AUTORIZADA, "Autorizadas, a sair na próxima rodada"),
              (ENVIADA, "Enviadas ao banco, ainda sem confirmação"),
              (FALHOU, "Recusadas pelo banco, a devolver à autorização"),
              (AGUARDANDO, "Esperando a autorização"))
    despesas = banco(con).ler(
        "SELECT situacao, vencimento, valor FROM dp_despesas "
        "WHERE situacao IN (%s, %s, %s, %s) AND forma <> %s",
        (*[g[0] for g in grupos], MANUAL))
    pares = [[(int(d["valor"]), str(d["vencimento"])) for d in despesas if d["situacao"] == s]
             for s, _ in grupos]
    rotulos = [g[1] for g in grupos]
    com_valor = [r for r in recorrentes if r.get("valor")]
    pares.append([(int(r["valor"]), str(r["vencimento"])) for r in com_valor])
    rotulos.append("Recorrentes do mês ainda não carregadas")
    linhas = [{"rotulo": rotulo, "quantidade": len(p), "total": sum(v for v, _ in p),
               "ate_hoje": sum(v for v, venc in p if venc <= hoje)}
              for rotulo, p in zip(rotulos, pares) if p]
    return {"linhas": linhas, "total": sum(x["total"] for x in linhas),
            "ate_hoje": sum(x["ate_hoje"] for x in linhas),
            "sem_valor": len(recorrentes) - len(com_valor)}


def _limites_do_mes(mes: str) -> tuple[str, str]:
    try:
        inicio = datetime.strptime(mes, "%Y-%m").date()
    except ValueError as erro:
        raise DespesaError("O mês é AAAA-MM.") from erro
    fim = date(inicio.year + (inicio.month == 12), inicio.month % 12 + 1, 1)
    return inicio.isoformat(), fim.isoformat()


def contagem(con, *, cadastrada_por: str | None = None) -> dict[str, int]:
    if cadastrada_por is not None:
        return {r["situacao"]: int(r["n"]) for r in banco(con).ler(
            "SELECT situacao, count(*) AS n FROM dp_despesas WHERE cadastrada_por = %s "
            "GROUP BY situacao", (cadastrada_por,))}
    return {r["situacao"]: int(r["n"]) for r in banco(con).ler(
        "SELECT situacao, count(*) AS n FROM dp_despesas GROUP BY situacao")}


def pagas_hoje(con, hoje: str) -> int:
    """O total já enviado ao banco no dia (para o teto por dia). Só LÊ."""
    inicio = date.fromisoformat(hoje)
    fim = inicio + timedelta(days=1)
    return int(banco(con).valor(
        """SELECT COALESCE(sum(valor), 0) AS t FROM dp_despesas
            WHERE enviada_em >= %s AND enviada_em < %s
              AND situacao IN ('ENVIADA', 'PAGA', 'CONCILIADA')""",
        (inicio.isoformat(), fim.isoformat())) or 0)


# ------------------------------------------------- o relatório e o SIAFERJ

def relatorio_do_mes(con, mes: str) -> dict:
    """O que se pagou no mês (pela data do pagamento), por natureza e categoria. Só LÊ.

    O DARF do carnê-leão fica de fora: é imposto pessoal do titular, e este relatório vai
    à contabilidade da serventia e ao SIAFERJ.

    Entram as pagas e conferidas no extrato e as pagas fora do banco. A paga
    pelo banco e ainda não conferida aparece à parte: o débito pode não ter
    acontecido.
    """
    inicio, fim = _limites_do_mes(mes)
    linhas = banco(con).ler(
        """SELECT * FROM dp_despesas
            WHERE situacao IN ('CONCILIADA', 'PAGA_FORA') AND paga_em >= %s AND paga_em < %s
              AND categoria <> 'CARNE_LEAO'
            ORDER BY paga_em, id""", (inicio, fim))
    a_conferir = banco(con).ler(
        """SELECT * FROM dp_despesas WHERE situacao IN ('ENVIADA', 'PAGA')
            ORDER BY vencimento, id""")
    por_categoria: dict[str, int] = {}
    total = {DESPESA: 0, REPASSE: 0}
    for d in linhas:
        por_categoria[d["categoria"]] = por_categoria.get(d["categoria"], 0) + int(d["valor"])
        total[d["natureza"]] += int(d["valor"])
    return {"mes": mes, "linhas": linhas, "a_conferir": a_conferir,
            "por_categoria": sorted(por_categoria.items(), key=lambda x: -x[1]),
            "total": total}


#: O cabeçalho do relatório em CSV, para a contabilidade.
CABECALHO_DO_CSV = ("data_pagamento", "natureza", "categoria", "descricao", "favorecido",
                    "documento_favorecido", "especie_documento", "numero_documento",
                    "valor", "forma", "situacao")


def linhas_do_csv(rel: Mapping[str, Any]) -> list[tuple]:
    """As linhas do relatório em CSV (vírgula decimal). A tela entrega pelo
    `csv_seguro`, que põe tudo entre aspas e desarma fórmula — o «;» dentro do
    campo já não precisa virar vírgula."""
    return [(d["paga_em"], d["natureza"], CATEGORIAS.get(d["categoria"], ("?",))[0],
             d["descricao"], d["beneficiario_nome"], d["beneficiario_documento"],
             d["documento_especie"], d["documento_numero"],
             reais(int(d["valor"])).replace(".", ""), d["forma"], d["situacao"])
            for d in rel["linhas"]]


def lancamentos_para_o_siaferj(rel: Mapping[str, Any]) -> list[dict]:
    """As despesas do mês nas colunas do art. 190, II, prontas para o SIAFERJ-WEB.

    O SIAFERJ-WEB (TJMA) não publica API nem layout de importação (pesquisado
    em 24/10/2026): o lançamento é na tela, até o dia 10 (Res.-GP 74/2023,
    art. 2º). Esta lista é o que se digita lá, uma linha por despesa, na
    ordem do pagamento. O repasse de fundo não entra: não é despesa.
    """
    return [{"data": _br(d["paga_em"]),
             "descricao": f"{d['descricao']} — {d['beneficiario_nome']}",
             "documento": " nº ".join(x for x in (d["documento_especie"],
                                                  d["documento_numero"]) if x),
             "valor": reais(int(d["valor"]))}
            for d in rel["linhas"] if d["natureza"] == DESPESA]

