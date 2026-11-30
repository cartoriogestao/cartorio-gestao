"""O P do acervo: o protesto do E-Ofício que a Central só tem como apontado.

POR QUE EXISTE (PR006, 30/11/2026, «pode preparar» do oficial): o arquivo
diário (`protesto_cenprot_xml.pendentes`) deixa de fora o ato de origem
EOFICIO, porque o E-Ofício já o teria mandado. A listagem da Consulta de
Títulos do portal mostrou protestos do acervo que estão lá só com o
APONTAMENTO: o P deles não chegou. Este módulo manda esses, e só esses.

O QUE ELE NÃO FAZ:
  - não abre o acervo: quem entra é o que o oficial conferiu na Central, linha
    a linha, com o protocolo e a chave que a Central mostra;
  - não manda o que a Central NÃO TEM (o ausente): sem o apontamento de lá não
    há com o que conferir a chave, e P com chave que não é a da Central cria um
    segundo título;
  - não troca chave, não emite e não assina: o instrumento, o apresentante, o
    livro e a folha são os mesmos que o arquivo diário exige;
  - não envia: a subida é do oficial, no portal, com o comprovante de sempre.

É TUDO OU NADA: se uma linha não passa, nenhum arquivo é gerado.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date
from typing import Any

import protesto_cenprot_xml as PX
from bd_nativo import banco

#: O nome da trava na auditoria das afirmações expressas.
REGRA = "XML_CENPROT_P_DO_ACERVO"
#: Lote pequeno: a CENPROT recusa o arquivo inteiro por um título.
LIMITE = 20
#: A conferência velha não vale: a Central pode ter recebido o P depois dela.
DIAS_DA_CONFERENCIA = 7


class PDoAcervoError(PX.CenprotXmlError):
    """Recusa do P do acervo, com a frase pronta para a tela."""


def ler_linhas(texto: Any) -> list[dict]:
    """As linhas «protocolo;chave» coladas da conferência. Só calcula."""
    linhas: list[dict] = []
    for n, bruta in enumerate(str(texto or "").splitlines(), start=1):
        if not bruta.strip():
            continue
        partes = [x.strip() for x in re.split(r"[;\t,]", bruta.strip())]
        protocolo, chave = (PX._so_digitos(partes[0]),
                            PX._so_digitos(partes[1])) if len(partes) == 2 else ("", "")
        if not protocolo or len(chave) != 23:
            raise PDoAcervoError(
                f"A linha {n} não está na forma «protocolo;chave», com a chave "
                f"de 23 números que a Central mostra.")
        linhas.append({"protocolo": protocolo, "chave": chave})
    if not linhas:
        raise PDoAcervoError(
            "Cole ao menos uma linha, na forma «protocolo;chave».")
    if len({(x["protocolo"], x["chave"]) for x in linhas}) != len(linhas):
        raise PDoAcervoError("Há linha repetida na lista.")
    if len(linhas) > LIMITE:
        raise PDoAcervoError(
            f"São {len(linhas)} linhas, e o arquivo leva até {LIMITE}. Divida a "
            f"lista.")
    return linhas


def conferir_a_data(conferido_em: Any, hoje: str) -> str:
    """A data da conferência na Central, recente e não futura. Só calcula."""
    try:
        dia = date.fromisoformat(str(conferido_em or "").strip())
    except ValueError:
        raise PDoAcervoError(
            "Informe o dia em que o título foi conferido na Central.") from None
    passaram = (date.fromisoformat(hoje[:10]) - dia).days
    if passaram < 0:
        raise PDoAcervoError("A data da conferência na Central é futura.")
    if passaram > DIAS_DA_CONFERENCIA:
        raise PDoAcervoError(
            f"A conferência na Central é de {passaram} dias atrás, e vale por "
            f"{DIAS_DA_CONFERENCIA}: o P pode ter chegado lá depois. Confira de "
            f"novo.")
    return dia.isoformat()


def _por_que_nao(bd, linha: dict, atos: list[dict]) -> str | None:
    """O que impede o título, além do que o arquivo diário já exige. Só LÊ."""
    import protesto as PT
    if not atos:
        return ("nenhum protesto vivo do E-Ofício com este protocolo e esta "
                "chave: confira os dois na ficha e na Central")
    for a in atos:
        if a["cenprot_xml_id"] is not None:
            return (f"o ato {a['id']} já foi no arquivo {a['nome_arquivo']}: se a "
                    f"Central o recusou, marque a recusa na tela do XML")
        if a["situacao"] != "PROTESTADO":
            return f"o título está {a['situacao']}, e não PROTESTADO"
        outros = bd.ler(
            """SELECT id, tipo FROM pt_atos
                WHERE titulo_id = %s AND cancelado = 0 AND id <> %s
                  AND tipo IN ('PROTESTO','PAGAMENTO','DESISTENCIA','CANCELAMENTO')
                ORDER BY id""", (a["titulo_id"], a["id"]))
        if outros:
            return (f"o título tem outro ato vivo ({outros[0]['tipo'].lower()}, ato "
                    f"{outros[0]['id']}): o que a Central deve mostrar é decisão "
                    f"do oficial")
        if (PT.sustacao_em_vigor(bd, a["titulo_id"])
                or PT.efeito_suspensivo_em_vigor(bd, a["titulo_id"])):
            return "há ordem judicial em vigor sobre este título"
    # O MESMO PROTOCOLO E A MESMA CHAVE são um título só na Central, com mais de
    # um devedor: vão juntos ou não vão.
    nossos = [a["titulo_id"] for a in atos]
    irmao = bd.um(
        """SELECT id, situacao FROM pt_titulos
            WHERE trim(coalesce(chave_cenprot,'')) = %s AND NOT (id = ANY(%s))
            ORDER BY id LIMIT 1""", (linha["chave"], nossos))
    if irmao:
        return (f"o título {irmao['id']} ({irmao['situacao']}) tem a mesma chave e "
                f"não pode ir junto")
    return None


def conferir(con, linhas: list[dict], *,
             acervo: sqlite3.Connection | None = None) -> dict:
    """O que iria no arquivo e o que falta a cada linha. Só LÊ.

    Devolve `entram` e `fora`, como `protesto_cenprot_xml.pendentes`."""
    bd = banco(con)
    prontos: list[dict] = []
    fora: list[dict] = []
    for linha in linhas:
        atos = bd.ler(
            """SELECT a.id, a.tipo, a.data_ato, a.cenprot_xml_id, x.nome_arquivo,
                      t.id AS titulo_id, t.protocolo, t.situacao, t.chave_cenprot
                 FROM pt_atos a
                 JOIN pt_titulos t ON t.id = a.titulo_id
                 LEFT JOIN pt_cenprot_xml x ON x.id = a.cenprot_xml_id
                WHERE t.protocolo = %s AND trim(coalesce(t.chave_cenprot,'')) = %s
                  AND a.tipo = 'PROTESTO' AND a.cancelado = 0
                  AND a.origem = 'EOFICIO'
                ORDER BY a.data_ato, a.id""",
            (linha["protocolo"], linha["chave"]))
        motivo = _por_que_nao(bd, linha, atos)
        if motivo:
            fora.append({"protocolo": linha["protocolo"], "chave": linha["chave"],
                         "titulo_id": atos[0]["titulo_id"] if atos else None,
                         "ato_id": atos[0]["id"] if atos else None,
                         "motivo": motivo})
        else:
            prontos.extend(atos)
    lista = PX.montar_lista(bd, prontos, acervo=acervo)
    return {"entram": lista["entram"], "fora": fora + lista["fora"]}


def gerar(con, linhas: list[dict], *, conferido_em: Any, uf: str, comarca: str,
          cartorio: str, dia: str, agora: str, usuario: str | None = None,
          acervo: sqlite3.Connection | None = None) -> dict:
    """Gera o arquivo P com as linhas conferidas, e marca os atos. ESCREVE.

    TUDO OU NADA: uma linha fora e nada é gerado."""
    bd = banco(con)
    conferir_a_data(conferido_em, dia)
    # A MESMA TRAVA do arquivo diário, e antes da lista: duas gerações ao mesmo
    # tempo não levam o mesmo ato nem repetem o sequencial.
    bd.travar("pt_cenprot_xml.sequencial")
    lista = conferir(bd, linhas, acervo=acervo)
    if lista["fora"]:
        raise PDoAcervoError(
            "Nenhum arquivo foi gerado. " + "; ".join(
                f"{x['protocolo']}: {x['motivo']}" for x in lista["fora"][:5])
            + (f"; e mais {len(lista['fora']) - 5}"
               if len(lista["fora"]) > 5 else "") + ".")
    feito = PX.guardar_arquivo(bd, "P", lista, uf=uf, comarca=comarca,
                               cartorio=cartorio, dia=dia, agora=agora,
                               usuario=usuario)
    return dict(feito, atos=[n for i in lista["entram"]
                             for n in (i.get("atos_ids") or [i["ato_id"]])])
