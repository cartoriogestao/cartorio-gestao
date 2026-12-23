"""A FILA DE CORREÇÕES DE OFÍCIO — quem propõe, quem aprova, quem executa.

DECISÃO DO OFICIAL, 29/10/2026:

    - a leitura do banco fica livre para os robôs e os agentes;
    - a escrita é feita apenas pelo sistema, com usuário;
    - as correções de ofício — as que até aqui se faziam por script direto no
      banco — passam a ir por uma fila no sistema: o agente ou a escrevente
      PROPÕE; o oficial APROVA, com afirmação expressa; o SERVIDOR executa.

O QUE SE FAZIA POR SCRIPT NA SEMANA DE 29/10/2026 (lido nos scripts, que não
foram rodados para escrever isto):

    - as duas parcelas do mesmo protocolo, com o pagamento lançado na errada:
      tornar sem efeito o protesto e a intimação de uma e o pagamento da outra
      (`pt_atos.cancelado = 1` com `motivo_cancelamento`), lançar um PAGAMENTO
      de correção na certa copiando o `detalhe_json` do original
      (`origem = 'CORRECAO'`, com a data do original), e trocar a situação das
      duas;
    - o título que ficou PAGO com o pagamento desfeito pelo selo voltar à
      situação que os atos válidos sustentam (PAGO → APONTADO);
    - o cedente dos títulos da carga do acervo corrigido em lote, só onde o
      valor de hoje era o que a carga errada gravou;
    - o apresentante de dois títulos TAB, pela função da tela.

    A troca de uma chave de configuração (o fim do expediente do caixa) NÃO
    entra aqui: é configuração de cobrança, e tem caminho próprio.

O CATÁLOGO É FECHADO, E NÃO HÁ SQL LIVRE. Cada tipo é uma classe com as
suas partes, e o SQL de cada uma está escrito nela — nome de tabela e de
coluna só sai de constante deste arquivo, nunca do que o formulário mandou:

    PREPARAR (só lê) — normaliza o pedido, lê o «antes», confere a
        pré-condição e calcula o «depois». A recusa diz tudo o que falta de
        uma vez: quem pede tem de ler tudo antes de pedir de novo.
    EXECUTAR (escreve, no servidor, na transação da aprovação) — só o
        «depois» que foi mostrado, e só se o «antes» ainda é o que está no
        banco: cada UPDATE leva o valor de antes no WHERE.
    CONFERIR (só lê, na mesma transação) — relê o banco e confere que ficou
        como o «depois» dizia. Se não ficou, nada fica gravado (SAVEPOINT) e
        a proposta fica FALHOU, com o motivo.

QUEM FAZ O QUÊ:

    PROPOR — ADMIN, MANAGER e USER, e a conta de robô (papel USER): propor é
        PREPARAR, e não altera nada além da própria fila. A proposta grava o
        «antes» lido do banco naquele momento e vira tarefa para o oficial,
        sem e-mail.
    APROVAR — só ADMIN, e só gente: conta de robô nunca aprova, com o papel
        que tiver. Com a afirmação expressa no contrato comum (`afirmo`
        marcado e pelo menos 30 letras — `protesto_selo_previo.
        validar_afirmacao`, o mesmo da correção de ofício da situação). A
        execução confere de novo o «antes»: se mudou, nada se executa e a
        proposta fica FALHOU, dizendo o que mudou.
    RECUSAR — só ADMIN, com o motivo; a proposta fica no histórico.

A AUDITORIA vai junto com a execução, na MESMA transação
(`identidade_do_robo.registrar`): uma linha `CORRECAO_DE_OFICIO_EXECUTADA`
por linha tocada, com o antes e o depois dela, e a `AFIRMACAO_EXPRESSA` do
oficial (regra `CORRECAO_DE_OFICIO`). Correção executada sem a auditoria dela
seria o script direto no banco outra vez.

O CATÁLOGO COMEÇOU PELO PROTESTO e é extensível: um tipo novo é uma subclasse
de `Tipo`, com a atribuição dele, registrada em `CATALOGO`. A fila, as telas,
a tarefa, a auditoria e a conferência do «antes» não mudam.

O RTD/PJ ENTRA COM O REGISTRO REPETIDO DO ACERVO (T021, 26/11/2026): o
E-Ofício gravou a mesma linha duas vezes, e a carga trouxe as duas fichas. Não
havia tela que tirasse a cópia: a correção do acervo não muda situação, e o
cancelamento lavra ato novo, com selo e custas. Aqui a cópia passa a CANCELADO
por «duplicidade do acervo», sem ato, e o tipo inverso a devolve a ATIVO.

O REGISTRO CIVIL ENTRA COM O TERMO CANCELADO NO LIVRO (30/11/2026): o termo
riscado no papel foi transcrito e entrou ATIVO. Aqui passa a CANCELADO, sem
ato, e o tipo inverso o devolve.

O DADO DO ASSENTO DO ACERVO (01/12/2026): a correção de transcrição que se fazia
por script passa a ser proposta, e quem executa é a função da tela de corrigir.
Em 10/12/2026 (T061) entraram a cor ou raça do assento e o documento da pessoa:
a tela «Editar informações» apagava a cor do acervo e gravava «CPF» sem número,
e o que ela estragou volta por aqui.

O PAGAMENTO SEM LUGAR NO LIVRO DE PAGAMENTOS (18/12/2026, inspeção 0000524,
recomendação 5): o pagamento vindo do E-Ofício depois do corte, sem número de
ordem nem folha, ganha o próximo lugar livre do livro aberto pela mesma reserva
de `protesto.lancar_pagamento` (`PT_PAGAMENTO_NO_LIVRO`).

«ONDE NASCEU» (22/12/2026): o SIRC recusa o nascimento sem dizer se foi em
unidade de saúde ou fora dela, e o acervo veio sem esse dado. O que o livro diz
passa a ser proposto pelo tipo do dado do assento, e aprovado em lote.

A NATUREZA DA AVERBAÇÃO DO ACERVO (10/12/2026, T061): a averbação transcrita
com a natureza errada, ou sem ela, ganha a certa. A natureza é o que diz à
certidão o que não se transcreve (`rc_assento.NATUREZAS_SIGILOSAS`).

O ATO QUE O SCRIPT DA MARGEM GRAVOU POR ENGANO (15/12/2026, T091): a «obs» da
lavratura que o `lancar_margem` gravou como averbação sai da ficha, um ato por
proposta, e o oficial aprova em lote. A linha inteira fica no «antes» e na
auditoria, e o tipo inverso a devolve com o mesmo número.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

import identidade_do_robo as IDR
from bd_nativo import ERROS_DO_BANCO, banco

# ------------------------------------------------------------- as situações

PROPOSTA = "PROPOSTA"
APROVADA_EXECUTADA = "APROVADA_EXECUTADA"
RECUSADA = "RECUSADA"
FALHOU = "FALHOU"
SITUACOES = (PROPOSTA, APROVADA_EXECUTADA, RECUSADA, FALHOU)
#: O nome de cada aba da tela.
ROTULO_DA_SITUACAO = {PROPOSTA: "Propostas", APROVADA_EXECUTADA: "Executadas",
                      RECUSADA: "Recusadas", FALHOU: "Falhas"}

# ------------------------------------------------------------- quem faz

#: Quem vê a fila e a ficha. O AUDITOR confere; não propõe nem decide.
QUEM_VE = ("ADMIN", "MANAGER", "USER", "AUDITOR")
#: Quem propõe — a escrevente e a conta de robô (papel USER). Propor é
#: PREPARAR: não muda nada fora da fila.
QUEM_PROPOE = ("ADMIN", "MANAGER", "USER")
#: Quem decide. Só o oficial — e só gente (`eh_robo` recusa, qualquer papel).
QUEM_APROVA = ("ADMIN",)

# ------------------------------------------------------------- os nomes

ACAO_PROPOSTA = "CORRECAO_DE_OFICIO_PROPOSTA"
ACAO_EXECUTADA = "CORRECAO_DE_OFICIO_EXECUTADA"
ACAO_RECUSADA = "CORRECAO_DE_OFICIO_RECUSADA"
ACAO_FALHOU = "CORRECAO_DE_OFICIO_FALHOU"
ACAO_ANEXO = "CORRECAO_DE_OFICIO_ANEXO"
#: O contrato comum da afirmação expressa: a ação e a regra desta trava.
ACAO_DA_AFIRMACAO = "AFIRMACAO_EXPRESSA"
REGRA_DA_AFIRMACAO = "CORRECAO_DE_OFICIO"

#: A tabela da fila, e o `entity_type` da auditoria da proposta.
ENTIDADE = "correcoes_de_oficio"
#: O `entity_type` dos anexos (a prova). A tela que o oferece é a ficha.
ENTIDADE_DO_ANEXO = "CORRECAO_DE_OFICIO"
#: A origem da tarefa do oficial (`tasks.source_type`).
ORIGEM_DA_TAREFA = "CORRECAO_DE_OFICIO"
#: A origem do ato lançado por correção — a do precedente de 29/10/2026.
ORIGEM_DO_ATO = "CORRECAO"

MINIMO_DE_LETRAS_DO_MOTIVO = 20
MINIMO_DE_LETRAS_DA_RECUSA = 10
#: O teto da lista de cada aba. Passou, a tela diz que cortou.
LIMITE_DA_LISTA = 500
#: O teto das pendências que o roteiro lê — o mesmo de `protesto_selo_previo`.
LIMITE_DAS_PENDENCIAS = 200
#: O teto das linhas «antes → depois» que a ficha desenha.
LIMITE_DAS_LINHAS = 300

ATRIBUICAO_PROTESTO = "PROTESTO"
ATRIBUICAO_RTDPJ = "RTDPJ"
ATRIBUICAO_RCPN = "RCPN"
NOME_DA_ATRIBUICAO = {ATRIBUICAO_PROTESTO: "Protesto", ATRIBUICAO_RTDPJ: "RTD/PJ",
                      ATRIBUICAO_RCPN: "Registro Civil"}


class _Falha(Exception):
    """A execução não fechou. A frase é desta casa, e não do banco."""

    def __init__(self, frase: str):
        super().__init__(frase)
        self.frase = frase


# ================================================================ o esquema
#
# Um comando por objeto, cada um só se o objeto falta (o padrão de
# `ouvidoria`). Sem chave estrangeira: o alvo mora em tabela de outra
# atribuição (o nome dela vai como TEXTO em `alvo_tabela`), e quem propôs ou
# decidiu é vínculo informativo — apagar um usuário não leva a proposta.
SCHEMA: tuple[tuple[str, str], ...] = (
    (ENTIDADE, """
        CREATE TABLE IF NOT EXISTS correcoes_de_oficio (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            atribuicao TEXT NOT NULL,
            tipo TEXT NOT NULL,
            alvo_tabela TEXT NOT NULL,
            alvo_ids TEXT NOT NULL DEFAULT '[]',
            titulo_ids TEXT NOT NULL DEFAULT '[]',
            parametros_json TEXT NOT NULL DEFAULT '{}',
            antes_json TEXT NOT NULL,
            depois_json TEXT NOT NULL,
            avisos_json TEXT NOT NULL DEFAULT '[]',
            resumo TEXT NOT NULL DEFAULT '',
            motivo TEXT NOT NULL,
            situacao TEXT NOT NULL DEFAULT 'PROPOSTA' CHECK (situacao IN (
                'PROPOSTA', 'APROVADA_EXECUTADA', 'RECUSADA', 'FALHOU')),
            proposta_em TEXT NOT NULL,
            proposta_por_id bigint,
            proposta_por TEXT,
            agente TEXT,
            a_mando_de TEXT,
            decidida_em TEXT,
            decidida_por_id bigint,
            decidida_por TEXT,
            afirmacao TEXT,
            motivo_da_recusa TEXT,
            resultado_json TEXT,
            falha TEXT,
            tarefa_id bigint
        )"""),
    ("ix_correcoes_de_oficio_situacao",
     ("CREATE INDEX IF NOT EXISTS ix_correcoes_de_oficio_situacao "
      "ON correcoes_de_oficio (situacao, id)")),
)


def init_correcoes_de_oficio_schema(con) -> None:
    """Cria a tabela e o índice que faltarem. Idempotente."""
    bd = banco(con)
    for nome, comando in SCHEMA:
        if not bd.tem_tabela(nome):
            bd.escrever(comando)


# ============================================================ auxiliares

def _letras(texto: Any) -> int:
    return sum(1 for c in str(texto or "") if c.isalpha())


def _corrido(texto: Any) -> str:
    return " ".join(str(texto or "").split())


def _txt(valor: Any) -> str | None:
    """O valor do banco como a comparação o vê: sem espaço nas pontas, e o
    vazio igual a nulo (a forma de `corrigir_cedentes_acervo`)."""
    if valor is None:
        return None
    s = str(valor).strip()
    return s or None


def _json(valor: Any) -> str:
    return json.dumps(valor, ensure_ascii=False, sort_keys=True, default=str)


def _ler_json(texto: Any, padrao: Any) -> Any:
    try:
        lido = json.loads(texto or "")
    except (TypeError, ValueError):
        return padrao
    return lido if isinstance(lido, type(padrao)) else padrao


def _sim(valor: Any, padrao: bool) -> bool:
    if valor is None:
        return padrao
    if isinstance(valor, bool):
        return valor
    return str(valor).strip().lower() in ("1", "on", "true", "sim", "s", "yes")


def _ids(valor: Any) -> tuple[list[int], list[str]]:
    """Os números pedidos, na ordem e sem repetir, e o que não é número.

    Aceita lista (do JSON) ou texto separado por vírgula, ponto e vírgula ou
    espaço (do formulário). «4120a» não vira 4120: vai para os ruins.
    """
    if valor is None:
        return [], []
    if isinstance(valor, (list, tuple)):
        pedacos = [str(x).strip() for x in valor]
    else:
        pedacos = re.split(r"[,;\s]+", str(valor))
    ids: list[int] = []
    ruins: list[str] = []
    for p in pedacos:
        if not p:
            continue
        if p.isdigit() and int(p) > 0:
            if int(p) not in ids:
                ids.append(int(p))
        else:
            ruins.append(p[:20])
    return ids, ruins


def _data_br(texto: Any) -> str:
    bruto = str(texto or "")[:10]
    if len(bruto) == 10 and bruto[4] == "-" and bruto[7] == "-":
        return f"{bruto[8:10]}/{bruto[5:7]}/{bruto[0:4]}"
    return bruto or "—"


def _numero(numero: int | None) -> str:
    return f"nº {numero}" if numero else "nº (o desta proposta)"


def _diferencas(guardado: Any, agora: Any, caminho: str = "") -> list[str]:
    """O que mudou entre o «antes» guardado e o lido agora. Só calcula.

    A frase diz ONDE e DE QUÊ PARA QUÊ — «mudou» sem dizer o quê faria o
    oficial ir ao banco descobrir.
    """
    if isinstance(guardado, dict) and isinstance(agora, dict):
        saida: list[str] = []
        for chave in sorted(set(guardado) | set(agora), key=str):
            onde = f"{caminho}.{chave}" if caminho else str(chave)
            if chave not in agora:
                saida.append(f"{onde}: sumiu")
            elif chave not in guardado:
                saida.append(f"{onde}: apareceu ({_curto(agora[chave])})")
            else:
                saida += _diferencas(guardado[chave], agora[chave], onde)
        return saida
    if _json(guardado) == _json(agora):
        return []
    return [f"{caminho or 'o antes'}: era {_curto(guardado)}, está {_curto(agora)}"]


def _curto(valor: Any) -> str:
    texto = _json(valor)
    return texto if len(texto) <= 80 else texto[:77] + "..."


def _sustentada(tipos: list[str]) -> str:
    """A situação que estes atos válidos sustentam, na ordem dos ids. Só
    calcula.

    É A REGRA DE `protesto_selo_previo.situacao_sustentada` (a correção de
    ofício da situação, #109), com as MESMAS constantes de lá, aplicada a uma
    lista em vez do banco: o «depois» de quem torna um ato sem efeito ou lança
    um ato novo se calcula ANTES de executar. A conferência, depois de
    executar, pergunta à função de lá — se as duas divergirem, nada fica.
    """
    import protesto_selo_previo as PSELO
    finais = [PSELO.SITUACAO_DO_ATO[t] for t in tipos
              if PSELO.SITUACAO_DO_ATO.get(t) in PSELO.SITUACOES_FINAIS]
    if finais:
        return finais[-1]
    alcancadas = {PSELO.SITUACAO_DO_ATO.get(t) for t in tipos}
    for situacao in reversed(PSELO.ORDEM_DO_CAMINHO):
        if situacao in alcancadas:
            return situacao
    return "RECEBIDO"


# ------------------------------------------------- o título, como o antes vê

def _titulos(bd, ids: list[int], *, travar: bool) -> dict[str, dict]:
    """A situação de cada título e os atos válidos dele. Só LÊ (e prende as
    linhas dos títulos, com `travar`, até o fim da transação da aprovação).

    Os atos válidos entram no «antes» porque é deles que o «depois» da
    situação se calcula: um ato lançado entre a proposta e a aprovação muda
    a conta, e a aprovação tem de ver isso.
    """
    if not ids:
        return {}
    trava = " FOR UPDATE" if travar else ""
    saida: dict[str, dict] = {}
    for t in bd.ler(f"SELECT id, situacao FROM pt_titulos WHERE id = ANY(%s) "
                    f"ORDER BY id{trava}", ([int(i) for i in ids],)):
        validos = bd.ler(
            """SELECT id, tipo FROM pt_atos
                WHERE titulo_id = %s AND COALESCE(cancelado, 0) = 0
                ORDER BY id""", (int(t["id"]),))
        saida[str(int(t["id"]))] = {
            "situacao": str(t["situacao"] or ""),
            "atos_validos": [[int(a["id"]), str(a["tipo"])] for a in validos]}
    return saida


def _rotulos_dos_titulos(bd, ids: list[int]) -> dict[str, dict]:
    """Número e protocolo de cada título, para a tela. Só LÊ — e não entra no
    «antes»: o rótulo é para quem lê, e não condição de nada."""
    if not ids:
        return {}
    return {str(int(r["id"])): {"numero_titulo": r["numero_titulo"],
                                "protocolo": r["protocolo"]}
            for r in bd.ler("SELECT id, numero_titulo, protocolo FROM pt_titulos "
                            "WHERE id = ANY(%s)", ([int(i) for i in ids],))}


def _situacao_depois(titulos: dict[str, dict], *, sem: set[int] = frozenset(),
                     mais: dict[str, list[str]] | None = None) -> dict[str, dict]:
    """Os títulos cuja situação muda quando os atos `sem` deixam de valer e os
    tipos de `mais` entram, cada um no seu título. Só calcula."""
    saida: dict[str, dict] = {}
    for tid, t in titulos.items():
        tipos = [tipo for aid, tipo in t["atos_validos"] if int(aid) not in sem]
        tipos += list((mais or {}).get(tid, []))
        nova = _sustentada(tipos)
        if nova != t["situacao"]:
            saida[tid] = {"situacao": nova}
    return saida


def _trocar_situacoes(bd, antes: dict, depois: dict) -> list[int]:
    """Grava a situação nova de cada título, só se ela ainda é a de antes.
    ESCREVE."""
    trocados = []
    for tid, d in sorted((depois.get("titulos") or {}).items(), key=lambda x: int(x[0])):
        era = antes["titulos"][tid]["situacao"]
        feito = bd.escrever(
            "UPDATE pt_titulos SET situacao = %s WHERE id = %s AND situacao = %s "
            "RETURNING id", (d["situacao"], int(tid), era))
        if not feito:
            raise _Falha(f"o título {tid} mudou de situação no meio da execução "
                         f"(era {era}) — nada foi gravado")
        trocados.append(int(tid))
    return trocados


def _conferir_situacoes(bd, depois: dict) -> list[str]:
    """Relê a situação de cada título trocado e pergunta à regra do #109 se é
    a que os atos válidos sustentam. Só LÊ."""
    import protesto_selo_previo as PSELO
    problemas = []
    for tid, d in sorted((depois.get("titulos") or {}).items(), key=lambda x: int(x[0])):
        gravada = bd.valor("SELECT situacao FROM pt_titulos WHERE id = %s", (int(tid),))
        if gravada != d["situacao"]:
            problemas.append(f"o título {tid} ficou {gravada}, e o depois dizia "
                             f"{d['situacao']}")
            continue
        sustentada = PSELO.situacao_sustentada(bd, int(tid))
        if sustentada != d["situacao"]:
            problemas.append(f"o título {tid} ficou {gravada}, mas os atos válidos "
                             f"dele sustentam {sustentada}")
    return problemas


def _mudancas_de_situacao(antes: dict, depois: dict) -> list[dict]:
    return [{"tabela": "pt_titulos", "id": int(tid), "titulo_id": int(tid),
             "rotulo": f"título {tid}",
             "antes": {"situacao": antes["titulos"][tid]["situacao"]},
             "depois": {"situacao": d["situacao"]}}
            for tid, d in sorted((depois.get("titulos") or {}).items(), key=lambda x: int(x[0]))]


def _inserir_ato(bd, novo: dict, contexto: dict) -> int:
    """Grava o ato do «depois» e devolve o número dele. ESCREVE."""
    feito = bd.escrever(
        """INSERT INTO pt_atos (titulo_id, tipo, data_ato, detalhe_json,
               observacao, origem, origem_chave, criado_em, criado_por)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (novo["titulo_id"], novo["tipo"], novo["data_ato"], novo["detalhe_json"],
         novo["observacao"], novo["origem"], novo["origem_chave"],
         contexto["agora"], contexto["quem"]))
    return int(feito[0]["id"])


# ================================================================ os tipos

class Tipo:
    """Um tipo do catálogo. A subclasse diz o que lê, o que confere, o que
    grava e como relê. Nenhum método recebe SQL de fora."""

    chave = ""
    atribuicao = ""
    rotulo = ""
    descricao = ""
    alvo_tabela = ""
    #: Os campos do formulário: (nome, rótulo, widget, ajuda). O widget é
    #: `ids`, `numero`, `data`, `caixa` (marcada de saída) ou `cadastro`.
    campos: tuple[tuple[str, str, str, str], ...] = ()

    # -- o pedido
    def do_formulario(self, form) -> dict:
        """O pedido como o formulário o manda. A caixa desmarcada não vem."""
        saida: dict[str, Any] = {}
        for nome, _rotulo, widget, _ajuda in self.campos:
            if widget == "caixa":
                saida[nome] = form.get(nome) == "1"
            else:
                saida[nome] = form.get(nome)
        return saida

    def normalizar(self, pedido: dict) -> tuple[dict, list[str]]:
        raise NotImplementedError

    # -- o antes, a regra e o depois
    def ler_antes(self, bd, parametros: dict, *, travar: bool) -> dict:
        raise NotImplementedError

    def conferir_pedido(self, bd, parametros: dict, antes: dict
                        ) -> tuple[dict, list[str], list[str]]:
        """(parâmetros finais, recusas, avisos). Os parâmetros finais podem
        ser mais estreitos que os pedidos — o que já está certo sai."""
        raise NotImplementedError

    def calcular_depois(self, parametros: dict, antes: dict, *, motivo: str,
                        numero: int | None) -> dict:
        raise NotImplementedError

    def alvos(self, parametros: dict, antes: dict) -> tuple[list[int], list[int]]:
        """(ids do alvo, ids dos títulos tocados)."""
        raise NotImplementedError

    def resumo(self, parametros: dict, antes: dict, depois: dict) -> str:
        raise NotImplementedError

    def mudancas(self, antes: dict, depois: dict, resultado: dict | None
                 ) -> list[dict]:
        """Cada linha tocada: tabela, id, rótulo, antes e depois dela."""
        raise NotImplementedError

    # -- a execução
    def executar(self, bd, parametros: dict, antes: dict, depois: dict,
                 contexto: dict) -> dict:
        raise NotImplementedError

    def conferir_execucao(self, bd, parametros: dict, antes: dict, depois: dict,
                          resultado: dict) -> list[str]:
        raise NotImplementedError


# ---------------------------------------------- 1. tornar ato sem efeito

def _pedidos_da_ficha_aplicados(bd, ato_ids, *, travar: bool) -> dict[str, dict]:
    """Os pedidos de desistência registrados na ficha (T040) que ESTES atos
    aplicaram. Só LÊ (e prende as linhas, com `travar`)."""
    if not ato_ids or not bd.tem_tabela("pt_desistencias_recebidas"):
        return {}
    trava = " FOR UPDATE" if travar else ""
    return {str(int(p["id"])): {"titulo_id": int(p["titulo_id"]),
                                "estado": str(p["estado"]),
                                "ato_id": int(p["ato_id"])}
            for p in bd.ler(
                f"""SELECT id, titulo_id, estado, ato_id
                      FROM pt_desistencias_recebidas
                     WHERE ato_id = ANY(%s) AND estado = 'APLICADO'
                     ORDER BY id{trava}""", ([int(i) for i in ato_ids],))}


class AtoSemEfeito(Tipo):
    """Torna atos sem efeito (`cancelado = 1`, com o motivo no ato) — e, se
    pedido, volta a situação dos títulos à que os atos que restam sustentam.

    O PEDIDO DA FICHA VOLTA A PENDENTE (T040, ajustes de 02/12/2026): o ato
    DESISTENCIA que aplicou um pedido de desistência registrado na ficha
    (`pt_desistencias_recebidas`, APLICADO com o `ato_id`) e fica sem efeito
    devolve o pedido a PENDENTE — e a trava da desistência volta. O da CRA
    não precisa: ele fecha pela situação do título, na leitura.

    NÃO DESFAZ O QUE ESTÁ FORA DO BANCO, e a prévia diz: o selo do ato (o
    pedido de cancelamento ao TJMA é outra tela), a Central que já foi
    informada (o retorno à CRA, o XML da CENPROT), o papel entregue.
    """

    chave = "PT_ATO_SEM_EFEITO"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Tornar ato sem efeito"
    descricao = ("Marca o ato como sem efeito (cancelado), com o motivo no "
                 "próprio ato. Não apaga nada: o ato continua na ficha, riscado.")
    alvo_tabela = "pt_atos"
    LIMITE = 50
    campos = (
        ("ato_ids", "Os atos (números do sistema, separados por vírgula)", "ids",
         "o número que a ficha do título mostra em cada ato"),
        ("ajustar_situacao", ("E voltar a situação dos títulos à que os atos "
                              "válidos restantes sustentam"), "caixa",
         "desmarque só se a situação vai ser tratada noutra proposta"),
    )

    def normalizar(self, pedido):
        ids, ruins = _ids(pedido.get("ato_ids"))
        recusas = []
        if ruins:
            recusas.append(f"Não é número de ato: {', '.join(ruins)}.")
        if not ids:
            recusas.append("Informe pelo menos um ato.")
        if len(ids) > self.LIMITE:
            recusas.append(f"São {len(ids)} atos; o teto de uma proposta é "
                           f"{self.LIMITE}.")
        return ({"ato_ids": ids,
                 "ajustar_situacao": _sim(pedido.get("ajustar_situacao"), True)},
                recusas)

    def _atos(self, bd, ids, *, travar):
        trava = " FOR UPDATE" if travar else ""
        return bd.ler(
            f"""SELECT id, titulo_id, tipo, data_ato, cancelado,
                       motivo_cancelamento, selo, origem, retorno_id,
                       cenprot_xml_id
                  FROM pt_atos WHERE id = ANY(%s) ORDER BY id{trava}""",
            ([int(i) for i in ids],))

    def ler_antes(self, bd, parametros, *, travar):
        ids = parametros["ato_ids"]
        # A ORDEM DAS TRAVAS É A DA CASA: o título primeiro
        # (`protesto.titulo_para_gravar`), o ato depois.
        titulo_ids = sorted({int(a["titulo_id"]) for a in self._atos(bd, ids, travar=False)})
        titulos = _titulos(bd, titulo_ids, travar=travar)
        atos = {str(int(a["id"])): {
                    "titulo_id": int(a["titulo_id"]), "tipo": str(a["tipo"]),
                    "data_ato": str(a["data_ato"] or ""),
                    "cancelado": int(a["cancelado"] or 0),
                    "motivo_cancelamento": a["motivo_cancelamento"],
                    "selo": a["selo"], "origem": a["origem"],
                    "retorno_id": a["retorno_id"],
                    "cenprot_xml_id": a["cenprot_xml_id"]}
                for a in self._atos(bd, ids, travar=travar)}
        instrumentos: dict[str, int] = {}
        if titulo_ids and bd.tem_tabela("pt_instrumentos"):
            for r in bd.ler("""SELECT titulo_id, count(*) AS n FROM pt_instrumentos
                                WHERE titulo_id = ANY(%s) GROUP BY titulo_id""",
                            (titulo_ids,)):
                instrumentos[str(int(r["titulo_id"]))] = int(r["n"])
        saida = {"atos": atos, "titulos": titulos, "instrumentos": instrumentos}
        # Só entra no «antes» quando existe: a proposta feita antes desta
        # versão continua com o mesmo «antes», e a aprovação não a recusa.
        pedidos = _pedidos_da_ficha_aplicados(bd, ids, travar=travar)
        if pedidos:
            saida["pedidos_da_ficha"] = pedidos
        return saida

    def conferir_pedido(self, bd, parametros, antes):
        recusas, avisos = [], []
        for aid in parametros["ato_ids"]:
            a = antes["atos"].get(str(aid))
            if a is None:
                recusas.append(f"O ato {aid} não existe.")
                continue
            if a["cancelado"]:
                recusas.append(f"O ato {aid} ({a['tipo']}) já está sem efeito.")
                continue
            tid = str(a["titulo_id"])
            if a["tipo"] == "PROTESTO" and antes["instrumentos"].get(tid):
                recusas.append(
                    f"O título {tid} já tem instrumento de protesto: tornar o "
                    f"protesto {aid} sem efeito com o instrumento emitido não "
                    "tem precedente nesta casa — o oficial decide fora da fila.")
            if _txt(a["selo"]):
                avisos.append(
                    f"O ato {aid} tem o selo {a['selo']}: o pedido de "
                    "cancelamento do selo ao TJMA não é feito por esta correção "
                    "(Administrativo → Selos cancelados).")
            if a["retorno_id"]:
                avisos.append(
                    f"A CRA já foi informada do ato {aid} (retorno "
                    f"{a['retorno_id']}): esta correção não avisa a Central — a "
                    "retificação lá é pelo suporte.")
            if a["cenprot_xml_id"]:
                avisos.append(
                    f"A CENPROT já foi informada do ato {aid} (XML "
                    f"{a['cenprot_xml_id']}): esta correção não avisa a Central.")
        # O ATO DO TÍTULO COM MAIS DE UM DEVEDOR (T049, 04/12/2026) tem a
        # cópia no devedor seguinte: o mesmo lugar no livro, sem selo e sem
        # devido, que só fica fora das filas enquanto o ato do principal está
        # de pé (`protesto_grupo.sem_copia`). Sem efeito sozinho, ele deixaria a
        # cópia pedindo selo e instrumento como se fosse um ato do seguinte.
        # A cópia tem de ir na MESMA proposta — a prévia mostra as duas, e a
        # situação de cada título volta junto.
        import protesto_grupo as PG
        pedidos = {int(x) for x in parametros["ato_ids"]}
        for aid in parametros["ato_ids"]:
            faltam = [c for c in PG.copias_vivas(bd, aid)
                      if int(c["id"]) not in pedidos]
            if faltam:
                recusas.append(
                    f"O ato {aid} é do título com mais de um devedor, e o devedor "
                    f"seguinte tem a cópia dele: "
                    + ", ".join(f"ato {c['id']} (título {c['titulo_id']})"
                                for c in faltam)
                    + ". Ponha a(s) cópia(s) na mesma proposta, para que saiam "
                      "junto: sozinha, a cópia passaria a pedir selo e "
                      "instrumento como ato do devedor seguinte.")
        for pid, p in sorted((antes.get("pedidos_da_ficha") or {}).items(),
                             key=lambda x: int(x[0])):
            avisos.append(
                f"O ato {p['ato_id']} aplicou o pedido de desistência {pid}, "
                "registrado na ficha: ele volta a PENDENTE, e o título não se "
                "intima nem se protesta até a desistência ser aplicada de novo "
                "ou recusada com o motivo.")
        if not recusas and not parametros["ajustar_situacao"]:
            sem = set(parametros["ato_ids"])
            for tid, d in _situacao_depois(antes["titulos"], sem=sem).items():
                avisos.append(
                    f"O título {tid} vai ficar {antes['titulos'][tid]['situacao']} "
                    f"sem o ato que a sustente (os atos que restam sustentam "
                    f"{d['situacao']}): proponha também a situação, ou marque "
                    "«e voltar a situação».")
        return parametros, recusas, avisos

    def _motivo_no_ato(self, motivo, numero):
        return (f"TORNADO SEM EFEITO — correção de ofício {_numero(numero)}, "
                f"aprovada pelo oficial: {motivo}")

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        texto = self._motivo_no_ato(motivo, numero)
        depois = {"atos": {str(aid): {"cancelado": 1, "motivo_cancelamento": texto}
                           for aid in parametros["ato_ids"]},
                  "titulos": {}}
        if parametros["ajustar_situacao"]:
            depois["titulos"] = _situacao_depois(
                antes["titulos"], sem=set(parametros["ato_ids"]))
        if antes.get("pedidos_da_ficha"):
            depois["pedidos_da_ficha"] = {
                pid: {"estado": "PENDENTE", "ato_id": None}
                for pid in antes["pedidos_da_ficha"]}
        return depois

    def alvos(self, parametros, antes):
        return (list(parametros["ato_ids"]),
                sorted({a["titulo_id"] for a in antes["atos"].values()}))

    def resumo(self, parametros, antes, depois):
        partes = [f"{a['tipo']} {aid} (título {a['titulo_id']})"
                  for aid, a in sorted(antes["atos"].items(), key=lambda x: int(x[0]))]
        frase = "Tornar sem efeito: " + ", ".join(partes)
        if depois.get("titulos"):
            frase += "; situação: " + ", ".join(
                f"título {tid} {antes['titulos'][tid]['situacao']} → {d['situacao']}"
                for tid, d in sorted(depois["titulos"].items(), key=lambda x: int(x[0])))
        if depois.get("pedidos_da_ficha"):
            frase += ("; volta(m) a pendente o(s) pedido(s) de desistência da ficha "
                      + ", ".join(sorted(depois["pedidos_da_ficha"], key=int)))
        return frase + "."

    def mudancas(self, antes, depois, resultado):
        linhas = []
        for pid, d in sorted((depois.get("pedidos_da_ficha") or {}).items(),
                             key=lambda x: int(x[0])):
            p = antes["pedidos_da_ficha"][pid]
            linhas.append({"tabela": "pt_desistencias_recebidas", "id": int(pid),
                           "titulo_id": p["titulo_id"],
                           "rotulo": f"pedido de desistência {pid} (da ficha)",
                           "antes": {"estado": p["estado"], "ato_id": p["ato_id"]},
                           "depois": dict(d)})
        for aid, d in sorted(depois["atos"].items(), key=lambda x: int(x[0])):
            a = antes["atos"].get(aid) or {}
            linhas.append({"tabela": "pt_atos", "id": int(aid),
                           "titulo_id": a.get("titulo_id"),
                           "rotulo": f"ato {aid} ({a.get('tipo', '?')})",
                           "antes": {"cancelado": a.get("cancelado"),
                                     "motivo_cancelamento": a.get("motivo_cancelamento")},
                           "depois": dict(d)})
        return linhas + _mudancas_de_situacao(antes, depois)

    def executar(self, bd, parametros, antes, depois, contexto):
        for aid, d in sorted(depois["atos"].items(), key=lambda x: int(x[0])):
            feito = bd.escrever(
                """UPDATE pt_atos SET cancelado = 1, motivo_cancelamento = %s
                    WHERE id = %s AND COALESCE(cancelado, 0) = 0 RETURNING id""",
                (d["motivo_cancelamento"], int(aid)))
            if not feito:
                raise _Falha(f"o ato {aid} já não estava válido na execução — "
                             "nada foi gravado")
        de_volta = []
        for pid in sorted((depois.get("pedidos_da_ficha") or {}), key=int):
            feito = bd.escrever(
                """UPDATE pt_desistencias_recebidas
                      SET estado = 'PENDENTE', ato_id = NULL, tratado_em = NULL,
                          tratado_por = NULL
                    WHERE id = %s AND estado = 'APLICADO' RETURNING id""",
                (int(pid),))
            if not feito:
                raise _Falha(f"o pedido de desistência {pid} já não estava "
                             "APLICADO na execução — nada foi gravado")
            de_volta.append(int(pid))
        return {"atos_sem_efeito": sorted(int(a) for a in depois["atos"]),
                "titulos_com_situacao_nova": _trocar_situacoes(bd, antes, depois),
                "pedidos_da_ficha_pendentes_de_novo": de_volta}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        problemas = []
        for aid, d in depois["atos"].items():
            r = bd.um("SELECT cancelado, motivo_cancelamento FROM pt_atos WHERE id = %s",
                      (int(aid),))
            if not r or int(r["cancelado"] or 0) != 1 \
                    or r["motivo_cancelamento"] != d["motivo_cancelamento"]:
                problemas.append(f"o ato {aid} não ficou sem efeito com o motivo")
        for pid in (depois.get("pedidos_da_ficha") or {}):
            estado = bd.valor("SELECT estado FROM pt_desistencias_recebidas "
                              "WHERE id = %s", (int(pid),))
            if estado != "PENDENTE":
                problemas.append(f"o pedido de desistência {pid} ficou {estado}, "
                                 "e não PENDENTE")
        return problemas + _conferir_situacoes(bd, depois)


# ------------------------------- 2. a situação que os atos válidos sustentam

class SituacaoSustentada(Tipo):
    """Volta a situação do título à que os atos VÁLIDOS sustentam.

    É a correção de ofício do #109 (`protesto_selo_previo`, regra
    `SITUACAO_SEM_ATO`), pela fila: a régua é a MESMA
    (`situacao_sustentada`), e a explicação do porquê também
    (`situacao_sem_ato`). Não lavra ato nenhum e não toca nos atos.
    """

    chave = "PT_SITUACAO_SUSTENTADA"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Voltar a situação à que os atos válidos sustentam"
    descricao = ("Troca só a situação do título, para a que os atos válidos dele "
                 "sustentam — a régua da conferência «situação sem ato».")
    alvo_tabela = "pt_titulos"
    LIMITE = 200
    campos = (
        ("titulo_ids", "Os títulos (números do sistema, separados por vírgula)",
         "ids", "o número do título no sistema (o da ficha), e não o do papel"),
    )

    def normalizar(self, pedido):
        ids, ruins = _ids(pedido.get("titulo_ids"))
        recusas = []
        if ruins:
            recusas.append(f"Não é número de título: {', '.join(ruins)}.")
        if not ids:
            recusas.append("Informe pelo menos um título.")
        if len(ids) > self.LIMITE:
            recusas.append(f"São {len(ids)} títulos; o teto é {self.LIMITE}.")
        return {"titulo_ids": ids}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        return {"titulos": _titulos(bd, parametros["titulo_ids"], travar=travar)}

    def conferir_pedido(self, bd, parametros, antes):
        import protesto_selo_previo as PSELO
        recusas, avisos = [], []
        for tid in parametros["titulo_ids"]:
            t = antes["titulos"].get(str(tid))
            if t is None:
                recusas.append(f"O título {tid} não existe.")
                continue
            nova = _sustentada([tipo for _aid, tipo in t["atos_validos"]])
            if nova == t["situacao"]:
                recusas.append(f"Nada a corrigir no título {tid}: a situação "
                               f"{t['situacao']} é a que os atos válidos sustentam.")
                continue
            # A RÉGUA É UMA SÓ: a conta desta lista tem de dar o mesmo que a
            # do #109 pelo banco. Se divergirem, é defeito de programa — e a
            # proposta não nasce com um «depois» que a conferência recusaria.
            pelo_banco = PSELO.situacao_sustentada(bd, tid)
            if pelo_banco != nova:
                recusas.append(f"Título {tid}: a conta da fila dá {nova} e a da "
                               f"conferência «situação sem ato» dá {pelo_banco}. "
                               "Isto é defeito do sistema: avise o desenvolvimento.")
                continue
            achado = PSELO.situacao_sem_ato(bd, tid)
            if achado:
                avisos.append(f"Título {tid}: {achado['explicacao']}")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"titulos": _situacao_depois(antes["titulos"])}

    def alvos(self, parametros, antes):
        ids = sorted(int(t) for t in antes["titulos"])
        return ids, ids

    def resumo(self, parametros, antes, depois):
        return "Situação: " + ", ".join(
            f"título {tid} {antes['titulos'][tid]['situacao']} → {d['situacao']}"
            for tid, d in sorted(depois["titulos"].items(), key=lambda x: int(x[0]))) + "."

    def mudancas(self, antes, depois, resultado):
        return _mudancas_de_situacao(antes, depois)

    def executar(self, bd, parametros, antes, depois, contexto):
        return {"titulos_com_situacao_nova": _trocar_situacoes(bd, antes, depois)}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        return _conferir_situacoes(bd, depois)


# ------------------------------------------- 3. o cadastro do título

#: OS CAMPOS DO CADASTRO QUE A CORREÇÃO ALCANÇA — e só eles. A lista é a
#: guarda: a rota não confia em nome de campo que o formulário mandou, e o SQL
#: só leva nome que sai daqui.
#:
#: FICAM DE FORA, de propósito: número do título, protocolo, espécie, valor,
#: saldo, datas, situação (tem tipo próprio), origem e chave de origem, o
#: código do apresentante (é por ele que o retorno volta à Central), e o NOME
#: e o DOCUMENTO do devedor — trocar quem é o devedor não é corrigir cadastro.
CAMPOS_DO_CADASTRO: dict[str, tuple[tuple[str, str], ...]] = {
    "pt_titulos": (
        ("cedente_nome", "Cedente (credor) — nome"),
        ("cedente_documento", "Cedente — CPF/CNPJ"),
        ("cedente_endereco", "Cedente — endereço, com o número"),
        ("cedente_cep", "Cedente — CEP"),
        ("cedente_cidade", "Cedente — cidade"),
        ("cedente_uf", "Cedente — UF"),
        ("apresentante_nome", "Apresentante — nome"),
        ("apresentante_documento", "Apresentante — CPF/CNPJ"),
        ("apresentante_endereco", "Apresentante — endereço"),
        ("apresentante_tipo", "Apresentante — tipo no XML da CENPROT"),
    ),
    "pt_devedores": (
        ("endereco", "Devedor — endereço"),
        ("bairro", "Devedor — bairro"),
        ("cep", "Devedor — CEP"),
        ("cidade", "Devedor — cidade"),
        ("uf", "Devedor — UF"),
    ),
}
#: No formulário (e no pedido curto do JSON), o campo do devedor leva este
#: prefixo, para não se confundir com o do cedente.
PREFIXO_DO_DEVEDOR = "devedor_"
#: Os do apresentante só valem no título cujo apresentante é DO TÍTULO (o
#: TAB), a mesma regra de `protesto_cenprot_xml.gravar_apresentante_do_titulo`:
#: nos outros ele é do cadastro dos apresentantes, pelo código.
CAMPOS_DO_APRESENTANTE = ("apresentante_nome", "apresentante_documento",
                          "apresentante_endereco", "apresentante_tipo")


def _campos_de(tabela: Any) -> tuple[str, tuple[str, ...]] | None:
    """O nome da tabela COMO ESTÁ AQUI e os campos dela — ou None. O texto que
    vai ao SQL é o da constante, e não o que veio no pedido."""
    for nome, campos in CAMPOS_DO_CADASTRO.items():
        if nome == str(tabela or ""):
            return nome, tuple(c for c, _ in campos)
    return None


def _valor_do_campo(campo: str, valor: Any) -> tuple[str | None, str | None]:
    """(valor normalizado, recusa). Vazio vira nulo — limpar é corrigir."""
    if valor is None:
        return None, None
    bruto = _corrido(valor)
    if not bruto:
        return None, None
    if campo.endswith("uf"):
        uf = bruto.upper()
        if not re.fullmatch(r"[A-Z]{2}", uf):
            return None, f"«{bruto}» não é UF (duas letras)"
        return uf, None
    if campo.endswith("cep"):
        digitos = re.sub(r"\D", "", bruto)
        if len(digitos) != 8:
            return None, f"«{bruto}» não é CEP (oito dígitos)"
        return digitos, None
    if campo == "apresentante_documento":
        digitos = re.sub(r"\D", "", bruto)
        if len(digitos) not in (11, 14):
            return None, "o documento do apresentante é CPF (11 dígitos) ou CNPJ (14)"
        return digitos, None
    if campo == "apresentante_tipo":
        if not re.fullmatch(r"\d{1,2}", bruto):
            return None, ("o tipo do apresentante é o número do XML da CENPROT "
                          "(0, 1, 4…)")
        return bruto, None
    if len(bruto) > 300:
        return None, f"o campo {campo} passa de 300 letras"
    return bruto, None


class CadastroDoTitulo(Tipo):
    """Corrige campos do cadastro de um ou de vários títulos — e o endereço do
    devedor —, numa lista fechada (`CAMPOS_DO_CADASTRO`).

    O LOTE É DO PRECEDENTE: o cedente da carga do acervo corrigido em 1.409
    títulos, cada um com o seu valor, e SÓ onde o valor de hoje era o que a
    carga errada gravou. Por isso cada item pode dizer o `esperado`: o item
    cujo valor de hoje não é o esperado é recusado na proposta (quem propõe
    o tira), e não «corrigido por cima».

    NÃO TOCA EM ATO NENHUM: o termo do protesto, o aviso e o edital
    congelaram o que estava no cadastro quando foram lavrados, e a prévia diz
    quantos títulos têm ato assim.
    """

    chave = "PT_CADASTRO_DO_TITULO"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Corrigir o cadastro do título (cedente, apresentante, endereço do devedor)"
    descricao = ("Troca campos do cadastro numa lista fechada, em um ou vários "
                 "títulos. Não toca nos atos já lavrados.")
    alvo_tabela = "pt_titulos"
    LIMITE = 2000
    campos = (
        ("titulo_ids", "Os títulos (números do sistema, separados por vírgula)",
         "ids", ("o mesmo valor vai para todos; lote com um valor por título só "
                 "pelo pedido em JSON")),
        ("devedor_ordem", "Só para o endereço do devedor: qual devedor do título",
         "numero", "1 = o primeiro devedor da ficha"),
        ("campos", "Os campos a corrigir", "cadastro",
         "marque o campo e escreva o valor certo; marcado e vazio, ele fica vazio"),
    )

    def do_formulario(self, form):
        campos = {}
        for tabela, lista in CAMPOS_DO_CADASTRO.items():
            prefixo = PREFIXO_DO_DEVEDOR if tabela == "pt_devedores" else ""
            for campo, _rotulo in lista:
                nome = prefixo + campo
                if form.get(f"corrigir__{nome}") == "1":
                    campos[nome] = form.get(nome, "")
        return {"titulo_ids": form.get("titulo_ids"),
                "devedor_ordem": form.get("devedor_ordem"), "campos": campos}

    def _itens_do_pedido_curto(self, pedido, recusas):
        ids, ruins = _ids(pedido.get("titulo_ids"))
        if ruins:
            recusas.append(f"Não é número de título: {', '.join(ruins)}.")
        if not ids:
            recusas.append("Informe pelo menos um título.")
        campos = pedido.get("campos") if isinstance(pedido.get("campos"), dict) else {}
        esperado = pedido.get("esperado") if isinstance(pedido.get("esperado"), dict) else {}
        do_titulo = {k: v for k, v in campos.items() if not str(k).startswith(PREFIXO_DO_DEVEDOR)}
        do_devedor = {str(k)[len(PREFIXO_DO_DEVEDOR):]: v for k, v in campos.items()
                      if str(k).startswith(PREFIXO_DO_DEVEDOR)}
        esp_titulo = {k: v for k, v in esperado.items() if not str(k).startswith(PREFIXO_DO_DEVEDOR)}
        esp_devedor = {str(k)[len(PREFIXO_DO_DEVEDOR):]: v for k, v in esperado.items()
                       if str(k).startswith(PREFIXO_DO_DEVEDOR)}
        ordem = 1
        if do_devedor:
            bruto = str(pedido.get("devedor_ordem") or "1").strip()
            if not bruto.isdigit() or int(bruto) < 1:
                recusas.append("O devedor do título se diz pelo número dele na "
                               "ficha: 1, 2, 3…")
            else:
                ordem = int(bruto)
        itens = []
        for tid in ids:
            if do_titulo:
                itens.append({"tabela": "pt_titulos", "id": tid, "campos": do_titulo,
                              "esperado": esp_titulo or None})
            if do_devedor:
                itens.append({"tabela": "pt_devedores", "titulo_id": tid,
                              "ordem": ordem, "campos": do_devedor,
                              "esperado": esp_devedor or None})
        if ids and not campos:
            recusas.append("Marque pelo menos um campo a corrigir.")
        return itens

    def normalizar(self, pedido):
        recusas: list[str] = []
        brutos = pedido.get("itens")
        if brutos is None:
            brutos = self._itens_do_pedido_curto(pedido, recusas)
        if not isinstance(brutos, list):
            return {"itens": []}, ["Os itens vêm em lista."]
        itens, vistos = [], set()
        for n, bruto in enumerate(brutos, start=1):
            if not isinstance(bruto, dict):
                recusas.append(f"Item {n}: fora da forma (tabela, id, campos).")
                continue
            achada = _campos_de(bruto.get("tabela"))
            if achada is None:
                recusas.append(f"Item {n}: a tabela «{bruto.get('tabela')}» não está "
                               "no catálogo (pt_titulos ou pt_devedores).")
                continue
            tabela, permitidos = achada
            campos = bruto.get("campos") if isinstance(bruto.get("campos"), dict) else {}
            fora = sorted(str(k) for k in campos if k not in permitidos)
            if fora:
                recusas.append(f"Item {n}: campo fora da lista fechada: "
                               f"{', '.join(fora)}.")
                continue
            if not campos:
                recusas.append(f"Item {n}: nenhum campo a corrigir.")
                continue
            novos, erros = {}, []
            for campo in permitidos:          # o nome sai da constante
                if campo in campos:
                    valor, erro = _valor_do_campo(campo, campos[campo])
                    if erro:
                        erros.append(erro)
                    novos[campo] = valor
            if erros:
                recusas.append(f"Item {n}: {'; '.join(erros)}.")
                continue
            esperado = bruto.get("esperado")
            esperado = ({c: _txt(esperado[c]) for c in permitidos if c in esperado}
                        if isinstance(esperado, dict) else None)
            item = {"tabela": tabela, "campos": novos, "esperado": esperado or None}
            if tabela == "pt_devedores" and not str(bruto.get("id") or "").isdigit():
                tid, ordem = str(bruto.get("titulo_id") or ""), str(bruto.get("ordem") or "1")
                if not tid.isdigit() or not ordem.isdigit() or int(ordem) < 1:
                    recusas.append(f"Item {n}: o devedor se diz pelo id, ou pelo "
                                   "título e a ordem dele (1, 2…).")
                    continue
                item.update({"titulo_id": int(tid), "ordem": int(ordem)})
                chave = (tabela, "t", int(tid), int(ordem))
            else:
                if not str(bruto.get("id") or "").isdigit():
                    recusas.append(f"Item {n}: falta o id.")
                    continue
                item["id"] = int(bruto["id"])
                chave = (tabela, "i", int(bruto["id"]))
            if chave in vistos:
                recusas.append(f"Item {n}: a mesma linha veio duas vezes.")
                continue
            vistos.add(chave)
            itens.append(item)
        if len(itens) > self.LIMITE:
            recusas.append(f"São {len(itens)} itens; o teto de uma proposta é "
                           f"{self.LIMITE}.")
        if not itens and not recusas:
            recusas.append("Nada a corrigir: nenhum item.")
        return {"itens": itens}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        """O valor de hoje de cada campo pedido, e o código do apresentante
        do título (a regra do TAB depende dele)."""
        trava = " FOR UPDATE" if travar else ""
        itens = parametros["itens"]
        _, campos_t = _campos_de("pt_titulos")
        _, campos_d = _campos_de("pt_devedores")
        ids_devedor = [i["id"] for i in itens if i["tabela"] == "pt_devedores" and "id" in i]
        tits_devedor = [i["titulo_id"] for i in itens
                        if i["tabela"] == "pt_devedores" and "titulo_id" in i]
        # LISTA VAZIA NÃO VAI AO `ANY`: o PostgreSQL não sabe o tipo de um
        # vetor vazio sem nada ao lado, e a pergunta não tem resposta mesmo.
        devedores = bd.ler(
            f"""SELECT id, titulo_id, {', '.join(campos_d)} FROM pt_devedores
                 WHERE id = ANY(%s) OR titulo_id = ANY(%s)
                 ORDER BY titulo_id, id""", (ids_devedor or [0], tits_devedor or [0])
        ) if (ids_devedor or tits_devedor) else []
        por_titulo: dict[int, list[dict]] = {}
        for d in devedores:
            por_titulo.setdefault(int(d["titulo_id"]), []).append(d)
        por_id = {int(d["id"]): d for d in devedores}
        titulo_ids = sorted({i["id"] for i in itens if i["tabela"] == "pt_titulos"}
                            | {int(d["titulo_id"]) for d in devedores})
        titulos = {int(t["id"]): t for t in bd.ler(
            f"""SELECT id, apresentante_codigo, {', '.join(campos_t)} FROM pt_titulos
                 WHERE id = ANY(%s) ORDER BY id{trava}""", (titulo_ids,))
        } if titulo_ids else {}
        if travar and devedores:
            bd.ler("SELECT id FROM pt_devedores WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
                   ([int(d["id"]) for d in devedores],))
        saida = []
        for i in itens:
            if i["tabela"] == "pt_titulos":
                linha, tid = titulos.get(i["id"]), i["id"]
            elif "id" in i:
                linha = por_id.get(i["id"])
                tid = int(linha["titulo_id"]) if linha else None
            else:
                lista = por_titulo.get(i["titulo_id"], [])
                linha = lista[i["ordem"] - 1] if len(lista) >= i["ordem"] else None
                tid = i["titulo_id"]
            if linha is None:
                saida.append({"tabela": i["tabela"], "pedido": _pedido_do_item(i),
                              "achado": False})
                continue
            # O VALOR CRU, como está no banco: é ele que vai no WHERE da
            # execução. A comparação com o pedido é que passa por `_txt`.
            saida.append({"tabela": i["tabela"], "id": int(linha["id"]),
                          "titulo_id": tid, "achado": True,
                          "campos": {c: linha[c] for c in i["campos"]}})
        codigos = {str(tid): _txt(t["apresentante_codigo"]) for tid, t in titulos.items()}
        return {"itens": saida, "apresentante_codigo": codigos}

    def conferir_pedido(self, bd, parametros, antes):
        import protesto_cenprot_xml as X
        recusas, avisos = [], []
        finais, ja_certos, fora_do_esperado = [], 0, []
        for pedido, lido in zip(parametros["itens"], antes["itens"]):
            if not lido["achado"]:
                recusas.append(f"Não achei {lido['pedido']}.")
                continue
            tid = lido["titulo_id"]
            esperado = pedido.get("esperado") or {}
            diverge = [c for c in esperado
                       if c in lido["campos"] and _txt(lido["campos"][c]) != esperado[c]]
            if diverge:
                fora_do_esperado.append(f"{lido['tabela']} {lido['id']} "
                                        f"({', '.join(diverge)})")
                continue
            if lido["tabela"] == "pt_titulos" and any(
                    c in CAMPOS_DO_APRESENTANTE for c in pedido["campos"]):
                codigo = antes["apresentante_codigo"].get(str(tid))
                if codigo not in X.APRESENTANTES_DO_TITULO:
                    recusas.append(
                        f"Título {tid}: o apresentante {codigo or '(sem código)'} "
                        "é do cadastro dos apresentantes, e não do título — "
                        "corrija-o lá.")
                    continue
            mudam = {c: v for c, v in pedido["campos"].items()
                     if _txt(lido["campos"].get(c)) != v}
            if not mudam:
                ja_certos += 1
                continue
            finais.append({"tabela": lido["tabela"], "id": lido["id"], "campos": mudam})
        if fora_do_esperado:
            recusas.append(
                f"Em {len(fora_do_esperado)} item(ns) o valor de hoje não é o "
                "esperado — alguém mexeu depois; tire-os da proposta: "
                + "; ".join(fora_do_esperado[:20])
                + (" …" if len(fora_do_esperado) > 20 else "") + ".")
        if not finais and not recusas:
            recusas.append("Nada a corrigir: os valores pedidos já são os de hoje.")
        if ja_certos:
            avisos.append(f"{ja_certos} item(ns) já estavam com o valor pedido e "
                          "ficaram de fora.")
        titulos = sorted({lido["titulo_id"] for lido in antes["itens"]
                          if lido["achado"] and lido["titulo_id"]})
        if finais and not recusas and titulos:
            lavrados = bd.valor(
                """SELECT count(DISTINCT titulo_id) FROM pt_atos
                    WHERE titulo_id = ANY(%s) AND COALESCE(cancelado, 0) = 0
                      AND tipo IN ('INTIMACAO', 'PROTESTO', 'CANCELAMENTO')""",
                (titulos,))
            if lavrados:
                avisos.append(
                    f"{lavrados} título(s) já têm intimação, protesto ou "
                    "cancelamento lavrado: o que esses atos congelaram (termo, "
                    "aviso, edital) não muda com esta correção.")
        return {"itens": finais}, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"itens": [dict(i) for i in parametros["itens"]]}

    def alvos(self, parametros, antes):
        ids = [i["id"] for i in parametros["itens"]]
        por_linha = {(lido["tabela"], lido.get("id")): lido.get("titulo_id")
                     for lido in antes["itens"]}
        titulos = sorted({por_linha[(i["tabela"], i["id"])] for i in parametros["itens"]})
        return ids, titulos

    def resumo(self, parametros, antes, depois):
        campos = sorted({c for i in parametros["itens"] for c in i["campos"]})
        titulos = len({(i["tabela"], i["id"]) for i in parametros["itens"]})
        return (f"Cadastro: {', '.join(campos)} em {titulos} linha(s) "
                f"({', '.join(sorted({i['tabela'] for i in parametros['itens']}))}).")

    def mudancas(self, antes, depois, resultado):
        lidos = {(lido["tabela"], lido.get("id")): lido for lido in antes["itens"]}
        linhas = []
        for i in depois["itens"]:
            lido = lidos.get((i["tabela"], i["id"])) or {"campos": {}}
            nome = "título" if i["tabela"] == "pt_titulos" else "devedor"
            linhas.append({"tabela": i["tabela"], "id": i["id"],
                           "titulo_id": lido.get("titulo_id"),
                           "rotulo": f"{nome} {i['id']}",
                           "antes": {c: lido["campos"].get(c) for c in i["campos"]},
                           "depois": dict(i["campos"])})
        return linhas

    def executar(self, bd, parametros, antes, depois, contexto):
        lidos = {(lido["tabela"], lido.get("id")): lido for lido in antes["itens"]}
        feitos = 0
        for i in depois["itens"]:
            tabela, permitidos = _campos_de(i["tabela"])
            cols = [c for c in permitidos if c in i["campos"]]
            era = lidos[(i["tabela"], i["id"])]["campos"]
            sets = ", ".join(f"{c} = %s" for c in cols)
            onde = " AND ".join(f"{c} IS NOT DISTINCT FROM %s" for c in cols)
            feito = bd.escrever(
                f"UPDATE {tabela} SET {sets} WHERE id = %s AND {onde} RETURNING id",
                [i["campos"][c] for c in cols] + [int(i["id"])] + [era[c] for c in cols])
            if not feito:
                raise _Falha(f"{tabela} {i['id']} mudou no meio da execução — "
                             "nada foi gravado")
            feitos += 1
        return {"linhas_corrigidas": feitos}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        problemas = []
        for i in depois["itens"]:
            tabela, permitidos = _campos_de(i["tabela"])
            cols = [c for c in permitidos if c in i["campos"]]
            r = bd.um(f"SELECT {', '.join(cols)} FROM {tabela} WHERE id = %s",
                      (int(i["id"]),))
            if not r or any(r[c] != i["campos"][c] for c in cols):
                problemas.append(f"{tabela} {i['id']} não ficou como o depois dizia")
        return problemas


def _pedido_do_item(item: dict) -> str:
    if "id" in item:
        return f"{item['tabela']} {item['id']}"
    return f"o devedor nº {item['ordem']} do título {item['titulo_id']}"


# ------------------------------------- 4. o ato de correção, copiado de outro

#: OS TIPOS DE ATO QUE SE COPIAM — só os que têm precedente. O PAGAMENTO é o
#: das duas parcelas do mesmo protocolo (29/10/2026). Protesto, intimação e
#: cancelamento têm livro, folha e selo: cópia deles seria lavratura sem
#: livro, e isso não tem precedente — fica de fora até o oficial decidir.
TIPOS_QUE_SE_COPIAM = ("PAGAMENTO",)


class AtoDeCorrecao(Tipo):
    """Lança no título certo um ato copiado de outro (`origem = 'CORRECAO'`),
    com a data do original e o vínculo `correcao_de` no `detalhe_json` — e,
    se pedido, volta a situação do título à que os atos sustentam.

    O ORIGINAL NÃO SE MEXE AQUI: se ele está no título errado, a proposta de
    torná-lo sem efeito é outra (e a prévia avisa).
    """

    chave = "PT_ATO_DE_CORRECAO"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Lançar ato de correção copiando outro ato"
    descricao = ("Copia um ato (hoje só o PAGAMENTO) para o título certo, com a "
                 "data do original, origem CORRECAO e o vínculo correcao_de.")
    alvo_tabela = "pt_atos"
    campos = (
        ("ato_origem_id", "O ato que se copia (número do sistema)", "numero", ""),
        ("titulo_id", "O título que recebe a cópia (número do sistema)", "numero", ""),
        ("pix_id", "O PIX de crédito conferido, se o pagamento foi por PIX", "numero",
         "sem número, vale o PIX ligado ao ato copiado; sem crédito conferido, a "
         "proposta se recusa"),
        ("ajustar_situacao", ("E voltar a situação do título à que os atos "
                              "válidos sustentam"), "caixa", ""),
    )

    def normalizar(self, pedido):
        recusas = []
        origem, ruins_o = _ids(pedido.get("ato_origem_id"))
        destino, ruins_d = _ids(pedido.get("titulo_id"))
        if ruins_o or len(origem) != 1:
            recusas.append("Informe UM ato de origem, pelo número do sistema.")
        if ruins_d or len(destino) != 1:
            recusas.append("Informe UM título que recebe a cópia.")
        pix, ruins_p = _ids(pedido.get("pix_id"))
        if ruins_p or len(pix) > 1:
            recusas.append("Informe no máximo UM PIX, pelo número do sistema.")
        return ({"ato_origem_id": origem[0] if len(origem) == 1 else None,
                 "titulo_id": destino[0] if len(destino) == 1 else None,
                 "pix_id": pix[0] if len(pix) == 1 else None,
                 "ajustar_situacao": _sim(pedido.get("ajustar_situacao"), True)},
                recusas)

    def ler_antes(self, bd, parametros, *, travar):
        titulos = _titulos(bd, [parametros["titulo_id"]], travar=travar)
        origem = bd.um(
            """SELECT id, titulo_id, tipo, data_ato, cancelado, detalhe_json,
                      origem, selo
                 FROM pt_atos WHERE id = %s""", (int(parametros["ato_origem_id"]),))
        por_pix, pix = self._o_pix(bd, parametros, origem, travar=travar)
        repasses = []
        if origem and bd.tem_tabela("pt_repasses"):
            repasses = [[int(r["id"]), str(r["situacao"])] for r in bd.ler(
                "SELECT id, situacao FROM pt_repasses WHERE ato_id = %s ORDER BY id",
                (int(origem["id"]),))]
        return {"ato_origem": ({"id": int(origem["id"]),
                                "titulo_id": int(origem["titulo_id"]),
                                "tipo": str(origem["tipo"]),
                                "data_ato": str(origem["data_ato"] or ""),
                                "cancelado": int(origem["cancelado"] or 0),
                                "detalhe_json": origem["detalhe_json"],
                                "origem": origem["origem"], "selo": origem["selo"]}
                               if origem else None),
                "repasses_da_origem": repasses, "titulos": titulos,
                "por_pix": por_pix, "pix": pix}

    def _o_pix(self, bd, parametros, origem, *, travar):
        """O pagamento copiado é por PIX? E qual PIX o sustenta? Só LÊ.

        O número vem do formulário ou, sem ele, do próprio ato copiado. As
        colunas são fixas de propósito: `ultima_consulta` muda a cada leitura do
        extrato, e entrar no «antes» derrubaria a aprovação por nada.
        """
        import protesto_pix as PIX
        detalhe = _ler_json((origem or {}).get("detalhe_json"), {})
        forma = str(detalhe.get("forma_pagamento") or "").strip().upper()
        ligado = (detalhe.get("pix") or {}) if isinstance(detalhe.get("pix"), dict) else {}
        por_pix = forma in PIX.FORMAS_QUE_ESPERAM_O_CREDITO or bool(ligado)
        numero = parametros.get("pix_id") or ligado.get("pix_id")
        if not por_pix or not str(numero or "").isdigit() or not bd.tem_tabela("pt_pix"):
            return por_pix, None
        trava = " FOR UPDATE" if travar else ""
        linha = bd.um(
            f"""SELECT id, titulo_id, situacao, ato_id, valor_centavos, data_pix,
                       credito_id, credito_data, credito_e2eid, e2eid,
                       confirmacao_modo, confirmado_por
                  FROM pt_pix WHERE id = %s{trava}""", (int(numero),))
        return por_pix, (dict(linha) if linha else None)

    def _recusas_do_pix(self, bd, parametros, antes) -> list[str]:
        """PIX SÓ COM O CRÉDITO CONFERIDO, também na cópia (decisão do oficial,
        30/10/2026). E, como em `protesto.lancar_pagamento`, com PIX do título
        ainda esperando o crédito, nenhum outro pagamento entra."""
        import protesto_pix as PIX
        o, pix = antes["ato_origem"], antes.get("pix")
        recusas = []
        if antes.get("por_pix"):
            if not pix:
                recusas.append(
                    f"O pagamento {o['id']} foi por PIX e não tem crédito conferido "
                    "ligado a ele. PIX NÃO É PAGAMENTO ATÉ O CRÉDITO SER CONFERIDO: "
                    "registre o PIX no título, confira o crédito e proponha de novo, "
                    "informando o número do PIX.")
            else:
                try:
                    PIX.para_o_pagamento_de_correcao(
                        bd, pix["id"], titulo_id=parametros["titulo_id"],
                        titulo_de_origem_id=o["titulo_id"])
                except PIX.PixError as erro:
                    recusas.append(str(erro))
                pago = _ler_json(o.get("detalhe_json"), {}).get("valor_pago_centavos")
                if pago not in (None, "") and int(pago) != int(pix["valor_centavos"]):
                    recusas.append(
                        f"O valor pago tem de ser o do crédito conferido: R$ "
                        f"{PIX.reais(int(pix['valor_centavos']))}.")
        try:
            PIX.recusar_se_esperando(bd, parametros["titulo_id"],
                                     "o pagamento de correção",
                                     exceto_pix_id=pix["id"] if pix else None)
        except PIX.PixError as erro:
            recusas.append(str(erro))
        return recusas

    def conferir_pedido(self, bd, parametros, antes):
        from gestor_conferencia import IMPLANTACAO
        recusas, avisos = [], []
        o = antes["ato_origem"]
        destino = str(parametros["titulo_id"])
        if o is None:
            recusas.append(f"O ato {parametros['ato_origem_id']} não existe.")
        elif o["tipo"] not in TIPOS_QUE_SE_COPIAM:
            recusas.append(
                f"O ato {o['id']} é {o['tipo']}: só se copia "
                f"{', '.join(TIPOS_QUE_SE_COPIAM)} — é o que tem precedente. Ato com "
                "livro, folha e selo não se copia.")
        if destino not in antes["titulos"]:
            recusas.append(f"O título {destino} não existe.")
        if recusas:
            return parametros, recusas, avisos
        if o["titulo_id"] == int(destino):
            recusas.append("A cópia vai para OUTRO título; no mesmo título, o ato "
                           "se lança pela ficha, com selo.")
        vivo = [aid for aid, tipo in antes["titulos"][destino]["atos_validos"]
                if tipo == o["tipo"]]
        if vivo:
            recusas.append(f"O título {destino} já tem {o['tipo']} válido (ato "
                           f"{vivo[0]}).")
        repassados = [r for r in antes["repasses_da_origem"] if r[1] != "CANCELADO"]
        if repassados:
            recusas.append(
                f"O pagamento {o['id']} já tem repasse ({repassados[0][1]}): a "
                "cópia pediria outro. O repasse se decide antes.")
        if o["tipo"] == "PAGAMENTO":
            recusas += self._recusas_do_pix(bd, parametros, antes)
        if not o["cancelado"]:
            avisos.append(
                f"O ato {o['id']} continua válido no título {o['titulo_id']}: "
                "se ele está no título errado, proponha também torná-lo sem "
                "efeito — senão o fato fica nos dois.")
        if o["data_ato"][:10] >= IMPLANTACAO:
            avisos.append("A cópia é de depois da implantação: ela entra na lista "
                          "do repasse do Protesto.")
        avisos.append("O ato novo nasce sem estar informado à Central: no título "
                      "da CRA ele entra no próximo retorno; no da CENPROT, no "
                      "próximo XML. E não tem selo, livro nem folha — é cópia, e "
                      "não lavratura.")
        return parametros, recusas, avisos

    def _detalhe(self, o, motivo, numero, pix=None):
        try:
            detalhe = json.loads(o["detalhe_json"] or "{}")
        except (TypeError, ValueError):
            detalhe = {"detalhe_original": o["detalhe_json"]}
        if not isinstance(detalhe, dict):
            detalhe = {"detalhe_original": detalhe}
        detalhe.update({"correcao_de": o["id"], "correcao_de_oficio": numero,
                        "origem_da_correcao": motivo})
        if pix:
            import protesto_pix as PIX
            detalhe.update({"forma_pagamento": "PIX",
                            "valor_pago_centavos": int(pix["valor_centavos"]),
                            "pix": PIX.para_o_detalhe(pix),
                            "data_do_pagamento": PIX.data_do_pagamento(pix)})
        return json.dumps(detalhe, ensure_ascii=False)

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        o = antes["ato_origem"]
        destino = str(parametros["titulo_id"])
        novo = {"titulo_id": int(destino), "tipo": o["tipo"], "data_ato": o["data_ato"],
                "origem": ORIGEM_DO_ATO,
                "origem_chave": f"correcao_de_oficio:{numero or 0}",
                "observacao": (f"Correção de ofício {_numero(numero)}: cópia do ato "
                               f"{o['id']} ({o['tipo']} do título {o['titulo_id']}). "
                               f"{motivo}"),
                "detalhe_json": self._detalhe(o, motivo, numero, antes.get("pix"))}
        titulos = {}
        if parametros["ajustar_situacao"]:
            titulos = _situacao_depois({destino: antes["titulos"][destino]},
                                       mais={destino: [o["tipo"]]})
        return {"ato_novo": novo, "titulos": titulos}

    def alvos(self, parametros, antes):
        return [int(parametros["titulo_id"])], [int(parametros["titulo_id"])]

    def resumo(self, parametros, antes, depois):
        o = antes["ato_origem"]
        frase = (f"Lançar no título {parametros['titulo_id']} um {o['tipo']} de "
                 f"correção, cópia do ato {o['id']} (título {o['titulo_id']}, de "
                 f"{_data_br(o['data_ato'])})")
        if depois.get("titulos"):
            frase += "; situação: " + ", ".join(
                f"{antes['titulos'][tid]['situacao']} → {d['situacao']}"
                for tid, d in sorted(depois["titulos"].items(), key=lambda x: int(x[0])))
        return frase + "."

    def mudancas(self, antes, depois, resultado):
        novo = depois["ato_novo"]
        aid = (resultado or {}).get("ato_novo_id")
        return [{"tabela": "pt_atos", "id": aid, "titulo_id": novo["titulo_id"],
                 "rotulo": f"ato novo ({novo['tipo']})" + (f" {aid}" if aid else ""),
                 "antes": {},
                 "depois": {k: novo[k] for k in ("tipo", "data_ato", "origem",
                                                 "origem_chave", "observacao")}}
                ] + self._mudanca_do_pix(antes, novo, aid) + _mudancas_de_situacao(antes, depois)

    def _mudanca_do_pix(self, antes, novo, aid) -> list[dict]:
        pix = antes.get("pix")
        if not pix:
            return []
        return [{"tabela": "pt_pix", "id": int(pix["id"]), "titulo_id": novo["titulo_id"],
                 "rotulo": f"PIX {pix['id']}",
                 "antes": {"titulo_id": pix["titulo_id"], "ato_id": pix["ato_id"]},
                 "depois": {"titulo_id": novo["titulo_id"], "ato_id": aid}}]

    def executar(self, bd, parametros, antes, depois, contexto):
        import protesto_pix as PIX
        novo = depois["ato_novo"]
        pix = antes.get("pix")
        if antes.get("por_pix"):
            # A TRAVA DE NOVO, COM A LINHA PRESA: o crédito pode ter sido usado
            # entre a proposta e a aprovação.
            try:
                if not pix:
                    raise PIX.PixError("o pagamento é por PIX e não há crédito "
                                       "conferido ligado a ele")
                PIX.para_o_pagamento_de_correcao(
                    bd, pix["id"], titulo_id=novo["titulo_id"],
                    titulo_de_origem_id=antes["ato_origem"]["titulo_id"], prender=True)
            except PIX.PixError as erro:
                raise _Falha(f"a trava do PIX recusou, e nada foi gravado: {erro}") from erro
        ato_id = _inserir_ato(bd, novo, contexto)
        if pix:
            PIX.levar_ao_pagamento_de_correcao(bd, int(pix["id"]),
                                               titulo_id=novo["titulo_id"], ato_id=ato_id)
        return {"ato_novo_id": ato_id,
                "titulos_com_situacao_nova": _trocar_situacoes(bd, antes, depois)}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        novo = depois["ato_novo"]
        r = bd.um("""SELECT titulo_id, tipo, data_ato, origem, cancelado, detalhe_json
                       FROM pt_atos WHERE id = %s""", (resultado["ato_novo_id"],))
        problemas = []
        if not r or int(r["titulo_id"]) != novo["titulo_id"] or r["tipo"] != novo["tipo"] \
                or str(r["data_ato"]) != novo["data_ato"] or r["origem"] != ORIGEM_DO_ATO \
                or int(r["cancelado"] or 0) != 0:
            problemas.append("o ato novo não ficou como o depois dizia")
        elif _ler_json(r["detalhe_json"], {}).get("correcao_de") \
                != antes["ato_origem"]["id"]:
            problemas.append("o ato novo ficou sem o vínculo correcao_de")
        pix = antes.get("pix")
        if pix:
            lido = bd.um("SELECT titulo_id, ato_id FROM pt_pix WHERE id = %s", (int(pix["id"]),))
            if not lido or int(lido["titulo_id"]) != novo["titulo_id"] \
                    or int(lido["ato_id"] or 0) != resultado["ato_novo_id"]:
                problemas.append(f"o PIX {pix['id']} não ficou ligado ao ato novo")
        return problemas + _conferir_situacoes(bd, depois)


# ---------------------------------------------- 5. o título devolvido

#: O ATO QUE SUSTENTA A SITUAÇÃO DEVOLVIDO. Não é lavratura: sem selo, livro nem
#: folha, e fora do retorno e do XML (que têm a lista fechada dos atos deles).
ATO_DA_DEVOLUCAO = "DEVOLUCAO"
#: As situações em que o título pode estar. O PAGO entra pelo caso medido: a carga
#: deixou os títulos 52, 776 e 777 PAGO sem pagamento nenhum. O ato válido é que
#: decide (`ATOS_QUE_IMPEDEM_A_DEVOLUCAO`).
SITUACOES_QUE_SE_DEVOLVEM = ("RECEBIDO", "APONTADO", "INTIMADO", "PAGO")
#: Com um destes válido, o título teve vida: desfaz-se primeiro, em outra proposta.
ATOS_QUE_IMPEDEM_A_DEVOLUCAO = ("PROTESTO", "PAGAMENTO", "DESISTENCIA", "RETIRADA",
                                "CANCELAMENTO")


def _data_iso(valor: Any) -> str | None:
    """`AAAA-MM-DD` ou `DD/MM/AAAA`, como `AAAA-MM-DD`. O resto é None. Só calcula."""
    texto = str(valor or "").strip()
    if re.fullmatch(r"\d{2}/\d{2}/\d{4}", texto):
        texto = f"{texto[6:10]}-{texto[3:5]}-{texto[0:2]}"
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        return None


class TituloDevolvido(Tipo):
    """Marca o título como DEVOLVIDO — decisão do oficial, 30/10/2026.

    Dois casos, e o motivo diz qual: o título devolvido por irregularidade
    (código 5 da CRA) e a entrada em DUPLICIDADE (o mesmo título apontado duas
    vezes), em que o motivo diz qual é a primeira entrada.

    Lança o ato DEVOLUCAO na data da ocorrência do E-Ofício e troca a situação.
    É ele que sustenta a situação, e tornar esse ato sem efeito é o caminho de
    volta. Um título por proposta: cada um tem a sua data.
    """

    chave = "PT_TITULO_DEVOLVIDO"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Marcar o título como DEVOLVIDO"
    descricao = ("Título devolvido por irregularidade (código 5 da CRA) ou entrada "
                 "em duplicidade: o motivo diz qual é o caso e, na duplicidade, qual "
                 "é a primeira entrada. Ele sai do fluxo: não vai a protesto, "
                 "intimação, repasse nem XML.")
    alvo_tabela = "pt_titulos"
    campos = (
        ("titulo_id", "O título (número do sistema)", "numero",
         "o número do título no sistema (o da ficha), e não o do papel"),
        ("data_ocorrencia", "A data da ocorrência no E-Ofício", "data", ""),
    )

    def normalizar(self, pedido):
        recusas = []
        ids, ruins = _ids(pedido.get("titulo_id"))
        if ruins or len(ids) != 1:
            recusas.append("Informe UM título, pelo número do sistema.")
        data = _data_iso(pedido.get("data_ocorrencia"))
        if data is None:
            recusas.append("Informe a data da ocorrência no E-Ofício.")
        elif data > date.today().isoformat():
            recusas.append(f"A data da ocorrência ({_data_br(data)}) é futura.")
        return {"titulo_id": ids[0] if len(ids) == 1 else None,
                "data_ocorrencia": data}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        import protesto_pix as PIX
        tid = int(parametros["titulo_id"])
        instrumentos = 0
        if bd.tem_tabela("pt_instrumentos"):
            instrumentos = int(bd.valor(
                "SELECT count(*) FROM pt_instrumentos WHERE titulo_id = %s", (tid,)) or 0)
        ativo = PIX.ativo_do_titulo(bd, tid)
        return {"titulos": _titulos(bd, [tid], travar=travar), "instrumentos": instrumentos,
                "pix_esperando": int(ativo["id"]) if ativo else None}

    def conferir_pedido(self, bd, parametros, antes):
        tid = str(parametros["titulo_id"])
        t = antes["titulos"].get(tid)
        if t is None:
            return parametros, [f"O título {tid} não existe."], []
        recusas, avisos = [], []
        if t["situacao"] == "DEVOLVIDO":
            recusas.append(f"O título {tid} já está DEVOLVIDO.")
        elif t["situacao"] not in SITUACOES_QUE_SE_DEVOLVEM:
            recusas.append(
                f"O título {tid} está {t['situacao']}: só se devolve título em "
                f"{', '.join(SITUACOES_QUE_SE_DEVOLVEM)}. O {t['situacao']} tem caminho "
                "próprio, e não é a devolução.")
        for aid, tipo in t["atos_validos"]:
            if tipo in ATOS_QUE_IMPEDEM_A_DEVOLUCAO:
                recusas.append(
                    f"O título {tid} tem {tipo} válido (ato {aid}): torne-o sem "
                    "efeito antes, em outra proposta, com o motivo dele.")
        if antes["instrumentos"]:
            recusas.append(f"O título {tid} tem instrumento de protesto emitido: "
                           "devolvê-lo não tem precedente nesta casa, e o oficial "
                           "decide fora da fila.")
        if antes["pix_esperando"]:
            recusas.append(f"O título {tid} tem o PIX nº {antes['pix_esperando']} sem "
                           "virar pagamento: resolva o PIX antes de devolver.")
        tipos = [tipo for _aid, tipo in t["atos_validos"]]
        if "INTIMACAO" in tipos:
            avisos.append(f"O título {tid} tem intimação válida: a devolução não a "
                          "desfaz, e ela continua na ficha.")
        sustacoes = [tipo for tipo in tipos if tipo in ("SUSTACAO", "REVOGACAO_SUSTACAO")]
        if sustacoes and sustacoes[-1] == "SUSTACAO":
            avisos.append(f"O título {tid} está sustado: confira a ordem antes de "
                          "aprovar.")
        for r in self._outras_entradas(bd, int(tid)):
            avisos.append(f"Mesmo número e mesmo valor: título {r['id']} ({r['situacao']}, "
                          f"protocolo {r['protocolo'] or '—'}). Na duplicidade, o motivo "
                          "diz qual é a primeira entrada.")
        avisos.append("Esta correção não avisa a Central: o título devolvido não entra "
                      "no retorno à CRA nem no XML da CENPROT.")
        return parametros, recusas, avisos

    def _outras_entradas(self, bd, titulo_id: int) -> list[dict]:
        """As outras linhas com o mesmo número e valor: a ajuda de quem decide
        na duplicidade. Só LÊ, e fica fora do «antes»: a situação da outra
        entrada mudar não invalida esta proposta."""
        return bd.ler(
            """SELECT o.id, o.situacao, o.protocolo
                 FROM pt_titulos t JOIN pt_titulos o
                   ON o.numero_titulo = t.numero_titulo
                  AND o.valor_centavos = t.valor_centavos AND o.id <> t.id
                WHERE t.id = %s ORDER BY o.id LIMIT 5""", (titulo_id,))

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        tid = str(parametros["titulo_id"])
        data = parametros["data_ocorrencia"]
        detalhe = {"data_da_ocorrencia": data, "correcao_de_oficio": numero,
                   "motivo": motivo}
        novo = {"titulo_id": int(tid), "tipo": ATO_DA_DEVOLUCAO, "data_ato": data,
                "origem": ORIGEM_DO_ATO, "origem_chave": f"correcao_de_oficio:{numero or 0}",
                "observacao": (f"Correção de ofício {_numero(numero)}: título devolvido, "
                               f"ocorrência de {_data_br(data)} no E-Ofício. {motivo}"),
                "detalhe_json": json.dumps(detalhe, ensure_ascii=False)}
        return {"ato_novo": novo,
                "titulos": _situacao_depois({tid: antes["titulos"][tid]},
                                            mais={tid: [ATO_DA_DEVOLUCAO]})}

    def alvos(self, parametros, antes):
        return [int(parametros["titulo_id"])], [int(parametros["titulo_id"])]

    def resumo(self, parametros, antes, depois):
        tid = str(parametros["titulo_id"])
        return (f"Marcar o título {tid} como DEVOLVIDO ({antes['titulos'][tid]['situacao']} → "
                f"DEVOLVIDO), ocorrência de {_data_br(parametros['data_ocorrencia'])}.")

    def mudancas(self, antes, depois, resultado):
        novo = depois["ato_novo"]
        aid = (resultado or {}).get("ato_novo_id")
        return [{"tabela": "pt_atos", "id": aid, "titulo_id": novo["titulo_id"],
                 "rotulo": "ato novo (DEVOLUCAO)" + (f" {aid}" if aid else ""),
                 "antes": {},
                 "depois": {k: novo[k] for k in ("tipo", "data_ato", "origem",
                                                 "origem_chave", "observacao")}}
                ] + _mudancas_de_situacao(antes, depois)

    def executar(self, bd, parametros, antes, depois, contexto):
        return {"ato_novo_id": _inserir_ato(bd, depois["ato_novo"], contexto),
                "titulos_com_situacao_nova": _trocar_situacoes(bd, antes, depois)}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        novo = depois["ato_novo"]
        r = bd.um("""SELECT titulo_id, tipo, data_ato, origem, cancelado FROM pt_atos
                      WHERE id = %s""", (resultado["ato_novo_id"],))
        problemas = []
        if not r or int(r["titulo_id"]) != novo["titulo_id"] \
                or r["tipo"] != ATO_DA_DEVOLUCAO or str(r["data_ato"]) != novo["data_ato"] \
                or int(r["cancelado"] or 0) != 0:
            problemas.append("o ato da devolução não ficou como o depois dizia")
        return problemas + _conferir_situacoes(bd, depois)


# ------------------------- 5b. o pagamento que a Central registra (Protesto)

#: Quem o ato nasce dizendo que lavrou: o E-Ofício, como os desfechos de
#: 30/10/2026. É o que o tira do XML da CENPROT (`protesto_cenprot_xml.
#: pendentes` só manda o que ESTE sistema lavrou).
ORIGEM_DO_PAGAMENTO_DA_CENTRAL = "EOFICIO"
#: Com um destes válido, o título já tem desfecho: esta proposta não é o caminho.
ATOS_QUE_IMPEDEM_O_PAGAMENTO_DA_CENTRAL = ("PROTESTO", "PAGAMENTO", "DESISTENCIA",
                                           "RETIRADA", "CANCELAMENTO", "DEVOLUCAO")
SITUACOES_DO_PAGAMENTO_DA_CENTRAL = ("APONTADO", "INTIMADO")


class PagamentoConformeACentral(Tipo):
    """Lança o PAGAMENTO que a CRA registra e que o E-Ofício nunca gravou.

    O CASO (09/12/2026): o título 2, apontado em 17/07/2020, ficou APONTADO
    desde a migração. A «Ficha do título» na CRA diz PAGO, com retorno em
    20/07/2020 e repasse ao apresentante; o E-Ofício não tem ocorrência nem
    caixa dele. Em 30/10/2026 o mesmo desfecho se lançava por script direto no
    banco (`desfecho_conforme_cenprot_30_10.py`); desde a decisão de 29/10 a
    escrita é do sistema, pela fila.

    O EFEITO: um ato PAGAMENTO na data da Central, sem selo, livro, folha nem
    caixa (não houve recebimento aqui), com `origem = 'EOFICIO'` e amarrado ao
    arquivo «retornos antes da virada» (`protesto_retorno.
    NOME_DO_INFORMADO_PELO_EOFICIO`) — a CRA já o tem, e ele não pode sair no
    próximo retorno nem no XML da CENPROT. A situação vai a PAGO, e o título
    sai da rotina das custas da CRA. O caminho de volta é tornar o ato sem
    efeito (`PT_ATO_SEM_EFEITO`).

    O MOTIVO CITA A PROVA: onde, na Central, está o pagamento (protocolo, data
    do retorno). A ficha da CRA vai anexada à proposta.
    """

    chave = "PT_PAGAMENTO_CONFORME_A_CENTRAL"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Lançar o pagamento que a CRA registra"
    descricao = ("Título da CRA que ficou APONTADO ou INTIMADO, mas que a CRA dá "
                 "como PAGO no tempo do E-Ofício: lança o PAGAMENTO na data da CRA, "
                 "sem selo nem caixa, já como informado à CRA. O motivo cita onde "
                 "está o pagamento na CRA (protocolo e data do retorno).")
    alvo_tabela = "pt_titulos"
    campos = (
        ("titulo_id", "O título (número do sistema)", "numero",
         "o número do título no sistema (o da ficha), e não o do papel"),
        ("data_pagamento", "A data do pagamento na CRA", "data",
         "a do retorno «Pago» na ficha do título da CRA"),
    )

    def normalizar(self, pedido):
        # O pagamento é do tempo do E-Ofício: depois da virada, vai pela ficha.
        from protesto_roteiro import VIRADA_DO_PROTESTO
        recusas = []
        ids, ruins = _ids(pedido.get("titulo_id"))
        if ruins or len(ids) != 1:
            recusas.append("Informe UM título, pelo número do sistema.")
        data = _data_iso(pedido.get("data_pagamento"))
        if data is None:
            recusas.append("Informe a data do pagamento na CRA.")
        elif data >= VIRADA_DO_PROTESTO:
            recusas.append(
                f"O pagamento de {_data_br(data)} é de depois da virada do Protesto "
                f"({_data_br(VIRADA_DO_PROTESTO)}): ele se lança pela ficha do "
                "título, e não por aqui.")
        return {"titulo_id": ids[0] if len(ids) == 1 else None,
                "data_pagamento": data}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        import protesto_pix as PIX
        import protesto_retorno as PRT
        tid = int(parametros["titulo_id"])
        t = bd.um("SELECT origem FROM pt_titulos WHERE id = %s", (tid,))
        ativo = PIX.ativo_do_titulo(bd, tid)
        virada = bd.valor("SELECT id FROM pt_retornos WHERE nome_arquivo = %s",
                          (PRT.NOME_DO_INFORMADO_PELO_EOFICIO["SDTBFORTP"],))
        return {"titulos": _titulos(bd, [tid], travar=travar),
                "origem": str(t["origem"] or "") if t else None,
                "pix_esperando": int(ativo["id"]) if ativo else None,
                "retorno_da_virada": int(virada) if virada else None}

    def conferir_pedido(self, bd, parametros, antes):
        tid = str(parametros["titulo_id"])
        t = antes["titulos"].get(tid)
        if t is None:
            return parametros, [f"O título {tid} não existe."], []
        recusas, avisos = [], []
        if antes["origem"] != "CRA":
            recusas.append(f"O título {tid} não veio da CRA (origem "
                           f"{antes['origem'] or '—'}): esta correção é só para o "
                           "pagamento que a CRA registra.")
        if t["situacao"] not in SITUACOES_DO_PAGAMENTO_DA_CENTRAL:
            recusas.append(
                f"O título {tid} está {t['situacao']}: só se lança o pagamento da "
                f"Central em título {', '.join(SITUACOES_DO_PAGAMENTO_DA_CENTRAL)}.")
        for aid, tipo in t["atos_validos"]:
            if tipo in ATOS_QUE_IMPEDEM_O_PAGAMENTO_DA_CENTRAL:
                recusas.append(
                    f"O título {tid} já tem {tipo} válido (ato {aid}): o desfecho "
                    "dele já está lançado.")
        if antes["pix_esperando"]:
            recusas.append(f"O título {tid} tem o PIX nº {antes['pix_esperando']} sem "
                           "virar pagamento: resolva o PIX antes.")
        if antes["retorno_da_virada"] is None:
            recusas.append("Não há o registro «retornos antes da virada» do E-Ofício: "
                           "sem ele, o pagamento sairia de novo no próximo retorno "
                           "à CRA.")
        tipos = [tipo for _aid, tipo in t["atos_validos"]]
        sustacoes = [tipo for tipo in tipos if tipo in ("SUSTACAO", "REVOGACAO_SUSTACAO")]
        if sustacoes and sustacoes[-1] == "SUSTACAO":
            avisos.append(f"O título {tid} está sustado: confira a ordem antes de "
                          "aprovar.")
        avisos.append("O pagamento entra sem selo, livro, folha nem caixa: o "
                      "recebimento foi no tempo do E-Ofício. Ele nasce como já "
                      "informado à CRA e fica fora do retorno e do XML da CENPROT.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        tid = str(parametros["titulo_id"])
        data = parametros["data_pagamento"]
        detalhe = {"pagamento_conforme_a_central": True, "central": "CRA",
                   "data_na_central": data, "correcao_de_oficio": numero,
                   "motivo": motivo}
        novo = {"titulo_id": int(tid), "tipo": "PAGAMENTO", "data_ato": data,
                "origem": ORIGEM_DO_PAGAMENTO_DA_CENTRAL,
                "origem_chave": f"correcao_de_oficio:{numero or 0}",
                "observacao": (f"Correção de ofício {_numero(numero)}: pagamento de "
                               f"{_data_br(data)} conforme a CRA, ocorrido no tempo do "
                               f"E-Ofício e que não constava aqui. {motivo}"),
                "detalhe_json": json.dumps(detalhe, ensure_ascii=False)}
        return {"ato_novo": novo, "retorno_id": antes["retorno_da_virada"],
                "titulos": _situacao_depois({tid: antes["titulos"][tid]},
                                            mais={tid: ["PAGAMENTO"]})}

    def alvos(self, parametros, antes):
        return [int(parametros["titulo_id"])], [int(parametros["titulo_id"])]

    def resumo(self, parametros, antes, depois):
        tid = str(parametros["titulo_id"])
        return (f"Lançar no título {tid} o pagamento de "
                f"{_data_br(parametros['data_pagamento'])} que a CRA registra "
                f"({antes['titulos'][tid]['situacao']} → PAGO).")

    def mudancas(self, antes, depois, resultado):
        novo = depois["ato_novo"]
        aid = (resultado or {}).get("ato_novo_id")
        return [{"tabela": "pt_atos", "id": aid, "titulo_id": novo["titulo_id"],
                 "rotulo": "ato novo (PAGAMENTO)" + (f" {aid}" if aid else ""),
                 "antes": {},
                 "depois": {**{k: novo[k] for k in ("tipo", "data_ato", "origem",
                                                    "origem_chave", "observacao")},
                            "retorno_id": depois["retorno_id"]}}
                ] + _mudancas_de_situacao(antes, depois)

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = _inserir_ato(bd, depois["ato_novo"], contexto)
        bd.escrever("UPDATE pt_atos SET retorno_id = %s WHERE id = %s "
                    "AND retorno_id IS NULL", (int(depois["retorno_id"]), aid))
        return {"ato_novo_id": aid,
                "titulos_com_situacao_nova": _trocar_situacoes(bd, antes, depois)}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        novo = depois["ato_novo"]
        r = bd.um("""SELECT titulo_id, tipo, data_ato, origem, cancelado, selo,
                            retorno_id
                       FROM pt_atos WHERE id = %s""", (resultado["ato_novo_id"],))
        problemas = []
        if not r or int(r["titulo_id"]) != novo["titulo_id"] \
                or r["tipo"] != "PAGAMENTO" or str(r["data_ato"]) != novo["data_ato"] \
                or r["origem"] != ORIGEM_DO_PAGAMENTO_DA_CENTRAL \
                or int(r["cancelado"] or 0) != 0 or str(r["selo"] or "").strip():
            problemas.append("o pagamento não ficou como o depois dizia")
        elif int(r["retorno_id"] or 0) != int(depois["retorno_id"]):
            problemas.append("o pagamento não ficou amarrado aos retornos do "
                             "E-Ofício: sairia de novo no próximo retorno à CRA")
        return problemas + _conferir_situacoes(bd, depois)


# -------------------- 5c. o pagamento sem lugar no Livro de Pagamentos (Protesto)

#: A série do Livro de Registro de Pagamentos — a de `protesto.lancar_pagamento`
#: (120 por folha, sem verso: `livro_nucleo`).
SERIE_DO_LIVRO_DE_PAGAMENTOS = "PT_PAGAMENTO"
#: De onde vem o pagamento que ficou sem lugar: o que o E-Ofício gravou e o
#: sistema trouxe. O que se lança aqui (`lancar_pagamento`) já nasce com lugar.
ORIGENS_DO_PAGAMENTO_SEM_LUGAR = ("EOFICIO",)
#: A chave que o ato ganha no `detalhe_json`: o livro a lê e diz, nas
#: ocorrências, quando e por qual correção o lugar foi dado.
CHAVE_DO_LUGAR_TARDIO = "lugar_no_livro"
#: Quantos pagamentos uma proposta leva, no máximo.
LIMITE_DE_PAGAMENTOS_SEM_LUGAR = 50


def _pagamento_sem_lugar(bd, aid: int, *, travar: bool) -> dict | None:
    """O ato como a regra o vê, e o lugar dele no núcleo. Só LÊ (e prende a
    linha do ato, com `travar`)."""
    trava = " FOR UPDATE OF a" if travar else ""
    principal = ("a.ato_principal_id" if bd.tem_coluna("pt_atos", "ato_principal_id")
                 else "NULL")
    a = bd.um(
        f"""SELECT a.id, a.titulo_id, a.tipo, a.data_ato, a.origem, a.cancelado,
                   a.livro_id, a.folha, a.verso, a.numero_ordem, a.rotulo,
                   a.detalhe_json, {principal} AS ato_principal_id, t.protocolo
              FROM pt_atos a LEFT JOIN pt_titulos t ON t.id = a.titulo_id
             WHERE a.id = %s{trava}""", (aid,))
    if a is None:
        return None
    copia_de = None
    if a["ato_principal_id"] is not None:
        valido = bd.valor("SELECT COUNT(*) FROM pt_atos WHERE id = %s "
                          "AND COALESCE(cancelado, 0) = 0", (int(a["ato_principal_id"]),))
        copia_de = int(a["ato_principal_id"]) if int(valido or 0) else None
    lugar = bd.um("SELECT livro_id, rotulo, numero_ordem FROM nu_lugares "
                  "WHERE tabela = 'pt_atos' AND referencia = %s AND inicio = 1", (aid,))
    return {"titulo_id": int(a["titulo_id"]), "protocolo": _txt(a["protocolo"]),
            "tipo": str(a["tipo"] or ""), "data_ato": str(a["data_ato"] or ""),
            "origem": str(a["origem"] or ""), "cancelado": int(a["cancelado"] or 0),
            "livro_id": a["livro_id"], "folha": a["folha"],
            "numero_ordem": a["numero_ordem"], "rotulo": _txt(a["rotulo"]),
            "detalhe_json": str(a["detalhe_json"] or ""), "copia_de": copia_de,
            "lugar": ({"livro_id": int(lugar["livro_id"]), "rotulo": lugar["rotulo"],
                       "numero_ordem": lugar["numero_ordem"]} if lugar else None)}


def _rotulo_do_pagamento(aid: Any, a: dict | None) -> str:
    if not a:
        return f"pagamento {aid}"
    return (f"pagamento {aid} (protocolo {a['protocolo'] or '—'}, "
            f"de {_data_br(a['data_ato'])})")


def _ordem_dos_pagamentos(atos: dict[str, dict]) -> list[str]:
    """Na ordem em que entram no livro: a data do pagamento, e o número do ato
    no desempate. Só calcula."""
    return sorted(atos, key=lambda aid: (_data_iso(str(atos[aid]["data_ato"])[:10]) or "",
                                         int(aid)))


class PagamentoNoLivro(Tipo):
    """Dá número de ordem e folha no Livro de Registro de Pagamentos ao
    pagamento vindo do E-Ofício que ficou sem lugar.

    O CASO (inspeção ordinária da COGEX 0000524, recomendação 5): o
    livro gerado em 16/12/2026 como anexo da petição traz 4 pagamentos do
    E-Ofício, de 15/09 a 13/10/2026 — depois do corte de 10/09/2026 —, sem
    número de ordem nem folha. A conferência do Protesto os aponta todo dia
    (`gestor_protesto`, regra PROTESTO_PAGAMENTO_SEM_LIVRO). Não havia função
    do sistema que os numerasse; desde a decisão de 29/10/2026 a escrita é do
    sistema, pela fila.

    O EFEITO: cada pagamento ganha o próximo lugar livre do livro aberto da
    série PT_PAGAMENTO, pela MESMA reserva de `protesto.lancar_pagamento`
    (`escrituracao.reservar`, 120 por folha, sem verso), na ordem da data do
    pagamento. O número de ordem e a folha só se sabem na execução: entre a
    proposta e a aprovação o balcão continua lançando pagamentos, e a fila
    não segura o livro. O lugar é o de HOJE, depois do último lançado — livro
    não se escreve no meio —, e o ato guarda no `detalhe_json` quando e por
    qual correção o lugar foi dado: o livro o diz nas ocorrências.

    O QUE NÃO MUDA: a data do ato, a situação do título, o selo, o caixa e a
    CRA. Só o lugar.

    O QUE SE RECUSA: o ato que não é PAGAMENTO, o sem efeito, o que não veio
    do E-Ofício, o de antes do corte (é do livro do acervo), o que já tem
    lugar, a cópia no devedor seguinte (o grupo ocupa um lugar só — T049), o
    pagamento lançado conforme a CRA (não houve recebimento aqui), e o livro
    sem folha para todos.

    O MOTIVO CITA A PROVA: o comprovante de cada pagamento (no arquivo do
    Protesto, pasta dos títulos pagos), que vai anexado à proposta.
    """

    chave = "PT_PAGAMENTO_NO_LIVRO"
    atribuicao = ATRIBUICAO_PROTESTO
    rotulo = "Dar lugar no Livro de Pagamentos ao pagamento do E-Ofício"
    descricao = ("Pagamento vindo do E-Ofício, depois do corte, que ficou sem número "
                 "de ordem e folha no Livro de Registro de Pagamentos: ganha o próximo "
                 "lugar livre do livro aberto, na ordem da data do pagamento. Não muda "
                 "a data, a situação, o selo nem o caixa. O motivo cita o comprovante "
                 "de cada pagamento, que vai anexado.")
    alvo_tabela = "pt_atos"
    campos = (
        ("ato_ids", "Os pagamentos (número do ato no sistema)", "ids",
         "os números dos atos PAGAMENTO, separados por vírgula — os que a "
         "conferência do Protesto aponta em «pagamentos sem lugar no Livro de "
         "Pagamentos» (PT_PAGTO_LIVRO:<número>)"),
    )

    def normalizar(self, pedido):
        ids, ruins = _ids(pedido.get("ato_ids"))
        recusas = []
        if ruins:
            recusas.append("Não são números de ato: " + ", ".join(ruins) + ".")
        if not ids:
            recusas.append("Informe pelo menos um pagamento, pelo número do ato.")
        elif len(ids) > LIMITE_DE_PAGAMENTOS_SEM_LUGAR:
            recusas.append(f"São {len(ids)} pagamentos: o limite é "
                           f"{LIMITE_DE_PAGAMENTOS_SEM_LUGAR} por proposta.")
        return {"ato_ids": ids}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        import escrituracao as ESC
        atos = {str(aid): _pagamento_sem_lugar(bd, int(aid), travar=travar)
                for aid in parametros["ato_ids"]}
        livro = ESC.livro_da_vez(bd, SERIE_DO_LIVRO_DE_PAGAMENTOS)
        return {"atos": atos,
                "livro": ({"id": int(livro["id"]), "numero": str(livro["numero"])}
                          if livro else None)}

    def conferir_pedido(self, bd, parametros, antes):
        import escrituracao as ESC
        from gestor_conferencia import IMPLANTACAO
        recusas, avisos = [], []
        for aid in parametros["ato_ids"]:
            a = antes["atos"][str(aid)]
            if a is None:
                recusas.append(f"O ato {aid} não existe.")
                continue
            rot = _rotulo_do_pagamento(aid, a)
            if a["tipo"] != "PAGAMENTO":
                recusas.append(f"O ato {aid} é {a['tipo']}, e não PAGAMENTO: só o "
                               "pagamento vai ao Livro de Registro de Pagamentos.")
                continue
            if a["cancelado"]:
                recusas.append(f"O {rot} está sem efeito: não ocupa lugar no livro.")
            if a["origem"] not in ORIGENS_DO_PAGAMENTO_SEM_LUGAR:
                recusas.append(
                    f"O {rot} é de origem {a['origem'] or '—'}: esta correção é só "
                    "para o pagamento vindo do E-Ofício. O que se lança no sistema "
                    "já nasce com o lugar.")
            dia = _data_iso(a["data_ato"][:10])
            if dia is None:
                recusas.append(f"A data do {rot} não se lê: confira o ato antes de "
                               "propor.")
            elif dia < IMPLANTACAO:
                recusas.append(
                    f"O {rot} é de antes do corte ({_data_br(IMPLANTACAO)}): ele é do "
                    "livro do acervo, e não do livro aberto.")
            if a["livro_id"] or a["folha"] or a["numero_ordem"] or a["lugar"]:
                onde = a["lugar"] or {}
                recusas.append(
                    f"O {rot} já tem lugar no livro (folha "
                    f"{onde.get('rotulo') or a['rotulo'] or a['folha'] or '—'}, nº "
                    f"{onde.get('numero_ordem') or a['numero_ordem'] or '—'}): um ato "
                    "tem um lugar e não dois.")
            if a["copia_de"]:
                recusas.append(
                    f"O {rot} é a cópia do pagamento {a['copia_de']} no devedor "
                    "seguinte: o grupo ocupa um lugar só, o do pagamento do "
                    "principal — proponha aquele.")
            if _ler_json(a["detalhe_json"], {}).get("pagamento_conforme_a_central"):
                recusas.append(
                    f"O {rot} foi lançado conforme a CRA, sem recebimento aqui "
                    "(PT_PAGAMENTO_CONFORME_A_CENTRAL): não vai ao livro de quem "
                    "recebeu.")
        livro = antes["livro"]
        if livro is None:
            recusas.append("Não há Livro de Registro de Pagamentos aberto: abra-o "
                           "pela tela dos livros antes de propor.")
        elif not recusas:
            vivo = ESC.livro_da_vez(bd, SERIE_DO_LIVRO_DE_PAGAMENTOS)
            livres = _lugares_livres(bd, vivo)
            if livres < len(parametros["ato_ids"]):
                recusas.append(
                    f"O Livro nº {livro['numero']} de Registro de Pagamentos tem "
                    f"{livres} lugar(es) livre(s), e são {len(parametros['ato_ids'])} "
                    "pagamentos: encerre-o e abra o seguinte pela tela dos livros, "
                    "e proponha de novo.")
        if not recusas:
            avisos.append(
                f"Cada pagamento entra no próximo lugar livre do Livro nº "
                f"{livro['numero']} de Registro de Pagamentos, na ordem da data do "
                "pagamento, depois do último já lançado: o número de ordem e a folha "
                "saem na aprovação. A data do ato, a situação do título, o selo e o "
                "caixa não mudam.")
            avisos.append("O livro dirá, nas ocorrências de cada um, que o lugar foi "
                          "dado depois, por esta correção de ofício.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"serie": SERIE_DO_LIVRO_DE_PAGAMENTOS,
                "livro_id": antes["livro"]["id"],
                "livro_numero": antes["livro"]["numero"],
                "ordem": [int(aid) for aid in _ordem_dos_pagamentos(antes["atos"])],
                CHAVE_DO_LUGAR_TARDIO: {"correcao_de_oficio": numero}}

    def alvos(self, parametros, antes):
        ids = [int(aid) for aid in _ordem_dos_pagamentos(antes["atos"])]
        titulos = sorted({int(antes["atos"][str(aid)]["titulo_id"]) for aid in ids})
        return ids, titulos

    def resumo(self, parametros, antes, depois):
        n = len(depois["ordem"])
        protocolos = ", ".join(antes["atos"][str(aid)]["protocolo"] or "—"
                               for aid in depois["ordem"])
        return (f"Dar número de ordem e folha no Livro nº {depois['livro_numero']} de "
                f"Registro de Pagamentos a {n} pagamento{'s' if n != 1 else ''} do "
                f"E-Ofício que ficou{'aram' if n != 1 else ''} sem lugar "
                f"(ato{'s' if n != 1 else ''} "
                f"{', '.join(str(a) for a in depois['ordem'])}; "
                f"protocolo{'s' if n != 1 else ''} {protocolos}).")

    def mudancas(self, antes, depois, resultado):
        feitos = {str(x["ato_id"]): x for x in (resultado or {}).get("lugares", [])}
        saida = []
        for aid in depois["ordem"]:
            a = antes["atos"][str(aid)]
            f = feitos.get(str(aid))
            if f:
                fica = {"livro_id": f["livro_id"], "folha": f["folha"],
                        "numero_ordem": f["numero_ordem"], "rotulo": f["rotulo"]}
            else:
                fica = {"livro": f"Livro nº {depois['livro_numero']} de Registro de "
                                 "Pagamentos",
                        "lugar": "o próximo livre, na aprovação"}
            saida.append({"tabela": "pt_atos", "id": int(aid),
                          "titulo_id": a["titulo_id"],
                          "rotulo": _rotulo_do_pagamento(aid, a),
                          "antes": {"livro_id": a["livro_id"], "folha": a["folha"],
                                    "numero_ordem": a["numero_ordem"]},
                          "depois": fica})
        return saida

    def executar(self, bd, parametros, antes, depois, contexto):
        import escrituracao as ESC
        from livro_nucleo import LivroError
        lugares = []
        dia = str(contexto["agora"])[:10]
        for aid in depois["ordem"]:
            livro = ESC.livro_da_vez(bd, SERIE_DO_LIVRO_DE_PAGAMENTOS)
            if livro is None or int(livro["id"]) != int(depois["livro_id"]):
                raise _Falha(f"o Livro nº {depois['livro_numero']} de Registro de "
                             "Pagamentos deixou de ser o livro aberto — nada foi "
                             "gravado")
            if _lugares_livres(bd, livro) < 1:
                raise _Falha(f"o Livro nº {depois['livro_numero']} de Registro de "
                             "Pagamentos acabou no meio da execução — nada foi "
                             "gravado; encerre-o, abra o seguinte e proponha de novo")
            try:
                # O livro nunca se abre nem se encerra daqui: os dois só com a
                # folga conferida acima, e a falta dela é falha, e não livro novo.
                lugar = ESC.reservar(bd, SERIE_DO_LIVRO_DE_PAGAMENTOS, "pt_atos",
                                     int(aid), sv={}, agora=contexto["agora"],
                                     data_extenso=_data_br(dia), paginas=1,
                                     usuario=contexto["quem"], abrir_se_faltar=False)
            except LivroError as erro:
                raise _Falha(f"o livro recusou o lugar do pagamento {aid}: {erro}") \
                    from erro
            detalhe = _ler_json(antes["atos"][str(aid)]["detalhe_json"], {})
            detalhe[CHAVE_DO_LUGAR_TARDIO] = {
                "correcao_de_oficio": int(contexto["numero"]), "em": dia}
            feito = bd.escrever(
                """UPDATE pt_atos SET livro_id = %s, folha = %s, verso = %s,
                          numero_ordem = %s, rotulo = %s, detalhe_json = %s
                    WHERE id = %s AND livro_id IS NULL AND folha IS NULL
                      AND numero_ordem IS NULL AND COALESCE(cancelado, 0) = 0
                RETURNING id""",
                (lugar["livro_id"], lugar["folha"], int(lugar["verso"]),
                 lugar["numero_ordem"], lugar["rotulo"],
                 json.dumps(detalhe, ensure_ascii=False), int(aid)))
            if not feito:
                raise _Falha(f"o pagamento {aid} mudou no meio da execução — nada "
                             "foi gravado")
            lugares.append({"ato_id": int(aid), "livro_id": lugar["livro_id"],
                            "livro_numero": str(lugar["livro_numero"]),
                            "folha": lugar["folha"], "rotulo": lugar["rotulo"],
                            "numero_ordem": lugar["numero_ordem"]})
        return {"lugares": lugares}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        problemas = []
        anterior = 0
        for f in resultado["lugares"]:
            aid = int(f["ato_id"])
            agora = _pagamento_sem_lugar(bd, aid, travar=False)
            if agora is None:
                problemas.append(f"o pagamento {aid} sumiu")
                continue
            lugar = agora["lugar"] or {}
            if int(agora["livro_id"] or 0) != int(depois["livro_id"]) \
                    or agora["numero_ordem"] != f["numero_ordem"] \
                    or agora["rotulo"] != f["rotulo"] \
                    or lugar.get("livro_id") != int(depois["livro_id"]) \
                    or lugar.get("numero_ordem") != f["numero_ordem"]:
                problemas.append(f"o pagamento {aid} não ficou no lugar que o livro "
                                 "reservou")
            if int(f["numero_ordem"] or 0) <= anterior:
                problemas.append(f"o pagamento {aid} ficou fora da ordem da data")
            anterior = int(f["numero_ordem"] or 0)
            antigo = antes["atos"][str(aid)]
            for chave in ("titulo_id", "tipo", "data_ato", "origem", "cancelado"):
                if agora[chave] != antigo[chave]:
                    problemas.append(f"o pagamento {aid} mudou em {chave} — só o "
                                     "lugar mudaria")
            marca = _ler_json(agora["detalhe_json"], {}).get(CHAVE_DO_LUGAR_TARDIO)
            if not marca or marca.get("correcao_de_oficio") is None:
                problemas.append(f"o pagamento {aid} ficou sem a marca do lugar "
                                 "tardio: o livro não diria de onde veio o lugar")
        if len(resultado["lugares"]) != len(depois["ordem"]):
            problemas.append("nem todos os pagamentos ganharam lugar")
        return problemas


def _lugares_livres(bd, livro: dict | None) -> int:
    """Quantos lugares o livro aberto ainda tem, contadas as faces
    inutilizadas. Só LÊ. É a conta de `escrituracao._proxima_posicao` para a
    série de vários por face: daqui o livro não se encerra nem se abre."""
    import escrituracao as ESC
    if not livro:
        return 0
    s = ESC.serie_de(SERIE_DO_LIVRO_DE_PAGAMENTOS)
    inicio = int(livro["folha_inicial"] or 1)
    faces = [(f, v) for f in range(inicio, ESC.ultima_folha(livro) + 1)
             for v in ((0, 1) if s.usa_verso else (0,))]
    inutilizadas = {(int(r["folha"]), int(r["verso"])) for r in bd.ler(
        "SELECT folha, verso FROM nu_inutilizacoes WHERE livro_id = %s",
        (int(livro["id"]),))}
    piso = max(inicio, int(livro["folha_atual"] or inicio))
    usados = {(int(r["folha"]), int(r["verso"])): int(r["n"]) for r in bd.ler(
        """SELECT folha, verso, COUNT(*) AS n FROM nu_lugares
            WHERE livro_id = %s GROUP BY folha, verso""", (int(livro["id"]),))}
    return sum(s.por_face - usados.get(face, 0) for face in faces
               if face[0] >= piso and face not in inutilizadas
               and usados.get(face, 0) < s.por_face)


# ------------------------------- 6. o registro repetido do acervo (RTD/PJ)

#: As situações de `rg_registros` (ATIVO | CANCELADO).
REGISTRO_ATIVO = "ATIVO"
REGISTRO_CANCELADO = "CANCELADO"
#: `rg_registros.atribuicao`: 3 é o RCPJ, 4 o RTD.
NOME_DO_REGISTRO = {3: "RCPJ", 4: "RTD"}
#: O que prende a ficha a outra coisa da casa: com qualquer um deles, a ficha
#: não é uma cópia solta, e quem decide é o oficial fora da fila. (tabela,
#: frase). Só tabela que tem `registro_id` para `rg_registros`.
VINCULOS_DO_REGISTRO: tuple[tuple[str, str], ...] = (
    ("rg_titulos", "título do Livro de Protocolo"),
    ("rg_bens", "bem do indicador real"),
    ("rg_doi", "DOI"),
    ("rg_fiduciarias", "alienação fiduciária"),
    ("rg_notificacoes", "notificação"),
    ("rg_livros_contabeis", "livro contábil"),
)


def _volume(valor: Any) -> str | None:
    """«07» e «7» são o mesmo volume, como em `rg_registro.volume_canonico`.
    Sem dígito, o texto como está. Só calcula."""
    digitos = "".join(c for c in str(valor or "") if c.isdigit())
    return str(int(digitos)) if digitos else _txt(valor)


def _impressao(texto: Any) -> str | None:
    """Uma impressão curta do teor: o «antes» não carrega o teor inteiro, mas
    a aprovação percebe se ele mudou. Só calcula."""
    import hashlib
    limpo = _txt(texto)
    return hashlib.sha256(limpo.encode("utf-8")).hexdigest()[:16] if limpo else None


def _contar(bd, sql: str, args: tuple) -> int:
    return int(bd.valor(sql, args) or 0)


def _ficha_do_registro(bd, registro_id: int, *, travar: bool) -> dict | None:
    """A ficha como o «antes» a vê: o registro, os atos dele e o que o prende.
    Só LÊ (e prende a linha do registro, com `travar`)."""
    from pt_schema import normalizar_nome
    trava = " FOR UPDATE" if travar else ""
    r = bd.um(f"""SELECT id, atribuicao, serie, volume, numero, situacao, origem,
                         origem_chave, requerente_nome, natureza, teor,
                         duplicata_de, duplicata_motivo
                    FROM rg_registros WHERE id = %s{trava}""", (int(registro_id),))
    if r is None:
        return None
    atos = [{"id": int(a["id"]), "tipo": str(a["tipo"] or ""),
             "folha": a["folha"], "data_ato": str(a["data_ato"] or ""),
             "selo": _txt(a["selo"]), "selos_antigos": _txt(a["selos_antigos"]),
             "protocolo_id": a["protocolo_id"], "lancamento_id": a["lancamento_id"]}
            for a in bd.ler("""SELECT id, tipo, folha, data_ato, selo, selos_antigos,
                                      protocolo_id, lancamento_id
                                 FROM rg_atos WHERE registro_id = %s ORDER BY id""",
                            (int(registro_id),))]
    rid = int(r["id"])
    anexos = 0
    if bd.tem_tabela("attachments"):
        anexos = _contar(bd, "SELECT count(*) FROM attachments WHERE entity_type = %s "
                             "AND entity_id = %s", ("RG_REGISTRO", rid))
        for a in atos:
            anexos += _contar(bd, "SELECT count(*) FROM attachments WHERE entity_type = %s "
                                  "AND entity_id = %s", ("RG_ATO", a["id"]))
    certidoes = 0
    if bd.tem_tabela("at_certidoes"):
        certidoes = _contar(bd, "SELECT count(*) FROM at_certidoes WHERE tabela = %s "
                                "AND registro_id = %s", ("rg_registros", rid))
    vinculos: dict[str, list[int]] = {}
    for tabela, _frase in VINCULOS_DO_REGISTRO:      # o nome sai da constante
        if bd.tem_tabela(tabela) and bd.tem_coluna(tabela, "registro_id"):
            ids = [int(x["id"]) for x in bd.ler(
                f"SELECT id FROM {tabela} WHERE registro_id = %s ORDER BY id", (rid,))]
            if ids:
                vinculos[tabela] = ids
    requerente = normalizar_nome(r["requerente_nome"]) or ""
    partes = [str(p["nome_norm"] or "") for p in bd.ler(
        """SELECT nome_norm FROM rg_partes
            WHERE registro_id = %s AND retirada_em IS NULL ORDER BY id""", (rid,))]
    return {"atribuicao": int(r["atribuicao"]), "serie": str(r["serie"] or ""),
            "volume": _txt(r["volume"]), "numero": r["numero"],
            "situacao": str(r["situacao"] or ""), "origem": r["origem"],
            "origem_chave": r["origem_chave"],
            "requerente_nome": _txt(r["requerente_nome"]),
            "natureza": _txt(r["natureza"]), "teor": _impressao(r["teor"]),
            "duplicata_de": r["duplicata_de"],
            "duplicata_motivo": r["duplicata_motivo"],
            "atos": atos, "anexos": anexos, "certidoes": certidoes,
            "vinculos": vinculos,
            "partes_alem_do_requerente": sum(1 for p in partes if p != requerente)}


def _o_registro(ficha: dict) -> dict | None:
    """O ato de REGISTRO da ficha: o primeiro. Só calcula."""
    return next((a for a in ficha["atos"] if a["tipo"] == "REGISTRO"), None)


def _rotulo_da_ficha(rid: Any, ficha: dict | None) -> str:
    if not ficha:
        return f"ficha {rid}"
    vol = f", vol. {ficha['volume']}" if ficha.get("volume") else ""
    return (f"ficha {rid} ({NOME_DO_REGISTRO.get(ficha['atribuicao'], '?')} "
            f"{ficha['serie']}{vol}, nº {ficha['numero'] or '—'})")


def _registro_id(valor: Any, rotulo: str, recusas: list[str]) -> int | None:
    ids, ruins = _ids(valor)
    if ruins or len(ids) != 1:
        recusas.append(f"Informe {rotulo}, pelo número do sistema (o da ficha "
                       "/rcpj-rtd/N).")
        return None
    return ids[0]


class RegistroRepetidoDoAcervo(Tipo):
    """Tira a cópia de um registro do RTD/PJ que veio duas vezes do acervo.

    O CASO (T021, 26/11/2026): o E-Ofício gravou a mesma linha duas vezes (a
    folha escrita com e sem o zero na frente), e a carga trouxe as duas. As
    duas fichas são iguais: mesma série, volume, número, folha e data do ato,
    e nenhuma tem selo, custas ou anexo.

    O EFEITO: a cópia passa a CANCELADO por «duplicidade do acervo», com
    `duplicata_de` apontando a ficha que fica. NÃO LAVRA ATO, não gasta selo e
    não lança custas: não houve ato a cancelar, houve uma linha a mais. Nada se
    apaga. A ficha cancelada sai dos livros, dos índices e das buscas da
    certidão (`rg_registro.sem_duplicata`), e o alerta do gestor só conta o
    ATIVO. O caminho de volta é o tipo inverso, `RG_REGISTRO_REPETIDO_DESFEITO`.

    QUAL FICA É DECISÃO DO OFICIAL, à vista do livro. A pré-condição só
    garante que as duas são a mesma linha e que a que sai está solta: sem
    selo, sem anexo, sem certidão, sem protocolo nem título, sem parte além do
    requerente, e com um ato só, o de registro.
    """

    chave = "RG_REGISTRO_REPETIDO"
    atribuicao = ATRIBUICAO_RTDPJ
    rotulo = "Registro de acervo repetido (RTD/PJ): cancelar a cópia"
    descricao = ("A mesma linha do sistema antigo veio duas vezes. A cópia fica "
                 "CANCELADO por duplicidade do acervo, sem ato novo, selo ou custas, "
                 "e sai dos livros e dos índices. Nada é apagado.")
    alvo_tabela = "rg_registros"
    campos = (
        ("registro_que_fica", "A ficha que FICA (número do sistema)", "numero",
         "o número da ficha /rcpj-rtd/N que corresponde ao livro, conferido pelo oficial"),
        ("registro_que_sai", "A ficha repetida, que SAI (número do sistema)", "numero",
         "a cópia: fica CANCELADO e guardada, fora dos livros e dos índices"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        fica = _registro_id(pedido.get("registro_que_fica"), "a ficha que fica", recusas)
        sai = _registro_id(pedido.get("registro_que_sai"), "a ficha que sai", recusas)
        if fica and sai and fica == sai:
            recusas.append("A ficha que fica e a que sai são a mesma.")
        return {"registro_que_fica": fica, "registro_que_sai": sai}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        # AS DUAS LINHAS PRESAS NA ORDEM DO NÚMERO, como as do Protesto: duas
        # aprovações cruzadas não se esperam uma à outra.
        ids = sorted({int(parametros["registro_que_fica"]), int(parametros["registro_que_sai"])})
        fichas = {str(i): _ficha_do_registro(bd, i, travar=travar) for i in ids}
        return {"registros": fichas}

    def conferir_pedido(self, bd, parametros, antes):
        recusas: list[str] = []
        avisos: list[str] = []
        fica_id, sai_id = str(parametros["registro_que_fica"]), str(parametros["registro_que_sai"])
        fica, sai = antes["registros"].get(fica_id), antes["registros"].get(sai_id)
        for rid, f in ((fica_id, fica), (sai_id, sai)):
            if f is None:
                recusas.append(f"A ficha {rid} não existe.")
        if recusas:
            return parametros, recusas, avisos
        for rid, f in ((fica_id, fica), (sai_id, sai)):
            if f["duplicata_de"]:
                recusas.append(f"A ficha {rid} já está cancelada por duplicidade do "
                               f"acervo (a que vale é a {f['duplicata_de']}).")
            elif f["situacao"] != REGISTRO_ATIVO:
                recusas.append(f"A ficha {rid} está {f['situacao']}: esta correção só "
                               "trata duas fichas ATIVAS.")
        # A MESMA LINHA: série, volume, número, folha e data do ato de registro.
        iguais = [("atribuição", fica["atribuicao"], sai["atribuicao"]),
                  ("série", fica["serie"], sai["serie"]),
                  ("volume", _volume(fica["volume"]), _volume(sai["volume"])),
                  ("número", fica["numero"], sai["numero"])]
        reg_fica, reg_sai = _o_registro(fica), _o_registro(sai)
        if reg_fica is None or reg_sai is None:
            sem = [rid for rid, a in ((fica_id, reg_fica), (sai_id, reg_sai)) if a is None]
            recusas.append(f"Sem ato de registro na ficha {', '.join(sem)}: não há "
                           "folha nem data para conferir que são a mesma linha.")
        else:
            iguais += [("folha", reg_fica["folha"], reg_sai["folha"]),
                       ("data do ato de registro", reg_fica["data_ato"][:10],
                        reg_sai["data_ato"][:10])]
        if fica["numero"] is None:
            recusas.append(f"A ficha {fica_id} não tem número de registro.")
        diferentes = [f"{nome} ({a or '—'} × {b or '—'})" for nome, a, b in iguais if a != b]
        if diferentes:
            recusas.append("As duas fichas não são a mesma linha do livro — diferem em: "
                           + "; ".join(diferentes) + ". Esta correção é só para a "
                           "cópia idêntica.")
        # A QUE SAI TEM DE ESTAR SOLTA.
        outros = [f"{a['tipo']} {a['id']}" for a in sai["atos"] if a["tipo"] != "REGISTRO"]
        if outros or len(sai["atos"]) > 1:
            recusas.append(f"A ficha {sai_id} tem mais que o ato de registro "
                           f"({', '.join(outros) or 'dois registros'}): não é uma cópia "
                           "solta, e o oficial decide fora da fila.")
        selos = [a["selo"] or a["selos_antigos"] for a in sai["atos"]
                 if a["selo"] or a["selos_antigos"]]
        if selos:
            recusas.append(f"A ficha {sai_id} tem selo ({', '.join(selos)}): a cópia "
                           "não pode ter selo.")
        protocolos = [str(a["id"]) for a in sai["atos"]
                      if a["protocolo_id"] or a["lancamento_id"]]
        if protocolos:
            recusas.append(f"A ficha {sai_id} tem ato amarrado a protocolo ou a custas "
                           f"(ato {', '.join(protocolos)}).")
        if sai["anexos"]:
            recusas.append(f"A ficha {sai_id} tem {sai['anexos']} anexo(s).")
        if sai["certidoes"]:
            recusas.append(f"A ficha {sai_id} tem {sai['certidoes']} certidão(ões) "
                           "emitida(s).")
        frases = dict(VINCULOS_DO_REGISTRO)
        for tabela, ids in sorted(sai["vinculos"].items()):
            recusas.append(f"A ficha {sai_id} está amarrada a {frases[tabela]} "
                           f"({tabela} {', '.join(str(i) for i in ids)}).")
        if sai["partes_alem_do_requerente"]:
            recusas.append(f"A ficha {sai_id} tem {sai['partes_alem_do_requerente']} "
                           "parte(s) além do requerente.")
        if not recusas:
            for nome, onde in (("requerente_nome", "no requerente"),
                               ("natureza", "na natureza"), ("teor", "no teor")):
                if fica[nome] != sai[nome]:
                    avisos.append(f"As duas fichas diferem {onde}: confira à vista do "
                                  "livro antes de aprovar.")
            if int(sai_id) < int(fica_id):
                avisos.append(f"A ficha que sai ({sai_id}) é a mais antiga das duas: a "
                              "carga das partes manda as partes para a mais antiga. "
                              "Confira à vista do livro qual fica.")
            avisos.append("Não lavra ato, não gasta selo e não lança custas. Não avisa "
                          "a Central ONRTDPJ. A ficha que sai fica guardada e se abre "
                          "pelo número; o caminho de volta é o tipo «devolver a ficha "
                          "repetida a ATIVO».")
        return parametros, recusas, avisos

    def _motivo_na_ficha(self, motivo, numero, fica):
        import rg_registro as RG
        return (f"CANCELADO POR {RG.MOTIVO_DA_DUPLICATA.upper()} — a ficha que vale é a "
                f"{fica}. Correção de ofício {_numero(numero)}, aprovada pelo oficial: "
                f"{motivo}")

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        fica, sai = int(parametros["registro_que_fica"]), int(parametros["registro_que_sai"])
        return {"registros": {str(sai): {
            "situacao": REGISTRO_CANCELADO, "duplicata_de": fica,
            "duplicata_motivo": self._motivo_na_ficha(motivo, numero, fica)}}}

    def alvos(self, parametros, antes):
        # sem título do Protesto: `titulo_ids` é dos títulos de `pt_titulos`
        return [int(parametros["registro_que_sai"])], []

    def resumo(self, parametros, antes, depois):
        fica, sai = str(parametros["registro_que_fica"]), str(parametros["registro_que_sai"])
        return (f"Cancelar por duplicidade do acervo a "
                f"{_rotulo_da_ficha(sai, antes['registros'].get(sai))}, cópia da "
                f"ficha {fica}, que fica. Sem ato, selo ou custas.")

    def mudancas(self, antes, depois, resultado):
        linhas = []
        for rid, d in sorted(depois["registros"].items(), key=lambda x: int(x[0])):
            f = antes["registros"].get(rid) or {}
            linhas.append({"tabela": "rg_registros", "id": int(rid), "titulo_id": None,
                           "registro_id": int(rid), "rotulo": _rotulo_da_ficha(rid, f),
                           "antes": {k: f.get(k) for k in d}, "depois": dict(d)})
        return linhas

    def executar(self, bd, parametros, antes, depois, contexto):
        for rid, d in sorted(depois["registros"].items(), key=lambda x: int(x[0])):
            feito = bd.escrever(
                """UPDATE rg_registros
                      SET situacao = %s, duplicata_de = %s, duplicata_motivo = %s
                    WHERE id = %s AND situacao = %s AND duplicata_de IS NULL
                RETURNING id""",
                (d["situacao"], int(d["duplicata_de"]), d["duplicata_motivo"],
                 int(rid), REGISTRO_ATIVO))
            if not feito:
                raise _Falha(f"a ficha {rid} já não estava ATIVA na execução — nada "
                             "foi gravado")
        return {"fichas_canceladas_por_duplicidade": sorted(
            int(r) for r in depois["registros"])}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        problemas = []
        for rid, d in depois["registros"].items():
            r = bd.um("""SELECT situacao, duplicata_de, duplicata_motivo FROM rg_registros
                          WHERE id = %s""", (int(rid),))
            if not r or r["situacao"] != d["situacao"] \
                    or int(r["duplicata_de"] or 0) != int(d["duplicata_de"]) \
                    or r["duplicata_motivo"] != d["duplicata_motivo"]:
                problemas.append(f"a ficha {rid} não ficou cancelada por duplicidade")
            novos = _contar(bd, "SELECT count(*) FROM rg_atos WHERE registro_id = %s",
                            (int(rid),))
            if novos != len((antes["registros"].get(rid) or {}).get("atos") or []):
                problemas.append(f"a ficha {rid} ganhou ato — esta correção não lavra")
        fica = int(parametros["registro_que_fica"])
        situacao = bd.valor("SELECT situacao FROM rg_registros WHERE id = %s", (fica,))
        if situacao != REGISTRO_ATIVO:
            problemas.append(f"a ficha {fica}, que fica, está {situacao}")
        return problemas


class RegistroRepetidoDesfeito(Tipo):
    """O caminho de volta do `RG_REGISTRO_REPETIDO`: devolve a ficha que saiu
    por duplicidade do acervo a ATIVO, e limpa `duplicata_de` e o motivo.

    Só alcança a ficha cancelada POR DUPLICIDADE (com `duplicata_de`): o
    registro cancelado por ato tem o ato de cancelamento no livro, e voltar
    atrás dele não é correção de ofício. O «antes» guarda o motivo e a ficha
    que valia, e a auditoria os grava. Volta também o alerta do gestor, se as
    duas fichas ainda forem a mesma linha.
    """

    chave = "RG_REGISTRO_REPETIDO_DESFEITO"
    atribuicao = ATRIBUICAO_RTDPJ
    rotulo = "Registro de acervo repetido (RTD/PJ): devolver a ficha repetida a ATIVO"
    descricao = ("Desfaz o «cancelar a cópia»: a ficha volta a ATIVO, aos livros e aos "
                 "índices. Só para a ficha cancelada por duplicidade do acervo.")
    alvo_tabela = "rg_registros"
    campos = (
        ("registro_id", "A ficha cancelada por duplicidade (número do sistema)", "numero",
         "o número da ficha /rcpj-rtd/N que a correção tirou"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        rid = _registro_id(pedido.get("registro_id"), "a ficha", recusas)
        return {"registro_id": rid}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        rid = int(parametros["registro_id"])
        return {"registros": {str(rid): _ficha_do_registro(bd, rid, travar=travar)}}

    def conferir_pedido(self, bd, parametros, antes):
        rid = str(parametros["registro_id"])
        f = antes["registros"].get(rid)
        if f is None:
            return parametros, [f"A ficha {rid} não existe."], []
        recusas, avisos = [], []
        if not f["duplicata_de"]:
            recusas.append(f"A ficha {rid} não foi cancelada por duplicidade do acervo "
                           f"(está {f['situacao']}): este tipo só desfaz o «cancelar a "
                           "cópia».")
        elif f["situacao"] != REGISTRO_CANCELADO:
            recusas.append(f"A ficha {rid} está {f['situacao']}, e não CANCELADO.")
        cancelamentos = [str(a["id"]) for a in f["atos"] if a["tipo"] == "CANCELAMENTO"]
        if cancelamentos:
            recusas.append(f"A ficha {rid} tem ato de cancelamento ({', '.join(cancelamentos)}):"
                           " o cancelamento por ato não se desfaz por esta fila.")
        if not recusas:
            avisos.append(f"A ficha {rid} volta aos livros, aos índices e às buscas da "
                          f"certidão, ao lado da ficha {f['duplicata_de']}. Se as duas "
                          "ainda são a mesma linha, o alerta do registro repetido volta.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"registros": {str(parametros["registro_id"]): {
            "situacao": REGISTRO_ATIVO, "duplicata_de": None, "duplicata_motivo": None}}}

    def alvos(self, parametros, antes):
        return [int(parametros["registro_id"])], []

    def resumo(self, parametros, antes, depois):
        rid = str(parametros["registro_id"])
        f = antes["registros"].get(rid) or {}
        return (f"Devolver a {_rotulo_da_ficha(rid, f)} a ATIVO (estava cancelada por "
                f"duplicidade do acervo, cópia da ficha {f.get('duplicata_de') or '?'}).")

    def mudancas(self, antes, depois, resultado):
        return RegistroRepetidoDoAcervo.mudancas(self, antes, depois, resultado)

    def executar(self, bd, parametros, antes, depois, contexto):
        rid = int(parametros["registro_id"])
        era = antes["registros"][str(rid)]
        feito = bd.escrever(
            """UPDATE rg_registros
                  SET situacao = %s, duplicata_de = NULL, duplicata_motivo = NULL
                WHERE id = %s AND situacao = %s AND duplicata_de = %s
            RETURNING id""",
            (REGISTRO_ATIVO, rid, REGISTRO_CANCELADO, int(era["duplicata_de"])))
        if not feito:
            raise _Falha(f"a ficha {rid} mudou no meio da execução — nada foi gravado")
        return {"fichas_devolvidas_a_ativo": [rid]}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        rid = int(parametros["registro_id"])
        r = bd.um("SELECT situacao, duplicata_de, duplicata_motivo FROM rg_registros "
                  "WHERE id = %s", (rid,))
        if not r or r["situacao"] != REGISTRO_ATIVO or r["duplicata_de"] is not None \
                or r["duplicata_motivo"] is not None:
            return [f"a ficha {rid} não voltou a ATIVO"]
        return []


# --------------------- 7. o termo cancelado no livro de papel (RCPN)

#: De onde vem o termo do acervo. O que esta casa lavrou (MANUAL) fica de
#: fora: o cancelamento dele tem selo, SIRC e averbação, e não é desta fila.
ORIGENS_DO_ACERVO_RCPN = ("EOFICIO", "ARQUIVO", "IMPORTACAO")
#: O que prende o assento a outra coisa da casa. (tabela, coluna, frase).
VINCULOS_DO_ASSENTO: tuple[tuple[str, str, str], ...] = (
    ("rc_certidoes", "assento_id", "certidão"),
    ("rc_certidoes_eletronicas", "assento_id", "certidão eletrônica"),
    ("rc_pedidos", "assento_id", "pedido de certidão"),
    ("rc_requerimentos_inteiro_teor", "assento_id", "requerimento de inteiro teor"),
    ("rc_anotacoes", "assento_id", "anotação que ele manda fazer"),
    ("rc_anotacoes", "assento_alvo_id", "anotação a fazer nele"),
    ("rc_crc_lote_assentos", "assento_id", "envio à CRC"),
    ("rc_funai", "assento_id", "comunicação à FUNAI"),
    ("rc_termos_paternidade", "assento_id", "termo de paternidade"),
    ("rc_fundamento_paternidade", "assento_id", "fundamento da paternidade (RC013)"),
    ("rc_alteracoes_prenome", "assento_id", "alteração de prenome a pedido (RC015)"),
    ("rc_lavraturas_forcadas", "assento_id", "lavratura forçada"),
    ("rr_processos", "assento_id", "processo de retificação"),
    ("rr_processos", "assento_novo_id", "processo de retificação (assento novo)"),
    ("ep_protocolos", "assento_id", "e-Protocolo"),
    ("hc_habilitacoes", "casamento_assento_id", "habilitação de casamento"),
    ("hc_habilitacoes", "proclamas_assento_id", "proclamas da habilitação"),
)
#: As chaves que o cancelamento põe em `rc_assentos.dados_json`, e a volta tira.
CHAVES_DO_CANCELADO = ("cancelado_em", "cancelado_motivo", "cancelado_correcao",
                       "mantido_assento_id")


def _ficha_do_assento(bd, assento_id: int, *, travar: bool) -> dict | None:
    """O assento como o «antes» o vê. Só LÊ (e prende a linha, com `travar`).

    O teor e o `dados_json` entram pela impressão: a proposta não copia dado
    de pessoa, e a aprovação percebe se mudaram.
    """
    trava = " FOR UPDATE" if travar else ""
    r = bd.um(f"""SELECT id, serie, especie, numero, matricula, livro_volume,
                         data_ato, situacao, origem, teor, dados_json,
                         digi_sha256, gemeo_irmao_id
                    FROM rc_assentos WHERE id = %s{trava}""", (int(assento_id),))
    if r is None:
        return None
    aid = int(r["id"])
    dados = _ler_json(r["dados_json"], {})
    atos = [{"id": int(a["id"]), "tipo": str(a["tipo"] or ""), "selo": _txt(a["selo"]),
             "protocolo_id": a["protocolo_id"], "lancamento_id": a["lancamento_id"]}
            for a in bd.ler("""SELECT id, tipo, selo, protocolo_id, lancamento_id
                                 FROM rc_atos WHERE assento_id = %s ORDER BY id""",
                            (aid,))]
    vinculos: dict[str, int] = {}
    for tabela, coluna, _frase in VINCULOS_DO_ASSENTO:   # os nomes saem da constante
        if bd.tem_tabela(tabela) and bd.tem_coluna(tabela, coluna):
            n = _contar(bd, f"SELECT count(*) FROM {tabela} WHERE {coluna} = %s", (aid,))
            if n:
                vinculos[f"{tabela}.{coluna}"] = n
    irmaos = _contar(bd, "SELECT count(*) FROM rc_assentos WHERE gemeo_irmao_id = %s",
                     (aid,)) + (1 if r["gemeo_irmao_id"] else 0)
    return {"serie": str(r["serie"] or ""), "especie": str(r["especie"] or ""),
            "numero": r["numero"], "matricula": _txt(r["matricula"]),
            "livro_volume": _txt(r["livro_volume"]), "data_ato": _txt(r["data_ato"]),
            "situacao": str(r["situacao"] or ""), "origem": str(r["origem"] or ""),
            "teor": _impressao(r["teor"]), "dados": _impressao(r["dados_json"]),
            "digitalizacao": _txt(r["digi_sha256"]), "gemeos": irmaos,
            "atos": atos, "vinculos": vinculos,
            "cancelado": {k: dados.get(k) for k in CHAVES_DO_CANCELADO}}


def _rotulo_do_assento(aid: Any, ficha: dict | None) -> str:
    if not ficha:
        return f"assento {aid}"
    return (f"assento {aid} ({ficha['especie'].lower()}, livro "
            f"{ficha['livro_volume'] or ficha['serie']}, termo {ficha['numero'] or '—'})")


def _assento_id(valor: Any, rotulo: str, recusas: list[str], *,
                obrigatorio: bool = True) -> int | None:
    ids, ruins = _ids(valor)
    if not ids and not ruins and not obrigatorio:
        return None
    if ruins or len(ids) != 1:
        recusas.append(f"Informe {rotulo}, pelo número do sistema (o da ficha /rcpn/N).")
        return None
    return ids[0]


def _gravar_dados_do_assento(bd, aid: int, *, era: str, fica: str, impressao: str | None,
                             por: dict | None) -> None:
    """Troca a situação e as chaves do cancelamento no `dados_json`, só se os
    dois ainda são os de antes. `por` None tira as chaves. ESCREVE."""
    r = bd.um("SELECT situacao, dados_json FROM rc_assentos WHERE id = %s FOR UPDATE",
              (aid,))
    if r is None or r["situacao"] != era or _impressao(r["dados_json"]) != impressao:
        raise _Falha(f"o assento {aid} mudou no meio da execução — nada foi gravado")
    try:
        dados = json.loads(r["dados_json"] or "{}")
    except ValueError:
        dados = None
    if not isinstance(dados, dict):
        raise _Falha(f"os dados do assento {aid} não se leem — nada foi gravado")
    for chave in CHAVES_DO_CANCELADO:
        dados.pop(chave, None)
    dados.update(por or {})
    feito = bd.escrever(
        """UPDATE rc_assentos SET situacao = %s, dados_json = %s
            WHERE id = %s AND situacao = %s RETURNING id""",
        (fica, json.dumps(dados, ensure_ascii=False), aid, era))
    if not feito:
        raise _Falha(f"o assento {aid} mudou no meio da execução — nada foi gravado")


class TermoCanceladoNoLivro(Tipo):
    """Marca CANCELADO o termo do acervo que já está cancelado no livro.

    O CASO (30/11/2026): o termo começado e riscado «CANCELADO» no papel foi
    transcrito com o resto do livro e entrou como ATIVO. Não há tela que o
    cancele — a correção do acervo não muda a situação —, e ele fica retido
    na carga da CRC como se faltasse dado.

    O EFEITO: a situação passa a CANCELADO, com a data, o motivo e, se houver,
    o assento que ficou no lugar dele. NÃO LAVRA ATO, não gasta selo e não
    avisa central nenhuma: quem cancelou foi o livro. Nada se apaga: teor,
    pessoas, matrícula e imagem ficam, e a certidão diz que está cancelado.

    QUE O TERMO ESTÁ CANCELADO NO LIVRO É AFIRMAÇÃO DO OFICIAL. A
    pré-condição só garante que é termo do acervo e que nada se apoia nele:
    sem selo, averbação, certidão, pedido, anotação nem envio à CRC.
    """

    chave = "RC_TERMO_CANCELADO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Termo cancelado no livro (Registro Civil): marcar CANCELADO"
    descricao = ("O termo do acervo que está cancelado no livro de papel e entrou no "
                 "sistema como ativo. Fica CANCELADO, com o motivo, sem ato novo, selo "
                 "ou aviso a central. Nada é apagado.")
    alvo_tabela = "rc_assentos"
    campos = (
        ("assento_id", "O assento cancelado no livro (número do sistema)", "numero",
         "o número da ficha /rcpn/N, conferido pelo oficial com a imagem ou o livro"),
        ("assento_que_vale", "O assento que ficou no lugar dele, se houver (número do sistema)",
         "numero", "só quando o termo foi refeito noutro; em branco, se não foi"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        aid = _assento_id(pedido.get("assento_id"), "o assento cancelado no livro", recusas)
        vale = _assento_id(pedido.get("assento_que_vale"), "o assento que ficou no lugar",
                           recusas, obrigatorio=False)
        if aid and aid == vale:
            recusas.append("O assento cancelado e o que ficou no lugar são o mesmo.")
        return {"assento_id": aid, "assento_que_vale": vale}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        # As linhas presas na ordem do número, como as dos outros tipos.
        ids = sorted({int(i) for i in (parametros["assento_id"],
                                       parametros["assento_que_vale"]) if i})
        return {"assentos": {str(i): _ficha_do_assento(bd, i, travar=travar) for i in ids}}

    def conferir_pedido(self, bd, parametros, antes):
        recusas: list[str] = []
        avisos: list[str] = []
        aid, vale_id = parametros["assento_id"], parametros["assento_que_vale"]
        a = antes["assentos"].get(str(aid))
        if a is None:
            return parametros, [f"O assento {aid} não existe."], avisos
        if a["situacao"] != REGISTRO_ATIVO:
            recusas.append(f"O assento {aid} está {a['situacao']}: esta correção só trata "
                           "o assento ATIVO.")
        if a["origem"] not in ORIGENS_DO_ACERVO_RCPN:
            recusas.append(f"O assento {aid} não é do acervo (origem {a['origem'] or '—'}): "
                           "o que esta casa lavrou não se cancela por esta fila.")
        outros = [f"{x['tipo']} {x['id']}" for x in a["atos"] if x["tipo"] != "REGISTRO"]
        if outros:
            recusas.append(f"O assento {aid} tem ato além do registro "
                           f"({', '.join(outros)}).")
        presos = [str(x["id"]) for x in a["atos"]
                  if x["selo"] or x["protocolo_id"] or x["lancamento_id"]]
        if presos:
            recusas.append(f"O assento {aid} tem ato com selo, protocolo ou custas "
                           f"(ato {', '.join(presos)}).")
        frases = {f"{t}.{c}": f for t, c, f in VINCULOS_DO_ASSENTO}
        for onde, n in sorted(a["vinculos"].items()):
            recusas.append(f"O assento {aid} está amarrado a {frases[onde]} ({n}): o "
                           "oficial decide fora da fila.")
        if a["gemeos"]:
            recusas.append(f"O assento {aid} está ligado a irmão gêmeo.")
        if vale_id:
            v = antes["assentos"].get(str(vale_id))
            if v is None:
                recusas.append(f"O assento {vale_id} não existe.")
            elif v["situacao"] != REGISTRO_ATIVO:
                recusas.append(f"O assento {vale_id}, que ficaria no lugar, está "
                               f"{v['situacao']}.")
            elif v["especie"] != a["especie"]:
                recusas.append(f"O assento {vale_id} é {v['especie']}, e o cancelado é "
                               f"{a['especie']}.")
        if not recusas:
            if not a["digitalizacao"]:
                avisos.append(f"O assento {aid} não tem imagem do livro no sistema: "
                              "confira no livro de papel antes de aprovar.")
            avisos.append("Não lavra ato, não gasta selo e não avisa a CRC nem o SIRC. O "
                          "teor, as pessoas, a matrícula e a imagem ficam como estão, e a "
                          "certidão passa a dizer que o assento está cancelado. O caminho "
                          "de volta é o tipo «devolver o termo a ATIVO».")
        return parametros, recusas, avisos

    def _motivo(self, motivo, numero):
        return (f"CANCELADO NO LIVRO — correção de ofício {_numero(numero)}, aprovada pelo "
                f"oficial: {motivo}")

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"assentos": {str(parametros["assento_id"]): {
            "situacao": REGISTRO_CANCELADO, "cancelado_motivo": self._motivo(motivo, numero),
            "cancelado_correcao": numero,
            "mantido_assento_id": parametros["assento_que_vale"]}}}

    def alvos(self, parametros, antes):
        return [int(parametros["assento_id"])], []

    def resumo(self, parametros, antes, depois):
        aid, vale = parametros["assento_id"], parametros["assento_que_vale"]
        lugar = (f" Ficou no lugar o {_rotulo_do_assento(vale, antes['assentos'].get(str(vale)))}."
                 if vale else "")
        return (f"Marcar CANCELADO o {_rotulo_do_assento(aid, antes['assentos'].get(str(aid)))}, "
                f"cancelado no livro. Sem ato, selo ou aviso a central.{lugar}")

    def mudancas(self, antes, depois, resultado):
        linhas = []
        for aid, d in sorted(depois["assentos"].items(), key=lambda x: int(x[0])):
            f = antes["assentos"].get(aid) or {}
            era = {"situacao": f.get("situacao"), **(f.get("cancelado") or {})}
            linhas.append({"tabela": "rc_assentos", "id": int(aid), "titulo_id": None,
                           "assento_id": int(aid), "rotulo": _rotulo_do_assento(aid, f),
                           "antes": {k: era.get(k) for k in d}, "depois": dict(d)})
        return linhas

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = int(parametros["assento_id"])
        d = depois["assentos"][str(aid)]
        por = {k: d[k] for k in CHAVES_DO_CANCELADO if d.get(k) is not None}
        por["cancelado_em"] = contexto["agora"]
        _gravar_dados_do_assento(bd, aid, era=REGISTRO_ATIVO, fica=d["situacao"],
                                 impressao=antes["assentos"][str(aid)]["dados"], por=por)
        return {"assentos_cancelados": [aid], "cancelado_em": contexto["agora"]}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        aid = int(parametros["assento_id"])
        era, d = antes["assentos"][str(aid)], depois["assentos"][str(aid)]
        f = _ficha_do_assento(bd, aid, travar=False)
        problemas = []
        if f is None or f["situacao"] != d["situacao"]:
            return [f"o assento {aid} não ficou {d['situacao']}"]
        for chave in ("cancelado_motivo", "cancelado_correcao", "mantido_assento_id"):
            if f["cancelado"].get(chave) != d.get(chave):
                problemas.append(f"o assento {aid} não guardou {chave}")
        for nome in ("matricula", "livro_volume", "numero", "teor", "digitalizacao", "atos"):
            if f[nome] != era[nome]:
                problemas.append(f"o assento {aid} mudou em {nome} — só a situação mudaria")
        vale = parametros["assento_que_vale"]
        if vale and _ficha_do_assento(bd, vale, travar=False) != antes["assentos"][str(vale)]:
            problemas.append(f"o assento {vale}, que ficou no lugar, mudou")
        return problemas


class TermoCanceladoDesfeito(Tipo):
    """O caminho de volta do `RC_TERMO_CANCELADO`: devolve o termo a ATIVO e
    tira as marcas do cancelamento.

    Só alcança o que ESTA FILA cancelou (`cancelado_correcao` nos dados): o
    assento cancelado por outro caminho tem a história dele, e voltar atrás
    não é correção de ofício.
    """

    chave = "RC_TERMO_CANCELADO_DESFEITO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Termo cancelado no livro (Registro Civil): devolver o termo a ATIVO"
    descricao = ("Desfaz o «marcar CANCELADO»: o assento volta a ATIVO. Só para o que "
                 "esta fila cancelou.")
    alvo_tabela = "rc_assentos"
    campos = (
        ("assento_id", "O assento cancelado por esta fila (número do sistema)", "numero",
         "o número da ficha /rcpn/N"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        aid = _assento_id(pedido.get("assento_id"), "o assento", recusas)
        return {"assento_id": aid}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        aid = int(parametros["assento_id"])
        return {"assentos": {str(aid): _ficha_do_assento(bd, aid, travar=travar)}}

    def conferir_pedido(self, bd, parametros, antes):
        aid = parametros["assento_id"]
        a = antes["assentos"].get(str(aid))
        if a is None:
            return parametros, [f"O assento {aid} não existe."], []
        recusas, avisos = [], []
        if a["situacao"] != REGISTRO_CANCELADO or not a["cancelado"]["cancelado_correcao"]:
            recusas.append(f"O assento {aid} não foi cancelado por esta fila (está "
                           f"{a['situacao']}): este tipo só desfaz o «marcar CANCELADO».")
        # CERTIDÃO TIRADA DEPOIS DO CANCELAMENTO já disse que ele está
        # cancelado: voltar atrás a contradiz, e quem decide é o oficial.
        if a["vinculos"]:
            avisos.append(f"O assento {aid} tem certidão, pedido ou outro vínculo posterior "
                          f"({', '.join(sorted(a['vinculos']))}): confira antes de aprovar.")
        avisos.append("O assento volta às listas, às buscas e à carga da CRC como ativo.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"assentos": {str(parametros["assento_id"]): {
            "situacao": REGISTRO_ATIVO, **dict.fromkeys(CHAVES_DO_CANCELADO)}}}

    def alvos(self, parametros, antes):
        return [int(parametros["assento_id"])], []

    def resumo(self, parametros, antes, depois):
        aid = str(parametros["assento_id"])
        return (f"Devolver a ATIVO o {_rotulo_do_assento(aid, antes['assentos'].get(aid))}, "
                "que esta fila tinha marcado CANCELADO.")

    def mudancas(self, antes, depois, resultado):
        return TermoCanceladoNoLivro.mudancas(self, antes, depois, resultado)

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = int(parametros["assento_id"])
        _gravar_dados_do_assento(bd, aid, era=REGISTRO_CANCELADO, fica=REGISTRO_ATIVO,
                                 impressao=antes["assentos"][str(aid)]["dados"], por=None)
        return {"assentos_devolvidos_a_ativo": [aid]}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        aid = int(parametros["assento_id"])
        f = _ficha_do_assento(bd, aid, travar=False)
        if f is None or f["situacao"] != REGISTRO_ATIVO or any(f["cancelado"].values()):
            return [f"o assento {aid} não voltou a ATIVO"]
        return []


# ------- 8. a cópia repetida e a matrícula errada do acervo (RCPN)

#: O único vínculo que a cópia e o assento de matrícula errada PODEM ter: o
#: envio à CRC. Foi por ele que o erro apareceu — a matrícula fora da faixa do
#: livro abre, no relatório de faltantes da Central, uma brecha do tamanho do
#: erro —, e o número velho se cancela lá, na tela «Cancelar Número Registro».
VINCULO_DA_CRC = "rc_crc_lote_assentos.assento_id"
#: A chave que a correção da matrícula põe em `rc_assentos.dados_json`.
CHAVE_DA_MATRICULA = "matricula_corrigida"


def _assento_solto(aid: Any, a: dict, recusas: list[str], avisos: list[str]) -> None:
    """As pré-condições comuns: assento ATIVO do acervo, com um ato só (o de
    registro, sem selo, protocolo nem custas), sem gêmeo e sem vínculo além do
    envio à CRC. Só lê; escreve nas listas."""
    if a["situacao"] != REGISTRO_ATIVO:
        recusas.append(f"O assento {aid} está {a['situacao']}: esta correção só trata "
                       "o assento ATIVO.")
    if a["origem"] not in ORIGENS_DO_ACERVO_RCPN:
        recusas.append(f"O assento {aid} não é do acervo (origem {a['origem'] or '—'}): "
                       "o que esta casa lavrou não se corrige por esta fila.")
    outros = [f"{x['tipo']} {x['id']}" for x in a["atos"] if x["tipo"] != "REGISTRO"]
    if outros:
        recusas.append(f"O assento {aid} tem ato além do registro ({', '.join(outros)}).")
    presos = [str(x["id"]) for x in a["atos"]
              if x["selo"] or x["protocolo_id"] or x["lancamento_id"]]
    if presos:
        recusas.append(f"O assento {aid} tem ato com selo, protocolo ou custas "
                       f"(ato {', '.join(presos)}).")
    frases = {f"{t}.{c}": f for t, c, f in VINCULOS_DO_ASSENTO}
    for onde, n in sorted(a["vinculos"].items()):
        if onde == VINCULO_DA_CRC:
            avisos.append(f"O assento {aid} já foi à CRC com a matrícula {a['matricula'] or '—'}: "
                          "depois de aprovar, cancele esse número na Central («Cancelar "
                          "Número Registro»).")
        else:
            recusas.append(f"O assento {aid} está amarrado a {frases[onde]} ({n}): o "
                           "oficial decide fora da fila.")
    if a["gemeos"]:
        recusas.append(f"O assento {aid} está ligado a irmão gêmeo.")


def _nomes_parecidos(um: Any, outro: Any) -> bool | None:
    """True se iguais (sem acento e caixa), False se diferem só na grafia
    (quatro quintos das palavras em comum), None se são nomes diferentes."""
    a, b = _sem_acento(um or ""), _sem_acento(outro or "")
    if not a or not b:
        return None
    if a == b:
        return True
    pa, pb = set(a.split()), set(b.split())
    return False if len(pa & pb) / len(pa | pb) >= 0.6 and len(pa & pb) >= 2 else None


def _nome_do_assento(bd, aid: int) -> str | None:
    r = bd.um("SELECT nome FROM rc_assentos WHERE id = %s", (int(aid),))
    return _txt(r["nome"]) if r else None


class AssentoRepetidoDoAcervo(Tipo):
    """Cancela a CÓPIA de um assento do acervo que entrou duas vezes.

    O CASO (02/12/2026): a carga do sistema antigo trouxe o mesmo nascimento
    duas vezes — uma com a matrícula certa e outra com o livro ou o termo
    errados na matrícula (um livro com termo de seis dígitos, outro com o termo
    de outra série). A cópia foi à CRC e abriu no relatório de faltantes da Central uma
    brecha de centenas de milhares de termos.

    O EFEITO: a cópia passa a CANCELADO por «duplicidade do acervo», com
    `mantido_assento_id` apontando o que fica. NÃO LAVRA ATO, não gasta selo e
    não avisa central nenhuma: não houve ato a cancelar, houve uma linha a
    mais. Nada se apaga. O caminho de volta é o `RC_TERMO_CANCELADO_DESFEITO`,
    que devolve a ATIVO o que esta fila cancelou.

    QUAL FICA É DECISÃO DO OFICIAL. A pré-condição só garante que os dois são
    o mesmo assento — mesma espécie, mesma data do registro, mesmo nome — e
    que a cópia está solta: o envio à CRC é o único vínculo aceito, e o aviso
    manda cancelar o número velho na Central.

    A FICHA QUE O LIVRO DESMENTE (T083, 15/12/2026): o mesmo termo em duas
    fichas, com folha e data diferentes, e a errada já com averbação de CPF
    selada e no SIRC. Com `conferido_no_livro` preenchido, quem diz qual fica é
    o livro, e a regra é a de `_conferir_pelo_livro`. Em branco, nada muda.
    """

    chave = "RC_ASSENTO_REPETIDO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Assento do acervo repetido (Registro Civil): cancelar a cópia"
    descricao = ("O mesmo assento entrou duas vezes na carga do acervo. A cópia fica "
                 "CANCELADO por duplicidade do acervo, sem ato novo, selo ou custas. "
                 "Nada é apagado. Se o livro desmente uma das fichas do mesmo termo "
                 "(folha ou data diferentes), diga onde conferiu.")
    alvo_tabela = "rc_assentos"
    campos = (
        ("assento_que_fica", "O assento que FICA (número do sistema)", "numero",
         "o número da ficha /rcpn/N com a matrícula certa, conferido pelo oficial"),
        ("assento_que_sai", "A cópia, que SAI (número do sistema)", "numero",
         "fica CANCELADO e guardada; o número dela na CRC se cancela lá"),
        ("conferido_no_livro", "Só se o livro desmente a que sai: onde conferiu", "texto",
         "«conferido no livro: folha X, imagem …»; em branco, só a cópia igual"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        fica = _assento_id(pedido.get("assento_que_fica"), "o assento que fica", recusas)
        sai = _assento_id(pedido.get("assento_que_sai"), "a cópia que sai", recusas)
        if fica and sai and fica == sai:
            recusas.append("O assento que fica e a cópia que sai são o mesmo.")
        saida = {"assento_que_fica": fica, "assento_que_sai": sai}
        conferido = _corrido(pedido.get("conferido_no_livro"))
        if conferido:   # EM BRANCO, o pedido é o de sempre, sem a chave
            texto = _sem_acento(conferido)
            if CONFERIDO_NO_LIVRO not in texto or "FOLHA" not in texto \
                    or _letras(conferido) < MINIMO_DE_LETRAS_DO_MOTIVO:
                recusas.append("Escreva onde conferiu no livro: «conferido no livro: folha "
                               f"X, imagem …», com pelo menos {MINIMO_DE_LETRAS_DO_MOTIVO} "
                               "letras.")
            saida["conferido_no_livro"] = conferido
        return saida, recusas

    def ler_antes(self, bd, parametros, *, travar):
        # O NOME NÃO SE COPIA para a proposta: entra a impressão (para ver se
        # mudou) e a comparação já feita.
        ids = sorted({int(parametros["assento_que_fica"]), int(parametros["assento_que_sai"])})
        fichas, nomes = {}, {}
        for i in ids:
            f = _ficha_do_assento(bd, i, travar=travar)
            if f is not None:
                nomes[i] = _nome_do_assento(bd, i)
                f["nome"] = _impressao(nomes[i])
            fichas[str(i)] = f
        par = [nomes.get(int(parametros["assento_que_fica"])),
               nomes.get(int(parametros["assento_que_sai"]))]
        antes = {"assentos": fichas, "nomes_parecidos": _nomes_parecidos(*par)}
        if parametros.get("conferido_no_livro"):
            antes.update(_ler_pelo_livro(bd, fichas, int(parametros["assento_que_sai"])))
        return antes

    def conferir_pedido(self, bd, parametros, antes):
        if parametros.get("conferido_no_livro"):
            return _conferir_pelo_livro(parametros, antes)
        recusas: list[str] = []
        avisos: list[str] = []
        fica_id, sai_id = parametros["assento_que_fica"], parametros["assento_que_sai"]
        fica, sai = antes["assentos"].get(str(fica_id)), antes["assentos"].get(str(sai_id))
        for aid, f in ((fica_id, fica), (sai_id, sai)):
            if f is None:
                recusas.append(f"O assento {aid} não existe.")
        if recusas:
            return parametros, recusas, avisos
        if fica["situacao"] != REGISTRO_ATIVO:
            recusas.append(f"O assento {fica_id}, que fica, está {fica['situacao']}.")
        _assento_solto(sai_id, sai, recusas, avisos)
        if fica["especie"] != sai["especie"]:
            recusas.append(f"O assento {fica_id} é {fica['especie']}, e a cópia é "
                           f"{sai['especie']}.")
        if (fica["data_ato"] or "")[:10] != (sai["data_ato"] or "")[:10]:
            recusas.append(f"A data do registro difere ({_data_br(fica['data_ato'])} e "
                           f"{_data_br(sai['data_ato'])}): não é o mesmo assento.")
        parecido = antes["nomes_parecidos"]
        if parecido is None:
            recusas.append("O nome difere entre os dois: não é o mesmo assento.")
        elif not parecido:
            avisos.append("O nome não é igual letra a letra nos dois (erro de digitação "
                          "numa das cópias): confira no livro qual fica.")
        if not recusas:
            avisos.append(f"Fica o assento {fica_id} (matrícula {fica['matricula'] or '—'}); "
                          f"sai a cópia {sai_id} (matrícula {sai['matricula'] or '—'}).")
            avisos.append("Não lavra ato, não gasta selo e não avisa a CRC nem o SIRC. A "
                          "cópia fica guardada como CANCELADO, e o caminho de volta é o tipo "
                          "«devolver o termo a ATIVO».")
        return parametros, recusas, avisos

    def _motivo(self, motivo, numero):
        return (f"DUPLICIDADE DO ACERVO — correção de ofício {_numero(numero)}, aprovada "
                f"pelo oficial: {motivo}")

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        texto = self._motivo(motivo, numero)
        if parametros.get("conferido_no_livro"):
            texto = (f"SUBSTITUÍDA PELO LIVRO — correção de ofício {_numero(numero)}, "
                     f"aprovada pelo oficial: {parametros['conferido_no_livro']}. {motivo}")
        return {"assentos": {str(parametros["assento_que_sai"]): {
            "situacao": REGISTRO_CANCELADO, "cancelado_motivo": texto,
            "cancelado_correcao": numero,
            "mantido_assento_id": parametros["assento_que_fica"]}}}

    def alvos(self, parametros, antes):
        return [int(parametros["assento_que_sai"])], []

    def resumo(self, parametros, antes, depois):
        fica, sai = str(parametros["assento_que_fica"]), str(parametros["assento_que_sai"])
        if parametros.get("conferido_no_livro"):
            return (f"Cancelar a ficha {_rotulo_do_assento(sai, antes['assentos'].get(sai))}, "
                    "que o livro desmente; fica a "
                    f"{_rotulo_do_assento(fica, antes['assentos'].get(fica))}, do mesmo "
                    "termo. Sem ato, selo ou aviso a central.")
        return (f"Cancelar a cópia {_rotulo_do_assento(sai, antes['assentos'].get(sai))}, "
                f"repetida do {_rotulo_do_assento(fica, antes['assentos'].get(fica))}, que "
                "fica. Sem ato, selo ou aviso a central.")

    def mudancas(self, antes, depois, resultado):
        return TermoCanceladoNoLivro.mudancas(self, antes, depois, resultado)

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = int(parametros["assento_que_sai"])
        d = depois["assentos"][str(aid)]
        por = {k: d[k] for k in CHAVES_DO_CANCELADO if d.get(k) is not None}
        por["cancelado_em"] = contexto["agora"]
        _gravar_dados_do_assento(bd, aid, era=REGISTRO_ATIVO, fica=d["situacao"],
                                 impressao=antes["assentos"][str(aid)]["dados"], por=por)
        return {"assentos_cancelados": [aid], "cancelado_em": contexto["agora"]}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        sai = int(parametros["assento_que_sai"])
        era, d = antes["assentos"][str(sai)], depois["assentos"][str(sai)]
        f = _ficha_do_assento(bd, sai, travar=False)
        problemas = []
        if f is None or f["situacao"] != d["situacao"]:
            return [f"a cópia {sai} não ficou {d['situacao']}"]
        for chave in ("cancelado_motivo", "cancelado_correcao", "mantido_assento_id"):
            if f["cancelado"].get(chave) != d.get(chave):
                problemas.append(f"a cópia {sai} não guardou {chave}")
        for nome in ("matricula", "livro_volume", "numero", "teor", "digitalizacao", "atos"):
            if f[nome] != era[nome]:
                problemas.append(f"a cópia {sai} mudou em {nome} — só a situação mudaria")
        fica = str(parametros["assento_que_fica"])
        g = _ficha_do_assento(bd, int(fica), travar=False)
        if g is not None:
            g["nome"] = _impressao(_nome_do_assento(bd, int(fica)))
        if g != antes["assentos"][fica]:
            problemas.append(f"o assento {fica}, que fica, mudou")
        return problemas


#: O que a conferência no livro tem de dizer (T083), sem acento e em maiúscula.
CONFERIDO_NO_LIVRO = "CONFERIDO NO LIVRO"
#: A natureza da averbação de CPF (`gestor_conferencia.NATUREZA_DO_CPF`).
NATUREZA_DO_CPF = "cpf_347"


def _natureza_efetiva(natureza: Any, teor: Any) -> str:
    """A natureza do ato; sem ela, a de CPF se o teor é o do modelo da casa
    (a régua de `gestor_conferencia._e_de_cpf`). Só calcula."""
    n = str(natureza or "").strip().lower()
    if n:
        return n
    import rc_cpf
    return NATUREZA_DO_CPF if rc_cpf.eh_teor_cpf(teor) else ""


def _folha_da_matricula(matricula: Any) -> str:
    import rc_matricula as RM
    try:
        return str(int(RM.partes(matricula)["folha"]))
    except (RM.MatriculaError, KeyError, TypeError, ValueError):
        return "—"


def _ler_pelo_livro(bd, fichas: dict, sai: int) -> dict:
    """O que o `RC_ASSENTO_REPETIDO` com `conferido_no_livro` lê a mais: a
    natureza de cada ato das duas fichas, o sufixo do termo e a inclusão da
    que sai no SIRC. Só LÊ; não copia teor nem dado de pessoa."""
    naturezas, sufixos = {}, {}
    for aid in fichas:
        for r in bd.ler("SELECT id, natureza, teor FROM rc_atos WHERE assento_id = %s "
                        "ORDER BY id", (int(aid),)):
            naturezas[str(r["id"])] = _natureza_efetiva(r["natureza"], r["teor"])
        if bd.tem_coluna("rc_assentos", "numero_sufixo"):
            r = bd.um("SELECT numero_sufixo FROM rc_assentos WHERE id = %s", (int(aid),))
            sufixos[aid] = _txt(r["numero_sufixo"]) if r else None
    sirc = [] if not bd.tem_tabela("ge_envios") else [
        {"id": int(e["id"]), "protocolo": _txt(e["protocolo"]),
         "enviado_em": _txt(e["enviado_em"]), "situacao": e["situacao"]}
        for e in bd.ler("""SELECT id, protocolo, enviado_em, situacao FROM ge_envios
                            WHERE central = 'SIRC' AND situacao IN ('ENVIADO', 'JA_NO_SIRC')
                              AND (referencia = %s OR referencia LIKE %s)
                            ORDER BY id""", (f"rc_assentos:{sai}", f"rc_assentos:{sai}:%"))]
    return {"naturezas": naturezas, "sufixos": sufixos, "sirc_da_que_sai": sirc}


def _conferir_pelo_livro(parametros: dict, antes: dict) -> tuple[dict, list[str], list[str]]:
    """A regra do `RC_ASSENTO_REPETIDO` quando o LIVRO diz qual fica (T083).

    Mesmo livro (série e espécie) e mesmo termo, os dois ATIVO; a folha e a
    data do registro podem diferir. A que sai pode ter ato além do registro só
    se a que fica tem ato da MESMA natureza (o CPF averbado nas duas): ele fica
    com a ficha cancelada, e o selo não se estorna. O resto é `_assento_solto`.
    A inclusão da que sai no SIRC só avisa. Só calcula."""
    recusas: list[str] = []
    avisos: list[str] = []
    fica_id, sai_id = parametros["assento_que_fica"], parametros["assento_que_sai"]
    fica, sai = antes["assentos"].get(str(fica_id)), antes["assentos"].get(str(sai_id))
    for aid, f in ((fica_id, fica), (sai_id, sai)):
        if f is None:
            recusas.append(f"O assento {aid} não existe.")
    if recusas:
        return parametros, recusas, avisos
    if fica["situacao"] != REGISTRO_ATIVO:
        recusas.append(f"O assento {fica_id}, que fica, está {fica['situacao']}.")
    nat = antes["naturezas"]
    da_que_fica = {nat.get(str(x["id"])) for x in fica["atos"] if x["tipo"] != "REGISTRO"}
    repetidos = [x for x in sai["atos"] if x["tipo"] != "REGISTRO"
                 and nat.get(str(x["id"])) and nat.get(str(x["id"])) in da_que_fica]
    ids = {x["id"] for x in repetidos}
    _assento_solto(sai_id, {**sai, "atos": [x for x in sai["atos"] if x["id"] not in ids]},
                   recusas, avisos)
    for campo, rotulo in (("especie", "A espécie"), ("serie", "O livro")):
        if fica[campo] != sai[campo]:
            recusas.append(f"{rotulo} difere ({fica[campo]} e {sai[campo]}): não é o "
                           "mesmo termo.")
    if fica["numero"] in (None, "") or str(fica["numero"]) != str(sai["numero"]) or \
            antes["sufixos"].get(str(fica_id)) != antes["sufixos"].get(str(sai_id)):
        recusas.append(f"O termo difere ({fica['numero'] or '—'} e {sai['numero'] or '—'}): "
                       "esta correção é só para duas fichas do mesmo termo.")
    if antes["nomes_parecidos"] is None:
        recusas.append("O nome difere entre as duas: não é o mesmo termo.")
    if recusas:
        return parametros, recusas, avisos
    if not antes["nomes_parecidos"]:
        avisos.append("O nome não é igual letra a letra nas duas fichas: confira no livro.")
    avisos.append(f"Fica a ficha {fica_id} (folha {_folha_da_matricula(fica['matricula'])}, "
                  f"registro de {_data_br(fica['data_ato'])}); sai a {sai_id} (folha "
                  f"{_folha_da_matricula(sai['matricula'])}, registro de "
                  f"{_data_br(sai['data_ato'])}). Quem diz qual vale é o livro: "
                  f"{parametros['conferido_no_livro']}")
    if repetidos:
        avisos.append("A ficha que sai tem ato repetido da que fica, que fica com ela, sem "
                      "estorno nem reversão do selo: " + ", ".join(
                          f"{x['tipo']} {x['id']} ({nat[str(x['id'])]}"
                          f"{', selo ' + x['selo'] if x['selo'] else ''})"
                          for x in repetidos) + ".")
    for e in antes["sirc_da_que_sai"]:
        avisos.append(f"A inclusão desta ficha ({sai_id}) está no SIRC (lote "
                      f"{e['protocolo'] or e['id']}, {_data_br(e['enviado_em'])}): a "
                      "exclusão no SIRC-Web é à mão, e a ficha que fica não sobe sozinha.")
    avisos.append("Não lavra ato, não gasta selo e não avisa a CRC nem o SIRC. A ficha fica "
                  "guardada como CANCELADO, e o caminho de volta é o tipo «devolver o termo "
                  "a ATIVO».")
    return parametros, recusas, avisos


def _matricula_digitada(valor: Any, recusas: list[str]) -> str | None:
    import rc_matricula as RM
    digitos = "".join(x for x in str(valor or "") if x.isdigit())
    if len(digitos) != RM.TAMANHO or len(digitos) != len(str(valor or "").strip()
                                                        .replace(" ", "").replace(".", "")
                                                        .replace("-", "")):
        recusas.append(f"Informe a matrícula nova com os {RM.TAMANHO} dígitos.")
        return None
    c = RM.confere(digitos)
    if not c["ok"]:
        recusas.append(f"A matrícula nova não confere: {c['motivo']}")
        return None
    return digitos


def _livro_volume_novo(atual: str | None, livro_velho: str, livro_novo: str) -> str | None:
    """O `livro_volume` que acompanha a matrícula nova: só muda o que dizia o
    livro velho («A-1» → «A-10»). Vazio ou outro livro fica como está."""
    import re
    if not atual:
        return atual
    m = re.fullmatch(r"\s*([A-Za-z_]*)\s*-?\s*0*(\d+)\s*", atual)
    if not m or int(m.group(2)) != int(livro_velho) or int(livro_velho) == int(livro_novo):
        return atual
    return f"{m.group(1)}-{int(livro_novo)}" if m.group(1) else str(int(livro_novo))


def _numero_novo(atual: Any, termo_velho: str, termo_novo: str) -> Any:
    """O `numero` que acompanha a matrícula nova: só muda o que era o termo
    velho. O número que já era o certo (a matrícula é que errava) fica."""
    try:
        era = int(str(atual).strip())
    except (TypeError, ValueError):
        return atual
    if era != int(termo_velho) or int(termo_velho) == int(termo_novo):
        return atual
    return int(termo_novo) if isinstance(atual, int) else str(int(termo_novo))


class MatriculaDoAcervo(Tipo):
    """Corrige a matrícula ERRADA de um assento do acervo.

    O CASO (02/12/2026): a carga do sistema antigo gravou matrícula com o livro
    trocado (um termo de 1994 gravado no livro 1, quando o livro dele é outro)
    ou com um dígito a mais no termo (1234 virou 12340). Foi assim à CRC, e o
    relatório de faltantes da Central, que conta do menor ao maior termo de
    cada livro, abriu brechas de centenas de milhares de termos.

    A TELA DE MATRÍCULAS SÓ LÊ, e a correção do dado do assento não muda a
    matrícula — e está certo: o número pode ter saído em certidão e ido à
    Central. Por isso este tipo é estreito: só o assento do ACERVO, ATIVO,
    sem certidão nem outro vínculo além do envio à CRC (o aviso manda cancelar
    lá o número velho), e só para matrícula da MESMA serventia, do mesmo tipo
    de livro e do ano do registro, que confere e que nenhum outro assento usa.

    O EFEITO: grava a matrícula nova e, junto, o `livro_volume` e o `numero`
    que diziam o livro e o termo velhos (o que já estava certo fica). A antiga
    vai para `dados_json.matricula_corrigida`. Nada se apaga. O caminho de
    volta é este mesmo tipo, com a matrícula de antes.

    QUE A MATRÍCULA NOVA É A DO LIVRO É AFIRMAÇÃO DO OFICIAL.
    """

    chave = "RC_MATRICULA_DO_ACERVO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Matrícula errada do acervo (Registro Civil): corrigir"
    descricao = ("A matrícula que a carga do acervo gravou com o livro, a folha ou o termo "
                 "errados. Grava a certa, conferida no livro, e guarda a antiga. Só o "
                 "assento do acervo sem certidão.")
    alvo_tabela = "rc_assentos"
    campos = (
        ("assento_id", "O assento (número do sistema)", "numero",
         "o número da ficha /rcpn/N"),
        ("matricula_nova", "A matrícula certa (32 dígitos)", "texto",
         "a do livro, com o dígito verificador; o sistema confere"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        aid = _assento_id(pedido.get("assento_id"), "o assento", recusas)
        nova = _matricula_digitada(pedido.get("matricula_nova"), recusas)
        return {"assento_id": aid, "matricula_nova": nova}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        aid = int(parametros["assento_id"])
        f = _ficha_do_assento(bd, aid, travar=travar)
        ocupada = [int(r["id"]) for r in bd.ler(
            "SELECT id FROM rc_assentos WHERE matricula = %s AND id <> %s ORDER BY id",
            (parametros["matricula_nova"], aid))]
        return {"assentos": {str(aid): f}, "matricula_ocupada_por": ocupada}

    def conferir_pedido(self, bd, parametros, antes):
        import rc_matricula as RM
        recusas: list[str] = []
        avisos: list[str] = []
        aid, nova = parametros["assento_id"], parametros["matricula_nova"]
        a = antes["assentos"].get(str(aid))
        if a is None:
            return parametros, [f"O assento {aid} não existe."], avisos
        _assento_solto(aid, a, recusas, avisos)
        if a["matricula"] == nova:
            recusas.append("A matrícula nova é a mesma que o assento já tem.")
        velha = RM.confere(a["matricula"] or "")
        if not velha.get("partes"):
            recusas.append(f"A matrícula atual do assento {aid} não se lê: corrija pelo "
                           "caminho da tela, com o livro.")
        else:
            p, q = velha["partes"], RM.partes(nova)
            for chave, rotulo in (("cns", "a serventia"), ("acervo", "o acervo"),
                                  ("servico", "o serviço"), ("livro_tipo", "o tipo de livro")):
                if p[chave] != q[chave]:
                    recusas.append(f"A matrícula nova muda {rotulo} ({p[chave]} → {q[chave]}): "
                                   "esta correção só troca o livro, a folha e o termo.")
            if q["ano"] != (a["data_ato"] or "")[:4]:
                recusas.append(f"O ano da matrícula nova ({q['ano']}) não é o do registro "
                               f"({(a['data_ato'] or '—')[:4]}).")
        if antes["matricula_ocupada_por"]:
            recusas.append("A matrícula nova já é a do assento "
                           f"{', '.join(map(str, antes['matricula_ocupada_por']))}: se é o "
                           "mesmo registro, cancele a cópia («assento do acervo repetido»).")
        if not recusas:
            if not a["digitalizacao"]:
                avisos.append(f"O assento {aid} não tem imagem do livro no sistema: confira "
                              "no livro de papel antes de aprovar.")
            avisos.append("A matrícula antiga fica guardada nos dados do assento. Não lavra "
                          "ato nem gasta selo; a CRC recebe a matrícula nova na próxima carga.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        import rc_matricula as RM
        aid = str(parametros["assento_id"])
        a = antes["assentos"][aid]
        p, q = RM.partes(a["matricula"]), RM.partes(parametros["matricula_nova"])
        return {"assentos": {aid: {
            "matricula": parametros["matricula_nova"],
            "livro_volume": _livro_volume_novo(a["livro_volume"], p["livro"], q["livro"]),
            "numero": _numero_novo(a["numero"], p["termo"], q["termo"]),
            CHAVE_DA_MATRICULA: {"antes": a["matricula"], "correcao": numero,
                                 "motivo": motivo}}}}

    def alvos(self, parametros, antes):
        return [int(parametros["assento_id"])], []

    def resumo(self, parametros, antes, depois):
        aid = str(parametros["assento_id"])
        a = antes["assentos"].get(aid) or {}
        return (f"Trocar a matrícula do {_rotulo_do_assento(aid, a)}: "
                f"{a.get('matricula') or '—'} → {parametros['matricula_nova']}.")

    def mudancas(self, antes, depois, resultado):
        linhas = []
        for aid, d in depois["assentos"].items():
            f = antes["assentos"].get(aid) or {}
            campos = ("matricula", "livro_volume", "numero")
            linhas.append({"tabela": "rc_assentos", "id": int(aid), "titulo_id": None,
                           "assento_id": int(aid), "rotulo": _rotulo_do_assento(aid, f),
                           "antes": {k: f.get(k) for k in campos},
                           "depois": {k: d[k] for k in campos}})
        return linhas

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = int(parametros["assento_id"])
        a, d = antes["assentos"][str(aid)], depois["assentos"][str(aid)]
        r = bd.um("""SELECT situacao, matricula, dados_json FROM rc_assentos
                      WHERE id = %s FOR UPDATE""", (aid,))
        if (r is None or r["situacao"] != REGISTRO_ATIVO or _txt(r["matricula"]) != a["matricula"]
                or _impressao(r["dados_json"]) != a["dados"]):
            raise _Falha(f"o assento {aid} mudou no meio da execução — nada foi gravado")
        try:
            dados = json.loads(r["dados_json"] or "{}")
        except ValueError:
            dados = None
        if not isinstance(dados, dict):
            raise _Falha(f"os dados do assento {aid} não se leem — nada foi gravado")
        dados[CHAVE_DA_MATRICULA] = {**d[CHAVE_DA_MATRICULA], "em": contexto["agora"]}
        feito = bd.escrever(
            """UPDATE rc_assentos SET matricula = %s, livro_volume = %s, numero = %s,
                      dados_json = %s
                WHERE id = %s AND matricula = %s RETURNING id""",
            (d["matricula"], d["livro_volume"], d["numero"],
             json.dumps(dados, ensure_ascii=False), aid, a["matricula"]))
        if not feito:
            raise _Falha(f"o assento {aid} mudou no meio da execução — nada foi gravado")
        return {"assento_id": aid, "matricula_antes": a["matricula"],
                "matricula_depois": d["matricula"]}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        aid = int(parametros["assento_id"])
        era, d = antes["assentos"][str(aid)], depois["assentos"][str(aid)]
        f = _ficha_do_assento(bd, aid, travar=False)
        if f is None:
            return [f"o assento {aid} sumiu"]
        problemas = []
        for nome in ("matricula", "livro_volume", "numero"):
            if str(f[nome]) != str(d[nome]):
                problemas.append(f"o assento {aid} não ficou com {nome} = {d[nome]}")
        for nome in ("situacao", "teor", "digitalizacao", "atos", "especie"):
            if f[nome] != era[nome]:
                problemas.append(f"o assento {aid} mudou em {nome} — só a matrícula mudaria")
        guardada = _ler_json(bd.um("SELECT dados_json FROM rc_assentos WHERE id = %s",
                                   (aid,))["dados_json"], {}).get(CHAVE_DA_MATRICULA) or {}
        if guardada.get("antes") != era["matricula"]:
            problemas.append(f"o assento {aid} não guardou a matrícula antiga")
        return problemas


# ------------------------ 9. o dado do assento do acervo (RCPN)

#: O que se corrige no assento: (campo do pedido, rótulo). LISTA FECHADA.
#: Fora de propósito: teor, matrícula, data do registro, selo, atos e situação.
#: O teor é o termo, e a matrícula sai de acervo, data e número; a correção
#: deles se faz pela tela, com a conta de quem corrige.
#:
#: A COR OU RAÇA ENTROU EM 10/12/2026 (T061): a tela de corrigir apagava a cor
#: do acervo («branca», «morena») que não estava na lista. Vai a cor da lista
#: (`rc_assento.CORES_E_RACAS`) ou, só onde a cor foi apagada, o valor do
#: acervo como ele era — afirmação do oficial, com o do E-Ofício ao lado.
CAMPOS_DO_ASSENTO: tuple[tuple[str, str], ...] = (
    ("nome", "Nome do assento"), ("data_fato", "Data do fato"), ("sexo", "Sexo"),
    ("regime_bens", "Regime de bens"), ("livro_volume", "Livro"),
    ("numero", "Número do termo"), ("folha", "Folha"), ("cor_raca", "Cor ou raça"),
    ("local_nascimento", "Onde nasceu"))
#: «ONDE NASCEU» (22/12/2026) é código do catálogo do IBGE, o mesmo da tela, e
#: mora em `rc_assentos.ibge_local_nascimento`. ENTRA NO «ANTES» SÓ QUANDO SE
#: PEDE: posto em todos, a proposta aberta antes dele acharia um campo a mais na
#: releitura e falharia na aprovação, sem nada ter mudado.
CAMPO_ONDE_NASCEU = "local_nascimento"
#: Entram na matrícula: onde ela existe, só mudam para o que ela já diz.
CAMPOS_QUE_COMPOEM_A_MATRICULA = ("livro_volume", "numero", "folha")
#: O documento da pessoa (T061, 10/12/2026). A lista de 01/12 o deixava de fora
#: sem dizer por quê; a tela gravou «CPF» sem número em pessoas do acervo, e a
#: volta é por aqui. Com regra: o número só vai com o tipo (o da pessoa ou o
#: pedido junto) — sem tipo, o CPF válido leva «CPF» e o resto se recusa —, o
#: CPF tem de fechar o dígito, e o tipo só se limpa onde não há número.
CAMPOS_DO_DOCUMENTO = ("documento_tipo", "documento_numero")
#: Os tipos de documento — os do <select> de `_pessoa_do_assento.html`.
TIPOS_DE_DOCUMENTO = ("CPF", "RG", "CNH", "PASSAPORTE", "OUTRO")
#: O que se corrige na pessoa. Sem endereço.
CAMPOS_DA_PESSOA_DO_ASSENTO = (
    "nome", "nome_pos", "sexo", "profissao", "nacionalidade", "naturalidade_cidade",
    "naturalidade_uf", "naturalidade_pais", "data_nascimento", "estado_civil",
    "idade_no_fato", *CAMPOS_DO_DOCUMENTO)
#: O teto das pessoas por proposta: quem confere lê todas.
LIMITE_DE_PESSOAS = 10
#: O nome do titular é o do assento: corrige-se no campo do assento.
PAPEIS_QUE_LEVAM_O_NOME = ("REGISTRADO", "FALECIDO")


def _fora_da_matricula(matricula: str, campos: dict) -> list[str]:
    """O que o pedido deixaria diferente da matrícula do assento. Só calcula.

    A matrícula não muda por esta fila: a correção do livro, do termo e da
    folha serve para o assento passar a bater com ela (a folha «137v» que é
    137). Matrícula que não se lê, ou com o dígito errado, não é régua.
    """
    import rc_matricula as RM
    c = RM.confere(matricula)
    if not c["ok"]:
        return ["a matrícula do assento não confere, e não serve de régua"]
    p = c["partes"]
    saida = []
    for nome, parte, rotulo in (("livro_volume", "livro", "o livro"),
                                ("numero", "termo", "o termo"), ("folha", "folha", "a folha")):
        if nome not in campos:
            continue
        digitos = "".join(x for x in str(campos[nome]) if x.isdigit())
        bate = bool(digitos) and int(digitos) == int(p[parte])
        if nome == "livro_volume" and bate:
            letra = next((x for x in str(campos[nome]).upper() if x.isalpha()), "")
            bate = not letra or letra == (p["livro_nome"] or "?")[:1].upper()
        if not bate:
            saida.append(f"{rotulo} pedido ({campos[nome]}) não é o da matrícula")
    return saida


def _sem_acento(texto: Any) -> str:
    """O texto em maiúscula, sem acento e com um espaço só, para comparar."""
    import unicodedata
    plano = unicodedata.normalize("NFKD", _corrido(texto).upper())
    return "".join(c for c in plano if not unicodedata.combining(c))


def _dia_iso(texto: str, rotulo: str, recusas: list[str]) -> str | None:
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        recusas.append(f"{rotulo}: a data vai no formato AAAA-MM-DD.")
        return None


def _sexo_limpo(texto: str, rotulo: str, recusas: list[str]) -> str | None:
    import rc_assento as RC
    try:
        letra = RC._sexo_da_pessoa(texto)
    except RC.RcError as erro:
        recusas.append(f"{rotulo}: {erro}")
        return None
    if not letra:
        recusas.append(f"{rotulo}: informe M ou F.")
    return letra


def _inteiro(texto: str, rotulo: str, recusas: list[str]) -> int | None:
    if texto.isdigit() and int(texto) > 0:
        return int(texto)
    recusas.append(f"{rotulo}: informe um número.")
    return None


class DadosDoAssento(Tipo):
    """Corrige dado de transcrição do assento do acervo (Registro Civil).

    Só o assento ATIVO do acervo, e só os campos da lista. Quem executa é a
    MESMA função da tela de corrigir (`rc_assento.corrigir_informacoes`), com
    o motivo: a fila não tem regra própria de gravar. O assento lavrado por
    esta casa fica fora — ali se lavra a retificação ou a averbação.

    QUE O DADO CERTO É O DO LIVRO É AFIRMAÇÃO DO OFICIAL. A fila mostra o
    antes e o depois, e a conferência garante que só o que foi aprovado mudou.
    """

    chave = "RC_DADOS_DO_ASSENTO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Dado do assento do acervo (Registro Civil): corrigir a transcrição"
    descricao = ("Corrige o que a carga transcreveu errado no assento do acervo, conferido "
                 "com a imagem ou o livro. Campos em lista fechada; o teor, a matrícula, o "
                 "selo e os atos não mudam.")
    alvo_tabela = "rc_assentos"
    campos = (
        ("assento_id", "O assento (número do sistema)", "numero",
         "o número da ficha /rcpn/N"),
        *((nome, f"{rotulo} — o valor certo", "data" if nome == "data_fato" else "texto",
           "o código: 1 hospital, 2 outro estabelecimento de saúde, 3 domicílio, 5 outros, "
           "9 ignorado; em branco: não muda" if nome == CAMPO_ONDE_NASCEU
           else "em branco: não muda") for nome, rotulo in CAMPOS_DO_ASSENTO),
        ("pessoa_id", "Pessoa do assento (número do sistema), se a correção for nela",
         "numero", "em branco: a correção é no assento"),
        ("pessoa_campo", "Campo da pessoa", "texto",
         "um de: " + ", ".join(CAMPOS_DA_PESSOA_DO_ASSENTO)),
        ("pessoa_valor", "Valor certo do campo da pessoa", "texto", ""),
        ("livro_conferido", "Onde se conferiu no livro de papel (livro, folha, termo)", "texto",
         "obrigatório quando o assento não tem imagem no sistema"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        aid = _assento_id(pedido.get("assento_id"), "o assento", recusas)
        rotulos = dict(CAMPOS_DO_ASSENTO)
        # A LISTA É FECHADA: campo a mais recusa, em vez de sumir calado.
        conhecidos = {"assento_id", "pessoas", "pessoa_id", "pessoa_campo",
                      "pessoa_valor", "campos", "livro_conferido", *rotulos}
        estranhos = sorted(set(pedido) - conhecidos)
        pedidos = pedido.get("campos")
        if pedidos is not None and not isinstance(pedidos, dict):
            recusas.append("«campos» é um objeto campo: valor.")
            pedidos = {}
        pedidos = dict(pedidos or {})
        estranhos += sorted(set(pedidos) - set(rotulos))
        if estranhos:
            recusas.append("Fora da lista fechada: " + ", ".join(estranhos) + ".")
        campos: dict[str, Any] = {}
        for nome, rotulo in CAMPOS_DO_ASSENTO:
            valor = _txt(pedidos.get(nome, pedido.get(nome)))
            if valor is None:
                continue
            if nome == "data_fato":
                valor = _dia_iso(valor, rotulo, recusas)
            elif nome == "sexo":
                valor = _sexo_limpo(valor, rotulo, recusas)
            elif nome in ("numero", "folha"):
                valor = _inteiro(valor, rotulo, recusas)
            elif nome == "cor_raca":
                valor = _cor_da_lista(valor)
            elif nome == CAMPO_ONDE_NASCEU:
                valor = _onde_nasceu_da_lista(valor, recusas)
            if valor is not None:
                campos[nome] = valor
        pessoas = self._pessoas(pedido, recusas)
        if not campos and not pessoas and not recusas:
            recusas.append("Diga o que corrigir: nenhum campo veio com valor.")
        if "nome" in campos and pessoas:
            recusas.append("O nome do assento e a pessoa vão em propostas separadas: o nome "
                           "do titular acompanha o do assento.")
        return {"assento_id": aid, "campos": campos, "pessoas": pessoas,
                "livro_conferido": _corrido(pedido.get("livro_conferido"))[:200] or None}, recusas

    def _pessoas(self, pedido, recusas) -> dict[str, dict]:
        lista = pedido.get("pessoas")
        if lista is None:
            lista = []
            if any(_txt(pedido.get(k)) for k in ("pessoa_id", "pessoa_campo", "pessoa_valor")):
                lista = [{"pessoa_id": pedido.get("pessoa_id"),
                          "campos": {str(pedido.get("pessoa_campo") or "").strip():
                                     pedido.get("pessoa_valor")}}]
        if not isinstance(lista, list) or len(lista) > LIMITE_DE_PESSOAS:
            recusas.append(f"«pessoas» é uma lista de até {LIMITE_DE_PESSOAS}.")
            return {}
        saida: dict[str, dict] = {}
        for item in lista:
            if not isinstance(item, dict) or set(item) - {"pessoa_id", "campos"}:
                recusas.append("Cada pessoa leva só pessoa_id e campos.")
                continue
            ids, ruins = _ids(item.get("pessoa_id"))
            campos = item.get("campos")
            if ruins or len(ids) != 1 or not isinstance(campos, dict) or not campos:
                recusas.append("Cada pessoa leva pessoa_id (número do sistema) e campos.")
                continue
            limpos: dict[str, Any] = {}
            for nome, valor in campos.items():
                if nome not in CAMPOS_DA_PESSOA_DO_ASSENTO:
                    recusas.append(f"Fora da lista fechada da pessoa: {nome or '(vazio)'}.")
                    continue
                valor = _txt(valor)
                if valor is None and nome == "documento_tipo":
                    limpos[nome] = ""          # limpar: a conferência vê se há número
                    continue
                if valor is None:
                    recusas.append(f"Pessoa {ids[0]}: diga o valor certo de {nome}.")
                    continue
                if nome == "documento_tipo":
                    valor = valor.upper()
                    if valor not in TIPOS_DE_DOCUMENTO:
                        recusas.append(f"Pessoa {ids[0]}: o tipo de documento é um de "
                                       f"{', '.join(TIPOS_DE_DOCUMENTO)} (ou vazio, para "
                                       "limpar).")
                        continue
                if nome == "data_nascimento":
                    valor = _dia_iso(valor, f"Pessoa {ids[0]}", recusas)
                elif nome == "sexo":
                    valor = _sexo_limpo(valor, f"Pessoa {ids[0]}", recusas)
                if valor is not None:
                    limpos[nome] = valor
            if str(ids[0]) in saida:
                recusas.append(f"A pessoa {ids[0]} veio duas vezes.")
            elif limpos:
                saida[str(ids[0])] = limpos
        return saida

    def ler_antes(self, bd, parametros, *, travar):
        aid = int(parametros["assento_id"])
        ficha = _ficha_do_assento(bd, aid, travar=travar)
        if ficha is None:
            return {"assento_id": aid, "assento": None, "valores": {}, "pessoas": {}}
        r = bd.um("SELECT nome, data_fato, regime_bens, cor_raca, dados_json, "
                  "ibge_local_nascimento FROM rc_assentos WHERE id = %s", (aid,))
        dados = _ler_json(r["dados_json"], {})
        ato = bd.um("SELECT folha FROM rc_atos WHERE assento_id = %s AND tipo = 'REGISTRO' "
                    "ORDER BY id LIMIT 1", (aid,))
        folha = ato["folha"] if ato else dados.get("folha")
        valores = {"nome": _txt(r["nome"]), "data_fato": (_txt(r["data_fato"]) or "")[:10] or None,
                   "sexo": dados.get("sexo"), "regime_bens": _txt(r["regime_bens"]),
                   "livro_volume": ficha["livro_volume"], "numero": ficha["numero"],
                   "folha": _txt(folha), "cor_raca": _txt(r["cor_raca"])}
        if CAMPO_ONDE_NASCEU in (parametros.get("campos") or {}):
            valores[CAMPO_ONDE_NASCEU] = _txt(r["ibge_local_nascimento"])
        trava = " FOR UPDATE" if travar else ""
        colunas = ", ".join(CAMPOS_DA_PESSOA_DO_ASSENTO)
        # O DOCUMENTO SÓ DE QUEM A PROPOSTA MEXE: das outras pessoas a proposta
        # guarda uma impressão, e a aprovação percebe se mudou sem copiar o CPF.
        com_documento = {pid for pid, m in (parametros.get("pessoas") or {}).items()
                         if any(c in m for c in CAMPOS_DO_DOCUMENTO)}
        pessoas = {}
        for p in bd.ler(f"SELECT id, papel, {colunas} FROM rc_pessoas "
                        f"WHERE assento_id = %s ORDER BY id{trava}", (aid,)):
            pid = str(p["id"])
            pessoas[pid] = {"papel": str(p["papel"] or ""),
                            **{c: _txt(p[c]) for c in CAMPOS_DA_PESSOA_DO_ASSENTO
                               if c not in CAMPOS_DO_DOCUMENTO or pid in com_documento}}
            if pid not in com_documento:
                pessoas[pid]["documento"] = _impressao(
                    "|".join(_txt(p[c]) or "" for c in CAMPOS_DO_DOCUMENTO))
        return {"assento_id": aid, "assento": ficha, "valores": valores, "pessoas": pessoas,
                "cor_do_eoficio": _txt(dados.get("strRacaCor"))}

    def conferir_pedido(self, bd, parametros, antes):
        recusas: list[str] = []
        avisos: list[str] = []
        aid, a = parametros["assento_id"], antes["assento"]
        if a is None:
            return parametros, [f"O assento {aid} não existe."], avisos
        if a["situacao"] != REGISTRO_ATIVO:
            recusas.append(f"O assento {aid} está {a['situacao']}: esta correção só trata o "
                           "assento ATIVO.")
        if a["origem"] not in ORIGENS_DO_ACERVO_RCPN:
            recusas.append(f"O assento {aid} não é do acervo (origem {a['origem'] or '—'}): o "
                           "que esta casa lavrou se corrige por retificação ou averbação.")
        campos, pessoas = dict(parametros["campos"]), {
            k: dict(v) for k, v in parametros["pessoas"].items()}
        for nome in list(campos):
            # O QUE JÁ ESTÁ CERTO SAI do pedido.
            if str(antes["valores"].get(nome) or "") == str(campos[nome]):
                del campos[nome]
        if a["matricula"] and any(n in campos for n in CAMPOS_QUE_COMPOEM_A_MATRICULA):
            for frase in _fora_da_matricula(a["matricula"], campos):
                recusas.append(f"O assento {aid} tem matrícula, e ela não muda por esta fila: "
                               f"{frase}. Confira no livro e corrija pela tela.")
        if campos.get("regime_bens"):
            import rc_assento as RC
            if a["especie"].upper() not in RC.ESPECIES_DE_CASAMENTO | {"UNIAO_ESTAVEL"}:
                recusas.append("Só o casamento e a união estável têm regime de bens.")
        if "cor_raca" in campos:
            self._conferir_cor(campos["cor_raca"], a, antes, recusas, avisos)
        if CAMPO_ONDE_NASCEU in campos:
            self._conferir_onde_nasceu(bd, campos[CAMPO_ONDE_NASCEU], aid, a, recusas, avisos)
        for pid, mudar in list(pessoas.items()):
            p = antes["pessoas"].get(pid)
            if p is None:
                recusas.append(f"A pessoa {pid} não é do assento {aid}.")
                continue
            for nome in list(mudar):
                if str(p.get(nome) or "") == str(mudar[nome]):
                    del mudar[nome]
            _conferir_documento(pid, p, mudar, recusas)
            if "nome" in mudar and p["papel"] in PAPEIS_QUE_LEVAM_O_NOME:
                recusas.append(f"A pessoa {pid} é o titular: corrija o nome no campo do "
                               "assento, que leva o dela junto.")
            if not mudar:
                del pessoas[pid]
            elif any(q["papel"] == p["papel"] and not q["nome"]
                     for k, q in antes["pessoas"].items() if int(k) < int(pid)):
                recusas.append(f"Há outra pessoa {p['papel']} sem nome antes da {pid}: "
                               "corrija pela tela.")
        if not recusas and not campos and not pessoas:
            recusas.append("O valor pedido já é o que está no sistema.")
        # O NOME ANTIGO NO TERMO: trocar só a ficha deixaria o assento dizendo
        # uma coisa e o termo, outra. Os dois se corrigem juntos, pela tela.
        antigos = [antes["valores"].get("nome")] if "nome" in campos else []
        antigos += [antes["pessoas"][pid].get("nome") for pid, m in pessoas.items()
                    if "nome" in m and pid in antes["pessoas"]]
        teor = _sem_acento(bd.valor("SELECT teor FROM rc_assentos WHERE id = %s", (aid,)))
        if any(n and _sem_acento(n) in teor for n in antigos):
            recusas.append(f"O nome que sairia da ficha está escrito no termo do assento {aid}: "
                           "corrija os dois juntos, pela tela.")
        if not a["digitalizacao"] and not parametros.get("livro_conferido"):
            recusas.append(f"O assento {aid} não tem imagem do livro no sistema: diga onde se "
                           "conferiu no livro de papel (livro, folha e termo).")
        if not recusas:
            frases = {f"{t}.{c}": f for t, c, f in VINCULOS_DO_ASSENTO}
            for onde, n in sorted(a["vinculos"].items()):
                avisos.append(f"O assento {aid} tem {frases[onde]} ({n}): confira o que já "
                              "saiu com o dado antigo.")
            if not a["digitalizacao"]:
                avisos.append(f"O assento {aid} não tem imagem do livro no sistema; conferido, "
                              f"segundo a proposta, em: {parametros['livro_conferido']}. "
                              "Confira no livro de papel antes de aprovar.")
            avisos.append("O teor e a matrícula não mudam. Se o termo transcrito traz o mesmo "
                          "erro, corrija-o pela tela. Não avisa a CRC nem o SIRC.")
        return {**parametros, "campos": campos, "pessoas": pessoas}, recusas, avisos

    @staticmethod
    def _conferir_cor(cor, a, antes, recusas, avisos) -> None:
        """A cor da lista, ou o valor do acervo onde a cor foi apagada. Só lê."""
        import rc_assento as RC
        especie = a["especie"].upper()
        if "cor_raca" not in RC.CAMPOS_DO_TERMO_POR_ESPECIE.get(especie, ()):
            recusas.append(f"O assento de {especie.lower()} não tem cor ou raça.")
            return
        eoficio = antes.get("cor_do_eoficio")
        if cor not in RC.CORES_E_RACAS:
            # O VALOR DO ACERVO SÓ VOLTA ONDE A COR FOI APAGADA: trocar uma cor
            # gravada por outra fora da lista é inventar, e a CRC a recusa.
            if antes["valores"].get("cor_raca"):
                recusas.append(
                    f"A cor «{cor}» não está na lista ({', '.join(RC.CORES_E_RACAS)}). Fora "
                    "dela só se devolve o valor do acervo onde a cor foi apagada, e este "
                    f"assento tem «{antes['valores']['cor_raca']}».")
                return
            avisos.append(
                f"Devolve a cor «{cor}» como estava no acervo, fora da lista da CRC: a carga "
                "a manda como está. " + (
                    f"O E-Ofício diz «{eoficio}»." if eoficio else
                    "O E-Ofício não tem a cor deste assento: confira no livro."))
        elif eoficio and _sem_acento(eoficio) != cor:
            avisos.append(f"O E-Ofício diz «{eoficio}», e a proposta, «{cor}»: confira no "
                          "livro antes de aprovar.")

    @staticmethod
    def _conferir_onde_nasceu(bd, codigo, aid, a, recusas, avisos) -> None:
        """Só o nascimento, e com o lugar que a ficha já escreve à vista. Só lê."""
        import rc_assento as RC
        from rc_campos_do_acervo import codigo_ibge_do_local_escrito
        especie = a["especie"].upper()
        if "ibge_local_nascimento" not in RC.CAMPOS_DO_IBGE_POR_ESPECIE.get(especie, ()):
            recusas.append(f"O assento de {especie.lower()} não tem «Onde nasceu».")
            return
        if codigo == "9":
            avisos.append("«Ignorado» não destrava a remessa: o SIRC recusa o nascimento sem "
                          "dizer se foi em estabelecimento de saúde ou fora dele.")
        escrito = _txt(bd.valor("SELECT local_fato_nome FROM rc_assentos WHERE id = %s", (aid,)))
        if not escrito:
            return
        pelo_texto = codigo_ibge_do_local_escrito(escrito)
        if pelo_texto is not None and str(pelo_texto) != codigo:
            avisos.append(f"A ficha diz «{escrito[:80]}», que o sistema lê como "
                          f"{_onde_nasceu_por_extenso(pelo_texto)}, e a proposta diz "
                          f"{_onde_nasceu_por_extenso(codigo)}: confira no livro antes de "
                          "aprovar.")
        else:
            avisos.append(f"O lugar escrito na ficha: «{escrito[:80]}».")

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"campos": dict(parametros["campos"]),
                "pessoas": {k: dict(v) for k, v in parametros["pessoas"].items()}}

    def alvos(self, parametros, antes):
        return [int(parametros["assento_id"])], []

    def resumo(self, parametros, antes, depois):
        rotulos = dict(CAMPOS_DO_ASSENTO)
        partes = [rotulos[n].lower() for n in depois["campos"]]
        partes += [f"{c} da pessoa {pid}" for pid, m in depois["pessoas"].items() for c in m]
        aid = parametros["assento_id"]
        return (f"Corrigir {', '.join(partes)} do "
                f"{_rotulo_do_assento(aid, antes['assento'])}. O teor, a matrícula e os atos "
                "não mudam.")

    def mudancas(self, antes, depois, resultado):
        aid = int(antes["assento_id"])
        linhas = []
        if depois["campos"]:
            linhas.append({"tabela": "rc_assentos", "id": aid, "titulo_id": None,
                           "assento_id": aid, "rotulo": _rotulo_do_assento(aid, antes["assento"]),
                           "antes": {k: _a_vista(k, antes["valores"].get(k))
                                     for k in depois["campos"]},
                           "depois": {k: _a_vista(k, v) for k, v in depois["campos"].items()}})
        for pid, mudar in sorted(depois["pessoas"].items(), key=lambda x: int(x[0])):
            era = antes["pessoas"].get(pid) or {}
            linhas.append({"tabela": "rc_pessoas", "id": int(pid), "titulo_id": None,
                           "assento_id": aid, "rotulo": f"pessoa {pid} ({era.get('papel', '')})",
                           "antes": {k: era.get(k) for k in mudar}, "depois": dict(mudar)})
        return linhas

    def executar(self, bd, parametros, antes, depois, contexto):
        import rc_assento as RC
        aid = int(parametros["assento_id"])
        campos = dict(depois["campos"])
        diretos: list[str] = []
        # A COR VAI DIRETO, COM O ANTES NO WHERE: a função da tela recusa a cor
        # fora da lista, e o valor do acervo que se devolve é justamente esse.
        if "cor_raca" in campos:
            feito_cor = bd.escrever(
                """UPDATE rc_assentos SET cor_raca = %s
                    WHERE id = %s AND COALESCE(TRIM(cor_raca), '') = %s RETURNING id""",
                (campos.pop("cor_raca"), aid, antes["valores"].get("cor_raca") or ""))
            if not feito_cor:
                raise _Falha(f"o assento {aid} mudou no meio da execução — nada foi gravado")
            diretos.append("cor_raca")
        # «ONDE NASCEU» É DA MESMA FUNÇÃO QUE A TELA USA, e não da de corrigir: é
        # `anotar_para_o_ibge` que confere o código e a espécie. A linha está
        # presa desde a releitura do «antes», na mesma transação.
        if CAMPO_ONDE_NASCEU in campos:
            try:
                RC.anotar_para_o_ibge(bd, aid,
                                      local_nascimento=campos.pop(CAMPO_ONDE_NASCEU))
            except RC.RcError as erro:
                raise _Falha(f"a correção foi recusada pelo sistema: {erro}") from erro
            diretos.append(CAMPO_ONDE_NASCEU)
        if diretos and not campos and not depois["pessoas"]:
            return {"assento_id": aid, "campos": diretos}
        # A CORREÇÃO ACHA A PESSOA PELA POSIÇÃO NO PAPEL: as anteriores do mesmo
        # papel vão com o próprio nome (não mudam), para a conta bater.
        pessoas: list[dict] = []
        por_papel: dict[str, list[str]] = {}
        for pid in antes["pessoas"]:                  # já na ordem do id
            por_papel.setdefault(antes["pessoas"][pid]["papel"], []).append(pid)
        for papel, ids in por_papel.items():
            alvo = [i for i, pid in enumerate(ids) if pid in depois["pessoas"]]
            for pid in ids[:alvo[-1] + 1] if alvo else []:
                pessoas.append({"papel": papel,
                                **({"nome": antes["pessoas"][pid]["nome"]}
                                   if pid not in depois["pessoas"] else depois["pessoas"][pid])})
        try:
            feito = RC.corrigir_informacoes(
                bd, aid, motivo=(f"{contexto['motivo']} — correção de ofício "
                                 f"{_numero(contexto['numero'])}, aprovada pelo oficial."),
                agora=contexto["agora"], usuario=contexto["quem"],
                pessoas=pessoas or None, **campos)
        except RC.RcError as erro:
            raise _Falha(f"a correção foi recusada pelo sistema: {erro}") from erro
        return {"assento_id": aid, "campos": sorted({*feito["campos"], *diretos})}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        aid = int(parametros["assento_id"])
        agora = self.ler_antes(bd, parametros, travar=False)
        if agora["assento"] is None:
            return [f"o assento {aid} sumiu"]
        problemas = []
        for nome, era in antes["valores"].items():
            quer = depois["campos"].get(nome, era)
            if str(agora["valores"][nome] or "") != str(quer or ""):
                problemas.append(f"o assento {aid} não ficou como aprovado em {nome}")
        for chave in ("situacao", "matricula", "origem", "data_ato", "teor", "digitalizacao",
                      "gemeos", "cancelado"):
            if agora["assento"][chave] != antes["assento"][chave]:
                problemas.append(f"o assento {aid} mudou em {chave} — isso não foi aprovado")
        if set(agora["pessoas"]) != set(antes["pessoas"]):
            problemas.append(f"o assento {aid} ganhou ou perdeu pessoa")
        titular = depois["campos"].get("nome")
        for pid, era in antes["pessoas"].items():
            fica = {k: (None if v == "" else v)
                    for k, v in dict(era, **depois["pessoas"].get(pid, {})).items()}
            hoje = agora["pessoas"].get(pid)
            if hoje is None:
                continue
            if titular and era["papel"] in PAPEIS_QUE_LEVAM_O_NOME:
                fica["nome"] = hoje["nome"] if hoje["nome"] in (titular, era["nome"]) else titular
            if hoje != fica:
                problemas.append(f"a pessoa {pid} não ficou como aprovado")
        for antigo, novo in zip(antes["assento"]["atos"], agora["assento"]["atos"]):
            if antigo != novo:
                problemas.append(f"o ato {antigo['id']} mudou — isso não foi aprovado")
        if len(antes["assento"]["atos"]) != len(agora["assento"]["atos"]):
            problemas.append(f"o assento {aid} ganhou ou perdeu ato")
        return problemas


def _onde_nasceu_da_lista(valor: str, recusas: list[str]) -> str | None:
    """O código do catálogo do IBGE, como texto. Só calcula."""
    import ibge_remessa as IBGE
    if valor in {str(c) for c in IBGE.LOCAL_DO_NASCIMENTO}:
        return valor
    recusas.append(f"«Onde nasceu»: «{valor[:80]}» não é um dos códigos ("
                   + ", ".join(f"{c} = {r}" for c, r in IBGE.LOCAL_DO_NASCIMENTO.items())
                   + ").")
    return None


def _onde_nasceu_por_extenso(codigo: Any) -> str:
    """«1 (hospital)». O que está fora do catálogo sai como está. Só calcula."""
    import ibge_remessa as IBGE
    texto = str(codigo)
    nome = {str(c): r for c, r in IBGE.LOCAL_DO_NASCIMENTO.items()}.get(texto)
    return f"{texto} ({nome})" if nome else texto


def _a_vista(campo: str, valor: Any) -> Any:
    """O valor como quem aprova o lê: o código de «Onde nasceu» vai com o nome."""
    if campo == CAMPO_ONDE_NASCEU and valor is not None:
        return _onde_nasceu_por_extenso(valor)
    return valor


def _cor_da_lista(valor: str) -> str:
    """A chave da lista (`BRANCA`) quando o pedido é uma das cores, com ou sem
    acento e em qualquer caixa; senão, o valor como veio. Só calcula."""
    import rc_assento as RC
    chave = _sem_acento(valor)
    if chave in RC.CORES_E_RACAS:
        return chave
    por_rotulo = {_sem_acento(r): c for c, r in RC.CORES_E_RACAS.items()}
    return por_rotulo.get(chave, valor)


def _conferir_documento(pid: str, p: dict, mudar: dict, recusas: list[str]) -> None:
    """A regra do documento da pessoa (T061). Só lê o que já foi lido."""
    if not any(c in mudar for c in CAMPOS_DO_DOCUMENTO):
        return
    import cpf_cnpj
    import rc_assento as RC
    tipo = mudar.get("documento_tipo", p.get("documento_tipo")) or ""
    numero = mudar.get("documento_numero", p.get("documento_numero")) or ""
    # O NÚMERO SEM TIPO (titular, 10/12/2026): o CPF se reconhece e leva o tipo
    # junto na proposta; o resto se recusa — a mesma regra da tela.
    if "documento_numero" in mudar and numero and not tipo:
        try:
            tipo = mudar["documento_tipo"] = RC.tipo_do_numero_sem_tipo(numero)
        except RC.RcError as erro:
            recusas.append(f"A pessoa {pid}: {erro}")
            return
    if "documento_tipo" in mudar and not mudar["documento_tipo"] and numero:
        recusas.append(f"A pessoa {pid} tem número de documento: o tipo não se limpa "
                       "enquanto houver número.")
    if "documento_tipo" in mudar and mudar["documento_tipo"] and not numero:
        recusas.append(f"A pessoa {pid} não tem número de documento: sem número, o tipo não "
                       "se grava. Mande o número na mesma proposta.")
    if (tipo.upper() == "CPF" and numero
            and ("documento_numero" in mudar or "documento_tipo" in mudar)
            and not cpf_cnpj.cpf_valido(numero)):
        recusas.append(f"A pessoa {pid}: o CPF pedido não fecha o dígito verificador.")


# ------------------ 10. a natureza da averbação do acervo (RCPN)

#: De onde vem o ATO do acervo — `gestor_conferencia.ORIGENS_DO_ACERVO`,
#: copiada (o teste exige as duas iguais): o lançamento do livro de papel
#: (ACERVO) entra, e o assento do acervo pode ter ato lavrado aqui depois.
ORIGENS_DO_ACERVO_DO_ATO = ("EOFICIO", "ARQUIVO", "IMPORTACAO", "ACERVO")


def _naturezas_da_averbacao() -> dict[str, str]:
    """As naturezas da averbação civil: código → rótulo. Só calcula."""
    import ato_selado
    return {n["codigo_form"]: n["rotulo"] for n in ato_selado.NATUREZAS_AVERBACAO_CIVIL}


class NaturezaDaAverbacao(Tipo):
    """Corrige a natureza (`rc_atos.natureza`) da averbação do acervo.

    A NATUREZA DIZ À CERTIDÃO O QUE NÃO SE TRANSCREVE: a averbação de
    reconhecimento de filiação sai mencionada, e não transcrita, no breve
    relato (Lei 8.560/1992, art. 6º; `rc_assento.NATUREZAS_SIGILOSAS`). A
    averbação transcrita do acervo com a natureza errada, ou sem ela, imprime
    o que a lei manda calar — ou cala o que deveria sair.

    Só a averbação do acervo, de assento ATIVO, e só a natureza: o teor, a
    data e o selo do ato não mudam. A averbação lavrada nesta casa fica fora —
    a natureza dela é a da lavratura, e o selo já a disse ao Tribunal.
    """

    chave = "RC_NATUREZA_DA_AVERBACAO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Natureza da averbação do acervo (Registro Civil): corrigir"
    descricao = ("A averbação transcrita do acervo com a natureza errada, ou sem ela, "
                 "ganha a certa. A natureza decide o que a certidão em breve relato "
                 "transcreve. O teor, a data e o selo do ato não mudam.")
    alvo_tabela = "rc_atos"
    campos = (
        ("ato_id", "A averbação (número do ato no sistema)", "numero",
         "o número do ato na ficha do assento"),
        ("natureza", "A natureza certa (o código)", "texto",
         "o código da lista da averbação civil (`ato_selado.NATUREZAS_AVERBACAO_CIVIL`): "
         "cpf_347, alteracao_nome, retificacao, reconhecimento_filiacao, outra…"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        ids, ruins = _ids(pedido.get("ato_id"))
        if ruins or len(ids) != 1:
            recusas.append("Informe UMA averbação, pelo número do ato no sistema.")
        natureza = (_txt(pedido.get("natureza")) or "").lower()
        naturezas = _naturezas_da_averbacao()
        if natureza not in naturezas:
            recusas.append("A natureza é uma de: " + ", ".join(naturezas) + ".")
        return {"ato_id": ids[0] if len(ids) == 1 and not ruins else None,
                "natureza": natureza}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        trava = " FOR UPDATE" if travar else ""
        aid = int(parametros["ato_id"])
        a = bd.um(f"""SELECT id, assento_id, tipo, natureza, origem, selo, data_ato, teor
                        FROM rc_atos WHERE id = %s{trava}""", (aid,))
        if a is None:
            return {"ato_id": aid, "ato": None, "assento": None}
        s = bd.um(f"""SELECT id, serie, especie, numero, livro_volume, situacao
                        FROM rc_assentos WHERE id = %s{trava}""", (int(a["assento_id"]),))
        ato = {"id": int(a["id"]), "assento_id": int(a["assento_id"]),
               "tipo": str(a["tipo"] or ""), "natureza": _txt(a["natureza"]),
               "origem": str(a["origem"] or ""), "selo": _txt(a["selo"]),
               "data_ato": _txt(a["data_ato"]), "teor": _impressao(a["teor"])}
        assento = None if s is None else {
            "serie": str(s["serie"] or ""), "especie": str(s["especie"] or ""),
            "numero": s["numero"], "livro_volume": _txt(s["livro_volume"]),
            "situacao": str(s["situacao"] or "")}
        return {"ato_id": aid, "ato": ato, "assento": assento}

    def conferir_pedido(self, bd, parametros, antes):
        import rc_assento as RC
        recusas: list[str] = []
        avisos: list[str] = []
        aid, ato, s = parametros["ato_id"], antes["ato"], antes["assento"]
        if ato is None:
            return parametros, [f"O ato {aid} não existe."], avisos
        if ato["tipo"] != "AVERBACAO":
            recusas.append(f"O ato {aid} é {ato['tipo'] or '—'}, e não averbação: só a "
                           "averbação tem natureza.")
        if ato["origem"] not in ORIGENS_DO_ACERVO_DO_ATO:
            recusas.append(f"O ato {aid} não é do acervo (origem {ato['origem'] or '—'}): a "
                           "averbação lavrada nesta casa se corrige por retificação.")
        if s is None or s["situacao"] != REGISTRO_ATIVO:
            recusas.append(f"O assento do ato {aid} está {(s or {}).get('situacao') or '—'}: "
                           "esta correção só trata o assento ATIVO.")
        naturezas = _naturezas_da_averbacao()
        de, para = ato["natureza"], parametros["natureza"]
        # DE/PARA NA LISTA: a averbação do acervo pode vir SEM natureza (a carga
        # não a exigia), e é exatamente ela que se corrige; outra palavra não.
        if de is not None and de not in naturezas:
            recusas.append(f"A natureza atual do ato {aid} («{de}») não é da lista: o "
                           "oficial decide fora da fila.")
        if de == para:
            recusas.append(f"O ato {aid} já tem a natureza «{para}».")
        if not recusas:
            if para in RC.NATUREZAS_SIGILOSAS:
                avisos.append(
                    "Com esta natureza, a certidão em breve relato deixa de transcrever a "
                    "averbação: ela é só mencionada (Lei 8.560/1992, art. 6º). Confira no "
                    "livro que a averbação é mesmo de reconhecimento de filiação.")
            if de in RC.NATUREZAS_SIGILOSAS:
                avisos.append(
                    "A averbação deixa de ser de reconhecimento de filiação: a certidão em "
                    "breve relato passa a transcrevê-la. Confira no livro antes de aprovar.")
            avisos.append("O teor, a data e o selo do ato não mudam, e nada se avisa à CRC "
                          "nem ao SIRC. Certidão já emitida continua como saiu.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"natureza": parametros["natureza"]}

    def alvos(self, parametros, antes):
        return [int(parametros["ato_id"])], []

    def _rotulo(self, antes) -> str:
        ato = antes["ato"] or {}
        return (f"averbação {antes['ato_id']} do "
                f"{_rotulo_do_assento(ato.get('assento_id'), antes['assento'])}")

    def resumo(self, parametros, antes, depois):
        de = antes["ato"]["natureza"] if antes["ato"] else None
        return (f"Mudar a natureza da {self._rotulo(antes)}: «{de or 'sem natureza'}» → "
                f"«{depois['natureza']}». O teor, a data e o selo não mudam.")

    def mudancas(self, antes, depois, resultado):
        ato = antes["ato"] or {}
        return [{"tabela": "rc_atos", "id": int(antes["ato_id"]), "titulo_id": None,
                 "assento_id": ato.get("assento_id"), "rotulo": self._rotulo(antes),
                 "antes": {"natureza": ato.get("natureza")},
                 "depois": {"natureza": depois["natureza"]}}]

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = int(parametros["ato_id"])
        feito = bd.escrever(
            """UPDATE rc_atos SET natureza = %s
                WHERE id = %s AND tipo = 'AVERBACAO' AND COALESCE(natureza, '') = %s
            RETURNING id""",
            (depois["natureza"], aid, antes["ato"]["natureza"] or ""))
        if not feito:
            raise _Falha(f"o ato {aid} mudou no meio da execução — nada foi gravado")
        return {"ato_id": aid, "natureza_antes": antes["ato"]["natureza"],
                "natureza_depois": depois["natureza"]}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        agora = self.ler_antes(bd, parametros, travar=False)
        aid = int(parametros["ato_id"])
        if agora["ato"] is None:
            return [f"o ato {aid} sumiu"]
        problemas = []
        if agora["ato"]["natureza"] != depois["natureza"]:
            problemas.append(f"o ato {aid} não ficou com a natureza {depois['natureza']}")
        for chave in ("assento_id", "tipo", "origem", "selo", "data_ato", "teor"):
            if agora["ato"][chave] != antes["ato"][chave]:
                problemas.append(f"o ato {aid} mudou em {chave} — só a natureza mudaria")
        if agora["assento"] != antes["assento"]:
            problemas.append(f"o assento do ato {aid} mudou — isso não foi aprovado")
        return problemas


# ------------- 11. o ato que o script da margem gravou por engano (RCPN)
#
# DECISÃO DO TITULAR, 15/12/2026 (D3, «régua estreita»): os scripts da margem
# (`lancar_margem`, de 10/11/2026, e `atos_a_margem_do_acervo`, de 09/11/2026)
# copiaram para a ficha, como averbação, o que estava escrito na margem do
# livro. Em cerca de 263 fichas a cópia é só a «obs» da própria lavratura. O
# ato sai pela fila — um ato por proposta —, e o oficial aprova em LOTE, com
# uma afirmação só. A regra de quem se apoia no ato é a do PR #827
# (`rc_ato_do_script.py`), copiada para cá: esta fila não depende dele.

#: Quem gravou o ato, nas palavras dos dois scripts da margem.
CRIADORES_DO_SCRIPT_DA_MARGEM = ("lancar_margem", "atos_a_margem")
#: A chave de origem dos atos da margem copiados pelos scripts.
CHAVE_DO_SCRIPT_DA_MARGEM = "ACERVO_TRANSCRITO:MARGEM:"
#: Onde um ato do RCPN é apontado por (tabela, id) — o que não é chave
#: estrangeira de verdade: (tabela, coluna da tabela, coluna do id). A chave
#: estrangeira o banco diz (`_chaves_estrangeiras_do_ato`).
VINCULOS_DO_ATO: tuple[tuple[str, str, str], ...] = (
    ("sd_selos", "tabela", "ato_id"),
    ("sd_selos_retificacoes", "tabela", "ato_id"),
    ("cx_item_do_ato", "tabela", "ato_id"),
    ("cx_selo_aguardando", "tabela", "ato_id"),
    ("cx_selo_coberturas", "tabela", "ato_id"),
    ("cx_selo_creditos", "tabela", "ato_id"),
    ("cx_selo_creditos", "usado_por_tabela", "usado_por_ato_id"),
    ("cx_selo_liberacoes", "tabela", "ato_id"),
    ("cx_deposito_usos", "tabela", "ato_id"),
    ("pp_folhas", "tabela", "ato_id"),
    ("pp_movimentos", "tabela", "ato_id"),
    ("rc_checklists", "tabela", "ato_id"),
    ("ge_leituras", "tabela", "ato_id"),
    ("pld_casos", "tabela", "ato_id"),
    ("nu_lugares", "tabela", "referencia"),
    ("at_certidoes", "tabela", "registro_id"),
)
#: Quanto do começo do teor se procura no texto da certidão.
TRECHO_DA_CERTIDAO = 40
#: O que a tela do lote mostra de cada ato tirado (o resto vai na auditoria).
CAMPOS_DO_ATO_NA_TELA = ("tipo", "data_ato", "teor", "criado_por")

_NOME_DE_COLUNA = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


def _instante(texto: Any) -> str:
    """O ISO com «T», para comparar a data do banco com a do ato."""
    return str(texto or "").strip().replace(" ", "T")


def _do_script_da_margem(linha: dict) -> bool:
    criado_por = str(linha.get("criado_por") or "").strip()
    chave = str(linha.get("origem_chave") or "").strip()
    return (any(criado_por.startswith(c) for c in CRIADORES_DO_SCRIPT_DA_MARGEM)
            or chave.startswith(CHAVE_DO_SCRIPT_DA_MARGEM))


def _valor_da_linha(valor: Any) -> Any:
    """O valor da coluna como o JSON da proposta o guarda (e a comparação o vê)."""
    if valor is None or isinstance(valor, (bool, int, str)):
        return valor
    return str(valor)


def _linha_do_ato(bd, ato_id: int, *, travar: bool) -> dict | None:
    """A linha INTEIRA de `rc_atos` (todas as colunas). Só LÊ (e prende)."""
    trava = " FOR UPDATE" if travar else ""
    r = bd.um(f"SELECT * FROM rc_atos WHERE id = %s{trava}", (int(ato_id),))
    return None if r is None else {k: _valor_da_linha(v) for k, v in dict(r).items()}


def _colunas_dos_atos(bd) -> list[str]:
    return sorted(r["column_name"] for r in bd.ler(
        """SELECT column_name FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'rc_atos'"""))


def _chaves_estrangeiras_do_ato(bd) -> list[tuple[str, str]]:
    """As (tabela, coluna) que o banco diz apontar para `rc_atos`."""
    return [(r["tabela"], r["coluna"]) for r in bd.ler(
        """SELECT c.conrelid::regclass::text AS tabela, a.attname AS coluna
             FROM pg_constraint c
             JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1]
            WHERE c.contype = 'f' AND c.confrelid = to_regclass('rc_atos')
              AND array_length(c.conkey, 1) = 1
            ORDER BY 1, 2""")]


def _vinculos_do_ato(bd, ato_id: int, assento_id: int) -> dict[str, int]:
    """O que aponta para o ato: {«tabela.coluna»: quantos}. Só LÊ.

    A regra do PR #827: as (tabela, id) de `VINCULOS_DO_ATO`, toda chave
    estrangeira para `rc_atos` que o banco tiver e a certidão das atribuições
    que lista o ato em `at_certidoes.atos_ids`."""
    achados: dict[str, int] = {}
    for tabela, col_tabela, col_id in VINCULOS_DO_ATO:   # os nomes saem da constante
        if not (bd.tem_tabela(tabela) and bd.tem_coluna(tabela, col_tabela)
                and bd.tem_coluna(tabela, col_id)):
            continue
        n = _contar(bd, f"SELECT count(*) FROM {tabela} WHERE {col_tabela} = 'rc_atos' "
                        f"AND {col_id} = %s", (int(ato_id),))
        if n:
            achados[f"{tabela}.{col_id}"] = achados.get(f"{tabela}.{col_id}", 0) + n
    for tabela, coluna in _chaves_estrangeiras_do_ato(bd):   # os nomes saem do catálogo do banco
        segura = '"' + coluna.replace('"', '""') + '"'
        n = _contar(bd, f"SELECT count(*) FROM {tabela} WHERE {segura} = %s", (int(ato_id),))
        if n:
            achados[f"{tabela}.{coluna}"] = n
    if bd.tem_tabela("at_certidoes") and bd.tem_coluna("at_certidoes", "atos_ids"):
        for r in bd.ler("""SELECT id, atos_ids FROM at_certidoes
                            WHERE tabela = 'rc_assentos' AND registro_id = %s
                              AND atos_ids IS NOT NULL ORDER BY id""", (int(assento_id),)):
            try:
                ids = {int(x) for x in (json.loads(r["atos_ids"]) or [])}
            except (TypeError, ValueError):
                continue
            if int(ato_id) in ids:
                achados["at_certidoes.atos_ids"] = achados.get("at_certidoes.atos_ids", 0) + 1
    return dict(sorted(achados.items()))


def _certidoes_depois_do_ato(bd, linha: dict) -> list[dict]:
    """As certidões do assento emitidas depois que o ato foi gravado, e se o
    texto guardado delas traz o começo do teor do ato. Só LÊ."""
    if not bd.tem_tabela("rc_certidoes"):
        return []
    desde = _instante(linha.get("criado_em"))
    trecho = _corrido(linha.get("teor")).lower()[:TRECHO_DA_CERTIDAO]
    saida = []
    for c in bd.ler("""SELECT id, numero, ano, teor, emitida_em, cancelada_em
                         FROM rc_certidoes WHERE assento_id = %s ORDER BY id""",
                    (int(linha["assento_id"]),)):
        if desde and _instante(c["emitida_em"]) < desde:
            continue
        saida.append({"id": int(c["id"]), "numero": c["numero"], "ano": c["ano"],
                      "emitida_em": _txt(c["emitida_em"]),
                      "cancelada": bool(_txt(c["cancelada_em"])),
                      "cita": bool(trecho) and trecho in _corrido(c["teor"]).lower()})
    return saida


def _envios_ao_sirc_depois_do_ato(bd, linha: dict) -> list[dict]:
    """O que foi ao SIRC (menos o REJEITADO) depois que o ato foi gravado: a
    alteração do assento (`rc_atos:<assento>:…`) e a inclusão dele. Só LÊ."""
    if not bd.tem_tabela("ge_envios"):
        return []
    aid = int(linha["assento_id"])
    desde = _instante(linha.get("criado_em"))
    saida = []
    for e in bd.ler(
            """SELECT id, referencia, situacao, registrado_em FROM ge_envios
                WHERE central = 'SIRC' AND COALESCE(situacao, '') <> 'REJEITADO'
                  AND (referencia LIKE %s OR referencia = %s OR referencia LIKE %s)
                ORDER BY registrado_em, id""",
            (f"rc_atos:{aid}:%", f"rc_assentos:{aid}", f"rc_assentos:{aid}:%")):
        if desde and _instante(e["registrado_em"]) <= desde:
            continue
        saida.append({"id": int(e["id"]), "referencia": str(e["referencia"] or ""),
                      "situacao": _txt(e["situacao"]),
                      "registrado_em": _txt(e["registrado_em"])})
    return saida


def _rotulo_do_ato(ato_id: Any, linha: dict | None, assento: dict | None) -> str:
    if not linha:
        return f"ato {ato_id}"
    return (f"{str(linha.get('tipo') or 'ato').lower()} {ato_id} de "
            f"{_data_br(linha.get('data_ato'))}, no "
            f"{_rotulo_do_assento(linha.get('assento_id'), assento)}")


def _assento_do_ato(bd, assento_id: Any, *, travar: bool) -> dict | None:
    trava = " FOR UPDATE" if travar else ""
    s = bd.um(f"""SELECT id, serie, especie, numero, livro_volume, situacao
                    FROM rc_assentos WHERE id = %s{trava}""", (int(assento_id),))
    return None if s is None else {
        "serie": str(s["serie"] or ""), "especie": str(s["especie"] or ""),
        "numero": s["numero"], "livro_volume": _txt(s["livro_volume"]),
        "situacao": str(s["situacao"] or "")}


class AtoDoScriptTirado(Tipo):
    """Tira da ficha o ato que o script da margem gravou por engano.

    O CASO (D3, 15/12/2026): a «obs» da lavratura, escrita na margem do livro,
    virou averbação na ficha pelo script `lancar_margem`. Nenhuma tela tirava
    esse ato.

    O EFEITO: a linha de `rc_atos` é APAGADA — o ato sai da ficha, da tela A,
    do robô da alteração, da remessa e das certidões, que leem `rc_atos`
    direto. A linha INTEIRA fica no «antes» da proposta e na auditoria
    (`CORRECAO_DE_OFICIO_EXECUTADA`), e o tipo inverso a devolve com o mesmo
    número.

    QUE O ATO É SÓ A «OBS» DA LAVRATURA É AFIRMAÇÃO DO OFICIAL. A
    pré-condição só garante que foi o script que gravou, que não é o registro,
    que não tem selo e que nada se apoia nele.
    """

    chave = "RC_ATO_DO_SCRIPT_TIRADO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Ato gravado pelo script da margem (Registro Civil): tirar da ficha"
    descricao = ("O ato que o script da margem (lancar_margem, atos_a_margem) gravou por "
                 "engano — a «obs» da lavratura que virou averbação — sai da ficha. A linha "
                 "inteira fica na proposta e na auditoria, e volta pelo tipo «devolver o "
                 "ato tirado».")
    alvo_tabela = "rc_atos"
    campos = (
        ("ato_id", "O ato gravado pelo script (número do ato no sistema)", "numero",
         "o número do ato na ficha do assento; um ato por proposta"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        ids, ruins = _ids(pedido.get("ato_id"))
        if ruins or len(ids) != 1:
            recusas.append("Informe UM ato, pelo número do ato no sistema.")
        return {"ato_id": ids[0] if len(ids) == 1 and not ruins else None}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        aid = int(parametros["ato_id"])
        linha = _linha_do_ato(bd, aid, travar=travar)
        if linha is None:
            return {"ato_id": aid, "linha": None, "assento": None, "vinculos": {},
                    "certidoes": [], "sirc": []}
        return {"ato_id": aid, "linha": linha,
                "assento": _assento_do_ato(bd, linha["assento_id"], travar=travar),
                "vinculos": _vinculos_do_ato(bd, aid, int(linha["assento_id"])),
                "certidoes": _certidoes_depois_do_ato(bd, linha),
                "sirc": _envios_ao_sirc_depois_do_ato(bd, linha)}

    def conferir_pedido(self, bd, parametros, antes):
        recusas: list[str] = []
        avisos: list[str] = []
        aid, linha, s = parametros["ato_id"], antes["linha"], antes["assento"]
        if linha is None:
            return parametros, [f"O ato {aid} não existe (já foi tirado?)."], avisos
        if not _do_script_da_margem(linha):
            recusas.append(f"O ato {aid} não foi gravado pelo script da margem (gravado por "
                           f"«{linha.get('criado_por') or '—'}», origem "
                           f"{linha.get('origem') or '—'}): por esta fila só sai o ato do "
                           "script.")
        tipo = str(linha.get("tipo") or "").upper()
        if tipo == "REGISTRO" or not tipo:
            recusas.append(f"O ato {aid} é {tipo or 'sem tipo'}: o registro não se tira.")
        if _txt(linha.get("selo")):
            recusas.append(f"O ato {aid} tem selo: ato selado não se tira por esta fila.")
        if linha.get("protocolo_id") or linha.get("lancamento_id"):
            recusas.append(f"O ato {aid} tem protocolo ou custas.")
        if s is None:
            recusas.append(f"O assento do ato {aid} não existe.")
        elif s["situacao"].upper() == REGISTRO_CANCELADO:
            recusas.append(f"O assento do ato {aid} está CANCELADO.")
        if antes["vinculos"]:
            recusas.append(f"Há o que aponte para o ato {aid}: " + ", ".join(
                f"{onde} ({n})" for onde, n in antes["vinculos"].items()) + ".")
        for c in antes["certidoes"]:
            nome = (f"a certidão nº {c['numero']}/{c['ano']}, emitida em "
                    f"{_data_br(c['emitida_em'])}")
            if c["cita"] and not c["cancelada"]:
                recusas.append(f"O ato {aid}: {nome} traz o teor dele — cancele a certidão "
                               "antes.")
            elif c["cita"]:
                avisos.append(f"O ato {aid}: {nome} e cancelada, trazia o teor dele.")
            else:
                avisos.append(f"O ato {aid}: {nome} depois dele, não traz o teor no texto "
                              "guardado; confira se ela não o cita.")
        for e in antes["sirc"]:
            quando = _data_br(e["registrado_em"])
            if e["referencia"].startswith("rc_atos:"):
                avisos.append(f"Este ato já foi ao SIRC na alteração de {quando}; tirar aqui "
                              "não tira lá — o próximo envio da alteração desta ficha o "
                              "apaga no SIRC.")
            else:
                avisos.append(f"A inclusão desta ficha no SIRC foi registrada em {quando}, "
                              "depois deste ato; a inclusão não leva averbação, mas confira "
                              "no SIRC-Web se ele não foi lançado lá.")
        if not recusas:
            avisos.append("O ato é apagado da ficha: sai da tela A, da remessa e das "
                          "certidões. A linha inteira fica nesta proposta e na auditoria, e "
                          "o caminho de volta é o tipo «devolver o ato tirado».")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        return {"ato_id": int(parametros["ato_id"]), "tirado": True, "correcao": numero}

    def alvos(self, parametros, antes):
        return [int(parametros["ato_id"])], []

    def resumo(self, parametros, antes, depois):
        linha = antes["linha"] or {}
        return (f"Tirar da ficha a {_rotulo_do_ato(antes['ato_id'], linha, antes['assento'])}, "
                f"gravado por «{linha.get('criado_por') or '—'}». O ato é apagado; volta pelo "
                "tipo «devolver o ato tirado».")

    def mudancas(self, antes, depois, resultado):
        linha = antes["linha"] or {}
        return [{"tabela": "rc_atos", "id": int(antes["ato_id"]), "titulo_id": None,
                 "assento_id": linha.get("assento_id"),
                 "rotulo": _rotulo_do_ato(antes["ato_id"], linha, antes["assento"]),
                 "antes": dict(linha), "depois": dict.fromkeys(CAMPOS_DO_ATO_NA_TELA)}]

    def executar(self, bd, parametros, antes, depois, contexto):
        aid = int(parametros["ato_id"])
        era = antes["linha"]
        if _linha_do_ato(bd, aid, travar=True) != era:
            raise _Falha(f"o ato {aid} mudou no meio da execução — nada foi gravado")
        colunas = sorted(era)
        if not all(_NOME_DE_COLUNA.match(c) for c in colunas):
            raise _Falha(f"o ato {aid} tem coluna de nome estranho — nada foi gravado")
        # O DELETE LEVA A LINHA INTEIRA NO WHERE: só sai se ainda é a do «antes».
        onde = " AND ".join(f"{c}::text IS NOT DISTINCT FROM %s" for c in colunas)
        feito = bd.escrever(f"DELETE FROM rc_atos WHERE {onde} RETURNING id",
                            tuple(None if era[c] is None else str(era[c]) for c in colunas))
        if len(feito or []) != 1 or int(feito[0]["id"]) != aid:
            raise _Falha(f"o ato {aid} mudou no meio da execução — nada foi gravado")
        return {"ato_tirado": aid, "assento_id": int(era["assento_id"])}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        aid = int(parametros["ato_id"])
        problemas = []
        if _linha_do_ato(bd, aid, travar=False) is not None:
            problemas.append(f"o ato {aid} continua na ficha")
        if _assento_do_ato(bd, antes["linha"]["assento_id"], travar=False) != antes["assento"]:
            problemas.append(f"o assento do ato {aid} mudou — isso não foi aprovado")
        return problemas


class AtoDoScriptDevolvido(Tipo):
    """O caminho de volta do `RC_ATO_DO_SCRIPT_TIRADO`: devolve à ficha, com o
    MESMO número e as mesmas colunas, o ato que uma correção executada tirou.

    A linha vem do «antes» daquela correção (o mesmo que está na auditoria
    dela). Só se o número do ato ainda está livre, o assento existe, a tabela
    ainda tem todas as colunas guardadas e a correção não foi devolvida antes.
    """

    chave = "RC_ATO_DO_SCRIPT_DEVOLVIDO"
    atribuicao = ATRIBUICAO_RCPN
    rotulo = "Ato gravado pelo script da margem (Registro Civil): devolver o ato tirado"
    descricao = ("Desfaz o «tirar da ficha»: o ato volta à ficha com o mesmo número e as "
                 "mesmas colunas, lidos da correção que o tirou.")
    alvo_tabela = "rc_atos"
    campos = (
        ("correcao_id", "A correção de ofício que tirou o ato (o número dela)", "numero",
         "o número da proposta executada do tipo «tirar da ficha»"),
    )

    def normalizar(self, pedido):
        recusas: list[str] = []
        ids, ruins = _ids(pedido.get("correcao_id"))
        if ruins or len(ids) != 1:
            recusas.append("Informe UMA correção, pelo número dela na fila.")
        return {"correcao_id": ids[0] if len(ids) == 1 and not ruins else None}, recusas

    def ler_antes(self, bd, parametros, *, travar):
        cid = int(parametros["correcao_id"])
        trava = " FOR UPDATE" if travar else ""
        c = bd.um(f"""SELECT id, tipo, situacao, antes_json FROM correcoes_de_oficio
                      WHERE id = %s{trava}""", (cid,))
        saida: dict[str, Any] = {"correcao_id": cid, "correcao": None, "linha": None,
                                 "ocupado": False, "assento": None, "devolvida_por": [],
                                 "faltam_colunas": []}
        if c is None:
            return saida
        saida["correcao"] = {"tipo": str(c["tipo"] or ""), "situacao": str(c["situacao"] or "")}
        linha = _ler_json(c["antes_json"], {}).get("linha")
        if not isinstance(linha, dict) or not str(linha.get("id") or "").isdigit():
            return saida
        saida["linha"] = linha
        ato_id = int(linha["id"])
        saida["ocupado"] = _linha_do_ato(bd, ato_id, travar=travar) is not None
        if str(linha.get("assento_id") or "").isdigit():
            saida["assento"] = _assento_do_ato(bd, linha["assento_id"], travar=travar)
        saida["devolvida_por"] = [
            int(r["id"]) for r in bd.ler(
                """SELECT id, parametros_json FROM correcoes_de_oficio
                    WHERE tipo = %s AND situacao = %s ORDER BY id""",
                (self.chave, APROVADA_EXECUTADA))
            if _ler_json(r["parametros_json"], {}).get("correcao_id") == cid]
        saida["faltam_colunas"] = sorted(set(linha) - set(_colunas_dos_atos(bd)))
        return saida

    def conferir_pedido(self, bd, parametros, antes):
        cid = parametros["correcao_id"]
        c, linha = antes["correcao"], antes["linha"]
        if c is None:
            return parametros, [f"A correção {cid} não existe."], []
        recusas: list[str] = []
        avisos: list[str] = []
        if c["tipo"] != AtoDoScriptTirado.chave:
            recusas.append(f"A correção {cid} é do tipo {c['tipo']}: este tipo só devolve o "
                           "ato tirado pelo «tirar da ficha».")
        if c["situacao"] != APROVADA_EXECUTADA:
            recusas.append(f"A correção {cid} está {c['situacao']}: só a executada tirou "
                           "o ato.")
        if linha is None:
            return parametros, recusas + [f"A correção {cid} não guardou a linha do ato."], avisos
        ato_id = int(linha["id"])
        if antes["ocupado"]:
            recusas.append(f"Já há um ato {ato_id} na ficha: o número não está livre.")
        if antes["assento"] is None:
            recusas.append(f"O assento {linha.get('assento_id') or '—'} do ato não existe mais.")
        elif antes["assento"]["situacao"].upper() == REGISTRO_CANCELADO:
            avisos.append(f"O assento {linha['assento_id']} está CANCELADO; o ato volta a ele "
                          "assim mesmo.")
        if antes["devolvida_por"]:
            recusas.append(f"O ato {ato_id} já foi devolvido pela correção "
                           f"{', '.join(map(str, antes['devolvida_por']))}.")
        if antes["faltam_colunas"] or not all(_NOME_DE_COLUNA.match(k) for k in linha):
            recusas.append("A tabela dos atos não tem mais a(s) coluna(s) "
                           f"{', '.join(antes['faltam_colunas']) or '(nome estranho)'}: "
                           "devolver perderia dado.")
        if not recusas:
            avisos.append("O ato volta à ficha com o mesmo número e as mesmas colunas, e "
                          "passa a sair de novo na tela A, na remessa e nas certidões.")
        return parametros, recusas, avisos

    def calcular_depois(self, parametros, antes, *, motivo, numero):
        linha = antes["linha"] or {}
        return {"ato_id": linha.get("id"), "devolvido": True,
                "da_correcao": parametros["correcao_id"]}

    def alvos(self, parametros, antes):
        linha = antes["linha"] or {}
        return ([int(linha["id"])] if linha.get("id") else []), []

    def resumo(self, parametros, antes, depois):
        linha = antes["linha"] or {}
        return (f"Devolver à ficha a {_rotulo_do_ato(linha.get('id'), linha, antes['assento'])}, "
                f"que a correção {parametros['correcao_id']} tirou. Mesmo número e mesmas "
                "colunas.")

    def mudancas(self, antes, depois, resultado):
        linha = antes["linha"] or {}
        return [{"tabela": "rc_atos", "id": linha.get("id"), "titulo_id": None,
                 "assento_id": linha.get("assento_id"),
                 "rotulo": _rotulo_do_ato(linha.get("id"), linha, antes["assento"]),
                 "antes": dict.fromkeys(linha), "depois": dict(linha)}]

    def executar(self, bd, parametros, antes, depois, contexto):
        linha = antes["linha"]
        colunas = sorted(linha)
        if not all(_NOME_DE_COLUNA.match(c) for c in colunas):
            raise _Falha("a linha guardada tem coluna de nome estranho — nada foi gravado")
        feito = bd.escrever(
            f"INSERT INTO rc_atos ({', '.join(colunas)}) "
            f"VALUES ({', '.join(['%s'] * len(colunas))}) RETURNING id",
            tuple(linha[c] for c in colunas))
        if not feito:
            raise _Falha(f"o ato {linha['id']} não voltou — nada foi gravado")
        return {"ato_devolvido": int(linha["id"]), "assento_id": int(linha["assento_id"]),
                "da_correcao": int(parametros["correcao_id"])}

    def conferir_execucao(self, bd, parametros, antes, depois, resultado):
        linha = antes["linha"]
        if _linha_do_ato(bd, int(linha["id"]), travar=False) != linha:
            return [f"o ato {linha['id']} não voltou idêntico ao que foi tirado"]
        return []


#: O CATÁLOGO FECHADO. Tipo novo entra aqui, com a atribuição dele.
CATALOGO: dict[str, Tipo] = {t.chave: t for t in (
    AtoSemEfeito(), SituacaoSustentada(), CadastroDoTitulo(), AtoDeCorrecao(),
    TituloDevolvido(), PagamentoConformeACentral(), PagamentoNoLivro(),
    RegistroRepetidoDoAcervo(), RegistroRepetidoDesfeito(),
    TermoCanceladoNoLivro(), TermoCanceladoDesfeito(), AssentoRepetidoDoAcervo(),
    MatriculaDoAcervo(), DadosDoAssento(), NaturezaDaAverbacao(),
    AtoDoScriptTirado(), AtoDoScriptDevolvido())}


def tipos_disponiveis() -> list[dict]:
    """O catálogo, para a tela: chave, atribuição, rótulo, descrição e os
    campos do formulário. Só calcula."""
    return [{"chave": t.chave, "atribuicao": t.atribuicao,
             "nome_da_atribuicao": NOME_DA_ATRIBUICAO.get(t.atribuicao, t.atribuicao),
             "rotulo": t.rotulo, "descricao": t.descricao,
             "campos": [{"nome": n, "rotulo": r, "widget": w, "ajuda": a}
                        for n, r, w, a in t.campos]}
            for t in CATALOGO.values()]


def campos_do_cadastro() -> list[dict]:
    """Os campos do tipo 3, com o nome do formulário, para a tela."""
    saida = []
    for tabela, lista in CAMPOS_DO_CADASTRO.items():
        prefixo = PREFIXO_DO_DEVEDOR if tabela == "pt_devedores" else ""
        saida += [{"nome": prefixo + campo, "rotulo": rotulo, "tabela": tabela}
                  for campo, rotulo in lista]
    return saida


def parametros_do_formulario(tipo: Any, form) -> dict:
    """O pedido do formulário da tela, na forma que `propor` recebe."""
    t = CATALOGO.get(str(tipo or ""))
    return t.do_formulario(form) if t else {}


# ================================================================ propor

def _quem_propoe(quem: Any) -> str | None:
    if not quem:
        return "Entre com a sua conta para propor."
    if str(quem.get("role") or "") not in QUEM_PROPOE:
        return ("Propor correção de ofício é do balcão (escrevente, gerente ou "
                "oficial); o seu papel só confere.")
    return None


def propor(con, *, tipo: Any, parametros: Any, motivo: Any, quem: dict | None,
           agora: str, previa: bool = False, agente: Any = None,
           ip: Any = None) -> dict:
    """Prepara a correção e, sem `previa`, grava a PROPOSTA. Não altera nada
    fora da fila: a proposta, a tarefa do oficial e a auditoria dela.

    Devolve {"ok", "recusas", "avisos", "antes", "depois", "linhas", "resumo",
    "id"}. A recusa NÃO é exceção: é a lista de frases, todas de uma vez, que
    a tela (ou o agente, pelo JSON) mostra.
    """
    saida: dict[str, Any] = {"ok": False, "id": None, "recusas": [], "avisos": [],
                             "antes": None, "depois": None, "linhas": [],
                             "resumo": "", "tipo": str(tipo or "")}
    recusa = _quem_propoe(quem)
    if recusa:
        saida["recusas"] = [recusa]
        return saida
    t = CATALOGO.get(str(tipo or ""))
    if t is None:
        saida["recusas"] = [f"O tipo «{tipo}» não está no catálogo. Os tipos são: "
                            + ", ".join(CATALOGO) + "."]
        return saida
    motivo = _corrido(motivo)
    recusas = []
    if _letras(motivo) < MINIMO_DE_LETRAS_DO_MOTIVO:
        recusas.append(f"Escreva o motivo — o que aconteceu e de onde se sabe —, "
                       f"com pelo menos {MINIMO_DE_LETRAS_DO_MOTIVO} letras.")
    params, recusas_do_pedido = t.normalizar(parametros if isinstance(parametros, dict) else {})
    recusas += recusas_do_pedido
    if recusas:
        saida["recusas"] = recusas
        return saida
    bd = banco(con)
    antes = t.ler_antes(bd, params, travar=False)
    params, recusas, avisos = t.conferir_pedido(bd, params, antes)
    saida["avisos"] = avisos
    if recusas:
        saida["recusas"] = recusas
        return saida
    # O «antes» é o das linhas que vão mudar: o tipo pode ter estreitado o
    # pedido (o que já estava certo sai), e a aprovação relê exatamente isto.
    antes = t.ler_antes(bd, params, travar=False)
    depois = t.calcular_depois(params, antes, motivo=motivo, numero=None)
    alvo_ids, titulo_ids = t.alvos(params, antes)
    saida.update({"antes": antes, "depois": depois, "resumo": t.resumo(params, antes, depois),
                  "linhas": t.mudancas(antes, depois, None)[:LIMITE_DAS_LINHAS],
                  "titulo_ids": titulo_ids})
    if previa:
        saida["ok"] = True
        return saida
    ident = IDR.identidade(bd, quem["id"], agente=agente)
    novo = bd.escrever(
        """INSERT INTO correcoes_de_oficio (atribuicao, tipo, alvo_tabela, alvo_ids,
               titulo_ids, parametros_json, antes_json, depois_json, avisos_json,
               resumo, motivo, situacao, proposta_em, proposta_por_id, proposta_por,
               agente, a_mando_de)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING id""",
        (t.atribuicao, t.chave, t.alvo_tabela, _json(alvo_ids), _json(titulo_ids),
         _json(params), _json(antes), _json(depois), _json(avisos), saida["resumo"],
         motivo, PROPOSTA, agora, int(quem["id"]), quem.get("username"),
         ident["agente"], ident["a_mando_de"]))
    numero = int(novo[0]["id"])
    # O NÚMERO DA PROPOSTA VAI NO «DEPOIS» (o motivo no ato, a observação do
    # ato novo): do ato se acha a proposta. Só se sabe depois do INSERT.
    depois = t.calcular_depois(params, antes, motivo=motivo, numero=numero)
    tarefa = _abrir_tarefa(bd, numero, t, saida["resumo"], motivo, quem, ident, agora)
    bd.escrever("UPDATE correcoes_de_oficio SET depois_json = %s, tarefa_id = %s "
                "WHERE id = %s", (_json(depois), tarefa, numero))
    IDR.registrar(bd, ts=agora, user_id=int(quem["id"]), username=quem.get("username"),
                  action=ACAO_PROPOSTA, entity_type=ENTIDADE, entity_id=numero,
                  details={"tipo": t.chave, "resumo": saida["resumo"], "motivo": motivo,
                           "alvo_tabela": t.alvo_tabela, "alvo_ids": alvo_ids[:200],
                           "titulo_ids": titulo_ids[:200], "tarefa_id": tarefa},
                  ip_address=ip, agente=agente)
    saida.update({"ok": True, "id": numero, "depois": depois,
                  "linhas": t.mudancas(antes, depois, None)[:LIMITE_DAS_LINHAS]})
    return saida


def _abrir_tarefa(bd, numero: int, t: Tipo, resumo: str, motivo: str, quem: dict,
                  ident: dict, agora: str) -> int | None:
    """A proposta vira tarefa do oficial — SEM E-MAIL (ordem de 28/10/2026:
    nada de e-mail por evento dos robôs). ESCREVE."""
    import oficial_pauta as OP
    dono = OP.dono_da_mesa(bd)
    quem_propos = quem.get("full_name") or quem.get("username") or "?"
    if ident.get("agente"):
        quem_propos = IDR.frase(ident["agente"], ident["a_mando_de"]) or quem_propos
    descricao = (f"Correção de ofício nº {numero} — {t.rotulo}.\n\n{resumo}\n\n"
                 f"Motivo: {motivo}\n\nProposta por: {quem_propos}.\n\n"
                 "Decida em Administrativo → Correções de ofício "
                 f"(/administrativo/correcoes-de-oficio/{numero}): aprovar, com a "
                 "afirmação expressa, ou recusar, com o motivo. A tarefa fecha "
                 "sozinha com a decisão.")
    hoje = str(agora)[:10]
    novo = bd.escrever(
        """INSERT INTO tasks (source_type, source_ref, title, description, sector,
               system_name, priority, status, start_date, due_date,
               assigned_user_id, evidence_required, created_by, created_at,
               updated_at)
           VALUES (%s, %s, %s, %s, %s, 'Correções de ofício', 'ALTA', 'ABERTA',
                   %s, %s, %s, 0, %s, %s, %s)
           RETURNING id""",
        (ORIGEM_DA_TAREFA, f"{ORIGEM_DA_TAREFA}:{numero}",
         f"Correção de ofício nº {numero}: {t.rotulo}"[:200], descricao,
         NOME_DA_ATRIBUICAO.get(t.atribuicao, t.atribuicao), hoje, hoje, dono,
         int(quem["id"]), agora, agora))
    tarefa = int(novo[0]["id"])
    bd.escrever("""INSERT INTO task_history (task_id, ts, user_id, action, new_value, note)
                   VALUES (%s, %s, %s, 'CRIADA', 'ABERTA', %s)""",
                (tarefa, agora, int(quem["id"]),
                 f"Aberta pela fila de correções de ofício (proposta nº {numero})."))
    return tarefa


def _fechar_tarefa(bd, linha: dict, quem: dict, agora: str, nota: str) -> None:
    if not linha.get("tarefa_id"):
        return
    feito = bd.escrever(
        """UPDATE tasks SET status = 'CONCLUIDA', completed_at = %s, completed_by = %s,
               updated_at = %s
            WHERE id = %s AND status NOT IN ('CONCLUIDA', 'CANCELADA') RETURNING id""",
        (agora, int(quem["id"]), agora, int(linha["tarefa_id"])))
    if feito:
        bd.escrever("""INSERT INTO task_history (task_id, ts, user_id, action, old_value,
                           new_value, note)
                       VALUES (%s, %s, %s, 'ALTEROU_STATUS', 'ABERTA', 'CONCLUIDA', %s)""",
                    (int(linha["tarefa_id"]), agora, int(quem["id"]), nota))


# ================================================================ decidir

def _quem_aprova(quem: Any) -> str | None:
    """Só gente, e só o oficial. Robô nunca — com o papel que tiver."""
    if not quem:
        return "Entre com a sua conta para decidir."
    try:
        robo = int(quem.get("eh_robo") or 0) == 1
    except (TypeError, ValueError):
        robo = True
    if robo:
        return ("Conta de robô não decide correção de ofício: quem aprova e quem "
                "recusa é o oficial.")
    if str(quem.get("role") or "") not in QUEM_APROVA:
        return ("Só o oficial (ADMIN) decide correção de ofício. Quem propõe é o "
                "balcão; quem aprova responde pela serventia.")
    return None


def _afirmacao(afirmo: Any, afirmacao: Any) -> tuple[str | None, str | None]:
    """O contrato comum (`protesto_selo_previo.validar_afirmacao`): (texto,
    recusa). Sem afirmação nenhuma, também é recusa — aqui ela é a condição."""
    import protesto_selo_previo as PSELO
    try:
        texto = PSELO.validar_afirmacao(afirmo, afirmacao)
    except PSELO.SituacaoError as erro:
        return None, str(erro)
    if texto is None:
        return None, ("A aprovação exige a afirmação expressa: marque «Afirmo» e "
                      "escreva por quê, com pelo menos "
                      f"{PSELO.MINIMO_DE_LETRAS_DA_AFIRMACAO} letras, começando por "
                      f"«{PSELO.MODELO_DA_AFIRMACAO}».")
    return texto, None


def _presa(bd, correcao_id: Any) -> dict | None:
    if not str(correcao_id or "").isdigit():
        return None
    return bd.um("SELECT * FROM correcoes_de_oficio WHERE id = %s FOR UPDATE",
                 (int(correcao_id),))


def _gravar_decisao(bd, linha: dict, situacao: str, quem: dict, agora: str, *,
                    afirmacao: str | None = None, motivo_da_recusa: str | None = None,
                    resultado: dict | None = None, falha: str | None = None) -> None:
    feito = bd.escrever(
        """UPDATE correcoes_de_oficio
              SET situacao = %s, decidida_em = %s, decidida_por_id = %s,
                  decidida_por = %s, afirmacao = %s, motivo_da_recusa = %s,
                  resultado_json = %s, falha = %s
            WHERE id = %s AND situacao = %s RETURNING id""",
        (situacao, agora, int(quem["id"]), quem.get("username"), afirmacao,
         motivo_da_recusa, _json(resultado) if resultado is not None else None,
         falha, int(linha["id"]), PROPOSTA))
    if not feito:
        raise _Falha("a proposta já tinha sido decidida")


def aprovar(con, correcao_id: Any, *, aprovador: dict | None, afirmo: Any,
            afirmacao: Any, agora: str, ip: Any = None) -> dict:
    """O oficial aprova, e o SERVIDOR executa — nesta transação. ESCREVE.

    1. quem aprova é ADMIN e é gente; a afirmação expressa cumpre o contrato.
       Faltando, nada muda: a proposta continua PROPOSTA;
    2. a proposta é presa (FOR UPDATE) e tem de estar PROPOSTA;
    3. o «antes» é relido do banco, com as linhas presas, e comparado com o
       guardado. Mudou: nada se executa, e a proposta fica FALHOU dizendo o
       quê;
    4. a execução e a conferência rodam num SAVEPOINT: a conferência que não
       fecha desfaz a execução inteira, e a proposta fica FALHOU;
    5. executada, grava a auditoria (`CORRECAO_DE_OFICIO_EXECUTADA` por linha
       tocada, e a `AFIRMACAO_EXPRESSA`) e fecha a tarefa.

    Devolve {"ok", "situacao", "recusa" | "falha", "resultado"}. Recusa
    (passo 1 e 2) e falha (3 e 4) não são exceção: a falha fica GRAVADA, e a
    transação de quem chama tem de ser confirmada.
    """
    recusa = _quem_aprova(aprovador)
    if recusa:
        return {"ok": False, "situacao": None, "recusa": recusa}
    texto, recusa = _afirmacao(afirmo, afirmacao)
    if recusa:
        return {"ok": False, "situacao": None, "recusa": recusa}
    bd = banco(con)
    linha = _presa(bd, correcao_id)
    if linha is None:
        return {"ok": False, "situacao": None,
                "recusa": f"A proposta {correcao_id} não existe."}
    if linha["situacao"] != PROPOSTA:
        return {"ok": False, "situacao": linha["situacao"],
                "recusa": f"A proposta {linha['id']} já foi decidida "
                          f"({linha['situacao']})."}
    t = CATALOGO.get(linha["tipo"])
    params = _ler_json(linha["parametros_json"], {})
    antes = _ler_json(linha["antes_json"], {})
    depois = _ler_json(linha["depois_json"], {})
    nome = aprovador.get("full_name") or aprovador.get("username") or "oficial"

    def falhar(frase: str) -> dict:
        _gravar_decisao(bd, linha, FALHOU, aprovador, agora, afirmacao=texto, falha=frase)
        IDR.registrar(bd, ts=agora, user_id=int(aprovador["id"]),
                      username=aprovador.get("username"), action=ACAO_FALHOU,
                      entity_type=ENTIDADE, entity_id=int(linha["id"]),
                      details={"tipo": linha["tipo"], "falha": frase,
                               "afirmacao": texto}, ip_address=ip)
        _fechar_tarefa(bd, linha, aprovador, agora,
                       f"A correção de ofício nº {linha['id']} falhou: {frase}")
        return {"ok": False, "situacao": FALHOU, "falha": frase}

    if t is None:
        return falhar(f"o tipo {linha['tipo']} saiu do catálogo — nada foi executado")
    agora_lido = t.ler_antes(bd, params, travar=True)
    mudou = _diferencas(antes, agora_lido)
    if mudou:
        return falhar("o «antes» mudou entre a proposta e a aprovação, e nada foi "
                      "executado — " + "; ".join(mudou[:10])
                      + (f" (e mais {len(mudou) - 10})" if len(mudou) > 10 else "")
                      + ". Confira e proponha de novo.")
    contexto = {"numero": int(linha["id"]), "quem": nome, "agora": agora,
                "motivo": linha["motivo"]}
    try:
        with bd.ponto_de_retorno("correcao_de_oficio"):
            resultado = t.executar(bd, params, antes, depois, contexto)
            problemas = t.conferir_execucao(bd, params, antes, depois, resultado)
            if problemas:
                raise _Falha("a conferência depois de executar não fechou, e nada "
                             "ficou gravado: " + "; ".join(problemas[:10]))
    except _Falha as erro:
        return falhar(erro.frase)
    except ERROS_DO_BANCO as erro:
        return falhar(f"o banco recusou a execução, e nada ficou gravado "
                      f"({type(erro).__name__}: {str(erro)[:300]})")
    _gravar_decisao(bd, linha, APROVADA_EXECUTADA, aprovador, agora,
                    afirmacao=texto, resultado=resultado)
    import centrais_log
    for m in t.mudancas(antes, depois, resultado):
        # CPF E CNPJ NÃO FICAM EM CLARO NA AUDITORIA (M9, 22/10/2026): a mesma
        # máscara de `database.log`, pelo nome do campo. O documento da pessoa
        # (T061) passou a ir no antes e no depois.
        IDR.registrar(bd, ts=agora, user_id=int(aprovador["id"]),
                      username=aprovador.get("username"), action=ACAO_EXECUTADA,
                      entity_type=m["tabela"], entity_id=m["id"],
                      details=centrais_log.mascarar_documentos(
                          {"correcao_de_oficio": int(linha["id"]),
                           "tipo": linha["tipo"], "antes": m["antes"],
                           "depois": m["depois"], "motivo": linha["motivo"]}),
                      ip_address=ip)
    IDR.registrar(bd, ts=agora, user_id=int(aprovador["id"]),
                  username=aprovador.get("username"), action=ACAO_DA_AFIRMACAO,
                  entity_type=ENTIDADE, entity_id=int(linha["id"]),
                  details={"regra": REGRA_DA_AFIRMACAO, "afirmacao": texto,
                           "o_que_faltava": (f"a decisão do oficial sobre a correção "
                                             f"de ofício nº {linha['id']}: "
                                             f"{linha['resumo']}")},
                  ip_address=ip)
    _fechar_tarefa(bd, linha, aprovador, agora,
                   f"Correção de ofício nº {linha['id']} aprovada e executada.")
    return {"ok": True, "situacao": APROVADA_EXECUTADA, "resultado": resultado}


def recusar(con, correcao_id: Any, *, aprovador: dict | None, motivo: Any,
            agora: str, ip: Any = None) -> dict:
    """O oficial recusa, com o motivo. A proposta fica no histórico. ESCREVE
    (só a fila, a tarefa e a auditoria)."""
    recusa = _quem_aprova(aprovador)
    if recusa:
        return {"ok": False, "recusa": recusa}
    motivo = _corrido(motivo)
    if _letras(motivo) < MINIMO_DE_LETRAS_DA_RECUSA:
        return {"ok": False, "recusa": f"Diga por que recusa, com pelo menos "
                                       f"{MINIMO_DE_LETRAS_DA_RECUSA} letras."}
    bd = banco(con)
    linha = _presa(bd, correcao_id)
    if linha is None:
        return {"ok": False, "recusa": f"A proposta {correcao_id} não existe."}
    if linha["situacao"] != PROPOSTA:
        return {"ok": False, "recusa": f"A proposta {linha['id']} já foi decidida "
                                       f"({linha['situacao']})."}
    _gravar_decisao(bd, linha, RECUSADA, aprovador, agora, motivo_da_recusa=motivo)
    IDR.registrar(bd, ts=agora, user_id=int(aprovador["id"]),
                  username=aprovador.get("username"), action=ACAO_RECUSADA,
                  entity_type=ENTIDADE, entity_id=int(linha["id"]),
                  details={"tipo": linha["tipo"], "motivo": motivo}, ip_address=ip)
    _fechar_tarefa(bd, linha, aprovador, agora,
                   f"Correção de ofício nº {linha['id']} recusada: {motivo}")
    return {"ok": True, "situacao": RECUSADA}


# ================================================================ o lote
#
# DECISÃO DO TITULAR, 05/12/2026: «não tenho como aprovar manualmente 185
# correções». O lote é a MESMA aprovação, repetida: o oficial vê o antes e o
# depois de cada proposta numa tela só, marca as que aprova e afirma UMA vez;
# cada proposta passa por `aprovar` — presa, com o «antes» relido, executada
# e conferida na SUA transação, com a sua auditoria e a afirmação gravada nela.
# A que falha fica FALHOU sem desfazer as outras. Um lote é de um tipo só: a
# afirmação vale para o que a tela mostrou, e a tela mostra um tipo.

#: O teto de propostas por lote (a tela mostra até este número).
LIMITE_DO_LOTE = 300
ACAO_DO_LOTE = "CORRECAO_DE_OFICIO_LOTE_APROVADO"


def lote_para_aprovar(con, *, tipo: Any, limite: int = LIMITE_DO_LOTE) -> dict:
    """As propostas abertas de um tipo, da mais antiga para a mais nova, com
    as linhas «antes → depois» de cada uma. Só LÊ."""
    t = CATALOGO.get(str(tipo or ""))
    saida: dict[str, Any] = {"tipo": str(tipo or ""), "rotulo": t.rotulo if t else "",
                             "itens": [], "cortado": False}
    if t is None:
        return saida
    linhas = banco(con).ler(
        """SELECT id, atribuicao, tipo, resumo, motivo, situacao, proposta_em,
                  proposta_por, agente, a_mando_de, antes_json, depois_json
             FROM correcoes_de_oficio WHERE situacao = %s AND tipo = %s
            ORDER BY id LIMIT %s""", (PROPOSTA, t.chave, int(limite) + 1))
    saida["cortado"] = len(linhas) > limite
    for r in linhas[:limite]:
        d = _da_linha(r)
        try:
            d["linhas"] = t.mudancas(_ler_json(r["antes_json"], {}),
                                     _ler_json(r["depois_json"], {}), None)
        except (KeyError, TypeError, ValueError, AttributeError):
            d["linhas"] = []           # a ficha mostra; o lote não esconde a proposta
        del d["antes_json"], d["depois_json"]
        saida["itens"].append(d)
    return saida


def tipos_com_lote(con) -> list[dict]:
    """Os tipos que têm mais de uma proposta aberta: {chave, rotulo, n}. Só LÊ."""
    linhas = banco(con).ler(
        """SELECT tipo, count(*) AS n FROM correcoes_de_oficio
            WHERE situacao = %s GROUP BY tipo HAVING count(*) > 1 ORDER BY tipo""",
        (PROPOSTA,))
    return [{"chave": r["tipo"], "n": int(r["n"]),
             "rotulo": CATALOGO[r["tipo"]].rotulo if r["tipo"] in CATALOGO else r["tipo"]}
            for r in linhas]


def aprovar_em_lote(transacao, ids: Any, *, tipo: Any, aprovador: dict | None,
                    afirmo: Any, afirmacao: Any, agora: str, ip: Any = None) -> dict:
    """Aprova as propostas marcadas, uma por uma, cada uma na sua transação
    (`transacao()` abre uma e confirma ao sair). ESCREVE.

    Antes de tocar em qualquer uma: quem aprova, a afirmação, os números (um
    tipo só, todas PROPOSTA, até `LIMITE_DO_LOTE`). Faltando algo, nada muda.

    Devolve {"ok", "recusa"?, "executadas": [ids], "falharam": [(id, frase)],
    "puladas": [(id, frase)]}.
    """
    saida: dict[str, Any] = {"ok": False, "executadas": [], "falharam": [], "puladas": []}
    recusa = _quem_aprova(aprovador)
    if recusa is None:
        recusa = _afirmacao(afirmo, afirmacao)[1]
    numeros, ruins = _ids(ids)
    if recusa is None and (ruins or not numeros):
        recusa = "Marque pelo menos uma proposta."
    if recusa is None and len(numeros) > LIMITE_DO_LOTE:
        recusa = f"Um lote vai até {LIMITE_DO_LOTE} propostas."
    t = CATALOGO.get(str(tipo or ""))
    if recusa is None and t is None:
        recusa = f"O tipo «{tipo}» não está no catálogo."
    if recusa is None:
        with transacao() as con:
            marcas = ", ".join(["%s"] * len(numeros))
            achadas = {int(r["id"]): r for r in banco(con).ler(
                f"SELECT id, tipo FROM correcoes_de_oficio WHERE id IN ({marcas})",
                tuple(numeros))}
        faltam = [n for n in numeros if n not in achadas]
        outro = [n for n in numeros if n in achadas and achadas[n]["tipo"] != t.chave]
        if faltam:
            recusa = "Não existem: " + ", ".join(map(str, faltam[:20])) + "."
        elif outro:
            recusa = ("O lote é de um tipo só; estas são de outro: "
                      + ", ".join(map(str, outro[:20])) + ".")
    if recusa:
        saida["recusa"] = recusa
        return saida
    for n in numeros:
        with transacao() as con:
            r = aprovar(con, n, aprovador=aprovador, afirmo=afirmo,
                        afirmacao=afirmacao, agora=agora, ip=ip)
        if r["ok"]:
            saida["executadas"].append(n)
        elif r.get("situacao") == FALHOU:
            saida["falharam"].append((n, r.get("falha") or ""))
        else:
            saida["puladas"].append((n, r.get("recusa") or ""))
    texto = _afirmacao(afirmo, afirmacao)[0]
    with transacao() as con:
        IDR.registrar(banco(con), ts=agora, user_id=int(aprovador["id"]),
                      username=aprovador.get("username"), action=ACAO_DO_LOTE,
                      entity_type=ENTIDADE, entity_id=None,
                      details={"tipo": t.chave, "afirmacao": texto,
                               "marcadas": numeros[:LIMITE_DO_LOTE],
                               "executadas": saida["executadas"],
                               "falharam": [n for n, _ in saida["falharam"]],
                               "puladas": [n for n, _ in saida["puladas"]]},
                      ip_address=ip)
    saida["ok"] = True
    return saida


# ================================================================ ler

def _da_linha(linha: dict) -> dict:
    d = dict(linha)
    t = CATALOGO.get(d["tipo"])
    d["rotulo_do_tipo"] = t.rotulo if t else d["tipo"]
    d["nome_da_atribuicao"] = NOME_DA_ATRIBUICAO.get(d["atribuicao"], d["atribuicao"])
    d["rotulo_da_situacao"] = ROTULO_DA_SITUACAO.get(d["situacao"], d["situacao"])
    d["frase_do_agente"] = IDR.frase(d.get("agente"), d.get("a_mando_de"))
    return d


def atribuicao_do_filtro(valor: Any) -> str | None:
    """A atribuição do filtro da tela, se é uma que o catálogo conhece; senão
    nenhuma (todas). Só calcula."""
    texto = str(valor or "").strip().upper()
    return texto if texto in NOME_DA_ATRIBUICAO else None


def listar(con, *, situacao: Any = PROPOSTA, atribuicao: Any = None,
           limite: int = LIMITE_DA_LISTA) -> dict:
    """As propostas de uma aba — de todas as atribuições, ou de uma —, da mais
    nova para a mais antiga. Só LÊ."""
    situacao = situacao if situacao in SITUACOES else PROPOSTA
    atribuicao = atribuicao_do_filtro(atribuicao)
    filtro, args = "", [situacao]
    if atribuicao:
        filtro, args = " AND atribuicao = %s", args + [atribuicao]
    linhas = banco(con).ler(
        f"""SELECT id, atribuicao, tipo, resumo, motivo, situacao, proposta_em,
                   proposta_por, agente, a_mando_de, decidida_em, decidida_por,
                   falha, motivo_da_recusa, titulo_ids
              FROM correcoes_de_oficio WHERE situacao = %s{filtro}
             ORDER BY id DESC LIMIT %s""", args + [int(limite) + 1])
    return {"situacao": situacao, "atribuicao": atribuicao,
            "cortado": len(linhas) > limite,
            "linhas": [_da_linha(r) for r in linhas[:limite]]}


def contar_por_situacao(con, *, atribuicao: Any = None) -> dict[str, int]:
    """Quantas propostas em cada aba. Só LÊ."""
    atribuicao = atribuicao_do_filtro(atribuicao)
    filtro, args = "", []
    if atribuicao:
        filtro, args = " WHERE atribuicao = %s", [atribuicao]
    contagem = dict.fromkeys(SITUACOES, 0)
    for r in banco(con).ler(f"SELECT situacao, count(*) AS n FROM correcoes_de_oficio"
                            f"{filtro} GROUP BY situacao", args):
        contagem[r["situacao"]] = int(r["n"])
    return contagem


def contar(con) -> int | None:
    """Quantas propostas esperam o oficial — o contador do painel. `None`
    sem a tabela (o zero medido e o zero por engano são coisas diferentes)."""
    bd = banco(con)
    if not bd.tem_tabela(ENTIDADE):
        return None
    return int(bd.valor("SELECT count(*) FROM correcoes_de_oficio WHERE situacao = %s",
                        (PROPOSTA,)) or 0)


def uma(con, correcao_id: Any) -> dict | None:
    """A proposta inteira, para a ficha: o pedido, o antes, o depois, as
    linhas «antes → depois», os avisos e a decisão. Só LÊ."""
    if not str(correcao_id or "").isdigit():
        return None
    bd = banco(con)
    linha = bd.um("SELECT * FROM correcoes_de_oficio WHERE id = %s", (int(correcao_id),))
    if linha is None:
        return None
    d = _da_linha(linha)
    for coluna, padrao in (("parametros_json", {}), ("antes_json", {}),
                           ("depois_json", {}), ("avisos_json", []),
                           ("resultado_json", {}), ("alvo_ids", []), ("titulo_ids", [])):
        d[coluna.removesuffix("_json")] = _ler_json(d.get(coluna), padrao)
    t = CATALOGO.get(d["tipo"])
    linhas = []
    if t is not None:
        try:
            linhas = t.mudancas(d["antes"], d["depois"], d["resultado"] or None)
        except (KeyError, TypeError, ValueError):
            linhas = []
    d["total_de_linhas"] = len(linhas)
    d["linhas"] = linhas[:LIMITE_DAS_LINHAS]
    d["rotulos"] = _rotulos_dos_titulos(bd, d["titulo_ids"][:LIMITE_DAS_LINHAS])
    return d


def propostas_do_titulo(con, titulo_id: int, *, tipo: str | None = None) -> list[dict]:
    """As propostas do Protesto que esperam o oficial e tocam este título, para
    a ficha e para o botão não propor duas vezes o mesmo. Só LÊ."""
    bd = banco(con)
    if not bd.tem_tabela(ENTIDADE):
        return []
    saida = []
    for p in bd.ler("""SELECT id, tipo, resumo, proposta_em, proposta_por, titulo_ids
                         FROM correcoes_de_oficio
                        WHERE situacao = %s AND atribuicao = %s ORDER BY id""",
                    (PROPOSTA, ATRIBUICAO_PROTESTO)):
        if int(titulo_id) in _ler_json(p["titulo_ids"], []) \
                and (tipo is None or p["tipo"] == tipo):
            saida.append(dict(p))
    return saida


def pendentes(con, *, limite: int = LIMITE_DAS_PENDENCIAS) -> list[dict]:
    """AS PROPOSTAS DO PROTESTO QUE ESPERAM O OFICIAL, uma linha por título —
    para o roteiro do dia. Só LÊ.

    O contrato é o dos outros ganchos do roteiro (`protesto_roteiro.GANCHOS`):
    cada linha traz `titulo_id`, `numero_titulo`, `protocolo` e `explicacao`
    (a frase pronta), e mais `correcao_id` e `tipo`. A proposta em lote
    entra com um título por linha, até o teto.
    """
    bd = banco(con)
    if not bd.tem_tabela(ENTIDADE):
        return []
    propostas = bd.ler(
        """SELECT id, tipo, resumo, proposta_em, proposta_por, agente, a_mando_de,
                  titulo_ids
             FROM correcoes_de_oficio
            WHERE situacao = %s AND atribuicao = %s ORDER BY id""",
        (PROPOSTA, ATRIBUICAO_PROTESTO))
    pares = []
    for p in propostas:
        for tid in _ler_json(p["titulo_ids"], []):
            if str(tid).isdigit():
                pares.append((p, int(tid)))
            if len(pares) >= limite:
                break
        if len(pares) >= limite:
            break
    rotulos = _rotulos_dos_titulos(bd, sorted({tid for _p, tid in pares}))
    saida = []
    for p, tid in pares:
        t = CATALOGO.get(p["tipo"])
        quem = IDR.frase(p["agente"], p["a_mando_de"]) or (p["proposta_por"] or "?")
        r = rotulos.get(str(tid), {})
        saida.append({
            "titulo_id": tid, "numero_titulo": r.get("numero_titulo"),
            "protocolo": r.get("protocolo"), "correcao_id": int(p["id"]),
            "tipo": p["tipo"],
            "explicacao": (f"Correção de ofício nº {p['id']} "
                           f"({t.rotulo if t else p['tipo']}), proposta em "
                           f"{_data_br(p['proposta_em'])} por {quem}: "
                           f"{p['resumo']} Espera a decisão do oficial em "
                           "Administrativo → Correções de ofício.")})
    return saida
