"""O PAGAMENTO SEM LUGAR NO LIVRO DE PAGAMENTOS, PELA FILA — 18/12/2026.

O caso (inspeção ordinária da COGEX 0000524, recomendação 5): pagamentos do
E-Ofício, depois do corte de 10/09/2026, ficaram sem número de ordem e folha
no Livro de Registro de Pagamentos, e a conferência do Protesto os aponta
todo dia (PROTESTO_PAGAMENTO_SEM_LIVRO). Não havia função que os numerasse;
desde a decisão do oficial de 29/10/2026 a escrita é do sistema, pela fila.

O QUE ESTES TESTES GUARDAM
    - propor não muda nada; o oficial aprova e cada pagamento ganha o próximo
      lugar livre do livro aberto, na ordem da data do pagamento, pela mesma
      reserva de `protesto.lancar_pagamento` (120 por folha, sem verso);
    - a data, a situação do título e a origem não mudam; o livro diz, nas
      ocorrências, que o lugar foi dado depois; a conferência deixa de apontar;
    - o pagamento lançado no balcão entre a proposta e a aprovação não derruba
      a correção: o lugar é o livre na hora da execução;
    - as recusas: o ato que não é PAGAMENTO, o sem efeito, o que não veio do
      E-Ofício, o de antes do corte, o que já tem lugar, a cópia no devedor
      seguinte, o pagamento conforme a CRA, sem livro aberto e o livro cheio;
    - o «antes» que mudou entre a proposta e a aprovação dá FALHOU, e nada fica.

NOMES E NÚMEROS: os da fila (`mario` oficial, `carla` escrevente), e
protocolos inventados.
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import correcoes_de_oficio as CDO  # noqa: E402
import escrituracao as ESC  # noqa: E402
import gestor_protesto as GP  # noqa: E402
import protesto_livros as PLIV  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_correcoes_de_oficio import (AGORA, MOTIVO, _aprovar, _auditoria,  # noqa: E402
                                      _foto, _ler, _pessoas, _propor, _situacao,
                                      _titulo, _um)

TIPO = "PT_PAGAMENTO_NO_LIVRO"
SERIE = "PT_PAGAMENTO"
SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
EXTENSO = "vinte e nove dias do mês de outubro do ano de dois mil e vinte e seis"


def _livro(db, *, folhas: int | None = None) -> int:
    with db.transaction() as con:
        return ESC.abrir_livro(con, SERIE, sv=SV, agora=AGORA, data_extenso=EXTENSO,
                               folhas=folhas, usuario="TESTE")


def _pagamento(db, titulo_id: int, data: str, *, origem: str = "EOFICIO",
               detalhe: dict | None = None, cancelado: bool = False) -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO pt_atos (titulo_id, tipo, data_ato, detalhe_json, origem,
                   cancelado, criado_em, criado_por)
               VALUES (%s, 'PAGAMENTO', %s, %s, %s, %s, %s, 'IMPORTACAO')
               RETURNING id""",
            (titulo_id, data, json.dumps(detalhe or {}), origem,
             1 if cancelado else 0, AGORA))[0]["id"])


def _pago(db, numero: str, data: str, **kw) -> tuple[int, int]:
    t = _titulo(db, "PAGO", numero)
    with db.transaction() as con:
        banco(con).escrever("UPDATE pt_titulos SET protocolo = %s WHERE id = %s",
                            (f"26{numero[-4:]}", t))
    return t, _pagamento(db, t, data, **kw)


def _do_balcao(db, titulo_id: int) -> int:
    """Um pagamento lançado no balcão, com o lugar da reserva — como
    `lancar_pagamento` faz."""
    aid = _pagamento(db, titulo_id, "2026-12-01", origem="MANUAL")
    with db.transaction() as con:
        lugar = ESC.reservar(con, SERIE, "pt_atos", aid, sv=SV, agora=AGORA,
                             data_extenso=EXTENSO, usuario="TESTE")
        banco(con).escrever(
            "UPDATE pt_atos SET livro_id=%s, folha=%s, verso=%s, numero_ordem=%s, "
            "rotulo=%s WHERE id=%s",
            (lugar["livro_id"], lugar["folha"], int(lugar["verso"]),
             lugar["numero_ordem"], lugar["rotulo"], aid))
    return aid


def _ato(db, aid: int) -> dict:
    return _um(db, """SELECT titulo_id, data_ato, origem, livro_id, folha, verso,
                             numero_ordem, rotulo, detalhe_json
                        FROM pt_atos WHERE id = %s""", (aid,))


def _sem_livro(db) -> set[int]:
    with db.connect() as con:
        achados = GP._regras_do_sistema(con, date(2026, 12, 18), set())
    return {int(a["chave"].split(":")[1]) for a in achados
            if a["regra"] == "PROTESTO_PAGAMENTO_SEM_LIVRO"}


# ------------------------------------------------------------------ o caminho

def test_o_tipo_esta_no_catalogo_do_protesto():
    t = CDO.CATALOGO[TIPO]
    assert t.atribuicao == CDO.ATRIBUICAO_PROTESTO
    assert t.alvo_tabela == "pt_atos"
    assert [c[0] for c in t.campos] == ["ato_ids"]
    assert CDO.SERIE_DO_LIVRO_DE_PAGAMENTOS == __import__("protesto").SERIE_PAGAMENTO


def test_propor_nao_muda_nada_e_o_oficial_aprova_na_ordem_da_data(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    livro = _livro(db)
    balcao = _do_balcao(db, _titulo(db, "PAGO", "PL/0"))
    t1, a1 = _pago(db, "PL/0001", "2026-10-13")
    t2, a2 = _pago(db, "PL/0002", "2026-09-15")
    t3, a3 = _pago(db, "PL/0003", "2026-10-07")
    assert {a1, a2, a3} <= _sem_livro(db)
    antes = _foto(db)

    proposta = _propor(db, p["carla"], TIPO, {"ato_ids": f"{a1}, {a2} {a3}"})
    assert proposta["ok"], proposta["recusas"]
    assert _foto(db) == antes
    assert proposta["depois"]["ordem"] == [a2, a3, a1]
    assert any("próximo lugar livre" in x for x in proposta["avisos"])
    assert "Livro nº 1" in proposta["resumo"] and "3 pagamentos" in proposta["resumo"]

    r = _aprovar(db, p["mario"], proposta["id"])
    assert r["ok"], r
    ordem_do_balcao = _ato(db, balcao)["numero_ordem"]
    numeros = []
    for aid, t, data in ((a2, t2, "2026-09-15"), (a3, t3, "2026-10-07"),
                         (a1, t1, "2026-10-13")):
        a = _ato(db, aid)
        assert a["livro_id"] == livro and a["folha"] == 1 and a["verso"] == 0
        assert a["rotulo"] == "1"
        assert a["data_ato"] == data and a["origem"] == "EOFICIO"
        assert _situacao(db, t) == "PAGO"
        marca = json.loads(a["detalhe_json"])["lugar_no_livro"]
        assert marca == {"correcao_de_oficio": proposta["id"], "em": AGORA[:10]}
        with db.connect() as con:
            lugar = ESC.lugar_de(con, "pt_atos", aid)
        assert lugar["numero_ordem"] == a["numero_ordem"]
        assert lugar["livro_id"] == livro
        numeros.append(a["numero_ordem"])
    # depois do último lançado, e na ordem da data
    assert numeros == [ordem_do_balcao + 1, ordem_do_balcao + 2, ordem_do_balcao + 3]

    linha = _um(db, "SELECT situacao FROM correcoes_de_oficio WHERE id = %s",
                (proposta["id"],))
    assert linha["situacao"] == CDO.APROVADA_EXECUTADA
    tocados = {int(x["entity_id"]) for x in _auditoria(db, CDO.ACAO_EXECUTADA)
               if x["entity_type"] == "pt_atos"}
    assert tocados == {a1, a2, a3}
    assert not ({a1, a2, a3} & _sem_livro(db))


def test_o_livro_diz_que_o_lugar_foi_dado_depois(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _livro(db)
    _t, aid = _pago(db, "PL/0010", "2026-09-20")
    proposta = _propor(db, p["carla"], TIPO, {"ato_ids": [aid]})
    assert _aprovar(db, p["mario"], proposta["id"])["ok"]
    with db.connect() as con:
        [linha] = [x for x in PLIV.livro_de_pagamentos(con) if x["ato_id"] == aid]
    assert linha["ordem"] == _ato(db, aid)["numero_ordem"]
    assert linha["livro"] == "1" and str(linha["folha"]) == "1"
    assert linha["data"] == "20/09/2026"
    assert (f"lugar dado em {AGORA[8:10]}/{AGORA[5:7]}/{AGORA[:4]}, pela correção de "
            f"ofício nº {proposta['id']}") in linha["ocorrencias"]


def test_o_pagamento_do_balcao_no_meio_nao_derruba_a_correcao(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _livro(db)
    _t, aid = _pago(db, "PL/0020", "2026-09-22")
    proposta = _propor(db, p["carla"], TIPO, {"ato_ids": [aid]})
    balcao = _do_balcao(db, _titulo(db, "PAGO", "PL/21"))
    r = _aprovar(db, p["mario"], proposta["id"])
    assert r["ok"], r
    assert _ato(db, aid)["numero_ordem"] == _ato(db, balcao)["numero_ordem"] + 1


def test_o_antes_que_mudou_da_falhou_e_nada_fica(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _livro(db)
    _t, a1 = _pago(db, "PL/0030", "2026-09-25")
    _t, a2 = _pago(db, "PL/0031", "2026-09-26")
    proposta = _propor(db, p["carla"], TIPO, {"ato_ids": [a1, a2]})
    assert proposta["ok"], proposta["recusas"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE pt_atos SET cancelado = 1, motivo_cancelamento = "
                            "'teste' WHERE id = %s", (a2,))
    antes = _foto(db)
    r = _aprovar(db, p["mario"], proposta["id"])
    assert not r["ok"] and r["situacao"] == CDO.FALHOU
    assert "mudou" in r["falha"]
    assert _foto(db) == antes
    assert _ler(db, "SELECT id FROM nu_lugares WHERE tabela = 'pt_atos' "
                    "AND referencia = ANY(%s)", ([a1, a2],)) == []


def test_o_livro_encerrado_entre_a_proposta_e_a_aprovacao_da_falhou(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    livro = _livro(db)
    _t, aid = _pago(db, "PL/0040", "2026-10-01")
    proposta = _propor(db, p["carla"], TIPO, {"ato_ids": [aid]})
    with db.transaction() as con:
        ESC.encerrar_livro(con, livro, sv=SV, agora=AGORA, data_extenso=EXTENSO,
                           usuario="TESTE", motivo="teste")
    r = _aprovar(db, p["mario"], proposta["id"])
    assert not r["ok"] and r["situacao"] == CDO.FALHOU
    assert _ato(db, aid)["livro_id"] is None


# ------------------------------------------------------------------ as recusas

def test_o_que_nao_e_pagamento_do_eoficio_sem_lugar_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _livro(db)
    t, _ = _pago(db, "PL/0050", "2026-09-15")
    with db.transaction() as con:
        intimacao = int(banco(con).escrever(
            """INSERT INTO pt_atos (titulo_id, tipo, data_ato, origem, cancelado,
                   criado_em) VALUES (%s, 'INTIMACAO', '2026-09-14', 'EOFICIO', 0, %s)
               RETURNING id""", (t, AGORA))[0]["id"])
    _t, sem_efeito = _pago(db, "PL/0051", "2026-09-15", cancelado=True)
    _t, do_balcao = _pago(db, "PL/0052", "2026-09-15", origem="MANUAL")
    _t, do_acervo = _pago(db, "PL/0053", "2026-09-09")
    _t, da_cra = _pago(db, "PL/0054", "2026-09-15",
                       detalhe={"pagamento_conforme_a_central": True})
    com_lugar = _do_balcao(db, _titulo(db, "PAGO", "PL/55"))
    casos = {intimacao: "não PAGAMENTO", sem_efeito: "sem efeito",
             do_balcao: "origem MANUAL", do_acervo: "antes do corte",
             da_cra: "conforme a CRA", com_lugar: "já tem lugar",
             999999: "não existe"}
    for aid, frase in casos.items():
        r = _propor(db, p["carla"], TIPO, {"ato_ids": [aid]})
        assert not r["ok"], aid
        assert any(frase in x for x in r["recusas"]), (frase, r["recusas"])
    r = _propor(db, p["carla"], TIPO, {"ato_ids": "12a"})
    assert not r["ok"] and any("12a" in x for x in r["recusas"])
    assert _um(db, "SELECT count(*) AS n FROM correcoes_de_oficio")["n"] == 0


def test_a_copia_no_devedor_seguinte_e_recusada(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _livro(db)
    _t, principal = _pago(db, "PL/0060", "2026-09-15")
    _t, copia = _pago(db, "PL/0061", "2026-09-15")
    with db.transaction() as con:
        banco(con).escrever("UPDATE pt_atos SET ato_principal_id = %s WHERE id = %s",
                            (principal, copia))
    r = _propor(db, p["carla"], TIPO, {"ato_ids": [copia]})
    assert not r["ok"] and any("cópia do pagamento" in x for x in r["recusas"])


def test_sem_livro_aberto_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _t, aid = _pago(db, "PL/0070", "2026-09-15")
    r = _propor(db, p["carla"], TIPO, {"ato_ids": [aid]})
    assert not r["ok"] and any("Não há Livro" in x for x in r["recusas"])


def test_o_livro_sem_lugar_para_todos_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    livro = _livro(db, folhas=1)
    # a folha única já com 119 dos 120 lugares
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO nu_lugares (livro_id, serie, folha, verso, ordem, rotulo,
                   inicio, paginas, numero_ordem, tabela, referencia, ocupado_em,
                   ocupado_por)
               SELECT %s, %s, 1, 0, g, '1', 1, 1, g, 'atos_de_teste', g, %s, 'TESTE'
                 FROM generate_series(1, 119) AS g""", (livro, SERIE, AGORA))
        assert CDO._lugares_livres(banco(con), ESC.livro_da_vez(con, SERIE)) == 1
    _t, a1 = _pago(db, "PL/0080", "2026-09-15")
    _t, a2 = _pago(db, "PL/0081", "2026-09-16")
    r = _propor(db, p["carla"], TIPO, {"ato_ids": [a1, a2]})
    assert not r["ok"] and any("1 lugar(es) livre(s)" in x for x in r["recusas"])
    um = _propor(db, p["carla"], TIPO, {"ato_ids": [a1]})
    assert um["ok"], um["recusas"]
    assert _aprovar(db, p["mario"], um["id"])["ok"]
    assert _ato(db, a1)["livro_id"] == livro
