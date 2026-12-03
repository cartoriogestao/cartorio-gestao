"""O XML diário que a serventia sobe à CENPROT — escrito, e não só lido.

Pedido do oficial, 15/10/2026: «vamos criar o gerador de arquivo e assinar com
o certificado». Até aqui `DOCUMENTACAO/CENPROT_XML_MEDIDO.md` dizia que ele
«não se constrói», porque a chave única de título novo não se compunha. **A
amostra que o oficial trouxe (28 arquivos desta casa, 66 títulos, pasta
`9. CENPROT\\ARQUIVO XML`) resolveu isso pelo outro lado:** a casa NÃO manda
apontamento — manda só dois arquivos, e os dois falam de título que JÁ TEM a
chave. Desde 30/10/2026 a do título que vem da CRA se calcula ao apontar
(`protesto_cenprot.compor_chave`); a do título de origem CENPROT, e a do que
ficou sem ela, vêm da Central, e a tela «Chave do CENPROT» as grava:

    P — os protestos lavrados (ocorrência 2), com o INSTRUMENTO ELETRÔNICO
        assinado dentro, em base64;
    D — o que saiu do protesto ou do apontamento: pago (1), retirado (3),
        cancelado (A, com `data_averbacao`).

**O XML NÃO É ASSINADO — O INSTRUMENTO É.** Medido nos 44 instrumentos da
amostra: `instrumento_eletronico` é um PKCS#7 com o PDF DENTRO (assinatura
anexada), SHA-256 com RSA, atributos assinados de hora, hash e tipo, e o
certificado A3 do oficial. É exatamente o que o serviço local de assinatura
(`a3_servico_local`, rota `/assinar/pdf`) produz.

**O FORMATO É O MEDIDO, CARACTERE A CARACTERE** — versão `1.23-geral`, UTF-8
COM BOM, quebra CRLF, dois espaços de indentação, elemento vazio como
`<tag />`, e o arquivo termina SEM quebra de linha. O escritor é provado pela
ida e volta contra os 28 arquivos reais (ver o roteiro do dia).
"""
from __future__ import annotations

import base64
from typing import Any
from xml.sax.saxutils import escape

VERSAO = "1.23-geral"
BOM = "﻿"
FIM_DE_LINHA = "\r\n"

# A LETRA DE CADA ATO, e a ocorrência que vai com ele — medidas na amostra:
# P só traz ocorrência 2; D traz 1, 3 e A.
LETRA_DO_ATO = {"PROTESTO": "P", "PAGAMENTO": "D", "DESISTENCIA": "D",
                "CANCELAMENTO": "D"}
OCORRENCIA_DO_ATO = {"PROTESTO": "2", "PAGAMENTO": "1", "DESISTENCIA": "3",
                     "CANCELAMENTO": "A"}


class CenprotXmlError(ValueError):
    """Erro de regra do XML da CENPROT, com a frase pronta para o balcão."""


def nome_do_arquivo(*, uf: str, comarca: str, cartorio: str, letra: str,
                    dia: str, sequencial: int = 1) -> str:
    """`UF-IBGE-cartório-letra-AAAAMMDD-seq.xml` — a forma dos 28 da amostra
    (por exemplo `MA-2199999-01-P-20260709-01.xml`)."""
    if letra not in ("P", "D"):
        raise CenprotXmlError(f"Letra de arquivo desconhecida: {letra!r}.")
    return (f"{uf}-{comarca}-{cartorio}-{letra}-{str(dia).replace('-', '')}-"
            f"{int(sequencial):02d}.xml")


def valor(centavos: Any) -> str:
    """O valor como a CENPROT o lê: ponto e QUATRO casas — `1083.6000`
    (medido: `999.9999` em 58 de 58)."""
    c = int(centavos or 0)
    return f"{c // 100}.{c % 100:02d}00"


def logico(v: Any) -> str:
    return "true" if v else "false"


class _Escritor:
    def __init__(self):
        self.linhas: list[str] = []

    def abre(self, nivel: int, tag: str, **attrs) -> None:
        a = "".join(f' {k}="{escape(str(v), {chr(34): "&quot;"})}"'
                    for k, v in attrs.items())
        self.linhas.append(f"{'  ' * nivel}<{tag}{a}>")

    def fecha(self, nivel: int, tag: str) -> None:
        self.linhas.append(f"{'  ' * nivel}</{tag}>")

    def campo(self, nivel: int, tag: str, v: Any) -> None:
        texto = "" if v is None else str(v)
        if texto == "":
            self.linhas.append(f"{'  ' * nivel}<{tag} />")
        else:
            self.linhas.append(f"{'  ' * nivel}<{tag}>{escape(texto)}</{tag}>")


def _documento(e: _Escritor, n: int, pessoa: dict) -> None:
    """`<CNPJ>` ou `<CPF>` — e NADA quando não há documento (medido: o
    cedente sem documento vem sem a tag, e não com ela vazia)."""
    doc = "".join(c for c in str(pessoa.get("documento") or "") if c.isdigit())
    if doc:
        e.campo(n, "CNPJ" if len(doc) == 14 else "CPF", doc)


def _enderecos(e: _Escritor, n: int, end: dict | None) -> None:
    end = end or {}
    e.abre(n, "enderecos", total=1)
    e.abre(n + 1, "endereco", sequencia=1)
    for tag in ("endereco", "complemento", "cep", "bairro", "cidade", "uf"):
        e.campo(n + 2, tag, end.get(tag))
    e.fecha(n + 1, "endereco")
    e.fecha(n, "enderecos")


def _titulo(e: _Escritor, n: int, t: dict, letra: str) -> None:
    e.abre(n, "titulo", id=t["id"])
    for papel in ("cedente", "sacador"):
        p = t.get(papel) or {}
        e.abre(n + 1, papel)
        e.campo(n + 2, "nome", p.get("nome"))
        _documento(e, n + 2, p)
        _enderecos(e, n + 2, p.get("endereco"))
        e.fecha(n + 1, papel)
    for tag in ("nosso_numero", "especie", "numero_titulo", "data_emissao",
                "data_vencimento", "tipo_moeda", "valor", "saldo",
                "praca_protesto", "endosso", "tipo_endosso", "aceite"):
        e.campo(n + 1, tag, t.get(tag))
    devedores = t.get("devedores") or []
    e.abre(n + 1, "devedores", total=len(devedores))
    for i, d in enumerate(devedores, start=1):
        e.abre(n + 2, "devedor", sequencia=i)
        e.campo(n + 3, "nome", d.get("nome"))
        _documento(e, n + 3, d)
        e.campo(n + 3, "intimado", logico(d.get("intimado")))
        e.campo(n + 3, "edital", logico(d.get("edital")))
        e.campo(n + 3, "edital_motivo", d.get("edital_motivo"))
        _enderecos(e, n + 3, d.get("endereco"))
        e.fecha(n + 2, "devedor")
    e.fecha(n + 1, "devedores")
    for tag in ("data_apresentacao", "protocolo", "data_protocolo",
                "ocorrencia", "data_ocorrencia", "tipo_protesto"):
        e.campo(n + 1, tag, t.get(tag))
    if letra == "P":
        # SÓ NO P: motivo e tipo do livro (medido: ausentes nos 7 D).
        e.campo(n + 1, "motivo_protesto", t.get("motivo_protesto"))
        e.campo(n + 1, "tipo_livro", t.get("tipo_livro"))
    for tag in ("num_livro", "num_folha"):
        e.campo(n + 1, tag, t.get(tag))
    e.campo(n + 1, "acervo_herdado", logico(t.get("acervo_herdado")))
    if t.get("data_averbacao"):
        # O CANCELAMENTO leva a data da averbação, depois do acervo_herdado
        # (medido nos 2 D de ocorrência A).
        e.campo(n + 1, "data_averbacao", t["data_averbacao"])
    anuencia = t.get("anuencia")
    if not isinstance(anuencia, dict):
        anuencia = {"flag": bool(anuencia)}
    e.abre(n + 1, "anuencia")
    e.campo(n + 2, "flag", logico(anuencia.get("flag")))
    if anuencia.get("flag") and anuencia.get("origem"):
        # `origem` e `origem_datahora` são opcionais no esquema (v1_22-geral:
        # 1 arquivo da CRA, 2 CENPROT, 3 documento recebido no cartório), e
        # vão quando a casa SABE de onde a anuência veio.
        e.campo(n + 2, "origem", anuencia["origem"])
        e.campo(n + 2, "origem_datahora", anuencia.get("origem_datahora"))
    e.fecha(n + 1, "anuencia")
    if letra == "P" and t.get("instrumento"):
        e.campo(n + 1, "instrumento_eletronico",
                base64.b64encode(bytes(t["instrumento"])).decode("ascii"))
    e.fecha(n, "titulo")


def escrever(*, letra: str, uf: str, comarca: str, cartorio: str,
             apresentantes: list[dict]) -> bytes:
    """O arquivo inteiro, em bytes, na forma medida. Só calcula.

    `apresentantes` é a lista de `{codigo, nome, documento,
    tipo_apresentante, titulos: [...]}`, e cada título traz os campos com o
    nome da tag do XML (mais `cedente`, `sacador` e `devedores` como dicts, e
    `instrumento` como os bytes do `.p7s`).
    """
    if letra not in ("P", "D"):
        raise CenprotXmlError(f"Letra de arquivo desconhecida: {letra!r}.")
    if not apresentantes or not any(a.get("titulos") for a in apresentantes):
        raise CenprotXmlError("Não há título para o arquivo.")
    e = _Escritor()
    e.linhas.append('<?xml version="1.0" encoding="utf-8"?>')
    e.abre(0, "estados", total=1, versao=VERSAO)
    e.abre(1, "estado", uf=uf)
    e.abre(2, "cartorios", total=1)
    e.abre(3, "cartorio", codigo=cartorio, comarca=comarca)
    e.abre(4, "apresentantes", total=len(apresentantes))
    for a in apresentantes:
        e.abre(5, "apresentante", codigo=a["codigo"])
        e.campo(6, "nome", a.get("nome"))
        _documento(e, 6, a)
        e.campo(6, "tipo_apresentante", a.get("tipo_apresentante"))
        e.abre(6, "titulos", total=len(a["titulos"]))
        for t in a["titulos"]:
            _titulo(e, 7, t, letra)
        e.fecha(6, "titulos")
        e.fecha(5, "apresentante")
    e.fecha(4, "apresentantes")
    e.fecha(3, "cartorio")
    e.fecha(2, "cartorios")
    e.fecha(1, "estado")
    e.fecha(0, "estados")
    # O PORTAL DA CENPROT RECUSA ARQUIVO SEM QUEBRA DE LINHA NO FIM (04/11/2026):
    # "Este arquivo nao apresenta end point (quebra de linha)". Fecha com CRLF.
    return (BOM + FIM_DE_LINHA.join(e.linhas) + FIM_DE_LINHA).encode("utf-8")


# ============================================================================
# DE ONDE VEM CADA CAMPO — 15/10/2026
#
# Medido nos 66 títulos da amostra contra o acervo (64 casaram pela chave):
#
#   apresentante   o código vem do título; nome, CNPJ e tipo vêm do CADASTRO
#                  (`pt_apresentantes`, trazido de `tbCobrador`) — MENOS no
#                  «TAB», em que vêm do PRÓPRIO TÍTULO (28/10/2026, ver
#                  `APRESENTANTES_DO_TITULO`);
#   cedente        o nome é o da posição 20 do registro da CRA; CNPJ e
#                  endereço só quando o cedente É o sacador — quando é outra
#                  pessoa (endosso H), vai sem documento e só com o CEP e a UF
#                  da serventia (`_endereco_da_serventia`);
#   sacador        nome na posição 65, documento na 110, endereço da 124 à 198
#                  — os campos que este sistema chama `cedente_*` são DELE;
#   endosso        H quando cedente e sacador são pessoas diferentes, G quando
#                  são a mesma;
#   intimado       verdadeiro só na intimação em mãos;
#   edital         verdadeiro quando o edital foi publicado — DECISÃO DO
#                  OFICIAL em 15/10/2026: o E-Ofício mandava sempre falso, e
#                  aqui não se imita isso;
#   protocolo      o da casa, e as duas datas de entrada são a do apontamento;
#   livro e folha  os do protesto no P; zero no D.
#
# O REGISTRO DA CRA vem de dois lugares: da remessa guardada em
# `pt_remessas` (o título que entrou por este sistema) ou de `tbSDT` no
# acervo, onde `CampoN` é o N-ésimo campo do registro ATÉ O 30 — conferido em
# 1.394 de 1.394 linhas (o tipo «1», a UF, o CEP, a espécie, o aceite e o
# motivo caem todos no lugar). Depois do 30 o E-Ofício reparte os campos
# reservados do seu jeito, e o bairro do devedor mora no `Campo39`.
#
# O DEVEDOR VAI COMO VEIO NO ARQUIVO, e é o que o E-Ofício fazia: medido na
# amostra, nome e endereço do devedor no XML são os do registro da CRA. O
# endereço do cedente e do sacador, não: o E-Ofício mandava o do cadastro
# dele, corrigido à mão (metade diverge do arquivo). Este sistema não tem esse
# cadastro, e manda o do arquivo — a diferença está medida e declarada.
#
# MENOS NO PROTOCOLO COM MAIS DE UM TÍTULO (30/10/2026), que é a CDA com dois
# devedores: o acervo tem uma linha por devedor, e a primeira é a do outro. Ali
# vale a linha que casa com o devedor do título, ou o de `pt_devedores`
# (`_registro_do_devedor`).
# ============================================================================

import json
import re
import sqlite3

from bd_nativo import banco

ATOS_DA_LETRA = {"P": ("PROTESTO",),
                 "D": ("PAGAMENTO", "DESISTENCIA", "CANCELAMENTO")}
LIVRO_DO_PROTESTO = "G"


def _so_digitos(v: Any) -> str:
    return re.sub(r"\D", "", str(v or ""))


def _txt(v: Any) -> str:
    return str(v or "").strip()


def _mesmo_nome(a: Any, b: Any) -> bool:
    return re.sub(r"\s+", " ", _txt(a)).upper() == re.sub(r"\s+", " ", _txt(b)).upper()


# ------------------------------------------------------------ o registro


def registro_da_cra(con, titulo: dict,
                    acervo: sqlite3.Connection | None = None) -> dict | None:
    """O registro de 600 posições do título, lido. Só LÊ.

    Primeiro a remessa que este sistema recebeu (o título tem `remessa_id` e
    a chave `CRA:<remessa>:<posição no lote>`); senão o acervo do E-Ofício,
    pelo protocolo. Sem nenhum dos dois devolve None — e quem chama recusa,
    porque cedente e sacador não se adivinham.
    """
    import protesto_arquivo as PA
    bd = banco(con)
    chave = _txt(titulo.get("origem_chave"))
    if titulo.get("remessa_id") and chave.startswith("CRA:"):
        linha = bd.um("SELECT conteudo FROM pt_remessas WHERE id = %s",
                      (titulo["remessa_id"],))
        try:
            posicao = int(chave.rsplit(":", 1)[1])
        except ValueError:
            posicao = 0
        if linha and posicao > 0:
            lido = PA.ler(linha["conteudo"])
            if posicao <= len(lido.titulos):
                return lido.titulos[posicao - 1]
    # O TÍTULO QUE ENTROU PELO PEDIDO DA CENPROT (27/10/2026) não tem
    # remessa nem linha no E-Ofício: o cedente e o sacador estão no teor
    # congelado do pedido.
    import cenprot_pendencias as PEND
    if chave.startswith(PEND.PREFIXO_DA_ORIGEM_DO_PEDIDO):
        teor = PEND.teor_do_pedido(
            bd, chave[len(PEND.PREFIXO_DA_ORIGEM_DO_PEDIDO):])
        if teor is not None:
            return PEND.registro_do_pedido(teor)
    linhas = _linhas_do_acervo(acervo, titulo.get("protocolo"))
    return linhas[0] if linhas else None


def _linhas_do_acervo(acervo: sqlite3.Connection | None, protocolo: Any) -> list[dict]:
    """As linhas de `tbSDT` daquele protocolo, lidas como o registro. Só LÊ.

    O acervo do E-Ofício é um arquivo SQLite à parte, em só leitura: o SQL dele
    continua o do SQLite.
    """
    import protesto_arquivo as PA
    protocolo = _txt(protocolo)
    if acervo is None or not protocolo.isdigit():
        return []
    linhas = acervo.execute(
        "SELECT * FROM tbSDT WHERE intProtocolo = :protocolo ORDER BY intChave",
        {"protocolo": int(protocolo)}).fetchall()
    if not linhas:
        return []
    nomes = [c[0] for c in acervo.execute(
        "SELECT * FROM tbSDT LIMIT 0").description]
    saida = []
    for linha in linhas:
        dados = dict(zip(nomes, linha))
        reg = {c.nome: _txt(dados.get(f"Campo{i:02d}"))
               for i, c in enumerate(PA.TITULO_NA_REMESSA[:30], start=1)}
        reg["devedor_bairro"] = _txt(dados.get("Campo39"))
        saida.append(reg)
    return saida


def _cedente_e_sacador(reg: dict) -> tuple[dict, dict, str]:
    sacador = {"nome": _txt(reg.get("cedente_nome_2")),
               "documento": _so_digitos(reg.get("cedente_documento")),
               "endereco": {"endereco": _txt(reg.get("cedente_endereco")),
                            "complemento": "",
                            "cep": _so_digitos(reg.get("cedente_cep")),
                            "bairro": "",
                            "cidade": _txt(reg.get("cedente_cidade")),
                            "uf": _txt(reg.get("cedente_uf")).upper()}}
    nome_cedente = _txt(reg.get("cedente_nome"))
    if not sacador["nome"] or _mesmo_nome(nome_cedente, sacador["nome"]):
        sacador["nome"] = sacador["nome"] or nome_cedente
        return dict(sacador, nome=nome_cedente), sacador, "G"
    return {"nome": nome_cedente, "endereco": {}}, sacador, "H"


def _endereco_da_serventia(con) -> dict:
    """O endereço do cedente no título H: o CEP e a UF da serventia. Só LÊ.

    SEM ELES A CENPROT RECUSA O ARQUIVO INTEIRO — 30/10/2026. O esquema não
    aceita `<cep />` nem `<uf />` vazios, e o P daquele dia voltou da validação
    por causa de 3 títulos H. O precedente é medido: nos XML reais do E-Ofício,
    em 43 de 43 títulos com cedente diferente do sacador, o cedente vai sem
    documento, com endereço, complemento, bairro e cidade vazios, e com o CEP e
    a UF da serventia. Os dois vêm da configuração, e nunca do código. Sem eles
    o título fica fora, com o motivo, e os outros seguem.
    """
    import serventia as SER
    bd = banco(con)
    config = ({r["key"]: r["value"] for r in bd.ler(
        "SELECT key, value FROM settings WHERE key IN ('serventia_cep', 'ri_uf')")}
        if bd.tem_tabela("settings") else {})
    dados = SER.dados(config)
    cep = _so_digitos(dados.get("serventia_cep"))
    uf = _txt(dados.get("ri_uf")).upper()
    if len(cep) != 8 or len(uf) != 2:
        raise CenprotXmlError(
            "o cedente é diferente do sacador, e o XML leva nele o CEP e a UF da "
            "serventia — informe os dois em Configurações → Serventia")
    return {"endereco": "", "complemento": "", "cep": cep, "bairro": "",
            "cidade": "", "uf": uf}


# ------------------------------------------------------- os apresentantes


def apresentante(con, codigo: Any) -> dict | None:
    return banco(con).um("SELECT * FROM pt_apresentantes WHERE codigo = %s",
                         (_txt(codigo),))


# O APRESENTANTE QUE É UM POR TÍTULO — 28/10/2026.
#
# O «TAB» NÃO É UM BANCO: É O CÓDIGO DOS TÍTULOS QUE CHEGAM PELA GESTÃO DE
# PEDIDOS DA CENPROT, e quem apresenta é quem pediu. Medido nos quatro XML
# reais que o E-Ofício mandou à CENPROT (dois P de 10/08, o P de 31/08 e o D de
# 21/10/2026): 18 títulos TAB e 8 apresentantes TAB diferentes — 8 nomes, 8
# documentos (7 CNPJ e 1 CPF) e os tipos 0, 1 e 4. O bloco do arquivo é por
# apresentante REAL: o P de 31/08 traz 29 blocos, 7 deles
# `<apresentante codigo="TAB">`, e nenhum par código + documento se repete.
#
# POR ISSO O CADASTRO ÚNICO NÃO SERVE: `pt_apresentantes` tem uma linha por
# código, e a do TAB tem um nome só — o título TAB sairia com o apresentante
# de outra pessoa. Para estes códigos o nome, o CNPJ/CPF e o tipo vêm do
# PRÓPRIO TÍTULO (`pt_titulos.apresentante_*`), e sem os três o título fica
# FORA do arquivo com o motivo. Nunca se cai no cadastro.
#
# DE ONDE O E-OFÍCIO OS TIRAVA, medido no acervo em 28/10/2026: do
# `tbCobrador` apontado POR TÍTULO em `tbAvisoProtesto.intCodigoCobrador` (e
# não pelo código da CRA — o cobrador dos TAB tem `strCodigoBanco` vazio).
# Reproduz os 18 TAB dos XML reais em nome, documento e tipo: 18 de 18. O nome
# que a carga gravou no título (`tbSDT.Campo04`) NÃO é o que foi à CENPROT —
# difere em 7 dos 18. `trazer_apresentantes_dos_titulos` faz essa passada.
APRESENTANTES_DO_TITULO = frozenset({"TAB"})


class ApresentanteDoTituloError(CenprotXmlError):
    """Falta ao título TAB o seu próprio apresentante (nome, documento ou
    tipo) — a frase diz qual e onde se informa."""


def _apresentante_do_proprio_titulo(titulo: dict) -> dict:
    import protesto_arquivo as PA
    codigo = _txt(titulo.get("apresentante_codigo"))
    # Número gravado no lugar do nome não é nome (30/10/2026).
    nome = PA.nome_de_apresentante(titulo.get("apresentante_nome"))
    documento = _so_digitos(titulo.get("apresentante_documento"))
    tipo = _txt(titulo.get("apresentante_tipo"))
    faltam = [rotulo for rotulo, ok in (
        ("o nome", bool(nome)),
        ("o CNPJ ou CPF", len(documento) in (11, 14)),
        ("o tipo", tipo.isdigit())) if not ok]
    if faltam:
        erro = ApresentanteDoTituloError(
            f"o apresentante {codigo} é um por título (quem pediu na CENPROT), "
            f"e este título está sem {', '.join(faltam)} dele — traga do "
            f"E-Ofício ou informe nesta tela; o cadastro único {codigo} não "
            f"serve, porque é de outra pessoa")
        # o que o título já tem, para a tela abrir o formulário preenchido
        erro.atual = {"nome": nome, "documento": documento,
                      "tipo_apresentante": tipo}
        raise erro
    return {"codigo": codigo, "nome": nome, "documento": documento,
            "tipo_apresentante": tipo}


def apresentante_do_xml(con, titulo: dict) -> dict:
    """O apresentante com que o título vai ao XML. Só LÊ.

    Nos códigos de `APRESENTANTES_DO_TITULO`, o do próprio título; nos outros,
    o do cadastro pelo código. Recusa (CenprotXmlError) com a frase do que
    falta — nunca sai com o apresentante de outro.
    """
    codigo = _txt(titulo.get("apresentante_codigo"))
    if codigo in APRESENTANTES_DO_TITULO:
        return _apresentante_do_proprio_titulo(titulo)
    apr = apresentante(con, codigo)
    if not apr or not apr.get("documento") or not _txt(apr.get("tipo_apresentante")):
        raise CenprotXmlError(
            f"o apresentante {codigo or '(sem código)'} "
            f"não está cadastrado com CNPJ e tipo — cadastre-o nesta tela")
    return {"codigo": _txt(apr["codigo"]), "nome": _txt(apr["nome"]),
            "documento": _so_digitos(apr["documento"]),
            "tipo_apresentante": _txt(apr["tipo_apresentante"])}


def nomes_do_cadastro_no_lugar_de_numero(con, linhas: list[dict]) -> list[dict]:
    """Nas linhas da tela, troca pelo nome do cadastro o número gravado no lugar
    do nome. Só LÊ, e mexe nas linhas que recebeu.

    O apresentante de `APRESENTANTES_DO_TITULO` não cai no cadastro, que é de
    outra pessoa: fica sem nome, e a tela mostra o código.
    """
    import protesto_arquivo as PA
    trocar = [l for l in linhas if l.get("apresentante_nome")
              and not PA.nome_de_apresentante(l["apresentante_nome"])]
    codigos = sorted({_txt(l.get("apresentante_codigo")) for l in trocar}
                     - set(APRESENTANTES_DO_TITULO) - {""})
    cadastro = ({r["codigo"]: r["nome"] for r in banco(con).ler(
        "SELECT codigo, nome FROM pt_apresentantes WHERE codigo = ANY(%s)",
        (codigos,))} if codigos else {})
    for l in trocar:
        l["apresentante_nome"] = cadastro.get(_txt(l.get("apresentante_codigo")), "")
    return linhas


def gravar_apresentante_do_titulo(con, titulo_id: int, *, nome: Any,
                                  documento: Any, tipo_apresentante: Any) -> dict:
    """Informa o apresentante de UM título TAB (nome, CNPJ/CPF e tipo). ESCREVE.

    É o caminho do título que não veio do E-Ofício — o que nasce do pedido da
    CENPROT traz nome e documento do solicitante, e o TIPO não: o pedido não
    tem campo para ele (medido no `swagger` 2.1.0 da CENPROT em 28/10/2026:
    `dados_solicitante` tem nome, documento, telefones e endereço). O tipo não
    se deduz da pessoa — no acervo o tipo 1 e o tipo 4 aparecem tanto em
    pessoa física quanto em jurídica. Quem sabe, informa.
    """
    bd = banco(con)
    titulo = bd.um("SELECT id, apresentante_codigo FROM pt_titulos WHERE id = %s",
                   (int(titulo_id),))
    if titulo is None:
        raise CenprotXmlError(f"Título {titulo_id} não encontrado.")
    codigo = _txt(titulo["apresentante_codigo"])
    if codigo not in APRESENTANTES_DO_TITULO:
        raise CenprotXmlError(
            f"O apresentante {codigo or '(sem código)'} é do cadastro, e não do "
            f"título — corrija-o no cadastro dos apresentantes.")
    nome, doc, tipo = _txt(nome), _so_digitos(documento), _txt(tipo_apresentante)
    if not nome:
        raise CenprotXmlError("Informe o nome do apresentante.")
    if len(doc) not in (11, 14):
        raise CenprotXmlError(
            "O documento do apresentante tem de ser um CNPJ (14 dígitos) ou um "
            "CPF (11).")
    if not tipo.isdigit():
        raise CenprotXmlError(
            "Informe o tipo do apresentante (o número que o XML da CENPROT usa: "
            "nos títulos TAB desta casa aparecem 0, 1 e 4).")
    bd.escrever(
        """UPDATE pt_titulos SET apresentante_nome=%s, apresentante_documento=%s,
               apresentante_tipo=%s WHERE id=%s""",
        (nome, doc, tipo, int(titulo_id)))
    return {"titulo_id": int(titulo_id), "codigo": codigo}


def trazer_apresentantes_dos_titulos(con, acervo: sqlite3.Connection) -> dict:
    """Traz do E-Ofício o apresentante de cada título TAB que veio de lá. ESCREVE.

    Fonte medida (ver `APRESENTANTES_DO_TITULO`): `tbAvisoProtesto` pela chave
    de origem do título → `intCodigoCobrador` → `tbCobrador` (razão social,
    CNPJ ou CPF, `intTipoApresentante`). 18 de 18 contra os XML reais.

    SÓ PREENCHE O QUE ESTÁ VAZIO, e não sobrescreve quem informou:
      - título SEM documento recebe os três juntos — nome, documento e tipo
        são um par que não se mistura; o nome que a carga gravou
        (`tbSDT.Campo04`) é trocado, e a conta diz quantos;
      - título COM documento igual ao do acervo recebe só o tipo, se faltar;
      - título com documento DIFERENTE do acervo fica como está, e entra na
        conta das divergências — quem decide é quem confere;
      - cobrador com código da CRA próprio (não é TAB no E-Ofício) ou sem
        documento/tipo fica sem fonte — o título continua fora do XML, com
        o motivo, até alguém informar.
    """
    bd = banco(con)
    try:
        cobradores = {
            r[0]: r for r in acervo.execute(
                """SELECT intCodigoCobrador, strRazaoSocial, strCGC, strCIC,
                          intTipoApresentante, strCodigoBanco FROM tbCobrador""")}
    except sqlite3.Error as erro:
        raise CenprotXmlError(
            f"O acervo do sistema antigo não tem o cadastro dos cobradores "
            f"(tbCobrador): {erro}") from erro
    marcas = ", ".join(["%s"] * len(APRESENTANTES_DO_TITULO))
    faltam = bd.ler(
        f"""SELECT id, origem_chave, apresentante_codigo, apresentante_nome,
                   apresentante_documento, apresentante_tipo
              FROM pt_titulos
             WHERE apresentante_codigo IN ({marcas})
               AND origem_chave LIKE 'tbAvisoProtesto:%%'
               AND (TRIM(COALESCE(apresentante_documento, '')) = ''
                    OR TRIM(COALESCE(apresentante_tipo, '')) = '')
             ORDER BY id""", tuple(sorted(APRESENTANTES_DO_TITULO)))
    conta = {"completos": 0, "so_o_tipo": 0, "nome_trocado": 0,
             "divergentes": [], "sem_fonte": []}
    for t in faltam:
        try:
            chave = float(_txt(t["origem_chave"]).split(":", 1)[1])
            linha = acervo.execute(
                "SELECT intCodigoCobrador FROM tbAvisoProtesto WHERE intChave = :c",
                {"c": chave}).fetchone()
        except (ValueError, sqlite3.Error):
            linha = None
        cob = cobradores.get(linha[0]) if linha is not None else None
        codigo_cra = _txt(cob[5]) if cob is not None else ""
        doc = (_so_digitos(cob[2]) or _so_digitos(cob[3])) if cob is not None else ""
        tipo = "" if cob is None or cob[4] is None else str(int(cob[4]))
        nome = _txt(cob[1]) if cob is not None else ""
        if (cob is None or (codigo_cra and codigo_cra != _txt(t["apresentante_codigo"]))
                or len(doc) not in (11, 14) or not tipo or not nome):
            conta["sem_fonte"].append(int(t["id"]))
            continue
        doc_titulo = _so_digitos(t["apresentante_documento"])
        if not doc_titulo:
            # A GUARDA SE REPETE NO UPDATE: quem informou à mão entre a leitura
            # e a gravação não é sobrescrito.
            if bd.escrever(
                    """UPDATE pt_titulos SET apresentante_nome=%s,
                           apresentante_documento=%s, apresentante_tipo=%s
                     WHERE id=%s AND TRIM(COALESCE(apresentante_documento, '')) = ''
                    RETURNING id""", (nome, doc, tipo, int(t["id"]))):
                conta["completos"] += 1
                if not _mesmo_nome(nome, t["apresentante_nome"]):
                    conta["nome_trocado"] += 1
        elif doc_titulo == doc:
            if bd.escrever(
                    """UPDATE pt_titulos SET apresentante_tipo=%s
                     WHERE id=%s AND TRIM(COALESCE(apresentante_tipo, '')) = ''
                    RETURNING id""", (tipo, int(t["id"]))):
                conta["so_o_tipo"] += 1
        else:
            conta["divergentes"].append(int(t["id"]))
    return conta


def apresentantes(con) -> list[dict]:
    return banco(con).ler("SELECT * FROM pt_apresentantes ORDER BY codigo")


def gravar_apresentante(con, *, codigo: Any, nome: Any,
                        documento: Any, tipo_apresentante: Any, agora: str,
                        usuario: str | None = None,
                        endereco: Any = None) -> None:
    """Cadastra ou corrige um apresentante. ESCREVE.

    O ENDEREÇO (LD08, 21/10/2026) é o que o registro e o instrumento do
    protesto levam (Lei 9.492/1997, art. 22, II), e o CNPJ o aviso leva (CN-MA
    art. 923) — o arquivo da CRA não traz nenhum dos dois. Ler é
    `protesto.apresentante_do_titulo`. Quem corrige o cadastro manda a linha
    inteira: endereço vazio apaga o de antes.
    """
    codigo, nome = _txt(codigo), _txt(nome)
    documento, tipo = _so_digitos(documento), _txt(tipo_apresentante)
    if not codigo or not nome:
        raise CenprotXmlError("Informe o código e o nome do apresentante.")
    if len(documento) not in (11, 14):
        raise CenprotXmlError(
            f"O documento do apresentante {codigo} tem de ser um CNPJ (14 "
            f"dígitos) ou um CPF (11).")
    if not tipo.isdigit():
        raise CenprotXmlError(
            f"Informe o tipo do apresentante {codigo} (o número que o XML da "
            f"CENPROT usa: na amostra desta casa aparecem 0, 1, 3 e 4).")
    banco(con).escrever(
        """INSERT INTO pt_apresentantes(codigo, nome, documento,
               tipo_apresentante, endereco, origem, atualizado_em,
               atualizado_por)
           VALUES (%s, %s, %s, %s, %s, 'MANUAL', %s, %s)
           ON CONFLICT(codigo) DO UPDATE SET nome=excluded.nome,
               documento=excluded.documento,
               tipo_apresentante=excluded.tipo_apresentante,
               endereco=excluded.endereco,
               origem='MANUAL', atualizado_em=excluded.atualizado_em,
               atualizado_por=excluded.atualizado_por""",
        (codigo, nome, documento, tipo, _txt(endereco) or None, agora, usuario))


def carregar_apresentantes(con, acervo: sqlite3.Connection,
                           *, agora: str) -> dict:
    """Traz os apresentantes de `tbCobrador`. ESCREVE.

    Só os que têm o código da CRA (`strCodigoBanco`). **O que alguém já
    corrigiu à mão não se sobrescreve**: a correção é mais nova que o acervo.
    """
    bd = banco(con)
    entraram = mantidos = sem_codigo = 0
    for r in acervo.execute(
            """SELECT strCodigoBanco, strRazaoSocial, strCGC, strCIC,
                      intTipoApresentante FROM tbCobrador"""):
        codigo = _txt(r[0])
        if not codigo:
            sem_codigo += 1
            continue
        if bd.um("SELECT 1 AS um FROM pt_apresentantes WHERE codigo = %s",
                 (codigo,)):
            mantidos += 1
            continue
        tipo = r[4]
        # Quem cadastra à mão no meio da carga não derruba a carga: fica o
        # cadastro dele, como se já estivesse lá.
        bd.escrever(
            """INSERT INTO pt_apresentantes(codigo, nome, documento,
                   tipo_apresentante, origem, atualizado_em)
               VALUES (%s, %s, %s, %s, 'EOFICIO', %s)
               ON CONFLICT(codigo) DO NOTHING""",
            (codigo, _txt(r[1]), _so_digitos(r[2]) or _so_digitos(r[3]),
             "" if tipo is None else str(int(tipo)), agora))
        if not bd.linhas_afetadas:
            mantidos += 1
            continue
        entraram += 1
    return {"entraram": entraram, "mantidos": mantidos,
            "sem_codigo": sem_codigo}


# ------------------------------------------------------------ o título


def _intimacao(con, titulo_id: int) -> tuple[bool, bool]:
    """(intimado, edital), pela última intimação lavrada e não cancelada."""
    linha = banco(con).um(
        """SELECT detalhe_json FROM pt_atos WHERE titulo_id = %s AND
               tipo='INTIMACAO' AND cancelado=0 ORDER BY id DESC LIMIT 1""",
        (titulo_id,))
    if not linha:
        return False, False
    modo = _txt(json.loads(linha["detalhe_json"] or "{}").get("modo")).upper()
    return modo == "PESSOAL", modo == "EDITAL"


def _data_de_entrada(con, titulo: dict) -> str:
    linha = banco(con).um(
        """SELECT data_ato FROM pt_atos WHERE titulo_id = %s AND
               tipo='APONTAMENTO' AND cancelado=0 ORDER BY id LIMIT 1""",
        (titulo["id"],))
    if linha and linha["data_ato"]:
        return str(linha["data_ato"])[:10]
    p = _so_digitos(titulo.get("protocolo"))
    if len(p) >= 6:
        return f"20{p[:2]}-{p[2:4]}-{p[4:6]}"
    return ""


def _livro_e_folha(con, ato: dict) -> tuple[str, str]:
    detalhe = json.loads(ato.get("detalhe_json") or "{}")
    livro = ""
    if ato.get("livro_id"):
        r = banco(con).um("SELECT numero FROM nu_livros WHERE id = %s",
                          (ato["livro_id"],))
        livro = _txt(r["numero"]) if r else ""
    livro = livro or _txt(detalhe.get("livro_do_acervo"))
    return _so_digitos(livro), _so_digitos(ato.get("folha"))


def _anuencia(con, titulo_id: int) -> dict:
    """Há anuência registrada para este título? Só LÊ.

    O esquema diz o que o campo é: «aponta se existe anuência registrada no
    cartório para este título». A casa a registra de dois jeitos, e cada um
    tem a sua origem no esquema: a pendência de anuência da CENPROT aprovada
    (2) e o cancelamento lavrado pela hipótese ANUENCIA_CREDOR, à vista da
    carta (3). Sem nenhum dos dois o campo vai falso — nada afirma anuência.
    """
    bd = banco(con)
    for r in bd.ler(
            """SELECT decisao, decidida_em FROM cn_pendencias
                WHERE titulo_id = %s AND especie='ANUENCIA'
                  AND situacao IN ('DECIDIDA','ENVIADA') ORDER BY id DESC""",
            (titulo_id,)):
        try:
            decisao = json.loads(r["decisao"] or "{}")
        except ValueError:
            decisao = {}
        if decisao.get("ic_aprovado") is True:
            return {"flag": True, "origem": "2",
                    "origem_datahora": _txt(r["decidida_em"])[:10]}
    for r in bd.ler(
            """SELECT data_ato, detalhe_json FROM pt_atos WHERE titulo_id = %s
                 AND tipo='CANCELAMENTO' AND cancelado=0 ORDER BY id DESC""",
            (titulo_id,)):
        if json.loads(r["detalhe_json"] or "{}").get("hipotese") == "ANUENCIA_CREDOR":
            return {"flag": True, "origem": "3",
                    "origem_datahora": _txt(r["data_ato"])[:10]}
    return {"flag": False}


def _documento_do_registro(reg: dict) -> str:
    """O CPF ou CNPJ do devedor no registro da CRA, só com os dígitos. Só calcula.
    O tipo vem «001»/«002» no acervo e 1/2 no arquivo lido."""
    import protesto_arquivo as PA
    doc = PA.documento_do_devedor({
        "devedor_documento": reg.get("devedor_documento"),
        "devedor_tipo_de_documento":
            _so_digitos(reg.get("devedor_tipo_de_documento")).lstrip("0")})
    return _so_digitos(next(iter(doc.values())))


def _registro_do_devedor(con, titulo: dict, reg: dict,
                         acervo: sqlite3.Connection | None) -> dict:
    """O registro de onde o devedor do título pode sair. Só LÊ.

    A PRIMEIRA LINHA DO PROTOCOLO É A DE OUTRA PESSOA — 30/10/2026. Na CDA com
    dois devedores, o protocolo tem dois títulos aqui e duas linhas em `tbSDT`,
    e `registro_da_cra` traz a primeira: medido no P daquele dia, os blocos dos
    dois títulos saíram com o devedor do primeiro, que não é devedor do segundo.

    Protocolo com um título e uma linha: o registro mesmo. Com mais: a linha
    que casa com o documento do devedor do título; sem ela, `{}`, e `_devedores`
    usa o de `pt_devedores`. Nunca a primeira linha às cegas.
    """
    bd = banco(con)
    protocolo = _txt(titulo.get("protocolo"))
    if not protocolo:
        return reg
    irmaos = int(bd.valor(
        "SELECT COUNT(*) AS n FROM pt_titulos WHERE protocolo = %s", (protocolo,)))
    linhas = _linhas_do_acervo(acervo, protocolo)
    if irmaos <= 1 and len(linhas) <= 1:
        return reg
    gravados = bd.ler(
        "SELECT documento_numero FROM pt_devedores WHERE titulo_id = %s",
        (titulo["id"],))
    if len(gravados) == 1:
        doc = _so_digitos(gravados[0]["documento_numero"])
        for linha in linhas:
            if doc and _documento_do_registro(linha) == doc:
                return linha
    return {}


def _devedores(con, titulo_id: int, reg: dict,
               intimado: bool, edital: bool) -> list[dict]:
    gravados = banco(con).ler(
        "SELECT * FROM pt_devedores WHERE titulo_id = %s ORDER BY id",
        (titulo_id,))
    if len(gravados) == 1 and _txt(reg.get("devedor_nome")):
        # Um devedor só: vai o do arquivo, como o E-Ofício mandava. O
        # documento tem 14 posições também para CPF, e é o TIPO que diz quantos
        # dígitos valem — a regra mora em `protesto_arquivo` (no acervo o tipo
        # vem «001»/«002», e no arquivo lido vem 1/2).
        import protesto_arquivo as PA
        doc = PA.documento_do_devedor({
            "devedor_documento": reg.get("devedor_documento"),
            "devedor_tipo_de_documento":
                _so_digitos(reg.get("devedor_tipo_de_documento")).lstrip("0")})
        gravados = [{"nome": reg.get("devedor_nome"),
                     "documento_numero": next(iter(doc.values())),
                     "endereco": reg.get("devedor_endereco"),
                     "bairro": reg.get("devedor_bairro"),
                     "cep": reg.get("devedor_cep"),
                     "cidade": reg.get("devedor_cidade"),
                     "uf": reg.get("devedor_uf")}]
    # O MOTIVO DO EDITAL vai quando houve edital — texto livre de até 200
    # caracteres no esquema. O E-Ofício o mandava vazio; o oficial pediu que
    # fosse (15/10/2026). A regra de onde ele mora é a do edital eletrônico.
    motivo = ""
    if edital:
        import protesto_cenprot as PCEN
        motivo = PCEN._motivo_do_edital(con, titulo_id)[:200]
    return [{"nome": _txt(d["nome"]),
             "documento": _so_digitos(d["documento_numero"]),
             "intimado": intimado, "edital": edital, "edital_motivo": motivo,
             "endereco": {"endereco": _txt(d["endereco"]), "complemento": "",
                          "cep": _so_digitos(d["cep"]),
                          "bairro": _txt(d["bairro"]),
                          "cidade": _txt(d["cidade"]),
                          "uf": _txt(d["uf"]).upper()}}
            for d in gravados]


def _data_da_ocorrencia(ato: dict) -> str:
    """A data da ocorrência no XML. Só calcula.

    NO PAGAMENTO, A DATA É A DO CRÉDITO quando o ato a guarda
    (`detalhe_json.data_do_pagamento`, ordem do oficial de 29/10/2026): o PIX
    que entrou em 16/10 e foi lançado em 21/10 foi pago em 16/10. Nos outros
    atos, e no pagamento que não a guarda, a do ato.
    """
    if ato.get("tipo") == "PAGAMENTO":
        try:
            detalhe = json.loads(ato.get("detalhe_json") or "{}") or {}
        except (TypeError, ValueError):
            detalhe = {}
        pago_em = _txt(detalhe.get("data_do_pagamento"))[:10]
        if pago_em:
            return pago_em
    return _txt(ato.get("data_ato"))[:10]


def montar_titulo(con, ato_id: int, *,
                  acervo: sqlite3.Connection | None = None,
                  com_instrumento: bool = True) -> dict:
    """O título do XML para um ato lavrado, e o apresentante dele. Só LÊ.

    Recusa (CenprotXmlError) com a frase do que falta, em vez de mandar à
    Central um título pela metade.
    """
    import protesto_instrumento as PI
    bd = banco(con)
    ato = bd.um("SELECT * FROM pt_atos WHERE id = %s", (ato_id,))
    if ato is None:
        raise CenprotXmlError(f"Ato {ato_id} não encontrado.")
    letra = LETRA_DO_ATO.get(ato["tipo"])
    if letra is None:
        raise CenprotXmlError(f"O ato {ato['tipo']} não vai ao XML da CENPROT.")
    titulo = dict(bd.um("SELECT * FROM pt_titulos WHERE id = %s",
                        (ato["titulo_id"],)))
    chave = _so_digitos(titulo.get("chave_cenprot"))
    if len(chave) != 23:
        raise CenprotXmlError(
            "o título não tem a chave do CENPROT. O sistema a calcula só ao "
            "apontar título vindo da CRA, e para isso precisa do IBGE e do "
            "código CRA no quadro «Chave da CENPROT», em Administrativo → "
            "Configuração → Configurações; fora disso, ela vem do XML que a "
            "Central devolve (tela «Chave do CENPROT»)")
    # O TAB vem do próprio título; os outros, do cadastro pelo código.
    apr = apresentante_do_xml(bd, titulo)
    reg = registro_da_cra(bd, titulo, acervo)
    if reg is None:
        raise CenprotXmlError(
            "o registro da CRA deste título não está no sistema nem no acervo "
            "— sem ele não se sabe quem é o cedente e quem é o sacador")
    cedente, sacador, endosso = _cedente_e_sacador(reg)
    if endosso == "H":
        cedente["endereco"] = _endereco_da_serventia(bd)
    reg_do_devedor = _registro_do_devedor(bd, titulo, reg, acervo)
    intimado, edital = _intimacao(bd, titulo["id"])
    entrada = _data_de_entrada(bd, titulo)
    emissao = _txt(titulo.get("data_emissao"))[:10]
    # O VENCIMENTO É OBRIGATÓRIO NO LAYOUT (02/12/2026, PR006): a Central
    # recusou o P-20261202-01 inteiro — «Element "data_vencimento": "" is not
    # a valid value of the atomic type "data"». A CDA da CRA chega sem
    # vencimento (é à vista). O E-Ofício a mandava com o vencimento IGUAL à
    # emissão: assim estão as CDAs do acervo, nenhuma com o vencimento vazio.
    # Só no XML: o título no banco continua sem vencimento.
    vencimento = _txt(titulo.get("data_vencimento"))[:10] or emissao
    if not vencimento:
        raise CenprotXmlError(
            "o título não tem vencimento nem data de emissão, e o layout da "
            "CENPROT exige o vencimento")
    t = {"id": chave, "cedente": cedente, "sacador": sacador,
         "nosso_numero": _txt(titulo.get("nosso_numero")),
         "especie": _txt(titulo.get("especie")),
         "numero_titulo": _txt(titulo.get("numero_titulo")),
         "data_emissao": emissao,
         "data_vencimento": vencimento,
         "tipo_moeda": (_so_digitos(titulo.get("tipo_moeda")) or "1").zfill(3),
         "valor": valor(titulo.get("valor_centavos")),
         "saldo": valor(titulo.get("saldo_centavos")),
         "praca_protesto": _txt(titulo.get("praca_protesto")),
         "endosso": endosso,
         "tipo_endosso": (_txt(titulo.get("tipo_endosso")).upper()
                          if _txt(titulo.get("tipo_endosso")).upper() in ("M", "T")
                          else "S"),
         "aceite": ("A" if (_txt(titulo.get("aceite"))
                            or _txt(reg.get("aceite"))).upper() == "A" else "N"),
         "devedores": _devedores(bd, titulo["id"], reg_do_devedor, intimado,
                                 edital),
         "data_apresentacao": entrada,
         "protocolo": _txt(titulo.get("protocolo")),
         "data_protocolo": entrada,
         "ocorrencia": OCORRENCIA_DO_ATO[ato["tipo"]],
         "data_ocorrencia": _data_da_ocorrencia(ato),
         "tipo_protesto": _txt(titulo.get("tipo_protesto")).upper() or "C",
         "acervo_herdado": False,
         "anuencia": _anuencia(bd, titulo["id"])}
    if not t["devedores"]:
        raise CenprotXmlError("o título não tem devedor gravado")
    # O devedor de `pt_devedores` pode estar sem CEP ou UF, e a CENPROT recusa o
    # arquivo inteiro por um `<cep />` vazio: este espera, e os outros seguem.
    if not reg_do_devedor and not all(
            d["endereco"]["cep"] and d["endereco"]["uf"] for d in t["devedores"]):
        raise CenprotXmlError(
            "o devedor deste título está sem CEP ou UF na ficha — corrija a ficha")
    if letra == "P":
        livro, folha = _livro_e_folha(bd, ato)
        if not livro or not folha:
            raise CenprotXmlError("o protesto não tem livro e folha gravados")
        motivo = _txt(titulo.get("motivo_protesto"))
        if not motivo:
            raise CenprotXmlError("o título não tem o motivo do protesto")
        t.update(motivo_protesto=motivo, tipo_livro=LIVRO_DO_PROTESTO,
                 num_livro=livro, num_folha=folha)
        if com_instrumento:
            p7s = PI.assinado_do_titulo(bd, titulo["id"])
            if not p7s:
                # NÃO EMITIDO NÃO É SEM ASSINATURA (pt580u, 04/11/2026): o
                # balcão precisa saber o que fazer, e `falta` vai junto para a
                # tela agrupar. Nada aqui emite nem assina.
                falta = PI.falta_do_titulo(bd, titulo["id"]) or PI.FALTA_ASSINAR
                if falta == PI.FALTA_EMITIR:
                    erro = CenprotXmlError(
                        "o instrumento do protesto ainda não foi emitido — "
                        "emita-o e assine com o A3 na tela dos instrumentos")
                else:
                    erro = CenprotXmlError(
                        "o instrumento do protesto foi emitido, mas ainda não "
                        "foi assinado com o A3 — assine-o na tela dos "
                        "instrumentos")
                erro.falta = falta
                raise erro
            t["instrumento"] = p7s
    else:
        t.update(num_livro="0", num_folha="0")
        if ato["tipo"] == "CANCELAMENTO":
            t["data_averbacao"] = t["data_ocorrencia"]
    return {"letra": letra, "titulo": t, "apresentante": apr}


# ------------------------------------------------- o que falta mandar


def sql_sem_o_pago_da_liquidacao(con) -> str:
    """O pedaço do SQL que tira da fila do D o pagamento de CORREÇÃO do título
    liquidado no portal. Só monta o SQL; o ato é `a`. Lê se a tabela existe.

    A CENPROT JÁ O TEM COMO PAGO — 30/10/2026, caso 350574/1. O título foi
    liquidado no portal e, depois, corrigido aqui com um pagamento de
    `origem='CORRECAO'`. Na Central ele já está pago, e o oficial mandou não
    reenviar. Liquidação anulada não conta: o ato volta à fila.
    """
    if not banco(con).tem_tabela("cn_liquidacoes_portal"):
        return ""
    return """AND NOT (a.tipo = 'PAGAMENTO' AND COALESCE(a.origem, '') = 'CORRECAO'
                       AND EXISTS (SELECT 1 FROM cn_liquidacoes_portal l
                                    WHERE l.titulo_id = a.titulo_id
                                      AND l.anulada_em IS NULL))"""


def _no_que_o_par_diverge(grupo: list[dict]) -> list[str]:
    """No que os atos com a mesma chave divergem. Vazio: fundem. Só calcula."""
    um = grupo[0]
    saida = []
    for rotulo, valor in (
            ("a data", lambda i: i["titulo"].get("data_ocorrencia")),
            ("a ocorrência", lambda i: i["titulo"].get("ocorrencia")),
            ("o livro", lambda i: i["titulo"].get("num_livro")),
            ("a folha", lambda i: i["titulo"].get("num_folha")),
            # Os dados do TÍTULO: divergindo, não é o mesmo título.
            ("o valor", lambda i: str(i["titulo"].get("valor"))),
            ("o saldo", lambda i: str(i["titulo"].get("saldo"))),
            ("o vencimento", lambda i: i["titulo"].get("data_vencimento")),
            ("o credor", lambda i: (
                (i["titulo"].get("cedente") or {}).get("nome"),
                (i["titulo"].get("cedente") or {}).get("documento"))),
            ("o número", lambda i: i["titulo"].get("numero_titulo")),
            ("a espécie", lambda i: i["titulo"].get("especie")),
            # O INSTRUMENTO NÃO ENTRA (04/11/2026): cada devedor tem o seu ato e
            # o seu instrumento assinado, e os bytes sempre divergem. O layout
            # leva UM `instrumento_eletronico` por `<titulo>` (ver `_titulo`):
            # vai o do primeiro ato, e cada ato já precisa do seu assinado
            # para estar aqui (sem ele, espera e segura o par).
            ("o apresentante", lambda i: _chave_do_bloco(i["apresentante"]))):
        if any(valor(i) != valor(um) for i in grupo[1:]):
            saida.append(rotulo)
    if len({i["titulo_id"] for i in grupo}) < len(grupo):
        saida.append("o título (dois atos do mesmo título)")
    return saida


def _uma_chave_um_titulo(entram: list[dict], fora: list[dict]) -> dict:
    """Um arquivo não leva dois títulos com a mesma chave. Só calcula.

    A CENPROT RECUSA O ARQUIVO INTEIRO — 30/10/2026: «Existem 2 títulos com a
    mesma chave única». É a CDA com dois devedores, que aqui são dois títulos
    com o mesmo protocolo. O E-Ofício mandava esse caso como UM `<titulo>` com
    `<devedores total="2">` (4 casos no P de 31/08/2026), cada devedor com o
    seu `intimado` e o seu `edital`.

      - mesma data, ocorrência, livro, folha e os dados do título (valor, saldo,
        vencimento, credor, número, espécie): funde num título só, com o
        instrumento do primeiro ato (o layout leva um por título);
      - divergem em algum: o par fica esperando, com o motivo, e os outros
        seguem. Como mandar esse par é decisão do oficial, e aqui não se inventa;
      - um deles já esperando por outro motivo: o outro espera com ele, porque
        sair sozinho seria mandar o título com um devedor a menos.

    O título fundido leva `atos_ids`: `gerar` marca todos.
    """
    por_chave: dict[str, list[dict]] = {}
    for item in entram:
        por_chave.setdefault(item["titulo"]["id"], []).append(item)
    esperando: dict[str, list[dict]] = {}
    for item in fora:
        if len(item.get("chave") or "") == 23:
            esperando.setdefault(item["chave"], []).append(item)

    def _fora(item: dict, motivo: str) -> dict:
        return {"ato_id": item["ato_id"], "tipo": item["tipo"],
                "data_ato": item["data_ato"], "titulo_id": item["titulo_id"],
                "protocolo": item["protocolo"], "chave": item["titulo"]["id"],
                "motivo": motivo}

    saem, novos_fora = [], []
    for chave, grupo in por_chave.items():
        atos = ", ".join(str(i["ato_id"]) for i in grupo)
        if chave in esperando:
            outros = ", ".join(str(i["ato_id"]) for i in esperando[chave])
            novos_fora.extend(_fora(i, (
                f"a chave {chave} é de um título só, com o ato {outros} — que "
                f"ainda espera o que falta; os dois vão juntos")) for i in grupo)
        elif len(grupo) == 1:
            saem.append(grupo[0])
        else:
            diverge = _no_que_o_par_diverge(grupo)
            if diverge:
                novos_fora.extend(_fora(i, (
                    f"os atos {atos} têm a mesma chave {chave}, e o arquivo não "
                    f"leva dois títulos com a mesma chave; eles divergem em "
                    f"{', '.join(diverge)}, e como mandar este par é decisão do "
                    f"oficial")) for i in grupo)
            else:
                titulo = dict(grupo[0]["titulo"])
                titulo["devedores"] = [d for i in grupo
                                       for d in i["titulo"]["devedores"]]
                saem.append(dict(grupo[0], titulo=titulo,
                                 atos_ids=[i["ato_id"] for i in grupo]))
    return {"entram": saem, "fora": fora + novos_fora}


def pendentes(con, letra: str, *,
              acervo: sqlite3.Connection | None = None) -> dict:
    """Os atos lavrados POR ESTE SISTEMA que a Central ainda não recebeu. Só LÊ.

    O que veio do E-Ofício não entra aqui: a regra é que ele já o mandou, e o
    que se provou que não foi sai pela lista conferida do oficial
    (`protesto_cenprot_acervo`). Devolve `entram` (prontos) e `fora` (com o
    motivo de cada um) — o que não entra aparece, e não some.
    """
    if letra not in ATOS_DA_LETRA:
        raise CenprotXmlError(f"Letra de arquivo desconhecida: {letra!r}.")
    bd = banco(con)
    marcas = ", ".join(["%s"] * len(ATOS_DA_LETRA[letra]))
    sem_liquidacao = sql_sem_o_pago_da_liquidacao(bd)
    atos = bd.ler(
        f"""SELECT a.id, a.tipo, a.data_ato, t.id AS titulo_id, t.protocolo,
                   t.apresentante_codigo, t.chave_cenprot
              FROM pt_atos a JOIN pt_titulos t ON t.id = a.titulo_id
             WHERE a.tipo IN ({marcas}) AND a.cancelado = 0
               AND a.cenprot_xml_id IS NULL
               AND COALESCE(a.origem, '') <> 'EOFICIO'
               {sem_liquidacao}
             ORDER BY a.data_ato, a.id""", ATOS_DA_LETRA[letra])
    return montar_lista(bd, atos, acervo=acervo)


def montar_lista(con, atos: list[dict], *,
                 acervo: sqlite3.Connection | None = None) -> dict:
    """Monta o título de cada ato e separa `entram` de `fora`. Só LÊ.

    Cada ato traz `id`, `tipo`, `data_ato`, `titulo_id`, `protocolo` e
    `chave_cenprot`. Quem escolhe os atos é quem chama."""
    bd = banco(con)
    entram, fora = [], []
    # O BLOCO DO ARQUIVO É POR APRESENTANTE REAL — código + documento (ver
    # `APRESENTANTES_DO_TITULO`). Dois títulos com o mesmo documento e nome ou
    # tipo diferentes não cabem no mesmo bloco: o segundo espera, com o motivo,
    # em vez de sair com o nome ou o tipo do primeiro.
    blocos: dict[tuple[str, str], dict] = {}
    for a in atos:
        base = {"ato_id": a["id"], "tipo": a["tipo"], "data_ato": a["data_ato"],
                "titulo_id": a["titulo_id"], "protocolo": a["protocolo"],
                "chave": _so_digitos(a["chave_cenprot"])}
        try:
            item = dict(base, **montar_titulo(bd, a["id"], acervo=acervo))
        except ApresentanteDoTituloError as erro:
            fora.append(dict(base, motivo=str(erro), apresentante_do_titulo=True,
                             apresentante_atual=getattr(erro, "atual", {})))
            continue
        except CenprotXmlError as erro:
            fora.append(dict(base, motivo=str(erro),
                             falta=getattr(erro, "falta", None)))
            continue
        apr = item["apresentante"]
        primeiro = blocos.setdefault(_chave_do_bloco(apr), apr)
        if (not _mesmo_nome(primeiro["nome"], apr["nome"])
                or primeiro["tipo_apresentante"] != apr["tipo_apresentante"]):
            fora.append(dict(
                base, apresentante_do_titulo=apr["codigo"] in APRESENTANTES_DO_TITULO,
                apresentante_atual=apr,
                motivo=(f"o apresentante {apr['codigo']} deste título tem o mesmo "
                        f"documento de outro título do arquivo, com nome ou tipo "
                        f"diferente — confira os dois; um bloco do XML é um "
                        f"apresentante só")))
            continue
        entram.append(item)
    return _uma_chave_um_titulo(entram, fora)


def _chave_do_bloco(apr: dict) -> tuple[str, str]:
    return (_txt(apr["codigo"]), _so_digitos(apr["documento"]))


def gerar(con, letra: str, *, uf: str, comarca: str,
          cartorio: str, dia: str, agora: str, usuario: str | None = None,
          acervo: sqlite3.Connection | None = None) -> dict:
    """Escreve o arquivo do dia com o que está pronto, guarda e marca. ESCREVE.

    Cada ato que entra ganha `cenprot_xml_id` na MESMA transação em que o
    arquivo é guardado: o que foi para um arquivo não entra no seguinte.
    """
    bd = banco(con)
    # A TRAVA VEM ANTES DA LISTA: duas gerações da mesma letra ao mesmo tempo
    # leriam os mesmos atos pendentes, e o segundo arquivo levaria de novo o
    # que o primeiro já levou.
    bd.travar("pt_cenprot_xml.sequencial")
    lista = pendentes(bd, letra, acervo=acervo)
    if not lista["entram"]:
        raise CenprotXmlError(
            "Não há ato pronto para este arquivo"
            + (f" — {len(lista['fora'])} esperam o que falta (veja a lista)."
               if lista["fora"] else "."))
    return guardar_arquivo(bd, letra, lista, uf=uf, comarca=comarca,
                           cartorio=cartorio, dia=dia, agora=agora,
                           usuario=usuario)


def guardar_arquivo(con, letra: str, lista: dict, *, uf: str, comarca: str,
                    cartorio: str, dia: str, agora: str,
                    usuario: str | None = None) -> dict:
    """Escreve o arquivo com a lista já montada, guarda e marca. ESCREVE.

    Quem chama já pegou a trava `pt_cenprot_xml.sequencial` ANTES de montar a
    lista, na mesma transação."""
    bd = banco(con)
    # Um bloco por apresentante REAL (código + documento), como o E-Ofício
    # fazia — o TAB sai em tantos blocos quantos forem os solicitantes.
    grupos: dict[tuple[str, str], dict] = {}
    for item in lista["entram"]:
        a = item["apresentante"]
        grupos.setdefault(_chave_do_bloco(a), dict(a, titulos=[]))["titulos"].append(
            item["titulo"])
    sequencial = 1 + int(bd.valor(
        "SELECT COUNT(*) AS n FROM pt_cenprot_xml WHERE letra = %s AND dia = %s",
        (letra, dia)))
    nome = nome_do_arquivo(uf=uf, comarca=comarca, cartorio=cartorio,
                           letra=letra, dia=dia, sequencial=sequencial)
    conteudo = escrever(letra=letra, uf=uf, comarca=comarca, cartorio=cartorio,
                        apresentantes=list(grupos.values()))
    import hashlib
    xml_id = int(bd.escrever(
        """INSERT INTO pt_cenprot_xml(letra, dia, sequencial, nome_arquivo,
               conteudo, sha256, titulos, gerado_em, gerado_por)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (letra, dia, sequencial, nome, conteudo,
         hashlib.sha256(conteudo).hexdigest(), len(lista["entram"]), agora,
         usuario))[0]["id"])
    # O título fundido (`_uma_chave_um_titulo`) leva mais de um ato.
    bd.escrever("UPDATE pt_atos SET cenprot_xml_id = %s WHERE id = ANY(%s)",
                (xml_id, [ato for i in lista["entram"]
                          for ato in (i.get("atos_ids") or [i["ato_id"]])]))
    return {"id": xml_id, "nome": nome, "titulos": len(lista["entram"]),
            "fora": lista["fora"]}


def arquivos(con, limite: int = 60) -> list[dict]:
    return banco(con).ler(
        """SELECT id, letra, dia, sequencial, nome_arquivo, sha256, titulos,
                  gerado_em, gerado_por, envio_afirmado_em,
                  envio_afirmado_por, envio_afirmacao, recusado_em,
                  recusado_por, recusado_motivo, atos_devolvidos
             FROM pt_cenprot_xml
            ORDER BY id DESC LIMIT %s""", (int(limite),))


def arquivo(con, xml_id: int) -> dict | None:
    return banco(con).um("SELECT * FROM pt_cenprot_xml WHERE id = %s",
                         (int(xml_id),))


# --------------------------------- o comprovante da subida no portal
#
# DECISAO DO OFICIAL, 29/10/2026: «comprovante da subida do XML P/D na
# CENPROT». O arquivo se gera aqui e sobe pelo portal (a API da CENPROT nao tem
# caminho para ele), e ate esta data a subida nao deixava prova nenhuma no
# sistema. Agora cada arquivo gerado recebe o seu comprovante — a tela do
# portal salva em PDF ou imagem —, na forma do comprovante do envio do edital
# (`protesto_aviso.ENTIDADE_DO_ENVIO_DO_EDITAL`): uma linha em `attachments`
# com entidade propria. Sem comprovante, o roteiro cobra; vencer sem ele so
# por afirmacao expressa, gravada na propria linha do arquivo.
ENTIDADE_DO_ENVIO_DO_XML = "PT_CENPROT_XML_ENVIO"
REGRA_DO_XML_SEM_COMPROVANTE = "XML_CENPROT_SEM_COMPROVANTE"


def comprovantes(con, xml_id: int) -> list[dict]:
    """Os comprovantes da subida daquele arquivo. Só LÊ."""
    return [dict(r) for r in banco(con).ler(
        """SELECT id, original_name, size_bytes, uploaded_at
             FROM attachments WHERE entity_type = %s AND entity_id = %s
            ORDER BY id""", (ENTIDADE_DO_ENVIO_DO_XML, int(xml_id)))]


def guardar_comprovante_do_envio(con, xml_id: int, *, nome: Any,
                                 conteudo: bytes, pasta_de_arquivos: Any,
                                 agora: str,
                                 usuario_id: int | None = None) -> dict:
    """Anexa ao arquivo gerado o comprovante da subida no portal. ESCREVE, e
    grava o arquivo em disco.

    A mesma régua do comprovante do edital: PDF, PNG ou JPG de verdade (os
    primeiros bytes conferidos), até o mesmo teto, e o mesmo arquivo não entra
    duas vezes no mesmo XML.
    """
    import hashlib
    from pathlib import Path
    from protesto_aviso import (ASSINATURA_DO_COMPROVANTE,
                                LIMITE_DO_COMPROVANTE)
    bd = banco(con)
    xml = bd.um("""SELECT id, nome_arquivo, recusado_em FROM pt_cenprot_xml
                    WHERE id = %s""", (int(xml_id),))
    if not xml:
        raise CenprotXmlError(f"O arquivo #{xml_id} não existe.")
    if xml.get("recusado_em"):
        raise CenprotXmlError(
            f"«{xml['nome_arquivo']}» está marcado como recusado pela CENPROT, "
            f"e arquivo recusado não tem comprovante de subida.")
    nome_limpo = Path(str(nome or "")).name.strip()
    ext = Path(nome_limpo).suffix.lower()
    if ext not in ASSINATURA_DO_COMPROVANTE:
        raise CenprotXmlError(
            "O comprovante tem de ser PDF, PNG ou JPG — a tela do portal da "
            "CENPROT salva em PDF, ou uma captura dela.")
    conteudo = bytes(conteudo or b"")
    if not conteudo:
        raise CenprotXmlError("O arquivo do comprovante está vazio.")
    if len(conteudo) > LIMITE_DO_COMPROVANTE:
        raise CenprotXmlError(
            f"O comprovante passa de {LIMITE_DO_COMPROVANTE // 1024 // 1024} MB.")
    if not conteudo.startswith(ASSINATURA_DO_COMPROVANTE[ext]):
        raise CenprotXmlError(
            f"O arquivo diz ser {ext} e não é — o conteúdo não começa como um "
            f"{ext[1:].upper()}. Salve de novo e anexe.")
    sha = hashlib.sha256(conteudo).hexdigest()
    if bd.um("""SELECT 1 AS um FROM attachments
                 WHERE entity_type = %s AND entity_id = %s AND sha256 = %s""",
             (ENTIDADE_DO_ENVIO_DO_XML, int(xml_id), sha)):
        raise CenprotXmlError(
            f"Este arquivo já está anexado a «{xml['nome_arquivo']}».")
    # O NOME EM DISCO NAO LEVA NADA DO QUE VEIO DE FORA (CodeQL
    # py/path-injection, 29/10/2026): a extensao sai do CONTEUDO ja conferido
    # — a assinatura dos primeiros bytes —, e nao do nome que o navegador
    # mandou. O nome original fica so na coluna `original_name`.
    if conteudo.startswith(b"%PDF"):
        no_disco = ".pdf"
    elif conteudo.startswith(b"\x89PNG"):
        no_disco = ".png"
    else:
        no_disco = ".jpg"
    destino = Path(pasta_de_arquivos) / "Protesto" / "CenprotXml" / "Comprovantes"
    destino.mkdir(parents=True, exist_ok=True)
    n = 1
    arquivo_em_disco = destino / f"envio-xml-{int(xml_id)}-{n}{no_disco}"
    while arquivo_em_disco.exists():
        n += 1
        arquivo_em_disco = destino / f"envio-xml-{int(xml_id)}-{n}{no_disco}"
    arquivo_em_disco.write_bytes(conteudo)
    novo = bd.escrever(
        """INSERT INTO attachments(entity_type, entity_id, original_name,
               stored_name, stored_path, sha256, size_bytes, description,
               uploaded_by, uploaded_at)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (ENTIDADE_DO_ENVIO_DO_XML, int(xml_id),
         nome_limpo or arquivo_em_disco.name, arquivo_em_disco.name,
         str(arquivo_em_disco), sha, len(conteudo),
         f"Comprovante da subida de {xml['nome_arquivo']} no portal da CENPROT",
         usuario_id, agora))
    return {"xml_id": int(xml_id), "anexo_id": int(novo[0]["id"]),
            "nome": arquivo_em_disco.name,
            "nome_arquivo": xml["nome_arquivo"]}


def afirmar_envio_sem_comprovante(con, xml_id: int, *, afirmacao: str,
                                  agora: str, usuario: str | None) -> dict:
    """Grava na linha do arquivo a afirmação de que ele subiu sem comprovante.
    ESCREVE. O texto já vem validado pelo contrato
    (`afirmacoes_expressas.validar`); a rota grava a auditoria depois.
    """
    bd = banco(con)
    xml = bd.um("""SELECT id, nome_arquivo, envio_afirmado_em, recusado_em
                     FROM pt_cenprot_xml WHERE id = %s""", (int(xml_id),))
    if not xml:
        raise CenprotXmlError(f"O arquivo #{xml_id} não existe.")
    if xml.get("recusado_em"):
        raise CenprotXmlError(
            f"«{xml['nome_arquivo']}» está marcado como recusado pela CENPROT: "
            f"não há subida a afirmar.")
    if xml.get("envio_afirmado_em"):
        raise CenprotXmlError(
            f"A subida de «{xml['nome_arquivo']}» já foi afirmada em "
            f"{str(xml['envio_afirmado_em'])[:16]}.")
    bd.escrever(
        """UPDATE pt_cenprot_xml SET envio_afirmado_em = %s,
                  envio_afirmado_por = %s, envio_afirmacao = %s
            WHERE id = %s""", (agora, usuario, afirmacao, int(xml_id)))
    return {"xml_id": int(xml_id), "nome_arquivo": xml["nome_arquivo"]}


# ---------------------------------- os atos que voltam à fila
#
# `gerar` amarra os atos ao arquivo. Até 30/10/2026 não havia saída: arquivo que
# a CENPROT recusou deixava os atos presos, e eles nunca mais entravam noutro.
# São duas ações, no espírito do `devolver-atos` do retorno: o arquivo INTEIRO
# recusado, e os atos ESCOLHIDOS de um arquivo que subiu sem eles. Nas duas o
# conteúdo guardado não muda: ele é a prova do que foi gerado.
MINIMO_DO_MOTIVO_DA_DEVOLUCAO = 10


def _motivo_da_devolucao(motivo: Any) -> str:
    texto = _txt(motivo)
    if len(texto) < MINIMO_DO_MOTIVO_DA_DEVOLUCAO:
        raise CenprotXmlError(
            f"Escreva o motivo, com pelo menos {MINIMO_DO_MOTIVO_DA_DEVOLUCAO} "
            f"caracteres: ele vai para a auditoria.")
    return texto


def atos_do_arquivo(con, xml_id: int) -> list[dict]:
    """Os atos ainda ligados ao arquivo, para a tela escolher. Só LÊ."""
    return [dict(r) for r in banco(con).ler(
        """SELECT a.id, a.tipo, a.titulo_id, t.protocolo, t.numero_titulo
             FROM pt_atos a JOIN pt_titulos t ON t.id = a.titulo_id
            WHERE a.cenprot_xml_id = %s ORDER BY a.id""", (int(xml_id),))]


def devolucoes_do_arquivo(arquivo_lido: dict) -> list[dict]:
    """As devoluções parciais guardadas na linha do arquivo. Só calcula."""
    try:
        return json.loads(arquivo_lido.get("atos_devolvidos") or "[]") or []
    except (TypeError, ValueError):
        return []


def recusar_arquivo(con, xml_id: int, *, motivo: Any, agora: str,
                    usuario: str | None) -> dict:
    """A CENPROT recusou o arquivo: os atos dele voltam à fila. ESCREVE.

    O arquivo fica gravado como foi, marcado como recusado, e não cobra mais
    comprovante. Só vale para arquivo SEM comprovante: com ele, a prova diz que
    a Central recebeu. O sequencial conta o recusado, e o arquivo novo do dia
    não repete o nome do que voltou.
    """
    bd = banco(con)
    # A MESMA TRAVA DE `gerar`: soltar atos muda o que um `gerar` estaria lendo.
    bd.travar("pt_cenprot_xml.sequencial")
    texto = _motivo_da_devolucao(motivo)
    xml = bd.um("""SELECT id, nome_arquivo, recusado_em FROM pt_cenprot_xml
                    WHERE id = %s""", (int(xml_id),))
    if not xml:
        raise CenprotXmlError(f"O arquivo #{xml_id} não existe.")
    if xml.get("recusado_em"):
        raise CenprotXmlError(
            f"«{xml['nome_arquivo']}» já está marcado como recusado, desde "
            f"{str(xml['recusado_em'])[:16]}.")
    if comprovantes(bd, xml_id):
        raise CenprotXmlError(
            f"«{xml['nome_arquivo']}» tem comprovante da subida anexado, e por "
            f"isso não se marca como recusado. Se ele subiu sem alguns atos, "
            f"devolva só esses.")
    ids = [a["id"] for a in atos_do_arquivo(bd, xml_id)]
    bd.escrever(
        """UPDATE pt_cenprot_xml SET recusado_em = %s, recusado_por = %s,
                  recusado_motivo = %s WHERE id = %s""",
        (agora, usuario, texto, int(xml_id)))
    bd.escrever("UPDATE pt_atos SET cenprot_xml_id = NULL WHERE cenprot_xml_id = %s",
                (int(xml_id),))
    return {"xml_id": int(xml_id), "nome_arquivo": xml["nome_arquivo"],
            "atos": ids, "motivo": texto}


def devolver_atos_escolhidos(con, xml_id: int, ato_ids: Any, *, motivo: Any,
                             agora: str, usuario: str | None) -> dict:
    """O arquivo subiu sem estes atos: só eles voltam à fila. ESCREVE.

    Pedido de 30/10/2026: o arquivo subiu corrigido à mão, sem dois dos 19 atos.
    Os outros continuam ligados a ele. Vale com ou sem comprovante, que o
    comprovante é o da versão que subiu. Devolver TODOS não cabe aqui: arquivo
    sem ato nenhum não subiu, e o caminho é a recusa. A devolução fica na linha
    do arquivo, além da auditoria.
    """
    bd = banco(con)
    bd.travar("pt_cenprot_xml.sequencial")
    texto = _motivo_da_devolucao(motivo)
    xml = bd.um("""SELECT id, nome_arquivo, recusado_em, atos_devolvidos
                     FROM pt_cenprot_xml WHERE id = %s""", (int(xml_id),))
    if not xml:
        raise CenprotXmlError(f"O arquivo #{xml_id} não existe.")
    if xml.get("recusado_em"):
        raise CenprotXmlError(
            f"«{xml['nome_arquivo']}» foi recusado, e os atos dele já voltaram.")
    escolhidos = sorted({int(x) for x in (ato_ids or ())
                         if str(x).strip().isdigit()})
    if not escolhidos:
        raise CenprotXmlError("Marque os atos que não subiram.")
    ligados = {a["id"] for a in atos_do_arquivo(bd, xml_id)}
    estranhos = [i for i in escolhidos if i not in ligados]
    if estranhos:
        raise CenprotXmlError(
            f"O ato {', '.join(map(str, estranhos))} não está em "
            f"«{xml['nome_arquivo']}». Nada foi devolvido.")
    if set(escolhidos) == ligados:
        raise CenprotXmlError(
            f"Estes são todos os atos de «{xml['nome_arquivo']}». Se nenhum "
            f"subiu, marque o arquivo como recusado pela CENPROT.")
    devolucoes = devolucoes_do_arquivo(xml)
    devolucoes.append({"atos": escolhidos, "motivo": texto, "por": usuario,
                       "em": agora})
    bd.escrever("UPDATE pt_cenprot_xml SET atos_devolvidos = %s WHERE id = %s",
                (json.dumps(devolucoes, ensure_ascii=False), int(xml_id)))
    bd.escrever("""UPDATE pt_atos SET cenprot_xml_id = NULL
                    WHERE cenprot_xml_id = %s AND id = ANY(%s)""",
                (int(xml_id), escolhidos))
    return {"xml_id": int(xml_id), "nome_arquivo": xml["nome_arquivo"],
            "atos": escolhidos, "motivo": texto,
            "ficaram": len(ligados) - len(escolhidos)}
