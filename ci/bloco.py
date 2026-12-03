"""O BLOCO DO DIA — às 20h, todo PR pronto num ramo só, e uma suíte só (02/12/2026).

Ordem do titular (02/12/2026): «ajuste para que as suítes só rodem em um bloco
único uma vez por dia às 20h, com autofix ligado e auto merge». Antes, cada PR
pedia a suíte inteira (≈45 min no executor do reserva, um por vez), e numa noite
com 40 PRs a fila não andava.

O QUE FAZ (workflow `bloco.yml`, às 20h de Brasília, ou à mão):

  1. Lista TODOS os PRs abertos para o main da conta proprietária e do próprio
     repositório — inclusive os em rascunho e os com `nao-mesclar` (ordem do
     titular, 02/12/2026: «a suíte única precisa tirar tudo do rascunho e do
     nao mesclar e colocar tudo na suíte»). O PR que entra no bloco sai do
     rascunho e perde o `nao-mesclar`, com um comentário dizendo por quê. O
     bloco de outro dia que ainda esteja aberto é fechado: o bloco novo junta
     de novo todos os PRs dele.
  2. Cria o ramo `bloco-AAAAMMDD` a partir do main e junta cada PR, do mais
     antigo para o mais novo, com merge commit (`--no-ff`). Quando o bloco
     entra, cada PR de dentro fecha como MESCLADO.
  3. PR que conflita com o que já está no bloco fica de fora, com o rótulo
     `conflito` e um comentário. PR que muda dependência ou a própria CI
     (`SENSIVEIS`, as mesmas de ci/suite/rodar.sh) só entra com o rótulo
     `ci-revisado` do proprietário; entrando, o bloco ganha o rótulo também.
  4. Empurra o ramo, abre o PR do bloco, liga o auto-merge por merge commit e
     pede a suíte e o anti-leak (o token desta rodada não dispara o
     `pull_request`, então os dois vão por `workflow_dispatch`).

Daí em diante a fila (ci/fila.py) cuida do PR do bloco, e a tarefa agendada do
Mac liga o Auto-fix do app nele: se a suíte cair, uma sessão do Claude acha o
PR culpado, tira-o do bloco (ou conserta) e empurra; a fila pede a suíte de novo.

NADA DO PR RODA AQUI: só `git merge`, no executor do GitHub. O código dos PRs
roda apenas na suíte, no contêiner sem rede (ci/suite/rodar.sh).

    python ci/bloco.py            (no GitHub Actions, com GITHUB_TOKEN e GITHUB_REPOSITORY)
    python ci/bloco.py --ensaio   (só diz o que faria; não empurra nem abre PR)
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fila as F  # noqa: E402

ROTULO_REVISADO = "ci-revisado"
# As mesmas de ci/suite/rodar.sh: mudança aqui pede revisão humana antes da suíte.
SENSIVEIS = ("requirements.txt", "requirements-test.txt", "requirements-build.txt",
             "ci/suite", ".github")
BRASILIA = timezone(timedelta(hours=-3))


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


def sensivel(arquivo: str) -> bool:
    return any(arquivo == s or arquivo.startswith(s.rstrip("/") + "/") for s in SENSIVEIS)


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
                               p.get("title", ""), rotulos, bool(p["draft"]), p.get("node_id", "")))
    return sorted(saida, key=lambda c: (c.criado_em, c.numero))


def blocos_velhos(prs: list[dict], ramo_de_hoje: str) -> list[int]:
    return [p["number"] for p in prs
            if p["head"]["ref"].startswith(F.PREFIXO_DO_BLOCO) and p["head"]["ref"] != ramo_de_hoje]


def git(*args: str, ok=(0,)) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", *args], capture_output=True, text=True)
    if r.returncode not in ok:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r


def montar(cands: list[Candidato], ramo: str) -> tuple[list[Candidato], list[tuple[Candidato, str]], bool]:
    """Junta os candidatos no ramo, a partir de origin/main. Devolve os que
    entraram, os que ficaram de fora (com o motivo) e se algum entrou mudando a CI."""
    git("checkout", "-q", "-B", ramo, "origin/main")
    dentro, fora, revisado = [], [], False
    for c in cands:
        git("fetch", "-q", "origin", c.head)
        mudados = git("diff", "--name-only", f"origin/main...{c.head}").stdout.split()
        if any(a.startswith(".github/workflows/") for a in mudados):
            # O token do Actions não pode empurrar workflow (falta a permissão
            # `workflows`, que o GITHUB_TOKEN não tem): esse PR vai num bloco à mão.
            fora.append((c, "muda um workflow em .github/workflows, e o bloco automático não "
                            "pode empurrar workflow; vai num bloco montado à mão"))
            continue
        if any(sensivel(a) for a in mudados):
            if ROTULO_REVISADO not in c.rotulos:
                fora.append((c, "muda dependência ou a CI e não tem o rótulo «ci-revisado»"))
                continue
        r = git("merge", "--no-ff", "-q", "-m",
                f"Bloco {ramo[len(F.PREFIXO_DO_BLOCO):]}: junta #{c.numero} ({c.head[:8]})",
                c.head, ok=(0, 1))
        if r.returncode != 0:
            conflitos = git("diff", "--name-only", "--diff-filter=U").stdout.split()
            git("merge", "--abort", ok=(0, 128))
            fora.append((c, "conflita com o que já está no bloco em " + ", ".join(conflitos[:8])))
            continue
        if any(sensivel(a) for a in mudados):
            revisado = True
        dentro.append(c)
    return dentro, fora, revisado


def corpo(ramo: str, dentro: list[Candidato], fora: list[tuple[Candidato, str]]) -> str:
    linhas = [f"Bloco do dia ({ramo}), montado sozinho às 20h por `ci/bloco.py`.",
              "", "Cada PR entra por merge commit e fecha como mesclado quando o bloco entra.",
              "", "**Dentro:**"]
    linhas += [f"- #{c.numero} ({c.head[:8]}) {c.titulo}" for c in dentro]
    if fora:
        linhas += ["", "**Fora:**"]
        linhas += [f"- #{c.numero}: {motivo}" for c, motivo in fora]
    linhas += ["", "Se a suíte cair, a sessão com o Auto-fix acha o culpado, tira-o do bloco ou "
               "conserta, e empurra aqui; a fila pede a suíte de novo."]
    return "\n".join(linhas)


def executar(gh: F.GitHub, dono: str, *, ensaio: bool = False, hoje: datetime | None = None) -> dict:
    hoje = hoje or datetime.now(BRASILIA)
    ramo = f"{F.PREFIXO_DO_BLOCO}{hoje:%Y%m%d}"
    prs = gh.pedir("GET", "/pulls?state=open&base=main&per_page=100")
    cands = candidatos(prs, gh.repo, dono)
    velhos = blocos_velhos(prs, ramo)
    git("fetch", "-q", "origin", "main")
    dentro, fora, revisado = montar(cands, ramo)
    resumo = {"ramo": ramo, "dentro": [c.numero for c in dentro],
              "fora": {c.numero: m for c, m in fora}, "velhos": velhos, "ci_revisado": revisado}
    if ensaio or not dentro:
        return resumo
    for n in velhos:
        gh.pedir("POST", f"/issues/{n}/comments",
                 {"body": f"Fechado: o bloco de hoje (`{ramo}`) junta de novo os PRs deste."})
        gh.pedir("PATCH", f"/pulls/{n}", {"state": "closed"})
    git("push", "-q", "-f", "origin", f"{ramo}:refs/heads/{ramo}")
    existente = [p for p in prs if p["head"]["ref"] == ramo]
    texto = corpo(ramo, dentro, fora)
    if existente:
        numero = existente[0]["number"]
        gh.pedir("PATCH", f"/pulls/{numero}", {"body": texto})
        no = existente[0]["node_id"]
    else:
        novo = gh.pedir("POST", "/pulls", {"title": f"Bloco do dia {hoje:%d/%m/%Y}: {len(dentro)} PRs",
                                           "head": ramo, "base": "main", "body": texto})
        numero, no = novo["number"], novo["node_id"]
    if revisado:
        gh.pedir("POST", f"/issues/{numero}/labels", {"labels": [ROTULO_REVISADO]})
    for c in dentro:
        soltou = []
        if c.rascunho:
            gh.pedir("POST", "https://api.github.com/graphql", {
                "query": "mutation($id:ID!){markPullRequestReadyForReview(input:{pullRequestId:$id})"
                         "{clientMutationId}}", "variables": {"id": c.no}})
            soltou.append("saiu do rascunho")
        if F.ROTULO_FORA_DA_FILA in c.rotulos:
            gh.pedir("DELETE", f"/issues/{c.numero}/labels/{F.ROTULO_FORA_DA_FILA}")
            soltou.append(f"perdeu o rótulo «{F.ROTULO_FORA_DA_FILA}»")
        if soltou:
            gh.pedir("POST", f"/issues/{c.numero}/comments",
                     {"body": f"Entrou no bloco de hoje (#{numero}) e {' e '.join(soltou)}: "
                              "ordem do titular de 02/12/2026, a suíte única leva todos os PRs."})
    for c, motivo in fora:
        if motivo.startswith("conflita"):
            gh.pedir("POST", f"/issues/{c.numero}/labels", {"labels": [F.ROTULO_CONFLITO]})
        gh.pedir("POST", f"/issues/{c.numero}/comments",
                 {"body": f"Ficou fora do bloco de hoje (#{numero}): {motivo}. "
                          "Entra no bloco de amanhã às 20h depois de resolvido."})
    gh.pedir("POST", "https://api.github.com/graphql", {
        "query": "mutation($id:ID!){enablePullRequestAutoMerge(input:{pullRequestId:$id,"
                 "mergeMethod:MERGE}){clientMutationId}}",
        "variables": {"id": no}})
    gh.pedir("POST", "/actions/workflows/suite.yml/dispatches",
             {"ref": "main", "inputs": {"pr": str(numero)}})
    gh.pedir("POST", "/actions/workflows/anti-leak.yml/dispatches", {"ref": ramo})
    resumo["pr"] = numero
    return resumo


def main() -> int:
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    gh = F.GitHub(repo, token)
    dono = os.environ.get("CG_FILA_DONO") or repo.split("/")[0]
    resumo = executar(gh, dono, ensaio="--ensaio" in sys.argv)
    print(json.dumps(resumo, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
