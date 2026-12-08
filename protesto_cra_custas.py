"""As custas dos títulos à CRA — a operação `CustasTitulo`. 18/11/2026.

Ordem do oficial: «implementar e fazer o sistema usar essa ferramenta» — o
manual da P21, *Cartórios — Webservice — Estrutura de arquivos — Emolumentos
dos títulos* (atualizado em 29/04/2026). É por ela que o apresentante (o
banco) fica sabendo, pela CRA, quanto custa RETIRAR o título apontado e
CANCELAR o protesto lavrado — sem ligar para a casa.

O CONTRATO, MEDIDO NO MANUAL E NO EXEMPLO OFICIAL DA P21 (repositório
público `p21sistemas/manual-cra-21`, `EXEMPLO_CUSTAS_TITULO.zip`):

- operação `CustasTitulo`; `userArq` é o NOME `E000DDMM.AAS` (E, três zeros
  constantes, dia, mês, ponto, ano em dois dígitos e a sequência do dia, de 1
  a 9); `userDados` é o XML, declarado ISO-8859-1 e com conteúdo ASCII;
- raiz `<custas_titulo><apresentantes><apresentante>` com `<codigo>` e
  `<titulos><titulo>`: `protocolo`, `documento_devedor`, `data_protocolo`
  (DD/MM/AAAA), `numero_titulo`, `nosso_numero`, `valor` (ponto, duas casas)
  e `<emolumentos><emolumento>` com `tipo` (1 retirada, 2 cancelamento),
  `vigencia` (DD/MM/AAAA; vazia é «indefinida») e `total`;
- o exemplo oficial manda o tipo 1 com `vigencia` e `total` VAZIOS ao lado do
  tipo 2: é assim que a custa de retirada sai quando o título é protestado;
- a resposta é `<mensagem><codigo>…</codigo><descricao>…</descricao>`, uma
  por título ou uma para o arquivo. O manual dá 2291
  «custas do título atualizadas com sucesso», 2196 «título não encontrado» e
  2292 «campos inválidos ou não informados». Na resposta real de 03/12/2026
  (a primeira rodada em produção) a CRA respondeu 2318 «Custas atualizadas.»
  por título, com os valores certos: o 2318 vale como o 2291
  (`CODIGOS_ATUALIZADO`);
- a resposta real devolve o arquivo com a `<mensagem>` DENTRO de cada
  `<titulo>`, ao lado do `<protocolo>` — e não com o protocolo dentro da
  mensagem: `<titulo><protocolo>…</protocolo>…<mensagem><codigo>2324</codigo>
  <descricao>…</descricao></mensagem></titulo>`. No bloco de alguns
  apresentantes (o TAB) os campos vêm com outros nomes (`numero`,
  `nossoNumero`, `documentoDevedor`), e o protocolo continua no `<titulo>`.

A RECUSA DE UM TÍTULO NÃO DERRUBA O ARQUIVO (T048, 04/12/2026). A resposta se
lê título a título (`interpretar_resposta`): grava-se o que voltou 2291/2318,
e o recusado fica pendente, com o protocolo e o motivo no relato da rodada
(AVISO, não ERRO). Só a mensagem do ARQUIVO (fora de qualquer `<titulo>`, e
sem protocolo) com código de recusa derruba tudo, como antes. O 2324
«Apresentante … não cadastrado na CRA.» não se resolve reenviando: o título
fica RETIDO (`pt_cra_custas_retidos`) e não vai nas rodadas seguintes até
mudar o apresentante do título ou alguém liberá-lo (`liberar_retido`).

DE ONDE SAI CADA NÚMERO — nada aqui inventa tabela:

- RETIRADA (tipo 1), título APONTADO ou INTIMADO: a MESMA custa que o retorno
  já informa à CRA na ocorrência «3» (`protesto_retorno._custa_da_retirada`):
  a constante e a faixa 17.4 da tabela do dia, com
  `protesto_retorno.FOLHAS_DA_RETIRADA_NO_RETORNO` folhas. Dois números para a
  mesma retirada fariam a CRA mostrar ao banco um e o retorno dizer outro.
- CANCELAMENTO (tipo 2), título PROTESTADO: o `cancelamento` de
  `protesto_cenprot.precos_do_titulo`, o mesmo do arquivo de emolumentos da
  CENPROT. A Central nacional e a estadual mostram o mesmo preço.
- VIGÊNCIA: o último dia da tabela de emolumentos do dia (`cx_vigencias.fim`),
  quando a casa o sabe; sem ele vai vazia, que o manual lê como indefinida.

SÓ VAI O QUE MUDOU. `pt_cra_custas_informadas` guarda, por título e tipo, o
último valor que a CRA aceitou (2291 ou 2318); a rodada seguinte manda só o título
novo, o valor que mudou (tabela nova) e a retirada a apagar do título que foi
protestado. Mandar de novo não faz mal — a operação ATUALIZA —, e por isso
ela não está em `cra21_api.OPERACOES_QUE_ESCREVEM`: a falha de rede se repete.

TÍTULO SEM O QUE O CONTRATO PEDE NÃO VAI, e fica dito por quê: sem
apresentante, protocolo, CPF/CNPJ do devedor, data do protocolo, valor, ou sem
faixa na tabela. Zero num campo de dinheiro é afirmação («não custa nada»), e
o devedor viria ao balcão com ela.

A REDE CORRE FORA DE TRANSAÇÃO, como em `protesto_cra_envio`: ler (curta) →
transmitir (sem transação) → gravar o resultado (curta).

UM TETO POR RODADA (T039, 02/12/2026). A primeira rodada da casa mandaria
mais de mil títulos num arquivo só. Agora cada arquivo leva no máximo
`limite_por_rodada` títulos (parâmetro do processo `PROTESTO_CRA_CUSTAS`; sem
ele, `LIMITE_PADRAO_POR_RODADA`), e o botão da tela usa o mesmo teto. O que
passa dele fica para a rodada seguinte — que é natural: só vai o que a CRA
ainda não aceitou. A ordem: primeiro o título com desistência (DP) ou
autorização de cancelamento (AC) da CRA em aberto, que é o banco esperando a
custa; depois o apontamento mais novo. E são no máximo nove arquivos por dia
(`SEQUENCIA_MAXIMA`): esgotados, a rodada não envia e diz que o resto vai
amanhã. Para a primeira rodada sair pequena, um filtro opcional por número de
título (`so_titulos`). No botão, a tela diz quantos vão e pede confirmação; a
rota confere a quantidade de novo e recusa se ela mudou.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, datetime
from typing import Any, Callable
from xml.sax.saxutils import escape, unescape

import centrais_cred as CRED
import cra21_api as CRA
from bd_nativo import banco

OPERACAO = "CustasTitulo"

TIPO_RETIRADA = "1"
TIPO_CANCELAMENTO = "2"
NOME_DO_TIPO = {TIPO_RETIRADA: "retirada", TIPO_CANCELAMENTO: "cancelamento"}

#: Quem tem retirada a informar: o título que ainda pode sair sem protesto.
SITUACOES_DA_RETIRADA = ("APONTADO", "INTIMADO")
#: Quem tem cancelamento a informar: o protesto lavrado e de pé.
SITUACAO_DO_CANCELAMENTO = "PROTESTADO"
#: Só os títulos que a CRA mandou: os da CENPROT e os do balcão a CRA não tem
#: (ela responderia 2196 a cada um).
ORIGEM = "CRA"

# As respostas do manual.
CODIGO_ATUALIZADO = "2291"
CODIGO_NAO_ENCONTRADO = "2196"
CODIGO_CAMPOS_INVALIDOS = "2292"
#: O que a CRA respondeu de fato na primeira rodada real (03/12/2026), título
#: a título, com os valores certos: «Custas atualizadas.». Não está no manual
#: de custas; `protesto_cra_envio._COMPLEMENTO_OK` já o tem como aceite.
CODIGO_ATUALIZADAS = "2318"
#: Os códigos que dão o título por informado.
CODIGOS_ATUALIZADO = frozenset({CODIGO_ATUALIZADO, CODIGO_ATUALIZADAS})
#: «Apresentante … não cadastrado na CRA.» — resposta real de 03/12/2026, por
#: título, aos três títulos de um apresentante que a CRA não tem. Não está no
#: manual de custas.
CODIGO_APRESENTANTE_NAO_CADASTRADO = "2324"
#: As recusas que REENVIAR NÃO RESOLVE: o título fica retido
#: (`pt_cra_custas_retidos`) até mudar o apresentante ou alguém liberar. As
#: outras recusas por título (2196, 2292, o código desconhecido) ficam só
#: pendentes, e a rodada seguinte manda de novo, como antes.
CODIGOS_QUE_RETEM = frozenset({CODIGO_APRESENTANTE_NAO_CADASTRADO})
CODIGOS_DO_MANUAL: dict[str, str] = {
    CODIGO_ATUALIZADO: "Custas do título atualizadas com sucesso.",
    CODIGO_ATUALIZADAS: "Custas atualizadas.",
    CODIGO_NAO_ENCONTRADO: "Título não encontrado.",
    CODIGO_CAMPOS_INVALIDOS: "Campos inválidos ou não informados.",
    CODIGO_APRESENTANTE_NAO_CADASTRADO: "Apresentante não cadastrado na CRA.",
}

#: O nome que o manual pede: `E000DDMM.AAS`.
NOME_DO_ARQUIVO = re.compile(r"^E000\d{4}\.\d{3}$")
#: A sequência do dia vai de 1 a 9 (manual).
SEQUENCIA_MAXIMA = 9

#: O que se guarda da resposta da Central, e o que vai à tela.
CORTE_DA_RESPOSTA = 4000
CORTE_DO_MOTIVO = 500

#: A rotina na central de automação.
CODIGO_DA_ROTINA = "PROTESTO_CRA_CUSTAS"
QUEM_ENVIA_PELA_ROTINA = "automação (custas dos títulos à CRA)"
AGENTE = "automação — custas dos títulos à CRA"

#: Quantos títulos vão num arquivo quando o processo não diz (T039,
#: 02/12/2026). Cem títulos dão uns 55 KB de XML, contra os ~593 KB da
#: primeira rodada inteira; o oficial muda em `parametros.limite_por_rodada`.
LIMITE_PADRAO_POR_RODADA = 100
#: Quantos números o filtro da rodada aceita. Ele é para a primeira rodada
#: sair pequena, não para escolher a mão mil títulos.
MAXIMO_NO_FILTRO = 200
#: Os pedidos da CRA que passam o título na frente da fila, quando em aberto
#: (`protesto_cra_pedidos.ESTADOS_ABERTOS`): a desistência e a autorização de
#: cancelamento — o banco está esperando a custa para dar o passo seguinte.
PEDIDOS_QUE_PASSAM_NA_FRENTE = ("DP", "AC")


class CustasCraError(CRA.CraError):
    """O envio das custas não pôde nem começar, com a frase para o balcão."""


class QuantidadeMudou(CustasCraError):
    """A rodada não tem mais a quantidade que a tela mostrou ao confirmar."""


# ------------------------------------------------------------------ formas


def nome_do_arquivo(dia: date, sequencia: int) -> str:
    """`E000DDMM.AAS` — o nome do manual. Só calcula."""
    seq = int(sequencia)
    if not 1 <= seq <= SEQUENCIA_MAXIMA:
        raise CustasCraError(
            f"A CRA aceita no máximo {SEQUENCIA_MAXIMA} arquivos de custas por "
            f"dia (a sequência do nome vai de 1 a 9), e este seria o {seq}º. "
            f"Envie amanhã — o que não foi hoje vai na próxima rodada.")
    return f"E000{dia:%d%m}.{dia:%y}{seq}"


def _ascii(valor: Any) -> str:
    """O texto sem acento e numa linha só — o manual pede conteúdo ASCII."""
    texto = unicodedata.normalize("NFKD", str(valor if valor is not None else ""))
    texto = texto.encode("ascii", "ignore").decode("ascii")
    return " ".join(texto.split())


def _digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def _data_br(valor: Any) -> str:
    """`AAAA-MM-DD…` → `DD/MM/AAAA`; vazio no que não for data. Só calcula."""
    texto = str(valor or "").strip()[:10]
    try:
        return datetime.strptime(texto, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return ""


def data_do_protocolo(data_apontamento: Any, protocolo: Any) -> str:
    """A data do protocolo, em DD/MM/AAAA. Só calcula.

    PRIMEIRO A DO APONTAMENTO, que é a data da protocolização nesta casa (a
    mesma que a certidão e o instrumento leem — `protesto_certidao`). Sem o
    ato (título do acervo), a do próprio protocolo, que desde 2024 é AAMMDD +
    sequencial do dia — é como `protesto_cra_envio.montar_complemento` a monta,
    e a CRA a aceitou. Protocolo de outra forma não vira data inventada.
    """
    pela_data = _data_br(data_apontamento)
    if pela_data:
        return pela_data
    p = _digitos(protocolo)
    if len(p) >= 6:
        try:
            return date(2000 + int(p[0:2]), int(p[2:4]), int(p[4:6])).strftime("%d/%m/%Y")
        except ValueError:
            return ""
    return ""


def _reais(centavos: int) -> str:
    """`96.54` — ponto decimal e duas casas, como no exemplo do manual."""
    c = int(centavos)
    return f"{c // 100}.{c % 100:02d}"


# ------------------------------------------------------------------ a tabela


def tabela_do_dia(con: Any, dia: str) -> dict:
    """O que se precisa da tabela de emolumentos para o dia, lido UMA vez. Só LÊ.

    `precos_do_titulo` relê a tabela a cada título; para mil títulos isso são
    milhares de consultas por abertura de tela. Aqui se lê uma vez, e
    `precos(tabela, valor)` refaz a MESMA conta — há teste que exige as duas
    baterem no centavo.
    """
    import custas
    import protesto_cenprot as CENP
    import protesto_retorno as PRE
    try:
        vig = custas.vigencia_do_dia(con, dia)
    except custas.CustasError as erro:
        return {"erro": str(erro)}
    codigo = int(vig["codigo"])
    base = CENP.constantes(con, codigo)
    folha = CENP._preco_do_item(con, CENP.ITEM_POR_FOLHA, codigo)
    menos = None
    if folha is not None:
        menos = (CENP.FOLHAS_ARQUIVADAS - PRE.FOLHAS_DA_RETIRADA_NO_RETORNO) * int(folha)
    return {
        "erro": None,
        "vigencia": codigo,
        # Só a data que a casa SABE: a vigência de recurso («corrente», sem
        # início nem fim) vai vazia, que o manual lê como indefinida.
        "fim": _data_br(vig.get("fim")) if vig.get("exata") else "",
        "base_retirada": base["retirada"],
        "base_cancelamento": base["cancelamento"],
        "faixas_retirada": CENP._faixas(con, CENP.FAIXA_DA_RETIRADA, codigo),
        "faixas_cancelamento": CENP._faixas(con, CENP.FAIXA_DO_CANCELAMENTO, codigo),
        "folhas_a_menos": menos,
    }


def precos(tabela: dict, valor_centavos: int) -> dict:
    """`{"retirada", "cancelamento"}` em centavos, ou `None`. Só calcula.

    A conta de `protesto_cenprot.precos_do_titulo`, e a retirada com as
    folhas do retorno (`protesto_retorno._custa_da_retirada`).
    """
    if tabela.get("erro"):
        return {"retirada": None, "cancelamento": None}
    valor = int(valor_centavos)

    def na_faixa(base, faixas):
        if base is None:
            return None
        for de, ate, total in faixas:
            if de <= valor <= ate:
                return base + total
        return None

    retirada = na_faixa(tabela["base_retirada"], tabela["faixas_retirada"])
    if retirada is not None:
        retirada = (None if tabela["folhas_a_menos"] is None
                    else retirada - tabela["folhas_a_menos"])
    return {"retirada": retirada,
            "cancelamento": na_faixa(tabela["base_cancelamento"],
                                     tabela["faixas_cancelamento"])}


# ------------------------------------------------------------------ o que vai


def _candidatos(con: Any) -> list[dict]:
    import protesto_cra_pedidos as PED
    situacoes = SITUACOES_DA_RETIRADA + (SITUACAO_DO_CANCELAMENTO,)
    marcas = ", ".join(["%s"] * len(situacoes))
    tipos = ", ".join(["%s"] * len(PEDIDOS_QUE_PASSAM_NA_FRENTE))
    abertos = ", ".join(["%s"] * len(PED.ESTADOS_ABERTOS))
    return banco(con).ler(
        f"""SELECT t.id, t.situacao, t.apresentante_codigo, t.protocolo,
                   t.numero_titulo, t.nosso_numero, t.valor_centavos,
                   (SELECT d.documento_numero FROM pt_devedores d
                     WHERE d.titulo_id = t.id ORDER BY d.id LIMIT 1) AS documento,
                   (SELECT MIN(a.data_ato) FROM pt_atos a
                     WHERE a.titulo_id = t.id AND a.tipo = 'APONTAMENTO'
                       AND COALESCE(a.cancelado, 0) = 0) AS data_apontamento,
                   EXISTS (SELECT 1 FROM pt_cra_pedidos q
                            WHERE q.titulo_id = t.id AND q.tipo IN ({tipos})
                              AND q.estado IN ({abertos})) AS pedido_aberto
              FROM pt_titulos t
             WHERE t.origem = %s AND t.situacao IN ({marcas})
             ORDER BY t.apresentante_codigo, t.protocolo, t.id""",
        (*PEDIDOS_QUE_PASSAM_NA_FRENTE, *PED.ESTADOS_ABERTOS, ORIGEM, *situacoes))


def _informadas(con: Any) -> dict[tuple[int, str], dict]:
    return {(int(r["titulo_id"]), str(r["tipo"])): r for r in banco(con).ler(
        "SELECT titulo_id, tipo, total_centavos, vigencia FROM pt_cra_custas_informadas")}


def _retidos(con: Any) -> dict[int, dict]:
    """Os títulos retidos por recusa que reenviar não resolve, ainda não
    liberados. SÓ LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("pt_cra_custas_retidos"):
        return {}
    return {int(r["titulo_id"]): r for r in bd.ler(
        """SELECT titulo_id, codigo, descricao, apresentante_codigo, envio_id,
                  recusado_em
             FROM pt_cra_custas_retidos WHERE liberado_em IS NULL""")}


def _ainda_retido(retido: dict | None, t: dict) -> bool:
    """O título continua retido? Só calcula.

    Continua enquanto o apresentante for o mesmo da recusa: o 2324 é sobre o
    apresentante, e o título que passou a outro (cadastro corrigido) volta a
    ir sozinho. A origem não precisa de conferência: só o título de origem
    CRA é candidato (`ORIGEM`), e o que mudou de origem já sai da rodada.
    """
    if retido is None:
        return False
    return (str(retido["apresentante_codigo"] or "").strip()
            == str(t["apresentante_codigo"] or "").strip())


def _o_que_falta(t: dict, data_prot: str) -> str | None:
    """TUDO o que falta ao título para ir à CRA, unido por « e », ou `None`.

    Todos os motivos, e não só o primeiro: o título migrado sem apresentante e
    sem valor (08/12/2026) aparecia só como «sem o código do apresentante», e
    quem completasse o apresentante daria com o valor na rodada seguinte.
    """
    faltas = []
    if not str(t["apresentante_codigo"] or "").strip():
        faltas.append("sem o código do apresentante")
    if not _digitos(t["protocolo"]):
        faltas.append("sem protocolo")
    if not _digitos(t["documento"]):
        faltas.append("sem CPF/CNPJ do devedor")
    if not data_prot:
        faltas.append("sem a data do protocolo (nem o apontamento, nem protocolo AAMMDD)")
    if int(t["valor_centavos"] or 0) <= 0:
        faltas.append("sem valor — é dele que sai a faixa da tabela")
    # « e », e não «; »: a tela e o relato já separam os TÍTULOS por «; » e
    # « · », e os motivos de um título não podem parecer outro título.
    return " e ".join(faltas) or None


def pendentes(con: Any, *, hoje: str) -> dict:
    """O que a próxima rodada mandaria à CRA. SÓ LÊ.

    Devolve `{"itens", "fora", "retidos", "vigencia", "fim", "erro",
    "em_dia"}`: `itens` são os títulos com ao menos um emolumento novo ou
    mudado; `fora`, os que não vão por falta de dado, com o motivo; `retidos`,
    os que a CRA recusou com um código que reenviar não resolve
    (`CODIGOS_QUE_RETEM`), com o código e o motivo dela; `em_dia`, quantos a
    CRA já tem certos.
    """
    tabela = tabela_do_dia(con, hoje)
    if tabela.get("erro"):
        return {"itens": [], "fora": [], "retidos": [], "vigencia": None,
                "fim": "", "erro": tabela["erro"], "em_dia": 0}
    ja = _informadas(con)
    presos = _retidos(con)
    itens, fora, retidos, em_dia = [], [], [], 0
    for t in _candidatos(con):
        tid = int(t["id"])
        data_prot = data_do_protocolo(t["data_apontamento"], t["protocolo"])
        quem = {"titulo_id": tid, "protocolo": str(t["protocolo"] or "").strip(),
                "numero_titulo": t["numero_titulo"], "situacao": t["situacao"]}
        falta = _o_que_falta(t, data_prot)
        if falta:
            fora.append({**quem, "motivo": falta})
            continue
        preso = presos.get(tid)
        if _ainda_retido(preso, t):
            retidos.append({**quem, "codigo": preso["codigo"],
                            "motivo": (f"{preso['codigo']} "
                                       f"{preso['descricao'] or ''}").strip(),
                            "recusado_em": preso["recusado_em"],
                            "recusado_dia": (_data_br(preso["recusado_em"])
                                             or str(preso["recusado_em"] or "")),
                            "envio_id": preso["envio_id"]})
            continue
        p = precos(tabela, int(t["valor_centavos"]))
        desejado: dict[str, tuple[int | None, str]] = {}
        if t["situacao"] == SITUACAO_DO_CANCELAMENTO:
            tipo, total = TIPO_CANCELAMENTO, p["cancelamento"]
            # A RETIRADA QUE A CRA TEM DE ANTES DO PROTESTO SAI — vazia, como
            # no exemplo oficial. Só se ela foi informada: apagar o que nunca
            # se mandou é ruído.
            antes = ja.get((tid, TIPO_RETIRADA))
            if antes is not None and antes["total_centavos"] is not None:
                desejado[TIPO_RETIRADA] = (None, "")
        else:
            tipo, total = TIPO_RETIRADA, p["retirada"]
        if total is None:
            fora.append({**quem, "motivo": (
                f"o valor R$ {int(t['valor_centavos']) / 100:.2f} não cai em "
                f"nenhuma faixa da {NOME_DO_TIPO[tipo]} na tabela "
                f"{tabela['vigencia']}")})
            continue
        desejado[tipo] = (int(total), tabela["fim"])
        mudou = []
        for tp, (tot, vig) in sorted(desejado.items()):
            antes = ja.get((tid, tp))
            if (antes is not None and antes["total_centavos"] == tot
                    and str(antes["vigencia"] or "") == vig):
                continue
            mudou.append({"tipo": tp, "total_centavos": tot, "vigencia": vig})
        if not mudou:
            em_dia += 1
            continue
        itens.append({
            **quem,
            "apresentante_codigo": str(t["apresentante_codigo"]).strip(),
            "documento": _digitos(t["documento"]),
            "data_protocolo": data_prot,
            "nosso_numero": t["nosso_numero"],
            "valor_centavos": int(t["valor_centavos"]),
            "emolumentos": mudou,
            "pedido_aberto": bool(t["pedido_aberto"]),
        })
    return {"itens": itens, "fora": fora, "retidos": retidos,
            "vigencia": tabela["vigencia"], "fim": tabela["fim"], "erro": None,
            "em_dia": em_dia}


# ------------------------------------------------------------------ a rodada


def limite_por_rodada(valor: Any = None) -> int:
    """O teto de títulos por arquivo. Só calcula.

    Vazio ou ilegível é o padrão (`LIMITE_PADRAO_POR_RODADA`) — um parâmetro
    digitado errado não pode virar «sem teto»; abaixo de 1 é 1.
    """
    texto = str(valor if valor is not None else "").strip()
    if not texto or isinstance(valor, bool):
        return LIMITE_PADRAO_POR_RODADA
    try:
        return max(1, int(texto))
    except ValueError:
        return LIMITE_PADRAO_POR_RODADA


def limite_configurado(con: Any) -> int:
    """O teto que o processo `PROTESTO_CRA_CUSTAS` tem nos parâmetros. SÓ LÊ.

    É o mesmo para a rotina e para o botão da tela. Sem o processo, ou sem o
    parâmetro (o processo que já existia nasceu com `{}`), o padrão.
    """
    bd = banco(con)
    if not bd.tem_tabela("au_processos"):
        return LIMITE_PADRAO_POR_RODADA
    linha = bd.um("SELECT parametros FROM au_processos WHERE codigo = %s",
                  (CODIGO_DA_ROTINA,))
    par = linha["parametros"] if linha else None
    if isinstance(par, str):
        try:
            par = json.loads(par or "{}")
        except ValueError:
            par = None
    return limite_por_rodada((par or {}).get("limite_por_rodada")
                             if isinstance(par, dict) else None)


def ler_filtro(valor: Any) -> list[int] | None:
    """O filtro da rodada: os números dos títulos (`pt_titulos.id`). Só calcula.

    Aceita «12, 34 56» (a tela) ou `[12, 34]` (os parâmetros do processo).
    Vazio é `None`: sem filtro. Texto que não é número é recusado com a frase —
    um filtro mal lido que virasse «sem filtro» mandaria a rodada inteira.
    """
    if valor is None:
        return None
    partes = (list(valor) if isinstance(valor, (list, tuple, set))
              else re.split(r"[\s,;]+", str(valor)))
    ids: list[int] = []
    for parte in partes:
        texto = str(parte).strip()
        if not texto:
            continue
        if not (texto.isascii() and texto.isdigit()) or int(texto) <= 0:
            raise CustasCraError(
                f"«{texto[:20]}» não é o número de um título. O filtro aceita os "
                f"números dos títulos (o da ficha, /protesto/<número>), "
                f"separados por vírgula.")
        if int(texto) not in ids:
            ids.append(int(texto))
    if len(ids) > MAXIMO_NO_FILTRO:
        raise CustasCraError(
            f"O filtro aceita até {MAXIMO_NO_FILTRO} títulos, e vieram {len(ids)}. "
            f"Para mandar muitos, tire o filtro: o teto por rodada já reparte.")
    return ids or None


def ordem_da_rodada(item: dict) -> tuple:
    """Quem vai primeiro. Só calcula.

    O título com DP ou AC da CRA em aberto (o banco esperando a custa); depois
    o apontamento mais novo (a `data_protocolo`, que é a do apontamento, ou a
    do protocolo no título do acervo); no empate, o título mais novo.
    """
    dia = datetime.strptime(item["data_protocolo"], "%d/%m/%Y").toordinal()
    return (0 if item.get("pedido_aberto") else 1, -dia, -int(item["titulo_id"]))


def rodada(con: Any, *, hoje: str, limite: Any = None, so_titulos: Any = None) -> dict:
    """O que VAI nesta rodada: os pendentes, com o filtro e o teto. SÓ LÊ.

    Devolve tudo o que `pendentes` devolve (os `itens` continuam sendo TODOS
    os pendentes) e mais: `vao`, os desta rodada, na ordem de `pendentes`
    (apresentante e protocolo — o arquivo sai agrupado); `ficam`, os
    pendentes que esperam as rodadas seguintes; `limite`; `so_titulos`, o
    filtro lido; e `filtro_sem_pendencia`, os números do filtro que não têm o
    que ir (já em dia, sem dado, ou fora da CRA). `limite=None` é o teto do
    processo (`limite_configurado`).
    """
    teto = (limite_configurado(con) if limite is None
            else limite_por_rodada(limite))
    filtro = ler_filtro(so_titulos)
    p = pendentes(con, hoje=hoje)
    candidatos = p["itens"]
    sem_pendencia: list[int] = []
    if filtro is not None:
        quero = set(filtro)
        candidatos = [i for i in candidatos if i["titulo_id"] in quero]
        achados = {i["titulo_id"] for i in candidatos}
        sem_pendencia = [t for t in filtro if t not in achados]
    # O título retido que está no filtro se diz retido (código, data e como
    # liberar), e não «sem custa a informar».
    filtro_retidos = [r for r in p.get("retidos") or []
                      if filtro is not None and r["titulo_id"] in set(filtro)]
    if filtro_retidos:
        presos = {r["titulo_id"] for r in filtro_retidos}
        sem_pendencia = [t for t in sem_pendencia if t not in presos]
    escolhidos = {i["titulo_id"] for i in sorted(candidatos, key=ordem_da_rodada)[:teto]}
    vao = [i for i in candidatos if i["titulo_id"] in escolhidos]
    return {**p, "vao": vao, "ficam": len(p["itens"]) - len(vao), "limite": teto,
            "so_titulos": filtro, "filtro_sem_pendencia": sem_pendencia,
            "filtro_retidos": filtro_retidos}


#: Como se libera um título retido — vai à tela e ao relato.
COMO_LIBERAR = ("Ele volta sozinho se o apresentante do título mudar; para "
                "mandá-lo de novo com o mesmo apresentante, peça à TI que o "
                "libere (função liberar_retido das custas da CRA).")


def frase_do_retido_no_filtro(retidos: list[dict]) -> str:
    """O título do filtro que está retido: código, data e como liberar. Só
    calcula."""
    if not retidos:
        return ""
    quais = "; ".join(
        f"título {r['titulo_id']} (protocolo {r['protocolo']}): {r['motivo']}, "
        f"recusado em {r['recusado_dia']}"
        for r in retidos[:5])
    return (f"Retido(s) por recusa da CRA que reenviar não resolve — {quais}. "
            + COMO_LIBERAR)


def montar_xml(itens: list[dict]) -> str:
    """O `userDados`: o XML do exemplo oficial. Só calcula.

    Um `<apresentante>` por código, na ordem em que aparecem; os campos na
    ordem do exemplo. Tudo em ASCII e escapado.
    """
    if not itens:
        raise CustasCraError("Não há custas a informar à CRA.")

    def el(tag: str, valor: Any, recuo: int) -> str:
        return f"{' ' * recuo}<{tag}>{escape(_ascii(valor))}</{tag}>\n"

    grupos: dict[str, list[dict]] = {}
    for item in itens:
        grupos.setdefault(item["apresentante_codigo"], []).append(item)
    partes = ['<?xml version="1.0" encoding="ISO-8859-1"?>\n',
              "<custas_titulo>\n", "  <apresentantes>\n"]
    for codigo, titulos in grupos.items():
        partes += ["    <apresentante>\n", el("codigo", codigo, 6), "      <titulos>\n"]
        for t in titulos:
            partes += ["        <titulo>\n",
                       el("protocolo", t["protocolo"], 10),
                       el("documento_devedor", t["documento"], 10),
                       el("data_protocolo", t["data_protocolo"], 10),
                       el("numero_titulo", t["numero_titulo"], 10),
                       el("nosso_numero", t["nosso_numero"], 10),
                       el("valor", _reais(t["valor_centavos"]), 10),
                       "          <emolumentos>\n"]
            for e in t["emolumentos"]:
                total = ("" if e["total_centavos"] is None
                         else _reais(e["total_centavos"]))
                partes += ["            <emolumento>\n",
                           el("tipo", e["tipo"], 14),
                           el("vigencia", e["vigencia"], 14),
                           el("total", total, 14),
                           "            </emolumento>\n"]
            partes += ["          </emolumentos>\n", "        </titulo>\n"]
        partes += ["      </titulos>\n", "    </apresentante>\n"]
    partes += ["  </apresentantes>\n", "</custas_titulo>\n"]
    return "".join(partes)


# ------------------------------------------------------------------ a resposta

_MENSAGEM = re.compile(r"<mensagem\b[^>]*>(.*?)</mensagem>", re.S | re.I)
#: `<titulo>` e não `<titulos>`: o `\b` não casa entre «titulo» e o «s».
_TITULO = re.compile(r"<titulo\b[^>]*>(.*?)</titulo>", re.S | re.I)
_CAMPO = {nome: re.compile(rf"<{nome}\b[^>]*>(.*?)</{nome}>", re.S | re.I)
          for nome in ("codigo", "descricao", "protocolo")}


def _campo(trecho: str, nome: str) -> str:
    achado = _CAMPO[nome].search(trecho)
    return unescape(achado.group(1)).strip() if achado else ""


def _lida(m: str) -> dict:
    return {"codigo": _campo(m, "codigo"), "descricao": _campo(m, "descricao"),
            "protocolo": _digitos(_campo(m, "protocolo"))}


def _respostas(bruto: str) -> tuple[list[dict], list[dict]]:
    """A resposta da CRA em `(por título, do arquivo)`. Só calcula.

    POR TÍTULO: cada `<titulo>` que traz `<mensagem>` — o protocolo é o do
    `<titulo>` (é onde a CRA o põe), e, na falta dele, o de dentro da
    mensagem; com mais de uma mensagem, vale a primeira recusa, e só é aceito
    o título em que todas são 2291/2318. Fora de `<titulo>`, a `<mensagem>`
    que traz `<protocolo>` também é de um título (a forma que se esperava
    antes da resposta real). `<titulo>` sem mensagem não diz nada, e fica de
    fora — o título continua pendente.

    DO ARQUIVO: a `<mensagem>` fora de qualquer `<titulo>` e sem protocolo.

    O título da resposta pode vir sem protocolo (`protocolo` vazio): ele não
    se casa com título nenhum do envio, e quem decide é `interpretar_resposta`.
    """
    por_titulo: list[dict] = []
    for bloco in _TITULO.findall(bruto):
        mensagens = [_lida(m) for m in _MENSAGEM.findall(bloco)]
        mensagens = [m for m in mensagens if m["codigo"]]
        if not mensagens:
            continue
        recusa = [m for m in mensagens if m["codigo"] not in CODIGOS_ATUALIZADO]
        escolhida = recusa[0] if recusa else mensagens[0]
        protocolo = (_digitos(_campo(_MENSAGEM.sub("", bloco), "protocolo"))
                     or escolhida["protocolo"])
        por_titulo.append({**escolhida, "protocolo": protocolo})
    do_arquivo: list[dict] = []
    for m in _MENSAGEM.findall(_TITULO.sub("", bruto)):
        lida = _lida(m)
        if not lida["codigo"]:
            continue
        (por_titulo if lida["protocolo"] else do_arquivo).append(lida)
    return por_titulo, do_arquivo


def _frase(m: dict) -> str:
    qual = (f"protocolo {m['protocolo']}: " if m["protocolo"]
            else "título sem protocolo legível na resposta (não se grava): ")
    return (f"{qual}{m['codigo']} "
            f"{m['descricao'] or CODIGOS_DO_MANUAL.get(m['codigo'], '')}").strip()


def interpretar_resposta(texto: str) -> dict:
    """Lê a resposta da CRA, título a título. Só calcula.

    - Só mensagens DO ARQUIVO (sem `<titulo>` e sem protocolo), todas 2291 ou
      2318 (`CODIGOS_ATUALIZADO`) → aceito o arquivo inteiro
      (`protocolos_aceitos` é `None`).
    - Mensagem do arquivo com outro código → `CraRecusou`: nada se dá por
      informado (reenviar não faz mal: a operação atualiza). É o que era.
    - Resposta POR TÍTULO (`_respostas`): aceitos são os protocolos que
      voltaram 2291/2318; os demais ficam em `recusados` (protocolo, código,
      descrição) e em `recusas` (a frase). O título da resposta SEM protocolo
      não se casa com nenhum do envio: não grava nada (nem como aceito, nem
      como retido) e só aparece na frase — pior seria gravar o título errado.
    - O protocolo que volta aceito num `<titulo>` e recusado noutro (dois
      títulos do mesmo protocolo) conta como RECUSADO: a recusa vence.
    - Por título e NENHUM aceito → `CraRecusou`, como antes, mas com
      `por_titulo=True`, os `recusados` e os `sem_protocolo` no erro, para o
      envio reter os que reenviar não resolve e a rotina dizer quais foram.
    - Resposta sem `<mensagem>` nenhuma, ou recusa geral (`<erro>`,
      `<relatorio>`) → `CraRecusou`.
    """
    bruto = str(texto or "").strip()
    o_que = "enviar as custas dos títulos"
    if not bruto:
        raise CRA.CraRecusou(f"A CRA respondeu ao {o_que} sem conteúdo.", bruto=bruto)
    por_titulo, do_arquivo = _respostas(bruto)
    if not por_titulo and not do_arquivo:
        recusa = CRA.recusa_no_return(bruto)
        if recusa:
            codigo = _campo(bruto, "codigo") or None
            raise CRA.CraRecusou(f"A CRA recusou ao {o_que}: {recusa}",
                                 bruto=bruto, codigo=codigo, motivo=recusa)
        raise CRA.CraRecusou(
            f"A CRA respondeu ao {o_que} fora do esperado: {bruto[:240]}", bruto=bruto)
    geral = [m for m in do_arquivo if m["codigo"] not in CODIGOS_ATUALIZADO]
    if geral:
        motivo = "; ".join(_frase(m) for m in geral[:10])
        raise CRA.CraRecusou(f"A CRA recusou ao {o_que}: {motivo}", bruto=bruto,
                             codigo=geral[0]["codigo"], motivo=motivo)
    if not por_titulo:
        return {"ok": True, "codigo": do_arquivo[0]["codigo"],
                "protocolos_aceitos": None, "recusas": [], "recusados": [],
                "resposta": bruto[:CORTE_DA_RESPOSTA]}
    recusados = [m for m in por_titulo
                 if m["protocolo"] and m["codigo"] not in CODIGOS_ATUALIZADO]
    # PROTOCOLO REPETIDO (dois títulos do mesmo protocolo, um por devedor):
    # se a CRA aceitou num `<titulo>` e recusou noutro, a RECUSA VENCE — não
    # se grava como informado o que ela também recusou.
    protocolos_recusados = {m["protocolo"] for m in recusados}
    aceitos = [m for m in por_titulo
               if m["protocolo"] and m["codigo"] in CODIGOS_ATUALIZADO
               and m["protocolo"] not in protocolos_recusados]
    # O título sem protocolo legível não se casa com título nenhum: fica
    # pendente, e a rodada seguinte o manda de novo (a operação atualiza).
    sem_protocolo = [m for m in por_titulo if not m["protocolo"]]
    recusas = [_frase(m) for m in recusados + sem_protocolo]
    if not aceitos:
        motivo = "; ".join(recusas[:10])
        primeiro = (recusados + sem_protocolo)[0]
        frase = (f"A CRA recusou ao {o_que}, título a título: {motivo}"
                 if recusados and not sem_protocolo else
                 f"A CRA respondeu ao {o_que} título a título, e nenhum aceito "
                 f"se casa pelo protocolo com um título do envio: {motivo}")
        erro = CRA.CraRecusou(frase, bruto=bruto,
                              codigo=primeiro["codigo"], motivo=motivo)
        erro.por_titulo = True
        erro.recusados = recusados
        erro.sem_protocolo = sem_protocolo
        erro.recusas = recusas
        raise erro
    return {"ok": not recusas,
            # O código que a CRA deu ao que aceitou (2291 ou 2318).
            "codigo": aceitos[0]["codigo"],
            # `None` = vale para o arquivo inteiro; senão, só estes protocolos.
            "protocolos_aceitos": {m["protocolo"] for m in aceitos},
            "recusas": recusas,
            # Os recusados que se casam com um título: protocolo e motivo.
            "recusados": recusados,
            "resposta": bruto[:CORTE_DA_RESPOSTA]}


# ------------------------------------------------------------------ o envio


def _agora() -> str:
    return datetime.now().replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%S")


def _reservar_nome(con: Any, dia: date) -> tuple[int | None, str, int]:
    """O nome do arquivo de hoje. SÓ LÊ.

    O ARQUIVO QUE NÃO CHEGOU À CRA REUSA O NOME: a sequência vai só até 9 por
    dia, e uma queda de rede não pode gastar uma. O que a CRA respondeu (com
    qualquer código) já tem nome dela, e o próximo leva a sequência seguinte.
    Devolve `(id do envio a reaproveitar ou None, nome, sequência)`.
    """
    ultimo = _ultimo_do_dia(con, dia)
    if ultimo and not ultimo["codigo"] and not ultimo["enviado_em"]:
        return int(ultimo["id"]), str(ultimo["nome_arquivo"]), int(ultimo["sequencia"])
    seq = int(ultimo["sequencia"]) + 1 if ultimo else 1
    return None, nome_do_arquivo(dia, seq), seq


def _ultimo_do_dia(con: Any, dia: date) -> dict | None:
    return banco(con).um(
        """SELECT id, sequencia, nome_arquivo, codigo, enviado_em
             FROM pt_cra_custas_envios WHERE dia = %s
            ORDER BY sequencia DESC LIMIT 1""", (dia.isoformat(),))


def arquivos_livres_no_dia(con: Any, dia: date) -> int:
    """Quantos arquivos de custas ainda cabem no dia (de 0 a 9). SÓ LÊ.

    O que não chegou à CRA não gastou o nome (`_reservar_nome`), e por isso
    conta como livre.
    """
    if not banco(con).tem_tabela("pt_cra_custas_envios"):
        return SEQUENCIA_MAXIMA
    ultimo = _ultimo_do_dia(con, dia)
    if not ultimo:
        return SEQUENCIA_MAXIMA
    usados = int(ultimo["sequencia"])
    if not ultimo["codigo"] and not ultimo["enviado_em"]:
        usados -= 1
    return max(0, SEQUENCIA_MAXIMA - usados)


def _casar_recusados(vao: list[dict], recusados: list[dict]) -> list[dict]:
    """Os recusados da resposta que são títulos DESTE envio. Só calcula.

    Casa pelo protocolo, como os aceitos. O protocolo que não estava no envio
    não vira nada aqui (não se retém título que não foi): fica só na frase.
    """
    por_protocolo: dict[str, dict] = {}
    for m in recusados:
        por_protocolo.setdefault(m["protocolo"], m)
    casados = []
    for item in vao:
        m = por_protocolo.get(_digitos(item["protocolo"]))
        if m is None:
            continue
        casados.append({"titulo_id": item["titulo_id"],
                        "protocolo": item["protocolo"],
                        "apresentante_codigo": item["apresentante_codigo"],
                        "codigo": m["codigo"], "descricao": m["descricao"],
                        "retido": m["codigo"] in CODIGOS_QUE_RETEM})
    return casados


def _reter(bd: Any, casados: list[dict], envio_id: int, agora: str) -> int:
    """Grava os títulos que reenviar não resolve (`CODIGOS_QUE_RETEM`).
    ESCREVE. Devolve quantos.

    Um por título; a recusa nova sobre o título liberado o retém de novo.
    """
    n = 0
    for c in casados:
        if not c["retido"]:
            continue
        n += 1
        bd.escrever(
            """INSERT INTO pt_cra_custas_retidos(titulo_id, codigo, descricao,
                   apresentante_codigo, origem, envio_id, recusado_em)
               VALUES (%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (titulo_id) DO UPDATE SET
                   codigo = EXCLUDED.codigo,
                   descricao = EXCLUDED.descricao,
                   apresentante_codigo = EXCLUDED.apresentante_codigo,
                   origem = EXCLUDED.origem,
                   envio_id = EXCLUDED.envio_id,
                   recusado_em = EXCLUDED.recusado_em,
                   liberado_em = NULL, liberado_por = NULL""",
            (c["titulo_id"], c["codigo"], (c["descricao"] or "")[:CORTE_DO_MOTIVO],
             c["apresentante_codigo"], ORIGEM, envio_id, agora))
    return n


#: Quantos títulos de fora a execução guarda nos achados (o relato diz 3).
DE_FORA_NOS_ACHADOS = 20


def _de_fora_nos_achados(fora: list[dict]) -> list[dict]:
    """Os títulos de fora como a execução os guarda: id, protocolo e motivo.
    Só calcula. Nada do devedor: o achado aparece na tela da automação."""
    return [{"titulo_id": f["titulo_id"], "protocolo": f["protocolo"],
             "motivo": f["motivo"]} for f in fora[:DE_FORA_NOS_ACHADOS]]


def _frase_dos_de_fora(fora: list[dict]) -> str:
    """«N título(s) ficaram de fora …: protocolo X (motivos)» para o relato.

    Só calcula. Antes o relato dizia só a contagem, e o AVISO de toda rodada
    não deixava saber qual título era nem o que faltava nele.
    """
    if not fora:
        return ""
    exemplos = " · ".join(f"protocolo {f['protocolo'] or '—'} ({f['motivo']})"
                          for f in fora[:3])
    mais = f" · e mais {len(fora) - 3}" if len(fora) > 3 else ""
    return (f"{len(fora)} título(s) ficaram de fora por falta de dado: "
            f"{exemplos}{mais}.")


def _frase_dos_retidos(retidos: list[dict]) -> str:
    """«N título(s) retidos …» para o relato e a tela. Só calcula."""
    if not retidos:
        return ""
    exemplos = "; ".join(f"protocolo {r['protocolo']}: {r['motivo']}"
                         for r in retidos[:3])
    mais = f"; e mais {len(retidos) - 3}" if len(retidos) > 3 else ""
    return (f"{len(retidos)} título(s) retido(s) por recusa da CRA que reenviar "
            f"não resolve ({exemplos}{mais}): não vão até mudar o apresentante "
            f"ou alguém liberar.")


def liberar_retido(con: Any, titulo_id: int, *, usuario: str | None = None) -> bool:
    """Devolve à fila o título retido. ESCREVE. `False` se não estava retido.

    A linha fica, com quem liberou e quando: a recusa continua registrada, e
    a próxima rodada manda o título de novo. Se a CRA recusar outra vez com o
    mesmo código, ele volta a ficar retido.
    """
    bd = banco(con)
    if not bd.tem_tabela("pt_cra_custas_retidos"):
        return False
    preso = bd.um("""SELECT titulo_id FROM pt_cra_custas_retidos
                      WHERE titulo_id = %s AND liberado_em IS NULL""", (int(titulo_id),))
    if not preso:
        return False
    bd.escrever("""UPDATE pt_cra_custas_retidos SET liberado_em = %s, liberado_por = %s
                    WHERE titulo_id = %s""", (_agora(), usuario, int(titulo_id)))
    return True


def enviar(transacao: Callable[[], Any], *, hoje: date | None = None,
           usuario: str | None = None, pasta=None, limite: Any = None,
           so_titulos: Any = None, quantidade_vista: int | None = None) -> dict:
    """Manda à CRA as custas novas ou mudadas — UMA RODADA. ESCREVE (no banco
    e na Central).

    `transacao` abre a transação (`db.transaction`), e não é uma conexão: a
    rede corre entre duas transações curtas. Só produção (14/10/2026).
    A rodada é a de `rodada`: no máximo `limite` títulos (`None` = o teto do
    processo), só os de `so_titulos` se vier o filtro; o resto fica para a
    rodada seguinte. Com `quantidade_vista` (a tela que pediu confirmação),
    a rodada que não tiver mais essa quantidade é recusada com
    `QuantidadeMudou`, antes de gravar ou enviar qualquer coisa.
    Devolve `{"enviado", "nome_arquivo", "titulos", "informados", "recusas",
    "recusados", "retidos", "fora", "ficam", "limite", "esgotado", "motivo",
    "envio_id"}`. `recusados` são os títulos deste envio que a CRA recusou um
    a um (com `retido` quando reenviar não resolve); `retidos`, os que nem
    foram por estarem retidos de antes. Falha de rede ou recusa da Central
    sobe como `CraError`/`CraRecusou` DEPOIS de gravada no envio; a recusa
    de TODOS os títulos, um a um, também — com `por_titulo`, `recusados` e
    `retidos_agora` no erro, e os que reenviar não resolve já retidos.
    """
    dia = hoje or date.today()
    qual = CRED.ambiente_de_uso(CRED.CRA, CRED.PRODUCAO)
    if not CRED.tem(CRED.CRA, qual, pasta):
        raise CustasCraError(
            "A credencial de PRODUÇÃO da CRA não está informada — informe-a em "
            "Administrativo → Configurações → Centrais.")
    with transacao() as con:                                 # 1. ler — curta
        p = rodada(con, hoje=dia.isoformat(), limite=limite, so_titulos=so_titulos)
        if p["erro"]:
            raise CustasCraError(p["erro"])
        vao = p["vao"]
        if quantidade_vista is not None and int(quantidade_vista) != len(vao):
            raise QuantidadeMudou(
                f"A tela mostrava {int(quantidade_vista)} título(s) nesta rodada, e "
                f"agora são {len(vao)}. Nada foi enviado — confira o quadro e "
                f"confirme de novo.")
        nada = {"enviado": False, "nome_arquivo": None, "titulos": 0,
                "informados": 0, "recusas": [], "recusados": [],
                "retidos": p.get("retidos") or [], "fora": p["fora"],
                "em_dia": p["em_dia"], "envio_id": None, "ficam": p["ficam"],
                "limite": p["limite"], "esgotado": False}
        if not vao:
            if p["so_titulos"] and p.get("filtro_retidos"):
                return {**nada, "motivo": frase_do_retido_no_filtro(
                    p["filtro_retidos"])}
            if p["so_titulos"] and p["itens"]:
                return {**nada, "motivo": (
                    "Nenhum dos títulos do filtro tem custa a informar à CRA "
                    "(já em dia, sem dado para ir, ou não vieram da CRA).")}
            return {**nada, "motivo": (f"Nada mudou: a CRA já tem as custas de "
                                       f"{p['em_dia']} título(s).")}
        if arquivos_livres_no_dia(con, dia) <= 0:
            return {**nada, "esgotado": True, "motivo": (
                f"A CRA aceita no máximo {SEQUENCIA_MAXIMA} arquivos de custas por "
                f"dia, e os de hoje já foram. Os {len(p['itens'])} título(s) "
                f"pendentes vão nas rodadas de amanhã.")}
        reaproveitar, nome, seq = _reservar_nome(con, dia)
        xml = montar_xml(vao)
        guardado = json.dumps(
            [{"titulo_id": i["titulo_id"], "protocolo": i["protocolo"],
              "emolumentos": i["emolumentos"]} for i in vao],
            ensure_ascii=False)
        bd = banco(con)
        if reaproveitar:
            bd.escrever(
                """UPDATE pt_cra_custas_envios SET conteudo=%s, titulos=%s,
                       itens_json=%s, gerado_em=%s, gerado_por=%s, erro=NULL
                    WHERE id=%s""",
                (xml, len(vao), guardado, _agora(), usuario, reaproveitar))
            envio_id = reaproveitar
        else:
            envio_id = int(bd.escrever(
                """INSERT INTO pt_cra_custas_envios(nome_arquivo, dia, sequencia,
                       conteudo, titulos, itens_json, gerado_em, gerado_por, ambiente)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
                (nome, dia.isoformat(), seq, xml, len(vao), guardado,
                 _agora(), usuario, qual))[0]["id"])

    lido = erro = None                                       # 2. a rede — sem transação
    try:
        lido = interpretar_resposta(
            CRA.enviar_custas_titulo(nome, xml, qual, pasta=pasta))
    except (CRA.CraError, CRED.CredencialError) as e:
        erro = e

    with transacao() as con:                                 # 3. gravar — curta
        bd = banco(con)
        if erro is not None:
            codigo = getattr(erro, "codigo", None)
            bruto = str(getattr(erro, "bruto", "") or "")
            bd.escrever(
                """UPDATE pt_cra_custas_envios SET codigo=%s, resposta=%s, erro=%s,
                       ambiente=%s WHERE id=%s""",
                (codigo, bruto[:CORTE_DA_RESPOSTA] or None,
                 str(erro)[:CORTE_DO_MOTIVO], qual, envio_id))
            # A CRA RECUSOU TODOS, UM A UM: nada se dá por informado, mas o
            # que reenviar não resolve (2324) fica retido já desta vez.
            if getattr(erro, "por_titulo", False):
                casados = _casar_recusados(vao, getattr(erro, "recusados", []))
                erro.retidos_agora = _reter(bd, casados, envio_id, _agora())
                erro.titulos_recusados = casados
        else:
            agora = _agora()
            aceitos = lido["protocolos_aceitos"]
            informados = 0
            for item in vao:
                if aceitos is not None and _digitos(item["protocolo"]) not in aceitos:
                    continue
                informados += 1
                for e in item["emolumentos"]:
                    bd.escrever(
                        """INSERT INTO pt_cra_custas_informadas(titulo_id, tipo,
                               total_centavos, vigencia, envio_id, informado_em)
                           VALUES (%s,%s,%s,%s,%s,%s)
                           ON CONFLICT (titulo_id, tipo) DO UPDATE SET
                               total_centavos = EXCLUDED.total_centavos,
                               vigencia = EXCLUDED.vigencia,
                               envio_id = EXCLUDED.envio_id,
                               informado_em = EXCLUDED.informado_em""",
                        (item["titulo_id"], e["tipo"], e["total_centavos"],
                         e["vigencia"], envio_id, agora))
            recusados = _casar_recusados(vao, lido.get("recusados") or [])
            retidos_agora = _reter(bd, recusados, envio_id, agora)
            bd.escrever(
                """UPDATE pt_cra_custas_envios SET enviado_em=%s, codigo=%s,
                       resposta=%s, erro=%s, ambiente=%s WHERE id=%s""",
                (agora, lido["codigo"], lido["resposta"],
                 ("; ".join(lido["recusas"])[:CORTE_DO_MOTIVO] or None),
                 qual, envio_id))
    if erro is not None:
        raise erro
    # Na resposta por título, o título do envio que não veio nela (nem aceito,
    # nem recusado) fica pendente, e a próxima rodada o manda de novo.
    sem_resposta = (len(vao) - informados - len(recusados)
                    if lido["protocolos_aceitos"] is not None else 0)
    return {"enviado": True, "nome_arquivo": nome, "titulos": len(vao),
            "informados": informados, "recusas": lido["recusas"],
            "recusados": recusados, "retidos": p.get("retidos") or [],
            "sem_resposta": max(0, sem_resposta),
            "fora": p["fora"], "em_dia": p["em_dia"], "envio_id": envio_id,
            "ficam": p["ficam"], "limite": p["limite"], "esgotado": False,
            "motivo": (f"{nome}: a CRA atualizou as custas de {informados} de "
                       f"{len(vao)} título(s)"
                       + (f"; recusou {len(lido['recusas'])}" if lido["recusas"] else "")
                       + "."
                       + _frase_das_recusas(lido["recusas"], retidos_agora)
                       + (f" {sem_resposta} título(s) sem resposta da CRA ficam "
                          f"pendentes." if sem_resposta > 0 else "")
                       + (f" Ficam {p['ficam']} para as próximas rodadas (teto de "
                          f"{p['limite']} por arquivo)." if p["ficam"] else ""))}


def _frase_das_recusas(recusas: list[str], retidos_agora: int) -> str:
    """Quais a CRA recusou e por quê, e quantos ficaram retidos. Só calcula."""
    if not recusas:
        return ""
    mais = f"; e mais {len(recusas) - 5}" if len(recusas) > 5 else ""
    frase = f" Recusados: {'; '.join(recusas[:5])}{mais}."
    if retidos_agora:
        frase += (f" {retidos_agora} ficam retidos (reenviar não resolve) até "
                  f"mudar o apresentante ou alguém liberar; os demais vão de "
                  f"novo na próxima rodada.")
    else:
        frase += " Vão de novo na próxima rodada."
    return frase


def ultimos_envios(con: Any, limite: int = 10) -> list[dict]:
    """Os últimos arquivos de custas, para a tela. SÓ LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("pt_cra_custas_envios"):
        return []
    return bd.ler(
        """SELECT id, nome_arquivo, dia, titulos, gerado_em, gerado_por,
                  enviado_em, codigo, erro
             FROM pt_cra_custas_envios ORDER BY id DESC LIMIT %s""", (int(limite),))


def envio(con: Any, envio_id: int) -> dict | None:
    """Um arquivo de custas, com o conteúdo. SÓ LÊ."""
    return banco(con).um("SELECT * FROM pt_cra_custas_envios WHERE id=%s",
                         (int(envio_id),))


# ------------------------------------------------------------------ a rotina

CATALOGO = (
    {"codigo": CODIGO_DA_ROTINA,
     "nome": "CRA — custas dos títulos (retirada e cancelamento)",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_cra_custas.rodar",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["12:00", "17:30"]},
     # O teto por arquivo (T039). O processo que já existia nasceu com `{}`
     # e `semear` não mexe nele: lá vale o mesmo padrão, pelo código.
     "parametros": {"limite_por_rodada": LIMITE_PADRAO_POR_RODADA},
     "descricao": (
         "Informa à CRA (operação CustasTitulo) quanto custa retirar cada título "
         "apontado e cancelar cada protesto — só os novos e os que mudaram. Com "
         "«pode agir», envia; desligado, conta o que iria. Os valores são os da "
         "tabela do dia, os mesmos do retorno e do arquivo da CENPROT. Cada "
         "rodada leva no máximo «limite_por_rodada» títulos (o resto vai na "
         "seguinte), primeiro os com desistência ou autorização da CRA em "
         "aberto; «so_titulos» (lista de números) restringe a rodada.")},
)


def _auditar(contexto, r: dict) -> None:
    log = getattr(contexto.db, "log", None)
    if log is None or not r.get("envio_id"):
        return
    import identidade_do_robo as IDR
    log(None, "automação", "PROTESTO_CRA_CUSTAS_ENVIADAS", "pt_cra_custas_envios",
        int(r["envio_id"]),
        {"nome_arquivo": r.get("nome_arquivo"), "titulos": r.get("titulos"),
         "informados": r.get("informados"), "recusas": len(r.get("recusas") or []),
         "ficam": r.get("ficam"), "limite": r.get("limite"),
         "pela_rotina": CODIGO_DA_ROTINA},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def rodar(contexto) -> dict:
    """O processo PROTESTO_CRA_CUSTAS. Envia (com `pode_agir`) ou conta.

    Uma rodada por execução: no máximo `parametros.limite_por_rodada` títulos
    (sem ele, `LIMITE_PADRAO_POR_RODADA`), e só os de `parametros.so_titulos`
    se o filtro estiver lá. Sem «pode agir», conta o que a rodada levaria.

    A SITUAÇÃO (T048, 04/12/2026): a recusa de títulos com aceitos ao lado é
    AVISO, com os protocolos e o motivo; o título do envio sem resposta da CRA
    também. Sem nenhum aceito, é AVISO só quando todos os recusados são de
    código que retém (2324), e ERRO nos demais. ERRO também para o que impede
    a rodada: rede, recusa do arquivo inteiro. O título retido
    (`pt_cra_custas_retidos`) mantém a rodada em AVISO enquanto não for
    resolvido, como o título sem dado para ir.
    """
    processo = getattr(contexto, "processo", None) or {}
    pode_agir = bool(processo.get("pode_agir"))
    par = processo.get("parametros") or {}
    if not isinstance(par, dict):
        par = {}
    limite = limite_por_rodada(par.get("limite_por_rodada"))
    so_titulos = par.get("so_titulos")
    pasta = getattr(contexto, "pasta_dados", None)
    hoje = contexto.agora.date()
    if not CRED.tem(CRED.CRA, CRED.PRODUCAO, pasta):
        return {"situacao": "AVISO", "erro": "credencial não cadastrada",
                "relato": ("A credencial da CRA não está cadastrada — as custas "
                           "não têm como ir. Cadastre-a em Administrativo → "
                           "Configurações → Centrais."),
                "achados": [], "acoes": []}
    if not pode_agir:
        try:
            with contexto.db.connect() as con:
                p = rodada(con, hoje=hoje.isoformat(), limite=limite,
                           so_titulos=so_titulos)
        except Exception as erro:  # noqa: BLE001 — «não mediu» não é «zero»
            return {"situacao": "ERRO", "erro": f"{type(erro).__name__}: {erro}"[:500],
                    "relato": f"Não deu para medir as custas a informar: {erro}"[:600],
                    "achados": [], "acoes": []}
        if p["erro"]:
            return {"situacao": "ERRO", "erro": p["erro"][:500],
                    "relato": f"As custas não se calculam: {p['erro']}"[:600],
                    "achados": [], "acoes": []}
        retidos = p.get("retidos") or []
        achados = [{"a_informar": len(p["itens"]), "nesta_rodada": len(p["vao"]),
                    "limite": p["limite"], "filtro": p["so_titulos"],
                    "fora": len(p["fora"]), "retidos": len(retidos),
                    "em_dia": p["em_dia"],
                    "fora_titulos": _de_fora_nos_achados(p["fora"])}]
        if p["itens"]:
            filtro = (f", só os {len(p['so_titulos'])} do filtro"
                      if p["so_titulos"] else "")
            return {"situacao": "AVISO", "achados": achados, "acoes": [],
                    "relato": (f"{len(p['itens'])} título(s) com custas a informar "
                               f"à CRA ({len(p['fora'])} sem dado para ir). A "
                               f"próxima rodada levaria {len(p['vao'])} (teto de "
                               f"{p['limite']} por arquivo{filtro}); {p['ficam']} "
                               f"ficam para as seguintes. Ligue «pode agir» para "
                               f"a rotina enviar, ou envie em Protesto → CRA pela "
                               f"API." + (" " + _frase_dos_retidos(retidos)
                                          if retidos else ""))[:600]}
        if retidos:
            return {"situacao": "AVISO", "achados": achados, "acoes": [],
                    "relato": (f"A CRA tem as custas em dia ({p['em_dia']} "
                               f"título(s)). " + _frase_dos_retidos(retidos))[:600]}
        return {"situacao": "OK", "achados": achados, "acoes": [],
                "relato": f"A CRA tem as custas em dia ({p['em_dia']} título(s))."}
    try:
        r = enviar(contexto.db.transaction, hoje=hoje,
                   usuario=QUEM_ENVIA_PELA_ROTINA, pasta=pasta,
                   limite=limite, so_titulos=so_titulos)
    except CRA.CraRecusou as erro:
        if not getattr(erro, "por_titulo", False):
            return _rodada_com_erro(erro)
        # NENHUM TÍTULO ACEITO, A RESPOSTA TÍTULO A TÍTULO: nada foi gravado
        # como informado. AVISO só quando TODOS os recusados são de código que
        # reenviar não resolve (2324) e já ficaram retidos: a rodada correu, e
        # o que falta é cadastro, não conserto. Qualquer outro código (2292,
        # 2196, desconhecido) ou título sem protocolo legível é ERRO: pode ser
        # defeito do arquivo, e ninguém o veria num AVISO de toda rodada.
        retidos_agora = int(getattr(erro, "retidos_agora", 0) or 0)
        recusas = list(getattr(erro, "recusas", None) or [erro.motivo or str(erro)])
        recusados = list(getattr(erro, "recusados", None) or [])
        so_retem = (bool(recusados) and not getattr(erro, "sem_protocolo", None)
                    and all(m["codigo"] in CODIGOS_QUE_RETEM for m in recusados))
        relato = ("Nenhum título desta rodada foi aceito pela CRA; nada foi "
                  "gravado como informado." + _frase_das_recusas(recusas, retidos_agora))
        achados = [{"informados": 0, "recusas": recusas[:20],
                    "retidos_agora": retidos_agora}]
        if not so_retem:
            return {"situacao": "ERRO", "erro": f"{type(erro).__name__}: {erro}"[:500],
                    "relato": relato[:600], "achados": achados, "acoes": []}
        return {"situacao": "AVISO", "erro": None, "relato": relato[:600],
                "achados": achados, "acoes": []}
    except Exception as erro:  # noqa: BLE001 — a falha vira ERRO com o motivo
        return _rodada_com_erro(erro)
    _auditar(contexto, r)
    retidos = r.get("retidos") or []
    achados = [{"titulos": r["titulos"], "informados": r["informados"],
                "recusas": r["recusas"][:20], "fora": len(r["fora"]),
                "retidos": len(retidos),
                "em_dia": r["em_dia"], "ficam": r["ficam"], "limite": r["limite"],
                "fora_titulos": _de_fora_nos_achados(r["fora"])}]
    acoes = ([{"acao": "enviou as custas à CRA", "arquivo": r["nome_arquivo"],
               "titulos": r["titulos"], "informados": r["informados"]}]
             if r["enviado"] else [])
    situacao = ("AVISO" if (r["recusas"] or r["fora"] or r["esgotado"]
                            or retidos or r.get("sem_resposta")) else "OK")
    relato = r["motivo"]
    if r["fora"]:
        relato += " " + _frase_dos_de_fora(r["fora"])
    if retidos:
        relato += " " + _frase_dos_retidos(retidos)
    return {"situacao": situacao, "relato": relato[:600],
            "achados": achados, "acoes": acoes}


def _rodada_com_erro(erro: Exception) -> dict:
    return {"situacao": "ERRO", "erro": f"{type(erro).__name__}: {erro}"[:500],
            "relato": (f"As custas NÃO foram à CRA: {erro}. Veja em "
                       f"Protesto → CRA pela API.")[:600],
            "achados": [], "acoes": []}
