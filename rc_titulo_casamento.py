"""O TÍTULO DO ASSENTO DE CASAMENTO: os dois nubentes, e nunca a filiação.

O DEFEITO, medido em 31/12/2026
    A carga dos `.docx` (13/09/2026) montou `rc_assentos.nome` juntando as DUAS
    PRIMEIRAS PESSOAS do documento. No casamento a segunda é o pai (ou a mãe)
    do primeiro nubente, e 660 assentos ficaram com o título «NUBENTE e PAI DO
    NUBENTE». As pessoas (`rc_pessoas`) entraram certas. O extrator é ferramenta
    de desenvolvimento e não está no repositório: a trava fica no importador,
    por onde toda carga passa.

    Esse título ia ao «NOME:» do teor da certidão e à PARTE do selo.

O QUE MORA AQUI, e só calcula
    `titulo_dos_nubentes`: o título que as pessoas do assento dão;
    `filiacao_no_titulo`: quem é o pai ou a mãe que o título nomeia no lugar
    de um nubente.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from pt_schema import normalizar_nome

ESPECIES = ("CASAMENTO", "CASAMENTO_RELIGIOSO")
NUBENTES = ("NUBENTE1", "NUBENTE2")
#: O acervo antigo tem também `PAI` e `MAE` sem dizer de qual nubente.
FILIACAO = ("PAI_NUBENTE1", "MAE_NUBENTE1", "PAI_NUBENTE2", "MAE_NUBENTE2",
            "PAI", "MAE")


def _texto(valor: Any) -> str:
    return " ".join(str(valor or "").split())


def _papel(pessoa: Mapping[str, Any]) -> str:
    return _texto(pessoa.get("papel")).upper()


def e_casamento(especie: Any) -> bool:
    return _texto(especie).upper() in ESPECIES


def titulo_dos_nubentes(pessoas: Iterable[Mapping[str, Any]]) -> str:
    """«FULANO e SICRANA», ou vazio se não há exatamente um nome para cada um."""
    nomes: dict[str, list[str]] = {papel: [] for papel in NUBENTES}
    for p in pessoas:
        if _papel(p) in nomes and _texto(p.get("nome")):
            nomes[_papel(p)].append(_texto(p.get("nome")))
    if any(len(achados) != 1 for achados in nomes.values()):
        return ""
    return " e ".join(nomes[papel][0] for papel in NUBENTES)


def filiacao_no_titulo(titulo: Any, pessoas: Iterable[Mapping[str, Any]]) -> str:
    """O nome do pai ou da mãe que ocupa um dos lados do título, ou vazio.

    Nubente homônimo do pai não conta: o nome que também é de um nubente (o de
    antes ou o de depois do casamento) está no título por direito próprio.
    """
    alvo = normalizar_nome(titulo) or ""
    lista = list(pessoas)
    dos_nubentes = {normalizar_nome(p.get(campo)) for p in lista
                    if _papel(p) in NUBENTES for campo in ("nome", "nome_pos")}
    for p in lista:
        nome = normalizar_nome(p.get("nome"))
        if _papel(p) not in FILIACAO or not nome or nome in dos_nubentes:
            continue
        if alvo.endswith(f" e {nome}") or alvo.startswith(f"{nome} e "):
            return _texto(p.get("nome"))
    return ""
