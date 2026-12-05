"""OS CANCELAMENTOS E AS AUTORIZAÇÕES DA CRA SEM ESPERAR O CLIQUE — PR012, fase 2 (PR6), 04/12/2026.

POR QUE EXISTE
    Os pedidos da CRA só entram quando alguém clica «Trazer da CRA» no dia
    (`protesto_cra_pedidos.trazer_do_dia`). Medido na produção em 04/12/2026:
    em 19, 21 e 23/11 ninguém trouxe nada. As desistências (DP) já têm rotina
    própria (`protesto_desistencia_rotina`, T040), porque travam a intimação e
    o protesto. Esta faz o mesmo para o que sobrou: os pedidos de
    CANCELAMENTO (CP) e as AUTORIZAÇÕES de cancelamento (AC).

O QUE ELA FAZ, DUAS VEZES POR DIA ÚTIL (09:30 e 14:30)
    Com «pode agir»: traz CP e depois AC, cada um pelo MESMO caminho do clique
    (`protesto_cra_pedidos.trazer_pedidos`, o mesmo `_uma`), com as regras de
    lá e da rotina das desistências:
      - o bruto se GRAVA antes de qualquer leitura;
      - UMA chamada por operação na rodada, que não se repete sozinha;
      - UMA CHAMADA POR VEZ, também entre a rotina e o clique: a rotina pega
        a vez da operação antes de conferir as consultas abertas; com a vez
        de outro, não chama aquela operação;
      - NUNCA SE REPETE DEPOIS DE FALHA INCERTA: com consulta daquele tipo
        pedindo conferência no portal, não chama aquela operação — ERRO, e a
        pendência fica em «Pedidos da CRA».
    Sem «pode agir» (é como nasce): não chama a CRA. Diz se alguém trouxe hoje
    e quantos pedidos estão abertos.

    `Cancelamento` e `Autorizacao` estão em `cra21_api.OPERACOES_QUE_ESCREVEM`:
    baixar pode marcar o arquivo como baixado do lado de lá. Por isso a
    chamada só sai com «pode agir», ligado pelo titular.

O QUE ELA NÃO FAZ
    Não cancela, não sela e não cobra: o cancelamento sai na ficha, com o caixa
    (a AC espera o devedor pagar). Os pedidos que entram aparecem em Protesto →
    Pedidos da CRA, como pelo clique. A rodada só acende (AVISO) quando entrou
    pedido NOVO: os abertos antigos ficam no relato, sem alarme a cada rodada.

O RELATO FALA EM NÚMEROS: tipo, títulos, pendentes, id da consulta.
"""
from __future__ import annotations

from typing import Any

import protesto_cra_pedidos as PCP
import protesto_desistencia_rotina as PDR
from bd_nativo import banco

CODIGO = "PROTESTO_CANCELAMENTOS_CRA"
HORARIOS = ["09:30", "14:30"]
#: Os tipos que a rotina traz, nesta ordem.
TIPOS = ("CP", "AC")
#: Quem aparece como `pedida_por` da consulta que a rotina fez.
QUEM = "automação (rotina dos cancelamentos)"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — cancelamentos e autorizações da CRA"

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "CRA — cancelamentos (CP) e autorizações (AC), sem esperar o clique",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_pedidos_rotina.rodar",
     # Duas chamadas de até 180 s cada (`cra21_api.PRAZO_PADRAO`): a rodada
     # tem de durar mais que as duas, senão a central a mataria no meio da rede.
     "timeout_s": 420,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": HORARIOS},
     "descricao": (
         "Às 09:30 e 14:30 (proposta; mude na agenda): com «pode agir», traz da "
         "CRA os pedidos de cancelamento (CP) e as autorizações de cancelamento "
         "(AC), pelo mesmo caminho do clique do dia — o arquivo se grava antes de "
         "ler, uma chamada por operação, e depois de falha incerta não chama de "
         "novo até alguém conferir no portal. Não cancela nada: o ato sai na "
         "ficha, com o caixa. As desistências têm rotina própria. Sem «pode "
         "agir», não chama a CRA: só conta.")},
)

#: Os pedidos que estas duas operações trazem: a autorização vira AC (título
#: protestado) ou AD (autorização de desistência, título ainda não protestado),
#: conforme `protesto_cra_pedidos._tipo_da_autorizacao`.
TIPOS_DE_PEDIDO = {"CP": "cancelamento(s)", "AC": "autorização(ões) de cancelamento",
                   "AD": "autorização(ões) de desistência"}


def _porta(ctx):
    """A porta da CRA para a rotina: só `cancelamentos` e `autorizacoes`, em
    produção, como `cra21_web._trazer` chama no clique."""
    import centrais_cred as CRED
    import cra21_api as CRA
    pasta = getattr(ctx, "pasta_dados", None)

    def trazer(o_que: str, nome: str, com_imagem: bool) -> str:
        if o_que == "cancelamentos":
            return CRA.cancelamentos(nome, CRED.PRODUCAO, com_imagem=com_imagem,
                                     pasta=pasta)
        if o_que == "autorizacoes":
            return CRA.autorizacoes(nome, CRED.PRODUCAO, com_imagem=com_imagem,
                                    pasta=pasta)
        raise CRA.CraError("A rotina dos cancelamentos só traz CP e AC.")
    return trazer


def _auditar(ctx, acao: str, tabela: str, chave: Any, detalhes: dict) -> None:
    """A consulta da rotina entra em `audit_logs`, como a do clique. O robô diz
    quem é e a mando de quem age."""
    log = getattr(ctx.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    processo = getattr(ctx, "processo", None) or {}
    mandante = (str(processo.get("alterado_por") or processo.get("criado_por")
                    or "").strip() or IDR.PELO_RESPONSAVEL)
    log(None, "automação", acao, tabela, chave, {**detalhes, "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=mandante)


def _consultar(ctx, tipo: str) -> dict:
    """Uma operação, se cabe. Devolve `{"linha"}`, `{"travadas"}` ou `{"vez"}`.

    A VEZ VEM PRIMEIRO, como na rotina das desistências: com ela na mão, a
    conferência das consultas abertas e a chamada são uma coisa só.
    """
    agora = ctx.agora.isoformat(timespec="seconds")
    with PCP.vez_de_chamar(PDR._transacao(ctx), PCP.OPERACAO_DO_TIPO[tipo],
                           quem=QUEM, agora=agora) as vez:
        if not vez["pegou"]:
            return {"vez": vez}
        with ctx.db.connect() as con:
            travadas = PCP.consultas_que_pedem_acao(con, tipo)
        if travadas:
            return {"travadas": travadas}
        linha = PCP.trazer_pedidos(
            PDR._transacao(ctx), _porta(ctx), tipo, dia=ctx.agora.date(),
            agora=agora, usuario=QUEM, pasta_reserva=PDR._pasta_dos_arquivos(ctx),
            vez=vez)
    detalhe = {"o_que": linha["o_que"], "nome": linha["nome"],
               "tamanho": linha["tamanho"], "resultado": linha["resultado"],
               "codigo": linha["codigo"], "titulos": linha["titulos"],
               "pendentes": linha["pendentes"]}
    if linha["resultado"] == PCP.FALHA:
        _auditar(ctx, "cra_baixar_falha", "pt_cra_consultas", linha["consulta_id"],
                 {**detalhe, "incerta": linha["incerta"],
                  "erro": str(linha["mensagem"])[:300]})
    else:
        _auditar(ctx, "cra_baixar", "pt_cra_consultas", linha["consulta_id"], detalhe)
    return {"linha": linha}


def _abertos(con) -> dict[str, int]:
    bd = banco(con)
    if not bd.tem_tabela("pt_cra_pedidos"):
        return {}
    return {r["tipo"]: int(r["n"]) for r in bd.ler(
        f"""SELECT tipo, COUNT(*) AS n FROM pt_cra_pedidos
             WHERE tipo IN ({','.join(['%s'] * len(TIPOS_DE_PEDIDO))})
               AND estado IN ({','.join(['%s'] * len(PCP.ESTADOS_ABERTOS))})
             GROUP BY tipo""", (*TIPOS_DE_PEDIDO, *PCP.ESTADOS_ABERTOS))}


def _br(iso: Any) -> str:
    s = str(iso or "")
    return f"{s[8:10]}/{s[5:7]} às {s[11:16]}" if len(s) >= 16 else s[:10]


def rodar(ctx) -> dict:
    """O processo `PROTESTO_CANCELAMENTOS_CRA` — o contrato de
    `automacao_processos`: situação, relato, achados e ações."""
    import automacao_schema as SCH
    pode_agir = PDR._pode_agir(ctx)
    util = PDR._dia_util(ctx)
    resultados: dict[str, dict] = {}
    sem_credencial = False
    if pode_agir and util:
        if not PDR._tem_credencial(ctx):
            sem_credencial = True
        else:
            for tipo in TIPOS:
                try:
                    resultados[tipo] = _consultar(ctx, tipo)
                except Exception as erro:  # noqa: BLE001 — sem a vez, não chama
                    resultados[tipo] = {"erro": f"{type(erro).__name__}: {erro}"}

    hoje = ctx.agora.date().isoformat()
    with ctx.db.connect() as con:
        abertos = _abertos(con)
        de_hoje = [c for c in PCP.consultas_do_dia(con, hoje) if c.get("tipo") in TIPOS]

    acoes, frases, erros, avisos = [], [], [], []
    for tipo in TIPOS:
        r = resultados.get(tipo)
        if r is None:
            continue
        nome = {"CP": "Cancelamentos", "AC": "Autorizações"}[tipo]
        if "erro" in r:
            erros.append(f"{nome}: não deu para pegar a vez de chamar a CRA ({r['erro']}); "
                         "a rotina não chamou")
        elif "vez" in r:
            avisos.append(f"{nome}: {PCP.frase_da_vez_tomada(r['vez'])}")
        elif "travadas" in r:
            c = r["travadas"][0]
            porque = ("falhou sem saber se a CRA marcou o arquivo como baixado"
                      if c.get("resultado") == PCP.FALHA
                      else "trouxe um arquivo que ficou guardado e não foi lido")
            erros.append(f"{nome}: a consulta de {_br(c.get('pedida_em'))} {porque}; a "
                         "rotina não chama a CRA de novo enquanto isso não for "
                         "conferido no portal e registrado em Protesto → Pedidos da CRA")
        else:
            linha = r["linha"]
            acoes.append({"acao": f"consultou {linha['o_que']} da CRA",
                          "tipo": tipo, "consulta": linha["consulta_id"],
                          "resultado": linha["resultado"], "titulos": linha["titulos"],
                          "pendentes": linha["pendentes"]})
            texto = str(linha["frase"]).rstrip(". ")
            if linha["resultado"] in (PCP.FALHA, PCP.NAO_LIDO):
                erros.append(texto)
            elif linha["resultado"] == PCP.AVISO or linha["pendentes"] or linha.get("aguardando"):
                avisos.append(texto)
            else:
                frases.append(texto)

    achados = [{"abertos": abertos, "consultas_de_hoje": len(de_hoje),
                "ultima_consulta": de_hoje[-1]["pedida_em"] if de_hoje else None,
                "pode_agir": pode_agir, "dia_util": util}]
    em_aberto = ""
    if abertos:
        em_aberto = (" Em aberto em Protesto → Pedidos da CRA: "
                     + ", ".join(f"{abertos[t]} {nome}" for t, nome in
                                 TIPOS_DE_PEDIDO.items() if abertos.get(t)) + ".")

    def _r(situacao: str, texto: str, **extra) -> dict:
        return {"situacao": situacao, "relato": (texto + em_aberto).strip()[:3500],
                "achados": achados, "acoes": acoes, **extra}

    if sem_credencial:
        return _r(SCH.AVISO, "A credencial da CRA não está cadastrada — a rotina não "
                  "tem como trazer os cancelamentos. Cadastre-a em Administrativo → "
                  "Configurações → Centrais.", erro="credencial não cadastrada")
    if resultados:
        texto = " ".join(x.rstrip(". ") + "." for x in (*erros, *avisos, *frases))
        if erros:
            return _r(SCH.ERRO, texto, erro=erros[0][:500])
        return _r(SCH.AVISO if avisos else SCH.OK, texto)
    if not util:
        return _r(SCH.OK, f"Hoje ({ctx.agora:%d/%m/%Y}) não é dia útil: a CRA não foi "
                  "consultada.")
    ultima = (f"a última consulta de cancelamentos hoje foi às "
              f"{str(de_hoje[-1]['pedida_em'])[11:16]}" if de_hoje
              else "ninguém trouxe os cancelamentos e as autorizações da CRA hoje")
    return _r(SCH.OK if de_hoje else SCH.AVISO,
              f"«Pode agir» desligado: a rotina não consultou a CRA — {ultima}. "
              "Traga em Protesto → O dia da CRA.")
