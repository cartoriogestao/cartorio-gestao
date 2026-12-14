"""Corrigir o resumo (`fundamento`) de averbação já lavrada — T067-D, 11/12/2026.

A averbação de retificação (Art. 110, erro material) tem dois textos: o teor,
que vai ao livro, e o resumo em `rc_atos.fundamento`, que vai ao SIRC como
complemento do ato. Um resumo saiu com erro de digitação e o teor, certo, e
nenhuma tela corrigia o resumo depois de lavrado.

O QUE ESTES TESTES GUARDAM
    **O ADMIN e o MANAGER corrigem pela ficha, e a auditoria leva o texto de
    antes e o de depois.**
    **Sem motivo, não grava** — nem com texto vazio, nem acima de
    `LIMITE_DO_FUNDAMENTO`.
    **O USER e o AUDITOR não corrigem**: a rota é 403 e a ficha não mostra o
    formulário.
    **Só o resumo muda**: o teor, o selo e a data ficam como estavam.
    **O SIRC passa a ler o texto novo** (`sirc_alteracao_acervo.atos_do_assento`
    e o complemento de `sirc_remessa._bloco_dos_atos`).

Nomes e textos fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC                                          # noqa: E402
import rc_corrigir_fundamento as RCFUND                          # noqa: E402
import sirc_alteracao_acervo as SAA                              # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from bd_nativo import banco                                      # noqa: E402
from conftest import cg_login                                    # noqa: E402
from rc_averbacao_modelos import LIMITE_DO_FUNDAMENTO            # noqa: E402

AGORA = "2026-09-08T12:00:00"
EXTENSO = "oito dias do mes de setembro do ano de dois mil e vinte e seis"
SV = {
    "unit_name": "SERVENTIA EXTRAJUDICIAL DO OFICIO UNICO DE CIDADE EXEMPLO",
    "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
    "serventia_titulo": "Tabeliao e Oficial de Registro",
    "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
}
SENHA = "Senha#12345"

TEOR = ("Averbo, nos termos do art. 110 da Lei 6.015/1973, a retificação do nome "
        "da genitora, para constar «ANA EXEMPLO SOUZA», ao invés de «ANA "
        "EXEMPLO».")
ERRADO = ("Art. 110 da Lei 6.015/1973 - erro material: O NOME DA GENITORA "
          "(de “ANA EXEMPLO” para “ANA EXEMPLO SOUZX”)")
CERTO = ("Art. 110 da Lei 6.015/1973 - erro material: O NOME DA GENITORA "
         "(de “ANA EXEMPLO” para “ANA EXEMPLO SOUZA”)")
MOTIVO = "Erro de digitação no resumo; o teor está certo"


# ------------------------------------------------------------ o cenário

def _lavrar(db, *, tipo: str = "AVERBACAO", selo: str | None = "SELO-EXEMPLO-1"
            ) -> tuple[int, int]:
    """Um nascimento com uma averbação (ou retificação) de resumo errado."""
    with db.transaction() as con:
        aid = RC.lavrar_assento(
            con, especie="NASCIMENTO", nome="CRIANCA EXEMPLO DA SILVA", sv=SV,
            agora=AGORA, data_extenso=EXTENSO, data_fato="1990-01-15",
            origem="EOFICIO", origem_chave=f"ACERVO-T067D-{tipo}",
            dados={"sexo": "M"}, usuario="carga",
            pessoas=[{"papel": "REGISTRADO", "nome": "CRIANCA EXEMPLO DA SILVA",
                      "sexo": "M"},
                     {"papel": "MAE", "nome": "ANA EXEMPLO SOUZA"},
                     {"papel": "PAI", "nome": "JOSE EXEMPLO DA SILVA"}],
            termo_dados={"local_fato_nome": "Hospital Exemplo"})["assento_id"]
        if tipo == "RETIFICACAO":
            r = RC.retificar(con, aid, teor=TEOR, fundamento=ERRADO,
                             agora="2026-10-01T10:00:00")
        else:
            r = RC.averbar(con, aid, teor=TEOR, fundamento=ERRADO,
                           agora="2026-10-01T10:00:00", natureza="retificacao")
        ato_id = int(r["ato_id"])
        if selo:
            banco(con).escrever("UPDATE rc_atos SET selo = %s WHERE id = %s",
                                (selo, ato_id))
    return int(aid), ato_id


def _ato(db, ato_id: int) -> dict:
    with db.connect() as con:
        return dict(banco(con).um("SELECT * FROM rc_atos WHERE id = %s",
                                  (int(ato_id),)))


def _auditados(db) -> list[dict]:
    with db.connect() as con:
        linhas = banco(con).ler(
            "SELECT * FROM audit_logs WHERE action = 'RCPN_FUNDAMENTO_CORRIGIDO' "
            "ORDER BY id")
    return [dict(x) for x in linhas]


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "csrf ausente"
    return achado.group(1)


def _logado(casa, papel: str):
    login = f"pessoa_{papel.lower()}"
    casa["db"].create_user(login, f"PESSOA {papel} EXEMPLO", SENHA, papel)
    cg_login(casa["c"], login, SENHA)
    return casa["c"]


def _corrigir_pela_ficha(c, assento_id: int, ato_id: int, **form):
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    return c.post(f"/rcpn/ato/{ato_id}/fundamento",
                  data={"csrf_token": _token(ficha), **form},
                  follow_redirects=True)


# --------------------------------------------------------------- a tela

@pytest.mark.parametrize("papel", ["ADMIN", "MANAGER"])
def test_corrige_pela_ficha_e_audita_antes_e_depois(cg_casa, papel):
    db = cg_casa["db"]
    aid, ato_id = _lavrar(db)
    antes = _ato(db, ato_id)
    c = _logado(cg_casa, papel)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f"/rcpn/ato/{ato_id}/fundamento" in ficha
    assert f'data-corrigir-fundamento="{ato_id}"' in ficha

    r = _corrigir_pela_ficha(c, aid, ato_id, fundamento=CERTO, motivo=MOTIVO)
    assert r.status_code == 200
    assert "Resumo do ato corrigido" in r.get_data(as_text=True)

    depois = _ato(db, ato_id)
    assert depois["fundamento"] == CERTO
    for coluna in ("teor", "selo", "data_ato", "tipo", "assento_id", "natureza"):
        assert depois[coluna] == antes[coluna], coluna

    auditados = _auditados(db)
    assert len(auditados) == 1
    linha = auditados[0]
    assert linha["entity_type"] == "rc_atos" and int(linha["entity_id"]) == ato_id
    detalhe = json.loads(linha["details"])
    assert detalhe["de"] == ERRADO
    assert detalhe["para"] == CERTO
    assert detalhe["motivo"] == MOTIVO
    assert int(detalhe["assento_id"]) == aid


@pytest.mark.parametrize("motivo", ["", "   ", "curto"])
def test_sem_motivo_nao_grava_nem_audita(cg_casa, motivo):
    db = cg_casa["db"]
    aid, ato_id = _lavrar(db)
    c = _logado(cg_casa, "ADMIN")
    r = _corrigir_pela_ficha(c, aid, ato_id, fundamento=CERTO, motivo=motivo)
    assert "pelo menos dez letras" in r.get_data(as_text=True)
    assert _ato(db, ato_id)["fundamento"] == ERRADO
    assert _auditados(db) == []


@pytest.mark.parametrize("papel", ["USER", "AUDITOR"])
def test_papel_sem_permissao_e_recusado(cg_casa, papel):
    db = cg_casa["db"]
    aid, ato_id = _lavrar(db)
    c = _logado(cg_casa, papel)
    ficha = c.get(f"/rcpn/{aid}").get_data(as_text=True)
    assert f"/rcpn/ato/{ato_id}/fundamento" not in ficha
    r = c.post(f"/rcpn/ato/{ato_id}/fundamento",
               data={"csrf_token": _token(ficha), "fundamento": CERTO,
                     "motivo": MOTIVO})
    assert r.status_code == 403
    assert _ato(db, ato_id)["fundamento"] == ERRADO
    assert _auditados(db) == []


def test_ato_que_nao_existe_e_404(cg_casa):
    c = _logado(cg_casa, "ADMIN")
    ficha = c.get("/").get_data(as_text=True)
    r = c.post("/rcpn/ato/999999/fundamento",
               data={"csrf_token": _token(ficha), "fundamento": CERTO,
                     "motivo": MOTIVO})
    assert r.status_code == 404


# ------------------------------------------------------------ as regras

def test_so_o_fundamento_muda_no_ato(cg_casa):
    db = cg_casa["db"]
    _aid, ato_id = _lavrar(db)
    antes = _ato(db, ato_id)
    with db.transaction() as con:
        r = RCFUND.corrigir_fundamento(con, ato_id, fundamento=CERTO,
                                       motivo=MOTIVO, usuario="mario")
    assert r["de"] == ERRADO and r["para"] == CERTO
    depois = _ato(db, ato_id)
    mudou = {k for k in antes if antes[k] != depois[k]}
    assert mudou == {"fundamento"}


@pytest.mark.parametrize("texto", ["", "   \n "])
def test_recusa_resumo_vazio(cg_casa, texto):
    db = cg_casa["db"]
    _aid, ato_id = _lavrar(db)
    with pytest.raises(RC.RcError, match="branco"):
        with db.transaction() as con:
            RCFUND.corrigir_fundamento(con, ato_id, fundamento=texto,
                                       motivo=MOTIVO)
    assert _ato(db, ato_id)["fundamento"] == ERRADO


def test_respeita_o_limite_do_fundamento(cg_casa):
    db = cg_casa["db"]
    _aid, ato_id = _lavrar(db)
    with pytest.raises(RC.RcError, match="limite"):
        with db.transaction() as con:
            RCFUND.corrigir_fundamento(
                con, ato_id, fundamento="X" * (LIMITE_DO_FUNDAMENTO + 1),
                motivo=MOTIVO)
    assert _ato(db, ato_id)["fundamento"] == ERRADO
    no_limite = "Y" * LIMITE_DO_FUNDAMENTO
    with db.transaction() as con:
        RCFUND.corrigir_fundamento(con, ato_id, fundamento=no_limite,
                                   motivo=MOTIVO)
    assert _ato(db, ato_id)["fundamento"] == no_limite


def test_resumo_igual_nao_e_correcao(cg_casa):
    db = cg_casa["db"]
    _aid, ato_id = _lavrar(db)
    with pytest.raises(RC.RcError, match="Nada foi alterado"):
        with db.transaction() as con:
            RCFUND.corrigir_fundamento(con, ato_id, fundamento=f"  {ERRADO} ",
                                       motivo=MOTIVO)


def test_o_registro_nao_se_corrige_por_aqui(cg_casa):
    db = cg_casa["db"]
    aid, _ato_id = _lavrar(db)
    with db.connect() as con:
        registro = banco(con).um(
            "SELECT id FROM rc_atos WHERE assento_id = %s AND tipo = 'REGISTRO'",
            (aid,))
    if not registro:
        pytest.skip("o assento do acervo não tem ato de registro")
    with pytest.raises(RC.RcError, match="averbação ou de retificação"):
        with db.transaction() as con:
            RCFUND.corrigir_fundamento(con, int(registro["id"]),
                                       fundamento=CERTO, motivo=MOTIVO)


def test_a_retificacao_tambem_se_corrige(cg_casa):
    db = cg_casa["db"]
    _aid, ato_id = _lavrar(db, tipo="RETIFICACAO")
    with db.transaction() as con:
        RCFUND.corrigir_fundamento(con, ato_id, fundamento=CERTO, motivo=MOTIVO)
    assert _ato(db, ato_id)["fundamento"] == CERTO


def test_assento_cancelado_nao_se_corrige(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _lavrar(db)
    with db.transaction() as con:
        banco(con).escrever(
            "UPDATE rc_assentos SET situacao = 'CANCELADO' WHERE id = %s", (aid,))
    with pytest.raises(RC.RcError, match="ativo"):
        with db.transaction() as con:
            RCFUND.corrigir_fundamento(con, ato_id, fundamento=CERTO,
                                       motivo=MOTIVO)
    assert _ato(db, ato_id)["fundamento"] == ERRADO


# ----------------------------------------------------------------- o SIRC

def test_o_sirc_passa_a_ler_o_resumo_novo(cg_casa):
    db = cg_casa["db"]
    aid, ato_id = _lavrar(db)
    with db.connect() as con:
        antes = SIRC._bloco_dos_atos("NASCIMENTO", SAA.atos_do_assento(con, aid))
    assert "SOUZX" in antes
    with db.transaction() as con:
        RCFUND.corrigir_fundamento(con, ato_id, fundamento=CERTO, motivo=MOTIVO)
    with db.connect() as con:
        atos = SAA.atos_do_assento(con, aid)
        bloco = SIRC._bloco_dos_atos("NASCIMENTO", atos)
    assert [a["fundamento"] for a in atos if int(a["id"]) == ato_id] == [CERTO]
    assert "SOUZX" not in bloco
    assert "ANA EXEMPLO SOUZA" in bloco
