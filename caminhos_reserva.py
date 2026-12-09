"""Os caminhos do Windows no servidor reserva do macOS.

O banco grava o caminho INTEIRO de cada arquivo, como o Windows o vê
(`C:\\ProgramData\\CartorioGestao\\arquivos\\protocolo\\…\\x.pdf`): a digitalização do
assento, o anexo, o instrumento do protesto. No Mac esse caminho não existe, e
as telas abriam `Path(<caminho do Windows>)` — um nome só, com barras invertidas,
que não está em lugar nenhum. Visto em 08/12/2026, com o Mac como principal:
o servidor não alcançava os arquivos, que estavam na cópia do Mac.

A troca fica aqui, num lugar só, em vez de em cada tela:

- o que SAI do banco: o caminho do Windows vira o da cópia no Mac;
- o que ENTRA no banco: o caminho da cópia no Mac volta à forma do Windows.

Assim o banco guarda sempre o caminho do Windows — o que a réplica traz e o que
a volta (`reserva.py desligar`) devolve —, e o Mac abre o arquivo dele.

`CG_CAMINHOS_WINDOWS` no `reserva.env`: pares «pasta do Windows=pasta do Mac»,
separados por «;». Sem a variável (no Windows, nos testes), nada muda.
"""
from __future__ import annotations

import os
from typing import Any

VARIAVEL = "CG_CAMINHOS_WINDOWS"

_CACHE: dict[str, tuple[tuple[str, str, str], ...]] = {}


def ler_mapa(texto: str) -> tuple[tuple[str, str, str], ...]:
    """((windows sem barra final, windows em minúsculas, mac sem barra final), ...),
    o mais longo primeiro: «C:\\A\\B» ganha de «C:\\A»."""
    pares = []
    for parte in (texto or "").split(";"):
        windows, sinal, mac = parte.strip().partition("=")
        windows, mac = windows.strip().rstrip("\\/"), mac.strip().rstrip("/")
        if sinal and windows and mac:
            pares.append((windows, windows.lower(), mac))
    return tuple(sorted(pares, key=lambda p: -len(p[0])))


def mapa() -> tuple[tuple[str, str, str], ...]:
    texto = os.environ.get(VARIAVEL) or ""
    if not texto:
        return ()
    if texto not in _CACHE:
        _CACHE.clear()
        _CACHE[texto] = ler_mapa(texto)
    return _CACHE[texto]


def do_banco(valor: Any) -> Any:
    """Caminho do Windows → caminho no Mac. Qualquer outro valor passa igual."""
    if not isinstance(valor, str) or len(valor) < 3 or valor[1] != ":":
        return valor
    pares = mapa()
    if not pares:
        return valor
    baixo = valor.lower()
    for _, windows_baixo, mac in pares:
        if baixo == windows_baixo:
            return mac
        if baixo.startswith(windows_baixo) and valor[len(windows_baixo)] in "\\/":
            resto = valor[len(windows_baixo) + 1:].replace("\\", "/")
            return f"{mac}/{resto}"
    return valor


def para_o_banco(valor: Any) -> Any:
    """Caminho no Mac → caminho do Windows (o banco guarda a forma do Windows)."""
    if not isinstance(valor, str) or not valor.startswith("/"):
        return valor
    for windows, _, mac in mapa():
        if valor == mac:
            return windows
        if valor.startswith(mac + "/"):
            return windows + "\\" + valor[len(mac) + 1:].replace("/", "\\")
    return valor


def linha_do_banco(linha: dict) -> dict:
    if not mapa():
        return linha
    return {k: do_banco(v) for k, v in linha.items()}


def parametros_para_o_banco(parametros: Any) -> Any:
    if not mapa() or parametros is None:
        return parametros
    if isinstance(parametros, dict):
        return {k: para_o_banco(v) for k, v in parametros.items()}
    if isinstance(parametros, (list, tuple)):
        return type(parametros)(para_o_banco(v) for v in parametros)
    return parametros
