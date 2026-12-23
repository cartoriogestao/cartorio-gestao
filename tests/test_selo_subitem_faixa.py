"""HOTFIX R-8/3359 (27/10/2026): subitem de faixa do caixa x item do TJMA.

O caixa cobra 16.45 por faixa de valor (16.45.33); o selador do TJ so conhece
o item 16.45 e recusava o subitem com «Nao foi encontrado um ato para o codigo
informado».
"""
import caixa_protocolo as CXP


def test_subitem_da_faixa_vira_o_item_do_tj():
    assert CXP.subitem_da_faixa("16.45.33") == "16.45"
    assert CXP.subitem_da_faixa(" 16.45.7 ") == "16.45"


def test_codigo_fora_da_lista_fica_como_esta():
    assert CXP.subitem_da_faixa("16.45") is None
    assert CXP.subitem_da_faixa("16.22.4.1") is None
    assert CXP.subitem_da_faixa("16.3") is None
    assert CXP.subitem_da_faixa("16.45.x") is None
    assert CXP.subitem_da_faixa(None) is None


def test_itens_para_o_selo_aceita_um_subitem_so(monkeypatch):
    itens = [{"id": 1, "codigo_ato": "16.45.33"}, {"id": 2, "codigo_ato": "16.24.4"}]
    monkeypatch.setattr(CXP, "itens_disponiveis", lambda con, pid: [dict(i) for i in itens])

    class _Bd:
        def um(self, *a, **k):
            return {"numero": "2026.10.54", "situacao": "PAGO", "atribuicao": "RI"}

    monkeypatch.setattr(CXP, "banco", lambda con: _Bd())
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.45")] == [1]
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.45.33")] == [1]
    assert CXP.itens_para_o_selo(None, 1, "16.3") == []


def test_duas_faixas_no_protocolo_nao_adivinha(monkeypatch):
    itens = [{"id": 1, "codigo_ato": "16.45.33"}, {"id": 2, "codigo_ato": "16.45.20"}]
    monkeypatch.setattr(CXP, "itens_disponiveis", lambda con, pid: [dict(i) for i in itens])

    class _Bd:
        def um(self, *a, **k):
            return {"numero": "x", "situacao": "PAGO", "atribuicao": "RI"}

    monkeypatch.setattr(CXP, "banco", lambda con: _Bd())
    assert CXP.itens_para_o_selo(None, 1, "16.45") == []


# T082 (15/12/2026): o selo do RI mandou o subitem 16.9.30 ao TJMA, que so
# conhece o item 16.9 (acha a faixa pela base) e recusou com a mesma frase.


def test_t082_subitem_do_16_9_vira_o_item_do_tj():
    assert "16.9" in CXP.CODIGOS_TJ_DE_FAIXA
    assert CXP.subitem_da_faixa("16.9.30") == "16.9"
    assert CXP.subitem_da_faixa(" 16.9.1 ") == "16.9"
    assert CXP.subitem_da_faixa("16.9") is None


def test_t082_outros_itens_do_ri_continuam_sem_conversao():
    # 16.3, 16.11 e 16.16 esperam confirmacao propria antes de entrar na lista
    for pai in ("16.3", "16.11", "16.16"):
        assert pai not in CXP.CODIGOS_TJ_DE_FAIXA
    assert CXP.subitem_da_faixa("16.3.5") is None
    assert CXP.subitem_da_faixa("16.11.2") is None
    assert CXP.subitem_da_faixa("16.16.3") is None


def test_t082_item_16_9_30_pago_cobre_o_selo_16_9(monkeypatch):
    itens = [{"id": 1, "codigo_ato": "16.9.30"}, {"id": 2, "codigo_ato": "16.3.5"}]
    monkeypatch.setattr(CXP, "itens_disponiveis", lambda con, pid: [dict(i) for i in itens])

    class _Bd:
        def um(self, *a, **k):
            return {"numero": "x", "situacao": "PAGO", "atribuicao": "RI"}

    monkeypatch.setattr(CXP, "banco", lambda con: _Bd())
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9")] == [1]
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9.30")] == [1]
    # o 16.3.5 nao vira 16.3: o selo 16.3 nao acha o item
    assert CXP.itens_para_o_selo(None, 1, "16.3") == []
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.3.5")] == [2]


# T085 (15/12/2026): com o 16.9 indo ao TJ como item, o protocolo do R-07
# tinha TRES faixas (16.9.30, 16.9.29 e 16.9.26) e a lista do selo saia vazia.
# Vale a faixa que o ato escolheu, pelo codigo exato; sem ela, nada.


def _protocolo_de_tres_faixas(monkeypatch):
    itens = [{"id": 1, "codigo_ato": "16.9.30"}, {"id": 2, "codigo_ato": "16.9.29"},
             {"id": 3, "codigo_ato": "16.9.26"}, {"id": 4, "codigo_ato": "16.9.29"},
             {"id": 5, "codigo_ato": "16.39"}]
    monkeypatch.setattr(CXP, "itens_disponiveis", lambda con, pid: [dict(i) for i in itens])

    class _Bd:
        def um(self, *a, **k):
            return {"numero": "x", "situacao": "PAGO", "atribuicao": "RI"}

    monkeypatch.setattr(CXP, "banco", lambda con: _Bd())


def test_t085_varias_faixas_usa_o_subitem_escolhido(monkeypatch):
    _protocolo_de_tres_faixas(monkeypatch)
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9", subitem="16.9.30")] == [1]
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9", subitem=" 16.9.29 ")] == [2, 4]
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9", subitem="16.9.26")] == [3]


def test_t085_varias_faixas_sem_subitem_continua_sem_adivinhar(monkeypatch):
    _protocolo_de_tres_faixas(monkeypatch)
    assert CXP.itens_para_o_selo(None, 1, "16.9") == []
    assert CXP.itens_para_o_selo(None, 1, "16.9", subitem=None) == []
    # subitem que o protocolo nao tem, ou de outra faixa, nao paga nada
    assert CXP.itens_para_o_selo(None, 1, "16.9", subitem="16.9.1") == []
    assert CXP.itens_para_o_selo(None, 1, "16.9", subitem="16.45.30") == []
    assert CXP.itens_para_o_selo(None, 1, "16.9", subitem="16.9") == []


def test_t085_uma_faixa_so_continua_como_antes(monkeypatch):
    itens = [{"id": 1, "codigo_ato": "16.9.29"}, {"id": 2, "codigo_ato": "16.9.29"}]
    monkeypatch.setattr(CXP, "itens_disponiveis", lambda con, pid: [dict(i) for i in itens])

    class _Bd:
        def um(self, *a, **k):
            return {"numero": "x", "situacao": "PAGO", "atribuicao": "RI"}

    monkeypatch.setattr(CXP, "banco", lambda con: _Bd())
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9")] == [1, 2]
    # com uma faixa so, o subitem nao muda a regra de antes
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9", subitem="16.9.30")] == [1, 2]
    # o codigo exato continua achando o item do mesmo codigo
    assert [r["id"] for r in CXP.itens_para_o_selo(None, 1, "16.9.29", subitem="16.9.30")] == [1, 2]
