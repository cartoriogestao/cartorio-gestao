"""O PROTOCOLO DEVOLVIDO À CENPROT SEM ESPERAR O CLIQUE — PR012, fase 4, 16/12/2026.

POR QUE EXISTE
    O pedido de protesto que chega pela CENPROT já entra e já é apontado no
    clique da remessa (`protesto_remessa.receber_pedido_da_cenprot`): o título
    nasce com protocolo e chave. O que fica parado é a outra metade — devolver
    à Central o protocolo, a chave única, a data e o valor da retirada
    (`cenprot_api.protocolar_pedidos`). Medido na réplica em 16/12/2026: os
    pedidos baixados e apontados em 10/12 continuavam PENDENTES seis dias
    depois, e o prazo é de 3 dias úteis. O 9633, de novembro, também só foi
    respondido dias depois.

O QUE ELA FAZ
    Para cada pedido de protesto PENDENTE, de produção, cujo título desta casa
    já está apontado, monta a decisão pela regra — os cinco campos que a
    tela de pendência monta, sem redigitar nada:
      - `cd_pedido_protesto`, do teor que a Central mandou;
      - `cd_chave_unica`, a chave de 23 dígitos do título;
      - `nm_nr_protocolo`, o protocolo do título, na forma da casa;
      - `dt_protocolo`, o dia do apontamento;
      - `vl_retirada`, a retirada que a tela já sugere
        (`cenprot_pendencias.retirada_sugerida`: a constante da tabela mais a
        faixa do item 17.4, 166 de 173 no centavo no arquivo do E-Ofício).
    Grava a decisão como robô e sobe **só aquela** pendência
    (`cenprot_pendencias.enviar(..., so_estas=...)`): a decidida por uma
    pessoa espera o clique dela.

O QUE ELA NÃO FAZ
    Não dá entrada nem aponta (isso já é do clique da remessa), não decide
    pedido sem título, sem protocolo, sem chave ou sem retirada calculável —
    esses aparecem no relato com o motivo e continuam com a pessoa.

A FALHA INCERTA NÃO SE REPETE
    O passo (`protesto_passos`, um por pendência) é marcado antes da rede:
      - aceito → FEITO (a pendência fica ENVIADA, com a resposta gravada);
      - a Central recusou o item ou a chamada → FALHOU; a pendência fica
        DECIDIDA, com a resposta, para a pessoa decidir de novo ou dispensar;
      - falha de rede ou resposta que não se lê → INCERTO; a pendência fica
        DECIDIDA e a rotina não a manda de novo: confira na Gestão de Pedidos
        da CENPROT antes de reenviar pela tela.

AS TRAVAS
    Só em dia útil; teto do dia (`teto_do_dia`; de fábrica, 10); credencial
    de produção da CENPROT; **sem «pode agir», só conta.**
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import protesto_passos as PP

CODIGO = "PROTESTO_PROTOCOLAR_CENPROT"
PASSO = "PROTOCOLAR_PEDIDO"
AGENTE = "automação — protocolo à CENPROT"
QUEM = "automação (protocolo à CENPROT)"
TETO_DE_FABRICA = 10
#: O prazo do pedido da CENPROT: 3 dias úteis (roteiro do protesto).
DIAS_UTEIS_DO_PRAZO = 3

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — devolver à CENPROT o protocolo do pedido de protesto",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_cenprot_protocolo_automacao.protocolar_os_pedidos",
     "timeout_s": 600,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 60,
                "janela": ["08:30", "17:30"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Para o pedido de protesto da CENPROT cujo título já foi apontado, "
         "devolve à Central o protocolo, a chave, a data e a retirada sugerida, "
         "pela mesma API da tela de pendências. ESCREVE NA CENPROT. Só manda a "
         "pendência que ela mesma decidiu; a falha de rede não se repete sem "
         "conferência. Só em dia útil. Só envia com «pode agir»; desligada, conta.")},
)

_PROTOCOLO_DA_CASA = re.compile(r"^\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{4}$")


def _log(contexto, acao: str, entidade: str, ident: Any, detalhes: dict) -> None:
    """Auditoria do robô, fora de transação: sem usuário, com `agente` e
    `a_mando_de` (a regra de 26/10/2026)."""
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", acao, entidade, ident, {**detalhes, "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def _dia(texto: Any) -> date | None:
    try:
        return date.fromisoformat(str(texto or "")[:10])
    except ValueError:
        return None


def pedidos(con, *, hoje: date, feriados: set | None = None) -> dict:
    """Os pedidos de protesto PENDENTES, separados em prontos e parados. SÓ LÊ.

    `{"prontos": [{"pendencia_id", "codigo", "decisao", "vencido"}],
      "parados": [{"pendencia_id", "codigo", "motivo", "vencido"}]}`.
    """
    import centrais_cred as CRED
    import cenprot_api as API
    import cenprot_pendencias as PEND
    import cn_schema as CN
    from bd_nativo import banco
    from ri_schema import soma_dias_uteis

    bd = banco(con)
    if not bd.tem_tabela("cn_pendencias"):
        return {"prontos": [], "parados": []}
    linhas = bd.ler(
        """SELECT p.id FROM cn_pendencias p
            WHERE p.especie = %s AND p.ambiente = %s AND p.situacao = %s
            ORDER BY p.id""", (CN.PEDIDO_PROTESTO, CRED.PRODUCAO, CN.PENDENTE))
    prontos, parados = [], []
    for linha in linhas:
        p = PEND.uma(con, int(linha["id"]))
        if p is None:
            continue
        baixada = _dia(p.get("baixada_em"))
        prazo = soma_dias_uteis(baixada, DIAS_UTEIS_DO_PRAZO, feriados) if baixada else None
        base = {"pendencia_id": int(p["id"]), "codigo": str(p.get("codigo") or ""),
                "vencido": bool(prazo and hoje > prazo),
                "prazo": prazo.isoformat() if prazo else ""}

        def parar(motivo: str) -> None:
            parados.append({**base, "motivo": motivo})

        if not p.get("titulo_id"):
            parar("o pedido ainda não virou título (ele entra no clique da remessa)")
            continue
        titulo = bd.um(
            """SELECT t.protocolo, t.chave_cenprot,
                      (SELECT MIN(a.data_ato) FROM pt_atos a
                        WHERE a.titulo_id = t.id AND a.tipo = 'APONTAMENTO'
                          AND COALESCE(a.cancelado, 0) = 0) AS apontado_em
                 FROM pt_titulos t WHERE t.id = %s""", (int(p["titulo_id"]),)) or {}
        protocolo = str(titulo.get("protocolo") or "").strip()
        chave = str(titulo.get("chave_cenprot") or "").strip()
        apontado = _dia(titulo.get("apontado_em"))
        if apontado is None:
            parar("o título ainda não foi apontado")
            continue
        if not _PROTOCOLO_DA_CASA.match(protocolo):
            parar("o protocolo do título não está na forma da casa (AAMMDD + sequencial)")
            continue
        if len(chave) != API.DIGITOS_DA_CHAVE_UNICA or not chave.isdigit():
            parar("o título está sem a chave única de 23 dígitos (vem do XML diário)")
            continue
        retirada = PEND.retirada_sugerida(con, p, hoje=hoje.isoformat())
        if retirada.get("centavos") is None:
            parar(f"a retirada não se calcula: {retirada.get('motivo')}")
            continue
        teor = p.get("teor_aberto") if isinstance(p.get("teor_aberto"), dict) else {}
        codigo_do_pedido = PEND._procurar(teor, "cd_pedido_protesto")
        decisao = {"cd_pedido_protesto": (codigo_do_pedido if codigo_do_pedido is not None
                                          else str(p.get("codigo") or "")),
                   "cd_chave_unica": chave, "nm_nr_protocolo": protocolo,
                   "dt_protocolo": apontado.isoformat(),
                   "vl_retirada": round(int(retirada["centavos"]) / 100, 2)}
        prontos.append({**base, "decisao": decisao})
    return {"prontos": prontos, "parados": parados}


def _tem_credencial(contexto) -> bool:
    import centrais_cred as CRED
    return CRED.tem(CRED.CENPROT, CRED.PRODUCAO, contexto.pasta_dados)


def _enviar(contexto, pendencia_id: int) -> dict:
    """A porta da CENPROT: uma função só, para o teste a trocar."""
    import cenprot_pendencias as PEND
    import cn_schema as CN
    return PEND.enviar(contexto.db, CN.PEDIDO_PROTESTO, quem=QUEM,
                       pasta=contexto.pasta_dados, so_estas={int(pendencia_id)})


def _protocolar_um(contexto, pronto: dict, *, teto: int | None) -> dict:
    """Uma pendência. ESCREVE NA CENPROT. `{"foi", "acao" | "motivo", "erro"?}`."""
    import cenprot_api as API
    import cenprot_pendencias as PEND

    pid = int(pronto["pendencia_id"])
    rotulo = f"pedido {pronto['codigo']} (pendência {pid})"
    momento = contexto.agora.replace(microsecond=0).isoformat()
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=None,
                           versao=str(pid), teto=teto, agora=contexto.agora, quem=QUEM)
        if passo["pode"]:
            # A DECISÃO E O «EM CURSO» NA MESMA TRANSAÇÃO: se cair entre os
            # dois, nenhum fica.
            PEND.decidir(con, pid, decisao=pronto["decisao"], quem=QUEM, agora=momento)
    if not passo["pode"]:
        return {"foi": False, "motivo": f"{rotulo}: {passo['motivo']}"}
    chave = passo["chave"]
    falha = ""
    try:
        r = _enviar(contexto, pid)
    except API.CenprotRecusou as erro:
        desfecho, quando, falha = PP.FALHOU, "a CENPROT recusou", str(erro)
    except PEND.PendenciaError as erro:
        desfecho, quando, falha = PP.FALHOU, "não saiu", str(erro)
    except Exception as erro:  # noqa: BLE001 — rede ou resposta que não se lê
        desfecho, quando, falha = PP.INCERTO, ("resposta incerta, confira na Gestão "
                                               "de Pedidos da CENPROT antes de "
                                               "reenviar"), str(erro)
    else:
        if r.get("enviadas"):
            with contexto.db.transaction() as con:
                PP.terminar(con, chave, PP.FEITO, agora=contexto.agora,
                            resultado="protocolo aceito",
                            referencia=pronto["decisao"]["nm_nr_protocolo"])
            _log(contexto, "cenprot_enviar", "cn_pendencias", pid,
                 {"especie": "PEDIDO_PROTESTO", "enviadas": 1,
                  "protocolo": pronto["decisao"]["nm_nr_protocolo"]})
            return {"foi": True, "acao": {"acao": "devolveu o protocolo à CENPROT",
                                          "pendencia_id": pid, "pedido": pronto["codigo"],
                                          "protocolo": pronto["decisao"]["nm_nr_protocolo"]}}
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=contexto.agora,
                        resultado="a CENPROT recusou o item")
        _log(contexto, "cenprot_enviar", "cn_pendencias", pid,
             {"especie": "PEDIDO_PROTESTO", "enviadas": 0, "recusadas": [pid]})
        return {"foi": False, "erro": True,
                "motivo": f"{rotulo}: a CENPROT recusou o item; a resposta ficou na pendência"}
    with contexto.db.transaction() as con:
        PP.terminar(con, chave, desfecho, agora=contexto.agora, resultado=falha)
    _log(contexto, "cenprot_enviar_falhou", "cn_pendencias", pid,
         {"especie": "PEDIDO_PROTESTO", "erro": falha[:300],
          "incerto": desfecho == PP.INCERTO})
    return {"foi": False, "erro": True, "motivo": f"{rotulo}: {quando} — {falha}"}


def _maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _frase_dos_parados(parados: list[dict]) -> str:
    if not parados:
        return ""
    return (f"{len(parados)} pedido(s) da CENPROT parado(s) com a pessoa: " + "; ".join(
        f"{p['codigo']} ({p['motivo']}{', prazo vencido' if p['vencido'] else ''})"
        for p in parados[:5]))


def protocolar_os_pedidos(contexto) -> dict:
    """O processo PROTESTO_PROTOCOLAR_CENPROT. Devolve (com «pode agir») e conta."""
    from ri_schema import eh_dia_util

    try:
        with contexto.db.connect() as con:
            medida = pedidos(con, hoje=contexto.hoje, feriados=contexto.feriados())
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada pendente»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": f"Não deu para ler os pedidos da CENPROT: {erro}."[:600]}
    prontos, parados = medida["prontos"], medida["parados"]
    achados = []
    if prontos:
        achados.append({"prontos": [p["pendencia_id"] for p in prontos]})
    if parados:
        achados.append({"parados": [p["pendencia_id"] for p in parados]})
    nota = _frase_dos_parados(parados)
    vencidos = sum(1 for p in prontos + parados if p["vencido"])
    if not prontos:
        if parados:
            return {"situacao": "AVISO", "achados": achados, "acoes": [],
                    "relato": f"{_maiuscula(nota)}."[:600]}
        return {"situacao": "OK", "achados": [], "acoes": [],
                "relato": "Nenhum pedido de protesto da CENPROT esperando o protocolo."}
    resumo = (f"{len(prontos)} pedido(s) da CENPROT com o protocolo pronto para devolver"
              + (f", {vencidos} com o prazo de 3 dias úteis vencido" if vencidos else ""))
    if not contexto.pode_agir:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{resumo}. «Pode agir» está desligado: a rotina só conta; "
                           "a devolução é pela pendência, em Protesto → CENPROT."
                           + (f" {_maiuscula(nota)}." if nota else ""))[:600]}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": f"{resumo}. Hoje não é dia útil: a rotina não envia."[:600]}
    if not _tem_credencial(contexto):
        return {"situacao": "ERRO", "achados": achados, "acoes": [],
                "relato": (f"{resumo}, mas a credencial de produção da CENPROT não está "
                           "informada: nada subiu.")[:600]}

    teto = PP.teto_do_processo(contexto.processo)
    acoes, nao, erros = [], [], 0
    for pronto in prontos:
        feito = _protocolar_um(contexto, pronto, teto=teto)
        if feito["foi"]:
            acoes.append(feito["acao"])
        else:
            nao.append(feito["motivo"])
            erros += 1 if feito.get("erro") else 0
    partes = []
    if acoes:
        partes.append("Protocolo devolvido à CENPROT: " + "; ".join(
            f"pedido {a['pedido']} (protocolo {a['protocolo']})" for a in acoes) + ".")
    if nao:
        partes.append("Não devolvido(s): " + "; ".join(nao) + ".")
    if nota:
        partes.append(f"{_maiuscula(nota)}.")
    situacao = "ERRO" if erros else ("AVISO" if (nao or parados) else "OK")
    return {"situacao": situacao, "relato": " ".join(partes)[:600],
            "achados": achados, "acoes": acoes}
