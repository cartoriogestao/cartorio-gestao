"""O `ci-revisado` vale para o código que o proprietário viu (02/12/2026, revisão do 07, A1/A2).

O rótulo é a revisão humana do proprietário sobre uma mudança de CI ou de
dependência. Se depois dele entra um commit que mexe de novo nisso — inclusive um
conserto do Auto-fix no bloco do dia —, o rótulo passaria a cobrir código que
ninguém revisou.

COMO SE CONFERE, NA HORA DE USAR O RÓTULO. O GitHub passou a recusar o
`pull_request_target` em repositório público (03/12/2026, rodadas em
`startup_failure`), então não há workflow que tire o rótulo a cada push. Quem
usa o rótulo confere antes: o `ci/bloco.py`, ao pôr um PR de CI no bloco, e a
fila (`ci/fila.py`), antes de mesclar. Vale o rótulo quando:
  - houve o evento «labeled ci-revisado» e nenhum push forçado depois dele;
  - nenhum dos commits do PR com data posterior ao rótulo (folga de
    `FOLGA_S`, pelo relógio de quem fez o commit) mexe em `SENSIVEIS`;
  - dá para saber: comparação cortada, ou todos os últimos `ULTIMOS` commits
    depois do rótulo, contam como «não vale».
Não valendo, quem conferiu tira o rótulo e deixa um comentário.
"""
from __future__ import annotations

from datetime import datetime, timedelta

ROTULO_REVISADO = "ci-revisado"
# O que pede a revisão humana do proprietário (`ci-revisado`): as de
# ci/suite/rodar.sh e tudo o que decide o que entra na main — a CI inteira, a
# regra do anti-vazamento e o teste dela (revisão do 07, A3).
SENSIVEIS = ("requirements.txt", "requirements-test.txt", "requirements-build.txt",
             "ci", ".github", ".gitleaks.toml", ".gitattributes",
             "tests/test_anti_vazamento.py", "tests/fixtures/anti_vazamento")
FOLGA_S = 120
ULTIMOS = 100
LIMITE_DE_ARQUIVOS = 300

CONSULTA = """query($dono:String!,$nome:String!,$n:Int!){repository(owner:$dono,name:$nome){
pullRequest(number:$n){commits(last:%d){nodes{commit{oid committedDate}}}}}}""" % ULTIMOS


def sensivel(arquivo: str) -> bool:
    return any(arquivo == s or arquivo.startswith(s.rstrip("/") + "/") for s in SENSIVEIS)


def _quando(texto: str) -> datetime:
    return datetime.fromisoformat(texto.replace("Z", "+00:00"))


def momento_do_rotulo(eventos: list[dict]) -> tuple[datetime | None, bool]:
    """Quando o rótulo foi posto pela última vez, e se houve push forçado depois."""
    posto, forcado = None, []
    for e in eventos:
        if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == ROTULO_REVISADO:
            posto = _quando(e["created_at"])
        elif e.get("event") == "head_ref_force_pushed":
            forcado.append(_quando(e["created_at"]))
    return posto, bool(posto and any(f > posto for f in forcado))


def depois_do_rotulo(commits: list[dict], posto: datetime) -> list[str] | None:
    """Os commits com data posterior ao rótulo. `None`: não dá para saber (todos os
    últimos `ULTIMOS` são posteriores, e pode haver mais)."""
    limite = posto + timedelta(seconds=FOLGA_S)
    depois = [c["oid"] for c in commits if _quando(c["committedDate"]) > limite]
    if len(commits) >= ULTIMOS and len(depois) == len(commits):
        return None
    return depois


def em_dia(gh, numero: int) -> bool:
    """O `ci-revisado` do PR ainda vale para o código dele?"""
    eventos: list[dict] = []
    for pagina in range(1, 11):
        lote = gh.pedir("GET", f"/issues/{numero}/events?per_page=100&page={pagina}")
        eventos += lote
        if len(lote) < 100:
            break
    posto, forcado = momento_do_rotulo(eventos)
    if posto is None or forcado:
        return False
    dono, nome = gh.repo.split("/")
    r = gh.pedir("POST", "https://api.github.com/graphql",
                 {"query": CONSULTA, "variables": {"dono": dono, "nome": nome, "n": numero}})
    if not isinstance(r, dict) or r.get("errors"):
        return False
    nos = r["data"]["repository"]["pullRequest"]["commits"]["nodes"]
    depois = depois_do_rotulo([n["commit"] for n in nos], posto)
    if depois is None:
        return False
    for sha in depois:
        arquivos = gh.pedir("GET", f"/commits/{sha}").get("files") or []
        if len(arquivos) >= LIMITE_DE_ARQUIVOS:
            return False
        for a in arquivos:
            for caminho in (a.get("filename"), a.get("previous_filename")):
                if caminho and sensivel(caminho):
                    return False
    return True


def tirar(gh, numero: int, motivo: str) -> None:
    gh.pedir("DELETE", f"/issues/{numero}/labels/{ROTULO_REVISADO}")
    gh.pedir("POST", f"/issues/{numero}/comments", {"body":
             f"O rótulo «{ROTULO_REVISADO}» saiu: {motivo} O rótulo vale só para o código que o "
             "proprietário revisou; para seguir, ele revisa e põe de novo."})
