"""A tabela de emolumentos do exercício novo: conferir, carregar e escolher.

POR QUE NÃO É `emolumentos.importar`
    Aquela carga copia o sistema antigo e apaga tudo antes de gravar. A tabela
    do ano novo não vem mais de lá: vem do anexo da Resolução do Tribunal, que
    está em `emolumentos_2027.py`. Aqui a carga SÓ ACRESCENTA — a tabela do ano
    anterior continua inteira, porque os atos protocolizados nele não levam o
    reajuste (Resolução-GP TJMA nº 120/2026, art. 1º, parágrafo único).

A CARGA NÃO DEPENDE DO DIA EM QUE É FEITA
    Ela grava o período das duas tabelas, e daí em diante quem escolhe é a data
    (`emolumentos.vigencia_em_vigor`). Carregada em dezembro, só passa a valer
    em 1º de janeiro; carregada em 4 de janeiro, vale na hora.

O QUE ELA RECUSA
    A tabela inteira, se um só valor não fechar: item sem preço de um lado e com
    preço do outro, valor que não é o do ano anterior vezes o índice da
    Resolução, soma que não dá o total, faixa a mais ou a menos. Tabela pela
    metade cobra errado sem ninguém ver.
"""
from __future__ import annotations

from decimal import Decimal
from datetime import date, timedelta
from typing import Any

import emolumentos as EMOL
import emolumentos_2027 as T27
from bd_nativo import banco
from caixa_schema import centavos, reais

#: `settings`: «1» manda ao selador a versão da tabela do ano do PROTOCOLO; «0»,
#: a do dia do selo. Existe porque o aparelho do Tribunal ainda não foi visto
#: respondendo em 2027 à versão de 2026: se ele a recusar, o ADMIN troca aqui e
#: o balcão volta a selar.
VERSAO_PELO_PROTOCOLO = "selo_versao_da_tabela_pelo_protocolo"

#: O «até» da última faixa, como a tabela da casa o escreve.
SEM_LIMITE = 99999999999999

FUNDOS = ("ferc", "fadep", "femp", "ferrfis")
_TOLERANCIA = Decimal("1")          # um centavo, do arredondamento do Tribunal


class ExercicioError(ValueError):
    """A carga foi recusada; nada foi gravado."""


#: O último dia da tabela anterior.
VESPERA = (date.fromisoformat(T27.INICIO) - timedelta(days=1)).isoformat()


def _anterior(bd) -> int | None:
    """A tabela do ano anterior: a do último dia antes da nova. Só LÊ."""
    return EMOL.vigencia_em_vigor(bd, VESPERA)


def _linhas_da_nova(bd, anterior: int) -> tuple[list[dict], list[dict]]:
    """(valores, faixas) da tabela nova, na ordem da anterior. Só LÊ."""
    valores = []
    for r in bd.ler(
            """SELECT v.servico, v.id_tj, s.codigo_tj, v.emolumentos, v.total
                 FROM cx_servico_valores v JOIN cx_servicos s ON s.codigo = v.servico
                WHERE v.vigencia = %s ORDER BY v.id""", (anterior,)):
        codigo = str(r["codigo_tj"] or "").strip()
        valores.append({**r, "codigo_tj": codigo,
                        "novo": T27.ITENS.get(codigo, (0, 0, 0, 0, 0, 0))})
    faixas = []
    novas = {(t, f[0]): f for t, lista in T27.FAIXAS.items() for f in lista}
    for r in bd.ler(
            """SELECT tabela, de, ate, codigo_tj, emolumentos, total, id_tj
                 FROM cx_faixas WHERE vigencia = %s ORDER BY id""", (anterior,)):
        codigo = str(r["codigo_tj"] or "").strip()
        faixas.append({**r, "codigo_tj": codigo,
                       "nova": novas.get((int(r["tabela"]), codigo)),
                       "novo": T27.ITENS.get(codigo, (0, 0, 0, 0, 0, 0))})
    return valores, faixas


def _confere_indice(velho: Any, novo: int) -> bool:
    esperado = Decimal(centavos(velho)) * Decimal(T27.INDICE)
    return abs(Decimal(novo) - esperado) <= _TOLERANCIA


def divergencias(valores: list[dict], faixas: list[dict]) -> list[str]:
    """O que impede a carga, em frases. Só calcula."""
    import custas
    # O arredondamento do próprio Tribunal que a casa já conhece (o 15.17).
    conhecidas = {(d["codigo_tj"], d["campo"]) for d in custas.DIVERGENCIAS_CONHECIDAS}
    fora = []
    for r in valores + faixas:
        codigo, novo = r["codigo_tj"] or "(sem código)", r["novo"]
        if sum(novo[:5]) != novo[5]:
            fora.append(f"{codigo}: a soma não dá o total da tabela nova")
        if not _confere_indice(r["emolumentos"], novo[0]):
            fora.append(f"{codigo}: era {r['emolumentos']}, passaria a {reais(novo[0])}, "
                        f"e não é o índice de {T27.INDICE}")
        for nome, valor in zip(FUNDOS, novo[1:5]):
            esperado = novo[0] * Decimal(str(EMOL.PERCENTUAIS[nome]))
            if (codigo, nome) not in conhecidas and abs(valor - esperado) > _TOLERANCIA:
                fora.append(f"{codigo}: o {nome.upper()} não é o percentual do emolumento")
    faltam = set(T27.ITENS) - {r["codigo_tj"] for r in valores}
    fora += [f"{c}: está na tabela nova e não tem preço na anterior" for c in sorted(faltam)]
    da_casa = {(int(r["tabela"]), r["codigo_tj"]) for r in faixas}
    da_nova = {(t, f[0]) for t, lista in T27.FAIXAS.items() for f in lista}
    fora += [f"faixa {c} da tabela {t}: só existe em uma das duas"
             for t, c in sorted(da_casa ^ da_nova)]
    if len(da_casa) != len(faixas):
        fora.append("há faixa repetida na tabela anterior")
    for r in faixas:
        if r["nova"] and r["nova"][1] and not _confere_indice(r["de"], r["nova"][1]):
            fora.append(f"faixa {r['codigo_tj']}: o começo da faixa não é o índice")
    teto = T27.ITENS[T27.FAIXAS[EMOL.TABELA_RI][-1][0]][0]
    if teto != T27.TETO:
        fora.append(f"o teto do art. 37 é {reais(T27.TETO)}, e a última faixa dá {reais(teto)}")
    return fora


def _marcar_a_corrente(bd) -> int | None:
    """Acerta a marca `vigente` com o dia de hoje. ESCREVE."""
    corrente = EMOL.vigencia_em_vigor(bd)
    if corrente is not None:
        bd.escrever("UPDATE cx_vigencias SET vigente = CASE WHEN codigo = %s "
                    "THEN 1 ELSE 0 END", (corrente,))
    return corrente


def situacao(con) -> dict:
    """O que a tela diz da tabela nova. Só LÊ."""
    bd = banco(con)
    base = {"descricao": T27.DESCRICAO, "norma": T27.NORMA, "inicio": T27.INICIO,
            "codigo": T27.CODIGO}
    if bd.um("SELECT codigo FROM cx_vigencias WHERE codigo = %s", (T27.CODIGO,)):
        return {**base, "carregada": True, "divergencias": [],
                "em_vigor": EMOL.vigencia_em_vigor(bd) == T27.CODIGO}
    anterior = _anterior(bd)
    if anterior is None:
        return {**base, "carregada": False, "em_vigor": False,
                "divergencias": ["não há tabela anterior carregada para conferir"]}
    valores, faixas = _linhas_da_nova(bd, anterior)
    return {**base, "carregada": False, "em_vigor": False,
            "itens": sum(1 for r in valores if r["novo"][5]), "faixas": len(faixas),
            "divergencias": divergencias(valores, faixas)}


def carregar(con, *, agora: str) -> dict:
    """Acrescenta a tabela nova e grava o período das duas. ESCREVE.

    Quem chama abre a transação: recusada no meio, nada fica. Chamada de novo,
    não duplica nem regrava preço — só acerta a marca da tabela corrente.
    """
    bd = banco(con)
    bd.travar("cx_vigencias:exercicio")
    if bd.um("SELECT codigo FROM cx_vigencias WHERE codigo = %s", (T27.CODIGO,)):
        corrente = _marcar_a_corrente(bd)
        return {"vigencia": T27.CODIGO, "ja_carregada": True, "vigente": corrente,
                "frase": f"A {T27.DESCRICAO} já estava carregada. Nenhum preço foi alterado."}
    velha = _anterior(bd)
    if velha is None:
        raise ExercicioError("Não há tabela de emolumentos carregada para conferir a nova. "
                             "Nada foi gravado.")
    valores, faixas = _linhas_da_nova(bd, velha)
    fora = divergencias(valores, faixas)
    if fora:
        raise ExercicioError(
            f"A {T27.DESCRICAO} NÃO foi carregada: {len(fora)} ponto(s) não fecham com a "
            f"tabela anterior ({velha}) — {'; '.join(fora[:3])}. Nada foi gravado.")
    # Só preenche o que está vazio: período já gravado pela casa não se troca.
    bd.escrever("UPDATE cx_vigencias SET inicio = COALESCE(inicio, %s), "
                "fim = COALESCE(fim, %s) WHERE codigo = %s",
                (T27.INICIO_DA_ANTERIOR, VESPERA, velha))
    bd.escrever(
        """INSERT INTO cx_vigencias
               (codigo, descricao, vigente, servicos, faixas, importado_em, inicio, fim)
           VALUES (%s,%s,0,%s,%s,%s,%s,NULL)""",
        (T27.CODIGO, T27.DESCRICAO, len(valores), len(faixas), agora, T27.INICIO))
    for r in valores:
        emol, ferc, fadep, femp, ferrfis, total = map(reais, r["novo"])
        bd.escrever(
            """INSERT INTO cx_servico_valores
                   (servico, vigencia, emolumentos, ferc, femp, fadep, ferrfis, total, id_tj)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (r["servico"], T27.CODIGO, emol, ferc, femp, fadep, ferrfis, total, r["id_tj"]))
    for r in faixas:
        emol, ferc, fadep, femp, ferrfis, total = map(reais, r["novo"])
        _, de, ate = r["nova"]
        bd.escrever(
            """INSERT INTO cx_faixas
                   (tabela, vigencia, de, ate, codigo_tj, emolumentos, ferc, femp,
                    fadep, ferrfis, total, id_tj)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (r["tabela"], T27.CODIGO, reais(de), reais(SEM_LIMITE if ate is None else ate),
             r["codigo_tj"], emol, ferc, femp, fadep, ferrfis, total, r["id_tj"]))
    corrente = _marcar_a_corrente(bd)
    itens = sum(1 for r in valores if r["novo"][5])
    quando = ("já vale para os protocolos deste ano" if corrente == T27.CODIGO
              else f"passa a valer em {T27.INICIO[8:]}/{T27.INICIO[5:7]}/{T27.INICIO[:4]}")
    return {"vigencia": T27.CODIGO, "ja_carregada": False, "anterior": velha,
            "vigente": corrente, "itens": itens, "faixas": len(faixas),
            "frase": (f"{T27.DESCRICAO} carregada: {itens} itens com preço e {len(faixas)} "
                      f"faixas, todos conferidos com a tabela anterior vezes o índice. Ela "
                      f"{quando}; os protocolos do ano anterior continuam na tabela deles.")}


# ----------------------------------------------------------- a versão no selo

CAMPOS_DA_VERSAO = ("versaoTabelaDeCustas", "codigoTabelaCusta")


def _dia_do_ato(bd, *, tabela: Any, ato_id: Any, protocolo_id: Any,
                hoje: str) -> str | None:
    """O dia que escolhe a tabela deste selo; None vale hoje. Só LÊ."""
    if str(tabela or "") == "pt_atos" and ato_id is not None:
        # NO PROTESTO QUEM MANDA É A PROTOCOLIZAÇÃO DO TÍTULO, e a regra é a de
        # `protesto_posteriori`: a mesma data que calculou o preço.
        import protesto_posteriori as POS
        a = bd.um("SELECT titulo_id, tipo FROM pt_atos WHERE id = %s", (int(ato_id),))
        if a:
            cobranca = POS.cobranca_do_ato(bd, a["titulo_id"], a["tipo"], hoje=hoje)
            if cobranca.get("data_da_tabela"):
                return cobranca["data_da_tabela"]
            return POS.regime(bd, a["titulo_id"]).get("data_da_protocolizacao")
    return EMOL.data_do_protocolo(bd, protocolo_id)


def versao_no_envelope(con, dados: Any, *, tabela: Any = None, ato_id: Any = None,
                       protocolo_id: Any = None, item_id: Any = None,
                       hoje: str) -> Any:
    """O envelope com a versão da tabela que COBROU o ato. Só LÊ.

    O selo leva a data em que a tabela passou a valer. Ela era uma configuração
    única, e uma só não serve à virada: o protocolo de 2026 selado em 2027 foi
    cobrado pela tabela velha, e o de 2027 pela nova. Troca só a data; o prefixo
    da atribuição (`01` a `05`) fica. Sem período gravado, devolve como veio.
    """
    hoje = str(hoje)[:10]
    if hoje < T27.INICIO:
        return dados                # uma tabela só: o selo sai como sempre saiu
    bd = banco(con)
    if protocolo_id is None and str(item_id or "").strip().isdigit():
        protocolo_id = bd.valor("SELECT protocolo_id FROM cx_protocolo_atos WHERE id = %s",
                                (int(item_id),))
    if not isinstance(dados, dict) or not bd.tem_tabela("cx_vigencias"):
        return dados
    pelo_protocolo = not bd.tem_tabela("settings") or bd.valor(
        "SELECT value FROM settings WHERE key = %s", (VERSAO_PELO_PROTOCOLO,)) != "0"
    dia = (_dia_do_ato(bd, tabela=tabela, ato_id=ato_id, protocolo_id=protocolo_id,
                       hoje=hoje) if pelo_protocolo else None) or hoje
    codigo = EMOL.vigencia_em_vigor(bd, dia)
    inicio = (bd.valor("SELECT inicio FROM cx_vigencias WHERE codigo = %s", (codigo,))
              if bd.tem_coluna("cx_vigencias", "inicio") else None)
    data = "".join(c for c in str(inicio or "")[:10] if c.isdigit())
    if len(data) != 8:
        return dados

    def trocar(no: Any) -> Any:
        if isinstance(no, dict):
            return {k: (f"{str(v)[:2]}{data}" if k in CAMPOS_DA_VERSAO
                        and len(str(v)) == 10 and str(v).isdigit() else trocar(v))
                    for k, v in no.items()}
        return [trocar(x) for x in no] if isinstance(no, list) else no
    return trocar(dados)


def vigencia_do_envelope(con, dados: Any) -> int | None:
    """A tabela que a versão do envelope diz. Só LÊ. None sem período gravado."""
    def achar(no: Any) -> str | None:
        filhos = no.items() if isinstance(no, dict) else (
            ((None, x) for x in no) if isinstance(no, list) else ())
        for k, v in filhos:
            if k in CAMPOS_DA_VERSAO and len(str(v)) == 10 and str(v).isdigit():
                return str(v)[2:]
            achado = achar(v)
            if achado:
                return achado
        return None
    data = achar(dados)
    if not data:
        return None
    codigo = banco(con).valor(
        "SELECT codigo FROM cx_vigencias WHERE inicio = %s ORDER BY codigo LIMIT 1",
        (f"{data[:4]}-{data[4:6]}-{data[6:]}",))
    return int(codigo) if codigo is not None else None
