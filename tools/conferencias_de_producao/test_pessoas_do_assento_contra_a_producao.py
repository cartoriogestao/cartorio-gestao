"""Conferência contra a produção, tirada de `tests/test_pessoas_do_assento.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_pessoas_do_assento.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_pessoas_do_assento_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import sqlite3  # noqa: E402
import acervo_carga as AC  # noqa: E402
from test_pessoas_do_assento import AGORA, PAPEIS, banco  # noqa: E402


ACERVO_REAL = Path(r"C:\ProgramData\CartorioGestao\acervo_eoficio.sqlite3")


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_real(banco):
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    r = AC.carregar_rcpn(banco, acervo, agora=AGORA).como_dict()

    assert r["inseridos"] == 244
    # As pessoas do próprio assento: 193 registrados, 20+20 nubentes, 31
    # falecidos. Se algum dia isso mudar, é aqui que se vê.
    assert r["contagens"]["pessoas_registrado"] == 193
    assert r["contagens"]["pessoas_nubente1"] == 20
    assert r["contagens"]["pessoas_nubente2"] == 20
    assert r["contagens"]["pessoas_falecido"] == 31


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_contador_bate_com_a_tabela(banco):
    """A prova do defeito nº 2: contar tentativa em vez de entrada faz o
    número da tela concordar com o engano em vez de denunciá-lo."""
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    r = AC.carregar_rcpn(banco, acervo, agora=AGORA).como_dict()
    for papel in PAPEIS:
        na_tabela = banco.execute(
            "SELECT COUNT(*) n FROM rc_pessoas WHERE papel=?",
            (papel,)).fetchone()["n"]
        assert r["contagens"][f"pessoas_{papel.lower()}"] == na_tabela, papel


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_as_vinte_e_uma_datas_impossiveis_ficam_de_fora_e_avisadas(banco):
    """Elas não entram, e a rejeição fica escrita com o número do assento —
    para quem for à estante saber a quais ir.

    Certidão com data de nascimento falsa e IBGE com idade absurda são os dois
    piores que o campo vazio: campo vazio não afirma nada.
    """
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    r = AC.carregar_rcpn(banco, acervo, agora=AGORA).como_dict()

    sem_data = banco.execute(
        "SELECT COUNT(*) n FROM rc_pessoas "
        " WHERE papel IN ('REGISTRADO','NUBENTE1','NUBENTE2','FALECIDO')"
        "   AND data_nascimento IS NULL").fetchone()["n"]
    assert sem_data == 21
    assert AC.NASCE_DEPOIS_DO_ATO in r["motivos_do_aviso"]

    # e nenhuma das que entraram é impossível
    ruins = banco.execute(
        "SELECT COUNT(*) n FROM rc_pessoas p JOIN rc_assentos a"
        "    ON a.id = p.assento_id"
        " WHERE p.papel IN ('REGISTRADO','NUBENTE1','NUBENTE2','FALECIDO')"
        "   AND p.data_nascimento IS NOT NULL"
        "   AND p.data_nascimento > COALESCE(a.data_fato, a.data_ato)"
    ).fetchone()["n"]
    assert ruins == 0


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_nome_de_casada_entra_e_e_diferente_do_de_solteira(banco):
    """Medido: o segundo cônjuge muda de nome em 17 dos 20 casamentos, e o
    primeiro em 2. É o nome que a certidão de casamento tem de mostrar."""
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    AC.carregar_rcpn(banco, acervo, agora=AGORA)
    mudou = banco.execute(
        "SELECT COUNT(*) n FROM rc_pessoas"
        " WHERE papel='NUBENTE2' AND COALESCE(nome_pos,'') <> ''"
        "   AND TRIM(nome_pos) <> TRIM(nome)").fetchone()["n"]
    assert mudou == 17


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_a_carga_e_repetivel(banco):
    """Rodar de novo não duplica ninguém — e a segunda rodada acha zero, porque
    a passada procura assento sem pessoa **daquele papel**."""
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    AC.carregar_rcpn(banco, acervo, agora=AGORA)
    antes = banco.execute("SELECT COUNT(*) n FROM rc_pessoas").fetchone()["n"]
    segunda = AC.carregar_rcpn(banco, acervo, agora=AGORA).como_dict()
    depois = banco.execute("SELECT COUNT(*) n FROM rc_pessoas").fetchone()["n"]
    assert depois == antes
    for papel in PAPEIS:
        assert f"pessoas_{papel.lower()}" not in segunda["contagens"], papel


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_nenhum_assento_tem_dois_pais(banco):
    """A invariante, provada sobre os 244 assentos reais."""
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    AC.carregar_rcpn(banco, acervo, agora=AGORA)
    repetidos = banco.execute(
        "SELECT assento_id, papel, COUNT(*) n FROM rc_pessoas"
        " WHERE papel IN ('PAI','MAE') GROUP BY 1,2 HAVING COUNT(*) > 1").fetchall()
    assert not repetidos, [dict(r) for r in repetidos]


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_os_pais_dos_dois_conjuges_entram(banco):
    """Vinte e três pessoas que se perdiam — os pais do segundo cônjuge."""
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    AC.carregar_rcpn(banco, acervo, agora=AGORA)
    conta = dict(banco.execute(
        "SELECT papel, COUNT(*) FROM rc_pessoas"
        " WHERE papel LIKE '%NUBENTE%' AND papel <> 'NUBENTE1'"
        "   AND papel <> 'NUBENTE2' GROUP BY papel").fetchall())
    assert conta == {"PAI_NUBENTE1": 12, "MAE_NUBENTE1": 12,
                     "PAI_NUBENTE2": 12, "MAE_NUBENTE2": 12}


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_par_contraditorio_vira_aviso(banco):
    """Se os dois se dizem do mesmo sexo, um deles está errado no acervo — e a
    certidão pode sair com o pai no lugar da mãe. Quem for à estante precisa
    saber quais conferir."""
    acervo = sqlite3.connect(f"file:{ACERVO_REAL}?mode=ro", uri=True)
    acervo.row_factory = sqlite3.Row
    r = AC.carregar_rcpn(banco, acervo, agora=AGORA).como_dict()
    assert AC.FILIACAO_COM_SEXO_REPETIDO in r["motivos_do_aviso"]
