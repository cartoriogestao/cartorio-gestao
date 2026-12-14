"""A alteração de prenome a pedido e as comunicações que ela deve (RC015).

    «vamos resolver o procedimento para essas omissoes nao acontecerem mais»
     — o titular, 06/12/2026, depois do relatório RC015

O QUE A RC015 ACHOU
    Nove alterações de prenome a pedido do registrado — seis do art. 56 da LRP
    e três de prenome e gênero (CNN, arts. 516 a 523) — e, das comunicações que
    a norma manda fazer depois de cada uma, NENHUMA com rastro no sistema. Não
    era descuido de uma pessoa: o sistema não sabia que a averbação era desse
    tipo (a «natureza» gravada era cpf_347, outra ou retificação), não pedia os
    dados que a averbação tem de conter e não deixava nada pendente depois.

O PROCEDIMENTO, COMO FICA
    1. A averbação escolhe a HIPÓTESE pela natureza: `prenome_art56` ou
       `prenome_genero`. Teor que fala em alteração de prenome com outra
       natureza é recusado (`parece_alteracao_de_prenome`), salvo quando quem
       lança declara que não é alteração a pedido (ordem judicial, art. 110).
    2. A tela pede os dados que a averbação tem de conter (LRP art. 56, § 2º;
       CNN art. 515-F): o nome anterior e o novo, RG, CPF, título de eleitor e
       passaporte — ou a declaração de que a pessoa não tem título ou
       passaporte. O teor tem de trazer o nome novo e, no art. 56, o anterior e
       os números informados (`faltas_no_teor`).
    3. O art. 56 só se faz uma vez pela via extrajudicial (CNN art. 515-D):
       a segunda é recusada (`conferir`).
    4. Gravada a averbação (e saído o selo), nasce a linha em
       `rc_alteracoes_prenome` (`abrir`), e com ela as comunicações DEVIDAS
       (`DESTINOS`). Cada uma fica pendente — na ficha do assento e no painel
       das comunicações do RCPN — até alguém registrar que a fez (meio, data e
       protocolo ou comprovante) ou que ela não era devida (motivo escrito).
    5. A averbação antiga (as nove da RC015) entra pelo mesmo caminho, pela
       ficha: «esta averbação é alteração de prenome a pedido»
       (`abrir` com `origem=ATO_ANTERIOR`), e as comunicações dela passam a
       aparecer como pendentes, para o titular decidir caso a caso.

O QUE ESTE MÓDULO NÃO FAZ
    Não comunica, não publica, não anota e não cobra: monta o ofício
    (`claros` e `texto`) e guarda o que o balcão registrou. A cobrança das
    comunicações (art. 56, § 3º, «a expensas do requerente», e CNN art. 515-G,
    «sem custo») é decisão do titular, e fica fora.

FUNDAMENTO
    Lei 6.015/1973, art. 56 (caput e §§ 1º a 4º), arts. 106 e 107.
    CNN/CNJ (Prov. 149/2023, com o Prov. 153/2023), arts. 184, 236, 515-D,
    515-F, 515-G, 515-Q, 516 a 523.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any

from bd_nativo import banco

ART56 = "ART56"
GENERO = "GENERO"

#: A natureza do formulário de averbação → a hipótese.
NATUREZAS: dict[str, str] = {"prenome_art56": ART56, "prenome_genero": GENERO}

HIPOTESES: dict[str, dict] = {
    ART56: {"natureza": "prenome_art56",
            "rotulo": "Alteração de prenome a pedido (LRP, art. 56)",
            "objeto": "alteração de prenome",
            "fundamento": "Lei n.º 6.015/1973, art. 56; Provimento CNJ n.º "
                          "149/2023, arts. 515-D a 515-T"},
    GENERO: {"natureza": "prenome_genero",
             "rotulo": "Alteração de prenome e gênero (CNN, arts. 516 a 523)",
             "objeto": "alteração de prenome e gênero",
             "fundamento": "Provimento CNJ n.º 149/2023, arts. 516 a 523"},
}

# --------------------------------------------------------- as comunicações
#
# UMA LINHA POR DESTINO, cada uma com o artigo. `hipoteses` diz em qual das
# duas ela é devida; `sem` é o campo que, marcado, a dispensa sozinho (a pessoa
# declarou não ter o documento). A PUBLICAÇÃO só existe no art. 56: a de gênero
# é sigilosa (CNN art. 519) e não se publica.
DESTINOS: tuple[dict, ...] = (
    {"chave": "IDENTIFICACAO",
     "orgao": "Órgão de identificação (RG)",
     "fundamento": "LRP art. 56, § 3º; CNN arts. 515-G e 522",
     "meio": "CRC", "hipoteses": (ART56, GENERO), "oficio": True},
    {"chave": "RECEITA",
     "orgao": "Receita Federal (CPF)",
     "fundamento": "LRP art. 56, § 3º; CNN arts. 515-G e 522",
     "meio": "CRC", "hipoteses": (ART56, GENERO), "oficio": True},
    {"chave": "TSE",
     "orgao": "Justiça Eleitoral (título de eleitor)",
     "fundamento": "LRP art. 56, § 3º; CNN arts. 184, 515-G e 522",
     "meio": "Malote Digital, de preferência (CNN art. 184)",
     "hipoteses": (ART56, GENERO), "sem": "sem_titulo", "oficio": True},
    {"chave": "PASSAPORTE",
     "orgao": "Polícia Federal (passaporte)",
     "fundamento": "LRP art. 56, § 3º; CNN arts. 515-G e 522",
     "meio": "CRC", "hipoteses": (ART56, GENERO), "sem": "sem_passaporte",
     "oficio": True},
    {"chave": "PUBLICACAO",
     "orgao": "Publicação eletrônica na CRC",
     "fundamento": "LRP art. 56, caput; CNN art. 515-F, § 4º",
     "meio": "CRC", "hipoteses": (ART56,), "oficio": False},
    {"chave": "ANOTACAO",
     "orgao": "Serventias dos atos anteriores (casamento, filhos)",
     "fundamento": "LRP arts. 106 e 107; CNN arts. 236 e 515-Q",
     "meio": "CRC", "hipoteses": (ART56, GENERO), "oficio": True},
)
POR_CHAVE: dict[str, dict] = {d["chave"]: d for d in DESTINOS}

#: O motivo gravado quando a própria declaração dispensa o destino.
MOTIVO_SEM = {"sem_titulo": "a pessoa declarou não ter título de eleitor",
              "sem_passaporte": "a pessoa declarou não ter passaporte "
                                "(CNN art. 515-F, § 2º)"}

#: PRAZO DA CASA, por analogia ao art. 106 da LRP (5 dias para a anotação): a
#: norma do art. 56 não dá prazo às comunicações. Passado ele, a pendência fica
#: «atrasada» no painel. Decisão de prazo é do titular; este é o ponto de partida.
PRAZO_DIAS = 5

FEITA, DISPENSADA = "FEITA", "DISPENSADA"
MEIOS = ("CRC", "Malote Digital", "Ofício físico", "E-mail", "Sistema do órgão")

ORIGEM_LANCAMENTO = "LANCAMENTO"
ORIGEM_ATO_ANTERIOR = "ATO_ANTERIOR"

SEXOS = {"M": "MASCULINO", "F": "FEMININO"}

#: O papel do ofício, editável em Modelos, e uma peça por destino.
CHAVE_DO_PAPEL = "RC_OFICIO_ALTERACAO_PRENOME"

#: A origem do número na série dos ofícios expedidos (`oficios_expedidos`,
#: 14/12/2026): um ofício por destino de cada alteração, «rc_alteracoes_prenome/TSE».
ORIGEM_DO_OFICIO = "rc_alteracoes_prenome"


def origem_do_oficio(destino: str) -> str:
    """A origem do ofício daquele destino na série da casa. Só calcula.

    Recusa o destino que não sai por ofício, ANTES de gastar número.
    """
    if destino not in POR_CHAVE or not POR_CHAVE[destino]["oficio"]:
        raise AlteracaoError("Esta comunicação não sai por ofício.")
    return f"{ORIGEM_DO_OFICIO}/{destino}"


def peca_do_destino(destino: str) -> str:
    """A peça do papel com o pedido próprio daquele destino."""
    return f"{CHAVE_DO_PAPEL}__{destino.lower()}"


EM_BRANCO = "_" * 30
EM_BRANCO_CURTO = "_" * 10


class AlteracaoError(ValueError):
    """Erro de regra, com mensagem pronta para o balcão."""


def _limpo(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _sem_acento(texto: Any) -> str:
    t = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in t if not unicodedata.combining(c)).lower()


def _alfanumerico(v: Any) -> str:
    return re.sub(r"[^0-9a-z]", "", _sem_acento(v))


def _data_br(iso: Any) -> str:
    t = _limpo(iso)[:10]
    if len(t) == 10 and t[4] == "-" and t[7] == "-":
        return f"{t[8:10]}/{t[5:7]}/{t[:4]}"
    return t


# ------------------------------------------------- reconhecer pelo teor
#
# MEDIDO NA RÉPLICA EM 06/12/2026: das averbações da casa, estas frases pegam
# as alterações de prenome a pedido (e a versão errada de uma delas) e mais
# nenhuma. «alteração do nome», sem o «pre», pegava dezessete outras —
# casamento, divórcio, retificação — e ficou de fora de propósito.
_PARECE = re.compile(
    r"art(?:igo|\.)?\s*56\b"
    r"|\b515-?[a-h]\b"
    r"|imotivad"
    r"|identidade de genero|autopercebid|transgener"
    r"|prenome e (?:genero|sexo)"
    r"|lteracao de seu sexo"
    r"|alteracao (?:extrajudicial )?d[eo] prenome"
    r"|em substituicao ao anteriormente adotado"
    r"|passa a adotar o prenome")


def parece_alteracao_de_prenome(teor: Any) -> bool:
    """O teor fala em alteração de prenome a pedido? Só lê."""
    return bool(_PARECE.search(_sem_acento(teor)))


def hipotese_da_natureza(natureza: Any) -> str | None:
    return NATUREZAS.get(_limpo(natureza))


# ------------------------------------------------------- os dados exigidos

def dados_do_form(campo) -> dict:
    """Os campos da alteração, lidos do formulário (`campo(nome)`)."""
    return {"nome_anterior": _limpo(campo("alt_nome_anterior")),
            "nome_novo": _limpo(campo("novo_nome")),
            "sexo_novo": _limpo(campo("alt_sexo_novo")).upper()[:1],
            "rg": _limpo(campo("alt_rg")),
            "cpf": _limpo(campo("alt_cpf")),
            "titulo": _limpo(campo("alt_titulo")),
            "sem_titulo": campo("alt_sem_titulo") == "1",
            "passaporte": _limpo(campo("alt_passaporte")),
            "sem_passaporte": campo("alt_sem_passaporte") == "1"}


def conferir(con: Any, assento_id: int, hipotese: str, dados: dict, *,
             teor: Any = None, origem: str = ORIGEM_LANCAMENTO,
             ato_id: int | None = None) -> dict:
    """Confere a alteração ANTES de gravar. Só lê. Devolve os dados limpos.

    No lançamento novo, tudo o que a averbação tem de conter é exigido (LRP
    art. 56, § 2º; CNN art. 515-F). Na averbação antiga (`ATO_ANTERIOR`) só o
    nome novo: o que ela não trouxe, o ofício leva em branco.
    """
    from cpf_cnpj import cpf_valido, formatar_cpf
    if hipotese not in HIPOTESES:
        raise AlteracaoError("Escolha se é alteração de prenome do art. 56 ou "
                             "de prenome e gênero.")
    bd = banco(con)
    assento = bd.um("SELECT id, nome, especie, situacao FROM rc_assentos "
                    "WHERE id = %s", (int(assento_id),))
    if not assento:
        raise AlteracaoError("Assento não encontrado.")
    d = dict(dados)
    d["nome_anterior"] = _limpo(d.get("nome_anterior")) or _limpo(assento["nome"])
    d["nome_novo"] = _limpo(d.get("nome_novo")).upper()
    d["sexo_novo"] = _limpo(d.get("sexo_novo")).upper()[:1]
    novo = origem == ORIGEM_LANCAMENTO
    if hipotese == ART56 and not d["nome_novo"]:
        raise AlteracaoError("Informe o nome novo do registrado (campo «Nome "
                             "novo do registrado»).")
    if hipotese == GENERO and not (d["nome_novo"] or d["sexo_novo"]):
        raise AlteracaoError("Informe o nome novo, o gênero novo, ou os dois.")
    if d["sexo_novo"] and d["sexo_novo"] not in SEXOS:
        raise AlteracaoError("O gênero novo é MASCULINO ou FEMININO.")
    if (hipotese == ART56 and novo
            and _sem_acento(d["nome_novo"]) == _sem_acento(d["nome_anterior"])):
        raise AlteracaoError("O nome novo é igual ao atual: não há alteração.")
    if d.get("cpf"):
        if not cpf_valido(d["cpf"]):
            raise AlteracaoError(f"O CPF {d['cpf']} não confere (dígito "
                                 "verificador).")
        d["cpf"] = formatar_cpf(d["cpf"])
    if novo:
        faltam = []
        if not d.get("rg"):
            faltam.append("o RG")
        if not d.get("cpf"):
            faltam.append("o CPF")
        if not (d.get("titulo") or d.get("sem_titulo")):
            faltam.append("o título de eleitor (ou marque que não tem)")
        if not (d.get("passaporte") or d.get("sem_passaporte")):
            faltam.append("o passaporte (ou marque que não tem)")
        if faltam:
            raise AlteracaoError(
                "A averbação da alteração de prenome tem de conter "
                + ", ".join(faltam) + " (LRP art. 56, § 2º; CNN art. 515-F).")
        falta_no_teor = faltas_no_teor(hipotese, teor, d)
        if falta_no_teor:
            raise AlteracaoError(
                "O teor da averbação não traz " + ", ".join(falta_no_teor)
                + ". Escreva no teor o que a averbação tem de conter "
                  "(CNN art. 515-F).")
    if hipotese == ART56:
        anterior = bd.um(
            "SELECT ato_id FROM rc_alteracoes_prenome WHERE assento_id = %s "
            "AND hipotese = %s AND (%s::bigint IS NULL OR ato_id <> %s)",
            (int(assento_id), ART56, ato_id, ato_id))
        if anterior and novo:
            raise AlteracaoError(
                "Este registro já teve alteração de prenome pelo art. 56 (ato "
                f"{anterior['ato_id']}). Pela via extrajudicial ela só se faz "
                "uma vez; a nova depende de decisão judicial (LRP art. 56, "
                "§ 1º; CNN art. 515-D).")
    return d


def faltas_no_teor(hipotese: str, teor: Any, dados: dict) -> list[str]:
    """O que o teor deixou de trazer. Só lê.

    Nome: comparado sem acento. Documentos: pelas letras e números, sem
    pontuação nem espaço (o teor pode escrever o CPF com ou sem pontos).
    """
    texto = _sem_acento(teor)
    corrido = _alfanumerico(teor)
    falta = []
    if dados.get("nome_novo") and _sem_acento(dados["nome_novo"]) not in texto:
        falta.append("o nome novo")
    if hipotese != ART56:
        return falta
    anterior = _sem_acento(dados.get("nome_anterior")).split()
    if anterior and anterior[0] not in texto:
        falta.append("o prenome anterior")
    for chave, rotulo in (("rg", "o RG"), ("cpf", "o CPF"),
                          ("titulo", "o título de eleitor"),
                          ("passaporte", "o passaporte")):
        numero = _alfanumerico(dados.get(chave))
        if numero and numero not in corrido:
            falta.append(rotulo)
    if dados.get("sem_passaporte") and "passaporte" not in texto:
        falta.append("a declaração de que não tem passaporte")
    return falta


# ---------------------------------------------------------------- gravar

def abrir(con: Any, *, ato_id: int, hipotese: str, dados: dict, agora: str,
          usuario: str | None = None,
          origem: str = ORIGEM_LANCAMENTO) -> dict:
    """Grava a alteração ligada à averbação, e as dispensas automáticas. ESCREVE.

    `dados` são os de `conferir`. A averbação tem de existir e ser AVERBACAO;
    uma averbação só tem uma alteração.
    """
    bd = banco(con)
    ato = bd.um("SELECT id, assento_id, tipo FROM rc_atos WHERE id = %s",
                (int(ato_id),))
    if not ato or ato["tipo"] != "AVERBACAO":
        raise AlteracaoError("Só uma averbação pode ser alteração de prenome.")
    if bd.um("SELECT id FROM rc_alteracoes_prenome WHERE ato_id = %s",
             (int(ato_id),)):
        raise AlteracaoError("Esta averbação já está marcada como alteração "
                             "de prenome.")
    sexo_anterior = bd.valor(
        "SELECT sexo FROM rc_pessoas WHERE assento_id = %s AND papel = "
        "'REGISTRADO' ORDER BY id LIMIT 1", (int(ato["assento_id"]),))
    linha = bd.escrever(
        """INSERT INTO rc_alteracoes_prenome
               (ato_id, assento_id, hipotese, origem, nome_anterior, nome_novo,
                sexo_anterior, sexo_novo, rg, cpf, titulo, sem_titulo,
                passaporte, sem_passaporte, registrada_em, registrada_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (int(ato_id), int(ato["assento_id"]), hipotese, origem,
         dados.get("nome_anterior") or None, dados.get("nome_novo") or None,
         _limpo(sexo_anterior) or None, dados.get("sexo_novo") or None,
         dados.get("rg") or None, dados.get("cpf") or None,
         dados.get("titulo") or None, 1 if dados.get("sem_titulo") else 0,
         dados.get("passaporte") or None,
         1 if dados.get("sem_passaporte") else 0, agora, usuario))
    alteracao_id = int(linha[0]["id"])
    for d in destinos_da(hipotese):
        if d.get("sem") and dados.get(d["sem"]):
            _gravar_envio(bd, alteracao_id, d["chave"], situacao=DISPENSADA,
                          motivo=MOTIVO_SEM[d["sem"]], agora=agora,
                          usuario=usuario)
    return {"id": alteracao_id, "assento_id": int(ato["assento_id"]),
            "hipotese": hipotese}


def destinos_da(hipotese: str) -> list[dict]:
    return [d for d in DESTINOS if hipotese in d["hipoteses"]]


def _gravar_envio(bd, alteracao_id: int, destino: str, *, situacao: str,
                  agora: str, usuario: str | None, meio: str | None = None,
                  feita_em: str | None = None, protocolo: str | None = None,
                  anexo_id: int | None = None, motivo: str | None = None) -> int:
    linha = bd.escrever(
        """INSERT INTO rc_alteracao_prenome_envios
               (alteracao_id, destino, situacao, meio, feita_em, protocolo,
                anexo_id, motivo, registrado_em, registrado_por)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (int(alteracao_id), destino, situacao, meio, feita_em, protocolo,
         anexo_id, motivo, agora, usuario))
    return int(linha[0]["id"])


def registrar_envio(con: Any, alteracao_id: int, destino: str, *,
                    situacao: str, agora: str, usuario: str | None = None,
                    meio: Any = None, feita_em: Any = None,
                    protocolo: Any = None, anexo_id: int | None = None,
                    motivo: Any = None) -> dict:
    """Registra que a comunicação foi FEITA, ou por que foi DISPENSADA. ESCREVE.

    FEITA exige o meio, a data (não futura, não anterior à averbação) e o
    protocolo ou o comprovante anexado. DISPENSADA exige o motivo escrito.
    """
    bd = banco(con)
    alt = bd.um("""SELECT p.*, a.data_ato FROM rc_alteracoes_prenome p
                   JOIN rc_atos a ON a.id = p.ato_id WHERE p.id = %s""",
                (int(alteracao_id),))
    if not alt:
        raise AlteracaoError("Alteração de prenome não encontrada.")
    if destino not in {d["chave"] for d in destinos_da(alt["hipotese"])}:
        raise AlteracaoError("Esta comunicação não é devida nesta alteração.")
    if bd.um("SELECT id FROM rc_alteracao_prenome_envios WHERE alteracao_id "
             "= %s AND destino = %s", (int(alteracao_id), destino)):
        raise AlteracaoError("Esta comunicação já está registrada.")
    if situacao == DISPENSADA:
        motivo = _limpo(motivo)
        if len(motivo) < 10:
            raise AlteracaoError("Escreva por que esta comunicação não é "
                                 "devida (ao menos uma frase).")
        envio = _gravar_envio(bd, alteracao_id, destino, situacao=DISPENSADA,
                              motivo=motivo, agora=agora, usuario=usuario)
    elif situacao == FEITA:
        meio, protocolo = _limpo(meio), _limpo(protocolo)
        feita_em = _limpo(feita_em)[:10]
        if not meio:
            raise AlteracaoError("Diga por onde a comunicação saiu.")
        try:
            dia = date.fromisoformat(feita_em)
        except ValueError as erro:
            raise AlteracaoError("Informe a data em que a comunicação saiu.") \
                from erro
        if dia.isoformat() > _limpo(agora)[:10]:
            raise AlteracaoError("A data do envio não pode ser futura.")
        if dia.isoformat() < _limpo(alt["data_ato"])[:10]:
            raise AlteracaoError("A data do envio é anterior à averbação.")
        if not (protocolo or anexo_id):
            raise AlteracaoError("Informe o protocolo do envio ou anexe o "
                                 "comprovante.")
        envio = _gravar_envio(bd, alteracao_id, destino, situacao=FEITA,
                              meio=meio, feita_em=dia.isoformat(),
                              protocolo=protocolo or None, anexo_id=anexo_id,
                              agora=agora, usuario=usuario)
    else:
        raise AlteracaoError("Situação desconhecida.")
    return {"id": envio, "assento_id": int(alt["assento_id"]),
            "ato_id": int(alt["ato_id"]), "destino": destino,
            "situacao": situacao}


# ------------------------------------------------------------------ ler

def _vence(data_ato: Any) -> str:
    from datetime import timedelta
    try:
        return (date.fromisoformat(_limpo(data_ato)[:10])
                + timedelta(days=PRAZO_DIAS)).isoformat()
    except ValueError:
        return ""


def _montar(bd, alt: dict, hoje: str = "") -> dict:
    envios = {e["destino"]: e for e in bd.ler(
        "SELECT * FROM rc_alteracao_prenome_envios WHERE alteracao_id = %s "
        "ORDER BY id", (int(alt["id"]),))}
    vence = _vence(alt.get("data_ato"))
    linhas = []
    for d in destinos_da(alt["hipotese"]):
        e = envios.get(d["chave"])
        linhas.append({**d, "envio": e,
                       "pendente": e is None,
                       "atrasada": bool(e is None and hoje and vence
                                        and hoje > vence)})
    return {**alt, "rotulo": HIPOTESES[alt["hipotese"]]["rotulo"],
            "vence_em": vence, "destinos": linhas,
            "pendentes": sum(1 for x in linhas if x["pendente"])}


def do_assento(con: Any, assento_id: int, *, hoje: str = "") -> list[dict]:
    """As alterações de prenome do assento, cada uma com as comunicações."""
    bd = banco(con)
    if not bd.tem_tabela("rc_alteracoes_prenome"):
        return []
    return [_montar(bd, a, hoje) for a in bd.ler(
        """SELECT p.*, a.data_ato, a.selo FROM rc_alteracoes_prenome p
           JOIN rc_atos a ON a.id = p.ato_id
           WHERE p.assento_id = %s ORDER BY p.id""", (int(assento_id),))]


def candidatas_do_assento(con: Any, assento_id: int) -> list[dict]:
    """As averbações do assento que ainda não estão marcadas. Só lê.

    `parece` diz se o teor fala em alteração de prenome: a ficha mostra o
    botão em todas, mas destaca essas.
    """
    bd = banco(con)
    saida = []
    for a in bd.ler(
            """SELECT a.id, a.data_ato, a.natureza, a.teor FROM rc_atos a
               WHERE a.assento_id = %s AND a.tipo = 'AVERBACAO'
                 AND NOT EXISTS (SELECT 1 FROM rc_alteracoes_prenome p
                                 WHERE p.ato_id = a.id)
               ORDER BY a.id""", (int(assento_id),)):
        saida.append({"id": a["id"], "data_ato": a["data_ato"],
                      "parece": parece_alteracao_de_prenome(a["teor"])})
    return saida


def pendentes(con: Any, *, hoje: str = "") -> list[dict]:
    """Cada comunicação devida e ainda não registrada. Só lê.

    O assento cancelado não entra: não há o que comunicar de um registro que
    deixou de valer.
    """
    bd = banco(con)
    if not bd.tem_tabela("rc_alteracoes_prenome"):
        return []
    saida = []
    for a in bd.ler(
            """SELECT p.*, a.data_ato, a.selo, s.nome AS nome_atual
               FROM rc_alteracoes_prenome p
               JOIN rc_atos a ON a.id = p.ato_id
               JOIN rc_assentos s ON s.id = p.assento_id
               WHERE s.situacao <> 'CANCELADO'
               ORDER BY a.data_ato, p.id"""):
        alt = _montar(bd, a, hoje)
        for d in alt["destinos"]:
            if d["pendente"]:
                saida.append({"alteracao_id": alt["id"],
                              "assento_id": alt["assento_id"],
                              "ato_id": alt["ato_id"],
                              "hipotese": alt["hipotese"],
                              "rotulo": alt["rotulo"],
                              "nome_atual": alt["nome_atual"],
                              "data_ato": alt["data_ato"],
                              "vence_em": alt["vence_em"],
                              "atrasada": d["atrasada"],
                              "destino": d["chave"], "orgao": d["orgao"],
                              "fundamento": d["fundamento"]})
    return saida


def quantas_pendentes(con: Any) -> int:
    """Quantas comunicações esperam. É o que o painel do RCPN conta."""
    return len(pendentes(con))


# ------------------------------------------------------------- o ofício

def claros(*, alteracao: dict, assento: dict, lugar: dict, sv: dict,
           destino: str = "IDENTIFICACAO", pedido: Any = None,
           filiacao: Any = None, numero: Any = None, destinatario: Any = None,
           data_extenso: Any = None) -> dict:
    """Os claros do ofício. Só calcula.

    `alteracao` é uma de `do_assento`; `assento`, a linha de `rc_assentos`;
    `lugar`, `rc_certidao.lugar_do_assento`. O `{pedido}` é a peça do papel
    própria do destino (o que se pede àquele órgão); `pedido` a substitui.
    """
    import rc_textos as TEXTOS
    if destino not in POR_CHAVE or not POR_CHAVE[destino]["oficio"]:
        raise AlteracaoError("Esta comunicação não sai por ofício.")
    if pedido is None:
        pedido = TEXTOS.texto(peca_do_destino(destino))
    cidade, uf = _limpo(sv.get("ri_cidade")), _limpo(sv.get("ri_uf"))
    local = f"{cidade}{'/' + uf if cidade and uf else ''}"
    quando = _limpo(data_extenso)
    hip = HIPOTESES.get(alteracao.get("hipotese") or ART56, HIPOTESES[ART56])
    livro = _limpo(lugar.get("livro") or lugar.get("livro_numero"))
    folha, termo = _limpo(lugar.get("folha")), _limpo(lugar.get("termo"))
    sexo_novo = SEXOS.get(_limpo(alteracao.get("sexo_novo")), "")
    sexo_anterior = SEXOS.get(_limpo(alteracao.get("sexo_anterior"))[:1], "")

    def doc(chave: str, sem: str = "") -> str:
        if sem and alteracao.get(sem):
            return "não possui (declaração do requerente)"
        return _limpo(alteracao.get(chave)) or EM_BRANCO_CURTO

    return {
        "serventia": _limpo(sv.get("unit_name")) or EM_BRANCO,
        "cns": _limpo(sv.get("ri_cns")) or EM_BRANCO_CURTO,
        "numero": _limpo(numero) or EM_BRANCO_CURTO,
        "local_e_data": ", ".join(x for x in (local, quando) if x) or EM_BRANCO,
        "destinatario": (_limpo(destinatario)
                         or POR_CHAVE[destino]["orgao"]),
        "pedido": str(pedido or "").strip(),
        "objeto": hip["objeto"],
        "fundamento": hip["fundamento"],
        "nome_anterior": _limpo(alteracao.get("nome_anterior")) or EM_BRANCO,
        "nome_atual": (_limpo(alteracao.get("nome_novo"))
                       or _limpo(assento.get("nome")) or EM_BRANCO),
        "genero": (f"{sexo_novo} (anterior: {sexo_anterior or EM_BRANCO_CURTO})"
                   if sexo_novo else "sem alteração"),
        "filiacao": _limpo(filiacao) or EM_BRANCO,
        "data_nascimento": _data_br(assento.get("data_fato")) or EM_BRANCO_CURTO,
        "onde": (f"Livro {livro or EM_BRANCO_CURTO}, folha "
                 f"{folha or EM_BRANCO_CURTO}, termo {termo or EM_BRANCO_CURTO}"),
        "matricula": _limpo(assento.get("matricula")) or "—",
        "data_averbacao": _data_br(alteracao.get("data_ato")) or EM_BRANCO_CURTO,
        "rg": doc("rg"),
        "cpf": doc("cpf"),
        "titulo": doc("titulo", "sem_titulo"),
        "passaporte": doc("passaporte", "sem_passaporte"),
        "oficial": _limpo(sv.get("serventia_titular")) or EM_BRANCO,
        "cargo": _limpo(sv.get("serventia_titulo")) or "Oficial",
    }


def texto(valores: dict, modelo: str | None = None) -> str:
    """O texto do ofício com os claros preenchidos. Só calcula."""
    import rc_textos as TEXTOS
    return (modelo or TEXTOS.texto(CHAVE_DO_PAPEL)).format(**valores)


def odt(texto: str, *, titulo: str) -> bytes:
    """O ofício num `.odt`, no estilo do requerimento do inteiro teor."""
    import rc_requerimento_inteiro_teor as RCRIT
    from ri_odt import gerar_odt
    saida, branco = [], False
    for linha in str(texto or "").split("\n"):
        if linha.strip():
            saida.append(RCRIT.odf(linha))
            branco = False
        elif not branco and saida:
            saida.append('<text:p text:style-name="P-req"/>')
            branco = True
    return gerar_odt("".join(saida), titulo=titulo, cabecalho_odf="",
                     estilos_do_conteudo=RCRIT.ESTILOS_ODF)


def __getattr__(nome: str):
    """`MODELO_OFICIO` responde o padrão do papel no catálogo."""
    if nome.startswith("__"):
        raise AttributeError(nome)
    import modelos_da_casa as _MODELOS
    return _MODELOS.constante_antiga(__name__, nome)
