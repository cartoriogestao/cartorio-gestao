"""O registro do que saiu para cada Central — o que faltava à casa inteira.

Medido em 02/10/2026: nada no sistema dizia o que já tinha ido ao SIRC, à
CENSEC, ao IBGE ou à DOI. Este módulo grava o envio (feito pelo sistema ou pelo
portal da Central) com o protocolo, e é esse registro que faz o achado da
conferência sumir. **Sem protocolo não há registro**: «mandei» sem número não
prova nada numa correição.

CADA CENTRAL TEM A SUA CHAVE, e o formato é conferido aqui, porque a regra que
cobra procura exatamente essa chave — um envio gravado com a chave torta não
apagaria cobrança nenhuma, e ninguém saberia por quê.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime

from bd_nativo import banco
from gestor_schema import init_gestor_schema


class EnvioError(ValueError):
    """Erro de regra, com mensagem pronta para o balcão."""


_REF_ASSENTO = re.compile(r"^rc_(assentos|atos):\d+(:\d{4}-\d{2}-\d{2})?$")
_MES = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

#: central -> (campo que identifica, formato, exemplo)
CENTRAIS = {
    "SIRC": ("referencia", _REF_ASSENTO, "rc_assentos:8266:2026-09-15"),
    "SIRC_CANCELAMENTO": ("referencia", re.compile(r"^rc_assentos:\d+$"),
                          "rc_assentos:1231"),
    # T069 (11/12/2026): a declaração de mês sem movimento do art. 225, § 3º —
    # uma por mês sem registro nenhum (`sirc_remessa.registros_do_mes`).
    "SIRC_SEM_MOVIMENTO": ("competencia", _MES, "2026-11"),
    "FUNAI": ("referencia", re.compile(r"^rc_assentos:\d+$"), "rc_assentos:8273"),
    "OBITO_TRE": ("competencia", _MES, "2026-09"),
    "OBITO_ME": ("competencia", _MES, "2026-09"),
    "OBITO_RFB": ("competencia", _MES, "2026-09"),
    "OBITO_IIMA": ("competencia", _MES, "2026-09"),
    "JUNTA_MILITAR": ("competencia", _MES, "2026-09"),
    "IBGE": ("competencia", re.compile(r"^\d{4}-T[1-4]$"), "2026-T3"),
    "CENSEC": ("competencia", re.compile(r"^\d{4}-(0[1-9]|1[0-2])-Q[12]$"),
               "2026-09-Q2"),
    "DOI": ("competencia", _MES, "2026-08"),
    # a DAV comunicada ao RCDUV da CENSEC (art. 880 do Código de Normas), por ato
    "RCDUV": ("referencia", re.compile(r"^nt_atos:\d+$"), "nt_atos:812"),
    # RC017 (06/12/2026): a CRC também se registra aqui, para a DISPENSA com
    # motivo — a carga segue registrada na tela da CRC (`rc_crc_lotes`).
    "CRC": ("referencia", re.compile(r"^rc_assentos:\d+$"), "rc_assentos:8266"),
}
CANAIS = ("API", "PORTAL", "EMAIL", "OFICIO", "MANUAL")

#: A DISPENSA NÃO É ENVIO (RC017): grava-se em `ge_envios` com esta situação e
#: este canal, sem protocolo e com o MOTIVO escrito em `mensagem`. As regras do
#: gestor leem tudo o que não é REJEITADO, e por isso a dispensa fecha a
#: cobrança como o envio fecha — mas a tela e a correição as distinguem.
DISPENSADO = "DISPENSADO"
CANAL_DA_DISPENSA = "DISPENSA"
MINIMO_DO_MOTIVO = 10

#: «JÁ ESTAVA NO SIRC» (T057, 12/2026). O SIRC recusa a inclusão com «Já existe
#: registro civil com a mesma matrícula» quando o registro chegou lá por outro
#: canal (a CRC repassa o que recebe; ou alguém o subiu no SIRC-Web). Não é envio
#: desta casa, e por isso tem situação própria — a tela e a correição as
#: distinguem —, mas a comunicação está feita: as regras leem tudo o que não é
#: REJEITADO, e a cobrança fecha. Só a central SIRC tem esta situação.
ENVIADO = "ENVIADO"
JA_NO_SIRC = "JA_NO_SIRC"
SITUACOES_DO_REGISTRO = (ENVIADO, JA_NO_SIRC)


def registrar(con: sqlite3.Connection, central: str, *, protocolo: str,
              registrado_por: str, competencia: str = "",
              referencias: tuple[str, ...] | list[str] = (),
              canal: str = "PORTAL", enviado_em: str = "",
              recibo_caminho: str = "", mensagem: str = "",
              origem: str = "BALCAO", situacao: str = ENVIADO) -> list[int]:
    """Grava o envio. Uma linha por referência, para o achado sumir item a item.

    `situacao` é `ENVIADO`, ou `JA_NO_SIRC` quando o SIRC disse que o registro já
    estava lá (ver `JA_NO_SIRC`)."""
    central = (central or "").strip().upper()
    if central not in CENTRAIS:
        raise EnvioError(f"Central desconhecida: {central!r}.")
    if situacao not in SITUACOES_DO_REGISTRO:
        raise EnvioError(f"Situação desconhecida: {situacao!r}.")
    if situacao == JA_NO_SIRC and central != "SIRC":
        raise EnvioError("«Já estava no SIRC» só vale para a central SIRC.")
    if not (protocolo or "").strip():
        raise EnvioError("Sem protocolo não há registro de envio.")
    if canal not in CANAIS:
        raise EnvioError(f"Canal desconhecido: {canal!r}.")
    if not (registrado_por or "").strip():
        raise EnvioError("Diga quem registra o envio.")
    campo, formato, exemplo = CENTRAIS[central]
    if campo == "referencia":
        refs = [r.strip() for r in referencias if r and r.strip()]
        if not refs:
            raise EnvioError(f"{central} se registra por ato: diga as referências "
                             f"(ex.: {exemplo}).")
        valores = [("", r) for r in refs]
    else:
        valores = [(competencia.strip(), "")]
    for comp, ref in valores:
        alvo = ref or comp
        if not formato.match(alvo):
            raise EnvioError(f"{central}: «{alvo}» fora do formato (ex.: {exemplo}).")
    init_gestor_schema(con)
    agora = datetime.now().isoformat(timespec="seconds")
    ids = []
    bd = banco(con)
    for comp, ref in valores:
        ids.append(bd.escrever(
            """INSERT INTO ge_envios (central, competencia, referencia, canal,
                   situacao, protocolo, recibo_caminho, quantos, mensagem,
                   enviado_em, registrado_em, registrado_por, origem)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (central, comp or None, ref or None, canal, situacao,
             protocolo.strip(), recibo_caminho or None, len(valores),
             mensagem or None, enviado_em or agora, agora,
             registrado_por.strip(), origem))[0]["id"])
    con.commit()
    return ids


# ------------------------------------------------- a tela de registrar envios
#
# QUEM REGISTRA NÃO DIGITA A CHAVE. «rc_assentos:8266:2026-09-15» é o que a
# regra procura, e ninguém no balcão escreve isso sem errar; a tela mostra o
# que a conferência cobra e a pessoa marca o que mandou. A chave sai do próprio
# achado — a mesma que a regra vai procurar amanhã.

#: o começo da chave do achado -> a Central em que se registra
CENTRAL_DA_CHAVE = {
    "SIRC": "SIRC", "SIRC_CANC": "SIRC_CANCELAMENTO", "FUNAI": "FUNAI",
    "SIRC_SEM_MOVIMENTO": "SIRC_SEM_MOVIMENTO",
    "OBITO_TRE": "OBITO_TRE", "OBITO_ME": "OBITO_ME", "OBITO_RFB": "OBITO_RFB",
    "OBITO_IIMA": "OBITO_IIMA", "JUNTA_MILITAR": "JUNTA_MILITAR",
    "IBGE": "IBGE", "CENSEC": "CENSEC", "DOI": "DOI", "RCDUV": "RCDUV", "CRC": "CRC",
}

NOME_DA_CENTRAL = {
    "SIRC": "SIRC (INSS)", "SIRC_CANCELAMENTO": "SIRC — cancelamento de termo",
    "SIRC_SEM_MOVIMENTO": "SIRC — declaração de mês sem movimento",
    "FUNAI": "FUNAI", "OBITO_TRE": "Óbitos — Justiça Eleitoral",
    "OBITO_ME": "Óbitos — Ministério da Economia", "OBITO_RFB": "Óbitos — Receita Federal",
    "OBITO_IIMA": "Óbitos — Instituto de Identificação do MA",
    "JUNTA_MILITAR": "Óbitos — Junta de Serviço Militar", "IBGE": "IBGE (mapa trimestral)",
    "CENSEC": "CENSEC (quinzena)", "DOI": "DOI (Receita Federal)",
    "RCDUV": "CENSEC — RCDUV (Diretiva Antecipada de Vontade)",
    "CRC": "CRC Nacional (carga do assento)",
}


def central_da_chave(chave: str) -> tuple[str, str] | None:
    """(central, referência ou competência) de um achado; None se não é envio."""
    prefixo, _, alvo = (chave or "").partition(":")
    central = CENTRAL_DA_CHAVE.get(prefixo)
    return (central, alvo) if central and alvo else None


def _tem_tabela(con, nome: str) -> bool:
    return banco(con).tem_tabela(nome)


def pendentes(con: sqlite3.Connection) -> list[dict]:
    """O que a conferência cobra e se resolve registrando o envio. Só LÊ.

    `ja_registrado` marca o que alguém registrou depois da última rodada: o
    achado só fecha quando a conferência roda de novo, e sem a marca a pessoa
    registraria duas vezes achando que não pegou.
    """
    if not _tem_tabela(con, "ge_achados"):
        return []
    feitos: set[tuple[str, str]] = set()
    if _tem_tabela(con, "ge_envios"):
        for e in banco(con).ler(
                "SELECT central, competencia, referencia FROM ge_envios "
                "WHERE COALESCE(situacao,'') <> 'REJEITADO' ORDER BY id"):
            feitos.add((e["central"], e["referencia"] or e["competencia"] or ""))
    saida = []
    for r in banco(con).ler(
            """SELECT chave, titulo, detalhe, prazo, gravidade, setor FROM ge_achados
                WHERE resolvido_em IS NULL ORDER BY prazo NULLS FIRST, chave"""):
        par = central_da_chave(r["chave"])
        if par is None:
            continue
        central, alvo = par
        saida.append({"chave": r["chave"], "central": central, "alvo": alvo,
                      "titulo": r["titulo"], "detalhe": r["detalhe"], "prazo": r["prazo"],
                      "gravidade": r["gravidade"], "setor": r["setor"],
                      "ja_registrado": (central, alvo) in feitos})
    return saida


def recentes(con: sqlite3.Connection, limite: int = 40) -> list[dict]:
    if not _tem_tabela(con, "ge_envios"):
        return []
    cols = ("central", "competencia", "referencia", "canal", "situacao", "protocolo",
            "mensagem", "enviado_em", "registrado_em", "registrado_por")
    return banco(con).ler(
        f"SELECT {', '.join(cols)} FROM ge_envios ORDER BY id DESC LIMIT %s", (limite,))


def registrar_pelas_chaves(con: sqlite3.Connection, chaves, *, protocolo: str,
                           registrado_por: str, canal: str = "PORTAL",
                           mensagem: str = "", enviado_em: str = "") -> int:
    """Registra o envio dos achados marcados. Devolve quantas linhas gravou.

    TUDO SE CONFERE ANTES DE GRAVAR A PRIMEIRA: `registrar` confirma a cada
    chamada, e uma marcação com uma chave torta no meio gravaria metade —
    a pessoa não saberia qual metade.
    """
    if not chaves:
        raise EnvioError("Marque o que foi enviado.")
    por_central: dict[str, list[str]] = {}
    for chave in chaves:
        par = central_da_chave(chave)
        if par is None:
            raise EnvioError(f"«{chave}» não é envio a uma Central.")
        por_central.setdefault(par[0], []).append(par[1])
    if not (protocolo or "").strip():
        raise EnvioError("Sem protocolo não há registro de envio.")
    enviado_em = _data_do_envio(enviado_em)
    for central, alvos in por_central.items():
        formato, exemplo = CENTRAIS[central][1], CENTRAIS[central][2]
        for alvo in alvos:
            if not formato.match(alvo):
                raise EnvioError(f"{central}: «{alvo}» fora do formato (ex.: {exemplo}).")
    gravadas = 0
    for central, alvos in por_central.items():
        if CENTRAIS[central][0] == "referencia":
            gravadas += len(registrar(con, central, protocolo=protocolo,
                                      registrado_por=registrado_por, referencias=alvos,
                                      canal=canal, mensagem=mensagem,
                                      enviado_em=enviado_em))
        else:
            for comp in alvos:
                gravadas += len(registrar(con, central, protocolo=protocolo,
                                          registrado_por=registrado_por, competencia=comp,
                                          canal=canal, mensagem=mensagem,
                                          enviado_em=enviado_em))
    return gravadas


def _data_do_envio(enviado_em: str) -> str:
    """A data em que saiu, dita por quem registra: AAAA-MM-DD, não futura.
    Vazia, vale o momento do registro (o que a tela fazia até o RC017)."""
    bruto = (enviado_em or "").strip()[:10]
    if not bruto:
        return ""
    try:
        dia = datetime.strptime(bruto, "%Y-%m-%d").date()
    except ValueError as erro:
        raise EnvioError("A data do envio vai no formato AAAA-MM-DD.") from erro
    if dia > datetime.now().date():
        raise EnvioError("A data do envio não pode ser futura.")
    return dia.isoformat()


def _alvos_conferidos(chaves) -> dict[str, list[str]]:
    if not chaves:
        raise EnvioError("Marque o que foi enviado ou o que se dispensa.")
    por_central: dict[str, list[str]] = {}
    for chave in chaves:
        par = central_da_chave(chave)
        if par is None:
            raise EnvioError(f"«{chave}» não é envio a uma Central.")
        formato, exemplo = CENTRAIS[par[0]][1], CENTRAIS[par[0]][2]
        if not formato.match(par[1]):
            raise EnvioError(f"{par[0]}: «{par[1]}» fora do formato (ex.: {exemplo}).")
        por_central.setdefault(par[0], []).append(par[1])
    return por_central


def dispensar_pelas_chaves(con: sqlite3.Connection, chaves, *, motivo: str,
                           registrado_por: str) -> int:
    """Dispensa a cobrança dos achados marcados, com o MOTIVO escrito. GRAVA.

    É a saída para o que não é devido — o termo cancelado que nunca subiu, o ato
    que não vai ao SIRC por decisão do titular. Sem motivo não há dispensa: a
    correição pergunta por quê, e a resposta tem de estar aqui (RC017).
    """
    motivo = " ".join(str(motivo or "").split())
    if len(motivo) < MINIMO_DO_MOTIVO:
        raise EnvioError("Para dispensar, escreva o motivo (ao menos uma frase): "
                         "por que esta comunicação não é devida.")
    if not (registrado_por or "").strip():
        raise EnvioError("Diga quem dispensa.")
    por_central = _alvos_conferidos(chaves)
    init_gestor_schema(con)
    agora = datetime.now().isoformat(timespec="seconds")
    bd = banco(con)
    gravadas = 0
    for central, alvos in por_central.items():
        campo = CENTRAIS[central][0]
        for alvo in alvos:
            bd.escrever(
                """INSERT INTO ge_envios (central, competencia, referencia, canal,
                       situacao, protocolo, quantos, mensagem, enviado_em,
                       registrado_em, registrado_por, origem)
                   VALUES (%s,%s,%s,%s,%s,NULL,1,%s,%s,%s,%s,'BALCAO')""",
                (central, alvo if campo == "competencia" else None,
                 alvo if campo == "referencia" else None, CANAL_DA_DISPENSA,
                 DISPENSADO, motivo, agora, agora, registrado_por.strip()))
            gravadas += 1
    con.commit()
    return gravadas


# ------------------------- a dispensa em lote do CPF que já foi na inclusão
#
# RC017-B (11/12/2026). A carga do acervo subiu o registro INTEIRO, com o CPF
# que a ficha já tinha; a averbação do CPF lavrada antes disso não tem o que
# alterar no SIRC. A régua é do gestor (`gestor_conferencia.
# alteracoes_de_cpf_ja_na_inclusao`): todos os atos pendentes são de CPF e de
# data até a inclusão pela carga. A tela só PROPÕE a lista; quem dispensa é o
# ADMIN, com o motivo escrito, e a lista se confere de novo no clique.


def cpf_ja_na_inclusao(con: sqlite3.Connection, itens: list[dict] | None = None) -> list[str]:
    """As chaves abertas, ainda sem registro, que a dispensa em lote marcaria. Só lê."""
    import gestor_conferencia as GC
    propostas = set(GC.alteracoes_de_cpf_ja_na_inclusao(con))
    if not propostas:
        return []
    itens = pendentes(con) if itens is None else itens
    return [i["chave"] for i in itens
            if i["chave"] in propostas and not i["ja_registrado"]]


def dispensar_cpf_ja_na_inclusao(con: sqlite3.Connection, *, motivo: str,
                                 registrado_por: str,
                                 esperadas: int | None = None) -> list[str]:
    """Dispensa, com o motivo, a lista que a tela mostrou. GRAVA.

    `esperadas` é quantas a tela mostrou: se a lista mudou entre abrir a tela e
    clicar (outra rodada, outro registro), nada se grava e a tela pede para
    conferir de novo."""
    chaves = cpf_ja_na_inclusao(con)
    if not chaves:
        raise EnvioError("Não há alteração de CPF já levada na inclusão para dispensar.")
    if esperadas is not None and int(esperadas) != len(chaves):
        raise EnvioError(f"A lista mudou desde que a tela abriu ({int(esperadas)} → "
                         f"{len(chaves)}). Confira de novo antes de dispensar.")
    dispensar_pelas_chaves(con, chaves, motivo=motivo, registrado_por=registrado_por)
    return chaves
