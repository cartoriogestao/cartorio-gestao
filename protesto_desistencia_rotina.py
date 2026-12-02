"""A ROTINA DAS DESISTÊNCIAS — o DP da CRA entra sem depender do clique (T040).

O FURO (medido em 02/12/2026, PR013)
    Os pedidos de desistência (DP) da CRA só entravam no sistema quando alguém
    clicava no «Trazer da CRA» do dia (`protesto_cra_pedidos.trazer_do_dia`).
    A rotina `PROTESTO_CRA` (`automacao_processos.verificar_cra`) não baixa
    DP: só confere se alguém consultou. Dia sem clique é DP invisível — e o
    título de que o credor desistiu podia ser intimado ou protestado.

O QUE ELA FAZ, VÁRIAS VEZES POR DIA ÚTIL (09:00, 11:00, 13:30 e 16:00)
    Com «pode agir»: traz SÓ as desistências, pelo MESMO caminho do clique
    (`protesto_cra_pedidos.trazer_desistencias`, que é a linha DP de
    `CONSULTAS` passada ao mesmo `_uma`). As regras são as do módulo:
      - o bruto se GRAVA antes de qualquer leitura (`pt_cra_consultas`);
      - UMA chamada por rodada, e a rodada não se repete sozinha
        (`max_tentativas` 1, o padrão da central);
      - UMA CHAMADA POR VEZ, TAMBÉM ENTRE A ROTINA E O CLIQUE (ajustes de
        02/12/2026): a rotina pega a vez da operação `Desistencia`
        (`protesto_cra_pedidos.vez_de_chamar`) ANTES de conferir as
        consultas abertas, e só a solta depois de gravar o que veio. Se o
        clique do dia (ou outra rodada) está com a vez, ela NÃO chama — é
        AVISO, e o que a outra consulta trouxer ela vê na rodada seguinte;
      - NUNCA SE REPETE DEPOIS DE FALHA INCERTA: enquanto houver consulta de
        DP que falhou sem saber se a CRA marcou o arquivo como baixado (ou
        arquivo que veio e não se leu), a rotina NÃO chama a CRA — é ERRO, e
        a pendência fica em «Pedidos da CRA» até alguém conferir no portal e
        registrar.
    Sem «pode agir» (é como ela nasce): NÃO chama a CRA. Diz se alguém trouxe
    as desistências hoje e quantas estão pendentes — e avisa.

    `Desistencia` está em `cra21_api.OPERACOES_QUE_ESCREVEM`: baixar pode
    marcar o arquivo como baixado do lado de lá. É por isso que a chamada só
    sai com «pode agir», ligado pelo oficial.

O AVISO NA HORA
    Cada desistência pendente NOVA (da CRA, venha do clique ou da rotina, ou
    registrada na ficha) abre uma tarefa do setor PROTESTO para o responsável
    — o mesmo `db.create_task` que o resto do Protesto usa, que não duplica a
    tarefa igual aberta. A tarefa fecha sozinha na rodada seguinte ao fim da
    pendência (aplicada, tratada ou recusada). A rodada com pendência é AVISO,
    e a central acende o painel e a tarefa do processo pela regra de sempre.

O QUE ELA NÃO FAZ
    Não aplica a desistência, não sela e não cobra: o ato e o selo saem na
    ficha, depois do pagamento no caixa. Não traz cancelamento nem
    autorização (CP, AC): eles não travam a intimação nem o protesto, e
    continuam no clique do dia.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any

from bd_nativo import banco
import protesto as PT
import protesto_cra_pedidos as PCP

CODIGO = "PROTESTO_DESISTENCIAS_CRA"
HORARIOS = ["09:00", "11:00", "13:30", "16:00"]
#: Quem aparece como `pedida_por` da consulta que a rotina fez.
QUEM = "automação (rotina das desistências)"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — desistências da CRA"
#: A origem da tarefa que avisa o Protesto — uma por desistência pendente.
TAREFA = "PT_DESISTENCIA_PENDENTE"

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "CRA — as desistências do dia (DP), sem esperar o clique",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_desistencia_rotina.rodar",
     # O prazo da chamada à CRA é de 180 s (`cra21_api.PRAZO_PADRAO`): a
     # rodada tem de durar mais que ela, senão a central a mataria no meio da
     # rede — e aí nem a falha incerta ficaria registrada.
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": HORARIOS},
     "parametros": {"responsavel_setor": "PROTESTO"},
     "descricao": (
         "Às 09:00, 11:00, 13:30 e 16:00 (proposta; mude na agenda): com "
         "«pode agir», traz da CRA os pedidos de desistência (DP), pelo mesmo "
         "caminho do clique do dia — o arquivo se grava antes de ler, uma "
         "chamada por rodada, e depois de falha incerta não chama de novo até "
         "alguém conferir no portal. Desistência pendente nova abre tarefa do "
         "Protesto na hora. Não aplica nada: a desistência se efetiva na "
         "ficha, com o caixa. Sem «pode agir», não chama a CRA: só avisa.")},
)


# ------------------------------------------------------------ as portas


def _pode_agir(ctx) -> bool:
    return bool((getattr(ctx, "processo", None) or {}).get("pode_agir"))


def _dia_util(ctx) -> bool:
    from ri_schema import eh_dia_util
    try:
        feriados = ctx.feriados()
    except Exception:  # noqa: BLE001 — sem a lista local, valem os nacionais
        feriados = set()
    return eh_dia_util(ctx.agora.date(), feriados)


def _tem_credencial(ctx) -> bool:
    import centrais_cred as CRED
    return CRED.tem(CRED.CRA, CRED.PRODUCAO, getattr(ctx, "pasta_dados", None))


def _porta(ctx):
    """A porta da CRA para a rotina: só `desistencias`, em produção, com a
    pasta das credenciais da central. É a mesma operação que
    `cra21_web._trazer` chama no clique (`CRA.desistencias`)."""
    import centrais_cred as CRED
    import cra21_api as CRA
    pasta = getattr(ctx, "pasta_dados", None)

    def trazer(o_que: str, nome: str, com_imagem: bool) -> str:
        if o_que != "desistencias":
            raise CRA.CraError("A rotina das desistências só traz desistências.")
        return CRA.desistencias(nome, CRED.PRODUCAO, pasta=pasta)
    return trazer


def _transacao(ctx):
    @contextmanager
    def _t():
        with ctx.db.transaction() as con:
            yield con
    return _t


def _pasta_dos_arquivos(ctx) -> Path | None:
    """Onde o bruto vai se o banco recusar — a regra de `app.archive_root`,
    a mesma de `automacao_processos._remessas_baixadas`."""
    try:
        import modo_reserva as MRES
        if MRES.ativo():
            return MRES.raiz_dos_arquivos()
        configurada = str(ctx.setting("archive_root", "") or "").strip()
        if configurada:
            return Path(configurada).expanduser()
    except Exception:  # noqa: BLE001 — sem configuração, a pasta de dados
        pass
    pasta = getattr(ctx, "pasta_dados", None)
    return Path(pasta) / "arquivos" if pasta else None


def _auditar(ctx, acao: str, tabela: str, chave: Any, detalhes: dict) -> None:
    """A consulta da rotina entra em `audit_logs`, como a do clique — é o que
    o roteiro do Protesto lê para saber que a consulta foi feita. O robô diz
    quem é e a mando de quem age."""
    log = getattr(ctx.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    processo = getattr(ctx, "processo", None) or {}
    mandante = (str(processo.get("alterado_por") or processo.get("criado_por")
                    or "").strip() or IDR.PELO_RESPONSAVEL)
    try:
        log(None, "automação", acao, tabela, chave, detalhes, agente=AGENTE,
            a_mando_de=mandante)
    except TypeError:
        log(None, "automação", acao, tabela, chave, detalhes)


def _br(iso: Any) -> str:
    s = str(iso or "")
    return f"{s[8:10]}/{s[5:7]} às {s[11:16]}" if len(s) >= 16 else s[:10]


# ------------------------------------------------------- o aviso na hora


def _chave(d: dict) -> str:
    return f"{d['tabela']}:{int(d['pedido_id'])}"


def _tarefa(d: dict, titulo: dict, *, hoje: str, dono: int | None) -> dict:
    numero = titulo.get("numero_titulo") or d["titulo_id"]
    return {
        "source_type": TAREFA, "source_ref": _chave(d),
        "title": f"[Protesto] Desistência pendente — título {numero}"[:200],
        "description": (
            f"O título {numero} (protocolo {titulo.get('protocolo') or '—'}, "
            f"situação {titulo.get('situacao') or '—'}) {PT.FRASE_NAO_SE_INTIMA}"
            f" nem se protesta — {d['descricao']}. Aplique a desistência na "
            f"ficha do título, com o caixa aberto, ou registre ali por que ela "
            f"não se aplica. Esta tarefa fecha sozinha quando a pendência "
            f"acabar."),
        "sector": "PROTESTO", "system_name": "Protesto", "priority": "ALTA",
        "status": "ABERTA", "start_date": hoje, "due_date": hoje,
        "assigned_user_id": dono, "evidence_required": 0}


def _dono(con, ctx) -> int | None:
    import automacao_avisos as AV
    try:
        return AV.responsavel(con, getattr(ctx, "processo", None) or {})
    except Exception:  # noqa: BLE001 — sem responsável, a tarefa fica no setor
        return None


def _avisar_as_novas(ctx, pendentes: dict[int, dict], vistas: set[str]
                     ) -> list[dict]:
    """Uma tarefa por desistência pendente que a rodada anterior não viu."""
    criar = getattr(ctx.db, "create_task", None)
    novas = [x for d in pendentes.values() for x in d["todas"]
             if _chave(x) not in vistas]
    if not novas or criar is None:
        return []
    with ctx.db.connect() as con:
        bd = banco(con)
        dono = _dono(con, ctx)
        titulos = {int(t["id"]): dict(t) for t in bd.ler(
            f"""SELECT id, numero_titulo, protocolo, situacao FROM pt_titulos
                 WHERE id IN ({','.join(['%s'] * len(novas))})""",
            [int(x["titulo_id"]) for x in novas])}
    feitas = []
    for x in novas:
        tarefa_id = criar(_tarefa(x, titulos.get(int(x["titulo_id"]), {}),
                                  hoje=ctx.agora.date().isoformat(), dono=dono),
                          None)
        feitas.append({"acao": "abriu tarefa do Protesto", "tarefa": tarefa_id,
                       "titulo_id": int(x["titulo_id"]), "origem": x["origem"],
                       "pedido": _chave(x)})
    return feitas


def _fechar_as_que_acabaram(ctx, pendentes: dict[int, dict]) -> list[int]:
    """Fecha as tarefas desta rotina cuja desistência deixou de estar pendente."""
    vivas = {_chave(x) for d in pendentes.values() for x in d["todas"]}
    agora = ctx.agora.isoformat(timespec="seconds")
    fechadas = []
    with ctx.db.transaction() as con:
        bd = banco(con)
        if not bd.tem_tabela("tasks"):
            return []
        for t in bd.ler(
                """SELECT id, status, source_ref FROM tasks
                    WHERE source_type = %s
                      AND status NOT IN ('CONCLUIDA', 'CANCELADA')
                    ORDER BY id""", (TAREFA,)):
            if t["source_ref"] in vivas:
                continue
            bd.escrever("""UPDATE tasks SET status = 'CONCLUIDA',
                                  completed_at = %s, updated_at = %s
                            WHERE id = %s""", (agora, agora, t["id"]))
            if bd.tem_tabela("task_history"):
                bd.escrever(
                    """INSERT INTO task_history(task_id, ts, user_id, action,
                           old_value, new_value, note)
                       VALUES (%s,%s,NULL,'ALTEROU_STATUS',%s,'CONCLUIDA',%s)""",
                    (t["id"], agora, t["status"],
                     "A desistência deixou de estar pendente (aplicada, "
                     "tratada ou recusada) — fechada sozinha."))
            fechadas.append(int(t["id"]))
    return fechadas


# ------------------------------------------------------------- a rodada


def _consultar(ctx) -> tuple[dict | None, list[dict], dict | None]:
    """A chamada à CRA, se cabe. Devolve (a linha da consulta, as consultas
    que impediram a chamada, a vez que era de outro).

    A VEZ VEM PRIMEIRO: com ela na mão, a conferência das consultas abertas
    e a chamada são uma coisa só — o clique não entra no meio. Sem banco para
    pegar a vez, o erro sobe e a rodada é ERRO, sem chamar.
    """
    agora = ctx.agora.isoformat(timespec="seconds")
    with PCP.vez_de_chamar(_transacao(ctx), "Desistencia", quem=QUEM,
                           agora=agora) as vez:
        if not vez["pegou"]:
            return None, [], vez
        with ctx.db.connect() as con:
            travadas = PCP.consultas_dp_que_pedem_acao(con)
        if travadas:
            return None, travadas, None
        linha = PCP.trazer_desistencias(
            _transacao(ctx), _porta(ctx), dia=ctx.agora.date(), agora=agora,
            usuario=QUEM, pasta_reserva=_pasta_dos_arquivos(ctx), vez=vez)
    detalhe = {"o_que": linha["o_que"], "nome": linha["nome"],
               "tamanho": linha["tamanho"], "resultado": linha["resultado"],
               "codigo": linha["codigo"], "titulos": linha["titulos"],
               "pendentes": linha["pendentes"], "pela_rotina": CODIGO}
    if linha["resultado"] == PCP.FALHA:
        _auditar(ctx, "cra_baixar_falha", "pt_cra_consultas",
                 linha["consulta_id"],
                 {**detalhe, "incerta": linha["incerta"],
                  "erro": str(linha["mensagem"])[:300]})
    else:
        _auditar(ctx, "cra_baixar", "pt_cra_consultas", linha["consulta_id"],
                 detalhe)
    if linha.get("desistencia_id"):
        _auditar(ctx, "PROTESTO_DESISTENCIA", "pt_desistencias",
                 linha["desistencia_id"],
                 {"apresentante": linha.get("apresentante"),
                  "aplicados": linha["aplicados"],
                  "recusados": linha["recusados"],
                  "pendentes": linha["pendentes"], "graves": linha["graves"],
                  "de": f"rotina {CODIGO} (CRA pela API)"})
    return linha, [], None


def rodar(ctx) -> dict:
    """O processo `PROTESTO_DESISTENCIAS_CRA` — o contrato de
    `automacao_processos`: situação, relato, achados, ações e estado."""
    import automacao_schema as SCH
    pode_agir = _pode_agir(ctx)
    util = _dia_util(ctx)
    acoes: list[dict] = []
    linha, travadas, sem_credencial, vez_de_outro = None, [], False, None
    if pode_agir and util:
        if not _tem_credencial(ctx):
            sem_credencial = True
        else:
            linha, travadas, vez_de_outro = _consultar(ctx)
            if linha is not None:
                acoes.append({"acao": "consultou as desistências da CRA",
                              "consulta": linha["consulta_id"],
                              "resultado": linha["resultado"],
                              "titulos": linha["titulos"],
                              "pendentes": linha["pendentes"]})

    hoje = ctx.agora.date().isoformat()
    with ctx.db.connect() as con:
        pendentes = PT.desistencias_pendentes(con)
        de_hoje = [c for c in PCP.consultas_do_dia(con, hoje)
                   if c.get("tipo") == "DP"]
        abertas = travadas or PCP.consultas_dp_que_pedem_acao(con)

    antes = getattr(ctx, "estado", None)
    if not isinstance(antes, dict):
        antes = (getattr(ctx, "processo", None) or {}).get("estado") or {}
    vistas = {str(x) for x in antes.get("vistas") or []}
    acoes += _avisar_as_novas(ctx, pendentes, vistas)
    fechadas = _fechar_as_que_acabaram(ctx, pendentes)
    if fechadas:
        acoes.append({"acao": "fechou tarefas de desistência que acabou",
                      "tarefas": fechadas})
    estado = {"vistas": sorted(_chave(x) for d in pendentes.values()
                               for x in d["todas"]),
              "medido_em": ctx.agora.isoformat(timespec="seconds")}

    n_pend = len(pendentes)
    novas = sum(1 for a in acoes if a.get("acao") == "abriu tarefa do Protesto")
    da_cra = sum(1 for d in pendentes.values()
                 if any(x["origem"] == "CRA" for x in d["todas"]))
    achados = [{"desistencias_pendentes": n_pend, "da_cra": da_cra,
                "da_ficha": n_pend - da_cra, "novas": novas,
                "consultas_de_hoje": len(de_hoje),
                "ultima_consulta": (de_hoje[-1]["pedida_em"] if de_hoje
                                    else None),
                "pode_agir": pode_agir, "dia_util": util},
               *[{"titulo_id": tid, "origem": d["origem"], "tipo": d["tipo"],
                  "recebido_em": d["recebido_em"]}
                 for tid, d in sorted(pendentes.items())]]
    pendencia = ""
    if abertas and not travadas:
        pendencia += (f" Há {len(abertas)} consulta(s) de desistência pedindo "
                      f"conferência no portal da CRA (Protesto → Pedidos da "
                      f"CRA).")
    if n_pend:
        pendencia += (f" {n_pend} título(s) com desistência pendente"
                     f" ({da_cra} da CRA, {n_pend - da_cra} registrada(s) na "
                     f"ficha; {novas} nova(s) nesta rodada): não se intima nem "
                     f"se protesta. Aplique na ficha, com o caixa aberto, ou "
                     f"registre o motivo. Protesto → Pedidos da CRA.")

    def _r(situacao: str, texto: str, **extra) -> dict:
        return {"situacao": situacao, "relato": (texto + pendencia).strip()[:3500],
                "achados": achados, "acoes": acoes, "estado": estado, **extra}

    if travadas:
        c = travadas[0]
        quando = _br(c.get("pedida_em"))
        porque = ("falhou sem saber se a CRA marcou o arquivo como baixado"
                  if c.get("resultado") == PCP.FALHA
                  else "trouxe um arquivo que ficou guardado e não foi lido")
        return _r(SCH.ERRO,
                  f"Desistências: a consulta de {quando} {porque}. A rotina NÃO "
                  f"chama a CRA de novo enquanto isso não for conferido no "
                  f"portal e registrado em Protesto → Pedidos da CRA.",
                  erro="consulta de desistência pedindo conferência")
    if vez_de_outro is not None:
        return _r(SCH.AVISO,
                  f"Desistências: a rotina não chamou a CRA agora — "
                  f"{PCP.frase_da_vez_tomada(vez_de_outro)}. A rodada "
                  f"seguinte vê o que ela trouxe.")
    if sem_credencial:
        return _r(SCH.AVISO,
                  "A credencial da CRA não está cadastrada — a rotina não tem "
                  "como trazer as desistências. Cadastre-a em Administrativo → "
                  "Configurações → Centrais.", erro="credencial não cadastrada")
    if linha is not None:
        if linha["resultado"] in (PCP.FALHA, PCP.NAO_LIDO):
            return _r(SCH.ERRO, f"Desistências: {linha['frase']}",
                      erro=str(linha.get("mensagem") or "")[:500])
        texto = f"Desistências consultadas agora: {linha['frase']}"
        if linha["resultado"] == PCP.AVISO or n_pend:
            return _r(SCH.AVISO, texto)
        return _r(SCH.OK, texto + " Nenhuma desistência pendente.")
    ultima = (f"a última consulta de desistência hoje foi às "
              f"{str(de_hoje[-1]['pedida_em'])[11:16]}" if de_hoje
              else "ninguém trouxe as desistências da CRA hoje")
    if not util:
        texto = f"Hoje ({ctx.agora:%d/%m/%Y}) não é dia útil: a CRA não foi consultada."
        return _r(SCH.AVISO if n_pend else SCH.OK, texto)
    texto = (f"«Pode agir» desligado: a rotina não consultou a CRA — {ultima}."
             f" Traga em Protesto → O dia da CRA.")
    if n_pend or not de_hoje or abertas:
        return _r(SCH.AVISO, texto)
    return _r(SCH.OK, f"«Pode agir» desligado: a rotina não consultou a CRA; "
              f"{ultima}. Nenhuma desistência pendente.")
