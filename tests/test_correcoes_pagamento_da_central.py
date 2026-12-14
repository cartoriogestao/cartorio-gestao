"""O PAGAMENTO QUE A CRA REGISTRA, PELA FILA — 09/12/2026.

O caso: um título da CRA apontado em 2020 ficou APONTADO desde a migração. A
ficha dele na CRA diz PAGO (retorno de 20/07/2020); o E-Ofício não tem
ocorrência nem caixa. Em 30/10/2026 o mesmo desfecho se lançava por script
direto no banco; desde a decisão do oficial de 29/10, vai pela fila.

O QUE ESTES TESTES GUARDAM
    - propor não muda nada; o oficial aprova e o título fica PAGO, com o
      PAGAMENTO na data da CRA, sem selo, de origem EOFICIO e amarrado aos
      retornos de antes da virada;
    - o pagamento não volta à CRA no retorno, não vai ao XML da CENPROT e o
      título sai da rotina das custas da CRA;
    - as recusas: data da virada em diante, título com desfecho, título que
      não é da CRA, situação final, e sem o registro da virada;
    - o caminho de volta é tornar o ato sem efeito.

NOMES: os da fila (`mario` oficial, `carla` escrevente), sem nome real.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import correcoes_de_oficio as CDO  # noqa: E402
import protesto_cenprot_xml as PCXML  # noqa: E402
import protesto_cra_custas as CUSTAS  # noqa: E402
import protesto_retorno as PRT  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_correcoes_de_oficio import (AGORA, MOTIVO, _aprovar, _ato, _auditoria,  # noqa: E402
                                      _foto, _pessoas, _propor, _situacao, _titulo,
                                      _um)

TIPO = "PT_PAGAMENTO_CONFORME_A_CENTRAL"
DATA = "2020-07-20"


def _virada(db) -> int:
    with db.transaction() as con:
        return PRT._registro_do_eoficio(con, "SDTBFORTP", AGORA)


def _apontado(db, numero: str = "PC/1", situacao: str = "APONTADO") -> int:
    t = _titulo(db, situacao, numero)
    _ato(db, t, "APONTAMENTO", data="2020-07-17")
    return t


def _pagamentos(db, titulo_id: int) -> list[dict]:
    with db.connect() as con:
        return banco(con).ler(
            """SELECT id, data_ato, origem, selo, cancelado, retorno_id, detalhe_json,
                      observacao
                 FROM pt_atos WHERE titulo_id = %s AND tipo = 'PAGAMENTO'
                ORDER BY id""", (titulo_id,))


def test_o_tipo_esta_no_catalogo_do_protesto():
    t = CDO.CATALOGO[TIPO]
    assert t.atribuicao == CDO.ATRIBUICAO_PROTESTO
    assert [c[0] for c in t.campos] == ["titulo_id", "data_pagamento"]


def test_propor_nao_muda_nada_e_o_oficial_aprova(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    virada = _virada(db)
    t = _apontado(db)
    antes = _foto(db)
    proposta = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": DATA})
    assert proposta["ok"], proposta["recusas"]
    assert _foto(db) == antes
    assert any("fora do retorno" in a for a in proposta["avisos"])

    r = _aprovar(db, p["mario"], proposta["id"])
    assert r["ok"], r
    assert _situacao(db, t) == "PAGO"
    [pag] = _pagamentos(db, t)
    assert str(pag["data_ato"]) == DATA
    assert pag["origem"] == "EOFICIO"
    assert not str(pag["selo"] or "").strip()
    assert int(pag["cancelado"] or 0) == 0
    assert int(pag["retorno_id"]) == virada
    detalhe = json.loads(pag["detalhe_json"])
    assert detalhe["pagamento_conforme_a_central"] is True
    assert detalhe["data_na_central"] == DATA
    assert MOTIVO in pag["observacao"]
    linha = _um(db, "SELECT situacao FROM correcoes_de_oficio WHERE id = %s",
                (proposta["id"],))
    assert linha["situacao"] == CDO.APROVADA_EXECUTADA
    assert _auditoria(db, CDO.ACAO_EXECUTADA)


def test_o_pagamento_nao_volta_a_central_e_sai_das_custas(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _virada(db)
    t = _apontado(db)
    with db.connect() as con:
        assert t in {int(c["id"]) for c in CUSTAS._candidatos(con)}
    proposta = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": DATA})
    assert _aprovar(db, p["mario"], proposta["id"])["ok"]
    [pag] = _pagamentos(db, t)
    with db.connect() as con:
        assert pag["id"] not in {int(a["id"]) for a in PRT.pendentes(con)}
        lista = PCXML.pendentes(con, "D")
        assert pag["id"] not in {int(a["ato_id"]) for a in lista["entram"] + lista["fora"]}
        assert t not in {int(c["id"]) for c in CUSTAS._candidatos(con)}


def test_data_da_virada_em_diante_e_recusada(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _virada(db)
    t = _apontado(db)
    r = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": "2026-10-14"})
    assert not r["ok"] and any("pela ficha" in x for x in r["recusas"])


def test_titulo_com_desfecho_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _virada(db)
    t = _apontado(db, "PC/2", "PROTESTADO")
    _ato(db, t, "PROTESTO", data="2020-08-01")
    r = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": DATA})
    assert not r["ok"]
    assert any("PROTESTADO" in x for x in r["recusas"])
    assert any("PROTESTO válido" in x for x in r["recusas"])


def test_titulo_que_nao_veio_da_cra_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _virada(db)
    t = _apontado(db, "PC/3")
    with db.transaction() as con:
        banco(con).escrever("UPDATE pt_titulos SET origem = 'BALCAO' WHERE id = %s", (t,))
    r = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": DATA})
    assert not r["ok"] and any("não veio da CRA" in x for x in r["recusas"])


def test_sem_o_registro_da_virada_e_recusado(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    t = _apontado(db, "PC/4")
    r = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": DATA})
    assert not r["ok"] and any("retornos antes da virada" in x for x in r["recusas"])


def test_o_caminho_de_volta_e_tornar_o_ato_sem_efeito(cg_casa):
    db = cg_casa["db"]
    p = _pessoas(db)
    _virada(db)
    t = _apontado(db, "PC/5")
    proposta = _propor(db, p["carla"], TIPO, {"titulo_id": t, "data_pagamento": DATA})
    assert _aprovar(db, p["mario"], proposta["id"])["ok"]
    [pag] = _pagamentos(db, t)
    volta = _propor(db, p["carla"], "PT_ATO_SEM_EFEITO",
                    {"ato_ids": [pag["id"]], "ajustar_situacao": True})
    assert volta["ok"], volta["recusas"]
    assert _aprovar(db, p["mario"], volta["id"])["ok"]
    assert _situacao(db, t) == "APONTADO"
