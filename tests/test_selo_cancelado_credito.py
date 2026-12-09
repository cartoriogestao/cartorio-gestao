"""O selo cancelado devolve o pagamento ao caixa, e o próximo selo o usa — F016.

    «selos cancelados no sistema precisam voltar automaticamente para o valor
     no caixa para usar no próximo selo»                   — o titular, 09/12/2026

O QUE ESTES TESTES GUARDAM
    1. Cancelar e reselar o MESMO ato, com o mesmo item: o crédito paga o selo
       novo sem protocolo em atendimento, e fica USADO.
    2. Pago pelo depósito prévio: o débito volta ao depósito (linha negativa no
       livro), e o selo novo de valor MENOR usa o depósito e deixa o troco; o
       de valor MAIOR não sai e não gasta nada.
    3. Item de outro código não consome o crédito (trocar de serviço é do caixa).
    4. Cancelado e não refeito: o crédito fica ABERTO, aparece na conferência e
       fecha como DEVOLVIDO, com o motivo; a unidade sai do saldo.
    5. Cancelar duas vezes não dá dois créditos.
    6. Selo isento não deixa crédito.
    7. Certidão cancelada: volta também a unidade que a TELA dela gastou, e a
       certidão refeita (outro ato) usa o crédito.
    8. Mês diferente: o Livro Diário tira o cancelado do mês dele e conta o
       selo novo no mês novo; o item (a régua do carnê-leão) segue o selo novo.
    9. O retificador: a cobertura que paga outro selo vivo não volta.
   10. A cobertura presa a selo cancelado por outro caminho volta quando o ato
       pede o selo de novo com outra referência («Selar novamente»).
   11. Só ADMIN e gerente fecham o crédito pela tela.

Nomes e números fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ato_selado as AS                                              # noqa: E402
import cancelamento_certidao as CANC                                 # noqa: E402
import caixa_protocolo as CXP                                        # noqa: E402
import gestor_conferencia as GC                                      # noqa: E402
import selo_credito as SCR                                           # noqa: E402
from bd_nativo import banco as _banco                                # noqa: E402
from test_selo_e_caixa import (AGORA, CAMINHO, CNS, ESCREVENTE, ISENTO,  # noqa: E402,F401
                               PAGO, _Db, _casa, _deposito, _fechar_as_conexoes,
                               _item, _ligar, _protocolo, _saldo, aparelho)

NOVEMBRO = "2026-11-03T09:00:00"
MOTIVO = "selo emitido com o nome errado da parte"


def _selar(con, *, ato_id=1, dados=PAGO, agora=AGORA, referencia=None):
    return AS.selar_o_ato_lavrado(
        _Db(con), "/tmp", tabela="pt_atos", ato_id=ato_id, tipo="APONTAMENTO",
        atribuicao="PROTESTO", agora=agora, cns=CNS, usuario=ESCREVENTE,
        dados=dict(dados), caminho=CAMINHO, referencia=referencia)


def _cancelar(con, numero, *, agora=AGORA):
    feito = AS.registrar_cancelamento_no_portal(con, numero=numero, motivo=MOTIVO,
                                                agora=agora, usuario=ESCREVENTE)
    con.commit()
    return feito


def _atender(con, p):
    CXP.atender(con, usuario=ESCREVENTE, protocolo=p["numero"], agora=AGORA)
    con.commit()


def _parar_de_atender(con):
    CXP.encerrar_atendimento(con, ESCREVENTE)
    con.commit()


def _usadas(con, item):
    return _banco(con).valor("SELECT coalesce(quantidade_usada, 0) FROM cx_protocolo_atos "
                             "WHERE id = %s", (item,))


def _creditos(con):
    return _banco(con).ler("SELECT * FROM cx_selo_creditos ORDER BY id")


def _com_dados(dados, codigo):
    novo = {k: dict(v) if isinstance(v, dict) else v for k, v in dados.items()}
    novo["ato"]["codigo"] = codigo
    return novo


# ------------------------------------------------- 1. o mesmo ato, o mesmo item


def test_reselar_o_mesmo_ato_usa_o_credito_sem_atendimento(aparelho):
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1, valor="80,00")
    _atender(con, p)
    numero = _selar(con)["numero"]
    assert _usadas(con, item) == 1

    feito = _cancelar(con, numero)
    assert feito["credito"]["situacao"] == SCR.ABERTO
    assert feito["credito"]["valor_centavos"] == 8000
    assert feito["credito"]["unidades"] == 1
    assert feito["credito"]["protocolo_id"] == p["protocolo_id"]
    assert _usadas(con, item) == 0                 # a unidade voltou ao item

    _parar_de_atender(con)                         # sem protocolo em atendimento
    r = _selar(con)
    assert r["selado"] is True and r["numero"] != numero
    assert _usadas(con, item) == 1                 # gastou a unidade de volta
    (c,) = _creditos(con)
    assert c["situacao"] == SCR.USADO
    assert (c["usado_por_tabela"], c["usado_por_ato_id"]) == ("pt_atos", 1)
    # nenhum lançamento nasceu do crédito
    assert not _banco(con).valor("SELECT count(*) FROM cx_lancamentos")


def test_o_credito_do_ato_vem_antes_do_protocolo_em_atendimento(aparelho):
    """Com outro item do mesmo código livre no protocolo, o selo novo do ato
    gasta a unidade do crédito, e não a do outro item."""
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con)["numero"]
    outro = _item(con, p["protocolo_id"], quitado=1)
    _cancelar(con, numero)
    assert _selar(con)["selado"] is True
    assert (_usadas(con, item), _usadas(con, outro)) == (1, 0)


def test_outro_ato_do_protocolo_usa_primeiro_o_item_do_credito(aparelho):
    con = _casa()
    p = _protocolo(con)
    livre = _item(con, p["protocolo_id"], quitado=1)        # o id menor
    do_credito = _item(con, p["protocolo_id"], quitado=1)
    _ligar(con, livre, ato_id=3)                            # ocupado por outro ato
    _atender(con, p)
    numero = _selar(con, ato_id=1)["numero"]
    assert _usadas(con, do_credito) == 1
    CXP.devolver_item(con, livre, quantas=1)                # o ato 3 soltou o item
    con.commit()
    _cancelar(con, numero)
    # o ato 2 do mesmo protocolo: o item do crédito vem na frente do de id menor
    assert _selar(con, ato_id=2)["selado"] is True
    assert (_usadas(con, livre), _usadas(con, do_credito)) == (0, 1)
    assert _creditos(con)[0]["situacao"] == SCR.USADO


# ------------------------------------------------- 2. o depósito prévio


def _pago_pelo_deposito(con, aparelho, *, saldo="100,00"):
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], valor="80,00")
    dep = _deposito(con, p["protocolo_id"], valor=saldo)
    _atender(con, p)
    numero = _selar(con)["numero"]
    assert _saldo(con, dep) == 2000
    return p, item, dep, numero


def test_deposito_volta_e_o_livro_mostra_a_volta_do_selo_cancelado(aparelho):
    import livro_deposito_previo as LDP
    con = _casa()
    p, item, dep, numero = _pago_pelo_deposito(con, aparelho)
    feito = _cancelar(con, numero)
    assert feito["credito"]["forma"] == AS.FORMA_DEPOSITO
    assert feito["credito"]["deposito_id"] == dep
    assert _saldo(con, dep) == 10000
    assert _banco(con).valor("SELECT quitado FROM cx_protocolo_atos WHERE id = %s",
                             (item,)) == 0     # a quitação do depósito saiu
    movs = LDP._debitos_do_selo(_banco(con))[dep]
    assert [m["valor"] for m in movs] == [8000, -8000]
    assert f"volta do selo {numero} cancelado" in movs[-1]["ato"]

    # o mesmo serviço de novo: o depósito paga outra vez, e o crédito fecha
    _parar_de_atender(con)
    assert _selar(con)["selado"] is True
    assert _saldo(con, dep) == 2000
    assert _creditos(con)[0]["situacao"] == SCR.USADO


def test_reselar_com_valor_menor_usa_o_deposito_e_deixa_o_troco(aparelho):
    con = _casa()
    p, item, dep, numero = _pago_pelo_deposito(con, aparelho)
    _cancelar(con, numero)
    menor = _item(con, p["protocolo_id"], codigo="16.2", valor="50,00")
    r = _selar(con, dados=_com_dados(PAGO, "16.2"))
    assert r["selado"] is True
    assert _saldo(con, dep) == 5000                # 100 − 50: o troco fica no depósito
    assert _usadas(con, menor) == 1 and _usadas(con, item) == 0
    assert _creditos(con)[0]["situacao"] == SCR.USADO


def test_reselar_com_valor_maior_nao_sai_e_nao_gasta_o_credito(aparelho):
    con = _casa()
    p, item, dep, numero = _pago_pelo_deposito(con, aparelho)
    _cancelar(con, numero)
    maior = _item(con, p["protocolo_id"], codigo="16.2", valor="150,00")
    r = _selar(con, dados=_com_dados(PAGO, "16.2"))
    assert r["selado"] is False
    assert _saldo(con, dep) == 10000               # nada debitado
    assert _usadas(con, maior) == 0
    assert _creditos(con)[0]["situacao"] == SCR.ABERTO


# ------------------------------------------------- 3. outro código


def test_item_de_outro_codigo_nao_consome_o_credito(aparelho):
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con)["numero"]
    _cancelar(con, numero)
    outro = _item(con, p["protocolo_id"], codigo="16.2", quitado=1)
    r = _selar(con, dados=_com_dados(PAGO, "16.2"))
    assert r["selado"] is True
    assert (_usadas(con, item), _usadas(con, outro)) == (0, 1)
    assert _creditos(con)[0]["situacao"] == SCR.ABERTO


# ------------------------------------------------- 4. sem reselagem


def test_sem_reselar_o_credito_fica_aberto_na_conferencia_e_fecha_devolvido(aparelho):
    from datetime import date
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con)["numero"]
    credito = _cancelar(con, numero)["credito"]

    achados = GC.regra_credito_de_selo_cancelado(con, date(2026, 10, 20))
    assert [a["chave"] for a in achados] == [f"CREDITO_SELO:{numero}"]
    assert "R$ 80,00" in achados[0]["titulo"] and p["numero"] in achados[0]["titulo"]
    assert any(nome == "CREDITO_SELO_CANCELADO" for nome, _ in GC.REGRAS)

    with pytest.raises(SCR.CreditoError, match="dez letras"):
        SCR.devolver_ao_cliente(con, credito["id"], motivo="curto", usuario="GERENTE",
                                agora=AGORA)
    con.rollback()
    feito = SCR.devolver_ao_cliente(con, credito["id"],
                                    motivo="estorno do PIX, recibo 12 do caixa",
                                    usuario="GERENTE", agora=AGORA)
    con.commit()
    assert feito["situacao"] == SCR.DEVOLVIDO
    assert _usadas(con, item) == 1                 # a unidade não paga mais selo
    assert not GC.regra_credito_de_selo_cancelado(con, date(2026, 10, 20))
    with pytest.raises(SCR.CreditoError, match="devolvido"):
        SCR.devolver_ao_cliente(con, credito["id"], motivo="de novo, por engano",
                                usuario="GERENTE", agora=AGORA)
    con.rollback()
    # e o selo seguinte do ato não acha pagamento
    _parar_de_atender(con)
    assert _selar(con)["selado"] is False


# ------------------------------------------------- 5. duas vezes


def test_cancelar_duas_vezes_nao_da_dois_creditos(aparelho):
    con = _casa()
    p = _protocolo(con)
    _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con)["numero"]
    _cancelar(con, numero)
    with pytest.raises(AS.AtoError, match="já consta cancelado"):
        _cancelar(con, numero)
    con.rollback()
    assert SCR.devolver_ao_caixa(con, numero=numero, agora=AGORA, usuario=ESCREVENTE,
                                 motivo=MOTIVO) is None
    assert CANC.espelhar_selos(con, tabela="pt_atos", ato_id=1, motivo=MOTIVO,
                               agora=AGORA, usuario=ESCREVENTE) == []
    con.commit()
    assert len(_creditos(con)) == 1


# ------------------------------------------------- 6. isento


def test_selo_isento_cancelado_nao_deixa_credito(aparelho):
    con = _casa()
    numero = _selar(con, dados=ISENTO)["numero"]
    feito = _cancelar(con, numero)
    assert feito["cobertura"] is None and feito["credito"] is None
    assert _creditos(con) == []


# ------------------------------------------------- 7. a certidão cancelada


def test_certidao_cancelada_devolve_a_unidade_da_tela_e_a_refeita_usa(aparelho):
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _ligar(con, item, ato_id=1)                    # a tela da certidão gastou a unidade
    numero = _selar(con, ato_id=1)["numero"]
    cobertura = _banco(con).um("SELECT * FROM cx_selo_coberturas")
    assert cobertura["unidades_gastas"] == 0       # o selo saiu pelo item ligado
    assert _usadas(con, item) == 1

    feito = CANC.concluir(con, tabela="pt_atos", ato_id=1, motivo=MOTIVO, agora=AGORA,
                          usuario=ESCREVENTE)
    con.commit()
    assert feito["selos_cancelados_localmente"] == [numero]
    (credito,) = feito["creditos_no_caixa"]
    assert credito["valor_centavos"] == 8000
    assert _usadas(con, item) == 0                 # voltou ao protocolo
    assert not _banco(con).valor(
        "SELECT count(*) FROM cx_item_do_ato WHERE tabela = 'pt_atos' AND ato_id = 1")

    # a certidão refeita é outro ato, do mesmo protocolo
    _atender(con, p)
    assert _selar(con, ato_id=2)["selado"] is True
    assert _usadas(con, item) == 1
    (c,) = _creditos(con)
    assert c["situacao"] == SCR.USADO and c["usado_por_ato_id"] == 2


def test_selo_cancelado_com_o_ato_de_pe_deixa_o_item_ligado_ao_ato(aparelho):
    """Sem a certidão cancelada, a unidade é do ato: o selo novo dele usa o
    mesmo item ligado, e outro ato não a pega."""
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _ligar(con, item, ato_id=1)
    numero = _selar(con, ato_id=1)["numero"]
    credito = _cancelar(con, numero)["credito"]
    assert credito["unidades"] == 0 and _usadas(con, item) == 1
    _atender(con, p)
    assert _selar(con, ato_id=2)["selado"] is False    # o item é do ato 1
    assert _creditos(con)[0]["situacao"] == SCR.ABERTO
    assert _selar(con, ato_id=1)["selado"] is True
    assert _creditos(con)[0]["situacao"] == SCR.USADO


# ------------------------------------------------- 8. outro mês


def test_mes_diferente_o_livro_e_o_item_seguem_o_selo_valido(aparelho):
    import livro_diario as LD
    con = _casa()
    bd = _banco(con)
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con, agora=AGORA)["numero"]
    bd.escrever("UPDATE sd_selos SET ambiente = 'PRODUCAO', texto = %s",
                ("Ato: 16.1, Emolumentos: R$ 70,00, FERC: R$ 10,00, Total: R$ 80,00",))
    con.commit()
    assert [r["selo"] for r in LD.receitas_do_mes(con, "2026-10")] == [numero]
    assert str(bd.valor("SELECT usado_em FROM cx_protocolo_atos WHERE id = %s",
                        (item,)))[:7] == "2026-10"

    _cancelar(con, numero, agora=NOVEMBRO)
    assert LD.receitas_do_mes(con, "2026-10") == []    # o cancelado sai do mês dele
    assert bd.valor("SELECT usado_em FROM cx_protocolo_atos WHERE id = %s", (item,)) is None

    novo = _selar(con, agora=NOVEMBRO)["numero"]
    bd.escrever("UPDATE sd_selos SET ambiente = 'PRODUCAO', texto = %s WHERE numero = %s",
                ("Ato: 16.1, Emolumentos: R$ 70,00, FERC: R$ 10,00, Total: R$ 80,00", novo))
    con.commit()
    assert [r["selo"] for r in LD.receitas_do_mes(con, "2026-11")] == [novo]
    assert str(bd.valor("SELECT usado_em FROM cx_protocolo_atos WHERE id = %s",
                        (item,)))[:7] == "2026-11"
    c = _creditos(con)[0]
    assert c["criado_em"][:7] == "2026-11" and c["usado_em"][:7] == "2026-11"


# ------------------------------------------------- 9. o retificador


def test_cobertura_que_paga_outro_selo_vivo_nao_volta(aparelho):
    import selador_cliente as CL
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con)["numero"]
    bd = _banco(con)
    ref = bd.valor("SELECT referencia FROM sd_selos WHERE numero = %s", (numero,))
    bd.escrever("""INSERT INTO sd_selos (numero, texto, sid, caminho, atribuicao,
                       referencia, ambiente, obtido_em, tabela, ato_id)
                   VALUES ('SELORETIFICADOR01','Selo pago','sid-r',%s,'PROTESTO',%s,
                           'HOMOLOGACAO',%s,'pt_atos',1)""", (CAMINHO, ref, AGORA))
    CL.registrar_cancelamento(con, numero, motivo="retificado no Portal do Selo",
                              agora=AGORA, usuario=ESCREVENTE)
    assert SCR.devolver_ao_caixa(con, numero=numero, agora=AGORA, usuario=ESCREVENTE,
                                 motivo="retificado") is None
    con.commit()
    assert bd.valor("SELECT count(*) FROM cx_selo_coberturas")
    assert _usadas(con, item) == 1 and _creditos(con) == []


# ------------------------------------------------- 10. a cobertura presa


def test_selar_novamente_devolve_a_cobertura_presa_e_usa(aparelho):
    import selador_cliente as CL
    con = _casa()
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], quitado=1)
    _atender(con, p)
    numero = _selar(con, referencia="pt_atos:1:16.1:1")["numero"]
    # cancelado por um caminho que não devolvia (script, carga do acervo)
    CL.registrar_cancelamento(con, numero, motivo="cancelado por script antes",
                              agora=AGORA, usuario=ESCREVENTE)
    _banco(con).escrever("UPDATE pt_atos SET selo = NULL WHERE id = 1")
    con.commit()
    assert _usadas(con, item) == 1                 # preso
    from datetime import date
    achados = GC.regra_credito_de_selo_cancelado(con, date(2026, 10, 20))
    assert [a["chave"] for a in achados] == ["CREDITO_SELO_PRESO:pt_atos:1:16.1:1"]
    assert numero in achados[0]["titulo"]
    _parar_de_atender(con)
    r = _selar(con, referencia="pt_atos:1:16.1:1:R1")
    assert r["selado"] is True
    assert _usadas(con, item) == 1
    (c,) = _creditos(con)
    assert c["selo_numero"] == numero and c["situacao"] == SCR.USADO
    assert not GC.regra_credito_de_selo_cancelado(con, date(2026, 10, 20))


# ------------------------------------------------- 11. permissões


def _credito_na_casa(casa) -> tuple[int, int]:
    db = casa["db"]
    with db.transaction() as con:
        p = CXP.abrir(con, data_abertura="2026-10-19", agora=AGORA,
                      atribuicao="PROTESTO", interessado="CLIENTE DE EXEMPLO")
        bd = _banco(con)
        SCR.init_schema(con)
        cid = bd.escrever(
            """INSERT INTO cx_selo_creditos (selo_numero, forma, protocolo_id,
                   unidades, valor_centavos, motivo, situacao, criado_em)
               VALUES ('SELOEXEMPLOPERM1', 'LANCAMENTO', %s, 0, 8000,
                       'selo SELOEXEMPLOPERM1 cancelado: teste', 'ABERTO', %s)
               RETURNING id""", (p["protocolo_id"], AGORA))[0]["id"]
    return int(p["protocolo_id"]), int(cid)


def _entrar_como(casa, papel):
    from conftest import cg_login
    login = f"pessoa_{papel.lower()}"
    casa["db"].create_user(login, f"PESSOA {papel} DE EXEMPLO", "Senha#12345", papel)
    cg_login(casa["c"], login, "Senha#12345")


@pytest.mark.parametrize("papel, fecha", [("USER", False), ("MANAGER", True),
                                          ("ADMIN", True)])
def test_so_admin_e_gerente_fecham_o_credito(cg_casa, papel, fecha):
    import re
    casa = cg_casa
    protocolo_id, credito_id = _credito_na_casa(casa)
    _entrar_como(casa, papel)
    tela = casa["c"].get(f"/caixa/protocolos/{protocolo_id}")
    assert tela.status_code == 200
    html = tela.get_data(as_text=True)
    assert "Crédito de selo cancelado" in html and "SELOEXEMPLOPERM1" in html
    assert ("Devolvido ao cliente" in html) is fecha
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = casa["c"].post(
        f"/caixa/protocolos/{protocolo_id}/creditos-de-selo/{credito_id}/devolvido",
        data={"csrf_token": token, "motivo": "devolvido em dinheiro, recibo 7"})
    with casa["db"].connect() as con:
        situacao = _banco(con).valor("SELECT situacao FROM cx_selo_creditos WHERE id = %s",
                                     (credito_id,))
    if fecha:
        assert r.status_code == 302 and situacao == SCR.DEVOLVIDO
    else:
        assert r.status_code in (302, 403) and situacao == SCR.ABERTO
