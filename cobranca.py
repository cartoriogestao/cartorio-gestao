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
    if bd.tem_tabela("cb_cobrancas"):
        definicao = bd.um(
            """SELECT pg_get_constraintdef(oid) AS definicao
                 FROM pg_constraint
                WHERE conname = 'cb_cobrancas_banco_check'""")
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

    Gratuito e depósito prévio não são dinheiro novo por fora. Sem instituição
    ligada, o balcão quita como antes.
    """
    import afirmacoes_expressas as AFX
    instituicao = instituicao_ligada(cfg)
    if not instituicao:
        return None
    if str(forma or "").strip().upper() in FORMAS_DE_DENTRO:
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
                        agora: datetime) -> dict:
    """A cobrança paga vira depósito prévio. Não quita item. ESCREVE."""
    import caixa_depositos as DEP
    bd = banco(con)
    valor = int(c["valor_recebido"] or 0)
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
                    f"{c['data_pagamento'] or '?'} ({forma.lower()})."),
        hoje=hoje, data_do_deposito=_data_do_pagamento(c.get("data_pagamento"), hoje))
    bd.escrever("UPDATE cb_cobrancas SET situacao = 'LANCADA', deposito_id = %s WHERE id = %s",
                (int(feito["id"]), int(c["id"])))
    _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "OK",
            f"depósito prévio {feito['numero']}, R$ {reais(valor)}", por, _carimbo(agora))
    return feito


def entrar_no_caixa_geral(con, cobranca_id: int, *, por: str, agora: datetime) -> dict | None:
    """Recebimento confirmado entra no caixa bancário, uma única vez.

    Conserva o nome histórico da função para chamadores instalados. Usa o
    depósito nativo e, se o valor cobre exatamente os itens pendentes, aplica
    seu saldo pelo domínio. Sem nova entrada, sem selo e sem liberar ato.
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
        _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "PENDENTE",
                "Recebimento já vinculado a outra cobrança. Confira antes de lançar.", por, _carimbo(agora))
        return None
    if recebimentos_manuais(bd, c):
        _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "PENDENTE",
                "Há recebimento manual no mesmo protocolo, data e forma. Confira o vínculo "
                "antes de lançar para não duplicar o dinheiro.", por, _carimbo(agora))
        return None
    itens = DEP.prender_itens_a_pagar(bd, c["protocolo_id"]) if c["protocolo_id"] else []
    if c["protocolo_id"] and not itens:
        # HOTFIX-2026-11-12-COBRANCA-BAIXADA: cobranca reaberta pela consulta nao entra no
        # caixa de protocolo ja quitado sem conferencia (evita dinheiro contado duas vezes).
        proto = bd.um("SELECT situacao FROM cx_protocolos WHERE id = %s", (int(c["protocolo_id"]),))
        if proto and proto["situacao"] == "PAGO":
            _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "PENDENTE",
                    "O protocolo já está quitado e não há item a pagar. Confira se este "
                    "recebimento já foi lançado antes de entrar no caixa.", por, _carimbo(agora))
            return None
    # Falha de contabilização não apaga a confirmação bancária. O savepoint
    # desfaz caixa/depósito/uso juntos e a rodada seguinte retoma RECEBIDA.
    try:
        with bd.ponto_de_retorno("cobranca_entrada_bancaria"):
            caixa = caixa_bancario(bd, agora=agora)
            feito = _depositar_cobranca(bd, c, caixa_id=int(caixa["id"]), por=por, agora=agora)
            _aplicar_no_protocolo(bd, c, feito, itens, valor, por=por, agora=agora)
            return feito
    except CobrancaError as erro:
        _evento(bd, int(c["id"]), "LANCAR_NO_CAIXA", "PENDENTE", str(erro), por, _carimbo(agora))
        return None


def _aplicar_no_protocolo(bd, c: Mapping[str, Any], feito: Mapping[str, Any],
                          itens: list[dict], valor: int, *, por: str,
                          agora: datetime) -> None:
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
    if not itens or not all(centavos(i.get("valor_total")) > 0 for i in itens):
        return
    pagos = DEP.pago_dos_itens(bd, [i["id"] for i in itens])
    devido = sum(max(0, centavos(i.get("valor_total")) - pagos.get(int(i["id"]), 0))
                 for i in itens)
    outros = sum(centavos(d["saldo"]) for d in DEP.do_protocolo(bd, c["protocolo_id"])
                 if int(d["id"]) != int(feito["id"]))
    if devido == valor:
        DEP.quitar_itens_com_o_deposito(
            bd, int(feito["id"]), itens, valor, agora=_carimbo(agora), quem=por)
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "OK",
                "Saldo do recebimento aplicado aos itens, sem nova entrada.", por, _carimbo(agora))
    elif outros and devido == valor + outros:
        motivo = "Quitação do item pela cobrança somada ao depósito do protocolo"
        DEP.quitar_itens_com_o_deposito(
            bd, int(feito["id"]), itens, valor, agora=_carimbo(agora), quem=por,
            motivo=motivo)
        # O que a passada com este depósito não fechou, os outros depósitos do
        # protocolo fecham: a soma de todos é exatamente o que faltava.
        for item in DEP.prender_itens_a_pagar(bd, c["protocolo_id"]):
            DEP.pagar_item(bd, int(item["id"]), agora=_carimbo(agora), quem=por,
                           motivo=motivo)
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "OK",
                f"Recebimento somado a R$ {reais(outros)} de depósito prévio do "
                f"protocolo: itens quitados, sem nova entrada.", por, _carimbo(agora))
    elif devido > valor + outros:
        _evento(bd, int(c["id"]), "APLICAR_NO_PROTOCOLO", "PARCIAL",
                f"parcial: falta R$ {reais(devido - valor - outros)} para quitar os "
                f"itens do protocolo. O valor fica no depósito até a soma fechar.",
                por, _carimbo(agora))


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
