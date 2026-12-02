"""RCPN — a PESQUISA AMPLA dos assentos. Só LÊ.

O QUE O BALCÃO PRECISAVA (pedido de 04/11/2026)
    «localizar registros por relação no número do livro, por número de livro e
    folha, pelo nome dos pais, do declarante — ser mais fácil encontrar
    assentos numa busca ampla».

    A lista de `/rcpn` só procurava no NOME DO REGISTRADO e na MATRÍCULA. Quem
    chega com «a certidão do filho da Maria das Graças» ou «o livro A-3, folha
    45» não achava nada, porque a mãe mora em `rc_pessoas` e o livro e a folha
    moram no ato de REGISTRO (ou na matrícula, no acervo).

DUAS PORTAS NA MESMA TELA
    1. **Um campo só, de texto livre** (`q`), que entende o que se digita:
         `maria das gracas`        nome de QUALQUER pessoa do assento
         `A-3/45`  ou  `A-3/45/120` livro / folha / termo
         `livro 3 folha 45`        o mesmo, por extenso (`fl`, `fls`, `nº`...)
         `C-5`                     o livro inteiro — a RELAÇÃO do livro
         `1985`                    termo, folha, livro ou ano
         `000000 01 55 1997 ...`   a matrícula, com ou sem espaços
       E combina: `maria A-3` é «alguém chamado Maria no livro A-3».
    2. **Campos separados**, para quando se sabe o que é cada coisa: nome do
       registrado/partes, filiação (pais), declarante, qualquer pessoa, livro,
       folha, termo, matrícula, espécie, ano e situação.

O LIVRO E A FOLHA SAEM DA REGRA DA CERTIDÃO, E NÃO DE UMA CÓPIA
    `rc_certidao.lugar_das_colunas` é a conta que imprime «Livro A-3, folha
    45» na certidão. A busca a importa: se as duas divergissem, a tela acharia
    um livro e a certidão diria outro.

    O LIVRO SE COMPARA PELA LETRA E PELO NÚMERO, e não pelo texto: o acervo
    escreve `A-24` no nascimento e só `5` no óbito (`ibge_geracao`). Quem
    digita `C5`, `C-05` ou `c 5` quer o mesmo livro; a letra que falta no
    guardado vem da SÉRIE do assento (`RC_C` → C).

O NOME SE COMPARA NA FORMA DA CASA (`normalizar_nome` / `nome_da_casa()`)
    Sem acento e sem caixa — a lição da lista de fraudes, que deixou de achar
    metade das pessoas quando a normalização foi copiada em vez de importada.

QUALQUER NOME QUE A PESSOA JÁ TEVE (RC009, 02/12/2026)
    Pedido do titular: «preciso que a busca pegue tudo». A conferência de um
    divórcio só achou o nascimento pelo nome de solteira, porque o de casada
    morava só na anotação; outra achou um prenome trocado por correção direta
    no banco. O campo livre e o campo «nome» passam a achar também por:
      1. `rc_pessoas.nome_pos` — o nome após o casamento;
      2. o teor das AVERBAÇÕES, ANOTAÇÕES e RETIFICAÇÕES (`rc_atos`);
      3. os nomes guardados no `dados_json` e, só no campo livre, o teor do
         próprio assento (que cita pais, testemunhas e quem assinou) — salvo
         o nome que vem depois de uma frase de troca de nome («passará a
         assinar-se …»), que vale também no campo «nome»;
      4. o nome que uma correção sobrescreveu, que só ficou na auditoria
         (`audit_logs.details`: `nome_antes`, `de`, `nomes_antes`).
    A linha diz POR ONDE achou («Averbação de 12/03/2019: …»): o nome no texto
    de uma averbação pode ser de outra pessoa (o cônjuge), e o balcão precisa
    ver de onde ele veio.

    NO TEXTO, AS PALAVRAS VÊM NA ORDEM E PERTO UMA DA OUTRA. Nome em cadastro
    se compara palavra por palavra, em qualquer ordem; no teor isso acharia
    «maria» na filiação e «silva» na assinatura do escrevente. No texto, cada
    palavra começa uma palavra do teor, na ordem digitada, com até
    `FOLGA_NO_TEXTO` palavras no meio («maria silva» acha «MARIA DO SOCORRO DA
    SILVA») e sem vírgula ou ponto entre elas.

    CONSULTA DIRETA, SEM TABELA DE NOMES. Medido na réplica (02/12/2026, 22,5
    mil assentos): o teor dos assentos (27 MB) se varre por expressão regular
    com as variantes acentuadas em ~0,1 s, e o dos atos (2 MB) em ~0,01 s; a
    auditoria filtrada pela ação, em ~0,01 s. Uma tabela de nomes precisaria
    ser alimentada em cada caminho que grava — lavratura, averbação, anotação
    da CRC, carga do acervo, correção — e as correções DIRETAS NO BANCO, que
    são justamente o caso da RC008, passariam por fora dela. Só o `dados_json`
    (80 MB) pedia ajuda: ganhou um índice parcial, que o próprio PostgreSQL
    mantém (`rc_schema.INDICE_NOMES_NO_DADOS_JSON`; 0,2 s -> 0,3 ms).
    A pesquisa inteira, medida na réplica: nome no campo livre de 0,1-0,2 s
    para 0,25-0,4 s (o teor dos assentos é a maior parte); no campo «nome»,
    de 0,07 para 0,12 s; livro, folha, número e filiação, sem mudança. A
    frase de troca de nome no teor (campo «nome») custa ~0,015 s pelo índice
    parcial do verbo do nome (`rc_schema.INDICE_TEOR_COM_VERBO_DO_NOME`); sem
    ele, varrer o teor com a frase custava ~0,27 s.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

import json

import rc_certidao as CE
from bd_nativo import banco
from pt_schema import normalizar_nome
from rc_schema import (CHAVES_DE_NOME_NO_DADOS_JSON, NOMES_NO_DADOS_JSON_SQL,
                       TEOR_COM_VERBO_DO_NOME_SQL, VERBOS_DO_NOME)

# ------------------------------------------------------------ os papéis

#: Quem É o assento: o registrado, o falecido, os nubentes, os companheiros.
PAPEIS_TITULARES = ("REGISTRADO", "FALECIDO", "NUBENTE1", "NUBENTE2",
                    "COMPANHEIRO1", "COMPANHEIRO2")
#: A filiação — do registrado, de cada nubente e de cada companheiro.
PAPEIS_DOS_PAIS = ("PAI", "MAE",
                   "PAI_NUBENTE1", "MAE_NUBENTE1",
                   "PAI_NUBENTE2", "MAE_NUBENTE2",
                   "PAI_COMPANHEIRO1", "MAE_COMPANHEIRO1",
                   "PAI_COMPANHEIRO2", "MAE_COMPANHEIRO2")
#: Quem declarou. No Livro E não há declarante: quem promove é o REQUERENTE.
PAPEIS_DO_DECLARANTE = ("DECLARANTE", "REQUERENTE")

ROTULO_CURTO = {
    "REGISTRADO": "Registrado", "FALECIDO": "Falecido",
    "NUBENTE1": "Nubente", "NUBENTE2": "Nubente",
    "COMPANHEIRO1": "Companheiro(a)", "COMPANHEIRO2": "Companheiro(a)",
    "MAE": "Mãe", "PAI": "Pai",
    "MAE_NUBENTE1": "Mãe do nubente", "PAI_NUBENTE1": "Pai do nubente",
    "MAE_NUBENTE2": "Mãe do nubente", "PAI_NUBENTE2": "Pai do nubente",
    "MAE_COMPANHEIRO1": "Mãe do companheiro", "PAI_COMPANHEIRO1": "Pai do companheiro",
    "MAE_COMPANHEIRO2": "Mãe do companheiro", "PAI_COMPANHEIRO2": "Pai do companheiro",
    "AVO_PATERNO": "Avô paterno", "AVO_PATERNA": "Avó paterna",
    "AVO_MATERNO": "Avô materno", "AVO_MATERNA": "Avó materna",
    "DECLARANTE": "Declarante", "REQUERENTE": "Requerente",
    "TESTEMUNHA": "Testemunha", "TESTEMUNHA2": "Testemunha",
    "TUTOR": "Tutor(a)", "CURADOR": "Curador(a)",
    # só da auditoria: correção de avô sem o papel exato, e pessoa já retirada
    "AVO": "Avô ou avó", "PESSOA": "Pessoa do assento",
}

#: As espécies que o filtro oferece, com o nome que o balcão lê.
ESPECIES = {
    "NASCIMENTO": "Nascimento", "CASAMENTO": "Casamento",
    "CASAMENTO_RELIGIOSO": "Casamento religioso", "OBITO": "Óbito",
    "NATIMORTO": "Natimorto", "PROCLAMAS": "Proclamas",
    "EMANCIPACAO": "Emancipação", "INTERDICAO": "Interdição",
    "AUSENCIA": "Ausência", "TUTELA": "Tutela",
    "UNIAO_ESTAVEL": "União estável",
    "OPCAO_NACIONALIDADE": "Opção de nacionalidade", "OUTRO": "Outro",
}

#: A letra do livro quando o guardado não a tem (o óbito do acervo é só `5`).
LETRA_DA_ESPECIE = {
    "NASCIMENTO": "A", "CASAMENTO": "B", "CASAMENTO_RELIGIOSO": "B",
    "OBITO": "C", "NATIMORTO": "C", "PROCLAMAS": "D",
    "EMANCIPACAO": "E", "INTERDICAO": "E", "AUSENCIA": "E", "TUTELA": "E",
    "UNIAO_ESTAVEL": "E", "OPCAO_NACIONALIDADE": "E",
}

ORDENS = {
    "relevancia": "Mais parecidos primeiro",
    "livro": "Livro, folha e termo",
    "nome": "Nome",
    "data": "Data do registro (mais novos primeiro)",
}

POR_PAGINA = 50

#: Palavras que não ajudam a achar nome: «maria de jesus» e «maria jesus»
#: devem achar a mesma pessoa.
PALAVRAS_VAZIAS = {"de", "da", "do", "das", "dos", "e", "d"}

_KW_LIVRO = {"livro", "liv", "lv", "l", "lo", "lvo"}
_KW_FOLHA = {"folha", "folhas", "fls", "fl", "f", "fol"}
_KW_TERMO = {"termo", "t", "registro", "reg", "n", "no", "numero", "num",
             "nro", "assento", "ordem"}
_KW_MATRICULA = {"matricula", "mat"}

_RE_LIVRO = re.compile(r"^[a-e]-?\d{1,5}$")
_RE_BARRA = re.compile(
    r"^(?P<livro>[a-e]?-?\d{1,5})/(?P<folha>\d{1,4}v?)(?:/(?P<termo>\d{1,7}))?$")
_RE_FOLHA = re.compile(r"^\d{1,4}v?$")
_RE_ANO = re.compile(r"(1[89]\d\d|20\d\d)")


class BuscaError(ValueError):
    """Filtro que não se entende, com a frase pronta para a tela."""


# ------------------------------------------------------- formas comparáveis


def _sem_acento(texto: str) -> str:
    t = unicodedata.normalize("NFD", str(texto or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _inteiro(valor: Any) -> int | None:
    digitos = "".join(c for c in str(valor if valor is not None else "")
                      if c.isdigit())
    return int(digitos) if digitos else None


def letra_da_serie(serie: Any, especie: Any = None) -> str:
    """`RC_A` -> `A`. Sem série de uma letra, a da espécie. Só calcula."""
    m = re.match(r"^RC_([A-E])$", str(serie or "").strip().upper())
    if m:
        return m.group(1)
    return LETRA_DA_ESPECIE.get(str(especie or "").strip().upper(), "")


def livro_comparavel(texto: Any, letra_padrao: str = "") -> tuple[str, int | None] | None:
    """`A-24`, `a24`, `LIVRO A-024` -> `('A', 24)`; `5` + C -> `('C', 5)`.

    Devolve None quando não há nem letra nem número. Só calcula.
    """
    s = _sem_acento(texto).upper()
    s = re.sub(r"\bLIVRO\b|\bLV\b|\bL\.", " ", s)
    letras = re.findall(r"[A-Z]+", s)
    numeros = re.findall(r"\d+", s)
    letra = letras[0] if letras else ""
    if len(letra) > 1:          # «AUX», «LIVRO» já saiu — fica a primeira
        letra = letra[0]
    numero = int(numeros[0]) if numeros else None
    if not letra and numero is None:
        return None
    return (letra or letra_padrao or "", numero)


def livro_casa(procurado: Any, guardado: Any, letra_padrao: str = "") -> bool:
    """O livro procurado é o guardado? Letra só conta se foi digitada."""
    p = livro_comparavel(procurado)
    g = livro_comparavel(guardado, letra_padrao)
    if not p or not g:
        return False
    letra_p, num_p = p
    letra_g, num_g = g
    if num_p is not None and num_p != num_g:
        return False
    if letra_p and letra_p != letra_g:
        return False
    return num_p is not None or bool(letra_p)


def folha_casa(procurada: Any, guardada: Any) -> bool:
    """`45` acha `45` e `45v`; `45v` acha só o verso."""
    p = _sem_acento(procurada).replace(" ", "")
    g = _sem_acento(guardada).replace(" ", "")
    num_p, num_g = _inteiro(p), _inteiro(g)
    if num_p is None or num_g is None or num_p != num_g:
        return False
    if p.endswith("v"):
        return "v" in g
    return True


def termo_casa(procurado: Any, guardado: Any) -> bool:
    p, g = _inteiro(procurado), _inteiro(guardado)
    return p is not None and p == g


def anos_do_assento(*datas: Any) -> set[int]:
    """Os anos que as datas citam (`1997-03-11`, `11/03/1997`). Só calcula."""
    saida: set[int] = set()
    for d in datas:
        for a in _RE_ANO.findall(str(d or "")):
            saida.add(int(a))
    return saida


def palavras_do_nome(texto: Any) -> list[str]:
    """As palavras de um nome na forma da casa, sem as que não ajudam."""
    n = normalizar_nome(texto) or ""
    return [p for p in n.split() if p and p not in PALAVRAS_VAZIAS and len(p) > 1]


# --------------------------------------------------- o campo de texto livre


def interpretar(q: Any) -> dict:
    """O que o campo único quis dizer. Só calcula.

    Devolve `livro`, `folha`, `termo`, `matricula` (texto ou None), `numeros`
    (números soltos: termo, folha, livro ou ano), `palavras` (de nome) e
    `entendido` — a frase que a tela mostra, para o balcão ver como a busca
    leu o que ele digitou.
    """
    saida: dict[str, Any] = {"livro": None, "folha": None, "termo": None,
                             "matricula": None, "numeros": [], "palavras": [],
                             "entendido": []}
    texto = str(q or "").strip()
    if not texto:
        return saida
    digitos = "".join(c for c in texto if c.isdigit())
    # A MATRÍCULA COM ESPAÇOS (como sai impressa) é um número só.
    if re.fullmatch(r"[\d\s.\-]+", texto) and len(digitos) >= 10:
        saida["matricula"] = digitos
        saida["entendido"].append(f"matrícula {digitos}")
        return saida

    t = _sem_acento(texto).replace("º", "o").replace("°", "o")
    t = re.sub(r"\s*/\s*", "/", t)                 # «A-3 / 45» -> «A-3/45»
    t = re.sub(r"\b([a-e])\s*-\s*(?=\d)", r"\1-", t)   # «A - 3» -> «A-3»
    # «livro A 3» -> «livro A-3» (só depois da palavra «livro»: solto, o «e»
    # de «maria e 45» é conjunção, e não o Livro E).
    t = re.sub(r"\b(livro|liv|lv)\s+([a-e])\s+(?=\d)", r"\1 \2-", t)
    # «fl.45», «fls:45», «nº45», «livroA3» -> palavra-chave e valor separados.
    t = re.sub(r"\b(livro|folhas?|fls?|termo|reg|no)[\.:]*(?=[a-e]?-?\d)",
               r"\1 ", t)
    pedacos = [p.strip(".,;:") for p in t.split()]
    pedacos = [p for p in pedacos if p]

    def guarda(chave: str, valor: str) -> None:
        if saida[chave] is None:
            saida[chave] = valor

    i = 0
    while i < len(pedacos):
        p = pedacos[i]
        prox = pedacos[i + 1] if i + 1 < len(pedacos) else ""
        if p in _KW_LIVRO and prox and (_RE_LIVRO.match(prox) or prox.isdigit()
                                        or re.fullmatch(r"[a-e]", prox)):
            guarda("livro", prox.upper())
            i += 2
            continue
        if p in _KW_FOLHA and _RE_FOLHA.match(prox or ""):
            guarda("folha", prox)
            i += 2
            continue
        if p in _KW_TERMO and (prox or "").isdigit():
            guarda("termo", prox)
            i += 2
            continue
        if p in _KW_MATRICULA and prox:
            junto = "".join(c for c in "".join(pedacos[i + 1:]) if c.isdigit())
            if junto:
                saida["matricula"] = junto
                break
        m = _RE_BARRA.match(p)
        if m:
            guarda("livro", m.group("livro").upper())
            guarda("folha", m.group("folha"))
            if m.group("termo"):
                guarda("termo", m.group("termo"))
            i += 1
            continue
        if _RE_LIVRO.match(p):
            guarda("livro", p.upper())
            i += 1
            continue
        if p.isdigit():
            if len(p) >= 10:
                saida["matricula"] = p
            else:
                saida["numeros"].append(int(p))
            i += 1
            continue
        if p in (_KW_LIVRO | _KW_FOLHA | _KW_TERMO | _KW_MATRICULA):
            i += 1                                   # palavra-chave sem valor
            continue
        saida["palavras"].extend(palavras_do_nome(p))
        i += 1

    e = saida["entendido"]
    if saida["livro"]:
        e.append(f"livro {saida['livro']}")
    if saida["folha"]:
        e.append(f"folha {saida['folha']}")
    if saida["termo"]:
        e.append(f"termo {saida['termo']}")
    if saida["matricula"]:
        e.append(f"matrícula {saida['matricula']}")
    for n in saida["numeros"]:
        e.append(f"o número {n} (termo, folha, livro ou ano)")
    if saida["palavras"]:
        e.append("nome com «" + " ".join(saida["palavras"]) + "» "
                 "(registrado, pais, declarante ou qualquer pessoa do assento, "
                 "também nos nomes antigos e no texto das averbações)")
    return saida


# ------------------------------------------------------------- a consulta

_NOME_P = "COALESCE(NULLIF(p.nome_norm, ''), nome_da_casa(p.nome))"


def _como(palavra: str) -> str:
    """A palavra dentro do ILIKE, com `%` e `_` desarmados."""
    p = palavra.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{p}%"


def _pessoa_com(papeis: Iterable[str] | None, palavras: list[str]) -> tuple[str, list]:
    """EXISTS de uma pessoa do assento cujo nome tem TODAS as palavras."""
    sql = ["SELECT 1 FROM rc_pessoas p WHERE p.assento_id = s.id"]
    params: list[Any] = []
    papeis = tuple(papeis or ())
    if papeis:
        sql.append("AND p.papel IN (" + ", ".join(["%s"] * len(papeis)) + ")")
        params += list(papeis)
    for w in palavras:
        sql.append(f"AND {_NOME_P} ILIKE %s")
        params.append(_como(w))
    return "EXISTS (" + " ".join(sql) + ")", params


def _titular_com(palavras: list[str]) -> tuple[str, list]:
    """O nome do assento (`rc_assentos.nome`) ou um titular em `rc_pessoas`."""
    partes = " AND ".join(["nome_da_casa(s.nome) ILIKE %s"] * len(palavras))
    params: list[Any] = [_como(w) for w in palavras]
    existe, p2 = _pessoa_com(PAPEIS_TITULARES, palavras)
    return f"(({partes}) OR {existe})", params + p2


# ------------------------------------------- os nomes que a pessoa JÁ TEVE

#: Os atos cujo texto conta a troca de nome: divórcio, casamento anotado,
#: reconhecimento de paternidade, retificação.
TIPOS_DE_ATO_COM_NOME = ("AVERBACAO", "ANOTACAO", "RETIFICACAO")
ROTULO_DO_ATO = {"AVERBACAO": "Averbação", "ANOTACAO": "Anotação",
                 "RETIFICACAO": "Retificação"}

#: Quantas palavras podem ficar entre duas palavras procuradas no TEXTO.
#: Quatro cobrem «MARIA [do socorro dos santos] SILVA».
FOLGA_NO_TEXTO = 4

#: O peso de cada fonte na ordem «mais parecidos primeiro». O nome ATUAL do
#: registrado vale 5 e o de outra pessoa do assento, 2 (ver `pesquisar`). O
#: nome antigo é quase tão bom quanto o atual; o texto de uma averbação pode
#: ser do cônjuge; o teor do assento cita todo mundo — até quem o lavrou.
PESO_NOME_ANTIGO = 4
PESO_TEXTO_DO_ATO = 1
PESO_TEOR_DO_ASSENTO = 0

#: AS FRASES DO TEOR QUE TROCAM O NOME. O teor do casamento traz o nome de
#: casada só nelas («a contraente passará a assinar-se …», «passa a
#: assinar-se», «passará assinar-se», «continuará a assinar o mesmo nome»), e
#: o nome que vem depois é do nubente — por isso entram também no campo
#: «nome», onde o resto do teor (pais, testemunhas, quem assinou) fica de
#: fora. Um verbo de mudança, até 3 palavras, e o verbo do nome; «assinará a
#: seu rogo», do nascimento, não tem o primeiro e fica de fora. Medido na
#: réplica (02/12/2026).
VERBOS_DA_TROCA = (
    "passa", "passara", "passou", "passando", "passarao", "passaram",
    "continua", "continuara", "continuou", "continuaram", "continuarao",
    "permanece", "permanecera", "voltara", "voltou", "volta")
#: Os verbos do nome (`VERBOS_DO_NOME`) moram em `rc_schema`, com o índice.
#: Até onde o nome procurado pode estar depois da frase: o nome inteiro de
#: quem muda («… assinar-se: JOANA DA SILVA SOUSA BRAGA») cabe, sem passar
#: de ponto ou ponto e vírgula.
FOLGA_DEPOIS_DA_FRASE = 60

#: O que cada chave do `dados_json` guarda, na frase da tela. As de correção
#: (`de`/`para`/`em`) se leem à parte.
ROTULO_DO_DADOS_JSON = {
    "nome_pos_conjuge1": "Nome após o casamento",
    "nome_pos_conjuge2": "Nome após o casamento",
    "strNomePosCasamentoConjuge1": "Nome após o casamento",
    "strNomePosCasamentoConjuge2": "Nome após o casamento",
    "nome_pos_apos_divorcio": "Nome após o divórcio",
    "nome_original": "Nome original",
    "nome_original_no_registro": "Nome original do registro",
    "nome_anterior": "Nome anterior",
    "nome_anterior_importacao": "Nome anterior à importação",
    "nome_ant_conjuge1": "Nome anterior do cônjuge",
    "nome_ant_conjuge2": "Nome anterior do cônjuge",
    "nome_apos_averbacao": "Nome após a averbação",
    "nome_apos_retificacao": "Nome após a retificação",
    "nome_atual": "Nome atual anotado",
}
CORRECOES_NO_DADOS_JSON = ("corrigido_nome", "correcao_nome",
                           "correcao_prenome", "correcao_sobrenome")

#: Ações da auditoria cujo `de` é um NOME (e o papel de quem é). Nas outras
#: correções o `de` só é nome quando `campos` ou `pessoa_id` dizem de quem —
#: ver `_de_quem_e_o_de`.
ACOES_COM_NOME_EM_DE = {
    "RCPN_ASSENTO_CORRIGIDO_PRENOME": "",
    "RCPN_ASSENTO_CORRIGIDO_SOBRENOME": "",
    "RCPN_ASSENTO_CORRIGIDO_NOME_MAE": "MAE",
}
#: As chaves em que as correções feitas por fora da tela guardaram o nome de
#: antes — cada script escreveu do seu jeito (medido na réplica, 02/12/2026).
CHAVES_DO_NOME_ANTES = ("nome_antes", "nome_registrado_antes", "nome_de")
_RE_PESSOA_NA_CHAVE = re.compile(r"^rc_pessoas\[id=\d+\]\.nome \(([A-Z0-9_]+)\)$")

# Letras como o teor as escreve: a busca chega sem acento e sem caixa, o teor
# não. Cada letra vira a classe das suas variantes — a mesma equivalência de
# `nome_da_casa`, sem normalizar 27 MB de texto a cada pesquisa.
_VARIANTES = {
    "a": "aáàâãäAÁÀÂÃÄ", "e": "eéèêëEÉÈÊË", "i": "iíìîïIÍÌÎÏ",
    "o": "oóòôõöOÓÒÔÕÖ", "u": "uúùûüUÚÙÛÜ", "c": "cçCÇ", "n": "nñNÑ",
    "y": "yýÿYÝ",
}
_LETRA = "A-Za-z0-9À-ÖØ-öø-ÿ"
_APOSTROFOS = "'’´`"


def _classe(c: str) -> str:
    if c in _VARIANTES:
        return f"[{_VARIANTES[c]}]"
    if c in _APOSTROFOS:
        return f"[{_APOSTROFOS}]"
    if c.isalpha():
        return f"[{c}{c.upper()}]" if len(c.upper()) == 1 else c
    if c.isdigit():
        return c
    return "\\" + c


def padrao_no_texto(palavras: list[str]) -> str:
    """A expressão que acha as palavras NUM TEXTO, na ordem e perto. Só calcula.

    Serve ao PostgreSQL (`~`) e ao `re` do Python — a sintaxe usada é a comum
    aos dois. Cada palavra começa uma palavra do texto (`ana` não acha
    «semana»); entre uma e outra, até `FOLGA_NO_TEXTO` palavras, separadas só
    por espaço: vírgula e ponto quebram a frase.
    """
    if not palavras:
        raise ValueError("sem palavras não há o que procurar")
    token = f"[{_LETRA}{_APOSTROFOS}-]+"
    folga = f"(?:\\s+{token}){{0,{FOLGA_NO_TEXTO}}}?\\s+"
    corpo = folga.join("".join(_classe(c) for c in w) for w in palavras)
    return f"(?:^|[^{_LETRA}])" + corpo


def padrao_depois_da_troca(palavras: list[str]) -> str:
    """A expressão que acha o nome logo DEPOIS de uma frase de troca de nome.

    Só calcula; vale no PostgreSQL e no `re`, como `padrao_no_texto`.
    """
    token = f"[{_LETRA}{_APOSTROFOS}-]+"

    def alternativas(palavras_: tuple[str, ...]) -> str:
        return "(?:" + "|".join("".join(_classe(c) for c in w)
                                for w in palavras_) + ")"

    frase = (f"(?:^|[^{_LETRA}])" + alternativas(VERBOS_DA_TROCA)
             + f"(?:\\s+{token}){{0,3}}\\s+" + alternativas(VERBOS_DO_NOME))
    return (frase + f"[^.;]{{0,{FOLGA_DEPOIS_DA_FRASE}}}"
            + padrao_no_texto(palavras))


def _data_br(valor: Any) -> str:
    """`2019-03-12...` -> `12/03/2019`; o resto como veio. Só calcula."""
    t = str(valor or "").strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", t)
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)}" if m else t


def _tem_todas(palavras: list[str], nome: Any) -> bool:
    """Todas as palavras no nome, na forma da casa — como o ILIKE do banco."""
    n = normalizar_nome(nome) or ""
    return bool(n) and all(w in n for w in palavras)


def _textos(valor: Any) -> list[str]:
    """Os textos de um valor do JSON (string, ou strings dentro de objeto)."""
    if isinstance(valor, str):
        return [valor] if valor.strip() else []
    if isinstance(valor, dict):
        return [t for v in valor.values() for t in _textos(v)]
    if isinstance(valor, list):
        return [t for v in valor for t in _textos(v)]
    return []


def nomes_historicos(con: Any, palavras: list[str], *,
                     so_titular: bool) -> dict[int, list[dict]]:
    """Os assentos achados por um nome que NÃO é o atual. Só LÊ.

    Devolve `{assento_id: [achado, ...]}`; cada achado tem `rotulo` (a frase
    da tela), `peso`, `fonte` e, nos textos, `ato_id` — o trecho se corta só
    para a página (`_juntar_trechos`).

    `so_titular`: o campo «nome» é do registrado, dos nubentes e do falecido;
    o nome antigo da MÃE não deve achar o filho por ele, e o teor do assento
    (que cita pais, testemunhas e quem assinou) fica de fora. O texto das
    averbações não diz de quem é o nome, e entra nos dois — com o rótulo.
    """
    achados: dict[int, list[dict]] = {}
    if not palavras:
        return achados
    bd = banco(con)

    def poe(aid: Any, fonte: str, peso: int, rotulo: str, **extra: Any) -> None:
        achados.setdefault(int(aid), []).append(
            {"fonte": fonte, "peso": peso, "rotulo": rotulo, **extra})

    # 1. O NOME APÓS O CASAMENTO, de cada pessoa que o tem.
    sql = ["SELECT assento_id, papel, nome_pos FROM rc_pessoas",
           "WHERE nome_pos IS NOT NULL AND nome_pos <> ''"]
    params: list[Any] = []
    if so_titular:
        sql.append("AND papel IN (" + ", ".join(["%s"] * len(PAPEIS_TITULARES))
                   + ")")
        params += list(PAPEIS_TITULARES)
    for w in palavras:
        sql.append("AND nome_da_casa(nome_pos) ILIKE %s")
        params.append(_como(w))
    for p in bd.ler(" ".join(sql), params):
        quem = ROTULO_CURTO.get(p["papel"], str(p["papel"]).title())
        poe(p["assento_id"], "nome_pos", PESO_NOME_ANTIGO,
            f"Nome após o casamento ({quem}): {p['nome_pos']}")

    # 2. OS NOMES GUARDADOS NO `dados_json` — só as linhas do índice parcial.
    for linha in bd.ler(
            f"SELECT id, dados_json FROM rc_assentos "
            f"WHERE {NOMES_NO_DADOS_JSON_SQL}"):
        try:
            dados = json.loads(linha["dados_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(dados, dict):
            continue
        for chave in CHAVES_DE_NOME_NO_DADOS_JSON:
            valor = dados.get(chave)
            if chave in CORRECOES_NO_DADOS_JSON:
                if not isinstance(valor, dict):
                    continue
                em = _data_br(valor.get("em"))
                for nome in _textos(valor.get("de")):
                    if _tem_todas(palavras, nome):
                        quando = f" de {em}" if em else ""
                        poe(linha["id"], "dados_json", PESO_NOME_ANTIGO,
                            f"Nome anterior à correção{quando}: {nome}")
                continue
            for nome in _textos(valor):
                if _tem_todas(palavras, nome):
                    poe(linha["id"], "dados_json", PESO_NOME_ANTIGO,
                        f"{ROTULO_DO_DADOS_JSON.get(chave, chave)}: {nome}")

    # 3. O NOME QUE UMA CORREÇÃO SOBRESCREVEU — só ficou na auditoria.
    #    São poucas linhas (331 ações de assento na réplica, 160 kB), e o
    #    JSON se lê aqui: cada script de correção gravou de um jeito.
    auditoria = (bd.ler(
        """SELECT entity_id, action, ts, details FROM audit_logs
            WHERE entity_type = 'rc_assentos' AND entity_id IS NOT NULL
              AND action LIKE %s
              AND (action LIKE %s OR action LIKE %s)""",
        ("RCPN\\_ASSENTO\\_%", "%CORRIGID%", "%COMPLETADO%"))
        if bd.tem_tabela("audit_logs") else [])
    ids_de_pessoa = ({_pessoa_id(_detalhes(a["details"])) for a in auditoria}
                     - {None})
    papeis = ({int(p["id"]): p["papel"] for p in bd.ler(
        "SELECT id, papel FROM rc_pessoas WHERE id = ANY(%s::bigint[])",
        (sorted(ids_de_pessoa),))} if ids_de_pessoa else {})
    for a in auditoria:
        for papel, nome in _nomes_antes_da_auditoria(a["action"],
                                                     a["details"], papeis):
            if so_titular and papel and papel not in PAPEIS_TITULARES:
                continue
            if not _tem_todas(palavras, nome):
                continue
            de_quem = (f" ({ROTULO_CURTO.get(papel, papel.title())})"
                       if papel and papel not in PAPEIS_TITULARES else "")
            poe(a["entity_id"], "auditoria", PESO_NOME_ANTIGO,
                f"Nome anterior à correção de {_data_br(a['ts'])}"
                f"{de_quem}: {nome}")

    # 4. O TEXTO DAS AVERBAÇÕES, ANOTAÇÕES E RETIFICAÇÕES.
    padrao = padrao_no_texto(palavras)
    for t in bd.ler(
            """SELECT id, assento_id, tipo, data_ato FROM rc_atos
                WHERE tipo = ANY(%s) AND teor ~ %s ORDER BY data_ato, id""",
            (list(TIPOS_DE_ATO_COM_NOME), padrao)):
        poe(t["assento_id"], "ato", PESO_TEXTO_DO_ATO,
            f"{ROTULO_DO_ATO.get(t['tipo'], t['tipo'])} de "
            f"{_data_br(t['data_ato'])}", ato_id=int(t["id"]), padrao=padrao)

    # 5. O TEOR DO PRÓPRIO ASSENTO — no campo livre. O teor cita todo
    #    mundo: medido na réplica, «maria silva» no campo «nome» passava de
    #    485 assentos a 3.959, quase todos pela mãe, pelas testemunhas e pelas
    #    assinaturas. No campo livre («qualquer pessoa») elas são o que se
    #    procura — a testemunha do acervo, por exemplo, nem sempre está em
    #    `rc_pessoas`.
    #    A exceção é o nome que vem depois de uma frase de troca de nome
    #    («passará a assinar-se …»): esse é do nubente, e vale nos dois.
    #    Ela só se procura nas linhas do índice parcial (`rc_schema`).
    troca = padrao_depois_da_troca(palavras)
    com_troca = set()
    for s in bd.ler(f"SELECT id, especie FROM rc_assentos "
                    f"WHERE {TEOR_COM_VERBO_DO_NOME_SQL} AND teor ~ %s",
                    (troca,)):
        com_troca.add(int(s["id"]))
        depois_do = ("nome após o casamento"
                     if str(s["especie"] or "").startswith("CASAMENTO")
                     else "troca de nome")
        poe(s["id"], "teor", PESO_NOME_ANTIGO, f"Teor do assento: {depois_do}",
            padrao=troca)
    if so_titular:
        return achados
    for s in bd.ler("SELECT id FROM rc_assentos WHERE teor ~ %s", (padrao,)):
        if int(s["id"]) not in com_troca:
            poe(s["id"], "teor", PESO_TEOR_DO_ASSENTO, "Teor do assento",
                padrao=padrao)
    return achados


def nomes_sobrescritos(mudancas: dict | None) -> list[dict]:
    """Os nomes que uma correção da ficha trocou, para a auditoria. Só calcula.

    `rc_assento.corrigir_informacoes` sobrescreve `rc_assentos.nome` e
    `rc_pessoas.nome`, e até a RC009 a auditoria da tela guardava só QUAIS
    campos mudaram: o nome de antes se perdia, e a pesquisa não achava mais a
    pessoa por ele. A rota grava esta lista em `nomes_antes`, e
    `_nomes_antes_da_auditoria` a lê. Pessoa RETIRADA não entra: foi lançada
    por engano, e o nome dela não é um nome que o assento teve.
    """
    saida: list[dict] = []

    def poe(papel: str, de: Any, para: Any) -> None:
        if not isinstance(de, str) or not de.strip():
            return
        item = {"papel": papel, "de": de, "para": para}
        if not any(x["de"] == de and x["para"] == para for x in saida):
            saida.append(item)

    for chave, valor in (mudancas or {}).items():
        chave = str(chave)
        if not isinstance(valor, dict) or valor.get("removido"):
            continue
        if chave == "nome":
            poe("", valor.get("de"), valor.get("para"))
        elif chave.startswith("pessoa:"):
            papel = chave.split(":", 1)[1].split("#", 1)[0]
            nome = valor.get("nome")
            if isinstance(nome, dict):           # o formato da tela
                poe(papel, nome.get("de"), nome.get("para"))
            elif isinstance(valor.get("de"), dict):   # pessoa inteira de/para
                para = valor.get("para")
                poe(papel, valor["de"].get("nome"),
                    para.get("nome") if isinstance(para, dict) else None)
        elif m := _RE_PESSOA_NA_CHAVE.match(chave):
            poe(m.group(1), valor.get("de"), valor.get("para"))
    return saida


def _detalhes(details: Any) -> dict:
    try:
        d = json.loads(details or "{}")
    except (TypeError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _pessoa_id(d: dict) -> int | None:
    try:
        return int(d["pessoa_id"])
    except (KeyError, TypeError, ValueError):
        return None


def _de_quem_e_o_de(acao: str, d: dict, papeis: dict[int, str]) -> str | None:
    """O papel de quem tinha o nome em `de`/`antes` — None se não é nome.

    `""` é o titular. O `de` também guarda hora, local e trecho de teor; só é
    nome quando a ação diz, quando `campos` cita o nome do assento ou uma
    pessoa (`rc_pessoas MAE`), quando há `pessoa_id`, ou na correção de avô.
    """
    if acao in ACOES_COM_NOME_EM_DE:
        return ACOES_COM_NOME_EM_DE[acao]
    campos = d.get("campos", d.get("campo"))
    if campos:
        texto = campos if isinstance(campos, str) else json.dumps(campos)
        if set(re.findall(r"[A-Za-z_.]+", texto)) & {"nome", "rc_assentos.nome"}:
            return ""
        m = re.search(r"rc_pessoas\W+([A-Z][A-Z0-9_]*)", texto)
        if m:
            return m.group(1)
    pid = _pessoa_id(d)
    if pid is not None:
        return papeis.get(pid, "PESSOA")
    if "_AVO_" in acao:
        return "AVO"
    return None


def _nomes_antes_da_auditoria(acao: str, details: Any,
                              papeis: dict[int, str] | None = None
                              ) -> list[tuple[str, str]]:
    """`[(papel, nome_anterior)]` de uma linha da auditoria. Só calcula.

    Cada correção feita por fora da tela escreveu do seu jeito, e todos estão
    em uso: `nome_antes`/`nome_registrado_antes`/`nome_de` (com `papel` ou
    `pessoa_id` quando não é o titular); `de`/`antes` com `campos` ou
    `pessoa_id`; `mudancas` no formato de `corrigir_informacoes`; e
    `nomes_antes` — a lista que a tela de correção grava desde a RC009.
    `papeis` é `{pessoa_id: papel}`, lido do banco por quem chama.
    """
    d = _detalhes(details)
    papeis = papeis or {}
    saida: list[tuple[str, str]] = []
    papel = str(d.get("papel") or "").strip().upper()
    if not papel and _pessoa_id(d) is not None:
        papel = papeis.get(_pessoa_id(d), "")
    for chave in CHAVES_DO_NOME_ANTES:
        if isinstance(d.get(chave), str) and d[chave].strip():
            saida.append((papel, d[chave]))
    for chave in ("de", "antes"):
        if isinstance(d.get(chave), str) and d[chave].strip():
            quem = _de_quem_e_o_de(acao, d, papeis)
            if quem is not None:
                saida.append((quem, d[chave]))
    if isinstance(d.get("mudancas"), dict):
        saida += [(x["papel"], x["de"]) for x in nomes_sobrescritos(d["mudancas"])]
    for item in d.get("nomes_antes") or []:
        if isinstance(item, dict):
            for nome in _textos(item.get("de")):
                saida.append((str(item.get("papel") or "").strip().upper(),
                              nome))
    return list(dict.fromkeys(saida))


def ler_filtros(args: Any) -> dict:
    """Os filtros do formulário, limpos. Só calcula."""
    def campo(nome: str) -> str:
        return str((args.get(nome) if args is not None else "") or "").strip()

    f = {k: campo(k) for k in ("q", "nome", "pais", "declarante", "pessoa",
                               "livro", "folha", "termo", "matricula",
                               "especie", "ano", "situacao", "ordem")}
    if f["especie"] and f["especie"] not in ESPECIES:
        f["especie"] = ""
    if f["situacao"] not in ("", "ATIVO", "CANCELADO"):
        f["situacao"] = ""
    if f["ordem"] not in ORDENS:
        f["ordem"] = ""
    return f


def tem_filtro(f: dict) -> bool:
    return any(f.get(k) for k in ("q", "nome", "pais", "declarante", "pessoa",
                                  "livro", "folha", "termo", "matricula",
                                  "especie", "ano"))


def pesquisar(con: Any, filtros: dict, *, pagina: int = 1,
              por_pagina: int = POR_PAGINA) -> dict:
    """Acha os assentos. SÓ LÊ — GET, sem transação de escrita.

    Duas etapas: o banco filtra o que é de NOME (está indexado e normalizado
    lá), e o livro, a folha, o termo e o ano se conferem aqui, com a conta da
    certidão — o livro do acervo mora em três lugares (ato, volume e
    matrícula), e só `lugar_das_colunas` sabe juntá-los.
    """
    f = dict(filtros or {})
    livre = interpretar(f.get("q"))
    saida: dict[str, Any] = {
        "linhas": [], "total": 0, "pagina": 1, "paginas": 1,
        "entendido": livre["entendido"], "filtros": f,
        "ordem": f.get("ordem") or "", "vazio": not tem_filtro(f),
    }
    if saida["vazio"]:
        return saida

    # O que o campo livre achou soma-se aos campos, sem apagar o que foi
    # digitado neles: o campo separado é mais preciso, e manda.
    livro = f.get("livro") or livre["livro"]
    folha = f.get("folha") or livre["folha"]
    termo = f.get("termo") or livre["termo"]
    matricula = ("".join(c for c in f.get("matricula", "") if c.isdigit())
                 or livre["matricula"])
    ano = _inteiro(f.get("ano"))
    if f.get("ano") and (ano is None or not 1800 <= ano <= 2100):
        raise BuscaError("O ano tem quatro dígitos — por exemplo, 1985.")
    numeros = livre["numeros"]

    onde: list[str] = []
    params: list[Any] = []

    def junta(sql_params: tuple[str, list]) -> None:
        onde.append(sql_params[0])
        params.extend(sql_params[1])

    nome_p = palavras_do_nome(f.get("nome"))
    pais_p = palavras_do_nome(f.get("pais"))
    decl_p = palavras_do_nome(f.get("declarante"))
    pessoa_p = palavras_do_nome(f.get("pessoa"))
    # OS NOMES QUE A PESSOA JÁ TEVE (RC009): o assento que entra por eles
    # entra pelo id, ao lado do nome atual — nunca no lugar dele.
    hist_nome = nomes_historicos(con, nome_p, so_titular=True)
    hist_livre = nomes_historicos(con, livre["palavras"], so_titular=False)
    #: Cada grupo de palavras (campo «nome», campo livre): a condição do NOME
    #: ATUAL e os ids achados por nome antigo. A condição vira coluna da
    #: subconsulta — calculada UMA vez, ela filtra e diz à ordem se a linha
    #: entrou pelo nome de hoje ou só pelo antigo.
    grupos: list[tuple[str, list, list[int]]] = []
    if nome_p:
        atual, p_atual = _titular_com(nome_p)
        grupos.append((atual, p_atual, sorted(hist_nome)))
    if pais_p:
        junta(_pessoa_com(PAPEIS_DOS_PAIS, pais_p))
    if decl_p:
        junta(_pessoa_com(PAPEIS_DO_DECLARANTE, decl_p))
    if pessoa_p:
        junta(_pessoa_com(None, pessoa_p))
    # O CAMPO LIVRE É AMPLO: cada palavra pode estar em QUALQUER nome do
    # assento — «joao maria» acha o João filho da Maria. Quem quer as
    # palavras numa pessoa só usa os campos separados. Pelo nome ANTIGO, as
    # palavras vêm todas da mesma fonte (o mesmo `nome_pos`, a mesma
    # averbação): espalhadas, «maria» na filiação e «silva» na assinatura do
    # teor achariam meio acervo.
    if livre["palavras"]:
        partes: list[str] = []
        p_atual = []
        for w in livre["palavras"]:
            existe, p2 = _pessoa_com(None, [w])
            partes.append(f"(nome_da_casa(s.nome) ILIKE %s OR {existe})")
            p_atual.extend([_como(w), *p2])
        atual = "(" + " AND ".join(partes) + ")"
        grupos.append((atual, p_atual, sorted(hist_livre)))
    if matricula:
        onde.append("regexp_replace(COALESCE(s.matricula, ''), '[^0-9]', '', 'g')"
                    " LIKE %s")
        params.append(f"%{matricula}%")
    if f.get("especie"):
        onde.append("s.especie = %s")
        params.append(f["especie"])
    if f.get("situacao"):
        onde.append("s.situacao = %s")
        params.append(f["situacao"])

    filtro = (" WHERE " + " AND ".join(onde)) if onde else ""
    # O id vai como `bigint[]`: sem o tipo, a lista do Python chega como
    # `numeric[]`, cada id se converte, e o `IN` deixa de usar hash — medido
    # na réplica, 300 ms em vez de 120.
    colunas = "".join(f", {a} AS atual_{i}" for i, (a, _, _) in enumerate(grupos))
    fora = " AND ".join(
        f"(s.atual_{i} OR s.id IN (SELECT unnest(%s::bigint[])))"
        for i in range(len(grupos)))
    por_nome_atual = (" AND ".join(f"s.atual_{i}" for i in range(len(grupos)))
                      or "FALSE")
    params = ([x for _, pa, _ in grupos for x in pa] + params
              + [ids for _, _, ids in grupos])
    candidatos = banco(con).ler(
        f"""SELECT s.id, s.serie, s.especie, s.nome, s.numero, s.matricula,
                   s.livro_volume, s.data_ato, s.data_fato, s.situacao,
                   {por_nome_atual} AS por_nome_atual,
                   r.assento_id AS r_assento, r.folha AS r_folha,
                   r.rotulo AS r_rotulo, r.numero_ordem AS r_numero_ordem,
                   r.livro_numero AS r_livro_numero,
                   r.livro_complemento AS r_livro_complemento
              FROM (SELECT s.id, s.serie, s.especie, s.nome, s.numero,
                           s.matricula, s.livro_volume, s.data_ato,
                           s.data_fato, s.situacao{colunas}
                      FROM rc_assentos s {filtro} OFFSET 0) s
              LEFT JOIN LATERAL (
                   SELECT a.assento_id, a.folha, a.rotulo, a.numero_ordem,
                          l.numero AS livro_numero,
                          l.complemento AS livro_complemento
                     FROM rc_atos a
                     LEFT JOIN nu_livros l ON l.id = a.livro_id
                    WHERE a.assento_id = s.id AND a.tipo = 'REGISTRO'
                    ORDER BY a.id LIMIT 1) r ON TRUE
             {"WHERE " + fora if fora else ""}""", params or None)

    linhas: list[dict] = []
    for c in candidatos:
        registro = None
        if c["r_assento"] is not None:
            registro = {"folha": c["r_folha"], "rotulo": c["r_rotulo"],
                        "numero_ordem": c["r_numero_ordem"],
                        "livro_numero": c["r_livro_numero"],
                        "livro_complemento": c["r_livro_complemento"]}
        lugar = CE.lugar_das_colunas(
            {"numero": c["numero"], "livro_volume": c["livro_volume"],
             "matricula": c["matricula"]}, registro)
        letra = letra_da_serie(c["serie"], c["especie"])
        l_livro, l_folha, l_termo = (lugar.get("livro"), lugar.get("folha"),
                                     lugar.get("termo"))
        if livro and not livro_casa(livro, l_livro, letra):
            continue
        if folha and not folha_casa(folha, l_folha):
            continue
        if termo and not termo_casa(termo, l_termo):
            continue
        anos = anos_do_assento(c["data_ato"], c["data_fato"])
        if ano and ano not in anos:
            continue
        pontos = 0
        motivos: list[str] = []
        recusado = False
        for n in numeros:
            achou = []
            if termo_casa(n, l_termo) or termo_casa(n, c["numero"]):
                achou.append(f"termo {n}")
                pontos += 3
            if folha_casa(n, l_folha):
                achou.append(f"folha {n}")
                pontos += 1
            if livro_casa(str(n), l_livro, letra):
                achou.append(f"livro {l_livro}")
                pontos += 1
            if n in anos:
                achou.append(f"ano {n}")
                pontos += 1
            if not achou:
                recusado = True
                break
            motivos += achou
        if recusado:
            continue
        nome_norm = normalizar_nome(c["nome"]) or ""
        palavras_todas = livre["palavras"] + nome_p
        if palavras_todas and all(w in nome_norm for w in palavras_todas):
            pontos += 5           # o próprio registrado vem antes dos pais
        elif c["por_nome_atual"]:
            pontos += 2           # outra pessoa do assento, pelo nome de hoje
        historico = _juntar_achados(hist_nome.get(c["id"]),
                                    hist_livre.get(c["id"]))
        if historico:
            pontos += max(h["peso"] for h in historico)
        livro_ord = livro_comparavel(l_livro, letra) or ("", None)
        linhas.append({
            "id": c["id"], "especie": c["especie"],
            "especie_diz": ESPECIES.get(c["especie"], c["especie"]),
            "nome": c["nome"], "matricula": c["matricula"],
            "data_ato": c["data_ato"], "data_fato": c["data_fato"],
            "situacao": c["situacao"],
            "livro": l_livro or "", "folha": l_folha or "",
            "termo": l_termo or "",
            "_pontos": pontos, "_motivos": motivos, "_historico": historico,
            "_ordem_livro": (livro_ord[0] or "", livro_ord[1] or 0,
                             _inteiro(l_folha) or 0, _inteiro(l_termo) or 0),
        })

    ordem = f.get("ordem") or ""
    if not ordem:
        so_livro = (livro or folha) and not (livre["palavras"] or nome_p or pais_p
                                             or decl_p or pessoa_p)
        ordem = "livro" if so_livro else "relevancia"
    saida["ordem"] = ordem
    if ordem == "livro":
        linhas.sort(key=lambda r: (r["_ordem_livro"], r["id"]))
    elif ordem == "nome":
        linhas.sort(key=lambda r: (normalizar_nome(r["nome"]) or "", r["id"]))
    elif ordem == "data":
        linhas.sort(key=lambda r: (str(r["data_ato"] or ""), r["id"]), reverse=True)
    else:
        linhas.sort(key=lambda r: (-r["_pontos"],
                                   normalizar_nome(r["nome"]) or "", r["id"]))

    total = len(linhas)
    paginas = max(1, -(-total // por_pagina))
    pagina = min(max(1, int(pagina or 1)), paginas)
    recorte = linhas[(pagina - 1) * por_pagina: pagina * por_pagina]
    _juntar_pessoas(con, recorte, livre["palavras"], nome_p, pais_p, decl_p,
                    pessoa_p)
    _juntar_trechos(con, recorte)
    saida.update(linhas=recorte, total=total, pagina=pagina, paginas=paginas)
    return saida


def _juntar_pessoas(con: Any, linhas: list[dict], *listas: list[str]) -> None:
    """Pais, declarante e o «achado em» das linhas da página. Só LÊ.

    Só da página: ler as pessoas de todos os candidatos seria trazer o acervo
    inteiro para mostrar cinquenta.
    """
    if not linhas:
        return
    ids = [int(r["id"]) for r in linhas]
    pessoas = banco(con).ler(
        """SELECT assento_id, papel, nome, nome_norm FROM rc_pessoas
            WHERE assento_id = ANY(%s) ORDER BY assento_id, ordem, id""", (ids,))
    por_assento: dict[int, list[dict]] = {}
    for p in pessoas:
        por_assento.setdefault(int(p["assento_id"]), []).append(p)
    procuradas = {w for lista in listas for w in lista}
    for r in linhas:
        lista = por_assento.get(int(r["id"]), [])
        r["pais"] = [f"{ROTULO_CURTO.get(p['papel'], p['papel'])}: {p['nome']}"
                     for p in lista if p["papel"] in PAPEIS_DOS_PAIS]
        r["declarante"] = ", ".join(p["nome"] for p in lista
                                    if p["papel"] in PAPEIS_DO_DECLARANTE)
        achados = list(r.pop("_motivos", []))
        if procuradas:
            for p in lista:
                n = p["nome_norm"] or normalizar_nome(p["nome"]) or ""
                if any(w in n for w in procuradas):
                    achados.append(
                        f"{ROTULO_CURTO.get(p['papel'], p['papel'].title())}: "
                        f"{p['nome']}")
            n = normalizar_nome(r["nome"]) or ""
            if any(w in n for w in procuradas):
                achados.insert(0, "Nome do assento")
        r["achado_em"] = list(dict.fromkeys(achados))
        r.pop("_pontos", None)
        r.pop("_ordem_livro", None)


def _juntar_achados(*listas: list[dict] | None) -> list[dict]:
    """Os achados por nome antigo de um assento, sem repetir. Só calcula."""
    vistos: dict[tuple, dict] = {}
    for lista in listas:
        for h in lista or ():
            vistos.setdefault((h["rotulo"], h.get("ato_id")), h)
    return list(vistos.values())


def trecho(texto: Any, padrao: str, largura: int = 40) -> str:
    """O pedaço do texto em volta do nome achado, para a tela. Só calcula."""
    t = re.sub(r"<[^>]+>", " ", str(texto or ""))
    t = re.sub(r"\s+", " ", t).strip()
    m = re.search(padrao, t)
    if not m:
        return ""
    ini = m.start()
    while ini < m.end() and not t[ini].isalnum():
        ini += 1
    a, b = max(0, ini - largura), min(len(t), m.end() + largura)
    while a > 0 and t[a - 1] != " ":
        a -= 1
    while b < len(t) and t[b] != " ":
        b += 1
    return (("…" if a > 0 else "") + t[a:b].strip()
            + ("…" if b < len(t) else ""))


def _juntar_trechos(con: Any, linhas: list[dict]) -> None:
    """O «achado em» dos nomes antigos, com o trecho do texto. Só LÊ.

    Como as pessoas, só da página: o teor de onze mil assentos não precisa
    sair do banco para mostrar cinquenta.
    """
    atos = {h["ato_id"] for r in linhas for h in r.get("_historico") or ()
            if h.get("ato_id")}
    teores = {int(r["id"]) for r in linhas for h in r.get("_historico") or ()
              if h["fonte"] == "teor"}
    bd = banco(con)
    teor_do_ato = ({int(t["id"]): t["teor"] for t in bd.ler(
        "SELECT id, teor FROM rc_atos WHERE id = ANY(%s)", (sorted(atos),))}
        if atos else {})
    teor_do_assento = ({int(t["id"]): t["teor"] for t in bd.ler(
        "SELECT id, teor FROM rc_assentos WHERE id = ANY(%s)",
        (sorted(teores),))} if teores else {})
    for r in linhas:
        frases = []
        for h in sorted(r.pop("_historico", None) or (),
                        key=lambda h: -h["peso"]):
            texto = (teor_do_ato.get(h["ato_id"]) if h.get("ato_id")
                     else teor_do_assento.get(int(r["id"]))
                     if h["fonte"] == "teor" else None)
            pedaco = trecho(texto, h["padrao"]) if h.get("padrao") else ""
            separa = " — " if ":" in h["rotulo"] else ": "
            frases.append(f"{h['rotulo']}{separa}«{pedaco}»" if pedaco
                          else h["rotulo"])
        r["achado_em"] = list(dict.fromkeys([*r.get("achado_em", []),
                                             *frases]))
