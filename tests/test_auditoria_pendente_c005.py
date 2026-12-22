"""A linha de auditoria que não entra por causa do banco ocupado não se perde (C005).

A CAUSA, REPRODUZIDA AQUI (22/12/2026)
    `Database.log` grava depois do commit do ato, em conexão própria, e espera a
    trava única do banco só 800 ms, de propósito: a tela não pode ficar presa
    pela auditoria. Com a trava ocupada por mais tempo, o ato ficava gravado e a
    linha da auditoria sumia (só uma frase no log). Em dezembro foram 10.

O QUE ESTES TESTES GUARDAM
    - a trava ocupada é DE VERDADE (outra conexão com a transação aberta);
    - a linha vai para um arquivo, sem CPF em claro e sem segredo, e entra depois
      com a hora do fato e a marca de quando entrou, sem mexer na corrente;
    - não duplica: dois processos juntos, ou a queda entre o commit e o apagar;
    - não perde: a regravação que falha deixa o arquivo onde estava;
    - a tela continua esperando pouco, e nunca leva erro por isto.
Nomes e números fictícios.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import auditoria_cadeia as AC                                    # noqa: E402
import auditoria_pendente as AP                                  # noqa: E402
import banco_pg                                                  # noqa: E402
import compliance as CP                                          # noqa: E402
import identidade_do_robo as IDR                                 # noqa: E402
from bd_nativo import banco                                      # noqa: E402
from database import Database                                    # noqa: E402
from tools import recuperar_auditoria_perdida as REC             # noqa: E402


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "b.sqlite3")


class _Travado:
    """Outro balcão com a transação aberta: a trava única fica ocupada."""

    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.con = self.db.connect()
        banco(self.con)._escrita()
        return self

    def __exit__(self, *a):
        self.con.rollback()
        self.con.close()


def _linhas(db, acao=None):
    with db.connect() as con:
        todas = banco(con).ler("SELECT * FROM audit_logs ORDER BY id")
    return [x for x in todas if acao is None or x["action"] == acao]


def test_a_causa_o_ato_grava_e_a_auditoria_nao_entra_na_hora(db):
    with db.transaction() as con:
        banco(con).escrever("INSERT INTO settings(key,value) VALUES ('ato_c005','1')")
    with _Travado(db):
        inicio = time.monotonic()
        db.log(None, "automação", "ATO_C005", "TESTE", 7, {"numero": 501},
               agente="automação — teste", a_mando_de="Mario Exemplo")
        espera = time.monotonic() - inicio
    assert db.get_setting("ato_c005") == "1", "o ato está gravado"
    assert _linhas(db, "ATO_C005") == [], "e a auditoria não entrou na hora"
    assert 0.7 < espera < 3, f"a espera da tela continua curta ({espera:.1f} s)"
    # DEPOIS DA CORREÇÃO: a linha não sumiu, está à espera.
    [arquivo] = AP.pendentes(db)
    assert AP.ler(arquivo)["fato"]["action"] == "ATO_C005"


# ------------------------------------------------------------ a linha espera

def _adiar(db, acao="ATO_C005", quantas=1, **kw):
    """Grava auditoria com a trava ocupada: cada uma vira uma pendência."""
    kw.setdefault("agente", "automação — teste")
    kw.setdefault("a_mando_de", "Mario Exemplo")
    with _Travado(db):
        for i in range(quantas):
            db.log(None, "automação", acao, "TESTE", i + 1, {"numero": 500 + i}, **kw)


def _corrente_fecha(db):
    assert AC.divergencias(_linhas(db)) == []


def test_o_log_diz_adiada_e_nao_perdida(db, caplog):
    caplog.set_level(logging.WARNING, logger="cartorio.auditoria")
    _adiar(db)
    texto = " ".join(r.getMessage() for r in caplog.records)
    assert "AUDITORIA ADIADA" in texto and "AUDITORIA NAO GRAVADA" not in texto


def test_a_linha_entra_depois_com_a_hora_do_fato_e_a_marca(db):
    db.log(None, "a", "ANTES", agente="x", a_mando_de="y")
    _adiar(db)
    [arquivo] = AP.pendentes(db)
    fato = AP.ler(arquivo)["fato"]
    db.log(None, "a", "OUTRA_NO_MEIO", agente="x", a_mando_de="y")
    antes = _linhas(db)
    depois_de = datetime.now().replace(microsecond=0) + timedelta(minutes=3)

    r = AP.regravar(db, agora=depois_de)

    assert (r["gravadas"], r["restam"]) == (1, 0)
    agora = _linhas(db)
    assert agora[:-1] == antes, "nenhuma linha de antes mudou nem saiu do lugar"
    linha = agora[-1]
    assert linha["ts"] == fato["ts"], "a hora é a do fato"
    assert (linha["username_snapshot"], linha["agente"], linha["a_mando_de"]) == (
        "automação", "automação — teste", "Mario Exemplo")
    d = json.loads(linha["details"])
    assert d["numero"] == 500
    assert d[AP.CHAVE_DA_MARCA]["gravada_em"] == depois_de.isoformat(timespec="seconds")
    assert "locked" in d[AP.CHAVE_DA_MARCA]["motivo"]
    _corrente_fecha(db)


def test_a_marca_entra_no_hash_da_corrente(db):
    _adiar(db)
    AP.regravar(db)
    linhas = _linhas(db)
    linhas[-1]["details"] = linhas[-1]["details"].replace("gravada_em", "gravada_na_hora")
    assert [x["motivo"] for x in AC.divergencias(linhas)] == ["conteúdo mudou"]


@pytest.mark.parametrize("details, esperado", [
    (None, {}), ([1, 2], {"detalhes": [1, 2]}), ("frase", {"detalhes": "frase"})])
def test_detalhe_que_nao_e_dicionario_tambem_leva_a_marca(db, details, esperado):
    with _Travado(db):
        db.log(None, "a", "SEM_DICT", details=details, agente="x", a_mando_de="y")
    AP.regravar(db)
    d = json.loads(_linhas(db, "SEM_DICT")[0]["details"])
    assert d.pop(AP.CHAVE_DA_MARCA)["pendencia"]
    assert d == esperado


# --------------------------------------------------- nem segredo nem CPF

def test_o_arquivo_nao_tem_segredo_nem_cpf_em_claro(db):
    with _Travado(db):
        db.log(None, "a", "PENEIRA", "TESTE", 1, {
            "documento": "000.000.050-70", "senha": "segredo-c005",
            "teor": "parte de CPF 000.000.050-70, ou 00000005070, tel 99999990000",
            "documento_id": 45, "lista": [{"token": "abc-c005"}],
            "hash": "a" * 700}, agente="x", a_mando_de="y")
    [arquivo] = AP.pendentes(db)
    bruto = arquivo.read_text(encoding="utf-8")
    for proibido in ("000.000.050-70", "00000005070", "segredo-c005", "abc-c005"):
        assert proibido not in bruto
    AP.regravar(db)
    d = json.loads(_linhas(db, "PENEIRA")[0]["details"])
    assert "99999990000" in d["teor"], "telefone não é CPF"
    assert d["documento_id"] == 45 and len(d["hash"]) == 700, "nada é cortado"


@pytest.mark.skipif(os.name == "nt", reason="no Windows é a ACL da pasta, posta pelo vigia")
def test_so_o_dono_le_a_pasta_e_o_arquivo(db):
    _adiar(db)
    [arquivo] = AP.pendentes(db)
    assert arquivo.stat().st_mode & 0o077 == 0
    assert arquivo.parent.stat().st_mode & 0o077 == 0


# -------------------------------------------------------- quem agiu

def test_o_mandante_e_o_da_hora_do_fato(db):
    db.create_user("beatriz", "BEATRIZ EXEMPLO", "Senha#12345", "ADMIN")
    _adiar(db, a_mando_de=IDR.PELO_RESPONSAVEL)
    with db.transaction() as con:       # o responsável muda antes de a linha entrar
        banco(con).escrever("UPDATE users SET active = 0")
    db.create_user("carla", "CARLA EXEMPLO", "Senha#12345", "ADMIN")
    AP.regravar(db)
    assert _linhas(db, "ATO_C005")[0]["a_mando_de"] == "BEATRIZ EXEMPLO"


def test_sem_conexao_nenhuma_o_responsavel_se_resolve_ao_entrar(db, monkeypatch):
    db.create_user("beatriz", "BEATRIZ EXEMPLO", "Senha#12345", "ADMIN")

    def fora():
        raise sqlite3.OperationalError("connection refused")
    with monkeypatch.context() as m:
        m.setattr(db, "connect", fora)
        db.log(None, "automação", "SEM_REDE", agente="rotina", a_mando_de=IDR.PELO_RESPONSAVEL)
    AP.regravar(db)
    assert _linhas(db, "SEM_REDE")[0]["a_mando_de"] == "BEATRIZ EXEMPLO"


def test_quem_regrava_nao_empresta_o_nome_a_linha_sem_identidade(db, monkeypatch):
    with _Travado(db):
        db.log(None, None, "SEM_DONO")
    original = db.connect

    def declarada():
        con = original()
        IDR.declarar_na_sessao(con, "script que regrava", "Outra Pessoa", so_nesta_transacao=False)
        return con
    monkeypatch.setattr(db, "connect", declarada)
    AP.regravar(db)
    with original() as con:         # a conexão volta ao reservatório: limpa a declaração
        banco(con).ler("SELECT set_config('cg.agente','',false), set_config('cg.a_mando_de','',false)")
    linha = _linhas(db, "SEM_DONO")[0]
    assert linha["agente"] is None and linha["a_mando_de"] is None


# ------------------------------------------------- não duplica e não perde

def test_queda_entre_confirmar_e_apagar_nao_duplica(db, monkeypatch):
    _adiar(db)
    with monkeypatch.context() as m:
        m.setattr(AP, "_apagar", lambda arquivo: False)     # morreu antes de apagar
        assert AP.regravar(db)["gravadas"] == 1
    assert len(AP.pendentes(db)) == 1
    r = AP.regravar(db)
    assert (r["gravadas"], r["ja_estavam"], r["restam"]) == (0, 1, 0)
    assert len(_linhas(db, "ATO_C005")) == 1


def test_queda_antes_de_confirmar_nao_perde(db, monkeypatch):
    _adiar(db)

    class Caiu(BaseException):
        """O processo morto: nenhum `except Exception` o segura."""

    def cai(*a, **k):
        raise Caiu()
    with monkeypatch.context() as m:
        m.setattr(IDR, "registrar", cai)
        with pytest.raises(Caiu):
            AP.regravar(db)
    assert _linhas(db, "ATO_C005") == [] and len(AP.pendentes(db)) == 1
    assert AP.regravar(db)["gravadas"] == 1
    assert len(_linhas(db, "ATO_C005")) == 1


def test_banco_ainda_ocupado_deixa_tudo_no_disco(db):
    _adiar(db, quantas=2)
    db.BUSY_TIMEOUT_MS = 100
    with _Travado(db):
        r = AP.regravar(db)
    assert (r["gravadas"], r["falhas"], r["restam"]) == (0, 0, 2)
    assert AP.regravar(db)["gravadas"] == 2


def test_a_linha_que_o_banco_recusa_nao_segura_as_outras(db):
    with _Travado(db):
        db.log(987654, "ninguem", "USUARIO_QUE_NAO_EXISTE")      # chave estrangeira
        db.log(None, "a", "BOA", agente="x", a_mando_de="y")
    r = AP.regravar(db)
    assert (r["gravadas"], r["falhas"], r["restam"]) == (1, 1, 1)
    assert len(_linhas(db, "BOA")) == 1


_REGRAVA = """
import sys, json, time
from pathlib import Path
import automacao, auditoria_pendente as AP
db = automacao.database_leve(Path(sys.argv[1]))
while not Path(sys.argv[2]).exists():
    time.sleep(0.01)
print(json.dumps(AP.regravar(db)))
"""


def test_dois_processos_na_mesma_fila_gravam_cada_linha_uma_vez(db, tmp_path):
    base = {c: None for c in AP._CAMPOS}
    for i in range(25):
        assert AP.guardar(db, {**base, "ts": db.now(), "action": "CORRIDA", "entity_id": i,
                               "agente": "x", "a_mando_de": "y"}, "database is locked")
    largada = tmp_path / "largada"
    processos = [subprocess.Popen(
        [sys.executable, "-c", _REGRAVA, str(db.db_path), str(largada)], cwd=RAIZ,
        env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(3)]
    time.sleep(1.5)
    largada.touch()
    saidas = [p.communicate(timeout=120) for p in processos]
    assert all(p.returncode == 0 for p in processos), saidas
    feitos = [json.loads(s[0]) for s in saidas]
    assert sum(f["gravadas"] for f in feitos) == 25
    assert sorted(x["entity_id"] for x in _linhas(db, "CORRIDA")) == list(range(25))
    assert AP.pendentes(db) == []
    _corrente_fecha(db)


# ------------------------------------------------------- o arquivo pela metade

def test_arquivo_pela_metade_nao_entra_e_nao_se_apaga(db):
    _adiar(db)
    [arquivo] = AP.pendentes(db)
    inteiro = arquivo.read_text(encoding="utf-8")
    arquivo.write_text(inteiro[:-40], encoding="utf-8")
    r = AP.regravar(db)
    assert (r["gravadas"], r["ilegiveis"], r["restam"]) == (0, 1, 1)
    arquivo.write_text(inteiro.replace("Mario", "Maria"), encoding="utf-8")
    assert AP.regravar(db)["ilegiveis"] == 1, "conteúdo trocado: a soma não confere"
    assert _linhas(db, "ATO_C005") == []


def test_o_provisorio_de_quem_morreu_so_se_usa_depois_de_velho(db):
    _adiar(db)
    [arquivo] = AP.pendentes(db)
    provisorio = arquivo.rename(arquivo.with_name(arquivo.name + ".tmp"))
    assert AP.pendentes(db) == [], "pode ter alguém escrevendo nele"
    velho = time.time() - 3600
    os.utime(provisorio, (velho, velho))
    assert AP.regravar(db)["gravadas"] == 1
    assert not provisorio.exists() and len(_linhas(db, "ATO_C005")) == 1


# --------------------------------------------------- a tela não paga por isto

def test_sem_banco_e_sem_arquivo_fica_o_log_de_sempre_e_nenhum_erro(db, caplog):
    AP.pasta(db).write_text("", encoding="utf-8")      # a pasta não pode nascer
    caplog.set_level(logging.ERROR, logger="cartorio.auditoria")
    _adiar(db)
    texto = " ".join(r.getMessage() for r in caplog.records)
    assert "AUDITORIA NAO GRAVADA" in texto and "acao=ATO_C005" in texto


def test_no_servidor_reserva_nada_se_guarda_nem_se_regrava(db, monkeypatch):
    _adiar(db)
    monkeypatch.setattr(banco_pg, "_reserva", lambda: True)
    assert AP.guardar(db, {"ts": db.now(), "action": "X"}, "somente leitura") is None
    assert AP.regravar(db)["restam"] == 1


def test_na_contingencia_o_principal_nao_regrava(db, monkeypatch):
    import contingencia
    _adiar(db)
    monkeypatch.setattr(contingencia, "ativo", lambda d=None: True)
    assert AP.regravar(db)["restam"] == 1
    assert _linhas(db, "ATO_C005") == []


def test_o_vigia_regrava_ao_subir(db):
    _adiar(db)
    AP.iniciar_vigia(db, intervalo=3600)
    fim = time.monotonic() + 20
    while AP.pendentes(db) and time.monotonic() < fim:
        time.sleep(0.05)
    assert len(_linhas(db, "ATO_C005")) == 1
    texto = (RAIZ / "app.py").read_text(encoding="utf-8")
    assert "auditoria_pendente.iniciar_vigia(db)" in texto, "o servidor liga o vigia"


# ------------------------------------------------------------ o compliance

AGORA = datetime(2026, 12, 22, 20, 0, 0)


def _compliance(db, regra, pasta=None, agora=AGORA):
    with db.connect() as con:
        return regra(CP.Contexto(con=con, agora=agora, pasta_dados=pasta))


def _pendencia_de(db, quando):
    onde = AP.pasta(db)
    onde.mkdir(exist_ok=True)
    (onde / f"{quando:%Y%m%dT%H%M%S%f}_abc.json").write_text("{}", encoding="utf-8")


def test_o_compliance_olha_a_mesma_pasta():
    assert CP.PASTA_DA_AUDITORIA_PENDENTE == AP.NOME_DA_PASTA
    assert ("AUDITORIA_NAO_ENTROU", CP.regra_auditoria_que_nao_entrou) in CP.REGRAS


@pytest.mark.parametrize("espera, gravidade", [
    (timedelta(minutes=5), None), (timedelta(hours=2), "ATENCAO"), (timedelta(hours=30), "CRITICO")])
def test_o_compliance_avisa_a_pendencia_velha(db, espera, gravidade):
    _pendencia_de(db, AGORA - espera)
    achados = _compliance(db, CP.regra_auditoria_que_nao_entrou, db.db_path.parent)
    assert [a["gravidade"] for a in achados] == ([gravidade] if gravidade else [])
    assert all(a["area"] in CP.AREAS for a in achados), "senão o relatório não o mostra"


def _rodada(db, inicio, detalhe, fim=None):
    import automacao_schema
    with db.transaction() as con:
        automacao_schema.init_automacao_schema(con)
        bd = banco(con)
        bd.escrever("""INSERT INTO au_processos (codigo, nome, agenda, ativo, criado_em)
                       VALUES ('TESTE_C005', 'Teste', '{}', 0, 'x')
                       ON CONFLICT (codigo) DO NOTHING""")
        pid = bd.valor("SELECT id FROM au_processos WHERE codigo = 'TESTE_C005'")
        return int(bd.escrever(
            """INSERT INTO au_execucoes (processo_id, iniciada_em, terminada_em, situacao,
                      detalhe_tecnico) VALUES (%s,%s,%s,'OK',%s) RETURNING id""",
            (pid, inicio, fim or inicio, detalhe))[0]["id"])


# A frase como ela fica em `au_execucoes`: os acentos do Windows chegam quebrados.
_FRASE = ("AUDITORIA NAO GRAVADA (OperationalError): database is locked user=automa\ufffd\ufffdo "
          "agente=automa\ufffd\ufffdo \ufffd teste a_mando_de={mando} acao={acao} {ent} {det}")


def _frase(acao="PROTESTO_AVISO", ent="pt_avisos#77", det='{"numero": 501}', mando="PELO_RESPONSAVEL"):
    return _FRASE.format(acao=acao, ent=ent, det=det, mando=mando)


def test_o_compliance_avisa_a_linha_perdida_e_nao_abre_tarefa(db):
    _rodada(db, "2026-12-22T15:30:20", "código 0\n--- erros (fim) ---\n" + _frase() + "\n" + _frase())
    _rodada(db, "2026-12-01T10:00:00", _frase(acao="VELHA"))
    [a] = _compliance(db, CP.regra_auditoria_que_nao_entrou)
    assert a["gravidade"] == "CRITICO" and a["titulo"].startswith("2 linha(s)")
    assert "PROTESTO_AVISO" in a["detalhe"] and "VELHA" not in a["detalhe"]
    with db.connect() as con:
        antes = banco(con).valor("SELECT count(*) FROM tasks")
        CP.rodar(con, CP.Contexto(con=con, agora=AGORA, agendador=[], saude=lambda: {}))
        assert banco(con).valor("SELECT count(*) FROM tasks") == antes, "é aviso, nunca tarefa"
        assert banco(con).valor("SELECT count(*) FROM cp_achados WHERE chave = 'AUDITORIA:perdida'") == 1


def _corrente_no_compliance(db, agora):
    return _compliance(db, CP.regra_cadeia_da_auditoria, agora=agora)


def test_a_linha_que_entrou_depois_nao_quebra_a_janela_da_corrente(db):
    """A janela do compliance tem 30 dias. Cortada pela hora, a linha atrasada cuja
    hora cai antes do corte sumia do meio, e a corrente boa saía como CRÍTICA."""
    base = {c: None for c in AP._CAMPOS}
    with db.transaction() as con:
        for ts in ("2026-12-01T10:00:00", "2026-12-20T10:00:00"):
            IDR.registrar(con, ts=ts, user_id=None, username="a", action="NORMAL",
                          agente="x", a_mando_de="y")
    AP.guardar(db, {**base, "ts": "2026-12-15T10:00:00", "action": "ATRASADA",
                    "agente": "x", "a_mando_de": "y"}, "database is locked")
    AP.regravar(db)
    with db.transaction() as con:
        IDR.registrar(con, ts="2026-12-23T10:00:00", user_id=None, username="a",
                      action="NORMAL", agente="x", a_mando_de="y")
    # corte em 18/12: entre a hora do fato (15) e a da vizinha (20)
    assert _corrente_no_compliance(db, datetime(2027, 1, 17, 10, 0, 0)) == []
    with db.transaction() as con:       # e a corrente mexida continua acusada
        banco(con).escrever("UPDATE audit_logs SET username_snapshot='z' WHERE action='ATRASADA'")
    assert len(_corrente_no_compliance(db, datetime(2027, 1, 17, 10, 0, 0))) == 1


# ----------------------------------------------- a recuperação das perdidas

@pytest.fixture()
def perdidas(db):
    """Duas linhas perdidas de um agente que a auditoria já conhece."""
    with db.transaction() as con:
        for ts, mando in (("2026-12-10T10:00:00", "MARIO EXEMPLO"), ("2026-12-23T10:00:00", "OUTRA PESSOA")):
            IDR.registrar(con, ts=ts, user_id=None, username="automação", action="QUALQUER",
                          agente="automação — teste", a_mando_de=mando)
    db.rodada = _rodada(db, "2026-12-22T15:30:20", "\n".join([
        "--- erros (fim) ---", _frase(),
        _frase(acao="DESPESA_CONCILIADA", ent="dp_despesas#9", det="{}", mando="superusuario (agente 1)"),
        _frase()[:120]]), fim="2026-12-22T15:31:48")
    return db


def _planejar(db):
    with db.connect() as con:
        return REC.planejar(con, desde="2026-12-01")


def test_o_ensaio_mostra_e_nao_grava(perdidas, capsys):
    antes = _linhas(perdidas)
    assert REC.main(["--banco", str(perdidas.db_path)]) == 0
    saida = capsys.readouterr().out
    assert "2 linha(s) a gravar" in saida and "1 recusada(s)" in saida and "ENSAIO" in saida
    assert _linhas(perdidas) == antes


def test_a_recuperacao_grava_uma_vez_marcada_e_com_o_nome_certo(perdidas, capsys):
    argumentos = ["--banco", str(perdidas.db_path), "--confirmar"]
    with pytest.raises(SystemExit):
        REC.main([*argumentos, "3"])
    assert _linhas(perdidas, "PROTESTO_AVISO") == [], "o número não confere: nada entra"
    assert REC.main([*argumentos, "2"]) == 0
    [linha] = _linhas(perdidas, "PROTESTO_AVISO")
    assert (linha["agente"], linha["a_mando_de"]) == ("automação — teste", "MARIO EXEMPLO")
    marca = json.loads(linha["details"])[AP.CHAVE_DA_MARCA]
    assert marca["pendencia"] == f"au_execucoes-{perdidas.rodada}-1"
    assert marca["gravada_em"] and "lançamento posterior" in marca["motivo"]
    [conciliada] = _linhas(perdidas, "DESPESA_CONCILIADA")
    assert conciliada["a_mando_de"] == "superusuario (agente 1)"
    assert json.loads(conciliada["details"])[AP.CHAVE_DA_MARCA]["hora_aproximada"] is True
    _corrente_fecha(perdidas)
    # de novo: já existem, e nada mais entra
    assert [p["situacao"] for p in _planejar(perdidas)].count("JA_EXISTE") == 2
    with pytest.raises(SystemExit):
        REC.main([*argumentos, "2"])
    assert len(_linhas(perdidas, "PROTESTO_AVISO")) == 1
    # e o compliance deixa de contar as recuperadas (a cortada continua)
    [a] = _compliance(perdidas, CP.regra_auditoria_que_nao_entrou)
    assert a["titulo"].startswith("1 linha(s)")


def test_a_que_a_auditoria_ja_tem_nao_se_repete(perdidas):
    with perdidas.transaction() as con:
        IDR.registrar(con, ts="2026-12-22T15:31:00", user_id=None, username="automação",
                      action="PROTESTO_AVISO", entity_type="pt_avisos", entity_id=77,
                      agente="automação — teste", a_mando_de="MARIO EXEMPLO")
    situacoes = {p["acao"]: p["situacao"] for p in _planejar(perdidas) if "acao" in p}
    assert situacoes == {"PROTESTO_AVISO": "JA_EXISTE", "DESPESA_CONCILIADA": "GRAVAR"}


def test_nome_que_nao_se_sabe_nao_se_inventa(perdidas):
    with perdidas.transaction() as con:     # dois agentes servem para o mesmo texto quebrado
        IDR.registrar(con, ts="2026-12-11T10:00:00", user_id=None, username="automação",
                      action="QUALQUER", agente="automaçõo — teste", a_mando_de="y")
    assert {p["situacao"] for p in _planejar(perdidas)} == {"RECUSADA"}
