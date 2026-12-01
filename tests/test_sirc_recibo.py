"""O Recibo de Entrega do SIRC, lido e comparado (30/11/2026)."""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import rc_matricula as RCM                                       # noqa: E402
import sirc_recibo as REC                                        # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-11-30T09:00"


def _mat(termo, tipo="4"):
    return RCM.compor(cns="000000", ano=2026, livro_tipo=tipo, livro=5,
                      folha=290, termo=termo)


def _fmt(m):
    return f"{m[:10]}-{m[10:14]}-{m[14]}-{m[15:20]}-{m[20:23]}-{m[23:30]}-{m[30:]}"


def _linha(m, *, dia="25/11/2026", hora="17:09:35", data="16/11/2026",
           tipo="", envio="Arquivo"):
    return f"{dia} às {hora} {_fmt(m)} {tipo + ' ' if tipo else ''}{data} {envio}"


def _recibo(*linhas, titulo="Inclusões de Registros de Óbito", n=None):
    return "\n".join(["SIRC WEB", "Registros de Óbito", "Inclusões Alterações Exclusões",
                      "9 0 0", f"{titulo}: {len(linhas) if n is None else n}",
                      "Data da Operação Matrícula Data do Registro Tipo de Envio",
                      *linhas, "", "Versão 1.29.1"])


def _pend(m, *, ident=1, onde="rc_assentos", atos=None):
    p = {"id": ident, "assento_id": ident, "onde": onde, "tipo": "OBITO",
         "nome": "EXEMPLO", "data_ato": "2026-11-16", "matricula": m}
    if atos:
        p["atos"] = [{"tipo": "RETIFICACAO", "data_ato": d} for d in atos]
    return p


def test_le_matricula_operacao_hora_e_tipo_de_envio():
    m = _mat(1991)
    r = REC.ler(_recibo(_linha(m)))
    assert r["avisos"] == []
    o = r["operacoes"][0]
    assert (o["operacao"], o["alvo"], o["matricula"], o["quando"], o["data"],
            o["envio"]) == (REC.INCLUSAO, REC.REGISTRO, m,
                            "2026-11-25T17:09:35", "2026-11-16", "Arquivo")


def test_pagina_incompleta_avisa():
    r = REC.ler(_recibo(_linha(_mat(1991)), n=12))
    assert len(r["avisos"]) == 1 and "12" in r["avisos"][0]


def test_texto_que_nao_e_recibo_avisa_e_nao_prova_nada():
    r = REC.ler("qualquer coisa")
    assert r["operacoes"] == [] and r["avisos"]
    assert REC.comparar([_pend(_mat(1))], r)["provadas"] == []


def test_a_linha_fora_de_secao_nao_conta():
    assert REC.ler(_linha(_mat(1991)))["operacoes"] == []


def test_a_data_que_nao_existe_nao_conta():
    assert REC.ler(_recibo(_linha(_mat(1991), data="31/02/2026")))["operacoes"] == []


def test_so_a_matricula_do_recibo_e_provada():
    a, b = _mat(1991), _mat(1992)
    c = REC.comparar([_pend(a, ident=1), _pend(b, ident=2)], REC.ler(_recibo(_linha(a))))
    assert [x["referencia"] for x in c["provadas"]] == ["rc_assentos:1:2026-11-16"]
    assert [x["matricula"] for x in c["ausentes"]] == [b]


def test_a_inclusao_do_registro_nao_prova_o_ato():
    m = _mat(1991)
    c = REC.comparar([_pend(m, onde="rc_atos", atos=["2026-11-20"])],
                     REC.ler(_recibo(_linha(m))))
    assert c["provadas"] == [] and len(c["ausentes"]) == 1


def test_a_alteracao_do_registro_sozinha_nao_prova_o_ato():
    m = _mat(1991)
    texto = _recibo(_linha(m), titulo="Alterações de Registros de Óbito")
    c = REC.comparar([_pend(m, onde="rc_atos", atos=["2026-11-16"])], REC.ler(texto))
    assert c["provadas"] == []


def test_o_ato_se_prova_pela_secao_dele_e_pela_data():
    m = _mat(1991)
    titulo = "Inclusões de Anotações, Averbações e Retificações"
    linha = _linha(m, data="10/11/2026", tipo="Retificação", envio="Online")
    recibo = REC.ler(_recibo(linha, titulo=titulo))
    certo = REC.comparar([_pend(m, onde="rc_atos", atos=["2026-11-10"])], recibo)
    assert [x["referencia"] for x in certo["provadas"]] == ["rc_atos:1:2026-11-10"]
    errado = REC.comparar([_pend(m, onde="rc_atos", atos=["2026-11-09"])], recibo)
    assert errado["provadas"] == []
    # O ato não prova a inclusão do registro.
    assert REC.comparar([_pend(m)], recibo)["provadas"] == []


def test_dois_atos_pendentes_exigem_as_duas_datas():
    m = _mat(1991)
    titulo = "Inclusões de Anotações, Averbações e Retificações"
    um = REC.ler(_recibo(_linha(m, data="10/11/2026", tipo="Averbação"), titulo=titulo))
    p = _pend(m, onde="rc_atos", atos=["2026-11-10", "2026-11-12"])
    assert REC.comparar([p], um)["provadas"] == []


def test_exclusao_da_matricula_nao_baixa():
    m = _mat(1991)
    texto = _recibo(_linha(m)) + "\n" + _recibo(
        _linha(m, dia="26/11/2026"), titulo="Exclusões de Registros de Óbito")
    c = REC.comparar([_pend(m)], REC.ler(texto))
    assert c["provadas"] == [] and "exclusão" in c["a_conferir"][0]["motivo"]


def test_matricula_repetida_na_fila_nao_baixa():
    m = _mat(1991)
    c = REC.comparar([_pend(m, ident=1), _pend(m, ident=2)], REC.ler(_recibo(_linha(m))))
    assert c["provadas"] == [] and len(c["a_conferir"]) == 2


def test_pendencia_sem_matricula_nao_casa():
    c = REC.comparar([_pend("")], REC.ler(_recibo(_linha(_mat(1991)))))
    assert c["provadas"] == [] and len(c["ausentes"]) == 1


# ------------------------------------------------------------------ a tela


def _token(html):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)[1]


def _casa(cg_casa, *, papel="ADMIN", termo=1991):
    cg_casa["db"].create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, papel)
    c = cg_casa["cliente"]
    c.post("/login", data={"username": "mario", "password": SENHA,
                           "csrf_token": _token(c.get("/login").get_data(as_text=True))},
           follow_redirects=True)
    m = _mat(termo)
    con = sqlite3.connect(cg_casa["banco"])
    with con:
        con.execute(
            """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato,
                   data_fato, situacao, origem, criado_em, matricula)
               VALUES ('RC_C','OBITO',?,'PESSOA DA FILA','2026-11-16','2026-11-15',
                       'ATIVO','SISTEMA',?,?)""", (termo, AGORA, m))
    return c, m


def _envios(cg_casa):
    con = sqlite3.connect(cg_casa["banco"])
    con.row_factory = sqlite3.Row
    if not con.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='ge_envios'"
                       ).fetchone()[0]:
        return []
    return con.execute("SELECT * FROM ge_envios").fetchall()


def test_conferir_mostra_e_nao_grava(cg_casa):
    c, m = _casa(cg_casa)
    tela = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    r = c.post("/administrativo/gestor/envios/sirc-recibo",
               data={"csrf_token": _token(tela), "texto": _recibo(_linha(m))})
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "PESSOA DA FILA" in html and _fmt(m) in html
    assert _envios(cg_casa) == []


def test_confirmar_grava_so_o_marcado_com_a_hora_do_sirc(cg_casa):
    c, m = _casa(cg_casa)
    tela = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    con = sqlite3.connect(cg_casa["banco"])
    ident = con.execute("SELECT id FROM rc_assentos WHERE matricula=?", (m,)).fetchone()[0]
    ref = f"rc_assentos:{ident}:2026-11-16"
    for marcadas in ([], ["rc_assentos:999999:2026-11-16"]):
        c.post("/administrativo/gestor/envios/sirc-recibo/confirmar",
               data={"csrf_token": _token(tela), "texto": _recibo(_linha(m)),
                     "referencia": marcadas}, follow_redirects=True)
    assert _envios(cg_casa) == []
    c.post("/administrativo/gestor/envios/sirc-recibo/confirmar",
           data={"csrf_token": _token(tela), "texto": _recibo(_linha(m)),
                 "referencia": [ref]}, follow_redirects=True)
    linhas = _envios(cg_casa)
    assert len(linhas) == 1
    assert (linhas[0]["central"], linhas[0]["referencia"], linhas[0]["enviado_em"]) == (
        "SIRC", ref, "2026-11-25T17:09:35")
    assert m in re.sub(r"\D", "", linhas[0]["protocolo"])


def test_confirmar_refaz_a_conta_e_recusa_o_que_o_recibo_nao_prova(cg_casa):
    """O formulário pode vir alterado: quem decide é o texto do recibo."""
    c, m = _casa(cg_casa)
    tela = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    con = sqlite3.connect(cg_casa["banco"])
    ident = con.execute("SELECT id FROM rc_assentos WHERE matricula=?", (m,)).fetchone()[0]
    c.post("/administrativo/gestor/envios/sirc-recibo/confirmar",
           data={"csrf_token": _token(tela), "texto": _recibo(_linha(_mat(7777))),
                 "referencia": [f"rc_assentos:{ident}:2026-11-16"]},
           follow_redirects=True)
    assert _envios(cg_casa) == []


def test_confirmar_de_novo_nao_grava_duas_vezes(cg_casa):
    c, m = _casa(cg_casa)
    tela = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    con = sqlite3.connect(cg_casa["banco"])
    ident = con.execute("SELECT id FROM rc_assentos WHERE matricula=?", (m,)).fetchone()[0]
    for _ in range(2):
        c.post("/administrativo/gestor/envios/sirc-recibo/confirmar",
               data={"csrf_token": _token(tela), "texto": _recibo(_linha(m)),
                     "referencia": [f"rc_assentos:{ident}:2026-11-16"]},
               follow_redirects=True)
    assert len(_envios(cg_casa)) == 1


def test_o_auditor_nao_confirma(cg_casa):
    c, m = _casa(cg_casa, papel="AUDITOR")
    tela = c.get("/administrativo/gestor/envios").get_data(as_text=True)
    con = sqlite3.connect(cg_casa["banco"])
    ident = con.execute("SELECT id FROM rc_assentos WHERE matricula=?", (m,)).fetchone()[0]
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', tela)
    c.post("/administrativo/gestor/envios/sirc-recibo/confirmar",
           data={"csrf_token": token[1] if token else "", "texto": _recibo(_linha(m)),
                 "referencia": [f"rc_assentos:{ident}:2026-11-16"]})
    assert _envios(cg_casa) == []
