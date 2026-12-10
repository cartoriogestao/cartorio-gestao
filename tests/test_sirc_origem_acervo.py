"""A ORIGEM `ACERVO` NÃO SE REMETE AO SIRC (PRJ-06, fase 4; 09/12/2026).

O lançamento direto do livro de papel (16/11/2026) grava `origem='ACERVO'` e,
em `data_ato`, a data da DIGITAÇÃO. A remessa do dia não conhecia essa origem:
três assentos antigos caíam em «Esperando remessa» como inclusão e como
alteração, retidos por falta de local ou de matrícula. O gestor já os tirava da
cobrança desde 26/11; faltava a remessa.

A guarda de baixo é a que importa: as listas das origens do acervo são a MESMA
em todo lugar que decide «isto é acervo, não ato desta casa». Uma origem nova
posta numa só faz este teste cair, e não espera alguém lembrar das outras.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import compliance                                                # noqa: E402
import gestor_conferencia as GCF                                 # noqa: E402
import rc_acervo_lote                                            # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_remessa import (AGORA, _assento, _ato, _con,      # noqa: E402,F401
                               _matricula, casa)


def test_as_listas_das_origens_do_acervo_sao_a_mesma():
    remessa = set(SIRC.ORIGENS_QUE_NAO_SE_REMETEM)
    assert remessa == set(GCF.ORIGENS_DO_ACERVO)
    assert remessa == set(compliance.ORIGENS_DO_ACERVO)
    assert remessa == set(rc_acervo_lote.ORIGENS)


def _do_acervo(con, *, numero, nome, situacao="ATIVO"):
    """Como o lançamento direto grava: data da digitação, origem ACERVO."""
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato,
               data_fato, situacao, origem, criado_em, matricula,
               ibge_local_nascimento)
           VALUES ('RC_A','NASCIMENTO',?,?,'2026-11-16','1958-03-02',?,
                   'ACERVO',?,?,1)""",
        (numero, nome, situacao, AGORA, _matricula(termo=numero)))
    return int(cur.lastrowid)


def test_o_acervo_lancado_do_livro_nao_cai_na_remessa(casa):
    con = _con(casa)
    with con:
        aid = _do_acervo(con, numero=4759, nome="DO LIVRO DE PAPEL")
        _ato(con, aid)                      # e a alteração dele também não
        daqui = _assento(con, nome="LAVRADO AQUI", numero=7)
    pendentes = SIRC.pendentes_de_remessa(con)
    ids = {int(p["assento_id"]) for p in pendentes}
    assert aid not in ids
    assert daqui in ids                     # o filtro não engoliu o ato da casa


def test_o_acervo_entra_na_conta_dos_que_ficam_de_fora(casa):
    con = _con(casa)
    with con:
        _do_acervo(con, numero=4466, nome="DO LIVRO DE PAPEL")
        _assento(con, nome="LAVRADO AQUI", numero=7)
    assert SIRC.quantos_ficam_de_fora_pelo_acervo(con) == 1


def test_o_acervo_cancelado_nao_vira_cancelamento(casa):
    con = _con(casa)
    with con:
        aid = _do_acervo(con, numero=134, nome="CANCELADO DO LIVRO",
                         situacao="CANCELADO")
    assert aid not in {int(p["id"]) for p in SIRC.pendentes_de_cancelamento(con)}
