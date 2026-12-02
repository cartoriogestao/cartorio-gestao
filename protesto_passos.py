"""OS PASSOS DA AUTOMAÇÃO DO PROTESTO — a chave de operação, a retomada e o teto.

PR012 (02/12/2026), relatório de 01/12, itens 6, 7 e 11. Nada no sistema chama
este módulo ainda: ele é o chão em que os passos que agem (a partir da fase 2)
vão pisar. Quem age sem ele pode mandar a mesma coisa duas vezes.

A CHAVE DE OPERAÇÃO
    `passo + título + versão do fato` — a versão é o que muda quando o fato
    muda: o hash da remessa, o código do pedido da Central, o número do
    arquivo. A chave é UNIQUE em `pt_passos`: a mesma operação sobre o mesmo
    fato só começa uma vez. Fato novo (outra versão) é outra operação.

AS SITUAÇÕES
    PREPARADO  reservado, ainda não começou;
    EM_CURSO   começou: a partir daqui o pedido PODE ter saído;
    FEITO      a Central (ou o sistema) confirmou. Não se repete nunca;
    FALHOU     falha CERTA de que nada saiu ou de que a Central recusou. Pode
               começar de novo, até `LIMITE_DE_TENTATIVAS`;
    INCERTO    não se sabe se saiu (tempo esgotado, conexão caída depois do
               envio, resposta ilegível). **Não se repete sozinho**: vira
               «conferir na Central», e só uma pessoa o resolve (`conferir`).

A RETOMADA
    O passo que ficou EM_CURSO quando a máquina caiu não volta a PREPARADO:
    o pedido pode ter saído. `retomar` o passa a INCERTO, e ele cai na fila
    de conferir. O que está FEITO continua FEITO — reiniciar não refaz nada.

O TETO DO DIA
    Cada processo diz quantas operações pode começar por dia (`teto_do_dia`
    nos parâmetros do processo). **Processo sem teto escrito não começa nada**:
    o padrão de fábrica é parado, como o processo nasce desligado. O teto
    conta as operações começadas no dia (cada chave uma vez); o teto em
    dólares da IA vem quando houver passo de IA.

O QUE NÃO FAZ
    Não chama rede, não sela, não cobra, não decide. Só diz se o passo pode
    começar e guarda como terminou. A trava geral do setor é do despachante.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from bd_nativo import banco

PREPARADO = "PREPARADO"
EM_CURSO = "EM_CURSO"
FEITO = "FEITO"
FALHOU = "FALHOU"
INCERTO = "INCERTO"
SITUACOES = (PREPARADO, EM_CURSO, FEITO, FALHOU, INCERTO)
#: Como um passo pode terminar (`terminar`).
DESFECHOS = (FEITO, FALHOU, INCERTO)

#: Quantas vezes a mesma operação pode começar, contando a primeira. Só a
#: falha certa volta; a incerta nunca.
LIMITE_DE_TENTATIVAS = 3

#: O passo EM_CURSO há mais que isto, na retomada, vira INCERTO.
EM_CURSO_ESQUECIDO = timedelta(minutes=30)

#: Onde o processo da automação escreve o teto (nos `parametros` dele).
PARAMETRO_DO_TETO = "teto_do_dia"

_PECA = re.compile(r"[^A-Za-z0-9._/-]+")


class PassoError(ValueError):
    """Erro de regra do passo, com a frase pronta."""


def _iso(quando: datetime) -> str:
    return quando.replace(microsecond=0).isoformat()


def _peca(valor: Any, nome: str) -> str:
    texto = _PECA.sub("_", str(valor if valor is not None else "").strip()).strip("_")
    if not texto:
        raise PassoError(f"O passo precisa de {nome}.")
    return texto[:120]


def chave_de_operacao(passo: Any, titulo_id: Any, versao: Any) -> str:
    """`PASSO:titulo:versao` — a mesma operação sobre o mesmo fato. Só calcula.

    O título vazio vira `-` (o passo do dia, como o arquivo de retorno). A
    versão é obrigatória: sem ela, um fato novo seria confundido com o velho.
    """
    titulo = "-" if titulo_id in (None, "") else str(int(titulo_id))
    return f"{_peca(passo, 'o nome do passo').upper()}:{titulo}:{_peca(versao, 'a versão do fato')}"


def teto_do_processo(processo: dict | None) -> int | None:
    """O teto do dia escrito nos parâmetros do processo, ou None. Só lê."""
    parametros = (processo or {}).get("parametros") or {}
    try:
        teto = int(str(parametros.get(PARAMETRO_DO_TETO)).strip())
    except (TypeError, ValueError, AttributeError):
        return None
    return teto if teto > 0 else None


def ler(con, chave: str) -> dict | None:
    """O passo daquela chave. Só LÊ."""
    linha = banco(con).um("SELECT * FROM pt_passos WHERE chave = %s", (chave,))
    return dict(linha) if linha else None


def comecados_no_dia(con, processo: str, dia: str) -> int:
    """Quantas operações o processo começou no dia (cada chave uma vez). Só LÊ."""
    d = str(dia)[:10]
    seguinte = (datetime.fromisoformat(d) + timedelta(days=1)).date().isoformat()
    return int(banco(con).valor(
        """SELECT COUNT(*) FROM pt_passos
            WHERE processo = %s AND iniciado_em >= %s AND iniciado_em < %s""",
        (str(processo), d, seguinte)) or 0)


def comecar(con, *, processo: str, passo: str, titulo_id: Any, versao: Any,
            teto: int | None, agora: datetime, quem: str | None = None) -> dict:
    """Pode começar esta operação? Se pode, já a marca EM_CURSO. ESCREVE.

    Devolve `{"pode": bool, "chave", "motivo", "passo"}`. **Chame numa
    transação que se confirma ANTES da rede**: o EM_CURSO gravado é o que
    impede o segundo envio se a máquina cair no meio. Nunca levanta por
    regra de negócio — o «não» volta em `motivo`, para o relato da rodada.
    """
    chave = chave_de_operacao(passo, titulo_id, versao)
    bd = banco(con)
    bd._escrita()
    momento = _iso(agora)
    bd.escrever(
        """INSERT INTO pt_passos (chave, processo, passo, titulo_id, versao,
               situacao, criado_em, quem)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (chave) DO NOTHING""",
        (chave, str(processo), _peca(passo, "o nome do passo").upper(),
         None if titulo_id in (None, "") else int(titulo_id),
         _peca(versao, "a versão do fato"), PREPARADO, momento, quem))
    linha = dict(bd.um("SELECT * FROM pt_passos WHERE chave = %s FOR UPDATE", (chave,)))

    def nao(motivo: str) -> dict:
        return {"pode": False, "chave": chave, "motivo": motivo, "passo": linha}

    situacao = linha["situacao"]
    if situacao == FEITO:
        return nao("já foi feito; a mesma operação não se repete")
    if situacao == EM_CURSO:
        return nao("já está em curso noutra rodada")
    if situacao == INCERTO:
        return nao("a resposta foi incerta: conferir na Central antes de qualquer novo envio")
    if situacao == FALHOU and int(linha["tentativas"] or 0) >= LIMITE_DE_TENTATIVAS:
        return nao(f"falhou {linha['tentativas']} vezes; passa a uma pessoa")
    if teto is None or int(teto) <= 0:
        return nao("o processo não tem teto do dia escrito, e sem teto não age")
    # O TETO CONTA O QUE JÁ COMEÇOU HOJE, sem esta chave (a falha que volta
    # não come mais uma vaga do dia).
    feitas = comecados_no_dia(con, processo, momento)
    if linha.get("iniciado_em") and str(linha["iniciado_em"])[:10] == momento[:10]:
        feitas -= 1
    if feitas >= int(teto):
        return nao(f"o teto do dia ({teto}) foi atingido")
    bd.escrever(
        """UPDATE pt_passos SET situacao=%s, tentativas=tentativas+1,
               iniciado_em=%s, terminado_em=NULL, quem=COALESCE(%s, quem)
            WHERE id=%s""", (EM_CURSO, momento, quem, int(linha["id"])))
    return {"pode": True, "chave": chave, "motivo": "", "passo": ler(con, chave)}


def terminar(con, chave: str, desfecho: str, *, agora: datetime,
             resultado: str = "", referencia: str | None = None) -> dict:
    """Grava como a operação terminou. ESCREVE.

    Só termina o que está EM_CURSO: terminar duas vezes, ou terminar o que
    nem começou, é erro do chamador e levanta.
    """
    if desfecho not in DESFECHOS:
        raise PassoError(f"Desfecho desconhecido: {desfecho!r}.")
    bd = banco(con)
    bd._escrita()
    linha = bd.um("SELECT * FROM pt_passos WHERE chave = %s FOR UPDATE", (chave,))
    if not linha:
        raise PassoError(f"Não há passo com a chave {chave}.")
    if linha["situacao"] != EM_CURSO:
        raise PassoError(f"O passo {chave} está {linha['situacao']}, e só se termina "
                         f"o que está em curso.")
    bd.escrever(
        """UPDATE pt_passos SET situacao=%s, terminado_em=%s, resultado=%s,
               referencia=COALESCE(%s, referencia) WHERE id=%s""",
        (desfecho, _iso(agora), str(resultado or "")[:500], referencia, int(linha["id"])))
    return ler(con, chave)


def retomar(con, *, agora: datetime) -> list[dict]:
    """Depois da queda: o EM_CURSO esquecido vira INCERTO. ESCREVE.

    Não volta a PREPARADO, de propósito: o pedido pode ter saído antes da
    queda, e repetir seria o envio em dobro. Devolve os que mudaram.
    """
    bd = banco(con)
    bd._escrita()
    limite = _iso(agora - EM_CURSO_ESQUECIDO)
    return [dict(r) for r in bd.escrever(
        """UPDATE pt_passos SET situacao=%s, terminado_em=%s,
               resultado='a máquina parou com o passo em curso: conferir na Central'
            WHERE situacao=%s AND iniciado_em < %s RETURNING *""",
        (INCERTO, _iso(agora), EM_CURSO, limite))]


def a_conferir(con, *, processo: str | None = None) -> list[dict]:
    """Os passos incertos, que só uma pessoa resolve. Só LÊ."""
    filtro, params = "", [INCERTO]
    if processo:
        filtro, params = " AND processo = %s", [INCERTO, str(processo)]
    return [dict(r) for r in banco(con).ler(
        f"SELECT * FROM pt_passos WHERE situacao = %s{filtro} ORDER BY iniciado_em, id",
        params)]


def conferir(con, chave: str, *, feito: bool, quem: str, nota: str,
             agora: datetime) -> dict:
    """A pessoa conferiu na Central o passo incerto. ESCREVE.

    `feito=True`: a Central tem a operação, e ela passa a FEITO. `False`: não
    tem, e ela passa a FALHOU — pode começar de novo, dentro do limite. A
    nota diz o que se viu, e fica no passo.
    """
    razao = " ".join(str(nota or "").split())
    if len(razao) < 5:
        raise PassoError("Diga o que se viu na Central (pelo menos cinco letras).")
    bd = banco(con)
    bd._escrita()
    linha = bd.um("SELECT * FROM pt_passos WHERE chave = %s FOR UPDATE", (chave,))
    if not linha:
        raise PassoError(f"Não há passo com a chave {chave}.")
    if linha["situacao"] != INCERTO:
        raise PassoError(f"O passo {chave} está {linha['situacao']}; só o incerto se confere.")
    bd.escrever(
        """UPDATE pt_passos SET situacao=%s, resultado=%s, conferido_por=%s,
               conferido_em=%s WHERE id=%s""",
        (FEITO if feito else FALHOU, f"conferido: {razao}"[:500], quem, _iso(agora),
         int(linha["id"])))
    return ler(con, chave)
