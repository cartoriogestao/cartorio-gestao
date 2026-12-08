#!/bin/bash
# LIGAR E DESLIGAR ESTE MAC COMO SERVIDOR PRINCIPAL. É o que o aplicativo «Servidor reserva»
# chama (installer/macos/Servidor reserva.applescript); serve também no Terminal.
#
#   principal.sh estado              a primeira linha diz PRINCIPAL ou RESERVA; as outras, o porquê
#   principal.sh ligar LIGAR         o Windows caiu: este Mac assume (o emergencia.sh)
#   principal.sh desligar DESLIGAR   o Windows voltou: o Mac transmite a ele tudo o que gravou,
#                                    confere e volta a ser reserva (reserva.py desligar)
#
# Cada ação grava o que fez em logs/principal-<ação>-<data>.log.
set -uo pipefail
PASTA="${CG_RESERVA_PASTA:-$HOME/Library/Application Support/CartorioGestao}"
ENV="$PASTA/reserva.env"
[ -f "$ENV" ] || { echo "RESERVA"; echo "não achei $ENV: este Mac não tem o servidor reserva instalado"; exit 2; }
set -a; source "$ENV"; set +a
export PGPASSFILE="${PGPASSFILE:-$HOME/.pgpass}"
PY="$PASTA/venv/bin/python"
FERRAMENTA="$PASTA/sistema/tools/reserva.py"
CONT="${CARTORIO_GESTAO_DATA:-$PASTA}/contingencia"
MARCADOR="$CONT/marco.txt"
DATA="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$PASTA/logs"

modo() { if [ "${CG_MODO_RESERVA:-1}" = "0" ]; then echo PRINCIPAL; else echo RESERVA; fi; }
endereco() { echo "http://${CG_RESERVA_HOST:-este-mac}:${CG_PORTA_PRINCIPAL:-8765}"; }

case "${1:-estado}" in
  estado)
    if [ "$(modo)" = "PRINCIPAL" ]; then
      echo "PRINCIPAL"
      echo "Este Mac é o servidor principal: os balcões lançam nele."
      [ -f "$MARCADOR" ] && echo "Assumiu em $(stat -f '%Sm' -t '%d/%m/%Y %H:%M' "$(cat "$MARCADOR")" 2>/dev/null || echo '?')."
      echo "Endereço pelo Tailscale: $(endereco)"
      echo "O servidor Windows NÃO pode lançar enquanto isso."
    else
      echo "RESERVA"
      echo "Este Mac é a reserva: copia o Windows e só consulta."
      if [ -e "$CONT/volta-em-andamento" ]; then
        echo "ATENÇÃO: um desligar parou no meio. O Windows e o Mac estão só lendo."
        echo "Ligar devolve o lançamento ao Mac; desligar de novo tenta terminar a volta."
      fi
      tail -n 1 "$PASTA/sincronia.log" 2>/dev/null | cut -c1-200
    fi
    ;;

  ligar)
    [ "${2:-}" = "LIGAR" ] || { echo "Uso: $0 ligar LIGAR"; exit 2; }
    if [ "$(modo)" = "PRINCIPAL" ] && [ ! -e "$CONT/volta-em-andamento" ]; then
      echo "Este Mac já é o principal. Nada a fazer."; exit 0
    fi
    LOG="$PASTA/logs/principal-ligar-$DATA.log"
    mkdir -p "$CONT"
    # O marco (a cópia do Mac na hora em que assume) é o que o desligar compara com o Windows.
    # Uma contingência que ainda não voltou guarda o marco dela: religar não o troca.
    if [ -f "$MARCADOR" ]; then
      export CG_DESPEJO="$CONT/religar-$DATA.dump"
    else
      export CG_DESPEJO="$CONT/assumir-$DATA.dump"
    fi
    {
      echo "$(date '+%d/%m/%Y %H:%M:%S') LIGAR: este Mac assume como principal"
      /bin/bash "$PASTA/sistema/installer/macos/emergencia.sh" ASSUMIR
    } 2>&1 | tee "$LOG"
    CODIGO=${PIPESTATUS[0]}
    if [ "$CODIGO" = "0" ]; then
      [ -f "$MARCADOR" ] || printf '%s\n' "$CG_DESPEJO" > "$MARCADOR"
      rm -f "$CONT/volta-em-andamento"
      echo
      echo "PRONTO. Os balcões entram por $(endereco) (pelo Tailscale)."
      echo "Não ligue o serviço do Cartório Gestão no Windows enquanto o Mac lança."
    else
      echo
      echo "PAROU (código $CODIGO). Nada além do que está acima foi feito. Registro: $LOG"
    fi
    exit "$CODIGO"
    ;;

  desligar)
    [ "${2:-}" = "DESLIGAR" ] || { echo "Uso: $0 desligar DESLIGAR"; exit 2; }
    LOG="$PASTA/logs/principal-desligar-$DATA.log"
    {
      echo "$(date '+%d/%m/%Y %H:%M:%S') DESLIGAR: o Mac devolve ao Windows o que gravou"
      "$PY" "$FERRAMENTA" desligar --confirmo DESLIGAR
    } 2>&1 | tee "$LOG"
    CODIGO=${PIPESTATUS[0]}
    echo
    case "$CODIGO" in
      0) echo "PRONTO. Os balcões voltam ao servidor Windows. Registro: $LOG" ;;
      2) echo "NÃO COMEÇOU: nada foi mexido (o motivo está acima). Registro: $LOG" ;;
      *) echo "PAROU no meio (código $CODIGO): o Windows e o Mac estão só lendo, e nada se perdeu."
         echo "Para os balcões voltarem a lançar no Mac: abra o aplicativo e escolha Ligar."
         echo "Registro: $LOG" ;;
    esac
    exit "$CODIGO"
    ;;

  *)
    echo "Uso: $0 estado | ligar LIGAR | desligar DESLIGAR"; exit 2 ;;
esac
