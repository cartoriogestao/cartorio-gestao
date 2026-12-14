"""A série única dos ofícios expedidos (decisão do titular de 06/12/2026, RC014).

    «numeração precisamos ter um padrão para o sistema todo»

O QUE ESTES TESTES GUARDAM
    - uma série por ano, para a casa inteira, no formato «NNN/AAAA»;
    - o número é do documento: pedir de novo devolve o mesmo;
    - o cancelado não devolve o número à série, e o documento ganha outro;
    - a série recomeça no ano novo.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import oficios_expedidos as OF  # noqa: E402
from bd_nativo import banco  # noqa: E402


def test_o_formato_e_tres_algarismos_barra_ano():
    assert OF.formatar(7, 2026) == "007/2026"
    assert OF.formatar(1234, 2027) == "1234/2027"


def test_a_serie_e_da_casa_e_o_numero_e_do_documento(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="rc_termos_paternidade", origem_id=10,
                       assunto="Averiguação", destinatario="Juízo Exemplo",
                       agora="2026-12-06T09:00:00", usuario="CARLA EXEMPLO")
        b = OF.numerar(con, origem="rc_funai", origem_id=10, assunto="FUNAI",
                       agora="2026-12-06T09:05:00")
        de_novo = OF.numerar(con, origem="rc_termos_paternidade", origem_id=10,
                             assunto="Averiguação", agora="2026-12-06T10:00:00")
    assert (a["numero"], a["novo"]) == ("001/2026", True)
    assert (b["numero"], b["novo"]) == ("002/2026", True)        # outra atribuição, mesma série
    assert (de_novo["numero"], de_novo["novo"]) == ("001/2026", False)
    assert a["numerado_por"] == "CARLA EXEMPLO" and a["destinatario"] == "Juízo Exemplo"


def test_o_cancelado_nao_volta_a_serie(cg_casa):
    """O cancelamento virá com a tela; a regra já vale: o número cancelado fica ocupado."""
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="Teste",
                       agora="2026-12-06T09:00:00")
        banco(con).escrever("UPDATE oficios_expedidos SET cancelado_em=%s, "
                            "cancelado_motivo='saiu com erro' WHERE id=%s",
                            ("2026-12-06T09:01:00", a["id"]))
        b = OF.numerar(con, origem="x", origem_id=1, assunto="Teste",
                       agora="2026-12-06T09:03:00")
        assert OF.do_documento(con, "x", 1)["id"] == b["id"]
    assert b["numero"] == "002/2026"


def test_o_ano_novo_recomeca_a_serie_e_o_assunto_e_obrigatorio(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        OF.numerar(con, origem="x", origem_id=1, assunto="T", agora="2026-12-31T23:00:00")
        novo = OF.numerar(con, origem="x", origem_id=2, assunto="T",
                          agora="2027-01-02T08:00:00")
        with pytest.raises(OF.OficioError, match="assunto"):
            OF.numerar(con, origem="x", origem_id=3, assunto="", agora="2027-01-02T08:00:00")
    assert novo["numero"] == "001/2027"


# ------------------------------------- a tela e o registro avulso (14/12/2026)
#
#   «sistema tem que ter um meio de controle dos ofícios expedidos» — o titular.


def test_o_inicio_do_ano_faz_a_serie_continuar_do_papel(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        assert OF.proximo(con, 2026) == 1
        feito = OF.informar_inicio(con, 2026, "40", agora="2026-12-14T09:00:00",
                                   usuario="OFICIAL EXEMPLO", observacao="pasta de 2026")
        a = OF.numerar(con, origem="x", origem_id=1, assunto="T",
                       agora="2026-12-14T09:01:00")
        # O início corrigido para baixo não faz a série voltar.
        OF.informar_inicio(con, 2026, 10, agora="2026-12-14T09:02:00", usuario="O")
        b = OF.numerar(con, origem="x", origem_id=2, assunto="T",
                       agora="2026-12-14T09:03:00")
        # Outro ano começa do zero, até ser informado.
        assert OF.proximo(con, 2027) == 1
    assert feito["ultimo_no_papel"] == 40 and feito["colidem"] == []
    assert (a["numero"], b["numero"]) == ("041/2026", "042/2026")


def test_o_inicio_depois_de_numeros_dados_aponta_os_que_repetem(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        for i in (1, 2, 3):
            OF.numerar(con, origem="x", origem_id=i, assunto="T",
                       agora="2026-12-14T09:00:00")
        OF.cancelar(con, OF.do_documento(con, "x", 1)["id"], motivo="saiu com erro de nome",
                    agora="2026-12-14T09:05:00", usuario="O")
        feito = OF.informar_inicio(con, 2026, 2, agora="2026-12-14T10:00:00", usuario="O")
        seguinte = OF.proximo(con, 2026)
    assert [x["numero"] for x in feito["colidem"]] == ["002/2026"]   # o cancelado não conta
    assert seguinte == 4


def test_o_inicio_recusa_valor_que_nao_e_numero_e_ano_futuro(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        for ano, ultimo in ((2026, ""), (2026, "-1"), (2026, "abc"), (2027, 3)):
            with pytest.raises(OF.OficioError):
                OF.informar_inicio(con, ano, ultimo, agora="2026-12-14T10:00:00", usuario="O")
        assert OF.inicio_do_ano(con, 2026) is None


def test_o_avulso_espera_o_inicio_do_ano(cg_casa):
    """Sem o último número do papel, o avulso não numera: repetiria um que já saiu."""
    db = cg_casa["db"]
    with db.transaction() as con:
        with pytest.raises(OF.OficioError, match="último número"):
            OF.registrar_avulso(con, chave=OF.nova_chave(), assunto="Plano de ação",
                                destinatario="Corregedoria Exemplo",
                                agora="2026-12-14T09:00:00", usuario="O")
        assert OF.proximo(con, 2026) == 1


def test_o_avulso_pega_o_proximo_da_mesma_serie_e_o_duplo_clique_nao_gasta(cg_casa):
    db = cg_casa["db"]
    chave = OF.nova_chave()
    with db.transaction() as con:
        OF.informar_inicio(con, 2026, 12, agora="2026-12-14T08:00:00", usuario="O")
        do_sistema = OF.numerar(con, origem="rc_termos_paternidade", origem_id=5,
                                assunto="Averiguação", agora="2026-12-14T08:30:00")
        a = OF.registrar_avulso(
            con, chave=chave, assunto="Plano de ação — DECISÃO-COGEX",
            destinatario="Corregedoria Geral Exemplo", referencia="Digidoc 0000/2023",
            data_do_oficio="2026-12-14", observacao="minuta da RI",
            agora="2026-12-14T09:00:00", usuario="CARLA EXEMPLO")
        de_novo = OF.registrar_avulso(
            con, chave=str(chave), assunto="Plano de ação — DECISÃO-COGEX",
            destinatario="Corregedoria Geral Exemplo", agora="2026-12-14T09:00:05",
            usuario="CARLA EXEMPLO")
    assert do_sistema["numero"] == "013/2026"
    assert (a["numero"], a["novo"], a["origem"]) == ("014/2026", True, OF.AVULSO)
    assert (a["referencia"], a["data_do_oficio"], a["numerado_por"]) == \
        ("Digidoc 0000/2023", "2026-12-14", "CARLA EXEMPLO")
    assert (de_novo["id"], de_novo["novo"]) == (a["id"], False)


def test_o_avulso_recusa_o_que_falta_e_a_data_de_outro_ano(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        OF.informar_inicio(con, 2026, 0, agora="2026-12-14T08:00:00", usuario="O")
        base = dict(chave=OF.nova_chave(), assunto="A", destinatario="D",
                    agora="2026-12-14T09:00:00", usuario="O")
        for troca, frase in (({"chave": "0"}, "expirou"), ({"chave": "x"}, "expirou"),
                             ({"destinatario": " "}, "destinatário"),
                             ({"assunto": ""}, "assunto"),
                             ({"data_do_oficio": "2025-12-30"}, "deste ano"),
                             ({"data_do_oficio": "14/12/2026"}, "data do ofício")):
            with pytest.raises(OF.OficioError, match=frase):
                OF.registrar_avulso(con, **(base | troca))
        assert OF.proximo(con, 2026) == 1


def test_cancelar_pede_motivo_e_o_numero_fica_ocupado(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="T", agora="2026-12-14T09:00:00")
        with pytest.raises(OF.OficioError, match="motivo"):
            OF.cancelar(con, a["id"], motivo="erro", agora="2026-12-14T09:01:00", usuario="O")
        c = OF.cancelar(con, a["id"], motivo="destinatário errado no papel",
                        agora="2026-12-14T09:02:00", usuario="GERENTE EXEMPLO")
        with pytest.raises(OF.OficioError, match="cancelado"):
            OF.cancelar(con, a["id"], motivo="de novo, por engano",
                        agora="2026-12-14T09:03:00", usuario="O")
        with pytest.raises(OF.OficioError, match="cancelado"):
            OF.registrar_envio(con, a["id"], enviado_em="2026-12-14", meio="Malote Digital",
                               agora="2026-12-14T09:04:00", usuario="O")
        seguinte = OF.proximo(con, 2026)
    assert (c["cancelado_por"], c["cancelado_motivo"]) == \
        ("GERENTE EXEMPLO", "destinatário errado no papel")
    assert seguinte == 2


def test_o_pdf_assinado_guarda_o_hash_e_nao_se_troca(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="T", agora="2026-12-14T09:00:00")
        with pytest.raises(OF.OficioError, match="hash"):
            OF.anexar_assinado(con, a["id"], anexo_id=7, sha256="nada",
                               agora="2026-12-14T09:01:00", usuario="O")
        feito = OF.anexar_assinado(con, a["id"], anexo_id=7, sha256="AB" * 32,
                                   agora="2026-12-14T09:01:00", usuario="CARLA EXEMPLO")
        with pytest.raises(OF.OficioError, match="já tem o PDF"):
            OF.anexar_assinado(con, a["id"], anexo_id=8, sha256="cd" * 32,
                               agora="2026-12-14T09:02:00", usuario="O")
    assert (feito["assinado_anexo_id"], feito["assinado_sha256"]) == (7, "ab" * 32)
    assert OF.falta(feito) == ["envio"]


def test_o_envio_se_anota_e_se_corrige(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="T", agora="2026-12-14T09:00:00")
        with pytest.raises(OF.OficioError, match="por onde"):
            OF.registrar_envio(con, a["id"], enviado_em="2026-12-14", meio="",
                               agora="2026-12-14T09:01:00", usuario="O")
        with pytest.raises(OF.OficioError, match="futura"):
            OF.registrar_envio(con, a["id"], enviado_em="2026-12-15", meio="E-mail",
                               agora="2026-12-14T09:01:00", usuario="O")
        OF.registrar_envio(con, a["id"], enviado_em="2026-12-14", meio="E-mail",
                           agora="2026-12-14T09:02:00", usuario="O")
        e = OF.registrar_envio(con, a["id"], enviado_em="2026-12-14", meio="Digidoc",
                               referencia="protocolo 123", agora="2026-12-14T09:03:00",
                               usuario="CARLA EXEMPLO")
    assert (e["enviado_meio"], e["enviado_referencia"], e["envio_registrado_por"]) == \
        ("Digidoc", "protocolo 123", "CARLA EXEMPLO")
    assert OF.falta(e) == ["PDF assinado"]


def test_a_lista_busca_sem_acento_e_filtra_os_pendentes(cg_casa):
    db = cg_casa["db"]
    with db.transaction() as con:
        OF.informar_inicio(con, 2026, 0, agora="2026-12-14T08:00:00", usuario="O")
        a = OF.registrar_avulso(con, chave=OF.nova_chave(), assunto="Plano de ação",
                                destinatario="Corregedoria Geral Exemplo",
                                referencia="Digidoc 0000/2023",
                                agora="2026-12-14T09:00:00", usuario="O")
        b = OF.numerar(con, origem="rc_termos_paternidade", origem_id=9,
                       assunto="Averiguação oficiosa de paternidade",
                       destinatario="Juízo Exemplo", agora="2026-12-14T09:10:00")
        OF.cancelar(con, b["id"], motivo="gerado de novo depois", agora="2026-12-14T09:11:00",
                    usuario="O")
        OF.numerar(con, origem="x", origem_id=1, assunto="T", agora="2025-05-01T09:00:00")
        lista = OF.lista(con, ano=2026)
        por_busca = {t: [x["numero"] for x in OF.lista(con, ano=2026, busca=t)]
                     for t in ("PLANO DE ACAO", "corregedoria digidoc", "002/2026", "paternidade",
                               "avulso", "juizo", "nada disso")}
        pendentes = [x["numero"] for x in OF.lista(con, ano=2026, situacao="pendentes")]
        cancelados = [x["numero"] for x in OF.lista(con, ano=2026, situacao="cancelados")]
        anos = OF.anos(con, hoje="2026-12-14")
    assert [x["numero"] for x in lista] == ["002/2026", "001/2026"]   # o mais novo primeiro
    assert lista[1]["origem_nome"].startswith("Registro avulso")
    assert por_busca == {"PLANO DE ACAO": ["001/2026"], "corregedoria digidoc": ["001/2026"],
                         "002/2026": ["002/2026"], "paternidade": ["002/2026"],
                         "avulso": ["001/2026"], "juizo": ["002/2026"], "nada disso": []}
    assert pendentes == [a["numero"]] and cancelados == ["002/2026"]
    assert anos == [2026, 2025]


def test_o_pdf_se_confere_pelo_conteudo():
    assert OF.conferir_pdf("a.pdf", b"%PDF-1.7 ... /ByteRange [0 1 2 3]") is True
    assert OF.conferir_pdf("A.PDF", b"%PDF-1.4 sem assinatura") is False
    for nome, conteudo, frase in (("a.docx", b"%PDF-", "PDF"), ("a.pdf", b"", "vazio"),
                                  ("a.pdf", b"<html>", "de verdade")):
        with pytest.raises(OF.OficioError, match=frase):
            OF.conferir_pdf(nome, conteudo)
