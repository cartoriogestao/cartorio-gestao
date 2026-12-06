"""A suíte de rodada cancelada não fica viva (ci/suite/rodar.sh, 04/12/2026).

O executor matava o passo do GitHub, mas o `rodar.sh` e o contêiner seguiam
(pai = 1): no bloco #684 havia 4 suítes juntas na mesma VM. Aqui o `docker` é
falso: anota cada chamada e o `run` só dorme, até o `kill` com o nome dele.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
RODAR = RAIZ / "ci" / "suite" / "rodar.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="sem bash")

DOCKER_FALSO = r"""#!/bin/bash
# docker --context X <comando> ...
shift 2
echo "$*" >> "$REGISTRO"
case "$1" in
  image) exit 0 ;;
  ps) printf 'orfa1 cartorio-suite:aaaa\noutro1 postgres:18\n' ;;
  run)
    nome=""; while [ $# -gt 0 ]; do [ "$1" = "--name" ] && nome="$2"; shift; done
    echo $$ > "$PASTA_FALSA/run-$nome.pid"
    trap 'exit 137' TERM
    for _ in $(seq 1 600); do sleep 0.1; done
    exit 0 ;;
  kill)
    if [ -f "$PASTA_FALSA/run-$2.pid" ]; then kill -TERM "$(cat "$PASTA_FALSA/run-$2.pid")" 2>/dev/null; fi
    exit 0 ;;
esac
"""


def _montar(tmp_path: Path):
    falsos = tmp_path / "bin"
    falsos.mkdir()
    (falsos / "docker").write_text(DOCKER_FALSO, encoding="utf-8")
    (falsos / "shasum").write_text("#!/bin/sh\necho 0123456789abcdef0123  -\n", encoding="utf-8")
    for exe in falsos.iterdir():
        exe.chmod(0o755)
    for nome in ("main", "pr"):
        raiz = tmp_path / nome
        (raiz / "ci" / "suite").mkdir(parents=True)
        for arq in ("Dockerfile", "dentro_do_conteiner.sh", "fontes-segoe.conf"):
            (raiz / "ci" / "suite" / arq).write_text("x\n", encoding="utf-8")
        for arq in ("requirements.txt", "requirements-test.txt"):
            (raiz / arq).write_text("x\n", encoding="utf-8")
    env = dict(os.environ, PATH=f"{falsos}:{os.environ.get('PATH', '')}",
               REGISTRO=str(tmp_path / "registro.txt"), PASTA_FALSA=str(tmp_path),
               GITHUB_RUN_ID="777")
    return env


def _registro(tmp_path: Path) -> list[str]:
    caminho = tmp_path / "registro.txt"
    return caminho.read_text(encoding="utf-8").splitlines() if caminho.exists() else []


def _esperar(condicao, segundos=20.0):
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if condicao():
            return True
        time.sleep(0.1)
    return False


def _run_pid(tmp_path: Path):
    achados = list(tmp_path.glob("run-cg-suite-777-*.pid"))
    return achados[0] if achados else None


def test_ao_comecar_para_a_suite_que_sobrou_e_so_ela(tmp_path):
    env = _montar(tmp_path)
    proc = subprocess.Popen(["bash", str(RODAR), str(tmp_path / "main"), str(tmp_path / "pr"),
                             str(tmp_path / "saida")], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    try:
        assert _esperar(lambda: _run_pid(tmp_path) is not None)
        linhas = _registro(tmp_path)
        assert "kill orfa1" in linhas
        assert "kill outro1" not in linhas
        # a órfã para ANTES de a suíte nova nascer
        assert linhas.index("kill orfa1") < next(i for i, l in enumerate(linhas) if l.startswith("run "))
        run = next(l for l in linhas if l.startswith("run "))
        assert "--name cg-suite-777-" in run and "--network none" in run
    finally:
        proc.kill()
        proc.wait()
        p = _run_pid(tmp_path)
        if p:
            os.kill(int(p.read_text()), signal.SIGTERM)


def test_sinal_no_roteiro_para_o_conteiner_desta_rodada(tmp_path):
    env = _montar(tmp_path)
    proc = subprocess.Popen(["bash", str(RODAR), str(tmp_path / "main"), str(tmp_path / "pr"),
                             str(tmp_path / "saida")], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    assert _esperar(lambda: _run_pid(tmp_path) is not None)
    proc.send_signal(signal.SIGTERM)
    saida, _ = proc.communicate(timeout=20)
    assert proc.returncode == 143
    assert any(l.startswith("kill cg-suite-777-") for l in _registro(tmp_path))
    assert "Rodada interrompida" in saida.decode("utf-8")


def test_passo_morto_deixa_o_vigia_parar_a_suite(tmp_path):
    """O cancelamento real: o executor mata o PAI (o bash do passo) com SIGKILL e
    o rodar.sh fica órfão. O vigia vê o pai sumir e para o contêiner."""
    env = _montar(tmp_path)
    cmd = (f'bash "{RODAR}" "{tmp_path / "main"}" "{tmp_path / "pr"}" "{tmp_path / "saida"}" '
           f'> "{tmp_path / "log.txt"}" 2>&1 & echo $! > "{tmp_path / "rodar.pid"}"; wait')
    pai = subprocess.Popen(["bash", "-c", cmd], env=env, start_new_session=True)
    assert _esperar(lambda: _run_pid(tmp_path) is not None)
    pai.send_signal(signal.SIGKILL)   # só o pai: o rodar.sh segue vivo, como no executor
    pai.wait()
    assert _esperar(lambda: any(l.startswith("kill cg-suite-777-") for l in _registro(tmp_path)))
    rodar_pid = int((tmp_path / "rodar.pid").read_text())
    assert _esperar(lambda: not _vivo(rodar_pid)), "o rodar.sh órfão não saiu"
    assert "O passo que chamou a suíte morreu" in (tmp_path / "log.txt").read_text(encoding="utf-8")


def _vivo(pid: int) -> bool:
    """Vivo e não zumbi. No contêiner da suíte não há `ps`: lê o /proc."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    stat = Path(f"/proc/{pid}/stat")
    if stat.exists():
        try:
            return stat.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except (OSError, IndexError):
            return True
    try:
        estado = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout
    except OSError:
        return True
    return bool(estado.strip()) and not estado.strip().startswith("Z")
