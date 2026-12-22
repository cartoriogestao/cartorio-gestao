"""A auditoria que o banco ocupado recusou: espera num arquivo e entra depois.

O QUE ACONTECIA (C005, 22/12/2026)
    `Database.log` espera a trava única do banco só 800 ms, de propósito: a tela
    não pode ficar presa pela auditoria. Passado isso, a linha não entrava na
    tabela e virava uma frase no log. Em dezembro foram 10 linhas só nas rotinas
    da central, com o ato gravado e a auditoria sem ele.

O DESENHO
    Um ARQUIVO POR LINHA em `<dados>/auditoria_pendente/`, e não uma fila num
    arquivo só: cada processo cria o seu, com nome único, e por isso não há
    trava de arquivo — que no Windows e no Mac se comporta de jeitos diferentes.
    O arquivo nasce com outro nome (`.tmp`), vai ao disco e só então ganha o nome
    definitivo: quem lê nunca vê meia linha.

    O servidor tenta de novo a cada minuto (`iniciar_vigia`). A ordem é sempre
    gravar no banco, confirmar, e SÓ DEPOIS apagar o arquivo:
    - a gravação falhou: o arquivo continua ali;
    - caiu entre confirmar e apagar: a volta seguinte acha a linha pelo número da
      pendência e só apaga;
    - dois processos na mesma pendência: a conferência «já entrou?» é feita com a
      trava única do banco na mão, e o segundo encontra a linha do primeiro.

A LINHA QUE ENTRA DEPOIS DIZ QUE ENTROU DEPOIS
    `ts` é a hora do FATO. Quando a linha entrou, por quê e o número da pendência
    vão dentro de `details`, na chave `gravacao_posterior`. Dentro de `details`, e
    não em coluna nova: `details` já entra no hash da corrente (mexer na marca
    acusa), já aparece na tela da auditoria e não muda o esquema da réplica. A
    corrente não se reescreve nem se reordena: a linha entra no fim, com o `id`
    seguinte, como qualquer outra.

O ARQUIVO NÃO TEM SEGREDO NEM CPF EM CLARO
    A linha já chega com os campos de documento mascarados (`Database.log`). Para
    o disco passa por uma segunda peneira (`limpar`): chave de segredo vira
    «omitido» e CPF/CNPJ dentro de texto livre é mascarado. A pasta fica restrita
    ao serviço e aos administradores.

SE NEM O ARQUIVO SAIR (disco cheio, pasta sem permissão), `guardar` devolve None e
o `Database.log` escreve «AUDITORIA NAO GRAVADA» no log, como sempre. Nada aqui
levanta erro para quem grava. O compliance acusa a pendência velha
(`compliance.regra_auditoria_que_nao_entrou`).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import banco_pg
import centrais_log as CL
import identidade_do_robo as IDR
from bd_nativo import banco

LOG = logging.getLogger("cartorio.auditoria")

#: Ao lado do banco. O compliance tem a sua cópia deste nome (ele não importa
#: quem fiscaliza), e o teste exige as duas iguais.
NOME_DA_PASTA = "auditoria_pendente"
#: A chave, dentro de `details`, que diz «esta linha entrou depois».
CHAVE_DA_MARCA = "gravacao_posterior"
#: De quanto em quanto tempo o servidor tenta de novo.
INTERVALO_S = 60
#: O `.tmp` mais velho que isto é de um processo que morreu: ninguém o termina.
ORFAO_DEPOIS_DE = timedelta(minutes=10)

GRAVADA = "GRAVADA"
JA_ESTAVA = "JA_ESTAVA"

_FORMATO_DO_NOME = "%Y%m%dT%H%M%S%f"
_CAMPOS = ("ts", "user_id", "username", "action", "entity_type", "entity_id",
           "details", "ip_address", "agente", "a_mando_de")

#: As pendências que já foram ao log neste processo como «não entra»: a volta é
#: de minuto em minuto, e a mesma frase 1.440 vezes por dia não ajuda ninguém.
_AVISADAS: set[str] = set()


class PendenciaIlegivel(ValueError):
    """O arquivo existe e não é uma pendência inteira. Fica onde está."""


# ------------------------------------------------------------------ a peneira

def _digito(numeros: str, pesos: range) -> int:
    resto = sum(int(n) * p for n, p in zip(numeros, pesos)) * 10 % 11
    return resto % 10


def _cpf_valido(d: str) -> bool:
    return (len(set(d)) > 1 and _digito(d[:9], range(10, 1, -1)) == int(d[9])
            and _digito(d[:10], range(11, 1, -1)) == int(d[10]))


def _cnpj_valido(d: str) -> bool:
    def dv(base: str) -> int:
        pesos = ([5, 4, 3, 2] if len(base) == 12 else [6, 5, 4, 3, 2]) + [9, 8, 7, 6, 5, 4, 3, 2]
        resto = sum(int(n) * p for n, p in zip(base, pesos)) % 11
        return 0 if resto < 2 else 11 - resto
    return len(set(d)) > 1 and dv(d[:12]) == int(d[12]) and dv(d[:13]) == int(d[13])


def _mascarar_se_documento(achado: re.Match) -> str:
    """Com pontuação de documento, mascara. Só dígitos, mascara se o dígito
    verificador fecha: telefone, protocolo e selo também têm onze ou catorze, e
    a auditoria precisa deles."""
    bruto = achado.group(0)
    if bruto.isdigit() and not (_cpf_valido(bruto) if len(bruto) == 11 else _cnpj_valido(bruto)):
        return bruto
    return CL._mascarar_numero(achado)


def _limpar_texto(texto: Any) -> Any:
    if not isinstance(texto, str):
        return texto
    texto = CL._PORTADOR.sub(lambda m: f"{m.group(1)} {CL.OMITIDO}", texto)
    return CL._CPF.sub(_mascarar_se_documento, CL._CNPJ.sub(_mascarar_se_documento, texto))


def _limpar_documento(valor: Any) -> Any:
    """O valor de um campo que se chama CPF, CNPJ ou documento: mascara sem olhar
    o dígito. O que não tem onze nem catorze dígitos (um `documento_id`) não muda."""
    if isinstance(valor, bool) or not isinstance(valor, (str, int)):
        return limpar(valor)
    mascarado = CL.mascarar_texto(valor, limite=10 ** 9)
    return valor if mascarado == str(valor) else mascarado


def limpar(valor: Any) -> Any:
    """Copia `valor` sem segredo e sem CPF/CNPJ em claro. Só calcula; não corta nada."""
    if isinstance(valor, dict):
        return {k: (CL.OMITIDO if CL._chave_secreta(k)
                    else _limpar_documento(v) if CL._chave_de_documento(k)
                    else limpar(v)) for k, v in valor.items()}
    if isinstance(valor, list):
        return [limpar(v) for v in valor]
    return _limpar_texto(valor)


def _limpar_details(details: str | None) -> str | None:
    if details is None:
        return None
    try:
        return json.dumps(limpar(json.loads(details)), ensure_ascii=False)
    except ValueError:
        return _limpar_texto(details)


# ------------------------------------------------------------------ o arquivo

def pasta(db: Any) -> Path | None:
    caminho = getattr(db, "db_path", None)
    return Path(caminho).parent / NOME_DA_PASTA if caminho else None


def _soma(p: dict) -> str:
    """O que prova que o arquivo está inteiro."""
    corpo = {k: v for k, v in p.items() if k != "soma"}
    return hashlib.sha256(json.dumps(corpo, ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()


def guardar(db: Any, fato: dict, motivo: str) -> str | None:
    """Põe a linha no disco e devolve o número da pendência, ou None se não deu.

    `fato` traz os `_CAMPOS`; `details` já é o texto que iria à tabela. NUNCA
    levanta: quem chama está no meio de um atendimento.
    """
    provisorio = None
    try:
        onde = pasta(db)
        # O SERVIDOR RESERVA SÓ LÊ: ali a recusa não é banco ocupado, e a linha
        # ficaria no Mac à espera de um dia em que ele fosse o principal.
        if onde is None or banco_pg._reserva():
            return None
        fato = {c: fato.get(c) for c in _CAMPOS}
        pelo_responsavel = fato["a_mando_de"] is IDR.PELO_RESPONSAVEL
        if pelo_responsavel:
            fato["a_mando_de"] = None
        for campo in ("username", "agente", "a_mando_de", "ip_address"):
            fato[campo] = _limpar_texto(fato[campo])
        fato["details"] = _limpar_details(fato["details"])
        agora = datetime.now()
        uid = uuid.uuid4().hex
        p = {"versao": 1, "id": uid, "guardada_em": agora.isoformat(timespec="seconds"),
             "motivo": str(_limpar_texto(str(motivo)))[:200],
             "pelo_responsavel": pelo_responsavel, "fato": fato}
        # Ida e volta pelo JSON: a soma se faz do que se vai LER.
        p = json.loads(json.dumps(p, ensure_ascii=False, default=str))
        p["soma"] = _soma(p)
        onde.mkdir(mode=0o700, parents=True, exist_ok=True)
        definitivo = onde / f"{agora.strftime(_FORMATO_DO_NOME)}_{uid}.json"
        provisorio = definitivo.with_name(definitivo.name + ".tmp")
        fd = os.open(provisorio, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | getattr(os, "O_BINARY", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(p, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
    except Exception as erro:  # noqa: BLE001 — quem chama ainda tem o log
        LOG.error("PENDENCIA DE AUDITORIA NAO GUARDADA em arquivo: %s", type(erro).__name__)
        _apagar(provisorio)
        return None
    try:
        os.replace(provisorio, definitivo)
    except OSError:
        # O antivírus do Windows pode segurar o arquivo recém-criado. O `.tmp`
        # está inteiro no disco: a regravação o acha como órfão e o usa.
        pass
    return uid


def _apagar(arquivo: Path | None) -> bool:
    if arquivo is None:
        return False
    try:
        Path(arquivo).unlink(missing_ok=True)
        return True
    except OSError:
        return False


def pendentes(db: Any, agora: datetime | None = None) -> list[Path]:
    """Os arquivos à espera, do fato mais antigo ao mais novo. Só LÊ."""
    onde = pasta(db)
    if onde is None or not onde.is_dir():
        return []
    limite = ((agora or datetime.now()) - ORFAO_DEPOIS_DE).timestamp()
    saida = list(onde.glob("*.json"))
    for provisorio in onde.glob("*.json.tmp"):
        try:
            if provisorio.stat().st_mtime < limite:
                saida.append(provisorio)
        except OSError:
            continue
    return sorted(saida, key=lambda p: p.name)


def ler(arquivo: Path) -> dict:
    """A pendência do arquivo, conferida pela soma. Só LÊ."""
    try:
        p = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    except ValueError as erro:
        raise PendenciaIlegivel(f"{Path(arquivo).name}: não é JSON inteiro") from erro
    if (not isinstance(p, dict) or not isinstance(p.get("fato"), dict)
            or not p.get("id") or p.get("soma") != _soma(p)):
        raise PendenciaIlegivel(f"{Path(arquivo).name}: a soma não confere")
    return p


# ------------------------------------------------------------------ a gravação

def _details_com_a_marca(details: str | None, marca: dict) -> str:
    try:
        d = {} if details is None else json.loads(details)
    except ValueError:
        d = details
    if not isinstance(d, dict):
        d = {"detalhes": d}
    return json.dumps({**d, CHAVE_DA_MARCA: marca}, ensure_ascii=False, default=str)


def gravar(bd: Any, p: dict, *, agora: datetime | None = None,
           extras: dict | None = None) -> str:
    """A linha da pendência `p` na auditoria, uma vez só. ESCREVE, na transação
    de quem chama. Devolve GRAVADA ou JA_ESTAVA.

    A TRAVA VEM ANTES DA PERGUNTA: com a trava única do banco na mão, quem
    pergunta «já entrou?» vê tudo o que os outros confirmaram, e ninguém insere
    entre a pergunta e o INSERT.
    """
    bd = banco(bd)
    bd._escrita()
    fato, uid = p["fato"], str(p["id"])
    if bd.um("SELECT id FROM audit_logs WHERE ts = %s AND action = %s "
             "AND strpos(details, %s) > 0 LIMIT 1",
             (fato["ts"], fato["action"], json.dumps({"pendencia": uid})[1:-1])):
        return JA_ESTAVA
    # A DECLARAÇÃO DESTA SESSÃO NÃO É A DO FATO: sem isto, o gatilho da corrente
    # daria à linha sem identidade o nome do processo que a está regravando.
    bd.ler("SELECT set_config(%s, '', true), set_config(%s, '', true)",
           (IDR.GUC_AGENTE, IDR.GUC_A_MANDO_DE))
    marca = {"gravada_em": (agora or datetime.now()).isoformat(timespec="seconds"),
             "motivo": p.get("motivo") or "", "pendencia": uid, **(extras or {})}
    IDR.registrar(
        bd, ts=fato["ts"], user_id=fato.get("user_id"), username=fato.get("username"),
        action=fato["action"], entity_type=fato.get("entity_type"),
        entity_id=fato.get("entity_id"),
        details=_details_com_a_marca(fato.get("details"), marca),
        ip_address=fato.get("ip_address"), agente=fato.get("agente"),
        a_mando_de=IDR.PELO_RESPONSAVEL if p.get("pelo_responsavel") else fato.get("a_mando_de"))
    return GRAVADA


def _travado(erro: BaseException) -> bool:
    return isinstance(erro, sqlite3.OperationalError) and "locked" in str(erro).lower()


def regravar(db: Any, *, agora: datetime | None = None) -> dict:
    """Tenta pôr na auditoria tudo o que espera. Pode rodar em vários processos.

    Devolve `{"gravadas", "ja_estavam", "falhas", "ilegiveis", "restam"}`. Cada
    linha tem a sua transação: a que o banco recusa por outro motivo fica no
    arquivo e não segura as outras. Banco ainda ocupado encerra a volta.
    """
    r = {"gravadas": 0, "ja_estavam": 0, "falhas": 0, "ilegiveis": 0, "restam": 0}
    fila = pendentes(db, agora)
    if not fila or banco_pg._reserva():
        r["restam"] = len(fila)
        return r
    import contingencia
    if contingencia.ativo(db):      # quem grava agora é a reserva
        r["restam"] = len(fila)
        return r
    con = db.connect()
    try:
        bd = banco(con)
        for arquivo in fila:
            try:
                p = ler(arquivo)
            except FileNotFoundError:       # o outro processo já a gravou e apagou
                continue
            except (PendenciaIlegivel, OSError) as erro:
                r["ilegiveis"] += 1
                _avisar_uma_vez(arquivo, erro)
                continue
            try:
                feito = gravar(bd, p, agora=agora)
                con.commit()
            except Exception as erro:  # noqa: BLE001 — o arquivo continua onde está
                con.rollback()
                if _travado(erro):
                    break
                r["falhas"] += 1
                _avisar_uma_vez(arquivo, erro)
                continue
            r["gravadas" if feito == GRAVADA else "ja_estavam"] += 1
            # Não apagou (o Windows segura arquivo aberto)? A próxima volta acha
            # a linha pelo número da pendência e tenta apagar de novo.
            _apagar(arquivo)
    finally:
        con.close()
        r["restam"] = len(pendentes(db, agora))
    return r


def _avisar_uma_vez(arquivo: Path, erro: BaseException) -> None:
    if arquivo.name not in _AVISADAS:
        _AVISADAS.add(arquivo.name)
        LOG.error("AUDITORIA PENDENTE nao entrou: %s (%s)", arquivo.name, type(erro).__name__)


def iniciar_vigia(db: Any, intervalo: float = INTERVALO_S) -> threading.Thread:
    """O vigia do servidor: regrava ao subir e de minuto em minuto.

    Sem pendência, cada volta é uma leitura de pasta e nada mais. Falha aqui não
    derruba o servidor.
    """
    def volta():
        try:
            onde = pasta(db)
            if onde is not None:
                # Aqui, e não em `guardar`: o `icacls` é um processo filho, e a
                # tela não espera por ele.
                import permissao_local
                onde.mkdir(mode=0o700, parents=True, exist_ok=True)
                permissao_local.restringir(onde, pasta=True)
        except Exception:  # noqa: BLE001
            LOG.exception("auditoria pendente: a pasta não foi preparada")
        while True:
            try:
                r = regravar(db)
                if r["gravadas"] or r["ja_estavam"]:
                    LOG.warning("AUDITORIA PENDENTE regravada: %s", json.dumps(r))
            except Exception as erro:  # noqa: BLE001 — a volta seguinte tenta de novo
                if not _travado(erro):
                    LOG.error("auditoria pendente: a volta falhou (%s)", type(erro).__name__)
            time.sleep(intervalo)
    t = threading.Thread(target=volta, name="auditoria-pendente", daemon=True)
    t.start()
    return t
