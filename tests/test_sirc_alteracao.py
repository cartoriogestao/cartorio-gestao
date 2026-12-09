"""A alteração do SIRC sem ato: leva o registro inteiro, ou recusa — 01/12/2026.

«Os campos que não forem enviados terão seus valores considerados NULL»: o que se
guarda aqui é que nenhum campo some calado. Nomes e números fictícios; os XML
passam no XSD de `schemas/sirc`.
"""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import pytest
from lxml import etree

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_alteracao as ALT                                     # noqa: E402
from test_cpf_das_cargas import (                                # noqa: E402,F401
    AGORA, CPF_A, CPF_B, CPF_C, _casamento, _hab, _obito, casa)
from test_sirc_remessa import SENHA, _ato, _con, _token          # noqa: E402

HOJE = date(2026, 12, 1)


@pytest.fixture()
def con(casa):
    return _con(casa)


def _municipio(con):
    from test_crc_carga import _municipio as inserir
    inserir(con)


def _enviado(con, aid, situacao="ENVIADO"):
    con.execute(
        "INSERT INTO ge_envios (central, referencia, situacao, enviado_em, "
        "registrado_em, registrado_por) VALUES ('SIRC',?,?,?,?,'teste')",
        (f"rc_assentos:{aid}:{AGORA[:10]}", situacao, AGORA, AGORA))
    con.commit()


def _pessoa(con, aid, papel, **v):
    con.execute("UPDATE rc_pessoas SET " + ", ".join(f"{c}=?" for c in v)
                + " WHERE assento_id=? AND papel=?", (*v.values(), aid, papel))
    con.commit()


ENDERECO = {"endereco": "Rua Dez, n.º 12, Vila Nova", "cidade": "Cidade Exemplo",
            "uf": "MA", "nacionalidade": "brasileira",
            "naturalidade_cidade": "Cidade Exemplo", "naturalidade_uf": "MA"}


def _casamento_cheio(con, *, municipio=True):
    if municipio:
        _municipio(con)
    aid = _casamento(con, fichas=(("CPF", CPF_C), ("RG", "999999")))
    _hab(con, assento=aid, docs=(CPF_C, CPF_B))
    con.execute("UPDATE rc_assentos SET proclamas_data='2026-08-01' WHERE id=?",
                (aid,))
    for n in (1, 2):
        _pessoa(con, aid, f"NUBENTE{n}", profissao="lavrador", **ENDERECO)
        for papel in (f"MAE_NUBENTE{n}", f"PAI_NUBENTE{n}"):
            _pessoa(con, aid, papel, data_nascimento="1960-05-06", **ENDERECO)
    _pessoa(con, aid, "NUBENTE2", documento_orgao="SSP/MA",
            nome_pos="SICRANA EXEMPLO NOVA")
    _enviado(con, aid)
    return aid


INFO_CASAMENTO = {"conjuge1/codigoOcupacaoSDC": "-2",
                  "conjuge2/codigoOcupacaoSDC": "-1"}


def _obito_cheio(con):
    _municipio(con)
    aid = _obito(con, ficha=("RG", "999999"), coluna=CPF_A)
    con.execute(
        """UPDATE rc_assentos SET hora_fato='10:20', numero_do='12345678-9',
               causa_morte='causa exemplo', local_sepultamento='Cemitério Exemplo',
               local_fato_nome='Hospital Exemplo', ibge_local_obito='1',
               local_fato_endereco='Avenida Um, nº 20, Centro, Cidade Exemplo/MA',
               atestante='Medico Exemplo', obito_eleitor='SIM' WHERE id=?""",
        (aid,))
    _pessoa(con, aid, "FALECIDO", documento_orgao="SSP/MA", profissao="lavrador",
            data_nascimento="1954-01-02", **ENDERECO)
    for papel, cpf in (("PAI", CPF_B), ("MAE", CPF_C)):
        _pessoa(con, aid, papel, documento_tipo="CPF", documento_numero=cpf,
                data_nascimento="1930-03-04", **ENDERECO)
    _enviado(con, aid)
    return aid


INFO_OBITO = {"codigoOcupacaoSDC": "-2"}


def _montar(con, aid, retrato=None, **k):
    matricula = con.execute("SELECT matricula FROM rc_assentos WHERE id=?",
                            (aid,)).fetchone()[0]
    k.setdefault("informados", {})
    k.setdefault("conferido_em", HOJE.isoformat())
    k.setdefault("matricula_na_sirc", matricula)
    return ALT.montar(con, aid, retrato={} if retrato is None else retrato,
                      hoje=HOJE, **k)


def _valida(especie, xml):
    esquema = etree.XMLSchema(etree.parse(
        str(RAIZ / "schemas" / "sirc" / ALT.ESPECIES[especie]["xsd"])))
    doc = etree.fromstring(xml.encode("utf-8"))
    assert esquema.validate(doc), [str(e) for e in esquema.error_log]
    return doc


CHEIOS = {"CASAMENTO": (_casamento_cheio, INFO_CASAMENTO),
          "OBITO": (_obito_cheio, INFO_OBITO)}


# ------------------------------------------------ leva o registro inteiro


def test_o_casamento_inteiro(con):
    r = _montar(con, _casamento_cheio(con), informados=INFO_CASAMENTO)
    assert r["recusas"] == []
    doc = _valida("CASAMENTO", r["xml"])
    assert doc.find("registroCasamentoAlteracao") is not None
    assert "Inclusao" not in r["xml"]
    leva = ALT.no_xml("CASAMENTO", r["xml"])
    for caminho, valor in {
            "conjuge1/documentosConjuge[CPF]/numero": CPF_C,
            "conjuge2/documentosConjuge[CPF]/numero": CPF_B,
            "conjuge2/documentosConjuge[RG]/numero": "999999",
            "conjuge2/documentosConjuge[RG]/orgaoEmissao": "1",
            "conjuge2/documentosConjuge[RG]/ufEmissao": "21",
            "conjuge1/cpfConjugeIgnorado": "false",
            "conjuge1/codigoOcupacaoSDC": "-2",
            "conjuge1/codigoOcupacaoSDCIgnorado": "false",
            "conjuge1/codigoIBGEMunicipioNaturalidade": "219876",
            "conjuge1/logradouroConjuge": "Rua Dez",
            "conjuge1/numeroLogradouroConjuge": "12",
            "conjuge1/bairroConjuge": "Vila Nova",
            "conjuge2/nomeConjugePosCasamento": "SICRANA EXEMPLO NOVA",
            "conjuge1/nomeConjugePosCasamento": "FULANO EXEMPLO",
            "conjuge2/filiacoesConjuge[1]/nome": "MAE DO SEGUNDO",
            "conjuge2/filiacoesConjuge[2]/nome": "PAI DO SEGUNDO",
            "conjuge2/filiacoesConjuge[2]/dataNascimento":
                "1960-05-06T00:00:00.000-03:00",
            "conjuge1/filiacoesConjuge[1]/nacionalidade": "76",
            "conjuge1/filiacoesConjuge[1]/dataFalecimentoIgnorada": "true",
            "dataPublicacaoProclamas": "2026-08-01T00:00:00.000-03:00",
            "regimeCasamento": "COMUNHAO_PARCIAL"}.items():
        assert leva.get(caminho) == valor, caminho


def test_o_obito_inteiro(con):
    r = _montar(con, _obito_cheio(con), informados=INFO_OBITO)
    assert r["recusas"] == []
    _valida("OBITO", r["xml"])
    leva = ALT.no_xml("OBITO", r["xml"])
    for caminho, valor in {
            "documentosFalecido[CPF]/numero": CPF_A,
            "documentosFalecido[RG]/numero": "999999",
            "cpfFalecidoIgnorado": "false",
            "codigoIBGEMunicipioNaturalidade": "219876",
            "codigoIBGEMunicipioLogradouroObito": "219876",
            "declaracaoObito": "123456789", "horaObito": "10:20",
            "corPele": "PARDA", "estadoCivil": "CASADO", "eleitor": "true",
            "nomeAtestantePrimario": "Medico Exemplo",
            "tipoLocalObito": "HOSPITAL", "tipoMorte": "NATURAL",
            "filiacoesObito[1]/nome": "PAI DO FALECIDO",
            "filiacoesObito[1]/documentos[CPF]/numero": CPF_B,
            "filiacoesObito[1]/cpfIgnorado": "false",
            "filiacoesObito[2]/documentos[CPF]/numero": CPF_C,
            "beneficiosPrevidenciariosIgnorado": "true"}.items():
        assert leva.get(caminho) == valor, caminho
    assert "idade" not in leva          # há a data de nascimento
    donos = {d.findtext("numero"): d.findtext("dono") for d in etree.fromstring(
        r["xml"].encode()).iter("documentos", "documentosFalecido")}
    assert donos[CPF_A] == "FALECIDO" and donos[CPF_B] == "FILIACAO_OBITO"


@pytest.mark.parametrize("especie", sorted(CHEIOS))
def test_a_ida_e_volta_nao_muda_nada(con, especie):
    """O que o XML leva, visto depois no SIRC, não é mudança nenhuma."""
    cheio, info = CHEIOS[especie]
    aid = cheio(con)
    r = _montar(con, aid, informados=info)
    la = {c: v for c, v in ALT.no_xml(especie, r["xml"]).items()
          if c in ALT.caminhos(especie)}
    r2 = _montar(con, aid, la, informados=info)
    assert (r2["recusas"], r2["muda"], r2["acrescenta"]) == ([], [], [])
    assert r2["xml"] == r["xml"]


# ------------------------------------------------ recusa em vez de apagar


@pytest.mark.parametrize("especie", sorted(CHEIOS))
def test_nenhum_campo_da_sirc_some_calado(con, especie, monkeypatch):
    """Campo por campo: a SIRC tem, a casa deixou de ter — recusa, e diz qual."""
    cheio, info = CHEIOS[especie]
    aid = cheio(con)
    r = _montar(con, aid, informados=info)
    la = {c: v for c, v in ALT.no_xml(especie, r["xml"]).items()
          if c in ALT.caminhos(especie)}
    verdadeira = ALT._da_ficha
    for caminho in r["valores"]:
        if caminho in info:
            continue

        def sem(*a, _tira=caminho):
            f = verdadeira(*a)
            f.valores.pop(_tira)
            return f
        monkeypatch.setattr(ALT, "_da_ficha", sem)
        r2 = _montar(con, aid, la, informados=info)
        assert r2["xml"] == "", caminho
        assert any(caminho in x for x in r2["recusas"]), caminho


@pytest.mark.parametrize("especie", sorted(CHEIOS))
def test_o_que_a_sirc_tem_e_a_ficha_nao_recusa(con, especie):
    cheio, info = CHEIOS[especie]
    aid = cheio(con)
    levados = set(_montar(con, aid, informados=info)["valores"])
    for caminho in ALT.caminhos(especie):
        if caminho in levados:
            continue
        r = _montar(con, aid, {caminho: "valor de lá"}, informados=info)
        assert r["xml"] == "" and any(caminho in x for x in r["recusas"])
    for bloco in ALT.blocos_que_nao_leva(especie):
        r = _montar(con, aid, {bloco: "1"}, informados=info)
        assert r["xml"] == "" and any("não leva" in x for x in r["recusas"])
    r = _montar(con, aid, {"outra coisa na SIRC": "título"}, informados=info)
    assert r["xml"] == ""


@pytest.mark.parametrize("especie", sorted(CHEIOS))
def test_a_serializacao_que_perde_um_campo_recusa(con, especie, monkeypatch):
    cheio, info = CHEIOS[especie]
    aid = cheio(con)
    verdadeiro = ALT._xml
    monkeypatch.setattr(ALT, "_xml", lambda e, v: verdadeiro(
        e, {c: x for c, x in v.items() if not c.endswith("dataRegistro")}))
    r = _montar(con, aid, informados=info)
    assert r["xml"] == ""
    assert r["recusas"] == ["«dataRegistro»: perdeu-se ao montar o XML"]


def _conjuge1_chamado(con, aid, nome):
    _pessoa(con, aid, "NUBENTE1", nome=nome, nome_norm=nome.lower())


@pytest.mark.parametrize("la, vai", [("Não", True), ("false", True),
                                     ("Sim", False), ("true", False)])
def test_o_nome_especial_da_sirc_nao_se_desfaz(con, la, vai):
    aid = _casamento_cheio(con)
    # «FULANO» é palavra especial do manual (4.1): o nome tem de ser comum.
    _conjuge1_chamado(con, aid, "BELTRANO EXEMPLO")
    caminho = "conjuge1/nomeEspecial"
    r = _montar(con, aid, {caminho: la}, informados=INFO_CASAMENTO)
    assert bool(r["xml"]) is vai
    if not vai:
        r = _montar(con, aid, {caminho: la},
                    informados={**INFO_CASAMENTO, caminho: "true"})
        assert "<nomeEspecial>true</nomeEspecial>" in r["xml"]


@pytest.mark.parametrize("nome, especial", [("BELTRANO EXEMPLO", "false"),
                                            ("FULANO EXEMPLO", "true"),
                                            ("JOSE NAO DECLARADO", "true")])
def test_o_nome_especial_sai_pela_regua_da_remessa(con, nome, especial):
    """Sem ato, o `nomeEspecial` segue `sirc_remessa.nome_especial` (T057), e
    não um «false» fixo: o SIRC recusa o nome especial sem a marca."""
    aid = _casamento_cheio(con)
    _conjuge1_chamado(con, aid, nome)
    r = _montar(con, aid, informados=INFO_CASAMENTO)
    assert r["recusas"] == []
    _valida("CASAMENTO", r["xml"])
    assert ALT.no_xml("CASAMENTO", r["xml"])["conjuge1/nomeEspecial"] == especial


def test_informar_o_que_a_sirc_tem_leva(con):
    aid = _casamento_cheio(con)
    caminho = "conjuge1/complementoLogradouroConjuge"
    r = _montar(con, aid, {caminho: "casa dos fundos"},
                informados={**INFO_CASAMENTO, caminho: "casa dos fundos"})
    assert r["recusas"] == []
    assert ALT.no_xml("CASAMENTO", r["xml"])[caminho] == "casa dos fundos"


def test_o_ignorado_da_sirc_nao_e_valor_e_vira_acrescimo(con):
    """O caso real: lá o CPF está «ignorado», e aqui ele existe."""
    aid = _casamento_cheio(con)
    caminho = "conjuge2/documentosConjuge[CPF]/numero"
    r = _montar(con, aid, {caminho: "Ignorado"}, informados=INFO_CASAMENTO)
    assert r["recusas"] == [] and (caminho, CPF_B) in r["acrescenta"]


def test_a_mudanca_aparece(con):
    aid = _casamento_cheio(con)
    r = _montar(con, aid, {"conjuge1/bairroConjuge": "Centro",
                           "dataPublicacaoProclamas": "01/08/2026"},
                informados=INFO_CASAMENTO)
    assert r["muda"] == [("conjuge1/bairroConjuge", "Centro", "Vila Nova")]


# ------------------------------------------------ o que a ficha tem e não cabe


@pytest.mark.parametrize("papel, campos, caminho", [
    ("NUBENTE1", {"documento_tipo": "CNH", "documento_numero": "98765432100"},
     "conjuge1/documentosConjuge[CNH]/dataEmissao"),
    ("NUBENTE2", {"documento_orgao": "Instituto Exemplo"},
     "conjuge2/documentosConjuge[RG]/orgaoEmissao"),
    ("NUBENTE1", {"documento_tipo": "CIRG", "documento_numero": "1"},
     "conjuge1/documentosConjuge[?]"),
    ("NUBENTE1", {"nacionalidade": "portuguesa"}, "conjuge1/nacionalidade"),
    ("NUBENTE1", {"naturalidade_pais": "Portugal"}, "conjuge1/paisNascimento"),
    ("NUBENTE1", {"data_nascimento": "1990"}, "conjuge1/dataNascimento"),
    ("MAE_NUBENTE1", {"nome": "A" * 101}, "conjuge1/filiacoesConjuge[1]/nome"),
    ("PAI_NUBENTE2", {"bairro": "Outro Bairro"},
     "conjuge2/filiacoesConjuge[2]/complementoLogradouro"),
])
def test_o_que_a_ficha_tem_e_o_xml_nao_leva_recusa(con, papel, campos, caminho):
    aid = _casamento_cheio(con)
    _pessoa(con, aid, papel, **campos)
    r = _montar(con, aid, informados=INFO_CASAMENTO)
    assert r["xml"] == "" and any(f"«{caminho}»" in x for x in r["recusas"])


def test_a_profissao_sem_codigo_recusa(con):
    r = _montar(con, _casamento_cheio(con))
    assert r["xml"] == "" and len(r["recusas"]) == 2
    assert all("codigoOcupacaoSDC" in x for x in r["recusas"])


@pytest.mark.parametrize("coluna, valor, caminho", [
    ("hora_fato", "10h20", "horaObito"), ("numero_do", "123", "declaracaoObito"),
    ("cor_raca", "AZUL", "corPele"), ("ibge_natureza_obito", "7", "tipoMorte"),
    ("causa_morte", "x" * 1025, "causaMorteConhecida"),
])
def test_o_campo_do_obito_que_nao_cabe_recusa(con, coluna, valor, caminho):
    aid = _obito_cheio(con)
    con.execute(f"UPDATE rc_assentos SET {coluna}=? WHERE id=?", (valor, aid))
    con.commit()
    r = _montar(con, aid, informados=INFO_OBITO)
    assert r["xml"] == "" and any(f"«{caminho}»" in x for x in r["recusas"])


def test_o_municipio_fora_da_tabela_vai_em_texto(con):
    aid = _casamento_cheio(con, municipio=False)
    r = _montar(con, aid, informados=INFO_CASAMENTO)
    assert r["recusas"] == []
    _valida("CASAMENTO", r["xml"])
    leva = ALT.no_xml("CASAMENTO", r["xml"])
    assert leva["conjuge1/textoLivreMunicipioNaturalidade"] == "Cidade Exemplo/MA"
    assert leva["conjuge1/textoLivreMunicipioLogradouro"] == "Cidade Exemplo/MA"
    assert leva["conjuge1/codigoIBGEUFNaturalidade"] == "21"
    assert "conjuge1/codigoIBGEMunicipioLogradouroConjugeIgnorado" not in leva


def test_o_pai_declarado_ausente_nao_vira_nome(con):
    aid = _obito_cheio(con)
    _pessoa(con, aid, "PAI", nome="IGNORADO")
    r = _montar(con, aid, informados=INFO_OBITO)
    assert r["recusas"] == []
    leva = ALT.no_xml("OBITO", r["xml"])
    assert leva["filiacoesObito[1]/nomeIgnorado"] == "true"
    assert "filiacoesObito[1]/nome" not in leva


def test_informar_contra_a_ficha_recusa(con):
    aid = _casamento_cheio(con)
    r = _montar(con, aid, informados={**INFO_CASAMENTO,
                                      "conjuge1/nome": "OUTRO NOME"})
    assert r["xml"] == "" and "corrija na ficha" in r["recusas"][0]
    r = _montar(con, aid, informados={**INFO_CASAMENTO, "inventado": "1"})
    assert r["xml"] == "" and "não tem esse campo" in r["recusas"][0]


def test_o_codigo_errado_nao_passa_no_xsd(con):
    r = _montar(con, _casamento_cheio(con), informados={
        **INFO_CASAMENTO, "conjuge1/codigoOcupacaoSDC": "lavrador"})
    assert r["xml"] == "" and any("XSD" in x for x in r["recusas"])


# ------------------------------------------------ as travas


def test_sem_retrato_de_hoje_e_da_mesma_matricula_nao_monta(con):
    aid = _casamento_cheio(con)
    r = ALT.montar(con, aid, retrato=None, informados=INFO_CASAMENTO, hoje=HOJE)
    assert r["xml"] == "" and "falta o retrato" in r["recusas"][0]
    for k in ({"conferido_em": "2026-11-30"}, {"conferido_em": None},
              {"matricula_na_sirc": "1" * 32}, {"matricula_na_sirc": ""}):
        r = _montar(con, aid, informados=INFO_CASAMENTO, **k)
        assert r["xml"] == "" and len(r["recusas"]) == 1


@pytest.mark.parametrize("situacao", [None, "REJEITADO"])
def test_so_o_que_ja_foi_enviado(con, situacao):
    aid = _casamento_cheio(con)
    if situacao:
        con.execute("UPDATE ge_envios SET situacao=?", (situacao,))
    else:
        con.execute("DELETE FROM ge_envios")
    con.commit()
    r = _montar(con, aid, informados=INFO_CASAMENTO)
    assert r["xml"] == "" and "não há envio" in r["recusas"][0]


@pytest.mark.parametrize("tipo", ["AVERBACAO", "ANOTACAO", "RETIFICACAO"])
def test_com_ato_recusa(con, tipo):
    aid = _casamento_cheio(con)
    _ato(con, aid, tipo=tipo)
    con.commit()
    r = _montar(con, aid, informados=INFO_CASAMENTO)
    assert r["xml"] == "" and "as apagaria" in r["recusas"][0]


@pytest.mark.parametrize("coluna, valor, trecho", [
    ("especie", "NASCIMENTO", "só se monta para"),
    ("especie", "CASAMENTO_RELIGIOSO", "só se monta para"),
    ("situacao", "CANCELADO", "não está ativo"),
    ("matricula", None, "matrícula"), ("matricula", "123", "matrícula"),
])
def test_o_assento_que_nao_serve(con, coluna, valor, trecho):
    aid = _casamento_cheio(con)
    con.execute(f"UPDATE rc_assentos SET {coluna}=? WHERE id=?", (valor, aid))
    con.commit()
    r = _montar(con, aid, informados=INFO_CASAMENTO)
    assert r["xml"] == "" and any(trecho in x for x in r["recusas"])


def test_o_assento_que_nao_existe(con):
    with pytest.raises(ALT.AlteracaoError):
        ALT.montar(con, 99999, retrato={})


def test_a_divergencia_de_cpf_aparece(con):
    aid = _obito_cheio(con)
    _pessoa(con, aid, "FALECIDO", documento_tipo="CPF", documento_numero="12345678909")
    _pessoa(con, aid, "MAE", documento_numero="")
    r = _montar(con, aid, informados=INFO_OBITO)
    assert r["recusas"] == [] and len(r["conferir"]) == 1


# ------------------------------------------------ a tela


def _entrar(casa):
    cli = casa["app"].test_client()
    html = cli.get("/login").get_data(as_text=True)
    cli.post("/login", data={"csrf_token": _token(html), "username": "mario",
                             "password": SENHA})
    return cli


def test_a_tela_monta_mostra_e_nao_grava(casa, con):
    aid = _casamento_cheio(con)
    cli, url = _entrar(casa), f"/rcpn/{aid}/sirc-alteracao"

    def tudo():
        return [con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in (
            "ge_envios", "rc_assentos", "rc_pessoas", "rc_atos", "audit_logs")]
    html = cli.get(url).get_data(as_text=True)
    assert "&lt;movimentoCasamentoTO&gt;" not in html
    antes = tudo()
    dados = {"csrf_token": _token(html), "conferi": "1",
             "matricula": con.execute("SELECT matricula FROM rc_assentos WHERE id=?",
                                      (aid,)).fetchone()[0],
             **{f"info:{c}": v for c, v in INFO_CASAMENTO.items()},
             "la:conjuge1/bairroConjuge": "Centro"}
    html = cli.post(url, data=dados).get_data(as_text=True)
    assert "&lt;registroCasamentoAlteracao&gt;" in html and "Centro" in html
    assert tudo() == antes
    for tira, poe in (("conferi", {}), (None, {"outra": "título de eleitor"}),
                      (None, {"la:averbacoesCasamento": "1"})):
        d = {**{k: v for k, v in dados.items() if k != tira}, **poe}
        html = cli.post(url, data=d).get_data(as_text=True)
        assert "&lt;registroCasamentoAlteracao&gt;" not in html
        assert "motivo(s) para não montar" in html


def test_a_tela_nao_tem_envio_nem_arquivo(casa, con):
    aid = _casamento_cheio(con)
    html = _entrar(casa).get(f"/rcpn/{aid}/sirc-alteracao").get_data(as_text=True)
    miolo = html[html.index("SIRC — alteração sem ato</h1>"):]
    assert re.findall(r"<button[^>]*>([^<]*)", miolo.split("</form>")[0]) == [
        "Montar e mostrar"]
    assert "enviar" not in miolo.split("</form>")[0].lower().replace(
        "não envia", "").replace("enviar sozinh", "")


def test_o_assento_de_outra_especie_na_tela(casa, con):
    aid = _casamento_cheio(con)
    con.execute("UPDATE rc_assentos SET especie='NASCIMENTO' WHERE id=?", (aid,))
    con.commit()
    html = _entrar(casa).get(f"/rcpn/{aid}/sirc-alteracao").get_data(as_text=True)
    assert "só se monta para óbito e casamento civil" in html
    assert "Montar e mostrar" not in html


def test_o_modulo_nao_fala_com_a_rede():
    fonte = (RAIZ / "sirc_alteracao.py").read_text(encoding="utf-8") + (
        RAIZ / "sirc_alteracao_web.py").read_text(encoding="utf-8")
    for proibido in ("sirc_cliente", "requests", "urllib", "transaction(",
                     "escrever(", "arquivo_mrc", "centrais_cred"):
        assert proibido not in fonte, proibido


@pytest.mark.parametrize("especie, tem", [("CASAMENTO", True),
                                          ("NASCIMENTO", False)])
def test_a_ficha_leva_a_tela(casa, con, especie, tem):
    aid = _casamento_cheio(con)
    con.execute("UPDATE rc_assentos SET especie=? WHERE id=?", (especie, aid))
    con.commit()
    html = _entrar(casa).get(f"/rcpn/{aid}").get_data(as_text=True)
    assert (f"/rcpn/{aid}/sirc-alteracao" in html) is tem
