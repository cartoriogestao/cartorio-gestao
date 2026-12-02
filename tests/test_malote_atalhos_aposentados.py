"""Os atalhos MALOTE_*.cmd foram aposentados: avisam e não gravam mais nada.

Eles rodavam o código da própria pasta: uma cópia antiga dela gravava na
produção sem dizer quem agiu (docs/IDENTIDADE_DOS_ROBOS.md). O documento do
malote entra pela tela, com a conta de quem faz. O que se guarda: nenhum
atalho chama o Python, e ninguém os recomenda.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
ATALHOS = ("MALOTE_DO_DIA", "MALOTE_CADASTRAR_AGORA", "MALOTE_FRAUDES_APLICAR")


@pytest.mark.parametrize("nome", ATALHOS)
def test_o_atalho_avisa_e_nao_roda_nada(nome):
    cru = (RAIZ / "tools" / f"{nome}.cmd").read_bytes()
    texto = cru.decode("ascii")                  # `.cmd` em ASCII e CRLF
    assert b"\n" not in cru.replace(b"\r\n", b"")
    codigo = [l.strip() for l in texto.lower().splitlines()
              if l.strip() and not l.strip().startswith(("rem ", "echo"))]
    assert codigo == ["@echo off", "chcp 65001 >nul", "pause >nul", "exit /b 1"]
    assert not re.search(r"python|--banco|sqlite|\.py\b", texto.lower())
    assert "aposentado" in texto.lower() and "Processos e malote" in texto


def test_so_ha_estes_tres_atalhos_de_malote():
    achados = {p.stem for p in (RAIZ / "tools").glob("MALOTE_*.cmd")}
    assert achados == set(ATALHOS)


def test_ninguem_manda_rodar_o_atalho():
    """O alerta «malote parado» mandava rodar o MALOTE_CADASTRAR_AGORA."""
    achados = [p.name for p in RAIZ.glob("*.py")
               if any(a in p.read_text(encoding="utf-8", errors="replace") for a in ATALHOS)]
    assert not achados, "código que ainda cita o atalho aposentado: " + ", ".join(achados)
