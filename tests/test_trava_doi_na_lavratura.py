"""A escritura com imóvel só lavra com a DOI completa — pedido do titular, 04/12/2026.

O CASO QUE A PEDIU: uma escritura de inventário, partilha e cessão onerosa foi ao livro
com a DOI incompleta — faltava a operação de cada imóvel e o lado de duas partes (o
autor da herança, qualificado como falecido, e uma cessionária no feminino) — e a régua
da ficha marcava a DOI como «feita». A ficha conferia três campos; a tela da DOI conferia
a declaração inteira. Agora as duas e a trava da lavratura leem o mesmo detector,
`notas_doi.faltas_da_doi`.

Tudo aqui é fictício: nomes de exemplo, CPF de teste, matrícula e valores inventados
(o repositório é público).
"""
from __future__ import annotations

import re
import sqlite3
import sys
import secrets
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import notas_doi as NDOI  # noqa: E402
import notas_fases as NF  # noqa: E402

SENHA = secrets.token_urlsafe(18) + "Aa1!"
from cpf_cnpj import cpf_valido  # noqa: E402


def cpf_de_teste(indice):
    return next(n for dv in range(100) if cpf_valido(n := f"{indice:09d}{dv:02d}"))


CPF_A = cpf_de_teste(1)
CPF_B = cpf_de_teste(48)


# ------------------------------------------------------------ quem aliena, quem adquire

@pytest.mark.parametrize("escrito", [
    "FALECIDO", "Falecido(a)", "FALECIDA", "de cujus", "DE CUJUS",
    "AUTOR DA HERANÇA", "AUTOR(A) DA HERANÇA", "autora da herança", "Autor (a) da Herança",
])
def test_o_autor_da_heranca_aliena(escrito):
    assert NDOI.lado_da_parte(escrito) == "ALIENANTE", escrito
    assert NDOI.autor_da_heranca(escrito), escrito


@pytest.mark.parametrize("escrito, lado", [
    # a palavra no meio não é o falecido: a armadilha do «procurador do vendedor»
    ("VIÚVA DO FALECIDO", "DUVIDA"),
    ("HERDEIRA DO DE CUJUS", "ADQUIRENTE"),
    ("PROCURADOR DO AUTOR DA HERANÇA", "FORA"),
])
def test_quem_so_cita_o_falecido_nao_vira_o_falecido(escrito, lado):
    assert NDOI.lado_da_parte(escrito) == lado, escrito
    assert not NDOI.autor_da_heranca(escrito), escrito


@pytest.mark.parametrize("escrito", [
    "CESSIONÁRIA", "Cessionária", "BENEFICIÁRIA", "BENEFICIÁRIO(A)", "donatária",
    "outorgada", "herdeira", "HERDEIRO(A)", "HERDEIRA CESSIONÁRIA", "HERDEIRA E INVENTARIANTE",
])
def test_o_papel_no_feminino_tem_lado(escrito):
    assert NDOI.lado_da_parte(escrito) == "ADQUIRENTE", escrito


def test_o_herdeiro_que_cede_continua_cedendo():
    for escrito in ("HERDEIRO(A) CEDENTE", "HERDEIRA CEDENTE", "Herdeira cedente"):
        assert NDOI.lado_da_parte(escrito) == "ALIENANTE", escrito


def test_o_advogado_do_inventario_nao_entra_na_declaracao():
    assert NDOI.lado_da_parte("ADVOGADO") == "FORA"
    assert NDOI.lado_da_parte("Advogada") == "FORA"


def test_o_falecido_vai_a_receita_como_espolio():
    ato = {"id": 1, "tipo": "ESCRITURA", "data": "2026-11-19", "doi_transacao": 11,
           "valor_transacao": 10000000, "com_imovel": 1, "doi_matricula": "1234"}
    partes = [{"id": 1, "nome": "FULANO EXEMPLO", "qualificacao": "FALECIDO",
               "documento": CPF_A, "participacao": "100"},
              {"id": 2, "nome": "BELTRANA EXEMPLO", "qualificacao": "CESSIONÁRIA",
               "documento": CPF_B, "participacao": "100"}]
    reg, problemas = NDOI.declaracao_da_escritura(
        ato, partes, "000000", "2198765", imovel=NDOI.imovel_do_quadro_antigo(ato),
        valor=ato["valor_transacao"])
    assert problemas == [] and reg
    assert reg["alienantes"][0]["indicadorEspolio"] is True
    assert reg["adquirentes"][0]["indicadorEspolio"] is False


# ------------------------------------------------------------ o detector e a régua

def _escritura(**campos) -> dict:
    return {"id": 1, "tipo": "ESCRITURA", "situacao": "LAVRADO", "teor": "<p>x</p>",
            "com_imovel": 1, "doi_transacao": 11, "doi_matricula": "1234",
            "valor_transacao": 10000000, **campos}


def _doi(r: dict) -> dict:
    return next(f for f in r["fases"] if f["chave"] == "doi")


def test_a_regua_nao_diz_feita_com_a_doi_parada():
    """Os três campos que a régua olhava estão cheios, e mesmo assim a DOI não sai."""
    falta = [{"campo": "partes",
              "motivo": "não dá para saber de que lado FULANO EXEMPLO está"}]
    r = NF.fases_do_ato(_escritura(), partes=[{"id": 1}], doi_faltas=falta)
    assert _doi(r)["estado"] != NF.FEITA
    assert _doi(r)["pendencias"] == 1
    assert "FULANO EXEMPLO" in _doi(r)["aviso"]
    assert r["inicial"] == "doi"


def test_a_regua_diz_feita_quando_o_detector_nao_acha_nada():
    r = NF.fases_do_ato(_escritura(), partes=[{"id": 1}], doi_faltas=[])
    assert _doi(r)["estado"] == NF.FEITA and not _doi(r)["aviso"]


def test_a_regua_conta_cada_falta_e_diz_que_nao_lavra():
    faltas = [{"campo": "doi_transacao", "motivo": "falta a operação imobiliária"},
              {"campo": "alienantes", "motivo": "nenhuma parte foi qualificada como quem alienou"}]
    r = NF.fases_do_ato(_escritura(situacao="EM_LAVRATURA"), partes=[{"id": 1}],
                        doi_faltas=faltas)
    assert _doi(r)["pendencias"] == 2
    assert "falta a operação imobiliária" in _doi(r)["aviso"]
    assert "não lavra" in _doi(r)["aviso"]


def test_a_trava_da_doi_leva_ao_quadro_certo():
    assert NF._fase_da_trava(
        "DOI incompleta: falta a operação imobiliária — corrija no quadro "
        "«O imóvel — para a DOI» da ficha") == "doi"
    assert NF._fase_da_trava(
        "DOI incompleta: não dá para saber de que lado X está — inclua ou qualifique "
        "as partes no quadro «Partes»") == "partes"


def test_a_tela_da_doi_e_a_trava_leem_o_mesmo_detector():
    """Um detector só: a tela da DOI e a ficha não podem voltar a divergir."""
    tela = (RAIZ / "ri_web.py").read_text(encoding="utf-8")
    notas = (RAIZ / "notas_web.py").read_text(encoding="utf-8")
    assert "NDOI.problemas_das_declaracoes(decls)" in tela
    assert "NDOI.faltas_da_doi(" in notas
    assert "doi_faltas=_faltas_do_ato()" in notas


# ------------------------------------------------------------ a lavratura

def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela nao trouxe csrf_token"
    return achado.group(1)


@pytest.fixture()
def serventia(cg_casa):
    app = cg_casa["app"]
    cg_casa["db"].create_user("tabeliao", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    c = app.test_client()
    c.post("/login",
           data={"username": "tabeliao", "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    bancada = {"app": app, "cliente": c, "banco": cg_casa["banco"], "db": cg_casa["db"],
               "dados": cg_casa["dados"]}
    from selador_de_bancada import ligar_o_selador
    with ligar_o_selador(bancada):
        yield bancada


def _sql(s, comando, args=()):
    con = sqlite3.connect(s["banco"])
    con.row_factory = sqlite3.Row
    cur = con.execute(comando, args)
    linhas = [dict(r) for r in cur.fetchall()]
    con.commit()
    con.close()
    return linhas


def _abrir_escritura(s, *, com_imovel=1, doi_transacao=11, partes=()) -> int:
    html = s["cliente"].get("/notas/atos/novo").get_data(as_text=True)
    s["cliente"].post("/notas/atos/novo",
                      data={"csrf_token": _token(html), "tipo": "ESCRITURA",
                            "interessado": "FULANO EXEMPLO"},
                      follow_redirects=True)
    aid = int(_sql(s, "SELECT MAX(id) id FROM nt_atos")[0]["id"])
    # o que a CEP exige da escritura e não é objeto destes testes
    _sql(s, """UPDATE nt_atos SET valor_transacao=10000000, natureza_censec=14, com_imovel=?,
                      doi_endereco='Exemplo', doi_numero_predial='10', doi_bairro='Centro',
                      doi_tipo_logradouro='Rua', doi_cep='65000000',
                      doi_transacao=?, doi_matricula='1234', teor='<p>escritura exemplo</p>'
               WHERE id=?""", (com_imovel, doi_transacao, aid))
    for nome, qualificacao in partes:
        _sql(s, """INSERT INTO nt_ato_partes(ato_id, nome, nome_norm, qualificacao, documento,
                                              participacao, ordem, criado_em)
                   VALUES (?,?,?,?,?,'100',1,'2026-12-04T00:00:00')""",
             (aid, nome, nome.lower(), qualificacao, CPF_A))
    return aid


def _lancar(s, aid) -> str:
    html = s["cliente"].get(f"/notas/atos/{aid}").get_data(as_text=True)
    return s["cliente"].post(f"/notas/atos/{aid}",
                             data={"csrf_token": _token(html), "acao": "lancar",
                                   "codigo_tj": "13.2", "paginas": "2"},
                             follow_redirects=True).get_data(as_text=True)


def _ato(s, aid):
    return _sql(s, "SELECT * FROM nt_atos WHERE id=?", (aid,))[0]


VENDA = (("FULANO EXEMPLO", "VENDEDOR"), ("BELTRANA EXEMPLO", "COMPRADORA"))


def test_escritura_sem_a_operacao_nao_lavra_e_diz_onde_corrigir(serventia):
    aid = _abrir_escritura(serventia, doi_transacao=None, partes=VENDA)
    html = _lancar(serventia, aid)
    a = _ato(serventia, aid)
    assert a["situacao"] == "EM_LAVRATURA" and not a["folha"]
    assert "NÃO lançado" in html
    assert "DOI incompleta: falta a operação imobiliária" in html
    assert "O imóvel — para a DOI" in html
    assert _sql(serventia, "SELECT 1 n FROM audit_logs WHERE action=? AND entity_id=?",
                ("NT_ATO_LAVRATURA_TRAVADA", aid))


def test_parte_sem_lado_nao_lavra_e_aponta_o_papel_doi(serventia):
    aid = _abrir_escritura(serventia, partes=VENDA + (("CICLANO EXEMPLO", "DECLARANTE"),))
    html = _lancar(serventia, aid)
    assert _ato(serventia, aid)["situacao"] == "EM_LAVRATURA"
    assert "CICLANO EXEMPLO" in html and "DECLARANTE" in html
    assert "Papel DOI" in html


def test_inventario_com_falecido_e_cessionaria_nao_para_na_doi(serventia):
    aid = _abrir_escritura(serventia, partes=(("FULANO EXEMPLO", "FALECIDO"),
                                              ("BELTRANA EXEMPLO", "CESSIONÁRIA")))
    assert "DOI incompleta" not in _lancar(serventia, aid)


def test_escritura_sem_imovel_nao_passa_pela_doi(serventia):
    aid = _abrir_escritura(serventia, com_imovel=0, doi_transacao=None, partes=VENDA)
    assert "DOI incompleta" not in _lancar(serventia, aid)


def test_a_ficha_mostra_o_que_falta_na_doi(serventia):
    aid = _abrir_escritura(serventia, doi_transacao=None, partes=VENDA)
    html = serventia["cliente"].get(f"/notas/atos/{aid}").get_data(as_text=True)
    assert "A DOI ainda não sai: falta a operação imobiliária" in html


def test_numero_predial_precisa_de_confirmacao_antes_do_livro(serventia):
    aid = _abrir_escritura(serventia, partes=VENDA)
    _sql(serventia, "UPDATE nt_atos SET doi_numero_predial=NULL WHERE id=?", (aid,))
    html = _lancar(serventia, aid)
    assert "número predial ausente" in html
    assert not _ato(serventia, aid)["folha"]


def test_cpf_ausente_bloqueia_antes_da_folha(serventia):
    aid = _abrir_escritura(serventia, partes=VENDA)
    _sql(serventia, "UPDATE nt_ato_partes SET documento=NULL WHERE ato_id=?", (aid,))
    assert "confira o CPF/CNPJ" in _lancar(serventia, aid)
    assert not _ato(serventia, aid)["folha"]
