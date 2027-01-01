"""CORRIGE O TÍTULO DOS CASAMENTOS IMPORTADOS com o pai no lugar do nubente.

O DEFEITO está contado em `rc_titulo_casamento.py`: a carga de 13/09/2026 pôs
em `rc_assentos.nome` o primeiro nubente e o pai (ou a mãe) dele. As pessoas
estão certas, e é delas que o título certo sai.

COMO SE USA
    1. Simulação, que é o padrão e não grava nada:
         python tools/titulos_dos_casamentos_importados.py --relatorio antes_depois.tsv
       Mostra o total, a assinatura do conjunto e, no TSV, o antes e o depois.
    2. Gravação, só com o sim do titular, repetindo o que a simulação mostrou:
         python tools/titulos_dos_casamentos_importados.py --confirmar \\
             --esperados <o total> --assinatura <a da simulação>
    3. `--separar ids.txt` (um id de assento por linha) deixa de fora os que a
       pessoa resolve antes: nubente que na própria ficha difere do livro. Vai
       igual na simulação e na gravação; sem ele a assinatura não bate.

O QUE ELE GARANTE
    - Só toca em casamento ATIVO vindo da carga (`origem='IMPORTACAO'`) cujo
      título nomeia pai ou mãe de nubente, e só na coluna `nome`.
    - Sem os dois nubentes cadastrados não adivinha: lista para o livro.
    - O que foi separado não é tocado, e sai no relatório com o antes e o depois.
    - Total ou assinatura diferentes da simulação: recusa, e nada é gravado.
    - Antes de gravar tira a cópia do banco e um JSON com o título de cada um.
    - Grava tudo numa transação só e reconta no fim: se sobrar título errado,
      desfaz tudo. Rodar de novo não acha nada a corrigir.

A auditoria usa ação própria, e não a da ficha corrigida: a pessoa não mudou de
nome, e nada tem de ir à CRC nem ao SIRC, que leem os nubentes das pessoas.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import banco_pg  # noqa: E402
import identidade_do_robo as IDR  # noqa: E402
import pasta_das_copias as COPIAS  # noqa: E402
import rc_titulo_casamento as TITULO  # noqa: E402
from bd_nativo import banco as abrir_banco  # noqa: E402

ORIGEM = "IMPORTACAO"
ACAO = "RCPN_TITULO_DO_CASAMENTO_CORRIGIDO"
AGENTE = "tools/titulos_dos_casamentos_importados.py"
TRAVA = "rc_assentos.titulo_do_casamento"
COLUNAS = ("id", "especie", "livro", "termo", "matricula", "antes", "depois")


class Recusa(RuntimeError):
    """O banco não está como a simulação mostrou. Nada foi gravado."""


def ler_separados(arquivo: str | Path | None) -> frozenset[int]:
    """Os ids a deixar de fora, um por linha. Linha que não é id recusa tudo."""
    if not arquivo:
        return frozenset()
    linhas = Path(arquivo).read_text(encoding="utf-8-sig").split("\n")
    ids = [x.strip() for x in linhas if x.strip()]
    ruins = [x for x in ids if not (x.isascii() and x.isdigit())]
    if ruins or not ids:
        raise Recusa(f"{arquivo}: cada linha é o id de um assento, e só. "
                     "Nada foi gravado.")
    return frozenset(int(x) for x in ids)


def _levantar(bd, *, travar: bool = False,
              separar: frozenset[int] = frozenset()) -> dict:
    """Os títulos com a filiação no lugar do nubente. SÓ LÊ."""
    assentos = bd.ler(
        "SELECT id, especie, livro_volume, numero, matricula, nome"
        "  FROM rc_assentos WHERE especie = ANY(%s) AND origem = %s"
        "   AND COALESCE(situacao, 'ATIVO') = 'ATIVO' ORDER BY id"
        + (" FOR UPDATE" if travar else ""), (list(TITULO.ESPECIES), ORIGEM))
    pessoas: dict[int, list[dict]] = {}
    for p in bd.ler(
            "SELECT assento_id, papel, nome, nome_pos FROM rc_pessoas"
            " WHERE assento_id = ANY(%s) ORDER BY ordem, id",
            ([a["id"] for a in assentos],)):
        pessoas.setdefault(int(p["assento_id"]), []).append(p)
    corrigir, listar, separados = [], [], []
    for a in assentos:
        dele = pessoas.get(int(a["id"]), [])
        if not TITULO.filiacao_no_titulo(a["nome"], dele):
            continue
        linha = {"id": int(a["id"]), "especie": a["especie"],
                 "livro": a["livro_volume"], "termo": a["numero"],
                 "matricula": a["matricula"], "antes": a["nome"],
                 "depois": TITULO.titulo_dos_nubentes(dele)}
        if not linha["depois"]:
            listar.append(linha)
        elif linha["id"] in separar:
            separados.append(linha)
        else:
            corrigir.append(linha)
    base = json.dumps([[x["id"], x["antes"], x["depois"]] for x in corrigir],
                      ensure_ascii=False)
    return {"casamentos": len(assentos), "corrigir": corrigir, "listar": listar,
            "separados": separados,
            "assinatura": hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]}


def medir(caminho: Path, *, separar: frozenset[int] = frozenset()) -> dict:
    """A simulação. Não grava."""
    con = banco_pg.conectar(str(caminho))
    try:
        return _levantar(abrir_banco(con), separar=separar)
    finally:
        con.rollback()
        con.close()


def _conferir(m: dict, esperados: int, assinatura: str) -> None:
    if len(m["corrigir"]) != esperados or m["assinatura"] != assinatura:
        raise Recusa(
            f"O banco tem {len(m['corrigir'])} título(s) a corrigir, assinatura "
            f"{m['assinatura']}; o pedido era {esperados}, {assinatura}. "
            "Simule de novo. Nada foi gravado.")


def aplicar(caminho: Path, *, esperados: int, assinatura: str,
            separar: frozenset[int] = frozenset()) -> dict:
    """Grava. Confere o conjunto antes da cópia e de novo sob a trava."""
    caminho = Path(caminho)
    _conferir(medir(caminho, separar=separar), esperados, assinatura)
    agora = datetime.now()
    copia = COPIAS.destino_da_copia(caminho.with_name(
        f"{caminho.stem}.antes-dos-titulos-{agora:%Y%m%d-%H%M%S}{caminho.suffix}"),
        caminho)
    banco_pg.copiar_para_arquivo(caminho, copia)
    con = banco_pg.conectar(str(caminho))
    try:
        bd = abrir_banco(con)
        bd.travar(TRAVA)
        m = _levantar(bd, travar=True, separar=separar)
        _conferir(m, esperados, assinatura)
        anterior = copia.with_suffix(".titulos.json")
        anterior.write_text(json.dumps(m["corrigir"], ensure_ascii=False, indent=1),
                            encoding="utf-8")
        for x in m["corrigir"]:
            mudou = bd.escrever(
                "UPDATE rc_assentos SET nome=%s WHERE id=%s AND nome=%s RETURNING id",
                (x["depois"], x["id"], x["antes"]))
            if len(mudou) != 1:
                raise Recusa(f"O assento {x['id']} mudou no meio. Nada foi gravado.")
            IDR.registrar(
                bd, ts=agora.isoformat(timespec="seconds"), user_id=None,
                username="titulos_dos_casamentos_importados", action=ACAO,
                entity_type="rc_assentos", entity_id=x["id"],
                details={"titulo_errado": x["antes"], "titulo_certo": x["depois"],
                         "copia": anterior.name},
                agente=AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)
        depois = _levantar(bd, separar=separar)
        if (depois["corrigir"] or depois["listar"] != m["listar"]
                or depois["separados"] != m["separados"]):
            raise Recusa("A conferência do fim não fechou. Nada foi gravado.")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()
    return {"gravados": len(m["corrigir"]), "listar": m["listar"],
            "copia": copia, "anterior": anterior}


def gravar_relatorio(m: dict, destino: Path) -> None:
    with Path(destino).open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(("situacao", *COLUNAS))
        for situacao, linhas in (("CORRIGIR", m["corrigir"]),
                                 ("SEPARADO", m["separados"]),
                                 ("CONFERIR NO LIVRO", m["listar"])):
            w.writerows([situacao, *(x[c] for c in COLUNAS)] for x in linhas)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--banco",
                   default=r"C:\ProgramData\CartorioGestao\cartorio_gestao.sqlite3")
    p.add_argument("--relatorio", help="grava o antes e o depois neste TSV")
    p.add_argument("--separar", help="arquivo com os ids a deixar de fora")
    p.add_argument("--confirmar", action="store_true", help="grava no banco")
    p.add_argument("--esperados", type=int, help="o total que a simulação mostrou")
    p.add_argument("--assinatura", help="a assinatura que a simulação mostrou")
    args = p.parse_args(argv)
    if args.confirmar and (args.esperados is None or not args.assinatura):
        p.error("--confirmar pede --esperados e --assinatura, os da simulação")

    try:
        separar = ler_separados(args.separar)
    except Recusa as erro:
        print(f"RECUSADO: {erro}")
        return 1
    m = medir(Path(args.banco), separar=separar)
    print(f"casamentos da carga ........ {m['casamentos']}")
    print(f"títulos a corrigir ......... {len(m['corrigir'])}")
    print(f"separados .................. {len(m['separados'])}")
    print(f"a conferir no livro ........ {len(m['listar'])}")
    print(f"assinatura do conjunto ..... {m['assinatura']}")
    for x in m["listar"]:
        print(f"   falta nubente: assento {x['id']}, termo {x['termo']}")
    if args.relatorio:
        gravar_relatorio(m, Path(args.relatorio))
        print(f"antes e depois em {args.relatorio}")
    if not args.confirmar:
        print("\nSIMULAÇÃO: nada foi alterado.")
        return 0
    try:
        r = aplicar(Path(args.banco), esperados=args.esperados,
                    assinatura=args.assinatura, separar=separar)
    except Recusa as erro:
        print(f"\nRECUSADO: {erro}")
        return 1
    print(f"\nGRAVADO: {r['gravados']} título(s).")
    print(f"Cópia do banco: {r['copia']}")
    print(f"Títulos anteriores: {r['anterior']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
