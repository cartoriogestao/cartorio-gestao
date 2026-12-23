"""O CPF/CNPJ da parte, conferido ANTES de pedir o selo (P011).

De 24/11 a 22/12/2026, o TJ recusou selos por causa do documento da parte: a
certidão do RI sem o CPF do requerente, o CPF sem o último dígito, o dígito
trocado e o arquivamento com a parte sem CPF. A pessoa só sabia depois.

O QUE ESTES TESTES PROTEGEM
    - o que o TJ recusaria não chega ao aparelho nem reserva o item pago;
    - a parte SEM documento continua passando onde passava, e o campo vazio
      não vai no envelope;
    - o selo que já existe para o ato continua voltando;
    - o sinal da tela diz qual parte e onde corrigir, com a mesma régua.

Os números são inventados: 111.444.777-35 é o CPF de exemplo de sempre.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from werkzeug.datastructures import MultiDict

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import ato_selado as AS                         # noqa: E402
import selo_documento as SDOC                   # noqa: E402
import selo_sinal as SINAL                      # noqa: E402
from bd_nativo import banco as _banco           # noqa: E402
from test_selo_e_caixa import (                 # noqa: E402,F401
    AGORA, CNS, ESCREVENTE, _casa, _Db, _fechar_as_conexoes, _item, _ligar,
    _protocolo)

CPF = "11144477735"
CPF_SEM_O_ULTIMO = "1114447773"
CPF_TROCADO = "11144477736"
CNPJ = "00000001000055"
CERTIDAO = "/selo/imovel/certidao"
PROTESTO = "/selo/protesto/titulo"


@pytest.fixture
def aparelho(monkeypatch):
    """O selador de mentira: guarda o que chegou e não devolve selo."""
    import selador_cliente as CL
    pedidos = []

    def selar(con, pasta, caminho, dados, **kw):
        pedidos.append(dados)
        return []

    monkeypatch.setattr(CL, "selar", selar)
    return pedidos


def _pago(con):
    """O protocolo com o item 17.1 pago e ligado ao ato 1 do Protesto."""
    p = _protocolo(con)
    item = _item(con, p["protocolo_id"], codigo="17.1", quitado=1)
    _ligar(con, item, ato_id=1, tabela="pt_atos")
    con.commit()


def _envelope(*partes, codigo="17.1"):
    return {"ato": {"codigo": codigo, "codigoTabelaCusta": "0120260101"},
            "selo": {"escrevente": ESCREVENTE, "protocolo": "1"},
            "partes": {"nomePartes": [], "parteAto": list(partes)}}


def _pedir(con, dados, caminho=PROTESTO):
    return AS.obter_selo(_Db(con), "/tmp", caminho=caminho, dados=dados,
                         referencia="pt_atos:1", atribuicao="PROTESTO",
                         agora=AGORA, cns=CNS, usuario=ESCREVENTE)


# ------------------------------------------------------------ a trava


@pytest.mark.parametrize("documento, frase", [
    (CPF_TROCADO, "dígito verificador"),
    (CPF_SEM_O_ULTIMO, "10 dígitos"),
    (CNPJ[:-1] + "6", "CNPJ não passa"),
    ("AB12345", "5 dígitos"),
])
def test_documento_que_o_tj_recusa_nao_chega_ao_aparelho(aparelho, documento, frase):
    con = _casa()
    _pago(con)
    with pytest.raises(SDOC.DocumentoDaParteInvalido) as erro:
        _pedir(con, _envelope({"nome": "FULANO DE EXEMPLO", "documento": CPF},
                              {"nome": "BELTRANA DE EXEMPLO", "documento": documento}))
    assert aparelho == []
    recado = str(erro.value)
    assert frase in recado
    assert "BELTRANA DE EXEMPLO" in recado and "FULANO" not in recado, \
        "diz qual parte está errada, e só ela"
    assert "no devedor do título" in recado, "diz onde corrigir"
    assert documento not in recado, "a frase vai para a auditoria: sem o número"
    # nada ficou reservado: o item pago continua inteiro para o pedido certo
    assert _banco(con).valor("SELECT count(*) FROM cx_selo_coberturas") == 0


def test_documento_certo_e_parte_sem_documento_continuam_passando(aparelho):
    con = _casa()
    _pago(con)
    _pedir(con, _envelope({"nome": "FULANO DE EXEMPLO", "documento": CPF},
                          {"nome": "EMPRESA DE EXEMPLO", "documento": CNPJ},
                          {"nome": "ESTRANGEIRA SEM CPF"},
                          {"nome": "PARTE ANTIGA", "documento": ""},
                          {"nome": "BUSCA SEM CPF", "documento": "0" * 11}))
    assert len(aparelho) == 1
    assert aparelho[0]["partes"]["parteAto"] == [
        {"nome": "FULANO DE EXEMPLO", "documento": CPF},
        {"nome": "EMPRESA DE EXEMPLO", "documento": CNPJ},
        {"nome": "ESTRANGEIRA SEM CPF"},
        {"nome": "PARTE ANTIGA"},
        {"nome": "BUSCA SEM CPF", "documento": "0" * 11}]


def test_o_arquivamento_do_ri_nao_manda_o_campo_vazio():
    """11/12/2026: três recusas pelo tamanho do `""`; o ato, que omite, selou."""
    envelope = AS.envelope_do_arquivamento_do_ri(
        escrevente=ESCREVENTE, versao_tabela="0220260101", quantidade=30,
        partes=[{"nome": "DOADORA DE EXEMPLO", "documento": None}])
    ao_aparelho = AS.dados_para_o_aparelho(envelope)
    assert ao_aparelho["partes"]["parteAto"] == [{"nome": "DOADORA DE EXEMPLO"}]
    assert ao_aparelho["quantidade"] == 30 and ao_aparelho["ato"] == envelope["ato"]


def test_a_certidao_do_ri_sem_documento_e_recusada_com_o_motivo():
    """Das 14 certidões do RI pedidas sem documento, nenhuma saiu."""
    def recusa(**quem):
        return SDOC.recusa_do_envelope(CERTIDAO, AS.envelope_da_certidao_do_ri(
            tipo="INTEIRO_TEOR", escrevente=ESCREVENTE, versao_tabela="0220260101",
            matricula="1", **quem), "ri_certidoes")
    falta = recusa(requerente="FULANO DE EXEMPLO")
    assert "falta o CPF ou CNPJ" in falta and "CPF/CNPJ do requerente" in falta
    assert "falta o CPF ou CNPJ" in recusa()
    assert recusa(requerente="FULANO DE EXEMPLO", requerente_documento=CPF) == ""


def test_as_pessoas_sao_achadas_em_todas_as_formas_do_envelope():
    ruim = {"nome": "FULANO DE EXEMPLO", "documento": CPF_TROCADO}
    for dados in ({"dadosSelo": {"partes": {"parteAto": [ruim]}}},
                  {"nomesReconhecido": {"nomePartes": [], "parteAto": [ruim]}},
                  {"nomesPartes": {"parteAto": [ruim]}},
                  {"primeiroNubente": ruim}, {"segundoNubente": ruim}):
        assert "dígito verificador" in SDOC.recusa_do_envelope("/x", dados), dados


def test_o_selo_que_ja_existe_volta_mesmo_com_o_documento_errado(monkeypatch):
    """Pedir de novo não compra outro selo: não há o que o TJ recusar."""
    import selador_cliente as CL
    chamado = []
    monkeypatch.setattr(CL, "selar", lambda *a, **k: chamado.append(1) or [])
    monkeypatch.setattr(AS, "_selo_ja_obtido", lambda *a, **k: "pt_atos:1")
    con = _casa()
    _pago(con)
    _pedir(con, _envelope({"nome": "FULANO", "documento": CPF_TROCADO}))
    assert chamado == [1]


def test_quem_lavra_le_o_motivo_e_nao_um_erro(aparelho):
    con = _casa()
    _pago(con)
    r = AS.selar_o_ato_lavrado(
        _Db(con), "/tmp", tabela="pt_atos", ato_id=1, tipo="PROTESTO",
        atribuicao="PROTESTO", agora=AGORA, cns=CNS, usuario=ESCREVENTE,
        dados=_envelope({"nome": "FULANO", "documento": CPF_SEM_O_ULTIMO}))
    assert r["selado"] is False and "O selo NÃO foi pedido" in r["motivo"]
    assert not r.get("aguardando_cobertura")
    assert "não complete com zero na frente" in r["motivo"]


def test_cnpj_com_letras_diz_que_o_sistema_nao_o_trata():
    assert "CNPJ com letras" in SDOC.defeito("EMPRESA", "12.ABC.345/01DE-35")
    assert SDOC.defeito("EMPRESA", f"{CNPJ[:2]}.{CNPJ[2:5]}.{CNPJ[5:8]}/{CNPJ[8:12]}-{CNPJ[12:]}") == ""


# ------------------------------------------------------------- o sinal


def _form(**campos):
    m = MultiDict()
    for chave, valor in campos.items():
        for v in (valor if isinstance(valor, list) else [valor]):
            m.add(chave, v)
    return m


def _sinal(con, tabela, form, pedidos=None):
    return SINAL.sinal_do_formulario(con, tabela=tabela, usuario=ESCREVENTE,
                                     form=form, pedidos_da_macro=pedidos)


def test_o_sinal_do_ato_do_ri_aponta_a_parte_e_onde_corrigir():
    con = _casa()
    base = {"codigo_tj_selo": "", "codigo_tj": "16.22.4", "isento": "1"}
    s = _sinal(con, "ri_atos", _form(
        parte_nome=["FULANO", "BELTRANA", ""],
        parte_documento=[CPF, CPF_SEM_O_ULTIMO, ""], **base))
    assert s["cor"] == SINAL.VERMELHO and s["impede"] is True
    assert "documento da parte" in s["titulo"]
    assert len(s["linhas"]) == 1 and s["linhas"][0].startswith("BELTRANA:")
    assert "ficha da matrícula" in s["linhas"][0]
    # a parte sem CPF não deixa o sinal vermelho
    s = _sinal(con, "ri_atos", _form(parte_nome=["FULANO"], parte_documento=[""],
                                     **base))
    assert s["cor"] == SINAL.VERDE and not s.get("impede")


def test_o_ato_sem_item_da_tabela_mostra_mas_nao_impede():
    """O ato de acervo sem item de custa não pede selo."""
    s = _sinal(_casa(), "ri_atos", _form(
        codigo_tj_selo="", parte_nome="FULANO", parte_documento=CPF_TROCADO))
    assert s["cor"] == SINAL.VERMELHO and s["impede"] is False


def test_o_sinal_da_certidao_do_ri_exige_o_documento():
    con = _casa()
    s = _sinal(con, "ri_certidoes", _form(
        tipo="INTEIRO_TEOR", folhas="1", requerente="FULANO",
        requerente_documento="", isento="1"))
    assert s["impede"] and "falta o CPF ou CNPJ" in s["linhas"][0]
    s = _sinal(con, "ri_certidoes", _form(
        tipo="INTEIRO_TEOR", folhas="1", requerente="FULANO",
        requerente_documento="111.444.777-35", isento="1"))
    assert s["cor"] == SINAL.VERDE
    # com o selo digitado à mão, nada se pede ao aparelho
    s = _sinal(con, "ri_certidoes", _form(
        tipo="INTEIRO_TEOR", folhas="1", requerente_documento="", isento="1",
        selo_texto="CERTID000000EXEMPLO"))
    assert not s.get("impede")


def test_o_sinal_junta_o_documento_e_o_caixa():
    s = _sinal(_casa(), "nt_cartoes",
               _form(nome="FULANO", documento=CPF_TROCADO), [("13.17.1", 1)])
    assert s["impede"] and "acerte o caixa" in s["titulo"]
    assert "campo CPF/CNPJ do cartão" in s["linhas"][0]
    assert any("protocolo" in linha for linha in s["linhas"][1:])


def test_o_sinal_da_firma_le_o_cartao(monkeypatch):
    class Banco(SimpleNamespace):
        def tem_tabela(self, _):
            return True

        def ler(self, _sql, ids):
            return [{"nome": f"PESSOA {i}", "documento": d} for i, d in
                    ((7, CPF), (8, CPF_TROCADO)) if i in ids]
    import bd_nativo
    monkeypatch.setattr(bd_nativo, "banco", lambda con: Banco())
    linhas = SDOC.defeitos_da_tela(None, "nt_reconhecimentos",
                                   _form(cartao_id=["7", "8"]))
    assert len(linhas) == 1 and "PESSOA 8" in linhas[0]
    assert "cartão de assinatura" in linhas[0]


def test_a_rota_marca_o_sinal_que_impede(cg_casa_logada):
    c = cg_casa_logada["c"]
    tela = c.get("/notas/cartoes").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', tela).group(1)

    def corpo(documento):
        return c.post("/selo/sinal", data={
            "csrf_token": token, "_sinal_tabela": "nt_cartoes",
            "nome": "FULANO DE EXEMPLO",
            "documento": documento}).get_data(as_text=True)
    ruim = corpo(CPF_TROCADO)
    assert 'data-cor="vermelho" data-impede="1"' in ruim
    assert "dígito verificador" in ruim
    assert "data-impede" not in corpo(CPF)
