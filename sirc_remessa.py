"""A remessa do SIRC — o prazo mais apertado do sistema inteiro.

    «o cartório está precisando do sistema pronto e amadurecido para o quanto
     antes» — o oficial, 29/08/2026

A OBRIGAÇÃO, NA LETRA DO ART. 225 DO CÓDIGO DE NORMAS DO TJMA

    «O oficial de registro civil remeterá, **no prazo de até 1 (um) dia útil**,
     ao INSS, por meio do Sistema Nacional de Informações de Registro Civil
     (SIRC), (…) a relação dos **nascimentos, dos natimortos, dos casamentos,
     dos óbitos, das averbações, das anotações e das retificações** registradas
     na serventia.

     § 1º Para os Municípios que não dispõem de provedor de conexão à internet
     (…) fica autorizada a remessa em até **05 (cinco) dias úteis**.

     § 3º No caso de **não haver sido registrado nenhum** nascimento,
     natimorto, casamento ou óbito, deverá o titular **comunicar este fato ao
     INSS, até o 5º (quinto) dia útil do mês subsequente**.

     § 4º O descumprimento (…) e o fornecimento de **informação inexata**
     sujeitarão o titular (…) à penalidade prevista no **art. 92 da Lei nº
     8.212/1991** (…) e à **ação regressiva proposta pelo INSS**, em razão dos
     danos sofridos.»

É O PRAZO MAIS CURTO DA CASA, E O QUE ALCANÇA MAIS COISA
    Um dia útil, e cobre **tudo** — inclusive averbação, anotação e retificação,
    que os outros destinos não pedem. É por isso que ele vem depois da CRC na
    ordem de construção, mas antes de tudo na ordem do dia.

O QUE O MANUAL TÉCNICO ACRESCENTA
    Do *SIRC – Recomendações Técnicas*, 121 páginas, da Dataprev, guardado em
    `FONTES_EXTERNAS/SIRC_manual_recomendacoes_tecnicas.pdf`:

    | | |
    |---|---|
    | formato | XML válido contra o XSD da Dataprev |
    | codificação | **UTF-8** |
    | tamanho | no máximo **1024 KB** |
    | registros | no máximo **250 por arquivo** |
    | compactação | **GZIP** |
    | intervalo | no mínimo **1 minuto** entre envios |

    **O teto de 250 decide a forma do módulo**: uma remessa grande se parte em
    lotes, e não é detalhe de transporte — é regra do arquivo, e ignorá-la
    produz remessa que a Dataprev recusa inteira.

A DIFERENÇA QUE SEPARA ESTE ENVELOPE DO DA CRC
    Na CRC, tag em branco **já quer dizer** «nulo ou Ignorado(a)». No SIRC:

    «Quando um campo não estiver informado, o **marcador de campo ignorado deve
     ser informado**. Analogamente, o marcador **não pode estar informado**
     quando houver preenchimento do campo.»

    **Os dois envelopes não são o mesmo**, e é por isso que há dois
    formatadores, e não uma montagem que sirva aos dois. Uma montagem única
    acertaria um e erraria o outro exatamente onde o dado falta — que é onde
    eles discordam.

O QUE ESTE MÓDULO NÃO FAZ
    **Não envia — mas o caminho por senha não exige A3, e isso corrige o que
    este arquivo dizia até 14/09/2026.**

    O manual descreve **dois** Web Services, não um:

    | | endereço | autenticação |
    |---|---|---|
    | `/SircWs/Movimento` | `sirc.dataprev.gov.br/SircWs/Movimento` | **usuário e senha**, SOAP/HTTPS simples |
    | `/SircWs/MovimentoCertificadoDigital` | …/MovimentoCertificadoDigital` | certificado **A3** + WS-Security + XML Signature |

    Só o segundo exige o token físico. O WSDL do primeiro é público
    (`.../Movimento?wsdl`) e foi lido em 14/09/2026: **9 operações**, uma
    por espécie e por ação — `enviarMovimentoNascimento`,
    `enviarMovimentoCasamento`, `enviarMovimentoObito`,
    `enviarMovimentoCancelamento`, `declararInexistenciaMovimento`, e os
    quatro `validar*` irmãos — cada uma recebendo `{cns, usuario, senha,
    conteudo}`, com `conteudo` sendo exatamente o XML que este módulo monta.
    **A separação por espécie que este módulo já faz em `montar()` não é só
    do arquivo — é da própria API**: não existe uma operação genérica que
    aceite as duas juntas.

    Isto continua **só montando, sem chamar a rede**: a chamada em si (o
    cliente SOAP, a guarda da credencial fora do banco, o histórico de
    envio) é a próxima peça, e seria o mesmo padrão de `centrais_cred.py`
    que a CRA e a CENPROT já usam — só que aqui o caminho mais simples não
    depende de hardware nenhum.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import date, timedelta
from typing import Any
from xml.sax.saxutils import escape

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from bd_nativo import banco
import ibge_geracao as IBG
import rc_assento as RCA
import rc_cpf_das_cargas as CPFS
import rc_matricula as RCM
from ri_schema import soma_dias_uteis
from ri_schema import valida_cpf_cnpj as _cpf_valido


class SircError(ValueError):
    """Erro de regra, com mensagem pronta para o balcao."""


# ------------------------------------------------------- os limites do arquivo
#
# MEDIDOS NO MANUAL, e nao escolhidos. Cada um recusa a remessa inteira quando
# estourado — nao ha aceitacao parcial.
MAXIMO_DE_REGISTROS = 250
MAXIMO_DE_BYTES = 1024 * 1024
INTERVALO_MINIMO_SEGUNDOS = 60
CODIFICACAO = "utf-8"

# **O QUE VEIO DO ACERVO NAO SE REMETE.** O registro daqueles assentos aconteceu
# ha decadas, antes de o SIRC existir; o que aconteceu agora foi a DIGITACAO — e
# a remessa e do que se REGISTROU. Ver `pendentes_de_remessa`.
#
# **E A REGRA QUASE VOLTOU A VALER SO PARA UMA ORIGEM** — achado em
# 13/09/2026, quando o lote de 6.757 assentos do acervo em .docx (importado
# com `origem='IMPORTACAO'`) apareceu inteiro na lista de pendentes, com o
# mais antigo de 1900 — o MESMO defeito que `EOFICIO` ja tinha resolvido,
# so que pela origem nova que ainda nao existia quando esta linha foi
# escrita. `ARQUIVO` (33 assentos, ate 1967) e a terceira: `rc_certidao.
# origens_importadas_sem_selo_de_registro()` ja trata as duas — EOFICIO e
# ARQUIVO — como "veio de fora"; aqui faltava so estender para as tres.
#
# **`ACERVO` ENTROU EM 09/12/2026 (PRJ-06, fase 4)** — a origem do lançamento
# direto do livro de papel (16/11/2026), que grava em `data_ato` a data da
# DIGITAÇÃO: três assentos antigos (um casamento e dois nascimentos)
# caíam na remessa do dia, como inclusão e como alteração. O gestor já os
# tirava da cobrança desde 26/11 (`gestor_conferencia.ORIGENS_DO_ACERVO`);
# faltava aqui. As listas das origens do acervo têm de ser a MESMA — o teste
# `test_sirc_origem_acervo` as confere com a do gestor, a da conformidade e a
# do lote do acervo (`rc_acervo_lote.ORIGENS`), para a próxima origem nova
# não depender de alguém lembrar deste arquivo.
ORIGENS_QUE_NAO_SE_REMETEM = ("EOFICIO", "ARQUIVO", "IMPORTACAO", "ACERVO")

# **O SIRC NUNCA RECEBEU O ACERVO EM .DOCX, E O OFICIAL QUER FECHAR ESSA
# LACUNA** — decisão dele em 14/09/2026, ao relatar "segue sem aparecer
# todos os registros importados para enviar pra sirc": o E-Ofício nunca
# enviou esses 6.757 assentos (papel antigo, digitado agora), e por isso
# eles precisam subir — só que **não pela remessa do dia**, que conta um
# prazo de 1 dia útil que não faz sentido para um nascimento de 1900.
#
# **É A MESMA SEPARAÇÃO QUE A CRC JÁ TEM** entre `ACAO_CARGA` (o histórico)
# e a remessa do dia a dia — só que o SIRC não tem uma `ACAO` distinta no
# XSD: o envelope é o mesmo `registroNascimentoInclusao`, para carga ou para
# o dia a dia. O que muda aqui é só QUAIS assentos entram, e a tela que não
# fala em atraso.
#
# **`EOFICIO` FICA DE FORA DESTA CARGA, DE PROPÓSITO** — o E-Ofício foi
# sistema **em uso** por anos, e presume-se que cumpriu a própria obrigação
# do SIRC enquanto rodava; misturá-lo à carga sem essa confirmação seria
# reenviar o que talvez já tenha ido. `ARQUIVO` (33 assentos) também fica de
# fora até se confirmar a mesma dúvida. Só `IMPORTACAO` — o lote em .docx,
# que não veio de nenhum sistema — está confirmado como nunca enviado.
ORIGENS_DA_CARGA_DO_ACERVO = ("IMPORTACAO",)

# **O LIVRO DE PAPEL TRANSCRITO TAMBÉM SOBE — decisão do oficial em
# 17/11/2026**, ao mandar incluir os livros que faltavam (07, 08, A-10/1971,
# A-12/1973, A-13/1975, A-01 a A-03). O lote do acervo transcrito
# (`rc_acervo_lote`) grava `origem='ARQUIVO'` — e, ao complementar, troca
# IMPORTACAO por ARQUIVO —, o que tiraria da carga justamente o papel que
# nenhum sistema enviou. A chave diz de onde veio: `ACERVO_TRANSCRITO:` é a
# transcrição do livro, linha a linha, e não os 196 ARQUIVO de teor colado
# cuja remessa ainda está por confirmar. Esses continuam fora.
PREFIXO_DO_ACERVO_TRANSCRITO = "ACERVO_TRANSCRITO:"
ORIGEM_DO_ACERVO_TRANSCRITO = "ARQUIVO"
# O assento que o lote COMPLEMENTOU guarda a chave antiga (a matrícula, do
# .docx) e passa a ARQUIVO; o que o marca como papel transcrito é o pacote.
MARCA_DO_PACOTE_TRANSCRITO = '"acervo_transcrito"'


def e_papel_transcrito(assento: dict) -> bool:
    """Se o assento é transcrição do livro de papel (chave ou pacote). Só lê."""
    if str(assento.get("origem") or "").strip().upper() != ORIGEM_DO_ACERVO_TRANSCRITO:
        return False
    return (str(assento.get("origem_chave") or "").startswith(PREFIXO_DO_ACERVO_TRANSCRITO)
            or MARCA_DO_PACOTE_TRANSCRITO in str(assento.get("dados_json") or ""))

PRAZO_DIAS_UTEIS = 1
PRAZO_SEM_INTERNET_DIAS_UTEIS = 5
PRAZO_DA_INEXISTENCIA_DIAS_UTEIS = 5
ARTIGO = "art. 225 do Código de Normas do TJMA"

SANCAO = (
    "O descumprimento e o fornecimento de informação inexata sujeitam o titular "
    "à penalidade do art. 92 da Lei nº 8.212/1991 e à ação regressiva proposta "
    "pelo INSS, em razão dos danos sofridos (art. 225, § 4º).")

# O que o SIRC recebe — e sao SETE coisas, contra tres da CRC.
O_QUE_VAI: tuple[dict, ...] = (
    {"chave": "NASCIMENTO", "nome": "Nascimento"},
    {"chave": "NATIMORTO", "nome": "Natimorto"},
    {"chave": "CASAMENTO", "nome": "Casamento"},
    {"chave": "OBITO", "nome": "Óbito"},
    {"chave": "AVERBACAO", "nome": "Averbação"},
    {"chave": "ANOTACAO", "nome": "Anotação"},
    {"chave": "RETIFICACAO", "nome": "Retificação"},
)

ESPECIES = tuple(x["chave"] for x in O_QUE_VAI)

# **"5.0" É A ÚNICA VERSÃO QUE O XSD ACEITA** (`versaoLayoutNascimento`, um
# enum de um valor só) — o exemplo real do manual (seção 7.1) declara isso
# no topo do envelope, antes de qualquer registro.
VERSAO_LAYOUT_NASCIMENTO = "5.0"

# **"5.0" TAMBÉM É A ÚNICA VERSÃO DO CASAMENTO** — `versaoLayoutCasamento`,
# mesmo enum de valor único, medido no mesmo XSD (`SIRC_manual.txt`, seção
# 8.3).
VERSAO_LAYOUT_CASAMENTO = "5.0"

# **"5.0" TAMBÉM É A ÚNICA VERSÃO DO ÓBITO** — `versaoLayoutObito`, o mesmo
# enum de valor único, medido na seção do XSD do óbito.
VERSAO_LAYOUT_OBITO = "5.0"

# O regime de casamento, que o SIRC ENUMERA — e o enum NÃO é o mesmo da CRC.
#
# **MEDIDO CONTRA O XSD (`regimeCasamento`, seção 8.3): sete valores.** A CRC
# tem um oitavo (`SEPARACAO_LEGAL_BENS`, separação obrigatória por lei — ex:
# casamento de pessoa maior de 70 anos) que o SIRC **não enumera**. Por isso
# este de-para não reaproveita o da CRC (`crc_carga.REGIME_CASAMENTO`): os
# dois textos de entrada são os mesmos, mas os alvos não — reaproveitar
# produziria um valor que o XSD do SIRC recusa. Onde o texto do assento só
# resolve para «separação legal», o campo sai OMITIDO, e não forçado para
# `SEPARACAO_BENS` — são regimes juridicamente distintos, e escolher por
# semelhança seria assinar pelo delegatário.
REGIME_CASAMENTO_SIRC: dict[str, str] = {
    "COMUNHAO_PARCIAL": "COMUNHAO_PARCIAL",
    "COMUNHAO PARCIAL DE BENS": "COMUNHAO_PARCIAL",
    "COMUNHAO PARCIAL": "COMUNHAO_PARCIAL",
    "COMUNHAO_UNIVERSAL": "COMUNHAO_UNIVERSAL",
    "COMUNHAO UNIVERSAL DE BENS": "COMUNHAO_UNIVERSAL",
    "COMUNHAO UNIVERSAL": "COMUNHAO_UNIVERSAL",
    "SEPARACAO_TOTAL": "SEPARACAO_BENS",
    "SEPARACAO TOTAL DE BENS": "SEPARACAO_BENS",
    "SEPARACAO DE BENS": "SEPARACAO_BENS",
    "PARTICIPACAO_FINAL": "PARTICIPACAO_FINAL_AQUESTOS",
    "PARTICIPACAO FINAL NOS AQUESTOS": "PARTICIPACAO_FINAL_AQUESTOS",
    "OUTROS": "OUTROS", "OUTRO": "OUTROS",
}

# **"COMUNHÃO DE BENS", SEM QUALIFICAÇÃO, É A MESMA AMBIGUIDADE QUE A CRC JÁ
# RESOLVEU** — 292 dos 700 casamentos desta casa estão assim. Antes de
# 26/12/1977 (Lei do Divórcio) o regime legal supletivo era a comunhão
# UNIVERSAL; depois, a comunhão PARCIAL — é a mesma regra de
# `crc_carga._regime_resolvido`, aplicada aqui porque o ano decide sem
# adivinhar.
ANO_DA_LEI_DO_DIVORCIO_SIRC = 1977
_COMUNHAO_SEM_QUALIFICACAO_SIRC = "COMUNHAO DE BENS"


def _chave_regime(v: Any) -> str:
    import unicodedata
    t = " ".join(str(v or "").strip().upper().split())
    return "".join(c for c in unicodedata.normalize("NFD", t)
                   if unicodedata.category(c) != "Mn")


def regime_casamento_sirc(regime_bruto: Any, data_do_casamento: Any) -> str:
    """O `regimeCasamento` do SIRC para este texto — `""` quando não dá para
    saber. Só calcula.

    **Só resolve o que já bate com o dicionário, mais o caso de 1977** — a
    mesma régua de `crc_carga._regime_resolvido`, com o alvo do SIRC. Um
    texto que não é nenhum dos dois continua indefinido de propósito: o
    campo tem `minOccurs="0"` e nenhum marcador de ignorado — sai omitido, e
    não com um valor chutado.
    """
    chave = _chave_regime(regime_bruto)
    resolvido = REGIME_CASAMENTO_SIRC.get(chave)
    if resolvido:
        return resolvido
    if chave == _COMUNHAO_SEM_QUALIFICACAO_SIRC:
        ano = _texto(data_do_casamento)[:4]
        if ano.isdigit() and int(ano) >= ANO_DA_LEI_DO_DIVORCIO_SIRC:
            return "COMUNHAO_PARCIAL"
    return ""

# As tres coisas que o art. 225 manda mandar alem dos registros, com as regras
# de data do manual (secao 4.8).
ATOS_COM_DATA: dict[str, dict] = {
    "ANOTACAO": {
        "regra": "a data da anotação deve ser maior ou igual à do registro "
                 "civil e menor ou igual à data atual",
        "texto_minimo": 10, "texto_maximo": 1000},
    "AVERBACAO": {
        "regra": "a data da averbação deve ser maior ou igual à do registro e "
                 "menor ou igual à data atual; a data do motivo e a da sentença "
                 "devem ser menores ou iguais à da averbação",
        "texto_minimo": 10, "texto_maximo": 1000},
    "RETIFICACAO": {
        "regra": "a data da retificação deve ser maior ou igual à do registro "
                 "civil",
        "texto_minimo": 10, "texto_maximo": 1000},
}


# ------------------------------------------------ o vocabulario, que NAO e o da CRC
#
# MEDIDO NO MANUAL, e a diferenca importa: a CRC escreve `M`, `F` e `I`; o SIRC
# escreve a palavra inteira, e tem tres valores que a CRC nao tem. Usar um pelo
# outro produz arquivo bem formado que a Dataprev recusa.
SEXO = {
    "M": "MASCULINO", "F": "FEMININO",
    "MASCULINO": "MASCULINO", "FEMININO": "FEMININO",
    "NAO_BINARIO": "NAO_BINARIO", "OUTROS": "OUTROS",
    "NAO_DECLARADO": "NAO_DECLARADO", "IGNORADO": "IGNORADO",
}

# A DATA VAI EM dd/mm/aaaa, e nao no ISO do banco. Outra diferenca da CRC.
FORMATO_DA_DATA = "dd/mm/aaaa"

# ------------------------------------------- os vocabulários PRÓPRIOS do óbito
#
# **`corPele` NÃO TEM «IGNORADA»** — ao contrário do `COR_PELE` da própria CRC
# (`crc_carga.py`), que tem. Reaproveitar o de-para da CRC produziria um valor
# que este enum não conhece; por isso há um de-para SIRC próprio, e sem
# fallback de ignorado — quem não resolve aqui usa o marcador `corPeleIgnorada`.
#
# **AS DUAS GRAFIAS CORROMPIDAS DO ACERVO ENTRAM DE PROPÓSITO** — medidas em
# produção (14/09/2026): `cor_raca` tem `'IND�GENA'` e `'INDIG�NA'`,
# mojibake de «INDÍGENA»/«INDÍGENA» com um byte perdido na importação antiga.
# É a mesma correção que a CRC já aplica à grafia acentuada; aqui ela se
# estende às duas variantes corrompidas, porque `�` só pode ter vindo de
# um caractere acentuado que se perdeu — não é chute, é a única leitura que
# faz sentido do byte que sobrou.
COR_PELE_SIRC: dict[str, str] = {
    "BRANCA": "BRANCA", "PRETA": "PRETA", "AMARELA": "AMARELA",
    "PARDA": "PARDA", "INDIGENA": "INDIGENA", "INDÍGENA": "INDIGENA",
    "IND�GENA": "INDIGENA", "INDIG�NA": "INDIGENA",
}


def _estado_civil_sirc(bruto: Any) -> str:
    """O estado civil do falecido, no vocabulário do SIRC — que não é o da
    CRC: `estadoCivil` aqui só tem SOLTEIRO/CASADO/VIUVO/DIVORCIADO/SEPARADO,
    sem OUTROS nem IGNORADO. Só calcula.

    **MEDIDO CONTRA OS 21 VALORES DISTINTOS QUE O ACERVO TEM** em
    `rc_pessoas.estado_civil` do papel FALECIDO — inclusive variação de
    gênero (`CASADA`, `SOLTEIRA`), mojibake (`Vi�vo`) e frases inteiras
    (`"SOLTEIRO COM 67 ANOS 9 MESES E 20 DIAS"`). Por isso a regra é por
    RAIZ, procurada dentro do texto, e não por igualdade exata — igualdade
    exata perderia as frases longas do acervo antigo.

    Valor que não bate com raiz nenhuma volta vazio, e vira o marcador
    `estadoCivilIgnorado` — não se adivinha estado civil.
    """
    t = _texto(bruto).upper()
    if not t:
        return ""
    if "DIVORCIAD" in t:
        return "DIVORCIADO"
    if "SEPARAD" in t:
        return "SEPARADO"
    if "CASAD" in t:
        return "CASADO"
    if "SOLTEIR" in t:
        return "SOLTEIRO"
    # «viúvo/viúva» sobrevive à corrupção de acento («vi?vo») porque o «u» é
    # que se perde, não a posição do caractere — o padrão aceita qualquer
    # caractere no lugar do acento.
    if re.search(r"VI.?V[OA]", t):
        return "VIUVO"
    return ""


# `ibge_local_obito` e `ibge_natureza_obito` já são medidos e documentados no
# CLAUDE.md do projeto — o mesmo catálogo do IBGE/COPRE-GESIP que a remessa
# trimestral usa. O SIRC tem os SEUS PRÓPRIOS nomes para os mesmos códigos.
TIPO_LOCAL_OBITO_SIRC: dict[int, str] = {
    1: "HOSPITAL", 2: "OUTROS_SERVICOS_SAUDE", 3: "DOMICILIO",
    4: "VIA_PUBLICA", 5: "OUTROS",
}
TIPO_MORTE_SIRC: dict[int, str] = {1: "NATURAL", 2: "VIOLENTA"}

# **O NATIMORTO NÃO TEM ENVELOPE PRÓPRIO NO SIRC** — o manual diz, na seção
# 5.4: «para os casos em que o falecido seja um natimorto, o tipo do livro
# deve possuir o valor "5"». É o MESMO `registroObitoAbstrato`; só o
# `tipoLivro` muda, e ele já vem pronto da matrícula. O que diverge é só o
# nome do papel NESTA casa: `rc_assento.PAPEIS_DA_ESPECIE` chama o principal
# de `FALECIDO` no óbito e de `REGISTRADO` no natimorto.
PAPEL_PRINCIPAL_DO_OBITO: dict[str, str] = {
    "OBITO": "FALECIDO", "NATIMORTO": "REGISTRADO"}


def data_do_sirc(iso: Any) -> str:
    """A data como o SIRC a quer — `dd/mm/aaaa`. So calcula.

    O BANCO GUARDA `aaaa-mm-dd` E O SIRC QUER O CONTRARIO. Mandar o ISO produz
    um arquivo bem formado que a Dataprev recusa — e recusa o arquivo inteiro,
    e nao a linha.

    Data que nao esta na forma do banco volta **vazia**, e vazia vira marcador de
    ignorado la na frente: inventar um dia para uma data ilegivel seria afirmar
    ao INSS uma coisa que ninguem sabe.
    """
    bruto = _texto(iso)
    if len(bruto) < 10 or bruto[4] != "-" or bruto[7] != "-":
        return ""
    ano, mes, dia = bruto[:4], bruto[5:7], bruto[8:10]
    if not (ano + mes + dia).isdigit():
        return ""
    return f"{dia}/{mes}/{ano}"


# **`dataRegistro` NÃO É `dd/mm/aaaa` — É `xs:dateTime`, COM FUSO.** Achado
# em 13/09/2026, no exemplo real do manual (seção 7.1):
# `2023-11-30T00:00:00.000-03:00`. É `dataNascimento` que é `dd/mm/aaaa` (o
# tipo `data`, um `xs:string` com padrão próprio) — a confusão entre os dois
# tipos foi o que fez este módulo tratar `dataRegistro` como se fosse
# `dataNascimento`. O Maranhão não tem horário de verão desde 2019: o fuso é
# sempre `-03:00`, e não precisa de tabela.
FUSO_DO_MARANHAO = "-03:00"

# **O PADRÃO DE `horaNascimento` NO XSD** — só 00:00 a 23:59 existem.
# Achado na carga do acervo (14/09/2026): o texto digitado do .docx traz
# "24:00", "24:40", "19:68" — hora que não existe, e o XSD recusa o
# arquivo inteiro por causa disso. Ver `_registro`.
HORA_VALIDA = re.compile(r"([0-1][0-9]|2[0-3]):[0-5][0-9]")


def data_hora_sirc(iso: Any) -> str:
    """`dataRegistro` (e qualquer outro campo `xs:dateTime` do SIRC) — ISO
    completo, com hora e fuso. Só calcula.

    Sem hora no banco (`aaaa-mm-dd` puro), a meia-noite é a mesma convenção
    do exemplo do manual (`T00:00:00.000-03:00`) — não é hora inventada, é o
    que fazer quando só se sabe o dia.
    """
    bruto = _texto(iso)
    if len(bruto) < 10 or bruto[4] != "-" or bruto[7] != "-":
        return ""
    data = bruto[:10]
    if not data.replace("-", "").isdigit():
        return ""
    hora = "00:00:00"
    if len(bruto) >= 19 and bruto[10] == "T":
        candidata = bruto[11:19]
        if len(candidata) == 8 and candidata[2] == ":" and candidata[5] == ":":
            hora = candidata
    return f"{data}T{hora}.000{FUSO_DO_MARANHAO}"


# ------------------------------------------------ os marcadores de ignorado
#
# **MEDIDOS NO XSD DO MANUAL — 52 deles — E NAO CALCULADOS.** O nome do marcador
# concorda em genero com o SUBSTANTIVO do campo: `nomeIgnorado` mas
# `dataNascimentoIgnorada`, `sexoIgnorado` mas `horaNascimentoIgnorada`. Uma
# funcao que colasse «Ignorado» no fim do nome acertaria uns e erraria os outros
# — e erraria calada, porque o XML continua bem formado.
# **`"idade"` NÃO ENTRA AQUI, E ISSO CUSTOU 50 DE 398 ÓBITOS REAIS NA
# VALIDAÇÃO CONTRA O XSD** (14/09/2026). Uma entrada `"idade":
# "idadeIgnorada"` ficou aqui desde antes de o XSD do óbito ser lido — a
# mesma família de palpite que a nota de `"dataFalecimento"`, acima, já
# registra. `idade` (tipo `idadeFalecido`) é `minOccurs="0"` **sem par de
# ignorado nenhum** no `registroObitoAbstrato`: sozinho, sem marcador, como
# `eleitor`. `campo()` emitia `idadeIgnorada` sempre que a idade faltava, e a
# Central recusaria por elemento inesperado — `_registro_obito` usa `_tag()`
# direto, e só quando há valor.
MARCADOR_IGNORADO: dict[str, str] = {
    "nome": "nomeIgnorado",
    "sexo": "sexoIgnorado",
    "cpf": "cpfIgnorado",
    "corPele": "corPeleIgnorada",
    "estadoCivil": "estadoCivilIgnorado",
    "nacionalidade": "nacionalidadeIgnorada",
    "paisNascimento": "paisNascimentoIgnorado",
    "dataNascimento": "dataNascimentoIgnorada",
    "horaNascimento": "horaNascimentoIgnorada",
    "dataObito": "dataObitoIgnorada",
    "horaObito": "horaObitoIgnorada",
    "dataFalecimento": "dataFalecimentoIgnorada",
    # **`dataNascimentoFalecido` — o marcador certo veio só ao ler o XSD do
    # óbito (14/09/2026).** `dataFalecimentoIgnorada`, acima, foi um palpite
    # de sessão anterior que não corresponde a NENHUM campo real do
    # `registroObitoAbstrato` — o XSD chama o campo `dataNascimentoFalecido`
    # (é a data de NASCIMENTO do falecido, não a do óbito), e o marcador dele
    # é `dataNascimentoFalecidoIgnorada`. A entrada velha fica — não
    # atrapalha, porque nenhum campo se chama literalmente "dataFalecimento"
    # — mas o certo é este.
    "dataNascimentoFalecido": "dataNascimentoFalecidoIgnorada",
    "dataCelebracaoCasamento": "dataCelebracaoCasamentoIgnorada",
    "declaracaoObito": "declaracaoObitoIgnorada",
    "tipoMorte": "tipoMorteIgnorado",
    "tipoLocalObito": "tipoLocalObitoIgnorado",
    "nomeLocalObito": "nomeLocalObitoIgnorado",
    "nomeDeclarante": "nomeDeclaranteIgnorado",
    "nomeConjugePosCasamento": "nomeConjugePosCasamentoIgnorado",
    "causaMorteConhecida": "causaMorteConhecidaIgnorada",
    "logradouro": "logradouroIgnorado",
    "logradouroObito": "logradouroObitoIgnorado",
    "numeroLogradouro": "numeroLogradouroIgnorado",
    "codigoIBGEMunicipio": "codigoIBGEMunicipioIgnorado",
    "codigoIBGEUF": "codigoIBGEUFIgnorado",
    "codigoIBGEUFNaturalidade": "codigoIBGEUFNaturalidadeIgnorado",
    "codigoOcupacaoSDC": "codigoOcupacaoSDCIgnorado",
    "documentos": "documentosIgnorado",
    "lugarSepultamentoCemiterio": "lugarSepultamentoCemiterioIgnorado",
    "beneficiosPrevidenciarios": "beneficiosPrevidenciariosIgnorado",
    # **OS NOVE DE 09/10/2026, lidos no XSD do manual** (`registroNascimento-
    # Abstrato` e `registroObitoAbstrato`) depois que o SIRC-Web de produção
    # recusou o lote real pedindo «informado ou ignorado» para o endereço da
    # filiação, o do falecido e o do lugar do óbito.
    "codigoIBGEMunicipioFiliacao": "codigoIBGEMunicipioFiliacaoIgnorado",
    "codigoIBGEUFFiliacao": "codigoIBGEUFFiliacaoIgnorado",
    "logradouroFiliacao": "logradouroFiliacaoIgnorado",
    "numeroLogradouroFiliacao": "numeroLogradouroFiliacaoIgnorado",
    "codigoIBGEMunicipioLogradouro": "codigoIBGEMunicipioLogradouroIgnorado",
    "codigoIBGEMunicipioLogradouroObito":
        "codigoIBGEMunicipioLogradouroObitoIgnorado",
    "codigoIBGEUFLogradouro": "codigoIBGEUFLogradouroIgnorado",
    "codigoIBGEUFLogradouroObito": "codigoIBGEUFLogradouroObitoIgnorado",
    "numeroLogradouroObito": "numeroLogradouroObitoIgnorado",
    # **OS QUATRO DO ENDEREÇO DO CÔNJUGE (T063-C, 11/12/2026)**, lidos em
    # `conjugeAbstrato` (MovimentoCasamentoTO.xsd): o SIRC-Web recusou seis
    # casamentos de 2016 a 2022 da carga pedindo «informado ou ignorado» para o
    # logradouro, o número, o município e a UF de cada cônjuge. No cônjuge o
    # nome leva o sufixo `Conjuge`, e o marcador também.
    "logradouroConjuge": "logradouroConjugeIgnorado",
    "numeroLogradouroConjuge": "numeroLogradouroConjugeIgnorado",
    "codigoIBGEMunicipioLogradouroConjuge":
        "codigoIBGEMunicipioLogradouroConjugeIgnorado",
    "codigoIBGEUFLogradouroConjuge": "codigoIBGEUFLogradouroConjugeIgnorado",
}

# OS CAMPOS DO CÔNJUGE QUE A T063-C PASSOU A MANDAR (o dado OU o marcador), em
# `_conjuge`. A alteração do acervo os lê (`sirc_alteracao_acervo.comparar`):
# a inclusão anterior não levava nem um nem outro.
DADOS_DO_CONJUGE: tuple[str, ...] = (
    "codigoIBGEMunicipioLogradouroConjuge", "codigoIBGEUFLogradouroConjuge",
    "codigoOcupacaoSDC", "dataNascimento", "logradouroConjuge",
    "numeroLogradouroConjuge")
MARCADORES_DO_CONJUGE: tuple[str, ...] = tuple(
    MARCADOR_IGNORADO[c] for c in DADOS_DO_CONJUGE) + (
    "documentosConjugeIgnorado", "nomeConjugePosCasamentoIgnorado")


def _texto(v: Any) -> str:
    """O valor como texto, e vazio quando não há.

    USAR SEMPRE, E NUNCA O PADRÃO DO `get` — ele só vale quando a chave falta, e
    numa linha de banco ela existe sempre. `crc_carga` estourou em quatro
    lugares por isso, no primeiro ensaio contra dado real.

    **E NÃO SE ESCREVE `str(v or "")`, que é o reflexo.** Ele come o `0` junto
    com o `None`, porque zero é falso em Python — e aqui isso não é detalhe de
    estilo: o SIRC exige que campo sem valor leve o **marcador de ignorado**, de
    modo que uma quantidade zero, um número zero ou uma folha zero sairiam
    declarados ao INSS como «não sei», que é uma afirmação diferente de «zero».
    Peguei isso montando a declaração de inexistência, que é justamente o
    arquivo em que a quantidade é zero.
    """
    if v is None:
        return ""
    return str(v).strip()


# O TEXTO AO SIRC EM LATIN-1 — decisão D1 do titular, 15/12/2026 (T087).
#
#   O arquivo vai em UTF-8 (`CODIFICACAO`), mas o SIRC guarda o texto em
#   Latin-1: nos envios de 15/12/2026 o «—» das anotações virou «¿» lá. A
#   decisão: «trocar «—», «–», aspas curvas e «…» por equivalentes Latin-1
#   antes de qualquer envio ao SIRC.»
#   · UM LUGAR SÓ: `_tag`, por onde passa todo texto que este módulo escreve no
#     XML — a remessa do dia, a carga do acervo (.mrc) e a alteração (a tela A
#     e o robô montam por `montar`).
#   · O QUÊ: primeiro a forma NFC (a letra com o acento solto vira a letra
#     acentuada, que é Latin-1); depois «—» e «–» viram «-», «“» e «”» viram
#     «"», «‘» e «’» viram «'», e «…» vira «...».
#   · O RESTO que não é Latin-1 (seta, letra grega, «ỹ», «ẽ»...) vai como
#     está: a decisão é só sobre esses. Medido na réplica em 15/12/2026: estão
#     quase todos no teor e no `dados_json`, que não vão ao SIRC; nos nomes,
#     54 assentos e 94 pessoas.
#   · O BANCO NÃO MUDA, nem o `.mrc` já guardado (`sirc_carga_arquivo`, que se
#     confere pelo MD5 do arquivo): muda só o XML que se monta daqui em diante.
#   · A alteração do acervo compara a inclusão antiga (que pode ter o «—») com
#     a alteração já trocada: lá a comparação passa os dois lados por esta
#     mesma função (`sirc_alteracao_acervo.comparar`).
#   · O `nomeEspecial` continua decidido sobre o nome da ficha, como antes.
_PARA_O_LATIN1 = str.maketrans({
    "\u2014": "-",      # — travessão
    "\u2013": "-",      # – meia-risca
    "\u201c": '"',      # “
    "\u201d": '"',      # ”
    "\u2018": "'",      # ‘
    "\u2019": "'",      # ’
    "\u2026": "...",    # …
})


def texto_para_o_sirc(valor: Any) -> str:
    """O texto como vai ao SIRC: NFC, e os sinais da D1 trocados pelos de
    Latin-1 (ver acima). Só calcula; o resto fica como está."""
    return unicodedata.normalize("NFC", _texto(valor)).translate(_PARA_O_LATIN1)


def _tag(nome: str, valor: Any = "") -> str:
    return f"<{nome}>{escape(texto_para_o_sirc(valor))}</{nome}>"


def em_lotes(registros: list, tamanho: int = MAXIMO_DE_REGISTROS) -> list[list]:
    """Parte a remessa em lotes de no máximo 250. Só calcula.

    **NÃO É DETALHE DE TRANSPORTE.** «O arquivo deve conter no máximo 250
    Registros», e estourar não faz a Dataprev aceitar 250 e recusar o resto:
    ela recusa **o arquivo inteiro**.

    E entre um envio e outro há **um minuto** de intervalo mínimo — por isso o
    módulo devolve os lotes, e não os manda num laço apertado.
    """
    if tamanho < 1:
        raise SircError("O lote tem de ter ao menos um registro.")
    return [registros[i:i + tamanho]
            for i in range(0, len(registros), tamanho)] or [[]]


def cabe_no_arquivo(xml: str) -> dict:
    """Se o XML cabe no limite de tamanho. Só calcula.

    O LIMITE É EM BYTES, E NÃO EM CARACTERES — e a diferença aparece justamente
    aqui, onde quase todo nome tem acento: «JOSÉ» ocupa 5 bytes em UTF-8 e 4
    caracteres. Medir por caractere deixaria passar arquivo que a Dataprev
    recusa.
    """
    tamanho = len(xml.encode(CODIFICACAO))
    return {"bytes": tamanho, "cabe": tamanho <= MAXIMO_DE_BYTES,
            "limite": MAXIMO_DE_BYTES}


# ------------------------------------------- o arquivo para o SIRC-Web (.mrc)
#
# **O CAMINHO POR SENHA (`sirc_cliente.py`) NÃO PRECISA DISTO** — o Web
# Service recebe `conteudo` como texto XML puro, dentro do envelope SOAP
# (seção 2.3 do manual). Isto aqui é só para quem sobe o arquivo pelo
# **SIRC-Web, no navegador** (seção 2.2) — um caminho independente, que
# continua existindo para quando o Web Service não responder, ou enquanto
# a credencial dele não estiver liberada.
#
# **SEM ISTO, O ARQUIVO BAIXADO EM `.xml` SERIA RECUSADO NO UPLOAD** — a
# seção 3 do manual exige, nesta ordem: comprimir em GZIP (DEFLATE), cifrar
# com AES-128-ECB (PKCS#5, sem salt, chave = hash MD5 do CNS **sem zeros à
# esquerda**), e trocar a extensão para `.mrc`. Até 14/09/2026 o botão de
# baixar só entregava o XML cru — bem formado, mas num formato que o
# SIRC-Web nunca aceitaria.
#
# **VALIDADO BYTE A BYTE CONTRA O PRÓPRIO COMANDO QUE O MANUAL DÁ COMO
# EXEMPLO** (`openssl aes-128-ecb -k <cns sem zeros> -e -nosalt -md md5`):
# o OpenSSL 3.x mudou o KDF padrão de `-k` para SHA-256 sem o `-md md5`
# explícito — sem forçar o dígest, o comando do MANUAL (escrito numa época
# de OpenSSL mais antigo) já não bate mais com o OpenSSL de hoje. O `-md
# md5` é o que faz o exemplo do manual voltar a valer, e é o que este
# módulo reproduz.
def _chave_do_arquivo(cns: Any) -> bytes:
    """O hash MD5 do CNS **sem zeros à esquerda** — é o que a seção 3.3 do
    manual manda, e é literalmente o que o comando de exemplo do manual
    faz («o openssl já converte o CNS informado por default em um hash
    MD5»): o `-k <valor>` recebe o CNS como SENHA, não como chave pronta.
    """
    sem_zeros = _texto(cns).lstrip("0") or "0"
    return hashlib.md5(sem_zeros.encode("ascii")).digest()


# **O BYTE 9 DO CABEÇALHO DO GZIP DIZ QUE SISTEMA COMPRIMIU** (RFC 1952,
# campo OS) — e quem o escreve é o zlib da máquina: 10 no Windows, 19 no
# macOS, 3 no Linux; o Python 3.13 em diante escreve 255. Nenhum
# descompactador olha para ele, mas ele cai no PRIMEIRO bloco cifrado, e o
# mesmo XML dava um `.mrc` diferente em cada máquina — achado em 19/10/2026,
# quando a suíte rodou no Mac. Fica fixo o do Windows: é o que a produção
# sempre gerou, e é o que o openssl cifrou na validação byte a byte.
_SISTEMA_NO_GZIP = 10


def _comprimido(xml: str) -> bytes:
    """O XML em GZIP, byte a byte igual em qualquer máquina e a qualquer
    hora: `mtime=0` tira o relógio do cabeçalho, e o byte do sistema fica o
    do Windows (ver `_SISTEMA_NO_GZIP`). Só calcula."""
    gz = bytearray(gzip.compress(xml.encode(CODIFICACAO), mtime=0))
    gz[9] = _SISTEMA_NO_GZIP
    return bytes(gz)


def arquivo_mrc(xml: str, *, cns: Any) -> bytes:
    """O XML comprimido e cifrado, pronto para o upload manual no
    SIRC-Web. Só calcula — não grava nada, não fala com rede nenhuma.

    A ORDEM É COMPRIMIR, DEPOIS CIFRAR — inverter destruiria a
    compressão, porque texto cifrado não tem a repetição que o DEFLATE
    precisa para comprimir.

    **`mtime=0`** — sem isso, o cabeçalho do GZIP leva o instante da
    compressão, e o mesmo XML gera um `.mrc` diferente a cada chamada
    (só no primeiro bloco cifrado, por causa do ECB). A Central não liga
    para essa data, mas um arquivo que sai igual sempre que o conteúdo é
    igual é o que permite conferir/testar sem inventar tolerância. Pela
    mesma razão o byte do sistema no cabeçalho é fixo (`_comprimido`).
    """
    comprimido = _comprimido(xml)
    chave = _chave_do_arquivo(cns)
    enchedor = padding.PKCS7(128).padder()
    preenchido = enchedor.update(comprimido) + enchedor.finalize()
    cifrador = Cipher(algorithms.AES(chave), modes.ECB()).encryptor()
    return cifrador.update(preenchido) + cifrador.finalize()


def nome_do_arquivo_mrc(prefixo: str, numero: int) -> str:
    """O nome do arquivo pronto para upload — a extensão `.mrc` é
    obrigatória (seção 3.4): «quaisquer outras extensões serão ignoradas
    pelo SIRC». Só calcula."""
    return f"{prefixo}-{numero:03d}.mrc"


def pendentes_de_remessa(con,
                         limite: int = 20_000) -> list[dict]:
    """O que o SIRC ainda não recebeu, do mais antigo para o mais novo. Só lê.

    **O TETO ERA 500, E MENTIA CALADO** — o mesmo defeito da carga da CRC,
    achado no mesmo dia (13/09/2026): com o acervo em 280 assentos ele nunca
    mordia, e virou um corte disfarçado de total assim que o lote de 6.757
    chegou. Não é limite de desempenho — é número nunca revisto.

    DO MAIS ANTIGO PARA O MAIS NOVO, como as anotações e as comunicações — e
    aqui com mais razão que em qualquer outro lugar: **o prazo é de um dia
    útil**, e o que está esperando há mais tempo já estourou.

    LEVA AS SETE COISAS, e não só os registros. O art. 225 manda a relação «dos
    nascimentos, dos natimortos, dos casamentos, dos óbitos, **das averbações,
    das anotações e das retificações**» — e as três últimas moram em `rc_atos`,
    não em `rc_assentos`.

    **E O QUE VEIO DO ACERVO NÃO ENTRA.** Achado no ensaio contra a produção em
    30/08/2026: sem este filtro a lista devolvia **243 registros, o mais antigo
    de 12/10/1955** — numa tela que diz «o prazo é de 1 dia útil». Aquele
    nascimento apareceria como vinte e cinco mil dias em atraso, numa lista que o
    balcão não teria como zerar.

    O registro deles aconteceu há décadas, antes de o SIRC existir; o que
    aconteceu foi a **digitação**. A remessa é do que se **registrou**.

    > É a mesma precaução que `ibge_geracao.a_prestar` já tinha — e que eu não
    > pus aqui. Escrevi a regra num módulo e esqueci no irmão dele, no mesmo dia;
    > quem achou foi o ensaio contra o dado real, e não os 35 testes de mesa.
    >
    > **E a carga da CRC NÃO leva este filtro**, de propósito: lá os 243 estão
    > certos — a carga é *justamente* a do acervo histórico na Central.
    """
    bd = banco(con)
    achados: list[dict] = []
    marcadores = ",".join(["%s"] * len(ORIGENS_QUE_NAO_SE_REMETEM))

    # `regime_bens` NAS DUAS CONSULTAS desde 08/10/2026: `_registro_casamento`
    # lê `r["regime_bens"]`, e as consultas não o traziam — nenhum casamento
    # levava o regime ao SIRC (medido no 8366, comunhão parcial). Os testes
    # não pegavam porque montam o registro com uma consulta própria.

    for r in bd.ler(
            f"""SELECT id, id AS assento_id, especie AS tipo, numero, nome,
                      data_ato, data_fato, matricula, hora_fato, dnv,
                      cpf_registrado, regime_bens
                 FROM rc_assentos
                WHERE especie IN ('NASCIMENTO','NATIMORTO','CASAMENTO',
                                  'CASAMENTO_RELIGIOSO','OBITO')
                  AND COALESCE(situacao,'ATIVO') = 'ATIVO'
                  AND COALESCE(origem,'') NOT IN ({marcadores})
             ORDER BY data_ato NULLS FIRST, id LIMIT %s""",
            (*ORIGENS_QUE_NAO_SE_REMETEM, limite)):
        achados.append({**r, "onde": "rc_assentos"})

    # **OS TRES ATOS DA DIVISAO TRIPARTITE VIRAM UMA «ALTERAÇÃO» DO PRÓPRIO
    # REGISTRO — e não um envelope à parte.** Achado em 14/09/2026, lendo o
    # manual: «Alteração de Registro de Nascimento... Devem ser enviados
    # TODOS OS DADOS DO REGISTRO. Os campos que não forem enviados terão
    # seus valores considerados NULL» (seção 6.1, e o mesmo vale para
    # casamento e óbito). Não existe `registroAverbacaoInclusao` nenhum: o
    # que existe é `averbacoesNascimento`/`anotacoesNascimento`/
    # `retificacoesNascimento` (e os equivalentes) **dentro** do mesmo
    # `registroXAlteracao` que carrega o registro inteiro de novo.
    #
    # **POR ISSO OS ATOS DE UM MESMO ASSENTO SE AGRUPAM NUMA LINHA SÓ** — se
    # duas averbações pendessem sobre o mesmo nascimento e cada uma virasse
    # um envio separado, a segunda «Alteração» reenviaria o registro com
    # `dadosComplementares=NULL`, apagando a primeira: o manual diz que
    # campo ausente é NULL, e não «mantém o que já tinha».
    #
    # **E O ASSENTO CANCELADO NÃO VIRA ALTERAÇÃO** — achado em 02/10/2026,
    # no levantamento contra a produção. A busca dos assentos já exigia
    # `situacao='ATIVO'`; a dos atos não, e o assento 1231 (o termo
    # lavrado no livro físico errado) aparecia na remessa do dia como
    # «NASCIMENTO + AVERBACAO» — a averbação que ele tem é justamente a do
    # cancelamento. Mandar um `registroNascimentoAlteracao` de um termo
    # que nunca valeu afirmaria ao INSS um registro que não existe, e o
    # § 4º do art. 225 pune a informação inexata. O caminho de um termo
    # cancelado é `pendentes_de_cancelamento`, e só ele.
    # A NATUREZA, O TEOR E A DATA DO MOTIVO vão junto desde 09/12/2026: é
    # deles que `natureza_do_motivo` tira se a averbação é judicial (ver
    # «a DATA DO MOTIVO», mais abaixo). `data_motivo` é coluna nova
    # (`rc_schema.MIGRACOES`); onde ela ainda não existe, sai vazia — e a
    # averbação judicial fica retida, que é o lado seguro.
    data_motivo = ("a.data_motivo" if bd.tem_coluna("rc_atos", "data_motivo")
                   else "NULL")
    try:
        linhas = bd.ler(
                f"""SELECT s.*, a.id AS ato_id, a.tipo AS ato_tipo,
                          a.data_ato AS ato_data, a.fundamento AS ato_fundamento,
                          a.natureza AS ato_natureza, a.teor AS ato_teor,
                          {data_motivo} AS ato_data_motivo
                     FROM rc_atos a
                     JOIN rc_assentos s ON s.id = a.assento_id
                    WHERE a.tipo IN ('AVERBACAO','ANOTACAO','RETIFICACAO')
                      AND COALESCE(s.situacao,'ATIVO') = 'ATIVO'
                      AND COALESCE(s.origem,'') NOT IN ({marcadores})
                 ORDER BY s.id, a.data_ato NULLS FIRST, a.id""",
                (*ORIGENS_QUE_NAO_SE_REMETEM,))
        agrupados: dict[int, dict] = {}
        for r in linhas:
            d = dict(r)
            aid = d["id"]
            candidato = agrupados.get(aid)
            if candidato is None:
                # **`tipo` PASSA A SER A ESPÉCIE DO ASSENTO** (NASCIMENTO,
                # CASAMENTO, OBITO...), e não mais «AVERBACAO» — é o que
                # deixa `montar()` escolher o envelope certo, e `o_que_falta`
                # aplicar as MESMAS conferências (matrícula, nome do
                # falecido/cônjuge) que já valem para a Inclusão.
                candidato = {**d, "tipo": d.get("especie"),
                            "assento_id": aid, "onde": "rc_atos", "atos": []}
                agrupados[aid] = candidato
            candidato["atos"].append({
                "id": d["ato_id"], "tipo": d["ato_tipo"], "data_ato": d["ato_data"],
                "fundamento": d["ato_fundamento"], "natureza": d["ato_natureza"],
                "teor": d["ato_teor"], "data_motivo": d["ato_data_motivo"]})
        achados.extend(agrupados.values())
    except sqlite3.OperationalError:
        # Instalacao sem a coluna ainda. Nao derruba a lista dos assentos —
        # meia remessa e melhor que remessa nenhuma, e a falta fica visivel.
        pass

    # **A ORDENAÇÃO É PELA DATA DO ATO MAIS ANTIGO PENDENTE DE CADA GRUPO,
    # e não pela `data_ato` do registro** — que continua sendo a do
    # REGISTRO original (ela vai em `dataRegistro`, e sobrescrevê-la
    # confundiria a data do nascimento/casamento/óbito com a da averbação).
    def _chave_de_ordenacao(x: dict) -> tuple[str, int]:
        atos = x.get("atos")
        if atos:
            data = min(_texto(a.get("data_ato")) for a in atos)
        else:
            data = _texto(x.get("data_ato"))
        return (data, x.get("id") or 0)

    achados.sort(key=_chave_de_ordenacao)
    return achados[:limite]


def pendentes_de_carga_do_acervo(con,
                                 limite: int | None = None) -> list[dict]:
    """O acervo em .docx que o SIRC nunca recebeu — não é a remessa do dia.

    **DECISÃO DO OFICIAL EM 14/09/2026**: o lote de 6.757 assentos
    importados em .docx precisa subir ao SIRC, porque o E-Ofício nunca o
    enviou (papel antigo, digitado agora). Mesma forma de registro que
    `pendentes_de_remessa`, mas **sem o prazo de 1 dia útil** — aqui não há
    atraso a contar, porque não é isso que esta lista mede.

    Ver `ORIGENS_DA_CARGA_DO_ACERVO`: `IMPORTACAO`, e o `ARQUIVO` que veio
    da transcrição do livro de papel (`PREFIXO_DO_ACERVO_TRANSCRITO`,
    decisão de 17/11/2026). O E-Ofício e o resto do `ARQUIVO` ficam de fora
    até se confirmar se já cumpriram a obrigação sozinhos.

    **SEM TETO DESDE 10/12/2026 (PRJ-06, fase 7).** O de 20.000 era o da
    remessa, copiado: o acervo passou dele, a lista parou em 04/06/2013 e
    1.887 assentos ficaram de fora sem a tela dizer. `limite` só corta quando
    quem chama pede.
    """
    bd = banco(con)
    achados: list[dict] = []
    marcadores = ",".join(["%s"] * len(ORIGENS_DA_CARGA_DO_ACERVO))

    for r in bd.ler(
            f"""SELECT id, id AS assento_id, especie AS tipo, numero, nome,
                      data_ato, data_fato, matricula, hora_fato, dnv,
                      cpf_registrado, regime_bens
                 FROM rc_assentos
                WHERE especie IN ('NASCIMENTO','NATIMORTO','CASAMENTO',
                                  'CASAMENTO_RELIGIOSO','OBITO')
                  AND COALESCE(situacao,'ATIVO') = 'ATIVO'
                  AND (COALESCE(origem,'') IN ({marcadores})
                       OR (origem = %s AND (origem_chave LIKE %s
                                            OR dados_json LIKE %s)))
             ORDER BY data_ato NULLS FIRST, id
             {"" if limite is None else "LIMIT %s"}""",
            (*ORIGENS_DA_CARGA_DO_ACERVO, ORIGEM_DO_ACERVO_TRANSCRITO,
             PREFIXO_DO_ACERVO_TRANSCRITO + "%",
             "%" + MARCA_DO_PACOTE_TRANSCRITO + "%",
             *(() if limite is None else (limite,)))):
        achados.append({**r, "onde": "rc_assentos"})

    achados.sort(key=lambda x: (_texto(x.get("data_ato")), x.get("id") or 0))
    return achados[:limite]


def quantos_ficam_de_fora_pelo_acervo(con) -> int:
    """Quantos assentos do acervo (EOFICIO/ARQUIVO/IMPORTACAO) NÃO entram na
    lista de pendentes — só para a tela dizer o número, e não deixar um
    filtro forte parecer sistema perdendo registro.

    **RELATO DO OFICIAL EM 13/09/2026: "remessa sirc não aparece todos
    registros do sistema para envio".** A lista caiu de milhares para 3
    depois do conserto do vazamento do acervo — certo, porque o SIRC conta
    o prazo do REGISTRO, e o acervo foi registrado há décadas —, mas a tela
    não dizia isso: um número pequeno sem explicação lê como defeito.
    """
    marcadores = ",".join(["%s"] * len(ORIGENS_QUE_NAO_SE_REMETEM))
    return int(banco(con).valor(
        f"""SELECT COUNT(*) AS n FROM rc_assentos
             WHERE especie IN ('NASCIMENTO','NATIMORTO','CASAMENTO',
                               'CASAMENTO_RELIGIOSO','OBITO')
               AND COALESCE(situacao,'ATIVO') = 'ATIVO'
               AND COALESCE(origem,'') IN ({marcadores})""",
        ORIGENS_QUE_NAO_SE_REMETEM))


# **NENHUMA ESPÉCIE ESTÁ PRONTA PARA SAIR AINDA — e isso só se soube
# validando contra o XSD de verdade, não lendo por cima.** Achado em
# 13/09/2026, pedido do oficial: "arrumar os que pudermos e não enviar os
# que não puderem ser arrumados".
#
# A primeira passada corrigiu os NOVE campos da base comum (`registroCivil`
# — `acervo`, `anoRegistro`, `codServentia`, `dvMatricula`, `folha`,
# `numeroLivro`, `termo`, `tipoLivro`, `tipoServico`, todos derivados da
# matrícula) e as duas `filiacoesNascimento` (`minOccurs="2"`, e o módulo não
# montava nenhuma) — e pareceu pronta. **A VALIDAÇÃO CONTRA O XSD DE VERDADE
# (extraído do próprio manual) DESMENTIU:**
#
#   1. **O ENVELOPE INTEIRO ESTAVA ERRADO.** O manual mostra o exemplo real
#      (seção 7.1): a raiz é `<movimentoNascimentoTO><versaoLayoutNascimento>
#      5.0</versaoLayoutNascimento><registroNascimentoInclusao>…`, e este
#      módulo produzia `<movimento><cns>…</cns>…<registros><registro>` — um
#      formato inventado, sem apoio no manual. **Reconstruído** — `montar()`
#      monta `movimentoNascimentoTO` de verdade, e o registro individual é
#      `registroNascimentoInclusao`, não mais o `<registro><tipo>` genérico.
#
#   2. **`dataRegistro` NÃO É `dd/mm/aaaa` — é `xs:dateTime` com fuso.** O
#      exemplo do manual traz `2023-11-30T00:00:00.000-03:00`; a `data` de
#      `dataNascimento` (outro tipo do XSD, só essa é `dd/mm/aaaa`) é que
#      confundiu a leitura anterior. É a mesma família do erro que o
#      `crc_carga.py` já documentou («dois envelopes, dois formatos», ali
#      entre a CRC e o SIRC — aqui é DENTRO do próprio SIRC, entre dois tipos
#      de data diferentes). **Corrigido** — `data_hora_sirc()`.
#
#   3. A ORDEM DOS CAMPOS DENTRO DE CADA `<xs:sequence>` IMPORTA — e nem
#      todos os campos que este módulo monta estavam na ordem certa.
#      **Corrigida** em `_registro()`, na ordem em que `registroCivil` e
#      `registroNascimentoAbstrato` declaram cada campo.
#
# **CONFERIDO CONTRA O XSD EXTRAÍDO DO PRÓPRIO MANUAL** (não só lido por
# cima): um registro de nascimento montado por este módulo, com dado real
# da produção, valida contra `registroNascimento` sem erro nenhum.
#
# **CASAMENTO ENTROU EM 14/09/2026** — medido contra o XSD extraído do
# manual (`registroCasamento`, seção 8.3), com a mesma disciplina do
# nascimento: base `registroCivil` idêntica, `filiacoesConjuge` com
# `minOccurs="2"` (duas ocorrências sempre, um genitor pode vir marcado
# ignorado), `sexoConjuge` com o MESMO enum de `SEXO` já medido aqui, e
# `regimeCasamento` com enum PRÓPRIO — ver `REGIME_CASAMENTO_SIRC`.
#
# **ÓBITO ENTROU EM 14/09/2026** — medido contra o XSD extraído do manual
# (`registroObitoAbstrato`, seção do óbito), com a mesma disciplina do
# casamento: base `registroCivil` idêntica, `filiacoesObito` com
# `minOccurs="2"` (mesma regra de `filiacoesNascimento`), `sexo`/`estadoCivil`
# do falecido em vocabulário PRÓPRIO (`estadoCivil` do SIRC não tem
# OUTROS/IGNORADO, ao contrário do da CRC), e `corPele` também com
# vocabulário próprio (sem «IGNORADA»). **NÃO INVENTA O QUE NÃO MEDIU**: os
# campos de endereço do falecido/local do óbito, ocupação e país estrangeiro
# não têm coluna nesta casa e saem OMITIDOS — não por semelhança.
#
# **NATIMORTO ENTROU EM 14/09/2026, e não com envelope próprio** — o manual
# diz na seção 5.4: «para os casos em que o falecido seja um natimorto, o
# tipo do livro deve possuir o valor "5"». Não há `registroNatimorto` no
# XSD: é o MESMO `registroObitoAbstrato`, e `_registro_obito()` já monta o
# `tipoLivro` certo (vem da matrícula, e `LIVRO_DA_ESPECIE["NATIMORTO"]` já
# é `"5"`). O que muda é só o papel da casa que guarda o nome — ver
# `PAPEL_PRINCIPAL_DO_OBITO`. **Sem registro real para validar em escala**
# (zero natimortos em produção nesta serventia), a garantia aqui é a letra
# do manual, não a medição contra dado real — diferente do óbito e do
# casamento, que validaram centenas.
#
# **OS TRÊS ATOS DA DIVISÃO TRIPARTITE (averbação/anotação/retificação)
# ENTRARAM EM 14/09/2026 — como ALTERAÇÃO do próprio registro, e não como
# envelope à parte.** O manual (seção 6.1) diz que uma averbação/anotação/
# retificação se manda reenviando TODO o registro dentro de
# `registroXAlteracao`, com o bloco (`averbacoesNascimento`, etc.)
# embutido — ver `pendentes_de_remessa` e `_bloco_dos_atos`. Por isso a
# lista abaixo continua sendo a de ESPÉCIE (nascimento/casamento/óbito), e
# não a de tipo de ato: um ato sobre uma espécie ainda sem envelope (hoje,
# nenhuma) continuaria retido pelo motivo de baixo.
ESPECIES_PRONTAS_PARA_O_SIRC: tuple[str, ...] = ("NASCIMENTO", "CASAMENTO",
                                                 "CASAMENTO_RELIGIOSO",
                                                 "OBITO", "NATIMORTO")


# **O LOCAL DO NASCIMENTO É OBRIGATÓRIO PARA O SIRC — medido em 06/10/2026 no
# próprio SIRC-Web.** O XSD o declara `minOccurs="0"` (`local`, enum
# UNIDADE_SAUDE / FORA_UNIDADE_SAUDE) e por isso este módulo o omitia; o
# «Relatório de Movimentos com Erro» da casa mostra os termos 19572 a 19575
# recusados em 22/09 e de novo em 30/09 com «Dados Obrigatórios não
# informados: local» — e as cargas do acervo de 13/09 com o mesmo erro. O
# XSD diz o que cabe; quem diz o que é obrigatório é a Central.
#
# O de-para sai do catálogo do IBGE que a casa já guarda
# (`ibge_local_nascimento`, `ibge_remessa.LOCAL_DO_NASCIMENTO`): hospital e
# outro estabelecimento de saúde são unidade de saúde; domicílio e «outros»
# são fora dela. «Ignorado» (9) e vazio NÃO viram nenhum dos dois — o XSD não
# traz marcador de local ignorado, e escolher um lado seria afirmar o que
# ninguém informou. Ficam retidos, dizendo onde se informa.
LOCAL_NASCIMENTO_SIRC: dict[int, str] = {
    1: "UNIDADE_SAUDE",
    2: "UNIDADE_SAUDE",
    3: "FORA_UNIDADE_SAUDE",
    5: "FORA_UNIDADE_SAUDE",
}


def _codigo_local_nascimento(con,
                             r: dict) -> int | None:
    if "ibge_local_nascimento" in r:
        bruto = r.get("ibge_local_nascimento")
    elif con is not None and r.get("assento_id") is not None:
        try:
            linha = banco(con).um(
                "SELECT ibge_local_nascimento FROM rc_assentos WHERE id = %s",
                (r.get("assento_id"),))
        except sqlite3.OperationalError:
            linha = None
        bruto = linha["ibge_local_nascimento"] if linha else None
    else:
        return None
    try:
        return int(bruto)
    except (TypeError, ValueError):
        return None


# ------------------------------------------ o que o SIRC-Web de produção cobra
#
# **O VALIDADOR DE PRODUÇÃO COBRA MAIS QUE OS «CAMPOS MÍNIMOS» DO MANUAL** —
# medido em 09/10/2026, subindo o lote real pelo SIRC-Web: 5 nascimentos e 1
# óbito recusados inteiros, todos por campo «que deve ser informado ou
# ignorado» — o município do nascimento, a data/idade, a profissão e o CPF de
# cada genitor, o endereço da filiação; no óbito, o endereço do falecido e o
# número/município/UF do lugar do óbito, a nacionalidade e os benefícios. O
# manual avisa («de acordo com as regras de negócio do sistema, outros campos
# podem se tornar obrigatórios»), e esta é a lista medida.
#
# **E O DADO ESTAVA NO SISTEMA**: endereço, CPF, data de nascimento e
# naturalidade dos genitores em `rc_pessoas`; a cidade do parto em
# `rc_assentos.local_fato_endereco`. O montador é que não os levava.

def _coluna_do_assento(con, r: dict,
                       coluna: str) -> Any:
    """Uma coluna de `rc_assentos` — da linha que veio, ou do banco.

    **A CONSULTA DOS PENDENTES TRAZ SÓ PARTE DAS COLUNAS** (é a mesma família
    do `regime_bens` de 08/10/2026): o óbito saía com o lugar, a causa, a
    natureza e o número da DO «ignorados» embora preenchidos no assento.
    Ler daqui vale para a consulta que veio curta e para o teste que monta o
    registro à mão — a forma de `_codigo_local_nascimento`."""
    if coluna in r:
        return r.get(coluna)
    if con is None or r.get("assento_id") is None:
        return None
    try:
        return banco(con).valor(
            f"SELECT {coluna} FROM rc_assentos WHERE id = %s",
            (r.get("assento_id"),))
    except sqlite3.OperationalError:
        return None


_NUMERO_DO_ENDERECO = re.compile(
    r"^(?:n[ºo°]?\.?\s*º?|n[uú]mero)?\s*(\d+[A-Za-z]?|s\s*/\s*n)\.?$", re.I)


def _endereco_em_partes(texto: Any) -> dict:
    """Um endereço escrito numa linha só, partido nas vírgulas. Só calcula.

    Medido nos assentos de 2026: «Rua 10, n.º 12, Vila Angical»,
    «Rua Sebastião, 12», «Povoado Corcovado, s/n» e, no lugar do fato,
    «Avenida Bernardo Sayão, nº 2640, Nova Imperatriz, Imperatriz/MA». A
    primeira parte é o logradouro; a que é só número (ou «s/n») é o número; a
    última com barra é «Cidade/UF»; o que sobra no meio é o bairro. **Não
    adivinha**: o que não se acha volta vazio, e vira «ignorado» no XML."""
    partes = [p.strip() for p in _texto(texto).split(",") if p.strip()]
    saida = {"logradouro": "", "numero": "", "bairro": "",
             "cidade": "", "uf": ""}
    if not partes:
        return saida
    saida["logradouro"] = partes[0]
    resto = partes[1:]
    if resto and re.fullmatch(r"[^/]+/\s*[A-Za-z]{2}\.?", resto[-1]):
        cidade, uf = resto.pop().split("/", 1)
        saida["cidade"], saida["uf"] = cidade.strip(), uf.strip(" .").upper()
    meio = []
    for p in resto:
        m = _NUMERO_DO_ENDERECO.match(p)
        if m and not saida["numero"]:
            saida["numero"] = "S/N" if "/" in m.group(1) else m.group(1)
        else:
            meio.append(p)
    saida["bairro"] = ", ".join(meio)
    return saida


def _municipio_sirc(con, cidade: Any,
                    uf: Any) -> tuple[str, str]:
    """(código do município NO SIRC, código da UF) — ou ("", "") se não achou.

    A MESMA BUSCA da remessa do IBGE e da carga da CRC (`ibge_geracao.lugar`,
    contra `ib_municipios`), e não uma cópia: a regra de ambiguidade («sem
    UF, só vale se o nome for único no Brasil») mora lá.

    **NO SIRC O CÓDIGO TEM SEIS DÍGITOS — o do IBGE SEM o verificador.**
    Medido em 09/10/2026: o validador recusou `2105302` (Imperatriz) e
    `2198765` (Cidade Exemplo) como «Código IBGE … inválido», e todos os
    exemplos do manual têm seis (`314230`, `251540`, `120001`). É o mesmo
    município da CRC e do e-Proclamas, noutra forma — os sete menos o último."""
    nome = _texto(cidade).split("/")[0].strip(" .")
    if con is None or not nome:
        return "", ""
    achado = IBG.lugar(con, nome, _texto(uf).strip(" .").upper())
    if not achado.get("achou"):
        return "", ""
    return achado["codigo_ibge"][:6], achado["uf"]


# A NACIONALIDADE É CÓDIGO DO SDC (TB0085), e o único medido é o do Brasil:
# `76`, nos exemplos do próprio manual (seção 8, «nacionalidade 76» ao lado de
# «paisNascimento 76»). Outra nacionalidade sai ignorada — não se escolhe
# código de país por semelhança de nome.
NACIONALIDADE_BRASIL_SIRC = 76


def _nacionalidade_sirc(texto: Any) -> str:
    t = _texto(texto).lower()
    return str(NACIONALIDADE_BRASIL_SIRC) if t.startswith("brasileir") else ""


def _cpf_da_pessoa(pessoa: dict) -> str:
    """O CPF de 11 dígitos que passa no módulo 11, ou vazio. O SIRC confere o
    dígito (seção 4, «CPF: verificado de acordo com algoritmo módulo 11»), e
    um CPF que não passa derrubaria o registro inteiro."""
    if _texto(pessoa.get("documento_tipo")).upper() not in ("", "CPF"):
        return ""
    n = "".join(c for c in _texto(pessoa.get("documento_numero"))
                if c.isdigit())
    return n if len(n) == 11 and _cpf_valido(n) else ""


def _cpf_declarado(pessoa: dict) -> str:
    """O CPF, só quando a ficha diz que o documento é CPF. Só calcula.

    **A CNH TEM 11 DÍGITOS, E SAÍA COMO CPF — 30/11/2026**, no cônjuge, no
    falecido e no declarante: ninguém olhava `documento_tipo`. Número sem o
    tipo declarado também não sai.
    """
    if _texto(pessoa.get("documento_tipo")).upper() != "CPF":
        return ""
    return _cpf_da_pessoa(pessoa)


def o_que_falta(con, registro: dict) -> list[str]:
    """O que impede este registro de ir ao SIRC. Só calcula.

    A CONFERENCIA VEM ANTES DO ARQUIVO, e aqui ela vale mais que em qualquer
    outro lugar: o § 4º pune **o fornecimento de informação inexata** com a
    penalidade do art. 92 da Lei 8.212 **e ação regressiva do INSS**. Mandar
    errado é pior que não mandar.
    """
    faltas: list[str] = []
    if not _texto(registro.get("data_ato")):
        faltas.append("a data do ato")
    if not _texto(registro.get("nome")):
        faltas.append("o nome")
    tipo = _texto(registro.get("tipo")).upper()

    # **A REGRA DE DATA DOS TRÊS ATOS (seção 4.8 do manual) SE APLICA A CADA
    # UM DENTRO DE `atos`** — desde 14/09/2026 `tipo` é a ESPÉCIE do
    # registro (NASCIMENTO/CASAMENTO/OBITO), e não mais «AVERBACAO» — ver
    # `pendentes_de_remessa`. Um registro pode carregar várias averbações
    # pendentes juntas, e cada uma tem a própria data para conferir.
    for ato in registro.get("atos", []) or []:
        tipo_ato = _texto(ato.get("tipo")).upper()
        if tipo_ato in ATOS_COM_DATA and not _texto(ato.get("data_ato")):
            faltas.append(ATOS_COM_DATA[tipo_ato]["regra"])
        # A DATA DO MOTIVO (09/12/2026): a averbação judicial sem a data da
        # sentença não vai — ver `falta_da_data_do_motivo`.
        falta = falta_da_data_do_motivo(ato, registro.get("assento_id"))
        if falta:
            faltas.append(falta)
        # O ATO SEM FUNDAMENTO (T061): ver `falta_do_fundamento`.
        falta = falta_do_fundamento(tipo, ato, registro.get("assento_id"))
        if falta:
            faltas.append(falta)

    if tipo and tipo not in ESPECIES_PRONTAS_PARA_O_SIRC:
        faltas.append(
            f"o envelope de {tipo.lower()} para o SIRC ainda não foi "
            f"construído contra o XSD do manual — fica retido para não "
            f"sair incompleto")
        return faltas

    matricula = _texto(registro.get("matricula"))
    if not matricula:
        faltas.append("a matrícula de 32 dígitos")
    else:
        try:
            RCM.partes(matricula)
        except RCM.MatriculaError as erro:
            faltas.append(f"a matrícula não bate com o formato: {erro}")

    # **O FATO NÃO VEM DEPOIS DO REGISTRO** — a mesma régua de
    #   `crc_carga.o_que_falta`, que já retinha. Medido em 08/10/2026 no
    #   casamento 8366: celebração 08/10 e registro 07/10 — a CRC retinha e o
    #   SIRC mandava. Duas réguas para o mesmo dado divergem; e aqui o § 4º
    #   pune informação inexata.
    if tipo in ("NASCIMENTO", "NATIMORTO", "CASAMENTO", "CASAMENTO_RELIGIOSO"):
        fato = _data_iso(registro.get("data_fato"))
        ato = _data_iso(registro.get("data_ato"))
        if fato and ato and fato > ato:
            rotulo = ("do nascimento" if tipo in ("NASCIMENTO", "NATIMORTO")
                      else "da celebração")
            faltas.append(
                f"a data {rotulo} ({fato[8:10]}/{fato[5:7]}/{fato[:4]}) é "
                f"depois da data do registro ({ato[8:10]}/{ato[5:7]}/{ato[:4]}) "
                "— isso não é possível, e é sinal de que uma das duas datas "
                "está errada no assento. Confira contra o livro de papel "
                "antes de mandar")

    if tipo == "NASCIMENTO" and con is not None and (
            _codigo_local_nascimento(con, registro)
            not in LOCAL_NASCIMENTO_SIRC):
        faltas.append(
            "o local do nascimento (estabelecimento de saúde ou fora dele) — "
            "o SIRC recusa o registro sem ele; informe «Onde nasceu» em "
            "«Editar informações» na ficha do assento")

    # **O CASAMENTO EXIGE OS DOIS NOMES, medido no XSD e nos OBRIGATORIOS do
    # manual técnico** (`NOMECONJUGE1`, `NOMECONJUGE2`) — o SIRC não tem
    # marcador de ignorado para o nome do próprio cônjuge (só para o dos
    # genitores, dentro de `filiacoesConjuge`): um casamento sem um dos dois
    # nomes não é um casamento, e não há «cônjuge ignorado» no manual.
    if tipo in ("CASAMENTO", "CASAMENTO_RELIGIOSO") and con is not None:
        assento_id = registro.get("assento_id")
        pessoas = ({p["papel"]: dict(p) for p in
                   RCA.pessoas_do_assento(con, assento_id,
                                          ("NUBENTE1", "NUBENTE2"))}
                  if assento_id is not None else {})
        for papel, rotulo in (("NUBENTE1", "primeiro"),
                              ("NUBENTE2", "segundo")):
            if not _texto(pessoas.get(papel, {}).get("nome")):
                faltas.append(f"o nome do {rotulo} cônjuge")

    # **ÓBITO E NATIMORTO EXIGEM O NOME DO PRINCIPAL** — sem marcador de
    # ignorado possível para o registro inteiro (é a própria identidade do
    # ato), na mesma lógica do nome do cônjuge no casamento. O papel que
    # guarda esse nome muda com a espécie (`FALECIDO` no óbito,
    # `REGISTRADO` no natimorto — ver `PAPEL_PRINCIPAL_DO_OBITO`).
    if tipo in PAPEL_PRINCIPAL_DO_OBITO and con is not None:
        assento_id = registro.get("assento_id")
        papel = PAPEL_PRINCIPAL_DO_OBITO[tipo]
        achados = ([] if assento_id is None else
                   RCA.pessoas_do_assento(con, assento_id, (papel,)))
        principal = dict(achados[0]) if achados else {}
        rotulo = "falecido" if tipo == "OBITO" else "natimorto"
        if not _texto(principal.get("nome")):
            faltas.append(f"o nome do {rotulo}")

    return faltas


def _e_do_papel_antigo(con, registro: dict) -> bool:
    """Se o assento é a carga do papel antigo (`pendentes_de_carga_do_acervo`)."""
    origem = _texto(_coluna_do_assento(con, registro, "origem")).upper()
    return origem in ORIGENS_DA_CARGA_DO_ACERVO or e_papel_transcrito({
        c: _coluna_do_assento(con, registro, c)
        for c in ("origem", "origem_chave", "dados_json")})


def _cpfs(con, registro: dict) -> dict[str, dict]:
    """O CPF do falecido ou dos cônjuges, com a fonte e o que conferir. Só lê.

    **O CPF ESTAVA NO SISTEMA E SAÍA «IGNORADO» — 01/12/2026** (ver
    `rc_cpf_das_cargas`): a ficha guarda um documento só, e nela estava o RG ou
    a CNH.
    """
    tipo = _texto(registro.get("tipo")).upper()
    assento_id = registro.get("assento_id")
    if (con is None or assento_id is None
            or tipo not in ("OBITO", "CASAMENTO", "CASAMENTO_RELIGIOSO")):
        return {}
    pessoas: dict[str, dict] = {}
    for p in RCA.pessoas_do_assento(con, assento_id):
        pessoas.setdefault(_texto(p["papel"]).upper(), dict(p))
    return CPFS.do_assento(con, {
        "tipo": tipo, "assento_id": assento_id,
        "cpf_registrado": (_coluna_do_assento(con, registro, "cpf_registrado")
                           if tipo == "OBITO" else "")}, pessoas)


def cpf_a_conferir(con, registro: dict) -> list[str]:
    """O que conferir no CPF deste registro. Só lê. **Avisa, e não retém.**"""
    return CPFS.avisos(_cpfs(con, registro))


def faltas_so_da_remessa(con, registro: dict) -> list[str]:
    """O que retém o óbito NA REMESSA, sem recusar a lavratura. Só lê.

    **O CAMPO EM BRANCO SAÍA «IGNORADO» — 30/11/2026.** O manual admite
    ignorar a natureza e o estado civil «quando a informação não existir»
    (seção 6.2), e o XSD tem o marcador dos dois; branco na ficha é pergunta
    que ninguém respondeu. A CRC já retinha (`crc_carga.faltas_so_da_carga`,
    RC006), e o § 4º do art. 225 pune a informação inexata.

    FICA FORA DE `o_que_falta` pela mesma razão da CRC: aquela lista também
    recusa a LAVRATURA, e o óbito do bebê e o da pessoa não identificada se
    lavram sem os dois. E NÃO ALCANÇA O PAPEL ANTIGO: ali o livro não traz a
    natureza, a informação não existe, e o marcador é a resposta certa.
    """
    if (con is None or _texto(registro.get("tipo")).upper() != "OBITO"
            or _e_do_papel_antigo(con, registro)):
        return []
    faltas: list[str] = []
    if not _texto(_coluna_do_assento(con, registro, "ibge_natureza_obito")):
        faltas.append(
            "a natureza do óbito (natural, violenta ou ignorada) — o campo "
            "está em branco, e sairia como «ignorado» sem ninguém ter dito. "
            "Informe em «Editar informações» na ficha; «ignorado» também é "
            "resposta")
    assento_id = registro.get("assento_id")
    falecido = ([] if assento_id is None else
                RCA.pessoas_do_assento(con, assento_id, ("FALECIDO",)))
    if not _texto(falecido[0]["estado_civil"] if falecido else ""):
        faltas.append(
            "o estado civil do falecido — o campo está em branco, e sairia "
            "como «ignorado» sem ninguém ter dito. Informe em «Editar "
            "informações» na ficha: solteiro, para a criança; «ignorado», se "
            "ninguém sabe")
    # **A NATURALIDADE DO FALECIDO — 10/12/2026 (T060).** O primeiro óbito
    # enviado pela API (assento 23832) foi ACEITO e caiu na pendência
    # «Dados Obrigatórios Incompletos — Naturalidade»: o XSD a tem como
    # opcional, e o SIRC só a cobra depois. A ficha a tinha; o montador não a
    # levava. Agora vai — e quem não a tem, ou tem um município que a tabela
    # do IBGE não acha (`_municipio_sirc`), fica retido aqui, antes de sair
    # aceito e pendente. A naturalidade dos PAIS não se cobra.
    ficha = dict(falecido[0]) if falecido else {}
    cidade = _texto(ficha.get("naturalidade_cidade"))
    uf = _texto(ficha.get("naturalidade_uf"))
    if not cidade:
        faltas.append(
            "a naturalidade do falecido (cidade e UF) — o campo está em "
            "branco, e o SIRC aceita o óbito sem ela, mas o põe na pendência "
            "«Dados obrigatórios incompletos — Naturalidade». Informe em "
            "«Editar informações» na ficha")
    elif not _municipio_sirc(con, cidade, uf)[0]:
        faltas.append(
            f"a naturalidade do falecido («{cidade}"
            f"{'/' + uf if uf and '/' not in cidade else ''}») não se acha na "
            "tabela de municípios do IBGE — sem o código do município, o SIRC "
            "põe o óbito na pendência «Dados obrigatórios incompletos — "
            "Naturalidade». Confira o nome da cidade e a UF em «Editar "
            "informações» na ficha")
    return faltas


def campo(nome: str, valor: Any = "") -> str:
    """Um campo do SIRC — o valor, OU o marcador de ignorado. Nunca os dois.

    **É AQUI QUE ESTE ENVELOPE SE SEPARA DO DA CRC**, e é a razão de haver dois
    montadores e não uma montagem que sirva aos dois:

        «Quando um campo não estiver informado, o marcador de campo ignorado
         **deve** ser informado. Analogamente, o marcador **não pode** estar
         informado quando houver preenchimento do campo.»

    Na CRC, tag em branco já quer dizer «nulo ou Ignorado(a)» e basta deixá-la
    vazia. Aqui, tag vazia é campo **mal preenchido**. Uma montagem única
    acertaria um envelope e erraria o outro exatamente onde o dado falta — que é
    onde os dois discordam.

    **O MARCADOR NÃO SE CALCULA**: ele vem da tabela medida, porque concorda em
    gênero com o substantivo do campo. Campo sem marcador conhecido sai só com o
    valor, e sai **vazio** quando não há — deixar de sair produziria um XML sem o
    elemento, que é uma terceira coisa que o manual não prevê.
    """
    texto = _texto(valor)
    if texto:
        return _tag(nome, texto)
    marcador = MARCADOR_IGNORADO.get(nome)
    if marcador:
        return _tag(marcador, "true")
    return _tag(nome)


# ------------------------------- o nome que não é nome, e o nome especial
#
# **RECUSA REAL DO SIRC-Web (dezembro de 2026), num nascimento com termo de
# paternidade negativo:** «Filiação 1: O nome deve ser marcado como
# especial.||Filiação 1: Nome Especial foi encontrado: DECLARADO, NÃO.» O pai
# estava gravado «NÃO DECLARADO», e a filiação saía com esse texto em
# `<nome>` e sem `nomeEspecial` nenhum — nem nas filiações do casamento e do
# óbito, e o falecido saía com `nomeEspecial` fixo em `false`.
#
# SÃO DUAS PERGUNTAS, E O MANUAL DO SIRC RESPONDE CADA UMA EM UM LUGAR:
#
#   1. **O texto é nome de alguém?** «NÃO DECLARADO», «IGNORADO»,
#      «DESCONHECIDO», «NÃO CONSTA» não são: dizem que o nome NÃO FOI
#      INFORMADO. Para campo não informado o manual manda o marcador de
#      ignorado (5.1, «Campo Ignorado»; 10.4, com o próprio nome de exemplo:
#      `<nomeIgnorado>true</nomeIgnorado>`), e admite a filiação ignorada por
#      inteiro (5.1, «Dados da Filiação»: «Quando os dados de qualquer
#      filiação não forem ignorados...» — e, não ignorada, nome E sexo são o
#      mínimo). É a régua que a filiação do óbito já usava desde 30/11/2026
#      (`rc_assento.e_declarado_ausente`, a mesma da CRC): a ausência
#      declarada não vira nome. → `nome_ausente()`, A ÚNICA regra disso.
#
#   2. **O nome de gente tem palavra especial?** 4.1, «Regras especiais»: as
#      palavras de `PALAVRAS_ESPECIAIS_SIRC` («considerar masculino, feminino
#      e plural»), procuradas como palavra solta e — só as de 6 letras ou
#      mais, ver a nota T080 abaixo — também colada dentro de outra
#      («FALECIDAMARIA», «MARIAFALECIDA», «MARIAFALECIDAJOSE» — os métodos
#      de pesquisa do manual), letra repetida três vezes, e o apóstrofo
#      seguido de espaço ou terminando o nome. Achou: `nomeEspecial` true
#      (7.6, exemplos 1 e 2); não achou: false. → `nome_especial()`.
#
# **A PALAVRA-CHAVE CURTA SÓ VALE INTEIRA (T080, 12/2026).** De 09/12 a
# 15/12/2026 esta régua procurava TODAS as chaves dentro da palavra, e PAI,
# MAE e AVO acham pedaço de sobrenome comum («PAIXÃO», «SAMPAIO»...). Medido
# na réplica: todo `true` que foi ao SIRC só por pedaço de palavra era PAI,
# AVO ou MAE dentro de sobrenome, e os `true` legítimos eram todos de
# apóstrofo. Decisão do titular (T080): chave curta só como PALAVRA INTEIRA,
# com o plural em -S/-ES («PAIS», «MAES», «AVOS»). A chave de 6 letras ou
# mais continua procurada também dentro da palavra, como nos métodos i a iv
# do manual — cujos exemplos são todos com «FALECIDA», de 8 letras.
#   · POR QUE 6: em todo o acervo (cerca de 147 mil nomes, 12/2026) as chaves
#     de 3 a 5 letras só aparecem dentro de palavra maior em sobrenome ou
#     prenome de gente (PAI, MAE, AVO, NAO, VIVA, NOME, NUNCA, RECEM); a
#     única de 6 ou mais que aparece é «JUDICIAL» em «JUDICIALMENTE», texto
#     que não é nome e que vai especial mesmo.
#   · O QUE OS LOTES SEM TAG NÃO PROVAM: os lotes 001 a 066 da carga do
#     acervo (04/12/2026) foram sem `nomeEspecial` nenhum, com centenas de
#     nomes com PAI, MAE, AVO ou VIVA dentro de sobrenome, e o SIRC só
#     recusou 3 registros, todos por matrícula repetida. Mas aceitou também,
#     sem a tag, nomes com chave INTEIRA: no arquivo sem a tag ele não
#     conferiu nada. Isso mostra que nada quebrou — não mostra como ele
#     procura.
#   · O 6 é régua nossa, não do manual. Se o SIRC recusar um nome com chave
#     curta dentro de palavra («O nome deve ser marcado como especial»), a
#     recusa aparece no envio e a régua se revê; o `true` a mais, ao
#     contrário, passava calado e marcava o nome da pessoa no SIRC.
#
# **SEM ACENTO DOS DOIS LADOS, DE PROPÓSITO.** O livro traz «NAO» e «NÃO»; o
# SIRC acusou «NÃO» com til. Procurar sem acento acha tudo o que ele acha —
# e marcar `true` um nome que ele não acusaria não tem regra de recusa no
# manual, enquanto deixar `false` um que ele acusa é a recusa desta nota.

# Manual do SIRC, 4.1, «a. Nomes Especiais», na ordem dele — com o feminino
# onde existe. O plural em -S/-ES é achado pela régua («FALECIDOS», «PAIS»,
# «JUIZES»); entram só os que mudam o radical («ORDENS», T080).
PALAVRAS_ESPECIAIS_SIRC: tuple[str, ...] = (
    "AVO", "CADAVER", "CADAVERICO", "CADAVERICA", "CANCELADO", "CANCELADA",
    "CANCELAMENTO", "CELEBRANTE", "COMPANHEIRO", "COMPANHEIRA",
    "COMPLEMENTADO", "COMPLEMENTADA", "COMPLEMENTO", "CONJUGE", "CORPO",
    "CUJUS", "CUMPRIMENTO", "CUMPRINDO", "CUNHADO", "CUNHADA", "DECLARADO",
    "DECLARADA", "DECLARANTE", "DEFUNTO", "DEFUNTA", "DESCONHECIDO",
    "DESCONHECIDA", "DOCUMENTO", "EFEITO", "ESPOSO", "ESPOSA", "EXISTE",
    "FALECIDO", "FALECIDA", "FETO", "FULANO", "FULANA", "IDENTIDADE",
    "IDENTIFICACAO", "IDENTIFICACOES", "IDENTIFICADO", "IDENTIFICADA",
    "IGNORADO", "IGNORADA", "INDEFINIDO", "INDEFINIDA", "INDIGENTE",
    "INEXISTENTE", "INFORMADO", "INFORMADA", "INVALIDADO", "INVALIDADA",
    "INVALIDO", "INVALIDA", "JUDICIAL", "JUDICIAIS", "JUIZ", "JUIZA", "MAE",
    "MARIDO", "MATERNO", "MATERNA", "MESMO", "MESMA", "MORTO", "MORTA",
    "MULHER", "NAO", "NASCIDO", "NASCIDA", "NATIMORTO", "NATIMORTA", "NOIVO",
    "NOIVA", "NOME", "NUBENTE", "NUMERAL", "NUMERAIS", "NUMERO", "NUNCA",
    "OMITIDO", "OMITIDA", "ORDEM", "ORDENS", "PAI", "PATERNO", "PATERNA",
    "RECEM", "REGISTRADO", "REGISTRADA", "REGISTRO", "TESTANDO", "TESTE",
    "TESTEMUNHA", "VIVO", "VIVA",
)

# O que diz que o nome NÃO foi informado — o texto INTEIRO, e nunca um
# pedaço: «(NÃO CONSTA NO TERMO; RECONHECIDO ...: FULANO)» traz um nome
# depois, e «IGNACIO DECLARADO» é gente. Pode vir com o papel na frente
# («PAI DESCONHECIDO», «NOME DO PAI: NÃO DECLARADO»).
_AUSENCIA = re.compile(
    r"(?:(?:NOME D[OA] )?(?:PAI|MAE|GENITORA?|FILIACAO|FALECID[OA]) )?"
    r"(?:NAO (?:DECLARAD|INFORMAD|IDENTIFICAD)[OA]S?"
    r"|IGNORAD[OA]S?|DESCONHECID[OA]S?"
    r"|NAO CONSTA(?: N[OA] (?:TERMO|ASSENTO|REGISTRO|LIVRO))?"
    r"|NAO TEM(?: A)?(?: INFORMACAO)?|SEM INFORMACAO)")


def _letras(valor: Any) -> str:
    """Maiúsculas sem acento, e o que não é letra vira um espaço só."""
    t = unicodedata.normalize("NFD", _texto(valor).upper())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^A-Z]+", " ", t).split())


def nome_ausente(valor: Any) -> bool:
    """O texto diz que o nome não foi informado — e então não é nome.

    A ÚNICA regra disso nesta remessa: as filiações do nascimento, do
    casamento e do óbito e o nome do falecido passam todas por aqui. Quem
    passa sai com `nomeIgnorado` (manual, 5.1 e 10.4), e não com o texto.
    Contém a régua da casa (`rc_assento.e_declarado_ausente`) e a estende
    às variações que o SIRC também lê como palavra especial."""
    t = _letras(valor)
    if not t:
        return False
    return RCA.e_declarado_ausente(valor) or bool(_AUSENCIA.fullmatch(t))


# A chave com menos letras que isto só vale como palavra inteira (T080 — ver
# a nota acima): «PAI», «PAIS», sim; «PAIXÃO», não.
TAMANHO_MINIMO_DENTRO_DA_PALAVRA = 6
_CHAVE_INTEIRA = frozenset(
    chave + plural for chave in PALAVRAS_ESPECIAIS_SIRC
    for plural in ("", "S", "ES"))
_CHAVE_DENTRO = tuple(chave for chave in PALAVRAS_ESPECIAIS_SIRC
                      if len(chave) >= TAMANHO_MINIMO_DENTRO_DA_PALAVRA)


def _palavra_especial(palavra: str) -> bool:
    """A palavra (já sem acento) é uma chave do 4.1, inteira ou no plural
    -S/-ES, ou traz colada uma chave de 6 letras ou mais."""
    return (palavra in _CHAVE_INTEIRA
            or any(chave in palavra for chave in _CHAVE_DENTRO))


def nome_especial(valor: Any) -> bool:
    """O nome cai numa «regra especial» do manual do SIRC (4.1) — e então
    vai com `nomeEspecial` true. Nome sem nada disso: false."""
    bruto = _texto(valor)
    t = _letras(bruto)
    if not t:
        return False
    if any(_palavra_especial(palavra) for palavra in t.split()):
        return True
    if re.search(r"([A-Z])\1\1", t):
        return True
    return bool(re.search(r"\w'(?:\s|\.|$)", bruto))


def _tag_nome_especial(nome: Any, tag: str = "nomeEspecial") -> str:
    """`<nomeEspecial>` de um nome que vai no arquivo — e nada sem nome.

    **O ÚNICO LUGAR DESTE MÓDULO QUE ESCREVE A TAG** (há teste que confere):
    nenhum ponto de emissão decide `true`/`false` por conta própria. `tag` é
    o nome do irmão no XSD — `nomeDeclaranteEspecial` no declarante do óbito
    (T057, 12/2026) —, e a régua é a mesma."""
    if not _texto(nome):
        return ""
    return _tag(tag, "true" if nome_especial(nome) else "false")


# **O NOME DEPOIS DO CASAMENTO (T062, 12/2026).** `nomeConjugePosCasamento` não
# saía: o cônjuge que passou a assinar outro nome continuava no SIRC só com o
# de solteiro(a), e a alteração do acervo não tinha como corrigir isso.
#
# Na T062 só saía de quem mudou de nome (o XSD declara o campo
# `minOccurs="0"`, e a carga do acervo de antes foi aceita sem ele). Desde a
# T063-C, sai sempre: o campo ou o marcador.
#
# **TRÊS CASOS, POR CÔNJUGE (T063-C, decisões do titular de 11/12/2026).** A
# T062 não mandava nem o campo nem o marcador de quem não mudou de nome; o
# SIRC-Web recusou seis casamentos de 2016 a 2022 por falta de
# `nomeConjugePosCasamentoIgnorado` («ignorado preenchido ou não ignorado
# vazio»). Agora (`nome_pos_do_sirc`):
#   1. MUDOU DE NOME — como na T062: o nome novo, a marca do nome especial
#      dele e nenhum marcador (`nome_pos_casamento`);
#   2. NÃO MUDOU — o próprio `nome` do cônjuge (o de solteiro, o mesmo texto da
#      tag `nome`) no campo, a marca calculada sobre ele e nenhum marcador.
#      «Não mudou» é a frase com que esta casa o escreve («O MESMO», a mesma
#      leitura de `crc_carga._SEM_TROCA`) ou o mesmo nome sem contar caixa,
#      acento e pontuação. A palavra «MESMO» nunca vai como nome (e é palavra
#      especial do SIRC, que marcaria o nome como especial);
#   3. A FICHA NÃO TEM O DADO — `nome_pos` vazio, ou a ausência declarada
#      (`nome_ausente`: «IGNORADO», «NÃO DECLARADO», «DESCONHECIDO», «NÃO
#      CONSTA»...), que diz que não se sabe, e não que o nome ficou o mesmo:
#      `nomeConjugePosCasamentoIgnorado` true.
_SEM_TROCA_DE_NOME = frozenset({"O MESMO", "A MESMA", "MESMO", "MESMA"})


def nome_pos_casamento(pessoa: dict) -> str:
    """O nome que o cônjuge passou a usar, quando MUDOU — e vazio quando não."""
    nome_pos = _texto((pessoa or {}).get("nome_pos"))
    letras = _letras(nome_pos)
    if (not letras or letras in _SEM_TROCA_DE_NOME or nome_ausente(nome_pos)
            or letras == _letras((pessoa or {}).get("nome"))):
        return ""
    return nome_pos


def nome_pos_do_sirc(pessoa: dict) -> str:
    """O que vai em `nomeConjugePosCasamento`: o nome novo de quem mudou (caso
    1), o próprio nome de quem não mudou (caso 2) — e vazio quando a ficha não
    tem o dado (caso 3, que vai com o marcador). Ver os três casos acima."""
    nome_pos = _texto((pessoa or {}).get("nome_pos"))
    letras = _letras(nome_pos)
    if not letras or nome_ausente(nome_pos):
        return ""
    if letras in _SEM_TROCA_DE_NOME or letras == _letras((pessoa or {}).get("nome")):
        return _texto((pessoa or {}).get("nome"))
    return nome_pos_casamento(pessoa)


def _conferir_um_pedaco(xml: str) -> list[str]:
    achados: list[str] = []
    for nome, marcador in MARCADOR_IGNORADO.items():
        tem_marcador = f"<{marcador}>true</{marcador}>" in xml
        # `<nome>` nao casa com `<nomeIgnorado>`: o `>` vem colado ao nome.
        cheio = re.search(rf"<{nome}>[^<]+</{nome}>", xml)
        if tem_marcador and cheio:
            achados.append(
                f"«{nome}» saiu preenchido e marcado como ignorado ao mesmo "
                f"tempo — o manual diz que o marcador não pode estar informado "
                f"quando houver preenchimento")
    return achados


# **OS FILHOS DE CADA NÍVEL — generalizado em 14/09/2026, ao entrar o
# casamento.** O nascimento tinha um nível de aninhamento (`registro` →
# `filiacoesNascimento`); o casamento tem dois (`registro` → `conjuge1`/
# `conjuge2` → `filiacoesConjuge`), e a MESMA confusão de tag ocorre em cada
# nível: `sexo`/`sexoIgnorado` aparece no cônjuge E dentro de cada filiação
# dele. `_conferir_um_pedaco` continua olhando só o nível de fora; quem
# desce nos filhos é `_conferir_recursivo`.
FILHOS_DE: dict[str, tuple[str, ...]] = {
    None: ("filiacoesNascimento", "conjuge1", "conjuge2", "filiacoesObito"),
    "conjuge1": ("filiacoesConjuge",), "conjuge2": ("filiacoesConjuge",),
}


def _conferir_recursivo(xml: str, tag_do_pai: str | None = None) -> list[str]:
    """Confere um pedaço, descendo nos filhos que aquele nível pode ter.

    **CADA NÍVEL SE CONFERE À PARTE**, porque a mesma tag (`nome`, `sexo`,
    `dataNascimento`...) se repete em níveis diferentes com sentidos
    diferentes — o nome do cônjuge e o nome do pai dele não são a mesma
    pessoa, e uma conferência que lesse tudo junto confundiria os dois.
    """
    filhas = FILHOS_DE.get(tag_do_pai, ())
    resto = xml
    blocos_por_tag: list[tuple[str, list[str]]] = []
    for tag in filhas:
        blocos = re.findall(rf"<{tag}>.*?</{tag}>", xml, re.DOTALL)
        for bloco in blocos:
            resto = resto.replace(bloco, "", 1)
        if blocos:
            blocos_por_tag.append((tag, blocos))
    achados: list[str] = list(_conferir_um_pedaco(resto))
    for tag, blocos in blocos_por_tag:
        for bloco in blocos:
            achados.extend(_conferir_recursivo(bloco, tag))
    return achados


def _conferir_um_registro(xml_do_registro: str) -> list[str]:
    """Confere UM registro (nascimento OU casamento), descendo nos filhos que
    ele tiver — filiações do nascimento, ou os dois cônjuges do casamento."""
    return _conferir_recursivo(xml_do_registro, None)


def conferir_marcadores(xml: str) -> list[str]:
    """Os campos que saíram com valor **e** com marcador de ignorado. Só lê.

    A REGRA TEM DOIS LADOS E O SEGUNDO É O QUE ESCAPA. Faltar o marcador quem
    monta percebe; sobrar o marcador ao lado de um campo cheio ninguém percebe,
    porque o XML continua bem formado e a linha continua completa. Esta função
    existe para o segundo lado, e a tela a chama antes de oferecer o arquivo.

    **CADA `registro*Inclusao`/`registro*Alteracao` SE CONFERE À PARTE, E
    CADA NÍVEL DENTRO DELE TAMBÉM — achado em 13/09/2026, em dois tempos, e
    generalizado em 14/09/2026 ao entrar o casamento.** Primeiro, ao ligar
    as filiações: `nome`/`nomeIgnorado` são os MESMOS nomes de tag no
    registro e dentro de cada filiação, e uma conferência que lesse o XML
    inteiro de um registro confundia o nome do REGISTRADO com o do PAI.
    **Corrigido — e não bastou**: um lote real de 250 registros (a carga do
    acervo, 14/09/2026) acusou o mesmo falso positivo de novo, agora entre
    PESSOAS DIFERENTES — o sexo preenchido do registrado Fulano ao lado do
    sexo ignorado do registrado Beltrano, no mesmo lote, pareciam «o mesmo
    campo cheio e ignorado ao mesmo tempo». A conferência agora separa por
    registro primeiro, e só depois recursivamente por nível — a mesma lição
    («a mesma palavra em dois lugares não quer dizer a mesma coisa»), pela
    enésima vez.

    **E `\\1\\2` É O QUE IMPEDE `Alteracao` DE FECHAR COM `Inclusao`** — os
    três atos (14/09/2026) fizeram este módulo passar a montar
    `registroXAlteracao` também; sem a referência ao mesmo grupo capturado,
    um lote misto (uma inclusão e uma alteração) casaria a abertura de uma
    com o fecho da outra.
    """
    # `finditer` + `.group(0)`, e não `findall` — com dois grupos de
    # captura, `findall` devolveria tuplas (`("Nascimento", "Alteracao")`),
    # e não o texto inteiro que `_conferir_um_registro` espera.
    registros = [m.group(0) for m in re.finditer(
        r"<registro(\w+?)(Inclusao|Alteracao)>.*?</registro\1\2>",
        xml, re.DOTALL)]
    if not registros:
        # Compatibilidade com quem confere um pedaço solto (testes, ou um
        # bloco de filiação isolado) — sem `registro*Inclusao`/`*Alteracao`
        # nenhum para separar, confere o texto inteiro como um pedaço só.
        return _conferir_um_registro(xml)
    achados: list[str] = []
    for registro in registros:
        achados.extend(_conferir_um_registro(registro))
    return achados


# ------------------------------------------ o que já saiu para o SIRC
#
# **MEDIDO EM 06/10/2026: O ENVIO PELA API NÃO DEIXAVA RASTRO.** O botão
# «Enviar» chamava a Central, mostrava a resposta numa faixa verde e
# esquecia. No dia seguinte o mesmo registro voltava à lista — e a
# conferência do gestor o cobrava como atrasado para sempre. O registro do
# envio mora em `ge_envios` (do gestor), e a CHAVE é a mesma que
# `gestor_conferencia.regra_sirc` procura: «onde:assento_id:data do ato mais
# novo». Uma chave diferente gravaria o envio e a cobrança continuaria.

def _data_iso(valor: Any) -> str:
    bruto = str(valor or "")[:10]
    try:
        return date.fromisoformat(bruto).isoformat()
    except ValueError:
        return ""


def referencia_do_envio(r: dict) -> str:
    """A chave do registro em `ge_envios` — a da regra do gestor.

    A ALTERAÇÃO leva a data do ato mais novo: averbação feita depois do
    envio é envio novo, e não pode sumir por causa do envio antigo."""
    datas = [d for d in (_data_iso(a.get("data_ato"))
                         for a in r.get("atos") or []) if d]
    ultima = max(datas) if datas else _data_iso(r.get("data_ato"))
    base = f"{r.get('onde') or 'rc_assentos'}:{r.get('assento_id')}"
    return f"{base}:{ultima}" if ultima else base


def ja_enviados(con, central: str = "SIRC") -> set[str]:
    """As referências com envio registrado. Só lê; sem a tabela, nenhuma."""
    try:
        linhas = banco(con).ler(
            "SELECT referencia FROM ge_envios WHERE central = %s "
            "AND situacao <> 'REJEITADO' AND referencia IS NOT NULL",
            (central,))
    except sqlite3.OperationalError:
        return set()
    return {linha["referencia"] for linha in linhas}


def sem_os_ja_enviados(con, registros: list[dict]) -> list[dict]:
    """A remessa sem o que já tem envio registrado — o mesmo critério da
    regra do gestor, para a tela e a cobrança dizerem a mesma coisa."""
    enviados = ja_enviados(con)
    saida = []
    for r in registros:
        base = f"{r.get('onde') or 'rc_assentos'}:{r.get('assento_id')}"
        if referencia_do_envio(r) in enviados or (
                base.startswith("rc_assentos:") and base in enviados):
            continue
        saida.append(r)
    return saida


def quantas_pendentes(con) -> int:
    """O número do painel das comunicações (`rc_obrigacoes._quantas`, que
    procura esta função antes de `pendentes_de_remessa`). Sem ela o painel
    contava também o que já tem envio registrado — o mesmo aviso eterno que
    a tela do SIRC tinha até 06/10/2026."""
    return len(sem_os_ja_enviados(con, pendentes_de_remessa(con)))


def cancelamentos_sem_os_ja_enviados(con,
                                     registros: list[dict]) -> list[dict]:
    enviados = ja_enviados(con, "SIRC_CANCELAMENTO")
    return [r for r in registros if f"rc_assentos:{r.get('id')}" not in enviados]


def montar(con, registros: list[dict], *,
           cns: str, competencia: str = "") -> dict:
    """A remessa em lotes de até 250, e o que ficou retido. Só lê.

    **O QUE NÃO PODE IR NÃO SOME**: volta em `retidos`, com o motivo. E aqui isso
    pesa mais do que na CRC — o § 4º pune **o fornecimento de informação
    inexata** com a penalidade do art. 92 da Lei 8.212/1991 e com **ação
    regressiva do INSS**. Mandar errado é pior que não mandar.
    """
    prontos, retidos, a_conferir = [], [], []
    for r in registros:
        faltas = o_que_falta(con, r) + faltas_so_da_remessa(con, r)
        if faltas:
            # O `assento_id` VAI JUNTO — relato #13: «opcao facilitada de
            # corrigir». Motivo sem caminho e diagnostico sem tratamento:
            # aparece toda vez que se gera a remessa e ninguem conserta.
            #
            #   **E ele NAO E o `id`.** Nos atos da divisao tripartite o `id` e
            #   do ATO, e o link montado com ele abriria a ficha de OUTRO
            #   assento — e ninguem desconfia de uma ficha que abre.
            retidos.append({"nome": r.get("nome"), "tipo": r.get("tipo"),
                            "onde": r.get("onde"), "faltas": faltas,
                            "assento_id": r.get("assento_id")})
            continue
        prontos.append(r)
        conferir = cpf_a_conferir(con, r)
        if conferir:
            a_conferir.append({"nome": r.get("nome"), "tipo": r.get("tipo"),
                               "conferir": conferir,
                               "assento_id": r.get("assento_id")})

    # **CADA ESPÉCIE VAI NUM ARQUIVO PRÓPRIO, E NUNCA MISTURADA** — medido
    # nos três exemplos do manual (seção 7): `movimentoNascimentoTO`,
    # `movimentoCasamentoTO` e `movimentoObitoTO` são sempre mostrados
    # sozinhos, um elemento-raiz por arquivo, nunca dois juntos. E a própria
    # API confirma: o WSDL público (`SircWs/Movimento?wsdl`) declara
    # operações SEPARADAS por espécie —`enviarMovimentoNascimento`,
    # `enviarMovimentoCasamento`, `enviarMovimentoObito` — e não uma única
    # operação genérica. Misturar nascimento e casamento no mesmo lote
    # produziria um XML que nenhuma das duas operações aceita.
    #
    # `CASAMENTO_RELIGIOSO` **entra no MESMO arquivo do civil**, e não um
    # terceiro: é o mesmo `movimentoCasamentoTO`/`registroCasamentoInclusao`
    # — muda o livro (`tipoLivro`), e o livro já vem da matrícula.
    ENVELOPE_DA_ESPECIE: dict[str, tuple[str, str, str, Any]] = {
        "NASCIMENTO": ("movimentoNascimentoTO", "versaoLayoutNascimento",
                       VERSAO_LAYOUT_NASCIMENTO, _registro),
        "CASAMENTO": ("movimentoCasamentoTO", "versaoLayoutCasamento",
                      VERSAO_LAYOUT_CASAMENTO, _registro_casamento),
        "CASAMENTO_RELIGIOSO": ("movimentoCasamentoTO", "versaoLayoutCasamento",
                                VERSAO_LAYOUT_CASAMENTO, _registro_casamento),
        "OBITO": ("movimentoObitoTO", "versaoLayoutObito",
                  VERSAO_LAYOUT_OBITO, _registro_obito),
        # **NATIMORTO USA O MESMO ENVELOPE DO ÓBITO** — o manual (seção
        # 5.4) não lhe dá `movimentoNatimortoTO` nenhum: o que muda é só o
        # `tipoLivro` (já vem da matrícula, ver `PAPEL_PRINCIPAL_DO_OBITO`).
        "NATIMORTO": ("movimentoObitoTO", "versaoLayoutObito",
                      VERSAO_LAYOUT_OBITO, _registro_obito),
    }

    # `especie` VAZIA CAI NO NASCIMENTO — é a forma dos testes que só
    # exercitam a matrícula/base comum, sem espécie nenhuma («tipo=""», o
    # generico que já existia antes de casamento entrar). Um registro assim
    # nunca chega até aqui vindo do banco de verdade — `pendentes_de_
    # remessa()` sempre grava `especie` — e `o_que_falta` já teria retido
    # qualquer espécie de verdade que não esteja pronta.
    por_especie: dict[str, list[dict]] = {}
    for r in prontos:
        por_especie.setdefault(_texto(r.get("tipo")).upper(), []).append(r)

    lotes = []
    numero = 0
    for especie, registros_da_especie in por_especie.items():
        raiz, tag_versao, versao, montador = ENVELOPE_DA_ESPECIE.get(
            especie, ENVELOPE_DA_ESPECIE["NASCIMENTO"])
        for lote in em_lotes(registros_da_especie):
            numero += 1
            corpo = "".join(montador(con, r) for r in lote)
            xml = ('<?xml version="1.0" encoding="utf-8"?>'
                   f"<{raiz}>"
                   f"<{tag_versao}>{versao}</{tag_versao}>"
                   f"{corpo}"
                   f"</{raiz}>")
            cabe = cabe_no_arquivo(xml)
            lotes.append({"numero": numero, "especie": especie,
                          "quantos": len(lote), "xml": xml,
                          "referencias": [referencia_do_envio(r) for r in lote],
                          "bytes": cabe["bytes"], "cabe": cabe["cabe"],
                          "avisos": conferir_marcadores(xml)})
    return {"lotes": lotes, "quantos": len(prontos), "retidos": retidos,
            "a_conferir": a_conferir}


# ------------------------------------------ a carga do acervo, em lotes
#
# **FASE 7 DO PRJ-06, APROVADA PELO TITULAR EM 10/12/2026.** A tela da carga
# montava 20.000 registros a cada abertura (mais de 40 s na produção), parava
# em 04/06/2013 pelo teto e deixava 1.887 de fora sem dizer, e oferecia de
# novo os 15.550 que as cargas de 04/12 e 06/12 já tinham levado. Aqui:
#
#   · desconta o que já foi, com a regra da remessa (`sem_os_ja_enviados`);
#   · não tem teto;
#   · deixa de fora, com o motivo, o que a limpeza da v2 (04/12/2026) tirou à
#     mão e a matrícula que outro assento ativo também tem;
#   · segura os óbitos até a conferência no SIRC-Web (ver
#     `CHAVE_DOS_OBITOS_CONFERIDOS`);
#   · ordena por espécie — óbito, casamento, nascimento — e, dentro de cada
#     uma, pela data do registro.
#
# SÓ LÊ, E NÃO MANDA NADA: quem chama decide quando montar (a tela monta no
# botão), e cada lote continua saindo um a um, com a palavra do titular.

#: A ordem dos lotes da carga: óbito primeiro, depois casamento, depois
#: nascimento. Um número por espécie, para que os lotes de cada uma fiquem
#: juntos (`montar` separa por espécie na ordem em que as encontra).
ORDEM_DA_CARGA: dict[str, int] = {"OBITO": 0, "NATIMORTO": 1, "CASAMENTO": 2,
                                  "CASAMENTO_RELIGIOSO": 3, "NASCIMENTO": 4}

# **A LIMPEZA DA V2 (04/12/2026) VIRA REGRA, E NÃO LISTA DE IDS.** A v2 da
# carga tirou 393 nascimentos à mão — o script não ficou no repositório. A
# regra abaixo foi reconstruída comparando os 393 com os 14.577 que a v2
# mandou, nos XML das duas versões: ela acha os 393, com o mesmo motivo, e
# nenhum dos 14.577.
#
#   · NOME ANOTADO: a marca da transcrição do livro no nome do registrado ou
#     da filiação — «[ilegível]», «[?]», o «digo» da emenda, parênteses
#     («(averbado)», «(por averbação …)»), vírgula, ponto e vírgula. Dois
#     pontos e aspas a v2 deixou passar, e aqui também.
#   · CPF INCERTO: marca de transcrição («[?]», «[ilegível]»), número que não
#     tem a forma de um CPF, ou dígito que não confere. O CPF seguido só de
#     uma nota entre parênteses («(averbado)») a v2 mandou, só os 11 dígitos
#     (`cpf_do_texto`).
#   · DNV ANOTADA: «[?]» ou colchete no número.
MARCA_DE_TRANSCRICAO = re.compile(r"[\[\]()?,;]|\bdigo\b", re.IGNORECASE)
_MARCA_NO_NUMERO = re.compile(r"[\[\]?]")
_CPF_COM_NOTA = re.compile(
    r"\s*(\d{3})[.\s]?(\d{3})[.\s]?(\d{3})[-.\s]?(\d{2})(?!\d)\s*(?:\(.*\))?\s*$")

#: Quem tem o nome no arquivo, além do nome do assento: a filiação e, no
#: casamento e no óbito, os cônjuges e o falecido. O REGISTRADO não entra: o
#: nome do nascimento que vai ao SIRC é o do assento.
PAPEIS_COM_NOME_NA_CARGA = ("PAI", "MAE", "FALECIDO", "NUBENTE1", "NUBENTE2",
                            "PAI_NUBENTE1", "MAE_NUBENTE1", "PAI_NUBENTE2",
                            "MAE_NUBENTE2")
_PAPEIS_DA_FILIACAO = ("PAI", "MAE", "PAI_NUBENTE1", "MAE_NUBENTE1",
                       "PAI_NUBENTE2", "MAE_NUBENTE2")

# As categorias de quem fica de fora — as da contagem da tela e da varredura.
JA_NO_SIRC_DA_CARGA = "já no SIRC"
SEM_LOCAL = "sem o local do nascimento"
OUTRAS_FALTAS = "outras faltas"
V2_CPF = "limpeza v2: CPF incerto"
V2_DNV = "limpeza v2: DNV anotada"
V2_FILIACAO = "limpeza v2: nome da filiação anotado"
V2_NOME = "limpeza v2: nome do registrado anotado"
MATRICULA_REPETIDA = "matrícula repetida"
OBITO_A_CONFERIR = "óbito: conferir no SIRC-Web"
SEGURADO_PELO_ADMIN = "segurado pelo ADMIN"

# **O ASSENTO SEGURADO FORA DA CARGA PELO ADMIN — T063-C, 11/12/2026.** Com o
# cônjuge «ignorado», o casamento que o SIRC recusava por falta de dado passa a
# entrar — inclusive o importado cuja matrícula pode estar errada até as
# escreventes conferirem no livro. A carga não tinha como segurar um assento à
# mão. Agora o ADMIN o segura, na tela da carga, com o motivo (no mínimo
# `MINIMO_DO_MOTIVO_DE_SEGURAR` letras), e o libera depois; as duas ações têm
# auditoria. A marca mora na configuração `CHAVE_DOS_SEGURADOS` (JSON
# `{"<assento_id>": "<motivo>"}`; só a rota grava nela), como a dos óbitos
# conferidos. Segurado, o assento vai para `retidos` com o motivo e não entra
# em lote nenhum. Só a carga do acervo lê a marca: a remessa do dia não leva o
# acervo (`ORIGENS_QUE_NAO_SE_REMETEM`), e a alteração do acervo só serve a
# assento que já subiu pela carga.
CHAVE_DOS_SEGURADOS = "sirc_carga_segurados"
MINIMO_DO_MOTIVO_DE_SEGURAR = 10
MAXIMO_DO_MOTIVO_DE_SEGURAR = 300

# **A FICHA DA IMPORTAÇÃO COM GÊMEA FORA DA CARGA SE LIBERA PELO ADMIN — etapa
# 7A, decisão do titular de 14/12/2026.** A ficha da importação cuja matrícula
# é a mesma de um assento que veio do E-Ofício fica retida por
# `MATRICULA_REPETIDA`. Segurar a gêmea não adiantava: ela não é da carga
# (`ORIGENS_DA_CARGA_DO_ACERVO`), `assento_da_carga` a recusa, e a rota
# devolvia a tela sem gravar nada. Agora o ADMIN libera a ficha da importação,
# assento por assento e com o motivo: «mande esta; a gêmea fica de fora».
#   · NÃO É AUTOMÁTICO: há ficha com gêmea que já está no SIRC, e soltá-la
#     mandaria o registro duas vezes. Quem confere no SIRC-Web é o ADMIN.
#   · Só a ficha que ainda falta na carga, e só quando TODAS as gêmeas estão
#     fora do escopo da carga (`gemeas_fora_da_carga`). Gêmea que também é da
#     carga não se libera por aqui.
#   · Solta só da regra da matrícula repetida, e só das gêmeas daquele momento
#     (`gemeos`): o resto da limpeza vale igual, e gêmea nova volta a reter.
#   · A gêmea fica de fora: se um dia entrar no escopo da carga, sai retida com
#     `GEMEA_FICA_DE_FORA`.
# A marca mora na configuração `CHAVE_DAS_GEMEAS_LIBERADAS` (JSON
# `{"<assento_id>": {"motivo", "gemeos", "por", "em"}}`; só a rota grava nela),
# com quem decidiu e quando; a rota deixa a auditoria. Desfaz-se pelo mesmo
# caminho, também com o motivo.
CHAVE_DAS_GEMEAS_LIBERADAS = "sirc_carga_gemeas_liberadas"
GEMEA_FICA_DE_FORA = "gêmea de ficha liberada pelo ADMIN"

# **A FICHA DE ORIGEM `ARQUIVO` SÓ ENTRA NA CARGA QUANDO O ADMIN A INCLUI — T090,
# decisão do titular de 15/12/2026.** O `ARQUIVO` de teor colado fica fora da
# carga (`ORIGENS_DA_CARGA_DO_ACERVO`): parte dele pode já estar no SIRC. Mas há
# ficha que só vale ali — a gêmea errada subiu pela importação e foi cancelada
# por correção de ofício, e a certa é a do `ARQUIVO`. Agora o ADMIN (o ADMIN
# mesmo: nem o TI nem robô, `admin_de_verdade`) a inclui, ficha por ficha, com o
# motivo (no mínimo `MINIMO_DO_MOTIVO_DE_INCLUIR` letras) e digitando o número
# da ficha de novo para confirmar.
#   · NÃO É AUTOMÁTICO: nenhuma ficha `ARQUIVO` de fora entra sozinha.
#   · Só entra a ficha ATIVA, de origem `ARQUIVO`, de espécie da carga, que
#     ainda não é da carga, nunca foi ao SIRC, não está segurada e passa por
#     todas as conferências da carga naquele momento (`para_incluir_na_carga`).
#   · AVISA, e não recusa, quando outra ficha da mesma espécie e número (e do
#     mesmo livro, pela matrícula), ativa ou cancelada, já foi ao SIRC
#     (`irmas_no_sirc`): o registro dela tem de sair do SIRC-Web ANTES, ou
#     ficarão dois registros.
#   · Incluída, ela segue o caminho de toda ficha da carga (`escopo_da_carga`):
#     as mesmas conferências a cada montagem, a mesma ordem e os mesmos limites
#     dos lotes, e sai da montagem quando o lote é registrado
#     (`sem_os_ja_enviados`). O óbito incluído espera a conferência, como os
#     outros.
#   · Tira-se da lista enquanto não foi ao SIRC; depois, ela fica na lista como
#     histórico.
# A marca mora na configuração `CHAVE_DOS_INCLUIDOS` (JSON
# `{"<assento_id>": {"motivo", "por", "em"}}`; só a rota grava nela), e a rota
# deixa a auditoria.
CHAVE_DOS_INCLUIDOS = "sirc_carga_incluidos_pelo_admin"
ORIGENS_QUE_O_ADMIN_INCLUI = ("ARQUIVO",)
ESPECIES_DA_CARGA = ("NASCIMENTO", "NATIMORTO", "CASAMENTO",
                     "CASAMENTO_RELIGIOSO", "OBITO")
MINIMO_DO_MOTIVO_DE_INCLUIR = 20

# **OS ÓBITOS FICAM SEGUROS ATÉ A CONFERÊNCIA — plano da fase 7, 10/12/2026.**
# O SIRC-Web tem 516 óbitos desta serventia de 2010 a 08/2026, a maior parte
# digitada à mão em 2016–2018, às vezes com matrícula diferente da nossa: os
# óbitos que o sistema acha que faltam provavelmente já estão lá. O SIRC não
# tem operação de consulta (as do WSDL são enviar/validar e a inexistência),
# e por isso a conferência é à mão, pela «Lista para conferir».
#
# A CONFERÊNCIA SE MARCA NA TELA DA CARGA, PELO ADMIN — decisão do titular,
# 10/12/2026 (nada se grava por SQL, decisão de 29/10). Cada óbito seguro tem
# duas ações, com auditoria:
#   · «Já estava no SIRC»: vira registro em Envios às Centrais (`JA_NO_SIRC`,
#     `MENSAGEM_JA_ESTAVA_NO_SIRC`) e sai da carga como qualquer já enviado;
#   · «Não está no SIRC — pode mandar»: o id entra na lista guardada na
#     configuração `CHAVE_DOS_OBITOS_CONFERIDOS` (só a rota grava nela), e o
#     óbito entra no próximo «Montar os lotes». «Desmarcar» desfaz.
CHAVE_DOS_OBITOS_CONFERIDOS = "sirc_carga_obitos_conferidos"
ESPECIES_A_CONFERIR = ("OBITO", "NATIMORTO")
MENSAGEM_JA_ESTAVA_NO_SIRC = "Já estava no SIRC (conferido no SIRC-Web)"
TEXTO_DO_OBITO_A_CONFERIR = (
    "conferir no SIRC-Web se já está lá (óbitos digitados à mão) — depois, "
    "o ADMIN marca aqui «Já estava no SIRC» ou «Não está no SIRC — pode "
    "mandar»")


def nome_anotado(nome: Any) -> bool:
    """Se o nome traz marca da transcrição do livro. Só calcula."""
    return bool(MARCA_DE_TRANSCRICAO.search(_texto(nome)))


def cpf_do_texto(texto: Any) -> str:
    """Os 11 dígitos do CPF escrito no assento, ou vazio. Só calcula.

    Aceita a pontuação e uma nota entre parênteses depois do número
    («123.456.789-09 (averbado)»: a v2 mandou só os dígitos); não aceita marca
    de transcrição nem dígito que não confere."""
    bruto = _texto(texto)
    if not bruto or _MARCA_NO_NUMERO.search(bruto):
        return ""
    achado = _CPF_COM_NOTA.match(bruto)
    if not achado:
        return ""
    numero = "".join(achado.groups())
    return numero if _cpf_valido(numero) else ""


def cpf_incerto(texto: Any) -> bool:
    """O CPF escrito que não se pode afirmar ao SIRC. Vazio não é incerto."""
    return bool(_texto(texto)) and not cpf_do_texto(texto)


# **O NASCIMENTO COM CPF INCERTO SOBE SEM O CPF — etapa 7A, decisão do titular
# de 14/12/2026.** Retido, o registro inteiro ficava fora do SIRC por causa de
# um campo. Agora sobe com `cpfIgnorado` true, e o CPF vai depois pela
# alteração do acervo, quando a escrevente confirmar o número no livro.
# EXCEÇÃO — vai COM o CPF quando: o número é uma palavra só, com os 11 dígitos;
# o dígito verificador confere; e a marca de transcrição está em OUTRA palavra
# da averbação, e não no número (`cpf_da_averbacao_com_marca`). Só o
# nascimento: o CPF do óbito segue a régua de sempre. A DNV anotada continua
# retida — sem ela o arquivo diria `dnvInexistente`, o que seria falso.
_NUMERO_DO_CPF = re.compile(r"\d{3}\.?\d{3}\.?\d{3}-?\d{2}")
#: A marca no registro que a carga põe no nascimento de CPF incerto; só
#: `carga_do_acervo` a põe, e só `_registro` a lê.
CPF_INCERTO_NA_CARGA = "_cpf_incerto_na_carga"


def cpf_da_averbacao_com_marca(texto: Any) -> str:
    """Os 11 dígitos do CPF com marca de transcrição FORA do número, ou vazio.
    Só calcula. Ver o comentário acima: uma palavra só com dígito, na forma do
    CPF, dígito que confere, e a marca em outra palavra."""
    bruto = _texto(texto)
    if not _MARCA_NO_NUMERO.search(bruto):
        return ""
    com_digito = [p for p in bruto.split() if any(c.isdigit() for c in p)]
    if len(com_digito) != 1 or not _NUMERO_DO_CPF.fullmatch(com_digito[0]):
        return ""
    numero = "".join(c for c in com_digito[0] if c.isdigit())
    return numero if _cpf_valido(numero) else ""


def cpf_da_carga(texto: Any) -> str:
    """O CPF que a carga do acervo manda no nascimento de CPF incerto: os 11
    dígitos da exceção, ou vazio (sai `cpfIgnorado` true). Só calcula."""
    return cpf_do_texto(texto) or cpf_da_averbacao_com_marca(texto)


def cpf_vai_ignorado_na_carga(texto: Any) -> bool:
    """Se a carga manda este nascimento com `cpfIgnorado` true por CPF
    incerto. Só calcula."""
    return cpf_incerto(texto) and not cpf_da_averbacao_com_marca(texto)


def dnv_anotada(texto: Any) -> bool:
    return bool(_MARCA_NO_NUMERO.search(_texto(texto)))


def _so_digitos_da_matricula(valor: Any) -> str:
    return "".join(c for c in _texto(valor) if c.isdigit())


def matriculas_repetidas(con) -> dict[str, list[int]]:
    """Matrícula (só os dígitos) → os assentos ATIVOS que a têm, quando são
    mais de um. Só lê. Medido em 10/12/2026: 101 matrículas, 203 assentos
    (67 pares de E-Ofício com importação)."""
    donos: dict[str, list[int]] = {}
    for linha in banco(con).ler(
            """SELECT id, matricula FROM rc_assentos
                WHERE COALESCE(situacao,'ATIVO') = 'ATIVO'
                  AND COALESCE(matricula,'') <> ''"""):
        chave = _so_digitos_da_matricula(linha["matricula"])
        if chave:
            donos.setdefault(chave, []).append(int(linha["id"]))
    return {m: sorted(ids) for m, ids in donos.items() if len(ids) > 1}


def _nomes_da_carga(con, ids: set) -> dict[int, list[tuple[str, str]]]:
    """(papel, nome) de quem tem o nome no arquivo, por assento. Uma consulta
    só, e não uma por assento."""
    if not ids:
        return {}
    marcadores = ",".join(["%s"] * len(PAPEIS_COM_NOME_NA_CARGA))
    nomes: dict[int, list[tuple[str, str]]] = {}
    for linha in banco(con).ler(
            f"""SELECT assento_id, papel, nome FROM rc_pessoas
                 WHERE papel IN ({marcadores})""",
            PAPEIS_COM_NOME_NA_CARGA):
        aid = int(linha["assento_id"])
        if aid in ids:
            nomes.setdefault(aid, []).append(
                (_texto(linha["papel"]).upper(), _texto(linha["nome"])))
    return nomes


def motivos_da_limpeza(r: dict,
                       nomes: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """(categoria, texto) do que a limpeza da v2 deixa de fora. Só calcula.
    Na ordem em que o campo aparece no arquivo, como a v2 relatava."""
    motivos: list[tuple[str, str]] = []
    # O nascimento de CPF incerto não fica mais de fora (etapa 7A): sobe sem o
    # CPF (`cpf_da_carga`). Nas outras espécies, a régua de antes.
    if (cpf_incerto(r.get("cpf_registrado"))
            and _texto(r.get("tipo")).upper() != "NASCIMENTO"):
        motivos.append((V2_CPF, (
            "o CPF do registrado não se pode afirmar (marca de transcrição, "
            "número incompleto ou dígito que não confere) — corrija pelo "
            "livro, ou deixe em branco")))
    if dnv_anotada(r.get("dnv")):
        motivos.append((V2_DNV, (
            "a DNV tem marca de transcrição («[?]») — corrija pelo livro, "
            "ou deixe em branco")))
    if any(nome_anotado(nome) for papel, nome in nomes
           if papel in _PAPEIS_DA_FILIACAO and not nome_ausente(nome)):
        motivos.append((V2_FILIACAO, (
            "o nome da filiação tem marca de transcrição («[?]», "
            "«[ilegível]», «digo», parênteses, vírgula) — escreva o nome como "
            "ficou valendo")))
    principais = [nome for papel, nome in nomes
                  if papel not in _PAPEIS_DA_FILIACAO]
    if nome_anotado(r.get("nome")) or any(nome_anotado(n) for n in principais):
        motivos.append((V2_NOME, (
            "o nome do registrado tem marca de transcrição («[?]», "
            "«[ilegível]», «digo», parênteses, vírgula) — escreva o nome como "
            "ficou valendo")))
    return motivos


def _categoria_da_falta(falta: str) -> str:
    return SEM_LOCAL if falta.startswith("o local do nascimento") else OUTRAS_FALTAS


def obitos_liberados(valor: Any) -> set[int]:
    """Os ids marcados «Não está no SIRC — pode mandar», como a configuração
    `CHAVE_DOS_OBITOS_CONFERIDOS` os guarda (separados por vírgula)."""
    return {int(x) for x in re.findall(r"\d+", _texto(valor))}


def com_o_obito_liberado(valor: Any, assento_id: int,
                         pode_mandar: bool = True) -> str:
    """O novo valor da configuração com o óbito marcado (ou desmarcado). Só
    calcula; quem grava é a rota, com a auditoria."""
    ids = obitos_liberados(valor)
    if pode_mandar:
        ids.add(int(assento_id))
    else:
        ids.discard(int(assento_id))
    return ",".join(str(i) for i in sorted(ids))


def segurados_da_carga(valor: Any) -> dict[int, str]:
    """Assento → motivo, como a configuração `CHAVE_DOS_SEGURADOS` os guarda.
    Só calcula. Valor vazio ou ilegível é «nenhum segurado» — quem grava é só
    a rota, e ela grava sempre por `com_o_assento_segurado`."""
    try:
        bruto = json.loads(_texto(valor) or "{}")
    except ValueError:
        return {}
    if not isinstance(bruto, dict):
        return {}
    saida: dict[int, str] = {}
    for chave, motivo in bruto.items():
        if str(chave).isdigit():
            saida[int(chave)] = _texto(motivo)
    return saida


def motivo_de_segurar(motivo: Any) -> str:
    """O motivo com os espaços arrumados, ou `SircError` se ele não serve:
    menos de `MINIMO_DO_MOTIVO_DE_SEGURAR` letras, ou mais de
    `MAXIMO_DO_MOTIVO_DE_SEGURAR` caracteres. Só calcula."""
    texto = " ".join(_texto(motivo).split())
    if sum(1 for c in texto if c.isalpha()) < MINIMO_DO_MOTIVO_DE_SEGURAR:
        raise SircError(
            f"Escreva o motivo de segurar o assento, com ao menos "
            f"{MINIMO_DO_MOTIVO_DE_SEGURAR} letras (por exemplo: «matrícula "
            f"a conferir no livro»).")
    if len(texto) > MAXIMO_DO_MOTIVO_DE_SEGURAR:
        raise SircError(f"O motivo passa de {MAXIMO_DO_MOTIVO_DE_SEGURAR} "
                        f"caracteres.")
    return texto


def com_o_assento_segurado(valor: Any, assento_id: int,
                           motivo: Any = None) -> str:
    """O novo valor da configuração com o assento segurado (com `motivo`) ou
    liberado (`motivo=None`). Só calcula; quem grava é a rota, com a
    auditoria. Motivo que não serve levanta `SircError`."""
    segurados = segurados_da_carga(valor)
    if motivo is None:
        segurados.pop(int(assento_id), None)
    else:
        segurados[int(assento_id)] = motivo_de_segurar(motivo)
    return json.dumps({str(k): segurados[k] for k in sorted(segurados)},
                      ensure_ascii=False)


def assento_da_carga(con, assento_id: int,
                     incluidos: Any = None) -> dict | None:
    """O assento do acervo que ainda falta no SIRC pela carga, ou `None`. Só
    lê. Só ele se segura. `incluidos`: ver `escopo_da_carga`."""
    for r in sem_os_ja_enviados(con, escopo_da_carga(con, incluidos)):
        if r.get("assento_id") == int(assento_id):
            return r
    return None


def obito_da_carga(con, assento_id: int,
                   incluidos: Any = None) -> dict | None:
    """O óbito (ou natimorto) da carga que ainda falta no SIRC, ou `None`.
    Só lê. As duas ações da conferência só valem para ele. `incluidos`: ver
    `escopo_da_carga`."""
    for r in sem_os_ja_enviados(con, escopo_da_carga(con, incluidos)):
        if (r.get("assento_id") == int(assento_id)
                and _texto(r.get("tipo")).upper() in ESPECIES_A_CONFERIR):
            return r
    return None


def gemeas_liberadas(valor: Any) -> dict[int, dict]:
    """Assento → `{motivo, gemeos, por, em}`, como a configuração
    `CHAVE_DAS_GEMEAS_LIBERADAS` os guarda. Só calcula. Valor vazio ou ilegível
    é «nenhuma liberada»; liberação sem gêmea não vale."""
    try:
        bruto = json.loads(_texto(valor) or "{}")
    except ValueError:
        return {}
    if not isinstance(bruto, dict):
        return {}
    saida: dict[int, dict] = {}
    for chave, dado in bruto.items():
        if not str(chave).isdigit() or not isinstance(dado, dict):
            continue
        gemeos = sorted({int(g) for g in dado.get("gemeos") or []
                         if str(g).isdigit()})
        if gemeos:
            saida[int(chave)] = {"motivo": _texto(dado.get("motivo")),
                                 "gemeos": gemeos, "por": _texto(dado.get("por")),
                                 "em": _texto(dado.get("em"))}
    return saida


def motivo_da_gemea(motivo: Any) -> str:
    """O motivo de liberar a ficha (ou de desfazer) com os espaços arrumados, ou
    `SircError`: as mesmas medidas do motivo de segurar. Só calcula."""
    texto = " ".join(_texto(motivo).split())
    if sum(1 for c in texto if c.isalpha()) < MINIMO_DO_MOTIVO_DE_SEGURAR:
        raise SircError(
            f"Escreva o motivo, com ao menos {MINIMO_DO_MOTIVO_DE_SEGURAR} "
            f"letras (por exemplo: «conferido no SIRC-Web: a matrícula não "
            f"está lá»).")
    if len(texto) > MAXIMO_DO_MOTIVO_DE_SEGURAR:
        raise SircError(f"O motivo passa de {MAXIMO_DO_MOTIVO_DE_SEGURAR} "
                        f"caracteres.")
    return texto


def com_a_gemea_liberada(valor: Any, assento_id: int, *, gemeos: list[int],
                         motivo: Any, por: Any, em: Any) -> str:
    """O novo valor da configuração com a ficha liberada contra a matrícula
    repetida daquelas `gemeos`. Só calcula; quem grava é a rota, com a
    auditoria. Motivo que não serve levanta `SircError`."""
    if not gemeos:
        raise SircError("Não há gêmea a deixar de fora.")
    liberadas = gemeas_liberadas(valor)
    liberadas[int(assento_id)] = {
        "motivo": motivo_da_gemea(motivo),
        "gemeos": sorted({int(g) for g in gemeos}),
        "por": _texto(por), "em": _texto(em)}
    return json.dumps({str(k): liberadas[k] for k in sorted(liberadas)},
                      ensure_ascii=False)


def sem_a_gemea_liberada(valor: Any, assento_id: int) -> str:
    """O novo valor da configuração sem a liberação daquele assento (o
    desfazer). Só calcula."""
    liberadas = gemeas_liberadas(valor)
    liberadas.pop(int(assento_id), None)
    return json.dumps({str(k): liberadas[k] for k in sorted(liberadas)},
                      ensure_ascii=False)


def gemeas_fora_da_carga(con, assento_id: int) -> tuple[dict, list[int]]:
    """A ficha da carga retida pela matrícula repetida, e as gêmeas dela; ou
    `SircError` com a frase da tela. Só lê.

    Só se libera a ficha que ainda falta na carga (`assento_da_carga`) e cujas
    gêmeas estão TODAS fora do escopo da carga — o E-Ofício, o `ARQUIVO` que
    não é transcrito. Com uma gêmea também na carga, as duas podem subir, e
    liberar uma por aqui não impediria a outra."""
    r = assento_da_carga(con, assento_id)
    if r is None:
        raise SircError("Esse assento não falta na carga do acervo do SIRC (não "
                        "é do acervo, ou já foi enviado).")
    gemeos = [i for i in matriculas_repetidas(con).get(
        _so_digitos_da_matricula(r.get("matricula")), []) if i != int(assento_id)]
    if not gemeos:
        raise SircError("A matrícula deste assento não é a de outro assento "
                        "ativo: não há gêmea a deixar de fora.")
    na_carga = {x.get("assento_id") for x in escopo_da_carga(con)}
    dentro = [i for i in gemeos if i in na_carga]
    if dentro:
        raise SircError(
            "A gêmea " + ", ".join(str(i) for i in dentro) + " também é da "
            "carga do acervo: esta liberação é só para a gêmea que a carga não "
            "manda (a do E-Ofício). Confira as duas no livro.")
    return r, gemeos


# ------------------------------------ a ficha ARQUIVO incluída pelo ADMIN (T090)


def admin_de_verdade(usuario: Any) -> bool:
    """Se quem está logado é ADMIN de verdade: o papel real ADMIN (o TI passa
    onde o ADMIN passa, mas não aqui), ativo e pessoa — não robô. Só calcula."""
    import papeis as PAP
    from database import ROBO_QUE_ADMINISTRA
    if not usuario:
        return False
    try:
        chaves = set(usuario.keys())
    except (AttributeError, TypeError):
        return False

    def campo(nome: str) -> Any:
        return usuario[nome] if nome in chaves else None

    ativo = campo("active")
    return (PAP.papel_de(usuario) == "ADMIN"
            and (ativo is None or str(ativo) in ("1", "True", "true"))
            and not campo("eh_robo")
            and _texto(campo("username")) != ROBO_QUE_ADMINISTRA)


def incluidos_pelo_admin(valor: Any) -> dict[int, dict]:
    """Assento → `{motivo, por, em}`, como a configuração `CHAVE_DOS_INCLUIDOS`
    os guarda. Só calcula. Valor vazio ou ilegível é «nenhuma incluída»."""
    try:
        bruto = json.loads(_texto(valor) or "{}")
    except ValueError:
        return {}
    if not isinstance(bruto, dict):
        return {}
    saida: dict[int, dict] = {}
    for chave, dado in bruto.items():
        if str(chave).isdigit() and isinstance(dado, dict):
            saida[int(chave)] = {"motivo": _texto(dado.get("motivo")),
                                 "por": _texto(dado.get("por")),
                                 "em": _texto(dado.get("em"))}
    return saida


def incluidos_gravados(con) -> str:
    """O valor de `CHAVE_DOS_INCLUIDOS` guardado no banco, ou vazio. Só lê."""
    bd = banco(con)
    if not bd.tem_tabela("settings"):
        return ""
    linha = bd.um("SELECT value FROM settings WHERE key=%s",
                  (CHAVE_DOS_INCLUIDOS,))
    return _texto(linha["value"]) if linha else ""


def motivo_de_incluir(motivo: Any) -> str:
    """O motivo de incluir a ficha com os espaços arrumados, ou `SircError`:
    menos de `MINIMO_DO_MOTIVO_DE_INCLUIR` letras, ou mais de
    `MAXIMO_DO_MOTIVO_DE_SEGURAR` caracteres. Só calcula."""
    texto = " ".join(_texto(motivo).split())
    if sum(1 for c in texto if c.isalpha()) < MINIMO_DO_MOTIVO_DE_INCLUIR:
        raise SircError(
            f"Escreva o motivo de incluir a ficha na carga, com ao menos "
            f"{MINIMO_DO_MOTIVO_DE_INCLUIR} letras (por exemplo: «a gêmea da "
            f"importação foi cancelada; esta é a do livro»).")
    if len(texto) > MAXIMO_DO_MOTIVO_DE_SEGURAR:
        raise SircError(f"O motivo passa de {MAXIMO_DO_MOTIVO_DE_SEGURAR} "
                        f"caracteres.")
    return texto


def com_o_assento_incluido(valor: Any, assento_id: int, *, motivo: Any,
                           por: Any, em: Any) -> str:
    """O novo valor da configuração com a ficha incluída. Só calcula; quem
    grava é a rota, depois de `para_incluir_na_carga`, com a auditoria."""
    incluidos = incluidos_pelo_admin(valor)
    incluidos[int(assento_id)] = {"motivo": motivo_de_incluir(motivo),
                                  "por": _texto(por), "em": _texto(em)}
    return json.dumps({str(k): incluidos[k] for k in sorted(incluidos)},
                      ensure_ascii=False)


def sem_o_assento_incluido(valor: Any, assento_id: int) -> str:
    """O novo valor da configuração sem a ficha (o «tirar da lista»). Só
    calcula."""
    incluidos = incluidos_pelo_admin(valor)
    incluidos.pop(int(assento_id), None)
    return json.dumps({str(k): incluidos[k] for k in sorted(incluidos)},
                      ensure_ascii=False)


def _fichas_incluidas(con, ids) -> list[dict]:
    """O registro das fichas incluídas que ainda podem ir pela carga — ATIVAS,
    de origem `ARQUIVO` e de espécie da carga —, montado como
    `pendentes_de_carga_do_acervo` o monta. Só lê."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return []
    marcas_ids = ",".join(["%s"] * len(ids))
    marcas_origem = ",".join(["%s"] * len(ORIGENS_QUE_O_ADMIN_INCLUI))
    marcas_especie = ",".join(["%s"] * len(ESPECIES_DA_CARGA))
    return [{**r, "onde": "rc_assentos"} for r in banco(con).ler(
        f"""SELECT id, id AS assento_id, especie AS tipo, numero, nome,
                  data_ato, data_fato, matricula, hora_fato, dnv,
                  cpf_registrado, regime_bens
             FROM rc_assentos
            WHERE id IN ({marcas_ids})
              AND especie IN ({marcas_especie})
              AND COALESCE(situacao,'ATIVO') = 'ATIVO'
              AND COALESCE(origem,'') IN ({marcas_origem})""",
        (*ids, *ESPECIES_DA_CARGA, *ORIGENS_QUE_O_ADMIN_INCLUI))]


def escopo_da_carga(con, incluidos: Any = None) -> list[dict]:
    """O escopo da carga: `pendentes_de_carga_do_acervo` e mais as fichas que
    o ADMIN incluiu (T090) e que ainda podem ir. Só lê. `incluidos` é o valor
    de `CHAVE_DOS_INCLUIDOS`; `None` o lê do banco. Na ordem da data do
    registro, como a outra lista."""
    escopo = pendentes_de_carga_do_acervo(con)
    ids = set(incluidos_pelo_admin(
        incluidos_gravados(con) if incluidos is None else incluidos))
    if not ids:
        return escopo
    ja = {r.get("assento_id") for r in escopo}
    extra = _fichas_incluidas(con, ids - ja)
    if not extra:
        return escopo
    return sorted(escopo + extra,
                  key=lambda x: (_texto(x.get("data_ato")), x.get("id") or 0))


def envios_da_ficha(con, assento_id: int) -> list[dict]:
    """Os envios ao SIRC desta ficha que não foram recusados (`ENVIADO`,
    `JA_NO_SIRC` e o que ainda não se sabe), pela referência
    `rc_assentos:<id>` (com ou sem a data) ou `rc_atos:<id>:…`. Só lê."""
    aid = int(assento_id)
    try:
        return [dict(r) for r in banco(con).ler(
            """SELECT referencia, situacao, protocolo FROM ge_envios
                WHERE central = %s AND situacao <> 'REJEITADO'
                  AND (referencia = %s OR referencia LIKE %s
                       OR referencia LIKE %s)
             ORDER BY id""",
            ("SIRC", f"rc_assentos:{aid}", f"rc_assentos:{aid}:%",
             f"rc_atos:{aid}:%"))]
    except sqlite3.OperationalError:
        return []


def _onde_foi(envios: list[dict]) -> str:
    """O lote da carga (`carga-acervo-NNN`), ou o protocolo, do primeiro envio."""
    protocolo = _texto(envios[0].get("protocolo")) if envios else ""
    achado = _NUMERO_DA_CARGA.search(protocolo)
    if achado:
        return f"carga-acervo-{achado.group(1)}"
    return protocolo or _texto(envios[0].get("situacao") if envios else "")


def _livro_da_matricula(matricula: Any) -> str:
    try:
        p = RCM.partes(_so_digitos_da_matricula(matricula))
    except RCM.MatriculaError:
        return ""
    return p["livro_tipo"] + p["livro"]


def irmas_no_sirc(con, assento_id: int) -> list[dict]:
    """As outras fichas da mesma espécie e número — e do mesmo livro, quando as
    duas matrículas dizem o livro —, ativas ou canceladas, que já foram ao
    SIRC. Cada uma com `assento_id`, `situacao`, `lote` e o `aviso` da tela. Só
    lê. **É aviso, e não recusa**: o ADMIN exclui o registro dela no SIRC-Web
    antes de mandar a ficha incluída."""
    bd = banco(con)
    a = bd.um("SELECT id, especie, numero, matricula FROM rc_assentos "
              "WHERE id=%s", (int(assento_id),))
    if not a or not _texto(a["numero"]):
        return []
    livro = _livro_da_matricula(a["matricula"])
    saida: list[dict] = []
    for r in bd.ler("""SELECT id, situacao, matricula FROM rc_assentos
                        WHERE id <> %s AND especie = %s AND numero = %s
                     ORDER BY id""",
                    (int(assento_id), a["especie"], a["numero"])):
        outro = _livro_da_matricula(r["matricula"])
        if livro and outro and outro != livro:
            continue
        envios = envios_da_ficha(con, r["id"])
        if not envios:
            continue
        situacao = _texto(r["situacao"]).upper() or "ATIVO"
        estado = {"ATIVO": "ativa", "CANCELADO": "cancelada"}.get(
            situacao, situacao.lower())
        lote = _onde_foi(envios)
        saida.append({
            "assento_id": int(r["id"]), "situacao": situacao, "lote": lote,
            "aviso": (f"a ficha {r['id']} ({estado}) foi ao SIRC no lote "
                      f"{lote}; exclua o registro dela no SIRC-Web ANTES de "
                      f"mandar esta, ou ficarão dois registros")})
    return saida


def para_incluir_na_carga(con, assento_id: int, *, segurados: Any = "",
                          incluidos: Any = "") -> dict:
    """A ficha que o ADMIN pode incluir na carga, com `irmas` (o aviso, ver
    `irmas_no_sirc`); ou `SircError` com a frase da tela. Só lê.

    Recusa a ficha que não existe, que não está ATIVA, que não é de espécie da
    carga, que não é de origem `ARQUIVO`, que já está na lista, que já é da
    carga, que já foi ao SIRC, que está segurada, ou que não passa em alguma
    conferência da carga (as de `montar`, a limpeza da v2 e a matrícula
    repetida)."""
    aid = int(assento_id)
    bd = banco(con)
    a = bd.um("""SELECT id, especie, situacao, origem, origem_chave, dados_json
                   FROM rc_assentos WHERE id=%s""", (aid,))
    if not a:
        raise SircError(f"Não há ficha nº {aid}.")
    situacao = _texto(a["situacao"]).upper() or "ATIVO"
    if situacao != "ATIVO":
        raise SircError(f"A ficha {aid} não está ativa ({situacao}): ficha "
                        "cancelada não vai ao SIRC.")
    if _texto(a["especie"]).upper() not in ESPECIES_DA_CARGA:
        raise SircError(f"A ficha {aid} é de {_texto(a['especie']).lower()}, "
                        "que a carga do acervo não leva.")
    origem = _texto(a["origem"]).upper()
    if origem not in ORIGENS_QUE_O_ADMIN_INCLUI:
        raise SircError(
            f"A ficha {aid} é de origem «{origem or 'vazia'}»: só a ficha de "
            "origem ARQUIVO que está fora da carga se inclui por aqui.")
    if aid in incluidos_pelo_admin(incluidos):
        raise SircError(f"A ficha {aid} já está na lista dos incluídos pelo "
                        "ADMIN.")
    if e_papel_transcrito(dict(a)):
        raise SircError(f"A ficha {aid} já é da carga do acervo (livro "
                        "transcrito): não precisa ser incluída.")
    envios = envios_da_ficha(con, aid)
    if envios:
        raise SircError(f"A ficha {aid} já tem envio ao SIRC registrado "
                        f"({_onde_foi(envios)}): não vai de novo pela carga.")
    if aid in segurados_da_carga(segurados):
        raise SircError(f"A ficha {aid} está segurada fora da carga pelo ADMIN. "
                        "Libere-a antes, se for o caso.")
    achados = _fichas_incluidas(con, {aid})
    if not achados:
        raise SircError(f"A ficha {aid} não pode ir pela carga.")
    r = achados[0]
    faltas = o_que_falta(con, r) + faltas_so_da_remessa(con, r)
    faltas += [t for _, t in motivos_da_limpeza(
        r, _nomes_da_carga(con, {aid}).get(aid, []))]
    outros = [i for i in matriculas_repetidas(con).get(
        _so_digitos_da_matricula(r.get("matricula")), []) if i != aid]
    if outros:
        faltas.append("a matrícula é a mesma do assento "
                      + ", ".join(str(i) for i in outros) + " (ativo)")
    if faltas:
        raise SircError(f"A ficha {aid} não passa nas conferências da carga: "
                        + "; ".join(faltas) + ". Corrija pela ficha antes de "
                        "incluir.")
    return {**r, "irmas": irmas_no_sirc(con, aid)}


def _ordem_na_carga(r: dict) -> tuple:
    return (ORDEM_DA_CARGA.get(_texto(r.get("tipo")).upper(), len(ORDEM_DA_CARGA)),
            _data_iso(r.get("data_ato")) or "9999", r.get("assento_id") or 0)


def assinatura_do_lote(lote: dict) -> str:
    """O que o lote leva, em 12 caracteres — para o botão de baixar conferir
    que o lote de agora é o mesmo que a tela mostrou."""
    return hashlib.sha256("|".join(lote.get("referencias") or [])
                          .encode("utf-8")).hexdigest()[:12]


def resumo_da_carga(con, incluidos: Any = None) -> dict:
    """As contagens da abertura da tela, sem montar nada. Só lê.
    `incluidos`: ver `escopo_da_carga`."""
    escopo = escopo_da_carga(con, incluidos)
    faltam = len(sem_os_ja_enviados(con, escopo))
    return {"escopo": len(escopo), "ja_enviados": len(escopo) - faltam,
            "faltam": faltam}


def carga_do_acervo(con, *, cns: str, obitos_conferidos: Any = "",
                    segurados: Any = "", gemeas: Any = "",
                    incluidos: Any = None) -> dict:
    """A carga do acervo em lotes, e quem fica de fora com o motivo. Só lê.

    `obitos_conferidos` é o valor da configuração
    `CHAVE_DOS_OBITOS_CONFERIDOS`; `segurados`, o de `CHAVE_DOS_SEGURADOS` (o
    segurado pelo ADMIN fica de fora, com o motivo dele em primeiro lugar, e
    sai também em `segurados`); `gemeas`, o de `CHAVE_DAS_GEMEAS_LIBERADAS` (a
    ficha liberada não fica de fora pela matrícula repetida daquelas gêmeas, e
    as gêmeas ficam; sai em `gemeas_liberadas`). O retido pela matrícula
    repetida com as gêmeas todas fora da carga traz `gemeos_fora_da_carga`: é
    o que o ADMIN pode liberar. Devolve o que `montar` devolve (os lotes já
    na ordem da carga, cada um com a `assinatura`), e mais: `escopo`,
    `ja_enviados`, `faltam`, `prontos` (os registros dos lotes),
    `obitos_a_conferir`, `obitos_liberados` (os marcados «pode mandar» que
    ainda faltam) e `por_motivo` (quantos ficaram de fora por categoria — a
    primeira de cada um).

    `incluidos` é o valor de `CHAVE_DOS_INCLUIDOS` (`None` o lê do banco): a
    ficha `ARQUIVO` incluída pelo ADMIN entra no escopo e segue o caminho das
    outras (T090); sai também em `incluidos_pelo_admin`, com o `estado` e os
    `avisos` de `irmas_no_sirc`."""
    if incluidos is None:
        incluidos = incluidos_gravados(con)
    escopo = escopo_da_carga(con, incluidos)
    faltam = sorted(sem_os_ja_enviados(con, escopo), key=_ordem_na_carga)
    liberados = obitos_liberados(obitos_conferidos)
    seguros_do_admin = segurados_da_carga(segurados)
    repetidas = matriculas_repetidas(con)
    nomes = _nomes_da_carga(con, {r.get("assento_id") for r in faltam})
    # A FICHA LIBERADA PELO ADMIN E A GÊMEA QUE FICA DE FORA (etapa 7A).
    fichas_liberadas = gemeas_liberadas(gemeas)
    gemea_de = {g: aid for aid, d in fichas_liberadas.items()
                for g in d["gemeos"]}
    no_escopo = {r.get("assento_id") for r in escopo}

    candidatos: list[dict] = []
    de_fora: list[dict] = []
    obitos_a_conferir: list[dict] = []
    for r in faltam:
        aid = r.get("assento_id")
        motivos = motivos_da_limpeza(r, nomes.get(aid, []))
        outros = [i for i in repetidas.get(
            _so_digitos_da_matricula(r.get("matricula")), []) if i != aid]
        if aid in fichas_liberadas:
            outros = [i for i in outros
                      if i not in fichas_liberadas[aid]["gemeos"]]
        if outros:
            motivos.append((MATRICULA_REPETIDA, (
                "a matrícula é a mesma do assento "
                + ", ".join(str(i) for i in outros)
                + " (ativo) — confira no SIRC-Web qual está lá antes de "
                "mandar")))
        if aid in gemea_de:
            motivos.append((GEMEA_FICA_DE_FORA, (
                f"o ADMIN liberou o assento {gemea_de[aid]}, da mesma "
                "matrícula, no lugar deste: este fica fora da carga")))
        segurar = (_texto(r.get("tipo")).upper() in ESPECIES_A_CONFERIR
                   and aid not in liberados)
        if not motivos and not segurar and aid not in seguros_do_admin:
            if (_texto(r.get("tipo")).upper() == "NASCIMENTO"
                    and cpf_incerto(r.get("cpf_registrado"))):
                r = {**r, CPF_INCERTO_NA_CARGA: True}
            candidatos.append(r)
            continue
        faltas = o_que_falta(con, r) + faltas_so_da_remessa(con, r)
        motivos = [(_categoria_da_falta(f), f) for f in faltas] + motivos
        if aid in seguros_do_admin:
            motivos.insert(0, (SEGURADO_PELO_ADMIN, f"{SEGURADO_PELO_ADMIN}: "
                                                    f"{seguros_do_admin[aid]}"))
        if not motivos:
            motivos = [(OBITO_A_CONFERIR, TEXTO_DO_OBITO_A_CONFERIR)]
            obitos_a_conferir.append(r)
        de_fora.append({"nome": r.get("nome"), "tipo": r.get("tipo"),
                        "onde": r.get("onde"), "assento_id": aid,
                        "data_ato": r.get("data_ato"),
                        "categoria": motivos[0][0],
                        "categorias": [c for c, _ in motivos],
                        "faltas": [t for _, t in motivos],
                        "gemeos_fora_da_carga": (
                            outros if outros and not any(
                                i in no_escopo for i in outros) else [])})

    montado = montar(con, candidatos, cns=cns)
    por_id = {r.get("assento_id"): r for r in candidatos}
    for x in montado["retidos"]:
        x["data_ato"] = por_id.get(x.get("assento_id"), {}).get("data_ato")
        x["categorias"] = [_categoria_da_falta(f) for f in x["faltas"]]
        x["categoria"] = x["categorias"][0]
    retidos_ids = {x.get("assento_id") for x in montado["retidos"]}
    for lote in montado["lotes"]:
        lote["assinatura"] = assinatura_do_lote(lote)

    retidos = sorted(de_fora + montado["retidos"], key=lambda x: (
        ORDEM_DA_CARGA.get(_texto(x.get("tipo")).upper(), len(ORDEM_DA_CARGA)),
        _data_iso(x.get("data_ato")) or "9999", x.get("assento_id") or 0))
    por_motivo: dict[str, int] = {}
    for x in retidos:
        por_motivo[x["categoria"]] = por_motivo.get(x["categoria"], 0) + 1
    return {**montado, "retidos": retidos, "escopo": len(escopo),
            "ja_enviados": len(escopo) - len(faltam), "faltam": len(faltam),
            "prontos": [r for r in candidatos
                        if r.get("assento_id") not in retidos_ids],
            "obitos_a_conferir": obitos_a_conferir,
            "obitos_liberados": [r for r in faltam
                                 if r.get("assento_id") in liberados
                                 and _texto(r.get("tipo")).upper()
                                 in ESPECIES_A_CONFERIR],
            "segurados": [{"assento_id": aid, "motivo": motivo}
                          for aid, motivo in sorted(seguros_do_admin.items())],
            "gemeas_liberadas": [{"assento_id": aid, **d}
                                 for aid, d in sorted(fichas_liberadas.items())],
            "incluidos_pelo_admin": _estado_dos_incluidos(
                con, incluidos, escopo=escopo, faltam=faltam,
                candidatos=candidatos, retidos=retidos),
            "cpf_incerto_sem_cpf": [r.get("assento_id") for r in candidatos
                                    if r.get(CPF_INCERTO_NA_CARGA)
                                    and r.get("assento_id") not in retidos_ids
                                    and cpf_vai_ignorado_na_carga(r.get("cpf_registrado"))],
            "por_motivo": por_motivo}


def _estado_dos_incluidos(con, incluidos: Any, *, escopo, faltam, candidatos,
                          retidos) -> list[dict]:
    """A lista dos incluídos pelo ADMIN para a tela: cada ficha com o `estado`
    na carga de agora, os `avisos` das irmãs no SIRC (enquanto ela não foi) e
    `pode_tirar`. Só lê."""
    no_escopo = {r.get("assento_id") for r in escopo}
    falta = {r.get("assento_id") for r in faltam}
    retida = {x.get("assento_id"): x for x in retidos}
    pronta = {r.get("assento_id") for r in candidatos} - set(retida)
    saida = []
    for aid, d in sorted(incluidos_pelo_admin(incluidos).items()):
        envios = envios_da_ficha(con, aid)
        if envios:
            estado = f"já foi ao SIRC ({_onde_foi(envios)})"
        elif aid not in no_escopo:
            estado = ("fora da carga: a ficha não está mais ativa, ou não é "
                      "mais de origem ARQUIVO")
        elif aid in pronta:
            estado = "pronta: entra no lote da espécie dela"
        elif aid in retida:
            estado = "retida: " + "; ".join(retida[aid].get("faltas") or [])
        else:
            estado = "na carga" if aid in falta else "já foi ao SIRC"
        saida.append({"assento_id": aid, **d, "estado": estado,
                      "avisos": ([] if envios else
                                 [x["aviso"] for x in irmas_no_sirc(con, aid)]),
                      "pode_tirar": not envios})
    return saida


#: As colunas da «Lista para conferir» — sem nome e sem CPF: é para cruzar à
#: mão com o SIRC-Web, pela matrícula ou por livro, folha e termo.
COLUNAS_DA_LISTA = ("assento_id", "especie", "situacao", "matricula", "livro",
                    "folha", "termo", "data_registro", "data_fato")


def _data_br(valor: Any) -> str:
    iso = _data_iso(valor)
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else ""


def lista_para_conferir(carga: dict, especie: str = "") -> str:
    """O CSV da «Lista para conferir»: os prontos e os óbitos seguros para a
    conferência, na ordem da carga. Só calcula; nome e CPF não entram."""
    import io
    import csv_seguro as CSVS
    alvo = _texto(especie).upper()
    saida = io.StringIO()
    escritor = CSVS.escritor(saida, delimiter=";", lineterminator="\r\n")
    escritor.writerow(COLUNAS_DA_LISTA)
    linhas = ([(r, "pronto") for r in carga.get("prontos") or []]
              + [(r, "óbito a conferir")
                 for r in carga.get("obitos_a_conferir") or []])
    linhas.sort(key=lambda par: _ordem_na_carga(par[0]))
    for r, situacao in linhas:
        tipo = _texto(r.get("tipo")).upper()
        if alvo and tipo != alvo:
            continue
        matricula = _so_digitos_da_matricula(r.get("matricula"))
        livro = folha = termo = ""
        try:
            p = RCM.partes(matricula)
        except RCM.MatriculaError:
            p = None
        if p:
            # NA FORMA DO SIRC-WEB («CCCCCCAASS-AAAA-L-LLLLL-FFF-TTTTTTT-DD»),
            # e com hífen: a planilha não a lê como número e não a arredonda.
            matricula = "-".join((p["cns"] + p["acervo"] + p["servico"],
                                  p["ano"], p["livro_tipo"], p["livro"],
                                  p["folha"], p["termo"], p["dv"]))
            livro, folha, termo = (str(int(p["livro"])), str(int(p["folha"])),
                                   str(int(p["termo"])))
        escritor.writerow((r.get("assento_id"), tipo, situacao, matricula,
                           livro, folha, termo, _data_br(r.get("data_ato")),
                           _data_br(r.get("data_fato"))))
    return saida.getvalue()


# **O ENVIO DO LOTE SE REGISTRA NA TELA — 10/12/2026.** Sem o registro em
# `ge_envios`, a montagem seguinte oferece de novo o mesmo lote, e
# `sirc_alteracao_acervo.elegibilidade` recusa as averbações desses assentos
# (ela exige a inclusão «por arquivo da carga»). As cargas de 04/12 e 06/12
# foram gravadas fora das rotas; esta é a forma do sistema, com a MESMA
# frase do protocolo (`sirc_alteracao_acervo._PROTOCOLOS_DA_CARGA`, a
# primeira) e o MD5 do `.mrc` — é ele que `abrir_mrc` confere.
PROTOCOLO_DO_LOTE_DA_CARGA = "SIRC-Web {data}, carga-acervo-{numero:03d} (arquivo {md5})"
_NUMERO_DA_CARGA = re.compile(r"carga-acervo-(\d{3})")


def md5_do_mrc(xml: str, *, cns: str) -> str:
    """O MD5 do `.mrc` do lote — o mesmo arquivo que a tela baixa, porque o
    `.mrc` sai igual sempre que o conteúdo é igual (`arquivo_mrc`)."""
    return hashlib.md5(arquivo_mrc(xml, cns=cns)).hexdigest()


def proximo_numero_da_carga(con) -> int:
    """O NNN do próximo `carga-acervo-NNN`: depois do maior já registrado em
    `ge_envios` (as cargas de 04/12 foram até o 066). Só lê."""
    try:
        linhas = banco(con).ler(
            "SELECT protocolo FROM ge_envios WHERE protocolo LIKE %s",
            ("%carga-acervo-%",))
    except sqlite3.OperationalError:
        return 1
    maior = 0
    for linha in linhas:
        for numero in _NUMERO_DA_CARGA.findall(_texto(linha["protocolo"])):
            maior = max(maior, int(numero))
    return maior + 1


def lote_ja_registrado(con, md5: str) -> bool:
    """Se já há envio registrado com este arquivo. Só lê."""
    try:
        return bool(banco(con).ler(
            "SELECT 1 FROM ge_envios WHERE central = %s AND protocolo LIKE %s "
            "LIMIT 1", ("SIRC", f"%(arquivo {md5})%")))
    except sqlite3.OperationalError:
        return False


def protocolo_do_lote(numero: int, md5: str, dia: date) -> str:
    return PROTOCOLO_DO_LOTE_DA_CARGA.format(
        data=dia.strftime("%d/%m/%Y"), numero=numero, md5=md5)


# ------------------------------------- os TRÊS ATOS, embutidos na Alteração
#
# **NÃO HÁ ENVELOPE PRÓPRIO PARA AVERBAÇÃO/ANOTAÇÃO/RETIFICAÇÃO** — medido no
# manual (seção 6.1): eles são blocos (`averbacoesNascimento`, etc.) dentro
# do MESMO `registroXAlteracao` que carrega o registro inteiro de novo. As
# tags mudam por espécie, mas a estrutura interna é idêntica nas três.
_TAG_DOS_ATOS: dict[str, tuple[str, str, str]] = {
    "NASCIMENTO": ("averbacoesNascimento", "anotacoesNascimento",
                  "retificacoesNascimento"),
    "CASAMENTO": ("averbacoesCasamento", "anotacoesCasamento",
                 "retificacoesCasamento"),
    "CASAMENTO_RELIGIOSO": ("averbacoesCasamento", "anotacoesCasamento",
                           "retificacoesCasamento"),
    "OBITO": ("averbacoesObito", "anotacoesObito", "retificacoesObito"),
    "NATIMORTO": ("averbacoesObito", "anotacoesObito", "retificacoesObito"),
}

# **`motivoAverbacao` É MEDIDO CONTRA A PRODUÇÃO** — das 37 averbações reais
# desta casa (33 de nascimento, 4 de casamento), **36 são o mutirão do art.
# 347** (CPF/RG averbados em massa), que bate exatamente com o valor
# `ANOTACAO_CPF` do enum — presente nas TRÊS espécies
# (`motivoAverbacaoNascimento`/`Casamento`/`Obito`). A única exceção
# («Determinação do oficial…», uma correção de livro físico) não bate com
# nenhum motivo estruturado, e cai em `OUTROS` — que o próprio manual
# reserva para isso, exigindo o complemento junto.
_MOTIVO_AVERBACAO_POR_PALAVRA: tuple[tuple[str, str], ...] = (
    ("ART. 347", "ANOTACAO_CPF"),
)


# A REFERÊNCIA INTERNA NÃO VAI AO SIRC — decisão do titular, 10/12/2026 (T061).
#
#   O fundamento da anotação lançada pela pendência de `rc_anotacoes` termina
#   com o rastro do sistema: «(assento N)», «; pendência rc_anotacoes N» e, na
#   compartilhada, «(alvo NASCIMENTO, …)» logo depois. Isso é do banco, e não do
#   registro: no SIRC vira texto que ninguém lá entende. O corte é SÓ no que se
#   monta para o XML — `rc_atos.fundamento` não muda — e é estreito de
#   propósito («cuidado para não cortar nada indevidamente»): o parêntese de lei,
#   a palavra «assento» no texto jurídico e o «(alvo …)» que não vem colado à
#   pendência ficam. Medido na réplica: só seis atos mudam.
#   Os espaços têm teto ({0,8}): o `[ \t]*` aberto no começo das alternativas
#   ficava quadrático com uma fileira de espaços (CodeQL, «polynomial regular
#   expression»). Nos textos reais é um espaço só.
_REFERENCIA_DO_SISTEMA = re.compile(
    r"[ \t]{0,8}\(assento \d+\)"
    r"|[ \t]{0,8};[ \t]{0,8}pend[eê]ncia rc_anotacoes \d+(?: {0,8}\(alvo [^()]*\))?")
#: O que sobra solto nas pontas depois do corte.
_SOLTO_NAS_PONTAS = " \t;,"


def complemento_para_o_sirc(fundamento: Any) -> tuple[str, list[str]]:
    """O texto do ato como vai ao SIRC, e os trechos cortados. Só calcula.

    Usado por `_bloco_dos_atos` (a remessa e a alteração do acervo montam por
    ele) e pela tela da alteração, que mostra o que não vai.
    """
    texto = _texto(fundamento)
    cortados = [m.group(0).strip() for m in _REFERENCIA_DO_SISTEMA.finditer(texto)]
    if not cortados:
        return texto, []
    return _REFERENCIA_DO_SISTEMA.sub("", texto).strip(_SOLTO_NAS_PONTAS), cortados


# O FUNDAMENTO QUE NÃO É FUNDAMENTO — decisões do titular de 10/12/2026 (T061).
#
#   «Sem fundamento» é o texto que, já sem a referência interna, fica com menos
#   de 10 caracteres (o mínimo do SIRC), ou que é SÓ a marca da importação do
#   acervo gravada por `rc_acervo_lote`: «Transcrito do livro de papel
#   (acervo), lote <12 hex>.», com ou sem « A nota não traz data; vale a do
#   registro.». O texto inteiro tem de ser a marca: com qualquer coisa a mais,
#   é fundamento. As outras formas de «Transcrito do livro de papel (acervo),
#   …» (importação de / lançamento de / lançado em) continuam valendo, por ora;
#   uma forma nova entra com uma linha em `_SO_A_MARCA_DA_IMPORTACAO`.
_SO_A_MARCA_DA_IMPORTACAO: tuple[re.Pattern, ...] = (
    re.compile(r"Transcrito do livro de papel \(acervo\), lote [0-9a-f]{12}\."),
    re.compile(r"Transcrito do livro de papel \(acervo\), lote [0-9a-f]{12}\."
               r" A nota não traz data; vale a do registro\."),
)
#: O complemento que o SIRC aceita: de 10 a 1.000 caracteres.
MINIMO_DO_COMPLEMENTO = 10
MAXIMO_DO_COMPLEMENTO = 1000


def fundamento_valido(fundamento: Any) -> bool:
    """Se o texto do ato é fundamento para o SIRC. Só calcula.

    A régua ÚNICA: a remessa (`o_que_falta`, `_bloco_dos_atos`), a régua da
    alteração do acervo e a tela «SIRC: fundamento do ato» usam esta."""
    texto = complemento_para_o_sirc(fundamento)[0].strip()
    return (len(texto) >= MINIMO_DO_COMPLEMENTO
            and not any(p.fullmatch(texto) for p in _SO_A_MARCA_DA_IMPORTACAO))


# AS OUTRAS FORMAS DA MARCA DE LANÇAMENTO DO ACERVO — SÓ PARA O CPF (titular,
# 10/12/2026, «CPF sempre pela natureza»): nunca vão como complemento do
# ANOTACAO_CPF. Para as outras naturezas continuam valendo como fundamento.
_OUTRAS_MARCAS_DO_ACERVO: tuple[re.Pattern, ...] = (
    re.compile(r"Transcrito do livro de papel \(acervo\), "
               r"(importação de|lançamento de|lançado em) \d{2}/\d{2}/\d{4}\."
               r"( \[Data não legível na transcrição do livro: o ato está com a "
               r"data do registro\.\])?"),
)


def _so_a_marca_do_acervo(texto: str) -> bool:
    """Se o texto (já cortado) é só uma marca de lançamento do acervo, em
    qualquer forma conhecida. Só para o complemento do CPF."""
    return any(p.fullmatch(texto.strip()) for p in
               _SO_A_MARCA_DA_IMPORTACAO + _OUTRAS_MARCAS_DO_ACERVO)


#: O sinal, no fundamento ORIGINAL, de que a data do ato é a do registro, e não
#: a da nota (`rc_acervo_lote` e as transcrições com data ilegível). Só avisa.
_DATA_E_A_DO_REGISTRO = (
    "A nota não traz data; vale a do registro.",
    "[Data não legível na transcrição do livro: o ato está com a data do registro.]",
)


def data_e_a_do_registro(fundamento: Any) -> bool:
    """Se o fundamento diz que a data do ato é a do registro. Só calcula."""
    texto = _texto(fundamento)
    return any(sinal in texto for sinal in _DATA_E_A_DO_REGISTRO)


# O MOTIVO PELA NATUREZA, SÓ NO ATO SEM FUNDAMENTO — titular, 10/12/2026
# («C só nos sem fundamento, por enquanto»). Com fundamento válido, nada muda:
# o motivo sai do texto e, se for OUTROS, o fundamento vai como complemento.
# Sem ele, a natureza da tela da averbação diz o motivo — só onde o enum
# `motivoAverbacao{Especie}` do XSD tem o valor — e não vai complemento. A
# averbação que continua OUTROS sem fundamento, e a anotação e a retificação
# sem fundamento, ficam RETIDAS (`falta_do_fundamento`): não se inventa texto.
_MOTIVO_PELA_NATUREZA: dict[str, dict[str, str]] = {
    "cpf_347": {"NASCIMENTO": "ANOTACAO_CPF", "CASAMENTO": "ANOTACAO_CPF",
                "OBITO": "ANOTACAO_CPF", "NATIMORTO": "ANOTACAO_CPF"},
    "alteracao_nome": {"NASCIMENTO": "ALTERACAO_NOME"},
    "reconhecimento_filiacao": {"NASCIMENTO": "RECONHECIMENTO_FILIACAO"},
}


def _e_do_cpf(especie: Any, ato: dict) -> bool:
    return (_texto(ato.get("natureza")).lower() == "cpf_347"
            and _texto(especie).upper() in _MOTIVO_PELA_NATUREZA["cpf_347"])


def motivo_da_averbacao(especie: Any, ato: dict) -> str:
    """O `motivoAverbacao` da averbação. Só calcula (ver acima).

    O CPF VAI SEMPRE PELA NATUREZA (titular, 10/12/2026): `cpf_347` é
    ANOTACAO_CPF qualquer que seja o fundamento."""
    texto = complemento_para_o_sirc(ato.get("fundamento"))[0]
    if _e_do_cpf(especie, ato):
        return _MOTIVO_PELA_NATUREZA["cpf_347"][_texto(especie).upper()]
    if not fundamento_valido(ato.get("fundamento")):
        pela_natureza = _MOTIVO_PELA_NATUREZA.get(
            _texto(ato.get("natureza")).lower(), {}).get(_texto(especie).upper())
        if pela_natureza:
            return pela_natureza
    return _motivo_averbacao(texto)


def complemento_do_cpf(ato: dict) -> str | None:
    """O complemento da averbação do CPF (natureza `cpf_347`), ou None: só o
    fundamento válido, de 10 a 1.000 caracteres, já cortado, e nunca a marca de
    lançamento do acervo, em forma nenhuma. Só calcula."""
    texto = complemento_para_o_sirc(ato.get("fundamento"))[0]
    if (not fundamento_valido(ato.get("fundamento"))
            or len(texto) > MAXIMO_DO_COMPLEMENTO or _so_a_marca_do_acervo(texto)):
        return None
    return texto


_ROTULO_DO_ATO = {"AVERBACAO": "a averbação", "ANOTACAO": "a anotação",
                  "RETIFICACAO": "a retificação"}


def falta_do_fundamento(especie: Any, ato: dict, assento_id: Any = None) -> str:
    """O motivo de reter o ato sem fundamento, ou "". Só calcula.

    Diz onde se escreve — o retido sem caminho ninguém conserta."""
    tipo_ato = _texto(ato.get("tipo")).upper()
    if tipo_ato not in _ROTULO_DO_ATO or fundamento_valido(ato.get("fundamento")):
        return ""
    if tipo_ato == "AVERBACAO" and motivo_da_averbacao(especie, ato) != "OUTROS":
        return ""
    texto = complemento_para_o_sirc(ato.get("fundamento"))[0]
    if not texto:
        porque = ("motivo OUTROS sem complemento" if tipo_ato == "AVERBACAO"
                  else "o ato não tem texto, e não se inventa o complemento")
    elif len(texto) < MINIMO_DO_COMPLEMENTO:
        porque = (f"o complemento tem {len(texto)} caractere(s), e o mínimo é "
                  f"{MINIMO_DO_COMPLEMENTO}")
    else:
        porque = ("o texto é só a marca da importação do acervo, que não é o "
                  "fundamento do ato")
    dia = _texto(ato.get("data_ato"))[:10] or "sem data"
    onde = (f" (/rcpn/{int(assento_id)}/sirc-fundamento-do-ato)"
            if _texto(assento_id).isdigit() else "")
    return (f"{_ROTULO_DO_ATO[tipo_ato]} de {dia}: {porque}; o SIRC exige o "
            "texto: escreva o fundamento em «SIRC: fundamento do ato» na ficha "
            f"do assento{onde}")


def _motivo_averbacao(fundamento: Any) -> str:
    """O `motivoAverbacao` medido, ou `OUTROS` — nunca inventado. Só calcula."""
    bruto = _texto(fundamento).upper()
    for pedaco, motivo in _MOTIVO_AVERBACAO_POR_PALAVRA:
        if pedaco in bruto:
            return motivo
    return "OUTROS"


# ------------------------------- a DATA DO MOTIVO da averbação (09/12/2026)
#
# **«Averbação 1 - Data do Motivo: Campo obrigatório»** — assim o SIRC recusou
# a primeira alteração mandada pela API (09/12/2026). A resposta da chamada foi
# uma queda de conexão; o motivo só apareceu no «Relatório de Movimentos com
# Erro» do SIRC-Web. `dataMotivoAverbacao` (xs:dateTime, logo depois de
# `motivoAverbacao`, no bloco de averbação das três espécies) nunca tinha
# saído daqui — em remessa, inclusão ou alteração. O manual (4.8) quer a data
# do motivo menor ou igual à da averbação (ver `ATOS_COM_DATA`).
#
# DECISÃO DO TITULAR (09/12/2026, «opção C», mista): «administrativas (art.
# 110 / OUTROS e ANOTACAO_CPF): data do ato; judiciais: data da sentença».
#   · averbação ADMINISTRATIVA: a data do motivo é a DATA DO ATO;
#   · averbação JUDICIAL: a data da SENTENÇA, informada pela escrevente em
#     `rc_atos.data_motivo` (tela «SIRC: data do motivo», em
#     `sirc_alteracao_acervo_web`). Sem ela, a averbação fica RETIDA.
#
# COMO SE RECONHECE (`natureza_do_motivo`), nesta ordem:
#   1. motivo `ANOTACAO_CPF` ou natureza `cpf_347`: SEMPRE administrativa — a
#      natureza e o motivo valem mais que o texto (o teor do CPF averbado
#      costuma citar o juiz que autorizou o REGISTRO, e não a averbação);
#   2. sinal de juízo no fundamento ou no teor: JUDICIAL;
#   3. o resto — OUTROS, art. 110, escritura pública, «de ofício» — é
#      ADMINISTRATIVA. Judicial só com sinal positivo.
#
# `dataSentencaJudicial` e `processoJudicial` NÃO saem: o manual pede a data
# da sentença também menor ou igual à da averbação, mas não se mediu se o SIRC
# exige o processo junto, nem se a data da sentença e a do motivo podem ser a
# mesma. Fica como pergunta ao titular.
ADMINISTRATIVA = "ADMINISTRATIVA"
JUDICIAL = "JUDICIAL"

#: A natureza da tela da averbação (`ato_selado.NATUREZAS_AVERBACAO_CIVIL`)
#: que é sempre administrativa, diga o texto o que disser.
NATUREZA_DO_CPF = "cpf_347"

# Sobre o texto sem acento e em minúsculas. As fórmulas que CITAM o juízo para
# dizer que ele não é preciso saem antes de procurar o sinal: o próprio art.
# 110 diz «independentemente de prévia autorização judicial». A citação do
# Código de Processo Civil, como lei, também não é processo.
_NAO_E_JUIZO = re.compile(r"\bcodigo de processo civil\b|\bcpc\b|"
    r"(independente\w* de |sem (necessidade de )?|dispensad\w* (a |de )?)"
    r"(previa |prévia )?(autorizacao|manifestacao|ordem|decisao|intervencao|"
    r"processo|homologacao) judicia\w*"
    r"|\bprocess\w* (administrativ|extrajudicia|de habilitacao)\w*"
    r"|\bjui[zs]a? de paz\b")
_SINAL_DE_JUIZO = re.compile(
    r"\bsentenc|\bmandado|\bprocesso\b|\bautos\b|\bjui[zs](a|o|ado)?\b"
    r"|(?<![a-z])judicia|\bvara\b|transit\w* em julgado"
    r"|\bart(igo|\.)?\s*109\b")


def _sem_acento_minusculo(valor: Any) -> str:
    t = unicodedata.normalize("NFD", _texto(valor).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def natureza_do_motivo(ato: dict) -> str:
    """`ADMINISTRATIVA` ou `JUDICIAL` — da averbação. Só calcula.

    O CPF (motivo ou natureza) é sempre administrativo; fora dele, judicial só
    com sinal de juízo no fundamento ou no teor (sem acento). Ver o cabeçalho."""
    if (_texto(ato.get("natureza")).lower() == NATUREZA_DO_CPF
            or _motivo_averbacao(ato.get("fundamento")) == "ANOTACAO_CPF"):
        return ADMINISTRATIVA
    texto = _NAO_E_JUIZO.sub(" ", _sem_acento_minusculo(
        f"{_texto(ato.get('fundamento'))} \n {_texto(ato.get('teor'))}"))
    return JUDICIAL if _SINAL_DE_JUIZO.search(texto) else ADMINISTRATIVA


def data_do_motivo(ato: dict) -> str:
    """O `dataMotivoAverbacao` (xs:dateTime), ou "" quando não se sabe. Só calcula.

    Administrativa: a data do ato. Judicial: a data da sentença informada
    (`data_motivo`), e só se não for depois da averbação."""
    if natureza_do_motivo(ato) == ADMINISTRATIVA:
        return data_hora_sirc(ato.get("data_ato"))
    informada = _texto(ato.get("data_motivo"))[:10]
    if not data_hora_sirc(informada) or informada > _texto(ato.get("data_ato"))[:10]:
        return ""
    return data_hora_sirc(informada)


def falta_da_data_do_motivo(ato: dict, assento_id: Any = None) -> str:
    """O motivo de reter a averbação pela data do motivo, ou "". Só calcula.

    Diz onde se informa — o retido sem caminho ninguém conserta (relato #13)."""
    if _texto(ato.get("tipo")).upper() != "AVERBACAO" or data_do_motivo(ato):
        return ""
    if natureza_do_motivo(ato) == ADMINISTRATIVA:
        return ""                       # sem data do ato; a regra de cima já diz
    dia = _texto(ato.get("data_ato"))[:10] or "sem data"
    onde = (f" (/rcpn/{int(assento_id)}/sirc-data-do-motivo)"
            if _texto(assento_id).isdigit() else "")
    informada = _texto(ato.get("data_motivo"))[:10]
    if informada:
        return (f"a averbação judicial de {dia} tem a data da sentença "
                f"{informada}, que não serve (data inválida ou depois da "
                "averbação): corrija em «SIRC: data do motivo» na ficha do "
                f"assento{onde}")
    return (f"a averbação judicial de {dia} sem a data da sentença (o SIRC "
            "exige a data do motivo): informe em «SIRC: data do motivo» na "
            f"ficha do assento{onde}")


def _bloco_dos_atos(especie: str, atos: list[dict]) -> str:
    """Os blocos `averbacoes{Especie}`/`anotacoes{Especie}`/
    `retificacoes{Especie}`: **PRIMEIRO TODAS AS AVERBAÇÕES, DEPOIS AS
    ANOTAÇÕES, DEPOIS AS RETIFICAÇÕES** — a ordem do `xs:sequence` do
    `registro{Especie}Alteracao` nos três XSD —, e dentro de cada tipo a da
    data, mais antigo primeiro.

    **ATÉ 09/12/2026 SAÍAM SÓ NA ORDEM DA DATA** (PRJ-06, fase 4): a
    retificação lavrada antes de uma averbação saía antes dela, e o XSD
    recusava o arquivo (assentos 8346 e 8399, medidos na réplica).

    **`motivoAnotacao` E O CAMPO ALTERADO DA RETIFICAÇÃO NÃO SÃO
    MEDIDOS** — esta casa tem **zero** anotações e retificações em
    produção (só averbação, e só a do art. 347). Por isso as duas usam
    `OUTROS`/o texto livre de `fundamento`, que o manual aceita como
    alternativa sempre que a classificação não é conhecida (\"ao menos um
    dos campos é obrigatório\" — nunca os dois em branco).
    """
    tag_averbacao, tag_anotacao, tag_retificacao = _TAG_DOS_ATOS.get(
        especie, _TAG_DOS_ATOS["NASCIMENTO"])
    por_tipo: dict[str, list[str]] = {"AVERBACAO": [], "ANOTACAO": [],
                                      "RETIFICACAO": []}
    for ato in sorted(atos, key=lambda a: _texto(a.get("data_ato"))):
        tipo_ato = _texto(ato.get("tipo")).upper()
        data = data_hora_sirc(ato.get("data_ato"))
        fundamento, _cortado = complemento_para_o_sirc(ato.get("fundamento"))
        if tipo_ato == "AVERBACAO":
            motivo = motivo_da_averbacao(especie, ato)
            complementares = (_tag("dadosComplementares", fundamento)
                             if motivo == "OUTROS" else "")
            # A DATA DO MOTIVO (09/12/2026), na ordem do `xs:sequence`: logo
            # depois do motivo. Vazia só na judicial sem a data da sentença,
            # que `o_que_falta` já reteve — não chega aqui pela remessa.
            dia_do_motivo = data_do_motivo(ato)
            if _e_do_cpf(especie, ato):              # T061: «CPF sempre pela natureza»
                do_cpf = complemento_do_cpf(ato)
                complementares = _tag("dadosComplementares", do_cpf) if do_cpf else ""
            por_tipo["AVERBACAO"].append(
                f"<{tag_averbacao}>"
                f"{_tag('dataAverbacao', data)}"
                f"{_tag('motivoAverbacao', motivo)}"
                f"{_tag('dataMotivoAverbacao', dia_do_motivo) if dia_do_motivo else ''}"
                f"{complementares}"
                f"</{tag_averbacao}>")
        elif tipo_ato == "ANOTACAO":
            por_tipo["ANOTACAO"].append(
                f"<{tag_anotacao}>"
                f"{_tag('dataAnotacao', data)}"
                f"{_tag('motivoAnotacao', 'OUTROS')}"
                f"{_tag('dadosComplementares', fundamento) if fundamento else ''}"
                f"</{tag_anotacao}>")
        elif tipo_ato == "RETIFICACAO":
            por_tipo["RETIFICACAO"].append(
                f"<{tag_retificacao}>"
                f"{_tag('dataRetificacao', data)}"
                f"{_tag('dadosComplementares', fundamento) if fundamento else ''}"
                f"</{tag_retificacao}>")
    return "".join(por_tipo["AVERBACAO"] + por_tipo["ANOTACAO"]
                   + por_tipo["RETIFICACAO"])


def _filiacoes_nascimento(con,
                          assento_id: Any) -> str:
    """As `filiacoesNascimento`, com `minOccurs="2"` no XSD — e o módulo não
    montava nenhuma.

    **DUAS OCORRÊNCIAS, SEMPRE**, mesmo quando um dos genitores é
    desconhecido: o XSD conta ELEMENTOS, e um `<filiacoesNascimento>` com
    `nomeIgnorado` continua sendo um elemento. Marcar como ignorado é
    honesto; omitir o segundo bloco quebraria a estrutura que a Central
    exige, e não é a mesma coisa que "não temos o pai".
    """
    if con is None or assento_id is None:
        pessoas = {}
    else:
        pessoas = {p["papel"]: p for p in
                   RCA.pessoas_do_assento(con, assento_id, ("PAI", "MAE"))}
    partes = []
    for papel in ("PAI", "MAE"):
        pessoa = dict(pessoas.get(papel) or {})
        # **«NÃO DECLARADO» NÃO É NOME** — o SIRC recusou o pai assim
        # (ver `nome_ausente`). A filiação vai ignorada por inteiro: sem o
        # nome, nada do resto dela (manual, 5.1, «Dados da Filiação»).
        if nome_ausente(pessoa.get("nome")):
            pessoa = {}
        nome = _texto(pessoa.get("nome"))
        sexo_bruto = _texto(pessoa.get("sexo")).upper()
        # **NA ORDEM DO `xs:sequence` DE `filiacaoNascimento`** — e cada um
        # destes o SIRC-Web de produção cobrou em 09/10/2026, por genitor.
        nat_mun, nat_uf = _municipio_sirc(con, pessoa.get("naturalidade_cidade"),
                                          pessoa.get("naturalidade_uf"))
        cpf = _cpf_da_pessoa(pessoa)
        data_nasc = data_hora_sirc(pessoa.get("data_nascimento")) \
            if _texto(pessoa.get("data_nascimento")) else ""
        idade = _texto(pessoa.get("idade_no_fato"))
        idade = idade if idade.isdigit() and len(idade) <= 3 else ""
        blocos = [
            (_tag("codigoIBGEMunicipioNaturalidade", int(nat_mun))
             if nat_mun else ""),
            # A naturalidade NÃO foi cobrada em 09/10: sai quando se acha o
            # município, e fica de fora (como sempre ficou) quando não.
            (_tag("codigoIBGEUFNaturalidade", int(nat_uf)) if nat_uf else ""),
            # A profissão é CÓDIGO da CBO-CNIS, e essa tabela não veio para
            # esta casa — o texto («lavrador») está no assento, o código não.
            # Ignorada é a verdade; «-2 = outras» seria afirmar uma escolha.
            _tag("codigoOcupacaoSDCIgnorado", "true"),
            # Data OU idade: com a data, a idade fica de fora (a mesma regra
            # que o validador aplica ao falecido — «a idade não deve ser
            # informada quando a data de nascimento estiver preenchida»).
            (_tag("dataNascimento", data_nasc) if data_nasc
             else _tag("dataNascimentoIgnorada", "true") if not idade else ""),
            (f"<documentos><dono>FILIACAO_NASCIMENTO</dono>"
             f"{_tag('numero', cpf)}<tipo>CPF</tipo></documentos>"
             if cpf else ""),
            _tag("cpfIgnorado", "false" if cpf else "true"),
            _tag("documentosIgnorado", "false" if cpf else "true"),
            ("" if data_nasc else _tag("idade", int(idade)) if idade
             else _tag("idadeIgnorada", "true")),
            campo("nacionalidade", _nacionalidade_sirc(
                pessoa.get("nacionalidade"))),
            # `nome`, `nomeIgnorado`, `nomeEspecial` — nesta ordem no
            # `xs:sequence` de `filiacaoNascimento` (no óbito e no casamento
            # o especial vem antes do ignorado).
            campo("nome", nome),
            _tag_nome_especial(nome),
            # **COM A NATURALIDADE BRASILEIRA VAI O PAÍS** — o validador
            # recusou (09/10/2026) a naturalidade sem ele: «se o país de
            # nascimento não é Brasil, o município de naturalidade não pode
            # ser preenchido». Município achado em `ib_municipios` é Brasil.
            (_tag("paisNascimento", NACIONALIDADE_BRASIL_SIRC)
             if nat_mun else ""),
            campo("sexo", SEXO.get(sexo_bruto, "")),
        ]
        partes.append("<filiacoesNascimento>" + "".join(blocos)
                      + "</filiacoesNascimento>")
    return "".join(partes)


def _endereco_da_filiacao(con,
                          assento_id: Any) -> dict:
    """O domicílio dos genitores — da MÃE, e do PAI quando ela não o tem.

    O XSD tem UM endereço de filiação por registro (`logradouroFiliacao`,
    `numeroLogradouroFiliacao`, `bairroFiliacao`, `codigoIBGEMunicipioFiliacao`
    e a UF), e não um por genitor. A mãe vem primeiro pela mesma razão da
    remessa do IBGE: é dela a residência que a estatística de natalidade usa."""
    if con is None or assento_id is None:
        return {}
    pessoas = {p["papel"]: dict(p) for p in
               RCA.pessoas_do_assento(con, assento_id, ("PAI", "MAE"))}
    for papel in ("MAE", "PAI"):
        p = pessoas.get(papel) or {}
        if _texto(p.get("endereco")) or _texto(p.get("cidade")):
            partes = _endereco_em_partes(p.get("endereco"))
            mun, uf = _municipio_sirc(con, p.get("cidade"), p.get("uf"))
            return {"logradouro": partes["logradouro"],
                    "numero": partes["numero"],
                    "bairro": _texto(p.get("bairro")) or partes["bairro"],
                    "municipio": mun, "uf": uf}
    return {}


_SEPARADOR_DA_DNV = re.compile(r"[\s./-]")


def _dnv_sirc(v: Any) -> str:
    """A DNV como o SIRC a recebe: sem os separadores. Só calcula.

    **O HÍFEN FAZIA A DNV «INEXISTENTE» — 30/11/2026.** A ficha grava
    «30-12345678-9» (13 caracteres), o limite é 11, e o arquivo declarava ao
    INSS que a declaração não existe. Tiram-se só espaço, ponto, barra e hífen:
    o texto que ainda tiver letra ou colchete (a anotação do livro) não vira
    número montado, e mais de 11 dígitos não se corta.
    """
    bruto = _texto(v)
    digitos = _SEPARADOR_DA_DNV.sub("", bruto)
    if digitos.isdigit():
        return digitos if len(digitos) <= 11 else ""
    return bruto if len(bruto) <= 11 else ""


def _registro(con, r: dict) -> str:
    """Um registro do movimento. Só monta o que `montar()` já filtrou como
    pronto — `o_que_falta` retém o que ainda não tem envelope próprio.

    NÃO INVENTA O QUE NÃO MEDIU. Os campos do XSD que dependem de tabela que não
    veio junto (ocupação CBO-CNIS, países SDC, município do IBGE dentro do
    registro) **não saem preenchidos por semelhança** — saem OMITIDOS, porque
    o manual não lhes dá marcador de ignorado (são `minOccurs="0"` puros).
    Escolher por semelhança seria assinar por quem preencheu.
    """
    assento_id = r.get("assento_id")
    reg = {}
    if con is not None and assento_id is not None:
        pessoas = RCA.pessoas_do_assento(con, assento_id, ("REGISTRADO",))
        if pessoas:
            reg = dict(pessoas[0])
    sexo_bruto = _texto(reg.get("sexo")).upper()
    cpf = _texto(reg.get("cpf")) or _texto(r.get("cpf_registrado"))
    # **O CPF COM NOTA SAI SÓ COM OS 11 DÍGITOS** (10/12/2026, PRJ-06 fase 7):
    # «123.456.789-09 (averbado)» ia inteiro para `<cpf>`; a v2 da carga
    # mandou só os dígitos. O incerto segue como estava na remessa do dia; na
    # carga do acervo (etapa 7A) ele sai «ignorado», salvo a exceção de
    # `cpf_da_averbacao_com_marca`.
    if r.get(CPF_INCERTO_NA_CARGA):
        cpf = cpf_da_carga(cpf)
    else:
        cpf = cpf_do_texto(cpf) or cpf
    # **`dnv` É `string11` NO XSD — 11 CARACTERES, NO MÁXIMO.** Achado
    # conferindo o primeiro lote real: o valor guardado vem com hífens
    # (`30-94275444-3`, 13 caracteres) e estourava o limite. É a mesma
    # regra que a CRC já aplica à DNV, só que lá ela exige exatamente 11
    # DÍGITOS; aqui o XSD só limita o TAMANHO do texto — não são a mesma
    # conta, e por isso não se reaproveita a função da CRC direto. Os hífens
    # saem antes de medir (`_dnv_sirc`).
    dnv = _dnv_sirc(r.get("dnv"))
    # **`horaNascimento` TEM PADRÃO PRÓPRIO NO XSD** —
    # `([0-1][0-9]|2[0-3]):[0-5][0-9]`, ou seja, só existem 00:00 a 23:59.
    # Achado na carga do acervo em 14/09/2026: o `hora_fato` digitado do
    # .docx traz **"24:00", "24:40", "19:68"** — hora e minuto que não
    # existem, provavelmente erro de digitação ou de leitura do papel
    # antigo. Mandar assim quebraria o arquivo inteiro contra o XSD; a
    # hora inválida sai como ignorada, e não se adivinha o valor certo.
    hora_bruta = _texto(r.get("hora_fato"))
    hora = hora_bruta if HORA_VALIDA.fullmatch(hora_bruta) else ""
    cod_local = _codigo_local_nascimento(con, r)
    p = RCM.partes(_texto(r.get("matricula")))
    # **O MUNICÍPIO DO NASCIMENTO É O DO PARTO** (manual, quadro 2: «Município
    # de Nascimento – Código IBGE»), e a naturalidade tem campo próprio —
    # desde a Lei 13.484/2017 ela pode ser a da residência da mãe, e nos
    # assentos de 06/10/2026 é: nascidos em Imperatriz, naturais de Montes
    # Altos. A cidade do parto vem no fim do endereço do local do fato
    # («Rua Coriolano Milhomem, Centro, Imperatriz/MA»); sem ela, a
    # naturalidade, que é o que a carga da CRC usa para o mesmo campo.
    lugar_do_fato = _endereco_em_partes(
        _coluna_do_assento(con, r, "local_fato_endereco"))
    nasc_mun, nasc_uf = _municipio_sirc(con, lugar_do_fato["cidade"],
                                        lugar_do_fato["uf"])
    if not nasc_mun:
        nasc_mun, nasc_uf = _municipio_sirc(
            con, reg.get("naturalidade_cidade"), reg.get("naturalidade_uf"))
    nat_mun, nat_uf = _municipio_sirc(con, reg.get("naturalidade_cidade"),
                                      reg.get("naturalidade_uf"))
    domicilio = _endereco_da_filiacao(con, assento_id)

    # **A ORDEM AQUI É A DO `xs:sequence` DO XSD, E NÃO A DE QUEM ESCREVE O
    # CÓDIGO — 13/09/2026.** `registroNascimentoAbstrato` estende
    # `registroCivil`; os campos da BASE vêm primeiro (na ordem em que o
    # XSD os declara), e só depois os da extensão. Uma primeira versão
    # deste módulo pôs `nome` logo no início e `observacoes` no fim — os
    # dois errados — e a Central recusaria por estrutura, não por
    # conteúdo: é a mesma lição que `crc_carga.registro_de_nascimento` já
    # tinha aprendido, só que na CRC o CPF é que saía fora de ordem.
    partes = [
        # --- base (`registroCivil`) ---
        _tag("acervo", int(p["acervo"])),
        _tag("anoRegistro", int(p["ano"])),
        _tag("codServentia", int(p["cns"])),
        _tag("dataRegistro", data_hora_sirc(r.get("data_ato"))),
        _tag("dvMatricula", p["dv"]),
        _tag("folha", int(p["folha"])),
        _tag("numeroLivro", int(p["livro"])),
        _tag("observacoes", ""),
        _tag("termo", int(p["termo"])),
        _tag("tipoLivro", int(p["livro_tipo"])),
        # `tipoServico` é o mesmo campo «serviço» da matrícula — sempre 55,
        # RCPN — e por isso não é uma segunda fonte: é a mesma.
        _tag("tipoServico", int(p["servico"])),
        # --- extensão (`registroNascimentoAbstrato`) ---
        (_tag("bairroFiliacao", domicilio["bairro"][:100])
         if domicilio.get("bairro") else ""),
        campo("codigoIBGEMunicipio", nasc_mun and int(nasc_mun)),
        campo("codigoIBGEMunicipioFiliacao",
              domicilio.get("municipio") and int(domicilio["municipio"])),
        campo("codigoIBGEUF", nasc_uf and int(nasc_uf)),
        campo("codigoIBGEUFFiliacao",
              domicilio.get("uf") and int(domicilio["uf"])),
        (_tag("codigoIBGEMunicipioNaturalidade", int(nat_mun))
         if nat_mun else ""),
        (_tag("codigoIBGEUFNaturalidade", int(nat_uf)) if nat_uf else ""),
        campo("cpf", cpf),
        campo("dataNascimento", data_do_sirc(r.get("data_fato"))),
        # **DNV: UM DOS DOIS É OBRIGATÓRIO, E NÃO HÁ TERCEIRA RESPOSTA** no
        # XSD (`dnv` ou `dnvInexistente`, nunca os dois). Este sistema não
        # distingue "não perguntei" de "perguntei e não existe" — a mesma
        # ambiguidade que as quatro marcas do óbito já documentam —, e
        # enquanto essa terceira resposta não existir aqui, ausência de
        # `dnv` sai como `dnvInexistente`.
        _tag("dnv", dnv) if dnv else _tag("dnvInexistente", "true"),
        _filiacoes_nascimento(con, assento_id),
        campo("horaNascimento", hora),
        # `local` vem depois de `horaNascimento`/`impressosSeguranca` no
        # `xs:sequence` — ver `LOCAL_NASCIMENTO_SIRC`.
        (_tag("local", LOCAL_NASCIMENTO_SIRC[cod_local])
         if cod_local in LOCAL_NASCIMENTO_SIRC else ""),
        campo("logradouroFiliacao", domicilio.get("logradouro", "")[:255]),
        campo("nome", r.get("nome")),
        # `nomeEspecial` do REGISTRADO, logo depois de `nome` no `xs:sequence`
        # de `registroNascimentoAbstrato` (T057, 12/2026) — a regra das
        # filiações (`_tag_nome_especial`), e não outra.
        _tag_nome_especial(r.get("nome")),
        campo("numeroLogradouroFiliacao", domicilio.get("numero", "")[:20]),
        campo("sexo", SEXO.get(sexo_bruto, "")),
        # **AVERBAÇÃO/ANOTAÇÃO/RETIFICAÇÃO, SE HOUVER** — ver
        # `pendentes_de_remessa`: um registro só carrega `atos` quando é
        # uma Alteração (o registro já existia e ganhou um ato novo).
        _bloco_dos_atos("NASCIMENTO", r.get("atos") or []),
        _tag("filiacaoNomesIguais", "false"),
    ]
    # **INCLUSÃO OU ALTERAÇÃO — A MESMA FUNÇÃO, TAG DIFERENTE.** O manual
    # (seção 6.1) manda reenviar TODOS os dados do registro numa Alteração;
    # como este módulo já monta o registro inteiro para a Inclusão, a
    # Alteração é a MESMA montagem, só com os blocos de ato embutidos e a
    # tag trocada — nunca uma segunda função que pudesse divergir da
    # primeira.
    raiz = ("registroNascimentoAlteracao" if r.get("atos")
           else "registroNascimentoInclusao")
    return f"<{raiz}>" + "".join(partes) + f"</{raiz}>"


# ---------------------------------------------------------------- o CASAMENTO
#
# MEDIDO CONTRA O XSD EXTRAÍDO DO MANUAL (`registroCasamento`, seção 8.3), com
# a mesma disciplina do nascimento — e não por semelhança:
#
#   `registroCasamentoAbstrato` ESTENDE `registroCivil` — a MESMA base do
#   nascimento (acervo, anoRegistro, codServentia, dataRegistro, dvMatricula,
#   folha, numeroLivro, termo, tipoLivro, tipoServico), na MESMA ordem. Só
#   depois vêm os campos próprios do casamento, e só depois os dois cônjuges.
#
#   `filiacoesConjuge` TEM `minOccurs="2"`, como `filiacoesNascimento` — duas
#   ocorrências sempre, mesmo quando um genitor é desconhecido.
#
#   `sexoConjuge` é o MESMO enum que `SEXO` já mede para o nascimento
#   (MASCULINO, FEMININO, NAO_BINARIO, OUTROS, NAO_DECLARADO, IGNORADO) —
#   reaproveitado, e não copiado.
#
#   **O NOME DO CÔNJUGE NÃO TEM MARCADOR DE IGNORADO** — `conjugeAbstrato`
#   declara `nomeEspecial`, mas nenhum `nomeIgnorado`. Por isso ele sai com
#   `_tag()` direto, e não com `campo()`: `o_que_falta` já recusa o registro
#   antes de chegar aqui se um dos nomes faltar, e usar `campo()` inventaria
#   uma tag (`nomeIgnorado`) que o XSD deste tipo não tem.


def _filiacoes_casamento(con, assento_id: Any,
                         indice: int) -> str:
    """As duas `filiacoesConjuge` do cônjuge `indice` (1 ou 2).

    Papéis medidos em `rc_assento.PAPEIS_DA_ESPECIE["CASAMENTO"]`:
    `MAE_NUBENTE{indice}` e `PAI_NUBENTE{indice}` — a mesma forma de
    `_filiacoes_nascimento`, só que amarrada ao cônjuge certo.
    """
    if con is None or assento_id is None:
        pessoas = {}
    else:
        papeis = (f"MAE_NUBENTE{indice}", f"PAI_NUBENTE{indice}")
        pessoas = {p["papel"]: p for p in
                   RCA.pessoas_do_assento(con, assento_id, papeis)}
    partes = []
    for papel in (f"MAE_NUBENTE{indice}", f"PAI_NUBENTE{indice}"):
        pessoa = pessoas.get(papel, {})
        # A mesma régua do nascimento e do óbito (`nome_ausente`).
        if pessoa and nome_ausente(pessoa["nome"]):
            pessoa = {}
        nome = pessoa["nome"] if pessoa else ""
        sexo_bruto = _texto(pessoa["sexo"]).upper() if pessoa else ""
        partes.append(
            "<filiacoesConjuge>"
            f"{campo('nome', nome)}"
            f"{_tag_nome_especial(nome)}"
            f"{campo('sexo', SEXO.get(sexo_bruto, ''))}"
            "</filiacoesConjuge>")
    return "".join(partes)


def _conjuge(con, assento_id: Any,
            indice: int, cpf: str | None = None) -> str:
    """Um `<conjuge1>` ou `<conjuge2>` inteiro — nome, nome depois do
    casamento (`nome_pos_do_sirc`), sexo, CPF, data de
    nascimento, ocupação, endereço e as duas filiações.

    **O QUE A FICHA NÃO TEM VAI «IGNORADO» (T063-C, decisão do titular de
    11/12/2026).** O SIRC-Web recusou seis casamentos de 2016 a 2022 da carga
    por falta, nos dois cônjuges, de: data de nascimento, ocupação, nome depois
    do casamento, documentos (sem CPF), logradouro, número, município e UF — e
    a mensagem é «informado ou ignorado». Os 151 mais antigos, no mesmo
    formato, entraram: o SIRC cobra mais dos recentes, e a data de corte não se
    sabe. Por isso não há corte por data aqui: «ignorado» quer dizer «sem o
    dado», em todo casamento (carga, remessa do dia e alteração do acervo).
    Com o dado, sai o dado e nenhum marcador dele.

    **O CPF VAI DENTRO DE `documentosConjuge`, e não como campo direto** —
    medido no XSD: `conjugeAbstrato` só tem `cpfConjugeIgnorado` (booleano);
    o número mora em `documentosConjuge` com `tipo=CPF` e `dono=CONJUGEn`,
    que é a MESMA forma do documento do falecido/do registrado — ao
    contrário da CRC, cujo `TIPO_DOC` não enumera CPF (`crc_carga.py`, "o
    CPF vai cru no e-Proclamas e com máscara na Certidão" — outra família de
    diferenças entre Centrais). Sem CPF, sai só o marcador.
    """
    if con is None or assento_id is None:
        pessoa = {}
    else:
        achados = RCA.pessoas_do_assento(con, assento_id,
                                         (f"NUBENTE{indice}",))
        pessoa = dict(achados[0]) if achados else {}
    nome = pessoa.get("nome", "")
    nome_pos = nome_pos_do_sirc(pessoa)
    sexo_bruto = _texto(pessoa.get("sexo")).upper()
    # O CPF vem de `_registro_casamento`, que olha também a habilitação; a
    # chamada solta fica com o da ficha.
    if cpf is None:
        cpf = _cpf_declarado(pessoa)
    documento = (
        f"<documentosConjuge><dono>CONJUGE{indice}</dono>"
        f"{_tag('numero', cpf)}<tipo>CPF</tipo></documentosConjuge>"
        if cpf else "")
    # O ENDEREÇO DO CÔNJUGE (T063-C) — a mesma leitura do endereço do falecido
    # no óbito: logradouro e número partidos da linha da ficha
    # (`_endereco_em_partes`), município e UF pela tabela do IBGE
    # (`_municipio_sirc`), com a cidade e a UF da ficha, ou as do fim da linha
    # («Cidade/UF»). O que não se acha vai ignorado; não se adivinha.
    endereco = _endereco_em_partes(pessoa.get("endereco"))
    mun, uf = _municipio_sirc(con, _texto(pessoa.get("cidade"))
                              or endereco["cidade"],
                              _texto(pessoa.get("uf")) or endereco["uf"])
    data_nasc = (data_hora_sirc(pessoa.get("data_nascimento"))
                 if _texto(pessoa.get("data_nascimento")) else "")
    # **A ORDEM É A DO `xs:sequence` DE `conjugeAbstrato`, e não a ordem
    # "natural" de escrever (nome, sexo, documento)** — achado só ao validar
    # contra o XSD de verdade: `documentosConjuge`/`cpfConjugeIgnorado` e
    # `filiacoesConjuge` vêm ANTES de `nome`, que vem antes de `sexo`. A
    # primeira versão pôs nome e sexo primeiro — bem formado, e a Central
    # recusaria por estrutura, não por conteúdo. É a mesma lição que
    # `_registro()` (nascimento) já tinha aprendido, agora num nível mais
    # fundo.
    partes = [
        # T063-C: o município e a UF do endereço — `textoLivreMunicipio-
        # Logradouro`, entre o código e o marcador no XSD, não sai.
        campo("codigoIBGEMunicipioLogradouroConjuge", mun and int(mun)),
        campo("codigoIBGEUFLogradouroConjuge", uf and int(uf)),
        # A ocupação é CÓDIGO da CBO-CNIS, e essa tabela não veio para esta
        # casa — a profissão está na ficha em texto, o código não. Ignorada é
        # a verdade (a mesma régua da filiação do nascimento).
        campo("codigoOcupacaoSDC", ""),
        campo("dataNascimento", data_nasc),
        documento,
        _tag("cpfConjugeIgnorado", "false" if documento else "true"),
        # Sem CPF, os outros documentos vão ignorados (T063-C): esta casa só
        # manda o CPF (ver `_documento_obito`). Com CPF, nenhum marcador.
        "" if documento else _tag("documentosConjugeIgnorado", "true"),
        _filiacoes_casamento(con, assento_id, indice),
        campo("logradouroConjuge", endereco["logradouro"][:100]),
        _tag("nome", nome),
        # `nomeEspecial` do CÔNJUGE, logo depois de `nome` em `conjugeAbstrato`
        # (T057, 12/2026) — a mesma régua das filiações.
        _tag_nome_especial(nome),
        # T062: o nome depois do casamento e a marca dele, logo depois de
        # `nomeEspecial` em `conjugeAbstrato`.
        _tag("nomeConjugePosCasamento", nome_pos) if nome_pos else "",
        _tag_nome_especial(nome_pos, "nomeConjugePosCasamentoEspecial"),
        # T063-C: sem o dado na ficha, o marcador (ver `nome_pos_do_sirc`).
        "" if nome_pos else _tag("nomeConjugePosCasamentoIgnorado", "true"),
        campo("numeroLogradouroConjuge", endereco["numero"][:20]),
        campo("sexo", SEXO.get(sexo_bruto, "")),
    ]
    return f"<conjuge{indice}>" + "".join(partes) + f"</conjuge{indice}>"


def _registro_casamento(con, r: dict) -> str:
    """Um `registroCasamentoInclusao`. Só monta o que `montar()` já filtrou
    como pronto — `o_que_falta` retém quem não tem os dois nomes.

    NÃO INVENTA O QUE NÃO MEDIU: campos do XSD que dependem de dado que este
    sistema ainda não guarda por casamento (celebrante religioso, escritura
    antenupcial, proclamas) saem OMITIDOS — são todos `minOccurs="0"` sem
    marcador de ignorado, e escolher por semelhança seria assinar por quem
    preencheu. O endereço, a data de nascimento e a ocupação dos cônjuges
    saem desde a T063-C, ou o marcador deles (ver `_conjuge`).
    """
    assento_id = r.get("assento_id")
    p = RCM.partes(_texto(r.get("matricula")))
    regime = regime_casamento_sirc(r.get("regime_bens"), r.get("data_fato"))

    partes = [
        # --- base (`registroCivil`) — MESMA ORDEM do nascimento ---
        _tag("acervo", int(p["acervo"])),
        _tag("anoRegistro", int(p["ano"])),
        _tag("codServentia", int(p["cns"])),
        _tag("dataRegistro", data_hora_sirc(r.get("data_ato"))),
        _tag("dvMatricula", p["dv"]),
        _tag("folha", int(p["folha"])),
        _tag("numeroLivro", int(p["livro"])),
        _tag("observacoes", ""),
        _tag("termo", int(p["termo"])),
        _tag("tipoLivro", int(p["livro_tipo"])),
        _tag("tipoServico", int(p["servico"])),
        # --- extensão (`registroCasamentoAbstrato`) ---
        campo("dataCelebracaoCasamento", data_hora_sirc(r.get("data_fato"))),
    ]
    # `regimeCasamento` NÃO TEM MARCADOR DE IGNORADO no XSD — sai só quando
    # resolvido, e omitido quando não (nunca uma tag vazia: ver o cabeçalho
    # de `REGIME_CASAMENTO_SIRC`).
    if regime:
        partes.append(_tag("regimeCasamento", regime))
    # **AVERBAÇÃO/ANOTAÇÃO/RETIFICAÇÃO VÊM AQUI** — depois de
    # `regimeCasamento` e antes dos cônjuges, na ordem do
    # `registroCasamentoAbstrato`; `conjuge1`/`conjuge2` só entram na
    # extensão de fora (`registroCasamento`), por isso ficam por último.
    partes.append(_bloco_dos_atos("CASAMENTO", r.get("atos") or []))
    cpfs = _cpfs(con, {**r, "tipo": _texto(r.get("tipo")) or "CASAMENTO"})
    for n in (1, 2):
        partes.append(_conjuge(
            con, assento_id, n,
            cpfs.get(f"NUBENTE{n}", {}).get("cpf", "") if cpfs else None))
    raiz = ("registroCasamentoAlteracao" if r.get("atos")
           else "registroCasamentoInclusao")
    return f"<{raiz}>" + "".join(partes) + f"</{raiz}>"


# ------------------------------------------------------------------ o ÓBITO
#
# MEDIDO CONTRA O XSD EXTRAÍDO DO MANUAL (`registroObitoAbstrato`) e contra o
# exemplo real da seção 7.2, com a mesma disciplina do casamento:
#
#   `registroObitoAbstrato` ESTENDE `registroCivil` — a MESMA base do
#   nascimento e do casamento, na MESMA ordem.
#
#   `filiacoesObito` TEM `minOccurs="2"`, como `filiacoesNascimento` — duas
#   ocorrências sempre, mesmo quando um genitor é desconhecido.
#
#   **O NOME DO FALECIDO TEM MARCADOR, MAS NÃO ADJACENTE** — achado só ao ler
#   o exemplo real: `nome`/`nomeEspecial` do falecido aparecem logo depois de
#   `nacionalidadeIgnorada`, e `nomeIgnorado` só aparece bem mais adiante na
#   sequência, perto de `nomeLocalObito`. É a mesma família do defeito de
#   ordem do `_conjuge()` — a diferença é que aqui o par nome/marcador não
#   fica junto nem quando os dois existem: são dois pontos fixos e distantes
#   do `xs:sequence`, e por isso este módulo não usa `campo()` para o nome do
#   falecido (que assumiria os dois adjacentes) — usa `_tag()` no lugar do
#   nome e, no lugar do marcador, só emite `nomeIgnorado` se o nome faltar
#   (caso que `o_que_falta` já recusa antes de chegar aqui).
#
#   **`corPele` E `estadoCivil` TÊM VOCABULÁRIO PRÓPRIO DO SIRC** — sem
#   «IGNORADA»/«OUTROS», ao contrário dos da CRC. Ver `COR_PELE_SIRC` e
#   `_estado_civil_sirc()`.
#
#   **`documentosDeclarante`/`documentosFalecido` SÃO O MESMO `documento` do
#   casamento** (`tipo=CPF`, `dono=DECLARANTE`/`FALECIDO`) — reaproveitado,
#   e não copiado.
#
#   NÃO INVENTA O QUE NÃO MEDIU: os campos de endereço do falecido e do local
#   do óbito (logradouro, número, complemento, bairro, município/UF em
#   código IBGE), a ocupação (CBO-CNIS), o país estrangeiro e os benefícios
#   previdenciários não têm coluna nesta casa — saem OMITIDOS, e não
#   preenchidos por semelhança.


def _filiacoes_obito(con, assento_id: Any) -> str:
    """As `filiacoesObito` (PAI e MAE do falecido), `minOccurs="2"` no XSD —
    a mesma forma de `_filiacoes_nascimento`, com o mesmo papel PAI/MAE
    (`rc_assento.PAPEIS_DA_ESPECIE["OBITO"]`)."""
    if con is None or assento_id is None:
        pessoas = {}
    else:
        pessoas = {p["papel"]: p for p in
                   RCA.pessoas_do_assento(con, assento_id, ("PAI", "MAE"))}
    partes = []
    for papel in ("PAI", "MAE"):
        pessoa = pessoas.get(papel, {})
        # **«IGNORADO» NÃO É NOME — 30/11/2026.** A ausência declarada saía
        # `<nome>IGNORADO</nome>`; a CRC já não a manda (RC006). Sem o nome
        # não vai o sexo: filiação só com sexo é incoerente (manual, 5.1).
        # Desde 12/2026 a régua é `nome_ausente`, que contém esta e pega
        # também «DESCONHECIDO», «NÃO CONSTA», «PAI DESCONHECIDO»...
        if pessoa and nome_ausente(pessoa["nome"]):
            pessoa = {}
        pessoa = dict(pessoa)
        nome = pessoa.get("nome") or ""
        sexo_bruto = _texto(pessoa.get("sexo")).upper()
        # **A NATURALIDADE DE CADA GENITOR — 10/12/2026 (T060)**, a mesma
        # forma de `_filiacoes_nascimento`: o município e a UF quando a
        # tabela do IBGE os acha, e com eles o país (76); sem eles, nada —
        # nem marcador, como no nascimento. Não se cobra (ver
        # `faltas_so_da_remessa`). Na ordem do `xs:sequence` de
        # `filiacaoObito`: município, UF, ..., nome, ..., país, sexo.
        nat_mun, nat_uf = _municipio_sirc(con, pessoa.get("naturalidade_cidade"),
                                          pessoa.get("naturalidade_uf"))
        partes.append(
            "<filiacoesObito>"
            + (_tag("codigoIBGEMunicipioNaturalidade", int(nat_mun))
               if nat_mun else "")
            + (_tag("codigoIBGEUFNaturalidade", int(nat_uf)) if nat_uf else "")
            + campo("nome", nome)
            + _tag_nome_especial(nome)
            + (_tag("paisNascimento", NACIONALIDADE_BRASIL_SIRC)
               if nat_mun else "")
            + campo("sexo", SEXO.get(sexo_bruto, ""))
            + "</filiacoesObito>")
    return "".join(partes)


def _documento_obito(dono: str, pessoa: dict, tag: str,
                     cpf: str | None = None) -> str:
    """Um `<documentosDeclarante>`/`<documentosFalecido>` com CPF, ou nada —
    a mesma forma de `documento` já usada em `_conjuge` (casamento): só sai
    o CPF declarado e válido (`_cpf_declarado`), porque outro número
    afirmaria um CPF que ninguém conferiu."""
    numero = _cpf_declarado(pessoa) if cpf is None else cpf
    if not numero:
        return ""
    return (f"<{tag}><dono>{dono}</dono>"
            f"{_tag('numero', numero)}<tipo>CPF</tipo></{tag}>")


def _registro_obito(con, r: dict) -> str:
    """Um `registroObitoInclusao`. Só monta o que `montar()` já filtrou como
    pronto — `o_que_falta` retém quem não tem o nome do falecido.

    **SERVE TAMBÉM AO NATIMORTO** — o manual diz, com todas as letras
    («5.4», medido em 14/09/2026): «para os casos em que o falecido seja um
    natimorto, o tipo do livro (…) deve possuir o valor "5"». Não há
    `registroNatimorto` no XSD: é o MESMO `registroObitoAbstrato`, e o que
    muda é só o `tipoLivro` — que já vem pronto da matrícula
    (`rc_matricula.LIVRO_DA_ESPECIE["NATIMORTO"] == "5"`). **O que muda
    aqui dentro** é o papel da casa: `rc_assento.PAPEIS_DA_ESPECIE`
    chama o principal de `FALECIDO` no óbito e de `REGISTRADO` no
    natimorto — a mesma pessoa, dois nomes de papel — mas o `dono` que vai
    no XML continua sendo `FALECIDO`, porque é o único valor que o enum
    `donoDocumento` conhece para essa posição."""
    assento_id = r.get("assento_id")
    papel_do_principal = PAPEL_PRINCIPAL_DO_OBITO.get(
        _texto(r.get("tipo")).upper(), "FALECIDO")
    falecido, declarante = {}, {}
    if con is not None and assento_id is not None:
        achados_f = RCA.pessoas_do_assento(con, assento_id,
                                           (papel_do_principal,))
        if achados_f:
            falecido = dict(achados_f[0])
        achados_d = RCA.pessoas_do_assento(con, assento_id, ("DECLARANTE",))
        if achados_d:
            declarante = dict(achados_d[0])

    p = RCM.partes(_texto(r.get("matricula")))
    # «DESCONHECIDO» não é o nome do falecido: vai `nomeIgnorado` — é o
    # exemplo do próprio manual (10.4). Ver `nome_ausente`.
    nome_falecido = ("" if nome_ausente(falecido.get("nome"))
                     else _texto(falecido.get("nome")))
    nome_declarante = ("" if nome_ausente(declarante.get("nome"))
                       else _texto(declarante.get("nome")))
    sexo_bruto = _texto(falecido.get("sexo")).upper()
    estado_civil = _estado_civil_sirc(falecido.get("estado_civil"))
    idade = falecido.get("idade_no_fato")
    # **AS COLUNAS DO ASSENTO VÊM DO ASSENTO** (ver `_coluna_do_assento`): até
    # 09/10/2026 estas cinco saíam «ignoradas» no óbito 1984 com o assento
    # preenchido — a consulta dos pendentes não as trazia.
    def _int_ou_nada(v: Any) -> int | None:
        try:
            return int(v)
        except (TypeError, ValueError):
            return None
    cor_bruta = _texto(_coluna_do_assento(con, r, "cor_raca")).upper()
    tipo_local = TIPO_LOCAL_OBITO_SIRC.get(
        _int_ou_nada(_coluna_do_assento(con, r, "ibge_local_obito")), "")
    tipo_morte = TIPO_MORTE_SIRC.get(
        _int_ou_nada(_coluna_do_assento(con, r, "ibge_natureza_obito")), "")
    causa_morte = _texto(_coluna_do_assento(con, r, "causa_morte"))[:1024]
    sepultamento = _texto(_coluna_do_assento(con, r, "local_sepultamento"))
    nome_local = _texto(_coluna_do_assento(con, r, "local_fato_nome"))
    # A DO é `string9` no XSD — os nove dígitos (oito e o verificador); o
    # banco a guarda com hífen («12345678-9»). Outra forma sai ignorada.
    numero_do = "".join(c for c in _texto(
        _coluna_do_assento(con, r, "numero_do")) if c.isdigit())
    numero_do = numero_do if len(numero_do) == 9 else ""
    # O ENDEREÇO DO FALECIDO E O DO LUGAR DO ÓBITO — cobrados pelo SIRC-Web
    # de produção em 09/10/2026 («informado ou ignorado», os dois).
    end_falecido = _endereco_em_partes(falecido.get("endereco"))
    fal_mun, fal_uf = _municipio_sirc(con, falecido.get("cidade"),
                                      falecido.get("uf"))
    end_obito = _endereco_em_partes(
        _coluna_do_assento(con, r, "local_fato_endereco"))
    ob_mun, ob_uf = _municipio_sirc(con, end_obito["cidade"], end_obito["uf"])
    # **A NATURALIDADE DO FALECIDO NÃO SAÍA — 10/12/2026 (T060).** O SIRC
    # aceitou o óbito 23832 e o pôs na pendência «Naturalidade», com a ficha
    # preenchida. A forma é a do nascimento: município e UF quando a tabela do
    # IBGE os acha, e com o município o país (76); sem eles, nada sai — nem
    # marcador: o manual (10.1) diz que fora do Brasil a naturalidade não é
    # «nem informada nem ignorada». O papel novo sem ela já ficou retido em
    # `faltas_so_da_remessa`. Serve também ao natimorto (`REGISTRADO`).
    nat_mun, nat_uf = _municipio_sirc(con, falecido.get("naturalidade_cidade"),
                                      falecido.get("naturalidade_uf"))
    data_nasc_falecido = data_hora_sirc(falecido.get("data_nascimento")) \
        if _texto(falecido.get("data_nascimento")) else ""
    hora_bruta = _texto(r.get("hora_fato"))
    hora = hora_bruta if HORA_VALIDA.fullmatch(hora_bruta) else ""

    doc_declarante = _documento_obito(
        "DECLARANTE", declarante, "documentosDeclarante")
    # O natimorto não passa por aqui: `_cpfs` volta vazio, e fica a ficha.
    cpfs = _cpfs(con, r)
    doc_falecido = _documento_obito(
        "FALECIDO", falecido, "documentosFalecido",
        cpfs["FALECIDO"]["cpf"] if cpfs else None)

    partes = [
        # --- base (`registroCivil`) — MESMA ORDEM do nascimento/casamento ---
        _tag("acervo", int(p["acervo"])),
        _tag("anoRegistro", int(p["ano"])),
        _tag("codServentia", int(p["cns"])),
        _tag("dataRegistro", data_hora_sirc(r.get("data_ato"))),
        _tag("dvMatricula", p["dv"]),
        _tag("folha", int(p["folha"])),
        _tag("numeroLivro", int(p["livro"])),
        _tag("observacoes", ""),
        _tag("termo", int(p["termo"])),
        _tag("tipoLivro", int(p["livro_tipo"])),
        _tag("tipoServico", int(p["servico"])),
        # --- extensão (`registroObitoAbstrato`), na ordem do `xs:sequence` ---
        # O endereço do falecido e o do lugar do óbito, os benefícios e a
        # nacionalidade entraram em 09/10/2026: o SIRC-Web de produção recusou
        # o óbito 1984 por eles (ver `_endereco_em_partes`).
        (_tag("bairro", (_texto(falecido.get("bairro"))
                         or end_falecido["bairro"])[:100])
         if (_texto(falecido.get("bairro")) or end_falecido["bairro"]) else ""),
        (_tag("bairroObito", end_obito["bairro"][:100])
         if end_obito["bairro"] else ""),
        # Benefício PREVIDENCIÁRIO é o número do INSS (NB), e esta casa não o
        # guarda — `beneficio_social` é outra coisa. Ignorado é a verdade.
        _tag("beneficiosPrevidenciariosIgnorado", "true"),
        campo("causaMorteConhecida", causa_morte),
        # A causa preenchida vai COM o marcador em `false` — é a forma do
        # exemplo do manual, e o validador recusou a causa sozinha em
        # 09/10/2026 («ignorado preenchido ou não ignorado vazio»).
        (_tag("causaMorteConhecidaIgnorada", "false") if causa_morte else ""),
        campo("codigoIBGEMunicipioLogradouro", fal_mun and int(fal_mun)),
        campo("codigoIBGEMunicipioLogradouroObito", ob_mun and int(ob_mun)),
        (_tag("codigoIBGEMunicipioNaturalidade", int(nat_mun))
         if nat_mun else ""),
        campo("codigoIBGEUFLogradouro", fal_uf and int(fal_uf)),
        campo("codigoIBGEUFLogradouroObito", ob_uf and int(ob_uf)),
        (_tag("codigoIBGEUFNaturalidade", int(nat_uf)) if nat_uf else ""),
        campo("corPele", COR_PELE_SIRC.get(cor_bruta, "")),
        campo("dataNascimentoFalecido", data_nasc_falecido),
        campo("dataObito", data_do_sirc(r.get("data_fato"))),
        # O número da DO mora em `rc_assentos.numero_do` (este comentário
        # dizia, até 09/10/2026, que «não há coluna» — havia, e o óbito saía
        # com a DO ignorada).
        campo("declaracaoObito", numero_do),
        doc_declarante,
        doc_falecido,
        _tag("cpfFalecidoIgnorado", "false" if doc_falecido else "true"),
        _tag("documentosFalecidoIgnorado", "false" if doc_falecido else "true"),
        campo("estadoCivil", estado_civil),
        _filiacoes_obito(con, assento_id),
        campo("horaObito", hora),
        # `idade` NÃO TEM MARCADOR DE IGNORADO NO XSD — `campo()` inventaria
        # `idadeIgnorada`, que a Central recusa (medido: 50 de 398 óbitos
        # reais falhavam por isso antes deste ajuste). Omitida quando não há
        # valor, como `eleitor` — **e omitida também quando há a data de
        # nascimento**: «a idade do falecido não deve ser informada quando a
        # data de nascimento estiver preenchida» (SIRC-Web, 09/10/2026).
        (_tag("idade", int(idade))
         if idade not in (None, "") and not data_nasc_falecido else ""),
        campo("logradouro", end_falecido["logradouro"][:255]),
        campo("logradouroObito", end_obito["logradouro"][:100]),
        campo("lugarSepultamentoCemiterio", sepultamento[:255]),
        campo("nacionalidade",
              _nacionalidade_sirc(falecido.get("nacionalidade"))),
        # `nome`/`nomeEspecial` do FALECIDO — ver a nota acima sobre a
        # posição não adjacente de `nomeIgnorado` no XSD. `o_que_falta` já
        # recusa o registro antes de chegar aqui se o nome faltar; o `if`
        # continua aqui porque esta função também é chamada direto em teste.
        (_tag("nome", nome_falecido) if nome_falecido else ""),
        _tag_nome_especial(nome_falecido),
        # O DECLARANTE: `nomeDeclarante`, `nomeDeclaranteEspecial` e
        # `nomeDeclaranteIgnorado`, nessa ordem no `registroObitoAbstrato`
        # (T057, 12/2026). A ausência declarada vai ignorada, e o nome leva a
        # mesma régua de «especial» das filiações e do falecido.
        campo("nomeDeclarante", nome_declarante),
        _tag_nome_especial(nome_declarante, "nomeDeclaranteEspecial"),
        ("" if nome_falecido else _tag("nomeIgnorado", "true")),
        campo("nomeLocalObito", nome_local[:255]),
        campo("numeroLogradouro", end_falecido["numero"][:20]),
        campo("numeroLogradouroObito", end_obito["numero"][:20]),
        # `paisNascimento` vem depois de `numeroLogradouroObito` (e de
        # `paisFalecimento`, que não sai) e antes de `sexo` no `xs:sequence`.
        # **COM A NATURALIDADE BRASILEIRA VAI O PAÍS** — a regra do validador
        # medida no nascimento (09/10/2026). A nacionalidade NÃO se deduz dele.
        (_tag("paisNascimento", NACIONALIDADE_BRASIL_SIRC) if nat_mun else ""),
        campo("sexo", SEXO.get(sexo_bruto, "")),
        campo("tipoLocalObito", tipo_local),
        campo("tipoMorte", tipo_morte),
        # **AVERBAÇÃO/ANOTAÇÃO/RETIFICAÇÃO ENTRAM AQUI**, entre `tipoMorte`
        # e `filiacaoNomesIguais` — a mesma posição para NATIMORTO, que
        # reusa este envelope inteiro (ver `_TAG_DOS_ATOS`).
        _bloco_dos_atos(_texto(r.get("tipo")).upper(), r.get("atos") or []),
        _tag("filiacaoNomesIguais", "false"),
    ]
    raiz_base = "registroObitoAlteracao" if r.get("atos") else "registroObitoInclusao"
    return f"<{raiz_base}>" + "".join(partes) + f"</{raiz_base}>"


# **AS QUATRO ESPÉCIES QUE O § 3º CITA**, na ordem em que o XSD as declara —
# e é a ordem que decide o nome da tag: o manual escreve «nascimento,
# natimorto, casamento ou óbito» na letra da lei, mas o XSD (seção 11, elemento
# `declaracaoInexistenciaMovimentoTO`) declara os quatro booleanos na ordem
# Casamento → Nascimento → Óbito → ObitoNatimorto — copiar a ordem da lei
# produziria um XML com a sequência errada.
ESPECIES_DA_DECLARACAO: tuple[str, ...] = (
    "Casamento", "Nascimento", "Obito", "ObitoNatimorto")


def declaracao_de_inexistencia(*, competencia: str,
                               especies: tuple[str, ...] = ESPECIES_DA_DECLARACAO
                               ) -> str:
    """O mês sem movimento — art. 225, § 3º, até o 5º dia útil do mês seguinte.

    **MÊS VAZIO TAMBÉM SE COMUNICA**, e esta é a obrigação que mais se esquece,
    justamente porque não há trabalho que a lembre: não houve registro, não houve
    remessa, e ninguém repara na falta. O § 4º não distingue — a sanção alcança o
    descumprimento, e não haver o que mandar não é descumprir só se a declaração
    for feita.

    **O ENVELOPE NÃO ERA `<movimento><cns>...<quantidade>`, e essa forma nunca
    existiu no manual — achado em 14/09/2026, ao ler o XSD de verdade
    (`declaracaoInexistenciaMovimentoServicoTO`, seção 11).** Ele é
    `{competencia, declaracaoInexistenciaMovimentoCasamento,
    ...Nascimento, ...Obito, ...ObitoNatimorto}` — quatro booleanos
    independentes, um por espécie, e não uma única marca genérica. E a
    `competencia` é `MM/AAAA` (o XSD tem o padrão: `([0]?[1-9]|10|11|12)/
    [0-9]{4}`) — não `AAAA-MM`, que é a forma que a tela já usa por dentro.

    **`especies` deixa declarar só o que faltou**, para o dia em que um mês
    tiver nascimento mas não tiver casamento — hoje a tela só oferece «não
    houve nada», que é o caso do § 3º na letra («nenhum... nascimento,
    natimorto, casamento OU óbito»), e por isso o padrão é as quatro.
    """
    ano, mes = _ano_mes_da_declaracao(competencia)
    competencia_sirc = f"{mes}/{ano:04d}"

    marcados = set(especies)
    booleanos = "".join(
        _tag(f"declaracaoInexistenciaMovimento{sufixo}", "true")
        for sufixo in ESPECIES_DA_DECLARACAO if sufixo in marcados)
    return ('<?xml version="1.0" encoding="utf-8"?>'
            "<declaracaoInexistenciaMovimentoServicoTO>"
            f"{_tag('competencia', competencia_sirc)}"
            f"{booleanos}"
            "</declaracaoInexistenciaMovimentoServicoTO>")


def _ano_mes_da_declaracao(competencia: Any) -> tuple[int, int]:
    """(ano, mês) de uma competência `AAAA-MM`, ou a frase do balcão. Só lê."""
    bruto = _texto(competencia)
    if len(bruto) != 7 or bruto[4] != "-":
        raise SircError("Diga de qual mês é a declaração, no formato AAAA-MM.")
    ano, mes = bruto[:4], bruto[5:7]
    if not (ano.isdigit() and mes.isdigit() and 1 <= int(mes) <= 12):
        raise SircError("Diga de qual mês é a declaração, no formato AAAA-MM.")
    return int(ano), int(mes)


# ------------------------------------------- o mês sem movimento, medido
#
# **T069 (PRJ-06 fase 5), 11/12/2026.** A declaração existia — o XML, o botão
# de baixar, o envio pela API —, mas nada dizia QUAL mês a devia, nem se ela
# tinha ido: a obrigação que mais se esquece continuava sem quem a lembrasse.
# Agora a conferência a cobra (`gestor_conferencia.
# regra_sirc_mes_sem_movimento`, que aparece também no painel das comunicações
# do Registro Civil) e a declaração fica registrada em Envios às Centrais
# (`ge_envios`, central `SIRC_SEM_MOVIMENTO`, pela competência), tanto a mandada
# pela API quanto a subida à mão no SIRC-Web.
#
# **SÓ O MÊS INTEIRO** — decisão do titular em 11/12/2026: cobra-se e
# registra-se só a declaração do mês sem NENHUM registro das espécies do § 3º.
# A declaração parcial por espécie (`especies=` acima) não se oferece; mês com
# registro não deve declaração nenhuma, e declarar vazio um mês que teve
# registro seria informação inexata (§ 4º).

#: A central em que a declaração se registra (`gestor_envios.CENTRAIS`).
CENTRAL_DO_MES_SEM_MOVIMENTO = "SIRC_SEM_MOVIMENTO"

#: As espécies que dão movimento ao mês: as quatro do § 3º (nascimento,
#: natimorto, casamento e óbito), com o casamento religioso, que vai ao SIRC no
#: mesmo envelope do civil (`ENVELOPE_DA_ESPECIE`, em `montar`).
ESPECIES_DO_MOVIMENTO: tuple[str, ...] = (
    "NASCIMENTO", "NATIMORTO", "CASAMENTO", "CASAMENTO_RELIGIOSO", "OBITO")

#: A única origem cuja data NÃO é a da lavratura: o lançamento direto do livro
#: de papel grava em `data_ato` o dia da DIGITAÇÃO (ver
#: `gestor_conferencia.ORIGENS_DO_ACERVO`, RC006). As outras origens do acervo
#: (E-Ofício, arquivo, importação) trazem a data do ato, e um registro lavrado
#: no mês, por qualquer sistema, é movimento do mês.
ORIGEM_COM_A_DATA_DA_DIGITACAO = "ACERVO"


def registros_do_mes(con: sqlite3.Connection, competencia: str) -> int:
    """Quantos registros do § 3º foram lavrados no mês `AAAA-MM`. Só lê.

    **NA DÚVIDA, O MÊS TEM MOVIMENTO**, porque o erro caro é declarar vazio o
    mês que não foi (informação inexata, § 4º); o contrário só atrasa uma
    cobrança, e a decisão sobre o assento duvidoso tem cobrança própria:

    - o assento ativo, mesmo sem número de termo, conta (quem cobra a decisão
      sobre ele é o `RCPN_INACABADO` do agente do RCPN);
    - o cancelado COM número conta: o termo chegou a ser usado no livro;
    - o cancelado SEM número não conta: não chegou a ser lavrado (as cópias
      refeitas no balcão, medidas em 06/10/2026);
    - o lançado do livro de papel (`ORIGEM_COM_A_DATA_DA_DIGITACAO`) não conta,
      porque a data dele é a da digitação, e não a do registro.
    """
    ano, mes = _ano_mes_da_declaracao(competencia)
    marcas = ",".join(["%s"] * len(ESPECIES_DO_MOVIMENTO))
    return int(banco(con).valor(
        f"""SELECT COUNT(*) FROM rc_assentos
             WHERE especie IN ({marcas})
               AND data_ato LIKE %s
               AND COALESCE(origem,'') <> %s
               AND (COALESCE(situacao,'ATIVO') = 'ATIVO' OR numero IS NOT NULL)""",
        (*ESPECIES_DO_MOVIMENTO, f"{ano:04d}-{mes:02d}%",
         ORIGEM_COM_A_DATA_DA_DIGITACAO)) or 0)


def prazo_da_declaracao(competencia: str) -> date:
    """O último dia da declaração do mês: o `PRAZO_DA_INEXISTENCIA_DIAS_UTEIS`º
    dia útil do mês seguinte (art. 225, § 3º), pelo calendário da casa
    (`ri_schema.soma_dias_uteis`, com os feriados que ele já conhece). Só
    calcula."""
    ano, mes = _ano_mes_da_declaracao(competencia)
    seguinte = date(ano + 1, 1, 1) if mes == 12 else date(ano, mes + 1, 1)
    return soma_dias_uteis(seguinte - timedelta(days=1),
                           PRAZO_DA_INEXISTENCIA_DIAS_UTEIS)


def mes_para_declarar(con: sqlite3.Connection, competencia: str, *,
                      hoje: date) -> str:
    """A competência `AAAA-MM` que pode ser declarada sem movimento, ou a frase
    do balcão. Só lê.

    Recusa o mês que ainda não acabou e o mês que teve registro — a declaração
    é só do mês inteiro sem registro nenhum (decisão do titular, 11/12/2026)."""
    ano, mes = _ano_mes_da_declaracao(competencia)
    if (ano, mes) >= (hoje.year, hoje.month):
        raise SircError(
            f"O mês {mes:02d}/{ano} ainda não acabou: a declaração de mês sem "
            "movimento se faz depois dele, até o "
            f"{PRAZO_DA_INEXISTENCIA_DIAS_UTEIS}º dia útil do mês seguinte.")
    comp = f"{ano:04d}-{mes:02d}"
    quantos = registros_do_mes(con, comp)
    if quantos:
        raise SircError(
            f"{mes:02d}/{ano} teve {quantos} registro(s) de nascimento, "
            "natimorto, casamento ou óbito: não há declaração de mês sem "
            "movimento a fazer. Ela é só do mês sem registro nenhum.")
    return comp


def declaracoes_registradas(con: sqlite3.Connection) -> dict[str, dict]:
    """`{competência: o registro mais recente}` das declarações de mês sem
    movimento em Envios às Centrais (o que não foi REJEITADO). Só lê."""
    bd = banco(con)
    if not bd.tem_tabela("ge_envios"):
        return {}
    saida: dict[str, dict] = {}
    for r in bd.ler(
            """SELECT competencia, canal, situacao, protocolo, enviado_em,
                      registrado_em, registrado_por
                 FROM ge_envios
                WHERE central = %s AND COALESCE(situacao,'') <> 'REJEITADO'
                  AND competencia IS NOT NULL
             ORDER BY id""", (CENTRAL_DO_MES_SEM_MOVIMENTO,)):
        saida[str(r["competencia"])] = dict(r)
    return saida


# ------------------------------------------------- o CANCELAMENTO DE TERMO
#
# **NÃO É UM DOS SETE DO ART. 225 — é uma OBRIGAÇÃO SEPARADA, seção 5.7 do
# manual.** «Esta funcionalidade deve ser utilizada apenas para termos que
# não foram utilizados para fins de registro civil e/ou que foram
# cancelados no livro pela serventia.» Não é uma Alteração de registro (que
# reenvia dados de um registro que EXISTE) — é o oposto: dizer que aquele
# termo NUNCA VALEU, e por isso tem envelope, operação e versão de layout
# PRÓPRIOS (`movimentoCancelamentoTO`, `enviarMovimentoCancelamento`,
# `versaoLayoutCancelamento` "1.1" — não "5.0").
#
# **MEDIDO CONTRA A CASA**: `rc_assentos.situacao` já tem `CANCELADO`
# (`rc_assento.SITUACOES`), e há **um caso real** desta serventia — o
# assento 1231, lavrado no livro físico errado (A-1 em vez de A-24, a
# mesma história da averbação medida em `sirc-tres-atos-sao-alteracao`) e
# cancelado depois. O `motivo` (`string350`, OBRIGATÓRIO no XSD) não tem
# coluna própria nesta casa — é lido da averbação mais recente sobre o
# mesmo assento, que na prática já é onde o oficial registrou por que
# cancelou. Sem averbação com fundamento, o candidato fica retido: campo
# obrigatório sem valor não se inventa.
VERSAO_LAYOUT_CANCELAMENTO = "1.1"

# **`tipoRegistroCivil` SÓ TEM TRÊS VALORES** — medido no XSD: NASCIMENTO,
# CASAMENTO, OBITO. NATIMORTO não está entre eles (usa o `tipoLivro="5"`
# dentro do óbito para SE REGISTRAR, mas cancelamento pergunta o tipo do
# REGISTRO CIVIL, não o livro) — e não há como saber, sem medir contra a
# Central, se um termo de natimorto cancelado se declara como NASCIMENTO ou
# como OBITO. Fica retido, e não adivinhado.
TIPO_REGISTRO_CIVIL_CANCELAMENTO: dict[str, str] = {
    "NASCIMENTO": "NASCIMENTO", "CASAMENTO": "CASAMENTO",
    "CASAMENTO_RELIGIOSO": "CASAMENTO", "OBITO": "OBITO",
}


def pendentes_de_cancelamento(con,
                              limite: int = 20_000) -> list[dict]:
    """Os termos cancelados nesta casa que o SIRC ainda não sabe. Só lê.

    Mesma regra do resto da remessa: o que veio do acervo (EOFICIO/
    ARQUIVO/IMPORTACAO) não se remete — o cancelamento, se houve, já
    aconteceu há décadas, antes de o SIRC existir.
    """
    bd = banco(con)
    marcadores = ",".join(["%s"] * len(ORIGENS_QUE_NAO_SE_REMETEM))
    achados = []
    for r in bd.ler(
            f"""SELECT * FROM rc_assentos
                WHERE situacao = 'CANCELADO'
                  AND especie IN ('NASCIMENTO','CASAMENTO',
                                  'CASAMENTO_RELIGIOSO','OBITO','NATIMORTO')
                  AND COALESCE(origem,'') NOT IN ({marcadores})
             ORDER BY data_ato NULLS FIRST, id LIMIT %s""",
            (*ORIGENS_QUE_NAO_SE_REMETEM, limite)):
        d = dict(r)
        # **O MOTIVO NÃO TEM COLUNA PRÓPRIA** — lido da averbação mais
        # recente sobre este assento, que na prática é onde o oficial já
        # registra por que cancelou (o caso real: "Determinação do
        # oficial à lavratura no livro físico errado").
        motivo = bd.um(
            """SELECT fundamento FROM rc_atos
                WHERE assento_id = %s AND tipo='AVERBACAO'
                  AND COALESCE(fundamento,'')<>''
             ORDER BY data_ato DESC NULLS LAST, id DESC LIMIT 1""",
            (d["id"],))
        d["motivo"] = motivo["fundamento"] if motivo else ""
        # **A MATRÍCULA DO TERMO CANCELADO PODE ESTAR EM USO POR OUTRO
        # ASSENTO VIVO** — achado em 02/10/2026 contra a produção: o óbito
        # 8311 (cancelado) e o 8315 (ativo) têm a MESMA matrícula de 32
        # dígitos, e o nascimento 8300 (cancelado) a mesma do 8298 (ativo).
        # O termo foi refeito no mesmo lugar do livro. O SIRC identifica o
        # termo pela matrícula (`registroTermoCancelado` não leva nome nem
        # id desta casa) — mandar este cancelamento cancelaria, lá, o
        # registro que VALE. Fica retido, com o número do assento vivo,
        # para quem decide conferir no SIRC-Web o que de fato foi enviado.
        if _texto(d.get("matricula")):
            vivo = bd.um(
                """SELECT id FROM rc_assentos
                    WHERE matricula = %s AND id <> %s
                      AND COALESCE(situacao,'ATIVO') = 'ATIVO'
                 ORDER BY id LIMIT 1""",
                (d["matricula"], d["id"]))
            d["matricula_em_uso_por"] = vivo["id"] if vivo else None
        else:
            d["matricula_em_uso_por"] = None
        achados.append(d)
    return achados


def o_que_falta_cancelamento(registro: dict) -> list[str]:
    """O que impede este termo cancelado de ir ao SIRC. Só calcula."""
    faltas: list[str] = []
    matricula = _texto(registro.get("matricula"))
    if not matricula:
        faltas.append("a matrícula de 32 dígitos")
    else:
        try:
            RCM.partes(matricula)
        except RCM.MatriculaError as erro:
            faltas.append(f"a matrícula não bate com o formato: {erro}")
    if not _texto(registro.get("motivo")):
        faltas.append(
            "o motivo do cancelamento — sem coluna própria nesta casa, "
            "ele vem da averbação mais recente sobre o assento; sem uma "
            "averbação com o fundamento preenchido, o campo obrigatório "
            "do SIRC fica sem valor")
    especie = _texto(registro.get("especie")).upper()
    if especie not in TIPO_REGISTRO_CIVIL_CANCELAMENTO:
        faltas.append(
            f"o tipo de registro civil do cancelamento para «{especie}» — "
            f"o enum do SIRC só conhece NASCIMENTO, CASAMENTO e OBITO")
    vivo = registro.get("matricula_em_uso_por")
    if vivo:
        faltas.append(
            f"a matrícula deste termo é a mesma do assento {vivo}, que está "
            f"ATIVO — o SIRC identifica o termo pela matrícula, e este "
            f"cancelamento cancelaria lá o registro que vale. Confira no "
            f"SIRC-Web se este termo chegou a ser enviado antes de decidir")
    return faltas


def _registro_termo_cancelado(registro: dict) -> str:
    """Um `registroTermoCancelado`. Só monta o que `montar_cancelamento()`
    já filtrou como pronto."""
    p = RCM.partes(_texto(registro.get("matricula")))
    especie = _texto(registro.get("especie")).upper()
    partes = [
        _tag("motivo", registro.get("motivo")),
        _tag("tipoRegistroCivil", TIPO_REGISTRO_CIVIL_CANCELAMENTO[especie]),
        _tag("codServentia", int(p["cns"])),
        _tag("acervo", int(p["acervo"])),
        _tag("tipoServico", int(p["servico"])),
        _tag("termo", int(p["termo"])),
        _tag("tipoLivro", int(p["livro_tipo"])),
        _tag("anoRegistro", int(p["ano"])),
        _tag("dvMatricula", p["dv"]),
        _tag("folha", int(p["folha"])),
        _tag("numeroLivro", int(p["livro"])),
    ]
    return "<registroTermoCancelado>" + "".join(partes) \
        + "</registroTermoCancelado>"


def montar_cancelamento(registros: list[dict]) -> dict:
    """A remessa dos termos cancelados, em lotes de até 250 — mesmo teto
    do resto da casa (seção 3 do manual, genérica para todo arquivo).

    **NÃO PASSA POR `ENVELOPE_DA_ESPECIE`**: cancelamento não é uma das
    sete coisas do art. 225, tem envelope e versão de layout PRÓPRIOS
    (`movimentoCancelamentoTO`, "1.1"), e por isso é montado à parte —
    juntá-lo à máquina de `montar()` faria um lote de cancelamento parecer
    mais uma espécie do art. 225, que ele não é.
    """
    prontos, retidos = [], []
    for r in registros:
        faltas = o_que_falta_cancelamento(r)
        if faltas:
            retidos.append({"nome": r.get("nome"), "especie": r.get("especie"),
                            "faltas": faltas, "assento_id": r.get("id")})
            continue
        prontos.append(r)

    lotes = []
    for numero, lote in enumerate(em_lotes(prontos), start=1):
        corpo = "".join(_registro_termo_cancelado(r) for r in lote)
        xml = ('<?xml version="1.0" encoding="utf-8"?>'
               "<movimentoCancelamentoTO>"
               f"{_tag('versaoLayoutCancelamento', VERSAO_LAYOUT_CANCELAMENTO)}"
               f"{corpo}"
               "</movimentoCancelamentoTO>")
        cabe = cabe_no_arquivo(xml)
        lotes.append({"numero": numero, "quantos": len(lote), "xml": xml,
                      "referencias": [f"rc_assentos:{r.get('id')}" for r in lote],
                      "bytes": cabe["bytes"], "cabe": cabe["cabe"]})
    return {"lotes": lotes, "quantos": len(prontos), "retidos": retidos}
