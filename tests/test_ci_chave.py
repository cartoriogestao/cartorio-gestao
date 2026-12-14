"""A chave da suíte (ci/chave/controlador.py), sem sistema: o pedido e a decisão."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "ci" / "chave"))

import controlador as C  # noqa: E402

# 23/11/2026 é segunda-feira.
SEG = dt.datetime(2026, 11, 23)


def em(dia: int, hora: str) -> dt.datetime:
    h, m = map(int, hora.split(":"))
    return SEG + dt.timedelta(days=dia, hours=h, minutes=m)


def pedido(**kw) -> C.Pedido:
    return C.ler_pedido(json.dumps(kw))


# --- o pedido ---------------------------------------------------------------
def test_sem_pedido_vale_o_expediente_para_a_ia():
    p = C.ler_pedido(None)
    assert p.modo == "auto" and p.agenda == C.AGENDA_PADRAO and not p.aviso


def test_pedido_que_nao_e_json_vale_o_automatico_com_aviso():
    p = C.ler_pedido("rm -rf /")
    assert p.modo == "auto" and p.aviso


def test_modo_desconhecido_nao_passa():
    assert C.ler_pedido(json.dumps({"modo": "; reboot"})).modo == "auto"


def test_janela_que_nao_confere_e_ignorada():
    p = pedido(agenda=[{"dias": [0], "inicio": "08:00", "fim": "12:00"},
                       {"dias": [9], "inicio": "08:00", "fim": "12:00"},
                       {"dias": [1], "inicio": "25:00", "fim": "12:00"},
                       {"dias": [True], "inicio": "08:00", "fim": "12:00"}])
    assert p.agenda == [{"dias": [0], "inicio": "08:00", "fim": "12:00"}]
    assert p.aviso


def test_agenda_vazia_e_suite_o_tempo_todo():
    p = pedido(agenda=[])
    assert C.posicao_desejada(p, em(0, "10:00"))[0] == "suite"
    assert C.proxima_troca(p, em(0, "10:00")) is None


# --- a posição desejada -----------------------------------------------------
def test_agenda_padrao_ia_no_expediente_suite_fora():
    p = C.ler_pedido(None)
    assert C.posicao_desejada(p, em(0, "08:00"))[0] == "ia"
    assert C.posicao_desejada(p, em(0, "17:59"))[0] == "ia"
    assert C.posicao_desejada(p, em(0, "18:00"))[0] == "suite"
    assert C.posicao_desejada(p, em(0, "07:59"))[0] == "suite"
    assert C.posicao_desejada(p, em(5, "10:00"))[0] == "suite"  # sábado


def test_janela_que_atravessa_a_meia_noite_conta_pelo_dia_do_comeco():
    p = pedido(agenda=[{"dias": [4], "inicio": "22:00", "fim": "06:00"}])  # sexta
    assert C.posicao_desejada(p, em(4, "23:00"))[0] == "ia"
    assert C.posicao_desejada(p, em(5, "05:59"))[0] == "ia"   # madrugada de sábado
    assert C.posicao_desejada(p, em(5, "06:00"))[0] == "suite"
    assert C.posicao_desejada(p, em(0, "02:00"))[0] == "suite"  # madrugada de segunda: domingo não está


def test_modo_fixo_vale_sobre_a_agenda():
    assert C.posicao_desejada(pedido(modo="suite"), em(0, "10:00"))[0] == "suite"
    assert C.posicao_desejada(pedido(modo="ia"), em(5, "10:00"))[0] == "ia"


def test_modo_com_prazo_volta_para_a_agenda_quando_vence():
    prazo = em(5, "12:00").timestamp()
    p = pedido(modo="ia", ate=prazo)
    assert C.posicao_desejada(p, em(5, "11:59")) == ("ia", "pelo app até 12:00")
    assert C.posicao_desejada(p, em(5, "12:00"))[0] == "suite"


def test_proxima_troca():
    p = C.ler_pedido(None)
    assert C.proxima_troca(p, em(0, "10:30")) == em(0, "18:00")
    assert C.proxima_troca(p, em(4, "19:00")) == em(7, "08:00")  # sexta à noite -> segunda


# --- a decisão --------------------------------------------------------------
def S(vm=True, executor=True, rodando=False) -> C.Situacao:
    return C.Situacao(vm_ligada=vm, executor_ligado=executor, suite_rodando=rodando)


def test_ia_espera_a_suite_em_andamento_terminar():
    assert C.decidir("ia", S(rodando=True)) == ([], "esperando")


def test_ia_desliga_executor_antes_da_vm():
    assert C.decidir("ia", S()) == (["desligar_executor", "desligar_vm"], "desligando")
    assert C.decidir("ia", S(executor=False)) == (["desligar_vm"], "desligando")
    assert C.decidir("ia", S(vm=False, executor=False)) == ([], "ia")


def test_suite_liga_vm_antes_do_executor():
    assert C.decidir("suite", S(vm=False, executor=False)) == (["ligar_vm", "ligar_executor"], "ligando")
    assert C.decidir("suite", S(executor=False)) == (["ligar_executor"], "ligando")
    assert C.decidir("suite", S(rodando=True)) == ([], "suite")


# --- a leitura do arquivo ---------------------------------------------------
def test_arquivo_do_pedido_nao_segue_link(tmp_path):
    pasta = tmp_path / "chave"
    pasta.mkdir(mode=0o755)
    alvo = tmp_path / "outro.json"
    alvo.write_text('{"modo": "ia"}')
    (pasta / "pedido.json").symlink_to(alvo)
    assert C.ler_arquivo_do_pedido(str(pasta / "pedido.json")) is None


def test_arquivo_do_pedido_em_pasta_aberta_e_recusado(tmp_path):
    pasta = tmp_path / "chave"
    pasta.mkdir()
    (pasta / "pedido.json").write_text('{"modo": "ia"}')
    os.chmod(pasta, 0o777)
    assert C.ler_arquivo_do_pedido(str(pasta / "pedido.json")) is None
    os.chmod(pasta, 0o755)
    assert C.ler_arquivo_do_pedido(str(pasta / "pedido.json")) == '{"modo": "ia"}'


# --- a prioridade da IA (27/11/2026) ----------------------------------------
def test_prioridade_so_vale_com_o_booleano():
    assert pedido(prioridade_ia=True).prioridade_ia is True
    assert pedido(prioridade_ia="sim").prioridade_ia is False
    assert pedido(prioridade_ia=1).prioridade_ia is False
    assert C.ler_pedido(None).prioridade_ia is False


def test_ia_em_uso_com_prioridade_passa_por_cima_da_agenda_e_do_fixo():
    sabado = em(5, "10:00")  # fora da janela da IA
    assert C.posicao_desejada(pedido(prioridade_ia=True), sabado, True) == ("ia", "IA em uso (prioridade)")
    assert C.posicao_desejada(pedido(modo="suite", prioridade_ia=True), sabado, True)[0] == "ia"


def test_suite_com_prazo_vale_sobre_a_prioridade():
    p = pedido(modo="suite", ate=em(5, "12:00").timestamp(), prioridade_ia=True)
    assert C.posicao_desejada(p, em(5, "11:00"), True) == ("suite", "pelo app até 12:00")
    assert C.posicao_desejada(p, em(5, "12:00"), True)[0] == "ia"  # o prazo venceu


def test_sem_prioridade_ou_sem_ia_em_uso_segue_a_agenda():
    sabado = em(5, "10:00")
    assert C.posicao_desejada(pedido(prioridade_ia=False), sabado, True)[0] == "suite"
    assert C.posicao_desejada(pedido(prioridade_ia=True), sabado, False)[0] == "suite"


def test_proxima_troca_com_a_ia_em_uso_e_prioridade_nao_tem_hora():
    assert C.proxima_troca(pedido(prioridade_ia=True), em(5, "10:00"), True) is None


def test_ollama_fora_do_ar_e_sem_ia_em_uso():
    assert C.ia_em_uso("http://127.0.0.1:9/api/ps") is False


def test_resposta_do_ollama(monkeypatch):
    class Resp:
        def __init__(self, corpo): self.corpo = corpo
        def read(self, n): return self.corpo
        def __enter__(self): return self
        def __exit__(self, *a): return False
    for corpo, esperado in [(b'{"models":[{"name":"qwen3:8b"}]}', True), (b'{"models":[]}', False),
                            (b'{"models":"x"}', False), (b'[]', False), (b'nao e json', False)]:
        monkeypatch.setattr(C.urllib.request, "urlopen", lambda *a, **k: Resp(corpo))
        assert C.ia_em_uso() is esperado


# --- a pasta do pedido some (07/12/2026) ------------------------------------
def _sem_registro(_msg):
    pass


def test_so_o_pedido_que_confere_inteiro_e_guardado():
    assert C.pedido_valido_para_guardar(None) is None
    assert C.pedido_valido_para_guardar("rm -rf /") is None
    assert C.pedido_valido_para_guardar(json.dumps({"modo": "; reboot"})) is None
    texto = C.pedido_valido_para_guardar(json.dumps({"modo": "ia", "prioridade_ia": True}))
    assert C.ler_pedido(texto).modo == "ia" and C.ler_pedido(texto).prioridade_ia is True


def _apontar_para(tmp_path, monkeypatch):
    pasta = tmp_path / "Shared" / "CartorioGestao" / "chave-da-suite"
    caminho = str(pasta / "pedido.json")
    monkeypatch.setattr(C, "PASTA_ESTADO", str(tmp_path / "root"))
    monkeypatch.setattr(C, "ULTIMO_PEDIDO", str(tmp_path / "root" / "ultimo-pedido.json"))
    monkeypatch.setattr(C.ler_arquivo_do_pedido, "__defaults__", (caminho,))
    monkeypatch.setattr(C.refazer_pasta_do_pedido, "__defaults__", (caminho,))
    (tmp_path / "Shared").mkdir()
    return pasta


def test_pedido_que_sumiu_vale_a_ultima_escolha_e_e_refeito(tmp_path, monkeypatch):
    import getpass
    import shutil
    pasta = _apontar_para(tmp_path, monkeypatch)
    eu = getpass.getuser()
    # 1. o titular escolheu «IA sempre»: a chave guarda a escolha
    pasta.mkdir(mode=0o755, parents=True)
    os.chmod(pasta, 0o755)
    (pasta / "pedido.json").write_text('{"modo": "ia"}')
    assert C.ler_pedido_com_reserva(eu, _sem_registro).modo == "ia"
    # 2. a pasta some: vale a última escolha (não o automático), e a pasta volta
    shutil.rmtree(pasta.parent)
    p = C.ler_pedido_com_reserva(eu, _sem_registro)
    assert p.modo == "ia" and p.aviso
    assert json.loads((pasta / "pedido.json").read_text())["modo"] == "ia"
    assert (pasta.stat().st_mode & 0o777) == 0o755
    # 3. no passo seguinte o pedido refeito vale normalmente, sem aviso
    p = C.ler_pedido_com_reserva(eu, _sem_registro)
    assert p.modo == "ia" and not p.aviso


def test_sem_ultima_escolha_vale_o_automatico(tmp_path, monkeypatch):
    _apontar_para(tmp_path, monkeypatch)
    assert C.ler_pedido_com_reserva(None, _sem_registro).modo == "auto"


def test_refazer_nao_segue_link_no_lugar_da_pasta(tmp_path):
    import getpass
    pasta = tmp_path / "mae" / "chave"
    pasta.parent.mkdir()
    alvo = tmp_path / "alvo"
    alvo.mkdir()
    pasta.symlink_to(alvo)
    C.refazer_pasta_do_pedido(getpass.getuser(), '{"modo": "ia"}', _sem_registro,
                              caminho=str(pasta / "pedido.json"))
    assert pasta.is_symlink() and not (alvo / "pedido.json").exists()


def test_dono_desconhecido_nao_refaz_nada(tmp_path):
    C.refazer_pasta_do_pedido("ninguem-com-esse-nome", '{"modo": "ia"}', _sem_registro,
                              caminho=str(tmp_path / "m" / "c" / "pedido.json"))
    assert not (tmp_path / "m").exists()


# --- a pasta-mãe em /Users/Shared, que todo usuário grava (09/12/2026) -------
def _registro():
    msgs = []
    return msgs, msgs.append


def _mae_de_outro_dono(mae, monkeypatch):
    # sem root, a pasta-mãe é do usuário do teste: «outro dono» é quem roda não ser ele
    eu = os.getuid()
    monkeypatch.setattr(C.os, "geteuid", lambda: eu + 4242)


def _mae_gravavel_por_todos(mae, monkeypatch):
    os.chmod(mae, 0o777)


def _mae_que_e_link(mae, monkeypatch):
    alvo = mae.parent / "alvo-da-mae"
    alvo.mkdir(mode=0o755)
    os.chmod(alvo, 0o755)
    mae.rmdir()
    mae.symlink_to(alvo)


@pytest.mark.parametrize("estragar", [_mae_de_outro_dono, _mae_gravavel_por_todos, _mae_que_e_link])
def test_pasta_mae_insegura_nao_refaz_nada(tmp_path, monkeypatch, estragar):
    import getpass
    mae = tmp_path / "Shared" / "CartorioGestao"
    mae.mkdir(parents=True, mode=0o755)
    os.chmod(mae, 0o755)
    estragar(mae, monkeypatch)
    msgs, registrar = _registro()
    C.refazer_pasta_do_pedido(getpass.getuser(), '{"modo": "ia"}', registrar,
                              caminho=str(mae / "chave-da-suite" / "pedido.json"))
    assert not os.path.lexists(mae / "chave-da-suite")
    assert not os.path.lexists(tmp_path / "Shared" / "alvo-da-mae" / "chave-da-suite")
    assert any("pasta-mãe de outro dono/insegura" in m for m in msgs)


def test_pasta_mae_do_root_e_so_dele_continua_refazendo(tmp_path):
    import getpass
    msgs, registrar = _registro()
    mae = tmp_path / "Shared" / "CartorioGestao"
    (tmp_path / "Shared").mkdir()
    C.refazer_pasta_do_pedido(getpass.getuser(), '{"modo": "ia"}', registrar,
                              caminho=str(mae / "chave-da-suite" / "pedido.json"))
    assert (mae.stat().st_mode & 0o777) == 0o755
    assert json.loads((mae / "chave-da-suite" / "pedido.json").read_text())["modo"] == "ia"
    assert not any("insegura" in m for m in msgs)


def test_o_chown_da_pasta_do_pedido_nao_segue_link(tmp_path, monkeypatch):
    import getpass
    chamadas = []
    chown, lchown = os.chown, os.lchown

    def chown_anotado(caminho, uid, gid, *, dir_fd=None, follow_symlinks=True):
        chamadas.append((str(caminho), follow_symlinks))
        return chown(caminho, uid, gid, follow_symlinks=follow_symlinks)

    def lchown_anotado(caminho, uid, gid):
        chamadas.append((str(caminho), False))
        return lchown(caminho, uid, gid)

    monkeypatch.setattr(C.os, "chown", chown_anotado)
    monkeypatch.setattr(C.os, "lchown", lchown_anotado)
    pasta = tmp_path / "Shared" / "CartorioGestao" / "chave-da-suite"
    (tmp_path / "Shared").mkdir()
    C.refazer_pasta_do_pedido(getpass.getuser(), '{"modo": "ia"}', _sem_registro,
                              caminho=str(pasta / "pedido.json"))
    assert (pasta / "pedido.json").exists()
    da_pasta = [seguir for caminho, seguir in chamadas if caminho == str(pasta)]
    assert da_pasta and not any(da_pasta)


def test_o_link_que_aparece_no_lugar_do_pedido_nao_e_seguido(tmp_path, monkeypatch):
    # A corrida: o pedido não existia na conferência (lexists), e um link aparece antes do
    # open. O O_EXCL | O_NOFOLLOW recusa; um O_TRUNC sobrescreveria o alvo do link.
    import getpass
    pasta = tmp_path / "Shared" / "CartorioGestao" / "chave-da-suite"
    pasta.mkdir(parents=True, mode=0o755)
    os.chmod(pasta.parent, 0o755)
    os.chmod(pasta, 0o755)
    alvo = tmp_path / "alvo-do-root"
    alvo.write_text("do root")
    caminho = pasta / "pedido.json"
    caminho.symlink_to(alvo)
    lexists = os.path.lexists
    monkeypatch.setattr(C.os.path, "lexists",
                        lambda p: False if str(p) == str(caminho) else lexists(p))
    with pytest.raises(OSError):
        C.refazer_pasta_do_pedido(getpass.getuser(), '{"modo": "ia"}', _sem_registro,
                                  caminho=str(caminho))
    assert alvo.read_text() == "do root" and caminho.is_symlink()
