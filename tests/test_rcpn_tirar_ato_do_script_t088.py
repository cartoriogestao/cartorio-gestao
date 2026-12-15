"""Tirar pela tela, com motivo, o ato que o script da margem gravou por engano (T088).

Decisão do titular (15/12/2026): o oficial tira da ficha, pela tela e com
motivo escrito, o ato que um script da margem gravou por engano (a «obs» da
própria lavratura que virou averbação). Nenhuma tela fazia isso.

O QUE ESTES TESTES GUARDAM
    **O ADMIN tira o ato do script, sem selo, com motivo e com o número do ato
    digitado**, e a auditoria leva a linha inteira, na mesma transação.
    **Recusa** o ato MANUAL, o ato com selo, o REGISTRO, o ato com algo que
    aponte para ele, o da certidão que o cita, o motivo curto e a confirmação
    errada; e recusa quem não é o oficial (MANAGER na rota; TI e robô na regra).
    **Avisa, sem recusar**, quando a alteração do assento já foi aceita no SIRC
    depois que o ato foi gravado.
    **Desfazer devolve a linha idêntica**, com o mesmo id, uma vez só.
    **O ato sai da tela A** (`sirc_alteracao_acervo.atos_do_assento`).

Nomes e textos fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC                                          # noqa: E402
import rc_ato_do_script as RAS                                   # noqa: E402
import sirc_alteracao_acervo as SAA                              # noqa: E402
from bd_nativo import banco                                      # noqa: E402
from conftest import cg_login                                    # noqa: E402

AGORA = "2026-09-08T12:00:00"
EXTENSO = "oito dias do mes de setembro do ano de dois mil e vinte e seis"
SV = {
    "unit_name": "SERVENTIA EXTRAJUDICIAL DO OFICIO UNICO DE CIDADE EXEMPLO",
    "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
    "serventia_titulo": "Tabeliao e Oficial de Registro",
    "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
}
SENHA = "Senha#12345"
TEOR = "obs: o registrado se chama CRIANCA EXEMPLO DA SILVA."
MOTIVO = "conferido na imagem do termo: obs da lavratura, não averbação"
SCRIPT = "lancar_margem (script, ordem do oficial 10/11/2026)"
CRIADO_EM = "2026-11-10T10:57:05"


# ------------------------------------------------------------ o cenário

def _assento(db, chave: str) -> int:
    with db.transaction() as con:
        return int(RC.lavrar_assento(
            con, especie="NASCIMENTO", nome="CRIANCA EXEMPLO DA SILVA", sv=SV,
            agora=AGORA, data_extenso=EXTENSO, data_fato="1990-01-15",
            origem="EOFICIO", origem_chave=f"ACERVO-T088-{chave}",
            dados={"sexo": "M"}, usuario="carga",
            pessoas=[{"papel": "REGISTRADO", "nome": "CRIANCA EXEMPLO DA SILVA",
                      "sexo": "M"},
                     {"papel": "MAE", "nome": "ANA EXEMPLO SOUZA"}],
            termo_dados={"local_fato_nome": "Hospital Exemplo"})["assento_id"])


def _ato(db, *, chave: str = "A", do_script: bool = True,
         selo: str | None = None) -> tuple[int, int]:
    """Um nascimento com uma averbação; do script da margem, ou manual."""
    aid = _assento(db, chave)
    with db.transaction() as con:
        ato_id = int(RC.averbar(con, aid, teor=TEOR, agora="2026-10-01T10:00:00",
                                natureza="outra")["ato_id"])
        bd = banco(con)
        if do_script:
            bd.escrever(
                "UPDATE rc_atos SET criado_por = %s, origem = 'IMPORTACAO', "
                "origem_chave = %s, data_ato = '2002-04-25', criado_em = %s "
                "WHERE id = %s",
                (SCRIPT, f"ACERVO_TRANSCRITO:MARGEM:{aid}:L2-1", CRIADO_EM, ato_id))
        if selo:
            bd.escrever("UPDATE rc_atos SET selo = %s WHERE id = %s", (selo, ato_id))
    return aid, ato_id


def _linha(db, ato_id: int) -> dict | None:
    with db.connect() as con:
        r = banco(con).um("SELECT * FROM rc_atos WHERE id = %s", (int(ato_id),))
    return dict(r) if r else None


def _auditoria(db, acao: str) -> list[dict]:
    with db.connect() as con:
        return [dict(x) for x in banco(con).ler(
            "SELECT * FROM audit_logs WHERE action = %s ORDER BY id", (acao,))]


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "csrf ausente"
    return achado.group(1)


def _logado(casa, papel: str):
    login = f"pessoa_{papel.lower()}"
    casa["db"].create_user(login, f"PESSOA {papel} EXEMPLO", SENHA, papel)
    cg_login(casa["c"], login, SENHA)
    return casa["c"]


def _tirar(c, ato_id: int, **form):
    tela = c.get(f"/rcpn/ato/{ato_id}/tirar-do-script")
    assert tela.status_code == 200, tela.status_code
    return c.post(f"/rcpn/ato/{ato_id}/tirar-do-script",
                  data={"csrf_token": _token(tela.get_data(as_text=True)), **form},
                  follow_redirects=True)


def _oficial(db) -> dict:
    """O oficial, cadastrado (a auditoria aponta para `users`)."""
    with db.connect() as con:
        linha = banco(con).um("SELECT * FROM users WHERE username = 'oficial_t088'")
    if not linha:
        db.create_user("oficial_t088", "OFICIAL EXEMPLO", SENHA, "ADMIN")
        with db.connect() as con:
            linha = banco(con).um("SELECT * FROM users WHERE username = 'oficial_t088'")
    return dict(linha)


def _tirar_pela_regra(db, ato_id: int, **mais) -> dict:
    quem = mais["quem"] if "quem" in mais else _oficial(db)
    with db.transaction() as con:
        return RAS.tirar(con, ato_id, motivo=mais.get("motivo", MOTIVO),
                         confirmacao=mais.get("confirmacao", str(ato_id)),
                         quem=quem, agora="2026-12-15T10:00:00")


# --------------------------------------------------------------- tirar

def test_o_oficial_tira_pela_ficha_o_ato_do_script_sem_selo(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    antes = _linha(db, ato_id)
    c = _logado(cg_casa, "ADMIN")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f'data-tirar-do-script="{ato_id}"' in ficha
    assert f"/rcpn/ato/{ato_id}/tirar-do-script" in ficha

    previa = c.get(f"/rcpn/ato/{ato_id}/tirar-do-script").get_data(as_text=True)
    assert "AVERBACAO" in previa and "lancar_margem" in previa
    assert "obs: o registrado se chama" in previa and "25/04/2002" in previa
    assert 'name="confirmacao"' in previa

    r = _tirar(c, ato_id, motivo=MOTIVO, confirmacao=str(ato_id))
    assert r.status_code == 200
    assert f"Ato {ato_id} tirado da ficha" in r.get_data(as_text=True)
    assert _linha(db, ato_id) is None
    tirados = _auditoria(db, RAS.ACAO_TIRADO)
    assert len(tirados) == 1
    assert tirados[0]["entity_type"] == "rc_assentos"
    assert int(tirados[0]["entity_id"]) == aid
    detalhes = json.loads(tirados[0]["details"])
    assert detalhes["motivo"] == MOTIVO and detalhes["ato_id"] == ato_id
    assert detalhes["linha"] == json.loads(json.dumps(antes, default=str))
    # a ficha mostra o caminho de volta
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert "data-atos-tirados-do-script" in ficha
    assert f'data-tirar-do-script="{ato_id}"' not in ficha


def test_a_origem_chave_da_margem_basta_e_o_atos_a_margem_tambem(cg_casa):
    db = cg_casa["db"]
    _, um = _ato(db, chave="B1")
    _, outro = _ato(db, chave="B2")
    with db.transaction() as con:
        banco(con).escrever("UPDATE rc_atos SET criado_por = 'carga' WHERE id = %s", (um,))
        banco(con).escrever("UPDATE rc_atos SET criado_por = 'atos_a_margem_do_acervo', "
                            "origem_chave = NULL WHERE id = %s", (outro,))
    _tirar_pela_regra(db, um)
    _tirar_pela_regra(db, outro)
    assert _linha(db, um) is None and _linha(db, outro) is None


def test_recusa_o_ato_manual(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db, do_script=False)
    c = _logado(cg_casa, "ADMIN")
    assert f'data-tirar-do-script="{ato_id}"' not in c.get(f"/rcpn/{aid}").get_data(as_text=True)
    previa = c.get(f"/rcpn/ato/{ato_id}/tirar-do-script").get_data(as_text=True)
    assert "não foi gravado pelo script da margem" in previa
    assert 'name="confirmacao"' not in previa
    with pytest.raises(RAS.AtoDoScriptError, match="script da margem"):
        _tirar_pela_regra(db, ato_id)
    assert _linha(db, ato_id) is not None
    assert _auditoria(db, RAS.ACAO_TIRADO) == []


def test_recusa_o_ato_com_selo(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db, selo="SELO-EXEMPLO-1")
    c = _logado(cg_casa, "ADMIN")
    assert f'data-tirar-do-script="{ato_id}"' not in c.get(f"/rcpn/{aid}").get_data(as_text=True)
    r = c.post(f"/rcpn/ato/{ato_id}/tirar-do-script",
               data={"csrf_token": _token(c.get(f"/rcpn/{aid}").get_data(as_text=True)),
                     "motivo": MOTIVO, "confirmacao": str(ato_id)},
               follow_redirects=True)
    assert "o ato tem selo" in r.get_data(as_text=True)
    assert _linha(db, ato_id) is not None


def test_recusa_o_registro(cg_casa):
    db = cg_casa["db"]
    aid, _ = _ato(db, chave="REG")
    with db.transaction() as con:
        bd = banco(con)
        reg = bd.valor("SELECT id FROM rc_atos WHERE assento_id = %s AND tipo = 'REGISTRO'",
                       (aid,))
        if reg is None:
            reg = bd.escrever(
                "INSERT INTO rc_atos (assento_id, tipo, data_ato, teor, origem, criado_em) "
                "VALUES (%s, 'REGISTRO', '2002-04-25', 'termo', 'IMPORTACAO', %s) RETURNING id",
                (aid, CRIADO_EM))[0]["id"]
        bd.escrever("UPDATE rc_atos SET criado_por = %s, selo = NULL WHERE id = %s",
                    (SCRIPT, reg))
    with pytest.raises(RAS.AtoDoScriptError, match="REGISTRO não se tira"):
        _tirar_pela_regra(db, int(reg))
    assert _linha(db, int(reg)) is not None


def test_recusa_o_ato_para_o_qual_algo_aponta(cg_casa):
    db = cg_casa["db"]
    _, ato_id = _ato(db)
    with db.transaction() as con:
        banco(con).escrever(
            "INSERT INTO rc_checklists (tabela, ato_id, especie, resumo, criado_em) "
            "VALUES ('rc_atos', %s, 'NASCIMENTO', 'conferido', %s)", (ato_id, AGORA))
    with pytest.raises(RAS.AtoDoScriptError, match="rc_checklists"):
        _tirar_pela_regra(db, ato_id)
    assert _linha(db, ato_id) is not None


def test_recusa_quando_a_certidao_emitida_depois_traz_o_teor(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO rc_certidoes(numero, ano, assento_id, especie, nome, teor,
                   emitida_em, emitida_por)
               VALUES (7, 2026, %s, 'NASCIMENTO', 'CRIANCA EXEMPLO DA SILVA', %s,
                       '2026-12-01T09:00:00', 'ESCREVENTE EXEMPLO')""",
            (aid, f"Certifico ... Averbações: {TEOR} ..."))
    with pytest.raises(RAS.AtoDoScriptError, match="traz o teor deste ato"):
        _tirar_pela_regra(db, ato_id)
    assert _linha(db, ato_id) is not None


def test_recusa_motivo_curto_e_confirmacao_errada(cg_casa):
    db = cg_casa["db"]
    _, ato_id = _ato(db)
    with pytest.raises(RAS.AtoDoScriptError, match="pelo menos 20 letras"):
        _tirar_pela_regra(db, ato_id, motivo="engano do script")
    with pytest.raises(RAS.AtoDoScriptError, match="digite o número do ato"):
        _tirar_pela_regra(db, ato_id, confirmacao=str(ato_id + 1))
    assert _linha(db, ato_id) is not None


@pytest.mark.parametrize("papel", ["MANAGER", "USER", "AUDITOR"])
def test_quem_nao_e_admin_nao_entra(cg_casa, papel):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    c = _logado(cg_casa, papel)
    assert f'data-tirar-do-script="{ato_id}"' not in c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert c.get(f"/rcpn/ato/{ato_id}/tirar-do-script").status_code == 403
    token = _token(c.get(f"/rcpn/{aid}").get_data(as_text=True))
    r = c.post(f"/rcpn/ato/{ato_id}/tirar-do-script",
               data={"csrf_token": token, "motivo": MOTIVO, "confirmacao": str(ato_id)})
    assert r.status_code == 403
    assert _linha(db, ato_id) is not None


@pytest.mark.parametrize("quem", [
    {"id": 2, "username": "ti", "role": "ADMIN", "papel_real": "TI", "eh_robo": 0},
    {"id": 3, "username": "robo", "role": "ADMIN", "eh_robo": 1},
    None])
def test_a_regra_recusa_o_ti_o_robo_e_ninguem(cg_casa, quem):
    db = cg_casa["db"]
    _, ato_id = _ato(db)
    with pytest.raises(RAS.AtoDoScriptError):
        _tirar_pela_regra(db, ato_id, quem=quem)
    assert _linha(db, ato_id) is not None


def test_avisa_quando_a_alteracao_ja_foi_aceita_no_sirc(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO ge_envios (central, referencia, canal, situacao, protocolo,
                   quantos, enviado_em, registrado_em, registrado_por, origem)
               VALUES ('SIRC', %s, 'API', 'ENVIADO', 'protocolo exemplo', 1, %s, %s,
                       'quem mandou', 'TELA')""",
            (f"rc_atos:{aid}:2002-04-25", "2026-12-12T10:00:00", "2026-12-12T10:00:00"))
    with db.connect() as con:
        conferido = RAS.conferir(con, ato_id)
    assert conferido["recusas"] == []
    assert any("já foi ao SIRC na alteração de 12/12/2026; tirar aqui não tira lá" in a
               for a in conferido["avisos"])
    c = _logado(cg_casa, "ADMIN")
    assert "tirar aqui não tira lá" in c.get(
        f"/rcpn/ato/{ato_id}/tirar-do-script").get_data(as_text=True)
    r = _tirar(c, ato_id, motivo=MOTIVO, confirmacao=str(ato_id))
    assert "tirar aqui não tira lá" in r.get_data(as_text=True)
    assert _linha(db, ato_id) is None


def test_o_envio_aceito_antes_do_ato_nao_avisa(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO ge_envios (central, referencia, canal, situacao, protocolo,
                   quantos, enviado_em, registrado_em, registrado_por, origem)
               VALUES ('SIRC', %s, 'API', 'ENVIADO', 'protocolo exemplo', 1, %s, %s,
                       'quem mandou', 'TELA')""",
            (f"rc_atos:{aid}:2002-04-25", "2026-11-01T10:00:00", "2026-11-01T10:00:00"))
    with db.connect() as con:
        assert RAS.conferir(con, ato_id)["avisos"] == []


# --------------------------------------------------------------- desfazer

def test_desfazer_devolve_a_linha_identica_com_o_mesmo_id(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    antes = _linha(db, ato_id)
    c = _logado(cg_casa, "ADMIN")
    _tirar(c, ato_id, motivo=MOTIVO, confirmacao=str(ato_id))
    assert _linha(db, ato_id) is None

    lista = c.get(f"/rcpn/{aid}/atos-tirados-do-script")
    assert lista.status_code == 200
    html = lista.get_data(as_text=True)
    auditoria_id = _auditoria(db, RAS.ACAO_TIRADO)[0]["id"]
    assert f'data-tirado="{auditoria_id}"' in html and MOTIVO in html
    r = c.post(f"/rcpn/atos-tirados-do-script/{auditoria_id}/desfazer",
               data={"csrf_token": _token(html), "assento_id": aid,
                     "motivo": "o titular mandou devolver: era averbação de verdade"},
               follow_redirects=True)
    assert f"Ato {ato_id} devolvido à ficha" in r.get_data(as_text=True)
    assert _linha(db, ato_id) == antes
    assert len(_auditoria(db, RAS.ACAO_DEVOLVIDO)) == 1
    assert "devolvido em" in c.get(f"/rcpn/{aid}/atos-tirados-do-script").get_data(as_text=True)

    # uma vez só
    oficial = _oficial(db)
    with db.transaction() as con, pytest.raises(RAS.AtoDoScriptError, match="já"):
        RAS.desfazer(con, auditoria_id, motivo="de novo, para conferir a trava",
                     quem=oficial, agora="2026-12-15T11:00:00")
    assert _linha(db, ato_id) == antes


def test_quem_nao_e_admin_nao_desfaz(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    _tirar_pela_regra(db, ato_id)
    auditoria_id = _auditoria(db, RAS.ACAO_TIRADO)[0]["id"]
    c = _logado(cg_casa, "MANAGER")
    token = _token(c.get(f"/rcpn/{aid}").get_data(as_text=True))
    r = c.post(f"/rcpn/atos-tirados-do-script/{auditoria_id}/desfazer",
               data={"csrf_token": token, "assento_id": aid,
                     "motivo": "o titular mandou devolver: era averbação de verdade"})
    assert r.status_code == 403
    assert _linha(db, ato_id) is None


# --------------------------------------------------------------- os leitores

def test_o_ato_tirado_sai_da_tela_a(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _ato(db)
    with db.connect() as con:
        assert ato_id in [int(a["id"]) for a in SAA.atos_do_assento(con, aid)]
    _tirar_pela_regra(db, ato_id)
    with db.connect() as con:
        assert ato_id not in [int(a["id"]) for a in SAA.atos_do_assento(con, aid)]
        assert ato_id not in [int(a["id"]) for a in RC.blocos_do(con, aid)["AVERBACAO"]]
