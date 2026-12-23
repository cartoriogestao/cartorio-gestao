"""A COBRANÇA DOS CLIENTES — o boleto (com Pix) que o protocolo manda ao banco.

POR QUE EXISTE (27/10/2026)
    Pedido do oficial: «vamos criar integração também com a Unicred» e, ao
    escolher para quê, marcou tudo — receber dos clientes, pagar despesas,
    extrato e conferência, «e o que mais a API fornecer». Depois: «crie o
    módulo do Inter junto com o da Unicred». Os dois bancos emitem boleto
    registrado pela API; este módulo é o que os dois têm em comum, e cada
    banco fala pelo seu adaptador (`cobranca_inter`, `cobranca_unicred`).

    PAGAR E O EXTRATO SÃO DE `despesas_inter`, E SÓ DO INTER. A documentação
    da Unicred que o oficial juntou (sete PDFs do portal, 27/10/2026) é TODA
    de cobrança — emissão, consulta, PDF, baixa, abatimento e protesto
    automático. Não há uma linha sobre pagar boleto, Pix de saída ou extrato
    da conta. Escrever isso sem contrato seria inventar endereço de dinheiro;
    a tela da configuração diz o que falta pedir ao gerente.

O CICLO
    A_EMITIR → EMITINDO → ABERTA → RECEBIDA → LANCADA
     cadastrar   banco     CIP     o banco    depósito no caixa
    Fora do caminho: FALHOU (o banco recusou a emissão), CANCELADA (pedida
    por nós), BAIXADA (o banco baixou: prazo vencido, protesto, ou marcada
    como recebida FORA do banco), ENCERRADA (paga, mas o dinheiro já estava
    no caixa por outro registro: o oficial ou o gerente encerra sem lançar).

    Pagamentos confirmados entram automaticamente no CAIXA BANCÁRIO,
    separado das gavetas dos atendentes. O depósito nativo conserva a data
    do pagamento, o lançamento conserva a data do registro e a auditoria
    identifica quem confirmou. Não reabre caixas conferidos.
    Quando o valor cobre exatamente os itens pendentes do protocolo, aplica
    o depósito pelo domínio, sem duplicar entrada. Diferenças permanecem
    como saldo a conferir. Não sela atos.

    **«MARCADO COMO RECEBIDO» NÃO É RECEBIDO.** O Inter tem a situação
    MARCADO_RECEBIDO: alguém marcou no Internet Banking que recebeu por fora.
    O dinheiro NÃO passou pela conta, e lançá-lo como depósito faria o caixa
    contar duas vezes o que o cliente pagou em espécie. Vira BAIXADA, com a
    frase.

AS TRAVAS
    - nasce DESLIGADA e no ambiente de TESTE;
    - a emissão não segura transação do banco de dados durante a rede: marca
      EMITINDO antes, fala com o banco, grava a resposta depois;
    - o mesmo `seu_numero` não vai duas vezes ao mesmo banco no mesmo
      ambiente (`UNIQUE`), e o reenvio de quem ficou sem resposta só acontece
      depois de PROCURAR a cobrança no banco;
    - cobrança emitida num ambiente nunca é consultada no outro.

PostgreSQL nativo, pelo `bd_nativo`. Dinheiro em centavos, `bigint`. Data e
hora se calculam no Python (regra da casa).
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date, datetime, timedelta
from typing import Any

import cpf_cnpj
from bd_nativo import banco
from caixa_schema import centavos, reais

A_EMITIR = "A_EMITIR"
EMITINDO = "EMITINDO"
ABERTA = "ABERTA"
RECEBIDA = "RECEBIDA"
LANCADA = "LANCADA"
FALHOU = "FALHOU"
CANCELADA = "CANCELADA"
BAIXADA = "BAIXADA"
ENCERRADA = "ENCERRADA"

SITUACOES = {
    A_EMITIR: "A emitir",
    EMITINDO: "Emitindo no banco",
    ABERTA: "Aberta — esperando o pagamento",
    RECEBIDA: "Paga — ainda não entrou no caixa",
    LANCADA: "Lançada no caixa",
    FALHOU: "O banco recusou",
    CANCELADA: "Cancelada",
    BAIXADA: "Baixada pelo banco",
    ENCERRADA: "Encerrada sem lançamento — o dinheiro já estava no caixa",
}
#: As que ainda podem mudar sozinhas, do lado do banco.
EM_ABERTO = (EMITINDO, ABERTA)

INTER = "INTER"
UNICRED = "UNICRED"
PARCELA = "PARCELA"
BANCOS = {INTER: "Banco Inter", UNICRED: "Unicred",
          PARCELA: "Parcela Express (Pix, boleto e cartão)"}
AMBIENTES = {"sandbox": "Teste (homologação do banco, sem dinheiro de verdade)",
             "producao": "Produção (dinheiro de verdade)"}

# O QUE CADA BANCO DEIXA FAZER, MEDIDO NA DOCUMENTAÇÃO (27/10/2026). A tela
# só oferece o botão que o banco tem: oferecer e recusar depois ensina o
# balcão a desconfiar da tela.
RECURSOS = {
    INTER: {"cancelar", "pdf", "pix"},
    UNICRED: {"cancelar", "pdf", "abatimento", "protesto_automatico"},
    PARCELA: {"cancelar", "pix", "cartao", "boleto"},
}

#: Quanto a casa espera a cobrança sem resposta aparecer no banco antes de
#: dizer que falhou. Cada ida ao banco tem 30 s; quinze minutos sobram.
PRAZO_DE_ESPERA = timedelta(minutes=15)
LIMITE_SEU_NUMERO = 15
#: O Inter recusa abaixo de R$ 2,50 (`valorNominal.minimum`); a Unicred, zero.
MINIMO = {INTER: 250, UNICRED: 1, PARCELA: 1}
UFS = ["AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SP", "SE", "TO"]

PADRAO: dict[str, str] = {
    "cobranca_ligada": "0",
    "cobranca_banco": INTER,
    "cobranca_ambiente": "sandbox",
    "cobranca_dias_vencimento": "3",
    # Dias corridos depois do vencimento em que o boleto ainda se paga (Inter:
    # `numDiasAgenda`, de 0 a 60). Depois disso o banco o expira.
    "cobranca_dias_apos_vencimento": "30",
    "cobranca_mensagem": "Emolumentos do protocolo {protocolo}. Não receber após o prazo.",
}
ROTULOS = {
    "cobranca_ligada": "Emissão de cobrança ligada",
    "cobranca_banco": "Banco da cobrança",
    "cobranca_ambiente": "Ambiente",
    "cobranca_dias_vencimento": "Vencimento padrão (dias corridos a partir de hoje)",
    "cobranca_dias_apos_vencimento": "Dias para pagar depois do vencimento",
    "cobranca_mensagem": "Mensagem impressa no boleto ({protocolo} vira o número)",
}

SCHEMA: tuple[tuple[str, str], ...] = (
    ("cb_cobrancas", """
        CREATE TABLE IF NOT EXISTS cb_cobrancas (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            banco TEXT NOT NULL CHECK (banco IN ('INTER', 'UNICRED', 'PARCELA')),
            link_pagamento TEXT NOT NULL DEFAULT '',
            forma_pedida TEXT NOT NULL DEFAULT '',
            ambiente TEXT NOT NULL,
            situacao TEXT NOT NULL CHECK (situacao IN (
                'A_EMITIR', 'EMITINDO', 'ABERTA', 'RECEBIDA', 'LANCADA',
                'FALHOU', 'CANCELADA', 'BAIXADA', 'ENCERRADA')),
            protocolo_id bigint,
            seu_numero TEXT,
            valor bigint NOT NULL CHECK (valor > 0),
            vencimento TEXT NOT NULL,
            dias_apos_vencimento integer NOT NULL DEFAULT 0,
            pagador_nome TEXT NOT NULL,
            pagador_documento TEXT NOT NULL,
            pagador_email TEXT NOT NULL DEFAULT '',
            pagador_endereco TEXT NOT NULL DEFAULT '{}',
            mensagem TEXT NOT NULL DEFAULT '',
            banco_id TEXT,
            nosso_numero TEXT NOT NULL DEFAULT '',
            linha_digitavel TEXT NOT NULL DEFAULT '',
            codigo_barras TEXT NOT NULL DEFAULT '',
            pix_copia_e_cola TEXT NOT NULL DEFAULT '',
            banco_status TEXT NOT NULL DEFAULT '',
            banco_motivo TEXT NOT NULL DEFAULT '',
            valor_recebido bigint,
            data_pagamento TEXT,
            forma_recebida TEXT NOT NULL DEFAULT '',
            abatimento bigint NOT NULL DEFAULT 0,
            deposito_id bigint,
            pedido TEXT NOT NULL DEFAULT '',
            pdf_guardado integer NOT NULL DEFAULT 0,
            erro TEXT NOT NULL DEFAULT '',
            enviada_em TEXT,
            consultada_em TEXT,
            criada_em TEXT NOT NULL,
            criada_por TEXT NOT NULL,
            cancelada_em TEXT,
            cancelada_por TEXT,
            motivo_cancelamento TEXT NOT NULL DEFAULT ''
        )"""),
    # O MESMO SEU NÚMERO NÃO VAI DUAS VEZES AO MESMO BANCO NO MESMO AMBIENTE.
    # A trava mora no banco de dados: duas abas do navegador no mesmo minuto
    # não emitem dois boletos para o mesmo cliente.
    ("ux_cb_cobrancas_seu_numero", """
        CREATE UNIQUE INDEX IF NOT EXISTS ux_cb_cobrancas_seu_numero
            ON cb_cobrancas (banco, ambiente, seu_numero) WHERE seu_numero IS NOT NULL"""),
    ("ix_cb_cobrancas_situacao",
     "CREATE INDEX IF NOT EXISTS ix_cb_cobrancas_situacao ON cb_cobrancas (situacao, id)"),
    ("ix_cb_cobrancas_protocolo",
     "CREATE INDEX IF NOT EXISTS ix_cb_cobrancas_protocolo ON cb_cobrancas (protocolo_id)"),
    ("cb_eventos", """
        CREATE TABLE IF NOT EXISTS cb_eventos (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            cobranca_id bigint NOT NULL REFERENCES cb_cobrancas(id),
            quando TEXT NOT NULL,
            operacao TEXT NOT NULL,
            resultado TEXT NOT NULL,
            mensagem TEXT NOT NULL DEFAULT '',
            usuario TEXT NOT NULL DEFAULT ''
        )"""),
    ("ix_cb_eventos_cobranca",
     "CREATE INDEX IF NOT EXISTS ix_cb_eventos_cobranca ON cb_eventos (cobranca_id, id)"),
)


class CobrancaError(ValueError):
    """Impedimento de regra, com a frase pronta para a tela."""


class CobrancaRepetida(CobrancaError):
    """Já há cobrança em aberto do mesmo protocolo e valor. `outras` são elas."""

    def __init__(self, frase: str, outras: list[dict]):
        super().__init__(frase)
        self.outras = outras


# A VENDA QUE NÃO É DESTA COBRANÇA (30/11/2026). A maquininha que não acha a
# venda pelo service_id procura no dia e no valor (`cobranca_parcela`), e a
# cobrança de um cliente tomava a venda de outro. Quem grava confere aqui.
#: Marcas que o adaptador deixa na leitura. Começam com «_»: não se gravam.
ACHADA_POR_DIA_E_VALOR = "_achada_por_dia_e_valor"
HORA_DA_VENDA = "_hora_da_venda"
#: O relógio da casa e o da Parcela não batem ao segundo.
FOLGA_DO_RELOGIO = timedelta(minutes=2)
#: `banco_status` da cobrança cuja venda não se aceitou. É nosso, não do banco:
#: a ficha o mostra como aviso, e a consulta seguinte o troca pelo do banco.
CONFERIR_A_VIA = "CONFERIR_VIA"
#: Para repetir uma cobrança em aberto, o motivo tem ao menos isto.
MOTIVO_MINIMO = 10


def init_cobranca_schema(con) -> None:
    """Cria as tabelas e os índices que faltarem. Idempotente."""
    bd = banco(con)
    for nome, comando in SCHEMA:
        if not bd.tem_tabela(nome):
            bd.escrever(comando)
    if bd.tem_tabela("cb_cobrancas") and not bd.tem_coluna("cb_cobrancas", "link_pagamento"):
        bd.escrever("ALTER TABLE cb_cobrancas ADD COLUMN link_pagamento TEXT NOT NULL DEFAULT ''")
    if bd.tem_tabela("cb_cobrancas") and not bd.tem_coluna("cb_cobrancas", "forma_pedida"):
        bd.escrever("ALTER TABLE cb_cobrancas ADD COLUMN forma_pedida TEXT NOT NULL DEFAULT ''")
    if bd.tem_tabela("cb_cobrancas") and not bd.tem_coluna("cb_cobrancas", "banco_pagamento_id"):
        bd.escrever("ALTER TABLE cb_cobrancas ADD COLUMN banco_pagamento_id TEXT NOT NULL DEFAULT ''")
    if bd.tem_tabela("cb_cobrancas") and not bd.tem_coluna("cb_cobrancas", "caixa_lancamentos"):
        bd.escrever("ALTER TABLE cb_cobrancas ADD COLUMN caixa_lancamentos TEXT NOT NULL DEFAULT '[]'")
    # A BAIXA INFORMADA À MÃO (ajuste do titular, 03/12/2026): quem informou e quando.
    for coluna in ("baixa_informada_em", "baixa_informada_por"):
        if bd.tem_tabela("cb_cobrancas") and not bd.tem_coluna("cb_cobrancas", coluna):
            bd.escrever(f"ALTER TABLE cb_cobrancas ADD COLUMN {coluna} TEXT")
    # O CORTE DAS TAREFAS DE CONFERIR: a instalação desta versão. Grava uma
    # vez e não muda mais (`_antes_das_tarefas`).
    if bd.tem_tabela("settings"):
        bd.escrever("INSERT INTO settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO NOTHING",
                    (CORTE_DAS_TAREFAS, _carimbo(datetime.now())))
    if bd.tem_tabela("cb_cobrancas"):
        # A restrição DESTA tabela, como a da situação logo abaixo: só pelo nome,
        # a consulta via a de outro schema do mesmo banco (e, nos testes, a de
        # um schema que o limpador apagava no meio da leitura: «could not open
        # relation with OID», no bloco local de 05 e 07/12).
        definicao = bd.um(
            """SELECT pg_get_constraintdef(oid) AS definicao
                 FROM pg_constraint
                WHERE conname = 'cb_cobrancas_banco_check'
                  AND conrelid = 'cb_cobrancas'::regclass""")
        texto = str((definicao or {}).get("definicao") or "")
        if texto and "PARCELA" not in texto:
            bd.escrever("ALTER TABLE cb_cobrancas DROP CONSTRAINT cb_cobrancas_banco_check")
            bd.escrever(
                """ALTER TABLE cb_cobrancas ADD CONSTRAINT cb_cobrancas_banco_check
                   CHECK (banco IN ('INTER', 'UNICRED', 'PARCELA'))""")
        # ENCERRADA (03/12/2026): a tabela antiga não aceita a situação nova.
        definicao = bd.um(
            """SELECT pg_get_constraintdef(oid) AS definicao
                 FROM pg_constraint
                WHERE conname = 'cb_cobrancas_situacao_check'
                  AND conrelid = 'cb_cobrancas'::regclass""")
        texto = str((definicao or {}).get("definicao") or "")
        if texto and "ENCERRADA" not in texto:
            bd.escrever("ALTER TABLE cb_cobrancas DROP CONSTRAINT cb_cobrancas_situacao_check")
            bd.escrever(
                """ALTER TABLE cb_cobrancas ADD CONSTRAINT cb_cobrancas_situacao_check
                   CHECK (situacao IN ('A_EMITIR', 'EMITINDO', 'ABERTA', 'RECEBIDA', 'LANCADA',
                                       'FALHOU', 'CANCELADA', 'BAIXADA', 'ENCERRADA'))""")


# ------------------------------------------------------------- auxiliares

def digitos(valor: Any) -> str:
    return re.sub(r"\D", "", str(valor or ""))


def _texto(valor: Any, limite: int = 500) -> str:
    limpo = re.sub(r"[\x00-\x1f\x7f]", " ", str(valor or ""))
    return " ".join(limpo.split())[:limite]


def _carimbo(quando: datetime) -> str:
    return quando.replace(tzinfo=None, microsecond=0).isoformat(timespec="seconds")


def _data(valor: Any, rotulo: str) -> str:
    texto = str(valor or "").strip()[:10]
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as erro:
        raise CobrancaError(f"{rotulo} não é uma data válida (AAAA-MM-DD).") from erro


def _evento(bd, cobranca_id: int, operacao: str, resultado: str, mensagem: str,
            usuario: str, quando: str) -> None:
    bd.escrever(
        """INSERT INTO cb_eventos (cobranca_id, quando, operacao, resultado, mensagem, usuario)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (int(cobranca_id), quando, operacao, resultado, _texto(mensagem, 1000), usuario or ""))


def cobranca(con, cobranca_id: int) -> dict | None:
    return banco(con).um("SELECT * FROM cb_cobrancas WHERE id = %s", (int(cobranca_id),))


def eventos(con, cobranca_id: int) -> list[dict]:
    return banco(con).ler("SELECT * FROM cb_eventos WHERE cobranca_id = %s ORDER BY id",
                          (int(cobranca_id),))


def centavos_do_banco(valor: Any) -> int | None:
    """«1234.56» ou 1234.56 (os dois bancos falam com PONTO decimal) → centavos.

    Não é `caixa_schema.centavos`, que lê à brasileira: lá «1.234» é mil
    duzentos e trinta e quatro reais, aqui é um real e vinte e três. O Inter
    declara `valorTotalRecebido` como texto «^\\d{1,10}\\.\\d{2}$» e o exemplo
    dele o traz como número — as duas formas chegam.
    """
    from decimal import Decimal, InvalidOperation
    if valor is None or valor == "":
        return None
    try:
        return int((Decimal(str(valor).strip()) * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        return None


def linhas_da_mensagem(texto: Any, *, largura: int, maximo: int) -> list[str]:
    """A mensagem do boleto em linhas do tamanho que o banco aceita. Só calcula.

    Inter: cinco linhas de 78; Unicred: seis de 80. Quebra na palavra; o que
    não cabe fica de fora, e a tela mostra o limite.
    """
    import textwrap
    return textwrap.wrap(_texto(texto, largura * maximo), width=largura)[:maximo]


def endereco(c: Mapping[str, Any]) -> dict:
    try:
        lido = json.loads(c.get("pagador_endereco") or "{}")
    except ValueError:
        return {}
    return lido if isinstance(lido, dict) else {}


# ---------------------------------------------------------- a configuração

def configuracao(con) -> dict[str, str]:
    """O que está gravado, sobre o padrão. Só LÊ."""
    gravado = {r["key"]: r["value"] for r in banco(con).ler(
        "SELECT key, value FROM settings WHERE key = ANY(%s) ORDER BY key", (list(PADRAO),))}
    return {k: (gravado.get(k) if gravado.get(k) is not None else v) for k, v in PADRAO.items()}


def gravar_configuracao(con, valores: Mapping[str, Any]) -> dict[str, tuple[str, str]]:
    """Grava a configuração (só ADMIN, na rota). ESCREVE. Devolve o que mudou."""
    novo = {k: _texto(valores.get(k, PADRAO[k]), 200) for k in PADRAO}
    novo["cobranca_ligada"] = "1" if str(valores.get("cobranca_ligada") or "") in ("1", "on") else "0"
    if novo["cobranca_banco"] not in BANCOS:
        raise CobrancaError("Banco desconhecido.")
    if novo["cobranca_ambiente"] not in AMBIENTES:
        raise CobrancaError("Ambiente desconhecido.")
    for chave, maximo in (("cobranca_dias_vencimento", 365), ("cobranca_dias_apos_vencimento", 60)):
        if not novo[chave].isdigit() or int(novo[chave]) > maximo:
            raise CobrancaError(f"{ROTULOS[chave]}: informe um número de 0 a {maximo}.")
    bd = banco(con)
    antes = configuracao(bd)
    mudou = {k: (antes[k], v) for k, v in novo.items() if antes[k] != v}
    for chave, valor in novo.items():
        bd.escrever("INSERT INTO settings (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", (chave, valor))
    return mudou


# ------------------------------------------------------- o que se cobra

def a_pagar_do_protocolo(con, protocolo_id: int) -> dict:
    """O protocolo e quanto dele falta pagar. Só LÊ.

    A soma é dos itens AINDA NÃO QUITADOS e não gratuitos, menos o saldo dos
    depósitos prévios do protocolo — e é SUGESTÃO: quem emite confere. Um
    boleto do valor errado é o cliente pagando o que não deve, e a recusa do
    caixa só chega quando ele voltar.
    """
    bd = banco(con)
    p = bd.um("SELECT * FROM cx_protocolos WHERE id = %s", (int(protocolo_id),))
    if not p:
        raise CobrancaError(f"Protocolo {protocolo_id} não encontrado.")
    itens = bd.ler(
        """SELECT id, valor_total FROM cx_protocolo_atos
            WHERE protocolo_id = %s AND coalesce(quitado, 0) = 0
              AND coalesce(gratuito, 0) = 0""", (int(protocolo_id),))
    # O ITEM COM PARTE JÁ PAGA (F005): o que um depósito já pagou dele — e o
    # estorno da outra parte deixou contado — não se cobra de novo.
    import caixa_depositos as DEP
    pagos = DEP.pago_dos_itens(bd, [i["id"] for i in itens])
    devido = sum(max(0, centavos(i["valor_total"] or "0") - pagos.get(int(i["id"]), 0))
                 for i in itens)
    saldo = 0
    if bd.tem_tabela("cx_depositos"):
        saldo = sum(centavos(r["saldo"] or "0") for r in bd.ler(
            "SELECT saldo FROM cx_depositos WHERE protocolo_id = %s", (int(protocolo_id),)))
    abertas = bd.ler(
        "SELECT id, situacao, valor FROM cb_cobrancas WHERE protocolo_id = %s "
        "AND situacao = ANY(%s) ORDER BY id",
        (int(protocolo_id), [A_EMITIR, EMITINDO, ABERTA, RECEBIDA]))
    return {"protocolo": p, "itens": len(itens), "devido": devido, "saldo_depositos": saldo,
            "sugerido": max(0, devido - saldo), "cobrancas_abertas": abertas}


def conferir_pagador(pagador: Mapping[str, Any]) -> dict:
    """O pagador como os dois bancos aceitam. Só calcula. Recusa o que não sairia.

    Os dois exigem nome, documento, endereço, cidade, UF e CEP (Inter:
    `PagadorBase.required`; Unicred: «Obrigatório: Sim» no dicionário). Os
    tamanhos são o MENOR dos dois, para que a mesma cobrança sirva aos dois.
    """
    doc = digitos(pagador.get("documento"))
    if cpf_cnpj.documento_valido(doc) is not True:
        raise CobrancaError("O CPF ou CNPJ do pagador não confere. O banco recusa boleto "
                            "sem documento válido.")
    nome = _texto(pagador.get("nome"), 40)
    if not nome:
        raise CobrancaError("Informe o nome do pagador.")
    end = {
        "logradouro": _texto(pagador.get("logradouro"), 60),
        "numero": _texto(pagador.get("numero"), 5),
        "complemento": _texto(pagador.get("complemento"), 30),
        "bairro": _texto(pagador.get("bairro"), 40),
        "cidade": _texto(pagador.get("cidade"), 50),
        "uf": _texto(pagador.get("uf"), 2).upper(),
        "cep": digitos(pagador.get("cep")),
    }
    faltam = [r for k, r in (("logradouro", "endereço"), ("cidade", "cidade"), ("uf", "UF"))
              if not end[k]]
    if faltam:
        raise CobrancaError("Falta no endereço do pagador: " + ", ".join(faltam) +
                            ". O boleto registrado exige o endereço.")
    if end["uf"] not in UFS:
        raise CobrancaError(f"UF «{end['uf']}» não existe.")
    if len(end["cep"]) != 8:
        raise CobrancaError("O CEP do pagador tem de ter 8 dígitos.")
    email = _texto(pagador.get("email"), 50)
    if email and not re.fullmatch(r"[A-Za-z0-9._-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", email):
        # A Unicred só aceita ponto, arroba, hífen e sublinhado (dicionário da emissão).
        raise CobrancaError("O e-mail do pagador não está num formato que o banco aceita.")
    return {"nome": nome, "documento": doc, "email": email, "endereco": end,
            "tipo": "FISICA" if len(doc) == 11 else "JURIDICA"}


FORMAS_NA_MAQUINA = ("PIX", "CREDITO", "DEBITO")
FORMAS_DE_DENTRO = frozenset({"GRATUITO", "DEPOSITO_PREVIO", "PG_ONR",
                              "PG_CRC"})
#: O DINHEIRO SE RECEBE DIRETO (titular, 22/12/2026): entra por fora da
#: instituição, mas não pede a afirmação nem a ciência. O controle dele é o
#: lançamento do caixa e a contagem do fechamento.
FORMAS_SEM_DECLARACAO = frozenset({"DINHEIRO"})
CIENCIA_DO_POR_FORA = (
    "Os próximos pagamentos serão recebidos dentro do sistema, "
    "nas formas que ele oferece."
)


def instituicao_ligada(cfg: Mapping[str, Any]) -> str:
    """O nome da instituição de pagamento, se a emissão está ligada. Senão, vazio."""
    if str(cfg.get("cobranca_ligada") or "") != "1":
        return ""
    return BANCOS.get(str(cfg.get("cobranca_banco") or ""), "")


def conferir_pagamento_por_fora(forma: str, cfg: Mapping[str, Any], *,
                                afirmo: Any, afirmacao: Any,
                                ciencia: Any) -> dict | None:
    """Recusa quitar por fora sem a afirmação e a ciência. Só calcula.

    Gratuito e depósito prévio não são dinheiro novo por fora. O dinheiro em
    espécie não pede declaração (`FORMAS_SEM_DECLARACAO`). Sem instituição
    ligada, o balcão quita como antes.
    """
    import afirmacoes_expressas as AFX
    instituicao = instituicao_ligada(cfg)
    if not instituicao:
        return None
    if str(forma or "").strip().upper() in FORMAS_DE_DENTRO | FORMAS_SEM_DECLARACAO:
        return None
    try:
        texto = AFX.validar(
            afirmo, afirmacao,
            por_que=f"Pagamento por fora de {instituicao}.")
    except AFX.AfirmacaoError as erro:
        raise CobrancaError(str(erro)) from erro
    if not ciencia:
        raise CobrancaError("Marque a ciência: " + CIENCIA_DO_POR_FORA)
    return {"afirmacao": texto, "instituicao": instituicao,
            "ciencia": CIENCIA_DO_POR_FORA}


def cadastrar(con, *, agora: datetime, por: str, banco_codigo: str, ambiente: str,
              protocolo_id: int | None, valor_centavos: int, vencimento: Any,
              pagador: Mapping[str, Any], mensagem: str = "",
              dias_apos_vencimento: int = 0, forma_pedida: str = "",
              repetir_motivo: str = "", repetir_ciencia: bool = False) -> int:
    """Cadastra a cobrança A_EMITIR. ESCREVE. Não fala com o banco.

    A COBRANÇA REPETIDA PEDE MOTIVO (30/11/2026). Com outra do mesmo protocolo
    e valor ainda a emitir, emitindo ou aberta, o balcão emitia a segunda
    sem perceber, e as duas disputavam o mesmo pagamento. Recusa com a lista
    delas (`CobrancaRepetida`); repete com o motivo e a ciência de quem emite.
    A que falhou, foi cancelada ou baixada não barra.
    """
    if banco_codigo not in BANCOS:
        raise CobrancaError("Banco desconhecido.")
    if ambiente not in AMBIENTES:
        raise CobrancaError("Ambiente desconhecido.")
    valor = int(valor_centavos or 0)
    if valor < MINIMO[banco_codigo]:
        raise CobrancaError(f"O {BANCOS[banco_codigo]} não emite boleto abaixo de "
                            f"R$ {reais(MINIMO[banco_codigo])}.")
    venc = _data(vencimento, "O vencimento")
    if venc < agora.date().isoformat():
        raise CobrancaError("O vencimento não pode ser anterior a hoje: os dois bancos recusam.")
    if not 0 <= int(dias_apos_vencimento) <= 60:
        raise CobrancaError("Os dias para pagar depois do vencimento vão de 0 a 60.")
    forma = str(forma_pedida or "").strip().upper()
    if forma and forma not in (*FORMAS_NA_MAQUINA, "BOLETO"):
        raise CobrancaError("A forma é Pix, crédito ou débito na maquininha, ou boleto.")
    p = conferir_pagador(pagador)
    bd = banco(con)
    if protocolo_id is not None and not bd.um("SELECT id FROM cx_protocolos WHERE id = %s",
                                              (int(protocolo_id),)):
        raise CobrancaError(f"Protocolo {protocolo_id} não encontrado.")
    repetida = ""
    if protocolo_id is not None:
        # Duas abas no mesmo minuto não passam as duas pela conferência.
        bd.travar(f"cobranca.cadastro:{int(protocolo_id)}")
        outras = bd.ler(
            """SELECT id, seu_numero, situacao, forma_pedida, criada_em FROM cb_cobrancas
                WHERE protocolo_id = %s AND valor = %s AND situacao = ANY(%s)
                ORDER BY id""", (int(protocolo_id), valor, [A_EMITIR, EMITINDO, ABERTA]))
        if outras:
            motivo = _texto(repetir_motivo, 300)
            nomes = ", ".join(str(o["seu_numero"] or o["id"]) for o in outras)
            if len(motivo) < MOTIVO_MINIMO or not repetir_ciencia:
                raise CobrancaRepetida(
                    f"Este protocolo já tem cobrança em aberto com o mesmo valor ({nomes}). "
                    "Se o cliente já pagou, ela se confirma sozinha. Para emitir outra, "
                    "escreva o motivo (por exemplo, a maquininha recusou ou o cliente "
                    "trocou a forma) e marque a ciência; ou cancele a anterior.", outras)
            repetida = f"; repete {nomes}: {motivo}"
    quando = _carimbo(agora)
    novo = bd.escrever(
        """INSERT INTO cb_cobrancas
           (banco, ambiente, situacao, protocolo_id, valor, vencimento,
            dias_apos_vencimento, pagador_nome, pagador_documento, pagador_email,
            pagador_endereco, mensagem, criada_em, criada_por, forma_pedida)
           VALUES (%s,%s,'A_EMITIR',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (banco_codigo, ambiente, protocolo_id, valor, venc, int(dias_apos_vencimento),
         p["nome"], p["documento"], p["email"],
         json.dumps(p["endereco"], ensure_ascii=False), _texto(mensagem, 400), quando, por,
         forma))
    cid = int(novo[0]["id"])
    # O SEU NÚMERO É O NÚMERO DESTA LINHA, e não o do protocolo: um protocolo
    # pode ter um segundo boleto depois de o primeiro vencer, e os dois bancos
    # usam o seu número para recusar duplicata. «CG» diz de onde veio quando
    # aparece no extrato do banco.
    bd.escrever("UPDATE cb_cobrancas SET seu_numero = %s WHERE id = %s",
                (f"CG{cid}"[:LIMITE_SEU_NUMERO], cid))
    _evento(bd, cid, "CADASTRAR", "OK", f"R$ {reais(valor)}, vencimento {venc}{repetida}",
            por, quando)
    return cid


# ------------------------------------------------- o que o banco respondeu

def marcar_emitindo(con, cobranca_id: int, *, por: str, agora: datetime) -> dict:
    """Prende a linha e marca EMITINDO ANTES da rede. ESCREVE. Devolve a cobrança.

    É a ordem de `despesas_inter.pagar`: se a resposta do banco se perder, a
    linha diz que foi enviada, e a próxima rodada PROCURA antes de reenviar.
    """
    bd = banco(con)
    bd._escrita()
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    if c["situacao"] != A_EMITIR:
        raise CobrancaError(f"Esta cobrança está «{SITUACOES[c['situacao']]}»: só se emite "
                            f"a que está a emitir.")
    quando = _carimbo(agora)
    bd.escrever("UPDATE cb_cobrancas SET situacao = 'EMITINDO', enviada_em = %s, erro = '' "
                "WHERE id = %s", (quando, int(cobranca_id)))
    _evento(bd, int(cobranca_id), "EMITIR", "ENVIADA", "", por, quando)
    return {**c, "situacao": EMITINDO, "enviada_em": quando}


def gravar_resposta(con, cobranca_id: int, r: Mapping[str, Any], *, por: str,
                    agora: datetime, operacao: str = "CONSULTAR") -> str:
    """Grava o que o adaptador leu do banco. ESCREVE. Devolve a situação nova.

    `r` é a forma COMUM dos dois adaptadores: situacao (uma das nossas),
    banco_id, nosso_numero, linha_digitavel, codigo_barras, pix_copia_e_cola,
    banco_status, banco_motivo, valor_recebido, data_pagamento, forma_recebida.
    Campo ausente não apaga o que já se sabia — a Unicred só manda a linha
    digitável depois do registro na CIP, e uma consulta anterior não a tem.
    """
    bd = banco(con)
    bd._escrita()
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    nova = str(r.get("situacao") or c["situacao"])
    if nova not in SITUACOES:
        nova = c["situacao"]
    # O QUE JÁ FOI LANÇADO OU CANCELADO AQUI NÃO VOLTA POR CONSULTA. O banco
    # pode demorar a refletir o cancelamento, e a consulta seguinte ressuscitaria
    # a cobrança; o depósito lançado é fato do caixa. A ENCERRADA também não:
    # o dinheiro dela já está no caixa por outro registro.
    if c["situacao"] in (LANCADA, CANCELADA, ENCERRADA) and nova != c["situacao"]:
        nova = c["situacao"]
    if c["situacao"] == RECEBIDA and nova in (A_EMITIR, EMITINDO, ABERTA, FALHOU):
        nova = RECEBIDA
    # O PAGAMENTO QUE NÃO É DESTA COBRANÇA NÃO A DÁ POR PAGA (30/11/2026). Só
    # na passagem a RECEBIDA: a que já foi gravada assim não muda por consulta.
    if nova == RECEBIDA and c["situacao"] != RECEBIDA:
        frase = _venda_de_outra(bd, c, r) or _outra_aberta_igual(bd, c, r)
        if frase:
            return _recusar_a_venda(bd, c, frase, por=por, agora=agora)
    campos = {"situacao": nova, "consultada_em": _carimbo(agora)}
    # EVIDENCIA (HOTFIX-2026-11-12-COBRANCA-BAIXADA): o resumo da resposta da Parcela, sem
    # token, link, pagador ou credencial, na primeira consulta e a cada mudanca de situacao.
    evidencia = r.get("_evidencia")
    if evidencia and (nova != c["situacao"] or not bd.um(
            "SELECT 1 AS x FROM cb_eventos WHERE cobranca_id = %s AND operacao = 'RESPOSTA_BANCO' LIMIT 1",
            (int(cobranca_id),))):
        _evento(bd, int(cobranca_id), "RESPOSTA_BANCO", nova, evidencia, por, _carimbo(agora))
    for k in ("banco_id", "banco_pagamento_id", "nosso_numero", "linha_digitavel", "codigo_barras",
              "pix_copia_e_cola", "banco_status", "banco_motivo", "data_pagamento",
              "forma_recebida", "link_pagamento"):
        if r.get(k):
            campos[k] = _texto(r[k], 1000 if k == "link_pagamento" else 600)
    if r.get("valor_recebido") is not None:
        campos["valor_recebido"] = int(r["valor_recebido"])
    if r.get("erro"):
        campos["erro"] = _texto(r["erro"], 600)
    sets = ", ".join(f"{k} = %s" for k in campos)
    bd.escrever(f"UPDATE cb_cobrancas SET {sets} WHERE id = %s",
                (*campos.values(), int(cobranca_id)))
    if nova != c["situacao"] or operacao != "CONSULTAR":
        _evento(bd, int(cobranca_id), operacao, nova,
                r.get("erro") or r.get("banco_motivo") or r.get("banco_status") or "",
                por, _carimbo(agora))
    # Confirmação bancária entra no caixa próprio, sem depender de gaveta humana.
    if nova == RECEBIDA and not c["deposito_id"] and entrar_no_caixa_geral(
            con, cobranca_id, por=por, agora=agora):
        nova = LANCADA
    return nova


def _venda_de_outra(bd, c: Mapping[str, Any], r: Mapping[str, Any]) -> str:
    """A frase de recusa, se a venda lida já está noutra cobrança. Só LÊ.

    Prende a venda até o fim da transação: a rodada da maquininha e a de meia
    hora, ao mesmo tempo, não a dão às duas cobranças."""
    referencia = str(r.get("banco_pagamento_id") or "").strip() or None
    na_maquina = str(r.get("banco_id") or "").strip()
    na_maquina = na_maquina if na_maquina.startswith("pos:") else None
    if not referencia and not na_maquina:
        return ""
    bd.travar(f"cobranca.venda:{c['banco']}:{c['ambiente']}:{referencia or na_maquina}")
    outra = bd.um(
        """SELECT id, seu_numero FROM cb_cobrancas
            WHERE id <> %s AND banco = %s AND ambiente = %s
              AND (banco_pagamento_id = %s
                   OR (banco_id = %s AND situacao = ANY(%s)))
            ORDER BY id LIMIT 1""",
        (int(c["id"]), c["banco"], c["ambiente"], referencia, na_maquina,
         [RECEBIDA, LANCADA]))
    if not outra:
        return ""
    return (f"Pagamento não aceito: a venda {referencia or na_maquina[4:]} já está na "
            f"cobrança {outra['seu_numero'] or outra['id']}. Esta continua aberta. "
            "Confira a via ou a tela da maquininha antes de dar por pago.")


def _outra_aberta_igual(bd, c: Mapping[str, Any], r: Mapping[str, Any]) -> str:
    """A frase de recusa, se a venda veio do dia e do valor e outra cobrança
    aberta, de outro protocolo, também poderia ser a dona dela. Só LÊ.

    Pelo service_id a venda é desta cobrança; pelo dia e valor, não se sabe.
    Com duas candidatas, não se escolhe: as duas ficam abertas."""
    if not r.get(ACHADA_POR_DIA_E_VALOR):
        return ""
    filtro, parametros = "", []
    if c.get("protocolo_id") is not None:
        filtro = "AND (protocolo_id IS NULL OR protocolo_id <> %s)"
        parametros = [int(c["protocolo_id"])]
    outras = bd.ler(
        f"""SELECT id, seu_numero, criada_em FROM cb_cobrancas
             WHERE id <> %s AND banco = %s AND ambiente = %s AND situacao = ANY(%s)
               AND forma_pedida = %s AND valor = %s AND substr(criada_em, 1, 10) = %s
               {filtro}
             ORDER BY id""",
        (int(c["id"]), c["banco"], c["ambiente"], list(EM_ABERTO),
         str(c.get("forma_pedida") or ""), int(c["valor"]),
         str(c.get("criada_em") or "")[:10], *parametros))
    hora = str(r.get(HORA_DA_VENDA) or "")
    if hora:
        try:
            limite = _carimbo(datetime.fromisoformat(hora) + FOLGA_DO_RELOGIO)
        except ValueError:
            limite = ""
        # A cobrança criada depois da venda não pode ser a dona dela.
        if limite:
            outras = [o for o in outras if str(o["criada_em"] or "") <= limite]
    if not outras:
        return ""
    nomes = ", ".join(str(o["seu_numero"] or o["id"]) for o in outras)
    return ("Pagamento não aceito: a venda foi achada só pelo dia e pelo valor, e há "
            f"outra cobrança aberta igual, de outro protocolo ({nomes}). Nenhuma foi "
            "dada por paga. Confira a via ou a tela da maquininha.")


def _recusar_a_venda(bd, c: Mapping[str, Any], frase: str, *, por: str,
                     agora: datetime) -> str:
    """A cobrança fica onde estava, sem a venda, com o aviso na ficha. ESCREVE.

    Não grava venda, valor, data nem forma: a próxima consulta procura de
    novo. O evento sai uma vez por motivo, e não a cada rodada."""
    situacao = ABERTA if c["situacao"] == EMITINDO else c["situacao"]
    quando = _carimbo(agora)
    bd.escrever("""UPDATE cb_cobrancas SET situacao = %s, consultada_em = %s,
                       banco_status = %s, banco_motivo = %s WHERE id = %s""",
                (situacao, quando, CONFERIR_A_VIA, _texto(frase, 600), int(c["id"])))
    ultimo = bd.um("""SELECT mensagem FROM cb_eventos
                       WHERE cobranca_id = %s AND operacao = 'CONFERIR_VENDA'
                       ORDER BY id DESC LIMIT 1""", (int(c["id"]),))
    if not ultimo or ultimo["mensagem"] != _texto(frase, 1000):
        _evento(bd, int(c["id"]), "CONFERIR_VENDA", "RECUSADA", frase, por, quando)
    return situacao


def em_espera(c: Mapping[str, Any], agora: datetime) -> bool:
    """A cobrança enviada ainda está no prazo de aparecer no banco?"""
    try:
        enviada = datetime.fromisoformat(str(c.get("enviada_em") or ""))
    except ValueError:
        return False
    return agora.replace(tzinfo=None) - enviada < PRAZO_DE_ESPERA


# --------------------------------------------------------- o que o balcão faz

def cancelar_local(con, cobranca_id: int, *, por: str, agora: datetime, motivo: str) -> None:
    """Cancela a que NUNCA chegou ao banco (A_EMITIR ou FALHOU). ESCREVE.

    A que está no banco se cancela PELO banco (`cobranca_inter.cancelar` e
    `cobranca_unicred.cancelar`): cancelar só aqui deixaria um boleto vivo,
    que o cliente pagaria e o caixa não acharia.
    """
    motivo = _texto(motivo, 50)
    if len(motivo) < 5:
        raise CobrancaError("Escreva o motivo do cancelamento.")
    bd = banco(con)
    bd._escrita()
    c = bd.um("SELECT situacao FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    if c["situacao"] not in (A_EMITIR, FALHOU):
        raise CobrancaError("Esta cobrança está no banco: o cancelamento vai pelo banco.")
    marcar_cancelada(bd, cobranca_id, por=por, agora=agora, motivo=motivo)


def marcar_cancelada(con, cobranca_id: int, *, por: str, agora: datetime, motivo: str) -> None:
    bd = banco(con)
    quando = _carimbo(agora)
    bd.escrever("""UPDATE cb_cobrancas SET situacao = 'CANCELADA', cancelada_em = %s,
                       cancelada_por = %s, motivo_cancelamento = %s WHERE id = %s""",
                (quando, por, _texto(motivo, 200), int(cobranca_id)))
    _evento(bd, int(cobranca_id), "CANCELAR", "OK", motivo, por, quando)


def caixa_aberto(con, operador: str) -> dict | None:
    """O caixa aberto do operador — a mesma pergunta de `caixa_web.caixa_aberto`."""
    return banco(con).um(
        """SELECT * FROM cx_caixas WHERE operador_nome = %s AND situacao = 'ABERTO'
            ORDER BY data DESC LIMIT 1""", (operador,))


#: O caixa da serventia, não o de um escrevente. Pix, boleto e cartão da
#: Parcela entram aqui. Uma linha por dia (`UNIQUE` de data + operador).
OPERADOR_DO_CAIXA_GERAL = "CAIXA GERAL"
OPERADOR_DO_CAIXA_BANCARIO = "CAIXA BANCÁRIO"


def caixa_bancario(con, *, agora: datetime) -> dict:
    """Conta bancária diária da serventia, independente das gavetas humanas.

    Confirmações tardias conservam a data do pagamento no depósito e a data
    do registro no lançamento. Nunca reabre nem altera um caixa já fechado.
    """
    bd = banco(con)
    bd.travar("cobranca.caixa_bancario")
    hoje = agora.date().isoformat()
    bd.escrever("""INSERT INTO cx_caixas (data, operador_nome, aberto_em, situacao)
                    VALUES (%s, %s, %s, 'ABERTO')
                    ON CONFLICT (data, operador_nome) DO NOTHING""",
                (hoje, OPERADOR_DO_CAIXA_BANCARIO, _carimbo(agora)))
    caixa = bd.um("""SELECT * FROM cx_caixas WHERE data = %s AND operador_nome = %s
                      FOR UPDATE""", (hoje, OPERADOR_DO_CAIXA_BANCARIO))
    if caixa["situacao"] != "ABERTO":
        raise CobrancaError("O caixa bancário de hoje já foi fechado. O recebimento fica "
                            "pendente de lançamento, sem reabrir o caixa conferido.")
    return caixa


def caixa_geral_de_hoje(con, hoje: date) -> dict | None:
    """O caixa geral aberto na data `hoje`. O de ontem, ainda aberto, não vale:
    dinheiro de dois dias na mesma gaveta é o que a conferência não fecha."""
    return banco(con).um(
        """SELECT * FROM cx_caixas
            WHERE operador_nome = %s AND situacao = 'ABERTO' AND data = %s
            ORDER BY id DESC LIMIT 1""",
        (OPERADOR_DO_CAIXA_GERAL, hoje.isoformat()))


def _data_do_pagamento(texto: Any, hoje: date) -> date:
    try:
        return date.fromisoformat(str(texto or "")[:10])
    except ValueError:
        return hoje


def _depositar_cobranca(con, c: Mapping[str, Any], *, caixa_id: int, por: str,
                        agora: datetime, valor: int | None = None) -> dict:
    """A cobrança paga vira depósito prévio. Não quita item. ESCREVE.

    `valor` menor que o recebido é o resto da baixa informada parcial: a
    parte já baixada à mão não entra de novo."""
    import caixa_depositos as DEP
    bd = banco(con)
    recebido = int(c["valor_recebido"] or 0)
    valor = recebido if valor is None else int(valor)
    if valor <= 0:
        raise CobrancaError("O banco não informou o valor recebido. Atualize a cobrança antes.")
    forma = str(c["forma_recebida"] or "").upper()
    if forma not in ("PIX", "BOLETO", "CARTAO"):
        forma = "BOLETO"
    hoje = agora.date()
    feito = DEP.criar(
        bd, valor_centavos=valor, depositante=c["pagador_nome"],
        documento=c["pagador_documento"], agora=_carimbo(agora), forma_pagamento=forma,
        caixa_id=int(caixa_id), protocolo_id=c["protocolo_id"],
        observacao=(f"Cobrança {c['seu_numero']} paga no {BANCOS[c['banco']]} em "
                    f"{c['data_pagamento'] or '?'} ({forma.lower()})."
                    + (f" R$ {reais(recebido - valor)} já tinham sido baixados à mão "
                       f"(baixa informada); entra o resto." if valor != recebido else "")),
        hoje=hoje, data_do_deposito=_data_do_pagamento(c.get("data_pagamento"), hoje),
        da_cobranca=True)
    bd.escrever("UPDATE cb_cobrancas SET situacao = 'LANCADA', deposito_id = %s WHERE id = %s",
                (int(feito["id"]), int(c["id"])))
    _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "OK",
            f"depósito prévio {feito['numero']}, R$ {reais(valor)}", por, _carimbo(agora))
    _fechar_tarefas_de_conferir(bd, int(c["id"]), agora=agora,
                                nota=f"A cobrança entrou no caixa como o depósito {feito['numero']}.")
    return feito


def entrar_no_caixa_geral(con, cobranca_id: int, *, por: str, agora: datetime) -> dict | None:
    """Recebimento confirmado entra no caixa bancário, uma única vez.

    Conserva o nome histórico da função para chamadores instalados. Usa o
    depósito nativo e aplica o saldo pelo domínio se o protocolo está pronto
    para lavrar e o valor cobre exatamente os itens pendentes. Sem nova
    entrada, sem selo e sem liberar ato.
    """
    import caixa_depositos as DEP
    from caixa_schema import centavos
    bd = banco(con)
    bd._escrita()
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        return None
    if c["situacao"] != RECEBIDA or c["deposito_id"]:
        return None
    valor = int(c["valor_recebido"] or 0)
    if valor <= 0 or c["forma_recebida"] not in ("PIX", "BOLETO", "CARTAO"):
        return None
    try:
        date.fromisoformat(str(c["data_pagamento"] or "")[:10])
    except ValueError:
        return None
    referencia = c.get("banco_pagamento_id") or c.get("banco_id")
    if not referencia:
        return None
    bd.travar(f"cobranca.recebimento:{c['banco']}:{c['ambiente']}:{referencia}")
    duplicada = bd.um("""SELECT id FROM cb_cobrancas WHERE id <> %s AND banco = %s
                         AND ambiente = %s AND (deposito_id IS NOT NULL OR caixa_lancamentos <> '[]')
                         AND (banco_pagamento_id = %s OR banco_id = %s) LIMIT 1""",
                       (int(c["id"]), c["banco"], c["ambiente"], referencia, c.get("banco_id") or referencia))
    if duplicada:
        _pendente(bd, c, "OUTRA_COBRANCA",
                  "Recebimento já vinculado a outra cobrança. Confira antes de lançar.",
                  por=por, agora=agora)
        return None
    # A BAIXA INFORMADA À MÃO (ajuste do titular, 03/12/2026) é o mesmo
    # pagamento: cobre tudo, compensa sem nova entrada; cobre parte, entra só
    # o resto; passa do recebido, pede conferência. Estornada, já não conta.
    informados = _baixa_informada(bd, c, por=por, agora=agora)
    informado = sum(centavos(l["valor"]) for l in informados)
    if informados and informado == valor:
        _compensar_baixa_informada(bd, c, informados, por=por, agora=agora)
        return None
    if informado > valor:
        _pendente(bd, c, "BAIXA_DIFERENTE",
                  f"A baixa informada à mão soma R$ {reais(informado)} e o banco confirmou "
                  f"R$ {reais(valor)}. Confira os itens baixados: estornada a baixa a mais, "
                  f"a cobrança entra sozinha na rodada seguinte.", por=por, agora=agora,
                  lancamentos=[int(l["id"]) for l in informados])
        return None
    da_baixa = {int(l["id"]) for l in informados}
    manuais = [m for m in recebimentos_manuais(bd, c) if int(m["id"]) not in da_baixa]
    if manuais:
        _pendente(bd, c, "VINCULO",
                  "Há recebimento manual no mesmo protocolo, data e forma. Confira o vínculo "
                  "antes de lançar para não duplicar o dinheiro.", por=por, agora=agora,
                  lancamentos=[int(m["id"]) for m in manuais])
        return None
    itens = DEP.prender_itens_a_pagar(bd, c["protocolo_id"]) if c["protocolo_id"] else []
    if c["protocolo_id"] and not itens:
        # HOTFIX-2026-11-12-COBRANCA-BAIXADA: cobranca reaberta pela consulta nao entra no
        # caixa de protocolo ja quitado sem conferencia (evita dinheiro contado duas vezes).
        proto = bd.um("SELECT situacao FROM cx_protocolos WHERE id = %s", (int(c["protocolo_id"]),))
        if proto and proto["situacao"] == "PAGO":
            quitaram = [int(r["lancamento_id"]) for r in bd.ler(
                """SELECT lancamento_id FROM cx_protocolo_atos
                    WHERE protocolo_id = %s AND lancamento_id IS NOT NULL ORDER BY id""",
                (int(c["protocolo_id"]),))]
            _pendente(bd, c, "QUITADO",
                      "O protocolo já está quitado e não há item a pagar. Confira se este "
                      "recebimento já foi lançado antes de entrar no caixa.", por=por,
                      agora=agora, lancamentos=quitaram)
            return None
    # Falha de contabilização não apaga a confirmação bancária. O savepoint
    # desfaz caixa/depósito/uso juntos e a rodada seguinte retoma RECEBIDA.
    try:
        with bd.ponto_de_retorno("cobranca_entrada_bancaria"):
            caixa = caixa_bancario(bd, agora=agora)
            resto = valor - informado
            feito = _depositar_cobranca(bd, c, caixa_id=int(caixa["id"]), por=por, agora=agora,
                                        valor=resto)
            usos = _aplicar_no_protocolo(bd, c, feito, itens, resto, por=por, agora=agora)
            _lancar_os_usos(bd, c, usos, caixa_id=int(caixa["id"]), agora=agora)
            if informados:
                _compensar_baixa_informada(bd, c, informados, por=por, agora=agora,
                                           deposito=feito)
            return feito
    except CobrancaError as erro:
        _pendente(bd, c, "ERRO", str(erro), por=por, agora=agora)
        return None


def _pronto_para_quitar(bd, protocolo_id: int) -> bool:
    """Confere a marca com o protocolo preso depois dos itens e depósitos."""
    import caixa_protocolo as CXP
    p = bd.um(
        """SELECT pronto_para_lavrar, situacao FROM cx_protocolos
            WHERE id = %s FOR NO KEY UPDATE""", (int(protocolo_id),))
    return bool(p and p["pronto_para_lavrar"] == 1 and not CXP.esta_encerrado(p["situacao"]))


def _aplicar_no_protocolo(bd, c: Mapping[str, Any], feito: Mapping[str, Any],
                          itens: list[dict], valor: int, *, por: str,
                          agora: datetime) -> dict[int, int]:
    """O recebimento quita os itens do protocolo quando a conta fecha. ESCREVE.

    DUAS CONTAS FECHAM, E SÓ ELAS. A de sempre: o recebido é exatamente o
    que falta dos itens. E a do pagamento dividido (F005, opção b do
    oficial): o recebido MAIS o saldo dos outros depósitos do protocolo — a
    parte que o cliente deixou em dinheiro ou Pix — é exatamente o que falta.
    Aí os depósitos se somam no item, um uso por depósito. Fora delas o valor
    fica como saldo do depósito; e, quando falta, o rastro e a ficha dizem
    quanto («parcial: falta R$ X»), em vez de deixar só saldo a conferir.
    """
    import caixa_depositos as DEP
    from caixa_schema import centavos
    usos: dict[int, int] = {}
    # O ITEM DE R$ 0,00 NÃO CALA A CONTA (protocolo 2026.11.59, 09/12/2026).
    # Um item aberto sem valor fazia esta função sair sem quitar e sem dizer
    # nada: três Pix somando ao centavo o protocolo ficaram como saldo. Agora a
    # conta é a dos itens COM valor — o valor completo do protocolo, decisão
    # do titular — e o item sem valor fica à vista, a pagar: ele segura o
    # «PAGO», porque pode ser o preço que ainda não foi calculado.
    itens, sem_valor = itens_que_se_pagam(itens)
    if sem_valor:
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "SEM_VALOR",
                frase_dos_sem_valor(sem_valor), por, _carimbo(agora))
    if not itens:
        return usos
    pagos = DEP.pago_dos_itens(bd, [i["id"] for i in itens])
    devido = sum(max(0, centavos(i.get("valor_total")) - pagos.get(int(i["id"]), 0))
                 for i in itens)
    outros = sum(centavos(d["saldo"]) for d in DEP._depositos_presos(bd, c["protocolo_id"])
                 if int(d["id"]) != int(feito["id"]))
    completo = devido == valor or (outros > 0 and devido == valor + outros)
    if completo and not _pronto_para_quitar(bd, c["protocolo_id"]):
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "AGUARDA_LAVRATURA",
                "O pagamento está em depósito prévio. A quitação automática aguarda "
                "a marcação de Pronto para Lavrar no protocolo.", por, _carimbo(agora))
        return usos
    if devido == valor:
        _somar_os_usos(usos, DEP.quitar_itens_com_o_deposito(
            bd, int(feito["id"]), itens, valor, agora=_carimbo(agora), quem=por))
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "OK",
                "Saldo do recebimento aplicado aos itens, sem nova entrada.", por, _carimbo(agora))
    elif outros and devido == valor + outros:
        motivo = "Quitação do item pela cobrança somada ao depósito do protocolo"
        _somar_os_usos(usos, DEP.quitar_itens_com_o_deposito(
            bd, int(feito["id"]), itens, valor, agora=_carimbo(agora), quem=por,
            motivo=motivo))
        # O que a passada com este depósito não fechou, os outros depósitos do
        # protocolo fecham: a soma de todos é exatamente o que faltava.
        # Só os itens que entraram na conta: o gratuito e o sem valor ficam
        # fora, como ficaram fora do `devido`.
        da_conta = {int(i["id"]) for i in itens}
        for item in DEP.prender_itens_a_pagar(bd, c["protocolo_id"]):
            if int(item["id"]) not in da_conta:
                continue
            _somar_os_usos(usos, [DEP.pagar_item(bd, int(item["id"]), agora=_carimbo(agora),
                                                 quem=por, motivo=motivo)])
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "OK",
                f"Recebimento somado a R$ {reais(outros)} de depósito prévio do "
                f"protocolo: itens quitados, sem nova entrada.", por, _carimbo(agora))
    elif devido > valor + outros:
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "PARCIAL",
                f"parcial: falta R$ {reais(devido - valor - outros)} para quitar os "
                f"itens do protocolo. O valor fica no depósito até a soma fechar.",
                por, _carimbo(agora))
    return usos


def itens_que_se_pagam(itens) -> tuple[list[dict], list[dict]]:
    """Os itens a pagar que entram na conta, e os sem valor. Só separa.

    O gratuito não entra em nenhum dos dois: não se paga, como na sugestão
    da cobrança (`a_pagar_do_protocolo`). O de R$ 0,00 não gratuito não entra
    na conta, mas volta à parte para ser dito — ele é, em geral, a linha do
    ato cujo preço ainda não foi calculado ou que ficou para trás.
    """
    from caixa_schema import centavos
    com_valor, sem_valor = [], []
    for i in itens or ():
        if int(i.get("gratuito") or 0):
            continue
        (com_valor if centavos(i.get("valor_total")) > 0 else sem_valor).append(i)
    return com_valor, sem_valor


def frase_dos_sem_valor(sem_valor) -> str:
    """«2 item(ns) sem valor (16.3, 16.3): …» — o aviso da cobrança e da ficha."""
    codigos = ", ".join(str(i.get("codigo_ato") or i.get("id")) for i in sem_valor)
    return (f"{len(sem_valor)} item(ns) sem valor ({codigos}): calcule o valor ou remova o "
            f"item. Os itens com valor quitam quando o pagamento completo entrar; o "
            f"protocolo só fica pago depois que o item sem valor for resolvido.")


# --------------------------------- a quitação pelo saldo do protocolo (09/12)
#
# «Deixemos a quitação automática para acontecer quando entrar o valor
#  completo do protocolo» — o titular, 09/12/2026, sobre o protocolo
#  2026.11.59 (três Pix da Parcela que somavam o protocolo ao centavo e não
#  quitaram nada).
#
# A cobrança só tentava quitar NO MOMENTO em que entrava. O complemento
# deixado no balcão como depósito prévio, o item sem valor removido depois ou
# a cobrança que entrou antes da versão nunca voltavam a ser olhados: o
# dinheiro ficava parado no depósito, e o protocolo «a pagar». A rodada da
# cobrança agora olha de novo os protocolos com depósito de saldo e quita
# quando — E SÓ QUANDO — o saldo dos depósitos do protocolo é exatamente o que
# falta dos itens com valor. Parte não quita nada (o «parcial» da ficha diz
# quanto falta); a mais também não (pode ser pagamento em dobro, e o oficial
# decide entre devolver e usar).

#: Motivo gravado em cada débito (`cx_deposito_usos.motivo`) da quitação.
MOTIVO_DO_SALDO = "Quitação pelo saldo do protocolo: os depósitos somam o valor completo"


def _protocolos_com_saldo(bd, protocolo_id: Any = None) -> list[int]:
    """Os protocolos de serviço, ainda não pagos, com depósito de saldo. Só LÊ."""
    filtro, params = "", []
    if protocolo_id is not None:
        filtro, params = "AND p.id = %s", [int(protocolo_id)]
    return [int(r["id"]) for r in bd.ler(
        f"""SELECT DISTINCT p.id FROM cx_protocolos p
              JOIN cx_depositos d
                ON d.protocolo_id = p.id
                OR (d.ri_protocolo_id IS NOT NULL AND d.ri_protocolo_id = p.ri_protocolo_id)
             WHERE coalesce(d.encerrado, 0) = 0
               AND coalesce(p.situacao, '') <> 'PAGO'
               AND coalesce(p.tipo, 'SERVICO') = 'SERVICO'
               AND p.pronto_para_lavrar = 1
               AND EXISTS (SELECT 1 FROM cx_protocolo_atos a
                            WHERE a.protocolo_id = p.id AND coalesce(a.quitado, 0) = 0)
               {filtro}
             ORDER BY p.id""", params)]


def _porque_nao_quitar(bd, protocolo_id: int) -> str | None:
    """O que manda deixar o protocolo para o balcão. None se nada. Só LÊ.

    - ENCERRADO (entregue, cancelado): não se move.
    - COBRANÇA RECEBIDA E AINDA FORA DO CAIXA: ela entra antes — e, se ficou
      presa (vínculo, baixa diferente), há o que conferir.
    - ESTORNO DE PARTE NO PROTOCOLO: quem estornou vai devolver ou decidir;
      quitar de novo sozinho desfaria o estorno.
    """
    import caixa_protocolo as CXP
    p = bd.um("SELECT situacao FROM cx_protocolos WHERE id = %s", (int(protocolo_id),))
    if not p or CXP.esta_encerrado(p["situacao"]):
        return "encerrado"
    if bd.valor(
            """SELECT count(*) FROM cb_cobrancas
                WHERE protocolo_id = %s AND situacao = %s AND deposito_id IS NULL""",
            (int(protocolo_id), RECEBIDA)):
        return "cobrança recebida fora do caixa"
    if bd.valor(
            """SELECT count(*) FROM cx_deposito_usos u
                WHERE u.valor_centavos < 0
                  AND (u.protocolo_id = %s OR u.item_id IN
                       (SELECT a.id FROM cx_protocolo_atos a WHERE a.protocolo_id = %s))""",
            (int(protocolo_id), int(protocolo_id))):
        return "estorno de parte"
    return None


def _lancar_os_usos_do_saldo(bd, protocolo_id: int, usos: Mapping[int, int], *,
                             caixa_id: int, agora: datetime) -> list[int]:
    """O lançamento «Uso do depósito prévio nº <id>» de cada depósito. ESCREVE.

    O mesmo de `_lancar_os_usos` (é ele que reconhece a receita no mês), com a
    chave do protocolo e do momento: a quitação pelo saldo não tem cobrança.
    """
    numero = bd.valor("SELECT numero FROM cx_protocolos WHERE id = %s", (int(protocolo_id),))
    feitos = []
    for deposito_id, valor in sorted(usos.items()):
        if valor <= 0:
            continue
        quem_pagou = bd.valor("SELECT depositante FROM cx_depositos WHERE id = %s",
                              (int(deposito_id),))
        novo = bd.escrever(
            """INSERT INTO cx_lancamentos
               (caixa_id, protocolo_id, data, hora, natureza, sentido,
                forma_pagamento, descricao, pagador, valor, origem, origem_chave,
                criado_em)
               VALUES (%s,%s,%s,%s, 'RECEBIMENTO','ENTRADA', 'DEPOSITO_PREVIO',
                       %s,%s,%s, 'COBRANCA', %s, %s)
               RETURNING id""",
            (int(caixa_id), int(protocolo_id), agora.date().isoformat(),
             agora.strftime("%H:%M"),
             f"Uso do depósito prévio nº {int(deposito_id)}"
             + (f" no protocolo {numero}" if numero else ""),
             quem_pagou, reais(valor),
             f"cx_protocolos:{int(protocolo_id)}:saldo:{int(deposito_id)}:{_carimbo(agora)}",
             _carimbo(agora)))
        feitos.append(int(novo[0]["id"]))
    return feitos


def quitar_pelo_saldo(con, *, por: str, agora: datetime,
                      protocolo_id: Any = None) -> list[dict]:
    """Quita os protocolos cujo saldo de depósitos é o valor completo. ESCREVE.

    Para cada protocolo de serviço não pago com depósito de saldo (ou só o
    `protocolo_id` dado): prende os itens a pagar, depois os depósitos, e
    quita TODOS os itens com valor quando o saldo somado é exatamente o que
    falta deles — com `caixa_depositos.pagar_item`, um débito por depósito
    (a soma do F005) — e lança o uso de cada depósito no caixa bancário.
    Qualquer item que não feche desfaz o protocolo inteiro (savepoint): ou
    quita tudo, ou nada. Devolve um resumo por protocolo quitado.
    """
    import caixa_depositos as DEP
    from caixa_schema import centavos
    bd = banco(con)
    if not (bd.tem_tabela("cx_depositos") and bd.tem_tabela("cx_deposito_usos")
            and bd.tem_tabela("cb_cobrancas")):
        return []
    bd._escrita()
    feitos = []
    for pid in _protocolos_com_saldo(bd, protocolo_id):
        if _porque_nao_quitar(bd, pid):
            continue
        try:
            with bd.ponto_de_retorno("cobranca_quitar_pelo_saldo"):
                # Item → depósito → protocolo: a ordem de `pagar_item` e do
                # «usar», para não haver deadlock com o selo do mesmo protocolo.
                itens, sem_valor = itens_que_se_pagam(DEP.prender_itens_a_pagar(bd, pid))
                if not itens:
                    continue
                pagos = DEP.pago_dos_itens(bd, [i["id"] for i in itens])
                devido = sum(max(0, centavos(i.get("valor_total")) - pagos.get(int(i["id"]), 0))
                             for i in itens)
                saldo = sum(centavos(d["saldo"]) for d in DEP._depositos_presos(bd, pid))
                if devido <= 0 or saldo != devido or not _pronto_para_quitar(bd, pid):
                    continue
                usos: dict[int, int] = {}
                for item in itens:
                    pago = DEP.pagar_item(bd, int(item["id"]), agora=_carimbo(agora),
                                          quem=por, motivo=MOTIVO_DO_SALDO)
                    if not pago:
                        raise CobrancaError(f"O item {item['id']} não fechou com o saldo.")
                    _somar_os_usos(usos, [pago])
                caixa = caixa_bancario(bd, agora=agora)
                _lancar_os_usos_do_saldo(bd, pid, usos, caixa_id=int(caixa["id"]),
                                         agora=agora)
                frase = (f"Os depósitos do protocolo somam o valor completo (R$ {reais(devido)}):"
                         f" {len(itens)} item(ns) quitado(s), sem nova entrada.")
                if sem_valor:
                    frase += " " + frase_dos_sem_valor(sem_valor)
                for c in bd.ler("""SELECT id FROM cb_cobrancas
                                    WHERE protocolo_id = %s AND deposito_id IS NOT NULL
                                    ORDER BY id""", (pid,)):
                    _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "OK", frase, por,
                            _carimbo(agora))
                feitos.append({"protocolo_id": pid, "valor": devido, "itens": len(itens),
                               "sem_valor": len(sem_valor), "usos": usos})
        except (CobrancaError, DEP.DepositoSemSaldo):
            # Caixa bancário fechado ou item que não fechou: nada foi gravado
            # deste protocolo, e a rodada seguinte tenta de novo.
            continue
    return feitos


def falta_do_protocolo(con, c: Mapping[str, Any]) -> int | None:
    """Quanto falta, em centavos, do protocolo da cobrança já lançada. Só LÊ.

    É o «parcial: falta R$ X» da ficha da cobrança (F005). None quando não
    há o que dizer: cobrança sem protocolo, ainda não lançada no caixa, ou
    protocolo sem nada a pagar.
    """
    if not c.get("protocolo_id") or not c.get("deposito_id"):
        return None
    conta = a_pagar_do_protocolo(con, int(c["protocolo_id"]))
    return int(conta["sugerido"]) if conta["itens"] and conta["sugerido"] else None


def recolher_no_caixa_geral(con, *, por: str, agora: datetime) -> list[dict]:
    """Retoma recebimentos confirmados ainda sem entrada. ESCREVE."""
    ids = [int(r["id"]) for r in banco(con).ler(
        """SELECT id FROM cb_cobrancas
            WHERE situacao = %s AND deposito_id IS NULL
            ORDER BY id""", (RECEBIDA,))]
    feitos = []
    for cobranca_id in ids:
        feito = entrar_no_caixa_geral(con, cobranca_id, por=por, agora=agora)
        if feito:
            feitos.append(feito)
    return feitos


# ------------------------------------------- o uso do depósito vira receita
#
# O USO AUTOMÁTICO É RECEITA COMO O USO À MÃO (G020, tarefa 846, 03/12/2026).
# O «usar» da tela do caixa grava, além dos débitos em `cx_deposito_usos`, o
# lançamento «Uso do depósito prévio nº <id>» (RECEBIMENTO, forma
# DEPOSITO_PREVIO): é ele que `gestor_financeiro.apurar_mes` conta como receita
# reconhecida. A cobrança que quitava os itens sozinha gravava só os débitos, e
# a receita desses itens sumia do mês — em novembro/2026 ela só apareceu porque
# alguém cadastrou à mão um depósito em dobro (DP2026.11.5) e o «usou». O Livro
# Diário (carnê-leão) não muda: ele pula esse lançamento e lê os débitos.


def _somar_os_usos(usos: dict[int, int], feitos) -> None:
    """Junta, por depósito, o que os débitos (`caixa_depositos.debitar`) tiraram."""
    for f in feitos or ():
        if not f or f.get("ja_quitado"):
            continue
        for parte in list(f.get("partes") or [f]) + list(f.get("outras_partes") or []):
            chave = int(parte["deposito_id"])
            usos[chave] = usos.get(chave, 0) + int(parte["valor_centavos"] or 0)


def _lancar_os_usos(bd, c: Mapping[str, Any], usos: Mapping[int, int], *, caixa_id: int,
                    agora: datetime) -> list[int]:
    """Um lançamento de uso por depósito que quitou item do protocolo. ESCREVE.

    O mesmo lançamento do «usar» da tela do caixa (`caixa_web`), no caixa
    bancário, com a chave de origem da cobrança: a rodada repetida não lança
    duas vezes (`ux_cx_lanc_origem`)."""
    numero = bd.valor("SELECT numero FROM cx_protocolos WHERE id = %s",
                      (int(c["protocolo_id"]),)) if c.get("protocolo_id") else None
    feitos = []
    for deposito_id, valor in sorted(usos.items()):
        if valor <= 0:
            continue
        novo = bd.escrever(
            """INSERT INTO cx_lancamentos
               (caixa_id, protocolo_id, data, hora, natureza, sentido,
                forma_pagamento, descricao, pagador, valor, origem, origem_chave,
                criado_em)
               VALUES (%s,%s,%s,%s, 'RECEBIMENTO','ENTRADA', 'DEPOSITO_PREVIO',
                       %s,%s,%s, 'COBRANCA', %s, %s)
               RETURNING id""",
            (int(caixa_id), c.get("protocolo_id"), agora.date().isoformat(),
             agora.strftime("%H:%M"),
             f"Uso do depósito prévio nº {int(deposito_id)}"
             + (f" no protocolo {numero}" if numero else ""),
             c.get("pagador_nome"), reais(valor),
             f"cb_cobrancas:{int(c['id'])}:uso:{int(deposito_id)}", _carimbo(agora)))
        feitos.append(int(novo[0]["id"]))
    return feitos


# ------------------------------------- o aviso de conferir: um, e não 2.829
#
# A RODADA DE 30 EM 30 MINUTOS GRAVAVA O MESMO AVISO A CADA VOLTA (G020,
# 03/12/2026): 16.871 eventos «LANCAR_NO_CAIXA | PENDENTE» em 33 cobranças, a
# do CG12 com 1.003, e ninguém foi avisado — o aviso só morava no log. Agora o
# evento sai quando o motivo muda, e o motivo vira UMA tarefa para quem lançou
# o recebimento à mão (ou para o gerente), que nasce uma vez por cobrança e
# motivo e se fecha sozinha quando a cobrança entra no caixa.

ORIGEM_DA_TAREFA = "COBRANCA"
MOTIVOS_DE_CONFERIR = {
    "VINCULO": "há baixa manual do mesmo pagamento",
    "QUITADO": "o protocolo já está quitado",
    "OUTRA_COBRANCA": "o recebimento já está em outra cobrança",
    "ERRO": "o lançamento automático não fechou",
    "BAIXA_DIFERENTE": "a baixa informada não bate com o pago",
}


#: Desde quando a cobrança presa vira tarefa (gravado por `init_cobranca_schema`
#: na instalação da versão). Fora de `PADRAO`: a tela de configuração não o mexe.
CORTE_DAS_TAREFAS = "cobranca_tarefas_desde"


def _corte_das_tarefas(bd) -> str:
    if not bd.tem_tabela("settings"):
        return ""
    return str(bd.valor("SELECT value FROM settings WHERE key = %s",
                        (CORTE_DAS_TAREFAS,)) or "")


def _antes_das_tarefas(bd, c: Mapping[str, Any], corte: str | None = None) -> bool:
    """A cobrança presa é de ANTES da versão das tarefas? Só LÊ.

    «NÃO QUERO 27 TAREFAS» — o titular, 04/12/2026. As 27 cobranças pagas e
    presas fora do caixa na instalação (todas de protocolo já pago) não viram
    tarefa: ficam na consulta da tela «Pix, boleto e cartão»
    (`antigas_a_conferir`). É antiga a paga antes do dia do corte, ou a que já
    tinha o aviso gravado antes dele."""
    corte = _corte_das_tarefas(bd) if corte is None else corte
    if not corte:
        return False
    pago = str(c.get("data_pagamento") or "")[:10]
    if pago and pago < corte[:10]:
        return True
    return bool(bd.um("""SELECT 1 FROM cb_eventos WHERE cobranca_id = %s
                           AND operacao = 'LANCAR_NO_CAIXA' AND quando < %s LIMIT 1""",
                      (int(c["id"]), corte)))


def antigas_a_conferir(con) -> list[dict]:
    """As cobranças pagas e presas fora do caixa desde antes da versão. Só LÊ.

    Não viram tarefa nem aviso (o titular, 04/12/2026): a lista fica para o
    caixa consultar quando quiser, com o último motivo gravado."""
    bd = banco(con)
    if not bd.tem_tabela("cb_cobrancas"):
        return []
    corte = _corte_das_tarefas(bd)
    if not corte:
        return []
    saida = []
    for c in bd.ler("""SELECT c.*, p.numero AS protocolo_numero,
                              (SELECT e.mensagem FROM cb_eventos e
                                WHERE e.cobranca_id = c.id AND e.operacao = 'LANCAR_NO_CAIXA'
                                ORDER BY e.id DESC LIMIT 1) AS motivo
                         FROM cb_cobrancas c
                         LEFT JOIN cx_protocolos p ON p.id = c.protocolo_id
                        WHERE c.situacao = %s AND c.deposito_id IS NULL
                        ORDER BY c.data_pagamento, c.id""", (RECEBIDA,)):
        if _antes_das_tarefas(bd, c, corte):
            saida.append(c)
    return saida


def _referencia_da_tarefa(cobranca_id: int, motivo: str = "") -> str:
    return f"{ORIGEM_DA_TAREFA}:{int(cobranca_id)}:{motivo}"


def _quem_confere(bd, lancamentos: list[int]) -> int | None:
    """Quem lançou à mão (pelo caixa do lançamento) ou, sem ele, o gerente. Só LÊ."""
    if not bd.tem_tabela("users"):
        return None
    if lancamentos:
        dono = bd.um(
            """SELECT u.id FROM cx_lancamentos l
                 JOIN cx_caixas c ON c.id = l.caixa_id
                 JOIN users u ON (u.full_name = c.operador_nome OR u.username = c.operador_nome)
                WHERE l.id = ANY(%s) AND coalesce(u.active, 1) = 1
                ORDER BY l.id LIMIT 1""", (sorted(lancamentos),))
        if dono:
            return int(dono["id"])
    chefe = bd.um("""SELECT id FROM users WHERE coalesce(active, 1) = 1
                       AND role IN ('MANAGER', 'ADMIN')
                     ORDER BY CASE role WHEN 'MANAGER' THEN 0 ELSE 1 END, id LIMIT 1""")
    return int(chefe["id"]) if chefe else None


def _tarefa_de_conferir(bd, c: Mapping[str, Any], motivo: str, frase: str, *,
                        agora: datetime, lancamentos: list[int]) -> int | None:
    """UMA tarefa por cobrança e motivo, em toda a vida da cobrança. ESCREVE."""
    if not bd.tem_tabela("tasks"):
        return None
    ref = _referencia_da_tarefa(int(c["id"]), motivo)
    if bd.um("SELECT id FROM tasks WHERE source_type = %s AND source_ref = %s LIMIT 1",
             (ORIGEM_DA_TAREFA, ref)):
        return None
    numero = bd.valor("SELECT numero FROM cx_protocolos WHERE id = %s",
                      (int(c["protocolo_id"]),)) if c.get("protocolo_id") else None
    valor = reais(int(c.get("valor_recebido") or c.get("valor") or 0))
    titulo = (f"[Cobrança] {c.get('seu_numero') or c['id']}: conferir antes de lançar "
              f"no caixa — {MOTIVOS_DE_CONFERIR.get(motivo, motivo)}")[:200]
    linhas = [
        f"A cobrança {c.get('seu_numero') or c['id']} ({BANCOS.get(c.get('banco'), c.get('banco'))}) "
        f"de R$ {valor}" + (f", do protocolo {numero}," if numero else ",")
        + f" foi paga em {c.get('data_pagamento') or '?'} e NÃO entrou no caixa.",
        f"Motivo: {frase}",
    ]
    if lancamentos:
        linhas.append("Lançamentos a conferir: " + ", ".join(str(i) for i in lancamentos) + ".")
    linhas.append(
        "Se é o mesmo dinheiro, o oficial ou o gerente vincula o recebimento já "
        "lançado na ficha da cobrança, sem nova entrada. Se a baixa manual ou um "
        "depósito prévio cadastrado à mão repetem este pagamento, desfaça o "
        "repetido por estorno. A tarefa se fecha sozinha quando a cobrança entra "
        "no caixa.")
    descricao = "\n".join(linhas)
    dia = agora.date().isoformat()
    quando = _carimbo(agora)
    novo = bd.escrever(
        """INSERT INTO tasks (source_type, source_ref, title, description, sector,
               system_name, priority, status, start_date, due_date,
               assigned_user_id, evidence_required, created_at, updated_at)
           VALUES (%s,%s,%s,%s,'CAIXA','Cobrança','ALTA','ABERTA',%s,%s,%s,0,%s,%s)
           RETURNING id""",
        (ORIGEM_DA_TAREFA, ref, titulo, descricao, dia, dia,
         _quem_confere(bd, lancamentos), quando, quando))
    tarefa_id = int(novo[0]["id"])
    if bd.tem_tabela("task_history"):
        bd.escrever("""INSERT INTO task_history (task_id, ts, user_id, action, new_value, note)
                       VALUES (%s,%s,NULL,'CRIADA','ABERTA',%s)""",
                    (tarefa_id, quando, descricao))
    return tarefa_id


def _pendente(bd, c: Mapping[str, Any], motivo: str, frase: str, *, por: str,
              agora: datetime, lancamentos: list[int] | None = None) -> None:
    """A cobrança paga que não entrou no caixa: um evento por motivo e uma tarefa. ESCREVE.

    O evento se grava quando o último «LANCAR_NO_CAIXA» desta cobrança diz
    outra coisa; a tarefa, uma vez por motivo, só para a cobrança de depois da
    versão (`_antes_das_tarefas`)."""
    ultimo = bd.um("""SELECT mensagem FROM cb_eventos
                       WHERE cobranca_id = %s AND operacao = 'LANCAR_NO_CAIXA'
                       ORDER BY id DESC LIMIT 1""", (int(c["id"]),))
    if not ultimo or ultimo["mensagem"] != _texto(frase, 1000):
        _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "PENDENTE", frase, por, _carimbo(agora))
    if _antes_das_tarefas(bd, c):
        return  # de antes da versão: fica na consulta, sem tarefa
    tarefa = _tarefa_de_conferir(bd, c, motivo, frase, agora=agora,
                                 lancamentos=list(lancamentos or ()))
    if tarefa:
        _evento(bd, int(c["id"]), "AVISAR_CONFERENCIA", "TAREFA",
                f"Tarefa #{tarefa} aberta: {MOTIVOS_DE_CONFERIR.get(motivo, motivo)}.",
                por, _carimbo(agora))


def _fechar_tarefas_de_conferir(bd, cobranca_id: int, *, agora: datetime, nota: str) -> None:
    """A cobrança entrou no caixa: as tarefas de conferir dela se fecham. ESCREVE."""
    if not bd.tem_tabela("tasks"):
        return
    quando = _carimbo(agora)
    for t in bd.ler("""SELECT id, status FROM tasks
                        WHERE source_type = %s AND starts_with(source_ref, %s)
                          AND status NOT IN ('CONCLUIDA', 'CANCELADA') ORDER BY id""",
                    (ORIGEM_DA_TAREFA, _referencia_da_tarefa(cobranca_id))):
        bd.escrever("UPDATE tasks SET status = 'CONCLUIDA', completed_at = %s, updated_at = %s "
                    "WHERE id = %s", (quando, quando, int(t["id"])))
        if bd.tem_tabela("task_history"):
            bd.escrever("""INSERT INTO task_history (task_id, ts, user_id, action, old_value,
                               new_value, note)
                           VALUES (%s,%s,NULL,'ALTEROU_STATUS',%s,'CONCLUIDA',%s)""",
                        (int(t["id"]), quando, t["status"], nota))


# ----------------------------- o mesmo pagamento registrado à mão (G020)
#
# Nos protocolos 2026.11.26, 2026.10.21 e 2026.11.76 o cliente pagou o boleto
# da Parcela, a escrevente deu baixa nos itens como «Boleto» e, minutos depois,
# cadastrou também um depósito prévio do mesmo boleto, pelo valor com a tarifa
# de R$ 1,10. O dinheiro entrou uma vez; a receita de novembro, duas. As duas
# portas manuais agora perguntam à cobrança antes.

#: Situações em que a cobrança ainda vai trazer, ou trouxe, o dinheiro.
VAI_PAGAR = (A_EMITIR, EMITINDO, ABERTA, RECEBIDA)
#: As formas que cada instituição recebe pela cobrança (o «Pix da Parcela»).
FORMAS_DA_COBRANCA = {
    PARCELA: frozenset({"BOLETO", "PIX", "CREDITO", "DEBITO", "CARTAO"}),
    INTER: frozenset({"BOLETO", "PIX"}),
    UNICRED: frozenset({"BOLETO"}),
}
#: Quanto o depósito pode passar do valor da cobrança e ainda ser o mesmo
#: pagamento: a tarifa que a Parcela soma ao boleto e ao Pix (R$ 1,10 em
#: novembro/2026), com folga.
FOLGA_DA_TARIFA = 500
#: O «é outro pagamento» do depósito pede um motivo de ao menos isto.
MOTIVO_DO_OUTRO_PAGAMENTO = 10


def _formas_da(c: Mapping[str, Any]) -> frozenset:
    """As formas que ESTA cobrança recebe. A da maquininha da Parcela («pos:»)
    é Pix ou cartão na máquina, nunca boleto."""
    formas = FORMAS_DA_COBRANCA.get(c.get("banco"), frozenset())
    if str(c.get("banco_id") or "").startswith("pos:"):
        return formas - {"BOLETO"}
    return formas


def ainda_pode_pagar(c: Mapping[str, Any], hoje: date | None = None) -> bool:
    """A cobrança ainda vai trazer, ou trouxe, o dinheiro.

    BAIXADA DA PARCELA CONTA (verificação do #686, 04/12/2026). O link da
    Parcela expira e a cobrança vira BAIXADA, mas o boleto gerado nele segue
    pagável até o vencimento mais os dias de tolerância
    (`baixada_a_reconsultar`). Foi assim no CG12 e no CG14: baixadas em 10/11,
    pagas em 12/11 — e as baixas e os depósitos à mão do incidente foram
    feitos com elas BAIXADA."""
    return c["situacao"] in VAI_PAGAR or baixada_a_reconsultar(c, hoje or date.today())


def _protocolos_do_vinculo(bd, protocolo_id: Any = None, ri_protocolo_id: Any = None) -> list[int]:
    ids = {int(protocolo_id)} if protocolo_id else set()
    if ri_protocolo_id and bd.tem_coluna("cx_protocolos", "ri_protocolo_id"):
        ids |= {int(r["id"]) for r in bd.ler(
            "SELECT id FROM cx_protocolos WHERE ri_protocolo_id = %s ORDER BY id",
            (int(ri_protocolo_id),))}
    return sorted(ids)


def cobrancas_que_pagam(con, protocolo_id: Any = None, *, ri_protocolo_id: Any = None,
                        hoje: date | None = None) -> list[dict]:
    """As cobranças do protocolo cujo dinheiro ainda vem ou ainda não foi usado. Só LÊ.

    A que vai pagar (`ainda_pode_pagar`, com a BAIXADA da Parcela ainda
    pagável) e a lançada cujo depósito ainda tem saldo — esta já é dinheiro do
    protocolo, e quem dá baixa à mão o conta de novo."""
    bd = banco(con)
    ids = _protocolos_do_vinculo(bd, protocolo_id, ri_protocolo_id)
    if not ids or not bd.tem_tabela("cb_cobrancas"):
        return []
    linhas = bd.ler(
        """SELECT c.*, p.numero AS protocolo_numero, d.numero AS deposito_numero,
                  d.saldo AS deposito_saldo, coalesce(d.encerrado, 0) AS deposito_encerrado
             FROM cb_cobrancas c
             LEFT JOIN cx_protocolos p ON p.id = c.protocolo_id
             LEFT JOIN cx_depositos d ON d.id = c.deposito_id
            WHERE c.protocolo_id = ANY(%s) AND c.situacao = ANY(%s)
            ORDER BY c.id""", (ids, [*VAI_PAGAR, BAIXADA, LANCADA]))
    saida = []
    for c in linhas:
        if c["situacao"] == LANCADA:
            if int(c["deposito_encerrado"] or 0) or centavos(c["deposito_saldo"]) <= 0:
                continue
        elif not ainda_pode_pagar(c, hoje):
            continue
        saida.append(c)
    return saida


def _rotulo(c: Mapping[str, Any]) -> str:
    nome = str(BANCOS.get(c.get("banco"), c.get("banco") or "")).split(" (")[0]
    return (f"{c.get('seu_numero') or c['id']} ({nome}, R$ {reais(int(c['valor']))}, "
            f"{SITUACOES.get(c['situacao'], c['situacao']).lower()})")


#: Quanto a casa espera a compensação da baixa informada à mão (ajuste do
#: titular, 03/12/2026). Medido na réplica em 03/12/2026: os 8 boletos da
#: Parcela pagos desde novembro foram confirmados no dia do pagamento (a rodada
#: seguinte, no máximo às 8h do dia seguinte). Dois dias úteis dão folga para
#: o boleto pago à noite, no fim de semana ou com a Parcela fora do ar.
PRAZO_DE_COMPENSACAO_DIAS_UTEIS = 2
#: A marca do item quitado pela baixa informada, ao lado de quem deu a baixa.
AGUARDANDO_COMPENSACAO = "informada, aguardando compensação"


def baixa_manual_da_cobranca(con, protocolo_id: Any, forma: Any, *,
                             hoje: date | None = None) -> list[dict]:
    """As cobranças que a baixa à mão do item informa como pagas. Só LÊ.

    AJUSTE DO TITULAR (03/12/2026): «garanta que seja possível informar
    manualmente que um boleto da parcela foi pago para agilizar a lavratura do
    ato. caso a compensação não confirme, cria aviso vermelho para escrevente e
    admin resolver». A baixa não se recusa: ela fica LIGADA à cobrança
    (`ligar_baixa_informada`), e a cobrança, quando a Parcela confirmar, a
    reconhece como o mesmo pagamento, sem nova entrada nem depósito.

    SÓ O BOLETO SE LIGA (verificação do #686, 04/12/2026). Boleto só existe
    pela cobrança; Pix e cartão também chegam por fora dela (a réplica tem 5
    baixas de crédito e Pix legítimas em protocolo com cobrança aberta), e lá
    a proteção é a de sempre: quando o banco confirma, o recebimento à mão do
    mesmo dia e forma pede o vínculo (`recebimentos_manuais`).

    Com DUAS cobranças de boleto que ainda podem pagar, a baixa se liga às
    duas: a que o banco confirmar a reconhece e solta a outra.

    A única recusa é a do boleto que JÁ entrou como depósito com saldo: ali a
    baixa repetiria dinheiro que está no caixa, e o certo é usar o depósito.
    """
    forma = str(forma or "").strip().upper()
    if not protocolo_id or forma != "BOLETO":
        return []
    cobrancas = [c for c in cobrancas_que_pagam(con, protocolo_id, hoje=hoje)
                 if forma in _formas_da(c)]
    vivas = [c for c in cobrancas if c["situacao"] != LANCADA]
    if cobrancas and not vivas:
        d = cobrancas[0]
        raise CobrancaError(
            f"O pagamento da cobrança {d['seu_numero'] or d['id']} já entrou no caixa como o "
            f"depósito prévio {d['deposito_numero']}, com saldo de R$ {d['deposito_saldo']}. "
            f"Use o depósito para quitar os itens: dar baixa como {forma.lower()} contaria o "
            f"mesmo dinheiro duas vezes.")
    return vivas


def lancamentos_ligados(c: Mapping[str, Any]) -> list[int]:
    try:
        lidos = json.loads(c.get("caixa_lancamentos") or "[]")
    except ValueError:
        return []
    return [int(i) for i in lidos] if isinstance(lidos, list) else []


def ligar_baixa_informada(con, cobranca_id: int, *, lancamento_id: int, item: Mapping[str, Any],
                          por: str, agora: Any) -> None:
    """Liga a baixa à mão à cobrança: «informada, aguardando compensação». ESCREVE.

    Um registro só — o lançamento da baixa —, guardado na cobrança
    (`caixa_lancamentos`) com quem informou e quando (`baixa_informada_*`). O
    item leva a marca na quitação, que a tela do protocolo mostra.
    """
    bd = banco(con)
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    ligados = lancamentos_ligados(c)
    if int(lancamento_id) not in ligados:
        ligados.append(int(lancamento_id))
    quando = str(agora)[:19]
    bd.escrever("""UPDATE cb_cobrancas SET caixa_lancamentos = %s,
                       baixa_informada_em = coalesce(baixa_informada_em, %s),
                       baixa_informada_por = coalesce(baixa_informada_por, %s)
                    WHERE id = %s""",
                (json.dumps(sorted(ligados)), quando, por or "", int(cobranca_id)))
    bd.escrever("UPDATE cx_protocolo_atos SET quitado_por = %s WHERE id = %s",
                (f"{por or 'balcão'} — {c['seu_numero'] or c['id']} {AGUARDANDO_COMPENSACAO}"[:200],
                 int(item["id"])))
    _evento(bd, int(cobranca_id), "BAIXA_INFORMADA", "AGUARDANDO",
            f"Lançamento {lancamento_id} (item {item.get('codigo_ato') or item['id']}, "
            f"R$ {item.get('valor_total')}) informado à mão como pago; aguardando a "
            f"compensação.", por, quando)


def _vivos_ligados(bd, ids: list[int]) -> list[dict]:
    """Os lançamentos de entrada ainda de pé (nem estornados, nem excluídos)."""
    if not ids:
        return []
    return bd.ler("""SELECT id, valor FROM cx_lancamentos WHERE id = ANY(%s)
                       AND coalesce(excluido, 0) = 0 AND coalesce(estornado, 0) = 0
                       AND sentido = 'ENTRADA' ORDER BY id""", (list(ids),))


def _baixa_informada(bd, c: Mapping[str, Any], *, por: str, agora: datetime) -> list[dict]:
    """Os lançamentos vivos da baixa informada desta cobrança. ESCREVE.

    A BAIXA ESTORNADA SE DESFAZ (verificação do #686, 04/12/2026). O aviso
    vermelho manda estornar a baixa que o banco não confirmou; se o cliente
    paga o boleto depois, a cobrança tem de seguir o caminho de sempre
    (depósito e quitação dos itens). Sem lançamento vivo, a ligação sai."""
    ligados = lancamentos_ligados(c)
    if not c.get("baixa_informada_em") or not ligados:
        return []
    vivos = _vivos_ligados(bd, ligados)
    if not vivos:
        bd.escrever("""UPDATE cb_cobrancas SET caixa_lancamentos = '[]',
                           baixa_informada_em = NULL, baixa_informada_por = NULL
                        WHERE id = %s""", (int(c["id"]),))
        _evento(bd, int(c["id"]), "BAIXA_INFORMADA", "DESFEITA",
                f"A baixa informada por {c.get('baixa_informada_por') or '?'} (lançamentos "
                f"{ligados}) foi estornada: o pagamento segue o caminho de sempre.",
                por, _carimbo(agora))
    return vivos


def _compensar_baixa_informada(bd, c: Mapping[str, Any], vivos: list[dict], *, por: str,
                               agora: datetime, deposito: Mapping[str, Any] | None = None) -> None:
    """O banco confirmou a cobrança da baixa informada: é o mesmo pagamento. ESCREVE.

    Sem `deposito`, a baixa cobre todo o recebido: a cobrança fica LANCADA sem
    nova entrada. Com ele, a baixa foi parcial e o resto entrou como depósito.
    Os itens trocam «aguardando compensação» por «compensada», e a outra
    cobrança a que a mesma baixa estava ligada a solta."""
    ids = [int(l["id"]) for l in vivos]
    soma = sum(centavos(l["valor"]) for l in vivos)
    if deposito is None:
        bd.escrever("UPDATE cb_cobrancas SET situacao = 'LANCADA', caixa_lancamentos = %s "
                    "WHERE id = %s", (json.dumps(ids), int(c["id"])))
    else:
        bd.escrever("UPDATE cb_cobrancas SET caixa_lancamentos = %s WHERE id = %s",
                    (json.dumps(ids), int(c["id"])))
    numero = c.get("seu_numero") or c["id"]
    for item in bd.ler("""SELECT id, quitado_por FROM cx_protocolo_atos
                           WHERE lancamento_id = ANY(%s) ORDER BY id""", (ids,)):
        marca = str(item["quitado_por"] or "")
        if AGUARDANDO_COMPENSACAO in marca:
            bd.escrever("UPDATE cx_protocolo_atos SET quitado_por = %s WHERE id = %s",
                        (marca.replace(AGUARDANDO_COMPENSACAO,
                                       f"compensada em {agora:%d/%m/%Y}")[:200], int(item["id"])))
    for outra in bd.ler("""SELECT * FROM cb_cobrancas WHERE id <> %s
                             AND baixa_informada_em IS NOT NULL AND situacao <> %s
                           ORDER BY id FOR UPDATE""", (int(c["id"]), LANCADA)):
        dela = lancamentos_ligados(outra)
        if not set(dela) & set(ids):
            continue
        resto = [i for i in dela if i not in ids]
        bd.escrever("""UPDATE cb_cobrancas SET caixa_lancamentos = %s,
                           baixa_informada_em = CASE WHEN %s THEN baixa_informada_em END,
                           baixa_informada_por = CASE WHEN %s THEN baixa_informada_por END
                        WHERE id = %s""",
                    (json.dumps(resto), bool(resto), bool(resto), int(outra["id"])))
        _evento(bd, int(outra["id"]), "BAIXA_INFORMADA", "SOLTA",
                f"A baixa informada (lançamentos {ids}) era da cobrança {numero}, que o "
                f"banco confirmou.", por, _carimbo(agora))
    _evento(bd, int(c["id"]), "COMPENSAR_BAIXA_INFORMADA", "OK",
            f"A baixa informada em {str(c['baixa_informada_em'])[:16].replace('T', ' ')} "
            f"por {c.get('baixa_informada_por') or '?'} (lançamentos {ids}, "
            f"R$ {reais(soma)}) é este pagamento"
            + (f"; o resto entrou como o depósito {deposito['numero']}." if deposito
               else ": sem nova entrada.")
            + " A tarifa da instituição fica fora do principal.", por, _carimbo(agora))
    _fechar_tarefas_de_conferir(bd, int(c["id"]), agora=agora,
                                nota="A baixa informada foi compensada.")


def _grupos_de_baixa(linhas: list[dict]) -> list[list[dict]]:
    """Junta as cobranças ligadas à mesma baixa (a baixa de boleto com duas
    cobranças que ainda podem pagar se liga às duas)."""
    grupos: list[tuple[set, list]] = []
    for c in linhas:
        ids = set(lancamentos_ligados(c))
        juntos = [g for g in grupos if g[0] & ids]
        novo = (set(ids), [c])
        for g in juntos:
            novo[0].update(g[0])
            novo[1].extend(g[1])
            grupos.remove(g)
        grupos.append(novo)
    return [sorted(g[1], key=lambda c: int(c["id"])) for g in grupos]


def baixas_sem_compensacao(con, hoje: date) -> list[dict]:
    """As baixas informadas à mão que a compensação não confirmou. Só LÊ.

    Cobrança que não pode mais pagar (cancelada, falhou, baixada fora do
    prazo do boleto) ou que, passados `PRAZO_DE_COMPENSACAO_DIAS_UTEIS` da
    baixa, segue sem confirmação. Uma por baixa, mesmo ligada a duas
    cobranças. A RECEBIDA fica de fora: o banco confirmou, e a rodada
    compensa ou pede a conferência. Cada uma com o protocolo, o valor, quem
    informou e quando, os lançamentos e os atos já selados com esse pagamento."""
    from ri_schema import soma_dias_uteis
    bd = banco(con)
    if not bd.tem_tabela("cb_cobrancas") or not bd.tem_coluna("cb_cobrancas",
                                                               "baixa_informada_em"):
        return []
    linhas = bd.ler("""SELECT c.*, p.numero AS protocolo_numero FROM cb_cobrancas c
                         LEFT JOIN cx_protocolos p ON p.id = c.protocolo_id
                        WHERE c.baixa_informada_em IS NOT NULL AND c.situacao <> %s
                        ORDER BY c.id""", (LANCADA,))
    saida = []
    for grupo in _grupos_de_baixa(linhas):
        if any(c["situacao"] == RECEBIDA for c in grupo):
            continue
        try:
            informada = min(date.fromisoformat(str(c["baixa_informada_em"])[:10])
                            for c in grupo)
        except ValueError:
            continue
        limite = soma_dias_uteis(informada, PRAZO_DE_COMPENSACAO_DIAS_UTEIS)
        acabou = not any(ainda_pode_pagar(c, hoje) for c in grupo)
        if not acabou and hoje <= limite:
            continue
        ligados = sorted({i for c in grupo for i in lancamentos_ligados(c)})
        vivos = _vivos_ligados(bd, ligados)
        if not vivos:
            continue  # a baixa já foi desfeita por estorno: não há o que resolver
        atos = []
        if bd.tem_tabela("cx_selo_coberturas"):
            atos = [f"{r['tabela']} {r['ato_id']}" for r in bd.ler(
                """SELECT DISTINCT s.tabela, s.ato_id FROM cx_selo_coberturas s
                     LEFT JOIN cx_protocolo_atos a ON a.id = s.item_id
                    WHERE (s.lancamento_id = ANY(%s) OR a.lancamento_id = ANY(%s))
                      AND s.tabela IS NOT NULL AND s.ato_id IS NOT NULL
                    ORDER BY s.tabela, s.ato_id""", ([int(v["id"]) for v in vivos],) * 2)]
        saida.append({"cobranca": grupo[0], "cobrancas": grupo, "acabou": acabou,
                      "limite": limite, "informada": informada,
                      "lancamentos": [int(v["id"]) for v in vivos],
                      "valor_informado": sum(centavos(v["valor"]) for v in vivos),
                      "atos_selados": atos})
    return saida


def deposito_repete_cobranca(con, *, valor_centavos: int, protocolo_id: Any = None,
                             ri_protocolo_id: Any = None, hoje: date | None = None) -> list[dict]:
    """As cobranças do protocolo com o mesmo valor do depósito novo. Só LÊ.

    O mesmo valor é o cobrado, o recebido, ou o cobrado mais a tarifa
    (`FOLGA_DA_TARIFA`). Conta a cobrança que ainda pode pagar — inclusive a
    BAIXADA da Parcela com o boleto valendo (`ainda_pode_pagar`), que foi o
    caso do CG12 e do CG14 — e a lançada, mesmo com o depósito já usado: foi
    assim o DP2026.11.5, cadastro à mão do boleto que a automação já tinha
    lançado. A que falhou, foi cancelada ou expirou de vez não conta."""
    bd = banco(con)
    ids = _protocolos_do_vinculo(bd, protocolo_id, ri_protocolo_id)
    valor = int(valor_centavos or 0)
    if not ids or valor <= 0 or not bd.tem_tabela("cb_cobrancas"):
        return []
    return [c for c in bd.ler(
        """SELECT c.*, p.numero AS protocolo_numero FROM cb_cobrancas c
             LEFT JOIN cx_protocolos p ON p.id = c.protocolo_id
            WHERE c.protocolo_id = ANY(%s) AND c.situacao = ANY(%s) ORDER BY c.id""",
        (ids, [*VAI_PAGAR, BAIXADA, LANCADA]))
        if (c["situacao"] == LANCADA or ainda_pode_pagar(c, hoje))
        and (valor == int(c["valor_recebido"] or 0)
             or int(c["valor"]) <= valor <= int(c["valor"]) + FOLGA_DA_TARIFA)]


def conferir_deposito_manual(con, *, valor_centavos: int, protocolo_id: Any = None,
                             ri_protocolo_id: Any = None,
                             outro_pagamento_motivo: Any = None) -> str | None:
    """Recusa o depósito à mão que repete uma cobrança, sem o motivo. Só LÊ.

    Devolve a frase que vai para a observação do depósito quando quem
    cadastra afirma que é outro pagamento; None quando nada se repete."""
    repetidas = deposito_repete_cobranca(con, valor_centavos=valor_centavos,
                                         protocolo_id=protocolo_id,
                                         ri_protocolo_id=ri_protocolo_id)
    if not repetidas:
        return None
    lista = "; ".join(_rotulo(c) for c in repetidas)
    motivo = _texto(outro_pagamento_motivo, 300)
    if len(motivo) < MOTIVO_DO_OUTRO_PAGAMENTO:
        raise CobrancaError(
            f"Este depósito tem o valor da cobrança {lista}, do mesmo protocolo. O "
            f"pagamento dela entra sozinho quando o banco (a Parcela) confirmar, como "
            f"depósito prévio, e quita os itens: cadastrar à mão contaria o mesmo dinheiro "
            f"duas vezes. Se é OUTRO pagamento, marque «é outro pagamento» e escreva qual "
            f"(ao menos {MOTIVO_DO_OUTRO_PAGAMENTO} letras).")
    return (f"Outro pagamento, não a cobrança "
            f"{', '.join(str(c['seu_numero'] or c['id']) for c in repetidas)}: {motivo}")


def recebimentos_manuais(con, c: Mapping[str, Any]) -> list[dict]:
    """Possíveis registros anteriores do mesmo pagamento: nunca associa por palpite."""
    if not c.get("protocolo_id") or not c.get("data_pagamento"):
        return []
    return banco(con).ler("""SELECT l.* FROM cx_lancamentos l
        WHERE l.protocolo_id=%s AND l.data=%s AND l.forma_pagamento=%s
          AND l.natureza='RECEBIMENTO' AND l.sentido='ENTRADA' AND coalesce(l.excluido,0)=0
        ORDER BY l.id""", (c["protocolo_id"], str(c["data_pagamento"])[:10], c["forma_recebida"]))


def vincular_recebimento_existente(con, cobranca_id: int, *, ids: list[int], ciencia: bool,
                                  motivo: str, por: str, papel: str, agora: datetime) -> dict:
    """Conciliação individual autenticada; não cria nem altera movimento de caixa."""
    if papel not in ("ADMIN", "MANAGER") or not ciencia or len(_texto(motivo, 500)) < 10:
        raise CobrancaError("O oficial ou gerente deve confirmar o mesmo recebimento e justificar o vínculo.")
    try:
        escolhidos = sorted(set(int(i) for i in ids))
    except (ValueError, TypeError):
        raise CobrancaError("Os identificadores dos recebimentos não são válidos.") from None
    if not escolhidos or len(escolhidos) > 100 or any(i <= 0 or i > 9223372036854775807 for i in escolhidos):
        raise CobrancaError("Selecione os recebimentos já registrados deste pagamento.")
    bd = banco(con)
    bd._escrita()
    bd.travar("cobranca.vinculo_caixa_existente")
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id=%s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    if c["situacao"] == LANCADA and json.loads(c.get("caixa_lancamentos") or '[]') == escolhidos:
        return c
    if c["situacao"] != RECEBIDA or c["deposito_id"] or int(c["valor_recebido"] or 0) <= 0:
        raise CobrancaError("O banco precisa confirmar o recebimento antes do vínculo.")
    linhas = bd.ler("SELECT * FROM cx_lancamentos WHERE id=ANY(%s) ORDER BY id FOR UPDATE", (escolhidos,))
    candidatos = {r["id"] for r in recebimentos_manuais(bd, c)}
    if len(linhas) != len(escolhidos) or not set(escolhidos) <= candidatos or sum(
            centavos(l["valor"]) for l in linhas) != int(c["valor_recebido"]):
        raise CobrancaError("Os lançamentos precisam ser entradas válidas do mesmo protocolo, data, forma e valor total confirmado.")
    outros = bd.ler("SELECT id,caixa_lancamentos FROM cb_cobrancas WHERE id<>%s AND caixa_lancamentos<>'[]'",
                    (int(cobranca_id),))
    if any(set(escolhidos) & set(json.loads(r["caixa_lancamentos"])) for r in outros):
        raise CobrancaError("Este recebimento já está vinculado a outra cobrança.")
    bd.escrever("UPDATE cb_cobrancas SET situacao='LANCADA',caixa_lancamentos=%s WHERE id=%s",
                (json.dumps(escolhidos), int(cobranca_id)))
    _evento(bd, int(cobranca_id), "VINCULAR_CAIXA_EXISTENTE", "OK",
            f"Lançamentos {escolhidos}; sem nova entrada. Motivo: {_texto(motivo,500)}", por, _carimbo(agora))
    _fechar_tarefas_de_conferir(bd, int(cobranca_id), agora=agora,
                                nota=f"Recebimento vinculado aos lançamentos {escolhidos} por {por}.")
    return cobranca(bd, cobranca_id)


# ENCERRAR SEM LANÇAR (A016, 03/12/2026). A cobrança paga cujo dinheiro já
# está no caixa por outro registro ficava RECEBIDA para sempre: a rodada
# tentava lançar, a trava recusava, e o aviso da automação nunca ficava verde.
# A tela de vínculo só serve quando o lançamento à mão é do mesmo dia e forma.
# Aqui o oficial ou o gerente aponta ONDE o dinheiro já está — outra cobrança
# lançada do mesmo protocolo, ou lançamentos de recebimento do mesmo protocolo,
# de qualquer dia ou forma — e a cobrança se encerra sem nova entrada. Nunca
# associa por palpite: mesmo protocolo e mesmo valor, ou recusa.

#: As formas em que o dinheiro entrou de verdade no caixa. Lista FECHADA (04/12/2026,
#: verificação do 07): ato gratuito, uso do depósito prévio, «a receber pela CRA» e o
#: PG feito pela ONR ou pela CRC não provam que o dinheiro desta cobrança está no caixa,
#: e forma nova não entra sem alguém a pôr aqui.
FORMAS_QUE_PROVAM_DINHEIRO = ("DINHEIRO", "PIX", "DEBITO", "CREDITO", "TRANSFERENCIA",
                              "DEPOSITO", "BOLETO")


def pode_encerrar(c: Mapping[str, Any]) -> bool:
    """A cobrança está numa situação que se encerra sem lançar. Só calcula.

    RECEBIDA sem depósito. ABERTA só a da maquininha da Parcela sem link: o
    cliente pagou na máquina, e não há boleto nem link que ainda se pague."""
    if c.get("deposito_id") or not c.get("protocolo_id") or pedido(c):
        return False
    if c.get("situacao") == RECEBIDA:
        return int(c.get("valor_recebido") or 0) > 0
    return (c.get("situacao") == ABERTA and c.get("banco") == PARCELA
            and c.get("forma_pedida") in FORMAS_NA_MAQUINA and not c.get("link_pagamento"))


def _valor_a_encerrar(c: Mapping[str, Any]) -> int:
    return int(c["valor_recebido"] or 0) if c["situacao"] == RECEBIDA else int(c["valor"] or 0)


def _lancamentos_de_outras(bd, cobranca_id: int) -> set[int]:
    usados: set[int] = set()
    for r in bd.ler("SELECT caixa_lancamentos FROM cb_cobrancas WHERE id <> %s AND caixa_lancamentos <> '[]'",
                    (int(cobranca_id),)):
        usados.update(int(i) for i in json.loads(r["caixa_lancamentos"] or "[]"))
    return usados


def candidatos_ao_encerramento(con, c: Mapping[str, Any]) -> dict:
    """Onde o dinheiro desta cobrança pode já estar. Só LÊ; não escolhe.

    Outras cobranças LANÇADAS do mesmo protocolo e do mesmo valor, e os
    recebimentos do mesmo protocolo, em forma que é dinheiro, que nenhuma cobrança tomou."""
    if not pode_encerrar(c):
        return {"cobrancas": [], "lancamentos": []}
    bd = banco(con)
    alvo = _valor_a_encerrar(c)
    cobrancas = bd.ler(
        """SELECT id, seu_numero, valor_recebido, deposito_id, data_pagamento FROM cb_cobrancas
            WHERE protocolo_id = %s AND id <> %s AND situacao = %s AND valor_recebido = %s
            ORDER BY id""", (int(c["protocolo_id"]), int(c["id"]), LANCADA, alvo))
    usados = _lancamentos_de_outras(bd, int(c["id"]))
    lancamentos = [l for l in bd.ler(
        """SELECT id, data, hora, forma_pagamento, valor, descricao FROM cx_lancamentos
            WHERE protocolo_id = %s AND natureza = 'RECEBIMENTO' AND sentido = 'ENTRADA'
              AND forma_pagamento = ANY(%s)
              AND coalesce(excluido, 0) = 0 AND coalesce(estornado, 0) = 0
            ORDER BY id""", (int(c["protocolo_id"]), list(FORMAS_QUE_PROVAM_DINHEIRO)))
        if int(l["id"]) not in usados]
    return {"cobrancas": cobrancas, "lancamentos": lancamentos}


def encerrar_sem_lancar(con, cobranca_id: int, *, referencia_cobranca: Any = None,
                        lancamentos: list | None = None, ciencia: bool, motivo: str,
                        por: str, papel: str, agora: datetime) -> dict:
    """Encerra a cobrança paga cujo dinheiro já está no caixa. ESCREVE só a cobrança.

    Não cria, não muda e não apaga movimento de caixa nem depósito."""
    texto = _texto(motivo, 500)
    if papel not in ("ADMIN", "MANAGER"):
        raise CobrancaError("Só o oficial ou o gerente encerra uma cobrança sem lançar.")
    if not ciencia or len(texto) < MOTIVO_MINIMO:
        raise CobrancaError(f"Confirme que o dinheiro já está no caixa e escreva o motivo "
                            f"(ao menos {MOTIVO_MINIMO} letras).")
    try:
        outra_id = int(referencia_cobranca) if str(referencia_cobranca or "").strip() else None
        ids = sorted({int(i) for i in (lancamentos or []) if str(i).strip()})
    except (ValueError, TypeError):
        raise CobrancaError("A referência escolhida não é válida.") from None
    if (outra_id is None) == (not ids):
        raise CobrancaError("Aponte onde o dinheiro já está: OU a outra cobrança lançada, "
                            "OU os lançamentos do caixa (não os dois).")
    if len(ids) > 100 or any(i <= 0 or i > 9223372036854775807 for i in ids) or (
            outra_id is not None and not 0 < outra_id <= 9223372036854775807):
        raise CobrancaError("A referência escolhida não é válida.")
    bd = banco(con)
    bd._escrita()
    bd.travar("cobranca.vinculo_caixa_existente")
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    if c["situacao"] == ENCERRADA:
        return {**c, "ja_encerrada": True}   # o segundo clique: nada muda e nada se audita
    if not pode_encerrar(c):
        raise CobrancaError("Esta cobrança não se encerra sem lançar: só a paga ainda sem "
                            "lançamento, ou a da maquininha aberta, com protocolo e sem pedido ao banco.")
    alvo = _valor_a_encerrar(c)
    if outra_id is not None:
        outra = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s", (outra_id,))
        if (not outra or outra["id"] == c["id"] or outra["protocolo_id"] != c["protocolo_id"]
                or outra["situacao"] != LANCADA or int(outra["valor_recebido"] or 0) != alvo):
            raise CobrancaError("A outra cobrança precisa ser do mesmo protocolo, já lançada "
                                "no caixa e do mesmo valor.")
        onde = (f"cobrança {outra['seu_numero'] or outra['id']}"
                + (f" (depósito prévio #{outra['deposito_id']})" if outra["deposito_id"] else "")
                + (f" (lançamentos {outra['caixa_lancamentos']})"
                   if outra["caixa_lancamentos"] not in (None, "", "[]") else ""))
    else:
        linhas = bd.ler("SELECT * FROM cx_lancamentos WHERE id = ANY(%s) ORDER BY id FOR UPDATE", (ids,))
        if len(linhas) != len(ids) or any(
                l["protocolo_id"] != c["protocolo_id"] or l["natureza"] != "RECEBIMENTO"
                or l["sentido"] != "ENTRADA" or int(l["excluido"] or 0) or int(l["estornado"] or 0)
                or l["forma_pagamento"] not in FORMAS_QUE_PROVAM_DINHEIRO
                for l in linhas) or sum(centavos(l["valor"]) for l in linhas) != alvo:
            raise CobrancaError("Os lançamentos precisam ser recebimentos válidos do mesmo "
                                "protocolo, em dinheiro que entrou de verdade (não ato gratuito, "
                                "uso de depósito prévio, a receber pela CRA nem PG da ONR ou da CRC), "
                                "somando o valor da cobrança.")
        if set(ids) & _lancamentos_de_outras(bd, int(c["id"])):
            raise CobrancaError("Este recebimento já está vinculado a outra cobrança.")
        onde = f"lançamentos {ids}"
    bd.escrever("UPDATE cb_cobrancas SET situacao = %s, caixa_lancamentos = %s WHERE id = %s",
                (ENCERRADA, json.dumps(ids), int(cobranca_id)))
    _evento(bd, int(cobranca_id), "ENCERRAR_SEM_LANCAR", "OK",
            f"Sem entrada no caixa: o dinheiro já está em {onde}. Era {c['situacao']}. "
            f"Motivo: {texto}", por, _carimbo(agora))
    return {**cobranca(bd, cobranca_id), "ja_encerrada": False}


def lancar_no_caixa(con, cobranca_id: int, *, por: str, agora: datetime,
                    caixa_id: int | None) -> dict:
    """Compatibilidade da rota antiga: também usa somente o caixa bancário."""
    bd = banco(con)
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    if c["deposito_id"] or c["situacao"] == LANCADA:
        raise CobrancaError("Esta cobrança já foi lançada no caixa bancário.")
    feito = entrar_no_caixa_geral(bd, cobranca_id, por=por, agora=agora)
    if not feito:
        raise CobrancaError("O lançamento automático no caixa bancário está pendente. Confira o histórico da cobrança.")
    return feito


# ------------------------------------------------- os pedidos ao banco

# O QUE O BALCÃO PEDE E O BANCO FAZ DEPOIS. Com o cofre da automação
# instalado, a tela NÃO lê a credencial (o cofre recusa `ler` dentro de uma
# requisição web), e quem fala com o banco é o despachante. Então o pedido se
# grava aqui, e quem o executa é `cobranca_banco.executar_pedido` — na hora,
# quando não há cofre; na próxima rodada, quando há. Um pedido por vez: o
# segundo esperaria o resultado do primeiro, e as instruções da Unicred
# recusam «já existe uma instrução sendo executada para o mesmo título».
PEDIDOS = {
    "CANCELAR": "cancelar no banco",
    "ABATIMENTO": "conceder abatimento",
    "CANCELAR_ABATIMENTO": "cancelar o abatimento",
    "PROTESTO": "ajustar o protesto automático",
}


def pedir(con, cobranca_id: int, acao: str, dados: Mapping[str, Any], *, por: str,
          agora: datetime) -> None:
    """Grava o pedido ao banco. ESCREVE. Recusa o que o banco não faria."""
    if acao not in PEDIDOS:
        raise CobrancaError("Pedido desconhecido.")
    bd = banco(con)
    bd._escrita()
    c = bd.um("SELECT * FROM cb_cobrancas WHERE id = %s FOR UPDATE", (int(cobranca_id),))
    if not c:
        raise CobrancaError("Cobrança não encontrada.")
    recurso = {"CANCELAR": "cancelar", "ABATIMENTO": "abatimento",
               "CANCELAR_ABATIMENTO": "abatimento", "PROTESTO": "protesto_automatico"}[acao]
    if recurso not in RECURSOS[c["banco"]]:
        raise CobrancaError(f"O {BANCOS[c['banco']]} não oferece «{PEDIDOS[acao]}» pela API.")
    if c["situacao"] != ABERTA or not c["banco_id"]:
        raise CobrancaError("Só se pede ao banco sobre a cobrança aberta.")
    if c["pedido"]:
        raise CobrancaError("Já há um pedido esperando o banco para esta cobrança.")
    if acao == "CANCELAR" and len(_texto(dados.get("motivo"), 50)) < 5:
        raise CobrancaError("Escreva o motivo do cancelamento.")
    if acao in ("ABATIMENTO", "CANCELAR_ABATIMENTO") and \
            len(_texto(dados.get("justificativa"), 200)) < 5:
        raise CobrancaError("Escreva a justificativa: a Unicred a exige.")
    if acao == "ABATIMENTO" and not 0 < int(dados.get("valor") or 0) < int(c["valor"]):
        raise CobrancaError("O abatimento tem de ser maior que zero e menor que o valor do boleto.")
    if acao == "CANCELAR_ABATIMENTO" and not int(c["abatimento"] or 0):
        raise CobrancaError("Esta cobrança não tem abatimento pedido.")
    pedido = {"acao": acao, **{k: v for k, v in dados.items()}, "por": por,
              "em": _carimbo(agora)}
    bd.escrever("UPDATE cb_cobrancas SET pedido = %s WHERE id = %s",
                (json.dumps(pedido, ensure_ascii=False), int(cobranca_id)))
    _evento(bd, int(cobranca_id), "PEDIDO", acao, PEDIDOS[acao], por, _carimbo(agora))


def pedido(c: Mapping[str, Any]) -> dict | None:
    try:
        lido = json.loads(c.get("pedido") or "")
    except ValueError:
        return None
    return lido if isinstance(lido, dict) and lido.get("acao") in PEDIDOS else None


def encerrar_pedido(con, cobranca_id: int, *, resultado: str, mensagem: str, por: str,
                    agora: datetime) -> None:
    """Tira o pedido da fila, com o que o banco disse. ESCREVE."""
    bd = banco(con)
    bd.escrever("UPDATE cb_cobrancas SET pedido = '' WHERE id = %s", (int(cobranca_id),))
    _evento(bd, int(cobranca_id), "PEDIDO", resultado, mensagem, por, _carimbo(agora))


def com_pedido(con, *, banco_codigo: str, ambiente: str) -> list[dict]:
    return banco(con).ler(
        """SELECT * FROM cb_cobrancas WHERE banco = %s AND ambiente = %s AND pedido <> ''
            ORDER BY id""", (banco_codigo, ambiente))


def a_emitir(con, *, banco_codigo: str, ambiente: str) -> list[dict]:
    return banco(con).ler(
        """SELECT * FROM cb_cobrancas WHERE banco = %s AND ambiente = %s
              AND situacao = 'A_EMITIR' ORDER BY id""", (banco_codigo, ambiente))


def sem_pdf(con, *, banco_codigo: str, ambiente: str) -> list[dict]:
    return banco(con).ler(
        """SELECT * FROM cb_cobrancas WHERE banco = %s AND ambiente = %s
              AND situacao = 'ABERTA' AND pdf_guardado = 0 ORDER BY id""",
        (banco_codigo, ambiente))


# O PDF DO BOLETO SE GUARDA, e mora fora do banco de dados. O banco o gera
# sob demanda, mas com o cofre instalado a tela não fala com o banco — e o
# balcão precisa imprimir o boleto na hora em que o cliente está na frente.
# O abatimento apaga o guardado: o valor impresso mudou.
def caminho_do_pdf(pasta: Any, cobranca_id: int):
    from pathlib import Path
    return Path(pasta) / "cobranca" / f"boleto_{int(cobranca_id)}.pdf"


def guardar_pdf(con, cobranca_id: int, conteudo: bytes, *, pasta: Any) -> None:
    """Grava o PDF na pasta de dados e marca a linha. ESCREVE (disco e banco)."""
    if not conteudo.startswith(b"%PDF-"):
        raise CobrancaError("O banco não devolveu um PDF.")
    alvo = caminho_do_pdf(pasta, cobranca_id)
    alvo.parent.mkdir(parents=True, exist_ok=True)
    temporario = alvo.with_suffix(".tmp")
    temporario.write_bytes(conteudo)
    temporario.replace(alvo)
    banco(con).escrever("UPDATE cb_cobrancas SET pdf_guardado = 1 WHERE id = %s",
                        (int(cobranca_id),))


def esquecer_pdf(con, cobranca_id: int, *, pasta: Any) -> None:
    try:
        caminho_do_pdf(pasta, cobranca_id).unlink(missing_ok=True)
    except OSError:
        pass
    banco(con).escrever("UPDATE cb_cobrancas SET pdf_guardado = 0 WHERE id = %s",
                        (int(cobranca_id),))


def registrar_abatimento(con, cobranca_id: int, *, valor_centavos: int, por: str,
                         agora: datetime, codigo_instrucao: str) -> None:
    """Grava o abatimento pedido ao banco (Unicred). ESCREVE.

    A instrução é ASSÍNCRONA: o 201 diz que o banco recebeu, e não que aplicou.
    O valor fica anotado como PEDIDO, e quem confirma é a consulta seguinte.
    """
    bd = banco(con)
    bd.escrever("UPDATE cb_cobrancas SET abatimento = %s WHERE id = %s",
                (int(valor_centavos), int(cobranca_id)))
    _evento(bd, int(cobranca_id), "ABATIMENTO",
            "PEDIDO" if valor_centavos else "CANCELAMENTO_PEDIDO",
            f"R$ {reais(valor_centavos)} — instrução {codigo_instrucao}", por, _carimbo(agora))


# ----------------------------------------------------------------- listas

def lista(con, *, situacao: str = "", limite: int = 300) -> list[dict]:
    bd = banco(con)
    if situacao and situacao in SITUACOES:
        return bd.ler(
            """SELECT c.*, p.numero AS protocolo_numero FROM cb_cobrancas c
                 LEFT JOIN cx_protocolos p ON p.id = c.protocolo_id
                WHERE c.situacao = %s ORDER BY c.id DESC LIMIT %s""", (situacao, int(limite)))
    return bd.ler(
        """SELECT c.*, p.numero AS protocolo_numero FROM cb_cobrancas c
             LEFT JOIN cx_protocolos p ON p.id = c.protocolo_id
            ORDER BY c.id DESC LIMIT %s""", (int(limite),))


def contagem(con) -> dict[str, int]:
    return {r["situacao"]: int(r["n"]) for r in banco(con).ler(
        "SELECT situacao, count(*) AS n FROM cb_cobrancas GROUP BY situacao")}


def baixada_a_reconsultar(c: Mapping[str, Any], hoje: date) -> bool:
    """BAIXADA da Parcela que ainda pode ser paga: o link pode vir expirado enquanto o
    boleto gerado nele segue valendo. Vale ate vencimento + dias_apos_vencimento.
    HOTFIX-2026-11-12-COBRANCA-BAIXADA."""
    if c.get("banco") != PARCELA or c.get("situacao") != BAIXADA:
        return False
    ident = str(c.get("banco_id") or "")
    if not ident or ident.startswith("pos:"):
        return False
    try:
        limite = date.fromisoformat(str(c.get("vencimento") or "")[:10]) + timedelta(
            days=int(c.get("dias_apos_vencimento") or 0))
    except (ValueError, TypeError):
        return False
    return hoje <= limite


def para_acompanhar(con, *, banco_codigo: str, ambiente: str,
                    hoje: date | None = None) -> list[dict]:
    """As que o banco ainda pode mudar, DESTE banco e DESTE ambiente.

    Na Parcela, a BAIXADA dentro do prazo de pagamento tambem volta a ser consultada."""
    bd = banco(con)
    linhas = bd.ler(
        """SELECT * FROM cb_cobrancas WHERE banco = %s AND ambiente = %s
              AND situacao = ANY(%s) ORDER BY id""",
        (banco_codigo, ambiente, [*EM_ABERTO, RECEBIDA]))
    if banco_codigo == PARCELA and hoje is not None:
        linhas += [c for c in bd.ler(
            """SELECT * FROM cb_cobrancas WHERE banco = %s AND ambiente = %s
                  AND situacao = %s ORDER BY id""",
            (banco_codigo, ambiente, BAIXADA)) if baixada_a_reconsultar(c, hoje)]
        linhas.sort(key=lambda c: int(c["id"]))
    return linhas
