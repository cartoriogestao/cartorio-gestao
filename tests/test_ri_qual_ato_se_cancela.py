"""«Qual ato se cancela» só no ato que cancela, em caixas de marcar e confirmado (T059, 10/12/2026).

O RELATO: ao lavrar um ato novo, a lista «Qual ato se cancela» aparecia em TODO ato, um clique marcava
e não desmarcava, e o servidor cancelava o que viesse marcado sem conferir se o ato novo era de
cancelamento. Uma AV de óbito cancelou uma AV de cláusulas resolutivas; uma AV de indisponibilidade
cancelou outra indisponibilidade. Nada pedia confirmação e a auditoria não dizia nada.

O QUE ESTES TESTES SEGURAM
  - alvo marcado em ato que não é de cancelamento (pelo modelo ou pela natureza): recusa antes do
    número, com «O ato NÃO foi lavrado — nada se perdeu»;
  - ato de cancelamento com alvo e sem «Confirmo»: recusa, dizendo o que seria cancelado;
  - confirmado: cancela, e o `RI_ATO_LAVRADO` diz quais e de onde veio a marca;
  - a ficha mostra caixas de marcar (não a lista múltipla), escondidas e desligadas no ato comum;
  - o rascunho local guarda as marcas pelo valor e não guarda a confirmação.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import ri_cancelamentos_sem_marca as RICANCEL  # noqa: E402
from bd_nativo import banco  # noqa: E402

SENHA = "Senha#12345"
NADA_SE_PERDEU = "O ato NÃO foi lavrado — nada se perdeu"


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela nao trouxe csrf_token"
    return achado.group(1)


def _entrar(app, usuario: str):
    c = app.test_client()
    c.post("/login",
           data={"username": usuario, "password": SENHA,
                 "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    return c


@pytest.fixture()
def casa(cg_casa):
    cg_casa["db"].create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    return {**cg_casa, "oficial": _entrar(cg_casa["app"], "mario")}


def _matricula(casa, numero="7001", tipo_ficha="ACERVO") -> int:
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever(
            """INSERT INTO ri_matriculas
               (numero, livro, livro_norm, situacao, tipo_ficha, origem,
                criado_em, data_abertura, cidade, uf)
               VALUES (%s, '2-F', '2F', 'ATIVA', %s, 'MANUAL',
                       '2026-12-01', '2026-12-01', 'Cidade Exemplo', 'MA')""",
            (numero, tipo_ficha))
        return int(bd.valor("SELECT id FROM ri_matriculas WHERE numero=%s", (numero,)))


def _ato(casa, mid, tipo, numero, natureza, teor="teor") -> int:
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever(
            """INSERT INTO ri_atos
               (matricula_id, tipo, numero, data_ato, natureza_titulo, teor,
                cancelado, hash_ato, lavrado_em)
               VALUES (%s,%s,%s,'2026-12-01',%s,%s,0,%s,'2026-12-01')""",
            (mid, tipo, numero, natureza, teor, f"h-{tipo}-{numero}-{mid}"))
        return int(bd.valor(
            "SELECT id FROM ri_atos WHERE matricula_id=%s AND tipo=%s AND numero=%s",
            (mid, tipo, numero)))


def _lavrar(casa, mid, *, numero, natureza, teor, **extra) -> str:
    c = casa["oficial"]
    tela = c.get(f"/registro-imoveis/{mid}?lavrar=1").get_data(as_text=True)
    dados = {
        "csrf_token": _token(tela),
        "tipo": "AV", "numero": str(numero), "data_ato": "2026-12-09",
        "natureza_titulo": natureza, "teor": teor, "modelo_codigo": "",
        "protocolo": "", "prenotacao": "", "cnib_protocolo": "",
        "emolumentos": "", "base_calculo": "",
    }
    dados.update(extra)
    return c.post(f"/registro-imoveis/{mid}/atos", data=dados,
                  follow_redirects=True).get_data(as_text=True)


def _linha(casa, sql, params=()):
    with casa["db"].connect() as con:
        return banco(con).um(sql, params)


def _auditoria(casa, acao: str) -> list[dict]:
    with casa["db"].connect() as con:
        linhas = banco(con).ler(
            "SELECT details FROM audit_logs WHERE action=%s ORDER BY id", (acao,))
    saida = []
    for r in linhas:
        d = r["details"]
        saida.append(json.loads(d) if isinstance(d, str) else dict(d or {}))
    return saida


def _sem_marcacao(html: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ------------------------------------------------------------------ a régua

@pytest.mark.parametrize("natureza,modelo,esperado", [
    ("ÓBITO DO PROPRIETÁRIO", "", False),
    ("Averbação de Indisponibilidade de Bens", "", False),
    ("Partilha causa mortis", "", False),
    ("CANCELAMENTO DE CLÁUSULAS RESOLUTIVAS", "", True),
    ("Baixa de hipoteca cedular", "", True),
    ("Extinção de usufruto", "", True),
    ("Quitação de cédula", "", True),
    ("", "AV-CANCELAMENTO", True),
    ("qualquer", "av-extincao-usufruto", True),
])
def test_a_regua_e_o_modelo_ou_a_natureza(natureza, modelo, esperado):
    assert RICANCEL.cancela_pelo_modelo_ou_natureza(natureza=natureza, modelo=modelo) is esperado


def test_a_regua_nao_le_o_teor():
    """O teor de um óbito pode citar uma baixa antiga: não faz do óbito um cancelamento."""
    assert not RICANCEL.cancela_pelo_modelo_ou_natureza(natureza="Óbito do proprietário")
    assert RICANCEL.e_de_cancelamento(natureza="Óbito do proprietário",
                                      teor="Fica BAIXADO o R-04.")


def test_a_frase_do_que_se_cancela():
    av5 = {"tipo": "AV", "numero": 5}
    r4 = {"tipo": "R", "numero": 4}
    r7 = {"tipo": "R", "numero": 7}
    assert RICANCEL.o_que_se_cancela([av5], "7001") == "a AV-05/7001"
    assert RICANCEL.o_que_se_cancela([av5, r4], "7001") == "a AV-05/7001 e o R-04/7001"
    assert RICANCEL.o_que_se_cancela([av5, r4, r7]) == "a AV-05, o R-04 e o R-07"
    assert RICANCEL.o_que_se_cancela([]) == ""


# ------------------------------------------------------------------ a rota

@pytest.mark.parametrize("natureza", ["ÓBITO DO PROPRIETÁRIO",
                                      "Averbação de Indisponibilidade de Bens"])
def test_alvo_marcado_em_ato_que_nao_cancela_e_recusado_antes_do_numero(casa, natureza):
    """O caso do relato: a AV de óbito (ou de indisponibilidade) chega com um ato marcado — e
    marcado com «Confirmo», para mostrar que a confirmação não basta: o ato não é de cancelamento."""
    mid = _matricula(casa)
    av5 = _ato(casa, mid, "AV", 5, "CANCELAMENTO DE CLÁUSULAS RESOLUTIVAS")
    html = _lavrar(casa, mid, numero=6, natureza=natureza,
                   teor="AV-06 — averba-se o óbito do proprietário, conforme certidão.",
                   cancela_ato_id=str(av5), confirmo_cancelamento="1")
    texto = _sem_marcacao(html)
    assert NADA_SE_PERDEU in texto, texto[:2000]
    assert "não é de cancelamento, extinção ou baixa" in texto
    assert "a AV-05/7001" in texto
    assert not _linha(casa, "SELECT id FROM ri_atos WHERE matricula_id=%s AND numero=6", (mid,)), \
        "o ato foi ao livro com o alvo indevido"
    alvo = _linha(casa, "SELECT cancelado, cancelado_por_ato_id FROM ri_atos WHERE id=%s", (av5,))
    assert int(alvo["cancelado"]) == 0 and alvo["cancelado_por_ato_id"] is None
    assert not _linha(casa, "SELECT id FROM ri_indicador_lancamentos WHERE ato_cancelado_id=%s",
                      (av5,))
    recusas = _auditoria(casa, "RI_CANCELAMENTO_RECUSADO")
    assert recusas and recusas[-1]["ids"] == [av5], recusas


def test_o_mesmo_ato_sem_alvo_lavra_e_nao_cancela_nada(casa):
    mid = _matricula(casa)
    av5 = _ato(casa, mid, "AV", 5, "CANCELAMENTO DE CLÁUSULAS RESOLUTIVAS")
    _lavrar(casa, mid, numero=6, natureza="ÓBITO DO PROPRIETÁRIO",
            teor="AV-06 — averba-se o óbito do proprietário, conforme certidão.")
    av6 = _linha(casa, "SELECT id FROM ri_atos WHERE matricula_id=%s AND numero=6", (mid,))
    assert av6, "a AV de óbito sem alvo não lavrou"
    alvo = _linha(casa, "SELECT cancelado FROM ri_atos WHERE id=%s", (av5,))
    assert int(alvo["cancelado"]) == 0
    lavrados = [d for d in _auditoria(casa, "RI_ATO_LAVRADO") if d.get("ato") == "AV-6"]
    assert lavrados and lavrados[-1]["cancelou"] is None, lavrados


def test_cancelamento_sem_confirmo_e_recusado_e_diz_o_que_cancelaria(casa):
    mid = _matricula(casa)
    r4 = _ato(casa, mid, "R", 4, "Hipoteca 1º grau")
    r5 = _ato(casa, mid, "R", 5, "Hipoteca 2º grau")
    html = _lavrar(casa, mid, numero=6, natureza="Baixa de hipoteca",
                   teor="AV-06 — baixa das hipotecas.",
                   cancela_ato_id=[str(r4), str(r5)])
    texto = _sem_marcacao(html)
    assert "Este ato vai CANCELAR o R-04/7001 e o R-05/7001" in texto, texto[:2000]
    assert "Confirmo" in texto and NADA_SE_PERDEU in texto
    assert not _linha(casa, "SELECT id FROM ri_atos WHERE matricula_id=%s AND numero=6", (mid,))
    for rid in (r4, r5):
        assert int(_linha(casa, "SELECT cancelado FROM ri_atos WHERE id=%s", (rid,))["cancelado"]) == 0


def test_cancelamento_confirmado_marca_e_vai_para_a_auditoria(casa):
    mid = _matricula(casa)
    r4 = _ato(casa, mid, "R", 4, "Hipoteca 1º grau")
    r5 = _ato(casa, mid, "R", 5, "Hipoteca 2º grau")
    html = _lavrar(casa, mid, numero=6, natureza="Baixa de hipoteca",
                   teor="AV-06 — baixa da hipoteca do R-04.",
                   cancela_ato_id=str(r4), confirmo_cancelamento="1")
    av6 = _linha(casa, "SELECT id FROM ri_atos WHERE matricula_id=%s AND numero=6", (mid,))
    assert av6, _sem_marcacao(html)[:2000]
    marcado = _linha(casa, "SELECT cancelado, cancelado_por_ato_id FROM ri_atos WHERE id=%s", (r4,))
    assert int(marcado["cancelado"]) == 1 and int(marcado["cancelado_por_ato_id"]) == int(av6["id"])
    assert int(_linha(casa, "SELECT cancelado FROM ri_atos WHERE id=%s", (r5,))["cancelado"]) == 0
    assert "Este ato CANCELOU o R-04/7001" in _sem_marcacao(html)
    lavrados = [d for d in _auditoria(casa, "RI_ATO_LAVRADO") if d.get("ato") == "AV-6"]
    assert lavrados, "o RI_ATO_LAVRADO não saiu"
    assert lavrados[-1]["cancelou"] == [{"id": r4, "ato": "R-04"}], lavrados[-1]
    assert lavrados[-1]["cancelamento_pelo"] == "formulario"


def test_acervo_sem_marca_resolve_pelo_teor_e_a_auditoria_diz_isso(casa):
    """O caso de 20/11/2026 continua: baixa no acervo sem marcar nada cancela o que o teor cita."""
    mid = _matricula(casa)
    r4 = _ato(casa, mid, "R", 4, "Hipoteca 1º grau")
    r5 = _ato(casa, mid, "R", 5, "Hipoteca 2º grau")
    _lavrar(casa, mid, numero=6, natureza="Baixa de hipoteca",
            teor="AV-06/7.001 — fica BAIXADO os Registros R-05/7001 e R-04/7001.")
    av6 = _linha(casa, "SELECT id FROM ri_atos WHERE matricula_id=%s AND numero=6", (mid,))
    assert av6
    for rid in (r4, r5):
        assert int(_linha(casa, "SELECT cancelado FROM ri_atos WHERE id=%s", (rid,))["cancelado"]) == 1
    lavrados = [d for d in _auditoria(casa, "RI_ATO_LAVRADO") if d.get("ato") == "AV-6"]
    assert lavrados[-1]["cancelamento_pelo"] == "teor"
    assert [x["ato"] for x in lavrados[-1]["cancelou"]] == ["R-05", "R-04"]


# ------------------------------------------------------------------ a ficha

def _bloco_do_campo(html: str) -> str:
    achado = re.search(r'<fieldset id="qual-ato-se-cancela".*?</fieldset>', html, re.S)
    assert achado, "a ficha não trouxe o campo «Qual ato se cancela»"
    return achado.group(0)


def test_a_ficha_traz_caixas_de_marcar_escondidas_no_ato_comum(casa):
    mid = _matricula(casa, tipo_ficha="ESTRUTURADA", numero="7002")
    av5 = _ato(casa, mid, "AV", 5, "CANCELAMENTO DE CLÁUSULAS RESOLUTIVAS")
    html = casa["oficial"].get(f"/registro-imoveis/{mid}?lavrar=1").get_data(as_text=True)
    assert not re.search(r'<select[^>]*name="cancela_ato_id"', html), "voltou a lista múltipla"
    bloco = _bloco_do_campo(html)
    abertura = bloco.split(">", 1)[0]
    assert " hidden" in abertura, abertura
    caixa = re.search(r'<input type="checkbox" name="cancela_ato_id" value="%d"[^>]*>' % av5, bloco)
    assert caixa and "disabled" in caixa.group(0) and "data-rascunho-por-valor" in caixa.group(0)
    confirmo = re.search(r'<input type="checkbox" name="confirmo_cancelamento"[^>]*>', bloco)
    assert confirmo and "data-rascunho-nao" in confirmo.group(0)


def test_a_ficha_mostra_o_campo_quando_a_minuta_e_de_cancelamento(casa):
    mid = _matricula(casa, tipo_ficha="ESTRUTURADA", numero="7003")
    r2 = _ato(casa, mid, "R", 2, "Hipoteca")
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever(
            """INSERT INTO ri_minutas (matricula_id, tipo, teor, natureza_titulo, modelo_codigo,
                                       situacao, criado_em)
               VALUES (%s, 'AV', 'Cancela-se a hipoteca do R-02.', 'Cancelamento de hipoteca',
                       'AV-CANCELAMENTO-HIPOTECA', 'A_REVISAR', '2026-12-09')""", (mid,))
        minuta = int(bd.valor("SELECT max(id) FROM ri_minutas WHERE matricula_id=%s", (mid,)))
    html = casa["oficial"].get(
        f"/registro-imoveis/{mid}?lavrar=1&minuta={minuta}").get_data(as_text=True)
    bloco = _bloco_do_campo(html)
    abertura = bloco.split(">", 1)[0]
    assert " hidden" not in abertura and 'data-modelo-cancela="1"' in abertura, abertura
    caixa = re.search(r'<input type="checkbox" name="cancela_ato_id" value="%d"[^>]*>' % r2, bloco)
    assert caixa and "disabled" not in caixa.group(0)


def test_o_rascunho_local_guarda_as_marcas_pelo_valor_e_nao_a_confirmacao():
    """O rascunho lia o select múltiplo por `e.value` — só o primeiro marcado — e o devolvia como
    `value`, que marcava aquele item de volta. Agora as caixas se guardam pelo id do ato, o select
    múltiplo guarda todas as opções, e a confirmação não volta sozinha."""
    fonte = (RAIZ / "templates" / "ri_ficha.html").read_text(encoding="utf-8-sig")
    rascunho = fonte[fonte.index("HOTFIX-2026-10-13-01"):]
    rascunho = rascunho[:rascunho.index("</script>")]
    assert "data-rascunho-por-valor" in rascunho and "e.name + '=' + e.value" in rascunho
    assert "select-multiple" in rascunho and "o.selected" in rascunho
    assert rascunho.count("data-rascunho-nao") >= 2  # não se guarda e não se restaura
    # O script do campo vem ANTES do rascunho: a natureza restaurada religa as caixas.
    assert fonte.index("getElementById('qual-ato-se-cancela')") < fonte.index("HOTFIX-2026-10-13-01")
