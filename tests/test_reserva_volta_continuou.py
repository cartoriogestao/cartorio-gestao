"""O desligar quando o Windows CONTINUOU gravando (08/12/2026): a volta leva só o que o Mac gravou.

Os quatro pontos da correção (ordem do oficial, «Corrigir agora»):
1. o Windows que gravou à tarde: a linha só dele fica; a mesma linha mudada nos dois para tudo; a
   auditoria do Mac entra com id novo; o caminho das pastas do Mac não vai; número repetido para;
2. o marco nasce com a collation da casa (`public.cg_nocase`);
3. a gravação é no Windows, pelo psql de lá, com o usuário do sistema e o arquivo de senha do
   serviço — nenhuma senha passa por aqui;
4. sem o «sim» (--gravar), só a prévia.

A parte com banco usa um PostgreSQL descartável (`cg-pgteste subir <nome>`, e CG_PG_DSN).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tools"))

import reserva_volta as V  # noqa: E402


# ------------------------------------------------------------------ 1. a decisão, sem banco

def test_o_windows_gravou_a_tarde_a_mesma_linha_e_conflito():
    marco = {1: "a", 2: "b", 3: "c"}
    windows = {1: "a", 2: "W", 3: "c", 9: "w"}   # mudou a 2 e criou a 9 depois da queda
    mac = {1: "a", 2: "M", 3: "C"}                # mudou a 2 de outro jeito, e a 3
    plano = V.decidir_por_chave("t", mac, windows, marco)
    assert plano.conflitos == [2]
    assert plano.levar == [3]
    assert 9 not in plano.levar + plano.apagar + plano.conflitos   # a linha só do Windows fica


def test_a_linha_so_do_windows_fica_no_windows():
    marco = {1: "a", 2: "b"}
    windows = {1: "W", 5: "w"}                    # alterou a 1, apagou a 2, criou a 5
    plano = V.decidir_por_chave("t", dict(marco), windows, marco)
    assert not plano.mexe and not plano.conflitos


def test_o_windows_que_ja_tem_igual_nao_recebe_de_novo():
    """O protocolo de 08/12: o mesmo ato lançado nos dois, igual — não vai, e não é conflito."""
    plano = V.decidir_por_chave("t", {1: "a", 7: "x"}, {1: "a", 7: "x"}, {1: "a"})
    assert plano.iguais == [7] and not plano.mexe and not plano.conflitos


def test_o_que_so_o_mac_apagou_e_apagado():
    plano = V.decidir_por_chave("t", {1: "a"}, {1: "a", 2: "b", 3: "w"}, {1: "a", 2: "b"})
    assert plano.apagar == [2] and not plano.conflitos


def test_a_auditoria_do_mac_entra_com_id_novo_mesmo_com_o_id_tomado():
    marco = {1: "a"}
    windows = {1: "a", 2: "w"}                    # o Windows deu o id 2 à auditoria dele
    mac = {1: "a", 2: "m", 3: "n"}
    plano = V.decidir_por_chave("audit_logs", mac, windows, marco, id_novo=True)
    assert plano.id_novo == [2, 3] and not plano.conflitos and not plano.levar


def test_auditoria_alterada_ou_apagada_no_mac_e_conflito():
    plano = V.decidir_por_chave("audit_logs", {1: "X"}, {1: "a", 2: "b"}, {1: "a", 2: "b"}, id_novo=True)
    assert plano.conflitos == [1, 2]


def test_a_auditoria_ja_levada_nao_vai_duas_vezes():
    levar, iguais = V.separar_ja_levadas({10: "h1", 11: "h2", 12: "h1"}, Counter({"h1": 1, "z": 1}))
    assert iguais == [10] and levar == [11, 12]


def test_o_caminho_das_pastas_do_mac_nunca_vai():
    marco = {"(archive_root)": "win", "(outra)": "x"}
    mac = {"(archive_root)": "mac", "(outra)": "y"}
    plano = V.decidir_por_chave("settings", mac, dict(marco), marco, fora=["(archive_root)"])
    assert plano.fora == ["(archive_root)"] and plano.levar == ["(outra)"]
    assert V.chave_de_texto("archive_root") == "(archive_root)"


def test_tabela_sem_chave_que_so_o_windows_mexeu_fica():
    marco = Counter({"a": 1})
    assert not V.decidir_sem_chave("t", marco, Counter({"a": 1, "w": 1}), marco).mexe
    assert V.decidir_sem_chave("t", Counter({"m": 1}), marco, marco).trocar_tudo
    assert V.decidir_sem_chave("t", Counter({"m": 1}), Counter({"w": 1}), marco).conflitos


def test_as_maes_antes_das_filhas():
    ordem = V.ordem_das_tabelas(["atos", "protocolos", "audit_logs", "eventos"],
                                {"atos": {"protocolos"}, "eventos": {"atos", "protocolos"}})
    assert ordem.index("protocolos") < ordem.index("atos") < ordem.index("eventos")
    assert sorted(V.ordem_das_tabelas(["a", "b"], {"a": {"b"}, "b": {"a"}})) == ["a", "b"]  # ciclo


# ------------------------------------------------------------------ 2. a collation no marco

def test_o_marco_nasce_com_a_collation_da_casa():
    comandos = V.sql_do_public([("cg_nocase", "i", "und-u-ks-level2", False), ("x", "d", None, True)],
                               ["pg_trgm"])
    assert comandos[0] == 'CREATE EXTENSION IF NOT EXISTS "pg_trgm" SCHEMA public'
    assert comandos[1] == ('CREATE COLLATION IF NOT EXISTS public."cg_nocase" (provider = icu, '
                           "locale = 'und-u-ks-level2', deterministic = false)")
    assert len(comandos) == 2      # a padrão não se recria


# ------------------------------------------------------------------ 3. quem grava no Windows

DESTINO = V.Destino(ssh="principal", psql=r"C:\PG\bin\psql.exe",
                    arquivo_de_senha=r"C:\Dados\seguranca_pg\sistema.pgpass", pasta=r"C:\Dados\tmp")


def test_o_destino_vem_do_reserva_env_e_grava_como_o_usuario_do_sistema():
    env = {"CG_RESERVA_VOLTA_SSH": "principal", "CG_RESERVA_VOLTA_PSQL": r"C:\PG\bin\psql.exe",
           "CG_RESERVA_VOLTA_PGPASS": r"C:\x.pgpass", "CG_RESERVA_VOLTA_PASTA": r"C:\tmp"}
    d = V.Destino.do_ambiente(env)
    assert d.usuario == "cg_sistema" and d.porta == 5434
    assert V.Destino.do_ambiente({**env, "CG_RESERVA_VOLTA_PGPASS": ""}) is None
    assert V.testar_destino(None)[0].startswith("faltam CG_RESERVA_VOLTA_SSH")


def test_a_senha_nao_passa_por_aqui():
    roteiro = V.powershell_da_volta(DESTINO, "volta-1.sql")
    assert "$env:PGPASSFILE = 'C:\\Dados\\seguranca_pg\\sistema.pgpass'" in roteiro
    assert " -w " in roteiro and "-U cg_sistema" in roteiro
    assert "password" not in roteiro.lower() and "PGPASSWORD" not in roteiro
    assert "Remove-Item 'C:\\Dados\\tmp\\volta-1.sql'" in roteiro     # o SQL é apagado lá
    import base64
    assert base64.b64decode(V.codificado(roteiro)).decode("utf-16-le") == roteiro


def test_a_resposta_do_windows_em_cp850_nao_derruba_a_volta(tmp_path):
    """08/12, 22h: o primeiro teste real do destino quebrou no «Preparando módulos» do PowerShell,
    que vem em cp850 antes de o roteiro trocar a codificação. Depois de um COMMIT, isso derrubaria
    o desligar antes da conferência e da réplica."""
    arquivo = tmp_path / "volta.sql"
    arquivo.write_text("BEGIN;\nCOMMIT;\n", encoding="utf-8")

    def rodar(argv, **_):
        if argv[0] == "scp":
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        return subprocess.CompletedProcess(argv, 0, "COMMIT\nSAIDA 0\n".encode(),
                                           "Preparando módulos".encode("cp850"))
    assert V.transmitir_por_ssh(arquivo, DESTINO, rodar) == 0
    assert V._texto("prévia".encode("cp850")) == "prévia" and V._texto("prévia".encode()) == "prévia"
    roteiro = V.powershell_da_volta(DESTINO, "volta.sql")
    assert roteiro.startswith("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8;")
    assert "$ProgressPreference = 'SilentlyContinue'" in roteiro


def test_a_gravacao_so_vale_com_commit(tmp_path):
    arquivo = tmp_path / "volta-1.sql"
    arquivo.write_text("BEGIN;\nCOMMIT;\n", encoding="utf-8")
    chamadas = []

    def rodar(saida):
        def f(argv, **_):
            chamadas.append(argv)
            return subprocess.CompletedProcess(argv, 0, saida if argv[0] == "ssh" else "", "")
        return f

    assert V.transmitir_por_ssh(arquivo, DESTINO, rodar("BEGIN\nCOMMIT\nSAIDA 0\n")) == 0
    assert chamadas[0][:4] == ["scp", "-q", "-o", "BatchMode=yes"]
    assert chamadas[0][-1] == "principal:C:/Dados/tmp/volta-1.sql"
    assert V.transmitir_por_ssh(arquivo, DESTINO, rodar("ERROR: x\nSAIDA 3\n")) == 1
    assert V.transmitir_por_ssh(arquivo, DESTINO, rodar("SAIDA 0\n")) == 1          # sem COMMIT


# ------------------------------------------------------------------ 4. sem o «sim», só a prévia

def _passos(registro, *, faltas=(), problemas=(), recusa=0, divergentes=()):
    def passo(nome, volta=None):
        def f(*_):
            registro.append(nome)
            return volta
        return f
    return dict(conferir=passo("conferir", list(faltas)), montar_marco=passo("montar_marco"),
                planejar=passo("planejar", ([], list(problemas))), mostrar=passo("mostrar"),
                apagar_marco=passo("apagar_marco"), mac_so_le=passo("mac_so_le"),
                despejar_mac=passo("despejar_mac"), separar_arquivos=passo("separar_arquivos"),
                transmitir=passo("transmitir", recusa),
                conferir_levadas=passo("conferir_levadas", list(divergentes)),
                refazer_replica=passo("refazer_replica"), limpar=passo("limpar"))


def test_sem_o_sim_so_a_previa_e_nada_se_grava():
    feito = []
    assert V.executar_desligar(confirmacao="DESLIGAR", gravar=False, **_passos(feito)) == 0
    assert feito == ["conferir", "montar_marco", "planejar", "mostrar", "apagar_marco"]
    feito.clear()
    assert V.executar_desligar(confirmacao="DESLIGAR", gravar=False, **_passos(feito, problemas=["c"])) == 3
    assert "mac_so_le" not in feito and "transmitir" not in feito


def test_com_o_sim_a_ordem_da_volta():
    feito = []
    assert V.executar_desligar(confirmacao="DESLIGAR", gravar=True, **_passos(feito)) == 0
    assert feito == ["conferir", "mac_so_le", "despejar_mac", "separar_arquivos", "montar_marco",
                     "planejar", "mostrar", "transmitir", "conferir_levadas", "refazer_replica", "limpar"]


def test_com_o_sim_conflito_recusa_ou_conferencia_param_antes_da_replica():
    for kw, codigo, ultimo in ((dict(problemas=["c"]), 3, "mostrar"), (dict(recusa=1), 1, "transmitir"),
                               (dict(divergentes=["t 1"]), 1, "conferir_levadas")):
        feito = []
        assert V.executar_desligar(confirmacao="DESLIGAR", gravar=True, **_passos(feito, **kw)) == codigo
        assert feito[-1] == ultimo and "refazer_replica" not in feito


def test_sem_a_frase_nada_acontece():
    feito = []
    assert V.executar_desligar(confirmacao="", gravar=True, **_passos(feito)) == 2 and feito == []


def test_o_principal_sh_pede_gravar_na_tela():
    texto = (RAIZ / "installer" / "macos" / "principal.sh").read_text(encoding="utf-8")
    assert "desligar --confirmo DESLIGAR\n" in texto          # a prévia, sem --gravar
    assert 'read -r RESPOSTA' in texto and '[ "$RESPOSTA" != "GRAVAR" ]' in texto
    assert texto.index('read -r RESPOSTA') < texto.index("--gravar")


# ------------------------------------------------------------------ com banco: o ensaio da tarde

ESQUEMA = """
CREATE SCHEMA IF NOT EXISTS producao;
CREATE COLLATION IF NOT EXISTS public.cg_nocase (provider = icu, locale = 'und-u-ks-level2', deterministic = false);
CREATE TABLE producao.protocolos (id serial PRIMARY KEY, numero text UNIQUE, situacao text,
                                  assunto text COLLATE public.cg_nocase);
CREATE TABLE producao.atos (id serial PRIMARY KEY,
                            protocolo_id int REFERENCES producao.protocolos(id) ON DELETE CASCADE,
                            codigo text, selo text);
CREATE TABLE producao.settings (key text PRIMARY KEY, value text);
CREATE TABLE producao.audit_logs (id serial PRIMARY KEY, ts text, action text, details text,
                                  hash_anterior text, hash_linha text, hash_versao int);
CREATE TABLE producao.sem_chave (v text);
ALTER TABLE producao.sem_chave REPLICA IDENTITY FULL;
CREATE OR REPLACE FUNCTION public.encadear() RETURNS trigger LANGUAGE plpgsql AS $f$
DECLARE anterior text;
BEGIN
  SELECT hash_linha INTO anterior FROM producao.audit_logs WHERE hash_linha IS NOT NULL ORDER BY id DESC LIMIT 1;
  NEW.hash_anterior := anterior;
  NEW.hash_linha := md5(coalesce(NEW.ts, '') || coalesce(NEW.action, '') || coalesce(anterior, ''));
  NEW.hash_versao := 2;
  RETURN NEW;
END $f$;
CREATE TRIGGER encadear BEFORE INSERT ON producao.audit_logs FOR EACH ROW EXECUTE FUNCTION public.encadear();
INSERT INTO producao.protocolos (numero, situacao, assunto) VALUES ('P1', 'ABERTO', 'a'), ('P2', 'ABERTO', 'b');
INSERT INTO producao.atos (protocolo_id, codigo, selo) VALUES (1, '16.1', 'S1');
INSERT INTO producao.settings VALUES ('archive_root', 'C:\\dados'), ('outra', 'x');
INSERT INTO producao.audit_logs (ts, action) VALUES ('t1', 'LOGIN');
INSERT INTO producao.sem_chave VALUES ('a');
"""


@pytest.fixture(scope="module")
def cluster():
    dsn = (os.environ.get("CG_PG_DSN") or "").strip()
    if not dsn or not shutil.which("psql") or not shutil.which("pg_dump"):
        pytest.skip("sem PostgreSQL de teste (cg-pgteste subir <nome>, e CG_PG_DSN)")
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import make_conninfo
    nomes = {"mac": "volta_t_mac", "win": "volta_t_win"}
    with psycopg.connect(dsn, autocommit=True) as c:
        for n in list(nomes.values()) + [V.BANCO_DO_MARCO]:
            c.execute(f'DROP DATABASE IF EXISTS "{n}" WITH (FORCE)')
        for n in nomes.values():
            c.execute(f'CREATE DATABASE "{n}"')
    dsns = {k: make_conninfo(dsn, dbname=n) for k, n in nomes.items()}
    for d in dsns.values():
        with psycopg.connect(d, autocommit=True) as c:
            c.execute(ESQUEMA)
    yield dsns
    with psycopg.connect(dsn, autocommit=True) as c:
        for n in list(nomes.values()) + [V.BANCO_DO_MARCO]:
            c.execute(f'DROP DATABASE IF EXISTS "{n}" WITH (FORCE)')


def _rodar(dsn, sql):
    import psycopg
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute(sql)


def _psql(dsn, arquivo):
    return subprocess.run(["psql", "-X", "-q", "-d", dsn, "-f", str(arquivo)], capture_output=True, text=True)


def _plano(dsns, tmp_path):
    """O marco = o Mac de agora (o despejo de quando assumiu), restaurado pelo montar_marco."""
    marco = tmp_path / "marco.dump"
    subprocess.run(["pg_dump", "-Fc", "-n", "producao", "-d", dsns["mac"], "-f", str(marco)], check=True)
    return marco


def test_o_ensaio_da_tarde_com_tres_bancos(cluster, tmp_path):
    mac, win = cluster["mac"], cluster["win"]
    marco = _plano(cluster, tmp_path)
    V.montar_marco(mac, marco, shutil.which("pg_restore"))      # 2: nasce com a cg_nocase
    # à tarde, nos dois ao mesmo tempo
    _rodar(win, "INSERT INTO producao.audit_logs (ts, action) VALUES ('t2', 'ROBO');"
                "INSERT INTO producao.protocolos (numero, situacao) VALUES ('P3', 'ABERTO');"
                "INSERT INTO producao.sem_chave VALUES ('w');")
    _rodar(mac, "INSERT INTO producao.audit_logs (ts, action) VALUES ('t3', 'BALCAO'), ('t4', 'BALCAO');"
                "UPDATE producao.protocolos SET situacao = 'A_PAGAR' WHERE id = 2;"
                "INSERT INTO producao.atos (id, protocolo_id, codigo, selo) VALUES (10, 2, '16.45', NULL);"
                "UPDATE producao.settings SET value = '/Users/x/arquivos' WHERE key = 'archive_root';"
                "UPDATE producao.settings SET value = 'y' WHERE key = 'outra';")
    with (V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw,
          V.abrir(V.dsn_do_marco(mac)) as s, s.cursor() as cs):
        planos, problemas, tabs, esperado = V.planejar(
            cm, cw, cs, "producao", fora={"settings": [V.chave_de_texto("archive_root")]})
        por = {p.tabela: p for p in planos}
        assert problemas == []
        assert por["audit_logs"].id_novo == ["(2)", "(3)"]          # o id 2 do Mac é o do robô lá
        assert por["protocolos"].levar == ["(2)"] and por["atos"].levar == ["(10)"]
        assert por["settings"].fora == ["(archive_root)"] and por["settings"].levar == ["(outra)"]
        assert "sem_chave" not in por                               # só o Windows mexeu nela
        dados = V.dados_do_mac(cm, "producao", planos, tabs)
        ordem = V.ordem_das_tabelas([p.tabela for p in planos if p.mexe], V.maes(cm, "producao"))
    arquivo = tmp_path / "volta.sql"
    arquivo.write_text(V.sql_da_volta(planos, tabs, esperado, dados, "producao", ordem), encoding="utf-8")
    feito = _psql(win, arquivo)
    assert feito.returncode == 0, feito.stderr
    with V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw:
        assert V.conferir_levadas(cm, cw, "producao", planos, tabs) == []
        cw.execute("SELECT id, action FROM producao.audit_logs ORDER BY id")
        assert cw.fetchall() == [(1, "LOGIN"), (2, "ROBO"), (3, "BALCAO"), (4, "BALCAO")]
        cw.execute("SELECT count(*) FROM producao.audit_logs a JOIN producao.audit_logs b "
                   "ON b.id = a.id + 1 WHERE b.hash_anterior IS DISTINCT FROM a.hash_linha")
        assert cw.fetchone()[0] == 0                                 # a cadeia refeita lá
        cw.execute("SELECT value FROM producao.settings WHERE key = 'archive_root'")
        assert cw.fetchone()[0] == "C:\\dados"
        cw.execute("SELECT numero FROM producao.protocolos ORDER BY id")
        assert [r[0] for r in cw.fetchall()] == ["P1", "P2", "P3"]   # a do Windows ficou
        cw.execute("SELECT nextval(pg_get_serial_sequence('producao.atos', 'id'))")
        assert cw.fetchone()[0] > 10                                 # a sequência subiu
    # repetir a volta não acha nada a levar
    with (V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw,
          V.abrir(V.dsn_do_marco(mac)) as s, s.cursor() as cs):
        planos, problemas, _, _ = V.planejar(cm, cw, cs, "producao",
                                             fora={"settings": [V.chave_de_texto("archive_root")]})
        assert problemas == [] and not any(p.mexe for p in planos)
    V.apagar_marco(mac)


def test_a_mesma_linha_mudada_nos_dois_e_o_numero_repetido_param(cluster, tmp_path):
    mac, win = cluster["mac"], cluster["win"]
    marco = _plano(cluster, tmp_path)
    V.montar_marco(mac, marco, shutil.which("pg_restore"))
    _rodar(win, "UPDATE producao.protocolos SET situacao = 'PAGO' WHERE id = 1;"
                "INSERT INTO producao.atos (id, protocolo_id, codigo, selo) VALUES (50, 1, '16.2', 'S9');")
    _rodar(mac, "UPDATE producao.protocolos SET situacao = 'CANCELADO' WHERE id = 1;"
                "INSERT INTO producao.atos (id, protocolo_id, codigo, selo) VALUES (60, 1, '16.3', 'S9');")
    with (V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw,
          V.abrir(V.dsn_do_marco(mac)) as s, s.cursor() as cs):
        _, problemas, _, _ = V.planejar(cm, cw, cs, "producao")
    assert any(p.startswith("conflito em protocolos: (1)") for p in problemas)
    assert any("número repetido em atos: a linha (60) do Mac tem selo=S9" in p and "(50)" in p
               for p in problemas)
    V.apagar_marco(mac)


def _do_zero(cluster):
    for d in cluster.values():
        _rodar(d, "DROP SCHEMA producao CASCADE;" + ESQUEMA)


def _retrato(dsn):
    """O Windows inteiro, tabela por tabela (quantas linhas e o hash do conjunto)."""
    with V.abrir(dsn) as c, c.cursor() as cur:
        return {n: V.resumo(cur, "producao", t) for n, t in sorted(V.tabelas(cur, "producao").items())}


#: Condição do oficial (08/12/2026): linha que mudou no Windows entre a prévia e a gravação, ou
#: número que o Windows deu a outra linha nesse meio-tempo — nada é gravado, e a diferença aparece.
ENTRE_A_PREVIA_E_A_GRAVACAO = [
    ("atualizar_mudou",
     "UPDATE producao.protocolos SET situacao = 'MAC' WHERE id = 1",
     "UPDATE producao.protocolos SET situacao = 'BALCAO_WINDOWS' WHERE id = 1",
     "o Windows mudou protocolos depois da prévia (atualizar: 0 de 1 linhas como na prévia): "
     "(1) mudou no Windows. Nada foi gravado."),
    ("atualizar_sumiu",
     "UPDATE producao.protocolos SET situacao = 'MAC' WHERE id = 2",
     "DELETE FROM producao.protocolos WHERE id = 2",
     "o Windows mudou protocolos depois da prévia (atualizar: 0 de 1 linhas como na prévia): "
     "(2) sumiu do Windows"),
    ("inserir_chave_ja_existe",
     "INSERT INTO producao.atos (id, protocolo_id, codigo) VALUES (70, 1, '16.4')",
     "INSERT INTO producao.atos (id, protocolo_id, codigo) VALUES (70, 2, '16.9')",
     "o Windows mudou atos depois da prévia (inserir: 0 de 1 linhas como na prévia): "
     "(70) já existe no Windows"),
    ("apagar_linha_mudada",
     "DELETE FROM producao.atos WHERE id = 1",
     "UPDATE producao.atos SET codigo = '16.99' WHERE id = 1",
     "o Windows mudou atos depois da prévia (apagar: 0 de 1 linhas como na prévia): "
     "(1) mudou no Windows"),
    ("numero_tomado",
     "INSERT INTO producao.atos (id, protocolo_id, codigo, selo) VALUES (80, 1, '16.5', 'S7')",
     "INSERT INTO producao.atos (id, protocolo_id, codigo, selo) VALUES (81, 2, '16.6', 'S7')",
     "número repetido em atos: a linha (80) do Mac tem selo=S7, que o Windows já deu à linha (81)"),
]


@pytest.mark.parametrize("no_mac, no_meio_tempo, diferenca", [c[1:] for c in ENTRE_A_PREVIA_E_A_GRAVACAO],
                         ids=[c[0] for c in ENTRE_A_PREVIA_E_A_GRAVACAO])
def test_o_que_mudou_entre_a_previa_e_a_gravacao_desfaz_tudo(cluster, tmp_path, no_mac, no_meio_tempo,
                                                              diferenca):
    _do_zero(cluster)
    mac, win = cluster["mac"], cluster["win"]
    V.montar_marco(mac, _plano(cluster, tmp_path), shutil.which("pg_restore"))
    try:
        # o Mac lança, e mais uma auditoria e um protocolo novo, que iriam junto
        _rodar(mac, no_mac + ";INSERT INTO producao.audit_logs (ts, action) VALUES ('t9', 'MAC');"
                    "INSERT INTO producao.protocolos (id, numero, situacao) VALUES (90, 'P90', 'ABERTO')")
        with (V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw,
              V.abrir(V.dsn_do_marco(mac)) as s, s.cursor() as cs):
            planos, problemas, tabs, esperado = V.planejar(cm, cw, cs, "producao")
            assert problemas == []                                     # a prévia passou
            dados = V.dados_do_mac(cm, "producao", planos, tabs)
            ordem = V.ordem_das_tabelas([p.tabela for p in planos if p.mexe], V.maes(cm, "producao"))
        arquivo = tmp_path / "volta.sql"
        arquivo.write_text(V.sql_da_volta(planos, tabs, esperado, dados, "producao", ordem), encoding="utf-8")
        _rodar(win, no_meio_tempo)                                     # alguém lançou no Windows
        antes = _retrato(win)
        feito = _psql(win, arquivo)
        assert feito.returncode != 0
        assert diferenca in feito.stderr, feito.stderr                 # a diferença na tela
        assert _retrato(win) == antes                                  # nada foi gravado, nem a auditoria
    finally:
        V.apagar_marco(mac)


def test_sem_nada_no_meio_tempo_cada_escrita_confere_e_grava(cluster, tmp_path):
    """As mesmas cinco escritas, sem ninguém lançar no Windows: a transação fecha (COMMIT)."""
    _do_zero(cluster)
    mac, win = cluster["mac"], cluster["win"]
    V.montar_marco(mac, _plano(cluster, tmp_path), shutil.which("pg_restore"))
    try:
        _rodar(mac, "; ".join(c[1] for c in ENTRE_A_PREVIA_E_A_GRAVACAO[:1] + ENTRE_A_PREVIA_E_A_GRAVACAO[2:])
               + "; INSERT INTO producao.audit_logs (ts, action) VALUES ('t9', 'MAC')"
               "; INSERT INTO producao.sem_chave VALUES ('m1'), ('m2')")
        with (V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw,
              V.abrir(V.dsn_do_marco(mac)) as s, s.cursor() as cs):
            planos, problemas, tabs, esperado = V.planejar(cm, cw, cs, "producao")
            assert problemas == []
            assert {p.tabela: p for p in planos}["sem_chave"].trocar_tudo   # sem chave: inteira
            dados = V.dados_do_mac(cm, "producao", planos, tabs)
            ordem = V.ordem_das_tabelas([p.tabela for p in planos if p.mexe], V.maes(cm, "producao"))
        arquivo = tmp_path / "volta.sql"
        arquivo.write_text(V.sql_da_volta(planos, tabs, esperado, dados, "producao", ordem), encoding="utf-8")
        feito = _psql(win, arquivo)
        assert feito.returncode == 0, feito.stderr
        with V.abrir(mac) as m, m.cursor() as cm, V.abrir(win) as w, w.cursor() as cw:
            assert V.conferir_levadas(cm, cw, "producao", planos, tabs) == []
    finally:
        V.apagar_marco(mac)


def test_o_desligar_poe_o_processo_em_modo_reserva_para_refazer_a_replica(tmp_path, monkeypatch):
    """11/12/2026: o reserva.env mudou, mas o processo seguiu «principal» e a trava recusou
    refazer a réplica no fim do desligar. Depois do passo, a trava aceita o banco da reserva."""
    import reserva
    import trava_producao as TRAVA
    env = tmp_path / "reserva.env"
    env.write_text('CG_MODO_RESERVA=0\nCG_PG_DSN="host=127.0.0.1 port=5434 user=cg dbname=c"\n',
                   encoding="utf-8")
    monkeypatch.setenv("CG_MODO_RESERVA", "0")
    local = "host=127.0.0.1 port=5434 user=cg dbname=c"
    with pytest.raises(TRAVA.ProducaoProtegida):
        TRAVA.recusar_montar(local, "host=10.0.0.9 port=5432 dbname=c", "producao")
    reserva.ficar_em_modo_reserva(env)
    assert "CG_MODO_RESERVA=1" in env.read_text(encoding="utf-8")
    assert "user=cg_leitor" in env.read_text(encoding="utf-8")
    TRAVA.recusar_montar(local, "host=10.0.0.9 port=5432 dbname=c", "producao")


# ------------------------------------------------------------------ a volta automática (11/12/2026)

def test_whatsapp_e_ia_ficam_com_o_windows_mesmo_em_conflito():
    """Os dois servidores puxaram as mesmas mensagens: o que o Mac mexeu no WhatsApp não vai."""
    p = V.aplicar_regras(V.Plano("wa_mensagem", levar=[(225,)], conflitos=[(217,), (218,)]))
    assert not p.mexe and not p.conflitos and len(p.do_windows) == 3
    p = V.aplicar_regras(V.Plano("ia_uso", levar=[(1,)], conflitos=[(883,)]))
    assert not p.mexe and not p.conflitos
    p = V.aplicar_regras(V.Plano("dois_fatores", conflitos=[(1,)]))
    assert not p.conflitos


def test_dispensa_e_tarefa_levam_o_que_so_o_mac_mexeu_e_o_conflito_fica_no_windows():
    p = V.aplicar_regras(V.Plano("nu_aviso_dispensa", levar=[(11, 1)], conflitos=[(11, 2)]))
    assert p.levar == [(11, 1)] and not p.conflitos and p.do_windows == [(11, 2)]
    p = V.aplicar_regras(V.Plano("tasks", levar=[(838,)]))
    assert p.levar == [(838,)]


def test_conflito_nos_atos_continua_parando_a_volta():
    p = V.aplicar_regras(V.Plano("ge_envios", conflitos=[(15858,)]))
    assert p.conflitos == [(15858,)]
    p = V.aplicar_regras(V.Plano("rc_assentos", conflitos=[(8399,)]))
    assert p.conflitos == [(8399,)]


def test_o_windows_tem_de_responder_dez_minutos_seguidos(tmp_path):
    estado = tmp_path / "desde.txt"
    assert not V.windows_de_volta(estado, True, 1000.0)
    assert not V.windows_de_volta(estado, True, 1000.0 + 9 * 60)
    assert V.windows_de_volta(estado, True, 1000.0 + 10 * 60)
    # uma falha zera a conta
    assert not V.windows_de_volta(estado, False, 2000.0)
    assert not estado.exists()
    assert not V.windows_de_volta(estado, True, 3000.0)
    assert not V.windows_de_volta(estado, True, 3000.0 + 5 * 60)


def _instalacao(tmp_path, *, modo="0"):
    dados = tmp_path
    (dados / "contingencia").mkdir()
    env = dados / "reserva.env"
    env.write_text(f"CG_MODO_RESERVA={modo}\n", encoding="utf-8")
    marco = dados / "contingencia" / "assumir.dump"
    marco.write_bytes(b"x")
    return dados, env, marco


def _volta(monkeypatch, tmp_path, *, responde=True, codigo=0, modo="0", agora=0.0, dados=None):
    import reserva
    if dados is None:
        dados, env, marco = _instalacao(tmp_path, modo=modo)
    else:
        env, marco = dados / "reserva.env", dados / "contingencia" / "assumir.dump"
    chamadas = []
    monkeypatch.setattr(reserva, "_principal_responde", lambda dsn: responde)
    monkeypatch.setattr(V, "testar_destino", lambda d: [])

    def desligar_(*a, **k):
        chamadas.append(k)
        return codigo
    saida = reserva.volta_automatica("local", "principal", "producao", marco=marco, env=env,
                                     dados=dados, agora=agora, desligar_=desligar_)
    return saida, chamadas, dados


def test_volta_automatica_espera_e_depois_desliga_gravando(monkeypatch, tmp_path):
    saida, chamadas, dados = _volta(monkeypatch, tmp_path, agora=0.0)
    assert saida == 0 and not chamadas
    saida, chamadas, _ = _volta(monkeypatch, tmp_path, agora=600.0, dados=dados)
    assert saida == 0 and chamadas and chamadas[0]["gravar"] is True
    assert not (dados / "contingencia" / "windows-respondendo-desde.txt").exists()


def test_volta_automatica_nao_faz_nada_com_o_mac_reserva(monkeypatch, tmp_path):
    saida, chamadas, _ = _volta(monkeypatch, tmp_path, modo="1", agora=10_000.0)
    assert saida == 0 and not chamadas


def test_volta_automatica_desligada_pela_variavel(monkeypatch, tmp_path):
    monkeypatch.setenv("CG_RESERVA_VOLTA_AUTOMATICA", "0")
    saida, chamadas, _ = _volta(monkeypatch, tmp_path)
    assert saida == 0 and not chamadas


def test_conflito_para_e_a_sincronia_nao_insiste(monkeypatch, tmp_path):
    import reserva
    saida, chamadas, dados = _volta(monkeypatch, tmp_path, codigo=3, agora=0.0)
    saida, chamadas, _ = _volta(monkeypatch, tmp_path, codigo=3, agora=600.0, dados=dados)
    assert saida == 3 and len(chamadas) == 1
    assert (dados / "contingencia" / reserva.ARQUIVO_DE_CONFLITO).exists()
    saida, chamadas, _ = _volta(monkeypatch, tmp_path, codigo=3, agora=1200.0, dados=dados)
    assert saida == 3 and not chamadas


def test_desligar_que_parou_no_meio_e_tentado_de_novo(monkeypatch, tmp_path):
    dados, env, marco = _instalacao(tmp_path, modo="1")
    (dados / "contingencia" / "volta-em-andamento").write_text("x\n", encoding="utf-8")
    _volta(monkeypatch, tmp_path, agora=0.0, dados=dados)
    saida, chamadas, _ = _volta(monkeypatch, tmp_path, agora=600.0, dados=dados)
    assert saida == 0 and chamadas


def test_o_ssh_da_volta_tem_tempo_limite():
    vistos = []

    def rodar(argv, **k):
        vistos.append(argv)
        return subprocess.CompletedProcess(argv, 0, b"cg_sistema", b"")
    d = V.Destino(ssh="windows", psql="C:/psql.exe", arquivo_de_senha="C:/pgpass", pasta="C:/t")
    V.testar_destino(d, rodar)
    assert "ConnectTimeout=15" in vistos[0]
