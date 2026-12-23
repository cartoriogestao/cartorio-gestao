"""O mesmo boleto da Parcela não vira duas receitas no caixa (G020, tarefa 846).

Novembro/2026: em três protocolos o cliente pagou o boleto da Parcela, a
escrevente deu baixa nos itens à mão como «Boleto» e cadastrou também um
depósito prévio do mesmo boleto; a automação viu, não lançou, e gravou o mesmo
aviso a cada 30 minutos sem avisar ninguém. E o uso automático do depósito não
gerava o lançamento de receita que o uso à mão gera.

Dados fictícios; a Parcela não é chamada (a resposta do banco é gravada direto).
"""
from datetime import date, datetime, timedelta, timezone

import pytest

import caixa_depositos as DEP
import caixa_protocolo as CXP
import cobranca as CB
import gestor_financeiro as GF
from bd_nativo import banco
from caixa_schema import CaixaError, cobrar_item_do_protocolo

AGORA = datetime(2026, 11, 12, 15, 30, tzinfo=timezone(timedelta(hours=-3)))
PAGADOR = {"nome": "Cliente Ficticio", "documento": "00000000191", "logradouro": "Rua Um",
           "numero": "1", "bairro": "Centro", "cidade": "Cidade Exemplo", "uf": "MA",
           "cep": "65000000"}
ATENDENTE = "Atendente Ficticia"


@pytest.fixture(autouse=True)
def _versao_instalada_antes(cg_casa_logada):
    """O corte das tarefas (a instalação da versão) antes dos dias fictícios."""
    _corte(cg_casa_logada["db"], "2026-11-01T00:00:00")


def _corte(db, quando):
    with db.transaction() as con:
        banco(con).escrever("UPDATE settings SET value = %s WHERE key = %s",
                            (quando, CB.CORTE_DAS_TAREFAS))


def _protocolo(bd, numero="2026.11.90001", itens=(5000, 7345)):
    p = bd.escrever("""INSERT INTO cx_protocolos (numero, data_abertura, interessado, criado_em, pronto_para_lavrar)
                       VALUES (%s, '2026-11-10', 'Cliente Ficticio', %s, 1) RETURNING id""",
                    (numero, AGORA.isoformat()))[0]["id"]
    ids = [bd.escrever("""INSERT INTO cx_protocolo_atos (protocolo_id, descricao, valor_total)
                          VALUES (%s, 'Servico ficticio', %s) RETURNING id""",
                       (p, CB.reais(v)))[0]["id"] for v in itens]
    return int(p), [int(i) for i in ids]


def _cobranca(con, protocolo_id, *, valor=12345, situacao=CB.ABERTA, forma="BOLETO",
              data="2026-11-12"):
    i = CB.cadastrar(con, agora=AGORA, por=ATENDENTE, banco_codigo=CB.PARCELA,
                     ambiente="sandbox", protocolo_id=protocolo_id, valor_centavos=valor,
                     vencimento="2026-11-20", pagador=PAGADOR, mensagem="Servico ficticio")
    CB.gravar_resposta(con, i, {"banco_id": f"link-ficticio-{protocolo_id}",
                                "situacao": CB.ABERTA}, por="automacao", agora=AGORA)
    if situacao == CB.RECEBIDA:
        # Paga e ainda fora do caixa: a gravação da resposta já lançaria.
        _pagar(con, i, valor=valor, forma=forma, data=data)
    return i


def _pagar(con, i, *, valor=12345, forma="BOLETO", data="2026-11-12"):
    banco(con).escrever("""UPDATE cb_cobrancas SET situacao = 'RECEBIDA', valor_recebido = %s,
                               forma_recebida = %s, data_pagamento = %s WHERE id = %s""",
                        (valor, forma, data, i))


def _link_expirado(con, i, *, vence_em=10):
    """O link da Parcela expirou (BAIXADA), e o boleto gerado nele segue valendo."""
    banco(con).escrever("UPDATE cb_cobrancas SET situacao = 'BAIXADA', vencimento = %s "
                        "WHERE id = %s",
                        ((date.today() + timedelta(days=vence_em)).isoformat(), i))


def _gaveta(bd, operador=ATENDENTE, data="2026-11-12"):
    return int(bd.escrever("""INSERT INTO cx_caixas (data, operador_nome, aberto_em)
                              VALUES (%s, %s, %s) RETURNING id""",
                           (data, operador, AGORA.isoformat()))[0]["id"])


def _atendente(db):
    db.create_user("atendente", ATENDENTE, "Senha#12345", "USER")
    with db.connect() as con:
        return int(banco(con).valor("SELECT id FROM users WHERE username = 'atendente'"))


# ------------------------------------------------------------ 1. baixa à mão
#
# Ajuste do titular (03/12/2026): a baixa à mão do boleto da Parcela continua
# possível, para o ato não esperar a compensação; ela fica LIGADA à cobrança,
# «informada, aguardando compensação», e não se cadastra depósito paralelo.

def _baixar(con, item, gaveta, forma="BOLETO", **kw):
    return cobrar_item_do_protocolo(con, item, caixa_id=gaveta, agora=AGORA.isoformat(),
                                    hoje="2026-11-12", hora="15:00", forma_pagamento=forma,
                                    usuario=ATENDENTE, **kw)


def _informada(db):
    """O CG12 depois do ajuste: boleto em aberto, os itens baixados à mão."""
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        i = _cobranca(con, pid)
        gaveta = _gaveta(bd)
        feitos = [_baixar(con, item, gaveta) for item in itens]
        CXP.atualizar_situacao(con, pid)
    return i, pid, itens, feitos


def test_baixa_manual_do_boleto_fica_ligada_a_cobranca_aguardando_compensacao(cg_casa_logada):
    db = cg_casa_logada["db"]
    i, pid, itens, feitos = _informada(db)
    assert all(f["cobranca"] for f in feitos)
    with db.connect() as con:
        bd = banco(con)
        c = CB.cobranca(con, i)
        marcas = [r["quitado_por"] for r in bd.ler(
            "SELECT quitado_por FROM cx_protocolo_atos WHERE protocolo_id = %s ORDER BY id", (pid,))]
        eventos = [e["operacao"] for e in CB.eventos(con, i)]
    assert c["situacao"] == CB.ABERTA
    assert CB.lancamentos_ligados(c) == sorted(f["lancamento_id"] for f in feitos)
    assert c["baixa_informada_por"] == ATENDENTE and c["baixa_informada_em"].startswith("2026-11-12")
    assert all(CB.AGUARDANDO_COMPENSACAO in m for m in marcas)
    assert eventos.count("BAIXA_INFORMADA") == 2


def test_quando_a_parcela_confirma_a_baixa_informada_e_o_mesmo_pagamento(cg_casa_logada):
    db = cg_casa_logada["db"]
    i, pid, _, feitos = _informada(db)
    with db.transaction() as con:
        _pagar(con, i)
        for rodada in range(3):
            assert CB.recolher_no_caixa_geral(
                con, por="automacao", agora=AGORA + timedelta(minutes=30 * rodada)) == []
    with db.connect() as con:
        bd = banco(con)
        c = CB.cobranca(con, i)
        assert c["situacao"] == CB.LANCADA and c["deposito_id"] is None
        assert bd.valor("SELECT count(*) FROM cx_depositos WHERE protocolo_id = %s", (pid,)) == 0
        assert bd.valor("SELECT count(*) FROM cx_lancamentos WHERE protocolo_id = %s",
                        (pid,)) == len(feitos)
        assert [e["resultado"] for e in CB.eventos(con, i)
                if e["operacao"] == "COMPENSAR_BAIXA_INFORMADA"] == ["OK"]
        assert bd.valor("SELECT count(*) FROM tasks WHERE source_type = 'COBRANCA'") == 0
        mes = GF.apurar_mes(con, 2026, 11)
    # Uma receita só: as baixas. Nenhum depósito, nenhum uso.
    assert sum(mes["receita"].values()) == pytest.approx(123.45)


def test_baixa_informada_parcial_entra_so_o_resto(cg_casa_logada):
    """Um dos dois itens baixado à mão; o boleto pagou os dois. O resto entra
    como depósito e quita o outro item; a parte baixada não entra de novo."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        i = _cobranca(con, pid)
        _baixar(con, itens[0], _gaveta(bd))
        _pagar(con, i)
        for rodada in range(3):
            CB.recolher_no_caixa_geral(con, por="automacao",
                                       agora=AGORA + timedelta(minutes=30 * rodada))
    with db.connect() as con:
        bd = banco(con)
        c = CB.cobranca(con, i)
        assert c["situacao"] == CB.LANCADA and c["deposito_id"]
        dep = bd.um("SELECT valor FROM cx_depositos WHERE id = %s", (c["deposito_id"],))
        assert dep["valor"] == "73,45"
        assert bd.valor("SELECT count(*) FROM cx_protocolo_atos WHERE protocolo_id = %s "
                        "AND quitado = 1", (pid,)) == 2
        assert bd.valor("SELECT count(*) FROM tasks WHERE source_type = 'COBRANCA'") == 0
        mes = GF.apurar_mes(con, 2026, 11)
    assert sum(mes["receita"].values()) == pytest.approx(123.45)


def test_baixa_informada_a_mais_que_o_pago_vira_tarefa_e_o_estorno_destrava(cg_casa_logada):
    db = cg_casa_logada["db"]
    i, pid, _, feitos = _informada(db)
    with db.transaction() as con:
        _pagar(con, i, valor=5000)  # o banco confirmou menos do que se baixou
        for rodada in range(3):
            CB.recolher_no_caixa_geral(con, por="automacao",
                                       agora=AGORA + timedelta(minutes=30 * rodada))
    with db.connect() as con:
        bd = banco(con)
        assert CB.cobranca(con, i)["situacao"] == CB.RECEBIDA
        tarefas = bd.ler("SELECT title FROM tasks WHERE source_type = 'COBRANCA'")
    assert len(tarefas) == 1 and "não bate" in tarefas[0]["title"]
    # Estornada a baixa do item que o boleto não pagou, a soma bate e compensa.
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_lancamentos SET estornado = 1 WHERE id = %s",
                            (feitos[1]["lancamento_id"],))
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA + timedelta(hours=2))
    with db.connect() as con:
        assert CB.cobranca(con, i)["situacao"] == CB.LANCADA
        assert banco(con).valor("SELECT status FROM tasks WHERE source_type = 'COBRANCA'") \
            == "CONCLUIDA"


def test_baixa_estornada_e_boleto_pago_depois_segue_o_caminho_de_sempre(cg_casa_logada):
    """O aviso vermelho manda estornar; o cliente paga o boleto dias depois."""
    db = cg_casa_logada["db"]
    i, pid, _, feitos = _informada(db)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_lancamentos SET estornado = 1 WHERE id = ANY(%s)",
                            ([f["lancamento_id"] for f in feitos],))
        banco(con).escrever("UPDATE cx_protocolo_atos SET quitado = 0, lancamento_id = NULL "
                            "WHERE protocolo_id = %s", (pid,))
        _pagar(con, i, data="2026-11-17")
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA + timedelta(days=5))
    with db.connect() as con:
        bd = banco(con)
        c = CB.cobranca(con, i)
        assert c["situacao"] == CB.LANCADA and c["deposito_id"]
        assert c["baixa_informada_em"] is None and CB.lancamentos_ligados(c) == []
        assert bd.valor("SELECT count(*) FROM cx_protocolo_atos WHERE protocolo_id = %s "
                        "AND quitado = 1", (pid,)) == 2
        assert "DESFEITA" in [e["resultado"] for e in CB.eventos(con, i)
                              if e["operacao"] == "BAIXA_INFORMADA"]


def test_compensada_a_marca_do_item_deixa_de_dizer_aguardando(cg_casa_logada):
    db = cg_casa_logada["db"]
    i, pid, _, _ = _informada(db)
    with db.transaction() as con:
        _pagar(con, i)
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA)
    with db.connect() as con:
        marcas = [r["quitado_por"] for r in banco(con).ler(
            "SELECT quitado_por FROM cx_protocolo_atos WHERE protocolo_id = %s", (pid,))]
    assert all("compensada em 12/11/2026" in m and CB.AGUARDANDO_COMPENSACAO not in m
               for m in marcas)


def test_link_expirado_com_boleto_valendo_ainda_se_liga_e_barra_o_deposito(cg_casa_logada):
    """O CG12 e o CG14: BAIXADA (link expirado) quando a baixa e o depósito à
    mão foram feitos. E a cobrança da maquininha do mesmo valor (o CG13) não
    recebe boleto."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        maquina = _cobranca(con, pid)
        bd.escrever("UPDATE cb_cobrancas SET banco_id = 'pos:venda-ficticia' WHERE id = %s",
                    (maquina,))
        i = CB.cadastrar(con, agora=AGORA, por=ATENDENTE, banco_codigo=CB.PARCELA,
                         ambiente="sandbox", protocolo_id=pid, valor_centavos=12345,
                         vencimento="2026-11-20", pagador=PAGADOR, mensagem="Servico ficticio",
                         repetir_motivo="link novo, o outro foi para a maquininha",
                         repetir_ciencia=True)
        CB.gravar_resposta(con, i, {"banco_id": "link-ficticio-2", "situacao": CB.ABERTA},
                           por="automacao", agora=AGORA)
        _link_expirado(con, i)
        feito = _baixar(con, itens[0], _gaveta(bd))
        assert CB.lancamentos_ligados(CB.cobranca(con, i)) == [feito["lancamento_id"]]
        assert CB.lancamentos_ligados(CB.cobranca(con, maquina)) == []
    with db.transaction() as con, pytest.raises(DEP.DepositoRepeteCobranca):
        DEP.criar(con, valor_centavos=12345 + 110, depositante="Cliente Ficticio",
                  agora=AGORA.isoformat(), forma_pagamento="BOLETO", protocolo_id=pid,
                  observacao="PAGO POR BOLETO")
    # Fora do prazo do boleto, a BAIXADA não paga mais e não barra.
    with db.transaction() as con:
        _link_expirado(con, i, vence_em=-1)
        banco(con).escrever("UPDATE cb_cobrancas SET situacao = 'CANCELADA' WHERE id = %s",
                            (maquina,))
        assert DEP.criar(con, valor_centavos=12345 + 110, depositante="Cliente Ficticio",
                         agora=AGORA.isoformat(), protocolo_id=pid)["id"]


def test_duas_cobrancas_de_boleto_a_baixa_se_liga_as_duas_e_a_paga_solta_a_outra(cg_casa_logada):
    import gestor_conferencia as GC
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd, itens=(12345,))
        a = _cobranca(con, pid)
        b = CB.cadastrar(con, agora=AGORA, por=ATENDENTE, banco_codigo=CB.PARCELA,
                         ambiente="sandbox", protocolo_id=pid, valor_centavos=12345,
                         vencimento="2026-11-20", pagador=PAGADOR, mensagem="Servico ficticio",
                         repetir_motivo="segunda via do boleto", repetir_ciencia=True)
        CB.gravar_resposta(con, b, {"banco_id": "link-ficticio-b", "situacao": CB.ABERTA},
                           por="automacao", agora=AGORA)
        feito = _baixar(con, itens[0], _gaveta(bd))
        assert CB.lancamentos_ligados(CB.cobranca(con, a)) == [feito["lancamento_id"]]
        assert CB.lancamentos_ligados(CB.cobranca(con, b)) == [feito["lancamento_id"]]
    with db.connect() as con:
        # Sem compensação: um aviso por baixa (escrevente e admin), não dois.
        achados = GC.regra_baixa_informada_sem_compensacao(con, date(2026, 11, 17))
    assert len(achados) == 1 and "/" in achados[0]["titulo"]
    with db.transaction() as con:
        _pagar(con, b)
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA)
    with db.connect() as con:
        assert CB.cobranca(con, b)["situacao"] == CB.LANCADA
        outra = CB.cobranca(con, a)
        assert outra["baixa_informada_em"] is None and CB.lancamentos_ligados(outra) == []
        assert GC.regra_baixa_informada_sem_compensacao(con, date(2026, 11, 17)) == []


def test_so_o_boleto_se_liga_pix_cartao_e_dinheiro_nao(cg_casa_logada):
    """Pix e cartão chegam também por fora da cobrança (5 baixas legítimas na
    réplica): não se ligam, e o banco, se confirmar, pede o vínculo."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        i = _cobranca(con, pid)
        gaveta = _gaveta(bd)
        assert _baixar(con, itens[0], gaveta, "PIX")["cobranca"] is None
        assert _baixar(con, itens[1], gaveta, "CREDITO")["cobranca"] is None
        assert CB.lancamentos_ligados(CB.cobranca(con, i)) == []


def test_boleto_que_ja_entrou_como_deposito_com_saldo_nao_se_baixa_de_novo(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        i = _cobranca(con, pid, valor=20000, situacao=CB.RECEBIDA)  # não fecha com os itens
        assert CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
        gaveta = _gaveta(bd)
    with db.transaction() as con, pytest.raises(CaixaError, match="Use o depósito"):
        _baixar(con, itens[0], gaveta)


def test_tela_avisa_e_a_baixa_por_boleto_fica_ligada(cg_casa_logada):
    import re
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        i = _cobranca(con, pid)
        _gaveta(bd, operador="MARIO EXEMPLO DOS SANTOS", data=datetime.now().date().isoformat())
    html = c.get(f"/caixa/protocolos/{pid}").get_data(as_text=True)
    assert "aguardando a compensação" in html
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post(f"/caixa/protocolos/{pid}/itens", follow_redirects=True,
               data={"csrf_token": token, "acao": "quitar", "item_id": str(itens[0]),
                     "forma_pagamento": "BOLETO"})
    assert "Baixa ligada à cobrança" in r.get_data(as_text=True)
    with db.connect() as con:
        assert len(CB.lancamentos_ligados(CB.cobranca(con, i))) == 1


# ------------------------------------- 1b. a compensação que não confirmou

def test_compensacao_que_nao_confirma_vira_aviso_vermelho_para_escrevente_e_admin(cg_casa_logada):
    import gestor_conferencia as GC
    db = cg_casa_logada["db"]
    dono = _atendente(db)
    i, pid, itens, feitos = _informada(db)
    with db.transaction() as con:
        bd = banco(con)
        if bd.tem_tabela("cx_selo_coberturas"):
            bd.escrever("""INSERT INTO cx_selo_coberturas (referencia, tabela, ato_id, forma,
                               protocolo_id, item_id, lancamento_id, criado_em)
                           VALUES ('teste-baixa-informada', 'ri_atos', 77, 'ITEM_PAGO',
                                   %s, %s, %s, %s)""",
                        (pid, itens[0], feitos[0]["lancamento_id"], AGORA.isoformat()))
    with db.connect() as con:
        # Dentro do prazo (2 dias úteis depois de 12/11, uma quinta): nada.
        assert GC.regra_baixa_informada_sem_compensacao(con, datetime(2026, 11, 16).date()) == []
        achados = GC.regra_baixa_informada_sem_compensacao(con, datetime(2026, 11, 17).date())
    assert {a["setor"] for a in achados} == {f"PESSOA:{dono}", "GESTAO"}
    assert all(a["gravidade"] == "CRITICO" for a in achados)
    texto = achados[0]["titulo"] + achados[0]["detalhe"]
    assert "2026.11.90001" in texto and "123,45" in texto and "12/11" in texto
    with db.connect() as con:
        if banco(con).tem_tabela("cx_selo_coberturas"):
            assert "ri_atos 77" in achados[0]["detalhe"]


def test_cobranca_que_nao_paga_mais_avisa_na_hora_e_estorno_cala(cg_casa_logada):
    import gestor_conferencia as GC
    db = cg_casa_logada["db"]
    i, pid, _, feitos = _informada(db)
    with db.transaction() as con:
        _link_expirado(con, i)  # o boleto ainda vale: espera o prazo
    with db.connect() as con:
        assert GC.regra_baixa_informada_sem_compensacao(con, datetime(2026, 11, 13).date()) == []
    with db.transaction() as con:
        banco(con).escrever("UPDATE cb_cobrancas SET situacao = 'CANCELADA' WHERE id = %s", (i,))
    with db.connect() as con:
        achados = GC.regra_baixa_informada_sem_compensacao(con, datetime(2026, 11, 13).date())
    assert achados and "não pode mais ser paga" in achados[0]["detalhe"]
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_lancamentos SET estornado = 1 WHERE id = ANY(%s)",
                            ([f["lancamento_id"] for f in feitos],))
    with db.connect() as con:
        assert GC.regra_baixa_informada_sem_compensacao(con, datetime(2026, 11, 13).date()) == []


# ------------------------------------------------------- 2. depósito à mão

@pytest.mark.parametrize("valor", [12345, 12345 + 110])  # o valor, e o valor com a tarifa
@pytest.mark.parametrize("situacao", [CB.ABERTA, CB.RECEBIDA, CB.BAIXADA])
def test_deposito_manual_com_o_valor_da_cobranca_pede_outro_pagamento(cg_casa_logada, valor,
                                                                      situacao):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, _ = _protocolo(banco(con))
        i = _cobranca(con, pid, situacao=situacao if situacao != CB.BAIXADA else CB.ABERTA)
        if situacao == CB.BAIXADA:
            _link_expirado(con, i)
    with db.transaction() as con, pytest.raises(DEP.DepositoRepeteCobranca, match="outro pagamento"):
        DEP.criar(con, valor_centavos=valor, depositante="Cliente Ficticio",
                  agora=AGORA.isoformat(), forma_pagamento="BOLETO", protocolo_id=pid,
                  observacao="PAGO POR BOLETO")
    with db.transaction() as con, pytest.raises(DEP.DepositoRepeteCobranca):
        DEP.criar(con, valor_centavos=valor, depositante="Cliente Ficticio",
                  agora=AGORA.isoformat(), protocolo_id=pid, outro_pagamento_motivo="GEO")
    with db.transaction() as con:
        feito = DEP.criar(con, valor_centavos=valor, depositante="Cliente Ficticio",
                          agora=AGORA.isoformat(), forma_pagamento="PIX", protocolo_id=pid,
                          outro_pagamento_motivo="Pix direto na conta, comprovante ficticio")
        obs = banco(con).valor("SELECT observacao FROM cx_depositos WHERE id = %s", (feito["id"],))
    assert feito["outro_pagamento"] and "Pix direto na conta" in obs


def test_deposito_manual_do_boleto_que_a_automacao_ja_lancou_se_recusa(cg_casa_logada):
    """O DP2026.11.5: o boleto já tinha virado depósito e quitado os itens."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, _ = _protocolo(banco(con))
        i = _cobranca(con, pid, situacao=CB.RECEBIDA)
        assert CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
    with db.transaction() as con, pytest.raises(DEP.DepositoRepeteCobranca):
        DEP.criar(con, valor_centavos=12345, depositante="Cliente Ficticio",
                  agora=AGORA.isoformat(), protocolo_id=pid, observacao="GEO")


def test_deposito_de_outro_valor_ou_sem_protocolo_entra_como_sempre(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, _ = _protocolo(banco(con))
        _cobranca(con, pid)
        assert DEP.criar(con, valor_centavos=50000, depositante="Cliente Ficticio",
                         agora=AGORA.isoformat(), protocolo_id=pid)["id"]
        assert DEP.criar(con, valor_centavos=12345, depositante="Cliente Ficticio",
                         agora=AGORA.isoformat())["id"]


# ------------------------------------------------ 3. um aviso, uma tarefa

def _pago_com_baixa_manual(db):
    """O CG12: boleto pago e os itens baixados à mão como Boleto no mesmo dia."""
    with db.transaction() as con:
        bd = banco(con)
        pid, itens = _protocolo(bd)
        i = _cobranca(con, pid)
        gaveta = _gaveta(bd)
        for item in itens:
            cobrar_item_do_protocolo(con, item, caixa_id=gaveta, agora=AGORA.isoformat(),
                                     hoje="2026-11-12", hora="15:00", forma_pagamento="BOLETO",
                                     usuario=ATENDENTE)  # a cobrança ABERTA
        CXP.atualizar_situacao(con, pid)
    return i, pid


def _baixa_antiga(db, monkeypatch):
    # A baixa que entrou antes desta versão, sem ligação com a cobrança.
    monkeypatch.setattr(CB, "baixa_manual_da_cobranca", lambda *a, **k: [])
    i, pid = _pago_com_baixa_manual(db)
    monkeypatch.undo()
    with db.transaction() as con:
        _pagar(con, i)
    return i, pid


def test_aviso_de_conferir_sai_uma_vez_e_vira_uma_tarefa_para_quem_lancou(cg_casa_logada,
                                                                         monkeypatch):
    db = cg_casa_logada["db"]
    dono = _atendente(db)
    i, pid = _baixa_antiga(db, monkeypatch)
    for rodada in range(4):  # a rotina de 30 em 30 minutos
        with db.transaction() as con:
            assert CB.recolher_no_caixa_geral(
                con, por="automacao", agora=AGORA + timedelta(minutes=30 * rodada)) == []
    with db.connect() as con:
        bd = banco(con)
        assert bd.valor("""SELECT count(*) FROM cb_eventos WHERE cobranca_id = %s
                             AND operacao = 'LANCAR_NO_CAIXA'""", (i,)) == 1
        tarefas = bd.ler("SELECT * FROM tasks WHERE source_type = 'COBRANCA' ORDER BY id")
        assert CB.cobranca(con, i)["situacao"] == CB.RECEBIDA
        assert bd.valor("SELECT count(*) FROM cx_depositos WHERE protocolo_id = %s", (pid,)) == 0
    assert len(tarefas) == 1
    assert tarefas[0]["assigned_user_id"] == dono and tarefas[0]["status"] == "ABERTA"
    assert "vincula" in tarefas[0]["description"] and "2026.11.90001" in tarefas[0]["description"]


def test_cobranca_presa_de_antes_da_versao_nao_vira_tarefa_e_fica_na_consulta(cg_casa_logada,
                                                                             monkeypatch):
    """«Não quero 27 tarefas» (o titular, 04/12/2026): a cobrança que já tinha
    o aviso repetido antes da versão fica só na consulta da tela."""
    db, cliente = cg_casa_logada["db"], cg_casa_logada["c"]
    i, _ = _baixa_antiga(db, monkeypatch)
    frase = ("Há recebimento manual no mesmo protocolo, data e forma. Confira o vínculo "
             "antes de lançar para não duplicar o dinheiro.")
    with db.transaction() as con:
        for _ in range(3):
            banco(con).escrever("""INSERT INTO cb_eventos (cobranca_id, quando, operacao,
                                       resultado, mensagem, usuario)
                                   VALUES (%s, %s, 'LANCAR_NO_CAIXA', 'PENDENTE', %s, 'automacao')""",
                                (i, AGORA.replace(tzinfo=None).isoformat(), frase))
    _corte(db, (AGORA + timedelta(hours=1)).replace(tzinfo=None).isoformat(timespec="seconds"))
    with db.transaction() as con:
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA + timedelta(hours=2))
    with db.connect() as con:
        bd = banco(con)
        assert bd.valor("""SELECT count(*) FROM cb_eventos WHERE cobranca_id = %s
                             AND operacao = 'LANCAR_NO_CAIXA'""", (i,)) == 3
        assert bd.valor("SELECT count(*) FROM tasks WHERE source_type = 'COBRANCA'") == 0
        assert [c["id"] for c in CB.antigas_a_conferir(con)] == [i]
    html = cliente.get("/caixa/cobranca").get_data(as_text=True)
    assert "antes desta versão" in html and "Confira o vínculo" in html


def test_paga_antes_do_dia_da_versao_nao_vira_tarefa_e_a_de_depois_vira(cg_casa_logada,
                                                                       monkeypatch):
    db = cg_casa_logada["db"]
    antiga, _ = _baixa_antiga(db, monkeypatch)  # paga em 12/11, sem aviso gravado
    _corte(db, "2026-11-13T08:00:00")
    with db.transaction() as con:
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA + timedelta(days=1))
        assert banco(con).valor("SELECT count(*) FROM tasks WHERE source_type = 'COBRANCA'") == 0
        _pagar(con, antiga, data="2026-11-13")  # a mesma, se fosse paga depois do corte
        banco(con).escrever("DELETE FROM cb_eventos WHERE cobranca_id = %s", (antiga,))
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA + timedelta(days=1))
        assert banco(con).valor("SELECT count(*) FROM tasks WHERE source_type = 'COBRANCA'") == 1


def test_a_instalacao_grava_o_corte_uma_vez(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        CB.init_cobranca_schema(con)
        assert banco(con).valor("SELECT value FROM settings WHERE key = %s",
                                (CB.CORTE_DAS_TAREFAS,)) == "2026-11-01T00:00:00"
        banco(con).escrever("DELETE FROM settings WHERE key = %s", (CB.CORTE_DAS_TAREFAS,))
        CB.init_cobranca_schema(con)
        assert banco(con).valor("SELECT value FROM settings WHERE key = %s",
                                (CB.CORTE_DAS_TAREFAS,)) > "2026-11-01"


def test_tarefa_concluida_nao_renasce_e_vinculo_fecha_a_aberta(cg_casa_logada, monkeypatch):
    db = cg_casa_logada["db"]
    _atendente(db)
    i, pid = _baixa_antiga(db, monkeypatch)
    with db.transaction() as con:
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA)
        CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA + timedelta(hours=1))
        bd = banco(con)
        manuais = [int(r["id"]) for r in CB.recebimentos_manuais(bd, CB.cobranca(con, i))]
        CB.vincular_recebimento_existente(con, i, ids=manuais, ciencia=True,
                                          motivo="mesmo boleto, baixa manual de 12/11",
                                          por="Gerente Ficticia", papel="MANAGER", agora=AGORA)
    with db.connect() as con:
        bd = banco(con)
        assert CB.cobranca(con, i)["situacao"] == CB.LANCADA
        assert [t["status"] for t in bd.ler(
            "SELECT status FROM tasks WHERE source_type = 'COBRANCA' ORDER BY id")] == ["CONCLUIDA"]


def test_protocolo_quitado_antes_do_pagamento_tambem_vira_uma_tarefa(cg_casa_logada, monkeypatch):
    """O CG20: baixa em 17/11, pagamento em 18/11 — outra data, o protocolo já PAGO."""
    db = cg_casa_logada["db"]
    i, _ = _baixa_antiga(db, monkeypatch)
    with db.transaction() as con:
        _pagar(con, i, data="2026-11-13")
        for rodada in range(3):
            CB.recolher_no_caixa_geral(con, por="automacao",
                                       agora=AGORA + timedelta(minutes=30 * rodada))
    with db.connect() as con:
        bd = banco(con)
        assert bd.valor("""SELECT count(*) FROM cb_eventos WHERE cobranca_id = %s
                             AND operacao = 'LANCAR_NO_CAIXA'""", (i,)) == 1
        titulo = bd.valor("SELECT title FROM tasks WHERE source_type = 'COBRANCA'")
    assert "quitado" in titulo


# --------------------------------------- 4. o uso automático vira receita

def test_uso_automatico_do_deposito_gera_a_receita_como_o_uso_manual(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, itens = _protocolo(banco(con))
        i = _cobranca(con, pid, situacao=CB.RECEBIDA)
        feito = CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
        assert feito
        # A rodada seguinte não lança de novo.
        assert CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA) == []
    with db.connect() as con:
        bd = banco(con)
        usos = bd.ler("""SELECT * FROM cx_lancamentos WHERE protocolo_id = %s
                           AND natureza = 'RECEBIMENTO' ORDER BY id""", (pid,))
        assert bd.valor("SELECT count(*) FROM cx_protocolo_atos WHERE protocolo_id = %s "
                        "AND quitado = 1", (pid,)) == 2
        mes = GF.apurar_mes(con, 2026, 11)
    assert len(usos) == 1
    uso = usos[0]
    assert uso["forma_pagamento"] == "DEPOSITO_PREVIO" and uso["sentido"] == "ENTRADA"
    assert uso["descricao"] == f"Uso do depósito prévio nº {feito['id']} no protocolo 2026.11.90001"
    assert uso["valor"] == "123,45"
    # O dinheiro entrou uma vez (o depósito) e a receita foi reconhecida uma vez (o uso).
    assert sum(mes["receita"].values()) == pytest.approx(123.45)
    assert mes["entrou"].get("Depósito prévio lançado no caixa") == pytest.approx(123.45)


def test_fechamento_do_mes_conta_a_cobranca_uma_vez(cg_casa_logada):
    """O depósito da cobrança e o uso dele são o mesmo dinheiro: o fechamento
    do mês (selos × caixa) conta o uso, e não o cadastro do depósito."""
    import gestor_conferencia as GC
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        pid, _ = _protocolo(banco(con))
        i = _cobranca(con, pid, situacao=CB.RECEBIDA)
        assert CB.entrar_no_caixa_geral(con, i, por="automacao", agora=AGORA)
    with db.connect() as con:
        achados = [a for a in GC.regra_fechamento_do_mes(con, date(2026, 11, 30))
                   if a["chave"] == "FECHAMENTO:2026-11"]
    assert len(achados) == 1 and "o caixa registra R$ 123,45" in achados[0]["titulo"]


# ------------------------------------- o «usar» em protocolo já quitado

def test_usar_deposito_em_protocolo_ja_quitado_e_recusado(cg_casa_logada):
    """O caminho da receita em dobro de novembro: o boleto baixado à mão no
    item e o depósito do mesmo boleto «usado» depois no protocolo."""
    import re
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    with db.transaction() as con:
        bd = banco(con)
        pid, _ = _protocolo(bd)
        bd.escrever("UPDATE cx_protocolo_atos SET quitado = 1 WHERE protocolo_id = %s", (pid,))
        did = DEP.criar(con, valor_centavos=12345, depositante="Cliente Ficticio",
                        agora=AGORA.isoformat())["id"]
    html = c.get("/caixa/depositos").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/caixa/depositos", follow_redirects=True,
               data={"csrf_token": token, "acao": "usar", "deposito_id": str(did),
                     "valor_usar": "123,45", "protocolo": "2026.11.90001"})
    assert "já está quitado" in r.get_data(as_text=True)
    with db.connect() as con:
        bd = banco(con)
        assert bd.valor("SELECT saldo FROM cx_depositos WHERE id = %s", (did,)) == "123,45"
        assert bd.valor("SELECT count(*) FROM cx_lancamentos WHERE descricao LIKE 'Uso do%%'") == 0
