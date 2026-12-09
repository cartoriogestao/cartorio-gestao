"""O requerimento escrito da certidão de inteiro teor do Registro Civil (RC011).

A REGRA DA CASA (decisão do titular, 02/12/2026)
    A certidão de inteiro teor do RCPN exige requerimento escrito, com os
    motivos do pedido — exceto a de óbito, como na norma (art. 118). O sistema entrega o requerimento pronto para o
    requerente imprimir e assinar; o que é subjetivo ou que a casa não sabe
    (motivo, vínculo, finalidade, endereço, documento, telefone, data e
    assinatura) sai em branco, com linha para preencher à mão.

O FUNDAMENTO (texto em `base_normativa/`)
    · CNN (Prov. CNJ 149/2023), art. 117: «A emissão de certidão em inteiro
      teor sempre depende de requerimento escrito com firma reconhecida do
      requerente ou com assinatura digital nos padrões ICP-Brasil, no padrão
      do sistema gov.br ou com assinatura confrontada com o documento de
      identidade original.» § 1º: dispensa a firma se assinado na presença do
      oficial ou preposto. § 3º: o requerimento contém a identificação do
      requerente, o motivo do inteiro teor, o grau de parentesco com o
      registrado, se houver, e se o registrado é falecido.
    · CNN, art. 118: a certidão de ÓBITO não precisa de requerimento nem de
      autorização judicial em nenhuma modalidade. **A casa segue a norma**
      (decisão do titular, 02/12/2026): ver `exige_requerimento`.
    · CNN, art. 114: o próprio interessado, o representante legal e o
      mandatário com poderes especiais obtêm o inteiro teor sem juiz; o
      terceiro, quando a certidão tiver dado sensível, só com autorização do
      juízo (§ 1º); falecido o titular, os parentes em linha reta (§ 2º).

O QUE O SISTEMA FAZ
    1. gera o requerimento (papel `RC_REQUERIMENTO_INTEIRO_TEOR`, editável na
       tela de Modelos) — só calcula, não grava requerimento;
    2. registra o requerimento RECEBIDO: digitalizado (anexo) ou em papel
       (quem recebeu e quando). ESCREVE;
    3. na emissão, só deixa sair o inteiro teor com um requerimento recebido,
       deste assento, ainda não usado — e o amarra à certidão. Um requerimento
       serve a UMA certidão;
    4. nos casos que a norma reserva ao juiz (`reservas_do_assento`), avisa e
       não emite sem a autorização judicial informada — sem decidir o mérito.
"""
from __future__ import annotations

import re
from typing import Any
from xml.sax.saxutils import escape

from bd_nativo import banco

# -------------------------------------------------------------- o papel

CHAVE_DO_PAPEL = "RC_REQUERIMENTO_INTEIRO_TEOR"

#: A linha para o requerente preencher à mão (campo que a casa não sabe).
EM_BRANCO = "_" * 40
EM_BRANCO_CURTO = "_" * 12

FORMAS = ("DIGITALIZADO", "PAPEL")

#: O `entity_type` do anexo do requerimento assinado. Abre pela ficha do
#: assento (`app.TELA_DO_ANEXO`).
ANEXO = "rc_requerimento_it"

FUNDAMENTO_CURTO = ("CNN (Provimento CNJ 149/2023), art. 117, caput e § 3º — "
                    "regra da casa para a certidão de inteiro teor do RCPN, "
                    "exceto a de óbito (art. 118)")

# O ÓBITO É A EXCEÇÃO (decisão do titular, 02/12/2026): a casa segue a norma —
# «Não é necessário requerimento ou autorização judicial para emissão de
# certidão de óbito em nenhuma de suas modalidades» (CNN, art. 118). Então o
# óbito não pede o requerimento escrito nem passa pela matéria reservada ao
# juiz. Se o escrevente escolher um requerimento recebido, ele ainda fica
# amarrado à certidão; só não se exige.
ESPECIES_SEM_REQUERIMENTO = frozenset({"OBITO"})
FUNDAMENTO_OBITO = ("CNN (Provimento CNJ 149/2023), art. 118: a certidão de "
                    "óbito não depende de requerimento nem de autorização "
                    "judicial, em nenhuma modalidade")


def exige_requerimento(especie: Any) -> bool:
    """Se o inteiro teor desta espécie de assento pede o requerimento escrito."""
    return str(especie or "").strip().upper() not in ESPECIES_SEM_REQUERIMENTO


# A REQUISIÇÃO JUDICIAL SUBSTITUI O REQUERIMENTO (decisão do titular,
# 02/12/2026). O ofício do juízo que requisita o inteiro teor entra pela mesma
# porta do requerimento — digitalizado ou em papel, com quem recebeu e quando
# —, com o juízo no lugar do requerente e o número do processo. E vale também
# como a ordem do juiz na matéria reservada: a norma ressalva «autorizações ou
# requisições judiciais» (Lei 8.560/1992, art. 6º, § 2º; LRP, arts. 18 e 45:
# «determinação judicial»).
#
# A REMESSA AO JUÍZO DA AVERIGUAÇÃO OFICIOSA (RC014, 05/12/2026) é o terceiro
# caminho: ninguém pede — a lei manda o oficial remeter ao juiz a certidão
# integral do registro só com a maternidade (Lei 8.560/1992, art. 2º). Ela
# passa pela mesma trava, como remessa ao juízo: fica uma linha aqui, com
# auditoria, e o destinatário é o próprio juiz — por isso vale também na
# matéria reservada a ele. Ver `registrar_remessa_judicial`. A certidão que a
# remessa autoriza sai SELADA, pela emissão da ficha (decisão do titular de
# 06/12/2026), dizendo «de ofício» no lugar de «a pedido de parte interessada».
TIPOS = ("REQUERIMENTO", "REQUISICAO_JUDICIAL", "REMESSA_JUDICIAL")
FUNDAMENTO_REQUISICAO = (
    "decisão do titular (02/12/2026): a requisição judicial substitui o "
    "requerimento e vale como a ordem do juiz — Lei 8.560/1992, art. 6º, § 2º "
    "(«autorizações ou requisições judiciais»); Lei 6.015/1973, arts. 18 e 45")


def e_requisicao(requerimento: dict | None) -> bool:
    """Se o recebido é a requisição do juízo, e não o requerimento da parte."""
    return bool(requerimento) and str(
        requerimento.get("tipo") or "").upper() == "REQUISICAO_JUDICIAL"


def e_remessa(requerimento: dict | None) -> bool:
    """Se a linha é a remessa de ofício ao juízo (averiguação, RC014)."""
    return bool(requerimento) and str(
        requerimento.get("tipo") or "").upper() == "REMESSA_JUDICIAL"


def descrever(requerimento: dict | None) -> str:
    """Como o recebido entra na finalidade da certidão. «» se não há."""
    if not requerimento:
        return ""
    if e_remessa(requerimento):
        return (f"remessa ao juízo n. {requerimento['id']} "
                f"({requerimento.get('requerente_nome') or 'juízo'}"
                f"{', processo ' + requerimento['processo'] if requerimento.get('processo') else ''})")
    if e_requisicao(requerimento):
        return (f"requisição judicial n. {requerimento['id']} "
                f"({requerimento.get('requerente_nome') or 'juízo'}, "
                f"processo {requerimento.get('processo') or '—'})")
    return f"requerimento escrito n. {requerimento['id']}"


def ordem_judicial(requerimento: dict | None) -> str:
    """A requisição — ou a remessa ao próprio juízo — como autorização
    judicial na matéria reservada. «» se não é."""
    return (descrever(requerimento)
            if e_requisicao(requerimento) or e_remessa(requerimento) else "")


class RequerimentoError(ValueError):
    """Requerimento que falta, que não é deste assento ou que já foi usado."""


# -------------------------------- elemento restrito: estado civil dos pais
#
# DECISÃO DO TITULAR (03/12/2026, RC012, opção B): o termo de nascimento que
# escreveu o estado civil da mãe ou do pai — vedado no registro (Lei
# 8.560/1992, art. 5º; CN-TJMA, art. 233, § 1º) — não se averba: restringe-se
# a publicidade. O breve relato já sai sem ele; o INTEIRO TEOR reproduz o
# termo e o mostra, então é elemento restrito (Lei 8.560/1992, art. 6º; CNN,
# art. 116, § 2º): só sai com requerimento ou requisição judicial, e a ficha e
# a emissão avisam o balcão.
#
# A DETECÇÃO É PELO TEOR, POR REGRA — nunca por lista de assentos. Acha o nome
# da mãe e do pai (`rc_pessoas`) no termo e olha a qualificação que vem logo
# depois: «Fulana, brasileira, solteira, …». Assim conta o pai que compareceu
# para declarar (é o mesmo nome) e não conta o declarante terceiro nem os avós.
# Achado pelo teor é AVISO: quem atende confere no livro.

AVISO_ESTADO_CIVIL = "o termo traz o estado civil dos pais, dado restrito"
FUNDAMENTO_ESTADO_CIVIL = (
    "Lei 8.560/1992, art. 5º (vedado no registro) e art. 6º (fora das "
    "certidões; § 2º: inteiro teor por autorização ou requisição judicial); "
    "CNN (Provimento CNJ 149/2023), art. 116, § 2º (elemento restrito); "
    "CN-TJMA, art. 233, § 1º. Decisão do titular, 03/12/2026: não averbar e "
    "restringir a publicidade.")

#: Item da qualificação que é estado civil — já sem acento e em minúsculas.
_ESTADO_CIVIL = re.compile(
    r"^(?:em\s+|convivente\s+em\s+|vivendo\s+em\s+)?"
    r"(?:(?:solteir|casad|divorciad|viuv|separad|desquitad)[oa]s?"
    r"|uniao\s+estavel)\b")
#: Quantos itens da qualificação, depois do nome, ainda são dela. O estado
#: civil vem logo após a nacionalidade; além disso já é endereço ou outro.
_ITENS_DA_QUALIFICACAO = 4
#: Onde a qualificação de uma pessoa acaba e começa a de outra.
_FIM_DA_QUALIFICACAO = re.compile(r"\be de\b|\bsendo\b|\bavos?\b|\bnet[oa]\b|[.;:]\s")


def _sem_acento(texto: Any) -> str:
    import html
    import unicodedata
    plano = re.sub(r"<[^>]+>", " ", html.unescape(str(texto or "")))
    plano = unicodedata.normalize("NFKD", plano)
    plano = "".join(c for c in plano if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", plano).strip().lower()


def estado_civil_dos_pais_no_teor(teor: Any, nomes_dos_pais) -> list[str]:
    """O estado civil escrito na qualificação da mãe ou do pai. Só calcula.

    `teor` é o termo congelado (HTML ou texto); `nomes_dos_pais`, os nomes
    gravados da mãe e do pai. Devolve os termos achados («solteira», «em
    uniao estavel»…), sem acento; ``[]`` se o termo não os escreve.
    """
    plano = _sem_acento(teor)
    onde: dict[str, int] = {}  # o termo achado e onde aparece primeiro
    for nome in {_sem_acento(n) for n in nomes_dos_pais or () if n}:
        if len(nome) < 3:
            continue
        for m in re.finditer(re.escape(nome), plano):
            depois = plano[m.end():]
            fim = _FIM_DA_QUALIFICACAO.search(depois)
            if fim:
                depois = depois[:fim.start()]
            posicao = m.end()
            for item in depois.split(",")[1:1 + _ITENS_DA_QUALIFICACAO]:
                achou = _ESTADO_CIVIL.match(item.strip())
                if achou:
                    termo = achou.group(0)
                    onde[termo] = min(onde.get(termo, posicao), posicao)
    return sorted(onde, key=onde.get)  # na ordem em que o termo os escreve


def elementos_restritos(con: Any, assento_id: int) -> list[dict]:
    """O elemento restrito achado no TERMO do assento. Só lê.

    Hoje, um: o estado civil dos pais escrito no termo de nascimento. Cada
    item: chave, aviso, fundamento e `achado` (o que o teor escreve). Não é
    matéria reservada ao juiz: o requerimento escrito basta, ou a requisição.
    """
    bd = banco(con)
    a = bd.um("SELECT especie, teor FROM rc_assentos WHERE id = %s",
              (int(assento_id),))
    if not a or str(a["especie"] or "").upper() != "NASCIMENTO" \
            or not str(a["teor"] or "").strip():
        return []
    nomes = [r["nome"] for r in bd.ler(
        "SELECT nome FROM rc_pessoas WHERE assento_id = %s "
        "AND papel IN ('MAE', 'PAI')", (int(assento_id),))]
    achado = estado_civil_dos_pais_no_teor(a["teor"], nomes)
    if not achado:
        return []
    return [{"chave": "estado_civil_dos_pais", "aviso": AVISO_ESTADO_CIVIL,
             "fundamento": FUNDAMENTO_ESTADO_CIVIL, "achado": achado}]


SCHEMA = """
-- O REQUERIMENTO ESCRITO DA CERTIDÃO DE INTEIRO TEOR (RC011, 02/12/2026).
-- Uma linha = um requerimento ASSINADO que a casa recebeu: digitalizado
-- (`anexo_id`) ou em papel (quem recebeu e quando). Serve a UMA certidão:
-- `certidao_id` se preenche na emissão e não se troca.
CREATE TABLE IF NOT EXISTS rc_requerimentos_inteiro_teor (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    assento_id bigint NOT NULL REFERENCES rc_assentos(id),
    requerente_nome TEXT NOT NULL,
    requerente_cpf TEXT,
    -- REQUERIMENTO (assinado pelo interessado) | REQUISICAO_JUDICIAL (ofício
    -- do juízo, que o substitui — decisão do titular, 02/12/2026). Na
    -- requisição, `requerente_nome` é o juízo e `processo` o número dela.
    tipo TEXT NOT NULL DEFAULT 'REQUERIMENTO',
    processo TEXT,
    forma TEXT NOT NULL,                 -- DIGITALIZADO | PAPEL
    anexo_id bigint,                     -- attachments.id, quando digitalizado
    recebido_por TEXT NOT NULL,
    recebido_em TEXT NOT NULL,
    observacao TEXT,
    registrado_em TEXT NOT NULL,
    registrado_por TEXT,
    certidao_id bigint REFERENCES rc_certidoes(id),
    usado_em TEXT,
    cancelado_em TEXT,
    cancelado_por TEXT,
    cancelado_motivo TEXT
);

CREATE INDEX IF NOT EXISTS ix_rc_req_it_assento
    ON rc_requerimentos_inteiro_teor(assento_id);

ALTER TABLE rc_requerimentos_inteiro_teor
    ADD COLUMN IF NOT EXISTS tipo TEXT NOT NULL DEFAULT 'REQUERIMENTO';
ALTER TABLE rc_requerimentos_inteiro_teor
    ADD COLUMN IF NOT EXISTS processo TEXT
"""


def init_schema(con: Any) -> None:
    """Cria a tabela dos requerimentos. Idempotente."""
    bd = banco(con)
    for comando in SCHEMA.split(";"):
        if comando.strip():
            bd.escrever(comando)


# ------------------------------------------- os casos reservados ao juiz
#
# O SISTEMA NÃO DECIDE O MÉRITO. Ele acha, no assento, a matéria que a norma
# protege e mostra o texto dela; o inteiro teor só sai com a autorização
# judicial informada (juízo, processo e data) — ou, onde a norma o permite,
# com o pedido da própria pessoa registrada, declarado por quem atende.
#
# A detecção é pela natureza da averbação, quando a casa a grava
# (`reconhecimento_filiacao`), e pelo teor das averbações e anotações nos
# demais casos — o acervo transcrito não tem natureza para adoção, gênero ou
# legitimação. Achado pelo teor é AVISO: quem atende confere no livro.

RESERVAS: tuple[dict, ...] = (
    {
        "chave": "reconhecimento_filiacao",
        "rotulo": "Reconhecimento de filiação averbado",
        # A natureza é a de `rc_assento.NATUREZAS_SIGILOSAS`, lida por
        # `rc_assento.tem_averbacao_sigilosa` — a mesma que tira a averbação
        # da breve relato. Uma lista só.
        "padrao": None,
        "fundamento": (
            "Lei 8.560/1992, art. 6º, § 2º: «São ressalvadas autorizações ou "
            "requisições judiciais de certidões de inteiro teor, mediante "
            "decisão fundamentada, assegurados os direitos, as garantias e "
            "interesses relevantes do registrado.» CNN, art. 116, § 2º "
            "(elemento restrito)."),
        "pessoa_pode": False,
    },
    {
        "chave": "legitimacao",
        "rotulo": "Legitimação por subsequente matrimônio",
        "padrao": r"\blegitima(?:d[oa]|[çc][ãa]o)\b",
        "fundamento": (
            "Lei 6.015/1973, art. 45: a certidão é fornecida sem o teor da "
            "declaração ou averbação, «salvo havendo, em qualquer dos casos, "
            "determinação judicial, deferida em favor de quem demonstre "
            "legítimo interesse em obtê-la». Art. 18 e CNN, art. 116, § 2º."),
        "pessoa_pode": False,
    },
    {
        "chave": "adocao",
        "rotulo": "Adoção (origem biológica sob sigilo)",
        "padrao": r"\bado[çc][ãa]o\b|\badotiv[oa]s?\b|\badotad[oa]s?\b|\badotante",
        "fundamento": (
            "Lei 6.015/1973, art. 95, parágrafo único (certidão do mandado só "
            "por determinação judicial); CNN, art. 511-C, § 3º: «garantido o "
            "sigilo sobre a origem biológica do adotado, cujo acesso dependerá "
            "de expressa autorização judicial». CNN, art. 472, § 1º: «A "
            "certidão de inteiro teor requerida pelo adotado deverá dispor "
            "sobre todo o conteúdo registral.»"),
        "pessoa_pode": True,
    },
    {
        "chave": "genero",
        "rotulo": "Alteração de prenome e gênero (pessoa transgênero)",
        "padrao": (r"\bg[êe]nero\b|transg[êe]ner|identidade autopercebida"
                   r"|\b(?:altera[çc][ãa]o|retifica[çc][ãa]o) d[oe] sexo\b"),
        "fundamento": (
            "CNN, art. 519: a alteração «tem natureza sigilosa, razão pela qual "
            "a informação a seu respeito não pode constar das certidões dos "
            "assentos, salvo por solicitação da pessoa requerente ou por "
            "determinação judicial». CNN, art. 116, § 2º (elemento restrito)."),
        "pessoa_pode": True,
    },
    {
        "chave": "protecao_testemunha",
        "rotulo": "Alteração de nome por coação ou ameaça (proteção)",
        "padrao": r"\bcoa[çc][ãa]o\b|\bamea[çc]a\b|lei\s*(?:n\.?\s*)?9\.?807",
        "fundamento": (
            "Lei 6.015/1973, art. 57, § 7º, e art. 18 (a certidão depende de "
            "despacho judicial); CNN, art. 116, § 3º (elemento sigiloso)."),
        "pessoa_pode": False,
    },
    {
        "chave": "sexo_ignorado",
        "rotulo": "Registro com sexo ignorado",
        "padrao": r"\bsexo ignorado\b",
        "fundamento": (
            "Código de Normas do TJMA, art. 242: o registro «tem natureza "
            "sigilosa»; § 2º: «A certidão de inteiro teor poderá ser fornecida "
            "a requerimento do registrando, seus responsáveis legais ou "
            "mediante autorização judicial.»"),
        "pessoa_pode": True,
    },
)


def _teores_da_margem(con: Any, assento_id: int) -> list[dict]:
    return banco(con).ler(
        "SELECT tipo, natureza, teor FROM rc_atos WHERE assento_id = %s "
        "AND tipo IN ('AVERBACAO', 'ANOTACAO', 'RETIFICACAO') ORDER BY id",
        (int(assento_id),))


def reservas_do_assento(con: Any, assento_id: int) -> list[dict]:
    """A matéria reservada ao juiz achada no assento. Só lê.

    Cada item: chave, rotulo, fundamento, pessoa_pode e `como` («natureza da
    averbação» ou «teor da averbação/anotação»). No óbito, nenhuma: a norma
    não pede autorização judicial ali (CNN, art. 118).
    """
    import rc_assento as RC
    especie = banco(con).valor(
        "SELECT especie FROM rc_assentos WHERE id = %s", (int(assento_id),))
    if not exige_requerimento(especie):
        return []
    margem = _teores_da_margem(con, assento_id)
    filiacao_sigilosa = RC.tem_averbacao_sigilosa(con, assento_id)
    sexo_ignorado = bool(banco(con).valor(
        "SELECT 1 FROM rc_pessoas WHERE assento_id = %s "
        "AND papel IN ('REGISTRADO', 'NATIMORTO') "
        "AND upper(coalesce(sexo, '')) IN ('I', 'IGNORADO') LIMIT 1",
        (int(assento_id),)))
    achados: list[dict] = []
    for r in RESERVAS:
        como = ""
        if r["chave"] == "reconhecimento_filiacao" and filiacao_sigilosa:
            como = "natureza da averbação"
        elif r["padrao"] and any(
                re.search(r["padrao"], str(m.get("teor") or ""), re.I)
                for m in margem):
            como = "teor da averbação ou anotação"
        elif r["chave"] == "sexo_ignorado" and sexo_ignorado:
            como = "sexo do registrado"
        if como:
            achados.append({**{k: r[k] for k in (
                "chave", "rotulo", "fundamento", "pessoa_pode")}, "como": como})
    return achados


def recusa_por_reserva(reservas: list[dict], *, autorizacao_judicial: str,
                       pedido_da_pessoa: bool) -> str:
    """O aviso que impede a emissão, ou ``""``. Só calcula.

    Sai com a autorização judicial informada; ou, quando TODAS as matérias
    achadas permitem o pedido da própria pessoa registrada, com a declaração
    de quem atende de que o pedido é dela (ou do representante legal).
    """
    if not reservas or (autorizacao_judicial or "").strip():
        return ""
    if pedido_da_pessoa and all(r["pessoa_pode"] for r in reservas):
        return ""
    partes = [f"{r['rotulo']} ({r['como']}): {r['fundamento']}"
              for r in reservas]
    sem_juiz = ("" if not all(r["pessoa_pode"] for r in reservas) else
                " Se quem pede é a própria pessoa registrada (ou o representante "
                "legal), marque essa declaração no formulário.")
    return ("Inteiro teor NÃO emitido: a norma reserva este caso ao juiz. "
            + " · ".join(partes)
            + " Informe a autorização ou requisição judicial (juízo, processo e "
            "data) ou emita em breve relato." + sem_juiz
            + " O sistema só avisa: quem decide é o oficial.")


# --------------------------------------------------- o requerimento em papel

def _limpo(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _data_br(valor: Any) -> str:
    s = _limpo(valor)[:10]
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    return f"{m[3]}/{m[2]}/{m[1]}" if m else s


def formatar_cpf(valor: Any) -> str:
    """CPF com pontos e traço quando tem 11 dígitos; senão, o que veio."""
    d = re.sub(r"\D", "", str(valor or ""))
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return _limpo(valor)


def _onde(lugar: dict) -> str:
    livro = _limpo(lugar.get("livro") or lugar.get("livro_numero"))
    folha = _limpo(lugar.get("folha"))
    termo = _limpo(lugar.get("termo"))
    return (f"Livro {livro or EM_BRANCO_CURTO}, folha {folha or EM_BRANCO_CURTO}, "
            f"termo {termo or EM_BRANCO_CURTO}")


def claros(*, assento: dict, lugar: dict, sv: dict,
           requerente_nome: Any = None, requerente_cpf: Any = None) -> dict:
    """Os claros do papel: o que é certo vem preenchido; o resto, linha. Só calcula."""
    import rc_certidao_inteiro_teor as RCIT
    cidade = _limpo(sv.get("ri_cidade"))
    uf = _limpo(sv.get("ri_uf"))
    lugar_txt = (f", {cidade}/{uf}" if cidade and uf else
                 f", {cidade}" if cidade else "")
    return {
        "serventia": _limpo(sv.get("unit_name")) or EM_BRANCO,
        "lugar": lugar_txt,
        "especie": RCIT._especie_por_extenso(assento.get("especie")),
        "nome": _limpo(assento.get("nome")) or EM_BRANCO,
        "onde": _onde(lugar),
        "matricula": _limpo(assento.get("matricula")) or EM_BRANCO,
        "data_registro": _data_br(assento.get("data_ato")) or EM_BRANCO_CURTO,
        "requerente_nome": _limpo(requerente_nome) or EM_BRANCO,
        "requerente_cpf": formatar_cpf(requerente_cpf) or EM_BRANCO_CURTO * 2,
    }


def texto(valores: dict, modelo: str | None = None) -> str:
    """O texto do requerimento com os claros preenchidos. Só calcula."""
    import rc_textos as TEXTOS
    return (modelo or TEXTOS.texto(CHAVE_DO_PAPEL)).format(**valores)


#: Os estilos do papel: alinhado à esquerda (o justificado da casa espalha as
#: linhas com traço), e a linha em branco com folga em cima, para a mão.
ESTILOS_ODF = (
    '<style:style style:name="P-req" style:family="paragraph" '
    'style:parent-style-name="Standard"><style:paragraph-properties '
    'fo:text-align="start" fo:margin-top="0.05cm" fo:margin-bottom="0.05cm"/>'
    '</style:style>'
    '<style:style style:name="P-req-titulo" style:family="paragraph" '
    'style:parent-style-name="Standard"><style:paragraph-properties '
    'fo:text-align="center" fo:margin-bottom="0.05cm"/><style:text-properties '
    'fo:font-weight="bold" style:font-weight-asian="bold"/></style:style>'
    '<style:style style:name="P-req-secao" style:family="paragraph" '
    'style:parent-style-name="Standard"><style:paragraph-properties '
    'fo:text-align="start" fo:margin-top="0.35cm" fo:margin-bottom="0.08cm" '
    'fo:keep-with-next="always"/><style:text-properties fo:font-weight="bold" '
    'style:font-weight-asian="bold"/></style:style>'
    '<style:style style:name="P-req-linha" style:family="paragraph" '
    'style:parent-style-name="Standard"><style:paragraph-properties '
    'fo:text-align="start" fo:margin-top="0.32cm" fo:margin-bottom="0cm"/>'
    '</style:style>'
    '<style:style style:name="P-req-texto" style:family="paragraph" '
    'style:parent-style-name="Standard"><style:paragraph-properties '
    'fo:text-align="justify" fo:margin-top="0.05cm" fo:margin-bottom="0.05cm"/>'
    '</style:style>'
)


def _estilo_da_linha(linha: str) -> tuple[str, str]:
    """(estilo, texto) de uma linha do papel. Só calcula.

    `# ` título centrado e em negrito; `## ` título de seção; linha só de
    traços (ou que termina em traços longos), linha para a mão; parágrafo
    longo sem traço, justificado; o resto, à esquerda.
    """
    if linha.startswith("# "):
        return "P-req-titulo", linha[2:].strip()
    if linha.startswith("## "):
        return "P-req-secao", linha[3:].strip()
    if re.search(r"_{8,}\s*$", linha) or re.fullmatch(r"[_\s()/,.:a-zç]*", linha):
        return "P-req-linha", linha
    if len(linha) > 120 and "___" not in linha:
        return "P-req-texto", linha
    return "P-req", linha


def odf(texto_pronto: str) -> str:
    """O corpo ODF do requerimento. Só calcula."""
    saida: list[str] = []
    for linha in str(texto_pronto or "").split("\n"):
        L = linha.rstrip()
        if not L.strip():
            continue
        estilo, conteudo = _estilo_da_linha(L)
        saida.append(f'<text:p text:style-name="{estilo}">{escape(conteudo)}</text:p>')
    return "".join(saida)


def odt(texto_pronto: str, *, titulo: str = "Requerimento de inteiro teor") -> bytes:
    """O `.odt` do requerimento. Só calcula."""
    from ri_odt import gerar_odt
    return gerar_odt(odf(texto_pronto), titulo=titulo, cabecalho_odf="",
                     estilos_do_conteudo=ESTILOS_ODF)


# ------------------------------------------------------ o que se recebeu

def registrar_recebimento(con: Any, assento_id: int, *, forma: str,
                          requerente_nome: Any, requerente_cpf: Any = None,
                          anexo_id: int | None = None, recebido_por: Any,
                          recebido_em: Any, observacao: Any = None,
                          tipo: Any = "REQUERIMENTO", processo: Any = None,
                          agora: str, usuario: str | None) -> int:
    """Grava o requerimento ASSINADO — ou a requisição judicial que o
    substitui — que a casa recebeu. ESCREVE. Devolve o id."""
    tipo = _limpo(tipo).upper() or "REQUERIMENTO"
    if tipo not in TIPOS:
        raise RequerimentoError("Diga se é o requerimento da parte ou a "
                                "requisição judicial.")
    if tipo == "REMESSA_JUDICIAL":
        # A remessa não se RECEBE: é a casa que remete, pelo ofício da
        # averiguação (`registrar_remessa_judicial`, RC014).
        raise RequerimentoError(
            "A remessa ao juízo da averiguação de paternidade não se registra "
            "aqui: ela nasce do ofício gerado no painel do termo de paternidade.")
    requisicao = tipo == "REQUISICAO_JUDICIAL"
    forma = _limpo(forma).upper()
    if forma not in FORMAS:
        raise RequerimentoError(
            f"Diga como {'o ofício' if requisicao else 'o requerimento'} chegou: "
            "digitalizado (anexe o arquivo) ou em papel.")
    nome = _limpo(requerente_nome)
    if not nome:
        raise RequerimentoError(
            "Escreva o juízo que requisita, como está no ofício." if requisicao
            else "Escreva o nome do requerente como está no requerimento assinado "
                 "(CNN, art. 117, § 3º: o requerimento identifica o requerente).")
    numero = _limpo(processo)
    if requisicao and not numero:
        raise RequerimentoError(
            "Escreva o número do processo (ou do ofício) da requisição judicial.")
    if forma == "DIGITALIZADO" and not anexo_id:
        raise RequerimentoError(
            "Anexe o ofício digitalizado." if requisicao
            else "Anexe o requerimento assinado e digitalizado.")
    quem = _limpo(recebido_por)
    quando = _limpo(recebido_em)
    if not quem or not quando:
        raise RequerimentoError(
            "Diga quem recebeu o requerimento e quando: fica gravado na auditoria.")
    bd = banco(con)
    if not bd.valor("SELECT 1 FROM rc_assentos WHERE id = %s", (int(assento_id),)):
        raise RequerimentoError("Assento não encontrado.")
    linha = bd.escrever(
        """INSERT INTO rc_requerimentos_inteiro_teor
               (assento_id, requerente_nome, requerente_cpf, tipo, processo,
                forma, anexo_id, recebido_por, recebido_em, observacao,
                registrado_em, registrado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (int(assento_id), nome,
         None if requisicao else (formatar_cpf(requerente_cpf) or None),
         tipo, numero or None, forma,
         int(anexo_id) if anexo_id else None, quem, quando,
         _limpo(observacao) or None, agora, usuario))
    return int(linha[0]["id"])


def do_assento(con: Any, assento_id: int) -> list[dict]:
    """Todos os requerimentos do assento, do mais novo ao mais velho. Só lê."""
    return banco(con).ler(
        "SELECT * FROM rc_requerimentos_inteiro_teor WHERE assento_id = %s "
        "ORDER BY id DESC", (int(assento_id),))


def disponiveis(con: Any, assento_id: int) -> list[dict]:
    """Os recebidos que ainda não serviram a nenhuma certidão. Só lê."""
    return [r for r in do_assento(con, assento_id)
            if not r.get("certidao_id") and not r.get("cancelado_em")]


def escolher_para_emitir(con: Any, assento_id: int,
                         requerimento_id: Any = None, *,
                         especie: Any = None,
                         restritos: list[dict] | None = None) -> dict | None:
    """O requerimento que autoriza este inteiro teor. Só lê; recusa se falta.

    Sem número escolhido, serve o único pendente; com dois ou mais, a tela
    tem de dizer qual. No óbito (`especie`), que a norma dispensa, devolve
    o escolhido se houver e, sem escolha, None — sem recusar. Com elemento
    restrito no termo (`elementos_restritos`), o requerimento é exigido em
    qualquer espécie, e a recusa diz por quê.
    """
    abertos = disponiveis(con, assento_id)
    escolhido = str(requerimento_id or "").strip()
    if escolhido:
        for r in abertos:
            if str(r["id"]) == escolhido:
                return r
        raise RequerimentoError(
            "O requerimento escolhido não é deste assento, já serviu a outra "
            "certidão ou foi cancelado. Escolha outro ou registre o recebimento.")
    if not exige_requerimento(especie) and not restritos:
        return None
    if not abertos:
        restrito = "".join(f" Atenção: {e['aviso']} ({e['fundamento']})"
                           for e in restritos or ())
        raise RequerimentoError(
            "Inteiro teor NÃO emitido: falta o requerimento escrito e assinado "
            f"({FUNDAMENTO_CURTO}).{restrito} Gere o requerimento, colha a assinatura e "
            "registre o recebimento (anexo digitalizado ou papel recebido) "
            "antes de emitir. A requisição judicial substitui o requerimento: "
            "registre o ofício no mesmo painel.")
    if len(abertos) > 1:
        raise RequerimentoError(
            "Há mais de um requerimento recebido para este assento: escolha "
            "qual deles a certidão atende.")
    return abertos[0]


def vincular_certidao(con: Any, requerimento_id: int, certidao_id: int, *,
                      agora: str) -> None:
    """Amarra o requerimento à certidão emitida. ESCREVE. Um uso só."""
    linha = banco(con).escrever(
        """UPDATE rc_requerimentos_inteiro_teor
              SET certidao_id = %s, usado_em = %s
            WHERE id = %s AND certidao_id IS NULL AND cancelado_em IS NULL
        RETURNING id""",
        (int(certidao_id), agora, int(requerimento_id)))
    if not linha:
        raise RequerimentoError(
            "O requerimento já serviu a outra certidão ou foi cancelado.")


def liberar_da_certidao(con: Any, certidao_id: int) -> None:
    """A certidão não saiu (o selo falhou): o requerimento volta a servir. ESCREVE."""
    banco(con).escrever(
        "UPDATE rc_requerimentos_inteiro_teor SET certidao_id = NULL, "
        "usado_em = NULL WHERE certidao_id = %s", (int(certidao_id),))


def cancelar(con: Any, requerimento_id: int, *, motivo: Any, agora: str,
             usuario: str | None) -> dict:
    """Cancela um requerimento registrado e ainda não usado. ESCREVE."""
    motivo = _limpo(motivo)
    if not motivo:
        raise RequerimentoError("Escreva o motivo do cancelamento.")
    linha = banco(con).escrever(
        """UPDATE rc_requerimentos_inteiro_teor
              SET cancelado_em = %s, cancelado_por = %s, cancelado_motivo = %s
            WHERE id = %s AND certidao_id IS NULL AND cancelado_em IS NULL
        RETURNING id, assento_id""",
        (agora, usuario, motivo, int(requerimento_id)))
    if not linha:
        raise RequerimentoError(
            "Só se cancela requerimento que ainda não serviu a uma certidão.")
    return dict(linha[0])


# -------------------------------- a remessa ao juízo (averiguação, RC014)

#: O nome com que a remessa entra na coluna do requerente: quem «pede» a
#: certidão é a lei, e quem a recebe é o juízo.
FUNDAMENTO_REMESSA = (
    "Lei nº 8.560/1992, art. 2º: no registro de nascimento só com a "
    "maternidade estabelecida, o oficial remete ao juiz certidão integral do "
    "registro e os dados do suposto pai, para a averiguação oficiosa")


def registrar_remessa_judicial(con: Any, assento_id: int, *, juizo: Any,
                               observacao: Any = None, agora: str,
                               usuario: str | None) -> int:
    """A linha da remessa ao juízo na trava do inteiro teor. ESCREVE.

    Não há requerimento recebido: é a casa que remete. A linha fica com o
    juízo no lugar do requerente, `forma` «REMESSA», quem gerou e quando, e
    serve — como as outras — a UMA certidão, se o titular emitir a via
    selada para o juízo pela ficha. A prévia que acompanha o ofício não a
    consome: não é certidão emitida.
    """
    juizo = _limpo(juizo)
    if not juizo:
        raise RequerimentoError("Escreva o juízo a que a remessa se destina.")
    bd = banco(con)
    if not bd.valor("SELECT 1 FROM rc_assentos WHERE id = %s", (int(assento_id),)):
        raise RequerimentoError("Assento não encontrado.")
    linha = bd.escrever(
        """INSERT INTO rc_requerimentos_inteiro_teor
               (assento_id, requerente_nome, tipo, forma, recebido_por,
                recebido_em, observacao, registrado_em, registrado_por)
           VALUES (%s,%s,'REMESSA_JUDICIAL','REMESSA',%s,%s,%s,%s,%s)
        RETURNING id""",
        (int(assento_id), f"Remessa de ofício ao juízo — {juizo}",
         _limpo(usuario) or "sistema", agora,
         _limpo(observacao) or FUNDAMENTO_REMESSA, agora, usuario))
    return int(linha[0]["id"])


def anotar_processo_da_remessa(con: Any, requerimento_id: int, *,
                               processo: Any) -> None:
    """Põe o número do PJe na linha da remessa, se ela ainda não tem. ESCREVE."""
    banco(con).escrever(
        "UPDATE rc_requerimentos_inteiro_teor SET processo = %s "
        "WHERE id = %s AND tipo = 'REMESSA_JUDICIAL' AND processo IS NULL",
        (_limpo(processo) or None, int(requerimento_id)))


def __getattr__(nome: str):
    """`MODELO_REQUERIMENTO` responde o padrão do papel no catálogo."""
    if nome.startswith("__"):
        raise AttributeError(nome)
    import modelos_da_casa as _MODELOS
    return _MODELOS.constante_antiga(__name__, nome)
