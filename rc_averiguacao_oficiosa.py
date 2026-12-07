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
    1. ABRE A REMESSA na trava do inteiro teor (RC011): uma linha REMESSA_JUDICIAL
       em `rc_requerimentos_inteiro_teor`, com o juízo, amarrada ao termo
       (`abrir_remessa`). A matéria reservada ao juiz, se houver, não impede: o
       destinatário é o próprio juízo (`RCRIT.ordem_judicial`).
    2. A CERTIDÃO VAI SELADA (decisão do titular de 06/12/2026): sai pela emissão
       de sempre da ficha — folha de segurança, selo, gratuidade —, escolhendo a
       linha da remessa como o requerimento que ela atende. A introdução diz «de
       ofício, para a remessa ao juízo…» no lugar de «a pedido de parte
       interessada» (`trocar_quem_pede`, chamada por `rc_certidao.emitir`).
    3. MONTA O OFÍCIO pelo papel `RC_OFICIO_AVERIGUACAO_PATERNIDADE`, editável em
       Modelos, só depois da certidão selada: o ofício cita o número e o selo
       dela. O número do ofício é o da série única da casa
       (`oficios_expedidos`, decisão do titular de 06/12/2026), e reimprimir
       não gasta número.

O QUE ELE NÃO FAZ
    Não remete (a remessa é do balcão, pelo PJe) e não emite a certidão: quem
    emite é a ficha, com o escrevente escolhendo folha e gratuidade. Também não
    exige que o ofício saia daqui: quem remete por outro papel registra a
    remessa do mesmo jeito. Só exige, como `rc_paternidade.registrar_remessa`,
    a via assinada do termo.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

import rc_paternidade as RP
import rc_requerimento_inteiro_teor as RCRIT
from bd_nativo import banco

CHAVE_DO_PAPEL = "RC_OFICIO_AVERIGUACAO_PATERNIDADE"
#: A frase que troca o «a pedido de parte interessada» da introdução da
#: certidão selada que vai ao juízo: na remessa ninguém pediu — a lei mandou.
PECA_DE_OFICIO = f"{CHAVE_DO_PAPEL}__de_oficio"

#: A origem do número na série dos ofícios expedidos (`oficios_expedidos`).
ORIGEM = "rc_termos_paternidade"
ASSUNTO = "Averiguação oficiosa de paternidade (Lei n.º 8.560/1992, art. 2º)"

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
    """O juízo que o formulário sugere. Só calcula.

    É o Juízo Corregedor Permanente da comarca da serventia (decisão do
    titular de 06/12/2026). A cidade vem do cadastro da serventia; o balcão
    pode escrever outro juízo no campo.
    """
    cidade = _limpo(sv.get("ri_cidade"))
    return f"Juízo Corregedor Permanente da Comarca de {cidade}" if cidade else ""


def _nascido(sexo: Any) -> str:
    """«nascido», «nascida» ou, sem o sexo no assento, «nascido(a)»."""
    letra = _limpo(sexo)[:1].upper()
    return {"M": "nascido", "F": "nascida"}.get(letra, "nascido(a)")


def _onde(lugar: dict) -> str:
    livro = _limpo(lugar.get("livro") or lugar.get("livro_numero"))
    folha = _limpo(lugar.get("folha"))
    termo = _limpo(lugar.get("termo"))
    # O livro que já traz a letra («A-12») não repete o «A n.º».
    livro_txt = (f"Livro {livro}" if re.match(r"[A-Za-z]", livro)
                 else f"Livro A n.º {livro or EM_BRANCO_CURTO}")
    return (f"{livro_txt}, folha {folha or EM_BRANCO_CURTO}, "
            f"termo {termo or EM_BRANCO_CURTO}")


# ------------------------------------------------------------- o papel

def claros(*, termo: dict, assento: dict, lugar: dict, sv: dict,
           numero: Any = None, juizo: Any = None,
           data_extenso: Any = None, certidao: dict | None = None,
           sexo: Any = None) -> dict:
    """Os claros do ofício. Só calcula.

    `termo` é o de `rc_paternidade.do_assento`; `assento`, a linha de
    `rc_assentos`; `lugar`, `rc_certidao.lugar_do_assento`; `certidao`, a
    certidão selada que vai junto (`certidao_selada`); `sexo`, o do
    registrado, para o «nascido» ou «nascida».
    """
    certidao = certidao or {}
    numero_cert = (f"{certidao['numero']}/{certidao['ano']}"
                   if certidao.get("numero") and certidao.get("ano") else "")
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
        "nascido": _nascido(sexo),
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
        "certidao_numero": numero_cert or EM_BRANCO_CURTO,
        "certidao_selo": _limpo(certidao.get("selo")) or EM_BRANCO,
        "oficial": _limpo(sv.get("serventia_titular")) or EM_BRANCO,
        "cargo": _limpo(sv.get("serventia_titulo")) or "Oficial",
    }


def texto(valores: dict, modelo: str | None = None) -> str:
    """O texto do ofício com os claros preenchidos. Só calcula."""
    import rc_textos as TEXTOS
    return (modelo or TEXTOS.texto(CHAVE_DO_PAPEL)).format(**valores)


# ------------------------------------- a certidão selada que vai ao juízo

def trocar_quem_pede(intro: str, frase: str) -> str:
    """A introdução do inteiro teor, dita de ofício. Só calcula.

    Troca o «a pedido de parte interessada» do papel `RC_CERTIDAO_INTEIRO_TEOR`
    pela peça «de ofício» deste papel. Se a casa reescreveu a introdução e a
    expressão sumiu, RECUSA: a certidão selada não pode dizer que alguém pediu
    o que a lei mandou fazer, e o sistema não adivinha onde trocar.
    """
    frase = _limpo(frase)
    if not frase:
        raise AveriguacaoError("A peça «de ofício» do ofício da averiguação está vazia: "
                               "preencha-a em Modelos antes de emitir.")
    if _A_PEDIDO not in intro:
        raise AveriguacaoError(
            "A introdução da certidão de inteiro teor da casa não traz «a pedido de "
            "parte interessada», e a certidão da remessa ao juízo tem de dizer que "
            "sai de ofício. Ajuste o papel «Certidão de inteiro teor» em Modelos.")
    return intro.replace(_A_PEDIDO, frase, 1)


def certidao_selada(con: Any, termo: dict) -> dict | None:
    """A certidão selada que atende a remessa deste termo, ou None. SÓ LÊ.

    É a certidão emitida pela ficha com a linha da remessa escolhida como
    requerimento. Cancelada não conta; sem selo, também não.
    """
    rid = termo.get("remessa_requerimento_id")
    if not rid:
        return None
    linha = banco(con).um(
        """SELECT c.* FROM rc_requerimentos_inteiro_teor r
             JOIN rc_certidoes c ON c.id = r.certidao_id
            WHERE r.id = %s AND r.tipo = 'REMESSA_JUDICIAL'
              AND r.cancelado_em IS NULL AND c.cancelada_em IS NULL""",
        (int(rid),))
    return dict(linha) if linha and _limpo(linha.get("selo")) else None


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
            "Antes da remessa ao juízo, anexe a via ASSINADA do termo de "
            "alegação (digitalizada), com quem conferiu e quando.")
    return termo


def conferir_certidao(con: Any, termo: dict) -> dict:
    """A certidão selada pronta para o ofício, ou a recusa. SÓ LÊ."""
    if not termo.get("remessa_requerimento_id"):
        raise AveriguacaoError(
            "Abra antes a remessa ao juízo (passo 3 do painel do termo): é ela que "
            "autoriza a certidão de inteiro teor que vai com o ofício.")
    certidao = certidao_selada(con, termo)
    if not certidao:
        raise AveriguacaoError(
            "Emita antes a certidão de inteiro teor SELADA que vai com o ofício: na "
            "aba Certidões, inteiro teor, escolhendo a remessa ao juízo como o "
            "requerimento que ela atende. O ofício cita o número e o selo dela.")
    return certidao


def abrir_remessa(con: Any, assento_id: int, *, juizo: Any, agora: str,
                     usuario: str | None) -> dict:
    """Confere o termo e abre a remessa na trava do inteiro teor. ESCREVE.

    Na primeira vez cria a linha REMESSA_JUDICIAL em
    `rc_requerimentos_inteiro_teor`, a amarra ao termo e guarda o juízo; depois
    a reaproveita, enquanto não for cancelada. A linha é o «requerimento» que a
    certidão selada atende na emissão da ficha. Recusa se a matéria reservada ao juiz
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
        bd.escrever("UPDATE rc_termos_paternidade SET remessa_requerimento_id=%s, "
                    "oficio_juizo=%s WHERE assento_id=%s", (rid, juizo, int(assento_id)))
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


def numerar_oficio(con: Any, termo: dict, *, juizo: Any, agora: str,
                   usuario: str | None) -> dict:
    """O número do ofício na série da casa (`oficios_expedidos`). ESCREVE.

    Na primeira vez pega o próximo da série; reimprimir devolve o mesmo.
    """
    import oficios_expedidos as OF
    try:
        return OF.numerar(con, origem=ORIGEM, origem_id=int(termo["id"]),
                          assunto=ASSUNTO, destinatario=juizo, agora=agora,
                          usuario=usuario)
    except OF.OficioError as erro:
        raise AveriguacaoError(str(erro)) from None


def registrar_oficio(con: Any, assento_id: int, *, oficio: dict, juizo: Any,
                     texto_do_oficio: str, agora: str,
                     usuario: str | None) -> str:
    """Anota no termo e na série o último ofício gerado. ESCREVE. Devolve o hash."""
    import oficios_expedidos as OF
    impressao = hashlib.sha256(
        f"{assento_id}\n{texto_do_oficio}".encode("utf-8")).hexdigest()
    banco(con).escrever(
        """UPDATE rc_termos_paternidade
              SET oficio_numero=%s, oficio_juizo=%s, oficio_gerado_em=%s,
                  oficio_gerado_por=%s, oficio_hash=%s
            WHERE assento_id=%s""",
        (oficio["numero"], _limpo(juizo) or None, agora, usuario,
         impressao, int(assento_id)))
    OF.anotar_impressao(con, oficio["id"], hash_do_texto=impressao, agora=agora)
    return impressao


# ------------------------------------------------------------ o documento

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


def odt(texto_do_oficio: str, *, titulo: str) -> bytes:
    """O ofício num `.odt`. Só calcula.

    O estilo das linhas é o do requerimento do inteiro teor (`#` título, `##`
    seção). A certidão selada e a via assinada do termo seguem em arquivos
    próprios: a certidão sai da emissão da ficha; a via, do anexo.
    """
    from ri_odt import gerar_odt
    return gerar_odt(_odf(texto_do_oficio), titulo=titulo, cabecalho_odf="",
                     estilos_do_conteudo=RCRIT.ESTILOS_ODF)


def __getattr__(nome: str):
    """`MODELO_OFICIO` responde o padrão do papel no catálogo."""
    if nome.startswith("__"):
        raise AttributeError(nome)
    import modelos_da_casa as _MODELOS
    return _MODELOS.constante_antiga(__name__, nome)
