"""A FILA DE SELAR DO PROTESTO — PR012, fase 5 (PR13), 16/12/2026.

O QUE ESTES TESTES GUARDAM
      - a tela junta a fila do protesto lavrado sem selo, com o botão de selar
        um por um e o de selar os próximos, os dois com `voltar=fila`;
      - o clique pela fila sela pela rota de sempre (sem dinheiro no caixa) e
        volta para a fila, que não mostra mais o ato;
      - o ato lavrado pela automação aparece como «automação»;
      - o ato sem selo cujo prazo da CRA passou sobe para o topo, como vencido;
      - quem sela segue a ordem do titular (escrevente, substituto, Gestão), e
        quem não está cadastrado aparece assim;
      - a conta de robô não abre a fila, não vê botão e leva 403 no clique;
      - a rota da fila não está na lista do robô.

Dado fictício em tudo. O selador é o de bancada (`selador_de_bancada`).
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import protesto as PT  # noqa: E402
import protesto_fila_de_selar as PFS  # noqa: E402
import rotas_do_robo as RR  # noqa: E402
from bd_nativo import banco as nativo  # noqa: E402
from test_protesto_selo_em_lote import (SENHA, _intimado, _lavrar, _ler,  # noqa: E402,F401
                                        _token, s)

FILA = "/protesto/pronto-para-selar"


def _ato_do_protesto(s, tid) -> dict:
    [ato] = _ler(s, "SELECT id, data_ato, selo FROM pt_atos WHERE titulo_id=%s "
                    "AND tipo='PROTESTO'", (tid,))
    return ato


def test_a_fila_mostra_o_protesto_sem_selo_com_os_botoes_que_voltam_para_ela(s):
    tid = _intimado(s, numero="fila-1")
    _lavrar(s, tid)
    ato = _ato_do_protesto(s, tid)
    html = s["c"].get(FILA).get_data(as_text=True)
    assert "Pronto para selar" in html and 'data-fila="protesto"' in html
    assert f'data-pronto="{ato["id"]}"' in html
    assert "Selar este" in html and 'name="voltar" value="fila"' in html
    assert "17.1.5" in html                       # o item da tabela, à vista
    assert 'data-quem-sela' in html


def test_o_clique_pela_fila_sela_sem_dinheiro_e_volta_para_ela(s):
    from selador_de_bancada import ligar_o_selador
    tid = _intimado(s, numero="fila-2")
    _lavrar(s, tid)
    ato = _ato_do_protesto(s, tid)
    with ligar_o_selador(s, protocolo_pago=False):
        tela = s["c"].get(FILA).get_data(as_text=True)
        r = s["c"].post("/protesto/selar-pendentes",
                        data={"csrf_token": _token(tela), "ato_id": str(ato["id"]),
                              "voltar": "fila"})
    assert r.status_code in (302, 303) and r.headers["Location"].endswith(FILA)
    assert str(_ato_do_protesto(s, tid)["selo"] or "").strip()
    assert _ler(s, "SELECT id FROM cx_lancamentos") == []
    depois = s["c"].get(FILA).get_data(as_text=True)
    assert f'data-pronto="{ato["id"]}"' not in depois


def test_a_automacao_e_o_prazo_vencido_aparecem(s):
    tid = _intimado(s, numero="fila-3")
    _lavrar(s, tid)
    ato = _ato_do_protesto(s, tid)
    with s["db"].transaction() as con:
        nativo(con).escrever(
            "UPDATE pt_atos SET origem=%s WHERE id=%s",
            (PT.ORIGEM_DA_AUTOMACAO, int(ato["id"])))
        nativo(con).escrever(
            "UPDATE pt_titulos SET apresentante_codigo='001' WHERE id=%s", (tid,))
    dia = datetime.fromisoformat(str(ato["data_ato"])[:10])
    depois_do_prazo = dia + timedelta(days=6, hours=12)
    with s["db"].connect() as con:
        q = PFS.quadro(con, agora=depois_do_prazo, feriados=set())
    [ficha] = [f for f in q["filas"][0]["selaveis"] if f["ato_id"] == ato["id"]]
    assert ficha["da_automacao"] is True
    assert ficha["vencido"] is True and ficha["prazo"]
    assert [f["ato_id"] for f in q["excecoes"]["segurando_o_retorno"]] == [ato["id"]]
    assert q["vencidos"] == 1
    with s["db"].connect() as con:
        antes = PFS.quadro(con, agora=dia + timedelta(hours=16), feriados=set())
    [ficha] = [f for f in antes["filas"][0]["selaveis"] if f["ato_id"] == ato["id"]]
    assert ficha["vencido"] is False and antes["vencidos"] == 0


def test_quem_sela_segue_a_ordem_do_titular(s):
    with s["db"].connect() as con:
        [admin] = nativo(con).ler("SELECT id FROM users WHERE username='tabeliao'")
    with s["db"].transaction() as con:
        bd = nativo(con)
        bd.escrever("DELETE FROM ge_responsaveis WHERE setor IN ('PROTESTO', 'GESTAO')")
        bd.escrever("INSERT INTO ge_responsaveis (setor, user_id, definido_em, definido_por) "
                    "VALUES ('PROTESTO', %s, '2026-12-16T09:00:00', 'teste')",
                    (int(admin["id"]),))
    with s["db"].connect() as con:
        ordem = PFS.quem_sela(con)
    assert [q["papel"] for q in ordem] == [
        "Escrevente do Protesto", "Substituto do Protesto", "Gestão"]
    assert ordem[0]["nome"] == "MARIO EXEMPLO DOS SANTOS"
    assert ordem[1]["nome"] == "" and ordem[2]["nome"] == ""
    html = s["c"].get(FILA).get_data(as_text=True)
    assert "não cadastrado" in html


def test_o_robo_nao_abre_a_fila_e_leva_403_no_clique(s):
    from conftest import cg_login
    tid = _intimado(s, numero="fila-robo")
    _lavrar(s, tid)
    ato = _ato_do_protesto(s, tid)
    s["db"].create_user("robo_protesto", "Robo do Protesto", SENHA, "USER", eh_robo=1)
    s["db"].set_settings({"modulo_protesto_alcance": "TODOS"})
    robo = s["app"].test_client()
    cg_login(robo, "robo_protesto", SENHA)
    assert robo.get(FILA).status_code == 403     # fora de `rotas_do_robo`
    ficha = robo.get(f"/protesto/{tid}").get_data(as_text=True)
    r = robo.post("/protesto/selar-pendentes",
                  data={"csrf_token": _token(ficha), "ato_id": str(ato["id"]),
                        "voltar": "fila"})
    assert r.status_code == 403
    assert not str(_ato_do_protesto(s, tid)["selo"] or "").strip()


def test_a_fila_nao_esta_na_lista_do_robo():
    assert "protesto_pronto_para_selar" not in RR.ROTAS_PERMITIDAS_AO_ROBO


# ------------------------------------------- PR14: o instrumento depois do selo


def _instrumentos(s, tid) -> list[dict]:
    return _ler(s, "SELECT id, numero, ano FROM pt_instrumentos WHERE titulo_id=%s", (tid,))


def test_o_selo_pela_fila_emite_o_instrumento_que_vai_ao_a3(s):
    from selador_de_bancada import ligar_o_selador
    tid = _intimado(s, numero="a3-1")
    _lavrar(s, tid)
    ato = _ato_do_protesto(s, tid)
    with ligar_o_selador(s, protocolo_pago=False):
        tela = s["c"].get(FILA).get_data(as_text=True)
        r = s["c"].post("/protesto/selar-pendentes",
                        data={"csrf_token": _token(tela), "ato_id": str(ato["id"]),
                              "voltar": "fila"}, follow_redirects=True)
    html = r.get_data(as_text=True)
    [inst] = _instrumentos(s, tid)
    assert "esperam a assinatura com o A3" in html
    assert f'data-a-assinar="{inst["id"]}"' in html
    assert f'data-sem-instrumento="{tid}"' not in html
    [aud] = _ler(s, "SELECT details, user_id FROM audit_logs WHERE action='PROTESTO_INSTRUMENTO' "
                    "AND entity_id=%s", (inst["id"],))
    assert '"depois_do_selo": true' in aud["details"] and aud["user_id"]


def test_o_selo_por_outra_tela_nao_emite_e_a_fila_mostra_o_que_falta(s):
    from selador_de_bancada import ligar_o_selador
    tid = _intimado(s, numero="a3-2")
    _lavrar(s, tid)
    with ligar_o_selador(s, protocolo_pago=False):
        tela = s["c"].get("/protesto/a-protestar").get_data(as_text=True)
        s["c"].post("/protesto/selar-pendentes", data={"csrf_token": _token(tela)})
    assert str(_ato_do_protesto(s, tid)["selo"] or "").strip()
    assert _instrumentos(s, tid) == []            # a tela de sempre não mudou
    fila = s["c"].get(FILA).get_data(as_text=True)
    assert f'data-sem-instrumento="{tid}"' in fila and "data-emitir-depois-do-selo" in fila
    r = s["c"].post("/protesto/instrumentos/emitir-lote",
                    data={"csrf_token": _token(fila), "titulo_id": str(tid),
                          "voltar": FILA})
    assert r.headers["Location"].endswith(FILA)
    assert len(_instrumentos(s, tid)) == 1


def test_a_falha_do_instrumento_nao_desfaz_o_selo(s, monkeypatch):
    import protesto_instrumento as PI
    from selador_de_bancada import ligar_o_selador

    def recusa(*a, **k):
        raise PI.InstrumentoError("falta o modelo de teste")
    monkeypatch.setattr(PI, "emitir_lote", recusa)
    tid = _intimado(s, numero="a3-3")
    _lavrar(s, tid)
    ato = _ato_do_protesto(s, tid)
    with ligar_o_selador(s, protocolo_pago=False):
        tela = s["c"].get(FILA).get_data(as_text=True)
        r = s["c"].post("/protesto/selar-pendentes",
                        data={"csrf_token": _token(tela), "ato_id": str(ato["id"]),
                              "voltar": "fila"}, follow_redirects=True)
    assert "O instrumento não saiu: falta o modelo de teste" in r.get_data(as_text=True)
    assert str(_ato_do_protesto(s, tid)["selo"] or "").strip()
    assert _instrumentos(s, tid) == []
