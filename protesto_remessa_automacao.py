"""A REMESSA DA CRA JÁ BAIXADA ENTRA SOZINHA — PR012, fase 2 (PR5), 02/12/2026.

POR QUE EXISTE
    Baixar e receber são dois passos, e só o primeiro fala com a Central. A
    remessa de 05/11/2026 ficou cinco dias baixada sem entrar; a de 30/11, três
    horas e meia. Desde o PR #596 a verificação da CRA acusa a cópia esquecida
    (`protesto_cra_recebidas`). Esta rotina dá o passo que faltava: recebe a
    cópia que já está no servidor, **sem baixar nada de novo**.

O QUE ELA FAZ (só com «pode agir»)
    Para cada cópia em `Protesto/RemessasCRA` com lote que não entrou — a
    mesma régua da verificação (`protesto_cra_recebidas.por_receber`) —, faz o
    que o botão «Receber» da tela faz, na mesma ordem:

      1. recebe o arquivo inteiro (`protesto_remessa.receber_xml`): cadastra,
         aponta e gera a confirmação, numa transação só;
      2. gera o andamento de cada apresentante (`andamentos_do_recebimento`,
         que a rota da tela também usa);
      3. entrega confirmação e andamento à CRA **se o envio automático estiver
         ligado** nas configurações (`protesto_cra_envio.enviar_pos_remessa`,
         o mesmo da tela). Desligado, ficam pendentes na tela do retorno.

    Desligado («pode agir» apagado), ela só conta e diz o que faria.

AS TRAVAS
    - **Só em dia útil**: o apontamento leva a data de hoje, e apontar em
      feriado seria ato com data errada. No feriado a rodada só avisa.
    - **Uma vez por cópia** (`protesto_passos`): a chave é o sha256 da cópia.
      O recebimento e o «feito» gravam na mesma transação: ou os dois ficam,
      ou nenhum. Lote que já entrou é recusado pelo próprio recebimento.
    - **Teto do dia** (`teto_do_dia` nos parâmetros; de fábrica, 3 cópias).
    - **Não sela e não cobra**: os títulos entram sem selo, como pelo botão.
      Selar é do escrevente (decisão D2 do titular, 01/12/2026).

O RELATO FALA EM NÚMEROS: cópia (começo do sha256), lotes, títulos, remessa.
Nome de devedor e de apresentante ficam no banco.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import protesto_passos as PP

CODIGO = "PROTESTO_RECEBER_REMESSA"
#: O passo em `pt_passos`; a versão do fato é o sha256 da cópia.
PASSO = "RECEBER_REMESSA"
#: Quem aparece em `pt_remessas.recebida_por` e nos atos do recebimento.
QUEM_RECEBE = "automação (recebimento da remessa da CRA)"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — recebimento da remessa da CRA"
#: Quantas cópias a rotina recebe por dia, de fábrica. Num dia normal é uma.
TETO_DE_FABRICA = 3

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — receber a remessa da CRA já baixada",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_remessa_automacao.receber_as_copias",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "intervalo_min": 15,
                "janela": ["08:00", "17:00"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Recebe sozinha a remessa da CRA que já foi baixada e ficou na cópia do "
         "servidor: cadastra, aponta, gera confirmação e andamento, e os entrega à "
         "CRA se o envio automático estiver ligado — o mesmo que o botão «Receber». "
         "Não baixa de novo, não sela e não cobra. Só em dia útil. Só recebe com "
         "«pode agir»; desligada, conta.")},
)


def _raiz_dos_arquivos(contexto) -> Path:
    """A pasta dos arquivos da casa, pela regra de `app.archive_root` — a
    mesma que a verificação da CRA usa (`automacao_processos._remessas_baixadas`)."""
    import modo_reserva as MRES
    raiz = MRES.raiz_dos_arquivos() if MRES.ativo() else None
    if raiz is None:
        configurada = contexto.setting("archive_root", "").strip()
        raiz = (Path(configurada).expanduser() if configurada
                else Path(contexto.pasta_dados) / "arquivos")
    return Path(raiz)


def andamentos_do_recebimento(transacao: Callable[[], Any], recebido: dict, *,
                              dia: str, agora: str, marca: str | None,
                              usuario: str | None) -> tuple[list, list]:
    """O andamento de cada apresentante do que acabou de entrar. ESCREVE.

    É o que a rota «Receber» faz logo depois do recebimento (ordem do oficial
    em 31/08/2026: «sempre que recebe remessa, precisa gerar o andamento») e
    agora mora aqui, para a tela e a rotina fazerem o mesmo. UM POR
    APRESENTANTE; uma transação curta para cada. **Falhar aqui não desfaz o
    recebimento**: o andamento que não sair fica pendente na tela do retorno.

    Devolve `(andamentos, sem_andamento)`: `[(codigo, andamento)]` e
    `[(codigo, motivo)]`.
    """
    import protesto_arquivo as PA
    import protesto_retorno as PRE
    andamentos, sem_andamento = [], []
    for codigo in dict.fromkeys(l["apresentante_codigo"] for l in recebido["lotes"]):
        try:
            with transacao() as con:
                a = PRE.gerar_andamento(con, apresentante_codigo=codigo, dia=dia,
                                        agora=agora, marca=marca, usuario=usuario)
            andamentos.append((codigo, a))
        except (PRE.RetornoError, PA.ArquivoError) as erro:
            sem_andamento.append((codigo, str(erro)))
    return andamentos, sem_andamento


def _log(contexto, acao: str, entidade: str, ident: Any, detalhes: dict) -> None:
    """Auditoria do robô, fora de transação: sem usuário, com `agente` e
    `a_mando_de` (a regra de 26/10/2026)."""
    log = getattr(contexto.db, "log", None)
    if log is None:
        return
    import identidade_do_robo as IDR
    log(None, "automação", acao, entidade, ident, {**detalhes, "pela_rotina": CODIGO},
        agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)


def _erro(relato: str, erro: Exception | str, acoes: list | None = None) -> dict:
    texto = erro if isinstance(erro, str) else f"{type(erro).__name__}: {erro}"
    return {"situacao": "ERRO", "relato": relato[:600], "erro": texto[:500],
            "achados": [], "acoes": list(acoes or [])}


def _receber_uma(contexto, raiz: Path, item: dict, *, teto: int | None) -> dict:
    """Uma cópia: começa o passo, recebe, anda e entrega. ESCREVE.

    Devolve `{"recebida": bool, "falhou", "motivo", "acao", "avisos"}`.
    """
    import centrais_cred as CRED
    import protesto_arquivo as PA
    import protesto_cra_envio as PCRAENV
    import protesto_cra_imagens as PCIMG
    import protesto_cra_xml as PCRAXML
    import protesto_remessa as PRM
    from ri_web import data_por_extenso
    from serventia import dados as dados_serventia

    agora: datetime = contexto.agora
    momento = agora.replace(microsecond=0).isoformat()   # o formato de `db.now()`
    copia = item["copia"]
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=None,
                           versao=item["token"], teto=teto, agora=agora, quem=QUEM_RECEBE)
    if not passo["pode"]:
        return {"recebida": False, "motivo": f"cópia {copia}: {passo['motivo']}"}
    chave = passo["chave"]
    try:
        bruto = PCIMG.caminho_xml(raiz, item["token"]).read_bytes()
        # O RECEBIMENTO E O «FEITO» NA MESMA TRANSAÇÃO: se a máquina cair no
        # meio, os dois se desfazem juntos e o passo fica EM_CURSO — a
        # retomada o põe para conferir, e o lote não entra duas vezes.
        with contexto.db.transaction() as con:
            r = PRM.receber_xml(
                con, bruto, ambiente=CRED.PRODUCAO, agora=momento,
                data_extenso=data_por_extenso(agora.date()),
                sv=dados_serventia(contexto.db.get_settings), nome_arquivo=None,
                apontar=True, marca=None, usuario=QUEM_RECEBE,
                pasta_de_arquivos=raiz, usuario_id=None)
            PP.terminar(con, chave, PP.FEITO, agora=agora,
                        resultado=f"{r['recebidos']} título(s), {r['apontados']} apontado(s)",
                        referencia=",".join(str(x) for x in r["remessas"]))
    except (PCRAXML.RemessaXmlError, PRM.RemessaError, PCIMG.ImagemCraError,
            PA.ArquivoError, OSError, ValueError) as erro:
        # A TRANSAÇÃO SE DESFEZ: nada entrou, e a falha é certa.
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=agora, resultado=str(erro))
        return {"recebida": False, "falhou": True, "motivo": f"cópia {copia} não entrou: {erro}"}
    except Exception as erro:  # noqa: BLE001 — a transação também se desfez
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=agora,
                        resultado=f"{type(erro).__name__}: {erro}")
        return {"recebida": False, "falhou": True,
                "motivo": f"cópia {copia} não entrou: {type(erro).__name__}: {erro}"}

    for lote in r["lotes"]:
        _log(contexto, "PROTESTO_REMESSA", "pt_remessas", lote["remessa_id"],
             {"apresentante": lote["apresentante_codigo"], "recebidos": lote["recebidos"],
              "apontados": lote["apontados"], "recusados": lote["recusados"],
              "confirmacao_id": lote["confirmacao_id"], "copia": copia})
    avisos: list[str] = []
    andamentos, sem_andamento = andamentos_do_recebimento(
        contexto.db.transaction, r, dia=agora.date().isoformat(), agora=momento,
        marca=None, usuario=QUEM_RECEBE)
    for codigo, a in andamentos:
        _log(contexto, "PROTESTO_ANDAMENTO", "pt_retornos", a["andamento_id"],
             {"apresentante": codigo, "titulos": len(a["atos"]), "de": "remessa recebida"})
    for codigo, motivo in sem_andamento:
        avisos.append(f"o andamento do apresentante {codigo} não saiu ({motivo}); "
                      "fica pendente na tela do retorno")

    enviados = 0
    try:
        envio = PCRAENV.enviar_pos_remessa(
            contexto.db.transaction, lotes=r["lotes"], andamentos=andamentos,
            ambiente=PCRAENV.ambiente_da_remessa(r["lotes"][0] if r["lotes"] else {}),
            ler_config=contexto.db.get_setting, pasta=contexto.pasta_dados,
            usuario=QUEM_RECEBE)
    except Exception as erro:  # noqa: BLE001 — o recebimento fica; o envio, pendente
        envio = None
        avisos.append(f"a entrega à CRA não concluiu ({type(erro).__name__}: {erro}); "
                      "confira na Central antes de repetir pela tela do retorno")
    if envio and envio.get("auto") and not envio.get("motivo"):
        for x in envio.get("enviados") or []:
            _log(contexto, "CRA_ENVIO", "pt_retornos", x["retorno_id"],
                 {"operacao": x["operacao"], "ambiente": x["ambiente"],
                  "nome": x["nome_arquivo"], "codigo": x.get("codigo")})
        for f in envio.get("falhas") or []:
            _log(contexto, "CRA_ENVIO_RECUSADO" if f.get("recusado") else "CRA_ENVIO_FALHA",
                 "pt_retornos", f["retorno_id"],
                 {"operacao": f["operacao"], "erro": f["erro"], "codigo": f.get("codigo")})
            avisos.append(f"a CRA não aceitou {f['operacao']} ({f['erro']}); confira "
                          "na Central antes de repetir")
        enviados = len(envio.get("enviados") or [])
    elif envio and envio.get("motivo"):
        avisos.append(f"confirmação e andamento não foram entregues: {envio['motivo']}")
    acao = {"acao": "recebeu a remessa já baixada", "copia": copia,
            "remessas": r["remessas"], "lotes": len(r["lotes"]),
            "titulos": r["recebidos"], "apontados": r["apontados"],
            "recusados": r["recusados"], "entregues_a_cra": enviados}
    return {"recebida": True, "acao": acao, "avisos": avisos}


def receber_as_copias(contexto) -> dict:
    """O processo PROTESTO_RECEBER_REMESSA. Recebe (com «pode agir») e conta."""
    import protesto_cra_recebidas as CREC
    from ri_schema import eh_dia_util

    try:
        raiz = _raiz_dos_arquivos(contexto)
        with contexto.db.connect() as con:
            medida = CREC.por_receber(
                con, raiz, agora=contexto.agora,
                dias=int(contexto.parametros.get("dias_das_copias") or CREC.DIAS))
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a receber»
        return _erro(f"Não deu para ver se há remessa da CRA baixada e não recebida: "
                     f"{erro}. Confira em Protesto → Remessa da CRA.", erro)

    legiveis = [x for x in medida["nao_recebidas"] if not x.get("ilegivel")]
    falta = CREC.frase(medida)
    if not falta:
        return {"situacao": "OK", "relato": "Nenhuma remessa da CRA baixada esperando "
                "recebimento.", "achados": [], "acoes": []}
    achados = [{k: v for k, v in x.items() if k != "token"} for x in medida["nao_recebidas"]]
    if medida["sem_copia"]:
        achados.append({"baixadas_sem_copia": medida["sem_copia"]})
    if not legiveis:
        return {"situacao": "AVISO", "relato": f"{falta}. Isto a rotina não recebe sozinha."[:600],
                "achados": achados, "acoes": []}
    if not contexto.pode_agir:
        return {"situacao": "AVISO",
                "relato": (f"{falta}. «Pode agir» está desligado: a rotina só conta; "
                           "ligue-o para ela receber a cópia sozinha.")[:600],
                "achados": achados, "acoes": []}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO",
                "relato": (f"{falta}. Hoje ({contexto.hoje:%d/%m/%Y}) não é dia útil, e a "
                           "rotina não aponta em dia sem expediente: o apontamento "
                           "levaria a data de hoje.")[:600],
                "achados": achados, "acoes": []}

    teto = PP.teto_do_processo(contexto.processo)
    acoes, nao, avisos, falhas = [], [], [], 0
    for item in legiveis:
        feito = _receber_uma(contexto, raiz, item, teto=teto)
        if feito["recebida"]:
            acoes.append(feito["acao"])
            avisos.extend(feito["avisos"])
        else:
            nao.append(feito["motivo"])
            falhas += 1 if feito.get("falhou") else 0
    partes = []
    if acoes:
        partes.append("Recebida(s) agora: " + "; ".join(
            f"cópia {a['copia']}, {a['lotes']} lote(s), {a['titulos']} título(s), "
            f"{a['apontados']} apontado(s)"
            + (f", {a['recusados']} recusado(s) pelo contrato" if a["recusados"] else "")
            for a in acoes) + ".")
    if nao:
        partes.append("Não recebida(s): " + "; ".join(nao) + ".")
    if avisos:
        partes.append("Atenção: " + "; ".join(avisos) + ".")
    restantes = len(legiveis) - len(acoes)
    if len(medida["nao_recebidas"]) > len(legiveis) or medida["sem_copia"]:
        partes.append("Há ainda cópia que o leitor não abriu ou download sem cópia: "
                      "veja Protesto → Remessa da CRA.")
    # ERRO SÓ QUANDO O RECEBIMENTO FALHOU; o teto e o passo já feito são aviso.
    situacao = "ERRO" if falhas else ("AVISO" if nao or avisos or restantes else "OK")
    if not partes:
        partes.append(falta)
    return {"situacao": situacao, "relato": " ".join(partes)[:600],
            "achados": achados, "acoes": acoes}
