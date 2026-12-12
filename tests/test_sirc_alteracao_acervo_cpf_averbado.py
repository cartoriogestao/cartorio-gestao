"""O CPF do registrado averbado DEPOIS da inclusão (11/12/2026).

A carga do acervo subiu o nascimento com `cpfIgnorado` = true. Averbado o CPF
(art. 347), a alteração leva o `cpf` e não leva mais o marcador — e a régua do
#788 recusava os dois («campo a mais», «campo a menos»), deixando toda
averbação de CPF posterior à inclusão sem caminho. O que estes testes guardam:

    · com ato de CPF PENDENTE e o MESMO número do teor (só os dígitos), o `cpf`
      a mais e o `cpfIgnorado` a menos vão a confirmar, cada um com a caixa
      dele; sem as caixas não vai, com elas vai — e o XML passa no XSD;
    · número diferente do teor, ou teor sem número que se leia: recusa;
    · sem ato de CPF pendente: recusa como antes;
    · só a pessoa do ato: o registrado (nascimento), o falecido (óbito) e o
      cônjuge do «primeiro/segundo nubente» do teor (casamento); o CPF da
      filiação, ou do outro nubente, segue a régua de sempre.

**O SIRC nunca é chamado**: `sirc_cliente.enviar` é trocado em todo teste que
envia. Nomes, datas, matrículas e CPFs daqui são inventados (o CPF é montado
aqui, com o dígito calculado).
"""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao_acervo as ALTA                             # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    AGORA, _con, _linhas_da_tela, _matricula, _nascimento, _preparar,
    _relatorio, _sirc, _subiu, _token, _xml_da_inclusao, casa)

pytestmark = pytest.mark.lento

ART_347 = "art. 347 do Código de Normas do TJMA"


def _cpf_ficticio(base: str) -> str:
    """Um CPF inventado, de nove dígitos dados, com os dois dígitos calculados."""
    d = [int(c) for c in base]
    for _ in range(2):
        resto = sum(x * p for x, p in zip(d, range(len(d) + 1, 1, -1))) % 11
        d.append(0 if resto < 2 else 11 - resto)
    return "".join(map(str, d))


CPF_A = _cpf_ficticio("100000001")
CPF_B = _cpf_ficticio("200000002")


def _formatado(cpf: str) -> str:
    return f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}"


def _teor(cpf: str) -> str:
    return f"Averbo neste assento o CPF n. {_formatado(cpf)}."


def _ato_de_cpf(casa, aid, *, teor, fundamento=ART_347, natureza=None,
                data_ato="2026-12-10"):
    con = _con(casa)
    con.execute(
        "INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, natureza, "
        "teor, origem, criado_em) VALUES (?,?,?,?,?,?,?,?)",
        (aid, "AVERBACAO", data_ato, fundamento, natureza, teor, "MANUAL", AGORA))
    con.commit()


def _ficha_com_cpf(casa, aid, cpf):
    con = _con(casa)
    con.execute("UPDATE rc_assentos SET cpf_registrado=? WHERE id=?", (cpf, aid))
    con.commit()


def _subiu_sem_cpf_e_averbou(casa, *, numero, teor, na_ficha=CPF_A, **ato):
    """A inclusão subiu SEM o CPF; depois o CPF foi averbado e foi para a ficha."""
    aid = _nascimento(casa, ato=None, numero=numero)
    mrc = _subiu(casa, aid)
    assert "<cpfIgnorado>true</cpfIgnorado>" in _xml_da_inclusao(casa, aid)
    _ato_de_cpf(casa, aid, teor=teor, **ato)
    _ficha_com_cpf(casa, aid, na_ficha)
    return aid, mrc


def _postar(casa, aid, mrc, caixas=()):
    return casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
        data={"csrf_token": _token(casa), "confirmo": "1",
              "matricula_digitada": str(aid), "confirmo_campo": list(caixas),
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data", follow_redirects=True)


# ------------------------------------------------ o CPF que bate com o teor


@pytest.mark.parametrize("ato", [
    {},                                                   # o fundamento do art. 347
    {"fundamento": "Inclusão do número no registro", "natureza": "cpf_347"},
    {"fundamento": "Inclusão do número no registro"},     # só o teor de CPF
])
def test_o_cpf_do_ato_vai_a_confirmar_e_o_xml_passa_no_xsd(casa, ato):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=81, teor=_teor(CPF_A), **ato)
    p = _preparar(casa, aid, mrc)
    assert {k: (v["numero"], v["problema"]) for k, v in p["cpf_do_ato"].items()} == {
        "REGISTRADO": (CPF_A, "")}
    c = p["comparacao"]
    assert c["recusas"] == [], c["recusas"]
    assert sorted((x["campo"], x["inclusao"], x["alteracao"], x["porque"])
                  for x in c["a_confirmar"]) == [
        ("cpf", None, CPF_A, ALTA.PORQUE_CPF_AVERBADO),
        ("cpfIgnorado", "true", None, ALTA.PORQUE_MARCA_DO_CPF)]
    assert p["retidos"] == [] and p["pode_enviar"]
    # o XML que vai: o CPF na raiz do registro, sem o marcador, e válido
    assert ALTA.fora_do_xsd("NASCIMENTO", p["xml"]) == []
    registro = ALTA._registros(p["xml"])[0]
    assert ALTA.achatar(registro)["cpf"] == CPF_A
    assert "cpfIgnorado" not in ALTA.achatar(registro)


def test_a_tela_mostra_as_duas_caixas_e_so_vai_com_elas(casa, monkeypatch):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=82, teor=_teor(CPF_A))
    tokens = [x["token"] for x in _preparar(casa, aid, mrc)["comparacao"]["a_confirmar"]]
    assert len(tokens) == 2
    html = " ".join(casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo",
        data={"csrf_token": _token(casa),
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data").get_data(as_text=True).split())
    assert "Diferenças de valor a confirmar, uma a uma (2)" in html
    assert "Diferenças que recusam (0)" in html
    for t in tokens:
        assert f'name="confirmo_campo" value="{t}"' in html
    assert "None" not in html                     # o campo que sai diz «(não tem)»
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    for caixas in ([], tokens[:1], tokens[1:]):
        assert "confirme, uma a uma" in _postar(casa, aid, mrc, caixas).get_data(as_text=True)
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []
    html = _postar(casa, aid, mrc, tokens).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in html and len(s.chamadas) == 1
    xml = s.chamadas[0][1]
    assert f"<cpf>{CPF_A}</cpf>" in xml and "<cpfIgnorado>" not in xml.split(
        "<filiacoesNascimento>")[0]
    assert ALTA.fora_do_xsd("NASCIMENTO", xml) == []


# ------------------------------------------------ o que continua recusando


def test_o_cpf_que_nao_bate_com_o_teor_recusa(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=83, teor=_teor(CPF_B),
                                        na_ficha=CPF_A)
    p = _preparar(casa, aid, mrc)
    porques = {x["campo"]: x["porque"] for x in p["comparacao"]["recusas"]}
    assert porques == {
        "cpf": ("o CPF que vai não é o que o teor do ato de CPF pendente "
                "averba: corrija a ficha (ou o ato) antes de enviar"),
        "cpfIgnorado": "campo a menos: o SIRC o apagaria"}
    assert p["comparacao"]["a_confirmar"] == []
    assert not p["pode_enviar"]


def test_o_teor_sem_numero_que_se_leia_recusa(casa):
    aid, mrc = _subiu_sem_cpf_e_averbou(
        casa, numero=84, teor=_teor(CPF_A[:9] + ("11" if CPF_A[9:] != "11" else "22")))
    p = _preparar(casa, aid, mrc)
    assert p["cpf_do_ato"]["REGISTRADO"]["numero"] == ""
    [cpf] = [x for x in p["comparacao"]["recusas"] if x["campo"] == "cpf"]
    assert "não traz um CPF que se leia" in cpf["porque"]
    assert not p["pode_enviar"]


def test_sem_ato_de_cpf_recusa_como_antes(casa):
    aid = _nascimento(casa, numero=85)                    # ato que não é de CPF
    mrc = _subiu(casa, aid)
    _ficha_com_cpf(casa, aid, CPF_A)
    p = _preparar(casa, aid, mrc)
    assert p["cpf_do_ato"] is None
    porques = {x["campo"]: x["porque"] for x in p["comparacao"]["recusas"]}
    assert porques == {"cpf": "campo a mais: a inclusão não tinha",
                       "cpfIgnorado": "campo a menos: o SIRC o apagaria"}
    assert p["comparacao"]["a_confirmar"] == [] and not p["pode_enviar"]


def test_o_ato_de_cpf_ja_enviado_nao_conta(casa):
    """Só o ato PENDENTE: o de antes do corte não explica o CPF de agora."""
    aid, mrc = _subiu_sem_cpf_e_averbou(casa, numero=86, teor=_teor(CPF_A),
                                        data_ato="2020-01-10")
    p = _preparar(casa, aid, mrc)
    assert p["cpf_do_ato"] is None
    assert {x["campo"] for x in p["comparacao"]["recusas"]} >= {"cpf", "cpfIgnorado"}


# ------------------------------------------------ só o registrado


def test_comparar_so_o_cpf_do_registrado():
    cpf_do_ato = ALTA.cpf_dos_atos("NASCIMENTO", [
        {"tipo": "AVERBACAO", "fundamento": ART_347, "teor": _teor(CPF_A)}])
    inc = {"cpfIgnorado": "true", "filiacoesNascimento[1]/cpfIgnorado": "true"}
    alt = {"cpf": CPF_A, "filiacoesNascimento[1]/cpfIgnorado": "false",
           "filiacoesNascimento[1]/documentos[CPF]/numero": CPF_A}
    r = ALTA.comparar(inc, alt, cpf_do_ato=cpf_do_ato)
    assert [x["campo"] for x in r["a_confirmar"]] == ["cpf", "cpfIgnorado"]
    assert sorted(x["campo"] for x in r["recusas"]) == [
        "filiacoesNascimento[1]/cpfIgnorado",
        "filiacoesNascimento[1]/documentos[CPF]/numero"]
    # sem o ato, os dois do registrado recusam
    sem = ALTA.comparar(inc, alt)
    assert {x["campo"] for x in sem["recusas"]} >= {"cpf", "cpfIgnorado"}
    assert sem["a_confirmar"] == []
    # o marcador que sai sem o CPF ir não se confirma
    so_marca = ALTA.comparar({"cpfIgnorado": "true"}, {}, cpf_do_ato=cpf_do_ato)
    assert [x["porque"] for x in so_marca["recusas"]] == [
        "campo a menos: o SIRC o apagaria"]
    # o CPF que a inclusão já tinha, diferente, é valor diferente
    outro = ALTA.comparar({"cpf": CPF_B}, {"cpf": CPF_A}, cpf_do_ato=cpf_do_ato)
    assert [x["porque"] for x in outro["recusas"]] == ["valor diferente"]


def test_cpf_dos_atos():
    def ato(teor, **k):
        return {"tipo": "AVERBACAO", "fundamento": ART_347, "teor": teor, **k}
    assert ALTA.cpf_dos_atos("NASCIMENTO", []) is None
    assert ALTA.cpf_dos_atos("NASCIMENTO", [
        {"tipo": "AVERBACAO", "fundamento": "Outra averbação qualquer"}]) is None
    assert ALTA.cpf_dos_atos("NATIMORTO", [ato(_teor(CPF_A))]) is None

    def resumo(r):
        return {k: (v["numero"], v["problema"][:30]) for k, v in r.items()}
    assert resumo(ALTA.cpf_dos_atos("NASCIMENTO", [ato(_teor(CPF_A))])) == {
        "REGISTRADO": (CPF_A, "")}
    assert resumo(ALTA.cpf_dos_atos("OBITO", [ato(_teor(CPF_A))])) == {
        "FALECIDO": (CPF_A, "")}
    assert resumo(ALTA.cpf_dos_atos(
        "NASCIMENTO", [ato(_teor(CPF_A)), ato(_teor(CPF_A))])) == {
        "REGISTRADO": (CPF_A, "")}
    dois = ALTA.cpf_dos_atos("NASCIMENTO", [ato(_teor(CPF_A)), ato(_teor(CPF_B))])
    assert "números diferentes" in dois["REGISTRADO"]["problema"]
    assert dois["REGISTRADO"]["numero"] == ""
    # no casamento: pelo rótulo do teor, ou pelo nome de UM nubente
    nomes = {"NUBENTE1": ["CARLOS FICTICIO"], "NUBENTE2": ["BEATRIZ EXEMPLO",
                                                         "BEATRIZ EXEMPLO FICTICIO"]}
    r = ALTA.cpf_dos_atos("CASAMENTO", [
        ato(_teor(CPF_A)[:-1] + ", referente ao segundo nubente, BEATRIZ EXEMPLO."),
        ato(_teor(CPF_B)[:-1] + ", referente a Carlos Fictício.")], nomes)
    assert resumo(r) == {"NUBENTE2": (CPF_A, ""), "NUBENTE1": (CPF_B, "")}
    # o teor que não diz de qual nubente é: nenhum se confirma
    sem = ALTA.cpf_dos_atos("CASAMENTO", [
        ato(_teor(CPF_A)[:-1] + ", referente ao primeiro nubente."), ato(_teor(CPF_B))],
        nomes)
    assert {k: v["numero"] for k, v in sem.items()} == {"NUBENTE1": "", "NUBENTE2": ""}
    assert all("não diz de qual nubente" in v["problema"] for v in sem.values())
    # nome que é dos dois (ou de nenhum) não decide
    assert ALTA._de_quem("CASAMENTO", ato(_teor(CPF_A)[:-1] + ", referente a OUTRA "
                                          "PESSOA."), nomes) == ""
    # a retificação não é ato de CPF
    assert not ALTA.eh_ato_de_cpf({"tipo": "RETIFICACAO", "teor": _teor(CPF_A)})
    assert re.fullmatch(r"\d{11}", CPF_A) and CPF_A != CPF_B


# ------------------------------------------------ o casamento e o óbito


def _casamento_do_acervo(casa, numero):
    """Um casamento do acervo; a inclusão subiu sem o CPF dos nubentes."""
    from test_sirc_nome_pos_casamento_t062 import _casamento
    con = _con(casa)
    aid = _casamento(con, numero=numero, origem="IMPORTACAO", ano=1980,
                     data_ato="1980-05-10")
    mrc = _subiu(casa, aid)
    return aid, mrc


def _cpf_no_nubente(casa, aid, n, cpf):
    con = _con(casa)
    con.execute("UPDATE rc_pessoas SET documento_tipo='CPF', documento_numero=? "
                "WHERE assento_id=? AND papel=?", (cpf, aid, f"NUBENTE{n}"))
    con.commit()


def test_no_casamento_vai_o_cpf_do_nubente_do_teor(casa, monkeypatch):
    aid, mrc = _casamento_do_acervo(casa, 31)
    _ato_de_cpf(casa, aid, teor=_teor(CPF_A)[:-1] + ", referente ao segundo nubente.")
    _cpf_no_nubente(casa, aid, 2, CPF_A)
    p = _preparar(casa, aid, mrc)
    c = p["comparacao"]
    assert c["recusas"] == [], c["recusas"]
    assert sorted((x["campo"], x["inclusao"], x["alteracao"]) for x in c["a_confirmar"]) == [
        ("conjuge2[1]/cpfConjugeIgnorado", "true", "false"),
        # T063-C: sem CPF, a inclusão levou `documentosConjugeIgnorado`; sai com ele.
        ("conjuge2[1]/documentosConjugeIgnorado", "true", None),
        ("conjuge2[1]/documentosConjuge[CPF]/numero", None, CPF_A)]
    doc = {x["campo"]: x["alteracao"] for x in c["permitidas"]
           if x["porque"] == ALTA.PORQUE_DOC_DO_CPF}
    assert doc == {"conjuge2[1]/documentosConjuge[CPF]/dono": "CONJUGE2",
                   "conjuge2[1]/documentosConjuge[CPF]/tipo": "CPF"}
    assert p["retidos"] == [] and p["pode_enviar"]
    assert ALTA.fora_do_xsd("CASAMENTO", p["xml"]) == []
    tokens = [x["token"] for x in c["a_confirmar"]]
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    assert "confirme, uma a uma" in _postar(casa, aid, mrc, tokens[:1]).get_data(as_text=True)
    html = _postar(casa, aid, mrc, tokens).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in html and len(s.chamadas) == 1


def test_no_casamento_o_cpf_do_outro_nubente_recusa(casa):
    """O ato é do segundo nubente; o CPF que apareceu é do primeiro."""
    aid, mrc = _casamento_do_acervo(casa, 32)
    _ato_de_cpf(casa, aid, teor=_teor(CPF_A)[:-1] + ", referente ao segundo nubente.")
    _cpf_no_nubente(casa, aid, 1, CPF_A)
    p = _preparar(casa, aid, mrc)
    recusas = {x["campo"]: x["porque"] for x in p["comparacao"]["recusas"]}
    assert recusas["conjuge1[1]/documentosConjuge[CPF]/numero"] == (
        "campo a mais: a inclusão não tinha")
    assert recusas["conjuge1[1]/cpfConjugeIgnorado"] == "valor diferente"
    assert p["comparacao"]["a_confirmar"] == [] and not p["pode_enviar"]


def test_no_casamento_o_ato_que_nao_diz_o_nubente_recusa(casa):
    aid, mrc = _casamento_do_acervo(casa, 33)
    _ato_de_cpf(casa, aid, teor=_teor(CPF_A))
    _cpf_no_nubente(casa, aid, 2, CPF_A)
    p = _preparar(casa, aid, mrc)
    [numero] = [x for x in p["comparacao"]["recusas"]
                if x["campo"] == "conjuge2[1]/documentosConjuge[CPF]/numero"]
    assert "não diz de qual nubente" in numero["porque"]
    assert not p["pode_enviar"]


def test_no_obito_os_caminhos_do_falecido():
    """Os caminhos do falecido, lidos do documento que o montador escreve."""
    from lxml import etree
    import sirc_remessa as SIRC
    doc = SIRC._documento_obito("FALECIDO", {}, "documentosFalecido", CPF_A)
    alt = ALTA.achatar(etree.fromstring(
        f"<r>{doc}<cpfFalecidoIgnorado>false</cpfFalecidoIgnorado>"
        "<documentosFalecidoIgnorado>false</documentosFalecidoIgnorado></r>"))
    inc = {"cpfFalecidoIgnorado": "true", "documentosFalecidoIgnorado": "true"}
    cpf = ALTA.cpf_dos_atos("OBITO", [{"tipo": "AVERBACAO", "fundamento": ART_347,
                                       "teor": _teor(CPF_A)}])
    r = ALTA.comparar(inc, alt, cpf_do_ato=cpf)
    assert r["recusas"] == []
    assert sorted(x["campo"] for x in r["a_confirmar"]) == sorted([
        "cpfFalecidoIgnorado", "documentosFalecido[CPF]/numero",
        "documentosFalecidoIgnorado"])
    assert sorted(x["campo"] for x in r["permitidas"]) == [
        "documentosFalecido[CPF]/dono", "documentosFalecido[CPF]/tipo"]
    outro = ALTA.cpf_dos_atos("OBITO", [{"tipo": "AVERBACAO", "fundamento": ART_347,
                                         "teor": _teor(CPF_B)}])
    assert {x["campo"] for x in ALTA.comparar(inc, alt, cpf_do_ato=outro)["recusas"]} == {
        "cpfFalecidoIgnorado", "documentosFalecido[CPF]/numero",
        "documentosFalecidoIgnorado", "documentosFalecido[CPF]/dono",
        "documentosFalecido[CPF]/tipo"}
