"""As conferências contra a produção — fora da suíte desde 04/12/2026.

O QUE MORA AQUI
    Testes que leem dado real da casa, só para leitura: o acervo do E-Ofício e o
    banco antigo em `C:\\ProgramData\\CartorioGestao`, o contrato do selador que
    veio com ele, e arquivos reais do oficial em `~/Downloads` (CENPROT, edital,
    instrumentos assinados). Na CI e no Mac eles pulavam; no servidor do
    cartório, `RODAR_SUITE_COMPLETA.cmd` os rodava a cada vez, lendo dado pessoal
    real e podendo imprimi-lo na mensagem de falha (relatório de adequação da
    suíte, achado S3). A pasta fica fora do `testpaths` do `pytest.ini`: a
    suíte não os coleta mais.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS
    python -m pytest tools/conferencias_de_producao -q -p no:cacheprovider
    python -m pytest tools/conferencias_de_producao/<arquivo>.py -q -p no:cacheprovider

Os testes da regra, com dado de mentira, continuam em `tests/`; os ajudantes
(bancos de teste, constantes medidas) são importados de lá, para não haver
duas cópias. Por isso a pasta `tests/` entra no caminho de import.

A REDE FICA NO LOOPBACK também aqui: a mesma trava da suíte (`tests/trava_de_rede.py`).
Nada destas conferências precisa de rede.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
for _pasta in (str(RAIZ / "tests"), str(RAIZ)):
    if _pasta not in sys.path:
        sys.path.insert(0, _pasta)

import trava_de_rede as _trava_de_rede  # noqa: E402

_trava_de_rede.ligar()
