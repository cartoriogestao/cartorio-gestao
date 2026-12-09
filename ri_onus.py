"""Quais atos da matricula entram na certidao de onus.

O DEFEITO QUE ISTO CONSERTA — revisao RI de 24/09/2026 (P1). `contexto_ficha`
so olhava `tipo == "AV"`: hipoteca (Lei 6.015, art. 167, I, 2), servidao
(I, 6), usufruto (I, 7), alienacao fiduciaria (I, 35), compromisso de compra e
venda, cedulas e citacoes de acoes reais sao lavrados como REGISTRO, e ficavam
de fora. A certidao podia dizer «NADA CONSTA» sobre imovel gravado.

A REGRA, NESTA ORDEM
    1. ato cancelado nao entra (o cancelamento ja e averbacao propria);
    2. natureza estruturada (`ri_naturezas`, codigo SAUIN) decide primeiro:
       se e onus, entra; qualquer outra natureza reconhecida (compra e venda,
       cancelamento, construcao...) nao entra;
    3. sem natureza reconhecida, palavra-chave — e o ato sai marcado para
       conferencia humana (`conferir=True`).

A PALAVRA-CHAVE DO REGISTRO OLHA SO O TITULO DO ATO. O teor de uma compra e
venda diz «livre e desembaracado de quaisquer onus, hipotecas...»: procurar
no teor inteiro poria toda transmissao na certidao de onus. O R da casa comeca
por «R-3/1.234 - HIPOTECA...», e e a primeira frase depois do rotulo que
nomeia o ato. A averbacao
mantem a busca larga que ja tinha — melhor apontar um ato a mais para
conferencia do que emitir «nada consta» sobre imovel gravado.
"""
from __future__ import annotations

import re
import unicodedata

from ri_naturezas import NATUREZAS, POR_NOME

# Codigos SAUIN que constituem onus, gravame, restricao ou constricao sobre o
# imovel (Lei 6.015, art. 167, I e II; Lei 13.097/2015, art. 54; TJMA 558).
CODIGOS_DE_ONUS: frozenset[int] = frozenset({
    0,    # Bem de Familia
    1,    # Hipoteca
    2,    # Alienacao Fiduciaria
    3,    # Penhor
    4,    # Penhora
    5,    # Arresto
    6,    # Sequestro
    7,    # Servidao
    8,    # Usufruto
    9,    # Contrato de Locacao (vigencia/preferencia)
    10,   # Rendas sobre imoveis
    11,   # Compromisso de Compra e Venda
    12,   # Cessao de Promessa de Compra e Venda
    13,   # Enfiteuse
    14,   # Anticrese
    16, 17, 18, 19, 20,  # Cedulas de credito (rural, industrial, bancaria...)
    21,   # Contratos de Penhor Rural
    22,   # Debentures
    30,   # Citacoes de Acoes Reais ou Pessoais Reipersecutorias
    42,   # Imissao Provisoria na Posse
    44,   # Direito de Superficie
    45,   # Concessao de Direito Real de Uso
    53,   # Doacao do Usufruto
    72,   # Patrimonio de Afetacao
    75, 76, 77,  # Clausulas de impenhorabilidade/inalienabilidade/incomunic.
    95, 96,      # Caucao / caucao locaticia
    97,   # Cessao Fiduciaria
    99,   # Fideicomisso
    100,  # Premonitoria
    101,  # Ajuizamento de Execucao
    103,  # Rerratificacao de mutuo com pacto adjeto de hipoteca
    104,  # Averbacao do Contrato de Locacao
    115,  # Indisponibilidade de Bens
    117,  # Bloqueio de Imovel
    118,  # Mora
    123,  # Arrolamento de Bens
    125,  # Interdicao
})

# «Outro» e «Nao se aplica» nao dizem nada: caem na palavra-chave.
CODIGOS_SEM_SENTIDO: frozenset[int] = frozenset({126, 127})

# Termos sem acento e em maiusculas — o texto e normalizado antes.
_TERMOS_COMUNS = (
    "HIPOTEC", "PENHOR", "PENHORA", "ARREST", "SEQUESTR", "INDISPON",
    "USUFRUT", "FIDUCI", "SERVIDA", "ANTICRESE", "ENFITEUSE", "CEDULA",
    "BEM DE FAMILIA", "ARROLAMENTO", "CITACAO", "PREMONIT",
    "AJUIZAMENTO DE EXECUCAO", "BLOQUEIO", "CAUCAO", "FIDEICOMISSO",
    "COMPROMISSO DE COMPRA", "PROMESSA DE COMPRA", "SUPERFICIE",
    "INALIENAB", "IMPENHORAB", "INCOMUNICAB", "LOCACAO",
)

# Termos largos que so valem na averbacao: no registro aparecem em quase toda
# transmissao («livre de onus», «alienante», «clausula»).
_TERMOS_SO_DA_AVERBACAO = (
    "ALIENA", "ONUS", "SERVID", "RESERVA", "CLAUSUL", "GRAVAM", "RESOLUTIV",
)

_ROTULO = re.compile(r"^\s*(?:R|AV)\s*[-.]?\s*\d+\s*(?:/\s*[\d.]+)?\s*[-–—:]*\s*",
                     re.I)


def _sem_acento(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto or "")
                   if unicodedata.category(c) != "Mn").upper()


def _titulo_do_registro(teor: str) -> str:
    """«R-3/1.234 - HIPOTECA DE 1º GRAU. O imovel...» -> «HIPOTECA DE 1º GRAU»."""
    texto = re.sub(r"<[^<>]+>", " ", teor or "")[:600]
    texto = _ROTULO.sub("", texto, count=1)
    return re.split(r"[.:;\n]", texto, maxsplit=1)[0][:160]


def _campo(ato, chave):
    try:
        return ato[chave]
    except (KeyError, IndexError):
        return None


def codigo_da_natureza(natureza_titulo) -> int | None:
    """Codigo SAUIN pelo nome gravado no ato; None se nao reconhecido."""
    nome = (natureza_titulo or "").strip().lower()
    if not nome:
        return None
    item = POR_NOME.get(nome)
    if item:
        return item[0]
    alvo = _sem_acento(nome)
    for c, _t, n, _op in NATUREZAS:
        if _sem_acento(n) == alvo:
            return c
    return None


def classificar(ato) -> dict | None:
    """Devolve `{"criterio", "conferir"}` quando o ato e onus vigente."""
    if _campo(ato, "cancelado"):
        return None
    codigo = codigo_da_natureza(_campo(ato, "natureza_titulo"))
    if codigo is not None and codigo not in CODIGOS_SEM_SENTIDO:
        if codigo in CODIGOS_DE_ONUS:
            return {"criterio": "natureza", "conferir": False}
        return None

    tipo = (_campo(ato, "tipo") or "").upper()
    natureza = _campo(ato, "natureza_titulo") or ""
    teor = _campo(ato, "teor") or ""
    # A AVERBAÇÃO QUE CANCELA, BAIXA OU EXTINGUE NÃO É ÔNUS (ensaio de atos do RI, 03/11/2026,
    # defeito 2; baixa no acervo, 20/11/2026): a «Extinção de usufruto» entrava pela palavra
    # «usufruto» do teor. Ela tira um ônus; não é um.
    nat = _sem_acento(natureza)
    if tipo == "AV" and any(p in nat for p in ("CANCELAMENTO", "EXTINCAO", "BAIXA", "QUITACAO")):
        return None
    # O ÔNUS TRANSPORTADO DA MATRÍCULA DE ORIGEM É ÔNUS DESTA (LRP art. 230; modelo AV-TRANSPORTE-ONUS,
    # decisão do oficial, 03/11/2026, «e2»): a certidão de ônus da matrícula nova o traz.
    if tipo == "AV" and "TRANSPORTE DE ONUS" in nat:
        return {"criterio": "natureza", "conferir": False}
    if tipo == "R":
        alvo = _sem_acento(natureza + " " + _titulo_do_registro(teor))
        termos = _TERMOS_COMUNS
    else:
        # Teor inteiro: o R-04 cancelado pode estar no fim da frase («… e R-04/1197»),
        # e a janela antiga cortava a citação antes de a palavra-chave decidir.
        alvo = _sem_acento(natureza + " " + teor)
        termos = _TERMOS_COMUNS + _TERMOS_SO_DA_AVERBACAO
    if any(t in alvo for t in termos):
        return {"criterio": "palavra-chave", "conferir": True}
    return None


def onus_vigentes(atos, rotulo=None) -> list[dict]:
    """Os atos (R e AV) que a certidao de onus tem de listar.

    `rotulo(ato)` opcional monta o rotulo impresso («R-03/1.234»).
    """
    saida = []
    for a in atos:
        achado = classificar(a)
        if not achado:
            continue
        linha = dict(a) | achado
        if rotulo is not None:
            linha["rotulo"] = rotulo(a)
        saida.append(linha)
    return saida


# ============================================================ os ônus que IMPEDEM o ato
#
# C004, 06/12/2026 — a régua acima diz o que é ônus (para a certidão); estas dizem quais ônus
# IMPEDEM dois atos que o Código de Normas do TJMA nomeia. Só leem. A lavratura do RI
# (`ri_web.ri_lavrar_ato`) chama `conferir_onus_impeditivo` antes de gastar número.
#
# O que se reconhece é o que o sistema guarda: a NATUREZA do ato (código de `ri_naturezas` ou o
# texto) e, para dizer se a hipoteca é do SFH e se a penhora é da Fazenda Nacional, o texto da
# natureza e do teor. Ônus escrito só dentro do teor de outro ato (a cláusula de
# inalienabilidade dentro do R da doação) não tem natureza própria: vira AVISO, não trava.


def _texto_do_ato(ato) -> str:
    return _sem_acento(re.sub(r"<[^<>]+>", " ", f"{_campo(ato, 'natureza_titulo') or ''} "
                                                f"{_campo(ato, 'teor') or ''}"))


def _natureza(ato) -> str:
    return _sem_acento(_campo(ato, "natureza_titulo") or "")


_QUE_CANCELA = ("CANCEL", "EXTINC", "BAIXA", "QUITAC", "DESIST")


def _de_pe(ato) -> bool:
    """Ônus vigente e não é o ato que cancela, baixa ou extingue outro."""
    if classificar(ato) is None:
        return False
    return not any(p in _natureza(ato) for p in _QUE_CANCELA)


def _penhora(ato) -> bool:
    return codigo_da_natureza(_campo(ato, "natureza_titulo")) == 4 or "PENHORA" in _natureza(ato)


def _hipoteca(ato) -> bool:
    return (codigo_da_natureza(_campo(ato, "natureza_titulo")) in (1, 20, 103)
            or "HIPOTEC" in _natureza(ato))


_SFH = re.compile(r"\bSFH\b|SISTEMA FINANCEIRO D[AE] HABITACAO")
_FAZENDA_NACIONAL = re.compile(r"FAZENDA NACIONAL|\bPGFN\b|PROCURADORIA[- ]GERAL DA FAZENDA|UNIAO FEDERAL")


def e_adjudicacao_compulsoria_extrajudicial(natureza_titulo, teor: str = "") -> bool:
    """O ato é o registro da adjudicação compulsória EXTRAJUDICIAL (LRP, art. 216-B)? Só calcula.

    Pela natureza («Adjudicação Compulsória Extrajudicial») ou, quando a natureza é a genérica
    «Adjudicação», pelo teor que diz «ata notarial de adjudicação compulsória». A JUDICIAL (carta
    de adjudicação, sentença) não é: segue a régua do ato judicial (decisão do oficial, 03/11/2026).
    """
    nat = _sem_acento(natureza_titulo or "")
    if "CANCEL" in nat or "ADJUDIC" not in nat:
        return False
    if "COMPULS" in nat and "EXTRAJUD" in nat:
        return True
    texto = _sem_acento(re.sub(r"<[^<>]+>", " ", teor or ""))
    return "ATA NOTARIAL DE ADJUDICACAO COMPULSORIA" in texto


def e_incorporacao_imobiliaria(natureza_titulo) -> bool:
    """O ato é o registro da incorporação imobiliária (Lei 4.591/1964)? Só calcula.

    «Incorporação de Bens» (código 26, a integralização de capital) não é.
    """
    codigo = codigo_da_natureza(natureza_titulo)
    if codigo is not None:
        return codigo == 23
    nat = _sem_acento(natureza_titulo or "")
    if any(p in nat for p in ("CANCEL", "DESIST", "AFETACAO")):
        return False
    return "INCORPORA" in nat and ("CONDOMIN" in nat or "IMOBILIAR" in nat)


def impedimentos_da_adjudicacao_compulsoria(atos) -> dict:
    """Art. 713 do Código TJMA: o que impede a adjudicação compulsória, e o que só se confere.

    «Impedem a lavratura da ata notarial de adjudicação compulsória: I - cláusula de
    inalienabilidade; II - registro de bem de família voluntário; III - hipoteca do SFH (LRP,
    art. 292); IV - penhora da Fazenda Nacional (Lei 8.212/1991, art. 53, § 1º).» Sem a ata não
    há título, e o registro não se lavra. O art. 712 diz o que NÃO impede: hipoteca fora do SFH,
    ações, penhora, arresto e sequestro. Só calcula.

    Devolve `{"impedem": [(ato, motivo)], "conferir": [(ato, motivo)]}`.
    """
    impedem, conferir = [], []
    for a in atos:
        if _campo(a, "cancelado") or any(p in _natureza(a) for p in _QUE_CANCELA):
            continue
        if classificar(a) is None:
            # Ato que não é ônus pela natureza (a doação): a cláusula dentro do teor só se confere.
            if "INALIENAB" in _texto_do_ato(a):
                conferir.append((a, "o teor fala em inalienabilidade (art. 713, I): confira se a "
                                    "cláusula está de pé"))
            continue
        nat, texto = _natureza(a), _texto_do_ato(a)
        if "INALIENAB" in nat:
            impedem.append((a, "cláusula de inalienabilidade (art. 713, I)"))
        elif "BEM DE FAMILIA" in nat:
            impedem.append((a, "bem de família voluntário registrado (art. 713, II)"))
        elif _hipoteca(a):
            if _SFH.search(texto):
                impedem.append((a, "hipoteca do Sistema Financeiro da Habitação (art. 713, III)"))
            else:
                conferir.append((a, "hipoteca: só impede se for do SFH (arts. 712, I, e 713, III)"))
        elif _penhora(a):
            if _FAZENDA_NACIONAL.search(texto):
                impedem.append((a, "penhora da Fazenda Nacional (art. 713, IV)"))
            else:
                conferir.append((a, "penhora: só impede se for da Fazenda Nacional (arts. 712, III, "
                                    "e 713, IV)"))
    return {"impedem": impedem, "conferir": conferir}


def impedimentos_da_incorporacao(atos) -> list:
    """Art. 643 do Código TJMA: os ônus que impedem o registro da incorporação. Só calcula.

    «Será recusado o registro da incorporação, quando houver ônus impeditivo da construção ou
    da alienação, inclusive, no caso de penhora.» Trava-se o que o artigo nomeia e o que impede
    a alienação por definição: a penhora, a cláusula de inalienabilidade e a indisponibilidade.
    Arresto, sequestro e o ônus que impede a construção (servidão non aedificandi, por exemplo)
    ficam com o oficial: o artigo não os nomeia e a natureza não basta para dizer.
    """
    saida = []
    for a in atos:
        if not _de_pe(a):
            continue
        nat = _natureza(a)
        if _penhora(a):
            saida.append((a, "penhora"))
        elif "INALIENAB" in nat:
            saida.append((a, "cláusula de inalienabilidade"))
        elif "INDISPONIB" in nat:
            saida.append((a, "indisponibilidade"))
    return saida


def conferir_onus_impeditivo(con, matricula_id: int, natureza_titulo, teor: str = "") -> dict | None:
    """O que a lavratura faz diante dos ônus da matrícula que impedem o ato. Só LÊ.

    `{"barra": True|False, "mensagem"}`, ou None quando o ato não é um dos que a norma trava
    (adjudicação compulsória extrajudicial, art. 713; incorporação, art. 643) ou nada consta.
    """
    from bd_nativo import banco
    from ri_odt import rotulo_ato
    adjudicacao = e_adjudicacao_compulsoria_extrajudicial(natureza_titulo, teor)
    incorporacao = not adjudicacao and e_incorporacao_imobiliaria(natureza_titulo)
    if not (adjudicacao or incorporacao):
        return None
    bd = banco(con)
    m = bd.um("SELECT numero FROM ri_matriculas WHERE id = %s", (int(matricula_id),))
    atos = [dict(a) for a in bd.ler(
        "SELECT * FROM ri_atos WHERE matricula_id = %s ORDER BY numero, id", (int(matricula_id),))]

    def _lista(pares):
        return "; ".join(f"{rotulo_ato(a['tipo'], a['numero'], (m or {}).get('numero'))} — {motivo}"
                         for a, motivo in pares)

    if incorporacao:
        impedem = impedimentos_da_incorporacao(atos)
        if not impedem:
            return None
        return {"barra": True, "mensagem": (
            f"O registro da incorporação se recusa: a matrícula tem ônus impeditivo da alienação "
            f"({_lista(impedem)}). Código TJMA, art. 643: «será recusado o registro da "
            f"incorporação, quando houver ônus impeditivo da construção ou da alienação, inclusive, "
            f"no caso de penhora». Só se registra depois do cancelamento averbado.")}
    achado = impedimentos_da_adjudicacao_compulsoria(atos)
    if achado["impedem"]:
        return {"barra": True, "mensagem": (
            f"A adjudicação compulsória extrajudicial não se registra: a matrícula tem "
            f"{_lista(achado['impedem'])}. O Código TJMA, art. 713, diz que esses ônus impedem a "
            f"lavratura da ata notarial de adjudicação compulsória — sem ela não há título. O "
            f"pedido se indefere, ou espera o cancelamento averbado.")}
    if achado["conferir"]:
        return {"barra": False, "mensagem": (
            f"Adjudicação compulsória extrajudicial: confira {_lista(achado['conferir'])}. Inalienabilidade, "
            f"bem de família voluntário, hipoteca do SFH e penhora da Fazenda Nacional impedem "
            f"(Código TJMA, art. 713); os demais ônus, não (art. 712).")}
    return None
