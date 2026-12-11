"""Efeitos comuns do cancelamento de uma certidao emitida.

O PORTAL DO SELO CONTINUA SENDO EXTERNO. Este modulo nao cancela selo no
Tribunal e nao finge que o fez: ele exige a declaracao expressa de quem esta
operando e, depois dela, espelha no razao local os selos proprios daquela
certidao. A declaracao, o motivo e o usuario ficam gravados na certidao e na
auditoria da rota.

A FOLHA VOLTA NO MESMO CANCELAMENTO. O papel de seguranca e identificado pela
mesma chave usada pelo razao dos selos (tabela + ato_id), de modo que nenhuma
busca por numero, nome ou data e necessaria.
"""
from __future__ import annotations

import sqlite3
from typing import Any

from bd_nativo import banco
import papel_seguranca as PAPEL


DECLARACAO_SELO_TJMA = (
    "Declaro que eventual selo próprio emitido para esta certidão já foi "
    "cancelado no Portal do Selo do TJMA."
)
MENSAGEM_DECLARACAO_OBRIGATORIA = (
    "Confirme a declaração de que eventual selo próprio emitido para esta "
    "certidão já foi cancelado no Portal do Selo do TJMA."
)

# O TAMANHO MÍNIMO DO MOTIVO MORA AQUI, e não em cada rota — relato #81,
# 17/09/2026.
#
#   O RCPN sempre exigiu motivo escrito (`rc_certidao.cancelar` recusa abaixo
#   de dez letras, com uma frase que explica por quê), e o Registro de Imóveis
#   recusava pelo MESMO número escrito de novo, dentro da rota. Dois números
#   iguais em dois arquivos são dois números que divergem no primeiro conserto
#   — e aqui o que diverge é o campo que explica, anos depois, por que um
#   papel que está na mão de alguém foi cancelado.
#
#   A MENSAGEM DO RCPN É MELHOR QUE A MINHA e ficou sendo a da casa: ela não
#   diz só «informe o motivo», diz para que ele serve. O RCPN continua com a
#   dele, palavra por palavra, porque quem a lê é o balcão e ela já está no
#   ar; o que não pode divergir é o NÚMERO, e é ele que há teste medindo nos
#   dois — rodando as duas funções na fronteira, e não lendo os dois arquivos.
MOTIVO_MINIMO = 10
MOTIVO_CURTO = (
    "Escreva por que a certidão foi cancelada. Ela está na mão de alguém, e o "
    "motivo é o que explica a segunda via."
)


def motivo_curto(texto: Any) -> bool:
    """Só calcula: o motivo não explica nada a quem for ler depois?"""
    return len(str(texto or "").strip()) < MOTIVO_MINIMO



def declaracao_confirmada(valor: Any) -> bool:
    """Aceita os valores usuais de checkbox e booleano. So calcula."""
    if valor is True or valor == 1:
        return True
    return str(valor or "").strip().lower() in {"1", "on", "sim", "true"}


def _sem_tabela(erro: sqlite3.OperationalError) -> bool:
    return "no such table" in str(erro).lower()


def espelhar_selos(con: Any, *, tabela: str, ato_id: int,
                   motivo: str, agora: str, usuario: str | None = None) -> list[str]:
    """Marca no razão local, como cancelados, os selos próprios do ato. ESCREVE.

    Só espelha: quem cancela o selo no Tribunal é a pessoa, no Portal do Selo.
    Devolve os números que ESTE update marcou (`RETURNING`), e não os que uma
    leitura anterior viu: no clique duplo, a segunda transação recebe lista
    vazia e não regrava declaração nem auditoria.

    E O PAGAMENTO VOLTA AO CAIXA (F016, 09/12/2026): o que cobria cada selo
    marcado aqui — a unidade do item, o débito do depósito — volta como
    crédito do protocolo, para a certidão refeita usar
    (`selo_credito.devolver_ao_caixa`). A certidão está cancelada: volta também
    a unidade que a tela dela gastou.
    """
    try:
        linhas = banco(con).escrever(
            """UPDATE sd_selos
                  SET cancelado_em=%s, cancelado_por=%s,
                      motivo_cancelamento=%s
                WHERE tabela=%s AND ato_id=%s
                  AND TRIM(COALESCE(cancelado_em,''))=''
            RETURNING numero""",
            (agora, str(usuario or "").strip() or None,
             (motivo or "").strip(), str(tabela), int(ato_id)))
    except sqlite3.OperationalError as erro:
        if not _sem_tabela(erro):
            raise
        return []
    numeros = sorted(str(r["numero"]) for r in (linhas or []))
    import selo_credito as SCR
    for numero in numeros:
        SCR.devolver_ao_caixa(con, numero=numero, agora=agora, usuario=usuario,
                              motivo=motivo, ato_cancelado=True)
    return numeros


def concluir(con: Any, *, tabela: str, ato_id: int,
             motivo: str, agora: str, usuario: str | None = None) -> dict:
    """Espelha selos cancelados e recupera folhas. ESCREVE, sem rede.

    Bancos unitarios de alguns testes criam apenas a tabela da certidao. A
    ausencia do razao ou do estoque significa que nao ha suporte a recuperar;
    qualquer outro erro de banco continua subindo e desfaz a transacao.
    """
    selos = espelhar_selos(con, tabela=tabela, ato_id=ato_id, motivo=motivo,
                           agora=agora, usuario=usuario)

    folhas: list[str] = []
    try:
        recuperadas = PAPEL.recuperar_do_ato(
            con, tabela=tabela, ato_id=ato_id, agora=agora,
            usuario=usuario, motivo=(motivo or "").strip())
        folhas = recuperadas["codigos"]
    except sqlite3.OperationalError as erro:
        if not _sem_tabela(erro):
            raise

    return {
        "selos_cancelados_localmente": selos,
        "folhas_recuperadas": folhas,
        # O crédito no caixa de cada selo (F016): o id e o valor, para a
        # auditoria da rota e o recado da tela.
        "creditos_no_caixa": creditos_dos_selos(con, selos),
    }


def creditos_dos_selos(con: Any, numeros: list[str]) -> list[dict]:
    """O crédito que cada selo cancelado deixou no caixa. Só LÊ."""
    bd = banco(con)
    if not numeros or not bd.tem_tabela("cx_selo_creditos"):
        return []
    return [{"credito_id": int(r["id"]), "selo": r["selo_numero"],
             "valor_centavos": r["valor_centavos"], "protocolo_id": r["protocolo_id"]}
            for r in bd.ler(
                """SELECT id, selo_numero, valor_centavos, protocolo_id
                     FROM cx_selo_creditos WHERE selo_numero = ANY(%s) ORDER BY id""",
                (list(numeros),))]
