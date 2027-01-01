"""O ATUALIZADOR DO CNIB — **quem grava o que a Central respondeu.**

O `cnib_api.py` fala com a Central e não grava nada; este módulo pega o que
ele trouxe e **escreve no espelho** (`ri_cnib_ordens` + `ri_cnib_pessoas`),
deixando registrada cada leitura em `ri_cnib_leituras`. A divisão é de
propósito e está escrita lá: transporte de um lado, decisão de gravar do
outro.

**ELE NÃO AVERBA, NÃO DECIDE E NÃO AVISA NINGUÉM.** Quem transforma ordem em
averbação é o oficial, por `ri_cnib.py`, que não mudou — a regra do CNIB desde
28/08/2026 é «avisar e preparar, ficando pendente o okay». Este módulo só faz
a cópia local deixar de ser um retrato de 2023.


O QUE MANDA NO DESENHO, e cada item foi medido em 18/09/2026, na produção

1. **`ordens_visualizadas=True`, SEMPRE, E AQUI ISSO É QUESTÃO DE SEGURANÇA.**
   Com `False` a leitura **consome a fila** da serventia: 341.697 ordens
   ficaram 341.497 depois de uma página de 200. Um trabalho que roda sozinho,
   todo dia, com `False`, esvaziaria a fila desta casa sem ninguém ver — e
   ninguém saberia o que passou por ali. Este módulo **não tem parâmetro** para
   mudar isso: o que não se pode escolher errado não se oferece. A leitura que
   consome é **outra função**, `ler_a_fila`, desligada de fábrica, que só o
   oficial liga e que guarda cada página antes de pedir a próxima (23/11/2026;
   ver a seção «a fila», abaixo).

2. **AS PÁGINAS NÃO SÃO DISJUNTAS** — numa varredura de 3.000 ordens vieram
   2.996 distintas, quatro repetidas entre páginas. Por isso a gravação é
   UPSERT por `protocolo_cnib`, e o índice único dele foi criado antes deste
   módulo existir (`ri_schema`, com a guarda que mede duplicata antes).

3. **O ZERO DA CENTRAL NÃO É PROVA DE AUSÊNCIA.** A mesma resposta vazia veio
   para dias que **tinham** ordens, e horas depois elas apareceram. Por isso a
   janela do dia seguinte **volta atrás** (`MARGEM_EM_DIAS`) em cima do que já
   foi lido: reler é barato, e não ler é perder.

4. **`forma_estranha` NÃO É `vazio`.** Os dois devolvem zero ordens, e
   confundi-los faria o atualizador anotar «nada mudou» em cima de uma
   resposta que ele não entendeu. Aqui a forma estranha vira **recusa
   escrita** (`RECUSADA`), e a marca da janela **não anda**.

5. **CANCELAMENTO NÃO SE DESFAZ POR LINHA QUE NÃO FALA DELE.** A mesma janela
   pode trazer a ordem e o cancelamento dela — e, se a ordem chegar depois, um
   UPSERT ingênuo a reativaria. O `DO UPDATE` daqui usa `COALESCE` no
   cancelamento e só liga `ativa=1` quando **nem o que chegou nem o que já
   estava** tem cancelamento. Foi o primeiro defeito que este módulo teve de
   não ter.

6. **A REDE NÃO ENTRA NA TRANSAÇÃO.** `ler_da_central` não recebe `con` e não
   toca no banco; `gravar` não toca na rede. Uma chamada de até 60 s dentro de
   um `BEGIN IMMEDIATE` seguraria a trava de escrita do balcão inteiro nesse
   tempo. São duas funções por causa disso, e a rota as usa nessa ordem.

7. **A DATA DA CÓPIA NÃO É `MAX(data_pedido)`.** A janela filtra pela data da
   **atividade**: uma janela de junho/2026 devolveu ordem com `datapedido` de
   2012, porque o cancelamento era de junho. Quem perguntar «até quando esta
   cópia responde» tem de olhar a última leitura que deu certo — é para isso
   que `ri_cnib_leituras` existe, e é o que `ultima_leitura` devolve.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import banco_pg
import cnib_api as API
from bd_nativo import banco
from ri_schema import normalizar_busca

# ------------------------------------------------------------------ situações

PEDIDA, OK, VAZIA, RECUSADA, ERRO = "PEDIDA", "OK", "VAZIA", "RECUSADA", "ERRO"

# A QUE MOVE A MARCA DA JANELA: a leitura que trouxe ordem. `RECUSADA` e `ERRO`
# nunca moveram, porque janela que anda em cima de resposta não entendida é
# buraco silencioso no espelho.
#
# **`VAZIA` DEIXOU DE MOVER EM 23/11/2026.** Ela movia, e foi assim que a cópia
# parou em 12/08/2026 sem ninguém ver: 59 respostas vazias seguidas, cada uma
# anotada como janela lida, a marca andando todo dia e a ficha dizendo «cópia
# local até hoje». O país tem centenas de ordens por dia, e uma semana inteira
# sem nenhuma não é resposta em que se possa confiar. A vazia continua
# anotada, para a lista mostrar o que aconteceu, e conta como tentativa do dia
# (`ja_leu_hoje`), mas não diz que a base está em dia.
SITUACOES_QUE_ANDAM: frozenset[str] = frozenset({OK})
INTERVALO_DE_RETENTATIVA = timedelta(minutes=15)

# O MAIOR PEDAÇO QUE A JANELA DO DIA PEDE. Sem a vazia mover a marca, a janela
# volta até a última leitura que trouxe ordem, e cresceria um dia por dia
# enquanto a Central não responder. Trinta e um dias é o pedaço de um mês, o
# mesmo da posta em dia. O que ficar para trás aparece lá como mês por ler.
MAIOR_JANELA_DO_DIA_EM_DIAS = 31

ORIGEM_DA_CENTRAL = "CNIB"
CHAVE_DO_RETRATO = "cnib_retrato_do_acervo"

# QUANTOS DIAS A JANELA VOLTA ATRÁS em cima do que já foi lido. Sete, e o
# número tem motivo: a resposta vazia não distingue «não há» de «ainda não me
# chegou», e o padrão desta casa é rodar uma vez por dia, quando alguém abre o
# sistema — num fim de semana longo ninguém abre. Sete dias cobrem o feriado
# emendado e ainda sobram folgas.
MARGEM_EM_DIAS = 7

# A JANELA DA PRIMEIRA VEZ, quando não há leitura nenhuma anotada. Não é a
# posta em dia — essa é outra coisa, e tem função própria aqui embaixo.
PRIMEIRA_JANELA_EM_DIAS = 7

# A CHAVE DO CPF DE QUEM CONSULTA. A Central **exige** `cpf_usuario`: é por ele
# que ela registra quem pediu a lista. Não tem palpite: sem isso gravado, o
# atualizador não roda e a tela diz o que falta.
CHAVE_DO_CPF = "cnib_cpf_usuario"

# O INTERRUPTOR DA ROTINA DIÁRIA, na forma do `auto_backup`: ligado de fábrica,
# porque instalação nova nasce funcionando, e desligável por quem manda.
CHAVE_DA_ROTINA = "cnib_atualizacao_automatica"


class CnibAtualizadorError(ValueError):
    """Erro de regra, com frase pronta para o balcão — vira `flash(danger)`."""


# ------------------------------------------------------------------ leitores


def _texto(valor: Any) -> str:
    return "" if valor is None else str(valor).strip()


def _dia(valor: Any) -> str | None:
    """`'15/09/2026 04:49:06'` -> `'2026-09-15'`. **ISO não é o que vem.**

    O `datapedido` e o `cancelamentodata` vêm `dd/mm/aaaa hh:mm:ss` — está
    medido no cabeçalho do `cnib_api`, e é o campo que mais se erra. Quem
    gravasse o texto como veio deixaria a coluna com duas grafias de data no
    mesmo banco: as 50.054 do E-Ofício estão em ISO.

    Data que não se entende vira `None`, e não um palpite: o espelho prefere o
    vazio à data inventada.
    """
    texto = _texto(valor)
    if not texto:
        return None
    pedaco = texto.split(" ")[0]
    if len(pedaco) == 10 and pedaco[2] == "/" and pedaco[5] == "/":
        d, m, a = pedaco.split("/")
        return f"{a}-{m}-{d}"
    if len(pedaco) == 10 and pedaco[4] == "-" and pedaco[7] == "-":
        return pedaco
    return None


def cpf_de_quem_consulta(con: sqlite3.Connection) -> str:
    """O CPF que vai no pedido, como está gravado nas configurações. Só lê."""
    linha = banco(con).um("SELECT value FROM settings WHERE key=%s",
                          (CHAVE_DO_CPF,))
    return _texto(linha["value"]) if linha else ""


def rotina_ligada(con: sqlite3.Connection) -> bool:
    """A rotina diária está ligada? Padrão: sim."""
    linha = banco(con).um("SELECT value FROM settings WHERE key=%s",
                          (CHAVE_DA_ROTINA,))
    return (_texto(linha["value"]) if linha else "1") != "0"


def esta_pronto(con: sqlite3.Connection) -> dict:
    """O que ainda falta para o atualizador poder rodar. **A tela mostra isto.**

    Devolve `{pronto, falta}`, e `falta` é a lista das frases do que falta —
    escritas para quem vai resolver, e não para quem escreveu o código.
    """
    falta: list[str] = []
    if not API.tem_credencial():
        falta.append(
            "A credencial do CNIB não está guardada. Ela é um par "
            "(`client_id` e `client_secret`) e se grava em "
            "Administrativo → Configurações, na tabela das Centrais.")
    if not cpf_de_quem_consulta(con):
        falta.append(
            "Falta o CPF de quem consulta. A Central exige esse campo em todo "
            "pedido — é por ele que ela registra quem pediu a lista. Grave em "
            "Administrativo → Configurações.")
    return {"pronto": not falta, "falta": falta}


def retrato_do_acervo(con: sqlite3.Connection) -> str | None:
    """Referencia imutavel: configuracao congelada ou banco original importado.

    A origem das ordens muda para CNIB no UPSERT; por isso o MAX das linhas
    ainda EOFICIO regride durante a recuperacao e nao identifica o acervo.
    """
    bd = banco(con)
    linha = bd.um("SELECT value FROM settings WHERE key=%s",
                  (CHAVE_DO_RETRATO,))
    if linha and _dia(linha["value"]):
        return _dia(linha["value"])
    from ajuda_problemas import caminho_do_banco
    principal = caminho_do_banco(con)
    if principal:
        acervo = Path(principal).parent / "acervo_eoficio.sqlite3"
        if acervo.is_file():
            # o acervo e SQLite de verdade, so leitura, pela porta que nao
            # decide pelo nome do arquivo (LH09)
            with closing(banco_pg.conectar_sqlite(acervo)) as fonte:
                original = fonte.execute(
                    "SELECT MAX(DATAPEDIDO) FROM tbCNIB_Registro").fetchone()
            if original and _dia(original[0]):
                return _dia(original[0])
    maior = bd.valor(
        "SELECT MAX(data_pedido) AS maior FROM ri_cnib_ordens WHERE origem<>%s",
        (ORIGEM_DA_CENTRAL,))
    return _dia(maior)


def resumo_do_espelho(con: sqlite3.Connection) -> dict:
    """Quantas ordens a cópia local tem, e de onde elas vieram. Só lê.

    **`retrato_do_acervo` OLHA SÓ O QUE VEIO DO E-OFÍCIO, e isso não é
    capricho de consulta.** É ele que diz onde começa o atraso a recuperar, e
    o `MAX(data_pedido)` da tabela inteira **deixa de servir na primeira
    leitura**: basta a Central mandar uma ordem pedida hoje para o máximo
    pular para hoje — e a posta em dia apareceria **concluída** com três anos
    e meio de buraco por baixo. O retrato do acervo, ao contrário, não se
    move: aquelas 50.054 linhas pararam em 19/03/2023 e param ali para
    sempre.
    """
    linha = banco(con).um(
        """SELECT COUNT(*) AS total,
                  COUNT(*) FILTER (WHERE ativa=1) AS ativas,
                  COUNT(*) FILTER (WHERE origem=%s) AS da_central,
                  MAX(data_pedido) AS ultimo_pedido,
                  MAX(CASE WHEN origem<>%s THEN data_pedido END) AS retrato_do_acervo
             FROM ri_cnib_ordens""",
        (ORIGEM_DA_CENTRAL, ORIGEM_DA_CENTRAL))
    return {"total": int(linha["total"]), "ativas": int(linha["ativas"]),
            "da_central": int(linha["da_central"]),
            "ultimo_pedido": linha["ultimo_pedido"],
            "retrato_do_acervo": retrato_do_acervo(con)}


def ultima_leitura(con: sqlite3.Connection) -> dict | None:
    """A última leitura **que a Central respondeu e a casa entendeu**.

    É ela que responde «até quando esta cópia vale» — e não o
    `MAX(data_pedido)`, que é a data do PEDIDO judicial e vem de 2012 numa
    ordem que a Central mandou hoje, quando o que se moveu foi o cancelamento.
    """
    return banco(con).um(
        """SELECT * FROM ri_cnib_leituras
            WHERE situacao = ANY(%s) AND terminada_em IS NOT NULL
              AND parou_no_teto=0
            ORDER BY ate DESC, id DESC LIMIT 1""",
        (sorted(SITUACOES_QUE_ANDAM),))


def data_da_base(con: sqlite3.Connection, *, hoje: date) -> str | None:
    """Até quando a cópia local responde. **É o que a ficha e a consulta mostram.**

    É a menor de duas datas: o fim da última leitura que trouxe ordem, e o dia
    da ordem mais nova da cópia (sem contar data no futuro, que é erro de
    dado).

    POR QUE AS DUAS (23/11/2026). Só a leitura não basta: a cópia parou em
    12/08/2026 e a ficha seguiu dizendo «até hoje», porque leitura sem ordem
    nenhuma movia a marca. Só a ordem mais nova também não basta, e o item 7
    do cabeçalho diz por quê: a janela filtra pela atividade, e o que chega
    pode ser cancelamento de ordem de 2012. Mas a ordem mais nova da tabela
    inteira não anda para trás quando entra ordem antiga, e o país pede
    centenas por dia. Se ela é de agosto, a cópia não sabe nada depois de
    agosto, diga a leitura o que disser.

    Sem leitura nenhuma, vale a ordem mais nova, que é o que a casa tem.
    """
    amanha = (hoje + timedelta(days=1)).isoformat()
    mais_nova = _dia(banco(con).valor(
        "SELECT MAX(data_pedido) AS d FROM ri_cnib_ordens WHERE data_pedido < %s",
        (amanha,)))
    ultima = ultima_leitura(con)
    lida = _dia(ultima["ate"]) if ultima else None
    datas = [d for d in (mais_nova, lida) if d]
    return min(datas) if datas else None


def leituras(con: sqlite3.Connection, limite: int = 30) -> list[dict]:
    """As últimas leituras, **inclusive as que deram errado**.

    As que deram errado ficam na lista de propósito: erro que some da tela é
    erro que ninguém conserta, e aqui ele é a diferença entre «a Central não
    tinha nada» e «eu não consegui falar com ela».
    """
    return banco(con).ler(
        "SELECT * FROM ri_cnib_leituras ORDER BY id DESC LIMIT %s",
        (int(limite),))


def _tentativa_de_hoje(con: sqlite3.Connection, hoje: date) -> dict | None:
    dia = hoje.isoformat()
    return banco(con).um(
        """SELECT situacao, terminada_em, falha_transitoria, mensagem
             FROM ri_cnib_leituras WHERE pedida_em >= %s AND pedida_em < %s
               AND ate >= %s ORDER BY id DESC LIMIT 1""", (dia, dia + "z", dia))


def ja_leu_hoje(con: sqlite3.Connection, *, hoje: date) -> bool:
    """Diz se já houve uma tentativa na janela do dia, inclusive malsucedida."""
    # A tela do reserva também usa esta leitura, mesmo antes de a nova
    # coluna chegar no esquema replicado.
    dia = hoje.isoformat()
    return banco(con).um(
        "SELECT 1 AS um FROM ri_cnib_leituras WHERE pedida_em >= %s AND pedida_em < %s "
        "AND ate >= %s LIMIT 1", (dia, dia + "z", dia)) is not None


def espera_da_rotina(con: sqlite3.Connection, *, agora: datetime) -> float | None:
    """Segundos até a próxima tentativa. None quando o dia não pede outra."""
    ultima = _tentativa_de_hoje(con, agora.date())
    if ultima is None:
        return 0
    if not ultima["terminada_em"]:
        # Uma leitura manual pode estar em andamento. Confira o resultado
        # depois, sem consumir outra página em paralelo.
        return INTERVALO_DE_RETENTATIVA.total_seconds()
    if ultima["situacao"] != ERRO:
        return None
    # As falhas de resolução que antecedem a coluna nova também podem ser retomadas.
    if not (ultima["falha_transitoria"] or "getaddrinfo failed" in (ultima["mensagem"] or "")):
        return None
    proxima = datetime.fromisoformat(ultima["terminada_em"]) + INTERVALO_DE_RETENTATIVA
    return max(0, (proxima - agora).total_seconds())


# ------------------------------------------------------------------ janelas


def janela_do_dia(con: sqlite3.Connection, *, hoje: date) -> tuple[str, str]:
    """De quando até quando ler hoje. **Sempre sobreposta ao que já foi lido.**

    Volta `MARGEM_EM_DIAS` em cima do fim da última leitura boa — porque o zero
    da Central não é prova de ausência, e porque a rotina só roda quando
    alguém abre o sistema.
    """
    ultima = ultima_leitura(con)
    if ultima is None:
        inicio = hoje - timedelta(days=PRIMEIRA_JANELA_EM_DIAS)
    else:
        try:
            inicio = date.fromisoformat(str(ultima["ate"])[:10]) - timedelta(days=MARGEM_EM_DIAS)
        except (TypeError, ValueError):
            inicio = hoje - timedelta(days=PRIMEIRA_JANELA_EM_DIAS)
    inicio = max(inicio, hoje - timedelta(days=MAIOR_JANELA_DO_DIA_EM_DIAS))
    inicio = min(inicio, hoje)
    return inicio.isoformat(), hoje.isoformat()


def _ultimo_dia_do_mes(quando: date) -> date:
    if quando.month == 12:
        return date(quando.year, 12, 31)
    return date(quando.year, quando.month + 1, 1) - timedelta(days=1)


def janelas_da_posta_em_dia(con: sqlite3.Connection, *, hoje: date) -> list[dict]:
    """Os pedaços da posta em dia, **um por mês**, do atraso até hoje.

    POR QUE EM PEDAÇOS, e não numa varredura só: a fila desta serventia tinha
    341.697 ordens em 18/09/2026, e a 500 por página isso é **684 páginas** —
    acima do freio de 200 do `cnib_api` (100.000 ordens), que existe para o
    servidor da serventia não varrer o país num pedido. Mês a mês cada pedaço
    cabe, cada um fica anotado, e quem estiver olhando vê andar.

    POR QUE PELO MÊS, e não por semana ou por trimestre: o mês é o pedaço que
    a tela consegue nomear («março de 2023») e que o oficial reconhece. Se
    algum mês estourar o teto, a leitura dele fica marcada `parou_no_teto` e
    aparece na tela — medir antes de quebrar em semanas seria inventar.

    DE ONDE ELA COMEÇA É O **RETRATO DO ACERVO**, e não o `MAX(data_pedido)`
    da tabela. A diferença aparece **na primeira leitura**: basta a Central
    mandar uma ordem pedida hoje para o máximo geral pular para hoje, e esta
    lista encolheria para um mês só — a posta em dia se daria por concluída
    com o buraco inteiro por baixo, sem ninguém ver. O retrato do acervo não
    se move.

    Devolve a lista inteira, com `feita` em cada um, para a tela mostrar o
    tamanho do que falta em vez de só o próximo passo.
    """
    bd = banco(con)
    resumo = resumo_do_espelho(con)    # `con`: o retrato pergunta o caminho do banco à ponte
    inicio_texto = _texto(resumo["retrato_do_acervo"])[:10]
    try:
        inicio = date.fromisoformat(inicio_texto)
    except ValueError:
        # Espelho vazio: não há atraso a recuperar, e a rotina do dia basta.
        return []

    # O MÊS INTEIRO DO ATRASO, e não o dia em que ele parou. Reler duas semanas
    # de março de 2023 custa uma página e fecha a fresta de quem tenha entrado
    # no dia 19 depois do retrato.
    passo = date(inicio.year, inicio.month, 1)
    fora: list[dict] = []
    while passo <= hoje:
        fim = min(_ultimo_dia_do_mes(passo), hoje)
        de, ate = passo.isoformat(), fim.isoformat()
        feita = bd.um(
            """SELECT 1 AS um FROM ri_cnib_leituras
                WHERE de<=%s AND ate>=%s AND situacao = ANY(%s)
                  AND parou_no_teto=0 AND terminada_em IS NOT NULL LIMIT 1""",
            (de, ate, sorted(SITUACOES_QUE_ANDAM))) is not None
        fora.append({"de": de, "ate": ate, "feita": feita,
                     "titulo": f"{passo.month:02d}/{passo.year}"})
        passo = fim + timedelta(days=1)
    return fora


# ------------------------------------------------------------------- a rede


def ler_da_central(de: str, ate: str, *, cpf_usuario: str,
                   ler: Callable[..., dict] | None = None) -> dict:
    """Pede a janela à Central. **Não recebe `con` e não toca no banco.**

    O `ler` existe para o teste trocar a rede — e é o único jeito honesto de
    testar isto sem inventar resposta: o que ele recebe nos testes é a
    transcrição dos brutos de 18/09/2026, em `tests/brutos_do_cnib.py`.

    **Não há parâmetro para consumir a fila.** Ver o item 1 do cabeçalho.
    """
    if not _texto(cpf_usuario):
        raise CnibAtualizadorError(
            "Falta o CPF de quem consulta o CNIB. Grave em Administrativo → "
            "Configurações antes de buscar ordens na Central.")
    chamar = ler or API.ordens_na_janela
    return chamar(de, ate, cpf_usuario=_texto(cpf_usuario), visualizadas=True)


# ---------------------------------------------------------------- a gravação


def _gravar_ordem(con: sqlite3.Connection, ordem: dict) -> str:
    """Uma ordem no espelho. Devolve `NOVA`, `MUDOU` ou `IGUAL`.

    **O CANCELAMENTO NÃO SE DESFAZ POR LINHA QUE NÃO FALA DELE.** A mesma
    janela traz a ordem e o cancelamento dela; se a ordem chegar depois, um
    `DO UPDATE` ingênuo gravaria `ativa=1` por cima. Daí o `COALESCE` nos dois
    campos do cancelamento e o `CASE` que só reativa quando nem o que chegou
    nem o que já estava tem cancelamento anotado.
    """
    protocolo = API.protocolo_da_ordem(ordem)
    if not protocolo:
        raise CnibAtualizadorError(
            "A Central mandou uma ordem sem protocolo. O protocolo é a "
            "identidade da ordem — sem ele não há como casar o cancelamento "
            "depois, e a linha não entra.")

    cancelamento = API.protocolo_do_cancelamento(ordem) or None
    bd = banco(con)
    antes = bd.um(
        "SELECT id, ativa FROM ri_cnib_ordens WHERE protocolo_cnib=%s",
        (protocolo,))

    bd.escrever(
        """INSERT INTO ri_cnib_ordens
              (protocolo_cnib, data_pedido, processo, instituicao, forum_vara,
               solicitante, cancelamento_protocolo, cancelamento_data, ativa,
               origem_chave, origem)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT(protocolo_cnib) DO UPDATE SET
               data_pedido=excluded.data_pedido,
               processo=excluded.processo,
               instituicao=excluded.instituicao,
               forum_vara=excluded.forum_vara,
               solicitante=excluded.solicitante,
               cancelamento_protocolo=COALESCE(excluded.cancelamento_protocolo,
                                               ri_cnib_ordens.cancelamento_protocolo),
               cancelamento_data=COALESCE(excluded.cancelamento_data,
                                          ri_cnib_ordens.cancelamento_data),
               ativa=CASE WHEN excluded.cancelamento_protocolo IS NOT NULL
                            OR ri_cnib_ordens.cancelamento_protocolo IS NOT NULL
                          THEN 0 ELSE 1 END,
               origem=excluded.origem""",
        (protocolo, _dia(ordem.get("datapedido")),
         _texto(ordem.get("numeroprocesso")) or None,
         _texto(ordem.get("nomeinstituicao")) or None,
         _texto(ordem.get("forumvara")) or None,
         _texto(ordem.get("usuario")) or None,
         cancelamento, _dia(ordem.get("cancelamentodata")),
         0 if cancelamento else 1, protocolo, ORIGEM_DA_CENTRAL))

    linha = bd.um(
        "SELECT id, ativa FROM ri_cnib_ordens WHERE protocolo_cnib=%s",
        (protocolo,))
    ordem_id = int(linha["id"])

    # AS PARTES DA CENTRAL SUBSTITUEM AS DO ESPELHO, e a razão é medida: o
    # espelho do E-Ofício guarda **uma** parte por ordem, e 40% das ordens têm
    # mais de uma. Somar em vez de substituir faria a mesma pessoa entrar de
    # novo a cada leitura — a fila repete linha entre páginas.
    partes = ordem.get("partes")
    if isinstance(partes, list) and partes:
        bd.escrever("DELETE FROM ri_cnib_pessoas WHERE ordem_id=%s", (ordem_id,))
        for p in partes:
            if not isinstance(p, dict):
                continue
            bd.escrever(
                """INSERT INTO ri_cnib_pessoas (ordem_id, nome, documento, origem_chave, nome_norm)
                   VALUES (%s,%s,%s,%s,%s)""",
                (ordem_id, _texto(p.get("nomerazao")) or None,
                 _texto(p.get("cpfcnpj")) or None, protocolo,
                 normalizar_busca(p.get("nomerazao")) or None))

    if antes is None:
        return "NOVA"
    if int(antes["ativa"]) == 1 and int(linha["ativa"]) == 0:
        return "CANCELOU"
    return "MUDOU"


def gravar(con: sqlite3.Connection, *, de: str, ate: str, leitura: dict,
           agora: str, usuario: int | None = None,
           automatica: bool = False) -> dict:
    """Escreve no espelho o que a Central respondeu, e anota a leitura.

    **Recebe `con` e não vai à rede** — a chamada já foi feita por
    `ler_da_central`, fora da transação. Quem chama abre um `db.transaction()`
    só aqui.

    Recusa a resposta que não entendeu: `forma_estranha` vira `RECUSADA`, sem
    gravar ordem nenhuma e sem mover a marca da janela. Anotar «nada mudou» em
    cima de uma resposta ilegível seria dizer que o espelho está em dia quando
    ninguém sabe se está.
    """
    referencia = retrato_do_acervo(con)
    bd = banco(con)
    if referencia:
        bd.escrever("INSERT INTO settings(key,value) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (CHAVE_DO_RETRATO, referencia))
    if leitura.get("forma_estranha"):
        anotar(bd, de=de, ate=ate, situacao=RECUSADA, agora=agora,
               usuario=usuario, automatica=automatica,
               mensagem=("A Central respondeu numa forma que este sistema não "
                         "conhece. Nada foi gravado, e a janela não andou. "
                         + _texto(leitura.get("mensagem"))).strip(),
               paginas=int(leitura.get("paginas") or 0))
        return {"situacao": RECUSADA, "lidas": 0, "novas": 0,
                "atualizadas": 0, "canceladas": 0}

    novas = atualizadas = canceladas = 0
    for ordem in leitura.get("ordens") or []:
        resultado = _gravar_ordem(bd, ordem)
        if resultado == "NOVA":
            novas += 1
        elif resultado == "CANCELOU":
            canceladas += 1
        else:
            atualizadas += 1

    lidas = int(leitura.get("lidas") or 0)
    situacao = VAZIA if (leitura.get("vazio") and not lidas) else OK
    anotar(bd, de=de, ate=ate, situacao=situacao, agora=agora,
           usuario=usuario, automatica=automatica,
           mensagem=_texto(leitura.get("mensagem")),
           lidas=lidas, novas=novas, atualizadas=atualizadas,
           canceladas=canceladas,
           paginas=int(leitura.get("paginas") or 0),
           parou_no_teto=bool(leitura.get("parou_no_teto")))
    return {"situacao": situacao, "lidas": lidas, "novas": novas,
            "atualizadas": atualizadas, "canceladas": canceladas,
            "parou_no_teto": bool(leitura.get("parou_no_teto"))}


# ------------------------------------------------------------------ a fila
#
# A LEITURA QUE CONSOME, e por que ela existe (23/11/2026). Desde 12/08/2026 a
# leitura por janela, com `ordens_visualizadas=True`, não traz ordem nova: 59
# leituras vazias seguidas desde 25/09. Tudo indica que `True` só devolve o
# que a serventia já visualizou, e que o que chegou depois está na fila. A
# Central não confirmou, e por isso esta leitura nasce **desligada**: só anda
# com `CHAVE_DA_FILA` em «1», que só o oficial liga, pela tela, depois de
# saber do ONR o que consumir a fila quer dizer para a serventia.
#
# O QUE MANDA NO DESENHO
#
# 1. **CADA PÁGINA FICA GUARDADA ANTES DE SE PEDIR A PRÓXIMA.** O que a Central
#    mandou sai da fila e não volta. A página vai primeiro para um arquivo na
#    pasta de dados, depois para o banco, numa transação só dela, e o arquivo
#    só se apaga quando o banco confirmou. Se o banco falhar, a rodada para ali,
#    o arquivo fica, e a rodada seguinte o grava **antes** de pedir mais.
# 2. **SEMPRE A PÁGINA 1.** Com `False` a página 1 já é a próxima da fila (ver
#    `cnib_api.TAMANHO_DA_PAGINA_DA_FILA`).
# 3. **SE A FILA NÃO ANDA, PARA.** Página cujas ordens já vieram todas nesta
#    rodada quer dizer que a Central não está consumindo como se mediu. Seguir
#    seria pedir a mesma coisa duzentas vezes.
# 4. **A REDE CONTINUA FORA DA TRANSAÇÃO** (item 6 do cabeçalho): cada pedido
#    sai sem conexão aberta, e cada gravação abre e fecha a sua.

CHAVE_DA_FILA = "cnib_leitura_da_fila"
PASTA_DA_GUARDA = "cnib_fila_guardada"

# Uma rodada por vez neste processo. Duas ao mesmo tempo não perderiam ordem
# (cada página se guarda), mas dobrariam o que se pede à Central sem ninguém
# ter pedido.
_UMA_RODADA = threading.Lock()


def fila_autorizada(con: sqlite3.Connection) -> bool:
    """O oficial autorizou ler a fila? **Padrão: não.**"""
    linha = banco(con).um("SELECT value FROM settings WHERE key=%s",
                          (CHAVE_DA_FILA,))
    return bool(linha) and _texto(linha["value"]) == "1"


def paginas_guardadas(pasta: Path) -> list[Path]:
    """As páginas que vieram da Central e ainda não entraram no banco."""
    if not pasta.is_dir():
        return []
    return sorted(pasta.glob("pagina-*.json"))


def _guardar_pagina(pasta: Path, nome: str, ordens: list) -> Path:
    """Escreve a página no disco **e espera o disco confirmar**."""
    pasta.mkdir(parents=True, exist_ok=True)
    destino = pasta / nome
    provisorio = destino.with_suffix(".parcial")
    with open(provisorio, "w", encoding="utf-8") as f:
        json.dump(ordens, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(provisorio, destino)
    return destino


def _gravar_pagina(con: sqlite3.Connection, ordens: list) -> dict:
    """Grava as ordens de uma página da fila. Devolve as contas.

    **Ordem sem protocolo não derruba a página.** Na janela ela recusa a leitura
    inteira, e a janela se relê. Aqui a página já saiu da fila: recusar tudo
    perderia as outras 199. A ordem sem protocolo fica contada e de fora.
    """
    contas = {"lidas": 0, "novas": 0, "atualizadas": 0, "canceladas": 0,
              "sem_protocolo": 0}
    for ordem in ordens:
        contas["lidas"] += 1
        if not isinstance(ordem, dict) or not API.protocolo_da_ordem(ordem):
            contas["sem_protocolo"] += 1
            continue
        resultado = _gravar_ordem(con, ordem)
        if resultado == "NOVA":
            contas["novas"] += 1
        elif resultado == "CANCELOU":
            contas["canceladas"] += 1
        else:
            contas["atualizadas"] += 1
    return contas


def _abrir_leitura(con, *, hoje: date, agora: str, usuario, automatica) -> int:
    """A linha da rodada, **sem `terminada_em`** até ela acabar."""
    dia = hoje.isoformat()
    novo = banco(con).escrever(
        """INSERT INTO ri_cnib_leituras
              (de, ate, pedida_em, situacao, mensagem, automatica, pedida_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (dia, dia, agora, PEDIDA, "Fila da serventia: lendo.",
         1 if automatica else 0, usuario))
    return int(novo[0]["id"])


def _somar(con, leitura_id: int, contas: dict) -> None:
    banco(con).escrever(
        """UPDATE ri_cnib_leituras
              SET lidas=lidas+%s, novas=novas+%s, atualizadas=atualizadas+%s,
                  canceladas=canceladas+%s, paginas=paginas+1
            WHERE id=%s""",
        (contas["lidas"], contas["novas"], contas["atualizadas"],
         contas["canceladas"], leitura_id))


def _fechar(db, leitura_id: int, *, situacao: str, mensagem: str,
            parou_no_teto: bool = False, falha_transitoria: bool = False) -> dict:
    with db.transaction() as con:
        bd = banco(con)
        bd.escrever(
            """UPDATE ri_cnib_leituras
                  SET situacao=%s, terminada_em=%s, mensagem=%s, parou_no_teto=%s,
                      falha_transitoria=%s
                WHERE id=%s""",
            (situacao, db.now(), mensagem, int(parou_no_teto), int(falha_transitoria), leitura_id))
        linha = bd.um("SELECT * FROM ri_cnib_leituras WHERE id=%s", (leitura_id,))
    return {"situacao": situacao, "mensagem": mensagem,
            "parou_no_teto": parou_no_teto,
            "falha_transitoria": falha_transitoria,
            **{k: int(linha[k]) for k in
               ("lidas", "novas", "atualizadas", "canceladas", "paginas")}}


def _regravar_guardadas(db, pasta: Path) -> int:
    """Grava as páginas que ficaram no disco numa rodada anterior.

    Levanta erro se alguma não entrar: com página guardada e não gravada, a
    rodada não pede mais nada à Central.
    """
    feitas = 0
    for arquivo in paginas_guardadas(pasta):
        try:
            ordens = json.loads(arquivo.read_text(encoding="utf-8"))
            with db.transaction() as con:
                _gravar_pagina(con, ordens if isinstance(ordens, list) else [])
        except Exception as erro:  # noqa: BLE001 — vira frase, e a rodada para
            raise CnibAtualizadorError(
                f"Há página da fila guardada em {arquivo} que não entrou no "
                f"banco ({erro}). Nada mais foi pedido à Central: essas ordens "
                "já saíram da fila e só existem nesse arquivo.") from None
        arquivo.unlink()
        feitas += 1
    return feitas


def ler_a_fila(db, *, hoje: date, pasta: Path, usuario: int | None = None,
               automatica: bool = False, pedir: Callable[..., dict] | None = None,
               maximo_de_paginas: int = API.MAXIMO_DE_PAGINAS_DA_FILA) -> dict:
    """Uma rodada da fila: pede, guarda, grava, e só então pede a próxima.

    `db` é o `Database` da casa (precisa de `connect`, `transaction` e `now`),
    porque a rodada alterna rede e banco muitas vezes. `pedir` existe para o
    teste trocar a rede, como o `ler` de `ler_da_central`.

    Devolve as contas da rodada, com `situacao`:
      `OK` quando veio ordem e a fila terminou, ou parou no teto
      (`parou_no_teto`, que não conta como base em dia);
      `VAZIA` quando a primeira página já veio sem nada;
      `ERRO` e `RECUSADA` quando parou no meio, com a frase do porquê.
    """
    with db.connect() as con:
        if not fila_autorizada(con):
            raise CnibAtualizadorError(
                "A leitura da fila está desligada. Ela tira da fila da "
                "serventia, na Central, o que vier, e não se desfaz; só o "
                "oficial liga, na tela do CNIB.")
        cpf = cpf_de_quem_consulta(con)
    if not cpf:
        raise CnibAtualizadorError(
            "Falta o CPF de quem consulta o CNIB. Grave em Administrativo → "
            "Configurações antes de ler a fila.")
    if not _UMA_RODADA.acquire(blocking=False):
        raise CnibAtualizadorError(
            "Já há uma leitura da fila em andamento. Espere ela terminar.")
    try:
        _regravar_guardadas(db, pasta)
        chamar = pedir or API.uma_pagina_da_fila
        with db.transaction() as con:
            referencia = retrato_do_acervo(con)
            if referencia:
                banco(con).escrever(
                    "INSERT INTO settings(key,value) VALUES (%s,%s) "
                    "ON CONFLICT DO NOTHING", (CHAVE_DO_RETRATO, referencia))
            leitura_id = _abrir_leitura(con, hoje=hoje, agora=db.now(),
                                        usuario=usuario, automatica=automatica)
        vistos: set[str] = set()
        sem_protocolo = 0
        restantes = None
        for numero in range(1, int(maximo_de_paginas) + 1):
            try:
                p = chamar(cpf_usuario=cpf)
            except API.CnibError as erro:
                return _fechar(db, leitura_id, situacao=ERRO,
                               mensagem=f"Fila da serventia, página {numero}: {erro}",
                               falha_transitoria=isinstance(erro, API.CnibFalhaTransitoria))
            if p.get("forma") == "outra":
                return _fechar(db, leitura_id, situacao=RECUSADA, mensagem=(
                    f"Fila da serventia, página {numero}: a Central respondeu "
                    "numa forma que este sistema não conhece. Parei. Se essa "
                    "resposta tirou ordens da fila, elas não vieram legíveis."))
            ordens = p.get("ordens") or []
            if not ordens:
                break
            restantes = p.get("restantes")
            arquivo = _guardar_pagina(pasta, f"pagina-{leitura_id:08d}-{numero:04d}.json",
                                      ordens)
            try:
                with db.transaction() as con:
                    contas = _gravar_pagina(con, ordens)
                    _somar(con, leitura_id, contas)
            except Exception as erro:  # noqa: BLE001 — vira frase, e a rodada para
                return _fechar(db, leitura_id, situacao=ERRO, mensagem=(
                    f"Fila da serventia, página {numero}: veio da Central e "
                    f"não entrou no banco ({erro}). Ficou guardada em {arquivo} "
                    "e entra na próxima rodada. Parei para não tirar mais "
                    "ordens da fila."))
            arquivo.unlink()
            sem_protocolo += contas["sem_protocolo"]
            protocolos = {API.protocolo_da_ordem(o) for o in ordens
                          if isinstance(o, dict)} - {""}
            if protocolos and protocolos <= vistos:
                return _fechar(db, leitura_id, situacao=ERRO, mensagem=(
                    f"Fila da serventia, página {numero}: a Central mandou de "
                    "novo as mesmas ordens. A fila não está andando como se "
                    "mediu em 18/09/2026, e parei. O que veio está gravado."))
            vistos |= protocolos
            if not p.get("paginacao", {}).get("tem_proxima_pagina"):
                break
        else:
            return _fechar(db, leitura_id, situacao=OK, parou_no_teto=True,
                           mensagem=_frase_da_fila(restantes, sem_protocolo,
                                                   teto=True))

        with db.connect() as con:
            lidas = int(banco(con).valor(
                "SELECT lidas FROM ri_cnib_leituras WHERE id=%s", (leitura_id,)) or 0)
        return _fechar(db, leitura_id, situacao=OK if lidas else VAZIA,
                       mensagem=_frase_da_fila(restantes, sem_protocolo))
    finally:
        _UMA_RODADA.release()


def _frase_da_fila(restantes, sem_protocolo: int, *, teto: bool = False) -> str:
    partes = ["Fila da serventia."]
    if teto:
        partes.append("Parou no teto de páginas da rodada; a próxima continua.")
    if restantes is not None:
        partes.append(f"A Central disse que restavam {restantes} ordens.")
    if sem_protocolo:
        partes.append(f"{sem_protocolo} ordens vieram sem protocolo e ficaram "
                      "de fora.")
    return " ".join(partes)


def anotar(con: sqlite3.Connection, *, de: str, ate: str, situacao: str,
           agora: str, usuario: int | None = None, automatica: bool = False,
           mensagem: str = "", lidas: int = 0, novas: int = 0,
           atualizadas: int = 0, canceladas: int = 0, paginas: int = 0,
           parou_no_teto: bool = False, falha_transitoria: bool = False) -> int:
    """Uma linha em `ri_cnib_leituras`. **Também para o que deu errado.**

    A rota chama isto direto quando a rede falhou: a tentativa que não chegou
    à Central precisa ficar escrita, senão amanhã ninguém sabe se a cópia está
    velha porque não há ordem nova ou porque faz uma semana que não se fala com
    a Central.
    """
    if situacao not in {PEDIDA, OK, VAZIA, RECUSADA, ERRO}:
        raise CnibAtualizadorError(f"Situação de leitura desconhecida: {situacao}")
    novo = banco(con).escrever(
        """INSERT INTO ri_cnib_leituras
              (de, ate, pedida_em, terminada_em, situacao, lidas, novas,
               atualizadas, canceladas, paginas, parou_no_teto, mensagem,
               automatica, pedida_por, falha_transitoria)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (de, ate, agora, agora, situacao, lidas, novas, atualizadas,
         canceladas, paginas, 1 if parou_no_teto else 0, mensagem or None,
         int(automatica), usuario, int(falha_transitoria)))
    return int(novo[0]["id"])
