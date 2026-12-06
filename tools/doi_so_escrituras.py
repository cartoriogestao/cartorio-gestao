"""Do arquivo da DOI já gerado, um arquivo só com as declarações de um serviço,
corrigidas — para importar à mão no DOI-Web.

POR QUE EXISTE — a DOI de 11/2026 (05/12/2026)
    O arquivo do mês saiu com as escrituras e o RI juntos. O DOI-Web gravou as
    quatro declarações do RI e recusou as três escrituras como INAPTAS: o CNM,
    que é só do RI, e o `tipoImovel` inteiro. Regerar o mês trocaria o arquivo
    da tela e traria de volta o RI já gravado. Esta ferramenta pega as MESMAS
    declarações do arquivo gerado, passa cada uma pelo `ri_doi.no_layout_do_doiweb`
    corrigido e confere contra o schema do DOI-Web antes de escrever.

O QUE NÃO FAZ
    Não lê nem escreve banco, não toca na remessa da tela e não fala com a
    Receita. Lê um arquivo e escreve outro, ao lado, sem sobrescrever nada.

USO
    python tools/doi_so_escrituras.py DOI_<cns>_<AAAAMM>.json
    python tools/doi_so_escrituras.py DOI_<cns>_<AAAAMM>.json --servico 2 --saida outro.json

O relatório diz o sha256 do arquivo lido (compare com o da tela da DOI) e,
por declaração, o NOME dos campos tirados ou convertidos — nunca os valores.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ri_doi  # noqa: E402

NOMES = {"1": "escrituras", "2": "registro-de-imoveis", "3": "rtd"}


def validar_arquivo(conteudo: Any) -> list[str]:
    """O arquivo da DOI como o DOI-Web o confere: o schema (`ri_doi_layout.json`)
    e, em cada declaração, o campo que depende do serviço. Texto ou dict."""
    doc = json.loads(conteudo) if isinstance(conteudo, (str, bytes)) else conteudo
    erros = ri_doi.validar_no_schema(doc)
    declaracoes = doc.get("declaracoes") if isinstance(doc, dict) else None
    for i, reg in enumerate(declaracoes if isinstance(declaracoes, list) else []):
        if isinstance(reg, dict):
            erros += [f"/declaracoes/{i}: {x}" for x in ri_doi.conferir_servico(reg)]
    return erros


def declaracoes_do_servico(conteudo: Any, servico: str = ri_doi.TIPO_SERVICO_NOTARIAL
                           ) -> tuple[dict, list[dict]]:
    """Do arquivo JÁ GERADO, só as declarações de um serviço, já corrigidas.

    Para o mês em que parte do arquivo passou no DOI-Web e parte não — a DOI
    de 11/2026: as quatro do RI foram gravadas, e as três escrituras voltaram
    INAPTAS. Regerar o mês trocaria o arquivo da tela e repetiria o RI; aqui
    as MESMAS declarações do arquivo gerado passam outra vez pelo
    `ri_doi.no_layout_do_doiweb` corrigido, e nada mais muda nelas.

    Devolve `({"declaracoes": [...]}, mudanças)`, uma mudança por declaração:
    `{"indice", "folha", "tirados", "virou_texto"}`, com o NOME dos campos e
    nunca o valor — o relatório pode ir para a tela ou para o terminal.
    """
    doc = json.loads(conteudo) if isinstance(conteudo, (str, bytes)) else conteudo
    saida, mudancas = [], []
    for i, reg in enumerate(doc.get("declaracoes") or []):
        if ri_doi.codigo_de_tabela(reg.get("tipoServico")) != str(servico):
            continue
        novo = ri_doi.no_layout_do_doiweb(reg)
        tirados = sorted(set(reg) - set(novo))
        virou = sorted(k for k in novo if k in reg and type(reg[k]) is not type(novo[k]))
        for lado in ("alienantes", "adquirentes"):
            for j, (a, b) in enumerate(zip(reg.get(lado) or [], novo.get(lado) or [])):
                tirados += [f"{lado}[{j}].{k}" for k in sorted(set(a) - set(b))]
                virou += [f"{lado}[{j}].{k}" for k in b
                          if k in a and type(a[k]) is not type(b[k])]
        saida.append(novo)
        mudancas.append({"indice": i, "folha": novo.get("folha"),
                         "tirados": tirados, "virou_texto": virou})
    return {"declaracoes": saida}, mudancas


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("entrada", type=Path, help="arquivo da DOI gerado pelo sistema")
    ap.add_argument("--servico", default=ri_doi.TIPO_SERVICO_NOTARIAL,
                    choices=sorted(NOMES), help="tipoServico (1 = Notarial, o padrão)")
    ap.add_argument("--saida", type=Path, default=None,
                    help="arquivo a escrever (padrão: ao lado, com o sufixo do serviço)")
    a = ap.parse_args(argv)

    bruto = a.entrada.read_bytes()
    saida = a.saida or a.entrada.with_name(
        f"{a.entrada.stem}_{NOMES[a.servico]}.json")
    if saida.resolve() == a.entrada.resolve():
        print("A saída não pode ser o próprio arquivo gerado.", file=sys.stderr)
        return 2
    if saida.exists():
        print(f"{saida} já existe; nada foi escrito. Apague-o ou use --saida.",
              file=sys.stderr)
        return 2

    print(f"lido: {a.entrada.name}  sha256 {hashlib.sha256(bruto).hexdigest()}")
    doc, mudancas = declaracoes_do_servico(bruto.decode("utf-8"), a.servico)
    if not doc["declaracoes"]:
        print(f"Nenhuma declaração de tipoServico {a.servico} no arquivo.", file=sys.stderr)
        return 1
    for m in mudancas:
        print(f"  declaração {m['indice'] + 1} (folha {m['folha']}): "
              f"tirados {m['tirados'] or '—'}; viraram texto {m['virou_texto'] or '—'}")

    erros = validar_arquivo(doc)
    if erros:
        print("O arquivo corrigido ainda não passa no schema do DOI-Web; "
              "nada foi escrito:", file=sys.stderr)
        for e in erros:
            print(f"  {e}", file=sys.stderr)
        return 1

    # O mesmo formato de `notas_doi.gerar_carga`, o do arquivo da tela.
    conteudo = json.dumps(doc, ensure_ascii=False, indent=2)
    saida.write_text(conteudo, encoding="utf-8")
    print(f"escrito: {saida}  ({len(doc['declaracoes'])} declarações, sha256 "
          f"{hashlib.sha256(conteudo.encode('utf-8')).hexdigest()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
