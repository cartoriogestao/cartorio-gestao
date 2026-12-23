"""O PROGRAMA DA COBRANÇA POR VOZ — o tique de cada minuto, o registro e os comandos.

UM TIQUE POR MINUTO, E NÃO UM PROGRAMA QUE FICA ABERTO
    O Agendador do Windows o chama a cada minuto NA SESSÃO DO USUÁRIO, como já faz com o
    despachante da automação. O serviço do sistema roda na sessão 0, que não tem o som de
    ninguém. Nascer e morrer a cada minuto deixa a atualização do sistema valer sozinha, e
    o que caiu volta no minuto seguinte. O que precisa durar está em arquivo:

    <dados>/voz_cobranca/config.json          o que se ajusta (relido a cada tique)
    <dados>/voz_cobranca/pausa.json           silenciado até quando
    <dados>/voz_cobranca/falas-AAAA-MM.jsonl  o que foi falado, para quem e quando

    O registro é também a memória dos limites do dia. No BANCO, nada se grava.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import wa_horario as HOR
import voz_cobranca as V

PASTA = "voz_cobranca"
FRASE_DE_TESTE = "Teste da cobrança por voz do cartório. Se você ouviu esta frase, o som está funcionando."


# --------------------------------------------------------------- os arquivos

def pasta_de_dados() -> Path:
    import automacao_cofre
    return automacao_cofre.pasta_de_dados()


def carregar_config(pasta: Path) -> V.Config:
    arquivo = pasta / "config.json"
    if not arquivo.is_file():
        return V.Config()
    # utf-8-sig: o Bloco de Notas pode gravar a marca no começo do arquivo
    try:
        texto = arquivo.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as erro:
        raise V.VozErro("O config.json tem de ser salvo em UTF-8.") from erro
    return V.ler_config(texto)


def _registro(pasta: Path, dia: datetime) -> Path:
    return pasta / f"falas-{dia:%Y-%m}.jsonl"


def registrar(pasta: Path, agora: datetime, tipo: str, modo: str, **campos: Any) -> None:
    with _registro(pasta, agora).open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"em": agora.isoformat(timespec="seconds"), "tipo": tipo, "modo": modo, **campos},
                           ensure_ascii=False) + "\n")


def do_dia(pasta: Path, agora: datetime) -> list[dict]:
    """As linhas de hoje. A cortada ao meio (faltou luz) se pula."""
    arquivo, hoje, saida = _registro(pasta, agora), agora.date().isoformat(), []
    if arquivo.is_file():
        for linha in arquivo.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = json.loads(linha)
            except ValueError:
                continue
            if isinstance(item, dict) and str(item.get("em", "")).startswith(hoje):
                saida.append(item)
    return saida


def pausar(pasta: Path, ate: datetime | None) -> None:
    """`ate` None = até alguém retomar."""
    (pasta / "pausa.json").write_text(
        json.dumps({"ate": ate.isoformat(timespec="seconds") if ate else None}), encoding="utf-8")


def retomar(pasta: Path) -> None:
    (pasta / "pausa.json").unlink(missing_ok=True)


def pausado(pasta: Path, agora: datetime) -> bool:
    try:
        ate = json.loads((pasta / "pausa.json").read_text(encoding="utf-8"))["ate"]
        return ate is None or agora < datetime.fromisoformat(ate)
    except FileNotFoundError:
        return False
    except (OSError, ValueError, KeyError, TypeError):
        return True                    # alguém mandou calar e o arquivo saiu torto: cala


@contextmanager
def _sozinho(pasta: Path):
    """Um tique por vez, mesmo com duas sessões do Windows abertas. O sistema solta a trava
    quando o processo morre: não sobra arquivo a apagar."""
    with (pasta / "tique.lock").open("a+b") as f:
        try:
            if sys.platform == "win32":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


# ------------------------------------------------------------------- o tique

def _abrir_o_banco():
    import voz_pendencias
    return voz_pendencias.abrir(pasta_de_dados() / "cartorio_gestao.sqlite3")


def tique(pasta: Path, *, relogio: Callable[[], datetime] = datetime.now,
          abrir: Callable[[], Any] = _abrir_o_banco, falante: Callable[[V.Config], Any] | None = None) -> str:
    """Uma passada. Devolve em uma palavra o que aconteceu."""
    pasta.mkdir(parents=True, exist_ok=True)
    with _sozinho(pasta) as minha_vez:
        if not minha_vez:
            return "OCUPADO"
        agora, modo = relogio(), V.ENSAIO
        try:
            cfg = carregar_config(pasta)
            modo = cfg.modo
            if pausado(pasta, agora):
                return "PAUSADO"
            if not HOR.aberto(cfg.regra, agora):
                return "FORA_DO_HORARIO"
            return _passada(pasta, cfg, agora, relogio, abrir, falante)
        except Exception as erro:                # noqa: BLE001 — sem tela: o erro só existe se for escrito
            _anotar_erro(pasta, agora, modo,
                         str(erro) if isinstance(erro, V.VozErro) else f"Erro no programa ({type(erro).__name__}).")
            return "ERRO"


def _anotar_erro(pasta: Path, agora: datetime, modo: str, texto: str) -> None:
    """O mesmo erro, minuto a minuto, é uma linha só."""
    hoje = do_dia(pasta, agora)
    if not (hoje and hoje[-1]["tipo"] == "ERRO" and hoje[-1].get("texto") == texto):
        registrar(pasta, agora, "ERRO", modo, texto=texto)


def _passada(pasta: Path, cfg: V.Config, agora: datetime, relogio, abrir, falante) -> str:
    import voz_pendencias as P
    # O que se ensaiou não gasta o limite do que se fala, nem o contrário.
    hoje = [x for x in do_dia(pasta, agora) if x.get("modo") == cfg.modo]
    with abrir() as con:
        if V.eh_feriado(agora.date(), P.feriados(con)):
            return "FERIADO"
        rodada = V.rodada_da_vez(cfg, agora, P.fim_do_expediente(con))
        if rodada and any(x["tipo"] == "RODADA" and x.get("rodada") == rodada.chave for x in hoje):
            rodada = None
        # Entre as rodadas só o aviso da gerência interessa (o «Imediata»): o resto nem se lê.
        tipos = None if rodada and not rodada.so_caixa else {V.GERENCIA, V.CAIXA} if rodada else {V.GERENCIA}
        pessoas, falhas = P.ler(con, agora, cfg, tipos)
    for falha in falhas:
        _anotar_erro(pasta, agora, cfg.modo, falha)
    ditas = [(int(p), chave, datetime.fromisoformat(x["em"]), x["tipo"] == "FALA")
             for x in hoje for p, chaves in x.get("pessoas", ()) for chave in chaves]
    falas = V.redigir(V.escolher(pessoas, ditas, agora, cfg, rodada), cfg)
    saidas = 0
    for fala in falas:
        quando = relogio()
        # silenciar no meio da rodada vale já para a próxima fala
        if pausado(pasta, quando) or not HOR.aberto(cfg.regra, quando):
            break
        try:
            if cfg.modo == V.VOZ:
                if falante is None:
                    from voz_audio import do_sistema as falante
                falante(cfg).falar(fala.texto)
        except V.VozErro as erro:
            registrar(pasta, quando, "ERRO", cfg.modo, texto=str(erro), pessoas=fala.pessoas)
            break                       # a caixa de som não volta entre uma fala e outra
        registrar(pasta, quando, "FALA", cfg.modo, texto=fala.texto, pessoas=fala.pessoas)
        saidas += 1
    if rodada:
        registrar(pasta, agora, "RODADA", cfg.modo, rodada=rodada.chave, falas=saidas, previstas=len(falas))
    return "RODADA" if rodada else "FALOU" if saidas else "NADA"


def ensaio(pasta: Path, *, agora: datetime, abrir: Callable[[], Any] = _abrir_o_banco) -> str:
    """O que uma rodada diria AGORA, sem som, sem registro e sem olhar horário, pausa nem
    limite do dia. É a conferência antes de ligar."""
    import voz_pendencias as P
    cfg = carregar_config(pasta)
    with abrir() as con:
        pessoas, falhas = P.ler(con, agora, cfg)
    falas = V.redigir(V.escolher(pessoas, (), agora, cfg, V.Rodada("ensaio")), cfg)
    linhas = [f"ENSAIO — nada foi falado. Modo gravado no config.json: {cfg.modo}.",
              f"Horário: {HOR.descrever(cfg.regra)}. Quem entrou no sistema hoje e pode ser chamado: "
              f"{len(pessoas)}.", ""]
    linhas += [f"  {f.texto}" for f in falas] or ["  Ninguém seria chamado agora."]
    if falhas:
        linhas += ["", "ATENÇÃO, não se leu tudo:", *(f"  {x}" for x in falhas)]
    return "\n".join(linhas)


# --------------------------------------------------------------- os comandos

def _comandos(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="cobrar_por_voz.py", description="Cobrança por voz dos avisos pendentes.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--tique", action="store_true", help="uma passada (o Agendador chama a cada minuto)")
    g.add_argument("--ensaio", action="store_true", help="mostra o que falaria agora, sem som")
    g.add_argument("--testar-som", action="store_true", help="fala uma frase fixa, sem ler o banco")
    g.add_argument("--vozes", action="store_true", help="lista as vozes e as caixas de som")
    g.add_argument("--silenciar", type=int, metavar="MINUTOS", help="cala por este tempo e volta sozinha")
    g.add_argument("--pausar", action="store_true", help="cala até o --retomar")
    g.add_argument("--retomar", action="store_true", help="volta a falar")
    g.add_argument("--criar-config", action="store_true", help="grava o config.json de fábrica, se não houver")
    return ap.parse_args(argv)


def main(argv: list[str]) -> int:
    import automacao_agendador
    a = _comandos(argv)
    dados = pasta_de_dados()
    # O endereço do banco é o do servidor, lido na hora: não fica cópia dele em outro arquivo.
    pasta = dados / PASTA
    try:
        os.environ.update(automacao_agendador.ambiente_do_servidor(dados))
    except OSError as erro:
        recado = f"Esta conta não lê o endereço do banco em iniciar_servidor_servico.cmd ({type(erro).__name__})."
        pasta.mkdir(parents=True, exist_ok=True)
        _anotar_erro(pasta, datetime.now(), V.ENSAIO, recado)       # o pythonw não tem onde mostrar
        if not a.tique:
            print(f"NÃO DEU: {recado}")
        return 1
    if a.tique:                                  # roda no pythonw, que não tem saída
        return 1 if tique(pasta) == "ERRO" else 0
    if hasattr(sys.stdout, "reconfigure"):
        # O console do Windows já recebe Unicode do Python: trocar para UTF-8 à força é que
        # embaralharia os acentos dos atalhos. Só a letra que a saída não tem vira «?».
        sys.stdout.reconfigure(errors="replace")
    try:
        pasta.mkdir(parents=True, exist_ok=True)
        print(_atender(a, pasta))
        return 0
    except (V.VozErro, OSError) as erro:
        print(f"NÃO DEU: {erro}")
        return 1


def _atender(a: argparse.Namespace, pasta: Path) -> str:
    agora = datetime.now()
    if a.ensaio:
        return ensaio(pasta, agora=agora)
    if a.silenciar is not None:
        if not 1 <= a.silenciar <= 24 * 60:
            raise V.VozErro("O silêncio vai de 1 minuto a 24 horas.")
        ate = agora + timedelta(minutes=a.silenciar)
        pausar(pasta, ate)
        return f"A cobrança por voz fica calada até {ate:%H:%M}."
    if a.pausar:
        pausar(pasta, None)
        return "A cobrança por voz está pausada até alguém retomar."
    if a.retomar:
        retomar(pasta)
        return "A cobrança por voz voltou."
    if a.criar_config:
        arquivo = pasta / "config.json"
        if arquivo.exists():
            return f"Já existe, e não mexi: {arquivo}"
        arquivo.write_text(V.texto_da_config(V.Config()), encoding="utf-8")
        return f"Criei, em modo de ensaio: {arquivo}"
    from voz_audio import do_sistema
    voz = do_sistema(carregar_config(pasta))
    if a.testar_som:
        voz.falar(FRASE_DE_TESTE)
        return "O Windows disse que falou. Se ninguém ouviu, confira a caixa de som e o volume."
    achado = voz.listar()
    return "\n".join(["Vozes em português do Brasil:", *(f"  {x}" for x in achado["vozes"] or ["nenhuma"]),
                      "Caixas de som:", *(f"  {x}" for x in achado["saidas"] or ["nenhuma"])])
