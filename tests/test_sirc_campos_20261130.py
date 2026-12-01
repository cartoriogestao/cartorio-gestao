"""O que saía errado no arquivo do SIRC — conferência de 30/11/2026.

    · a DNV com hífen virava «DNV inexistente»;
    · a CNH de 11 dígitos saía como CPF;
    · «IGNORADO» / «Não Declarado» saía como o nome do pai do falecido;
    · a natureza do óbito e o estado civil em branco saíam «ignorados», e o
      óbito não era retido.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC                                          # noqa: E402
import rc_centrais_na_lavratura as CENT                          # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_remessa import (                                  # noqa: E402,F401
    _assento_casamento, _assento_obito, _con, _registro_obito,
    _registro_pronto, casa)

CPF_BOM = "52998224725"        # fictício, passa no módulo 11
ONZE_QUE_NAO_E_CPF = "01234567899"


# ------------------------------------------------ a DNV


def _xml_da_dnv(dnv):
    registro = _registro_pronto(1)
    registro["dnv"] = dnv
    return SIRC.montar(None, [registro], cns="000000")["lotes"][0]["xml"]


@pytest.mark.parametrize("dnv, esperado", [
    ("30-12345678-9", "30123456789"),
    ("30 12345678 9", "30123456789"),
    ("30.12345678/9", "30123456789"),
    ("30123456789", "30123456789"),
    ("12345678", "12345678"),          # 1ª geração: oito dígitos, sem DV
])
def test_a_dnv_vai_so_com_os_digitos(dnv, esperado):
    xml = _xml_da_dnv(dnv)
    assert f"<dnv>{esperado}</dnv>" in xml
    assert "dnvInexistente" not in xml


@pytest.mark.parametrize("dnv", [
    "", None,
    "30-12345678-90",                    # 12 dígitos: não se corta
    "DNV 30-12345678-9 digo 8",          # prosa do livro: não se monta número
    "conforme a declaracao 30-12345678-9",
])
def test_a_dnv_que_nao_e_numero_nao_se_inventa(dnv):
    xml = _xml_da_dnv(dnv)
    assert "<dnv>" not in xml
    assert "<dnvInexistente>true</dnvInexistente>" in xml


# ------------------------------------------------ o CPF


def _documento(con, aid, papel, tipo, numero):
    con.execute("UPDATE rc_pessoas SET documento_tipo=?, documento_numero=? "
                "WHERE assento_id=? AND papel=?", (tipo, numero, aid, papel))
    con.commit()


@pytest.mark.parametrize("tipo, numero, sai", [
    ("CPF", CPF_BOM, True),
    ("CPF", "-".join((CPF_BOM[:9], CPF_BOM[9:])), True),
    ("cpf", CPF_BOM, True),
    ("CNH", CPF_BOM, False),              # 11 dígitos, e não é CPF
    ("RG", CPF_BOM, False),
    (None, CPF_BOM, False),               # ninguém declarou o tipo
    ("CPF", ONZE_QUE_NAO_E_CPF, False),   # dígito não confere
    ("CPF", "5299822472", False),
])
def test_so_o_cpf_declarado_e_valido_sai_como_cpf(casa, tipo, numero, sai):
    con = _con(casa)
    cid = _assento_casamento(con, numero=1)
    oid = _assento_obito(con, numero=2)
    for aid, papel in ((cid, "NUBENTE1"), (oid, "FALECIDO"),
                       (oid, "DECLARANTE")):
        _documento(con, aid, papel, tipo, numero)

    conjuge = SIRC._conjuge(con, cid, 1)
    obito = SIRC._registro_obito(con, _registro_obito(con, oid))
    for xml, bloco, marcador in (
            (conjuge, "documentosConjuge", "cpfConjugeIgnorado"),
            (obito, "documentosFalecido", "cpfFalecidoIgnorado")):
        assert (f"<{bloco}>" in xml) is sai
        assert f"<{marcador}>{'false' if sai else 'true'}</{marcador}>" in xml
    assert ("<documentosDeclarante>" in obito) is sai
    if sai:
        assert conjuge.count(f"<numero>{CPF_BOM}</numero>") == 1
        assert obito.count(f"<numero>{CPF_BOM}</numero>") == 2


# ------------------------------------------------ a filiação do óbito


@pytest.mark.parametrize("palavra", ["IGNORADO", "Ignorado.", "Não Declarado",
                                     "NÃO DECLARADA", "Não tem"])
def test_ausencia_declarada_nao_vira_nome_no_obito(casa, palavra):
    con = _con(casa)
    aid = _assento_obito(con, numero=3)
    con.execute("UPDATE rc_pessoas SET nome=? WHERE assento_id=? AND "
                "papel='PAI'", (palavra, aid))
    con.commit()
    xml = SIRC._filiacoes_obito(con, aid)
    assert palavra not in xml
    pai, mae = xml.split("</filiacoesObito>")[:2]
    assert "<nomeIgnorado>true</nomeIgnorado>" in pai
    assert "<sexoIgnorado>true</sexoIgnorado>" in pai, (
        "sexo sem nome é filiação incoerente (manual, seção 5.1)")
    assert "<nome>MAE DO FALECIDO</nome>" in mae
    assert "<sexo>FEMININO</sexo>" in mae


@pytest.mark.parametrize("nome", ["IGNACIO DECLARADO EXEMPLO", "NAO", ""])
def test_a_regua_da_ausencia_nao_engole_nome_de_gente(nome):
    assert not RC.e_declarado_ausente(nome)


# ------------------------------------------------ o que fica retido


def _obito(con, *, natureza=1, civil="CASADO", origem="SISTEMA", numero=4):
    aid = _assento_obito(con, numero=numero)
    con.execute("UPDATE rc_assentos SET ibge_natureza_obito=?, origem=? "
                "WHERE id=?", (natureza, origem, aid))
    con.execute("UPDATE rc_pessoas SET estado_civil=? WHERE assento_id=? AND "
                "papel='FALECIDO'", (civil, aid))
    con.commit()
    return aid


def _faltas(con, aid):
    """Como `pendentes_de_remessa` traz: SEM a coluna da natureza nem origem."""
    registro = dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, hora_fato FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())
    r = SIRC.montar(con, [registro], cns="000000")
    return [f for x in r["retidos"] for f in x["faltas"]]


def test_a_natureza_em_branco_retem(casa):
    con = _con(casa)
    faltas = _faltas(con, _obito(con, natureza=None))
    assert len(faltas) == 1 and "natureza" in faltas[0]


@pytest.mark.parametrize("civil", [None, "", "  "])
def test_o_estado_civil_em_branco_retem(casa, civil):
    con = _con(casa)
    faltas = _faltas(con, _obito(con, civil=civil))
    assert len(faltas) == 1 and "estado civil" in faltas[0]


def test_ignorado_escrito_e_resposta_e_vai(casa):
    """O manual admite o campo ignorado «quando a informação não existir»."""
    con = _con(casa)
    aid = _obito(con, natureza=9, civil="IGNORADO")
    assert _faltas(con, aid) == []
    xml = SIRC._registro_obito(con, _registro_obito(con, aid))
    assert "<tipoMorteIgnorado>true</tipoMorteIgnorado>" in xml
    assert "<estadoCivilIgnorado>true</estadoCivilIgnorado>" in xml


@pytest.mark.parametrize("origem, chave", [
    ("IMPORTACAO", None), ("ARQUIVO", "ACERVO_TRANSCRITO:C-1:10")])
def test_o_livro_de_papel_antigo_nao_e_retido_por_isso(casa, origem, chave):
    """O papel antigo não traz a natureza: ali a informação não existe, e a
    carga do acervo continua como era."""
    con = _con(casa)
    aid = _obito(con, natureza=None, civil=None, origem=origem)
    con.execute("UPDATE rc_assentos SET origem_chave=? WHERE id=?",
                (chave, aid))
    con.commit()
    assert _faltas(con, aid) == []


def test_a_lavratura_nao_recusa_por_isso_e_a_tela_de_editar_avisa(casa):
    """O bebê e a pessoa não identificada se lavram sem os dois (RC006)."""
    con = _con(casa)
    aid = _obito(con, natureza=None, civil=None)

    def do_sirc(**kw):
        return [f["falta"] for f in CENT.o_que_falta(con, aid, **kw)
                if f["central"] == CENT.SIRC]
    assert not [f for f in do_sirc(para_lavratura=True)
                if "natureza" in f or "estado civil" in f]
    avisos = do_sirc()
    assert any("natureza" in f for f in avisos)
    assert any("estado civil" in f for f in avisos)
