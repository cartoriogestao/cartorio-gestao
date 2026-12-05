"""O fundamento da paternidade no nascimento — em que se apoia o nome do pai.

    «O nome do pai constante da Declaração de Nascido Vivo não constitui prova
     ou presunção da paternidade, somente podendo ser lançado no registro de
     nascimento quando verificado nos termos da legislação civil vigente.»
                                            — Lei 6.015/1973, art. 54, § 2º

    «A paternidade […] também poderá ser lançada no registro de nascimento por
     força da presunção estabelecida no art. 1.597 do Código Civil, mediante
     apresentação de certidão do casamento com data de expedição posterior ao
     nascimento.»                     — CNN (Prov. CNJ 149/2023), art. 488, § 3º

    «Se o genitor que comparecer para o registro afirmar que estava separado de
     fato de seu cônjuge ao tempo da concepção, não se aplica a presunção
     prevista no parágrafo anterior.»                       — idem, § 4º

DE ONDE VEIO (RC013, 03/12/2026)
    A verificação da RC012 achou que, quando o pai tem nome e quem declara não
    é ele, o sistema lavrava sem perguntar em que o nome do pai se apoia, não
    pedia a certidão de casamento da presunção e não perguntava a separação de
    fato. O titular aprovou a correção («faça o que propos», 03/12/2026).

A TRAVA
    Nascimento lavrado no balcão (origem MANUAL), com o pai com nome e o
    declarante que não é o pai, não se lavra sem um destes fundamentos:

        PAI_DECLARA   o pai comparece e declara (LRP art. 52, 1º, «em conjunto»);
        INSTRUMENTO   procuração ou declaração do pai por instrumento;
        PRESUNCAO     presunção do CC, art. 1.597: os pais são casados entre si,
                      com a certidão de casamento apresentada e digitalizada;
        OUTRO         outro, descrito.

    É a mesma forma da trava do termo de paternidade do pai ignorado
    (`rc_paternidade`): conferida ANTES de gravar, gravada NA MESMA TRANSAÇÃO
    do assento. Carga e acervo (outras origens) trazem o papel que já existe e
    não são alcançados — e o assento já lavrado não passa por aqui: o
    fundamento vale só para a lavratura nova.

NADA DISTO SAI NO PAPEL
    O fundamento e os dados da certidão de casamento são PROVA, guardada na
    serventia: a tabela própria (`rc_fundamento_paternidade`) e a digitalização
    entre os documentos do assento (`attachments`, `rc_assento`). Não vão ao
    termo, à certidão nem à CRC: a Lei 8.560/1992, art. 5º, veda no registro de
    nascimento «qualquer referência […] ao lugar e cartório do casamento dos
    pais e ao estado civil destes», e o art. 6º, § 1º, o mesmo na certidão. Por
    isso a tabela é separada de `rc_assentos`: o que não está no assento não
    vira claro de modelo nem campo de carga por descuido. E o termo não diz
    «documentos arquivados» (recomendação da RC012, aceita): dizer que há prova
    da filiação já seria referir a natureza dela.

AS JANELAS DO ART. 1.597, I E II, SÓ AVISAM
    Nascido antes de 180 dias do casamento, ou mais de 300 dias depois da
    dissolução, o filho fica fora da janela da presunção. O sistema avisa, e
    quem decide é o oficial (decisão do titular nesta tarefa).
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, timedelta
from typing import Any

from bd_nativo import banco

PAI_DECLARA = "PAI_DECLARA"
INSTRUMENTO = "INSTRUMENTO"
PRESUNCAO = "PRESUNCAO"
OUTRO = "OUTRO"
FUNDAMENTOS = {
    PAI_DECLARA: "O pai declara",
    INSTRUMENTO: "Procuração ou declaração do pai por instrumento",
    PRESUNCAO: "Presunção do CC, art. 1.597: pais casados entre si",
    OUTRO: "Outro (descrever)",
}

#: O rótulo que acompanha o bloco em toda tela: o dado é de conferência.
NAO_SAI_NO_PAPEL = ("não sai no termo, na certidão nem na CRC "
                    "(Lei 8.560/1992, arts. 5º e 6º)")

#: A pergunta do § 4º: «sim» recusa a presunção.
SEPARACAO = {"NAO": "não", "SIM": "sim"}

#: A digitalização recebida na tela, antes de o assento existir. Na lavratura
#: ela ganha a linha do assento (`ANEXO_DO_ASSENTO`), com o mesmo arquivo.
ANEXO_PENDENTE = "RC_PROVA_PATERNIDADE"
ANEXO_DO_ASSENTO = "rc_assento"
DESCRICAO_DO_ANEXO = ("Certidão de casamento dos pais — prova da presunção "
                      "de paternidade (CC art. 1.597; CNN art. 488, § 3º). "
                      "Não sai no termo nem na certidão.")

DIAS_DEPOIS_DO_CASAMENTO = 180    # CC art. 1.597, I
DIAS_DEPOIS_DA_DISSOLUCAO = 300   # CC art. 1.597, II
DESCRICAO_MINIMA_LETRAS = 5
DESCRICAO_MAXIMA_LETRAS = 500
DIGITOS_DA_MATRICULA = 32

#: Os campos da tela, com o nome que têm no formulário e na tabela.
CAMPOS_DA_TELA = (
    "paternidade_fundamento", "paternidade_fundamento_descricao",
    "presuncao_separacao_de_fato", "presuncao_certidao_matricula",
    "pais_casamento_cartorio", "pais_casamento_lugar",
    "presuncao_certidao_livro", "presuncao_certidao_folha",
    "presuncao_certidao_termo", "presuncao_casamento_data",
    "presuncao_certidao_expedicao", "presuncao_dissolucao_data",
    "presuncao_certidao_anexo_id",
)
_COLUNA_DO_CAMPO = {
    "paternidade_fundamento": "fundamento",
    "paternidade_fundamento_descricao": "descricao",
    "presuncao_separacao_de_fato": "separacao_de_fato",
    "presuncao_certidao_matricula": "certidao_matricula",
    "pais_casamento_cartorio": "casamento_cartorio",
    "pais_casamento_lugar": "casamento_lugar",
    "presuncao_certidao_livro": "certidao_livro",
    "presuncao_certidao_folha": "certidao_folha",
    "presuncao_certidao_termo": "certidao_termo",
    "presuncao_casamento_data": "casamento_data",
    "presuncao_certidao_expedicao": "certidao_expedicao",
    "presuncao_dissolucao_data": "dissolucao_data",
    "presuncao_certidao_anexo_id": "anexo_id",
}
_CAMPOS_DA_PRESUNCAO = tuple(c for c in CAMPOS_DA_TELA if c not in (
    "paternidade_fundamento", "paternidade_fundamento_descricao"))

# A TABELA MORA EM `rc_schema.SCHEMA` (rc_fundamento_paternidade), com as
# outras do RCPN: duas declarações da mesma tabela divergiriam no primeiro
# conserto.


class FundamentoError(ValueError):
    """Erro de regra, com mensagem pronta para o balcão."""


def _texto(v: Any) -> str:
    return "" if v is None else " ".join(str(v).split())


def _normal(nome: Any) -> str:
    t = unicodedata.normalize("NFD", _texto(nome).upper())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _digitos(v: Any) -> str:
    return re.sub(r"\D", "", _texto(v))


def _pessoa(pessoas: list | None, papel: str) -> dict:
    for p in pessoas or []:
        if _texto((p or {}).get("papel")).upper() == papel:
            return dict(p)
    return {}


def _data(v: Any) -> date | None:
    t = _texto(v)[:10]
    try:
        return date.fromisoformat(t)
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", t)
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            return None
    return None


def _br(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _aviso(codigo: str, mensagem: str, campo: str = "") -> dict:
    """O aviso na forma da conferência dos dados (`rc_conferencia_dados`)."""
    return {"gravidade": "AVISA", "codigo": codigo, "mensagem": mensagem,
            "campo": campo}


def declarante_e_o_pai(pessoas: list | None) -> bool:
    """O declarante é o pai: o mesmo nome, ou o mesmo documento. Só calcula."""
    pai, dec = _pessoa(pessoas, "PAI"), _pessoa(pessoas, "DECLARANTE")
    if not _texto(pai.get("nome")) or not _texto(dec.get("nome")):
        return False
    if _normal(pai.get("nome")) == _normal(dec.get("nome")):
        return True
    doc_pai = _digitos(pai.get("documento_numero") or pai.get("cpf"))
    doc_dec = _digitos(dec.get("documento_numero") or dec.get("cpf"))
    return bool(doc_pai) and doc_pai == doc_dec


def exige_fundamento(especie: Any, pessoas: list | None, origem: Any) -> bool:
    """Nascimento do balcão com o pai com nome e o declarante que não é ele."""
    from rc_assento import e_declarado_ausente
    if _texto(especie).upper() != "NASCIMENTO":
        return False
    if (_texto(origem) or "MANUAL").upper() != "MANUAL":
        return False
    pai = _texto(_pessoa(pessoas, "PAI").get("nome"))
    if not pai or e_declarado_ausente(pai):
        return False
    return not declarante_e_o_pai(pessoas)


def do_formulario(form: Any) -> dict:
    """Os campos do fundamento que vieram da tela. Só lê."""
    get = getattr(form, "get", None) or (lambda _k, _d=None: None)
    return {c: _texto(get(c, "")) for c in CAMPOS_DA_TELA if _texto(get(c, ""))}


def conferir(especie: Any, pessoas: list | None, origem: Any,
             pedido: dict | None, *, data_fato: Any,
             hoje: date | None = None) -> tuple[dict | None, list[dict]]:
    """O fundamento que este nascimento exige, conferido. SÓ CONFERE.

    Devolve (o pedido limpo, os avisos), ou (None, []) quando o nascimento
    não exige fundamento — aí o que veio da tela é ignorado, e nada se grava.
    Recusa (`FundamentoError`) quando exige e ele não veio, ou veio sem o que
    a norma pede.
    """
    if not exige_fundamento(especie, pessoas, origem):
        return None, []
    p = {k: _texto(v) for k, v in (pedido or {}).items()}
    tipo = p.get("paternidade_fundamento", "").upper()
    if tipo not in FUNDAMENTOS:
        raise FundamentoError(
            "O pai tem nome e quem declara não é ele: antes de lavrar, diga em "
            "que se apoia o nome do pai — o pai declara; procuração ou "
            "declaração dele por instrumento; presunção do art. 1.597 do "
            "Código Civil (pais casados entre si, com a certidão de casamento); "
            "ou outro, descrito. O nome do pai na DNV não basta (Lei "
            "6.015/1973, art. 54, § 2º). Se o pai não é conhecido, deixe-o "
            "«ignorado» e faça o termo de paternidade.")
    limpo: dict[str, str] = {"paternidade_fundamento": tipo}
    descricao = p.get("paternidade_fundamento_descricao", "")
    if len(descricao) > DESCRICAO_MAXIMA_LETRAS:
        raise FundamentoError(
            f"A descrição do fundamento é texto curto: até "
            f"{DESCRICAO_MAXIMA_LETRAS} letras.")
    if tipo in (INSTRUMENTO, OUTRO) and len(descricao) < DESCRICAO_MINIMA_LETRAS:
        raise FundamentoError(
            "Descreva o instrumento do pai — procuração ou declaração, o "
            "tabelionato ou quem a firmou, e a data." if tipo == INSTRUMENTO
            else "«Outro» fundamento precisa da descrição: em que se apoia o "
                 "nome do pai.")
    if descricao:
        limpo["paternidade_fundamento_descricao"] = descricao
    if tipo != PRESUNCAO:
        return limpo, []
    return _conferir_presuncao(p, limpo, pessoas, data_fato, hoje or date.today())


def _conferir_presuncao(p: dict, limpo: dict, pessoas: list | None,
                        data_fato: Any, hoje: date) -> tuple[dict, list[dict]]:
    avisos: list[dict] = []
    # § 4º — A PERGUNTA VEM ANTES DA CERTIDÃO: com «sim», nada mais importa.
    separacao = p.get("presuncao_separacao_de_fato", "").upper()
    if separacao not in SEPARACAO:
        raise FundamentoError(
            "Na presunção, pergunte a quem compareceu se estava separado(a) de "
            "fato do cônjuge ao tempo da concepção, e marque a resposta (CNN, "
            "art. 488, § 4º).")
    if separacao == "SIM":
        raise FundamentoError(
            "O genitor afirmou a separação de fato ao tempo da concepção: a "
            "presunção do art. 1.597 do Código Civil não se aplica (CNN, art. "
            "488, § 4º). O nome do pai só entra se ele declarar, por "
            "instrumento dele ou pelo reconhecimento; senão, o pai fica "
            "«ignorado», com o termo de paternidade.")
    limpo["presuncao_separacao_de_fato"] = separacao

    # A CERTIDÃO APRESENTADA: a matrícula, ou o cartório com livro, folha e termo.
    matricula = _digitos(p.get("presuncao_certidao_matricula"))
    if matricula and len(matricula) != DIGITOS_DA_MATRICULA:
        raise FundamentoError(
            f"A matrícula da certidão de casamento tem {DIGITOS_DA_MATRICULA} "
            f"dígitos, e a digitada tem {len(matricula)}. Confira, ou informe "
            "o cartório, o livro, a folha e o termo.")
    antigos = ("pais_casamento_cartorio", "presuncao_certidao_livro",
               "presuncao_certidao_folha", "presuncao_certidao_termo")
    if not matricula and not all(p.get(c) for c in antigos):
        raise FundamentoError(
            "Identifique a certidão de casamento apresentada: a matrícula, ou o "
            "cartório, o livro, a folha e o termo do registro do casamento.")
    if matricula:
        limpo["presuncao_certidao_matricula"] = matricula
    for c in antigos + ("pais_casamento_lugar",):
        if p.get(c):
            limpo[c] = p[c]

    # AS DATAS: o casamento, a expedição (posterior ao nascimento) e a
    # dissolução, se a certidão a traz averbada.
    nascimento = _data(data_fato)
    casamento = _data(p.get("presuncao_casamento_data"))
    expedicao = _data(p.get("presuncao_certidao_expedicao"))
    if not casamento:
        raise FundamentoError(
            "Informe a data do casamento dos pais, como está na certidão.")
    if not expedicao:
        raise FundamentoError(
            "Informe a data de expedição da certidão de casamento: ela tem de "
            "ser posterior ao nascimento (CNN, art. 488, § 3º).")
    if expedicao > hoje:
        raise FundamentoError(
            f"A data de expedição da certidão ({_br(expedicao)}) está no "
            "futuro. Confira a data.")
    if expedicao < casamento:
        raise FundamentoError(
            f"A certidão não pode ter sido expedida ({_br(expedicao)}) antes do "
            f"casamento ({_br(casamento)}). Confira as datas.")
    if nascimento is None:
        raise FundamentoError(
            "Sem a data do nascimento não se confere a certidão de casamento: "
            "ela tem de ser expedida depois do nascimento.")
    if expedicao < nascimento:
        raise FundamentoError(
            f"A certidão de casamento foi expedida em {_br(expedicao)}, antes "
            f"do nascimento ({_br(nascimento)}). A presunção exige certidão "
            "com data de expedição posterior ao nascimento (CNN, art. 488, "
            "§ 3º): peça uma certidão atualizada.")
    if expedicao == nascimento:
        avisos.append(_aviso(
            "PRESUNCAO_EXPEDIDA_NO_DIA",
            "A certidão de casamento foi expedida no dia do nascimento: confira "
            "que foi depois do parto (CNN, art. 488, § 3º).",
            "presuncao_certidao_expedicao"))
    limpo["presuncao_casamento_data"] = casamento.isoformat()
    limpo["presuncao_certidao_expedicao"] = expedicao.isoformat()

    dissolucao = None
    if p.get("presuncao_dissolucao_data"):
        dissolucao = _data(p["presuncao_dissolucao_data"])
        if not dissolucao:
            raise FundamentoError("A data da dissolução não é uma data válida.")
        if dissolucao < casamento:
            raise FundamentoError(
                "A dissolução não pode ser anterior ao casamento. Confira as "
                "datas.")
        limpo["presuncao_dissolucao_data"] = dissolucao.isoformat()

    # AS JANELAS DO ART. 1.597 — SÓ AVISAM.
    if nascimento < casamento + timedelta(days=DIAS_DEPOIS_DO_CASAMENTO):
        avisos.append(_aviso(
            "PRESUNCAO_FORA_DA_JANELA_I",
            f"O nascimento ({_br(nascimento)}) foi antes de 180 dias do "
            f"casamento ({_br(casamento)}): fora da janela do art. 1.597, I, do "
            "Código Civil. A presunção conta da convivência conjugal; confira "
            "com o oficial antes de lavrar por ela.",
            "presuncao_casamento_data"))
    if dissolucao and nascimento > dissolucao + timedelta(
            days=DIAS_DEPOIS_DA_DISSOLUCAO):
        avisos.append(_aviso(
            "PRESUNCAO_FORA_DA_JANELA_II",
            f"O nascimento ({_br(nascimento)}) foi mais de 300 dias depois da "
            f"dissolução ({_br(dissolucao)}): fora da janela do art. 1.597, II, "
            "do Código Civil. Confira com o oficial antes de lavrar por ela.",
            "presuncao_dissolucao_data"))

    # O ESTADO CIVIL É DADO DE CONFERÊNCIA: o que não bate com a presunção, avisa.
    if not dissolucao:
        for papel, rotulo in (("MAE", "a mãe"), ("PAI", "o pai")):
            civil = _normal(_pessoa(pessoas, papel).get("estado_civil"))
            if civil and not civil.startswith("CASAD"):
                avisos.append(_aviso(
                    "PRESUNCAO_ESTADO_CIVIL",
                    f"A presunção supõe os pais casados entre si, e {rotulo} "
                    f"consta «{_texto(_pessoa(pessoas, papel).get('estado_civil')).lower()}». "
                    "Confira o estado civil (dado de conferência, que não sai no "
                    "termo).",
                    f"filiacao{1 if papel == 'MAE' else 2}_estado_civil"))

    anexo = _digitos(p.get("presuncao_certidao_anexo_id"))
    if not anexo:
        raise FundamentoError(
            "Anexe a digitalização da certidão de casamento apresentada: ela é "
            "a prova da presunção e fica entre os documentos do assento (não "
            "sai no termo nem na certidão).")
    limpo["presuncao_certidao_anexo_id"] = anexo
    return limpo, avisos


# ------------------------------------------------------------ a gravação

def anexo_recebido(con: Any, anexo_id: Any) -> dict | None:
    """A digitalização recebida pela tela (pendente ou já do assento)."""
    n = _digitos(anexo_id)
    if not n:
        return None
    linha = banco(con).um(
        "SELECT * FROM attachments WHERE id=%s AND entity_type IN (%s, %s)",
        (int(n), ANEXO_PENDENTE, ANEXO_DO_ASSENTO))
    return dict(linha) if linha else None


def receber_digitalizacao(con: Any, info: dict, *, agora: str,
                          por_id: int | None) -> int:
    """Guarda a digitalização que chegou antes de o assento existir. ESCREVE.

    `info` é o que `storage.save_upload` devolve. A linha fica pendente
    (`ANEXO_PENDENTE`) até a lavratura, que a liga ao assento.
    """
    return int(banco(con).escrever(
        "INSERT INTO attachments(entity_type, entity_id, original_name, "
        "stored_name, stored_path, sha256, size_bytes, description, "
        "uploaded_by, uploaded_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "RETURNING id",
        (ANEXO_PENDENTE, 0, info["original_name"], info["stored_name"],
         info["stored_path"], info["sha256"], info["size_bytes"],
         "Certidão de casamento recebida na tela, antes da lavratura",
         por_id, agora))[0]["id"])


def _ligar_ao_assento(con: Any, anexo_id: Any, assento_id: int, *,
                      agora: str) -> int:
    """A digitalização passa a ser documento do assento: o mesmo arquivo,
    numa linha nova de `attachments`. ESCREVE. Devolve o id dessa linha."""
    a = anexo_recebido(con, anexo_id)
    if not a:
        raise FundamentoError(
            "A digitalização da certidão de casamento não foi achada. Anexe o "
            "arquivo de novo.")
    bd = banco(con)
    if a["entity_type"] == ANEXO_DO_ASSENTO and int(a["entity_id"]) == int(assento_id):
        return int(a["id"])
    ja = bd.um("SELECT id FROM attachments WHERE entity_type=%s AND entity_id=%s "
               "AND sha256=%s ORDER BY id LIMIT 1",
               (ANEXO_DO_ASSENTO, int(assento_id), a["sha256"]))
    if ja:
        bd.escrever("UPDATE attachments SET description=%s WHERE id=%s",
                    (DESCRICAO_DO_ANEXO, int(ja["id"])))
        return int(ja["id"])
    return int(bd.escrever(
        "INSERT INTO attachments(entity_type, entity_id, original_name, "
        "stored_name, stored_path, sha256, size_bytes, description, "
        "uploaded_by, uploaded_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
        "RETURNING id",
        (ANEXO_DO_ASSENTO, int(assento_id), a["original_name"],
         a["stored_name"], a["stored_path"], a["sha256"], a["size_bytes"],
         DESCRICAO_DO_ANEXO, a.get("uploaded_by"), agora))[0]["id"])


def gravar(con: Any, assento_id: int, limpo: dict, avisos: list[dict], *,
           agora: str, usuario: str | None) -> dict:
    """Grava (ou troca) o fundamento do assento. ESCREVE.

    Chamada na transação da lavratura — ato sem fundamento não existe, e
    fundamento sem ato também não — e na correção da ficha.
    """
    linha = {col: None for col in _COLUNA_DO_CAMPO.values()}
    for campo, valor in limpo.items():
        linha[_COLUNA_DO_CAMPO[campo]] = valor
    if limpo.get("paternidade_fundamento") == PRESUNCAO:
        linha["anexo_id"] = _ligar_ao_assento(
            con, limpo["presuncao_certidao_anexo_id"], assento_id, agora=agora)
    else:
        linha["anexo_id"] = None
    linha["avisos_json"] = json.dumps(
        [a["mensagem"] for a in avisos], ensure_ascii=False) if avisos else None
    bd = banco(con)
    colunas = list(linha)
    if bd.um("SELECT 1 FROM rc_fundamento_paternidade WHERE assento_id=%s",
             (int(assento_id),)):
        bd.escrever(
            "UPDATE rc_fundamento_paternidade SET "
            + ", ".join(f"{c}=%s" for c in colunas)
            + ", alterado_em=%s, alterado_por=%s WHERE assento_id=%s",
            (*[linha[c] for c in colunas], agora, usuario, int(assento_id)))
    else:
        bd.escrever(
            "INSERT INTO rc_fundamento_paternidade(assento_id, "
            + ", ".join(colunas) + ", criado_em, criado_por) VALUES ("
            + ", ".join(["%s"] * (len(colunas) + 3)) + ")",
            (int(assento_id), *[linha[c] for c in colunas], agora, usuario))
    return linha


def do_assento(con: Any, assento_id: int) -> dict | None:
    """O fundamento gravado, ou None (assento antigo, ou que não o exigia)."""
    bd = banco(con)
    if not bd.tem_tabela("rc_fundamento_paternidade"):
        return None
    linha = bd.um("SELECT * FROM rc_fundamento_paternidade WHERE assento_id=%s",
                  (int(assento_id),))
    if not linha:
        return None
    d = dict(linha)
    d["rotulo"] = FUNDAMENTOS.get(d.get("fundamento") or "", d.get("fundamento"))
    for coluna in ("casamento_data", "certidao_expedicao", "dissolucao_data"):
        dia = _data(d.get(coluna))
        d[f"{coluna}_br"] = _br(dia) if dia else ""
    return d


def para_o_formulario(gravado: dict | None) -> dict:
    """O fundamento gravado com os nomes dos campos da tela. Só calcula."""
    if not gravado:
        return {}
    saida = {}
    for campo, coluna in _COLUNA_DO_CAMPO.items():
        v = gravado.get(coluna)
        if v not in (None, ""):
            saida[campo] = str(v)
    return saida


def mudou(gravado: dict | None, pedido: dict) -> bool:
    """A tela mandou fundamento diferente do gravado? Só calcula."""
    antes = para_o_formulario(gravado)
    depois = {k: v for k, v in pedido.items() if v}
    return bool(depois) and depois != antes
