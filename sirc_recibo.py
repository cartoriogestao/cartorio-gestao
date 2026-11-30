"""O RECIBO DE ENTREGA DO SIRC, lido e comparado com o que a casa ainda deve.

POR QUE EXISTE (30/11/2026)
    A CRC repassa ao SIRC o que é carregado nela, e o sistema não fica sabendo:
    a fila do SIRC só baixa com registro em `ge_envios`. Em 30/11, 22 dos 27
    «vencidos» já estavam no SIRC havia até 39 dias. O SIRC-Web tem a prova por
    matrícula — Funções de Serventia → Recibo de Entrega de Registros Civis —,
    e ela se copia e cola aqui. Nada se baixa e nada se envia.

O FORMATO, medido na tela em 30/11/2026 (o texto que o navegador copia)
    Cada seção tem título com a contagem, e uma linha por operação:

        Inclusões de Registros de Óbito: 2
        Data da Operação Matrícula Data do Registro Tipo de Envio
        25/11/2026 às 17:09:35 <matrícula com traços> 16/11/2026 Arquivo

        Inclusões de Anotações, Averbações e Retificações: 1
        25/11/2026 às 17:09:35 <matrícula> Retificação 10/11/2026 Online

O QUE ESTE MÓDULO NÃO FAZ
    Não fala com rede e não grava. Quem grava é a tela, e só o que a pessoa
    confirmou depois de ver a lista.

O QUE SEGURA A BAIXA
    - a matrícula tem de estar na seção certa: inclusão para o assento, e a de
      anotações/averbações/retificações para o ato;
    - o ato exige TODAS as datas pendentes do assento naquela seção (a
      alteração vai inteira ou não vai);
    - matrícula em seção de EXCLUSÃO não baixa: o registro pode ter saído;
    - duas pendências com a mesma matrícula não baixam: não há como saber qual.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from typing import Any

import sirc_remessa as SIRC

INCLUSAO, ALTERACAO, EXCLUSAO = "INCLUSAO", "ALTERACAO", "EXCLUSAO"
REGISTRO, ATO = "REGISTRO", "ATO"

# A pessoa cola a tela inteira; isto é só um teto contra o que não é recibo.
LIMITE_DO_TEXTO = 2_000_000

_SECAO = re.compile(
    r"^(Inclusões|Alterações|Exclusões) de (Registros de [^:]+|"
    r"Anotações, Averbações e Retificações):\s*(\d+)\s*$")
_LINHA = re.compile(
    r"^(\d{2}/\d{2}/\d{4})\s+às\s+(\d{2}:\d{2}:\d{2})\s+"
    r"(\d{10}-\d{4}-\d-\d{5}-\d{3}-\d{7}-\d{2})\s+"
    r"(?:(\D+?)\s+)?(\d{2}/\d{2}/\d{4})\s+(\S.*?)\s*$")
_OPERACAO = {"Inclusões": INCLUSAO, "Alterações": ALTERACAO,
             "Exclusões": EXCLUSAO}


def _digitos(v: Any) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _iso(dia: str) -> str:
    """A data ISO, ou vazio se o dia não existe."""
    try:
        return datetime.strptime(dia, "%d/%m/%Y").date().isoformat()
    except ValueError:
        return ""


def ler(texto: Any) -> dict:
    """As operações do recibo e os avisos da leitura. Só calcula.

    `{"operacoes": [...], "avisos": [...]}`. Cada operação:
    `{operacao, alvo, matricula, formatada, quando, data, envio}`.
    """
    operacoes: list[dict] = []
    avisos: list[str] = []
    secao: tuple[str, str, int, str] | None = None
    lidas = 0

    def _fechar() -> None:
        if secao and lidas != secao[2]:
            avisos.append(
                f"«{secao[3]}» diz {secao[2]} e foram lidas {lidas}: a tela do "
                "SIRC mostra até 10 por página; cole também as outras páginas.")

    for bruta in str(texto or "")[:LIMITE_DO_TEXTO].splitlines():
        linha = re.sub(r"\s+", " ", bruta).strip()
        titulo = _SECAO.match(linha)
        if titulo:
            _fechar()
            alvo = REGISTRO if titulo[2].startswith("Registros") else ATO
            secao = (_OPERACAO[titulo[1]], alvo, int(titulo[3]),
                     f"{titulo[1]} de {titulo[2]}")
            lidas = 0
            continue
        item = _LINHA.match(linha)
        if not item or not secao:
            continue
        dia, data = _iso(item[1]), _iso(item[5])
        if not dia or not data:
            continue
        lidas += 1
        operacoes.append({
            "operacao": secao[0], "alvo": secao[1],
            "matricula": _digitos(item[3]), "formatada": item[3],
            "quando": f"{dia}T{item[2]}", "data": data, "envio": item[6]})
    _fechar()
    if not operacoes:
        avisos.append("Não achei nenhuma linha do Recibo de Entrega no texto.")
    return {"operacoes": operacoes, "avisos": avisos}


def _datas_dos_atos(pendencia: dict) -> list[str]:
    return [str(a.get("data_ato") or "")[:10] for a in pendencia.get("atos") or []]


def comparar(pendencias: list[dict], recibo: dict) -> dict:
    """O que o recibo prova das pendências do SIRC. Só calcula.

    Devolve `provadas`, `a_conferir` e `ausentes`; cada item traz `referencia`,
    `matricula`, `nome`, `tipo` e, conforme o caso, `prova` ou `motivo`.
    """
    operacoes = recibo["operacoes"]
    excluidas = {o["matricula"] for o in operacoes if o["operacao"] == EXCLUSAO}
    chave = {id(p): (p.get("onde") or "rc_assentos", _digitos(p.get("matricula")))
             for p in pendencias}
    quantas = Counter(chave.values())
    saida: dict = {"provadas": [], "a_conferir": [], "ausentes": []}
    for p in pendencias:
        onde, matricula = chave[id(p)]
        item = {"referencia": SIRC.referencia_do_envio(p), "matricula": matricula,
                "nome": p.get("nome"), "tipo": p.get("tipo"), "onde": onde}
        alvo = ATO if onde == "rc_atos" else REGISTRO
        # A prova do ato é a seção das anotações, averbações e retificações: a
        # «Alteração de Registro» sozinha pode ser só a correção de um campo.
        # A conferência segue a MATRÍCULA, e não o número do assento.
        achadas = [o for o in operacoes if matricula and o["alvo"] == alvo
                   and o["operacao"] == INCLUSAO and o["matricula"] == matricula]
        if onde == "rc_atos":
            faltam = Counter(_datas_dos_atos(p)) - Counter(o["data"] for o in achadas)
            achadas = [] if faltam else achadas
        if not achadas:
            saida["ausentes"].append(item)
            continue
        ultima = max(achadas, key=lambda o: o["quando"])
        motivo = ""
        if matricula in excluidas:
            motivo = "o recibo também traz exclusão desta matrícula"
        elif quantas[(onde, matricula)] > 1:
            motivo = "mais de uma pendência com a mesma matrícula"
        if motivo:
            saida["a_conferir"].append({**item, "motivo": motivo})
        else:
            saida["provadas"].append({**item, "prova": ultima})
    return saida


def pendencias_com_matricula(con) -> list[dict]:
    """O que a fila do SIRC ainda deve, do jeito que a central mede. Só lê."""
    return SIRC.sem_os_ja_enviados(con, SIRC.pendentes_de_remessa(con))
