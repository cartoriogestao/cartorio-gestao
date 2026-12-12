"""O DADO DE TRANSCRIÇÃO DO ASSENTO DO ACERVO, PELA FILA (01/12/2026).

A correção que se fazia por script direto no banco passa a ser proposta (a
conta de robô alcança só isso), aprovada pelo oficial e executada pelo
servidor, pela MESMA função da tela de corrigir.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import correcoes_de_oficio as CDO  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-12-01T15:00:00"
MOTIVO = "A transcrição trocou uma letra; conferido com a imagem do livro."
AFIRMACAO = ("Afirmo, sob minha responsabilidade, que conferi o livro de papel e que o dado "
             "certo é o que está nele.")
TIPO = "RC_DADOS_DO_ASSENTO"


def _pessoas(db) -> dict:
    ids = {"mario": db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN"),
           "carla": db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")}
    return {n: db.get_user(i) for n, i in ids.items()}


def _assento(db, *, origem="IMPORTACAO", situacao="ATIVO", matricula=None,
             especie="NASCIMENTO", teor="Termo de exemplo.", sha="a" * 64) -> dict:
    with db.transaction() as con:
        bd = banco(con)
        aid = int(bd.escrever(
            """INSERT INTO rc_assentos (serie, especie, numero, matricula, nome, data_ato,
                   data_fato, teor, situacao, origem, origem_chave, livro_volume, dados_json,
                   criado_em, digi_sha256)
               VALUES ('RC_A', %s, 10, %s, 'FULANO EXENPLO', '2005-03-15', '2005-03-01',
                   %s, %s, %s, %s, 'A-9', %s, %s, %s) RETURNING id""",
            (especie, matricula, teor, situacao, origem, f"teste:{uuid.uuid4()}",
             json.dumps({"folha": "12", "x": "ação"}), AGORA, sha))[0]["id"])
        ids = {}
        for papel, nome in (("REGISTRADO", "FULANO EXENPLO"), ("MAE", "MARIA EXENPLO"),
                            ("TESTEMUNHA", "JOSE UM"), ("TESTEMUNHA", "PEDRO DOIZ")):
            ids[nome] = int(bd.escrever(
                "INSERT INTO rc_pessoas (assento_id, papel, nome, criado_em) "
                "VALUES (%s, %s, %s, %s) RETURNING id", (aid, papel, nome, AGORA))[0]["id"])
    return {"id": aid, **ids}


def _matricula(folha: int) -> str:
    """Uma matrícula inventada, com o dígito certo: livro A-9, termo 10."""
    import rc_matricula as RM
    base = "000001" + "01" + "55" + "2005" + "1" + "00009" + f"{folha:03d}" + "0000010"
    return base + RM.digito_verificador(base)


def _linha(db, sql, args=()):
    with db.connect() as con:
        return banco(con).um(sql, args)


def _foto(db) -> str:
    with db.connect() as con:
        return json.dumps([banco(con).ler(f"SELECT * FROM {t} ORDER BY id")
                           for t in ("rc_assentos", "rc_atos", "rc_pessoas")],
                          default=str, sort_keys=True)


def _propor(db, quem, **parametros):
    with db.transaction() as con:
        return CDO.propor(con, tipo=TIPO, parametros=parametros, motivo=MOTIVO, quem=quem,
                          agora=AGORA)


def _aprovar(db, quem, numero):
    with db.transaction() as con:
        return CDO.aprovar(con, numero, aprovador=quem, afirmo=True, afirmacao=AFIRMACAO,
                           agora=AGORA)


def test_propor_nao_muda_o_assento_e_a_aprovacao_corrige_so_o_aprovado(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    antes = _foto(db)
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"nome": "FULANO EXEMPLO"})
    assert r["ok"], r["recusas"]
    assert _foto(db) == antes
    linha = r["linhas"][0]
    assert (linha["id"], linha["antes"], linha["depois"]) == (
        a["id"], {"nome": "FULANO EXENPLO"}, {"nome": "FULANO EXEMPLO"})
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    x = _linha(db, "SELECT * FROM rc_assentos WHERE id=%s", (a["id"],))
    assert (x["nome"], x["teor"], x["situacao"]) == ("FULANO EXEMPLO", "Termo de exemplo.", "ATIVO")
    assert json.loads(x["dados_json"]) == {"folha": "12", "x": "ação"}
    # o titular acompanha o assento; as outras pessoas ficam
    assert _linha(db, "SELECT nome FROM rc_pessoas WHERE id=%s",
                  (a["FULANO EXENPLO"],))["nome"] == "FULANO EXEMPLO"
    assert _linha(db, "SELECT nome FROM rc_pessoas WHERE id=%s",
                  (a["MARIA EXENPLO"],))["nome"] == "MARIA EXENPLO"
    aud = _linha(db, "SELECT user_id FROM audit_logs WHERE action=%s AND entity_type='rc_assentos'",
                 (CDO.ACAO_EXECUTADA,))
    assert aud["user_id"] == p["mario"]["id"]


def test_a_segunda_pessoa_do_mesmo_papel_muda_sem_tocar_a_primeira(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], assento_id=a["id"],
                pessoas=[{"pessoa_id": a["PEDRO DOIZ"], "campos": {"nome": "PEDRO DOIS"}}])
    assert r["ok"], r["recusas"]
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    assert _linha(db, "SELECT nome FROM rc_pessoas WHERE id=%s", (a["PEDRO DOIZ"],))["nome"] == "PEDRO DOIS"
    assert _linha(db, "SELECT nome FROM rc_pessoas WHERE id=%s", (a["JOSE UM"],))["nome"] == "JOSE UM"


@pytest.mark.parametrize("pedido,trecho", [
    ({"campos": {"teor": "x"}}, "lista fechada"),
    ({"campos": {"matricula": "1"}}, "lista fechada"),
    ({"campos": {"situacao": "CANCELADO"}}, "lista fechada"),
    ({"selo": "x"}, "lista fechada"),
    ({"campos": {"data_fato": "01/03/2005"}}, "AAAA-MM-DD"),
    ({"campos": {"sexo": "z"}}, "M ou F"),
    # o documento entrou na lista em 10/12/2026 (T061); o endereço continua fora
    ({"pessoas": [{"pessoa_id": 1, "campos": {"endereco": "1"}}]}, "lista fechada"),
    ({"pessoas": [{"pessoa_id": 1, "campos": {"nome": " "}}]}, "valor certo"),
    ({}, "nenhum campo"),
])
def test_a_lista_fechada_e_o_pedido_mal_feito_sao_recusados(cg_casa, pedido, trecho):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], assento_id=a["id"], **pedido)
    assert not r["ok"] and any(trecho in f for f in r["recusas"]), r["recusas"]


def test_so_o_assento_do_acervo_ativo_e_com_a_matricula_livre(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    daqui, cancelado, com_mat = (_assento(db, origem="MANUAL"),
                                 _assento(db, situacao="CANCELADO"),
                                 _assento(db, matricula=_matricula(folha=12)))
    for x, trecho in ((daqui, "não é do acervo"), (cancelado, "CANCELADO")):
        r = _propor(db, p["carla"], assento_id=x["id"], campos={"nome": "OUTRO NOME"})
        assert not r["ok"] and any(trecho in f for f in r["recusas"]), r["recusas"]
    r = _propor(db, p["carla"], assento_id=com_mat["id"], campos={"folha": "13"})
    assert not r["ok"] and any("matrícula" in f for f in r["recusas"])


def test_o_nome_do_titular_vai_pelo_assento_e_a_pessoa_de_outro_assento_nao_entra(cg_casa):
    db = cg_casa["db"]
    p, a, b = _pessoas(db), _assento(db), _assento(db)
    r = _propor(db, p["carla"], assento_id=a["id"],
                pessoas=[{"pessoa_id": a["FULANO EXENPLO"], "campos": {"nome": "X Y"}}])
    assert not r["ok"] and any("titular" in f for f in r["recusas"])
    r = _propor(db, p["carla"], assento_id=a["id"],
                pessoas=[{"pessoa_id": b["MARIA EXENPLO"], "campos": {"nome": "X Y"}}])
    assert not r["ok"] and any("não é do assento" in f for f in r["recusas"])


def test_o_que_mudou_entre_a_proposta_e_a_aprovacao_nao_executa(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"nome": "FULANO EXEMPLO"})
    with db.transaction() as con:
        banco(con).escrever("UPDATE rc_pessoas SET nome='OUTRA' WHERE id=%s", (a["MARIA EXENPLO"],))
    antes = _foto(db)
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["situacao"] == CDO.FALHOU and "mudou" in feito["falha"]
    assert _foto(db) == antes


def test_a_folha_sem_matricula_se_corrige_e_o_resto_dos_dados_fica(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"folha": "13"})
    assert r["ok"], r["recusas"]
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    dados = json.loads(_linha(db, "SELECT dados_json FROM rc_assentos WHERE id=%s",
                              (a["id"],))["dados_json"])
    assert dados["x"] == "ação" and str(dados["folha"]) == "13"


def test_o_robo_propoe_e_nao_aprova(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    robo = dict(p["carla"], eh_robo=1)
    r = _propor(db, robo, assento_id=a["id"], campos={"nome": "FULANO EXEMPLO"})
    assert r["ok"], r["recusas"]
    x = _aprovar(db, dict(p["mario"], eh_robo=1), r["id"])
    assert not x["ok"] and "robô" in x["recusa"]
    assert _linha(db, "SELECT nome FROM rc_assentos WHERE id=%s", (a["id"],))["nome"] == "FULANO EXENPLO"


def test_com_matricula_a_folha_so_muda_para_a_que_ela_diz(cg_casa):
    """O caso real: a folha «137v» que é 137, com a matrícula certa."""
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, matricula=_matricula(folha=137))
    for pedido in ({"folha": "138"}, {"livro_volume": "A-8"}, {"livro_volume": "B-9"},
                   {"numero": "11"}):
        r = _propor(db, p["carla"], assento_id=a["id"], campos=pedido)
        assert not r["ok"] and any("matrícula" in f for f in r["recusas"]), pedido
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"folha": "137"})
    assert r["ok"], r["recusas"]
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    x = _linha(db, "SELECT matricula, dados_json FROM rc_assentos WHERE id=%s", (a["id"],))
    assert x["matricula"] == _matricula(folha=137)
    assert str(json.loads(x["dados_json"])["folha"]) == "137"


def test_matricula_com_digito_errado_nao_serve_de_regua(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    m = _matricula(folha=137)
    a = _assento(db, matricula=m[:-2] + f"{(int(m[-2:]) + 1) % 100:02d}")
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"folha": "137"})
    assert not r["ok"] and any("não confere" in f for f in r["recusas"])


@pytest.mark.parametrize("no_termo", ["fulano  exenplo", "FULANO\nEXENPLO"])
def test_o_nome_que_esta_no_termo_vai_para_a_tela(cg_casa, no_termo):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, teor=f"Compareceu o pai e disse que nasceu {no_termo}, ...")
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"nome": "FULANO EXEMPLO"})
    assert not r["ok"] and any("pela tela" in f for f in r["recusas"])


def test_o_nome_de_pessoa_que_esta_no_termo_tambem(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, teor="Filho de María Exenplo, brasileira.")
    r = _propor(db, p["carla"], assento_id=a["id"],
                pessoas=[{"pessoa_id": a["MARIA EXENPLO"], "campos": {"nome": "MARIA EXEMPLO"}}])
    assert not r["ok"] and any("pela tela" in f for f in r["recusas"])


def test_sem_imagem_a_proposta_diz_onde_conferiu(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, sha=None)
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"nome": "FULANO EXEMPLO"})
    assert not r["ok"] and any("imagem" in f for f in r["recusas"])
    r = _propor(db, p["carla"], assento_id=a["id"], campos={"nome": "FULANO EXEMPLO"},
                livro_conferido="livro A-9, folha 12, termo 10")
    assert r["ok"], r["recusas"]
    assert any("livro A-9, folha 12" in f for f in r["avisos"])
    assert _aprovar(db, p["mario"], r["id"])["ok"]
