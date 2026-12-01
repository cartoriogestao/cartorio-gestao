"""Os identificadores nacionais do RTD e do RCPJ: confere o NNP e a MN-RTDPJ. SÓ CALCULA.

    python tools/rtdpj_identificadores.py 20261013.00000008-05

FONTE
    Código Nacional de Normas, arts. 256-K e 256-L, acrescidos pelo Provimento
    CN/CNJ 242/2026. O exemplo oficial de cada um está no manual «API de Índices
    de Atos de RTD e RCPJ» (ON-RTDPJ, versão de 26/11/2026, seção 5.3), e os dois
    conferem com esta conta. O teste guarda só o do NNP, que não traz serventia.

O QUE ESTE ARQUIVO NÃO FAZ
    **Não gera NNP nem MN-RTDPJ.** Quem gera é a plataforma nacional (art. 256-K,
    § 1º, e art. 256-L, § 3º). Aqui só se confere o que veio dela.

O DÍGITO (ISO 7064, Módulo 97 Base 10)
    Os caracteres sem pontuação, com letra valendo A=10 … Z=35, seguidos dos dois
    dígitos, dão resto 1 na divisão por 97. A conversão da letra não está no
    Provimento: foi deduzida do exemplo oficial da MN, o único que tem letra.
"""
from __future__ import annotations

import re
import sys
from datetime import date

#: AAAAMMDD.NNNNNNNN-VV — 20 caracteres (art. 256-K, § 2º).
_NNP = re.compile(r"(\d{8})\.(\d{8})-(\d{2})")

#: CCCCCC.TTT.L.NNNNNNNN-VV — 24 caracteres (art. 256-L, § 1º).
_MN = re.compile(r"(\d{6})\.(RTD|RPJ)\.([235678])\.(\d{8})-(\d{2})")

#: O dígito do livro na MN (art. 256-L, § 1º, III), com o tipo a que pertence.
LIVRO_DA_MN = {"2": ("RTD", "B"), "3": ("RTD", "C"), "5": ("RTD", "E"), "6": ("RTD", "F"),
               "7": ("RPJ", "A"), "8": ("RPJ", "B")}


class IdentificadorInvalido(ValueError):
    """O texto não é um identificador nacional válido; a mensagem diz por quê."""


def _confere_97(corpo: str, digitos: str) -> bool:
    numeros = "".join(str(int(c, 36)) for c in corpo)
    return int(numeros + digitos) % 97 == 1


def conferir_nnp(texto: str) -> dict:
    """Lê e confere o NNP. Levanta `IdentificadorInvalido`."""
    m = _NNP.fullmatch((texto or "").strip())
    if not m:
        raise IdentificadorInvalido("O NNP tem a forma AAAAMMDD.NNNNNNNN-VV.")
    dia, sequencial, dv = m.groups()
    try:
        data = date(int(dia[:4]), int(dia[4:6]), int(dia[6:]))
    except ValueError:
        raise IdentificadorInvalido(f"«{dia}» não é uma data.") from None
    if not _confere_97(dia + sequencial, dv):
        raise IdentificadorInvalido("O dígito verificador do NNP não confere.")
    return {"nnp": m.group(0), "data": data.isoformat(), "sequencial": int(sequencial)}


def conferir_mn(texto: str) -> dict:
    """Lê e confere a MN-RTDPJ (o campo `nnm` da API). Levanta `IdentificadorInvalido`."""
    m = _MN.fullmatch((texto or "").strip().upper())
    if not m:
        raise IdentificadorInvalido("A MN-RTDPJ tem a forma CCCCCC.TTT.L.NNNNNNNN-VV.")
    cns, tipo, livro, numero, dv = m.groups()
    if LIVRO_DA_MN[livro][0] != tipo:
        raise IdentificadorInvalido(f"O livro {livro} não é do {tipo}.")
    if not _confere_97(cns + tipo + livro + numero, dv):
        raise IdentificadorInvalido("O dígito verificador da MN-RTDPJ não confere.")
    return {"mn": m.group(0), "cns": cns, "tipo": tipo, "livro": LIVRO_DA_MN[livro][1],
            "numero": int(numero)}


def prioridade(nnp: str) -> tuple[str, int]:
    """A chave de ordem entre títulos: a data e, no dia, o sequencial (art. 256-K, § 3º)."""
    lido = conferir_nnp(nnp)
    return lido["data"], lido["sequencial"]


def main(argv: list[str] | None = None) -> int:
    falhas = 0
    for texto in (sys.argv[1:] if argv is None else argv):
        try:
            print(conferir_nnp(texto) if "-" in texto and len(texto) == 20 else conferir_mn(texto))
        except IdentificadorInvalido as erro:
            falhas += 1
            print(f"{texto}: {erro}", file=sys.stderr)
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
