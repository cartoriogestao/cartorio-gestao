"""A cobrança por voz dos avisos pendentes — o que o Agendador e os atalhos chamam.

    python tools/cobrar_por_voz.py --ensaio         o que falaria agora, sem som
    python tools/cobrar_por_voz.py --testar-som     fala uma frase fixa
    python tools/cobrar_por_voz.py --vozes          as vozes e as caixas de som
    python tools/cobrar_por_voz.py --silenciar 60   cala por uma hora
    python tools/cobrar_por_voz.py --pausar | --retomar
    python tools/cobrar_por_voz.py --tique          a passada de cada minuto

O trabalho mora em `voz_programa.py`; o guia é `docs/COBRANCA_POR_VOZ.md`.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import voz_programa  # noqa: E402

if __name__ == "__main__":
    sys.exit(voz_programa.main(sys.argv[1:]))
