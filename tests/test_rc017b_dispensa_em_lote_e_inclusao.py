"""RC017-B — antes de aplicar o RC017: a dispensa em lote, a inclusão e o ADMIN.

    «não aplicar o RC017 como está» — o titular, 11/12/2026

O QUE ESTES TESTES GUARDAM
    1. A DISPENSA EM LOTE DO «CPF QUE JÁ FOI NA INCLUSÃO»: entram só as
       alterações do acervo em que TODOS os atos pendentes são averbação de CPF
       (natureza `cpf_347` ou o teor no modelo da casa) e de data até a inclusão
       do assento pela carga por arquivo. A retificação que só CITA o CPF da
       parte não é de CPF. A data da carga não é fixa no código.
    2. A ALTERAÇÃO ESPERA A INCLUSÃO: o assento sem inclusão no SIRC não é
       cobrado como alteração (vai pela carga do acervo), aparece contado no
       painel, e passa a ser cobrado quando a inclusão é registrada.
    3. A DISPENSA É DO ADMIN: a rota e os botões; MANAGER e USER recebem 403 e
       não veem o botão.
    4. O BOLETIM NÃO MANDA PROCURAR TAREFA QUE NÃO EXISTE.

Ids, números e CPFs são fictícios.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import gestor_conferencia as GC                                  # noqa: E402
import gestor_envios as GE                                       # noqa: E402
import gestor_rcpn as GRC                                        # noqa: E402
import gestor_rotina as GR                                       # noqa: E402
import rc_obrigacoes as OBRIG                                    # noqa: E402
from gestor_schema import init_gestor_schema                     # noqa: E402

from conftest import cg_login                                    # noqa: E402

AGORA = "2026-12-11T08:00:00"
HOJE = date(2026, 12, 11)
SENHA = "Senha#12345"
TEOR_CPF = "Averbo neste assento o CPF n. 000.000.000-00."
TEOR_RETIFICACAO = ("AVERBAÇÃO – RETIFICAÇÃO DO NOME: por erro de grafia, procedo à "
                    "retificação do assento, à vista dos documentos apresentados: RG "
                    "n.º 0000000 SSP/MA; e CPF n.º 000.000.000-00.")
MOTIVO = "O CPF já foi na inclusão do assento pela carga do acervo."


@pytest.fixture()
def casa(cg_casa):
    con = sqlite3.connect(cg_casa["banco"])
    con.row_factory = sqlite3.Row
    init_gestor_schema(con)
    con.commit()
    yield {**cg_casa, "con": con}
    con.close()


def _assento(con, numero, *, origem="ARQUIVO") -> int:
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato, data_fato,
               situacao, origem, origem_chave, criado_em)
           VALUES ('RC_A','NASCIMENTO',?,?,'1985-03-04','1985-03-04','ATIVO',?,?,?)""",
        (numero, f"PESSOA FICTICIA {numero}", origem, f"t:{numero}:{origem}", AGORA))
    con.commit()
    return int(cur.lastrowid)


def _ato(con, assento_id, data_ato, *, teor=TEOR_CPF, natureza=None,
         tipo="AVERBACAO") -> int:
    cur = con.execute(
        """INSERT INTO rc_atos (assento_id, tipo, natureza, data_ato, teor, origem, criado_em)
           VALUES (?,?,?,?,?,'MANUAL',?)""",
        (assento_id, tipo, natureza, data_ato, teor, AGORA))
    con.commit()
    return int(cur.lastrowid)


def _pela_carga(con, assento_id, dia="2026-12-04", *, situacao=GE.ENVIADO):
    """A inclusão pela carga por arquivo, como a carga a registrou."""
    d, m, a = dia[8:10], dia[5:7], dia[:4]
    GE.registrar(con, "SIRC", registrado_por="mario", situacao=situacao,
                 protocolo=f"SIRC-Web {d}/{m}/{a}, carga-acervo-001 (arquivo 0123abcd)",
                 referencias=[f"rc_assentos:{assento_id}:1985-03-04"],
                 enviado_em=f"{dia}T20:00:00")


def _pelo_dia(con, assento_id):
    """A inclusão por outro caminho (o arquivo do dia): inclusão, mas não da carga."""
    GE.registrar(con, "SIRC", registrado_por="mario", protocolo="SIRC-123",
                 referencias=[f"rc_assentos:{assento_id}"], enviado_em="2026-10-01")


def _gravar(con, hoje=HOJE):
    with con:
        return GR.gravar_achados(con, GC.regra_sirc_alteracao_do_acervo(con, hoje), hoje)


def _aids(chaves) -> set[int]:
    return {int(c.split(":")[2]) for c in chaves}


def _cenario(con) -> dict[str, int]:
    """Um de cada: o que entra no lote e cada motivo para ficar de fora."""
    q = {}
    q["cpf"] = _assento(con, 9001)                       # 2 CPFs antes da carga: ENTRA
    _ato(con, q["cpf"], "2026-10-01T10:00:00")
    _ato(con, q["cpf"], "2026-11-30T10:00:00")
    _pela_carga(con, q["cpf"])
    q["natureza"] = _assento(con, 9002)                  # cpf_347 com outro teor: ENTRA
    _ato(con, q["natureza"], "2026-12-04T09:00:00", teor="Averbação de teste.",
         natureza=GC.NATUREZA_DO_CPF)
    _pela_carga(con, q["natureza"])
    q["depois"] = _assento(con, 9003)                    # CPF depois da carga: FORA
    _ato(con, q["depois"], "2026-12-05T10:00:00")
    _pela_carga(con, q["depois"])
    q["misto"] = _assento(con, 9004)                     # CPF + outra averbação: FORA
    _ato(con, q["misto"], "2026-10-01T10:00:00")
    _ato(con, q["misto"], "2026-10-02T10:00:00", teor="Averbação de teste.")
    _pela_carga(con, q["misto"])
    q["retifica"] = _assento(con, 9005)                  # cita o CPF, mas retifica: FORA
    _ato(con, q["retifica"], "2026-10-19T10:00:00", teor=TEOR_RETIFICACAO)
    _pela_carga(con, q["retifica"])
    q["dia"] = _assento(con, 9006)                       # inclusão que não é da carga: FORA
    _ato(con, q["dia"], "2026-11-01T10:00:00")
    _pelo_dia(con, q["dia"])
    q["sem"] = _assento(con, 9007)                       # sem inclusão: nem cobrado
    _ato(con, q["sem"], "2026-11-01T10:00:00")
    _ato(con, q["sem"], "2026-11-02T10:00:00", teor="Averbação de teste.")
    return q


# ===================================================== 1. a dispensa em lote

def test_o_lote_so_leva_o_cpf_que_ja_foi_na_inclusao_pela_carga(casa):
    con = casa["con"]
    q = _cenario(con)
    assert _aids(GC.alteracoes_de_cpf_ja_na_inclusao(con)) == {q["cpf"], q["natureza"]}
    # a tela só propõe o que está aberto e sem registro
    assert GE.cpf_ja_na_inclusao(con) == []
    _gravar(con)
    assert _aids(GE.cpf_ja_na_inclusao(con)) == {q["cpf"], q["natureza"]}


def test_ato_de_cpf_e_a_natureza_ou_o_modelo_da_casa_e_nao_qualquer_mencao():
    assert GC._e_de_cpf({"natureza": "cpf_347", "teor": "Averbação."})
    assert GC._e_de_cpf({"natureza": None, "teor": "  Averbo  neste assento o CPF n. x"})
    assert not GC._e_de_cpf({"natureza": None, "teor": TEOR_RETIFICACAO})
    assert not GC._e_de_cpf({"natureza": "retificacao", "teor": "Averbação."})


def test_a_data_da_carga_vem_do_registro_e_nao_do_codigo(casa):
    """Outra carga, noutra data: a régua acompanha a data da inclusão."""
    con = casa["con"]
    aid = _assento(con, 9101)
    _ato(con, aid, "2026-12-20T10:00:00")
    _pela_carga(con, aid, "2027-01-15")
    assert _aids(GC.alteracoes_de_cpf_ja_na_inclusao(con)) == {aid}


def test_a_dispensa_em_lote_grava_com_o_motivo_e_fecha_na_conferencia(casa):
    con = casa["con"]
    q = _cenario(con)
    _gravar(con)
    with pytest.raises(GE.EnvioError):
        GE.dispensar_cpf_ja_na_inclusao(con, motivo="não", registrado_por="mario")
    with pytest.raises(GE.EnvioError, match="lista mudou"):
        GE.dispensar_cpf_ja_na_inclusao(con, motivo=MOTIVO, registrado_por="mario",
                                        esperadas=5)
    assert con.execute("SELECT COUNT(*) FROM ge_envios WHERE situacao = 'DISPENSADO'"
                       ).fetchone()[0] == 0
    chaves = GE.dispensar_cpf_ja_na_inclusao(con, motivo=MOTIVO, registrado_por="mario",
                                             esperadas=2)
    assert _aids(chaves) == {q["cpf"], q["natureza"]}
    linhas = con.execute("SELECT referencia, mensagem, canal FROM ge_envios "
                         "WHERE situacao = 'DISPENSADO' ORDER BY referencia").fetchall()
    assert len(linhas) == 2
    assert {r["canal"] for r in linhas} == {GE.CANAL_DA_DISPENSA}
    assert {r["mensagem"] for r in linhas} == {MOTIVO}
    assert GC.alteracoes_de_cpf_ja_na_inclusao(con) == []
    _gravar(con)
    abertos = {int(r["chave"].split(":")[2]) for r in con.execute(
        "SELECT chave FROM ge_achados WHERE regra = 'SIRC_ALTERACAO_ACERVO' "
        "AND resolvido_em IS NULL")}
    assert abertos == {q["depois"], q["misto"], q["retifica"], q["dia"]}
    with pytest.raises(GE.EnvioError, match="Não há"):
        GE.dispensar_cpf_ja_na_inclusao(con, motivo=MOTIVO, registrado_por="mario")


# ============================================ 2. a alteração espera a inclusão

def test_sem_inclusao_nao_e_cobrada_mas_aparece_contada(casa):
    con = casa["con"]
    q = _cenario(con)
    cobrados = {int(a["chave"].split(":")[2])
                for a in GC.regra_sirc_alteracao_do_acervo(con, HOJE)}
    assert q["sem"] not in cobrados
    assert cobrados == {q["cpf"], q["natureza"], q["depois"], q["misto"], q["retifica"],
                        q["dia"]}
    assert GC.alteracoes_esperando_inclusao(con) == {"assentos": 1, "atos": 2}
    linha = {x["chave"]: x for x in OBRIG.painel(con, hoje=HOJE.isoformat())}["SIRC"]
    assert linha["esperam_inclusao"] == {"assentos": 1, "atos": 2}


def test_registrada_a_inclusao_a_alteracao_passa_a_ser_cobrada(casa):
    con = casa["con"]
    aid = _assento(con, 9201)
    _ato(con, aid, "2026-11-01T10:00:00", teor="Averbação de teste.")
    assert GC.regra_sirc_alteracao_do_acervo(con, HOJE) == []
    _pela_carga(con, aid, "2026-12-04")
    achados = GC.regra_sirc_alteracao_do_acervo(con, HOJE)
    assert [a["chave"] for a in achados] == [f"SIRC:rc_atos:{aid}:2026-11-01"]
    assert GC.alteracoes_esperando_inclusao(con) == {"assentos": 0, "atos": 0}
    # não é CPF: não entra no lote, segue cobrada até o envio
    assert GC.alteracoes_de_cpf_ja_na_inclusao(con) == []


def test_inclusao_rejeitada_ou_dispensada_nao_poe_o_registro_no_sirc(casa):
    con = casa["con"]
    aid = _assento(con, 9301)
    _ato(con, aid, "2026-11-01T10:00:00")
    GE.dispensar_pelas_chaves(con, [f"SIRC:rc_assentos:{aid}:1985-03-04"],
                              motivo="Teste: a inclusão não é devida.",
                              registrado_por="mario")
    assert GC.regra_sirc_alteracao_do_acervo(con, HOJE) == []
    assert GC.alteracoes_esperando_inclusao(con) == {"assentos": 1, "atos": 1}


def test_o_achado_aberto_sem_inclusao_fecha_e_nao_fica_sem_baixa(casa):
    """O achado que nasceu antes da regra esperar a inclusão sai na rodada."""
    con = casa["con"]
    aid = _assento(con, 9401)
    _ato(con, aid, "2026-11-01T10:00:00")
    chave = f"SIRC:rc_atos:{aid}:2026-11-01"
    con.execute("""INSERT INTO ge_achados (chave, regra, gravidade, setor, titulo,
                       primeiro_visto_em, ultimo_visto_em)
                   VALUES (?, 'SIRC_ALTERACAO_ACERVO', 'VENCIDO', 'RCPN', 'T', ?, ?)""",
                (chave, AGORA, AGORA))
    con.commit()
    r = _gravar(con)
    assert r["sem_baixa"] == 0 and r["resolvidos"] == 1


def test_com_inclusao_a_alteracao_que_some_sem_baixa_segue_aberta(casa):
    """A inclusão não dá baixa na alteração (só o envio dela ou a dispensa)."""
    con = casa["con"]
    aid = _assento(con, 9501)
    _ato(con, aid, "2026-11-01T10:00:00", teor="Averbação de teste.")
    _pelo_dia(con, aid)
    _gravar(con)
    with con:
        r = GR.gravar_achados(con, [], HOJE)
    assert r["sem_baixa"] == 1 and r["resolvidos"] == 0


# ================================================ 3. a dispensa é do ADMIN

def _cliente(casa, login, papel):
    casa["db"].create_user(login, f"PESSOA FICTICIA {papel}", SENHA, papel)
    c = casa["app"].test_client()
    cg_login(c, login, SENHA)
    return c


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def test_admin_ve_o_lote_filtra_e_dispensa(casa):
    con = casa["con"]
    q = _cenario(con)
    _gravar(con)
    c = _cliente(casa, "admin1", "ADMIN")
    html = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    assert "CPF que já foi na inclusão (2)" in html
    assert "Dispensar os marcados" in html and "Dispensar estas 2" in html
    filtrada = c.get("/administrativo/gestor/envios?filtro=cpf-na-inclusao"
                     ).get_data(as_text=True)
    marcadas = set(re.findall(r'value="(SIRC:rc_atos:[^"]+)" checked', filtrada))
    assert _aids(marcadas) == {q["cpf"], q["natureza"]}
    assert f"SIRC:rc_atos:{q['misto']}:" not in filtrada
    r = c.post("/administrativo/gestor/envios/dispensar-cpf-na-inclusao",
               data={"csrf_token": _token(html), "quantas": "2", "motivo": MOTIVO})
    assert r.status_code == 302
    assert con.execute("SELECT COUNT(*) FROM ge_envios WHERE situacao = 'DISPENSADO'"
                       ).fetchone()[0] == 2
    auditoria = con.execute("SELECT COUNT(*) FROM audit_logs WHERE action = "
                            "'GESTOR_ENVIO_DISPENSADO_CPF_NA_INCLUSAO'").fetchone()[0]
    assert auditoria == 1


@pytest.mark.parametrize("papel", ["MANAGER", "USER"])
def test_quem_nao_e_admin_nao_ve_o_botao_e_recebe_403(casa, papel):
    con = casa["con"]
    q = _cenario(con)
    _gravar(con)
    c = _cliente(casa, f"p{papel.lower()}", papel)
    html = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    assert "Registrar os marcados" in html                 # registrar segue de todos
    assert "Dispensar os marcados" not in html
    assert "CPF que já foi na inclusão" not in html
    token = _token(html)
    chave = f"SIRC:rc_atos:{q['misto']}:2026-10-02"
    assert c.post("/administrativo/gestor/envios/dispensar",
                  data={"csrf_token": token, "chave": chave, "motivo": MOTIVO}
                  ).status_code == 403
    assert c.post("/administrativo/gestor/envios/registrar",
                  data={"csrf_token": token, "chave": chave, "motivo": MOTIVO,
                        "acao": "dispensar"}).status_code == 403
    assert c.post("/administrativo/gestor/envios/dispensar-cpf-na-inclusao",
                  data={"csrf_token": token, "quantas": "2", "motivo": MOTIVO}
                  ).status_code == 403
    assert con.execute("SELECT COUNT(*) FROM ge_envios WHERE situacao = 'DISPENSADO'"
                       ).fetchone()[0] == 0


def test_admin_dispensa_os_marcados_pela_rota_propria(casa):
    con = casa["con"]
    q = _cenario(con)
    _gravar(con)
    c = _cliente(casa, "admin2", "ADMIN")
    token = _token(c.get("/administrativo/gestor/envios").get_data(as_text=True))
    chave = f"SIRC:rc_atos:{q['misto']}:2026-10-02"
    r = c.post("/administrativo/gestor/envios/dispensar",
               data={"csrf_token": token, "chave": chave, "motivo": MOTIVO})
    assert r.status_code == 302
    assert con.execute("SELECT referencia FROM ge_envios WHERE situacao = 'DISPENSADO'"
                       ).fetchone()[0] == chave[5:]


# ================================================ 4. o boletim do RCPN

def test_o_boletim_nao_manda_procurar_tarefa_que_nao_existe(casa):
    con = casa["con"]
    for n in range(10):
        con.execute("""INSERT INTO ge_achados (chave, regra, gravidade, setor, titulo,
                           primeiro_visto_em, ultimo_visto_em)
                       VALUES (?, 'SIRC_ALTERACAO_ACERVO', 'VENCIDO', 'RCPN', ?, ?, ?)""",
                    (f"SIRC:rc_atos:{900 + n}:2026-11-01", f"item {n}", AGORA, AGORA))
    con.commit()
    texto = GRC.boletim_texto(con, HOJE)
    assert "na tarefa da regra" not in texto
    assert ("… e mais 2 (sem tarefa) em Administrativo → Envios às Centrais — "
            "/administrativo/gestor/envios.") in texto


def test_com_tarefa_aberta_o_boletim_aponta_a_tarefa():
    assert GRC._onde_esta_o_resto("RCPN_ANOTACAO", {"RCPN_ANOTACAO": [{"id": 1}]}) \
        == "na tarefa da regra"
    assert GRC._onde_esta_o_resto("REGRA_SEM_TELA", {}) == "(sem tarefa) no relatório do gestor"
