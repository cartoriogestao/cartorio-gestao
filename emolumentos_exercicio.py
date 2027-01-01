"""A tabela de emolumentos do exercício novo: receber, conferir, carregar e escolher.

A TABELA MORA NO BANCO, E NÃO NO PROGRAMA (decisão do titular, 01/01/2027)
    O ADMIN envia na tela o PDF da Resolução do Tribunal; `emolumentos_anexo` o
    lê, e o que ele traz fica em `cx_tabelas_recebidas`. Conferida e carregada,
    vira vigência, preços e faixas nas mesmas tabelas de sempre. Ano novo não
    pede versão nova do sistema.

POR QUE NÃO É `emolumentos.importar`
    Aquela carga copia o sistema antigo e apaga tudo antes de gravar. Aqui a
    carga SÓ ACRESCENTA — a tabela do ano anterior continua inteira, porque os
    atos protocolizados nele não levam o reajuste (Resolução-GP TJMA nº
    120/2026, art. 1º, parágrafo único).

A CARGA NÃO DEPENDE DO DIA EM QUE É FEITA
    Ela grava o período das duas tabelas, e daí em diante quem escolhe é a data
    (`emolumentos.vigencia_em_vigor`). Carregada em dezembro, só passa a valer
    em 1º de janeiro; carregada em 4 de janeiro, vale na hora.

O QUE A CONFERÊNCIA DIZ
    Cada valor novo é comparado com o do ano anterior vezes o índice. O que não
    fecha cai em duas listas: `impede` (a tabela está quebrada, e não entra) e
    `confirmar` (o valor está íntegro, mas não é o do índice — o Tribunal pode
    ter mudado aquele item por outra razão). A segunda só entra com o ADMIN
    dizendo que conferiu no anexo. Muitos itens fora do índice não são mudança
    do Tribunal, e sim arquivo ou índice errado: aí impede.
"""
from __future__ import annotations

import hashlib
import json
from decimal import Decimal
from datetime import date, timedelta
from typing import Any

import emolumentos as EMOL
import emolumentos_anexo as ANEXO
from bd_nativo import banco
from caixa_schema import centavos, reais

#: `settings`: «1» manda ao selador a versão da tabela do ano do PROTOCOLO; «0»,
#: a do dia do selo. Existe porque o aparelho do Tribunal ainda não foi visto
#: respondendo em 2027 à versão de 2026: se ele a recusar, o ADMIN troca aqui e
#: o balcão volta a selar.
VERSAO_PELO_PROTOCOLO = "selo_versao_da_tabela_pelo_protocolo"

#: Até a véspera deste dia a casa só teve UMA tabela com selo (a de 2026), e o
#: envelope sai como veio. É data da história, e não do exercício: não se muda.
PRIMEIRA_VIRADA = "2027-01-01"

#: O «até» da última faixa, como a tabela da casa o escreve.
SEM_LIMITE = 99999999999999

#: A Tabela XVIII (contratos marítimos) não é de atribuição desta serventia: os
#: itens dela estão no catálogo sem preço, e assim continuam.
FORA_DA_CASA = ("18.",)

#: Acima disto, «fora do índice» é arquivo ou índice errado.
MAXIMO_A_CONFIRMAR = 20

FUNDOS = ("ferc", "fadep", "femp", "ferrfis")
SEM_PRECO = (0, 0, 0, 0, 0, 0)
_TOLERANCIA = Decimal("1")          # um centavo, do arredondamento do Tribunal


class ExercicioError(ValueError):
    """A tabela foi recusada; nada foi gravado."""


# ------------------------------------------------------------ receber o PDF

def _vespera(inicio: str) -> str:
    return (date.fromisoformat(inicio) - timedelta(days=1)).isoformat()


def _dia(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def _tem_a_tabela(bd) -> bool:
    return bool(bd.tem_tabela("cx_tabelas_recebidas"))


def _abrir(linha: dict | None) -> dict | None:
    """A linha do banco, com o conteúdo do anexo aberto."""
    return {**linha, **json.loads(linha["dados"])} if linha else None


def _a_carregar(bd) -> dict | None:
    return _abrir(bd.um("SELECT * FROM cx_tabelas_recebidas WHERE carregada_em IS NULL "
                        "ORDER BY codigo DESC LIMIT 1")) if _tem_a_tabela(bd) else None


def _ultima_carregada(bd) -> dict | None:
    return bd.um("SELECT codigo, norma, descricao, inicio, carregada_em FROM cx_tabelas_recebidas "
                 "WHERE carregada_em IS NOT NULL ORDER BY inicio DESC LIMIT 1"
                 ) if _tem_a_tabela(bd) else None


def ha_tabela_carregada(con) -> str | None:
    """A descrição da última tabela que entrou pelo PDF, ou None. Só LÊ."""
    ultima = _ultima_carregada(banco(con))
    return ultima["descricao"] if ultima else None


def receber(con, pdf: bytes, *, agora: str, arquivo: str = "", por: str = "",
            informado: dict | None = None) -> dict:
    """Lê o PDF e guarda no banco o que ele traz. NÃO muda preço nenhum. ESCREVE.

    Uma tabela por vez fica à espera: enviar outro PDF troca a que esperava.
    """
    try:
        lido = ANEXO.ler_pdf(pdf, informado)
    except ANEXO.AnexoError as erro:
        raise ExercicioError(f"{erro} Nada foi gravado.") from erro
    bd = banco(con)
    bd.travar("cx_vigencias:exercicio")
    codigo = int(lido["inicio"].replace("-", ""))
    descricao = f"Tabela de {lido['inicio'][:4]} — {lido['norma']}"
    if bd.um("SELECT codigo FROM cx_vigencias WHERE codigo = %s OR inicio >= %s",
             (codigo, lido["inicio"])):
        raise ExercicioError(f"Já há tabela carregada que começa em {_dia(lido['inicio'])} ou "
                             f"depois. Nada foi alterado.")
    bd.escrever("DELETE FROM cx_tabelas_recebidas WHERE carregada_em IS NULL")
    dados = {k: lido[k] for k in ("itens", "limites", "sem_soma", "pela_metade",
                                  "poupa_o_protocolado")}
    bd.escrever(
        """INSERT INTO cx_tabelas_recebidas
               (codigo, norma, descricao, inicio, indice, teto, dados, arquivo, sha256,
                recebida_em, recebida_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (codigo, lido["norma"], descricao, lido["inicio"], lido["indice"], lido["teto"],
         json.dumps(dados, ensure_ascii=False), str(arquivo or "")[:200],
         hashlib.sha256(pdf).hexdigest(), agora, por))
    return {"codigo": codigo, "descricao": descricao, "inicio": lido["inicio"],
            "indice": lido["indice"], "itens_no_anexo": len(lido["itens"])}


# ----------------------------------------------------------------- conferir

def _linhas_da_nova(bd, nova: dict, anterior: int) -> tuple[list[dict], list[dict]]:
    """(valores, faixas) da tabela nova, na ordem da anterior. Só LÊ."""
    itens, limites = nova["itens"], nova["limites"]
    valores = []
    for r in bd.ler(
            """SELECT v.servico, v.id_tj, s.codigo_tj, v.emolumentos, v.total
                 FROM cx_servico_valores v JOIN cx_servicos s ON s.codigo = v.servico
                WHERE v.vigencia = %s ORDER BY v.id""", (anterior,)):
        codigo = str(r["codigo_tj"] or "").strip()
        valores.append({**r, "codigo_tj": codigo, "novo": itens.get(codigo, SEM_PRECO)})
    faixas = []
    for r in bd.ler(
            """SELECT tabela, de, ate, codigo_tj, emolumentos, total, id_tj
                 FROM cx_faixas WHERE vigencia = %s ORDER BY id""", (anterior,)):
        codigo = str(r["codigo_tj"] or "").strip()
        faixas.append({**r, "codigo_tj": codigo, "limites": limites.get(codigo),
                       "novo": itens.get(codigo, SEM_PRECO)})
    return valores, faixas


def _pelo_indice(velho: Any, novo: int, indice: str) -> bool:
    return abs(Decimal(novo) - Decimal(centavos(velho)) * Decimal(indice)) <= _TOLERANCIA


def _conferir_valores(nova: dict, linhas: list[dict]) -> list[str]:
    import custas
    # O arredondamento do próprio Tribunal que a casa já conhece (o 15.17).
    conhecidas = {(d["codigo_tj"], d["campo"]) for d in custas.DIVERGENCIAS_CONHECIDAS}
    fora = {}
    for r in linhas:
        codigo, novo = r["codigo_tj"] or "(sem código)", r["novo"]
        if centavos(r["emolumentos"]) and not novo[5]:
            if codigo not in nova["pela_metade"] + nova["sem_soma"]:    # esses já impedem
                fora[codigo] = (f"{codigo}: custa {r['total']} hoje e não está no anexo; "
                                f"ficará SEM PREÇO (0,00)")
            continue
        if not _pelo_indice(r["emolumentos"], novo[0], nova["indice"]):
            fora[codigo] = (f"{codigo}: era {r['emolumentos'] or '0,00'}, passaria a "
                            f"{reais(novo[0])}, e não é o índice")
        for nome, valor in zip(FUNDOS, novo[1:5]):
            esperado = novo[0] * Decimal(str(EMOL.PERCENTUAIS[nome]))
            if (codigo, nome) not in conhecidas and abs(valor - esperado) > _TOLERANCIA:
                fora.setdefault(codigo, f"{codigo}: o {nome.upper()} não é o percentual "
                                        f"do emolumento")
    return list(fora.values())


def _conferir_faixas(nova: dict, faixas: list[dict]) -> tuple[list[str], list[str]]:
    """(impede, confirmar): as faixas têm de cobrir tudo, sem buraco nem sobra."""
    impede, confirmar = [], []
    por_tabela: dict[int, list[dict]] = {}
    for r in faixas:
        por_tabela.setdefault(int(r["tabela"]), []).append(r)
    precos = set(nova["itens"])
    for tabela, linhas in sorted(por_tabela.items()):
        nome = f"tabela de faixas {tabela}"
        codigos = [r["codigo_tj"] for r in linhas]
        if len(set(codigos)) != len(codigos):
            impede.append(f"{nome}: há faixa repetida na tabela anterior")
        raizes = {c.rsplit(".", 1)[0] for c in codigos}
        no_anexo = {c for c in precos if c.rsplit(".", 1)[0] in raizes}
        for c in sorted(no_anexo ^ set(codigos)):
            impede.append(f"faixa {c}: só existe em uma das duas tabelas")
        if any(r["limites"] is None for r in linhas):
            impede += [f"faixa {r['codigo_tj']}: não li de quanto a quanto ela vai"
                       for r in linhas if r["limites"] is None and r["codigo_tj"] in no_anexo]
            continue
        ordem = sorted((r["limites"] for r in linhas), key=lambda x: x[0])
        if (ordem[0][0] != 0 or ordem[-1][1] is not None
                or any(a[1] is None or b[0] != a[1] + 1 for a, b in zip(ordem, ordem[1:]))):
            impede.append(f"{nome}: há buraco ou sobra entre uma faixa e outra")
        for r in linhas:
            if r["limites"][0] and not _pelo_indice(r["de"], r["limites"][0], nova["indice"]):
                confirmar.append(f"faixa {r['codigo_tj']}: começava em {r['de']}, passaria a "
                                 f"{reais(r['limites'][0])}, e não é o índice")
    return impede, confirmar


def conferir(nova: dict, valores: list[dict], faixas: list[dict]) -> dict:
    """{'impede': [...], 'confirmar': [...]}, em frases. Só calcula."""
    impede, confirmar = _conferir_faixas(nova, faixas)
    confirmar = _conferir_valores(nova, valores + faixas) + confirmar
    da_casa = {r["codigo_tj"] for r in valores + faixas}
    impede += [f"{c}: no PDF, a soma não dá o total" for c in nova["sem_soma"]
               if not c.startswith(FORA_DA_CASA)]
    com_preco = {r["codigo_tj"] for r in valores + faixas if centavos(r["emolumentos"])}
    impede += [f"{c}: no PDF, só li parte dos valores" for c in nova["pela_metade"]
               if c in com_preco]
    confirmar += [f"{c}: tem preço no anexo ({reais(v[5])}) e não tem na casa; continuaria sem"
                  for c, v in nova["itens"].items()
                  if v[5] and c not in da_casa and not c.startswith(FORA_DA_CASA)]
    ultima = [r["novo"][0] for r in faixas if int(r["tabela"]) == EMOL.TABELA_RI
              and r["limites"] and r["limites"][1] is None]
    if ultima != [nova["teto"]]:
        impede.append(f"o limite máximo da Resolução é {reais(nova['teto'])}, e a última faixa "
                      f"do 16.3 dá {reais(ultima[0]) if ultima else 'nada'}")
    if len(confirmar) > MAXIMO_A_CONFIRMAR:
        impede.append(f"{len(confirmar)} valores não são os do ano anterior vezes o índice: o "
                      f"arquivo ou o índice está errado")
    if not nova["poupa_o_protocolado"]:
        confirmar.append("a Resolução não diz que o ato já protocolizado fica na tabela do ano "
                         "dele, e é assim que o sistema cobra")
    return {"impede": impede, "confirmar": confirmar}


def _marcar_a_corrente(bd) -> int | None:
    """Acerta a marca `vigente` com o dia de hoje. ESCREVE."""
    corrente = EMOL.vigencia_em_vigor(bd)
    if corrente is not None:
        bd.escrever("UPDATE cx_vigencias SET vigente = CASE WHEN codigo = %s "
                    "THEN 1 ELSE 0 END", (corrente,))
    return corrente


def situacao(con) -> dict:
    """O que a tela diz: a tabela à espera e a última carregada. Só LÊ."""
    bd = banco(con)
    ultima = _ultima_carregada(bd)
    if ultima:
        ultima = {**ultima, "inicio_br": _dia(ultima["inicio"]),
                  "em_vigor": EMOL.vigencia_em_vigor(bd) == int(ultima["codigo"])}
    nova = _a_carregar(bd)
    if nova:
        anterior = EMOL.vigencia_em_vigor(bd, _vespera(nova["inicio"]))
        valores, faixas = _linhas_da_nova(bd, nova, anterior) if anterior else ([], [])
        percentual = (Decimal(nova["indice"]) - 1) * 100
        nova = {**{k: nova[k] for k in ("codigo", "norma", "descricao", "inicio", "sha256",
                                        "arquivo", "recebida_por")},
                "inicio_br": _dia(nova["inicio"]), "teto_br": reais(nova["teto"]),
                "indice_br": f"{percentual.normalize():f}".replace(".", ",") + "%",
                "itens": sum(1 for r in valores if r["novo"][5]), "faixas": len(faixas),
                "amostra": _amostra(valores), **conferir_com(nova, anterior, valores, faixas)}
    return {"nova": nova, "ultima": ultima}


def conferir_com(nova: dict, anterior: int | None, valores: list, faixas: list) -> dict:
    if anterior is None:
        return {"impede": ["não há tabela anterior carregada para conferir"], "confirmar": []}
    return conferir(nova, valores, faixas)


def _amostra(valores: list[dict], quantos: int = 6) -> list[dict]:
    """Alguns itens, de ponta a ponta da tabela, para o ADMIN bater com o PDF."""
    com = [r for r in valores if r["novo"][5] and centavos(r["total"])]
    passo = max(1, len(com) // quantos)
    return [{"codigo_tj": r["codigo_tj"], "antes": r["total"], "depois": reais(r["novo"][5])}
            for r in com[::passo][:quantos]]


# ----------------------------------------------------------------- carregar

def carregar(con, *, agora: str, por: str = "", aceitar: bool = False,
             sha256: str | None = None) -> dict:
    """Acrescenta a tabela que espera e grava o período das duas. ESCREVE.

    Quem chama abre a transação: recusada no meio, nada fica. Chamada de novo,
    não duplica nem regrava preço — só acerta a marca da tabela corrente.
    `sha256` é o do arquivo que o ADMIN viu conferido: trocado no meio, recusa.
    """
    bd = banco(con)
    bd.travar("cx_vigencias:exercicio")
    nova = _a_carregar(bd)
    if nova is None:
        ultima = _ultima_carregada(bd)
        if ultima is None:
            raise ExercicioError("Envie primeiro o PDF da Resolução. Nada foi gravado.")
        return {"vigencia": int(ultima["codigo"]), "ja_carregada": True,
                "vigente": _marcar_a_corrente(bd),
                "frase": f"A {ultima['descricao']} já estava carregada. Nenhum preço foi alterado."}
    if sha256 is not None and sha256 != nova["sha256"]:
        raise ExercicioError("O PDF à espera mudou depois que esta tela foi aberta. Confira de "
                             "novo antes de carregar. Nada foi gravado.")
    codigo, inicio = int(nova["codigo"]), nova["inicio"]
    vespera = _vespera(inicio)
    velha = EMOL.vigencia_em_vigor(bd, vespera)
    valores, faixas = _linhas_da_nova(bd, nova, velha) if velha else ([], [])
    fora = conferir_com(nova, velha, valores, faixas)
    pontos = fora["impede"] or ([] if aceitar else fora["confirmar"])
    if pontos:
        raise ExercicioError(
            f"A {nova['descricao']} NÃO foi carregada: {len(pontos)} ponto(s) não fecham com a "
            f"tabela anterior — {'; '.join(pontos[:3])}. Nada foi gravado.")
    # Só preenche o que está vazio: período já gravado pela casa não se troca.
    bd.escrever("UPDATE cx_vigencias SET inicio = COALESCE(inicio, %s), "
                "fim = COALESCE(fim, %s) WHERE codigo = %s",
                (f"{vespera[:4]}-01-01", vespera, velha))
    bd.escrever(
        """INSERT INTO cx_vigencias
               (codigo, descricao, vigente, servicos, faixas, importado_em, inicio, fim)
           VALUES (%s,%s,0,%s,%s,%s,%s,NULL)""",
        (codigo, nova["descricao"], len(valores), len(faixas), agora, inicio))
    for r in valores:
        emol, ferc, fadep, femp, ferrfis, total = map(reais, r["novo"])
        bd.escrever(
            """INSERT INTO cx_servico_valores
                   (servico, vigencia, emolumentos, ferc, femp, fadep, ferrfis, total, id_tj)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (r["servico"], codigo, emol, ferc, femp, fadep, ferrfis, total, r["id_tj"]))
    for r in faixas:
        emol, ferc, fadep, femp, ferrfis, total = map(reais, r["novo"])
        de, ate = r["limites"]
        bd.escrever(
            """INSERT INTO cx_faixas
                   (tabela, vigencia, de, ate, codigo_tj, emolumentos, ferc, femp,
                    fadep, ferrfis, total, id_tj)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (r["tabela"], codigo, reais(de), reais(SEM_LIMITE if ate is None else ate),
             r["codigo_tj"], emol, ferc, femp, fadep, ferrfis, total, r["id_tj"]))
    bd.escrever("UPDATE cx_tabelas_recebidas SET carregada_em = %s, carregada_por = %s, "
                "aceitos = %s WHERE codigo = %s",
                (agora, por, json.dumps(fora["confirmar"], ensure_ascii=False), codigo))
    corrente = _marcar_a_corrente(bd)
    itens = sum(1 for r in valores if r["novo"][5])
    quando = ("já vale para os protocolos deste ano" if corrente == codigo
              else f"passa a valer em {_dia(inicio)}")
    conferidos = ("todos conferidos com a tabela anterior vezes o índice" if not fora["confirmar"]
                  else f"com {len(fora['confirmar'])} ponto(s) fora do índice aceito(s) por você")
    return {"vigencia": codigo, "ja_carregada": False, "anterior": velha,
            "vigente": corrente, "itens": itens, "faixas": len(faixas),
            "aceitos": fora["confirmar"], "arquivo_sha256": nova["sha256"],
            "frase": (f"{nova['descricao']} carregada: {itens} itens com preço e {len(faixas)} "
                      f"faixas, {conferidos}. Ela {quando}; os protocolos do ano anterior "
                      f"continuam na tabela deles.")}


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
    if hoje < PRIMEIRA_VIRADA:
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
