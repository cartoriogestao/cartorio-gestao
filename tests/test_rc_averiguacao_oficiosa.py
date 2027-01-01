"""A averiguação oficiosa de paternidade até o fim, pela ficha (RC014, 05 e 06/12/2026).

    Lei nº 8.560/1992, art. 2º: no registro só com a maternidade estabelecida,
    o oficial remete ao juiz a certidão integral do registro e o nome,
    profissão, identidade e residência do suposto pai.

O QUE ESTES TESTES GUARDAM (dados fictícios)
    - a via ASSINADA do termo se anexa pela ficha (`attachments`), com quem
      conferiu e quando, e com auditoria; sem o arquivo ou sem a marca da
      conferência, nada se grava;
    - antes do anexo a ficha não oferece a remessa nem o ofício;
    - a REMESSA AO JUÍZO se abre na trava do inteiro teor: uma linha
      REMESSA_JUDICIAL, uma só, com auditoria, e o juízo padrão é o Juízo
      Corregedor Permanente da comarca (decisão do titular de 06/12/2026); a
      matéria reservada ao juiz não impede, porque o destinatário é o juiz;
    - a CERTIDÃO VAI SELADA (decisão do titular de 06/12/2026): sai pela emissão
      da ficha com a linha da remessa, e a introdução diz «de ofício» no lugar
      de «a pedido de parte interessada»;
    - o OFÍCIO só sai depois da certidão selada, cita o número e o selo dela e
      tem o número da série única dos ofícios da casa; reimprimir não gasta
      número;
    - a remessa não entra pela porta do requerimento recebido;
    - registrada a remessa (PJe e data), a linha da remessa ganha o processo;
    - o termo negativo não tem ofício.
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from bd_nativo import banco  # noqa: E402
import rc_averiguacao_oficiosa as AV  # noqa: E402
import rc_paternidade as RP  # noqa: E402
import rc_requerimento_inteiro_teor as RCRIT  # noqa: E402

SENHA = "Senha#12345"
ALEGACAO = {"tipo": "ALEGACAO", "suposto_pai_nome": "PEDRO EXEMPLO",
            "suposto_pai_profissao": "lavrador",
            "suposto_pai_documento": "0000000 SSP/MA",
            "suposto_pai_residencia": "Povoado Exemplo, zona rural"}


#: O termo do livro, fictício: o balcão o grava com o assento (`rc_termo`).
TEOR_FICTICIO = (
    "<p>Aos vinte dias do mês de agosto do ano de dois mil e vinte e seis, "
    "nesta serventia, compareceu MARIA DA SILVA e declarou que no dia vinte de "
    "agosto de dois mil e vinte e seis nasceu {nome}, do sexo masculino, filho "
    "de MARIA DA SILVA. Pai: ignorado.</p>")


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _entrar(app, usuario: str):
    c = app.test_client()
    c.environ_base["REMOTE_ADDR"] = "127.0.0.1"
    c.post("/login",
           data={"username": usuario, "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return c


def _avisos(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", "", a).strip() for a in re.findall(
        r'<div class="flash[^"]*"[^>]*>(.*?)</div>', html, flags=re.DOTALL))


def _um(db, sql: str, params=()):
    with db.connect() as con:
        return banco(con).um(sql, params)


def _ler(db, sql: str, params=()):
    with db.connect() as con:
        return banco(con).ler(sql, params)


@pytest.fixture()
def casa(cg_casa):
    db = cg_casa["db"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")
    return cg_casa


def _nascimento(db, paternidade=None, nome="JOÃO EXEMPLO DA SILVA") -> int:
    """Lavra pelo caminho do balcão (`rc_assento.lavrar_assento`)."""
    from test_rc_assento import nascimento
    with db.transaction() as con:
        r = nascimento(con, nome=nome, paternidade=dict(paternidade or ALEGACAO),
                       teor=TEOR_FICTICIO.format(nome=nome))
    return int(r["assento_id"])


def _anexar_assinado(c, assento_id: int, **mais):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    dados = {"csrf_token": _token(ficha), "conferi": "1",
             "conferido_em": "2026-12-04",
             "termo_assinado": (io.BytesIO(b"%PDF-1.4 via assinada ficticia"),
                                "via-assinada.pdf"), **mais}
    return c.post(f"/rcpn/{assento_id}/paternidade/assinado", data=dados,
                  content_type="multipart/form-data", follow_redirects=True)


def _abrir_remessa(c, assento_id: int, **mais):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    return c.post(f"/rcpn/{assento_id}/paternidade/abrir-remessa",
                  data={"csrf_token": _token(ficha), **mais}, follow_redirects=True)


def _certidao_selada(db, assento_id: int, *, selo: str = "SELO-FICTICIO-0001") -> int:
    """A certidão selada que a ficha emitiria com a linha da remessa (fictícia)."""
    with db.transaction() as con:
        bd = banco(con)
        rid = bd.valor("SELECT remessa_requerimento_id FROM rc_termos_paternidade "
                       "WHERE assento_id=%s", (assento_id,))
        cid = bd.escrever(
            """INSERT INTO rc_certidoes(numero, ano, assento_id, especie, nome, teor,
                   selo, emitida_em, emitida_por)
               VALUES (41, 2026, %s, 'NASCIMENTO', 'JOÃO EXEMPLO DA SILVA',
                       'teor fictício', %s, '2026-12-06T09:00:00', 'CARLA EXEMPLO')
            RETURNING id""", (assento_id, selo))[0]["id"]
        RCRIT.vincular_certidao(con, rid, cid, agora="2026-12-06T09:00:00")
    return int(cid)


def _oficio(c, assento_id: int, **mais):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    dados = {"csrf_token": _token(ficha), "formato": "odt", **mais}
    return c.post(f"/rcpn/{assento_id}/paternidade/oficio", data=dados)


def _pronto_para_o_oficio(casa, **remessa) -> tuple:
    """Nascimento com a via assinada, a remessa aberta e a certidão selada."""
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    _abrir_remessa(c, aid, **({"oficio_juizo": "Vara Única da Comarca de Cidade Exemplo"}
                              | remessa))
    _certidao_selada(db, aid)
    return aid, c


def _texto_do_odt(dados: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        xml = z.read("content.xml").decode("utf-8")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))


# ---------------------------------------------------------- a via assinada


def test_antes_do_anexo_a_ficha_pede_a_via_e_nao_oferece_oficio_nem_remessa(casa):
    aid = _nascimento(casa["db"])
    html = _entrar(casa["app"], "carla").get(f"/rcpn/{aid}").get_data(as_text=True)
    assert 'id="form-paternidade-assinado"' in html
    assert f"/rcpn/{aid}/paternidade/assinado" in html
    assert "Via assinada anexada:" in html and "<strong>falta</strong>" in html
    assert 'id="form-paternidade-oficio"' not in html
    assert 'id="form-paternidade-abrir-remessa"' not in html
    assert "Registrar a remessa" not in html


def test_sem_arquivo_ou_sem_conferir_nada_se_grava(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    html = _anexar_assinado(c, aid, conferi="").get_data(as_text=True)
    assert "Marque que conferiu a via" in _avisos(html)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    html = c.post(f"/rcpn/{aid}/paternidade/assinado",
                  data={"csrf_token": _token(ficha), "conferi": "1"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Escolha o arquivo da via assinada" in _avisos(html)
    assert not _ler(db, "SELECT id FROM attachments WHERE entity_type=%s",
                    (RP.ANEXO,))
    assert _um(db, "SELECT assinado_anexo_id FROM rc_termos_paternidade "
                   "WHERE assento_id=%s", (aid,))["assinado_anexo_id"] is None


def test_a_via_assinada_se_anexa_com_quem_conferiu_e_auditoria(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    html = _anexar_assinado(c, aid).get_data(as_text=True)
    assert "Via assinada anexada" in _avisos(html)
    termo = _um(db, "SELECT * FROM rc_termos_paternidade WHERE assento_id=%s", (aid,))
    anexo = _um(db, "SELECT * FROM attachments WHERE id=%s", (termo["assinado_anexo_id"],))
    assert anexo["entity_type"] == RP.ANEXO == "rc_termo_paternidade"
    assert int(anexo["entity_id"]) == aid
    assert termo["assinado_conferido_por"] == "CARLA EXEMPLO"
    assert termo["assinado_conferido_em"] == "2026-12-04"
    log = _um(db, "SELECT details FROM audit_logs WHERE action=%s",
              ("RCPN_TERMO_PATERNIDADE_ASSINADO",))
    detalhes = json.loads(log["details"])
    assert detalhes["anexo_id"] == termo["assinado_anexo_id"]
    assert detalhes["conferido_por"] == "CARLA EXEMPLO"
    # A ficha mostra a via e passa a oferecer a abertura da remessa e o registro dela.
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f"/anexos/{termo['assinado_anexo_id']}" in ficha or "ver a via" in ficha
    assert 'id="form-paternidade-assinado"' not in ficha
    assert 'id="form-paternidade-abrir-remessa"' in ficha
    assert "Registrar a remessa" in ficha
    # E o anexo abre para quem abre a ficha (TELA_DO_ANEXO).
    assert "rc_termo_paternidade" in casa["app"].extensions["tela_do_anexo"]
    # Segunda via: recusada, e o arquivo não fica pendurado.
    antes = len(_ler(db, "SELECT id FROM attachments WHERE entity_type=%s", (RP.ANEXO,)))
    html = _anexar_assinado(c, aid).get_data(as_text=True)
    assert "já foi anexada" in _avisos(html)
    assert len(_ler(db, "SELECT id FROM attachments WHERE entity_type=%s",
                    (RP.ANEXO,))) == antes


def test_a_data_futura_desfaz_o_anexo(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    html = _anexar_assinado(c, aid, conferido_em="2099-01-01").get_data(as_text=True)
    assert "não pode ser futura" in _avisos(html)
    assert not _ler(db, "SELECT id FROM attachments WHERE entity_type=%s", (RP.ANEXO,))


# ------------------------------------------------- a remessa ao juízo


def test_sem_a_via_assinada_a_remessa_nao_se_abre_nem_o_oficio_sai(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    html = _abrir_remessa(c, aid).get_data(as_text=True)
    assert "anexe a via ASSINADA" in _avisos(html)
    r = _oficio(c, aid)
    assert r.status_code == 302
    html = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "anexe a via ASSINADA" in _avisos(html)
    assert not _ler(db, "SELECT id FROM rc_requerimentos_inteiro_teor "
                        "WHERE assento_id=%s", (aid,))
    assert not _ler(db, "SELECT id FROM oficios_expedidos")


def test_a_remessa_se_abre_uma_vez_com_o_juizo_corregedor_da_comarca(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert 'id="form-paternidade-abrir-remessa"' in ficha
    assert 'id="form-paternidade-oficio"' not in ficha          # falta a certidão
    html = _abrir_remessa(c, aid).get_data(as_text=True)
    assert "Remessa ao juízo aberta" in _avisos(html)
    assert "Juízo Corregedor Permanente da Comarca de" in _avisos(html)
    assert "já estava aberta" in _avisos(_abrir_remessa(c, aid).get_data(as_text=True))
    linhas = _ler(db, "SELECT * FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s", (aid,))
    assert len(linhas) == 1                                      # reaproveitada
    remessa = linhas[0]
    assert remessa["tipo"] == "REMESSA_JUDICIAL" and remessa["forma"] == "REMESSA"
    assert "Juízo Corregedor Permanente da Comarca de" in remessa["requerente_nome"]
    assert "Lei nº 8.560/1992, art. 2º" in remessa["observacao"]
    assert remessa["certidao_id"] is None
    termo = _um(db, "SELECT * FROM rc_termos_paternidade WHERE assento_id=%s", (aid,))
    assert termo["remessa_requerimento_id"] == remessa["id"]
    assert termo["oficio_juizo"].startswith("Juízo Corregedor Permanente da Comarca de")
    assert len(_ler(db, "SELECT id FROM audit_logs WHERE action=%s",
                    ("RCPN_REQUERIMENTO_IT_REMESSA",))) == 1
    # Na trava, a remessa é ordem do juízo — e a emissão a oferece e a reconhece.
    assert RCRIT.e_remessa(remessa)
    assert "remessa ao juízo" in RCRIT.ordem_judicial(remessa)
    with db.connect() as con:
        assert RCRIT.escolher_para_emitir(con, aid, remessa["id"],
                                          especie="NASCIMENTO")["id"] == remessa["id"]
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert 'id="form-paternidade-abrir-remessa"' not in ficha
    assert "Remessa de ofício ao juízo" in ficha                 # no seletor da emissão
    assert "<strong>falta</strong> — emita na aba Certidões" in ficha


def test_sem_a_certidao_selada_o_oficio_nao_sai(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    r = _oficio(c, aid)
    assert "Abra antes a remessa ao juízo" in _avisos(
        c.get(r.headers["Location"]).get_data(as_text=True))
    _abrir_remessa(c, aid)
    r = _oficio(c, aid)
    assert r.status_code == 302
    assert "certidão de inteiro teor SELADA" in _avisos(
        c.get(r.headers["Location"]).get_data(as_text=True))
    # A certidão que saiu sem selo não serve; a cancelada, também não.
    cid = _certidao_selada(db, aid, selo="")
    assert _oficio(c, aid).status_code == 302
    with db.transaction() as con:
        banco(con).escrever("UPDATE rc_certidoes SET selo='SELO-FICTICIO-0002', "
                            "cancelada_em='2026-12-06T10:00:00' WHERE id=%s", (cid,))
    assert _oficio(c, aid).status_code == 302
    assert not _ler(db, "SELECT id FROM oficios_expedidos")       # nenhum número gasto


# --------------------------------------------------------------- o ofício


def test_o_oficio_cita_a_certidao_selada_e_o_suposto_pai(casa):
    db = casa["db"]
    aid, c = _pronto_para_o_oficio(casa)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert 'id="form-paternidade-oficio"' in ficha
    assert "<strong>n.º 41/2026</strong>, selo SELO-FICTICIO-0001" in ficha
    certidoes_antes = _um(db, "SELECT count(*) AS n FROM rc_certidoes")["n"]
    r = _oficio(c, aid)
    assert r.status_code == 200, _avisos(c.get(f"/rcpn/{aid}").get_data(as_text=True))
    assert r.mimetype == "application/vnd.oasis.opendocument.text"
    texto = _texto_do_odt(r.data)
    assert f"OFÍCIO N.º 001/{date.today().year}" in texto                       # a série da casa
    assert "Vara Única da Comarca de Cidade Exemplo" in texto
    assert "Lei n.º 8.560, de 29 de dezembro de 1992, art. 2º" in texto
    assert "a fim de ser averiguada oficiosamente a procedência da alegação" in texto
    assert "de JOÃO EXEMPLO DA SILVA, nascido em" in texto      # o sexo do registrado
    assert "apenas com a maternidade estabelecida, sendo mãe MARIA DA SILVA" in texto
    assert ("o nome, a profissão, a identidade e a residência do suposto pai, indicados "
            "pela mãe no termo de alegação de paternidade lavrado em") in texto
    assert "Nome: PEDRO EXEMPLO" in texto
    assert "Profissão: lavrador" in texto
    assert "Documento de identidade: 0000000 SSP/MA" in texto
    assert "Residência: Povoado Exemplo, zona rural" in texto
    assert ("1. Certidão de inteiro teor do registro de nascimento n.º 41/2026, "
            "selo SELO-FICTICIO-0001.") in texto
    assert "conferida em 04/12/2026" in texto
    assert "Respeitosamente," in texto
    assert "{" not in texto and "&lt;" not in texto              # nenhum claro sobrou
    assert "DOCUMENTO DE REMESSA" not in texto                   # a certidão vai selada
    # O OFÍCIO NÃO EMITE NADA: a certidão é a que a ficha emitiu.
    assert _um(db, "SELECT count(*) AS n FROM rc_certidoes")["n"] == certidoes_antes
    # o número fica na série e no termo, com o hash
    termo = _um(db, "SELECT * FROM rc_termos_paternidade WHERE assento_id=%s", (aid,))
    assert termo["oficio_numero"] == f"001/{date.today().year}"
    assert termo["oficio_gerado_por"] == "CARLA EXEMPLO"
    assert len(termo["oficio_hash"]) == 64
    serie = _ler(db, "SELECT * FROM oficios_expedidos")
    assert len(serie) == 1
    assert serie[0]["origem"] == "rc_termos_paternidade"
    assert int(serie[0]["origem_id"]) == int(termo["id"])
    assert serie[0]["destinatario"] == "Vara Única da Comarca de Cidade Exemplo"
    assert serie[0]["hash"] == termo["oficio_hash"]
    log = json.loads(_um(db, "SELECT details FROM audit_logs WHERE action=%s",
                         ("RCPN_AVERIGUACAO_OFICIO_GERADO",))["details"])
    assert log["hash"] == termo["oficio_hash"] and log["numero"] == f"001/{date.today().year}"
    assert log["certidao_selo"] == "SELO-FICTICIO-0001"
    assert log["remessa_requerimento_id"] == termo["remessa_requerimento_id"]


def test_reimprimir_o_oficio_nao_gasta_numero(casa):
    db = casa["db"]
    aid, c = _pronto_para_o_oficio(casa)
    assert _oficio(c, aid).status_code == 200
    r = _oficio(c, aid)
    assert r.status_code == 200
    assert f"OFÍCIO N.º 001/{date.today().year}" in _texto_do_odt(r.data)
    assert len(_ler(db, "SELECT id FROM oficios_expedidos")) == 1
    logs = [json.loads(x["details"]) for x in _ler(
        db, "SELECT details FROM audit_logs WHERE action=%s ORDER BY id",
        ("RCPN_AVERIGUACAO_OFICIO_GERADO",))]
    assert [x["numero_novo"] for x in logs] == [True, False]
    # Outro termo, outro número, na mesma série.
    outro = _nascimento(db, nome="ANA EXEMPLO DA SILVA")
    _anexar_assinado(c, outro)
    _abrir_remessa(c, outro)
    with db.transaction() as con:
        bd = banco(con)
        rid = bd.valor("SELECT remessa_requerimento_id FROM rc_termos_paternidade "
                       "WHERE assento_id=%s", (outro,))
        cid = bd.escrever(
            """INSERT INTO rc_certidoes(numero, ano, assento_id, especie, nome, teor,
                   selo, emitida_em) VALUES (42, 2026, %s, 'NASCIMENTO',
                   'ANA EXEMPLO DA SILVA', 'teor fictício', 'SELO-FICTICIO-0003',
                   '2026-12-06T09:00:00') RETURNING id""", (outro,))[0]["id"]
        RCRIT.vincular_certidao(con, rid, cid, agora="2026-12-06T09:00:00")
    assert f"OFÍCIO N.º 002/{date.today().year}" in _texto_do_odt(_oficio(c, outro).data)


def test_a_materia_reservada_ao_juiz_nao_impede_a_remessa_ao_juiz(casa):
    db = casa["db"]
    aid = _nascimento(db)
    with db.transaction() as con:
        banco(con).escrever(
            "INSERT INTO rc_atos(assento_id, tipo, natureza, teor, data_ato, "
            "origem, criado_em) VALUES (%s,'AVERBACAO','reconhecimento_filiacao',"
            "'Averbação fictícia de reconhecimento.','2026-12-01','MANUAL',"
            "'2026-12-01T09:00:00')", (aid,))
        assert RCRIT.reservas_do_assento(con, aid)       # a trava acha a reserva
        # sem ordem do juízo, a emissão ao público continua recusada
        assert RCRIT.recusa_por_reserva(RCRIT.reservas_do_assento(con, aid),
                                        autorizacao_judicial="",
                                        pedido_da_pessoa=False)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    assert "Remessa ao juízo aberta" in _avisos(_abrir_remessa(c, aid).get_data(as_text=True))
    log = json.loads(_um(db, "SELECT details FROM audit_logs WHERE action=%s",
                         ("RCPN_REQUERIMENTO_IT_REMESSA",))["details"])
    assert log["reservas"] == ["reconhecimento_filiacao"]


def test_a_remessa_nao_entra_pela_porta_do_requerimento_recebido(casa):
    db = casa["db"]
    aid = _nascimento(db)
    with db.transaction() as con, pytest.raises(RCRIT.RequerimentoError,
                                                match="não se registra aqui"):
        RCRIT.registrar_recebimento(
            con, aid, forma="PAPEL", tipo="REMESSA_JUDICIAL",
            requerente_nome="Juízo", recebido_por="CARLA", recebido_em="2026-12-05",
            agora="2026-12-05T10:00:00", usuario="CARLA")


def test_a_remessa_registrada_poe_o_processo_na_linha_da_trava(casa):
    db = casa["db"]
    aid, c = _pronto_para_o_oficio(casa)
    _oficio(c, aid)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    html = c.post(f"/rcpn/{aid}/paternidade/remessa",
                  data={"csrf_token": _token(ficha),
                        "remessa_processo": "0800000-00.2026.8.10.0000",
                        "remessa_data": "2026-12-05"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Remessa ao juiz registrada" in _avisos(html)
    termo = _um(db, "SELECT * FROM rc_termos_paternidade WHERE assento_id=%s", (aid,))
    assert termo["remetido_em"] == "2026-12-05"
    assert termo["remessa_processo"] == "0800000-00.2026.8.10.0000"
    linha = _um(db, "SELECT processo FROM rc_requerimentos_inteiro_teor WHERE id=%s",
                (termo["remessa_requerimento_id"],))
    assert linha["processo"] == "0800000-00.2026.8.10.0000"
    assert "<strong>remetido</strong> em 2026-12-05" in html


def test_o_termo_negativo_nao_tem_oficio(casa):
    db = casa["db"]
    aid = _nascimento(db, paternidade={"tipo": "NEGATIVO"})
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert 'id="form-paternidade-oficio"' not in ficha
    assert 'id="form-paternidade-abrir-remessa"' not in ficha
    html = _abrir_remessa(c, aid).get_data(as_text=True)
    assert "Só o termo de alegação vai ao juiz" in _avisos(html)
    r = _oficio(c, aid)
    html = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "Só o termo de alegação vai ao juiz" in _avisos(html)


# --------------------------------------------------------------- o papel


def test_o_papel_preenche_todos_os_claros_e_o_que_falta_sai_como_linha():
    termo = {"registrado_nome": "JOÃO EXEMPLO", "mae_nome": "MARIA EXEMPLO",
             "criado_em": "2026-12-01T09:00:00", "suposto_pai_nome": "PEDRO EXEMPLO",
             "assinado_conferido_em": "2026-12-02"}
    valores = AV.claros(termo=termo, assento={"data_fato": "2026-11-30",
                                              "data_ato": "2026-12-01T09:00:00"},
                        lugar={"livro": "A-1", "folha": "10", "termo": "100"},
                        sv={"unit_name": "SERVENTIA EXEMPLO", "ri_cidade": "Cidade Exemplo",
                            "ri_uf": "MA"},
                        juizo="Juízo Corregedor Permanente da Comarca de Cidade Exemplo",
                        data_extenso="5 de dezembro de 2026")
    texto = AV.texto(valores)
    assert "OFÍCIO N.º " + AV.EM_BRANCO_CURTO in texto         # sem número: linha
    assert "Cidade Exemplo/MA, 5 de dezembro de 2026" in texto
    assert "(Livro A-1, folha 10, termo 100, matrícula —)" in texto
    assert AV._onde({"livro": "12", "folha": "3", "termo": "45"}) == \
        "Livro A n.º 12, folha 3, termo 45"
    assert "Profissão: " + AV.NAO_INFORMADO in texto
    assert "nascido(a) em 30/11/2026" in texto                  # sem o sexo
    assert "n.º " + AV.EM_BRANCO_CURTO + ", selo " + AV.EM_BRANCO in texto
    assert "{" not in texto
    assert AV.juizo_sugerido({"ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}) \
        == "Juízo Corregedor Permanente da Comarca de Cidade Exemplo"
    assert AV.juizo_sugerido({}) == ""
    assert AV._nascido("F") == "nascida" and AV._nascido("Masculino") == "nascido"


def test_a_introducao_do_inteiro_teor_diz_de_oficio_ou_recusa():
    frase = "de ofício, para a remessa ao juízo"
    intro = "CERTIFICO E DOU FÉ que, a pedido de parte interessada, revendo os livros"
    assert AV.trocar_quem_pede(intro, frase) == (
        "CERTIFICO E DOU FÉ que, de ofício, para a remessa ao juízo, revendo os livros")
    with pytest.raises(AV.AveriguacaoError, match="Ajuste o papel"):
        AV.trocar_quem_pede("CERTIFICO que, a requerimento, revendo", frase)
    with pytest.raises(AV.AveriguacaoError, match="está vazia"):
        AV.trocar_quem_pede(intro, "  ")


# ------------------------------------- a certidão selada sai pela ficha


@pytest.fixture()
def _o_selador_desta_bancada(cg_casa):
    from selador_de_bancada import ligar_o_selador
    with ligar_o_selador(cg_casa) as aparelho:
        yield aparelho


def test_a_certidao_da_remessa_sai_selada_e_diz_de_oficio(casa, _o_selador_desta_bancada):
    """Decisão do titular de 06/12/2026: a certidão vai selada com o ofício.

    Sai pela emissão de sempre (folha, selo), com a linha da remessa como o
    requerimento, e a introdução troca «a pedido de parte interessada» pela
    peça «de ofício». Assento do acervo, fictício, já com a 1ª via fora do caso.
    """
    from test_rc_requerimento_inteiro_teor import _assento, _folha
    db = casa["db"]
    aid = _assento(db)
    with db.transaction() as con:
        rid = RCRIT.registrar_remessa_judicial(
            con, aid, juizo="Juízo Corregedor Permanente da Comarca de Cidade Exemplo",
            agora="2026-12-06T09:00:00", usuario="CARLA EXEMPLO")
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    r = c.post(f"/rcpn/{aid}/certidao",
               data={"csrf_token": _token(ficha), "tipo_certidao": "inteiro_teor",
                     "modo_inteiro": "texto", "requerimento_id": str(rid),
                     "teor_colado": "Aos quinze dias do mês de janeiro, registro fictício.",
                     "folha_seguranca": _folha(db)}, follow_redirects=True)
    cert = _um(db, "SELECT * FROM rc_certidoes WHERE assento_id=%s", (aid,))
    assert cert, _avisos(r.get_data(as_text=True))
    assert cert["selo"]                                          # selada
    assert "de ofício, para a remessa ao juízo determinada pela Lei n.º 8.560/1992" \
        in cert["teor"]
    assert "a pedido de parte interessada" not in cert["teor"]
    assert "remessa ao juízo" in (cert["finalidade"] or "")
    linha = _um(db, "SELECT certidao_id FROM rc_requerimentos_inteiro_teor WHERE id=%s",
                (rid,))
    assert linha["certidao_id"] == cert["id"]
    with db.connect() as con:
        assert AV.certidao_selada(con, {"remessa_requerimento_id": rid})["id"] == cert["id"]


def test_o_inteiro_teor_a_pedido_continua_a_pedido(casa, _o_selador_desta_bancada):
    """Com requerimento de parte, nada muda: a troca é só da remessa de ofício."""
    from test_rc_requerimento_inteiro_teor import _assento, _folha, _receber_em_papel
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    _receber_em_papel(c, aid)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    r = c.post(f"/rcpn/{aid}/certidao",
               data={"csrf_token": _token(ficha), "tipo_certidao": "inteiro_teor",
                     "modo_inteiro": "texto",
                     "teor_colado": "Aos quinze dias do mês de janeiro, registro fictício.",
                     "folha_seguranca": _folha(db)}, follow_redirects=True)
    cert = _um(db, "SELECT * FROM rc_certidoes WHERE assento_id=%s", (aid,))
    assert cert, _avisos(r.get_data(as_text=True))
    assert "a pedido de parte interessada" in cert["teor"]
    assert "de ofício" not in cert["teor"]
