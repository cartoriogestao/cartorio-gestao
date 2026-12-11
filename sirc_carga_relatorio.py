"""O lote da carga do acervo registrado PELO RELATÓRIO de transmissão (T063-B).

POR QUE EXISTE (11/12/2026)
    «Registrar o envio do lote N» (`rcpn_sirc_carga_registrar`) só registra o
    lote que o SIRC-Web aceitou inteiro. O lote 1 de casamento voltou com 151
    inseridos, 93 recusados porque o registro já estava lá (87 «não pode
    existir mais de um registro com mesma matrícula» e 6 «indicador de
    repetição 1») e 6 erros de dado. Sem registro nenhum, a montagem seguinte
    traz os 250 de novo. Decisão do titular: registrar o lote pelo relatório.

O QUE FAZ, LINHA A LINHA DO RELATÓRIO
    · inserido com sucesso → `ENVIADO`, com o protocolo do lote
      (`sirc_remessa.protocolo_do_lote`, o mesmo MD5 e a mesma forma da rota de
      hoje) — é ele que `sirc_alteracao_acervo.inclusao_da_carga` reconhece;
    · «mais de um registro com mesma matrícula» ou «indicador de repetição» →
      `JA_NO_SIRC`, com a mensagem do SIRC, como o envio pela API já grava;
    · qualquer outra mensagem → NÃO se registra: volta na próxima montagem.

AS TRAVAS
    · toda matrícula do relatório é do lote N de agora (o XML do lote, só
      dígitos), e nenhuma se repete;
    · o relatório cobre o lote inteiro (as três classes somam `quantos`);
    · a «Identificação do Arquivo» do SIRC-Web é o MD5 do `.mrc` (medido nas
      cargas de 04/12/2026): a informada tem de ser a deste lote;
    · o lote já registrado não se registra de novo (`lote_ja_registrado`).

`gravar` escreve tudo na transação de quem chama, e só ela confirma.
"""
from __future__ import annotations

import re
import unicodedata
from contextlib import contextmanager
from datetime import date
from typing import Any, Iterator

import gestor_envios as GENV
import rc_matricula as RCM
import sirc_cliente as SC
import sirc_remessa as SIRC
from bd_nativo import banco

OK, DUP, REP1, ERRO = "OK", "DUP", "REP1", "ERRO"
CODIGOS = (OK, DUP, REP1, ERRO)
#: as duas recusas que querem dizer «o registro já estava no SIRC»
DO_JA_NO_SIRC = (DUP, REP1)

#: a mensagem de quem manda só o código, no CSV `matricula;CÓDIGO`
MENSAGEM_DO_CODIGO = {
    OK: "O registro foi inserido com sucesso. (relatório em CSV)",
    DUP: ("Não pode existir mais de um registro com mesma matrícula. "
          "(relatório em CSV)"),
    REP1: ("Já existe registro civil com a mesma matrícula no sistema com "
           "indicador de repetição. (relatório em CSV)"),
    ERRO: "Erro (relatório em CSV, sem a mensagem do SIRC).",
}

#: A matrícula na forma do SIRC-Web («CCCCCCAASS-AAAA-L-LLLLL-FFF-TTTTTTT-DD»),
#: com ou sem hífen (ou ponto) entre os pedaços, ou os 32 dígitos corridos.
_MATRICULA = re.compile(
    r"(?<![0-9])([0-9]{10})[-.]?([0-9]{4})[-.]?([0-9])[-.]?([0-9]{5})[-.]?"
    r"([0-9]{3})[-.]?([0-9]{7})[-.]?([0-9]{2})(?![0-9])")
_IDENTIFICACAO = re.compile(r"[0-9a-f]{32}")
_MAIS_DE_UM = re.compile(r"\bMAIS DE UM REGISTRO COM (?:A )?MESMA MATRICULA\b")
_REPETICAO = re.compile(r"\bINDICADOR DE REPETICAO\b")
_SUCESSO = re.compile(r"\bINSERIDO COM SUCESSO\b")
_RECUSA = re.compile(r"\bNAO (?:PODE|FOI)\b")

#: os campos da matrícula no `registroCivil` do XSD, na ordem da matrícula
#: (`rc_matricula.CAMPOS`), com o tamanho de cada um; o DV no fim.
_DA_MATRICULA_NO_XML = (("codServentia", "cns"), ("acervo", "acervo"),
                        ("tipoServico", "servico"), ("anoRegistro", "ano"),
                        ("tipoLivro", "livro_tipo"), ("numeroLivro", "livro"),
                        ("folha", "folha"), ("termo", "termo"))
_DIGITOS = {c["chave"]: c["digitos"] for c in RCM.CAMPOS}


class RelatorioError(ValueError):
    """Recusa do relatório, com a frase para a tela. Nada foi gravado."""


def so_digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def _palavras(texto: Any) -> str:
    """Sem acento, sem caixa e sem pontuação: a mensagem do SIRC muda de
    acento e de pontuação conforme a tela de onde se copia."""
    t = unicodedata.normalize("NFD", str(texto or "").upper())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", t).split())


def classificar(mensagem: Any) -> str:
    """`OK`, `DUP`, `REP1` ou `ERRO` pela mensagem do SIRC. Só lê."""
    t = _palavras(mensagem)
    if _SUCESSO.search(t) and not _RECUSA.search(t):
        return OK
    if _MAIS_DE_UM.search(t):
        return DUP
    if _REPETICAO.search(t) or SC.ja_estava_no_sirc(mensagem):
        return REP1
    return ERRO


def _limpa(texto: str) -> str:
    return " ".join(texto.replace("\t", " ").split()).strip(" ;,-")


def ler_relatorio(texto: Any) -> dict:
    """As linhas do relatório colado: `{"linhas": [...], "ignoradas": n}`.

    Cada linha é `{"numero", "matricula" (32 dígitos), "classe", "mensagem"}`.
    Aceita as duas formas:
      · o texto copiado da tabela do SIRC-Web («Resultado Matrícula Mensagem»);
        a mensagem é o que vem depois da matrícula, ou a linha seguinte quando
        a célula veio sozinha;
      · o CSV `matricula;OK|DUP|REP1|ERRO`, com a mensagem numa 3ª coluna
        opcional.
    A linha sem matrícula (o cabeçalho, o título da página) não conta, e só
    entra em `ignoradas`: a conta do lote inteiro diz se faltou alguma."""
    brutas = str(texto or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    linhas: list[dict] = []
    ignoradas = 0
    i = 0
    while i < len(brutas):
        bruta = brutas[i]
        i += 1
        if not bruta.strip():
            continue
        achado = _MATRICULA.search(bruta)
        if not achado:
            ignoradas += 1
            continue
        matricula = "".join(achado.groups())
        partes = [p.strip().strip('"').strip() for p in bruta.split(";")]
        if (len(partes) >= 2 and _MATRICULA.fullmatch(partes[0])
                and partes[1].upper() in CODIGOS):
            classe = partes[1].upper()
            mensagem = _limpa(";".join(partes[2:])) or MENSAGEM_DO_CODIGO[classe]
        else:
            mensagem = _limpa(bruta[achado.end():])
            if not mensagem and i < len(brutas) and brutas[i].strip() \
                    and not _MATRICULA.search(brutas[i]):
                mensagem = _limpa(brutas[i])
                i += 1
            classe = classificar(mensagem)
        linhas.append({"numero": len(linhas) + 1, "matricula": matricula,
                       "classe": classe, "mensagem": mensagem[:500]})
    return {"linhas": linhas, "ignoradas": ignoradas}


def identificacao(valor: Any) -> str:
    """A «Identificação do Arquivo» do SIRC-Web: 32 hexadecimais."""
    t = str(valor or "").strip().lower()
    if not _IDENTIFICACAO.fullmatch(t):
        raise RelatorioError(
            "Informe a «Identificação do Arquivo» que o SIRC-Web mostra na "
            "transmissão (32 caracteres, de 0 a 9 e de a a f).")
    return t


def forma_do_sirc(matricula: str) -> str:
    """Os 32 dígitos na forma em que o SIRC-Web mostra a matrícula."""
    m = so_digitos(matricula)
    if len(m) != RCM.TAMANHO:
        return m
    return "-".join((m[:10], m[10:14], m[14], m[15:20], m[20:23], m[23:30],
                     m[30:]))


# ------------------------------------------------ as matrículas do lote


def _registros_do_xml(xml: str) -> list[dict[str, str]]:
    from lxml import etree
    parser = etree.XMLParser(resolve_entities=False, no_network=True,
                             load_dtd=False, huge_tree=False)
    raiz = etree.fromstring(xml.encode("utf-8"), parser)
    saida = []
    for no in raiz:
        if not isinstance(no.tag, str):
            continue
        if not etree.QName(no).localname.startswith("registro"):
            continue
        saida.append({etree.QName(f).localname: (f.text or "").strip()
                      for f in no if isinstance(f.tag, str)})
    return saida


def matricula_do_registro(campos: dict[str, str]) -> str:
    """Os 32 dígitos da matrícula de um `registro*` do XML (lá os campos vão
    como número, sem os zeros da esquerda)."""
    pedacos = []
    for tag, chave in _DA_MATRICULA_NO_XML:
        valor = so_digitos(campos.get(tag))
        if not valor or len(valor) > _DIGITOS[chave]:
            return ""
        pedacos.append(valor.zfill(_DIGITOS[chave]))
    dv = so_digitos(campos.get("dvMatricula"))
    return "".join(pedacos) + dv if len(dv) == 2 else ""


def matriculas_do_lote(con, lote: dict) -> dict[str, str]:
    """`{matrícula (32 dígitos): referência}` do lote montado. Só lê.

    A ordem dos `registro*` no XML é a das `referencias` (`montar` escreve os
    dois pela mesma lista), e cada par se confere com a matrícula do assento no
    banco: se algo não fechar, recusa em vez de adivinhar."""
    registros = _registros_do_xml(lote["xml"])
    referencias = list(lote.get("referencias") or [])
    if len(registros) != len(referencias) or len(referencias) != lote["quantos"]:
        raise RelatorioError(
            "O lote montado não se lê: o XML tem "
            f"{len(registros)} registro(s) e o lote diz {lote['quantos']}.")
    ids = sorted({int(ref.split(":")[1]) for ref in referencias})
    no_banco = {int(x["id"]): so_digitos(x["matricula"]) for x in banco(con).ler(
        "SELECT id, matricula FROM rc_assentos WHERE id = ANY(%s)", (ids,))}
    mapa: dict[str, str] = {}
    for campos, ref in zip(registros, referencias):
        matricula = matricula_do_registro(campos)
        if not matricula or no_banco.get(int(ref.split(":")[1])) != matricula:
            raise RelatorioError(
                f"O lote montado não se lê: a matrícula de {ref} no XML não é "
                "a do assento. Monte os lotes de novo.")
        if matricula in mapa:
            raise RelatorioError(
                "O lote montado tem a mesma matrícula duas vezes "
                f"({forma_do_sirc(matricula)}). Não se registra pelo relatório.")
        mapa[matricula] = ref
    return mapa


# ------------------------------------------------ a conferência


def _amostra(matriculas, limite: int = 10) -> str:
    lista = [forma_do_sirc(m) for m in matriculas]
    mais = f" e mais {len(lista) - limite}" if len(lista) > limite else ""
    return ", ".join(lista[:limite]) + mais


def conferir(lido: dict, mapa: dict[str, str], quantos: int) -> dict:
    """Confere o relatório contra o lote e separa as três classes. Só calcula.

    Devolve `enviados`, `ja_no_sirc` e `nao_registrados`, cada um uma lista de
    `{"matricula", "referencia", "classe", "mensagem"}`, na ordem do relatório."""
    linhas = lido["linhas"]
    if not linhas:
        raise RelatorioError(
            "O relatório não tem nenhuma linha com matrícula. Cole a tabela do "
            "relatório de transmissão do SIRC-Web, ou o CSV matricula;OK|DUP|"
            "REP1|ERRO, uma linha por registro.")
    vistas: dict[str, int] = {}
    for x in linhas:
        vistas[x["matricula"]] = vistas.get(x["matricula"], 0) + 1
    repetidas = [m for m, n in vistas.items() if n > 1]
    if repetidas:
        raise RelatorioError(
            f"{len(repetidas)} matrícula(s) aparecem mais de uma vez no "
            f"relatório: {_amostra(repetidas)}. Cada registro vai numa linha só.")
    de_fora = [x["matricula"] for x in linhas if x["matricula"] not in mapa]
    if de_fora:
        raise RelatorioError(
            f"{len(de_fora)} matrícula(s) do relatório não são deste lote: "
            f"{_amostra(de_fora)}. Confira se o relatório é o do lote certo.")
    if len(linhas) != quantos:
        faltam = [m for m in mapa if m not in vistas]
        ignoradas = (f" ({lido.get('ignoradas')} linha(s) sem matrícula "
                     "ficaram de fora da leitura)" if lido.get("ignoradas") else "")
        raise RelatorioError(
            f"O relatório tem {len(linhas)} registro(s), e o lote tem {quantos}"
            f"{ignoradas}. Faltam: {_amostra(faltam)}. O relatório tem de "
            "cobrir o lote inteiro.")
    saida: dict[str, list[dict]] = {"enviados": [], "ja_no_sirc": [],
                                    "nao_registrados": []}
    for x in linhas:
        item = {**x, "referencia": mapa[x["matricula"]],
                "matricula_sirc": forma_do_sirc(x["matricula"])}
        chave = ("enviados" if x["classe"] == OK else
                 "ja_no_sirc" if x["classe"] in DO_JA_NO_SIRC else
                 "nao_registrados")
        saida[chave].append(item)
    return saida


# ------------------------------------------------ a gravação


@contextmanager
def _uma_transacao_so(con) -> Iterator[None]:
    """`gestor_envios.registrar` confirma a cada chamada; aqui são várias (o
    ENVIADO e um `JA_NO_SIRC` por mensagem do SIRC), e elas têm de entrar ou
    sair juntas. Enquanto dura, o `commit` da conexão não faz nada: quem
    confirma é a transação de quem chama (`db.transaction`), no fim, e o erro
    no meio desfaz tudo."""
    con.commit = lambda: None          # sombra só nesta instância
    try:
        yield
    finally:
        del con.commit


def gravar(con, lote: dict, *, md5: str, texto: Any, identificacao_do_sirc: Any,
           registrado_por: str, dia: date, numero_na_tela: int) -> dict:
    """Confere e grava o lote pelo relatório. GRAVA, na transação de `con`.

    Recusa com `RelatorioError` (nada gravado) e devolve as contagens, o
    protocolo e as três listas."""
    ident = identificacao(identificacao_do_sirc)
    if ident != md5:
        raise RelatorioError(
            f"A Identificação do Arquivo informada ({ident[:8]}…) não é a do "
            f".mrc do lote {numero_na_tela} ({md5[:8]}…). O SIRC-Web identifica o "
            "arquivo pelo MD5 dele: confira se o relatório é deste lote.")
    if SIRC.lote_ja_registrado(con, md5):
        raise RelatorioError("este arquivo já tem envio registrado")
    separado = conferir(ler_relatorio(texto), matriculas_do_lote(con, lote),
                        lote["quantos"])
    if not separado["enviados"] and not separado["ja_no_sirc"]:
        raise RelatorioError(
            "Pelo relatório, nenhum registro do lote entrou nem já estava no "
            "SIRC: não há o que registrar. Os registros continuam na carga.")
    numero = SIRC.proximo_numero_da_carga(con)
    protocolo = SIRC.protocolo_do_lote(numero, md5, dia)
    especie = str(lote.get("especie") or "").lower()
    contas = (f"{len(separado['enviados'])} inserido(s), "
              f"{len(separado['ja_no_sirc'])} já no SIRC, "
              f"{len(separado['nao_registrados'])} com erro")
    base = (f"Carga do acervo por arquivo de movimento ({especie}), "
            f"carga-acervo-{numero:03d}; Identificação do Arquivo no SIRC-Web: "
            f"{ident}; relatório de transmissão: {contas}. Registrado pelo "
            "relatório na tela da carga pelo ADMIN.")
    # O «já estava» leva o MESMO «(arquivo md5)» do lote — `lote_ja_registrado`
    # o acha também quando nenhum entrou —, mas não a forma do protocolo da
    # inclusão: `inclusao_da_carga` não o lê como inclusão desta casa.
    protocolo_ja = (f"SIRC-Web {dia.strftime('%d/%m/%Y')}: já estava no SIRC, "
                    f"recusado no carga-acervo-{numero:03d} (arquivo {md5})")
    with _uma_transacao_so(con):
        if separado["enviados"]:
            GENV.registrar(
                con, "SIRC", protocolo=protocolo, registrado_por=registrado_por,
                referencias=[x["referencia"] for x in separado["enviados"]],
                canal="PORTAL", mensagem=base[:1000])
        for x in separado["ja_no_sirc"]:
            GENV.registrar(
                con, "SIRC", protocolo=protocolo_ja,
                registrado_por=registrado_por, referencias=[x["referencia"]],
                canal="PORTAL",
                mensagem=(f"{base} Mensagem do SIRC para a matrícula "
                          f"{x['matricula_sirc']}: {x['mensagem']}")[:1000],
                situacao=GENV.JA_NO_SIRC)
    return {**separado, "numero": numero, "protocolo": protocolo,
            "protocolo_ja": protocolo_ja, "identificacao": ident,
            "quantos": lote["quantos"],
            "contagens": {"enviado": len(separado["enviados"]),
                          "ja_no_sirc": len(separado["ja_no_sirc"]),
                          "nao_registrados": len(separado["nao_registrados"])}}
