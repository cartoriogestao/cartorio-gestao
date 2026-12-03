"""A CÓPIA REPETIDA E A MATRÍCULA ERRADA DO ACERVO (Registro Civil, 02/12/2026).

A carga do sistema antigo trouxe assentos com o livro trocado ou com um
dígito a mais no termo da matrícula, e alguns duas vezes. Foram à CRC, e o
relatório de faltantes da Central, que conta do menor ao maior termo de cada
livro, abriu brechas de centenas de milhares de termos.

O QUE ESTES TESTES GUARDAM
    - a cópia fica CANCELADO por duplicidade, apontando o que fica, sem ato,
      selo nem custas, e sem tocar em matrícula, teor e imagem;
    - a matrícula errada vira a certa, junto com o livro e o termo que diziam
      o velho, e a antiga fica guardada;
    - só o acervo ATIVO e solto: o envio à CRC é o único vínculo aceito, e
      avisa que o número velho se cancela na Central;
    - a matrícula nova confere, é da mesma serventia, tipo de livro e ano, e
      nenhum outro assento a usa;
    - o que mudou entre a proposta e a aprovação impede a execução.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import correcoes_de_oficio as CDO  # noqa: E402
import rc_matricula as RM  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-12-02T22:00:00"
MOTIVO = "Conferido no livro: o termo é do livro 8, folha 42."
AFIRMACAO = ("Afirmo, sob minha responsabilidade, que conferi o livro de papel e que a "
             "correção pedida é a que o livro diz.")
REPETIDO = "RC_ASSENTO_REPETIDO"
MATRICULA = "RC_MATRICULA_DO_ACERVO"
VOLTA = "RC_TERMO_CANCELADO_DESFEITO"
DADOS = {"folha": "42"}


def _mat(livro: int, folha: int, termo: int, *, ano: str = "1994", tipo: str = "1",
         cns: str = "123456") -> str:
    base = f"{cns}0155{ano}{tipo}{livro:05d}{folha:03d}{termo:07d}"
    return base + RM.digito_verificador(base)


def _pessoas(db) -> dict:
    ids = {
        "mario": db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN"),
        "carla": db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER"),
    }
    return {nome: db.get_user(uid) for nome, uid in ids.items()}


def _assento(db, matricula: str, *, numero="5021", livro="A-1", nome="FULANO EXEMPLO",
             data="1994-03-15", origem="IMPORTACAO", situacao="ATIVO",
             especie="NASCIMENTO", sha: str | None = "a" * 64) -> int:
    with db.transaction() as con:
        bd = banco(con)
        aid = int(bd.escrever(
            """INSERT INTO rc_assentos (serie, especie, numero, matricula, nome, data_ato,
                   data_fato, teor, situacao, origem, origem_chave, livro_volume,
                   digi_sha256, dados_json, criado_em)
               VALUES ('RC_A', %s, %s, %s, %s, %s, '1994-01-11', 'Termo de exemplo.', %s,
                   %s, %s, %s, %s, %s, %s) RETURNING id""",
            (especie, numero, matricula, nome, data, situacao, origem,
             f"teste:{matricula}", livro, sha, json.dumps(DADOS), AGORA))[0]["id"])
        bd.escrever("INSERT INTO rc_pessoas (assento_id, papel, nome, criado_em) "
                    "VALUES (%s, 'REGISTRADO', %s, %s)", (aid, nome, AGORA))
    return aid


def _um(db, sql: str, args=()) -> dict | None:
    with db.connect() as con:
        return banco(con).um(sql, args)


def _ler(db, sql: str, args=()) -> list[dict]:
    with db.connect() as con:
        return banco(con).ler(sql, args)


def _linha(db, aid: int) -> dict:
    return dict(_um(db, "SELECT * FROM rc_assentos WHERE id = %s", (aid,)))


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


def _enviado_a_crc(db, aid: int) -> None:
    with db.transaction() as con:
        bd = banco(con)
        lote = bd.escrever("INSERT INTO rc_crc_lotes (canal, quantos, enviado_em) "
                           "VALUES ('MANUAL', 1, %s) RETURNING id", (AGORA,))[0]["id"]
        bd.escrever("INSERT INTO rc_crc_lote_assentos (lote_id, assento_id) VALUES (%s, %s)",
                    (lote, aid))


# ---------------------------------------------------------- a cópia repetida


def test_a_copia_fica_cancelada_e_o_que_fica_nao_muda(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica = _assento(db, _mat(8, 77, 5021), livro="A-8", nome="Fulano Exemplo")
    sai = _assento(db, _mat(1, 77, 5021), nome="FULANO EXEMPLO")
    _enviado_a_crc(db, sai)
    era_fica, era_sai = _linha(db, fica), _linha(db, sai)
    feita = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai)
    assert feita["ok"], feita["recusas"]
    assert any("Cancelar Número Registro" in a for a in feita["avisos"]), feita["avisos"]
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["ok"] and r["situacao"] == CDO.APROVADA_EXECUTADA, r
    agora = _linha(db, sai)
    assert agora["situacao"] == "CANCELADO"
    dados = json.loads(agora["dados_json"])
    assert dados["mantido_assento_id"] == fica
    assert dados["cancelado_correcao"] == feita["id"]
    assert dados["cancelado_motivo"].startswith("DUPLICIDADE DO ACERVO")
    assert dados["folha"] == "42"
    assert {k: v for k, v in agora.items() if k not in ("situacao", "dados_json")} == \
        {k: v for k, v in era_sai.items() if k not in ("situacao", "dados_json")}
    assert _linha(db, fica) == era_fica
    assert _um(db, "SELECT count(*) AS n FROM rc_atos")["n"] == 0
    linha = _um(db, "SELECT * FROM correcoes_de_oficio WHERE id = %s", (feita["id"],))
    assert "FULANO" not in json.dumps(dict(linha), default=str).upper()


def test_a_copia_volta_pelo_caminho_de_volta(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica = _assento(db, _mat(8, 77, 5021), livro="A-8")
    sai = _assento(db, _mat(1, 77, 5021))
    era = _linha(db, sai)
    feita = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai)
    assert _aprovar(db, p["mario"], feita["id"])["ok"]
    volta = _propor(db, p["carla"], VOLTA, assento_id=sai)
    assert volta["ok"], volta["recusas"]
    assert _aprovar(db, p["mario"], volta["id"])["ok"]
    agora = _linha(db, sai)
    assert agora["situacao"] == "ATIVO"
    assert json.loads(agora["dados_json"]) == json.loads(era["dados_json"])


@pytest.mark.parametrize("como, frase", [
    ({"nome": "BELTRANO EXEMPLO"}, "nome difere"),
    ({"data": "1994-03-16"}, "data do registro difere"),
    ({"especie": "OBITO"}, "é NASCIMENTO, e a cópia é OBITO"),
    ({"origem": "MANUAL"}, "não é do acervo"),
    ({"situacao": "CANCELADO"}, "está CANCELADO"),
])
def test_a_copia_tem_de_ser_o_mesmo_assento_e_do_acervo(cg_casa, como, frase):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica = _assento(db, _mat(8, 77, 5021), livro="A-8")
    sai = _assento(db, _mat(1, 77, 5021), **como)
    r = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai)
    assert not r["ok"] and any(frase in x for x in r["recusas"]), r


def test_a_copia_com_certidao_nao_passa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica = _assento(db, _mat(8, 77, 5021), livro="A-8")
    sai = _assento(db, _mat(1, 77, 5021))
    _escrever(db, "INSERT INTO rc_atos (assento_id, tipo, selo, data_ato, criado_em) "
                  "VALUES (%s, 'REGISTRO', 'SELOEXEMPLO', '1994-03-15', %s)", (sai, AGORA))
    r = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai)
    assert not r["ok"] and any("selo, protocolo ou custas" in x for x in r["recusas"]), r


def test_o_que_fica_tem_de_estar_ativo(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    fica = _assento(db, _mat(8, 77, 5021), livro="A-8", situacao="CANCELADO")
    sai = _assento(db, _mat(1, 77, 5021))
    r = _propor(db, p["carla"], REPETIDO, assento_que_fica=fica, assento_que_sai=sai)
    assert not r["ok"] and any("que fica, está CANCELADO" in x for x in r["recusas"]), r


def test_o_pedido_da_copia_errado_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, _mat(1, 77, 5021))
    assert not _propor(db, p["carla"], REPETIDO, assento_que_fica=aid, assento_que_sai=aid)["ok"]
    assert not _propor(db, p["carla"], REPETIDO, assento_que_fica="", assento_que_sai=aid)["ok"]
    assert not _propor(db, p["carla"], REPETIDO, assento_que_fica=999999,
                       assento_que_sai=aid)["ok"]


# ---------------------------------------------------------- a matrícula errada


def test_a_matricula_vira_a_certa_com_o_livro_e_a_antiga_fica_guardada(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    velha, nova = _mat(1, 77, 5021), _mat(8, 77, 5021)
    aid = _assento(db, velha, livro="A-1", numero="5021")
    _enviado_a_crc(db, aid)
    era = _linha(db, aid)
    feita = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=nova)
    assert feita["ok"], feita["recusas"]
    assert any("Cancelar Número Registro" in a for a in feita["avisos"]), feita["avisos"]
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["ok"] and r["situacao"] == CDO.APROVADA_EXECUTADA, r
    agora = _linha(db, aid)
    assert (agora["matricula"], agora["livro_volume"], str(agora["numero"])) == \
        (nova, "A-8", "5021")
    dados = json.loads(agora["dados_json"])
    assert dados["matricula_corrigida"]["antes"] == velha
    assert dados["matricula_corrigida"]["correcao"] == feita["id"]
    assert dados["matricula_corrigida"]["em"] == AGORA
    assert dados["folha"] == "42"
    fora = ("matricula", "livro_volume", "numero", "dados_json")
    assert {k: v for k, v in agora.items() if k not in fora} == \
        {k: v for k, v in era.items() if k not in fora}
    [auditada] = _ler(db, "SELECT * FROM audit_logs WHERE action = %s", (CDO.ACAO_EXECUTADA,))
    detalhe = json.loads(auditada["details"])
    assert detalhe["antes"]["matricula"] == velha and detalhe["depois"]["matricula"] == nova


def test_o_termo_com_digito_a_mais_corrige_o_numero(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    velha, nova = _mat(12, 33, 52000, ano="2001"), _mat(12, 33, 5200, ano="2001")
    aid = _assento(db, velha, livro=None, numero="52000", data="2001-05-10")
    feita = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=nova)
    assert feita["ok"], feita["recusas"]
    assert _aprovar(db, p["mario"], feita["id"])["ok"]
    agora = _linha(db, aid)
    assert (agora["matricula"], agora["livro_volume"], str(agora["numero"])) == \
        (nova, None, "5200")


def test_o_numero_que_ja_era_o_certo_fica(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    velha, nova = _mat(18, 28, 11190, ano="2009"), _mat(18, 28, 17190, ano="2009")
    aid = _assento(db, velha, livro="A-18", numero="17190", data="2009-09-23")
    feita = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=nova)
    assert _aprovar(db, p["mario"], feita["id"])["ok"]
    agora = _linha(db, aid)
    assert (agora["matricula"], agora["livro_volume"], str(agora["numero"])) == \
        (nova, "A-18", "17190")


@pytest.mark.parametrize("nova, frase", [
    (_mat(8, 77, 5021, cns="654321"), "muda a serventia"),
    (_mat(8, 77, 5021, tipo="4"), "muda o tipo de livro"),
    (_mat(8, 77, 5021, ano="1995"), "não é o do registro"),
    (_mat(8, 77, 5021)[:-2] + "00", "não confere"),
    ("123", "32 dígitos"),
    (_mat(1, 77, 5021), "mesma que o assento já tem"),
])
def test_a_matricula_nova_tem_de_ser_desta_casa_e_conferir(cg_casa, nova, frase):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, _mat(1, 77, 5021))
    r = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=nova)
    assert not r["ok"] and any(frase in x for x in r["recusas"]), r


def test_a_matricula_de_outro_assento_nao_se_repete(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    certo = _assento(db, _mat(8, 77, 5021), livro="A-8")
    aid = _assento(db, _mat(1, 77, 5021))
    r = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=_mat(8, 77, 5021))
    assert not r["ok"] and any(f"assento {certo}" in x and "cópia" in x
                               for x in r["recusas"]), r


@pytest.mark.parametrize("como, frase", [
    ({"origem": "MANUAL"}, "não é do acervo"),
    ({"situacao": "CANCELADO"}, "está CANCELADO"),
])
def test_a_matricula_so_do_acervo_ativo(cg_casa, como, frase):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, _mat(1, 77, 5021), **como)
    r = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=_mat(8, 77, 5021))
    assert not r["ok"] and any(frase in x for x in r["recusas"]), r


def test_a_matricula_com_certidao_nao_passa(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, _mat(1, 77, 5021))
    _escrever(db, "INSERT INTO rc_atos (assento_id, tipo, selo, data_ato, criado_em) "
                  "VALUES (%s, 'AVERBACAO', NULL, '1994-03-15', %s)", (aid, AGORA))
    r = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=_mat(8, 77, 5021))
    assert not r["ok"] and any("ato além do registro" in x for x in r["recusas"]), r


def test_a_matricula_que_mudou_no_meio_impede_a_execucao(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, _mat(1, 77, 5021))
    feita = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=_mat(8, 77, 5021))
    _escrever(db, "UPDATE rc_assentos SET matricula = %s WHERE id = %s",
              (_mat(2, 77, 5021), aid))
    r = _aprovar(db, p["mario"], feita["id"])
    assert r["situacao"] == CDO.FALHOU and "mudou" in r["falha"], r
    assert _linha(db, aid)["matricula"] == _mat(2, 77, 5021)


def test_a_volta_da_matricula_e_o_mesmo_tipo(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    velha, nova = _mat(1, 77, 5021), _mat(8, 77, 5021)
    aid = _assento(db, velha, livro="A-1")
    assert _aprovar(db, p["mario"], _propor(db, p["carla"], MATRICULA, assento_id=aid,
                                            matricula_nova=nova)["id"])["ok"]
    volta = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=velha)
    assert volta["ok"], volta["recusas"]
    assert _aprovar(db, p["mario"], volta["id"])["ok"]
    agora = _linha(db, aid)
    assert (agora["matricula"], agora["livro_volume"]) == (velha, "A-1")


def test_so_o_oficial_aprova_a_matricula(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    aid = _assento(db, _mat(1, 77, 5021))
    feita = _propor(db, p["carla"], MATRICULA, assento_id=aid, matricula_nova=_mat(8, 77, 5021))
    assert not _aprovar(db, p["carla"], feita["id"])["ok"]
    assert _linha(db, aid)["matricula"] == _mat(1, 77, 5021)
