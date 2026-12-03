"""O bloco do dia (ci/bloco.py): quem entra, e a junção num repositório de verdade."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "ci"))

import bloco as B  # noqa: E402

REPO = "dono-exemplo/repo"
DONO = "dono-exemplo"


def pr(n, ramo=None, *, rascunho=False, autor=DONO, rotulos=(), outro_repo=False):
    return {"number": n, "created_at": f"2026-12-02T10:{n:02d}:00Z", "draft": rascunho,
            "title": f"PR {n}", "user": {"login": autor},
            "head": {"ref": ramo or f"feat/{n}", "sha": f"{n:040d}",
                     "repo": {"full_name": "outra/coisa" if outro_repo else REPO}},
            "labels": [{"name": r} for r in rotulos], "node_id": f"N{n}"}


def test_entra_todo_pr_da_conta_inclusive_rascunho_e_nao_mesclar():
    """02/12/2026: «a suíte única precisa tirar tudo do rascunho e do nao mesclar
    e colocar tudo na suíte». Fica fora só PR de outra conta, de fork e o bloco."""
    prs = [pr(3), pr(1), pr(2, rascunho=True), pr(4, autor="outra"), pr(5, rotulos=["nao-mesclar"]),
           pr(6, outro_repo=True), pr(7, "bloco-20261201")]
    cands = B.candidatos(prs, REPO, DONO)
    assert [c.numero for c in cands] == [1, 2, 3, 5]
    assert {c.numero for c in cands if c.rascunho} == {2}
    assert {c.numero for c in cands if "nao-mesclar" in c.rotulos} == {5}
    assert next(c for c in cands if c.numero == 2).no == "N2"


class GhFalso:
    repo = REPO

    def __init__(self, prs):
        self.prs, self.pedidos = prs, []

    def pedir(self, metodo, caminho, corpo=None):
        self.pedidos.append((metodo, caminho, corpo))
        if metodo == "GET":
            return self.prs
        if caminho == "/pulls" and metodo == "POST":
            return {"number": 900, "node_id": "BLOCO"}
        return {}


def test_o_bloco_tira_do_rascunho_e_do_nao_mesclar_quem_entrou(monkeypatch):
    prs = [pr(1, rascunho=True), pr(2, rotulos=["nao-mesclar"]), pr(3, rascunho=True)]
    gh = GhFalso(prs)
    monkeypatch.setattr(B, "git", lambda *a, **k: None)
    fora = B.Candidato(3, "3", "x", "feat/3", rascunho=True, no="N3")
    monkeypatch.setattr(B, "montar", lambda cands, ramo: (
        [c for c in cands if c.numero != 3], [(fora, "conflita com o que já está no bloco em a.txt")], False))
    resumo = B.executar(gh, DONO, hoje=B.datetime(2026, 12, 3, 20, tzinfo=B.BRASILIA))
    assert resumo["pr"] == 900 and resumo["dentro"] == [1, 2]
    pronto = [c for m, c_, c in gh.pedidos if c and "markPullRequestReadyForReview" in str(c.get("query", ""))]
    assert [p["variables"]["id"] for p in pronto] == ["N1"]          # o 3 ficou fora: segue rascunho
    assert ("DELETE", "/issues/2/labels/nao-mesclar", None) in gh.pedidos
    assert not any(m == "DELETE" and "/issues/1/" in c for m, c, _ in gh.pedidos)
    automerge = [c for m, c_, c in gh.pedidos if c and "enablePullRequestAutoMerge" in str(c.get("query", ""))]
    assert automerge and automerge[0]["variables"]["id"] == "BLOCO"
    assert ("POST", "/actions/workflows/suite.yml/dispatches",
            {"ref": "main", "inputs": {"pr": "900"}}) in gh.pedidos


def test_o_bloco_de_outro_dia_sai_e_o_de_hoje_fica():
    prs = [pr(7, "bloco-20261201"), pr(8, "bloco-20261202"), pr(9)]
    assert B.blocos_velhos(prs, "bloco-20261202") == [7]


def test_sensivel_e_o_mesmo_do_rodar_sh():
    assert B.sensivel("requirements.txt") and B.sensivel("ci/suite/rodar.sh")
    assert B.sensivel(".github/workflows/suite.yml")
    assert not B.sensivel("ci/fila.py") and not B.sensivel("requirements_doc.md")


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def test_junta_por_merge_commit_e_deixa_fora_o_conflito_e_a_ci_sem_revisao(tmp_path, monkeypatch):
    origem = tmp_path / "origem.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origem))
    trab = tmp_path / "trab"
    _git(tmp_path, "clone", "-q", str(origem), str(trab))
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        _git(trab, "config", k, v)
    (trab / "a.txt").write_text("base\n")
    _git(trab, "add", "."); _git(trab, "commit", "-qm", "base"); _git(trab, "push", "-q", "origin", "main")

    def ramo(nome, arquivo, texto):
        _git(trab, "checkout", "-q", "-b", nome, "origin/main")
        caminho = trab / arquivo
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto)
        _git(trab, "add", "."); _git(trab, "commit", "-qm", nome); _git(trab, "push", "-q", "origin", nome)
        return _git(trab, "rev-parse", "HEAD")

    h1 = ramo("um", "b.txt", "um\n")
    h2 = ramo("dois", "a.txt", "dois\n")
    h3 = ramo("tres", "a.txt", "tres\n")               # conflita com o dois
    h4 = ramo("quatro", "requirements.txt", "x\n")     # CI sem rótulo
    h5 = ramo("cinco", "ci/suite/x.sh", "y\n")         # CI com rótulo
    h6 = ramo("seis", ".github/workflows/w.yml", "z\n")  # workflow: nunca no automático
    _git(trab, "fetch", "-q", "origin")
    cands = [B.Candidato(1, "1", h1, "um"), B.Candidato(2, "2", h2, "dois"),
             B.Candidato(3, "3", h3, "tres"), B.Candidato(4, "4", h4, "quatro"),
             B.Candidato(5, "5", h5, "cinco", rotulos={"ci-revisado"}),
             B.Candidato(6, "6", h6, "seis", rotulos={"ci-revisado"})]
    monkeypatch.chdir(trab)
    dentro, fora, revisado = B.montar(cands, "bloco-20261202")
    assert [c.numero for c in dentro] == [1, 2, 5]
    motivos = {c.numero: m for c, m in fora}
    assert set(motivos) == {3, 4, 6}
    assert "conflita" in motivos[3] and "a.txt" in motivos[3]
    assert "ci-revisado" in motivos[4] and "workflow" in motivos[6]
    assert revisado is True
    # Merge commit de cada um: os heads dos PRs ficam dentro do bloco, e o bloco
    # ficou limpo depois do conflito abortado.
    for h in (h1, h2, h5):
        subprocess.run(["git", "merge-base", "--is-ancestor", h, "HEAD"], cwd=trab, check=True)
    assert _git(trab, "status", "--porcelain") == ""
    assert len(_git(trab, "rev-list", "--merges", "origin/main..HEAD").split()) == 3
