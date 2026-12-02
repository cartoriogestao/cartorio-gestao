"""O «a receber pela CRA» — a desistência do banco sem pagamento prévio (T041).

Pedido do titular (02/12/2026): a desistência que o banco pede pela CRA (DP)
não se paga no balcão — o valor vai no arquivo de retorno, posição 467, e o
banco paga pela Central. A trava do caixa (#373) não deixava lavrar, e sem
lavrar não há retorno. Os testes provam:

  * a forma só cabe na desistência do título que veio da CRA com pedido DP;
    no balcão, no pagamento, no cancelamento, no caixa avulso, no protocolo e
    no depósito ela é recusada no SERVIDOR, com a frase do que fazer;
  * o caixa não a conta como dinheiro (espécie, entradas, fechamento sozinho);
  * a desistência lavra, o selo sai coberto e o retorno leva a MESMA custa da
    posição 467 de sempre — e o lançado é essa custa, item por item;
  * a baixa registra data, forma real e comprovante, sem lançar no caixa, e
    confere com o lançado;
  * o estorno do lançamento devolve o devido a posteriori a PENDENTE;
  * os fundos do selo pago a receber só entram no repasse no mês da baixa
    (CNN art. 370, § 2º); os das outras formas não mudam;
  * o gestor do Protesto avisa o recebível parado há mais de 30 dias;
  * a baixa é do oficial e do gerente, e sem CSRF nada se grava.

Dados inventados: título, protocolo, apresentante e pessoas são fictícios.
"""
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ato_selado as AS                       # noqa: E402
import caixa_automacao as CXA                 # noqa: E402
import caixa_depositos as DEP                 # noqa: E402
import caixa_schema as CS                     # noqa: E402
import gestor_protesto as GP                  # noqa: E402
import protesto as PT                         # noqa: E402
import protesto_a_receber_cra as PAR          # noqa: E402
import protesto_retorno as PR                 # noqa: E402
from bd_nativo import banco as nativo         # noqa: E402

SENHA = "Senha#12345"
VIG = 9701
#: A tabela do ensaio de `test_protesto_retorno`: R$ 418,17 cai na 17.4.4, e a
#: retirada com 4 folhas é 75,89 + 35,85 = R$ 111,74.
SERV = ((9774, "17.4.4", "Desistência — faixa 4", "35,85"),
        (9707, "17.7", "Protocolização", "11,96"),
        (9702, "17.2", "Intimação", "10,68"),
        (9710, "17.10.1", "Arquivamento", "26,25"),
        (9709, "17.9", "Folha", "6,75"))
CUSTA_467 = "0000011174"


def _hoje() -> str:
    return date.today().isoformat()


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _texto(html: str) -> str:
    return " ".join(re.sub("<[^>]+>", " ", html).split())


def _tabela(bd) -> None:
    bd.escrever("INSERT INTO cx_vigencias(codigo, descricao, vigente, inicio, fim) "
                "VALUES (%s,'TABELA DE ENSAIO',1,'2026-01-01',NULL)", (VIG,))
    for cod, tj, desc, preco in SERV:
        bd.escrever("INSERT INTO cx_servicos(codigo, codigo_tj, descricao) "
                    "VALUES (%s,%s,%s)", (cod, tj, desc))
        bd.escrever("""INSERT INTO cx_servico_valores(servico, vigencia, emolumentos,
                           ferc, femp, fadep, ferrfis, total)
                       VALUES (%s,%s,%s,'0,00','0,00','0,00','0,00',%s)""",
                    (cod, VIG, preco, preco))
    bd.escrever("INSERT INTO cx_faixas(tabela, vigencia, de, ate, codigo_tj, total) "
                "VALUES (17,%s,'413,48','1.000,00','17.4.4','35,85')", (VIG,))


@pytest.fixture()
def s(cg_casa_logada):
    cg_casa_logada["db"].set_settings({"modulo_protesto_ligado": "1"})
    with cg_casa_logada["db"].transaction() as con:
        bd = nativo(con)
        _tabela(bd)
        bd.escrever("""INSERT INTO cx_caixas(data, operador_nome, aberto_em, situacao)
                       VALUES (%s,'MARIO EXEMPLO DOS SANTOS',%s,'ABERTO')""",
                    (_hoje(), _hoje() + "T08:00:00"))
    return cg_casa_logada


def _titulo(s, n: int, *, origem="CRA", dp=True, situacao="APONTADO") -> int:
    dados = {"especie": "DMI", "numero_titulo": f"ENSAIO/{n}",
             "data_emissao": "2025-12-01", "data_vencimento": "2025-12-20",
             "valor": "418.17", "saldo": "418.17",
             "praca_protesto": "CIDADE EXEMPLO", "tipo_moeda": "1",
             "tipo_protesto": "C", "motivo_protesto": "1",
             "apresentante_codigo": "001", "apresentante_nome": "BANCO FICTICIO",
             "nosso_numero": f"NN{n}",
             "cedente": {"nome": "CREDOR FICTICIO", "documento": "00000000000000"},
             "devedores": [{"nome": "DEVEDOR FICTICIO", "CPF": "00000000000",
                            "enderecos": [{"endereco": "Rua Exemplo, 1",
                                           "bairro": "Centro",
                                           "cidade": "Cidade Exemplo", "uf": "MA"}]}]}
    with s["db"].transaction() as con:
        tid = PT.cadastrar_titulo(con, dados, origem=origem,
                                  origem_chave=f"ENSAIO:{n}", agora=_hoje() + "T09:00:00")
        bd = nativo(con)
        bd.escrever("UPDATE pt_titulos SET situacao=%s, protocolo=%s WHERE id=%s",
                    (situacao, f"99120{n:05d}", tid))
        bd.escrever("""INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
                           origem, criado_em)
                       VALUES (%s,'APONTAMENTO',%s,'{}','MANUAL',%s)""",
                    (tid, _hoje(), _hoje() + "T09:00:00"))
        if dp:
            cid = bd.escrever(
                """INSERT INTO pt_cra_consultas(tipo, operacao, pedida_em, resultado)
                   VALUES ('DP','CONSULTA',%s,'OK') RETURNING id""",
                (_hoje() + "T08:00:00",))[0]["id"]
            bd.escrever(
                """INSERT INTO pt_cra_pedidos(consulta_id, tipo, chave, protocolo,
                       numero_titulo, titulo_id, estado, recebido_em)
                   VALUES (%s,'DP',%s,%s,%s,%s,'PENDENTE',%s)""",
                (cid, f"DP:ENSAIO:{n}", f"99120{n:05d}", f"ENSAIO/{n}", tid,
                 _hoje() + "T08:00:00"))
    return tid


def _lancar(s, tid, *, ato="DESISTENCIA", forma="A_RECEBER_CRA", cliente=None):
    from selador_de_bancada import ligar_o_selador
    c = cliente or s["c"]
    ficha = c.get(f"/protesto/{tid}").get_data(as_text=True)
    with ligar_o_selador(s, protocolo_pago=False):
        r = c.post(f"/protesto/{tid}/lancar", data={
            "csrf_token": _token(ficha), "ato": ato,
            "motivo": "Desistência pedida pelo apresentante pela CRA.",
            "cobrar": "9774", "forma_pagamento": forma}, follow_redirects=True)
    return _texto(r.get_data(as_text=True))


def _um(s, sql, args=()):
    with s["db"].connect() as con:
        return nativo(con).um(sql, args)


def _ler(s, sql, args=()):
    with s["db"].connect() as con:
        return nativo(con).ler(sql, args)


# --------------------------------------------------- 1. só na desistência da CRA


def test_a_ficha_so_oferece_a_forma_na_desistencia_da_cra_com_dp(s):
    com_dp = _titulo(s, 1)
    sem_dp = _titulo(s, 2, dp=False)
    balcao = _titulo(s, 3, origem="MANUAL", dp=False)
    with s["db"].connect() as con:
        assert PAR.pode_usar(con, com_dp)
        assert not PAR.pode_usar(con, sem_dp)
        assert not PAR.pode_usar(con, balcao)
    assert 'value="A_RECEBER_CRA"' in s["c"].get(f"/protesto/{com_dp}").get_data(as_text=True)
    assert 'value="A_RECEBER_CRA"' not in s["c"].get(f"/protesto/{sem_dp}").get_data(as_text=True)


@pytest.mark.parametrize("origem,dp,frase", [
    ("MANUAL", False, "não veio pela CRA"),
    ("CRA", False, "não tem pedido de desistência da CRA"),
])
def test_a_desistencia_fora_da_cra_ou_sem_dp_e_recusada_no_servidor(s, origem, dp, frase):
    """Mesmo forjando o formulário (a ficha não oferece a opção), o servidor
    recusa, e a desistência não fica lavrada."""
    tid = _titulo(s, 10, origem=origem, dp=dp)
    txt = _lancar(s, tid)
    assert frase in txt
    assert _um(s, "SELECT situacao FROM pt_titulos WHERE id=%s", (tid,))["situacao"] == "APONTADO"
    assert not _ler(s, "SELECT id FROM cx_lancamentos WHERE forma_pagamento='A_RECEBER_CRA'")


@pytest.mark.parametrize("ato", ["PAGAMENTO", "CANCELAMENTO"])
def test_pagamento_e_cancelamento_recusam_a_forma_antes_de_lavrar(s, ato):
    tid = _titulo(s, 20)
    txt = _lancar(s, tid, ato=ato)
    assert "só serve para a desistência pedida pelo banco" in txt
    assert not _ler(s, "SELECT id FROM pt_atos WHERE titulo_id=%s AND tipo=%s", (tid, ato))
    assert not _ler(s, "SELECT id FROM cx_lancamentos")


def test_o_dominio_recusa_a_forma_em_qualquer_cobranca_fora_da_desistencia(s):
    tid = _titulo(s, 30)
    with s["db"].transaction() as con:
        ato = nativo(con).um("SELECT id FROM pt_atos WHERE titulo_id=%s", (tid,))["id"]
        caixa = nativo(con).um("SELECT id FROM cx_caixas")["id"]
        # o apontamento do título da CRA com DP: não é a desistência
        with pytest.raises(AS.AtoError, match="só vale na desistência"):
            AS.cobrar(con, tabela="pt_atos", ato_id=ato, servico=9707,
                      agora=_hoje() + "T10:00:00", hoje=_hoje(), hora="10:00",
                      caixa_id=caixa, forma_pagamento="A_RECEBER_CRA")
        # outra atribuição
        assert "não é de ato do Protesto" in PAR.motivo_da_recusa(
            con, tabela="nt_atos", ato_id=1)
        # o item do protocolo do balcão e o depósito
        with pytest.raises(CS.CaixaError, match="desistência"):
            CS.cobrar_item_do_protocolo(con, 1, caixa_id=caixa, agora="x", hoje=_hoje(),
                                        hora="10:00", forma_pagamento="A_RECEBER_CRA")
        with pytest.raises(ValueError, match="desistência"):
            DEP.criar(con, valor_centavos=1000, depositante="CLIENTE FICTICIO",
                      agora=_hoje() + "T10:00:00", forma_pagamento="a_receber_cra")
    assert "A_RECEBER_CRA" not in CS.FORMAS_DO_BALCAO


def test_o_caixa_avulso_nao_lanca_a_forma(s):
    c = s["c"]
    tela = c.get("/caixa").get_data(as_text=True)
    assert 'value="A_RECEBER_CRA"' not in tela
    r = c.post("/caixa", data={"csrf_token": _token(tela), "acao": "lancar",
                               "natureza": "RECEBIMENTO", "descricao": "Avulso",
                               "valor": "10,00", "forma_pagamento": "A_RECEBER_CRA"},
               follow_redirects=True)
    assert "Lançamento não feito" in _texto(r.get_data(as_text=True))
    assert not _ler(s, "SELECT id FROM cx_lancamentos")


# ------------------------------------------------- 2. não é dinheiro na gaveta


def test_o_caixa_nao_conta_a_forma_como_dinheiro():
    linhas = [{"sentido": "ENTRADA", "valor": "10,00", "forma_pagamento": "DINHEIRO"},
              {"sentido": "ENTRADA", "valor": "35,85", "forma_pagamento": "A_RECEBER_CRA"},
              {"sentido": "ENTRADA", "valor": "5,00", "forma_pagamento": "PIX"}]
    r = CS.resumo_caixa(linhas, "0,00")
    assert r["em_especie"] == 1000
    assert r["entradas"] == 1500
    assert r["saldo"] == 1500
    assert r["a_receber"] == 3585
    assert r["por_forma"]["A_RECEBER_CRA"] == 3585
    # o fechamento automático não pede contagem por causa dele
    assert "A_RECEBER_CRA" in CXA.FORMAS_ELETRONICAS


# ------------------------------- 3. lavra, sela, e o retorno leva a mesma custa


def _desistida_pela_cra(s, n=40) -> tuple[int, int]:
    tid = _titulo(s, n)
    txt = _lancar(s, tid)
    ato = _um(s, """SELECT id, selo, COALESCE(cancelado,0) AS cancelado FROM pt_atos
                     WHERE titulo_id=%s AND tipo='DESISTENCIA'""", (tid,))
    assert ato and not ato["cancelado"], txt[:2000]
    return tid, int(ato["id"])


#: A custa do retorno do ensaio, item por item: 75,89 + 35,85 = 111,74.
ITENS_DO_RETORNO = {"17.7": 1196, "17.2": 1068, "17.10.1": 2625, "17.9": 2700,
                    "17.4.4": 3585}


def _lancados(s, ato) -> dict[str, dict]:
    """Os lançamentos da desistência, pelo código do item."""
    saida = {}
    for lan in _ler(s, "SELECT * FROM cx_lancamentos WHERE origem_chave LIKE %s "
                       "ORDER BY id", (f"pt_atos:{ato}:%",)):
        servico = int(lan["origem_chave"].split(":")[2].split("#")[0])
        cod = _um(s, "SELECT codigo_tj FROM cx_servicos WHERE codigo=%s", (servico,))
        saida[cod["codigo_tj"]] = dict(lan)
    return saida


def test_a_desistencia_da_cra_lavra_sela_e_o_retorno_leva_a_custa_de_sempre(s):
    tid, ato = _desistida_pela_cra(s)
    assert _um(s, "SELECT situacao FROM pt_titulos WHERE id=%s", (tid,))["situacao"] == "DESISTIDO"
    # O LANÇADO É A CUSTA DO RETORNO, item por item, e não só a faixa.
    lancados = _lancados(s, ato)
    assert {k: CS.centavos(v["valor"]) for k, v in lancados.items()} == ITENS_DO_RETORNO
    assert {v["forma_pagamento"] for v in lancados.values()} == {"A_RECEBER_CRA"}
    with s["db"].connect() as con:
        itens = PAR.itens_da_retirada(con, ato_id=ato)
    assert {i["codigo_tj"]: i["total_centavos"] for i in itens} == ITENS_DO_RETORNO
    assert {i["codigo_tj"]: i["quantidade"] for i in itens}["17.9"] == PR.FOLHAS_DA_RETIRADA_NO_RETORNO
    # o selo coberto pelo recebível, e não pela falta dele
    cob = _um(s, "SELECT * FROM cx_selo_coberturas WHERE tabela='pt_atos' AND ato_id=%s", (ato,))
    assert cob and cob["forma"] == AS.FORMA_A_RECEBER_CRA
    assert int(cob["lancamento_id"]) in {int(v["id"]) for v in lancados.values()}
    # a trava do caixa do domínio passa com o lançamento do ato
    with s["db"].connect() as con:
        assert PT.tem_pagamento_no_caixa(con, ato)

    # O mesmo título, desistido sem caixa nenhum, para comparar a posição 467.
    outro = _titulo(s, 41, dp=False)
    with s["db"].transaction() as con:
        PT.lancar_desistencia(con, outro, motivo="Credor desistiu.",
                              agora=_hoje() + "T11:00:00")
        r = PR.gerar(con, apresentante_codigo="001", dia=_hoje(),
                     agora=_hoje() + "T11:30:00", tipos=("SDTBFORTP",))
    with s["db"].connect() as con:
        bd = nativo(con)
        retorno = bd.um("""SELECT r.conteudo FROM pt_retornos r
                              JOIN pt_atos a ON a.retorno_id = r.id WHERE a.id=%s""", (ato,))
        linhas = [x for x in retorno["conteudo"].replace("\r", "").split("\n")
                  if x[:1] == "1"]
        assert len(linhas) == 2
        assert {x[457] for x in linhas} == {"3"}
        assert {x[466:476] for x in linhas} == {CUSTA_467}
        a = bd.um("""SELECT a.*, t.valor_centavos, t.numero_titulo, t.protocolo
                       FROM pt_atos a JOIN pt_titulos t ON t.id=a.titulo_id
                      WHERE a.id=%s""", (ato,))
        assert PR._custa_da_retirada(con, dict(a)) == CUSTA_467
        item = PAR.recebiveis(con, hoje=_hoje())["abertos"]
    assert r is not None
    assert len(item) == 1 and item[0]["ato_id"] == ato
    # o lançado e o retorno não divergem
    assert item[0]["valor_centavos"] == item[0]["custa_no_retorno"] == int(CUSTA_467)
    # a lista e o caixa mostram o recebível
    lista = _texto(s["c"].get("/protesto/a-receber-cra").get_data(as_text=True))
    assert "ENSAIO/40" in lista and "111,74" in lista
    caixa = _texto(s["c"].get("/caixa").get_data(as_text=True))
    assert "111,74" in caixa


# ------------------------------------------------------------- 4. a baixa


def _baixa(s, ato, cliente=None, **campos):
    c = cliente or s["c"]
    tela = c.get("/protesto/a-receber-cra").get_data(as_text=True)
    dados = {"csrf_token": _token(tela), "recebido_em": _hoje(),
             "forma": "TRANSFERENCIA", "comprovante": "TED 000123 do extrato"}
    dados.update(campos)
    return c.post(f"/protesto/a-receber-cra/{ato}/baixa", data=dados,
                  follow_redirects=True)


def test_a_baixa_registra_data_forma_e_comprovante_sem_lancar_no_caixa(s):
    _tid, ato = _desistida_pela_cra(s)
    antes = len(_ler(s, "SELECT id FROM cx_lancamentos"))
    txt = _texto(_baixa(s, ato, comprovante="ok").get_data(as_text=True))
    assert "Identifique o comprovante" in txt
    amanha = (date.today() + timedelta(days=1)).isoformat()
    txt = _texto(_baixa(s, ato, recebido_em=amanha).get_data(as_text=True))
    assert "não pode ser depois de hoje" in txt
    txt = _texto(_baixa(s, ato, forma="CHEQUE").get_data(as_text=True))
    assert "Diga a forma" in txt
    assert not _ler(s, "SELECT id FROM pt_cra_recebimentos")

    txt = _texto(_baixa(s, ato).get_data(as_text=True))
    assert "Baixa registrada" in txt
    b = _um(s, "SELECT * FROM pt_cra_recebimentos WHERE ato_id=%s", (ato,))
    assert b["recebido_em"] == _hoje() and b["forma_pagamento"] == "TRANSFERENCIA"
    assert b["valor_lancado_centavos"] == b["valor_centavos"] == int(CUSTA_467)
    assert b["registrado_por"] == "MARIO EXEMPLO DOS SANTOS"
    assert len(_ler(s, "SELECT id FROM cx_lancamentos")) == antes
    with s["db"].connect() as con:
        dados = PAR.recebiveis(con, hoje=_hoje())
    assert dados["abertos"] == [] and dados["recebidos"][0]["ato_id"] == ato
    assert "já tem baixa" in _texto(_baixa(s, ato).get_data(as_text=True))
    assert _ler(s, "SELECT id FROM audit_logs WHERE action='PROTESTO_CRA_A_RECEBER_BAIXA'")

    # recebível com baixa não se estorna: o dinheiro entrou
    lan = _um(s, "SELECT id FROM cx_lancamentos WHERE forma_pagamento='A_RECEBER_CRA'")
    tela = s["c"].get("/caixa").get_data(as_text=True)
    r = s["c"].post("/caixa", data={"csrf_token": _token(tela), "acao": "estornar",
                                    "lancamento_id": str(lan["id"]), "motivo": "teste"},
                    follow_redirects=True)
    assert "o estorno não cabe" in _texto(r.get_data(as_text=True))
    assert not _um(s, "SELECT estornado FROM cx_lancamentos WHERE id=%s", (lan["id"],))["estornado"]


def test_a_baixa_casa_com_o_lancado_que_e_a_custa_do_retorno(s):
    _tid, ato = _desistida_pela_cra(s)
    with s["db"].transaction() as con:
        PR.gerar(con, apresentante_codigo="001", dia=_hoje(),
                 agora=_hoje() + "T11:30:00", tipos=("SDTBFORTP",))
    with s["db"].connect() as con:
        item = PAR.recebiveis(con, hoje=_hoje())["abertos"][0]
    assert item["custa_no_retorno"] == item["valor_centavos"] == int(CUSTA_467)
    # valor diferente do lançado só com o porquê
    txt = _texto(_baixa(s, ato, valor="100,00").get_data(as_text=True))
    assert "não confere com o lançado" in txt
    assert not _ler(s, "SELECT id FROM pt_cra_recebimentos")
    _baixa(s, ato)
    assert _um(s, "SELECT valor_centavos FROM pt_cra_recebimentos")["valor_centavos"] == int(CUSTA_467)


# ------------------------------------------- 5. o estorno devolve o devido


def _estornar(s, lancamento_id, motivo="Lançado no título errado."):
    tela = s["c"].get("/caixa").get_data(as_text=True)
    return s["c"].post("/caixa", data={"csrf_token": _token(tela), "acao": "estornar",
                                       "lancamento_id": str(lancamento_id),
                                       "motivo": motivo}, follow_redirects=True)


def test_a_retirada_fecha_o_devido_e_o_estorno_devolve_todos_os_itens(s):
    """O devido a posteriori da protocolização e da intimação é da custa da
    retirada: a desistência «a receber» o fecha pelo lançamento do mesmo item
    (sem cobrar duas vezes), e o estorno de cada item o devolve a PENDENTE."""
    tid = _titulo(s, 60)
    with s["db"].transaction() as con:
        bd = nativo(con)
        apont = bd.um("SELECT id FROM pt_atos WHERE titulo_id=%s AND tipo='APONTAMENTO'", (tid,))
        for servico in (9707, 9702):
            bd.escrever(
                """INSERT INTO pt_emolumentos_diferidos(titulo_id, ato_id, tipo_ato, servico,
                       data_do_ato, situacao, criado_em)
                   VALUES (%s,%s,'APONTAMENTO',%s,%s,'PENDENTE',%s)""",
                (tid, apont["id"], servico, _hoje(), _hoje() + "T09:00:00"))
    txt = _lancar(s, tid)
    ato = _um(s, "SELECT id FROM pt_atos WHERE titulo_id=%s AND tipo='DESISTENCIA' "
                 "AND COALESCE(cancelado,0)=0", (tid,))
    assert ato, txt[:2000]
    ato = int(ato["id"])
    lancados = _lancados(s, ato)
    assert sum(CS.centavos(v["valor"]) for v in lancados.values()) == int(CUSTA_467)
    # nenhum lançamento a mais pelo devido: só os da desistência
    assert len(_ler(s, "SELECT id FROM cx_lancamentos")) == len(ITENS_DO_RETORNO)
    devidos = {d["servico"]: d for d in _ler(s, "SELECT * FROM pt_emolumentos_diferidos")}
    assert {d["situacao"] for d in devidos.values()} == {"COBRADO"}
    assert int(devidos[9707]["lancamento_id"]) == int(lancados["17.7"]["id"])
    assert int(devidos[9702]["lancamento_id"]) == int(lancados["17.2"]["id"])
    assert {int(d["cobrado_no_ato_id"]) for d in devidos.values()} == {ato}

    for lan in lancados.values():
        _estornar(s, lan["id"])
    assert all(x["estornado"] for x in _ler(
        s, "SELECT estornado FROM cx_lancamentos WHERE forma_pagamento='A_RECEBER_CRA'"))
    for d in _ler(s, "SELECT * FROM pt_emolumentos_diferidos"):
        assert d["situacao"] == "PENDENTE"
        assert d["lancamento_id"] is None and d["cobrado_no_ato_id"] is None
    # e o recebível sai da lista: o lançamento estornado não é dívida da CRA
    with s["db"].connect() as con:
        assert PAR.recebiveis(con, hoje=_hoje())["abertos"] == []
    logs = _ler(s, "SELECT details FROM audit_logs WHERE action='CAIXA_ESTORNO'")
    assert sum('"devidos_devolvidos": 1' in str(x["details"]) for x in logs) == 2


def test_o_estorno_de_outra_forma_tambem_devolve_o_devido(s):
    """Decisão do titular (02/12/2026): o estorno devolve o devido que o
    lançamento fechou, em qualquer forma de pagamento."""
    tid = _titulo(s, 61, origem="MANUAL", dp=False)
    with s["db"].transaction() as con:
        bd = nativo(con)
        apont = bd.um("SELECT id FROM pt_atos WHERE titulo_id=%s", (tid,))
        caixa = bd.um("SELECT id FROM cx_caixas")["id"]
        lan = AS.cobrar(con, tabela="pt_atos", ato_id=apont["id"], servico=9707,
                        agora=_hoje() + "T10:00:00", hoje=_hoje(), hora="10:00",
                        caixa_id=caixa, forma_pagamento="DINHEIRO")["lancamento_id"]
        bd.escrever(
            """INSERT INTO pt_emolumentos_diferidos(titulo_id, ato_id, tipo_ato, servico,
                   data_do_ato, situacao, cobrado_no_ato_id, lancamento_id,
                   data_da_tabela, cobrado_em, cobrado_por, criado_em)
               VALUES (%s,%s,'APONTAMENTO',9707,%s,'COBRADO',%s,%s,%s,%s,'MARIO',%s)""",
            (tid, apont["id"], _hoje(), apont["id"], lan, _hoje(),
             _hoje() + "T10:00:00", _hoje() + "T09:00:00"))
    _estornar(s, lan)
    d = _um(s, "SELECT * FROM pt_emolumentos_diferidos")
    assert d["situacao"] == "PENDENTE" and d["lancamento_id"] is None


# ------------------------------- os fundos só no repasse depois da baixa


def _selo(s, numero, *, ato_id, usado_em):
    """O selo do ato, com fundos que se leem (Emol 100,00 + fundos = 111,74)."""
    texto = (f"Poder Judiciário – TJMA. Selo: {numero}, 20/11/2026 10:00:00, Ato: 17.4.4, "
             "Total R$ 111,74 Emol R$ 100,00 FERC R$ 3,00 FADEP R$ 4,00 FEMP R$ 2,00 "
             "FERRFIS R$ 2,74 Consulte em https://selo.exemplo.invalid")
    with s["db"].transaction() as con:
        bd = nativo(con)
        bd.escrever("DELETE FROM sd_selos WHERE tabela='pt_atos' AND ato_id=%s", (ato_id,))
        bd.escrever(
            """INSERT INTO sd_selos (numero, texto, atribuicao, referencia, ambiente,
                   obtido_em, usado_em, tabela, ato_id)
               VALUES (%s,%s,'PROTESTO',%s,'PRODUCAO',%s,%s,'pt_atos',%s)""",
            (numero, texto, f"pt_atos {ato_id}", usado_em, usado_em, ato_id))


def _fundos(s, comp):
    import despesas_portal_selo as DPS
    import gestor_financeiro as GF
    import livro_diario as LD
    ano, mes = (int(x) for x in comp.split("-"))
    ultimo = (date(ano + mes // 12, mes % 12 + 1, 1) - timedelta(days=1)).isoformat()
    with s["db"].connect() as con:
        livro = LD.apurar(con, comp)
        return {"livro": livro["fundos"]["FERC"],
                "receita": livro["receita_bruta"],
                "gestor": GF.apurar_mes(con, ano, mes)["selos"]["fundos"]["FERC"],
                "guia": DPS.esperado_dos_selos(con, {"inicio": f"{comp}-01",
                                                     "fim": ultimo, "fundo": "FERC"})}


def _dois_selos(s):
    """O selo da desistência «a receber» e o de outra desistência (sem o
    recebível), os dois usados no mês passado."""
    _tid, ato = _desistida_pela_cra(s)
    outro = _titulo(s, 70, dp=False)
    with s["db"].transaction() as con:
        PT.lancar_desistencia(con, outro, motivo="Credor desistiu.",
                              agora=_hoje() + "T11:00:00")
    ato_outro = int(_um(s, "SELECT id FROM pt_atos WHERE titulo_id=%s AND tipo='DESISTENCIA'",
                        (outro,))["id"])
    passado = (date.today().replace(day=1) - timedelta(days=1))
    _selo(s, "SELOAR000000000000000001", ato_id=ato, usado_em=f"{passado}T10:00:00")
    _selo(s, "SELOOUT00000000000000001", ato_id=ato_outro, usado_em=f"{passado}T10:00:00")
    return ato, passado.isoformat()[:7], _hoje()[:7]


def test_os_fundos_do_a_receber_so_entram_no_repasse_no_mes_da_baixa(s):
    ato, passado, este = _dois_selos(s)
    # antes da baixa: só o fundo do outro, no mês do uso; a receita dos dois
    assert _fundos(s, passado) == {"livro": 300, "receita": 20000, "gestor": 3.0, "guia": 300}
    assert _fundos(s, este)["livro"] == 0 and _fundos(s, este)["gestor"] == 0.0
    # a baixa, hoje: o fundo entra no mês da baixa, e o do outro não se move
    assert "Baixa registrada" in _texto(_baixa(s, ato).get_data(as_text=True))
    assert _fundos(s, passado) == {"livro": 300, "receita": 20000, "gestor": 3.0, "guia": 300}
    agora = _fundos(s, este)
    assert agora["livro"] == 300 and agora["gestor"] == 3.0 and agora["guia"] == 300
    assert agora["receita"] == 0          # a receita ficou no mês do ato
    import livro_diario as LD
    with s["db"].connect() as con:
        dia = next(d for d in LD.apurar(con, este)["dias"] if d["dia"] == _hoje())
    assert [x["selo"] for x in dia["fundos_da_baixa"]] == ["SELOAR000000000000000001"]


def test_o_estorno_antes_da_baixa_nao_gera_repasse(s):
    ato, passado, este = _dois_selos(s)
    for lan in _lancados(s, ato).values():
        _estornar(s, lan["id"])
    assert _fundos(s, passado)["livro"] == 300
    assert _fundos(s, este)["livro"] == 0
    assert "não tem valor a receber" in _texto(_baixa(s, ato).get_data(as_text=True))


# ---------------------------------------------- 6. o aviso de 30 dias


def test_o_gestor_avisa_o_recebivel_parado_ha_mais_de_30_dias(s):
    _tid, ato = _desistida_pela_cra(s)
    dia = date.today()
    with s["db"].connect() as con:
        assert GP._cra_a_receber_vencido(con, dia + timedelta(days=30)) == []
        achados = [a for a in GP.conferir(con, dia + timedelta(days=31))
                   if a["regra"] == "PROTESTO_CRA_A_RECEBER"]
    assert len(achados) == 1
    a = achados[0]
    assert a["chave"] == f"PT_A_RECEBER:{ato}"
    assert a["gravidade"] == "ATENCAO" and "31 dias" in a["titulo"]
    assert a["prazo"] == (dia + timedelta(days=30)).isoformat()
    assert "PROTESTO_CRA_A_RECEBER" in GP.ROTULOS
    assert "PROTESTO_CRA_A_RECEBER" in GP.REGRAS_SEM_TAREFA
    # com a baixa, o aviso some
    _baixa(s, ato)
    with s["db"].connect() as con:
        assert GP._cra_a_receber_vencido(con, dia + timedelta(days=60)) == []


# ------------------------------------------------- 7. papel e CSRF


def test_a_baixa_e_do_oficial_e_do_gerente_e_pede_csrf(s):
    from conftest import cg_login
    _tid, ato = _desistida_pela_cra(s)
    # sem token: nada se grava
    r = s["c"].post(f"/protesto/a-receber-cra/{ato}/baixa",
                    data={"recebido_em": _hoje(), "forma": "PIX",
                          "comprovante": "PIX E2E000000"})
    assert r.status_code == 400
    # o balcão vê a lista, mas não dá baixa
    s["db"].create_user("carla", "CARLA EXEMPLO", SENHA, "USER")
    c = s["app"].test_client()
    cg_login(c, "carla", SENHA)
    tela = c.get("/protesto/a-receber-cra")
    assert tela.status_code == 200
    assert "Registrar a baixa" not in tela.get_data(as_text=True)
    r = c.post(f"/protesto/a-receber-cra/{ato}/baixa",
               data={"csrf_token": _token(tela.get_data(as_text=True)),
                     "recebido_em": _hoje(), "forma": "PIX",
                     "comprovante": "PIX E2E000000"})
    assert r.status_code == 403
    assert not _ler(s, "SELECT id FROM pt_cra_recebimentos")
    # o gerente dá
    s["db"].create_user("beatriz", "BEATRIZ EXEMPLO", SENHA, "MANAGER")
    g = s["app"].test_client()
    cg_login(g, "beatriz", SENHA)
    assert "Baixa registrada" in _texto(_baixa(s, ato, cliente=g).get_data(as_text=True))
