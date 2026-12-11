"""As comunicações que o Registro Civil deve, num painel só.

    «o cartório está precisando do sistema pronto e amadurecido para o quanto
     antes» — o oficial, 29/08/2026

SÃO SETE LINHAS E TREZE DESTINOS, E O TREZE SE CONTA
    A linha do art. 226 sozinha vale por quatro — juiz eleitoral, Ministério da
    Economia, Receita Federal e Instituto de Identificação do MA —, porque as
    quatro saem no mesmo movimento e com o mesmo prazo. **O número não está
    escrito em lugar nenhum deste módulo: ele é a soma dos destinos de cada
    linha**, e há teste que a confere. Número escrito à mão envelhece na tarde em
    que se escreve — foi o que o menu já custou a este projeto.

POR QUE UM PAINEL, E NÃO SETE TELAS
    Elas já têm as suas telas — e é justamente esse o problema. **São treze
    destinos com cinco prazos diferentes**, de um dia útil a trimestral, e quem
    chega de manhã não vai abrir sete telas para saber se alguma venceu.
    Abriria uma, a que lembrasse; e a que se esquece é a que não tem trabalho
    para lembrá-la — a declaração de mês sem movimento, a relação da Junta
    Militar num mês em que não morreu ninguém.

    Este módulo **não faz nenhuma comunicação**. Ele pergunta a cada módulo
    quantas estão esperando e mostra todas lado a lado, com o artigo, o prazo
    e a sanção. Onde há trabalho, ele leva à tela que o faz.

O QUE ELE NÃO FAZ, E POR QUÊ
    **Não engole erro.** Se um módulo não souber responder, a linha diz «não deu
    para medir» e o erro aparece — nunca zero. `ajuda_projeto` já cometeu esse
    defeito: um `except Exception: return []` transformou uma função que não
    existia em «zero pendências», quando eram nove. **Zero medido e zero por
    engano são a mesma tela e coisas diferentes.**

    **Não marca nada como resolvido.** Resolver é o clique de quem fez.
"""
from __future__ import annotations

import sqlite3
from typing import Any, Callable


class ObrigacoesError(ValueError):
    """Erro de regra, com mensagem pronta para o balcao."""


# ------------------------------------------------------- as obrigações
#
# CADA UMA COM O ARTIGO E O PRAZO MEDIDOS, e a sancao onde ela existe. A ordem e
# a do APERTO: o de um dia util vem primeiro, o trimestral por ultimo — porque e
# nessa ordem que se decide o que fazer agora.
OBRIGACOES: tuple[dict, ...] = (
    {"chave": "SIRC",
     "destino": "SIRC / INSS",
     "o_que": "tudo — nascimento, natimorto, casamento, óbito, e ainda "
              "averbação, anotação e retificação",
     "artigo": "art. 225 do Código de Normas do TJMA",
     "prazo": "1 dia útil",
     "aperto": 1,
     "sancao": "art. 92 da Lei nº 8.212/1991 e ação regressiva do INSS, "
               "inclusive por informação inexata (§ 4º)",
     "destinos": 1,
     "tela": "rcpn_sirc",
     "modulo": "sirc_remessa"},
    {"chave": "FUNAI",
     "destino": "FUNAI",
     "o_que": "o assento de nascimento de pessoa indígena",
     "artigo": "art. 253, § 2º",
     "prazo": "imediatamente",
     "aperto": 2,
     "sancao": "",
     "destinos": 1,
     "tela": "rcpn_funai",
     "modulo": "rc_funai"},
    # A CARGA E A ANOTACAO SAO A MESMA LINHA porque saem pelo mesmo canal: o
    # art. 367 manda anotar «preferencialmente pela CRC», e o art. 243 manda que
    # toda comunicacao entre serventias va por ela. Duas linhas dariam a
    # impressao de dois destinos, e e um so.
    {"chave": "CRC",
     "destino": "CRC Nacional",
     "o_que": "a carga dos registros e as anotações a outras serventias",
     "artigo": "arts. 243 e 367",
     "prazo": "5 dias",
     "aperto": 3,
     "sancao": "",
     "destinos": 1,
     "tela": "rcpn_crc",
     "tambem": ("rcpn_anotacoes", "As anotações devidas"),
     "modulo": "crc_carga"},
    # A ALTERACAO DE PRENOME A PEDIDO — RC015, 06/12/2026. Das nove feitas na
    # casa, nenhuma das 45 comunicacoes devidas tinha rastro: o sistema nao
    # sabia que a averbacao era desse tipo e nao deixava nada pendente. QUATRO
    # DESTINOS (RG, CPF, titulo e passaporte); a publicacao e a anotacao saem
    # pela CRC, que ja esta contada acima, e por isso nao somam aqui.
    {"chave": "ALTERACAO_PRENOME",
     "destino": "órgão de identificação, Receita Federal, Justiça Eleitoral "
                "e Polícia Federal",
     "o_que": "a alteração de prenome a pedido (art. 56) e a de prenome e "
              "gênero, cada órgão com o seu registro de envio",
     "artigo": "LRP art. 56, § 3º; CNN arts. 184, 515-G, 515-Q e 522",
     "prazo": "5 dias (prazo da casa)",
     "aperto": 4,
     "sancao": "",
     "destinos": 4,
     "tela": "rcpn_alteracoes_prenome",
     "modulo": "rc_alteracao_prenome"},
    {"chave": "OBITO_MENSAL",
     "destino": "juiz eleitoral, Ministério da Economia, Receita Federal e "
                "Instituto de Identificação do MA",
     "o_que": "os óbitos do mês, cada destino com o seu filtro",
     "artigo": "art. 226",
     "prazo": "5º dia útil do mês seguinte",
     "aperto": 5,
     "sancao": "art. 293 do Código Eleitoral para o eleitoral; "
               "responsabilização do titular (§ 2º)",
     # QUATRO DESTINOS NUMA LINHA SO, porque saem no mesmo movimento e com o
     # mesmo prazo — mas cada um tem o SEU filtro, e os filtros sao da norma.
     "destinos": 4,
     "tela": "rcpn_comunicacoes",
     "modulo": "rc_comunicacoes"},
    {"chave": "JUNTA_MILITAR",
     "destino": "Junta de Serviço Militar",
     "o_que": "os óbitos de homens de 17 a 45 anos",
     "artigo": "Lei nº 4.375/1964",
     "prazo": "mensal",
     "aperto": 6,
     "sancao": "",
     "destinos": 1,
     "tela": "rcpn_comunicacoes",
     "modulo": "rc_comunicacoes"},
    {"chave": "IBGE",
     "destino": "IBGE",
     "o_que": "o mapa trimestral de nascimentos, casamentos e óbitos",
     "artigo": "art. 224",
     "prazo": "dia 8 de janeiro, abril, julho e outubro",
     "aperto": 7,
     "sancao": "multa de 1 a 5 salários mínimos, «sem prejuízo da ação penal»",
     "destinos": 1,
     # ESTA LINHA NAO SE MEDE POR CONTAGEM, E ISSO E UM BURACO DECLARADO.
     # As outras cinco contam o que espera porque cada ato pendente e uma
     # linha; a do IBGE e um mapa TRIMESTRAL, e saber se ele ja foi mandado
     # exige guardar o que saiu — coisa que este sistema **nao guarda**.
     #
     # Poderia sair daqui uma contagem de atos do trimestre, que teria cara de
     # medicao e responderia outra pergunta. Em vez disso a linha mostra o
     # **prazo** e diz, com todas as letras, que o envio nao e acompanhado.
     # Numero que responde a pergunta errada e pior que numero nenhum.
     # ESTA LINHA MOSTRA PRAZO **E** CONTAGEM, e e a unica assim.
     #
     # As outras cinco contam o que espera porque cada ato pendente e uma linha.
     # A do IBGE e um mapa TRIMESTRAL: ela conta **trimestres que deviam ter
     # sido entregues e nao foram**, e mostra tambem quando vence o proximo —
     # porque num prazo trimestral saber que faltam zero hoje nao diz quando
     # falta comecar a montar o de amanha.
     #
     # **ATE 30/08/2026 ELA SO MOSTRAVA O PRAZO**, e declarava o buraco: o
     # sistema montava o mapa e nao guardava o que saiu. `ib_entregas` fechou
     # isso, e o campo `buraco` saiu junto — **buraco fechado que continua
     # declarado e o carimbo que mente outra vez**.
     "mede": "PRAZO",
     "tela": "rcpn_ibge",
     "modulo": "ibge_geracao"},
)

# **A JUNTA MILITAR NAO ESTA NO CODIGO DE NORMAS**, e por isso quase se perdeu:
# quem le so o Codigo nao a encontra. Ela e da Lei 4.375/1964, e esta aqui para
# que ninguem precise se lembrar dela sozinho.
FORA_DO_CODIGO_DE_NORMAS = ("JUNTA_MILITAR",)

# O DIA DO MES EM QUE O IBGE VENCE, e os meses em que ele vence. Art. 224.
IBGE_DIA = 8
IBGE_MESES = (1, 4, 7, 10)


def quantos_destinos() -> int:
    """Quantos órgãos esperam papel desta casa. Só soma.

    **O NÚMERO NÃO ESTÁ ESCRITO EM LUGAR NENHUM**: ele é a soma dos destinos de
    cada linha. Escrevê-lo à mão faria o painel dizer «nove» no dia em que
    virassem dez — é o defeito do menu, e o do carimbo da versão que mentia.

    Escrevendo esta função eu me corrigi: o cabeçalho dizia sete linhas, e são
    seis. Foi a soma que respondeu, e não a minha contagem.
    """
    return sum(int(x.get("destinos", 0)) for x in OBRIGACOES)


def por_aperto() -> tuple[dict, ...]:
    """As obrigações do prazo mais curto para o mais longo. Só ordena.

    **É NESSA ORDEM QUE SE DECIDE O QUE FAZER AGORA**, e não na ordem em que os
    módulos foram escritos.
    """
    return tuple(sorted(OBRIGACOES, key=lambda x: x["aperto"]))


def _quantas(modulo: str, con: sqlite3.Connection) -> dict:
    """Quantas esperam naquele módulo — ou por que não deu para medir.

    **NÃO ENGOLE ERRO.** `ajuda_projeto` chamava uma função que não existia e um
    `except Exception: return []` transformava isso em «zero pendências», quando
    eram nove. Zero medido e zero por engano são a mesma tela e coisas
    diferentes: aqui, o que não se mediu volta com o motivo à vista.
    """
    import importlib
    try:
        alvo = importlib.import_module(modulo)
    except ImportError as erro:
        return {"quantas": None, "erro": f"o módulo {modulo} não carregou: {erro}"}
    for nome in ("quantas_pendentes", "pendentes", "pendentes_de_remessa",
                 "pendentes_de_carga"):
        funcao: Callable[..., Any] | None = getattr(alvo, nome, None)
        if funcao is None:
            continue
        try:
            resposta = funcao(con)
        except Exception as erro:            # noqa: BLE001 — o motivo vai à tela
            return {"quantas": None,
                    "erro": f"{modulo}.{nome} não respondeu: {erro}"}
        return {"quantas": resposta if isinstance(resposta, int)
                else len(resposta), "erro": ""}
    return {"quantas": None,
            "erro": f"o módulo {modulo} não tem por onde contar o que espera"}


def _divisao_de(modulo: str) -> Callable[[sqlite3.Connection], dict] | None:
    """Quem divide o número daquele módulo, ou `None`. Só escolhe.

    **ESCRITO PELO NOME, e não achado por `getattr`**: a chamada por texto não
    aparece no grafo de `tests/test_funcao_sem_tela.py`, e a função que o painel
    mostra passava por órfã. Módulo novo que dividir o número entra aqui.
    """
    if modulo == "rc_funai":
        import rc_funai
        return rc_funai.quantas_por_grupo
    return None


def _partes(modulo: str, con: sqlite3.Connection) -> dict:
    """A divisão do número, para o módulo que a tem. Não engole erro."""
    funcao = _divisao_de(modulo)
    if funcao is None:
        return {}
    try:
        return {"partes": funcao(con)}
    except Exception as erro:                # noqa: BLE001 — o motivo vai à tela
        return {"quantas": None,
                "erro": f"{modulo}.quantas_por_grupo não respondeu: {erro}"}


# ------------------------------------------------ a baixa sem protocolo
#
# O PROTOCOLO NÃO PASSOU A SER EXIGIDO ONDE ERA OPCIONAL — «pode seguir como
# está», o titular, 06/12/2026 (RC017) —, mas a baixa sem ele não some na
# multidão: o painel conta, linha por linha, quantas comunicações foram dadas
# por feitas sem protocolo nem resposta da Central, para a correição ver. Onde o
# protocolo já é obrigatório (SIRC, óbitos, anotações) a conta sai zero, e é
# medida do mesmo jeito: zero medido não é zero suposto.

#: chave da linha -> (tabela, condição da baixa sem protocolo)
BAIXA_SEM_PROTOCOLO: dict[str, tuple[str, str]] = {
    "SIRC": ("ge_envios",
             "central IN ('SIRC','SIRC_CANCELAMENTO','SIRC_SEM_MOVIMENTO') "
             "AND COALESCE(situacao,'') NOT IN ('DISPENSADO','REJEITADO') "
             "AND COALESCE(TRIM(protocolo),'') = ''"),
    "FUNAI": ("rc_funai",
              "situacao = 'ENVIADA' AND COALESCE(TRIM(protocolo),'') = ''"),
    # O LOTE DA CRC NÃO TEM PROTOCOLO: tem a resposta da Central (webservice) ou
    # a nota de quem confirmou o upload. Sem nenhuma das duas, não há prova.
    "CRC": ("rc_crc_lotes",
            "COALESCE(TRIM(resposta),'') = '' AND COALESCE(TRIM(nota),'') = ''"),
    "OBITO_MENSAL": ("rc_comunicacoes",
                     "situacao = 'ENVIADA' AND destino <> 'JUNTA_MILITAR' "
                     "AND COALESCE(TRIM(protocolo),'') = ''"),
    "JUNTA_MILITAR": ("rc_comunicacoes",
                      "situacao = 'ENVIADA' AND destino = 'JUNTA_MILITAR' "
                      "AND COALESCE(TRIM(protocolo),'') = ''"),
    "IBGE": ("ib_entregas",
             "enviada_em IS NOT NULL AND COALESCE(TRIM(protocolo),'') = ''"),
}


def _alteracoes_do_acervo(con: sqlite3.Connection, hoje: str) -> dict:
    """Quantas alterações sobre assento do acervo esperam o SIRC fora do arquivo
    do dia (RC017). Elas não entram na contagem do módulo do SIRC — a remessa
    ainda não as leva — e o painel as mostra à parte, com o que o gestor cobra.
    Não engole erro: o motivo vai à linha."""
    from datetime import date
    import gestor_conferencia as GC
    try:
        dia = date.fromisoformat(_texto(hoje)[:10])
        # A QUE ESPERA A INCLUSÃO (RC017-B): o assento que o SIRC ainda não tem
        # vai pela carga do acervo e não é cobrado como alteração — mas a conta
        # fica à vista, para não sumir calada.
        return {"alteracoes_do_acervo": len(GC.regra_sirc_alteracao_do_acervo(con, dia)),
                "esperam_inclusao": GC.alteracoes_esperando_inclusao(con)}
    except Exception as erro:                # noqa: BLE001 — o motivo vai à tela
        return {"alteracoes_do_acervo": None,
                "erro_alteracoes_do_acervo": f"não deu para medir: {erro}"}


def _meses_sem_movimento(con: sqlite3.Connection, hoje: str) -> dict:
    """Os meses sem registro nenhum cuja declaração ao SIRC (art. 225, § 3º)
    não foi registrada — a mesma conta da conferência (T069, 11/12/2026), com o
    prazo mais próximo e quantos já venceram. Não engole erro: o motivo vai à
    linha, e nunca zero."""
    from datetime import date
    import gestor_conferencia as GC
    try:
        dia = date.fromisoformat(_texto(hoje)[:10])
        achados = GC.regra_sirc_mes_sem_movimento(con, dia)
    except Exception as erro:                # noqa: BLE001 — o motivo vai à tela
        return {"meses_sem_movimento": None,
                "erro_meses_sem_movimento": f"não deu para medir: {erro}"}
    return {"meses_sem_movimento": len(achados),
            "meses_sem_movimento_vencidos": sum(
                1 for a in achados if a["gravidade"] == "VENCIDO"),
            "meses_sem_movimento_lista": [
                {"competencia": a["chave"].split(":", 1)[1], "prazo": a["prazo"],
                 "gravidade": a["gravidade"]} for a in achados]}


def baixas_sem_protocolo(con: sqlite3.Connection, chave: str) -> int:
    """Quantas comunicações daquela linha foram dadas por feitas sem protocolo.

    Só lê. Tabela que não existe não tem baixa nenhuma: zero. A linha sem
    medida própria (nova, de outro módulo) também sai zero."""
    from bd_nativo import banco
    if chave not in BAIXA_SEM_PROTOCOLO:
        return 0
    tabela, condicao = BAIXA_SEM_PROTOCOLO[chave]
    bd = banco(con)
    if not bd.tem_tabela(tabela):
        return 0
    return int(bd.valor(f"SELECT COUNT(*) FROM {tabela} WHERE {condicao}") or 0)


def painel(con: sqlite3.Connection, *, hoje: str = "") -> list[dict]:
    """As linhas, do prazo mais curto ao mais longo, com o que espera.

    SÓ LÊ, e **não faz comunicação nenhuma**: pergunta a cada módulo quantas
    estão esperando. Onde há trabalho, a linha leva à tela que o faz.
    """
    saida = []
    for o in por_aperto():
        linha = dict(o)
        linha.update(_quantas(o["modulo"], con))
        if not linha.get("erro"):
            linha.update(_partes(o["modulo"], con))
        if o.get("mede") == "PRAZO" and hoje:
            # O PRAZO VEM POR CIMA DA CONTAGEM, e nao no lugar dela: as duas
            # respondem perguntas diferentes — quantos trimestres estao em
            # atraso, e quando vence o proximo.
            linha.update(ibge_vence_em(hoje))
        linha["fora_do_codigo"] = o["chave"] in FORA_DO_CODIGO_DE_NORMAS
        if o["chave"] == "SIRC" and hoje:
            linha.update(_alteracoes_do_acervo(con, hoje))
            # O MÊS SEM MOVIMENTO (art. 225, § 3º) mora na linha do SIRC: o
            # destino é o mesmo, e uma linha nova contaria um destino a mais.
            linha.update(_meses_sem_movimento(con, hoje))
        try:
            linha["sem_protocolo"] = baixas_sem_protocolo(con, o["chave"])
        except Exception as erro:            # noqa: BLE001 — o motivo vai à tela
            linha["sem_protocolo"] = None
            linha["erro_sem_protocolo"] = f"não deu para contar a baixa sem protocolo: {erro}"
        saida.append(linha)
    return saida


def ibge_vence_em(hoje: str) -> dict:
    """Quando vence o mapa do IBGE, e se já passou. Só calcula.

    **O IBGE É O ÚNICO COM MULTA EM DINHEIRO** — de 1 a 5 salários mínimos, «sem
    prejuízo da ação penal» (art. 224) — e era o único cujo prazo o sistema não
    conhecia: `ibge_geracao` monta o mapa e não sabia que existia um dia 8.
    """
    from datetime import date
    bruto = _texto(hoje)[:10]
    if len(bruto) != 10 or bruto[4] != "-" or bruto[7] != "-":
        raise ObrigacoesError("Diga a data de hoje no formato AAAA-MM-DD.")
    try:
        agora = date(int(bruto[:4]), int(bruto[5:7]), int(bruto[8:10]))
    except ValueError as erro:
        raise ObrigacoesError(f"Essa data não existe: {bruto}.") from erro
    for ano in (agora.year, agora.year + 1):
        for mes in IBGE_MESES:
            venc = date(ano, mes, IBGE_DIA)
            if venc >= agora:
                # O TRIMESTRE QUE VENCE NAO E O TRIMESTRE QUE SE REPORTA. O dia
                # 8 de outubro entrega julho, agosto e setembro — o trimestre
                # **anterior**. Rotular o vencimento com o trimestre em que ele
                # cai poria o arquivo com o periodo errado numa obrigacao que
                # tem multa em dinheiro.
                trimestre = IBGE_MESES.index(mes)          # 0=jan, 1=abr, ...
                reportado = trimestre or 4                 # jan reporta o 4o
                ano_reportado = ano - 1 if mes == 1 else ano
                return {"vence_em": venc.isoformat(),
                        "faltam": (venc - agora).days,
                        "trimestre_reportado": reportado,
                        "ano_reportado": ano_reportado,
                        "meses_reportados": _meses_do_trimestre(reportado)}
    raise ObrigacoesError("Não deu para achar o próximo vencimento do IBGE.")


def _texto(v: Any) -> str:
    """O valor como texto, e vazio quando não há. Nunca `str(v or "")`."""
    if v is None:
        return ""
    return str(v).strip()


def _meses_do_trimestre(trimestre: int) -> tuple[int, int, int]:
    """Os três meses que aquele trimestre cobre. Só calcula."""
    primeiro = (trimestre - 1) * 3 + 1
    return (primeiro, primeiro + 1, primeiro + 2)
