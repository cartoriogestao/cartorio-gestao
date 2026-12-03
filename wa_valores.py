"""A estimativa de valor do WhatsApp, pelo jeito que o sistema cobra cada ato.

    «valores da tabela devem ser informados usando a metodologia que o sistema
     costuma cobrar para cada tipo de ato» — o titular, 02/12/2026

O QUE HAVIA
    `wa_ferramentas.estimar` dava o preço de UM item da tabela, escolhido numa lista
    que o oficial aprovava (`CHAVE_VALORES`) — vazia na produção. E um item só não é
    o que a casa cobra: a certidão de ônus são dois selos e a folha acrescida; o
    registro vem com a prenotação; o cancelamento do protesto soma sete itens e a
    faixa pelo valor do título.

O QUE É AGORA
    Cada tipo de ato do atendimento (`ATOS`) diz QUAIS itens entram e em que
    quantidade chamando a MESMA regra que o sistema usa ao lançar ou selar o ato:

      certidão do registro civil   `ato_selado.codigo_do_ato_do_civil`
      certidão do RI               `ato_selado.itens_da_certidao_do_ri` (ônus = dois
                                   selos; folha acrescida além da primeira)
      certidão/traslado de notas   `notas_certidao.itens_do_selo`
      firma, cartão, autenticação  `notas_schema.SERVICOS` (o serviço da casa)
      procuração e família         `ato_selado.ITENS_PROPRIOS_POR_TIPO`,
                                   `ITEM_DA_FAMILIA_SEM_BENS`, o 13.9.3 medido
      escritura com valor          faixa 13.1 (`emolumentos.TABELAS_FAIXA[3]`)
      registro com valor           prenotação 16.1 (`CODIGO_DA_PRENOTACAO`) + faixa 16.3
      casamento                    `ato_selado.CODIGO_DO_REGISTRO_DO_CIVIL`
      registro de documento (RTD)  prenotação 15.1 + `rg_registro.ITEM_DO_REGISTRO_POR_SERIE`
      notificação (RTD)            15.8 + a diligência urbana (`rg_notificacao`), por
                                   destinatário
      cancelamento de protesto     `protesto_cenprot.precos_do_titulo` (o preço que
                                   a casa publica na Central)

    E o preço de cada item sai de `custas` pela tabela do dia, como no Caixa.
    Nada de número escrito aqui: muda a tabela, muda a estimativa.

O QUE NÃO ENTRA
    A apostila: o manual ainda pergunta se a casa a faz. Imposto (ITBI, ITCMD),
    busca de registro antigo, diligência fora da cidade,
    averbação que a qualificação pedir, gratuidade. A estimativa diz isso, e o
    escrevente confere. O teto de 0,3% do crédito rural NÃO se aplica no MA
    (Corregedoria): não há corte aqui.
"""
from __future__ import annotations

from typing import Any, Callable, NamedTuple

VALOR = "valor"            # pede o valor do negócio (ou do título)
QUANTIDADE = "quantidade"  # assinaturas, páginas, destinatários
FOLHAS = "folhas"          # folhas da certidão


class Ato(NamedTuple):
    chave: str
    nome: str
    pede: tuple[str, ...]
    itens: Callable[..., list[tuple[Any, int]]]
    nota: str = ""


def _faixa(numero: int):
    """Marca de item de faixa: o par (("FAIXA", tabela), 1)."""
    return ("FAIXA", numero)


# ------------------------------------------------------------- os itens


def _certidao_civil(inteiro_teor: bool):
    def itens(**_):
        import ato_selado as ATO
        codigo, _origem = ATO.codigo_do_ato_do_civil(None, "CERTIDAO",
                                                      inteiro_teor=inteiro_teor)
        return [(codigo, 1)]
    return itens


def _certidao_ri(tipo: str):
    def itens(*, folhas=1, **_):
        import ato_selado as ATO
        return ATO.itens_da_certidao_do_ri(tipo, folhas)
    return itens


def _certidao_notas(*, folhas=1, **_):
    import notas_certidao as NC
    return NC.itens_do_selo(folhas)


def _servico_de_notas(especie: str):
    def itens(*, quantidade=1, **_):
        import notas_schema as NS
        return [(int(NS.SERVICOS[especie]), quantidade)]
    return itens


def _proprio_de_notas(tipo: str):
    def itens(**_):
        import ato_selado as ATO
        return [(c, 1) for c, _n in ATO.ITENS_PROPRIOS_POR_TIPO[tipo]]
    return itens


def _procuracao(**_):
    import ato_selado as ATO
    # o item principal medido nos três caminhos da procuração (136 + 8 + 1 selos)
    medidos = ATO.ITENS_MEDIDOS_DO_ATO_DE_LIVRO[ATO.CAMINHO_DA_PROCURACAO["SIMPLES"]]
    return [(medidos[0][0], 1)]


def _familia_sem_bens(**_):
    import ato_selado as ATO
    return [(ATO.ITEM_DA_FAMILIA_SEM_BENS, 1)]


def _escritura_com_valor(**_):
    return [(_faixa(3), 1)]


def _registro_com_valor(**_):
    import ato_selado as ATO
    import emolumentos as EMOL
    return [(ATO.CODIGO_DA_PRENOTACAO, 1), (_faixa(EMOL.TABELA_RI), 1)]


def _compra_e_venda(**k):
    return _escritura_com_valor(**k) + _registro_com_valor(**k)


def _casamento(**_):
    import ato_selado as ATO
    return [(ATO.CODIGO_DO_REGISTRO_DO_CIVIL["CASAMENTO"][0], 1)]


def _registro_de_documento(**_):
    import rg_registro as RG
    return [(RG.CODIGO_TJ_PRENOTACAO, 1), (RG.ITEM_DO_REGISTRO_POR_SERIE["TD_B"], 1)]


def _notificacao(*, quantidade=1, **_):
    import rg_notificacao as RN
    return [("15.8", quantidade), (RN.ITEM_DILIGENCIA_URBANA, quantidade)]


def _cancelamento_de_protesto(**_):
    return [("PROTESTO_CANCELAMENTO", 1)]


ATOS: tuple[Ato, ...] = (
    Ato("certidao_civil", "Segunda via de certidão de nascimento, casamento ou óbito",
        (), _certidao_civil(False), "busca em livro antigo pode somar"),
    Ato("certidao_civil_inteiro_teor", "Certidão de inteiro teor do registro civil",
        (), _certidao_civil(True), "busca em livro antigo pode somar"),
    Ato("certidao_matricula", "Certidão de inteiro teor da matrícula", (FOLHAS,),
        _certidao_ri("INTEIRO_TEOR"), "cada folha além da primeira soma"),
    Ato("certidao_onus", "Certidão de ônus e ações da matrícula", (FOLHAS,),
        _certidao_ri("ONUS"), "são duas certidões num papel; folha além da primeira soma"),
    Ato("certidao_negativa_imovel", "Certidão negativa de imóvel", (FOLHAS,),
        _certidao_ri("NEGATIVA_IMOVEL")),
    Ato("certidao_notas", "Certidão ou traslado de escritura ou procuração", (FOLHAS,),
        _certidao_notas, "cada folha além da primeira soma"),
    Ato("firma", "Reconhecimento de firma (por assinatura)", (QUANTIDADE,),
        _servico_de_notas("SEMELHANCA"), "quem não tem cartão de assinatura paga a abertura"),
    Ato("firma_veiculo", "Reconhecimento de firma em documento de veículo", (QUANTIDADE,),
        _servico_de_notas("VEICULO")),
    Ato("cartao_assinatura", "Abertura do cartão de assinatura", (),
        _servico_de_notas("CARTAO")),
    Ato("autenticacao", "Autenticação de cópia (por página)", (QUANTIDADE,),
        _servico_de_notas("AUTENTICACAO")),
    Ato("procuracao", "Procuração pública", (), _procuracao,
        "folhas a mais e cópias autenticadas podem somar"),
    Ato("substabelecimento", "Substabelecimento de procuração", (),
        _proprio_de_notas("SUBSTABELECIMENTO")),
    Ato("revogacao_procuracao", "Revogação de procuração", (),
        _proprio_de_notas("REVOGACAO")),
    Ato("divorcio_sem_bens", "Divórcio ou dissolução de união estável em cartório, sem "
        "bens a partilhar", (), _familia_sem_bens, "com bens, o valor vai pela partilha"),
    Ato("escritura_com_valor", "Escritura com valor (compra e venda, doação, partilha)",
        (VALOR,), _escritura_com_valor, "o imposto de transmissão é à parte"),
    Ato("registro_com_valor", "Registro de imóvel com valor (escritura, contrato, formal)",
        (VALOR,), _registro_com_valor,
        "inclui a prenotação; averbações que a análise pedir somam"),
    Ato("compra_e_venda", "Compra de imóvel completa: escritura e registro", (VALOR,),
        _compra_e_venda, "o imposto de transmissão é à parte"),
    Ato("casamento", "Habilitação e casamento civil", (), _casamento,
        "quem se declara pobre é isento"),
    Ato("registro_documento", "Registro de contrato ou documento em Títulos e Documentos",
        (), _registro_de_documento, "documento com valor declarado vai pela faixa"),
    Ato("notificacao", "Notificação extrajudicial (por destinatário, na cidade)",
        (QUANTIDADE,), _notificacao, "zona rural e diligência extra somam"),
    Ato("cancelamento_protesto", "Cancelamento de protesto", (VALOR,),
        _cancelamento_de_protesto, "o valor é o do título protestado"),
)

POR_CHAVE = {a.chave: a for a in ATOS}


def para_o_modelo() -> str:
    """A lista de atos como vai na instrução fixa. Só calcula; sempre a mesma."""
    pede = {VALOR: "pede o valor do negócio", QUANTIDADE: "pede a quantidade",
            FOLHAS: "folhas, se souber"}
    return "\n".join(
        f"{a.chave} | {a.nome}" + (f" ({'; '.join(pede[p] for p in a.pede)})" if a.pede
                                   else "")
        for a in ATOS)


# ------------------------------------------------------------- a conta


class Falta(ValueError):
    """Não dá para estimar. A mensagem diz o que fazer."""


def _int(v: Any, padrao: int = 1) -> int:
    try:
        return max(1, min(int(v), 50))
    except (TypeError, ValueError):
        return padrao


def _total_do_item(con, item, qtd: int, *, hoje: str, valor: float | None) -> tuple[int, str]:
    """(centavos, descrição da vigência) de um item. SÓ LÊ."""
    import ato_selado as ATO
    import custas as CUSTAS
    if isinstance(item, tuple) and item[0] == "FAIXA":
        conta = CUSTAS.calcular(con, tabela=int(item[1]), base=float(valor), data=hoje)
    elif item == "PROTESTO_CANCELAMENTO":
        import protesto_cenprot as PC
        vig = CUSTAS.vigencia_do_dia(con, hoje)
        precos = PC.precos_do_titulo(con, int(round(float(valor) * 100)),
                                     vigencia=int(vig["codigo"]))
        if precos.get("cancelamento") is None:
            raise Falta("a tabela do protesto não cobre esse valor de título")
        return int(precos["cancelamento"]), str(vig.get("descricao") or "")
    else:
        servico = item
        if not isinstance(item, int):
            achado = ATO.servico_do_codigo_tj(con, str(item))
            if not achado:
                raise Falta(f"o item {item} não está na tabela importada")
            servico = int(achado["codigo"])
        conta = ATO.calcular_custas(con, servico=int(servico), data=hoje, quantidade=qtd)
    return int(conta.get("total_devido_centavos") or 0), str(conta.get("vigencia_descricao")
                                                             or "")


def estimar(con: Any, chave: str, *, hoje: str, valor_do_negocio: Any = None,
            quantidade: Any = 1, folhas: Any = 1) -> tuple[str, str]:
    """(texto da estimativa, motivo de não dar). O número sai do cálculo. SÓ LÊ."""
    import ato_selado as ATO
    import custas as CUSTAS
    from caixa_schema import reais
    ato = POR_CHAVE.get(str(chave or "").strip())
    if not ato:
        return "", "esse ato não está na lista ATOS COM ESTIMATIVA"
    valor = None
    if VALOR in ato.pede:
        try:
            valor = float(valor_do_negocio)
        except (TypeError, ValueError):
            valor = 0.0
        if valor <= 0:
            return "", ("este ato depende do valor do negócio: pergunte o valor ao "
                        "cliente e consulte de novo com `valor_do_negocio`")
    qtd = _int(quantidade) if QUANTIDADE in ato.pede else 1
    fls = _int(folhas) if FOLHAS in ato.pede else 1
    hoje = str(hoje)[:10]
    try:
        itens = ato.itens(quantidade=qtd, folhas=fls)
        total, vig = 0, ""
        for item, q in itens:
            centavos, v = _total_do_item(con, item, int(q or 1), hoje=hoje, valor=valor)
            total, vig = total + centavos, vig or v
    except Falta as f:
        return "", str(f)
    except (ATO.AtoError, CUSTAS.CustasError, KeyError, ValueError, TypeError) as erro:
        return "", f"o cálculo de custas recusou: {erro}"
    if total <= 0:
        return "", "o valor depende do caso (gratuidade ou item sem preço fixo)"
    de_que = ato.nome
    if valor:
        de_que += f", para {'título' if ato.chave == 'cancelamento_protesto' else 'negócio'}"
        de_que += f" de R$ {reais(int(round(valor * 100)))}"
    if QUANTIDADE in ato.pede and qtd > 1:
        de_que += f", {qtd} unidades"
    if FOLHAS in ato.pede and fls > 1:
        de_que += f", {fls} folhas"
    extra = f" Atenção: {ato.nota}." if ato.nota else ""
    return (f"ESTIMATIVA pela tabela de emolumentos ({vig or 'tabela vigente'}), do jeito "
            f"que o cartório cobra este ato: {de_que} — R$ {reais(total)}, com os fundos. "
            f"É estimativa: o valor final é conferido pelo escrevente.{extra} Imposto, "
            "quando houver, é à parte."), ""
