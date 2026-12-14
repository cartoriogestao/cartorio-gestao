"""A FILA DE CORREÇÕES DE OFÍCIO, NO REGISTRO CIVIL — T061 (10/12/2026).

1. `RC_DADOS_DO_ASSENTO` passa a corrigir a cor ou raça do assento e o
   documento da pessoa: o que a tela «Editar informações» estragou (a cor do
   acervo apagada, o «CPF» sem número) volta por aqui.
2. `RC_NATUREZA_DA_AVERBACAO`, tipo novo: a natureza da averbação do acervo.
   É ela que diz à certidão o que não se transcreve.

Proposta, recusa, aprovação, o «antes» que mudou (FALHOU) e a auditoria.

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
AGORA = "2026-12-10T15:00:00"
MOTIVO = "A tela de corrigir apagou o dado; conferido com a imagem do livro."
AFIRMACAO = ("Afirmo, sob minha responsabilidade, que conferi o livro de papel e que o dado "
             "certo é o que está nele.")
DADOS = "RC_DADOS_DO_ASSENTO"
NATUREZA = "RC_NATUREZA_DA_AVERBACAO"
CPF_FICTICIO = "000.000.001-91"
CPF_QUE_NAO_FECHA = "000.000.001-00"


def _pessoas(db) -> dict:
    ids = {"mario": db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN"),
           "ana": db.create_user("ana", "ANA EXEMPLO", SENHA, "MANAGER"),
           "carla": db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")}
    return {n: db.get_user(i) for n, i in ids.items()}


def _assento(db, *, origem="IMPORTACAO", situacao="ATIVO", especie="NASCIMENTO",
             cor=None, eoficio=None) -> dict:
    dados = {"folha": "12"}
    if eoficio:
        dados["strRacaCor"] = eoficio
    with db.transaction() as con:
        bd = banco(con)
        aid = int(bd.escrever(
            """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato, data_fato,
                   teor, situacao, origem, origem_chave, livro_volume, dados_json,
                   criado_em, digi_sha256, cor_raca)
               VALUES ('RC_A', %s, 10, 'FULANO EXEMPLO', '2005-03-15', '2005-03-01',
                   'Termo de exemplo.', %s, %s, %s, 'A-9', %s, %s, %s, %s) RETURNING id""",
            (especie, situacao, origem, f"teste:{uuid.uuid4()}", json.dumps(dados), AGORA,
             "a" * 64, cor))[0]["id"])
        ids = {"assento": aid}
        for chave, papel, nome, tipo, numero in (
                ("titular", "REGISTRADO", "FULANO EXEMPLO", None, None),
                ("mae", "MAE", "BEATRIZ EXEMPLO", "CPF", None),          # o estrago da tela
                ("pai", "PAI", "MARIO EXEMPLO", "RG", "MA-0000")):
            ids[chave] = int(bd.escrever(
                "INSERT INTO rc_pessoas (assento_id, papel, nome, documento_tipo, "
                "documento_numero, criado_em) VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
                (aid, papel, nome, tipo, numero, AGORA))[0]["id"])
    return ids


def _averbacao(db, assento_id: int, *, origem="ACERVO", natureza=None, tipo="AVERBACAO") -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO rc_atos (assento_id, tipo, natureza, data_ato, teor, origem,
                   criado_em) VALUES (%s, %s, %s, '2010-05-02', %s, %s, %s) RETURNING id""",
            (assento_id, tipo, natureza, "Averbação de exemplo à margem do termo.", origem,
             AGORA))[0]["id"])


def _um(db, sql, args=()):
    with db.connect() as con:
        return banco(con).um(sql, args)


def _foto(db) -> str:
    with db.connect() as con:
        return json.dumps([banco(con).ler(f"SELECT * FROM {t} ORDER BY id")
                           for t in ("rc_assentos", "rc_atos", "rc_pessoas")],
                          default=str, sort_keys=True)


def _propor(db, quem, tipo, **parametros):
    with db.transaction() as con:
        return CDO.propor(con, tipo=tipo, parametros=parametros, motivo=MOTIVO, quem=quem,
                          agora=AGORA)


def _aprovar(db, quem, numero):
    with db.transaction() as con:
        return CDO.aprovar(con, numero, aprovador=quem, afirmo=True, afirmacao=AFIRMACAO,
                           agora=AGORA)


def _auditoria(db, entidade: str, eid: int) -> list[dict]:
    with db.connect() as con:
        return [json.loads(x["details"]) for x in banco(con).ler(
            "SELECT details FROM audit_logs WHERE action = %s AND entity_type = %s "
            "AND entity_id = %s ORDER BY id", (CDO.ACAO_EXECUTADA, entidade, eid))]


def test_o_catalogo_tem_o_tipo_novo_e_os_campos_novos():
    assert NATUREZA in CDO.CATALOGO and CDO.CATALOGO[NATUREZA].atribuicao == "RCPN"
    assert "cor_raca" in dict(CDO.CAMPOS_DO_ASSENTO)
    assert {"documento_tipo", "documento_numero"} <= set(CDO.CAMPOS_DA_PESSOA_DO_ASSENTO)
    # a tela da fila monta o formulário do tipo pelo catálogo, sem mais nada
    tipo = next(t for t in CDO.tipos_disponiveis() if t["chave"] == NATUREZA)
    assert [c["nome"] if isinstance(c, dict) else c[0] for c in tipo["campos"]] == [
        "ato_id", "natureza"]


def test_as_origens_do_acervo_do_ato_sao_as_do_gestor():
    import gestor_conferencia
    assert set(CDO.ORIGENS_DO_ACERVO_DO_ATO) == set(gestor_conferencia.ORIGENS_DO_ACERVO)


# ------------------------------------------------------------ a cor ou raça

def test_a_cor_apagada_volta_como_estava_no_acervo(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, cor=None, eoficio="morena")
    antes = _foto(db)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"], campos={"cor_raca": "morena"})
    assert r["ok"], r["recusas"]
    assert any("como estava no acervo" in f and "morena" in f for f in r["avisos"])
    assert _foto(db) == antes                       # propor não muda nada
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    assert _um(db, "SELECT cor_raca FROM rc_assentos WHERE id=%s",
               (a["assento"],))["cor_raca"] == "morena"
    [aud] = _auditoria(db, "rc_assentos", a["assento"])
    assert (aud["antes"], aud["depois"]) == ({"cor_raca": None}, {"cor_raca": "morena"})


def test_a_cor_da_lista_entra_pela_chave(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, cor="branca")
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"], campos={"cor_raca": "Indígena"})
    assert r["ok"], r["recusas"]
    assert r["linhas"][0]["depois"] == {"cor_raca": "INDIGENA"}
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    assert _um(db, "SELECT cor_raca FROM rc_assentos WHERE id=%s",
               (a["assento"],))["cor_raca"] == "INDIGENA"


@pytest.mark.parametrize("especie,cor,pedido,trecho", [
    ("NASCIMENTO", "branca", "morena", "Fora dela só se devolve"),   # não troca cor gravada
    ("CASAMENTO", None, "PARDA", "não tem cor"),
])
def test_a_cor_recusada(cg_casa, especie, cor, pedido, trecho):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, especie=especie, cor=cor)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"], campos={"cor_raca": pedido})
    assert not r["ok"] and any(trecho in f for f in r["recusas"]), r["recusas"]


def test_a_cor_que_mudou_depois_da_proposta_falha(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, cor=None)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"], campos={"cor_raca": "PARDA"})
    assert r["ok"], r["recusas"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE rc_assentos SET cor_raca='PRETA' WHERE id=%s",
                            (a["assento"],))
    antes = _foto(db)
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["situacao"] == CDO.FALHOU and "mudou" in feito["falha"]
    assert _foto(db) == antes
    assert _auditoria(db, "rc_assentos", a["assento"]) == []


# ------------------------------------------------------------ o documento da pessoa

def test_o_cpf_sem_numero_se_limpa(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["ana"], DADOS, assento_id=a["assento"],
                pessoas=[{"pessoa_id": a["mae"], "campos": {"documento_tipo": ""}}])
    assert r["ok"], r["recusas"]
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    mae = _um(db, "SELECT documento_tipo, documento_numero, nome FROM rc_pessoas WHERE id=%s",
              (a["mae"],))
    assert (mae["documento_tipo"], mae["documento_numero"], mae["nome"]) == (
        None, None, "BEATRIZ EXEMPLO")
    pai = _um(db, "SELECT documento_tipo, documento_numero FROM rc_pessoas WHERE id=%s",
              (a["pai"],))
    assert (pai["documento_tipo"], pai["documento_numero"]) == ("RG", "MA-0000")
    [aud] = _auditoria(db, "rc_pessoas", a["mae"])
    assert (aud["antes"], aud["depois"]) == ({"documento_tipo": "CPF"}, {"documento_tipo": ""})


def test_o_numero_vai_com_o_tipo_e_vai_mascarado_na_auditoria(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"],
                pessoas=[{"pessoa_id": a["mae"], "campos": {"documento_numero": CPF_FICTICIO}}])
    assert r["ok"], r["recusas"]
    # o CPF das outras pessoas não vai na proposta: só a impressão
    with db.connect() as con:
        guardado = banco(con).valor("SELECT antes_json FROM correcoes_de_oficio WHERE id=%s",
                                    (r["id"],))
    assert "MA-0000" not in guardado
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    mae = _um(db, "SELECT documento_tipo, documento_numero FROM rc_pessoas WHERE id=%s",
              (a["mae"],))
    assert (mae["documento_tipo"], mae["documento_numero"]) == ("CPF", CPF_FICTICIO)
    [aud] = _auditoria(db, "rc_pessoas", a["mae"])
    assert aud["antes"] == {"documento_numero": None}
    assert aud["depois"]["documento_numero"] and \
        "00000000191" not in "".join(c for c in aud["depois"]["documento_numero"] if c.isdigit())


@pytest.mark.parametrize("quem,campos,trecho", [
    ("pai", {"documento_tipo": ""}, "não se limpa"),
    ("titular", {"documento_tipo": "CPF"}, "sem número, o tipo não se grava"),
    ("titular", {"documento_numero": "MA-0002"}, "Escolha o tipo do documento"),
    ("mae", {"documento_numero": CPF_QUE_NAO_FECHA}, "não fecha o dígito"),
    ("titular", {"documento_tipo": "CPF", "documento_numero": CPF_QUE_NAO_FECHA},
     "não fecha o dígito"),
    ("pai", {"documento_tipo": "TITULO"}, "o tipo de documento é um de"),
])
def test_a_regra_do_documento(cg_casa, quem, campos, trecho):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"],
                pessoas=[{"pessoa_id": a[quem], "campos": campos}])
    assert not r["ok"] and any(trecho in f for f in r["recusas"]), r["recusas"]


def test_o_cpf_valido_sem_tipo_leva_o_tipo_cpf(cg_casa):
    """Decisão do titular, 10/12/2026: o número sem tipo que é CPF válido grava «CPF»."""
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"],
                pessoas=[{"pessoa_id": a["titular"], "campos": {"documento_numero": CPF_FICTICIO}}])
    assert r["ok"], r["recusas"]
    assert r["linhas"][0]["depois"] == {"documento_numero": CPF_FICTICIO, "documento_tipo": "CPF"}
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    t = _um(db, "SELECT documento_tipo, documento_numero FROM rc_pessoas WHERE id=%s",
            (a["titular"],))
    assert (t["documento_tipo"], t["documento_numero"]) == ("CPF", CPF_FICTICIO)


def test_o_documento_que_mudou_depois_da_proposta_falha(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"],
                pessoas=[{"pessoa_id": a["mae"], "campos": {"documento_tipo": ""}}])
    assert r["ok"], r["recusas"]
    # outra pessoa — de quem a proposta só guardou a impressão — muda o documento
    with db.transaction() as con:
        banco(con).escrever("UPDATE rc_pessoas SET documento_numero='MA-0001' WHERE id=%s",
                            (a["pai"],))
    antes = _foto(db)
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["situacao"] == CDO.FALHOU and "mudou" in feito["falha"]
    assert _foto(db) == antes


def test_so_o_admin_aprova(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db, cor=None)
    r = _propor(db, p["carla"], DADOS, assento_id=a["assento"], campos={"cor_raca": "PARDA"})
    x = _aprovar(db, p["ana"], r["id"])
    assert not x["ok"]
    assert _um(db, "SELECT cor_raca FROM rc_assentos WHERE id=%s",
               (a["assento"],))["cor_raca"] is None


# ------------------------------------------------------------ a natureza da averbação

@pytest.mark.parametrize("quem", ["mario", "ana", "carla", "robo"])
def test_a_natureza_se_propoe_e_o_admin_aprova(cg_casa, quem):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    ato = _averbacao(db, a["assento"], natureza="alteracao_nome")
    propoe = dict(p["carla"], eh_robo=1) if quem == "robo" else p[quem]
    antes = _foto(db)
    r = _propor(db, propoe, NATUREZA, ato_id=str(ato), natureza="reconhecimento_filiacao")
    assert r["ok"], r["recusas"]
    assert _foto(db) == antes
    # o destino sigiloso avisa que o breve relato deixa de transcrever
    assert any("deixa de transcrever" in f and "8.560/1992" in f for f in r["avisos"])
    linha = r["linhas"][0]
    assert (linha["tabela"], linha["id"], linha["antes"], linha["depois"]) == (
        "rc_atos", ato, {"natureza": "alteracao_nome"}, {"natureza": "reconhecimento_filiacao"})
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["ok"], feito
    x = _um(db, "SELECT natureza, teor, data_ato FROM rc_atos WHERE id=%s", (ato,))
    assert (x["natureza"], x["teor"], x["data_ato"]) == (
        "reconhecimento_filiacao", "Averbação de exemplo à margem do termo.", "2010-05-02")
    [aud] = _auditoria(db, "rc_atos", ato)
    assert (aud["antes"], aud["depois"], aud["tipo"]) == (
        {"natureza": "alteracao_nome"}, {"natureza": "reconhecimento_filiacao"}, NATUREZA)


def test_a_averbacao_sem_natureza_ganha_a_certa(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    ato = _averbacao(db, a["assento"], natureza=None, origem="EOFICIO")
    r = _propor(db, p["carla"], NATUREZA, ato_id=ato, natureza="retificacao")
    assert r["ok"], r["recusas"]
    assert not any("deixa de transcrever" in f for f in r["avisos"])
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    assert _um(db, "SELECT natureza FROM rc_atos WHERE id=%s", (ato,))["natureza"] == "retificacao"


def test_a_natureza_recusada(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    a = _assento(db)
    cancelado = _assento(db, situacao="CANCELADO")
    daqui = _averbacao(db, a["assento"], origem="MANUAL")
    anotacao = _averbacao(db, a["assento"], tipo="ANOTACAO")
    do_cancelado = _averbacao(db, cancelado["assento"])
    estranha = _averbacao(db, a["assento"], natureza="palavra_qualquer")
    igual = _averbacao(db, a["assento"], natureza="retificacao")
    for ato, natureza, trecho in (
            (daqui, "retificacao", "não é do acervo"),
            (anotacao, "retificacao", "não averbação"),
            (do_cancelado, "retificacao", "ATIVO"),
            (estranha, "retificacao", "não é da lista"),
            (igual, "retificacao", "já tem a natureza"),
            (igual, "inventada", "A natureza é uma de"),
            (999999, "retificacao", "não existe")):
        r = _propor(db, p["carla"], NATUREZA, ato_id=ato, natureza=natureza)
        assert not r["ok"] and any(trecho in f for f in r["recusas"]), (trecho, r["recusas"])


def test_a_natureza_que_mudou_depois_da_proposta_falha(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    ato = _averbacao(db, a["assento"], natureza="outra")
    r = _propor(db, p["carla"], NATUREZA, ato_id=ato, natureza="reconhecimento_filiacao")
    assert r["ok"], r["recusas"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE rc_atos SET natureza='retificacao' WHERE id=%s", (ato,))
    antes = _foto(db)
    feito = _aprovar(db, p["mario"], r["id"])
    assert feito["situacao"] == CDO.FALHOU and "mudou" in feito["falha"]
    assert _foto(db) == antes
    assert _auditoria(db, "rc_atos", ato) == []


def test_sair_do_sigilo_tambem_avisa_e_o_robo_nao_aprova(cg_casa):
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    ato = _averbacao(db, a["assento"], natureza="reconhecimento_filiacao")
    r = _propor(db, p["carla"], NATUREZA, ato_id=ato, natureza="outra")
    assert r["ok"], r["recusas"]
    assert any("passa a transcrevê-la" in f for f in r["avisos"])
    x = _aprovar(db, dict(p["mario"], eh_robo=1), r["id"])
    assert not x["ok"] and "robô" in x["recusa"]
    assert _um(db, "SELECT natureza FROM rc_atos WHERE id=%s",
               (ato,))["natureza"] == "reconhecimento_filiacao"


def test_a_certidao_em_breve_relato_le_a_natureza_corrigida(cg_casa):
    """O efeito que justifica o tipo: `tem_averbacao_sigilosa` passa a dizer sim."""
    import rc_assento as RC
    db = cg_casa["db"]
    p, a = _pessoas(db), _assento(db)
    ato = _averbacao(db, a["assento"], natureza=None)
    with db.connect() as con:
        assert not RC.tem_averbacao_sigilosa(con, a["assento"])
    r = _propor(db, p["carla"], NATUREZA, ato_id=ato, natureza="reconhecimento_filiacao")
    assert _aprovar(db, p["mario"], r["id"])["ok"]
    with db.connect() as con:
        assert RC.tem_averbacao_sigilosa(con, a["assento"])
