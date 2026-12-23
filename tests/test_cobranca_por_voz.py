"""A COBRANÇA POR VOZ (22/12/2026) — quem se chama, quando, com que palavras, e o que não se diz.

O QUE SE PROVA AQUI
    - a regra: rodadas, limite do dia, intervalo da «Imediata», xará, plural e gênero;
    - a leitura: cada fonte acusa o que a tela acusa, e some quando se resolve;
    - o que o público não pode ouvir: título do aviso, protocolo, nome de parte;
    - o tique: ensaio não toca, silêncio cala, erro de som não vira fala nem insiste;
    - a conexão que não grava.
O SOM em si não se prova aqui: só no Windows.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import comunicacao_avisos as CA     # noqa: E402
import voz_audio as AUD             # noqa: E402
import voz_cobranca as V            # noqa: E402
import voz_pendencias as P          # noqa: E402
import voz_programa as PROG         # noqa: E402
from bd_nativo import banco         # noqa: E402

TERCA = datetime(2026, 12, 22, 9, 30)
CFG = V.Config()
FIM = (14, 0)


def _p(tipo, n=1, chave=None, imediata=False):
    return V.Pendencia(tipo, n, chave or tipo, imediata)


def _pessoa(*pendencias, id=1, nome="Beatriz"):
    return V.Pessoa(id, nome.lower(), nome, pendencias)


# ================================================================ o texto

def test_uma_fala_junta_tudo_com_plural_e_genero():
    escolhidas = [(_pessoa(), [_p(V.TAREFAS, 3), _p(V.GERENCIA, 1, "gerencia:7")])]
    assert [f.texto for f in V.redigir(escolhidas, CFG)] == [
        "Atenção, Beatriz: um aviso da gerência e três tarefas vencidas ou críticas. Veja no sistema."]


def test_os_avisos_da_gerencia_se_somam_e_o_numero_grande_vai_em_algarismo():
    texto = V.redigir([(_pessoa(), [_p(V.GERENCIA, 1, "gerencia:1"), _p(V.GERENCIA, 1, "gerencia:2"),
                                    _p(V.TAREFAS, 37), _p(V.SELOS, 1)])], CFG)[0].texto
    assert "dois avisos da gerência, 37 tarefas vencidas ou críticas e um selo sem pagamento" in texto


@pytest.mark.parametrize("n, feminino, esperado", [(1, True, "uma"), (2, True, "duas"), (2, False, "dois"),
                                                   (20, False, "vinte"), (21, False, "21")])
def test_por_extenso(n, feminino, esperado):
    assert V.por_extenso(n, feminino) == esperado


def test_perto_do_balcao_fala_a_equipe_sem_nome():
    cfg = V.Config(falar_nome=False)
    falas = V.redigir([(_pessoa(), [_p(V.TAREFAS, 1)]), (_pessoa(id=2, nome="Carla"), [_p(V.TAREFAS, 2)])], cfg)
    assert len(falas) == 1 and "três tarefas" in falas[0].texto
    assert "Beatriz" not in falas[0].texto and "Carla" not in falas[0].texto
    assert falas[0].pessoas == ((1, (V.TAREFAS,)), (2, (V.TAREFAS,)))


def test_xara_leva_o_ultimo_nome():
    nomes = V.nomes_de_chamada({1: "BEATRIZ EXEMPLO DE SOUZA", 2: "Beatriz Exemplo", 3: "CARLA EXEMPLO", 4: "ANA"})
    assert nomes == {1: "Beatriz Souza", 2: "Beatriz Exemplo", 3: "Carla", 4: "Ana"}


# ================================================================ as rodadas

@pytest.mark.parametrize("hora, chave, so_caixa", [
    ("08:29", None, False), ("08:30", "08:30", False), ("08:45", "08:30", False), ("08:46", None, False),
    ("13:30", "13:30", False), ("14:00", "14:00", True), ("14:09", "14:00", True), ("14:10", None, False)])
def test_as_rodadas_do_dia(hora, chave, so_caixa):
    h, m = map(int, hora.split(":"))
    r = V.rodada_da_vez(CFG, TERCA.replace(hour=h, minute=m), FIM)
    assert (r and (r.chave[-5:], r.so_caixa)) == (chave and (chave, so_caixa))


def test_sabado_nao_tem_rodada_e_o_fim_fora_do_horario_tambem_nao():
    assert V.rodada_da_vez(CFG, datetime(2026, 12, 26, 9, 30), FIM) is None
    assert V.rodada_da_vez(CFG, TERCA.replace(hour=14, minute=0), (17, 0)) is None


def test_feriado_nacional_e_local():
    assert V.eh_feriado(date(2026, 12, 25), set())
    assert V.eh_feriado(date(2026, 12, 22), {date(2026, 12, 22)}) and not V.eh_feriado(date(2026, 12, 22), set())


def _tipos(pessoas, ditas=(), agora=TERCA, rodada=V.Rodada("r"), cfg=CFG):
    return [x.chave for _, xs in V.escolher(pessoas, ditas, agora, cfg, rodada) for x in xs]


def test_tres_vezes_por_dia_e_a_falha_de_som_nao_gasta():
    ditas = [(1, V.TAREFAS, TERCA - timedelta(hours=h), True) for h in (1, 2)]
    pessoa = _pessoa(_p(V.TAREFAS))
    assert _tipos([pessoa], ditas + [(1, V.TAREFAS, TERCA, False)]) == [V.TAREFAS]
    assert _tipos([pessoa], ditas + [(1, V.TAREFAS, TERCA, True)]) == []
    assert _tipos([_pessoa(_p(V.TAREFAS), id=2)], ditas + [(1, V.TAREFAS, TERCA, True)]) == [V.TAREFAS]


def test_a_imediata_nao_espera_a_rodada_e_repete_a_cada_20_minutos():
    pessoa = _pessoa(_p(V.GERENCIA, 1, "gerencia:1", True), _p(V.GERENCIA, 1, "gerencia:2"), _p(V.TAREFAS))
    assert _tipos([pessoa], rodada=None) == ["gerencia:1"]
    for minutos, saiu, esperado in ((19, True, []), (20, True, ["gerencia:1"]), (19, False, [])):
        ditas = [(1, "gerencia:1", TERCA - timedelta(minutes=minutos), saiu)]
        assert _tipos([pessoa], ditas, rodada=None) == esperado


def test_a_rodada_do_caixa_so_cobra_o_caixa_e_o_aviso_desligado_nao_sai():
    pessoa = _pessoa(_p(V.TAREFAS), _p(V.CAIXA))
    assert _tipos([pessoa], rodada=V.Rodada("r", so_caixa=True)) == [V.CAIXA]
    assert _tipos([pessoa], cfg=V.Config(avisos=(V.TAREFAS,))) == [V.TAREFAS]


# ============================================================ a configuração

def test_a_config_de_fabrica_vai_e_volta_e_nasce_em_ensaio():
    assert V.ler_config(V.texto_da_config(CFG)) == CFG and CFG.modo == V.ENSAIO


@pytest.mark.parametrize("dados, recado", [
    ({"modos": "VOZ"}, "desconhecido"), ({"modo": "voz"}, "ENSAIO ou VOZ"), ({"volume": 101}, "0 a 100"),
    ({"volume": True}, "tipo errado"), ({"avisos": ["malote"]}, "malote"), ({"papeis": "USER"}, "lista"),
    ({"horario": ""}, "vazio"), ({"horario": "seg-sex 14:00-08:00"}, "termina antes"),
    ({"chamar_de": {"ana": 1}}, "chamar_de")])
def test_config_torta_se_recusa_dizendo_o_campo(dados, recado):
    with pytest.raises(V.VozErro, match=recado):
        V.ler_config(json.dumps(dados))


# ============================================================== a casa de teste

PESSOAS = {"mario": ("MARIO EXEMPLO DOS SANTOS", "ADMIN"), "beatriz": ("BEATRIZ EXEMPLO DE SOUZA", "USER"),
           "carla": ("CARLA EXEMPLO", "MANAGER"), "pedro": ("PEDRO EXEMPLO DOS SANTOS", "USER")}
SEGREDO = "Certidão de Fulano Secreto protocolo 98765"


@pytest.fixture()
def casa(cg_casa, tmp_path):
    db = cg_casa["db"]
    for login, (nome, papel) in PESSOAS.items():
        db.create_user(login, nome, "Senha#12345", papel)
    with db.transaction() as con:
        bd = banco(con)
        ids = {r["username"]: int(r["id"]) for r in bd.ler("SELECT id, username FROM users")}
        for login in ("mario", "beatriz", "carla"):          # o pedro está de folga
            bd.escrever("INSERT INTO audit_logs (ts, user_id, action) VALUES (%s, %s, 'LOGIN_SUCCESS')",
                        ("2026-12-22T08:01:00", ids[login]))
    pasta = tmp_path / "voz_cobranca"
    pasta.mkdir()
    return {**cg_casa, "ids": ids, "pasta": pasta, "abrir": lambda: P.abrir(cg_casa["banco"])}


def _escrever(casa, sql, args=()):
    with casa["db"].transaction() as con:
        return banco(con).escrever(sql, args)


def _tarefa(casa, login, titulo=SEGREDO, vence="2026-12-20"):
    return casa["db"].create_task({"title": titulo, "priority": "MEDIA", "due_date": vence,
                                   "assigned_user_id": casa["ids"][login]}, casa["ids"]["mario"])


def _aviso(casa, login, urgencia=CA.NORMAL, quando="2026-12-22T08:10:00"):
    with casa["db"].transaction() as con:
        return CA.criar(con, titulo=SEGREDO, texto=SEGREDO, urgencia=urgencia, destino_tipo=CA.DESTINO_PESSOA,
                        destino_ref=casa["ids"][login], por=casa["ids"]["mario"], papel="ADMIN", agora=quando)


def _ler(casa, agora=TERCA, cfg=CFG):
    with casa["abrir"]() as con:
        pessoas, falhas = P.ler(con, agora, cfg)
    assert falhas == []
    return {p.login: {x.tipo: x.quantos for x in p.pendencias} for p in pessoas}


# =================================================================== a leitura

def test_so_entra_quem_fez_login_hoje_e_tem_papel_de_cobrado(casa):
    for login in PESSOAS:
        _tarefa(casa, login, f"{SEGREDO} {login}")
    assert _ler(casa) == {"beatriz": {V.TAREFAS: 1}, "carla": {V.TAREFAS: 1}}
    assert set(_ler(casa, cfg=V.Config(nao_chamar=("CARLA",)))) == {"beatriz"}
    assert _ler(casa, agora=TERCA + timedelta(days=1)) == {}


def test_a_tarefa_no_prazo_nao_cobra_e_a_concluida_some(casa):
    _tarefa(casa, "beatriz", "no prazo", vence="2026-12-30")
    vencida = _tarefa(casa, "beatriz")
    assert _ler(casa)["beatriz"] == {V.TAREFAS: 1}
    _escrever(casa, "UPDATE tasks SET status = 'CONCLUIDA' WHERE id = %s", (vencida,))
    assert _ler(casa)["beatriz"] == {}


def test_o_aviso_da_gerencia_entra_na_faixa_e_sai_no_feito(casa):
    aid = _aviso(casa, "beatriz")                             # Normal: vira faixa aos 15 minutos
    assert _ler(casa, TERCA.replace(hour=8, minute=24))["beatriz"] == {}
    assert _ler(casa)["beatriz"] == {V.GERENCIA: 1}
    with casa["db"].transaction() as con:
        CA.marcar(con, aid, casa["ids"]["beatriz"], CA.FEITO, agora="2026-12-22T09:00:00",
                  texto="Conferi os selos do lote e guardei")
    assert _ler(casa)["beatriz"] == {}


def test_o_caixa_de_hoje_so_depois_do_expediente_e_o_de_ontem_o_dia_todo(casa):
    abre = ("INSERT INTO cx_caixas (data, operador_nome, aberto_em) VALUES (%s, %s, %s)")
    _escrever(casa, abre, ("2026-12-22", PESSOAS["beatriz"][0], "2026-12-22T08:05:00"))
    _escrever(casa, abre, ("2026-12-21", PESSOAS["carla"][0], "2026-12-21T08:05:00"))
    assert _ler(casa) == {"beatriz": {}, "carla": {V.CAIXA: 1}}
    assert _ler(casa, TERCA.replace(hour=14, minute=0))["beatriz"] == {V.CAIXA: 1}


def test_gratuidade_so_fora_do_prazo_onr_so_na_faixa_e_selo_sem_pagamento(casa):
    nome = PESSOAS["beatriz"][0]
    for numero, quando in (("SELOEXEMPLO0001", "2026-12-10T10:00:00"), ("SELOEXEMPLO0002", "2026-12-22T08:10:00")):
        _escrever(casa, "INSERT INTO sd_selos (numero, texto, atribuicao, obtido_em, obtido_por, ambiente) "
                        "VALUES (%s, 'Ato 14.4.1, Selo Isento', 'RCPN', %s, %s, 'PRODUCAO')", (numero, quando, nome))
    for ref, nivel in ((1, "FAIXA"), (2, "SIMPLES")):
        _escrever(casa, "INSERT INTO onr_pedidos_avisos (fonte, ref_id, protocolo, endpoint, desde, primeiro_dia, "
                        "nivel, user_id, criado_em, atualizado_em) VALUES ('X', %s, '98765', 'x', '2026-12-17', "
                        "'2026-12-18', %s, %s, '2026-12-18', '2026-12-18')", (ref, nivel, casa["ids"]["beatriz"]))
    _escrever(casa, "INSERT INTO cx_selo_liberacoes (tabela, ato_id, justificativa, liberado_por, liberado_em) "
                    "VALUES ('pt_atos', 9001, 'O caixa estava fora do ar', 'MARIO EXEMPLO', '2026-12-22T08:20:00')")
    _escrever(casa, "INSERT INTO sd_selos (numero, texto, tabela, ato_id, obtido_em, obtido_por) VALUES "
                    "('SELOEXEMPLO0003', 'Selo pago', 'pt_atos', 9001, '2026-12-22T08:20:00', %s)", (nome,))
    assert _ler(casa) == {"beatriz": {V.GRATUIDADE: 1, V.ONR: 1, V.SELOS: 1}, "carla": {}}


def test_a_fonte_que_falha_se_diz_e_as_outras_seguem(casa, monkeypatch):
    def quebra(*a):
        raise KeyError("x")
    _tarefa(casa, "beatriz")
    monkeypatch.setitem(P._SOMADAS, V.ONR, quebra)
    with casa["abrir"]() as con:
        pessoas, falhas = P.ler(con, TERCA, CFG)
    assert falhas == ["«onr» não se leu (KeyError)"]
    assert {x.tipo for p in pessoas for x in p.pendencias} == {V.TAREFAS}


def test_a_conexao_nao_grava(casa):
    with casa["abrir"]() as con, pytest.raises(Exception, match="read-only"):
        con.execute("UPDATE users SET active = 0")


# ===================================================================== o tique

class Falante:
    def __init__(self, erro=None):
        self.ditos, self.erro = [], erro

    def __call__(self, cfg):
        return self

    def falar(self, texto):
        if self.erro:
            raise V.VozErro(self.erro)
        self.ditos.append(texto)


def _tique(casa, falante, hora="09:30"):
    h, m = map(int, hora.split(":"))
    return PROG.tique(casa["pasta"], relogio=lambda: TERCA.replace(hour=h, minute=m),
                      abrir=casa["abrir"], falante=falante)


def _config(casa, **campos):
    (casa["pasta"] / "config.json").write_text(json.dumps(campos), encoding="utf-8")


def _linhas(casa, tipo):
    return [x for x in PROG.do_dia(casa["pasta"], TERCA) if x["tipo"] == tipo]


def test_o_dia_inteiro_minuto_a_minuto(casa):
    """Uma pendência que ninguém resolve: três rodadas, e silêncio depois. A «Imediata»
    das 10h05 não espera a rodada; o caixa aberto se cobra às 14h."""
    _config(casa, modo="VOZ")
    _tarefa(casa, "beatriz")
    _aviso(casa, "carla", CA.IMEDIATA, "2026-12-22T10:05:00")
    _escrever(casa, "INSERT INTO cx_caixas (data, operador_nome, aberto_em) VALUES "
                    "('2026-12-22', %s, '2026-12-22T08:05:00')", (PESSOAS["carla"][0],))
    voz, instante = Falante(), TERCA.replace(hour=8, minute=0)
    while instante < TERCA.replace(hour=15, minute=0):
        PROG.tique(casa["pasta"], relogio=lambda i=instante: i, abrir=casa["abrir"], falante=voz)
        instante += timedelta(minutes=5)
    falas = [(x["em"][11:16], re.search(r"Atenção, (\w+)", x["texto"])[1]) for x in _linhas(casa, "FALA")]
    assert falas == [("08:30", "Beatriz"), ("09:30", "Beatriz"), ("10:05", "Carla"), ("10:25", "Carla"),
                     ("10:30", "Beatriz"), ("10:45", "Carla"), ("14:00", "Carla")]
    assert len(voz.ditos) == 7 and "caixa ainda aberto" in voz.ditos[-1]
    assert [x["rodada"][-5:] for x in _linhas(casa, "RODADA")] == [
        "08:30", "09:30", "10:30", "11:30", "12:30", "13:30", "14:00"]


def test_nada_do_caso_chega_a_voz_nem_ao_registro(casa):
    _config(casa, modo="VOZ")
    _tarefa(casa, "beatriz")
    _aviso(casa, "beatriz")
    voz = Falante()
    assert _tique(casa, voz) == "RODADA" and len(voz.ditos) == 1
    escrito = "".join(a.read_text(encoding="utf-8") for a in casa["pasta"].glob("*.jsonl"))
    for texto in (*voz.ditos, escrito):
        assert "Secreto" not in texto and "98765" not in texto and "Certidão" not in texto


def test_de_fabrica_ensaia_registra_e_nao_toca(casa):
    _tarefa(casa, "beatriz")
    voz = Falante()
    assert _tique(casa, voz) == "RODADA" and voz.ditos == []
    assert [x["modo"] for x in _linhas(casa, "FALA")] == ["ENSAIO"]
    _config(casa, modo="VOZ")                 # ligar no meio da rodada: o ensaio não gastou nada
    assert _tique(casa, voz, "09:31") == "RODADA" and len(voz.ditos) == 1


def test_silenciar_pausar_e_retomar(casa):
    _config(casa, modo="VOZ")
    _tarefa(casa, "beatriz")
    voz, pasta = Falante(), casa["pasta"]
    PROG.pausar(pasta, TERCA.replace(hour=10, minute=0))
    assert _tique(casa, voz) == "PAUSADO" and _tique(casa, voz, "10:30") == "RODADA"
    PROG.pausar(pasta, None)
    assert _tique(casa, voz, "11:30") == "PAUSADO"
    PROG.retomar(pasta)
    assert _tique(casa, voz, "11:31") == "RODADA" and len(voz.ditos) == 2
    (pasta / "pausa.json").write_text("torto", encoding="utf-8")
    assert _tique(casa, voz, "12:30") == "PAUSADO"


def test_silenciar_no_meio_da_rodada_vale_para_a_proxima_fala(casa):
    _config(casa, modo="VOZ")
    _tarefa(casa, "beatriz")
    _tarefa(casa, "carla", "outra")
    voz = Falante()
    voz.falar = lambda texto: (voz.ditos.append(texto), PROG.pausar(casa["pasta"], None))
    _tique(casa, voz)
    assert len(voz.ditos) == 1


def test_o_som_que_falha_vira_erro_e_nao_se_tenta_a_cada_minuto(casa):
    _config(casa, modo="VOZ")
    _aviso(casa, "beatriz", CA.IMEDIATA)
    mudo = Falante("sem caixa de som")
    for minuto in range(0, 20):
        _tique(casa, mudo, f"10:{minuto + 1:02d}")
    assert len(_linhas(casa, "ERRO")) == 1 and not _linhas(casa, "FALA")
    voz = Falante()
    _tique(casa, voz, "10:21")
    assert len(voz.ditos) == 1


def test_config_torta_e_banco_fora_calam_e_se_anotam_uma_vez(casa):
    (casa["pasta"] / "config.json").write_text("{", encoding="utf-8")
    assert [_tique(casa, Falante()) for _ in range(3)] == ["ERRO"] * 3
    assert len(_linhas(casa, "ERRO")) == 1 and "config.json" in _linhas(casa, "ERRO")[0]["texto"]


def test_config_do_bloco_de_notas_com_marca_se_le_e_fora_de_utf8_se_explica(casa):
    arquivo = casa["pasta"] / "config.json"
    arquivo.write_bytes('{"chamar_de": {"ana": "Conceição"}}'.encode("utf-8-sig"))
    assert PROG.carregar_config(casa["pasta"]).chamar_de == {"ana": "Conceição"}
    arquivo.write_bytes('{"chamar_de": {"ana": "Conceição"}}'.encode("cp1252"))
    with pytest.raises(V.VozErro, match="UTF-8"):
        PROG.carregar_config(casa["pasta"])


def test_conta_que_nao_le_o_endereco_do_banco_deixa_o_erro_no_registro(tmp_path, monkeypatch):
    import automacao_agendador

    def negado(pasta):
        raise PermissionError(13, "negado")
    monkeypatch.setattr(automacao_agendador, "ambiente_do_servidor", negado)
    monkeypatch.setattr(PROG, "pasta_de_dados", lambda: tmp_path)
    assert [PROG.main(["--tique"]) for _ in range(2)] == [1, 1]
    linhas = PROG.do_dia(tmp_path / PROG.PASTA, datetime.now())
    assert len(linhas) == 1 and "não lê o endereço do banco" in linhas[0]["texto"]


def test_feriado_da_casa_cala(casa):
    _config(casa, modo="VOZ")
    _tarefa(casa, "beatriz")
    casa["db"].set_settings({"ri_feriados_locais": "2026-12-22 # municipal"})
    voz = Falante()
    assert _tique(casa, voz) == "FERIADO" and voz.ditos == []


def test_dois_tiques_juntos_nao_falam_dobrado(casa):
    with PROG._sozinho(casa["pasta"]) as minha_vez:
        assert minha_vez and _tique(casa, Falante()) == "OCUPADO"
    assert _tique(casa, Falante()) == "RODADA"


def test_o_ensaio_mostra_a_fala_e_nao_deixa_rastro(casa):
    _tarefa(casa, "beatriz")
    texto = PROG.ensaio(casa["pasta"], agora=TERCA.replace(hour=22), abrir=casa["abrir"])
    assert "Atenção, Beatriz: uma tarefa vencida ou crítica. Veja no sistema." in texto
    assert "nada foi falado" in texto and list(casa["pasta"].iterdir()) == []


# ====================================================================== o som

def test_o_pedido_ao_windows_vai_em_ascii_fora_da_linha_de_comando(monkeypatch):
    visto = {}

    def rodar(args, *, env, **kw):
        visto.update(args=args, pedido=env["CG_VOZ_PEDIDO"])
        return subprocess.CompletedProcess(args, 0, b'\xef\xbb\xbf{"ok":true}\r\n', b"")
    monkeypatch.setattr(AUD.subprocess, "run", rodar)
    AUD.VozDoWindows(V.Config(volume=55)).falar("Atenção, Beatriz")
    assert visto["pedido"].isascii() and json.loads(visto["pedido"])["texto"] == "Atenção, Beatriz"
    assert json.loads(visto["pedido"])["volume"] == 55 and "Beatriz" not in " ".join(visto["args"])


@pytest.mark.parametrize("saida, recado", [
    (b'{"erro":"SEM_VOZ"}', "Adicionar vozes"), (b'{"erro":"SAIDA_NAO_ACHADA"}', "caixa de som"),
    (b"", "respondeu"), (b'{"erro":"outro"}', "outro")])
def test_o_erro_do_windows_vira_frase(monkeypatch, saida, recado):
    monkeypatch.setattr(AUD.subprocess, "run", lambda a, **k: subprocess.CompletedProcess(a, 1, saida, b""))
    with pytest.raises(V.VozErro, match=recado):
        AUD.VozDoWindows(CFG).falar("x")


# ================================================================ o instalador

def test_instalar_e_desinstalar_falam_da_mesma_tarefa_e_so_de_opcoes_que_existem():
    instalar, tirar = ((RAIZ / "installer" / f"{n}_voz.ps1").read_bytes().decode("ascii")
                       for n in ("instalar", "desinstalar"))
    tarefa = re.search(r"\$TaskName = '([^']+)'", instalar)[1]
    assert f"$TaskName = '{tarefa}'" in tirar and "Unregister-ScheduledTask" in tirar
    assert "-LogonType Interactive" in instalar                 # a sessão 0 não tem som
    for opcao in set(re.findall(r"'(--[a-z-]+(?: \d+)?)'", instalar)) | {"--criar-config", "--tique"}:
        PROG._comandos(opcao.split())
