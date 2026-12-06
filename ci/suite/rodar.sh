#!/bin/bash
# Roda a suíte de um PR no contêiner sem rede. Executado pelo executor da CI (o
# usuário `ci-runner` do servidor reserva), SEMPRE na versão do `main`.
#
#   ci/suite/rodar.sh <pasta do main> <pasta do código do PR> <pasta de saída>
#
# O código do PR é só DADO aqui: vai para o contêiner em somente leitura e é lá,
# sem rede e sem nenhuma pasta do Mac, que ele executa. Este roteiro, o
# Dockerfile e o que roda dentro do contêiner vêm do `main`.
#
# Saída: 0 suíte verde; 1 suíte vermelha; 3 o PR muda dependência ou a própria
# CI (a imagem não se monta a partir de PR: exige revisão humana); outro, falha
# da infraestrutura.
#
# Suíte órfã (04/12/2026): rodada cancelada no GitHub deixava o contêiner vivo.
# O executor matava o passo, mas este roteiro e o `docker run` ficavam (pai = 1),
# e a suíte seguia até o fim dividindo a VM com a próxima: no bloco #684 eram
# 4 suítes juntas, e a rodada que levava 35 min passou de 2 h. Três guardas:
#   a) ao começar, para toda suíte que ainda esteja rodando: o executor roda um
#      job por vez, então a que sobrou é sempre de rodada morta;
#   b) se o passo que chamou este roteiro morre (cancelamento, tempo-limite), um
#      vigia para o contêiner desta rodada;
#   c) se este roteiro recebe INT/TERM/HUP, para o contêiner antes de sair.
set -euo pipefail
MAIN="$(cd "$1" && pwd)"
PR="$(cd "$2" && pwd)"
SAIDA="$3"
mkdir -p "$SAIDA"
SAIDA="$(cd "$SAIDA" && pwd)"
CONTEXTO_DOCKER="${CG_DOCKER_CONTEXTO:-colima-ci}"
PROCESSOS="${CG_SUITE_PROCESSOS:-12}"
docker_() { docker --context "$CONTEXTO_DOCKER" "$@"; }
PAI=$PPID
NOME="cg-suite-${GITHUB_RUN_ID:-local}-$$"

# 1. O PR muda dependência ou a própria CI? Então ele não roda aqui sozinho.
#    Depois que o proprietário revisa e põe o rótulo `ci-revisado`, a imagem se
#    monta com as dependências DO PR (o workflow passa CG_SUITE_REVISADO=true).
SENSIVEIS="requirements.txt requirements-test.txt requirements-build.txt ci/suite .github"
ORIGEM_DA_IMAGEM="$MAIN"
for item in $SENSIVEIS; do
  if ! diff -rq "$MAIN/$item" "$PR/$item" >/dev/null 2>&1; then
    if [ -e "$MAIN/$item" ] || [ -e "$PR/$item" ]; then
      # ${item}, e não $item: o » logo em seguida, com set -u, o bash do Mac
      # lê como parte do nome e a suíte morre antes de rodar (11/11/2026).
      if [ "${CG_SUITE_REVISADO:-false}" = "true" ]; then
        echo "O PR muda «${item}» e tem o rótulo ci-revisado: a imagem se monta com o que o PR traz."
        ORIGEM_DA_IMAGEM="$PR"
      else
        echo "O PR muda «${item}»: a imagem da suíte só se monta a partir do main, e mudança"
        echo "de dependência ou da CI exige revisão humana (rótulo «ci-revisado») antes do merge."
        echo "codigo=3 o PR muda ${item}: falta o rotulo ci-revisado" >"$SAIDA/situacao.txt"
        exit 3
      fi
    fi
  fi
done

# 2. A imagem, pelo conteúdo: o mesmo conteúdo, a mesma imagem.
CONTEXTO="$(mktemp -d)"
trap 'rm -rf "$CONTEXTO"' EXIT   # trocado por `encerrar` no passo 4
cp "$ORIGEM_DA_IMAGEM/ci/suite/Dockerfile" "$ORIGEM_DA_IMAGEM/ci/suite/dentro_do_conteiner.sh" \
   "$ORIGEM_DA_IMAGEM/ci/suite/fontes-segoe.conf" \
   "$ORIGEM_DA_IMAGEM/requirements.txt" "$ORIGEM_DA_IMAGEM/requirements-test.txt" "$CONTEXTO/"
ETIQUETA="cartorio-suite:$(cat "$CONTEXTO"/* | shasum -a 256 | cut -c1-16)"
if ! docker_ image inspect "$ETIQUETA" >/dev/null 2>&1; then
  echo "Montando a imagem $ETIQUETA (única etapa com rede)…"
  docker_ build --pull -t "$ETIQUETA" "$CONTEXTO"
fi

# 3. Suíte órfã de rodada cancelada para antes desta começar (guarda «a»). Toda
#    suíte nasce da imagem `cartorio-suite:*`; esta, ainda não criada, não entra.
for orfa in $(docker_ ps --format '{{.ID}} {{.Image}}' | awk '$2 ~ /^cartorio-suite:/ {print $1}'); do
  echo "Parando a suíte órfã $orfa (de rodada cancelada): ela dividiria a máquina com esta."
  docker_ kill "$orfa" >/dev/null 2>&1 || true
done

# 4. A suíte, sem rede, sem privilégio, com o código em somente leitura. Roda em
#    segundo plano para que o `wait` atenda ao sinal na hora (guarda «c»); o
#    bash adiaria o trap até o fim de um filho em primeiro plano.
parar_a_suite() { docker_ kill "$NOME" >/dev/null 2>&1 || true; }
VIGIA=""
encerrar() {
  [ -n "$VIGIA" ] && kill "$VIGIA" 2>/dev/null
  rm -rf "$CONTEXTO"
}
trap encerrar EXIT
trap 'echo "Rodada interrompida: parando a suíte $NOME."; parar_a_suite; exit 143' INT TERM HUP
set +e
docker_ run --rm --name "$NOME" --label cg-suite=1 \
  --network none --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 8192 --shm-size 2g --memory "${CG_SUITE_MEMORIA:-16g}" \
  -e CG_SUITE_PROCESSOS="$PROCESSOS" \
  -v "$PR:/codigo:ro" -v "$SAIDA:/saida" "$ETIQUETA" </dev/null &
SUITE=$!
# Guarda «b»: o passo do GitHub morreu (este roteiro foi adotado pelo PID 1)?
# Então ninguém espera mais esta suíte: ela para.
(
  while kill -0 "$PAI" 2>/dev/null && kill -0 "$SUITE" 2>/dev/null; do sleep 5; done
  if kill -0 "$SUITE" 2>/dev/null; then
    echo "O passo que chamou a suíte morreu: parando a suíte $NOME."
    parar_a_suite
  fi
) &
VIGIA=$!
wait "$SUITE"
rc=$?
set -e
[ "$rc" -le 1 ] || echo "A suíte não chegou ao fim (código $rc): falha da infraestrutura, e não do PR."
exit "$rc"
