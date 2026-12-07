#!/bin/bash
# RELIGA A CHAVE DA SUÍTE (07/12/2026) — o app o chama com a senha (ou o Touch ID) do Mac.
#
# O instalador copia este roteiro para a pasta do root; o app só roda ESSA cópia, que o
# usuário não pode trocar. Ele só religa o serviço da chave:
#   - tira o «desativado» (launchctl enable) e o sobe de novo (bootstrap, ou kickstart);
#   - não mexe no teto da VM, no executor nem na VM: quem os liga ou desliga é a chave.
# A pasta do pedido, se tiver sumido, o próprio controlador refaz (com a última escolha).
set -euo pipefail
ROTULO="br.cartoriogestao.ci-chave"
PROGRAMA="/Library/Application Support/CartorioGestao/chave-da-suite"
PLIST="/Library/LaunchDaemons/$ROTULO.plist"

[ "$(id -u)" -eq 0 ] || { echo "Precisa da senha de administrador."; exit 1; }
if [ ! -f "$PLIST" ] || [ ! -f "$PROGRAMA/controlador.py" ]; then
  echo "A chave não está instalada neste Mac: rode ci/chave/instalar_chave.sh com sudo."
  exit 2
fi
launchctl enable "system/$ROTULO"
if launchctl print "system/$ROTULO" >/dev/null 2>&1; then
  launchctl kickstart -k "system/$ROTULO"
else
  launchctl bootstrap system "$PLIST"
fi
echo "A chave voltou."
