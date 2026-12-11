"""SALVAR A FICHA SEM MEXER EM NADA NÃO MUDA DADO (T061, 10/12/2026).

O que se mediu na tela «Editar informações» do assento:

- a cor do acervo («branca», «morena», «—») não ficava marcada no <select>,
  o formulário ia vazio e a correção apagava a cor;
- o tipo do documento não tinha opção em branco: o navegador mandava «CPF», e a
  pessoa sem documento ficava «CPF» sem número — no cadastro novo também;
- o <textarea> manda o teor com `\\r\\n`, e o teor gravado com `\\n` contava como
  mudado (e disparava a trava do termo selado);
- a auditoria listava todo campo preenchido, mudado ou não, sem o de/para.

Os testes de tela mandam o formulário COMO O NAVEGADOR MANDA: o que a página
desenhou, com a opção marcada de cada <select> (ou a primeira) e o <textarea>
com `\\r\\n`.

DADOS INVENTADOS. Nada do registro real.
"""
from __future__ import annotations

import json
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import rc_assento as RC  # noqa: E402
from bd_nativo import banco  # noqa: E402

AGORA = "2026-12-10T10:00:00"
EXTENSO = "dez dias do mes de dezembro do ano de dois mil e vinte e seis"
SV = {
    "unit_name": "SERVENTIA EXTRAJUDICIAL DO OFICIO UNICO DE CIDADE EXEMPLO",
    "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
    "serventia_titulo": "Tabeliao e Oficial de Registro",
    "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
}
MOTIVO = "Conferência da ficha com o livro de papel, sem mudar nada."
TEOR = ("Aos dez dias do mês de março de mil novecentos e noventa,\n"
        "neste cartório, compareceu o declarante e disse\n"
        "que nasceu FULANO EXEMPLO.")
CPF_FICTICIO = "000.000.001-91"


# ------------------------------------------------------------ o navegador

class _Formulario(HTMLParser):
    """Lê o <form> que tem o campo `motivo` e monta o que o navegador mandaria."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms: list[list[tuple[str, str]]] = []
        self._atual: list[tuple[str, str]] | None = None
        self._select: dict | None = None
        self._option: dict | None = None
        self._textarea: dict | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self._atual = []
            self.forms.append(self._atual)
        if self._atual is None:
            return
        if tag == "input":
            tipo = (a.get("type") or "text").lower()
            if not a.get("name") or "disabled" in a or tipo in ("submit", "button", "file",
                                                                 "image", "reset"):
                return
            if tipo in ("checkbox", "radio") and "checked" not in a:
                return
            self._atual.append((a["name"], a.get("value") or ("on" if tipo in (
                "checkbox", "radio") else "")))
        elif tag == "select" and a.get("name") and "disabled" not in a:
            self._select = {"name": a["name"], "opcoes": []}
        elif tag == "option" and self._select is not None:
            self._option = {"value": a.get("value"), "texto": "", "selected": "selected" in a}
            self._select["opcoes"].append(self._option)
        elif tag == "textarea" and a.get("name") and "disabled" not in a:
            self._textarea = {"name": a["name"], "texto": ""}

    def handle_data(self, data):
        if self._option is not None:
            self._option["texto"] += data
        if self._textarea is not None:
            self._textarea["texto"] += data

    def handle_endtag(self, tag):
        if tag == "option":
            self._option = None
        elif tag == "select" and self._select is not None:
            opcoes = self._select["opcoes"]
            escolhida = next((o for o in opcoes if o["selected"]), opcoes[0] if opcoes else None)
            if escolhida is not None and self._atual is not None:
                valor = escolhida["value"]
                if valor is None:
                    valor = " ".join(escolhida["texto"].split())
                self._atual.append((self._select["name"], valor))
            self._select = None
        elif tag == "textarea" and self._textarea is not None:
            texto = self._textarea["texto"]
            if texto.startswith("\n"):            # o HTML engole a 1ª quebra
                texto = texto[1:]
            # O navegador manda o <textarea> com CRLF.
            texto = texto.replace("\r\n", "\n").replace("\n", "\r\n")
            if self._atual is not None:
                self._atual.append((self._textarea["name"], texto))
            self._textarea = None
        elif tag == "form":
            self._atual = None


def _o_que_o_navegador_manda(html: str) -> dict[str, str]:
    p = _Formulario()
    p.feed(html)
    form = next(f for f in p.forms if any(n == "motivo" for n, _ in f))
    saida: dict[str, str] = {}
    for nome, valor in form:
        saida.setdefault(nome, valor)
    return saida


# ------------------------------------------------------------ o assento

def _assento(db, *, cor, teor=TEOR, origem="EOFICIO", selado=False,
             chave="ACERVO-T061-1") -> int:
    with db.transaction() as con:
        r = RC.lavrar_assento(
            con, especie="NASCIMENTO", nome="FULANO EXEMPLO", sv=SV, agora=AGORA,
            data_extenso=EXTENSO, data_fato="1990-03-01", origem="EOFICIO",
            origem_chave=chave, dados={"sexo": "M"}, usuario="carga",
            pessoas=[
                {"papel": "REGISTRADO", "nome": "FULANO EXEMPLO", "sexo": "M"},
                {"papel": "MAE", "nome": "BEATRIZ EXEMPLO"},
                {"papel": "PAI", "nome": "MARIO EXEMPLO", "documento_tipo": "RG",
                 "documento_numero": "MA-0000"},
            ],
            termo_dados={"local_fato_nome": "Maternidade Exemplo"})
        aid = int(r["assento_id"])
        bd = banco(con)
        bd.escrever("UPDATE rc_assentos SET cor_raca=%s, teor=%s, numero=%s, "
                    "livro_volume=%s, origem=%s WHERE id=%s",
                    (cor, teor, 1222, "A-9", origem, aid))
        bd.escrever("UPDATE rc_atos SET teor=%s, folha=%s, rotulo=%s, selo=%s "
                    "WHERE assento_id=%s AND tipo='REGISTRO'",
                    (teor, 55, "55", "SELOFICTICIO0001" if selado else None, aid))
    return aid


def _foto(db, aid: int) -> str:
    with db.connect() as con:
        bd = banco(con)
        return json.dumps([
            bd.ler("SELECT * FROM rc_assentos WHERE id=%s", (aid,)),
            bd.ler("SELECT * FROM rc_pessoas WHERE assento_id=%s ORDER BY id", (aid,)),
            bd.ler("SELECT * FROM rc_atos WHERE assento_id=%s ORDER BY id", (aid,)),
        ], default=str, sort_keys=True)


def _auditorias(db, aid: int) -> list[dict]:
    with db.connect() as con:
        return [json.loads(x["details"]) for x in banco(con).ler(
            "SELECT details FROM audit_logs WHERE action='RCPN_ASSENTO_CORRIGIDO' "
            "AND entity_id=%s ORDER BY id", (aid,))]


def _salvar(cliente, aid: int, **trocar) -> tuple[str, dict]:
    html = cliente.get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    form = _o_que_o_navegador_manda(html)
    form.update(motivo=MOTIVO, **trocar)
    r = cliente.post(f"/rcpn/{aid}/editar", data=form, follow_redirects=True)
    assert r.status_code == 200
    return r.get_data(as_text=True), form


# ------------------------------------------------------------ salvar sem mexer

@pytest.mark.parametrize("cor", ["branca", "morena", "—", "BRANCA", None])
def test_salvar_sem_mexer_nao_muda_nada(cg_casa_logada, cor):
    """Cor legada em minúscula, cor fora da lista, pessoa sem documento e teor
    de várias linhas gravado com `\\n`: «Nada foi alterado», e o banco igual."""
    db = cg_casa_logada["db"]
    aid = _assento(db, cor=cor)
    antes = _foto(db, aid)
    html, form = _salvar(cg_casa_logada["c"], aid)
    esperada = {"branca": "BRANCA", "BRANCA": "BRANCA", None: ""}.get(cor, cor)
    assert form["cor_raca"] == esperada
    assert "\r\n" in form["teor"]
    assert form["filiacao1_documento_tipo"] == ""          # a mãe não tem documento
    assert form["filiacao2_documento_tipo"] == "RG"
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes
    assert _auditorias(db, aid) == []


def test_a_cor_fora_da_lista_aparece_como_esta_no_acervo(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="morena")
    html = cg_casa_logada["c"].get(f"/rcpn/{aid}/editar").get_data(as_text=True)
    assert "morena (como está no acervo)" in html


def test_o_teor_igual_nao_dispara_a_trava_do_termo_selado(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="PARDA", origem="MANUAL", selado=True, chave="ACERVO-T061-2")
    with db.connect() as con:
        assert RC.termo_lavrado_trancado(con, aid)
    antes = _foto(db, aid)
    html, _ = _salvar(cg_casa_logada["c"], aid)
    assert "lavrado e selado" not in html
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes


# ------------------------------------------------------------ mudar um campo só

def test_mudar_um_campo_so_muda_ele_e_so_ele_vai_ao_audit(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="branca")
    with db.connect() as con:
        antes = dict(banco(con).um("SELECT * FROM rc_assentos WHERE id=%s", (aid,)))
    html, _ = _salvar(cg_casa_logada["c"], aid, local_fato_nome="Hospital Exemplo")
    assert "Informações corrigidas" in html
    with db.connect() as con:
        depois = dict(banco(con).um("SELECT * FROM rc_assentos WHERE id=%s", (aid,)))
    assert depois["local_fato_nome"] == "Hospital Exemplo"
    assert {k for k in antes if antes[k] != depois[k]} == {"local_fato_nome"}
    assert depois["cor_raca"] == "branca" and depois["teor"] == TEOR
    [aud] = _auditorias(db, aid)
    assert aud["campos"] == ["local_fato_nome"]
    assert aud["de_para"] == {"local_fato_nome": {"de": "Maternidade Exemplo",
                                                  "para": "Hospital Exemplo"}}


def test_a_cor_trocada_vai_com_o_de_para(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="morena")
    _salvar(cg_casa_logada["c"], aid, cor_raca="PARDA")
    with db.connect() as con:
        assert banco(con).valor("SELECT cor_raca FROM rc_assentos WHERE id=%s",
                                (aid,)) == "PARDA"
    [aud] = _auditorias(db, aid)
    assert aud["campos"] == ["cor_raca"]
    assert aud["de_para"] == {"cor_raca": {"de": "morena", "para": "PARDA"}}


def test_o_teor_mudado_de_verdade_grava_com_quebra_simples(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="PARDA")
    novo = TEOR.replace("FULANO EXEMPLO", "FULANO EXEMPLO DOS SANTOS").replace("\n", "\r\n")
    _salvar(cg_casa_logada["c"], aid, teor=novo)
    with db.connect() as con:
        teor = banco(con).valor("SELECT teor FROM rc_assentos WHERE id=%s", (aid,))
    assert teor == novo.replace("\r\n", "\n")
    [aud] = _auditorias(db, aid)
    assert aud["campos"] == ["teor"] and set(aud["de_para"]) == {"teor"}


def test_o_documento_da_pessoa_vai_mascarado_no_de_para(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="PARDA")
    _salvar(cg_casa_logada["c"], aid, filiacao1_documento_tipo="CPF",
            filiacao1_documento_numero=CPF_FICTICIO)
    with db.connect() as con:
        mae = banco(con).um("SELECT documento_tipo, documento_numero FROM rc_pessoas "
                            "WHERE assento_id=%s AND papel='MAE'", (aid,))
    assert (mae["documento_tipo"], mae["documento_numero"]) == ("CPF", CPF_FICTICIO)
    [aud] = _auditorias(db, aid)
    para = aud["de_para"]["pessoa:MAE"]["documento_numero"]["para"]
    assert para and "".join(c for c in para if c.isdigit()) != "00000000191"
    assert aud["de_para"]["pessoa:MAE"]["documento_tipo"] == {"de": None, "para": "CPF"}


def test_o_tipo_sem_numero_nao_se_grava_na_correcao(cg_casa_logada):
    """Escolher «CPF» para a mãe sem número não muda nada."""
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="PARDA")
    antes = _foto(db, aid)
    html, _ = _salvar(cg_casa_logada["c"], aid, filiacao1_documento_tipo="CPF")
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes


def test_a_troca_so_de_caixa_grava_fora_da_cor(cg_casa_logada):
    """Decisão do titular, 10/12/2026: a caixa só não conta na cor ou raça."""
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="branca")
    html, _ = _salvar(cg_casa_logada["c"], aid, local_fato_nome="MATERNIDADE EXEMPLO",
                      cor_raca="branca")
    assert "Informações corrigidas" in html
    with db.connect() as con:
        x = banco(con).um("SELECT local_fato_nome, cor_raca FROM rc_assentos WHERE id=%s", (aid,))
    assert (x["local_fato_nome"], x["cor_raca"]) == ("MATERNIDADE EXEMPLO", "branca")
    [aud] = _auditorias(db, aid)
    assert aud["campos"] == ["local_fato_nome"]
    assert aud["de_para"] == {"local_fato_nome": {"de": "Maternidade Exemplo",
                                                  "para": "MATERNIDADE EXEMPLO"}}


def test_o_espaco_nas_pontas_continua_nao_contando(cg_casa_logada):
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="PARDA")
    antes = _foto(db, aid)
    html, _ = _salvar(cg_casa_logada["c"], aid, local_fato_nome="  Maternidade Exemplo ")
    assert "Nada foi alterado" in html
    assert _foto(db, aid) == antes


def test_o_numero_sem_tipo_na_correcao(cg_casa_logada):
    """O CPF válido sem tipo grava «CPF»; outro número sem tipo volta ao balcão."""
    db = cg_casa_logada["db"]
    aid = _assento(db, cor="PARDA")
    html, form = _salvar(cg_casa_logada["c"], aid, filiacao1_documento_numero=CPF_FICTICIO)
    assert form["filiacao1_documento_tipo"] == ""
    assert "Informações corrigidas" in html
    with db.connect() as con:
        mae = banco(con).um("SELECT documento_tipo, documento_numero FROM rc_pessoas "
                            "WHERE assento_id=%s AND papel='MAE'", (aid,))
    assert (mae["documento_tipo"], mae["documento_numero"]) == ("CPF", CPF_FICTICIO)
    outro = _assento(db, cor="PARDA", chave="ACERVO-T061-3")
    antes = _foto(db, outro)
    html, _ = _salvar(cg_casa_logada["c"], outro, filiacao1_documento_numero="MA-0002")
    assert "Escolha o tipo do documento" in html
    assert _foto(db, outro) == antes


# ------------------------------------------------------------ o cadastro novo

def test_o_cadastro_novo_nao_grava_tipo_de_documento_sem_numero(cg_casa):
    """`registrar_pessoa` é o ponto comum do cadastro novo, da correção e do
    acervo: o «CPF» sem número que o <select> mandava não entra mais."""
    db = cg_casa["db"]
    aid = _assento(db, cor="PARDA", chave="ACERVO-T061-NOVO")
    with db.transaction() as con:
        sem = RC.registrar_pessoa(con, aid, papel="DECLARANTE", agora=AGORA,
                                  nome="CARLA EXEMPLO", documento_tipo="CPF")
        com = RC.registrar_pessoa(con, aid, papel="TESTEMUNHA", agora=AGORA,
                                  nome="JOAO EXEMPLO", documento_tipo="CPF",
                                  documento_numero=CPF_FICTICIO)
        lidas = {int(p["id"]): p for p in banco(con).ler(
            "SELECT id, documento_tipo, documento_numero FROM rc_pessoas "
            "WHERE id IN (%s, %s)", (sem, com))}
    assert lidas[sem]["documento_tipo"] is None
    assert (lidas[com]["documento_tipo"], lidas[com]["documento_numero"]) == (
        "CPF", CPF_FICTICIO)


def test_o_cadastro_novo_e_o_numero_sem_tipo(cg_casa):
    """Os três casos (titular, 10/12/2026): CPF válido sem tipo grava «CPF»;
    outro número sem tipo é recusado; sem número, o tipo fica nulo."""
    db = cg_casa["db"]
    aid = _assento(db, cor="PARDA", chave="ACERVO-T061-NOVO2")
    with db.transaction() as con:
        cpf = RC.registrar_pessoa(con, aid, papel="DECLARANTE", agora=AGORA,
                                  nome="CARLA EXEMPLO", documento_numero=CPF_FICTICIO)
        nada = RC.registrar_pessoa(con, aid, papel="TESTEMUNHA", agora=AGORA,
                                   nome="JOAO EXEMPLO")
        with pytest.raises(RC.RcError, match="Escolha o tipo do documento"):
            RC.registrar_pessoa(con, aid, papel="TESTEMUNHA", agora=AGORA,
                                nome="PEDRO EXEMPLO", documento_numero="MA-0002")
        with pytest.raises(RC.RcError, match="Escolha o tipo do documento"):
            RC.registrar_pessoa(con, aid, papel="TESTEMUNHA", agora=AGORA,
                                nome="PEDRO EXEMPLO", documento_numero=CPF_FICTICIO[:-1] + "0")
        lidas = {int(p["id"]): p for p in banco(con).ler(
            "SELECT id, documento_tipo FROM rc_pessoas WHERE id IN (%s, %s)", (cpf, nada))}
    assert lidas[cpf]["documento_tipo"] == "CPF"
    assert lidas[nada]["documento_tipo"] is None


@pytest.mark.parametrize("especie", ["nascimento", "obito", "casamento"])
def test_a_tela_do_cadastro_novo_abre_com_o_documento_em_branco(cg_casa_logada, especie):
    html = cg_casa_logada["c"].get(f"/rcpn/novo/{especie}").get_data(as_text=True)
    p = _Formulario()
    p.feed(html)
    tipos = {n: v for f in p.forms for n, v in f if n.endswith("_documento_tipo")}
    assert tipos, "a tela não desenhou o tipo do documento"
    assert set(tipos.values()) == {""}, tipos
