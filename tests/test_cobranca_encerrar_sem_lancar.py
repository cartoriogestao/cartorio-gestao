"""Encerrar sem lançar: a cobrança paga cujo dinheiro já está no caixa (A016, 03/12/2026).

O QUE DEFENDE
    A cobrança RECEBIDA que a trava não deixa lançar (o protocolo já foi pago por
    outra cobrança ou por lançamento à mão de outro dia ou forma) ficava presa
    para sempre, e o aviso da automação nunca ficava verde. O oficial ou o gerente
    aponta onde o dinheiro já está, e a cobrança se encerra SEM entrada nova.
    Mesmo protocolo e mesmo valor, ou recusa: nunca por palpite.

Dados fictícios.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import pytest

import cobranca as CB
from bd_nativo import banco

AGORA = datetime(2031, 3, 4, 15, 0, tzinfo=timezone(timedelta(hours=-3)))
PAGADOR = {"nome": "Cliente Ficticio", "documento": "00000000191", "logradouro": "Rua Um",
           "numero": "1", "bairro": "Centro", "cidade": "Cidade Exemplo", "uf": "MA", "cep": "65000000"}
MOTIVO = "Pedido repetido no balcão; o dinheiro já entrou pela primeira cobrança."
_seq = iter(range(1, 10_000))


def _protocolo(b, valor=5358) -> int:
    p = b.escrever("""INSERT INTO cx_protocolos (numero, data_abertura, interessado, criado_em, pronto_para_lavrar)
                      VALUES (%s, '2031-03-04', 'Cliente Ficticio', %s, 1) RETURNING id""",
                   (f"2031.03.{90000 + next(_seq)}", AGORA.isoformat()))[0]["id"]
    b.escrever("INSERT INTO cx_protocolo_atos (protocolo_id, descricao, valor_total) VALUES (%s, 'Certidao ficticia', %s)",
               (p, CB.reais(valor)))
    return p


def _cobranca(con, p, *, valor=5358, forma="PIX", repetir=False) -> int:
    extra = {"repetir_motivo": "Segunda cobrança fictícia do mesmo protocolo.", "repetir_ciencia": True} if repetir else {}
    return CB.cadastrar(con, agora=AGORA, por="Atendente Ficticio", banco_codigo=CB.PARCELA, ambiente="sandbox",
                        protocolo_id=p, valor_centavos=valor, vencimento="2031-03-10", pagador=PAGADOR,
                        mensagem="Servico ficticio", forma_pedida=forma, **extra)


def _paga(con, i, *, valor=5358, venda=None, data="2031-03-04"):
    return CB.gravar_resposta(con, i, {"banco_id": f"pos:venda-{venda or i}", "situacao": CB.RECEBIDA,
                                       "valor_recebido": valor, "forma_recebida": "PIX", "data_pagamento": data},
                              por="automacao", agora=AGORA)


def _manual(b, p, *, valor="53,58", data="2031-03-09", forma="DINHEIRO") -> int:
    caixa = b.escrever("INSERT INTO cx_caixas (data, operador_nome, aberto_em) VALUES (%s, %s, %s) RETURNING id",
                       (data, f"Atendente Ficticio {next(_seq)}", AGORA.isoformat()))[0]["id"]
    return b.escrever("""INSERT INTO cx_lancamentos (caixa_id, protocolo_id, data, natureza, sentido,
                         forma_pagamento, valor, criado_em)
                         VALUES (%s, %s, %s, 'RECEBIMENTO', 'ENTRADA', %s, %s, %s) RETURNING id""",
                      (caixa, p, data, forma, valor, AGORA.isoformat()))[0]["id"]


def _repetida(db):
    """A primeira cobrança entra no caixa; a segunda, do mesmo protocolo, fica presa."""
    with db.transaction() as con:
        b = banco(con); p = _protocolo(b)
        primeira = _cobranca(con, p)
        assert _paga(con, primeira) == CB.LANCADA
        segunda = _cobranca(con, p)
        assert _paga(con, segunda) == CB.RECEBIDA
    return p, primeira, segunda


def _contas(con, p):
    b = banco(con)
    return (b.valor("SELECT count(*) FROM cx_lancamentos WHERE protocolo_id = %s", (p,)),
            b.valor("SELECT count(*) FROM cx_depositos WHERE protocolo_id = %s", (p,)))


def _encerrar(con, i, **kw):
    return CB.encerrar_sem_lancar(con, i, **{"ciencia": True, "motivo": MOTIVO, "por": "mario",
                                             "papel": "ADMIN", "agora": AGORA, **kw})


def test_a_repetida_se_encerra_apontando_a_cobranca_lancada_sem_entrada_nova(cg_casa_logada):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with db.connect() as con:
        antes = _contas(con, p)
        candidatos = CB.candidatos_ao_encerramento(con, CB.cobranca(con, segunda))
        assert [c["id"] for c in candidatos["cobrancas"]] == [primeira]
    with db.transaction() as con:
        for _ in range(2):   # o segundo clique não grava outro evento
            _encerrar(con, segunda, referencia_cobranca=primeira)
    with db.connect() as con:
        c = CB.cobranca(con, segunda)
        assert c["situacao"] == CB.ENCERRADA and c["deposito_id"] is None and c["caixa_lancamentos"] == "[]"
        assert _contas(con, p) == antes
        ev = banco(con).ler("SELECT * FROM cb_eventos WHERE cobranca_id = %s AND operacao = 'ENCERRAR_SEM_LANCAR'",
                            (segunda,))
        assert len(ev) == 1 and ev[0]["usuario"] == "mario" and MOTIVO in ev[0]["mensagem"]
        assert "depósito prévio" in ev[0]["mensagem"] and "Era RECEBIDA" in ev[0]["mensagem"]
        assert CB.cobranca(con, primeira)["situacao"] == CB.LANCADA


def test_lancamento_de_outro_dia_e_forma_serve_e_nao_serve_duas_vezes(cg_casa_logada):
    """O caso que a tela de vínculo não cobre: lançado à mão noutro dia ou noutra forma."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        b = banco(con); p = _protocolo(b)
        manual = _manual(b, p, data="2031-03-09", forma="DINHEIRO")
        b.escrever("UPDATE cx_protocolo_atos SET quitado = 1 WHERE protocolo_id = %s", (p,))
        b.escrever("UPDATE cx_protocolos SET situacao = 'PAGO' WHERE id = %s", (p,))
        i = _cobranca(con, p)
        assert _paga(con, i) == CB.RECEBIDA
        assert CB.recebimentos_manuais(con, CB.cobranca(con, i)) == []
        outra = _cobranca(con, p, repetir=True)
        assert _paga(con, outra, venda="outra") == CB.RECEBIDA
    with db.connect() as con:
        assert [l["id"] for l in CB.candidatos_ao_encerramento(con, CB.cobranca(con, i))["lancamentos"]] == [manual]
    with db.transaction() as con:
        _encerrar(con, i, lancamentos=[str(manual)])
    with db.connect() as con:
        c = CB.cobranca(con, i)
        assert c["situacao"] == CB.ENCERRADA and c["caixa_lancamentos"] == f"[{manual}]"
        assert _contas(con, p) == (1, 0)
        assert CB.candidatos_ao_encerramento(con, CB.cobranca(con, outra))["lancamentos"] == []
    with pytest.raises(CB.CobrancaError, match="já está vinculado"), db.transaction() as con:
        _encerrar(con, outra, lancamentos=[manual])


@pytest.mark.parametrize("extra, frase", [
    ({"papel": "USER"}, "oficial ou o gerente"),
    ({"ciencia": False}, "Confirme"),
    ({"motivo": "curto"}, "Confirme"),
    ({}, "Aponte onde"),
    ({"referencia_cobranca": "x"}, "não é válida"),
])
def test_recusa_sem_papel_ciencia_motivo_ou_referencia(cg_casa_logada, extra, frase):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with pytest.raises(CB.CobrancaError, match=frase), db.transaction() as con:
        _encerrar(con, segunda, **extra)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.RECEBIDA


def test_recusa_as_duas_referencias_juntas(cg_casa_logada):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with db.transaction() as con:
        manual = _manual(banco(con), p)
    with pytest.raises(CB.CobrancaError, match="não os dois"), db.transaction() as con:
        _encerrar(con, segunda, referencia_cobranca=primeira, lancamentos=[manual])


def test_recusa_referencia_de_outro_protocolo_ou_de_outro_valor(cg_casa_logada):
    db = cg_casa_logada["db"]
    _, alheia, _ = _repetida(db)
    p, primeira, segunda = _repetida(db)
    with db.transaction() as con:
        b = banco(con)
        de_outro = _manual(b, _protocolo(b))
        pouco = _manual(b, p, valor="10,00")
    for kw in ({"referencia_cobranca": alheia}, {"referencia_cobranca": segunda},
               {"lancamentos": [de_outro]}, {"lancamentos": [pouco]}, {"lancamentos": [999999999]}):
        with pytest.raises(CB.CobrancaError), db.transaction() as con:
            _encerrar(con, segunda, **kw)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.RECEBIDA


def test_lancamento_excluido_ou_estornado_nao_serve(cg_casa_logada):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with db.transaction() as con:
        b = banco(con)
        excluido, estornado = _manual(b, p), _manual(b, p)
        b.escrever("UPDATE cx_lancamentos SET excluido = 1 WHERE id = %s", (excluido,))
        b.escrever("UPDATE cx_lancamentos SET estornado = 1 WHERE id = %s", (estornado,))
    with db.connect() as con:
        assert CB.candidatos_ao_encerramento(con, CB.cobranca(con, segunda))["lancamentos"] == []
    for ids in ([excluido], [estornado]):
        with pytest.raises(CB.CobrancaError), db.transaction() as con:
            _encerrar(con, segunda, lancamentos=ids)


def test_encerrada_nao_volta_por_consulta_nem_entra_na_rodada(cg_casa_logada):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with db.connect() as con:
        antes = _contas(con, p)   # a paga pode entrar como depósito + uso (#686): o que se prova é não criar entrada nova
    with db.transaction() as con:
        _encerrar(con, segunda, referencia_cobranca=primeira)
    with db.transaction() as con:
        assert _paga(con, segunda) == CB.ENCERRADA
        assert CB.gravar_resposta(con, segunda, {"situacao": CB.ABERTA}, por="automacao", agora=AGORA) == CB.ENCERRADA
        assert CB.recolher_no_caixa_geral(con, por="automacao", agora=AGORA) == []
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.ENCERRADA
        assert segunda not in [c["id"] for c in CB.para_acompanhar(con, banco_codigo=CB.PARCELA, ambiente="sandbox",
                                                                     hoje=AGORA.date())]
        assert CB.contagem(con).get(CB.RECEBIDA, 0) == 0
        assert _contas(con, p) == antes


def test_aberta_da_maquininha_sem_link_se_encerra_e_a_de_link_ou_boleto_nao(cg_casa_logada):
    """O caso da cobrança aberta que o cliente já pagou e o balcão lançou à mão."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        b = banco(con)
        p = _protocolo(b); manual = _manual(b, p, forma="PIX", data="2031-03-05")
        maquina = _cobranca(con, p)
        CB.gravar_resposta(con, maquina, {"banco_id": "pos:aberta", "situacao": CB.ABERTA}, por="automacao", agora=AGORA)
        p2 = _protocolo(b); _manual(b, p2)
        com_link = _cobranca(con, p2)
        CB.gravar_resposta(con, com_link, {"banco_id": "link-1", "situacao": CB.ABERTA,
                                           "link_pagamento": "https://exemplo.invalid/pagar"},
                           por="automacao", agora=AGORA)
        p3 = _protocolo(b); _manual(b, p3)
        boleto = _cobranca(con, p3, forma="BOLETO")
        CB.gravar_resposta(con, boleto, {"banco_id": "boleto-1", "situacao": CB.ABERTA}, por="automacao", agora=AGORA)
    with db.connect() as con:
        assert CB.pode_encerrar(CB.cobranca(con, maquina))
        assert not CB.pode_encerrar(CB.cobranca(con, com_link))
        assert not CB.pode_encerrar(CB.cobranca(con, boleto))
    with db.transaction() as con:
        _encerrar(con, maquina, lancamentos=[manual])
    for i in (com_link, boleto):
        with pytest.raises(CB.CobrancaError, match="não se encerra"), db.transaction() as con:
            ids = [l["id"] for l in banco(con).ler("SELECT id FROM cx_lancamentos WHERE protocolo_id = "
                                                   "(SELECT protocolo_id FROM cb_cobrancas WHERE id = %s)", (i,))]
            _encerrar(con, i, lancamentos=ids)
    with db.transaction() as con:   # a venda confirmada depois não reabre nem lança
        assert _paga(con, maquina, venda="aberta") == CB.ENCERRADA
    with db.connect() as con:
        assert _contas(con, p) == (1, 0)
        assert "Era ABERTA" in banco(con).valor(
            "SELECT mensagem FROM cb_eventos WHERE cobranca_id = %s AND operacao = 'ENCERRAR_SEM_LANCAR'", (maquina,))


def test_lancada_ou_cancelada_nao_se_encerra(cg_casa_logada):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with pytest.raises(CB.CobrancaError, match="não se encerra"), db.transaction() as con:
        _encerrar(con, primeira, referencia_cobranca=segunda)


def test_falha_no_rastro_desfaz_o_encerramento(cg_casa_logada, monkeypatch):
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)

    def falhar(*a, **kw):
        raise RuntimeError("rastro indisponivel")
    monkeypatch.setattr(CB, "_evento", falhar)
    with pytest.raises(RuntimeError), db.transaction() as con:
        _encerrar(con, segunda, referencia_cobranca=primeira)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.RECEBIDA


def test_a_tabela_antiga_aceita_a_situacao_nova(cg_casa_logada):
    """A produção tem a trava da situação sem ENCERRADA: o esquema a troca."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        b = banco(con)
        b.escrever("ALTER TABLE cb_cobrancas DROP CONSTRAINT cb_cobrancas_situacao_check")
        b.escrever("""ALTER TABLE cb_cobrancas ADD CONSTRAINT cb_cobrancas_situacao_check
                      CHECK (situacao IN ('A_EMITIR', 'EMITINDO', 'ABERTA', 'RECEBIDA', 'LANCADA',
                                          'FALHOU', 'CANCELADA', 'BAIXADA'))""")
    p, primeira, segunda = _repetida(db)
    with db.transaction() as con:
        CB.init_cobranca_schema(con)
        CB.init_cobranca_schema(con)
        _encerrar(con, segunda, referencia_cobranca=primeira)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.ENCERRADA


def test_a_ficha_oferece_e_encerra_pela_tela(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    p, primeira, segunda = _repetida(db)
    with db.connect() as con:
        antes = _contas(con, p)
    html = c.get(f"/caixa/cobranca/{segunda}").get_data(as_text=True)
    assert 'id="cg-encerrar-sem-lancar"' in html
    assert re.findall(r'name="cobranca_ref" value="(\d+)"', html) == [str(primeira)]
    assert 'id="cg-encerrar-sem-lancar"' not in c.get(f"/caixa/cobranca/{primeira}").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post(f"/caixa/cobranca/{segunda}/encerrar_sem_lancar",
               data={"csrf_token": token, "cobranca_ref": str(primeira), "ja_no_caixa": "1", "motivo": MOTIVO},
               follow_redirects=True)
    texto = r.get_data(as_text=True)
    assert r.status_code == 200 and "Nenhuma entrada de dinheiro foi criada" in texto
    assert "Encerrada sem lançamento" in texto and 'id="cg-encerrar-sem-lancar"' not in texto
    r = c.post(f"/caixa/cobranca/{segunda}/encerrar_sem_lancar",   # duplo clique ou F5
               data={"csrf_token": token, "cobranca_ref": str(primeira), "ja_no_caixa": "1", "motivo": MOTIVO},
               follow_redirects=True)
    assert r.status_code == 200 and "já estava encerrada" in r.get_data(as_text=True)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.ENCERRADA
        assert _contas(con, p) == antes
        assert banco(con).valor("SELECT count(*) FROM audit_logs WHERE action = 'COBRANCA_ENCERRADA_SEM_LANCAR'") == 1


def test_a_tela_sem_ciencia_nao_encerra(cg_casa_logada):
    db, c = cg_casa_logada["db"], cg_casa_logada["c"]
    p, primeira, segunda = _repetida(db)
    html = c.get(f"/caixa/cobranca/{segunda}").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post(f"/caixa/cobranca/{segunda}/encerrar_sem_lancar",
               data={"csrf_token": token, "cobranca_ref": str(primeira), "motivo": MOTIVO}, follow_redirects=True)
    assert r.status_code == 200 and "Confirme" in r.get_data(as_text=True)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.RECEBIDA


# --- Verificação independente do 07 (04/12/2026) --------------------------------------

@pytest.mark.parametrize("forma", ["GRATUITO", "DEPOSITO_PREVIO", "A_RECEBER_CRA", "PG_ONR", "PG_CRC"])
def test_lancamento_que_nao_e_dinheiro_nao_prova_que_o_dinheiro_esta_no_caixa(cg_casa_logada, forma):
    """Ato gratuito, uso do depósito prévio, «a receber pela CRA» e PG da ONR ou da CRC
    entram na lista do caixa sem ser o dinheiro desta cobrança: nem sozinhos, nem
    completando a soma de um recebimento de verdade."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        b = banco(con); p = _protocolo(b)
        inteiro = _manual(b, p, forma=forma, data="2031-03-05")
        real, resto = _manual(b, p, valor="30,00", forma="PIX"), _manual(b, p, valor="23,58", forma=forma)
        i = _cobranca(con, p)
        CB.gravar_resposta(con, i, {"banco_id": "pos:aberta", "situacao": CB.ABERTA}, por="automacao", agora=AGORA)
    with db.connect() as con:
        assert [l["id"] for l in CB.candidatos_ao_encerramento(con, CB.cobranca(con, i))["lancamentos"]] == [real]
    for ids in ([inteiro], [real, resto]):
        with pytest.raises(CB.CobrancaError, match="dinheiro que entrou de verdade"), db.transaction() as con:
            _encerrar(con, i, lancamentos=ids)
    with db.connect() as con:
        assert CB.cobranca(con, i)["situacao"] == CB.ABERTA


def test_a_outra_cobranca_precisa_estar_lancada(cg_casa_logada):
    """Duas pagas presas não se encerram uma pela outra: ficaria zero dinheiro no caixa."""
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    with db.transaction() as con:
        terceira = _cobranca(con, p, repetir=True)
        assert _paga(con, terceira, venda="terceira") == CB.RECEBIDA
    with db.connect() as con:
        assert [o["id"] for o in CB.candidatos_ao_encerramento(con, CB.cobranca(con, terceira))["cobrancas"]] == [primeira]
    with pytest.raises(CB.CobrancaError, match="já lançada"), db.transaction() as con:
        _encerrar(con, terceira, referencia_cobranca=segunda)
    with db.connect() as con:
        assert {CB.cobranca(con, x)["situacao"] for x in (segunda, terceira)} == {CB.RECEBIDA}


def test_a_outra_cobranca_precisa_ter_o_mesmo_valor(cg_casa_logada):
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        b = banco(con); p = _protocolo(b)
        primeira = _cobranca(con, p)
        assert _paga(con, primeira) == CB.LANCADA
        segunda = _cobranca(con, p, repetir=True)
        assert _paga(con, segunda, valor=6000, venda="segunda") == CB.RECEBIDA
    with db.connect() as con:
        assert CB.candidatos_ao_encerramento(con, CB.cobranca(con, segunda))["cobrancas"] == []
    with pytest.raises(CB.CobrancaError, match="mesmo valor"), db.transaction() as con:
        _encerrar(con, segunda, referencia_cobranca=primeira)
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.RECEBIDA


def test_a_rota_recusa_quem_nao_e_oficial_nem_gerente(cg_casa_logada):
    from tests.conftest import cg_login
    db = cg_casa_logada["db"]
    p, primeira, segunda = _repetida(db)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                      cg_casa_logada["c"].get(f"/caixa/cobranca/{segunda}").get_data(as_text=True)).group(1)
    db.create_user("ana", "Ana Exemplo", "Senha#12345", "USER")
    c = cg_casa_logada["app"].test_client()
    cg_login(c, "ana", "Senha#12345")
    html = c.get(f"/caixa/cobranca/{segunda}").get_data(as_text=True)
    assert 'id="cg-encerrar-sem-lancar"' not in html
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    r = c.post(f"/caixa/cobranca/{segunda}/encerrar_sem_lancar",
               data={"csrf_token": achado.group(1) if achado else token, "cobranca_ref": str(primeira),
                     "ja_no_caixa": "1", "motivo": MOTIVO})
    assert r.status_code == 403
    with db.connect() as con:
        assert CB.cobranca(con, segunda)["situacao"] == CB.RECEBIDA
        assert banco(con).valor("SELECT count(*) FROM audit_logs WHERE action = 'COBRANCA_ENCERRADA_SEM_LANCAR'") == 0
