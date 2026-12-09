#!/bin/bash
# INSTALA O APLICATIVO «Servidor reserva» (ligar e desligar este Mac como principal).
# O instalar_reserva.sh chama; pode rodar sozinho: bash installer/macos/instalar_aplicativo.sh
# Vai para /Applications (ou ~/Applications, se aquela não for gravável): o Spotlight o acha por
# «Servidor reserva», e ele pode ficar no Dock.
set -euo pipefail
AQUI="$(cd "$(dirname "$0")" && pwd)"
FONTE="$AQUI/Servidor reserva.applescript"
if [ -n "${CG_APLICATIVOS:-}" ]; then
  DESTINO="$CG_APLICATIVOS"          # o teste instala numa pasta dele
else
  DESTINO=/Applications
  [ -w "$DESTINO" ] || DESTINO="$HOME/Applications"
fi
mkdir -p "$DESTINO"
APP="$DESTINO/Servidor reserva.app"
TEMP="$(mktemp -d)"
trap 'rm -rf "$TEMP"' EXIT
osacompile -o "$TEMP/Servidor reserva.app" "$FONTE"
rm -rf "$APP"
mv "$TEMP/Servidor reserva.app" "$APP"
echo "aplicativo instalado: $APP"
