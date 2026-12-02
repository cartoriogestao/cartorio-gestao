"""O CPF que a casa tem fora da ficha da pessoa — 01/12/2026 (S010).

    · óbito com o RG na ficha e o CPF em `cpf_registrado` saía com o CPF
      «ignorado» no SIRC e vazio na CRC;
    · casamento com a CNH ou o RG na ficha e o CPF na habilitação, também;
    · a CNH e o RG nunca viram CPF, e na dúvida nada se usa.

Os XML passam no XSD das duas Centrais (`schemas/`, `schemas/sirc/`).
Nomes e números fictícios.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from lxml import etree

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import crc_carga as CRC                                          # noqa: E402
import rc_cpf_das_cargas as CPFS                                 # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_remessa import (                                  # noqa: E402,F401
    AGORA, _assento_casamento, _assento_natimorto, _assento_obito, _con,
    _matricula_casamento, casa)

CNS = "000000"
# Fictícios; os três primeiros passam no módulo 11.
CPF_A, CPF_B, CPF_C = "52998224725", "11144477735", "12345678909"
NAO_E_CPF = "01234567899"
NASC = {1: "1990-01-02", 2: "1992-03-04"}


def _xsd(nome):
    pasta = RAIZ / ("schemas" if nome.startswith("carga") else "schemas/sirc")
    return etree.XMLSchema(etree.parse(str(pasta / nome)))


def _doc(xml, xsd):
    doc = etree.fromstring(xml.encode("utf-8"))
    esquema = _xsd(xsd)
    assert esquema.validate(doc), [str(e) for e in esquema.error_log]
    return doc


def _tag(doc, tag):
    achado = doc.findall(f".//{tag}")
    return (achado[0].text or "") if achado else None


def _documento(con, aid, papel, tipo, numero):
    con.execute("UPDATE rc_pessoas SET documento_tipo=?, documento_numero=? "
                "WHERE assento_id=? AND papel=?", (tipo, numero, aid, papel))
    con.commit()


# ------------------------------------------------ o óbito


def _obito(con, *, ficha=(None, None), coluna=None, **extras):
    aid = _assento_obito(con, numero=extras.pop("numero", 7))
    con.execute("UPDATE rc_assentos SET cpf_registrado=?, "
                "ibge_natureza_obito='1', obito_possui_bens='NAO', "
                "cor_raca='PARDA' WHERE id=?", (coluna, aid))
    _documento(con, aid, "FALECIDO", *ficha)
    return aid


def _sirc(con, aid):
    r = dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, hora_fato, dnv, cpf_registrado, regime_bens "
        "FROM rc_assentos WHERE id=?", (aid,)).fetchone())
    r["onde"] = "rc_assentos"
    m = SIRC.montar(con, [r], cns=CNS)
    assert not m["retidos"], m["retidos"]
    especie = m["lotes"][0]["especie"]
    doc = _doc(m["lotes"][0]["xml"], "MovimentoObitoTO.xsd" if especie in (
        "OBITO", "NATIMORTO") else "MovimentoCasamentoTO.xsd")
    assert m["lotes"][0]["avisos"] == []
    return doc, m


def _crc(con, aid):
    r = CRC.montar(con, [aid], cns=CNS)
    assert not r["retidos"], r["retidos"]
    return _doc(r["xml"], "cargaRegistrosCompleto.xsd"), r


def _avisos_sirc(m):
    return [x for item in m["a_conferir"] for x in item["conferir"]]


def _avisos_crc(r):
    return [x for item in r["a_arrumar"] for x in item["arrumar"]
            if "CPF" in x]


@pytest.mark.parametrize("ficha, coluna, vai", [
    (("RG", "999999"), CPF_A, CPF_A),          # o caso real
    (("RG", "999999"), "-".join((CPF_A[:9], CPF_A[9:])), CPF_A),
    ((None, None), CPF_A, CPF_A),
    (("CPF", ""), CPF_A, CPF_A),               # o tipo da tela, sem número
    (("CPF", CPF_B), "", CPF_B),               # como sempre foi
    (("CPF", CPF_B), CPF_B, CPF_B),
    (("CNH", "98765432100"), "", ""),          # CNH nunca vira CPF
    (("RG", CPF_A), "", ""),
])
def test_o_cpf_do_falecido_vem_da_ficha_ou_do_campo(casa, ficha, coluna, vai):
    con = _con(casa)
    aid = _obito(con, ficha=ficha, coluna=coluna)
    doc, m = _sirc(con, aid)
    numeros = [d.findtext("numero") for d in doc.findall(".//documentosFalecido")]
    assert numeros == ([vai] if vai else [])
    assert _tag(doc, "cpfFalecidoIgnorado") == ("false" if vai else "true")
    crc, r = _crc(con, aid)
    assert _tag(crc, "CPFFALECIDO") == vai
    assert _avisos_sirc(m) == [] and _avisos_crc(r) == []


def test_o_rg_do_falecido_continua_indo_na_crc(casa):
    con = _con(casa)
    crc, _ = _crc(con, _obito(con, ficha=("RG", "999999"), coluna=CPF_A))
    assert crc.findtext(".//DOCUMENTOS/TIPO_DOC") == "RG"
    assert crc.findtext(".//DOCUMENTOS/NUMERO") == "999999"
    assert _tag(crc, "CPFFALECIDO") == CPF_A


@pytest.mark.parametrize("ficha, coluna, vai, trecho", [
    (("CPF", CPF_B), CPF_A, CPF_B, "Vai o da ficha"),
    (("CPF", NAO_E_CPF), CPF_A, "", "nenhum dos dois vai"),
    (("RG", "999999"), NAO_E_CPF, "", "não é um CPF válido"),
    (("RG", "999999"), "conforme certidão", "", "não é um CPF válido"),
    (("CNH", CPF_A), CPF_A, "", "documento CNH"),
    (("RG", CPF_A), CPF_A, "", "documento RG"),
])
def test_a_duvida_aparece_e_nao_retem(casa, ficha, coluna, vai, trecho):
    con = _con(casa)
    aid = _obito(con, ficha=ficha, coluna=coluna)
    doc, m = _sirc(con, aid)
    assert [d.findtext("numero") for d in doc.findall(".//documentosFalecido")
            ] == ([vai] if vai else [])
    crc, r = _crc(con, aid)
    assert _tag(crc, "CPFFALECIDO") == vai
    for avisos in (_avisos_sirc(m), _avisos_crc(r)):
        assert len(avisos) == 1 and trecho in avisos[0]
        assert CPF_A not in avisos[0] and CPF_B not in avisos[0]


def test_o_cpf_do_declarante_no_campo_nao_vira_o_do_falecido(casa):
    con = _con(casa)
    aid = _obito(con, ficha=("RG", "999999"), coluna=CPF_A)
    _documento(con, aid, "DECLARANTE", "CPF", CPF_A)
    doc, m = _sirc(con, aid)
    assert doc.findall(".//documentosFalecido") == []
    assert "outra pessoa" in _avisos_sirc(m)[0]
    crc, _ = _crc(con, aid)
    assert _tag(crc, "CPFFALECIDO") == "" and _tag(crc, "CPFDECLARANTE") == CPF_A


def test_o_natimorto_nao_puxa_o_campo(casa):
    con = _con(casa)
    aid = _assento_natimorto(con)
    con.execute("UPDATE rc_assentos SET cpf_registrado=? WHERE id=?",
                (CPF_A, aid))
    con.commit()
    doc, m = _sirc(con, aid)
    assert doc.findall(".//documentosFalecido") == []
    assert m["a_conferir"] == []


# ------------------------------------------------ o casamento


def _casamento(con, *, fichas=((None, None), (None, None)), numero=8,
               nasc=NASC):
    aid = _assento_casamento(con, numero=numero, nubente1="FULANO EXEMPLO",
                             nubente2="SICRANA EXEMPLO",
                             matricula=_matricula_casamento(termo=numero, ano=2026))
    for n in (1, 2):
        con.execute("UPDATE rc_pessoas SET data_nascimento=? WHERE "
                    "assento_id=? AND papel=?", (nasc[n], aid, f"NUBENTE{n}"))
        _documento(con, aid, f"NUBENTE{n}", *fichas[n - 1])
    return aid


def _hab(con, *, assento=None, docs=(CPF_A, CPF_B), situacao="CELEBRADO",
         nomes=("Fulano Exemplo", "Sicrana Exemplo"), nasc=NASC):
    from pt_schema import normalizar_nome
    cur = con.execute(
        """INSERT INTO hc_habilitacoes (data_entrada, tipo, situacao,
               nubente1_nome, nubente1_nome_norm, nubente1_nascimento,
               nubente1_documento, nubente2_nome, nubente2_nome_norm,
               nubente2_nascimento, nubente2_documento, casamento_assento_id,
               criado_em) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (AGORA[:10], "CIVIL", situacao, nomes[0], normalizar_nome(nomes[0]),
         nasc[1], docs[0], nomes[1], normalizar_nome(nomes[1]), nasc[2],
         docs[1], assento, AGORA))
    con.commit()
    return int(cur.lastrowid)


def _pelo_json(con, aid, hid):
    con.execute("UPDATE rc_assentos SET dados_json=? WHERE id=?",
                (json.dumps({"habilitacao_id": hid}), aid))
    con.commit()


def _conferir(con, aid, esperados):
    doc, m = _sirc(con, aid)
    for n, vai in zip((1, 2), esperados):
        c = doc.find(f".//conjuge{n}")
        docs = c.findall("documentosConjuge")
        assert [d.findtext("numero") for d in docs] == ([vai] if vai else [])
        assert [d.findtext("tipo") for d in docs] == (["CPF"] if vai else [])
        assert c.findtext("cpfConjugeIgnorado") == ("false" if vai else "true")
    crc, r = _crc(con, aid)
    assert [_tag(crc, f"CPFCONJUGE{n}") for n in (1, 2)] == list(esperados)
    return _avisos_sirc(m), _avisos_crc(r)


CNH_E_RG = (("CNH", "98765432100"), ("RG", "999999"))


@pytest.mark.parametrize("como", ["celebrada", "json", "as duas"])
def test_o_cpf_dos_conjuges_vem_da_habilitacao_ligada(casa, como):
    """O caso real: CNH de um e RG da outra na ficha, CPF na habilitação."""
    con = _con(casa)
    aid = _casamento(con, fichas=CNH_E_RG)
    hid = _hab(con, assento=None if como == "json" else aid)
    if como != "celebrada":
        _pelo_json(con, aid, hid)
    assert _conferir(con, aid, (CPF_A, CPF_B)) == ([], [])


def test_a_habilitacao_com_os_nubentes_trocados(casa):
    con = _con(casa)
    aid = _casamento(con)
    _hab(con, assento=aid, nomes=("Sicrana Exemplo", "Fulano Exemplo"),
         nasc={1: NASC[2], 2: NASC[1]}, docs=(CPF_B, CPF_A))
    assert _conferir(con, aid, (CPF_A, CPF_B)) == ([], [])


def test_sem_ligacao_exige_nome_e_nascimento_e_uma_so(casa):
    con = _con(casa)
    aid = _casamento(con)
    _hab(con)
    assert _conferir(con, aid, (CPF_A, CPF_B)) == ([], [])
    _hab(con)                              # a segunda igual: não se escolhe
    for avisos in _conferir(con, aid, ("", "")):
        assert len(avisos) == 2 and all("mais de uma" in a for a in avisos)


@pytest.mark.parametrize("mudanca", [
    {"nasc": {1: "1990-01-03", 2: NASC[2]}},
    {"nasc": {1: None, 2: NASC[2]}},
    {"nomes": ("Fulano Exemplo", "Sicrana Outra")},
    {"situacao": "ARQUIVADO"},
    {"situacao": "EM_ANALISE"},
])
def test_sem_ligacao_e_com_diferenca_nao_usa(casa, mudanca):
    con = _con(casa)
    aid = _casamento(con)
    _hab(con, **mudanca)
    assert _conferir(con, aid, ("", "")) == ([], [])


def test_sem_ligacao_a_ficha_sem_nascimento_nao_usa(casa):
    con = _con(casa)
    aid = _casamento(con, nasc={1: None, 2: NASC[2]})
    _hab(con)
    assert _conferir(con, aid, ("", "")) == ([], [])


def test_a_habilitacao_de_outro_casamento_nao_serve(casa):
    con = _con(casa)
    outro = _casamento(con, numero=9)
    aid = _casamento(con)
    hid = _hab(con, assento=outro)
    assert _conferir(con, aid, ("", "")) == ([], [])
    _pelo_json(con, aid, hid)
    for avisos in _conferir(con, aid, ("", "")):
        assert all("ligada a outro casamento" in a for a in avisos)
        assert len(avisos) == 2


@pytest.mark.parametrize("mudanca", [
    {"nomes": ("Fulano Exemplo", "Sicrana Outra")},
    {"nasc": {1: "1980-01-01", 2: NASC[2]}},
])
def test_a_ligacao_com_outro_casal_avisa_e_nao_usa(casa, mudanca):
    con = _con(casa)
    aid = _casamento(con)
    _hab(con, assento=aid, **mudanca)
    for avisos in _conferir(con, aid, ("", "")):
        assert len(avisos) == 2
        assert all("não é o da ficha" in a for a in avisos)


def test_duas_habilitacoes_ligadas_nao_se_escolhe(casa):
    con = _con(casa)
    aid = _casamento(con)
    _hab(con, assento=aid)
    _pelo_json(con, aid, _hab(con))
    for avisos in _conferir(con, aid, ("", "")):
        assert all("mais de uma habilitação ligada" in a for a in avisos)


def test_vale_o_cpf_da_ficha_e_a_diferenca_aparece(casa):
    con = _con(casa)
    aid = _casamento(con, fichas=(("CPF", CPF_C), ("RG", "999999")))
    _hab(con, assento=aid)
    for avisos in _conferir(con, aid, (CPF_C, CPF_B)):
        assert len(avisos) == 1
        assert "primeiro cônjuge" in avisos[0] and "Vai o da ficha" in avisos[0]


def test_com_os_dois_cpf_na_ficha_a_ligacao_ruim_nao_incomoda(casa):
    con = _con(casa)
    aid = _casamento(con, fichas=(("CPF", CPF_A), ("CPF", CPF_B)))
    _hab(con, assento=aid, nomes=("Outro Qualquer", "Outra Qualquer"))
    assert _conferir(con, aid, (CPF_A, CPF_B)) == ([], [])


@pytest.mark.parametrize("docs, fichas, esperados, trecho", [
    ((NAO_E_CPF, CPF_B), CNH_E_RG, ("", CPF_B), "não é um CPF válido"),
    (("RG 999999", CPF_B), CNH_E_RG, ("", CPF_B), "não é um CPF válido"),
    ((CPF_A, CPF_B), (("CNH", CPF_A), ("RG", "9")), ("", CPF_B), "documento CNH"),
    ((CPF_B, CPF_B), (("CPF", CPF_B), ("RG", "9")), (CPF_B, ""), "outra pessoa"),
])
def test_o_documento_da_habilitacao_que_nao_e_cpf(casa, docs, fichas,
                                                  esperados, trecho):
    con = _con(casa)
    aid = _casamento(con, fichas=fichas)
    _hab(con, assento=aid, docs=docs)
    for avisos in _conferir(con, aid, esperados):
        assert len(avisos) == 1 and trecho in avisos[0]


def test_o_mesmo_cpf_para_os_dois_nao_vai(casa):
    con = _con(casa)
    aid = _casamento(con, fichas=CNH_E_RG)
    _hab(con, assento=aid, docs=(CPF_A, CPF_A))
    for avisos in _conferir(con, aid, ("", "")):
        assert len(avisos) == 1 and "mesmo CPF para os dois" in avisos[0]


def test_sem_habilitacao_nada_muda(casa):
    con = _con(casa)
    aid = _casamento(con, fichas=(("CPF", CPF_A), ("CNH", CPF_B)))
    assert _conferir(con, aid, (CPF_A, "")) == ([], [])


def test_o_json_estragado_nao_derruba(casa):
    con = _con(casa)
    aid = _casamento(con, fichas=CNH_E_RG)
    con.execute("UPDATE rc_assentos SET dados_json='[1' WHERE id=?", (aid,))
    con.commit()
    assert _conferir(con, aid, ("", "")) == ([], [])
    con.execute("UPDATE rc_assentos SET dados_json='[1]' WHERE id=?", (aid,))
    con.commit()
    assert _conferir(con, aid, ("", "")) == ([], [])


# ------------------------------------------------ a tela e o automático


def test_a_tela_do_sirc_mostra_o_que_conferir(casa):
    from test_sirc_remessa import SENHA, _token
    con = _con(casa)
    _obito(con, ficha=("CPF", CPF_B), coluna=CPF_A)
    cli = casa["app"].test_client()
    html = cli.get("/login").get_data(as_text=True)
    cli.post("/login", data={"csrf_token": _token(html), "username": "mario",
                             "password": SENHA})
    html = cli.get("/rcpn/sirc").get_data(as_text=True)
    assert "vão no arquivo com o CPF a conferir" in html
    assert "diferente do que está no campo do assento" in html


def test_o_automatico_nao_leva_o_que_pede_conferencia(casa, monkeypatch):
    from datetime import datetime

    import sirc_envio_auto as AUTO
    con = _con(casa)
    aid = _obito(con, ficha=("CPF", CPF_B), coluna=CPF_A)
    monkeypatch.setattr(AUTO.LAV, "o_que_falta", lambda *_a, **_k: [])
    monkeypatch.setattr(AUTO.GCF, "assentos_fora_da_cobranca", lambda _c: set())
    monkeypatch.setattr(AUTO.SIRC, "o_que_falta", lambda *_a, **_k: [])
    agora = datetime.fromisoformat(AGORA[:16])
    c = AUTO.candidatos(con, agora=agora.replace(hour=23), carencia_h=1,
                        dias_max=5)
    assert c["prontos"] == [] and c["fora"] == {"CPF a conferir": [aid]}
    _documento(con, aid, "FALECIDO", "CPF", CPF_A)
    c = AUTO.candidatos(con, agora=agora.replace(hour=23), carencia_h=1,
                        dias_max=5)
    assert [p["assento_id"] for p in c["prontos"]] == [aid]


def test_so_le(casa):
    """A porta não grava: o assento, as pessoas e a habilitação ficam iguais."""
    con = _con(casa)
    aid = _casamento(con, fichas=CNH_E_RG)
    _hab(con, assento=aid)

    def tudo():
        return [[tuple(r) for r in con.execute(f"SELECT * FROM {t} ORDER BY id")]
                for t in ("rc_assentos", "rc_pessoas", "hc_habilitacoes")]
    antes = tudo()
    _conferir(con, aid, (CPF_A, CPF_B))
    assert tudo() == antes
    assert CPFS.do_assento(con, {"especie": "NASCIMENTO", "id": aid}, {}) == {}
