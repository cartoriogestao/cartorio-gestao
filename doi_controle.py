"""
O CONTROLE DA DOI POR DECLARAÇÃO — gerada, no DOI-Web, entregue, ou parada.

O PEDIDO, em 04/12/2026: «o sistema precisa ter um controle das DOIs que foram
geradas e entregues e o que está pendente.»

O QUE HAVIA
    A remessa (`ri_doi_remessas`) controla o MÊS: GERADA ou ENTREGUE, com um
    campo de recibo em texto. O DOI-Web trabalha por DECLARAÇÃO: cada uma tem
    o seu número de controle, passa de rascunho a gravada e a entregue no seu
    tempo, e devolve o seu recibo. O que acontecia entre o «Gerar» e o
    «Registrar a entrega» morava num arquivo da rotina, fora do sistema.

    E o que não saía do botão «Gerar» não tinha onde ser anotado: a R-3 de uma
    compra e venda de 01/2026, declarada com atraso e montada fora da tela, foi
    gravada no DOI-Web e o sistema recusava o recibo, porque o mês não tinha
    remessa.

O QUE ESTE MÓDULO FAZ
    Só regra, sem banco: junta o que a tela calcula dos atos (o que está
    parado, o que está pronto) com o que foi anotado em `ri_doi_declaracoes`
    (o que aconteceu no DOI-Web), e diz de cada declaração a situação, o que
    falta e com quem. A rota (`ri_web.ri_doi`) lê e grava; os testes provam
    a regra sem subir o sistema.
"""
from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from notas_doi import prazo_de_entrega
from ri_ctp import so_digitos

# A ordem é a do caminho: uma declaração só anda para a frente. Entregue não
# volta — declaração entregue se desfaz com retificadora ou canceladora, feitas
# à mão no DOI-Web, e não com um clique aqui.
PENDENTE_DADO = "PENDENTE_DADO"
PRONTA = "PRONTA"
GERADA = "GERADA"
IMPORTADA = "IMPORTADA"
GRAVADA = "GRAVADA"
ENTREGUE = "ENTREGUE"

ORDEM = (PENDENTE_DADO, PRONTA, GERADA, IMPORTADA, GRAVADA, ENTREGUE)

SITUACAO = {
    PENDENTE_DADO: "pendente de dado",
    PRONTA: "pronta para gerar",
    GERADA: "gerada no sistema",
    IMPORTADA: "importada no DOI-Web (rascunho)",
    GRAVADA: "gravada no DOI-Web",
    ENTREGUE: "entregue",
}

# O que se anota à mão: o que acontece no DOI-Web. «Pendente» e «pronta» são
# calculadas dos atos e não se escolhem.
ANOTAVEIS = (GERADA, IMPORTADA, GRAVADA, ENTREGUE)

ORIGENS = {"RI": "Reg. Imóveis", "NOTAS": "Tabelionato", "RTD": "RTD",
           "AVULSA": "fora do sistema"}

# Com quem fica o dado que falta, por origem do ato. A decisão do que o título
# não diz (operação, natureza, percentual) é sempre do titular.
_QUEM_COMPLETA = {
    "RI": "quem registrou, na tela da CTP (o que o título não diz: titular)",
    "NOTAS": "quem lavrou, na ficha da escritura",
    "RTD": "quem registrou, na ficha do RTD",
    "AVULSA": "titular",
}
ROTINA = "quem cuida da DOI (rotina «DOI do mês»)"


# ------------------------------------------------------------------ chaves

def chave_ri(ato_id: Any) -> str:
    return f"RI:{int(ato_id)}"


def chave_notas(ato_id: Any, matricula: Any) -> str:
    """A escritura dá uma declaração por imóvel: a matrícula entra na chave."""
    return f"NOTAS:{int(ato_id)}:{so_digitos(matricula) or '-'}"


def chave_rtd(registro_id: Any) -> str:
    return f"RTD:{int(registro_id)}"


def _sem_acento(texto: Any) -> str:
    s = unicodedata.normalize("NFD", "" if texto is None else str(texto))
    return "".join(c for c in s if unicodedata.category(c) != "Mn").upper()


def chave_avulsa(rotulo: Any, matricula: Any = "") -> str:
    """A declaração que não corresponde a ato do sistema: pelo que se digitou."""
    base = re.sub(r"[^0-9A-Z]+", "-", _sem_acento(rotulo)).strip("-")
    return f"AVULSA:{base or '-'}:{so_digitos(matricula) or '-'}"


# --------------------------------------------------------------- recibos

def acrescentar(existente: Any, novo: Any, sep: str = "; ") -> str | None:
    """Junta `novo` ao que já havia, sem apagar nada e sem repetir.

    O RECIBO NÃO SE SOBRESCREVE — 04/12/2026. O `UPDATE` da remessa gravava o
    recibo novo por cima do antigo: a retificadora apagava a prova da
    original. Cada número entra uma vez, na ordem em que chegou."""
    antigos = [x.strip() for x in str(existente or "").split(sep.strip()) if x.strip()]
    for x in str(novo or "").split(sep.strip()):
        x = x.strip()
        if x and x not in antigos:
            antigos.append(x)
    return sep.join(antigos) or None


def separar_recibos(texto: Any) -> list[str]:
    return [x.strip() for x in str(texto or "").split(";") if x.strip()]


def pode_mudar(de: str | None, para: str) -> bool:
    """Só para a frente, e entregue é o fim."""
    if para not in ANOTAVEIS:
        return False
    if not de or de not in ORDEM:
        return True
    if de == ENTREGUE:
        return para == ENTREGUE
    return ORDEM.index(para) >= ORDEM.index(de)


# ------------------------------------------------- o que está no arquivo

def no_arquivo(conteudo: Any) -> set[tuple[str, str]]:
    """(matrícula, data do ato) de cada declaração de um arquivo gerado.

    Para as remessas geradas antes deste controle existir: o que estava no
    arquivo conta como gerado (ou entregue, se o mês foi registrado), e o que
    não estava não ganha situação que não teve."""
    try:
        corpo = json.loads(conteudo or "")
    except (TypeError, ValueError):
        return set()
    regs = corpo.get("declaracoes") or corpo.get("registros") or [] \
        if isinstance(corpo, dict) else []
    saida = set()
    for r in regs:
        if isinstance(r, dict):
            saida.add((so_digitos(r.get("matricula")).rjust(7, "0"),
                       str(r.get("dataLavraturaRegistroAverbacao") or "")[:10]))
    return saida


def _matricula7(m: Any) -> str:
    return so_digitos(m).rjust(7, "0")


# --------------------------------------------- o que falta, e com quem

def o_que_falta(d: dict) -> tuple[str, str]:
    situacao = d.get("situacao")
    if situacao == PENDENTE_DADO:
        motivos = [p.get("motivo") if isinstance(p, dict) else getattr(p, "motivo", str(p))
                   for p in (d.get("problemas") or [])]
        texto = "; ".join(m for m in motivos[:3] if m)
        if len(motivos) > 3:
            texto += f"; e mais {len(motivos) - 3}"
        return (texto or "completar os dados da declaração",
                _QUEM_COMPLETA.get(d.get("origem") or "", "titular"))
    if situacao == PRONTA:
        return "gerar o arquivo do mês nesta tela", ROTINA
    if situacao == GERADA:
        return "importar no DOI-Web", ROTINA
    if situacao == IMPORTADA:
        return "conferir as pendências do rascunho e gravar no DOI-Web", ROTINA
    if situacao == GRAVADA:
        return ("entregar no DOI-Web (Assinador SERPRO e certificado do titular)",
                "titular")
    if situacao == ENTREGUE and not d.get("recibo"):
        return "anotar o número do recibo da entrega", ROTINA
    return "", ""


def em_aberto(d: dict) -> bool:
    """Deve alguma coisa: não foi entregue, ou foi e o recibo não está anotado.

    A declaração de mês anterior ao início da obrigação desta titularidade não
    deve nada a ela (ver `declaracoes`, parâmetro `desde`)."""
    if d.get("fora_do_periodo"):
        return False
    return d.get("situacao") != ENTREGUE or not d.get("recibo")


def valida_competencia(texto: Any) -> str | None:
    """AAAA-MM, ou None se não for."""
    s = str(texto or "").strip()
    if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", s):
        return s
    return None


# --------------------------------------------- as declarações do mês

def declaracoes(competencia: str, linhas: list[dict], anotadas: list[dict],
                remessa: dict | None, hoje: str,
                desde: str | None = None) -> list[dict]:
    """Uma linha por declaração do mês, com a situação, o que falta e com quem.

    `linhas` vêm da tela (um ato ou um imóvel de escritura cada, com `chave`,
    `origem`, `rotulo`, `matricula`, `data`, `entra`, `incluir`, `problemas`);
    `anotadas` são as de `ri_doi_declaracoes` daquele mês.

    O QUE FOI ANOTADO GANHA do que se calcula: se o DOI-Web recebeu a
    declaração, ela deixa de estar «pendente de dado» no sistema, ainda que
    a tela continue sem a base do ITBI que o título não traz — foi o caso da
    R-3 de 01/2026, montada fora da tela.

    O ato tirado da DOI («incluir este ato na carga» desmarcado) não aparece,
    a não ser que tenha sido anotado: aí aparece, porque houve declaração.

    `desde` (AAAA-MM) É O INÍCIO DA OBRIGAÇÃO DESTA TITULARIDADE — 04/12/2026.
    O ato de mês anterior é da titularidade anterior: continua à vista, com a
    situação que tiver, mas não se cobra de ninguém e não entra nas pendentes.
    A data é configuração da casa (`doi_obrigacao_desde`), e não do código.
    """
    prazo = prazo_de_entrega(f"{competencia}-01")
    por_chave = {a["chave"]: dict(a) for a in anotadas}
    remessa = dict(remessa) if remessa else None
    arquivo = no_arquivo(remessa.get("conteudo")) if remessa else set()
    situacao_remessa = remessa.get("situacao") if remessa else None
    saida: list[dict] = []

    def base(**kw) -> dict:
        d = {"competencia": competencia, "prazo": prazo, "vencida": prazo < hoje,
             "controle": None, "recibo": None, "entregue_em": None,
             "observacao": None, "anotada": False, "problemas": [],
             "pela_remessa": False}
        d.update(kw)
        return d

    vistas = set()
    for linha in linhas:
        chave = linha["chave"]
        vistas.add(chave)
        comum = {"chave": chave, "origem": linha.get("origem") or "RI",
                 "rotulo": linha.get("rotulo") or chave,
                 "matricula": linha.get("matricula"),
                 "data_ato": linha.get("data")}
        anotada = por_chave.get(chave)
        if anotada:
            saida.append(base(**comum, **{k: anotada.get(k) for k in (
                "situacao", "controle", "recibo", "entregue_em", "observacao")},
                anotada=True, id=anotada.get("id")))
            continue
        if not linha.get("incluir", True):
            continue
        if linha.get("entra"):
            no_arq = (_matricula7(linha.get("matricula")),
                      str(linha.get("data") or "")[:10]) in arquivo
            if no_arq and situacao_remessa == ENTREGUE:
                saida.append(base(**comum, situacao=ENTREGUE,
                                  recibo=remessa.get("recibo"),
                                  entregue_em=str(remessa.get("entregue_em") or "")[:10] or None,
                                  pela_remessa=True))
            elif no_arq and situacao_remessa == GERADA:
                saida.append(base(**comum, situacao=GERADA, pela_remessa=True))
            else:
                saida.append(base(**comum, situacao=PRONTA))
        else:
            saida.append(base(**comum, situacao=PENDENTE_DADO,
                              problemas=list(linha.get("problemas") or [])))

    # O que foi anotado e não é ato da tela: a declaração feita fora do
    # sistema, ou o ato que mudou de mês depois de declarado.
    for a in anotadas:
        if a["chave"] in vistas:
            continue
        saida.append(base(chave=a["chave"], origem=a.get("origem") or "AVULSA",
                          rotulo=a.get("rotulo") or a["chave"],
                          matricula=a.get("matricula"), data_ato=a.get("data_ato"),
                          situacao=a.get("situacao"), controle=a.get("controle"),
                          recibo=a.get("recibo"), entregue_em=a.get("entregue_em"),
                          observacao=a.get("observacao"), anotada=True,
                          id=a.get("id")))

    fora = bool(desde and competencia < desde)
    for d in saida:
        d["fora_do_periodo"] = fora
        if fora:
            d["falta"] = (f"nada: ato anterior a {desde[5:7]}/{desde[:4]}, "
                          "início da obrigação desta titularidade")
            d["com_quem"] = "titularidade anterior"
            d["situacao_texto"] = SITUACAO.get(d["situacao"], d["situacao"] or "")
            continue
        d["falta"], d["com_quem"] = o_que_falta(d)
        d["situacao_texto"] = SITUACAO.get(d["situacao"], d["situacao"] or "")
    ordem = {s: i for i, s in enumerate(ORDEM)}
    saida.sort(key=lambda d: (ordem.get(d["situacao"], 0), str(d.get("data_ato") or ""),
                              d["rotulo"]))
    return saida


def pendentes(por_competencia: dict[str, list[dict]]) -> list[dict]:
    """As declarações em aberto de todos os meses, do prazo mais curto ao mais
    longo — e a vencida primeiro, porque é a que já custa multa."""
    saida = [d for lista in por_competencia.values() for d in lista if em_aberto(d)]
    saida.sort(key=lambda d: (d["prazo"], d["competencia"], d["rotulo"]))
    return saida
