"""O RETORNO DA AUTOMAÇÃO ENVIADO À CRA ANTES DAS 11h30 — PR012, fase 4, 09/12/2026.

POR QUE EXISTE
    O ato lavrado num dia tem de estar na CRA até as 11h30 do dia útil
    seguinte. De 14/10 a 16/11/2026, 22 de 25 retornos saíram fora da hora. A
    rotina do PR7 (`protesto_retorno_automacao`, `PROTESTO_GERAR_RETORNO`) já
    gera o arquivo dos atos selados; esta faz a outra metade: dá o clique de
    «Enviar à CRA» **no arquivo que a automação gerou**, pela mesma
    `protesto_cra_envio.enviar_arquivo` da tela.

O QUE ELA MANDA, E O QUE NÃO MANDA
    - Só o **retorno** (SDTBFORTP) **gerado pela automação** (`gerado_por` =
      `protesto_retorno.GERADO_PELA_AUTOMACAO`). O gerado à mão é de quem o
      gerou. O andamento em par com o retorno não vai pela API: o envio o
      recusa («o código de andamento de pagamento/protesto/desistência não
      foi medido na CRA») e manda subir pelo portal — continua com a pessoa.
    - Só o que **nunca foi tentado**: sem envio, sem recusa e sem erro de
      envio gravado. Depois de qualquer falha, o arquivo é de uma pessoa.
    - As travas de `enviar_arquivo` valem inteiras: arquivo com ato desfeito
      não vai, arquivo cujos atos voltaram à fila não vai, nome fora do padrão
      FEBRABAN não vai, e sem a credencial de produção não vai.

A FALHA INCERTA NÃO SE REPETE
    Retorno não é idempotente: mandado duas vezes, a CRA pode registrar duas
    vezes. O passo (`protesto_passos`, um por arquivo) é marcado EM_CURSO
    **antes** da rede, numa transação que se confirma; depois:
      - aceito → FEITO;
      - a CRA recusou com código → FALHOU (o arquivo fica recusado, e a tela
        mostra o motivo; os atos voltam à fila pela pessoa);
      - parou ANTES da rede (regra, credencial) → FALHOU;
      - falha de rede, resposta vazia ou fora do XML → **INCERTO**: a rotina
        não manda aquele arquivo de novo até alguém conferir no portal.

AS TRAVAS
    - **Só em dia útil**, de 08:30 às 11:15 (de fábrica), a cada 15 minutos.
    - **Teto do dia** (`teto_do_dia`; de fábrica, 10 arquivos).
    - **Sem «pode agir», só conta.**

O RELATO FALA EM NÚMEROS: arquivo (id e nome), código da CRA.
"""
from __future__ import annotations

from typing import Any

import protesto_passos as PP

CODIGO = "PROTESTO_ENVIAR_RETORNO"
PASSO = "ENVIAR_RETORNO"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — envio do retorno à CRA"
QUEM = "automação (envio do retorno à CRA)"
TETO_DE_FABRICA = 10

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — enviar à CRA o retorno que a automação gerou",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_retorno_envio_automacao.enviar_os_retornos",
     "timeout_s": 600,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 15,
                "janela": ["08:30", "11:15"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Envia à CRA, pela mesma função do botão «Enviar à CRA», o retorno que a "
         "automação gerou e ninguém tentou enviar, para entrar antes das 11h30 (o "
         "andamento em par sobe pelo portal, como hoje). ESCREVE NA CRA. Depois de qualquer falha, o arquivo "
         "passa a uma pessoa; a falha de rede não se repete sem conferência. Só em "
         "dia útil. Só envia com «pode agir»; desligada, conta.")},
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


def a_enviar(con) -> list[dict]:
    """Os arquivos da automação que ninguém tentou enviar. SÓ LÊ."""
    import protesto_retorno as PRE
    from bd_nativo import banco
    linhas = banco(con).ler(
        """SELECT id, tipo, nome_arquivo, gerado_por, gerado_em, cra_enviado_em,
                  cra_recusado_em, cra_enviado_ambiente, cra_envio_erro
             FROM pt_retornos
            WHERE gerado_por = %s AND tipo = 'SDTBFORTP'
            ORDER BY id""", (PRE.GERADO_PELA_AUTOMACAO,))
    return [dict(l) for l in linhas
            if PRE.e_rascunho_da_automacao(dict(l))
            and not str(l.get("cra_envio_erro") or "").strip()]


def _parados(con) -> list[dict]:
    """Os da automação que falharam e esperam uma pessoa. SÓ LÊ."""
    import protesto_retorno as PRE
    from bd_nativo import banco
    return [dict(l) for l in banco(con).ler(
        """SELECT id, nome_arquivo FROM pt_retornos
            WHERE gerado_por = %s AND tipo = 'SDTBFORTP'
              AND COALESCE(TRIM(cra_enviado_em), '') = ''
              AND (COALESCE(TRIM(cra_recusado_em), '') <> ''
                   OR COALESCE(TRIM(cra_envio_erro), '') <> '')
            ORDER BY id""", (PRE.GERADO_PELA_AUTOMACAO,))]


def _maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _frase_dos_parados(parados: list[dict]) -> str:
    if not parados:
        return ""
    return (f"{len(parados)} arquivo(s) da automação com falha esperam uma pessoa em "
            "Protesto → Retorno à CRA: " + ", ".join(
                f"#{p['id']} {p['nome_arquivo']}" for p in parados[:5]))


def _enviar(contexto, retorno_id: int) -> dict:
    """A porta da CRA: uma função só, para o teste a trocar."""
    import protesto_cra_envio as PCE
    return PCE.enviar_arquivo(contexto.db.transaction, retorno_id,
                              pasta=contexto.pasta_dados, usuario=QUEM)


def _mandar_o_arquivo(contexto, arquivo: dict, *, teto: int | None) -> dict:
    """Um arquivo. ESCREVE NA CRA. `{"foi": bool, "acao" | "motivo", "erro"?}`."""
    import centrais_cred as CRED
    import protesto_cra_envio as PCE
    import protesto_retorno as PRE

    rid = int(arquivo["id"])
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=None,
                           versao=str(rid), teto=teto, agora=contexto.agora, quem=QUEM)
    if not passo["pode"]:
        return {"foi": False, "motivo": f"#{rid} {arquivo['nome_arquivo']}: {passo['motivo']}"}
    chave = passo["chave"]
    try:
        r = _enviar(contexto, rid)
    except (PCE.CraEnvioError, CRED.CredencialError) as erro:
        recusado = isinstance(erro, PCE.CraEnvioRecusado)
        with contexto.db.connect() as con:
            depois = PRE.retorno(con, rid) or {}
        # SAIU DA CASA? A falha de rede grava o erro no arquivo
        # (`_registrar_falha`); a regra que para antes da rede não grava nada.
        incerto = (not recusado
                   and bool(str(depois.get("cra_envio_erro") or "").strip()))
        desfecho = PP.INCERTO if incerto else PP.FALHOU
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, desfecho, agora=contexto.agora, resultado=str(erro))
        if recusado:
            _log(contexto, "PROTESTO_ENVIO_CRA_RECUSADO", "pt_retornos", rid,
                 {"codigo": erro.codigo, "motivo": str(erro.motivo or "")[:300]})
        elif incerto:
            _log(contexto, "PROTESTO_ENVIO_CRA_FALHOU", "pt_retornos", rid,
                 {"erro": str(erro)[:300]})
        quando = ("a CRA recusou" if recusado else
                  "resposta incerta, confira no portal da CRA antes de reenviar"
                  if incerto else "não saiu")
        return {"foi": False, "erro": True,
                "motivo": f"#{rid} {arquivo['nome_arquivo']}: {quando} — {erro}"}
    with contexto.db.transaction() as con:
        PP.terminar(con, chave, PP.FEITO, agora=contexto.agora,
                    resultado=f"código {r.get('codigo') or '—'}",
                    referencia=str(r.get("nome_arquivo") or ""))
    _log(contexto, "PROTESTO_ENVIO_CRA", "pt_retornos", rid,
         {"operacao": r.get("operacao"), "codigo": r.get("codigo"),
          "nome": r.get("nome_arquivo")})
    return {"foi": True, "acao": {"acao": "enviou à CRA", "retorno_id": rid,
                                  "arquivo": r.get("nome_arquivo"),
                                  "codigo": r.get("codigo")}}


def enviar_os_retornos(contexto) -> dict:
    """O processo PROTESTO_ENVIAR_RETORNO. Envia (com «pode agir») e conta."""
    from ri_schema import eh_dia_util

    try:
        with contexto.db.connect() as con:
            fila = a_enviar(con)
            parados = _parados(con)
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a informar»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": f"Não deu para ler os retornos da automação: {erro}."[:600]}
    achados = []
    if fila:
        achados.append({"a_enviar": [int(a["id"]) for a in fila]})
    if parados:
        achados.append({"parados": [int(p["id"]) for p in parados]})
    nota = _frase_dos_parados(parados)
    if not fila:
        if parados:
            return {"situacao": "AVISO", "achados": achados, "acoes": [],
                    "relato": f"{_maiuscula(nota)}."[:600]}
        return {"situacao": "OK", "achados": [], "acoes": [],
                "relato": "Nenhum retorno da automação esperando envio à CRA."}
    resumo = f"{len(fila)} arquivo(s) da automação esperando envio à CRA"
    if not contexto.pode_agir:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{resumo}. «Pode agir» está desligado: a rotina só conta; "
                           "o envio é pelo botão «Enviar à CRA»."
                           + (f" {_maiuscula(nota)}." if nota else ""))[:600]}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": f"{resumo}. Hoje não é dia útil: a rotina não envia."[:600]}

    teto = PP.teto_do_processo(contexto.processo)
    acoes, nao, erros = [], [], 0
    for arquivo in fila:
        feito = _mandar_o_arquivo(contexto, arquivo, teto=teto)
        if feito["foi"]:
            acoes.append(feito["acao"])
        else:
            nao.append(feito["motivo"])
            erros += 1 if feito.get("erro") else 0
    partes = []
    if acoes:
        partes.append("Enviado(s) à CRA: " + "; ".join(
            f"{a['arquivo']} (#{a['retorno_id']}, código {a['codigo'] or '—'})"
            for a in acoes) + ".")
    if nao:
        partes.append("Não enviado(s): " + "; ".join(nao) + ".")
    if nota:
        partes.append(f"{_maiuscula(nota)}.")
    situacao = "ERRO" if erros else ("AVISO" if (nao or parados) else "OK")
    return {"situacao": situacao, "relato": " ".join(partes)[:600],
            "achados": achados, "acoes": acoes}
