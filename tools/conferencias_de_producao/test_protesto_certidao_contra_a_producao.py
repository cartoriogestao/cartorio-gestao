"""Conferência contra a produção, tirada de `tests/test_protesto_certidao.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_protesto_certidao.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_protesto_certidao_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import protesto_certidao as PC  # noqa: E402
from test_protesto_certidao import AGORA, HOJE, banco  # noqa: E402


ACERVO_REAL = Path(r"C:\ProgramData\CartorioGestao") / "acervo_eoficio.sqlite3"


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_real():
    """A certidao sobre os 1.366 titulos que a casa realmente protestou."""
    import acervo_carga as AC
    from ra_schema import init_ra_schema
    from rc_schema import init_rc_schema
    from rg_schema import init_rg_schema
    from ri_schema import init_ri_schema

    con = banco()
    # `rg_titulos` aponta para `cx_protocolos` (FK): o PostgreSQL cobra a FK
    # na criacao, e o banco da casa cria o caixa antes. Aqui basta o esqueleto.
    con.execute("CREATE TABLE IF NOT EXISTS cx_protocolos (id INTEGER PRIMARY KEY)")
    for iniciar in (init_rc_schema, init_rg_schema, init_ri_schema,
                    init_ra_schema):
        iniciar(con)
    AC.carregar_protesto(con, AC.abrir_acervo(ACERVO_REAL.parent), agora=AGORA)

    # Os atos que a carga passou a trazer em 25/08/2026, medidos.
    def q(sql: str) -> int:
        return int(con.execute(sql).fetchone()[0])

    # O acervo de produção continua crescendo. A régua é o piso já conferido,
    # não uma fotografia que fica vermelha toda vez que entram atos legítimos.
    assert q("SELECT COUNT(*) FROM pt_atos WHERE tipo='PROTESTO'") >= 1160
    assert q("SELECT COUNT(*) FROM pt_atos WHERE tipo='CANCELAMENTO'") >= 56

    # Quem tem protesto aparece; e o teor sai com o lugar dele.
    alvo = con.execute(
        """SELECT d.nome, d.documento_numero FROM pt_devedores d
             JOIN pt_atos a ON a.titulo_id=d.titulo_id AND a.tipo='PROTESTO'
            WHERE d.documento_numero IS NOT NULL LIMIT 1""").fetchone()
    desde = PC.data_limite(HOJE, 20)
    achados = PC.buscar(con, documento=alvo["documento_numero"], desde=desde,
                        autorizacao="DEVEDOR_ESCRITO")
    assert achados, "quem tem protesto no acervo tem de aparecer na busca"
    r = PC.emitir(con, nome=alvo["nome"], documento=alvo["documento_numero"],
                  achados=achados, hoje=HOJE, agora=AGORA, periodo_anos=20,
                  desde=desde, autorizacao="DEVEDOR_ESCRITO")
    assert r["tipo"] in ("POSITIVA", "CANCELAMENTO")
    assert "Livro" in r["teor"] and "fl." in r["teor"]

    # E quem nao tem sai negativa, sobre o mesmo acervo carregado.
    vazio = PC.buscar(con, nome="NOME QUE NÃO EXISTE NO ACERVO", desde=desde)
    assert vazio == []
    n = PC.emitir(con, nome="NOME QUE NÃO EXISTE NO ACERVO", documento="04785512388",
                  achados=vazio, hoje=HOJE, agora=AGORA)
    assert n["tipo"] == "NEGATIVA"
