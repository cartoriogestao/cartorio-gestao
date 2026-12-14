"""O ENVIO AUTOMÁTICO AO SIRC — só inclusão, um registro por vez, e DESLIGADO.

POR QUE EXISTE (A025, 30/11/2026)
    O prazo é de um dia útil (art. 225) e o envio é à mão. O web service por
    senha existe e o cliente também (`sirc_cliente`). Falta o que este módulo é:
    decidir, sozinho, o que pode ir — e parar em qualquer dúvida.

AS QUATRO TRAVAS, E TODAS TÊM DE ESTAR ABERTAS
    1. o processo LIGADO na central (nasce desligado);
    2. «pode agir» (nasce sem; só o ADMIN dá, com auditoria);
    3. o `modo` do processo: nasce «PILOTO», que só manda os assentos escritos
       em `piloto_ids` (nasce vazio). «GERAL» é decisão do titular;
    4. nenhuma rodada PAROU antes (ver abaixo).
    Sem as três primeiras, só mede: diz quantos iriam.

O QUE NUNCA VAI POR AQUI
    Averbação, anotação, retificação e cancelamento: a alteração reenvia o
    registro inteiro e o campo ausente vira NULL no SIRC. Seguem à mão.

O QUE PODE IR (todas as condições)
    - ato novo, ativo, com termo e matrícula, fora do acervo;
    - as réguas da CRC e do SIRC sem falta nenhuma — inclusive as que só a
      carga retém (tipo da morte, estado civil);
    - fora da carga da CRC: o que já foi à CRC ela mesma repassa, e mandar
      aqui também seria duplicar o canal;
    - sem outro assento ativo com a mesma matrícula;
    - sem achado CRÍTICO aberto do gestor sobre ele;
    - sem CPF a conferir (`rc_cpf_das_cargas`): a tela avisa e não retém, mas
      aqui não há quem leia o aviso;
    - passada a carência da lavratura, e dentro de `dias_max` dias: o mais
      antigo espera gente.

UMA TENTATIVA POR REGISTRO, E ELA FICA ESCRITA ANTES DE SAIR
    A marca `SIRC_AUTO_TENTATIVA` vai à auditoria antes da chamada. Quem tem
    tentativa não é mandado de novo sozinho, dê no que der: se a resposta se
    perder, ninguém sabe se chegou, e a recusa repetida não muda o dado. Dali
    em diante é gente. A exceção é a falha SOAP (a Central respondeu que não
    processou): ela desfaz a tentativa.

«JÁ EXISTE REGISTRO CIVIL COM A MESMA MATRÍCULA» (T057, 12/2026)
    Não é recusa do dado: o registro já estava no SIRC (a CRC repassa o que
    recebe). Grava-se em `ge_envios` com a situação `JA_NO_SIRC`, o relato
    avisa, e a cobrança (`verificar_sirc`) para — antes, só a auditoria sabia,
    e o registro seguia cobrado para sempre. Quem reconhece a frase é
    `sirc_cliente.ja_estava_no_sirc`, a mesma da tela.

O MINUTO ENTRE ENVIOS É DE TODOS (T075-C, 14/12/2026)
    Antes de cada envio, espera o minuto desde o último envio ao SIRC de
    QUALQUER um — a tela da alteração, o robô da alteração e este —, contado
    pelo banco (`sirc_intervalo`): cada um roda num processo, e a trava de
    `sirc_cliente` só vê o seu.

QUANDO PARA TUDO
    Falha SOAP (senha recusada, por exemplo), rede que caiu no meio ou resposta
    que não se lê: a rodada acaba ali e as seguintes não mandam, até alguém
    mexer no processo (desligar e ligar o «pode agir»). Insistir com senha
    recusada bloquearia o usuário do titular.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta
from typing import Any

import automacao_schema as SCH
import centrais_cred as CRED
import gestor_conferencia as GCF
import gestor_envios as GENV
import identidade_do_robo as IDR
import rc_centrais_na_lavratura as LAV
import sirc_cliente as SC
import sirc_intervalo as SINT
import sirc_remessa as SIRC
from bd_nativo import banco

CODIGO = "RCPN_SIRC_ENVIO"
JA_NO_SIRC = GENV.JA_NO_SIRC
TENTATIVA, RESULTADO = "SIRC_AUTO_TENTATIVA", "SIRC_AUTO_RESULTADO"
ENTIDADE = "rc_assentos"
PILOTO, GERAL = "PILOTO", "GERAL"
AGENTE = "envio automático ao SIRC"

CATALOGO = ({
    "codigo": CODIGO,
    "nome": "SIRC — envio automático das inclusões (nasce desligado)",
    "descricao": "ESTE ENVIA ao SIRC, com «pode agir»: só inclusão, um registro por vez, só ficha "
                 "completa que não foi à carga da CRC, uma tentativa por registro. Nasce no modo "
                 "PILOTO, que só manda os assentos escritos em `piloto_ids`. Para em qualquer "
                 "dúvida. Averbação, anotação, retificação e cancelamento seguem à mão.",
    "setor": "RCPN", "funcao": "sirc_envio_auto.rodar",
    "robo_oficial": "CARGAS_RCPN",
    "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["10:30", "15:30"]},
    "timeout_s": 900,
    "parametros": {"modo": PILOTO, "piloto_ids": [], "limite_por_rodada": 3,
                   "carencia_horas": 2, "dias_max": 5},
},)


def _numero(valor: Any, padrao: int, menor: int, maior: int) -> int:
    try:
        return max(menor, min(maior, int(valor)))
    except (TypeError, ValueError):
        return padrao


def _auditar(db, acao: str, assento_id: int, detalhes: dict) -> None:
    with db.transaction() as con:
        IDR.registrar(con, ts=datetime.now().isoformat(timespec="seconds"),
                      user_id=None, username="envio-automatico-sirc", action=acao,
                      entity_type=ENTIDADE, entity_id=int(assento_id),
                      details=json.dumps(detalhes, ensure_ascii=False, default=str),
                      agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def ja_tentados(con) -> set[int]:
    """Os assentos com tentativa que a Central não disse que não processou."""
    contagem: dict[int, int] = {}
    for r in banco(con).ler(
            "SELECT action, entity_id, details FROM audit_logs "
            "WHERE action IN (%s, %s) AND entity_type = %s", (TENTATIVA, RESULTADO, ENTIDADE)):
        ident = int(r["entity_id"] or 0)
        if r["action"] == TENTATIVA:
            contagem[ident] = contagem.get(ident, 0) + 1
        elif '"desfaz": true' in str(r["details"] or ""):
            contagem[ident] = contagem.get(ident, 0) - 1
    return {i for i, n in contagem.items() if n > 0}


def _na_carga_da_crc(con) -> set[int]:
    bd = banco(con)
    if not bd.tem_tabela("rc_crc_lote_assentos"):
        return set()
    return {int(r["assento_id"]) for r in bd.ler(
        "SELECT DISTINCT assento_id FROM rc_crc_lote_assentos")}


def _com_achado_critico(con) -> set[int]:
    """Os assentos com achado CRITICO aberto do gestor do RCPN (dados que se
    contradizem, termo mudado, duplicidade): antes de sair, alguém decide."""
    bd = banco(con)
    if not bd.tem_tabela("ge_achados"):
        return set()
    saida = set()
    for r in bd.ler("SELECT chave FROM ge_achados WHERE resolvido_em IS NULL "
                    "AND gravidade = 'CRITICO'"):
        achado = re.search(r":rc_assentos:(\d+)(?::|$)", str(r["chave"] or ""))
        if achado:
            saida.add(int(achado.group(1)))
    return saida


def candidatos(con, *, agora: datetime, carencia_h: int, dias_max: int) -> dict:
    """Quem pode ir e por que os outros não vão. Só lê.

    `{"prontos": [pendência…], "fora": {motivo: [assento_id…]}}`.
    """
    devendo = SIRC.sem_os_ja_enviados(con, SIRC.pendentes_de_remessa(con))
    acervo = GCF.assentos_fora_da_cobranca(con)
    crc, tentados = _na_carga_da_crc(con), ja_tentados(con)
    criticos = _com_achado_critico(con)
    bd = banco(con)
    repetidas = {r["m"] for r in bd.ler(
        "SELECT matricula AS m FROM rc_assentos WHERE COALESCE(situacao,'ATIVO')='ATIVO' "
        "AND COALESCE(matricula,'') <> '' GROUP BY matricula HAVING COUNT(*) > 1")}
    criado = {int(r["id"]): str(r["criado_em"] or "")[:16] for r in bd.ler(
        "SELECT id, criado_em FROM rc_assentos WHERE COALESCE(situacao,'ATIVO')='ATIVO'")}
    ate = (agora - timedelta(hours=carencia_h)).isoformat(timespec="minutes")
    desde = (agora.date() - timedelta(days=dias_max)).isoformat()
    fora: dict[str, list[int]] = {}
    prontos: list[dict] = []
    for p in devendo:
        ident = int(p.get("assento_id") or 0)
        if ident in acervo:
            continue
        if (p.get("onde") or "rc_assentos") != "rc_assentos":
            motivo = "alteração: segue à mão"
        elif ident in tentados:
            motivo = "já teve a tentativa automática"
        elif ident in crc:
            motivo = "foi à carga da CRC, que repassa"
        elif str(p.get("matricula") or "") in repetidas:
            motivo = "matrícula repetida em outro assento"
        elif ident in criticos:
            motivo = "achado crítico aberto no gestor"
        elif str(p.get("data_ato") or "")[:10] < desde:
            motivo = "antigo: espera gente"
        elif not criado.get(ident) or criado[ident].replace(" ", "T") > ate:
            motivo = "dentro da carência"
        elif SIRC.o_que_falta(con, p) or LAV.o_que_falta(con, ident):
            motivo = "ficha incompleta"
        elif SIRC.cpf_a_conferir(con, p):
            motivo = "CPF a conferir"
        else:
            prontos.append(p)
            continue
        fora.setdefault(motivo, []).append(ident)
    prontos.sort(key=lambda p: (str(p.get("tipo") or "") not in ("OBITO", "NATIMORTO"),
                                str(p.get("data_ato") or ""), int(p.get("assento_id") or 0)))
    return {"prontos": prontos, "fora": fora}


def _enviar_um(db, p: dict, *, cns: str, pasta: Any) -> tuple[str, str]:
    """Manda UM registro. Devolve (desfecho, motivo).

    Desfechos: ACEITO, JA_NO_SIRC (recusado porque já estava lá: tem baixa, com aviso),
    RECUSADO, NAO_VAI (o arquivo não passou na conferência da casa, nada saiu), SOAP (a
    Central disse não ao pedido), INCERTO (rede ou resposta ilegível).
    """
    ident, ref = int(p["assento_id"]), SIRC.referencia_do_envio(p)
    with db.connect() as con:
        montado = SIRC.montar(con, [p], cns=cns)
    lotes = montado["lotes"]
    if montado["retidos"] or len(lotes) != 1 or lotes[0]["quantos"] != 1:
        return "NAO_VAI", "a remessa não saiu com um registro só"
    if lotes[0]["avisos"] or not lotes[0]["cabe"]:
        return "NAO_VAI", "o arquivo não passou na conferência da casa"
    _auditar(db, TENTATIVA, ident, {"referencia": ref})
    try:
        resultado = SC.enviar(lotes[0]["especie"], lotes[0]["xml"], cns=cns, pasta=pasta)
    except SC.SircRecusou as erro:
        _auditar(db, RESULTADO, ident, {"desfecho": "SOAP", "desfaz": True})
        return "SOAP", str(erro)
    except SC.SircClienteError as erro:
        _auditar(db, RESULTADO, ident, {"desfecho": "INCERTO"})
        return "INCERTO", str(erro)
    r = SC.separar_por_relatorio({ref: str(p.get("matricula") or "")},
                                 SC.ler_relatorio(resultado))
    if r["aceitos"]:
        with db.transaction() as con:
            GENV.registrar(con, "SIRC",
                           protocolo=f"SIRC API automática, aceito: matrícula {p.get('matricula')}",
                           registrado_por=AGENTE, referencias=[ref], canal="API",
                           mensagem="rodada automática", origem="SISTEMA")
        _auditar(db, RESULTADO, ident, {"desfecho": "ACEITO"})
        return "ACEITO", ""
    if r["recusados"]:
        motivo = r["recusados"][0][1]
        if SC.ja_estava_no_sirc(motivo):
            with db.transaction() as con:
                GENV.registrar(con, "SIRC",
                               protocolo=("SIRC API automática: já estava no SIRC "
                                          f"(mesma matrícula {p.get('matricula')})"),
                               registrado_por=AGENTE, referencias=[ref], canal="API",
                               mensagem=f"rodada automática: {motivo}"[:1000],
                               origem="SISTEMA", situacao=JA_NO_SIRC)
            _auditar(db, RESULTADO, ident, {"desfecho": JA_NO_SIRC, "motivo": motivo[:300]})
            return JA_NO_SIRC, motivo
        _auditar(db, RESULTADO, ident, {"desfecho": "RECUSADO", "motivo": motivo[:300]})
        return "RECUSADO", motivo
    _auditar(db, RESULTADO, ident, {"desfecho": "INCERTO"})
    return "INCERTO", "a resposta do SIRC não diz se aceitou"


def rodar(ctx, *, dormir=time.sleep, relogio=datetime.now) -> dict:
    """A rodada do processo na central. Sem as travas abertas, só mede."""
    par = ctx.parametros
    modo = GERAL if str(par.get("modo") or "").strip().upper() == GERAL else PILOTO
    piloto = set()
    for x in par.get("piloto_ids") or []:
        if str(x).strip().isdigit():
            piloto.add(int(x))
    limite = _numero(par.get("limite_por_rodada"), 3, 1, 10)
    with ctx.db.connect() as con:
        c = candidatos(con, agora=ctx.agora,
                       carencia_h=_numero(par.get("carencia_horas"), 2, 0, 240),
                       dias_max=_numero(par.get("dias_max"), 5, 1, 30))
    prontos = [p for p in c["prontos"] if modo == GERAL or int(p["assento_id"]) in piloto]
    achados = [{"modo": modo, "prontos": [int(p["assento_id"]) for p in c["prontos"]],
                "fora": c["fora"]}]
    medida = (f"{len(c['prontos'])} inclusão(ões) pronta(s)"
              + "".join(f"; {len(v)} {k}" for k, v in sorted(c["fora"].items())))

    def fim(situacao, texto, acoes=(), **extra):
        return {"situacao": situacao, "relato": f"SIRC automático ({modo}): {texto}"[:3000],
                "achados": achados, "acoes": list(acoes), **extra}

    if not ctx.pode_agir:
        return fim(SCH.OK, f"sem «pode agir»: só medi. {medida}.")
    parado = ctx.estado.get("parado")
    if parado and str(ctx.processo.get("alterado_em") or "") <= str(parado.get("em") or ""):
        return fim(SCH.ERRO, "PARADO desde " + str(parado.get("em")) + f": {parado.get('motivo')}. "
                   "Nada foi enviado. Confira e, para retomar, desligue e ligue o «pode agir». "
                   + medida + ".", estado=ctx.estado, erro="envio automático parado")
    if not prontos:
        return fim(SCH.OK, f"nada a enviar neste modo. {medida}.", estado={})
    cns = ctx.setting("serventia_cns").strip() or ctx.setting("ri_cns").strip()
    if not cns:
        return fim(SCH.AVISO, "o CNS da serventia não está cadastrado. Nada foi enviado.",
                   estado={})
    if not CRED.tem(CRED.SIRC, CRED.PRODUCAO, ctx.pasta_dados):
        return fim(SCH.AVISO, "a credencial do SIRC não está cadastrada (Administrativo → "
                   "Configurações → Centrais). Nada foi enviado.", estado={},
                   erro="credencial não cadastrada")
    acoes, contas, parou = [], {}, None
    for i, p in enumerate(prontos[:limite]):
        with ctx.db.connect() as con:
            faltam = SINT.segundos_que_faltam(con, relogio())
        if i or faltam:
            dormir(max(SIRC.INTERVALO_MINIMO_SEGUNDOS + 1 if i else 0,
                       faltam + 1 if faltam else 0))
        desfecho, motivo = _enviar_um(ctx.db, p, cns=cns, pasta=ctx.pasta_dados)
        contas[desfecho] = contas.get(desfecho, 0) + 1
        acoes.append({"acao": "envio ao SIRC", "assento_id": int(p["assento_id"]),
                      "desfecho": desfecho, "motivo": motivo[:300]})
        if desfecho in ("SOAP", "INCERTO"):
            parou = {"em": ctx.agora.isoformat(timespec="seconds"), "motivo": motivo[:300]}
            break
    texto = ", ".join(f"{n} {k}" for k, n in sorted(contas.items()))
    if contas.get(JA_NO_SIRC):
        texto += (f" ({contas[JA_NO_SIRC]} já estava(m) no SIRC com a mesma matrícula: "
                  "registrado(s) como «já no SIRC», saem da cobrança; confira no SIRC-Web "
                  "se o que está lá confere com o livro)")
    if parou:
        return fim(SCH.ERRO, f"PAREI: {parou['motivo']}. {texto}. Confira no SIRC-Web antes de "
                   "qualquer reenvio.", acoes, estado={"parado": parou}, erro=parou["motivo"])
    aviso = any(k != "ACEITO" for k in contas) or any(
        k in c["fora"] for k in ("já teve a tentativa automática", "matrícula repetida em outro assento"))
    return fim(SCH.AVISO if aviso else SCH.OK, f"{texto}. {medida} antes da rodada.", acoes,
               estado={})
