"""A IDADE NA OCASIÃO DO FATO NA TELA «EDITAR INFORMAÇÕES» (T081, 15/12/2026).

O que se mediu ao editar fichas importadas:

1. a idade da filiação veio do sistema antigo como texto («18 (dezoito) anos»,
   «(34) anos», «99 anos», «99[?] anos»), e o `pattern="[0-9]{1,3}"` do campo
   fazia o navegador travar o «Salvar» da ficha inteira;
2. salvar gravava «0» na idade do registrado, que estava vazia (auditoria:
   null → "0"): a conta da idade, com a data de nascimento igual à do fato.

A regra agora: o texto do acervo que volta igual fica como está; a idade
digitada se confere no servidor (número de 0 a 150); e o campo vazio continua
vazio — a correção não calcula idade.

Os testes de tela mandam o formulário COMO O NAVEGADOR MANDA (o leitor do T061),
e conferem o `pattern` que o navegador aplicaria.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_rcpn_editar_sem_mexer_t061 import (  # noqa: E402
    AGORA, EXTENSO, SV, _auditorias, _foto, _o_que_o_navegador_manda)

MOTIVO = "Conferência da ficha importada com o livro de papel."
DATA_FATO = "1990-03-01"
LEGADAS = ["18 (dezoito) anos", "(34) anos", "99 anos", "99[?] anos"]


def _assento(db, *, idade_mae, idade_pai="30", chave="ACERVO-T081-1",
             data_nascimento_mae=None) -> int:
    """Nascimento do acervo: o registrado com a data de nascimento igual à do
    fato e sem idade; a mãe com a idade como veio; o pai com número."""
    with db.transaction() as con:
        r = RC.lavrar_assento(
            con, especie="NASCIMENTO", nome="FULANO EXEMPLO", sv=SV, agora=AGORA,
            data_extenso=EXTENSO, data_fato=DATA_FATO, origem="EOFICIO",
            origem_chave=chave, dados={"sexo": "M"}, usuario="carga",
            pessoas=[
                {"papel": "REGISTRADO", "nome": "FULANO EXEMPLO", "sexo": "M"},
                {"papel": "MAE", "nome": "BEATRIZ EXEMPLO"},
                {"papel": "PAI", "nome": "MARIO EXEMPLO"},
            ],
            termo_dados={"local_fato_nome": "Maternidade Exemplo"})
        aid = int(r["assento_id"])
        bd = banco(con)
        bd.escrever("UPDATE rc_assentos SET cor_raca=%s, numero=%s, livro_volume=%s "
                    "WHERE id=%s", ("PARDA", 1222, "A-9", aid))
        bd.escrever("UPDATE rc_atos SET folha=%s, rotulo=%s WHERE assento_id=%s "
                    "AND tipo='REGISTRO'", (55, "55", aid))
        bd.escrever("UPDATE rc_pessoas SET data_nascimento=%s, idade_no_fato=NULL "
                    "WHERE assento_id=%s AND papel='REGISTRADO'", (DATA_FATO, aid))
        bd.escrever("UPDATE rc_pessoas SET idade_no_fato=%s, data_nascimento=%s "
                    "WHERE assento_id=%s AND papel='MAE'",
                    (idade_mae, data_nascimento_mae, aid))
        bd.escrever("UPDATE rc_pessoas SET idade_no_fato=%s "
                    "WHERE assento_id=%s AND papel='PAI'", (idade_pai, aid))
    return aid


def _idades(db, aid: int) -> dict:
    with db.connect() as con:
        return {p["papel"]: p["idade_no_fato"] for p in banco(con).ler(
            "SELECT papel, idade_no_fato FROM rc_pessoas WHERE assento_id=%s", (aid,))}


def _campo_da_idade(html: str, prefixo: str) -> str:
    m = re.search(r'<input name="%s_idade_no_fato"[^>]*>' % re.escape(prefixo), html)
    assert m, f"a tela não desenhou a idade de {prefixo}"
    return m.group(0)


def _o_navegador_deixa_salvar(html: str) -> bool:
    """O que a validação do navegador faria: todo campo com `pattern` e valor
    tem de casar com ele por inteiro (o `pattern` do HTML é ancorado)."""
    for tag in re.findall(r"<input[^>]*>", html):
        pat = re.search(r'pattern="([^"]*)"', tag)
        val = re.search(r'value="([^"]*)"', tag)
        if pat and val and val.group(1) and not re.fullmatch(pat.group(1), val.group(1)):
            return False
    return True


def _salvar(cliente, aid: int, **trocar) -> str:
    html = cliente.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    form = _o_que_o_navegador_manda(html)
    form.update(motivo=MOTIVO, **trocar)
    r = cliente.post(f"/rcpn/{aid}/editar", data=form, follow_redirects=True)
    assert r.status_code == 200
    return r.get_data(as_text=True)


# ------------------------------------------------------------ defeito 1

@pytest.mark.parametrize("legada", LEGADAS)
def test_a_idade_em_texto_nao_trava_o_salvar(cg_casa_logada, legada):
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae=legada)
    html = cg_casa_logada["c"].get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    campo = _campo_da_idade(html, "filiacao1")
    assert "pattern=" not in campo
    assert "Está no acervo como" in html
    assert _o_navegador_deixa_salvar(html)
    # o campo com número continua com a régua do navegador
    assert 'pattern="[0-9]{1,3}"' in _campo_da_idade(html, "filiacao2")


@pytest.mark.parametrize("legada", LEGADAS)
def test_salvar_sem_mexer_deixa_o_texto_do_acervo_como_esta(cg_casa_logada, legada):
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae=legada)
    antes = _foto(db, aid)
    html = _salvar(cg_casa_logada["c"], aid)
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes
    assert _auditorias(db, aid) == []


def test_mudar_outro_campo_nao_mexe_na_idade_do_acervo(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae="18 (dezoito) anos")
    html = _salvar(cg_casa_logada["c"], aid, local_fato_nome="Hospital Exemplo")
    assert "Informações corrigidas" in html
    assert _idades(db, aid) == {"REGISTRADO": None, "MAE": "18 (dezoito) anos",
                                "PAI": "30"}
    [aud] = _auditorias(db, aid)
    assert aud["campos"] == ["local_fato_nome"]
    assert set(aud["de_para"]) == {"local_fato_nome"}


@pytest.mark.parametrize("digitada, gravada", [
    ("19", "19"), ("19 anos", "19"), (" 19 ANOS ", "19"), ("0", "0"), ("150", "150"),
])
def test_a_idade_trocada_grava_so_o_numero(cg_casa_logada, digitada, gravada):
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae="18 (dezoito) anos")
    html = _salvar(cg_casa_logada["c"], aid, filiacao1_idade_no_fato=digitada)
    assert "Informações corrigidas" in html
    assert _idades(db, aid)["MAE"] == gravada
    [aud] = _auditorias(db, aid)
    assert aud["de_para"]["pessoa:MAE"]["idade_no_fato"] == {
        "de": "18 (dezoito) anos", "para": gravada}


@pytest.mark.parametrize("digitada", ["151", "1000", "dezenove", "19 meses", "-3"])
def test_a_idade_digitada_fora_da_regua_volta_ao_balcao(cg_casa_logada, digitada):
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae="(34) anos")
    antes = _foto(db, aid)
    html = _salvar(cg_casa_logada["c"], aid, filiacao1_idade_no_fato=digitada)
    assert "só o número de anos, de 0 a 150" in html
    assert _foto(db, aid) == antes
    assert _auditorias(db, aid) == []


def test_o_mesmo_numero_escrito_com_anos_nao_conta_como_mudanca(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae="(34) anos")
    antes = _foto(db, aid)
    html = _salvar(cg_casa_logada["c"], aid, filiacao2_idade_no_fato="30 anos")
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes


# ------------------------------------------------------------ defeito 2

def test_o_registrado_sem_idade_nao_vira_zero(cg_casa_logada):
    """A data de nascimento do registrado é a do fato: a conta dá 0, e a
    correção gravava «0» na idade vazia."""
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae="25")
    html = cg_casa_logada["c"].get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    assert 'value=""' in _campo_da_idade(html, "pessoa")
    antes = _foto(db, aid)
    assert "Nada foi alterado" in _salvar(cg_casa_logada["c"], aid)
    assert _foto(db, aid) == antes
    _salvar(cg_casa_logada["c"], aid, local_fato_nome="Hospital Exemplo")
    assert _idades(db, aid)["REGISTRADO"] is None
    [aud] = _auditorias(db, aid)
    assert "pessoa:REGISTRADO" not in (aud.get("de_para") or {})


def test_a_correcao_nao_calcula_a_idade_vazia(cg_casa_logada):
    """A mãe com data de nascimento e sem idade: salvar não inventa a idade."""
    db = cg_casa_logada["db"]
    aid = _assento(db, idade_mae=None, data_nascimento_mae="1965-07-10",
                   chave="ACERVO-T081-2")
    antes = _foto(db, aid)
    html = _salvar(cg_casa_logada["c"], aid)
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes
    assert "vale o que estiver escrito aqui" in html


# ------------------------------------------------------------ só a régua

@pytest.mark.parametrize("valor, esperado", [
    ("23", "23"), ("023", "23"), ("23 anos", "23"), ("1 ano", "1"), ("0", "0"),
    ("150", "150"),
])
def test_idade_corrigida_aceita(valor, esperado):
    assert RC.idade_corrigida(valor) == esperado


@pytest.mark.parametrize("valor", ["151", "1000", "", "anos", "18 (dezoito) anos",
                                   "99[?] anos", "2 meses", "-1", "12,5"])
def test_idade_corrigida_recusa(valor):
    with pytest.raises(RC.RcError, match="só o número de anos"):
        RC.idade_corrigida(valor)
