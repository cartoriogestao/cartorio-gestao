"""O BLOCO DO DIA — às 20h, todo PR pronto num ramo só, e uma suíte só (02/12/2026).

Ordem do titular (02/12/2026): «ajuste para que as suítes só rodem em um bloco
único uma vez por dia às 20h, com autofix ligado e auto merge». Antes, cada PR
pedia a suíte inteira (≈45 min no executor do reserva, um por vez), e numa noite
com 40 PRs a fila não andava.

O QUE FAZ (às 20h, pela tarefa agendada do Mac, numa cópia limpa do main):

  1. Lista TODOS os PRs abertos para o main da conta proprietária e do próprio
     repositório — inclusive os em rascunho e os com `nao-mesclar` (ordem do
     titular, 02/12/2026: «a suíte única precisa tirar tudo do rascunho e do
     nao mesclar e colocar tudo na suíte»). O PR que entra no bloco sai do
     rascunho e perde o `nao-mesclar`, com um comentário dizendo por quê.
  2. Cria o ramo `bloco-AAAAMMDD` a partir do main e junta cada PR, do mais
     antigo para o mais novo, com merge commit (`--no-ff`). Quando o bloco
     entra, cada PR de dentro fecha como MESCLADO.
  3. Fica fora, com comentário no PR: o que conflita (rótulo `conflito`) e o que
     muda a CI (`SENSIVEIS`) sem o rótulo `ci-revisado` do proprietário. O
     rótulo vale para o código que ele viu: o workflow `rotulo.yml` o tira de
     todo PR que receba push mexendo na CI (02/12/2026, revisão do 07, A1/A2).
  4. Empurra o ramo, abre o PR do bloco (ou atualiza o do dia) e pede a suíte
     e o anti-leak. Só depois de o PR do bloco existir fecha os blocos
     automáticos de dias anteriores (`bloco-AAAAMMDD` exato); um bloco montado
     à mão, de outro nome, não é tocado. Erro da API derruba a rodada.

QUEM ABRE O PR É A CONTA, PELO MAC (revisão do 07, B1). O repositório não deixa o
Actions criar PR, e PR do `github-actions[bot]` a suíte e a fila recusam. Por
isso o bloco não é um workflow: a tarefa agendada do Mac roda este script com o
token do `gh` da conta, que também pode empurrar workflow.

QUEM MESCLA É A FILA, NÃO O AUTO-MERGE DO GITHUB (revisão do 07, D1). Com a regra
do main sem `strict`, o auto-merge do GitHub mesclaria assim que `suite` e
`anti-leak` ficassem verdes, por cima do «teste vencido» e da recusa do
`unstable` da fila. A fila (ci/fila.py) mescla o bloco por merge commit quando
ele está verde e o teste ainda vale: é ela o «auto merge» do bloco.

Daí em diante a tarefa agendada liga o Auto-fix do app no PR do bloco: se a
suíte cair, a sessão acha o PR culpado e o tira do bloco rodando este script
de novo com `--sem N`; a fila pede a suíte de novo.

NADA DO PR RODA AQUI: só `git merge`. O código dos PRs roda apenas na suíte, no
contêiner sem rede (ci/suite/rodar.sh).

    GITHUB_TOKEN=$(gh auth token) GITHUB_REPOSITORY=dono/repo python ci/bloco.py
    ... python ci/bloco.py --ensaio      (só diz o que faria; não empurra nem abre PR)
    ... python ci/bloco.py --sem 640 --sem 641   (remonta o bloco do dia sem esses PRs)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fila as F  # noqa: E402

ROTULO_REVISADO = "ci-revisado"
# O que pede a revisão humana do proprietário (`ci-revisado`) antes de entrar no
# bloco: as de ci/suite/rodar.sh e tudo o que decide o que entra na main — a CI
# inteira, a regra do anti-vazamento e o teste dela (revisão do 07, A3).
SENSIVEIS = ("requirements.txt", "requirements-test.txt", "requirements-build.txt",
             "ci", ".github", ".gitleaks.toml", ".gitattributes",
             "tests/test_anti_vazamento.py", "tests/fixtures/anti_vazamento")
# Só o bloco AUTOMÁTICO de um dia: o bloco montado à mão tem outro nome.
RX_BLOCO_DO_DIA = re.compile(r"^bloco-\d{8}$")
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
    base: str = "main"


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
                               p.get("title", ""), rotulos, bool(p["draft"]), p.get("node_id", ""),
                               (p.get("base") or {}).get("ref", "main")))
    return sorted(saida, key=lambda c: (c.criado_em, c.numero))


def blocos_velhos(prs: list[dict], ramo_de_hoje: str) -> list[int]:
    """Os blocos automáticos de outros dias. O bloco montado à mão (outro nome, ex.
    `bloco-i-20261202`) não entra: pode estar em andamento (revisão do 07, B2)."""
    return [p["number"] for p in prs
            if RX_BLOCO_DO_DIA.match(p["head"]["ref"]) and p["head"]["ref"] != ramo_de_hoje]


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
        # --no-renames: o renome aparece como apagar a origem e criar o destino, e
        # os dois caminhos contam (revisão do 07, A3).
        mudados = git("diff", "--name-only", "--no-renames", f"origin/main...{c.head}").stdout.split()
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


def graphql(gh, consulta: str, variaveis: dict) -> dict:
    """GraphQL com erro que derruba a rodada (revisão do 07, E1): a API responde 200
    mesmo quando a mutação falha, com a lista `errors`."""
    r = gh.pedir("POST", "https://api.github.com/graphql", {"query": consulta, "variables": variaveis})
    if not isinstance(r, dict) or r.get("errors"):
        raise RuntimeError(f"GraphQL recusou: {(r or {}).get('errors')}")
    return r


def executar(gh: F.GitHub, dono: str, *, ensaio: bool = False, hoje: datetime | None = None,
             sem: set[int] | frozenset = frozenset()) -> dict:
    hoje = hoje or datetime.now(BRASILIA)
    ramo = f"{F.PREFIXO_DO_BLOCO}{hoje:%Y%m%d}"
    # Sem filtro de base: o PR empilhado (base = o ramo de outro PR) também entra, e
    # passa a ter base main — senão não fecharia como mesclado quando o bloco entra
    # (03/12/2026: #625, #627, #628 e #637 tinham base em outro ramo).
    prs = gh.pedir("GET", "/pulls?state=open&per_page=100")
    cands = [c for c in candidatos(prs, gh.repo, dono) if c.numero not in sem]
    velhos = blocos_velhos(prs, ramo)
    git("fetch", "-q", "origin", "main")
    dentro, fora, revisado = montar(cands, ramo)
    resumo = {"ramo": ramo, "dentro": [c.numero for c in dentro],
              "fora": {c.numero: m for c, m in fora}, "velhos": velhos, "ci_revisado": revisado}
    if ensaio or not dentro:
        return resumo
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
    confere = gh.pedir("GET", f"/pulls/{numero}")
    if confere["head"]["ref"] != ramo or confere["state"] != "open":
        raise RuntimeError(f"o PR do bloco #{numero} não ficou aberto no ramo {ramo}")
    if revisado:
        gh.pedir("POST", f"/issues/{numero}/labels", {"labels": [ROTULO_REVISADO]})
    elif ROTULO_REVISADO in {r["name"] for r in confere.get("labels", [])}:
        gh.pedir("DELETE", f"/issues/{numero}/labels/{ROTULO_REVISADO}")
    for c in dentro:
        soltou = []
        if c.base != "main":
            gh.pedir("PATCH", f"/pulls/{c.numero}", {"base": "main"})
            soltou.append(f"passou a ter base main (era {c.base})")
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
        if motivo.startswith("conflita"):
            gh.pedir("POST", f"/issues/{c.numero}/labels", {"labels": [F.ROTULO_CONFLITO]})
        gh.pedir("POST", f"/issues/{c.numero}/comments",
                 {"body": f"Ficou fora do bloco de hoje (#{numero}): {motivo}. "
                          "Entra no bloco de amanhã às 20h depois de resolvido."})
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


def main() -> int:
    repo, token = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]
    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise SystemExit("a cópia tem mudança não salva: rode numa cópia limpa do main")
    gh = F.GitHub(repo, token)
    dono = os.environ.get("CG_FILA_DONO") or repo.split("/")[0]
    sem = {int(sys.argv[i + 1]) for i, a in enumerate(sys.argv[:-1]) if a == "--sem"}
    resumo = executar(gh, dono, ensaio="--ensaio" in sys.argv, sem=sem)
    print(json.dumps(resumo, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
