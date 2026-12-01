"""O CPF que a casa já tem e a ficha da pessoa não traz — para o SIRC e a CRC.

    «sim, corrija» — o titular, 01/12/2026 (S010)

O DEFEITO
    A carga só lia o documento da pessoa (`rc_pessoas.documento_*`), que é UM: com
    o RG ou a CNH ali, o CPF ia «ignorado» — e estava no sistema. No óbito, em
    `rc_assentos.cpf_registrado`; no casamento, na habilitação.

A ORDEM
    1. o CPF da ficha. Havendo número declarado CPF na ficha, é ele que vale;
    2. óbito: a coluna `cpf_registrado` do assento;
       casamento: o campo CPF da habilitação deste casamento.
    Se os dois têm CPF e diferem, vai o da ficha e o caso volta em `aviso`.

NA DÚVIDA, NÃO USA — e diz por quê, em `aviso`:
    · dígito que não fecha, ou texto que não é só número;
    · o número é o do RG ou da CNH da própria pessoa: documento de outro tipo
      nunca vira CPF;
    · o número já é o CPF de outra pessoa do mesmo assento;
    · a habilitação não é, com segurança, a deste casamento.

COMO A CASA LIGA A HABILITAÇÃO AO ASSENTO
    `hc_habilitacoes.casamento_assento_id` (a celebração amarrada) e
    `habilitacao_id` no `dados_json` do assento (a tela de lavrar). A ligação
    sozinha não basta: a 1/2026 já foi amarrada a um nascimento, por engano. Os dois
    nomes têm de bater, e o nascimento não pode contradizer. SEM ligação, os dois
    nomes e os dois nascimentos iguais, e uma habilitação só.

Só lê.
"""
from __future__ import annotations

import json
import re
from typing import Any

from bd_nativo import banco
from pt_schema import normalizar_nome
from ri_schema import so_digitos, valida_cpf_cnpj

FICHA, ASSENTO, HABILITACAO = "FICHA", "ASSENTO", "HABILITACAO"
_SO_NUMERO = re.compile(r"[\d\s./-]+")
# Sem a ligação escrita, só a habilitação que chegou a valer.
_HABILITACAO_QUE_VALE = ("HABILITADO", "CELEBRADO")


def _texto(v: Any) -> str:
    return "" if v is None else str(v).strip()


def _valido(numero: Any) -> str:
    """Os onze dígitos do CPF, ou vazio. Letra no campo já não é CPF."""
    bruto = _texto(numero)
    if not _SO_NUMERO.fullmatch(bruto):
        return ""
    n = so_digitos(bruto)
    return n if len(n) == 11 and valida_cpf_cnpj(n) else ""


def _tipo(pessoa: dict) -> str:
    return _texto(pessoa.get("documento_tipo")).upper()


def _declarado(pessoa: dict) -> str:
    """Os dígitos do documento que a ficha diz ser CPF, válidos ou não."""
    return (so_digitos(_texto(pessoa.get("documento_numero")))
            if _tipo(pessoa) == "CPF" else "")


def _escolher(pessoa: dict, outra: Any, outras_pessoas: list[dict], *,
              fonte: str, quem: str, onde: str) -> dict:
    """O CPF que vai, de onde veio e o que conferir. Só calcula."""
    nada = {"cpf": "", "fonte": "", "aviso": ""}
    declarado, bruto = _declarado(pessoa), _texto(outra)
    numero = _valido(bruto)
    if declarado:
        certo = declarado if len(declarado) == 11 and valida_cpf_cnpj(
            declarado) else ""
        saida = {"cpf": certo, "fonte": FICHA if certo else "", "aviso": ""}
        if numero and numero != declarado:
            saida["aviso"] = (
                f"o CPF {quem} na ficha é diferente do que está {onde}. "
                + ("Vai o da ficha" if certo else
                   "O da ficha não fecha o dígito, e nenhum dos dois vai")
                + "; confira qual é o certo")
        return saida
    if not bruto:
        return nada
    if not numero:
        return {**nada, "aviso": f"o CPF {quem} que está {onde} não é um CPF "
                                 "válido, e não vai"}
    if (_tipo(pessoa) not in ("", "CPF")
            and so_digitos(_texto(pessoa.get("documento_numero"))) == numero):
        return {**nada, "aviso": (
            f"o CPF {quem} que está {onde} é o mesmo número do documento "
            f"{_tipo(pessoa)} da ficha, e não vai como CPF; confira")}
    if any(_declarado(o) == numero for o in outras_pessoas):
        return {**nada, "aviso": (
            f"o CPF {quem} que está {onde} é o CPF de outra pessoa do mesmo "
            "assento, e não vai; confira")}
    return {"cpf": numero, "fonte": fonte, "aviso": ""}


def do_falecido(cpf_registrado: Any, falecido: dict,
                outras_pessoas: list[dict] | None = None) -> dict:
    """O CPF do falecido: o da ficha, ou o campo do assento. Só calcula."""
    return _escolher(dict(falecido or {}), cpf_registrado,
                     outras_pessoas or [], fonte=ASSENTO, quem="do falecido",
                     onde="no campo do assento")


# ------------------------------------------------ a habilitação do casamento


def _nasc(v: Any) -> str:
    return _texto(v)[:10]


def _lados(hab: dict, conjuges: dict[int, dict], *,
           exige_nascimento: bool) -> dict[int, int]:
    """Cônjuge do assento -> nubente da habilitação, ou vazio se não é o casal.

    A habilitação pode ter os dois na ordem trocada: o que manda é o nome. Dois
    nomes iguais não dizem quem é quem.
    """
    nomes = {n: normalizar_nome(conjuges[n].get("nome")) or "" for n in (1, 2)}
    da_hab = {n: normalizar_nome(hab.get(f"nubente{n}_nome")) or ""
              for n in (1, 2)}
    if not all(nomes.values()) or nomes[1] == nomes[2]:
        return {}
    if set(nomes.values()) != set(da_hab.values()):
        return {}
    lados = {n: next(m for m in (1, 2) if da_hab[m] == nomes[n])
             for n in (1, 2)}
    for n, m in lados.items():
        a = _nasc(conjuges[n].get("data_nascimento"))
        b = _nasc(hab.get(f"nubente{m}_nascimento"))
        if (exige_nascimento and not (a and b)) or (a and b and a != b):
            return {}
    return lados


def _habilitacao(bd: Any, assento_id: int, conjuges: dict[int, dict]
                 ) -> tuple[dict | None, dict[int, int], str]:
    """(habilitação, lados, por que não se usa) deste casamento. Só lê."""
    if not bd.tem_tabela("hc_habilitacoes"):
        return None, {}, ""
    ligadas = {int(h["id"]): dict(h) for h in bd.ler(
        "SELECT * FROM hc_habilitacoes WHERE casamento_assento_id = %s",
        (int(assento_id),))}
    try:
        dados = json.loads(_texto(bd.valor(
            "SELECT dados_json FROM rc_assentos WHERE id = %s",
            (int(assento_id),))) or "{}")
        hid = int(dados.get("habilitacao_id") or 0)
    except (ValueError, TypeError, AttributeError):
        hid = 0
    if hid and hid not in ligadas:
        h = bd.um("SELECT * FROM hc_habilitacoes WHERE id = %s", (hid,))
        if h:
            ligadas[hid] = dict(h)
    if len(ligadas) > 1:
        return None, {}, "há mais de uma habilitação ligada a este casamento"
    if ligadas:
        h = next(iter(ligadas.values()))
        if h["casamento_assento_id"] not in (None, int(assento_id)):
            return None, {}, ("a habilitação escrita no assento está ligada a "
                              "outro casamento")
        lados = _lados(h, conjuges, exige_nascimento=False)
        if not lados:
            return None, {}, ("o nome ou o nascimento dos nubentes na "
                              "habilitação ligada não é o da ficha")
        return h, lados, ""
    nomes = [normalizar_nome(conjuges[n].get("nome")) for n in (1, 2)]
    if not all(nomes):
        return None, {}, ""
    # A régua é a do PRÓPRIO nome, e não a da coluna normalizada: a consulta
    # só traz os candidatos, e `_lados` decide.
    candidatas = [(dict(h), _lados(dict(h), conjuges, exige_nascimento=True))
                  for h in bd.ler(
                      """SELECT * FROM hc_habilitacoes
                          WHERE (nubente1_nome_norm = %s
                                 AND nubente2_nome_norm = %s)
                             OR (nubente1_nome_norm = %s
                                 AND nubente2_nome_norm = %s)""",
                      (nomes[0], nomes[1], nomes[1], nomes[0]))]
    iguais = [(h, lados) for h, lados in candidatas if lados]
    if len(iguais) > 1:
        return None, {}, ("há mais de uma habilitação com os mesmos nomes e "
                          "nascimentos, e nenhuma está ligada a este casamento")
    if not iguais:
        return None, {}, ""
    h, lados = iguais[0]
    if (h["casamento_assento_id"] is not None
            or _texto(h["situacao"]).upper() not in _HABILITACAO_QUE_VALE):
        return None, {}, ""
    return h, lados, ""


def dos_conjuges(con: Any, assento_id: Any,
                 conjuges: dict[int, dict]) -> dict[int, dict]:
    """O CPF de cada cônjuge: o da ficha, ou o da habilitação. Só lê.

    `conjuges` é `{1: pessoa, 2: pessoa}`, as linhas de `rc_pessoas`.
    """
    conjuges = {n: dict(conjuges.get(n) or {}) for n in (1, 2)}
    hab, lados, porque = None, {}, ""
    if con is not None and assento_id is not None:
        hab, lados, porque = _habilitacao(banco(con), int(assento_id), conjuges)
    saida = {}
    for n in (1, 2):
        quem = f"do {'primeiro' if n == 1 else 'segundo'} cônjuge"
        da_hab = hab.get(f"nubente{lados[n]}_documento") if hab else ""
        saida[n] = _escolher(conjuges[n], da_hab, [conjuges[3 - n]],
                             fonte=HABILITACAO, quem=quem,
                             onde="na habilitação")
        if porque and not _declarado(conjuges[n]):
            saida[n]["aviso"] = (f"o CPF {quem} não está na ficha, e a "
                                 f"habilitação não foi usada: {porque}")
    if saida[1]["cpf"] and saida[1]["cpf"] == saida[2]["cpf"]:
        for n in (1, 2):
            if saida[n]["fonte"] == HABILITACAO:
                saida[n] = {"cpf": "", "fonte": "", "aviso": (
                    "a habilitação traz o mesmo CPF para os dois cônjuges, e "
                    "ele não vai; confira")}
    return saida


def do_assento(con: Any, assento: dict, pessoas: dict[str, dict]
               ) -> dict[str, dict]:
    """O CPF por papel (`FALECIDO`, `NUBENTE1`, `NUBENTE2`), com fonte e aviso.

    A porta das duas cargas. `pessoas` é por papel. Natimorto e nascimento não
    passam por aqui: voltam vazio. Só lê.
    """
    especie = _texto(assento.get("especie") or assento.get("tipo")).upper()
    if especie == "OBITO":
        return {"FALECIDO": do_falecido(
            assento.get("cpf_registrado"), pessoas.get("FALECIDO") or {},
            [p for papel, p in pessoas.items() if papel != "FALECIDO"])}
    if especie in ("CASAMENTO", "CASAMENTO_RELIGIOSO"):
        achados = dos_conjuges(
            con, assento.get("assento_id") or assento.get("id"),
            {n: pessoas.get(f"NUBENTE{n}") or {} for n in (1, 2)})
        return {f"NUBENTE{n}": achados[n] for n in (1, 2)}
    return {}


def avisos(achados: dict[str, dict]) -> list[str]:
    """O que conferir, sem repetir a frase. Só calcula."""
    return list(dict.fromkeys(a["aviso"] for a in achados.values()
                              if a["aviso"]))
