"""O ARQUIVO DE EMOLUMENTOS À CENPROT SEM O CLIQUE — PR012, fase 4, 09/12/2026.

POR QUE EXISTE
    A anuência da CENPROT se aprova pelo arquivo de emolumentos (Resolução n. 9
    de 2024): é ele que diz à Central quanto custa cancelar cada protesto vivo.
    O botão «Enviar à CENPROT pela API» existe desde 30/11; o roteiro cobra
    «protestos com chave lavrados depois do último envio», e quem esquecia era o
    clique. Esta rotina dá o clique.

É O PRIMEIRO ENVIO DA FASE 4 PORQUE É O MAIS SEGURO
    O arquivo é a **tabela inteira** dos protestos vivos com chave, e não um
    movimento: mandar o mesmo de novo só repete os mesmos preços. Por isso a
    falha de rede volta como FALHOU (tenta de novo, até 3 vezes no dia), e não
    como INCERTO, que pararia o envio até alguém conferir no portal.

A MESMA RÉGUA DA TELA
    - o arquivo é o de `protesto_cenprot.gerar_emolumentos`, o mesmo que baixa
      e que o botão manda;
    - arquivo vazio não se manda;
    - a resposta `{"status": false}` é recusa, ainda que venha num 201
      (`cenprot_api.enviar_custas`);
    - o envio grava `cenprot_custas_enviadas` na auditoria, a ação que o
      roteiro lê para saber o último envio.

AS TRAVAS
    - **Só manda quando há protesto com chave lavrado no dia do último envio
      ou depois** (`pendentes`). Sem novidade, não chama a Central.
    - **Só em dia útil**, e só com a credencial da CENPROT de produção.
    - **Um envio por conteúdo por dia** (`protesto_passos`, versão = dia + hash
      do arquivo), e teto de fábrica de 3 envios por dia.
    - **Sem «pode agir», só conta.**
"""
from __future__ import annotations

import base64
import hashlib
from typing import Any

import protesto_passos as PP

CODIGO = "PROTESTO_EMOLUMENTOS_CENPROT"
PASSO = "ENVIAR_EMOLUMENTOS"
#: O nome do robô na auditoria (`audit_logs.agente`).
AGENTE = "automação — emolumentos à CENPROT"
QUEM = "automação (emolumentos à CENPROT)"
#: A ação de auditoria do envio — a mesma da tela, que o roteiro lê.
ACAO_DO_ENVIO = "cenprot_custas_enviadas"
TETO_DE_FABRICA = 3

CATALOGO = (
    {"codigo": CODIGO,
     "nome": "Protesto — enviar o arquivo de emolumentos à CENPROT",
     "setor": "PROTESTO", "robo_oficial": "PROTESTO",
     "funcao": "protesto_emolumentos_automacao.enviar_os_emolumentos",
     "timeout_s": 300,
     "agenda": {"dias": [0, 1, 2, 3, 4], "horarios": ["12:00", "17:30"]},
     "parametros": {PP.PARAMETRO_DO_TETO: TETO_DE_FABRICA},
     "descricao": (
         "Quando há protesto com chave lavrado depois do último envio, manda à "
         "CENPROT, pela API, o arquivo de emolumentos — o mesmo do botão «Enviar à "
         "CENPROT pela API» —, que é o que aprova a anuência. ESCREVE NA CENTRAL. "
         "Só em dia útil. Só envia com «pode agir»; desligada, conta.")},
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


def ultimo_envio(con) -> str:
    """Quando o arquivo subiu pela última vez (pela tela ou pela rotina). Só LÊ."""
    from bd_nativo import banco
    linha = banco(con).um(
        "SELECT MAX(ts) AS ultimo FROM audit_logs WHERE action = %s", (ACAO_DO_ENVIO,))
    return str((linha or {}).get("ultimo") or "")


def pendentes(con) -> list[int]:
    """Os protestos com chave lavrados no dia do último envio ou depois. Só LÊ.

    A régua do roteiro (`protesto_roteiro`, «emolumentos») compara a data do
    ato com a HORA do envio: o protesto lavrado à tarde de um dia em que o
    arquivo subiu de manhã ficaria de fora até o próximo protesto. Aqui o dia
    do envio conta inteiro; o que já subiu com o mesmo conteúdo não sobe de
    novo (a versão do passo é dia + hash)."""
    from bd_nativo import banco
    return [int(l["id"]) for l in banco(con).ler(
        """SELECT DISTINCT t.id
             FROM pt_titulos t JOIN pt_atos a ON a.titulo_id = t.id
            WHERE t.situacao = 'PROTESTADO'
              AND TRIM(COALESCE(t.chave_cenprot, '')) <> ''
              AND a.tipo = 'PROTESTO' AND a.cancelado = 0
              AND COALESCE(a.origem, '') <> 'EOFICIO'
              AND substr(a.data_ato, 1, 10) >= %s
            ORDER BY t.id""", (ultimo_envio(con)[:10],))]


def _maiuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def _tem_credencial(contexto) -> bool:
    import centrais_cred as CRED
    return CRED.tem(CRED.CENPROT, CRED.PRODUCAO, contexto.pasta_dados)


def _enviar(nome: str, conteudo_b64: str, contexto) -> Any:
    """A porta da Central: uma função só, para o teste a trocar."""
    import cenprot_api as API
    import centrais_cred as CRED
    return API.enviar_custas(nome, conteudo_b64, CRED.PRODUCAO, pasta=contexto.pasta_dados)


def enviar_os_emolumentos(contexto) -> dict:
    """O processo PROTESTO_EMOLUMENTOS_CENPROT. Envia (com «pode agir») e conta."""
    import cenprot_api as API
    import protesto_cenprot as PCEN
    from ri_schema import eh_dia_util

    try:
        with contexto.db.connect() as con:
            novos = pendentes(con)
            ultimo = ultimo_envio(con)
    except Exception as erro:  # noqa: BLE001 — «não mediu» não é «nada a informar»
        texto = f"{type(erro).__name__}: {erro}"
        return {"situacao": "ERRO", "erro": texto[:500], "achados": [], "acoes": [],
                "relato": f"Não deu para ler os protestos desde o último envio: {erro}."[:600]}
    desde = f"desde o último envio ({ultimo[:16].replace('T', ' ')})" if ultimo else \
        "e nenhum envio registrado"
    if not novos:
        return {"situacao": "OK", "achados": [], "acoes": [],
                "relato": "Nenhum protesto com chave lavrado depois do último envio: "
                          "o arquivo da CENPROT já leva todos."}
    fila = f"{len(novos)} protesto(s) com chave lavrado(s) {desde}"
    achados = [{"titulos": novos}]
    if not contexto.pode_agir:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": f"{_maiuscula(fila)}. «Pode agir» está desligado: a rotina só "
                          "conta; ligue-o para ela mandar o arquivo."[:600]}
    if not eh_dia_util(contexto.hoje, contexto.feriados()):
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": f"{_maiuscula(fila)}. Hoje não é dia útil: a rotina não manda."[:600]}
    if not _tem_credencial(contexto):
        return {"situacao": "ERRO", "achados": achados, "acoes": [],
                "erro": "sem credencial da CENPROT de produção",
                "relato": f"{_maiuscula(fila)}. Não há credencial da CENPROT de produção "
                          "neste servidor: a rotina não manda."[:600]}
    try:
        casa = PCEN.identidade_da_casa({k: contexto.setting(k, "") for k in
                                        ("ibge_uf", "ibge_municipio", "ibge_cartorio")})
        uf = str(contexto.setting("ri_uf", "") or "MA").strip()
        with contexto.db.connect() as con:
            arquivo = PCEN.gerar_emolumentos(con, uf=uf, data=contexto.hoje.isoformat(),
                                             **casa)
    except PCEN.CenprotError as erro:
        return {"situacao": "ERRO", "erro": str(erro)[:500], "achados": achados,
                "acoes": [], "relato": f"{_maiuscula(fila)}. Não montou o arquivo: {erro}"[:600]}
    if not arquivo["linhas"]:
        # ARQUIVO VAZIO NÃO SE MANDA — a mesma recusa da tela.
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": (f"{_maiuscula(fila)}, mas nenhum entra no arquivo. "
                           + PCEN.frase_do_que_ficou_fora(arquivo))[:600]}

    conteudo = arquivo["conteudo"].encode("utf-8")
    versao = f"{contexto.hoje.isoformat()}-{hashlib.sha256(conteudo).hexdigest()[:12]}"
    with contexto.db.transaction() as con:
        passo = PP.comecar(con, processo=CODIGO, passo=PASSO, titulo_id=None,
                           versao=versao, teto=PP.teto_do_processo(contexto.processo),
                           agora=contexto.agora, quem=QUEM)
    if not passo["pode"] and (passo["passo"] or {}).get("situacao") == PP.FEITO:
        return {"situacao": "OK", "achados": achados, "acoes": [],
                "relato": f"O arquivo {arquivo['nome']} com este conteúdo já subiu hoje: "
                          "nada novo a mandar."}
    if not passo["pode"]:
        return {"situacao": "AVISO", "achados": achados, "acoes": [],
                "relato": f"{_maiuscula(fila)}. Não mandou: {passo['motivo']}."[:600]}
    chave = passo["chave"]
    try:
        resposta = _enviar(arquivo["nome"], base64.b64encode(conteudo).decode(), contexto)
    except API.CenprotError as erro:
        # A TABELA INTEIRA SE MANDA DE NOVO SEM DANO: a falha de rede ou a
        # recusa voltam como FALHOU, e a rodada seguinte tenta (até 3 vezes).
        with contexto.db.transaction() as con:
            PP.terminar(con, chave, PP.FALHOU, agora=contexto.agora, resultado=str(erro))
        return {"situacao": "ERRO", "erro": str(erro)[:500], "achados": achados,
                "acoes": [], "relato": f"{_maiuscula(fila)}. A CENPROT não recebeu "
                                       f"{arquivo['nome']}: {erro}"[:600]}
    with contexto.db.transaction() as con:
        PP.terminar(con, chave, PP.FEITO, agora=contexto.agora,
                    resultado=f"{arquivo['linhas']} título(s)", referencia=arquivo["nome"])
    _log(contexto, ACAO_DO_ENVIO, "pt_titulos", None,
         {"arquivo": arquivo["nome"], "linhas": arquivo["linhas"], "ambiente": "PRODUCAO",
          "resposta": str(resposta)[:300]})
    partes = [f"Arquivo {arquivo['nome']} subiu à CENPROT com {arquivo['linhas']} "
              f"título(s) ({fila})."]
    critica = resposta.get("feedback") if isinstance(resposta, dict) else None
    if critica:
        partes.append(f"A CENPROT aceitou com observações: {str(critica)[:200]}")
    if arquivo["fora"]:
        partes.append(PCEN.frase_do_que_ficou_fora(arquivo))
    return {"situacao": "AVISO" if (critica or arquivo["fora"]) else "OK",
            "relato": " ".join(partes)[:600], "achados": achados,
            "acoes": [{"acao": "mandou o arquivo de emolumentos à CENPROT",
                       "arquivo": arquivo["nome"], "linhas": arquivo["linhas"]}]}
