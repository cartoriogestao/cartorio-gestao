"""O fundamento da paternidade no nascimento — RC013, 03/12/2026.

O nome do pai na DNV não prova a paternidade (Lei 6.015/1973, art. 54, § 2º).
Quando o pai tem nome e quem declara não é ele, a lavratura do balcão pede em
que o nome do pai se apoia: o pai declara, instrumento, a presunção do CC, art.
1.597 (com a certidão de casamento expedida depois do nascimento, CNN art.
488, § 3º, e a pergunta da separação de fato, § 4º), ou outro.

O QUE ESTES TESTES GUARDAM
      - o fundamento é obrigatório quando o pai tem nome e o declarante não é
        ele; sem ele o nascimento não se lavra, e nada fica gravado;
      - o pai declarante, o pai ignorado e a carga do acervo não são alcançados;
      - a presunção com a certidão é aceita, e a digitalização passa a ser
        documento do assento; recusada pela data de expedição anterior ao
        nascimento e pela separação de fato; as janelas do art. 1.597 só avisam;
      - o assento antigo, sem fundamento, continua a se corrigir e a montar o
        termo;
      - REGRESSÃO (F1 e F4 da RC012): com pais e declarante casados, solteiros,
        divorciados ou em união estável, o termo e o breve relato do nascimento
        não trazem estado civil nem dado do casamento (Lei 8.560/1992, arts. 5º
        e 6º, § 1º).

Sem dado real: pessoas «Exemplo», Cidade Exemplo, datas de teste.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_assento as RC                                  # noqa: E402
import rc_fundamento_paternidade as RFP                  # noqa: E402
import rc_modelos_do_livro as ML                         # noqa: E402
from bd_nativo import banco as banco_nativo              # noqa: E402

HOJE = date(2026, 12, 3)
NASCEU = "2026-08-20"
MAE = {"papel": "MAE", "nome": "MARIA EXEMPLO DA SILVA", "sexo": "F",
       "estado_civil": "casada"}
PAI = {"papel": "PAI", "nome": "JOSÉ EXEMPLO DA SILVA", "sexo": "M",
       "estado_civil": "casado", "documento_numero": "000.000.011-63"}
REGISTRADO = {"papel": "REGISTRADO", "nome": "JOÃO EXEMPLO DA SILVA", "sexo": "M"}
A_MAE_DECLARA = [REGISTRADO, MAE, PAI,
                 {"papel": "DECLARANTE", "nome": "MARIA EXEMPLO DA SILVA"}]
O_PAI_DECLARA = [REGISTRADO, MAE, PAI,
                 {"papel": "DECLARANTE", "nome": "Jose Exemplo da Silva"}]

PRESUNCAO = {
    "paternidade_fundamento": "PRESUNCAO",
    "presuncao_separacao_de_fato": "NAO",
    "pais_casamento_cartorio": "Cartório do 2º Ofício de Vila Exemplo",
    "pais_casamento_lugar": "Vila Exemplo/MA",
    "presuncao_certidao_livro": "B-3", "presuncao_certidao_folha": "12",
    "presuncao_certidao_termo": "345",
    "presuncao_casamento_data": "2020-06-12",
    "presuncao_certidao_expedicao": "2026-08-22",
    "presuncao_certidao_anexo_id": "1",
}


def _conferir(pedido, pessoas=A_MAE_DECLARA, origem="MANUAL", data_fato=NASCEU):
    return RFP.conferir("NASCIMENTO", pessoas, origem, pedido,
                        data_fato=data_fato, hoje=HOJE)


def _codigos(avisos) -> set[str]:
    return {a["codigo"] for a in avisos}


# --------------------------------------------------------- quem é alcançado


def test_o_fundamento_e_exigido_quando_o_pai_tem_nome_e_nao_declara():
    assert RFP.exige_fundamento("NASCIMENTO", A_MAE_DECLARA, "MANUAL")
    # sem declarante, também: ninguém disse que foi o pai
    assert RFP.exige_fundamento("NASCIMENTO", [REGISTRADO, MAE, PAI], "MANUAL")


def test_o_pai_declarante_o_pai_ignorado_e_o_acervo_nao_sao_alcancados():
    # o mesmo nome, sem acento e em outra caixa
    assert not RFP.exige_fundamento("NASCIMENTO", O_PAI_DECLARA, "MANUAL")
    # o mesmo documento, com o nome abreviado
    assert not RFP.exige_fundamento("NASCIMENTO", [REGISTRADO, MAE, PAI, {
        "papel": "DECLARANTE", "nome": "JOSÉ E. DA SILVA",
        "documento_numero": "00000001163"}], "MANUAL")
    assert not RFP.exige_fundamento("NASCIMENTO", [
        REGISTRADO, MAE, {"papel": "PAI", "nome": "IGNORADO"},
        {"papel": "DECLARANTE", "nome": "MARIA EXEMPLO DA SILVA"}], "MANUAL")
    assert not RFP.exige_fundamento("NASCIMENTO", A_MAE_DECLARA, "EOFICIO")
    assert not RFP.exige_fundamento("OBITO", A_MAE_DECLARA, "MANUAL")
    # não exigido, o que vier da tela é ignorado
    assert _conferir({"paternidade_fundamento": "OUTRO"},
                     pessoas=O_PAI_DECLARA) == (None, [])


# ------------------------------------------------------------- a trava


def test_sem_fundamento_a_conferencia_recusa():
    with pytest.raises(RFP.FundamentoError, match="em que se apoia o nome do pai"):
        _conferir({})
    with pytest.raises(RFP.FundamentoError, match="art. 54, § 2º"):
        _conferir({"paternidade_fundamento": "DNV"})


def test_o_pai_declara_basta_e_o_instrumento_e_o_outro_pedem_descricao():
    assert _conferir({"paternidade_fundamento": "pai_declara"}) == (
        {"paternidade_fundamento": "PAI_DECLARA"}, [])
    with pytest.raises(RFP.FundamentoError, match="Descreva o instrumento"):
        _conferir({"paternidade_fundamento": "INSTRUMENTO"})
    with pytest.raises(RFP.FundamentoError, match="precisa da descrição"):
        _conferir({"paternidade_fundamento": "OUTRO",
                   "paternidade_fundamento_descricao": "x"})
    limpo, avisos = _conferir({
        "paternidade_fundamento": "INSTRUMENTO",
        "paternidade_fundamento_descricao": "procuração pública, Tabelionato Exemplo",
        # os campos da presunção não vão junto com outro fundamento
        "presuncao_certidao_expedicao": "2026-09-01"})
    assert limpo == {"paternidade_fundamento": "INSTRUMENTO",
                     "paternidade_fundamento_descricao":
                         "procuração pública, Tabelionato Exemplo"}
    assert avisos == []


# ------------------------------------------------------------ a presunção


def test_a_presuncao_com_a_certidao_e_aceita_sem_aviso():
    limpo, avisos = _conferir(PRESUNCAO)
    assert avisos == []
    assert limpo["paternidade_fundamento"] == "PRESUNCAO"
    assert limpo["presuncao_certidao_expedicao"] == "2026-08-22"
    assert limpo["presuncao_casamento_data"] == "2020-06-12"
    # pela matrícula, sem cartório, livro, folha e termo
    so_matricula = {k: v for k, v in PRESUNCAO.items() if not k.startswith(
        ("pais_casamento", "presuncao_certidao_livro", "presuncao_certidao_folha",
         "presuncao_certidao_termo"))}
    limpo, _ = _conferir({**so_matricula,
                          "presuncao_certidao_matricula": "0000000155 2020 2 00003 012 0000345 00"})
    assert limpo["presuncao_certidao_matricula"] == "00000001552020200003012000034500"


def test_a_presuncao_e_recusada_pela_certidao_expedida_antes_do_nascimento():
    with pytest.raises(RFP.FundamentoError, match="art. 488, § 3º"):
        _conferir({**PRESUNCAO, "presuncao_certidao_expedicao": "2026-08-19"})
    with pytest.raises(RFP.FundamentoError, match="no futuro"):
        _conferir({**PRESUNCAO, "presuncao_certidao_expedicao": "2027-01-01"})
    with pytest.raises(RFP.FundamentoError, match="data de expedição"):
        _conferir({**PRESUNCAO, "presuncao_certidao_expedicao": ""})
    # expedida no dia do nascimento: aceita, com aviso
    _limpo, avisos = _conferir({**PRESUNCAO, "presuncao_certidao_expedicao": NASCEU})
    assert _codigos(avisos) == {"PRESUNCAO_EXPEDIDA_NO_DIA"}


def test_a_presuncao_e_recusada_pela_separacao_de_fato():
    with pytest.raises(RFP.FundamentoError, match="não se aplica"):
        _conferir({**PRESUNCAO, "presuncao_separacao_de_fato": "SIM"})
    with pytest.raises(RFP.FundamentoError, match="separado"):
        _conferir({**PRESUNCAO, "presuncao_separacao_de_fato": ""})


def test_a_presuncao_pede_a_certidao_identificada_e_digitalizada():
    sem_termo = {**PRESUNCAO, "presuncao_certidao_termo": ""}
    with pytest.raises(RFP.FundamentoError, match="Identifique a certidão"):
        _conferir(sem_termo)
    with pytest.raises(RFP.FundamentoError, match="32 dígitos"):
        _conferir({**PRESUNCAO, "presuncao_certidao_matricula": "123"})
    with pytest.raises(RFP.FundamentoError, match="digitalização"):
        _conferir({**PRESUNCAO, "presuncao_certidao_anexo_id": ""})
    with pytest.raises(RFP.FundamentoError, match="data do casamento"):
        _conferir({**PRESUNCAO, "presuncao_casamento_data": ""})


def test_as_janelas_do_art_1597_e_o_estado_civil_so_avisam():
    # I: nascido antes de 180 dias do casamento
    _l, avisos = _conferir({**PRESUNCAO, "presuncao_casamento_data": "2026-05-01"})
    assert _codigos(avisos) == {"PRESUNCAO_FORA_DA_JANELA_I"}
    # II: mais de 300 dias depois da dissolução
    _l, avisos = _conferir({**PRESUNCAO, "presuncao_dissolucao_data": "2025-09-01"})
    assert _codigos(avisos) == {"PRESUNCAO_FORA_DA_JANELA_II"}
    # dentro da janela II, sem aviso
    _l, avisos = _conferir({**PRESUNCAO, "presuncao_dissolucao_data": "2026-03-01"})
    assert avisos == []
    # a mãe «solteira» (o que veio da DNV) contra a presunção: aviso, e não trava
    solteira = [REGISTRADO, {**MAE, "estado_civil": "solteira"}, PAI,
                A_MAE_DECLARA[-1]]
    _l, avisos = _conferir(PRESUNCAO, pessoas=solteira)
    assert _codigos(avisos) == {"PRESUNCAO_ESTADO_CIVIL"}


# ------------------------------------------------------- com o banco


@pytest.fixture
def con():
    from test_rc_assento import banco
    c = banco()
    banco_nativo(c).escrever(
        """CREATE TABLE IF NOT EXISTS attachments (
               id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
               entity_type TEXT NOT NULL, entity_id INTEGER NOT NULL,
               original_name TEXT NOT NULL, stored_name TEXT NOT NULL,
               stored_path TEXT NOT NULL, sha256 TEXT NOT NULL,
               size_bytes BIGINT NOT NULL, description TEXT,
               uploaded_by INTEGER, uploaded_at TEXT NOT NULL)""")
    yield c
    c.close()


def _nascimento(con, **kw):
    from test_rc_assento import nascimento
    kw.setdefault("pessoas", A_MAE_DECLARA)
    return nascimento(con, **kw)


def _quantos(con, tabela: str) -> int:
    return int(banco_nativo(con).um(f"SELECT COUNT(*) AS n FROM {tabela}")["n"])


def _digitalizacao(con) -> str:
    return str(RFP.receber_digitalizacao(con, {
        "original_name": "certidao-exemplo.pdf", "stored_name": "certidao-exemplo.pdf",
        "stored_path": "/tmp/certidao-exemplo.pdf", "sha256": "ab" * 32,
        "size_bytes": 10}, agora="2026-08-24T09:00:00", por_id=None))


def test_sem_fundamento_o_nascimento_nao_se_lavra_e_nada_fica(con):
    with pytest.raises(RC.RcError, match="em que se apoia o nome do pai"):
        _nascimento(con, fundamento_paternidade={})
    assert _quantos(con, "rc_assentos") == 0
    assert _quantos(con, "rc_fundamento_paternidade") == 0


def test_a_presuncao_se_lavra_e_a_certidao_vira_documento_do_assento(con):
    anexo = _digitalizacao(con)
    r = _nascimento(con, data_fato=NASCEU, fundamento_paternidade={
        **PRESUNCAO, "presuncao_certidao_anexo_id": anexo})
    gravado = RFP.do_assento(con, r["assento_id"])
    assert gravado["fundamento"] == "PRESUNCAO"
    assert gravado["casamento_cartorio"] == "Cartório do 2º Ofício de Vila Exemplo"
    assert gravado["certidao_expedicao_br"] == "22/08/2026"
    doc = banco_nativo(con).um("SELECT * FROM attachments WHERE id=%s",
                               (gravado["anexo_id"],))
    assert (doc["entity_type"], int(doc["entity_id"])) == ("rc_assento", r["assento_id"])
    assert "presunção" in doc["description"]
    # nada disto no assento: nem nas colunas antigas
    a = banco_nativo(con).um("SELECT * FROM rc_assentos WHERE id=%s", (r["assento_id"],))
    assert a["pais_casamento_lugar"] is None and a["pais_casamento_cartorio"] is None


def test_a_presuncao_recusada_nao_deixa_assento(con):
    anexo = _digitalizacao(con)
    for errado, motivo in (({"presuncao_certidao_expedicao": "2026-08-01"}, "§ 3º"),
                           ({"presuncao_separacao_de_fato": "SIM"}, "§ 4º")):
        with pytest.raises(RC.RcError, match=motivo):
            _nascimento(con, data_fato=NASCEU, fundamento_paternidade={
                **PRESUNCAO, "presuncao_certidao_anexo_id": anexo, **errado})
    assert _quantos(con, "rc_assentos") == 0


def test_a_janela_fora_do_art_1597_lavra_e_avisa(con):
    anexo = _digitalizacao(con)
    r = _nascimento(con, data_fato=NASCEU, fundamento_paternidade={
        **PRESUNCAO, "presuncao_certidao_anexo_id": anexo,
        "presuncao_casamento_data": "2026-05-01"})
    assert "PRESUNCAO_FORA_DA_JANELA_I" in {
        a["codigo"] for a in r["avisos_da_conferencia"]}


def test_o_assento_antigo_sem_fundamento_continua_a_se_corrigir(con):
    """O fundamento vale só para a lavratura nova: o assento do acervo (ou o
    lavrado antes de 03/12/2026) não tem linha, e corrigir não o exige."""
    r = _nascimento(con, origem="EOFICIO", origem_chave="ACERVO-EXEMPLO-1",
                    pessoas=A_MAE_DECLARA, data_fato=NASCEU)
    assert RFP.do_assento(con, r["assento_id"]) is None
    feito = RC.corrigir_informacoes(
        con, r["assento_id"], motivo="conferido no livro de papel",
        agora="2026-12-03T10:00:00", usuario="ESCREVENTE EXEMPLO",
        nome="JOÃO EXEMPLO DA SILVA SOBRENOME")
    assert feito["campos"]
    assert RFP.do_assento(con, r["assento_id"]) is None
    # e a tela de corrigir não manda fundamento: «não mexer»
    assert not RFP.mudou(None, {})


# ----------------------------------------- regressão: o papel não leva nada


ESTADOS = (("casada", "casado"), ("solteira", "solteiro"),
           ("divorciada", "divorciado"), ("em união estável", "em união estável"))
VEDADOS = ("casad", "solteir", "divorciad", "união estável", "uniao estavel",
           "estado civil", "Vila Exemplo", "2º Ofício", "B-3", "12/06/2020",
           "presun", "1.597", "arquivad")


def _pessoas_com(estado_mae: str, estado_pai: str) -> list[dict]:
    return [
        {**REGISTRADO, "naturalidade_cidade": "Cidade Exemplo", "naturalidade_uf": "MA"},
        {**MAE, "estado_civil": estado_mae, "nacionalidade": "brasileira",
         "profissao": "lavradora", "idade_no_fato": "29"},
        {**PAI, "estado_civil": estado_pai, "nacionalidade": "brasileiro"},
        {"papel": "DECLARANTE", "nome": "ANA EXEMPLO DE SOUZA", "sexo": "F",
         "estado_civil": estado_mae, "nacionalidade": "brasileira"},
        {"papel": "AVO_MATERNO", "nome": "PEDRO EXEMPLO"},
        {"papel": "AVO_PATERNA", "nome": "LUZIA EXEMPLO"},
    ]


ASSENTO = {"especie": "NASCIMENTO", "nome": "JOÃO EXEMPLO DA SILVA",
           "data_ato": "2026-08-24", "data_fato": NASCEU, "hora_fato": "08:15",
           "local_fato_nome": "Hospital Exemplo", "local_fato_endereco": "Rua Exemplo, 1",
           "naturalidade_declarada": "Cidade Exemplo/MA", "dnv": "12345678901",
           "matricula": "0000000155" + "0" * 22, "numero": 7, "ibge_gemeo": 1,
           "origem": "MANUAL", "situacao": "ATIVO",
           # as colunas antigas, preenchidas como num assento de antes: não saem
           "pais_casamento_lugar": "Vila Exemplo/MA",
           "pais_casamento_cartorio": "Cartório do 2º Ofício de Vila Exemplo"}
SV = {"unit_name": "SERVENTIA DE EXEMPLO", "ri_cidade": "Cidade Exemplo",
      "ri_uf": "MA", "ri_cns": "000000", "estado": "Maranhão"}


@pytest.mark.parametrize("estado_mae,estado_pai", ESTADOS)
def test_o_termo_do_nascimento_nao_traz_estado_civil_nem_casamento(estado_mae, estado_pai):
    """Lei 8.560/1992, art. 5º; CN-MA art. 233, § 1º. O estado civil já esteve no
    termo (17 termos de 17/09 a 09/10/2026, RC012): este teste impede a volta."""
    pessoas = _pessoas_com(estado_mae, estado_pai)
    texto = ML.montar_do_assento(ASSENTO, pessoas, sv=SV, escrevente="FULANA DE EXEMPLO",
                                 funcao_do_escrevente="Escrevente Autorizada")["texto"]
    assert "MARIA EXEMPLO DA SILVA" in texto and "JOSÉ EXEMPLO DA SILVA" in texto
    minusculo = texto.lower()
    for vedado in VEDADOS:
        assert vedado.lower() not in minusculo, (vedado, texto)
    # a sonda funciona: a qualificação dos papéis avulsos, que leva o estado
    # civil, o mostraria (`rc_termo.qualificacao`, que o termo não usa)
    import rc_termo
    assert estado_mae in rc_termo.qualificacao(pessoas[1]).lower()
    # e a qualificação de cada um, sozinha, também não
    for p in pessoas[1:4]:
        assert estado_mae.split()[-1] not in ML.qualificacao_inteira(p).lower()


@pytest.mark.parametrize("estado_mae,estado_pai", ESTADOS)
def test_o_breve_relato_do_nascimento_nao_traz_estado_civil_nem_casamento(estado_mae, estado_pai):
    """Lei 8.560/1992, art. 6º, § 1º; CN-MA art. 379, III e V."""
    import rc_certidao as RCE
    teor = RCE.montar_teor(assento=ASSENTO, pessoas_do_assento=_pessoas_com(
        estado_mae, estado_pai), atos=[], sv=SV, hoje="2026-12-03",
        lugar={"livro": "A-1", "folha": "1", "termo": "7"},
        data_extenso="três de dezembro de dois mil e vinte e seis")
    assert "MARIA EXEMPLO DA SILVA" in teor
    minusculo = teor.lower()
    for vedado in VEDADOS:
        assert vedado.lower() not in minusculo, (vedado, teor)


def test_as_pecas_do_casamento_dos_pais_sairam():
    raiz = Path(__file__).resolve().parent.parent
    assert not list((raiz / "modelos_padrao" / "rcpn").glob(
        "RC_TERMO_NASCIMENTO__pais_casados_*"))
    assert not hasattr(ML, "frase_do_casamento_dos_pais")
    # e o campo saiu da lista do que a lavratura grava no assento
    assert "pais_casamento_lugar" not in RC.CAMPOS_DA_LEI_POR_ESPECIE["NASCIMENTO"]
