"""O ato sem fundamento no SIRC (T061, decisões do titular de 10/12/2026).

O QUE ESTES TESTES GUARDAM
    · a régua única `sirc_remessa.fundamento_valido`: vazio, curto (já sem a
      referência interna) e o texto que é SÓ a marca da importação do acervo
      («Transcrito do livro de papel (acervo), lote <12 hex>.», com ou sem
      « A nota não traz data; vale a do registro.») não são fundamento; a marca
      com qualquer coisa a mais, sem «(acervo)» ou nas outras formas de
      lançamento, é;
    · o motivo pela natureza SÓ no ato sem fundamento, e só onde o XSD da
      espécie tem o valor; sem complemento. Com fundamento, tudo como antes;
    · o que continua OUTROS sem fundamento, e a anotação e a retificação sem
      fundamento, ficam RETIDOS na remessa (`o_que_falta`) com o caminho da
      tela; acabaram «Anotação»/«Retificação» inventados;
    · a tela «SIRC: fundamento do ato» escreve o fundamento que falta (com
      auditoria) e nunca sobrescreve o válido;
    · o aviso de que a data do ato é a do registro, lido do fundamento original;
    · «CPF sempre pela natureza»: `cpf_347` vai como ANOTACAO_CPF com qualquer
      fundamento, com complemento só se for válido e nunca com a marca de
      lançamento do acervo, em forma nenhuma.

Textos inventados; o código do lote é de mentira.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    _con, _nascimento, _preparar, _subiu, casa)

MARCA = "Transcrito do livro de papel (acervo), lote 0123456789ab."
MARCA_OUTRO_LOTE = "Transcrito do livro de papel (acervo), lote fedcba987654."
SEM_DATA = " A nota não traz data; vale a do registro."
ILEGIVEL = ("Transcrito do livro de papel (acervo), importação de 09/11/2026. "
            "[Data não legível na transcrição do livro: o ato está com a data do "
            "registro.]")
FUNDAMENTO = ("Averbação de retificação administrativa do prenome, art. 110 da "
              "Lei 6.015/1973")


# ------------------------------------------------ a régua única


@pytest.mark.parametrize("texto", [
    None, "", "   ", "art. 347", "Curto",
    MARCA, MARCA_OUTRO_LOTE, MARCA + SEM_DATA, f"  {MARCA}  ",
    "(assento 8315); pendência rc_anotacoes 3",
    "Óbito (assento 8315); pendência rc_anotacoes 3",
])
def test_sem_fundamento(texto):
    assert not SIRC.fundamento_valido(texto)


@pytest.mark.parametrize("texto", [
    FUNDAMENTO,
    f"{MARCA} Averbação do CPF",                       # algo depois
    f"Conforme ofício: {MARCA}",                       # algo antes
    MARCA + SEM_DATA + " Conferido.",                  # depois do sufixo
    MARCA + " A nota não traz data.",                  # sufixo diferente
    "Transcrito do livro de papel, lote 0123456789ab.",   # sem «(acervo)»
    "Transcrito do livro de papel (acervo), lote 0123456789AB.",  # hex maiúsculo
    "Transcrito do livro de papel (acervo), lote 0123456789a.",   # 11 dígitos
    "Transcrito do livro de papel (acervo), importação de 09/11/2026.",
    "Transcrito do livro de papel (acervo), lançamento de 10/11/2026.",
    "Transcrito do livro de papel (acervo), lançado em 19/11/2026.",
    ILEGIVEL,
])
def test_fundamento_valido(texto):
    assert SIRC.fundamento_valido(texto)


# ------------------------------------------------ o motivo pela natureza


@pytest.mark.parametrize("especie, natureza, fundamento, motivo", [
    ("NASCIMENTO", "cpf_347", None, "ANOTACAO_CPF"),
    ("CASAMENTO", "cpf_347", MARCA, "ANOTACAO_CPF"),
    ("OBITO", "cpf_347", "", "ANOTACAO_CPF"),
    ("NASCIMENTO", "alteracao_nome", None, "ALTERACAO_NOME"),
    ("NASCIMENTO", "reconhecimento_filiacao", MARCA + SEM_DATA, "RECONHECIMENTO_FILIACAO"),
    # a espécie sem o valor no XSD: como antes
    ("CASAMENTO", "alteracao_nome", None, "OUTROS"),
    ("OBITO", "reconhecimento_filiacao", MARCA, "OUTROS"),
    # natureza sem motivo próprio: como antes
    ("NASCIMENTO", "retificacao", None, "OUTROS"),
    ("NASCIMENTO", "outra", MARCA, "OUTROS"),
    ("NASCIMENTO", None, "art. 347", "ANOTACAO_CPF"),      # o 4202: pelo texto, como hoje
    # COM FUNDAMENTO, A NATUREZA NÃO MANDA: o motivo sai do texto, como hoje
    ("NASCIMENTO", "alteracao_nome", FUNDAMENTO, "OUTROS"),
    ("NASCIMENTO", "reconhecimento_filiacao", FUNDAMENTO, "OUTROS"),
    ("NASCIMENTO", "cpf_347", FUNDAMENTO, "ANOTACAO_CPF"),     # o CPF: sempre pela natureza
    ("NASCIMENTO", "outra", "Averbação do CPF, art. 347 do CN", "ANOTACAO_CPF"),
])
def test_o_motivo(especie, natureza, fundamento, motivo):
    ato = {"tipo": "AVERBACAO", "natureza": natureza, "fundamento": fundamento}
    assert SIRC.motivo_da_averbacao(especie, ato) == motivo


def _bloco(especie, **ato):
    return SIRC._bloco_dos_atos(especie, [{"data_ato": "2026-10-20", **ato}])


def test_pela_natureza_vai_sem_complemento():
    xml = _bloco("NASCIMENTO", tipo="AVERBACAO", natureza="alteracao_nome",
                 fundamento=None)
    assert "<motivoAverbacao>ALTERACAO_NOME</motivoAverbacao>" in xml
    assert "dadosComplementares" not in xml
    xml = _bloco("NASCIMENTO", tipo="AVERBACAO", natureza="cpf_347", fundamento=MARCA)
    assert "<motivoAverbacao>ANOTACAO_CPF</motivoAverbacao>" in xml
    assert "dadosComplementares" not in xml and "lote" not in xml


@pytest.mark.parametrize("natureza", ["retificacao", "outra", "alteracao_nome"])
def test_com_fundamento_vai_como_antes(natureza):
    xml = _bloco("NASCIMENTO", tipo="AVERBACAO", natureza=natureza, fundamento=FUNDAMENTO)
    assert "<motivoAverbacao>OUTROS</motivoAverbacao>" in xml
    assert f"<dadosComplementares>{FUNDAMENTO}</dadosComplementares>" in xml


@pytest.mark.parametrize("tipo", ["ANOTACAO", "RETIFICACAO"])
def test_nao_se_inventa_o_texto(tipo):
    xml = _bloco("NASCIMENTO", tipo=tipo, fundamento=None)
    assert "Anotação" not in xml and "Retificação" not in xml
    assert "dadosComplementares" not in xml


# ------------------------------------------------ a retenção


@pytest.mark.parametrize("ato, trecho", [
    ({"tipo": "AVERBACAO", "natureza": None, "fundamento": None},
     "motivo OUTROS sem complemento"),
    ({"tipo": "AVERBACAO", "natureza": "outra", "fundamento": MARCA},
     "só a marca da importação"),
    ({"tipo": "AVERBACAO", "natureza": "retificacao", "fundamento": "Curto"},
     "o mínimo é 10"),
    ({"tipo": "ANOTACAO", "fundamento": MARCA + SEM_DATA}, "só a marca da importação"),
    ({"tipo": "ANOTACAO", "fundamento": ""}, "não se inventa"),
    ({"tipo": "RETIFICACAO", "fundamento": None}, "não se inventa"),
])
def test_fica_retido_com_o_caminho(ato, trecho):
    falta = SIRC.falta_do_fundamento("NASCIMENTO", {"data_ato": "2026-10-20", **ato}, 77)
    assert trecho in falta and "/rcpn/77/sirc-fundamento-do-ato" in falta


@pytest.mark.parametrize("especie, ato", [
    ("NASCIMENTO", {"tipo": "AVERBACAO", "natureza": "alteracao_nome", "fundamento": None}),
    ("NASCIMENTO", {"tipo": "AVERBACAO", "natureza": None, "fundamento": "art. 347"}),
    ("OBITO", {"tipo": "AVERBACAO", "natureza": "cpf_347", "fundamento": MARCA}),
    ("NASCIMENTO", {"tipo": "ANOTACAO", "fundamento": FUNDAMENTO}),
    ("NASCIMENTO", {"tipo": "ANOTACAO", "fundamento": ILEGIVEL}),
])
def test_nao_retem(especie, ato):
    assert SIRC.falta_do_fundamento(especie, ato, 77) == ""


@pytest.mark.parametrize("texto, sim", [
    (MARCA + SEM_DATA, True), (ILEGIVEL, True), (MARCA, False), (FUNDAMENTO, False),
])
def test_o_sinal_da_data_do_registro(texto, sim):
    assert SIRC.data_e_a_do_registro(texto) is sim


# ------------------------------------------------ na remessa e na alteração


def _com_ato(casa, *, tipo="AVERBACAO", fundamento=None, natureza=None):
    aid = _nascimento(casa, ato=None)
    con = _con(casa)
    con.execute("INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, "
                "natureza, origem, criado_em) VALUES (?,?,?,?,?,?,?)",
                (aid, tipo, "2026-10-20", fundamento, natureza, "MANUAL",
                 "2026-08-20T09:00"))
    con.commit()
    _subiu(casa, aid)
    return aid


def _registro(casa, aid):
    with casa["db"].connect() as con:
        assento = ALTA._assento(con, aid)
        return ALTA.registro_da_alteracao(assento, ALTA.atos_do_assento(con, aid))


def test_a_remessa_retem_o_sem_fundamento(casa):
    aid = _com_ato(casa, tipo="ANOTACAO", fundamento=MARCA)
    with casa["db"].connect() as con:
        faltas = SIRC.o_que_falta(con, _registro(casa, aid))
    assert any(f"/rcpn/{aid}/sirc-fundamento-do-ato" in f for f in faltas), faltas
    p = _preparar(casa, aid)
    assert not p["pode_enviar"] and any("só a marca da importação" in x
                                        for x in p["retidos"]), p["retidos"]


def test_a_alteracao_vai_pela_natureza(casa):
    aid = _com_ato(casa, fundamento=None, natureza="alteracao_nome")
    p = _preparar(casa, aid)
    assert p["retidos"] == [], p["retidos"]
    assert p["blocos"][0]["motivo"] == "ALTERACAO_NOME"
    assert p["blocos"][0]["complemento"] is None


@pytest.mark.parametrize("fundamento, natureza", [
    (MARCA + SEM_DATA, "cpf_347"),          # sem fundamento: vai pela natureza
    (ILEGIVEL, None),                        # fundamento válido: vai com ele
])
def test_a_tela_avisa_a_data_do_registro(casa, fundamento, natureza):
    aid = _com_ato(casa, fundamento=fundamento, natureza=natureza)
    p = _preparar(casa, aid)
    assert p["retidos"] == [], p["retidos"]
    assert p["blocos"][0]["data_do_registro"] is True
    html = casa["c"].get(f"/rcpn/{aid}/sirc-alteracao-acervo").get_data(as_text=True)
    assert "a data deste ato é a do registro, não a da nota" in html


# ------------------------------------------------ a tela do fundamento


def _token(casa, aid):
    html = casa["c"].get(f"/rcpn/{aid}/sirc-fundamento-do-ato").get_data(as_text=True)
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _gravar(casa, aid, texto):
    ato_id = _con(casa).execute("SELECT id FROM rc_atos WHERE assento_id=?",
                                (aid,)).fetchone()[0]
    casa["c"].post(f"/rcpn/{aid}/sirc-fundamento-do-ato",
                   data={"csrf_token": _token(casa, aid), "ato_id": ato_id,
                         "fundamento": texto}, follow_redirects=True)
    return ato_id


def _fundamento(casa, aid):
    return _con(casa).execute("SELECT fundamento FROM rc_atos WHERE assento_id=?",
                              (aid,)).fetchone()[0]


def _auditorias(casa, ato_id):
    return [json.loads(x[0]) for x in _con(casa).execute(
        "SELECT details FROM audit_logs WHERE action='RCPN_SIRC_FUNDAMENTO_DO_ATO' "
        "AND entity_id=? ORDER BY id", (ato_id,)).fetchall()]


@pytest.mark.parametrize("antes", [None, "Curto", MARCA, MARCA + SEM_DATA])
def test_a_tela_escreve_o_que_falta(casa, antes):
    aid = _com_ato(casa, tipo="ANOTACAO", fundamento=antes)
    ato_id = _gravar(casa, aid, FUNDAMENTO)
    assert _fundamento(casa, aid) == FUNDAMENTO
    auditoria = _auditorias(casa, ato_id)
    assert len(auditoria) == 1
    assert auditoria[0]["de"] == antes and auditoria[0]["para"] == FUNDAMENTO
    assert _preparar(casa, aid)["retidos"] == []


@pytest.mark.parametrize("antes", [FUNDAMENTO, ILEGIVEL, f"{MARCA} Averbação do CPF"])
def test_a_tela_nao_sobrescreve_fundamento_valido(casa, antes):
    aid = _com_ato(casa, tipo="ANOTACAO", fundamento=antes)
    ato_id = _gravar(casa, aid, "Outro fundamento qualquer, bem escrito")
    assert _fundamento(casa, aid) == antes
    assert _auditorias(casa, ato_id) == []


@pytest.mark.parametrize("novo", ["Curto", "x" * 1001, MARCA, "(assento 1); pendência rc_anotacoes 2 ok"])
def test_a_tela_recusa_o_que_nao_e_fundamento(casa, novo):
    aid = _com_ato(casa, tipo="ANOTACAO", fundamento=None)
    _gravar(casa, aid, novo)
    assert _fundamento(casa, aid) is None


# ------------------------------------------------ «CPF sempre pela natureza»

LANCAMENTOS = [
    "Transcrito do livro de papel (acervo), importação de 09/11/2026.",
    "Transcrito do livro de papel (acervo), lançamento de 10/11/2026.",
    "Transcrito do livro de papel (acervo), lançado em 19/11/2026.",
    "Transcrito do livro de papel (acervo), importação de 09/11/2026. [Data não "
    "legível na transcrição do livro: o ato está com a data do registro.]",
    "Transcrito do livro de papel (acervo), lançamento de 10/11/2026. [Data não "
    "legível na transcrição do livro: o ato está com a data do registro.]",
    MARCA, MARCA + SEM_DATA,
]


@pytest.mark.parametrize("especie", ["NASCIMENTO", "CASAMENTO", "OBITO"])
@pytest.mark.parametrize("fundamento", LANCAMENTOS + [None, "art. 347"])
def test_o_cpf_com_a_marca_vai_sem_complemento(especie, fundamento):
    xml = _bloco(especie, tipo="AVERBACAO", natureza="cpf_347", fundamento=fundamento)
    assert "<motivoAverbacao>ANOTACAO_CPF</motivoAverbacao>" in xml
    assert "dadosComplementares" not in xml


@pytest.mark.parametrize("fundamento, complemento", [
    (FUNDAMENTO, FUNDAMENTO),
    ("Averbação do CPF, art. 347 do Código de Normas", "Averbação do CPF, art. 347 do Código de Normas"),
    (f"{LANCAMENTOS[1]} CPF conferido na Receita", f"{LANCAMENTOS[1]} CPF conferido na Receita"),
    ("Averbação do CPF (assento 12); pendência rc_anotacoes 3", "Averbação do CPF"),
    ("y" * 1001, None),
])
def test_o_cpf_com_fundamento_de_verdade(fundamento, complemento):
    xml = _bloco("NASCIMENTO", tipo="AVERBACAO", natureza="cpf_347", fundamento=fundamento)
    assert "<motivoAverbacao>ANOTACAO_CPF</motivoAverbacao>" in xml
    if complemento is None:
        assert "dadosComplementares" not in xml
    else:
        assert f"<dadosComplementares>{complemento}</dadosComplementares>" in xml


@pytest.mark.parametrize("natureza", ["outra", "retificacao", None])
def test_a_marca_de_lancamento_segue_valendo_fora_do_cpf(natureza):
    xml = _bloco("NASCIMENTO", tipo="AVERBACAO", natureza=natureza,
                 fundamento=LANCAMENTOS[1])
    assert "<motivoAverbacao>OUTROS</motivoAverbacao>" in xml
    assert f"<dadosComplementares>{LANCAMENTOS[1]}</dadosComplementares>" in xml


def test_a_averbacao_do_cpf_sem_natureza_segue_como_antes():
    xml = _bloco("NASCIMENTO", tipo="AVERBACAO", natureza=None,
                 fundamento="Averbação do CPF, art. 347 do Código de Normas")
    assert "<motivoAverbacao>ANOTACAO_CPF</motivoAverbacao>" in xml
    assert "dadosComplementares" not in xml
