"""A chamada ao escrevente: há cliente no WhatsApp esperando resposta de PESSOA.

O titular, 22/12/2026: «nao podemos mais ter respostas imprecisas. O agente responde
pelo cartório, ele nao pode responder que nao sabe ou dizer algo errado. Ele deve
entrar em contato com os esccreventes com chamadas bem chamativas para receber a
informacao que falta».

O QUE HAVIA, E NÃO BASTAVA
    O aviso da Comunicação do pedido nasce NORMAL (faixa aos 15 min, cartão aos 60),
    sem som, e vai a uma pessoa só. De 17 a 22/12/2026 ficaram dias sem resposta
    pedidos que já tinham aviso.

A CHAMADA NÃO GRAVA NADA
    É calculada do que já existe e some sozinha quando uma PESSOA responde ao cliente
    (ou o escrevente marca o pedido como feito):
      - pedido aberto sem mensagem de pessoa depois da última vez que ele mudou; e
      - conversa com o escrevente (a IA calada) com mensagem do cliente sem resposta.

QUEM É CHAMADO
    O responsável (da conversa, ou do setor do pedido). Passados
    `MINUTOS_PARA_TODOS`, ou não havendo responsável, todo mundo que atende.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, timedelta
from typing import Any

from bd_nativo import banco

import wa_ferramentas as FERR
import wa_fila as FILA
import wa_pedido as PEDIDO
import wa_schema as WA

LOG = logging.getLogger("cartorio.wa_chamada")

MINUTOS_PARA_TODOS = 5
DIAS_NO_MAXIMO = 30      # mais velho que isso é assunto da fila, e não de sirene
MENSAGENS_NA_TELA = 3
TEXTO_MAXIMO = 500

_SO_CORTESIA = re.compile(
    r"^(?:\W|ok(?:ay)?|obrigad[oa]|obg|valeu|vlw|blz|beleza|certo|ta|tudo|bem|bom|boa|"
    r"dia|tarde|noite|entendi|perfeito|show|grat[oa]|amem|de|nada|muito|sim|ate|mais|"
    r"logo|tchau)*$")

_ARQUIVOS = {"image": "[enviou uma foto]", "document": "[enviou um documento]",
             "video": "[enviou um vídeo]", "sticker": "[figurinha]",
             "audio": "[enviou um áudio]", "voice": "[enviou um áudio]"}


def so_cortesia(texto: Any) -> bool:
    """«ok», «obrigada», «bom dia»: não é pergunta que chame alguém. Só calcula."""
    t = unicodedata.normalize("NFKD", str(texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c)).strip()
    return bool(_SO_CORTESIA.match(t))


def _texto_da_mensagem(m: dict) -> str:
    tipo = m.get("tipo") or "text"
    corpo = str((m.get("transcricao") if tipo in ("audio", "voice") else m.get("texto"))
                or "").strip()
    marca = _ARQUIVOS.get(tipo, "")
    return (corpo or marca)[:TEXTO_MAXIMO]


def _minutos(desde: str, agora: str) -> int:
    de, ate = FILA._dt(desde), FILA._dt(agora)
    if not de or not ate:
        return 0
    return max(0, int((ate - de).total_seconds() // 60))


def _ultima_de_pessoa(bd: Any, conversa_id: int) -> str:
    """Quando alguém da casa (não a IA, não o aviso automático) escreveu por último,
    e a mensagem não falhou. O modelo da Meta não é resposta: só reabre a janela."""
    linha = bd.um(
        """SELECT max(criado_em) AS quando FROM wa_mensagem
            WHERE conversa_id=%s AND direcao='out' AND COALESCE(autor, '') <> 'ia'
              AND COALESCE(tipo, '') NOT IN ('aviso', 'modelo')
              AND COALESCE(entrega, '') <> 'failed'""",
        (int(conversa_id),))
    return str((linha or {}).get("quando") or "")


def _espera_o_cliente(bd: Any, conversa_id: int) -> bool:
    """O modelo de retomar saiu depois da última mensagem do cliente: a vez é dele, e
    não há o que o escrevente mandar antes de ele responder."""
    return bool(bd.um(
        """SELECT 1 AS ha FROM wa_mensagem
            WHERE conversa_id=%s AND direcao='out' AND tipo='modelo'
              AND COALESCE(entrega, '') <> 'failed'
              AND id > COALESCE((SELECT max(id) FROM wa_mensagem
                                  WHERE conversa_id=%s AND direcao='in'), 0)
            LIMIT 1""", (int(conversa_id), int(conversa_id))))


def _do_cliente(bd: Any, conversa_id: int, depois_de_saida_de_pessoa: str) -> list[dict]:
    linhas = bd.ler(
        """SELECT texto, tipo, transcricao, criado_em FROM wa_mensagem
            WHERE conversa_id=%s AND direcao='in' AND criado_em >= %s
            ORDER BY id DESC LIMIT %s""",
        (int(conversa_id), depois_de_saida_de_pessoa, MENSAGENS_NA_TELA))
    return [dict(m) for m in reversed(linhas)]


def pendentes(con: Any, *, agora: str) -> list[dict]:
    """As conversas em que o cliente espera uma pessoa, a mais antiga primeiro. SÓ LÊ."""
    bd = banco(con)
    corte = ((FILA._dt(agora) or datetime.now()) - timedelta(days=DIAS_NO_MAXIMO)
             ).strftime("%Y-%m-%dT%H:%M:%S")
    achadas: dict[int, dict] = {}

    def _item(conversa_id: int) -> dict:
        return achadas.setdefault(conversa_id, {
            "conversa_id": conversa_id, "desde": "", "falta": [], "numeros": [],
            "setor": "", "mensagens": []})

    for p in bd.ler(
            """SELECT * FROM wa_pedido WHERE situacao=%s
                  AND COALESCE(quando, aberto_em) >= %s ORDER BY id""",
            (PEDIDO.ABERTO, corte)):
        p = dict(p)
        cid = int(p["conversa_id"])
        humana = _ultima_de_pessoa(bd, cid)
        mudou = str(p.get("quando") or PEDIDO.aberto_desde(p))
        if humana and humana >= mudou:
            continue
        nasceu = PEDIDO.aberto_desde(p)
        desde = mudou if humana and humana >= nasceu else nasceu
        item = _item(cid)
        item["desde"] = min(filter(None, (item["desde"], desde)))
        item["setor"] = item["setor"] or str(p.get("setor") or "")
        item["numeros"].append(PEDIDO.numero(p))
        if p.get("resumo"):
            item["falta"].append(str(p["resumo"]))

    for c in bd.ler(
            f"""SELECT c.id, {FILA._ESPERANDO_DESDE} AS desde FROM wa_conversa c
                 WHERE c.modo=%s AND c.status <> %s
                   AND {FILA._ESPERANDO_DESDE} >= %s""",
            (WA.MODO_PESSOA, WA.RESOLVIDA, corte)):
        cid = int(c["id"])
        desde = str(c["desde"])
        if cid not in achadas and all(
                so_cortesia(_texto_da_mensagem(m))
                for m in _do_cliente(bd, cid, desde)):
            continue
        item = _item(cid)
        item["desde"] = min(filter(None, (item["desde"], desde)))

    saida = []
    for cid, item in achadas.items():
        c = bd.um("SELECT id, nome, wa_id, setor, responsavel_id FROM wa_conversa WHERE id=%s",
                  (cid,))
        if not c or _espera_o_cliente(bd, cid):
            continue
        setor = item["setor"] or FILA.setor_valido(c.get("setor")) or WA.SETOR_PADRAO
        dono = c.get("responsavel_id")
        if dono and not bd.um("SELECT 1 AS ha FROM users WHERE id=%s AND active=1", (int(dono),)):
            dono = None
        dono = dono or FERR.quem_recebe_o_aviso(con, setor).get("user_id")
        item["mensagens"] = [t for t in (
            _texto_da_mensagem(m)
            for m in _do_cliente(bd, cid, _ultima_de_pessoa(bd, cid))) if t]
        item.update(
            setor=setor, setor_nome=WA.SETORES.get(setor, setor),
            nome=str(c.get("nome") or "").strip() or f"cliente final {str(c.get('wa_id'))[-4:]}",
            dono=int(dono) if dono else None, minutos=_minutos(item["desde"], agora))
        saida.append(item)
    saida.sort(key=lambda i: (i["desde"], i["conversa_id"]))
    return saida


def da_pessoa(chamadas: list[dict], user_id: int) -> list[dict]:
    """As que chamam ESTA pessoa agora. Só calcula."""
    return [c for c in chamadas
            if c["dono"] in (None, int(user_id)) or c["minutos"] >= MINUTOS_PARA_TODOS]
