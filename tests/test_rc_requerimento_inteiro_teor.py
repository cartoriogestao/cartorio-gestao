"""O requerimento escrito da certidão de inteiro teor do Registro Civil (RC011).

Decisão do titular, 02/12/2026: a certidão de inteiro teor do RCPN exige
requerimento escrito e motivado; o sistema entrega o requerimento pronto para
imprimir e assinar, com o que é subjetivo ou desconhecido em branco. CNN
(Prov. CNJ 149/2023), art. 117. O óbito é a exceção, como na norma (art. 118).

Os dados são os fictícios da casa (`docs/AGENTES.md`).
"""
from __future__ import annotations

import io
import json
import re
import sys
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

from bd_nativo import banco  # noqa: E402
import rc_requerimento_inteiro_teor as RCRIT  # noqa: E402

SENHA = "Senha#12345"
NOME = "MARIO EXEMPLO DOS SANTOS"
MATRICULA = "000000015519971000111270010385 01"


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


def _escrever(db, sql: str, params=()):
    with db.transaction() as con:
        return banco(con).escrever(sql, params)


def _um(db, sql: str, params=()):
    with db.connect() as con:
        return banco(con).um(sql, params)


@pytest.fixture()
def casa(cg_casa):
    db = cg_casa["db"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")
    return cg_casa


@pytest.fixture()
def _o_selador_desta_bancada(cg_casa):
    from selador_de_bancada import ligar_o_selador
    with ligar_o_selador(cg_casa) as aparelho:
        yield aparelho


def _assento(db, *, especie: str = "NASCIMENTO", teor: str | None = None) -> int:
    aid = _escrever(db, """
        INSERT INTO rc_assentos(serie, especie, numero, matricula, nome,
               data_ato, data_fato, dados_json, situacao, origem, criado_em,
               teor)
        VALUES (%s,%s,19552,%s,%s,'2020-01-20','2020-01-15',
                '{"strSexo": "Masculino"}','ATIVO','EOFICIO',
                '2026-10-19T09:00:00',%s) RETURNING id""",
                    ({"OBITO": "RC_C"}.get(especie, "RC_A"), especie,
                     MATRICULA, NOME, teor))[0]["id"]
    _escrever(db, """
        INSERT INTO rc_atos(assento_id, tipo, folha, numero_ordem, rotulo,
               data_ato, origem, criado_em)
        VALUES (%s,'REGISTRO',127,19552,'127','2020-01-20','EOFICIO',
                '2026-10-19T09:00:00')""", (aid,))
    for papel, quem, ordem in (("PAI", "PEDRO EXEMPLO DOS SANTOS", 1),
                               ("MAE", "BEATRIZ EXEMPLO DE SOUZA", 2)):
        _escrever(db, """
            INSERT INTO rc_pessoas(assento_id, papel, nome, ordem, origem,
                   criado_em)
            VALUES (%s,%s,%s,%s,'EOFICIO','2026-10-19T09:00:00')""",
                  (aid, papel, quem, ordem))
    return aid


def _averbar(db, assento_id: int, teor: str, natureza: str | None = None) -> None:
    _escrever(db, """
        INSERT INTO rc_atos(assento_id, tipo, natureza, teor, data_ato,
               origem, criado_em)
        VALUES (%s,'AVERBACAO',%s,%s,'2021-03-01','EOFICIO',
                '2026-10-19T09:00:00')""", (assento_id, natureza, teor))


def _folha(db) -> str:
    codigo = "9999999"
    rid = _escrever(db, """
        INSERT INTO pp_remessas(fornecedor, codigo_de, codigo_ate, quantas,
               recebida_em)
        VALUES ('TESTE', %s, %s, 1, '2026-10-19T00:00:00') RETURNING id""",
                    (codigo, codigo))[0]["id"]
    _escrever(db, """
        INSERT INTO pp_folhas(codigo, remessa_id, situacao, criada_em)
        VALUES (%s, %s, 'EM BRANCO', '2026-10-19T00:00:00')""", (codigo, rid))
    return codigo


def _anexo_do_termo(db, tmp_path: Path, assento_id: int) -> int:
    import rc_termo as RCT
    arquivo = tmp_path / "termo.png"
    arquivo.write_bytes(b"\x89PNG\r\n\x1a\nTERMO")
    return db.add_attachment(RCT.ANEXO_DO_TERMO, assento_id, {
        "original_name": "termo.png", "stored_name": "termo.png",
        "stored_path": str(arquivo), "sha256": "0" * 64,
        "size_bytes": arquivo.stat().st_size}, None)


def _emitir_inteiro_teor(c, assento_id: int, anexo_id: int, folha: str, **mais):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    return c.post(f"/rcpn/{assento_id}/certidao",
                  data={"csrf_token": _token(ficha),
                        "tipo_certidao": "inteiro_teor", "modo_inteiro": "repro",
                        "anexo_imagem_id": str(anexo_id),
                        "folha_seguranca": folha, **mais},
                  follow_redirects=True)


def _receber_em_papel(c, assento_id: int, **mais):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    dados = {"csrf_token": _token(ficha), "forma": "PAPEL",
             "requerente_nome": "BEATRIZ EXEMPLO DE SOUZA",
             "requerente_cpf": "00000000191",
             "recebido_por": "CARLA EXEMPLO",
             "recebido_em": "2026-12-02T10:15", **mais}
    return c.post(f"/rcpn/{assento_id}/inteiro-teor/requerimento/recebido",
                  data=dados, follow_redirects=True)


def _certidoes(db, assento_id: int) -> int:
    return _um(db, "SELECT count(*) AS n FROM rc_certidoes WHERE assento_id=%s "
               "AND cancelada_em IS NULL", (assento_id,))["n"]


# ------------------------------------------------------- o papel para assinar

SV = {"unit_name": "Serventia Extrajudicial de Exemplo", "ri_cidade": "Cidade Exemplo",
      "ri_uf": "MA"}
ASSENTO = {"especie": "NASCIMENTO", "nome": NOME, "matricula": MATRICULA,
           "data_ato": "2020-01-20"}
LUGAR = {"livro": "A-3", "folha": "127", "termo": "19552"}


def test_o_requerimento_vem_com_o_que_e_certo_e_o_resto_em_branco():
    """Serventia, assento, livro/folha/termo, matrícula e data vêm prontos;
    sem requerente digitado, nome e CPF saem como linha; motivo, vínculo,
    finalidade, endereço, telefone, data e assinatura sempre em branco."""
    texto = RCRIT.texto(RCRIT.claros(assento=ASSENTO, lugar=LUGAR, sv=SV))
    for certo in ("Serventia Extrajudicial de Exemplo, Cidade Exemplo/MA",
                  f"Assento de nascimento de {NOME}",
                  "Livro A-3, folha 127, termo 19552", f"Matrícula: {MATRICULA}",
                  "Data do registro: 20/01/2020"):
        assert certo in texto, certo
    linha = RCRIT.EM_BRANCO
    assert f"Nome completo: {linha}" in texto
    for rotulo in ("Documento de identidade", "Endereço:", "Telefone:",
                   "grau de parentesco:", "Local e data:"):
        assert re.search(re.escape(rotulo) + r"[^\n]*_{10,}", texto), rotulo
    # O motivo e a finalidade: só linhas, nada preenchido.
    motivo = texto.split("## 4. Motivo")[1].split("## 5.")[0]
    assert motivo.count("_" * 40) >= 3 and not re.search(r"[A-Za-z]{3,}", motivo.split("\n", 1)[1])
    assert "O(A) registrado(a) é falecido(a)?" in texto
    assert "Assinatura do(a) requerente" in texto
    # A declaração de responsabilidade e o fundamento.
    assert "Declaro, sob as penas da lei" in texto and "13.709/2018 (LGPD)" in texto
    assert "art. 117" in texto
    assert "{" not in texto and "}" not in texto


def test_o_requerimento_traz_nome_e_cpf_quando_o_balcao_os_digita():
    texto = RCRIT.texto(RCRIT.claros(
        assento=ASSENTO, lugar=LUGAR, sv=SV,
        requerente_nome="  beatriz exemplo de souza ", requerente_cpf="00000000191"))
    assert "Nome completo: beatriz exemplo de souza" in texto
    assert "CPF: 000.000.001-91" in texto


def test_o_que_falta_no_assento_sai_em_branco_e_nao_inventado():
    texto = RCRIT.texto(RCRIT.claros(
        assento={"especie": "OBITO", "nome": NOME}, lugar={}, sv={}))
    assert f"Livro {RCRIT.EM_BRANCO_CURTO}, folha {RCRIT.EM_BRANCO_CURTO}" in texto
    assert f"Matrícula: {RCRIT.EM_BRANCO}" in texto
    assert f"Data do registro: {RCRIT.EM_BRANCO_CURTO}" in texto
    assert "Assento de óbito de" in texto


def test_o_odt_do_requerimento_abre_e_tem_o_texto():
    texto = RCRIT.texto(RCRIT.claros(assento=ASSENTO, lugar=LUGAR, sv=SV))
    odt = RCRIT.odt(texto)
    with zipfile.ZipFile(io.BytesIO(odt)) as z:
        assert z.read("mimetype") == b"application/vnd.oasis.opendocument.text"
        conteudo = z.read("content.xml").decode("utf-8")
    assert "REQUERIMENTO DE CERTIDÃO DE INTEIRO TEOR" in conteudo
    assert NOME in conteudo and "Declaro, sob as penas da lei" in conteudo


def test_a_rota_entrega_o_requerimento_para_imprimir(casa):
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert "Requerimento escrito do inteiro teor" in ficha
    assert "CNN (Provimento CNJ 149/2023), art. 117" in ficha
    r = c.post(f"/rcpn/{aid}/inteiro-teor/requerimento",
               data={"csrf_token": _token(ficha), "formato": "odt",
                     "requerente_nome": "BEATRIZ EXEMPLO DE SOUZA"})
    assert r.status_code == 200
    assert r.mimetype == "application/vnd.oasis.opendocument.text"
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        conteudo = z.read("content.xml").decode("utf-8")
    assert "BEATRIZ EXEMPLO DE SOUZA" in conteudo and NOME in conteudo
    log = _um(db, "SELECT details FROM audit_logs WHERE action=%s ORDER BY id DESC",
              ("RCPN_REQUERIMENTO_IT_GERADO",))
    assert log and json.loads(log["details"])["com_nome"] is True


# ----------------------------------------------- a trava na emissão

def test_sem_requerimento_o_inteiro_teor_nao_sai(
        casa, tmp_path, _o_selador_desta_bancada):
    db = casa["db"]
    aid = _assento(db)
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db))
    assert _certidoes(db, aid) == 0
    assert "falta o requerimento escrito" in _avisos(r.get_data(as_text=True))
    log = _um(db, "SELECT details FROM audit_logs WHERE action=%s",
              ("RCPN_INTEIRO_TEOR_RECUSADO",))
    assert json.loads(log["details"])["por_que"] == "requerimento"


def test_com_o_requerimento_recebido_em_papel_sai_e_fica_amarrado(
        casa, tmp_path, _o_selador_desta_bancada):
    db = casa["db"]
    aid = _assento(db)
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    r = _receber_em_papel(c, aid)
    assert "registrado" in _avisos(r.get_data(as_text=True))
    req = _um(db, "SELECT * FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s",
              (aid,))
    assert req["forma"] == "PAPEL" and req["recebido_por"] == "CARLA EXEMPLO"
    assert req["recebido_em"] == "2026-12-02T10:15" and req["certidao_id"] is None
    assert req["requerente_cpf"] == "000.000.001-91"
    recebido = _um(db, "SELECT details FROM audit_logs WHERE action=%s",
                   ("RCPN_REQUERIMENTO_IT_RECEBIDO",))
    assert json.loads(recebido["details"])["recebido_por"] == "CARLA EXEMPLO"

    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db))
    assert _certidoes(db, aid) == 1, _avisos(r.get_data(as_text=True))
    req = _um(db, "SELECT * FROM rc_requerimentos_inteiro_teor WHERE id=%s",
              (req["id"],))
    cert = _um(db, "SELECT id, finalidade FROM rc_certidoes WHERE assento_id=%s",
               (aid,))
    assert req["certidao_id"] == cert["id"] and req["usado_em"]
    assert f"requerimento escrito n. {req['id']}" in cert["finalidade"]
    emitida = _um(db, "SELECT details FROM audit_logs WHERE action='RCPN_CERTIDAO' "
                  "AND entity_id=%s", (cert["id"],))
    detalhe = json.loads(emitida["details"])["requerimento"]
    assert detalhe["id"] == req["id"] and detalhe["forma"] == "PAPEL"
    assert detalhe["recebido_por"] == "CARLA EXEMPLO"

    # UM REQUERIMENTO, UMA CERTIDÃO: a segunda via de inteiro teor pede outro.
    r = _emitir_inteiro_teor(c, aid, anexo, "9999999")
    assert _certidoes(db, aid) == 1
    assert "falta o requerimento escrito" in _avisos(r.get_data(as_text=True))


def test_o_digitalizado_exige_o_arquivo_e_guarda_o_anexo(casa):
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    r = c.post(f"/rcpn/{aid}/inteiro-teor/requerimento/recebido",
               data={"csrf_token": _token(ficha), "forma": "DIGITALIZADO",
                     "requerente_nome": "BEATRIZ EXEMPLO DE SOUZA"},
               follow_redirects=True)
    assert "Anexe o requerimento assinado" in _avisos(r.get_data(as_text=True))
    assert not _um(db, "SELECT id FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s", (aid,))
    r = c.post(f"/rcpn/{aid}/inteiro-teor/requerimento/recebido",
               data={"csrf_token": _token(ficha), "forma": "DIGITALIZADO",
                     "requerente_nome": "BEATRIZ EXEMPLO DE SOUZA",
                     "requerimento_assinado": (io.BytesIO(b"%PDF-1.4 assinado"),
                                               "requerimento.pdf")},
               content_type="multipart/form-data", follow_redirects=True)
    req = _um(db, "SELECT * FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s", (aid,))
    assert req and req["forma"] == "DIGITALIZADO" and req["recebido_por"] == "CARLA EXEMPLO"
    anexo = db.get_attachment(req["anexo_id"])
    assert anexo["entity_type"] == RCRIT.ANEXO and int(anexo["entity_id"]) == aid
    # A ficha lista o recebido, com o arquivo para ver.
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f"/arquivo/{req['anexo_id']}/ver" in ficha
    assert "aguardando a emissão" in ficha


def test_requerimento_sem_nome_do_requerente_nao_se_registra(casa):
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    r = _receber_em_papel(c, aid, requerente_nome="")
    assert "nome do requerente" in _avisos(r.get_data(as_text=True))
    assert not _um(db, "SELECT id FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s", (aid,))


def test_o_resumo_nao_pede_requerimento(casa, _o_selador_desta_bancada):
    """A breve relato é livre (CNN, art. 113): a trava é só do inteiro teor."""
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    c.post(f"/rcpn/{aid}/certidao",
           data={"csrf_token": _token(ficha), "tipo_certidao": "resumo",
                 "folha_seguranca": _folha(db)}, follow_redirects=True)
    assert not _um(db, "SELECT id FROM audit_logs WHERE action=%s",
                   ("RCPN_INTEIRO_TEOR_RECUSADO",))


# ----------------------------------------- os casos que a norma reserva ao juiz

def test_a_materia_reservada_se_acha_pela_natureza_e_pelo_teor(casa):
    db = casa["db"]
    aid = _assento(db)
    with db.connect() as con:
        assert RCRIT.reservas_do_assento(con, aid) == []
    _averbar(db, aid, "Averba-se a sentença de adoção, transitada em julgado.")
    _averbar(db, aid, "Reconhecimento de paternidade.", "reconhecimento_filiacao")
    with db.connect() as con:
        achadas = {r["chave"]: r for r in RCRIT.reservas_do_assento(con, aid)}
    assert set(achadas) == {"adocao", "reconhecimento_filiacao"}
    assert achadas["reconhecimento_filiacao"]["como"] == "natureza da averbação"
    assert "Lei 8.560/1992, art. 6º, § 2º" in achadas["reconhecimento_filiacao"]["fundamento"]
    assert "art. 511-C, § 3º" in achadas["adocao"]["fundamento"]


def test_o_aviso_nao_decide_o_merito_so_pede_o_que_a_norma_pede():
    adocao = {"chave": "adocao", "rotulo": "Adoção", "fundamento": "F",
              "pessoa_pode": True, "como": "teor"}
    filiacao = {**adocao, "chave": "reconhecimento_filiacao", "pessoa_pode": False}
    recusa = RCRIT.recusa_por_reserva([adocao], autorizacao_judicial="",
                                      pedido_da_pessoa=False)
    assert "reserva este caso ao juiz" in recusa and "própria pessoa registrada" in recusa
    assert RCRIT.recusa_por_reserva([adocao], autorizacao_judicial="",
                                    pedido_da_pessoa=True) == ""
    assert RCRIT.recusa_por_reserva([adocao, filiacao], autorizacao_judicial="",
                                    pedido_da_pessoa=True)
    assert RCRIT.recusa_por_reserva(
        [adocao, filiacao], autorizacao_judicial="1ª Vara, proc. 0000000-00.2026, 01/12/2026",
        pedido_da_pessoa=False) == ""


def test_materia_reservada_nao_sai_nem_com_requerimento_sem_o_juiz(
        casa, tmp_path, _o_selador_desta_bancada):
    db = casa["db"]
    aid = _assento(db)
    _averbar(db, aid, "Averbação de alteração de prenome e gênero (identidade autopercebida).")
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    _receber_em_papel(c, aid)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert "Matéria que a norma reserva ao juiz" in ficha and "CNN, art. 519" in ficha
    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db))
    assert _certidoes(db, aid) == 0
    assert "reserva este caso ao juiz" in _avisos(r.get_data(as_text=True))
    # A própria pessoa registrada pode (CNN, art. 519): com a declaração, sai.
    r = _emitir_inteiro_teor(c, aid, anexo, "9999999", pedido_da_pessoa="1")
    assert _certidoes(db, aid) == 1, _avisos(r.get_data(as_text=True))


# ------------------------------------------------------- o óbito é a exceção

def test_so_o_obito_dispensa_o_requerimento():
    assert not RCRIT.exige_requerimento("OBITO")
    assert not RCRIT.exige_requerimento(" obito ")
    for especie in ("NASCIMENTO", "CASAMENTO", "NATIMORTO", "", None):
        assert RCRIT.exige_requerimento(especie), especie


def test_o_inteiro_teor_de_obito_sai_sem_requerimento(
        casa, tmp_path, _o_selador_desta_bancada):
    """CNN, art. 118: «Não é necessário requerimento ou autorização judicial
    para emissão de certidão de óbito em nenhuma de suas modalidades.» A casa
    segue a norma (decisão do titular, 02/12/2026)."""
    db = casa["db"]
    aid = _assento(db, especie="OBITO")
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert "Não exigido no óbito" in ficha and "art. 118" in ficha
    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db))
    assert _certidoes(db, aid) == 1, _avisos(r.get_data(as_text=True))
    assert not _um(db, "SELECT 1 AS x FROM audit_logs WHERE action=%s",
                   ("RCPN_INTEIRO_TEOR_RECUSADO",))


def test_o_obito_nao_passa_pela_materia_reservada(casa):
    """O art. 118 dispensa também a autorização judicial no óbito: a
    averbação que noutro assento pediria o juiz não trava a certidão dele."""
    db = casa["db"]
    aid = _assento(db, especie="OBITO")
    _averbar(db, aid, "Averbação de alteração de prenome e gênero (identidade autopercebida).")
    with db.connect() as con:
        assert RCRIT.reservas_do_assento(con, aid) == []
        assert RCRIT.escolher_para_emitir(con, aid, especie="OBITO") is None
    nasc = _assento(db)
    _averbar(db, nasc, "Averbação de alteração de prenome e gênero (identidade autopercebida).")
    with db.connect() as con:
        assert [r["chave"] for r in RCRIT.reservas_do_assento(con, nasc)] == ["genero"]


# ------------------------------------- a requisição judicial substitui o requerimento

JUIZO = "JUÍZO DE DIREITO DA VARA ÚNICA DA COMARCA DE EXEMPLO"
PROCESSO = "0000000-00.2026.8.10.0000"


def test_a_requisicao_judicial_sem_numero_do_processo_nao_se_registra(casa):
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    r = _receber_em_papel(c, aid, tipo_documento="REQUISICAO_JUDICIAL",
                          requerente_nome=JUIZO, requerente_cpf="")
    assert "número do processo" in _avisos(r.get_data(as_text=True))
    assert not _um(db, "SELECT 1 AS x FROM rc_requerimentos_inteiro_teor "
                   "WHERE assento_id=%s", (aid,))


def test_a_requisicao_judicial_substitui_o_requerimento(
        casa, tmp_path, _o_selador_desta_bancada):
    """Decisão do titular (02/12/2026): o ofício do juízo entra no lugar do
    requerimento assinado, com o juízo e o número do processo."""
    db = casa["db"]
    aid = _assento(db)
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    r = _receber_em_papel(c, aid, tipo_documento="REQUISICAO_JUDICIAL",
                          requerente_nome=JUIZO, processo=PROCESSO)
    assert "Requisição judicial n." in _avisos(r.get_data(as_text=True))
    req = _um(db, "SELECT * FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s",
              (aid,))
    assert req["tipo"] == "REQUISICAO_JUDICIAL" and req["processo"] == PROCESSO
    assert req["requerente_cpf"] is None, "CPF é da parte, não do juízo"
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f"requisição judicial: {JUIZO}, processo {PROCESSO}" in ficha

    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db))
    assert _certidoes(db, aid) == 1, _avisos(r.get_data(as_text=True))
    cert = _um(db, "SELECT id, finalidade FROM rc_certidoes WHERE assento_id=%s", (aid,))
    assert f"requisição judicial n. {req['id']}" in cert["finalidade"]
    assert PROCESSO in cert["finalidade"]
    emitida = _um(db, "SELECT details FROM audit_logs WHERE action='RCPN_CERTIDAO' "
                  "AND entity_id=%s", (cert["id"],))
    detalhe = json.loads(emitida["details"])["requerimento"]
    assert detalhe["tipo"] == "REQUISICAO_JUDICIAL" and detalhe["processo"] == PROCESSO


def test_a_requisicao_judicial_vale_como_a_ordem_do_juiz_na_materia_reservada(
        casa, tmp_path, _o_selador_desta_bancada):
    """«São ressalvadas autorizações ou requisições judiciais» (Lei
    8.560/1992, art. 6º, § 2º): com a requisição escolhida, a matéria que a
    norma reserva ao juiz sai sem digitar a autorização à parte — e o
    requerimento da parte, não."""
    db = casa["db"]
    aid = _assento(db)
    _averbar(db, aid, "Averbação de legitimação: o registrado foi legitimado.")
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    _receber_em_papel(c, aid)
    req_parte = _um(db, "SELECT id FROM rc_requerimentos_inteiro_teor "
                    "WHERE assento_id=%s", (aid,))["id"]
    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db), requerimento_id=str(req_parte))
    assert _certidoes(db, aid) == 0
    assert "reserva este caso ao juiz" in _avisos(r.get_data(as_text=True))

    _receber_em_papel(c, aid, tipo_documento="REQUISICAO_JUDICIAL",
                      requerente_nome=JUIZO, processo=PROCESSO)
    req_juizo = _um(db, "SELECT id FROM rc_requerimentos_inteiro_teor "
                    "WHERE assento_id=%s AND tipo='REQUISICAO_JUDICIAL'", (aid,))["id"]
    r = _emitir_inteiro_teor(c, aid, anexo, "9999999", requerimento_id=str(req_juizo))
    assert _certidoes(db, aid) == 1, _avisos(r.get_data(as_text=True))
    usado = _um(db, "SELECT certidao_id FROM rc_requerimentos_inteiro_teor WHERE id=%s",
                (req_juizo,))
    assert usado["certidao_id"]


def test_o_que_a_requisicao_escreve_na_certidao():
    parte = {"id": 7, "tipo": "REQUERIMENTO", "requerente_nome": "BEATRIZ"}
    juizo = {"id": 8, "tipo": "REQUISICAO_JUDICIAL", "requerente_nome": JUIZO,
             "processo": PROCESSO}
    assert RCRIT.descrever(parte) == "requerimento escrito n. 7"
    assert RCRIT.ordem_judicial(parte) == ""
    assert RCRIT.descrever(juizo) == RCRIT.ordem_judicial(juizo)
    assert PROCESSO in RCRIT.ordem_judicial(juizo) and JUIZO in RCRIT.descrever(juizo)
    assert RCRIT.descrever(None) == "" and not RCRIT.e_requisicao(None)


# ------------------------------------------------------------ o cancelamento

def test_o_gestor_cancela_o_requerimento_lancado_por_engano(casa):
    db = casa["db"]
    aid = _assento(db)
    c = _entrar(casa["app"], "carla")
    _receber_em_papel(c, aid)
    req = _um(db, "SELECT id FROM rc_requerimentos_inteiro_teor WHERE assento_id=%s", (aid,))
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    r = c.post(f"/rcpn/requerimento-inteiro-teor/{req['id']}/cancelar",
               data={"csrf_token": _token(ficha), "motivo": "assento errado"})
    assert r.status_code in (302, 403)
    assert _um(db, "SELECT cancelado_em FROM rc_requerimentos_inteiro_teor WHERE id=%s",
               (req["id"],))["cancelado_em"] is None
    g = _entrar(casa["app"], "mario")
    ficha = g.get(f"/rcpn/{aid}").get_data(as_text=True)
    g.post(f"/rcpn/requerimento-inteiro-teor/{req['id']}/cancelar",
           data={"csrf_token": _token(ficha), "motivo": "assento errado"})
    with db.connect() as con:
        assert RCRIT.disponiveis(con, aid) == []
    # O segundo cancelamento é recusado e volta à ficha do assento — nunca ao
    # endereço que o navegador mandou no Referer (redirecionamento aberto).
    r = g.post(f"/rcpn/requerimento-inteiro-teor/{req['id']}/cancelar",
               data={"csrf_token": _token(ficha), "motivo": "de novo"},
               headers={"Referer": "https://site-exemplo.invalid/fora"})
    assert r.status_code == 302
    assert r.headers["Location"].endswith(f"/rcpn/{aid}")


# ------------------------ elemento restrito: o estado civil dos pais no termo
#
# Decisão do titular, 03/12/2026 (RC012, opção B): o termo de nascimento que
# escreveu o estado civil dos pais não se averba; o inteiro teor dele é
# elemento restrito (Lei 8.560/1992, art. 6º; CNN, art. 116, § 2º). Teor
# fictício, no formato dos termos da casa.

PAI, MAE = "PEDRO EXEMPLO DOS SANTOS", "BEATRIZ EXEMPLO DE SOUZA"
TERMO_COM_ESTADO_CIVIL = (
    "<p>Aos vinte dias do mês de janeiro de dois mil e vinte, nesta Cidade "
    "Exemplo, neste ofício, compareceu <b>Pedro Exemplo dos Santos</b>, "
    "brasileiro, solteiro, lavrador, inscrito no CPF n.º 000.000.001-91, "
    "e declarou que no dia quinze nasceu uma criança do sexo masculino, a "
    "quem foi dado o nome de: Mario Exemplo dos Santos, sendo filho de "
    "Beatriz Exemplo de Souza, brasileira, em uni&atilde;o est&aacute;vel, "
    "natural de Cidade Exemplo, e de Pedro Exemplo dos Santos, brasileiro, "
    "solteiro, lavrador. Avós paternos: Ana Exemplo, viúva, e José Exemplo; "
    "avós maternos: Rita Exemplo e Luís Exemplo.</p>")
TERMO_LIMPO = re.sub(r",\s*(?:solteiro|em uni&atilde;o est&aacute;vel|viúva)",
                     "", TERMO_COM_ESTADO_CIVIL)


def test_o_estado_civil_dos_pais_se_acha_pelo_teor():
    achado = RCRIT.estado_civil_dos_pais_no_teor(TERMO_COM_ESTADO_CIVIL, [PAI, MAE])
    assert achado == ["solteiro", "em uniao estavel"]
    assert RCRIT.estado_civil_dos_pais_no_teor(TERMO_LIMPO, [PAI, MAE]) == []
    # O dos pais, e não o de qualquer um: a avó viúva não conta…
    assert "viuva" not in achado
    # …nem o declarante terceiro, que não é o pai nem a mãe.
    terceiro = ("compareceu Joana Exemplo, brasileira, casada, do lar, e "
                "declarou … sendo filho de Beatriz Exemplo de Souza, "
                "brasileira, natural de Cidade Exemplo.")
    assert RCRIT.estado_civil_dos_pais_no_teor(terceiro, [PAI, MAE]) == []
    # Os pais lançados juntos também revelam: «casados no cartório de …».
    juntos = ("filho de Pedro Exemplo dos Santos e de Beatriz Exemplo de "
              "Souza, brasileiros, casados no cartório de Cidade Exemplo.")
    assert RCRIT.estado_civil_dos_pais_no_teor(juntos, [MAE]) == ["casados"]
    assert RCRIT.estado_civil_dos_pais_no_teor(TERMO_COM_ESTADO_CIVIL, []) == []


def test_so_o_termo_de_nascimento_tem_esse_elemento_restrito(casa):
    db = casa["db"]
    com = _assento(db, teor=TERMO_COM_ESTADO_CIVIL)
    limpo = _assento(db, teor=TERMO_LIMPO)
    sem_termo = _assento(db)
    casamento = _assento(db, especie="CASAMENTO", teor=TERMO_COM_ESTADO_CIVIL)
    with db.connect() as con:
        achado = RCRIT.elementos_restritos(con, com)
        assert [e["chave"] for e in achado] == ["estado_civil_dos_pais"]
        assert achado[0]["aviso"] == ("o termo traz o estado civil dos pais, "
                                      "dado restrito")
        assert "art. 116, § 2º" in achado[0]["fundamento"]
        for aid in (limpo, sem_termo, casamento):
            assert RCRIT.elementos_restritos(con, aid) == []


def test_a_ficha_avisa_o_balcao_do_estado_civil_no_termo(casa):
    db = casa["db"]
    com = _assento(db, teor=TERMO_COM_ESTADO_CIVIL)
    limpo = _assento(db, teor=TERMO_LIMPO)
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{com}").get_data(as_text=True)
    assert 'id="elemento-restrito-it"' in ficha
    assert "o termo traz o estado civil dos pais, dado restrito" in ficha
    assert "achado pelo teor: solteiro, em uniao estavel" in ficha
    assert "elemento-restrito-it" not in c.get(f"/rcpn/{limpo}").get_data(as_text=True)


def test_com_estado_civil_no_termo_o_inteiro_teor_so_sai_com_requerimento(
        casa, tmp_path, _o_selador_desta_bancada):
    db = casa["db"]
    aid = _assento(db, teor=TERMO_COM_ESTADO_CIVIL)
    anexo = _anexo_do_termo(db, tmp_path, aid)
    c = _entrar(casa["app"], "carla")
    r = _emitir_inteiro_teor(c, aid, anexo, _folha(db))
    avisos = _avisos(r.get_data(as_text=True))
    assert _certidoes(db, aid) == 0
    assert "falta o requerimento escrito" in avisos
    assert "o termo traz o estado civil dos pais, dado restrito" in avisos
    log = _um(db, "SELECT details FROM audit_logs WHERE action=%s",
              ("RCPN_INTEIRO_TEOR_RECUSADO",))
    assert json.loads(log["details"])["elementos_restritos"] == [
        "estado_civil_dos_pais"]

    _receber_em_papel(c, aid)
    r = _emitir_inteiro_teor(c, aid, anexo, "9999999")
    avisos = _avisos(r.get_data(as_text=True))
    assert _certidoes(db, aid) == 1, avisos
    assert "Atenção: o termo traz o estado civil dos pais, dado restrito" in avisos
    cert = _um(db, "SELECT id FROM rc_certidoes WHERE assento_id=%s", (aid,))
    emitida = _um(db, "SELECT details FROM audit_logs WHERE action='RCPN_CERTIDAO' "
                  "AND entity_id=%s", (cert["id"],))
    assert json.loads(emitida["details"])["elementos_restritos"] == [
        "estado_civil_dos_pais"]


def test_o_breve_relato_nao_muda_com_o_estado_civil_no_termo(
        casa, _o_selador_desta_bancada):
    """O breve relato não traz o estado civil e não pede requerimento."""
    db = casa["db"]
    aid = _assento(db, teor=TERMO_COM_ESTADO_CIVIL)
    c = _entrar(casa["app"], "carla")
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    c.post(f"/rcpn/{aid}/certidao",
           data={"csrf_token": _token(ficha), "tipo_certidao": "resumo",
                 "folha_seguranca": _folha(db)}, follow_redirects=True)
    assert _certidoes(db, aid) == 1
    assert not _um(db, "SELECT id FROM audit_logs WHERE action=%s",
                   ("RCPN_INTEIRO_TEOR_RECUSADO",))


def test_o_elemento_restrito_exige_o_requerimento_em_qualquer_especie(casa):
    """A trava não depende da regra da casa: com o elemento restrito achado,
    o requerimento é exigido mesmo onde a casa o dispensa."""
    db = casa["db"]
    aid = _assento(db, teor=TERMO_COM_ESTADO_CIVIL)
    with db.connect() as con:
        restritos = RCRIT.elementos_restritos(con, aid)
        assert RCRIT.escolher_para_emitir(con, aid, especie="OBITO") is None
        with pytest.raises(RCRIT.RequerimentoError, match="estado civil dos pais"):
            RCRIT.escolher_para_emitir(con, aid, especie="OBITO",
                                       restritos=restritos)
