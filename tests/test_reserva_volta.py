"""O desligar: o Mac, que assumiu, devolve tudo ao Windows (tools/reserva_volta.py) — e o
aplicativo que liga e desliga. Sem banco: a ordem, as decisões e os scripts."""
from __future__ import annotations

import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tools"))

import reserva_volta as V  # noqa: E402

MAC_OS = RAIZ / "installer" / "macos"


# ------------------------------------------------------------------ a decisão por linha

def test_linha_nova_alterada_e_apagada_no_mac_vao_para_o_windows():
    marco = {1: "a", 2: "b", 3: "c"}
    windows = dict(marco)
    mac = {1: "a", 2: "B", 4: "d"}          # 2 alterada, 3 apagada, 4 nova
    plano = V.decidir_por_chave("t", mac, windows, marco)
    assert plano.levar == [2, 4] and plano.apagar == [3] and not plano.conflitos


def test_o_windows_que_gravou_depois_da_queda_e_conflito():
    marco = {1: "a", 2: "b"}
    windows = {1: "a", 2: "W", 5: "w"}      # alterou a 2 e criou a 5 depois da queda
    mac = {1: "a", 2: "M", 3: "m"}
    plano = V.decidir_por_chave("t", mac, windows, marco)
    assert plano.conflitos == [2]           # a mesma linha mudada nos dois
    assert plano.levar == [3]               # a 5 é só do Windows e fica lá; nada vai com conflito


def test_o_windows_que_apagou_depois_da_queda_e_conflito():
    plano = V.decidir_por_chave("t", {1: "M"}, {}, {1: "a"})   # o Mac mudou o que o Windows apagou
    assert plano.conflitos == [1]


def test_repetir_depois_de_transmitido_nao_acha_nada():
    """O Windows já igual ao Mac: a segunda volta não vê conflito, mesmo diferente do marco."""
    mac = {1: "x", 2: "y"}
    plano = V.decidir_por_chave("t", mac, dict(mac), {1: "a"})
    assert not plano.mexe and not plano.conflitos


def test_tabela_sem_chave_troca_inteira_so_se_o_windows_nao_mexeu():
    marco = Counter({"a": 1, "b": 2})
    assert V.decidir_sem_chave("t", Counter({"a": 1}), marco, marco).trocar_tudo
    assert V.decidir_sem_chave("t", Counter({"a": 1}), Counter({"z": 1}), marco).conflitos
    assert not V.decidir_sem_chave("t", marco, Counter(marco), Counter()).mexe


def test_estrutura_diferente_para_antes():
    t = V.Tabela("t", ("a", "id"), ("id",))
    falhas = V.diferenca_de_estrutura({"t": t}, {"t": V.Tabela("t", ("id",), ("id",))}, {"t": t})
    assert falhas == ["t: as colunas não são as mesmas"]
    assert V.diferenca_de_estrutura({"t": t}, {}, {"t": t}) == ["t: falta no Windows"]
    sem_pk = V.Tabela("t", ("a", "id"))          # o marco vem sem constraints: não é diferença
    assert V.diferenca_de_estrutura({"t": t}, {"t": t}, {"t": sem_pk}) == []
    assert V.diferenca_de_estrutura({"t": t}, {"t": sem_pk}, {"t": t}) == [
        "t: a chave primária não é a mesma no Mac e no Windows"]


# ------------------------------------------------------------------ o reserva.env

ENV_PRINCIPAL = (
    'CG_MODO_RESERVA=0\n'
    'CG_PG_DSN="host=127.0.0.1 port=5434 user=cg dbname=cartorio"\n'
    'CG_RESERVA_LOCAL_DSN="host=127.0.0.1 port=5434 user=cg dbname=cartorio"\n'
    'CG_RESERVA_VOLTA_DSN="host=x port=5434 user=cg dbname=cartorio"\n')


def test_o_env_volta_ao_modo_reserva_so_na_conexao_do_sistema():
    novo = V.env_de_reserva(ENV_PRINCIPAL)
    assert 'CG_MODO_RESERVA=1\n' in novo
    assert 'CG_PG_DSN="host=127.0.0.1 port=5434 user=cg_leitor dbname=cartorio"' in novo
    assert 'CG_RESERVA_LOCAL_DSN="host=127.0.0.1 port=5434 user=cg dbname=cartorio"' in novo
    assert 'CG_RESERVA_VOLTA_DSN="host=x port=5434 user=cg dbname=cartorio"' in novo
    assert V.env_de_reserva(novo) == novo   # de novo não estraga
    assert V.modo_principal(ENV_PRINCIPAL) and not V.modo_principal(novo)


# ------------------------------------------------------------------ a ordem

def _passos(registro, *, faltas=(), problemas=(), divergentes=()):
    """Os passos do desligar com o «sim» (--gravar). O Windows não é mais travado: a transação
    condicionada linha a linha é que impede gravar por cima de quem lançou nele."""
    def passo(nome, volta=None):
        def f(*_):
            registro.append(nome)
            return volta
        return f
    return dict(gravar=True, conferir=passo("conferir", list(faltas)), mac_so_le=passo("mac_so_le"),
                despejar_mac=passo("despejar_mac"), separar_arquivos=passo("separar_arquivos"),
                montar_marco=passo("montar_marco"), planejar=passo("planejar", ([], list(problemas))),
                mostrar=passo("mostrar"), apagar_marco=passo("apagar_marco"),
                transmitir=passo("transmitir", 0),
                conferir_levadas=passo("conferir_levadas", list(divergentes)),
                refazer_replica=passo("refazer_replica"), limpar=passo("limpar"))


def test_a_ordem_do_desligar():
    feito = []
    assert V.executar_desligar(confirmacao="DESLIGAR", **_passos(feito)) == 0
    assert feito == ["conferir", "mac_so_le", "despejar_mac", "separar_arquivos", "montar_marco",
                     "planejar", "mostrar", "transmitir", "conferir_levadas", "refazer_replica", "limpar"]


def test_sem_a_frase_ou_sem_condicao_nada_se_mexe():
    feito = []
    assert V.executar_desligar(confirmacao="", **_passos(feito)) == 2 and feito == []
    assert V.executar_desligar(confirmacao="DESLIGAR", **_passos(feito, faltas=["x"])) == 2
    assert feito == ["conferir"]


def test_conflito_para_antes_de_transmitir():
    feito = []
    assert V.executar_desligar(confirmacao="DESLIGAR", **_passos(feito, problemas=["c"])) == 3
    assert "transmitir" not in feito and "refazer_replica" not in feito and feito[-1] == "mostrar"


def test_conferencia_que_nao_fecha_nao_solta_o_windows():
    feito = []
    assert V.executar_desligar(confirmacao="DESLIGAR", **_passos(feito, divergentes=["t"])) == 1
    assert feito[-1] == "conferir_levadas" and "refazer_replica" not in feito and "limpar" not in feito


# ------------------------------------------------------------------ os arquivos

def test_os_arquivos_novos_vao_para_uma_pasta_com_a_lista(tmp_path):
    raiz = tmp_path / "arquivos"
    (raiz / "2026").mkdir(parents=True)
    velho, novo = raiz / "2026" / "velho.pdf", raiz / "2026" / "novo.pdf"
    velho.write_text("v"); novo.write_text("n"); (raiz / ".DS_Store").write_text("x")
    import os
    os.utime(velho, (1000, 1000))
    destino = tmp_path / "volta"
    assert V.separar_arquivos({"arquivos": raiz}, 2000, destino) == 1
    assert (destino / "arquivos" / "2026" / "novo.pdf").read_text() == "n"
    assert "arquivos/2026/novo.pdf" in (destino / "LEIA-ME.txt").read_text(encoding="utf-8")


# ------------------------------------------------------------------ os scripts e o aplicativo

def test_os_scripts_do_mac_executam_e_o_assumir_chama_pelo_bash():
    modos = subprocess.run(["git", "ls-files", "-s", "installer/macos"], cwd=RAIZ,
                           capture_output=True, text=True, check=True).stdout
    for linha in modos.splitlines():
        modo, *_, nome = linha.split(None, 3)
        if nome.endswith(".sh"):
            assert modo == "100755", f"{nome} sem permissão de executar no repositório"
    assert 'exec /bin/bash "' in (MAC_OS / "assumir.sh").read_text(encoding="utf-8")


@pytest.mark.parametrize("script", ["principal.sh", "emergencia.sh", "assumir.sh",
                                    "instalar_aplicativo.sh", "sincronizar.sh"])
def test_os_scripts_tem_sintaxe_valida(script):
    assert subprocess.run(["bash", "-n", str(MAC_OS / script)]).returncode == 0


def test_principal_sem_frase_nao_faz_nada(tmp_path):
    (tmp_path / "reserva.env").write_text("CG_MODO_RESERVA=1\n", encoding="utf-8")
    amb = {"CG_RESERVA_PASTA": str(tmp_path), "HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    for acao in ("ligar", "desligar"):
        feito = subprocess.run(["bash", str(MAC_OS / "principal.sh"), acao], env=amb,
                               capture_output=True, text=True)
        assert feito.returncode == 2 and "Uso:" in feito.stdout
    estado = subprocess.run(["bash", str(MAC_OS / "principal.sh"), "estado"], env=amb,
                            capture_output=True, text=True)
    assert estado.stdout.splitlines()[0] == "RESERVA"


def test_o_emergencia_passa_o_nome_do_despejo():
    texto = (MAC_OS / "emergencia.sh").read_text(encoding="utf-8")
    assert 'DESPEJO=(--dump "$CG_DESPEJO")' in texto


@pytest.mark.skipif(shutil.which("osacompile") is None, reason="só no macOS")
def test_o_aplicativo_compila(tmp_path):
    feito = subprocess.run(["bash", str(MAC_OS / "instalar_aplicativo.sh")],
                           env={"CG_APLICATIVOS": str(tmp_path), "HOME": str(tmp_path),
                                "PATH": "/usr/bin:/bin"}, capture_output=True, text=True)
    assert feito.returncode == 0, feito.stderr
    assert (tmp_path / "Servidor reserva.app" / "Contents" / "Resources" / "Scripts" / "main.scpt").is_file()
