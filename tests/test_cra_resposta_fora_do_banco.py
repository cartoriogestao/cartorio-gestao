"""A resposta da CRA que o banco não aceitou (T051, 07/12/2026).

O CASO. Com o banco ocupado por outra gravação (a trava única de escrita da
ponte, `banco_pg`, que sobe como «database is locked»), o «Baixar todas e
conferir» das 12:39 não gravou a resposta da desistência em
`pt_cra_consultas`. Três coisas saíram erradas:

1. a resposta era só «nada veio» (DP 0006), e a tela disse em vermelho «o
   arquivo veio e ficou guardado, mas não foi lido. Abra Pedidos da CRA» —
   antes de alguém olhar o texto;
2. o arquivo da reserva (`cra_pedidos/`) não aparecia em tela nenhuma: se
   fosse uma desistência de verdade, ninguém seria avisado;
3. a linha da chamada `RemessaPendente` no log das Centrais também não
   entrou (desiste em 800 ms), e a verificação «CRA — a remessa do dia foi
   baixada?» das 12:42 disse que ninguém tinha baixado.

A REDE É SIMULADA — nenhuma chamada sai para a CRA. Dados fictícios.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json

import sqlite3
from types import SimpleNamespace

import pytest

import centrais_http as HTTP
import centrais_log as CLOG
import protesto_cra_pedidos as PCP

from test_automacao import casa  # noqa: F401
from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_cra_pedidos import (AGORA, DIA, NADA_CP, NADA_DP, con,  # noqa: F401
                                       porta, transacao_de)


@contextmanager
def _banco_ocupado():
    raise sqlite3.OperationalError("database is locked")
    yield None  # pragma: no cover


def _trazer_com_o_banco_ocupado(respostas: dict, pasta) -> dict:
    t, _ = porta(respostas)
    return {l["tipo"]: l for l in PCP.trazer_do_dia(
        _banco_ocupado, t, dia=DIA, agora=AGORA, usuario="carla",
        pasta_reserva=pasta)}


# ------------------------------------------------- 1. a frase do clique


def test_nada_veio_com_o_banco_ocupado_nao_e_alarme_de_arquivo_nao_lido(tmp_path):
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": NADA_CP,
         "autorizacoes": NADA_CP}, tmp_path)
    dp = linhas["DP"]
    assert dp["resultado"] == PCP.NADA
    assert dp["codigo"] == "0006"
    assert dp["consulta_id"] is None and dp["fora_do_banco"] is True
    assert "nada veio" in dp["frase"]
    assert "NÃO ficou registrada" in dp["frase"]
    assert "ficou guardado" not in dp["frase"]
    assert dp["cor"] == "warning"
    assert dp.get("bruto_sem_lugar") is None


def test_resposta_com_conteudo_e_o_banco_ocupado_diz_que_nao_entrou(tmp_path):
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": "<sustacao/>", "cancelamentos": NADA_CP,
         "autorizacoes": NADA_CP}, tmp_path)
    dp = linhas["DP"]
    assert dp["resultado"] == PCP.NAO_LIDO and dp["cor"] == "danger"
    assert "NÃO entrou no sistema" in dp["frase"]
    assert "Respostas que não entraram no banco" in dp["frase"]
    assert "ficou guardado" not in dp["frase"]


def test_sem_banco_e_sem_disco_o_nada_veio_nao_vira_download(tmp_path):
    arquivo = tmp_path / "nao_e_pasta"
    arquivo.write_text("x", encoding="utf-8")     # o disco também recusa
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
         "autorizacoes": NADA_CP}, arquivo)
    assert linhas["DP"]["resultado"] == PCP.NADA
    assert linhas["DP"].get("bruto_sem_lugar") is None
    # O conteúdo sem lugar continua indo ao navegador.
    assert linhas["CP"]["resultado"] == PCP.NAO_LIDO
    assert linhas["CP"]["bruto_sem_lugar"] == "<sustacao/>"
    assert "aparece em «Pedidos da CRA»" not in linhas["CP"]["frase"]


# ------------------------------------------ 2. a reserva aparece na tela


def test_a_reserva_em_disco_aparece_e_so_o_conteudo_pede_acao(con, tmp_path):
    _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
         "autorizacoes": NADA_CP}, tmp_path)
    fora = {r["tipo"]: r for r in PCP.respostas_fora_do_banco(con, tmp_path)}
    assert set(fora) == {"DP", "CP", "AC"}
    assert fora["DP"]["resultado"] == PCP.NADA and not fora["DP"]["pede_acao"]
    assert fora["DP"]["conteudo"] == ""
    assert fora["CP"]["com_conteudo"] and fora["CP"]["pede_acao"]
    assert fora["CP"]["conteudo"] == "<sustacao/>"
    assert fora["CP"]["quando"].startswith(AGORA[:16])
    assert fora["CP"]["nome"] == PCP.nome_do_pedido("CP", DIA)


def test_o_conteudo_que_entrou_depois_nao_pede_mais_acao(con, tmp_path):
    _trazer_com_o_banco_ocupado(
        {"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
         "autorizacoes": NADA_CP}, tmp_path)
    # A consulta seguinte, com o banco livre, grava o MESMO arquivo.
    t, _ = porta({"desistencias": NADA_DP, "cancelamentos": "<sustacao/>",
                  "autorizacoes": NADA_CP})
    PCP.trazer_do_dia(transacao_de(con), t, dia=DIA, agora=AGORA,
                      usuario="carla", pasta_reserva=tmp_path)
    cp = next(r for r in PCP.respostas_fora_do_banco(con, tmp_path)
              if r["tipo"] == "CP")
    assert cp["no_banco"] is True and cp["pede_acao"] is False


# ------------------------- a verificação do #741 (agente 07): A1 a A3, B1, B3, B4


def test_a_desistencia_nao_some_atras_de_cinquenta_nada_veio(con, tmp_path):
    """A1: o corte vinha antes de classificar, e a desistência das 09:00 sumia
    atrás dos «nada veio» das 10:00 em diante. A que pede ação aparece sempre."""
    PCP._gravar_em_disco(tmp_path, {"tipo": "DP"}, "DP0002910.261",
                         "<sustacao/>", "2026-10-29T09:00:00")
    for i in range(PCP.APAGADAS_NA_TELA + 5):
        PCP._gravar_em_disco(tmp_path, {"tipo": "DP"}, "DP0002910.261", NADA_DP,
                             f"2026-10-29T10:{i // 60:02d}:{i % 60:02d}")
    fora = PCP.respostas_fora_do_banco(con, tmp_path)
    vermelhas = [r for r in fora if r["pede_acao"]]
    assert [r["quando"] for r in vermelhas] == ["2026-10-29T09:00:00"]
    assert len(fora) == PCP.APAGADAS_NA_TELA + 1
    # mais novas primeiro, e a vermelha no lugar dela
    assert fora[-1] is vermelhas[0]


def test_arquivo_com_utf8_cortado_vira_linha_vermelha_e_nao_derruba_nada(con, tmp_path):
    """A2: o UnicodeDecodeError não é OSError, e a tela inteira dava 500."""
    pasta = tmp_path / PCP.PASTA_DA_RESERVA
    pasta.mkdir()
    (pasta / "20261029103000_DP_DP0002910.261.txt").write_bytes(
        "<sustacao>DESIST\u00ca".encode("utf-8")[:-1])
    [r] = PCP.respostas_fora_do_banco(con, tmp_path)
    assert r["pede_acao"] is True
    assert "não abriu inteiro" in r["frase"]
    assert r["conteudo"].startswith("<sustacao>DESIST")


def test_a_resposta_crlf_sai_do_vermelho_quando_entra_no_banco(con, tmp_path):
    """A3: ler em modo texto trocava \r\n por \n, e o hash nunca batia."""
    crlf = "<sustacao>\r\n  <titulo protocolo=\"1\"/>\r\n</sustacao>\r\n"
    _trazer_com_o_banco_ocupado({"desistencias": crlf, "cancelamentos": NADA_CP,
                                 "autorizacoes": NADA_CP}, tmp_path)
    guardado = next((tmp_path / PCP.PASTA_DA_RESERVA).glob("*_DP_*.txt"))
    assert guardado.read_bytes() == crlf.encode("utf-8")
    dp = next(r for r in PCP.respostas_fora_do_banco(con, tmp_path) if r["tipo"] == "DP")
    assert dp["pede_acao"] is True
    con.execute(
        """INSERT INTO pt_cra_consultas(tipo, operacao, nome_pedido, pedida_em,
               resultado, bruto, hash_bruto, tamanho)
           VALUES ('DP', 'Desistencia', 'DP0002910.261', ?, 'RECEBIDO', ?, ?, ?)""",
        (AGORA, crlf, PCP._hash(crlf), len(crlf)))
    con.commit()
    dp = next(r for r in PCP.respostas_fora_do_banco(con, tmp_path) if r["tipo"] == "DP")
    assert dp["no_banco"] is True and dp["pede_acao"] is False


def test_a_resposta_vazia_com_o_banco_ocupado_nao_se_contradiz(tmp_path):
    """B1: «a consulta ficou registrada. A consulta NÃO ficou registrada»."""
    linhas = _trazer_com_o_banco_ocupado(
        {"desistencias": "", "cancelamentos": NADA_CP, "autorizacoes": NADA_CP},
        tmp_path)
    dp = linhas["DP"]
    assert dp["resultado"] == PCP.AVISO
    assert "respondeu vazio" in dp["frase"]
    assert "a consulta ficou registrada" not in dp["frase"]
    assert "NÃO ficou registrada" in dp["frase"]


def test_o_atalho_na_pasta_da_reserva_nao_se_segue(con, tmp_path):
    """B3: um link com nome válido mostrava o arquivo de fora da pasta."""
    de_fora = tmp_path / "de_fora.txt"
    de_fora.write_text("<sustacao>segredo de fora</sustacao>", encoding="utf-8")
    pasta = tmp_path / PCP.PASTA_DA_RESERVA
    pasta.mkdir()
    (pasta / "20261029103000_DP_DP0002910.261.txt").symlink_to(de_fora)
    [r] = PCP.respostas_fora_do_banco(con, tmp_path)
    assert r["pede_acao"] is True and "atalho" in r["frase"]
    assert "segredo" not in r["conteudo"]


def test_sem_pasta_ou_sem_reserva_nao_ha_resposta_fora_do_banco(con, tmp_path):
    assert PCP.respostas_fora_do_banco(con, None) == []
    assert PCP.respostas_fora_do_banco(con, tmp_path) == []
    (tmp_path / PCP.PASTA_DA_RESERVA).mkdir()
    (tmp_path / PCP.PASTA_DA_RESERVA / "qualquer.txt").write_text("x", encoding="utf-8")
    assert PCP.respostas_fora_do_banco(con, tmp_path) == []


# ------------------------------------- 3. o log das Centrais e a verificação


def _db_ocupado(tmp_path):
    def connect():
        raise sqlite3.OperationalError("database is locked")
    return SimpleNamespace(db_path=tmp_path / "cartorio_gestao.sqlite3", connect=connect)


def test_a_linha_que_o_banco_recusa_fica_no_arquivo_ao_lado_dele(tmp_path, monkeypatch):
    monkeypatch.setattr(CLOG, "_BANCO", _db_ocupado(tmp_path))
    ok = SimpleNamespace(status=200, metodo="POST", duracao_ms=900, tentativas=1,
                         url="https://exemplo.invalid/cra")
    assert CLOG.anotar_resposta("CRA", "RemessaPendente", ok, ambiente="PRODUCAO") is None
    assert CLOG.anotar_resposta("CRA", "Remessa", HTTP.CentralHttpError("caiu")) is None
    arquivo = tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO
    linhas = [json.loads(x) for x in arquivo.read_text(encoding="utf-8").splitlines()]
    assert [(x["operacao"], x["nivel"]) for x in linhas] == [
        ("RemessaPendente", "INFO"), ("Remessa", "ERRO")]
    assert "database is locked" in linhas[0]["erro"]
    hoje = datetime.now().date().isoformat()
    achadas = CLOG.fora_do_banco(CLOG._BANCO, central="cra",
                                 operacoes=("RemessaPendente",), desde=hoje)
    assert [x["operacao"] for x in achadas] == ["RemessaPendente"]
    assert CLOG.fora_do_banco(CLOG._BANCO, central="CRA",
                              operacoes=("RemessaPendente",), desde="2999-01-01") == []


def test_a_linha_recusada_vai_ao_arquivo_sem_cpf(tmp_path, monkeypatch):
    """B4: o arquivo fica fora do banco e da auditoria: passa pela mesma
    máscara do log das Centrais (CPF com os dois últimos dígitos)."""
    def connect():
        raise sqlite3.OperationalError("falhou para 000.000.001-91 (00000000191)")
    monkeypatch.setattr(CLOG, "_BANCO", SimpleNamespace(
        db_path=tmp_path / "cartorio_gestao.sqlite3", connect=connect))
    CLOG.anotar_resposta("CRA", "Remessa", HTTP.CentralHttpError("y"))
    texto = (tmp_path / CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO).read_text(encoding="utf-8")
    assert "falhou para" in texto
    assert "00000000191" not in texto and "000.000.001-91" not in texto


def test_sem_pasta_do_banco_a_linha_recusada_so_vai_ao_logging(monkeypatch):
    def connect():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(CLOG, "_BANCO", SimpleNamespace(connect=connect))
    assert CLOG.anotar_resposta("CRA", "Remessa", HTTP.CentralHttpError("y")) is None
    assert CLOG.fora_do_banco(CLOG._BANCO, central="CRA", operacoes=("Remessa",),
                              desde="2000-01-01") == []


def test_a_verificacao_conta_a_chamada_que_ficou_fora_do_banco(casa, tmp_path, monkeypatch):
    """A rodada das 12:42 de 07/12: a remessa tinha sido baixada às 12:39, e a
    linha do log não entrou. Não é «ninguém baixou»."""
    import automacao_processos as PROC
    import automacao_schema as SCH
    from test_automacao import SEG, _com_credencial, _ctx_cra
    db = casa["db"]
    _com_credencial(monkeypatch)
    agora = SEG.replace(hour=12, minute=42)
    assert "Ninguém baixou" in PROC.verificar_cra(_ctx_cra(db, tmp_path, agora))["relato"]
    arquivo = tmp_path / "fora.log"
    monkeypatch.setattr(CLOG, "registro_fora_do_banco", lambda _db: arquivo)
    arquivo.write_text(json.dumps({
        "quando": SEG.replace(hour=12, minute=39).isoformat(timespec="seconds"),
        "central": "CRA", "operacao": "RemessaPendente", "nivel": "INFO",
        "erro": "OperationalError: database is locked"}) + "\n" + json.dumps({
        "quando": SEG.replace(hour=12, minute=40).isoformat(timespec="seconds"),
        "central": "CRA", "operacao": "Remessa", "nivel": "ERRO",
        "erro": "OperationalError: database is locked"}) + "\n", encoding="utf-8")
    r = PROC.verificar_cra(_ctx_cra(db, tmp_path, agora))
    assert "Ninguém baixou" not in r["relato"]
    assert "1 chamada(s), a última às 12:39" in r["relato"]
    assert CLOG.NOME_DO_REGISTRO_FORA_DO_BANCO in r["relato"]
    assert r["situacao"] == SCH.OK
    assert any(a.get("fora_do_banco") == 1 for a in r["achados"])


# ------------------------------------------------------------- a tela


def _pasta_dos_arquivos(s):
    with s["app"].app_context():
        return s["app"].extensions["archive_root"]()


def test_a_tela_dos_pedidos_mostra_a_resposta_fora_do_banco(s):
    pasta = _pasta_dos_arquivos(s)
    criados = [
        PCP._gravar_em_disco(pasta, {"tipo": "DP"}, "DP0000712.261", NADA_DP,
                             "2026-12-07T12:39:41"),
        PCP._gravar_em_disco(pasta, {"tipo": "CP"}, "CP0000712.261",
                             "<sustacao>conteudo de exemplo</sustacao>",
                             "2026-12-07T12:39:43")]
    try:
        html = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
    finally:
        for arquivo in criados:
            arquivo.unlink()
    assert "data-cra-fora-do-banco" in html
    assert "Respostas que não entraram no banco" in html
    assert html.count("data-pede-acao") == 1
    assert "conteudo de exemplo" in html
    assert "2026-12-07 12:39" in html


def test_o_clique_com_o_banco_ocupado_diz_nada_veio_e_nao_registrado(s, monkeypatch):
    from test_protesto_cra_pedidos_web import _a_cra, _clicar
    _a_cra(monkeypatch, {"desistencias": NADA_DP, "cancelamentos": NADA_CP,
                         "autorizacoes": NADA_CP})
    criados = []

    def guardar_no_disco(transacao, consulta, nome, bruto, *, agora, usuario, pasta_reserva):
        criados.append(PCP._gravar_em_disco(pasta_reserva, consulta, nome, bruto, agora))
        return None, str(criados[-1]), "OperationalError: database is locked"
    monkeypatch.setattr(PCP, "_guardar_bruto", guardar_no_disco)
    try:
        html = _clicar(s).get_data(as_text=True)
    finally:
        for arquivo in criados:
            arquivo.unlink()
    assert "NÃO ficou registrada" in html
    assert "ficou guardado, mas não foi lido" not in html


def test_a_tela_abre_com_um_arquivo_estragado_na_reserva(s):
    """A2 na tela: na main ela abria; com o #741 (a432c21f), 500."""
    pasta = _pasta_dos_arquivos(s) / PCP.PASTA_DA_RESERVA
    pasta.mkdir(parents=True, exist_ok=True)
    estragado = pasta / "20261207123941_DP_DP0000712.261.txt"
    estragado.write_bytes("<sustacao>DESIST\u00ca".encode("utf-8")[:-1])
    try:
        r = s["c"].get("/protesto/cra/pedidos")
        html = r.get_data(as_text=True)
    finally:
        estragado.unlink()
    assert r.status_code == 200
    assert "Esperando a casa" in html
    assert "não abriu inteiro" in html
    assert html.count("data-pede-acao") == 1


# ------------------------------- A4: «conferido» tira a resposta da lista


def _uma_vermelha(pasta, quando="2026-10-29T10:30:00"):
    return PCP._gravar_em_disco(pasta, {"tipo": "DP"}, "DP0002910.261",
                                "<sustacao/>", quando)


def test_conferir_tira_da_lista_e_guarda_o_arquivo_com_a_decisao(con, tmp_path):
    arquivo = _uma_vermelha(tmp_path)
    [r] = PCP.respostas_fora_do_banco(con, tmp_path)
    assert r["pede_acao"]
    feito = PCP.conferir_resposta_fora_do_banco(
        tmp_path, arquivo.name, motivo="conferido no portal da CRA, lavrado à mão",
        agora=AGORA, usuario="mario", papel="ADMIN")
    assert PCP.respostas_fora_do_banco(con, tmp_path) == []
    guardado = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS / arquivo.name
    assert guardado.read_text(encoding="utf-8") == "<sustacao/>"
    decisao = json.loads((guardado.parent / f"{arquivo.name}.conferida.json")
                         .read_text(encoding="utf-8"))
    assert decisao["motivo"] == "conferido no portal da CRA, lavrado à mão"
    assert decisao["conferida_por"] == "mario" and decisao["papel"] == "ADMIN"
    assert decisao["hash"] == r["hash"] == feito["hash"]
    assert decisao["tipo"] == "DP" and decisao["conferida_em"] == AGORA


def test_conferir_pede_motivo_papel_e_um_arquivo_da_reserva(con, tmp_path):
    arquivo = _uma_vermelha(tmp_path)
    k = dict(agora=AGORA, usuario="carla")
    motivo = "conferido no portal da CRA"
    with pytest.raises(PCP.PedidoCraError, match="oficial ou o substituto"):
        PCP.conferir_resposta_fora_do_banco(tmp_path, arquivo.name, motivo=motivo,
                                            papel="USER", **k)
    with pytest.raises(PCP.PedidoCraError):
        PCP.conferir_resposta_fora_do_banco(tmp_path, arquivo.name, motivo="ok",
                                            papel="MANAGER", **k)
    for ruim in ("../de_fora.txt", "qualquer.txt", ""):
        with pytest.raises(PCP.PedidoCraError, match="não está na pasta"):
            PCP.conferir_resposta_fora_do_banco(tmp_path, ruim, motivo=motivo,
                                                papel="MANAGER", **k)
    assert [r["arquivo"] for r in PCP.respostas_fora_do_banco(con, tmp_path)] \
        == [arquivo.name]
    PCP.conferir_resposta_fora_do_banco(tmp_path, arquivo.name, motivo=motivo,
                                        papel="MANAGER", **k)
    with pytest.raises(PCP.PedidoCraError, match="não está mais"):
        PCP.conferir_resposta_fora_do_banco(tmp_path, arquivo.name, motivo=motivo,
                                            papel="MANAGER", **k)


def test_o_botao_conferido_na_tela_grava_a_auditoria(s):
    from database import Database
    from test_protesto_aviso_web import _token
    pasta = _pasta_dos_arquivos(s)
    arquivo = _uma_vermelha(pasta, "2026-12-07T12:39:41")
    conferido = (pasta / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS / arquivo.name)
    try:
        tela = s["c"].get("/protesto/cra/pedidos").get_data(as_text=True)
        assert "/protesto/cra/pedidos/fora-do-banco/conferir" in tela
        r = s["c"].post("/protesto/cra/pedidos/fora-do-banco/conferir",
                        data={"csrf_token": _token(tela), "arquivo": arquivo.name,
                              "motivo": "conferido no portal da CRA, nada a lavrar"},
                        follow_redirects=True)
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and "saiu da lista" in html
        assert "data-pede-acao" not in html
        assert conferido.is_file() and not arquivo.exists()
        logs = [l for l in Database(s["banco"]).list_logs(50)
                if l["action"] == "PROTESTO_CRA_RESERVA_CONFERIDA"]
        assert len(logs) == 1
        detalhe = json.loads(logs[0]["details"])
        assert detalhe["arquivo"] == arquivo.name
        assert detalhe["motivo"] == "conferido no portal da CRA, nada a lavrar"
    finally:
        for f in (arquivo, conferido, conferido.with_name(f"{arquivo.name}.conferida.json")):
            f.unlink(missing_ok=True)


def test_o_escrevente_nao_confere_a_resposta_fora_do_banco(cg_casa):
    from test_protesto_aviso_web import _sessao, _token
    u = _sessao(cg_casa, "USER")
    with u["app"].app_context():
        pasta = u["app"].extensions["archive_root"]()
    arquivo = _uma_vermelha(pasta, "2026-12-07T12:39:42")
    try:
        tela = u["c"].get("/protesto/remessas").get_data(as_text=True)
        r = u["c"].post("/protesto/cra/pedidos/fora-do-banco/conferir",
                        data={"csrf_token": _token(tela), "arquivo": arquivo.name,
                              "motivo": "conferido no portal da CRA"})
        assert r.status_code == 403
        assert arquivo.exists()
    finally:
        arquivo.unlink(missing_ok=True)


def test_o_segundo_clique_simultaneo_nao_troca_o_autor_da_conferencia(con, tmp_path):
    """R1: o `.json` era gravado antes de mover, e o segundo clique o reescrevia."""
    arquivo = _uma_vermelha(tmp_path)
    conferidas = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS
    conferidas.mkdir(parents=True)
    decisao = conferidas / f"{arquivo.name}.conferida.json"
    decisao.write_text('{"conferida_por": "mario"}', encoding="utf-8")  # o primeiro clique
    with pytest.raises(PCP.PedidoCraError, match="Outra pessoa"):
        PCP.conferir_resposta_fora_do_banco(
            tmp_path, arquivo.name, motivo="conferido no portal da CRA",
            agora=AGORA, usuario="carla", papel="MANAGER")
    assert json.loads(decisao.read_text(encoding="utf-8")) == {"conferida_por": "mario"}
    assert arquivo.exists()


def test_se_o_arquivo_nao_se_move_nao_sobra_decisao_orfa(con, tmp_path, monkeypatch):
    """R2: sem permissão para mover, o `.json` ficava de uma resposta vermelha."""
    arquivo = _uma_vermelha(tmp_path)

    def recusa(*_a, **_k):
        raise PermissionError("acesso negado")
    monkeypatch.setattr(PCP.os, "replace", recusa)
    with pytest.raises(PermissionError):
        PCP.conferir_resposta_fora_do_banco(
            tmp_path, arquivo.name, motivo="conferido no portal da CRA",
            agora=AGORA, usuario="carla", papel="MANAGER")
    conferidas = tmp_path / PCP.PASTA_DA_RESERVA / PCP.PASTA_DAS_CONFERIDAS
    assert list(conferidas.iterdir()) == []
    assert arquivo.exists()
    assert [r["pede_acao"] for r in PCP.respostas_fora_do_banco(con, tmp_path)] == [True]
