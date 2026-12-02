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
    posição 467 de sempre;
  * a baixa registra data, forma real e comprovante, sem lançar no caixa;
  * o estorno do lançamento devolve o devido a posteriori a PENDENTE;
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


def test_a_desistencia_da_cra_lavra_sela_e_o_retorno_leva_a_custa_de_sempre(s):
    tid, ato = _desistida_pela_cra(s)
    assert _um(s, "SELECT situacao FROM pt_titulos WHERE id=%s", (tid,))["situacao"] == "DESISTIDO"
    lan = _um(s, "SELECT * FROM cx_lancamentos WHERE origem_chave LIKE %s",
              (f"pt_atos:{ato}:%",))
    assert lan["forma_pagamento"] == "A_RECEBER_CRA" and lan["valor"] == "35,85"
    # o selo coberto pelo recebível, e não pela falta dele
    cob = _um(s, "SELECT * FROM cx_selo_coberturas WHERE tabela='pt_atos' AND ato_id=%s", (ato,))
    assert cob and cob["forma"] == AS.FORMA_A_RECEBER_CRA
    assert int(cob["lancamento_id"]) == int(lan["id"])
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
    assert item[0]["valor_centavos"] == 3585
    assert item[0]["custa_no_retorno"] == 11174
    # a lista e o caixa mostram o recebível
    lista = _texto(s["c"].get("/protesto/a-receber-cra").get_data(as_text=True))
    assert "ENSAIO/40" in lista and "111,74" in lista
    caixa = _texto(s["c"].get("/caixa").get_data(as_text=True))
    assert "35,85" in caixa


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
    assert b["valor_lancado_centavos"] == 3585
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


def test_a_baixa_sem_valor_usa_a_custa_que_o_retorno_levou(s):
    _tid, ato = _desistida_pela_cra(s)
    with s["db"].transaction() as con:
        PR.gerar(con, apresentante_codigo="001", dia=_hoje(),
                 agora=_hoje() + "T11:30:00", tipos=("SDTBFORTP",))
    _baixa(s, ato)
    assert _um(s, "SELECT valor_centavos FROM pt_cra_recebimentos")["valor_centavos"] == 11174


# ------------------------------------------- 5. o estorno devolve o devido


def test_o_estorno_devolve_o_devido_a_pendente(s):
    _tid, ato = _desistida_pela_cra(s)
    lan = _um(s, "SELECT id FROM cx_lancamentos WHERE forma_pagamento='A_RECEBER_CRA'")
    with s["db"].transaction() as con:
        bd = nativo(con)
        apont = bd.um("SELECT id, titulo_id FROM pt_atos WHERE tipo='APONTAMENTO'")
        bd.escrever(
            """INSERT INTO pt_emolumentos_diferidos(titulo_id, ato_id, tipo_ato, servico,
                   data_do_ato, situacao, cobrado_no_ato_id, lancamento_id,
                   data_da_tabela, cobrado_em, cobrado_por, criado_em)
               VALUES (%s,%s,'APONTAMENTO',9707,%s,'COBRADO',%s,%s,%s,%s,'MARIO',%s)""",
            (apont["titulo_id"], apont["id"], _hoje(), ato, lan["id"], _hoje(),
             _hoje() + "T10:00:00", _hoje() + "T09:00:00"))
    tela = s["c"].get("/caixa").get_data(as_text=True)
    s["c"].post("/caixa", data={"csrf_token": _token(tela), "acao": "estornar",
                                "lancamento_id": str(lan["id"]),
                                "motivo": "Lançado no título errado."},
                follow_redirects=True)
    assert _um(s, "SELECT estornado FROM cx_lancamentos WHERE id=%s", (lan["id"],))["estornado"]
    d = _um(s, "SELECT * FROM pt_emolumentos_diferidos")
    assert d["situacao"] == "PENDENTE"
    assert d["lancamento_id"] is None and d["cobrado_no_ato_id"] is None
    # e o recebível sai da lista: o lançamento estornado não é dívida da CRA
    with s["db"].connect() as con:
        assert PAR.recebiveis(con, hoje=_hoje())["abertos"] == []
    log = _um(s, "SELECT details FROM audit_logs WHERE action='CAIXA_ESTORNO' "
                 "ORDER BY id DESC LIMIT 1")
    assert '"devidos_devolvidos": 1' in str(log["details"])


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
