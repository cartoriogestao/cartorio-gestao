"""A FILA DE MERGE — um PR por vez, testado exatamente como vai entrar (10/11/2026).

Decisão do proprietário: o PR do bloco do dia (ver «SÓ O BLOCO DO DIA»), aberto
pela conta proprietária, pronto (não rascunho), com a suíte e o anti-leak verdes
**e atualizado com o main** entra sozinho. O repositório é de conta pessoal e não tem a «merge queue»
do GitHub; esta é a versão dela que cabe aqui.

COMO ANDA (cada rodada faz no máximo UM passo e sai — a próxima rodada vem do
fim da suíte, do horário de 10 em 10 minutos, ou de um PR novo):

  1. PR elegível e verde, cujo teste ainda vale → merge commit (e repete o 1)
  2. alguma suíte ainda correndo, ou na fila do executor → espera
  3. o mais antigo elegível ainda não testado:
       teste vencido  → pede a suíte de novo, sem mexer na branch
       branch atrás («behind», só com o `strict`) → atualiza e pede a suíte e o anti-leak
       sem resultado  → pede a suíte e o anti-leak
  PR com suíte vermelha ou com conflito fica parado até alguém mexer nele.

QUANDO O TESTE AINDA VALE (11/11/2026). A suíte testa o PR mesclado com o main
daquele instante e grava esse main no status `suite-main`. Se o main andou depois,
o teste continua valendo quando o que entrou no main não toca em arquivo do PR nem
em arquivo de base (`ARQUIVOS_DE_BASE`). Se toca, a fila pede a suíte de novo: ela
junta o PR com o main da hora, e a branch não precisa mudar. Antes, todo merge obrigava cada PR verde a rodar a suíte inteira outra vez
(no 11/11, um PR ficou verde três vezes sem entrar). Para isso valer, a regra do
main não pode exigir a branch em dia (`strict`); com ela ligada, o GitHub responde
«behind» e a fila atualiza e testa de novo, como antes.

SUÍTE NA FILA DO EXECUTOR NÃO É «SEM RESULTADO» (11/11/2026). Com o executor
ocupado, a rodada de um PR espera sem ter postado nem o status pendente. A fila
via o PR sem suíte, pedia outra, e a nova cancelava a que esperava (o mesmo grupo
de concorrência). Agora a fila olha as rodadas da suíte que estão na fila ou
correndo (o nome delas é `suite #N`) e espera.

«UNSTABLE» COM A VERIFICAÇÃO VELHA DA SUÍTE (20/11/2026). Quando a suíte falha na
rodada `pull_request_target`, a verificação «suíte no contêiner» fica vermelha no
commit do PR. A suíte pedida de novo por `workflow_dispatch` posta o status `suite`
verde no PR, mas a verificação dela vai para o commit do main (ver o comentário do
job em `suite.yml`): a vermelha antiga fica no PR para sempre, o GitHub responde
`unstable`, e a fila só mesclava `clean`. Os PRs #472 e #479 ficaram parados assim
(19/11/2026). Agora `unstable` entra quando a única pendência fora da regra do main
é essa verificação velha e o status `suite` mais novo é verde — ver `mesclavel`.

SÓ O BLOCO DO DIA (02/12/2026, ordem do titular: «as suítes só rodem em um bloco
único uma vez por dia às 20h, com autofix ligado e auto merge»). Às 20h a tarefa
agendada do Mac roda ci/bloco.py (pelo ci/bloco_mac.sh), que junta os PRs num ramo
`bloco-AAAAMMDD`, com merge commit de cada um, e abre o PR do bloco com a conta. O
«auto merge» do bloco é esta fila, e não o do GitHub: ela respeita o teste vencido
e o `unstable`. A fila só cuida desse PR — o ramo com esse nome EXATO; um
`bloco-x` de sessão não anda aqui (revisão do 07, S1). Ela pede a suíte quando ele
ainda não tem resultado (inclusive depois de um conserto empurrado no bloco) e o
mescla por merge commit — assim cada PR de dentro fecha como mesclado. PR comum
não ganha suíte própria nem entra sozinho: espera o bloco das 20h.

A FILA NUNCA MESCLA CI (03/12/2026, revisão do 07, S1/S2). Se a diferença do bloco
com a main toca na CI ou nas dependências (ci/sensiveis.py) — por exemplo, um
conserto do Auto-fix que afrouxa o anti-vazamento —, a fila não o mescla: põe o
`nao-mesclar` e comenta. PR de CI vai à main à mão, com o `ci-revisado` e a
palavra do titular. O rótulo `ci-revisado` não conta para a fila: ele não se
prende ao código que o titular viu.

O QUE O TOKEN DESTA RODADA FAZ NÃO DISPARA OUTRO WORKFLOW (regra do GitHub):
por isso a suíte e o anti-leak são pedidos por `workflow_dispatch`, que é a
exceção permitida.

    python ci/fila.py            (no GitHub Actions, com GITHUB_TOKEN e GITHUB_REPOSITORY)
    python ci/fila.py --ensaio   (só diz o que faria)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sensiveis import algum_sensivel  # noqa: E402

ROTULO_FORA_DA_FILA = "nao-mesclar"
# O ramo do bloco do dia (ci/bloco.py). Só PR de ramo com este nome EXATO anda na
# fila; o prefixo marca todo bloco, inclusive os montados à mão, que o bloco do dia
# não junta.
PREFIXO_DO_BLOCO = "bloco-"
RX_BLOCO_DO_DIA = re.compile(r"^bloco-[0-9]{8}$")   # [0-9]: o \d aceita dígito Unicode
ROTULO_CONFLITO = "conflito"
CONTEXTO_DA_SUITE = "suite"
CONTEXTO_DO_MAIN_TESTADO = "suite-main"
# O que muda tudo: se o main mexeu nisto depois do teste, o teste do PR venceu.
# `ci/suite/` é o ambiente da suíte (imagem, script); a fila e os workflows não mudam
# o resultado dos testes de um PR, e não entram aqui.
ARQUIVOS_DE_BASE = ("requirements", "tests/conftest.py", "banco_pg.py", "bd_nativo.py",
                    "app.py", "ci/suite/")
# O GitHub corta a lista de arquivos de uma comparação em 300: passou disso, não se sabe.
LIMITE_DA_COMPARACAO = 300
VERIFICACAO_ANTI_LEAK = "anti-leak"
# O nome do job da suíte (`suite.yml`). Não é exigido pela regra do main: quem responde
# por ela é o status `suite`. A verificação com este nome só conta a rodada
# `pull_request_target`; a de `workflow_dispatch` cai no commit do main.
VERIFICACAO_DA_SUITE = "suíte no contêiner"
# O que, vermelho ou pendente, a fila deixa de lado num PR `unstable` cujo status
# `suite` está verde: só a verificação velha da suíte, que o status mais novo substitui.
PENDENCIAS_SUBSTITUIDAS = frozenset({VERIFICACAO_DA_SUITE})


@dataclass
class Pr:
    numero: int
    criado_em: str
    rascunho: bool
    autor: str
    mesmo_repositorio: bool
    rotulos: set[str] = field(default_factory=set)
    estado_merge: str = "unknown"      # clean | behind | dirty | blocked | unstable | unknown
    suite: str | None = None           # success | failure | error | pending | None
    anti_leak: str | None = None       # success | failure | pending | None
    head: str = ""
    branch: str = ""
    suite_na_fila: bool = False        # rodada da suíte na fila do executor ou correndo
    toca_ci: bool = False              # a diferença com a main toca em ci/sensiveis.py
    teste_vencido: bool = False        # o main mudou, depois do teste, no que o PR toca
    # Verificações e status do head que não estão verdes, fora `suite`, `suite-main` e
    # o anti-leak. Só se apura com `unstable`; `None` é «não se apurou».
    pendencias: set[str] | None = None


def sobrepoe(do_main: list[str] | None, do_pr: list[str] | None) -> bool:
    """O que entrou no main depois do teste toca no PR? Lista `None` é lista cortada:
    não dá para saber, então toca."""
    if do_main is None or do_pr is None:
        return True
    if any(a.startswith(ARQUIVOS_DE_BASE) for a in do_main):
        return True
    return bool(set(do_main) & set(do_pr))


def elegivel(pr: Pr, dono: str) -> bool:
    return (not pr.rascunho and pr.autor == dono and pr.mesmo_repositorio
            and RX_BLOCO_DO_DIA.match(pr.branch) is not None
            and ROTULO_FORA_DA_FILA not in pr.rotulos)


def verde(pr: Pr) -> bool:
    return pr.suite == "success" and pr.anti_leak == "success"


def mesclavel(pr: Pr) -> bool:
    """O GitHub deixa a fila mesclar este PR sem travar em nada que importe?

    `clean` sempre. `unstable` — algo fora da regra do main está vermelho ou pendente —
    só quando TUDO o que não está verde é a verificação velha «suíte no contêiner» e o
    status `suite` é verde (20/11/2026, PRs #472 e #479).

    POR QUE NÃO ACEITAR TODO `unstable` COM A REGRA DO MAIN VERDE. A regra do main
    exige só `suite` e `anti-leak`, mas uma verificação não exigida que fica vermelha
    por motivo real (um workflow novo, um aviso que alguém ligou de propósito) é sinal
    de problema no PR; a fila mescla sozinha, sem ninguém olhando, e não deve passar
    por cima disso. A verificação da suíte é diferente: ela e o status `suite` medem a
    mesma coisa, e o status é o mais novo — a vermelha só ficou para trás porque a
    rodada nova grava a verificação no commit do main. Ignorar só ela resolve o PR
    parado sem esconder nenhum outro vermelho. Se um dia for preciso aceitar outra,
    ela entra em `PENDENCIAS_SUBSTITUIDAS`, com o motivo.

    `unstable` sem nenhuma pendência apurada (o GitHub viu algo que a fila não viu,
    ou mudou no meio) não entra: a próxima rodada olha de novo.
    """
    if pr.estado_merge == "clean":
        return True
    return (pr.estado_merge == "unstable" and pr.suite == "success"
            and bool(pr.pendencias) and pr.pendencias <= PENDENCIAS_SUBSTITUIDAS)


def correndo(pr: Pr) -> bool:
    return pr.suite == "pending" or pr.anti_leak == "pending" or pr.suite_na_fila


def decidir(prs: list[Pr], dono: str) -> list[tuple]:
    """O próximo passo da fila. Só calcula — quem age é `executar`.

    Devolve uma lista de ações: ("recusar_ci", n), ("mesclar", n), ("atualizar", n),
    ("disparar", n), ("marcar_conflito", n). Vazia: nada a fazer agora.
    """
    fila = sorted((p for p in prs if elegivel(p, dono)), key=lambda p: (p.criado_em, p.numero))
    # O bloco que toca na CI sai da fila antes de tudo, com o `nao-mesclar` (S1).
    for pr in fila:
        if pr.toca_ci:
            return [("recusar_ci", pr.numero)]
    for pr in fila:
        if verde(pr) and mesclavel(pr) and not pr.teste_vencido and not pr.suite_na_fila:
            return [("mesclar", pr.numero)]
    if any(correndo(p) for p in fila):
        return []
    acoes: list[tuple] = []
    for pr in fila:
        if pr.estado_merge == "dirty":
            if ROTULO_CONFLITO not in pr.rotulos:
                acoes.append(("marcar_conflito", pr.numero))
            continue
        if pr.suite in ("failure", "error") or pr.anti_leak == "failure":
            continue  # parado até um push novo
        if pr.estado_merge == "behind":
            return acoes + [("atualizar", pr.numero), ("disparar", pr.numero)]
        if pr.teste_vencido:
            # Sem atualizar a branch (12/11/2026): o commit de junção da fila sai em nome do
            # github-actions[bot], e o GitHub deixa o `pull_request` do anti-leak nele
            # esperando aprovação manual. A regra do main olha essa rodada parada, e o PR
            # verde não entra (#408, #424). A suíte já testa o PR junto com o main atual.
            return acoes + [("disparar", pr.numero)]
        if pr.suite is None or pr.anti_leak is None:
            return acoes + [("disparar", pr.numero)]
    return acoes


# ----------------------------------------------------------------- o GitHub


class GitHub:
    def __init__(self, repositorio: str, token: str):
        self.repo, self.token = repositorio, token

    def pedir(self, metodo: str, caminho: str, corpo: dict | None = None):
        url = caminho if caminho.startswith("https://") else f"https://api.github.com/repos/{self.repo}{caminho}"
        pedido = urllib.request.Request(url, method=metodo,
                                        data=json.dumps(corpo).encode() if corpo is not None else None,
                                        headers={"Authorization": f"Bearer {self.token}",
                                                 "Accept": "application/vnd.github+json",
                                                 "X-GitHub-Api-Version": "2022-11-28"})
        with urllib.request.urlopen(pedido, timeout=60) as r:
            texto = r.read()
        return json.loads(texto) if texto else None

    def prs(self) -> list[Pr]:
        lista = []
        for p in self.pedir("GET", "/pulls?state=open&base=main&per_page=100"):
            pr = Pr(numero=p["number"], criado_em=p["created_at"], rascunho=p["draft"],
                    autor=p["user"]["login"], head=p["head"]["sha"], branch=p["head"]["ref"],
                    mesmo_repositorio=(p["head"]["repo"] or {}).get("full_name") == self.repo,
                    rotulos={r["name"] for r in p.get("labels", [])})
            lista.append(pr)
        return lista

    def suites_na_fila(self) -> list[dict]:
        """As rodadas da suíte que ainda não terminaram (na fila do executor ou correndo)."""
        rodadas = []
        for estado in ("queued", "in_progress", "waiting", "pending", "requested"):
            rodadas += self.pedir(
                "GET", f"/actions/workflows/suite.yml/runs?status={estado}&per_page=100")["workflow_runs"]
        return rodadas

    def arquivos_do_pr(self, pr: Pr) -> list[str] | None:
        """Os caminhos que o PR muda contra a main, com a origem de cada renome.
        `None`: a lista não veio inteira."""
        arquivos: list[str] = []
        for pagina in range(1, 31):
            lote = self.pedir("GET", f"/pulls/{pr.numero}/files?per_page=100&page={pagina}")
            arquivos += [a["filename"] for a in lote]
            arquivos += [a["previous_filename"] for a in lote if a.get("previous_filename")]
            if len(lote) < 100:
                return arquivos
        return None

    def julgar_o_teste(self, pr: Pr, main_testado: str | None) -> None:
        """O main andou depois do teste, no que o PR toca? Sem o `suite-main` (rodada de
        antes desta regra), a referência é o ponto em que a branch saiu do main."""
        if main_testado is None:
            main_testado = self.pedir("GET", f"/compare/main...{pr.head}")["merge_base_commit"]["sha"]
        depois = self.pedir("GET", f"/compare/{main_testado}...main")
        if not depois.get("ahead_by"):
            pr.teste_vencido = False
            return
        do_main = [a["filename"] for a in depois.get("files") or []]
        if len(do_main) >= LIMITE_DA_COMPARACAO:
            do_main = None
        pr.teste_vencido = sobrepoe(do_main, self.arquivos_do_pr(pr))

    def completar(self, pr: Pr) -> None:
        detalhe = self.pedir("GET", f"/pulls/{pr.numero}")
        # O GitHub calcula o estado de merge em segundo plano: «unknown» na primeira vez.
        for _ in range(5):
            if detalhe.get("mergeable_state") not in (None, "unknown"):
                break
            time.sleep(3)
            detalhe = self.pedir("GET", f"/pulls/{pr.numero}")
        pr.estado_merge = detalhe.get("mergeable_state") or "unknown"
        pr.head = detalhe["head"]["sha"]
        estados = self.pedir("GET", f"/commits/{pr.head}/statuses?per_page=100")
        da_suite = [s for s in estados if s["context"] == CONTEXTO_DA_SUITE]
        pr.suite = da_suite[0]["state"] if da_suite else None   # o mais recente vem primeiro
        do_main = [s for s in estados if s["context"] == CONTEXTO_DO_MAIN_TESTADO]
        main_testado = (do_main[0].get("description") or "").strip() if do_main else ""
        corridas = self.pedir("GET", f"/commits/{pr.head}/check-runs?check_name={VERIFICACAO_ANTI_LEAK}")
        if corridas["check_runs"]:
            c = corridas["check_runs"][0]
            pr.anti_leak = "pending" if c["status"] != "completed" else (
                "success" if c["conclusion"] == "success" else "failure")
        if pr.estado_merge == "unstable":
            pr.pendencias = self.pendencias(pr, estados)
        if pr.suite == "success" and mesclavel(pr):
            self.julgar_o_teste(pr, main_testado if len(main_testado) == 40 else None)
        # Do head já lido: um push depois disto muda o head, e o merge (que leva o
        # `sha`) é recusado.
        pr.toca_ci = algum_sensivel(self.arquivos_do_pr(pr))

    def pendencias(self, pr: Pr, estados: list[dict]) -> set[str]:
        """O que não está verde no head, fora o que a regra do main exige (que a fila já
        olha por conta própria). Dos status, vale o mais novo de cada contexto; das
        verificações, o `filter=latest` do GitHub já dá a mais nova de cada nome."""
        exigidos = {CONTEXTO_DA_SUITE, CONTEXTO_DO_MAIN_TESTADO}
        nao_verdes: set[str] = set()
        vistos: set[str] = set()
        for s in estados:   # o mais recente vem primeiro
            if s["context"] in vistos:
                continue
            vistos.add(s["context"])
            if s["context"] not in exigidos and s["state"] != "success":
                nao_verdes.add(s["context"])
        corridas = self.pedir("GET", f"/commits/{pr.head}/check-runs?filter=latest&per_page=100")
        for c in corridas["check_runs"]:
            if c["name"] == VERIFICACAO_ANTI_LEAK:
                continue
            if c["status"] != "completed" or c["conclusion"] not in ("success", "neutral", "skipped"):
                nao_verdes.add(c["name"])
        return nao_verdes

    def mesclar(self, pr: Pr) -> None:
        self.pedir("PUT", f"/pulls/{pr.numero}/merge",
                   {"merge_method": "merge", "sha": pr.head})

    def atualizar(self, pr: Pr) -> None:
        self.pedir("PUT", f"/pulls/{pr.numero}/update-branch", {"expected_head_sha": pr.head})
        # Espera o novo head, para o anti-leak não conferir o commit antigo.
        for _ in range(20):
            time.sleep(3)
            novo = self.pedir("GET", f"/pulls/{pr.numero}")["head"]["sha"]
            if novo != pr.head:
                pr.head = novo
                return

    def disparar(self, pr: Pr) -> None:
        self.pedir("POST", "/actions/workflows/suite.yml/dispatches",
                   {"ref": "main", "inputs": {"pr": str(pr.numero)}})
        self.pedir("POST", "/actions/workflows/anti-leak.yml/dispatches", {"ref": pr.branch})

    def recusar_ci(self, pr: Pr) -> None:
        self.pedir("POST", f"/issues/{pr.numero}/labels", {"labels": [ROTULO_FORA_DA_FILA]})
        self.pedir("POST", f"/issues/{pr.numero}/comments", {"body": (
            "A fila não mescla este bloco: a diferença dele com a `main` **toca na CI ou nas "
            "dependências** (ci/sensiveis.py), e isso não entra pelo caminho automático. "
            "Tire o commit de CI do bloco (o bloco de amanhã se monta de novo sem ele), ou "
            "o titular revisa e mescla à mão.")})

    def marcar_conflito(self, pr: Pr) -> None:
        self.pedir("POST", f"/issues/{pr.numero}/labels", {"labels": [ROTULO_CONFLITO]})
        self.pedir("POST", f"/issues/{pr.numero}/comments", {"body": (
            "A fila de merge parou este PR: ele **conflita com o `main`**. Resolva o conflito "
            "(o rótulo `conflito` sai quando você o tirar) e a fila o retoma.")})


def na_fila(pr: Pr, rodadas: list[dict]) -> bool:
    """Há rodada da suíte deste PR ainda por terminar? Pelo nome (`suite #N`, os dois
    gatilhos) ou, nas rodadas de antes do nome, pela branch do `pull_request_target`."""
    for r in rodadas:
        if (r.get("display_title") or "").strip() == f"suite #{pr.numero}":
            return True
        if r.get("event") == "pull_request_target" and r.get("head_branch") == pr.branch:
            return True
    return False


def executar(gh: GitHub, dono: str, *, ensaio: bool = False, limite_de_merges: int = 5) -> list[tuple]:
    feito: list[tuple] = []
    for _ in range(limite_de_merges + 1):
        prs = gh.prs()
        rodadas = gh.suites_na_fila()
        for pr in prs:
            if elegivel(pr, dono):
                gh.completar(pr)
                pr.suite_na_fila = na_fila(pr, rodadas)
        acoes = decidir(prs, dono)
        por_numero = {p.numero: p for p in prs}
        for acao, numero in acoes:
            print(f"{acao} #{numero}")
            feito.append((acao, numero))
            if not ensaio:
                getattr(gh, acao)(por_numero[numero])
        if ensaio or not acoes or acoes[0][0] != "mesclar":
            return feito
        time.sleep(5)  # o main mudou: a próxima volta vê os outros atrás dele
    return feito


if __name__ == "__main__":
    repositorio = os.environ["GITHUB_REPOSITORY"]
    dono = os.environ.get("CG_FILA_DONO") or repositorio.split("/")[0]
    try:
        executar(GitHub(repositorio, os.environ["GITHUB_TOKEN"]), dono, ensaio="--ensaio" in sys.argv)
    except urllib.error.HTTPError as erro:
        print(f"GitHub respondeu {erro.code}: {erro.read()[:500]!r}")
        sys.exit(1)
