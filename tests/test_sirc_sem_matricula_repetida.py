"""A guarda: esta casa NUNCA manda `indicadorMatriculaRepetida` ao SIRC (T057).

    O XSD declara o indicador na base do registro, e ele serve para o SIRC
    aceitar uma SEGUNDA matrícula igual. Matrícula repetida, aqui, é conserto
    do livro — e o «já existe registro civil com a mesma matrícula» quer dizer
    que o registro já está lá, não que se deva forçar outro.

    · a remessa, o envio automático e o cliente não têm a palavra no código;
    · a alteração sem ato a tira dos caminhos: não se informa, não se
      serializa, e se o retrato do SIRC-Web a trouxer, recusa.

Nomes e matrículas daqui são inventados.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao as ALT                                     # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao import (                                # noqa: E402,F401
    CHEIOS, _montar, casa, con)
from test_sirc_remessa import _assento, _con as _con_remessa     # noqa: E402

INDICADOR = "indicadorMatriculaRepetida"


@pytest.mark.parametrize("modulo", ["sirc_remessa.py", "sirc_envio_auto.py",
                                    "sirc_cliente.py"])
def test_quem_monta_e_manda_nao_tem_a_palavra_no_codigo(modulo):
    """Nem em código nem em comentário: quem precisar dela terá de mudar este
    teste, e a decisão fica escrita."""
    fonte = (RAIZ / modulo).read_text(encoding="utf-8")
    assert INDICADOR.lower() not in fonte.lower(), modulo


def test_a_remessa_montada_nao_leva_o_indicador(casa):
    c = _con_remessa(casa)
    aid = _assento(c, nome="LUCAS INVENTADO ROCHA", numero=51)
    c.commit()
    registro = dict(c.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, hora_fato, dnv FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())
    m = SIRC.montar(c, [registro], cns="000000")
    assert m["lotes"] and INDICADOR not in m["lotes"][0]["xml"]


@pytest.mark.parametrize("especie", sorted(ALT.ESPECIES))
def test_a_alteracao_nao_tem_o_indicador_nos_caminhos(especie):
    assert not [c for c in ALT.caminhos(especie) if INDICADOR in c]
    # e a serialização o pula mesmo que ele chegue por outro caminho
    xml = ALT._xml(especie, {INDICADOR: "2", "acervo": "1"})
    assert INDICADOR not in xml


@pytest.mark.parametrize("especie", sorted(CHEIOS))
def test_a_alteracao_recusa_o_indicador_informado_ou_no_retrato(con, especie):
    cheio, info = CHEIOS[especie]
    aid = cheio(con)
    assert _montar(con, aid, informados=info)["xml"]          # sem ele, sai
    r = _montar(con, aid, informados={**info, INDICADOR: "2"})
    assert r["xml"] == "" and any(INDICADOR in x for x in r["recusas"])
    r = _montar(con, aid, {INDICADOR: "2"}, informados=info)
    assert r["xml"] == "" and any(INDICADOR in x for x in r["recusas"])
