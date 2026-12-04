"""O TÍTULO COM MAIS DE UM DEVEDOR: um título, um protocolo, um ato (T049, 04/12/2026).

A remessa da CRA manda UM REGISTRO POR DEVEDOR, com os dados do título repetidos e
o número de controle do devedor na posição 297 (t22 = 1, 2, ...). Desde 30/10/2026
o sistema cria um `pt_titulos` por devedor e liga o seguinte ao primeiro
(`controle_devedor`, `titulo_principal_id`; ver `protesto_remessa._ligar_devedores`).
O apontamento já era um só (`protesto._lugar_do_primeiro`). O resto saía em dobro:
dois registros no Livro de Protesto, dois instrumentos, dois selos 17.1 e dois
17.2, e dois devidos em `pt_emolumentos_diferidos` por par.

O DESENHO (ordem do titular, 04/12/2026, «caminho B»): o devedor seguinte continua
em `pt_titulos`, mas é ACESSÓRIO do principal em todo ato.
  - cada devedor tem o seu aviso, a sua intimação e a sua certidão de intimação
    (a casa intima todos);
  - o 17.2 é «por título» (Tabela XVII, item 17.2, na redação da Lei estadual
    9.490/2011; tabela 2026, Res. GP 143/2025): ele e o seu selo saem uma vez, no
    primeiro ato de intimação lavrado no grupo. As outras intimações do grupo
    apontam para esse ato em `pt_atos.ato_principal_id` e não levam item;
  - o protesto, o pagamento, a desistência, o cancelamento e as ordens
    judiciais se lançam no PRINCIPAL e valem para o grupo: um registro no livro,
    um selo, um devido e um instrumento com todos os devedores (Lei 9.492/1997,
    art. 21, § 4º, e art. 22, VII). O acessório recebe a CÓPIA do ato
    (`espelhar`): o mesmo lugar no livro e o mesmo teor, sem reserva nova, sem
    selo, sem item e sem devido, com `ato_principal_id` apontando o ato do
    principal. A cópia existe porque a certidão, o retorno, o XML da CENPROT e a
    situação do título se leem por título, e o devedor seguinte tem de aparecer
    protestado (e cancelado) como o primeiro (Lei 9.492/1997, art. 30);
  - quem SOMA atos (repasse, livros, filas do instrumento e do selo) deixa a
    cópia de fora: `sem_copia`.

QUEM É DO GRUPO
    1. A LIGAÇÃO, quando existe: o principal e os títulos com
       `titulo_principal_id` apontando para ele e com o MESMO protocolo. O
       seguinte que se apontou sozinho, porque o primeiro saiu antes do
       apontamento, tem protocolo próprio e não é do grupo.
    2. SEM LIGAÇÃO NENHUMA, SÓ NO ACERVO DO E-OFÍCIO (34 pares medidos na réplica
       em 04/12/2026, com `controle_devedor` e `titulo_principal_id` vazios): o
       mesmo protocolo, o mesmo número do título e o mesmo nosso número, entre
       títulos trazidos do E-Ofício (`origem_chave` `tbAvisoProtesto:*`, a
       marca de `acervo_carga`) que não têm ligação em nenhum sentido. O
       principal é o de menor id. Medido na réplica: essa chave dá exatamente
       os 36 pares conhecidos (34 sem ligação, todos do E-Ofício; 2 ligados,
       do CG), e nenhum outro; as parcelas que dividem um protocolo têm números
       diferentes e ficam de fora. O E-Ofício só dá o mesmo protocolo à linha
       com controle diferente de «1». O título recebido por ESTE sistema não
       entra na reserva: desde 30/10 a remessa liga o devedor seguinte, e o par
       sem ligação daqui é outro caso (o protocolo repetido no retorno,
       `protesto_retorno`), que continua como era. Quando o SQL que liga os
       pares rodar, eles passam ao item 1 sem mudar de grupo.

ESTE MÓDULO SÓ LÊ, menos `espelhar` e `desfazer_copias`, que escrevem, e não
recusa nada: quem recusa é o domínio, com a frase daqui (`frase_do_acessorio`).
"""
from __future__ import annotations

import json
import re
from typing import Any, Iterable

from bd_nativo import banco

LIGACAO = "LIGACAO"
PROTOCOLO = "PROTOCOLO"

#: A marca do título trazido do E-Ofício (`acervo_carga`), sem `%` para servir
#: em SQL com e sem parâmetros.
DO_EOFICIO = "substr(COALESCE({a}.origem_chave, ''), 1, 16) = 'tbAvisoProtesto:'"

#: O título é ACESSÓRIO (devedor seguinte de um grupo). Alias `t` de pt_titulos.
#: É a mesma régua de `grupo`, em SQL, para as filas.
SQL_E_ACESSORIO = """(
    (t.titulo_principal_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM pt_titulos g1
         WHERE g1.id = t.titulo_principal_id
           AND COALESCE(btrim(g1.protocolo), '') = COALESCE(btrim(t.protocolo), '')))
    OR (t.titulo_principal_id IS NULL
        AND COALESCE(btrim(t.protocolo), '') <> ''
        AND substr(COALESCE(t.origem_chave, ''), 1, 16) = 'tbAvisoProtesto:'
        AND NOT EXISTS (SELECT 1 FROM pt_titulos g2
                         WHERE g2.titulo_principal_id = t.id)
        AND EXISTS (
            SELECT 1 FROM pt_titulos g3
             WHERE g3.id < t.id
               AND btrim(g3.protocolo) = btrim(t.protocolo)
               AND COALESCE(g3.numero_titulo, '') = COALESCE(t.numero_titulo, '')
               AND COALESCE(g3.nosso_numero, '') = COALESCE(t.nosso_numero, '')
               AND g3.titulo_principal_id IS NULL
               AND substr(COALESCE(g3.origem_chave, ''), 1, 16) = 'tbAvisoProtesto:'
               AND NOT EXISTS (SELECT 1 FROM pt_titulos g4
                                WHERE g4.titulo_principal_id = g3.id))))"""


def _protocolo(valor: Any) -> str:
    return str(valor or "").strip()


def _int(valor: Any) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def grupo(con, titulo_id: Any) -> dict | None:
    """O grupo do título, ou None quando ele tem um devedor só. Só LÊ.

    `{"principal_id", "acessorios", "membros", "por", "protocolo",
    "numero_titulo", "e_acessorio"}`. `membros` começa pelo principal, e os
    acessórios vêm na ordem dos ids (a ordem das linhas da remessa).
    """
    tid = _int(titulo_id)
    if tid is None:
        return None
    bd = banco(con)
    if not bd.tem_coluna("pt_titulos", "titulo_principal_id"):
        return None
    t = bd.um("""SELECT id, protocolo, numero_titulo, nosso_numero,
                        titulo_principal_id, origem_chave
                   FROM pt_titulos WHERE id = %s""", (tid,))
    if not t:
        return None
    principal_id = _int(t["titulo_principal_id"]) or tid
    ligados = bd.ler("""SELECT id, protocolo FROM pt_titulos
                         WHERE titulo_principal_id = %s ORDER BY id""",
                     (principal_id,))
    if t["titulo_principal_id"] or ligados:
        principal = bd.um("""SELECT id, protocolo, numero_titulo FROM pt_titulos
                              WHERE id = %s""", (principal_id,))
        if not principal:
            return None
        proto = _protocolo(principal["protocolo"])
        membros = [principal_id] + [int(x["id"]) for x in ligados
                                    if _protocolo(x["protocolo"]) == proto]
        if len(membros) < 2 or tid not in membros:
            return None
        return {"principal_id": principal_id, "acessorios": membros[1:],
                "membros": membros, "por": LIGACAO, "protocolo": proto,
                "numero_titulo": principal["numero_titulo"],
                "e_acessorio": tid != principal_id}
    proto = _protocolo(t["protocolo"])
    if not proto or not str(t["origem_chave"] or "").startswith("tbAvisoProtesto:"):
        return None
    candidatos = [int(x["id"]) for x in bd.ler(
        f"""SELECT o.id FROM pt_titulos o
            WHERE btrim(o.protocolo) = %s
              AND COALESCE(o.numero_titulo, '') = %s
              AND COALESCE(o.nosso_numero, '') = %s
              AND o.titulo_principal_id IS NULL
              AND {DO_EOFICIO.format(a="o")}
              AND NOT EXISTS (SELECT 1 FROM pt_titulos r
                               WHERE r.titulo_principal_id = o.id)
            ORDER BY o.id""",
        (proto, str(t["numero_titulo"] or ""), str(t["nosso_numero"] or "")))]
    if len(candidatos) < 2 or tid not in candidatos:
        return None
    return {"principal_id": candidatos[0], "acessorios": candidatos[1:],
            "membros": candidatos, "por": PROTOCOLO, "protocolo": proto,
            "numero_titulo": t["numero_titulo"],
            "e_acessorio": tid != candidatos[0]}


def principal(con, titulo_id: Any) -> int:
    """O id do principal do grupo; o próprio título, se ele está sozinho. Só LÊ."""
    g = grupo(con, titulo_id)
    return int(g["principal_id"]) if g else int(titulo_id)


def acessorio(con, titulo_id: Any) -> dict | None:
    """O grupo, quando o título é o devedor seguinte (acessório); senão None."""
    g = grupo(con, titulo_id)
    return g if g and g["e_acessorio"] else None


def frase_do_acessorio(g: dict, o_ato: str) -> str:
    """A recusa do ato lançado direto no acessório, pronta para o balcão."""
    return (f"Este título é o devedor seguinte do título "
            f"{g.get('numero_titulo') or '—'}, protocolo {g.get('protocolo') or '—'}: "
            f"o mesmo título com mais de um devedor (T049). {o_ato[:1].upper()}"
            f"{o_ato[1:]} se lança na ficha do título principal (id "
            f"{g['principal_id']}) e vale para todos os devedores, com um ato, um "
            f"selo e um emolumento. Nada foi lançado.")


def acessorios_entre(con, titulo_ids: Iterable[Any]) -> dict[int, int]:
    """Dos títulos pedidos, os acessórios: id → id do principal. Só LÊ."""
    ids = sorted({i for i in (_int(x) for x in titulo_ids) if i is not None})
    if not ids:
        return {}
    bd = banco(con)
    if not bd.tem_coluna("pt_titulos", "titulo_principal_id"):
        return {}
    marcas = ",".join(["%s"] * len(ids))
    saida = {}
    for r in bd.ler(f"""SELECT t.id FROM pt_titulos t
                         WHERE t.id IN ({marcas}) AND {SQL_E_ACESSORIO}""", ids):
        g = grupo(con, r["id"])
        if g:
            saida[int(r["id"])] = int(g["principal_id"])
    return saida


def _digitos(texto: Any) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def devedores(con, titulo_id: Any, colunas: str = "*") -> list[dict]:
    """Os devedores do TÍTULO INTEIRO: os do principal e os dos acessórios. Só LÊ.

    É o que o termo do protesto e o instrumento nomeiam (Lei 9.492/1997, art. 21,
    § 4º: «não poderão deixar de figurar no termo»). A mesma pessoa repetida
    numa linha seguinte (o mesmo documento) aparece uma vez. Título de um
    devedor: os dele, como sempre.
    """
    bd = banco(con)
    g = grupo(con, titulo_id)
    membros = g["membros"] if g else [int(titulo_id)]
    saida: list[dict] = []
    vistos: set[str] = set()
    for membro in membros:
        for d in bd.ler(f"SELECT {colunas} FROM pt_devedores WHERE titulo_id = %s "
                        f"ORDER BY id", (int(membro),)):
            d = dict(d)
            doc = _digitos(d.get("documento_numero"))
            if g and doc:
                if doc in vistos:
                    continue
                vistos.add(doc)
            saida.append(d)
    return saida


def intimacao_com_o_item(con, titulo_id: Any) -> dict | None:
    """O ato de intimação do grupo que leva o 17.2 e o selo, se já há. Só LÊ.

    É o primeiro ato de intimação válido do grupo, entre os que não apontam para
    outro VÁLIDO (`sem_copia`): se a intimação que levava o item foi tornada sem
    efeito, a do devedor seguinte que apontava para ela passa a levá-lo, e a
    próxima aponta para esta — o 17.2 continua um só. None quando o título está
    sozinho ou o grupo ainda não foi intimado.
    """
    g = grupo(con, titulo_id)
    if not g:
        return None
    bd = banco(con)
    marcas = ",".join(["%s"] * len(g["membros"]))
    copia = sem_copia(bd, "a")
    linha = bd.um(
        f"""SELECT a.id, a.titulo_id FROM pt_atos a
             WHERE a.titulo_id IN ({marcas}) AND a.tipo = 'INTIMACAO'
               AND COALESCE(a.cancelado, 0) = 0{copia}
             ORDER BY a.id LIMIT 1""", g["membros"])
    return dict(linha) if linha else None


def sem_copia(bd, alias: str = "a") -> str:
    """O pedaço de `WHERE` que deixa de fora o ato que é cópia ou que não leva
    item, enquanto o ato do principal está de pé. Só calcula.

    Para quem conta atos (repasse, livros, filas do selo e do instrumento): o
    grupo conta uma vez. Banco sem a coluna (esquema antigo de teste): vazio.
    """
    if not bd.tem_coluna("pt_atos", "ato_principal_id"):
        return ""
    return (f" AND ({alias}.ato_principal_id IS NULL OR EXISTS ("
            f"SELECT 1 FROM pt_atos pp WHERE pp.id = {alias}.ato_principal_id"
            f" AND COALESCE(pp.cancelado, 0) <> 0))")


#: O que a cópia leva do ato do principal. A marca da ordem judicial
#: (`ordem_*`) entra porque a certidão a lê no ato do próprio título.
COLUNAS_DA_COPIA = ("tipo", "data_ato", "teor", "observacao", "origem",
                    "criado_em", "criado_por", "livro_id", "folha", "verso",
                    "numero_ordem", "rotulo", "ordem_carater",
                    "ordem_manda_negativa", "ordem_segredo_de_justica",
                    "ordem_marcada_em", "ordem_marcada_por")


def espelhar(con, ato_id: int, acessorios: Iterable[Any], *,
             situacao: str | None) -> list[int]:
    """Copia o ato do principal para cada acessório. ESCREVE.

    A cópia tem o mesmo tipo, data, teor e lugar no livro (sem reserva nova:
    `nu_lugares` continua com um lugar), e `ato_principal_id` = o ato do
    principal. Não leva selo, item nem devido. O detalhe guarda a situação de
    antes de cada acessório, para `desfazer_copias` devolvê-la. `situacao`,
    quando vem, é a que o acessório passa a ter. Devolve os ids das cópias.
    """
    bd = banco(con)
    ato = bd.um("SELECT * FROM pt_atos WHERE id = %s", (int(ato_id),))
    if not ato:
        return []
    try:
        base = json.loads(ato.get("detalhe_json") or "{}")
    except (TypeError, ValueError):
        base = {}
    if not isinstance(base, dict):
        base = {}
    base.pop("pix", None)
    copias = []
    for acc in acessorios:
        antes = bd.um("SELECT situacao FROM pt_titulos WHERE id = %s FOR UPDATE",
                      (int(acc),))
        detalhe = {**base, "do_grupo": {
            "ato_principal_id": int(ato_id),
            "titulo_principal_id": int(ato["titulo_id"]),
            "situacao_antes": (antes or {}).get("situacao")}}
        colunas = ["titulo_id", "detalhe_json", "ato_principal_id",
                   *[c for c in COLUNAS_DA_COPIA if c in ato]]
        valores = [int(acc), json.dumps(detalhe, ensure_ascii=False), int(ato_id),
                   *[ato[c] for c in COLUNAS_DA_COPIA if c in ato]]
        novo = int(bd.escrever(
            f"""INSERT INTO pt_atos({', '.join(colunas)})
                VALUES ({', '.join(['%s'] * len(colunas))}) RETURNING id""",
            valores)[0]["id"])
        copias.append(novo)
        if situacao:
            bd.escrever("UPDATE pt_titulos SET situacao = %s WHERE id = %s",
                        (situacao, int(acc)))
    return copias


def copias_vivas(con, ato_id: Any) -> list[dict]:
    """As cópias válidas do ato no devedor seguinte (não a intimação dele, que
    é ato próprio). Só LÊ. Vazio no ato de título de um devedor."""
    bd = banco(con)
    if not bd.tem_coluna("pt_atos", "ato_principal_id"):
        return []
    return [dict(r) for r in bd.ler(
        """SELECT a.id, a.titulo_id, a.tipo FROM pt_atos a
            WHERE a.ato_principal_id = %s AND COALESCE(a.cancelado, 0) = 0
              AND a.tipo <> 'INTIMACAO'
            ORDER BY a.id""", (int(ato_id),))]


def desfazer_copias(con, ato_id: int, *, motivo: str) -> int:
    """O ato do principal foi desfeito (o selo não saiu): as cópias vão junto.
    ESCREVE.

    Cada cópia fica cancelada com o mesmo motivo, e o acessório volta à situação
    de antes, se ninguém mexeu nele desde a cópia. Devolve quantas desfez.
    """
    bd = banco(con)
    if not bd.tem_coluna("pt_atos", "ato_principal_id"):
        return 0
    # A INTIMAÇÃO DO DEVEDOR SEGUINTE NÃO É CÓPIA: é o ato dele, e fica.
    feitas = 0
    for c in bd.ler("""SELECT a.id, a.titulo_id, a.tipo, a.detalhe_json
                         FROM pt_atos a
                        WHERE a.ato_principal_id = %s
                          AND COALESCE(a.cancelado, 0) = 0
                          AND a.tipo <> 'INTIMACAO'
                        ORDER BY a.id""", (int(ato_id),)):
        try:
            antes = (json.loads(c["detalhe_json"] or "{}").get("do_grupo") or {}
                     ).get("situacao_antes")
        except (TypeError, ValueError, AttributeError):
            antes = None
        # O MOTIVO NÃO COMEÇA PELO DO ATO DESFEITO: a pendência «refazer» é do
        # principal (`protesto_selo_previo.pendencias_do_selo`), e o acessório
        # não a repete.
        bd.escrever("""UPDATE pt_atos SET cancelado = 1, motivo_cancelamento = %s
                        WHERE id = %s""",
                    (f"Cópia do ato {int(ato_id)} do título principal, que foi "
                     f"desfeito ({motivo})", int(c["id"])))
        if antes and c["tipo"] != "INTIMACAO":
            from protesto_selo_previo import SITUACAO_DO_ATO
            bd.escrever("""UPDATE pt_titulos SET situacao = %s
                            WHERE id = %s AND situacao = %s""",
                        (antes, int(c["titulo_id"]),
                         SITUACAO_DO_ATO.get(str(c["tipo"]), "")))
        feitas += 1
    return feitas
