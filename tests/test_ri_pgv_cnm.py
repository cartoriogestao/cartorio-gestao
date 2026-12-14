"""O cliente do PGV-CNM, o montador do lote e o XML do portal — sem banco e sem rede.

Nada aqui fala com a ONR: o transporte é falso, e o CNS é o fictício 999999 dos
exemplos da própria ONR. Os riscos que estes testes defendem: a credencial
fora do cabeçalho, o erro de item lido como sucesso, o «já registrado» tratado
como falha de dado, o número provisório indo ao índice nacional, e o XML fora
do modelo do portal.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import centrais_http as HTTP                                     # noqa: E402
import ri_pgv_cnm as PGV                                         # noqa: E402

CNS = "999999"
XSD = RAIZ / "schemas" / "pgv_cnm_envioLoteModelo.xsd"


def _resposta(status: int, corpo) -> HTTP.Resposta:
    texto = json.dumps(corpo) if corpo is not None else ""
    return HTTP.Resposta(status=status, cabecalhos={}, corpo=texto.encode(), texto=texto,
                         json=corpo, metodo="POST")


class Transporte:
    """Um transporte falso: guarda cada chamada e devolve a resposta da fila."""

    def __init__(self, *respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def __call__(self, metodo, url, **kw):
        self.chamadas.append({"metodo": metodo, "url": url, **kw})
        r = self.respostas.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r


def _cliente(*respostas):
    t = Transporte(*respostas)
    return PGV.Cliente(PGV.Credencial("cliente-exemplo", "segredo-exemplo"), transporte=t), t


def _itens(*nums, tipo="I", situacao=0):
    return PGV.com_seq([{"matricula_id": n, "livro": 2, "num": n, "cnm": PGV.CNM.montar(CNS, 2, n),
                         "situacao": situacao} for n in nums], tipo)


# ------------------------------------------------------------------ o CNM dos exemplos da ONR


@pytest.mark.parametrize("numero, esperado", [
    (1, "999999.2.0000001-14"),        # envioLoteExemplo.xml
    (1298, "999999.2.0001298-03"),     # envioLoteExemplo.xml
])
def test_o_cnm_calculado_e_o_dos_exemplos_da_onr(numero, esperado):
    """Os do XML de exemplo fecham. Os do openapi (`…0000203-53`, `…000999-51`) são
    ilustrativos e não fecham — o segundo nem tem sete casas —, e por isso não se usam."""
    assert PGV.CNM.montar(CNS, 2, numero) == esperado


# ------------------------------------------------------------------ a credencial e o transporte


def test_a_credencial_vai_em_cabecalho_e_todo_metodo_e_post():
    cliente, t = _cliente(_resposta(200, {"valido": True}))
    assert cliente.validar("999999.2.0000001-14") is True
    c = t.chamadas[0]
    assert c["metodo"] == "POST" and c["url"] == "https://cnm.onr.org.br/apiValidaCNM"
    assert c["cabecalhos"]["clientId"] == "cliente-exemplo"
    assert c["cabecalhos"]["hash"] == "segredo-exemplo"
    assert c["cabecalhos"]["cnm"] == "999999.2.0000001-14"
    assert c["retentar_escrita"] is True          # consulta não muda nada: pode repetir


def test_o_hash_nao_aparece_no_repr_da_credencial():
    assert "segredo-exemplo" not in repr(PGV.Credencial("cliente-exemplo", "segredo-exemplo"))


def test_o_lote_nao_se_retenta_sozinho():
    cliente, t = _cliente(_resposta(200, {"status": "sucesso", "qtdeRegistros": 1, "qtdeFalhas": 0, "erros": []}))
    cliente.registrar(_itens(5))
    assert t.chamadas[0]["tentativas"] == 0 and t.chamadas[0]["retentar_escrita"] is False


def test_o_422_vira_frase_para_a_tela():
    cliente, _ = _cliente(_resposta(422, {"status": "erro", "descricaoErro": "ID não cadastrado"}))
    with pytest.raises(PGV.PgvCnmError) as erro:
        cliente.registrar(_itens(5))
    assert erro.value.status == 422 and "Integrações" in str(erro.value)
    assert not erro.value.transporte


def test_falha_de_transporte_diz_que_nao_se_sabe():
    cliente, _ = _cliente(HTTP.CentralHttpError("caiu"))
    with pytest.raises(PGV.PgvCnmError) as erro:
        cliente.registrar(_itens(5))
    assert erro.value.transporte


def test_500_nao_e_sucesso():
    cliente, _ = _cliente(_resposta(500, None))
    with pytest.raises(PGV.PgvCnmError) as erro:
        cliente.consultar("999999.2.0000001-14")
    assert erro.value.status == 500


def test_mais_de_dez_mil_nao_sai_pelo_registra():
    cliente, t = _cliente()
    with pytest.raises(PGV.PgvCnmError):
        cliente.registrar(_itens(*range(1, PGV.LIMITE_DO_LOTE + 2)))
    assert t.chamadas == []


def test_o_corpo_segue_o_openapi():
    cliente, t = _cliente(_resposta(200, {"status": "sucesso", "qtdeRegistros": 1, "qtdeFalhas": 0, "erros": []}))
    cliente.registrar(_itens(203))
    assert t.chamadas[0]["json_corpo"] == {"lote": {"registro": [
        {"seq": 1, "tipo": "I", "livro": 2, "num": 203, "cnm": PGV.CNM.montar(CNS, 2, 203), "situacao": 0}]}}


def test_gerar_vai_sem_tipo_e_sem_cnm():
    cliente, t = _cliente(_resposta(200, {"status": "sucesso", "qtdeRegistros": 1, "qtdeFalhas": 0,
                                          "novosRegistros": [{"numReg": 299, "cnm": "x"}], "erros": []}))
    r = cliente.gerar(_itens(299))
    assert t.chamadas[0]["json_corpo"] == {"lote": {"registro": [{"seq": 1, "livro": 2, "num": 299, "situacao": 0}]}}
    assert r["novos"] == [{"numReg": 299, "cnm": "x"}]


def test_a_carga_inicial_leva_o_tipo_e_devolve_o_hash():
    cliente, t = _cliente(_resposta(200, {"cns": CNS, "hashImportacao": "abc123", "qtdeRegistros": 2}))
    r = cliente.carga_inicial(_itens(1, 2))
    assert r == {"hash": "abc123", "qtde": 2, "cns": CNS}
    c = t.chamadas[0]
    assert c["url"].endswith("/apiUploadCargaInicial") and c["cabecalhos"]["TipoImportacao"] == "RegistraCNM"
    assert c["json_corpo"]["lote"]["registro"][0]["cnm"] == "999999.2.0000001-14"


def test_carga_sem_hash_nao_conta_como_recebida():
    cliente, _ = _cliente(_resposta(200, {"cns": CNS, "qtdeRegistros": 2}))
    with pytest.raises(PGV.PgvCnmError):
        cliente.carga_inicial(_itens(1, 2))


def test_a_consulta_da_carga_devolve_o_status_http():
    cliente, t = _cliente(_resposta(202, {"status": "Em Fila", "hashImportacao": "abc123"}))
    assert cliente.consultar_carga("abc123") == (202, {"status": "Em Fila", "hashImportacao": "abc123"})
    assert t.chamadas[0]["cabecalhos"]["HashImportacao"] == "abc123"


def test_a_consulta_traduz_a_situacao():
    cliente, _ = _cliente(_resposta(200, {"cns": CNS, "numReg": 1, "livro": 2, "situacao": "Encerrada"}))
    assert cliente.consultar("999999.2.0000001-14")["situacao_codigo"] == PGV.ENCERRADA


# ------------------------------------------------------------------ o resultado por item (manual, pág. 12)


@pytest.mark.parametrize("frase, codigo", [
    ("CNM já registrado na 7", PGV.JA_REGISTRADO),
    ("Registro não localizado na 7", PGV.NAO_LOCALIZADO),
    ("CNS Inválido para 7", PGV.CNS_INVALIDO),
    ("CNM fornecido inválido na 7", PGV.CNM_INVALIDO),
    ("Situação Incompatível na 7", PGV.INCOMPATIVEL),
    ("Tipo Incompatível na 7", PGV.INCOMPATIVEL),
    ("Erro ao gravar no banco 7", PGV.ERRO_DA_ONR),
    ("qualquer outra coisa 7", PGV.OUTRO),
])
def test_cada_erro_do_manual_tem_o_seu_codigo(frase, codigo):
    assert PGV.classificar_erro(frase) == codigo


def test_erro_em_frase_se_liga_ao_seq():
    itens = _itens(10, 11, 12)
    r = PGV.ler_resultado({"status": "sucesso com falhas", "qtdeRegistros": 1, "qtdeFalhas": 2,
                           "erros": ["CNM já registrado na 1", "Registro não localizado na 3"]}, itens)
    assert {s: x["resultado"] for s, x in r["itens"].items()} == {
        1: PGV.JA_REGISTRADO, 2: PGV.OK, 3: PGV.NAO_LOCALIZADO}


def test_erro_em_objeto_tambem_se_le():
    itens = _itens(10, 11)
    r = PGV.ler_resultado({"status": "sucesso com falhas", "qtdeFalhas": 1,
                           "erros": [{"seq": 2, "descricao": "CNS Inválido para 2"}]}, itens)
    assert r["itens"][2]["resultado"] == PGV.CNS_INVALIDO and r["itens"][1]["resultado"] == PGV.OK


def test_conta_que_nao_fecha_nao_vira_sucesso():
    """A ONR diz duas falhas e só uma frase se liga a item: o resto fica INCERTO, nunca OK."""
    itens = _itens(10, 11, 12)
    r = PGV.ler_resultado({"status": "sucesso com falhas", "qtdeFalhas": 2,
                           "erros": ["CNM já registrado na 1"]}, itens)
    assert r["itens"][1]["resultado"] == PGV.JA_REGISTRADO
    assert r["itens"][2]["resultado"] == r["itens"][3]["resultado"] == PGV.INCERTO


def test_falhas_sem_frase_nenhuma_e_incerto():
    r = PGV.ler_resultado({"status": "falhas", "erros": []}, _itens(10))
    assert r["itens"][1]["resultado"] == PGV.INCERTO


# ------------------------------------------------------------------ o que vai e o que fica


def _ficha(numero, **mudar):
    m = {"id": 1, "numero": str(numero), "livro": "2", "livro_norm": "2", "cnm": "", "situacao": "ATIVA",
         "encerrada": 0}
    m.update(mudar)
    return m


def test_volume_de_papel_e_livro_2():
    r = PGV.avaliar(_ficha(1298, livro="2-F", livro_norm="2F"), CNS)
    assert r["item"]["cnm"] == "999999.2.0001298-03" and r["item"]["livro"] == 2


def test_encerrada_vai_com_situacao_2_e_ativa_com_0():
    assert PGV.avaliar(_ficha(5, encerrada=1, situacao="ENCERRADA"), CNS)["item"]["situacao"] == PGV.ENCERRADA
    assert PGV.avaliar(_ficha(5, situacao="ENCERRADA"), CNS)["item"]["situacao"] == PGV.ENCERRADA
    # A reabertura grava «ATIVO», com O: continua ativa.
    assert PGV.avaliar(_ficha(5, situacao="ATIVO"), CNS)["item"]["situacao"] == PGV.ATIVA


def test_numero_provisorio_nao_vai():
    r = PGV.avaliar(_ficha(PGV.LIMITE_DO_NUMERO + 23), CNS)
    assert "item" not in r and "provisório" in r["pendencia"]


def test_numero_com_letra_nao_vai():
    assert "pendencia" in PGV.avaliar(_ficha("12A"), CNS)


def test_cnm_gravado_diferente_do_calculado_nao_vai():
    r = PGV.avaliar(_ficha(1, cnm="999999.2.0000001-15"), CNS)
    assert "não é o calculado" in r["pendencia"]


def test_cnm_gravado_igual_vai():
    assert PGV.avaliar(_ficha(1, cnm="999999.2.0000001-14"), CNS)["item"]["num"] == 1


def test_sem_cns_nada_vai():
    assert "pendencia" in PGV.avaliar(_ficha(1), "")


def test_outro_livro_nao_e_deste_envio():
    assert PGV.avaliar(_ficha(1, livro="3", livro_norm="3"), CNS) == {}


# ------------------------------------------------------------------ o XML do portal


def test_o_xml_passa_no_xsd_da_onr():
    etree = pytest.importorskip("lxml.etree")
    esquema = etree.XMLSchema(etree.parse(str(XSD)))
    base = [{"livro": 2, "num": n, "cnm": PGV.CNM.montar(CNS, 2, n), "situacao": s}
            for n, s in ((1, 0), (1298, 0), (7, 2))]
    itens = PGV.com_seq(base, lambda i: "A" if i["situacao"] == 2 else "I")
    documento = etree.fromstring(PGV.xml_do_lote(itens))
    assert esquema.validate(documento), esquema.error_log
    primeiro = documento.find("REGISTRO")
    assert [c.tag for c in primeiro] == ["SEQ", "TIPO", "LIVRO", "NUM", "CNM", "SITUACAO"]
    assert primeiro.findtext("CNM") == "999999.2.0000001-14"


def test_o_xsd_guardado_e_o_da_onr():
    texto = XSD.read_text(encoding="utf-8")
    assert '<xs:element name="LOTE">' in texto and 'name="SITUACAO"' in texto
