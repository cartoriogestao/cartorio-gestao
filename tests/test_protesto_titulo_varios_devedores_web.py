"""
O TÍTULO COM MAIS DE UM DEVEDOR PELA TELA (T049, revisão independente do #696).

O domínio está em `test_protesto_titulo_varios_devedores.py`. Aqui se prova por
uso o que só a rota faz, com o selador de mentira (`selador_de_bancada`):

    - a intimação do devedor seguinte pela ficha não cobra, não difere e não
      sela: o 17.2 do título é um só (mutação M4 da revisão);
    - o selo digitado à mão na intimação do seguinte é recusado: seria um 2º
      17.2;
    - o protesto do grupo cujo selo falha desfaz o ato do principal e a cópia
      do seguinte, e os dois voltam a INTIMADO (mutação M5);
    - a ficha do devedor seguinte leva ao principal;
    - a correção de ofício que torna sem efeito o ato do principal exige a
      cópia na mesma proposta, e as duas saem juntas das filas.

SÓ DADO FICTÍCIO: documentos de zeros, «DEVEDOR UM/DOIS», protocolo 26120400xx.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from prova_de_intimacao import juntar_prova  # noqa: E402

from bd_nativo import banco as nativo            # noqa: E402

AGORA = "2026-08-31T15:00:00"
MOTIVO = "Cenário de teste: tríduo vencido"
PROTOCOLO = "2612040011"
VIGENCIA = 9301
#: serviço, código do TJ, descrição, preço — a faixa do 17.1 e o 17.2, como em
#: `test_protesto_diferido_item_da_tabela`.
SERVICOS = ((9314, "17.1.4", "Protesto — faixa 4", "40,00"),
            (9315, "17.1.5", "Protesto — faixa 5", "55,00"),
            (9316, "17.1.6", "Protesto — faixa 6", "70,00"),
            (9320, "17.2", "Intimação ou edital por título", "9,00"))
FAIXAS = (("500,01", "1.000,00", "17.1.4"),
          ("1.000,01", "2.000,00", "17.1.5"),
          ("2.000,01", "5.000,00", "17.1.6"))


def _tabela(bd) -> None:
    bd.escrever("""INSERT INTO cx_vigencias(codigo, descricao, vigente, inicio, fim)
                   VALUES (%s, 'tabela de teste', 1, '2026-01-02', NULL)""",
                (VIGENCIA,))
    for codigo, tj, descricao, preco in SERVICOS:
        bd.escrever("""INSERT INTO cx_servicos(codigo, codigo_tj, descricao)
                       VALUES (%s,%s,%s)""", (codigo, tj, descricao))
        bd.escrever(
            """INSERT INTO cx_servico_valores(servico, vigencia, emolumentos,
                   ferc, femp, fadep, ferrfis, total)
               VALUES (%s,%s,%s,'0,00','0,00','0,00','0,00',%s)""",
            (codigo, VIGENCIA, preco, preco))
    for de, ate, tj in FAIXAS:
        bd.escrever("""INSERT INTO cx_faixas(tabela, vigencia, de, ate, codigo_tj)
                       VALUES (17, %s, %s, %s, %s)""", (VIGENCIA, de, ate, tj))


def _dados(nome: str, documento: str) -> dict:
    return {"especie": "DMI", "numero_titulo": "T049/1", "nosso_numero": "T049NN1",
            "data_emissao": "2025-12-01", "data_vencimento": "2025-12-20",
            "valor": "1482.78", "saldo": "1482.78", "praca_protesto": "CIDADE EXEMPLO",
            "tipo_moeda": "1", "tipo_protesto": "C", "motivo_protesto": "1",
            "cedente": {"nome": "CREDOR FICTICIO", "documento": "00000000000000",
                        "cidade": "Cidade Exemplo", "uf": "MA"},
            "devedores": [{"nome": nome, "CPF": documento,
                           "enderecos": [{"endereco": "Rua X", "bairro": "Centro",
                                          "cidade": "Cidade Exemplo",
                                          "uf": "MA"}]}]}


def _par(con, *, intimados: bool) -> tuple[int, int]:
    """O par da remessa como a ligação de 30/10 o deixa: um protocolo, o
    apontamento do seguinte no lugar do primeiro, e o seguinte ligado."""
    import protesto as PT
    bd = nativo(con)
    ids = []
    for i, (nome, doc) in enumerate((("DEVEDOR UM", "00000000000"),
                                     ("DEVEDOR DOIS", "00000000191")), start=1):
        tid = PT.cadastrar_titulo(con, _dados(nome, doc), origem="CRA",
                                  origem_chave=f"T049:web:{i}", agora=AGORA)
        bd.escrever("UPDATE pt_titulos SET situacao=%s, protocolo=%s, "
                    "controle_devedor=%s WHERE id=%s",
                    ("INTIMADO" if intimados else "APONTADO", PROTOCOLO, str(i), tid))
        ids.append(tid)
    a, b = ids
    bd.escrever("UPDATE pt_titulos SET titulo_principal_id=%s WHERE id=%s", (a, b))
    apontamentos = []
    for tid in ids:
        apontamentos.append(int(bd.escrever(
            """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json, origem,
                   criado_em) VALUES (%s,'APONTAMENTO','2026-08-18','{}','MANUAL',%s)
               RETURNING id""", (tid, AGORA))[0]["id"]))
    bd.escrever("UPDATE pt_atos SET ato_principal_id=%s WHERE id=%s",
                (apontamentos[0], apontamentos[1]))
    if intimados:
        primeira = None
        for tid in ids:
            novo = int(bd.escrever(
                """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
                       origem, criado_em, ato_principal_id)
                   VALUES (%s,'INTIMACAO','2026-08-20','{"modo": "EDITAL"}',
                           'MANUAL',%s,%s) RETURNING id""",
                (tid, AGORA, primeira))[0]["id"])
            primeira = primeira or novo
            juntar_prova(con, tid)
    return a, b


#: O 17.2 nunca selado por este caminho pede a afirmação de quem lança (trava do
#: selo prévio): ela vai na intimação que leva o item.
AFIRMO = {"afirmo": "1", "afirmacao": (
    "Afirmo, sob minha responsabilidade, que conferi o caminho do selo da "
    "intimação deste título de teste antes de lançar.")}


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


@pytest.fixture()
def s(cg_casa_logada):
    cg_casa_logada["db"].set_settings({"modulo_protesto_ligado": "1"})
    with cg_casa_logada["db"].transaction() as con:
        _tabela(nativo(con))
    return cg_casa_logada


def _ler(s, sql, parametros=None):
    with s["db"].connect() as con:
        return nativo(con).ler(sql, parametros)


def _lancar(s, titulo_id, **campos) -> str:
    html = s["c"].get(f"/protesto/{titulo_id}").get_data(as_text=True)
    return " ".join(s["c"].post(f"/protesto/{titulo_id}/lancar",
                                data={"csrf_token": _token(html), **campos},
                                follow_redirects=True).get_data(as_text=True).split())


def _atos(s, tid, tipo) -> list[dict]:
    return _ler(s, "SELECT id, cancelado, selo, ato_principal_id, motivo_cancelamento "
                   "FROM pt_atos WHERE titulo_id=%s AND tipo=%s ORDER BY id",
                (tid, tipo))


def _flash(html: str) -> list[str]:
    """Os avisos da tela, para a mensagem do assert dizer o que a rota disse."""
    return re.findall(r'class="flash \w+"[^>]*>([^<]*)', html)


def _devidos(s) -> list[dict]:
    return _ler(s, "SELECT titulo_id, ato_id, servico, situacao "
                   "FROM pt_emolumentos_diferidos ORDER BY id")


def _pedidos_de_selo(aparelho) -> list:
    return [p for p in aparelho.pedidos if p["caminho"].startswith("/selo/")]


# ------------------------------------------- a intimação pela ficha (M4)


def test_a_intimacao_do_seguinte_pela_ficha_nao_cobra_nem_sela(s):
    from selador_de_bancada import ligar_o_selador
    with s["db"].transaction() as con:
        a, b = _par(con, intimados=False)
    with ligar_o_selador(s, protocolo_pago=False) as aparelho:
        html = _lancar(s, a, ato="INTIMACAO", modo="PESSOAL", **AFIRMO)
        assert "Ato NÃO lançado" not in html, _flash(html)
        [ia] = _atos(s, a, "INTIMACAO")
        assert ia["cancelado"] == 0 and str(ia["selo"] or "").strip()
        assert ia["ato_principal_id"] is None
        pedidos_antes = len(_pedidos_de_selo(aparelho))
        assert pedidos_antes >= 1
        devidos_antes = _devidos(s)
        assert [(d["titulo_id"], d["servico"]) for d in devidos_antes] == [(a, 9320)]

        html = _lancar(s, b, ato="INTIMACAO", modo="PESSOAL")
        assert "Ato NÃO lançado" not in html, _flash(html)
        assert "esta não cobra nem sela" in html
        [ib] = _atos(s, b, "INTIMACAO")
        assert ib["cancelado"] == 0 and not str(ib["selo"] or "").strip()
        assert ib["ato_principal_id"] == ia["id"]
        # Nenhum pedido novo ao selador e nenhum devido novo: o 17.2 é um só.
        assert len(_pedidos_de_selo(aparelho)) == pedidos_antes
        assert _devidos(s) == devidos_antes
    assert _ler(s, "SELECT id FROM cx_lancamentos") == []


def test_o_selo_digitado_na_intimacao_do_seguinte_e_recusado(s):
    from selador_de_bancada import ligar_o_selador
    with s["db"].transaction() as con:
        a, b = _par(con, intimados=False)
    with ligar_o_selador(s, protocolo_pago=False):
        _lancar(s, a, ato="INTIMACAO", modo="PESSOAL", **AFIRMO)
        html = _lancar(s, b, ato="INTIMACAO", modo="PESSOAL",
                       selo="PROTIT000000TESTEDOGRUPO0001")
    assert "Não digite selo aqui" in html
    assert _atos(s, b, "INTIMACAO") == []
    assert _ler(s, "SELECT id FROM sd_selos WHERE numero=%s",
                ("PROTIT000000TESTEDOGRUPO0001",)) == []


# ------------------------------------------ o selo do protesto falha (M5)


def test_o_protesto_do_grupo_com_o_selo_recusado_desfaz_a_copia(s):
    from selador_de_bancada import ligar_o_selador
    with s["db"].transaction() as con:
        a, b = _par(con, intimados=True)
    with ligar_o_selador(s, protocolo_pago=False) as aparelho:
        aparelho.recusar_com = (400, {"message": "recusado no teste"})
        html = _lancar(s, a, ato="PROTESTO", motivo_atraso=MOTIVO)
    assert "Ato NÃO lançado" in html
    [pa] = _atos(s, a, "PROTESTO")
    [pb] = _atos(s, b, "PROTESTO")
    assert pa["cancelado"] == 1 and pb["cancelado"] == 1
    assert pb["ato_principal_id"] == pa["id"]
    assert pb["motivo_cancelamento"].startswith(f"Cópia do ato {pa['id']}")
    situacoes = _ler(s, "SELECT situacao FROM pt_titulos WHERE id IN (%s, %s) "
                        "ORDER BY id", (a, b))
    assert [x["situacao"] for x in situacoes] == ["INTIMADO", "INTIMADO"]


def test_o_protesto_do_grupo_pela_ficha_sai_uma_vez(s):
    from selador_de_bancada import ligar_o_selador
    with s["db"].transaction() as con:
        a, b = _par(con, intimados=True)
    with ligar_o_selador(s, protocolo_pago=False) as aparelho:
        html = _lancar(s, a, ato="PROTESTO", motivo_atraso=MOTIVO)
        pedidos = [p for p in _pedidos_de_selo(aparelho)
                   if "/selo/protesto/" in p["caminho"]]
    assert "Ato NÃO lançado" not in html, _flash(html)
    [pa], [pb] = _atos(s, a, "PROTESTO"), _atos(s, b, "PROTESTO")
    assert pa["cancelado"] == 0 and str(pa["selo"] or "").strip()
    assert pb["cancelado"] == 0 and not str(pb["selo"] or "").strip()
    assert pb["ato_principal_id"] == pa["id"]
    # Um pedido de selo para o protesto do título; nenhum para a cópia.
    assert len(pedidos) == 1
    assert [(d["titulo_id"], d["ato_id"]) for d in _devidos(s)] == [(a, pa["id"])]


# ------------------------------------------------- a ficha do seguinte


def test_a_ficha_do_seguinte_leva_ao_principal(s):
    with s["db"].transaction() as con:
        a, b = _par(con, intimados=False)
    ficha = s["c"].get(f"/protesto/{b}").get_data(as_text=True)
    assert "data-grupo-acessorio" in ficha
    assert f'href="/protesto/{a}"' in ficha
    principal = s["c"].get(f"/protesto/{a}").get_data(as_text=True)
    assert "data-grupo-acessorio" not in principal
    assert "data-grupo-principal-da-ficha" in principal


# ----------------------------------------- a correção de ofício do grupo


def test_a_correcao_de_oficio_leva_a_copia_junto(cg_casa):
    import protesto as PT
    import protesto_instrumento as PI
    import protesto_selo_em_lote as PSL
    from test_correcoes_de_oficio import _aprovar, _pessoas, _propor
    db = cg_casa["db"]
    p = _pessoas(db)
    sv = {"unit_name": "SERVENTIA DE TESTE", "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
          "serventia_titulo": "Tabelião", "ri_cns": "000000",
          "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
    with db.transaction() as con:
        a, b = _par(con, intimados=True)
        feito = PT.lancar_protesto(con, a, sv=sv, agora=AGORA, data_extenso="x",
                                   motivo_atraso=MOTIVO)
    [copia] = feito["copias"]
    so_o_principal = _propor(db, p["carla"], "PT_ATO_SEM_EFEITO",
                             {"ato_ids": [feito["ato_id"]]})
    assert not so_o_principal["ok"]
    assert any("cópia" in r and str(copia) in r for r in so_o_principal["recusas"])
    os_dois = _propor(db, p["carla"], "PT_ATO_SEM_EFEITO",
                      {"ato_ids": [feito["ato_id"], copia]})
    assert os_dois["ok"], os_dois["recusas"]
    assert _aprovar(db, p["mario"], os_dois["id"])["ok"]
    with db.connect() as con:
        bd = nativo(con)
        assert PSL._ler_sem_selo(bd, None) == []
        assert PI.a_entregar(con) == []
        assert [x["situacao"] for x in bd.ler(
            "SELECT situacao FROM pt_titulos WHERE id IN (%s, %s) ORDER BY id",
            (a, b))] == ["INTIMADO", "INTIMADO"]
