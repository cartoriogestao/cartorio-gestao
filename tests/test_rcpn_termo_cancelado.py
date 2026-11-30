"""O TERMO CANCELADO NO LIVRO QUE ENTROU ATIVO (Registro Civil, 30/11/2026).

O termo começado e riscado no papel foi transcrito com o resto do livro e
entrou como ATIVO. Nenhuma tela o cancelava.

O QUE ESTES TESTES GUARDAM
    - o oficial aprova com a afirmação expressa e o servidor marca CANCELADO,
      com o motivo, sem ato, selo nem custas, sem tocar em matrícula, teor,
      pessoas e imagem, e sem perder nada do que já estava nos dados;
    - só termo do acervo, ATIVO e solto;
    - o que mudou entre a proposta e a aprovação impede a execução;
    - o caminho de volta, que só alcança o que esta fila cancelou;
    - o cancelado sai da carga da CRC, e o assento que ficou no lugar não muda.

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
import crc_carga as CRC  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-11-30T15:00:00"
MOTIVO = ("O termo está riscado CANCELADO no livro, sem assinaturas, e foi refeito no "
          "termo seguinte.")
AFIRMACAO = ("Afirmo, sob minha responsabilidade, que conferi o livro e que o termo está "
             "cancelado nele.")
URL = "/administrativo/correcoes-de-oficio"
TIPO = "RC_TERMO_CANCELADO"
INVERSO = "RC_TERMO_CANCELADO_DESFEITO"
DADOS = {"folha": "12", "acervo_transcrito": {"livro": "A-9", "texto": "ação"}}


def _pessoas(db) -> dict:
    ids = {
        "mario": db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN"),
        "carla": db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER"),
    }
    return {nome: db.get_user(uid) for nome, uid in ids.items()}


def _assento(db, termo: int, *, origem: str = "IMPORTACAO", situacao: str = "ATIVO",
             especie: str = "NASCIMENTO", sha: str | None = "a" * 64,
             dados: str | None = None) -> int:
    with db.transaction() as con:
        bd = banco(con)
        aid = int(bd.escrever(
            """INSERT INTO rc_assentos (serie, especie, numero, matricula, nome, data_ato,
                   data_fato, teor, situacao, origem, origem_chave, livro_volume,
                   digi_sha256, dados_json, criado_em)
               VALUES ('RC_A', %s, %s, %s, 'FULANO EXEMPLO', '2005-03-15', '2005-03-01',
                   'Termo de exemplo.', %s, %s, %s, 'A-9', %s, %s, %s) RETURNING id""",
            (especie, termo, f"MATRICULA-{termo}", situacao, origem, f"teste:{termo}", sha,
             json.dumps(DADOS, ensure_ascii=False) if dados is None else dados,
             AGORA))[0]["id"])
        bd.escrever("INSERT INTO rc_pessoas (assento_id, papel, nome, criado_em) "
                    "VALUES (%s, 'REGISTRADO', 'FULANO EXEMPLO', %s)", (aid, AGORA))
    return aid


def _um(db, sql: str, args=()) -> dict | None:
    with db.connect() as con:
        return banco(con).um(sql, args)


def _ler(db, sql: str, args=()) -> list[dict]:
    with db.connect() as con:
        return banco(con).ler(sql, args)


def _linha(db, aid: int) -> dict:
    return dict(_um(db, "SELECT * FROM rc_assentos WHERE id = %s", (aid,)))


def _foto(db) -> str:
    return json.dumps([_ler(db, f"SELECT * FROM {t} ORDER BY id")
                       for t in ("rc_assentos", "rc_atos", "rc_pessoas")],
                      default=str, sort_keys=True)


def _escrever(db, sql: str, args=()) -> None:
    with db.transaction() as con:
        banco(con).escrever(sql, args)


def _propor(db, quem: dict, tipo: str, **parametros) -> dict:
    with db.transaction() as con:
        return CDO.propor(con, tipo=tipo, parametros=parametros, motivo=MOTIVO,
                          quem=quem, agora=AGORA)


def _aprovar(db, quem: dict, correcao_id: int) -> dict:
    with db.transaction() as con:
        return CDO.aprovar(con, correcao_id, aprovador=quem, afirmo=True,
                           afirmacao=AFIRMACAO, agora=AGORA)


def _cancelar(db, p: dict, aid: int, vale: int | None = None) -> dict:
    feita = _propor(db, p["carla"], TIPO, assento_id=aid, assento_que_vale=vale)
    assert feita["ok"], feita["recusas"]
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["ok"], r
    return feita


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe o csrf_token"
    return achado.group(1)


# --------------------------------------------------- a correção pela fila


def test_o_termo_fica_cancelado_e_so_a_situacao_muda(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid, vale = _assento(db, 101), _assento(db, 102)
    antes, era, era_vale = _foto(db), _linha(db, aid), _linha(db, vale)
    feita = _propor(db, p["carla"], TIPO, assento_id=aid, assento_que_vale=vale)
    assert feita["ok"], feita["recusas"]
    assert _foto(db) == antes, "propor mexeu no Registro Civil"
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["ok"] and r["situacao"] == CDO.APROVADA_EXECUTADA, r
    agora = _linha(db, aid)
    assert agora["situacao"] == "CANCELADO"
    dados = json.loads(agora["dados_json"])
    assert dados["cancelado_em"] == AGORA
    assert dados["cancelado_correcao"] == feita["id"]
    assert dados["mantido_assento_id"] == vale
    assert f"nº {feita['id']}" in dados["cancelado_motivo"]
    assert MOTIVO in dados["cancelado_motivo"]
    # nada do que estava nos dados se perdeu, e nenhuma outra coluna mudou
    assert {k: v for k, v in dados.items() if k in DADOS} == DADOS
    assert {k: v for k, v in agora.items() if k not in ("situacao", "dados_json")} == \
        {k: v for k, v in era.items() if k not in ("situacao", "dados_json")}
    assert _linha(db, vale) == era_vale
    assert _um(db, "SELECT count(*) AS n FROM rc_atos")["n"] == 0
    assert _um(db, "SELECT count(*) AS n FROM rc_pessoas")["n"] == 2
    [auditada] = _ler(db, "SELECT * FROM audit_logs WHERE action = %s", (CDO.ACAO_EXECUTADA,))
    assert (auditada["entity_type"], int(auditada["entity_id"])) == ("rc_assentos", aid)
    detalhe = json.loads(auditada["details"])
    assert detalhe["antes"]["situacao"] == "ATIVO"
    assert detalhe["depois"]["situacao"] == "CANCELADO"
    # a proposta e a auditoria não copiam dado de pessoa
    linha = _um(db, "SELECT * FROM correcoes_de_oficio WHERE id = %s", (feita["id"],))
    assert (linha["atribuicao"], linha["alvo_tabela"]) == ("RCPN", "rc_assentos")
    assert "FULANO" not in json.dumps(dict(linha), default=str) + auditada["details"]


def test_sem_assento_no_lugar_a_chave_nao_aparece(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    _cancelar(db, p, aid)
    assert "mantido_assento_id" not in json.loads(_linha(db, aid)["dados_json"])


def test_o_cancelado_sai_da_carga_da_crc(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    with db.connect() as con:
        assert aid in [int(x["id"]) for x in _pendentes(con)]
    _cancelar(db, p, aid)
    with db.connect() as con:
        assert aid not in [int(x["id"]) for x in _pendentes(con)]


def _pendentes(con) -> list[dict]:
    return CRC.pendentes_de_carga(con)


# ------------------------------------------------------- a pré-condição


@pytest.mark.parametrize("como, frase", [
    ({"origem": "MANUAL"}, "não é do acervo"),
    ({"situacao": "CANCELADO"}, "está CANCELADO"),
])
def test_so_termo_do_acervo_e_ativo(cg_casa, como, frase):
    db = cg_casa["db"]
    p = _pessoas(db)
    r = _propor(db, p["carla"], TIPO, assento_id=_assento(db, 101, **como))
    assert not r["ok"] and any(frase in x for x in r["recusas"]), r


@pytest.mark.parametrize("tipo, selo, frase", [
    ("AVERBACAO", None, "ato além do registro"),
    ("REGISTRO", "SELOEXEMPLO", "selo, protocolo ou custas"),
])
def test_o_termo_com_ato_nao_passa(cg_casa, tipo, selo, frase):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    _escrever(db, "INSERT INTO rc_atos (assento_id, tipo, selo, data_ato, criado_em) "
                  "VALUES (%s, %s, %s, '2005-03-15', %s)", (aid, tipo, selo, AGORA))
    r = _propor(db, p["carla"], TIPO, assento_id=aid)
    assert not r["ok"] and any(frase in x for x in r["recusas"]), r


def test_o_termo_ja_enviado_a_crc_nao_passa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    with db.transaction() as con:
        bd = banco(con)
        lote = bd.escrever("INSERT INTO rc_crc_lotes (canal, quantos, enviado_em) "
                           "VALUES ('MANUAL', 1, %s) RETURNING id", (AGORA,))[0]["id"]
        bd.escrever("INSERT INTO rc_crc_lote_assentos (lote_id, assento_id) VALUES (%s, %s)",
                    (lote, aid))
    r = _propor(db, p["carla"], TIPO, assento_id=aid)
    assert not r["ok"] and any("envio à CRC" in x for x in r["recusas"]), r


def test_os_vinculos_da_lista_existem_no_esquema(cg_casa):
    """Tabela ou coluna que mudasse de nome deixaria a trava calada."""
    with cg_casa["db"].connect() as con:
        bd = banco(con)
        for tabela, coluna, _frase in CDO.VINCULOS_DO_ASSENTO:
            assert bd.tem_tabela(tabela), tabela
            assert bd.tem_coluna(tabela, coluna), f"{tabela}.{coluna}"


def test_todo_vinculo_com_o_assento_esta_na_lista(cg_casa):
    """Chave estrangeira nova para `rc_assentos` tem de entrar na trava."""
    sabidas = {(t, c) for t, c, _f in CDO.VINCULOS_DO_ASSENTO}
    proprias = {("rc_pessoas", "assento_id"), ("rc_atos", "assento_id")}
    achadas = {(r["tabela"], r["coluna"]) for r in _ler(
        cg_casa["db"],
        """SELECT c.conrelid::regclass::text AS tabela, a.attname AS coluna
             FROM pg_constraint c
             JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
            WHERE c.contype = 'f' AND c.confrelid = 'rc_assentos'::regclass""")}
    assert {(t.split(".")[-1], c) for t, c in achadas} - proprias <= sabidas


@pytest.mark.parametrize("como, frase", [
    ({"situacao": "CANCELADO"}, "que ficaria no lugar"),
    ({"especie": "OBITO"}, "é OBITO"),
])
def test_o_que_ficou_no_lugar_tem_de_valer(cg_casa, como, frase):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid, vale = _assento(db, 101), _assento(db, 102, **como)
    r = _propor(db, p["carla"], TIPO, assento_id=aid, assento_que_vale=vale)
    assert not r["ok"] and any(frase in x for x in r["recusas"]), r


def test_o_pedido_errado_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    assert not _propor(db, p["carla"], TIPO, assento_id="")["ok"]
    assert not _propor(db, p["carla"], TIPO, assento_id="101a")["ok"]
    assert not _propor(db, p["carla"], TIPO, assento_id=aid, assento_que_vale=aid)["ok"]
    assert not _propor(db, p["carla"], TIPO, assento_id=999999)["ok"]
    assert not _propor(db, p["carla"], TIPO, assento_id=aid, assento_que_vale="x1")["ok"]


def test_sem_imagem_avisa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    r = _propor(db, p["carla"], TIPO, assento_id=_assento(db, 101, sha=None))
    assert r["ok"] and any("não tem imagem" in a for a in r["avisos"])


# ------------------------------------------------- entre propor e aprovar


def test_o_que_mudou_no_meio_impede_a_execucao(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    feita = _propor(db, p["carla"], TIPO, assento_id=aid)
    _escrever(db, "UPDATE rc_assentos SET dados_json = %s WHERE id = %s",
              (json.dumps({"folha": "13"}), aid))
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["situacao"] == CDO.FALHOU and "mudou" in r["falha"], r
    assert _linha(db, aid)["situacao"] == "ATIVO"


def test_dados_ilegiveis_nao_se_sobrescrevem(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101, dados="[1, 2]")
    feita = _propor(db, p["carla"], TIPO, assento_id=aid)
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["situacao"] == CDO.FALHOU and "não se leem" in r["falha"], r
    assert _linha(db, aid)["dados_json"] == "[1, 2]"


def test_so_o_oficial_aprova(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, 101)
    feita = _propor(db, p["carla"], TIPO, assento_id=aid)
    assert not _aprovar(db, p["carla"], feita["id"])["ok"]
    assert _linha(db, aid)["situacao"] == "ATIVO"


# ------------------------------------------------------- o caminho de volta


def test_a_volta_deixa_como_era(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid, vale = _assento(db, 101), _assento(db, 102)
    era = _linha(db, aid)
    _cancelar(db, p, aid, vale)
    volta = _propor(db, p["carla"], INVERSO, assento_id=aid)
    assert volta["ok"], volta["recusas"]
    assert _aprovar(db, p["mario"], volta["id"])["ok"]
    agora = _linha(db, aid)
    assert agora["situacao"] == "ATIVO"
    assert json.loads(agora["dados_json"]) == json.loads(era["dados_json"])


def test_a_volta_nao_alcanca_o_cancelado_por_outro_caminho(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    for aid in (_assento(db, 101, situacao="CANCELADO"), _assento(db, 102)):
        r = _propor(db, p["carla"], INVERSO, assento_id=aid)
        assert not r["ok"] and any("não foi cancelado por esta fila" in x
                                   for x in r["recusas"]), r


# --------------------------------------------------------------- a tela


def test_pela_tela_do_comeco_ao_fim(cg_casa):
    from conftest import cg_login
    db = cg_casa["db"]
    _pessoas(db)
    aid, vale = _assento(db, 101), _assento(db, 102)
    carla = cg_casa["app"].test_client()
    cg_login(carla, "carla", SENHA)
    tela = carla.get(f"{URL}/nova?tipo={TIPO}").get_data(as_text=True)
    assert "assento_id" in tela and "assento_que_vale" in tela
    r = carla.post(f"{URL}/propor", data={
        "csrf_token": _token(tela), "tipo": TIPO, "assento_id": str(aid),
        "assento_que_vale": str(vale), "motivo": MOTIVO, "acao": "propor"})
    assert r.status_code == 302, r.get_data(as_text=True)[:500]
    correcao_id = int(r.headers["Location"].rstrip("/").rsplit("/", 1)[1])
    mario = cg_casa["app"].test_client()
    cg_login(mario, "mario", SENHA)
    ficha = mario.get(f"{URL}/{correcao_id}").get_data(as_text=True)
    assert "Registro Civil" in ficha and f'href="/rcpn/{aid}"' in ficha
    assert mario.get(f"{URL}?atribuicao=RCPN").status_code == 200
    r = mario.post(f"{URL}/{correcao_id}/aprovar",
                   data={"csrf_token": _token(ficha), "afirmo": "1", "afirmacao": AFIRMACAO})
    assert r.status_code == 302
    assert _linha(db, aid)["situacao"] == "CANCELADO"
    do_assento = mario.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert "Este termo está cancelado no livro" in do_assento
    assert f'href="/rcpn/{vale}"' in do_assento
