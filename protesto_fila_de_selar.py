"""A FILA DE SELAR DO PROTESTO — PR012, fase 5 (PR13), 16/12/2026.

POR QUE EXISTE
    Decisões do titular de 01/12/2026 (D2 e D3): «Robo faz tudo, menos sela. Daí
    o robo facilita e prepara para o escrevente apenas tomar a decisao e selar».
    O selo em lote já existia, mas em três telas: os protestos em «A protestar»
    (`protesto_selo_em_lote`), as intimações em «Avisos»
    (`protesto_selo_intimacao`) e os desfechos pagos na lista de títulos
    (`protesto_selo_do_desfecho`). Com a automação lavrando, o escrevente
    precisa de UM lugar que diga o que espera o clique dele, o que trava e
    quem sela.

O QUE ESTE MÓDULO FAZ — SÓ LÊ
    `quadro` junta as três filas, sem mudar a régua de nenhuma (cada uma
    continua decidindo o que é selável e o que fica de fora), e acrescenta:
      - **o prazo da CRA** de cada ato: o ato sem selo segura o retorno, que
        tem de entrar até as 11h30 do dia útil seguinte
        (`protesto_retorno_automacao.prazo_do_ato`, a mesma conta da rotina do
        retorno). O vencido vem primeiro;
      - **quem lavrou**: o ato preparado pela automação aparece marcado, para
        o escrevente saber que o clique dele é a primeira mão de gente no ato;
      - **as exceções no topo**: o que segura o retorno vencido ou vencendo
        hoje, o que ficou de fora de cada fila (com o motivo dela) e o
        desfecho que espera o caixa;
      - **o instrumento** (PR14): o protesto selado sem instrumento e o
        instrumento que espera o A3. O selo do protesto dado pela fila já
        emite o instrumento (a rota `/protesto/selar-pendentes` com
        `voltar=fila`); o que falhou ou foi selado por outra tela aparece aqui;
      - **a certidão pedida pela CENPROT** (PR15): cada pedido sem resposta,
        com a busca já feita e o tipo que cabe; emitir e selar são o clique da
        pessoa em «Certidão de protesto», como sempre;
      - **quem sela** (D6): o responsável do setor do Protesto, o substituto
        dele e, sem os dois, a Gestão, que só avisa o titular. A tela mostra a
        ordem; não há cadastro de falta, e ela não adivinha quem faltou.

O QUE ESTE MÓDULO NÃO FAZ
    Não sela, não prepara e não escreve. Os botões da tela postam nas mesmas
    rotas de sempre (`/protesto/selar-pendentes`, `/protesto/selar-intimacoes`,
    `/protesto/selar-desfecho`), que recusam a conta de robô (403) e o
    domínio recusa de novo (`preparar(eh_robo=...)`).
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from bd_nativo import banco

#: As três filas, na ordem da tela. `rota` é o endpoint do botão de selar.
FILAS = (
    {"chave": "protesto", "nome": "Protestos lavrados sem selo",
     "rota": "protesto_selar_pendentes",
     "frase": "O clique sela e deixa o emolumento devido; dinheiro não entra agora."},
    {"chave": "intimacao", "nome": "Intimações lavradas sem selo",
     "rota": "protesto_selar_intimacoes",
     "frase": "O clique sela e deixa o 17.2 devido; dinheiro não entra agora."},
    {"chave": "desfecho", "nome": "Desistências e cancelamentos pagos sem selo",
     "rota": "protesto_selar_desfecho",
     "frase": "O emolumento já está no caixa; o clique só sela."},
)

SETOR = "PROTESTO"
SETOR_DO_GESTOR = "GESTAO"


def feriados_da_casa(con) -> set[date]:
    """Os feriados locais — a mesma lista do tríduo, do aviso e do roteiro."""
    from ri_schema import ler_feriados_locais
    bd = banco(con)
    if not bd.tem_tabela("settings"):
        return set()
    linha = bd.um("SELECT value FROM settings WHERE key = %s", ("ri_feriados_locais",))
    return ler_feriados_locais(((linha or {}).get("value")) or "")


def _prazos_da_cra(con, *, agora: datetime, feriados: set) -> dict[int, datetime]:
    """ato_id → prazo do retorno, para os atos sem selo que esperam retorno."""
    import protesto_retorno_automacao as PRA
    medido = PRA.medir(con, agora=agora, feriados=feriados)
    return {int(a["ato_id"]): a["prazo"] for a in medido["sem_selo"]
            if a.get("prazo") is not None}


def _da_automacao(con, ids: list[int]) -> set[int]:
    """Os atos que a automação lavrou. SÓ LÊ."""
    import protesto as PT
    if not ids:
        return set()
    marcas = ", ".join(["%s"] * len(ids))
    return {int(l["id"]) for l in banco(con).ler(
        f"SELECT id FROM pt_atos WHERE origem = %s AND id IN ({marcas})",
        (PT.ORIGEM_DA_AUTOMACAO, *ids))}


def _quem(con, user_id: Any) -> dict:
    if not user_id:
        return {}
    linha = banco(con).um(
        "SELECT id, full_name, active FROM users WHERE id = %s", (int(user_id),))
    if not linha or not int(linha.get("active") or 0):
        return {}
    return {"user_id": int(linha["id"]), "nome": str(linha.get("full_name") or "")}


def quem_sela(con) -> list[dict]:
    """A ordem de D6: responsável do Protesto, substituto, Gestão. SÓ LÊ.

    Cada linha: `{"papel", "user_id", "nome", "o_que_faz"}`. Quem não está
    cadastrado (ou está inativo) fica de fora, e a lista diz o que falta.
    """
    bd = banco(con)
    if not bd.tem_tabela("ge_responsaveis"):
        return []
    linhas = {l["setor"]: l for l in bd.ler(
        "SELECT setor, user_id, substituto_id FROM ge_responsaveis WHERE setor IN (%s, %s)",
        (SETOR, SETOR_DO_GESTOR))}
    protesto = linhas.get(SETOR) or {}
    gestao = linhas.get(SETOR_DO_GESTOR) or {}
    ordem = (
        ("Escrevente do Protesto", protesto.get("user_id"), "decide e sela"),
        ("Substituto do Protesto", protesto.get("substituto_id"),
         "decide e sela quando o escrevente falta"),
        ("Gestão", gestao.get("user_id"),
         "sem os dois, avisa o titular, que decide, sela e assina"),
    )
    saida = []
    for papel, uid, o_que_faz in ordem:
        pessoa = _quem(con, uid)
        saida.append({"papel": papel, "o_que_faz": o_que_faz,
                      "user_id": pessoa.get("user_id"), "nome": pessoa.get("nome") or ""})
    return saida


def instrumentos(con) -> dict:
    """O que vem depois do selo do protesto (PR14): o instrumento. SÓ LÊ.

    `a_emitir` é o protesto selado sem instrumento (a régua é a da rotina do
    instrumento, `protesto_instrumento_automacao.medir`); `a_assinar`, o
    instrumento emitido que espera o A3 (`protesto_instrumento.a_assinar`).
    Quem assina é gente, com o A3, em Protesto → Instrumentos.
    """
    import protesto_instrumento as PI
    import protesto_instrumento_automacao as PIA
    bd = banco(con)
    vazio = {"a_emitir": [], "a_assinar": [], "limite": PI.LIMITE_DO_LOTE_DE_EMISSAO}
    if not bd.tem_tabela("pt_instrumentos"):
        return vazio
    ids = PIA.medir(con)["a_emitir"]
    a_emitir = []
    if ids:
        marcas = ", ".join(["%s"] * len(ids))
        a_emitir = [dict(l) for l in bd.ler(
            f"""SELECT t.id AS titulo_id, t.numero_titulo, t.protocolo,
                       (SELECT d.nome FROM pt_devedores d WHERE d.titulo_id = t.id
                         ORDER BY d.id LIMIT 1) AS devedor
                  FROM pt_titulos t WHERE t.id IN ({marcas}) ORDER BY t.id""",
            tuple(ids))]
    a_assinar = ([dict(l) for l in PI.a_assinar(con)]
                 if bd.tem_tabela("as_documentos") else [])
    return {**vazio, "a_emitir": a_emitir, "a_assinar": a_assinar}


def certidoes_pedidas(con, *, hoje: str) -> list[dict]:
    """Os pedidos de certidão da CENPROT ainda sem resposta, com a busca pronta
    (PR15). SÓ LÊ.

    A Central manda o titular em `dados_certidao.nm_nome` e
    `dados_certidao.nm_nr_documento` (swagger 2.1.0, `/v2/certidoes`, medido na
    cópia de 24/11/2026). Aqui se faz a mesma busca da tela «Certidão de
    protesto» (`protesto_certidao.buscar` e `tipo_para`, com o período de
    fábrica) para o escrevente ver o que cabe antes de abrir. **Emitir e selar
    continuam sendo o clique da pessoa naquela tela** — a certidão nasce com o
    selo, no mesmo POST, e o robô não sela. Quando já há certidão não cancelada
    do mesmo documento depois do pedido, a ficha diz qual, para a resposta
    subir pela pendência.
    """
    import json
    import re

    import cn_schema as CN
    import protesto_certidao as PCE
    bd = banco(con)
    if not bd.tem_tabela("cn_pendencias"):
        return []
    linhas = bd.ler(
        """SELECT id, codigo, teor, situacao, baixada_em FROM cn_pendencias
            WHERE especie = %s AND situacao NOT IN (%s, %s)
            ORDER BY baixada_em, id""",
        (CN.CERTIDAO, CN.ENVIADA, CN.DISPENSADA))
    desde = PCE.data_limite(hoje)
    saida = []
    for linha in linhas:
        try:
            teor = json.loads(linha.get("teor") or "{}")
        except ValueError:
            teor = {}
        teor = teor if isinstance(teor, dict) else {}
        dados = teor.get("dados_certidao") if isinstance(teor.get("dados_certidao"), dict) else {}
        nome = str(dados.get("nm_nome") or "").strip()
        documento = re.sub(r"\D", "", str(dados.get("nm_nr_documento") or ""))
        pedido_em = str(teor.get("dt_pedido") or linha.get("baixada_em") or "")[:10]
        ficha = {"pendencia_id": int(linha["id"]), "codigo": str(linha.get("codigo") or ""),
                 "pedido_em": pedido_em, "status": str(teor.get("nm_status") or ""),
                 "situacao": str(linha.get("situacao") or ""), "nome": nome,
                 "documento": documento,
                 "documento_formatado": PCE.formatar_documento(documento) if documento else "",
                 "achados": 0, "cabivel": "", "falta": "", "emitida": None}
        if not nome or not PCE.tipo_do_documento(documento):
            ficha["falta"] = ("o pedido não trouxe o nome e o CPF/CNPJ do titular; "
                              "abra a pendência")
        else:
            try:
                achados = PCE.buscar(con, nome=nome, documento=documento, desde=desde)
                ficha["achados"] = len(achados)
                ficha["cabivel"] = PCE.tipo_para(achados)
            except PCE.CertidaoError as erro:
                ficha["falta"] = str(erro)
            emitida = bd.um(
                """SELECT id, numero, ano, tipo, selo FROM pt_certidoes
                    WHERE documento = %s AND COALESCE(cancelada, 0) = 0
                      AND substr(emitida_em, 1, 10) >= %s
                    ORDER BY id DESC LIMIT 1""", (documento, pedido_em))
            ficha["emitida"] = dict(emitida) if emitida else None
        saida.append(ficha)
    return saida


def _marcar(fichas: list[dict], *, prazos: dict[int, datetime],
            robo: set[int], agora: datetime) -> list[dict]:
    """Prazo, vencido e quem lavrou em cada ficha; o vencido primeiro."""
    saida = []
    for f in fichas:
        prazo = prazos.get(int(f["ato_id"]))
        saida.append({**f,
                      "prazo": prazo.strftime("%d/%m %H:%M") if prazo else "",
                      "vencido": bool(prazo and agora > prazo),
                      "vence_hoje": bool(prazo and agora <= prazo
                                         and prazo.date() == agora.date()),
                      "da_automacao": int(f["ato_id"]) in robo})
    nunca = datetime.max
    return sorted(saida, key=lambda f: (
        not f["vencido"], prazos.get(int(f["ato_id"])) or nunca, int(f["ato_id"])))


def quadro(con, *, agora: datetime, feriados: set | None = None) -> dict:
    """As três filas, as exceções no topo e quem sela. SÓ LÊ."""
    import protesto_selo_do_desfecho as PSD
    import protesto_selo_em_lote as PSL
    import protesto_selo_intimacao as PSI

    hoje = agora.date().isoformat()
    if feriados is None:
        feriados = feriados_da_casa(con)
    lidas = {"protesto": PSL.pendentes(con, hoje=hoje),
             "intimacao": PSI.pendentes(con, hoje=hoje),
             "desfecho": PSD.pendentes(con)}
    prazos = _prazos_da_cra(con, agora=agora, feriados=feriados)
    ids = [int(f["ato_id"]) for lida in lidas.values()
           for f in (lida.get("selaveis") or []) + (lida.get("de_fora") or [])
           + (lida.get("esperando") or [])]
    robo = _da_automacao(con, ids)

    filas, de_fora, esperando = [], [], []
    for modelo in FILAS:
        lida = lidas[modelo["chave"]]
        selaveis = _marcar(lida.get("selaveis") or [], prazos=prazos, robo=robo, agora=agora)
        fora = _marcar(lida.get("de_fora") or [], prazos=prazos, robo=robo, agora=agora)
        espera = _marcar(lida.get("esperando") or [], prazos=prazos, robo=robo, agora=agora)
        filas.append({**modelo, "selaveis": selaveis, "limite": lida.get("limite")})
        de_fora += [{**f, "fila": modelo["nome"]} for f in fora]
        esperando += [{**f, "fila": modelo["nome"]} for f in espera]

    todos = [f for fila in filas for f in fila["selaveis"]] + de_fora + esperando
    segurando = sorted((f for f in todos if f["vencido"] or f["vence_hoje"]),
                       key=lambda f: (not f["vencido"], int(f["ato_id"])))
    return {
        "filas": filas,
        "excecoes": {"segurando_o_retorno": segurando, "de_fora": de_fora,
                     "esperando_o_caixa": esperando},
        "quem_sela": quem_sela(con),
        "instrumentos": instrumentos(con),
        "certidoes": certidoes_pedidas(con, hoje=hoje),
        "total_selavel": sum(len(f["selaveis"]) for f in filas),
        "vencidos": sum(1 for f in segurando if f["vencido"]),
        "agora": agora.strftime("%d/%m/%Y %H:%M"),
    }
