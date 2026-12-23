"""A INTIMAÇÃO DIGITAL (RESOLVE) SEM ESPERAR O CLIQUE — PR012, fase 4, 22/12/2026.

POR QUE EXISTE
    O aviso não entregue vai à Resolve antes do edital (CN-MA art. 922), e os
    dois passos dela eram por clique: mandar, e perguntar em que pé está.
    Medido na réplica em 22/12/2026, nas dez intimações de produção: o envio
    saiu de 0 a 12 dias depois da tentativa de entrega, e título com a espera
    encerrada ficou dias sem que ninguém perguntasse.

O QUE ELA FAZ, a cada rodada
    1. PERGUNTA à Resolve pelas intimações que ainda não terminaram, de título
       ainda apontado (`resolve_intimacao.atualizar_estados`, só estas).
    2. MANDA à Resolve o título do aviso não entregue que nunca foi mandado e
       pode ir — a régua é a da tela (`protesto_aviso.depois_da_nao_entrega`,
       passo RESOLVE), e o envio é o mesmo do botão «Intimar pela Resolve».
    3. DIZ o que ficou para a pessoa: a segunda ida ao endereço, a intimação
       digital confirmada a lavrar e o edital já liberado.

O QUE ELA NÃO FAZ
    Não lavra a intimação, não publica o edital (é do escrevente, D9) e não
    decide prazo: as três regras do oficial (22/12/2026) moram em
    `protesto_aviso`. Não manda título sustado, com desistência pendente, que a
    CENPROT dá por pago, com mais de um devedor ou apontado há mais de seis
    meses — esses aparecem no relato, e quem decide é a pessoa.

A FALHA INCERTA NÃO SE REPETE
    Lote repetido é intimação dobrada na mão do devedor. O passo
    (`protesto_passos`, um por aviso) é marcado antes da rede:
      - aceito → FEITO;
      - parou na conferência desta casa, ou a Resolve recusou (4xx) → FALHOU;
      - falha de rede, erro do lado dela (5xx) ou resposta que não se lê →
        INCERTO, e a rotina não manda aquele título de novo: confira na
        plataforma antes de mandar pela tela.

AS TRAVAS
    Só em dia útil; teto do dia (`teto_do_dia`; de fábrica, 10); credencial de
    produção; **sem «pode agir», só conta — nem pergunta à Resolve.**
"""
from __future__ import annotations

from typing import Any

import protesto_passos as PP

CODIGO = "PROTESTO_RESOLVE"
PASSO = "MANDAR_RESOLVE"
AGENTE = "automação — intimação pela Resolve"
QUEM = "automação (Resolve)"
TETO_DE_FABRICA = 10

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — mandar o aviso não entregue à Resolve e acompanhar",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_resolve_automacao.intimar_pela_resolve",
     "timeout_s": 600,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 120,
                "janela": ["08:30", "17:30"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Pergunta à Resolve pelas intimações em curso e manda à Intimação "
         "Digital o título do aviso não entregue, como o botão «Intimar pela "
         "Resolve». O DEVEDOR RECEBE A MENSAGEM. Depois diz o que espera a "
         "pessoa: segunda ida, intimação a lavrar, edital liberado. Não lavra "
         "e não publica edital. A falha de rede não se repete sem conferência. "
         "Só em dia útil. Só age com «pode agir»; desligada, conta.")},
)


def _log(contexto, acao: str, entidade: str, ident: Any, detalhes: dict) -> None:
    """Auditoria do robô, fora de transação: sem usuário, com `agente` e
    `a_mando_de` (a regra de 26/10/2026)."""
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", acao, entidade, ident, {**detalhes, "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def situacao_dos_avisos(con, *, hoje: str) -> dict:
    """Os avisos não entregues, separados pelo que falta. SÓ LÊ.

    `mandar`, `segurados` (iriam à Resolve, e uma pessoa decide antes),
    `segunda_ida`, `lavrar`, `edital`, `atualizar`. Cada item traz `aviso_id`,
    `titulo_id` e `rotulo`; o segurado, `motivo`. Um aviso pode estar em
    `mandar` e em `segunda_ida`: as duas correm juntas.
    """
    import cenprot_conferencia as CCONF
    import protesto as PT
    import protesto_aviso as AV
    from bd_nativo import banco

    grupos: dict[str, list[dict]] = {k: [] for k in (
        "mandar", "segurados", "segunda_ida", "lavrar", "edital", "atualizar")}
    avisos = AV.esperando_edital(con)
    if not avisos:
        return grupos
    pagos = CCONF.pagos_por_liquidacao(con)
    antigos = {int(a["titulo_id"]) for a in AV.apontados_antigos(con, hoje)}
    vistos: set[int] = set()
    for a in avisos:
        tid = int(a["titulo_id"])
        caminho = AV.depois_da_nao_entrega(con, a, hoje=hoje)
        item = {"aviso_id": int(a["id"]), "titulo_id": tid,
                "rotulo": f"{a.get('protocolo') or tid} (aviso {a['numero']}/{a['ano']})"}
        if caminho["segunda_ida"]:
            grupos["segunda_ida"].append(item)
        grupo = {"LAVRAR_DIGITAL": "lavrar", "EDITAL": "edital",
                 "ATUALIZAR": "atualizar"}.get(caminho["passo"])
        if grupo:
            grupos[grupo].append(item)
        if caminho["passo"] != "RESOLVE" or tid in vistos:
            continue
        vistos.add(tid)
        devedores = int(banco(con).valor(
            "SELECT COUNT(*) FROM pt_devedores WHERE titulo_id = %s", (tid,)) or 0)
        motivo = ("o título está sustado" if PT.sustacao_em_vigor(con, tid) else
                  "a CENPROT dá o título por pago" if tid in pagos else
                  "apontado há mais de seis meses" if tid in antigos else
                  f"o título tem {devedores} devedores" if devedores > 1 else "")
        if motivo:
            grupos["segurados"].append({**item, "motivo": motivo})
        else:
            grupos["mandar"].append(item)
    return grupos


def _tem_a_chave_da_resolve(contexto) -> bool:
    import centrais_cred as CRED
    return CRED.tem(CRED.RESOLVE, CRED.PRODUCAO, contexto.pasta_dados)


def _perguntar(contexto) -> dict:
    """Pergunta pelas abertas. `{"olhadas", "mudaram", "falhas"}`."""
    import resolve_intimacao as RS
    with contexto.db.connect() as con:
        abertas = RS.abertas_na_central(con)
    if not abertas:
        return {"olhadas": 0, "mudaram": 0, "falhas": []}
    return RS.atualizar_estados(contexto.db, quem=QUEM, pasta=contexto.pasta_dados,
                                so_estas=abertas)


def _mandar_a_resolve(contexto, item: dict, *, teto: int | None) -> dict:
    """Um título. ESCREVE NA RESOLVE, e o devedor recebe a mensagem.
    `{"foi", "acao" | "motivo", "erro"?}`."""
    import centrais_cred as CRED
    import resolve_api as API
    import resolve_intimacao as RS

    aid, tid = item["aviso_id"], item["titulo_id"]
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=tid,
                           versao=f"aviso-{aid}", teto=teto, agora=contexto.agora,
                           quem=QUEM)
    if not passo["pode"]:
        return {"foi": False, "motivo": f"{item['rotulo']}: {passo['motivo']}"}
    falha = None
    try:
        r = RS.enviar(contexto.db, [tid], quem=QUEM, pasta=contexto.pasta_dados)
    except (RS.IntimacaoDigitalError, API.ResolveLoteInvalido,
            CRED.CredencialError) as erro:
        falha = (PP.FALHOU, "não saiu", str(erro))
    except API.ResolveRecusou as erro:
        falha = ((PP.INCERTO, "a Resolve deu erro; confira na plataforma antes de "
                              "mandar de novo", str(erro))
                 if int(getattr(erro, "status", 0) or 0) >= 500 else
                 (PP.FALHOU, "a Resolve recusou", str(erro)))
    except Exception as erro:  # noqa: BLE001 — rede, ou resposta que não se lê
        falha = (PP.INCERTO, "resposta incerta; confira na plataforma antes de "
                             "mandar de novo", f"{type(erro).__name__}: {erro}")
    if falha:
        desfecho, quando, texto = falha
        with contexto.db.transaction() as con:
            PP.terminar(con, passo["chave"], desfecho, agora=contexto.agora,
                        resultado=texto)
        _log(contexto, "PROTESTO_AVISO_RESOLVE_FALHOU", "pt_avisos", aid,
             {"titulo_id": tid, "erro": texto[:300], "incerto": desfecho == PP.INCERTO})
        return {"foi": False, "erro": True,
                "motivo": f"{item['rotulo']}: {quando} — {texto[:160]}"}
    with contexto.db.transaction() as con:
        PP.terminar(con, passo["chave"], PP.FEITO, agora=contexto.agora,
                    resultado="lote aceito", referencia=str(r.get("lote_id") or ""))
    _log(contexto, "PROTESTO_AVISO_RESOLVE", "pt_avisos", aid,
         {"titulo_id": tid, "lote_id": r.get("lote_id"), "gravadas": r.get("gravadas")})
    return {"foi": True, "acao": {"acao": "mandou à Resolve", "aviso_id": aid,
                                  "titulo_id": tid, "lote_id": r.get("lote_id"),
                                  "rotulo": item["rotulo"]}}


def _nomes(itens: list[dict]) -> str:
    texto = ", ".join(i["rotulo"] + (f": {i['motivo']}" if i.get("motivo") else "")
                      for i in itens[:4])
    return texto + (f" e mais {len(itens) - 4}" if len(itens) > 4 else "")


def _para_a_pessoa(grupos: dict) -> list[str]:
    """O que espera uma pessoa, na ordem da urgência. Só calcula."""
    frases = (("edital", "com o edital liberado"),
              ("lavrar", "com a intimação digital confirmada, a lavrar"),
              ("segunda_ida", "esperando a segunda ida ao endereço"),
              ("atualizar", "com os 3 dias úteis vencidos e sem nova consulta à Resolve"),
              ("segurados", "que a rotina não manda à Resolve"))
    return [f"{len(grupos[g])} {frase}: {_nomes(grupos[g])}"
            for g, frase in frases if grupos[g]]


def intimar_pela_resolve(contexto) -> dict:
    """O processo PROTESTO_RESOLVE. Pergunta, manda (com «pode agir») e conta."""
    from ri_schema import eh_dia_util

    hoje = contexto.hoje.isoformat()

    def medir() -> dict:
        with contexto.db.connect() as con:
            return situacao_dos_avisos(con, hoje=hoje)

    def devolver(situacao: str, partes: list[str], grupos: dict,
                 acoes: list | None = None) -> dict:
        achados = [{g: [i["aviso_id"] for i in itens]}
                   for g, itens in grupos.items() if itens]
        return {"situacao": situacao, "achados": achados, "acoes": acoes or [],
                "relato": (". ".join(partes) + ".")[:600]}

    try:
        grupos = medir()
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada pendente»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": f"Não deu para ler os avisos não entregues: {erro}."[:600]}
    a_mandar = ([f"{len(grupos['mandar'])} aviso(s) não entregue(s) para mandar à "
                 f"Resolve: {_nomes(grupos['mandar'])}"] if grupos["mandar"] else [])
    if not contexto.pode_agir:
        partes = a_mandar + _para_a_pessoa(grupos)
        if not partes:
            return devolver("OK", ["Nenhum aviso não entregue esperando"], grupos)
        return devolver("AVISO", ["«Pode agir» está desligado: a rotina só conta, e "
                                  "não pergunta à Resolve"] + partes, grupos)
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return devolver("OK", ["Hoje não é dia útil: a rotina não manda nem pergunta"]
                        + a_mandar + _para_a_pessoa(grupos), grupos)
    if not _tem_a_chave_da_resolve(contexto):
        return devolver("ERRO", ["A chave de produção da Resolve não está informada: "
                                 "nada foi perguntado nem mandado"] + a_mandar, grupos)

    partes, acoes, erros = [], [], 0
    try:
        consulta = _perguntar(contexto)
    except Exception as erro:  # noqa: BLE001 — a pergunta que falhou não impede o envio
        erros += 1
        partes.append(f"Não deu para perguntar à Resolve: {str(erro)[:160]}")
    else:
        if consulta["olhadas"] or consulta["falhas"]:
            partes.append(f"Perguntei por {consulta['olhadas']} intimação(ões); "
                          f"{consulta['mudaram']} mudaram de estado"
                          + (f"; {len(consulta['falhas'])} sem resposta"
                             if consulta["falhas"] else ""))
        erros += 1 if consulta["falhas"] else 0

    teto = PP.teto_do_processo(contexto.processo)
    nao = []
    for item in grupos["mandar"]:
        feito = _mandar_a_resolve(contexto, item, teto=teto)
        if feito["foi"]:
            acoes.append(feito["acao"])
        else:
            nao.append(feito["motivo"])
            erros += 1 if feito.get("erro") else 0
    if acoes:
        partes.append("Mandado(s) à Resolve: " + ", ".join(a["rotulo"] for a in acoes))
    if nao:
        partes.append("Não mandado(s): " + "; ".join(nao))
    # MEDE DE NOVO: a resposta da Resolve muda o que ficou para a pessoa.
    grupos = medir()
    pendentes = _para_a_pessoa(grupos)
    partes += pendentes
    if not partes:
        partes = ["Nenhum aviso não entregue esperando"]
    situacao = "ERRO" if erros else ("AVISO" if (nao or pendentes) else "OK")
    return devolver(situacao, partes, grupos, acoes)
