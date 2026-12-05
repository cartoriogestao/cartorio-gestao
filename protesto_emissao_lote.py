"""Os avisos de intimação emitidos e impressos JUNTOS — 01/12/2026.

O QUE A MEDIÇÃO MOSTROU: 28 avisos emitidos um a um em 44 minutos, cada um com
a sua emissão e a sua impressão. É o mesmo clique 28 vezes, e foi nele que um
título ficou com dois avisos em aberto e dois avisos ficaram sem registro de
impressão.

NÃO É O `/protesto/avisos/lote`. Aquele (`protesto_intimacoes_lote`) separa pelo
QR o PDF dos avisos que VOLTARAM; este emite os que vão SAIR.

O LOTE FAZ MENOS QUE A FICHA, de propósito. Ele só serve ao caso comum — título
apontado, sem aviso nenhum, com o endereço inteiro. Tudo o que pede decisão
(segunda tentativa, outro endereço, endereço incompleto, apontado antigo, título
sustado, pedido da CRA em aberto, desistência registrada na ficha, pago por
liquidação na CENPROT) ele recusa e manda para a ficha, onde se vê o caso.

O IMPEDIDO APARECE, SEM CAIXA E COM O MOTIVO (#604): não some da tela. Vale
também para a desistência pendente, que as outras filas do «a intimar»
escondem (T040).

CADA TÍTULO NA SUA TRANSAÇÃO, e quem abre a transação é a rota: o que falha não
derruba os outros.

A COBRANÇA NÃO NASCE AQUI. Com a chave da cobrança ligada, o valor depende dos
emolumentos que alguém digita título a título; o lote não presume nem zera.
"""
from __future__ import annotations

import re
import sqlite3
from typing import Any

import protesto as PT
import protesto_aviso as AV
from bd_nativo import banco

# O TETO DO LOTE. Um dia cheio tem perto de trinta avisos; o PDF de cinquenta
# folhas ainda sai numa requisição. Passou, a rota recusa e nada é emitido —
# cortar calado deixaria título marcado sem aviso.
LIMITE = 50

# O endereço sem número, dito: «S/N», «S/Nº», «SN», «SEM NÚMERO». Lê o texto já
# limpo por `_so_o_texto`, em que a barra vira espaço e o «º» vira «O».
_SEM_NUMERO = re.compile(r"\bS ?NO?\b|\bSEM NUMERO\b")


def faltas_do_endereco(devedor: Any) -> list[str]:
    """O que falta para o endereço estar completo. Lista vazia é completo.
    Só calcula.

    O BAIRRO NÃO ENTRA: medido, metade dos devedores que vieram pela Central
    está sem ele, e o aviso chega. O NÚMERO ENTRA, e «S/N» vale como número:
    o que não vale é o logradouro que não diz nem que não tem.
    """
    d = dict(devedor or {})
    faltas = []
    rua = AV._so_o_texto(d.get("endereco"))
    if not rua:
        faltas.append("logradouro")
    elif not (any(c.isdigit() for c in rua) or _SEM_NUMERO.search(rua)):
        faltas.append("número (ou «S/N»)")
    if not AV._so_o_texto(d.get("cidade")):
        faltas.append("cidade")
    if len(AV._so_o_texto(d.get("uf"))) != 2:
        faltas.append("UF")
    cep = "".join(c for c in str(d.get("cep") or "") if c.isdigit())
    if len(cep) != 8 or not cep.strip("0"):
        faltas.append("CEP")
    return faltas


def impedimentos(con: sqlite3.Connection, titulo_id: int,
                 pagos: dict[int, str] | None = None,
                 desistencias: dict[int, dict] | None = None) -> list[str]:
    """O que a ficha mostra em vermelho e o lote não pode emitir por cima. Só LÊ.

    Na ficha se emite diante do aviso; no lote o aviso sumiria, e o papel
    intimaria a pagar sob pena de protesto o título que o juízo sustou ou de
    que o credor desistiu. A situação do título não basta: nos dois casos ele
    continua APONTADO.

    QUALQUER PEDIDO EM ABERTO conta, e não só a desistência: cancelamento ou
    autorização de título apontado é pedido a entender antes de intimar. É a
    mesma lista da ficha (`protesto_cra_pedidos.do_titulo`), que já fecha o
    pedido que o ato cumpriu.

    `pagos` é `cenprot_conferencia.pagos_por_liquidacao`, calculado uma vez por
    quem chama: monta o contexto inteiro da conferência.

    A DESISTÊNCIA PENDENTE vem da régua única (`PT.desistencias_pendentes`):
    o DP da CRA tem a frase do pedido da CRA; o pedido registrado na ficha, a
    sua, que diz por onde chegou. A AD não é desistência e não entra.
    `desistencias` é a régua já lida para a lista inteira, numa consulta; sem
    ela, lê-se a deste título.
    """
    import protesto_cra_pedidos as PCP
    bd = banco(con)
    saida = []
    ordem = PT.sustacao_em_vigor(bd, titulo_id)
    if ordem:
        saida.append("protesto sustado por ordem judicial"
                     + (f" ({ordem['juizo']})" if ordem.get("juizo") else ""))
    if desistencias is None:
        desistencias = PT.desistencias_pendentes(bd, [titulo_id])
    pendentes = (desistencias.get(int(titulo_id)) or {}).get("todas", [])
    tipos = {p["tipo"] for p in pendentes if p["tipo"] != "FICHA"}
    if bd.tem_tabela("pt_cra_pedidos"):
        tipos |= {p["tipo"] for p in PCP.do_titulo(bd, titulo_id)["abertos"]}
    # «SÓ O DP TRAVA» (T040): a AD a ficha mostra como nota, não em vermelho.
    tipos = sorted(tipos - {"AD"})
    if tipos:
        nomes = {"DP": "desistência", "CP": "cancelamento",
                 "AC": "autorização de cancelamento"}
        saida.append("pedido da CRA em aberto: "
                     + ", ".join(nomes.get(t, t) for t in tipos))
    for p in pendentes:
        if p["tipo"] == "FICHA":
            como = PT.CANAIS_DA_DESISTENCIA.get(str(p["origem"] or ""),
                                                "por outro meio")
            saida.append(f"pedido de desistência registrado na ficha: "
                         f"recebido {como} em {PT._dia_br(p['recebido_em'])}")
    if pagos and int(titulo_id) in pagos:
        saida.append("a CENPROT dá o título por pago por liquidação")
    return saida


def a_emitir(con: sqlite3.Connection, hoje: str,
             pagos: dict[int, str] | None = None) -> list[dict]:
    """Os títulos apontados sem aviso, com o devedor e o endereço. Só LÊ.

    É a mesma lista da tela dos avisos (`apontados_sem_aviso`), com o endereço
    que iria no papel — o mesmo `_devedor` da emissão, para a tela não mostrar
    um e o aviso levar outro.

    COM A DESISTÊNCIA PENDENTE, que a tela dos avisos esconde: aqui o título
    aparece impedido, como o sustado (#604). A régua se lê uma vez só.
    """
    bd = banco(con)
    saida = []
    lista = AV.apontados_sem_aviso(bd, hoje, com_desistencia_pendente=True)
    desistencias = PT.desistencias_pendentes(bd, [t["titulo_id"] for t in lista])
    for t in lista:
        dev = AV._devedor(bd, t["titulo_id"])
        saida.append({**t, "devedor": dev, "faltas": (
            faltas_do_endereco(dev) if dev else ["devedor"]),
            "impedimentos": impedimentos(bd, t["titulo_id"], pagos,
                                         desistencias)})
    return saida


def emitir_um(con: sqlite3.Connection, titulo_id: int, *, hoje: str, agora: str,
              sv: dict, usuario: str | None = None,
              pagos: dict[int, str] | None = None) -> dict:
    """Emite o aviso de um título do lote. ESCREVE. Confere tudo DE NOVO: a tela
    é de minutos atrás, e o título preso (FOR UPDATE) é o de agora."""
    bd = banco(con)
    tit = PT.titulo_para_gravar(bd, titulo_id)
    if not tit:
        raise AV.AvisoError("O título não foi encontrado.")
    if tit["situacao"] != "APONTADO":
        raise AV.AvisoError(
            f"O título está {tit['situacao']}; o lote só emite de título "
            f"apontado.")
    presos = impedimentos(bd, titulo_id, pagos)
    if presos:
        raise AV.AvisoError(
            f"{'; '.join(presos)}. O lote não emite: veja o caso na ficha.")
    vivos = [a for a in AV.do_titulo(bd, titulo_id)
             if a["situacao"] != "CANCELADO"]
    if vivos:
        quais = ", ".join(f"{a['numero']}/{a['ano']}" for a in vivos)
        raise AV.AvisoError(
            f"O título já tem aviso ({quais}); o lote não emite o segundo. Se "
            f"for nova tentativa ou outro endereço, emita na ficha.")
    if any(t["titulo_id"] == int(titulo_id)
           for t in AV.apontados_antigos(bd, hoje)):
        raise AV.AvisoError(
            f"O título foi apontado há mais de {AV.ANTIGO_DIAS} dias: decida "
            f"primeiro o que houve com ele.")
    dev = AV._devedor(bd, titulo_id)
    if dev is None:
        raise AV.AvisoError("O título está sem devedor cadastrado.")
    faltas = faltas_do_endereco(dev)
    if faltas:
        raise AV.AvisoError(
            f"Endereço incompleto: falta {', '.join(faltas)}. Emita na ficha, "
            f"com o endereço certo.")
    r = AV.emitir(bd, titulo_id, hoje=hoje, agora=agora, usuario=usuario)
    # O AVISO QUE NÃO SE IMPRIME NÃO SE EMITE EM LOTE: sem o horário da casa ou
    # sem a data do protocolo o papel é recusado, e o aviso ficaria em aberto
    # sem ter saído. A recusa aqui desfaz a emissão deste título.
    AV.montar_teor_do_aviso(bd, AV.ler(bd, r["aviso_id"]), sv=sv)
    return r


def cobranca_vai_com_o_aviso(con: Any) -> bool:
    """As duas chaves da cobrança do aviso estão ligadas? Só LÊ.

    Com elas ligadas, o lote não emite sem que alguém diga que os avisos saem
    sem a cobrança (a tela pede a marca; a automação não emite).
    """
    import protesto_boleto as PBOL
    import protesto_integracoes as PINTEG
    return (PBOL.ligada_no_aviso(con)
            and PINTEG.configuracao(con, PINTEG.BOLETO)["modo"]
            != PINTEG.DESLIGADO)


def a_imprimir(con: sqlite3.Connection, hoje: str,
               pedidos: list[int] | None = None) -> list[dict]:
    """Os avisos em aberto, mais os `pedidos`. Só LÊ.

    A IMPRESSÃO REGISTRADA é a da auditoria (`PROTESTO_AVISO_ODT`), a mesma da
    ficha. `a_imprimir_agora` separa os sem registro e os `pedidos` (o lote que
    acabou de sair, mesmo já impresso: papel que enganchou se imprime de novo)
    dos já impressos, que a tela mostra recolhidos. O aviso não SOME da tela
    porque alguém abriu o .odt na ficha: ele muda de quadro, e o formulário é o
    mesmo.
    """
    bd = banco(con)
    pedidos = list(dict.fromkeys(int(x) for x in pedidos or []))
    abertos = [a for a in AV.esperando_entrega(bd, 2000, hoje=hoje)
               if not a.get("origem")]
    vistos = {int(a["id"]) for a in abertos}
    for aviso_id in pedidos:
        if aviso_id in vistos:
            continue
        a = bd.um("""SELECT a.*, t.numero_titulo, t.protocolo, t.saldo_centavos
                       FROM pt_avisos a JOIN pt_titulos t ON t.id = a.titulo_id
                      WHERE a.id=%s AND a.situacao <> 'CANCELADO'""", (aviso_id,))
        if a:
            abertos.append(dict(a))
    if not abertos:
        return []
    # O corte por `ts` usa o índice da auditoria: nenhum aviso se imprime antes
    # de existir.
    desde = min(str(a["emitido_em"])[:10] for a in abertos)
    impressos = {int(x["entity_id"]): x["quando"] for x in bd.ler(
        """SELECT entity_id, MAX(ts) AS quando FROM audit_logs
            WHERE action='PROTESTO_AVISO_ODT' AND entity_type='pt_avisos'
              AND ts >= %s AND entity_id = ANY(%s)
            GROUP BY entity_id""",
        (desde, [int(a["id"]) for a in abertos]))}
    desistencias = PT.desistencias_pendentes(bd, [a["titulo_id"] for a in abertos])
    saida = []
    for a in sorted(abertos, key=lambda x: (x["ano"], x["numero"])):
        a["impresso_em"] = impressos.get(int(a["id"]))
        a["pedido"] = int(a["id"]) in pedidos
        a["a_imprimir_agora"] = a["pedido"] or not a["impresso_em"]
        # O AVISO EM ABERTO DE TÍTULO QUE ANDOU não é papel a entregar: a
        # lista diz, e quem imprime decide.
        a["titulo_situacao"] = bd.valor(
            "SELECT situacao FROM pt_titulos WHERE id=%s", (a["titulo_id"],))
        a["impedimentos"] = impedimentos(bd, a["titulo_id"],
                                         desistencias=desistencias)
        saida.append(a)
    return saida


def para_o_arquivo(con: sqlite3.Connection, ids: list[int]) -> tuple[list, list]:
    """Os avisos do arquivo único e as recusas, na ordem do número. Só LÊ."""
    bd = banco(con)
    avisos, recusas = [], []
    for aviso_id in dict.fromkeys(int(x) for x in ids):
        a = AV.ler(bd, aviso_id)
        if not a:
            recusas.append(f"Aviso {aviso_id} não encontrado.")
        elif a["situacao"] == "CANCELADO":
            recusas.append(f"O aviso {a['numero']}/{a['ano']} está cancelado.")
        else:
            avisos.append(dict(a))
    return sorted(avisos, key=lambda x: (x["ano"], x["numero"])), recusas
