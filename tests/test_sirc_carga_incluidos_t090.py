"""A ficha de origem ARQUIVO que entra na carga só quando o ADMIN a inclui (T090).

O `ARQUIVO` de teor colado fica fora da carga do acervo: parte dele pode já
estar no SIRC. Decisão do titular (15/12/2026): a ficha que só vale ali — a
gêmea errada subiu pela importação e foi cancelada — entra quando o ADMIN a
inclui, ficha por ficha, com o motivo e digitando o número de novo. Estes
testes guardam:

    · nada entra sozinho: sem a inclusão, a ficha ARQUIVO segue fora;
    · incluída, ela entra no lote, na ordem de sempre, e sai da montagem depois
      que o lote é registrado;
    · as recusas: quem não é o ADMIN mesmo (o USER, o TI, o robô), a ficha que
      já foi ao SIRC, a segurada, a de matrícula inválida, a com marca de
      transcrição, a de data impossível, a de matrícula repetida, a da
      importação, a cancelada, a do livro transcrito (que já é da carga);
    · o aviso, que não recusa: outra ficha do mesmo número e livro que já foi
      ao SIRC;
    · o «tirar da lista», só enquanto a ficha não foi ao SIRC.

**O SIRC nunca é chamado.** Nomes, datas, números e matrículas são inventados.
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

import gestor_envios as GENV                                     # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_carga_acervo_fase7 import (                       # noqa: E402
    _abrir, _acervo, _auditorias, _carga, _con, _ids, _matricula, _retido,
    _token)

pytestmark = pytest.mark.lento

MOTIVO = "a gêmea da importação foi cancelada; esta é a ficha do livro"
PROTOCOLO_ANTIGO = "SIRC-Web 01/12/2026, carga-acervo-007 (arquivo 0123abcd)"


def _arquivo(con, termo=7, **kw):
    """Uma ficha de origem ARQUIVO (teor colado, não transcrita), pronta."""
    return _acervo(con, termo=termo, origem="ARQUIVO", **kw)


def _incluida(aid, valor=""):
    return SIRC.com_o_assento_incluido(valor, aid, motivo=MOTIVO, por="mario",
                                       em="2026-12-15T10:00:00")


def _carga_com(con, incluidos):
    con.commit()
    return SIRC.carga_do_acervo(con, cns="000000", incluidos=incluidos)


def _nos_lotes(carga, aid) -> bool:
    return any(f"rc_assentos:{aid}:" in "|".join(lote.get("referencias") or [])
               for lote in carga["lotes"])


def _no_sirc(con, aid, data="1980-05-02", protocolo=PROTOCOLO_ANTIGO,
             situacao=GENV.ENVIADO):
    con.commit()
    GENV.registrar(con, "SIRC", protocolo=protocolo, registrado_por="teste",
                   referencias=[f"rc_assentos:{aid}:{data}"], situacao=situacao)


def _irma_no_sirc(con, termo=7, *, folha=62, livro=3, situacao="CANCELADO",
                  origem="IMPORTACAO"):
    """A ficha do mesmo número, de outra folha (ou livro), que já subiu."""
    m = RCM.compor(cns="000000", ano=1980, livro_tipo="1", livro=livro,
                   folha=folha, termo=termo)
    irma = _acervo(con, termo=termo, matricula=m, situacao=situacao,
                   origem=origem)
    _no_sirc(con, irma)
    return irma


# ------------------------------------------------ a regra, sem a tela

def test_sem_a_inclusao_a_ficha_arquivo_fica_fora_da_carga(cg_casa):
    con = _con(cg_casa)
    importada = _acervo(con, termo=1)
    arquivo = _arquivo(con)
    c = _carga(con)
    assert _ids(c["prontos"]) == [importada]
    assert arquivo not in _ids(c["retidos"]) and not _nos_lotes(c, arquivo)
    assert (c["escopo"], c["incluidos_pelo_admin"]) == (1, [])
    assert SIRC.resumo_da_carga(con)["escopo"] == 1


def test_incluida_ela_entra_no_lote_na_ordem_de_sempre(cg_casa):
    con = _con(cg_casa)
    importada = _acervo(con, termo=1, data_ato="1980-05-02")
    arquivo = _arquivo(con, data_ato="1979-03-04")
    valor = _incluida(arquivo)
    c = _carga_com(con, valor)
    assert _ids(c["prontos"]) == [arquivo, importada]
    assert c["lotes"][0]["referencias"] == [
        f"rc_assentos:{arquivo}:1979-03-04", f"rc_assentos:{importada}:1980-05-02"]
    assert c["lotes"][0]["xml"].count("<registroNascimentoInclusao>") == 2
    assert (c["escopo"], c["faltam"]) == (2, 2)
    [x] = c["incluidos_pelo_admin"]
    assert (x["assento_id"], x["motivo"], x["por"]) == (arquivo, MOTIVO, "mario")
    assert x["estado"].startswith("pronta") and x["pode_tirar"]
    assert x["avisos"] == []
    assert SIRC.resumo_da_carga(con, valor)["escopo"] == 2


def test_sem_o_valor_a_carga_le_a_lista_gravada(cg_casa):
    con = _con(cg_casa)
    arquivo = _arquivo(con)
    con.commit()
    cg_casa["db"].set_settings({SIRC.CHAVE_DOS_INCLUIDOS: _incluida(arquivo)})
    c = SIRC.carga_do_acervo(con, cns="000000")
    assert _ids(c["prontos"]) == [arquivo]
    assert SIRC.assento_da_carga(con, arquivo)["assento_id"] == arquivo
    assert SIRC.resumo_da_carga(con)["escopo"] == 1


def test_incluida_ela_passa_pelas_mesmas_conferencias_a_cada_montagem(cg_casa):
    """Corrigida depois de incluída para algo que não vai, fica retida."""
    con = _con(cg_casa)
    arquivo = _arquivo(con)
    valor = _incluida(arquivo)
    con.execute("UPDATE rc_assentos SET dnv='1234567[?]' WHERE id=?", (arquivo,))
    c = _carga_com(con, valor)
    assert _retido(c, arquivo)["categoria"] == SIRC.V2_DNV
    assert c["incluidos_pelo_admin"][0]["estado"].startswith("retida")
    # e a cancelada depois de incluída sai do escopo
    con.execute("UPDATE rc_assentos SET situacao='CANCELADO' WHERE id=?",
                (arquivo,))
    c = _carga_com(con, valor)
    assert arquivo not in _ids(c["retidos"]) and not _nos_lotes(c, arquivo)
    assert c["incluidos_pelo_admin"][0]["estado"].startswith("fora da carga")


def test_segurada_depois_de_incluida_nao_vai(cg_casa):
    con = _con(cg_casa)
    arquivo = _arquivo(con)
    con.commit()
    c = SIRC.carga_do_acervo(con, cns="000000", incluidos=_incluida(arquivo),
                             segurados=SIRC.com_o_assento_segurado(
                                 "", arquivo, "matrícula a conferir no livro"))
    assert _retido(c, arquivo)["categoria"] == SIRC.SEGURADO_PELO_ADMIN


def test_registrada_no_sirc_ela_sai_da_montagem(cg_casa):
    con = _con(cg_casa)
    arquivo = _arquivo(con)
    valor = _incluida(arquivo)
    _no_sirc(con, arquivo, protocolo="SIRC-Web 16/12/2026, carga-acervo-071 "
                                     "(arquivo 89abcdef)")
    c = _carga_com(con, valor)
    assert (c["escopo"], c["ja_enviados"], c["faltam"]) == (1, 1, 0)
    assert c["lotes"] == [] and arquivo not in _ids(c["retidos"])
    [x] = c["incluidos_pelo_admin"]
    assert x["estado"] == "já foi ao SIRC (carga-acervo-071)"
    assert not x["pode_tirar"]


def test_tirada_da_lista_ela_volta_a_ficar_fora(cg_casa):
    con = _con(cg_casa)
    arquivo = _arquivo(con)
    valor = SIRC.sem_o_assento_incluido(_incluida(arquivo), arquivo)
    assert SIRC.incluidos_pelo_admin(valor) == {}
    c = _carga_com(con, valor)
    assert c["prontos"] == [] and c["incluidos_pelo_admin"] == []


def test_so_a_ficha_que_passa_em_tudo_pode_ser_incluida(cg_casa):
    con = _con(cg_casa)
    boa = _arquivo(con, termo=1)
    importada = _acervo(con, termo=2)
    cancelada = _arquivo(con, termo=3, situacao="CANCELADO")
    enviada = _arquivo(con, termo=4)
    ja_no_sirc = _arquivo(con, termo=5)
    segurada = _arquivo(con, termo=6)
    sem_matricula = _arquivo(con, termo=7, matricula="123456")
    anotada = _arquivo(con, termo=8, mae="MARIA [?] INVENTADA")
    data_ruim = _arquivo(con, termo=9)
    con.execute("UPDATE rc_assentos SET data_fato='1981-01-01' WHERE id=?",
                (data_ruim,))
    m = _matricula("NASCIMENTO", 10)
    repetida = _arquivo(con, termo=10, matricula=m)
    _acervo(con, termo=10, matricula=m, origem="EOFICIO")
    transcrita = _arquivo(con, termo=11)
    con.execute("UPDATE rc_assentos SET origem_chave=? WHERE id=?",
                (SIRC.PREFIXO_DO_ACERVO_TRANSCRITO + "x", transcrita))
    _no_sirc(con, enviada)
    _no_sirc(con, ja_no_sirc, protocolo=SIRC.MENSAGEM_JA_ESTAVA_NO_SIRC,
             situacao=GENV.JA_NO_SIRC)
    seguros = SIRC.com_o_assento_segurado("", segurada, "conferir no livro antes")

    def recusa(aid, trecho, **kw):
        with pytest.raises(SIRC.SircError, match=trecho):
            SIRC.para_incluir_na_carga(con, aid, segurados=seguros, **kw)

    assert SIRC.para_incluir_na_carga(con, boa, segurados=seguros)[
        "assento_id"] == boa
    recusa(999999, "Não há ficha")
    recusa(importada, "origem «IMPORTACAO»")
    recusa(cancelada, "não está ativa")
    recusa(enviada, "já tem envio ao SIRC registrado .carga-acervo-007")
    recusa(ja_no_sirc, "já tem envio ao SIRC")
    recusa(segurada, "está segurada")
    recusa(sem_matricula, "não passa nas conferências da carga: .*matrícula")
    recusa(anotada, "não passa nas conferências da carga: .*marca de transcrição")
    recusa(data_ruim, "não passa nas conferências da carga: .*depois da data do "
                      "registro")
    recusa(repetida, "não passa nas conferências da carga: .*mesma do assento")
    recusa(transcrita, "já é da carga")
    recusa(boa, "já está na lista", incluidos=_incluida(boa))


@pytest.mark.parametrize("motivo", [None, "", "   ", "curto demais", "1" * 40,
                                    "abcdefghij klmnopqrs", "x" * 301])
def test_o_motivo_curto_ou_longo_e_recusado(motivo):
    with pytest.raises(SIRC.SircError):
        SIRC.com_o_assento_incluido("", 7, motivo=motivo, por="x", em="y")


def test_o_motivo_de_vinte_letras_serve():
    valor = SIRC.com_o_assento_incluido("", 7, motivo="  abcdefghij  klmnopqrst ",
                                        por="x", em="y")
    assert SIRC.incluidos_pelo_admin(valor) == {
        7: {"motivo": "abcdefghij klmnopqrst", "por": "x", "em": "y"}}


def test_o_valor_ilegivel_nao_inclui_ninguem():
    assert SIRC.incluidos_pelo_admin("") == {}
    assert SIRC.incluidos_pelo_admin("isto não é json") == {}
    assert SIRC.incluidos_pelo_admin("[1, 2]") == {}
    assert SIRC.incluidos_pelo_admin(json.dumps({
        "12": {"motivo": "m"}, "a": {"motivo": "x"}, "14": "x"})) == {
            12: {"motivo": "m", "por": "", "em": ""}}


def test_a_irma_que_foi_ao_sirc_avisa_e_nao_recusa(cg_casa):
    con = _con(cg_casa)
    arquivo = _arquivo(con, termo=7)
    irma = _irma_no_sirc(con, termo=7)
    # de outro livro, ou que não foi ao SIRC, não avisa
    _irma_no_sirc(con, termo=7, livro=4)
    _acervo(con, termo=7, origem="EOFICIO", situacao="CANCELADO",
            matricula=RCM.compor(cns="000000", ano=1980, livro_tipo="1",
                                 livro=3, folha=90, termo=7))
    con.commit()
    ficha = SIRC.para_incluir_na_carga(con, arquivo)
    [x] = ficha["irmas"]
    assert (x["assento_id"], x["situacao"], x["lote"]) == (
        irma, "CANCELADO", "carga-acervo-007")
    assert x["aviso"] == (
        f"a ficha {irma} (cancelada) foi ao SIRC no lote carga-acervo-007; "
        "exclua o registro dela no SIRC-Web ANTES de mandar esta, ou ficarão "
        "dois registros")
    c = _carga_com(con, _incluida(arquivo))
    assert _ids(c["prontos"]) == [arquivo]
    assert c["incluidos_pelo_admin"][0]["avisos"] == [x["aviso"]]


def test_so_o_admin_de_verdade():
    admin = {"id": 1, "username": "oficial", "role": "ADMIN", "active": 1,
             "eh_robo": 0}
    assert SIRC.admin_de_verdade(admin)
    assert not SIRC.admin_de_verdade({**admin, "role": "ADMIN",
                                      "papel_real": "TI"})
    assert not SIRC.admin_de_verdade({**admin, "eh_robo": 1})
    assert not SIRC.admin_de_verdade({**admin, "username": "superusuario"})
    assert not SIRC.admin_de_verdade({**admin, "active": 0})
    assert not SIRC.admin_de_verdade({**admin, "role": "MANAGER"})
    assert not SIRC.admin_de_verdade(None)


# ------------------------------------------------ na tela

def _retida_na_carga(con):
    """Uma ficha da importação retida, para a carga ter escopo e a tela mostrar
    o quadro dela sem lote nenhum."""
    return _acervo(con, termo=1, dnv="1234567[?]")


def _incluir(casa, aid, token, *, acao="incluir", motivo=MOTIVO,
             confirmacao=None, c=None, seguir=False):
    return (c or casa["c"]).post("/rcpn/sirc/carga/incluir", data={
        "csrf_token": token, "acao": acao, "assento_id": str(aid),
        "motivo": motivo,
        "confirmacao": str(aid) if confirmacao is None else confirmacao},
        follow_redirects=seguir)


def _valor(casa):
    return SIRC.incluidos_pelo_admin(casa["db"].get_setting(
        SIRC.CHAVE_DOS_INCLUIDOS, ""))


def test_na_tela_o_admin_confere_inclui_e_tira_da_lista(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    arquivo = _arquivo(con)
    irma = _irma_no_sirc(con)
    _retida_na_carga(con)
    con.commit()
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Incluir na carga uma ficha de origem ARQUIVO" in html
    assert "Baixar o lote" not in html
    token = _token(html)

    # «Só conferir» não grava nada, e já mostra o aviso
    r = _incluir(casa, arquivo, token, acao="conferir", seguir=True)
    texto = " ".join(r.get_data(as_text=True).split())
    assert "pode ser incluída. Nada foi gravado" in texto
    assert f"a ficha {irma} (cancelada) foi ao SIRC no lote carga-acervo-007" in texto
    assert _valor(casa) == {}

    # sem a confirmação, ou com motivo curto, não grava
    _incluir(casa, arquivo, token, confirmacao="")
    _incluir(casa, arquivo, token, confirmacao=str(arquivo + 1))
    _incluir(casa, arquivo, token, motivo="motivo curto")
    assert _valor(casa) == {}
    assert _auditorias(casa, "SIRC_CARGA_FICHA_INCLUIDA") == []

    r = _incluir(casa, arquivo, token, seguir=True)
    texto = " ".join(r.get_data(as_text=True).split())
    assert f"Incluída: a ficha {arquivo} entra na próxima montagem" in texto
    assert "exclua o registro dela no SIRC-Web ANTES de mandar esta" in texto
    v = _valor(casa)
    assert list(v) == [arquivo] and v[arquivo]["motivo"] == MOTIVO
    assert v[arquivo]["por"] and v[arquivo]["por"] != "sistema"
    assert len(v[arquivo]["em"]) >= 10
    feito = _auditorias(casa, "SIRC_CARGA_FICHA_INCLUIDA")
    assert [x["entity_id"] for x in feito] == [arquivo]
    assert feito[0]["username_snapshot"] == "mario"
    detalhe = json.loads(feito[0]["details"])
    assert detalhe["motivo"] == MOTIVO
    assert detalhe["referencia"].startswith(f"rc_assentos:{arquivo}:")
    assert detalhe["irmas_no_sirc"] == [{"assento_id": irma,
                                         "lote": "carga-acervo-007"}]

    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote 1" in html
    assert f"ficha {arquivo} — pronta" in html
    assert "Tirar da lista" in html

    # incluir de novo é recusado
    _incluir(casa, arquivo, token)
    assert len(_auditorias(casa, "SIRC_CARGA_FICHA_INCLUIDA")) == 1

    assert _incluir(casa, arquivo, token, acao="tirar").status_code == 302
    assert _valor(casa) == {}
    tirou = _auditorias(casa, "SIRC_CARGA_FICHA_TIRADA_DA_LISTA")
    assert [x["entity_id"] for x in tirou] == [arquivo]
    assert json.loads(tirou[0]["details"])["motivo_da_inclusao"] == MOTIVO
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote" not in html


def test_na_tela_depois_do_registro_do_lote_ela_sai_e_nao_se_tira(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    arquivo = _arquivo(con)
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    _incluir(casa, arquivo, token)
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assinatura = re.search(r'name="assinatura" value="([0-9a-f]{12})"',
                           html).group(1)
    r = casa["c"].post("/rcpn/sirc/carga/arquivo/1/registrar", data={
        "csrf_token": token, "assinatura": assinatura, "inseridos": "1"})
    assert r.status_code == 302
    c = _carga(_con(casa))
    assert (c["ja_enviados"], c["faltam"], c["lotes"]) == (1, 0, [])
    assert c["incluidos_pelo_admin"][0]["estado"].startswith(
        "já foi ao SIRC (carga-acervo-")
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Tirar da lista" not in html
    r = _incluir(casa, arquivo, token, acao="tirar", seguir=True)
    assert "já foi ao SIRC: ela fica na lista" in r.get_data(as_text=True)
    assert list(_valor(casa)) == [arquivo]


def test_na_tela_as_recusas_nao_gravam_nada(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    importada = _acervo(con, termo=1)
    enviada = _arquivo(con, termo=2)
    _no_sirc(con, enviada)
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    for aid in (importada, enviada, 999999):
        assert _incluir(casa, aid, token).status_code == 302
    assert casa["db"].get_setting(SIRC.CHAVE_DOS_INCLUIDOS, "") == ""
    assert _auditorias(casa, "SIRC_CARGA_FICHA_INCLUIDA") == []


@pytest.mark.parametrize("papel", ["USER", "MANAGER", "TI"])
@pytest.mark.parametrize("acao", ["incluir", "tirar"])
def test_quem_nao_e_o_admin_mesmo_recebe_403(cg_casa, papel, acao):
    from conftest import cg_login
    con = _con(cg_casa)
    arquivo = _arquivo(con)
    _retida_na_carga(con)
    con.commit()
    antes = _incluida(arquivo) if acao == "tirar" else ""
    cg_casa["db"].set_settings({SIRC.CHAVE_DOS_INCLUIDOS: antes})
    cg_casa["db"].create_user("outro", "PESSOA INVENTADA", "Senha#12345", papel)
    c = cg_casa["c"]
    cg_login(c, "outro", "Senha#12345")
    html = _abrir(cg_casa, "/rcpn/sirc?carga=montar")
    assert "Incluir na carga uma ficha de origem ARQUIVO" not in html
    r = _incluir(cg_casa, arquivo, _token(html), acao=acao, c=c)
    assert r.status_code == 403
    assert cg_casa["db"].get_setting(SIRC.CHAVE_DOS_INCLUIDOS, "") == antes
    assert _auditorias(cg_casa, "SIRC_CARGA_FICHA_INCLUIDA") == []
    assert _auditorias(cg_casa, "SIRC_CARGA_FICHA_TIRADA_DA_LISTA") == []
