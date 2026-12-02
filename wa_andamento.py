"""O andamento pelo WhatsApp para quem prova ser o cliente, e o pedido de urgência.

    «andamento e urgência para quem prova ser o cliente (número cadastrado ou
     chave de segurança do protocolo)» — o titular, 02/12/2026

QUEM PROVA SER O CLIENTE
    1. O TELEFONE CADASTRADO. O número da conversa vem da Meta (`wa_id`): quem
       escreve não o escolhe. Se ele é o telefone cadastrado num protocolo do
       Caixa, a IA vê a situação pública dele (`acompanhamento_cliente.retrato`),
       sem pedir código. Na réplica, ~99% dos protocolos de novembro têm telefone;
       só ~16% tinham o código.
    2. A CHAVE DO PROTOCOLO. É o código de acompanhamento de oito caracteres
       (`acompanhamento_cliente`), sorteado por `secrets` e impresso no recibo e no
       protocolo de recepção. Até aqui nascia na primeira impressão; desde
       02/12/2026 nasce na abertura (`caixa_protocolo.abrir`). Número + chave já
       são conferidos por `wa_escrevente._identificar`, com trava de tentativas.
    Sem nenhum dos dois, NADA de andamento: só orientação geral (LGPD).

O QUE A IA VÊ
    Só o retrato público (número, situação em palavras simples, previsão,
    atualização, atribuição) e o comprovante limpo (serviço sem nome, exigência
    sem dado). O protesto fica de fora (sigilo, art. 27 da Lei 9.492/1997), como no
    portal. Orçamento e firma também: não têm o que acompanhar.

A URGÊNCIA
    `pedir_urgencia` vale só para protocolo identificado NESTA conversa. Vira um
    aviso URGENTE da Comunicação para o responsável do protocolo (o de
    `at_responsaveis`; sem ele, o do setor; sem ele, a gestão), assinado pela conta
    de robô. Um por protocolo por dia: o segundo pedido no mesmo dia não manda
    outro aviso. A urgência não promete prazo — quem decide é o escrevente.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import Any

from bd_nativo import banco

LOG = logging.getLogger("cartorio.wa_andamento")

DIAS = 120                  # protocolos abertos nos últimos 120 dias
NO_MAXIMO = 3               # os mais recentes; o resto o escrevente vê
FORA = frozenset({"PROTESTO", "FIRMAS"})
SITUACOES_FORA = frozenset({"CANCELADO"})

#: A atribuição do Caixa -> o setor dos responsáveis (`ge_responsaveis`).
SETOR_DA_ATRIBUICAO = {"RI": "RI", "NOTAS": "NOTAS", "RCPN": "RCPN", "RTD": "RCPJ_RTD",
                       "RCPJ": "RCPJ_RTD"}

TITULO_DA_URGENCIA = "Urgência pedida pelo cliente — protocolo {numero}"


# ------------------------------------------------------------- o telefone


def chave_do_telefone(texto: Any) -> tuple[str | None, str] | None:
    """(DDD ou None, últimos 8 dígitos) de um telefone, ou None. Só calcula.

    O cadastro guarda de muitos jeitos («(99) 99999-0000», «999990000», sem DDD);
    o WhatsApp manda «55» + DDD + número, às vezes sem o nono dígito. Os oito
    últimos dígitos e o DDD, quando há, são o que se compara."""
    d = re.sub(r"\D", "", str(texto or ""))
    if d.startswith("55") and len(d) in (12, 13):
        d = d[2:]
    if len(d) < 8:
        return None
    if len(d) in (10, 11):
        return d[:2], d[-8:]
    if len(d) in (8, 9):
        return None, d[-8:]
    return None


def mesmo_telefone(do_cadastro: Any, da_conversa: Any) -> bool:
    """O telefone do protocolo é o desta conversa? Só calcula.

    Os oito últimos dígitos iguais, e o DDD igual quando o cadastro o tem. O
    cadastro sem DDD é da cidade: vale o número."""
    a, b = chave_do_telefone(do_cadastro), chave_do_telefone(da_conversa)
    if not a or not b or a[1] != b[1]:
        return False
    return a[0] is None or b[0] is None or a[0] == b[0]


def protocolos_do_telefone(con: Any, wa_id: str, *, hoje: str) -> list[dict]:
    """Os protocolos recentes com o telefone desta conversa. SÓ LÊ.

    Cada item é o retrato público mais o comprovante limpo, como no portal."""
    if not chave_do_telefone(wa_id):
        return []
    import acompanhamento_cliente as AC
    desde = ((datetime.fromisoformat(hoje[:10]) if hoje else datetime.now())
             - timedelta(days=DIAS)).strftime("%Y-%m-%d")
    achados = []
    for p in banco(con).ler(
            """SELECT * FROM cx_protocolos
                WHERE telefone IS NOT NULL AND telefone <> '' AND data_abertura >= %s
                ORDER BY id DESC""", (desde,)):
        p = dict(p)
        if (str(p.get("atribuicao") or "").upper() in FORA
                or str(p.get("situacao") or "").upper() in SITUACOES_FORA
                or not AC.elegivel(p) or not mesmo_telefone(p.get("telefone"), wa_id)):
            continue
        try:
            r = dict(AC.retrato(con, p, hoje=hoje[:10]))
            r.update(AC.dados_do_comprovante(con, p, hoje=hoje[:10]))
        except Exception:                           # noqa: BLE001
            LOG.debug("o retrato do protocolo %s não saiu", p.get("id"), exc_info=True)
            continue
        achados.append(r)
        if len(achados) >= NO_MAXIMO:
            break
    return achados


# ------------------------------------------------------------- a urgência


def responsavel_do_protocolo(con: Any, protocolo: dict) -> dict:
    """{user_id, nome} de quem recebe a urgência. SÓ LÊ.

    Quem assumiu o protocolo (`at_responsaveis`, ativo); senão o responsável do
    setor da atribuição; senão a gestão."""
    import wa_ferramentas as FERR
    linha = banco(con).um(
        """SELECT u.id, u.full_name FROM at_responsaveis r JOIN users u ON u.id = r.usuario_id
            WHERE r.protocolo_id=%s AND u.active=1""", (int(protocolo["id"]),))
    if linha:
        return {"user_id": int(linha["id"]), "nome": FERR.primeiro_nome(linha["full_name"])}
    setor = SETOR_DA_ATRIBUICAO.get(str(protocolo.get("atribuicao") or "").upper(), "GESTAO")
    return FERR.quem_recebe_o_aviso(con, setor)


def ja_pediu_hoje(con: Any, numero: str, *, agora: str) -> bool:
    """Já saiu aviso de urgência deste protocolo hoje? SÓ LÊ."""
    return bool(banco(con).um(
        "SELECT 1 AS ha FROM cm_avisos WHERE titulo=%s AND criado_em >= %s LIMIT 1",
        (TITULO_DA_URGENCIA.format(numero=numero), str(agora)[:10])))


def pedir_urgencia(con: Any, numero: str, *, motivo: str, conversa_id: int,
                   agora: str) -> dict:
    """Manda o aviso URGENTE ao responsável do protocolo. ESCREVE.

    Devolve {"ok", "nome", "repetido", "aviso_id"}. Quem chama já conferiu que o
    protocolo foi identificado nesta conversa."""
    import comunicacao_avisos as CA
    p = banco(con).um("SELECT * FROM cx_protocolos WHERE numero=%s", (str(numero),))
    if not p:
        return {"ok": False}
    p = dict(p)
    dono = responsavel_do_protocolo(con, p)
    if ja_pediu_hoje(con, p["numero"], agora=agora):
        return {"ok": True, "repetido": True, "nome": dono.get("nome") or ""}
    if not dono.get("user_id"):
        return {"ok": False}
    texto = "\n".join((
        f"O cliente pediu urgência no protocolo {p['numero']} pelo WhatsApp.",
        f"Motivo que ele deu: {motivo}" if motivo else "Ele não disse o motivo.",
        f"Responda na conversa: /whatsapp/{int(conversa_id)}",
        "Nada foi prometido ao cliente: o prazo é decisão do escrevente."))
    aid = CA.criar_pelo_robo(con, titulo=TITULO_DA_URGENCIA.format(numero=p["numero"]),
                             texto=texto[:3000], urgencia=CA.URGENTE,
                             para=int(dono["user_id"]), agora=agora)
    return {"ok": True, "repetido": False, "nome": dono.get("nome") or "",
            "aviso_id": aid}
