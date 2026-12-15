"""A FICHA DO ACERVO QUE O LIVRO DESMENTE (Registro Civil, T083, 15/12/2026).

O mesmo termo entrou em duas fichas, com folha e data do registro diferentes.
A errada foi ao SIRC e recebeu averbação de CPF selada; a certa é a do livro.
O `RC_ASSENTO_REPETIDO` de sempre recusa (a data difere, e a errada tem ato
além do registro). Com `conferido_no_livro` — o oficial diz onde conferiu no
livro —, ele cancela a errada.

O QUE ESTES TESTES GUARDAM
    - mesmo livro e mesmo termo, folha e data diferentes: a que sai fica
      CANCELADO, apontando a que fica, e o ato repetido (o CPF nas duas) fica
      com ela, com o selo como estava;
    - ato da que sai sem par na que fica continua recusando;
    - termo diferente recusa;
    - sem «conferido no livro: folha …» recusa;
    - a inclusão da que sai no SIRC só avisa (a exclusão é à mão);
    - o caminho de volta é o `RC_TERMO_CANCELADO_DESFEITO`.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import correcoes_de_oficio as CDO  # noqa: E402
import rc_matricula as RM  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-12-15T10:00:00"
MOTIVO = "Duas fichas do mesmo termo; a da carga antiga tem folha e data erradas."
CONFERIDO = "Conferido no livro: folha 82, imagem 0164 do livro A-9."
AFIRMACAO = ("Afirmo, sob minha responsabilidade, que conferi o livro de papel e que a "
             "correção pedida é a que o livro diz.")
REPETIDO = "RC_ASSENTO_REPETIDO"
VOLTA = "RC_TERMO_CANCELADO_DESFEITO"


def _mat(livro: int, folha: int, termo: int, *, ano: str) -> str:
    base = f"1234560155{ano}1{livro:05d}{folha:03d}{termo:07d}"
    return base + RM.digito_verificador(base)


def _pessoas(db) -> dict:
    ids = {
        "mario": db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN"),
        "carla": db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER"),
    }
    return {nome: db.get_user(uid) for nome, uid in ids.items()}


def _assento(db, *, folha: int, ano: str, numero=7001, livro=9, origem="IMPORTACAO",
             nome="FULANO EXEMPLO") -> int:
    with db.transaction() as con:
        bd = banco(con)
        aid = int(bd.escrever(
            """INSERT INTO rc_assentos (serie, especie, numero, matricula, nome, data_ato,
                   data_fato, teor, situacao, origem, origem_chave, livro_volume,
                   digi_sha256, dados_json, criado_em)
               VALUES ('RC_A', 'NASCIMENTO', %s, %s, %s, %s, '2005-01-10',
                   'Termo de exemplo.', 'ATIVO', %s, %s, %s, %s, '{}', %s) RETURNING id""",
            (numero, _mat(livro, folha, numero, ano=ano), nome, f"{ano}-03-15", origem,
             f"teste:{origem}:{folha}:{numero}", f"A-{livro}", "a" * 64, AGORA))[0]["id"])
        bd.escrever("INSERT INTO rc_pessoas (assento_id, papel, nome, criado_em) "
                    "VALUES (%s, 'REGISTRADO', %s, %s)", (aid, nome, AGORA))
    return aid


def _ato(db, aid: int, tipo: str, natureza: str | None, *, selo: str | None = None,
         teor: str = "Averbação de exemplo.") -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO rc_atos (assento_id, tipo, natureza, selo, data_ato, teor,
                   origem, criado_em)
               VALUES (%s, %s, %s, %s, '2025-06-01', %s, 'MANUAL', %s) RETURNING id""",
            (aid, tipo, natureza, selo, teor, AGORA))[0]["id"])


def _no_sirc(db, aid: int, *, protocolo: str, situacao: str = "ENVIADO") -> None:
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO ge_envios (central, referencia, situacao, protocolo, enviado_em,
                   registrado_em, registrado_por, origem)
               VALUES ('SIRC', %s, %s, %s, '2026-11-20T09:00:00', %s, 'teste', 'SISTEMA')""",
            (f"rc_assentos:{aid}:2026-11-20", situacao, protocolo, AGORA))


def _um(db, sql: str, args=()) -> dict | None:
    with db.connect() as con:
        return banco(con).um(sql, args)


def _linha(db, aid: int) -> dict:
    return dict(_um(db, "SELECT * FROM rc_assentos WHERE id = %s", (aid,)))


def _propor(db, quem: dict, tipo: str, **parametros) -> dict:
    with db.transaction() as con:
        return CDO.propor(con, tipo=tipo, parametros=parametros, motivo=MOTIVO,
                          quem=quem, agora=AGORA)


def _aprovar(db, quem: dict, correcao_id: int) -> dict:
    with db.transaction() as con:
        return CDO.aprovar(con, correcao_id, aprovador=quem, afirmo=True,
                           afirmacao=AFIRMACAO, agora=AGORA)


def _par(db) -> tuple[int, int]:
    """A ficha que fica (do arquivo, folha 82, 2006) e a que sai (da carga,
    folha 62, 2005), cada uma com a averbação de CPF; a da que sai, selada."""
    fica = _assento(db, folha=82, ano="2006", origem="ARQUIVO")
    sai = _assento(db, folha=62, ano="2005")
    _ato(db, fica, "AVERBACAO", "cpf_347")
    _ato(db, sai, "AVERBACAO", None, selo="SELOEXEMPLO1",
         teor="Averbo neste assento o CPF de exemplo.")
    return fica, sai


def test_a_ficha_desmentida_fica_cancelada_e_o_ato_repetido_fica_com_ela(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica, sai = _par(db)
    # Sem a conferência no livro, a regra de sempre recusa este par: a data difere.
    velho = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai)
    assert not velho["ok"] and any("data do registro difere" in x for x in velho["recusas"])
    era_fica = _linha(db, fica)
    atos_antes = _um(db, "SELECT count(*) AS n, string_agg(selo, ',') AS selos "
                         "FROM rc_atos WHERE assento_id = %s", (sai,))
    feita = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica,
                    assento_que_sai=sai, conferido_no_livro=CONFERIDO)
    assert feita["ok"], feita["recusas"]
    assert any("ato repetido" in a and "SELOEXEMPLO1" in a and "cpf_347" in a
               for a in feita["avisos"]), feita["avisos"]
    assert any("folha 82" in a and "folha 62" in a for a in feita["avisos"]), feita["avisos"]
    assert not any("SIRC (lote" in a for a in feita["avisos"])
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["ok"] and r["situacao"] == CDO.APROVADA_EXECUTADA, r
    agora = _linha(db, sai)
    assert agora["situacao"] == "CANCELADO"
    dados = json.loads(agora["dados_json"])
    assert dados["mantido_assento_id"] == fica
    assert dados["cancelado_correcao"] == feita["id"]
    assert dados["cancelado_motivo"].startswith("SUBSTITUÍDA PELO LIVRO")
    assert CONFERIDO in dados["cancelado_motivo"]
    assert dados["cancelado_em"] == AGORA
    assert _linha(db, fica) == era_fica
    # O selo não se estorna: o ato fica com a ficha cancelada, como estava.
    assert dict(_um(db, "SELECT count(*) AS n, string_agg(selo, ',') AS selos "
                        "FROM rc_atos WHERE assento_id = %s", (sai,))) == dict(atos_antes)
    auditoria = _um(db, "SELECT count(*) AS n FROM audit_logs WHERE action = %s "
                        "AND entity_type = 'rc_assentos' AND entity_id = %s",
                    (CDO.ACAO_EXECUTADA, sai))
    assert auditoria["n"] == 1
    linha = _um(db, "SELECT * FROM correcoes_de_oficio WHERE id = %s", (feita["id"],))
    assert "FULANO" not in json.dumps(dict(linha), default=str).upper()


def test_ato_sem_par_na_que_fica_continua_recusando(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica, sai = _par(db)
    outro = _ato(db, sai, "AVERBACAO", "divorcio", selo="SELOEXEMPLO2")
    r = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai,
                conferido_no_livro=CONFERIDO)
    assert not r["ok"]
    assert any(f"AVERBACAO {outro}" in x and "além do registro" in x
               for x in r["recusas"]), r["recusas"]
    assert any("selo, protocolo ou custas" in x for x in r["recusas"]), r["recusas"]


def test_termo_diferente_recusa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica = _assento(db, folha=82, ano="2006", origem="ARQUIVO")
    sai = _assento(db, folha=62, ano="2005", numero=7002)
    r = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai,
                conferido_no_livro=CONFERIDO)
    assert not r["ok"] and any("O termo difere" in x for x in r["recusas"]), r


def test_sem_a_conferencia_no_livro_recusa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica, sai = _par(db)
    r = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai,
                conferido_no_livro="olhei")
    assert not r["ok"] and any("conferido no livro" in x for x in r["recusas"]), r


def test_a_inclusao_no_sirc_da_que_sai_so_avisa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica, sai = _par(db)
    _no_sirc(db, sai, protocolo="LOTE-EXEMPLO-9")
    _no_sirc(db, fica, protocolo="LOTE-DA-OUTRA")
    feita = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica,
                    assento_que_sai=sai, conferido_no_livro=CONFERIDO)
    assert feita["ok"], feita["recusas"]
    sirc = [a for a in feita["avisos"] if "SIRC (lote" in a]
    assert len(sirc) == 1 and "LOTE-EXEMPLO-9" in sirc[0], feita["avisos"]
    assert "SIRC-Web é à mão" in sirc[0] and "não sobe sozinha" in sirc[0]
    assert _aprovar(db, p["mario"], feita["id"])["ok"]
    assert _linha(db, sai)["situacao"] == "CANCELADO"


def test_a_ficha_cancelada_volta_pelo_caminho_de_volta(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica, sai = _par(db)
    era = _linha(db, sai)
    feita = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica,
                    assento_que_sai=sai, conferido_no_livro=CONFERIDO)
    assert _aprovar(db, p["mario"], feita["id"])["ok"]
    volta = _propor(db, p["carla"], VOLTA, assento_id=sai)
    assert volta["ok"], volta["recusas"]
    assert _aprovar(db, p["mario"], volta["id"])["ok"]
    agora = _linha(db, sai)
    assert agora["situacao"] == "ATIVO"
    assert json.loads(agora["dados_json"]) == json.loads(era["dados_json"])


def test_em_branco_o_pedido_e_o_de_sempre():
    """A proposta de antes (sem a chave) relê o mesmo «antes» na aprovação."""
    params, recusas = CDO.CATALOGO[REPETIDO].normalizar(
        {"assento_que_fica": "11", "assento_que_sai": "12", "conferido_no_livro": "  "})
    assert params == {"assento_que_fica": 11, "assento_que_sai": 12} and not recusas
