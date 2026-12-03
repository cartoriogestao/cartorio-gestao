"""O bloco do dia (ci/bloco.py): quem entra, e a junção num repositório de verdade."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "ci"))

import bloco as B  # noqa: E402

REPO = "dono-exemplo/repo"
DONO = "dono-exemplo"
HOJE = B.datetime(2026, 12, 3, 20, tzinfo=B.BRASILIA)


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
           pr(6, outro_repo=True), pr(7, "bloco-20261201"), pr(8, "bloco-i-20261202")]
    cands = B.candidatos(prs, REPO, DONO)
    assert [c.numero for c in cands] == [1, 2, 3, 5]
    assert {c.numero for c in cands if c.rascunho} == {2}
    assert {c.numero for c in cands if "nao-mesclar" in c.rotulos} == {5}
    assert next(c for c in cands if c.numero == 2).no == "N2"


def test_o_de_baixo_da_pilha_vem_antes_do_empilhado():
    cands = [B.Candidato(1, "1", "h1", "b", base="a"), B.Candidato(2, "2", "h2", "c", base="b"),
             B.Candidato(3, "3", "h3", "a"), B.Candidato(4, "4", "h4", "d")]
    assert [c.numero for c in B.ordenar(cands)] == [3, 1, 2, 4]
    # Ciclo (não deveria existir) não trava.
    ciclo = [B.Candidato(1, "1", "h1", "x", base="y"), B.Candidato(2, "2", "h2", "y", base="x")]
    assert sorted(c.numero for c in B.ordenar(ciclo)) == [1, 2]


class GhFalso:
    repo = REPO

    def __init__(self, prs, *, erro_graphql=False):
        self.prs, self.pedidos, self.erro_graphql = prs, [], erro_graphql

    def pedir(self, metodo, caminho, corpo=None):
        self.pedidos.append((metodo, caminho, corpo))
        if metodo == "GET" and caminho.startswith("/pulls?"):
            return self.prs if caminho.endswith("page=1") else []
        if metodo == "GET" and caminho == "/pulls/900":
            return {"number": 900, "state": "open", "head": {"ref": "bloco-20261203"}, "labels": []}
        if caminho == "/pulls" and metodo == "POST":
            return {"number": 900, "node_id": "BLOCO"}
        if "graphql" in caminho and self.erro_graphql:
            return {"errors": [{"message": "recusado"}]}
        return {}


def _sem_git(monkeypatch):
    monkeypatch.setattr(B, "git", lambda *a, **k: SimpleNamespace(returncode=0, stdout=""))


def test_o_bloco_tira_do_rascunho_e_do_nao_mesclar_quem_entrou(monkeypatch):
    prs = [pr(1, rascunho=True), pr(2, rotulos=["nao-mesclar"], base="feat/1"), pr(3, rascunho=True),
           pr(4), pr(5, "bloco-20261202"), pr(6, "bloco-i-20261202"), pr(7)]
    gh = GhFalso(prs)
    _sem_git(monkeypatch)
    fora = B.Candidato(3, "3", "x", "feat/3", rascunho=True, no="N3")
    na_main = B.Candidato(7, "7", "y", "feat/7")
    vistos = {}

    def montar(cands, ramo, sem):
        vistos["sem"] = sem
        return ([c for c in cands if c.numero not in (3, 4, 7)],
                [(fora, "conflita com o que já está no bloco em a.txt"), (na_main, B.FORA_NA_MAIN)])

    monkeypatch.setattr(B, "montar", montar)
    resumo = B.executar(gh, DONO, hoje=HOJE, sem={4})
    assert vistos["sem"] == {4}
    assert resumo["pr"] == 900 and resumo["dentro"] == [1, 2]
    pronto = [c for m, c_, c in gh.pedidos if c and "markPullRequestReadyForReview" in str(c.get("query", ""))]
    assert [p["variables"]["id"] for p in pronto] == ["N1"]          # o 3 ficou fora: segue rascunho
    assert ("DELETE", "/issues/2/labels/nao-mesclar", None) in gh.pedidos
    assert not any(m == "DELETE" and "/issues/1/" in c for m, c, _ in gh.pedidos)
    # O empilhado NÃO muda de base antes de o bloco entrar (revisão do 07, S3).
    assert not any(m == "PATCH" and c in ("/pulls/1", "/pulls/2") for m, c, _ in gh.pedidos)
    # O conflito ganha o rótulo; o que já está na main fecha.
    assert ("POST", "/issues/3/labels", {"labels": ["conflito"]}) in gh.pedidos
    assert ("PATCH", "/pulls/7", {"state": "closed"}) in gh.pedidos
    # Nada de rótulo de CI no bloco, nem de auto-merge do GitHub (D1).
    assert not any("ci-revisado" in str(c) for _, _, c in gh.pedidos)
    assert not any(c and "enablePullRequestAutoMerge" in str(c.get("query", "")) for _, _, c in gh.pedidos)
    assert ("POST", "/actions/workflows/suite.yml/dispatches",
            {"ref": "main", "inputs": {"pr": "900"}}) in gh.pedidos
    # O bloco velho automático sai só depois do PR novo aberto e conferido (E1); o manual fica.
    caminhos = [(m, c) for m, c, _ in gh.pedidos]
    assert caminhos.index(("PATCH", "/pulls/5")) > caminhos.index(("GET", "/pulls/900"))
    assert ("PATCH", "/pulls/6") not in caminhos


def test_a_remontagem_tira_o_nao_mesclar_que_a_fila_pos_no_bloco(monkeypatch):
    gh = GhFalso([pr(1), pr(900, "bloco-20261203")])
    original = gh.pedir

    def pedir(metodo, caminho, corpo=None):
        if metodo == "GET" and caminho == "/pulls/900":
            gh.pedidos.append((metodo, caminho, corpo))
            return {"number": 900, "state": "open", "head": {"ref": "bloco-20261203"},
                    "labels": [{"name": "nao-mesclar"}]}
        return original(metodo, caminho, corpo)

    gh.pedir = pedir
    _sem_git(monkeypatch)
    monkeypatch.setattr(B, "montar", lambda cands, ramo, sem: ([c for c in cands if c.numero == 1], []))
    B.executar(gh, DONO, hoje=HOJE)
    assert ("DELETE", "/issues/900/labels/nao-mesclar", None) in gh.pedidos


def test_bloco_vazio_fecha_o_pr_do_dia_e_nao_empurra(monkeypatch):
    """Revisão do 07, «depois», 2: o --sem que esvazia o bloco não deixa o PR aberto."""
    gh = GhFalso([pr(1), pr(900, "bloco-20261203")])
    chamadas = []
    monkeypatch.setattr(B, "git", lambda *a, **k: chamadas.append(a) or SimpleNamespace(returncode=0, stdout=""))
    monkeypatch.setattr(B, "montar", lambda cands, ramo, sem: ([], [(cands[0], B.FORA_SEM)]))
    B.executar(gh, DONO, hoje=HOJE, sem={1})
    assert ("PATCH", "/pulls/900", {"state": "closed"}) in gh.pedidos
    assert not any(a[0] == "push" for a in chamadas)
    assert not any("dispatches" in c for _, c, _ in gh.pedidos)


def test_erro_do_graphql_derruba_a_rodada(monkeypatch):
    """Revisão do 07, E1: a API responde 200 com `errors`; não pode passar calado."""
    gh = GhFalso([pr(1, rascunho=True)], erro_graphql=True)
    _sem_git(monkeypatch)
    monkeypatch.setattr(B, "montar", lambda cands, ramo, sem: (cands, []))
    with pytest.raises(RuntimeError, match="GraphQL"):
        B.executar(gh, DONO, hoje=HOJE)


def test_a_lista_de_prs_vem_por_pagina():
    class Paginas:
        def pedir(self, metodo, caminho, corpo=None):
            pagina = int(caminho.rsplit("=", 1)[1])
            return [pr(i) for i in range(100)] if pagina <= 2 else [pr(1)]
    assert len(B.listar_prs(Paginas())) == 201


def test_o_bloco_de_outro_dia_sai_e_o_de_hoje_e_o_manual_ficam():
    """Revisão do 07, B2: o bloco montado à mão (outro nome) não é fechado."""
    prs = [pr(7, "bloco-20261201"), pr(8, "bloco-20261202"), pr(9), pr(10, "bloco-i-20261202"),
           pr(11, "bloco-20261201-workflow")]
    assert B.blocos_velhos(prs, "bloco-20261202", REPO, DONO) == [7]
    # Bloco de fork ou de outra conta não é da casa.
    assert B.blocos_velhos([pr(12, "bloco-20261201", outro_repo=True), pr(13, "bloco-20261201", autor="x"),
                            pr(14, "bloco-٢٠٢٦١٢٠١")], "bloco-20261202", REPO, DONO) == []


def test_sensivel_cobre_a_ci_inteira_e_o_anti_vazamento():
    """Revisão do 07, A3: além das do rodar.sh, tudo o que decide o que entra na main."""
    for a in ("requirements.txt", "ci/suite/rodar.sh", ".github/workflows/suite.yml", "ci/fila.py",
              "ci/bloco.py", "ci/bloco_mac.sh", "ci/anti_vazamento.py", ".gitleaks.toml", ".gitattributes",
              ".lfsconfig", ".gitmodules", "docs/.gitattributes", "a/b/.gitmodules",
              "tests/test_anti_vazamento.py",
              "tests/test_anti_vazamento_commits.py", "tests/fixtures/anti_vazamento/x.txt"):
        assert B.sensivel(a), a
    for a in ("requirements_doc.md", "civil.py", "tests/test_ci_fila.py", "cidade.py", "docs/gitattributes.md"):
        assert not B.sensivel(a), a
    assert B.algum_sensivel(None) is True           # lista que não veio inteira


def test_a_suite_nao_monta_imagem_nova_no_bloco_automatico():
    """Revisão do 07, S2: o `ci-revisado` só vale no bloco montado à mão."""
    texto = (RAIZ / ".github" / "workflows" / "suite.yml").read_text(encoding="utf-8")
    assert "re.fullmatch(r'bloco-[0-9]{8}', ramo)" in texto
    assert 'print(f"revisado={str(rotulo and not automatico).lower()}")' in texto
    assert "pull_request_target:" not in texto
    assert "pull_request_target:" not in (RAIZ / ".github" / "workflows" / "fila.yml").read_text(encoding="utf-8")


# ------------------------------------------------------------ num repositório de verdade


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    origem = tmp_path / "origem.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origem))
    trab = tmp_path / "trab"
    _git(tmp_path, "clone", "-q", str(origem), str(trab))
    for k, v in (("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false")):
        _git(trab, "config", k, v)
    (trab / "a.txt").write_text("base\n")
    (trab / "ci").mkdir()
    (trab / "ci" / "regra.txt").write_text("regra\n")
    _git(trab, "add", "."); _git(trab, "commit", "-qm", "base"); _git(trab, "push", "-q", "origin", "main")
    monkeypatch.chdir(trab)

    def ramo(nome, arquivo, texto, de="origin/main"):
        _git(trab, "checkout", "-q", "-B", nome, de)
        caminho = trab / arquivo
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text(texto)
        _git(trab, "add", "."); _git(trab, "commit", "-qm", nome); _git(trab, "push", "-q", "origin", nome)
        return _git(trab, "rev-parse", "HEAD")

    return SimpleNamespace(trab=trab, ramo=ramo)


def test_junta_por_merge_commit_e_deixa_fora_o_conflito_e_toda_a_ci(repo):
    """Revisão do 07, S1: CI não entra no bloco automático, nem com o `ci-revisado`."""
    trab = repo.trab
    h1 = repo.ramo("um", "b.txt", "um\n")
    h2 = repo.ramo("dois", "a.txt", "dois\n")
    h3 = repo.ramo("tres", "a.txt", "tres\n")               # conflita com o dois
    h4 = repo.ramo("quatro", "requirements.txt", "x\n")     # dependência
    h5 = repo.ramo("cinco", "ci/suite/x.sh", "y\n")         # CI, com rótulo
    h6 = repo.ramo("seis", ".github/workflows/w.yml", "z\n")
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
    dentro, fora = B.montar(cands, "bloco-20261202")
    assert [c.numero for c in dentro] == [1, 2]
    motivos = {c.numero: m for c, m in fora}
    assert set(motivos) == {3, 4, 5, 6, 7}
    assert "conflita" in motivos[3] and "a.txt" in motivos[3]
    for n in (4, 5, 6, 7):                     # o 7: o renome conta a origem, que é da CI
        assert motivos[n] == B.FORA_CI, n
    for h in (h1, h2):
        subprocess.run(["git", "merge-base", "--is-ancestor", h, "HEAD"], cwd=trab, check=True)
    assert _git(trab, "status", "--porcelain") == ""
    assert len(_git(trab, "rev-list", "--merges", "origin/main..HEAD").split()) == 2


def test_o_empilhado_so_entra_com_o_de_baixo(repo):
    """Revisão do 07, S3: o empilhado traria os commits do de baixo."""
    trab = repo.trab
    ha = repo.ramo("a", "requirements.txt", "x\n")            # o de baixo toca na CI: fora
    hb = repo.ramo("b", "b.txt", "b\n", de="a")                # empilhado sobre a
    hc = repo.ramo("c", "c.txt", "c\n")                        # o de baixo, comum
    hd = repo.ramo("d", "d.txt", "d\n", de="c")                # empilhado sobre c
    he = repo.ramo("e", "e.txt", "e\n", de="c")                # sobre um ramo sem PR
    _git(trab, "fetch", "-q", "origin")
    # O empilhado é mais antigo que o de baixo: mesmo assim o de baixo entra primeiro.
    cands = [B.Candidato(2, "1", hb, "b", base="a"), B.Candidato(4, "2", hd, "d", base="c"),
             B.Candidato(1, "3", ha, "a"), B.Candidato(3, "4", hc, "c"),
             B.Candidato(5, "5", he, "e", base="sem-pr")]
    dentro, fora = B.montar(cands, "bloco-20261203")
    assert [c.numero for c in dentro] == [3, 4]
    motivos = {c.numero: m for c, m in fora}
    assert motivos[1] == B.FORA_CI
    assert "empilhado sobre #1" in motivos[2]
    assert "sem-pr" in motivos[5]
    assert not (trab / "requirements.txt").exists()
    # O --sem tira o de baixo e, em cascata, o empilhado.
    dentro, fora = B.montar(cands, "bloco-20261203", sem={3})
    motivos = {c.numero: m for c, m in fora}
    assert dentro == [] and motivos[3] == B.FORA_SEM and "empilhado sobre #3" in motivos[4]


def test_o_que_ja_esta_na_main_nao_entra(repo):
    trab = repo.trab
    h = repo.ramo("velho", "v.txt", "v\n")
    _git(trab, "push", "-q", "origin", "velho:main")
    _git(trab, "fetch", "-q", "origin")
    dentro, fora = B.montar([B.Candidato(1, "1", h, "velho")], "bloco-20261203")
    assert dentro == [] and fora[0][1] == B.FORA_NA_MAIN


def test_o_empilhado_passa_a_base_main_so_quando_o_de_baixo_ja_esta_na_main(repo):
    trab = repo.trab
    repo.ramo("baixo", "x.txt", "x\n")
    hb = repo.ramo("cima", "y.txt", "y\n", de="baixo")
    _git(trab, "fetch", "-q", "origin")
    gh = GhFalso([])
    c = B.Candidato(2, "2", hb, "cima", base="baixo")
    B.soltar_de_ramo_ja_mesclado(gh, [c], ensaio=False)
    assert c.base == "baixo" and gh.pedidos == []                  # o de baixo ainda não entrou
    _git(trab, "push", "-q", "origin", "baixo:main")
    _git(trab, "fetch", "-q", "origin")
    B.soltar_de_ramo_ja_mesclado(gh, [c], ensaio=False)
    assert c.base == "main" and ("PATCH", "/pulls/2", {"base": "main"}) in gh.pedidos


def test_so_roda_numa_copia_em_origin_main_com_o_script_da_main(repo, tmp_path):
    """Revisão do 07, S4: nem a cópia das sessões, nem um bloco.py de outro ramo."""
    trab = repo.trab
    for nome in B.CONFIAVEIS:
        (trab / "ci" / nome).write_text(f"# {nome}\n")
    _git(trab, "checkout", "-q", "main")
    _git(trab, "add", "."); _git(trab, "commit", "-qm", "scripts"); _git(trab, "push", "-q", "origin", "main")
    _git(trab, "fetch", "-q", "origin")
    _git(trab, "checkout", "-q", "--detach", "origin/main")
    pasta = tmp_path / "confiavel"
    pasta.mkdir()
    for nome in B.CONFIAVEIS:
        (pasta / nome).write_bytes((trab / "ci" / nome).read_bytes())
    assert B.conferir_a_copia(str(pasta)) is None
    (pasta / "fila.py").write_text("# outro\n")
    assert "ci/fila.py" in B.conferir_a_copia(str(pasta))
    (pasta / "fila.py").write_bytes((trab / "ci" / "fila.py").read_bytes())
    (trab / "solto.txt").write_text("x\n")
    assert "solto" in B.conferir_a_copia(str(pasta))
    (trab / "solto.txt").unlink()
    repo.ramo("outro", "o.txt", "o\n")
    assert "origin/main" in B.conferir_a_copia(str(pasta))


def test_o_git_da_rodada_nao_le_a_configuracao_global_nem_roda_hook(tmp_path, monkeypatch):
    monkeypatch.setattr(B, "AMBIENTE", None)
    B.configurar_git("dono-exemplo", "token-de-teste")
    amb = B.AMBIENTE
    monkeypatch.setattr(B, "AMBIENTE", None)
    assert amb["GIT_CONFIG_GLOBAL"] == B.os.devnull and amb["GIT_CONFIG_NOSYSTEM"] == "1"
    chaves = {amb[f"GIT_CONFIG_KEY_{i}"]: amb[f"GIT_CONFIG_VALUE_{i}"]
              for i in range(int(amb["GIT_CONFIG_COUNT"]))}
    assert chaves["core.hooksPath"] == B.os.devnull
    assert chaves["user.email"] == "dono-exemplo@users.noreply.github.com"
    assert "token-de-teste" not in chaves["http.https://github.com/.extraheader"]   # vai em base64
    _git(tmp_path, "init", "-q", "r")
    r = subprocess.run(["git", "config", "--get", "core.hooksPath"], cwd=tmp_path / "r", env=amb,
                       capture_output=True, text=True)
    assert r.stdout.strip() == B.os.devnull


def test_o_lancador_le_os_scripts_da_main_e_roda_isolado():
    texto = (RAIZ / "ci" / "bloco_mac.sh").read_text(encoding="utf-8")
    assert 'g show "origin/main:ci/$f"' in texto
    assert '-I -B "$CONFIAVEL/bloco.py"' in texto
    assert "checkout -q -f --detach origin/main" in texto


def _lancar(casa, clone, **extra):
    amb = {"HOME": str(casa), "PATH": "/usr/bin:/bin", "CG_BLOCO_CLONE": str(clone),
           "GIT_DIR": str(casa / "cartorio-gestao-src" / ".git"), **extra}
    return subprocess.run(["bash", str(RAIZ / "ci" / "bloco_mac.sh"), "--ensaio"], capture_output=True,
                          text=True, env=amb, cwd=casa)


def test_o_lancador_nao_mexe_em_pasta_que_nao_criou(tmp_path):
    """Revisão 668c do 07, T1: symlink, maiúsculas, caminho relativo, // e /./
    apontando para o checkout das sessões, ou uma pasta qualquer, são recusados antes
    de qualquer checkout, clean ou reset — e o trabalho não commitado fica."""
    casa = tmp_path / "casa"
    sessoes = casa / "cartorio-gestao-src"
    sessoes.mkdir(parents=True)
    _git(sessoes, "init", "-q")
    _git(sessoes, "remote", "add", "origin", "https://github.com/cartoriogestao/cartorio-gestao.git")
    (sessoes / "trabalho.txt").write_text("não commitado\n")
    (casa / "atalho").symlink_to(sessoes)
    outro = casa / "outro"
    outro.mkdir()
    _git(outro, "init", "-q")
    _git(outro, "remote", "add", "origin", "https://github.com/cartoriogestao/cartorio-gestao.git")
    marcado_errado = casa / "marcado"
    marcado_errado.mkdir()
    _git(marcado_errado, "init", "-q")
    _git(marcado_errado, "config", "cartorio.bloco", "1")
    _git(marcado_errado, "remote", "add", "origin", "https://github.com/outra/coisa.git")
    _git(sessoes, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
         "commit", "-q", "--allow-empty", "-m", "x")
    worktree = casa / "wt"                       # worktree das sessões, mesmo marcada
    _git(sessoes, "worktree", "add", "-q", str(worktree))
    _git(sessoes, "config", "cartorio.bloco", "1")
    for clone in (sessoes, casa / "atalho", casa / "CARTORIO-GESTAO-SRC", f"{casa}//cartorio-gestao-src",
                  f"{casa}/./cartorio-gestao-src", "cartorio-gestao-src", sessoes / "sub",
                  outro, marcado_errado, worktree):
        r = _lancar(casa, clone)
        assert r.returncode == 2 and "recusado" in r.stderr, (clone, r.returncode, r.stderr)
        assert (sessoes / "trabalho.txt").read_text() == "não commitado\n", clone
