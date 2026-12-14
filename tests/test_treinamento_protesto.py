"""Curso de operação do protesto no módulo Treinamento (PR015).

Confere a estrutura dos 18 módulos, a trilha, a página da aula, a prática e o
roteamento das telas do protesto para o módulo que as ensina. Tudo fictício:
nenhum teste usa dado de devedor, apresentante ou título.
"""
import json
import re
from pathlib import Path

import pytest

import treinamento as TR
import treinamento_protesto as CURSO
import treinamento_roteiros as TRR
from bd_nativo import banco

RAIZ = Path(__file__).resolve().parents[1]
PAPEIS = ("ADMIN", "MANAGER", "USER", "AUDITOR")


def token(html):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


@pytest.fixture
def con(cg_casa):
    with cg_casa["db"].connect() as c:
        yield c


def test_dezoito_modulos_completos_e_em_ordem():
    familias = [m["familia"] for m in CURSO.MODULOS]
    assert familias[0] == "protesto_visao" and familias[-1] == "protesto_casos"
    assert len(familias) == len(set(familias)) == 18
    for etapa in ("recepcao", "exame", "protocolo", "intimacao", "pagamento", "desistencia",
                  "sustacao", "lavratura", "selagem", "cancelamento", "certidao", "retorno",
                  "repasse", "emolumentos", "automacao", "livros"):
        assert "protesto_" + etapa in familias
    for m in CURSO.MODULOS:
        for k in ("objetivo", "preparar", "executar", "conferir", "encaminhar"):
            assert len(m[k]) > 40, (m["familia"], k)
        assert len(m["tela"]) >= 2 and len(m["erros"]) >= 3 and m["fundamento"], m["familia"]
        assert len(m["exercicios"]) >= 6, m["familia"]
        for q in m["exercicios"]:
            assert len(q["opcoes"]) >= 3 and 0 <= q["correta"] < len(q["opcoes"])
            assert q["texto"] and len(q["explica"]) > 30
    assert len(CURSO.MODULOS[-1]["exercicios"]) >= 10
    # A resposta certa não fica sempre na mesma posição.
    posicoes = [q["correta"] for m in CURSO.MODULOS for q in m["exercicios"]]
    assert len(set(posicoes)) >= 3 and max(posicoes.count(p) for p in set(posicoes)) < 0.6 * len(posicoes)


def test_fundamento_cita_so_as_fontes_do_acervo():
    fontes = re.compile(r"Lei 9\.492|CN-MA|CNN|Lei Estadual 9\.109|LE 9\.109|Regras? da casa|Decisão do titular")
    for m in CURSO.MODULOS:
        for f in m["fundamento"]:
            assert fontes.search(f), (m["familia"], f)
    assert (RAIZ / "base_normativa").is_dir()


def test_exercicios_sao_ficticios():
    texto = json.dumps(CURSO.MODULOS, ensure_ascii=False)
    # Só o documento zerado, marcado como fictício, aparece nos casos.
    assert set(re.findall(r"\d{3}\.\d{3}\.\d{3}-\d{2}", texto)) <= {"000.000.000-00"}       # CPF
    assert set(re.findall(r"\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}", texto)) <= {"00.000.000/0000-00"}  # CNPJ
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", texto)            # e-mail
    assert not re.search(r"\(\d{2}\)\s?\d{4,5}-\d{4}", texto)          # telefone


def test_cada_modulo_e_uma_aula_com_pratica_propria():
    for m in CURSO.MODULOS:
        for papel in PAPEIS:
            a = TR.aula(CURSO.aula_id(m), papel)
            assert a and a["nome"] == CURSO.nome(m) and a["grupo"] == CURSO.GRUPO
            assert a["curso"]["propria"] and a["curso"]["numero"] == CURSO.numero(m)
            assert a["questoes"] == m["exercicios"]
            assert a["tela"] == m["tela"] and a["fundamento"] == m["fundamento"]
            assert a["revisado_em"] == CURSO.REVISADO_EM
    primeiro, ultimo = (TR.aula(CURSO.aula_id(m), "USER") for m in (CURSO.MODULOS[0], CURSO.MODULOS[-1]))
    assert primeiro["curso"]["anterior"] is None and primeiro["curso"]["proximo"] == CURSO.aula_id(CURSO.MODULOS[1])
    assert ultimo["curso"]["proximo"] is None


def test_versao_do_modulo_muda_com_o_conteudo(monkeypatch):
    m = CURSO.modulo("protesto_pagamento")
    antes = TR.aula(CURSO.aula_id(m), "ADMIN")["versao"]
    monkeypatch.setitem(m, "erros", list(m["erros"]) + ["Erro fictício acrescentado."])
    assert TR.aula(CURSO.aula_id(m), "ADMIN")["versao"] != antes


def test_aulas_fora_do_protesto_nao_levam_o_curso():
    for a in TR.aulas("ADMIN"):
        completa = TR.aula(a["id"], "ADMIN")
        if completa["familia"].startswith("protesto_"):
            assert completa["curso"]["aula"] == "roteiro-" + completa["familia"]
            assert completa["curso"]["propria"] == (completa["tipo"] == "roteiro")
            assert len(completa["questoes"]) == (len(CURSO.modulo(completa["familia"])["exercicios"])
                                                 if completa["tipo"] == "roteiro" else 3)
        else:
            assert "curso" not in completa and "tela" not in completa and len(completa["questoes"]) == 3


def _chave(e):
    # Como tools/inventariar_treinamento.py: o papel entra pela própria chave.
    if e["id"].startswith("papel-"):
        return e["id"][len("papel-"):].replace("-", "_")
    return e.get("endpoint", "")


def test_inventario_tem_a_familia_do_curso_nas_telas_do_protesto():
    entradas = json.loads((RAIZ / "treinamento_inventario.json").read_text(encoding="utf-8"))["entradas"]
    do_protesto = [e for e in entradas if e["familia"].startswith("protesto")]
    assert len(do_protesto) >= 70
    for e in do_protesto:
        if e["tipo"] == "documento":
            assert e["familia"] == TRR.familia(_chave(e), e["nome"], e["grupo"]), e["id"]
        assert CURSO.modulo(e["familia"]), e["id"]
    # Nenhuma entrada fica na família genérica "protesto": todas caem num módulo.
    assert not [e["id"] for e in entradas if e["familia"] == "protesto"]


@pytest.mark.parametrize("endpoint,familia", [
    ("protesto_titulo", "protesto_visao"),
    ("pt_termo_cancelamento", "protesto_cancelamento"),
    ("pt_instrumento_intimacao_edital", "protesto_lavratura"),
    ("protesto_cra_pedidos", "protesto_desistencia"),
])
def test_tela_do_protesto_aponta_o_modulo(endpoint, familia):
    assert CURSO.subfamilia(endpoint) == familia
    if "protesto" in endpoint:
        a = TR.aula_da_tela(endpoint, "ADMIN")
        assert a and a["familia"] == familia
        assert TR.aula(a["id"], "ADMIN")["curso"]["aula"] == "roteiro-" + familia
    assert CURSO.modulo_da_tela("caixa_protocolo") is None


def test_trilha_do_protesto_e_o_indice_do_curso(cg_casa_logada):
    c = cg_casa_logada["c"]
    html = c.get("/treinamento/trilha/protesto").get_data(as_text=True)
    assert CURSO.TITULO in html and "etapas concluídas" in html
    for m in CURSO.MODULOS:
        assert f'/treinamento/aula/{CURSO.aula_id(m)}"' in html
    assert "roteiro-entrega" not in html
    assert "Curso de operação do protesto" in c.get("/treinamento").get_data(as_text=True)


def test_pagina_do_modulo_mostra_secoes_e_navegacao(cg_casa_logada):
    c = cg_casa_logada["c"]
    html = c.get("/treinamento/aula/roteiro-protesto_intimacao").get_data(as_text=True)
    for trecho in ("Módulo 5 de 18", "Passo a passo na tela", "Erros comuns", "Fundamento normativo",
                   "Módulo anterior", "Próximo módulo", "Índice do curso",
                   "/treinamento/aula/roteiro-protesto_protocolo", "/treinamento/aula/roteiro-protesto_pagamento"):
        assert trecho in html, trecho
    assert html.count('name="resposta_') >= 6 * 3


def test_pratica_do_modulo_so_conclui_com_todas_certas(cg_casa_logada, con):
    c = cg_casa_logada["c"]
    bd = banco(con)
    chave = "roteiro-protesto_sustacao"
    a = TR.aula(chave, "ADMIN")
    certas = {f"resposta_{i}": str(q["correta"]) for i, q in enumerate(a["questoes"])}
    url = f"/treinamento/aula/{chave}"
    errada = dict(certas, resposta_0=str((a["questoes"][0]["correta"] + 1) % len(a["questoes"][0]["opcoes"])))
    r = c.post(url + "/pratica", data={"csrf_token": token(c.get(url).get_data(as_text=True)),
                                       "versao": a["versao"], **errada})
    assert r.status_code == 200 and "Prática concluída" not in r.get_data(as_text=True)
    r = c.post(url + "/pratica", data={"csrf_token": token(c.get(url).get_data(as_text=True)),
                                       "versao": a["versao"], **certas})
    assert r.status_code == 200 and "Prática concluída" in r.get_data(as_text=True)
    linhas = bd.ler("SELECT aprovado,total FROM tr_tentativas WHERE aula=%s ORDER BY id", (chave,))
    assert [(x["aprovado"], x["total"]) for x in linhas] == [(False, len(a["questoes"])), (True, len(a["questoes"]))]


def test_tela_do_protesto_oferece_o_modulo(cg_casa_logada):
    a = TR.aula_da_tela("protesto_desistencia", "USER")
    assert a and TR.aula(a["id"], "USER")["curso"]["aula"] == "roteiro-protesto_desistencia"
