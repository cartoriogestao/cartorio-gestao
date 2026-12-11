"""A data do motivo da averbação e o ato que muda dado (09/12/2026).

O PILOTO DA ALTERAÇÃO PELA API foi recusado pelo SIRC — «Averbação 1 - Data do
Motivo: Campo obrigatório», lido só no «Relatório de Movimentos com Erro» — e a
ficha nem refletia a averbação. Decisões do titular, que estes testes guardam:

    · `dataMotivoAverbacao` em toda averbação, logo depois do motivo: a do ato
      na administrativa; a da sentença, informada, na judicial — e a judicial
      sem ela fica RETIDA, na remessa do dia e na tela do acervo. Judicial só
      com sinal de juízo; o CPF é sempre administrativo;
    · a tela «SIRC: data do motivo» grava a data, com auditoria, e só a que
      serve (judicial, dia válido, não depois da averbação nem de hoje);
    · com ato pendente que MUDA DADO, a diferença de valor contra a inclusão
      vai para confirmação, uma a uma, no clique; sem a caixa de cada uma, não
      vai. Campo a menos e a mais recusam sempre. E a ficha igual à inclusão
      fica retida («atualize a ficha»), dizendo onde corrigir — também o nome
      de casado, que vai ao SIRC desde o T062;
    · o INCERTO ganha a terceira resposta, «Recusado pelo SIRC (relatório)»:
      vira RECUSADO, e o reenvio só com outro XML.

**O SIRC nunca é chamado**: `sirc_cliente.enviar` é trocado em todo teste que
envia. Nomes, datas e matrículas daqui são inventados.
"""
from __future__ import annotations

import io
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_cliente as SC                                        # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from bd_nativo import banco                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    AGORA, CNS, SENHA, _con, _linhas_da_tela, _matricula, _nascimento,
    _preparar, _relatorio, _sirc, _subiu, _token, _xml_da_inclusao, casa)

pytestmark = pytest.mark.lento

ART_110 = ("Retificação administrativa do nome da mãe, art. 110 da Lei "
           "6.015/1973, a requerimento do registrado")
JUDICIAL = ("Averbação do divórcio, conforme mandado expedido nos autos do "
            "processo de divórcio, com sentença transitada em julgado")


def _averbacao(casa, aid, fundamento, *, data_ato="2026-10-20", natureza=None,
               tipo="AVERBACAO", origem="MANUAL") -> int:
    con = _con(casa)
    cur = con.execute(
        "INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, natureza, "
        "origem, criado_em) VALUES (?,?,?,?,?,?,?)",
        (aid, tipo, data_ato, fundamento, natureza, origem, AGORA))
    con.commit()
    return int(cur.lastrowid)


def _ato(fundamento="", *, tipo="AVERBACAO", natureza=None, teor=None,
         data_ato="2026-10-20", data_motivo=None) -> dict:
    return {"tipo": tipo, "fundamento": fundamento, "natureza": natureza,
            "teor": teor, "data_ato": data_ato, "data_motivo": data_motivo}


def _conferir(casa, aid, mrc) -> str:
    r = casa["c"].post(f"/rcpn/{aid}/sirc-alteracao-acervo",
                       data={"csrf_token": _token(casa),
                             "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
                       content_type="multipart/form-data")
    assert r.status_code == 200
    return " ".join(r.get_data(as_text=True).split())


def _postar(casa, aid, mrc, caixas=()):
    return casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
        data={"csrf_token": _token(casa), "confirmo": "1",
              "matricula_digitada": str(aid), "confirmo_campo": list(caixas),
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data", follow_redirects=True)


# ------------------------------------------------ judicial ou administrativa


@pytest.mark.parametrize("ato, esperado", [
    (_ato("art. 347 do Código de Normas do TJMA"), SIRC.ADMINISTRATIVA),
    # o CPF é administrativo mesmo quando o teor cita o juiz (do registro)
    (_ato("art. 347 do Código de Normas", teor="registro feito mediante "
          "autorização do juiz de direito da comarca"), SIRC.ADMINISTRATIVA),
    (_ato("Inclusão do CPF", natureza="cpf_347", teor="mandado"), SIRC.ADMINISTRATIVA),
    (_ato(ART_110), SIRC.ADMINISTRATIVA),
    (_ato("art. 110, independentemente de prévia autorização judicial"),
     SIRC.ADMINISTRATIVA),
    (_ato("Averbação de divórcio por escritura pública"), SIRC.ADMINISTRATIVA),
    (_ato("Averbação feita de ofício pelo oficial"), SIRC.ADMINISTRATIVA),
    (_ato("Nota conforme o art. 8º do Código de Processo Civil"), SIRC.ADMINISTRATIVA),
    (_ato("Casamento celebrado pelo juiz de paz da sede"), SIRC.ADMINISTRATIVA),
    (_ato("Retificação em processo administrativo do cartório"), SIRC.ADMINISTRATIVA),
    (_ato("Outra averbação sem sinal nenhum"), SIRC.ADMINISTRATIVA),
    (_ato(JUDICIAL), SIRC.JUDICIAL),
    (_ato("Cumprimento de mandado de averbação"), SIRC.JUDICIAL),
    (_ato("Conforme sentença"), SIRC.JUDICIAL),
    (_ato("Nos autos nº 123"), SIRC.JUDICIAL),
    (_ato("Por ordem do MM. Juiz"), SIRC.JUDICIAL),
    (_ato("Decisão do juízo da 2ª vara"), SIRC.JUDICIAL),
    (_ato("Retificação judicial do registro"), SIRC.JUDICIAL),
    (_ato("Retificação do art. 109 da LRP"), SIRC.JUDICIAL),
    (_ato("Averbação", teor="decisão transitada em julgado"), SIRC.JUDICIAL),
])
def test_judicial_so_com_sinal_de_juizo(ato, esperado):
    assert SIRC.natureza_do_motivo(ato) == esperado


def test_o_bloco_leva_a_data_do_motivo_logo_depois_do_motivo():
    adm = SIRC._bloco_dos_atos("NASCIMENTO", [_ato(ART_110)])
    assert re.search(r"<motivoAverbacao>OUTROS</motivoAverbacao>"
                     r"<dataMotivoAverbacao>2026-10-20T00:00:00\.000-03:00"
                     r"</dataMotivoAverbacao><dadosComplementares>", adm), adm
    cpf = SIRC._bloco_dos_atos("CASAMENTO", [_ato("art. 347", data_ato="2026-09-01")])
    assert ("<motivoAverbacao>ANOTACAO_CPF</motivoAverbacao><dataMotivoAverbacao>"
            "2026-09-01T00:00:00.000-03:00</dataMotivoAverbacao>") in cpf
    jud = SIRC._bloco_dos_atos("OBITO", [_ato(JUDICIAL, data_motivo="2026-08-30")])
    assert "<dataMotivoAverbacao>2026-08-30T00:00:00.000-03:00</dataMotivoAverbacao>" in jud
    sem = SIRC._bloco_dos_atos("NASCIMENTO", [_ato(JUDICIAL)])
    assert "dataMotivoAverbacao" not in sem
    depois = SIRC._bloco_dos_atos("NASCIMENTO", [_ato(JUDICIAL, data_motivo="2026-10-21")])
    assert "dataMotivoAverbacao" not in depois
    # anotação e retificação não têm data do motivo
    outros = SIRC._bloco_dos_atos("NASCIMENTO", [_ato("Anotação qualquer", tipo="ANOTACAO"),
                                                 _ato("Retificação qualquer", tipo="RETIFICACAO")])
    assert "dataMotivo" not in outros


@pytest.mark.parametrize("data_motivo, trecho", [
    (None, "sem a data da sentença"),
    ("2026-10-21", "que não serve"),
    ("2026-13-01", "que não serve"),
])
def test_a_judicial_sem_data_que_sirva_fica_retida_e_diz_onde(data_motivo, trecho):
    registro = {"tipo": "NASCIMENTO", "nome": "X", "data_ato": "2026-01-01",
                "assento_id": 77, "atos": [_ato(JUDICIAL, data_motivo=data_motivo)]}
    faltas = SIRC.o_que_falta(None, registro)
    falta = [f for f in faltas if "averbação judicial" in f]
    assert falta and trecho in falta[0] and "/rcpn/77/sirc-data-do-motivo" in falta[0], faltas
    ok = {**registro, "atos": [_ato(JUDICIAL, data_motivo="2026-10-20")]}
    assert not [f for f in SIRC.o_que_falta(None, ok) if "averbação judicial" in f]
    adm = {**registro, "atos": [_ato(ART_110)]}
    assert not [f for f in SIRC.o_que_falta(None, adm) if "averbação judicial" in f]


def test_a_coluna_nova_existe(casa):
    with casa["db"].connect() as con:
        assert banco(con).tem_coluna("rc_atos", "data_motivo")


def test_a_remessa_do_dia_retem_a_judicial_e_manda_depois_da_data(casa):
    """Ponta a ponta na remessa comum: o carregador traz o teor, a natureza e
    a data do motivo; sem a data, retido com o caminho; com ela, no XSD."""
    aid = _nascimento(casa, origem="MANUAL", ato=None, numero=61)
    ato_id = _averbacao(casa, aid, JUDICIAL)
    con = _con(casa)
    [r] = [x for x in SIRC.pendentes_de_remessa(con) if x.get("atos")
           and int(x["assento_id"]) == aid]
    assert r["atos"][0]["id"] == ato_id and "data_motivo" in r["atos"][0]
    m = SIRC.montar(con, [r], cns=CNS)
    assert not m["lotes"] or not m["lotes"][0]["quantos"]
    assert any(f"/rcpn/{aid}/sirc-data-do-motivo" in f for f in m["retidos"][0]["faltas"])
    with casa["db"].transaction() as c2:
        ALTA.gravar_data_do_motivo(c2, aid, ato_id, "2026-09-15", hoje=date(2026, 12, 9))
    [r] = [x for x in SIRC.pendentes_de_remessa(_con(casa)) if x.get("atos")
           and int(x["assento_id"]) == aid]
    m = SIRC.montar(_con(casa), [r], cns=CNS)
    assert m["retidos"] == [], m["retidos"]
    xml = m["lotes"][0]["xml"]
    assert "<dataMotivoAverbacao>2026-09-15T00:00:00.000-03:00</dataMotivoAverbacao>" in xml
    assert ALTA.fora_do_xsd("NASCIMENTO", xml) == []


# ------------------------------------------------ a tela da data do motivo


def test_a_escrevente_informa_a_data_da_sentenca(casa):
    from conftest import cg_login
    aid = _nascimento(casa, ato=None, numero=62)
    judicial = _averbacao(casa, aid, JUDICIAL)
    adm = _averbacao(casa, aid, ART_110, data_ato="2026-10-21")
    casa["db"].create_user("escrevente", "ESCREVENTE EXEMPLO", SENHA, "USER")
    c = casa["app"].test_client()
    cg_login(c, "escrevente", SENHA)
    url = f"/rcpn/{aid}/sirc-data-do-motivo"
    html = c.get(url).get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    assert "retida: falta a data" in html
    assert html.count('name="data_motivo"') == 1             # só a judicial pede

    def postar(ato_id, data):
        return " ".join(c.post(url, data={"csrf_token": token, "ato_id": ato_id,
                                          "data_motivo": data},
                               follow_redirects=True).get_data(as_text=True).split())

    def gravada():
        return _con(casa).execute("SELECT data_motivo FROM rc_atos WHERE id=?",
                                  (judicial,)).fetchone()["data_motivo"]

    assert "não pode ser depois da averbação" in postar(judicial, "2026-10-21")
    assert "Informe a data da sentença" in postar(judicial, "")
    assert "Informe a data da sentença" in postar(judicial, "2026-02-30")
    assert "é administrativa" in postar(adm, "2026-10-01")
    assert gravada() is None
    assert "Data da sentença gravada" in postar(judicial, "2026-09-15")
    assert gravada() == "2026-09-15"
    auditoria = _con(casa).execute(
        "SELECT action FROM audit_logs WHERE action=?",
        ("RCPN_SIRC_DATA_DO_MOTIVO",)).fetchall()
    assert len(auditoria) == 1
    # de outro assento, não
    outro = _nascimento(casa, ato=None, numero=63)
    assert "não é deste assento" in " ".join(c.post(
        f"/rcpn/{outro}/sirc-data-do-motivo",
        data={"csrf_token": token, "ato_id": judicial, "data_motivo": "2026-09-01"},
        follow_redirects=True).get_data(as_text=True).split())


def test_a_data_do_motivo_nao_pode_ser_depois_de_hoje(casa):
    aid = _nascimento(casa, ato=None, numero=64)
    ato_id = _averbacao(casa, aid, JUDICIAL, data_ato="2026-12-31")
    with casa["db"].transaction() as con:
        with pytest.raises(ALTA.AlteracaoAcervoError, match="depois de hoje"):
            ALTA.gravar_data_do_motivo(con, aid, ato_id, "2026-12-20",
                                       hoje=date(2026, 12, 9))


def test_a_tela_do_acervo_retem_a_judicial_sem_data(casa):
    aid = _nascimento(casa, ato=JUDICIAL, numero=65)
    _subiu(casa, aid)
    p = _preparar(casa, aid)
    assert any("sem a data da sentença" in x for x in p["retidos"]), p["retidos"]
    html = casa["c"].get(f"/rcpn/{aid}/sirc-alteracao-acervo").get_data(as_text=True)
    assert f"/rcpn/{aid}/sirc-data-do-motivo" in html


# ------------------------------------------------ o ato que muda dado


@pytest.mark.parametrize("ato, muda", [
    (_ato(ART_110), True),
    (_ato("Retificação conforme art. 109 da LRP"), True),
    (_ato("Averbação", natureza="retificacao"), True),
    (_ato("Averbação", natureza="alteracao_nome"), True),
    (_ato("Averbação", natureza="prenome_art56"), True),
    (_ato("Averbação", natureza="prenome_genero"), True),
    (_ato("Averbação", natureza="reconhecimento_filiacao"), True),
    (_ato("Correção qualquer", tipo="RETIFICACAO"), True),
    (_ato("art. 347 do Código de Normas"), False),
    (_ato("Inclusão do CPF, art. 110", natureza="cpf_347"), False),
    (_ato("Anotação de casamento", tipo="ANOTACAO"), False),
    (_ato("Averbação de nota administrativa à margem"), False),
])
def test_o_que_muda_dado(ato, muda):
    assert ALTA.muda_dado(ato) is muda


def test_a_ficha_igual_a_inclusao_com_art_110_fica_retida(casa):
    aid = _nascimento(casa, ato=ART_110, numero=66)
    mrc = _subiu(casa, aid)
    p = _preparar(casa, aid, mrc)
    assert p["comparacao"]["a_confirmar"] == [] and p["comparacao"]["recusas"] == []
    [regua] = [x for x in p["retidos"] if ALTA.FICHA_COMO_ANTES in x]
    assert f"/rcpn/{aid}/editar" in regua
    assert not p["pode_enviar"]
    html = _conferir(casa, aid, mrc)
    assert "Como corrigir a ficha" in html and f"/rcpn/{aid}/editar" in html


def test_o_nome_de_casado_diz_onde_corrigir_a_ficha():
    """Até o T062 a frase dizia que corrigir a ficha não adiantava, porque o
    campo não ia ao SIRC. Agora vai, e a frase manda corrigir."""
    ato = _ato("Retificação do nome de casada da contraente, art. 110 da LRP")
    casamento = ALTA._ficha_como_antes({"id": 7}, "CASAMENTO", [ato])
    assert ALTA.FICHA_COMO_ANTES in casamento
    assert "nomeConjugePosCasamento" in casamento and "/rcpn/7/editar" in casamento
    nascimento = ALTA._ficha_como_antes({"id": 7}, "NASCIMENTO", [ato])
    assert "/rcpn/7/editar" in nascimento and "nomeConjugePosCasamento" not in nascimento


def _com_duas_diferencas(casa, aid):
    """A inclusão como o SIRC tem: mãe e pai com a grafia de antes."""
    xml = (_xml_da_inclusao(casa, aid)
           .replace("ANA FICTICIA LIMA", "ANA FICTICIA LIMAS")
           .replace("JOSE CARLOS EXEMPLO", "JOSE CARLOS EXEMPLOS"))
    return _subiu(casa, aid, xml)


def test_com_art_110_a_diferenca_de_valor_vai_para_confirmar(casa):
    aid = _nascimento(casa, ato=ART_110, numero=67)
    mrc = _com_duas_diferencas(casa, aid)
    p = _preparar(casa, aid, mrc)
    assert p["comparacao"]["recusas"] == [], p["comparacao"]["recusas"]
    assert sorted((x["inclusao"], x["alteracao"]) for x in p["comparacao"]["a_confirmar"]) == [
        ("ANA FICTICIA LIMAS", "ANA FICTICIA LIMA"),
        ("JOSE CARLOS EXEMPLOS", "JOSE CARLOS EXEMPLO")]
    assert p["retidos"] == [] and p["pode_enviar"]
    html = _conferir(casa, aid, mrc)
    assert "Diferenças de valor a confirmar, uma a uma (2)" in html
    assert ART_110 in html                                # ao lado do texto do ato
    for x in p["comparacao"]["a_confirmar"]:
        assert f'name="confirmo_campo" value="{x["token"]}"' in html


def test_sem_todas_as_caixas_nao_vai_e_com_todas_vai(casa, monkeypatch):
    aid = _nascimento(casa, ato=ART_110, numero=68)
    mrc = _com_duas_diferencas(casa, aid)
    tokens = [x["token"] for x in _preparar(casa, aid, mrc)["comparacao"]["a_confirmar"]]
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    for caixas in ([], tokens[:1], tokens[1:], ["0" * 16, tokens[0]]):
        html = _postar(casa, aid, mrc, caixas).get_data(as_text=True)
        assert "confirme, uma a uma, as diferenças de valor" in html
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []
    html = _postar(casa, aid, mrc, tokens).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in html and len(s.chamadas) == 1
    assert "ANA FICTICIA LIMA</nome>" in s.chamadas[0][1]


def test_a_caixa_de_outro_valor_nao_serve(casa):
    """A caixa é do campo E dos dois valores: ficha mudada depois da conferência
    pede conferir de novo."""
    item = {"campo": "filiacoesNascimento[1]/nome", "inclusao": "A", "alteracao": "B"}
    assert ALTA.token_da_diferenca(item) != ALTA.token_da_diferenca({**item, "alteracao": "C"})
    p = {"comparacao": {"a_confirmar": [{**item, "token": ALTA.token_da_diferenca(item)}]}}
    assert ALTA.diferencas_sem_confirmacao(p, [ALTA.token_da_diferenca(item)]) == []
    assert len(ALTA.diferencas_sem_confirmacao(p, [])) == 1


@pytest.mark.parametrize("como, porque", [
    ("a_menos", "campo a menos"),
    ("a_mais", "campo a mais"),
])
def test_campo_a_menos_e_a_mais_recusam_mesmo_com_art_110(casa, como, porque):
    aid = _nascimento(casa, ato=ART_110, numero=69)
    xml = _xml_da_inclusao(casa, aid)
    if como == "a_menos":
        xml = xml.replace("</registroNascimentoInclusao>",
                          "<observacoes2>algo</observacoes2></registroNascimentoInclusao>")
    else:
        xml = re.sub(r"<sexo>[^<]*</sexo>(?=</registroNascimentoInclusao>|<)", "", xml, count=1)
    mrc = _subiu(casa, aid, xml)
    p = _preparar(casa, aid, mrc)
    assert any(x["porque"].startswith(porque) for x in p["comparacao"]["recusas"]), \
        p["comparacao"]["recusas"]
    assert not p["pode_enviar"]


def test_so_o_ato_pendente_conta_como_muda_dado(casa):
    """A retificação antiga do acervo já estava na ficha quando a carga subiu:
    não afrouxa a comparação nem retém pela ficha igual."""
    aid = _nascimento(casa, numero=70)                    # o ato padrão, que não muda
    _averbacao(casa, aid, ART_110, data_ato="2020-01-10", origem="ARQUIVO")
    mrc = _subiu(casa, aid)
    p = _preparar(casa, aid, mrc)
    assert p["mudam_dado"] == [] and p["retidos"] == [] and p["pode_enviar"]


# ------------------------------------------------ o INCERTO: recusado no relatório


def test_o_incerto_recusado_no_relatorio_vira_recusado(casa, monkeypatch):
    aid = _nascimento(casa, numero=71)
    mrc = _subiu(casa, aid)
    _sirc(casa, monkeypatch, SC.SircClienteError("caiu"))
    _postar(casa, aid, mrc)
    [linha] = _linhas_da_tela(casa, aid)
    md5 = re.search(r"xml md5 ([0-9a-f]{32})", linha["mensagem"]).group(1)
    tela = " ".join(casa["c"].get(f"/rcpn/{aid}/sirc-alteracao-acervo")
                    .get_data(as_text=True).split())
    assert "Relatório de Movimentos com Erro" in tela and f"<code>{md5}</code>" in tela
    assert tela.index("Relatório de Movimentos com Erro") < tela.index("a consulta do registro")
    assert "Recusado pelo SIRC (relatório)" in tela
    url = f"/rcpn/{aid}/sirc-alteracao-acervo/resolver"
    dados = {"csrf_token": _token(casa), "envio_id": linha["id"],
             "desfecho": "RECUSADO", "matricula_digitada": str(aid)}
    casa["c"].post(url, data={**dados, "nota": "curto"})
    assert _linhas_da_tela(casa, aid)[0]["protocolo"].startswith("INCERTO:")
    motivo = "Averbação 1 - Data do Motivo: Campo obrigatório"
    casa["c"].post(url, data={**dados, "nota": motivo})
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["situacao"] == "REJEITADO" and linha["protocolo"].startswith("RECUSADO:")
    assert motivo in linha["protocolo"] and motivo in linha["mensagem"]
    assert ALTA.estado(linha) == ALTA.RECUSADO
    p = _preparar(casa, aid, mrc)
    assert p["incerto"] is None and not p["pode_enviar"]
    assert any("já recusou este mesmo XML" in x for x in p["recusas"])
    con = _con(casa)
    con.execute("UPDATE rc_atos SET fundamento = fundamento || ', conferida' "
                "WHERE assento_id=?", (aid,))
    con.commit()
    assert _preparar(casa, aid, mrc)["pode_enviar"]       # outro XML, outro MD5


def test_o_recusado_nao_fecha_nem_consta_junto(casa):
    with casa["db"].transaction() as con:
        with pytest.raises(ALTA.AlteracaoAcervoError, match="não as duas"):
            ALTA.resolver_incerto(con, 1, consta=True, recusado=True,
                                  nota="uma nota longa o bastante",
                                  registrado_por="quem", digitado="1")


def test_so_o_admin_resolve_e_so_a_escrevente_nao_entra_no_envio(casa):
    """A data do motivo é aberta à escrevente; o resto da tela continua do ADMIN."""
    from conftest import cg_login
    aid = _nascimento(casa, numero=72)
    casa["db"].create_user("escrevente2", "ESCREVENTE DOIS", SENHA, "USER")
    c = casa["app"].test_client()
    cg_login(c, "escrevente2", SENHA)
    assert c.get(f"/rcpn/{aid}/sirc-data-do-motivo").status_code == 200
    assert c.get(f"/rcpn/{aid}/sirc-alteracao-acervo").status_code == 403
