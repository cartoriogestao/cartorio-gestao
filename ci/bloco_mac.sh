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
# Este arquivo também se lê da main. A tarefa agendada roda
#   bash <(gh api -H "Accept: application/vnd.github.raw" \
#            "repos/cartoriogestao/cartorio-gestao/contents/ci/bloco_mac.sh?ref=main") [--ensaio] [--sem N]...
#
# A PASTA (revisão do 07, T1, 03/12/2026). O lançador apaga o que não foi commitado
# (checkout -f, clean, reset --hard), então só age numa pasta que ELE criou e
# marcou: `cartorio.bloco=1` na configuração local, com o `origin` deste
# repositório, `.git` próprio (não uma worktree) e a pasta como raiz. O caminho
# real (pwd -P, sem diferença de maiúsculas) não pode ser nem ficar dentro do
# checkout das sessões. Fora disso, recusa — inclusive pasta que já existe e não
# foi ele que criou.
set -euo pipefail

recusa() { echo "recusado: $*" >&2; exit 2; }

# Nada de configuração do git herdada do ambiente (GIT_DIR, GIT_WORK_TREE...).
for v in $(env | sed -n 's/^\(GIT_[A-Za-z0-9_]*\)=.*/\1/p'); do unset "$v"; done
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null GIT_TERMINAL_PROMPT=0

REPO="${CG_BLOCO_REPO:-cartoriogestao/cartorio-gestao}"
URL="https://github.com/$REPO.git"
PEDIDO="${CG_BLOCO_CLONE:-$HOME/cartorio-bloco}"
case "$PEDIDO" in /*) ;; *) recusa "o clone do bloco precisa de caminho absoluto" ;; esac

minusc() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]'; }
dentro_das_sessoes() {
  local real sessoes
  real="$(minusc "$1")"
  sessoes="$(cd "$HOME/cartorio-gestao-src" 2>/dev/null && pwd -P || true)"
  [ -n "$sessoes" ] || return 1
  sessoes="$(minusc "$sessoes")"
  case "$real/" in "$sessoes/"*) return 0 ;; esac
  return 1
}

if [ ! -e "$PEDIDO" ]; then
  mkdir -p "$(dirname "$PEDIDO")"
  pai="$(cd "$(dirname "$PEDIDO")" && pwd -P)"
  dentro_das_sessoes "$pai/$(basename "$PEDIDO")" && recusa "o clone do bloco não pode ficar no checkout das sessões"
  git -c core.hooksPath=/dev/null clone -q --no-checkout "$URL" "$PEDIDO"
  git -C "$PEDIDO" config --local cartorio.bloco 1
fi
[ -d "$PEDIDO" ] && [ ! -L "$PEDIDO" ] || recusa "$PEDIDO não é uma pasta (ou é um atalho)"
CLONE="$(cd "$PEDIDO" && pwd -P)"
dentro_das_sessoes "$CLONE" && recusa "o clone do bloco não pode ser o checkout das sessões"
[ -d "$CLONE/.git" ] || recusa "$CLONE não tem .git próprio (worktree?)"
[ "$(git -C "$CLONE" rev-parse --show-toplevel 2>/dev/null)" = "$CLONE" ] || recusa "$CLONE não é a raiz do clone"
[ "$(git -C "$CLONE" config --local --get cartorio.bloco 2>/dev/null)" = "1" ] \
  || recusa "$CLONE não foi criado pelo lançador (falta cartorio.bloco=1)"
[ "$(git -C "$CLONE" config --local --get remote.origin.url 2>/dev/null)" = "$URL" ] \
  || recusa "o origin de $CLONE não é $URL"

g() { git -c core.hooksPath=/dev/null -C "$CLONE" "$@"; }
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
