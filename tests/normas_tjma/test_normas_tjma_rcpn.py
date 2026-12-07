"""Código de Normas do TJMA (Prov. COGEX 28/2026), arts. 209 a 397 — o RCPN.

Cada teste TENTA DESCUMPRIR uma regra da norma pela camada de serviço e
confere que o sistema recusa, avisa ou corrige. Onde o sistema ainda deixa
passar, o teste fica em `xfail(strict=True)` com «LACUNA art. N» e o corpo
afirma o comportamento CORRETO: falha hoje e passa quando a trava existir.

A linha de base de cada recusa é o assento completo dos ajudantes
(`_nascimento`, `_obito`): os testes `test_base_*` provam que ele lavra, e
assim a recusa medida é a da regra violada, e não a de um campo esquecido.

Só dados fictícios (Cidade Exemplo, CNS 000000, nomes «Exemplo»).
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parents[1]
RAIZ = TESTS.parent
for _p in (str(RAIZ), str(TESTS)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from banco_de_teste import conexao_de_teste  # noqa: E402

import rc_assento as RC                       # noqa: E402

AGORA = "2026-11-03T10:00:00"                 # terça-feira, depois do corte
HOJE = "2026-11-03"
EXTENSO = "três dias do mês de novembro do ano de dois mil e vinte e seis"
SV = {
    "unit_name": "SERVENTIA EXTRAJUDICIAL DO OFÍCIO ÚNICO DE CIDADE EXEMPLO",
    "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
    "serventia_titulo": "Oficial Registrador",
    "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
}
MARCAS_DO_OBITO = {"obito_eleitor": "1", "obito_possui_bens": "0",
                   "obito_possui_filho": "0", "obito_testamento": "0"}


# =====================================================================
# Ajudantes
# =====================================================================

@pytest.fixture()
def con():
    from hc_schema import init_hc_schema
    from nucleo_schema import init_nucleo_schema
    from rc_schema import init_rc_schema
    from rr_schema import init_rr_schema
    import rc_certidao as CE
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys = ON")
    init_nucleo_schema(c)
    init_rc_schema(c)
    init_hc_schema(c)
    init_rr_schema(c)
    CE.init_rc_certidao_schema(c)
    yield c
    c.close()


def _pessoas_nascimento(*, pai="JOSE EXEMPLO DA SILVA",
                        declarante="JOSE EXEMPLO DA SILVA", mae_extra=None,
                        extra=()):
    mae = {"papel": "MAE", "nome": "MARIA EXEMPLO DA SILVA", "sexo": "F"}
    mae.update(mae_extra or {})
    return [
        {"papel": "REGISTRADO", "nome": "PEDRO EXEMPLO DA SILVA", "sexo": "M"},
        mae,
        {"papel": "PAI", "nome": pai, "sexo": "M"},
        {"papel": "DECLARANTE", "nome": declarante},
        *extra,
    ]


def _nascimento(con, *, data_fato="2026-10-28", dnv="12345678901",
                pessoas=None, dados=None, termo=None, ibge=None,
                agora=AGORA, **kw):
    ib = {"local_nascimento": 1}
    if dnv is not None:
        ib["dnv"] = dnv
    ib.update(ibge or {})
    td = {"local_fato_nome": "Hospital Municipal de Cidade Exemplo"}
    td.update(termo or {})
    return RC.lavrar_assento(
        con, especie="NASCIMENTO", nome="PEDRO EXEMPLO DA SILVA", sv=SV,
        agora=agora, data_extenso=EXTENSO, data_fato=data_fato,
        dados=dados or {"sexo": "M"}, termo_dados=td, ibge=ib,
        pessoas=pessoas if pessoas is not None else _pessoas_nascimento(),
        **kw)


def _obito(con, *, data_fato="2026-11-02", nascido_em="1950-05-10",
           agora=AGORA, **kw):
    return RC.lavrar_assento(
        con, especie="OBITO", nome="ANTONIO EXEMPLO DE SOUZA", sv=SV,
        agora=agora, data_extenso=EXTENSO, data_fato=data_fato,
        dados={"sexo": "M"},
        termo_dados={"local_fato_nome": "Hospital Municipal de Cidade Exemplo",
                     "local_sepultamento": "Cemitério Municipal de Cidade Exemplo"},
        ibge={"numero_do": "12345678", "local_obito": 1},
        marcas_do_obito=dict(MARCAS_DO_OBITO),
        pessoas=[
            {"papel": "FALECIDO", "nome": "ANTONIO EXEMPLO DE SOUZA",
             "sexo": "M", "data_nascimento": nascido_em,
             "estado_civil": "SOLTEIRO"},
            {"papel": "MAE", "nome": "IGNORADO"},
            {"papel": "PAI", "nome": "IGNORADO"},
            {"papel": "DECLARANTE", "nome": "CARLA EXEMPLO DE SOUZA"},
        ], **kw)


def _assento_simples(con, especie="NASCIMENTO", nome="ANA EXEMPLO DE LIMA",
                     data_fato="2026-10-01"):
    """Assento sem a conferência do balcão (origem SISTEMA) — para os testes
    em que o assento é só o cenário, e a regra medida é a do ato seguinte."""
    r = RC.lavrar_assento(con, especie=especie, nome=nome, sv=SV, agora=AGORA,
                          data_extenso=EXTENSO, data_fato=data_fato,
                          origem="SISTEMA")
    return r["assento_id"]


def _pessoa(con, assento_id, papel, nome, ordem=1):
    con.execute(
        """INSERT INTO rc_pessoas(assento_id, papel, nome, ordem, criado_em)
           VALUES (?,?,?,?,?)""", (assento_id, papel, nome, ordem, AGORA))


# =====================================================================
# Linhas de base — o assento completo lavra
# =====================================================================

def test_base_nascimento_completo_lavra(con):
    """Linha de base: o nascimento completo dos ajudantes passa pelas travas."""
    r = _nascimento(con)
    assert r["assento_id"] and r["serie"] == "RC_A"


def test_base_obito_completo_lavra(con):
    """Linha de base: o óbito completo dos ajudantes passa pelas travas."""
    r = _obito(con)
    assert r["assento_id"] and r["serie"] == "RC_C"


# =====================================================================
# Arts. 210 e 212 — livros e número de ordem
# =====================================================================

def test_art_210_cada_especie_vai_ao_seu_livro_obrigatorio():
    """Art. 210: A nascimento, B casamento, B-Aux religioso, C óbito, C-Aux
    natimorto, D proclamas, E demais atos. O balcão não escolhe o livro."""
    assert RC.SERIE_DA_ESPECIE["NASCIMENTO"] == "RC_A"
    assert RC.SERIE_DA_ESPECIE["CASAMENTO"] == "RC_B"
    assert RC.SERIE_DA_ESPECIE["CASAMENTO_RELIGIOSO"] == "RC_B_AUXILIAR"
    assert RC.SERIE_DA_ESPECIE["OBITO"] == "RC_C"
    assert RC.SERIE_DA_ESPECIE["NATIMORTO"] == "RC_C_AUXILIAR"
    assert RC.SERIE_DA_ESPECIE["PROCLAMAS"] == "RC_D"
    for especie in ("EMANCIPACAO", "INTERDICAO", "AUSENCIA", "UNIAO_ESTAVEL",
                    "OPCAO_NACIONALIDADE"):
        assert RC.SERIE_DA_ESPECIE[especie] == "RC_E", especie
    with pytest.raises(RC.RcError):
        RC.lavrar_assento(None, especie="DIVORCIO", nome="X", sv=SV,
                          agora=AGORA, data_extenso=EXTENSO)


def test_art_212_i_numero_de_ordem_sequencial_por_livro(con):
    """Art. 212, I: cada assento tem número de ordem, escriturado
    seguidamente. Dois nascimentos seguidos não repetem nem pulam número."""
    a = _nascimento(con)
    b = _nascimento(con)
    assert int(b["numero_ordem"]) == int(a["numero_ordem"]) + 1


# =====================================================================
# Art. 221, § 6º — dia sem expediente
# =====================================================================

@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 221, § 6º: lavrar_assento aceita registro de nascimento com "
    "data do ato num domingo; só óbito (plantão) e casamento podem"))
def test_art_221_p6_nascimento_em_domingo_e_recusado(con):
    """Art. 221, § 6º: é vedado ato de registro e averbação em dia sem
    expediente, salvo plantão de óbito e casamento."""
    with pytest.raises(RC.RcError):
        _nascimento(con, agora="2026-09-06T10:00:00", data_fato="2026-09-01")


# =====================================================================
# Arts. 229, 233, 236 e 249 — o nascimento
# =====================================================================

def test_art_233_nascimento_sem_lugar_nem_sexo_e_recusado(con):
    """Art. 233, I e II: o assento contém o lugar do nascimento e o sexo."""
    with pytest.raises(RC.RcError) as erro:
        _nascimento(con, dados={"sexo": ""},
                    termo={"local_fato_nome": ""},
                    pessoas=[{**p, "sexo": ""} if p["papel"] == "REGISTRADO"
                             else p for p in _pessoas_nascimento()])
    assert "lugar do nascimento" in str(erro.value)
    assert "sexo" in str(erro.value)


def test_art_233_p2_sexo_ignorado_da_dnv_lavra(con):
    """Art. 233, § 2º e art. 239: DNV com sexo «ignorado» — o assento se
    lavra com o sexo ignorado. O sistema não pode recusar."""
    r = _nascimento(con, dados={"sexo": "IGNORADO"},
                    pessoas=[{**p, "sexo": "IGNORADO"}
                             if p["papel"] == "REGISTRADO" else p
                             for p in _pessoas_nascimento()])
    assert r["assento_id"]


def test_art_233_p2_o_sexo_ignorado_chega_a_pessoa_a_crc_e_a_certidao(con):
    """Art. 233, § 2º: o «I» se guarda na pessoa (antes virava vazio), é o
    valor que a CRC aceita e a certidão o escreve por extenso; M/F seguem."""
    import crc_carga as CRC
    import rc_certidao as CE
    r = _nascimento(con, dados={"sexo": "IGNORADO"},
                    pessoas=[{**p, "sexo": "IGNORADO"}
                             if p["papel"] == "REGISTRADO" else p
                             for p in _pessoas_nascimento()])
    sexo = con.execute("SELECT sexo FROM rc_pessoas WHERE assento_id=? AND "
                       "papel='REGISTRADO'", (r["assento_id"],)).fetchone()[0]
    assert sexo == "I" and CRC.SEXO[sexo] == "I"
    assert CE._sexo_por_extenso("I") == "IGNORADO"
    assert CE._sexo_por_extenso("M") == "MASCULINO"
    assert RC._sexo_da_pessoa("Feminino") == "F"


def test_art_236_nascimento_no_prazo_sem_dnv_e_recusado(con):
    """Art. 236: é obrigatória a DNV no registro de nascimento, ressalvado o
    registro tardio; o termo traz o número dela (art. 233, X)."""
    with pytest.raises(RC.RcError):
        _nascimento(con, dnv=None)


def test_art_233_x_dnv_sem_os_11_digitos_e_recusada(con):
    """Art. 233, X: número da DNV «com controle do dígito verificador» — uma
    DNV que nem tem os 11 algarismos não pode ir ao livro."""
    with pytest.raises(RC.RcError):
        _nascimento(con, dnv="12345")


def test_art_233_x_dnv_com_os_11_digitos_e_separadores_lavra(con):
    """Art. 233, X: a régua é a dos 11 algarismos da CRC e do SIRC; a ficha
    grava a DNV com hífen («30-12345678-9»), e isso passa."""
    assert RC.dnv_bem_formada("30-12345678-9")
    assert not RC.dnv_bem_formada("3012345678")
    assert _nascimento(con, dnv="30-12345678-9")["assento_id"]


def test_art_249_nascimento_fora_do_prazo_sem_o_rito_do_tardio_e_recusado(con):
    """Arts. 229 e 249: passado o prazo (15 dias, até 3 meses), a declaração
    segue o rito do registro tardio — requerimento autuado e duas
    testemunhas. O sistema não pode lavrar como registro comum."""
    with pytest.raises(RC.RcError):
        _nascimento(con, data_fato="2019-03-10")


def test_art_229_a_trava_so_pega_o_que_esta_fora_em_qualquer_leitura(con):
    """Arts. 229 e 231, II (LRP arts. 50 e 52, 2º): 15 dias, ampliados em até
    3 meses pela distância e mais 45 dias quando falta um dos pais. Dentro da
    leitura mais larga, lavra; um dia além dela, recusa com o rito do tardio."""
    assert str(RC.ultimo_dia_do_prazo_do_nascimento("2026-06-15")) == "2026-11-14"
    assert _nascimento(con, data_fato="2026-06-15")["assento_id"]
    with pytest.raises(RC.RcError, match="registro tardio"):
        _nascimento(con, data_fato="2026-06-01")


def test_art_249_ii_tardio_de_adulto_sem_as_duas_testemunhas_e_recusado(con):
    """Art. 249, II: o requerimento do tardio é assinado por duas
    testemunhas; a dispensa é só do menor de 12 anos COM DNV."""
    with pytest.raises(RC.RcError) as erro:
        _nascimento(con, data_fato="1990-05-03", dnv=None,
                    termo={"registro_tardio": "1",
                           "tardio_requerimento": "3/2026"})
    assert "art. 249, II" in str(erro.value)


def test_art_249_ii_a_dispensa_das_testemunhas_exige_as_duas_condicoes():
    """Art. 249, II: menor de 12 anos E DNV — cumulativos. Idade
    desconhecida não dispensa."""
    import rc_registro_tardio as TARDIO
    assert TARDIO.dispensa_testemunhas(idade=8, tem_dnv=True)["dispensada"]
    assert not TARDIO.dispensa_testemunhas(idade=8, tem_dnv=False)["dispensada"]
    assert not TARDIO.dispensa_testemunhas(idade=30, tem_dnv=True)["dispensada"]
    assert not TARDIO.dispensa_testemunhas(idade=None, tem_dnv=True)["dispensada"]


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 229, § 3º: o endereço dos pais «residente nesta cidade» "
    "passa; a expressão é vedada"))
def test_art_229_p3_endereco_residente_nesta_cidade_e_recusado(con):
    """Art. 229, § 3º: no termo, o endereço completo dos pais, «sendo
    expressamente vedadas expressões como residentes nesta cidade»."""
    with pytest.raises(RC.RcError):
        _nascimento(con, pessoas=_pessoas_nascimento(
            mae_extra={"endereco": "residente nesta cidade"}))


# =====================================================================
# Art. 234 — gêmeos
# =====================================================================

def test_art_234_gemeo_sem_a_ordem_de_nascimento_e_recusado(con):
    """Art. 234: no assento de cada gêmeo consta a ordem de nascimento."""
    with pytest.raises(RC.RcError) as erro:
        _nascimento(con, ibge={"gemeo": 2})
    assert "ordem de nascimento" in str(erro.value)


def test_art_234_pu_gemeos_com_o_mesmo_nome_avisam():
    """Art. 234, parágrafo único: gêmeos de prenome igual se inscrevem com
    duplo prenome ou nome completo diverso. O sistema avisa antes de lavrar."""
    import rc_gemeos as GEMEOS
    r = GEMEOS.prenomes_se_distinguem(["JOÃO EXEMPLO DA SILVA",
                                       "JOAO EXEMPLO DA SILVA"])
    assert r["distinguem"] is False
    assert "234" in r["aviso"]
    assert GEMEOS.prenomes_se_distinguem(
        ["JOÃO PEDRO EXEMPLO", "JOÃO PAULO EXEMPLO"])["distinguem"] is True


# =====================================================================
# Arts. 236, § 2º, e 247 — paternidade
# =====================================================================

def test_art_236_p2_nome_do_pai_sem_fundamento_e_recusado(con):
    """Art. 236, § 2º: o nome do pai da DNV não é prova de paternidade. A mãe
    declarando com o pai no termo, sem dizer em que se apoia, é recusado."""
    with pytest.raises(RC.RcError):
        _nascimento(con, pessoas=_pessoas_nascimento(
            declarante="MARIA EXEMPLO DA SILVA"))


def test_art_247_nascimento_sem_pai_exige_termo_de_alegacao_ou_negativo(con):
    """Art. 247, §§ 2º e 7º: nascimento só com a maternidade — lavra-se o
    termo de alegação de paternidade ou o termo negativo."""
    pessoas = _pessoas_nascimento(pai="IGNORADO",
                                  declarante="MARIA EXEMPLO DA SILVA")
    with pytest.raises(RC.RcError) as erro:
        _nascimento(con, pessoas=pessoas)
    assert "alegação de paternidade" in str(erro.value)
    with pytest.raises(RC.RcError) as erro:
        _nascimento(con, pessoas=pessoas, paternidade={"tipo": "ALEGACAO"})
    assert "suposto pai" in str(erro.value)
    r = _nascimento(con, pessoas=pessoas, paternidade={"tipo": "NEGATIVO"})
    assert r["assento_id"]


def test_art_247_p1_nada_consta_no_assento_quanto_a_alegacao(con):
    """Art. 247, § 1º: nada constará no assento quanto à alegação de
    paternidade — o suposto pai fica no termo, não nas pessoas do assento."""
    pessoas = _pessoas_nascimento(pai="IGNORADO",
                                  declarante="MARIA EXEMPLO DA SILVA")
    r = _nascimento(con, pessoas=pessoas, paternidade={
        "tipo": "ALEGACAO", "suposto_pai_nome": "CARLOS EXEMPLO SUPOSTO"})
    nomes = [x["nome"] for x in con.execute(
        "SELECT nome FROM rc_pessoas WHERE assento_id=?", (r["assento_id"],))]
    assert "CARLOS EXEMPLO SUPOSTO" not in nomes


def test_art_247_p3_termo_de_alegacao_nao_remetido_em_30_dias_fica_parado(con):
    """Art. 247, § 3º: o oficial encaminha o termo de alegação ao juiz em até
    30 dias. Termo assinado e não remetido aparece como parado antes disso."""
    import inacabados as INAC
    from ex_schema import init_ex_schema
    init_ex_schema(con)
    pessoas = _pessoas_nascimento(pai="IGNORADO",
                                  declarante="MARIA EXEMPLO DA SILVA")
    r = _nascimento(con, pessoas=pessoas, paternidade={
        "tipo": "ALEGACAO", "suposto_pai_nome": "CARLOS EXEMPLO SUPOSTO"})
    # A via assinada foi anexada (o que libera a remessa); a remessa não.
    con.execute("UPDATE rc_termos_paternidade SET assinado_anexo_id=1 "
                "WHERE assento_id=?", (r["assento_id"],))
    itens = INAC.lista(con, hoje="2026-12-03",
                       chave="RCPN_ALEGACAO_PATERNIDADE")
    meu = [i for i in itens if i["id"] == r["assento_id"]]
    assert meu and meu[0]["parado"] and meu[0]["limite_de_dias"] <= 30


# =====================================================================
# Arts. 217, 219, 220, 240 e 247 — gratuidades
# =====================================================================

@pytest.mark.parametrize("especie", ["NASCIMENTO", "OBITO", "NATIMORTO"])
def test_art_217_registro_de_nascimento_obito_e_natimorto_sai_isento(especie):
    """Art. 217: gratuito o registro de nascimento, de óbito e de natimorto.
    O selo do registro sai ISENTO sem ninguém marcar."""
    import ato_selado as AS
    env = AS.envelope_do_civil(
        especie=especie, tipo="REGISTRO", escrevente="MARIO EXEMPLO",
        livro="A-1", folha="10", termo="1", nome_parte="ANA EXEMPLO",
        versao_tabela="0120260101")
    assert env["dadosSelo"]["isentoGratuito"] == "ISENTO"


def test_art_217_primeira_certidao_gratuita_e_a_segunda_cobrada(con):
    """Art. 217: a primeira certidão do nascimento é gratuita; a segunda
    não. A do casamento não tem primeira via gratuita."""
    import rc_certidao as CE
    aid = _nascimento(con)["assento_id"]
    assert CE.como_vai_selar(con, aid)["cobra"] is False
    CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)
    assert CE.como_vai_selar(con, aid)["cobra"] is True
    cas = _assento_simples(con, especie="CASAMENTO",
                           nome="ANA EXEMPLO E JOSE EXEMPLO")
    assert CE.como_vai_selar(con, cas)["cobra"] is True


def test_art_217_p5_casamento_comunitario_e_isento():
    """Art. 217, § 5º: isentos os atos do Projeto Casamentos Comunitários
    (item 14.1.8 da Tabela XIV)."""
    import custas as CU
    g = CU.gratuidade("14.1.8")
    assert g and "Casamento" in g["rotulo"]


def _gratuidades_do_sistema() -> str:
    import custas as CU
    todas = list(CU.GRATUIDADES) + list(CU.GRATUIDADES_POR_PESSOA)
    return " | ".join(f"{g.get('rotulo', '')} {g.get('texto', '')} "
                      f"{g.get('fundamento', '')}" for g in todas).lower()


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 247, §§ 9º e 10: a averbação do reconhecimento de "
    "paternidade não é gratuidade conhecida; só sai gratuita se o escrevente "
    "marcar «hipossuficiência» à mão"))
def test_art_247_p10_averbacao_de_reconhecimento_de_paternidade_e_gratuita():
    """Art. 247, § 10: são gratuitas, a qualquer tempo, a averbação do
    reconhecimento de paternidade e a certidão correspondente."""
    assert "paternidade" in _gratuidades_do_sistema()


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 240, § 3º: a retificação do sexo/nome do recém-nascido "
    "(laudo médico) não é gratuidade conhecida pelo sistema"))
def test_art_240_p3_retificacao_do_sexo_ignorado_e_gratuita():
    """Art. 240, § 3º: a averbação da retificação do sexo definido é feita
    independentemente do pagamento de emolumentos."""
    assert "sexo" in _gratuidades_do_sistema()


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 219: a certidão para alistamento eleitoral não é gratuidade "
    "conhecida pelo sistema"))
def test_art_219_certidao_para_alistamento_eleitoral_e_gratuita():
    """Art. 219: certidões de nascimento ou casamento para alistamento
    eleitoral são gratuitas (Código Eleitoral, art. 47)."""
    assert "eleitoral" in _gratuidades_do_sistema()


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 220: registro e averbação de criança/adolescente em "
    "situação de risco (ECA, art. 102) não é gratuidade conhecida"))
def test_art_220_atos_da_crianca_em_situacao_de_risco_sao_isentos():
    """Art. 220: isentos o registro e a averbação de atos relativos à
    criança ou adolescente em situação de risco (ECA, art. 102)."""
    texto = _gratuidades_do_sistema()
    assert "criança" in texto or "adolescente" in texto or "eca" in texto


# =====================================================================
# Arts. 224, 225, 226 e 253 — as comunicações obrigatórias
# =====================================================================

def test_art_224_mapa_do_ibge_vence_no_dia_8_do_trimestre():
    """Art. 224: o mapa do IBGE vai até o dia 8 de janeiro, abril, julho e
    outubro, e o de janeiro reporta o 4º trimestre do ano anterior."""
    import rc_obrigacoes as OBR
    v = OBR.ibge_vence_em("2026-12-06")
    assert v["vence_em"] == "2027-01-08"
    assert (v["trimestre_reportado"], v["ano_reportado"]) == (4, 2026)
    assert OBR.ibge_vence_em("2026-04-09")["vence_em"] == "2026-07-08"


def test_art_225_sirc_nascimento_nao_enviado_vence_em_um_dia_util(con):
    """Art. 225: o oficial remete ao SIRC em até 1 dia útil. Nascimento
    lavrado e não enviado vira achado VENCIDO no dia útil seguinte ao prazo."""
    import gestor_conferencia as GC
    from datetime import date
    from gestor_schema import init_gestor_schema
    init_gestor_schema(con)
    aid = _nascimento(con)["assento_id"]
    achados = [a for a in GC.regra_sirc(con, date(2026, 11, 9))
               if str(aid) in str(a.get("chave", ""))]
    assert achados, "o nascimento não enviado ao SIRC não foi cobrado"
    assert achados[0]["gravidade"] == "VENCIDO"


def test_art_226_comunicacao_de_obitos_do_mes_e_cobrada(con):
    """Art. 226: os óbitos do mês se comunicam até o 5º dia útil do mês
    seguinte (juiz eleitoral, Ministério, Receita, Instituto de
    Identificação). Mês com óbito sem as comunicações abertas é cobrado."""
    import rc_comunicacoes as COM
    _obito(con)
    faltando = COM.meses_sem_comunicacao(con)
    assert [m for m in faltando if m["competencia"] == "2026-11"]
    destinos = {d["chave"] for d in COM.DESTINOS}
    assert {"ELEITORAL", "ECONOMIA", "RECEITA", "IDENTIFICACAO"} <= destinos
    assert COM.PRAZO_DIAS_UTEIS == 5


def test_art_226_i_juiz_eleitoral_so_recebe_maiores_de_16():
    """Art. 226, I: ao juiz eleitoral, os óbitos dos maiores de 16 anos."""
    import rc_comunicacoes as COM
    eleitoral = COM.destino("ELEITORAL")
    assert COM.alcanca(eleitoral, {"idade": 15}) is False
    assert COM.alcanca(eleitoral, {"idade": 16}) is True
    assert COM.alcanca(COM.destino("RECEITA"), {"idade": 2}) is True


def test_art_253_p2_nascimento_de_indigena_fica_pendente_para_a_funai(con):
    """Art. 253, § 2º: o oficial comunica imediatamente à FUNAI o assento de
    nascimento do indígena. Sem o envio, o assento fica pendente."""
    import rc_funai as FUNAI
    r = _nascimento(con, termo={"cor_raca": "INDIGENA"})
    pend = [p for p in FUNAI.pendentes(con, hoje="2026-11-10")
            if p["id"] == r["assento_id"]]
    assert pend and pend[0]["chama_atencao"]


# =====================================================================
# Arts. 254, 255 e 258 — o óbito
# =====================================================================

def test_art_255_obito_sem_o_numero_da_do_e_recusado(con):
    """Art. 255 (LRP art. 80): o assento de óbito se lavra à vista da DO."""
    with pytest.raises(RC.RcError) as erro:
        RC.lavrar_assento(
            con, especie="OBITO", nome="ANTONIO EXEMPLO DE SOUZA", sv=SV,
            agora=AGORA, data_extenso=EXTENSO, data_fato="2026-11-02",
            termo_dados={"local_fato_nome": "Hospital Municipal",
                         "local_sepultamento": "IGNORADO"},
            pessoas=[{"papel": "FALECIDO", "nome": "ANTONIO EXEMPLO DE SOUZA"},
                     {"papel": "MAE", "nome": "IGNORADO"},
                     {"papel": "PAI", "nome": "IGNORADO"},
                     {"papel": "DECLARANTE", "nome": "CARLA EXEMPLO"}])
    assert "Declaração de Óbito" in str(erro.value)


def test_art_258_obito_fora_do_prazo_avisa_que_so_por_ordem_judicial():
    """Art. 258: excedido o prazo legal, o óbito só se lavra por determinação
    judicial. A régua do balcão avisa."""
    import rc_obito_tardio as OT
    s = OT.situacao("2025-11-02", HOJE)
    assert s["fora_do_prazo"] is True
    assert "determinação judicial" in s["aviso"]
    assert OT.situacao("2026-10-30", HOJE)["fora_do_prazo"] is False


def test_art_258_obito_tardio_lavrado_pelo_servico_sem_ordem_judicial(con):
    """Art. 258: o assento de óbito fora do prazo só se lavra por
    determinação judicial — o serviço tem de recusar ou ao menos avisar."""
    try:
        r = _obito(con, data_fato="2025-11-02")
    except RC.RcError:
        return
    avisos = " ".join(str(a) for a in r.get("avisos_da_conferencia") or [])
    assert "258" in avisos or "judicial" in avisos.lower()


def test_art_258_a_recusa_diz_o_artigo_e_cede_a_determinacao_judicial(con):
    """Art. 258: a recusa diz o artigo; com a referência da determinação
    judicial, o óbito fora do prazo lavra."""
    with pytest.raises(RC.RcError, match="258"):
        _obito(con, data_fato="2025-11-02")
    r = RC.lavrar_assento(
        con, especie="OBITO", nome="ANTONIO EXEMPLO DE SOUZA", sv=SV,
        agora=AGORA, data_extenso=EXTENSO, data_fato="2025-11-02",
        dados={"sexo": "M"},
        termo_dados={"local_fato_nome": "Hospital Municipal de Cidade Exemplo",
                     "local_sepultamento": "Cemitério Municipal de Cidade Exemplo",
                     "obito_determinacao_judicial":
                         "Juízo de Cidade Exemplo, processo 0000000-00.2026.8.10.0000, "
                         "decisão de 01/10/2026"},
        ibge={"numero_do": "12345678", "local_obito": 1},
        marcas_do_obito=dict(MARCAS_DO_OBITO),
        pessoas=[{"papel": "FALECIDO", "nome": "ANTONIO EXEMPLO DE SOUZA",
                  "sexo": "M", "data_nascimento": "1950-05-10",
                  "estado_civil": "SOLTEIRO"},
                 {"papel": "MAE", "nome": "IGNORADO"},
                 {"papel": "PAI", "nome": "IGNORADO"},
                 {"papel": "DECLARANTE", "nome": "CARLA EXEMPLO DE SOUZA"}])
    assert r["assento_id"]


def test_art_258_obito_so_alem_do_prazo_curto_lavra_com_aviso(con):
    """Art. 258 com art. 50: passados os 15 dias, mas dentro dos 3 meses do
    lugar distante, o óbito lavra — e o serviço avisa, para a tela e o robô."""
    r = _obito(con, data_fato="2026-09-20")
    avisos = " ".join(a["mensagem"] for a in r["avisos_da_conferencia"])
    assert "determinação judicial" in avisos


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 254, § 1º: óbito de criança de 3 meses lavrado sem conferir "
    "se há registro de nascimento"))
def test_art_254_p1_obito_de_menor_de_um_ano_sem_nascimento_e_recusado(con):
    """Art. 254, § 1º: antes do óbito de criança de menos de um ano, o
    oficial verifica se houve registro de nascimento e, inexistindo, o faz
    previamente. O serviço tem de recusar ou ao menos avisar."""
    try:
        r = _obito(con, nascido_em="2026-08-01")
    except RC.RcError:
        return
    avisos = " ".join(str(a) for a in r.get("avisos_da_conferencia") or [])
    assert "254" in avisos or "nascimento" in avisos.lower()


# =====================================================================
# Arts. 259 a 305 — habilitação e casamento
# =====================================================================

TEOR_DO_EDITAL = ("Faço saber que pretendem casar-se JOSE EXEMPLO DA SILVA e "
                  "MARIA EXEMPLO DE SOUZA, e que apresentaram os documentos "
                  "exigidos pelo art. 1.525 do Código Civil.")


def _habilitacao(con, **extra):
    import habilitacao as HAB
    dados = {"nubente1_nome": "JOSE EXEMPLO DA SILVA",
             "nubente1_estado_civil": "SOLTEIRO",
             "nubente2_nome": "MARIA EXEMPLO DE SOUZA",
             "nubente2_estado_civil": "SOLTEIRA",
             "tipo": "CIVIL", "regime": "COMUNHAO_PARCIAL"}
    dados.update(extra)
    return HAB.abrir(con, dados, agora=AGORA, usuario="MARIO")


def _entregar_tudo(con, hid):
    import habilitacao as HAB
    for d in HAB.o_que_falta(con, hid):
        HAB.marcar_documento(con, d["id"], apresentado=True, agora=AGORA,
                             usuario="MARIO")


def test_art_259_edital_com_documento_da_habilitacao_faltando_e_recusado(con):
    """Arts. 259 e 265: o processo traz os documentos do CC art. 1.525, de
    cada nubente; o edital só sai «estando em ordem a documentação»."""
    import habilitacao as HAB
    hid = _habilitacao(con)
    codigos = {d["codigo"] for d in HAB.o_que_falta(con, hid)}
    assert {"CERTIDAO_NASCIMENTO", "DECLARACAO_TESTEMUNHAS"} <= codigos
    with pytest.raises(HAB.HabilitacaoError, match="documento"):
        HAB.publicar_edital(con, hid, teor=TEOR_DO_EDITAL, agora=AGORA,
                            hoje=HOJE)


def test_art_265_nao_se_habilita_sem_o_edital_de_proclamas(con):
    """Art. 265: estando em ordem a documentação, expede-se o edital; não há
    certificado de habilitação sem ele (art. 266)."""
    import habilitacao as HAB
    hid = _habilitacao(con)
    _entregar_tudo(con, hid)
    with pytest.raises(HAB.HabilitacaoError, match="edital"):
        HAB.habilitar(con, hid, agora=AGORA, hoje=HOJE, usuario="MARIO")


def test_art_265_p5_oposicao_pendente_impede_a_habilitacao(con):
    """Arts. 265, § 5º, 268 e 271: havendo impugnação, a habilitação não se
    expede antes da decisão."""
    import habilitacao as HAB
    hid = _habilitacao(con)
    _entregar_tudo(con, hid)
    HAB.publicar_edital(con, hid, teor=TEOR_DO_EDITAL, agora=AGORA, hoje=HOJE)
    HAB.registrar_oposicao(con, hid, quem="FULANO EXEMPLO",
                           teor="impedimento por casamento anterior não "
                                "dissolvido", agora=AGORA)
    with pytest.raises(HAB.HabilitacaoError, match="impedimento"):
        HAB.habilitar(con, hid, agora=AGORA, hoje=HOJE, usuario="MARIO")


def test_art_272_pu_casamento_com_habilitacao_vencida_e_recusado(con):
    """Art. 272, parágrafo único: a habilitação vale 90 dias do certificado.
    Depois disso o casamento não se registra a partir dela."""
    import habilitacao as HAB
    hid = _habilitacao(con)
    _entregar_tudo(con, hid)
    HAB.publicar_edital(con, hid, teor=TEOR_DO_EDITAL, agora=AGORA, hoje=HOJE)
    feito = HAB.habilitar(con, hid, agora=AGORA, hoje=HOJE, usuario="MARIO")
    assert feito["vale_ate"] == "2027-02-01"
    cas = _assento_simples(con, especie="CASAMENTO",
                           nome="JOSE EXEMPLO DA SILVA E MARIA EXEMPLO DE SOUZA")
    h = con.execute("SELECT * FROM hc_habilitacoes WHERE id=?",
                    (hid,)).fetchone()
    assert "venceu" in HAB.por_que_nao_lavra_o_casamento(h, "2027-02-02")
    with pytest.raises(HAB.HabilitacaoError, match="venceu"):
        HAB.registrar_celebracao(con, hid, assento_id=cas, agora=AGORA,
                                 hoje="2027-02-02", usuario="MARIO")


def test_art_263_p4_casamento_em_regime_convencional_sem_pacto_e_recusado():
    """Art. 263, § 4º: o regime diverso do legal é precedido de pacto
    antenupcial. O casamento em comunhão universal sem pacto trava."""
    import rc_conferencia_dados as CONF
    dados = {"especie": "CASAMENTO", "data_fato": "2026-11-03",
             "data_ato": "2026-11-03", "regime_bens": "COMUNHAO_UNIVERSAL",
             "pessoas": []}
    travas = [p["codigo"] for p in CONF.bloqueios(CONF.conferir(dados))]
    assert "REGIME_SEM_PACTO" in travas
    dados.update(pacto_data="2026-10-01", pacto_serventia="Tabelionato Exemplo")
    travas = [p["codigo"] for p in CONF.bloqueios(CONF.conferir(dados))]
    assert "REGIME_SEM_PACTO" not in travas


@pytest.mark.parametrize("especie", ["CASAMENTO", "CASAMENTO_RELIGIOSO"])
def test_art_284_casamento_sem_testemunha_nem_regime_e_recusado(especie):
    """Arts. 284, 291 e 297, parágrafo único: o assento de casamento (civil ou
    religioso) indica as testemunhas e o regime de bens."""
    pessoas = [{"papel": p, "nome": n} for p, n in (
        ("NUBENTE1", "JOSE EXEMPLO DA SILVA"),
        ("NUBENTE2", "MARIA EXEMPLO DE SOUZA"),
        ("MAE_NUBENTE1", "IGNORADO"), ("PAI_NUBENTE1", "IGNORADO"),
        ("MAE_NUBENTE2", "IGNORADO"), ("PAI_NUBENTE2", "IGNORADO"))]
    with pytest.raises(RC.RcError) as erro:
        RC.conferir_requisitos_legais(
            especie, {"data_fato": "2026-11-03", "regime_bens": ""}, pessoas)
    assert "testemunha" in str(erro.value)
    assert "regime de bens" in str(erro.value)


def test_art_285_casamento_abre_anotacao_no_nascimento(con):
    """Arts. 285 e 372, parágrafo único: o casamento se comunica/anota no
    registro de nascimento e nos casamentos anteriores dos contraentes."""
    import rc_anotacao as ANOT
    cas = _assento_simples(con, especie="CASAMENTO",
                           nome="JOSE EXEMPLO E MARIA EXEMPLO")
    alvos = {p["especie_alvo"] for p in ANOT.pendencias_do_assento(con, cas)}
    assert alvos == {"NASCIMENTO", "CASAMENTO"}


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 263, § 4º: a habilitação em comunhão universal não põe o "
    "pacto antenupcial no checklist; o edital e o certificado saem sem ele"))
def test_art_263_p4_habilitacao_em_regime_convencional_exige_o_pacto(con):
    """Art. 263, § 4º: escolha de regime diverso do legal — pacto
    antenupcial com traslado ou certidão anexada ao processo de habilitação."""
    import habilitacao as HAB
    hid = _habilitacao(con, regime="COMUNHAO_UNIVERSAL")
    faltas = " ".join(f"{d['codigo']} {d['descricao']}"
                      for d in HAB.o_que_falta(con, hid)).lower()
    assert "pacto" in faltas


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 263, § 1º: o nome a usar depois do casamento pode suprimir "
    "todo o sobrenome anterior; a habilitação aceita"))
def test_art_263_p1_supressao_total_do_sobrenome_anterior_e_recusada(con):
    """Art. 263, § 1º: é vedada a supressão total do sobrenome anterior."""
    import habilitacao as HAB
    with pytest.raises(HAB.HabilitacaoError):
        _habilitacao(con, nubente2_nome_pos="MARIA SILVA")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 302, § 4º: na conversão de união estável, a habilitação se "
    "expede e o assento fica liberado no mesmo dia do edital (HOTFIX "
    "2026-10-07-04), antes dos 5 dias sem impugnação"))
def test_art_302_p4_conversao_antes_dos_5_dias_do_edital_e_recusada(con):
    """Art. 302, § 4º: decorrido o prazo de 5 dias da publicação do edital,
    sem impugnação, lavra-se o assento da conversão."""
    import habilitacao as HAB
    hid = _habilitacao(con, tipo="CONVERSAO")
    _entregar_tudo(con, hid)
    HAB.publicar_edital(con, hid, teor=TEOR_DO_EDITAL, agora=AGORA, hoje=HOJE)
    try:
        HAB.habilitar(con, hid, agora=AGORA, hoje=HOJE, usuario="MARIO")
    except HAB.HabilitacaoError:
        return
    h = con.execute("SELECT * FROM hc_habilitacoes WHERE id=?",
                    (hid,)).fetchone()
    assert HAB.por_que_nao_lavra_o_casamento(h, HOJE)


# =====================================================================
# Arts. 340 a 345, 361 e 374 — averbações e bloqueio
# =====================================================================

def test_art_342_averbacao_de_sentenca_sem_transito_em_julgado_e_recusada(con):
    """Arts. 342 e 345, § 1º: as averbações ficam obstadas enquanto a
    sentença estiver sujeita a recurso; nenhuma averbação de retificação
    judicial sem referência ao trânsito em julgado."""
    aid = _assento_simples(con)
    with pytest.raises(RC.RcError):
        RC.averbar(con, aid, agora=AGORA, natureza="retificacao",
                   teor="Averbo, por mandado do Juízo de Cidade Exemplo, a "
                        "retificação do nome da genitora, conforme sentença "
                        "de 20/10/2026.",
                   fundamento="sentença judicial de 20/10/2026")


def test_art_342_com_o_transito_em_julgado_a_retificacao_judicial_averba(con):
    """Art. 342: com a referência ao trânsito em julgado, averba; a
    retificação administrativa (LRP art. 110) não é alcançada."""
    aid = _assento_simples(con)
    r = RC.averbar(con, aid, agora=AGORA, natureza="retificacao",
                   teor="Averbo, por mandado do Juízo de Cidade Exemplo, a "
                        "retificação do nome da genitora, conforme sentença "
                        "de 20/10/2026, transitada em julgado em 30/10/2026.",
                   fundamento="sentença judicial de 20/10/2026")
    assert r["ato_id"]
    with pytest.raises(RC.RcError, match="342"):
        RC.retificar(con, aid, agora=AGORA,
                     fundamento="mandado do Juízo de Cidade Exemplo",
                     teor="Retifico o nome da genitora, conforme sentença.")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 345, § 2º: a averbação de divórcio entra sem dizer se houve "
    "partilha de bens"))
def test_art_345_p2_divorcio_sem_a_informacao_da_partilha_e_recusado(con):
    """Art. 345, § 2º: nas averbações de divórcio consta, obrigatoriamente,
    a ocorrência ou não da partilha dos bens do casal."""
    cas = _assento_simples(con, especie="CASAMENTO",
                           nome="JOSE EXEMPLO E MARIA EXEMPLO")
    with pytest.raises(RC.RcError):
        RC.averbar(con, cas, agora=AGORA, natureza="outra",
                   teor="Averbo o divórcio do casal, decretado por escritura "
                        "pública lavrada no Tabelionato Exemplo, livro 1.",
                   fundamento="escritura pública de divórcio")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 374: averbar o divórcio no casamento não abre a pendência de "
    "anotação nos nascimentos dos cônjuges (declarar só roda no registro)"))
def test_art_374_divorcio_averbado_gera_anotacao_no_nascimento(con):
    """Arts. 367 e 374: o divórcio averbado se anota nos registros de
    nascimento dos cônjuges, em 5 dias."""
    import rc_anotacao as ANOT
    cas = _assento_simples(con, especie="CASAMENTO",
                           nome="JOSE EXEMPLO E MARIA EXEMPLO")
    antes = len(ANOT.pendencias_do_assento(con, cas))
    RC.averbar(con, cas, agora=AGORA, natureza="outra",
               teor="Averbo o divórcio do casal, sem bens a partilhar, por "
                    "escritura pública do Tabelionato Exemplo.",
               fundamento="escritura pública de divórcio")
    assert len(ANOT.pendencias_do_assento(con, cas)) > antes


def test_art_364_assento_cancelado_nao_recebe_averbacao(con):
    """Arts. 362 e 364: o cancelamento se averba; cancelado, o assento não
    recebe mais lançamento."""
    aid = _assento_simples(con)
    con.execute("UPDATE rc_assentos SET situacao='CANCELADO' WHERE id=?",
                (aid,))
    with pytest.raises(RC.RcError, match="CANCELADO"):
        RC.averbar(con, aid, agora=AGORA,
                   teor="Averbação qualquer que não pode entrar.")


def test_art_361_registro_bloqueado_nao_expede_certidao(con):
    """Art. 361: bloqueado o registro, o oficial não pratica ato nem expede
    certidão, salvo autorização judicial."""
    import rc_certidao as CE
    aid = _nascimento(con)["assento_id"]
    con.execute("UPDATE rc_assentos SET situacao='BLOQUEADO' WHERE id=?",
                (aid,))
    with pytest.raises(CE.CertidaoRCPNError):
        CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)


def test_art_360_bloqueio_so_com_a_ordem_e_trava_ato_e_certidao(con):
    """Arts. 360 e 361: o bloqueio exige a referência da ordem judicial;
    bloqueado, nem ato nem certidão; o desbloqueio, também por ordem, libera."""
    import rc_certidao as CE
    aid = _nascimento(con)["assento_id"]
    with pytest.raises(RC.RcError, match="ordem judicial"):
        RC.bloquear(con, aid, ordem_judicial="", agora=AGORA)
    RC.bloquear(con, aid, agora=AGORA, usuario="MARIO",
                ordem_judicial="Juízo de Cidade Exemplo, processo "
                               "0000000-00.2026.8.10.0000, decisão de 01/11/2026")
    with pytest.raises(RC.RcError, match="361"):
        RC.averbar(con, aid, agora=AGORA,
                   teor="Averbação qualquer que não pode entrar.")
    with pytest.raises(CE.CertidaoRCPNError, match="361"):
        CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)
    with pytest.raises(RC.RcError, match="ordem judicial"):
        RC.desbloquear(con, aid, ordem_judicial="ok", agora=AGORA)
    RC.desbloquear(con, aid, agora=AGORA,
                   ordem_judicial="Juízo de Cidade Exemplo, decisão de 02/11/2026")
    assert CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)["teor"]


def test_art_365_duplicidade_de_nascimento_pela_dnv_e_apontada(con):
    """Art. 365: constatada a duplicidade de assentos do mesmo fato, o
    oficial comunica. Dois nascimentos com a mesma DNV são apontados."""
    import gestor_rcpn as GR
    a = _nascimento(con)["assento_id"]
    b = _nascimento(con)["assento_id"]
    grupos = [g for g in GR.duplicidades(con) if set(g["ids"]) >= {a, b}]
    assert grupos and grupos[0]["por"] == "DNV"


# =====================================================================
# Arts. 328 e 373 — Livro E
# =====================================================================

@pytest.mark.parametrize("especie", ["INTERDICAO", "EMANCIPACAO", "AUSENCIA"])
def test_art_328_p2_registro_no_livro_e_abre_anotacao_nos_assentos(con, especie):
    """Arts. 328, § 2º, e 373: o registro da emancipação, da interdição e da
    ausência no Livro E se comunica/anota nos assentos de nascimento e
    casamento."""
    import rc_anotacao as ANOT
    aid = _assento_simples(con, especie=especie)
    alvos = {p["especie_alvo"] for p in ANOT.pendencias_do_assento(con, aid)}
    assert alvos == {"NASCIMENTO", "CASAMENTO"}


# =====================================================================
# Arts. 347 e 352 — averbação de CPF e retificação
# =====================================================================

def test_art_347_averbacao_de_cpf_e_gratuidade_conhecida():
    """Art. 347: a averbação do CPF nos assentos anteriores ao Prov. 63/2017
    é gratuita — gratuidade que o sistema conhece e aplica sozinho."""
    import custas as CU
    g = CU.gratuidade_por_pessoa("ART_347_CPF")
    assert g and "347" in g["fundamento"]


def test_art_352_retificacao_sem_fundamento_e_recusada(con):
    """Arts. 352 e 357: a retificação se faz por averbação, mediante petição
    ou de ofício — e com o fundamento dito. Sem ele, recusa."""
    aid = _assento_simples(con)
    with pytest.raises(RC.RcError, match="fundamento"):
        RC.retificar(con, aid, agora=AGORA, fundamento="",
                     teor="Retifico o nome da genitora, grafado errado.")
    r = RC.retificar(con, aid, agora=AGORA,
                     fundamento="art. 110 da Lei 6.015/1973",
                     teor="Retifico o nome da genitora, grafado errado.")
    assert r["tipo"] == "RETIFICACAO"


# =====================================================================
# Arts. 348 a 353 — retificação, restauração e suprimento
# =====================================================================

FUNDAMENTO_RR = ("o erro é evidente na comparação com a certidão de "
                 "nascimento apresentada, sem maior indagação")


def _processo_rr(con, **extra):
    import retificacao_rcpn as RR
    campos = dict(instituto="RETIFICACAO", forma="ESCRITO",
                  requerente_nome="MARIA EXEMPLO DA SILVA",
                  o_que_se_pede="corrigir o nome da genitora",
                  ano=2026, agora=AGORA, por="mario",
                  assento_descricao="Livro A-1, fl. 10, termo 1")
    campos.update(extra)
    return RR.abrir(con, **campos)


def test_art_348_p2_nao_se_decide_sem_a_consulta_a_crc(con):
    """Art. 348, § 2º: antes de decidir, consulta obrigatória à CRC."""
    import retificacao_rcpn as RR
    pid = _processo_rr(con)
    RR.instruir(con, pid, agora=AGORA, por="mario")
    with pytest.raises(RR.RetificacaoRcpnError, match="CRC"):
        RR.decidir(con, pid, decisao="DEFERIDO", fundamento=FUNDAMENTO_RR,
                   agora=AGORA, por="mario")


def test_art_348_p1_pedido_verbal_sem_termo_e_recusado(con):
    """Art. 348, § 1º, III: o pedido verbal é reduzido a termo imediatamente."""
    import retificacao_rcpn as RR
    with pytest.raises(RR.RetificacaoRcpnError, match="termo"):
        _processo_rr(con, forma="VERBAL")


def test_art_348_p3_decisao_fora_dos_10_dias_uteis_e_cobrada(con):
    """Art. 348, § 3º: decisão fundamentada em até 10 dias úteis do
    requerimento instruído. Passado o prazo, o processo aparece atrasado."""
    import retificacao_rcpn as RR
    pid = _processo_rr(con)
    prazo = RR.instruir(con, pid, agora=AGORA, por="mario")["prazo_ate"]
    assert prazo > HOJE
    atrasados = [p["id"] for p in RR.fora_do_prazo(con, hoje="2026-12-31")]
    assert pid in atrasados
    assert pid not in [p["id"] for p in RR.fora_do_prazo(con, hoje=HOJE)]


def test_art_353_erro_da_serventia_exige_fundamento_e_abre_ferc_e_ferj(con):
    """Art. 353: o erro imputável à serventia torna a retificação gratuita e
    obriga às comunicações; a marca exige fundamento próprio."""
    import retificacao_rcpn as RR
    pid = _processo_rr(con)
    RR.instruir(con, pid, agora=AGORA, por="mario")
    RR.registrar_consulta_crc(con, pid, o_que_se_procurou="nome e filiação",
                              resultado="nenhuma duplicidade encontrada",
                              agora=AGORA, por="mario")
    with pytest.raises(RR.RetificacaoRcpnError):
        RR.decidir(con, pid, decisao="DEFERIDO", fundamento=FUNDAMENTO_RR,
                   agora=AGORA, por="mario", erro_da_serventia=True)
    r = RR.decidir(con, pid, decisao="DEFERIDO", fundamento=FUNDAMENTO_RR,
                   agora=AGORA, por="mario", erro_da_serventia=True,
                   erro_fundamento="o termo foi digitado errado pela "
                                   "serventia na lavratura original")
    assert set(r["comunicacoes_abertas"]) >= {"FERC", "FERJ"}


# =====================================================================
# Arts. 367 e 372 — anotações
# =====================================================================

def test_art_372_obito_abre_anotacao_no_nascimento_e_no_casamento(con):
    """Art. 372: o óbito se anota nos assentos de nascimento e de casamento."""
    import rc_anotacao as ANOT
    aid = _obito(con)["assento_id"]
    alvos = {p["especie_alvo"] for p in ANOT.pendencias_do_assento(con, aid)}
    assert alvos == {"NASCIMENTO", "CASAMENTO"}


def test_art_367_anotacao_pendente_passados_5_dias_e_cobrada(con):
    """Art. 367: a anotação nos atos anteriores se faz em 5 dias. Passados
    os 5 dias, a pendência aparece fora do prazo."""
    import rc_anotacao as ANOT
    aid = _obito(con)["assento_id"]
    assert not [p for p in ANOT.fora_do_prazo(con, hoje="2026-11-07")
                if p["assento_id"] == aid]
    atrasadas = [p for p in ANOT.fora_do_prazo(con, hoje="2026-11-10")
                 if p["assento_id"] == aid]
    assert len(atrasadas) == 2


# =====================================================================
# Arts. 233, § 1º, 378, 379 e 386 — certidões
# =====================================================================

def test_art_379_e_386_reconhecimento_nao_se_transcreve_e_leva_a_inscricao(con):
    """Art. 379: a certidão de nascimento não menciona a natureza da
    filiação; art. 386: quando há averbação, a certidão traz «a presente
    certidão envolve elementos de averbação à margem do termo»."""
    import rc_certidao as CE
    aid = _nascimento(con)["assento_id"]
    RC.averbar(con, aid, agora=AGORA, natureza="reconhecimento_filiacao",
               teor="Averbo o reconhecimento de paternidade feito por "
                    "FULANO EXEMPLO RECONHECEDOR por escritura pública.",
               fundamento="escritura pública de reconhecimento")
    teor = CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)["teor"]
    assert "FULANO EXEMPLO RECONHECEDOR" not in teor
    assert "reconhecimento de paternidade" not in teor.lower()
    assert "envolve elementos de averbação" in teor


def test_art_378_pu_certidao_de_nascimento_traz_data_e_lugar(con):
    """Art. 378, parágrafo único: a certidão de nascimento indica a data do
    nascimento por extenso e o lugar onde ocorreu."""
    import rc_certidao as CE
    aid = _nascimento(con)["assento_id"]
    teor = CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)["teor"]
    assert "outubro" in teor.lower()
    assert "Hospital Municipal de Cidade Exemplo" in teor


def test_art_233_p1_certidao_nao_indica_estado_civil_dos_pais(con):
    """Art. 233, § 1º: vedado indicar, no termo e na certidão, o estado civil
    dos pais e a ordem de filiação."""
    import rc_certidao as CE
    pessoas = _pessoas_nascimento()
    for p in pessoas:
        if p["papel"] in ("PAI", "MAE"):
            p["estado_civil"] = "CASADO" if p["papel"] == "PAI" else "CASADA"
    aid = _nascimento(con, pessoas=pessoas)["assento_id"]
    teor = CE.emitir(con, aid, sv=SV, hoje=HOJE, agora=AGORA)["teor"].upper()
    assert "CASAD" not in teor
    assert "LEGÍTIM" not in teor and "LEGITIM" not in teor
