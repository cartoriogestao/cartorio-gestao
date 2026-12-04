"""Caminho consciente para trazer DIVERGENTE das matrículas digitadas em Word.

Pedido de 04/12/2026 (colaboradora do RI, pelo robô): o lote só traz NOVA,
SO_NO_DOC e AMPLIADA; DIVERGENTE exige ADMIN/MANAGER, comparação, motivo,
declaração, backup em teor_anterior, auditoria com sha e conferido=0 — sem
mexer em ri_atos nem na cadeia de hash.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from bd_nativo import banco  # noqa: E402
import afirmacoes_expressas as AFX  # noqa: E402
import ri_doc as RIDOC  # noqa: E402
from ri_schema import hash_ato  # noqa: E402

SENHA = "Senha#12345"
MOTIVO = "O Word corrige o bloco errado da matrícula vizinha e completa os atos."
AFIRMACAO = ("o teor do Word é o que vale nesta ficha após conferência "
             "contra o livro físico")
TEOR_SISTEMA = (
    "<p>MATRICULA 1773 ABERTURA ERRADA NO COMECO</p>"
    "<p>R-1 COMPRA E VENDA</p><p>R-2 HIPOTECA</p>"
)
TEOR_WORD = (
    "MATRICULA 1776 ABERTURA CORRETA\n"
    "R-1 COMPRA E VENDA\n"
    "R-2 HIPOTECA\n"
    "R-23 AVERBACAO DE CPF\n"
    "R-34 AVERBACAO FINAL\n"
)


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _entrar(app, usuario: str):
    c = app.test_client()
    c.post("/login",
           data={"username": usuario, "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return c


def _escrever(db, sql: str, params=()):
    with db.transaction() as con:
        return banco(con).escrever(sql, params)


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
    db.create_user("beatriz", "BEATRIZ EXEMPLO DE SOUZA", SENHA, "MANAGER")
    db.create_user("carla", "CARLA EXEMPLO", SENHA, "USER")
    return cg_casa


def _ficha_divergente(casa) -> dict:
    """Ficha com teor, um ato com hash, e JSONL classificado como DIVERGENTE."""
    db = casa["db"]
    mid = _escrever(db, """
        INSERT INTO ri_matriculas
            (numero, livro, livro_norm, situacao, tipo_ficha, teor, teor_formato,
             conferido, origem, criado_em)
        VALUES ('1776', '2-I', '2I', 'ATIVA', 'ACERVO', %s, 'html',
                1, 'TESTE', '2026-12-04T12:00:00')
        RETURNING id""", (TEOR_SISTEMA,))[0]["id"]
    teor_ato = "R-1 COMPRA E VENDA DA MATRICULA 1776"
    ha = hash_ato("1776", "R", 1, "2020-01-15", teor_ato, None)
    ato_id = _escrever(db, """
        INSERT INTO ri_atos
            (matricula_id, tipo, numero, data_ato, teor, acervo, origem,
             hash_ato, hash_anterior, lavrado_em)
        VALUES (%s, 'R', 1, '2020-01-15', %s, 1, 'TESTE', %s, NULL,
                '2020-01-15T10:00:00')
        RETURNING id""", (mid, teor_ato, ha))[0]["id"]

    raiz = Path(casa["dados"]) / "arquivos" / "ri"
    raiz.mkdir(parents=True, exist_ok=True)
    db.set_settings({"archive_root": str(Path(casa["dados"]) / "arquivos")})
    (raiz / "matriculas_doc.jsonl").write_text(
        json.dumps({
            "numero": "1776",
            "arquivo": "MATRICULA 1776.docx",
            "texto": TEOR_WORD,
            "versoes": 1,
            "bytes": len(TEOR_WORD),
        }, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return {"mid": int(mid), "ato_id": int(ato_id), "hash": ha, "raiz": raiz}


def _post_divergente(c, numero: str, *, motivo=MOTIVO, afirmo="1",
                     afirmacao=AFIRMACAO):
    tela = c.get(f"/registro-imoveis/matriculas-doc/divergente/{numero}")
    html = tela.get_data(as_text=True)
    if tela.status_code != 200:
        return tela
    return c.post(
        f"/registro-imoveis/matriculas-doc/divergente/{numero}",
        data={"csrf_token": _token(html), "motivo": motivo,
              "afirmo": afirmo, "afirmacao": afirmacao},
        follow_redirects=True)


# ------------------------------------------------- papéis e exigências


def test_user_nao_abre_nem_posta_o_caminho_divergente(casa):
    _ficha_divergente(casa)
    c = _entrar(casa["app"], "carla")
    assert c.get("/registro-imoveis/matriculas-doc/divergente/1776").status_code == 403
    # CSRF válido da sessão do USER; a recusa tem de ser pelo papel (403),
    # e não pelo token.
    token = _token(c.get("/registro-imoveis/matriculas-doc").get_data(as_text=True))
    r = c.post("/registro-imoveis/matriculas-doc/divergente/1776",
               data={"csrf_token": token, "motivo": MOTIVO, "afirmo": "1",
                     "afirmacao": AFIRMACAO})
    assert r.status_code == 403
    m = _um(casa["db"], "SELECT teor, conferido FROM ri_matriculas WHERE numero=%s",
            ("1776",))
    assert m["teor"] == TEOR_SISTEMA and int(m["conferido"]) == 1


def test_lista_nao_marca_divergente_no_lote_e_admin_ve_o_atalho(casa):
    _ficha_divergente(casa)
    admin = _entrar(casa["app"], "mario")
    html = admin.get("/registro-imoveis/matriculas-doc?situacao=DIVERGENTE"
                     ).get_data(as_text=True)
    assert 'name="numero" value="1776"' not in html
    assert "trazer com responsabilidade" in html
    assert "/matriculas-doc/divergente/1776" in html

    user = _entrar(casa["app"], "carla")
    html_u = user.get("/registro-imoveis/matriculas-doc?situacao=DIVERGENTE"
                      ).get_data(as_text=True)
    assert "trazer com responsabilidade" not in html_u


def test_sem_motivo_ou_sem_declaracao_nao_grava(casa):
    fx = _ficha_divergente(casa)
    c = _entrar(casa["app"], "beatriz")
    tela = c.get("/registro-imoveis/matriculas-doc/divergente/1776").get_data(as_text=True)
    assert "Comparação lado a lado" in tela
    assert TEOR_WORD.splitlines()[0] in tela

    r1 = c.post("/registro-imoveis/matriculas-doc/divergente/1776",
                data={"csrf_token": _token(tela), "motivo": "curto",
                      "afirmo": "1", "afirmacao": AFIRMACAO},
                follow_redirects=True)
    assert "motivo" in r1.get_data(as_text=True).lower()

    r2 = c.post("/registro-imoveis/matriculas-doc/divergente/1776",
                data={"csrf_token": _token(
                    c.get("/registro-imoveis/matriculas-doc/divergente/1776"
                          ).get_data(as_text=True)),
                      "motivo": MOTIVO, "afirmacao": AFIRMACAO},
                follow_redirects=True)
    assert "afirmo" in r2.get_data(as_text=True).lower()

    m = _um(casa["db"], "SELECT teor, conferido FROM ri_matriculas WHERE id=%s",
            (fx["mid"],))
    assert m["teor"] == TEOR_SISTEMA and int(m["conferido"]) == 1
    assert not list((fx["raiz"] / "teor_anterior").glob("**/*"))


# ------------------------------------------------- gravação consciente


def test_manager_traz_divergente_com_backup_auditoria_e_ri_atos_intacto(casa):
    fx = _ficha_divergente(casa)
    c = _entrar(casa["app"], "beatriz")
    r = _post_divergente(c, "1776")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "teor do Word entrou" in html or "não conferido" in html.lower()

    m = _um(casa["db"],
            "SELECT teor, teor_formato, conferido FROM ri_matriculas WHERE id=%s",
            (fx["mid"],))
    assert int(m["conferido"]) == 0
    assert m["teor_formato"] == "html"
    assert "MATRICULA 1776 ABERTURA CORRETA" in m["teor"]
    assert "MATRICULA 1773" not in m["teor"]
    assert "R-34" in m["teor"]

    backups = list((fx["raiz"] / "teor_anterior" / str(fx["mid"])).glob(
        "*_PRE_WORD_1776.html"))
    assert len(backups) == 1
    assert backups[0].read_text(encoding="utf-8") == TEOR_SISTEMA
    meta = Path(str(backups[0]).replace(".html", "") + ".linha.json")
    assert meta.is_file()
    linha = json.loads(meta.read_text(encoding="utf-8"))
    assert linha["sha256"] == RIDOC.sha_do_teor(TEOR_SISTEMA)
    assert linha["motivo"] == MOTIVO

    ato = _um(casa["db"],
              "SELECT teor, hash_ato, hash_anterior FROM ri_atos WHERE id=%s",
              (fx["ato_id"],))
    assert ato["hash_ato"] == fx["hash"]
    assert ato["hash_anterior"] is None
    assert ato["teor"].startswith("R-1 COMPRA")

    aud = _um(casa["db"],
              "SELECT details FROM audit_logs "
              "WHERE action='RI_DOC_DIVERGENTE_IMPORTADO' AND entity_id=%s",
              (fx["mid"],))
    assert aud, "faltou a auditoria da importação consciente"
    det = json.loads(aud["details"])
    assert det["sha_antigo"] == RIDOC.sha_do_teor(TEOR_SISTEMA)
    assert det["sha_novo"] == RIDOC.sha_do_teor(m["teor"])
    assert det["motivo"] == MOTIVO
    assert det["usuario"]

    af = _um(casa["db"],
             "SELECT details FROM audit_logs "
             "WHERE action='AFIRMACAO_EXPRESSA' AND entity_id=%s",
             (fx["mid"],))
    assert af
    det_af = json.loads(af["details"])
    assert det_af["regra"] == RIDOC.REGRA_DIVERGENTE
    assert AFX.MODELO in det_af["afirmacao"]


def test_lote_ordinario_ainda_recusa_divergente(casa):
    """NOVA/SO_NO_DOC/AMPLIADA não mudam: marcar DIVERGENTE no lote não grava."""
    fx = _ficha_divergente(casa)
    c = _entrar(casa["app"], "mario")
    tela = c.get("/registro-imoveis/matriculas-doc").get_data(as_text=True)
    r = c.post("/registro-imoveis/matriculas-doc",
               data={"csrf_token": _token(tela), "acao": "importar",
                     "numero": ["1776"]},
               follow_redirects=True)
    assert "Nenhuma matrícula marcada" in r.get_data(as_text=True)
    m = _um(casa["db"], "SELECT teor, conferido FROM ri_matriculas WHERE id=%s",
            (fx["mid"],))
    assert m["teor"] == TEOR_SISTEMA and int(m["conferido"]) == 1


def test_exigir_motivo_e_achar_divergente_no_dominio():
    with pytest.raises(RIDOC.DivergenteError):
        RIDOC.exigir_motivo("abc")
    assert RIDOC.exigir_motivo(MOTIVO) == MOTIVO
    with pytest.raises(RIDOC.DivergenteError):
        RIDOC.achar_divergente(
            [{"numero": "1", "situacao": "AMPLIADA", "matricula_id": 1}], "1")
    with pytest.raises(RIDOC.DivergenteError):
        RIDOC.achar_divergente([], "1776")
