"""A DESISTÊNCIA ANTES DA INTIMAÇÃO NÃO PAGA EMOLUMENTO — CN-MA art. 881, § 2º.

A NORMA (Código de Normas do Maranhão, Prov. 28/2026, art. 881, § 2º)
    «Havendo desistência do apontamento a protesto, desde que formalizada antes
    da realização da intimação do devedor, não incidirão os emolumentos
    previstos em lei.»

    Decisão do titular (02/12/2026): aplica às desistências sem intimação
    efetuada.

A RÉGUA (T043)
    A desistência é SEM EMOLUMENTO quando, no dia em que foi FORMALIZADA, o
    título não tinha intimação válida — `pt_atos` do tipo INTIMACAO, não
    cancelado, com data anterior ou igual à da formalização (o dia, e não a
    hora: a intimação do mesmo dia conta como feita).

    O dia da formalização é o MAIS ANTIGO destes, sem passar do dia de
    referência (o da desistência lavrada, ou hoje, antes de lavrar):
      - o pedido de desistência da CRA (DP ou AD) em `pt_cra_pedidos`,
        `recebido_em`, que não foi TRATADO (recusado pela escrevente);
      - o pedido registrado na ficha (`pt_desistencias_recebidas`, T040),
        `recebido_em`, que não foi RECUSADO;
      - sem nenhum dos dois, o próprio dia de referência.

    Por isso a intimação lançada DEPOIS do pedido não tira a isenção: o título
    intimado com a desistência já formalizada foi intimado indevidamente, e a
    desistência continua sem emolumento. A intimação cancelada não conta.

O QUE A REGRA MUDA (e onde)
    - `protesto_desistencia.aplicar` (o arquivo DP da CRA) não deixa o 17.4
      devido;
    - a rota da ficha (`atribuicoes_web.protesto_lancar`) não cobra nem o item
      da desistência nem o devido do procedimento, e não pede o caixa (#373):
      lavra direto, sem lançamento;
    - o retorno leva custa ZERO na ocorrência «3» (posições 467–476,
      `protesto_retorno._custa_da_retirada`);
    - o `CustasTitulo` informa retirada ZERO (`protesto_cra_custas.pendentes`);
    - a forma «a receber pela CRA» (T041) não é oferecida
      (`protesto_a_receber_cra.pode_usar`).

O SELO — NÃO ESTÁ CODIFICADO, E É DE PROPÓSITO
    O envelope do selo do Protesto (`ato_selado.envelope_do_protesto`) não tem
    campo de isenção: o `isento`/`isentoGratuito` medido é do civil, do RI e
    das notas, e o contrato do selador (`selador.py`) não o declara em nenhum
    schema do Protesto. O selo do Protesto sai pelo ITEM cobrado — e aqui não
    há item. Selar com o 17.4 seria selar um emolumento que a norma diz que
    não incide; selar «isento» seria inventar um envelope. A desistência sem
    emolumento fica LAVRADA SEM SELO, e quem tentar selá-la ouve
    `FRASE_DO_SELO`. É decisão do titular.
"""
from __future__ import annotations

import json
from typing import Any

from bd_nativo import banco

FUNDAMENTO = "CN-MA (Prov. 28/2026), art. 881, § 2º"

#: Os pedidos da CRA que formalizam a desistência — a dupla da régua única
#: (`protesto.TIPOS_DA_CRA_QUE_SAO_DESISTENCIA`), escrita aqui para este
#: módulo não depender da ordem dos imports.
TIPOS_DA_CRA = ("DP", "AD")
#: O pedido da CRA que a escrevente recusou não formaliza nada.
ESTADO_RECUSADO_DA_CRA = "TRATADO"
#: O pedido da ficha recusado também não.
ESTADO_RECUSADO_DA_FICHA = "RECUSADO"

#: A chave em `pt_atos.detalhe_json` da desistência lavrada sem emolumento.
CHAVE_NO_ATO = "sem_emolumento"

FRASE_DO_SELO = (
    "Desistência sem emolumento (CN-MA art. 881, § 2º): o Protesto sela pelo "
    "item cobrado, e aqui não há item. O selo do ato sem emolumento no "
    "Protesto não tem regra definida — é decisão do titular. Nada foi pedido "
    "ao selador.")

FRASE_DA_COBRANCA = (
    "Esta desistência foi formalizada antes da intimação do devedor e não "
    "paga emolumento (CN-MA art. 881, § 2º). Desmarque os itens e o protocolo "
    "e lance de novo — ela se lavra sem caixa. Se o apresentante já pagou, "
    "fale com o oficial.")


def _dia(valor: Any) -> str:
    return str(valor or "").strip()[:10]


def _br(dia: str) -> str:
    return f"{dia[8:10]}/{dia[5:7]}/{dia[:4]}" if len(dia) == 10 else "—"


def formalizacao(con, titulo_id: int, *, referencia: Any) -> dict:
    """O dia em que a desistência foi formalizada, e de onde ele veio. Só LÊ.

    `referencia` é o dia da desistência lavrada ou, antes de lavrar, hoje. O
    pedido recebido depois dele não conta (é de outra coisa, ou chegou com o
    título já desistido). Devolve `{"dia", "origem", "tabela", "pedido_id"}`;
    `origem` é CRA, FICHA ou ATO (sem pedido registrado).
    """
    bd = banco(con)
    teto = _dia(referencia)
    achados: list[tuple[str, str, str, int | None]] = []
    if bd.tem_tabela("pt_cra_pedidos"):
        for p in bd.ler(
                """SELECT id, recebido_em FROM pt_cra_pedidos
                    WHERE titulo_id = %s AND tipo IN (%s, %s)
                      AND estado <> %s""",
                (int(titulo_id), *TIPOS_DA_CRA, ESTADO_RECUSADO_DA_CRA)):
            achados.append((_dia(p["recebido_em"]), "CRA", "pt_cra_pedidos",
                            int(p["id"])))
    if bd.tem_tabela("pt_desistencias_recebidas"):
        for p in bd.ler(
                """SELECT id, recebido_em FROM pt_desistencias_recebidas
                    WHERE titulo_id = %s AND estado <> %s""",
                (int(titulo_id), ESTADO_RECUSADO_DA_FICHA)):
            achados.append((_dia(p["recebido_em"]), "FICHA",
                            "pt_desistencias_recebidas", int(p["id"])))
    validos = sorted(a for a in achados if len(a[0]) == 10 and a[0] <= teto)
    if validos:
        dia, origem, tabela, pedido = validos[0]
        return {"dia": dia, "origem": origem, "tabela": tabela,
                "pedido_id": pedido}
    return {"dia": teto, "origem": "ATO", "tabela": None, "pedido_id": None}


def intimacao_valida_ate(con, titulo_id: int, dia: Any) -> dict | None:
    """A primeira intimação válida do título feita até `dia`, ou None. Só LÊ."""
    return banco(con).um(
        """SELECT id, data_ato FROM pt_atos
            WHERE titulo_id = %s AND tipo = 'INTIMACAO'
              AND COALESCE(cancelado, 0) = 0
              AND substr(data_ato, 1, 10) <= %s
            ORDER BY data_ato, id LIMIT 1""", (int(titulo_id), _dia(dia)))


def _resposta(con, titulo_id: int, referencia: Any) -> dict | None:
    f = formalizacao(con, titulo_id, referencia=referencia)
    if not f["dia"] or intimacao_valida_ate(con, titulo_id, f["dia"]):
        return None
    de_onde = {"CRA": "pedido da CRA recebido em",
               "FICHA": "pedido registrado na ficha, recebido em",
               "ATO": "desistência de"}[f["origem"]]
    return {**f, "fundamento": FUNDAMENTO,
            "frase": (f"Desistência formalizada antes da intimação do devedor "
                      f"({de_onde} {_br(f['dia'])}): sem emolumento "
                      f"({FUNDAMENTO}).")}


def antes_de_lavrar(con, titulo_id: int, *, hoje: Any) -> dict | None:
    """A desistência que se lavrar HOJE neste título é sem emolumento? Só LÊ.

    Devolve o porquê (`dia`, `origem`, `frase`, …) ou None, quando ela paga.
    """
    return _resposta(con, titulo_id, hoje)


def da_desistencia(con, ato_id: Any) -> dict | None:
    """A desistência lavrada `ato_id` é sem emolumento? Só LÊ.

    None também quando o ato não é desistência viva.
    """
    try:
        ato_id = int(ato_id)
    except (TypeError, ValueError):
        return None
    ato = banco(con).um(
        """SELECT titulo_id, data_ato FROM pt_atos
            WHERE id = %s AND tipo = 'DESISTENCIA'
              AND COALESCE(cancelado, 0) = 0""", (ato_id,))
    if not ato:
        return None
    return _resposta(con, int(ato["titulo_id"]), ato["data_ato"])


def anotar_no_ato(con, ato_id: int, motivo: dict, *, agora: str) -> None:
    """Grava no `detalhe_json` da desistência por que ela não pagou. ESCREVE.

    É o rastro: a régua se refaz a cada leitura (`da_desistencia`), e a nota
    diz o que ela respondeu no dia da lavratura.
    """
    bd = banco(con)
    linha = bd.um("SELECT detalhe_json FROM pt_atos WHERE id = %s", (int(ato_id),))
    try:
        detalhe = json.loads((linha or {}).get("detalhe_json") or "{}")
    except ValueError:
        detalhe = {}
    if not isinstance(detalhe, dict):
        detalhe = {}
    detalhe[CHAVE_NO_ATO] = {
        "fundamento": FUNDAMENTO, "formalizada_em": motivo.get("dia"),
        "origem": motivo.get("origem"), "pedido_id": motivo.get("pedido_id"),
        "anotado_em": agora}
    bd.escrever("UPDATE pt_atos SET detalhe_json = %s WHERE id = %s",
                (json.dumps(detalhe, ensure_ascii=False), int(ato_id)))


def titulos_sem_emolumento_na_retirada(con, linhas: list[dict], *,
                                       hoje: Any) -> set[int]:
    """Dos títulos ainda não desistidos, os que desistiriam hoje sem emolumento.
    Só LÊ.

    Para as listas (o `CustasTitulo`): duas consultas para todos, e não duas
    por título. Cada linha traz `id`.
    """
    ids = sorted({int(l["id"]) for l in linhas})
    if not ids:
        return set()
    bd = banco(con)
    marcas = ",".join(["%s"] * len(ids))
    teto = _dia(hoje)
    formalizada: dict[int, str] = {i: teto for i in ids}

    def _menor(tid: int, dia: str) -> None:
        if len(dia) == 10 and dia <= teto and dia < formalizada[tid]:
            formalizada[tid] = dia

    if bd.tem_tabela("pt_cra_pedidos"):
        for p in bd.ler(
                f"""SELECT titulo_id, recebido_em FROM pt_cra_pedidos
                     WHERE titulo_id IN ({marcas}) AND tipo IN (%s, %s)
                       AND estado <> %s""",
                (*ids, *TIPOS_DA_CRA, ESTADO_RECUSADO_DA_CRA)):
            _menor(int(p["titulo_id"]), _dia(p["recebido_em"]))
    if bd.tem_tabela("pt_desistencias_recebidas"):
        for p in bd.ler(
                f"""SELECT titulo_id, recebido_em FROM pt_desistencias_recebidas
                     WHERE titulo_id IN ({marcas}) AND estado <> %s""",
                (*ids, ESTADO_RECUSADO_DA_FICHA)):
            _menor(int(p["titulo_id"]), _dia(p["recebido_em"]))
    primeira: dict[int, str] = {}
    for a in bd.ler(
            f"""SELECT titulo_id, MIN(substr(data_ato, 1, 10)) AS dia
                  FROM pt_atos
                 WHERE titulo_id IN ({marcas}) AND tipo = 'INTIMACAO'
                   AND COALESCE(cancelado, 0) = 0
                 GROUP BY titulo_id""", ids):
        primeira[int(a["titulo_id"])] = _dia(a["dia"])
    return {tid for tid in ids
            if not primeira.get(tid) or primeira[tid] > formalizada[tid]}
