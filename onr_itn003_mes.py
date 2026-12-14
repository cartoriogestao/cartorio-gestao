"""A COMPETÊNCIA DA ITN 003: os atos de um mês, o arquivo que deles sai e o que fica de fora.

    python onr_itn003_mes.py --de 2026-03 --ate 2026-11 --saida <pasta> [--complemento <arq.json>]

O DSN vem de `CG_PG_DSN`, e a conexão abre **só para leitura** (`read_only`): este módulo não grava
nada no banco. O que sai é arquivo na pasta indicada — nunca envio. Quem sobe o JSON no Mapa
(Gerenciador de Imóveis › Imóvel › Upload de arquivo) é o oficial.

O QUE ENTRA NA COMPETÊNCIA
    Os atos (`ri_atos`) com `data_ato` no mês, e as aberturas de matrícula (`ri_matriculas`) com
    `data_abertura` no mês. A data do ato é a do registro ou averbação; a do título não existe no
    sistema (`ri_atos` não tem `data_instrumento`, relatório RI007, §3.3).

O QUE FICA DE FORA, E POR QUÊ (cada caso sai na lista com o motivo)
    * a matrícula está em `onr_ir_fichas_fora` (fora da circunscrição, decisão do titular de 10/12);
    * a matrícula aberta pelo sistema ainda sem selo da abertura (regra do titular de 04/12: só vai
      matrícula selada), e o ato lavrado pelo sistema sem selo;
    * o ato que o selador recusou e ninguém autorizou (`cancelado` sem averbação que o cancele) — não
      foi praticado. O ato cancelado DEPOIS por outra averbação foi praticado e continua na competência;
    * o que o Anexo III não pede (urbano comum; hipoteca, penhor, constrição, cancelamento de garantia);
    * a abertura de matrícula: o leiaute pede `tipo_ato` e `numero_ato` (Registro/Averbação e «R.1»)
      também na abertura, e não diz o que pôr quando a abertura não é um R nem um Av. Fica como
      pendência até o ONR responder; o ato (R/Av) praticado na matrícula nova vai normalmente.

PENDÊNCIA não é erro: é o ato que o Anexo III pede e que não sai porque falta dado. A planilha diz o
campo; quem lê o título preenche o complemento ({"atos": {"<id do ato>": {...}}, "partes": {...}}).

PostgreSQL nativo, pelo `bd_nativo`.
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

import cpf_cnpj as CC
import csv_seguro
import onr_itn003 as ITN
import onr_ir_json as J
from bd_nativo import banco

ABERTA_NO_SISTEMA = "MANUAL"


@dataclass
class Competencia:
    ano: int
    mes: int
    itens: list[dict] = field(default_factory=list)
    #: Uma linha de controle por ato ou abertura (`_linha`), em cada destino.
    vao: list[dict] = field(default_factory=list)
    pendentes: list[dict] = field(default_factory=list)
    fora: list[dict] = field(default_factory=list)
    #: O modelo de complemento: o que falta, por ato e por parte, com o contexto para quem preencher.
    a_completar: dict = field(default_factory=lambda: {"atos": {}, "partes": {}})

    @property
    def rotulo(self) -> str:
        return f"{self.ano:04d}-{self.mes:02d}"


def _limites(ano: int, mes: int) -> tuple[str, str]:
    return f"{ano:04d}-{mes:02d}-01", f"{ano:04d}-{mes:02d}-{calendar.monthrange(ano, mes)[1]:02d}"


def _settings(db) -> dict:
    return {r["key"]: r["value"] for r in db.ler("SELECT key, value FROM settings")}


def _fichas_fora(db) -> set[str]:
    if not db.tem_tabela("onr_ir_fichas_fora"):
        return set()
    return {str(r["numero"]).strip() for r in db.ler("SELECT numero FROM onr_ir_fichas_fora")}


def _linha(tipo: str, ato: Mapping[str, Any] | None, m: Mapping[str, Any], motivos: list[str],
           avisos: list[str] | None = None) -> dict:
    return {
        "tipo": tipo,
        "ato_id": ato.get("id") if ato else "",
        "matricula": f"{m.get('numero') or ''}{('-' + str(m['complemento'])) if m.get('complemento') else ''}",
        "rural_urbano": m.get("rural_urbano") or "",
        "ato": ITN.numero_do_ato(str(ato.get("tipo") or ""), ato.get("numero") or 0) if ato else "abertura",
        "data": (ato or {}).get("data_ato") or m.get("data_abertura") or "",
        "natureza": " ".join(str((ato or {}).get("natureza_titulo") or "").split())[:120],
        "origem": (ato or m).get("origem") or "",
        "motivos": " | ".join(motivos),
        "avisos": " | ".join(avisos or []),
    }


def ler_complemento(bruto: Mapping[str, Any] | None) -> tuple[dict, dict]:
    """O complemento preenchido: some o campo vazio (`null`) e o que começa por «_» (contexto do modelo).

    Campo fora de `CAMPOS_DO_ATO`/`CAMPOS_DA_PARTE` recusa o complemento inteiro: o complemento só
    acrescenta o que falta, e um nome errado sumiria calado.
    """
    def limpo(grupo: str, permitidos: frozenset) -> dict:
        saida: dict[str, dict] = {}
        for chave_, campos in ((bruto or {}).get(grupo) or {}).items():
            valores = {k: v for k, v in (campos or {}).items() if not k.startswith("_") and v is not None}
            estranhos = set(valores) - permitidos
            if estranhos:
                raise ValueError(f"complemento de {grupo} {chave_}: campo que não se completa: {sorted(estranhos)}")
            if valores:
                saida[str(chave_)] = valores
        return saida
    return limpo("atos", ITN.CAMPOS_DO_ATO), limpo("partes", ITN.CAMPOS_DA_PARTE)


def _anotar(modelo: dict, a: Mapping[str, Any], m: Mapping[str, Any], pessoas: list[Mapping[str, Any]],
            precisa: Mapping[str, Any]) -> None:
    """Põe no modelo os campos que faltam, em branco, com o que ajuda a achá-los no título."""
    if precisa.get("ato"):
        modelo["atos"][str(a["id"])] = {
            "_matricula": m.get("numero"), "_ato": ITN.numero_do_ato(str(a.get("tipo") or ""), a.get("numero") or 0),
            "_data": a.get("data_ato"), "_natureza": " ".join(str(a.get("natureza_titulo") or "").split())[:160],
            **{c: None for c in sorted(precisa["ato"])}}
    por_id = {str(p.get("id")): p for p in pessoas}
    for pid, campos in (precisa.get("partes") or {}).items():
        p = por_id.get(pid, {})
        linha = modelo["partes"].setdefault(pid, {
            "_nome": p.get("nome"), "_documento": p.get("documento_numero"), "_papel": p.get("papel"),
            "_matricula": m.get("numero"), "_qualificacao": " ".join(str(p.get("qualificacao") or "").split())[:300]})
        doc = CC.so_digitos(p.get("documento_numero"))
        iguais = sorted({str(q.get("id")) for q in pessoas if q.get("proprietario_ativo") == 1 and doc
                         and CC.so_digitos(q.get("documento_numero")) == doc and str(q.get("id")) != pid}, key=int)
        if iguais and p.get("proprietario_ativo") == 1:
            linha.setdefault("_mesma_pessoa_nas_partes", iguais)
        for c in sorted(campos):
            linha.setdefault(c, None)


def _matricula_fora(m: Mapping[str, Any], fora: set[str]) -> str:
    numero = str(m.get("numero") or "").strip()
    if numero in fora:
        return "matrícula fora da circunscrição (onr_ir_fichas_fora)"
    if (str(m.get("origem") or "").upper() == ABERTA_NO_SISTEMA and not str(m.get("selo_abertura_texto") or "").strip()
            and str(m.get("tipo_ficha") or "").upper() != "ACERVO"):
        return "matrícula aberta no sistema sem selo da abertura (só vai matrícula selada)"
    if not str(m.get("livro_norm") or "").startswith("2"):
        return f"a ficha não é do Livro 2 (livro «{m.get('livro_norm') or ''}»)"
    return ""


def competencia(con, ano: int, mes: int, *, complemento: Mapping[str, Any] | None = None) -> Competencia:
    """Os atos do mês, separados em: vão no arquivo, pendentes (falta dado) e fora (não vão)."""
    db = banco(con)
    casa, faltam = J.serventia_de(_settings(db))
    if casa is None:
        raise ValueError("A configuração da serventia está incompleta: " + "; ".join(faltam))
    fora = _fichas_fora(db)
    de, ate = _limites(ano, mes)
    comp_atos, comp_partes = ler_complemento(complemento)
    saida = Competencia(ano, mes)

    atos = db.ler(
        """SELECT a.id, a.matricula_id, a.tipo, a.numero, a.data_ato, a.natureza_titulo, a.protocolo,
                  a.prenotacao, a.teor, a.cancelado, a.cancelado_por_ato_id, a.motivo_cancelamento,
                  a.origem, a.selo_texto
             FROM ri_atos a
            WHERE a.data_ato >= %s AND a.data_ato <= %s
            ORDER BY a.data_ato, a.matricula_id, a.tipo, a.numero""", (de, ate + "￿"))
    mats = {r["id"]: r for r in db.ler(
        "SELECT * FROM ri_matriculas WHERE id = ANY(%s)", ([a["matricula_id"] for a in atos],))} if atos else {}

    for a in atos:
        m = mats[a["matricula_id"]]
        motivo = _matricula_fora(m, fora)
        if not motivo and int(a.get("cancelado") or 0) and not a.get("cancelado_por_ato_id"):
            motivo = "ato recusado pelo selador e não autorizado: não foi praticado"
        if not motivo and str(a.get("origem") or "").upper() == ABERTA_NO_SISTEMA and not str(a.get("selo_texto") or "").strip():
            motivo = "ato lavrado no sistema sem selo"
        if motivo:
            saida.fora.append(_linha("ato", a, m, [motivo]))
            continue
        uniao = ITN.parece_da_uniao(a.get("natureza_titulo"), a.get("teor"))
        tipo_imovel = ITN.RURAL if ITN.chave(m.get("rural_urbano")) in ("r", "rural") else (
            ITN.URBANO if ITN.chave(m.get("rural_urbano")) in ("u", "urbano", "urbana") else None)
        classe = ITN.classificar(a["tipo"], a.get("natureza_titulo"), a.get("teor"), tipo_imovel=tipo_imovel,
                                 uniao=uniao)
        comp = {"ato": comp_atos.get(str(a["id"])) or {}, "partes": comp_partes}
        if classe.fora and not comp["ato"].get("ato"):
            saida.fora.append(_linha("ato", a, m, [classe.fora]))
            continue
        if tipo_imovel is None:
            saida.pendentes.append(_linha("ato", a, m, ["a ficha não diz se o imóvel é urbano ou rural"]))
            continue
        partes = db.ler("SELECT * FROM ri_partes WHERE ato_id = %s ORDER BY id", (a["id"],))
        donos = db.ler(
            """SELECT p.*, x.data_ato AS data_aquisicao
                 FROM ri_partes p LEFT JOIN ri_atos x ON x.id = p.ato_id
                WHERE p.matricula_id = %s AND p.proprietario_ativo = 1 ORDER BY p.id""", (m["id"],))
        textos = [m.get("teor")] + [r["teor"] for r in db.ler(
            """SELECT teor FROM ri_atos WHERE matricula_id = %s AND id <> %s
                  AND coalesce(data_ato, '') <= %s ORDER BY tipo, numero""", (m["id"], a["id"], a["data_ato"] or ""))]
        r = ITN.montar_item(a, m, partes, donos, casa, classe=classe, textos_da_matricula=textos, complemento=comp)
        if r.item is None:
            saida.pendentes.append(_linha("ato", a, m, r.faltas, r.avisos))
            _anotar(saida.a_completar, a, m, partes + donos, r.precisa)
        else:
            saida.itens.append(r.item)
            saida.vao.append(_linha("ato", a, m, [], r.avisos))

    for m in db.ler("SELECT * FROM ri_matriculas WHERE data_abertura >= %s AND data_abertura <= %s "
                    "ORDER BY data_abertura, numero", (de, ate + "￿")):
        motivo = _matricula_fora(m, fora)
        rural = ITN.chave(m.get("rural_urbano")) in ("r", "rural")
        if not motivo and not rural and not ITN.parece_da_uniao(m.get("teor")):
            motivo = "abertura de imóvel urbano que não é da União: o Anexo III não a pede"
        if motivo:
            saida.fora.append(_linha("abertura", None, m, [motivo]))
        else:
            saida.pendentes.append(_linha("abertura", None, m, [
                "abertura de matrícula: o leiaute pede tipo_ato e numero_ato e não diz o que pôr na abertura "
                "(pergunta ao ONR); o R/Av da matrícula nova vai como ato"]))
    return saida


COLUNAS = ("tipo", "ato_id", "matricula", "rural_urbano", "ato", "data", "natureza", "origem", "motivos", "avisos")


def csv_da_lista(linhas: list[dict]) -> str:
    return csv_seguro.gerar(COLUNAS, ([linha.get(c, "") for c in COLUNAS] for linha in linhas))


def gravar(comp: Competencia, casa: J.Serventia, pasta: Path) -> dict:
    """Grava o JSON (quando há ato que vá) e a planilha do resto. Devolve o resumo do mês."""
    pasta.mkdir(parents=True, exist_ok=True)
    base = f"ITN003_{casa.cns}_{comp.rotulo}"
    resumo: dict[str, Any] = {
        "competencia": comp.rotulo, "vao": len(comp.itens), "pendentes": len(comp.pendentes), "fora": len(comp.fora),
        "arquivo": None, "sha256": None,
    }
    if comp.itens:
        conteudo = ITN.arquivo_json(comp.itens, casa)
        (pasta / f"{base}.json").write_bytes(conteudo)
        resumo.update(arquivo=f"{base}.json", sha256=ITN.sha256(conteudo))
    (pasta / f"{base}_lista.csv").write_text(
        "﻿" + csv_da_lista(comp.vao + comp.pendentes + comp.fora), encoding="utf-8")
    return resumo


def _meses(de: str, ate: str) -> list[tuple[int, int]]:
    a1, m1 = (int(x) for x in de.split("-"))
    a2, m2 = (int(x) for x in ate.split("-"))
    saida = []
    while (a1, m1) <= (a2, m2):
        saida.append((a1, m1))
        a1, m1 = (a1 + 1, 1) if m1 == 12 else (a1, m1 + 1)
    return saida


def main(argv: list[str] | None = None) -> int:  # pragma: no cover - linha de comando
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--de", required=True)
    ap.add_argument("--ate", required=True)
    ap.add_argument("--saida", required=True, type=Path)
    ap.add_argument("--complemento", type=Path)
    args = ap.parse_args(argv)
    import psycopg
    from psycopg.rows import dict_row
    complemento = json.loads(args.complemento.read_text(encoding="utf-8")) if args.complemento else None
    with psycopg.connect(os.environ["CG_PG_DSN"], row_factory=dict_row) as con:
        con.read_only = True
        casa, faltam = J.serventia_de(_settings(banco(con)))
        if casa is None:
            print("Configuração incompleta: " + "; ".join(faltam), file=sys.stderr)
            return 2
        resumos = []
        modelo: dict = {"atos": {}, "partes": {}}
        for ano, mes in _meses(args.de, args.ate):
            comp = competencia(con, ano, mes, complemento=complemento)
            resumos.append(gravar(comp, casa, args.saida))
            modelo["atos"].update(comp.a_completar["atos"])
            for pid, campos in comp.a_completar["partes"].items():
                modelo["partes"].setdefault(pid, {}).update(campos)
            print(json.dumps(resumos[-1], ensure_ascii=False))
    (args.saida / "resumo.json").write_text(json.dumps(resumos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.saida / "complemento_a_preencher.json").write_text(
        json.dumps(modelo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
