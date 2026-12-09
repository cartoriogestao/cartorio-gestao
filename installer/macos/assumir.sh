#!/bin/bash
# O assumir passou a ser o botão de emergência: trava o principal se ele
# responder, desliga a réplica, despeja a reserva e só então promove.
# Uso: assumir.sh ASSUMIR
set -euo pipefail
# Pelo bash, e não direto: a atualização do programa pode trazer o emergencia.sh sem a
# permissão de executar (08/12/2026: «Permission denied» na hora da queda).
exec /bin/bash "$(cd "$(dirname "$0")" && pwd)/emergencia.sh" "$@"
