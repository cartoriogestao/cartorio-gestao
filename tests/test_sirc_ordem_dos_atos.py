"""A ALTERAÇÃO LEVA OS BLOCOS NA ORDEM DO XSD (PRJ-06, fase 4; 09/12/2026).

`registro{Especie}Alteracao` é um `xs:sequence`: todas as averbações, depois
as anotações, depois as retificações. Os blocos saíam na ordem da data do ato,
e a retificação lavrada antes de uma averbação saía antes dela — o XSD recusa
(assentos 8346 e 8399, medidos na réplica). Dentro de cada tipo, a data.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_nome_especial_registrado import (                 # noqa: E402,F401
    _lote_valido, _nascimento, casa)
from test_sirc_remessa import _ato, _con                         # noqa: E402

pytestmark = pytest.mark.lento


def _ordem(xml: str, especie: str) -> list[str]:
    return re.findall(rf"<(averbacoes|anotacoes|retificacoes){especie}>", xml)


def test_a_retificacao_mais_antiga_sai_depois_da_averbacao_e_passa_no_xsd(casa):
    con = _con(casa)
    r = _nascimento(con, "LUCAS INVENTADO ROCHA", 41)
    aid = r["assento_id"]
    _ato(con, aid, tipo="RETIFICACAO", data_ato="2026-10-01",
         fundamento="Retificação administrativa do nome da mãe, art. 110 da LRP")
    _ato(con, aid, tipo="AVERBACAO", data_ato="2026-10-16",
         fundamento="Averbação de reconhecimento de paternidade por escritura")
    _ato(con, aid, tipo="ANOTACAO", data_ato="2026-09-20",
         fundamento="Anotação do casamento do registrado, livro B-03")
    _ato(con, aid, tipo="AVERBACAO", data_ato="2026-09-01",
         fundamento="art. 347 do Código de Normas do TJMA")
    con.commit()
    alteracao = [p for p in SIRC.pendentes_de_remessa(con)
                 if p.get("atos") and int(p["assento_id"]) == aid]
    assert len(alteracao) == 1
    xml = _lote_valido(con, alteracao[0], "NASCIMENTO")
    assert _ordem(xml, "Nascimento") == [
        "averbacoes", "averbacoes", "anotacoes", "retificacoes"]
    # e as duas averbações, na ordem da data
    datas = re.findall(r"<dataAverbacao>([^<]{10})", xml)
    assert datas == sorted(datas) and len(datas) == 2


@pytest.mark.parametrize("especie, sufixo", [("CASAMENTO", "Casamento"),
                                             ("OBITO", "Obito"),
                                             ("NASCIMENTO", "Nascimento")])
def test_o_bloco_ordena_por_tipo_e_depois_pela_data(especie, sufixo):
    atos = [
        {"tipo": "RETIFICACAO", "data_ato": "2026-10-01",
         "fundamento": "Retificação lavrada primeiro"},
        {"tipo": "AVERBACAO", "data_ato": "2026-10-16",
         "fundamento": "Averbação lavrada por último"},
        {"tipo": "ANOTACAO", "data_ato": "2026-09-01",
         "fundamento": "Anotação lavrada antes de todas"},
        {"tipo": "AVERBACAO", "data_ato": "2026-09-05",
         "fundamento": "Averbação lavrada no meio"},
    ]
    xml = SIRC._bloco_dos_atos(especie, atos)
    assert _ordem(xml, sufixo) == [
        "averbacoes", "averbacoes", "anotacoes", "retificacoes"]
    assert xml.index("lavrada no meio") < xml.index("lavrada por último")
