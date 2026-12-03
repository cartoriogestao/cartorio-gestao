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


def pr(n, ramo=None, *, rascunho=False, autor=DONO, rotulos=(), outro_repo=False, base="main"):
    return {"number": n, "created_at": f"2026-12-02T10:{n:02d}:00Z", "draft": rascunho,
            "title": f"PR {n}", "user": {"login": autor},
            "head": {"ref": ramo or f"feat/{n}", "sha": f"{n:040d}",
                     "repo": {"full_name": "outra/coisa" if outro_repo else REPO}},
            "labels": [{"name": r} for r in rotulos], "node_id": f"N{n}", "base": {"ref": base}}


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

    def __init__(self, prs, *, erro_graphql=False):
        self.prs, self.pedidos, self.erro_graphql = prs, [], erro_graphql

    def pedir(self, metodo, caminho, corpo=None):
        self.pedidos.append((metodo, caminho, corpo))
        if metodo == "GET" and caminho.startswith("/pulls?"):
            return self.prs
        if metodo == "GET" and caminho == "/pulls/900":
            return {"number": 900, "state": "open", "head": {"ref": "bloco-20261203"}, "labels": []}
        if caminho == "/pulls" and metodo == "POST":
            return {"number": 900, "node_id": "BLOCO"}
        if "graphql" in caminho and self.erro_graphql:
            return {"errors": [{"message": "recusado"}]}
        return {}


def test_o_bloco_tira_do_rascunho_e_do_nao_mesclar_quem_entrou(monkeypatch):
    prs = [pr(1, rascunho=True), pr(2, rotulos=["nao-mesclar"], base="feat/1"), pr(3, rascunho=True),
           pr(4), pr(5, "bloco-20261202"), pr(6, "bloco-i-20261202")]
    gh = GhFalso(prs)
    monkeypatch.setattr(B, "git", lambda *a, **k: None)
    fora = B.Candidato(3, "3", "x", "feat/3", rascunho=True, no="N3")
    monkeypatch.setattr(B, "montar", lambda cands, ramo, *_: (
        [c for c in cands if c.numero != 3], [(fora, "conflita com o que já está no bloco em a.txt")], False))
    resumo = B.executar(gh, DONO, hoje=B.datetime(2026, 12, 3, 20, tzinfo=B.BRASILIA), sem={4})
    assert resumo["pr"] == 900 and resumo["dentro"] == [1, 2]       # o 4 saiu por --sem
    pronto = [c for m, c_, c in gh.pedidos if c and "markPullRequestReadyForReview" in str(c.get("query", ""))]
    assert [p["variables"]["id"] for p in pronto] == ["N1"]          # o 3 ficou fora: segue rascunho
    assert ("DELETE", "/issues/2/labels/nao-mesclar", None) in gh.pedidos
    assert not any(m == "DELETE" and "/issues/1/" in c for m, c, _ in gh.pedidos)
    # O PR empilhado passa a ter base main, para fechar como mesclado.
    assert ("PATCH", "/pulls/2", {"base": "main"}) in gh.pedidos
    assert not any(m == "PATCH" and c == "/pulls/1" for m, c, _ in gh.pedidos)
    # Quem mescla é a fila (revisão do 07, D1): nada de auto-merge do GitHub.
    assert not any(c and "enablePullRequestAutoMerge" in str(c.get("query", "")) for _, _, c in gh.pedidos)
    assert ("POST", "/actions/workflows/suite.yml/dispatches",
            {"ref": "main", "inputs": {"pr": "900"}}) in gh.pedidos
    # O bloco velho automático sai só depois do PR novo aberto e conferido (E1); o manual fica.
    caminhos = [(m, c) for m, c, _ in gh.pedidos]
    assert caminhos.index(("PATCH", "/pulls/5")) > caminhos.index(("GET", "/pulls/900"))
    assert ("PATCH", "/pulls/6") not in caminhos


def test_erro_do_graphql_derruba_a_rodada(monkeypatch):
    """Revisão do 07, E1: a API responde 200 com `errors`; não pode passar calado."""
    import pytest
    gh = GhFalso([pr(1, rascunho=True)], erro_graphql=True)
    monkeypatch.setattr(B, "git", lambda *a, **k: None)
    monkeypatch.setattr(B, "montar", lambda cands, ramo, *_: (cands, [], False))
    with pytest.raises(RuntimeError, match="GraphQL"):
        B.executar(gh, DONO, hoje=B.datetime(2026, 12, 3, 20, tzinfo=B.BRASILIA))


import rotulo_revisado as R  # noqa: E402


def ev(evento, quando, rotulo=None):
    e = {"event": evento, "created_at": quando}
    if rotulo:
        e["label"] = {"name": rotulo}
    return e


def test_o_momento_do_rotulo_e_o_push_forcado():
    eventos = [ev("labeled", "2026-12-03T10:00:00Z", "ci-revisado"), ev("labeled", "2026-12-03T10:05:00Z", "x"),
               ev("head_ref_force_pushed", "2026-12-03T09:00:00Z")]
    posto, forcado = R.momento_do_rotulo(eventos)
    assert posto.hour == 10 and forcado is False
    eventos.append(ev("head_ref_force_pushed", "2026-12-03T11:00:00Z"))
    assert R.momento_do_rotulo(eventos)[1] is True
    assert R.momento_do_rotulo([]) == (None, False)


def test_commits_depois_do_rotulo_com_folga_e_lista_cortada():
    posto = R._quando("2026-12-03T10:00:00Z")
    commits = [{"oid": "a", "committedDate": "2026-12-03T09:59:00Z"},
               {"oid": "b", "committedDate": "2026-12-03T10:01:00Z"},     # dentro da folga
               {"oid": "c", "committedDate": "2026-12-03T10:30:00Z"}]
    assert R.depois_do_rotulo(commits, posto) == ["c"]
    todos_depois = [{"oid": str(i), "committedDate": "2026-12-03T11:00:00Z"} for i in range(R.ULTIMOS)]
    assert R.depois_do_rotulo(todos_depois, posto) is None


class GhRotulo:
    repo = REPO

    def __init__(self, eventos, commits, arquivos):
        self.eventos, self.commits, self.arquivos, self.pedidos = eventos, commits, arquivos, []

    def pedir(self, metodo, caminho, corpo=None):
        self.pedidos.append((metodo, caminho))
        if "/events" in caminho:
            return self.eventos
        if "graphql" in caminho:
            return {"data": {"repository": {"pullRequest": {"commits": {"nodes": [
                {"commit": c} for c in self.commits]}}}}}
        if caminho.startswith("/commits/"):
            return {"files": [{"filename": f} for f in self.arquivos[caminho.rsplit("/", 1)[1]]]}
        return {}


def test_o_rotulo_vale_ate_entrar_commit_de_ci_depois_dele():
    """Revisão do 07, A1/A2: o «ci-revisado» vale para o código que o proprietário viu."""
    rotulo = [ev("labeled", "2026-12-03T10:00:00Z", "ci-revisado")]
    antes = {"oid": "a", "committedDate": "2026-12-03T09:00:00Z"}
    codigo = {"oid": "b", "committedDate": "2026-12-03T11:00:00Z"}
    ci = {"oid": "c", "committedDate": "2026-12-03T12:00:00Z"}
    arquivos = {"a": ["ci/bloco.py"], "b": ["civil.py"], "c": ["requirements.txt"]}
    assert R.em_dia(GhRotulo(rotulo, [antes, codigo], arquivos), 7) is True
    assert R.em_dia(GhRotulo(rotulo, [antes, codigo, ci], arquivos), 7) is False
    assert R.em_dia(GhRotulo([], [antes], arquivos), 7) is False                  # sem o evento
    forcado = rotulo + [ev("head_ref_force_pushed", "2026-12-03T10:30:00Z")]
    assert R.em_dia(GhRotulo(forcado, [antes], arquivos), 7) is False


def test_o_bloco_deixa_fora_o_pr_de_ci_com_rotulo_vencido(tmp_path, monkeypatch):
    origem = tmp_path / "o.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origem))
    trab = tmp_path / "t"
    _git(tmp_path, "clone", "-q", str(origem), str(trab))
    for k, v in (("user.name", "t"), ("user.email", "t@t")):
        _git(trab, "config", k, v)
    (trab / "a.txt").write_text("a\n")
    _git(trab, "add", "."); _git(trab, "commit", "-qm", "base"); _git(trab, "push", "-q", "origin", "main")
    _git(trab, "checkout", "-q", "-b", "ci", "origin/main")
    (trab / "requirements.txt").write_text("x\n")
    _git(trab, "add", "."); _git(trab, "commit", "-qm", "ci"); _git(trab, "push", "-q", "origin", "ci")
    h = _git(trab, "rev-parse", "HEAD")
    monkeypatch.chdir(trab)
    c = B.Candidato(9, "9", h, "ci", rotulos={"ci-revisado"})
    dentro, fora, revisado = B.montar([c], "bloco-20261203", lambda n: False)
    assert dentro == [] and "venceu" in fora[0][1] and revisado is False


def test_o_bloco_de_outro_dia_sai_e_o_de_hoje_e_o_manual_ficam():
    """Revisão do 07, B2: o bloco montado à mão (outro nome) não é fechado."""
    prs = [pr(7, "bloco-20261201"), pr(8, "bloco-20261202"), pr(9), pr(10, "bloco-i-20261202"),
           pr(11, "bloco-20261201-workflow")]
    assert B.blocos_velhos(prs, "bloco-20261202") == [7]


def test_sensivel_cobre_a_ci_inteira_e_o_anti_vazamento():
    """Revisão do 07, A3: além das do rodar.sh, tudo o que decide o que entra na main."""
    for a in ("requirements.txt", "ci/suite/rodar.sh", ".github/workflows/suite.yml", "ci/fila.py",
              "ci/bloco.py", "ci/anti_vazamento.py", ".gitleaks.toml", ".gitattributes",
              "tests/test_anti_vazamento.py", "tests/fixtures/anti_vazamento/x.txt"):
        assert B.sensivel(a), a
    for a in ("requirements_doc.md", "civil.py", "tests/test_ci_fila.py", "cidade.py"):
        assert not B.sensivel(a), a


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
    (trab / "ci").mkdir()
    (trab / "ci" / "regra.txt").write_text("regra\n")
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
    h6 = ramo("seis", ".github/workflows/w.yml", "z\n")  # workflow com rótulo: entra (a conta empurra)
    _git(trab, "checkout", "-q", "-b", "sete", "origin/main")  # tira um arquivo da CI por renome
    (trab / "docs").mkdir()
    _git(trab, "mv", "ci/regra.txt", "docs/regra.txt")
    _git(trab, "commit", "-qm", "sete"); _git(trab, "push", "-q", "origin", "sete")
    h7 = _git(trab, "rev-parse", "HEAD")
    _git(trab, "fetch", "-q", "origin")
    cands = [B.Candidato(1, "1", h1, "um"), B.Candidato(2, "2", h2, "dois"),
             B.Candidato(3, "3", h3, "tres"), B.Candidato(4, "4", h4, "quatro"),
             B.Candidato(5, "5", h5, "cinco", rotulos={"ci-revisado"}),
             B.Candidato(6, "6", h6, "seis", rotulos={"ci-revisado"}),
             B.Candidato(7, "7", h7, "sete")]
    monkeypatch.chdir(trab)
    dentro, fora, revisado = B.montar(cands, "bloco-20261202")
    assert [c.numero for c in dentro] == [1, 2, 5, 6]
    motivos = {c.numero: m for c, m in fora}
    assert set(motivos) == {3, 4, 7}
    assert "conflita" in motivos[3] and "a.txt" in motivos[3]
    assert "ci-revisado" in motivos[4]
    assert "ci-revisado" in motivos[7]       # o renome conta a origem, que é da CI
    assert revisado is True
    # Merge commit de cada um: os heads dos PRs ficam dentro do bloco, e o bloco
    # ficou limpo depois do conflito abortado.
    for h in (h1, h2, h5, h6):
        subprocess.run(["git", "merge-base", "--is-ancestor", h, "HEAD"], cwd=trab, check=True)
    assert _git(trab, "status", "--porcelain") == ""
    assert len(_git(trab, "rev-list", "--merges", "origin/main..HEAD").split()) == 4
