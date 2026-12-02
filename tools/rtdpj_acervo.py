"""O acervo do RTD e do RCPJ na forma do Anexo II da ITN ON-RTDPJ 01/2026. SÓ LÊ.

    python tools/rtdpj_acervo.py resumo
    python tools/rtdpj_acervo.py consulta --saida consulta.csv
    python tools/rtdpj_acervo.py prazos

A conexão é a do libpq (PGHOST, PGPORT, PGUSER, PGDATABASE e `~/.pgpass`), no
esquema `--esquema`, aberta como só leitura: o banco recusa qualquer gravação.

FONTE
    ITN ON-RTDPJ 01/2026, republicada em 27/11/2026, Anexos I, II e III; Portaria
    ON-RTDPJ 1/2026, art. 5º; Provimento CN/CNJ 242/2026, arts. 5º, 6º e 8º.

É CONSULTA, E NÃO O ARQUIVO DE ENVIO
    O Anexo II não fecha três coisas, e este script não as decide:
      1. o exemplo de sintaxe da Nota 5 («1; livro, 1.1; 500; 3; 15/12/2023»)
         não diz se a palavra «livro» faz parte do valor, nem se há cabeçalho;
      2. na Nota 3, se o número da averbação é o dela no livro ou a ordem dela
         dentro do registro. A consulta traz as duas colunas, lado a lado;
      3. o livro B do RTD numerado mais de uma vez: o Anexo não tem volume.
    Nenhum nome de parte sai daqui.
"""
from __future__ import annotations

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import csv_seguro  # noqa: E402

#: A série da casa -> (especialidade, livro) do Anexo II. O Livro F do RTD entra
#: em «1.3 — Outros Livros de Registro». Indicador não se declara (Nota 1).
LIVRO_DO_ANEXO_II = {"TD_B": ("1", "1.1"), "TD_C": ("1", "1.2"), "TD_F": ("1", "1.3"),
                     "PJ_A": ("2", "2.1"), "PJ_B": ("2", "2.2")}

#: Portaria 1/2026, art. 5º, § 1º. Antes de 2005, de cinco em cinco anos.
FIM_DO_LOTE_1 = date(2027, 5, 23)
INICIO_DOS_LOTES = date(2027, 5, 24)

#: O prazo do primeiro lote, em dias, por classe. **As duas fontes se contradizem**
#: e quem decide é o oficial (com o ON-RTDPJ ou a Corregedoria).
DIAS_DO_LOTE = {"Provimento 242, art. 6º, § 1º": {1: 300, 2: 240, 3: 180},
                "ITN 01/2026, Anexo III": {1: 180, 2: 240, 3: 300}}

COLUNAS = ("especialidade", "livro", "numero_registro", "averbacao_ordem_no_registro",
           "averbacao_numero_no_livro", "data_lavratura", "volume_da_casa", "situacao", "lacunas")

_SQL = """
SELECT r.id AS registro_id, r.serie, r.numero, r.volume, r.situacao, r.natureza,
       (COALESCE(r.requerente_nome, '') <> '') AS tem_nome,
       (COALESCE(r.requerente_documento, '') <> '') AS tem_documento,
       (COALESCE(a.teor, '') <> '') AS tem_teor,
       a.id AS ato_id, a.tipo, a.numero_ordem, a.data_ato
  FROM rg_registros r
  LEFT JOIN rg_atos a ON a.registro_id = r.id
 WHERE r.duplicata_de IS NULL
 ORDER BY r.serie, r.numero NULLS LAST, r.id, a.data_ato, a.id
"""


def lote(dia: date) -> str:
    """O lote da Portaria em que o ato cai."""
    if dia > FIM_DO_LOTE_1:
        return "envio diário"
    if dia.year >= 2020:
        return "lote 1 (2020 a 23/05/2027)"
    inicio = dia.year - dia.year % 5
    ordem = 1 + (2020 - inicio) // 5
    return f"lote {ordem} ({inicio}-{inicio + 4})"


def _data(texto) -> date | None:
    try:
        return date.fromisoformat(str(texto or "")[:10])
    except ValueError:
        return None


def linhas(brutas: list[dict]) -> list[dict]:
    """As linhas do Anexo II, uma por ato, com o que falta em cada uma. SÓ CALCULA."""
    saida: list[dict] = []
    ordem: dict[int, int] = {}
    vezes: dict[tuple, int] = {}
    for b in brutas:
        especialidade, livro = LIVRO_DO_ANEXO_II.get(b["serie"], ("", ""))
        registro = b["tipo"] == "REGISTRO"
        lacunas = []
        if not livro:
            lacunas.append("série sem livro no Anexo II")
        if b["ato_id"] is None:
            lacunas.append("registro sem ato")
        if b["numero"] is None:
            lacunas.append("sem número de registro")
        dia = _data(b["data_ato"])
        if dia is None:
            lacunas.append("sem data de lavratura")
        if b["ato_id"] is None or registro:
            sequencia, no_livro = "0", "0"
        else:
            ordem[b["registro_id"]] = ordem.get(b["registro_id"], 0) + 1
            sequencia = str(ordem[b["registro_id"]])
            no_livro = str(b["numero_ordem"] or "")
            if not no_livro:
                lacunas.append("averbação sem número no livro")
        chave = (especialidade, livro, b["numero"], sequencia)
        if b["numero"] is not None:
            vezes[chave] = vezes.get(chave, 0) + 1
        saida.append({"especialidade": especialidade, "livro": livro,
                      "numero_registro": "" if b["numero"] is None else str(b["numero"]),
                      "averbacao_ordem_no_registro": sequencia,
                      "averbacao_numero_no_livro": no_livro,
                      "data_lavratura": dia.strftime("%d/%m/%Y") if dia else "",
                      "volume_da_casa": b["volume"] or "", "situacao": b["situacao"],
                      "lacunas": lacunas, "_dia": dia, "_bruta": b, "_chave": chave})
    for x in saida:
        if vezes.get(x["_chave"], 0) > 1:
            x["lacunas"].append("número repetido no mesmo livro")
    return saida


def resumo(prontas: list[dict]) -> dict:
    """As contagens por lote, livro e ato, e as dos campos que o Anexo I pede. SÓ CALCULA."""
    por: dict[tuple, int] = {}
    lacunas: dict[str, int] = {}
    campos = {"nome da parte ou denominação": 0, "CPF ou CNPJ": 0, "natureza": 0, "teor": 0}
    for x in prontas:
        b = x["_bruta"]
        chave = (lote(x["_dia"]) if x["_dia"] else "sem data", x["livro"] or b["serie"],
                 b["tipo"] or "sem ato")
        por[chave] = por.get(chave, 0) + 1
        for texto in x["lacunas"]:
            lacunas[texto] = lacunas.get(texto, 0) + 1
        campos["nome da parte ou denominação"] += bool(b["tem_nome"])
        campos["CPF ou CNPJ"] += bool(b["tem_documento"])
        campos["natureza"] += bool((b["natureza"] or "").strip())
        campos["teor"] += bool(b["tem_teor"])
    return {"total": len(prontas), "por_lote_livro_ato": por, "lacunas": lacunas, "campos": campos}


def marcos(dias: int) -> list[tuple[int, date]]:
    """Os quatro marcos do primeiro lote (25, 50, 75 e 100%), em frações iguais do prazo."""
    return [(p, INICIO_DOS_LOTES + timedelta(days=dias * p // 100)) for p in (25, 50, 75, 100)]


def ler(esquema: str) -> list[dict]:
    import psycopg
    from psycopg.rows import dict_row
    with psycopg.connect("", row_factory=dict_row,
                         options="-c default_transaction_read_only=on") as con:
        con.read_only = True
        con.execute("SELECT set_config('search_path', %s, true)", (esquema,))
        return con.execute(_SQL).fetchall()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("acao", choices=("resumo", "consulta", "prazos"))
    ap.add_argument("--esquema", default="producao")
    ap.add_argument("--saida", type=Path)
    a = ap.parse_args(argv)
    if a.acao == "prazos":
        for fonte, classes in DIAS_DO_LOTE.items():
            for classe, dias in classes.items():
                print(f"{fonte} · classe {classe} · {dias} dias · " + " · ".join(
                    f"{p}% até {d:%d/%m/%Y}" for p, d in marcos(dias)))
        return 0
    prontas = linhas(ler(a.esquema))
    if a.acao == "consulta":
        if not a.saida:
            ap.error("a consulta precisa de --saida")
        texto = csv_seguro.gerar(COLUNAS, [
            [x[c] if c != "lacunas" else "; ".join(x[c]) for c in COLUNAS] for x in prontas])
        a.saida.write_text(csv_seguro.BOM + texto, encoding="utf-8", newline="")
        print(f"{len(prontas)} linha(s) em {a.saida}. É consulta: não envie à Central.")
        return 0
    r = resumo(prontas)
    print(f"{r['total']} linha(s)")
    for chave, n in sorted(r["por_lote_livro_ato"].items()):
        print("  " + " · ".join(chave), n)
    print("lacunas:", r["lacunas"] or "nenhuma")
    print("preenchidos:", r["campos"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
