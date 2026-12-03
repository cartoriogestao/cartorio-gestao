"""O XML do CENPROT que VOLTA, a chave unica que ele devolve — e a conta dela.

**A CHAVE DO TITULO QUE VEM DA CRA SE CALCULA PELA REGRA DO LAYOUT OFICIAL**
(`Layout_Cenprot_XML` v1.23 ed2, Anexo I, p. 11 e 12), igual para toda
serventia: ver `compor_chave`. Ficou escrito aqui, desde 26/08/2026, que a
serventia nao gera a chave, e `CENPROT_XML_MEDIDO.md` falava de um «verificador
que nao se explica». O layout explica. A serventia so informa o que e dela: o
IBGE e o codigo CRA, em Configuracoes.

**CHAVE JA GRAVADA NUNCA MUDA, E NAO SE RECUSA CHAVE GRAVADA OU RECEBIDA.** O
layout proibe mudar a chave. O calculo vale so para a chave nova; nada aqui
recalcula nem confere o verificador de chave que ja existe.
A unica excecao e a do oficial, titulo a titulo: `trocar_pela_chave_da_central`
grava a chave que a Central JA usa para o titulo, quando a nossa nunca foi a
dela (o acervo do E-Oficio, medido em 25/11/2026).

**TODA ORIGEM RECEBE A CHAVE AO SER APONTADA - correcao de 03/11/2026.** Ficou
escrito aqui que o titulo de origem CENPROT "fica com a chave da Central". A
Central nao a devolve: a consulta de pedidos nao traz `cd_chave_unica`, e o
protocolar a exige. E o acervo do E-Oficio mostra quem a compunha: as chaves
dos titulos de origem CENPROT e MANUAL sao da mesma sequencia da casa que as
da CRA. O XML que volta continua preenchendo o titulo que esta sem chave.

**O FIM DELA: os seis ultimos digitos sao a DATA.** Medido em 01/09/2026 no
arquivo que o oficial gerou, e conferido contra o `<data_protocolo>` que o
proprio XML declara — **175 de 175**. Duas fontes dentro do mesmo arquivo.

    2198765   0141243     3     01    260417
    IBGE(7)   seq(7)     DV   cart(2) AAMMDD(6)

**E EU LI O MEIO ERRADO NA PRIMEIRA VEZ.** Escrevi que as posicoes 8 e 9 sao o
numero do cartorio, porque aqui sao `01` em **175 de 175**. **Nao sao**: o
`CENPROT_XML_MEDIDO.md` deste projeto mediu 2.376 chaves de OUTRA serventia e
registra `2801405|0005640|2|01|200330` — com **`00`** naquelas duas posicoes.
O `01` daqui e o comeco do numero da Central, e nao o cartorio.

**Regularidade forte dentro de uma casa parece lei ate alguem olhar outra
casa** — e a outra casa ja estava medida, na nossa propria documentacao. E a
licao da posicao 566, pela segunda vez.

Entao o bloco 8–15 sao sete digitos de sequencial e um verificador. A leitura
de la os separava assim e chamava os sete de protocolo; **o sequencial nao e o
nosso protocolo**: o nosso e `2604170001` e o bloco e `01412433`. E um contador
proprio, e cresce sem repetir (`proxima_chave`).

O que se confirma nas duas casas: **IBGE nas 1–7** e **cartorio nas 16–17**.

**E O TITULO SEM CHAVE AINDA PODE RECEBE-LA DO ARQUIVO**, porque cada `<titulo>`
traz o `id` (a chave) ao lado do `<protocolo>`, que e o nosso. Em 175 de 175.

**O CASAMENTO E POR DUAS PARTES, e nao so pelo protocolo.** A consequencia de
errar aqui e escrever no titulo de uma pessoa a chave do titulo de outra — e
essa chave viaja para a Central. E a mesma regra de `protesto_imagens`, e pelo
mesmo motivo: prender pela metade da chave mostra a divida de um terceiro.

**ESTE MODULO SO LE O ARQUIVO E PREENCHE A CHAVE.** Ele nao lavra ato, nao
muda situacao e nao toca em valor: o XML e uma FOTOGRAFIA do que a Central tem,
e deixar que ela reescrevesse o nosso livro seria inverter quem responde pelo
registro. A chave calculada se grava em `protesto.lancar_apontamento`, na
transacao do apontamento; aqui mora so a conta e a leitura.

**E O ARQUIVO DE EMOLUMENTOS SE GERA — correcao do mesmo dia.** Ficou escrito
aqui, por algumas horas, que os valores «nao se reproduzem» e que faltavam
R$ 45,71 por titulo. Errado nas duas metades: a faixa era outra (eu somava a do
17.4 onde ia a do 17.1), e o resto era constante. Ver o bloco «o arquivo de
emolumentos», no fim deste modulo, e
`DOCUMENTACAO/CENPROT_OS_DOIS_ARQUIVOS_MEDIDOS.md`.

**O que desfez a conclusao errada nao foi releitura**: foi o oficial gerar o
arquivo do ANO INTEIRO e um print da tela de orcamento. **O que fecha lacuna de
layout e mais amostra**, pela quinta vez neste projeto.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

import custas
from bd_nativo import banco

# A CHAVE, DECOMPOSTA — medido em 175 de 175 titulos.
TAMANHO_DA_CHAVE = 23
_SO_DIGITOS = re.compile(r"\D+")

# OS FATORES DO VERIFICADOR, um por posicao da base. `Layout_Cenprot_XML` v1.23
# ed2, Anexo I, p. 11 e 12: 5 6 7 3 8 4 5 7 6 6 7 6 7 7 4 1 9 5 1 1 0 2 0.
FATORES_DA_CHAVE = "56738457667677419511020"
# O maior sequencial que cabe nos sete digitos dele.
MAIOR_SEQUENCIAL = 9_999_999

# A versao que este arquivo trouxe. O contrato desta casa carrega a 1.22, e os
# XSDs de `arquivos\eoficio\CRA\Remessa` sao de 2017: a 1.23 NAO esta na casa. Ler um
# arquivo mais novo do que o contrato e seguro para os campos que lemos — o que
# nao se pode e GERAR na versao que ninguem conferiu.
VERSAO_MEDIDA = "1.23-geral"


class CenprotError(ValueError):
    """Erro de regra, com mensagem pronta para o balcao."""


def so_digitos(valor) -> str:
    return _SO_DIGITOS.sub("", str(valor or ""))


# ------------------------------------------------------------------ a chave


def decompor_chave(chave) -> dict | None:
    """Reparte a chave de 23 digitos nas partes medidas.

    Devolve `None` para o que nao tem a forma — e nao estoura: quem chama esta
    lendo arquivo de fora, e arquivo de fora vem torto.
    """
    c = so_digitos(chave)
    if len(c) != TAMANHO_DA_CHAVE:
        return None
    # `sequencial_cenprot` sao os OITO digitos do meio, inteiros: sete de
    # `sequencial` e o `verificador` (medido em 30/10/2026, ver `compor_chave`).
    return {"chave": c,
            "ibge": c[0:7],
            "sequencial_cenprot": c[7:15],
            "sequencial": c[7:14],
            "verificador": c[14],
            "cartorio": c[15:17],
            "data_protocolo": c[17:23]}          # AAMMDD



# Pastas onde o E-Oficio guarda `.p7s` assinados (IPDigital). Medido em
# DOCUMENTACAO/REFERENCIAS_EOFICIO_BOOKC.md — so o nome do arquivo importa
# aqui: chave de 23 digitos + `.p7s`. Nao se abre nem se valida o PKCS#7.
# Hotfix de 16/10/2026: a cópia da casa, `<arquivos>/eoficio/IPDigital`, e não
# mais a pasta do E-Ofício nem o compartilhamento do servidor antigo.
def pastas_ipdigital(*, banco=None, archive_root: str | None = None) -> tuple[Path, ...]:
    import pastas_da_casa as PDC
    return (PDC.do_eoficio("IPDigital", banco=banco, archive_root=archive_root),)


def casar_ipdigital_por_chave(
    chaves,
    *,
    pastas: tuple[Path, ...] | list[Path] | None = None,
) -> list[dict]:
    """Casa `.p7s` cujo nome (sem extensao) e uma chave ja no banco. So LE.

    Devolve `{chave, caminho}` — caminho absoluto do arquivo, chave de 23
    digitos. Nao abre o `.p7s`, nao valida assinatura e nao inventa chave:
    so lista o que bate por nome com o que ja esta em `pt_titulos`.
    """
    queridas = {
        so_digitos(c) for c in (chaves or [])
        if len(so_digitos(c)) == TAMANHO_DA_CHAVE
    }
    if not queridas:
        return []
    saida: list[dict] = []
    vistos: set[str] = set()
    for pasta in (pastas if pastas is not None else pastas_ipdigital()):
        raiz = Path(pasta)
        if not raiz.is_dir():
            continue
        try:
            arquivos = list(raiz.glob("*.p7s")) + list(raiz.glob("*.P7S"))
        except OSError:
            continue
        for arq in arquivos:
            chave = so_digitos(arq.stem)
            if chave not in queridas or chave in vistos:
                continue
            vistos.add(chave)
            saida.append({"chave": chave, "caminho": str(arq.resolve())})
    saida.sort(key=lambda x: x["chave"])
    return saida


def data_do_protocolo(chave) -> str | None:
    """A data que a chave carrega, em AAAA-MM-DD. `None` se nao der para ler.

    O seculo NAO se adivinha por regra geral: o protesto desta casa comeca nos
    anos 2000, e `20` + AA e o que os 175 titulos medidos mostram. Se um dia
    chegar chave de 1900, ela aparece com data errada — e por isso quem usa
    isto **confere contra o protocolo**, que e o dado de verdade.
    """
    partes = decompor_chave(chave)
    if not partes:
        return None
    aa, mm, dd = (partes["data_protocolo"][0:2],
                  partes["data_protocolo"][2:4],
                  partes["data_protocolo"][4:6])
    if not ("01" <= mm <= "12" and "01" <= dd <= "31"):
        return None
    return f"20{aa}-{mm}-{dd}"


# ------------------------------------------------------- a chave que se calcula


def _verificador(base: str) -> str:
    """O digito da 15a posicao, pela regra do layout oficial."""
    soma = sum(int(d) * int(f) % 10 for d, f in zip(base, FATORES_DA_CHAVE))
    unidade = soma % 10
    return "1" if unidade == 0 else str(10 - unidade)


def compor_chave(*, ibge, sequencial, cartorio, data) -> str:
    """Compoe a chave de 23 digitos. So calcula. Estoura `CenprotError`.

    E A REGRA DO LAYOUT OFICIAL (`Layout_Cenprot_XML` v1.23 ed2, Anexo I, p. 11 e
    12). A base e IBGE(7) + sequencial(7) + `0` + codigo CRA do tabelionato(2) +
    AAMMDD(6). Cada digito se multiplica pelo fator da mesma posicao, e soma-se a
    unidade de cada produto. O verificador e 10 menos a unidade da soma, e, se
    der 10, e 1. Ele entra no lugar daquele `0`, na 15a posicao.

    `sequencial` e o numero consecutivo e unico do titulo. `data` e a do
    protocolo, que aqui nasce com o apontamento.

    QUEM NAO SEGUE ESTA REGRA NAS CHAVES QUE JA GRAVOU: o E-Oficio gravava 0
    quando a unidade era zero (113 das 1.237 chaves distintas desta casa,
    medido em 01/11/2026), e em XML reais de outra serventia o verificador e a
    propria unidade, em 29 de 29. Essas chaves ficam como estao.
    """
    ibge_, sequencial_ = so_digitos(ibge), so_digitos(sequencial)
    cartorio_ = so_digitos(cartorio)
    cartorio_ = cartorio_.zfill(2) if cartorio_ else ""
    if len(ibge_) != 7:
        raise CenprotError(
            f"O codigo IBGE da chave tem 7 digitos, e veio «{ibge}». Confira "
            f"em Administrativo — Configuracoes.")
    if len(cartorio_) != 2:
        raise CenprotError(
            f"O numero da serventia na chave tem 2 digitos, e veio «{cartorio}». "
            f"Confira em Administrativo — Configuracoes.")
    if not sequencial_ or not 0 < int(sequencial_) <= MAIOR_SEQUENCIAL:
        raise CenprotError(
            f"O sequencial da chave vai de 1 a {MAIOR_SEQUENCIAL}, e veio "
            f"«{sequencial}».")
    try:
        aammdd = date.fromisoformat(str(data or "")[:10]).strftime("%y%m%d")
    except ValueError as erro:
        raise CenprotError(
            f"A data da chave tem de vir como AAAA-MM-DD, e veio «{data}».") from erro
    base = ibge_ + sequencial_.zfill(7) + "0" + cartorio_ + aammdd
    return base[:14] + _verificador(base) + base[15:]


def _chaves_gravadas(bd: Any) -> list[dict]:
    """As chaves de `pt_titulos` que tem a forma, ja repartidas. So LE."""
    return [partes
            for linha in bd.ler(
                """SELECT chave_cenprot FROM pt_titulos
                    WHERE trim(coalesce(chave_cenprot,'')) <> ''""")
            if (partes := decompor_chave(linha["chave_cenprot"]))]


def configuracao_da_chave(formulario) -> dict:
    """O que o quadro «Chave da CENPROT» grava em `settings`. So calcula.

    Formato errado estoura `CenprotError`, e nada se grava. Campo vazio nao
    apaga o que esta gravado: a remessa do IBGE usa os mesmos campos.
    """
    valores = {}
    for chave, rotulo, maximo in (
            ("ibge_uf", "O codigo da UF", 2),
            ("ibge_municipio", "O codigo do municipio", 5),
            ("ibge_cartorio", "O codigo CRA do tabelionato", 2)):
        texto = str(formulario.get(chave) or "").strip()
        if not texto:
            continue
        if not (texto.isascii() and texto.isdigit() and len(texto) <= maximo):
            raise CenprotError(
                f"{rotulo} tem ate {maximo} digitos, e veio «{texto}». Nada foi "
                f"gravado.")
        valores[chave] = texto
    return valores


def pode_calcular_a_chave(configuracao: dict) -> bool:
    """A serventia ja informou o que a conta precisa? So calcula."""
    try:
        casa = identidade_da_casa(configuracao)
        compor_chave(ibge=casa["comarca"], sequencial=1, cartorio=casa["cartorio"],
                     data="2000-01-01")
    except CenprotError:
        return False
    return True


def proxima_chave(con: Any, *, data, comarca, cartorio) -> str:
    """A chave com o proximo sequencial da casa. So LE, e nao consome nada.

    O sequencial e o maior dos sete digitos ja usados em
    `pt_titulos.chave_cenprot`, mais um. QUEM VAI GRAVAR TRAVA ANTES
    (`pt_titulos.chave_cenprot`) e grava na mesma transacao: sem a trava, dois
    apontamentos ao mesmo tempo leriam o mesmo maior e sairiam com o mesmo
    sequencial.
    """
    usados = [int(partes["sequencial"]) for partes in _chaves_gravadas(banco(con))]
    return compor_chave(ibge=comarca, sequencial=max(usados, default=0) + 1,
                        cartorio=cartorio, data=data)


def _chave_dos_irmaos(bd: Any, titulo_id: int, protocolo: str) -> tuple[str | None, bool]:
    """A chave dos outros titulos do mesmo protocolo. Devolve (chave, em duvida).

    A CDA com dois devedores sao dois titulos aqui, e a Central so conhece um:
    `protesto_cenprot_xml._uma_chave_um_titulo` funde os dois pela chave.
    Medido em 30/10/2026: dos 35 protocolos com dois titulos, 34 tem uma chave
    so nos dois, 1 tem chave em um deles, e nenhum tem duas chaves diferentes.
    Se um dia houver duas, nao se escolhe: em duvida, o titulo fica sem chave.
    """
    chaves = {partes["chave"]
              for linha in bd.ler(
                  """SELECT chave_cenprot FROM pt_titulos
                      WHERE id <> %s AND digitos(coalesce(protocolo,'')) = %s""",
                  (int(titulo_id), protocolo))
              if (partes := decompor_chave(linha["chave_cenprot"]))}
    if len(chaves) == 1:
        return next(iter(chaves)), False
    return None, len(chaves) > 1


def _configuracao_da_casa(bd: Any) -> dict:
    """As configuracoes de `identidade_da_casa`, gravadas. So LE."""
    if not bd.tem_tabela("settings"):
        return {}
    return {linha["key"]: linha["value"] for linha in bd.ler(
        """SELECT key, value FROM settings
            WHERE key IN ('ibge_uf', 'ibge_municipio', 'ibge_cartorio')""")}


def chave_do_apontamento(con: Any, titulo_id: int, *, protocolo_de_antes,
                         data) -> str | None:
    """A chave que o titulo leva ao ser apontado, de qualquer origem. So LE;
    quem grava trava.

    `protocolo_de_antes` e o que o titulo ja tinha ANTES deste apontamento. So
    ele procura irmao: o protocolo que acabou de nascer e de um titulo so.

    SEM CONFIGURACAO, DEVOLVE `None` E O APONTAMENTO SEGUE: ele e o ato da lei
    (Lei 9.492/1997, art. 3o), e a chave e dado para a Central. Sem o IBGE ou o
    codigo CRA nao se chuta: o titulo fica sem chave, a tela do XML diz onde
    preencher, e o XML que volta ainda a preenche.
    """
    bd = banco(con)
    # SO OS DIGITOS: protocolo sem nenhum casaria com todo titulo sem protocolo.
    protocolo = so_digitos(protocolo_de_antes)
    if protocolo:
        chave, em_duvida = _chave_dos_irmaos(bd, titulo_id, protocolo)
        if chave or em_duvida:
            return chave
    try:
        casa = identidade_da_casa(_configuracao_da_casa(bd))
        return proxima_chave(bd, data=data, comarca=casa["comarca"],
                             cartorio=casa["cartorio"])
    except CenprotError:
        return None


# ------------------------------------------------------------------ ler


def ler(conteudo) -> dict:
    """Le o XML e devolve o cabecalho e os titulos. So LE.

    O arquivo vem com BOM (o `\\ufeff` antes do `<?xml`), e o `ElementTree`
    estoura com ele na frente quando se passa texto.
    """
    if isinstance(conteudo, bytes):
        texto = conteudo.decode("utf-8-sig", errors="replace")
    else:
        texto = str(conteudo).lstrip("\ufeff")
    # O arquivo vem de fora (baixado da Central). DTD e entidade declarada nao
    # existem no XML do CENPROT, e sao o caminho da "bomba" de expansao de
    # entidades - a mesma recusa que a remessa XML da CRA ja faz
    # (protesto_cra_xml.ler).
    if "<!DOCTYPE" in texto.upper() or "<!ENTITY" in texto.upper():
        raise CenprotError(
            "Este arquivo traz DTD ou entidade declarada, e o XML do CENPROT "
            "nao tem nenhum dos dois. Confira se e o arquivo certo.")
    try:
        raiz = ET.fromstring(texto)
    except ET.ParseError as e:
        raise CenprotError(
            "Este arquivo nao e um XML do CENPROT que o sistema saiba ler: "
            f"{e}. Confira se e o arquivo certo — o do protesto tem a letra «P» "
            "no nome, como em MA-2198765-01-P-20260831-01.xml."
        ) from e

    titulos = []
    for apresentante in raiz.iter("apresentante"):
        codigo = (apresentante.get("codigo") or "").strip()
        nome = (apresentante.findtext("nome") or "").strip()
        for t in apresentante.iter("titulo"):
            titulos.append(_um_titulo(t, codigo, nome))
    return {"versao": (raiz.get("versao") or "").strip(),
            "uf": _atributo(raiz, "estado", "uf"),
            "comarca": _atributo(raiz, "cartorio", "comarca"),
            "cartorio": _atributo(raiz, "cartorio", "codigo"),
            "titulos": titulos}


def _atributo(raiz, tag: str, nome: str) -> str:
    for no in raiz.iter(tag):
        return (no.get(nome) or "").strip()
    return ""


def _um_titulo(t, apresentante_codigo: str, apresentante_nome: str) -> dict:
    """O que interessa de cada titulo — e nao o XML inteiro.

    NAO SE LE O QUE NAO SE VAI USAR. O XML traz endereco, cedente, sacador e os
    devedores todos; guardar tudo aqui daria a impressao de que este modulo
    atualiza o titulo, e ele nao atualiza: ele preenche UMA coluna.
    """
    return {"chave": (t.get("id") or "").strip(),
            "protocolo": (t.findtext("protocolo") or "").strip(),
            "data_protocolo": (t.findtext("data_protocolo") or "").strip(),
            "nosso_numero": (t.findtext("nosso_numero") or "").strip(),
            "numero_titulo": (t.findtext("numero_titulo") or "").strip(),
            "valor": (t.findtext("valor") or "").strip(),
            "apresentante_codigo": apresentante_codigo,
            "apresentante_nome": apresentante_nome}


# ------------------------------------------------------------------ conferir


def identidade_da_casa(config: dict) -> dict:
    """Quem e esta serventia, no vocabulario do CENPROT. So LE a configuracao.

    A COMARCA DO CENPROT E O CODIGO IBGE DO MUNICIPIO, e a casa ja o tem
    repartido em dois: `ibge_uf` (`21`) mais `ibge_municipio` (`98765`) dao
    `2198765`, que e exatamente o `comarca` do cabecalho do XML. **As duas
    fontes se conferem sozinhas**, e foi isso que permitiu usar a configuracao
    do IBGE aqui sem acreditar nela isoladamente.

    A regra mora NUM LUGAR SO. Montada na rota, ela divergiria desta no
    primeiro conserto — e o que ela decide e se o arquivo e desta casa.
    """
    faltando = [rotulo for chave, rotulo in
                (("ibge_uf", "o codigo da UF"),
                 ("ibge_municipio", "o codigo do municipio"),
                 ("ibge_cartorio", "o numero desta serventia"))
                if not str(config.get(chave) or "").strip()]
    if faltando:
        raise CenprotError(
            f"O sistema nao sabe {', '.join(faltando)}, e sem isso nao da para "
            f"conferir se o arquivo e desta casa. Isso se informa em "
            f"Administrativo — Configuracoes.")
    return {"comarca": (str(config["ibge_uf"]).strip().zfill(2)
                        + str(config["ibge_municipio"]).strip().zfill(5)),
            "cartorio": str(config["ibge_cartorio"]).strip().zfill(2)}


def conferir_a_casa(lido: dict, *, comarca: str, cartorio: str) -> None:
    """Recusa arquivo que NAO E DESTA SERVENTIA. Estoura, e e para estourar.

    **ESTE GUARDA NASCEU AO CONSTRUIR A TELA**, e ele fecha o unico jeito de o
    casamento por duas partes errar: dois arquivos de casas diferentes podem
    ter o mesmo protocolo e o mesmo nosso numero, porque nenhum dos dois e
    nacional. Sem isto, carregar o arquivo da serventia vizinha escreveria
    chaves ALHEIAS nos titulos daqui — e elas viajam para a Central.

    O cabecalho do XML declara os dois, e a casa sabe quem e: `ibge_uf` +
    `ibge_municipio` dao a comarca (`21` + `98765` = `2198765`) e
    `ibge_cartorio` da o cartorio. **Sao as mesmas quatro configuracoes que a
    remessa do IBGE ja usa**, e as duas fontes se conferem sozinhas.

    E ele NAO E OPCIONAL: quem chama `conferir` tem de dizer de quem e a casa.
    Guarda que se pode esquecer de pedir e guarda que um dia nao e pedido.
    """
    comarca, cartorio = so_digitos(comarca), so_digitos(cartorio)
    if not comarca or not cartorio:
        raise CenprotError(
            "O sistema nao sabe o codigo IBGE nem o numero desta serventia, e "
            "sem eles nao da para conferir se o arquivo e desta casa. "
            "Informe-os em Administrativo — configuracoes do IBGE.")
    do_arquivo = (so_digitos(lido["comarca"]), so_digitos(lido["cartorio"]))
    if do_arquivo != (comarca, cartorio):
        raise CenprotError(
            f"Este arquivo NAO e desta serventia: ele e da comarca "
            f"{lido['comarca']}, cartorio {lido['cartorio']}, e esta casa e a "
            f"comarca {comarca}, cartorio {cartorio}. Carregar arquivo de "
            f"outra casa escreveria nos nossos titulos as chaves dos titulos "
            f"dela.")


def conferir(con: Any, conteudo, *, comarca: str,
             cartorio: str) -> dict:
    """Diz quais chaves entrariam, quais nao, e por que. NAO GRAVA NADA.

    E o primeiro dos dois passos, como na remessa e no pacote de imagens: quem
    olha esta lista esta prestes a escrever, no titulo de gente de verdade, a
    chave com que a Central o conhece.
    """
    lido = ler(conteudo)
    conferir_a_casa(lido, comarca=comarca, cartorio=cartorio)
    entram, ja_tem, fora, divergem = [], [], [], []

    for item in lido["titulos"]:
        motivo = _por_que_nao_entra(item)
        if motivo:
            fora.append({**item, "motivo": motivo})
            continue
        achado = _titulo_do_item(con, item)
        if achado is None:
            fora.append({**item, "motivo":
                         "nenhum titulo desta casa tem o protocolo "
                         "{}".format(item["protocolo"])})
            continue
        if achado.get("divergencia"):
            divergem.append({**item, "titulo_id": achado["id"],
                             "motivo": achado["divergencia"]})
            continue
        atual = (achado.get("chave_cenprot") or "").strip()
        linha = {**item, "titulo_id": achado["id"],
                 "numero_do_sistema": achado["numero_titulo"],
                 "chave_atual": atual}
        if atual == item["chave"]:
            ja_tem.append(linha)
        elif atual:
            divergem.append({**linha, "motivo":
                             "este titulo ja tem a chave {}, e o arquivo traz "
                             "{}".format(atual, item["chave"])})
        else:
            entram.append(linha)

    return {"versao": lido["versao"],
            "versao_conhecida": lido["versao"] == VERSAO_MEDIDA,
            "comarca": lido["comarca"], "cartorio": lido["cartorio"],
            "total": len(lido["titulos"]), "entram": entram,
            "ja_tem": ja_tem, "divergem": divergem, "fora": fora}


def _por_que_nao_entra(item: dict) -> str:
    if not decompor_chave(item["chave"]):
        return ("a chave «{}» nao tem os {} digitos do CENPROT"
                .format(item["chave"], TAMANHO_DA_CHAVE))
    if not item["protocolo"]:
        return "o arquivo nao diz o protocolo deste titulo"
    return ""


def _titulo_do_item(con: Any, item: dict) -> dict | None:
    """Acha o titulo pelo protocolo E confere por uma segunda coisa.

    OS DOIS JUNTOS. O protocolo e o numero desta casa e deveria bastar — mas
    «deveria bastar» e exatamente a suposicao que este projeto ja pagou caro (a
    posicao 566, o nosso numero das imagens). A chave que se escreve aqui
    **viaja para a Central**: se o protocolo casar com outro titulo, a casa
    passa a chamar o titulo de A pelo nome do titulo de B.

    A segunda parte e o **nosso numero** quando os dois lados o tem; sem ele, o
    **valor**. Nao havendo nenhum dos dois para conferir, o titulo entra em
    divergencia em vez de entrar calado — e a recusa **diz qual parte falhou**,
    porque o conserto de cada uma e diferente.
    """
    protocolo = so_digitos(item["protocolo"])
    if not protocolo:
        return None
    achados = banco(con).ler(
        """SELECT id, numero_titulo, nosso_numero, valor_centavos, chave_cenprot
             FROM pt_titulos
            WHERE digitos(coalesce(protocolo,'')) = %s ORDER BY id""", (protocolo,))
    if not achados:
        return None
    if len(achados) > 1:
        return {"id": achados[0]["id"],
                "numero_titulo": achados[0]["numero_titulo"],
                "divergencia":
                    "{} titulos desta casa tem o protocolo {} — o arquivo nao "
                    "diz qual deles e".format(len(achados), item["protocolo"])}

    achado = achados[0]
    nosso_arquivo = so_digitos(item["nosso_numero"])
    nosso_casa = so_digitos(achado["nosso_numero"])
    if nosso_arquivo and nosso_casa:
        if nosso_arquivo != nosso_casa:
            achado["divergencia"] = (
                "o protocolo {} bate, mas o nosso numero nao: o arquivo diz "
                "{} e o titulo desta casa e {}".format(
                    item["protocolo"], item["nosso_numero"],
                    achado["nosso_numero"]))
        return achado

    centavos = _centavos(item["valor"])
    if centavos is not None and achado["valor_centavos"]:
        if centavos != achado["valor_centavos"]:
            achado["divergencia"] = (
                "o protocolo {} bate, mas o valor nao: o arquivo diz "
                "R$ {:.2f} e o titulo desta casa e R$ {:.2f}".format(
                    item["protocolo"], centavos / 100,
                    achado["valor_centavos"] / 100))
        return achado

    achado["divergencia"] = (
        "o protocolo {} bate, e nao ha nosso numero nem valor para conferir se "
        "e o mesmo titulo".format(item["protocolo"]))
    return achado


def _centavos(valor) -> int | None:
    """`2007.8500` — o XML escreve com ponto e quatro casas."""
    try:
        return round(float(str(valor).replace(",", ".")) * 100)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------------ guardar


def guardar(con: Any, conteudo, *, comarca: str,
            cartorio: str) -> dict:
    """Preenche `chave_cenprot` nos titulos que casaram. ESCREVE.

    **NAO RECEBE `agora`, e isso foi correcao do primeiro ensaio.** Eu havia
    escrito `SET chave_cenprot=?, atualizado_em=?` — e `pt_titulos` **nao tem**
    coluna `atualizado_em`: ela tem `criado_em`, e nenhum modulo desta casa
    carimba atualizacao. O nome era plausivel, que e o que mais se parece com
    medicao sem ser; quem me corrigiu foi rodar contra o banco de verdade.
    Parametro que nao e usado e pior que parametro nenhum: ele promete um
    carimbo que ninguem escreve.

    **O QUE NAO CASA NAO DERRUBA O ARQUIVO** — a mesma regra do lote da
    remessa: um titulo sem par sao 174 que continuam sendo o trabalho do dia.

    **E NAO SOBRESCREVE CHAVE QUE JA ESTA LA.** Titulo que ja tem chave
    diferente vai para `divergem` e espera o oficial: a chave e como a Central
    conhece o titulo, e trocar a que ja foi usada num arquivo enviado faria os
    dois lados falarem de titulos diferentes com o mesmo nome.
    """
    conferencia = conferir(con, conteudo, comarca=comarca, cartorio=cartorio)
    if not conferencia["entram"]:
        raise CenprotError(
            "Nenhuma chave deste arquivo entra: dos {} titulos, {} ja tem a "
            "mesma chave, {} divergem e {} nao casam com titulo nenhum desta "
            "casa.".format(conferencia["total"], len(conferencia["ja_tem"]),
                           len(conferencia["divergem"]),
                           len(conferencia["fora"])))

    bd = banco(con)
    for linha in conferencia["entram"]:
        # A GUARDA DO `WHERE` REPETE A DE `conferir`, DE PROPOSITO: entre
        # conferir e gravar pode ter passado outro balcao. Onde a regra pode
        # morar no banco, ela mora no banco.
        bd.escrever(
            """UPDATE pt_titulos SET chave_cenprot = %s
                WHERE id = %s AND trim(coalesce(chave_cenprot,'')) = ''""",
            (linha["chave"], linha["titulo_id"]))
    return {**conferencia, "gravadas": len(conferencia["entram"])}


# ------------------------------------------------------------------ o outro lado


def titulos_sem_chave(con: Any, limite: int = 200) -> list[dict]:
    """Os titulos que a Central conhece por uma chave que a casa nao tem.

    E o par de `conferir`, do lado de ca: sem a chave, o titulo existe nos dois
    lugares e os dois nao sabem que e o mesmo.
    """
    return banco(con).ler(
        """SELECT id, protocolo, numero_titulo, nosso_numero, situacao
             FROM pt_titulos
            WHERE trim(coalesce(chave_cenprot,'')) = ''
              AND trim(coalesce(protocolo,'')) <> ''
            ORDER BY id DESC LIMIT %s""", (limite,))


def quantos_sem_chave(con: Any) -> dict:
    """Quantos tem chave, quantos nao tem, e quantos nem protocolo tem.

    OS TRES NUMEROS, E NAO UM. «Faltam 1.366» esconde que a maioria falta por
    um motivo que este modulo nao resolve — sem protocolo nao ha por onde
    casar, e o protocolo vem da carga do acervo.
    """
    linha = banco(con).um(
        """SELECT count(*)::int AS total,
                  sum(CASE WHEN trim(coalesce(chave_cenprot,'')) <> ''
                           THEN 1 ELSE 0 END)::int AS com_chave,
                  sum(CASE WHEN trim(coalesce(protocolo,'')) = ''
                           THEN 1 ELSE 0 END)::int AS sem_protocolo
             FROM pt_titulos""")
    total, com_chave, sem_protocolo = (linha["total"] or 0,
                                       linha["com_chave"] or 0,
                                       linha["sem_protocolo"] or 0)
    return {"total": total, "com_chave": com_chave,
            "sem_protocolo": sem_protocolo,
            "a_preencher": total - com_chave - sem_protocolo}


# ------------------------------------------------- as chaves que faltam
#
# A LISTA DO QUE FALTA, POR QUE FALTA E O QUE SE FARIA - 03/11/2026. Antes da
# correcao acima, o titulo de origem CENPROT ou MANUAL apontado aqui ficava sem
# chave; e o acervo do E-Oficio trouxe titulos que ja la nao tinham nenhuma.
# Sao problemas diferentes, e cada um tem um caminho:
#
#   - `calcular`: titulo NASCIDO AQUI (nao veio do acervo), ja apontado, sem
#     irmao com chave. Leva a chave que o apontamento lhe teria dado, com a
#     data do apontamento no fim.
#   - `copiar_do_irmao`: o outro titulo do mesmo protocolo tem chave - a mesma
#     regra de `_chave_dos_irmaos`.
#   - `decisao_do_oficial`: irmaos com chaves diferentes, ou pedido da CENPROT
#     cujo irmao e OUTRO pedido da Central. Nao se escolhe.
#   - `acervo_sem_chave`: veio do E-Oficio, e la tambem nao tinha. NAO SE
#     COMPOE: a chave, se a Central conhece o titulo, so vem do XML dela
#     (`conferir` / `guardar`).
#   - `sem_protocolo` e `nao_apontado`: nada a fazer agora; o apontamento da a
#     chave.
#
# SO LE. Quem grava e `gravar_chaves_que_faltam`, titulo a titulo, pelos ids
# que o oficial aprovou, sob a trava do apontamento.

_DO_ACERVO = "tbAvisoProtesto"


def _pedido_cenprot(linha) -> str:
    texto = str(linha.get("origem_chave") or "")
    return texto if texto.startswith("CENPROT-PEDIDO:") else ""


def chaves_que_faltam(con: Any) -> list[dict]:
    """Cada titulo sem chave, com a categoria e a chave que levaria. NAO GRAVA."""
    bd = banco(con)
    titulos = bd.ler(
        """SELECT t.id, t.origem, t.origem_chave, t.protocolo, t.situacao,
                  (SELECT min(a.data_ato) FROM pt_atos a
                    WHERE a.titulo_id = t.id AND a.tipo = 'APONTAMENTO')
                      AS apontado_em
             FROM pt_titulos t
            WHERE trim(coalesce(t.chave_cenprot,'')) = ''
            ORDER BY t.id""")
    try:
        casa = identidade_da_casa(_configuracao_da_casa(bd))
    except CenprotError:
        casa = None
    proximo = max((int(p["sequencial"]) for p in _chaves_gravadas(bd)),
                  default=0) + 1
    saida = []
    for t in titulos:
        linha = dict(t)
        protocolo = so_digitos(linha.get("protocolo"))
        linha.update(categoria="", chave_proposta=None, motivo="")
        if not protocolo:
            linha.update(categoria="sem_protocolo",
                         motivo="sem protocolo nao ha chave nem casamento")
        elif not linha.get("apontado_em"):
            linha.update(categoria="nao_apontado",
                         motivo="a chave nasce no apontamento")
        else:
            chave, em_duvida = _chave_dos_irmaos(bd, linha["id"], protocolo)
            irmaos = bd.ler(
                """SELECT origem_chave FROM pt_titulos
                    WHERE id <> %s AND digitos(coalesce(protocolo,'')) = %s""",
                (int(linha["id"]), protocolo))
            outro_pedido = _pedido_cenprot(linha) and any(
                _pedido_cenprot(i) and _pedido_cenprot(i) != _pedido_cenprot(linha)
                for i in irmaos)
            if em_duvida:
                linha.update(categoria="decisao_do_oficial",
                             motivo="irmaos do protocolo com chaves diferentes")
            elif chave and outro_pedido:
                linha.update(categoria="decisao_do_oficial", chave_proposta=chave,
                             motivo="o irmao com chave e outro pedido da Central")
            elif chave:
                linha.update(categoria="copiar_do_irmao", chave_proposta=chave,
                             motivo="mesmo protocolo, uma chave so")
            elif str(linha.get("origem_chave") or "").startswith(_DO_ACERVO):
                linha.update(categoria="acervo_sem_chave",
                             motivo="o E-Oficio nao tinha chave; so o XML da Central")
            elif casa is None:
                linha.update(categoria="decisao_do_oficial",
                             motivo="falta o IBGE ou o codigo CRA em Configuracoes")
            else:
                linha.update(categoria="calcular", chave_proposta=compor_chave(
                    ibge=casa["comarca"], sequencial=proximo,
                    cartorio=casa["cartorio"], data=linha["apontado_em"]),
                    motivo="nasceu aqui e o apontamento nao lhe deu chave")
                proximo += 1
        saida.append(linha)
    return saida


def gravar_chaves_que_faltam(con: Any, ids) -> list[dict]:
    """Grava a chave proposta NOS IDS DADOS, e so neles. ESCREVE.

    So `calcular` e `copiar_do_irmao`; a lista e refeita sob a trava, e a chave
    calculada e a do momento. Nunca sobrescreve: o `WHERE` repete a guarda.
    Quem chama confirma ou desfaz a transacao.
    """
    pedidos = {int(i) for i in ids}
    if not pedidos:
        raise CenprotError("Diga quais titulos: nenhum id foi dado.")
    bd = banco(con)
    bd.travar("pt_titulos.chave_cenprot")
    gravados = []
    for linha in chaves_que_faltam(con):
        if linha["id"] not in pedidos:
            continue
        if linha["categoria"] not in ("calcular", "copiar_do_irmao"):
            raise CenprotError(
                "O titulo {} e `{}` ({}): nao se grava por aqui.".format(
                    linha["id"], linha["categoria"], linha["motivo"]))
        chave = linha["chave_proposta"]
        if linha["categoria"] == "calcular":
            # O PROXIMO DO MOMENTO, um por vez: a proposta da lista conta com
            # todos os `calcular`, e o oficial pode aprovar so alguns.
            casa = identidade_da_casa(_configuracao_da_casa(bd))
            chave = proxima_chave(bd, data=linha["apontado_em"],
                                  comarca=casa["comarca"], cartorio=casa["cartorio"])
        bd.escrever(
            """UPDATE pt_titulos SET chave_cenprot = %s
                WHERE id = %s AND trim(coalesce(chave_cenprot,'')) = ''""",
            (chave, linha["id"]))
        gravados.append({**linha, "chave_gravada": chave})
    faltou = pedidos - {g["id"] for g in gravados}
    if faltou:
        raise CenprotError("Sem chave a gravar: {}.".format(sorted(faltou)))
    return gravados


# --------------------------------------- a chave que a Central ja tem (PR006)
#
# **A UNICA EXCECAO A "CHAVE GRAVADA NUNCA MUDA", e so pela mao do oficial.**
# Medido em 25/11/2026, na listagem da Consulta de Titulos do portal: centenas
# de titulos do acervo do E-Oficio estao na Central, protestados, com OUTRA
# chave. A que a carga gravou aqui foi composta pelo E-Oficio a partir do
# contador interno dele e nunca foi a da Central. Quem procura pela nossa nao
# acha o titulo; mandar o P com ela criaria um segundo titulo la.
#
# A regra existe para que os dois lados nao chamem titulos diferentes pelo
# mesmo nome. Aqui a troca faz o contrario: devolve ao titulo o nome que a
# Central ja usa. Por isso ela nao calcula nem adivinha nada. Recebe de quem
# conferiu os pares titulo -> chave antiga -> chave da Central, e so grava se
# TODOS passarem nas guardas. Se um falha, nenhum se grava.


def trocar_pela_chave_da_central(con: Any, pares) -> list[dict]:
    """Grava a chave da Central no lugar da nossa, NOS PARES DADOS. ESCREVE.

    `pares` sao dicts com `titulo_id`, `chave_atual` (a que esta gravada aqui,
    vazia se nao ha) e `chave_central` (a que a Central mostra). As guardas:

    - a chave da Central tem a forma, e o IBGE e o cartorio sao desta casa;
    - nenhum titulo nem chave da Central se repete na lista;
    - a chave gravada hoje e a `chave_atual` dita (se outro balcao a mudou
      depois da conferencia, a lista esta velha);
    - a chave da Central nao e de outro titulo daqui;
    - nenhum titulo fora da lista tem a chave antiga (o irmao do mesmo
      protocolo ficaria com o nome velho).

    Tudo e conferido antes da primeira escrita, sob a mesma trava das outras
    gravacoes de chave. Quem chama confirma ou desfaz a transacao.
    """
    pares = [{"titulo_id": int(p["titulo_id"]),
              "chave_atual": so_digitos(p.get("chave_atual")),
              "chave_central": so_digitos(p.get("chave_central"))}
             for p in pares]
    if not pares:
        raise CenprotError("Diga quais titulos: a lista de pares esta vazia.")
    bd = banco(con)
    bd.travar("pt_titulos.chave_cenprot")
    casa = identidade_da_casa(_configuracao_da_casa(bd))

    problemas: list[str] = []
    ids = [p["titulo_id"] for p in pares]
    novas = [p["chave_central"] for p in pares]
    for repetido in sorted({i for i in ids if ids.count(i) > 1}):
        problemas.append(f"o titulo {repetido} aparece mais de uma vez")
    for repetida in sorted({c for c in novas if novas.count(c) > 1}):
        problemas.append(f"a chave {repetida} aparece para mais de um titulo")

    for p in pares:
        tid, antiga, nova = p["titulo_id"], p["chave_atual"], p["chave_central"]
        partes = decompor_chave(nova)
        if not partes:
            problemas.append(f"titulo {tid}: a chave da Central `{nova}` nao tem 23 digitos")
            continue
        if partes["ibge"] != casa["comarca"] or partes["cartorio"] != casa["cartorio"]:
            problemas.append(f"titulo {tid}: a chave `{nova}` e de outra comarca ou cartorio")
            continue
        linha = bd.um("SELECT chave_cenprot FROM pt_titulos WHERE id = %s FOR UPDATE",
                      (tid,))
        if linha is None:
            problemas.append(f"titulo {tid}: nao existe")
            continue
        gravada = so_digitos(linha["chave_cenprot"])
        if gravada != antiga:
            problemas.append(f"titulo {tid}: a chave gravada e `{gravada}`, e nao "
                             f"`{antiga}` como diz a lista")
            continue
        if gravada == nova:
            problemas.append(f"titulo {tid}: ja tem a chave da Central")
            continue
        outro = bd.um("""SELECT id FROM pt_titulos
                          WHERE chave_cenprot = %s AND NOT (id = ANY(%s))
                          LIMIT 1""", (nova, ids))
        if outro:
            problemas.append(f"titulo {tid}: a chave `{nova}` ja e do titulo {outro['id']}")
        if antiga:
            irmao = bd.um("""SELECT id FROM pt_titulos
                              WHERE chave_cenprot = %s AND NOT (id = ANY(%s))
                              LIMIT 1""", (antiga, ids))
            if irmao:
                problemas.append(f"titulo {tid}: o titulo {irmao['id']} tem a mesma "
                                 f"chave antiga e nao esta na lista")
    if problemas:
        raise CenprotError("Nenhuma chave foi trocada. " + "; ".join(problemas) + ".")

    trocados = []
    for p in pares:
        feito = bd.escrever(
            """UPDATE pt_titulos SET chave_cenprot = %s
                WHERE id = %s AND trim(coalesce(chave_cenprot, '')) = %s
            RETURNING id""",
            (p["chave_central"], p["titulo_id"], p["chave_atual"]))
        if not feito:
            raise CenprotError(f"O titulo {p['titulo_id']} mudou durante a troca; "
                               "nada foi gravado.")
        trocados.append(dict(p))
    return trocados


# ------------------------------------------------- o arquivo de emolumentos
#
# O QUE O DEVEDOR PAGA PARA LIMPAR O NOME, e a Central publica para ele saber
# antes de vir ao balcao. Sao dois valores por titulo: **retirada** (paga antes
# de o protesto ser lavrado) e **cancelamento** (paga depois).
#
# O FORMATO E O MAIS SIMPLES DE TODOS os arquivos deste modulo — seis campos
# separados por `|`, com linha de cabecalho:
#
#   nm_chave|vl_retirada|vl_cancelamento|cd_ibge|nr_cartorio|dt_movimento
#   21987650120701501241219|96.54|248.26|2198765|01|20260831
#
# **E OS VALORES SE EXPLICARAM EM 01/09/2026**, depois de o oficial gerar o
# arquivo do ANO INTEIRO (375 titulos, dez/24 a dez/25) e um print da tela de
# orcamento do E-Oficio. Medido contra ele: **166 de 173** titulos que deu para
# casar com o acervo batem NO CENTAVO, nos dois valores.
#
#   retirada     = 82,64  + faixa 17.4 (pelo valor do titulo)
#   cancelamento = 224,68 + faixa 17.1 (pelo valor do titulo)
#
# **E as duas faixas sao o que a norma diz que sao**: o item 17.4 e «quando,
# apos o apontamento e antes ou depois da intimacao, ocorrer a **liquidacao do
# titulo ou a desistencia**» — a retirada; e o 17.1 e «**protesto** de titulo de
# credito (sobre o valor do titulo)» — o que se cancela. As fronteiras batem no
# centavo: R$ 220,00 cai na 17.4.2 (68,03 a 220,07) e R$ 233,25 na 17.4.3
# (220,08 a 413,47), e o preco muda exatamente ali.
#
# **AS CONSTANTES NAO SE DECOMPOEM, E EU DISSE QUE SIM.** Escrevi que cada uma
# fechava de um jeito so, a partir dos seis itens do print — e a unicidade vinha
# de eu ter escolhido os seis. Com todos os 18 itens fixos do grupo 17 sao
# **9 combinacoes** para os 82,64 e **42** para os 224,68. Somar itens de tabela
# ate dar o numero sempre fecha: e a armadilha da busca exaustiva que ja falhou
# no verificador do boleto e no da matricula de 32 digitos, e ali eu soube
# parar.
#
# Quem me desmentiu foi `tbAvisoProtesto.curArquivamento_Valor`, que o oficial
# mandou procurar: ela e **zero nos 167 titulos que casei**, e o preco deles
# carrega a constante inteira. Logo a constante nao e arquivamento.

# E A DECOMPOSICAO SE CONFIRMOU — pelo arquivo de EDITAL, que nomeia os itens.
#
# Eu tinha proposto esta receita a partir do print do orcamento, depois me
# corrigi dizendo que era numerologia (9 somas dao 82,64), e a correcao e que
# estava errada: `E140826.XML` traz, por titulo, um bloco `<custas>` com um
# `<encargo>` por item, **com o nome por extenso**. Nao e busca combinatoria:
# e o E-Oficio dizendo o que cobrou.
#
#   <encargo><nome>Distribuicao extrajudicial de titulos…</nome><valor>11.85</valor>
#   <encargo><nome>Intimacao ou edital por titulo…</nome><valor>10.58</valor>
#   <encargo><nome>Quando, apos o apontamento (…) liquidacao…</nome><valor>17.93</valor>
#   <encargo><nome>Arquivamento, por folha do documento</nome><valor>26.76</valor>
#   <encargo><nome>Diligencia para entrega de intimacao</nome><valor>26.02</valor>
#
# **O ARQUIVO DE EDITAL ESCREVE OS ITENS SEM O FERRFIS**, e e isso que explica
# a diferenca: 11,85 = 11,96 − 0,11; 17,93 = 18,09 − 0,16. Reconstruido item a
# item, ele bate em **6 de 6** titulos, no centavo. O arquivo de EMOLUMENTOS,
# esse, leva o total inteiro.
#
# **E O `17.9` E POR FOLHA**: 26,76 = 4 x 6,69. Os titulos do edital tem
# QUATRO folhas; os do arquivo de emolumentos do ano tem CINCO (166 de 173).
# Nao e contradicao — e o que a norma diz que o item e.
#
# TERCEIRA VEZ NESTE FIO QUE MAIS DADO MUDA A CONCLUSAO, e a segunda em que a
# correcao que eu fiz era pior que o original. **Quando a duvida for entre
# «medi errado» e «nao ha como saber», o caminho e pedir outro arquivo.**

# Os itens, medidos e nomeados. A constante NAO e mais escrita: ela se calcula
# da tabela, e por isso acompanha a proxima vigencia sozinha.
ITENS_FIXOS_DA_RETIRADA = ("17.7", "17.2", "17.10.1")
ITEM_POR_FOLHA = "17.9"
ITENS_A_MAIS_DO_CANCELAMENTO = ("17.3", "17.5.1", "17.5.1")   # a certidao, 2x
FOLHAS_ARQUIVADAS = 5           # medido no arquivo do ano: 166 de 173

# O que a conta TEM de dar na vigencia em que foi medida. Se um dia divergir,
# o teste fica vermelho — que e melhor que o arquivo sair errado calado.
CONSTANTE_RETIRADA_MEDIDA = 8264
CONSTANTE_CANCELAMENTO_MEDIDA = 22468
VIGENCIA_MEDIDA = 10022
FAIXA_DA_RETIRADA = "17.4"
FAIXA_DO_CANCELAMENTO = "17.1"

CABECALHO_EMOLUMENTOS = ("nm_chave|vl_retirada|vl_cancelamento|cd_ibge"
                         "|nr_cartorio|dt_movimento")


def _faixas(con: Any, grupo: str, vigencia: int) -> list[tuple]:
    """As bandas de valor de um item, em centavos. So LE."""
    def centavos(texto) -> int:
        return round(float(str(texto).replace(".", "").replace(",", ".")) * 100)

    linhas = banco(con).ler(
        """SELECT de, ate, total FROM cx_faixas
            WHERE vigencia = %s AND codigo_tj ILIKE %s ORDER BY id""",
        (vigencia, grupo + ".%"))
    return [(centavos(r["de"]), centavos(r["ate"]), centavos(r["total"]))
            for r in linhas]


def _preco_do_item(con: Any, codigo_tj: str,
                   vigencia: int) -> int | None:
    """O total de um item da tabela, em centavos — com os quatro fundos."""
    def centavos(texto) -> int:
        return round(float(str(texto).replace(".", "").replace(",", ".")) * 100)

    linha = banco(con).um(
        """SELECT v.total FROM cx_servicos s
             JOIN cx_servico_valores v ON v.servico = s.codigo
            WHERE v.vigencia = %s AND s.codigo_tj = %s
            ORDER BY v.id LIMIT 1""",
        (vigencia, codigo_tj))
    return centavos(linha["total"]) if linha and linha["total"] else None


def constantes(con: Any, vigencia: int) -> dict:
    """A parte FIXA dos dois precos, somada da tabela. So LE.

    **NAO SE ESCREVE O NUMERO: SOMA-SE.** Escrito, ele ficaria parado na
    vigencia em que foi medido, e o arquivo publicaria na Central o preco do
    ano passado no dia em que o TJMA mudasse a tabela — sem ninguem perceber,
    porque um numero fixo nao tem como avisar que envelheceu.

    Devolve `None` no que a tabela nao souber responder: item que falta e
    tabela carregada pela metade, e ali o certo e parar.
    """
    fixos = [_preco_do_item(con, c, vigencia) for c in ITENS_FIXOS_DA_RETIRADA]
    folha = _preco_do_item(con, ITEM_POR_FOLHA, vigencia)
    a_mais = [_preco_do_item(con, c, vigencia)
              for c in ITENS_A_MAIS_DO_CANCELAMENTO]
    if None in fixos or folha is None:
        return {"retirada": None, "cancelamento": None, "faltando": True}
    retirada = sum(fixos) + folha * FOLHAS_ARQUIVADAS
    if None in a_mais:
        return {"retirada": retirada, "cancelamento": None, "faltando": True}
    return {"retirada": retirada, "cancelamento": retirada + sum(a_mais),
            "faltando": False}


def precos_do_titulo(con: Any, valor_centavos: int, *,
                     vigencia: int) -> dict:
    """O que o devedor paga para retirar e para cancelar. So LE.

    **A FAIXA E PELO VALOR DO TITULO**, e valor sem faixa nao devolve zero:
    devolve `None`, e quem chama trata. Zero num arquivo de precos e uma
    afirmacao — «nao custa nada» —, e o devedor viria ao balcao com ela.
    """
    base = constantes(con, vigencia)
    r = c = None
    if base["retirada"] is not None:
        for de, ate, total in _faixas(con, FAIXA_DA_RETIRADA, vigencia):
            if de <= valor_centavos <= ate:
                r = base["retirada"] + total
                break
    if base["cancelamento"] is not None:
        for de, ate, total in _faixas(con, FAIXA_DO_CANCELAMENTO, vigencia):
            if de <= valor_centavos <= ate:
                c = base["cancelamento"] + total
                break
    return {"retirada": r, "cancelamento": c}


def _reais(centavos: int) -> str:
    """`96.54` — o arquivo usa PONTO decimal, e nao virgula.

    Medido nas 375 linhas: `138.96`, `319.54`. Escrever no formato brasileiro
    faria a Central ler outro numero, ou nenhum.
    """
    return f"{centavos // 100}.{centavos % 100:02d}"


def nome_do_arquivo(*, uf: str, comarca: str, cartorio: str, data: str,
                    sequencial: int = 1) -> str:
    """`MA-2198765-01-E-20260831-01.txt` — a forma medida do nome.

    A letra **E** e a do arquivo de emolumentos; o de protestados leva **P**.
    """
    return (f"{uf}-{so_digitos(comarca)}-{so_digitos(cartorio)}-E-"
            f"{so_digitos(data)}-{sequencial:02d}.txt")


def titulos_do_arquivo(con: Any) -> list[dict]:
    """Os titulos que entram: **protesto vivo, e com chave da Central**.

    MEDIDO NO ARQUIVO REAL: os 173 que deu para casar sao todos `snProtestado=1`
    e `snCanceladoProtesto=0` — **protesto lavrado e ainda nao cancelado**. Faz
    sentido: o arquivo diz ao devedor quanto custa limpar o nome, e nao ha o que
    limpar num titulo que nunca foi protestado nem num que ja foi cancelado.

    **E SEM A CHAVE NAO HA LINHA**, porque ela e o primeiro campo. E por isso
    que este arquivo depende do importador do XML: e la que a chave entra.
    """
    return banco(con).ler(
        """SELECT id, chave_cenprot, valor_centavos, numero_titulo, protocolo
             FROM pt_titulos
            WHERE situacao = 'PROTESTADO'
              AND trim(coalesce(chave_cenprot,'')) <> ''
            ORDER BY chave_cenprot, id""")


def gerar_emolumentos(con: Any, *, comarca: str, cartorio: str,
                      uf: str, data: str, sequencial: int = 1) -> dict:
    """Monta o arquivo de emolumentos do CENPROT. So LE.

    **ELE SEGUE A TABELA DO DIA, e isso mudou depois de o oficial subir o
    arquivo de edital.** Enquanto a receita da constante era desconhecida, este
    modulo **recusava** gerar em qualquer vigencia que nao a 10022 — porque um
    numero fixo publicaria na Central o preco do ano passado. Agora a constante
    se **soma da tabela** (`constantes`), e acompanha a virada sozinha.

    **O QUE FICA GUARDADO E A CONFERENCIA**: ha teste que exige a soma bater
    com os valores medidos na 10022. Se um dia divergir, o vermelho aparece
    aqui e nao no balcao.

    **O QUE NAO TEM FAIXA NAO VIRA LINHA COM ZERO** — sai da lista com o
    motivo. Zero num arquivo de precos e uma afirmacao: «nao custa nada».

    **UMA LINHA POR CHAVE** — 30/10/2026. A CDA com dois devedores sao dois
    titulos aqui, com a mesma chave, e o arquivo saia com 32 chaves repetidas.
    Medido no arquivo real do E-Oficio de 31/08/2026: 375 linhas, 375 chaves, e
    as 25 chaves de dois titulos que estao nele aparecem uma vez cada. Se os
    precos do par divergirem, nao se escolhe um: a chave fica fora, com o motivo.
    """
    # A EXCECAO DE `custas` NAO ATRAVESSA ESTE MODULO. Quem chama aqui trata
    # `CenprotError`; obrigar a rota a conhecer tambem a de custas e como uma
    # rota deixa de tratar um erro de regra e devolve HTTP 500 ao balcao.
    try:
        vigente = custas.vigencia_do_dia(con, data)
    except custas.CustasError as erro:
        raise CenprotError(str(erro)) from erro
    vigencia = int(vigente["codigo"])
    if constantes(con, vigencia)["faltando"]:
        raise CenprotError(
            f"A tabela de emolumentos {vigencia} nao tem todos os itens que "
            f"este arquivo cobra ({', '.join(ITENS_FIXOS_DA_RETIRADA)}, "
            f"{ITEM_POR_FOLHA}, "
            f"{', '.join(sorted(set(ITENS_A_MAIS_DO_CANCELAMENTO)))}). "
            f"Importe a tabela do sistema antigo de novo antes de gerar — arquivo de "
            f"precos com item faltando publica na Central um valor menor que o "
            f"que a casa cobra.")

    por_chave: dict[str, list[dict]] = {}
    for t in titulos_do_arquivo(con):
        por_chave.setdefault(str(t["chave_cenprot"]).strip(), []).append(t)

    linhas, fora = [], []
    for chave, grupo in por_chave.items():
        com_preco = [(t, precos_do_titulo(con, int(t["valor_centavos"] or 0),
                                          vigencia=vigencia)) for t in grupo]
        sem_faixa = [t for t, p in com_preco
                     if p["retirada"] is None or p["cancelamento"] is None]
        if sem_faixa:
            for t in grupo:
                fora.append({**t, "motivo": (
                    f"o valor R$ {(t['valor_centavos'] or 0) / 100:.2f} "
                    f"nao cai em nenhuma faixa da tabela" if t in sem_faixa else
                    f"a chave {chave} e a mesma de um titulo sem faixa na tabela, "
                    f"e sai uma linha so por chave")})
            continue
        precos = {(p["retirada"], p["cancelamento"]) for _, p in com_preco}
        if len(precos) > 1:
            ids = ", ".join(str(t["id"]) for t in grupo)
            for t in grupo:
                fora.append({**t, "motivo": (
                    f"os titulos {ids} tem a mesma chave {chave} e precos "
                    f"diferentes, e o arquivo leva uma linha so por chave: confira "
                    f"o valor de cada um")})
            continue
        retirada, cancelamento = precos.pop()
        linhas.append("|".join((
            chave, _reais(retirada), _reais(cancelamento), so_digitos(comarca),
            so_digitos(cartorio), so_digitos(data))))

    # FIM DE LINHA CRLF, E SEM BOM — medido no arquivo real, byte a byte. O
    # `\n` sozinho pareceria igual em qualquer editor daqui e chegaria
    # diferente na Central, que e o pior tipo de diferenca: a que so aparece
    # do lado de la.
    return {"nome": nome_do_arquivo(uf=uf, comarca=comarca, cartorio=cartorio,
                                    data=data, sequencial=sequencial),
            "conteudo": "\r\n".join([CABECALHO_EMOLUMENTOS, *linhas]) + "\r\n",
            "linhas": len(linhas), "fora": fora,
            "vigencia": vigencia}


def frase_do_que_ficou_fora(arquivo: dict) -> str:
    """A frase da tela sobre o titulo que nao entrou no arquivo. So calcula.

    O arquivo sai de download ou vai direto a Central: sem esta frase, o que
    ficou de fora so existiria numa contagem da auditoria.
    """
    fora = arquivo.get("fora") or []
    if not fora:
        return ""
    return (f"{len(fora)} titulo(s) ficaram de fora de {arquivo['nome']}: "
            + "; ".join(f"#{t['id']} — {t['motivo']}" for t in fora[:5])
            + (f"; e mais {len(fora) - 5}" if len(fora) > 5 else "") + ".")


# ------------------------------------------- o EDITAL ELETRONICO do CENPROT
#
# O TERCEIRO ARQUIVO, medido em 01/09/2026 nos dois exemplares que o oficial
# salvou. Ele e o que se MANDA para a Central publicar o edital — e nao se
# confunde com `protesto_aviso`, que lavra o ATO. Aqui so se escreve o arquivo.
#
#   Edital_Eletronico_2198765_14082026_001.xml
#   ^nome fixo         ^comarca ^DDMMAAAA      ^sequencial
#
# CADA `<edital>` TEM OS MESMOS 18 CAMPOS, em 6 de 6 — uma forma so.
#
# **O `documento` VAI COM MASCARA** (`000.000.020-54`), ao contrario de todo o
# resto deste modulo. E a unica coisa deste arquivo que contraria o costume da
# casa, e por isso esta escrita aqui: quem puser `so_digitos` ali quebra o
# arquivo sem ver.
#
# **E O VALOR VAI DE DUAS FORMAS, NO MESMO REGISTRO**: `valortitulo` com
# VIRGULA (`243,4400`) e `valorfinal` com PONTO (`243.4400`), os dois com
# quatro casas. Nao e engano do exemplar: e assim nos 6.
#
# **`finalidade` E O MOTIVO DA NAO-ENTREGA**, literal do catalogo do E-Oficio:
# «Falecido» (codigo 4) e «Ausente» (11) sao os dois que aparecem, e os dois
# estao em `tbMotivoNEntrega.strMotivo` com essa grafia. E o que justifica o
# edital existir — sem ele, a Central publica sem dizer por que.
#
# **E `numerotitulo` E O NUMERO DO TITULO, e nao o nosso numero** — decidido
# por UM titulo, o unico dos seis em que os dois diferem: o protocolo
# 2608110001 tem numero `00123` e nosso numero `009620400000035`, e o edital
# publica **`00123`**. Nos outros cinco os dois sao iguais e nao decidiriam
# nada. **Um caso que separa vale mais que cinco que concordam.**

CAMPOS_DO_EDITAL = ("nome", "documento", "cep", "numres", "bairro", "cidade",
                    "estado", "numerotitulo", "valortitulo", "emissaotitulo",
                    "vencimentotitulo", "Especie", "Protocolo",
                    "dataApresentacao", "valorfinal", "nomecredor",
                    "doccredor", "finalidade")


def _mascara_do_documento(numero, tipo) -> str:
    """`000.000.020-54` — o edital vai COM mascara, e so ele.

    NAO SE INVENTA A MASCARA PELO TAMANHO: quem diz se e CPF ou CNPJ e o
    `documento_tipo` do devedor, que a carga ja traz medido do acervo — «o tipo
    diz onde esta o documento, e nao o tamanho do que esta escrito». Documento
    que nao tem o tamanho da sua especie sai **como esta**: melhor um numero
    cru que um numero remontado errado.
    """
    d = so_digitos(numero)
    especie = str(tipo or "").strip().upper()
    if especie in ("CPF", "F") and len(d) == 11:
        return f"{d[0:3]}.{d[3:6]}.{d[6:9]}-{d[9:11]}"
    if especie in ("CNPJ", "J") and len(d) == 14:
        return f"{d[0:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:14]}"
    return str(numero or "").strip()


def _valor_do_edital(centavos, *, separador: str) -> str:
    """`243,4400` e `243.4400` — quatro casas, e os dois no mesmo registro."""
    inteiro, resto = divmod(int(centavos or 0), 100)
    return f"{inteiro}{separador}{resto:02d}00"


def nome_do_edital(*, comarca: str, dia: str, sequencial: int = 1) -> str:
    """`Edital_Eletronico_2198765_14082026_001.xml` — a forma medida.

    A data vai **DDMMAAAA**, ao contrario do arquivo de emolumentos, que a
    escreve AAAAMMDD. Sao dois arquivos da mesma Central com duas convencoes, e
    trocar uma pela outra faz o nome parecer certo e a data ficar errada.
    """
    d = str(dia)[:10].split("-")
    return (f"Edital_Eletronico_{so_digitos(comarca)}_"
            f"{d[2]}{d[1]}{d[0]}_{sequencial:03d}.xml")


def _motivo_do_edital(con: Any, titulo_id: int) -> str:
    """Por que este titulo foi a edital. So LE.

    Sai do ato de INTIMACAO por edital, onde a carga guardou o motivo do
    acervo. **Sem motivo o campo fica VAZIO, e nao inventado** — a Central
    publica assim mesmo, e um motivo errado no edital afirma sobre a pessoa
    uma coisa que ninguem apurou.
    """
    bd = banco(con)
    linha = bd.um(
        """SELECT detalhe_json FROM pt_atos
            WHERE titulo_id = %s AND tipo = 'INTIMACAO'
            ORDER BY id DESC LIMIT 1""", (int(titulo_id),))
    if not linha:
        return ""
    try:
        detalhe = json.loads(linha["detalhe_json"] or "{}")
    except (TypeError, ValueError):
        detalhe = {}
    motivo = str(detalhe.get("motivo") or "").strip()
    if motivo:
        return motivo
    # O EDITAL QUE ESTE SISTEMA PUBLICA guarda o motivo no AVISO, e não no ato
    # — achado em 15/10/2026, ao levar o motivo ao XML diário: até aqui o
    # edital eletrônico dos editais novos sairia com este campo vazio. Ele
    # vem do catálogo medido (`tbMotivoNEntrega`), como «Ausente».
    import protesto_aviso as AV
    aviso = bd.um(
        """SELECT motivo FROM pt_avisos WHERE titulo_id = %s AND
               situacao = 'EDITAL' AND motivo IS NOT NULL
            ORDER BY id DESC LIMIT 1""", (int(titulo_id),))
    return AV.motivo_rotulo(aviso["motivo"]) if aviso else ""


def gerar_edital_eletronico(con: Any, *, dia: str,
                            comarca: str, sequencial: int = 1) -> dict:
    """Monta o XML do edital eletronico do dia. So LE.

    A FONTE SAO OS EDITAIS JA PUBLICADOS NAQUELE DIA — `pt_editais` —, e nao
    uma lista de «quem precisa de edital». O ato vem antes do arquivo: publicar
    e do modulo do aviso, que numera, congela o teor e o amarra ao aviso. Aqui
    so se escreve o que ja foi lavrado.

    **TITULO SEM DEVEDOR NAO VIRA REGISTRO EM BRANCO** — sai da lista com o
    motivo. O edital identifica uma pessoa; um registro sem nome publicaria um
    aviso sobre ninguem.
    """
    import protesto_aviso as PA

    bd = banco(con)
    linhas, fora = [], []
    # O EDITAL SUSPENSO NAO SOBE (regra do oficial, 30/11/2026): sem o
    # comprovante da tentativa de entrega, a entrega infrutifera nao esta
    # provada. Sai da lista com o motivo, como o titulo sem devedor.
    livres, suspensos = PA.separar_suspensos(con, PA.editais_do_dia(con, dia))
    for e in suspensos:
        fora.append({"edital": e["numero"], "titulo_id": e["titulo_id"],
                     "motivo": e["motivo_da_suspensao"], "suspenso": True})
    for e in livres:
        t = bd.um(
            """SELECT id, numero_titulo, especie, protocolo, valor_centavos,
                      data_emissao, data_vencimento, cedente_nome,
                      cedente_documento
                 FROM pt_titulos WHERE id = %s""", (e["titulo_id"],))
        d = bd.um(
            """SELECT nome, documento_tipo, documento_numero, bairro, cep,
                      cidade, uf FROM pt_devedores
                WHERE titulo_id = %s ORDER BY id LIMIT 1""",
            (e["titulo_id"],))
        if t is None or d is None or not str(d["nome"] or "").strip():
            fora.append({"edital": e["numero"], "titulo_id": e["titulo_id"],
                         "motivo": "o titulo nao tem devedor com nome, e o "
                                   "edital identifica uma pessoa"})
            continue
        campos = {
            "nome": d["nome"],
            "documento": _mascara_do_documento(d["documento_numero"],
                                               d["documento_tipo"]),
            "cep": so_digitos(d["cep"]),
            "numres": "",
            "bairro": d["bairro"],
            "cidade": d["cidade"],
            "estado": d["uf"],
            "numerotitulo": t["numero_titulo"],
            "valortitulo": _valor_do_edital(t["valor_centavos"],
                                            separador=","),
            "emissaotitulo": str(t["data_emissao"] or "")[:10],
            "vencimentotitulo": str(t["data_vencimento"] or "")[:10],
            "Especie": t["especie"],
            "Protocolo": t["protocolo"],
            "dataApresentacao": str(e["publicado_em"] or "")[:10],
            "valorfinal": _valor_do_edital(t["valor_centavos"],
                                           separador="."),
            "nomecredor": t["cedente_nome"],
            "doccredor": t["cedente_documento"],
            "finalidade": _motivo_do_edital(con, e["titulo_id"]),
        }
        corpo = []
        for campo in CAMPOS_DO_EDITAL:
            valor = escape(str(campos.get(campo) or "").strip())
            # CAMPO VAZIO SAI FECHADO EM SI (`<numres />`), que e como o
            # arquivo real escreve os seis `numres` e os dois `doccredor`.
            corpo.append(f"      <{campo}>{valor}</{campo}>" if valor
                         else f"      <{campo} />")
        linhas.append("    <edital>\r\n" + "\r\n".join(corpo)
                      + "\r\n    </edital>")

    conteudo = ('<?xml version="1.0" encoding="utf-8"?>\r\n  <editais>\r\n'
                + "\r\n".join(linhas) + ("\r\n" if linhas else "")
                + "  </editais>\r\n")
    return {"nome": nome_do_edital(comarca=comarca, dia=dia,
                                   sequencial=sequencial),
            "conteudo": conteudo, "editais": len(linhas), "fora": fora}
