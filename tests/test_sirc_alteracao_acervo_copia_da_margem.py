"""A cópia da margem que repete a averbação de CPF lavrada (T084).

O script «lancar_margem» copiou para a ficha, como ato (origem IMPORTACAO,
`origem_chave` ACERVO_TRANSCRITO:MARGEM:…, sem selo), as etiquetas da margem do
livro de papel. Onde o CPF já estava averbado aqui, a alteração do acervo levou
os dois atos, e o SIRC recebeu duas «Anotação de CPF». O que estes testes
guardam:

    · a cópia de CPF com o MESMO número da lavrada (só os dígitos) não vai;
    · a cópia sem número nenhum não vai, quando há CPF lavrado;
    · a cópia com OUTRO número, com número que não se lê inteiro, ou de outra
      natureza, vai como antes; e sem CPF lavrado nada sai;
    · a comparação com a inclusão segue limpa (só o bloco da lavrada);
    · a tela mostra «cópia da margem omitida: a averbação lavrada nº …»;
    · o banco não muda: a cópia fica na ficha.

**O SIRC nunca é chamado.** Nomes, matrículas e CPFs daqui são inventados (o
CPF é montado aqui, com o dígito calculado).
"""
from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    AGORA, _con, _nascimento, _preparar, _token, casa)
from test_sirc_alteracao_acervo_cpf_averbado import (           # noqa: E402
    CPF_A, CPF_B, _formatado, _subiu_sem_cpf_e_averbou, _teor)

pytestmark = pytest.mark.lento

SCRIPT = "lancar_margem (script, ordem do oficial 10/11/2026)"


def _etiqueta(numero: str) -> str:
    return ("AV-01/1.234– AVERBAÇÃO CPF: O registrado está inscrito no CPF/MF "
            f"sob o nº {numero}, conforme consulta realizada nesta data junto à "
            "base de dados da Receita Federal.")


def _copia(casa, aid, *, teor, natureza="cpf_347", criado_por=SCRIPT,
           origem_chave=None, tipo="AVERBACAO") -> int:
    con = _con(casa)
    cur = con.execute(
        "INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, natureza, "
        "teor, origem, origem_chave, criado_por, criado_em) "
        "VALUES (?,?,?,?,?,?,?,?,?,?)",
        (aid, tipo, "1980-05-10", None, natureza, teor, "IMPORTACAO",
         origem_chave if origem_chave is not None
         else f"ACERVO_TRANSCRITO:MARGEM:{aid}:L1", criado_por, AGORA))
    con.commit()
    return int(cur.lastrowid)


def _lavrada(casa, aid) -> int:
    return int(_con(casa).execute(
        "SELECT id FROM rc_atos WHERE assento_id=? AND origem='MANUAL'",
        (aid,)).fetchone()["id"])


def _ids(atos) -> list[int]:
    return sorted(int(x["id"]) for x in atos)


# ------------------------------------------------ a cópia que sai


@pytest.mark.parametrize("marca", [
    {},                                                          # as duas marcas
    {"criado_por": "importador"},                                # só a chave
    {"origem_chave": "outra"},                                   # só o script
])
def test_a_copia_com_o_mesmo_cpf_nao_vai(casa, marca):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=91, teor=_teor(CPF_A))
    copia = _copia(casa, aid, teor=_etiqueta(_formatado(CPF_A)), **marca)
    lavrada = _lavrada(casa, aid)
    p = _preparar(casa, aid, mrc)
    assert [(int(x["ato"]["id"]), int(x["lavrado"]["id"]))
            for x in p["omitidas"]] == [(copia, lavrada)]
    assert _ids(p["atos"]) == [lavrada]
    assert len(p["blocos"]) == 1 and p["xml"].count("<averbacoesNascimento>") == 1
    # a comparação com a inclusão: só o bloco da lavrada e o par do CPF
    c = p["comparacao"]
    assert c["recusas"] == [], c["recusas"]
    assert sorted((x["campo"], x["porque"]) for x in c["a_confirmar"]) == [
        ("cpf", ALTA.PORQUE_CPF_AVERBADO), ("cpfIgnorado", ALTA.PORQUE_MARCA_DO_CPF)]
    assert [x["campo"] for x in c["permitidas"]
            if x["campo"].startswith(("averbacoes", "anotacoes"))] == [
        "averbacoesNascimento[1]"]
    assert p["retidos"] == [] and p["pode_enviar"]
    # o banco não muda: a cópia fica na ficha
    assert _con(casa).execute("SELECT COUNT(*) FROM rc_atos WHERE id=?",
                              (copia,)).fetchone()[0] == 1


def test_o_mesmo_cpf_sem_pontuacao_e_com_espacos_tambem_nao_vai(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=92, teor=_teor(CPF_A))
    espacado = f"{CPF_A[:3]} {CPF_A[3:6]} {CPF_A[6:9]}-{CPF_A[9:]}"
    _copia(casa, aid, teor=_etiqueta(espacado))
    _copia(casa, aid, teor=f"Averbo neste assento o CPF n. {CPF_A}.", natureza=None)
    p = _preparar(casa, aid, mrc)
    assert len(p["omitidas"]) == 2 and _ids(p["atos"]) == [_lavrada(casa, aid)]


def test_a_copia_sem_numero_nao_vai_quando_ha_cpf_lavrado(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=93, teor=_teor(CPF_A))
    copia = _copia(casa, aid, teor="Averbo neste assento o CPF n. .")
    p = _preparar(casa, aid, mrc)
    assert [int(x["ato"]["id"]) for x in p["omitidas"]] == [copia]
    assert _ids(p["atos"]) == [_lavrada(casa, aid)]
    assert p["comparacao"]["recusas"] == [] and p["pode_enviar"]


# ------------------------------------------------ a cópia que fica


def test_a_copia_com_outro_cpf_vai(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=94, teor=_teor(CPF_A))
    copia = _copia(casa, aid, teor=_etiqueta(_formatado(CPF_B)))
    p = _preparar(casa, aid, mrc)
    assert p["omitidas"] == []
    assert _ids(p["atos"]) == sorted([copia, _lavrada(casa, aid)])
    assert len(p["blocos"]) == 2
    assert not any("cópia da margem omitida" in x for x in p["avisos"])


def test_a_copia_com_numero_que_nao_se_le_inteiro_vai(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=95, teor=_teor(CPF_A))
    parcial = "[ilegível]" + _formatado(CPF_A)[1:]          # 10 dígitos
    copia = _copia(casa, aid, teor=_etiqueta(parcial))
    p = _preparar(casa, aid, mrc)
    assert p["omitidas"] == [] and copia in _ids(p["atos"])


@pytest.mark.parametrize("natureza,teor", [
    ("reconhecimento_filiacao", "AV-02/1.235– Reconhecimento de filiação paterna, "
                                "por termo lavrado neste cartório."),
    ("retificacao", f"Averbo neste assento o CPF n. {_formatado(CPF_A)}."),
    (None, "AV-03/1.236– Averbação de nota à margem, sem alteração de dados."),
])
def test_a_copia_de_outra_natureza_vai(casa, natureza, teor):
    aid, _mrc = _subiu_sem_cpf_e_averbou(casa, numero=96, teor=_teor(CPF_A))
    copia = _copia(casa, aid, teor=teor, natureza=natureza)
    with casa["db"].connect() as con:
        e = ALTA.elegibilidade(con, aid)
    assert e["omitidas"] == [] and copia in _ids(e["atos"])


def test_sem_cpf_lavrado_nenhuma_copia_sai(casa):
    """Só cópias, de números diferentes: nada é «a mesma» de nada."""
    aid = _nascimento(casa, numero=97)                 # ato que não é de CPF
    _copia(casa, aid, teor=_etiqueta(_formatado(CPF_A)))
    _copia(casa, aid, teor="Averbo neste assento o CPF n. .")
    with casa["db"].connect() as con:
        e = ALTA.elegibilidade(con, aid)
    assert e["omitidas"] == [] and len(e["atos"]) == 3


def test_a_regra_sozinha():
    lavrada = {"id": 1, "tipo": "AVERBACAO", "teor": _teor(CPF_A), "origem": "MANUAL"}
    mesma = {"id": 2, "tipo": "ANOTACAO", "natureza": "cpf_347", "criado_por": SCRIPT,
             "teor": _etiqueta(CPF_A)}
    outra = {**mesma, "id": 3, "teor": _etiqueta(_formatado(CPF_B))}
    assert [x["ato"]["id"] for x in ALTA.copias_da_margem_repetidas(
        [lavrada, mesma, outra])] == [2]
    assert ALTA.copias_da_margem_repetidas([mesma, outra]) == []
    assert not ALTA.eh_copia_da_margem(lavrada)


# ------------------------------------------------ a tela


def test_a_tela_mostra_a_copia_omitida(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=98, teor=_teor(CPF_A))
    copia = _copia(casa, aid, teor=_etiqueta(_formatado(CPF_A)))
    lavrada = _lavrada(casa, aid)
    html = " ".join(casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo",
        data={"csrf_token": _token(casa),
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data").get_data(as_text=True).split())
    assert (f"cópia da margem omitida: a averbação lavrada nº {lavrada} é a mesma "
            f"(a cópia é o ato {copia}; fica na ficha e não vai ao SIRC)") in html
    assert "Os atos que vão (1)" in html
