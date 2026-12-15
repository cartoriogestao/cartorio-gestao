"""A tela dos ofícios expedidos (14/12/2026).

    «sistema tem que ter um meio de controle dos ofícios expedidos» — o titular.

O QUE ESTES TESTES GUARDAM
    - a lista abre, busca, e diz o próximo número e o início do ano;
    - o avulso, o PDF assinado (com hash), o envio e o cancelamento pela tela;
    - quem pode o quê: o auditor vê e não grava, o balcão não cancela nem
      informa o início, e o PDF assinado abre para o balcão pela ficha;
    - o ofício numerado sem PDF ou sem envio aparece no «O que ficou pelo
      caminho».
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import oficios_expedidos as OF  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
PDF = b"%PDF-1.7\n1 0 obj << /Type /Sig /ByteRange [0 10 20 30] >> endobj\n%%EOF"


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _entrar(app, usuario: str):
    c = app.test_client()
    c.post("/login", data={"username": usuario, "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return c


def _casa(cg_casa):
    db = cg_casa["db"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    db.create_user("gerente", "GERENTE EXEMPLO", SENHA, "MANAGER")
    db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")
    db.create_user("auditor", "AUDITOR EXEMPLO", SENHA, "AUDITOR")
    return cg_casa["app"], db


def _post(c, url: str, dados: dict, tela: str = "/oficios-expedidos", **kw):
    token = _token(c.get(tela).get_data(as_text=True))
    return c.post(url, data={"csrf_token": token, **dados}, **kw)


def _ler(db, sql, p=()):
    with db.connect() as con:
        return banco(con).ler(sql, p)


def test_o_fluxo_inteiro_pela_tela(cg_casa):
    from datetime import date
    app, db = _casa(cg_casa)
    ano = date.today().year
    mario = _entrar(app, "mario")
    tela = mario.get("/oficios-expedidos").get_data(as_text=True)
    assert "não foi informado" in tela and f"001/{ano}" in tela

    # Sem o início, o avulso não numera.
    chave = re.search(r'name="chave" value="(\d+)"', tela).group(1)
    r = _post(mario, "/oficios-expedidos/avulso",
              {"chave": chave, "assunto": "Plano de ação", "destinatario": "Corregedoria"},
              follow_redirects=True)
    assert "último número" in r.get_data(as_text=True)
    assert not _ler(db, "SELECT id FROM oficios_expedidos")

    r = _post(mario, "/oficios-expedidos/inicio",
              {"ano": ano, "ultimo_no_papel": "40", "observacao": "pasta do ano"},
              follow_redirects=True)
    assert f"041/{ano}" in r.get_data(as_text=True)

    carla = _entrar(app, "carla")
    tela = carla.get("/oficios-expedidos").get_data(as_text=True)
    chave = re.search(r'name="chave" value="(\d+)"', tela).group(1)
    dados = {"chave": chave, "assunto": "Plano de ação — DECISÃO-COGEX",
             "destinatario": "Corregedoria Geral Exemplo",
             "referencia": "Digidoc 0000/2023", "data_do_oficio": date.today().isoformat()}
    r = _post(carla, "/oficios-expedidos/avulso", dados)
    assert r.status_code == 302
    ficha = r.headers["Location"]
    _post(carla, "/oficios-expedidos/avulso", dados)            # o duplo clique
    serie = _ler(db, "SELECT * FROM oficios_expedidos")
    assert [(x["numero"], x["origem"], x["numerado_por"]) for x in serie] == \
        [(f"041/{ano}", OF.AVULSO, "CARLA EXEMPLO")]
    oid = serie[0]["id"]
    assert ficha.endswith(f"/oficios-expedidos/{oid}")

    # O PDF que não é PDF não fica no acervo.
    r = _post(carla, f"/oficios-expedidos/{oid}/assinado",
              {"arquivo": (io.BytesIO(b"<html>"), "oficio.pdf")},
              tela=ficha, content_type="multipart/form-data", follow_redirects=True)
    assert "PDF de verdade" in r.get_data(as_text=True)
    assert not _ler(db, "SELECT id FROM attachments WHERE entity_type=%s", (OF.ANEXO,))

    r = _post(carla, f"/oficios-expedidos/{oid}/assinado",
              {"arquivo": (io.BytesIO(PDF), "oficio-assinado.pdf")},
              tela=ficha, content_type="multipart/form-data", follow_redirects=True)
    assert "PDF assinado guardado" in r.get_data(as_text=True)
    o = _ler(db, "SELECT * FROM oficios_expedidos WHERE id=%s", (oid,))[0]
    import hashlib
    assert o["assinado_sha256"] == hashlib.sha256(PDF).hexdigest()
    assert carla.get(f"/arquivo/{o['assinado_anexo_id']}").data == PDF

    # Na lista, falta o envio; com o envio, fecha.
    assert "falta envio" in carla.get("/oficios-expedidos").get_data(as_text=True)
    _post(carla, f"/oficios-expedidos/{oid}/envio",
          {"enviado_em": date.today().isoformat(), "meio": "Digidoc",
           "referencia": "protocolo 1"}, tela=ficha)
    tela = carla.get("/oficios-expedidos?busca=digidoc").get_data(as_text=True)
    assert "assinado e enviado" in tela and f"041/{ano}" in tela
    assert "Nenhum ofício" in carla.get("/oficios-expedidos?busca=inexistente").get_data(as_text=True)

    # O balcão não cancela; o gerente cancela, e o número fica ocupado.
    assert _post(carla, f"/oficios-expedidos/{oid}/cancelar",
                 {"motivo": "saiu com destinatário errado"}, tela=ficha).status_code == 403
    gerente = _entrar(app, "gerente")
    r = _post(gerente, f"/oficios-expedidos/{oid}/cancelar",
              {"motivo": "saiu com destinatário errado"}, tela=ficha, follow_redirects=True)
    assert "continua ocupado" in r.get_data(as_text=True)
    assert f"042/{ano}" in gerente.get("/oficios-expedidos").get_data(as_text=True)
    acoes = [x["action"] for x in _ler(
        db, "SELECT action FROM audit_logs WHERE entity_type LIKE 'oficios_expedidos%%' "
            "ORDER BY id")]
    assert acoes == ["OFICIO_EXPEDIDO_INICIO_DO_ANO", "OFICIO_EXPEDIDO_AVULSO",
                     "OFICIO_EXPEDIDO_ASSINADO", "OFICIO_EXPEDIDO_ENVIADO",
                     "OFICIO_EXPEDIDO_CANCELADO"]


def test_quem_pode_o_que(cg_casa):
    app, db = _casa(cg_casa)
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="T", agora=db.now())
    ficha = f"/oficios-expedidos/{a['id']}"
    auditor = _entrar(app, "auditor")
    assert auditor.get("/oficios-expedidos").status_code == 200
    assert auditor.get(ficha).status_code == 200
    assert "Dar o número" not in auditor.get("/oficios-expedidos").get_data(as_text=True)
    for url, dados in (("/oficios-expedidos/avulso", {"chave": "5", "assunto": "A",
                                                      "destinatario": "D"}),
                       (f"{ficha}/envio", {"enviado_em": "2026-01-01", "meio": "E-mail"}),
                       (f"{ficha}/cancelar", {"motivo": "motivo comprido"}),
                       ("/oficios-expedidos/inicio", {"ano": "2026", "ultimo_no_papel": "1"})):
        assert _post(auditor, url, dados).status_code == 403, url
    carla = _entrar(app, "carla")
    tela = carla.get("/oficios-expedidos").get_data(as_text=True)
    assert "Dar o número" in tela and "Gravar o início" not in tela
    assert _post(carla, "/oficios-expedidos/inicio",
                 {"ano": "2026", "ultimo_no_papel": "1"}).status_code == 403
    assert carla.get("/oficios-expedidos/999999").status_code == 404


def test_a_ficha_leva_ao_documento_de_origem(cg_casa):
    app, db = _casa(cg_casa)
    with db.transaction() as con:
        a = OF.numerar(con, origem="rc_termos_paternidade", origem_id=123456,
                       assunto="Averiguação", agora=db.now())
    # O termo que não existe não quebra a ficha: só não há link.
    tela = _entrar(app, "carla").get(f"/oficios-expedidos/{a['id']}").get_data(as_text=True)
    assert "averiguação oficiosa de paternidade" in tela
    assert "abrir o documento" not in tela


def test_o_oficio_sem_pdf_ou_sem_envio_aparece_no_que_ficou_pelo_caminho(cg_casa):
    import inacabados as IN
    _app, db = _casa(cg_casa)
    with db.transaction() as con:
        a = OF.numerar(con, origem="x", origem_id=1, assunto="Plano", agora="2026-12-01T09:00:00")
        b = OF.numerar(con, origem="x", origem_id=2, assunto="Outro", agora="2026-12-01T09:00:00")
        OF.anexar_assinado(con, b["id"], anexo_id=1, sha256="a" * 64, agora=db.now(), usuario="O")
        OF.registrar_envio(con, b["id"], enviado_em="2026-12-02", meio="E-mail",
                           agora=db.now(), usuario="O")
        c = OF.numerar(con, origem="x", origem_id=3, assunto="Cancelado",
                       agora="2026-12-01T09:00:00")
        OF.cancelar(con, c["id"], motivo="não seguiu, por ordem", agora=db.now(), usuario="O")
        itens = IN.lista(con, hoje="2026-12-14", chave="OFICIO_EXPEDIDO")
    assert [x["id"] for x in itens] == [a["id"]]
