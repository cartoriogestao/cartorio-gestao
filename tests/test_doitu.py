"""Casos fictícios de conferência da DOITU."""
import pytest
import doitu as tu
from test_doi_ctp_do_registro import casa, _token, _lavrar, _matricula, URBANA_COMPLETA, _atos


@pytest.mark.parametrize("texto", [
    "Título de Domínio expedido pelo Incra", "Terreno de marinha",
    "PROPRIETÁRIA: UNIÃO FEDERAL", "Outorgante INCRA", "CDRU",
    "<p>Terreno da Uni&atilde;o</p>", "INCRA/União"])
def test_recusa_sem_fonte(texto):
    with pytest.raises(ValueError, match="DOITU"):
        tu.conferir(texto, {})
    with pytest.raises(ValueError):
        tu.conferir(texto, dict(doitu_dominio="uniao", doitu_fonte="ok"))


def test_nao_presumir():
    assert tu.conferir("CCIR emitido. Código INCRA do imóvel. União estável.", {}) is None
    dados = dict(doitu_fonte="Origem e matrícula de exemplo", doitu_dominio="incra")
    assert tu.conferir("Título de domínio", dados)[2] == "revisar"
    with pytest.raises(ValueError):
        tu.conferir("Transmitente: União Federal", dados)
    with pytest.raises(ValueError):
        tu.conferir("Venda", {}, origem="Proprietária: União Federal")
    assert str(tu.limite_sem_feriados("2026-12-20")) == "2027-01-29"


def test_bloqueia_antes_do_numero(casa):
    mid = _matricula(casa, **URBANA_COMPLETA)
    html = _lavrar(casa, mid, teor="Título de domínio expedido pelo INCRA com cláusula resolutiva.")
    assert "DOITU — confira" in html
    assert not _atos(casa, mid)


def test_painel_e_protocolo(casa):
    c = casa["cliente"]
    path = "/registro-imoveis/doitu"
    with casa["db"].transaction() as con:
        tu.gravar(con, ("uniao", "Matrícula de exemplo", "pendente"),
                  "MAT", 123, "Abertura exemplo", "2026-12-03", "2026-12-03")
    html = c.get(path).get_data(as_text=True)
    assert "Abertura exemplo" in html and "29/01/2027" in html
    assert "Abertura exemplo" not in c.get(path+"?mes=2026-11").get_data(as_text=True)
    d = dict(csrf_token=_token(html), chave="MAT-123", versao="0", estado="entregue",
             justificativa="Conferido no portal da SPU", filtro="todos")
    assert "Informe o protocolo" in c.post(path,data=d,follow_redirects=True).get_data(as_text=True)
    d["recibo"] = "SPU-TESTE"
    assert "SPU-TESTE" in c.post(path,data=d,follow_redirects=True).get_data(as_text=True)
    assert "A ficha mudou" in c.post(path,data=d,follow_redirects=True).get_data(as_text=True)


def test_nao_dispara_so_pela_certificacao():
    assert not tu.sinal("Georreferenciamento certificado pelo Instituto Nacional de "
                        "Colonização e Reforma Agrária, SIGEF/INCRA.")
    assert tu.sinal("Título do domínio outorgado pelo Incra")


def test_rtd_antes_do_livro():
    from test_rg_registro import banco, SV, AGORA, EXTENSO
    import rg_registro as rg
    con = banco()
    with pytest.raises(rg.RgError, match="DOITU"):
        rg.abrir_registro(con, serie="TD_B", natureza="Concessão de direito real de uso",
                          sv=SV, agora=AGORA, data_extenso=EXTENSO)
    assert not tu.banco(con).valor("SELECT count(*) FROM rg_atos")


from test_trava_doi_na_lavratura import serventia, _abrir_escritura, _sql, _lancar, _ato, VENDA


def test_notas_sem_conferencia_nao_gasta_folha(serventia):
    aid = _abrir_escritura(serventia, partes=VENDA)
    _sql(serventia, "UPDATE nt_atos SET teor='Terreno da União' WHERE id=?", (aid,))
    assert "DOITU" in _lancar(serventia, aid)
    assert not _ato(serventia, aid)["folha"]


def test_insercao_atomica(casa):
    with pytest.raises(RuntimeError):
        with casa["db"].transaction() as con:
            tu.gravar(con, ("incra", "Matrícula de teste", "revisar"),
                      "MAT", 22, "Abertura", "2026-12-01", "2026-12-01")
            raise RuntimeError("Recusa simulada")
    with casa["db"].connect() as con:
        assert not tu.banco(con).valor("SELECT count(*) FROM doitu_itens")


def test_o_texto_cheio_de_menor_que_nao_trava_a_conferencia():
    """Teor com muitos «<» sem «>» (CodeQL py/polynomial-redos): normaliza em tempo linear."""
    import time
    inicio = time.monotonic()
    assert tu.normal("<" * 200_000 + "Uniao Federal").endswith("UNIAO FEDERAL")
    assert time.monotonic() - inicio < 2
    assert tu.normal("<p>Terreno de <b>marinha</b></p>") == "TERRENO DE MARINHA"
