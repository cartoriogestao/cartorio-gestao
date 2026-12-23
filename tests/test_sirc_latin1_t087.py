"""O texto ao SIRC em Latin-1 (T087, decisão D1 do titular, 15/12/2026).

A DECISÃO
    «trocar «—», «–», aspas curvas e «…» por equivalentes Latin-1 antes de
    qualquer envio ao SIRC.» O XML continua em UTF-8; o SIRC guarda Latin-1, e
    o «—» dos envios de 15/12 virou «¿» lá.

O QUE ESTES TESTES GUARDAM
    · a troca (`sirc_remessa.texto_para_o_sirc`): NFC, depois «—»/«–» → «-»,
      aspas curvas → retas, «…» → «...»; o resto fica como está;
    · `_tag` (o único lugar que escreve texto no XML) troca e escapa;
    · a alteração do acervo leva a anotação com «—» como «-», e a carga leva o
      nome com «’» como «'» — no XML e dentro do `.mrc`;
    · a inclusão antiga, que subiu com o «—» ou o «’», não vira «diferença
      que recusa» contra a alteração já trocada; a diferença de verdade, sim;
    · o `.mrc` guardado continua se abrindo pelo MD5 de antes.

Nomes e textos inventados.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    CNS, _con, _nascimento, _preparar, _subiu, _xml_da_inclusao, casa)

ANOTACAO = ("Anotação de casamento — livro B-12, folha 34, termo 567 – art. 107 "
            "da Lei 6.015/1973, com a nota “conferida” e o ‘visto’…")
ANOTACAO_NO_SIRC = ("Anotação de casamento - livro B-12, folha 34, termo 567 - art. 107 "
                    "da Lei 6.015/1973, com a nota \"conferida\" e o 'visto'...")


# ------------------------------------------------ a troca


@pytest.mark.parametrize("antes, depois", [
    ("A — B", "A - B"),
    ("A – B", "A - B"),
    ("“entre aspas”", '"entre aspas"'),
    ("‘simples’", "'simples'"),
    ("D’ÁVILA", "D'ÁVILA"),
    ("e assim…", "e assim..."),
    (ANOTACAO, ANOTACAO_NO_SIRC),
    ("João", "João"),                       # acento solto: NFC
    ("JOSÉ ÇÃO ü ß º ª « » §", "JOSÉ ÇÃO ü ß º ª « » §"),   # Latin-1: fica
    ("seta → e ỹ", "seta → e ỹ"),                 # fora da lista: fica
    ("  com espaços  ", "com espaços"),
    (None, ""),
    (0, "0"),
])
def test_a_troca(antes, depois):
    assert SIRC.texto_para_o_sirc(antes) == depois


def test_a_troca_da_lista_cabe_em_latin1_e_nao_muda_de_novo():
    texto = SIRC.texto_para_o_sirc("—–“”‘’… João")
    texto.encode("latin-1")
    assert SIRC.texto_para_o_sirc(texto) == texto


def test_a_tag_troca_e_escapa():
    assert SIRC._tag("x", "A “B” & C — D…") == '<x>A "B" &amp; C - D...</x>'
    assert SIRC._tag("x", None) == "<x></x>"


def test_o_bloco_do_ato_vai_trocado():
    xml = SIRC._bloco_dos_atos("NASCIMENTO", [
        {"data_ato": "2026-10-20", "tipo": "ANOTACAO", "fundamento": ANOTACAO}])
    assert f"<dadosComplementares>{ANOTACAO_NO_SIRC}</dadosComplementares>" in xml
    assert not set("—–“”‘’…") & set(xml)


# ------------------------------------------------ a alteração e a carga


def _anotacao(casa, aid, fundamento=ANOTACAO):
    con = _con(casa)
    con.execute("INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, origem, "
                "criado_em) VALUES (?,?,?,?,?,?)",
                (aid, "ANOTACAO", "2026-10-20", fundamento, "MANUAL", "2026-08-20T09:00"))
    con.commit()


def test_a_alteracao_leva_a_anotacao_com_o_hifen(casa):
    aid = _nascimento(casa, ato=None)
    _anotacao(casa, aid)
    mrc = _subiu(casa, aid)
    p = _preparar(casa, aid, mrc)
    assert p["retidos"] == [], p["retidos"]
    assert f"<dadosComplementares>{ANOTACAO_NO_SIRC}</dadosComplementares>" in p["xml"]
    assert not set("—–“”‘’…") & set(p["xml"])
    assert p["blocos"][0]["complemento"] == ANOTACAO_NO_SIRC
    assert ALTA.fora_do_xsd("NASCIMENTO", p["xml"]) == []
    assert p["comparacao"]["recusas"] == [], p["comparacao"]["recusas"]
    # o banco não muda
    assert _con(casa).execute("SELECT fundamento FROM rc_atos WHERE assento_id=?",
                              (aid,)).fetchone()[0] == ANOTACAO


def test_a_carga_leva_o_nome_com_o_apostrofo_reto(casa):
    aid = _nascimento(casa, nome="ANA D’ÁVILA INVENTADA", ato=None)
    xml = _xml_da_inclusao(casa, aid)
    assert "<nome>ANA D'ÁVILA INVENTADA</nome>" in xml and "’" not in xml
    mrc = SIRC.arquivo_mrc(xml, cns=CNS)
    dentro = ALTA.abrir_mrc(mrc, cns=CNS, hash_anotado=hashlib.md5(mrc).hexdigest()[:8])
    assert "<nome>ANA D'ÁVILA INVENTADA</nome>" in dentro


# ------------------------------------------------ a inclusão antiga


def test_comparar_a_troca_nao_e_diferenca():
    inclusao = {"nome": "ANA D’ÁVILA", "averbacoesNascimento[1]/dadosComplementares": ANOTACAO,
                "logradouroFiliacao": "RUA “A” — QUADRA 2…"}
    alteracao = {"nome": "ANA D'ÁVILA",
                 "averbacoesNascimento[1]/dadosComplementares": ANOTACAO_NO_SIRC,
                 "logradouroFiliacao": 'RUA "A" - QUADRA 2...'}
    c = ALTA.comparar(inclusao, alteracao)
    assert c["recusas"] == [] and c["a_confirmar"] == [] and c["permitidas"] == []
    assert c["iguais"] == 3


def test_comparar_a_diferenca_de_verdade_segue_recusando():
    c = ALTA.comparar({"nome": "ANA D’ÁVILA"}, {"nome": "ANA DAVILA"})
    assert [x["campo"] for x in c["recusas"]] == ["nome"]
    c = ALTA.comparar({"logradouroFiliacao": "RUA A — 2"}, {"logradouroFiliacao": "RUA A + 2"})
    assert [x["campo"] for x in c["recusas"]] == ["logradouroFiliacao"]


def test_a_inclusao_antiga_com_o_travessao_nao_recusa(casa):
    """A inclusão subiu antes da T087, com o «’» no nome; a alteração de agora
    leva o «'». O `.mrc` antigo se abre pelo MD5 de antes, e a comparação
    não recusa."""
    aid = _nascimento(casa, nome="ANA D’ÁVILA INVENTADA")
    novo = _xml_da_inclusao(casa, aid)
    antigo = novo.replace("D'ÁVILA", "D’ÁVILA")           # como subiu antes
    assert antigo != novo and "’" in antigo
    mrc = _subiu(casa, aid, antigo)
    md5 = hashlib.md5(mrc).hexdigest()
    p = _preparar(casa, aid, mrc)
    assert p["erro_do_mrc"] == "", p["erro_do_mrc"]
    assert p["mrc_md5"] == md5
    assert "<nome>ANA D'ÁVILA INVENTADA</nome>" in p["xml"]
    assert p["comparacao"]["recusas"] == [], p["comparacao"]["recusas"]
    assert p["pode_enviar"]
