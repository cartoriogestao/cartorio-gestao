#!/bin/bash
# Roda DENTRO do contêiner, sem rede: sobe um PostgreSQL descartável e roda a suíte.
#
#   /codigo  o código do PR (somente leitura) — copiado para /tmp/trabalho
#   /saida   o relatório (suite.log, junit.xml, situacao.txt)
#
# O banco vive em /tmp e morre com o contêiner. Esse /tmp fica na camada gravável,
# no disco da VM, e não em memória (não há --tmpfs). Sem gravação síncrona: é
# descartável, e isso não muda o resultado dos testes.
set -u
PROCESSOS="${CG_SUITE_PROCESSOS:-12}"
SAIDA=/saida
mkdir -p "$SAIDA"

# Fora de /tmp: há varredor de teste que ignora todo caminho com «tmp» (e ignoraria
# o sistema inteiro). E um repositório git local, sem rede, para os testes que
# perguntam ao git o que é versionado.
cp -a /codigo "$HOME/trabalho"
cd "$HOME/trabalho" || exit 90
git init -q && git add -A && git -c user.name=suite -c user.email=suite@invalid commit -qm "PR em teste" || exit 94

initdb -D /tmp/pg -U cgtest -A trust -E UTF8 --locale=C.UTF-8 >/tmp/initdb.log 2>&1 || { cat /tmp/initdb.log; exit 91; }
pg_ctl -D /tmp/pg -w -l /tmp/pg.log -o "-p 55432 -c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp \
  -c max_connections=500 -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c shared_buffers=1GB" start \
  >/dev/null || { cat /tmp/pg.log; exit 92; }
createdb -h 127.0.0.1 -p 55432 -U cgtest cg_teste || exit 93

export CG_TEST_BACKEND=pg
export CG_PG_DSN="host=127.0.0.1 port=55432 user=cgtest dbname=cg_teste"

# Medidas (PRJ-42, 02/12/2026): o pico de memória do contêiner e o tamanho do banco, para
# decidir se o banco cabe em memória (tmpfs, que conta dentro do teto do contêiner). Só lê:
# não muda o resultado nem o situacao.txt. Vão para /saida/medidas.txt e para o log da rodada.
CGROUP="${CG_CGROUP:-/sys/fs/cgroup}"
amostrar() {
  while :; do
    echo "$(cat "$CGROUP/memory.current" 2>/dev/null || echo 0) $(du -sk /tmp/pg 2>/dev/null | cut -f1)" >>/tmp/amostras
    sleep 30
  done
}
amostrar &
AMOSTRADOR=$!

inicio=$(date +%s)
# CG_SUITE_ALVO: só para investigar (a CI roda a suíte inteira).
# shellcheck disable=SC2086
python -m pytest ${CG_SUITE_ALVO:-tests} -n "$PROCESSOS" --dist loadfile -p no:cacheprovider -q -rfE \
  --junitxml="$SAIDA/junit.xml" >"$SAIDA/suite.log" 2>&1
rc=$?
{ kill "$AMOSTRADOR"; wait "$AMOSTRADOR"; } 2>/dev/null
gib() { awk -v k="${1:-0}" 'BEGIN { if (k+0 > 0) printf "%.1f GiB", k/1048576; else printf "sem medida" }'; }
kb_du() { du -sk "$1" 2>/dev/null | cut -f1; }
pico="$(cat "$CGROUP/memory.peak" 2>/dev/null || cat "$CGROUP/memory/memory.max_usage_in_bytes" 2>/dev/null || echo 0)"
mem_amostras="$(cut -d' ' -f1 /tmp/amostras 2>/dev/null | sort -n | tail -1)"
banco_amostras="$(cut -d' ' -f2 /tmp/amostras 2>/dev/null | sort -n | tail -1)"
{
  echo "medidas da suíte (memória do contêiner, cache de arquivo incluído):"
  echo "  pico de memória (cgroup): $(gib "$(( ${pico:-0} / 1024 ))")"
  echo "  maior memória nas amostras de 30 s: $(gib "$(( ${mem_amostras:-0} / 1024 ))")"
  echo "  maior banco (/tmp/pg) nas amostras: $(gib "${banco_amostras:-0}")"
  echo "  banco no fim: $(gib "$(kb_du /tmp/pg)")"
  echo "  código copiado: $(gib "$(kb_du "$HOME/trabalho")")"
  grep -E '^(anon|file|shmem) ' "$CGROUP/memory.stat" 2>/dev/null \
    | awk '{ printf "  no fim, %s: %.1f GiB\n", $1, $2/1073741824 }'
} >"$SAIDA/medidas.txt" 2>/dev/null
cat "$SAIDA/medidas.txt"
echo "codigo=$rc segundos=$(( $(date +%s) - inicio )) $(tail -1 "$SAIDA/suite.log")" >"$SAIDA/situacao.txt"
cat "$SAIDA/situacao.txt"
# Todas as falhas no log da rodada (04/12/2026): o comentário mostra só as 10
# primeiras causas e a limpeza apaga a saída; sem isto as outras se perdiam.
if [ "$rc" -ne 0 ]; then
  echo "testes que caíram (resumo do pytest):"
  grep -E '^(FAILED|ERROR) ' "$SAIDA/suite.log" | cut -c1-400 | head -300
fi
exit $rc
