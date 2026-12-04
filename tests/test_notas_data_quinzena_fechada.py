"""A lavratura recusa o ato com data de quinzena da CENSEC já fechada (S012).

ORDEM DO TITULAR, 04/12/2026: «Avisos e possíveis falhas futuras caso alguma
conduta vá errado (como os avisos que tem rascunho com data errada — isso
deveria ser visto pela IA revisora antes da lavratura)». O rascunho com data
numa quinzena já fechada é recusado na lavratura, antes do livro, e a ficha
diz por quê e dá a saída: «Trazer a data para hoje».

A conta de «fechada» é a do gestor (`agente_notas._quinzena_fechada`); estes
testes a conferem pelas duas pontas — a função e a tela.
"""
from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

import notas_censec as NC
from ri_web import data_por_extenso
from test_notas_lancamento_web import (abrir_ato, acao, ato_no_banco,  # noqa: F401
                                       serventia, tela)

HOJE = date(2026, 12, 4)


def _rascunho(data_iso: str, situacao: str = "EM_LAVRATURA") -> dict:
    return {"id": 1, "tipo": "PROCURACAO", "situacao": situacao, "data": data_iso}


# ----------------------------------------------------- a conta, sem tela

def test_data_em_quinzena_fechada_e_achada_com_o_prazo():
    f = NC.quinzena_fechada_do_rascunho(_rascunho("2026-10-02"), HOJE)
    assert f == {"data": "2026-10-02", "ano": 2026, "mes": 10, "quinzena": 1,
                 "prazo": "2026-10-20"}


def test_a_frase_da_trava_diz_a_quinzena_e_o_que_fazer():
    frase = NC.trava_da_data_do_rascunho(_rascunho("2026-10-02"), HOJE)
    assert "02/10/2026" in frase
    assert "1ª quinzena de 10/2026" in frase
    assert "já fechou na CENSEC" in frase and "prazo 20/10/2026" in frase
    assert "«Trazer a data para hoje»" in frase
    assert "apague o rascunho" in frase


@pytest.mark.parametrize("data_iso", [
    "2026-12-04",   # hoje
    "2026-12-01",   # a quinzena em curso
    "2026-11-20",   # a anterior, ainda no prazo (05/12)
    "2026-12-20",   # futura não é fechada
])
def test_quinzena_aberta_nao_trava(data_iso):
    assert NC.quinzena_fechada_do_rascunho(_rascunho(data_iso), HOJE) is None
    assert NC.trava_da_data_do_rascunho(_rascunho(data_iso), HOJE) is None


def test_a_anterior_fecha_no_dia_seguinte_ao_prazo():
    """A 2ª de 11/2026 fecha depois de 05/12/2026 — a régua do envio automático."""
    assert NC.quinzena_fechada_do_rascunho(_rascunho("2026-11-20"),
                                           date(2026, 12, 5)) is None
    assert NC.quinzena_fechada_do_rascunho(_rascunho("2026-11-20"),
                                           date(2026, 12, 6))["quinzena"] == 2


@pytest.mark.parametrize("situacao", ["LAVRADO", "SUSPENSO_SELO", "SEM_EFEITO"])
def test_ato_fora_da_lavratura_nao_trava(situacao):
    """O lavrado já está no livro com a data dele: não é rascunho."""
    assert NC.trava_da_data_do_rascunho(_rascunho("2026-10-02", situacao), HOJE) is None


@pytest.mark.parametrize("data", [None, "", "lixo", "2026-13-40"])
def test_data_ausente_ou_ruim_nao_quebra(data):
    assert NC.quinzena_fechada_do_rascunho(_rascunho(data), HOJE) is None


def test_a_conta_e_a_mesma_do_gestor():
    """Uma regra só: o que o gestor chama de fechada, a lavratura recusa."""
    import agente_notas as AGN
    for dias in range(0, 120, 3):
        d = (HOJE - timedelta(days=dias)).isoformat()
        assert (NC.quinzena_fechada_do_rascunho(_rascunho(d), HOJE) is None) == (
            AGN._quinzena_fechada(d, HOJE) is None), d


# ----------------------------------------------------- pela tela

def _com_data(s, ato_id: int, data_iso: str) -> None:
    con = sqlite3.connect(s["banco"])
    con.execute("UPDATE nt_atos SET data=? WHERE id=?", (data_iso, ato_id))
    con.commit()
    con.close()


def _velha() -> date:
    """Uma data que, pelo relógio de hoje, está sempre em quinzena fechada:
    60 dias atrás a quinzena acabou há mais de 45 dias, e o prazo é de 20."""
    return date.today() - timedelta(days=60)


def test_lavrar_com_data_de_quinzena_fechada_e_recusado(serventia):
    ato_id = abrir_ato(serventia)
    velha = _velha()
    acao(serventia, ato_id, acao="teor",
         teor=f"<p>Aos {data_por_extenso(velha)}, compareceu a parte.</p>")
    _com_data(serventia, ato_id, velha.isoformat())

    html = acao(serventia, ato_id, acao="lancar", paginas=2).get_data(as_text=True)

    assert "Ato NÃO lançado" in html
    q = NC.quinzena_de(velha.isoformat())
    assert f"{q[2]}ª quinzena de {q[1]:02d}/{q[0]}" in html
    assert "já fechou na CENSEC" in html
    a = ato_no_banco(serventia, ato_id)
    assert a["situacao"] == "EM_LAVRATURA"
    assert a["termo"] is None and a["folha"] is None
    assert a["data"] == velha.isoformat()


def test_a_ficha_avisa_e_oferece_trazer_a_data_para_hoje(serventia):
    ato_id = abrir_ato(serventia)
    _com_data(serventia, ato_id, _velha().isoformat())
    html = tela(serventia, f"/notas/atos/{ato_id}")
    assert 'id="data-do-ato"' in html
    assert 'value="data_para_hoje"' in html
    assert "já fechou na" in html


def test_trazer_a_data_para_hoje_troca_a_data_e_libera_a_lavratura(serventia):
    ato_id = abrir_ato(serventia)
    velha = _velha()
    acao(serventia, ato_id, acao="teor",
         teor=f"<p>Aos {data_por_extenso(velha)}, compareceu a parte.</p>")
    _com_data(serventia, ato_id, velha.isoformat())

    html = acao(serventia, ato_id, acao="data_para_hoje").get_data(as_text=True)
    assert "Data do ato trazida para hoje" in html
    a = ato_no_banco(serventia, ato_id)
    assert a["data"] == date.today().isoformat()
    # A data escrita no teor muda junto (a mesma troca do selo, relato #116).
    assert data_por_extenso(date.today()) in a["teor"]
    assert data_por_extenso(velha) not in a["teor"]
    assert 'id="data-do-ato"' not in tela(serventia, f"/notas/atos/{ato_id}")

    acao(serventia, ato_id, acao="lancar", paginas=2)
    lancado = ato_no_banco(serventia, ato_id)
    assert lancado["termo"] is not None and lancado["folha"] is not None


def test_data_de_hoje_lavra_sem_a_trava(serventia):
    ato_id = abrir_ato(serventia)
    acao(serventia, ato_id, acao="teor", teor="<p>teor de hoje</p>")
    assert ato_no_banco(serventia, ato_id)["data"] == date.today().isoformat()
    html = tela(serventia, f"/notas/atos/{ato_id}")
    assert 'id="data-do-ato"' not in html
    acao(serventia, ato_id, acao="lancar", paginas=2)
    assert ato_no_banco(serventia, ato_id)["termo"] is not None


def test_ato_lancado_nao_muda_de_data(serventia):
    ato_id = abrir_ato(serventia)
    acao(serventia, ato_id, acao="teor", teor="<p>teor</p>")
    acao(serventia, ato_id, acao="lancar", paginas=2)
    antes = ato_no_banco(serventia, ato_id)
    assert antes["situacao"] != "EM_LAVRATURA"
    _com_data(serventia, ato_id, "2026-01-02")

    html = acao(serventia, ato_id, acao="data_para_hoje").get_data(as_text=True)

    assert "Só o ato em lavratura muda de data" in html
    assert ato_no_banco(serventia, ato_id)["data"] == "2026-01-02"
