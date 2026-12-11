"""O regime de bens do acervo na tela de corrigir o assento — T061, 11/12/2026.

O acervo gravou o regime em texto livre («COMUNHÃO PARCIAL DE BENS»,
«COMUNHÃO DE BENS», «OUTROS»…), e o <select> da tela só marcava o código de
`hc_schema.REGIMES`. Nada ficava marcado, o formulário mandava vazio e salvar
qualquer outra correção da ficha apagava o regime.

O QUE ESTES TESTES GUARDAM
    **O texto que a régua da CRC resolve aparece marcado pelo código.**
    **O que ela não resolve aparece como opção própria**, com o valor como
    está, marcado.
    **Salvar sem tocar no regime não muda nem audita `regime_bens`** — o texto
    do acervo fica como estava, e não vira código sem pedido.
    **Trocar de propósito grava o código**, e «— não informado —» limpa.

Valores e nomes fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import glob
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import hc_schema as HC                                           # noqa: E402
import rc_assento as RC                                          # noqa: E402
from test_rcpn_editar_ficha import (                             # noqa: E402
    AGORA, EXTENSO, SENHA, SV, _token, banco)
from test_testemunha_fantasma_20261009 import _Formularios       # noqa: E402

MOTIVO = "Conferido no livro de papel de exemplo"


# ------------------------------------------------------------ a régua

@pytest.mark.parametrize("gravado, codigo", [
    ("COMUNHÃO PARCIAL DE BENS", "COMUNHAO_PARCIAL"),
    ("Comunhão Parcial", "COMUNHAO_PARCIAL"),
    ("comunhao_parcial", "COMUNHAO_PARCIAL"),
    ("  Comunhão   Parcial de Bens ", "COMUNHAO_PARCIAL"),
    ("COMUNHÃO UNIVERSAL DE BENS", "COMUNHAO_UNIVERSAL"),
    ("Separação de Bens", "SEPARACAO_TOTAL"),
    ("Separação total", "SEPARACAO_TOTAL"),
    ("separação obrigatória de bens", "SEPARACAO_OBRIGATORIA"),
    ("PARTICIPACAO_FINAL", "PARTICIPACAO_FINAL"),
    ("COMUNHÃO DE BENS", None),      # parcial ou universal? não se adivinha
    ("Comunhão de bens", None),
    ("OUTROS", None),
    ("", None),
    (None, None),
])
def test_o_codigo_do_regime_do_acervo(gravado, codigo):
    assert RC.codigo_do_regime(gravado) == codigo


def test_na_tela_o_texto_resolvido_marca_o_codigo():
    opcoes, marcado = RC.regime_na_tela(
        "COMUNHÃO PARCIAL DE BENS", HC.REGIMES,
        gravado="COMUNHÃO PARCIAL DE BENS")
    assert marcado == "COMUNHAO_PARCIAL"
    assert opcoes == HC.REGIMES


def test_na_tela_o_texto_ambiguo_vira_opcao_propria_marcada():
    opcoes, marcado = RC.regime_na_tela(
        "COMUNHÃO DE BENS", HC.REGIMES, gravado="COMUNHÃO DE BENS")
    assert marcado == "COMUNHÃO DE BENS"
    assert list(opcoes)[0] == "COMUNHÃO DE BENS"
    assert opcoes["COMUNHÃO DE BENS"] == "COMUNHÃO DE BENS — como está no acervo"
    assert all(opcoes[c] == HC.REGIMES[c] for c in HC.REGIMES)


def test_na_tela_a_opcao_do_acervo_fica_quando_a_pessoa_escolheu_outra():
    """A tela volta com erro depois de a pessoa trocar o regime: a escolha
    dela vem marcada, e o valor do acervo continua na lista."""
    opcoes, marcado = RC.regime_na_tela(
        "COMUNHAO_UNIVERSAL", HC.REGIMES, gravado="OUTROS")
    assert marcado == "COMUNHAO_UNIVERSAL"
    assert "OUTROS" in opcoes


def test_na_tela_o_codigo_e_o_vazio_seguem_como_sempre():
    assert RC.regime_na_tela("SEPARACAO_TOTAL", HC.REGIMES) == (
        HC.REGIMES, "SEPARACAO_TOTAL")
    assert RC.regime_na_tela("", HC.REGIMES) == (HC.REGIMES, "")
    assert RC.regime_na_tela(None, HC.REGIMES) == (HC.REGIMES, "")


# ------------------------------------------------- corrigir_informacoes

def _casamento_do_acervo(con, regime: str | None) -> int:
    aid = RC.lavrar_assento(
        con, especie="CASAMENTO", nome="NUBENTE UM EXEMPLO E NUBENTE DOIS EXEMPLO",
        sv=SV, agora=AGORA, data_extenso=EXTENSO, data_fato="1999-05-10",
        origem="EOFICIO", origem_chave="ACERVO-REGIME-T061",
        dados={}, usuario="carga",
        pessoas=[{"papel": "NUBENTE1", "nome": "NUBENTE UM EXEMPLO", "sexo": "M"},
                 {"papel": "NUBENTE2", "nome": "NUBENTE DOIS EXEMPLO",
                  "sexo": "F"}])["assento_id"]
    con.execute("UPDATE rc_assentos SET regime_bens=? WHERE id=?", (regime, aid))
    con.commit()
    return aid


def _regime(con, aid):
    return con.execute("SELECT regime_bens FROM rc_assentos WHERE id=?",
                       (aid,)).fetchone()[0]


@pytest.mark.parametrize("gravado, da_tela", [
    ("COMUNHÃO PARCIAL DE BENS", "COMUNHAO_PARCIAL"),   # a tela marcou o código
    ("Separação de Bens", "SEPARACAO_TOTAL"),
    ("COMUNHÃO DE BENS", "COMUNHÃO DE BENS"),           # a opção própria
    ("OUTROS", "OUTROS"),
    ("COMUNHÃO DE BENS ", "COMUNHÃO DE BENS"),          # espaço nas pontas
])
def test_salvar_sem_tocar_nao_muda_nem_lista_o_regime(gravado, da_tela):
    con = banco()
    aid = _casamento_do_acervo(con, gravado)
    r = RC.corrigir_informacoes(con, aid, motivo=MOTIVO, agora=AGORA,
                                teor="Texto do termo conferido no livro.",
                                regime_bens=da_tela)
    con.commit()
    assert "regime_bens" not in r["campos"]
    assert _regime(con, aid) == gravado


def test_so_o_regime_igual_e_nada_foi_alterado():
    con = banco()
    aid = _casamento_do_acervo(con, "Comunhão Parcial")
    with pytest.raises(RC.RcError, match="Nada foi alterado"):
        RC.corrigir_informacoes(con, aid, motivo=MOTIVO, agora=AGORA,
                                regime_bens="COMUNHAO_PARCIAL")
    assert _regime(con, aid) == "Comunhão Parcial"


@pytest.mark.parametrize("gravado", ["COMUNHÃO DE BENS", "COMUNHÃO PARCIAL DE BENS"])
def test_trocar_de_proposito_grava_o_codigo(gravado):
    con = banco()
    aid = _casamento_do_acervo(con, gravado)
    r = RC.corrigir_informacoes(con, aid, motivo=MOTIVO, agora=AGORA,
                                regime_bens="COMUNHAO_UNIVERSAL")
    con.commit()
    assert "regime_bens" in r["campos"]
    assert r["mudancas"]["regime_bens"] == {"de": gravado,
                                            "para": "COMUNHAO_UNIVERSAL"}
    assert _regime(con, aid) == "COMUNHAO_UNIVERSAL"


def test_nao_informado_de_proposito_limpa():
    con = banco()
    aid = _casamento_do_acervo(con, "OUTROS")
    r = RC.corrigir_informacoes(con, aid, motivo=MOTIVO, agora=AGORA,
                                regime_bens="")
    con.commit()
    assert "regime_bens" in r["campos"]
    assert _regime(con, aid) is None


# ------------------------------------------------------------- a tela

@pytest.fixture()
def casa(tmp_path):
    from app import create_app
    from database import Database

    dados = tmp_path / "dados"
    dados.mkdir()
    app = create_app({"DATA_DIR": str(dados)})
    caminho = Path(glob.glob(f"{dados}/*.sqlite3")[0])
    Database(caminho).create_user(
        "tabeliao", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    client = app.test_client()
    client.post("/login", data={
        "username": "tabeliao", "password": SENHA,
        "csrf_token": _token(client.get("/login").get_data(as_text=True)),
    }, follow_redirects=True)
    return client, caminho


def _con(caminho):
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    return con


def _na_casa(caminho, regime: str) -> int:
    con = _con(caminho)
    try:
        return _casamento_do_acervo(con, regime)
    finally:
        con.close()


def _select_do_regime(html: str) -> str:
    achado = re.search(r'<select name="regime_bens">.*?</select>', html, re.S)
    assert achado, "a tela não tem o regime"
    return achado.group(0)


def _como_o_navegador(html: str, **trocar) -> dict:
    p = _Formularios()
    p.feed(html)
    form = next(f for f in p.forms if any(n == "motivo" for n, _ in f["campos"]))
    envio: dict = {}
    for nome, valor in form["campos"]:
        envio.setdefault(nome, valor)
    envio.update(motivo=MOTIVO, **trocar)
    return envio


def _auditados(caminho) -> list[str]:
    con = _con(caminho)
    linhas = con.execute("SELECT * FROM audit_logs").fetchall()
    con.close()
    return [json.dumps(dict(x), default=str, ensure_ascii=False)
            for x in linhas
            if "RCPN_ASSENTO_CORRIGIDO" in json.dumps(dict(x), default=str)]


def test_a_tela_marca_o_codigo_do_texto_resolvido(casa):
    client, caminho = casa
    aid = _na_casa(caminho, "COMUNHÃO PARCIAL DE BENS")
    sel = _select_do_regime(client.get(f"/rcpn/{aid}/editar").get_data(as_text=True))
    assert re.search(r'value="COMUNHAO_PARCIAL"\s+selected', sel)
    assert "como está no acervo" not in sel


def test_a_tela_mostra_o_texto_ambiguo_como_opcao_propria(casa):
    client, caminho = casa
    aid = _na_casa(caminho, "COMUNHÃO DE BENS")
    sel = _select_do_regime(client.get(f"/rcpn/{aid}/editar").get_data(as_text=True))
    assert re.search(r'value="COMUNHÃO DE BENS"\s+selected', sel)
    assert "COMUNHÃO DE BENS — como está no acervo" in sel
    assert sel.count("selected") == 1


@pytest.mark.parametrize("gravado", ["COMUNHÃO PARCIAL DE BENS", "COMUNHÃO DE BENS"])
def test_salvar_pela_tela_sem_tocar_no_regime_nao_muda_nem_audita(casa, gravado):
    client, caminho = casa
    aid = _na_casa(caminho, gravado)
    html = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    client.post(f"/rcpn/{aid}/editar",
                data=_como_o_navegador(html, teor="Texto do termo conferido."),
                follow_redirects=True)
    con = _con(caminho)
    assert _regime(con, aid) == gravado
    teor = con.execute("SELECT teor FROM rc_assentos WHERE id=?",
                       (aid,)).fetchone()[0]
    con.close()
    assert teor == "Texto do termo conferido."          # a correção gravou
    auditados = _auditados(caminho)
    assert len(auditados) == 1
    assert "regime_bens" not in auditados[0]


def test_trocar_pela_tela_grava_o_codigo_e_audita(casa):
    client, caminho = casa
    aid = _na_casa(caminho, "COMUNHÃO DE BENS")
    html = client.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    client.post(f"/rcpn/{aid}/editar",
                data=_como_o_navegador(html, regime_bens="COMUNHAO_PARCIAL"),
                follow_redirects=True)
    con = _con(caminho)
    assert _regime(con, aid) == "COMUNHAO_PARCIAL"
    con.close()
    auditados = _auditados(caminho)
    assert len(auditados) == 1 and "regime_bens" in auditados[0]
