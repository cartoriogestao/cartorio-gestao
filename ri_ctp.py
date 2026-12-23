"""
CTP — Comunicacao de Transacoes as Prefeituras.

O QUE E
    Arquivo mensal que o cartorio transmite a CENSEC, e por meio dela aos
    municipios, com todas as transacoes imobiliarias do mes. E o cumprimento do
    dever de comunicar ao Municipio as transacoes imobiliarias (Lei 8.935/1994,
    art. 30, XI), canalizado pelo modulo CTP da CENSEC por forca do Provimento
    CNJ 174/2024.

DE ONDE VEIO O LAYOUT
    Da especificacao publicada pelo CNB-CF ("CTP - Especificacao dos campos de
    carga", versao 1.3, de 24/10/2025), que por sua vez segue o Manual da DOI
    v1.1 de 30/04/2025. Os codigos das tabelas de dominio abaixo sao os de la.

DUAS RESSALVAS QUE PRECISAM SER LIDAS ANTES DE USAR
    1. Na especificacao publicada, a tabela de dominio de `tipoServico` traz
       uma unica opcao — "1 - Notarial" — e a de `tipoAto` traz "Escritura" e
       "Procuracao". O texto do proprio documento fala em "tres tipos de
       servico" e ha campos claramente registrais (CNM, transcricao, data de
       lavratura/registro/averbacao), mas os codigos registrais nao estao
       publicados. Por isso `tipoServico` e `tipoAto` saem configuraveis, com
       o valor notarial como padrao. CONFERIR COM A CENSEC ANTES DA PRIMEIRA
       REMESSA.
    2. Nada aqui transmite. Gera o arquivo JSON para conferencia e envio pela
       tela da CENSEC. Transmissao por API exigiria credencial da serventia.

O QUE O SISTEMA NAO TEM E PRECISA SER DIGITADO
    Valor do negocio, base de calculo do ITBI/ITCMD, forma de pagamento, data
    do negocio juridico e percentual transacionado nao estao na matricula.
    Sao digitados na tela da CTP e guardados em ri_ctp_itens — nunca no teor
    do ato, que e imutavel.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from typing import Any

from ri_naturezas import operacao_ctp as operacao_sauin

# ---------------------------------------------------------------- dominios

TIPO_DECLARACAO_ORIGINAL = "0"

# O CODIGO IBGE DO MUNICIPIO que vai na CTP/DOI. Fica configuravel
# (`ri_codigo_ibge`), e nao fixo no codigo, porque o imovel pode estar em
# municipio limitrofe. Ate 11/10/2026 o padrao era o municipio desta casa
# escrito aqui; agora, sem `ri_codigo_ibge`, vale a configuracao do IBGE que a
# casa ja tem (`ibge_uf` + `ibge_municipio`) — o mesmo codigo, sem o literal
# (sanitizacao B2).
CODIGO_IBGE_PADRAO = ""


def codigo_ibge_da_casa(get_setting) -> str:
    """`ri_codigo_ibge`, ou `ibge_uf` (2) + `ibge_municipio` (5). Vazio se
    nenhum dos dois estiver configurado."""
    explicito = str(get_setting("ri_codigo_ibge", "") or "").strip()
    if explicito:
        return explicito
    uf = str(get_setting("ibge_uf", "") or "").strip()
    mun = str(get_setting("ibge_municipio", "") or "").strip()
    if uf and mun:
        return uf.zfill(2) + mun.zfill(5)
    return CODIGO_IBGE_PADRAO

TIPO_SERVICO = {"1": "Notarial"}
TIPO_ATO = {"1": "Escritura", "2": "Procuração"}

# tipoOperacaoImobiliaria. Os desativados na DOI v1.1 ficam de fora de
# proposito: oferecer na tela um codigo que a CENSEC recusa so gera retrabalho.
TIPO_OPERACAO = {
    "11": "Compra e venda",
    "13": "Permuta",
    "15": "Adjudicação",
    "19": "Dação em pagamento",
    "21": "Distrato de negócio",
    "31": "Procuração em causa própria",
    "33": "Promessa de compra e venda",
    "35": "Promessa de cessão de direitos",
    "37": "Cessão de direitos",
    "39": "Outras operações imobiliárias",
    "41": "Alienação por iniciativa particular ou leilão judicial",
    "45": "Incorporação e loteamento",
    "47": "Integralização / subscrição de capital",
    "55": "Doação em adiantamento da legítima",
    "56": "Aforamento",
    "57": "Casamento em comunhão universal de bens",
    "58": "Cisão total ou parcial",
    "59": "Compra e venda de imóvel gravado por enfiteuse",
    "60": "Concessão de direito real de uso (CDRU)",
    "61": "Concessão de uso especial para fins de moradia (CUEM)",
    "62": "Consolidação da propriedade em nome do fiduciário",
    "63": "Desapropriação para fins de reforma agrária",
    "64": "Desapropriação, exceto para reforma agrária",
    "65": "Direito de laje",
    "66": "Direito de superfície",
    "67": "Doação, exceto em adiantamento de legítima",
    "68": "Incorporação",
    "69": "Inventário",
    "70": "Partilha — separação, divórcio ou união estável",
    "71": "Retorno de capital próprio na extinção de pessoa jurídica",
    "72": "Retorno de capital próprio, exceto na extinção de pessoa jurídica",
    "73": "Título de domínio — TD",
    "74": "Usucapião",
}

FORMA_PAGAMENTO = {
    "5": "Quitado à vista",
    "7": "A prazo",
    "9": "Não se aplica",
    "10": "Quitado a prazo",
    "11": "Quitado sem informação da forma de pagamento",
}

TIPO_PARTE_TRANSACIONADA = {"1": "Percentual (%)", "2": "Área (ha/m²)"}

DESTINACAO = {"1": "Urbano", "3": "Rural"}

MOTIVO_SEM_NI = {"1": "Sem CPF/CNPJ — decisão judicial", "2": "Não consta no documento"}

REGIME_BENS = {
    "1": "Separação de bens",
    "2": "Comunhão parcial de bens",
    "3": "Comunhão universal de bens",
    "4": "Participação final nos aquestos",
    "5": "Separação obrigatória",
}

# tipoImovel. Fora os desativados na DOI v1.1.
TIPO_IMOVEL = {
    "15": "Loja", "31": "Galpão", "65": "Apartamento", "67": "Casa",
    "69": "Fazenda / sítio / chácara", "71": "Terreno / fração",
    "73": "Sala ou loja", "89": "Outros", "90": "Sala", "91": "Conjunto de salas",
    "92": "Sobreloja", "93": "Vaga de garagem", "94": "Laje",
    "95": "Estacionamento", "96": "Barraco",
}

TIPO_IMOVEL_PADRAO_RURAL = "69"
TIPO_IMOVEL_PADRAO_URBANO = "71"


# ------------------------------------------------- de que ato sai a CTP

# Modelo do sistema -> operacao imobiliaria da CTP. Modelo que nao esta aqui
# NAO gera comunicacao: hipoteca, penhora, indisponibilidade, clausulas,
# georreferenciamento e afins nao sao transacao imobiliaria.
OPERACAO_POR_MODELO = {
    "R-COMPRA-VENDA": "11",
    "R-PERMUTA": "13",
    "R-ADJUDICACAO": "15",
    "R-DOACAO": "67",
    "R-ARREMATACAO": "41",
    "R-PARTILHA": "70",
    "R-INTEGRALIZACAO": "47",
    "R-TITULO-DOMINIO": "73",
    "R-USUCAPIAO": "74",
}

# Quando o ato nao guarda o codigo do modelo — todo o acervo herdado esta
# assim — resta ler a natureza em texto livre. E palpite, e a tela diz que e.
PISTAS_NATUREZA = (
    ("legitimação fundiária", "39"),
    ("compra e venda", "11"), ("compra/venda", "11"), ("permuta", "13"),
    ("adjudica", "15"), ("dacao", "19"), ("dação", "19"), ("distrato", "21"),
    ("promessa de compra", "33"), ("promessa de cess", "35"),
    ("cessao de direitos", "37"), ("cessão de direitos", "37"),
    ("arremata", "41"), ("leilao", "41"), ("leilão", "41"),
    ("loteamento", "45"), ("integraliza", "47"), ("subscri", "47"),
    ("adiantamento da legitima", "55"), ("adiantamento da legítima", "55"),
    ("enfiteuse", "59"), ("aforamento", "56"),
    ("direito real de uso", "60"), ("uso especial", "61"),
    ("consolida", "62"), ("desapropria", "64"),
    ("laje", "65"), ("superficie", "66"), ("superfície", "66"),
    ("doacao", "67"), ("doação", "67"),
    ("inventario", "69"), ("inventário", "69"),
    ("partilha", "70"), ("divorcio", "70"), ("divórcio", "70"),
    ("titulo de dominio", "73"), ("título de domínio", "73"),
    ("usucapi", "74"),
)


def _sem_acento(texto: Any) -> str:
    s = "" if texto is None else str(texto)
    s = unicodedata.normalize("NFD", s)
    return "".join(c for c in s if unicodedata.category(c) != "Mn").lower()


# A PARTILHA DO INVENTÁRIO É 69, E NÃO 70 — DOI de 11/2026 (04/12/2026). O modelo
# `R-PARTILHA` serve ao inventário, ao divórcio e à dissolução, e saía sempre 70
# (separação/divórcio). O título diz qual é: inventário, espólio ou herança é 69.
# A palavra do divórcio vence, porque a partilha do divórcio cita a herança que não se
# comunica, e o inventário não cita divórcio.
_PISTAS_DA_SUCESSAO = ("inventari", "espolio", "heranca", "causa mortis", "arrolamento",
                       "de cujus", "sobrepartilha")
_PISTAS_DO_DIVORCIO = ("divorci", "separacao", "dissolucao", "uniao estavel")


def _partilha_da_sucessao(ato: dict) -> bool:
    texto = _sem_acento(f"{ato.get('natureza_titulo') or ''} "
                        f"{re.sub(r'<[^<>]+>', ' ', str(ato.get('teor') or ''))}")
    return (any(p in texto for p in _PISTAS_DA_SUCESSAO)
            and not any(p in texto for p in _PISTAS_DO_DIVORCIO))


def operacao_sugerida(ato: dict) -> tuple[str, str]:
    """Devolve (codigo, origem_do_palpite). Codigo vazio = nao e transacao.

    Tres caminhos, do mais confiavel para o menos:
      1. o modelo usado na lavratura — certeza;
      2. a natureza batendo exatamente com o vocabulario do SAUIN — certeza;
      3. pista no texto livre — palpite, e a tela diz que e.
    A partilha (70) que o título mostra ser de inventário vira 69, em qualquer caminho.
    """
    codigo, origem = _operacao_sugerida(ato)
    if codigo == "70" and _partilha_da_sucessao(ato):
        return "69", origem
    return codigo, origem


def _operacao_sugerida(ato: dict) -> tuple[str, str]:
    codigo = (ato.get("modelo_codigo") or "").strip().upper()
    if codigo in OPERACAO_POR_MODELO:
        return OPERACAO_POR_MODELO[codigo], "modelo"

    natureza = (ato.get("natureza_titulo") or "").strip()
    if natureza:
        op = operacao_sauin(natureza)
        if op:
            return op, "sauin"
        texto = _sem_acento(natureza)
        for pista, alvo in PISTAS_NATUREZA:
            if _sem_acento(pista) in texto:
                return alvo, "natureza"
    return "", ""


# ------------------------------------------------------------- utilitarios

def so_digitos(valor: Any) -> str:
    return "".join(c for c in ("" if valor is None else str(valor)) if c.isdigit())


def _decimal(valor: Any, *, casas: int = 2) -> float | None:
    """Lê um decimal em notação brasileira. Valores monetários usam duas casas."""
    s = ("" if valor is None else str(valor)).strip()
    if not s:
        return None
    s = re.sub(r"[^\d,.\-]", "", s)
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return round(float(s), casas)
    except ValueError:
        return None


def codigo_de_tabela(valor: Any) -> str:
    """O código de uma tabela de domínio SEMPRE como texto: 69 -> «69».

    O layout do DOI-Web declara toda tabela (`tipoImovel`, `formaPagamento`…)
    como string, e o validador da Receita recusa o número: «/tipoImovel:
    integer encontrado, string esperado» (DOI de 11/2026, escritura de imóvel
    rural). A coluna `nt_ato_imoveis.tipo_imovel` é INTEGER e devolve o número.
    """
    if valor is None or isinstance(valor, bool):
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return str(valor).strip()


def _area(valor: Any) -> float | None:
    v = _decimal(valor)
    return v if v and v > 0 else None


def _bool(valor: Any) -> bool:
    return str(valor).strip().lower() in ("1", "true", "on", "sim", "s")


# «NÃO CONSTA» NA PARTICIPAÇÃO — 04/12/2026.
#
#   O título que não diz a fração de cada vendedor (a R-3 de uma compra e
#   venda de 01/2026, declarada com atraso) travava a declaração: a
#   conferência pedia um percentual, e o único jeito de passar era inventar
#   um. O layout do DOI-Web tem a saída honesta,
#   `indicadorNaoConstaParticipacaoOperacao`, e `_pessoa` já a emitia quando
#   faltava o número. Faltava a tela poder DIZER «não consta» — que é
#   diferente de «ninguém digitou».
#
#   O valor guardado é este texto, no mesmo campo do percentual: quem lê a
#   ficha vê o que foi decidido, e nenhum número sai daqui.
NAO_CONSTA = "NÃO CONSTA"


def participacao_nao_consta(valor: Any) -> bool:
    """O campo da participação diz «não consta» (com ou sem acento e caixa)."""
    s = _sem_acento(valor).strip().replace("_", " ")
    return s in ("nao consta", "n/c", "nc")


def participacao_da_parte(parte: dict, dados: dict | None = None) -> Any:
    """O que vale como participação da parte: o «não consta» marcado na tela
    ganha de tudo; senão o percentual gravado na parte, senão o da tela."""
    da_tela = (dados or {}).get(f"participacao_{parte.get('id')}")
    if participacao_nao_consta(da_tela):
        return NAO_CONSTA
    return parte.get("participacao") or da_tela


# ------------------------------------------------------------ conferencia

def conferir(ato: dict, m: dict, partes: list[dict], dados: dict) -> list[str]:
    """Lista o que impede a inclusao do ato na carga.

    Devolve texto de gente, nao nome de campo: quem le a tela e o escrevente,
    nao o programador.
    """
    faltas: list[str] = []

    if not (dados.get("operacao") or "").strip():
        faltas.append("tipo de operação imobiliária não definido")
    if not (ato.get("data_ato") or "").strip():
        faltas.append("ato sem data")
    if not (dados.get("data_negocio") or "").strip():
        faltas.append("data do negócio jurídico não informada")

    if _decimal(dados.get("valor_operacao")) is None and not _bool(dados.get("valor_operacao_nao_consta")):
        faltas.append("valor da operação não informado (ou marque «não consta»)")
    if _decimal(dados.get("valor_base_itbi")) is None and not _bool(dados.get("valor_base_itbi_nao_consta")):
        faltas.append("base de cálculo do ITBI/ITCMD não informada (ou marque «não consta»)")
    if (dados.get("forma_pagamento") or "") not in FORMA_PAGAMENTO:
        faltas.append("forma de pagamento não informada")

    faltas += _faltas_do_imovel(m, dados)

    alienantes = [p for p in partes if _papel(p) == "ALIENANTE"]
    adquirentes = [p for p in partes if _papel(p) == "ADQUIRENTE"]
    if not alienantes:
        faltas.append("nenhuma parte marcada como transmitente")
    if not adquirentes:
        faltas.append("nenhuma parte marcada como adquirente")
    for p in alienantes + adquirentes:
        if not so_digitos(p.get("documento_numero")) and not (dados.get("motivo_sem_ni") or ""):
            faltas.append(f"{p.get('nome')} sem CPF/CNPJ — informe o motivo")
            break
    return faltas


def _faltas_do_imovel(m: dict, dados: dict) -> list[str]:
    """O cadastro do imóvel que a CTP e a DOI pedem. É também a trava do registro
    de transmissão (`faltas_do_cadastro`): uma régua só para as duas pontas."""
    faltas: list[str] = []
    if not so_digitos(m.get("numero")):
        faltas.append("matrícula sem número utilizável")
    if not (m.get("cidade") or "").strip() and not so_digitos(dados.get("codigo_ibge")):
        faltas.append("município do imóvel não identificado")

    rural = (m.get("rural_urbano") or "").upper().startswith("R")
    if rural:
        if not (m.get("incra") or m.get("ccir") or dados.get("codigo_incra")):
            faltas.append("imóvel rural sem código do INCRA")
        if not (m.get("descricao_perimetro") or m.get("logradouro") or dados.get("localizacao")):
            faltas.append("imóvel rural sem dados de localização")
    else:
        if not (m.get("logradouro") or "").strip():
            faltas.append("imóvel urbano sem logradouro")
        if not (m.get("bairro") or "").strip():
            faltas.append("imóvel urbano sem bairro")
        if not so_digitos(m.get("cep")):
            faltas.append("imóvel urbano sem CEP")

    if _area(m.get("area_valor")) is None and not _bool(dados.get("area_nao_consta")):
        faltas.append("área do imóvel não informada (ou marque «não consta»)")
    return faltas


# ------------------------------------------- o cadastro no registro de transmissão
#
# O REGISTRO DE TRANSMISSÃO SÓ SE LAVRA COM O CADASTRO QUE A DOI E A CTP PEDEM —
# DOI de 11/2026, pedido do titular em 04/12/2026 («garanta que esses erros não
# aconteçam mais»). Dois R-02 de matrículas rurais foram lavrados com o cadastro vazio,
# e o sistema tratou os imóveis como urbanos, sem área, INCRA, CIB nem município. Duas
# urbanas tinham na área só a medida da frente (11 m² e 8 m²), vinda da importação, e
# estavam sem logradouro, bairro e CEP. A régua é a da CTP (`_faltas_do_imovel`), mais a
# pergunta que ela supunha respondida: rural ou urbano.

ONDE_CORRIGIR_O_CADASTRO = "corrija em «Editar cadastro» da matrícula e lavre de novo"


def faltas_do_cadastro(m: dict) -> list[str]:
    """O que falta no cadastro da matrícula para a DOI e a CTP do ato de transmissão."""
    faltas: list[str] = []
    ru = (m.get("rural_urbano") or "").strip().upper()
    if not ru.startswith(("R", "U")):
        faltas.append("o cadastro não diz se o imóvel é rural ou urbano")
        if not so_digitos(m.get("numero")):
            faltas.append("matrícula sem número utilizável")
        if not (m.get("cidade") or "").strip():
            faltas.append("município do imóvel não identificado")
        if _area(m.get("area_valor")) is None:
            faltas.append("área do imóvel não informada")
    else:
        faltas += [f.replace(" (ou marque «não consta»)", "")
                   for f in _faltas_do_imovel(m, {})]
    cib = re.sub(r"[^0-9A-Za-z]", "", str(m.get("cib") or m.get("nirf") or ""))
    if cib and len(cib) != 8:
        faltas.append("o CIB do imóvel não tem oito caracteres")
    return faltas


# «frente com 11,00 m» e «11,00 m de frente»: as duas redações.
_FRENTE = re.compile(r"frente[^\d]{0,60}?(\d+(?:[.,]\d+)?)\s*(?:m\b|metros)"
                     r"|(\d+(?:[.,]\d+)?)\s*(?:m|metros)\.?\s+(?:de\s+)?frente", re.I)


def avisos_do_cadastro(m: dict) -> list[str]:
    """A área que parece errada: não impede, mas a DOI declararia o número como está."""
    avisos: list[str] = []
    area = _area(m.get("area_valor"))
    if area is None:
        return avisos
    unidade = (m.get("area_unidade") or "").lower()
    urbano = not (m.get("rural_urbano") or "").upper().startswith("R")
    if urbano and "ha" not in unidade and area < 20:
        avisos.append(f"a área do imóvel é {m.get('area_valor')} m², menor que 20 m²: confira "
                      "se não entrou só uma das medidas")
    texto = re.sub(r"<[^<>]+>", " ", f"{m.get('descricao_perimetro') or ''} {m.get('teor') or ''}")
    frente = _FRENTE.search(texto)
    if frente and _decimal(frente.group(1) or frente.group(2)) == area:
        avisos.append(f"a área do imóvel ({m.get('area_valor')}) é igual à medida da frente "
                      "na descrição: confira se a importação não trouxe só a frente")
    return avisos


# O endereço que a CTP lê quando a matrícula se encerrou no mesmo mês, com transporte para
# a matrícula nova (DOI de 11/2026): a ficha encerrada não aceita edição, e o ato do mês
# ficava sem logradouro, bairro e CEP.
CAMPOS_DO_ENDERECO = ("logradouro", "numero_predial", "complemento_endereco", "bairro",
                      "cep", "cidade", "uf")


def cadastro_para_a_ctp(m: dict, destino: dict | None, dados: dict) -> dict:
    """O cadastro que a CTP e a DOI do ato usam. Só calcula.

    Na ordem: o que a própria matrícula tem; o que falta nela e a matrícula para onde ela
    foi transportada tem; e, acima dos dois, o endereço digitado no próprio ato da CTP.
    """
    saida = dict(m)
    if destino:
        for campo in CAMPOS_DO_ENDERECO:
            if not str(saida.get(campo) or "").strip() and str(destino.get(campo) or "").strip():
                saida[campo] = destino[campo]
    for campo in CAMPOS_DO_ENDERECO:
        if str(dados.get(campo) or "").strip():
            saida[campo] = dados[campo].strip()
    return saida


# ------------------------------------------------------------ a data do negócio
#
# A DATA DO NEGÓCIO É A DO TÍTULO, E NÃO A DO REGISTRO — DOI de 11/2026: a CTP saiu com
# 30/11 (o registro) onde o título era a escritura de 12/11. O teor dos modelos diz
# «escritura pública lavrada em [DATA]» e «formal de partilha expedido em [DATA]».
_MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
          "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11,
          "dezembro": 12}
_DATA_DO_TITULO = re.compile(
    r"(?:lavrad|expedid|datad|firmad|celebrad|passad|assinad|outorgad)[oa]s?\s+"
    r"(?:em|de|aos?)\s+(?:(\d{1,2})[/.](\d{1,2})[/.](\d{4})"
    r"|(\d{1,2})\s*(?:º|o)?\s+de\s+([a-zç]+)\s+de\s+(\d{4}))", re.I)


def data_do_titulo(teor: Any) -> str:
    """A data do título lida do teor, em AAAA-MM-DD. Vazio quando não há."""
    texto = _sem_acento(re.sub(r"<[^<>]+>", " ", str(teor or "")))
    for achado in _DATA_DO_TITULO.finditer(texto):
        try:
            if achado.group(1):
                d = date(int(achado.group(3)), int(achado.group(2)), int(achado.group(1)))
            else:
                mes = _MESES.get(achado.group(5).lower())
                if not mes:
                    continue
                d = date(int(achado.group(6)), mes, int(achado.group(4)))
        except ValueError:
            continue
        return d.isoformat()
    return ""


def _papel(parte: dict) -> str:
    """Traduz o papel gravado na parte para o vocabulario da CTP.

    ESTA E DO REGISTRO DE IMOVEIS, E LE `ri_partes.papel` — vocabulario
    CONTROLADO, medido em 28/08/2026: `proprietario` em 3.894 das 3.992
    linhas, `adquirente` em 1, vazio em 96. Ali `proprietario` quer dizer
    «dono de registro», ao lado de `proprietario_ativo`.

    A DAS NOTAS E OUTRA — `notas_doi.lado_da_parte` —, e le a `qualificacao`
    de `nt_ato_partes`, que e CAMPO LIVRE: 24 formas em 88 linhas, com
    procurador, testemunha e representante no meio.

    AS DUAS RESPONDEM A MESMA PERGUNTA E FICAM SEPARADAS DE PROPOSITO, porque
    a mesma palavra nao quer dizer a mesma coisa nas duas tabelas: juntá-las
    faria os 3.894 donos de registro virarem alienantes de uma hora para
    outra. Ha teste que guarda a separacao — se um dia as duas tabelas
    passarem a falar a mesma lingua, junte, e apague os dois avisos juntos.
    """
    p = _sem_acento(parte.get("papel"))
    # QUEM ACOMPANHA UMA PARTE NÃO É PARTE — 21/10/2026, na DOI de 09/2026:
    # «cônjuge do adquirente» CONTÉM «adquirente», e a cônjuge do comprador da
    # [n.] entrava como segunda compradora. É a armadilha do «procurador do
    # vendedor» das Notas (`notas_doi.lados_das_partes`), deste lado. O
    # descarte vem ANTES da procura.
    if p.lstrip().startswith(("conjuge", "procurador", "representante",
                              "testemunha", "anuente", "interveniente")):
        return ""
    if any(t in p for t in ("transmitente", "alienante", "vendedor", "outorgante",
                            "doador", "cedente", "executado", "fiduciante")):
        return "ALIENANTE"
    if any(t in p for t in ("adquirente", "comprador", "outorgado", "donatario",
                            "cessionario", "arrematante", "adjudicat", "herdeiro",
                            "usucapiente", "fiduciario", "beneficiario")):
        return "ADQUIRENTE"
    return ""


# ------------------------------------------------------------ montagem

def percentual(valor):
    """Percentual da DOI tem até quatro casas. Não use o arredondamento monetário."""
    texto = str(valor or "").strip().rstrip("%").strip()
    if not re.fullmatch(r"[0-9]{1,3}(?:[.,][0-9]{1,4})?", texto):
        return None
    n = float(texto.replace(",", "."))
    return n if 0 < n <= 100 else None


def _pessoa(parte: dict, dados: dict) -> dict:
    ni = so_digitos(parte.get("documento_numero"))
    reg: dict[str, Any] = {"indicadorNiIdentificado": bool(ni)}
    if ni:
        reg["ni"] = ni
    else:
        reg["motivoNaoIdentificacaoNi"] = (dados.get("motivo_sem_ni") or "2")

    # A PARTICIPAÇÃO DIGITADA NA TELA TAMBÉM VALE — `notas_doi.conferir_do_ctp`
    # já a aceitava (`participacao_<id>`), e o arquivo saía com «não consta»:
    # a conferência aprovava o que o papel não levava (21/10/2026).
    bruto = participacao_da_parte(parte, dados)
    # Na CTP e na DOI o percentual admite quatro casas decimais.
    participacao = percentual(bruto)
    if participacao:
        reg["participacao"] = participacao
        reg["indicadorNaoConstaParticipacaoOperacao"] = False
    else:
        reg["indicadorNaoConstaParticipacaoOperacao"] = True

    # Estes quatro eram False fixo. Na CTP passava, porque a tela nao coletava
    # nenhum deles; na DOI nao passa — o manual exige que digam a verdade, e o
    # conjuge tem campo proprio de CPF e regime de bens. Agora saem do que a
    # parte trouxer, e continuam False quando ela nao trouxer nada, que e o
    # comportamento antigo.
    reg["indicadorEstrangeiro"] = _bool(parte.get("estrangeiro"))
    reg["indicadorEspolio"] = _bool(parte.get("espolio"))

    conjuge_ni = so_digitos(parte.get("conjuge_documento"))
    reg["indicadorConjuge"] = bool(conjuge_ni or parte.get("conjuge_nome"))
    if reg["indicadorConjuge"]:
        if conjuge_ni:
            reg["niConjuge"] = conjuge_ni
        if parte.get("regime_bens"):
            reg["regimeBens"] = str(parte["regime_bens"])
        reg["indicadorConjugeParticipante"] = _bool(parte.get("conjuge_participante"))

    reg["indicadorRepresentante"] = _bool(parte.get("por_representante"))
    return reg


def montar_registro(ato: dict, m: dict, partes: list[dict], dados: dict,
                    cns: str, codigo_ibge: str,
                    tipo_servico: str = "1", tipo_ato: str = "1") -> dict:
    """Monta um registro da carga CTP para um ato."""
    rural = (m.get("rural_urbano") or "").upper().startswith("R")
    numero = so_digitos(m.get("numero"))

    reg: dict[str, Any] = {
        "tipoDeclaracao": TIPO_DECLARACAO_ORIGINAL,
        "tipoServico": tipo_servico,
        "dataLavraturaRegistroAverbacao": (ato.get("data_ato") or ""),
        "tipoAto": tipo_ato,
        "numeroLivro": (m.get("livro") or "2"),
        "folha": (m.get("folha") or ""),
        "matricula": numero.rjust(7, "0")[:15],
    }
    # O CNM SÓ VALE NO RI COM O LIVRO 2 — e quem tira é o DOI-Web: ver
    # `ri_doi.SO_QUANDO`. A escritura da DOI de 11/2026 saiu com ele, e o
    # DOI-Web a recusou («não deve estar preenchido, quando o campo
    # tipoServico não for 2»). Aqui fica, porque a CTP também usa este montador.
    cnm = so_digitos(m.get("cnm"))
    if len(cnm) == 16:
        reg["codigoNacionalMatricula"] = cnm

    # Operacao
    reg["dataNegocioJuridico"] = (dados.get("data_negocio") or "")
    reg["tipoOperacaoImobiliaria"] = (dados.get("operacao") or "")
    if reg["tipoOperacaoImobiliaria"] == "39" and (dados.get("descricao_outras") or "").strip():
        reg["descricaoOutrasOperacoesImobiliarias"] = dados["descricao_outras"][:30]

    valor = _decimal(dados.get("valor_operacao"))
    if valor is not None:
        reg["valorOperacaoImobiliaria"] = valor
    else:
        reg["indicadorNaoConstaValorOperacaoImobiliaria"] = True

    base = _decimal(dados.get("valor_base_itbi"))
    if base is not None:
        reg["valorBaseCalculoItbiItcmd"] = base
    else:
        # COM «i» MINÚSCULO — 22/10/2026. Até aqui saía `IndicadorNaoConsta…`,
        # e nem o contrato da CENSEC (`Doi.CtpData`, Swagger 2.71.2) nem o
        # layout do DOI-Web têm essa grafia: o DOI-Web recusou a DOI de 09/2026
        # por ela. `ri_doi.no_layout_do_doiweb` continua aceitando a antiga.
        reg["indicadorNaoConstaValorBaseCalculoItbiItcmd"] = True

    forma = dados.get("forma_pagamento") or "11"
    reg["formaPagamento"] = forma
    if forma == "7":
        reg["indicadorAlienacaoFiduciaria"] = _bool(dados.get("alienacao_fiduciaria"))
        if dados.get("ultima_parcela"):
            reg["mesAnoUltimaParcela"] = dados["ultima_parcela"]
        pago = _decimal(dados.get("valor_pago_ate_ato"))
        if pago is not None:
            reg["valorPagoAteDataAto"] = pago

    reg["indicadorPermutaBens"] = _bool(dados.get("permuta"))
    dinheiro = _bool(dados.get("pagamento_dinheiro"))
    reg["indicadorPagamentoDinheiro"] = dinheiro
    if dinheiro:
        especie = _decimal(dados.get("valor_especie"))
        if especie is not None:
            reg["valorPagoMoedaCorrenteDataAto"] = especie

    reg["tipoParteTransacionada"] = dados.get("tipo_parte") or "1"
    reg["valorParteTransacionada"] = _decimal(dados.get("valor_parte")) or 100.0

    # Imovel
    ibge = so_digitos(dados.get("codigo_ibge")) or so_digitos(codigo_ibge)
    reg["destinacao"] = "3" if rural else "1"
    reg["indicadorImovelPublicoUniao"] = False
    reg["codigoIbge"] = ibge

    area = _area(m.get("area_valor")) or _area(dados.get("area"))
    if area is not None:
        reg["areaImovel"] = area
    # O CIB E ALFANUMERICO (16/11/2026): `9.AB1.CD2-E` e um CIB valido, e so
    # os digitos dele davam `912`. Fica letra e digito, sem pontuacao; o Nirf
    # antigo, todo numerico, sai igual ao que saia.
    cib = "".join(c for c in str(m.get("nirf") or "").upper() if c.isalnum())
    if cib:
        reg["cib"] = cib[:8]

    if rural:
        reg["codigoIncra"] = (so_digitos(m.get("incra")) or so_digitos(m.get("ccir")) or
                              so_digitos(dados.get("codigo_incra")))[:13]
        reg["denominacao"] = (m.get("logradouro") or dados.get("denominacao") or "")[:200]
        reg["localizacao"] = (dados.get("localizacao") or m.get("bairro") or
                              m.get("descricao_perimetro") or "")[:200]
        # DOI-Web / sample Livro 30 fls 184-192: rural leva tipoImovel (69 = fazenda/sitio/chacara).
        reg["tipoImovel"] = (codigo_de_tabela(dados.get("tipo_imovel"))
                            or TIPO_IMOVEL_PADRAO_RURAL)
    else:
        if (m.get("inscricao_municipal") or "").strip():
            reg["inscricaoMunicipal"] = m["inscricao_municipal"][:45]
        reg["indicadorAreaLoteNaoConsta"] = area is None
        construida = _area(dados.get("area_construida"))
        if construida is not None:
            reg["areaConstruida"] = construida
        reg["indicadorAreaConstruidaNaoConsta"] = construida is None
        reg["tipoImovel"] = (codigo_de_tabela(dados.get("tipo_imovel"))
                            or TIPO_IMOVEL_PADRAO_URBANO)
        reg["tipoLogradouro"] = (dados.get("tipo_logradouro") or "Rua")[:30]
        reg["nomeLogradouro"] = (m.get("logradouro") or "n/c")[:255]
        reg["numeroImovel"] = (m.get("numero_predial") or "S/N")[:10]
        if (m.get("complemento_endereco") or "").strip():
            reg["complementoEndereco"] = m["complemento_endereco"][:100]
        reg["bairro"] = (m.get("bairro") or "")[:150]
        reg["cep"] = so_digitos(m.get("cep"))[:8]

    reg["alienantes"] = [_pessoa(p, dados) for p in partes if _papel(p) == "ALIENANTE"]
    reg["adquirentes"] = [_pessoa(p, dados) for p in partes if _papel(p) == "ADQUIRENTE"]
    return reg


def gerar_carga(registros: list[dict], cns: str, competencia: str) -> str:
    """Serializa a carga. JSON identado de proposito: alguem vai conferir isto
    com os olhos antes de subir na CENSEC."""
    corpo = {
        "cns": so_digitos(cns).rjust(6, "0")[:6],
        "competencia": competencia,
        "quantidade": len(registros),
        "registros": registros,
    }
    return json.dumps(corpo, ensure_ascii=False, indent=2)


def nome_arquivo(cns: str, competencia: str) -> str:
    return f"CTP_{so_digitos(cns)}_{competencia.replace('-', '')}.json"
