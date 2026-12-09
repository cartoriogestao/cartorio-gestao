"""A ALTERAÇÃO DO SIRC SEM ATO — monta, mostra, e recusa em vez de apagar.

    «sim, corrija» — o titular, 01/12/2026 (S010)

PARA QUÊ
    O registro já está no SIRC e falta, ou está errado, um campo que a casa tem. O
    manual trata isso como correção, e não como retificação: «para a simples
    correção de erro de digitação no SIRC basta alterar o campo correspondente»
    (seção 5.9). O montador da remessa só faz `...Alteracao` com ato.

O PERIGO
    «Devem ser enviados todos os dados do registro. Os campos que não forem
    enviados terão seus valores considerados NULL» (seções 6.1 a 6.3). Um XML
    com um campo a menos APAGA o que está lá.

A REGRA: RECUSA. O XML só sai se levar
    · tudo o que a SIRC tem hoje — e isso só se sabe olhando o SIRC-Web, porque o
      web service não tem consulta. É o RETRATO, campo a campo, do dia;
    · tudo o que a ficha tem e o XSD tem onde pôr.
    O que a ficha tem só como palavra (a profissão, o órgão emissor por extenso)
    e o SIRC quer como código não se adivinha: alguém INFORMA o código, ou não
    sai. Nada se corta para caber.

O QUE NÃO FAZ
    Não envia, não grava, não põe em fila e não gera o `.mrc`. Só óbito e
    casamento civil: é onde houve caso. Com averbação, anotação ou retificação no
    assento, o caminho é o outro, e este recusa. Nunca houve alteração destas
    enviada: as recusas do SIRC-Web para o registro inteiro não foram medidas.

OS CAMINHOS
    Cada campo tem um caminho, com os nomes do XSD:
    `conjuge1/filiacoesConjuge[2]/nome`, `documentosFalecido[CPF]/numero`. A árvore
    e a ordem vêm do XSD (`schemas/sirc/`), e não de uma segunda lista.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple

import crc_carga as CRC
import rc_assento as RCA
import rc_cpf_das_cargas as CPFS
import rc_matricula as RCM
import sirc_remessa as SIRC
from bd_nativo import banco

PASTA_DOS_XSD = Path(__file__).resolve().parent / "schemas" / "sirc"
_XS = "{http://www.w3.org/2001/XMLSchema}"

ESPECIES: dict[str, dict] = {
    "OBITO": {"xsd": "MovimentoObitoTO.xsd", "tipo": "registroObito",
              "raiz": "movimentoObitoTO", "versao": "versaoLayoutObito",
              "numero": SIRC.VERSAO_LAYOUT_OBITO,
              "registro": "registroObitoAlteracao"},
    "CASAMENTO": {"xsd": "MovimentoCasamentoTO.xsd", "tipo": "registroCasamento",
                  "raiz": "movimentoCasamentoTO",
                  "versao": "versaoLayoutCasamento",
                  "numero": SIRC.VERSAO_LAYOUT_CASAMENTO,
                  "registro": "registroCasamentoAlteracao"},
}

# Blocos que se repetem e este módulo não leva. Havendo na SIRC, recusa.
NAO_LEVA = ("averbacoes", "anotacoes", "retificacoes", "impressosSeguranca",
            "justificativasAusencia", "beneficiosPrevidenciarios")
# Do transporte, e não do registro.
_DO_TRANSPORTE = ("cpfEnvioParaCER", "dataEnvioParaCER")
# **NUNCA SAI DESTA CASA (T057, 12/2026).** O XSD declara o indicador de
# matrícula repetida na base do registro, e ele serve para o SIRC aceitar uma
# SEGUNDA matrícula igual — o que esta casa não faz: matrícula repetida é
# conserto do livro, não envio. Fora dos caminhos, ele não se informa e não se
# serializa; se o retrato o trouxer, a alteração recusa.
NUNCA_LEVA = ("indicadorMatriculaRepetida",)
# Endereço nacional ou estrangeiro, nunca os dois (5.1); e a naturalidade «nem
# informada nem ignorada» fora do Brasil (10.1): estes marcadores não saem sós.
_MARCADOR_QUE_NAO_SAI = re.compile(
    r"(Estrangeiro\w*Ignorado|codigoIBGEUFNaturalidadeIgnorado|"
    r"IgnoradoDuplo)$")

# Anexo VI do manual (TB0400/02). Só abreviatura exata.
ORGAO_EMISSOR = {
    "SSP": "1", "CRA": "6", "CRC": "9", "CREA": "13", "CRM": "17", "CRO": "21",
    "OAB": "26", "DETRAN": "31", "PM": "32", "CBM": "33", "SEDS": "35"}
UF_IBGE = dict(zip(
    "RO AC AM RR PA AP TO MA PI CE RN PB PE AL SE BA MG ES RJ SP PR SC RS MS MT "
    "GO DF".split(),
    "11 12 13 14 15 16 17 21 22 23 24 25 26 27 28 29 31 32 33 35 41 42 43 50 51 "
    "52 53".split()))
SIM_NAO = {"S": "true", "N": "false"}


class AlteracaoError(ValueError):
    """O XSD não está na instalação, ou o assento não existe."""


class Campo(NamedTuple):
    nome: str
    filhos: tuple          # vazio: é valor
    repete: bool
    marcador: str          # o irmão «…Ignorado(a)», quando o XSD o tem


# ------------------------------------------------ a árvore do XSD


@lru_cache(maxsize=4)
def _esquema(especie: str):
    from lxml import etree
    caminho = PASTA_DOS_XSD / ESPECIES[especie]["xsd"]
    if not caminho.is_file():
        raise AlteracaoError(
            f"Falta o arquivo {caminho.name} em schemas/sirc na instalação.")
    return etree.parse(str(caminho))


@lru_cache(maxsize=4)
def arvore(especie: str) -> tuple[Campo, ...]:
    """Os campos do registro, na ordem do XSD. Só lê o arquivo."""
    raiz = _esquema(especie).getroot()
    tipos = {t.get("name"): t for t in raiz.findall(f"{_XS}complexType")}

    def do_tipo(nome: str) -> tuple[Campo, ...]:
        t, saida = tipos[nome], ()
        ext = t.find(f"{_XS}complexContent/{_XS}extension")
        if ext is not None:
            saida, t = do_tipo(ext.get("base")), ext
        els = t.findall(f"{_XS}sequence/{_XS}element")
        nomes = {e.get("name") for e in els}
        for e in els:
            n, tipo = e.get("name"), e.get("type") or ""
            marcador = next((n + s for s in ("Ignorado", "Ignorada")
                             if n + s in nomes), "")
            saida += (Campo(n, do_tipo(tipo) if tipo in tipos else (),
                            e.get("maxOccurs") == "unbounded", marcador),)
        return saida
    return do_tipo(ESPECIES[especie]["tipo"])


def _e_marcador(nome: str) -> bool:
    return nome.endswith(("Ignorado", "Ignorada", "IgnoradoDuplo"))


def _nao_leva(nome: str) -> bool:
    return nome.startswith(NAO_LEVA)


def _chaves(campo: Campo) -> tuple[str, ...]:
    """Os itens de um bloco que se repete: dois genitores, e os documentos que a
    casa conhece."""
    if campo.nome.startswith("filiacoes"):
        return ("1", "2")
    if campo.nome.startswith("documentos"):
        return ("CPF", "RG", "CNH") + (
            ("TITULO_DE_ELEITOR",) if campo.nome == "documentosFalecido" else ())
    return ()


_DO_DOCUMENTO = ("dataEmissao", "numero", "orgaoEmissao", "ufEmissao")


def caminhos(especie: str) -> list[str]:
    """Todos os campos que o XML pode levar, na ordem do XSD. Sem marcadores."""
    def desce(campos, prefixo):
        for c in campos:
            if (_e_marcador(c.nome) or _nao_leva(c.nome)
                    or c.nome in _DO_TRANSPORTE or c.nome in NUNCA_LEVA):
                continue
            if not c.filhos:
                documento = re.search(r"documentos\w*\[([A-Z_]+)\]/$", prefixo)
                if not documento or c.nome in (
                        _DO_DOCUMENTO if documento.group(1) in ("RG", "CNH")
                        else ("numero",)):
                    yield prefixo + c.nome
            elif c.repete:
                for k in _chaves(c):
                    yield from desce(c.filhos, f"{prefixo}{c.nome}[{k}]/")
            else:
                yield from desce(c.filhos, f"{prefixo}{c.nome}/")
    return list(desce(arvore(especie), ""))


def blocos_que_nao_leva(especie: str) -> list[str]:
    return [c.nome for c in arvore(especie) if _nao_leva(c.nome)
            and not _e_marcador(c.nome)]


# A matrícula e o que o módulo decide: não se comparam campo a campo.
_DA_MATRICULA = frozenset((
    "acervo", "anoRegistro", "codServentia", "dvMatricula", "folha",
    "numeroLivro", "termo", "tipoLivro", "tipoServico"))


def caminhos_da_tela(especie: str) -> list[str]:
    return [c for c in caminhos(especie) if c not in _DA_MATRICULA]


# ------------------------------------------------ o que a ficha tem


def _limpo(v: Any) -> str:
    """O texto, sem o «ignorado» escrito: ele é resposta, e não valor.

    A régua é a da remessa (`sirc_remessa.nome_ausente`, T057): ela contém a
    antiga (`rc_assento.e_declarado_ausente`) e pega também «NÃO DECLARADO»,
    «DESCONHECIDO», «NÃO CONSTA», «PAI DESCONHECIDO»..."""
    t = " ".join(SIRC._texto(v).split())
    return "" if SIRC.nome_ausente(t) else t


class _Ficha:
    """Junta `valores` (caminho -> valor) e `perdas` (caminho -> por quê)."""

    def __init__(self, con: Any, especie: str):
        self.con, self.especie = con, especie
        self.valores: dict[str, str] = {}
        self.perdas: dict[str, str] = {}

    def por(self, caminho: str, valor: Any, teto: int = 0) -> None:
        texto = SIRC._texto(valor)
        if not texto:
            return
        if teto and len(texto) > teto:
            self.perdas[caminho] = (f"tem {len(texto)} letras e o SIRC aceita "
                                    f"{teto}; não se corta")
            return
        self.valores[caminho] = texto

    def perde(self, caminho: str, bruto: Any, porque: str) -> None:
        self.perdas[caminho] = f"a ficha tem «{_limpo(bruto)[:60]}», e {porque}"

    def data(self, caminho: str, bruto: Any) -> None:
        bruto = _limpo(bruto)
        if bruto:
            valor = SIRC.data_hora_sirc(bruto)
            if valor:
                self.por(caminho, valor)
            else:
                self.perde(caminho, bruto, "não é uma data inteira")

    def traduzido(self, caminho: str, bruto: Any, valor: str) -> None:
        bruto = _limpo(bruto)
        if valor:
            self.por(caminho, valor)
        elif bruto:
            self.perde(caminho, bruto, "o SIRC não tem esse valor na lista dele")

    def municipio(self, prefixo: str, cidade: Any, uf: Any, *, codigo: str,
                  codigo_uf: str, livre: str) -> bool:
        """Código, ou o texto livre quando a cidade não está na tabela. Devolve
        se é Brasil, com certeza."""
        cidade, uf = _limpo(cidade), _limpo(uf).upper().strip(" .")
        if not cidade and not uf:
            return False
        mun, cod_uf = SIRC._municipio_sirc(self.con, cidade, uf)
        if mun:
            self.por(prefixo + codigo, int(mun))
            self.por(prefixo + codigo_uf, int(cod_uf))
            return True
        if cidade:
            texto = cidade if "/" in cidade or not uf else f"{cidade}/{uf}"
            self.por(prefixo + livre, texto, 100)
        if uf in UF_IBGE:
            self.por(prefixo + codigo_uf, UF_IBGE[uf])
            return True
        return False

    def endereco(self, prefixo: str, p: dict, sufixo: str = "") -> None:
        """O domicílio de uma pessoa. `sufixo` é o do XSD («Conjuge»)."""
        partes = SIRC._endereco_em_partes(_limpo(p.get("endereco")))
        bairro = _limpo(p.get("bairro"))
        if bairro and partes["bairro"] and (
                RCA.normalizar_nome(bairro) != RCA.normalizar_nome(
                    partes["bairro"])):
            self.perde(f"{prefixo}complementoLogradouro{sufixo}",
                       partes["bairro"], "o endereço diz um bairro e o campo "
                       "diz outro; informe o complemento, ou corrija a ficha")
        self.por(f"{prefixo}logradouro{sufixo}", partes["logradouro"],
                 255 if prefixo == "" else 100)
        self.por(f"{prefixo}numeroLogradouro{sufixo}", partes["numero"], 20)
        self.por(f"{prefixo}bairro{sufixo}", bairro or partes["bairro"], 100)
        self.municipio(
            prefixo, _limpo(p.get("cidade")) or partes["cidade"],
            _limpo(p.get("uf")) or partes["uf"],
            codigo=f"codigoIBGEMunicipioLogradouro{sufixo}",
            codigo_uf=f"codigoIBGEUFLogradouro{sufixo}",
            livre="textoLivreMunicipioLogradouro")

    def origem(self, prefixo: str, p: dict) -> None:
        """Naturalidade, país e nacionalidade."""
        brasil = self.municipio(
            prefixo, p.get("naturalidade_cidade"), p.get("naturalidade_uf"),
            codigo="codigoIBGEMunicipioNaturalidade",
            codigo_uf="codigoIBGEUFNaturalidade",
            livre="textoLivreMunicipioNaturalidade")
        pais = _limpo(p.get("naturalidade_pais"))
        if brasil or pais.lower().startswith("brasil"):
            self.por(prefixo + "paisNascimento", SIRC.NACIONALIDADE_BRASIL_SIRC)
        if pais and not pais.lower().startswith("brasil"):
            self.perde(prefixo + "paisNascimento", pais,
                       "o código do país não está nesta casa")
            self.valores.pop(prefixo + "paisNascimento", None)
        nac = _limpo(p.get("nacionalidade"))
        if nac:
            codigo = SIRC._nacionalidade_sirc(nac)
            if codigo:
                self.por(prefixo + "nacionalidade", codigo)
            else:
                self.perde(prefixo + "nacionalidade", nac,
                           "o código do país não está nesta casa")

    def profissao(self, prefixo: str, p: dict) -> None:
        if _limpo(p.get("profissao")):
            self.perde(prefixo + "codigoOcupacaoSDC", p["profissao"],
                       "a tabela CBO-CNIS não veio com o manual; informe o "
                       "código que o SIRC-Web mostra")

    def documentos(self, prefixo: str, bloco: str, p: dict, cpf: str) -> None:
        """O CPF e o documento da ficha (CNH e RG continuam CNH e RG)."""
        if cpf:
            self.por(f"{prefixo}{bloco}[CPF]/numero", cpf)
        tipo = SIRC._texto(p.get("documento_tipo")).upper()
        numero = _limpo(p.get("documento_numero"))
        if not numero:
            return
        if tipo == "CPF":
            if not cpf:
                self.perde(f"{prefixo}{bloco}[CPF]/numero", "CPF",
                           "o número não fecha o dígito; corrija na ficha")
            return
        base = f"{prefixo}{bloco}[{tipo}]/"
        if tipo not in ("RG", "CNH"):
            self.perde(f"{prefixo}{bloco}[?]", tipo or "documento sem tipo",
                       "este documento não se leva; corrija o tipo na ficha")
            return
        self.por(base + "numero", numero, 32)
        if tipo == "CNH":
            self.perde(base + "dataEmissao", "CNH", "o SIRC pede a data da "
                       "primeira habilitação, que a ficha não guarda")
            return
        orgao = _limpo(p.get("documento_orgao")).upper()
        achado = re.fullmatch(r"([A-Z]+)(?:\s*[/-]\s*([A-Z]{2}))?", orgao)
        sigla, uf = achado.groups() if achado else ("", "")
        for nome, valor, o_que in (
                ("orgaoEmissao", ORGAO_EMISSOR.get(sigla or ""), "órgão emissor"),
                ("ufEmissao", UF_IBGE.get(uf or ""), "UF de emissão")):
            if valor:
                self.por(base + nome, valor)
            else:
                self.perde(base + nome, orgao or "RG sem órgão",
                           f"o SIRC pede o código ({o_que})")

    def sexo(self, caminho: str, p: dict) -> None:
        bruto = SIRC._texto(p.get("sexo"))
        self.traduzido(caminho, bruto, SIRC.SEXO.get(bruto.upper(), ""))

    def nome(self, caminho: str, bruto: Any) -> None:
        self.por(caminho, _limpo(bruto), 100)


def _base(f: _Ficha, a: dict) -> None:
    p = RCM.partes(SIRC._texto(a.get("matricula")))
    for nome, chave in (("acervo", "acervo"), ("anoRegistro", "ano"),
                        ("codServentia", "cns"), ("folha", "folha"),
                        ("numeroLivro", "livro"), ("termo", "termo"),
                        ("tipoLivro", "livro_tipo"), ("tipoServico", "servico")):
        f.valores[nome] = str(int(p[chave]))
    f.valores["dvMatricula"] = p["dv"]
    f.data("dataRegistro", a.get("data_ato"))
    f.valores["registroJudicial"] = "false"


def _da_ficha(con: Any, a: dict, pessoas: dict[str, dict]) -> _Ficha:
    f = _Ficha(con, a["especie"])
    _base(f, a)
    cpfs = CPFS.do_assento(con, a, pessoas)
    (_obito if a["especie"] == "OBITO" else _casamento)(f, a, pessoas, cpfs)
    return f


def _casamento(f: _Ficha, a: dict, pessoas: dict, cpfs: dict) -> None:
    f.data("dataCelebracaoCasamento", a.get("data_fato"))
    f.data("dataPublicacaoProclamas", a.get("proclamas_data"))
    f.data("dataEscrituraAntenupcial", a.get("pacto_data"))
    serventia = _limpo(a.get("pacto_serventia"))
    if serventia:
        if re.fullmatch(r"\d{6}", serventia):
            f.por("codigoServentiaEscrituraAntenupcial", int(serventia))
        else:
            f.perde("codigoServentiaEscrituraAntenupcial", serventia,
                    "o SIRC pede o CNS da serventia do pacto")
    f.traduzido("regimeCasamento", a.get("regime_bens"),
                SIRC.regime_casamento_sirc(a.get("regime_bens"),
                                           a.get("data_fato")))
    for n in (1, 2):
        pre, p = f"conjuge{n}/", pessoas.get(f"NUBENTE{n}") or {}
        f.endereco(pre, p, "Conjuge")
        f.origem(pre, p)
        f.profissao(pre, p)
        f.data(pre + "dataNascimento", p.get("data_nascimento"))
        f.documentos(pre, "documentosConjuge", p, cpfs[f"NUBENTE{n}"]["cpf"])
        f.nome(pre + "nome", p.get("nome"))
        # A mesma regra da CRC: em branco ou «o mesmo», não mudou.
        f.nome(pre + "nomeConjugePosCasamento", CRC._novo_nome(p))
        f.nome(pre + "nomeConjugePrecedente", a.get(f"nubente{n}_conjuge_anterior"))
        f.data(pre + "dataDissolucaoCasamentoAnterior",
               a.get(f"nubente{n}_dissolucao_data"))
        f.sexo(pre + "sexo", p)
        for i, papel in enumerate(("MAE", "PAI"), 1):
            fp = f"{pre}filiacoesConjuge[{i}]/"
            g = pessoas.get(f"{papel}_NUBENTE{n}") or {}
            if not _limpo(g.get("nome")):
                continue
            f.endereco(fp, g)
            f.origem(fp, g)
            f.data(fp + "dataNascimento", g.get("data_nascimento"))
            f.nome(fp + "nome", g.get("nome"))
            f.sexo(fp + "sexo", g)


def _obito(f: _Ficha, a: dict, pessoas: dict, cpfs: dict) -> None:
    p = pessoas.get("FALECIDO") or {}
    f.endereco("", p)
    f.origem("", p)
    f.profissao("", p)
    f.por("causaMorteConhecida", _limpo(a.get("causa_morte")), 1024)
    lugar = SIRC._endereco_em_partes(_limpo(a.get("local_fato_endereco")))
    f.por("logradouroObito", lugar["logradouro"], 100)
    f.por("numeroLogradouroObito", lugar["numero"], 20)
    f.por("bairroObito", lugar["bairro"], 100)
    cidade, _, uf = _limpo(a.get("local_fato_municipio")).partition("/")
    f.municipio("", lugar["cidade"] or cidade, lugar["uf"] or uf,
                codigo="codigoIBGEMunicipioLogradouroObito",
                codigo_uf="codigoIBGEUFLogradouroObito",
                livre="textoLivreMunicipioLogradouroObito")
    cor = _limpo(a.get("cor_raca"))
    if not cor.upper().startswith("IGNORAD"):
        f.traduzido("corPele", cor, SIRC.COR_PELE_SIRC.get(cor.upper(), ""))
    f.data("dataNascimentoFalecido", p.get("data_nascimento"))
    f.traduzido("dataObito", a.get("data_fato"),
                SIRC.data_do_sirc(a.get("data_fato")))
    do = "".join(c for c in _limpo(a.get("numero_do")) if c.isdigit())
    f.traduzido("declaracaoObito", a.get("numero_do"), do if len(do) == 9 else "")
    declarante = pessoas.get("DECLARANTE") or {}
    f.documentos("", "documentosDeclarante", declarante,
                 SIRC._cpf_declarado(declarante))
    f.documentos("", "documentosFalecido", p, cpfs["FALECIDO"]["cpf"])
    titulo = _limpo(a.get("titulo_eleitor"))
    f.por("documentosFalecido[TITULO_DE_ELEITOR]/numero", titulo, 32)
    f.por("eleitor", SIM_NAO.get(CRC.MARCA_SIM_NAO.get(
        CRC._chave(a.get("obito_eleitor"))) or "", ""))
    f.traduzido("estadoCivil", p.get("estado_civil"),
                SIRC._estado_civil_sirc(p.get("estado_civil")))
    hora = _limpo(a.get("hora_fato"))
    f.traduzido("horaObito", hora, hora if SIRC.HORA_VALIDA.fullmatch(hora) else "")
    if "dataNascimentoFalecido" not in f.valores:
        idade = _limpo(p.get("idade_no_fato"))
        f.traduzido("idade", idade, idade if re.fullmatch(r"\d{1,3}", idade) else "")
    f.por("lugarSepultamentoCemiterio", _limpo(a.get("local_sepultamento")), 255)
    f.nome("nome", p.get("nome"))
    f.nome("nomeAtestantePrimario", a.get("atestante"))
    f.nome("nomeDeclarante", declarante.get("nome"))
    f.por("nomeLocalObito", _limpo(a.get("local_fato_nome")), 255)
    f.sexo("sexo", p)
    for caminho, coluna, mapa in (
            ("tipoLocalObito", "ibge_local_obito", SIRC.TIPO_LOCAL_OBITO_SIRC),
            ("tipoMorte", "ibge_natureza_obito", SIRC.TIPO_MORTE_SIRC)):
        bruto = SIRC._texto(a.get(coluna))
        if bruto and bruto != "9":          # 9 = ignorado, no catálogo do IBGE
            f.traduzido(caminho, bruto,
                        mapa.get(int(bruto), "") if bruto.isdigit() else "")
    for i, papel in enumerate(("PAI", "MAE"), 1):
        fp, g = f"filiacoesObito[{i}]/", pessoas.get(papel) or {}
        if not _limpo(g.get("nome")):
            continue
        f.origem(fp, g)
        f.profissao(fp, g)
        f.data(fp + "dataNascimento", g.get("data_nascimento"))
        f.documentos(fp, "documentos", g, SIRC._cpf_declarado(g))
        f.nome(fp + "nome", g.get("nome"))
        f.sexo(fp + "sexo", g)


# ------------------------------------------------ os marcadores e o XML


def _dono(caminho: str) -> str:
    if caminho.startswith("conjuge"):
        return "CONJUGE" + caminho[7]
    if caminho.startswith("filiacoes"):
        return "FILIACAO_OBITO"
    return "DECLARANTE" if caminho.startswith("documentosDecl") else "FALECIDO"


def _completar(especie: str, valores: dict[str, str]) -> dict[str, str]:
    """Os marcadores de ignorado e os campos que dependem dos outros."""
    v = dict(valores)

    def tem_bloco(prefixo: str) -> bool:
        return any(c.startswith(prefixo + "[") for c in v)

    def desce(campos, prefixo):
        nomes = {c.nome for c in campos}
        for c in campos:
            if c.nome + "Especial" in nomes and prefixo + c.nome in v:
                # A régua da remessa (`sirc_remessa.nome_especial`, T057), e não
                # um «false» fixo: o SIRC recusa o nome especial sem a marca.
                v.setdefault(f"{prefixo}{c.nome}Especial",
                             "true" if SIRC.nome_especial(v[prefixo + c.nome])
                             else "false")
            if c.filhos and c.repete:
                for k in _chaves(c):
                    if c.nome.startswith("filiacoes"):
                        desce(c.filhos, f"{prefixo}{c.nome}[{k}]/")
            elif c.filhos:
                desce(c.filhos, f"{prefixo}{c.nome}/")
            if not c.marcador or _MARCADOR_QUE_NAO_SAI.search(c.marcador):
                continue
            livre = "textoLivre" + c.nome[len("codigoIBGE"):].replace(
                "LogradouroConjuge", "Logradouro")
            if c.nome.startswith("codigoIBGEMunicipio") and prefixo + livre in v:
                continue                # o município vai em texto
            cheio = (tem_bloco(prefixo + c.nome) if c.filhos
                     else prefixo + c.nome in v)
            v[prefixo + c.marcador] = "false" if cheio else "true"
        for marcador, bloco in (("cpfConjugeIgnorado", "documentosConjuge"),
                                ("cpfFalecidoIgnorado", "documentosFalecido"),
                                ("cpfIgnorado", "documentos")):
            if marcador in nomes:
                v[prefixo + marcador] = ("false" if f"{prefixo}{bloco}[CPF]/numero"
                                         in v else "true")
        if "filiacaoNomesIguais" in nomes:
            fil = next(c.nome for c in campos if c.nome.startswith("filiacoes"))
            a, b = (RCA.normalizar_nome(v.get(f"{prefixo}{fil}[{k}]/nome"))
                    for k in ("1", "2"))
            v.setdefault(prefixo + "filiacaoNomesIguais",
                         "true" if a and a == b else "false")
    desce(arvore(especie), "")
    return v


def _xml(especie: str, v: dict[str, str]) -> str:
    """O XML na ordem do XSD. Só serializa o que está em `v`."""
    from lxml import etree

    def chaves(prefixo, nome):
        padrao = re.compile(re.escape(prefixo + nome) + r"\[([^\]]+)\]/")
        achadas = {m.group(1) for c in v if (m := padrao.match(c))}
        if nome.startswith("filiacoes"):
            achadas |= {"1", "2"}
        ordem = ("CPF", "RG", "CNH")
        return sorted(achadas, key=lambda k: (ordem.index(k) if k in ordem
                                              else 9, k))

    def escreve(pai, campos, prefixo, chave=""):
        for c in campos:
            if c.nome in NUNCA_LEVA:
                continue
            if c.filhos and c.repete:
                for k in chaves(prefixo, c.nome):
                    escreve(etree.SubElement(pai, c.nome), c.filhos,
                            f"{prefixo}{c.nome}[{k}]/", k)
            elif c.filhos:
                escreve(etree.SubElement(pai, c.nome), c.filhos,
                        f"{prefixo}{c.nome}/")
            elif chave and c.nome == "dono":
                etree.SubElement(pai, "dono").text = _dono(prefixo)
            elif chave and c.nome == "tipo":
                etree.SubElement(pai, "tipo").text = chave
            elif prefixo + c.nome in v:
                etree.SubElement(pai, c.nome).text = v[prefixo + c.nome]

    dados = ESPECIES[especie]
    raiz = etree.Element(dados["raiz"])
    etree.SubElement(raiz, dados["versao"]).text = dados["numero"]
    escreve(etree.SubElement(raiz, dados["registro"]), arvore(especie), "")
    return ('<?xml version="1.0" encoding="utf-8"?>'
            + etree.tostring(raiz, encoding="unicode"))


def no_xml(especie: str, xml: str) -> dict[str, str]:
    """O que o XML pronto leva, por caminho — lido do XML, e não de quem o montou.

    É a prova de que nada se perdeu na serialização.
    """
    from lxml import etree
    registro = etree.fromstring(xml.encode("utf-8")).find(
        ESPECIES[especie]["registro"])
    saida: dict[str, str] = {}

    def desce(no, campos, prefixo):
        por_nome, vistos = {c.nome: c for c in campos}, {}
        for filho in no:
            c = por_nome[filho.tag]
            if not c.filhos:
                saida[prefixo + c.nome] = filho.text or ""
                continue
            chave = ""
            if c.repete:
                vistos[c.nome] = vistos.get(c.nome, 0) + 1
                chave = f"[{filho.findtext('tipo') or vistos[c.nome]}]"
            desce(filho, c.filhos, f"{prefixo}{c.nome}{chave}/")
    desce(registro, arvore(especie), "")
    return saida


def _fora_do_xsd(especie: str, xml: str) -> list[str]:
    from lxml import etree
    esquema = etree.XMLSchema(_esquema(especie))
    if esquema.validate(etree.fromstring(xml.encode("utf-8"))):
        return []
    return [f"o XML não passa no XSD: {e.message}" for e in esquema.error_log]


# ------------------------------------------------ a porta


def _igual(a: str, b: str) -> bool:
    """Se o que a SIRC mostra e o que o XML leva são a mesma coisa."""
    def forma(x):
        x = SIRC._texto(x)
        m = re.match(r"(\d{4})-(\d\d)-(\d\d)", x)
        if m:
            return "/".join(reversed(m.groups()))
        if re.fullmatch(r"[\d./\s-]+", x) and not re.fullmatch(
                r"\d\d/\d\d/\d{4}", x):
            return "".join(c for c in x if c.isdigit()).lstrip("0")
        return RCA.normalizar_nome(x) or ""
    return forma(a) == forma(b)


def _impedimentos(con: Any, a: dict) -> list[str]:
    faltas = []
    if a["especie"] not in ESPECIES:
        return [f"{a['especie'].lower() or 'sem espécie'}: a alteração sem ato só "
                "se monta para óbito e casamento civil"]
    if SIRC._texto(a.get("situacao") or "ATIVO").upper() != "ATIVO":
        faltas.append("o assento não está ativo")
    atos = banco(con).valor(
        "SELECT COUNT(*) FROM rc_atos WHERE assento_id = %s AND tipo IN "
        "('AVERBACAO','ANOTACAO','RETIFICACAO')", (a["id"],))
    if atos:
        faltas.append("o assento tem averbação, anotação ou retificação, e este "
                      "XML as apagaria; o caminho é o da alteração com ato")
    ja = {f"rc_assentos:{a['id']}"}
    if not any(r in ja or r.startswith(f"rc_assentos:{a['id']}:")
               for r in SIRC.ja_enviados(con)):
        faltas.append("não há envio deste assento ao SIRC registrado em Envios às "
                      "Centrais")
    registro = {**a, "tipo": a["especie"], "assento_id": a["id"]}
    return (faltas + SIRC.o_que_falta(con, registro)
            + SIRC.faltas_so_da_remessa(con, registro))


def montar(con: Any, assento_id: int, *, retrato: dict[str, Any] | None,
           conferido_em: Any = None, matricula_na_sirc: Any = None,
           informados: dict[str, Any] | None = None,
           hoje: date | None = None) -> dict:
    """A alteração deste assento, ou por que ela não sai. Só lê.

    `retrato` é o que o SIRC-Web mostra hoje, por caminho (vazio ou «ignorado» =
    lá não tem); `informados` é o que alguém informou por não estar na ficha como
    o SIRC quer. Devolve `xml` (vazio quando há `recusas`), `recusas`,
    `conferir`, `muda`, `acrescenta`, `valores` e `perdas`.
    """
    linha = banco(con).um("SELECT * FROM rc_assentos WHERE id = %s",
                          (int(assento_id),))
    if not linha:
        raise AlteracaoError("O assento não existe.")
    a = dict(linha)
    a["especie"] = SIRC._texto(a.get("especie")).upper()
    saida: dict = {"xml": "", "recusas": [], "conferir": [], "muda": [],
                   "acrescenta": [], "valores": {}, "perdas": {}, "assento": a}
    saida["recusas"] = _impedimentos(con, a)
    if a["especie"] not in ESPECIES:
        return saida
    try:
        RCM.partes(SIRC._texto(a.get("matricula")))
    except RCM.MatriculaError:
        return saida                    # `o_que_falta` já disse
    pessoas: dict[str, dict] = {}
    for p in RCA.pessoas_do_assento(con, a["id"]):
        pessoas.setdefault(SIRC._texto(p["papel"]).upper(), dict(p))
    f = _da_ficha(con, a, pessoas)
    saida["conferir"] = CPFS.avisos(CPFS.do_assento(con, a, pessoas))
    conhecidos, recusas = set(caminhos(a["especie"])), saida["recusas"]

    valores = dict(f.valores)
    perdas = dict(f.perdas)
    for caminho, bruto in (informados or {}).items():
        texto = SIRC._texto(bruto)
        if not texto:
            continue
        if caminho not in conhecidos:
            recusas.append(f"«{caminho}»: informado, e o XML não tem esse campo")
        elif caminho in valores and not _igual(valores[caminho], texto):
            recusas.append(f"«{caminho}»: informado diferente do que a ficha tem; "
                           "corrija na ficha")
        else:
            valores.setdefault(caminho, texto)
            perdas.pop(caminho, None)
    saida["valores"], saida["perdas"] = valores, perdas
    recusas.extend(f"«{c}»: {porque}" for c, porque in perdas.items())

    if retrato is None:
        recusas.append("falta o retrato: o que o SIRC-Web mostra hoje, campo a "
                       "campo. Sem ele não se sabe o que o XML apagaria")
        return saida
    if SIRC._data_iso(conferido_em) != (hoje or date.today()).isoformat():
        recusas.append("o retrato tem de ser de hoje: outra pessoa, ou a CRC, pode "
                       "ter mudado o registro depois")
    so_digitos = CPFS.so_digitos(SIRC._texto(matricula_na_sirc))
    if so_digitos != CPFS.so_digitos(SIRC._texto(a.get("matricula"))):
        recusas.append("a matrícula vista no SIRC-Web não é a do assento")
    completos = _completar(a["especie"], valores)
    for caminho, bruto in retrato.items():
        la = _limpo(bruto)
        if not la:
            continue
        if caminho not in conhecidos:
            recusas.append(f"«{caminho}»: a SIRC tem, e este XML não leva")
        elif caminho not in valores:
            # «Especial» e «Iguais» são do módulo: só não se muda o que lá está.
            meu = completos.get(caminho, "")
            if caminho not in perdas and not (meu and _igual(
                    meu, {"sim": "true", "nao": "false"}.get(
                        RCA.normalizar_nome(la) or "", la))):
                recusas.append(f"«{caminho}»: a SIRC tem «{la[:60]}» e a ficha não; "
                               "o envio apagaria. Informe o valor, ou complete "
                               "a ficha")
        elif not _igual(valores[caminho], la):
            saida["muda"].append((caminho, la, valores[caminho]))
    saida["acrescenta"] = [
        (c, valor) for c, valor in valores.items()
        if c in conhecidos and c not in _DA_MATRICULA
        and c != "registroJudicial" and not _limpo(retrato.get(c))]
    if recusas:
        return saida
    xml = _xml(a["especie"], completos)
    recusas.extend(_fora_do_xsd(a["especie"], xml))
    leva = no_xml(a["especie"], xml)
    recusas.extend(
        f"«{c}»: perdeu-se ao montar o XML" for c in sorted(
            {c for c, valor in valores.items() if leva.get(c) != valor}
            | {c for c, la in retrato.items() if _limpo(la) and not leva.get(c)}))
    recusas.extend(SIRC.conferir_marcadores(xml))
    if not SIRC.cabe_no_arquivo(xml)["cabe"]:
        recusas.append("o XML passou do tamanho que o SIRC aceita")
    if not recusas:
        saida["xml"] = xml
    return saida
