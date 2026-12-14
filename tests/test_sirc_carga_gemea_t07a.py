"""A ficha da importação com gêmea fora da carga, liberada pelo ADMIN (etapa 7A).

A ficha da importação cuja matrícula é a mesma de um assento do E-Ofício fica
retida na carga do acervo («a matrícula é a mesma do assento N (ativo)»).
Segurar a gêmea não ajudava: ela não é da carga, e a rota de segurar a recusa
sem gravar nada. Decisão do titular (14/12/2026): o ADMIN libera a ficha,
assento por assento e com o motivo — «mande esta; a gêmea fica de fora». Estes
testes guardam:

    · nada se libera sozinho: a ficha com gêmea segue retida até o ADMIN agir;
    · liberada, ela entra no lote, e a gêmea não entra em lote nenhum — nem se
      um dia ficar no escopo da carga;
    · a liberação vale só contra a regra da matrícula repetida, e só para as
      gêmeas daquele momento: gêmea nova volta a reter;
    · só se libera a ficha cujas gêmeas estão todas fora da carga;
    · na tela: só ADMIN, motivo obrigatório para liberar e para desfazer, quem
      e quando na configuração, auditoria das duas ações;
    · segurar a gêmea do E-Ofício não grava nada (por que a rota «dava 200»).

**O SIRC nunca é chamado.** Nomes, datas e matrículas são inventados.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_carga_acervo_fase7 import (                       # noqa: E402
    _abrir, _acervo, _auditorias, _carga, _con, _ids, _matricula, _retido,
    _token)

pytestmark = pytest.mark.lento

MOTIVO = "conferido no SIRC-Web: a matrícula não está lá"
DESFAZ = "a escrevente achou a ficha no SIRC-Web depois"


def _par(con, termo=7, origem_da_gemea="EOFICIO"):
    """A ficha da importação e a gêmea dela, com a mesma matrícula."""
    m = _matricula("NASCIMENTO", termo)
    gemea = _acervo(con, termo=termo, matricula=m, origem=origem_da_gemea)
    ficha = _acervo(con, termo=termo, matricula=m)
    return ficha, gemea, m


def _liberada(con, ficha, gemeos, valor=""):
    return SIRC.com_a_gemea_liberada(valor, ficha, gemeos=gemeos, motivo=MOTIVO,
                                     por="mario", em="2026-12-14T10:00:00")


def _carga_com(con, gemeas):
    con.commit()
    return SIRC.carga_do_acervo(con, cns="000000", gemeas=gemeas)


def _nos_lotes(carga, aid) -> bool:
    return any(f"rc_assentos:{aid}:" in "|".join(lote.get("referencias") or [])
               for lote in carga["lotes"])


# ------------------------------------------------ a regra, sem a tela

def test_sem_a_decisao_do_admin_a_ficha_segue_retida(cg_casa):
    con = _con(cg_casa)
    ficha, gemea, _ = _par(con)
    c = _carga(con)
    x = _retido(c, ficha)
    assert x["categoria"] == SIRC.MATRICULA_REPETIDA
    assert x["gemeos_fora_da_carga"] == [gemea]
    assert c["gemeas_liberadas"] == [] and not _nos_lotes(c, ficha)


def test_liberada_a_ficha_entra_e_a_gemea_fica_de_fora(cg_casa):
    con = _con(cg_casa)
    ficha, gemea, m = _par(con)
    c = _carga_com(con, _liberada(con, ficha, [gemea]))
    assert _ids(c["prontos"]) == [ficha]
    assert _nos_lotes(c, ficha) and not _nos_lotes(c, gemea)
    assert c["retidos"] == []
    assert c["gemeas_liberadas"] == [{
        "assento_id": ficha, "gemeos": [gemea], "motivo": MOTIVO,
        "por": "mario", "em": "2026-12-14T10:00:00"}]
    xml = c["lotes"][0]["xml"]
    assert xml.count("<registroNascimentoInclusao>") == 1


def test_a_liberacao_so_solta_da_matricula_repetida(cg_casa):
    """O resto da limpeza vale igual: a DNV anotada segue retendo."""
    con = _con(cg_casa)
    m = _matricula("NASCIMENTO", 7)
    gemea = _acervo(con, termo=7, matricula=m, origem="EOFICIO")
    ficha = _acervo(con, termo=7, matricula=m, dnv="1234567[?]")
    c = _carga_com(con, _liberada(con, ficha, [gemea]))
    x = _retido(c, ficha)
    assert x["categorias"] == [SIRC.V2_DNV]
    assert x["gemeos_fora_da_carga"] == []


def test_gemea_nova_volta_a_reter(cg_casa):
    con = _con(cg_casa)
    ficha, gemea, m = _par(con)
    valor = _liberada(con, ficha, [gemea])
    nova = _acervo(con, termo=7, matricula=m, origem="EOFICIO")
    c = _carga_com(con, valor)
    x = _retido(c, ficha)
    assert x["categoria"] == SIRC.MATRICULA_REPETIDA
    assert x["faltas"][0].startswith(
        f"a matrícula é a mesma do assento {nova} (ativo)")
    assert x["gemeos_fora_da_carga"] == [nova]


def test_a_gemea_que_entra_no_escopo_fica_de_fora(cg_casa):
    """A gêmea liberada não sobe pela carga nem se um dia virar do escopo dela."""
    con = _con(cg_casa)
    ficha, gemea, _ = _par(con)
    valor = _liberada(con, ficha, [gemea])
    con.execute("UPDATE rc_assentos SET origem='IMPORTACAO' WHERE id=?", (gemea,))
    c = _carga_com(con, valor)
    assert _ids(c["prontos"]) == [ficha]
    x = _retido(c, gemea)
    assert SIRC.GEMEA_FICA_DE_FORA in x["categorias"]
    assert not _nos_lotes(c, gemea)


def test_desfeita_a_ficha_volta_a_ficar_retida(cg_casa):
    con = _con(cg_casa)
    ficha, gemea, _ = _par(con)
    valor = SIRC.sem_a_gemea_liberada(_liberada(con, ficha, [gemea]), ficha)
    assert SIRC.gemeas_liberadas(valor) == {}
    c = _carga_com(con, valor)
    assert _retido(c, ficha)["categoria"] == SIRC.MATRICULA_REPETIDA


def test_so_se_libera_a_ficha_com_as_gemeas_fora_da_carga(cg_casa):
    con = _con(cg_casa)
    ficha, gemea, _ = _par(con, termo=7)
    arquivo, gemea_arquivo, _ = _par(con, termo=8, origem_da_gemea="ARQUIVO")
    duas, outra_da_carga, _ = _par(con, termo=9, origem_da_gemea="IMPORTACAO")
    sozinha = _acervo(con, termo=10)
    con.commit()
    assert SIRC.gemeas_fora_da_carga(con, ficha)[1] == [gemea]
    assert SIRC.gemeas_fora_da_carga(con, arquivo)[1] == [gemea_arquivo]
    with pytest.raises(SIRC.SircError, match="também é da carga"):
        SIRC.gemeas_fora_da_carga(con, duas)
    with pytest.raises(SIRC.SircError, match="não há gêmea"):
        SIRC.gemeas_fora_da_carga(con, sozinha)
    with pytest.raises(SIRC.SircError, match="não falta na carga"):
        SIRC.gemeas_fora_da_carga(con, gemea)
    c = _carga(con)
    assert _retido(c, duas)["gemeos_fora_da_carga"] == []
    assert _retido(c, outra_da_carga)["gemeos_fora_da_carga"] == []


@pytest.mark.parametrize("motivo", [None, "", "   ", "curto", "123456789012"])
def test_o_motivo_curto_e_recusado(motivo):
    with pytest.raises(SIRC.SircError):
        SIRC.com_a_gemea_liberada("", 7, gemeos=[8], motivo=motivo, por="x", em="y")


def test_o_valor_ilegivel_nao_libera_ninguem():
    assert SIRC.gemeas_liberadas("") == {}
    assert SIRC.gemeas_liberadas("isto não é json") == {}
    assert SIRC.gemeas_liberadas("[1, 2]") == {}
    assert SIRC.gemeas_liberadas(json.dumps({
        "12": {"motivo": "m", "gemeos": [3]}, "13": {"motivo": "sem gêmea"},
        "a": {"gemeos": [4]}, "14": "x"})) == {
            12: {"motivo": "m", "gemeos": [3], "por": "", "em": ""}}


# ------------------------------------------------ na tela

def _gemea(casa, aid, token, motivo=MOTIVO, acao="liberar", c=None):
    return (c or casa["c"]).post("/rcpn/sirc/carga/gemea", data={
        "csrf_token": token, "acao": acao, "assento_id": str(aid),
        "motivo": motivo})


def _valor(casa):
    return SIRC.gemeas_liberadas(casa["db"].get_setting(
        SIRC.CHAVE_DAS_GEMEAS_LIBERADAS, ""))


def test_na_tela_o_admin_libera_e_desfaz_com_motivo_e_auditoria(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    ficha, gemea, _ = _par(con)
    con.commit()
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert f"Mandar esta; a gêmea {gemea} fica de fora" in html
    assert "Baixar o lote" not in html
    token = _token(html)

    assert _gemea(casa, ficha, token).status_code == 302
    v = _valor(casa)
    assert list(v) == [ficha]
    assert (v[ficha]["gemeos"], v[ficha]["motivo"]) == ([gemea], MOTIVO)
    quem = v[ficha]["por"]
    assert quem and quem != "sistema"
    assert len(v[ficha]["em"]) >= 10
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote 1" in html
    assert f"assento {ficha} (gêmea {gemea} fica de fora)" in html
    liberou = _auditorias(casa, "SIRC_CARGA_GEMEA_LIBERADA")
    assert [x["entity_id"] for x in liberou] == [ficha]
    assert liberou[0]["username_snapshot"] == "mario"
    detalhe = json.loads(liberou[0]["details"])
    assert detalhe["motivo"] == MOTIVO and detalhe["gemeos"] == [gemea]
    assert detalhe["referencia"].startswith(f"rc_assentos:{ficha}:")

    # liberar de novo é recusado; desfazer sem motivo também
    _gemea(casa, ficha, token)
    _gemea(casa, ficha, token, motivo="curto", acao="desfazer")
    assert len(_auditorias(casa, "SIRC_CARGA_GEMEA_LIBERADA")) == 1
    assert _auditorias(casa, "SIRC_CARGA_GEMEA_DESFEITA") == []
    assert list(_valor(casa)) == [ficha]

    assert _gemea(casa, ficha, token, motivo=DESFAZ,
                  acao="desfazer").status_code == 302
    assert _valor(casa) == {}
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote" not in html
    assert f"Mandar esta; a gêmea {gemea} fica de fora" in html
    desfez = _auditorias(casa, "SIRC_CARGA_GEMEA_DESFEITA")
    assert [x["entity_id"] for x in desfez] == [ficha]
    detalhe = json.loads(desfez[0]["details"])
    assert detalhe["motivo"] == DESFAZ and detalhe["motivo_da_liberacao"] == MOTIVO
    assert detalhe["liberada_por"] == quem


def test_na_tela_o_motivo_curto_e_recusado_e_nada_se_grava(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    ficha, _, _ = _par(con)
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    assert _gemea(casa, ficha, token, motivo="curto").status_code == 302
    assert casa["db"].get_setting(SIRC.CHAVE_DAS_GEMEAS_LIBERADAS, "") == ""
    assert _auditorias(casa, "SIRC_CARGA_GEMEA_LIBERADA") == []


def test_na_tela_nao_se_libera_a_gemea_nem_a_ficha_com_gemea_na_carga(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    _, gemea, _ = _par(con, termo=7)
    duas, _, _ = _par(con, termo=8, origem_da_gemea="IMPORTACAO")
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    _gemea(casa, gemea, token)
    _gemea(casa, duas, token)
    _gemea(casa, 999999, token)
    assert casa["db"].get_setting(SIRC.CHAVE_DAS_GEMEAS_LIBERADAS, "") == ""
    assert _auditorias(casa, "SIRC_CARGA_GEMEA_LIBERADA") == []


def test_segurar_a_gemea_do_eoficio_nao_grava_nada(cg_casa_logada):
    """O que se via: a rota de segurar responde (302 e a tela, 200), mas a
    gêmea do E-Ofício não é da carga, e ela recusa com o aviso, sem gravar."""
    casa = cg_casa_logada
    con = _con(casa)
    ficha, gemea, _ = _par(con)
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    r = casa["c"].post("/rcpn/sirc/carga/segurar", data={
        "csrf_token": token, "acao": "segurar", "assento_id": str(gemea),
        "motivo": MOTIVO}, follow_redirects=True)
    assert r.status_code == 200
    assert "não falta na carga do acervo do SIRC" in r.get_data(as_text=True)
    assert casa["db"].get_setting(SIRC.CHAVE_DOS_SEGURADOS, "") == ""
    c = _carga(_con(casa))
    assert _retido(c, ficha)["categoria"] == SIRC.MATRICULA_REPETIDA


@pytest.mark.parametrize("acao", ["liberar", "desfazer"])
def test_quem_nao_e_admin_recebe_403(cg_casa, acao):
    from conftest import cg_login
    con = _con(cg_casa)
    ficha, gemea, _ = _par(con)
    con.commit()
    antes = _liberada(con, ficha, [gemea]) if acao == "desfazer" else ""
    cg_casa["db"].set_settings({SIRC.CHAVE_DAS_GEMEAS_LIBERADAS: antes})
    cg_casa["db"].create_user("balcao", "BALCAO INVENTADO", "Senha#12345", "USER")
    c = cg_casa["c"]
    cg_login(c, "balcao", "Senha#12345")
    token = _token(_abrir(cg_casa))
    r = _gemea(cg_casa, ficha, token, acao=acao, c=c)
    assert r.status_code == 403
    assert cg_casa["db"].get_setting(SIRC.CHAVE_DAS_GEMEAS_LIBERADAS, "") == antes
    assert _auditorias(cg_casa, "SIRC_CARGA_GEMEA_LIBERADA") == []
    assert _auditorias(cg_casa, "SIRC_CARGA_GEMEA_DESFEITA") == []
