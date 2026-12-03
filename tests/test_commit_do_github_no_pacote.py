"""O pacote leva o commit do GitHub de onde saiu, em `source_commit` (03/12/2026).

A reserva (Mac) monta a versão pelo commit do manifesto assinado quando falta a
release intermediária: baixa o tarball do GitHub por esse SHA, exige que o
cabeçalho pax (`comment`) diga o mesmo commit e que cada arquivo do pacote bata,
SHA-256 a SHA-256, com o da árvore. Aqui se prova o lado do empacotador:

- da raiz de um clone limpo, com o commit num ramo do GitHub, o manifesto diz o
  commit, e cada arquivo do pacote é o de `git show <sha>:<caminho>` e o do
  tarball que o `git archive` faz (o mesmo do codeload);
- árvore suja, commit só local, clone de outro repositório ou pasta sem git:
  o pacote não sai — a não ser com `--sem-commit-do-github`, e então sem o campo;
- o `publicar_versao` grava o commit da etiqueta.

Sem rede: o «GitHub» é um repositório nu local, alcançado pela URL verdadeira
por `url.<local>.insteadOf`. Os arquivos são de brinquedo.
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
URL_DO_GITHUB = "https://github.com/cartoriogestao/cartorio-gestao.git"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="precisa do git")


def _git(raiz: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(raiz), "-c", "user.name=t", "-c", "user.email=t@t.invalid",
         "-c", "core.autocrlf=false", *args],
        check=True, capture_output=True).stdout.decode("utf-8").strip()


def _clone(tmp_path: Path, versao: str = "1.0.0", remoto: str = URL_DO_GITHUB) -> Path:
    """Um clone com o empacotador dentro, um commit e o «GitHub» como remoto (sem empurrar)."""
    nu = tmp_path / "github.git"
    subprocess.run(["git", "init", "-q", "--bare", str(nu)], check=True)
    raiz = tmp_path / "clone"
    (raiz / "tools").mkdir(parents=True)
    (raiz / "docs").mkdir()
    for rel in ("tools/criar_atualizacao.py", "tools/publicar_versao.py", "update_manager.py"):
        (raiz / rel).write_bytes((RAIZ / rel).read_bytes())
    (raiz / "modulo.py").write_text("x = 1\n", encoding="utf-8")
    (raiz / "fica.py").write_text("y = 1\n", encoding="utf-8")
    (raiz / "some.py").write_text("z = 1\n", encoding="utf-8")
    (raiz / "docs" / "NOVIDADES.md").write_text("# Novidades\n\n## 1.0.1 — ensaio\n\n- a\n",
                                                 encoding="utf-8")
    _versao(raiz, versao)
    _git(raiz, "init", "-q", "-b", "main")
    _git(raiz, "remote", "add", "origin", remoto)
    _git(raiz, "config", f"url.{nu.as_uri()}.insteadOf", remoto)
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-qm", "1")
    return raiz


def _versao(raiz: Path, versao: str) -> None:
    (raiz / "VERSAO.txt").write_text(versao + "\n", encoding="utf-8")
    (raiz / "app.py").write_text(f'VERSION = "{versao}"\n', encoding="utf-8")


def _empacotar(raiz: Path, saida: Path, versao: str = "1.0.0", *extra: str):
    return subprocess.run(
        [sys.executable, str(raiz / "tools" / "criar_atualizacao.py"), str(raiz),
         "--version", versao, "--min-version", "0", "--output", str(saida),
         "--sem-versionar", *extra],
        capture_output=True)


def _texto(r) -> str:
    return (r.stdout + r.stderr).decode("utf-8", "replace")


def _manifesto(pacote: Path) -> dict:
    with zipfile.ZipFile(pacote) as z:
        return json.loads(z.read("update_manifest.json"))


def _o_pacote_e_o_commit(raiz: Path, pacote: Path, commit: str) -> None:
    """O que a reserva confere: cada arquivo do pacote é o do commit, no blob e no tarball."""
    manifesto = _manifesto(pacote)
    arquivo = subprocess.run(["git", "-C", str(raiz), "archive", "--format=tar", commit],
                             check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(arquivo)) as tar:
        assert tar.pax_headers.get("comment") == commit
        do_tarball = {m.name: hashlib.sha256(tar.extractfile(m).read()).hexdigest()
                      for m in tar if m.isfile()}
    with zipfile.ZipFile(pacote) as z:
        assert manifesto["files"]
        for item in manifesto["files"]:
            no_git = subprocess.run(["git", "-C", str(raiz), "show", f"{commit}:{item['path']}"],
                                    check=True, capture_output=True).stdout
            assert hashlib.sha256(no_git).hexdigest() == item["sha256"], item["path"]
            assert do_tarball[item["path"]] == item["sha256"], item["path"]
            assert hashlib.sha256(z.read("payload/" + item["path"])).hexdigest() == item["sha256"]
        for rel in manifesto["delete"]:
            assert rel not in do_tarball


def test_do_clone_limpo_e_publicado_o_manifesto_leva_o_commit(tmp_path):
    raiz = _clone(tmp_path)
    _git(raiz, "push", "-q", "origin", "main")
    commit = _git(raiz, "rev-parse", "HEAD")
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida)
    assert r.returncode == 0, _texto(r)
    manifesto = _manifesto(saida)
    assert manifesto["source_commit"] == commit
    assert manifesto["source_repository"] == "cartoriogestao/cartorio-gestao"
    assert "casa_commit" not in manifesto
    _o_pacote_e_o_commit(raiz, saida, commit)


def test_o_pacote_parcial_tambem_e_o_commit(tmp_path):
    raiz = _clone(tmp_path)
    _git(raiz, "tag", "v1.0.0")
    (raiz / "modulo.py").write_text("x = 2\n", encoding="utf-8")
    (raiz / "some.py").unlink()
    _versao(raiz, "1.0.1")
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-qm", "2")
    _git(raiz, "push", "-q", "origin", "main")
    commit = _git(raiz, "rev-parse", "HEAD")
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida, "1.0.1", "--desde", "v1.0.0")
    assert r.returncode == 0, _texto(r)
    manifesto = _manifesto(saida)
    assert manifesto["source_commit"] == commit
    assert {f["path"] for f in manifesto["files"]} == {"modulo.py", "VERSAO.txt", "app.py"}
    assert manifesto["delete"] == ["some.py"]
    _o_pacote_e_o_commit(raiz, saida, commit)


@pytest.mark.parametrize("sujeira", ["muda", "novo", "apaga"])
def test_arvore_suja_nao_sai(tmp_path, sujeira):
    raiz = _clone(tmp_path)
    _git(raiz, "push", "-q", "origin", "main")
    if sujeira == "muda":
        (raiz / "modulo.py").write_text("x = 99\n", encoding="utf-8")
    elif sujeira == "novo":
        (raiz / "intruso.py").write_text("w = 1\n", encoding="utf-8")
    else:
        (raiz / "fica.py").unlink()
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida)
    assert r.returncode != 0
    assert "nao esta limpa" in _texto(r)
    assert not saida.exists()


def test_commit_so_local_nao_sai(tmp_path):
    raiz = _clone(tmp_path)
    _git(raiz, "push", "-q", "origin", "main")
    (raiz / "modulo.py").write_text("x = 3\n", encoding="utf-8")
    _git(raiz, "commit", "-qam", "nao empurrado")
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida)
    assert r.returncode != 0
    assert "nao esta em nenhum ramo" in _texto(r)
    assert not saida.exists()


def test_clone_de_outro_repositorio_nao_sai(tmp_path):
    raiz = _clone(tmp_path, remoto="https://github.com/outra-conta/outro-repo.git")
    _git(raiz, "push", "-q", "origin", "main")
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida)
    assert r.returncode != 0
    assert "nenhum remoto" in _texto(r)
    assert not saida.exists()


def test_arquivo_que_nao_e_o_do_commit_nao_sai(tmp_path):
    """Arquivo ignorado pelo git (status limpo) que entraria no pacote: não é do commit."""
    raiz = _clone(tmp_path)
    (raiz / ".gitignore").write_text("segredo.py\n", encoding="utf-8")
    _git(raiz, "add", ".gitignore")
    _git(raiz, "commit", "-qm", "ignora")
    _git(raiz, "push", "-q", "origin", "main")
    (raiz / "segredo.py").write_text("s = 1\n", encoding="utf-8")
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida)
    assert r.returncode != 0
    assert "segredo.py nao esta no commit" in _texto(r)
    assert not saida.exists()


def test_subpasta_do_clone_nao_sai(tmp_path):
    raiz = _clone(tmp_path)
    sub = raiz / "sub"
    (sub / "tools").mkdir(parents=True)
    for rel in ("tools/criar_atualizacao.py", "update_manager.py", "VERSAO.txt", "app.py"):
        (sub / rel).write_bytes((raiz / rel).read_bytes())
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-qm", "sub")
    _git(raiz, "push", "-q", "origin", "main")
    saida = tmp_path / "p.cgu"
    r = _empacotar(sub, saida)
    assert r.returncode != 0
    assert "subpasta" in _texto(r)


def test_pasta_sem_git_so_sai_com_a_porta_explicita(tmp_path):
    raiz = tmp_path / "solta"
    (raiz / "tools").mkdir(parents=True)
    for rel in ("tools/criar_atualizacao.py", "update_manager.py"):
        (raiz / rel).write_bytes((RAIZ / rel).read_bytes())
    _versao(raiz, "1.0.0")
    saida = tmp_path / "p.cgu"
    r = _empacotar(raiz, saida)
    assert r.returncode != 0
    assert "nao e um clone git" in _texto(r)
    assert not saida.exists()

    r = _empacotar(raiz, saida, "1.0.0", "--sem-commit-do-github")
    assert r.returncode == 0, _texto(r)
    assert "AVISO: --sem-commit-do-github" in _texto(r)
    assert "source_commit" not in _manifesto(saida)


def test_o_publicar_versao_grava_o_commit_da_etiqueta(tmp_path):
    raiz = _clone(tmp_path)
    _git(raiz, "tag", "v1.0.0")
    (raiz / "modulo.py").write_text("x = 2\n", encoding="utf-8")
    _versao(raiz, "1.0.1")
    _git(raiz, "add", "-A")
    _git(raiz, "commit", "-qm", "2")
    _git(raiz, "tag", "v1.0.1")
    _git(raiz, "push", "-q", "origin", "main")
    commit = _git(raiz, "rev-parse", "v1.0.1^{commit}")
    # trabalho por cima, na pasta de onde se publica: não entra, porque o pacote sai da etiqueta
    (raiz / "modulo.py").write_text("x = 'rascunho'\n", encoding="utf-8")
    saida = tmp_path / "saida"
    r = subprocess.run(
        [sys.executable, str(raiz / "tools" / "publicar_versao.py"), "--versao", "1.0.1",
         "--desde", "v1.0.0", "--saida", str(saida), "--sem-publicar"],
        capture_output=True)
    assert r.returncode == 0, _texto(r)
    pacote = saida / "CartorioGestao-1.0.1.cgu"
    assert _manifesto(pacote)["source_commit"] == commit
    _o_pacote_e_o_commit(raiz, pacote, commit)
