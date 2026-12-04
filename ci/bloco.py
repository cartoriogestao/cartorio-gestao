"""O BLOCO DO DIA — às 20h, todo PR pronto num ramo só, e uma suíte só (02/12/2026).

Ordem do titular (02/12/2026): «ajuste para que as suítes só rodem em um bloco
único uma vez por dia às 20h, com autofix ligado e auto merge». Antes, cada PR
pedia a suíte inteira (≈45 min no executor do reserva, um por vez), e numa noite
com 40 PRs a fila não andava.

O QUE FAZ (às 20h, pelo lançador `ci/bloco_mac.sh`, num clone só dele, em origin/main):

  1. Lista TODOS os PRs abertos da conta proprietária e do próprio repositório —
     inclusive os em rascunho e os com `nao-mesclar` (ordem do titular, 02/12/2026:
     «a suíte única precisa tirar tudo do rascunho e do nao mesclar e colocar tudo
     na suíte»). O PR que entra no bloco sai do rascunho e perde o `nao-mesclar`,
     com um comentário dizendo por quê.
  2. Cria o ramo `bloco-AAAAMMDD` a partir da main e junta cada PR, do mais antigo
     para o mais novo, com merge commit (`--no-ff`). Quando o bloco entra, cada PR
     de dentro fecha como MESCLADO.
  3. Fica fora, com comentário no PR:
       - o que conflita (rótulo `conflito`);
       - o que toca na CI ou nas dependências (`ci/sensiveis.py`). Esse nunca entra
         no bloco automático: vai à main à mão, com o `ci-revisado` e a palavra do
         titular (revisão do 07, S1/S2, 03/12/2026);
       - o empilhado (base num ramo de outro PR) cujo PR de baixo ficou fora, pelo
         motivo que for — inclusive o `--sem`. A base do empilhado não muda antes de
         o bloco entrar (revisão do 07, S3): só quando o ramo de baixo já está na
         main ele passa a ter base main.
  4. Empurra o ramo, abre o PR do bloco (ou atualiza o do dia) e pede a suíte e o
     anti-leak. Só depois de o PR do bloco existir fecha os blocos automáticos de
     dias anteriores (`bloco-AAAAMMDD` exato); um bloco montado à mão, de outro
     nome, não é tocado. Erro da API derruba a rodada.

QUEM ABRE O PR É A CONTA, PELO MAC (revisão do 07, B1). O repositório não deixa o
Actions criar PR, e PR do `github-actions[bot]` a suíte e a fila recusam.

ONDE RODA (revisão do 07, S4). Nunca no checkout das sessões. O lançador
`ci/bloco_mac.sh` mantém um clone só do bloco, põe-no em origin/main, copia este
arquivo, o `fila.py` e o `sensiveis.py` DA MAIN para uma pasta à parte e roda de lá
com `python3 -I`. O `main()` confere de novo: recusa se a cópia não está em
origin/main, se tem arquivo solto, ou se o script que roda não é o da main. O git
roda sem a configuração global e de sistema e sem hooks.

QUEM MESCLA É A FILA, NÃO O AUTO-MERGE DO GITHUB (revisão do 07, D1). A fila
(ci/fila.py) mescla o bloco por merge commit quando ele está verde, o teste ainda
vale e a diferença com a main não toca na CI: é ela o «auto merge» do bloco.

Se a suíte cair, a tarefa agendada acha o PR culpado pelo comentário da suíte e
remonta o bloco pelo lançador com `--sem N`; a fila pede a suíte de novo.

NADA DO PR RODA AQUI: só `git merge`. O código dos PRs roda apenas na suíte, no
contêiner sem rede (ci/suite/rodar.sh).

    ci/bloco_mac.sh                  (o jeito de rodar)
    ci/bloco_mac.sh --ensaio         (só diz o que faria; não empurra nem abre PR)
    ci/bloco_mac.sh --sem 640 --sem 641   (remonta o bloco do dia sem esses PRs)
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fila as F  # noqa: E402
from sensiveis import algum_sensivel, sensivel  # noqa: E402,F401

RX_BLOCO_DO_DIA = F.RX_BLOCO_DO_DIA
BRASILIA = timezone(timedelta(hours=-3))
# Os arquivos que o lançador copia da main e que o `main()` confere contra ela.
CONFIAVEIS = ("bloco.py", "fila.py", "sensiveis.py")

FORA_CI = ("toca na CI ou nas dependências, e isso não entra no bloco automático. "
           "Vai à main à mão, com o rótulo «ci-revisado» e a palavra do titular")
FORA_SEM = "tirado do bloco de hoje com --sem (suspeito de derrubar a suíte)"
FORA_NA_MAIN = "o que ele traz já está na main"


@dataclass
class Candidato:
    numero: int
    criado_em: str
    head: str
    branch: str
    titulo: str = ""
    rotulos: set[str] = field(default_factory=set)
    rascunho: bool = False
    no: str = ""
    base: str = "main"


def candidatos(prs: list[dict], repo: str, dono: str) -> list[Candidato]:
    """Os PRs que entram no bloco, do mais antigo para o mais novo. Rascunho e
    `nao-mesclar` também entram: o bloco os tira desse estado."""
    saida = []
    for p in prs:
        ramo = p["head"]["ref"]
        rotulos = {r["name"] for r in p.get("labels", [])}
        if (p["user"]["login"] != dono
                or (p["head"]["repo"] or {}).get("full_name") != repo
                or ramo.startswith(F.PREFIXO_DO_BLOCO)):
            continue
        saida.append(Candidato(p["number"], p["created_at"], p["head"]["sha"], ramo,
                               p.get("title", ""), rotulos, bool(p["draft"]), p.get("node_id", ""),
                               (p.get("base") or {}).get("ref", "main")))
    return sorted(saida, key=lambda c: (c.criado_em, c.numero))


def ordenar(cands: list[Candidato]) -> list[Candidato]:
    """A ordem de junção: do mais antigo para o mais novo, mas o PR de baixo de uma
    pilha sempre antes do empilhado sobre ele."""
    por_ramo = {c.branch: c for c in cands}
    saida: list[Candidato] = []
    vistos: set[int] = set()

    def por(c: Candidato, caminho: frozenset) -> None:
        if c.numero in vistos:
            return
        baixo = por_ramo.get(c.base)
        if baixo is not None and baixo.numero not in caminho:
            por(baixo, caminho | {c.numero})
        vistos.add(c.numero)
        saida.append(c)

    for c in cands:
        por(c, frozenset())
    return saida


def do_bloco(p: dict, repo: str, dono: str) -> bool:
    """PR de bloco automático aberto pela conta, no próprio repositório. Um PR de
    fork com ramo `bloco-<hoje>` não conta (revisão 668c do 07)."""
    return (RX_BLOCO_DO_DIA.match(p["head"]["ref"]) is not None and p["user"]["login"] == dono
            and (p["head"]["repo"] or {}).get("full_name") == repo)


def blocos_velhos(prs: list[dict], ramo_de_hoje: str, repo: str, dono: str) -> list[int]:
    """Os blocos automáticos de outros dias. O bloco montado à mão (outro nome, ex.
    `bloco-i-20261202`) não entra: pode estar em andamento (revisão do 07, B2)."""
    return [p["number"] for p in prs if do_bloco(p, repo, dono) and p["head"]["ref"] != ramo_de_hoje]


# ----------------------------------------------------------------- o git

# O ambiente do git nesta rodada (revisão do 07, 2.2): sem a configuração global e de
# sistema (filtros, `include`, ajudantes de fora), sem hooks, e com a identidade e a
# credencial passadas por variável de ambiente — nunca na linha de comando.
AMBIENTE: dict[str, str] | None = None


def configurar_git(dono: str, token: str) -> None:
    global AMBIENTE
    cred = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    pares = [("core.hooksPath", os.devnull), ("commit.gpgsign", "false"),
             ("user.name", dono), ("user.email", f"{dono}@users.noreply.github.com"),
             ("http.https://github.com/.extraheader", f"AUTHORIZATION: basic {cred}")]
    # Nada de GIT_* herdado (GIT_DIR, GIT_WORK_TREE, GIT_CONFIG_PARAMETERS...).
    amb = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    amb.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_CONFIG_COUNT=str(len(pares)))
    for i, (k, v) in enumerate(pares):
        amb[f"GIT_CONFIG_KEY_{i}"], amb[f"GIT_CONFIG_VALUE_{i}"] = k, v
    AMBIENTE = amb


def git(*args: str, ok=(0,)) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", *args], capture_output=True, text=True, env=AMBIENTE)
    if r.returncode not in ok:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r


def na_main(ref: str) -> bool:
    return git("merge-base", "--is-ancestor", ref, "origin/main", ok=(0, 1)).returncode == 0


def montar(cands: list[Candidato], ramo: str, sem: set[int] | frozenset = frozenset()
           ) -> tuple[list[Candidato], list[tuple[Candidato, str]]]:
    """Junta os candidatos no ramo, a partir de origin/main. Devolve os que entraram
    e os que ficaram de fora, com o motivo."""
    git("checkout", "-q", "-B", ramo, "origin/main")
    dentro: list[Candidato] = []
    fora: list[tuple[Candidato, str]] = []
    pr_do_ramo = {c.branch: c.numero for c in cands}
    ramos_dentro = {"main"}
    for c in ordenar(cands):
        if c.numero in sem:
            fora.append((c, FORA_SEM))
            continue
        if c.base not in ramos_dentro:
            if c.base in pr_do_ramo:
                fora.append((c, f"está empilhado sobre #{pr_do_ramo[c.base]}, que ficou fora do bloco"))
            else:
                fora.append((c, f"está empilhado sobre o ramo {c.base}, que não é de um PR aberto "
                                "desta conta nem está na main"))
            continue
        git("fetch", "-q", "origin", c.head)
        if na_main(c.head):
            fora.append((c, FORA_NA_MAIN))
            continue
        # --no-renames: o renome aparece como apagar a origem e criar o destino, e
        # os dois caminhos contam (revisão do 07, A3).
        mudados = git("diff", "--name-only", "--no-renames", f"origin/main...{c.head}").stdout.split()
        if algum_sensivel(mudados):
            fora.append((c, FORA_CI))
            continue
        r = git("merge", "--no-ff", "-q", "-m",
                f"Bloco {ramo[len(F.PREFIXO_DO_BLOCO):]}: junta #{c.numero} ({c.head[:8]})",
                c.head, ok=(0, 1))
        if r.returncode != 0:
            conflitos = git("diff", "--name-only", "--diff-filter=U").stdout.split()
            git("merge", "--abort", ok=(0, 128))
            fora.append((c, "conflita com o que já está no bloco em " + ", ".join(conflitos[:8])))
            continue
        dentro.append(c)
        ramos_dentro.add(c.branch)
    return dentro, fora


def corpo(ramo: str, dentro: list[Candidato], fora: list[tuple[Candidato, str]]) -> str:
    linhas = [f"Bloco do dia ({ramo}), montado sozinho às 20h por `ci/bloco.py`.",
              "", "Cada PR entra por merge commit e fecha como mesclado quando o bloco entra.",
              "", "**Dentro:**"]
    linhas += [f"- #{c.numero} ({c.head[:8]}) {c.titulo}" for c in dentro]
    if fora:
        linhas += ["", "**Fora:**"]
        linhas += [f"- #{c.numero}: {motivo}" for c, motivo in fora]
    linhas += ["", "Se a suíte cair, a tarefa agendada acha o culpado pelo comentário da suíte e "
               "remonta o bloco sem ele (`ci/bloco_mac.sh --sem N`); a fila pede a suíte de novo.",
               "", "Quem mescla é a fila, e só se a diferença com a main não tocar na CI."]
    return "\n".join(linhas)


def graphql(gh, consulta: str, variaveis: dict) -> dict:
    """GraphQL com erro que derruba a rodada (revisão do 07, E1): a API responde 200
    mesmo quando a mutação falha, com a lista `errors`."""
    r = gh.pedir("POST", "https://api.github.com/graphql", {"query": consulta, "variables": variaveis})
    if not isinstance(r, dict) or r.get("errors"):
        raise RuntimeError(f"GraphQL recusou: {(r or {}).get('errors')}")
    return r


def listar_prs(gh) -> list[dict]:
    prs: list[dict] = []
    for pagina in range(1, 21):
        lote = gh.pedir("GET", f"/pulls?state=open&per_page=100&page={pagina}")
        prs += lote
        if len(lote) < 100:
            return prs
    raise RuntimeError("mais de 2000 PRs abertos: a lista não veio inteira")


def soltar_de_ramo_ja_mesclado(gh, cands: list[Candidato], *, ensaio: bool) -> None:
    """O empilhado cujo ramo de baixo já está na main (o bloco de ontem entrou) passa
    a ter base main. Antes disso a base não muda (revisão do 07, S3)."""
    ramos = {c.branch for c in cands}
    for c in cands:
        if c.base == "main" or c.base in ramos:
            continue
        if git("fetch", "-q", "origin", f"refs/heads/{c.base}", ok=(0, 128)).returncode != 0:
            continue    # o ramo de baixo sumiu: o GitHub já reapontou, ou o PR segue fora
        if not na_main("FETCH_HEAD"):
            continue
        if not ensaio:
            gh.pedir("PATCH", f"/pulls/{c.numero}", {"base": "main"})
            gh.pedir("POST", f"/issues/{c.numero}/comments",
                     {"body": f"Passou a ter base main: o ramo de baixo ({c.base}) já está na main."})
        c.base = "main"


def executar(gh: F.GitHub, dono: str, *, ensaio: bool = False, hoje: datetime | None = None,
             sem: set[int] | frozenset = frozenset()) -> dict:
    hoje = hoje or datetime.now(BRASILIA)
    ramo = f"{F.PREFIXO_DO_BLOCO}{hoje:%Y%m%d}"
    prs = listar_prs(gh)
    cands = candidatos(prs, gh.repo, dono)
    velhos = blocos_velhos(prs, ramo, gh.repo, dono)
    git("fetch", "-q", "origin", "main")
    soltar_de_ramo_ja_mesclado(gh, cands, ensaio=ensaio)
    dentro, fora = montar(cands, ramo, sem)
    resumo = {"ramo": ramo, "dentro": [c.numero for c in dentro],
              "fora": {c.numero: m for c, m in fora}, "velhos": velhos}
    if ensaio:
        return resumo
    existente = [p for p in prs if p["head"]["ref"] == ramo and do_bloco(p, gh.repo, dono)]
    if not dentro:
        # Bloco vazio (ex.: o --sem tirou o último): o PR do dia, se houver, fecha, para
        # não ficar aberto com o culpado dentro (revisão do 07, «depois», 2).
        for p in existente:
            gh.pedir("POST", f"/issues/{p['number']}/comments",
                     {"body": "Fechado: o bloco de hoje ficou vazio na remontagem."})
            gh.pedir("PATCH", f"/pulls/{p['number']}", {"state": "closed"})
        return resumo
    git("push", "-q", "-f", "origin", f"{ramo}:refs/heads/{ramo}")
    texto = corpo(ramo, dentro, fora)
    if existente:
        numero = existente[0]["number"]
        gh.pedir("PATCH", f"/pulls/{numero}", {"body": texto})
    else:
        novo = gh.pedir("POST", "/pulls", {"title": f"Bloco do dia {hoje:%d/%m/%Y}: {len(dentro)} PRs",
                                           "head": ramo, "base": "main", "body": texto})
        numero = novo["number"]
    confere = gh.pedir("GET", f"/pulls/{numero}")
    if confere["head"]["ref"] != ramo or confere["state"] != "open":
        raise RuntimeError(f"o PR do bloco #{numero} não ficou aberto no ramo {ramo}")
    if F.ROTULO_FORA_DA_FILA in {r["name"] for r in confere.get("labels", [])}:
        # A fila o pôs porque um commit empurrado no bloco tocava na CI. O bloco
        # acabou de ser remontado do zero, com o filtro: o rótulo sai, e a fila
        # confere a diferença com a main de novo a cada rodada.
        gh.pedir("DELETE", f"/issues/{numero}/labels/{F.ROTULO_FORA_DA_FILA}")
        gh.pedir("POST", f"/issues/{numero}/comments",
                 {"body": "Remontado do zero pelo ci/bloco.py, sem o commit de CI: o «nao-mesclar» saiu."})
    for c in dentro:
        soltou = []
        if c.rascunho:
            graphql(gh, "mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id})"
                        "{clientMutationId}}", {"id": c.no})
            soltou.append("saiu do rascunho")
        if F.ROTULO_FORA_DA_FILA in c.rotulos:
            gh.pedir("DELETE", f"/issues/{c.numero}/labels/{F.ROTULO_FORA_DA_FILA}")
            soltou.append(f"perdeu o rótulo «{F.ROTULO_FORA_DA_FILA}»")
        if soltou:
            gh.pedir("POST", f"/issues/{c.numero}/comments",
                     {"body": f"Entrou no bloco de hoje (#{numero}) e {', '.join(soltou)}: "
                              "ordem do titular de 02/12/2026, a suíte única leva todos os PRs."})
    for c, motivo in fora:
        if motivo == FORA_NA_MAIN:
            gh.pedir("POST", f"/issues/{c.numero}/comments",
                     {"body": "Fechado: o que este PR traz já está na main (entrou por um bloco)."})
            gh.pedir("PATCH", f"/pulls/{c.numero}", {"state": "closed"})
            continue
        if motivo.startswith("conflita"):
            gh.pedir("POST", f"/issues/{c.numero}/labels", {"labels": [F.ROTULO_CONFLITO]})
        gh.pedir("POST", f"/issues/{c.numero}/comments",
                 {"body": f"Ficou fora do bloco de hoje (#{numero}): {motivo}."})
    gh.pedir("POST", "/actions/workflows/suite.yml/dispatches",
             {"ref": "main", "inputs": {"pr": str(numero)}})
    gh.pedir("POST", "/actions/workflows/anti-leak.yml/dispatches", {"ref": ramo})
    # Só agora, com o PR de hoje aberto e conferido, saem os de dias anteriores (E1).
    for n in velhos:
        gh.pedir("POST", f"/issues/{n}/comments",
                 {"body": f"Fechado: o bloco de hoje (#{numero}) junta de novo os PRs deste."})
        gh.pedir("PATCH", f"/pulls/{n}", {"state": "closed"})
    resumo["pr"] = numero
    return resumo


def conferir_a_copia(pasta_do_script: str) -> str | None:
    """Por que esta cópia não serve para montar o bloco (revisão do 07, S4), ou None.
    Chame depois do `git fetch origin main`."""
    if git("rev-parse", "HEAD").stdout.strip() != git("rev-parse", "origin/main").stdout.strip():
        return "a cópia não está em origin/main: rode pelo ci/bloco_mac.sh"
    if git("status", "--porcelain", "--ignored").stdout.strip():
        return "a cópia tem arquivo mudado ou solto: rode pelo ci/bloco_mac.sh"
    for nome in CONFIAVEIS:
        da_main = subprocess.run(["git", "show", f"origin/main:ci/{nome}"], capture_output=True,
                                 env=AMBIENTE).stdout
        with open(os.path.join(pasta_do_script, nome), "rb") as f:
            if f.read() != da_main:
                return f"o ci/{nome} que roda não é o da main"
    return None


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Monta o bloco do dia (ver o começo do arquivo).")
    p.add_argument("--ensaio", action="store_true", help="só diz o que faria")
    p.add_argument("--sem", type=int, action="append", default=[], metavar="N",
                   help="remonta sem o PR N (e sem os empilhados sobre ele)")
    a = p.parse_args(argv)
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    dono = os.environ.get("CG_FILA_DONO") or repo.split("/")[0]
    configurar_git(dono, token)
    git("fetch", "-q", "origin", "main")
    motivo = conferir_a_copia(os.path.dirname(os.path.abspath(__file__)))
    if motivo:
        raise SystemExit(f"recusado: {motivo}")
    resumo = executar(F.GitHub(repo, token), dono, ensaio=a.ensaio, sem=set(a.sem))
    print(json.dumps(resumo, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
