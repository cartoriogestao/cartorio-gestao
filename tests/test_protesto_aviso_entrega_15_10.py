"""A entrega do aviso, o comprovante, e o caminho Resolve → edital — 15/10/2026.

Pedido do oficial: «lugar de upload das intimações dos títulos entregues e
botão para avisar que não pode ser entregue (seja por ser fora da zona de
entrega ou por negativa em receber), possibilitando mandar para intimação pela
Resolve e, não rolando pela Resolve, por edital». A rede é simulada.
"""
from __future__ import annotations

import io
import json

import centrais_cred as CRED
from test_protesto_aviso_web import (_con, _token, aviso_id, emitir,  # noqa: F401
                                     registrar, s, titulo_apontado)

PDF = b"%PDF-1.4\n% comprovante de teste\n%%EOF\n"
CHAVE = "21999990141243301260417"


def _com_chave(s, tid: int) -> None:
    con = _con(s)
    with con:
        con.execute("UPDATE pt_titulos SET chave_cenprot=? WHERE id=?",
                    (CHAVE, tid))


def _na_resolve(s, tid: int, estado: str) -> None:
    con = _con(s)
    with con:
        con.execute(
            """INSERT INTO rs_intimacoes(titulo_id, ambiente, lote_id,
                   intimacao_id, identificador, teor, resumo, enviada_em,
                   estado, estado_em)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (tid, CRED.PRODUCAO, "L1", "I1", f"P{tid}-1", "{}", "",
             "2026-10-15T09:00:00", estado, "2026-10-15T10:00:00"))


def _nao_entregue(s, motivo="14"):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo=motivo)
    return tid, aid


def _edital(s, aid, **extra):
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    dados = {"csrf_token": _token(tela)}
    dados.update(extra)
    return s["c"].post(f"/protesto/avisos/{aid}/edital", data=dados,
                       follow_redirects=True).get_data(as_text=True)


# ------------------------------------------------------------ os dois botões


def test_a_tela_tem_os_dois_botoes_e_os_motivos_do_pedido_primeiro(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Entregue — lavrar a intimação" in html
    assert "Não pôde ser entregue" in html
    i_zona = html.index("Fora da zona de entrega")
    i_recusa = html.index("Recusou-se a receber")
    i_ausente = html.index(">Ausente<")
    assert i_zona < i_recusa < i_ausente


def test_fora_da_zona_nao_intima_e_vai_ao_proximo_passo(s):
    tid, aid = _nao_entregue(s, motivo="14")
    con = _con(s)
    assert tuple(con.execute("SELECT situacao, motivo FROM pt_avisos WHERE id=?",
                       (aid,)).fetchone()) == ("NAO_ENTREGUE", 14)
    assert con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                       (tid,)).fetchone()[0] == "APONTADO"
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Resolve, e depois edital" in html


# --------------------------------------------- o caminho Resolve → edital


def test_sem_chave_a_resolve_nao_serve_e_o_edital_sai_direto(s):
    tid, aid = _nao_entregue(s)
    html = _edital(s, aid)
    assert "intimação por edital foi lavrada" in html
    detalhe = json.loads(_con(s).execute(
        "SELECT detalhe_json FROM pt_atos WHERE titulo_id=? AND tipo="
        "'INTIMACAO'", (tid,)).fetchone()[0])
    assert "Intimação Digital: não se aplica" in detalhe["comprovante"]


def test_com_chave_e_sem_tentar_a_resolve_o_edital_pede_o_motivo(s):
    tid, aid = _nao_entregue(s, motivo="3")
    _com_chave(s, tid)
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Intimar pela Resolve" in tela
    html = _edital(s, aid)
    assert "escreva o motivo" in html
    assert _con(s).execute("SELECT COUNT(*) FROM pt_editais").fetchone()[0] == 0

    html = _edital(s, aid, justificativa="devedor sem e-mail nem telefone")
    assert "intimação por edital foi lavrada" in html
    detalhe = json.loads(_con(s).execute(
        "SELECT detalhe_json FROM pt_atos WHERE titulo_id=? AND tipo="
        "'INTIMACAO'", (tid,)).fetchone()[0])
    assert "não tentada; motivo: devedor sem e-mail" in detalhe["comprovante"]


def test_resolve_em_curso_o_edital_espera_ou_vai_com_motivo(s):
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENVIADO")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "foi enviada em 15/10/2026" in tela
    assert "Intimar pela Resolve" not in tela
    assert "escreva o motivo" in _edital(s, aid)


def test_resolve_que_nao_deu_libera_o_edital(s):
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "SEM_RESPOSTA")
    assert "intimação por edital foi lavrada" in _edital(s, aid)


def test_resolve_confirmada_lavra_a_digital_e_recusa_o_edital(s):
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "INTIMADO")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Lavrar a intimação digital" in tela
    assert "o edital não cabe" in _edital(s, aid, justificativa="x" * 20)

    html = s["c"].post(f"/protesto/avisos/{aid}/digital",
                       data={"csrf_token": _token(tela)},
                       follow_redirects=True).get_data(as_text=True)
    assert "Intimação digital lavrada" in html
    con = _con(s)
    assert con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                       (tid,)).fetchone()[0] == "INTIMADO"
    detalhe = json.loads(con.execute(
        "SELECT detalhe_json FROM pt_atos WHERE titulo_id=? AND tipo="
        "'INTIMACAO'", (tid,)).fetchone()[0])
    assert detalhe["digital"] is True and detalhe["modo"] == "PESSOAL"
    assert "921, § 6º, II" in detalhe["comprovante"]
    # o título intimado sai da lista do edital: o botão DESTE aviso some. O
    # nome do botão ainda pode aparecer na dica da lista «sem a prova da
    # intimação» (29/10/2026), que é outra coisa.
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert f"/protesto/avisos/{aid}/digital" not in tela


def test_sem_confirmacao_a_digital_nao_se_lavra(s):
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENVIADO")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    html = s["c"].post(f"/protesto/avisos/{aid}/digital",
                       data={"csrf_token": _token(tela)},
                       follow_redirects=True).get_data(as_text=True)
    assert "ainda não confirmou" in html
    assert _con(s).execute("SELECT situacao FROM pt_titulos WHERE id=?",
                           (tid,)).fetchone()[0] == "APONTADO"


# --------------------- a entrega sem leitura e o prazo do edital (27/10/2026)


def _pergunta(s, estado, *, enviada, consultada=None, historico=None) -> None:
    con = _con(s)
    with con:
        con.execute("UPDATE rs_intimacoes SET estado=?, enviada_em=?, "
                    "estado_em=?, consultado_em=?, historico=?",
                    (estado, enviada + "T09:00:00", enviada + "T10:00:00",
                     f"{consultada}T09:00:00" if consultada else None, historico))


def _caminho(s, aid, hoje):
    import protesto_aviso as AV
    con = _con(s)
    return AV.depois_da_nao_entrega(con, AV.ler(con, aid), hoje=hoje)


def test_a_espera_da_resolve_acaba_no_fim_dos_3_dias_uteis(s):
    """Regra 1 do oficial, 22/12/2026: enviada na quinta 15/10, espera-se até
    a terça 20/10; na quarta o edital está liberado, se a Resolve foi
    consultada depois do prazo."""
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENVIADO")
    _pergunta(s, "ENVIADO", enviada="2026-10-15", consultada="2026-10-20")
    c = _caminho(s, aid, "2026-10-20")
    assert (c["passo"], c["edital"]) == ("AGUARDAR", "JUSTIFICAR")
    assert c["limite"] == "2026-10-20" and "20/10/2026" in c["frase"]
    # venceu, e ninguém perguntou depois: a confirmação pode ter chegado
    c = _caminho(s, aid, "2026-10-21")
    assert (c["passo"], c["edital"]) == ("ATUALIZAR", "JUSTIFICAR")
    _pergunta(s, "ENVIADO", enviada="2026-10-15", consultada="2026-10-21")
    c = _caminho(s, aid, "2026-10-21")
    assert (c["passo"], c["edital"]) == ("EDITAL", "LIBERADO")
    assert "sem confirmação até 20/10/2026" in c["resumo"]


def test_a_data_limite_da_plataforma_vale_se_for_maior(s):
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENVIADO")
    _pergunta(s, "ENVIADO", enviada="2026-10-15", consultada="2026-10-21",
              historico='{"dataLimiteEsteira": "2026-10-22T23:59:59.000-03:00"}')
    assert _caminho(s, aid, "2026-10-21")["passo"] == "AGUARDAR"
    # e a menor não encurta a espera
    _pergunta(s, "ENVIADO", enviada="2026-10-15", consultada="2026-10-20",
              historico='{"dataLimiteEsteira": "2026-10-19T23:59:59.000-03:00"}')
    assert _caminho(s, aid, "2026-10-20")["passo"] == "AGUARDAR"


def test_entregue_sem_confirmacao_nao_lavra_e_vai_ao_edital(s):
    """Regra 3 do oficial, 22/12/2026: a entrega sem confirmação não vale como
    intimação. Substitui os «dois caminhos» de 27/10/2026."""
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENTREGUE")
    _pergunta(s, "ENTREGUE", enviada="2026-10-15", consultada="2026-10-15")
    assert _caminho(s, aid, "2026-10-16")["edital"] == "JUSTIFICAR"
    _pergunta(s, "ENTREGUE", enviada="2026-10-15", consultada="2026-10-21")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "não vale como intimação" in tela
    assert f"/protesto/avisos/{aid}/digital" not in tela
    html = s["c"].post(f"/protesto/avisos/{aid}/digital",
                       data={"csrf_token": _token(tela)},
                       follow_redirects=True).get_data(as_text=True)
    assert "ainda não confirmou" in html
    assert _con(s).execute("SELECT situacao FROM pt_titulos WHERE id=?",
                           (tid,)).fetchone()[0] == "APONTADO"
    # vencido o prazo e consultada depois, o edital sai sem pedir motivo
    assert "intimação por edital foi lavrada" in _edital(s, aid)
    detalhe = json.loads(_con(s).execute(
        "SELECT detalhe_json FROM pt_atos WHERE titulo_id=? AND tipo="
        "'INTIMACAO'", (tid,)).fetchone()[0])
    assert "sem confirmação até 20/10/2026" in detalhe["comprovante"]
    assert "ENTREGUE" in detalhe["comprovante"]


def test_ausente_pede_a_segunda_ida_antes_do_edital(s):
    """Regra 2 do oficial, 22/12/2026: «Ausente» e «Fechado» pedem outra ida,
    em outro dia. Duas no mesmo dia contam como uma."""
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="11", quando="2026-10-15")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Registrar a segunda ida" in tela and "data-segunda-ida" in tela
    assert "falta a segunda ida" in _edital(s, aid)
    registrar(s, aid, entregue="0", motivo="11", quando="2026-10-15")
    assert _caminho(s, aid, "2026-10-16")["passo"] == "SEGUNDA_IDA"
    registrar(s, aid, entregue="0", motivo="12", quando="2026-10-16")
    c = _caminho(s, aid, "2026-10-16")
    assert (c["passo"], c["edital"], c["segunda_ida"]) == ("EDITAL", "LIBERADO", False)
    assert "intimação por edital foi lavrada" in _edital(s, aid)


def test_a_segunda_ida_corre_junto_com_a_resolve(s):
    """A segunda ida não segura o envio à Resolve: o passo continua RESOLVE."""
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    registrar(s, aid, entregue="0", motivo="12", quando="2026-10-15")
    _com_chave(s, tid)
    c = _caminho(s, aid, "2026-10-15")
    assert c["passo"] == "RESOLVE" and c["segunda_ida"]
    assert "«Fechado»" in c["frase"]


def test_a_lista_diz_o_mesmo_passo_da_tela_dos_avisos(s):
    """A lista mandava «publicar o edital» com a Resolve ou a segunda ida
    ainda por fazer (22/12/2026)."""
    import protesto_lista as PL
    tid, aid = _nao_entregue(s, motivo="11")

    def texto():
        con = _con(s)
        linha = dict(con.execute("SELECT * FROM pt_titulos WHERE id=?", (tid,)).fetchone())
        return PL._passo_do_apontado(con, tid, linha, "2026-10-16")["texto"]
    assert "voltar ao endereço em outro dia" in texto()
    _com_chave(s, tid)
    assert "mandar à Intimação Digital" in texto()
    with _con(s) as con:
        con.execute("UPDATE pt_avisos SET motivo=2 WHERE id=?", (aid,))
        con.execute("UPDATE pt_titulos SET chave_cenprot='' WHERE id=?", (tid,))
    assert "publicar o edital" in texto()


def test_endereco_que_nao_existe_nao_pede_segunda_ida(s):
    tid, aid = _nao_entregue(s, motivo="2")
    c = _caminho(s, aid, "2026-10-16")
    assert c["passo"] == "EDITAL" and not c["segunda_ida"]


def test_a_consulta_grava_a_hora_mesmo_sem_mudar_o_estado(s, monkeypatch):
    import resolve_api as API
    import resolve_intimacao as RS
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENVIADO")
    monkeypatch.setattr(API, "intimacao", lambda *a, **k: {"status": "ENVIADO"})
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    s["c"].post("/protesto/resolve/atualizar", data={"csrf_token": _token(tela)})
    linha = _con(s).execute("SELECT estado_em, consultado_em FROM rs_intimacoes").fetchone()
    assert linha["estado_em"] == "2026-10-15T10:00:00" and linha["consultado_em"]
    assert _caminho(s, aid, "2026-10-21")["passo"] == "EDITAL"
    assert RS.ESTADOS_ENCERRADOS <= set(API.ESTADOS)


def test_resolve_em_curso_deixa_o_edital_a_vista(s):
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    _na_resolve(s, tid, "ENVIADO")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert '<details style="margin-top:6px" open>' in tela


def test_o_prazo_do_edital_nunca_cai_antes_do_dia_util_seguinte(s):
    """CN-MA art. 922, §§ 1º e 3º. Até 27/10/2026 o edital imprimia só o 3º
    dia útil do protocolo, já vencido no edital publicado tarde."""
    import protesto as PT
    import protesto_aviso as AV
    tid, aid = _nao_entregue(s)
    _edital(s, aid)
    con = _con(s)
    teor = con.execute("SELECT teor, publicado_em FROM pt_editais "
                       "WHERE aviso_id=?", (aid,)).fetchone()
    esperado = AV.prazo_de_pagamento(con, PT.titulo(con, tid),
                                     teor["publicado_em"])
    assert esperado >= AV.dia_util_seguinte(con, teor["publicado_em"])
    assert AV._br(esperado) in teor["teor"]


def test_o_prazo_de_pagamento_e_o_maior_dos_dois(monkeypatch):
    """Ordem do oficial em 27/10/2026: «prazo 1 dia útil depois da entrega».
    Dentro do tríduo vale o 3º dia útil do protocolo; fora dele, o dia útil
    seguinte — a mesma conta de `protesto_triduo`."""
    import protesto_aviso as AV
    monkeypatch.setattr(AV, "_feriados", lambda con: set())
    titulo = {"protocolo": "2610150001"}              # 3º dia útil: 20/10
    assert AV.prazo_de_pagamento(None, titulo, "2026-10-15") == "2026-10-20"
    assert AV.prazo_de_pagamento(None, titulo, "2026-10-20") == "2026-10-21"
    assert AV.prazo_de_pagamento(None, titulo, "2026-10-23") == "2026-10-26"
    assert AV.prazo_de_pagamento(None, titulo, "") == "2026-10-20"
    assert AV.prazo_de_pagamento(None, {"protocolo": "0"}, "2026-10-23") is None


def test_o_dia_util_seguinte_pula_fim_de_semana_e_feriado_local(s):
    import protesto_aviso as AV
    con = _con(s)
    assert AV.dia_util_seguinte(con, "2026-10-23") == "2026-10-26"  # sexta
    with con:
        con.execute("INSERT INTO settings(key, value) "
                    "VALUES ('ri_feriados_locais', '2026-10-26') "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value")
    assert AV.dia_util_seguinte(con, "2026-10-23") == "2026-10-27"


def test_o_botao_da_resolve_manda_o_titulo_do_aviso(s, monkeypatch):
    import resolve_intimacao as RS
    tid, aid = _nao_entregue(s)
    _com_chave(s, tid)
    pedidos = []

    def falso(db, ids, **k):
        pedidos.append(list(ids))
        return {"mandadas": 1, "gravadas": 1, "lote_id": "L9"}
    monkeypatch.setattr(RS, "enviar", falso)
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    html = s["c"].post(f"/protesto/avisos/{aid}/resolve",
                       data={"csrf_token": _token(tela)},
                       follow_redirects=True).get_data(as_text=True)
    assert pedidos == [[tid]]
    assert "Intimação Digital enviada" in html and "L9" in html


# ------------------------------------------------------------ o comprovante


def _entrega_com_arquivo(s, aid, nome, conteudo):
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    return s["c"].post(
        f"/protesto/avisos/{aid}/entrega",
        data={"csrf_token": _token(tela), "entregue": "1",
              "recebido_por": "JOSÉ DA SILVA",
              "comprovante": (io.BytesIO(conteudo), nome)},
        content_type="multipart/form-data",
        follow_redirects=True).get_data(as_text=True)


def test_entrega_com_comprovante_anexa_ao_aviso(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    html = _entrega_com_arquivo(s, aid, "intimacao.pdf", PDF)
    assert "O comprovante ficou anexado" in html
    anexo = _con(s).execute(
        "SELECT * FROM attachments WHERE entity_type='PT_AVISO' "
        "AND entity_id=?", (aid,)).fetchone()
    assert anexo is not None and anexo["original_name"] == "intimacao.pdf"
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert f"/arquivo/{anexo['id']}/ver" in tela


def test_comprovante_que_nao_e_pdf_desfaz_a_entrega(s):
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    html = _entrega_com_arquivo(s, aid, "falso.pdf", b"MZ isto nao e pdf")
    assert "diz ser .pdf e não é" in html
    con = _con(s)
    assert con.execute("SELECT situacao FROM pt_avisos WHERE id=?",
                       (aid,)).fetchone()[0] == "EMITIDO"
    assert con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                       (tid,)).fetchone()[0] == "APONTADO"


def test_o_comprovante_pode_vir_depois_e_nao_se_repete(s):
    """DESDE 29/10/2026 a entrega só se registra com o comprovante e com quem
    recebeu, no mesmo ato (ordem do oficial). Sem o arquivo, só com afirmação
    expressa — e aí o comprovante ainda pode vir depois, uma vez só."""
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    html = registrar(s, aid, entregue="1", recebido_por="JOSÉ DA SILVA",
                     sem_comprovante=True).get_data(as_text=True)
    assert "falta o comprovante assinado" in html
    assert _con(s).execute("SELECT situacao FROM pt_avisos WHERE id=?",
                           (aid,)).fetchone()[0] == "EMITIDO"
    registrar(s, aid, entregue="1", recebido_por="JOSÉ DA SILVA",
              sem_comprovante=True, afirmo="1",
              afirmacao="o canhoto assinado voltou molhado e será escaneado "
                        "amanhã cedo pela digitalização")
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "falta o comprovante" in tela

    def anexar():
        t = s["c"].get("/protesto/avisos").get_data(as_text=True)
        return s["c"].post(
            f"/protesto/avisos/{aid}/comprovante",
            data={"csrf_token": _token(t),
                  "comprovante": (io.BytesIO(PDF), "ar.pdf")},
            content_type="multipart/form-data",
            follow_redirects=True).get_data(as_text=True)

    assert "Comprovante anexado" in anexar()
    assert "já está anexado" in anexar()
    assert _con(s).execute(
        "SELECT COUNT(*) FROM attachments WHERE entity_type='PT_AVISO'"
    ).fetchone()[0] == 1


def test_aviso_sem_desfecho_nao_recebe_comprovante(s):
    """O comprovante é da entrega OU da tentativa (15/10/2026) — o aviso que
    nem teve desfecho registrado não recebe."""
    tid = titulo_apontado(s)
    emitir(s, tid)
    aid = aviso_id(s)
    tela = s["c"].get("/protesto/avisos").get_data(as_text=True)
    html = s["c"].post(
        f"/protesto/avisos/{aid}/comprovante",
        data={"csrf_token": _token(tela),
              "comprovante": (io.BytesIO(PDF), "ar.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True).get_data(as_text=True)
    assert "registre o desfecho do aviso primeiro" in html
