"""A RECEBER PELA CRA — a desistência do banco lavrada sem pagamento prévio (T041).

O NÓ (pedido do titular, 02/12/2026)
    Desde o #373 a desistência só se lavra e se sela com o emolumento no caixa
    (`protesto.ATOS_SO_DEPOIS_DO_CAIXA`). Mas o banco que desiste pela CRA não
    paga antes: o valor se cobra PELO ARQUIVO DE RETORNO, na ocorrência «3»,
    posições 467–476 (`protesto_retorno._custa_da_retirada`; CNN art. 370).
    Sem lavrar não há retorno, e sem retorno o banco não paga.

A FORMA `A_RECEBER_CRA`
    Um lançamento no caixa que NÃO é dinheiro na gaveta: é o que a CRA deve à
    casa por aquela desistência. Ele cumpre a trava do caixa da desistência —
    o lançamento existe, com a chave do ato — e cobre o selo dela
    (`ato_selado.FORMA_A_RECEBER_CRA`). A conta da custa NÃO muda: o retorno
    leva na posição 467 o mesmo valor de sempre.

    SÓ CABE num caso: título que veio da CRA (`origem = 'CRA'`), com pedido de
    desistência dela (DP em `pt_cra_pedidos`, ou o ato vindo do arquivo DP) e
    a desistência lavrada. Balcão, cancelamento, pagamento, certidão e todo o
    resto recusam, no servidor (`conferir`), com a frase do que fazer.

O QUE O TITULAR DECIDIU («Aprovo as 5», 02/12/2026)
    - A RECEITA É DO MÊS DA DESISTÊNCIA (o acatamento), mesmo sem o dinheiro:
      CNN art. 190, caput e § 2º; CN-MA art. 203, V. Os relatórios fiscais
      leem o lançamento pela data dele, como qualquer outro, e a baixa não
      cria lançamento novo.
    - OS FUNDOS (FERJ, FERC, FADEP, FEMP, FERRFIS) SÓ SE REPASSAM DEPOIS DO
      RECEBIMENTO (CNN art. 370, § 2º): o selo coberto pelo «a receber» fica
      fora do repasse até a baixa e entra no período dela (`selos_a_receber`,
      lido pelo Livro Diário, pelo gestor financeiro e pela conferência da
      guia do Portal do Selo). Lançamento estornado antes da baixa não tem
      baixa, e por isso nunca entra no repasse.
    - A RECEITA LANÇADA É A CUSTA DO RETORNO, item por item
      (`itens_da_retirada`, `cobrar_a_retirada`): os mesmos itens e a mesma
      tabela da posição 467, e a soma conferida contra
      `protesto_retorno._custa_da_retirada`. O lançado e o retorno não
      divergem: se divergirem, nada se lança.
    - O estorno devolve o devido em qualquer forma; o aviso de 30 dias é só
      aviso.
    Fora daqui: como o dinheiro sai do banco e chega à casa.

A BAIXA
    Quando o dinheiro chega, o oficial ou o gerente registram a data, a forma
    real e o comprovante (`registrar_recebimento`). A baixa não mexe no caixa
    do dia: o recebível é a linha que mostra o que entrou e quando.

O ESTORNO
    O lançamento que fechou um devido (`pt_emolumentos_diferidos`) devolve o
    devido a PENDENTE quando é estornado (`devolver_o_devido`). Recebível com
    baixa não se estorna: o dinheiro já entrou.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from bd_nativo import banco

FORMA = "A_RECEBER_CRA"
ROTULO = "A receber pela CRA (desistência do banco)"

#: Quantos dias o recebível espera antes de virar aviso no gestor do Protesto.
DIAS_PARA_O_AVISO = 30

#: As formas em que o dinheiro da CRA pode chegar à casa. A de verdade, e não
#: a do recebível: é ela que a baixa registra.
FORMAS_DA_BAIXA = {
    "TRANSFERENCIA": "Transferência bancária",
    "PIX": "PIX",
    "DEPOSITO": "Depósito bancário",
    "BOLETO": "Boleto",
    "DINHEIRO": "Dinheiro",
}

#: O comprovante diz alguma coisa a quem ler daqui a um ano: «ok» não serve.
MINIMO_DO_COMPROVANTE = 6

#: Quem registra que o dinheiro chegou: quem confere o caixa.
QUEM_DA_BAIXA = ("ADMIN", "MANAGER")

FUNDOS = ("emolumentos", "ferc", "fadep", "femp", "ferrfis")

FRASE_DO_QUE_FAZER = (
    "«A receber pela CRA» só serve para a desistência pedida pelo banco pela "
    "CRA (DP), lançada na ficha do título que veio da CRA. Escolha a forma em "
    "que o dinheiro entrou de verdade.")


class AReceberError(ValueError):
    """Impedimento do recebível da CRA, com a frase pronta para o balcão."""


# ------------------------------------------------------------ miúdos

def _centavos(valor: Any) -> int:
    from caixa_schema import centavos
    return centavos(valor)


def _dia(valor: Any) -> date | None:
    try:
        return date.fromisoformat(str(valor or "")[:10])
    except ValueError:
        return None


def _br(valor: Any) -> str:
    d = _dia(valor)
    return d.strftime("%d/%m/%Y") if d else "—"


def _ato_da_chave(chave: Any) -> int | None:
    """`pt_atos:<ato>:<serviço>[#n]` → o ato. Outra tabela, None."""
    partes = str(chave or "").split(":")
    if len(partes) < 3 or partes[0] != "pt_atos":
        return None
    try:
        return int(partes[1])
    except ValueError:
        return None


def _servico_da_chave(chave: Any) -> int | None:
    partes = str(chave or "").split(":")
    if len(partes) < 3:
        return None
    try:
        return int(partes[2].split("#")[0])
    except ValueError:
        return None


def _estados_do_dp(depois_de_lavrar: bool) -> tuple[str, ...]:
    """Os estados do pedido DP que abrem a forma. Só calcula.

    ANTES DE LAVRAR, só o DP ainda aberto: o que a casa já registrou como não
    aplicável (TRATADO) ou já resolvido (RESOLVIDO) não abre (verificação do
    #652, achado A3). DEPOIS, também o APLICADO — o DP que esta desistência
    cumpriu. A régua é própria, e não `protesto.desistencia_pendente` (#647):
    aquela conta também AD e o pedido da ficha, que não abrem a forma.
    """
    import protesto_cra_pedidos as PCP
    abertos = tuple(PCP.ESTADOS_ABERTOS)
    return abertos + ((PCP.APLICADO,) if depois_de_lavrar else ())


def tem_pedido_dp(con, titulo_id: int, *, depois_de_lavrar: bool = False) -> bool:
    """A CRA pediu a desistência deste título? Só LÊ.

    O pedido DP do clique do dia (`pt_cra_pedidos`), nos estados de
    `_estados_do_dp`, ou — depois de lavrar — a desistência que veio do
    arquivo DP e já está no ato (`pt_atos.desistencia_id`). A autorização de
    desistência (AD) não conta: quem paga ali é o devedor.
    """
    bd = banco(con)
    estados = _estados_do_dp(depois_de_lavrar)
    if bd.tem_tabela("pt_cra_pedidos") and bd.um(
            f"""SELECT id FROM pt_cra_pedidos
                 WHERE titulo_id = %s AND tipo = 'DP'
                   AND estado IN ({",".join(["%s"] * len(estados))})
                 LIMIT 1""",
            (int(titulo_id), *estados)):
        return True
    if not depois_de_lavrar:
        return False
    return bd.um(
        """SELECT id FROM pt_atos
            WHERE titulo_id = %s AND tipo = 'DESISTENCIA'
              AND desistencia_id IS NOT NULL AND COALESCE(cancelado, 0) = 0
            LIMIT 1""", (int(titulo_id),)) is not None


def pode_usar(con, titulo_id: int) -> bool:
    """A ficha oferece a forma na desistência deste título? Só LÊ.

    Educação da tela: quem decide é `conferir`, no servidor.
    """
    tit = banco(con).um("SELECT origem, situacao FROM pt_titulos WHERE id = %s",
                        (int(titulo_id),))
    return bool(tit and str(tit["origem"] or "").upper() == "CRA"
                and tit["situacao"] in ("RECEBIDO", "APONTADO", "INTIMADO")
                and tem_pedido_dp(con, titulo_id))


def _desistencia_viva(con, titulo_id: int) -> dict | None:
    return banco(con).um(
        """SELECT * FROM pt_atos
            WHERE titulo_id = %s AND tipo = 'DESISTENCIA'
              AND COALESCE(cancelado, 0) = 0
            ORDER BY id DESC LIMIT 1""", (int(titulo_id),))


def motivo_da_recusa(con, *, tabela: Any, ato_id: Any) -> str | None:
    """Por que a forma NÃO cabe nesta cobrança, ou None se cabe. Só LÊ.

    Cabe na cobrança de um ato do título da CRA cuja desistência pedida pela
    CRA (DP) está lavrada — o item da própria desistência e o devido dos atos
    anteriores que ela cobra (`protesto_posteriori.cobrar_pendentes`).
    """
    if str(tabela or "") != "pt_atos" or ato_id is None:
        return f"Esta cobrança não é de ato do Protesto. {FRASE_DO_QUE_FAZER}"
    linha = banco(con).um(
        """SELECT a.id, a.tipo, a.titulo_id, COALESCE(a.cancelado, 0) AS cancelado,
                  t.origem, t.situacao, t.numero_titulo
             FROM pt_atos a JOIN pt_titulos t ON t.id = a.titulo_id
            WHERE a.id = %s""", (int(ato_id),))
    if not linha:
        return f"O ato {ato_id} não existe. {FRASE_DO_QUE_FAZER}"
    numero = linha["numero_titulo"] or linha["titulo_id"]
    if str(linha["origem"] or "").upper() != "CRA":
        return (f"O título {numero} não veio pela CRA (origem "
                f"{linha['origem'] or 'não informada'}): quem paga é quem está "
                f"no balcão. {FRASE_DO_QUE_FAZER}")
    viva = _desistencia_viva(con, linha["titulo_id"])
    if linha["situacao"] != "DESISTIDO" or not viva:
        return (f"O título {numero} está {str(linha['situacao']).lower()}, e a "
                f"forma só vale na desistência — não no cancelamento, no "
                f"pagamento ou em outro ato. {FRASE_DO_QUE_FAZER}")
    # SÓ O ATO DA DESISTÊNCIA (verificação do #652, achado A5): a custa do
    # retorno se lança inteira nele (`cobrar_a_retirada`), e o devido de
    # outro ato do título não se lança «a receber» por fora.
    if int(linha["id"]) != int(viva["id"]):
        return (f"No título {numero}, a forma só vale no ato da desistência, e "
                f"não em outro ato ({str(linha['tipo']).lower()}). "
                f"{FRASE_DO_QUE_FAZER}")
    if not tem_pedido_dp(con, linha["titulo_id"], depois_de_lavrar=True):
        return (f"O título {numero} não tem pedido de desistência da CRA (DP). "
                f"{FRASE_DO_QUE_FAZER}")
    return None


def conferir(con, *, tabela: Any, ato_id: Any) -> None:
    """Recusa a forma fora da desistência da CRA. Só LÊ."""
    motivo = motivo_da_recusa(con, tabela=tabela, ato_id=ato_id)
    if motivo:
        raise AReceberError(motivo)


# ------------------------------------------------------------ o selo

def lancamento_que_cobre_o_selo(con, *, ato_id: int,
                                codigo: str | None) -> dict | None:
    """O lançamento «a receber pela CRA» que paga o selo da desistência. Só LÊ.

    Só a DESISTÊNCIA viva do título da CRA com DP, e só o lançamento do
    PRÓPRIO ato, vivo, do mesmo item do envelope (a faixa conta: 17.4.4 paga o
    17.4). Sem código no envelope, só se o ato tem um lançamento só.
    """
    import caixa_protocolo as CXP
    bd = banco(con)
    if not bd.tem_tabela("cx_lancamentos"):
        return None
    ato = bd.um("SELECT tipo, COALESCE(cancelado, 0) AS cancelado FROM pt_atos "
                "WHERE id = %s", (int(ato_id),))
    if not ato or ato["tipo"] != "DESISTENCIA" or ato["cancelado"]:
        return None
    if motivo_da_recusa(con, tabela="pt_atos", ato_id=ato_id):
        return None
    linhas = bd.ler(
        """SELECT * FROM cx_lancamentos
            WHERE origem = 'ATO' AND origem_chave LIKE %s
              AND forma_pagamento = %s AND sentido = 'ENTRADA'
              AND COALESCE(estornado, 0) = 0 AND COALESCE(excluido, 0) = 0
            ORDER BY id""", (f"pt_atos:{int(ato_id)}:%", FORMA))
    if not codigo:
        return linhas[0] if len(linhas) == 1 else None
    for linha in linhas:
        servico = _servico_da_chave(linha["origem_chave"])
        if servico is None:
            continue
        cod = str(bd.valor("SELECT codigo_tj FROM cx_servicos WHERE codigo = %s",
                           (servico,)) or "").strip()
        if cod == codigo or CXP.subitem_da_faixa(cod) == codigo:
            return linha
    return None


# --------------------------------- a cobrança: a mesma custa do retorno

def _ato_para_o_retorno(con, ato_id: Any) -> dict:
    """O ato com o que `protesto_retorno._custa_da_retirada` lê. Só LÊ."""
    a = banco(con).um(
        """SELECT a.id, a.titulo_id, a.tipo, a.data_ato, t.valor_centavos,
                  t.numero_titulo, t.protocolo
             FROM pt_atos a JOIN pt_titulos t ON t.id = a.titulo_id
            WHERE a.id = %s""", (int(ato_id),))
    if not a:
        raise AReceberError(f"O ato {ato_id} não existe.")
    return dict(a)


def _faixa_da_retirada(con, vigencia: int, valor_centavos: int) -> tuple | None:
    """(código, total) da faixa 17.4 em que o valor do título cai. Só LÊ.

    A mesma leitura de `protesto_cenprot._faixas` (a primeira banda que
    contém o valor, na ordem do banco), com o código que ela não devolve.
    """
    import protesto_cenprot as CENP

    def centavos(texto) -> int:
        return round(float(str(texto).replace(".", "").replace(",", ".")) * 100)

    for r in banco(con).ler(
            """SELECT codigo_tj, de, ate, total FROM cx_faixas
                WHERE vigencia = %s AND codigo_tj ILIKE %s ORDER BY id""",
            (vigencia, CENP.FAIXA_DA_RETIRADA + ".%")):
        if centavos(r["de"]) <= valor_centavos <= centavos(r["ate"]):
            return str(r["codigo_tj"]).strip(), centavos(r["total"])
    return None


def itens_da_retirada(con, *, ato_id: Any) -> list[dict]:
    """A custa que o retorno leva na posição 467, item por item. Só LÊ.

    A MESMA FONTE DO RETORNO: os itens fixos e a folha de `protesto_cenprot`,
    as folhas de `protesto_retorno.FOLHAS_DA_RETIRADA_NO_RETORNO`, a faixa
    17.4 pelo valor do título, tudo pela tabela do DIA DO ATO. Nenhum valor
    se escreve aqui. A soma se confere contra `_custa_da_retirada`: se não
    bater, recusa — o lançado e o retorno nunca divergem.
    """
    import custas
    import protesto_cenprot as CENP
    import protesto_retorno as PR
    bd = banco(con)
    a = _ato_para_o_retorno(con, ato_id)
    try:
        custa = int(PR._custa_da_retirada(con, a))
    except PR.RetornoError as erro:
        raise AReceberError(str(erro)) from erro
    try:
        vigencia = int(custas.vigencia_do_dia(con, a["data_ato"])["codigo"])
    except custas.CustasError as erro:
        raise AReceberError(str(erro)) from erro
    valor = int(a["valor_centavos"] or 0)
    faixa = _faixa_da_retirada(con, vigencia, valor)
    if not faixa:
        raise AReceberError(
            f"O valor do título não cai em nenhuma faixa do item "
            f"{CENP.FAIXA_DA_RETIRADA} da tabela {vigencia}.")
    pedidos = [(c, 1, None) for c in CENP.ITENS_FIXOS_DA_RETIRADA]
    pedidos.append((CENP.ITEM_POR_FOLHA, PR.FOLHAS_DA_RETIRADA_NO_RETORNO, None))
    pedidos.append((faixa[0], 1, faixa[1]))
    itens = []
    for codigo_tj, quantidade, preco_da_faixa in pedidos:
        servico = bd.um(
            """SELECT s.codigo, s.descricao FROM cx_servicos s
                 JOIN cx_servico_valores v ON v.servico = s.codigo
                WHERE v.vigencia = %s AND s.codigo_tj = %s
                ORDER BY v.id LIMIT 1""", (vigencia, codigo_tj))
        unitario = (preco_da_faixa if preco_da_faixa is not None
                    else CENP._preco_do_item(con, codigo_tj, vigencia))
        if not servico or unitario is None:
            raise AReceberError(
                f"O item {codigo_tj} da custa do retorno não está na tabela "
                f"{vigencia} do caixa. Confira a tabela em Administrativo → "
                f"Caixa antes de lançar.")
        itens.append({"codigo_tj": codigo_tj, "servico": int(servico["codigo"]),
                      "descricao": servico["descricao"], "quantidade": quantidade,
                      "total_centavos": unitario * quantidade})
    soma = sum(i["total_centavos"] for i in itens)
    if soma != custa:
        raise AReceberError(
            f"A soma dos itens (R$ {soma // 100},{soma % 100:02d}) não bate com a "
            f"custa que o retorno leva (R$ {custa // 100},{custa % 100:02d}). "
            f"Nada foi lançado: confira a tabela de emolumentos.")
    return itens


def cobrar_a_retirada(con, *, ato_id: Any, caixa_id: int, agora: str,
                      hoje: str, hora: str, pagador: str | None = None,
                      usuario: str | None = None) -> dict:
    """Lança no caixa, «a receber pela CRA», a custa do retorno. ESCREVE.

    Um lançamento por item de `itens_da_retirada`, todos com a chave da
    desistência, pela tabela do dia dela. O que o caixa calcular tem de dar
    o que o retorno leva, item por item; se não der, nada fica (a transação
    é de quem chama). O devido a posteriori do título que é desses itens
    (protocolização, intimação, arquivamento, folhas) fecha pelo lançamento
    do mesmo item — a retirada o paga —, e volta a PENDENTE no estorno.
    """
    import ato_selado as AS
    a = _ato_para_o_retorno(con, ato_id)
    itens = itens_da_retirada(con, ato_id=ato_id)
    lancados = []
    for it in itens:
        try:
            r = AS.cobrar(con, tabela="pt_atos", ato_id=int(ato_id),
                          servico=it["servico"], quantidade=it["quantidade"],
                          agora=agora, hoje=hoje, hora=hora, caixa_id=caixa_id,
                          pagador=pagador, forma_pagamento=FORMA,
                          descricao=(f"Desistência pela CRA — {it['codigo_tj']} "
                                     f"(custa do retorno)"),
                          data_do_ato=a["data_ato"], usuario_id=None)
        except AS.AtoError as erro:
            raise AReceberError(str(erro)) from erro
        if int(r["total_centavos"]) != it["total_centavos"]:
            raise AReceberError(
                f"O caixa calculou o item {it['codigo_tj']} em R$ "
                f"{int(r['total_centavos']) // 100},{int(r['total_centavos']) % 100:02d}, "
                f"e o retorno leva R$ {it['total_centavos'] // 100},"
                f"{it['total_centavos'] % 100:02d}. Nada foi lançado: confira a "
                f"tabela de emolumentos.")
        lancados.append({**it, "lancamento_id": int(r["lancamento_id"])})
    fechados = _fechar_os_devidos(con, titulo_id=a["titulo_id"], ato_id=int(ato_id),
                                  lancados=lancados, data_da_tabela=a["data_ato"],
                                  agora=agora, usuario=usuario)
    return {"itens": lancados, "devidos_fechados": fechados,
            "total_centavos": sum(i["total_centavos"] for i in lancados)}


def _fechar_os_devidos(con, *, titulo_id: int, ato_id: int, lancados: list[dict],
                       data_da_tabela: Any, agora: str, usuario: str | None) -> int:
    """O devido a posteriori que a retirada paga fecha pelo item dela. ESCREVE.

    CADA ITEM LANÇADO FECHA NO MÁXIMO UM DEVIDO (verificação do #652, B2):
    o do mesmo código (a faixa conta: 17.4.4 paga o 17.4.x) e de quantidade
    que o item cobre, do mais antigo para o mais novo. Com duas intimações
    17.2 devidas, a retirada paga uma; a outra continua PENDENTE — é o
    «devido fora da retirada», que fica visível na ficha.
    """
    import caixa_protocolo as CXP
    bd = banco(con)
    if not bd.tem_tabela("pt_emolumentos_diferidos"):
        return 0

    def casa(item: dict, codigo: str) -> bool:
        if item["codigo_tj"] == codigo:
            return True
        faixa = CXP.subitem_da_faixa(item["codigo_tj"])
        return bool(faixa) and faixa == CXP.subitem_da_faixa(codigo)

    livres = list(lancados)
    fechados = 0
    for d in bd.ler(
            """SELECT d.id, d.quantidade, s.codigo_tj FROM pt_emolumentos_diferidos d
                 LEFT JOIN cx_servicos s ON s.codigo = d.servico
                WHERE d.titulo_id = %s AND d.situacao = 'PENDENTE'
                ORDER BY d.id""", (int(titulo_id),)):
        codigo = str(d["codigo_tj"] or "").strip()
        quantidade = int(d["quantidade"] or 1)
        item = next((i for i in livres if casa(i, codigo)
                     and quantidade <= int(i["quantidade"])), None)
        if not item:
            continue
        livres.remove(item)
        lid = item["lancamento_id"]
        fechados += len(bd.escrever(
            """UPDATE pt_emolumentos_diferidos
                  SET situacao = 'COBRADO', cobrado_no_ato_id = %s,
                      lancamento_id = %s, data_da_tabela = %s,
                      cobrado_em = %s, cobrado_por = %s
                WHERE id = %s AND situacao = 'PENDENTE' RETURNING id""",
            (ato_id, lid, str(data_da_tabela or "")[:10] or None, agora, usuario,
             int(d["id"]))) or [])
    return fechados


# ------------------------------------------- os fundos só depois da baixa

def selos_a_receber(con) -> dict[int, str | None]:
    """`sd_selos.id` → o dia da baixa (ou None) do selo pago a receber. Só LÊ.

    O selo do ato coberto pelo «a receber pela CRA» (`cx_selo_coberturas`):
    os fundos dele só se repassam depois do recebimento (CNN art. 370,
    § 2º). Quem soma o repasse tira estes selos do mês do uso e os põe no
    dia da baixa; sem baixa — também o do lançamento estornado antes dela —,
    ficam fora.
    """
    bd = banco(con)
    if not (bd.tem_tabela("sd_selos") and bd.tem_tabela("cx_selo_coberturas")):
        return {}
    tem_baixa = bd.tem_tabela("pt_cra_recebimentos")
    linhas = bd.ler(
        f"""SELECT DISTINCT s.id,
                   {"r.recebido_em" if tem_baixa else "NULL"} AS recebido_em
              FROM sd_selos s
              JOIN cx_selo_coberturas c
                ON c.tabela = s.tabela AND c.ato_id = s.ato_id AND c.forma = %s
              {"LEFT JOIN pt_cra_recebimentos r ON r.ato_id = s.ato_id" if tem_baixa else ""}
             WHERE s.tabela = 'pt_atos'""", (FORMA,))
    return {int(x["id"]): (str(x["recebido_em"])[:10] if x["recebido_em"] else None)
            for x in linhas}


# ------------------------------------------------------------ a lista

def _custa_no_retorno(con, retorno_id: Any, protocolo: Any) -> int | None:
    """Os centavos da posição 467 da linha do título no retorno gravado. Só LÊ."""
    if not retorno_id:
        return None
    linha = banco(con).um("SELECT conteudo FROM pt_retornos WHERE id = %s",
                          (int(retorno_id),))
    alvo = str(protocolo or "").strip().lstrip("0")
    for registro in str((linha or {}).get("conteudo") or "").replace("\r", "").split("\n"):
        if len(registro) < 476 or registro[:1] != "1" or registro[457] != "3":
            continue
        if registro[447:457].strip().lstrip("0") == alvo:
            try:
                return int(registro[466:476])
            except ValueError:
                return None
    return None


def _lancamentos_abertos(con) -> list[dict]:
    bd = banco(con)
    if not bd.tem_tabela("cx_lancamentos"):
        return []
    return bd.ler(
        """SELECT * FROM cx_lancamentos
            WHERE forma_pagamento = %s AND origem = 'ATO' AND sentido = 'ENTRADA'
              AND COALESCE(estornado, 0) = 0 AND COALESCE(excluido, 0) = 0
            ORDER BY id""", (FORMA,))


def recebiveis(con, *, hoje: Any) -> dict:
    """O que a CRA deve à casa, título por título. Só LÊ.

    Devolve `{"abertos", "recebidos", "sem_desistencia"}`. Cada recebível traz
    o título, o protocolo, o apresentante, o valor lançado (com os fundos), a
    data, a desistência, o retorno que levou o valor e a custa que ele levou
    na posição 467, e a baixa quando houver. `sem_desistencia` é o lançamento
    cuja desistência não ficou de pé (o selo não saiu e o ato se desfez): ele
    se estorna no caixa.
    """
    bd = banco(con)
    dia_de_hoje = _dia(hoje) or date.today()
    por_titulo: dict[int, dict] = {}
    sem_desistencia: list[dict] = []
    for lan in _lancamentos_abertos(con):
        ato_id = _ato_da_chave(lan["origem_chave"])
        ato = (bd.um("""SELECT id, titulo_id, tipo, COALESCE(cancelado, 0) AS cancelado
                          FROM pt_atos WHERE id = %s""", (ato_id,))
               if ato_id else None)
        if not ato:
            sem_desistencia.append({"lancamento": lan, "titulo": None})
            continue
        tid = int(ato["titulo_id"])
        # O ÓRFÃO NÃO É RECEBÍVEL (verificação do #652, achado A1): o
        # lançamento de ato desfeito (o selo que falhou) ou de ato que não é
        # a desistência fica fora da soma, e aparece para o estorno.
        if ato["cancelado"] or ato["tipo"] != "DESISTENCIA":
            sem_desistencia.append({"lancamento": lan, "titulo": bd.um(
                "SELECT id, numero_titulo FROM pt_titulos WHERE id = %s", (tid,))})
            continue
        grupo = por_titulo.setdefault(tid, {"lancamentos": []})
        grupo["lancamentos"].append(lan)
    abertos, recebidos = [], []
    for tid, grupo in sorted(por_titulo.items()):
        tit = bd.um(
            """SELECT id, numero_titulo, protocolo, apresentante_codigo,
                      apresentante_nome, situacao, valor_centavos
                 FROM pt_titulos WHERE id = %s""", (tid,))
        desistencia = _desistencia_viva(con, tid)
        if not desistencia:
            sem_desistencia.extend({"lancamento": lan, "titulo": tit}
                                   for lan in grupo["lancamentos"])
            continue
        # Só os lançamentos da desistência VIVA são o recebível dela.
        lancs = [lan for lan in grupo["lancamentos"]
                 if _ato_da_chave(lan["origem_chave"]) == int(desistencia["id"])]
        sem_desistencia.extend({"lancamento": lan, "titulo": tit}
                               for lan in grupo["lancamentos"] if lan not in lancs)
        if not lancs:
            continue
        fundos = {f: sum(_centavos(l.get(f)) for l in lancs) for f in FUNDOS}
        datas = sorted(str(l["data"] or "")[:10] for l in lancs)
        retorno = (bd.um("""SELECT id, nome_arquivo, gerado_em, cra_enviado_em
                              FROM pt_retornos WHERE id = %s""",
                         (int(desistencia["retorno_id"]),))
                   if desistencia.get("retorno_id") else None)
        baixa = (bd.um("SELECT * FROM pt_cra_recebimentos WHERE ato_id = %s",
                       (int(desistencia["id"]),))
                 if bd.tem_tabela("pt_cra_recebimentos") else None)
        primeiro = _dia(datas[0]) if datas else None
        item = {
            "titulo_id": tid,
            "numero_titulo": (tit or {}).get("numero_titulo"),
            "protocolo": (tit or {}).get("protocolo"),
            "apresentante": " — ".join(x for x in (
                str((tit or {}).get("apresentante_codigo") or "").strip(),
                str((tit or {}).get("apresentante_nome") or "").strip()) if x),
            "ato_id": int(desistencia["id"]),
            "data_desistencia": str(desistencia["data_ato"] or "")[:10],
            "data": datas[0] if datas else "",
            "data_br": _br(datas[0] if datas else None),
            "lancamentos": [int(l["id"]) for l in lancs],
            "valor_centavos": sum(_centavos(l["valor"]) for l in lancs),
            "fundos": fundos,
            "retorno": dict(retorno) if retorno else None,
            "custa_no_retorno": (_custa_no_retorno(con, retorno["id"],
                                                   (tit or {}).get("protocolo"))
                                 if retorno else None),
            "dias": (dia_de_hoje - primeiro).days if primeiro else 0,
            "baixa": dict(baixa) if baixa else None,
        }
        (recebidos if baixa else abertos).append(item)
    return {"abertos": abertos, "recebidos": recebidos,
            "sem_desistencia": sem_desistencia}


def vencidos(con, *, hoje: Any, dias: int = DIAS_PARA_O_AVISO) -> list[dict]:
    """Os recebíveis abertos há MAIS de `dias` dias. Só LÊ."""
    return [r for r in recebiveis(con, hoje=hoje)["abertos"] if r["dias"] > dias]


# ------------------------------------------------------------ a baixa

def registrar_recebimento(con, *, ato_id: Any, recebido_em: Any, forma: Any,
                          comprovante: Any, valor: Any = None,
                          observacao: Any = None, hoje: Any, agora: str,
                          usuario: str | None) -> dict:
    """O dinheiro da CRA chegou: data, forma real e comprovante. ESCREVE.

    Não lança no caixa: o lançamento do recebível já está lá, desde a
    desistência. O valor, quando não vem, é o lançado — que é a custa do
    retorno (`cobrar_a_retirada`); diferente, só com observação.
    """
    bd = banco(con)
    try:
        ato_id = int(ato_id)
    except (TypeError, ValueError):
        raise AReceberError("Escolha o recebível.") from None
    bd.travar(f"pt_cra_recebimentos:{ato_id}")
    item = next((r for r in recebiveis(con, hoje=hoje)["abertos"]
                 if r["ato_id"] == ato_id), None)
    if not item:
        ja = bd.um("SELECT recebido_em FROM pt_cra_recebimentos WHERE ato_id = %s",
                   (ato_id,))
        if ja:
            raise AReceberError(
                f"Este recebível já tem baixa (recebido em {_br(ja['recebido_em'])}).")
        raise AReceberError(
            "Este ato não tem valor a receber pela CRA em aberto (ou o "
            "lançamento foi estornado).")
    dia = _dia(recebido_em)
    if not dia:
        raise AReceberError("Informe a data em que o dinheiro chegou.")
    if dia > (_dia(hoje) or date.today()):
        raise AReceberError("A data do recebimento não pode ser depois de hoje.")
    if item["data_desistencia"] and dia < _dia(item["data_desistencia"]):
        raise AReceberError(
            f"A data do recebimento é anterior à desistência "
            f"({_br(item['data_desistencia'])}).")
    # O MÊS JÁ FECHADO (verificação do #652, B4). A data da baixa põe os
    # fundos no repasse daquele mês; o mês cujo Livro Diário já foi gerado
    # (`livro_diario.gerar`, a fotografia do art. 205) está fechado, e a
    # baixa nele mudaria um repasse já apurado.
    mes = dia.isoformat()[:7]
    if bd.tem_tabela("ld_geracoes") and bd.um(
            "SELECT id FROM ld_geracoes WHERE competencia = %s LIMIT 1", (mes,)):
        raise AReceberError(
            f"O Livro Diário de {mes[5:7]}/{mes[:4]} já foi gerado, e a baixa "
            f"nesse mês mudaria o repasse de um mês fechado. Registre a baixa "
            f"com uma data do mês corrente (os fundos entram no repasse dele) "
            f"e diga na observação o dia em que o dinheiro chegou.")
    forma = str(forma or "").strip().upper()
    if forma not in FORMAS_DA_BAIXA:
        raise AReceberError(
            "Diga a forma em que o dinheiro chegou: "
            + ", ".join(FORMAS_DA_BAIXA.values()) + ".")
    texto = str(comprovante or "").strip()
    if len(texto) < MINIMO_DO_COMPROVANTE:
        raise AReceberError(
            "Identifique o comprovante (o número da transferência, a linha do "
            "extrato ou o documento guardado).")
    # A BAIXA CONFERE O LANÇADO (decisão do titular, 02/12/2026): o lançado
    # é a custa do retorno, item por item. Valor diferente só com o porquê.
    valor_centavos = (_centavos(valor) if str(valor or "").strip()
                      else item["valor_centavos"])
    if valor_centavos <= 0:
        raise AReceberError("O valor recebido tem de ser maior que zero.")
    if (valor_centavos != item["valor_centavos"]
            and not str(observacao or "").strip()):
        lancado = item["valor_centavos"]
        raise AReceberError(
            f"O valor recebido não confere com o lançado (R$ {lancado // 100},"
            f"{lancado % 100:02d}). Se a CRA pagou outro valor, diga o porquê "
            f"na observação.")
    novo = bd.escrever(
        """INSERT INTO pt_cra_recebimentos(ato_id, titulo_id, valor_centavos,
               valor_lancado_centavos, recebido_em, forma_pagamento,
               comprovante, observacao, registrado_em, registrado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (ato_id) DO NOTHING RETURNING id""",
        (ato_id, item["titulo_id"], valor_centavos, item["valor_centavos"],
         dia.isoformat(), forma, texto,
         (str(observacao or "").strip() or None), agora, usuario))
    if not novo:
        raise AReceberError("Este recebível já tem baixa.")
    return {"id": int(novo[0]["id"]), "ato_id": ato_id,
            "titulo_id": item["titulo_id"], "numero_titulo": item["numero_titulo"],
            "valor_centavos": valor_centavos,
            "valor_lancado_centavos": item["valor_centavos"],
            "recebido_em": dia.isoformat(), "forma": forma}


# ------------------------------------------------------------ o estorno

def recusa_do_estorno(con, lancamento: dict) -> str | None:
    """O recebível já tem baixa? Então o lançamento dele não se estorna. Só LÊ."""
    if str(lancamento.get("forma_pagamento") or "") != FORMA:
        return None
    bd = banco(con)
    if not bd.tem_tabela("pt_cra_recebimentos"):
        return None
    ato_id = _ato_da_chave(lancamento.get("origem_chave"))
    if not ato_id:
        return None
    # SÓ A BAIXA DO ATO DO PRÓPRIO LANÇAMENTO (verificação do #652, A1): o
    # órfão de outro ato do título continua estornável depois da baixa.
    baixa = bd.um("SELECT recebido_em FROM pt_cra_recebimentos WHERE ato_id = %s",
                  (int(ato_id),))
    if not baixa:
        return None
    return (f"Este lançamento é de um valor a receber pela CRA que já chegou "
            f"(baixa de {_br(baixa['recebido_em'])}). O dinheiro entrou: o "
            f"estorno não cabe. Fale com o oficial.")


def desfazer_com_o_ato(con, ato_id: int, *, motivo: str, agora: str,
                       usuario: str | None) -> int:
    """O ato desfeito (o selo que não saiu) leva junto o «a receber». ESCREVE.

    Esta forma não tem dinheiro na gaveta: o lançamento do ato que não
    existiu se EXCLUI (com o motivo, o registro fica), e o devido que ele
    fechou volta a PENDENTE. Sem isto, a nova tentativa somava o órfão ao
    recebível (verificação do #652, achado A1). As outras formas não mudam:
    dinheiro recebido se corrige por estorno, na gaveta.
    """
    bd = banco(con)
    if not bd.tem_tabela("cx_lancamentos"):
        return 0
    linhas = bd.escrever(
        """UPDATE cx_lancamentos
              SET excluido = 1, motivo_exclusao = %s, excluido_em = %s,
                  excluido_por = %s
            WHERE origem = 'ATO' AND origem_chave LIKE %s
              AND forma_pagamento = %s
              AND COALESCE(estornado, 0) = 0 AND COALESCE(excluido, 0) = 0
           RETURNING id""",
        (motivo, agora, usuario, f"pt_atos:{int(ato_id)}:%", FORMA)) or []
    for linha in linhas:
        devolver_o_devido(con, int(linha["id"]))
    return len(linhas)


def devolver_o_devido(con, lancamento_id: int) -> int:
    """O lançamento estornado devolve o devido que ele fechou. ESCREVE.

    O devido (`pt_emolumentos_diferidos`) que este lançamento deu por COBRADO
    volta a PENDENTE: o dinheiro (ou o recebível) que o fechava saiu do caixa,
    e o título volta a dever o que devia. Devolve quantos voltaram.
    """
    bd = banco(con)
    if not bd.tem_tabela("pt_emolumentos_diferidos"):
        return 0
    voltaram = bd.escrever(
        """UPDATE pt_emolumentos_diferidos
              SET situacao = 'PENDENTE', cobrado_no_ato_id = NULL,
                  lancamento_id = NULL, data_da_tabela = NULL,
                  cobrado_em = NULL, cobrado_por = NULL
            WHERE lancamento_id = %s AND situacao = 'COBRADO'
           RETURNING id""", (int(lancamento_id),))
    return len(voltaram or [])


def prazo_do_aviso(item: dict) -> date | None:
    """O dia em que o recebível passa a aviso. Só calcula."""
    d = _dia(item.get("data"))
    return d + timedelta(days=DIAS_PARA_O_AVISO) if d else None
