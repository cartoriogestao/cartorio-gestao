"""«Meu dia» do Registro Civil — fatia 1, «Ver» (aprovada em 22/12/2026). SÓ LÊ.

O QUE ESTES TESTES GUARDAM
    - A chave nasce VAZIA: nenhum escrevente vê a tela até o oficial dizer para
      quem; o oficial (ADMIN) vê sempre, e só ele vê o dia dos outros.
    - O item é de QUEM LAVROU (decisão de 30/11/2026); o ato do robô, e o que não
      casa com ninguém, vai ao responsável do setor RCPN, com o porquê.
    - Os três níveis: o ato de hoje; o de antes ainda no prazo legal; o de prazo
      vencido (extraordinário, que segue nos avisos e tarefas).
    - A régua é a do gestor: o acervo e o sem número não entram, e o que a CRC
      recebeu sai da lista e conta como feito no dia.
    - A tela não grava nada e não tem POST.
Dados fictícios.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import meu_dia as MD                                               # noqa: E402
from gestor_schema import init_gestor_schema                       # noqa: E402
from tests.conftest import cg_login                                # noqa: E402

HOJE = date(2026, 12, 22)          # terça
ONTEM = "2026-12-21T10:00:00"      # segunda, dia útil
ANTIGO = "2026-12-10T09:00:00"     # prazo do SIRC e da CRC já vencidos
SENHA = "Senha#12345"


@pytest.fixture()
def casa(cg_casa):
    con = sqlite3.connect(cg_casa["banco"])
    con.row_factory = sqlite3.Row
    init_gestor_schema(con)
    con.commit()
    db = cg_casa["db"]
    for login, nome, papel in (("ana", "ANA EXEMPLO DE SOUZA", "USER"),
                               ("bia", "BIA MODELO LIMA", "USER"),
                               ("caio", "CAIO TESTE RAMOS", "USER")):
        db.create_user(login, nome, SENHA, papel)
    ids = {r["username"]: int(r["id"]) for r in con.execute(
        "SELECT id, username FROM users WHERE username IN ('ana', 'bia', 'caio')")}
    con.execute("DELETE FROM ge_responsaveis WHERE setor = 'RCPN'")
    con.execute("INSERT INTO ge_responsaveis(setor, user_id, origem, definido_em, definido_por, "
                "substituto_id, rodizio) VALUES('RCPN', ?, 'OFICIAL', '2026-12-01', 'teste', NULL, 0)",
                (ids["caio"],))
    con.commit()
    yield {"con": con, "db": db, "ids": ids, "c": cg_casa["c"], "app": cg_casa["app"]}
    con.close()


_SEQ = [19000]


def _assento(con, *, data_ato, criado_por, especie="NASCIMENTO", origem="MANUAL",
             nome="FULANO EXEMPLO", numero="auto") -> int:
    _SEQ[0] += 1
    numero = _SEQ[0] if numero == "auto" else numero
    serie = {"NASCIMENTO": "RC_A", "CASAMENTO": "RC_B", "OBITO": "RC_C"}[especie]
    campos = {"serie": serie, "especie": especie, "numero": numero, "nome": nome,
              "data_ato": data_ato, "data_fato": data_ato[:10], "situacao": "ATIVO",
              "origem": origem, "origem_chave": f"t:{especie}:{numero}:{nome}:{origem}",
              "criado_em": data_ato, "criado_por": criado_por}
    cur = con.execute(f"INSERT INTO rc_assentos({', '.join(campos)}) "
                      f"VALUES({', '.join('?' * len(campos))})", tuple(campos.values()))
    con.commit()
    return int(cur.lastrowid)


def _na_crc(con, assento_id: int) -> None:
    cur = con.execute("INSERT INTO rc_crc_lotes(canal, quantos, nota, enviado_em, enviado_por) "
                      "VALUES('MANUAL', 1, 'teste', ?, 'ana')", (f"{HOJE}T11:00:00",))
    con.execute("INSERT INTO rc_crc_lote_assentos(lote_id, assento_id) VALUES(?, ?)",
                (int(cur.lastrowid), assento_id))
    con.commit()


def _obrigacoes(grupos, assento_id, *, feito=None):
    for g in grupos:
        if g["ato"]["assento_id"] == assento_id:
            return {i["obrigacao"] for i in g["itens"] if feito is None or i["feito"] == feito}
    return set()


# ------------------------------------------------------------- quem vê

def test_a_chave_nasce_desligada_e_so_o_oficial_ve(casa):
    con = casa["con"]
    assert MD.habilitados(con) == set()
    assert not MD.pode_abrir(con, papel="USER", login="ana")
    assert not MD.pode_abrir(con, papel="MANAGER", login="ana")
    assert MD.pode_abrir(con, papel="ADMIN", login="mario")
    assert MD.ve_os_outros("ADMIN") and not MD.ve_os_outros("USER")
    assert not MD.ve_os_outros("MANAGER") and not MD.ve_os_outros("AUDITOR")
    con.execute("INSERT INTO settings(key, value) VALUES(?, ?)",
                (MD.CHAVE_DOS_HABILITADOS, " Ana ; outro"))
    con.commit()
    assert MD.habilitados(con) == {"ana", "outro"}
    assert MD.pode_abrir(con, papel="USER", login="ana")
    assert not MD.pode_abrir(con, papel="USER", login="bia")


# ------------------------------------------------------------- níveis

def test_os_tres_niveis():
    assert MD.nivel(HOJE, date(2026, 12, 23), HOJE) == MD.HOJE
    assert MD.nivel(date(2026, 12, 21), date(2026, 12, 22), HOJE) == MD.ANTERIOR
    assert MD.nivel(date(2026, 12, 21), date(2026, 12, 21), HOJE) == MD.EXTRAORDINARIO
    # FUNAI, «imediatamente»: no dia é de hoje, no seguinte já é extraordinário
    assert MD.nivel(HOJE, HOJE, HOJE) == MD.HOJE
    assert MD.nivel(HOJE, None, HOJE) == MD.HOJE


def test_dia_anterior_util_pula_o_fim_de_semana():
    assert MD.dia_anterior_util(date(2026, 12, 21)) == date(2026, 12, 18)   # segunda → sexta
    assert MD.dia_anterior_util(HOJE) == date(2026, 12, 21)


# ------------------------------------------------------------- de quem é

def test_o_dono_e_quem_lavrou_e_o_robo_vai_ao_setor(casa):
    gente = MD.Pessoas(casa["con"])
    ids = casa["ids"]
    assert gente.dono("Ana Exemplo de Souza") == (ids["ana"], "lavrou")
    assert gente.dono("ANA EXEMPLO DE SOUZA") == (ids["ana"], "lavrou")
    assert gente.dono("Âna Exemplo de Sóuza") == (ids["ana"], "lavrou")     # acento não separa
    assert gente.dono("bia") == (ids["bia"], "lavrou")                         # login
    uid, porque = gente.dono("Robô Nascimento RCPN")
    assert uid == ids["caio"] and "robô" in porque and "setor RCPN" in porque
    uid, porque = gente.dono("Alguém Que Saiu")
    assert uid == ids["caio"] and "não casa" in porque
    uid, porque = gente.dono("")
    assert uid == ids["caio"] and "não diz" in porque


def test_sem_responsavel_do_setor_fica_sem_dono_e_diz(casa):
    casa["con"].execute("DELETE FROM ge_responsaveis WHERE setor = 'RCPN'")
    casa["con"].commit()
    uid, porque = MD.Pessoas(casa["con"]).dono("Robô Nascimento RCPN")
    assert uid is None and "não tem responsável" in porque


# ------------------------------------------------------------- o dia

def test_hoje_antes_e_vencido_com_a_regua_do_gestor(casa):
    con = casa["con"]
    de_hoje = _assento(con, data_ato=f"{HOJE}T09:30:00", criado_por="Ana Exemplo de Souza")
    de_ontem = _assento(con, data_ato=ONTEM, criado_por="Ana Exemplo de Souza")
    antigo = _assento(con, data_ato=ANTIGO, criado_por="Ana Exemplo de Souza")
    acervo = _assento(con, data_ato=f"{HOJE}T08:00:00", criado_por="Ana Exemplo de Souza",
                      origem="ACERVO", especie="CASAMENTO")
    sem_numero = _assento(con, data_ato=f"{HOJE}T08:10:00", criado_por="Ana Exemplo de Souza",
                          numero=None)
    dia = MD.montar(con, HOJE, usuario_id=casa["ids"]["ana"])
    assert dia["erros"] == []
    assert {"CRC", "SIRC"} <= _obrigacoes(dia["hoje"], de_hoje, feito=False)
    assert {"CRC", "SIRC"} <= _obrigacoes(dia["anterior"], de_ontem)
    vencidos = {(i["ato"]["assento_id"], i["obrigacao"]) for i in dia["extra"]}
    assert {(antigo, "CRC"), (antigo, "SIRC")} <= vencidos
    todos = {g["ato"]["assento_id"] for g in dia["hoje"] + dia["anterior"]} | {a for a, _ in vencidos}
    assert acervo not in todos and sem_numero not in todos
    # a hora do ato aparece; o prazo do SIRC é o dia útil seguinte
    g = next(g for g in dia["hoje"] if g["ato"]["assento_id"] == de_hoje)
    assert g["ato"]["hora"] == "09:30"
    sirc = next(i for i in g["itens"] if i["obrigacao"] == "SIRC")
    assert sirc["prazo_legal"] == date(2026, 12, 23)


def test_o_que_a_crc_recebeu_conta_como_feito(casa):
    con = casa["con"]
    aid = _assento(con, data_ato=f"{HOJE}T10:00:00", criado_por="Ana Exemplo de Souza")
    antes = MD.montar(con, HOJE, usuario_id=casa["ids"]["ana"])
    assert "CRC" in _obrigacoes(antes["hoje"], aid, feito=False)
    _na_crc(con, aid)
    depois = MD.montar(con, HOJE, usuario_id=casa["ids"]["ana"])
    assert "CRC" in _obrigacoes(depois["hoje"], aid, feito=True)
    assert "CRC" not in _obrigacoes(depois["hoje"], aid, feito=False)
    assert depois["feitos"] == antes["feitos"] + 1
    assert depois["nascidos"] == antes["nascidos"]


def test_cada_um_ve_o_seu_e_o_oficial_ve_todos(casa):
    con, ids = casa["con"], casa["ids"]
    da_ana = _assento(con, data_ato=f"{HOJE}T09:00:00", criado_por="Ana Exemplo de Souza")
    da_bia = _assento(con, data_ato=f"{HOJE}T09:05:00", criado_por="Bia Modelo Lima")
    do_robo = _assento(con, data_ato=f"{HOJE}T09:10:00", criado_por="Robô Nascimento RCPN")
    ana = {g["ato"]["assento_id"] for g in MD.montar(con, HOJE, usuario_id=ids["ana"])["hoje"]}
    assert da_ana in ana and da_bia not in ana and do_robo not in ana
    caio = {g["ato"]["assento_id"] for g in MD.montar(con, HOJE, usuario_id=ids["caio"])["hoje"]}
    assert do_robo in caio
    casa_toda = MD.montar(con, HOJE)
    assert {da_ana, da_bia, do_robo} <= {g["ato"]["assento_id"] for g in casa_toda["hoje"]}
    assert casa_toda["pessoas"][ids["bia"]][MD.HOJE] >= 2


# ------------------------------------------------------------- a tela

def _contagens(con) -> dict:
    return {t: con.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
            for t in ("audit_logs", "ge_achados", "ge_envios", "rc_crc_lotes", "settings", "tasks")}


def test_a_tela_so_le_e_nao_tem_post(casa):
    regras = [r for r in casa["app"].url_map.iter_rules() if r.rule == "/meu-dia"]
    assert len(regras) == 1 and not ({"POST", "PUT", "DELETE"} & set(regras[0].methods))
    con, c = casa["con"], casa["c"]
    _assento(con, data_ato=f"{HOJE}T09:00:00", criado_por="Ana Exemplo de Souza",
             nome="CICRANO EXEMPLO")
    con.commit()
    casa["db"].create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    cg_login(c, "mario", SENHA)
    antes = _contagens(con)
    r = c.get("/meu-dia")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "A casa inteira" in html and "ANA EXEMPLO DE SOUZA" in html
    assert "<strong>nenhum</strong>" in html                       # a chave desligada, à vista
    r = c.get(f"/meu-dia?pessoa={casa['ids']['ana']}")
    assert r.status_code == 200
    assert _contagens(con) == antes


def test_o_escrevente_so_entra_ligado_e_so_ve_o_seu(casa):
    con, c, ids = casa["con"], casa["c"], casa["ids"]
    _assento(con, data_ato=f"{date.today()}T09:00:00", criado_por="Bia Modelo Lima",
             nome="DA BIA EXEMPLO")
    cg_login(c, "ana", SENHA)
    assert c.get("/meu-dia").status_code == 403
    assert "Meu dia — Registro Civil" not in c.get("/minha-rotina").get_data(as_text=True)
    con.execute("INSERT INTO settings(key, value) VALUES(?, ?)", (MD.CHAVE_DOS_HABILITADOS, "ana"))
    con.commit()
    assert "Meu dia — Registro Civil" in c.get("/minha-rotina").get_data(as_text=True)
    r = c.get(f"/meu-dia?pessoa={ids['bia']}")                    # o parâmetro é ignorado
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "DA BIA EXEMPLO" not in html and "A casa inteira" not in html


def test_a_falta_da_crc_cabe_numa_linha_e_a_especie_tem_acento():
    longa = ("a matrícula de 32 dígitos, que é obrigatória na CRC — e ela **se calcula** "
             "pelo Anexo IV do manual (`rc_matricula`)")
    assert MD.resumo_da_falta(longa) == "a matrícula de 32 dígitos, que é obrigatória na CRC"
    assert MD.resumo_da_falta("o sexo do registrado") == "o sexo do registrado"
    assert MD._especie("OBITO") == "Óbito" and MD._especie("CASAMENTO_RELIGIOSO") == "Casamento religioso"
