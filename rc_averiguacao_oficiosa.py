"""O ofício de remessa ao juiz da averiguação oficiosa de paternidade (RC014).

    «Em registro de nascimento de menor apenas com a maternidade estabelecida,
     o oficial remeterá ao juiz certidão integral do registro e o nome e
     prenome, profissão, identidade e residência do suposto pai, a fim de ser
     averiguada oficiosamente a procedência da alegação.»
     — Lei nº 8.560/1992, art. 2º, caput

O QUE FALTAVA (RC012 → RC014, aprovado pelo titular em 05/12/2026)
    O termo de alegação nascia com o assento (`rc_paternidade`) e a ficha
    guardava o número do PJe, mas o papel que vai ao juiz — o ofício, com o
    termo e a certidão integral — era feito fora do sistema.

O QUE ESTE MÓDULO FAZ
    1. monta o ofício pelo papel `RC_OFICIO_AVERIGUACAO_PATERNIDADE`, editável
       em Modelos, com o que a casa sabe: serventia, registro, mãe, suposto
       pai (do termo gravado), data da conferência da via assinada. O que não
       sabe (o número do ofício, se o balcão não deu) sai como linha;
    2. junta a cópia do termo gravado e a CERTIDÃO INTEGRAL do registro como
       DOCUMENTO DE REMESSA: sem selo, sem folha de segurança, sem número de
       certidão — não é certidão emitida ao público. A via selada, se o
       titular a quiser, sai pela ficha, com a linha da remessa (abaixo);
    3. passa a certidão pela TRAVA DO INTEIRO TEOR (RC011): a remessa ganha
       uma linha em `rc_requerimentos_inteiro_teor` (tipo REMESSA_JUDICIAL),
       com auditoria; e a matéria reservada ao juiz, se houver, não impede —
       o destinatário é o próprio juízo (`RCRIT.ordem_judicial`).

O QUE ELE NÃO FAZ
    Não remete (a remessa é do balcão, pelo PJe), não sela, não emite certidão
    e não exige que o ofício saia daqui: quem remete por outro papel registra
    a remessa do mesmo jeito. Só exige, como `rc_paternidade.registrar_remessa`,
    a via assinada do termo.
"""
from __future__ import annotations

import hashlib
import html
import re
from typing import Any
from xml.sax.saxutils import escape

import rc_paternidade as RP
import rc_requerimento_inteiro_teor as RCRIT
from bd_nativo import banco

CHAVE_DO_PAPEL = "RC_OFICIO_AVERIGUACAO_PATERNIDADE"
#: A frase que troca o «a pedido de parte interessada» da introdução da
#: certidão: na remessa ninguém pediu — a lei mandou.
PECA_DE_OFICIO = f"{CHAVE_DO_PAPEL}__de_oficio"
#: O aviso no alto da certidão integral que vai com o ofício.
PECA_DOCUMENTO_DE_REMESSA = f"{CHAVE_DO_PAPEL}__documento_de_remessa"
#: O título da cópia do termo que vai junto.
PECA_COPIA_DO_TERMO = f"{CHAVE_DO_PAPEL}__copia_do_termo"

EM_BRANCO = "_" * 30
EM_BRANCO_CURTO = "_" * 10
NAO_INFORMADO = "não informado pela declarante"

#: O que a introdução padrão da certidão diz e a remessa troca.
_A_PEDIDO = "a pedido de parte interessada"


class AveriguacaoError(ValueError):
    """Erro de regra, com mensagem pronta para o balcão."""


def _limpo(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _data_br(valor: Any) -> str:
    return RP.data_do_balcao(valor)


def juizo_sugerido(sv: dict) -> str:
    """O juízo que o formulário sugere: a comarca da serventia. Só calcula."""
    cidade, uf = _limpo(sv.get("ri_cidade")), _limpo(sv.get("ri_uf"))
    if cidade:
        return f"Comarca de {cidade}{'/' + uf if uf else ''}"
    return ""


def _onde(lugar: dict) -> str:
    livro = _limpo(lugar.get("livro") or lugar.get("livro_numero"))
    folha = _limpo(lugar.get("folha"))
    termo = _limpo(lugar.get("termo"))
    return (f"Livro A n.º {livro or EM_BRANCO_CURTO}, folha "
            f"{folha or EM_BRANCO_CURTO}, termo {termo or EM_BRANCO_CURTO}")


# ------------------------------------------------------------- o papel

def claros(*, termo: dict, assento: dict, lugar: dict, sv: dict,
           numero: Any = None, juizo: Any = None,
           data_extenso: Any = None) -> dict:
    """Os claros do ofício. Só calcula.

    `termo` é o de `rc_paternidade.do_assento`; `assento`, a linha de
    `rc_assentos`; `lugar`, `rc_certidao.lugar_do_assento`.
    """
    cidade, uf = _limpo(sv.get("ri_cidade")), _limpo(sv.get("ri_uf"))
    local = f"{cidade}{'/' + uf if cidade and uf else ''}"
    quando = _limpo(data_extenso)
    return {
        "serventia": _limpo(sv.get("unit_name")) or EM_BRANCO,
        "cns": _limpo(sv.get("ri_cns")) or EM_BRANCO_CURTO,
        "numero": _limpo(numero) or EM_BRANCO_CURTO,
        "local_e_data": ", ".join(x for x in (local, quando) if x) or EM_BRANCO,
        "juizo": _limpo(juizo) or EM_BRANCO,
        "registrado": _limpo(termo.get("registrado_nome")
                             or assento.get("nome")) or EM_BRANCO,
        "data_nascimento": _data_br(assento.get("data_fato")) or EM_BRANCO_CURTO,
        "onde": _onde(lugar),
        "matricula": _limpo(assento.get("matricula")) or "—",
        "data_registro": _data_br(assento.get("data_ato")) or EM_BRANCO_CURTO,
        "mae": _limpo(termo.get("mae_nome")) or EM_BRANCO,
        "data_termo": _data_br(termo.get("criado_em")) or EM_BRANCO_CURTO,
        "suposto_pai_nome": _limpo(termo.get("suposto_pai_nome")) or EM_BRANCO,
        "suposto_pai_profissao": (_limpo(termo.get("suposto_pai_profissao"))
                                  or NAO_INFORMADO),
        "suposto_pai_documento": (_limpo(termo.get("suposto_pai_documento"))
                                  or NAO_INFORMADO),
        "suposto_pai_residencia": (_limpo(termo.get("suposto_pai_residencia"))
                                   or NAO_INFORMADO),
        "data_conferencia": (_data_br(termo.get("assinado_conferido_em"))
                             or EM_BRANCO_CURTO),
        "oficial": _limpo(sv.get("serventia_titular")) or EM_BRANCO,
        "cargo": _limpo(sv.get("serventia_titulo")) or "Oficial",
    }


def texto(valores: dict, modelo: str | None = None) -> str:
    """O texto do ofício com os claros preenchidos. Só calcula."""
    import rc_textos as TEXTOS
    return (modelo or TEXTOS.texto(CHAVE_DO_PAPEL)).format(**valores)


# ---------------------------------------- a certidão integral de remessa

def _teor_plano(teor: Any, formato: Any = None) -> str:
    """O teor congelado como texto corrido (o termo do balcão pode ser HTML)."""
    t = str(teor or "")
    if str(formato or "").lower() == "html" or re.search(r"<(p|br|div|span|b)\b", t, re.I):
        t = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", t)
        t = html.unescape(re.sub(r"<[^>]+>", "", t))
    linhas = [" ".join(x.split()) for x in t.splitlines()]
    return "\n".join(x for x in linhas if x).strip()


def certidao_de_remessa(con: Any, assento_id: int, *, sv: dict) -> str:
    """A certidão integral do registro, para ir com o ofício. SÓ LÊ.

    É a introdução da casa (`RC_CERTIDAO_INTEIRO_TEOR`, lida pela busca única
    por quem chamar dentro de `TEXTOS.lendo_da_casa`), com «a pedido de parte
    interessada» trocado pela remessa de ofício, e o teor gravado do assento
    entre aspas, com as averbações e anotações que faltarem. Não inventa: sem
    teor gravado, recusa — o balcão faz a certidão pela ficha, colando do livro.
    """
    import rc_certidao as RCE
    import rc_certidao_inteiro_teor as RCIT
    import rc_textos as TEXTOS
    bd = banco(con)
    assento = bd.um("SELECT * FROM rc_assentos WHERE id=%s", (int(assento_id),))
    if not assento:
        raise AveriguacaoError("Assento não encontrado.")
    teor = _teor_plano(assento["teor"], assento["teor_formato"])
    if not teor:
        raise AveriguacaoError(
            "O assento não tem teor gravado no sistema: a certidão integral não "
            "se inventa. Faça-a pela ficha, colando o teor do livro.")
    lugar = RCE.lugar_do_assento(con, assento_id)
    atos = bd.ler("SELECT * FROM rc_atos WHERE assento_id=%s ORDER BY id",
                  (int(assento_id),))
    intro = RCIT.introducao(
        especie=assento["especie"], nome=assento["nome"],
        matricula=assento["matricula"],
        livro=lugar.get("livro") or lugar.get("livro_numero")
        or assento["livro_volume"],
        folha=lugar.get("folha"), termo=lugar.get("termo") or assento["numero"],
        cns=sv.get("ri_cns"), cidade=sv.get("ri_cidade"), uf=sv.get("ri_uf"),
        modo=RCIT.INTEIRO_TEXTO)
    intro = intro.replace(_A_PEDIDO, TEXTOS.texto(PECA_DE_OFICIO).strip(), 1)
    corpo = RCIT.montar_teor_texto(introducao_txt=intro, teor_colado=teor,
                                   atos=atos)
    return corpo + "\n" + TEXTOS.texto(RCIT.PECA_FECHO).strip()


# --------------------------------------------- a remessa, pela trava (RC011)

def conferir_para_o_oficio(con: Any, assento_id: int) -> dict:
    """O termo pronto para o ofício, ou a recusa. SÓ LÊ."""
    termo = RP.do_assento(con, assento_id)
    if not termo:
        raise AveriguacaoError("Este assento não tem termo de paternidade.")
    if termo["tipo"] != RP.ALEGACAO:
        raise AveriguacaoError(
            "Só o termo de alegação vai ao juiz: o negativo fica arquivado na "
            "serventia, e sem a mãe no balcão não houve suposto pai indicado.")
    if banco(con).valor("SELECT situacao FROM rc_assentos WHERE id=%s",
                        (int(assento_id),)) == "CANCELADO":
        raise AveriguacaoError("O assento está cancelado: não há o que remeter.")
    if not termo.get("assinado_anexo_id"):
        raise AveriguacaoError(
            "Antes do ofício, anexe a via ASSINADA do termo de alegação "
            "(digitalizada), com quem conferiu e quando.")
    return termo


def preparar_remessa(con: Any, assento_id: int, *, juizo: Any, agora: str,
                     usuario: str | None) -> dict:
    """Confere o termo e passa a certidão pela trava do inteiro teor. ESCREVE.

    Na primeira vez cria a linha REMESSA_JUDICIAL em
    `rc_requerimentos_inteiro_teor` e a amarra ao termo; depois a reaprovei-
    ta, enquanto não for cancelada. Recusa se a matéria reservada ao juiz
    impedisse — o que não acontece, porque o destinatário é o juízo, mas a
    pergunta é feita pela mesma regra da emissão, e não por atalho.

    Devolve `termo`, `remessa` (a linha), `nova` e `reservas`.
    """
    termo = conferir_para_o_oficio(con, assento_id)
    juizo = _limpo(juizo)
    if not juizo:
        raise AveriguacaoError("Escreva o juízo a que o ofício se destina.")
    bd = banco(con)
    remessa, nova = None, False
    if termo.get("remessa_requerimento_id"):
        remessa = bd.um(
            "SELECT * FROM rc_requerimentos_inteiro_teor WHERE id=%s "
            "AND assento_id=%s AND tipo='REMESSA_JUDICIAL' AND cancelado_em IS NULL",
            (int(termo["remessa_requerimento_id"]), int(assento_id)))
    if not remessa:
        try:
            rid = RCRIT.registrar_remessa_judicial(
                con, assento_id, juizo=juizo, agora=agora, usuario=usuario,
                observacao=f"{RCRIT.FUNDAMENTO_REMESSA}. Termo de alegação de "
                           f"paternidade n. {termo['id']}.")
        except RCRIT.RequerimentoError as erro:
            raise AveriguacaoError(str(erro)) from None
        bd.escrever("UPDATE rc_termos_paternidade SET remessa_requerimento_id=%s "
                    "WHERE assento_id=%s", (rid, int(assento_id)))
        remessa = bd.um("SELECT * FROM rc_requerimentos_inteiro_teor WHERE id=%s",
                        (rid,))
        nova = True
    remessa = dict(remessa)
    reservas = RCRIT.reservas_do_assento(con, assento_id)
    recusa = RCRIT.recusa_por_reserva(
        reservas, autorizacao_judicial=RCRIT.ordem_judicial(remessa),
        pedido_da_pessoa=False)
    if recusa:                       # só se a regra da trava mudar
        raise AveriguacaoError(recusa)
    return {"termo": termo, "remessa": remessa, "nova": nova,
            "reservas": reservas}


def registrar_oficio(con: Any, assento_id: int, *, numero: Any, juizo: Any,
                     texto_do_oficio: str, agora: str,
                     usuario: str | None) -> str:
    """Anota no termo o último ofício gerado. ESCREVE. Devolve o hash."""
    impressao = hashlib.sha256(
        f"{assento_id}\n{texto_do_oficio}".encode("utf-8")).hexdigest()
    banco(con).escrever(
        """UPDATE rc_termos_paternidade
              SET oficio_numero=%s, oficio_juizo=%s, oficio_gerado_em=%s,
                  oficio_gerado_por=%s, oficio_hash=%s
            WHERE assento_id=%s""",
        (_limpo(numero) or None, _limpo(juizo) or None, agora, usuario,
         impressao, int(assento_id)))
    return impressao


# ------------------------------------------------------------ o documento

ESTILO_QUEBRA = (
    '<style:style style:name="P-req-pagina" style:family="paragraph" '
    'style:parent-style-name="Standard"><style:paragraph-properties '
    'fo:break-before="page" fo:text-align="center" fo:margin-bottom="0.1cm"/>'
    '<style:text-properties fo:font-weight="bold" '
    'style:font-weight-asian="bold"/></style:style>')


def _odf(texto: str) -> str:
    """Como `RCRIT.odf`, mas a linha em branco fica: o ofício respira."""
    saida, branco = [], False
    for linha in str(texto or "").split("\n"):
        if linha.strip():
            saida.append(RCRIT.odf(linha))
            branco = False
        elif not branco and saida:
            saida.append('<text:p text:style-name="P-req"/>')
            branco = True
    return "".join(saida)


def _cabeca(sv: dict, titulo: str, *, nova_pagina: bool) -> str:
    """Serventia, CNS e o título da parte; a 2ª e a 3ª partes abrem página."""
    serventia = _limpo(sv.get("unit_name"))
    cns = _limpo(sv.get("ri_cns"))
    linhas = [x for x in (serventia, f"CNS {cns}" if cns else "", titulo) if x]
    if not linhas:
        return ""
    primeira = (f'<text:p text:style-name="P-req-pagina">{escape(linhas[0])}</text:p>'
                if nova_pagina else RCRIT.odf(f"# {linhas[0]}"))
    return primeira + "".join(RCRIT.odf(f"# {x}") for x in linhas[1:])


def odt(texto_do_oficio: str, *, teor_do_termo: str, certidao: str,
        aviso_de_remessa: str, sv: dict, titulo: str) -> bytes:
    """O ofício, a cópia do termo e a certidão integral, num `.odt`. Só calcula.

    Três partes, cada uma começando em página nova. O estilo das linhas é o do
    requerimento do inteiro teor (`#` título, `##` seção, traço = linha).
    """
    import rc_textos as TEXTOS
    from ri_odt import gerar_odt
    oficio = _odf(texto_do_oficio)
    termo = (_cabeca(sv, TEXTOS.texto(PECA_COPIA_DO_TERMO).strip(), nova_pagina=True)
             + _odf(f"\n{teor_do_termo}"))
    titulo_cert, _, corpo_cert = certidao.partition("\n")
    cert = (_cabeca(sv, titulo_cert.strip(), nova_pagina=True)
            + _odf(f"\n## {aviso_de_remessa}\n\n{corpo_cert.strip()}\n\n\n"
                   f"______________________________________________\n"
                   f"{_limpo(sv.get('serventia_titular'))}\n"
                   f"{_limpo(sv.get('serventia_titulo'))}"))
    return gerar_odt(oficio + termo + cert, titulo=titulo, cabecalho_odf="",
                     estilos_do_conteudo=RCRIT.ESTILOS_ODF + ESTILO_QUEBRA)


def __getattr__(nome: str):
    """`MODELO_OFICIO` responde o padrão do papel no catálogo."""
    if nome.startswith("__"):
        raise AttributeError(nome)
    import modelos_da_casa as _MODELOS
    return _MODELOS.constante_antiga(__name__, nome)
