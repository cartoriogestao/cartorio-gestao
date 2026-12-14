#!/bin/bash
# A SINCRONIA DA RESERVA, de 5 em 5 minutos (LaunchAgent). Nesta ordem:
#   1. a pasta de arquivos do principal → a cópia local (sem apagar nada daqui), e as pastas
#      configuradas fora dela (`reserva.py pastas`);
#   2. o esquema: tabela ou coluna nova de uma versão nova do principal entra antes das linhas
#      (sem isto a réplica para na primeira linha que as usa);
#   3. o programa: a etiqueta que o principal publicou, só com o esquema já igual
#      (`reserva.py versao`);
#   4. os segredos da pasta de dados (`reserva.py chaves`: o pacote cifrado para este Mac);
#   5. a situação da réplica, anotada em sincronia.log — o `situacao` sai 1 se atrasou ou
#      perdeu a ligação com o principal, e este script sai com o mesmo código: é o que o
#      launchd mostra em `launchctl list` (coluna do meio) e o que a conferência lê.
# Depois de assumir (CG_MODO_RESERVA=0) não há de onde copiar: a rodada só faz a VOLTA
# AUTOMÁTICA (ordem do oficial, 11/12/2026) — quando o Windows responde há 10 minutos seguidos,
# o Mac devolve a ele o que gravou e volta a ser reserva (`reserva.py volta-automatica`). Um
# desligar que parou no meio é tentado de novo na rodada seguinte; conflito nos atos fica para
# o oficial (contingencia/volta-parada-por-conflito.txt).
set -uo pipefail
# A pasta da instalação: este script mora em <pasta>/sistema/installer/macos.
PASTA="$(cd "$(dirname "$0")/../../.." && pwd)"
LOG="$PASTA/sincronia.log"
set -a; source "$PASTA/reserva.env"; set +a
export PGPASSFILE="${PGPASSFILE:-$HOME/.pgpass}"
PY="$PASTA/venv/bin/python"; FERRAMENTA="$PASTA/sistema/tools/reserva.py"
agora() { date "+%Y-%m-%d %H:%M:%S"; }
avisar() { /usr/bin/osascript -e "display notification \"$1\" with title \"Servidor reserva\"" >/dev/null 2>&1 || true; }
if [ "${CG_MODO_RESERVA:-0}" != "1" ] || [ -e "${CARTORIO_GESTAO_DATA:-$PASTA}/contingencia/volta-em-andamento" ]; then
  VOLTA="$("$PY" "$FERRAMENTA" volta-automatica 2>&1)"
  CODIGO_DA_VOLTA=$?
  if [ -n "$VOLTA" ]; then
    printf '%s\n' "$VOLTA" > "$PASTA/logs/volta-automatica-$(date +%Y%m%d-%H%M%S).log"
    echo "$(agora) $(printf '%s' "$VOLTA" | grep -E '^(volta automática|PRONTO|PAROU|Recuso)' | tr '\n' ' ' | cut -c1-400)" >>"$LOG"
  fi
  case "$CODIGO_DA_VOLTA" in
    0) printf '%s' "$VOLTA" | grep -q '^PRONTO' && avisar "O Windows voltou: o Mac devolveu o que gravou e é a reserva de novo." ;;
    3) printf '%s' "$VOLTA" | grep -q 'volta automática' && avisar "A volta ao Windows parou num conflito: o Mac só lê. Ver contingencia/plano-da-volta." ;;
    *) avisar "A volta ao Windows não terminou (código $CODIGO_DA_VOLTA): tenta de novo em 5 minutos." ;;
  esac
  exit "$CODIGO_DA_VOLTA"
fi

# 1. os arquivos (a senha do compartilhamento fica nas Chaves do macOS: ver o roteiro)
if [ -n "${CG_RESERVA_SMB:-}" ]; then
  PONTO="$PASTA/principal-arquivos"
  mkdir -p "$PONTO" "$CG_RESERVA_ARQUIVOS"
  if ! mount | grep -q " on $PONTO "; then
    mount_smbfs "$CG_RESERVA_SMB" "$PONTO" 2>>"$LOG" || echo "$(agora) arquivos: não montei $CG_RESERVA_SMB" >>"$LOG"
  fi
  if mount | grep -q " on $PONTO "; then
    # -rt sem --delete: o que sumiu do principal continua aqui (a cópia é de segurança).
    rsync -rt --partial --exclude '~$*' --exclude '*.tmp' "$PONTO/" "$CG_RESERVA_ARQUIVOS/" 2>>"$LOG" \
      || echo "$(agora) arquivos: a cópia parou com erro (ver acima)" >>"$LOG"
  fi
fi

# 1b. as pastas configuradas FORA da pasta de arquivos (cada uma do seu compartilhamento)
"$PY" "$FERRAMENTA" pastas >>"$LOG" 2>&1 || echo "$(agora) pastas: falhou" >>"$LOG"

# 2. o esquema, 3. a versão do programa, 4. as chaves e 5. a situação
"$PY" "$FERRAMENTA" esquema --aplicar >>"$LOG" 2>&1 || echo "$(agora) esquema: falhou" >>"$LOG"
"$PY" "$FERRAMENTA" versao >>"$LOG" 2>&1 || echo "$(agora) versao: falhou" >>"$LOG"
"$PY" "$FERRAMENTA" chaves >>"$LOG" 2>&1 || echo "$(agora) chaves: falhou" >>"$LOG"
# `replica-ligada.txt`: a última vez que a réplica foi vista com ligação. Sem ele, o
# `situacao` sabe que está sem ligação, mas não desde quando.
SITUACAO="$("$PY" "$FERRAMENTA" situacao --estado "$PASTA/replica-ligada.txt" 2>&1)"
CODIGO_DA_SITUACAO=$?
echo "$(agora) $(printf '%s' "$SITUACAO" | tr '\n' ' ')" >>"$LOG"
# o log não cresce sem fim: fica com as últimas 5000 linhas
tail -n 5000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
exit "$CODIGO_DA_SITUACAO"
