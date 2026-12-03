# -*- coding: utf-8 -*-
"""Anti-vazamento COMMIT A COMMIT (T045): `ci/anti_vazamento_commits.py`.

So dados ficticios: o CPF e gerado aqui, com DV valido e fora da lista de
ficticios, e nunca fica gravado no repo; o termo da deny-list e um nome
inventado, posto numa deny-list em `tmp_path` ou na variavel de ambiente. Cada
teste monta um repositorio git temporario.
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from ci import anti_vazamento as AV
from ci import anti_vazamento_commits as AVC

RAIZ = Path(__file__).resolve().parent.parent
TERMO = "Zebulom Quaresmaficticio"          # termo ficticio da deny-list
CAMINHO_DISCRETO = "pasta_xyzzy/arquivo_plugh.md"


def _cpf_aleatorio_nao_ficticio() -> str:
    fict = AV.carregar_ficticios(RAIZ / AV.FICTICIOS)
    rnd = random.Random()
    while True:
        d = [rnd.randint(0, 9) for _ in range(9)]
        for corte in (9, 10):
            s = sum(d[i] * ((corte + 1) - i) for i in range(corte))
            d.append((s * 10) % 11 % 10)
        n = "".join(map(str, d))
        if n not in fict and AV.cpf_valido(n):
            return f"{n[:3]}.{n[3:6]}.{n[6:9]}-{n[9:]}"


class Repo:
    def __init__(self, raiz: Path):
        self.raiz = raiz
        raiz.mkdir(parents=True, exist_ok=True)
        self.env = {**os.environ,
                    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "Pessoa Teste", "GIT_AUTHOR_EMAIL": "teste@example.invalid",
                    "GIT_COMMITTER_NAME": "Pessoa Teste",
                    "GIT_COMMITTER_EMAIL": "teste@example.invalid"}
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str, env: dict | None = None, check: bool = True) -> str:
        r = subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=self.raiz,
                           capture_output=True, text=True, env={**self.env, **(env or {})})
        if check and r.returncode != 0:
            raise AssertionError(r.stderr)
        return r.stdout.strip()

    def escrever(self, caminho: str, texto: str) -> None:
        alvo = self.raiz / caminho
        alvo.parent.mkdir(parents=True, exist_ok=True)
        alvo.write_text(texto, encoding="utf-8")

    def commit(self, mensagem: str = "commit limpo", env: dict | None = None) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", mensagem, env=env)
        return self.git("rev-parse", "HEAD")


@pytest.fixture(autouse=True)
def _sem_denylist_do_ambiente(monkeypatch):
    monkeypatch.delenv(AV.ENV_DENYLIST, raising=False)


@pytest.fixture
def lista(tmp_path) -> Path:
    alvo = tmp_path / "denylist_ficticia.txt"
    alvo.write_text(f"# deny-list ficticia do teste\n{TERMO}\n", encoding="utf-8")
    return alvo


def _rodar(repo: Repo, base: str, lista: Path, capsys, *extra: str) -> tuple[int, str]:
    codigo = AVC.main(["--repo", str(repo.raiz), "--base", base,
                       "--denylist-local", str(lista), *extra])
    return codigo, capsys.readouterr().out


def _base(repo: Repo) -> str:
    repo.escrever("README.md", "projeto de teste\n")
    return repo.commit("base")


# ------------------------------------------------------------ casos

def test_intervalo_limpo_passa(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    repo.escrever("docs/nota.md", "texto comum, sem documento nenhum\n")
    repo.commit("acrescenta nota")
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 0, out
    assert "RESUMO: limpo" in out


def test_dado_posto_e_apagado_no_commit_seguinte_e_achado(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    cpf = _cpf_aleatorio_nao_ficticio()
    repo.escrever(CAMINHO_DISCRETO, f"cliente {TERMO}, documento {cpf}\n")
    sujo = repo.commit("acrescenta arquivo")
    (repo.raiz / CAMINHO_DISCRETO).unlink()
    repo.commit("apaga arquivo")
    # A arvore final esta limpa: so a varredura por commit acha.
    assert AV.varrer_arvore(repo.raiz, modo="git", denylist=AV.carregar_denylist(lista)) == []
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 1
    assert f"(commit {sujo[:12]}) [CPF] em conteúdo" in out
    assert f"(commit {sujo[:12]}) [deny-list] em conteúdo" in out


def test_mensagem_de_commit(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    cpf = _cpf_aleatorio_nao_ficticio()
    sha = repo.commit(f"corrige cadastro do CPF {cpf}")
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 1
    assert f"ACHADO commit {sha[:12]} [CPF] em mensagem" in out


def test_autor_e_aviso_por_padrao_e_reprova_com_autor_bloqueia(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    repo.escrever("docs/a.md", "limpo\n")
    sha = repo.commit("commit de outra pessoa", env={"GIT_AUTHOR_NAME": TERMO})
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 0, out
    assert "::warning::AVISO (nao reprova sem --autor-bloqueia): 1 commit(s)" in out
    assert "deny-list=1" in out
    assert "ACHADO" not in out   # no modo aviso sai so a contagem

    codigo, out = _rodar(repo, base, lista, capsys, "--autor-bloqueia")
    assert codigo == 1
    assert f"ACHADO commit {sha[:12]} [deny-list] em autor" in out


def test_committer_com_cpf_no_email(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    cpf = _cpf_aleatorio_nao_ficticio()
    sha = repo.commit("commit", env={"GIT_COMMITTER_EMAIL": f"{cpf}@example.invalid"})
    codigo, out = _rodar(repo, base, lista, capsys, "--autor-bloqueia")
    assert codigo == 1
    assert f"ACHADO commit {sha[:12]} [CPF] em committer" in out


def test_achado_na_resolucao_de_conflito_do_merge(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    repo.escrever("docs/conflito.md", "linha original\n")
    base = repo.commit("base")
    repo.git("checkout", "-q", "-b", "lado")
    repo.escrever("docs/conflito.md", "linha do lado\n")
    repo.commit("lado")
    repo.git("checkout", "-q", "main")
    repo.escrever("docs/conflito.md", "linha da main\n")
    repo.commit("main")
    repo.git("merge", "-q", "--no-ff", "lado", check=False)   # conflito
    repo.escrever("docs/conflito.md", f"resolvido com {TERMO}\n")
    merge = repo.commit("junta lado")
    assert len(repo.git("rev-list", "--parents", "-n", "1", merge).split()) == 3
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 1
    assert f"(commit {merge[:12]}) [deny-list] em conteúdo" in out
    assert out.count("ACHADO") == 1   # os dois lados estavam limpos


def test_caminho_novo_com_termo_e_arquivo_proibido(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    repo.escrever(f"docs/{TERMO}/nota.md", "limpo\n")
    repo.escrever("config/chave.key", "x\n")
    sha = repo.commit("arquivos")
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 1
    assert f"ACHADO commit {sha[:12]} [deny-list] em caminho" in out
    assert f"ACHADO commit {sha[:12]} [ARQUIVO_PROIBIDO] em caminho" in out


def test_saida_nao_tem_termo_trecho_nem_caminho(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    cpf = _cpf_aleatorio_nao_ficticio()
    repo.escrever(CAMINHO_DISCRETO, f"{TERMO} {cpf}\n")
    repo.commit(f"mensagem com {TERMO} e {cpf}", env={"GIT_AUTHOR_NAME": TERMO})
    (repo.raiz / CAMINHO_DISCRETO).unlink()
    repo.commit("apaga")
    codigo, out = _rodar(repo, base, lista, capsys, "--autor-bloqueia")
    assert codigo == 1 and "ACHADO" in out
    baixo = AV.normalizar(out)
    for proibido in (TERMO, cpf, AV.so_digitos(cpf), CAMINHO_DISCRETO, "pasta_xyzzy",
                     "arquivo_plugh", AV.mascarar(cpf), "entrada #"):
        assert AV.normalizar(proibido) not in baixo, proibido
    for parte in TERMO.split():
        assert AV.normalizar(parte) not in baixo


def test_caminho_de_excecao_e_respeitado_pelo_caminho_do_blob(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    cpf = _cpf_aleatorio_nao_ficticio()
    repo.escrever("tests/fixtures/anti_vazamento/exemplo_sintetico.txt", f"doc {cpf}\n")
    repo.commit("fixture do detector")
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 0, out

    # O MESMO blob num caminho comum nao herda a excecao.
    repo.escrever("docs/copia.txt", f"doc {cpf}\n")
    copia = repo.commit("copia")
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 1
    assert "[CPF] em conteúdo" in out
    assert copia[:12] in out


def test_extensao_nao_varrida_segue_a_regra_da_arvore(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    repo.escrever("imagens/figura.png", f"{TERMO}\n")
    repo.commit("figura")
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 0, out


def test_denylist_pelo_ambiente(tmp_path, monkeypatch, capsys):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    repo.escrever("docs/b.md", f"{TERMO}\n")
    repo.commit("b")
    monkeypatch.setenv(AV.ENV_DENYLIST, TERMO)
    codigo, out = _rodar(repo, base, tmp_path / "nao_existe.txt", capsys)
    assert codigo == 1
    assert "[deny-list] em conteúdo" in out


def test_base_invalida_sai_com_2_sem_vazar(tmp_path, lista, capsys):
    repo = Repo(tmp_path / "repo")
    _base(repo)
    codigo, out = _rodar(repo, "0" * 40, lista, capsys)
    assert codigo == 2
    assert "ERRO" in out


def test_erro_inesperado_sai_com_2_sem_detalhe(tmp_path, lista, capsys, monkeypatch):
    repo = Repo(tmp_path / "repo")
    base = _base(repo)

    def explode(*_a, **_k):
        raise ValueError(f"detalhe {TERMO}")

    monkeypatch.setattr(AVC, "varrer_intervalo", explode)
    codigo, out = _rodar(repo, base, lista, capsys)
    assert codigo == 2
    assert "erro interno" in out and TERMO not in out


# ------------------------------------------------------------ o workflow

WF = RAIZ / ".github" / "workflows" / "anti-leak.yml"
PASSO_POR_COMMIT = "Varredura anti-vazamento (cada commit do intervalo)"


def _jobs() -> dict[str, str]:
    """Texto de cada job do workflow, pelo recuo (sem depender de pyyaml)."""
    linhas = WF.read_text(encoding="utf-8").split("\n")
    inicio = linhas.index("jobs:")
    jobs: dict[str, list[str]] = {}
    atual = None
    for linha in linhas[inicio + 1:]:
        if linha.startswith("  ") and not linha.startswith("   ") and linha.strip().endswith(":") \
                and not linha.strip().startswith("#"):
            atual = linha.strip()[:-1]
            jobs[atual] = []
        elif atual and not linha.strip().startswith("#"):   # so o que roda, sem comentario
            jobs[atual].append(linha)
    return {k: "\n".join(v) for k, v in jobs.items()}


def _run_do_passo(nome: str) -> str:
    linhas = WF.read_text(encoding="utf-8").split("\n")
    i = next(n for n, l in enumerate(linhas) if l.strip() == f"- name: {nome}")
    j = next(n for n in range(i, len(linhas)) if linhas[n].strip() == "run: |")
    recuo = len(linhas[j]) - len(linhas[j].lstrip())
    corpo = []
    for linha in linhas[j + 1:]:
        if linha.strip() and len(linha) - len(linha.lstrip()) <= recuo:
            break
        corpo.append(linha)
    return textwrap.dedent("\n".join(corpo)) + "\n"


def test_workflow_segredo_so_no_job_de_varredura_e_anti_leak_depende_dele():
    wf = WF.read_text(encoding="utf-8")
    jobs = _jobs()
    assert set(jobs) == {"varredura-anti-vazamento", "anti-leak"}
    varredura, anti_leak = jobs["varredura-anti-vazamento"], jobs["anti-leak"]
    assert "secrets.CG_DENYLIST_LOCAL" in varredura
    assert "CG_DENYLIST_LOCAL" not in anti_leak            # nem env, nem arquivo
    # So codigo da main no job do segredo; o do ramo (pytest, pip) fica no outro.
    assert "_detector_main/ci/anti_vazamento_commits.py" in varredura
    assert "_detector_main/ci/anti_vazamento.py" in varredura
    assert "pytest" not in varredura and "pip " not in varredura
    assert "gitleaks" not in varredura
    assert "python -m pytest" in anti_leak and "gitleaks-action" in anti_leak
    assert "needs: [varredura-anti-vazamento]" in anti_leak
    assert "if: always()" in anti_leak
    assert '"$RESULTADO" != "success"' in anti_leak
    assert "pull_request_target" not in wf
    assert "> ci/denylist.local.txt" not in wf


@pytest.fixture
def cenario(tmp_path):
    """Repo com a main (base -> commit sujo -> commit que apaga) e o detector
    deste checkout no lugar do `_detector_main`."""
    repo = Repo(tmp_path / "repo")
    base = _base(repo)
    cpf = _cpf_aleatorio_nao_ficticio()
    repo.escrever(CAMINHO_DISCRETO, f"doc {cpf}\n")
    repo.commit("sujo")
    (repo.raiz / CAMINHO_DISCRETO).unlink()
    topo = repo.commit("apaga")
    repo.git("update-ref", "refs/remotes/origin/main", topo)
    (repo.raiz / "_detector_main").symlink_to(RAIZ, target_is_directory=True)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    shim = bin_ / "python"
    shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    (tmp_path / "runner").mkdir()
    return repo, base, topo, bin_


def _passo(cenario, **env) -> tuple[int, str]:
    repo, _base_sha, _topo, bin_ = cenario
    script = repo.raiz.parent / "passo.sh"
    script.write_text(_run_do_passo(PASSO_POR_COMMIT), encoding="utf-8")
    ambiente = {**repo.env, "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}",
                "GITHUB_WORKSPACE": str(repo.raiz), "RUNNER_TEMP": str(repo.raiz.parent / "runner"),
                "EVENTO": "", "BASE_MANUAL": "", "ANTES": "", **env}
    ambiente.pop(AV.ENV_DENYLIST, None)
    r = subprocess.run(["bash", "--noprofile", "--norc", "-e", str(script)], cwd=repo.raiz,
                       capture_output=True, text=True, env=ambiente)
    return r.returncode, r.stdout + r.stderr


def test_passo_dispatch_com_base_da_main_alarga_a_varredura(cenario):
    _repo, base, _topo, _ = cenario
    codigo, out = _passo(cenario, EVENTO="workflow_dispatch", BASE_MANUAL=base)
    assert codigo == 1, out
    assert "[CPF] em conteúdo" in out


def test_passo_dispatch_recusa_base_que_e_o_head_do_ramo(cenario):
    repo = cenario[0]
    repo.git("checkout", "-q", "-b", "bloco-teste")
    repo.escrever("docs/c.md", "limpo\n")
    head = repo.commit("commit do bloco")
    codigo, out = _passo(cenario, EVENTO="workflow_dispatch", BASE_MANUAL=head)
    assert codigo == 2, out
    assert "::error::base precisa ser um commit da main" in out
    assert "intervalo" not in out           # nem chegou a varrer


def test_passo_dispatch_recusa_base_de_varias_linhas_sem_ecoar(cenario):
    _repo, base, _topo, _ = cenario
    codigo, out = _passo(cenario, EVENTO="workflow_dispatch",
                         BASE_MANUAL=f"{base[:7]}\n::warning::injetado")
    assert codigo == 2, out
    assert "injetado" not in out
    assert "::error::base precisa ser um SHA" in out


@pytest.mark.parametrize("antes", ["0" * 40, "1" * 40, ""])
def test_passo_push_sem_before_utilizavel_falha_com_2(cenario, antes):
    codigo, out = _passo(cenario, EVENTO="push", ANTES=antes)
    assert codigo == 2, out
    assert "::error::push sem 'before'" in out


def test_passo_push_com_before_varre_o_que_o_push_trouxe(cenario):
    _repo, base, _topo, _ = cenario
    codigo, out = _passo(cenario, EVENTO="push", ANTES=base)
    assert codigo == 1, out
    assert "[CPF] em conteúdo" in out


def test_passo_pull_request_varre_desde_a_main(cenario):
    repo, _base, _topo, _ = cenario
    repo.git("checkout", "-q", "-b", "pr")
    codigo, out = _passo(cenario, EVENTO="pull_request")
    assert codigo == 0, out                 # nada alem da main
    cpf = _cpf_aleatorio_nao_ficticio()
    repo.escrever("docs/d.md", f"{cpf}\n")
    repo.commit("sujo no pr")
    (repo.raiz / "docs/d.md").unlink()
    repo.commit("apaga no pr")
    codigo, out = _passo(cenario, EVENTO="pull_request")
    assert codigo == 1, out
