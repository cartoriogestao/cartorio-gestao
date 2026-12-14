"""A correção da carga na alteração do acervo (T067-B, 11/12/2026).

A carga do acervo subiu um valor errado (erro de leitura da transcrição), e a
ficha está certa pelo livro — sem ato que mude dado. Manual do SIRC, seção 5.9:
«para a simples correção de erro de digitação no SIRC basta alterar o campo
correspondente». O ADMIN declara a correção da carga na tela, com o motivo, e só
no assento com a digitalização do termo anexada. O que estes testes guardam:

    · sem a declaração, o valor diferente recusa como antes;
    · com a declaração (motivo que diz onde se conferiu) e a digitalização, a
      diferença vai a confirmar, com o porquê próprio e a caixa dela; sem a
      caixa não vai, com ela vai;
    · sem a digitalização, ou sem motivo (curto, ou que não diz onde), recusa;
    · só o ADMIN;
    · campo a menos e campo a mais continuam recusando; o CPF segue a régua dele;
    · junto com o CPF averbado, os dois vão a confirmar;
    · o motivo e quem declarou ficam na linha do envio e na auditoria.

**O SIRC nunca é chamado**: `sirc_cliente.enviar` é trocado em todo teste que
envia. Nomes, livros, folhas, termos e CPFs daqui são inventados.
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    CNS, SENHA, _con, _linhas_da_tela, _matricula, _nascimento, _relatorio,
    _sirc, _subiu, _token, _xml_da_inclusao, casa)
from test_sirc_alteracao_acervo_cpf_averbado import (            # noqa: E402
    CPF_A, _ato_de_cpf, _ficha_com_cpf, _teor)

pytestmark = pytest.mark.lento

CERTO = "LUCAS INVENTADO ROCHA"
ERRADO = "LUKAS INVENTADO ROCHA"
MOTIVO = ("Conferido no livro A-7, folha 141, termo 5041, e na digitalização "
          "anexada: o prenome certo é o da ficha")


def _carga_errada(casa, *, numero, digitalizado=True, ato=True, xml_extra=None):
    """O nascimento cuja inclusão subiu com o prenome errado; a ficha, certa."""
    aid = (_nascimento(casa, nome=CERTO, numero=numero) if ato
           else _nascimento(casa, nome=CERTO, numero=numero, ato=None))
    xml = _xml_da_inclusao(casa, aid).replace(CERTO, ERRADO)
    if xml_extra:
        xml = xml_extra(xml)
    mrc = _subiu(casa, aid, xml)
    if digitalizado:
        con = _con(casa)
        con.execute("UPDATE rc_assentos SET digi_sha256=?, digi_nome=? WHERE id=?",
                    ("ab" * 32, "termo.pdf", aid))
        con.commit()
    return aid, mrc


def _preparar(casa, aid, mrc, correcao=None):
    with casa["db"].connect() as con:
        return ALTA.preparar(con, aid, cns=CNS, mrc=mrc, correcao_da_carga=correcao)


def _postar(casa, aid, mrc, *, caixas=(), correcao=MOTIVO, cliente=None, token=None):
    dados = {"csrf_token": token or _token(casa), "confirmo": "1",
             "matricula_digitada": str(aid), "confirmo_campo": list(caixas),
             "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")}
    if correcao is not None:
        dados.update({"correcao_da_carga": "1", "motivo_da_correcao": correcao})
    return (cliente or casa["c"]).post(
        f"/rcpn/{aid}/sirc-alteracao-acervo/enviar", data=dados,
        content_type="multipart/form-data", follow_redirects=cliente is None)


def _dos_nomes(lista):
    return [x for x in lista if x["campo"] == "nome"]


# ------------------------------------------------ sem a declaração, como antes


def test_sem_a_declaracao_recusa_como_hoje(casa):
    aid, mrc = _carga_errada(casa, numero=91)
    p = _preparar(casa, aid, mrc)
    assert p["correcao_da_carga"] is None
    assert [(x["campo"], x["inclusao"], x["alteracao"], x["porque"])
            for x in p["comparacao"]["recusas"]] == [
        ("nome", ERRADO, CERTO, "valor diferente")]
    assert p["comparacao"]["a_confirmar"] == [] and not p["pode_enviar"]


# ------------------------------------------------ com a declaração e a digitalização


def test_com_a_declaracao_e_a_digitalizacao_vai_a_confirmar(casa, monkeypatch):
    aid, mrc = _carga_errada(casa, numero=92)
    p = _preparar(casa, aid, mrc, correcao=f"  {MOTIVO}  ")
    assert p["correcao_da_carga"] == {"motivo": MOTIVO, "problemas": []}
    c = p["comparacao"]
    assert c["recusas"] == [], c["recusas"]
    [nome] = c["a_confirmar"]
    assert (nome["campo"], nome["inclusao"], nome["alteracao"]) == ("nome", ERRADO, CERTO)
    assert nome["porque"] == f"correção da carga (manual 5.9): {MOTIVO}"
    assert nome["token"] == ALTA.token_da_diferenca(nome)
    assert p["retidos"] == [] and p["pode_enviar"]
    # a tela mostra a caixa e leva a declaração de novo no envio
    html = " ".join(casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo",
        data={"csrf_token": _token(casa), "correcao_da_carga": "1",
              "motivo_da_correcao": MOTIVO,
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data").get_data(as_text=True).split())
    assert "Diferenças de valor a confirmar, uma a uma (1)" in html
    assert "Diferenças que recusam (0)" in html
    assert f'name="confirmo_campo" value="{nome["token"]}"' in html
    assert '<input type="hidden" name="correcao_da_carga" value="1">' in html
    assert "como está no livro (correção da carga)" in html
    # sem a caixa não vai; com ela, vai — e o XML leva o prenome da ficha
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    sem = " ".join(_postar(casa, aid, mrc).get_data(as_text=True).split())
    assert "confirme, uma a uma" in sem and s.chamadas == []
    assert _linhas_da_tela(casa, aid) == []
    com = _postar(casa, aid, mrc, caixas=[nome["token"]]).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in com
    [(_, xml, _)] = s.chamadas
    assert CERTO in xml and ERRADO not in xml


def test_a_declaracao_sem_diferenca_nao_muda_nada(casa):
    aid = _nascimento(casa, nome=CERTO, numero=93)
    mrc = _subiu(casa, aid)
    con = _con(casa)
    con.execute("UPDATE rc_assentos SET digi_sha256=? WHERE id=?", ("cd" * 32, aid))
    con.commit()
    p = _preparar(casa, aid, mrc, correcao=MOTIVO)
    assert p["comparacao"]["a_confirmar"] == [] and p["comparacao"]["recusas"] == []
    assert p["pode_enviar"]


# ------------------------------------------------ o que impede a declaração


def test_sem_a_digitalizacao_recusa(casa, monkeypatch):
    aid, mrc = _carga_errada(casa, numero=94, digitalizado=False)
    p = _preparar(casa, aid, mrc, correcao=MOTIVO)
    [problema] = p["correcao_da_carga"]["problemas"]
    assert "digitalização do termo anexada" in problema
    assert [x["porque"] for x in p["comparacao"]["recusas"]] == ["valor diferente"]
    assert p["comparacao"]["a_confirmar"] == [] and not p["pode_enviar"]
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    with pytest.raises(ALTA.AlteracaoAcervoError, match="digitalização do termo"):
        ALTA.enviar(casa["db"], aid, mrc=mrc, cns=CNS, marcado="1", digitado=str(aid),
                    registrado_por="QUEM ENVIA", correcao_da_carga=MOTIVO)
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []


@pytest.mark.parametrize("motivo, trecho", [
    ("", "sem motivo"),
    ("conferido", "sem motivo"),
    ("Está tudo certo, pode corrigir sem receio nenhum", "não diz onde se conferiu"),
    ("livro " * 80, "passa de 300"),
])
def test_sem_motivo_recusa(casa, monkeypatch, motivo, trecho):
    aid, mrc = _carga_errada(casa, numero=95)
    p = _preparar(casa, aid, mrc, correcao=motivo)
    assert any(trecho in x for x in p["correcao_da_carga"]["problemas"])
    assert [x["porque"] for x in p["comparacao"]["recusas"]] == ["valor diferente"]
    assert not p["pode_enviar"]
    html = " ".join(casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo",
        data={"csrf_token": _token(casa), "correcao_da_carga": "1",
              "motivo_da_correcao": motivo,
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data").get_data(as_text=True).split())
    assert "A correção da carga não vale:" in html
    assert "Enviar ao SIRC</button>" not in html
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    token = ALTA.token_da_diferenca({"campo": "nome", "inclusao": ERRADO,
                                     "alteracao": CERTO})
    texto = " ".join(_postar(casa, aid, mrc, caixas=[token], correcao=motivo)
                     .get_data(as_text=True).split())
    assert "Não enviado" in texto and s.chamadas == []
    assert _linhas_da_tela(casa, aid) == []


def test_o_usuario_que_nao_e_admin_nao_declara(casa, monkeypatch):
    from conftest import cg_login
    aid, mrc = _carga_errada(casa, numero=96)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    casa["db"].create_user("gerente", "GERENTE EXEMPLO", SENHA, "MANAGER")
    c = casa["app"].test_client()
    cg_login(c, "gerente", SENHA)
    html = c.get("/rcpn/sirc").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert token, "o gerente não abriu a remessa do SIRC"
    r = c.post(f"/rcpn/{aid}/sirc-alteracao-acervo",
               data={"csrf_token": token.group(1), "correcao_da_carga": "1",
                     "motivo_da_correcao": MOTIVO,
                     "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
               content_type="multipart/form-data")
    assert r.status_code == 403
    nome = ALTA.token_da_diferenca({"campo": "nome", "inclusao": ERRADO,
                                    "alteracao": CERTO})
    r = _postar(casa, aid, mrc, caixas=[nome], cliente=c, token=token.group(1))
    assert r.status_code == 403
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []


# ------------------------------------------------ o que continua recusando


def test_campo_a_menos_continua_recusando(casa):
    aid, mrc = _carga_errada(
        casa, numero=97, xml_extra=lambda x: x.replace(
            "</registroNascimentoInclusao>",
            "<observacoes2>algo</observacoes2></registroNascimentoInclusao>"))
    p = _preparar(casa, aid, mrc, correcao=MOTIVO)
    assert p["correcao_da_carga"]["problemas"] == []
    assert [x["campo"] for x in p["comparacao"]["a_confirmar"]] == ["nome"]
    assert [x["porque"] for x in p["comparacao"]["recusas"]] == [
        "campo a menos: o SIRC o apagaria"]
    assert not p["pode_enviar"]


def test_comparar_com_a_correcao_so_alcanca_o_valor_diferente():
    inc = {"nome": "A", "sexo": "MASCULINO", "dataRegistro": "x", "cpf": "1",
           "conjuge1[1]/nomeConjugePosCasamento": "P"}
    alt = {"nome": "B", "sexo": "MASCULINO", "cpfRegistrado": "1", "cpf": "2",
           "conjuge1[1]/nomeConjugePosCasamento": "Q"}
    r = ALTA.comparar(inc, alt, correcao_da_carga=MOTIVO)
    assert [(x["campo"], x["porque"]) for x in r["a_confirmar"]] == [
        ("nome", f"correção da carga (manual 5.9): {MOTIVO}")]
    assert {x["campo"]: x["porque"] for x in r["recusas"]} == {
        "cpf": "valor diferente",                          # o CPF segue a régua dele
        "conjuge1[1]/nomeConjugePosCasamento": "valor diferente",
        "cpfRegistrado": "campo a mais: a inclusão não tinha",
        "dataRegistro": "campo a menos: o SIRC o apagaria"}
    # sem a declaração, é o que sempre foi
    assert [x["campo"] for x in ALTA.comparar(inc, alt)["a_confirmar"]] == []


# ------------------------------------------------ junto com o CPF averbado


def test_junto_com_o_cpf_averbado_os_dois_vao_a_confirmar(casa):
    aid, mrc = _carga_errada(casa, numero=98, ato=False)
    _ato_de_cpf(casa, aid, teor=_teor(CPF_A))
    _ficha_com_cpf(casa, aid, CPF_A)
    p = _preparar(casa, aid, mrc, correcao=MOTIVO)
    c = p["comparacao"]
    assert c["recusas"] == [], c["recusas"]
    assert sorted((x["campo"], x["porque"]) for x in c["a_confirmar"]) == [
        ("cpf", ALTA.PORQUE_CPF_AVERBADO),
        ("cpfIgnorado", ALTA.PORQUE_MARCA_DO_CPF),
        ("nome", f"correção da carga (manual 5.9): {MOTIVO}")]
    assert p["retidos"] == [] and p["pode_enviar"]
    assert ALTA.fora_do_xsd("NASCIMENTO", p["xml"]) == []
    # sem a declaração, o CPF vai a confirmar e o nome recusa, como hoje
    sem = _preparar(casa, aid, mrc)["comparacao"]
    assert [x["campo"] for x in sem["recusas"]] == ["nome"]
    assert sorted(x["campo"] for x in sem["a_confirmar"]) == ["cpf", "cpfIgnorado"]


# ------------------------------------------------ o registro do motivo


def test_o_motivo_fica_registrado(casa, monkeypatch):
    aid, mrc = _carga_errada(casa, numero=99)
    tokens = [x["token"] for x in
              _preparar(casa, aid, mrc, correcao=MOTIVO)["comparacao"]["a_confirmar"]]
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    html = _postar(casa, aid, mrc, caixas=tokens).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in html and len(s.chamadas) == 1
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["situacao"] == "ENVIADO"
    quem = linha["registrado_por"]
    assert quem
    assert (f"correção da carga (manual 5.9), declarada por {quem}: {MOTIVO}"
            in linha["mensagem"])
    [auditoria] = _con(casa).execute(
        "SELECT details FROM audit_logs WHERE action=?",
        ("RCPN_SIRC_ALTERACAO_ACERVO_ENVIO",)).fetchall()
    detalhes = json.loads(auditoria["details"])
    assert detalhes["correcao_da_carga"] == MOTIVO
    assert detalhes["correcao_declarada_por"] == quem


def test_sem_a_declaracao_o_envio_nao_registra_correcao(casa, monkeypatch):
    aid = _nascimento(casa, numero=100)
    mrc = _subiu(casa, aid)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    r = _postar(casa, aid, mrc, correcao=None).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in r and len(s.chamadas) == 1
    [linha] = _linhas_da_tela(casa, aid)
    assert "correção da carga" not in linha["mensagem"]
    [auditoria] = _con(casa).execute(
        "SELECT details FROM audit_logs WHERE action=?",
        ("RCPN_SIRC_ALTERACAO_ACERVO_ENVIO",)).fetchall()
    assert "correcao_da_carga" not in json.loads(auditoria["details"])
