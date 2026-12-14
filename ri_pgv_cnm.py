"""O PGV-CNM DA ONR — o cliente da API, o montador do lote e o XML do portal.

POR QUE EXISTE (RI028, 14/12/2026)
    O sistema sempre CALCULOU o CNM da matrícula (`ri_cnm`), mas nunca o
    REGISTROU no PGV-CNM, o Programa Gerador e Validador do Código Nacional de
    Matrícula mantido pela ONR. O Prov. CNJ 143/2023 e o CNN (arts. 331 a 335)
    pedem o registro das matrículas novas na abertura e do acervo inteiro. Em
    14/12/2026 o painel do cartório mostrava 2.169 CNMs registrados; o livro 2
    do sistema tem pouco mais de 4 mil.

O QUE ESTE MÓDULO FAZ, E O QUE NÃO FAZ
    - Fala com a API (`Cliente`), monta o lote a partir de `ri_matriculas`
      (`montar_lote`) e escreve o mesmo lote no XML do portal (`xml_do_lote`).
    - NÃO grava nada no banco: quem registra envio, fila e resultado é
      `ri_pgv_cnm_envios`. Quem decide QUANDO chamar também é ele.

A API, LIDA NO OPENAPI PÚBLICO (https://cnm.onr.org.br/api/openapi.json)
    Todo método é `POST` em https://cnm.onr.org.br, com `clientId` e `hash` em
    cabeçalho (o par que o titular gera em «Integrações», no portal).

        apiConsultaCNM          cab. `cnm`            situação de um CNM
        apiValidaCNM            cab. `cnm`            estrutura e CNS do CNM
        apiGerarCNM             lote ≤ 10 mil         a ONR calcula e registra
        apiRegistraCNM          lote ≤ 10 mil         registra o CNM já calculado
        apiUploadCargaInicial   cab. `TipoImportacao` lote sem limite, em fila
        apiConsultaCargaInicial cab. `HashImportacao` o resultado da carga

    Erro de requisição vem em **422** com `descricaoErro` («ID não cadastrado»,
    «Servidor Indisponivel», «Metodo Inválido»…). Erro de ITEM vem dentro de um
    200, na lista `erros`, como frase que termina no `seq` do item — a tabela
    está na página 12 do manual da API, versão 3.1 (21/08/2026):

        CNM já registrado na <ID_SEQ>      inserção de quem já está lá
        Registro não localizado na <ID_SEQ> atualização de quem não está
        CNS Inválido para <ID_SEQ>, CNM fornecido inválido na <ID_SEQ>,
        Tipo/Livro/Situação Incompatível na <ID_SEQ>, Erro ao gravar no banco <ID_SEQ>

    O openapi declara `erros` como lista de objetos e o manual como lista de
    frases: `ler_resultado` aceita as duas formas.

O CNM QUE VAI É O QUE O SISTEMA CALCULA, E SÓ VAI CONFERIDO
    `ri_cnm.montar` (ISO 7064 MOD 97-10, o mesmo da ONR) e, antes de sair,
    `ri_cnm.conferir`. Se a ficha tem um CNM gravado diferente do calculado, ela
    NÃO vai: fica como pendência. Número que não é número, ou que passa de
    `LIMITE_DO_NUMERO` (os números provisórios 9xxxxx), também não vai.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping
from xml.sax.saxutils import escape

import centrais_cred as CRED
import centrais_http as HTTP
import centrais_log as LOG
import ri_cnm as CNM
from bd_nativo import banco

CENTRAL = CRED.PGVCNM
BASE = "https://cnm.onr.org.br"

#: O teto do `apiRegistraCNM` e do `apiGerarCNM`, do próprio openapi.
LIMITE_DO_LOTE = 10_000
#: Segundos por chamada. O lote grande demora para a ONR responder.
PRAZO_DA_CONSULTA = 30
PRAZO_DO_LOTE = 180

#: OS NÚMEROS DE 900000 EM DIANTE NÃO SÃO DE MATRÍCULA DE VERDADE. Medido na
#: réplica em 14/12/2026: o livro 2 vai até poucos milhares, e há quatro fichas
#: com seis dígitos começando em 9, todas encerradas e sem CNM — números
#: provisórios de importação e de teste. Elas ficam como pendência, e não vão.
LIMITE_DO_NUMERO = 900_000

LIVRO_2 = 2
#: Situação no PGV-CNM (openapi e manual).
ATIVA, ANULADA, ENCERRADA, CANCELADA, INEXISTENTE, BLOQUEADA = 0, 1, 2, 3, 4, 5
NOME_DA_SITUACAO = {ATIVA: "Ativa", ANULADA: "Anulada", ENCERRADA: "Encerrada",
                    CANCELADA: "Cancelada", INEXISTENTE: "Inexistente", BLOQUEADA: "Bloqueada"}
SITUACAO_PELO_NOME = {v.lower(): k for k, v in NOME_DA_SITUACAO.items()}
INSERCAO, ATUALIZACAO = "I", "A"
GERA_CNM, REGISTRA_CNM = "GeraCNM", "RegistraCNM"

# O QUE A ONR DISSE DE CADA ITEM, lido da frase (`classificar_erro`).
OK = "OK"
JA_REGISTRADO = "JA_REGISTRADO"
NAO_LOCALIZADO = "NAO_LOCALIZADO"
CNS_INVALIDO = "CNS_INVALIDO"
CNM_INVALIDO = "CNM_INVALIDO"
INCOMPATIVEL = "INCOMPATIVEL"
ERRO_DA_ONR = "ERRO_DA_ONR"
OUTRO = "OUTRO"
INCERTO = "INCERTO"
NOME_DO_RESULTADO = {
    OK: "Registrado", JA_REGISTRADO: "Já estava no PGV-CNM", NAO_LOCALIZADO: "Não estava no PGV-CNM",
    CNS_INVALIDO: "CNS não confere com a credencial", CNM_INVALIDO: "CNM recusado (dígito)",
    INCOMPATIVEL: "Tipo, livro ou situação recusados", ERRO_DA_ONR: "Erro ao gravar na ONR",
    OUTRO: "Recusado", INCERTO: "Sem resposta para o item",
}
#: Erro que não é do dado: tentar de novo pode dar certo.
RESULTADOS_TRANSITORIOS = frozenset({ERRO_DA_ONR, INCERTO})

#: As frases do 422, com o que fazer. A chave é a frase sem acento e minúscula.
FRASES_DO_422 = {
    "id nao cadastrado": "A ONR não reconheceu a credencial (clientId e hash). Confira em «Integrações» "
                         "no portal do PGV-CNM e cole de novo na tela do PGV-CNM.",
    "servidor indisponivel": "O PGV-CNM está indisponível agora. Nada foi registrado; tente mais tarde.",
    "metodo invalido": "A ONR não achou o lote no corpo da chamada. Nada foi registrado.",
    "nenhum registro encontrado": "A ONR recebeu o lote vazio. Nada foi registrado.",
    "nenhum registro enviado": "A ONR recebeu o lote vazio. Nada foi registrado.",
    "tipo de importacao invalido": "A ONR recusou o tipo da importação. Nada foi registrado.",
    "hashimportacao nao encontrado": "A ONR não achou essa carga pelo hash da importação.",
    "cnm invalido": "A ONR disse que o CNM é inválido.",
    "estrutura do cnm invalida": "A ONR disse que a estrutura do CNM é inválida.",
    "cnm nao pertence a este cns": "A ONR disse que o CNM não é deste cartório (CNS).",
}


class PgvCnmError(RuntimeError):
    """A chamada não deu certo. A mensagem é a frase para a tela.

    `status` é o HTTP (0 quando nem chegou), `descricao` é o `descricaoErro` da
    ONR quando houver, e `transporte` diz que a resposta nem chegou — num lote,
    aí ninguém sabe se ele foi registrado.
    """

    def __init__(self, mensagem: str, *, status: int = 0, descricao: str = "",
                 transporte: bool = False):
        super().__init__(mensagem)
        self.status = status
        self.descricao = descricao
        self.transporte = transporte


def sem_acento(texto: Any) -> str:
    base = unicodedata.normalize("NFKD", str(texto or ""))
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).lower().split())


# ------------------------------------------------------------------ a credencial


@dataclass(frozen=True)
class Credencial:
    client_id: str
    hash: str = field(repr=False)


def credencial_guardada(pasta: Any = None) -> Credencial:
    """O par gravado fora do banco. Estoura com a frase se faltar."""
    if not CRED.tem(CENTRAL, CRED.PRODUCAO, pasta):
        raise PgvCnmError(
            "A credencial do PGV-CNM ainda não foi informada. O titular gera o par em "
            "«Integrações», no portal https://cnm.onr.org.br, e cola na tela do PGV-CNM "
            "(Registro de Imóveis → ONR: PGV-CNM).")
    client_id, segredo = CRED.credencial(CENTRAL, CRED.PRODUCAO, pasta)
    return Credencial(client_id=client_id, hash=segredo)


def tem_credencial(pasta: Any = None) -> bool:
    return CRED.tem(CENTRAL, CRED.PRODUCAO, pasta)


# ------------------------------------------------------------------ o cliente


class Cliente:
    """As seis chamadas da API. Nada aqui grava no banco do cartório.

    `transporte` é `centrais_http.requisitar` (TLS, prazo, trava do sandbox); os
    testes passam um falso. O lote (`registrar`, `gerar`, `carga_inicial`) não
    se retenta sozinho: se a resposta se perder, quem chama decide, sabendo que
    repetir uma inserção só devolve «já registrado».
    """

    def __init__(self, credencial: Credencial, *, base: str = BASE,
                 transporte: Callable[..., Any] | None = None):
        self.credencial = credencial
        self.base = base.rstrip("/")
        self._transporte = transporte or HTTP.requisitar

    # ---- o transporte

    def _post(self, metodo: str, *, cabecalhos: Mapping[str, str] | None = None,
              corpo: Any = None, prazo: float = PRAZO_DA_CONSULTA,
              so_le: bool = False) -> tuple[int, Any]:
        cab = {"clientId": self.credencial.client_id, "hash": self.credencial.hash}
        cab.update(cabecalhos or {})
        try:
            r = self._transporte(
                "POST", f"{self.base}/{metodo}", cabecalhos=cab,
                json_corpo=corpo if corpo is not None else None,
                corpo=b"" if corpo is None else None,
                prazo=prazo, tentativas=2 if so_le else 0, retentar_escrita=so_le)
        except HTTP.CentralHttpError as erro:
            LOG.anotar_resposta(CENTRAL, metodo, erro)
            raise PgvCnmError(
                f"Não consegui falar com o PGV-CNM: {erro}", transporte=True) from erro
        LOG.anotar_resposta(CENTRAL, metodo, r)
        dados = r.json
        if r.status in (200, 202):
            if not isinstance(dados, dict):
                raise PgvCnmError(f"O PGV-CNM respondeu {r.status} sem um JSON que se leia.",
                                  status=r.status)
            return r.status, dados
        if r.status == 422:
            descricao = str((dados or {}).get("descricaoErro") or "") if isinstance(dados, dict) else ""
            frase = FRASES_DO_422.get(sem_acento(descricao)) or (
                f"O PGV-CNM recusou a chamada: {descricao or 'sem descrição'}.")
            raise PgvCnmError(frase, status=422, descricao=descricao)
        if r.status == 404:
            raise PgvCnmError(f"O PGV-CNM não achou o método {metodo} (404).", status=404)
        raise PgvCnmError(f"O PGV-CNM respondeu {r.status} em {metodo}. Nada se pode afirmar "
                          f"sobre o que foi registrado; confira antes de repetir.", status=r.status)

    # ---- as consultas (não mudam nada na ONR)

    def consultar(self, cnm: str) -> dict:
        """`apiConsultaCNM`: a situação de um CNM registrado.

        Devolve o JSON com `situacao_codigo` acrescentado (0..5, ou None).
        """
        _, dados = self._post("apiConsultaCNM", cabecalhos={"cnm": cnm}, so_le=True)
        saida = dict(dados)
        saida["situacao_codigo"] = SITUACAO_PELO_NOME.get(sem_acento(dados.get("situacao")))
        return saida

    def validar(self, cnm: str) -> bool:
        """`apiValidaCNM`: a estrutura do CNM e se ele é deste CNS. Serve para testar a credencial."""
        _, dados = self._post("apiValidaCNM", cabecalhos={"cnm": cnm}, so_le=True)
        return bool(dados.get("valido"))

    def consultar_carga(self, hash_importacao: str) -> tuple[int, dict]:
        """`apiConsultaCargaInicial`: 202 enquanto está na fila; 200 com o resultado."""
        return self._post("apiConsultaCargaInicial",
                          cabecalhos={"HashImportacao": hash_importacao}, so_le=True)

    # ---- as que registram

    def registrar(self, itens: list[dict]) -> dict:
        """`apiRegistraCNM`: até 10 mil itens com o CNM já calculado. Devolve o resultado lido."""
        if len(itens) > LIMITE_DO_LOTE:
            raise PgvCnmError(f"O apiRegistraCNM aceita até {LIMITE_DO_LOTE} itens por lote; "
                              f"vieram {len(itens)}.")
        corpo = corpo_do_lote(itens, com_tipo=True)
        _, dados = self._post("apiRegistraCNM", corpo=corpo, prazo=PRAZO_DO_LOTE)
        return ler_resultado(dados, itens)

    def gerar(self, itens: list[dict]) -> dict:
        """`apiGerarCNM`: a ONR calcula e registra. Não é o caminho da casa (o CNM daqui já é
        calculado e conferido), mas fica disponível para conferir o cálculo num caso duvidoso."""
        if len(itens) > LIMITE_DO_LOTE:
            raise PgvCnmError(f"O apiGerarCNM aceita até {LIMITE_DO_LOTE} itens por lote.")
        corpo = corpo_do_lote(itens, com_tipo=False)
        _, dados = self._post("apiGerarCNM", corpo=corpo, prazo=PRAZO_DO_LOTE)
        return ler_resultado(dados, itens)

    def carga_inicial(self, itens: list[dict], tipo: str = REGISTRA_CNM) -> dict:
        """`apiUploadCargaInicial`: o lote sem limite, que a ONR processa em fila.

        Devolve `{"hash": hashImportacao, "qtde": qtdeRegistros, "cns": cns}`.
        """
        if tipo not in (GERA_CNM, REGISTRA_CNM):
            raise PgvCnmError(f"Tipo de importação desconhecido: {tipo!r}.")
        corpo = corpo_do_lote(itens, com_tipo=(tipo == REGISTRA_CNM))
        _, dados = self._post("apiUploadCargaInicial", corpo=corpo, prazo=PRAZO_DO_LOTE,
                              cabecalhos={"TipoImportacao": tipo})
        hash_importacao = str(dados.get("hashImportacao") or "").strip()
        if not hash_importacao:
            raise PgvCnmError("A ONR aceitou a carga mas não devolveu o hash da importação. "
                              "Confira no portal antes de mandar de novo.")
        return {"hash": hash_importacao, "qtde": dados.get("qtdeRegistros"),
                "cns": str(dados.get("cns") or "")}


# ------------------------------------------------------------------ o corpo e a resposta


def corpo_do_lote(itens: Iterable[Mapping[str, Any]], *, com_tipo: bool = True) -> dict:
    """`{"lote": {"registro": [...]}}`, na ordem dos campos do openapi."""
    registros = []
    for i in itens:
        r = {"seq": int(i["seq"])}
        if com_tipo:
            r["tipo"] = str(i["tipo"])
        r["livro"] = int(i["livro"])
        r["num"] = int(i["num"])
        if com_tipo:
            r["cnm"] = str(i["cnm"])
        r["situacao"] = int(i["situacao"])
        registros.append(r)
    if not registros:
        raise PgvCnmError("Lote vazio: não há o que mandar.")
    return {"lote": {"registro": registros}}


_SEQ_NO_FIM = re.compile(r"(\d+)\D*$")


def classificar_erro(frase: Any) -> str:
    """A frase de erro do item → o código da casa. Só calcula."""
    f = sem_acento(frase)
    if "ja registrad" in f or "ja cadastrad" in f or "duplic" in f:
        return JA_REGISTRADO
    if "nao localizad" in f or "nao encontrad" in f:
        return NAO_LOCALIZADO
    if "cns invalid" in f:
        return CNS_INVALIDO
    if "cnm fornecido invalid" in f or "cnm invalid" in f:
        return CNM_INVALIDO
    if "incompativ" in f:
        return INCOMPATIVEL
    if "gravar no banco" in f or "erro interno" in f:
        return ERRO_DA_ONR
    return OUTRO


def _seq_e_frase(erro: Any) -> tuple[int | None, str]:
    """O `seq` e a frase de um erro, venha ele como frase ou como objeto."""
    if isinstance(erro, Mapping):
        seq = None
        for chave, valor in erro.items():
            if sem_acento(chave).replace("_", "") in ("seq", "idseq", "sequencia"):
                try:
                    seq = int(valor)
                except (TypeError, ValueError):
                    pass
        frase = " ".join(str(v) for k, v in erro.items()
                         if isinstance(v, str) and sem_acento(k).replace("_", "") not in ("seq", "idseq"))
        if seq is None:
            achado = _SEQ_NO_FIM.search(frase)
            seq = int(achado.group(1)) if achado else None
        return seq, frase.strip()
    frase = str(erro or "").strip()
    achado = _SEQ_NO_FIM.search(frase)
    return (int(achado.group(1)) if achado else None), frase


def ler_resultado(dados: Mapping[str, Any], itens: list[Mapping[str, Any]]) -> dict:
    """O que a ONR disse de cada item enviado. Só calcula.

    Item sem erro é `OK` — mas só quando a conta fecha: se a ONR diz mais falhas
    do que as frases que se ligam a um item, os itens sem frase ficam `INCERTO`
    (alguém confere pela consulta), e nunca contam como registrados.
    """
    status = str(dados.get("status") or "")
    erros = dados.get("erros") or []
    if not isinstance(erros, list):
        erros = [erros]
    por_seq: dict[int, tuple[str, str]] = {}
    soltas: list[str] = []
    seqs = {int(i["seq"]) for i in itens}
    for e in erros:
        seq, frase = _seq_e_frase(e)
        if seq is not None and seq in seqs and seq not in por_seq:
            por_seq[seq] = (classificar_erro(frase), frase)
        elif frase:
            soltas.append(frase)
    try:
        falhas = int(dados.get("qtdeFalhas"))
    except (TypeError, ValueError):
        falhas = None
    conta_fecha = not soltas and (falhas is None or falhas == len(por_seq))
    if sem_acento(status) == "falhas" and not por_seq:
        conta_fecha = False
    resultados = {}
    for i in itens:
        seq = int(i["seq"])
        if seq in por_seq:
            resultados[seq] = {"resultado": por_seq[seq][0], "erro": por_seq[seq][1]}
        elif conta_fecha:
            resultados[seq] = {"resultado": OK, "erro": ""}
        else:
            resultados[seq] = {"resultado": INCERTO,
                               "erro": "A ONR não disse nada deste item e a conta de falhas não fecha."}
    return {"status": status, "qtde_registros": dados.get("qtdeRegistros"), "qtde_falhas": falhas,
            "itens": resultados, "soltas": soltas, "novos": dados.get("novosRegistros") or []}


# ------------------------------------------------------------------ o lote


def _livro_de(m: Mapping[str, Any]) -> str:
    texto = str(m.get("livro_norm") or m.get("livro") or "").strip()
    try:
        return CNM.numero_do_livro(texto)
    except CNM.CnmError:
        return ""


def matricula_encerrada(m: Mapping[str, Any]) -> bool:
    """A mesma régua de `ri_mapa_onr`: a coluna `encerrada` OU a situação."""
    try:
        marcada = int(m.get("encerrada") or 0) == 1
    except (TypeError, ValueError):
        marcada = False
    return marcada or str(m.get("situacao") or "").strip().upper() == "ENCERRADA"


def situacao_desejada(m: Mapping[str, Any]) -> int:
    """ATIVA → 0, ENCERRADA → 2. Só essas duas: o sistema não marca anulada nem cancelada."""
    return ENCERRADA if matricula_encerrada(m) else ATIVA


def avaliar(m: Mapping[str, Any], cns: Any) -> dict:
    """Uma ficha do livro 2: `{"item": {...}}` se pode ir, `{"pendencia": motivo}` se não.

    Ficha de outro livro devolve `{}` (não é deste envio).
    """
    if _livro_de(m) != str(LIVRO_2):
        return {}
    numero = str(m.get("numero") or "").strip()
    if not numero.isdigit():
        return {"pendencia": f"o número «{numero}» não é só dígitos: o CNM não se monta"}
    n = int(numero)
    if n <= 0:
        return {"pendencia": "número zero"}
    if n >= LIMITE_DO_NUMERO:
        return {"pendencia": f"número {n} fora da faixa do livro (provisório, a partir de {LIMITE_DO_NUMERO})"}
    try:
        cnm = CNM.montar(cns, LIVRO_2, n)
        CNM.conferir(cnm)
    except CNM.CnmError as erro:
        return {"pendencia": str(erro)}
    gravado = str(m.get("cnm") or "").strip()
    if gravado and gravado != cnm:
        return {"pendencia": f"o CNM gravado na ficha ({gravado}) não é o calculado ({cnm}); confira antes"}
    return {"item": {"matricula_id": int(m["id"]), "livro": LIVRO_2, "num": n, "cnm": cnm,
                     "situacao": situacao_desejada(m)}}


SQL_DO_LIVRO_2 = """
    SELECT id, numero, livro, livro_norm, cnm, situacao, encerrada
      FROM ri_matriculas
     WHERE COALESCE(NULLIF(livro_norm, ''), livro, '') LIKE '2%%'
     ORDER BY id
"""


def montar_lote(con, cns: Any) -> dict:
    """O livro 2 inteiro, separado em o que pode ir e o que fica pendente. Só lê.

    O número repetido no livro 2 (duas fichas, um número) também fica pendente:
    um CNM só pode apontar para uma matrícula, e escolher uma das duas seria palpite.
    """
    linhas = banco(con).ler(SQL_DO_LIVRO_2)
    itens, pendencias = [], []
    por_numero: dict[int, list[dict]] = {}
    for m in linhas:
        r = avaliar(m, cns)
        if "pendencia" in r:
            pendencias.append({"matricula_id": int(m["id"]), "numero": str(m.get("numero") or ""),
                               "motivo": r["pendencia"]})
        elif "item" in r:
            por_numero.setdefault(r["item"]["num"], []).append(r["item"])
    for n, lista in sorted(por_numero.items()):
        if len(lista) == 1:
            itens.append(lista[0])
        else:
            for x in lista:
                pendencias.append({"matricula_id": x["matricula_id"], "numero": str(n),
                                   "motivo": f"o número {n} está em {len(lista)} fichas do livro 2"})
    return {"itens": itens, "pendencias": pendencias, "total": len(linhas)}


def com_seq(itens: list[dict], tipo_de: Callable[[dict], str] | str = INSERCAO) -> list[dict]:
    """Numera o lote (1, 2, 3…) e põe o tipo de cada item."""
    saida = []
    for n, i in enumerate(itens, start=1):
        tipo = tipo_de(i) if callable(tipo_de) else tipo_de
        saida.append({**i, "seq": n, "tipo": tipo})
    return saida


# ------------------------------------------------------------------ o XML do portal


def xml_do_lote(itens: Iterable[Mapping[str, Any]]) -> bytes:
    """O lote no modelo do portal (`envioLoteModelo.xsd`, «Importar Arquivo XML»).

    LOTE → REGISTRO → SEQ, TIPO, LIVRO, NUM, CNM, SITUACAO, nessa ordem (é uma
    `xs:sequence`). Sem namespace, como o exemplo da ONR.
    """
    linhas = ['<?xml version="1.0" encoding="UTF-8"?>', "<LOTE>"]
    for i in itens:
        linhas.append("\t<REGISTRO>")
        linhas.append(f"\t\t<SEQ>{int(i['seq'])}</SEQ>")
        linhas.append(f"\t\t<TIPO>{escape(str(i['tipo']))}</TIPO>")
        linhas.append(f"\t\t<LIVRO>{int(i['livro'])}</LIVRO>")
        linhas.append(f"\t\t<NUM>{int(i['num'])}</NUM>")
        linhas.append(f"\t\t<CNM>{escape(str(i['cnm']))}</CNM>")
        linhas.append(f"\t\t<SITUACAO>{int(i['situacao'])}</SITUACAO>")
        linhas.append("\t</REGISTRO>")
    linhas.append("</LOTE>")
    return ("\n".join(linhas) + "\n").encode("utf-8")
