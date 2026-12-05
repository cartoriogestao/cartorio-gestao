"""NOTAS_LIVRO: folha e verso são posições diferentes do livro (S012, 04/12/2026).

O CASO MEDIDO
    No livro de Notas, um ato ocupa as folhas 36v a 37 e o seguinte só a 37v.
    A regra convertia a folha em número (36–37 × 37–37) e acusava a mesma
    folha: falso positivo. Só é repetição quando o MESMO LADO da mesma folha
    aparece em dois atos — como no caso real que continua: um ato nas folhas
    48 a 49 e outro nas 49 a 49v (a frente da 49 nos dois).

Dados inventados: só ids, números de folha e datas.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import agente_notas as AN                                        # noqa: E402

AGORA = "2026-10-09T08:00:00"
HOJE = date(2026, 10, 22)


@pytest.fixture()
def con(cg_casa):
    c = sqlite3.connect(cg_casa["banco"])
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def _livro(con) -> int:
    return int(con.execute(
        """INSERT INTO nt_livros (tipo, numero, folhas, folha_atual, encerrado, ativo,
               criado_em) VALUES ('PROCURACAO', '28', 200, 50, 0, 1, ?)""",
        (AGORA,)).lastrowid)


def _ato(con, livro, folha, folha_final, ini, fim, termo, *, lancado=True) -> int:
    campos = {"tipo": "PROCURACAO", "data": "2026-10-20", "situacao": "LAVRADO",
              "origem": "MANUAL", "criado_em": AGORA, "livro_id": livro,
              "livro": "28", "folha": folha, "folha_final": folha_final,
              "folha_inicial_num": ini, "folha_final_num": fim, "termo": termo,
              "serie": "PROCURACAO",
              "lancado_em": "2026-10-20T10:00:00" if lancado else None}
    return int(con.execute(
        f"INSERT INTO nt_atos ({','.join(campos)}) VALUES ({','.join('?' * len(campos))})",
        tuple(campos.values())).lastrowid)


def _folhas(con) -> list[dict]:
    return [a for a in AN.regra_livros(con, HOJE) if ":FOLHA:" in a["chave"]]


def test_ato_no_verso_da_folha_em_que_o_outro_termina_na_frente_nao_e_repeticao(con):
    livro = _livro(con)
    _ato(con, livro, "36v", "37", 36, 37, 101)
    _ato(con, livro, "37v", "37v", 37, 37, 102)
    assert _folhas(con) == []


def test_a_mesma_frente_em_dois_atos_continua_critico(con):
    livro = _livro(con)
    a1 = _ato(con, livro, "48", "49", 48, 49, 103)
    a2 = _ato(con, livro, "49", "49v", 49, 49, 104)
    [achado] = _folhas(con)
    assert achado["chave"] == f"NOTAS_LIVRO:nt_atos:{a2}:FOLHA:{a1}"
    assert achado["gravidade"] == "CRITICO"
    assert "48–49 × 49–49v" in achado["titulo"]


def test_os_dois_casos_juntos_so_acusam_o_real(con):
    livro = _livro(con)
    _ato(con, livro, "36v", "37", 36, 37, 101)
    _ato(con, livro, "37v", "37v", 37, 37, 102)
    a3 = _ato(con, livro, "48", "49", 48, 49, 103)
    a4 = _ato(con, livro, "49", "49v", 49, 49, 104)
    assert [a["chave"] for a in _folhas(con)] == [f"NOTAS_LIVRO:nt_atos:{a4}:FOLHA:{a3}"]


def test_folha_final_do_acervo_sem_verso_cobre_a_folha_inteira(con):
    """O ato do acervo veio com a folha como texto: «37» no fim não diz se ele
    acabou na frente ou no verso. Na dúvida, a conta cautelosa — a folha
    inteira —, e o ato do sistema no verso dela é acusado."""
    livro = _livro(con)
    velho = _ato(con, livro, "36", "37", 36, 37, None, lancado=False)
    novo = _ato(con, livro, "37v", "37v", 37, 37, 105)
    assert [a["chave"] for a in _folhas(con)] == [f"NOTAS_LIVRO:nt_atos:{novo}:FOLHA:{velho}"]
