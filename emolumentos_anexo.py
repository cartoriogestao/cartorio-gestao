"""Lê o PDF da Resolução do TJMA que atualiza a tabela de emolumentos.

NENHUM ANO MORA AQUI. Este módulo sabe a FORMA do documento — os artigos e as
seis colunas do anexo —, e não os valores dele. Os valores vão para o banco
(`emolumentos_exercicio`), e a tabela do ano seguinte entra pela tela, sem versão
nova do sistema.

SÓ LÊ E DEVOLVE. Não abre banco, não decide se a tabela serve: quem confere é
`emolumentos_exercicio.conferir`.
"""
from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

LIMITE_BYTES = 30 * 1024 * 1024
LIMITE_PAGINAS = 200

MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
         "agosto", "setembro", "outubro", "novembro", "dezembro")

#: As tabelas XIII a XVIII da Lei 9.109/2009 são as dos serviços extrajudiciais.
_CODIGO = re.compile(r"(?m)^(1[3-8](?:\.\d+)+)\.?(?=\s|$)")
#: O «R$» é opcional: o PDF que chega pelo malote perde alguns deles.
_VALOR = re.compile(r"(?<![\d.,/])(\d{1,3}(?:\.\d{3})*,\d{2})(?![\d%])")
_CABECALHO = ("Tribunal de Justiça do Maranhão", "www.tjma", "CÓDIGO ATOS")


class AnexoError(ValueError):
    """O documento não pôde ser lido; a frase diz o que faltou."""


def _cent(texto: str) -> int:
    return int(texto.replace(".", "").replace(",", ""))


def texto_do_pdf(pdf: bytes) -> str:
    """O texto do PDF, página a página."""
    if not pdf:
        raise AnexoError("Escolha o PDF da Resolução.")
    if len(pdf) > LIMITE_BYTES:
        raise AnexoError(f"O PDF passa de {LIMITE_BYTES // 1024 // 1024} MB.")
    if not bytes(pdf).startswith(b"%PDF"):
        raise AnexoError("O arquivo não é um PDF. Baixe a Resolução em PDF no site do Tribunal.")
    from pypdf import PdfReader
    try:
        paginas = PdfReader(io.BytesIO(pdf)).pages
        total = len(paginas)
        if total <= LIMITE_PAGINAS:
            texto = "\n".join(p.extract_text() or "" for p in paginas)
    except Exception as erro:  # noqa: BLE001 — o pypdf tem várias exceções
        raise AnexoError("O PDF não abre. Baixe de novo no site do Tribunal.") from erro
    if total > LIMITE_PAGINAS:
        raise AnexoError(f"O PDF tem {total} páginas; o limite é {LIMITE_PAGINAS}.")
    if len(texto.strip()) < 200:
        raise AnexoError("O PDF não tem texto (é imagem escaneada). Use o arquivo original do "
                         "Tribunal, e não uma digitalização.")
    return texto


def _dos_artigos(texto: str) -> dict:
    """Norma, começo, índice e teto, como os artigos os escrevem. None = não achado."""
    corrido = " ".join(texto.split())
    norma = re.search(r"RESOLU[ÇC][ÃA]O\s*-?\s*GP\s+N\D{0,3}\s*(\d+)\s*,?\s+DE\s+\d{1,2}[º°.]?\s+DE\s+"
                      r"\w+\s+DE\s+(\d{4})", corrido, re.I)
    artigo1 = corrido[corrido.find("Art. 1"):] if "Art. 1" in corrido else corrido
    indice = re.search(r"Atualizar monetariamente em\s+(\d+,\d+)\s*%", artigo1, re.I)
    teto = re.search(r"limite geral m[áa]ximo.{0,400}?R\$\s*([\d.]+,\d{2})", artigo1, re.I)
    vigor = re.search(r"em vigor\s+(?:no dia|em|a partir d[eo](?: dia)?)\s+(\d{1,2})[º°.]?\s+de\s+"
                      r"([a-zç]+)\s+de\s+(\d{4})", artigo1, re.I)
    inicio = None
    if vigor and vigor.group(2).lower() in MESES:
        inicio = date(int(vigor.group(3)), MESES.index(vigor.group(2).lower()) + 1,
                      int(vigor.group(1))).isoformat()
    return {
        "norma": f"Resolução-GP TJMA nº {norma.group(1)}/{norma.group(2)}" if norma else None,
        "inicio": inicio,
        "indice": str(1 + Decimal(indice.group(1).replace(",", ".")) / 100) if indice else None,
        "teto": _cent(teto.group(1)) if teto else None,
        # Art. 1º, parágrafo único: o protocolo do ano anterior não leva o reajuste.
        "poupa_o_protocolado": bool(re.search(
            r"n[ãa]o ser[áa] aplicado aos atos protocoli?z?ados", artigo1, re.I)),
    }


def _das_tabelas(texto: str) -> tuple[dict, dict, list, list]:
    """(valores, limites das faixas, códigos sem soma, códigos lidos pela metade)."""
    inicio = texto.find("TABELA XIII")
    linhas = (linha.strip() for linha in texto[max(inicio, 0):].split("\n"))
    corpo = "\n".join(x for x in linhas if x and not x.startswith(_CABECALHO))
    achados = list(_CODIGO.finditer(corpo))
    itens: dict[str, list[int]] = {}
    limites: dict[str, list] = {}
    sem_soma: list[str] = []
    pela_metade: list[str] = []
    for n, achado in enumerate(achados):
        fim = achados[n + 1].start() if n + 1 < len(achados) else len(corpo)
        trecho, codigo = corpo[achado.end():fim], achado.group(1)
        valores = [_cent(v) for v in _VALOR.findall(trecho)]
        if len(valores) < 6:            # título, nota que cita um valor, ou linha que perdeu algum
            if valores:
                pela_metade.append(codigo)
            continue
        seis = valores[-6:]
        if sum(seis[:5]) != seis[5] or itens.get(codigo, seis) != seis:
            sem_soma.append(codigo)     # soma que não fecha, ou código com dois preços
            continue
        itens[codigo] = seis
        antes = valores[:-6]
        if not seis[5] or not 1 <= len(antes) <= 2:
            continue
        aberta = re.search(r"a partir de|acima de", trecho, re.I)
        limites[codigo] = ([antes[-1], None] if aberta
                           else [0, antes[0]] if len(antes) == 1 else antes)
    return itens, limites, sem_soma, [c for c in pela_metade if c not in itens]


def _informado(campo: str, texto: str):
    """O que o ADMIN digitou no campo, no formato em que o resto do módulo usa."""
    try:
        if campo == "inicio":
            return date.fromisoformat(texto).isoformat()
        if campo == "indice":
            return str(1 + Decimal(texto.rstrip("% ").replace(",", ".")) / 100)
        if campo == "teto":
            limpo = re.fullmatch(r"(?:R\$\s*)?([\d.]+,\d{2})", texto)
            return _cent(limpo.group(1)) if limpo else _recusar(campo, texto)
    except (ValueError, InvalidOperation):
        _recusar(campo, texto)
    return texto


def _recusar(campo: str, texto: str):
    raise AnexoError(f"{ROTULOS[campo].capitalize()}: «{texto}» não serve. Confira o que digitou.")


ROTULOS = {"norma": "o número da Resolução", "inicio": "o dia em que ela entra em vigor",
           "indice": "o índice de atualização", "teto": "o limite geral máximo"}


def ler_texto(texto: str, informado: dict | None = None) -> dict:
    """O documento inteiro: artigos e valores. Recusa o que não dá para entender.

    `informado` é o que o ADMIN digitou porque o texto da Resolução mudou de
    redação. Ele COMPLETA o que não foi achado; contra o que o PDF diz, recusa.
    """
    lido = _dos_artigos(texto)
    for campo, digitado in (informado or {}).items():
        if campo not in ROTULOS or not str(digitado or "").strip():
            continue
        valor = _informado(campo, str(digitado).strip())
        igual = (Decimal(lido[campo]) == Decimal(valor) if campo == "indice" and lido[campo]
                 else lido[campo] == valor)
        if lido[campo] is not None and not igual:
            raise AnexoError(f"O que foi digitado para {ROTULOS[campo]} não é o que o PDF diz. "
                             f"Deixe o campo vazio ou confira o arquivo.")
        lido[campo] = valor
    faltam = [ROTULOS[c] for c in ROTULOS if lido[c] is None]
    if faltam:
        raise AnexoError("Não achei no PDF " + ", ".join(faltam) + ". Confira se é a Resolução "
                         "que atualiza a tabela; se for, digite o que falta e envie de novo.")
    itens, limites, sem_soma, pela_metade = _das_tabelas(texto)
    if not itens:
        raise AnexoError("O PDF não traz as tabelas de valores. Envie a Resolução com o anexo.")
    return {**lido, "itens": itens, "limites": limites, "sem_soma": sem_soma,
            "pela_metade": pela_metade}


def ler_pdf(pdf: bytes, informado: dict | None = None) -> dict:
    return ler_texto(texto_do_pdf(pdf), informado)
