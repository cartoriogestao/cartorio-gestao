"""O Livro de Controle de Depósito Prévio em papel, o relatório por período e a
lista de pendências (F015, pedido do titular em 01/12/2026).

TUDO SAI DE `livro_deposito_previo.livro`
    Este módulo RECORTA e DISPÕE as linhas que a tela já mostra; não lê o
    depósito por outro caminho nem soma de outro jeito (`totais`). É o que faz
    o papel, a planilha e a tela fecharem entre si. Só LÊ: não muda o caixa, o
    saldo nem a receita.

A NORMA
    - CN-MA (Prov. COGEX nº 28/2026), art. 196: a escrituração é «exclusivamente
      em meio eletrônico»; art. 198: as seis indicações mínimas. Não pede
      impressão periódica, termo, numeração nem assinatura deste livro (o art.
      205, que pede assinatura e rubrica, é do Diário Auxiliar).
    - Código Nacional de Normas (Prov. CNJ nº 149/2023), art. 188, parágrafo
      único: escriturado só eletronicamente, o livro «será impresso sempre que
      a autoridade judiciária competente assim o determinar»; art. 186: os
      livros administrativos são abertos, numerados, autenticados e encerrados
      pelo delegatário, e o que o termo de abertura contém.
    Por isso o papel sai neutro por padrão, com as folhas numeradas, e os
    termos, a rubrica e a assinatura são OPÇÃO de quem imprime.

O PERÍODO É O DA DATA DO DEPÓSITO (art. 198, II)
    O depósito entra no período em que foi feito e leva consigo TODAS as
    conversões e devoluções dele, ainda que posteriores — a regra do filtro por
    ano que a tela sempre teve. O que se moveu DENTRO do período, qualquer que
    seja o depósito, está à parte, em `movimento`.

A FOLHA SE CONTA AQUI, E NÃO NO NAVEGADOR
    «Folha n de N» que o navegador numera depende da versão dele e da margem
    de quem imprime. Aqui o texto já vai quebrado em letra de largura fixa e
    cada folha leva um número certo de linhas: a conta é a mesma em qualquer
    máquina. O depósito que não cabe na folha continua na seguinte, e o papel
    diz que continua.
"""
from __future__ import annotations

import calendar
import re
import textwrap
from datetime import date
from typing import Any, Mapping

import livro_deposito_previo as LDP
from bd_nativo import banco
from caixa_schema import centavos, reais

#: A situação que o filtro oferece. NÃO são excludentes, e a tela diz: um
#: depósito aberto pode já ter conversão; um encerrado, conversão e devolução.
SITUACOES = {
    "ABERTO": "Aberto (não encerrado no cadastro)",
    "CONVERTIDO": "Convertido (com conversão, no todo ou em parte)",
    "DEVOLVIDO": "Devolvido (com devolução, no todo ou em parte)",
    "ENCERRADO": "Encerrado no cadastro",
}

#: «Valor muito próximo»: até R$ 2,00 E até 1% do maior. É régua de CONFERÊNCIA,
#: e não de duplicidade. O 1% evita que dois depósitos de poucos reais, em que
#: R$ 2,00 é quase tudo, apareçam como parecidos.
PROXIMO_CENTAVOS = 200
PROXIMO_PORCENTO = 1


#: O maior texto de protocolo que o filtro aceita (o mesmo do campo da tela).
TETO_DO_PROTOCOLO = 60


class FiltroError(ValueError):
    """Filtro que não se entende. A frase vai para a tela."""


# ------------------------------------------------------------------ o filtro


def _dia(texto: str, nome: str) -> str:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", texto):
        raise FiltroError(f"A data «{nome}» tem de ser AAAA-MM-DD.")
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError as erro:
        raise FiltroError(f"A data «{nome}» não existe: {texto}.") from erro


def filtro(args: Mapping[str, Any]) -> dict:
    """O período e os recortes pedidos. Só calcula.

    O intervalo (`de`/`ate`) vale sobre o mês, e o mês sobre o ano. Sem nada,
    o livro inteiro.
    """
    def campo(nome: str) -> str:
        return str(args.get(nome) or "").strip()

    ano, mes, de, ate = campo("ano"), campo("mes"), campo("de"), campo("ate")
    situacao, protocolo = campo("situacao").upper(), campo("protocolo")
    if len(protocolo) > TETO_DO_PROTOCOLO:
        # vai para a auditoria da exportação: texto sem fim não entra lá
        raise FiltroError(f"O protocolo tem no máximo {TETO_DO_PROTOCOLO} caracteres.")
    if situacao and situacao not in SITUACOES:
        raise FiltroError("Situação desconhecida: use aberto, convertido, devolvido ou encerrado.")
    if de or ate:
        de = _dia(de, "de") if de else ""
        ate = _dia(ate, "até") if ate else ""
        if de and ate and de > ate:
            raise FiltroError("O intervalo está invertido: «de» é depois de «até».")
        rotulo = (f"de {data_br(de)} a {data_br(ate)}" if de and ate
                  else f"desde {data_br(de)}" if de else f"até {data_br(ate)}")
        usado = {"de": de, "ate": ate}
    elif mes:
        if not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", mes) or mes < "0001":
            raise FiltroError("O mês tem de ser AAAA-MM.")
        ultimo = calendar.monthrange(int(mes[:4]), int(mes[5:]))[1]
        de, ate = f"{mes}-01", f"{mes}-{ultimo:02d}"
        rotulo, usado = f"{mes[5:]}/{mes[:4]}", {"mes": mes}
    elif ano:
        if not re.fullmatch(r"[0-9]{4}", ano) or ano == "0000":
            raise FiltroError("O ano tem de ter quatro dígitos.")
        de, ate = f"{ano}-01-01", f"{ano}-12-31"
        rotulo, usado = f"ano de {ano}", {"ano": ano}
    else:
        rotulo, usado = "todo o livro", {}
    return {"de": de, "ate": ate, "situacao": situacao, "protocolo": protocolo,
            "rotulo": rotulo,
            # o que a tela devolve nos links: só o que de fato valeu
            "periodo": {k: v for k, v in usado.items() if v},
            "args": {k: v for k, v in (usado | {"situacao": situacao,
                                                "protocolo": protocolo}).items() if v}}


def data_br(iso: Any) -> str:
    """DD/MM/AAAA. O que não for data sai como está gravado. Só calcula."""
    texto = str(iso or "")
    try:
        return date.fromisoformat(texto[:10]).strftime("%d/%m/%Y")
    except ValueError:
        return texto


# ------------------------------------------------------------------ o recorte


def _convertido(x: dict) -> int:
    return sum(m["valor"] for m in x["conversoes"])


def _devolvido(x: dict) -> int:
    return sum(m["valor"] for m in x["devolucoes"])


def _vinculos(x: dict) -> dict[str, str]:
    """A chave do vínculo do depósito e as das conversões -> como se escreve.

    A chave casa dois depósitos do mesmo vínculo; a do título e a do ato é
    interna, e por isso o que vai para a tela é o texto. Só calcula.
    """
    saida = {str(m["protocolo"]).strip(): str(m["protocolo"]).strip()
             for m in x["conversoes"] if str(m["protocolo"] or "").strip()}
    if x["vinculo"]:
        saida[x["vinculo"]] = str(x["protocolo"])
    return saida


def _e_do_protocolo(x: dict, pedido: str) -> bool:
    """O número INTEIRO, e não um pedaço: «2026.05.1» não é «2026.05.12». Vale o
    protocolo do caixa, o da conversão e o número da prenotação («5003» ou
    «5003/1A») — nunca o id interno dela."""
    alvo = pedido.casefold()
    return any(r.casefold() == alvo for r in (
        *x["referencias"], *(str(m["protocolo"] or "").strip() for m in x["conversoes"])))


def _na_situacao(x: dict, situacao: str) -> bool:
    return {"ABERTO": not x["encerrado"], "ENCERRADO": x["encerrado"],
            # o estorno soma negativo: conversão toda estornada não é conversão
            "CONVERTIDO": _convertido(x) > 0,
            "DEVOLVIDO": bool(x["devolucoes"])}.get(situacao, True)


def rotulo_da_situacao(x: dict) -> str:
    """A situação por extenso, como sai na coluna. Só calcula."""
    partes = ["encerrado" if x["encerrado"] else "aberto"]
    if _convertido(x) > 0:
        partes.append("convertido" if _convertido(x) >= x["valor"] else "convertido em parte")
    if x["devolucoes"]:
        partes.append("devolvido" if _devolvido(x) >= x["valor"] else "devolvido em parte")
    return ", ".join(partes)


def recortar(livro: dict, f: Mapping[str, Any], *, so_periodo: bool = False) -> dict:
    """O livro só com as linhas do filtro, e os totais DELAS. Só calcula.

    `so_periodo` ignora a situação e o protocolo: o livro em papel é de um
    período, e não de uma escolha de depósitos.
    """
    linhas = []
    for x in livro["linhas"]:
        dia = str(x["data"] or "")[:10]
        if (f["de"] and dia < f["de"]) or (f["ate"] and dia > f["ate"]):
            continue
        if not so_periodo:
            if f["situacao"] and not _na_situacao(x, f["situacao"]):
                continue
            if f["protocolo"] and not _e_do_protocolo(x, f["protocolo"]):
                continue
        linhas.append(x | {"convertido": _convertido(x), "devolvido": _devolvido(x),
                           "situacao": rotulo_da_situacao(x)})
    return {"linhas": linhas, **LDP.totais(linhas)}


def movimento(livro: dict, f: Mapping[str, Any]) -> dict:
    """O que entrou e saiu DENTRO do período, pelas datas do rastro. Só calcula.

    saldo anterior + depositado − convertido − devolvido = saldo do período.
    A saída sem rastro não tem data e não cabe em período nenhum: fica de fora,
    e o total dela no livro inteiro vai ao lado, para quem confere o saldo do
    cadastro saber de onde vem a diferença.
    """
    def antes(dia: Any) -> bool:
        return bool(f["de"]) and str(dia)[:10] < f["de"]

    def dentro(dia: Any) -> bool:
        d = str(dia)[:10]
        return (not f["de"] or d >= f["de"]) and (not f["ate"] or d <= f["ate"])

    m = {"anterior": 0, "depositado": 0, "convertido": 0, "devolvido": 0}
    for x in livro["linhas"]:
        if antes(x["data"]):
            m["anterior"] += x["valor"]
        elif dentro(x["data"]):
            m["depositado"] += x["valor"]
        for chave, movs in (("convertido", x["conversoes"]), ("devolvido", x["devolucoes"])):
            for y in movs:
                if antes(y["data"]):
                    m["anterior"] -= y["valor"]
                elif dentro(y["data"]):
                    m[chave] += y["valor"]
    m["final"] = m["anterior"] + m["depositado"] - m["convertido"] - m["devolvido"]
    m["sem_rastro"] = sum(x["diferenca"] for x in livro["linhas"])
    return m


# ------------------------------------------------------------------ a planilha

CABECALHO = ("Depósito", "Depositante", "I - protocolo ou pedido", "II - data do depósito",
             "III - valor", "Convertido", "Devolvido", "Saldo", "Sem rastro", "Situação",
             "IV - conversão em emolumentos", "V - devolução", "VI - orçamento",
             "O que falta")


def _valor(cent: int) -> str:
    """«-1234,56», sem o ponto do milhar: é número para a planilha, que soma a
    coluna, e o `csv_seguro` o deixa passar sem apóstrofo."""
    return reais(cent).replace(".", "")


def _conversao(m: dict) -> str:
    texto = f"{data_br(m['data'])}: R$ {reais(m['valor'])}"
    if m["protocolo"]:
        texto += f" - protocolo {m['protocolo']}"
    return texto + f" ({m.get('ato') or 'ato não identificado'})"


def _devolucao(m: dict) -> str:
    return (f"{data_br(m['data'])}: R$ {reais(m['valor'])} - "
            f"{m['motivo'] or 'sem justificativa'}")


def planilha(recorte: dict) -> list[list[str]]:
    """As linhas do CSV, com a de total no fim. Só calcula."""
    linhas = [[x["numero"], x["depositante"], x["protocolo"], data_br(x["data"]),
               _valor(x["valor"]), _valor(x["convertido"]), _valor(x["devolvido"]),
               _valor(x["saldo"]), _valor(x["diferenca"]), x["situacao"],
               " | ".join(_conversao(m) for m in x["conversoes"]),
               " | ".join(_devolucao(m) for m in x["devolucoes"]),
               " | ".join(x["orcamento_linhas"]) or x["orcamento"],
               " | ".join(x["faltas"])] for x in recorte["linhas"]]
    linhas.append(["TOTAL", f"{len(recorte['linhas'])} depósito(s)", "", "",
                   _valor(recorte["total_depositado"]), _valor(recorte["total_convertido"]),
                   _valor(recorte["total_devolvido"]), _valor(recorte["saldo"]),
                   _valor(recorte["total_diferenca"]), "", "", "", "", ""])
    return linhas


# ------------------------------------------------------------------ as pendências

ESPECIES = {
    "SEM_PROTOCOLO": "Depósito sem protocolo nem pedido de serviço (art. 198, I)",
    "SEM_ATO": "Conversão sem a identificação do ato praticado (art. 198, IV)",
    "DIFERENCA": "Valor, conversões, devoluções e saldo não fecham (art. 198, IV e V)",
    "REPETICAO": "Possível repetição: mesmo protocolo e valor igual ou muito próximo",
}


def parecidos(a: int, b: int) -> bool:
    """Valor igual ou muito próximo. Só calcula."""
    maior = max(a, b)
    return (min(a, b) > 0 and abs(a - b) <= PROXIMO_CENTAVOS
            and abs(a - b) * 100 <= maior * PROXIMO_PORCENTO)


def recebimentos_do_caixa(con) -> dict[str, list[dict]]:
    """Por número de protocolo, o que o caixa recebeu POR FORA do depósito: a
    soma de cada dia e, havendo mais de um dia, a soma do protocolo. Só LÊ.

    Fora os estornados, os excluídos e o lançamento do uso do próprio depósito,
    que não é dinheiro novo.
    """
    bd = banco(con)
    por_dia: dict[str, dict[str, int]] = {}
    for x in bd.ler(
            """SELECT p.numero, l.data, l.valor
                 FROM cx_lancamentos l JOIN cx_protocolos p ON p.id = l.protocolo_id
                WHERE l.natureza = 'RECEBIMENTO' AND l.sentido = 'ENTRADA'
                  AND COALESCE(l.estornado, 0) = 0 AND COALESCE(l.excluido, 0) = 0
                  AND upper(COALESCE(l.forma_pagamento, '')) <> 'DEPOSITO_PREVIO'
                  AND NOT starts_with(COALESCE(l.descricao, ''), 'Uso do depósito prévio')
                ORDER BY l.data, l.id"""):
        dias = por_dia.setdefault(str(x["numero"] or "").strip(), {})
        dia = str(x["data"])[:10]
        dias[dia] = dias.get(dia, 0) + centavos(x["valor"])
    saida: dict[str, list[dict]] = {}
    for numero, dias in por_dia.items():
        saida[numero] = [{"quando": data_br(d), "valor": v} for d, v in sorted(dias.items())]
        if len(dias) > 1:
            saida[numero].append({"quando": "todos os dias", "valor": sum(dias.values())})
    return saida


def pendencias(livro: dict, recorte: dict, recebidos: Mapping[str, list[dict]] | None = None
               ) -> list[dict]:
    """O que conferir nos depósitos do recorte. Só calcula.

    A repetição se procura contra o livro INTEIRO — o par de um depósito deste
    mês pode ser do mês passado — e contra o que o caixa recebeu no protocolo.
    É sempre «a conferir»: dois depósitos iguais no mesmo protocolo podem ser
    duas entradas de dinheiro de verdade, e quem diz é o extrato. O depósito já
    devolvido por inteiro não entra na comparação: o dinheiro voltou.
    """
    recebidos = recebidos or {}
    saida: list[dict] = []
    por_protocolo: dict[str, list[dict]] = {}
    for x in livro["linhas"]:
        if _devolvido(x) >= x["valor"]:
            continue
        for p in _vinculos(x):
            por_protocolo.setdefault(p, []).append(x)

    def nota(especie: str, x: dict, texto: str, valor: int) -> None:
        saida.append({"especie": especie, "deposito": x["numero"], "id": x["id"],
                      "data": x["data"], "depositante": x["depositante"],
                      "protocolo": x["protocolo"], "valor_do_deposito": x["valor"],
                      "valor": valor, "texto": texto})

    for x in recorte["linhas"]:
        if not x["protocolo"]:
            nota("SEM_PROTOCOLO", x, "O cadastro não aponta protocolo, prenotação nem "
                                     "pedido de serviço.", x["valor"])
        for m in x["conversoes"]:
            if m["valor"] > 0 and not m.get("ato"):
                onde = f"no protocolo {m['protocolo']}" if m["protocolo"] else "sem protocolo"
                nota("SEM_ATO", x, f"Conversão de R$ {reais(m['valor'])} em "
                                   f"{data_br(m['data'])}, {onde}, sem o item nem o ato.",
                     m["valor"])
        if x["diferenca"]:
            nota("DIFERENCA", x,
                 f"R$ {reais(x['valor'])} depositados, menos R$ {reais(_convertido(x))} "
                 f"convertidos e R$ {reais(_devolvido(x))} devolvidos, dão "
                 f"R$ {reais(x['valor'] - _convertido(x) - _devolvido(x))}; o saldo do "
                 f"cadastro é R$ {reais(x['saldo'])}.", x["diferenca"])
        if _devolvido(x) >= x["valor"]:
            continue
        vistos: set[int] = set()
        for p, escrito in sorted(_vinculos(x).items()):
            for y in por_protocolo.get(p, []):
                if y["id"] == x["id"] or y["id"] in vistos or not parecidos(x["valor"], y["valor"]):
                    continue
                vistos.add(y["id"])
                nota("REPETICAO", x,
                     f"A conferir com o depósito {y['numero']}, de {data_br(y['data'])}, "
                     f"R$ {reais(y['valor'])}, no mesmo protocolo ou título: "
                     f"{escrito}.", y["valor"])
            somas: set[int] = set()
            for r in recebidos.get(p, []):
                if r["valor"] in somas or not parecidos(x["valor"], r["valor"]):
                    continue
                somas.add(r["valor"])
                nota("REPETICAO", x,
                     f"A conferir com o que o caixa recebeu no protocolo {p} "
                     f"({r['quando']}): R$ {reais(r['valor'])}.", r["valor"])
    ordem = list(ESPECIES)
    saida.sort(key=lambda n: (ordem.index(n["especie"]), str(n["data"]), n["id"]))
    return saida


CABECALHO_DAS_PENDENCIAS = ("O que conferir", "Depósito", "Data", "Depositante",
                            "Protocolo", "Valor do depósito", "Valor a conferir", "Detalhe")


def planilha_das_pendencias(notas: list[dict]) -> list[list[str]]:
    return [[ESPECIES[n["especie"]], n["deposito"], data_br(n["data"]), n["depositante"],
             n["protocolo"], _valor(n["valor_do_deposito"]), _valor(n["valor"]), n["texto"]]
            for n in notas]


# ------------------------------------------------------------------ o papel

#: As colunas do livro: chave, título e a largura em CARACTERES. A letra é de
#: largura fixa (0,6 em), e a soma cabe na A4 deitada (`livro_deposito_previo_
#: papel.html`). Quem mudar aqui confere no PDF.
COLUNAS = (
    ("deposito", "Depósito", 22), ("protocolo", "I - protocolo", 18),
    ("data", "II - data", 10), ("valor", "III - valor", 12),
    ("conversao", "IV - conversão em emolumentos", 34), ("devolucao", "V - devolução", 26),
    ("orcamento", "VI - orçamento", 47), ("saldo", "Saldo", 12),
)

#: Quantas linhas de texto cabem na folha, e quanto gasta o fecho (totais).
LINHAS_POR_FOLHA = 52
LINHAS_DO_FECHO = 14


def _quebrar(texto: Any, largura: int) -> list[str]:
    """As linhas do texto na largura da coluna; a palavra maior que a coluna
    quebra no meio, em vez de invadir a do lado."""
    saida: list[str] = []
    for parte in str(texto or "").splitlines():
        saida += textwrap.wrap(parte, largura, break_long_words=True,
                               break_on_hyphens=False) or [""]
    return saida


def _celulas(x: dict) -> dict[str, list[str]]:
    """O depósito, coluna a coluna, já quebrado. O que falta para o art. 198 sai
    escrito, e não como coluna vazia com cara de cheia."""
    larguras = {c: n for c, _, n in COLUNAS}
    conversao = [_conversao(m) for m in x["conversoes"]]
    if x["diferenca"]:
        conversao.append(f"Sem rastro de uso ou devolução: R$ {reais(x['diferenca'])}")
    textos = {
        "deposito": [x["numero"], x["depositante"]],
        "protocolo": [x["protocolo"] or "não consta"],
        "data": [data_br(x["data"])],
        "valor": [reais(x["valor"])],
        "conversao": conversao or ["-"],
        "devolucao": [_devolucao(m) for m in x["devolucoes"]] or ["-"],
        "orcamento": x["orcamento_linhas"] or ([f"{x['orcamento']} (só o serviço; sem os "
                                                f"acréscimos)"] if x["orcamento"]
                                               else ["não consta"]),
        "saldo": [reais(x["saldo"]), "encerrado" if x["encerrado"] else ""],
    }
    return {c: [linha for t in partes if t for linha in _quebrar(t, larguras[c])]
            for c, partes in textos.items()}


def _pedacos(x: dict, cabe: int, folha: int) -> list[dict]:
    """O depósito numa folha, ou em pedaços quando não cabe nem numa inteira."""
    celulas = _celulas(x)
    altura = max(len(v) for v in celulas.values())
    cortes, inicio = [], 0
    while inicio < altura:
        tamanho = min(cabe if not cortes else folha, altura - inicio)
        cortes.append((inicio, tamanho))
        inicio += tamanho
    saida = []
    for i, (ini, tamanho) in enumerate(cortes):
        pedaco = {c: v[ini:ini + tamanho] for c, v in celulas.items()}
        if i and not pedaco["deposito"]:
            pedaco["deposito"] = _quebrar(f"{x['numero']} (continuação)",
                                          COLUNAS[0][2])[:tamanho]
        saida.append({"celulas": pedaco, "altura": tamanho, "id": x["id"],
                      "continua": i < len(cortes) - 1})
    return saida


def folhas(recorte: dict, *, termos: bool = False) -> list[dict]:
    """O livro em folhas numeradas. Só calcula.

    Cada linha de depósito gasta a altura dela mais uma (a folga da borda). O
    período sem depósito também é folha: o papel diz que não houve.
    """
    paginas: list[list[dict]] = [[]]
    livre = LINHAS_POR_FOLHA
    for x in recorte["linhas"]:
        altura = max(len(v) for v in _celulas(x).values())
        if altura + 1 > livre:
            # O que cabe inteiro na folha seguinte vai inteiro para ela; o que
            # não cabe em folha nenhuma começa já na de agora, se sobrou espaço.
            if altura + 1 <= LINHAS_POR_FOLHA or livre < 8:
                paginas.append([])
                livre = LINHAS_POR_FOLHA
        for pedaco in _pedacos(x, livre - 1, LINHAS_POR_FOLHA - 1):
            if pedaco["altura"] + 1 > livre:
                paginas.append([])
                livre = LINHAS_POR_FOLHA
            paginas[-1].append(pedaco)
            livre -= pedaco["altura"] + 1
    saida: list[dict] = [{"tipo": "LIVRO", "linhas": p, "fecho": False} for p in paginas]
    if livre >= LINHAS_DO_FECHO:
        saida[-1]["fecho"] = True
    else:
        saida.append({"tipo": "LIVRO", "linhas": [], "fecho": True})
    if termos:
        saida = [{"tipo": "ABERTURA"}] + saida + [{"tipo": "ENCERRAMENTO"}]
    for n, folha in enumerate(saida, 1):
        folha["numero"] = n
    return saida
