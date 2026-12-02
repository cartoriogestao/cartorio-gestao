"""A desistência formalizada antes da intimação não paga emolumento (T043).

CN-MA (Prov. 28/2026), art. 881, § 2º: «Havendo desistência do apontamento a
protesto, desde que formalizada antes da realização da intimação do devedor,
não incidirão os emolumentos previstos em lei.» Decisão do titular: aplica às
desistências sem intimação efetuada.

Os testes provam, para a desistência formalizada sem intimação válida:
  * o arquivo DP não deixa o 17.4 devido, e o ato guarda por quê;
  * a ficha lavra sem caixa, sem lançamento e sem pedir selo — e recusa item,
    protocolo ou selo digitado nela;
  * o retorno leva custa ZERO na ocorrência «3» (posições 467–476);
  * o `CustasTitulo` informa retirada ZERO;
  * a forma «a receber pela CRA» não é oferecida nem aceita;
  * o selo do desfecho a deixa de fora, com a frase da decisão do titular.
E os casos-limite: o pedido recebido ANTES de uma intimação lançada depois
continua sem emolumento; a intimação cancelada não conta; o pedido de balcão
registrado na ficha formaliza pela data dele. Com intimação válida antes do
pedido, tudo fica como hoje (17.4 devido, trava do caixa, «a receber pela
CRA», custa cheia no retorno e no `CustasTitulo`).

Dados inventados: título, protocolo, apresentante e pessoas são fictícios.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import protesto as PT                                  # noqa: E402
import protesto_a_receber_cra as PAR                   # noqa: E402
import protesto_cra_custas as CUSTAS                   # noqa: E402
import protesto_desistencia as DS                      # noqa: E402
import protesto_desistencia_recebida as DSR            # noqa: E402
import protesto_desistencia_sem_intimacao as PDSI      # noqa: E402
import protesto_retorno as PR                          # noqa: E402
import protesto_selo_do_desfecho as PSD                # noqa: E402
from bd_nativo import banco as nativo                  # noqa: E402
from test_caixa_a_receber_cra import (CUSTA_467, _texto, _token,  # noqa: E402,F401
                                      s)

EXEMPLO_DP = (Path(__file__).parent / "cra_desistencia_exemplo.txt").read_bytes()
#: O protocolo e o número do título do arquivo DP de exemplo.
PROTOCOLO_DO_DP = "2608030003"
NUMERO_DO_DP = "NF-74654-/1"
ZERO_467 = "0000000000"


def _dia(dias_atras: int) -> str:
    return (date.today() - timedelta(days=dias_atras)).isoformat()


def _hoje() -> str:
    return date.today().isoformat()


def _titulo(s, n: int, *, origem: str = "CRA", dp_ha: int | None = None,
            intimacoes: tuple[tuple[int, int], ...] = (),
            protocolo: str | None = None, numero: str | None = None) -> int:
    """Título APONTADO (há 10 dias), com o DP recebido há `dp_ha` dias e as
    intimações `(há quantos dias, cancelada)`. Com intimação válida, INTIMADO.
    """
    numero = numero or f"ENSAIO/{n}"
    protocolo = protocolo or f"99130{n:05d}"
    dados = {"especie": "DMI", "numero_titulo": numero,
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
                                  origem_chave=f"T043:{n}",
                                  agora=_dia(10) + "T09:00:00")
        bd = nativo(con)
        intimado = any(not cancelada for _d, cancelada in intimacoes)
        bd.escrever("UPDATE pt_titulos SET situacao=%s, protocolo=%s WHERE id=%s",
                    ("INTIMADO" if intimado else "APONTADO", protocolo, tid))
        bd.escrever("""INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
                           origem, criado_em)
                       VALUES (%s,'APONTAMENTO',%s,'{}','MANUAL',%s)""",
                    (tid, _dia(10), _dia(10) + "T09:00:00"))
        for dias, cancelada in intimacoes:
            bd.escrever(
                """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
                       origem, criado_em, cancelado)
                   VALUES (%s,'INTIMACAO',%s,'{"modo": "PESSOAL"}','MANUAL',%s,%s)""",
                (tid, _dia(dias) + "T10:00:00", _dia(dias) + "T10:00:00",
                 int(cancelada)))
        if dp_ha is not None:
            cid = bd.escrever(
                """INSERT INTO pt_cra_consultas(tipo, operacao, pedida_em, resultado)
                   VALUES ('DP','CONSULTA',%s,'OK') RETURNING id""",
                (_dia(dp_ha) + "T08:00:00",))[0]["id"]
            bd.escrever(
                """INSERT INTO pt_cra_pedidos(consulta_id, tipo, chave, protocolo,
                       numero_titulo, titulo_id, estado, recebido_em)
                   VALUES (%s,'DP',%s,%s,%s,%s,'PENDENTE',%s)""",
                (cid, f"DP:T043:{n}", protocolo, numero, tid,
                 _dia(dp_ha) + "T08:00:00"))
    return tid


def _ficha(s, tid) -> str:
    return s["c"].get(f"/protesto/{tid}").get_data(as_text=True)


def _lancar(s, tid, **campos):
    from selador_de_bancada import ligar_o_selador
    dados = {"csrf_token": _token(_ficha(s, tid)), "ato": "DESISTENCIA",
             "motivo": "Desistência pedida pelo apresentante."}
    dados.update(campos)
    with ligar_o_selador(s, protocolo_pago=False) as aparelho:
        r = s["c"].post(f"/protesto/{tid}/lancar", data=dados,
                        follow_redirects=True)
        pedidos_de_selo = [p for p in aparelho.pedidos
                           if "/selo/" in str(p.get("caminho") or "")]
    return _texto(r.get_data(as_text=True)), pedidos_de_selo


def _um(s, sql, args=()):
    with s["db"].connect() as con:
        return nativo(con).um(sql, args)


def _ler(s, sql, args=()):
    with s["db"].connect() as con:
        return nativo(con).ler(sql, args)


def _desistencia(s, tid):
    return _um(s, """SELECT id, selo, detalhe_json, COALESCE(cancelado, 0) AS cancelado
                       FROM pt_atos WHERE titulo_id=%s AND tipo='DESISTENCIA'
                      ORDER BY id DESC LIMIT 1""", (tid,))


def _custa_no_retorno(s, ato_id) -> str:
    with s["db"].transaction() as con:
        PR.gerar(con, apresentante_codigo="001", dia=_hoje(),
                 agora=_hoje() + "T11:30:00", tipos=("SDTBFORTP",))
    linha = _um(s, """SELECT r.conteudo, t.protocolo FROM pt_retornos r
                        JOIN pt_atos a ON a.retorno_id = r.id
                        JOIN pt_titulos t ON t.id = a.titulo_id
                       WHERE a.id=%s""", (ato_id,))
    assert linha, "o ato não foi ao retorno"
    alvo = str(linha["protocolo"]).lstrip("0")
    for x in linha["conteudo"].replace("\r", "").split("\n"):
        if x[:1] == "1" and x[447:457].strip().lstrip("0") == alvo:
            assert x[457] == "3"
            return x[466:476]
    raise AssertionError("o título não está no retorno")


def _retirada_no_custas_titulo(s, tid):
    with s["db"].connect() as con:
        p = CUSTAS.pendentes(con, hoje=_hoje())
    [item] = [i for i in p["itens"] if i["titulo_id"] == tid] or [None]
    assert item, [f for f in p["fora"] if f["titulo_id"] == tid] or p.get("erro")
    [ret] = [e for e in item["emolumentos"] if e["tipo"] == CUSTAS.TIPO_RETIRADA]
    return ret["total_centavos"]


# ------------------------------------------------------------ a régua


def test_a_regua_dp_antes_de_qualquer_intimacao_e_sem_emolumento(s):
    tid = _titulo(s, 1, dp_ha=2)
    with s["db"].connect() as con:
        r = PDSI.antes_de_lavrar(con, tid, hoje=_hoje())
    assert r and r["origem"] == "CRA" and r["dia"] == _dia(2)
    assert "881, § 2º" in r["frase"]


def test_a_regua_dp_antes_e_intimacao_lancada_depois_continua_sem_emolumento(s):
    """O título intimado com o DP já recebido foi intimado indevidamente: a
    formalização foi antes, e é ela que conta."""
    tid = _titulo(s, 2, dp_ha=3, intimacoes=((1, 0),))
    with s["db"].connect() as con:
        assert PDSI.antes_de_lavrar(con, tid, hoje=_hoje())["dia"] == _dia(3)


def test_a_regua_dp_depois_da_intimacao_valida_paga(s):
    tid = _titulo(s, 3, dp_ha=1, intimacoes=((3, 0),))
    with s["db"].connect() as con:
        assert PDSI.antes_de_lavrar(con, tid, hoje=_hoje()) is None


def test_a_regua_intimacao_do_mesmo_dia_conta_como_feita(s):
    tid = _titulo(s, 4, dp_ha=2, intimacoes=((2, 0),))
    with s["db"].connect() as con:
        assert PDSI.antes_de_lavrar(con, tid, hoje=_hoje()) is None


def test_a_regua_intimacao_cancelada_nao_conta(s):
    tid = _titulo(s, 5, dp_ha=1, intimacoes=((3, 1),))
    with s["db"].connect() as con:
        assert PDSI.antes_de_lavrar(con, tid, hoje=_hoje())


def test_a_regua_pedido_da_cra_recusado_nao_formaliza(s):
    tid = _titulo(s, 6, dp_ha=5, intimacoes=((3, 0),))
    with s["db"].transaction() as con:
        nativo(con).escrever("UPDATE pt_cra_pedidos SET estado='TRATADO' "
                             "WHERE titulo_id=%s", (tid,))
    with s["db"].connect() as con:
        # sem pedido que valha, a formalização é hoje — e a intimação veio antes
        assert PDSI.antes_de_lavrar(con, tid, hoje=_hoje()) is None


# ---------------------------------------------- o arquivo DP (aplicar)


@pytest.mark.parametrize("intimacoes,devido", [
    ((), False),                 # sem intimação nenhuma
    (((1, 0),), False),          # intimado DEPOIS do DP
    (((4, 1),), False),          # intimação cancelada
    (((4, 0),), True),           # intimado ANTES do DP: como hoje
])
def test_o_arquivo_dp_so_deixa_o_17_4_devido_com_intimacao_antes(s, intimacoes, devido):
    tid = _titulo(s, 10, dp_ha=2, intimacoes=intimacoes,
                  protocolo=PROTOCOLO_DO_DP, numero=NUMERO_DO_DP)
    with s["db"].transaction() as con:
        r = DS.aplicar(con, EXEMPLO_DP, protocolos=[PROTOCOLO_DO_DP],
                       agora=_hoje() + "T09:30:00", nome_arquivo="DP0010508.261",
                       usuario="escrevente")
    assert len(r["aplicados"]) == 1, r["recusados"]
    ato = _desistencia(s, tid)
    devidos = _ler(s, """SELECT servico, situacao FROM pt_emolumentos_diferidos
                          WHERE titulo_id=%s AND tipo_ato='DESISTENCIA'""", (tid,))
    detalhe = json.loads(ato["detalhe_json"] or "{}")
    if devido:
        assert [(d["servico"], d["situacao"]) for d in devidos] == [(9774, "PENDENTE")]
        assert PDSI.CHAVE_NO_ATO not in detalhe
    else:
        assert devidos == []
        nota = detalhe[PDSI.CHAVE_NO_ATO]
        assert nota["formalizada_em"] == _dia(2) and nota["origem"] == "CRA"
        assert "881" in nota["fundamento"]


# ------------------------------------------------- a ficha (sem caixa)


def test_dp_antes_de_qualquer_intimacao_lavra_sem_caixa_e_sem_selo(s):
    tid = _titulo(s, 20, dp_ha=2)
    ficha = _ficha(s, tid)
    assert "data-desistencia-sem-emolumento" in ficha
    assert 'value="A_RECEBER_CRA"' not in ficha
    with s["db"].connect() as con:
        assert not PAR.pode_usar(con, tid, hoje=_hoje())

    txt, pedidos_de_selo = _lancar(s, tid)
    assert "sem emolumento" in txt and "decisão do titular" in txt, txt[:1500]
    ato = _desistencia(s, tid)
    assert ato and not ato["cancelado"] and not (ato["selo"] or "").strip()
    assert _um(s, "SELECT situacao FROM pt_titulos WHERE id=%s", (tid,))["situacao"] == "DESISTIDO"
    assert pedidos_de_selo == []
    # nada no caixa, nada devido
    assert not _ler(s, "SELECT id FROM cx_lancamentos")
    assert not _ler(s, """SELECT id FROM pt_emolumentos_diferidos
                           WHERE titulo_id=%s AND situacao='COBRADO'""", (tid,))
    assert PDSI.CHAVE_NO_ATO in json.loads(ato["detalhe_json"])
    assert _ler(s, "SELECT id FROM audit_logs WHERE action=%s",
                ("PROTESTO_DESISTENCIA_SEM_EMOLUMENTO",))

    # o retorno vai com ZERO na posição 467, e o CustasTitulo não o lista mais
    # (o título está desistido)
    assert _custa_no_retorno(s, ato["id"]) == ZERO_467
    with s["db"].connect() as con:
        assert PR._custa_da_retirada(con, {"ato_id": ato["id"]}) == ZERO_467

    # o selo do desfecho deixa de fora, com a frase, e não pede nada
    with s["db"].connect() as con:
        quadro = PSD.pendentes(con, titulo_id=tid)
        [fora] = quadro["de_fora"]
        assert fora["motivo"] == PDSI.FRASE_DO_SELO and not fora["espera_caixa"]
        assert not quadro["selaveis"] and not quadro["esperando"]
        with pytest.raises(PSD.SeloDesfechoError, match="decisão do titular"):
            PSD.preparar(con, eh_robo=False, usuario="escrevente",
                         agora=_hoje() + "T12:00:00", ato_id=ato["id"])


def test_dp_antes_e_intimacao_depois_tambem_lavra_com_zero(s):
    tid = _titulo(s, 21, dp_ha=3, intimacoes=((1, 0),))
    txt, pedidos_de_selo = _lancar(s, tid)
    ato = _desistencia(s, tid)
    assert ato and not ato["cancelado"], txt[:1500]
    assert pedidos_de_selo == []
    assert not _ler(s, "SELECT id FROM cx_lancamentos")
    assert _custa_no_retorno(s, ato["id"]) == ZERO_467


def test_a_desistencia_sem_emolumento_recusa_item_marcado_e_forma_a_receber(s):
    tid = _titulo(s, 22, dp_ha=2)
    txt, _ = _lancar(s, tid, cobrar="9774", forma_pagamento=PAR.FORMA)
    assert "não paga emolumento" in txt
    assert not _desistencia(s, tid)
    assert not _ler(s, "SELECT id FROM cx_lancamentos")
    assert _um(s, "SELECT situacao FROM pt_titulos WHERE id=%s", (tid,))["situacao"] == "APONTADO"


def test_intimacao_cancelada_nao_conta_na_ficha(s):
    tid = _titulo(s, 23, dp_ha=1, intimacoes=((3, 1),))
    txt, _ = _lancar(s, tid)
    ato = _desistencia(s, tid)
    assert ato and not ato["cancelado"], txt[:1500]
    assert not _ler(s, "SELECT id FROM cx_lancamentos")


def test_desistencia_de_balcao_registrada_antes_da_intimacao_e_zero(s):
    tid = _titulo(s, 24, origem="MANUAL")
    with s["db"].transaction() as con:
        DSR.registrar(con, tid, recebido_em=_dia(3), quem_pediu="CREDOR FICTICIO",
                      canal="BALCAO", agora=_hoje() + "T08:00:00",
                      usuario="escrevente")
        # a intimação lançada depois do pedido (o domínio hoje a recusaria;
        # ela vem do tempo em que não recusava)
        nativo(con).escrever(
            """INSERT INTO pt_atos(titulo_id, tipo, data_ato, detalhe_json,
                   origem, criado_em)
               VALUES (%s,'INTIMACAO',%s,'{}','MANUAL',%s)""",
            (tid, _dia(1) + "T10:00:00", _dia(1) + "T10:00:00"))
    with s["db"].connect() as con:
        r = PDSI.antes_de_lavrar(con, tid, hoje=_hoje())
    assert r and r["origem"] == "FICHA" and r["dia"] == _dia(3)
    txt, pedidos_de_selo = _lancar(s, tid)
    ato = _desistencia(s, tid)
    assert ato and not ato["cancelado"], txt[:1500]
    assert pedidos_de_selo == []
    assert not _ler(s, "SELECT id FROM cx_lancamentos")
    # lavrada, a régua continua respondendo pelo pedido (agora APLICADO)
    with s["db"].connect() as con:
        assert PDSI.da_desistencia(con, ato["id"])["origem"] == "FICHA"


# ------------------------------------ com intimação válida antes: como hoje


def test_dp_depois_da_intimacao_valida_fica_como_hoje(s):
    tid = _titulo(s, 30, dp_ha=1, intimacoes=((3, 0),))
    ficha = _ficha(s, tid)
    assert "data-desistencia-sem-emolumento" not in ficha
    assert 'value="A_RECEBER_CRA"' in ficha
    with s["db"].connect() as con:
        assert PAR.pode_usar(con, tid, hoje=_hoje())

    # a trava do caixa (#373): sem item, não lavra
    _txt, _ = _lancar(s, tid)
    assert not _desistencia(s, tid)
    assert _um(s, "SELECT situacao FROM pt_titulos WHERE id=%s", (tid,))["situacao"] == "INTIMADO"

    # com o 17.4 «a receber pela CRA», lavra, cobra e sela
    txt, pedidos_de_selo = _lancar(s, tid, cobrar="9774", forma_pagamento=PAR.FORMA)
    ato = _desistencia(s, tid)
    assert ato and not ato["cancelado"], txt[:1500]
    lan = _um(s, "SELECT * FROM cx_lancamentos WHERE origem_chave LIKE %s",
              (f"pt_atos:{ato['id']}:%",))
    assert lan and lan["forma_pagamento"] == PAR.FORMA
    assert pedidos_de_selo
    assert PDSI.CHAVE_NO_ATO not in json.loads(ato["detalhe_json"] or "{}")
    assert _custa_no_retorno(s, ato["id"]) == CUSTA_467


# ------------------------------------------------------------ CustasTitulo


def test_custas_titulo_informa_zero_sem_intimacao_e_o_valor_cheio_com_ela(s):
    sem = _titulo(s, 40)                                  # apontado, sem nada
    dp_antes = _titulo(s, 41, dp_ha=3, intimacoes=((1, 0),))
    cancelada = _titulo(s, 42, intimacoes=((2, 1),))
    intimado = _titulo(s, 43, intimacoes=((2, 0),))
    assert _retirada_no_custas_titulo(s, sem) == 0
    assert _retirada_no_custas_titulo(s, dp_antes) == 0
    assert _retirada_no_custas_titulo(s, cancelada) == 0
    assert _retirada_no_custas_titulo(s, intimado) == int(CUSTA_467)

    # o título sem intimação é intimado: o valor cheio volta
    with s["db"].transaction() as con:
        PT.lancar_intimacao(con, sem, modo="PESSOAL", agora=_hoje() + "T10:00:00")
    assert _retirada_no_custas_titulo(s, sem) == int(CUSTA_467)


def test_precos_com_a_retirada_sem_emolumento_so_zera_a_retirada():
    tabela = {"erro": None, "base_retirada": 1000, "base_cancelamento": 2000,
              "faixas_retirada": [(0, 100000, 500)],
              "faixas_cancelamento": [(0, 100000, 700)], "folhas_a_menos": 0}
    assert CUSTAS.precos(tabela, 5000) == {"retirada": 1500, "cancelamento": 2700}
    assert CUSTAS.precos(tabela, 5000, retirada_sem_emolumento=True) == {
        "retirada": 0, "cancelamento": 2700}
