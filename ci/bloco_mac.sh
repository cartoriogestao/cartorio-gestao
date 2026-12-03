#!/bin/bash
# O LANÇADOR DO BLOCO DO DIA no Mac do reserva (revisão do 07, S4, 03/12/2026).
#
# O bloco (ci/bloco.py) monta o ramo `bloco-AAAAMMDD` com a credencial da conta.
# Por isso ele roda SEMPRE assim, e nunca no checkout das sessões
# (~/cartorio-gestao-src), onde há ramos em uso e worktrees de outras sessões:
#
#   1. um clone só do bloco ($CG_BLOCO_CLONE, padrão ~/cartorio-bloco), posto em
#      origin/main destacado e limpo a cada rodada (o bloco da rodada anterior,
#      um merge parado ou arquivo solto não sobrevivem);
#   2. o git sem a configuração global e de sistema e sem hooks;
#   3. os três .py do bloco copiados DA MAIN (`git show origin/main:...`) para uma
#      pasta à parte, e rodados de lá com `python3 -I` — nunca o arquivo do clone,
#      que depois do primeiro merge é o do bloco. O ci/bloco.py confere de novo.
#
# O token: $CG_BLOCO_TOKEN; senão o item «cartorio-gestao-bloco» do Keychain (o
# token fine-grained só deste repositório, quando o titular o criar); senão o do
# `gh` da conta.
#
# Este arquivo também se lê da main: a tarefa agendada roda
#   git -C ~/cartorio-bloco fetch -q origin && \
#     bash <(git -C ~/cartorio-bloco show origin/main:ci/bloco_mac.sh) [--ensaio] [--sem N]...
# (na primeira vez, sem o clone: bash ci/bloco_mac.sh de uma cópia da main).
set -euo pipefail

REPO="${CG_BLOCO_REPO:-cartoriogestao/cartorio-gestao}"
CLONE="${CG_BLOCO_CLONE:-$HOME/cartorio-bloco}"
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0
g() { git -c core.hooksPath=/dev/null -C "$CLONE" "$@"; }

case "$CLONE" in
  "$HOME/cartorio-gestao-src"|"$HOME/cartorio-gestao-src/"*)
    echo "recusado: o clone do bloco não pode ser o checkout das sessões" >&2; exit 2 ;;
esac

if [ ! -d "$CLONE/.git" ]; then
  git -c core.hooksPath=/dev/null clone -q --no-checkout "https://github.com/$REPO.git" "$CLONE"
fi
g fetch -q --prune origin
g merge --abort >/dev/null 2>&1 || true
g checkout -q -f --detach origin/main
g clean -q -f -f -d -x
g reset -q --hard origin/main

CONFIAVEL="$(mktemp -d)"
trap 'rm -rf "$CONFIAVEL"' EXIT
for f in bloco.py fila.py sensiveis.py; do
  g show "origin/main:ci/$f" > "$CONFIAVEL/$f"
done

TOKEN="${CG_BLOCO_TOKEN:-}"
[ -n "$TOKEN" ] || TOKEN="$(security find-generic-password -s cartorio-gestao-bloco -w 2>/dev/null || true)"
[ -n "$TOKEN" ] || TOKEN="$(gh auth token)"

PY="$(command -v python3)"
cd "$CLONE"
GITHUB_TOKEN="$TOKEN" GITHUB_REPOSITORY="$REPO" \
  "$PY" -I -B "$CONFIAVEL/bloco.py" "$@"
