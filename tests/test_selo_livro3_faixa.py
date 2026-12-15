"""O selo do Livro 3 com subitem da faixa (16.9.x) vai ao TJ pelo item (T089, 15/12/2026).

O R-1 de um registro do Livro 3 (cédula de crédito bancário) foi lavrado com o
item «16.9.26», a faixa que o caixa cobrou. O selo foi ao TJ com o subitem e o
selador recusou com «Não foi encontrado um ato para o código informado»: o TJ
só conhece o item 16.9 e acha a faixa pela base de cálculo. O Livro 2 já
reduzia o subitem ao item (T082); o Livro 3 (`ra_selo.envelope_do_ato`) não.

E, reduzido a 16.9, a cobertura precisa saber qual faixa paga: o protocolo do
caso tinha 16.9.30, 16.9.29 e 16.9.26 com saldo. O subitem escolhido vem do
`ra_atos.codigo_tj`, como no Livro 2 vem do `ri_atos.codigo_tj` (T085).

O QUE ESTES TESTES PROTEGEM
    - o envelope do Livro 3 com 16.9.26 leva 16.9, com a mesma base e o mesmo
      caminho do envelope montado com 16.9;
    - 16.22.2, 16.9 e 16.45 do Livro 3 não mudam;
    - o ato do Livro 3 que escolheu o 16.9.26 é coberto pelo item 16.9.26 do
      protocolo, entre três faixas;
    - o arquivamento (16.39) e a certidão (16.24.4) do Livro 3 não mudam;
    - o Livro 2 continua lendo o subitem de `ri_atos`.

Dados fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import ato_selado as AS                         # noqa: E402
import caixa_protocolo as CXP                   # noqa: E402
import ra_selo as RS                            # noqa: E402
from bd_nativo import banco as _banco           # noqa: E402
from test_selo_e_caixa import (                 # noqa: E402,F401
    AGORA, CNS, ESCREVENTE, _Db, _casa, _fechar_as_conexoes, _item, _protocolo,
    aparelho)
from test_selo_faixa_subitem_escolhido import _ato_do_ri  # noqa: E402

PARTES = [{"nome": "PARTE DE EXEMPLO", "documento": ""}]


def _envelope_do_livro3(codigo_tj, base_calculo_centavos=12345600):
    return RS.envelope_do_ato(
        registro_numero="9999", tipo="R", numero=1, escrevente=ESCREVENTE,
        versao_tabela="v", natureza="REGISTRO DE CEDULA DE EXEMPLO",
        codigo_tj=codigo_tj, protocolo="1",
        base_calculo_centavos=base_calculo_centavos, partes=PARTES)


def _ato_do_livro3(con, ato_id, codigo_tj):
    """O ato lavrado do Livro 3, com o `codigo_tj` que a tela gravou."""
    bd = _banco(con)
    if not bd.tem_tabela("ra_atos"):
        bd.escrever("""CREATE TABLE ra_atos (
            id INTEGER PRIMARY KEY, codigo_tj TEXT, selo TEXT)""")
    bd.escrever("INSERT INTO ra_atos (id, codigo_tj) VALUES (%s, %s)",
                (ato_id, codigo_tj))
    con.commit()


def _usadas(con, item_id) -> int:
    return int(_banco(con).valor(
        "SELECT coalesce(quantidade_usada, 0) FROM cx_protocolo_atos WHERE id = %s",
        (item_id,)) or 0)


def _tres_faixas(con) -> dict:
    """O protocolo do caso: três faixas do 16.9 pagas, e o arquivamento."""
    p = _protocolo(con, atribuicao="RI")
    p["30"] = _item(con, p["protocolo_id"], codigo="16.9.30", valor="100,00", quitado=1)
    p["29"] = _item(con, p["protocolo_id"], codigo="16.9.29", valor="90,00", quitado=1)
    p["26"] = _item(con, p["protocolo_id"], codigo="16.9.26", valor="80,00", quitado=1)
    p["39"] = _item(con, p["protocolo_id"], codigo="16.39", valor="5,00", quitado=1,
                    quantidade=10)
    CXP.atender(con, usuario=ESCREVENTE, protocolo=p["numero"], agora=AGORA)
    con.commit()
    return p


# ------------------------------------------------------------ o envelope

def test_o_envelope_do_livro3_com_16_9_26_vai_como_16_9():
    com_subitem = _envelope_do_livro3("16.9.26")
    assert AS.codigo_do_envelope(com_subitem) == "16.9"
    # a base e o caminho (com-valor) são os do item: o TJ acha a faixa por ela
    assert com_subitem == _envelope_do_livro3("16.9")
    assert com_subitem["baseCalculo"] == 123456.0
    assert "quantidade" not in com_subitem
    assert RS.caminho_do_ato(12345600) == AS.caminho_do_ato_do_ri(
        AS.base_calculo_do_selo_ri("16.9", 123456.0))


def test_os_itens_que_nao_sao_subitem_de_faixa_nao_mudam():
    for codigo in ("16.9", "16.22.2", "16.45"):
        assert AS.codigo_do_envelope(_envelope_do_livro3(codigo)) == codigo
    sem_valor = _envelope_do_livro3(" 16.22.2 ", base_calculo_centavos=None)
    assert AS.codigo_do_envelope(sem_valor) == "16.22.2"
    assert sem_valor["quantidade"] == 1


def test_a_certidao_do_livro3_nao_muda():
    for codigo, _ in RS.itens_da_certidao(3):
        assert CXP.subitem_da_faixa(codigo) is None
    env = RS.envelope_da_certidao(escrevente=ESCREVENTE, versao_tabela="v",
                                  registro_numero="9999", codigo="16.24.4.1")
    assert env["codigoTipoAto"] == "16.24.4.1"


# ----------------------------------------------------------- a cobertura

def test_o_ato_do_livro3_que_escolheu_o_16_9_26_e_coberto_por_ele(aparelho):
    con = _casa()
    p = _tres_faixas(con)
    _ato_do_livro3(con, 1, "16.9.26")
    r = AS.selar_o_ato_lavrado(
        _Db(con), "/tmp", tabela="ra_atos", ato_id=1, tipo="R",
        atribuicao="IMOVEL", agora=AGORA, cns=CNS, usuario=ESCREVENTE,
        dados=_envelope_do_livro3("16.9.26"),
        caminho=RS.caminho_do_ato(12345600), referencia="ra_atos:1")
    assert r["selado"] is True, r.get("motivo")
    assert len(aparelho) == 1
    assert AS.codigo_do_envelope(aparelho[0]["dados"]) == "16.9"
    assert _usadas(con, p["26"]) == 1
    assert (_usadas(con, p["30"]), _usadas(con, p["29"]), _usadas(con, p["39"])) == (0, 0, 0)
    item = _banco(con).valor(
        "SELECT item_id FROM cx_selo_coberturas WHERE tabela='ra_atos' AND ato_id=1")
    assert int(item) == p["26"]


def test_o_subitem_do_livro3_vem_de_ra_atos():
    con = _casa()
    _ato_do_livro3(con, 1, "16.9.26")
    _ato_do_ri(con, 1, "16.9.30")
    bd = _banco(con)
    assert AS.subitem_escolhido_do_ato(bd, tabela="ra_atos", ato_id=1,
                                       codigo="16.9",
                                       referencia="ra_atos:1") == "16.9.26"
    # o Livro 2 continua lendo a sua tabela
    assert AS.subitem_escolhido_do_ato(bd, tabela="ri_atos", ato_id=1,
                                       codigo="16.9") == "16.9.30"
    # o arquivamento do Livro 3 não é faixa
    assert AS.subitem_escolhido_do_ato(
        bd, tabela="ra_atos", ato_id=1, codigo=AS.CODIGO_ARQUIVAMENTO_RI,
        referencia=f"ra_atos:1:{AS.CODIGO_ARQUIVAMENTO_RI}:1") is None
    # tabela fora da lista não lê nada
    assert AS.subitem_escolhido_do_ato(bd, tabela="ra_atos; DROP TABLE x",
                                       ato_id=1, codigo="16.9") is None
