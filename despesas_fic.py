"""As cotas do FIC/SREI, do FIC-RCPN e do FIC-RTDPJ: apurar, conferir a cobrança e cadastrar.

O QUE É (CNN, arts. 217 a 219-B)
    Os operadores nacionais (ONR, ON-RCPN e ON-RTDPJ) custeiam o Serp com um
    fundo cada um, e a serventia recolhe uma cota por especialidade «até o
    último dia útil de cada mês, com base nos emolumentos percebidos no mês
    imediatamente anterior» (CNN, art. 218, § 2º).

QUEM EMITE É O OPERADOR, NO SITE DELE
    A serventia declara os campos e o site calcula a cota e gera o boleto com
    Pix. Os três sites pedem o login do oficial, e por isso declarar e emitir
    NÃO é deste módulo: ele diz o que declarar, avisa antes do prazo (processo
    DESPESAS_FIC) e, quando a cobrança chega, confere e cadastra.

A BASE É O FATURAMENTO DO PORTAL DO SELO — correção de 30/11/2026
    A base é o relatório «Faturamento das serventias» do Portal, POR
    ESPECIALIDADE, e não o Livro Diário: o livro só tem o selo que passou pelo
    sistema. Sem o relatório importado não há estimativa: há pendência. O livro
    aparece ao lado, só para mostrar a diferença.

    Emolumentos do oficial = EMOLUMENTO (A) − FERJ. Custo de selo NÃO se
    desconta (o comunicado do ON-RTDPJ diz «sem desconto das despesas»). É a
    conta que confere com a dos sites dos operadores.

OS PERCENTUAIS E DE ONDE VÊM
    - FIC/SREI: 0,8% do valor OFICIAL (o site mostra «% de Contribuição 0,8»).
      O campo «Valor total» é o TOTAL do relatório, com os fundos.
    - FIC-RCPN: 1,5% dos emolumentos do oficial mais o ressarcimento de
      gratuitos RECEBIDO no mês (conferido no site do ON-RCPN). O
      fechamento do FERC de um mês é pago no seguinte: conta o mês do crédito.
    - FIC-RTDPJ: 1,2% dos emolumentos do oficial (comunicado do ON-RTDPJ de
      29/01/2024). Pago por boleto, soma R$ 1,80 de tarifa; pelo Pix do site,
      não. Mês sem ato se declara com zero.
    O texto do Provimento CNJ 159/2023 não foi lido. O valor que vale é sempre
    o que o site do operador calcular.

NADA AQUI AUTORIZA
    O cadastro nasce AGUARDANDO a autorização do oficial, sempre. A regra que
    autoriza FERJ e FERC não se estende ao FIC.

PostgreSQL nativo, pelo `bd_nativo`. Dinheiro em centavos.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path
from typing import Any

import despesas as DP
import faturamento_portal as FP
import identidade_do_robo as IDR
import livro_diario as LD
from bd_nativo import banco
from caixa_schema import reais

ORIGEM_FIC = "AUTOMACAO:FIC"
MAX_BYTES = 2 * 1024 * 1024
MAX_PAGINAS = 4

# Cada fundo: o operador, quem recebe e como se apura. `bp` é o percentual em
# centésimos de ponto (150 = 1,50%). Os CNPJs são dos operadores e do
# intermediador, lidos nos boletos: são a âncora de quem recebe. `pix_nome` é
# como o Pix do boleto se apresenta (cortado em 25 letras); None = o Pix deste
# fundo ainda não foi visto, e o cadastro sai pelo boleto. `apelidos` são os
# nomes com que a equipe cadastra a cota à mão.
FUNDOS: dict[str, dict[str, Any]] = {
    "FIC_SREI": {
        "sigla": "FIC/SREI", "operador": "ONR", "especialidade": "RI",
        "categoria": "FIC_SREI",
        "cedente_nome": "Operador Nacional do Sistema de Registro Eletrônico de Imóveis — ONR",
        "cedente_documento": "37318313000100",
        "documentos_no_boleto": ("37318313000100",),
        "marca": re.compile(r"FIC\s*/\s*SREI", re.I),
        "competencia": re.compile(r"REFER[ÊE]NCIA\s+(\d{2})\s*/\s*(\d{4})", re.I),
        "pix_nome": "OPERADORNACIONALDOSIST",
        "apelidos": re.compile(r"\bFIC[\s/-]*(SREI|ONR)\b", re.I),
        "bp": 80, "tarifa_boleto": 0,
        "fonte": "0,8% do valor oficial (o site do ONR mostra o percentual e a conta).",
        "portal": "fic.srei.onr.org.br — Cota Mensal (certificado do oficial)",
    },
    "FIC_RCPN": {
        "sigla": "FIC-RCPN", "operador": "ON-RCPN", "especialidade": "RCPN",
        "categoria": "FIC_RCPN",
        "cedente_nome": "Operador Nacional do Registro Civil de Pessoas Naturais — ON-RCPN",
        "cedente_documento": "50832497000182",
        "documentos_no_boleto": ("50832497000182",),
        "marca": re.compile(r"FIC\s*-\s*RCPN", re.I),
        "competencia": re.compile(r"Compet[êe]ncia\s+(\d{2})\s*/\s*(\d{4})", re.I),
        "pix_nome": "OPERADORNACIONALDOREGI",
        "apelidos": re.compile(r"\bFIC[\s/-]*(ON-?)?RCPN\b", re.I),
        "bp": 150, "tarifa_boleto": 0,
        "fonte": "1,5% dos emolumentos do oficial + ressarcimento recebido no mês "
                 "(conferido no site do ON-RCPN).",
        "portal": "fic.registrocivil.org.br — Gerar nova cota (IdRC do oficial)",
    },
    "FIC_RTDPJ": {
        "sigla": "FIC-RTDPJ", "operador": "ON-RTDPJ", "especialidade": "RTD/PJ",
        "categoria": "FIC_RTDPJ",
        "cedente_nome": "Giro Pagamentos e Tecnologia Ltda (beneficiário final: ON-RTDPJ)",
        "cedente_documento": "23041219000134",
        "documentos_no_boleto": ("23041219000134", "51366708000100"),
        "marca": re.compile(r"\bON\s*RTDPJ\b", re.I),
        "competencia": re.compile(r"\bREF\.?\s+(\d{2})[\s/]+(\d{4})", re.I),
        "pix_nome": None,
        "apelidos": re.compile(r"\bFIC[\s/-]*(ON[\s-]?)?RTDPJ\b", re.I),
        "bp": 120, "tarifa_boleto": 180,
        "fonte": "1,2% dos emolumentos do oficial, sem desconto das despesas (comunicado do "
                 "ON-RTDPJ de 29/01/2024). No boleto, mais R$ 1,80 de tarifa.",
        "portal": "rtdbrasil.org.br — Minha Conta — FIC ON-RTDPJ (gov.br ou e-CPF do oficial)",
    },
}

PAGAS = frozenset((DP.PAGA, DP.PAGA_FORA, DP.CONCILIADA))

_LINHA = re.compile(r"(?<!\d)(\d{5}\.?\d{5}\s*\d{5}\.?\d{6}\s*\d{5}\.?\d{6}\s*\d\s*\d{14})(?!\d)")
_DATA = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
          "setembro", "outubro", "novembro", "dezembro")
_MES_EM_NUMERO = re.compile(r"(?<![\d/])(\d{2})/(\d{4})(?!\d)")
_MES_POR_EXTENSO = re.compile(r"\b(" + "|".join(_MESES) + r")\s*/\s*(\d{4})(?!\d)", re.I)


class FicError(DP.DespesaError):
    """Impedimento de regra, com a frase pronta para a tela."""


# ------------------------------------------------------------------ apuração


def _pct(base: int, bp: int) -> int:
    """`bp` centésimos de ponto de `base` centavos, arredondado ao centavo (meio para cima)."""
    return (int(base) * int(bp) + 5000) // 10000 if base > 0 else 0


def competencia_anterior(prazo: date) -> str:
    """O mês de referência da cota que vence no mês de `prazo`."""
    ano, mes = (prazo.year, prazo.month - 1) if prazo.month > 1 else (prazo.year - 1, 12)
    return f"{ano:04d}-{mes:02d}"


def _chave_do_mes(comp: str, cns: str) -> str:
    LD.competencia(comp)
    if not re.fullmatch(r"\d{6}", str(cns)):
        raise FicError("O CNS da serventia não está configurado.")
    return f"fic.{cns}.{comp}"


def informado(con, comp: str) -> dict:
    """O que o oficial informou do mês: `ressarcimento` e as cotas declaradas zeradas. Só LÊ."""
    valor = banco(con).valor("SELECT value FROM settings WHERE key = %s",
                             (_chave_do_mes(comp, FP.cns_da_casa(con)),))
    return json.loads(valor) if valor else {}


def informar(con, comp: str, *, ressarcimento_centavos: int | None = None,
             zerado: str | None = None, por: str, usuario_id: int | None, agora: str) -> dict:
    """Guarda o ressarcimento recebido no mês, ou que a cota foi declarada com zero. ESCREVE."""
    if (ressarcimento_centavos is None) == (zerado is None):
        raise FicError("Informe o ressarcimento do mês ou a cota declarada com zero.")
    if ressarcimento_centavos is not None and int(ressarcimento_centavos) < 0:
        raise FicError("O ressarcimento não pode ser negativo.")
    if zerado is not None and zerado not in FUNDOS:
        raise FicError("Fundo desconhecido.")
    bd = banco(con)
    chave_do_mes = _chave_do_mes(comp, FP.cns_da_casa(con))
    bd.escrever("INSERT INTO settings(key, value) VALUES (%s, '') ON CONFLICT (key) DO NOTHING",
                (chave_do_mes,))
    gravado = bd.um("SELECT value FROM settings WHERE key = %s FOR UPDATE", (chave_do_mes,))["value"]
    antes = json.loads(gravado) if gravado else {}
    depois = json.loads(json.dumps(antes))
    quem = {"por": por, "em": agora}
    if ressarcimento_centavos is not None:
        depois["ressarcimento"] = {"centavos": int(ressarcimento_centavos), **quem}
    else:
        base = apurar(con, comp, fundos=(zerado,))["fundos"][zerado]
        if not base["tem_base"] or base["base"] is None or base["base"] > 0:
            raise FicError("Só se marca «declarada com zero» com o faturamento do mês importado "
                           "e sem base.")
        depois.setdefault("zerados", {})[zerado] = quem
    bd.escrever("UPDATE settings SET value = %s WHERE key = %s",
                (json.dumps(depois, ensure_ascii=False), chave_do_mes))
    IDR.registrar(con, ts=agora, user_id=usuario_id, username=por, action="FIC_INFORMADO",
                  entity_type="settings", entity_id=None,
                  details={"competencia": comp, "antes": antes, "depois": depois})
    return depois


def apurar(con, comp: Any, *, fundos: tuple[str, ...] | None = None) -> dict:
    """O que declarar em cada site e a cota esperada, com a memória. Só LÊ.

    A base é o faturamento da especialidade importado do Portal do Selo. Sem
    ele, `base` e `cota` são None, e não zero.
    """
    comp = LD.competencia(comp)
    cns = FP.cns_da_casa(con)
    dados = informado(con, comp)
    ressarcido = (dados.get("ressarcimento") or {}).get("centavos")
    locais = LD.receitas_do_mes(con, comp)
    saida: dict[str, Any] = {"competencia": comp, "fundos": {}}
    for codigo in (fundos if fundos is not None else tuple(FUNDOS)):
        f = FUNDOS[codigo]
        ref = FP.referencia_especialidade(con, comp, f["especialidade"], cns=cns)
        local = sum(int(r["receita"]) for r in locais if r["especialidade"] == f["especialidade"])
        memoria, pendencias, campos = [], [], {}
        base = cota = None
        if ref is None:
            pendencias.append(f"Importe o faturamento de {f['especialidade']} do mês (Portal do "
                              "Selo → Relatórios → Faturamento serventias, com o filtro da "
                              "especialidade). Sem ele não há base.")
        else:
            bruto, ferj, oficial = int(ref["bruto"]), int(ref["ferj"]), int(ref["liquido"])
            memoria += [f"Faturamento do Portal do Selo, {f['especialidade']}: {ref['atos']} ato(s), "
                        f"emolumentos R$ {reais(bruto)}, FERJ R$ {reais(ferj)}.",
                        f"Emolumentos do oficial: R$ {reais(bruto)} − R$ {reais(ferj)} = "
                        f"R$ {reais(oficial)}."]
            base = oficial
            if codigo == "FIC_SREI":
                campos = {"Valor total": int(ref["total"]), "Valor oficial": oficial}
            elif codigo == "FIC_RCPN":
                campos = {"Ressarcimento de atos gratuitos e complementação de renda": ressarcido,
                          "Total de emolumentos recebidos pelo oficial": oficial,
                          "Outros emolumentos ou valores recebidos": 0}
                if ressarcido is None:
                    base = None
                    pendencias.append("Informe o ressarcimento do FERC RECEBIDO no mês (Portal do "
                                      "Selo → Gestão FERC → Compensação, pela data do pagamento); "
                                      "zero, se não houve.")
                else:
                    base = oficial + int(ressarcido)
                    memoria.append(f"Ressarcimento recebido no mês: R$ {reais(int(ressarcido))}.")
            else:
                campos = {"Arrecadação bruta de RTD e RCPJ": bruto,
                          "Repasses de RTD e RCPJ": ferj}
            if local != bruto:
                memoria.append(f"No sistema (selos): R$ {reais(local)} — diferença de "
                               f"R$ {reais(bruto - local)} para o Portal.")
            if base is not None:
                cota = _pct(base, f["bp"])
                memoria.append(f"R$ {reais(base)} × {f['bp'] // 100},{f['bp'] % 100:02d}% = "
                               f"R$ {reais(cota)}"
                               + (f" (no boleto, mais R$ {reais(f['tarifa_boleto'])} de tarifa)"
                                  if f["tarifa_boleto"] and cota else "") + ".")
        saida["fundos"][codigo] = {
            "codigo": codigo, "sigla": f["sigla"], "operador": f["operador"],
            "especialidade": f["especialidade"], "tem_base": ref is not None, "base": base,
            "percentual_bp": f["bp"], "cota": cota, "tarifa_boleto": f["tarifa_boleto"],
            "ressarcimento": ressarcido if codigo == "FIC_RCPN" else None,
            # Marca de zero só vale enquanto a base importada for zero.
            "zerado": base == 0 and codigo in (dados.get("zerados") or {}),
            "fonte": f["fonte"], "portal": f["portal"], "campos": campos, "memoria": memoria,
            "pendencias": pendencias, "receita_no_sistema": local,
        }
    return saida


# --------------------------------------------------------------- a cobrança


def _dia_iso(d: str, m: str, a: str) -> str | None:
    try:
        return date(int(a), int(m), int(d)).isoformat()
    except ValueError:
        return None


def ler_texto(texto: str) -> dict:
    """O boleto do operador, pelo texto. Só calcula; recusa o ambíguo.

    O fundo é o que a marca E o CNPJ do cedente dizem juntos; a competência é
    a do texto do operador; valor e vencimento saem da linha digitável
    conferida (os dígitos verificadores), e os dois têm de estar escritos.
    """
    try:
        # CNPJ a CNPJ, e não o texto inteiro sem pontuação: dígitos de dois
        # números vizinhos não podem formar o CNPJ de um operador.
        cnpjs = {DP.digitos(x) for x in re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)}
        achados = [c for c, f in FUNDOS.items()
                   if f["marca"].search(texto) and cnpjs.issuperset(f["documentos_no_boleto"])]
        if len(achados) != 1:
            raise ValueError("fundo")
        codigo = achados[0]
        f = FUNDOS[codigo]
        comps = {f"{a}-{m}" for m, a in f["competencia"].findall(texto) if 1 <= int(m) <= 12}
        if len(comps) != 1:
            raise ValueError("competência")
        linhas = {DP.digitos(x) for x in _LINHA.findall(texto)}
        if len(linhas) != 1:
            raise ValueError("linha digitável")
        linha = linhas.pop()
        lido = DP.ler_codigo_de_barras(linha)
        if lido["tipo"] != DP.BOLETO or not lido["valor_centavos"]:
            raise ValueError("boleto sem valor")
        datas = {x for x in (_dia_iso(*d) for d in _DATA.findall(texto)) if x}
        vencimentos = [v for v in lido["vencimentos"] if v in datas]
        if len(vencimentos) != 1:
            raise ValueError("vencimento")
        valor = int(lido["valor_centavos"])
        if not re.search(rf"(?<![\d.,]){re.escape(reais(valor))}(?!\d)", texto):
            raise ValueError("valor")
        return {"fundo": codigo, "sigla": f["sigla"], "competencia": comps.pop(),
                "valor_centavos": valor, "vencimento": vencimentos[0], "linha": linha,
                "barras": lido["barras"], "beneficiario_nome": f["cedente_nome"],
                "beneficiario_documento": f["cedente_documento"]}
    except (ValueError, DP.DespesaError) as erro:
        raise FicError("Não reconheci o boleto do FIC. Use o PDF original emitido no site "
                       "do operador.") from erro


def ler_pdf(conteudo: bytes) -> dict:
    """O boleto original, em PDF de até 2 MB e poucas páginas."""
    import fitz
    if not conteudo.startswith(b"%PDF") or len(conteudo) > MAX_BYTES:
        raise FicError("Envie o boleto PDF original de até 2 MB.")
    try:
        with fitz.open(stream=conteudo, filetype="pdf") as pdf:
            if pdf.needs_pass or not 1 <= len(pdf) <= MAX_PAGINAS:
                raise FicError("O boleto não pode ter senha nem mais de "
                               f"{MAX_PAGINAS} páginas.")
            texto = "\n".join(p.get_text() for p in pdf)
    except (RuntimeError, ValueError) as erro:
        raise FicError("Não consegui ler o PDF do boleto.") from erro
    return ler_texto(texto)


def _so_letras(texto: Any) -> str:
    sem = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z]", "", sem.upper())


def ler_pix(conteudo: bytes, boleto: dict, *, hoje: date) -> tuple[str | None, str]:
    """O Pix do boleto, se for o do operador e do mesmo valor; e o motivo, se não for.

    Dois Pix, ou Pix de valor diferente, é recusa: não se escolhe destino de
    dinheiro. Pix que se apresenta com outro nome não se usa: paga-se o boleto.
    """
    import despesas_documento
    opcoes = despesas_documento.ler(conteudo, hoje=hoje)["opcoes"]
    codigos = {o["codigo"] for o in opcoes if o["forma"] == DP.PIX_COPIA_E_COLA}
    # O texto do PDF quebra o Pix no meio da linha; o QR traz o mesmo inteiro.
    if len(codigos) > 1:
        raise FicError("O boleto traz mais de um Pix. Use o PDF original do operador.")
    if not codigos:
        return None, "O boleto não traz Pix legível."
    codigo = codigos.pop()
    lido = DP.ler_pix_copia_e_cola(codigo)
    if lido["valor_centavos"] != boleto["valor_centavos"]:
        raise FicError("O valor do Pix difere do valor do boleto. Use o PDF original do operador.")
    esperado = FUNDOS[boleto["fundo"]]["pix_nome"]
    if not esperado or _so_letras(lido["nome"]) != esperado:
        return None, "O Pix não se apresenta com o nome conhecido do operador."
    return codigo, ""


def chave(fundo: str, comp: str) -> str:
    return f"{fundo}:{comp}"


def _fala_da_competencia(descricao: str, comp: str) -> bool:
    # Padrões FIXOS, e a competência se compara: o mês vem da tela, e não se
    # monta expressão regular com ele (CodeQL py/regex-injection). «30/09/2026»
    # é uma data, e não a competência 09/2026.
    lidas = {f"{ano}-{mes}" for mes, ano in _MES_EM_NUMERO.findall(descricao)}
    lidas |= {f"{ano}-{_MESES.index(nome.lower()) + 1:02d}"
              for nome, ano in _MES_POR_EXTENSO.findall(descricao)}
    return comp in lidas


def existente(con, fundo: str, comp: str, *codigos: str) -> dict | None:
    """O cadastro desta cota: o da automação, o do mesmo código ou o feito À MÃO. Só LÊ.

    À mão, é a despesa que fala do fundo e da competência na descrição ou no
    número do documento. Não reconhecê-la faria a cota ser paga duas vezes.
    """
    f = FUNDOS[fundo]
    achados = {}
    codigos_lidos = {c for c in codigos if c}
    for x in banco(con).ler(
            "SELECT id, situacao, categoria, valor, vencimento, forma, codigo, codigo_barras, "
            "chave_origem, origem, descricao, documento_numero FROM dp_despesas "
            "WHERE situacao <> %s AND ((origem = %s AND chave_origem = %s) "
            "OR codigo = ANY(%s) OR codigo_barras = ANY(%s) OR descricao ILIKE %s "
            "OR documento_numero ILIKE %s) ORDER BY id",
            (DP.CANCELADA, ORIGEM_FIC, chave(fundo, comp), list(codigos_lidos),
             list(codigos_lidos), "%FIC%", "%FIC%")):
        texto = f"{x['descricao'] or ''} {x['documento_numero'] or ''}"
        if ((x["origem"] == ORIGEM_FIC and x["chave_origem"] == chave(fundo, comp))
                or codigos_lidos & {x["codigo"], x["codigo_barras"]}
                or (f["apelidos"].search(texto) and _fala_da_competencia(texto, comp))):
            achados[int(x["id"])] = x
    if len(achados) > 1:
        raise FicError(f"Há mais de um cadastro para a cota {f['sigla']} de {comp[5:7]}/{comp[:4]}. "
                       "Confira as despesas.")
    return next(iter(achados.values()), None)


def conferir(con, conteudo: bytes, *, hoje: date) -> dict:
    """O boleto lido, o Pix dele, o cadastro que já existe e o que o sistema espera. Só LÊ."""
    b = ler_pdf(conteudo)
    pix, motivo = ler_pix(conteudo, b, hoje=hoje)
    ja = existente(con, b["fundo"], b["competencia"], b["barras"], b["linha"], pix or "")
    if ja and int(ja["valor"]) != b["valor_centavos"]:
        raise FicError("O boleto difere da despesa já cadastrada para esta cota. Confira "
                       "antes de continuar.")
    try:
        ap = apurar(con, b["competencia"], fundos=(b["fundo"],))["fundos"][b["fundo"]]
    except LD.DiarioError:
        ap = None
    esperado = (ap["cota"] + (ap["tarifa_boleto"] if ap["cota"] else 0)
                if ap and ap["cota"] is not None else None)
    return {**b, "pix": pix, "motivo_pix": motivo, "existente": ja, "apuracao": ap,
            "valor_esperado_centavos": esperado,
            "diferenca_centavos": None if esperado is None else b["valor_centavos"] - esperado}


def importar(con, conteudo: bytes, *, agora: datetime, por: str, pasta: Path,
             usuario_id: int | None) -> dict:
    """Cadastra a cobrança como despesa AGUARDANDO a autorização do oficial. ESCREVE.

    Pelo Pix do boleto, quando é o do operador; senão, pela linha digitável. A
    mesma cota não se cadastra duas vezes, ainda que a primeira tenha sido
    feita à mão: o reenvio só junta o PDF que faltava. Nada autoriza nem paga.
    """
    banco(con).travar("despesas.fic.importar")
    g = conferir(con, conteudo, hoje=agora.date())
    base = {"fundo": g["fundo"], "competencia": g["competencia"], "motivo_pix": g["motivo_pix"]}
    if g["existente"]:
        despesa_id = int(g["existente"]["id"])
        digest = hashlib.sha256(conteudo).hexdigest()
        if not any(a["sha256"] == digest for a in DP.anexos(con, despesa_id)):
            DP.guardar_anexo(con, despesa_id, nome_arquivo=g["fundo"] + ".pdf",
                             conteudo=conteudo, pasta=pasta, usuario_id=usuario_id,
                             agora=agora.isoformat(timespec="seconds"))
        return {**base, "id": despesa_id, "situacao": g["existente"]["situacao"], "novo": False}
    f = FUNDOS[g["fundo"]]
    mes = f"{g['competencia'][5:7]}/{g['competencia'][:4]}"
    numero = DP.cadastrar(
        con, agora=agora, por=por, origem=ORIGEM_FIC,
        chave_origem=chave(g["fundo"], g["competencia"]),
        beneficiario_nome=g["beneficiario_nome"],
        beneficiario_documento=g["beneficiario_documento"],
        valor_centavos=g["valor_centavos"], vencimento=g["vencimento"],
        forma=DP.PIX_COPIA_E_COLA if g["pix"] else DP.BOLETO, codigo=g["pix"] or g["linha"],
        categoria=f["categoria"],
        descricao=(f"Cota do {f['sigla']} ({f['operador']}) — competência {mes} — "
                   f"emolumentos percebidos no mês (CNN, art. 218, § 2º)"),
        documento_especie=f"Boleto do {f['operador']}", documento_numero=f"{f['sigla']} {mes}",
        valor_esperado_centavos=g["valor_esperado_centavos"],
        anexo=(f"{g['competencia']}_{g['fundo']}.pdf", conteudo), pasta_anexos=pasta,
        usuario_id=usuario_id)
    d = DP.despesa(con, numero)
    if d["situacao"] != DP.AGUARDANDO:  # pragma: no cover - guarda da regra da casa
        raise FicError("A cota do FIC nasceu fora de «aguardando a autorização». Pare.")
    return {**base, "id": numero, "situacao": d["situacao"], "novo": True}


# ------------------------------------------------------------- o aviso


def situacao(con, comp: str, *, fundos: tuple[str, ...] | None = None) -> list[dict]:
    """Por fundo: a apuração e o cadastro que já existe. Só LÊ."""
    ap = apurar(con, comp, fundos=fundos)
    return [{**a, "despesa": existente(con, codigo, ap["competencia"])}
            for codigo, a in ap["fundos"].items()]
