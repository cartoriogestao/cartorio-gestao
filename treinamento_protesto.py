"""Curso de operação do Tabelionato de Protesto, ministrado pelo Treinamento.

Cada módulo é uma família do treinamento (`protesto_<etapa>`): tem objetivo, os
quatro passos de toda aula, o passo a passo na tela real, os erros comuns, o
fundamento conferido no acervo normativo e exercícios fictícios próprios.
As telas do menu Protesto apontam para o módulo que as ensina.

O conteúdo fica em `treinamento_protesto_modulos.py`. Nada aqui consulta o
banco, chama a API ou usa dado real de devedor, apresentante ou título.
"""
from __future__ import annotations

from treinamento_protesto_modulos import MODULOS, REVISADO_EM

GRUPO = "Curso de operação do protesto"
TITULO = "Curso de operação do protesto"
TRILHA = "protesto"
_POR_FAMILIA = {m["familia"]: m for m in MODULOS}


def aula_id(m):
    return "roteiro-" + m["familia"]


def numero(m):
    return MODULOS.index(m) + 1


def nome(m):
    return f"Protesto {numero(m):02d} · {m['titulo']}"


def modulo(familia):
    return _POR_FAMILIA.get(familia)


def roteiros():
    """Objetivo e os quatro passos de cada módulo, no formato de ROTEIROS."""
    return {m["familia"]: (m["objetivo"], m["preparar"], m["executar"], m["conferir"], m["encaminhar"])
            for m in MODULOS}


def subfamilia(endpoint, nome_tela=""):
    """Módulo do curso que ensina uma tela ou um papel do protesto.

    Cada módulo lista pedaços de endpoint ou de chave de papel; vence o pedaço
    mais longo que aparece (`pt_termo_cancelamento` ganha de `pt_termo`).
    Sem nenhum, a tela cai na visão geral.
    """
    s = (endpoint + " " + nome_tela).lower()
    achados = [(len(c), -i, m) for i, m in enumerate(MODULOS) for c in m["chaves"] if c in s]
    return (max(achados, key=lambda a: a[:2])[2] if achados else MODULOS[0])["familia"]


def modulo_da_tela(endpoint):
    """Para telas fora do inventário (ficha do título, conferências, guias)."""
    if "protesto" not in endpoint:
        return None
    return modulo(subfamilia(endpoint))


def versionavel(m):
    return {k: m[k] for k in ("titulo", "tela", "erros", "fundamento", "exercicios")}


def extras(m, *, propria):
    n = numero(m)
    curso = {"titulo": TITULO, "trilha": TRILHA, "numero": n, "total": len(MODULOS),
             "nome": m["titulo"], "aula": aula_id(m), "propria": propria,
             "anterior": aula_id(MODULOS[n - 2]) if n > 1 else None,
             "proximo": aula_id(MODULOS[n]) if n < len(MODULOS) else None}
    x = {"curso": curso, "tela": list(m["tela"]), "erros": list(m["erros"]),
         "fundamento": list(m["fundamento"])}
    if propria:
        x["exercicios"] = [dict(q) for q in m["exercicios"]]
    return x


__all__ = ["GRUPO", "TITULO", "TRILHA", "MODULOS", "REVISADO_EM", "aula_id", "nome", "numero",
           "modulo", "roteiros", "subfamilia", "modulo_da_tela", "versionavel", "extras"]
