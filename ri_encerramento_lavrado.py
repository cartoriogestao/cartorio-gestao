"""O ATO DE ENCERRAMENTO QUE ESTÁ NO LIVRO E NÃO FECHOU A FICHA — a regra que o reconhece. SÓ LÊ.

O DEFEITO (RI015, 24/11/2026): a averbação de encerramento lavrada como texto livre, sem «Este ato
encerra a matrícula», deixa a ficha ATIVA, e ela continua aceitando registro. A tela «Marcar ato
lavrado como encerramento» (18/11/2026) já fechava a ficha sem lavrar outro ato; faltava alguém
apontar que há o que fechar, e qual é o ato.

A REGRA APONTA, E NÃO ENCERRA. Quem encerra é o oficial, escolhendo o ato. Por isso ela prefere o
título do ato a qualquer menção: «na originária será averbado o encerramento» e «encerramento do
inventário» não são o ato que encerra a matrícula.

    1. Só averbação (AV) lavrada e não cancelada.
    2. Vale a natureza, ou o COMEÇO do teor (`JANELA`), onde o ato traz o título depois do rótulo,
       da data e do protocolo. O resto do teor cita encerramento de outros atos e fichas.
    3. «ENCERRAMENTO DE/DA <coisa>» só conta se a coisa é do registro (matrícula, ficha,
       escrituração, ofício…). Sem complemento («ENCERRAMENTO. Em razão…») conta.
    4. Se o texto diz o número da matrícula encerrada e ele é outro, o ato é remissão, e não conta.
    5. «Cancelamento do encerramento» e «reabertura» não contam, e derrubam o encerramento anterior.
"""
from __future__ import annotations

import html
import re
import unicodedata

#: Quantos caracteres do começo do teor (já sem marcação) se leem.
JANELA = 220

_DO_REGISTRO = (r"matriculas?|fichas?|escrituracao|livro|folhas?|oficio|transcricao|registro")
_ADJETIVO = r"(?:(?:presente|referida|citada|mencionada|respectiva)\s+)?"
_ENCERRAMENTO = re.compile(
    r"\bencerramento\b(?:\s+(?P<liga>d[aeo]s?|dest[ae]|deste)\b\s*" + _ADJETIVO + r"(?P<coisa>[a-z]+)?)?")
_COISA = re.compile(rf"(?:{_DO_REGISTRO})$")
_FICA_ENCERRADA = re.compile(
    r"\b(?:est[ae]|presente)\s+(?:matricula|ficha)\s+(?:fica|foi|resta|e)\s+(?:\w+\s+)?encerrada\b"
    r"|\bfica\s+encerrada\s+(?:a\s+presente|esta)\s+(?:matricula|ficha)\b")
_DESFAZ = re.compile(
    r"\b(?:cancelamento|cancelad[oa]|anulacao|revogacao|desfazimento|sem\s+efeito)\s+"
    r"(?:(?:d[aeo]|[oa]|av-?\s*\d+(?:/[\d.]+)?|averbacao|ato)\s+){0,5}encerramento\b"
    r"|\breabertura\s+d(?:a|e|esta)\s+(?:presente\s+)?(?:matricula|ficha)\b")
#: O que pode vir antes do título do ato: começo, pontuação, ou «averbação de».
_ANTES_DE_TITULO = re.compile(r"(?:^|[.:;,(—–-]|\be|\baverbacao\s+d[eo]|\b(?:averbo|procedo\s+ao?|procede-se\s+ao?)(?:\s+o)?)\s*$")
_NUMERO_DA_ENCERRADA = re.compile(
    r"^\s*(?:d[ae]\s+(?:presente\s+)?matricula)?\s*(?:n[.ºo°]*\s*)?(\d{1,3}(?:\.\d{3})+|\d+)\b")

#: «matrícula 3.474», «M-3474», «3474» — só o número. Texto com mais coisa («Ofício de outra
#: comarca, matrícula 128») é destino fora da casa, e não há o que procurar aqui.
_SO_NUMERO = re.compile(
    r"\s*(?:matr[ií]cula|matr?\.?|m)?\s*[-.:]?\s*(?:n[.ºo°]*)?\s*(\d{1,3}(?:\.\d{3})+|\d+)\s*\.?\s*",
    re.IGNORECASE)


def _liso(texto) -> str:
    """Sem marcação, sem acento, minúsculo e com um espaço só."""
    t = html.unescape(re.sub(r"<[^>]*>", " ", str(texto or "")))
    t = "".join(c for c in unicodedata.normalize("NFD", t) if unicodedata.category(c) != "Mn")
    return " ".join(t.lower().split())


def _so_digitos(texto) -> str:
    return "".join(c for c in str(texto or "") if c.isdigit()).lstrip("0")


def _titulo_de_encerramento(liso: str, numero: str) -> bool:
    for a in _ENCERRAMENTO.finditer(liso):
        if not _ANTES_DE_TITULO.search(liso[:a.start()]):
            continue
        coisa = a.group("coisa") or ""
        if a.group("liga") and not _COISA.match(coisa):
            continue
        depois = liso[a.end():]
        if coisa.startswith("oficio"):
            # «ENCERRAMENTO DE OFÍCIO DA MATRÍCULA Nº …»
            n = _NUMERO_DA_ENCERRADA.match(depois) if re.match(r"\s*d[ae]\s", depois) else None
        else:
            n = _NUMERO_DA_ENCERRADA.match(depois) if coisa.startswith("matricula") else None
        if n and numero and _so_digitos(n.group(1)) != numero:
            continue
        return True
    return bool(_FICA_ENCERRADA.search(liso))


def desfaz_encerramento(ato: dict) -> bool:
    return bool(_DESFAZ.search(_liso(ato.get("natureza_titulo")))
                or _DESFAZ.search(_liso(ato.get("teor"))[:JANELA]))


def e_encerramento(ato: dict, numero_da_matricula=None) -> bool:
    """O ato (linha de `ri_atos`) é averbação que encerra a matrícula, pelo título dele?"""
    if str(ato.get("tipo") or "").upper() != "AV" or int(ato.get("cancelado") or 0):
        return False
    if not str(ato.get("lavrado_em") or "").strip() or desfaz_encerramento(ato):
        return False
    numero = _so_digitos(numero_da_matricula)
    return (_titulo_de_encerramento(_liso(ato.get("natureza_titulo")), numero)
            or _titulo_de_encerramento(_liso(ato.get("teor"))[:JANELA], numero))


def pendentes(matricula: dict, atos) -> list[dict]:
    """Os encerramentos no livro de uma ficha que segue aberta, do mais antigo ao mais novo.

    Vazio para a ficha encerrada e para a REABERTA de propósito (essa tem «Voltar a encerrar»).
    """
    if int(matricula.get("encerrada") or 0):
        return []
    if matricula.get("reaberta_em") and matricula.get("data_encerramento"):
        return []
    achados: list[dict] = []
    for ato in sorted((dict(a) for a in atos), key=lambda a: (int(a.get("numero") or 0), a["id"])):
        if not int(ato.get("cancelado") or 0) and desfaz_encerramento(ato):
            achados = []
        elif e_encerramento(ato, matricula.get("numero")):
            achados.append(ato)
    return achados


def numero_do_destino(destino) -> str | None:
    """O número da matrícula, se o destino é só isso; `None` se é texto (outro ofício, por exemplo)."""
    a = _SO_NUMERO.fullmatch(str(destino or ""))
    return (_so_digitos(a.group(1)) or None) if a else None
