"""O SELO RETIFICADOR DO REGISTRO DE IMÓVEIS — 03/12/2026.

O CASO. O selo 27717 (AV-5 da matrícula 2874, 17/11/2026) saiu com a base de
cálculo cem vezes maior: Total de R$ 11.977,56 declarado ao Tribunal, quando o
item pago no caixa era de R$ 2.795,50. O titular decidiu retificar no Portal
do Selo do TJMA — e o Portal, para retificar, pede o número do selo
retificador JÁ EMITIDO.

AS DUAS ORDENS SE TRAVAVAM. Até aqui o sistema só emitia selo novo para um ato
que já tinha selo depois de o antigo constar «cancelado no Portal»
(`ato_selado.registrar_cancelamento_no_portal`): é isso que faz a tentativa do
SID andar (`ato_selado.proxima_tentativa`). Usar esse registro antes da
retificação seria declarar no sistema o que ainda não aconteceu no Portal.

O FLUXO DAQUI:
  1. `preparar` — o selo antigo fica «a retificar no Portal» (situação
     EMITINDO em `sd_selos_retificacoes`). Ele NÃO é cancelado: continua vivo
     no razão e nas contas. O caminho do selo passa a tratá-lo como fora do
     SID (`ato_selado.selos_em_retificacao`), e o selo novo sai pela tentativa
     seguinte, pela rota de sempre — trava LX16 e conferência do Total
     incluídas.
  2. A COBERTURA NÃO SE COBRA DE NOVO. A cobertura do caixa é do ATO (a
     referência do selo), e não do número do selo: o item que pagou o selo
     antigo é o que paga o novo (ITEM_PAGO, o mesmo item, o mesmo valor). A
     unidade gasta pelo ato não volta ao protocolo e não é gasta outra vez: o
     ato continua um só, e o dinheiro também. A conferência do Total
     (`ato_selado.total_diverge_do_item`) roda contra ESSE item antes do
     aparelho.
  3. `concluir` — o selo novo saiu: a retificação fica A_RETIFICAR_NO_PORTAL,
     com o número do retificador, e o ato passa a mostrar o selo novo (o QR do
     antigo sai do ato, como no cancelamento).
     `falhou` — o selo novo não saiu: a retificação fica FALHOU, e o antigo
     volta a ser o selo do SID, como antes.
  4. `confirmar_no_portal` — a pessoa retificou no Portal: o selo antigo fecha
     como RETIFICADO (no razão, cancelado com o motivo «retificado no Portal do
     Selo pelo selo X») e sai das contas.

A corrente de hash do RI não muda: o selo não entra em `ri_schema.hash_ato`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

import ato_selado as AS
from bd_nativo import banco

#: Só o Registro de Imóveis, por ora: é onde o selo tem base de cálculo
#: digitada, e onde o caso aconteceu.
TABELAS = ("ri_atos",)

#: Quanto tempo a retificação pode ficar EMITINDO antes de ser tida como
#: pedido que caiu no meio (o mesmo prazo da reserva da cobertura).
PRAZO_DO_PEDIDO_EM_SEGUNDOS = AS.PRAZO_DA_RESERVA_EM_SEGUNDOS


class RetificacaoRecusada(AS.AtoError):
    """O selo retificador não pode ser pedido: o recado diz por quê."""


def _agora() -> str:
    return datetime.now().replace(microsecond=0).isoformat()


def _total_do_texto(texto: Any) -> int | None:
    """O «Total R$» que o selo declara, em centavos, ou None. Só calcula."""
    import selo as SELO
    lido = SELO.ler_texto(texto) if str(texto or "").strip() else {}
    total = lido.get("total")
    return None if total is None else int(round(float(total) * 100))


def frase_dos_valores(texto: Any) -> str | None:
    """«Total R$ … Emol R$ …» lidos do texto do selo, como o ato guarda. Só calcula."""
    import selo as SELO
    from caixa_schema import reais
    lido = SELO.ler_texto(texto) if str(texto or "").strip() else {}
    partes = []
    for rotulo, chave in (("Total", "total"), ("Emol", "emolumentos")):
        if lido.get(chave) is not None:
            partes.append(f"{rotulo} R$ {reais(int(round(float(lido[chave]) * 100)))}")
    return " ".join(partes) or None


def retificacoes_do_ato(con, tabela: str, ato_id: int) -> list[dict]:
    """As retificações do ato, da mais nova para a mais velha. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("sd_selos_retificacoes"):
        return []
    return bd.ler("""SELECT * FROM sd_selos_retificacoes
                      WHERE tabela = %s AND ato_id = %s ORDER BY id DESC""",
                  (str(tabela), int(ato_id)))


def pendentes(con) -> list[dict]:
    """Os retificadores emitidos que ainda esperam a retificação no Portal. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("sd_selos_retificacoes"):
        return []
    return bd.ler("""SELECT * FROM sd_selos_retificacoes WHERE situacao = %s
                      ORDER BY emitido_em, id""", (AS.RETIFICACAO_A_RETIFICAR,))


def pendente_do_ato(con, tabela: str, ato_id: int) -> dict | None:
    """A retificação aberta do ato (EMITINDO ou A_RETIFICAR_NO_PORTAL), ou None."""
    for r in retificacoes_do_ato(con, tabela, ato_id):
        if r["situacao"] in AS.RETIFICACAO_ABERTA:
            return r
    return None


def cobertura_do_selo(con, selo: dict) -> dict | None:
    """A cobertura do caixa do ato deste selo, com o item. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela("cx_selo_coberturas") or not selo.get("referencia"):
        return None
    grafias = AS.grafias_da_referencia(selo["referencia"], selo.get("tabela"),
                                       selo.get("ato_id"))
    return AS._cobertura_gravada(bd, grafias)


def item_da_cobertura(con, cobertura: dict | None) -> dict | None:
    """O item de protocolo que paga o selo do ato, com o número do protocolo."""
    if not cobertura or cobertura.get("item_id") is None:
        return None
    return banco(con).um(
        """SELECT i.*, p.numero AS protocolo_numero FROM cx_protocolo_atos i
             LEFT JOIN cx_protocolos p ON p.id = i.protocolo_id WHERE i.id = %s""",
        (int(cobertura["item_id"]),))


def previa(con, *, codigo_tj: Any, base_centavos: int) -> dict | None:
    """O Total que o selo novo vai declarar, pela faixa. Só LÊ.

    A mesma conta do envelope do ato do RI (`ri_web._selar_o_ato_do_ri`): o
    item de faixa vai ao TJ como o item (16.45.33 → 16.45), a base é cortada
    pela metade nos itens de `CODIGOS_TJ_BASE_METADE`.
    """
    import caixa_protocolo as CXP
    codigo = CXP.subitem_da_faixa(codigo_tj) or str(codigo_tj or "").strip()
    base_reais = (int(base_centavos or 0)) / 100.0
    base_para_o_selo = AS.base_calculo_do_selo_ri(codigo, base_reais)
    caminho = AS.caminho_do_ato_do_ri(base_para_o_selo)
    dados = {"dadosSelo": {"codigoTipoAto": codigo}}
    if caminho == AS.CAMINHO_DO_ATO_DO_RI_COM_VALOR:
        dados["baseCalculo"] = float(base_para_o_selo)
    return AS.total_previsto_do_selo(con, caminho=caminho, dados=dados)


def selo_atual(con, tabela: str, ato_id: int) -> dict | None:
    """O selo da coluna do ato, no razão. Só LÊ."""
    bd = banco(con)
    coluna = AS.COLUNA_DO_SELO.get(tabela, "selo")
    numero = bd.valor(f"SELECT {coluna} FROM {tabela} WHERE id = %s", (int(ato_id),))
    numero = str(numero or "").strip()
    if not numero:
        return None
    return bd.um("SELECT * FROM sd_selos WHERE numero = %s", (numero,))


def _novo_da_referencia(bd, linha: dict) -> dict | None:
    """O selo vivo da mesma referência que saiu depois do pedido (a queda no meio)."""
    grafias = AS.grafias_da_referencia(linha.get("referencia"), linha["tabela"],
                                       linha["ato_id"])
    return bd.um(
        """SELECT * FROM sd_selos WHERE referencia = ANY(%s)
              AND cancelado_em IS NULL AND numero <> %s AND obtido_em >= %s
            ORDER BY id DESC LIMIT 1""",
        (list(grafias), linha["selo_antigo"], str(linha["pedido_em"])[:19]))


def _resolver_pedido_velho(con, linha: dict, *, agora: str) -> None:
    """EMITINDO há mais que o prazo: o selo saiu (conclui) ou não (falhou)."""
    bd = banco(con)
    novo = _novo_da_referencia(bd, linha)
    if novo:
        concluir(con, retificacao_id=linha["id"], selo_novo=novo["numero"], agora=agora)
    else:
        falhou(con, retificacao_id=linha["id"], agora=agora,
               erro="o pedido do selo retificador caiu no meio")


def pedido_parado(linha: dict | None, agora: str | None = None) -> bool:
    """O pedido está EMITINDO há mais que o prazo (o processo caiu no meio)? Só calcula."""
    return bool(linha and linha.get("situacao") == AS.RETIFICACAO_EMITINDO
                and _velho(linha, agora or _agora()))


def liberar_pedido_parado(con, *, tabela: str, ato_id: int, agora: str) -> dict | None:
    """Resolve o pedido EMITINDO parado: conclui se o selo saiu, senão falhou. ESCREVE.

    Devolve a linha como ficou, ou None quando não havia pedido parado.
    """
    aberta = pendente_do_ato(con, tabela, ato_id)
    if not pedido_parado(aberta, agora):
        return None
    _resolver_pedido_velho(con, aberta, agora=agora)
    return dict(banco(con).um("SELECT * FROM sd_selos_retificacoes WHERE id = %s",
                              (int(aberta["id"]),)))


def _velho(linha: dict, agora: str) -> bool:
    try:
        feito = datetime.fromisoformat(str(linha.get("pedido_em") or "")[:19])
        hoje = datetime.fromisoformat(str(agora or "")[:19])
    except ValueError:
        return True
    return (hoje - feito).total_seconds() >= PRAZO_DO_PEDIDO_EM_SEGUNDOS


def preparar(con, *, tabela: str, ato_id: int, motivo: Any, usuario: Any,
             agora: str, codigo_tj: Any, base_nova_centavos: int,
             total_previsto: dict | None = None) -> dict:
    """Marca o selo do ato como «a retificar» e abre o pedido. ESCREVE.

    Recusa (`RetificacaoRecusada`) o que não se retifica por aqui: ato
    cancelado, ato isento, selo fora do razão ou já cancelado, retificação
    já aberta, motivo curto. Devolve a linha de `sd_selos_retificacoes`.
    """
    bd = banco(con)
    if tabela not in TABELAS:
        raise RetificacaoRecusada(f"O selo retificador ainda não vale para {tabela}.")
    AS.init_retificacao_schema(con)
    motivo = " ".join(str(motivo or "").split())
    if len(motivo) < 10:
        raise RetificacaoRecusada(
            "Escreva o motivo da retificação (pelo menos dez letras): é ele que "
            "explica, depois, por que este ato tem dois selos.")
    ato = bd.um(f"SELECT * FROM {tabela} WHERE id = %s", (int(ato_id),))
    if not ato:
        raise RetificacaoRecusada("O ato não existe.")
    if ato.get("cancelado"):
        raise RetificacaoRecusada("O ato está cancelado: não se retifica o selo de ato desfeito.")
    if ato.get("isento"):
        raise RetificacaoRecusada(
            "O ato é isento: o selo retificador é para o selo cobrado com valor "
            "errado. Para trocar selo pago por selo isento, cancele o selo no "
            "Portal e use «O selo foi cancelado no Portal do Selo?».")
    aberta = pendente_do_ato(con, tabela, ato_id)
    if aberta and aberta["situacao"] == AS.RETIFICACAO_EMITINDO and _velho(aberta, agora):
        _resolver_pedido_velho(con, aberta, agora=agora)
        aberta = pendente_do_ato(con, tabela, ato_id)
    if aberta:
        if aberta["situacao"] == AS.RETIFICACAO_EMITINDO:
            raise RetificacaoRecusada(
                f"O selo retificador do selo {aberta['selo_antigo']} já está sendo "
                "pedido (outro balcão ou outra aba). Espere e confira o ato.")
        raise RetificacaoRecusada(
            f"O selo {aberta['selo_antigo']} já tem o retificador "
            f"{aberta['selo_novo']}: retifique no Portal do Selo e confirme aqui. "
            "Outro retificador seria um terceiro selo para o mesmo ato.")
    antigo = selo_atual(con, tabela, ato_id)
    if not antigo:
        raise RetificacaoRecusada(
            "O selo deste ato não está no razão dos selos desta casa (foi "
            "digitado à mão ou veio do acervo): não há SID para pedir o "
            "retificador. Fale com o administrador.")
    if antigo.get("cancelado_em"):
        raise RetificacaoRecusada(
            f"O selo {antigo['numero']} já consta cancelado: use «Selar este ato».")
    if antigo.get("tabela") != tabela or int(antigo.get("ato_id") or 0) != int(ato_id):
        raise RetificacaoRecusada(
            f"O selo {antigo['numero']} está amarrado a outro ato no razão.")
    cobertura = cobertura_do_selo(con, antigo)
    # SEM COBERTURA GRAVADA NÃO HÁ RETIFICADOR (revisão do #685, 03/12/2026):
    # selo de antes da LX16 não tem pagamento ligado ao ato, e então a
    # cobertura do selo novo seria feita do zero — podendo gastar o item ou o
    # depósito de OUTRO cliente que esteja em atendimento.
    if not cobertura:
        raise RetificacaoRecusada(
            f"Ato sem pagamento registrado no sistema: o selo {antigo['numero']} "
            "não tem item do caixa ligado a ele. Regularize o pagamento antes "
            "(fale com o administrador); o retificador nunca usa item de outro "
            "atendimento.")
    if cobertura.get("situacao") == AS.RESERVADA:
        raise RetificacaoRecusada(
            "Há um pedido de selo deste ato em andamento: espere terminar.")
    item = item_da_cobertura(con, cobertura)
    linha = bd.escrever(
        """INSERT INTO sd_selos_retificacoes
               (selo_antigo, tabela, ato_id, referencia, situacao, motivo,
                codigo_tj, base_antiga_centavos, base_nova_centavos,
                total_antigo_centavos, total_previsto_centavos, item_id,
                valor_item_centavos, pedido_por, pedido_em)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (antigo["numero"], tabela, int(ato_id), antigo.get("referencia"),
         AS.RETIFICACAO_EMITINDO, motivo, str(codigo_tj or "").strip() or None,
         ato.get("base_calculo_centavos"), int(base_nova_centavos or 0) or None,
         _total_do_texto(antigo.get("texto")),
         (total_previsto or {}).get("total"),
         (item or {}).get("id"), AS.valor_do_item_por_selo(item) if item else None,
         str(usuario or "") or None, agora))
    return dict(linha[0]) | {"forma_da_cobertura": (cobertura or {}).get("forma")}


def concluir(con, *, retificacao_id: int, selo_novo: Any, agora: str) -> dict:
    """O selo retificador saiu: fica A_RETIFICAR_NO_PORTAL. ESCREVE."""
    bd = banco(con)
    numero = str(selo_novo or "").strip()
    novo = bd.um("SELECT * FROM sd_selos WHERE numero = %s", (numero,)) if numero else None
    if not novo:
        raise AS.AtoError(f"O selo «{numero}» não está no razão.")
    linha = bd.escrever(
        """UPDATE sd_selos_retificacoes
              SET selo_novo = %s, situacao = %s, emitido_em = %s,
                  total_novo_centavos = %s, erro = NULL
            WHERE id = %s RETURNING *""",
        (numero, AS.RETIFICACAO_A_RETIFICAR, agora, _total_do_texto(novo.get("texto")),
         int(retificacao_id)))[0]
    tabela, ato_id = linha["tabela"], int(linha["ato_id"])
    coluna = AS.COLUNA_DO_SELO.get(tabela, "selo")
    # O ATO MOSTRA O SELO NOVO, e o carimbo do antigo sai: papel novo do ato
    # não pode sair com o QR de um selo que está sendo retificado.
    bd.escrever(f"UPDATE {tabela} SET {coluna} = %s WHERE id = %s", (numero, ato_id))
    if tabela == "ri_atos":
        # Os emolumentos do ato passam a ser os do selo novo (o «Livro de
        # selos» lê esta coluna): sem eles, mostrava R$ 0.
        bd.escrever("""UPDATE ri_atos SET selo_qr=NULL, selo_qr_mime=NULL,
                           selo_qr_2=NULL, selo_qr_2_mime=NULL, emolumentos=%s
                        WHERE id=%s""", (frase_dos_valores(novo.get("texto")), ato_id))
    return dict(linha)


def falhou(con, *, retificacao_id: int, erro: Any, agora: str) -> None:
    """O selo retificador não saiu: o antigo volta a ser o selo do SID. ESCREVE."""
    banco(con).escrever(
        """UPDATE sd_selos_retificacoes SET situacao = %s, erro = %s, emitido_em = %s
            WHERE id = %s AND situacao = %s""",
        (AS.RETIFICACAO_FALHOU, str(erro or "")[:1000], agora, int(retificacao_id),
         AS.RETIFICACAO_EMITINDO))


def confirmar_no_portal(con, *, tabela: str, ato_id: int, usuario: Any,
                        agora: str, nota: Any = None) -> dict:
    """A retificação foi feita no Portal: o selo antigo fecha como RETIFICADO. ESCREVE.

    No razão, o antigo fica cancelado com o motivo «retificado no Portal do
    Selo pelo selo X» — é o que o tira das contas (todas leem
    `cancelado_em IS NULL`). A cobertura do caixa fica onde está: ela é do
    ato, e agora paga o selo novo.
    """
    import selador_cliente as CL
    bd = banco(con)
    aberta = pendente_do_ato(con, tabela, ato_id)
    if not aberta or aberta["situacao"] != AS.RETIFICACAO_A_RETIFICAR:
        raise RetificacaoRecusada("Este ato não tem selo retificador esperando o Portal.")
    nota = " ".join(str(nota or "").split())
    motivo = (f"RETIFICADO NO PORTAL DO SELO (TJMA) PELO SELO {aberta['selo_novo']}. "
              f"{aberta['motivo']}" + (f" — {nota}" if nota else ""))
    CL.registrar_cancelamento(con, aberta["selo_antigo"], motivo=motivo, agora=agora,
                              usuario=str(usuario or "") or None)
    linha = bd.escrever(
        """UPDATE sd_selos_retificacoes
              SET situacao = %s, confirmado_por = %s, confirmado_em = %s,
                  nota_confirmacao = %s
            WHERE id = %s RETURNING *""",
        (AS.RETIFICACAO_RETIFICADO, str(usuario or "") or None, agora, nota or None,
         int(aberta["id"])))[0]
    return dict(linha)
