"""Anti-vazamento COMMIT A COMMIT: confere cada objeto novo do intervalo base..HEAD.

POR QUE (03/12/2026, T045). O `anti_vazamento.py --modo git` olha so a arvore
final. A fila e os blocos passaram a mesclar por merge commit, e entao TODOS os
commits de cada PR ficam alcancaveis a partir da main publica, inclusive o
commit que pos um dado pessoal e foi apagado no seguinte. O gitleaks confere
commit a commit, mas so segredos: nao conhece a deny-list nem CPF/CNS.

O QUE CONFERE no intervalo `base..HEAD` (tudo o que HEAD alcanca e a base nao):
  - CONTEUDO: cada blob novo, listado por `git rev-list --objects`. Entram os
    blobs de todos os commits, intermediarios e de merge (a resolucao de
    conflito vira blob novo). O blob e lido cru com `git cat-file --batch`:
    sem filtro do `.gitattributes`, sem textconv, sem hook;
  - CAMINHO: cada caminho que aparece na arvore de algum commit do intervalo e
    nao existe na arvore da base (inclusive o arquivo proibido pelo nome);
  - MENSAGEM de cada commit;
  - AUTOR e COMMITTER (nome e e-mail), crus, sem `.mailmap`. Por padrao isto e
    so AVISO (sai a contagem, o codigo de saida nao muda): hoje o e-mail dos
    commits da conta casa com uma entrada da deny-list, e todo commit acusaria.
    Com `--autor-bloqueia` o achado em autor/committer tambem reprova; ligar
    quando o e-mail dos commits passar ao noreply (decisao do titular).
Os detectores sao os do `anti_vazamento.py` (`varrer_texto`, `arquivo_proibido`):
deny-list, CPF/CNPJ com DV valido, CNS em contexto, selo TJMA, perfil do
Windows. Valem as mesmas excecoes: caminhos de fixture (`CAMINHOS_IGNORADOS`),
documentos ficticios declarados e so as extensoes de texto varridas. A excecao
de caminho vale pelo caminho do blob: um blob so e pulado se TODOS os caminhos
em que aparece no intervalo forem de excecao. O arquivo proibido pelo nome e
apontado mesmo dentro das pastas de excecao (ex.: `ci/denylist.local.txt`
versionado por engano).

O LOG DO ACTIONS E PUBLICO. Um achado imprime so o SHA curto (do commit ou do
blob), o tipo do detector e o lugar (conteudo, mensagem, autor, committer,
caminho). Nunca o termo, o trecho, o numero da entrada da deny-list nem o
caminho do arquivo.

O DETECTOR VEM DA MAIN. Na CI este arquivo roda do checkout da main; o ramo
testado (PR ou bloco) e so o repositorio passado em `--repo`, lido por `git`.
Nada do ramo e importado nem executado.

USO
    python ci/anti_vazamento_commits.py --repo CAMINHO --base origin/main [--head HEAD]
        [--denylist-local ARQUIVO] [--autor-bloqueia]
Sai com 0 (limpo), 1 (achado) ou 2 (erro de uso, do git ou interno).
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from . import anti_vazamento as AV
else:  # rodado como script: o motor e o arquivo vizinho, nunca o do diretorio corrente
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import anti_vazamento as AV  # noqa: E402

RAIZ_DETECTOR = Path(__file__).resolve().parent.parent

# O que o log mostra no lugar do tipo interno do motor.
NOMES_DOS_TIPOS = {"DENYLIST": "deny-list"}

LUGARES_DE_PESSOA = ("autor", "committer")

RX_PESSOA = re.compile(rb"^(.*) <(.*)> \d+ [+-]\d{4}$")

# Sem objeto de substituicao (refs/replace) nem config de sistema: o git le o
# repositorio como ele e.
_AMBIENTE_GIT = {**os.environ, "GIT_NO_REPLACE_OBJECTS": "1", "GIT_TERMINAL_PROMPT": "0",
                 "LC_ALL": "C"}


class ErroDoGit(Exception):
    pass


@dataclass(frozen=True)
class Achado:
    objeto: str          # SHA do commit ou do blob
    tipo: str            # nome do detector, como sai no log
    lugar: str           # conteudo | mensagem | autor | committer | caminho
    commit: str = ""     # para blob e caminho: o primeiro commit do intervalo que o traz

    def __str__(self) -> str:
        if self.lugar == "conteúdo":
            quem = f"blob {self.objeto[:12]} (commit {self.commit[:12]})"
        else:
            quem = f"commit {self.objeto[:12]}"
        return f"ACHADO {quem} [{self.tipo}] em {self.lugar}"


def _tipo(tipo_do_motor: str) -> str:
    return NOMES_DOS_TIPOS.get(tipo_do_motor, tipo_do_motor)


def _git(repo: Path, *args: str, entrada: bytes | None = None) -> bytes:
    r = subprocess.run(["git", "-C", str(repo), *args], input=entrada,
                       capture_output=True, env=_AMBIENTE_GIT)
    if r.returncode != 0:
        # So o subcomando: a mensagem do git pode repetir um caminho.
        raise ErroDoGit(f"git {args[0]} falhou (codigo {r.returncode})")
    return r.stdout


def _texto(dado: bytes) -> str:
    return dado.decode("utf-8", errors="replace")


def _resolver(repo: Path, rev: str) -> str:
    return _texto(_git(repo, "rev-parse", "--verify", "--quiet", "--end-of-options",
                       f"{rev}^{{commit}}")).strip()


# ------------------------------------------------------------ leitura do git

def _ler_objetos(repo: Path, shas: list[str]) -> dict[str, tuple[str, bytes]]:
    """`git cat-file --batch`: tipo e conteudo cru de cada SHA."""
    if not shas:
        return {}
    saida = _git(repo, "cat-file", "--batch", entrada=("\n".join(shas) + "\n").encode())
    out: dict[str, tuple[str, bytes]] = {}
    pos = 0
    while pos < len(saida):
        fim = saida.index(b"\n", pos)
        cabeca = saida[pos:fim].split()
        if len(cabeca) != 3:
            raise ErroDoGit("git cat-file devolveu objeto ausente")
        sha, tipo, tamanho = cabeca[0].decode(), cabeca[1].decode(), int(cabeca[2])
        out[sha] = (tipo, saida[fim + 1: fim + 1 + tamanho])
        pos = fim + 1 + tamanho + 1
    return out


def _tipos_e_tamanhos(repo: Path, shas: list[str]) -> dict[str, tuple[str, int]]:
    if not shas:
        return {}
    saida = _git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)",
                 entrada=("\n".join(shas) + "\n").encode())
    out = {}
    for linha in _texto(saida).splitlines():
        partes = linha.split()
        if len(partes) != 3:   # `<sha> missing`: objeto ausente nao passa calado
            raise ErroDoGit("git cat-file devolveu objeto ausente")
        out[partes[0]] = (partes[1], int(partes[2]))
    return out


def _arvore(repo: Path, commit: str) -> list[tuple[str, str]]:
    """(sha do blob, caminho) de cada arquivo da arvore do commit."""
    saida = _git(repo, "ls-tree", "-r", "-z", "--full-tree", commit)
    out = []
    for item in saida.split(b"\0"):
        if not item:
            continue
        meta, caminho = item.split(b"\t", 1)
        _modo, tipo, sha = meta.split()
        if tipo == b"blob":
            out.append((sha.decode(), _texto(caminho)))
    return out


def _pessoas_e_mensagem(cru: bytes) -> tuple[list[tuple[str, str, str]], str]:
    """Do objeto commit cru: [(lugar, nome, e-mail)] e a mensagem."""
    cabecalho, _, mensagem = cru.partition(b"\n\n")
    pessoas = []
    for linha in cabecalho.split(b"\n"):
        for rotulo, lugar in ((b"author ", "autor"), (b"committer ", "committer")):
            if linha.startswith(rotulo):
                m = RX_PESSOA.match(linha[len(rotulo):])
                if m:
                    pessoas.append((lugar, _texto(m.group(1)), _texto(m.group(2))))
                else:
                    pessoas.append((lugar, _texto(linha[len(rotulo):]), ""))
    return pessoas, _texto(mensagem)


def _ficticios_do_ramo(repo: Path, head: str) -> set[str]:
    """A lista de ficticios no HEAD testado (dado lido por git, nao executado).
    Somada a da main, para que um PR possa declarar um documento ficticio novo."""
    alvo = f"{head}:{AV.FICTICIOS.as_posix()}"
    r = subprocess.run(["git", "-C", str(repo), "cat-file", "blob", alvo],
                       capture_output=True, env=_AMBIENTE_GIT)
    return AV.ficticios_do_texto(_texto(r.stdout)) if r.returncode == 0 else set()


# ------------------------------------------------------------ varredura

def varrer_intervalo(repo: Path, base: str, head: str = "HEAD", *,
                     denylist: list | None = None,
                     ficticios: set[str] | None = None) -> tuple[list[Achado], dict]:
    """Todos os achados de `base..head`. Devolve (achados, estatisticas)."""
    repo = Path(repo)
    sha_base = _resolver(repo, base)
    sha_head = _resolver(repo, head)
    if not sha_base or not sha_head:
        raise ErroDoGit("base ou head nao e um commit deste repositorio")
    ficticios = set(ficticios or set())
    denylist = denylist or []

    def detectar(texto: str) -> list:
        return AV.varrer_texto(texto, denylist=denylist, ficticios=ficticios)

    # Commits do intervalo, do mais antigo ao mais novo (todos os pais, merges inclusive).
    commits = _texto(_git(repo, "rev-list", "--reverse", "--topo-order", sha_head,
                          f"^{sha_base}")).split()
    # Objetos novos: o que HEAD alcanca e a base nao.
    listados = _texto(_git(repo, "rev-list", "--objects", "--no-object-names", sha_head,
                           f"^{sha_base}")).split()
    tipos = _tipos_e_tamanhos(repo, listados)
    blobs_novos = {sha: tam for sha, (tipo, tam) in tipos.items() if tipo == "blob"}

    # Caminhos de cada blob novo e caminhos novos, pela arvore de cada commit.
    caminhos_da_base = {c for _s, c in _arvore(repo, sha_base)}
    caminhos_do_blob: dict[str, set[str]] = {}
    commit_do_blob: dict[str, str] = {}
    caminhos_novos: dict[str, str] = {}
    for commit in commits:
        for sha, caminho in _arvore(repo, commit):
            if sha in blobs_novos:
                caminhos_do_blob.setdefault(sha, set()).add(caminho)
                commit_do_blob.setdefault(sha, commit)
            if caminho not in caminhos_da_base:
                caminhos_novos.setdefault(caminho, commit)

    achados: list[Achado] = []

    # 1. Conteudo dos blobs novos.
    a_ler = []
    for sha, tamanho in blobs_novos.items():
        caminhos = caminhos_do_blob.get(sha, set())
        validos = [c for c in caminhos if not AV._ignorado(c)]
        if caminhos and not validos:
            continue  # so aparece em caminho de excecao
        if not any(Path(c).suffix.lower() in AV.EXTENSOES_VARRIDAS for c in validos):
            continue  # nao e arquivo de texto varrido (mesma regra da arvore)
        if tamanho > AV.TAMANHO_MAXIMO:
            achados.append(Achado(sha, "ARQUIVO_GRANDE", "conteúdo", commit_do_blob.get(sha, "")))
            continue
        a_ler.append(sha)
    for sha, (_tipo_obj, dado) in _ler_objetos(repo, a_ler).items():
        for a in detectar(_texto(dado)):
            achados.append(Achado(sha, _tipo(a.tipo), "conteúdo", commit_do_blob.get(sha, "")))

    # 2. Caminhos novos.
    for caminho, commit in caminhos_novos.items():
        if AV.arquivo_proibido(caminho):
            achados.append(Achado(commit, "ARQUIVO_PROIBIDO", "caminho", commit))
        if AV._ignorado(caminho):
            continue
        for a in detectar(caminho):
            achados.append(Achado(commit, _tipo(a.tipo), "caminho", commit))

    # 3. Mensagem, autor e committer de cada commit.
    for commit, (_tipo_obj, cru) in _ler_objetos(repo, commits).items():
        pessoas, mensagem = _pessoas_e_mensagem(cru)
        for a in detectar(mensagem):
            achados.append(Achado(commit, _tipo(a.tipo), "mensagem", commit))
        for lugar, nome, email in pessoas:
            for campo in (nome, email):
                for a in detectar(campo):
                    achados.append(Achado(commit, _tipo(a.tipo), lugar, commit))

    # Um achado por (objeto, tipo, lugar): o log nao precisa de cada ocorrencia.
    unicos = list(dict.fromkeys(achados))
    estat = {"base": sha_base, "head": sha_head, "commits": len(commits),
             "blobs": len(blobs_novos), "caminhos": len(caminhos_novos)}
    return unicos, estat


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        # Sem a mensagem nem o traceback: podem repetir trecho ou caminho.
        print("ERRO: erro interno da varredura (sem detalhe, o log e publico)")
        return 2


def _main(argv: list[str] | None) -> int:
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001, S110
            pass
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo", default=".", help="repositorio testado (so lido por git)")
    p.add_argument("--base", default="origin/main",
                   help="o intervalo e base..head (padrao: origin/main)")
    p.add_argument("--head", default="HEAD")
    p.add_argument("--denylist-local",
                   help="arquivo da deny-list; sem ele, ci/denylist.local.txt do detector "
                        "ou $CG_DENYLIST_LOCAL")
    p.add_argument("--autor-bloqueia", action="store_true",
                   help="achado em autor/committer reprova (padrao: so aviso com a contagem)")
    a = p.parse_args(argv)
    repo = Path(a.repo).resolve()
    deny = AV.denylist_ativa(RAIZ_DETECTOR, Path(a.denylist_local) if a.denylist_local else None)
    fict = AV.carregar_ficticios(RAIZ_DETECTOR / AV.FICTICIOS)
    try:
        fict |= _ficticios_do_ramo(repo, a.head)
        achados, estat = varrer_intervalo(repo, a.base, a.head, denylist=deny, ficticios=fict)
    except ErroDoGit as erro:
        print(f"ERRO: {erro}")
        return 2
    print(f"intervalo {estat['base'][:12]}..{estat['head'][:12]}: {estat['commits']} commit(s), "
          f"{estat['blobs']} blob(s) novo(s), {estat['caminhos']} caminho(s) novo(s) | "
          f"deny-list: {len(deny)} entrada(s) | ficticios: {len(fict)}")
    if not deny:
        print("AVISO: sem deny-list local (--denylist-local ou $CG_DENYLIST_LOCAL) — "
              "so os detectores genericos rodaram.")
    if not a.autor_bloqueia:
        de_pessoa = [ach for ach in achados if ach.lugar in LUGARES_DE_PESSOA]
        achados = [ach for ach in achados if ach.lugar not in LUGARES_DE_PESSOA]
        if de_pessoa:
            contagem = Counter(ach.tipo for ach in de_pessoa)
            # `::warning::` vira anotacao no resumo do run; so contagens.
            print(f"::warning::AVISO (nao reprova sem --autor-bloqueia): "
                  f"{len({ach.objeto for ach in de_pessoa})} commit(s) com achado em "
                  f"autor/committer — " + ", ".join(f"{k}={v}" for k, v in sorted(contagem.items())))
    for ach in achados:
        print(ach)
    por_tipo = Counter(ach.tipo for ach in achados)
    print("RESUMO:", ", ".join(f"{k}={v}" for k, v in sorted(por_tipo.items())) or "limpo")
    return 1 if achados else 0


if __name__ == "__main__":
    raise SystemExit(main())
