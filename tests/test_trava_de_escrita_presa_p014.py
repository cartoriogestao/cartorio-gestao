"""Quem só lê não segura a trava única de gravação (P014, 22/12/2026).

O QUE ACONTECEU
    A rodada do gestor (07:30, 14:00 e 14:30) gravava a linha dela em
    `ge_execucoes` e só confirmava no fim: a conferência inteira, de 20 a 198 s,
    corria com a trava única na mão. O balcão espera 10 s e leva «database is
    locked». A abertura do banco fazia o mesmo com a leitura dos assentos.

O QUE ESTES TESTES CONFEREM
    Com duas conexões e a trava de verdade: outro balcão consegue gravar
    enquanto a conferência roda e enquanto o acervo é lido. Que a gravação dos
    achados continua sendo tudo ou nada. E que a rodada que quebra fica
    registrada — antes, o rollback levava a própria linha.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from bd_nativo import banco                                      # noqa: E402
import gestor_conferencia as GC                                  # noqa: E402
import gestor_rotina as GR                                       # noqa: E402
import gestor_schema as GS                                       # noqa: E402

HOJE = date(2026, 12, 22)


@pytest.fixture()
def casa(cg_casa):
    db = cg_casa["db"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", "Senha#12345", "ADMIN")
    con = sqlite3.connect(cg_casa["banco"])
    con.row_factory = sqlite3.Row
    yield db, con
    con.close()


def _o_balcao_grava(db, monkeypatch) -> bool:
    """Outra conexão tenta gravar agora. Espera curta: ou a trava está livre, ou não."""
    monkeypatch.setattr(type(db), "BUSY_TIMEOUT_MS", 200)
    try:
        with db.transaction() as con:
            banco(con).escrever(
                "INSERT INTO settings(key, value) VALUES ('p014', '1') "
                "ON CONFLICT (key) DO UPDATE SET value = excluded.value")
    except sqlite3.OperationalError as erro:
        assert "locked" in str(erro)
        return False
    return True


def test_o_balcao_grava_durante_a_conferencia_do_gestor(casa, monkeypatch):
    db, con = casa
    conferir, gravou = GC.conferir, {}

    def com_o_balcao_ao_lado(con, hoje, **kw):
        gravou["antes das regras"] = _o_balcao_grava(db, monkeypatch)
        achados = conferir(con, hoje, **kw)
        # Depois das 54 regras: se alguma pegou a trava, ela ainda está presa.
        gravou["depois das regras"] = _o_balcao_grava(db, monkeypatch)
        return achados

    monkeypatch.setattr(GC, "conferir", com_o_balcao_ao_lado)
    GR.rodar(con, HOJE)
    assert gravou == {"antes das regras": True, "depois das regras": True}


def test_a_rodada_que_quebra_fica_registrada_e_nao_grava_pela_metade(casa, monkeypatch):
    _db, con = casa

    def quebra(*_a, **_k):
        raise RuntimeError("regra de teste")

    monkeypatch.setattr(GR, "publicar_despacho", quebra)   # depois dos achados
    with pytest.raises(RuntimeError):
        GR.rodar(con, HOJE)
    bd = banco(con)
    rodada = bd.um("SELECT terminada_em, erro FROM ge_execucoes ORDER BY id DESC LIMIT 1")
    assert rodada and rodada["terminada_em"] and "regra de teste" in rodada["erro"]
    assert bd.valor("SELECT count(*) FROM ge_achados") == 0


def test_garantir_o_esquema_do_gestor_so_escreve_quando_falta(casa, monkeypatch):
    db, con = casa
    GS.garantir_gestor_schema(con)
    assert _o_balcao_grava(db, monkeypatch)
    bd = banco(con)
    bd.escrever("DROP TABLE ge_envios CASCADE")
    con.commit()
    GS.garantir_gestor_schema(con)
    con.commit()
    assert bd.tem_tabela("ge_envios")


def test_o_balcao_grava_enquanto_a_abertura_le_o_acervo(casa, monkeypatch):
    db, _con = casa
    import rc_campos_do_acervo
    import rc_local_presumido
    gravou = []
    for modulo in (rc_campos_do_acervo, rc_local_presumido):
        def com_o_balcao_ao_lado(con, _gravar=modulo.gravar, **kw):
            gravou.append(_o_balcao_grava(db, monkeypatch))
            return _gravar(con, **kw)
        monkeypatch.setattr(modulo, "gravar", com_o_balcao_ao_lado)
    db.init_schema()
    assert gravou == [True, True]
