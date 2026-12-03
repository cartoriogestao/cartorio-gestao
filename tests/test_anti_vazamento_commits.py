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
    assert "AVISO (nao reprova sem --autor-bloqueia): 1 commit(s)" in out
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


def test_workflow_roda_o_detector_da_main_e_apaga_a_lista_antes_do_codigo_do_ramo():
    """O passo por commit roda do checkout da main; o pytest do ramo so roda
    depois de apagada a deny-list."""
    wf = (RAIZ / ".github" / "workflows" / "anti-leak.yml").read_text(encoding="utf-8")
    assert "_detector_main/ci/anti_vazamento_commits.py" in wf
    assert "pull_request_target" not in wf
    assert wf.index("Apagar a deny-list") < wf.index("python -m pytest")
    # A lista vai para o RUNNER_TEMP, fora da arvore do ramo testado.
    assert "> ci/denylist.local.txt" not in wf
