"""A averiguação oficiosa de paternidade até o fim, pela ficha (RC014, 05/12/2026).

    Lei nº 8.560/1992, art. 2º: no registro só com a maternidade estabelecida,
    o oficial remete ao juiz a certidão integral do registro e o nome,
    profissão, identidade e residência do suposto pai.

O QUE ESTES TESTES GUARDAM (dados fictícios)
    - a via ASSINADA do termo se anexa pela ficha (`attachments`), com quem
      conferiu e quando, e com auditoria; sem o arquivo ou sem a marca da
      conferência, nada se grava;
    - antes do anexo a ficha não oferece o ofício nem a remessa;
    - o OFÍCIO ao juiz sai em ODT (ou PDF) pelo papel da casa, com o suposto
      pai, a cópia do termo e a certidão integral como DOCUMENTO DE REMESSA:
      nenhuma certidão é emitida nem selada;
    - a certidão passa pela TRAVA DO INTEIRO TEOR como remessa ao juízo: uma
      linha REMESSA_JUDICIAL, uma só, com auditoria; e a matéria reservada ao
      juiz não impede, porque o destinatário é o juiz;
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


def _oficio(c, assento_id: int, **mais):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    dados = {"csrf_token": _token(ficha), "formato": "odt",
             "oficio_numero": "12/2026",
             "oficio_juizo": "Vara Única da Comarca de Cidade Exemplo", **mais}
    return c.post(f"/rcpn/{assento_id}/paternidade/oficio", data=dados)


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
    # A ficha mostra a via e passa a oferecer o ofício e a remessa.
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f"/anexos/{termo['assinado_anexo_id']}" in ficha or "ver a via" in ficha
    assert 'id="form-paternidade-assinado"' not in ficha
    assert 'id="form-paternidade-oficio"' in ficha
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


# --------------------------------------------------------------- o ofício


def test_sem_a_via_assinada_o_oficio_nao_sai(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    r = _oficio(c, aid)
    assert r.status_code == 302
    html = c.get(r.headers["Location"]).get_data(as_text=True)
    assert "anexe a via ASSINADA" in _avisos(html)
    assert not _ler(db, "SELECT id FROM rc_requerimentos_inteiro_teor "
                        "WHERE assento_id=%s", (aid,))


def test_o_oficio_leva_o_suposto_pai_o_termo_e_a_certidao_de_remessa(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    certidoes_antes = _um(db, "SELECT count(*) AS n FROM rc_certidoes")["n"]
    r = _oficio(c, aid)
    assert r.status_code == 200
    assert r.mimetype == "application/vnd.oasis.opendocument.text"
    texto = _texto_do_odt(r.data)
    # o ofício
    assert "OFÍCIO N.º 12/2026" in texto
    assert "Vara Única da Comarca de Cidade Exemplo" in texto
    assert "Lei n.º 8.560/1992, art. 2º" in texto
    assert "JOÃO EXEMPLO DA SILVA" in texto and "MARIA DA SILVA" in texto
    assert "Nome: PEDRO EXEMPLO" in texto
    assert "Profissão: lavrador" in texto
    assert "Documento de identidade: 0000000 SSP/MA" in texto
    assert "Residência: Povoado Exemplo, zona rural" in texto
    assert "conferida em 04/12/2026" in texto
    assert "{" not in texto                                 # nenhum claro sobrou
    # a cópia do termo
    assert "TERMO DE ALEGAÇÃO DE PATERNIDADE — cópia do texto gravado" in texto
    assert "declarou que o pai da criança é PEDRO EXEMPLO" in texto
    # a certidão integral, como documento de remessa
    assert "CERTIDÃO DE INTEIRO TEOR DE NASCIMENTO" in texto
    assert "DOCUMENTO DE REMESSA AO JUÍZO" in texto
    assert "Sem selo" in texto
    assert "de ofício, para a remessa ao juízo" in texto
    assert "a pedido de parte interessada" not in texto
    assert "«Aos vinte dias do mês de agosto" in texto       # o teor entre aspas
    assert "&lt;p" not in texto
    # NADA FOI EMITIDO NEM SELADO
    assert _um(db, "SELECT count(*) AS n FROM rc_certidoes")["n"] == certidoes_antes
    # o ofício gerado fica anotado no termo, com o hash
    termo = _um(db, "SELECT * FROM rc_termos_paternidade WHERE assento_id=%s", (aid,))
    assert termo["oficio_numero"] == "12/2026"
    assert termo["oficio_gerado_por"] == "CARLA EXEMPLO"
    assert len(termo["oficio_hash"]) == 64
    log = json.loads(_um(db, "SELECT details FROM audit_logs WHERE action=%s",
                         ("RCPN_AVERIGUACAO_OFICIO_GERADO",))["details"])
    assert log["hash"] == termo["oficio_hash"]
    assert log["remessa_requerimento_id"] == termo["remessa_requerimento_id"]


def test_a_certidao_passa_pela_trava_como_remessa_ao_juizo_uma_vez(casa):
    db = casa["db"]
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
    assert _oficio(c, aid).status_code == 200
    assert _oficio(c, aid, oficio_numero="13/2026").status_code == 200
    linhas = _ler(db, "SELECT * FROM rc_requerimentos_inteiro_teor "
                      "WHERE assento_id=%s", (aid,))
    assert len(linhas) == 1                                  # reaproveitada
    remessa = linhas[0]
    assert remessa["tipo"] == "REMESSA_JUDICIAL"
    assert remessa["forma"] == "REMESSA"
    assert "Vara Única da Comarca de Cidade Exemplo" in remessa["requerente_nome"]
    assert "Lei nº 8.560/1992, art. 2º" in remessa["observacao"]
    assert remessa["certidao_id"] is None                     # a prévia não consome
    termo = _um(db, "SELECT * FROM rc_termos_paternidade WHERE assento_id=%s", (aid,))
    assert termo["remessa_requerimento_id"] == remessa["id"]
    assert termo["oficio_numero"] == "13/2026"
    auditadas = _ler(db, "SELECT details FROM audit_logs WHERE action=%s",
                     ("RCPN_REQUERIMENTO_IT_REMESSA",))
    assert len(auditadas) == 1
    assert len(_ler(db, "SELECT id FROM audit_logs WHERE action=%s",
                    ("RCPN_AVERIGUACAO_OFICIO_GERADO",))) == 2
    # Na trava, a remessa é ordem do juízo — e a emissão a reconhece.
    assert RCRIT.e_remessa(remessa)
    assert "remessa ao juízo" in RCRIT.ordem_judicial(remessa)
    with db.connect() as con:
        assert RCRIT.escolher_para_emitir(con, aid, remessa["id"],
                                          especie="NASCIMENTO")["id"] == remessa["id"]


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
    assert _oficio(c, aid).status_code == 200
    log = json.loads(_um(db, "SELECT details FROM audit_logs WHERE action=%s",
                         ("RCPN_AVERIGUACAO_OFICIO_GERADO",))["details"])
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
    aid = _nascimento(db)
    c = _entrar(casa["app"], "carla")
    _anexar_assinado(c, aid)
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
                            "ri_uf": "MA"}, juizo="Comarca de Cidade Exemplo/MA",
                        data_extenso="5 de dezembro de 2026")
    texto = AV.texto(valores)
    assert "OFÍCIO N.º " + AV.EM_BRANCO_CURTO in texto         # sem número: linha
    assert "Cidade Exemplo/MA, 5 de dezembro de 2026" in texto
    assert "Livro A n.º A-1, folha 10, termo 100" in texto
    assert "Profissão: " + AV.NAO_INFORMADO in texto
    assert "nascido(a) em 30/11/2026" in texto
    assert "{" not in texto
    assert AV.juizo_sugerido({"ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}) \
        == "Comarca de Cidade Exemplo/MA"


def test_o_teor_html_do_termo_vira_texto_corrido():
    assert AV._teor_plano("<p>Aos vinte dias,</p><p>compareceu &amp; declarou</p>") \
        == "Aos vinte dias,\ncompareceu & declarou"
    assert AV._teor_plano("texto   simples\n\n de livro") == "texto simples\nde livro"
