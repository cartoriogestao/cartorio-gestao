"""O JSON SCHEMA OFICIAL DA ITN 003, conferido sem dependência nova.

DE ONDE VEM O SCHEMA
    Anexo II da ITN 003 do ONR (ACT 32/2025), «Layout Padrão de Arquivo (JSON Schema)», versão 1.3.0,
    de 25/08/2026: `imoveis-urbanos-onr.schema.json` e `imoveis-rurais-onr.schema.json`, baixados do
    repositório público do ONR que a página de ITNs do RI Digital (frmITNS.aspx) aponta. Os dois
    arquivos estão em `schemas/onr_itn003_v1.3.0/` **como vieram**, byte a byte: o SHA-256 de cada
    um está em `SHA256_DOS_SCHEMAS`, e `schema` recusa o arquivo que não bater.

POR QUE UM VALIDADOR PRÓPRIO
    O `jsonschema` não está no `requirements.txt`, e o Anexo IV (o validador oficial) é uma página
    HTML para o navegador. Os dois schemas usam só doze palavras-chave — `type`, `const`, `pattern`,
    `minLength`, `maxLength`, `minimum`, `maximum`, `minItems`, `items`, `required`, `properties`,
    `additionalProperties`, `anyOf`, `allOf` — e nenhum `$ref` nem `format`. Este módulo implementa
    essas doze, e **recusa o schema que trouxer qualquer outra**: uma versão nova do ONR com palavra
    que aqui não existe não passa calada como «válido».

    Regras do JSON Schema que importam aqui e que o Python faria diferente:
      * `true`/`false` NÃO são `number` (em Python, `bool` é `int`);
      * `number` aceita inteiro e fracionário; NaN e infinito não são JSON;
      * `pattern` não é ancorado — os do ONR trazem `^…$` —, e `$` em Python casaria antes de uma
        quebra de linha final; aqui casa só no fim do texto.

SÓ CONFERE. Não lê banco, não grava e não transmite nada.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

VERSAO = "1.3.0"
PASTA = Path(__file__).resolve().parent / "schemas" / f"onr_itn003_v{VERSAO}"
URBANO, RURAL = "urbano", "rural"
ARQUIVOS = {URBANO: "imoveis-urbanos-onr.schema.json", RURAL: "imoveis-rurais-onr.schema.json"}
#: Os arquivos do Anexo II, v1.3.0, como o ONR os publica.
SHA256_DOS_SCHEMAS = {
    URBANO: "1c2211fb167c7350d50b910686067fcc23c7af9f8d8b4696526ab0552b16349e",
    RURAL: "ab3ebd21db7d30b3f31974395d75ea9d0a5b5f840d9956192a52d6c4bbbdb4c8",
}

_CONHECIDAS = frozenset({
    "type", "const", "pattern", "minLength", "maxLength", "minimum", "maximum", "minItems", "items",
    "required", "properties", "additionalProperties", "anyOf", "allOf",
    # Só anotação: não muda o resultado.
    "description", "title", "$id",
})


class SchemaDesconhecido(ValueError):
    """O schema usa o que este validador não sabe conferir."""


def sha256_do_schema(tipo: str) -> str:
    return hashlib.sha256((PASTA / ARQUIVOS[tipo]).read_bytes()).hexdigest()


@lru_cache(maxsize=None)
def schema(tipo: str) -> dict:
    """O schema oficial do tipo (`urbano` ou `rural`), já conferido quanto às palavras-chave."""
    if tipo not in ARQUIVOS:
        raise ValueError(f"tipo de imóvel da ITN 003 desconhecido: {tipo!r}")
    # O schema editado aqui deixaria de ser o do ONR, e o «válido» deixaria de valer no Mapa.
    if sha256_do_schema(tipo) != SHA256_DOS_SCHEMAS[tipo]:
        raise SchemaDesconhecido(f"{ARQUIVOS[tipo]} não é o publicado pelo ONR (SHA-256 diferente)")
    lido = json.loads((PASTA / ARQUIVOS[tipo]).read_text(encoding="utf-8"))
    _conferir_palavras(lido, "#")
    return lido


def _conferir_palavras(no: Any, onde: str) -> None:
    if isinstance(no, dict):
        estranhas = set(no) - _CONHECIDAS
        if estranhas:
            raise SchemaDesconhecido(f"{onde}: palavra-chave que este validador não confere: {sorted(estranhas)}")
        for k, v in no.items():
            if k == "properties":
                for nome, sub in v.items():
                    _conferir_palavras(sub, f"{onde}/properties/{nome}")
            elif k in ("anyOf", "allOf"):
                for i, sub in enumerate(v):
                    _conferir_palavras(sub, f"{onde}/{k}/{i}")
            elif k in ("items", "additionalProperties") and isinstance(v, dict):
                _conferir_palavras(v, f"{onde}/{k}")


def _e_do_tipo(valor: Any, tipo: str) -> bool:
    if tipo == "null":
        return valor is None
    if tipo == "boolean":
        return isinstance(valor, bool)
    if tipo == "number":
        return isinstance(valor, (int, float)) and not isinstance(valor, bool) and math.isfinite(valor)
    if tipo == "integer":
        return isinstance(valor, int) and not isinstance(valor, bool)
    if tipo == "string":
        return isinstance(valor, str)
    if tipo == "array":
        return isinstance(valor, list)
    if tipo == "object":
        return isinstance(valor, dict)
    raise SchemaDesconhecido(f"tipo desconhecido no schema: {tipo!r}")


def _igual(a: Any, b: Any) -> bool:
    """Igualdade do JSON: `1 == true` é falso, `1 == 1.0` é verdadeiro."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_igual(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_igual(x, y) for x, y in zip(a, b))
    return a == b


@lru_cache(maxsize=None)
def _regex(padrao: str) -> re.Pattern:
    # `$` do ECMAScript casa só no fim (sem a flag m); o do Python casaria antes de um «\n» final.
    return re.compile(re.sub(r"(?<!\\)\$", r"\\Z", padrao))


def erros(valor: Any, no: dict, onde: str = "") -> list[str]:
    """Todos os erros de `valor` contra `no`. Lista vazia é válido.

    Num `anyOf` que falha, o erro diz que nenhuma alternativa serviu e mostra o da alternativa que
    chegou mais perto. «Mais perto» não é só «menos erros»: a alternativa que exige um valor fixo que
    o imóvel não tem (`decisao_jud: true`, `ato: 2`, outro contexto) é outro caso, e não a que o
    arquivo tentou cumprir — esses erros pesam muito mais na escolha.
    """
    return [texto for texto, _discriminante in _erros(valor, no, onde or "/")]


_PESO_DO_DISCRIMINANTE = 1000


def _fixo(sub: Any) -> bool:
    """O subschema fixa o valor (`const`, ou `anyOf` só de `const`)?"""
    if not isinstance(sub, dict):
        return False
    if "const" in sub:
        return True
    alternativas = sub.get("anyOf")
    return bool(alternativas) and all(_fixo(a) for a in alternativas)


def _erros(valor: Any, no: dict, onde: str) -> list[tuple[str, bool]]:
    saida: list[tuple[str, bool]] = []
    filho = lambda nome: f"{onde.rstrip('/')}/{nome}"  # noqa: E731
    tipo = no.get("type")
    if tipo is not None:
        tipos = tipo if isinstance(tipo, list) else [tipo]
        if not any(_e_do_tipo(valor, t) for t in tipos):
            return [(f"{onde}: deveria ser {'/'.join(tipos)}, veio {json.dumps(valor, ensure_ascii=False)[:60]}",
                     "const" in no)]
    if "const" in no and not _igual(valor, no["const"]):
        saida.append((f"{onde}: deveria ser {json.dumps(no['const'], ensure_ascii=False)}, veio "
                      f"{json.dumps(valor, ensure_ascii=False)[:60]}", True))
    if isinstance(valor, str):
        if "pattern" in no and not _regex(no["pattern"]).search(valor):
            saida.append((f"{onde}: «{valor[:60]}» fora do padrão {no['pattern']}", False))
        if "minLength" in no and len(valor) < no["minLength"]:
            saida.append((f"{onde}: menos de {no['minLength']} caracteres", False))
        if "maxLength" in no and len(valor) > no["maxLength"]:
            saida.append((f"{onde}: mais de {no['maxLength']} caracteres ({len(valor)})", False))
    if _e_do_tipo(valor, "number"):
        if "minimum" in no and valor < no["minimum"]:
            saida.append((f"{onde}: menor que {no['minimum']}", False))
        if "maximum" in no and valor > no["maximum"]:
            saida.append((f"{onde}: maior que {no['maximum']}", False))
    if isinstance(valor, list):
        if "minItems" in no and len(valor) < no["minItems"]:
            saida.append((f"{onde}: menos de {no['minItems']} item(ns)", False))
        if isinstance(no.get("items"), dict):
            for i, item in enumerate(valor):
                saida.extend(_erros(item, no["items"], filho(i)))
    if isinstance(valor, dict):
        props = no.get("properties", {})
        for campo in no.get("required", ()):
            if campo not in valor:
                saida.append((f"{onde}: falta o campo obrigatório «{campo}»", _fixo(props.get(campo))))
        for campo, sub in props.items():
            if campo in valor:
                saida.extend(_erros(valor[campo], sub, filho(campo)))
        extra = no.get("additionalProperties", True)
        if extra is False:
            for campo in valor:
                if campo not in props:
                    saida.append((f"{onde}: campo que o leiaute não tem: «{campo}»", False))
        elif isinstance(extra, dict) and extra:
            for campo in valor:
                if campo not in props:
                    saida.extend(_erros(valor[campo], extra, filho(campo)))
    for sub in no.get("allOf", ()):
        saida.extend(_erros(valor, sub, onde))
    if "anyOf" in no:
        tentativas = [_erros(valor, sub, onde) for sub in no["anyOf"]]
        if all(tentativas):
            peso = lambda t: sum(_PESO_DO_DISCRIMINANTE if d else 1 for _x, d in t)  # noqa: E731
            perto = min(tentativas, key=peso)
            todos_discriminantes = all(d for _x, d in perto)
            saida.append((f"{onde}: nenhuma das {len(tentativas)} alternativas do leiaute serve; a mais perto: "
                          + "; ".join(x for x, _d in perto[:3]), todos_discriminantes))
    return saida


def validar(documento: Any, tipo: str) -> list[str]:
    """O arquivo inteiro contra o schema oficial do tipo. Lista vazia é válido."""
    return erros(documento, schema(tipo))
