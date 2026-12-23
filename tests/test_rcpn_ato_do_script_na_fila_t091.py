"""O ATO QUE O SCRIPT DA MARGEM GRAVOU, TIRADO PELA FILA (T091, 15/12/2026).

Decisão do titular (D3, «régua estreita»): a «obs» da lavratura que o script
`lancar_margem` gravou como averbação sai da ficha pela fila de correções de
ofício — um ato por proposta —, e o oficial aprova em LOTE, com uma afirmação.

O QUE ESTES TESTES GUARDAM
    - propor não muda nada fora da fila; aprovar apaga a linha, e a auditoria
      leva a linha inteira;
    - só o ato do script (criado_por ou origem_chave da margem), sem selo, que
      não é o REGISTRO, de assento não cancelado e sem nada que aponte para
      ele; a certidão que o cita recusa; a recusa diz tudo de uma vez;
    - avisa, sem recusar, quando a alteração ou a inclusão foi ao SIRC depois
      do ato, e quando há certidão posterior que não o cita;
    - o «antes» que mudou entre a proposta e a aprovação dá FALHOU;
    - o lote aprova várias de uma vez, também duas da mesma ficha;
    - o tipo inverso devolve a linha idêntica, com o mesmo número, uma vez só;
    - o robô propõe e não aprova.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import correcoes_de_oficio as CDO  # noqa: E402
import identidade_do_robo as IDR  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-12-15T15:00:00"
CRIADO_EM = "2026-11-10T10:57:05"
SCRIPT = "lancar_margem (script, ordem do oficial 10/11/2026)"
TEOR = "obs: o registrado foi declarado pelo pai, conforme exemplo."
MOTIVO = ("Conferido na imagem do termo: é a obs da própria lavratura, e não "
          "averbação.")
AFIRMACAO = ("Afirmo, sob minha responsabilidade, que conferi as imagens e que estes "
             "atos são só a obs da lavratura.")
URL = "/administrativo/correcoes-de-oficio"
TIRAR = "RC_ATO_DO_SCRIPT_TIRADO"
DEVOLVER = "RC_ATO_DO_SCRIPT_DEVOLVIDO"


# ------------------------------------------------------------- a casa

def _pessoas(db) -> dict:
    ids = {
        "mario": db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN"),
        "carla": db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER"),
        "robo": db.create_user("robo_rcpn", "Robo do Registro Civil", SENHA, "USER",
                               eh_robo=1),
    }
    with db.transaction() as con:
        IDR.definir_responsavel_do_robo(con, ids["robo"], ids["mario"])
    return {nome: db.get_user(uid) for nome, uid in ids.items()}


def _escrever(db, sql: str, args=()) -> list:
    with db.transaction() as con:
        return banco(con).escrever(sql, args)


def _um(db, sql: str, args=()) -> dict | None:
    with db.connect() as con:
        r = banco(con).um(sql, args)
    return dict(r) if r else None


def _ler(db, sql: str, args=()) -> list[dict]:
    with db.connect() as con:
        return [dict(x) for x in banco(con).ler(sql, args)]


def _assento(db, termo: int, *, situacao: str = "ATIVO") -> int:
    return int(_escrever(
        db, """INSERT INTO rc_assentos (serie, especie, numero, matricula, nome, data_ato,
                   data_fato, teor, situacao, origem, origem_chave, livro_volume, criado_em)
               VALUES ('RC_A', 'NASCIMENTO', %s, %s, 'FULANO EXEMPLO', '2009-10-02',
                   '2009-09-20', 'Termo de exemplo.', %s, 'IMPORTACAO', %s, 'A-9', %s)
               RETURNING id""",
        (termo, f"MATRICULA-{termo}", situacao, f"teste:{termo}", CRIADO_EM))[0]["id"])


def _ato(db, assento_id: int, *, tipo: str = "AVERBACAO", criado_por: str | None = SCRIPT,
         origem_chave: str | None = "auto", selo: str | None = None,
         teor: str = TEOR) -> int:
    chave = (f"{CDO.CHAVE_DO_SCRIPT_DA_MARGEM}{assento_id}:L2-1"
             if origem_chave == "auto" else origem_chave)
    return int(_escrever(
        db, """INSERT INTO rc_atos (assento_id, tipo, data_ato, teor, origem, origem_chave,
                   criado_em, criado_por, natureza, selo, fundamento)
               VALUES (%s, %s, '2009-10-02', %s, 'IMPORTACAO', %s, %s, %s, 'retificacao',
                   %s, NULL) RETURNING id""",
        (assento_id, tipo, teor, chave, CRIADO_EM, criado_por, selo))[0]["id"])


def _linha(db, ato_id: int) -> dict | None:
    return _um(db, "SELECT * FROM rc_atos WHERE id = %s", (int(ato_id),))


def _foto(db) -> str:
    return json.dumps([_ler(db, f"SELECT * FROM {t} ORDER BY id")
                       for t in ("rc_assentos", "rc_atos")], default=str, sort_keys=True)


def _propor(db, quem: dict, tipo: str = TIRAR, **parametros) -> dict:
    with db.transaction() as con:
        return CDO.propor(con, tipo=tipo, parametros=parametros, motivo=MOTIVO,
                          quem=quem, agora=AGORA)


def _aprovar(db, quem: dict, correcao_id: int) -> dict:
    with db.transaction() as con:
        return CDO.aprovar(con, correcao_id, aprovador=quem, afirmo=True,
                           afirmacao=AFIRMACAO, agora=AGORA)


def _envio(db, referencia: str, quando: str, situacao: str = "ENVIADO") -> None:
    _escrever(db, """INSERT INTO ge_envios (central, referencia, canal, situacao, protocolo,
                         quantos, enviado_em, registrado_em, registrado_por, origem)
                     VALUES ('SIRC', %s, 'API', %s, 'protocolo exemplo', 1, %s, %s,
                         'quem mandou', 'TELA')""",
              (referencia, situacao, quando, quando))


def _certidao(db, assento_id: int, teor: str, *, cancelada: bool = False) -> None:
    _escrever(db, """INSERT INTO rc_certidoes (numero, ano, assento_id, especie, nome, teor,
                         emitida_em, emitida_por, cancelada_em)
                     VALUES ((SELECT COALESCE(MAX(numero), 0) + 1 FROM rc_certidoes), 2026,
                         %s, 'NASCIMENTO', 'FULANO EXEMPLO', %s,
                         '2026-12-01T09:00:00', 'ESCREVENTE EXEMPLO', %s)""",
              (assento_id, teor, "2026-12-02T09:00:00" if cancelada else None))


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe o csrf_token"
    return achado.group(1)


# ------------------------------------------------- tirar pela fila


def test_propor_nao_muda_nada_e_aprovar_tira_o_ato_com_a_linha_na_auditoria(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    ato = _ato(db, aid)
    era = _linha(db, ato)
    foto = _foto(db)
    feita = _propor(db, p["carla"], ato_id=ato)
    assert feita["ok"], feita["recusas"]
    assert _foto(db) == foto, "propor mexeu no Registro Civil"
    assert feita["antes"]["linha"] == json.loads(json.dumps(era, default=str))
    assert any("apagado da ficha" in a for a in feita["avisos"])
    proposta = _um(db, "SELECT * FROM correcoes_de_oficio WHERE id = %s", (feita["id"],))
    assert proposta["atribuicao"] == "RCPN" and proposta["alvo_tabela"] == "rc_atos"

    r = _aprovar(db, p["mario"], feita["id"])
    assert r["ok"] and r["situacao"] == CDO.APROVADA_EXECUTADA, r
    assert _linha(db, ato) is None
    assert _um(db, "SELECT situacao FROM rc_assentos WHERE id = %s", (aid,))["situacao"] == "ATIVO"
    auditoria = _ler(db, "SELECT * FROM audit_logs WHERE action = %s",
                     (CDO.ACAO_EXECUTADA,))
    assert len(auditoria) == 1
    assert auditoria[0]["entity_type"] == "rc_atos" and int(auditoria[0]["entity_id"]) == ato
    detalhes = json.loads(auditoria[0]["details"])
    assert detalhes["antes"] == json.loads(json.dumps(era, default=str))
    assert detalhes["correcao_de_oficio"] == feita["id"] and detalhes["tipo"] == TIRAR
    assert _ler(db, "SELECT id FROM audit_logs WHERE action = %s", (CDO.ACAO_DA_AFIRMACAO,))


def test_a_origem_chave_da_margem_basta_e_o_atos_a_margem_tambem(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    um = _ato(db, _assento(db, 111), criado_por="carga")
    outro = _ato(db, _assento(db, 112), criado_por="atos_a_margem_do_acervo",
                 origem_chave=None)
    for ato in (um, outro):
        feita = _propor(db, p["carla"], ato_id=ato)
        assert feita["ok"], feita["recusas"]
        assert _aprovar(db, p["mario"], feita["id"])["ok"]
        assert _linha(db, ato) is None


def test_a_recusa_diz_tudo_de_uma_vez(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 121)
    ato = _ato(db, aid, criado_por="ESCREVENTE EXEMPLO", origem_chave=None,
               selo="SELO-EXEMPLO-1")
    _escrever(db, "INSERT INTO rc_checklists (tabela, ato_id, especie, resumo, criado_em) "
                  "VALUES ('rc_atos', %s, 'NASCIMENTO', 'conferido', %s)", (ato, AGORA))
    _certidao(db, aid, f"Certifico ... Averbações: {TEOR} ...")
    foto = _foto(db)
    r = _propor(db, p["carla"], ato_id=ato)
    assert not r["ok"] and r["id"] is None
    texto = " | ".join(r["recusas"])
    assert "não foi gravado pelo script da margem" in texto
    assert "tem selo" in texto
    assert "rc_checklists.ato_id (1)" in texto
    assert "traz o teor dele" in texto
    assert len(r["recusas"]) == 4, r["recusas"]
    assert _foto(db) == foto
    assert _um(db, "SELECT count(*) AS n FROM correcoes_de_oficio")["n"] == 0


@pytest.mark.parametrize("caso", ["registro", "assento_cancelado", "nao_existe",
                                  "certidao_das_atribuicoes", "pedido_ruim"])
def test_outras_recusas(cg_casa, caso):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 131, situacao="CANCELADO" if caso == "assento_cancelado" else "ATIVO")
    ato = _ato(db, aid, tipo="REGISTRO" if caso == "registro" else "AVERBACAO")
    if caso == "certidao_das_atribuicoes":
        _escrever(db, """INSERT INTO at_certidoes (atribuicao, numero, ano, tabela,
                             registro_id, atos_ids, teor, emitida_em)
                         VALUES ('RCPN', 1, 2026, 'rc_assentos', %s, %s, 'texto', %s)""",
                  (aid, json.dumps([ato]), AGORA))
    pedido = {"nao_existe": ato + 1000, "pedido_ruim": f"{ato}, {ato + 1}"}.get(caso, ato)
    r = _propor(db, p["carla"], ato_id=pedido)
    assert not r["ok"], caso
    esperado = {"registro": "o registro não se tira", "assento_cancelado": "CANCELADO",
                "nao_existe": "não existe", "certidao_das_atribuicoes": "at_certidoes",
                "pedido_ruim": "Informe UM ato"}[caso]
    assert any(esperado in x for x in r["recusas"]), r["recusas"]
    assert _linha(db, ato) is not None


def test_a_certidao_cancelada_ou_que_nao_cita_so_avisa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 141)
    ato = _ato(db, aid)
    _certidao(db, aid, f"Certifico ... {TEOR}", cancelada=True)
    _certidao(db, aid, "Certifico ... sem averbação ...")
    r = _propor(db, p["carla"], ato_id=ato)
    assert r["ok"], r["recusas"]
    texto = " | ".join(r["avisos"])
    assert "e cancelada, trazia o teor dele" in texto
    assert "não traz o teor no texto guardado" in texto


# ------------------------------------------------- o SIRC avisa, e não recusa


def test_avisa_a_alteracao_e_a_inclusao_que_foram_ao_sirc_depois_do_ato(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 151)
    ato = _ato(db, aid)
    _envio(db, f"rc_atos:{aid}:2009-10-02", "2026-12-15T10:00:00")
    _envio(db, f"rc_assentos:{aid}", "2026-12-12T10:00:00", situacao="JA_NO_SIRC")
    _envio(db, f"rc_atos:{aid}:2009-10-03", "2026-12-14T10:00:00", situacao="REJEITADO")
    r = _propor(db, p["carla"], ato_id=ato)
    assert r["ok"], r["recusas"]
    texto = " | ".join(r["avisos"])
    assert ("Este ato já foi ao SIRC na alteração de 15/12/2026; tirar aqui não tira lá — "
            "o próximo envio da alteração desta ficha o apaga no SIRC.") in texto
    assert "A inclusão desta ficha no SIRC foi registrada em 12/12/2026" in texto
    assert "14/12/2026" not in texto, "o REJEITADO não avisa"
    proposta = _um(db, "SELECT avisos_json FROM correcoes_de_oficio WHERE id = %s",
                   (r["id"],))
    assert "tirar aqui não tira lá" in proposta["avisos_json"]
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    assert _linha(db, ato) is None


def test_o_envio_antes_do_ato_nao_avisa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 152)
    ato = _ato(db, aid)
    _envio(db, f"rc_atos:{aid}:2009-10-02", "2026-11-01T10:00:00")
    _envio(db, f"rc_assentos:{aid}", "2026-11-01T10:00:00")
    r = _propor(db, p["carla"], ato_id=ato)
    assert r["ok"] and not any("SIRC" in a for a in r["avisos"]), r["avisos"]


# ------------------------------------------------- o antes que mudou


@pytest.mark.parametrize("mudanca", ["teor", "certidao", "sirc", "tirado"])
def test_o_antes_que_mudou_da_falhou_e_nada_se_apaga(cg_casa, mudanca):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 161)
    ato = _ato(db, aid)
    feita = _propor(db, p["carla"], ato_id=ato)
    assert feita["ok"], feita["recusas"]
    if mudanca == "teor":
        _escrever(db, "UPDATE rc_atos SET teor = %s WHERE id = %s", (TEOR + " (editado)", ato))
    elif mudanca == "certidao":
        _certidao(db, aid, f"Certifico ... {TEOR}")
    elif mudanca == "sirc":
        _envio(db, f"rc_atos:{aid}:2009-10-02", "2026-12-15T11:00:00")
    else:
        segunda = _propor(db, p["carla"], ato_id=ato)
        assert _aprovar(db, p["mario"], segunda["id"])["ok"]
    r = _aprovar(db, p["mario"], feita["id"])
    assert not r["ok"] and r["situacao"] == CDO.FALHOU, r
    assert "mudou" in r["falha"]
    if mudanca != "tirado":
        assert _linha(db, ato) is not None


def test_a_conferencia_que_nao_fecha_desfaz_o_delete(cg_casa, monkeypatch):
    db = cg_casa["db"]
    p = _pessoas(db)
    ato = _ato(db, _assento(db, 171))
    feita = _propor(db, p["carla"], ato_id=ato)
    monkeypatch.setattr(CDO.CATALOGO[TIRAR], "conferir_execucao",
                        lambda *a, **k: ["conferência de teste"])
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["situacao"] == CDO.FALHOU and "conferência de teste" in r["falha"]
    assert _linha(db, ato) is not None


# ------------------------------------------------- o lote


def test_o_lote_tira_varios_atos_com_uma_afirmacao(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    a1, a2 = _assento(db, 181), _assento(db, 182)
    atos = [_ato(db, a1), _ato(db, a1, teor="obs: outra nota de exemplo."), _ato(db, a2)]
    feitas = []
    for ato in atos:
        r = _propor(db, p["robo"], ato_id=ato)
        assert r["ok"], r["recusas"]
        feitas.append(r["id"])
    with db.connect() as con:
        assert any(t["chave"] == TIRAR and t["n"] == 3 for t in CDO.tipos_com_lote(con))
        lote = CDO.lote_para_aprovar(con, tipo=TIRAR)
    assert [i["id"] for i in lote["itens"]] == feitas
    assert all(i["linhas"][0]["antes"]["teor"] for i in lote["itens"])
    r = CDO.aprovar_em_lote(db.transaction, feitas, tipo=TIRAR, aprovador=p["mario"],
                            afirmo=True, afirmacao=AFIRMACAO, agora=AGORA)
    assert r["ok"] and r["executadas"] == feitas and not r["falharam"], r
    assert all(_linha(db, ato) is None for ato in atos)
    assert len(_ler(db, "SELECT id FROM audit_logs WHERE action = %s",
                    (CDO.ACAO_DO_LOTE,))) == 1


def test_a_tela_do_lote_mostra_o_ato_e_aprova(cg_casa):
    from conftest import cg_login
    db = cg_casa["db"]
    p = _pessoas(db)
    atos = [_ato(db, _assento(db, 190 + i)) for i in range(2)]
    feitas = [_propor(db, p["carla"], ato_id=ato)["id"] for ato in atos]
    mario = cg_casa["app"].test_client()
    cg_login(mario, "mario", SENHA)
    tela = mario.get(f"{URL}/lote?tipo={TIRAR}")
    assert tela.status_code == 200
    html = tela.get_data(as_text=True)
    for n in feitas:
        assert f'name="ids" value="{n}" checked' in html
    assert "obs: o registrado foi declarado" in html and "lancar_margem" in html
    ficha = mario.get(f"{URL}/{feitas[0]}").get_data(as_text=True)
    assert "tirar da ficha" in ficha.lower()
    r = mario.post(f"{URL}/aprovar-em-lote",
                   data={"csrf_token": _token(html), "tipo": TIRAR, "ids": feitas,
                         "afirmo": "1", "afirmacao": AFIRMACAO})
    assert r.status_code == 302
    assert all(_linha(db, ato) is None for ato in atos)


# ------------------------------------------------- quem propõe e quem aprova


def test_o_robo_propoe_e_nao_aprova(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    ato = _ato(db, _assento(db, 201))
    feita = _propor(db, p["robo"], ato_id=ato)
    assert feita["ok"], feita["recusas"]
    r = _aprovar(db, p["robo"], feita["id"])
    assert not r["ok"] and "robô" in r["recusa"]
    robo_admin = dict(p["robo"], role="ADMIN")
    assert "robô" in _aprovar(db, robo_admin, feita["id"])["recusa"]
    assert "oficial" in _aprovar(db, p["carla"], feita["id"])["recusa"]
    assert _linha(db, ato) is not None
    assert _um(db, "SELECT situacao FROM correcoes_de_oficio WHERE id = %s",
               (feita["id"],))["situacao"] == CDO.PROPOSTA


# ------------------------------------------------- o caminho de volta


def _tirado(db, p: dict, ato: int) -> int:
    feita = _propor(db, p["carla"], ato_id=ato)
    assert feita["ok"], feita["recusas"]
    assert _aprovar(db, p["mario"], feita["id"])["ok"]
    return feita["id"]


def test_o_inverso_devolve_a_linha_identica_com_o_mesmo_numero_uma_vez_so(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    ato = _ato(db, _assento(db, 211))
    era = _linha(db, ato)
    tirou = _tirado(db, p, ato)
    assert _linha(db, ato) is None
    volta = _propor(db, p["carla"], DEVOLVER, correcao_id=tirou)
    assert volta["ok"], volta["recusas"]
    assert _linha(db, ato) is None, "propor a volta mexeu no Registro Civil"
    r = _aprovar(db, p["mario"], volta["id"])
    assert r["ok"] and r["situacao"] == CDO.APROVADA_EXECUTADA, r
    assert _linha(db, ato) == era
    auditoria = _ler(db, "SELECT details FROM audit_logs WHERE action = %s ORDER BY id",
                     (CDO.ACAO_EXECUTADA,))
    assert json.loads(auditoria[-1]["details"])["depois"] == json.loads(
        json.dumps(era, default=str))
    # uma vez só: o número está ocupado e a correção já foi devolvida
    de_novo = _propor(db, p["carla"], DEVOLVER, correcao_id=tirou)
    assert not de_novo["ok"]
    texto = " | ".join(de_novo["recusas"])
    assert "não está livre" in texto and f"já foi devolvido pela correção {volta['id']}" in texto
    # tirado de novo, a primeira correção não volta outra vez
    _tirado(db, p, ato)
    outra = _propor(db, p["carla"], DEVOLVER, correcao_id=tirou)
    assert not outra["ok"] and any("já foi devolvido" in x for x in outra["recusas"])


def test_o_inverso_recusa_o_que_nao_e_ato_tirado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    ato = _ato(db, _assento(db, 221))
    aberta = _propor(db, p["carla"], ato_id=ato)
    r = _propor(db, p["carla"], DEVOLVER, correcao_id=aberta["id"])
    assert not r["ok"] and any("PROPOSTA" in x for x in r["recusas"]), r["recusas"]
    r = _propor(db, p["carla"], DEVOLVER, correcao_id=aberta["id"] + 500)
    assert not r["ok"] and any("não existe" in x for x in r["recusas"])
    # outro tipo da fila
    outro = _propor(db, p["carla"], "RC_TERMO_CANCELADO", assento_id=_assento(db, 222))
    assert outro["ok"], outro["recusas"]
    r = _propor(db, p["carla"], DEVOLVER, correcao_id=outro["id"])
    assert not r["ok"] and any("é do tipo RC_TERMO_CANCELADO" in x for x in r["recusas"])
    assert _um(db, "SELECT count(*) AS n FROM correcoes_de_oficio WHERE tipo = %s",
               (DEVOLVER,))["n"] == 0


def test_o_inverso_que_encontra_o_numero_ocupado_falha_sem_gravar(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    ato = _ato(db, _assento(db, 231))
    era = _linha(db, ato)
    tirou = _tirado(db, p, ato)
    volta = _propor(db, p["carla"], DEVOLVER, correcao_id=tirou)
    assert volta["ok"], volta["recusas"]
    # alguém devolveu o número por outro caminho entre a proposta e a aprovação
    colunas = sorted(era)
    _escrever(db, f"INSERT INTO rc_atos ({', '.join(colunas)}) "
                  f"VALUES ({', '.join(['%s'] * len(colunas))})",
              tuple(era[c] for c in colunas))
    r = _aprovar(db, p["mario"], volta["id"])
    assert not r["ok"] and r["situacao"] == CDO.FALHOU, r


def test_os_dois_tipos_estao_no_catalogo_do_rcpn():
    for chave in (TIRAR, DEVOLVER):
        t = CDO.CATALOGO[chave]
        assert t.atribuicao == "RCPN" and t.alvo_tabela == "rc_atos"
    assert {c[0] for c in CDO.VINCULOS_DO_ATO} >= {"sd_selos", "at_certidoes", "cx_item_do_ato",
                                                   "nu_lugares", "rc_checklists"}
    assert len(CDO.VINCULOS_DO_ATO) == 16
