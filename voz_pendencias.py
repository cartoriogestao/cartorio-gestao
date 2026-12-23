"""AS PENDÊNCIAS QUE A VOZ COBRA — lidas pelas mesmas funções que desenham a tela. SÓ LÊ.

NENHUMA REGRA DE AVISO MORA AQUI. Cada fonte chama a função da faixa ou do sino e traduz
a resposta para tipo e quantidade. Resolvida a pendência no sistema, a função deixa de a
devolver e a cobrança para — não há baixa a dar deste lado.

SÓ O QUE TEM DONO. Digitalização atrasada do RI e do RCPN, malote, FERJ/FERC, selos a
comunicar e rotinas paradas são do setor ou da gestão, sem escrevente responsável: ficam
fora desta versão.

A CONEXÃO É SÓ DE LEITURA, E QUEM GARANTE É O BANCO (`default_transaction_read_only`
desde a abertura). Ela não passa por `banco_pg.Conexao` porque aquela, na primeira
abertura do processo, instala funções no banco.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Callable, Iterable

import caixa_aviso as CXA
import comunicacao as CM
import comunicacao_avisos as CA
import gratuidade_comprovante as GC
import gratuidade_comprovante_web as GCW
import nome_humano as NOMEHUM
import onr_pedidos_avisos as ONRP
import tarefa_processo as TP
import voz_cobranca as V
from bd_nativo import ERROS_DO_BANCO, banco
from ri_schema import ler_feriados_locais


def abrir(caminho_do_banco: Any):
    """A conexão desta leitura. Use com `with`: ela se fecha na saída."""
    import banco_pg
    import psycopg
    if not banco_pg.ativo():
        raise V.VozErro("Falta o endereço do banco (CG_PG_DSN), o mesmo do servidor.")
    schema = banco_pg.schema_do_caminho(caminho_do_banco)
    try:
        return psycopg.connect(
            banco_pg.dsn(), autocommit=True, connect_timeout=10, application_name="cobranca_por_voz",
            cursor_factory=psycopg.ClientCursor,
            options=f'-c default_transaction_read_only=on -c statement_timeout=30000 '
                    f'-c search_path="{schema}",public')
    except psycopg.Error as erro:
        raise V.VozErro(f"O banco não respondeu ({type(erro).__name__}).") from erro


def _setting(con, chave: str) -> str:
    return str(banco(con).valor("SELECT value FROM settings WHERE key = %s", (chave,)) or "")


def fim_do_expediente(con) -> tuple[int, int]:
    return CXA.fim_do_expediente(_setting(con, CXA.CHAVE_FIM))


def feriados(con) -> set[date]:
    return ler_feriados_locais(_setting(con, "ri_feriados_locais"))


# ------------------------------------------------------------------- as fontes

def _gerencia(con, u: dict, agora: datetime) -> list[V.Pendencia]:
    meus = CA.da_pessoa(con, u["id"], agora=CM._iso(agora))
    return [V.Pendencia(V.GERENCIA, 1, f"{V.GERENCIA}:{a['id']}", imediata=a["urgencia"] == CA.IMEDIATA)
            for a in meus[CA.ESPERANDO] + meus[CA.FAZENDO] if a["grau"] >= CA.FAIXA]


def _tarefas(con, u: dict, agora: datetime) -> int:
    return TP.contagem_tier_critico_tarefas(con, u["id"], agora.date())


def _caixa(con, u: dict, agora: datetime) -> int:
    # o nome com que o caixa foi aberto é o de `app.usuario_nome`
    nome = NOMEHUM.nome_humano_para_ato(u["nome"] or u["username"])
    aviso = CXA.situacao(con, nome, agora, _setting(con, CXA.CHAVE_FIM),
                         turno_do_operador=CXA.turno_de(con, u["username"])) if nome else None
    return len(aviso["dias"]) if aviso else 0


def _gratuidade(con, u: dict, agora: datetime) -> int:
    prazo = GC.dias_para_ficar_vermelho(con)
    return sum(GC._dias_desde(p["obtido_em"], agora.date()) >= prazo for p in GC.pendentes(
        con, nome=u["nome"], username=u["username"], com_rotulo=False))


def _onr(con, u: dict, agora: datetime) -> int:
    return len(ONRP.avisos_de(con, u["id"])["faixa"])


def _selos(con, u: dict, agora: datetime) -> int:
    return GCW.quantos_a_pagar(con, nome=u["nome"], username=u["username"])


_SOMADAS: dict[str, Callable[[Any, dict, datetime], int]] = {
    V.TAREFAS: _tarefas, V.CAIXA: _caixa, V.GRATUIDADE: _gratuidade, V.ONR: _onr, V.SELOS: _selos}


def _da_fonte(con, tipo: str, u: dict, agora: datetime) -> list[V.Pendencia]:
    if tipo == V.GERENCIA:
        return _gerencia(con, u, agora)
    n = _SOMADAS[tipo](con, u, agora)
    return [V.Pendencia(tipo, n, tipo)] if n else []


# ------------------------------------------------------------------ as pessoas

def entraram_hoje(con, hoje: date) -> set[int]:
    """Quem fez login hoje. A sessão expira parada, e por isso quem está trabalhando
    tem um login do dia; quem está de folga não tem, e não se chama."""
    return {int(r["user_id"]) for r in banco(con).ler(
        "SELECT DISTINCT user_id FROM audit_logs WHERE ts >= %s AND action = 'LOGIN_SUCCESS' "
        "AND user_id IS NOT NULL", (hoje.isoformat(),))}


def ler(con, agora: datetime, cfg: V.Config, tipos: Iterable[str] | None = None) -> tuple[list[V.Pessoa], list[str]]:
    """Quem se pode chamar agora, com o que deve, e as fontes que NÃO se leram.

    «Não mediu» não é «zero»: a fonte que falha sai na segunda lista, e as outras seguem."""
    equipe = {int(p["id"]): dict(p) for p in CM.pessoas(con)}
    chamadas = V.nomes_de_chamada({i: str(p["nome"] or p["username"]) for i, p in equipe.items()})
    apelidos = {k.casefold(): v for k, v in cfg.chamar_de.items()}
    fora = {login.casefold() for login in cfg.nao_chamar}
    presentes = entraram_hoje(con, agora.date())
    pessoas, falhas = [], {}
    for i, u in equipe.items():
        login = str(u["username"])
        if i not in presentes or u["papel"] not in cfg.papeis or login.casefold() in fora:
            continue
        devidas: list[V.Pendencia] = []
        for tipo in cfg.avisos if tipos is None else [t for t in cfg.avisos if t in set(tipos)]:
            try:
                devidas += _da_fonte(con, tipo, u, agora)
            except (*ERROS_DO_BANCO, KeyError, TypeError, ValueError) as erro:
                falhas[tipo] = f"«{tipo}» não se leu ({type(erro).__name__})"
        pessoas.append(V.Pessoa(i, login, apelidos.get(login.casefold(), chamadas[i]), tuple(devidas)))
    return pessoas, list(falhas.values())
