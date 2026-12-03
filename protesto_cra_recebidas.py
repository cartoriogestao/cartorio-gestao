"""Remessa da CRA BAIXADA × RECEBIDA — a medida. SÓ LÊ; não fala com a Central.

POR QUE EXISTE
    Baixar e receber são dois passos, e a CRA só conhece o primeiro: depois do
    download a remessa some das pendentes, e o segundo pedido responde «sem
    remessa». Medido em produção: a de 05/11/2026 (13:16, 5 títulos) só foi
    recebida em 10/11 às 14:16; a de 30/11 (13:12), às 16:45. Nos dois casos a
    verificação da central deu OK, porque contava a CHAMADA à CRA.

DE ONDE VEM A MEDIDA
    1. A cópia: todo XML trazido para a conferência fica em
       `<arquivos>/Protesto/RemessasCRA/<sha256>.xml` ANTES de qualquer leitura
       (`protesto_cra_imagens.guardar_xml`).
    2. O recebimento: lote a lote, pela régua do próprio recebimento
       (`protesto_remessa.conferir_xml`, campo `ja_entrou`) — e não uma
       parecida, que divergiria dela.
    3. A auditoria: o download que trouxe conteúdo e não deixou cópia (o da tela
       da API, que vai para o computador de quem clicou).

O QUE ELA NÃO VÊ
    O download sem cópia só se acusa enquanto nada foi guardado nem recebido
    DEPOIS dele: o arquivo não está na casa, e não dá para casá-lo com um lote.

SEM DADO PESSOAL: sai hora, contagem e o começo do sha256. Título e devedor
ficam na conferência.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import protesto_arquivo as PA
import protesto_cra_imagens as PCIMG
import protesto_cra_xml as PCRAXML
import protesto_remessa as PRM
from bd_nativo import banco

#: Até quando se olha para trás. É folga, e não prazo: a cópia esquecida avisa
#: em todo dia de rodada, e a janela só poupa reler o acervo inteiro.
DIAS = 60
#: As duas telas que trazem a remessa (`protesto_roteiro.
#: ACOES_DA_CONSULTA_DA_REMESSA`): «Trazer e conferir» e a da API.
ACAO_COM_COPIA, ACAO_CRUA = "cra_baixar_e_conferir", "cra_baixar"
O_QUE_E_REMESSA = ("remessa", "pendentes")
#: A cópia e a auditoria do mesmo clique têm segundos de diferença.
FOLGA = timedelta(minutes=5)

_NAO_E_REMESSA = re.compile(rb"^[\xef\xbb\xbf\s]*(?:<\?xml[^>]{0,500}\?>\s*)?<(?:relatorio|erro)\b",
                            re.IGNORECASE)


class MedidaError(Exception):
    """Não deu para medir. «Não mediu» não é «tudo recebido»."""


def pasta_das_copias(raiz_dos_arquivos: Any) -> Path:
    return Path(raiz_dos_arquivos) / "Protesto" / "RemessasCRA"


def _copias(pasta: Path, desde: datetime) -> list[tuple[datetime, Path]]:
    saida = []
    for arquivo in pasta.glob("*.xml"):
        if re.fullmatch("[0-9a-f]{64}", arquivo.stem):
            quando = datetime.fromtimestamp(arquivo.stat().st_mtime)
            if quando >= desde:
                saida.append((quando, arquivo))
    return sorted(saida)


def _minutos(agora: datetime, quando: datetime) -> int:
    return max(0, int((agora - quando).total_seconds() // 60))


def idade(minutos: int) -> str:
    if minutos < 60:
        return f"{minutos} min"
    if minutos < 24 * 60:
        return f"{minutos // 60} h {minutos % 60:02d} min"
    dias = minutos // (24 * 60)
    return f"{dias} dia" + ("s" if dias > 1 else "")


def _downloads_com_conteudo(con, desde: datetime) -> list[dict]:
    """Os downloads de remessa que trouxeram arquivo, pela auditoria."""
    if not banco(con).tem_tabela("audit_logs"):
        raise MedidaError("a tabela audit_logs não existe")
    saida = []
    for linha in banco(con).ler(
            "SELECT ts, action, details FROM audit_logs WHERE action IN (%s,%s) AND ts >= %s "
            "ORDER BY ts", (ACAO_COM_COPIA, ACAO_CRUA, desde.isoformat(timespec="seconds"))):
        try:
            d = json.loads(linha["details"] or "{}")
            quando = datetime.fromisoformat(str(linha["ts"])[:19])
        except (TypeError, ValueError):
            continue
        if (isinstance(d, dict) and d.get("o_que") in O_QUE_E_REMESSA
                and not d.get("resultado") and int(d.get("tamanho") or 0) > 0):
            saida.append({"quando": quando, "acao": linha["action"]})
    return saida


def medir(con, raiz_dos_arquivos: Any, *, agora: datetime, dias: int = DIAS) -> dict:
    """O que foi baixado e não foi recebido. SÓ LÊ. `MedidaError` se não mediu.

    `nao_recebidas`: uma por cópia com lote fora de `pt_remessas` (ou que o
    leitor não abriu — e portanto ninguém recebeu). `sem_copia`: downloads com
    conteúdo que não deixaram nada na casa.
    """
    return _medir(con, raiz_dos_arquivos, agora=agora, dias=dias, com_token=False)


def por_receber(con, raiz_dos_arquivos: Any, *, agora: datetime, dias: int = DIAS) -> dict:
    """A mesma medida, e cada cópia não recebida com o `token` inteiro. SÓ LÊ.

    É o que a rotina que recebe sozinha (`protesto_remessa_automacao`) usa: a
    régua de «falta receber» é uma só, a desta medida, e o `token` (o sha256
    da cópia) é o nome com que `protesto_cra_imagens.caminho_xml` a acha.
    Fora daqui o relato mostra só o começo dele.
    """
    return _medir(con, raiz_dos_arquivos, agora=agora, dias=dias, com_token=True)


def _medir(con, raiz_dos_arquivos: Any, *, agora: datetime, dias: int,
           com_token: bool) -> dict:
    desde = agora - timedelta(days=int(dias))
    pasta = pasta_das_copias(raiz_dos_arquivos)
    downloads = _downloads_com_conteudo(con, desde)
    if not pasta.is_dir():
        # SEM A PASTA, SÓ É ZERO SE NINGUÉM TROUXE NADA: quem trouxe a criou
        # (`preparar_pasta`), e não achá-la é estar olhando o lugar errado.
        if any(d["acao"] == ACAO_COM_COPIA for d in downloads):
            raise MedidaError("a pasta das cópias da remessa (Protesto/RemessasCRA) não foi "
                              "encontrada, e há remessa baixada pelo sistema")
        copias = []
    else:
        try:
            copias = _copias(pasta, desde)
        except OSError as erro:
            raise MedidaError(f"a pasta das cópias da remessa não abriu: {erro}") from erro
    nao_recebidas, vistos, lidas = [], set(), 0
    for quando, arquivo in copias:
        achado = {"copia": arquivo.stem[:12], "baixada_em": quando.isoformat(timespec="minutes"),
                  "minutos": _minutos(agora, quando)}
        if com_token:
            achado["token"] = arquivo.stem
        try:
            bruto = PCIMG.caminho_xml(raiz_dos_arquivos, arquivo.stem).read_bytes()
            if _NAO_E_REMESSA.match(bruto[:2000]):      # «sem remessa» guardado: nada a receber
                continue
            visto = PRM.conferir_xml(con, bruto, "PRODUCAO")
        except (PCRAXML.RemessaXmlError, PRM.RemessaError, PCIMG.ImagemCraError,
                PA.ArquivoError, OSError) as erro:
            nao_recebidas.append({**achado, "lotes": None, "titulos": None,
                                  "ilegivel": type(erro).__name__})
            continue
        lidas += 1
        # O MESMO LOTE EM DUAS CÓPIAS (baixado duas vezes) conta uma vez só.
        faltam = [x for x in visto["lotes"]
                  if not x["ja_entrou"] and x["origem_xml_chave"] not in vistos]
        vistos.update(x["origem_xml_chave"] for x in faltam)
        if faltam:
            nao_recebidas.append({**achado, "lotes": len(faltam),
                                  "titulos": sum(int(x["quantidade"]) for x in faltam)})
    ultima = banco(con).valor("SELECT MAX(recebida_em) AS u FROM pt_remessas")
    recebida = datetime.fromisoformat(str(ultima)[:19]) if ultima else None
    depois = max([q for q, _ in copias] + ([recebida] if recebida else []), default=None)
    sem_copia = [{"baixada_em": d["quando"].isoformat(timespec="minutes"),
                  "minutos": _minutos(agora, d["quando"])}
                 for d in downloads if depois is None or depois < d["quando"] - FOLGA]
    return {"dias": int(dias), "copias": len(copias), "lidas": lidas,
            "nao_recebidas": nao_recebidas, "sem_copia": sem_copia}


def frase(medida: dict) -> str:
    """O que falta receber, em números — ou vazio."""
    partes = []
    legiveis = [x for x in medida["nao_recebidas"] if not x.get("ilegivel")]
    ilegiveis = [x for x in medida["nao_recebidas"] if x.get("ilegivel")]
    if legiveis:
        velha = max(x["minutos"] for x in legiveis)
        partes.append(
            f"{len(legiveis)} remessa(s) da CRA BAIXADA(S) E NÃO RECEBIDA(S), com "
            f"{sum(x['titulos'] for x in legiveis)} título(s); a mais antiga foi baixada há "
            f"{idade(velha)}. Receba pela cópia salva em Protesto → Remessa da CRA, sem baixar "
            "de novo")
    if ilegiveis:
        partes.append(
            f"{len(ilegiveis)} cópia(s) de remessa que o leitor não abriu (a mais antiga há "
            f"{idade(max(x['minutos'] for x in ilegiveis))}): ninguém as recebeu")
    if medida["sem_copia"]:
        partes.append(
            f"{len(medida['sem_copia'])} remessa(s) baixada(s) sem cópia no servidor nem "
            f"recebimento depois (a mais antiga há "
            f"{idade(max(x['minutos'] for x in medida['sem_copia']))}): suba o arquivo em "
            "Protesto → Remessa da CRA")
    return "; ".join(partes)
