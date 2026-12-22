"""A caixa GÊMEO da certidão de nascimento (@nomegemeos).

O molde da casa não tem @possuigemeos. A caixa pede o nome e a matrícula
do(s) gêmeo(s): nome em maiúsculas, hífen, MATRÍCULA e os dígitos sem
espaço. O vínculo é `gemeo_irmao_id`, nos dois sentidos. Sem ele, e com o
código 2 ou 3, a caixa diz SIM — mesmo que o blob tenha um nome antigo.
Sem gêmeo, os traços de antes. Nomes e matrículas daqui são fictícios.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import rc_certidao_odt as ODT                                         # noqa: E402
import rc_certidao_quadro as RCQ                                      # noqa: E402

AGORA = "2026-12-17T09:00"
MAT_A = "11111122334444555555666777777711"
MAT_B = "22222233445555666666777888888822"
MAT_C = "33333344556666777777888999999933"
TRACOS = "---------------------------------------------"


def _con(casa):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    return con


def _nasc(con, *, nome, numero, matricula="", ibge=2, irmao=None, ordem=None,
          dados="{}"):
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, matricula,
               data_ato, data_fato, situacao, origem, criado_em, ibge_gemeo,
               gemeo_irmao_id, gemeo_ordem, dados_json)
           VALUES ('RC_A','NASCIMENTO',?,?,?,?,?,'ATIVO','SISTEMA',?,?,?,?,?)""",
        (numero, nome, matricula, "2026-01-02", "2026-01-02", AGORA,
         ibge, irmao, ordem, dados))
    return int(cur.lastrowid)


def _caixa(con, aid) -> str:
    q = RCQ.quadro_da_certidao(
        con, {"assento_id": aid, "especie": "NASCIMENTO"}, {})
    return ODT.valores(q, {}, {})["@nomegemeos"]


def test_sim_nao_vira_traco_e_sem_gemeo_continua_traco():
    sim = ODT.valores({"gemeo": "SIM"}, {}, {})
    assert sim["@nomegemeos"] == "SIM"
    assert sim["@possuigemeos"] == "SIM"
    vazio = ODT.valores({}, {}, {})
    assert vazio["@nomegemeos"] == TRACOS
    assert vazio["@possuigemeos"] == "NÃO"


def test_o_vinculo_num_sentido_traz_nome_e_matricula(cg_casa):
    """Amarrar só um lado já cita o irmão nos dois assentos.

    Formato aprovado em 17/12/2026: nome em maiúsculas, hífen, MATRÍCULA
    e os 32 dígitos sem espaço.
    """
    con = _con(cg_casa)
    with con:
        b = _nasc(con, nome="Bruno de Exemplo", numero=2, matricula=MAT_B,
                  ordem=2)
        a = _nasc(con, nome="ANA DE EXEMPLO", numero=1, matricula=MAT_A,
                  irmao=b, ordem=1)
    caixa_a = _caixa(con, a)
    caixa_b = _caixa(con, b)
    assert caixa_a == f"BRUNO DE EXEMPLO - MATRÍCULA {MAT_B}"
    assert caixa_b == f"ANA DE EXEMPLO - MATRÍCULA {MAT_A}"
    assert TRACOS not in caixa_a


def test_trigemeos_os_dois_irmaos_aparecem(cg_casa):
    con = _con(cg_casa)
    with con:
        a = _nasc(con, nome="ANA DE EXEMPLO", numero=1, matricula=MAT_A,
                  ibge=3, ordem=1)
        b = _nasc(con, nome="BRUNO DE EXEMPLO", numero=2, matricula=MAT_B,
                  ibge=3, irmao=a, ordem=2)
        c = _nasc(con, nome="CAIO DE EXEMPLO", numero=3, matricula=MAT_C,
                  ibge=3, irmao=a, ordem=3)
        con.execute(
            "UPDATE rc_assentos SET gemeo_irmao_id=? WHERE id=?", (b, a))
    caixa = _caixa(con, a)
    assert caixa == (
        f"BRUNO DE EXEMPLO - MATRÍCULA {MAT_B}; "
        f"CAIO DE EXEMPLO - MATRÍCULA {MAT_C}")


def test_gemeo_sem_vinculo_sai_sim(cg_casa):
    con = _con(cg_casa)
    with con:
        gemeo = _nasc(con, nome="SOZINHO DE EXEMPLO", numero=1, ibge=2,
                      dados='{"strNomeGemeo": "NOME ANTIGO DE EXEMPLO"}')
        tri = _nasc(con, nome="TRES DE EXEMPLO", numero=2, ibge=3)
    assert _caixa(con, gemeo) == "SIM"
    assert _caixa(con, tri) == "SIM"


def test_sem_gemeo_mantem_os_tracos(cg_casa):
    con = _con(cg_casa)
    with con:
        unico = _nasc(con, nome="UNICO DE EXEMPLO", numero=1, ibge=1)
        vazio = _nasc(con, nome="SEM CODIGO DE EXEMPLO", numero=2, ibge=None)
    assert _caixa(con, unico) == TRACOS
    assert _caixa(con, vazio) == TRACOS
