"""O ARQUIVO DA CARGA GUARDADO — o `.mrc` de cada lote, cifrado no banco (T075).

POR QUÊ (decisões D1 e D2 do titular, 14/12/2026)
    O SIRC não tem consulta: o que esta casa sabe do que está lá é o ARQUIVO que
    subiu (`sirc_alteracao_acervo`, cabeçalho). Até aqui só o MD5 dele ficava, no
    protocolo do lote em Envios às Centrais, e a tela da alteração do acervo pedia
    o `.mrc` ao ADMIN a cada envio. Agora o arquivo fica guardado:
      · D1 — quando o lote é registrado na tela da carga
        (`rcpn_sirc_carga_registrar` e `rcpn_sirc_carga_registrar_pelo_relatorio`).
        É o MESMO arquivo que a tela baixou: o `.mrc` sai igual sempre que o
        conteúdo é igual (`sirc_remessa.arquivo_mrc`);
      · D2 — importado UMA vez pelo ADMIN, o que subiu antes desta versão
        (`sirc_alteracao_acervo.conferir_arquivo_da_carga`, que abre o arquivo com
        o CNS da casa e confere os registros do lote antes de guardar).
    Nos dois casos o MD5 do arquivo tem de começar pelo hash anotado no protocolo
    do lote, conferido de novo AQUI, antes de gravar. Uma linha por arquivo; o
    MD5 é a chave.

A CIFRA É A DA CASA, E NÃO UMA NOVA
    O `.mrc` já vem cifrado, mas com a chave que sai do CNS (que é público). Aqui
    ele se guarda cifrado de novo, do jeito da senha de consulta do ONR
    (`onr_acompanhamento._cifrar`) e dos códigos do portal
    (`acompanhamento_cliente`): AES-256-GCM, com uma chave própria guardada no
    cofre da pasta de dados (`cofre_cred`, arquivo `sirc_carga.cred`, que a
    reserva copia com os outros `*.cred`), e o MD5 do arquivo como dado
    associado — a cifra copiada para outra linha não abre. Nada vai a disco além
    da chave (uma vez só), e nem o arquivo nem o XML aberto vão para log.

A MATRÍCULA REFEITA DEPOIS DO ENVIO (T075-B, decisão do titular de 14/12/2026)
    O arquivo importado que tem um assento do lote pela matrícula de ANTES (o
    termo corrigido no livro, e a matrícula refeita depois que o lote subiu) é
    aceito e marcado: a coluna `matricula_mudada` guarda, em JSON, a lista
    `{assento, auditoria, em}` desses assentos (a prova é a auditoria da
    correção). Coluna nova, criada como a tabela (`init_schema`); nas linhas de
    antes, vazia.

PERDER A CHAVE NÃO TRAVA NADA
    Sem o `cofre.key` ou o `sirc_carga.cred` (máquina nova, restauração sem a
    pasta de dados), o arquivo guardado não abre: `ler` devolve None, e a tela da
    alteração volta a pedir o upload, como antes. Basta importar de novo.

O QUE NÃO FAZ
    Não fala com o SIRC, não escreve o `.mrc` em disco, não guarda o XML aberto.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime
from typing import Any

import cofre_cred as COFRE
import sirc_remessa as SIRC
from bd_nativo import banco

TABELA = "sirc_carga_arquivos"

SCHEMA = """
CREATE TABLE IF NOT EXISTS sirc_carga_arquivos (
    md5 TEXT PRIMARY KEY,
    carga TEXT NOT NULL,
    hash_anotado TEXT NOT NULL,
    especie TEXT,
    quantos INTEGER,
    tamanho INTEGER NOT NULL,
    cifra TEXT NOT NULL,
    origem TEXT NOT NULL,
    registrado_por TEXT NOT NULL,
    registrado_em TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_sirc_carga_arquivos_carga
    ON sirc_carga_arquivos(carga);
"""

#: Os assentos aceitos pela matrícula de antes (T075-B): JSON, lista de
#: `{assento, auditoria, em}`. Vazia (NULL) quando não há nenhum.
MATRICULA_MUDADA = "matricula_mudada"

#: De onde o arquivo veio: o registro do lote na tela da carga (D1) ou a
#: importação do ADMIN (D2).
REGISTRO = "REGISTRO DO LOTE"
IMPORTACAO = "IMPORTACAO"

#: O cofre da chave — arquivo próprio (`cofre_cred.SIRC_CARGA`), e não o de
#: outro serviço: um não regrava o segredo do outro.
ARQUIVO_DO_COFRE = COFRE.SIRC_CARGA
CHAVE_DA_CIFRA = "chave_dos_arquivos"
VERSAO_DA_CIFRA = "v1"

#: O `.mrc` de um lote cabe no limite do arquivo (1 MiB de XML); comprimido e
#: cifrado, nunca passa disto (`sirc_alteracao_acervo.MAXIMO_DO_MRC`).
MAXIMO_DO_MRC = SIRC.MAXIMO_DE_BYTES + 4096


class ArquivoDaCargaError(ValueError):
    """Recusa, com a frase pronta para a tela. Nada foi gravado."""


def _texto(v: Any) -> str:
    return SIRC._texto(v)


def init_schema(con) -> None:
    bd = banco(con)
    bd.escrever(SCHEMA)
    # A coluna do T075-B, na tabela que o #809 já criou. Só quando falta: o
    # ALTER trava a tabela até o fim da transação, mesmo sem mudar nada.
    if not bd.tem_coluna(TABELA, MATRICULA_MUDADA):
        bd.escrever(f"ALTER TABLE {TABELA} ADD COLUMN IF NOT EXISTS "
                    f"{MATRICULA_MUDADA} TEXT")


def _matricula_mudada(texto: Any) -> list[dict]:
    try:
        lista = json.loads(_texto(texto) or "[]")
    except ValueError:
        return []
    return [x for x in lista if isinstance(x, dict)] if isinstance(lista, list) else []


# ------------------------------------------------ a cifra


def _chave_da_cifra(con, *, criar: bool) -> bytes | None:
    """A chave AES dos arquivos, do `sirc_carga.cred`. Nasce na primeira vez."""
    pasta = COFRE.pasta_do_banco(con)
    guardada = COFRE.ler(pasta, ARQUIVO_DO_COFRE).get(CHAVE_DA_CIFRA, "")
    if not guardada and criar:
        COFRE.gravar(pasta, ARQUIVO_DO_COFRE, {
            CHAVE_DA_CIFRA: base64.b64encode(os.urandom(32)).decode("ascii")})
        # RELIDA DO ARQUIVO, e não a que se acabou de sortear: dois registros ao
        # mesmo tempo sorteiam duas chaves, e só a que ficou gravada abre.
        guardada = COFRE.ler(pasta, ARQUIVO_DO_COFRE).get(CHAVE_DA_CIFRA, "")
    try:
        chave = base64.b64decode(guardada) if guardada else b""
    except ValueError:
        return None
    return chave if len(chave) == 32 else None


def _associado(md5: str) -> bytes:
    # O MD5 entra como dado associado: a cifra copiada para outra linha não abre.
    return f"{TABELA}:{md5}".encode("ascii")


def _cifrar(con, md5: str, conteudo: bytes) -> str:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    try:
        chave = _chave_da_cifra(con, criar=True)
    except (COFRE.CofreError, OSError) as erro:
        raise ArquivoDaCargaError(
            f"O cofre da casa não gravou a chave do arquivo da carga ({erro}).") from None
    if chave is None:
        raise ArquivoDaCargaError(
            "O cofre da casa não tem uma chave válida para guardar o arquivo da "
            "carga. Confira a pasta de dados do servidor.")
    nonce = os.urandom(12)
    cifra = AESGCM(chave).encrypt(nonce, conteudo, _associado(md5))
    return f"{VERSAO_DA_CIFRA}:" + base64.b64encode(nonce + cifra).decode("ascii")


def _decifrar(con, md5: str, texto: Any) -> bytes | None:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    versao, _, corpo = _texto(texto).partition(":")
    if versao != VERSAO_DA_CIFRA or not corpo:
        return None
    try:
        chave = _chave_da_cifra(con, criar=False)
    except (COFRE.CofreError, OSError):
        return None
    if chave is None:
        return None
    try:
        bruto = base64.b64decode(corpo)
        claro = AESGCM(chave).decrypt(bruto[:12], bruto[12:], _associado(md5))
    except (ValueError, InvalidTag):
        return None
    # O que abriu tem de ser o arquivo daquele MD5, e não outro.
    return claro if hashlib.md5(claro).hexdigest() == md5 else None


# ------------------------------------------------ gravar e ler


def guardar(con, conteudo: bytes, *, carga: str, hash_anotado: str, especie: Any,
            quantos: Any, origem: str, registrado_por: str,
            agora: datetime | None = None,
            matricula_mudada: list[dict] | None = None) -> dict:
    """Guarda o `.mrc` do lote, cifrado. GRAVA, na transação de `con`.

    Confere antes: o tamanho, e que o MD5 do arquivo começa pelo hash anotado no
    protocolo do lote. O mesmo arquivo de novo não grava (devolve o que já está,
    com `ja_estava`); outro arquivo para a mesma carga recusa.

    `matricula_mudada`: os assentos aceitos pela matrícula de antes (T075-B),
    que ficam marcados na linha. O mesmo arquivo de novo não muda a marca.

    Devolve `{md5, carga, ja_estava}` — nunca o conteúdo."""
    if not conteudo:
        raise ArquivoDaCargaError("O arquivo está vazio.")
    if len(conteudo) > MAXIMO_DO_MRC:
        raise ArquivoDaCargaError("O arquivo é maior do que um .mrc da carga pode ser.")
    if origem not in (REGISTRO, IMPORTACAO):
        raise ArquivoDaCargaError(f"Origem desconhecida: «{origem}».")
    if not _texto(registrado_por):
        raise ArquivoDaCargaError("Diga quem guarda o arquivo.")
    carga = _texto(carga)
    esperado = _texto(hash_anotado).lower()
    md5 = hashlib.md5(conteudo).hexdigest()
    if not carga or len(esperado) < 8 or not md5.startswith(esperado):
        raise ArquivoDaCargaError(
            f"O arquivo não é o do lote {carga or '(sem nome)'}: o MD5 dele começa "
            f"com {md5[:8]}, e o protocolo anotado diz {esperado[:8] or '(nada)'}.")
    init_schema(con)
    bd = banco(con)
    ja = bd.um(f"SELECT md5, carga FROM {TABELA} WHERE md5 = %s OR carga = %s "
               "ORDER BY (md5 = %s) DESC LIMIT 1", (md5, carga, md5))
    if ja and ja["md5"] == md5:
        if ja["carga"] != carga:
            raise ArquivoDaCargaError(
                f"Este arquivo já está guardado como o da {ja['carga']}.")
        return {"md5": md5, "carga": carga, "ja_estava": True}
    if ja:
        raise ArquivoDaCargaError(
            f"A {carga} já tem outro arquivo guardado (MD5 {ja['md5'][:8]}…).")
    cifra = _cifrar(con, md5, conteudo)
    try:
        quantos = int(quantos) if quantos not in (None, "") else None
    except (TypeError, ValueError):
        quantos = None
    bd.escrever(
        f"""INSERT INTO {TABELA} (md5, carga, hash_anotado, especie, quantos,
               tamanho, cifra, origem, registrado_por, registrado_em,
               {MATRICULA_MUDADA})
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
        (md5, carga, esperado, _texto(especie).upper() or None, quantos,
         len(conteudo), cifra, origem, _texto(registrado_por),
         (agora or datetime.now()).isoformat(timespec="seconds"),
         json.dumps(list(matricula_mudada), ensure_ascii=False)
         if matricula_mudada else None))
    return {"md5": md5, "carga": carga, "ja_estava": False}


def do_lote(con, carga: Any, hash_anotado: Any) -> dict | None:
    """O que está guardado daquele lote (sem a cifra), ou None. Só lê.

    O lote é o par do protocolo: o nome da carga e o hash anotado (que pode ser
    só o começo do MD5, nas cargas de 04/12/2026)."""
    bd = banco(con)
    esperado = _texto(hash_anotado).lower()
    if len(esperado) < 8 or not bd.tem_tabela(TABELA):
        return None
    linhas = bd.ler(
        f"""SELECT md5, carga, hash_anotado, especie, quantos, tamanho, origem,
                   registrado_por, registrado_em
              FROM {TABELA} WHERE carga = %s AND md5 LIKE %s""",
        (_texto(carga), esperado + "%"))
    return dict(linhas[0]) if len(linhas) == 1 else None


def ler(con, carga: Any, hash_anotado: Any) -> bytes | None:
    """O `.mrc` guardado daquele lote, aberto, ou None (não há, ou não abre).
    Só lê o banco; na memória, e só."""
    meta = do_lote(con, carga, hash_anotado)
    if meta is None:
        return None
    linha = banco(con).um(f"SELECT cifra FROM {TABELA} WHERE md5 = %s", (meta["md5"],))
    return _decifrar(con, meta["md5"], linha["cifra"]) if linha else None


def guardados(con) -> dict[str, dict]:
    """Os arquivos guardados, pelo nome da carga (sem a cifra). Só lê.

    `matricula_mudada` vem aberta: a lista dos assentos aceitos pela matrícula
    de antes (T075-B), vazia na tabela de antes da coluna."""
    bd = banco(con)
    if not bd.tem_tabela(TABELA):
        return {}
    mudada = (MATRICULA_MUDADA if bd.tem_coluna(TABELA, MATRICULA_MUDADA)
              else f"NULL AS {MATRICULA_MUDADA}")
    return {r["carga"]: {**dict(r), MATRICULA_MUDADA: _matricula_mudada(r[MATRICULA_MUDADA])}
            for r in bd.ler(
        f"""SELECT md5, carga, hash_anotado, especie, quantos, tamanho, origem,
                   registrado_por, registrado_em, {mudada}
              FROM {TABELA} ORDER BY carga""")}
