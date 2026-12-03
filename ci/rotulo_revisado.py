"""O `ci-revisado` vale para o código que o proprietário viu (02/12/2026, revisão do 07, A1/A2).

O rótulo é a revisão humana do proprietário sobre uma mudança de CI ou de
dependência. Se depois dele entra um push que mexe de novo nisso — inclusive um
conserto do Auto-fix no bloco do dia —, o rótulo passaria a cobrir código que
ninguém revisou. O workflow `rotulo.yml` roda este script a cada push num PR
(`pull_request_target`, só a API, nenhum código do PR é baixado) e TIRA o
rótulo quando o push mexe no que é sensível (`bloco.SENSIVEIS`).

    python ci/rotulo_revisado.py   (no Actions, com GITHUB_TOKEN, GITHUB_REPOSITORY,
                                    CG_PR, CG_ANTES e CG_DEPOIS)
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bloco as B  # noqa: E402
import fila as F  # noqa: E402


def tocou(arquivos: list[dict]) -> bool:
    """Algum arquivo da comparação é sensível? Conta a origem do renome também."""
    for a in arquivos:
        for caminho in (a.get("filename"), a.get("previous_filename")):
            if caminho and B.sensivel(caminho):
                return True
    return False


def main() -> int:
    gh = F.GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    pr, antes, depois = os.environ["CG_PR"], os.environ["CG_ANTES"], os.environ["CG_DEPOIS"]
    rotulos = {r["name"] for r in gh.pedir("GET", f"/issues/{pr}/labels")}
    if B.ROTULO_REVISADO not in rotulos:
        print("sem o rótulo: nada a fazer")
        return 0
    comparacao = gh.pedir("GET", f"/compare/{antes}...{depois}")
    arquivos = comparacao.get("files") or []
    # Comparação cortada (300 arquivos) ou push forçado que reescreveu a história:
    # não dá para saber o que mudou, então o rótulo sai.
    incerto = len(arquivos) >= F.LIMITE_DA_COMPARACAO or comparacao.get("status") not in ("ahead",)
    if incerto or tocou(arquivos):
        gh.pedir("DELETE", f"/issues/{pr}/labels/{B.ROTULO_REVISADO}")
        gh.pedir("POST", f"/issues/{pr}/comments", {"body":
                 f"O rótulo «{B.ROTULO_REVISADO}» saiu: o push {depois[:8]} mexe na CI ou em "
                 "dependência (ou reescreveu a história), e o rótulo vale só para o código que o "
                 "proprietário revisou. Para entrar no bloco, o proprietário revisa e põe de novo."})
        print("rótulo retirado")
    else:
        print("o push não mexe na CI: o rótulo fica")
    return 0


if __name__ == "__main__":
    sys.exit(main())
