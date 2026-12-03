"""O que muda a CI ou as dependências: nunca entra no bloco automático (03/12/2026).

Revisão do 07 (S1/S2, 03/12/2026): o rótulo `ci-revisado` não se prende ao código
que o proprietário viu — a data do commit não é a do push, e nenhum workflow tira o
rótulo a cada push desde que o GitHub recusou o `pull_request_target` em
repositório público. Por isso o caminho automático não usa o rótulo:

  - o `ci/bloco.py` deixa fora do bloco das 20h todo PR que toca nisto;
  - a fila (`ci/fila.py`) não mescla cabeça nenhuma cuja diferença com a main
    toque nisto — nem quando o Auto-fix empurra um conserto no bloco.

PR de CI entra à mão, num bloco de outro nome ou sozinho, com o `ci-revisado` e a
palavra do titular. São poucos por semana.
"""
from __future__ import annotations

# As de ci/suite/rodar.sh e tudo o que decide o que entra na main: a CI inteira, a
# regra do anti-vazamento e o teste dela (revisão do 07, A3), e o que faria o git
# rodar programa de fora no checkout (`.lfsconfig`, `.gitmodules`).
SENSIVEIS = ("requirements.txt", "requirements-test.txt", "requirements-build.txt",
             "ci", ".github", ".gitleaks.toml", ".gitattributes", ".lfsconfig", ".gitmodules",
             "tests/test_anti_vazamento.py", "tests/test_anti_vazamento_commits.py",
             "tests/fixtures/anti_vazamento")


# Valem em qualquer pasta, não só na raiz (revisão 668c do 07).
EM_QUALQUER_PASTA = (".gitattributes", ".gitmodules", ".lfsconfig")


def sensivel(arquivo: str) -> bool:
    return (any(arquivo == s or arquivo.startswith(s.rstrip("/") + "/") for s in SENSIVEIS)
            or arquivo.rsplit("/", 1)[-1] in EM_QUALQUER_PASTA)


def algum_sensivel(arquivos: list[str] | None) -> bool:
    """Lista `None` é lista que não se conseguiu inteira: conta como sensível."""
    return arquivos is None or any(sensivel(a) for a in arquivos)
