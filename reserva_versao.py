"""A VERSÃO DO PROGRAMA VAI PARA A RESERVA — a mesma que está no principal.

O banco, os arquivos e os segredos já chegam sozinhos. O programa não: uma versão
nova no Windows ficava no Mac até alguém fazer `git pull` e rodar o instalador.
Código novo em cima de esquema velho quebra tela, então a sincronia só troca o
programa depois que `reserva.py esquema` deixou as tabelas iguais.

COMO VAI
    - O principal, ao subir, grava o número em `settings.sistema_versao`. A réplica
      leva essa linha como leva qualquer outra.
    - A sincronia do Mac lê o número. Se for o mesmo, não faz nada. Se o Mac estiver
      à frente, não desce. Se o esquema ainda não chegou, espera.
    - Se o principal está mais novo e o esquema já é o dele, baixa o pacote `.cgu`
      da release `vX.Y.Z` (não o `main`, que pode estar na frente da casa), confere
      a assinatura do oficial contra a chave desta instalação e monta a versão nova
      sobre uma cópia da atual. Pacote sem assinatura que confira não entra.
    - A chave (`chaves_de_atualizacao.json`) não vem em pacote nenhum: fica como
      está, e pacote que tente trocá-la é recusado. Sem ela, o sistema cairia no
      modo de transição e aceitaria pacote sem assinatura.
    - O `venv` fica do lado de fora. Se `requirements.txt` mudou, instala, e só
      então reinicia o serviço.

O QUE ISTO NÃO FAZ
    Não instala a primeira vez: o Mac precisa desta sincronia já no ar. Não pega
    correção que o principal esteja rodando sem release publicada.

QUANDO A RESERVA FICOU PARA TRÁS — 02/12/2026
    O pacote traz só o que mudou desde o `min_version` dele. Reserva mais velha que
    isso (3.7.21 com o pacote da 3.7.23, que parte da 3.7.22) ficava parada para
    sempre, repetindo o mesmo erro a cada 5 min. Agora:
    - sobe passo a passo pelas releases intermediárias, todas montadas numa pasta à
      parte, e troca uma vez só, já na versão do principal;
    - se falta a release intermediária (houve a etiqueta v3.7.22, mas não a
      release), monta a árvore pelo COMMIT que o manifesto assinado declara
      (`source_commit`), baixada do GitHub por esse SHA — e não pela etiqueta, que
      quem tem push move. O cabeçalho do tarball tem de dizer o mesmo commit, e
      cada arquivo do pacote assinado tem de bater, SHA-256 a SHA-256, com o da
      árvore. Pacote sem `source_commit`: não monta. Arquivo que não bate: recusa.
      O que a árvore nova não tem mais só sai se estava na etiqueta da versão
      local (era do repositório) E se a cópia daqui é igual à dela; o resto da
      pasta é desta instalação e fica.
    - o mesmo motivo de não trocar não se repete no log a cada passada.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

CHAVE = "sistema_versao"
VERSAO_RE = re.compile(r"^\d+(?:\.\d+){1,3}$")
REPOSITORIO = "cartoriogestao/cartorio-gestao"
HOSPEDES = frozenset({"github.com", "objects.githubusercontent.com",
                      "release-assets.githubusercontent.com"})
# O tarball da etiqueta sai só daqui. É outro conjunto, e não um a mais em
# HOSPEDES: o `.cgu` continua aceito só de onde sempre veio.
HOSPEDES_DA_ETIQUETA = frozenset({"codeload.github.com"})
TAMANHO_MAXIMO = 100 * 1024 * 1024
ARQUIVO_DAS_CHAVES = "chaves_de_atualizacao.json"
PREFIXO_RE = re.compile(r"[A-Za-z0-9.]{1,80}")
PASTAS_DE_FORA = (".git", "venv", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache")
IGNORAR_NA_COPIA = shutil.ignore_patterns(*PASTAS_DE_FORA)
# Releases intermediárias que a sincronia sobe numa passada. Mais que isso é
# reserva esquecida há muito tempo: fica para a atualização à mão.
MAX_DEGRAUS = 10
# A etiqueta é o repositório inteiro (testes e documentos inclusive).
ETIQUETA_MAX_ARQUIVOS = 20_000
ETIQUETA_MAX_BYTES = 500 * 1024 * 1024
# Erros do download que passam sozinhos: o link assinado do GitHub vencido
# («HTTP Error 618: jwt:expired»), limite de pedidos e o servidor de lá fora do ar.
HTTP_DE_PASSAGEM = frozenset({408, 425, 429, 500, 502, 503, 504, 618})
# O mesmo motivo de não trocar volta ao log no máximo uma vez a cada hora.
REPETIR_A_CADA = 3600


COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")


class SemPublicacao(ValueError):
    """Não há release (ou etiqueta) com esse número no GitHub."""


def validar_versao(versao: str) -> str:
    texto = (versao or "").strip()
    if not VERSAO_RE.fullmatch(texto):
        raise ValueError(f"versão fora do formato: {versao!r}")
    return texto


def versao_em_tupla(versao: str) -> tuple[int, ...]:
    return tuple(int(parte) for parte in validar_versao(versao).split("."))


def decisao(local: str, principal: str, esquema_ok: bool) -> str:
    """em_dia, sem_publicacao, recua, espera ou aplicar.

    `espera` vem antes de `aplicar`: o código novo só entra quando a tabela nova
    já está na reserva. `recua` não desce — a reserva à frente fica onde está.
    """
    local = (local or "").strip()
    principal = (principal or "").strip()
    if not VERSAO_RE.fullmatch(principal):
        return "sem_publicacao"
    if local and not VERSAO_RE.fullmatch(local):
        raise ValueError(f"versão local fora do formato: {local!r}")
    if local == principal:
        return "em_dia"
    if local and versao_em_tupla(local) > versao_em_tupla(principal):
        return "recua"
    if not esquema_ok:
        return "espera"
    return "aplicar"


def publicar(db, versao: str) -> bool:
    """Grava o número no principal, se ainda não for esse. A réplica leva a linha."""
    versao = validar_versao(versao)
    if db.get_setting(CHAVE, "") == versao:
        return False
    db.set_settings({CHAVE: versao})
    return True


def url_da_versao(versao: str) -> str:
    versao = validar_versao(versao)
    return (
        "https://github.com/cartoriogestao/cartorio-gestao/releases/download/"
        f"v{versao}/CartorioGestao-{versao}.cgu"
    )


def _hospede(url: str) -> str:
    return (urllib.parse.urlparse(url).hostname or "").lower()


def validar_commit(commit: str) -> str:
    commit = str(commit or "").strip().lower()
    if not COMMIT_RE.fullmatch(commit):
        raise ValueError(f"commit fora do formato: {commit[:60]!r}")
    return commit


def url_da_etiqueta(ref: str) -> str:
    """O tarball de um commit (SHA de 40) ou da etiqueta `v{versao}`."""
    if COMMIT_RE.fullmatch(str(ref or "")):
        return f"https://codeload.github.com/{REPOSITORIO}/tar.gz/{ref}"
    versao = validar_versao(ref)
    return f"https://codeload.github.com/{REPOSITORIO}/tar.gz/refs/tags/v{versao}"


def _de_passagem(erro: BaseException) -> bool:
    if isinstance(erro, urllib.error.HTTPError):
        return erro.code in HTTP_DE_PASSAGEM or "jwt" in str(erro.reason or "").lower()
    return isinstance(erro, (urllib.error.URLError, TimeoutError, ConnectionError))


def _gravar_resposta(resposta, destino: Path, hospedes, oque: str) -> None:
    hospede = _hospede(resposta.geturl())
    if hospede not in hospedes:
        raise ValueError(f"{oque} veio de {hospede or 'outro lugar'}, não do GitHub")
    lido = 0
    with Path(destino).open("wb") as saida:
        while True:
            pedaco = resposta.read(1 << 16)
            if not pedaco:
                break
            lido += len(pedaco)
            if lido > TAMANHO_MAXIMO:
                raise ValueError(f"{oque} passou de 100 MB")
            saida.write(pedaco)
    if lido < 1000:
        raise ValueError(f"{oque} veio vazio")


def _baixar(url: str, destino: Path, hospedes, oque: str, falta: str, abrir=None) -> None:
    """Baixa `url` em `destino`. Erro de passagem: uma segunda vez, com pedido novo.

    O pedido novo parte da URL do GitHub, e não do redirecionamento que falhou: é
    ele que traz um link assinado novo no lugar do vencido («jwt:expired»). A
    checagem do hospedeiro vale nas duas tentativas e não é motivo para tentar de
    novo. 404 é `SemPublicacao`: tentar de novo não adianta.
    """
    abrir = abrir or urllib.request.urlopen
    for tentativa in (1, 2):
        pedido = urllib.request.Request(url, headers={"User-Agent": "CartorioGestao-reserva"})
        try:
            with abrir(pedido, timeout=120) as resposta:
                _gravar_resposta(resposta, destino, hospedes, oque)
            return
        except urllib.error.HTTPError as erro:
            if erro.code == 404:
                raise SemPublicacao(falta) from erro
            if tentativa == 1 and _de_passagem(erro):
                Path(destino).unlink(missing_ok=True)
                continue
            raise ValueError(f"{oque} não baixou nem na segunda tentativa ({erro})"
                             if tentativa == 2 else f"{oque} não baixou ({erro})") from erro
        except (urllib.error.URLError, TimeoutError, ConnectionError) as erro:
            if tentativa == 1:
                Path(destino).unlink(missing_ok=True)
                continue
            raise ValueError(f"{oque} não baixou nem na segunda tentativa ({erro})") from erro


def baixar_pacote(versao: str, destino: Path, abrir=None) -> None:
    """Baixa o `.cgu` da release. Recusa outro hospedeiro e pacote acima do teto."""
    versao = validar_versao(versao)
    _baixar(url_da_versao(versao), destino, HOSPEDES, "o pacote da versão",
            f"não há release v{versao}", abrir)


def baixar_etiqueta(ref: str, destino: Path, abrir=None) -> None:
    """Baixa do codeload do GitHub o tarball de um commit (SHA de 40) ou da etiqueta `vX.Y.Z`."""
    if COMMIT_RE.fullmatch(str(ref or "")):
        nome = f"o commit {ref[:12]}"
    else:
        ref = validar_versao(ref)
        nome = f"a etiqueta v{ref}"
    _baixar(url_da_etiqueta(ref), destino, HOSPEDES_DA_ETIQUETA, nome, f"não há {nome}", abrir)


def min_version_do_pacote(pacote: Path) -> str:
    """O `min_version` que o manifesto declara. Só escolhe o que baixar a seguir:
    quem confere o pacote (assinatura, hashes) é `validate_and_stage`."""
    try:
        with zipfile.ZipFile(pacote) as zf:
            manifesto = json.loads(zf.read("update_manifest.json").decode("utf-8"))
        minimo = str(manifesto.get("min_version", "0")).strip() or "0"
    except (OSError, KeyError, ValueError, AttributeError, zipfile.BadZipFile) as erro:
        raise ValueError(f"o pacote não tem manifesto legível ({erro})") from erro
    return minimo if minimo == "0" else validar_versao(minimo)


def _conferir_pacote(pacote: Path, preparo: Path, base: str, versao: str) -> dict:
    """`validate_and_stage` e o que a reserva exige a mais: a versão do principal,
    assinatura conferida (`NAO_ASSINADO`, o modo de transição, não entra sozinho) e
    nada que mexa na chave de atualização."""
    import update_manager as UM

    info = UM.validate_and_stage(Path(pacote), Path(preparo), validar_versao(base))
    if info["version"] != versao:
        raise ValueError(f"o pacote é da {info['version']}, e o principal está na {versao}")
    if (info.get("assinatura") or {}).get("situacao") != "ASSINADO":
        raise ValueError("o pacote não tem assinatura conferida pela chave desta instalação")
    arquivos = [item["path"] for item in info["checked_files"]]
    if any(Path(rel).name.casefold() == ARQUIVO_DAS_CHAVES for rel in arquivos + list(info["delete"])):
        raise ValueError("o pacote tenta mexer na chave de atualização")
    return info


def montar_versao(pacote: Path, sistema: Path, pasta: Path, local: str, versao: str) -> Path:
    """A versão nova numa pasta à parte: a atual mais o pacote assinado. Não toca em `sistema`.

    `validate_and_stage` confere a assinatura, o hash de cada arquivo e o `min_version`.
    Aqui se exige mais que na tela do Windows: `NAO_ASSINADO` (o modo de transição) não
    entra sozinho.
    """
    versao = validar_versao(versao)
    pasta = Path(pasta)
    info = _conferir_pacote(pacote, pasta / "preparo", local, versao)
    arquivos = [item["path"] for item in info["checked_files"]]
    apagar = list(info["delete"])
    montada = pasta / "montada"
    shutil.copytree(sistema, montada, ignore=IGNORAR_NA_COPIA, symlinks=False)
    payload = Path(info["stage_dir"]) / "payload"
    for rel in arquivos:
        alvo = montada / rel
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(payload / rel, alvo)
    for rel in apagar:
        alvo = montada / rel
        if alvo.is_dir():
            raise ValueError(f"o pacote pede para apagar uma pasta: {rel}")
        alvo.unlink(missing_ok=True)
    conferir_arvore(montada, versao)
    return montada


def abrir_etiqueta(tarball: Path, destino: Path, commit: str | None = None) -> dict[str, str]:
    """Abre o tarball da etiqueta em `destino`, arquivo por arquivo. Devolve {caminho: sha256}.

    Não usa `extractall`: só arquivo comum, todos debaixo de uma pasta só (a que o
    GitHub põe), caminho relativo sem `..`. Link, dispositivo e caminho repetido
    recusam a etiqueta inteira.

    Com `commit`, o cabeçalho pax global (`comment`, que o `git archive` escreve)
    tem de ser esse commit em cada arquivo lido: outro, ou nenhum, recusa.
    """
    import update_manager as UM

    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    arvore: dict[str, str] = {}
    vistos: set[str] = set()
    raiz = None
    total = 0
    try:
        tar = tarfile.open(tarball, "r:gz")
    except (OSError, tarfile.TarError) as erro:
        raise ValueError(f"a etiqueta não se abre ({erro})") from erro
    with tar:
        for membro in tar:
            if membro.type in (tarfile.XGLTYPE, tarfile.XHDTYPE) or membro.isdir():
                continue
            if not membro.isfile():
                raise ValueError(f"a etiqueta traz link ou arquivo especial: {membro.name}")
            if commit is not None and tar.pax_headers.get("comment") != commit:
                veio = str(tar.pax_headers.get("comment") or "nenhum")[:40]
                raise ValueError(f"o tarball diz ser do commit {veio}, e o pacote assinado "
                                 f"é do {commit}")
            topo, _, resto = membro.name.partition("/")
            raiz = topo if raiz is None else raiz
            if topo != raiz or not resto:
                raise ValueError("a etiqueta não vem numa pasta só")
            rel = UM._safe_rel(resto)
            if rel.casefold() in vistos:
                raise ValueError(f"a etiqueta repete um caminho: {rel}")
            vistos.add(rel.casefold())
            total += membro.size
            if len(arvore) >= ETIQUETA_MAX_ARQUIVOS or total > ETIQUETA_MAX_BYTES:
                raise ValueError("a etiqueta passou do tamanho de um repositório")
            leitor = tar.extractfile(membro)
            dados = leitor.read() if leitor is not None else b""
            alvo = destino / rel
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_bytes(dados)
            arvore[rel] = hashlib.sha256(dados).hexdigest()
    if not arvore:
        raise ValueError("a etiqueta veio vazia")
    return arvore


def _fica_de_fora(rel: str) -> bool:
    """A chave desta instalação e as pastas que a cópia já deixa de fora."""
    caminho = Path(rel)
    return (caminho.name.casefold() == ARQUIVO_DAS_CHAVES
            or any(parte in PASTAS_DE_FORA for parte in caminho.parts))


def montar_pela_etiqueta(pacote: Path, sistema: Path, pasta: Path, local: str, versao: str,
                         baixar_etiqueta_=None) -> Path:
    """A versão nova pelo commit do pacote assinado, para quando falta a release intermediária.

    A assinatura do pacote é conferida primeiro (`validate_and_stage` com a base que
    o próprio pacote declara). O manifesto assinado diz de que commit o pacote saiu
    (`source_commit`); a árvore é baixada por esse SHA, e não pela etiqueta
    `v{versao}`: etiqueta se move com um push, e o commit amarra a árvore inteira à
    assinatura — inclusive o que o pacote não traz (o `requirements.txt` do pip, o
    que a release que falta mudou). O cabeçalho do tarball tem de dizer o mesmo
    commit. Depois, cada arquivo do pacote tem de ser, SHA-256 a SHA-256, o da
    árvore; o que ele manda apagar não pode estar nela. Qualquer diferença recusa.

    A árvore montada é a pasta atual com os arquivos do commit por cima. Arquivo
    que a árvore nova não tem só sai se estava na etiqueta da versão local — era
    do repositório — e se a cópia daqui é igual à de lá. A etiqueta velha não é
    assinada: por isso só decide o que sai, e só arquivo que ela reproduz byte a
    byte. Sem a etiqueta da versão local não se sabe a diferença, e não se monta.
    """
    baixar_etiqueta_ = baixar_etiqueta_ or baixar_etiqueta
    versao = validar_versao(versao)
    local = validar_versao(local)
    pasta = Path(pasta)
    minimo = min_version_do_pacote(pacote)
    info = _conferir_pacote(pacote, pasta / "preparo", local if minimo == "0" else minimo, versao)
    if not str(info.get("source_commit") or "").strip():
        raise ValueError(f"o pacote assinado da {versao} não diz de que commit saiu "
                         "(source_commit), e sem isso a árvore não se confere")
    commit = validar_commit(info["source_commit"])

    baixar_etiqueta_(commit, pasta / "nova.tar.gz")
    nova = abrir_etiqueta(pasta / "nova.tar.gz", pasta / "etiqueta-nova", commit)
    for item in info["checked_files"]:
        rel = item["path"]
        if rel not in nova:
            raise ValueError(f"o pacote assinado traz {rel}, que o commit {commit[:12]} não tem")
        if nova[rel] != item["sha256"]:
            raise ValueError(f"{rel} do commit {commit[:12]} não bate com o do pacote assinado")
    for rel in info["delete"]:
        if rel in nova:
            raise ValueError(f"o pacote assinado apaga {rel}, e o commit {commit[:12]} ainda o tem")

    try:
        baixar_etiqueta_(local, pasta / "velha.tar.gz")
    except SemPublicacao as erro:
        raise ValueError(f"{erro}, e sem ela não sei o que é do repositório e o que é "
                         "desta instalação") from erro
    velha = abrir_etiqueta(pasta / "velha.tar.gz", pasta / "etiqueta-velha")

    montada = pasta / "montada"
    shutil.copytree(sistema, montada, ignore=IGNORAR_NA_COPIA, symlinks=False)
    for rel in sorted(set(velha) - set(nova)):
        alvo = montada / rel
        if (not _fica_de_fora(rel) and alvo.is_file()
                and hashlib.sha256(alvo.read_bytes()).hexdigest() == velha[rel]):
            alvo.unlink()
    for rel in sorted(nova):
        if _fica_de_fora(rel):
            continue
        alvo = montada / rel
        if alvo.is_dir():
            raise ValueError(f"a etiqueta tem o arquivo {rel}, e aqui ele é uma pasta")
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(pasta / "etiqueta-nova" / rel, alvo)
    conferir_arvore(montada, versao)
    return montada


def preparar(sistema: Path, tmp: Path, local: str, principal: str,
             baixar, baixar_etiqueta_=None) -> tuple[Path, str]:
    """A árvore da versão do principal, numa pasta à parte, e como se chegou nela.

    1. O pacote do principal parte da versão local (ou de antes): monta e pronto.
    2. Parte de uma mais nova: busca a release dessa, e assim para trás, até uma
       que parta da local; monta uma em cima da outra, na ordem. A pasta instalada
       só é trocada depois, uma vez, já na versão do principal.
    3. Falta uma dessas releases: monta pelo commit que o pacote assinado do
       principal declara, conferido contra ele (`montar_pela_etiqueta`).
    """
    tmp = Path(tmp)
    local = validar_versao(local)
    principal = validar_versao(principal)
    pacotes: dict[str, Path] = {}

    def baixar_um(versao: str) -> Path:
        caminho = tmp / f"pacote-{versao}.cgu"
        baixar(versao, caminho)
        return caminho

    pacotes[principal] = baixar_um(principal)
    cadeia = [principal]
    falta = None
    while True:
        alvo = cadeia[0]
        minimo = min_version_do_pacote(pacotes[alvo])
        if minimo == "0" or versao_em_tupla(local) >= versao_em_tupla(minimo):
            break
        if versao_em_tupla(minimo) >= versao_em_tupla(alvo):
            raise ValueError(f"o pacote da {alvo} diz partir da {minimo}, que não é anterior a ela")
        if len(cadeia) > MAX_DEGRAUS:
            raise ValueError(f"da {local} até a {principal} são mais de {MAX_DEGRAUS} releases; "
                             "esta atualização é à mão")
        try:
            pacotes[minimo] = baixar_um(minimo)
        except SemPublicacao:
            falta = (minimo, alvo)
            break
        cadeia.insert(0, minimo)

    if falta is not None:
        minimo, alvo = falta
        motivo = f"o pacote da {alvo} exige a {minimo}, e não há release v{minimo}"
        try:
            origem = montar_pela_etiqueta(pacotes[principal], sistema, tmp / "etiqueta", local,
                                          principal, baixar_etiqueta_)
        except Exception as erro:  # noqa: BLE001 — vira a frase do log
            raise ValueError(f"{motivo}; o caminho pela árvore do commit não serviu: {erro}") from erro
        return origem, f"pela árvore do commit assinado da v{principal}: {motivo}"

    atual = Path(sistema)
    base = local
    for versao in cadeia:
        atual = montar_versao(pacotes[versao], atual, tmp / f"v{versao}", base, versao)
        base = versao
    if len(cadeia) > 1:
        return atual, "pelas releases " + ", ".join(cadeia)
    return atual, ""


def conferir_arvore(origem: Path, versao: str) -> None:
    versao = validar_versao(versao)
    arquivo = Path(origem) / "VERSAO.txt"
    if not arquivo.is_file() or not (Path(origem) / "app.py").is_file():
        raise ValueError("o pacote não é o Cartório Gestão")
    texto = arquivo.read_text(encoding="utf-8").strip()
    if texto != versao:
        raise ValueError(f"o pacote diz {texto!r}, e o principal está na {versao}")
    app = (Path(origem) / "app.py").read_text(encoding="utf-8")
    if f'VERSION = "{versao}"' not in app:
        raise ValueError("o app.py do pacote não é desta versão")


def _texto(caminho: Path) -> str | None:
    if not caminho.is_file():
        return None
    return caminho.read_text(encoding="utf-8")


def trocar(origem: Path, destino: Path) -> bool:
    """Põe `origem` no lugar de `destino`. A anterior fica ao lado, uma geração.

    Devolve se `requirements.txt` mudou. Não mexe num repositório git: a cópia
    instalada no Mac não tem `.git`, e um checkout de quem desenvolve não pode
    ser apagado por esta troca.
    """
    origem = Path(origem)
    destino = Path(destino)
    conferir_arvore(origem, (origem / "VERSAO.txt").read_text(encoding="utf-8").strip())
    if (destino / ".git").exists():
        raise RuntimeError("não troco um repositório git")
    pai = destino.parent
    nova = pai / (destino.name + ".nova")
    anterior = pai / (destino.name + ".anterior")
    if nova.exists():
        shutil.rmtree(nova)
    shutil.copytree(origem, nova, ignore=IGNORAR_NA_COPIA, symlinks=False)
    if anterior.exists():
        shutil.rmtree(anterior)
    tinha = destino.exists()
    if tinha:
        destino.rename(anterior)
    try:
        nova.rename(destino)
    except Exception:
        if tinha and not destino.exists() and anterior.exists():
            anterior.rename(destino)
        raise
    return _texto(destino / "requirements.txt") != _texto(anterior / "requirements.txt")


def requisitos_mudaram(sistema: Path) -> bool:
    anterior = sistema.parent / (sistema.name + ".anterior")
    return _texto(sistema / "requirements.txt") != _texto(anterior / "requirements.txt")


def pip_do_venv(venv: Path) -> Path | None:
    for partes in (("bin", "pip"), ("bin", "pip3"), ("Scripts", "pip.exe")):
        candidato = venv.joinpath(*partes)
        if candidato.is_file():
            return candidato
    return None


def instalar_requisitos(sistema: Path, venv: Path | None = None) -> None:
    venv = venv or (sistema.parent / "venv")
    pip = pip_do_venv(venv)
    if pip is None:
        raise RuntimeError(f"não achei o pip em {venv}")
    requisitos = sistema / "requirements.txt"
    if not requisitos.is_file():
        raise RuntimeError("a versão nova não tem requirements.txt")
    subprocess.run([str(pip), "install", "-q", "-r", str(requisitos)], check=True)


def reiniciar_servico() -> None:
    if os.name != "posix":
        raise RuntimeError("o reinício do serviço é do macOS")
    prefixo = (os.environ.get("CG_LAUNCHD_PREFIXO") or "br.com.cartoriogestao").strip()
    if not PREFIXO_RE.fullmatch(prefixo):
        raise RuntimeError("o nome do serviço está fora do formato")
    if shutil.which("launchctl") is None:
        raise RuntimeError("não há launchctl")
    alvo = f"gui/{os.getuid()}/{prefixo}.servidor"
    subprocess.run(["launchctl", "kickstart", "-k", alvo], check=True)


def _carimbo(sistema: Path) -> Path:
    return sistema.parent / "versao-reiniciar.txt"


def _gravar_carimbo(sistema: Path, versao: str) -> None:
    caminho = _carimbo(sistema)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(validar_versao(versao) + "\n", encoding="utf-8")


def _pendencia(sistema: Path) -> Path:
    return sistema.parent / "versao-pendencia.json"


def _esquecer_pendencia(sistema: Path) -> None:
    try:
        _pendencia(sistema).unlink(missing_ok=True)
    except OSError:
        pass


def _avisar(sistema: Path, frase: str, agora: float | None = None) -> None:
    """Põe no log o motivo de não trocar — o mesmo motivo, no máximo uma vez por hora.

    A sincronia roda a cada 5 min. A mesma frase 12 vezes por hora esconde a
    informação nova quando ela chega; quando volta, diz desde quando é a mesma.
    """
    agora = time.time() if agora is None else agora
    arquivo = _pendencia(sistema)
    try:
        anterior = json.loads(arquivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        anterior = {}
    if not isinstance(anterior, dict):
        anterior = {}
    if anterior.get("frase") == frase:
        try:
            avisado = float(anterior.get("avisado") or 0)
        except (TypeError, ValueError):
            avisado = 0.0
        if 0 <= agora - avisado < REPETIR_A_CADA:
            return
        print(f"{frase} (o mesmo motivo desde {anterior.get('desde') or '?'})")
        registro = {**anterior, "avisado": agora}
    else:
        print(frase)
        registro = {"frase": frase, "avisado": agora,
                    "desde": time.strftime("%d/%m/%Y %H:%M", time.localtime(agora))}
    try:
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_text(json.dumps(registro, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _concluir(sistema: Path, frase: str, instalar, reiniciar) -> int:
    try:
        if requisitos_mudaram(sistema):
            instalar(sistema)
        reiniciar()
    except Exception as erro:  # noqa: BLE001 — a frase vai para o sincronia.log
        print(f"versao: código no lugar, o serviço ainda não subiu com ele: {erro}")
        return 1
    carimbo = _carimbo(sistema)
    if carimbo.exists():
        carimbo.unlink()
    print(frase)
    return 0


def executar(sistema: Path, principal: str, local: str, esquema_ok: bool, *,
             baixar=None, instalar=None, reiniciar=None, baixar_etiqueta=None) -> int:
    """Uma passada da sincronia. Não baixa nem troca quando não é o caso."""
    sistema = Path(sistema)
    baixar = baixar or baixar_pacote
    instalar = instalar or (lambda pasta: instalar_requisitos(pasta))
    reiniciar = reiniciar or reiniciar_servico
    try:
        escolha = decisao(local, principal, esquema_ok)
    except ValueError as erro:
        print(f"versao: {erro}")
        return 1
    if escolha == "em_dia":
        _esquecer_pendencia(sistema)
        carimbo = _carimbo(sistema)
        if carimbo.is_file() and carimbo.read_text(encoding="utf-8").strip() == local:
            return _concluir(sistema, f"versao: serviço reiniciado na {local}", instalar, reiniciar)
        print(f"versao: EM DIA {local}")
        return 0
    if escolha == "sem_publicacao":
        print(f"versao: o principal ainda não publicou a versão (aqui {local or 'nenhuma'})")
        return 0
    if escolha == "recua":
        print(f"versao: a reserva está na {local} e o principal na {principal}; não desço")
        return 0
    if escolha == "espera":
        print(f"versao: ESPERA o esquema (principal {principal}, aqui {local or 'nenhuma'})")
        return 0
    _gravar_carimbo(sistema, principal)
    try:
        with tempfile.TemporaryDirectory(prefix="cg-versao-") as tmp_nome:
            origem, como = preparar(sistema, Path(tmp_nome), local, principal,
                                    baixar, baixar_etiqueta)
            trocar(origem, sistema)
    except Exception as erro:  # noqa: BLE001 — o código que está rodando continua
        _avisar(sistema, f"versao: não troquei o código: {erro}")
        return 1
    _esquecer_pendencia(sistema)
    frase = f"versao: {local or 'nenhuma'} -> {principal}"
    return _concluir(sistema, f"{frase} ({como})" if como else frase, instalar, reiniciar)
