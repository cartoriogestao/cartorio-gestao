"""
Testes das TELAS do aviso de intimacao, da entrega e do edital.

POR QUE ELES EXISTEM SEPARADOS DOS DE DOMINIO
    Buraco de tela nao aparece em teste de dominio. Foi assim com o devedor,
    com o apontamento, com a numeracao e com a remessa: funcao pronta e
    testada que nenhuma tela chamava.

    Estes conferem o caminho inteiro do balcao: o aviso sai NA FICHA do titulo,
    a entrega se registra na tela dos avisos, o edital se publica dali, e a
    folha do dia baixa em `.odt` para afixar na parede.
"""
from __future__ import annotations

import glob
import io
import re
import sqlite3
import sys
import zipfile
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

SENHA = "Senha#12345"


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _sessao(cg_casa, papel: str = "ADMIN"):
    app = cg_casa['app']
    banco = cg_casa['banco']
    dados = cg_casa['dados']
    cg_casa['db'].create_user("tabeliao", "MARIO EXEMPLO DOS SANTOS",
                                SENHA, papel)
    # O PROTESTO ESTA DESLIGADO DE FABRICA desde 01/09/2026 — ordem do
    # oficial. Estes testes exercitam as TELAS dele, e por isso o LIGAM
    # aqui, de proposito e a vista: eles provam que o modulo funciona
    # quando ele voltar, que e o que «fica para um futuro» quer dizer.
    cg_casa['db'].set_settings({"modulo_protesto_ligado": "1"})
    c = app.test_client()
    c.post("/login",
           data={"username": "tabeliao", "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return {"app": app, "c": c, "banco": banco}


@pytest.fixture()
def s(cg_casa):
    return _sessao(cg_casa)


def _con(s) -> sqlite3.Connection:
    con = sqlite3.connect(s["banco"])
    con.row_factory = sqlite3.Row
    return con


def titulo_apontado(s) -> int:
    """Um titulo apontado, gravado pelo dominio — a tela so consulta."""
    import protesto as PT
    from database import Database

    sv = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
          "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
          "serventia_titulo": "Tabelião e Oficial de Registro",
          "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
    db = Database(s["banco"])
    agora = db.now()
    with db.transaction() as con:
        con.row_factory = sqlite3.Row
        tid = PT.cadastrar_titulo(con, {
            "apresentante_codigo": "001", "apresentante_nome": "BANCO DO BRASIL",
            "especie": "DMI", "numero_titulo": "9911/1",
            "nosso_numero": "NN9911", "data_emissao": "2026-01-05",
            "data_vencimento": "2026-02-05", "valor": "1200.00",
            "saldo": "1310.45", "praca_protesto": "CIDADE EXEMPLO",
            "cedente": {"nome": "LOJA CENTRAL LTDA",
                        "documento": "00000017000149"},
            "devedores": [{"nome": "JOSÉ DA SILVA", "CPF": "04785512388",
                           "enderecos": [{"endereco": "RUA GRANDE, 10",
                                          "bairro": "CENTRO",
                                          "cidade": "Cidade Exemplo",
                                          "uf": "MA"}]}],
        }, origem="CRA", origem_chave="lote:1", agora=agora)
        PT.lancar_apontamento(con, tid, sv=sv, agora=agora,
                              data_extenso="vinte e cinco de agosto")
    return tid


def emitir(s, titulo_id: int, **extra):
    ficha = s["c"].get(f"/protesto/{titulo_id}").get_data(as_text=True)
    dados = {"csrf_token": _token(ficha)}
    dados.update(extra)
    return s["c"].post(f"/protesto/{titulo_id}/aviso", data=dados,
                       follow_redirects=True)


def aviso_id(s) -> int:
    return _con(s).execute("SELECT MAX(id) i FROM pt_avisos").fetchone()["i"]


def registrar(s, aid: int, *, sem_comprovante: bool = False, **extra):
    """O desfecho do aviso, pela tela. A ENTREGUE leva o canhoto assinado
    junto (29/10/2026: sem ele a entrega só entra com afirmação expressa) — um
    arquivo próprio de cada aviso; `sem_comprovante` manda sem, para o teste
    da recusa."""
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    dados = {"csrf_token": _token(tela)}
    dados.update(extra)
    if (dados.get("entregue") == "1" and "comprovante" not in dados
            and not sem_comprovante):
        dados["comprovante"] = (
            io.BytesIO(b"%PDF-1.4 canhoto do aviso " + str(aid).encode()),
            f"canhoto-aviso-{aid}.pdf")
    return s["c"].post(f"/protesto/avisos/{aid}/entrega", data=dados,
                       follow_redirects=True)


# ------------------------------------------------------------- a ficha


def test_a_ficha_oferece_o_aviso_no_titulo_apontado(s):
    tid = titulo_apontado(s)
    html = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    assert "Avisos de intimação" in html
    assert "Emitir aviso" in html
    assert "congela no aviso" in html


def test_a_ficha_NAO_oferece_aviso_de_titulo_nao_apontado(s):
    # O apontamento é o primeiro ato, e é ele que dá o protocolo do aviso.
    tid = titulo_apontado(s)
    con = _con(s)
    with con:
        con.execute("UPDATE pt_titulos SET situacao='RECEBIDO' WHERE id=?",
                    (tid,))
    html = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    assert "Só se emite aviso de título" in html
    assert f'action="/protesto/{tid}/aviso"' not in html


def test_emitir_o_aviso_pela_ficha(s):
    tid = titulo_apontado(s)
    html = emitir(s, tid).get_data(as_text=True)
    assert "Aviso 1/" in html and "JOSÉ DA SILVA" in html

    aviso = _con(s).execute("SELECT * FROM pt_avisos").fetchone()
    assert aviso["situacao"] == "EMITIDO"
    assert aviso["endereco"] == "RUA GRANDE, 10"
    assert aviso["emitido_por"] == "MARIO EXEMPLO DOS SANTOS"


def test_endereco_do_balcao_vale_so_para_aquele_aviso(s):
    tid = titulo_apontado(s)
    emitir(s, tid, endereco="PRAÇA DA MATRIZ, 3", bairro="CENTRO")
    aviso = _con(s).execute("SELECT * FROM pt_avisos").fetchone()
    assert aviso["endereco"] == "PRAÇA DA MATRIZ, 3"
    # O cadastro do devedor não muda: o endereço melhor foi para o papel.
    dev = _con(s).execute("SELECT endereco FROM pt_devedores").fetchone()
    assert dev["endereco"] == "RUA GRANDE, 10"


def test_a_ficha_mostra_os_avisos_ja_emitidos(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    # O segundo aviso igual só sai com a confirmação e o motivo (01/12/2026).
    emitir(s, tid, confirmo_segundo="1",
           motivo_segundo="o primeiro papel se perdeu na entrega")
    html = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    ano = date.today().year              # a numeração é do ano da emissão
    # O número inteiro: «2/2026» também é pedaço do vencimento 05/02/2026, e
    # era ele que o teste achava, com o segundo aviso recusado.
    for numero in (1, 2):
        assert re.search(rf"(?<![\d/]){numero}/{ano}\b", html), numero
    assert "esperando desfecho" in html


# ---------------------------------------------------------- a entrega


def test_a_tela_abre_e_diz_o_que_fazer(s):
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Avisos de intimação" in html
    # o título da lista mudou em 15/10/2026: Resolve antes do edital
    assert "Nenhum aviso não entregue esperando" in html
    assert "Nenhum aviso esperando." in html


def test_a_tela_esta_no_menu(s):
    # A lista mora em `/protesto` desde a 3.6.193 (24/09/2026); o endereço
    # antigo só redireciona, e o redirecionamento não traz menu — 14/10/2026.
    html = s["c"].get("/protesto").get_data(as_text=True)
    assert "/protesto/avisos" in html


def test_entrega_com_exito_lavra_a_intimacao(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    html = registrar(s, aviso_id(s), entregue="1",
                     recebido_por="MARIA").get_data(as_text=True)
    assert "intimação pessoal foi lavrada" in html

    con = _con(s)
    assert con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                       (tid,)).fetchone()[0] == "INTIMADO"
    ato = con.execute("SELECT * FROM pt_atos WHERE tipo='INTIMACAO'").fetchone()
    assert '"modo": "PESSOAL"' in ato["detalhe_json"]
    assert "MARIA" in ato["detalhe_json"]


def test_entrega_sem_exito_NAO_intima_e_manda_para_o_edital(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    html = registrar(s, aviso_id(s), entregue="0", motivo="11",
                     observacao="ninguém em casa").get_data(as_text=True)
    assert "Ausente" in html
    assert "Resolve, e depois edital" in html

    con = _con(s)
    assert con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                       (tid,)).fetchone()[0] == "APONTADO"
    assert con.execute("SELECT COUNT(*) c FROM pt_atos WHERE tipo='INTIMACAO'"
                       ).fetchone()["c"] == 0
    assert "Não entregues — Resolve, e depois edital" in html


def test_nao_entrega_sem_motivo_avisa_e_nao_grava(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    html = registrar(s, aviso_id(s), entregue="0").get_data(as_text=True)
    assert "Ausente" in html          # a mensagem lista o catálogo
    assert _con(s).execute("SELECT situacao FROM pt_avisos").fetchone()[0] == "EMITIDO"


# ------------------------------------------------------------- o edital


def test_publicar_o_edital_lavra_a_intimacao_por_edital(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="2")

    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    html = s["c"].post(f"/protesto/avisos/{aid}/edital",
                       data={"csrf_token": _token(tela)},
                       follow_redirects=True).get_data(as_text=True)
    assert f"ED-{date.today().year}-0001" in html
    assert "intimação por edital foi lavrada" in html

    con = _con(s)
    assert con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                       (tid,)).fetchone()[0] == "INTIMADO"
    edital = con.execute("SELECT * FROM pt_editais").fetchone()
    assert edital["teor"] and edital["hash_teor"]
    assert "JOSÉ DA SILVA" in edital["teor"]


def test_o_edital_baixa_em_odt_com_o_teor_congelado(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="2")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    s["c"].post(f"/protesto/avisos/{aid}/edital",
                data={"csrf_token": _token(tela)}, follow_redirects=True)

    eid = _con(s).execute("SELECT id FROM pt_editais").fetchone()["id"]
    r = s["c"].get(f"/protesto/editais/{eid}.odt")
    assert r.status_code == 200
    assert "opendocument" in r.headers["Content-Type"]
    assert r.data[:2] == b"PK"                 # .odt é um zip


def test_a_folha_do_dia_junta_os_editais(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="2")
    canhoto_da_tentativa(s, aid)
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    s["c"].post(f"/protesto/avisos/{aid}/edital",
                data={"csrf_token": _token(tela)}, follow_redirects=True)

    r = s["c"].get("/protesto/editais/dia.odt")
    assert r.status_code == 200
    assert r.data[:2] == b"PK"


def canhoto_da_tentativa(s, aid: int):
    """O canhoto com a tentativa anotada, anexado ao aviso não entregue: sem
    ele o edital fica suspenso (regra do oficial, 30/11/2026)."""
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    return s["c"].post(
        f"/protesto/avisos/{aid}/comprovante",
        data={"csrf_token": _token(tela),
              "comprovante": (io.BytesIO(b"%PDF-1.4 tentativa do aviso "
                                         + str(aid).encode()),
                              f"tentativa-aviso-{aid}.pdf")},
        follow_redirects=True)


def _edital_na_folha(s, numero: int, teor: str, *, ato_cancelado=None,
                     canhoto=True) -> None:
    """Edital do dia 2026-08-14. Sem `ato_cancelado` ele fica sem ato, como o do
    acervo; com ele, amarrado a uma intimação cancelada (1) ou viva (0). Com
    `canhoto=False`, o aviso fica sem o comprovante da tentativa: suspenso."""
    dia = "2026-08-14"
    con = _con(s)
    with con:
        tid = int(con.execute(
            """INSERT INTO pt_titulos(especie, numero_titulo, situacao, origem,
                   criado_em) VALUES ('DMI',?,'INTIMADO','CRA',?)""",
            (f"F{numero}", dia)).lastrowid)
        aviso = int(con.execute(
            """INSERT INTO pt_avisos(titulo_id, numero, ano, situacao, emitido_em,
                   criado_em) VALUES (?,?,2026,'EDITAL',?,?)""",
            (tid, numero, dia, dia)).lastrowid)
        ato = None
        if ato_cancelado is not None:
            ato = int(con.execute(
                """INSERT INTO pt_atos(titulo_id, tipo, data_ato, origem, cancelado,
                       criado_em) VALUES (?,'INTIMACAO',?,'MANUAL',?,?)""",
                (tid, dia, ato_cancelado, dia)).lastrowid)
        con.execute(
            """INSERT INTO pt_editais(numero, ano, aviso_id, titulo_id,
                   publicado_em, teor, ato_id, criado_em)
               VALUES (?,2026,?,?,?,?,?,?)""",
            (numero, aviso, tid, dia, teor, ato, dia))
        if canhoto:
            con.execute(
                """INSERT INTO attachments(entity_type, entity_id,
                       original_name, stored_name, stored_path, sha256,
                       size_bytes, uploaded_at)
                   VALUES ('PT_AVISO',?,?,?,?,?,?,?)""",
                (aviso, "canhoto.pdf", "canhoto.pdf", "canhoto.pdf",
                 f"canhoto-{aviso}", 9, dia))
    con.close()


def test_a_folha_do_dia_nao_leva_o_edital_SUSPENSO_e_diz_qual(s):
    """Regra do oficial, 30/11/2026: sem o comprovante da tentativa, o edital
    não se afixa."""
    _edital_na_folha(s, 1, "TEOR-COM-CANHOTO")
    _edital_na_folha(s, 2, "TEOR-SEM-CANHOTO", canhoto=False)
    r = s["c"].get("/protesto/editais/dia.odt?dia=2026-08-14")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    conteudo = zipfile.ZipFile(io.BytesIO(r.data)).read("content.xml").decode("utf-8")
    assert "TEOR-COM-CANHOTO" in conteudo
    assert "TEOR-SEM-CANHOTO" not in conteudo
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "SEM 1 edital(is) suspenso(s)" in html


def test_folha_de_dia_so_com_suspensos_diz_por_que_e_volta(s):
    _edital_na_folha(s, 1, "TEOR-SEM-CANHOTO", canhoto=False)
    html = s["c"].get("/protesto/editais/dia.odt?dia=2026-08-14",
                      follow_redirects=True).get_data(as_text=True)
    assert "Nenhum edital de 2026-08-14 pode ser afixado" in html
    assert "comprovante da tentativa" in html


def test_a_folha_do_dia_nao_leva_edital_de_ato_cancelado(s):
    _edital_na_folha(s, 1, "TEOR-DO-MORTO", ato_cancelado=1)
    _edital_na_folha(s, 2, "TEOR-DO-VIVO", ato_cancelado=0)
    _edital_na_folha(s, 3, "TEOR-DO-ACERVO")
    r = s["c"].get("/protesto/editais/dia.odt?dia=2026-08-14")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    conteudo = zipfile.ZipFile(io.BytesIO(r.data)).read("content.xml").decode("utf-8")
    assert "TEOR-DO-VIVO" in conteudo and "TEOR-DO-ACERVO" in conteudo
    assert "TEOR-DO-MORTO" not in conteudo


def test_folha_de_dia_so_com_edital_de_ato_cancelado_avisa_e_volta(s):
    _edital_na_folha(s, 1, "TEOR-DO-MORTO", ato_cancelado=1)
    html = s["c"].get("/protesto/editais/dia.odt?dia=2026-08-14",
                      follow_redirects=True).get_data(as_text=True)
    assert "Nenhum edital publicado" in html


def test_folha_de_dia_sem_edital_avisa_e_volta(s):
    html = s["c"].get("/protesto/editais/dia.odt",
                      follow_redirects=True).get_data(as_text=True)
    assert "Nenhum edital publicado" in html


def test_edital_sem_tentativa_avisa_e_volta(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    html = s["c"].post(f"/protesto/avisos/{aid}/edital",
                       data={"csrf_token": _token(tela)},
                       follow_redirects=True).get_data(as_text=True)
    assert "não foi entregue" in html
    assert _con(s).execute("SELECT COUNT(*) c FROM pt_editais").fetchone()["c"] == 0


def test_edital_que_nao_existe_nao_estoura(s):
    assert s["c"].get("/protesto/editais/9999.odt").status_code == 404


def test_emitir_e_de_quem_atende_e_a_lista_e_de_todos(cg_casa):
    s = _sessao(cg_casa, papel="AUDITOR")
    tela = s["c"].get("/protesto/avisos")
    assert tela.status_code == 200
    r = s["c"].post("/protesto/1/aviso",
                    data={"csrf_token": _token(tela.get_data(as_text=True))})
    assert r.status_code in (302, 403)
    assert _con(s).execute("SELECT COUNT(*) c FROM pt_avisos").fetchone()["c"] == 0


def test_a_tela_mostra_o_RASTRO_das_tentativas(s):
    """O que justifica o edital não é "não entregue" — é o rastro.

    Guardar as tentativas sem mostrá-las não serviria de nada: quem lê a
    ficha é quem tem de saber que se tentou duas vezes.
    """
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="11", quando="2026-08-20",
              observacao="fui de manhã")
    html = registrar(s, aid, entregue="0", motivo="12", quando="2026-08-22",
                     observacao="voltei à tarde").get_data(as_text=True)

    assert "1ª — 2026-08-20" in html and "Ausente" in html
    assert "2ª — 2026-08-22" in html and "Fechado" in html
    assert "fui de manhã" in html and "voltei à tarde" in html

    # E a ficha do título conta a mesma história.
    ficha = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    assert "1ª — 2026-08-20" in ficha and "2ª — 2026-08-22" in ficha


def test_a_tentativa_anterior_nao_some_quando_a_segunda_da_certo(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="11", quando="2026-08-20")
    registrar(s, aid, entregue="1", quando="2026-08-22", recebido_por="MARIA")

    con = _con(s)
    assert con.execute("SELECT COUNT(*) c FROM pt_tentativas").fetchone()["c"] == 2
    ficha = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    assert "Ausente" in ficha and "entregue" in ficha


# ------------------------- apontados sem aviso e apontados antigos (LH06)


def _painel(html: str, titulo: str) -> str:
    """O pedaço da tela de um painel só, do título até o fim da seção — ou do quadro
    recolhido, no layout novo, onde o título mora no <summary>."""
    cabecas = [titulo, titulo.replace("<span>", "<summary>").replace("</span>", " <small>")]
    comeco = next((html.index(c) for c in cabecas if c in html), None)
    if comeco is None:
        raise ValueError(f"painel não achado: {titulo}")
    fins = [i for i in (html.find("</section>", comeco), html.find("</details>", comeco)) if i >= 0]
    return html[comeco:min(fins)]


def test_o_apontado_sem_aviso_aparece_na_tela_e_o_aviso_sai_dali(s):
    """21/10/2026: o título apontado sem aviso só aparecia na própria ficha, e
    os que vieram do E-Ofício sumiam da vista. O botão do painel é o mesmo da
    ficha — e, emitido o aviso, o título sai do painel."""
    tid = titulo_apontado(s)
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    painel = _painel(html, "Apontados sem aviso — a intimar")
    assert f'href="/protesto/{tid}"' in painel
    assert "JOSÉ DA SILVA" in painel
    assert f'action="/protesto/{tid}/aviso"' in painel

    r = s["c"].post(f"/protesto/{tid}/aviso",
                    data={"csrf_token": _token(html)}, follow_redirects=True)
    assert "emitido" in r.get_data(as_text=True)
    depois = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Todo título apontado tem aviso." in _painel(
        depois, "Apontados sem aviso — a intimar")


def test_o_apontado_antigo_vai_para_decidir_e_sai_dos_que_esperam(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    con = _con(s)
    with con:
        con.execute("UPDATE pt_atos SET data_ato='2021-05-05T10:00:00' "
                    "WHERE titulo_id=? AND tipo='APONTAMENTO'", (tid,))
    con.close()
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    antigos = _painel(html, "Apontados antigos — decidir")
    assert "Apontados há mais de 180 dias" in antigos
    assert f'href="/protesto/{tid}"' in antigos and "2021-05-05" in antigos
    assert "Nenhum aviso esperando." in _painel(
        html, "<span>Saíram e esperam desfecho</span>")
    assert "Todo título apontado tem aviso." in _painel(
        html, "Apontados sem aviso — a intimar")


def test_sem_apontado_antigo_o_painel_de_decidir_nem_aparece(s):
    titulo_apontado(s)
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Apontados antigos — decidir" not in html
