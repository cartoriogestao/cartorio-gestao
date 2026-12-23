"""O que a CENPROT manda, e o que a casa responde — o domínio.

Ordem do oficial em 02/09/2026: *«acho que agora poderemos resolver todos
problemas do protesto. vamos integrar a api»*, e depois *«pode seguir na
construção»*.

**ESTE MÓDULO NÃO LAVRA ATO, E ISSO É A QUARTA VEZ QUE A REGRA APARECE** —
depois do usucapião, das fraudes e do CNIB. Ele baixa a pendência, guarda o
teor congelado, mostra ao balcão, registra a decisão do oficial e sobe a
resposta. **O ato de cancelamento continua se lavrando na ficha do título**,
com hipótese do catálogo e fundamento escrito; a sustação continua sendo
registrada por quem recebeu o mandado. Há teste que varre os nomes públicos
procurando `lavrar`, `protestar`, `cancelar_titulo`, `selar` e `cobrar`.

**BAIXAR E ENVIAR RECEBEM `db`; O RESTO RECEBE `con`.** É a mesma assinatura
de `ato_selado.obter_selo` e da ajuda do Claude, e pelo mesmo motivo: assim
**não há como chamar a rede de dentro de uma transação sem reparar**. Um
`BEGIN IMMEDIATE` segurado por trinta segundos de rede põe todo outro balcão
no `busy_timeout`.

**DECIDIR E ENVIAR SÃO DOIS PASSOS.** É a forma de `conferir`/`receber` da
remessa da CRA, e pela mesma razão: o que sobe **muda coisa na Central** —
aprova anuência, orça certidão, cancela protesto — e um botão que decidisse e
mandasse no mesmo clique faria vinte respostas saírem de uma vez, sem ninguém
ter olhado a vigésima.

**OS NOMES DOS CAMPOS SÃO MEDIDOS NO `swagger.yaml`, E NÃO SUPOSTOS.** Eu já
os inventei uma vez neste mesmo trabalho, e errei em quase todos — o estrago
seria calado, porque campo que a Central não conhece ela ignora. O que está
escrito aqui saiu do contrato, e há teste que confere cada um contra ele.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta
from typing import Any

import cenprot_api as API
from bd_nativo import banco
import centrais_cred as CRED
import cn_schema as CN
import custas
import protesto_cenprot as PC


class PendenciaError(ValueError):
    """Erro de regra, com a mensagem pronta para o balcão."""


# COMO CADA ESPÉCIE SE BAIXA. Uma linha por espécie, e não cinco funções que
# fazem a mesma coisa — a lição do núcleo outra vez.
BAIXA_DA_ESPECIE: dict[str, Any] = {
    CN.ANUENCIA: API.anuencias,
    CN.CERTIDAO: API.certidoes,
    CN.CANCELAMENTO: API.pedidos_de_cancelamento,
    CN.DECISAO_JUDICIAL: API.decisoes_judiciais,
    CN.PEDIDO_PROTESTO: API.pedidos_de_protesto,
    CN.RENEGOCIACAO: API.renegociacoes,
}

# O CAMPO QUE IDENTIFICA CADA PENDÊNCIA NA RESPOSTA DA CENTRAL — **medido**,
# um por um, e eles NÃO se chamam a mesma coisa:
#
#     /v2/anuencias              cd_anuencia
#     /v2/certidoes              cd_pedido
#     /cancelamento/pedidos      nr_pedido          ← e não `cd_pedido`
#     /decisao-judicial/pendentes  nm_chave         ← não há `cd_*` nenhum
#     /pedidos/consulta          cd_pedido_protesto
CODIGO_DA_ESPECIE: dict[str, str] = {
    CN.ANUENCIA: "cd_anuencia",
    CN.CERTIDAO: "cd_pedido",
    CN.CANCELAMENTO: "nr_pedido",
    CN.DECISAO_JUDICIAL: "nm_chave",
    CN.PEDIDO_PROTESTO: "cd_pedido_protesto",
    # `/renegociacoes` → `cd_renegociacao_divida`, e o nome dele é o
    # sexto diferente numa API só. Medido no schema da resposta.
    CN.RENEGOCIACAO: "cd_renegociacao_divida",
}

# **O DO CANCELAMENTO É O ÚNICO QUE NÃO SE LÊ DIRETO, e fica declarado.**
#
# O `POST /cancelamento/cancelar-protesto` exige `cd_pedido` — «ID do pedido
# (tabela pedidos) obtido via GET /cancelamento/pedidos» —, e o GET **não
# devolve campo com esse nome**: devolve `nr_pedido` e `cd_pedido_cartorio`.
#
# Quem desempata são os EXEMPLOS do próprio contrato, que trazem números
# diferentes de propósito:
#
#     POST cd_pedido            example: 1000001
#     GET  nr_pedido            example: 1000001     ← bate
#     GET  cd_pedido_cartorio   example:  100001     ← não bate
#
# Mais o nome: `cd_pedido_cartorio` é o código **do cartório** para aquele
# pedido, que é outra coisa. **Um caso que separa vale mais que cinco que
# concordam** — é a régua que já decidiu o `numerotitulo` do edital.
#
# **E ISTO ESTÁ A CONFERIR NA HOMOLOGAÇÃO**, que é para isso que ela serve. A
# tela mostra o número antes de mandar, e a P21 vai liberar o ambiente de
# teste: enquanto não se conferir lá, o balcão vê de onde o número saiu.
CODIGO_DO_CANCELAMENTO_A_CONFERIR = (
    "O número que sobe no cancelamento é o `nr_pedido` que a Central devolveu. "
    "Confira-o na homologação antes de usar em produção — o contrato o chama "
    "de `cd_pedido` no envio e de `nr_pedido` na resposta.")

# ONDE MORA A CHAVE E O PROTOCOLO, quando a espécie os traz. São os dois
# campos por onde a pendência acha o título desta casa.
CAMPO_DA_CHAVE = "nm_chave"
CAMPO_DO_PROTOCOLO = "nm_nr_protocolo"

# O QUE A LINHA DA LISTA MOSTRA, na ordem em que o balcão lê.
CAMPOS_DO_RESUMO: tuple[str, ...] = (
    "nm_devedor", "nm_nr_titulo", "nm_nr_protocolo", "vl_protesto",
    "vl_titulo", "dt_pedido", "dt_solicitacao_anuencia", "dt_ocorrencia",
    # DA RENEGOCIAÇÃO: o que o devedor propôs, quando vence e em que pé
    # está. Sem eles a linha da proposta sairia com o nome do devedor e
    # mais nada — e o que se decide aqui é o valor.
    "vl_proposta", "dt_vencimento_proposta", "nm_descricao")


def _procurar(item: Any, campo: str) -> Any:
    """O valor daquele campo, **em qualquer profundidade** da resposta.

    **A CENTRAL DEVOLVE ANINHADO**, e não plano: o pedido de cancelamento vem
    em `dados_pedido`, `dados_solicitante`, `dados_cartorio` e `dados_anuencia`.
    Escrever o caminho de cada campo daria uma tabela de caminhos que
    envelheceria na primeira versão da API — e a resposta é dela, não nossa.

    Procura em largura, para que o campo do primeiro nível ganhe do homônimo
    de dentro de um bloco: `nm_chave` do pedido vale mais que o da anuência
    citada nele.
    """
    fila: list[Any] = [item]
    while fila:
        atual = fila.pop(0)
        if isinstance(atual, dict):
            if campo in atual and atual[campo] not in (None, ""):
                return atual[campo]
            fila.extend(v for v in atual.values() if isinstance(v, (dict, list)))
        elif isinstance(atual, list):
            fila.extend(v for v in atual if isinstance(v, (dict, list)))
    return None


def _resumo(item: Any) -> str:
    """A linha que o balcão lê, sem ele ter de abrir o JSON."""
    partes = []
    for campo in CAMPOS_DO_RESUMO:
        valor = _procurar(item, campo)
        if valor not in (None, ""):
            partes.append(str(valor))
        if len(partes) >= 4:
            break
    return " · ".join(partes)


def _lista_da_resposta(resposta: Any) -> list[dict]:
    """A lista de itens, venha ela crua ou embrulhada.

    **A MESMA API RESPONDE DAS DUAS FORMAS**, e por isso isto não se supõe: uns
    caminhos devolvem o array direto e outros o põem dentro de `data`, `dados`
    ou `pedidos`. Ler só um jeito faria metade das telas dizer «nada pendente»
    com a Central cheia — o pior tipo de zero, o que tem cara de medição.
    """
    if isinstance(resposta, list):
        return [i for i in resposta if isinstance(i, dict)]
    if isinstance(resposta, dict):
        for chave in ("data", "dados", "pedidos", "items", "resultado"):
            dentro = resposta.get(chave)
            if isinstance(dentro, list):
                return [i for i in dentro if isinstance(i, dict)]
        # um item só, fora de lista
        if any(k.startswith(("cd_", "nr_", "nm_", "dados_")) for k in resposta):
            return [resposta]
    return []


def _titulo_da_pendencia(con: Any, item: dict) -> int | None:
    """O título desta casa, achado pela chave ou pelo protocolo. Só LÊ.

    **A CHAVE VEM PRIMEIRO PORQUE ELA É NACIONAL** — carrega o código IBGE do
    município e o número do cartório —, e o protocolo **não é**: a serventia
    vizinha tem o protocolo 2604170001 tanto quanto esta. É a mesma razão pela
    qual `protesto_imagens` prende por duas partes.

    **Não achar não é defeito**: a pendência entra assim mesmo, e a tela mostra
    que ela não casou. Pendência sem título é justamente o que o balcão precisa
    olhar primeiro — pode ser título que não entrou, ou pedido de outra casa.
    """
    chave = PC.so_digitos(_procurar(item, CAMPO_DA_CHAVE) or "")
    if chave and PC.decompor_chave(chave):
        linha = banco(con).ler(
            "SELECT id FROM pt_titulos WHERE chave_cenprot = %s ORDER BY id LIMIT 2",
            (chave,))
        if len(linha) == 1:
            return int(linha[0]["id"])
        if len(linha) > 1:
            # Duas linhas com a mesma chave é defeito de dado, e escolher uma
            # seria escolher no escuro. Fica sem casar, e à vista.
            return None
    protocolo = str(_procurar(item, CAMPO_DO_PROTOCOLO) or "").strip()
    if protocolo:
        linha = banco(con).ler(
            "SELECT id FROM pt_titulos WHERE TRIM(protocolo) = %s ORDER BY id LIMIT 2",
            (protocolo,))
        if len(linha) == 1:
            return int(linha[0]["id"])
    return None


def _especie(qual: Any) -> str:
    nome = str(qual or "").strip().upper()
    if nome not in CN.ESPECIES:
        raise PendenciaError(
            f"Espécie desconhecida: «{qual}». As que existem são "
            f"{', '.join(CN.ESPECIES)}.")
    return nome


# ------------------------------------------------------------------ baixar


def baixar(db, especie: Any, *, ambiente: Any = CRED.PRODUCAO,
           quem: str = "", pasta=None, **filtros) -> dict:
    """Traz da Central o que está pendente e guarda o que ainda não estava.

    **RECEBE `db`, E NÃO `con`** — a chamada de rede acontece FORA de qualquer
    transação, e só depois se abre a transação curta que grava.

    Devolve `{especie, ambiente, vieram, entraram, repetidas, sem_titulo}`.
    **`vieram` e `entraram` são contadores diferentes**, e somá-los é o defeito
    que a carga do acervo já cometeu: repetida não é entrada, e dizer «entraram
    50» numa baixa em que 48 já estavam faria o balcão procurar 50 linhas
    novas.
    """
    qual = _especie(especie)
    # SÓ PRODUÇÃO desde 14/10/2026 — ordem do oficial. Vazio é produção;
    # homologação pedida volta com a frase, e não se baixa.
    onde = CRED.ambiente_de_uso(CRED.CENPROT, ambiente)
    resposta = BAIXA_DA_ESPECIE[qual](onde, pasta=pasta, **filtros)
    itens = _lista_da_resposta(resposta)

    campo = CODIGO_DA_ESPECIE[qual]
    entraram = repetidas = sem_codigo = sem_titulo = 0
    agora = db.now()
    with db.transaction() as con:
        for item in itens:
            codigo = str(_procurar(item, campo) or "").strip()
            if not codigo:
                # **NÃO SE INVENTA CÓDIGO.** Sem ele não há como responder à
                # Central, e uma linha sem resposta possível é pior que a
                # ausência dela: o balcão a olharia todo dia sem saída.
                sem_codigo += 1
                continue
            titulo_id = _titulo_da_pendencia(con, item)
            if titulo_id is None:
                sem_titulo += 1
            novas = banco(con).escrever(
                """INSERT INTO cn_pendencias
                       (especie, ambiente, codigo, chave, titulo_id, teor,
                        resumo, baixada_em, baixada_por, situacao)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT DO NOTHING RETURNING id""",
                (qual, onde, codigo,
                 PC.so_digitos(_procurar(item, CAMPO_DA_CHAVE) or "") or None,
                 titulo_id, json.dumps(item, ensure_ascii=False),
                 _resumo(item), agora, quem or None, CN.PENDENTE))
            # **CONTAR PELO `lastrowid` MUDAR, e não pela tentativa.** O
            # `OR IGNORE` não estoura no repetido, e contar tentativa foi
            # exatamente o que fez a carga dizer «entraram 20» com a tabela
            # em zero.
            if novas:
                entraram += 1
            else:
                repetidas += 1
    return {"especie": qual, "ambiente": onde, "vieram": len(itens),
            "entraram": entraram, "repetidas": repetidas,
            "sem_codigo": sem_codigo, "sem_titulo": sem_titulo}


# ------------------------------------------------------------------ o clique da CRA

# O QUE O BOTÃO DA REMESSA TAMBÉM BAIXA NA CENPROT. A mesma lista da tela
# manual, na ordem em que o balcão fala delas. Não inclui resposta: `enviar`
# continua sendo outro botão, olhado item a item.
ESPECIES_DO_CLIQUE_DA_CRA: tuple[str, ...] = (
    CN.ANUENCIA, CN.DECISAO_JUDICIAL, CN.CANCELAMENTO, CN.CERTIDAO,
    CN.PEDIDO_PROTESTO, CN.RENEGOCIACAO)

# Sete dias corridos, com o dia do clique. Cobre o fim de semana e um feriado
# encostado (o clique é uma vez por dia). Repetir é seguro: a baixa não
# duplica linha (`ON CONFLICT DO NOTHING`) e não responde à Central.
DIAS_DO_CLIQUE_DA_CRA = 7


def _dia_iso(texto: Any) -> date:
    bruto = str(texto or "").strip()[:10]
    try:
        return date.fromisoformat(bruto)
    except ValueError as erro:
        raise PendenciaError(
            f"Data inválida para baixar a CENPROT: «{texto}».") from erro


def periodo_do_clique(dia: Any) -> tuple[str, str]:
    """O intervalo que o clique da CRA pede à CENPROT. Só calcula."""
    fim = _dia_iso(dia)
    inicio = fim - timedelta(days=DIAS_DO_CLIQUE_DA_CRA - 1)
    return inicio.isoformat(), fim.isoformat()


def _filtros_do_clique(especie: str, quando: str, inicio: str, fim: str) -> dict:
    """Os nomes de data de cada espécie — os mesmos da tela manual."""
    if especie == CN.DECISAO_JUDICIAL:
        return {"de": inicio, "ate": fim}
    if especie == CN.PEDIDO_PROTESTO:
        return {"data": quando}
    return {"inicio": inicio, "fim": fim}


def _somar_baixa(acumulado: dict | None, parte: dict) -> dict:
    if acumulado is None:
        return dict(parte)
    for chave in ("vieram", "entraram", "repetidas", "sem_codigo", "sem_titulo"):
        acumulado[chave] = int(acumulado.get(chave) or 0) + int(parte.get(chave) or 0)
    return acumulado


def frase_da_baixa(resultado: dict) -> tuple[str, str]:
    """A frase do balcão e a cor do aviso. Só calcula. Sem nome de pessoa."""
    nome = CN.NOME_DA_ESPECIE.get(resultado.get("especie"), "Pendência da CENPROT")
    if not resultado.get("ok", True):
        return (f"{nome} — não baixou: {resultado.get('erro') or 'falha sem detalhe'}.",
                "danger")
    texto = (f"{nome}: vieram {resultado['vieram']}, "
             f"{resultado['entraram']} nova(s) e "
             f"{resultado['repetidas']} que já estavam.")
    if resultado.get("sem_titulo"):
        texto += f" {resultado['sem_titulo']} sem título desta casa."
    if resultado.get("sem_codigo"):
        texto += (f" {resultado['sem_codigo']} sem código, não entraram.")
    return texto, ("success" if resultado.get("entraram") else "info")


def trazer_com_a_cra(db, *, dia: Any, quem: str = "", pasta=None) -> list[dict]:
    """Baixa as pendências da CENPROT no mesmo clique da remessa. Não responde.

    Uma espécie que falha não derruba as outras nem a remessa. O pedido de
    protesto só aceita uma data: percorre o período, um dia por chamada.
    """
    inicio, fim = periodo_do_clique(dia)
    dias = []
    cursor = _dia_iso(inicio)
    ultimo = _dia_iso(fim)
    while cursor <= ultimo:
        dias.append(cursor.isoformat())
        cursor += timedelta(days=1)
    saida = []
    for especie in ESPECIES_DO_CLIQUE_DA_CRA:
        quando = dias if especie == CN.PEDIDO_PROTESTO else [fim]
        acumulado = None
        try:
            for dia_pedido in quando:
                parte = baixar(
                    db, especie, quem=quem, pasta=pasta,
                    **_filtros_do_clique(especie, dia_pedido, inicio, fim))
                acumulado = _somar_baixa(acumulado, parte)
            resultado = dict(acumulado or {}, ok=True, erro="")
        except Exception as erro:  # noqa: BLE001 — uma espécie não derruba o clique
            resultado = {"especie": especie, "ok": False,
                         "erro": str(erro).strip()[:300],
                         "vieram": 0, "entraram": 0, "repetidas": 0,
                         "sem_codigo": 0, "sem_titulo": 0}
        frase, cor = frase_da_baixa(resultado)
        saida.append({**resultado, "frase": frase, "cor": cor,
                      "inicio": inicio, "fim": fim})
    return saida


# ------------------------------------------------------------------ olhar


def abertas(con: Any, *, especie: Any = None,
            ambiente: Any = None, limite: int = 200) -> list[dict]:
    """A fila do balcão: o que chegou e ainda não foi respondido. Só LÊ."""
    onde = ["p.situacao NOT IN (%s, %s)"]
    valores: list[Any] = [CN.ENVIADA, CN.DISPENSADA]
    if especie:
        onde.append("p.especie = %s")
        valores.append(_especie(especie))
    if ambiente:
        onde.append("p.ambiente = %s")
        valores.append(str(ambiente).strip().upper())
    valores.append(int(limite))
    return banco(con).ler(
        f"""SELECT p.*, t.numero_titulo, t.protocolo AS titulo_protocolo,
                   t.situacao AS titulo_situacao
              FROM cn_pendencias p
              LEFT JOIN pt_titulos t ON t.id = p.titulo_id
             WHERE {' AND '.join(onde)}
             ORDER BY p.especie, p.baixada_em DESC, p.id DESC
             LIMIT %s""", valores)


def uma(con: Any, pendencia_id: int) -> dict | None:
    """Uma pendência, com o teor aberto para a tela mostrar. Só LÊ."""
    linha = banco(con).um(
        """SELECT p.*, t.numero_titulo, t.protocolo AS titulo_protocolo,
                  t.situacao AS titulo_situacao,
                  t.valor_centavos AS titulo_valor_centavos
             FROM cn_pendencias p
             LEFT JOIN pt_titulos t ON t.id = p.titulo_id
            WHERE p.id = %s""", (int(pendencia_id),))
    if linha is None:
        return None
    fora = dict(linha)
    try:
        fora["teor_aberto"] = json.loads(fora.get("teor") or "{}")
    except ValueError:
        # Teor que não abre continua valendo como registro do que chegou, e a
        # tela mostra o texto cru em vez de estourar.
        fora["teor_aberto"] = None
    try:
        fora["decisao_aberta"] = json.loads(fora.get("decisao") or "null")
    except ValueError:
        fora["decisao_aberta"] = None
    return fora


def retirada_sugerida(con: Any, pendencia: dict,
                      *, hoje: str) -> dict:
    """O que o devedor paga para retirar aquele título. Só LÊ.

    **É SUGESTÃO, E A TELA DIZ ISSO** — a mesma regra da receita de custas e da
    participação das partes na DOI: o número vem do que a casa cobra, e quem
    confirma é quem atende. Devolver como valor fechado faria o balcão cobrar
    pela tabela em vez de pelo caso.

    **E ELE NÃO SE DIGITAVA: JÁ ESTAVA CALCULADO.** `protesto_cenprot.
    precos_do_titulo` monta a retirada da constante somada da tabela mais a
    faixa do item 17.4 pelo valor do título — **166 de 173 no centavo**,
    medido no arquivo do ano que o oficial baixou do E-Ofício. A tela mandava
    redigitar o que o sistema sabia: é «a peça está pronta e quem devia
    chamá-la não chama», pela décima vez neste projeto.

    Devolve `{"centavos": int|None, "reais": str, "motivo": str}` — e
    **`None` não vira zero**: zero é uma afirmação («não custa nada»), e o
    devedor viria ao balcão com ela.
    """
    valor = pendencia.get("titulo_valor_centavos")
    if pendencia.get("titulo_id") is None or valor in (None, ""):
        return {"centavos": None, "reais": "",
                "motivo": ("esta pendência não casou com título desta casa, e "
                           "sem o valor do título não há faixa a aplicar")}
    try:
        vigente = custas.vigencia_do_dia(con, str(hoje)[:10])
        precos = PC.precos_do_titulo(con, int(valor),
                                     vigencia=int(vigente["codigo"]))
    except (custas.CustasError, PC.CenprotError) as erro:
        # **A FALHA VOLTA COMO MOTIVO, E NÃO COMO ZERO.** Zero num campo de
        # dinheiro é afirmação; «não deu para calcular» é o que se sabe.
        return {"centavos": None, "reais": "", "motivo": str(erro)}
    centavos = precos.get("retirada")
    if centavos is None:
        return {"centavos": None, "reais": "",
                "motivo": (f"o valor do título (R$ {int(valor) / 100:.2f}) não "
                           f"cai em nenhuma faixa do item 17.4 desta vigência")}
    return {"centavos": int(centavos),
            "reais": f"{int(centavos) // 100}.{int(centavos) % 100:02d}",
            "motivo": (f"somado da tabela desta casa: a constante da retirada "
                       f"mais a faixa do item 17.4 pelo valor do título "
                       f"(R$ {int(valor) / 100:.2f})")}


def custa_de_cancelamento_sugerida(con: Any, pendencia: dict,
                                   *, hoje: str) -> dict:
    """A custa de cancelamento daquele título. Só LÊ.

    **É OUTRO NÚMERO, E NÃO O DA RETIRADA.** `precos_do_titulo` devolve os
    dois — `retirada` e `cancelamento` —, e eles não são o mesmo: retirar é o
    devedor pagar antes de o protesto sair; cancelar é desfazer o protesto já
    lavrado. **O `cancelamento` já estava calculado e ninguém o usava** — a
    peça pronta que quem devia chamar não chamava, pela décima primeira vez
    neste projeto.

    Trocar um pelo outro mandaria à Central um valor que o devedor **paga**:
    é o tipo de engano que não aparece em tela nenhuma e só se descobre no
    balcão, com o cliente reclamando do preço.

    **É SUGESTÃO, e a tela diz isso** — a mesma regra da retirada. E `None`
    não vira zero: zero afirma «não custa nada», e o devedor viria com essa
    afirmação na mão.
    """
    valor = pendencia.get("titulo_valor_centavos")
    if pendencia.get("titulo_id") is None or valor in (None, ""):
        return {"centavos": None, "reais": "",
                "motivo": ("esta pendência não casou com título desta "
                           "casa, e sem o valor do título não há faixa a "
                           "aplicar")}
    try:
        vigente = custas.vigencia_do_dia(con, str(hoje)[:10])
        precos = PC.precos_do_titulo(con, int(valor),
                                     vigencia=int(vigente["codigo"]))
    except (custas.CustasError, PC.CenprotError) as erro:
        return {"centavos": None, "reais": "", "motivo": str(erro)}
    centavos = precos.get("cancelamento")
    if centavos is None:
        return {"centavos": None, "reais": "",
                "motivo": (f"o valor do título (R$ {int(valor) / 100:.2f}) não "
                           f"cai em nenhuma faixa desta vigência")}
    return {"centavos": int(centavos),
            "reais": f"{int(centavos) // 100}.{int(centavos) % 100:02d}",
            "motivo": (f"somado da tabela desta casa: a constante do "
                       f"cancelamento mais a faixa pelo valor do título "
                       f"(R$ {int(valor) / 100:.2f})")}


def painel(con: Any) -> list[dict]:
    """Quantas esperam, por espécie — para a tela do dia do Protesto.

    **CONTA, E NÃO JULGA.** Um zero aqui pode ser «nada chegou hoje» ou «ainda
    não baixei», e o sistema não tem como saber qual: dizer «em atraso» sobre
    um dia em que nada veio é o alarme que soa sempre. A tela mostra o número e
    **quando foi a última baixa**, que é o que responde a diferença.
    """
    # SÓ A PRODUÇÃO CONTA (14/10/2026). Pendência de homologação que sobrou no
    # banco não é trabalho de ninguém — contá-la faria o número nunca zerar.
    fora = []
    bd = banco(con)
    for especie in CN.ESPECIES:
        linha = bd.um(
            """SELECT COUNT(*) AS quantas, MAX(baixada_em) AS ultima
                 FROM cn_pendencias
                WHERE especie = %s AND ambiente = %s
                  AND situacao NOT IN (%s, %s)""",
            (especie, CRED.PRODUCAO, CN.ENVIADA, CN.DISPENSADA))
        ultima = bd.um(
            """SELECT MAX(baixada_em) AS ultima FROM cn_pendencias
                WHERE especie = %s AND ambiente = %s""",
            (especie, CRED.PRODUCAO))
        fora.append({"especie": especie,
                     "nome": CN.NOME_DA_ESPECIE[especie],
                     "esperando": int(linha["quantas"] or 0),
                     "ultima_baixa": (ultima["ultima"] if ultima else None)})
    return fora


# ------------------------------------------------------------ decidir


def _o_cancelamento_ja_esta_lavrado(con: Any,
                                    pendencia_id: int) -> None:
    """Responder «cancelei» à CENPROT só depois de cancelar. Só LÊ.

    **O CAMINHO DO CONTRATO** (ordem do oficial em 13/10/2026: «vamos seguir o
    caminho do contrato»): a anuência chega, a casa cota, o interessado pede o
    cancelamento — e o pedido chega com a anuência aprovada e o valor dos
    emolumentos —, a casa LAVRA o cancelamento na ficha do título e, só então,
    informa a Central. Informar antes faria a Central dar o protesto por
    cancelado enquanto o livro desta casa continua dizendo que ele está de pé.
    """
    linha = banco(con).um(
        """SELECT p.especie, p.titulo_id, t.situacao
             FROM cn_pendencias p LEFT JOIN pt_titulos t ON t.id = p.titulo_id
            WHERE p.id = %s""", (pendencia_id,))
    if linha is None or linha["especie"] != CN.CANCELAMENTO:
        return
    if linha["titulo_id"] is None:
        raise PendenciaError(
            "Este pedido de cancelamento não casou com título desta casa — não "
            "há protesto aqui para dizer que foi cancelado. Confira na Central "
            "de que título ele fala.")
    if linha["situacao"] != "CANCELADO":
        raise PendenciaError(
            f"O protesto deste título ainda está {linha['situacao']} no livro "
            f"desta casa. Lavre o cancelamento na ficha do título (hipótese "
            f"«Anuência do credor»), com os emolumentos pagos, e só depois "
            f"informe a Central.")


def decidir(con: Any, pendencia_id: int, *, decisao: dict,
            quem: str = "", agora: str) -> None:
    """Guarda o que o oficial decidiu. **NÃO MANDA NADA À CENTRAL.**

    Separar isto do envio é a forma de `conferir`/`receber` da remessa: entre
    decidir e mandar cabe uma releitura, e o que sobe muda coisa na Central.
    """
    linha = banco(con).um(
        "SELECT situacao, ambiente FROM cn_pendencias WHERE id = %s",
        (int(pendencia_id),))
    if linha is None:
        raise PendenciaError("Essa pendência não existe mais na lista.")
    # PENDÊNCIA DE HOMOLOGAÇÃO NÃO SE DECIDE MAIS (14/10/2026): decidida, ela
    # ficaria esperando um envio que já não existe para aquele ambiente — e a
    # tela a contaria como coisa a fazer. `ambiente_de_uso` recusa com a frase.
    CRED.ambiente_de_uso(CRED.CENPROT, linha["ambiente"])
    if linha["situacao"] == CN.ENVIADA:
        # **NADA SAI DUAS VEZES** — a regra do retorno à CRA. Redecidir o que
        # já subiu faria a segunda resposta contradizer a primeira lá dentro.
        raise PendenciaError(
            "Essa pendência já foi respondida à CENPROT, e a resposta não se "
            "refaz por aqui. Se a decisão mudou, trate com a Central.")
    if not isinstance(decisao, dict) or not decisao:
        raise PendenciaError("Informe a decisão antes de gravar.")
    _o_cancelamento_ja_esta_lavrado(con, int(pendencia_id))
    banco(con).escrever(
        """UPDATE cn_pendencias
              SET decisao = %s, decidida_em = %s, decidida_por = %s,
                  situacao = %s
            WHERE id = %s""",
        (json.dumps(decisao, ensure_ascii=False), agora, quem or None,
         CN.DECIDIDA, int(pendencia_id)))


def dispensar(con: Any, pendencia_id: int, *, motivo: str,
              quem: str = "", agora: str) -> None:
    """Tira da fila o que não é desta casa ou não tem o que responder.

    **DISPENSAR EXIGE MOTIVO ESCRITO**, como no usucapião e na pendência de
    numeração: dispensar é decisão de quem responde pela serventia; ignorar
    não é. E o motivo fica, porque em seis meses ninguém lembra.
    """
    if not str(motivo or "").strip():
        raise PendenciaError(
            "Escreva por que esta pendência sai da lista — sem o motivo, quem "
            "olhar daqui a seis meses não terá como saber.")
    linha = banco(con).um(
        "SELECT situacao FROM cn_pendencias WHERE id = %s",
        (int(pendencia_id),))
    if linha is None:
        raise PendenciaError("Essa pendência não existe mais na lista.")
    if linha["situacao"] == CN.ENVIADA:
        raise PendenciaError(
            "Essa pendência já foi respondida à CENPROT, e o que subiu não se "
            "apaga daqui.")
    banco(con).escrever(
        """UPDATE cn_pendencias
              SET situacao = %s, dispensa_motivo = %s, decidida_em = %s,
                  decidida_por = %s
            WHERE id = %s""",
        (CN.DISPENSADA, str(motivo).strip(), agora, quem or None,
         int(pendencia_id)))


# ------------------------------------------------------------- enviar


def decididas(con: Any, especie: Any,
              ambiente: Any = CRED.PRODUCAO) -> list[dict]:
    """O que já tem decisão e ainda não subiu. Só LÊ — é o que o envio manda."""
    return banco(con).ler(
        """SELECT * FROM cn_pendencias
            WHERE especie = %s AND ambiente = %s AND situacao = %s
            ORDER BY id""",
        (_especie(especie), str(ambiente).strip().upper(),
         CN.DECIDIDA))


def enviar(db, especie: Any, *, ambiente: Any = CRED.PRODUCAO,
           quem: str = "", pasta=None, so_estas: Any = None) -> dict:
    """Sobe à Central o que o oficial decidiu. **ESCREVE NA CENTRAL.**

    **RECEBE `db`, E A CHAMADA É FORA DA TRANSAÇÃO** — a mesma regra da baixa.
    E o registro do que subiu se grava **depois** da resposta: gravar antes
    faria a lista dizer «respondida» num dia em que a internet caiu.

    **A RESPOSTA DA CENTRAL FICA GRAVADA**, e não só o «deu certo»: quando ela
    reclamar de uma anuência, é esse texto que se lê.
    """
    qual = _especie(especie)
    # SÓ PRODUÇÃO desde 14/10/2026: as decididas de homologação ficam
    # guardadas e não sobem — `decididas` filtra pelo ambiente.
    onde = CRED.ambiente_de_uso(CRED.CENPROT, ambiente)
    if qual not in _MANDA_DA_ESPECIE:
        # A decisao judicial so se BAIXA — ver a nota no fim do modulo.
        raise PendenciaError(
            f"{CN.NOME_DA_ESPECIE[qual]} nao se responde pela API: quem "
            f"registra a ordem do juiz, com o juizo, o processo e a data do "
            f"recebimento, e o oficial, na tela de sustacao do titulo.")
    with db.transaction() as con:
        fila = decididas(con, qual, onde)
    if so_estas is not None:
        # SÓ AS DECIDIDAS PEDIDAS (PR012, fase 4, 16/12/2026): a rotina que
        # devolve o protocolo manda só a que ela mesma decidiu. Sem o filtro, o
        # envio dela levaria junto a decisão que uma pessoa gravou e ainda ia
        # reler antes de mandar — e decidir e enviar são dois passos.
        quais = {int(x) for x in so_estas}
        fila = [linha for linha in fila if int(linha["id"]) in quais]
    if not fila:
        raise PendenciaError(
            f"Não há {CN.NOME_DA_ESPECIE[qual].lower()} decidida esperando "
            f"envio. Decida na lista antes de mandar.")

    corpos = []
    for linha in fila:
        try:
            corpos.append(json.loads(linha["decisao"] or "null"))
        except ValueError as erro:
            raise PendenciaError(
                f"A decisão da pendência {linha['id']} não abre — grave-a de "
                f"novo antes de enviar.") from erro

    if qual in _UM_POR_VEZ:
        # O CONTRATO É UNITÁRIO: cada chamada se grava logo depois da resposta
        # dela. Gravar só no fim deixava o primeiro já cancelado lá e DECIDIDO
        # aqui quando o segundo dava erro — e o clique seguinte o mandava de novo.
        enviadas, recusadas, respostas = 0, [], []
        for linha, corpo in zip(fila, corpos):
            try:
                resposta = _MANDA_DA_ESPECIE[qual]([corpo], onde, pasta=pasta)
            except Exception as erro:
                if enviadas or recusadas:
                    raise PendenciaError(
                        f"A CENPROT recebeu {enviadas + len(recusadas)} antes "
                        f"de falhar na pendência {linha['id']}: {erro} O que "
                        f"já subiu ficou gravado; as outras continuam "
                        f"decididas.") from erro
                raise
            respostas.append(resposta)
            if _gravar_resultado(db, qual, [linha], [corpo], resposta,
                                 quem=quem)["enviadas"]:
                enviadas += 1
            else:
                recusadas.append(int(linha["id"]))
        return {"especie": qual, "ambiente": onde, "enviadas": enviadas,
                "recusadas": recusadas, "resposta": respostas}

    resposta = _MANDA_DA_ESPECIE[qual](corpos, onde, pasta=pasta)
    feito = _gravar_resultado(db, qual, fila, corpos, resposta, quem=quem)
    return {"especie": qual, "ambiente": onde, "enviadas": feito["enviadas"],
            "recusadas": feito["recusadas"], "resposta": resposta}


# ------------------------------------------- a resposta, item por item
#
# 26/11/2026, PENDÊNCIA 9: a CENPROT respondeu 200 com
# `[{"cd_anuencia": ..., "status": "falha", "mensagem": "Anuência já foi
# cotada"}]`, e a pendência ficou ENVIADA. O 200 é do lote; quem diz se cada
# item entrou é o item. Daí a regra: **só vira ENVIADA o item que a resposta
# não recusa**. O recusado volta a DECIDIDA, com a resposta gravada, e quem
# responde pela serventia decide de novo ou dispensa com o motivo.
#
# Resposta sem item nenhum e sem sinal de falha (o «Processamento realizado
# com sucesso») continua valendo para o lote inteiro, como antes. Falha que não
# se consegue ligar a um item segura o lote inteiro: reenviar o que entrou a
# Central recusa («já foi cotada»); dar por enviado o que não entrou ninguém vê.

_CHAVE_DO_ITEM: dict[str, tuple[str, ...]] = {
    CN.ANUENCIA: ("cd_anuencia",),
    CN.CERTIDAO: ("cd_pedido",),
    CN.CANCELAMENTO: ("cd_pedido",),
    CN.PEDIDO_PROTESTO: ("cd_pedido_protesto",),
    CN.RENEGOCIACAO: ("cd_renegociacao_divida",),
}
_UM_POR_VEZ: frozenset[str] = frozenset({CN.CANCELAMENTO})
_PALAVRAS_DE_FALHA = ("falha", "erro", "error", "fail", "recus", "rejeit",
                      "invalid", "negad")


def _falhou(item: Any) -> bool | None:
    """O item diz que falhou (True), que entrou (False) ou não diz (None)?"""
    if not isinstance(item, dict):
        return None
    for campo in ("successo", "sucesso", "success", "ok"):
        if isinstance(item.get(campo), bool):
            return not item[campo]
    codigo = item.get("status_http", item.get("status_code"))
    try:
        if codigo not in (None, "") and int(codigo) >= 400:
            return True
    except (TypeError, ValueError):
        pass
    status = str(item.get("status") or "").strip().lower()
    if status:
        return any(p in status for p in _PALAVRAS_DE_FALHA)
    return None


def _itens_da_resposta(resposta: Any) -> list[dict]:
    """Os itens que a Central devolveu, onde quer que venham."""
    if isinstance(resposta, list):
        return [i for i in resposta if isinstance(i, dict)]
    if not isinstance(resposta, dict):
        return []
    dados = resposta.get("data") if isinstance(resposta.get("data"), dict) else resposta
    itens = []
    for campo in ("processados", "erros", "itens", "resultados", "results"):
        if isinstance(dados.get(campo), list):
            itens += [i for i in dados[campo] if isinstance(i, dict)]
    return itens


def _chave(item: dict, campos: tuple[str, ...]) -> str:
    for campo in campos:
        if str(item.get(campo) or "").strip():
            return str(item[campo]).strip()
    return ""


def _frase(item: dict, padrao: str) -> str:
    for campo in ("mensagem", "menssagem", "message", "status"):
        if str(item.get(campo) or "").strip():
            return str(item[campo]).strip()
    return padrao


def resultado_por_item(especie: str, corpos: list, resposta: Any) -> list[str]:
    """Para cada corpo enviado, o que a Central disse dele: «ENVIADA» ou a
    frase da recusa. Só calcula."""
    itens = _itens_da_resposta(resposta)
    if isinstance(resposta, dict) and _falhou(resposta) and not itens:
        return [_frase(resposta, "a Central recusou o lote")] * len(corpos)
    campos = _CHAVE_DO_ITEM.get(especie, ())
    chaves = [_chave(c if isinstance(c, dict) else {}, campos) for c in corpos]
    recusas: dict[str, str] = {}
    sem_dono = False
    for item in itens:
        if not _falhou(item):
            continue
        k = _chave(item, campos)
        if k and k in chaves:
            recusas.setdefault(k, _frase(item, "a Central recusou"))
        elif len(corpos) == 1:
            recusas.setdefault(chaves[0], _frase(item, "a Central recusou"))
        else:
            sem_dono = True
    if sem_dono:
        return ["a Central recusou um item que não se liga a nenhuma pendência "
                "do lote; nenhuma foi dada por enviada"] * len(corpos)
    return [recusas.get(k, CN.ENVIADA) for k in chaves]


def _gravar_resultado(db, especie: str, fila: list, corpos: list, resposta: Any,
                      *, quem: str) -> dict:
    agora = db.now()
    texto = json.dumps(resposta, ensure_ascii=False)[:4000]
    veredito = resultado_por_item(especie, corpos, resposta)
    enviadas, recusadas = 0, []
    with db.transaction() as con:
        for linha, o_que in zip(fila, veredito):
            if o_que == CN.ENVIADA:
                banco(con).escrever(
                    """UPDATE cn_pendencias
                          SET situacao = %s, enviada_em = %s, enviada_por = %s,
                              resposta = %s
                        WHERE id = %s AND situacao = %s""",
                    (CN.ENVIADA, agora, quem or None, texto, linha["id"],
                     CN.DECIDIDA))
                enviadas += 1
            else:
                # Continua DECIDIDA: a resposta fica gravada para quem decide
                # de novo ou dispensa, com o motivo, o que a Central recusou.
                banco(con).escrever(
                    "UPDATE cn_pendencias SET resposta = %s "
                    "WHERE id = %s AND situacao = %s",
                    (texto, linha["id"], CN.DECIDIDA))
                recusadas.append(int(linha["id"]))
    return {"enviadas": enviadas, "recusadas": recusadas}


def _mandar_anuencias(corpos: list, ambiente, *, pasta=None):
    return API.processar_anuencia(corpos, ambiente, pasta=pasta)


def _mandar_certidoes(corpos: list, ambiente, *, pasta=None):
    return API.processar_certidao(corpos, ambiente, pasta=pasta)


def _mandar_cancelamentos(corpos: list, ambiente, *, pasta=None):
    """**UM POR VEZ, porque o contrato é unitário.** O `cancelar-protesto`
    recebe um objeto, e não um array — escrever aqui um lote faria a Central
    recusar o corpo inteiro, ou pior, cancelar só o primeiro."""
    fora = []
    for corpo in corpos:
        fora.append(API.cancelar_protesto(
            corpo.get("cd_pedido"), ambiente,
            certidao_b64=str(corpo.get("certidao_cancelamento_b64") or ""),
            pasta=pasta))
    return fora


def _mandar_renegociacoes(corpos: list, ambiente, *, pasta=None):
    """**EM LOTE, porque o contrato é de lote** — até 1.000 por vez, e o
    `processar_renegociacoes` recusa acima disso antes de bater na rede."""
    return API.processar_renegociacoes(corpos, ambiente, pasta=pasta)


def _mandar_protocolos(corpos: list, ambiente, *, pasta=None):
    return API.protocolar_pedidos(corpos, ambiente, pasta=pasta)


# **A DECISÃO JUDICIAL NÃO SOBE POR AQUI, E É DELIBERADO.** O
# `/decisao-judicial/processar/{nm_chave}` responde a uma ordem do juiz, e
# **o sistema não julga ordem judicial**: quem registra a sustação, com o
# juízo, o processo e a data do recebimento, é o oficial, na tela que a
# 01/09/2026 construiu. Aqui ela só é BAIXADA, para o balcão saber que ela
# existe — que é justamente o que faltava para o «A protestar» não oferecer,
# no meio dos outros, um título que o juiz mandou parar.
_MANDA_DA_ESPECIE: dict[str, Any] = {
    CN.ANUENCIA: _mandar_anuencias,
    CN.CERTIDAO: _mandar_certidoes,
    CN.CANCELAMENTO: _mandar_cancelamentos,
    CN.PEDIDO_PROTESTO: _mandar_protocolos,
    CN.RENEGOCIACAO: _mandar_renegociacoes,
}

ESPECIES_QUE_SO_SE_BAIXAM: frozenset[str] = frozenset({CN.DECISAO_JUDICIAL})


# ------------------------------------------- o pedido de protesto vira título
#
# PEDIDO DO OFICIAL, 27/10/2026: «chegou um título pela CENPROT. nossa
# integração funciona para receber direto pelo sistema?» — e não funcionava. A
# baixa trazia o pedido para a fila e procurava o título desta casa; **não
# achando, parava ali**. Até 21/10 os títulos da CENPROT entravam pela cópia do
# E-Ofício (93 na produção), e o E-Ofício foi desligado em 26/10.
#
# O PRECEDENTE É DESTA CASA: o 350574/1, cadastrado em 21/10/2026 por ordem do
# oficial a partir do próprio pedido da CENPROT, pela mesma
# `protesto.cadastrar_titulo` da remessa da CRA, com a chave de origem
# `CENPROT-PEDIDO:<número do pedido>`. Isto é aquele script virando botão.
#
# O TÍTULO NASCE `RECEBIDO`, E NÃO APONTADO — quem aponta é a ficha do título,
# com livro, número e auditoria. Este módulo não lavra ato (é a régua de
# `test_o_modulo_nao_tem_funcao_que_lavre_ato`).
PREFIXO_DA_ORIGEM_DO_PEDIDO = "CENPROT-PEDIDO:"
# MEDIDOS nos 93 títulos de origem CENPROT da produção, em 27/10/2026: o
# apresentante é «TAB» em 93 de 93, e o motivo do protesto, «1» (falta de
# pagamento) em 93 de 93. O pedido não traz nenhum dos dois.
APRESENTANTE_DOS_PEDIDOS = "TAB"
MOTIVO_DOS_PEDIDOS = "1"
ENTIDADE_DO_TITULO = "PT_TITULO"          # a mesma de `protesto_imagens`
ARQUIVOS_DO_PEDIDO = (("pedido_pdf_b64", "pedido"), ("anexo_b64", "anexo"))


def _txt(v: Any) -> str:
    return str(v or "").strip()


def _digitos(v: Any) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def _codigo_da_descricao(tabela: dict, texto: Any) -> str | None:
    """A CENPROT manda a DESCRIÇÃO («Comum», «Sem Endosso»); o contrato da CRA
    quer o CÓDIGO. Sem tradução única, fica vazio — o campo é opcional, e
    código inventado iria ao livro."""
    t = _txt(texto)
    if t in tabela:
        return t
    achados = [k for k, v in tabela.items() if v.lower() == t.lower()]
    return achados[0] if len(achados) == 1 else None


def _blocos(valor: Any) -> list[dict]:
    if isinstance(valor, dict):
        return [valor]
    if isinstance(valor, list):
        return [v for v in valor if isinstance(v, dict)]
    return []


def dados_do_pedido(teor: dict, *, praca: str) -> dict:
    """O pedido da CENPROT no vocabulário de `protesto.cadastrar_titulo`. Só
    calcula.

    O APRESENTANTE É QUEM PEDIU (`dados_solicitante`); o CEDENTE é o
    `dados_cedente`. O sacador não tem coluna em `pt_titulos`: ele continua no
    teor congelado do pedido, e é de lá que o XML da CENPROT o lê.
    """
    teor = teor if isinstance(teor, dict) else {}
    dp = teor.get("dados_pedido") or {}
    tit = dp.get("dados_titulo") or teor.get("dados_titulo") or {}
    ced = teor.get("dados_cedente") or {}
    sol = teor.get("dados_solicitante") or {}
    devedores = []
    for d in (_blocos(teor.get("devedor")) + _blocos(teor.get("devedores"))
              + _blocos(teor.get("codevedor")) + _blocos(teor.get("codevedores"))):
        doc = _digitos(d.get("nm_nr_identificacao"))
        devedor = {"nome": _txt(d.get("nm_devedor") or d.get("nm_codevedor")),
                   "enderecos": [{"endereco": _txt(d.get("nm_endereco")),
                                  "bairro": _txt(d.get("nm_bairro")),
                                  "cep": _digitos(d.get("nm_nr_cep")),
                                  "cidade": _txt(d.get("nm_cidade")),
                                  "uf": _txt(d.get("sg_uf")).upper()}]}
        if len(doc) == 14:
            devedor["CNPJ"] = doc
        elif doc:
            devedor["CPF"] = doc
        devedores.append(devedor)
    import protesto_cra as CRA
    falimentar = _txt(dp.get("fins_falimentares")).lower().startswith("s")
    return {
        "apresentante_codigo": APRESENTANTE_DOS_PEDIDOS,
        "apresentante_nome": _txt(sol.get("nm_nome")) or None,
        "apresentante_documento": _digitos(sol.get("nm_nr_documento")) or None,
        "apresentante_endereco": _txt(sol.get("ds_endereco_solicitante")) or None,
        "especie": _txt(tit.get("sg_especie")),
        "numero_titulo": _txt(tit.get("nm_nr_titulo")),
        "nosso_numero": _txt(tit.get("nm_nosso_numero")) or None,
        "data_emissao": _txt(tit.get("dt_emissao"))[:10],
        "data_vencimento": _txt(tit.get("dt_vencimento"))[:10] or None,
        "tipo_moeda": "1",
        "valor": tit.get("vl_titulo"),
        "saldo": tit.get("vl_saldo") if tit.get("vl_saldo") not in (None, "")
        else tit.get("vl_titulo"),
        "praca_protesto": _txt(praca).upper(),
        "tipo_protesto": ("F" if falimentar else _codigo_da_descricao(
            CRA.TIPOS_DE_PROTESTO, dp.get("tipo_protesto"))),
        "tipo_endosso": _codigo_da_descricao(CRA.TIPOS_DE_ENDOSSO,
                                             dp.get("tipo_endosso")),
        "aceite": "A" if _txt(dp.get("aceite")).lower().startswith("s") else "N",
        "motivo_protesto": MOTIVO_DOS_PEDIDOS,
        "cedente": {"nome": _txt(ced.get("nm_cedente")) or None,
                    "documento": _digitos(ced.get("nm_nr_documento")) or None,
                    "endereco": _txt(ced.get("nm_endereco")) or None,
                    "cep": _digitos(ced.get("nm_nr_cep")) or None,
                    "cidade": _txt(ced.get("nm_cidade")) or None,
                    "uf": _txt(ced.get("sg_uf")).upper() or None},
        "devedores": devedores,
    }


def registro_do_pedido(teor: dict) -> dict:
    """O cedente e o sacador do pedido, com os nomes de campo do registro de
    600 posições — que é o que o XML da CENPROT lê. Só calcula.

    Na remessa da CRA o nome do favorecido é `cedente_nome`, o do sacador é
    `cedente_nome_2`, e documento e endereço que vêm ao lado são os do
    SACADOR (`protesto_cenprot_xml._cedente_e_sacador`). Sem sacador no
    pedido, vai o cedente nos dois lugares.
    """
    teor = teor if isinstance(teor, dict) else {}
    dp = teor.get("dados_pedido") or {}
    ced = teor.get("dados_cedente") or {}
    sac = teor.get("dados_sacador") or {}
    quem = sac if _txt(sac.get("nm_sacador")) else ced
    return {"cedente_nome": _txt(ced.get("nm_cedente")),
            "cedente_nome_2": _txt(sac.get("nm_sacador")) or _txt(ced.get("nm_cedente")),
            "cedente_documento": _digitos(quem.get("nm_nr_documento")),
            "cedente_endereco": _txt(quem.get("nm_endereco")),
            "cedente_cep": _digitos(quem.get("nm_nr_cep")),
            "cedente_cidade": _txt(quem.get("nm_cidade")),
            "cedente_uf": _txt(quem.get("sg_uf")).upper(),
            "aceite": "A" if _txt(dp.get("aceite")).lower().startswith("s") else "N"}


def teor_do_pedido(con: Any, numero_do_pedido: Any) -> dict | None:
    """O teor congelado do pedido de protesto, pelo número dele. Só LÊ."""
    linha = banco(con).um(
        """SELECT teor FROM cn_pendencias
            WHERE especie = %s AND ambiente = %s AND codigo = %s
            ORDER BY id DESC LIMIT 1""",
        (CN.PEDIDO_PROTESTO, CRED.PRODUCAO, _txt(numero_do_pedido)))
    if not linha:
        return None
    try:
        teor = json.loads(linha["teor"] or "{}")
    except ValueError:
        return None
    return teor if isinstance(teor, dict) else None


#: O protocolo desta casa: AAMMDD + o sequencial do dia (10 dígitos), medido
#: em 928 dos 931 títulos de 2024 em diante (`protesto_retorno`).
_PROTOCOLO_DA_CASA = re.compile(r"^\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\d{4}$")


def _titulos_parecidos(bd: Any, dados: dict) -> list[dict]:
    """Títulos que JÁ ESTÃO na casa com o mesmo número e o mesmo devedor. SÓ LÊ.

    27/10/2026, revisão da 3.7.5: a única trava contra duplicata era a
    pendência já amarrada. Os títulos da CENPROT que entraram pelo E-Ofício
    têm outra chave de origem, e o `ON CONFLICT` não os pega — o botão criava
    um segundo título para a mesma dívida.
    """
    numero = _txt(dados.get("numero_titulo"))
    docs = sorted({_digitos(d.get("CPF") or d.get("CNPJ"))
                   for d in dados.get("devedores") or []} - {""})
    if not numero or not docs:
        return []
    marcas = ",".join(["%s"] * len(docs))
    return [dict(r) for r in bd.ler(
        f"""SELECT DISTINCT t.id, t.protocolo, t.situacao FROM pt_titulos t
              JOIN pt_devedores d ON d.titulo_id = t.id
             WHERE UPPER(TRIM(t.numero_titulo)) = UPPER(%s)
               AND d.documento_numero IN ({marcas})
             ORDER BY t.id""", (numero, *docs))]


def cadastrar_titulo_do_pedido(con: Any, pendencia_id: int, *, agora: str,
                               usuario: str | None = None,
                               pasta_de_arquivos: Any = None,
                               usuario_id: int | None = None,
                               mesmo_assim: bool = False) -> dict:
    """Dá entrada no título que veio no pedido de protesto da CENPROT.
    ESCREVE, e grava arquivo em disco.

    Cadastra pela `protesto.cadastrar_titulo` (a mesma da remessa da CRA, com
    a conferência do contrato), amarra a pendência ao título e anexa ao título
    os PDFs que vieram no pedido. **Repetir devolve o mesmo título**: a chave
    de origem é o número do pedido.
    """
    import protesto as PT
    bd = banco(con)
    p = uma(bd, pendencia_id)
    if p is None:
        raise PendenciaError(f"Pendência {pendencia_id} não encontrada.")
    if p["especie"] != CN.PEDIDO_PROTESTO:
        raise PendenciaError(
            "Só o pedido de protesto vira título — esta pendência é "
            f"{CN.NOME_DA_ESPECIE.get(p['especie'], p['especie'])}.")
    if p["ambiente"] != CRED.PRODUCAO:
        raise PendenciaError(
            "Pedido de homologação não vira título: é teste da Central, e o "
            "título entraria no livro de verdade.")
    if p.get("titulo_id"):
        raise PendenciaError(
            f"Este pedido já está amarrado ao título {p['titulo_id']} — abra a "
            f"ficha dele.")
    teor = p.get("teor_aberto")
    if not isinstance(teor, dict):
        raise PendenciaError("O teor deste pedido não se lê — confira na "
                             "Gestão de Pedidos da CENPROT.")
    cidade = bd.um("SELECT value FROM settings WHERE key = 'ri_cidade'")
    praca = _txt(cidade["value"] if cidade else "")
    if not praca:
        raise PendenciaError(
            "A cidade da serventia não está configurada (Administrativo → "
            "Configurações) — ela é a praça de protesto do título.")
    dados = dados_do_pedido(teor, praca=praca)
    parecidos = _titulos_parecidos(bd, dados)
    if parecidos and not mesmo_assim:
        lista = ", ".join(f"{t['id']} (protocolo {t['protocolo'] or '—'}, "
                          f"{t['situacao']})" for t in parecidos)
        raise PendenciaError(
            f"Já há título com o mesmo número e o mesmo devedor nesta casa: "
            f"{lista}. Confira a ficha dele antes — entrar de novo criaria um "
            f"segundo título para a mesma dívida. Se for mesmo outro título, marque "
            f"«já conferi» e dê entrada de novo.")
    try:
        titulo_id = PT.cadastrar_titulo(
            bd, dados, origem="CENPROT",
            origem_chave=PREFIXO_DA_ORIGEM_DO_PEDIDO + _txt(p["codigo"]),
            usuario=usuario, agora=agora)
    except PT.ProtestoError as erro:
        raise PendenciaError(f"O pedido {p['codigo']} não entrou: {erro}") from erro
    # O PROTOCOLO SÓ ENTRA SE A CENTRAL JÁ O TEM — o pedido que já foi
    # protocolado por esta casa antes. Pedido novo vem sem, e o protocolo
    # nasce no apontamento.
    #
    # E SÓ NA FORMA DA CASA — 27/10/2026. O exemplo do contrato traz
    # `'0000000001'`: fora de AAMMDD+sequencial, o aviso de intimação recusa
    # sair («não diz a data da protocolização») e o tríduo perde a data. O que
    # não tem a forma fica de fora, e o protocolo nasce no apontamento.
    protocolo = _txt((teor.get("dados_pedido") or {}).get("nm_nr_protocolo"))
    if protocolo and _PROTOCOLO_DA_CASA.match(protocolo):
        bd.escrever("UPDATE pt_titulos SET protocolo = %s WHERE id = %s "
                    "AND (protocolo IS NULL OR protocolo = '')",
                    (protocolo, titulo_id))
    bd.escrever("UPDATE cn_pendencias SET titulo_id = %s WHERE id = %s",
                (titulo_id, int(pendencia_id)))
    anexos = []
    if pasta_de_arquivos:
        anexos = _anexar_os_arquivos_do_pedido(
            bd, titulo_id, teor, codigo=_txt(p["codigo"]),
            pasta_de_arquivos=pasta_de_arquivos, agora=agora,
            usuario_id=usuario_id)
    return {"titulo_id": titulo_id, "pendencia_id": int(pendencia_id),
            "anexos": anexos}


def _anexar_os_arquivos_do_pedido(bd: Any, titulo_id: int, teor: dict, *,
                                  codigo: str, pasta_de_arquivos: Any,
                                  agora: str, usuario_id: int | None) -> list[int]:
    """Os PDFs do pedido (o pedido e o anexo, que é a imagem do título) vão
    para `attachments`, com o mesmo dono da imagem que vem pela CRA. O mesmo
    arquivo não entra duas vezes."""
    import base64
    import binascii
    import hashlib
    from pathlib import Path
    arquivos = teor.get("arquivos") or {}
    feitos: list[int] = []
    for campo, nome in ARQUIVOS_DO_PEDIDO:
        b64 = _txt(arquivos.get(campo))
        if not b64:
            continue
        try:
            conteudo = base64.b64decode(b64, validate=False)
        except (binascii.Error, ValueError):
            continue
        if not conteudo.startswith(b"%PDF"):
            # Arquivo que diz ser PDF e não é não se anexa: abriria em branco
            # na tela, com cara de documento.
            continue
        sha = hashlib.sha256(conteudo).hexdigest()
        if bd.um("""SELECT id FROM attachments WHERE entity_type = %s
                     AND entity_id = %s AND sha256 = %s LIMIT 1""",
                 (ENTIDADE_DO_TITULO, int(titulo_id), sha)):
            continue
        destino = Path(pasta_de_arquivos) / "Protesto" / "Titulos" / str(int(titulo_id))
        destino.mkdir(parents=True, exist_ok=True)
        arquivo = destino / f"cenprot-pedido-{codigo}-{nome}.pdf"
        arquivo.write_bytes(conteudo)
        feitos.append(int(bd.escrever(
            """INSERT INTO attachments(entity_type, entity_id, original_name,
                   stored_name, stored_path, sha256, size_bytes, description,
                   uploaded_by, uploaded_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (ENTIDADE_DO_TITULO, int(titulo_id), arquivo.name, arquivo.name,
             str(arquivo), sha, len(conteudo),
             f"{'Pedido' if nome == 'pedido' else 'Anexo do pedido'} de "
             f"protesto da CENPROT nº {codigo}", usuario_id, agora))[0]["id"]))
    return feitos
