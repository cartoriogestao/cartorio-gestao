"""Código de Normas do TJMA (Prov. COGEX 28/2026), arts. 774 a 880 — o Tabelionato de Notas.

Cada teste TENTA DESCUMPRIR uma regra da norma — pela camada de serviço, e pela
rota só quando a regra mora só nela — e confere que o sistema recusa, avisa ou
corrige. Onde o sistema ainda deixa passar, o teste fica em `xfail(strict=True)`
com «LACUNA art. N» e o corpo afirma o comportamento CORRETO: falha hoje e passa
quando a trava existir.

Só dados fictícios: Cidade Exemplo, CNS 000000, nomes «Exemplo», CPF gerado aqui
com dígito verificador válido.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
RAIZ = TESTS.parent
for _p in (str(RAIZ), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from banco_de_teste import conexao_de_teste   # noqa: E402

import notas_anotacoes as NA                   # noqa: E402
import notas_certidao as NCE                   # noqa: E402
import notas_censec as NC                      # noqa: E402
import notas_comunicacao_origem as NCO         # noqa: E402
import notas_doi as NDOI                       # noqa: E402
import notas_fases as NF                       # noqa: E402
import notas_livro as NL                       # noqa: E402
import notas_schema as NS                      # noqa: E402
import notas_teor as NT                        # noqa: E402
from notas_schema import init_notas_schema     # noqa: E402
from ri_modelos_atos import pendencias as pendencias_modelo  # noqa: E402

AGORA = "2026-11-10T10:00:00"
HOJE = "2026-11-10"
EXTENSO = "dez dias do mês de novembro do ano de dois mil e vinte e seis"
SV = {
    "unit_name": "SERVENTIA EXTRAJUDICIAL DO OFÍCIO ÚNICO DE CIDADE EXEMPLO",
    "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
    "serventia_titulo": "Tabelião e Oficial de Registro",
    "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
}
SENHA = "Senha#12345"


def _cpf(base9: str) -> str:
    """CPF fictício com os dois dígitos verificadores certos."""
    nums = [int(c) for c in base9]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(nums))
        dv = (soma * 10) % 11
        nums.append(0 if dv == 10 else dv)
    return "".join(map(str, nums))


CPF_A = _cpf("390533447")
CPF_B = _cpf("275148396")
CPF_C = _cpf("608172934")
CPF_D = _cpf("814026573")


# ------------------------------------------------------------------ o banco solto

@pytest.fixture()
def con():
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_notas_schema(c)
    yield c
    c.close()


def _ato(con, tipo="ESCRITURA", situacao="EM_LAVRATURA", data=HOJE, **campos) -> int:
    campos = {"tipo": tipo, "situacao": situacao, "data": data, "criado_em": AGORA,
              **campos}
    if tipo in NL.LIVRO_DO_ATO and "serie" not in campos:
        campos["serie"] = NL.LIVRO_DO_ATO[tipo]
    cols = ", ".join(campos)
    marcas = ", ".join("?" for _ in campos)
    cur = con.execute(f"INSERT INTO nt_atos ({cols}) VALUES ({marcas})", list(campos.values()))
    return int(cur.lastrowid)


def _parte(con, ato_id, nome, qualificacao, documento=None, ordem=1, **campos) -> int:
    campos = {"ato_id": ato_id, "nome": nome, "nome_norm": nome.lower(),
              "qualificacao": qualificacao, "documento": documento, "ordem": ordem,
              "criado_em": AGORA, **campos}
    cols = ", ".join(campos)
    marcas = ", ".join("?" for _ in campos)
    cur = con.execute(f"INSERT INTO nt_ato_partes ({cols}) VALUES ({marcas})",
                      list(campos.values()))
    return int(cur.lastrowid)


def _linha(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def _lancar(con, ato_id, paginas, capacidade_novo_livro=None):
    return NL.lancar_ato(con, ato_id, SV, AGORA, EXTENSO, paginas=paginas,
                         usuario="TESTE", capacidade_novo_livro=capacidade_novo_livro)


# ====================================================== Seção III — livros e escrituração

def test_art_788_cada_livro_obrigatorio_tem_serie_propria():
    """Art. 788: o tabelionato tem, obrigatoriamente, livros de Notas, Testamentos,
    Procurações, Substabelecimentos e Atas Notariais — cada ato cai no seu."""
    esperado = {"ESCRITURA": "ESCRITURA", "TESTAMENTO": "TESTAMENTO",
                "PROCURACAO": "PROCURACAO", "SUBSTABELECIMENTO": "SUBSTABELECIMENTO",
                "ATA": "ATA"}
    for tipo, serie in esperado.items():
        assert NL.LIVRO_DO_ATO[tipo] == serie
        assert serie in NL.PECA_DA_SERIE        # o livro tem termo de abertura próprio
    # revogação e renúncia de mandato não abrem livro avulso: vão ao de procurações
    assert NL.LIVRO_DO_ATO["REVOGACAO"] == "PROCURACAO"
    assert len(set(esperado.values())) == 5


def test_art_792_numeracao_nao_reinicia_quando_o_livro_vira(con):
    """Art. 792: a numeração das escrituras não se interrompe ao fim de cada livro,
    continua indefinidamente."""
    a1 = _ato(con, teor="escritura um")
    r1 = _lancar(con, a1, paginas=2, capacidade_novo_livro=1)   # enche o livro de 1 folha
    assert r1["livro_encerrado"] == r1["livro"]
    a2 = _ato(con, teor="escritura dois")
    r2 = _lancar(con, a2, paginas=2)
    assert r2["livro"] != r1["livro"]
    assert r2["termo"] == r1["termo"] + 1


def test_art_792_cada_especie_tem_a_sua_sequencia(con):
    """Art. 792: numera-se por espécie jurídica (escrituras de um lado, procurações
    do outro) — a procuração não come número da escritura."""
    e1 = _lancar(con, _ato(con, teor="e1"), paginas=2)
    p1 = _lancar(con, _ato(con, tipo="PROCURACAO", teor="p1"), paginas=2)
    e2 = _lancar(con, _ato(con, teor="e2"), paginas=2)
    assert p1["termo"] == 1 and e1["termo"] == 1
    assert e2["termo"] == 2


def test_art_792_contador_nao_volta_para_numero_ja_usado(con):
    """Art. 792: a numeração continua — o contador não pode ser posto para trás,
    criando termo repetido."""
    _lancar(con, _ato(con, teor="e1"), paginas=2)
    _lancar(con, _ato(con, teor="e2"), paginas=2)
    with pytest.raises(NL.LivroError):
        NL.fixar_termo(con, "ESCRITURA", 2, "TESTE", "tentativa de voltar", AGORA)


def test_art_792_relancar_ato_ja_no_livro_e_recusado(con):
    """Art. 792 c/c 795 § 2º: o ato lançado não se relança (trocaria folha e termo
    de um ato já escriturado)."""
    a = _ato(con, teor="e1")
    _lancar(con, a, paginas=2)
    with pytest.raises(NL.LivroError, match="já está lançado"):
        _lancar(con, a, paginas=2)


def test_art_793_ato_nao_se_divide_entre_dois_livros(con):
    """Arts. 793 e 799, V: não cabendo o ato nas últimas folhas, elas se inutilizam
    (mencionadas no encerramento) e o ato começa inteiro no livro seguinte."""
    NL.abrir_livro(con, "ESCRITURA", SV, AGORA, EXTENSO, folhas=3)
    ra = _lancar(con, _ato(con, teor="a"), paginas=4)      # folhas 1-2
    rb = _lancar(con, _ato(con, teor="b"), paginas=4)      # 2 folhas: só resta a 3
    assert ra["folha"] == "1"
    assert rb["livro"] != ra["livro"]
    assert rb["folha"] == "1"
    assert rb["livro_encerrado"] == ra["livro"]
    assert rb["folhas_inutilizadas"] == "3-3"
    livro = _linha(con, "SELECT * FROM nt_livros WHERE numero=? AND tipo='ESCRITURA'",
                   (ra["livro"],))
    assert livro["encerrado"] == 1 and livro["folhas_inutilizadas"] == "3-3"
    assert (livro["termo_encerramento"] or "").strip()


def test_art_795_p2_verso_que_sobra_e_apontado_para_inutilizar(con):
    """Art. 795, § 2º: a escrituração é seguida, sem claros — o verso que sobra do
    ato de uma página é apontado para inutilização."""
    r = _lancar(con, _ato(con, teor="x"), paginas=1)
    assert r["inutilizar"] == f"{r['folha']}v"
    r2 = _lancar(con, _ato(con, teor="y"), paginas=2)
    assert r2["inutilizar"] is None


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 788, § 2º: abrir_livro aceita um segundo livro da mesma série "
    "aberto ao mesmo tempo, sem a autorização do corregedor-geral"))
def test_art_788_p2_livro_simultaneo_da_mesma_serie_exige_autorizacao(con):
    """Art. 788, § 2º: vários livros de escrituras ao mesmo tempo só com prévia e
    expressa autorização do corregedor-geral."""
    NL.abrir_livro(con, "ESCRITURA", SV, AGORA, EXTENSO, folhas=200)
    with pytest.raises(NL.LivroError):
        NL.abrir_livro(con, "ESCRITURA", SV, AGORA, EXTENSO, folhas=200)


def test_art_795_p8_retificacao_de_erro_material_sem_selo(con):
    """Art. 795, § 8º: o erro material evidente se retifica administrativamente, com
    anotação ao final do ato, sem emolumentos e sem selo."""
    a = _ato(con, situacao="LAVRADO", teor="t", livro="1", folha="1")
    feito = NA.anotar(con, a, "RETIFICACAO", AGORA,
                      texto="Retifico de ofício o CPF digitado com erro material.",
                      sv=SV, criado_por="TESTE")
    nota = _linha(con, "SELECT * FROM nt_ato_anotacoes WHERE id=?", (feito["anotacao_id"],))
    assert nota["selo"] in (None, "")
    # a retificação não tira o ato de vigor
    assert _linha(con, "SELECT situacao FROM nt_atos WHERE id=?", (a,))["situacao"] == "LAVRADO"


# =============================================== arts. 796 e 799 — ato sem efeito/incompleto

def test_art_799_iv_certidao_de_escritura_incompleta_e_recusada(con):
    """Arts. 796, § 2º, e 799, IV: é vedada a extração de traslado e certidão de ato
    incompleto/sem efeito, a não ser por ordem judicial."""
    a = _ato(con, situacao="SEM_EFEITO", teor="<p>escritura exemplo</p>", livro="1",
             folha="3", sem_efeito_motivo="incompleta: falta a assinatura do comprador")
    with pytest.raises(NCE.CertidaoNotasError, match="ordem judicial"):
        NCE.ato(con, a)
    # o breve relato também é certidão
    with pytest.raises(NCE.CertidaoNotasError, match="ordem judicial"):
        NCE.ato(con, a, exige_teor=False)


def test_art_851_certidao_de_ato_fora_do_livro_e_recusada(con):
    """Art. 851: certidão é cópia de escrito existente em livro — ato ainda em
    lavratura não tem certidão."""
    a = _ato(con, situacao="EM_LAVRATURA", teor="<p>rascunho</p>")
    with pytest.raises(NCE.CertidaoNotasError, match="não foi lançado"):
        NCE.ato(con, a)


# ====================================================== art. 851 — sigilo do testamento

def _testamento(con):
    a = _ato(con, tipo="TESTAMENTO", situacao="LAVRADO", teor="<p>testamento</p>",
             livro="1", folha="2", tipo_testamento=4)
    _parte(con, a, "MARIA EXEMPLO DA SILVA", "TESTADORA", CPF_A)
    return _linha(con, "SELECT * FROM nt_atos WHERE id=?", (a,))


def test_art_851_p4_certidao_do_testamento_a_terceiro_em_vida_e_recusada(con):
    """Art. 851, § 4º: enquanto vivo o testador, só a ele se dá certidão do testamento."""
    a = _testamento(con)
    with pytest.raises(NCE.CertidaoNotasError, match="Sigilo do testamento"):
        NCE.fundamento_do_sigilo(con, a, requerente_documento=CPF_B,
                                 requerimento_escrito=True, obito_apresentado=None)


def test_art_851_p4_testador_precisa_de_requerimento_escrito(con):
    """Art. 851, § 4º: a certidão ao testador sai mediante requerimento escrito, que
    fica arquivado."""
    a = _testamento(con)
    with pytest.raises(NCE.CertidaoNotasError, match="ESCRITO"):
        NCE.fundamento_do_sigilo(con, a, requerente_documento=CPF_A,
                                 requerimento_escrito=False, obito_apresentado=None)
    ok = NCE.fundamento_do_sigilo(con, a, requerente_documento=CPF_A,
                                  requerimento_escrito=True, obito_apresentado=None)
    assert "§ 4º" in ok


def test_art_851_p5_certidao_de_obito_libera_a_qualquer_pessoa(con):
    """Art. 851, § 5º: com a certidão de óbito do testador, qualquer pessoa pode
    requerer a certidão do testamento."""
    a = _testamento(con)
    ok = NCE.fundamento_do_sigilo(
        con, a, requerente_documento=CPF_B, requerimento_escrito=False,
        obito_apresentado="000000 01 55 2026 4 00001 001 0000001 00")
    assert "§ 5º" in ok


# =========================================================== art. 797 — DOI

def _escritura_com_imovel(con, partes=(("FULANO EXEMPLO", "VENDEDOR", CPF_A),
                                       ("BELTRANA EXEMPLO", "COMPRADORA", CPF_B)),
                          **campos):
    base = {"com_imovel": 1, "doi_transacao": 11, "doi_matricula": "1234",
            "valor_transacao": 10_000_000, "teor": "<p>escritura exemplo</p>",
            "natureza_censec": 6}
    base.update(campos)
    a = _ato(con, **base)
    for i, (nome, qual, doc) in enumerate(partes, 1):
        _parte(con, a, nome, qual, doc, ordem=i, participacao="100")
    return _linha(con, "SELECT * FROM nt_atos WHERE id=?", (a,))


def test_art_797_escritura_com_imovel_sem_operacao_nao_declara_doi(con):
    """Art. 797: a escritura de alienação de imóvel é comunicada à Receita pela DOI —
    sem a operação imobiliária a DOI não sai, e a lavratura trava."""
    a = _escritura_com_imovel(con, doi_transacao=None)
    faltas = NDOI.faltas_da_doi(con, a, "000000", "2100000")
    assert any("operação imobiliária" in f["motivo"] for f in faltas)
    # e a régua da ficha não chama de «feita» a DOI parada
    r = NF.fases_do_ato(a, partes=[{"id": 1}], doi_faltas=faltas)
    doi = next(f for f in r["fases"] if f["chave"] == "doi")
    assert doi["estado"] != NF.FEITA


def test_art_797_escritura_sem_lado_das_partes_nao_declara_doi(con):
    """Art. 797: a DOI declara quem aliena e quem adquire — parte sem lado impede."""
    a = _escritura_com_imovel(con, partes=(("FULANO EXEMPLO", "DECLARANTE", CPF_A),))
    faltas = NDOI.faltas_da_doi(con, a, "000000", "2100000")
    assert faltas


def test_art_797_prazo_da_doi_e_o_ultimo_dia_util_do_mes_seguinte():
    """Art. 797 (IN RFB 1.112/2010): a DOI vence no último dia útil do mês seguinte
    ao da lavratura."""
    assert NDOI.prazo_de_entrega("2026-04-10") == "2026-05-29"   # 31/05 é domingo
    assert NDOI.prazo_de_entrega("2026-11-30") == "2026-12-31"
    assert NDOI.prazo_de_entrega("2026-12-01") == "2027-01-29"   # 31/01/2027 é domingo


def _imovel(con, ato_id, **campos):
    linha = {"ato_id": ato_id, "ordem": 1, "matricula": "1234", "rural": 1,
             "denominacao": "SÍTIO EXEMPLO", "localizacao": "Povoado Exemplo",
             "area": "12,5", "criado_em": AGORA, **campos}
    cols = ", ".join(linha)
    con.execute(f"INSERT INTO nt_ato_imoveis ({cols}) VALUES ({', '.join('?' for _ in linha)})",
                list(linha.values()))


def test_art_802_p5_imovel_rural_sem_codigo_do_incra_trava(con):
    """Art. 802, § 5º, I (e art. 801, V): a escritura de imóvel rural menciona o
    código do imóvel do CCIR — sem ele, a declaração do imóvel não sai."""
    a = _escritura_com_imovel(con)
    _imovel(con, a["id"], codigo_incra=None)
    faltas = NDOI.faltas_da_doi(con, a, "000000", "2100000")
    assert any(f["campo"] == "codigo_incra" for f in faltas)


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 798, § 1º: escritura de imóvel rural com parte sem CPF não tem "
    "falta na DOI nem trava própria"))
def test_art_798_p1_imovel_rural_exige_cpf_de_todas_as_partes(con):
    """Art. 798, § 1º: na qualificação das partes em imóvel rural é obrigatório o CPF."""
    a = _escritura_com_imovel(con, partes=(("FULANO EXEMPLO", "VENDEDOR", None),
                                           ("BELTRANA EXEMPLO", "COMPRADORA", CPF_B)))
    _imovel(con, a["id"], codigo_incra="9500000000001")
    faltas = NDOI.faltas_da_doi(con, a, "000000", "2100000")
    assert any("CPF" in f["motivo"] or "documento" in f["motivo"].lower() for f in faltas)


# =========================================================== art. 785 — CENSEC

def _ato_dict(con, ato_id):
    return _linha(con, "SELECT * FROM nt_atos WHERE id=?", (ato_id,))


def test_art_785_iii_procuracao_sem_partes_nao_lavra(con):
    """Art. 785, III: a procuração alimenta a CEP — sem parte nenhuma ela não iria,
    e a lavratura é travada antes do livro."""
    a = _ato_dict(con, _ato(con, tipo="PROCURACAO", teor="<p>p</p>"))
    imps = NC.impedimentos_para_lavrar(con, a)
    assert any(i.campo == "partes" for i in imps)


def test_art_785_iii_escritura_sem_natureza_nem_valor_nao_lavra(con):
    """Art. 785, III: a CEP exige a natureza da escritura e o valor declarado."""
    a = _ato_dict(con, _ato(con, teor="<p>e</p>"))
    _parte(con, a["id"], "FULANO EXEMPLO", "OUTORGANTE", CPF_A)
    campos = {i.campo for i in NC.impedimentos_para_lavrar(con, a)}
    assert {"naturezaEscritura", "valor"} <= campos


def test_art_785_iii_parte_com_cpf_invalido_nao_lavra(con):
    """Art. 785, III: CPF que não passa no dígito faz a CENSEC recusar a carga."""
    a = _ato_dict(con, _ato(con, teor="<p>e</p>", natureza_censec=14,
                            valor_transacao=100))
    _parte(con, a["id"], "FULANO EXEMPLO", "OUTORGANTE", "12345678900")
    campos = {i.campo for i in NC.impedimentos_para_lavrar(con, a)}
    assert "partes.numeroDocumento" in campos


def test_art_785_prazos_da_quinzena_da_censec():
    """Art. 785 (prazos regulamentares, Prov. CNJ 149/2023): a 1ª quinzena fecha
    até o dia 20; a 2ª, até o dia 5 do mês seguinte."""
    assert NC.quinzena_de("2026-11-15") == (2026, 11, 1)
    assert NC.quinzena_de("2026-11-16") == (2026, 11, 2)
    assert NC.prazo_de_fechamento(2026, 11, 1) == "2026-11-20"
    assert NC.prazo_de_fechamento(2026, 12, 2) == "2027-01-05"


def test_art_785_ato_com_data_de_quinzena_fechada_nao_lavra():
    """Art. 785: lavrar hoje com data de quinzena já fechada deixaria o ato fora do
    prazo da CENSEC — a lavratura recusa."""
    ato = {"situacao": "EM_LAVRATURA", "data": "2026-09-02"}
    assert NC.trava_da_data_do_rascunho(ato, date(2026, 12, 6))
    # o ato já lavrado não é tocado
    assert NC.trava_da_data_do_rascunho({**ato, "situacao": "LAVRADO"},
                                        date(2026, 12, 6)) is None


def test_art_785_i_testamento_sem_cpf_do_testador_nao_vai_ao_rcto():
    """Art. 785, I: o RCTO exige o CPF do testador — a conferência da remessa acusa."""
    ato = {"tipo_testamento": 4, "data": "2026-11-10", "livro": "1", "folha": "2"}
    testador = {"nome": "MARIA EXEMPLO DA SILVA", "documento": "",
                "nascimento": "1950-01-01", "mae": "ANA EXEMPLO"}
    assert any(i.campo == "cpf" for i in NC.conferir_ato_rcto(ato, testador))


def _inventario(con, *, com_advogado: bool, tipo_cesdi: int = 5):
    a = _ato(con, teor="<p>inventário</p>", tipo_cesdi=tipo_cesdi, natureza_censec=14,
             valor_transacao=100)
    _parte(con, a, "JOSÉ EXEMPLO FALECIDO", "AUTOR DA HERANÇA", CPF_A, ordem=1)
    _parte(con, a, "MARIA EXEMPLO DA SILVA", "HERDEIRA", CPF_B, ordem=2)
    if com_advogado:
        _parte(con, a, "PEDRO EXEMPLO ADVOGADO", "ADVOGADO", CPF_C, ordem=3,
               oab_numero="00001", oab_uf="MA")
    return _ato_dict(con, a)


@pytest.mark.parametrize("tipo_cesdi", [5, 9], ids=["inventario", "partilha"])
def test_art_808_p1_e_819_inventario_ou_partilha_sem_advogado_nao_lavra(con, tipo_cesdi):
    """Arts. 808, § 1º, e 819: o inventário e a partilha só se lavram com as partes
    assistidas por advogado, cuja qualificação e assinatura constam do ato."""
    sem = NC.impedimentos_para_lavrar(con, _inventario(con, com_advogado=False,
                                                       tipo_cesdi=tipo_cesdi))
    assert any("ADVOGADO" in i.motivo.upper() for i in sem)
    com = NC.impedimentos_para_lavrar(con, _inventario(con, com_advogado=True,
                                                       tipo_cesdi=tipo_cesdi))
    assert not any("ADVOGADO" in i.motivo.upper() for i in com)


def test_art_811_iii_inventario_sem_autor_da_heranca_nao_lavra(con):
    """Arts. 811, III, e 812, § 2º: o inventário qualifica o autor da herança — sem
    ele (e sem CPF válido) não se lavra."""
    a = _ato(con, teor="<p>inventário</p>", tipo_cesdi=5)
    _parte(con, a, "MARIA EXEMPLO DA SILVA", "HERDEIRA", CPF_B)
    _parte(con, a, "PEDRO EXEMPLO ADVOGADO", "ADVOGADO", CPF_C, ordem=2,
           oab_numero="00001", oab_uf="MA")
    imps = NC.impedimentos_para_lavrar(con, _ato_dict(con, a))
    assert any("autor da herança" in i.motivo for i in imps)


@pytest.mark.parametrize("tipo_cesdi, papel", [(4, "DIVORCIAND"), (1, "SEPARAND")],
                         ids=["divorcio_art_822", "separacao_art_823"])
def test_art_822_p5_e_823_divorcio_ou_separacao_sem_advogado_nao_lavra(con, tipo_cesdi,
                                                                       papel):
    """Arts. 822, § 5º, e 823, III: o tabelião só lavra a escritura de separação ou
    divórcio com os contratantes assistidos por advogado ou defensor público."""
    a = _ato(con, teor="<p>divórcio</p>", tipo_cesdi=tipo_cesdi, casamento_data="2010-05-05",
             regime_bens="COMUNHAO PARCIAL", responsavel_menores="NAO HA")
    comuns = {"nascimento_data": "1980-01-01", "municipio_ibge": "2100000"}
    _parte(con, a, "FULANO EXEMPLO", papel + "O", CPF_A, ordem=1, sexo_parte="M", **comuns)
    _parte(con, a, "BELTRANA EXEMPLO", papel + "A", CPF_B, ordem=2, sexo_parte="F", **comuns)
    _parte(con, a, "CICLANO EXEMPLO", "INTERVENIENTE", CPF_D, ordem=3, sexo_parte="M", **comuns)
    imps = NC.impedimentos_para_lavrar(con, _ato_dict(con, a))
    assert any("ADVOGAD" in i.motivo.upper() and "822" in i.motivo for i in imps)
    # com o advogado (e a OAB) a trava sai
    _parte(con, a, "PEDRO EXEMPLO ADVOGADO", "ADVOGADO", CPF_C, ordem=4,
           oab_numero="00001", oab_uf="MA")
    imps = NC.impedimentos_para_lavrar(con, _ato_dict(con, a))
    assert not any("ADVOGAD" in i.motivo.upper() for i in imps)


def test_art_880_dav_e_comunicada_ao_rcduv(con):
    """Art. 880: a escritura de Diretiva Antecipada de Vontade é comunicada, de forma
    obrigatória, gratuita e sigilosa, ao RCDUV da CENSEC.

    A DAV lavrada faz nascer a pendência (achado RCDUV da conferência), que só sai
    com o envio registrado, com protocolo. O sistema não monta a carga do RCDUV —
    por isso ele segue fora de CENTRAIS_COM_REMESSA (`test_notas_modelos`)."""
    import gestor_conferencia as GC
    import gestor_envios as GE
    from gestor_schema import init_gestor_schema
    init_gestor_schema(con)
    assert "RCDUV" in NS.CENTRAIS
    dav = _ato(con, situacao="LAVRADO", teor="<p>dav</p>", livro="1", folha="5",
               natureza_censec=GC.NATUREZA_CENSEC_DAV)
    _ato(con, situacao="LAVRADO", teor="<p>compra e venda</p>", livro="1", folha="6",
         natureza_censec=1)
    _ato(con, situacao="EM_LAVRATURA", teor="<p>dav</p>", natureza_censec=55)
    achados = GC.regra_rcduv(con, date(2026, 11, 12))
    assert [a["chave"] for a in achados] == [f"RCDUV:nt_atos:{dav}"]
    assert "880" in achados[0]["fundamento"]
    GE.registrar(con, "RCDUV", protocolo="RCDUV-EXEMPLO-1", registrado_por="TESTE",
                 referencias=[f"nt_atos:{dav}"])
    assert GC.regra_rcduv(con, date(2026, 11, 12)) == []


# ==================================================== arts. 789, 798 — representação

def test_art_789_p1_representacao_sem_instrumento_deixa_campo_em_branco_que_trava():
    """Arts. 789, § 1º, e 798, VI: a escritura menciona livro, folha e serventia da
    procuração — sem o instrumento, o teor sai com o claro, que a lavratura recusa."""
    marca = NT._falta_instrumento()
    assert "SERVENTIA DA PROCURAÇÃO" in marca.upper()
    # o detector enxerga um claro curto do mesmo teor…
    assert pendencias_modelo("<p>Fulano, [PROFISSÃO], neste ato.</p>")
    # …e tem de enxergar também o da representação sem instrumento
    assert pendencias_modelo(f"<p>Fulano, neste ato representado{marca}.</p>")


def test_art_798_v_parte_sem_qualificacao_completa_e_apontada():
    """Art. 798, V: a escritura traz nacionalidade, profissão, estado civil, endereço
    e CPF — a régua aponta quem está incompleto antes de lavrar."""
    faltas = NT.pendencias_da_qualificacao(
        [{"nome": "FULANO EXEMPLO", "documento": CPF_A, "tipo_pessoa": "F"}])
    assert faltas and "FULANO EXEMPLO" in faltas[0].upper()
    r = NF.fases_do_ato({"tipo": "ESCRITURA", "situacao": "EM_LAVRATURA", "teor": "<p>x</p>"},
                        partes=[{"id": 1}], falta_qualificar=faltas)
    partes = next(f for f in r["fases"] if f["chave"] == "partes")
    assert partes["estado"] != NF.FEITA and partes["pendencias"] >= 1


# ================================================ arts. 831 e 832 — revogação, comunicação

def test_art_831_revogacao_anota_a_margem_e_tira_a_procuracao_de_vigor(con):
    """Art. 831: lavrada a revogação de mandato escriturado na própria serventia, ela
    é anotada imediatamente à margem do ato originário."""
    proc = _ato(con, tipo="PROCURACAO", situacao="LAVRADO", teor="<p>p</p>",
                livro="7", folha="12", selo="SELO-PROC")
    rev = _ato(con, tipo="REVOGACAO", situacao="LAVRADO", teor="<p>r</p>",
               livro="8", folha="1", anterior_livro="7", anterior_folha="12",
               selo="SELO-REV")
    feito = NA.anotar_ato_anterior(con, rev, SV, AGORA, usuario="TESTE")
    assert feito and feito["ato_id"] == proc
    assert _ato_dict(con, proc)["situacao"] == "REVOGADO"
    margem = NA.do_ato(con, proc)
    assert len(margem) == 1 and margem[0]["tipo"] == "REVOGACAO"


def test_art_831_revogacao_que_nao_acha_o_ato_fica_pendente(con):
    """Art. 831: a anotação é imediata — revogação lavrada sem ato anterior informado
    fica na lista de pendentes, e não some."""
    rev = _ato(con, tipo="REVOGACAO", situacao="LAVRADO", teor="<p>r</p>",
               livro="8", folha="1")
    assert NA.anotar_ato_anterior(con, rev, SV, AGORA) is None
    assert any(int(p["id"]) == rev for p in NA.pendentes(con))


def test_art_831_p1_substabelecimento_de_procuracao_de_outra_serventia_comunica():
    """Art. 831, § 1º: o substabelecimento de mandato lavrado em outra serventia é
    comunicado ao tabelião que o lavrou, com comprovante de recebimento."""
    ato = {"tipo": "SUBSTABELECIMENTO", "situacao": "LAVRADO", "anterior_cns": "111111",
           "anterior_cartorio": "TABELIONATO EXEMPLO DE OUTRA CIDADE"}
    assert NCO.devida(ato, SV)


def test_art_831_p1_revogacao_de_outra_serventia_fica_na_lista_de_pendentes(con):
    """Art. 831, § 1º: a revogação de procuração de outra serventia não se anota
    aqui — ela fica apontada como pendente, «anote por ofício»."""
    rev = _ato(con, tipo="REVOGACAO", situacao="LAVRADO", teor="<p>r</p>", livro="8",
               folha="2", anterior_livro="3", anterior_folha="4", anterior_cns="111111",
               anterior_cartorio="TABELIONATO EXEMPLO DE OUTRA CIDADE")
    pend = [p for p in NA.pendentes(con) if int(p["id"]) == rev]
    assert pend and "outra serventia" in pend[0]["motivo"]


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 831, § 1º: notas_comunicacao_origem.TIPOS_QUE_COMUNICAM só tem "
    "SUBSTABELECIMENTO — revogação e renúncia de mandato de outra serventia não "
    "fazem nascer a obrigação com comprovante de recebimento"))
def test_art_831_p1_revogacao_de_outra_serventia_faz_nascer_a_comunicacao():
    """Art. 831, § 1º: o ato revogatório ou de renúncia de mandato lavrado em outra
    serventia é imediatamente comunicado ao tabelião que o lavrou."""
    for tipo in ("REVOGACAO", "RENUNCIA"):
        ato = {"tipo": tipo, "situacao": "LAVRADO", "anterior_cns": "111111",
               "anterior_cartorio": "TABELIONATO EXEMPLO DE OUTRA CIDADE"}
        assert NCO.devida(ato, SV), tipo


# ============================================ arts. 861-866, 874 — firmas e sinal público

def test_art_865_ii_firma_em_transferencia_de_veiculo_por_semelhanca_e_recusada():
    """Art. 865, II: é obrigatório o reconhecimento por autenticidade na transferência
    de veículo (CRV/ATPV) e na procuração particular para esse fim."""
    for doc in ("CRV", "ATPV", "PROCURACAO", None):
        assert NS.recusa_da_firma_do_veiculo("SEMELHANCA", True, doc), doc
    assert NS.recusa_da_firma_do_veiculo("AUTENTICIDADE", True, "CRV") is None
    # quitação («OUTRO») e documento comum seguem livres
    assert NS.recusa_da_firma_do_veiculo("SEMELHANCA", True, "OUTRO") is None
    assert NS.recusa_da_firma_do_veiculo("SEMELHANCA", False, None) is None


def test_art_874_sinal_publico_cobra_como_reconhecimento_de_firma():
    """Art. 874, § 1º: o reconhecimento de sinal público se equipara ao de firma
    (item 13.17.2) para emolumentos e selo."""
    assert NS.SERVICOS["SINAL"] == NS.SERVICOS["SEMELHANCA"]
    assert NS.servico_do_reconhecimento("AUTENTICIDADE", veiculo=True) == NS.SERVICOS["VEICULO"]


def test_art_839_p1_autenticacao_da_internet_diz_endereco_data_e_hora():
    """Art. 839, § 1º: a autenticação de documento da internet menciona o endereço
    eletrônico, a data e o horário da conferência."""
    texto = NS.texto_autenticacao("INTERNET", endereco="https://site-exemplo.invalid/doc",
                                  data="10/11/2026", hora="10:15")
    assert "site-exemplo.invalid/doc" in texto
    assert "10/11/2026" in texto and "10:15" in texto


def test_art_836_rasura_do_original_e_ressalvada_na_autenticacao():
    """Arts. 836 e 857, § 2º: rasura ou defeito do original é ressalvado na
    autenticação."""
    texto = NS.texto_autenticacao("PADRAO", ressalva="rasura no campo da data")
    assert "rasura no campo da data" in texto


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 868: notas_partes.avisos_do_cartao não avisa a ficha de firma com "
    "mais de dez anos sem atualização"))
def test_art_868_ficha_de_firma_com_mais_de_dez_anos_pede_atualizacao():
    """Art. 868: as fichas de reconhecimento de firma se atualizam a cada decênio."""
    import notas_partes as NP
    cartao = {"nome": "MARIA EXEMPLO DA SILVA", "documento": CPF_A, "ativo": 1,
              "abertura": "2012-03-01", "atualizado_em": None}
    avisos = NP.avisos_do_cartao(cartao)
    assert any("atualiz" in a.lower() for a in avisos)


# --------------------------------------------- a rota: só o que só existe nela

def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _sql(casa, comando, args=()):
    c = sqlite3.connect(casa["banco"])
    c.row_factory = sqlite3.Row
    cur = c.execute(comando, args)
    linhas = [dict(r) for r in cur.fetchall()] if cur.description else []
    c.commit()
    c.close()
    return linhas


def test_art_862_p2_cartao_so_autenticidade_nao_reconhece_por_semelhanca(cg_casa_logada):
    """Art. 862, § 2º: o depositante pode consignar que a firma só se reconhece por
    autenticidade — o balcão não pode reconhecê-la por semelhança."""
    casa = cg_casa_logada
    _sql(casa, """INSERT INTO nt_cartoes (nome, nome_norm, tipo_pessoa, documento, ativo,
                                          somente_autenticidade, origem, criado_em)
                  VALUES ('MARIA EXEMPLO DA SILVA', 'maria exemplo da silva', 'F', ?, 1, 1,
                          'MANUAL', ?)""", (CPF_A, AGORA))
    cid = _sql(casa, "SELECT MAX(id) AS id FROM nt_cartoes")[0]["id"]
    html = casa["c"].get("/notas/reconhecimento").get_data(as_text=True)
    resp = casa["c"].post("/notas/reconhecimento",
                          data={"csrf_token": _token(html), "acao": "reconhecer",
                                "cartao_id": str(cid), "especie": "SEMELHANCA"},
                          follow_redirects=True)
    assert "só admitem reconhecimento por autenticidade" in resp.get_data(as_text=True)
    assert _sql(casa, "SELECT COUNT(*) AS n FROM nt_reconhecimentos")[0]["n"] == 0


def test_art_799_iv_traslado_de_escritura_incompleta_e_recusado(cg_casa_logada):
    """Art. 799, IV: é vedada a extração de traslado de ato incompleto, salvo ordem
    judicial."""
    casa = cg_casa_logada
    _sql(casa, """INSERT INTO nt_atos (tipo, situacao, data, teor, livro, folha, termo,
                                       sem_efeito_motivo, criado_em)
                  VALUES ('ESCRITURA', 'SEM_EFEITO', ?, '<p>escritura exemplo</p>', '1',
                          '9', 9, 'incompleta: falta assinatura', ?)""", (HOJE, AGORA))
    aid = _sql(casa, "SELECT MAX(id) AS id FROM nt_atos")[0]["id"]
    resp = casa["c"].get(f"/notas/atos/{aid}/traslado")
    assert resp.status_code in (302, 303), "o traslado do ato incompleto saiu"
