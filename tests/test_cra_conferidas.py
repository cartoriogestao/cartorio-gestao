"""As respostas da CRA fora do banco — o seguimento do #741 (T051, 07/12/2026).

O que a verificação do #741 deixou para depois:

- R4: o que o oficial ou o substituto registraram no botão «Conferido» não
  aparecia em tela nenhuma — só no `.conferida.json`, na pasta dos arquivos;
- B2: a frase do clique levava o caminho inteiro da pasta dos arquivos, e o
  corte em 300 caracteres comia o fim — onde estava o arquivo;
- B5: `centrais_log_fora_do_banco.log` crescia sem fim;
- R6: faltava teste da recusa de mesmo nome em `conferidas`, do formulário
  só para quem pode e só na linha vermelha;
- a linha do arquivo que não se leu inteiro dizia «Veio conteúdo», o que não
  se sabe.

A REDE É SIMULADA — nenhuma chamada sai para a CRA. Dados fictícios.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import sqlite3
from types import SimpleNamespace

import pytest

import centrais_http as HTTP
import centrais_log as CLOG
import protesto_cra_pedidos as PCP

from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_cra_pedidos import (AGORA, DIA, NADA_CP, NADA_DP, con,  # noqa: F401
                                       porta, relatorio)


def _pasta_dos_arquivos(sessao):
    with sessao["app"].app_context():
        return sessao["app"].extensions["archive_root"]()


def _uma_vermelha(pasta, quando="2026-10-29T10:30:00", nome="DP0002910.261"):
    return PCP._gravar_em_disco(pasta, {"tipo": "DP"}, nome, "<sustacao/>", quando)


def _uma_apagada(pasta, quando="2026-10-29T10:31:00"):
    return PCP._gravar_em_disco(pasta, {"tipo": "DP"}, "DP0002911.261", NADA_DP, quando)


def _apagar_a_reserva(pasta):
    raiz = pasta / PCP.PASTA_DA_RESERVA
    for arquivo in sorted(raiz.rglob("*"), reverse=True):
        if arquivo.is_dir():
            arquivo.rmdir()
        else:
            arquivo.unlink()


# ----------------------------------------------- R4: as já conferidas


def test_a_conferida_aparece_com_quem_quando_e_o_que_se_fez(con, tmp_path):
    primeira = _uma_vermelha(tmp_path, "2026-10-29T10:30:00", "DP0002910.261")
    segunda = _uma_vermelha(tmp_path, "2026-10-30T09:00:00", "DP0003010.261")
    assert PCP.respostas_conferidas(tmp_path) == []
    PCP.conferir_resposta_fora_do_banco(
        tmp_path, primeira.name, motivo="conferido no portal da CRA, nada a lavrar",
        agora="2026-12-07T15:00:00", usuario="mario", papel="ADMIN")
    PCP.conferir_resposta_fora_do_banco(
        tmp_path, segunda.name, motivo="conferido no portal da CRA, lavrado à mão",
        agora="2026-12-07T16:00:00", usuario="carla", papel="MANAGER")
    lista = PCP.respostas_conferidas(tmp_path)
    # a conferida por último vem primeiro
    assert [(r["arquivo"], r["conferida_por"]) for r in lista] == [
        (segunda.name, "carla"), (primeira.name, "mario")]
    assert lista[0]["motivo"] == "conferido no portal da CRA, lavrado à mão"
    assert lista[0]["tipo"] == "DP" and lista[0]["nome"] == "DP0003010.261"
    assert lista[0]["recebida_em"].startswith("2026-10-30T09:00")
    assert lista[0]["conferida_em"] == "2026-12-07T16:00:00"
    assert len(PCP.respostas_conferidas(tmp_path, limite=1)) == 1


def test_a_decisao_que_nao_se_le_vira_linha_e_nao_erro(tmp_path):
    conferidas = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS
    conferidas.mkdir(parents=True)
    (conferidas / "20261029103000_DP_DP0002910.261.txt.conferida.json").write_bytes(
        b"{ isto nao e json")
    (conferidas / "20261029103100_DP_DP0002911.261.txt.conferida.json").write_text(
        "[1, 2]", encoding="utf-8")
    lista = PCP.respostas_conferidas(tmp_path)
    assert len(lista) == 2
    assert all(r["motivo"].startswith("a decisão não se lê") for r in lista)
    assert {r["tipo"] for r in lista} == {"DP"}


def test_o_atalho_na_pasta_das_conferidas_nao_se_segue(tmp_path):
    fora = tmp_path / "de_fora.json"
    fora.write_text(json.dumps({"motivo": "não devia aparecer"}), encoding="utf-8")
    conferidas = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS
    conferidas.mkdir(parents=True)
    (conferidas / "20261029103000_DP_DP0002910.261.txt.conferida.json").symlink_to(fora)
    assert PCP.respostas_conferidas(tmp_path) == []
    assert PCP.respostas_conferidas(None) == []


def test_a_tela_mostra_as_conferidas_sem_botao(s):
    pasta = _pasta_dos_arquivos(s)
    arquivo = _uma_vermelha(pasta, "2026-12-07T12:39:41")
    try:
        PCP.conferir_resposta_fora_do_banco(
            pasta, arquivo.name, motivo="conferido no portal da CRA, nada a lavrar",
            agora="2026-12-07T15:10:00", usuario="mario", papel="ADMIN")
        html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        _apagar_a_reserva(pasta)
    assert "data-cra-conferidas" in html
    assert "já conferidas" in html
    assert html.count("data-conferida>") == 1
    assert "conferido no portal da CRA, nada a lavrar" in html
    assert "2026-12-07 15:10" in html and "2026-12-07 12:39" in html
    # só leitura: nenhuma linha vermelha, nenhum formulário de conferir
    assert "data-cra-fora-do-banco" not in html
    assert "/protesto/cra/pedidos/fora-do-banco/conferir" not in html


def test_sem_conferidas_a_secao_nao_aparece(s):
    html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    assert "data-cra-conferidas" not in html


# --------------------------------------- B2: a frase cabe e diz onde está


@contextmanager
def _banco_ocupado():
    raise sqlite3.OperationalError("database is locked")
    yield None  # pragma: no cover


def test_a_frase_diz_o_nome_do_arquivo_e_nao_o_caminho_longo(tmp_path):
    funda = tmp_path.joinpath(*(["pasta_dos_arquivos_da_serventia"] * 8))
    funda.mkdir(parents=True)
    t, _ = porta({"desistencias": NADA_DP, "cancelamentos": NADA_CP,
                  "autorizacoes": NADA_CP})
    linhas = {l["tipo"]: l for l in PCP.trazer_do_dia(
        _banco_ocupado, t, dia=DIA, agora=AGORA, usuario="carla", pasta_reserva=funda)}
    dp = linhas["DP"]
    nome = os.path.basename(dp["onde"])
    assert nome in dp["frase"]
    assert "pasta_dos_arquivos_da_serventia" not in dp["frase"]
    assert f"na pasta {PCP.PASTA_DA_RESERVA}" in dp["frase"]
    # o que não se fez vem antes do que a CRA respondeu, e nada se perde
    assert dp["frase"].index("NÃO ficou registrada") < dp["frase"].index("nada veio")
    assert dp["frase"].endswith(".")
    # o caminho inteiro continua na linha, para a auditoria
    assert str(funda) in str(dp["onde"])


def test_a_falha_longa_nao_come_o_resto_da_frase(tmp_path):
    t, _ = porta({"desistencias": NADA_DP, "cancelamentos": NADA_CP,
                  "autorizacoes": NADA_CP})

    @contextmanager
    def ocupado_com_frase_longa():
        raise sqlite3.OperationalError("database is locked " + "x" * 2000)
        yield None  # pragma: no cover
    dp = {l["tipo"]: l for l in PCP.trazer_do_dia(
        ocupado_com_frase_longa, t, dia=DIA, agora=AGORA, usuario="carla",
        pasta_reserva=tmp_path)}["DP"]
    assert "x" * 200 not in dp["frase"]
    assert "nada veio" in dp["frase"]
    assert os.path.basename(dp["onde"]) in dp["frase"]
    assert len(dp["frase"]) < 700


# ------------------------------------------ B5: o arquivo do log gira


def _db_ocupado(tmp_path):
    def connect():
        raise sqlite3.OperationalError("database is locked")
    return SimpleNamespace(db_path=tmp_path / "cartorio_gestao.sqlite3", connect=connect)


def test_o_registro_fora_do_banco_gira_no_teto_e_a_leitura_ve_os_dois(tmp_path, monkeypatch):
    monkeypatch.setattr(CLOG, "_BANCO", _db_ocupado(tmp_path))
    monkeypatch.setattr(CLOG, "TETO_DO_REGISTRO_FORA_DO_BANCO", 400)
    for _ in range(6):
        CLOG.anotar_resposta("CRA", "RemessaPendente", HTTP.CentralHttpError("y"))
    atual = tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO
    girado = atual.with_name(atual.name + ".1")
    assert girado.is_file() and atual.is_file()
    assert atual.stat().st_size < 400 + 400
    vistas = CLOG.fora_do_banco(CLOG._BANCO, central="CRA",
                                operacoes=("RemessaPendente",), desde="2000-01-01")
    nas_duas = sum(len(a.read_text(encoding="utf-8").splitlines())
                   for a in (girado, atual))
    assert len(vistas) == nas_duas >= 2
    # o girado vem antes: a ordem é a da gravação
    assert [v["quando"] for v in vistas] == sorted(v["quando"] for v in vistas)


def test_o_girado_sozinho_ainda_se_le(tmp_path, monkeypatch):
    monkeypatch.setattr(CLOG, "_BANCO", _db_ocupado(tmp_path))
    CLOG.anotar_resposta("CRA", "RemessaPendente", HTTP.CentralHttpError("y"))
    atual = tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO
    os.replace(atual, atual.with_name(atual.name + ".1"))
    assert len(CLOG.fora_do_banco(CLOG._BANCO, central="CRA",
                                  operacoes=("RemessaPendente",),
                                  desde="2000-01-01")) == 1


# ------------------------------------------------------------------- R6


def test_nao_se_confere_por_cima_de_uma_conferida_de_mesmo_nome(con, tmp_path):
    arquivo = _uma_vermelha(tmp_path)
    conferidas = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS
    conferidas.mkdir(parents=True)
    (conferidas / arquivo.name).write_text("a de antes", encoding="utf-8")
    with pytest.raises(PCP.PedidoCraError, match="Já há uma resposta conferida"):
        PCP.conferir_resposta_fora_do_banco(
            tmp_path, arquivo.name, motivo="conferido no portal da CRA",
            agora=AGORA, usuario="carla", papel="MANAGER")
    assert (conferidas / arquivo.name).read_text(encoding="utf-8") == "a de antes"
    assert not (conferidas / f"{arquivo.name}.conferida.json").exists()
    assert arquivo.exists()


def test_o_formulario_so_na_linha_vermelha(s):
    pasta = _pasta_dos_arquivos(s)
    vermelha = _uma_vermelha(pasta, "2026-12-07T12:39:41")
    _uma_apagada(pasta, "2026-12-07T12:39:43")
    try:
        html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        _apagar_a_reserva(pasta)
    assert html.count("data-pede-acao") == 1
    assert html.count('action="/protesto/cra/pedidos/fora-do-banco/conferir"') == 1
    assert html.count(f'name="arquivo" value="{vermelha.name}"') == 1
    assert "DP0002911.261" in html  # a apagada aparece, sem formulário


def test_o_escrevente_ve_a_linha_vermelha_sem_o_formulario(cg_casa):
    from test_protesto_aviso_web import _sessao
    u = _sessao(cg_casa, "USER")
    pasta = _pasta_dos_arquivos(u)
    _uma_vermelha(pasta, "2026-12-07T12:39:42")
    try:
        html = u["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        _apagar_a_reserva(pasta)
    assert html.count("data-pede-acao") == 1
    assert "fora-do-banco/conferir" not in html
    assert "Só o oficial ou o substituto registram a conferência" in html


# --------------------------------- a linha do arquivo que não se leu inteiro


def test_o_arquivo_cortado_nao_diz_que_veio_conteudo(s):
    pasta = _pasta_dos_arquivos(s) / PCP.PASTA_DA_RESERVA
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "20261207123941_DP_DP0000712.261.txt").write_bytes(
        "<sustacao>DESISTÊ".encode("utf-8")[:-1])
    try:
        html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        _apagar_a_reserva(pasta.parent)
    assert "data-nao-abriu" in html
    assert "não se leu inteiro" in html
    assert "Veio conteúdo e ele não entrou no sistema" not in html
    assert html.count("data-pede-acao") == 1


def test_so_o_que_nao_abriu_tem_a_marca(con, tmp_path):
    _uma_vermelha(tmp_path, "2026-10-29T10:30:00")
    pasta = tmp_path / PCP.PASTA_DA_RESERVA
    (pasta / "20261029103100_DP_DP0002911.261.txt").write_bytes(b"\xff\xfe<x")
    fora = {r["nome"]: r for r in PCP.respostas_fora_do_banco(con, tmp_path)}
    assert fora["DP0002910.261"]["nao_abriu"] is False
    assert fora["DP0002911.261"]["nao_abriu"] is True


# =================== verificação do #746 (D1 a D6), 07/12/2026, à noite


def _linhas_nos_dois(tmp_path):
    atual = tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO
    girado = atual.with_name(atual.name + ".1")
    return sum(len(a.read_text(encoding="utf-8").splitlines())
               for a in (girado, atual) if a.exists())


def test_d1_duas_gravacoes_no_teto_giram_uma_vez_so(tmp_path, monkeypatch):
    """D1: a segunda gravação girava por cima do `.1` o arquivo recém-criado
    pela primeira, e a geração que acabara de girar se perdia inteira.

    As duas threads param juntas no `stat` (sem a trava, as duas veem o
    teto), e o segundo giro espera a primeira já ter gravado a linha dela —
    a ordem que perdia a geração. Com a trava, a segunda só confere o tamanho
    depois que a primeira terminou, e não gira de novo.
    """
    import threading
    import time
    monkeypatch.setattr(CLOG, "_BANCO", _db_ocupado(tmp_path))
    monkeypatch.setattr(CLOG, "TETO_DO_REGISTRO_FORA_DO_BANCO", 2000)
    atual = tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO
    geracao = [json.dumps({"quando": f"2026-12-07T12:{i:02d}:00", "central": "CRA",
                           "operacao": "RemessaPendente", "nivel": "INFO"})
               for i in range(40)]
    atual.write_text("\n".join(geracao) + "\n", encoding="utf-8")
    juntas = threading.Barrier(2)
    base = type(atual)

    class _Devagar(base):  # o `stat` em que as duas se encontram
        def stat(self, *a, **k):
            if self.name == CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO:
                try:
                    juntas.wait(timeout=0.5)
                except threading.BrokenBarrierError:
                    pass
            return super().stat(*a, **k)
    monkeypatch.setattr(CLOG, "registro_fora_do_banco",
                        lambda db: _Devagar(atual))
    giros = []
    replace_de_verdade = os.replace

    def replace_lento(origem, destino):
        giros.append(origem)
        if len(giros) == 2:
            time.sleep(0.3)  # a primeira já gravou a linha dela
        return replace_de_verdade(origem, destino)
    monkeypatch.setattr(CLOG.os, "replace", replace_lento)
    threads = [threading.Thread(target=CLOG.anotar_resposta,
                                args=("CRA", "RemessaPendente",
                                      HTTP.CentralHttpError("y")))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert len(giros) == 1
    assert _linhas_nos_dois(tmp_path) == len(geracao) + 2


def test_d2_o_giro_recusado_nao_leva_a_linha(tmp_path, monkeypatch):
    """D2: no Windows, o `os.replace` de arquivo aberto dá PermissionError, e
    a linha do momento não era gravada."""
    monkeypatch.setattr(CLOG, "_BANCO", _db_ocupado(tmp_path))
    monkeypatch.setattr(CLOG, "TETO_DO_REGISTRO_FORA_DO_BANCO", 10)

    def recusa(*_a, **_k):
        raise PermissionError("o arquivo está aberto por outro")
    monkeypatch.setattr(CLOG.os, "replace", recusa)
    for _ in range(3):
        CLOG.anotar_resposta("CRA", "RemessaPendente", HTTP.CentralHttpError("y"))
    assert _linhas_nos_dois(tmp_path) == 3
    assert len(CLOG.fora_do_banco(CLOG._BANCO, central="CRA",
                                  operacoes=("RemessaPendente",),
                                  desde="2000-01-01")) == 3


def _clique_ocupado(tmp_path, respostas):
    t, _ = porta({"desistencias": NADA_DP, "cancelamentos": NADA_CP,
                  "autorizacoes": NADA_CP, **respostas})
    return {l["tipo"]: l for l in PCP.trazer_do_dia(
        _banco_ocupado, t, dia=DIA, agora=AGORA, usuario="carla",
        pasta_reserva=tmp_path)}


def test_d3_k12_a_ocorrencia_longa_se_corta_e_o_codigo_fica(tmp_path):
    longa = "NÃO EXISTE DESISTÊNCIA NA DATA INFORMADA. " * 10
    dp = _clique_ocupado(tmp_path, {"desistencias": relatorio("0006", longa)})["DP"]
    assert dp["resultado"] == PCP.NADA
    assert "(código 0006)" in dp["frase"]
    assert longa.strip() not in dp["frase"]        # K12: o teto de 200 vale
    assert "…" in dp["frase"]
    assert len(dp["frase"]) < 600


def test_d3_o_aviso_longo_guarda_o_codigo_e_o_confira(tmp_path):
    longa = "OCORRÊNCIA SEM MANUAL " * 20
    ac = _clique_ocupado(tmp_path, {"autorizacoes": relatorio("0099", longa)})["AC"]
    assert ac["resultado"] == PCP.AVISO
    assert "(código 0099)" in ac["frase"]
    assert "confira na CRA" in ac["frase"]


def test_d4_a_cra_respondeu_nao_se_repete(tmp_path):
    linhas = _clique_ocupado(tmp_path, {"autorizacoes": relatorio("0099", "OUTRA")})
    ac = linhas["AC"]
    assert "respondeu: a CRA respondeu" not in ac["frase"]
    assert "A CRA respondeu com um relatório" in ac["frase"]
    # o «nada veio» segue com o prefixo, que ali não se repete
    assert "A CRA respondeu: nada veio" in linhas["DP"]["frase"]


def test_d4_na_recusa_a_recusa_vem_primeiro(tmp_path):
    dp = _clique_ocupado(
        tmp_path, {"desistencias": relatorio("0002", "NOME INVÁLIDO")})["DP"]
    assert dp["resultado"] == PCP.FALHA
    assert dp["frase"].index("a CRA recusou") < dp["frase"].index("NÃO ficou registrada")
    assert "(código 0002)" in dp["frase"]


def test_d5_a_conferida_mostra_papel_hash_e_motivo_com_teto(tmp_path):
    conferidas = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS
    conferidas.mkdir(parents=True)
    (conferidas / "20261029103000_DP_DP0002910.261.txt.conferida.json").write_text(
        json.dumps({"motivo": "m" * 300_000, "papel": "MANAGER",
                    "hash": "ab" * 32, "conferida_por": "carla",
                    "conferida_em": AGORA}), encoding="utf-8")
    [r] = PCP.respostas_conferidas(tmp_path)
    assert r["papel"] == "MANAGER" and r["hash"] == "ab" * 32
    assert len(r["motivo"]) == PCP.MOTIVO_NA_TELA and r["motivo"].endswith("…")


def test_d5_a_tela_das_conferidas_mostra_papel_e_hash(s):
    pasta = _pasta_dos_arquivos(s)
    arquivo = _uma_vermelha(pasta, "2026-12-07T12:39:41")
    try:
        feito = PCP.conferir_resposta_fora_do_banco(
            pasta, arquivo.name, motivo="conferido no portal da CRA, nada a lavrar",
            agora="2026-12-07T15:10:00", usuario="mario", papel="ADMIN")
        html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        _apagar_a_reserva(pasta)
    assert "(ADMIN)" in html
    assert f'title="{feito["hash"]}"' in html
    assert f'conteúdo {feito["hash"][:12]}…' in html


def test_k16_o_atalho_na_reserva_tem_a_marca_de_nao_abriu(con, tmp_path):
    pasta = tmp_path / PCP.PASTA_DA_RESERVA
    pasta.mkdir()
    fora = tmp_path / "de_fora.txt"
    fora.write_text("<sustacao/>", encoding="utf-8")
    (pasta / "20261029103000_DP_DP0002910.261.txt").symlink_to(fora)
    [r] = PCP.respostas_fora_do_banco(con, tmp_path)
    assert r["nao_abriu"] is True and r["pede_acao"] is True


def test_q1_o_caminho_que_se_move_e_o_que_a_pasta_listou(con, tmp_path, monkeypatch):
    """Q1 (CodeQL): o nome do formulário só serve para achar o arquivo; o
    caminho movido é o próprio objeto que `iterdir` devolveu. Não depende de
    o disco diferenciar maiúsculas."""
    arquivo = _uma_vermelha(tmp_path)
    listados = []
    classe = type(tmp_path)
    iterdir_de_verdade = classe.iterdir

    def iterdir_espiao(self):
        for a in iterdir_de_verdade(self):
            listados.append(a)
            yield a
    monkeypatch.setattr(classe, "iterdir", iterdir_espiao)
    movidos = []
    replace_de_verdade = os.replace

    def replace_espiao(origem, destino):
        movidos.append(origem)
        return replace_de_verdade(origem, destino)
    monkeypatch.setattr(PCP.os, "replace", replace_espiao)
    PCP.conferir_resposta_fora_do_banco(
        tmp_path, arquivo.name, motivo="conferido no portal da CRA",
        agora=AGORA, usuario="carla", papel="MANAGER")
    assert len(movidos) == 1
    assert any(movidos[0] is a for a in listados)


def test_o_nome_com_outra_caixa_nao_diz_que_o_arquivo_sumiu(con, tmp_path):
    arquivo = _uma_vermelha(tmp_path, nome="DP0002910.261")
    trocado = arquivo.name.replace("DP0002910", "dp0002910")
    assert trocado != arquivo.name
    with pytest.raises(PCP.PedidoCraError, match="maiúsculas e minúsculas"):
        PCP.conferir_resposta_fora_do_banco(
            tmp_path, trocado, motivo="conferido no portal da CRA",
            agora=AGORA, usuario="carla", papel="MANAGER")
    assert arquivo.exists()
    assert PCP.respostas_conferidas(tmp_path) == []
