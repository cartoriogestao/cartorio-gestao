"""A PROVA DA INTIMAÇÃO PELAS TELAS — a ficha do título e o lote «A protestar».

Ordem do oficial, 29/10/2026: as telas mostram, título a título, se a prova
está completa, o que falta e onde se resolve. Ordem do oficial, 02/12/2026
(«bloquear a afirmação expressa no protesto, precisa de comprovante»): o
título sem prova não se lavra, nem na ficha nem no lote, com afirmação
nenhuma — e as telas não oferecem mais a caixa «Afirmo» para esta regra.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_protesto_a_protestar_web import (MOTIVO, _con, _token, atos,  # noqa: E402,F401
                                           intimado, lavrar, s)

AFIRMACAO = ("o envio do arquivo do edital foi feito no portal da CENPROT e o "
             "comprovante será juntado hoje à tarde")


def _auditoria(s, acao: str) -> list:
    con = _con(s)
    linhas = con.execute("SELECT * FROM audit_logs WHERE action=? ORDER BY id",
                         (acao,)).fetchall()
    con.close()
    return linhas


def test_a_lista_diz_o_que_falta_e_nao_oferece_afirmacao(s):
    sem = intimado(s, numero="sem/1", provado=False)
    com = intimado(s, numero="com/1")
    html = s["c"].get("/protesto/a-protestar").get_data(as_text=True)
    assert "Sem a prova da intimação, o título marcado não se lavra" in html
    assert "Falta a prova da intimação" in html
    assert "não tem edital publicado no sistema" in html
    assert "Prova da intimação completa" in html
    assert "não há afirmação que a substitua" in html
    # desde 02/12/2026 a prova não se afirma: caixa nenhuma, nem no sem prova
    assert f'name="afirmo_{sem}"' not in html
    assert f'name="afirmacao_{sem}"' not in html
    assert f'name="afirmo_{com}"' not in html
    assert "Afirmo, sob minha responsabilidade, que" not in html
    assert '<details class="afirmacao-expressa"' not in html


def test_no_lote_o_titulo_sem_prova_nao_se_lavra_e_o_provado_sim(s):
    sem = intimado(s, numero="sem/1", provado=False)
    com = intimado(s, numero="com/1")
    resposta = lavrar(s, [sem, com]).get_data(as_text=True)
    assert atos(s, com) == 1
    assert atos(s, sem) == 0
    assert "Não se protesta sem a prova da intimação" in resposta
    assert _auditoria(s, "AFIRMACAO_EXPRESSA") == []


def test_no_lote_so_a_caixa_sem_o_texto_nao_afirma_nada(s):
    sem = intimado(s, numero="sem/1", provado=False)
    tela = s["c"].get("/protesto/a-protestar").get_data(as_text=True)
    s["c"].post("/protesto/a-protestar/lavrar",
                data={"csrf_token": _token(tela), "titulo_id": [str(sem)],
                      f"motivo_atraso_{sem}": MOTIVO, f"afirmo_{sem}": "1",
                      f"afirmacao_{sem}": "confere"},
                follow_redirects=True)
    assert atos(s, sem) == 0


def test_no_lote_a_afirmacao_valida_nao_lavra_e_nada_se_grava(s):
    """Ordem do oficial, 02/12/2026: a afirmação, ainda que válida, não vence
    a falta da prova. O título sem prova sai da leva com o que falta e onde
    se resolve; o provado, marcado junto, segue."""
    sem = intimado(s, numero="sem/1", provado=False)
    com = intimado(s, numero="com/1")
    tela = s["c"].get("/protesto/a-protestar").get_data(as_text=True)
    resposta = s["c"].post(
        "/protesto/a-protestar/lavrar",
        data={"csrf_token": _token(tela), "titulo_id": [str(sem), str(com)],
              f"motivo_atraso_{sem}": MOTIVO, f"motivo_atraso_{com}": MOTIVO,
              f"afirmo_{sem}": "1", f"afirmacao_{sem}": AFIRMACAO},
        follow_redirects=True).get_data(as_text=True)
    assert atos(s, sem) == 0
    assert atos(s, com) == 1
    assert "Não se protesta sem a prova da intimação" in resposta
    assert "não tem edital publicado" in resposta            # o que falta
    assert "Avisos e editais" in resposta                    # onde se resolve
    assert "não se vence por afirmação expressa" in resposta
    assert _auditoria(s, "AFIRMACAO_EXPRESSA") == []
    con = _con(s)
    situacao = con.execute("SELECT situacao FROM pt_titulos WHERE id=?",
                           (sem,)).fetchone()[0]
    con.close()
    assert situacao == "INTIMADO"


def _formulario_do_protesto(html: str) -> str:
    return html.split('id="lancar-PROTESTO"', 1)[1].split("</form>", 1)[0]


def test_a_ficha_mostra_a_prova_e_recusa_mesmo_com_afirmacao(s):
    """A ficha diz o que falta e onde se resolve, sem a caixa «Afirmo» da
    prova; e a afirmação postada assim mesmo — na caixa comum ou no campo
    que a prova tinha (`afirmo_prova`) — não lavra nem vai à auditoria."""
    tid = intimado(s, provado=False)
    html = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    assert "Falta a prova da intimação" in html
    formulario = _formulario_do_protesto(html)
    assert "não há afirmação que a substitua" in formulario
    assert 'name="afirmo"' not in formulario
    assert 'name="afirmo_prova"' not in formulario
    resposta = s["c"].post(
        f"/protesto/{tid}/lancar",
        data={"csrf_token": _token(html), "ato": "PROTESTO",
              "motivo_atraso": MOTIVO, "afirmo": "1", "afirmacao": AFIRMACAO,
              "afirmo_prova": "1", "afirmacao_prova": AFIRMACAO},
        follow_redirects=True).get_data(as_text=True)
    assert "Não se protesta sem a prova da intimação" in resposta
    assert "não se vence por afirmação expressa" in resposta
    # a ficha que volta com a recusa também não oferece a caixa
    assert 'name="afirmo_prova"' not in _formulario_do_protesto(resposta)
    assert atos(s, tid) == 0
    assert _auditoria(s, "AFIRMACAO_EXPRESSA") == []


def test_o_robo_tambem_nao_protesta_sem_a_prova(s, monkeypatch):
    """O robô alcança a ficha para lavrar o protesto; sem a prova, recusa
    como a de qualquer um."""
    import selo_robo as SR
    tid = intimado(s, provado=False)
    html = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    monkeypatch.setattr(SR, "usuario_e_robo", lambda *a, **k: True)
    resposta = s["c"].post(
        f"/protesto/{tid}/lancar",
        data={"csrf_token": _token(html), "ato": "PROTESTO",
              "motivo_atraso": MOTIVO, "afirmo": "1", "afirmacao": AFIRMACAO},
        follow_redirects=True).get_data(as_text=True)
    assert "Não se protesta sem a prova da intimação" in resposta
    assert atos(s, tid) == 0


def test_a_tela_dos_avisos_lista_os_intimados_sem_prova(s):
    """A pendência que o roteiro lê aparece onde a prova se junta."""
    sem = intimado(s, numero="sem/1", provado=False)
    intimado(s, numero="com/1")
    html = s["c"].get("/protesto/avisos").get_data(as_text=True)
    assert "Intimados sem a prova da intimação" in html
    assert f"/protesto/{sem}" in html and "sem/1" in html
    assert "com/1" not in html.split('id="sem-prova"', 1)[1].split("</section>", 1)[0]


def test_a_ficha_do_titulo_provado_nao_oferece_afirmacao(s):
    tid = intimado(s)
    html = s["c"].get(f"/protesto/{tid}").get_data(as_text=True)
    assert "Prova da intimação completa" in html
    # O upload do canhoto pode pedir afirmacao por arquivo suspeito; a
    # afirmacao da PROVA nao aparece no formulario de lancar titulo provado.
    formulario = html.split('id="lancar-PROTESTO"', 1)[1].split('</form>', 1)[0]
    assert 'name="afirmo"' not in formulario
