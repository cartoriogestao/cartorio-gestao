"""O selo retificador do RI e as travas da base de cálculo — 03/12/2026.

O CASO (com números fictícios para tudo o que não é valor): um ato de
retificação georreferenciada (16.22.4.1) cujo item no caixa foi cobrado sobre
a base de R$ 553.298,87 — metade na 16.9, faixa 16.9.19, R$ 2.795,50. Na tela
de lavrar, a base foi digitada «553.298.87», lida como R$ 55.329.887,00, e o
selo saiu na faixa 16.9.36: Total de R$ 11.977,56 declarado ao Tribunal.

O QUE ESTES TESTES GUARDAM
    1. A leitura estrita da base recusa «553.298.87» e «55329887», e aceita as
       formas brasileiras; a tela de lavrar e a de selar recusam antes de gravar.
    2. A base digitada contra a base do item que paga o selo (trava a).
    3. O Total previsto pela faixa contra o valor do item, antes do aparelho:
       R$ 11.977,56 contra R$ 2.795,50 não é pedido, e a reserva se desfaz
       (trava b).
    4. O selo retificador: sai pela tentativa seguinte do SID SEM dar o antigo
       por cancelado; o antigo fica «a retificar no Portal» e nas contas; a
       cobertura é o mesmo item, sem cobrança nova; a confirmação fecha o
       antigo como retificado.
    5. A conferência: o Total do selo contra o item, e o retificador pendente.
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import ato_selado as AS                                              # noqa: E402
import caixa_protocolo as CXP                                        # noqa: E402
import selador                                                       # noqa: E402
import selo_retificador as SRET                                      # noqa: E402
from bd_nativo import banco                                          # noqa: E402
from caixa_schema import ValorAmbiguo, centavos_estrito              # noqa: E402

AGORA = "2026-11-17T13:17:07"
CNS = "000000"
QUEM = "MARIO EXEMPLO DOS SANTOS"
SENHA = "Senha#12345"
ANTIGO = "RETFIC000000EXEMPLOANTIGO001"
COM_VALOR = AS.CAMINHO_DO_ATO_DO_RI_COM_VALOR


# ------------------------------------------------------------- 1. a leitura


@pytest.mark.parametrize("digitado, esperado", [
    ("553.298,87", 55329887),
    ("553298,87", 55329887),
    ("553298.87", 55329887),
    ("1.234.567", 123456700),
    ("1.234.567,89", 123456789),
    ("R$ 1.234,56", 123456),
    ("70000", 7000000),
    ("", 0),
])
def test_a_base_brasileira_se_le(digitado, esperado):
    assert centavos_estrito(digitado) == esperado


@pytest.mark.parametrize("digitado", [
    "553.298.87",      # o do selo: ponto no lugar da vírgula
    "55329887",        # dígitos sem separador, a partir de R$ 1 milhão
    "553,298.87",      # formato americano
    "1,2,3", "abc", "-5,00",
])
def test_a_base_ambigua_se_recusa_dizendo_o_que_fazer(digitado):
    with pytest.raises(ValorAmbiguo) as erro:
        centavos_estrito(digitado)
    assert "553.298,87" in str(erro.value) or "negativ" in str(erro.value)


def test_a_recusa_dos_digitos_mostra_as_duas_leituras():
    with pytest.raises(ValorAmbiguo, match=r"55\.329\.887,00.*553\.298,87"):
        centavos_estrito("55329887")


# ------------------------------------------------------------- 2. base × item


def test_a_base_cem_vezes_maior_nao_bate_com_o_item():
    item = {"codigo_ato": "16.22.4.1", "base_calculo": "553.298,87",
            "protocolo_numero": "2026.11.1"}
    recado = AS.base_diverge_dos_itens(5532988700, [item], ["16.22.4.1"])
    assert "55.329.887,00" in recado and "553.298,87" in recado
    assert AS.base_diverge_dos_itens(55329887, [item], ["16.22.4.1"]) == ""
    # item sem base (valor fixo) ou de outro código não entra na conta
    assert AS.base_diverge_dos_itens(1, [item | {"base_calculo": ""}], ["16.22.4.1"]) == ""
    assert AS.base_diverge_dos_itens(1, [item], ["16.5"]) == ""


def test_o_subitem_da_faixa_e_o_mesmo_item():
    item = {"codigo_ato": "16.45.33", "base_calculo": "1.000,00"}
    assert AS.base_diverge_dos_itens(100000, [item], ["16.45"]) == ""
    assert AS.base_diverge_dos_itens(200000, [item], ["16.45"]) != ""


def test_a_tabela_da_faixa_do_item_do_ri():
    assert AS.tabela_da_faixa_do_selo_ri("16.22.4.1") == 6
    assert AS.tabela_da_faixa_do_selo_ri("16.9") == 6
    assert AS.tabela_da_faixa_do_selo_ri("16.3.12") == 5
    assert AS.tabela_da_faixa_do_selo_ri("16.45") == 9
    assert AS.tabela_da_faixa_do_selo_ri("16.5") is None
    # o 16.22.8.1 espera o titular conferir o texto do item (PR próprio)
    assert "16.22.8.1" not in AS.CODIGOS_TJ_BASE_METADE
    assert AS.tabela_da_faixa_do_selo_ri("16.22.8.1") is None


# ------------------------------------------------------------- a bancada


def _faixas(con):
    """A 16.9 com as duas faixas do caso, numa vigência só dela."""
    bd = banco(con)
    bd.escrever("UPDATE cx_vigencias SET vigente = 0")
    bd.escrever("""INSERT INTO cx_vigencias (codigo, descricao, vigente)
                   VALUES (99001, 'teste', 1)
                   ON CONFLICT (codigo) DO UPDATE SET vigente = 1""")
    bd.escrever("DELETE FROM cx_faixas WHERE vigencia = 99001")
    for de, ate, cod, total in (
            ("0,01", "273.294,81", "16.9.18", "2.500,00"),
            ("273.294,82", "341.618,50", "16.9.19", "2.795,50"),
            ("341.618,51", "8.068.892,63", "16.9.35", "11.000,00"),
            ("8.068.892,64", "999.999.999.999,99", "16.9.36", "11.977,56")):
        bd.escrever(
            """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, total)
               VALUES (6, 99001, %s, %s, %s, %s)""", (de, ate, cod, total))
    bd.escrever("""INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, total)
                   VALUES (5, 99001, '0,01', '999.999.999,99', '16.3.12', '1.173,09')""")


def _texto(numero, total):
    return (f"Poder Judiciário – TJMA. Selo: {numero}, 17/11/2026 13:17:07, "
            f"Ato: 16.22.4.1, Parte(s): FULANA DE EXEMPLO, Total R$ {total} "
            f"Emol R$ 1,00 FERC R$ 0,03 FADEP R$ 0,04 FEMP R$ 0,04 FERRFIS R$ 0,01 "
            f"Consulte em https://site-exemplo.invalid")


@pytest.fixture()
def aparelho(monkeypatch):
    """O aparelho de mentira: o mesmo SID devolve o mesmo selo; o Total sai
    da faixa da base, como no Tribunal."""
    import selador_cliente as CL
    pedidos = []

    def falso_selar(con, pasta, caminho, dados, *, referencia, atribuicao,
                    agora, cns, tentativa=1, usuario=None, **_):
        bd = banco(con)
        chave = selador.sid(cns, atribuicao, referencia, tentativa)
        ja = bd.um("SELECT numero, texto FROM sd_selos WHERE sid = %s", (chave,))
        if ja:
            return [selador.SeloGerado(numero=ja["numero"], texto=ja["texto"])]
        pedidos.append({"ref": str(referencia), "tentativa": tentativa,
                        "dados": dados})
        previsto = AS.total_previsto_do_selo(con, caminho=caminho, dados=dados)
        from caixa_schema import reais
        numero = f"RETFIC000000EXEMPLONOVO{len(pedidos):05d}"
        texto = _texto(numero, reais(previsto["total"]) if previsto else "0,00")
        bd.escrever(
            """INSERT INTO sd_selos(numero, texto, sid, caminho, atribuicao,
                   referencia, ambiente, obtido_em, obtido_por)
               VALUES (%s,%s,%s,%s,%s,%s,'HOMOLOGACAO',%s,%s)""",
            (numero, texto, chave, caminho, atribuicao, str(referencia), agora,
             usuario))
        return [selador.SeloGerado(numero=numero, texto=texto)]

    monkeypatch.setattr(CL, "selar", falso_selar)
    return pedidos


@pytest.fixture()
def casa(cg_casa_logada):
    db = cg_casa_logada["db"]
    db.set_settings({"ri_cns": CNS, "selo_tabela_custas_em": "2026-01-01"})
    with db.transaction() as con:
        _faixas(con)
        bd = banco(con)
        mid = bd.escrever(
            """INSERT INTO ri_matriculas (numero, livro, livro_norm, situacao,
                   tipo_ficha, criado_em)
               VALUES ('9001', '2-Q', '2-Q', 'ATIVO', 'ESTRUTURADA',
                       '2026-11-01T10:00') RETURNING id""")[0]["id"]
        p = CXP.abrir(con, data_abertura="2026-11-13", agora=AGORA, atribuicao="RI",
                      interessado="CLIENTE DE EXEMPLO")
        item = bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   quantidade, valor_total, quitado, base_calculo, origem_valor)
               VALUES (%s, 'Averbação de retificação (base 1/2, tabela 16.9)',
                       '16.22.4.1', 1, '2.795,50', 1, '553.298,87',
                       'FAIXA_METADE_16.9') RETURNING id""",
            (p["protocolo_id"],))[0]["id"]
    return cg_casa_logada | {"mid": int(mid), "item": int(item),
                             "protocolo": p}


def _ato(casa, *, numero=5, selo=None, base=5532988700):
    from ri_schema import hash_ato
    teor = f"AV-{numero}/9001 — Averbação de retificação de área (teste)."
    with casa["db"].transaction() as con:
        h = hash_ato("9001", "AV", numero, "2026-11-17", teor, None)
        return int(banco(con).escrever(
            """INSERT INTO ri_atos (matricula_id, tipo, numero, data_ato, teor,
                   teor_formato, cancelado, acervo, origem, hash_ato, lavrado_em,
                   selo_texto, codigo_tj, natureza_titulo, base_calculo_centavos)
               VALUES (%s, 'AV', %s, '2026-11-17', %s, 'texto', 0, 0, 'MANUAL', %s,
                       %s, %s, '16.22.4.1', 'Retificação de área', %s)
               RETURNING id""",
            (casa["mid"], numero, teor, h, AGORA, selo, base))[0]["id"])


def _selado_errado(casa):
    """O estado da produção depois do selo errado: ato com o selo de
    R$ 11.977,56 no razão, o item gasto e a cobertura ITEM_PAGO do item."""
    ato_id = _ato(casa, selo=ANTIGO)
    ref = f"ri_atos:{ato_id}"
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever(
            """INSERT INTO sd_selos(numero, texto, sid, caminho, atribuicao,
                   referencia, tabela, ato_id, ambiente, obtido_em, obtido_por,
                   usado_em)
               VALUES (%s,%s,%s,%s,'IMOVEL',%s,'ri_atos',%s,'HOMOLOGACAO',%s,%s,%s)""",
            (ANTIGO, _texto(ANTIGO, "11.977,56"), selador.sid(CNS, "IMOVEL", ref, 1),
             COM_VALOR, ref, ato_id, AGORA, QUEM, AGORA))
        CXP.consumir_item(con, casa["item"], ato_id=ato_id, tabela="ri_atos",
                          agora=AGORA, origem=CXP.ORIGEM_SELO, quem=QUEM)
        bd.escrever(
            """INSERT INTO cx_selo_coberturas (referencia, tabela, ato_id, forma,
                   protocolo_id, item_id, valor_centavos, usuario, criado_em,
                   situacao, unidades_gastas, confirmada_em)
               VALUES (%s,'ri_atos',%s,'ITEM_PAGO',%s,%s,279550,%s,%s,'CONFIRMADA',1,%s)""",
            (ref, ato_id, casa["protocolo"]["protocolo_id"], casa["item"], QUEM,
             AGORA, AGORA))
    return ato_id


def _envelope(base_reais):
    return AS.envelope_do_ato_do_ri(
        matricula="9001", numero_do_ato=5, escrevente=QUEM,
        versao_tabela="2026-01-01", descricao_natureza="Retificação de área",
        livro="2-Q", codigo_tj="16.22.4.1", base_calculo=base_reais,
        partes=[{"nome": "FULANA DE EXEMPLO"}])


def _selar(casa, ato_id, base_reais, referencia=None):
    return AS.selar_o_ato_lavrado(
        casa["db"], casa["dados"], tabela="ri_atos", ato_id=ato_id, tipo="AV",
        atribuicao="IMOVEL", agora=AGORA, cns=CNS, usuario=QUEM,
        dados=_envelope(base_reais), caminho=COM_VALOR,
        referencia=referencia or f"ri_atos:{ato_id}")


def _ler(casa, sql, args=()):
    with casa["db"].connect() as con:
        return banco(con).um(sql, args)


# ------------------------------------------------------------- 3. Total × item


def test_o_total_de_11977_contra_o_item_de_2795_nao_e_pedido(casa, aparelho):
    ato_id = _ato(casa)
    with casa["db"].transaction() as con:
        CXP.atender(con, usuario=QUEM, protocolo=casa["protocolo"]["numero"],
                    agora=AGORA)
        assert AS.total_previsto_do_selo(
            con, caminho=COM_VALOR, dados=_envelope(55329887.00))["total"] == 1197756
    r = _selar(casa, ato_id, 55329887.00)
    assert r["selado"] is False, r
    assert aparelho == [], "o selo de R$ 11.977,56 foi pedido ao aparelho"
    assert "11.977,56" in r["motivo"] and "2.795,50" in r["motivo"]
    # a reserva se desfez: nada debitado, nenhuma unidade gasta
    assert _ler(casa, "SELECT count(*) AS n FROM cx_selo_coberturas")["n"] == 0
    assert CXP.saldo_do_item(_ler(casa, "SELECT * FROM cx_protocolo_atos WHERE id=%s",
                                  (casa["item"],))) == 1

    certo = _selar(casa, ato_id, 553298.87)
    assert certo["selado"] is True, certo
    assert len(aparelho) == 1
    assert aparelho[0]["dados"]["baseCalculo"] == pytest.approx(276649.435)
    texto = _ler(casa, "SELECT texto FROM sd_selos WHERE numero=%s",
                 (certo["numero"],))["texto"]
    assert "Total R$ 2.795,50" in texto


def test_o_cabecalho_de_zero_conta_pelo_item_de_faixa_do_mesmo_protocolo(casa):
    """O balcão cobra o 16.3 pela faixa (16.3.12) e põe o «16.3» do catálogo, de
    R$ 0,00, para o selo achar o item do código — 5 dos 13 selos medidos na
    produção. A conferência do Total olha a faixa, onde está o dinheiro."""
    dados = AS.envelope_do_ato_do_ri(
        matricula="9001", numero_do_ato=6, escrevente=QUEM,
        versao_tabela="2026-01-01", descricao_natureza="Compra e venda",
        livro="2-Q", codigo_tj="16.3", base_calculo=100000.0,
        partes=[{"nome": "FULANA DE EXEMPLO"}])
    with casa["db"].transaction() as con:
        bd = banco(con)
        p = CXP.abrir(con, data_abertura="2026-11-20", agora=AGORA, atribuicao="RI",
                      interessado="OUTRO CLIENTE DE EXEMPLO")
        zero = bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   quantidade, valor_total, quitado, origem_valor)
               VALUES (%s, 'Registros de atos com valor declarado', '16.3', 1,
                       '0,00', 1, 'TABELA') RETURNING id""",
            (p["protocolo_id"],))[0]["id"]
        assert "R$ 0,00" in AS.total_diverge_do_item(
            con, caminho=COM_VALOR, dados=dados, item_id=zero)
        bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   quantidade, valor_total, quitado, origem_valor, base_calculo)
               VALUES (%s, 'Registro com valor declarado', '16.3.12', 1,
                       '1.173,09', 1, 'FAIXA', '100.000,00')""", (p["protocolo_id"],))
        assert AS.total_diverge_do_item(
            con, caminho=COM_VALOR, dados=dados, item_id=zero) == ""


# ------------------------------------------------------------- 4. o retificador


def test_o_retificador_sai_sem_cancelar_o_antigo_e_sem_cobranca_nova(casa, aparelho):
    ato_id = _selado_errado(casa)
    ref = f"ri_atos:{ato_id}"
    with casa["db"].transaction() as con:
        previsto = SRET.previa(con, codigo_tj="16.22.4.1", base_centavos=55329887)
        assert previsto["total"] == 279550 and previsto["faixa"] == "16.9.19"
        pedido = SRET.preparar(
            con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM, agora=AGORA,
            motivo="base enviada cem vezes maior", codigo_tj="16.22.4.1",
            base_nova_centavos=55329887, total_previsto=previsto)
        assert pedido["situacao"] == AS.RETIFICACAO_EMITINDO
        assert pedido["item_id"] == casa["item"]
        assert pedido["total_antigo_centavos"] == 1197756
        # o antigo deixou de ser «o selo do SID»: o retificador vai na tentativa 2
        assert AS.proxima_tentativa(con, cns=CNS, atribuicao="IMOVEL",
                                    referencia=ref) == 2

    r = _selar(casa, ato_id, 553298.87)
    assert r["selado"] is True, r
    assert aparelho[-1]["tentativa"] == 2
    novo = r["numero"]
    assert novo != ANTIGO

    with casa["db"].transaction() as con:
        feito = SRET.concluir(con, retificacao_id=pedido["id"], selo_novo=novo,
                              agora=AGORA)
    assert feito["situacao"] == AS.RETIFICACAO_A_RETIFICAR
    assert feito["total_novo_centavos"] == 279550
    # o antigo continua vivo no razão (nas contas) até a confirmação
    assert _ler(casa, "SELECT cancelado_em FROM sd_selos WHERE numero=%s",
                (ANTIGO,))["cancelado_em"] is None
    assert _ler(casa, "SELECT selo_texto FROM ri_atos WHERE id=%s",
                (ato_id,))["selo_texto"] == novo
    # a cobertura é a mesma: o item que pagou paga o retificador, sem unidade nova
    cob = _ler(casa, "SELECT count(*) AS n, max(item_id) AS item, "
                     "max(forma) AS forma FROM cx_selo_coberturas")
    assert (cob["n"], cob["item"], cob["forma"]) == (1, casa["item"], "ITEM_PAGO")
    assert CXP.saldo_do_item(_ler(casa, "SELECT * FROM cx_protocolo_atos WHERE id=%s",
                                  (casa["item"],))) == 0

    # pedir de novo devolve o MESMO retificador: não há terceiro selo
    de_novo = _selar(casa, ato_id, 553298.87)
    assert de_novo["numero"] == novo and len(aparelho) == 1
    with casa["db"].transaction() as con:
        with pytest.raises(SRET.RetificacaoRecusada, match="já tem o retificador"):
            SRET.preparar(con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM,
                          agora=AGORA, motivo="outra vez, por engano",
                          codigo_tj="16.22.4.1", base_nova_centavos=55329887)

    import gestor_conferencia as GC
    with casa["db"].connect() as con:
        pend = GC.regra_selo_retificador_pendente(con, date(2026, 12, 3))
        assert [a["chave"] for a in pend] == [f"SELO_RETIFICADOR:{ANTIGO}"]
        assert pend[0]["prazo"] == "2027-05-16"

    with casa["db"].transaction() as con:
        fechado = SRET.confirmar_no_portal(con, tabela="ri_atos", ato_id=ato_id,
                                           usuario=QUEM, agora=AGORA,
                                           nota="pedido 123 no Portal")
    assert fechado["situacao"] == AS.RETIFICACAO_RETIFICADO
    antigo = _ler(casa, "SELECT * FROM sd_selos WHERE numero=%s", (ANTIGO,))
    assert antigo["cancelado_em"] and "PORTAL" in antigo["motivo_cancelamento"]
    with casa["db"].connect() as con:
        assert GC.regra_selo_retificador_pendente(con, date(2026, 12, 3)) == []
        assert not [a for a in GC.regra_selo_cancelado_so_no_sistema(
            con, date(2026, 12, 3)) if ANTIGO in a["chave"]]
        assert AS.proxima_tentativa(con, cns=CNS, atribuicao="IMOVEL",
                                    referencia=ref) == 2


def test_o_retificador_com_a_base_errada_de_novo_nao_sai_e_o_antigo_volta(casa, aparelho):
    ato_id = _selado_errado(casa)
    with casa["db"].transaction() as con:
        pedido = SRET.preparar(
            con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM, agora=AGORA,
            motivo="base enviada cem vezes maior", codigo_tj="16.22.4.1",
            base_nova_centavos=5532988700)
    r = _selar(casa, ato_id, 55329887.00)
    assert r["selado"] is False and aparelho == []
    assert "11.977,56" in r["motivo"]
    with casa["db"].transaction() as con:
        SRET.falhou(con, retificacao_id=pedido["id"], erro=r["motivo"], agora=AGORA)
        assert AS.proxima_tentativa(con, cns=CNS, atribuicao="IMOVEL",
                                    referencia=f"ri_atos:{ato_id}") == 1
    assert _ler(casa, "SELECT count(*) AS n FROM cx_selo_coberturas")["n"] == 1


def test_o_ato_isento_nao_se_retifica_por_aqui(casa):
    ato_id = _selado_errado(casa)
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE ri_atos SET isento=1 WHERE id=%s", (ato_id,))
    with casa["db"].transaction() as con:
        with pytest.raises(SRET.RetificacaoRecusada, match="isento"):
            SRET.preparar(con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM,
                          agora=AGORA, motivo="motivo bastante longo",
                          codigo_tj="16.22.4.1", base_nova_centavos=1)


# ------------------------------------------------------------- 5. a conferência


def test_a_conferencia_aponta_o_total_diferente_do_item_no_mesmo_dia(casa):
    import gestor_conferencia as GC
    ato_id = _selado_errado(casa)
    with casa["db"].connect() as con:
        achados = GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 11, 17))
    assert len(achados) == 1
    a = achados[0]
    assert a["gravidade"] == "CRITICO" and a["regra"] == "SELO_TOTAL_DIVERGE_DO_COBRADO"
    assert "11.977,56" in a["titulo"] and "2.795,50" in a["titulo"]
    assert str(ato_id) in a["detalhe"]
    assert any(nome == "SELO_TOTAL_DIVERGE_DO_COBRADO" for nome, _ in GC.REGRAS)
    assert any(nome == "SELO_RETIFICADOR_PENDENTE" for nome, _ in GC.REGRAS)


# ------------------------------------------------------------- 6. as telas


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _ficha(casa):
    return casa["c"].get(f"/registro-imoveis/{casa['mid']}").get_data(as_text=True)


def test_selar_com_a_base_ambigua_recusa_e_nao_grava(casa):
    ato_id = _ato(casa, base=None)
    html = casa["c"].post(
        f"/registro-imoveis/ato/{ato_id}/selar", follow_redirects=True,
        data={"csrf_token": _token(_ficha(casa)), "natureza_titulo": "Retificação",
              "codigo_tj_selo": "16.22.4.1", "qtd_selo": "1",
              "base_calculo": "553.298.87"}).get_data(as_text=True)
    assert "ambíguo" in html and "553.298,87" in html
    assert _ler(casa, "SELECT base_calculo_centavos FROM ri_atos WHERE id=%s",
                (ato_id,))["base_calculo_centavos"] is None


def test_lavrar_com_a_base_ambigua_recusa_e_nada_se_lavra(casa):
    ficha = casa["c"].get(f"/registro-imoveis/{casa['mid']}?lavrar=1").get_data(as_text=True)
    html = casa["c"].post(
        f"/registro-imoveis/{casa['mid']}/atos", follow_redirects=True,
        data={"csrf_token": _token(ficha), "tipo": "AV",
              "teor": "Averbação de retificação de área.",
              "natureza_titulo": "Retificação", "codigo_tj": "16.22.4.1",
              "base_calculo": "553.298.87"}).get_data(as_text=True)
    assert "ambíguo" in html
    assert _ler(casa, "SELECT count(*) AS n FROM ri_atos WHERE matricula_id=%s",
                (casa["mid"],))["n"] == 0


def test_lavrar_com_a_base_diferente_do_item_recusa(casa):
    with casa["db"].transaction() as con:
        CXP.atender(con, usuario=QUEM, protocolo=casa["protocolo"]["numero"],
                    agora=AGORA)
    ficha = casa["c"].get(f"/registro-imoveis/{casa['mid']}?lavrar=1").get_data(as_text=True)
    html = casa["c"].post(
        f"/registro-imoveis/{casa['mid']}/atos", follow_redirects=True,
        data={"csrf_token": _token(ficha), "tipo": "AV",
              "teor": "Averbação de retificação de área.",
              "natureza_titulo": "Retificação", "codigo_tj": "16.22.4.1",
              "base_calculo": "55.329.887,00"}).get_data(as_text=True)
    assert "não é a base do item" in html, html[-3000:]
    assert _ler(casa, "SELECT count(*) AS n FROM ri_atos WHERE matricula_id=%s",
                (casa["mid"],))["n"] == 0


def test_o_selar_vem_preenchido_no_formato_brasileiro(casa):
    _ato(casa, base=55329887)
    html = _ficha(casa)
    assert 'value="553.298,87"' in html
    assert "55329887,00" not in html
    assert "cgEcoBase" in html


def test_a_tela_do_retificador_preve_emite_e_confirma(casa, aparelho):
    ato_id = _selado_errado(casa)
    html = _ficha(casa)
    assert "Selo retificador (para corrigir" in html and f"retificar-selo-{ato_id}" in html
    assert 'value="553.298,87"' in html, "a base oferecida é a do item"
    url = f"/registro-imoveis/ato/{ato_id}/selo-retificador"
    campos = {"motivo": "base enviada cem vezes maior", "codigo_tj": "16.22.4.1",
              "natureza_titulo": "Retificação de área", "base_calculo": "553.298,87"}

    # a base ambígua não passa nem para a prévia
    r = casa["c"].post(url, follow_redirects=True,
                       data=campos | {"csrf_token": _token(html),
                                      "base_calculo": "553.298.87"})
    assert "ambíguo" in r.get_data(as_text=True) and aparelho == []

    # 1º clique: a prévia
    r = casa["c"].post(url, follow_redirects=True,
                       data=campos | {"csrf_token": _token(html), "acao": "prever"})
    html = r.get_data(as_text=True)
    assert "Total previsto" in html and "2.795,50" in html and "16.9.19" in html
    assert aparelho == []
    assert 'name="total_visto" value="279550"' in html

    # sem marcar a conferência, não emite
    r = casa["c"].post(url, follow_redirects=True,
                       data=campos | {"csrf_token": _token(html), "acao": "emitir",
                                      "total_visto": "279550"})
    assert aparelho == []

    # 2º clique: emite
    r = casa["c"].post(url, follow_redirects=True,
                       data=campos | {"csrf_token": _token(html), "acao": "emitir",
                                      "total_visto": "279550",
                                      "confirmo_previa": "1"})
    html = r.get_data(as_text=True)
    assert len(aparelho) == 1 and aparelho[0]["tentativa"] == 2
    ret = _ler(casa, "SELECT * FROM sd_selos_retificacoes WHERE ato_id=%s",
               (ato_id,))
    assert ret["situacao"] == AS.RETIFICACAO_A_RETIFICAR
    assert f"a retificar no Portal do Selo pelo selo" in html
    assert "Retificação confirmada no portal" in html
    assert _ler(casa, "SELECT base_calculo_centavos FROM ri_atos WHERE id=%s",
                (ato_id,))["base_calculo_centavos"] == 55329887
    auditoria = _ler(casa, "SELECT count(*) AS n FROM audit_logs "
                           "WHERE action = 'RI_SELO_RETIFICADOR_EMITIDO'")
    assert auditoria["n"] == 1

    r = casa["c"].post(f"/registro-imoveis/ato/{ato_id}/selo-retificado",
                       follow_redirects=True,
                       data={"csrf_token": _token(html), "confirmo_portal": "1"})
    assert "Retificação registrada" in r.get_data(as_text=True)
    assert _ler(casa, "SELECT situacao FROM sd_selos_retificacoes WHERE ato_id=%s",
                (ato_id,))["situacao"] == AS.RETIFICACAO_RETIFICADO


def test_o_retificador_e_so_de_administrador_e_gerente(casa):
    ato_id = _selado_errado(casa)
    casa["db"].create_user("balcao", "QUEM ATENDE", SENHA, "USER")
    c = casa["app"].test_client()
    c.post("/login", data={"username": "balcao", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))})
    html = c.get(f"/registro-imoveis/{casa['mid']}").get_data(as_text=True)
    assert "Selo retificador (para corrigir" not in html
    r = c.post(f"/registro-imoveis/ato/{ato_id}/selo-retificador",
               data={"csrf_token": _token(html), "acao": "prever"})
    assert r.status_code in (302, 403)
    assert _ler(casa, "SELECT count(*) AS n FROM sd_selos_retificacoes")["n"] == 0


# ------------------------------------------------- 7. a revisão do #685 (03/12)


def test_o_carimbo_mostra_so_o_retificador_e_o_ato_guarda_os_emolumentos_novos(
        casa, aparelho):
    """Ponto 1 e 5: com a retificação pendente, a ficha e a certidão não saem
    com os dois selos; os emolumentos do ato passam a ser os do selo novo."""
    ato_id = _selado_errado(casa)
    antes = _ficha(casa)
    assert antes.count("11.977,56") >= 1
    with casa["db"].transaction() as con:
        pedido = SRET.preparar(
            con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM, agora=AGORA,
            motivo="base enviada cem vezes maior", codigo_tj="16.22.4.1",
            base_nova_centavos=55329887)
    r = _selar(casa, ato_id, 553298.87)
    with casa["db"].transaction() as con:
        SRET.concluir(con, retificacao_id=pedido["id"], selo_novo=r["numero"],
                      agora=AGORA)
        assert AS.selos_trocados_pelo_retificador(banco(con), [ANTIGO]) == {ANTIGO}
    assert _ler(casa, "SELECT emolumentos FROM ri_atos WHERE id=%s",
                (ato_id,))["emolumentos"] == "Total R$ 2.795,50 Emol R$ 1,00"
    depois = _ficha(casa)
    # o antigo só aparece no aviso («declarou R$ 11.977,56»), não no carimbo
    assert depois.count("11.977,56") == 1, depois.count("11.977,56")
    assert "2.795,50" in depois


def test_o_ato_sem_pagamento_gravado_nao_tem_retificador(casa):
    """Ponto 2: selo de antes da LX16, sem cobertura — o retificador não pode
    cobrir do zero e gastar o item de outro atendimento."""
    ato_id = _selado_errado(casa)
    with casa["db"].transaction() as con:
        banco(con).escrever("DELETE FROM cx_selo_coberturas")
    with casa["db"].transaction() as con:
        with pytest.raises(SRET.RetificacaoRecusada, match="sem pagamento registrado"):
            SRET.preparar(con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM,
                          agora=AGORA, motivo="base enviada cem vezes maior",
                          codigo_tj="16.22.4.1", base_nova_centavos=55329887)
    assert _ler(casa, "SELECT count(*) AS n FROM sd_selos_retificacoes")["n"] == 0


def test_o_pedido_parado_se_libera_na_tela(casa):
    """Ponto 3: o processo caiu entre o pedido e o fim — a ficha oferece a saída."""
    ato_id = _selado_errado(casa)
    with casa["db"].transaction() as con:
        SRET.preparar(con, tabela="ri_atos", ato_id=ato_id, usuario=QUEM,
                      agora=AGORA, motivo="base enviada cem vezes maior",
                      codigo_tj="16.22.4.1", base_nova_centavos=55329887)
    html = _ficha(casa)
    assert "está sendo pedido" in html and "Liberar o pedido parado" in html
    r = casa["c"].post(f"/registro-imoveis/ato/{ato_id}/selo-retificador/liberar",
                       follow_redirects=True, data={"csrf_token": _token(html)})
    html = r.get_data(as_text=True)
    assert "encerrado sem selo novo" in html
    assert _ler(casa, "SELECT situacao FROM sd_selos_retificacoes WHERE ato_id=%s",
                (ato_id,))["situacao"] == AS.RETIFICACAO_FALHOU
    assert "Selo retificador (para corrigir" in html
    # dentro do prazo, não é parado: o pedido pode estar no ar
    assert not SRET.pedido_parado(
        {"situacao": AS.RETIFICACAO_EMITINDO, "pedido_em": AGORA}, AGORA)


def test_a_virada_da_tabela_nao_barra_o_item_pago_na_tabela_velha(casa):
    """Ponto 4: pago em dezembro pela tabela velha, selado em janeiro pela nova."""
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever("""INSERT INTO cx_vigencias (codigo, descricao, vigente)
                       VALUES (99000, 'teste velha', 0)
                       ON CONFLICT (codigo) DO UPDATE SET vigente = 0""")
        bd.escrever("DELETE FROM cx_faixas WHERE vigencia = 99000")
        for de, ate, cod, total in (
                ("0,01", "341.618,50", "16.9.19", "2.700,00"),
                ("341.618,51", "999.999.999.999,99", "16.9.36", "11.500,00")):
            bd.escrever(
                """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, total)
                   VALUES (6, 99000, %s, %s, %s, %s)""", (de, ate, cod, total))
        bd.escrever("UPDATE cx_protocolo_atos SET valor_total='2.700,00' WHERE id=%s",
                    (casa["item"],))
        assert AS.total_diverge_do_item(
            con, caminho=COM_VALOR, dados=_envelope(553298.87),
            item_id=casa["item"]) == ""
        # a base cem vezes maior continua barrada nas duas vigências
        assert "NÃO foi pedido" in AS.total_diverge_do_item(
            con, caminho=COM_VALOR, dados=_envelope(55329887.00),
            item_id=casa["item"])


def test_o_retificador_que_nao_sai_devolve_o_ato_como_era(casa, aparelho):
    """Ponto 5: base, natureza e item gravados antes do pedido voltam se o
    selo não sair."""
    ato_id = _selado_errado(casa)
    html = _ficha(casa)
    url = f"/registro-imoveis/ato/{ato_id}/selo-retificador"
    campos = {"motivo": "base enviada cem vezes maior", "codigo_tj": "16.22.4.1",
              "natureza_titulo": "Outra natureza", "base_calculo": "553.298,87",
              "csrf_token": _token(html)}
    casa["c"].post(url, data=campos | {"acao": "prever"})
    # o item muda entre a prévia e a emissão: a trava barra o selo
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE cx_protocolo_atos SET valor_total='9,99' WHERE id=%s",
                            (casa["item"],))
    r = casa["c"].post(url, follow_redirects=True,
                       data=campos | {"acao": "emitir", "total_visto": "279550",
                                      "confirmo_previa": "1"})
    assert "NÃO saiu" in r.get_data(as_text=True) and aparelho == []
    ato = _ler(casa, "SELECT * FROM ri_atos WHERE id=%s", (ato_id,))
    assert ato["base_calculo_centavos"] == 5532988700
    assert ato["natureza_titulo"] == "Retificação de área"
    assert ato["codigo_tj"] == "16.22.4.1" and ato["selo_texto"] == ANTIGO


def test_a_cobertura_trocada_pede_a_ligacao_do_pagamento_e_nao_retificador(casa):
    """Ponto 6 (atos 4815/4817): o Total do selo bate com OUTRO item do mesmo
    protocolo — o selo está certo, a ligação é que está trocada."""
    import gestor_conferencia as GC
    _selado_errado(casa)
    with casa["db"].connect() as con:
        sem = GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 11, 17))
    assert "emita o selo retificador" in sem[0]["detalhe"]
    with casa["db"].transaction() as con:
        banco(con).escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   quantidade, valor_total, quitado)
               VALUES (%s, 'Registro do vizinho', '16.9.36', 1, '11.977,56', 1)""",
            (casa["protocolo"]["protocolo_id"],))
    with casa["db"].connect() as con:
        com = GC.regra_selo_total_diverge_do_cobrado(con, date(2026, 11, 17))
    assert "confira a ligação do pagamento" in com[0]["detalhe"]
    assert "emita o selo retificador" not in com[0]["detalhe"]


def test_o_quadro_do_retificador_so_abre_quando_o_total_nao_bate(casa):
    """G020, uso real de 03/12/2026: todo ato com selo mostrava «Emitir selo
    retificador (o selo X saiu com valor errado)», afirmando um erro que não
    existe. O título é neutro; o quadro abre, destacado, só com o alarme
    SELO_TOTAL_DIVERGE_DO_COBRADO daquele selo — e não na ligação trocada."""
    ato_id = _selado_errado(casa)
    marca = f'id="retificar-selo-{ato_id}"'

    def quadro(html):
        i = html.index(marca)
        return html[html.rindex("<details", 0, i):html.index("</summary>", i)]

    html = _ficha(casa)
    assert "saiu com valor errado)</summary>" not in html.replace(
        "Selo retificador (para corrigir um selo que saiu com valor errado)</summary>", "")
    assert "Selo retificador (para corrigir um selo que saiu com valor errado)" in html
    assert " open" in quadro(html) and "notice danger" in quadro(html)
    assert "declarou Total de" in html and "11.977,56" in html

    # o selo certo: o quadro fica recolhido e sem destaque
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE sd_selos SET texto=%s WHERE numero=%s",
                            (_texto(ANTIGO, "2.795,50"), ANTIGO))
    html = _ficha(casa)
    assert " open" not in quadro(html) and "notice danger" not in quadro(html)
    assert "declarou Total de" not in html

    # a ligação trocada (o Total bate com outro item do protocolo): recolhido
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever("UPDATE sd_selos SET texto=%s WHERE numero=%s",
                    (_texto(ANTIGO, "11.977,56"), ANTIGO))
        bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato,
                   quantidade, valor_total, quitado)
               VALUES (%s, 'Registro do vizinho', '16.9.36', 1, '11.977,56', 1)""",
            (casa["protocolo"]["protocolo_id"],))
    html = _ficha(casa)
    assert " open" not in quadro(html) and "declarou Total de" not in html
