"""Os avisos emitidos e impressos juntos, e o aviso em dobro — 01/12/2026.

Dado fictício em tudo: o documento é o de exemplo dos manuais, e os endereços
são de Cidade Exemplo.
"""
from __future__ import annotations

import io
import json
import re
import sqlite3
import zipfile

import pytest

import protesto as PT
import protesto_aviso as AV
import protesto_emissao_lote as LOTE
from bd_nativo import banco
from test_protesto_aviso_web import _con, _sessao, _token, s  # noqa: F401

SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
ENDERECO = {"endereco": "RUA GRANDE, 10", "bairro": "CENTRO", "cep": "65000000",
            "cidade": "Cidade Exemplo", "uf": "MA"}
TELA = "/protesto/avisos/emitir"


def _db(s):
    from database import Database
    return Database(s["banco"])


def _titulo(s, n: int, **endereco) -> int:
    db = _db(s)
    agora = db.now()
    with db.transaction() as con:
        con.row_factory = sqlite3.Row
        tid = PT.cadastrar_titulo(con, {
            "apresentante_codigo": "001", "apresentante_nome": "BANCO EXEMPLO",
            "especie": "DMI", "numero_titulo": f"88{n}/1",
            "nosso_numero": f"NN88{n}", "data_emissao": "2026-01-05",
            "data_vencimento": "2026-02-05", "valor": "100.00",
            "saldo": "110.00", "praca_protesto": "CIDADE EXEMPLO",
            "cedente": {"nome": "LOJA EXEMPLO LTDA",
                        "documento": "00000043000177"},
            "devedores": [{"nome": f"DEVEDOR EXEMPLO {n}", "CPF": "00000000191",
                           "enderecos": [{**ENDERECO, **endereco}]}],
        }, origem="CRA", origem_chave=f"lote88:{n}", agora=agora)
        PT.lancar_apontamento(con, tid, sv=SV, agora=agora,
                              data_extenso="primeiro de dezembro")
    return tid


@pytest.fixture()
def casa(s):  # noqa: F811
    _db(s).set_settings({"serventia_horario": "das 08h às 14h"})
    return s


def _tela(s, consulta: str = "") -> str:
    return s["c"].get(TELA + consulta).get_data(as_text=True)


def _emitir(s, *ids, **extra) -> str:
    dados = {"csrf_token": _token(s["c"].get("/protesto/avisos").get_data(as_text=True)),
             "titulo_id": [str(x) for x in ids], **extra}
    return s["c"].post(TELA, data=dados, follow_redirects=True).get_data(as_text=True)


def _avisos(s, tid=None) -> list:
    con = _con(s)
    if tid is None:
        return con.execute("SELECT * FROM pt_avisos ORDER BY id").fetchall()
    return con.execute("SELECT * FROM pt_avisos WHERE titulo_id=? ORDER BY id",
                       (tid,)).fetchall()


def _auditoria(s, acao: str) -> dict:
    return {r["entity_id"]: json.loads(r["details"] or "{}") for r in _con(s).execute(
        "SELECT * FROM audit_logs WHERE action=? ORDER BY id", (acao,)).fetchall()}


def _caixa(html: str, tid: int) -> str | None:
    achado = re.search(rf'<input type="checkbox" name="titulo_id" value="{tid}"[^>]*>', html)
    return achado.group(0) if achado else None


def _nao_entregue(s, aviso_id: int) -> None:
    db = _db(s)
    with db.transaction() as con:
        AV.registrar_entrega(con, aviso_id, entregue=False, motivo=11, agora=db.now())


def _imprimir(s, *ids, formato="odt"):
    consulta = "&".join(f"aviso_id={i}" for i in ids)
    return s["c"].get(f"/protesto/avisos/imprimir?{consulta}&formato={formato}")


# --------------------------------------------------------- o endereço completo


@pytest.mark.parametrize("troca, falta", [
    ({}, []),
    ({"bairro": ""}, []),                       # o bairro não é exigido
    ({"endereco": "POVOADO EXEMPLO, S/N"}, []),
    ({"endereco": "POVOADO EXEMPLO S/Nº"}, []),
    ({"endereco": "POVOADO EXEMPLO SEM NÚMERO"}, []),
    ({"endereco": "AVENIDA DOS SANTOS NOVOS"}, ["número (ou «S/N»)"]),
    ({"endereco": " "}, ["logradouro"]),
    ({"cidade": None}, ["cidade"]),
    ({"uf": ""}, ["UF"]),
    ({"cep": "6500000"}, ["CEP"]),
    ({"cep": "00000-000"}, ["CEP"]),
])
def test_o_que_falta_no_endereco(troca, falta):
    assert LOTE.faltas_do_endereco({**ENDERECO, **troca}) == falta


# ------------------------------------------------------------------- a emissão


def test_a_tela_lista_com_devedor_e_endereco_e_so_marca_o_completo(casa):
    bom = _titulo(casa, 1)
    ruim = _titulo(casa, 2, endereco="RUA SEM NUMERACAO", cep="")
    html = _tela(casa)
    assert "DEVEDOR EXEMPLO 1" in html and "RUA GRANDE, 10" in html
    assert "checked" in _caixa(html, bom)
    assert _caixa(html, ruim) is None
    assert "Falta número (ou «S/N»), CEP." in html
    assert f'href="/protesto/{ruim}"' in html


def test_emite_os_marcados_com_uma_auditoria_por_aviso(casa):
    a, b, c = (_titulo(casa, n) for n in (1, 2, 3))
    html = _emitir(casa, a, b)
    assert "2 aviso(s) emitido(s)" in html
    assert [x["titulo_id"] for x in _avisos(casa)] == [a, b]
    assert [x["numero"] for x in _avisos(casa)] == [1, 2]
    trilha = _auditoria(casa, "PROTESTO_AVISO")
    assert set(trilha) == {x["id"] for x in _avisos(casa)}
    assert all(d["em_lote"] for d in trilha.values())
    # o que não foi marcado continua à vista, e o emitido saiu da lista
    assert _caixa(html, c) and _caixa(html, a) is None
    # nenhum ato e nenhum selo: o aviso é o papel, e não a intimação
    assert _con(casa).execute("SELECT COUNT(*) FROM pt_atos WHERE tipo<>'APONTAMENTO'"
                              ).fetchone()[0] == 0


def test_a_falha_no_meio_nao_derruba_os_outros_e_nao_deixa_meio_aviso(casa, monkeypatch):
    a, b, c = (_titulo(casa, n) for n in (1, 2, 3))
    de_verdade = AV.emitir

    def com_defeito(con, titulo_id, **kw):
        r = de_verdade(con, titulo_id, **kw)      # gravou...
        if titulo_id == b:
            raise RuntimeError("segredo do banco")  # ...e caiu antes do commit
        return r

    monkeypatch.setattr(AV, "emitir", com_defeito)
    html = _emitir(casa, a, b, c)
    assert "2 aviso(s) emitido(s)" in html
    assert "NÃO emitido" in html and "título 882/1" in html
    assert "segredo do banco" not in html
    assert [x["titulo_id"] for x in _avisos(casa)] == [a, c]
    assert [x["numero"] for x in _avisos(casa)] == [1, 2]     # sem buraco
    assert len(_auditoria(casa, "PROTESTO_AVISO")) == 2


def test_o_endereco_incompleto_e_recusado_na_rota_tambem(casa):
    bom, ruim = _titulo(casa, 1), _titulo(casa, 2, cep="")
    html = _emitir(casa, ruim, bom)
    assert "Endereço incompleto: falta CEP" in html
    assert _avisos(casa, ruim) == [] and len(_avisos(casa, bom)) == 1


def test_o_titulo_com_aviso_em_aberto_nao_entra_no_lote(casa):
    tid = _titulo(casa, 1)
    _emitir(casa, tid)
    assert _caixa(_tela(casa), tid) is None
    html = _emitir(casa, tid)                # o segundo clique no mesmo lote
    assert "já tem aviso (1/" in html
    assert len(_avisos(casa, tid)) == 1


def test_o_lote_nao_faz_a_segunda_tentativa(casa):
    tid = _titulo(casa, 1)
    _emitir(casa, tid)
    _nao_entregue(casa, _avisos(casa, tid)[0]["id"])
    assert "o lote não emite o segundo" in _emitir(casa, tid)
    assert len(_avisos(casa, tid)) == 1


def test_o_apontado_antigo_e_o_intimado_nao_entram(casa):
    antigo, intimado = _titulo(casa, 1), _titulo(casa, 2)
    con = _con(casa)
    with con:
        con.execute("UPDATE pt_atos SET data_ato='2021-05-05' WHERE titulo_id=?",
                    (antigo,))
        con.execute("UPDATE pt_titulos SET situacao='INTIMADO' WHERE id=?",
                    (intimado,))
    con.close()
    html = _emitir(casa, antigo, intimado, 999999)
    assert "apontado há mais de 180 dias" in html
    assert "O título está INTIMADO" in html
    assert "O título não foi encontrado" in html
    assert _avisos(casa) == []


def test_o_aviso_que_nao_se_imprime_nao_se_emite_em_lote(s):  # noqa: F811
    tid = _titulo(s, 1)                      # a casa está sem o horário
    html = _emitir(s, tid)
    assert "horário de funcionamento" in html
    assert _avisos(s) == []


def test_sem_marcar_e_acima_do_teto_nada_se_emite(casa, monkeypatch):
    a, b = _titulo(casa, 1), _titulo(casa, 2)
    assert "Nenhum título foi marcado" in _emitir(casa)
    monkeypatch.setattr(LOTE, "LIMITE", 1)
    assert "Nada foi emitido" in _emitir(casa, a, b)
    assert _avisos(casa) == []


def test_o_auditor_nao_emite_nem_imprime_em_lote(cg_casa):
    s2 = _sessao(cg_casa, "AUDITOR")
    assert s2["c"].get(TELA).status_code == 403
    assert s2["c"].get("/protesto/avisos/imprimir?aviso_id=1").status_code == 403
    assert TELA not in s2["c"].get("/protesto/avisos").get_data(as_text=True)


def test_a_tela_dos_avisos_leva_ao_lote(casa):
    _titulo(casa, 1)
    assert f'href="{TELA}"' in casa["c"].get("/protesto/avisos").get_data(as_text=True)


# ------------------------------------- o que pede decisão não entra no lote


def _sustar(s, tid: int, revogar: bool = False) -> None:
    db = _db(s)
    with db.transaction() as con:
        if revogar:
            PT.lancar_revogacao_sustacao(con, tid, agora=db.now())
        else:
            PT.lancar_sustacao(con, tid, juizo="JUÍZO EXEMPLO",
                               processo="0000000-00.2026.8.00.0000", agora=db.now())


def _pedido_da_cra(s, tid: int, tipo: str = "DP", estado: str = "PENDENTE") -> None:
    db = _db(s)
    with db.transaction() as con:
        bd = banco(con)
        c = bd.escrever(
            """INSERT INTO pt_cra_consultas(tipo, operacao, pedida_em, resultado)
               VALUES (%s, 'Exemplo', %s, 'RECEBIDO') RETURNING id""",
            (tipo, db.now()))[0]["id"]
        bd.escrever(
            """INSERT INTO pt_cra_pedidos(consulta_id, tipo, chave, titulo_id,
                   estado, recebido_em) VALUES (%s,%s,%s,%s,%s,%s)""",
            (c, tipo, f"{tipo}:{tid}:{estado}", tid, estado, db.now()))


def _preso(s, tid: int, frase: str) -> None:
    """Sem caixa, com o motivo e a ficha à vista — e a rota recusa de novo."""
    html = _tela(s)
    assert _caixa(html, tid) is None
    assert "data-impedimento" in html and frase in html
    assert f'href="/protesto/{tid}"' in html
    html = _emitir(s, tid)
    assert "NÃO emitido" in html and frase in html and "aviso(s) emitido" not in html
    assert _avisos(s, tid) == []
    assert _auditoria(s, "PROTESTO_AVISO") == {}


def test_o_sustado_nao_entra_e_o_de_sustacao_revogada_entra(casa):
    tid = _titulo(casa, 1)
    _sustar(casa, tid)
    _preso(casa, tid, "protesto sustado por ordem judicial (JUÍZO EXEMPLO)")
    _sustar(casa, tid, revogar=True)
    assert "checked" in _caixa(_tela(casa), tid)
    assert "1 aviso(s) emitido(s)" in _emitir(casa, tid)


@pytest.mark.parametrize("tipo, estado, frase", [
    ("DP", "PENDENTE", "pedido da CRA em aberto: desistência"),
    ("CP", "PENDENTE", "pedido da CRA em aberto: cancelamento"),
    ("AC", "AGUARDANDO_DEVEDOR", "pedido da CRA em aberto: autorização de cancelamento"),
])
def test_o_pedido_aberto_da_cra_nao_entra(casa, tipo, estado, frase):
    tid = _titulo(casa, 1)
    _pedido_da_cra(casa, tid, tipo, estado)
    _preso(casa, tid, frase)


def test_o_pedido_ja_tratado_nao_prende(casa):
    tid = _titulo(casa, 1)
    _pedido_da_cra(casa, tid, estado="TRATADO")
    assert "checked" in _caixa(_tela(casa), tid)
    assert "1 aviso(s) emitido(s)" in _emitir(casa, tid)


def test_o_pago_por_liquidacao_na_cenprot_nao_entra(casa, monkeypatch):
    import cenprot_conferencia as CCONF
    tid = _titulo(casa, 1)
    monkeypatch.setattr(CCONF, "pagos_por_liquidacao", lambda con: {tid: "pago"})
    _preso(casa, tid, "a CENPROT dá o título por pago por liquidação")


def test_o_sustado_no_meio_nao_derruba_os_outros_e_a_tela_abre_no_alto(casa):
    a, b = _titulo(casa, 1), _titulo(casa, 2)
    _sustar(casa, a)
    dados = {"csrf_token": _token(_tela(casa)), "titulo_id": [str(a), str(b)]}
    r = casa["c"].post(TELA, data=dados)
    # com falha, sem a âncora: o «NÃO emitido» fica à vista
    assert "#" not in r.headers["Location"]
    assert [x["titulo_id"] for x in _avisos(casa)] == [b]
    c = _titulo(casa, 3)
    dados = {"csrf_token": _token(_tela(casa)), "titulo_id": [str(c)]}
    assert casa["c"].post(TELA, data=dados).headers["Location"].endswith("#imprimir")


def test_dois_lotes_ao_mesmo_tempo_dao_um_aviso_so(casa):
    import threading
    tid = _titulo(casa, 1)
    db = _db(casa)
    juntos, feitos, recusas = threading.Barrier(2), [], []

    def emite():
        juntos.wait(timeout=10)
        try:
            with db.transaction() as con:
                feitos.append(LOTE.emitir_um(con, tid, hoje=db.now()[:10],
                                             agora=db.now(), sv=SV))
        except AV.AvisoError as erro:
            recusas.append(str(erro))

    fios = [threading.Thread(target=emite) for _ in range(2)]
    for f in fios:
        f.start()
    for f in fios:
        f.join(timeout=60)
    assert len(feitos) == 1 and len(recusas) == 1 and "já tem aviso" in recusas[0]
    assert len(_avisos(casa, tid)) == 1


# ------------------------------------------------------------------- a cobrança


def _ligar_a_cobranca(s):
    import protesto_boleto as BOL
    import protesto_integracoes as INTEG
    db = _db(s)
    with db.transaction() as con:
        INTEG.gravar_configuracao(con, INTEG.BOLETO, modo="HOMOLOGACAO", provedor="FALSO")
    db.set_settings({BOL.CHAVE_DO_AVISO: BOL.LIGADA_NO_AVISO})


def test_com_a_cobranca_ligada_o_lote_nao_emite_sem_que_se_diga(casa, monkeypatch):
    import protesto_boleto as BOL
    monkeypatch.setattr(BOL, "emitir_com_o_aviso",
                        lambda *a, **k: pytest.fail("o lote criou cobrança"))
    tid = _titulo(casa, 1)
    assert "data-cobranca-do-lote" not in _tela(casa)
    _ligar_a_cobranca(casa)
    assert "data-cobranca-do-lote" in _tela(casa)
    assert "Nada foi emitido" in _emitir(casa, tid)
    assert _avisos(casa) == []

    # mesmo com emolumentos no formulário, o lote não cria cobrança
    html = _emitir(casa, tid, sem_cobranca="1", emolumentos_cobranca="10,00")
    assert "saíram SEM a cobrança" in html and "SEM a cobrança —" in html
    aviso = _avisos(casa, tid)[0]
    assert _con(casa).execute("SELECT COUNT(*) FROM pt_boletos").fetchone()[0] == 0
    assert _auditoria(casa, "PROTESTO_AVISO")[aviso["id"]]["sem_cobranca"] is True


# ------------------------------------------------------------------ a impressão


def test_um_arquivo_so_com_o_qr_de_cada_um_e_auditoria_por_aviso(casa):
    import protesto_intimacoes_lote as VOLTA
    ids = [_titulo(casa, n) for n in (1, 2, 3)]
    _emitir(casa, *ids)
    avisos = _avisos(casa)
    r = _imprimir(casa, *[a["id"] for a in reversed(avisos)])
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.data))
    conteudo = z.read("content.xml").decode()
    assert conteudo.count('text:style-name="P-quebra-aviso"') == 2   # entre três
    assert conteudo.count("DESTAQUE AQUI") == 3
    # na ordem do número, e cada um com o SEU QR
    assert (conteudo.index("DEVEDOR EXEMPLO 1") < conteudo.index("DEVEDOR EXEMPLO 2")
            < conteudo.index("DEVEDOR EXEMPLO 3"))
    for a in avisos:
        nome = f"Pictures/qr-do-papel-{a['id']}.png"
        assert conteudo.count(nome) == 1
        tit = _con(casa).execute("SELECT protocolo FROM pt_titulos WHERE id=?",
                                 (a["titulo_id"],)).fetchone()
        assert z.read(nome) == VOLTA.png_do_qr(VOLTA.conteudo_do_qr(a, tit["protocolo"]))
    trilha = _auditoria(casa, "PROTESTO_AVISO_ODT")
    assert set(trilha) == {a["id"] for a in avisos}
    assert all(d["avisos_no_arquivo"] == 3 for d in trilha.values())


def test_o_papel_do_lote_e_o_mesmo_da_ficha(casa):
    _emitir(casa, _titulo(casa, 1))
    aid = _avisos(casa)[0]["id"]

    def corpo(r):
        x = zipfile.ZipFile(io.BytesIO(r.data)).read("content.xml").decode()
        return x[x.index("<office:text>"):].replace(f"qr-do-papel-{aid}", "qr-do-papel")

    assert corpo(_imprimir(casa, aid)) == corpo(
        casa["c"].get(f"/protesto/avisos/{aid}.odt?formato=odt"))


def test_a_tela_mostra_o_que_ficou_sem_registro_de_impressao(casa):
    a, b = _titulo(casa, 1), _titulo(casa, 2)
    _emitir(casa, a, b)
    um, dois = _avisos(casa)
    _imprimir(casa, um["id"])
    html = _tela(casa)
    agora, _, impressos = html.partition("data-ja-impressos")
    assert f'name="aviso_id" value="{dois["id"]}"' in agora
    assert f'name="aviso_id" value="{um["id"]}"' not in agora
    # o impresso não some (o formulário é o mesmo de antes): fica recolhido, sem marca
    assert f'name="aviso_id" value="{um["id"]}"' in impressos
    assert re.search(rf'value="{um["id"]}"\s+style="width:auto"\s+aria-label', impressos)
    # pedido de novo (o papel enganchou), ele volta, dizendo que já saiu
    html = _tela(casa, f"?aviso_id={um['id']}")
    assert f'name="aviso_id" value="{um["id"]}"' in html and "impresso em" in html


def test_o_odt_aberto_na_ficha_nao_tira_o_formulario_da_tela(casa):
    """Achado da varredura das molduras (01/12/2026): o .odt da ficha grava a impressão, e a tela
    perdia o formulário inteiro quando todos os avisos em aberto já tinham saído."""
    a = _titulo(casa, 1)
    _emitir(casa, a)
    (um,) = _avisos(casa)
    assert casa["c"].get(f"/protesto/avisos/{um['id']}.odt?formato=odt").status_code == 200
    html = _tela(casa)
    assert 'action="/protesto/avisos/imprimir"' in html
    assert "Nenhum aviso em aberto sem impressão registrada" in html
    assert f'name="aviso_id" value="{um["id"]}"' in html.partition("data-ja-impressos")[2]


def test_um_aviso_que_nao_se_monta_segura_o_arquivo_e_nada_fica_por_impresso(casa):
    a, b = _titulo(casa, 1), _titulo(casa, 2)
    _emitir(casa, a, b)
    um, dois = _avisos(casa)
    con = _con(casa)
    with con:
        con.execute("UPDATE pt_avisos SET situacao='CANCELADO' WHERE id=?", (dois["id"],))
    con.close()
    consulta = f"?aviso_id={um['id']}&aviso_id={dois['id']}&aviso_id=999999"
    html = casa["c"].get("/protesto/avisos/imprimir" + consulta,
                         follow_redirects=True).get_data(as_text=True)
    assert "está cancelado" in html and "Aviso 999999 não encontrado" in html
    assert "Nada foi impresso" in html
    assert _auditoria(casa, "PROTESTO_AVISO_ODT") == {}


def test_a_impressao_tem_teto_e_nao_repete_o_aviso(casa, monkeypatch):
    a, b = _titulo(casa, 1), _titulo(casa, 2)
    _emitir(casa, a, b)
    um, dois = _avisos(casa)
    r = _imprimir(casa, um["id"], um["id"])
    conteudo = zipfile.ZipFile(io.BytesIO(r.data)).read("content.xml").decode()
    assert conteudo.count("DESTAQUE AQUI") == 1
    assert _con(casa).execute("SELECT COUNT(*) FROM audit_logs WHERE "
                              "action='PROTESTO_AVISO_ODT'").fetchone()[0] == 1
    monkeypatch.setattr(LOTE, "LIMITE", 1)
    assert _imprimir(casa, um["id"], dois["id"]).status_code == 302
    assert dois["id"] not in _auditoria(casa, "PROTESTO_AVISO_ODT")


def test_a_lista_de_imprimir_diz_o_que_houve_com_o_titulo(casa):
    a, b, c = (_titulo(casa, n) for n in (1, 2, 3))
    _emitir(casa, a, b, c)
    pago, sustado, cancelado = _avisos(casa)
    con = _con(casa)
    with con:
        con.execute("UPDATE pt_titulos SET situacao='PAGO' WHERE id=?", (a,))
        con.execute("UPDATE pt_avisos SET situacao='CANCELADO' WHERE id=?",
                    (cancelado["id"],))
    con.close()
    _sustar(casa, b)
    html = _tela(casa, f"?aviso_id={cancelado['id']}")
    assert "título PAGO" in html and "protesto sustado por ordem judicial" in html
    assert f'name="aviso_id" value="{pago["id"]}"' in html
    assert f'name="aviso_id" value="{cancelado["id"]}"' not in html


def test_o_pdf_que_nao_sai_nao_conta_como_impresso(casa, monkeypatch):
    import impressao_pdf as PDF
    _emitir(casa, _titulo(casa, 1))
    aid = _avisos(casa)[0]["id"]

    def sem_pdf(*a, **k):
        raise PDF.PdfError("O PDF não saiu.")

    monkeypatch.setattr(PDF, "papel_para_baixar", sem_pdf)
    assert _imprimir(casa, aid, formato="pdf").status_code == 302
    assert _auditoria(casa, "PROTESTO_AVISO_ODT") == {}


# --------------------------------------------------------------- o aviso em dobro


def _pela_ficha(s, tid, **extra) -> str:
    ficha = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    return s["c"].post(f"/protesto/{tid}/aviso",
                       data={"csrf_token": _token(ficha), **extra},
                       follow_redirects=True).get_data(as_text=True)


def test_o_segundo_aviso_igual_pede_confirmacao_e_motivo(casa):
    tid = _titulo(casa, 1)
    assert "data-aviso-em-aberto" not in casa["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    _pela_ficha(casa, tid)
    assert "data-aviso-em-aberto" in casa["c"].get(f"/protesto/{tid}").get_data(as_text=True)

    motivo = "o primeiro papel se perdeu na entrega"
    assert "já tem aviso em aberto" in _pela_ficha(casa, tid)
    assert "já tem aviso em aberto" in _pela_ficha(casa, tid, motivo_segundo=motivo)
    assert "já tem aviso em aberto" in _pela_ficha(
        casa, tid, confirmo_segundo="1", motivo_segundo="porque sim 12345678901")
    assert len(_avisos(casa, tid)) == 1

    assert "emitido para" in _pela_ficha(casa, tid, confirmo_segundo="1",
                                         motivo_segundo=motivo)
    um, dois = _avisos(casa, tid)
    trilha = _auditoria(casa, "PROTESTO_AVISO")
    assert "motivo_do_segundo" not in trilha[um["id"]]
    assert trilha[dois["id"]]["motivo_do_segundo"] == motivo
    assert trilha[dois["id"]]["em_aberto_iguais"] == [f"{um['numero']}/{um['ano']}"]


def test_a_nova_tentativa_nao_pede_motivo(casa):
    tid = _titulo(casa, 1)
    _pela_ficha(casa, tid)
    _nao_entregue(casa, _avisos(casa, tid)[0]["id"])
    assert "emitido para" in _pela_ficha(casa, tid)
    assert len(_avisos(casa, tid)) == 2


def test_o_outro_endereco_nao_pede_motivo(casa):
    tid = _titulo(casa, 1)
    _pela_ficha(casa, tid)
    assert "emitido para" in _pela_ficha(casa, tid, endereco="RUA NOVA, 500")
    assert len(_avisos(casa, tid)) == 2


def test_o_outro_devedor_nao_pede_motivo(casa):
    tid = _titulo(casa, 1)
    _pela_ficha(casa, tid)
    con = _con(casa)
    with con:
        con.execute("UPDATE pt_devedores SET nome='OUTRO DEVEDOR EXEMPLO', "
                    "documento_numero='00000043000177' WHERE titulo_id=?", (tid,))
    con.close()
    assert "emitido para" in _pela_ficha(casa, tid)


@pytest.mark.parametrize("troca, igual", [
    ({}, True),
    ({"endereco": "Rua Grande - 10"}, True),   # só a grafia
    ({"cep": "", "bairro": None}, True),          # faltava; completar não muda o lugar
    ({"cep": "65.000-000"}, True),
    ({"endereco": "RUA GRANDE, 11"}, False),
    ({"bairro": "BAIRRO NOVO"}, False),
    ({"cidade": "OUTRA CIDADE EXEMPLO"}, False),
    ({"documento_numero": "00000043000177"}, False),
    ({"documento_numero": "", "nome": "déVEDOR  exemplo"}, True),
    ({"documento_numero": "", "nome": "OUTRO"}, False),
])
def test_mesmo_destino(troca, igual):
    aviso = {**ENDERECO, "devedor_nome": "DEVEDOR EXEMPLO",
             "devedor_documento": "00000000191"}
    fonte = {**ENDERECO, "nome": "DEVEDOR EXEMPLO",
             "documento_numero": "000.000.001-91", **troca}
    assert AV.mesmo_destino(aviso, fonte) is igual
