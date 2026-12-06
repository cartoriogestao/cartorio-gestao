"""Código de Normas do TJMA (Prov. COGEX 28/2026), Parte Geral — arts. 1 a 208.

Cada teste TENTA DESCUMPRIR uma regra da Parte Geral pela camada de serviço e
confere que o sistema RECUSA, AVISA ou CORRIGE. Onde ele ainda não coíbe, o teste
está marcado `xfail(strict=True)` com «LACUNA art. N» (ou «BUG art. N») e o corpo
afirma o comportamento CORRETO: falha hoje e passa quando a trava existir.

As faixas que este arquivo cobre:
    · qualificação e protocolo (arts. 33 e 34);
    · notas devolutivas e suscitação de dúvida (arts. 41 a 48);
    · comunicação oficial pelo Malote (art. 128) e acesso dos prepostos (art. 125);
    · selo de fiscalização eletrônico (arts. 130 a 135) e CNIB (art. 137);
    · sistemas e auditoria (art. 162), inteligência artificial (arts. 172 e 173);
    · expediente e dias úteis (art. 184);
    · livros administrativos: Diário Auxiliar e Depósito Prévio (arts. 188 a 207).

Dados todos fictícios: «Maria Exemplo da Silva», CNS 000000, «Cidade Exemplo».
"""
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import ato_selado as AS                              # noqa: E402
import auditoria_cadeia as AUDC                      # noqa: E402
import caixa_depositos as DEP                        # noqa: E402
import caixa_exigencia as CXEX                       # noqa: E402
import caixa_protocolo as CXP                        # noqa: E402
import gestor_expedientes as GEXP                    # noqa: E402
import ia_uso as IAU                                 # noqa: E402
import livro_deposito_previo as LDP                  # noqa: E402
import livro_diario as LD                            # noqa: E402
import livro_visitas as LV                           # noqa: E402
import livros_obrigatorios as LO                     # noqa: E402
import notas_partes as NP                            # noqa: E402
import oficial_obrigacoes as OO                      # noqa: E402
import ri_cnib as CNIB                               # noqa: E402
import ri_nota_devolutiva as NOTA                    # noqa: E402
import ri_prenotacao_prazo as PRAZO                  # noqa: E402
import selo_portal as PORTAL                         # noqa: E402
from bd_nativo import banco                          # noqa: E402
from ri_schema import eh_dia_util, soma_dias_uteis   # noqa: E402
# A montagem do selo é a da trava do selo pago (`test_selo_e_caixa`): o mesmo
# banco de Protesto, razão e caixa, e o fecho das conexões que ela abre.
from test_selo_e_caixa import (                      # noqa: E402,F401
    _casa, _fechar_as_conexoes, AGORA as AGORA_SELO, CNS, ESCREVENTE,
)

AGORA = "2026-12-04T09:15:00"
HOJE = "2026-12-04"
POR = "MARIA EXEMPLO DA SILVA"

SELO_A = "REGAVD000000OD1Q8BV5TOOZE492"
SELO_DE_OUTRA_CASA = "AVESVD999999NARRKWVNJCRSVO21"
TEXTO_ISENTO = (f"Selo Digital {SELO_A} Ato: 16.1 Total R$ 0,00 Emol R$ 0,00 "
                "Selo Isento Consulte em https://site-exemplo.invalid")


@pytest.fixture
def db(cg_casa):
    return cg_casa["db"]


# ------------------------------------------------------------------ montagem


def _selo_usado(db, numero: str, *, usado_em: str, ato: str = "13.23",
                emol: str = "125,01", fundos: str = "FERC R$ 3,75",
                marca: str = "", atribuicao: str = "NOTAS",
                referencia: str = "protocolo 2026.09.1") -> None:
    texto = (f"Selo: {numero} 01/09/2026 10:00:00, Ato: {ato}, "
             f"Parte(s): MARIA EXEMPLO DA SILVA, Total R$ 140,01 Emol R$ {emol} "
             f"{fundos} {marca} Consulte em https://site-exemplo.invalid")
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO sd_selos (numero, texto, atribuicao, referencia, ambiente,
                   obtido_em, usado_em)
               VALUES (%s, %s, %s, %s, 'PRODUCAO', %s, %s)""",
            (numero, texto, atribuicao, referencia, usado_em, usado_em))


def _prenotacao(db, *, numero: int = 9101, data: str = "2026-11-20",
                limite: str = "2026-12-10") -> dict:
    with db.transaction() as con:
        bd = banco(con)
        pid = bd.escrever(
            """INSERT INTO ri_protocolos (numero, livro, data_prenotacao, data_limite,
                   apresentante, natureza_titulo, situacao, criado_em)
               VALUES (%s, '1A', %s, %s, 'MARIA EXEMPLO DA SILVA', 'Compra e Venda',
                       'ABERTO', %s) RETURNING id""",
            (numero, data, limite, f"{data}T09:00:00"))[0]["id"]
        return dict(bd.um("SELECT * FROM ri_protocolos WHERE id = %s", (pid,)))


def _relida(db, tabela: str, linha_id: int) -> dict:
    with db.connect() as con:
        return dict(banco(con).um(f"SELECT * FROM {tabela} WHERE id = %s", (linha_id,)))


def _emitir_nota_ri(db, p: dict, *, fundamentacao="Lei 6.015/1973, art. 176, § 1º, II",
                    exigencias=("Apresentar a certidão de casamento atualizada da "
                                "transmitente.",),
                    data_nota="2026-11-25") -> dict:
    with db.transaction() as con:
        return NOTA.emitir(con, p, exigencias=list(exigencias),
                           fundamentacao=fundamentacao, data_nota=data_nota,
                           quem=POR, usuario_id=None, agora=f"{data_nota}T10:00:00")


def _protocolo_geral(db, *, atribuicao: str = "NOTAS", hora: str | None = "09:15") -> dict:
    with db.transaction() as con:
        return CXP.abrir(con, data_abertura=HOJE, agora=AGORA, atribuicao=atribuicao,
                         interessado="MARIA EXEMPLO DA SILVA", hora=hora)


def _abrir_exigencia(db, pid: int, *, texto="Apresentar a certidão de casamento "
                     "atualizada, expedida há no máximo 90 dias.",
                     fundamento="CN-MA, art. 34, § 5º", quem: str | None = POR) -> dict:
    with db.transaction() as con:
        return CXEX.abrir(con, pid, texto=texto, agora=AGORA, fundamento=fundamento,
                          quem=quem)


# ====================================================== arts. 33 e 34


def test_art_33_protocolo_numera_na_ordem_de_chegada_com_data(db):
    """Art. 33: o recibo de protocolo discrimina a posição do pedido na ordem de
    atendimento, com data e hora."""
    um = _protocolo_geral(db)
    dois = _protocolo_geral(db)
    assert um["numero"].startswith("2026.12.") and dois["numero"].startswith("2026.12.")
    assert int(dois["numero"].rsplit(".", 1)[1]) == int(um["numero"].rsplit(".", 1)[1]) + 1
    linha = _relida(db, "cx_protocolos", dois["protocolo_id"])
    assert linha["data_abertura"] == HOJE and linha["hora"] == "09:15"


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 33: `caixa_protocolo.abrir` chamado sem `hora` (OP de título, "
    "outras portas) grava o protocolo com hora vazia, e o recibo sai sem a hora"))
def test_art_33_protocolo_aberto_sem_hora_ganha_a_hora_da_abertura(db):
    """Art. 33: o recibo de protocolo traz data E hora; quem abre pelo serviço
    sem dizer a hora não pode gerar protocolo sem hora."""
    feito = _protocolo_geral(db, hora=None)
    assert _relida(db, "cx_protocolos", feito["protocolo_id"])["hora"] == "09:15"


def test_art_34_V_cpf_com_digito_errado_e_avisado():
    """Art. 34, V: a identificação traz o CPF; documento que não passa no dígito
    verificador não pode passar calado."""
    avisos = NP.avisos_do_cartao({"nome": "MARIA EXEMPLO DA SILVA", "ativo": 1,
                                  "documento": "123.456.789-00"})
    assert any("dígito verificador" in a for a in avisos)
    sem = NP.avisos_do_cartao({"nome": "MARIA EXEMPLO DA SILVA", "ativo": 1,
                               "documento": ""})
    assert any("sem CPF" in a for a in sem)


def test_art_34_qualificacao_incompleta_e_apontada():
    """Art. 34, II, III, V, VI e VII: nacionalidade, profissão, CPF, estado civil e
    endereço da parte; a falta de cada um é apontada antes do ato."""
    faltas = NP.campos_faltantes({"nome": "MARIA EXEMPLO DA SILVA"})
    for rotulo in ("CPF ou CNPJ", "nacionalidade", "estado civil", "profissão",
                   "endereço"):
        assert rotulo in faltas, rotulo


QUALIFICADA = {"nome": "MARIA EXEMPLO DA SILVA", "documento": "52998224725",
               "nacionalidade": "brasileira", "estado_civil": "solteira",
               "profissao": "professora", "endereco": "Rua de Exemplo, 100, Centro, "
               "Cidade Exemplo/MA, CEP 65000-000"}


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 34, II: `notas_partes.campos_faltantes` cobra a nacionalidade e "
    "não a naturalidade; a parte sem naturalidade passa como qualificada"))
def test_art_34_II_naturalidade_e_exigida():
    """Art. 34, II: a qualificação discrimina nacionalidade E naturalidade."""
    assert "naturalidade" in NP.campos_faltantes(dict(QUALIFICADA))


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 34, I: nome com abreviatura («MARIA E. DA SILVA») passa como "
    "qualificado; nada aponta a abreviatura"))
def test_art_34_I_nome_abreviado_e_apontado():
    """Art. 34, I: nome por extenso, vedadas abreviaturas."""
    assert NP.campos_faltantes(dict(QUALIFICADA, nome="MARIA E. DA SILVA"))


# ====================================================== arts. 41 a 45 — nota devolutiva


def test_art_41_nota_sem_exigencia_legivel_e_recusada(db):
    """Art. 41: as carências são discriminadas na nota, de forma clara; nota sem
    exigência que se leia devolve o pedido sem dizer o que fazer."""
    p = _protocolo_geral(db)
    with pytest.raises(CXEX.ExigenciaError, match="dez letras"):
        _abrir_exigencia(db, p["protocolo_id"], texto="doc")
    prenotacao = _prenotacao(db)
    with db.transaction() as con, pytest.raises(NOTA.NotaError, match="exigência"):
        NOTA.emitir(con, prenotacao, exigencias=["  "], fundamentacao="x",
                    data_nota="2026-11-25", quem=POR, usuario_id=None, agora=AGORA)


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 41, § 1º: `caixa_exigencia.abrir` aceita a nota de exigência sem "
    "fundamento legal (`fundamento` vazio vira NULL)"))
def test_art_41_par1_nota_geral_sem_fundamento_legal_e_recusada(db):
    """Art. 41, § 1º: cada carência tem fundamento fático e legal, com remissão
    expressa ao dispositivo que impede o ato."""
    p = _protocolo_geral(db)
    with pytest.raises(CXEX.ExigenciaError):
        _abrir_exigencia(db, p["protocolo_id"], fundamento=None)


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 41, § 1º: `ri_nota_devolutiva.emitir` emite a nota do RI com "
    "`fundamentacao` vazia"))
def test_art_41_par1_nota_do_ri_sem_fundamentacao_e_recusada(db):
    """Art. 41, § 1º: a nota devolutiva do RI também traz o fundamento legal."""
    p = _prenotacao(db)
    with pytest.raises(NOTA.NotaError):
        _emitir_nota_ri(db, p, fundamentacao=None)


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 41, § 2º: nota que só invoca princípio («legalidade», «segurança "
    "jurídica»), sem o fato nem o dispositivo, é aceita"))
def test_art_41_par2_nota_generica_por_principio_e_recusada(db):
    """Art. 41, § 2º: não se admitem notas genéricas que remetam só à violação de
    princípios, sem especificar fatos e requisitos não satisfeitos."""
    p = _protocolo_geral(db)
    with pytest.raises(CXEX.ExigenciaError):
        _abrir_exigencia(db, p["protocolo_id"],
                         texto="O título não atende ao princípio da legalidade.",
                         fundamento="Princípios da legalidade e da segurança jurídica.")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 41, §§ 3º e 4º: com a nota nº 1 ainda ABERTA, o balcão abre a nº 2 "
    "no mesmo protocolo sem dizer que a carência é superveniente"))
def test_art_41_par3_segunda_nota_com_a_primeira_aberta_e_recusada(db):
    """Art. 41, §§ 3º e 4º: as exigências vão numa única nota, de uma só vez; outra
    nota só por carência superveniente."""
    p = _protocolo_geral(db)
    _abrir_exigencia(db, p["protocolo_id"])
    with pytest.raises(CXEX.ExigenciaError):
        _abrir_exigencia(db, p["protocolo_id"], texto="Apresentar também a certidão "
                         "de ônus reais do imóvel.")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 41, §§ 3º e 4º: no RI, a prenotação DEVOLVIDA com nota ABERTA "
    "recebe outra nota sem justificativa de carência superveniente"))
def test_art_41_par3_segunda_nota_do_ri_com_a_primeira_aberta_e_recusada(db):
    """Art. 41, §§ 3º e 4º, no Registro de Imóveis."""
    p = _prenotacao(db)
    _emitir_nota_ri(db, p)
    with pytest.raises(NOTA.NotaError):
        _emitir_nota_ri(db, _relida(db, "ri_protocolos", p["id"]),
                        exigencias=("Apresentar a guia do ITBI quitada.",),
                        data_nota="2026-11-26")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 41, caput: `caixa_exigencia.abrir` grava a nota sem a "
    "identificação de quem a emitiu (`quem` vazio)"))
def test_art_41_nota_sem_identificacao_de_quem_emite_e_recusada(db):
    """Art. 41, caput: a nota traz data, identificação e assinatura do delegatário
    ou preposto."""
    p = _protocolo_geral(db)
    with pytest.raises(CXEX.ExigenciaError):
        _abrir_exigencia(db, p["protocolo_id"], quem=None)


def test_art_41_par7_e_art_42_par3_nota_nao_se_apaga_e_cancelar_exige_motivo(db):
    """Art. 42, § 3º: as notas devolutivas ficam arquivadas (controle das
    exigências e dos prazos); a nota emitida não some."""
    p = _protocolo_geral(db)
    nota = _abrir_exigencia(db, p["protocolo_id"])
    with db.transaction() as con, pytest.raises(CXEX.ExigenciaError):
        CXEX.cancelar(con, p["protocolo_id"], nota["id"], motivo="erro", agora=AGORA,
                      quem=POR)
    with db.transaction() as con:
        CXEX.cancelar(con, p["protocolo_id"], nota["id"], agora=AGORA, quem=POR,
                      motivo="Exigência emitida no protocolo errado; refeita no certo.")
    with db.connect() as con:
        todas = CXEX.do_protocolo(con, p["protocolo_id"])
    assert [n["situacao"] for n in todas] == [CXEX.CANCELADA]


def test_art_44_reingresso_na_vigencia_volta_ao_mesmo_numero(db):
    """Art. 44: reingressando o título na vigência da prenotação, ele recebe o mesmo
    lançamento no Protocolo, com igual número de ordem."""
    p = _prenotacao(db)
    feita = _emitir_nota_ri(db, p)
    nota = _relida(db, "ri_notas_devolutivas", feita["nota_id"])
    with db.transaction() as con:
        dentro = NOTA.reingresso(con, nota, _relida(db, "ri_protocolos", p["id"]),
                                 quando="2026-12-01", observacao=None, hoje="2026-12-01")
    depois = _relida(db, "ri_protocolos", p["id"])
    assert dentro is True
    assert (depois["numero"], depois["situacao"]) == (p["numero"], "ABERTO")
    assert _relida(db, "ri_notas_devolutivas", nota["id"])["situacao"] == "CUMPRIDA"


def test_art_44_par1_reingresso_vencida_a_prenotacao_pede_protocolo_novo(db):
    """Art. 44, § 1º: cancelada a prenotação pelo decurso do prazo, o título
    reapresentado exige protocolo novo."""
    p = _prenotacao(db, limite="2026-11-30")
    feita = _emitir_nota_ri(db, p)
    nota = _relida(db, "ri_notas_devolutivas", feita["nota_id"])
    with db.transaction() as con:
        dentro = NOTA.reingresso(con, nota, _relida(db, "ri_protocolos", p["id"]),
                                 quando="2026-12-03", observacao=None, hoje="2026-12-03")
    assert dentro is False
    assert _relida(db, "ri_notas_devolutivas", nota["id"])["situacao"] == "FORA_DO_PRAZO"
    assert _relida(db, "ri_protocolos", p["id"])["situacao"] == "DEVOLVIDO"


def test_art_44_reingresso_com_data_retroativa_pelo_escrevente_e_recusado(db):
    """Art. 44: a prioridade só se mantém dentro da vigência; data passada que
    salvaria a prenotação vencida não é registrada pelo escrevente."""
    p = _prenotacao(db, limite="2026-11-30")
    feita = _emitir_nota_ri(db, p)
    nota = _relida(db, "ri_notas_devolutivas", feita["nota_id"])
    with db.transaction() as con, pytest.raises(NOTA.NotaError, match="prioridade"):
        NOTA.reingresso(con, nota, _relida(db, "ri_protocolos", p["id"]),
                        quando="2026-11-28", observacao=None, hoje="2026-12-03",
                        papel="USER")


# ====================================================== arts. 46 a 48 — dúvida


def test_art_47_I_e_48_IV_duvida_anota_o_protocolo_e_suspende_a_prenotacao(db):
    """Art. 47, I: a dúvida é anotada à margem da prenotação; art. 48, IV: a
    prenotação fica suspensa durante o procedimento."""
    p = _prenotacao(db)
    with db.transaction() as con:
        PRAZO.suspender(con, p["id"], motivo="DUVIDA", quem=POR, hoje=date(2026, 11, 23))
    depois = _relida(db, "ri_protocolos", p["id"])
    assert PRAZO.suspensa(depois) and depois["suscitacao_duvida"] == "2026-11-23"
    with db.transaction() as con:
        volta = PRAZO.retomar(con, p["id"], quem=POR, hoje=date(2026, 11, 30))
    assert volta["dias"] == 5 and volta["data_limite"] == "2026-12-17"


@pytest.mark.xfail(strict=True, reason=(
    "BUG art. 48, IV: a dúvida nasce da nota devolutiva (art. 46), que põe a "
    "prenotação em DEVOLVIDO; `ri_prenotacao_prazo.suspender` só suspende "
    "prenotação ABERTA e recusa a suspensão pela dúvida"))
def test_art_48_IV_duvida_depois_da_nota_devolutiva_suspende_a_prenotacao(db):
    """Arts. 46 e 48, IV: efetivada a qualificação negativa e apresentada a nota,
    o interessado pode requerer a dúvida, e a prenotação fica suspensa."""
    p = _prenotacao(db)
    _emitir_nota_ri(db, p)
    with db.transaction() as con:
        PRAZO.suspender(con, p["id"], motivo="DUVIDA", quem=POR, hoje=date(2026, 11, 27))
    assert PRAZO.suspensa(_relida(db, "ri_protocolos", p["id"]))


# ====================================================== arts. 125 e 128 a 129


def test_art_125_preposto_desligado_perde_o_acesso_na_hora(cg_casa):
    """Art. 125: o delegatário revoga o acesso do preposto imediatamente após o fim
    do vínculo; quem já estava logado sai."""
    from conftest import cg_login
    db, c = cg_casa["db"], cg_casa["c"]
    senha = "Senha#Exemplo12345"
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", senha, "ADMIN")
    uid = db.create_user("preposto", "MARIA EXEMPLO DA SILVA", senha, "USER")
    cg_login(c, "preposto", senha)
    assert c.get("/caixa/protocolos").status_code == 200
    db.set_user_active(uid, False)
    resposta = c.get("/caixa/protocolos")
    assert resposta.status_code in (302, 303)
    assert "/login" in resposta.headers.get("Location", "")
    cg_login(c, "preposto", senha, recusa=True)


def test_art_128_par1_prazo_do_malote_comeca_no_dia_util_seguinte():
    """Art. 128, §§ 1º e 2º: o prazo começa no primeiro dia útil seguinte à
    disponibilização e conta só dias úteis."""
    # 04/12/2026 é sexta: o prazo de 5 dias úteis vai de 07/12 a 11/12.
    prazo = GEXP._prazo({"received_at": "2026-12-04T15:00:00"},
                        {"prazo_dias": 5, "dias_uteis": True})
    assert prazo == "2026-12-11"


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 128, § 2º: sem a marca `dias_uteis` na leitura do expediente, "
    "`gestor_expedientes._prazo` conta o prazo do Malote em dias corridos"))
def test_art_128_par2_prazo_do_malote_sem_marca_conta_dias_uteis():
    """Art. 128, § 2º: a contagem de TODOS os prazos do Malote computa só dias
    úteis."""
    prazo = GEXP._prazo({"received_at": "2026-12-04T15:00:00"}, {"prazo_dias": 5})
    assert prazo == "2026-12-11"


# ====================================================== arts. 130 a 135 — selo


def _registrar_a_mao(con, numero: str, *, ato_id: int, texto: str | None = None,
                     cns: str = CNS):
    return AS.registrar_selo_obtido_a_mao(
        con, numero, tabela="pt_atos", ato_id=ato_id, atribuicao="PROTESTO",
        agora=AGORA_SELO, cns=cns, usuario=ESCREVENTE, texto=texto)


def test_art_130_ato_sem_selo_fica_na_lista_dos_atos_sem_selo():
    """Art. 130, § 2º: nenhum ato sujeito a selagem se conclui sem o selo; o ato
    sem selo aparece para o oficial até ser selado."""
    con = _casa()
    sem = {int(a["id"]) for a in AS.atos_sem_selo(con, "pt_atos")}
    assert {1, 2, 3} <= sem
    _registrar_a_mao(con, SELO_A, ato_id=1, texto=TEXTO_ISENTO)
    con.commit()
    assert 1 not in {int(a["id"]) for a in AS.atos_sem_selo(con, "pt_atos")}


def test_art_134_selo_ja_usado_em_outro_ato_e_recusado():
    """Art. 134, parágrafo único: a reutilização do selo é falta grave; o mesmo
    selo em outro ato é recusado."""
    con = _casa()
    _registrar_a_mao(con, SELO_A, ato_id=1, texto=TEXTO_ISENTO)
    con.commit()
    with pytest.raises(AS.AtoError):
        _registrar_a_mao(con, SELO_A, ato_id=2, texto=TEXTO_ISENTO)
    con.rollback()
    linhas = banco(con).ler("SELECT tabela, ato_id FROM sd_selos WHERE numero = %s",
                            (SELO_A,))
    assert [(x["tabela"], int(x["ato_id"])) for x in linhas] == [("pt_atos", 1)]


def test_art_134_selo_de_outra_serventia_e_recusado():
    """Art. 134, parágrafo único: cessão ou desvio de selo; o selo de outro CNS
    não entra no livro desta serventia."""
    con = _casa()
    with pytest.raises(AS.AtoError, match="não é desta serventia"):
        _registrar_a_mao(con, SELO_DE_OUTRA_CASA, ato_id=1)
    con.rollback()


def test_art_130_e_134_codigo_sem_forma_de_selo_e_recusado():
    """Art. 130: o selo é código alfanumérico único gerado pelo sistema do TJMA;
    o que não tem a forma dele não é selo."""
    con = _casa()
    with pytest.raises(AS.AtoError, match="forma de selo"):
        _registrar_a_mao(con, "SELO-DIGITADO-ERRADO", ato_id=1)
    con.rollback()


def test_art_135_selo_cancelado_fica_pendente_ate_comunicado_ao_tjma(db):
    """Art. 135: erro ou falha no selo é comunicado à Corregedoria por canal
    oficial, com registro para auditoria; o selo cancelado fica em aviso até
    ser comunicado, e gerar o papel não é comunicar."""
    with db.transaction() as con:
        PORTAL.init_selo_portal_schema(con)
        banco(con).escrever(
            """INSERT INTO sd_selos (numero, atribuicao, referencia, ambiente, obtido_em,
                   cancelado_em, cancelado_por, motivo_cancelamento)
               VALUES (%s, 'NOTAS', 'protocolo 2026.11.3', 'PRODUCAO', %s, %s, %s,
                       'Ato não concluído: parte desistiu.')""",
            (SELO_A, "2026-11-10T09:00:00", "2026-11-10T10:00:00", POR))
    with db.connect() as con:
        assert PORTAL.nao_comunicados(con)["n"] == 1
    with db.transaction() as con:
        remessa = PORTAL.gerar_oficio(con, inicio="2026-11-01", fim="2026-11-30",
                                      agora=AGORA, usuario=POR)
    with db.connect() as con:
        assert PORTAL.nao_comunicados(con)["n"] == 1, "rascunho não é comunicação"
    with db.transaction() as con:
        PORTAL.marcar_comunicado(con, remessa, agora=AGORA, usuario=POR,
                                 protocolo="MALOTE-EXEMPLO-1")
    with db.connect() as con:
        assert PORTAL.nao_comunicados(con)["n"] == 0
    with db.transaction() as con, pytest.raises(PORTAL.PortalError):
        PORTAL.marcar_comunicado(con, remessa, agora=AGORA, usuario=POR)


def test_art_133_e_190_I_d_selo_isento_entra_no_livro_sem_somar_receita(db):
    """Art. 133: ato isento ou gratuito usa selo de categoria própria; art. 190, I,
    d: o livro diário mostra o tipo do selo (normal ou isento)."""
    _selo_usado(db, "ISENTOEXEMPLO000000000000001", usado_em="2026-09-04T09:00:00",
                ato="16.3", emol="100,00", marca="Selo Isento")
    _selo_usado(db, "NORMALEXEMPLO000000000000001", usado_em="2026-09-04T10:00:00")
    with db.connect() as con:
        livro = LD.apurar(con, "2026-09")
    tipos = {r["selo"]: (r["tipo"], r["receita"]) for r in livro["dias"][0]["receitas"]}
    assert tipos["ISENTOEXEMPLO000000000000001"] == (LD.ISENTO, 0)
    assert tipos["NORMALEXEMPLO000000000000001"] == (LD.NORMAL, 12501)
    assert livro["receita_bruta"] == 12501 and livro["isentos"] == 1


# ====================================================== art. 137 — CNIB


@pytest.mark.parametrize("natureza", ["Compra e Venda", "Hipoteca", "Alienação Fiduciária",
                                      "Doação"])
def test_art_137_par1_alienacao_e_oneracao_exigem_consulta_a_cnib(natureza):
    """Art. 137, § 1º: o RI consulta a CNIB antes de qualquer ato de alienação ou
    oneração de imóvel."""
    assert CNIB.exige_consulta(natureza, "R") is True


# ====================================================== art. 162 — log


def test_art_162_par1_registro_alterado_na_auditoria_e_acusado(db):
    """Art. 162, § 1º: o sistema registra o histórico das operações, com usuário,
    data e hora; mexer depois no registro não pode passar calado."""
    db.log(None, "normas-tjma", "NORMAS_TJMA_PRIMEIRO", "TESTE", 1, {"n": 1})
    db.log(None, "normas-tjma", "NORMAS_TJMA_SEGUNDO", "TESTE", 2, {"n": 2})
    with db.connect() as con:
        linhas = [dict(x) for x in banco(con).ler("SELECT * FROM audit_logs ORDER BY id")]
    nossas = [x for x in linhas if str(x["action"]).startswith("NORMAS_TJMA_")]
    assert len(nossas) == 2 and all(x["ts"] and x["hash_linha"] for x in nossas)
    assert not AUDC.divergencias(linhas)
    try:
        with db.transaction() as con:
            banco(con).escrever("UPDATE audit_logs SET details = %s WHERE id = %s",
                                (json.dumps({"n": 999}), nossas[0]["id"]))
    except Exception:                                   # noqa: BLE001
        return                                          # o banco recusa: melhor ainda
    with db.connect() as con:
        linhas = [dict(x) for x in banco(con).ler("SELECT * FROM audit_logs ORDER BY id")]
    acusadas = AUDC.divergencias(linhas)
    assert any(x["id"] == nossas[0]["id"] and x["motivo"] == "conteúdo mudou"
               for x in acusadas)


# ====================================================== arts. 170 a 173 — IA


def test_art_172_incidente_de_ia_nao_guarda_dado_de_pessoa(db):
    """Art. 172 (LGPD) e art. 170, § 4º, III: o incidente vai ao relatório à
    COGEX; dado de pessoa não entra nele."""
    with db.transaction() as con, pytest.raises(IAU.IncidenteError, match="data"):
        IAU.registrar_incidente(con, registrado_por=POR, agora=AGORA, data="ontem",
                                o_que="Resposta do modelo veio vazia.")
    with db.transaction() as con:
        iid = IAU.registrar_incidente(
            con, registrado_por=POR, agora=AGORA, data="2026-12-03",
            o_que="O resumo citou o CPF 529.982.247-25 da parte.",
            causa="Documento enviado sem máscara; contato maria@exemplo.invalid.")
    with db.connect() as con:
        linha = banco(con).um("SELECT * FROM ia_incidentes WHERE id = %s", (iid,))
    texto = f"{linha['o_que']} {linha['causa']}"
    assert "529.982.247-25" not in texto and "maria@exemplo.invalid" not in texto


def test_art_173_fornecedor_de_ia_fora_do_brasil_e_sem_iso_e_apontado():
    """Art. 173, I, II e IV: solução no território nacional, ISO 27001 e banco no
    servidor da serventia; o que contraria vira pendência."""
    pend = " ".join(IAU.pendencias({
        "empresa": "Fornecedor Exemplo", "pais_processa": "Estados Unidos",
        "pais_armazena": "Estados Unidos", "retencao": IAU.GUARDA,
        "iso27001": IAU.NAO}))
    assert "fora do Brasil" in pend and "ISO 27001" in pend
    assert "servidor da serventia" in pend
    assert IAU.pendencias(None), "sem dados do fornecedor também é pendência"


# ====================================================== art. 184 — expediente


def test_art_184_prazo_em_dia_util_pula_fim_de_semana_e_feriado():
    """Art. 184: o expediente é suspenso aos sábados, domingos e feriados."""
    assert soma_dias_uteis(date(2026, 9, 4), 1) == date(2026, 9, 8)   # 07/09 feriado
    assert soma_dias_uteis(date(2026, 11, 19), 1) == date(2026, 11, 23)  # 20/11 + fim de semana
    assert not eh_dia_util(date(2026, 12, 5)) and not eh_dia_util(date(2026, 12, 25))


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 184, § 1º: `ri_schema.feriados_nacionais` conta a segunda e a "
    "terça de Carnaval e Corpus Christi (pontos facultativos) como feriado por "
    "padrão, sem ato expresso da Corregedoria; os prazos em dia útil se alongam"))
def test_art_184_par1_ponto_facultativo_nao_suspende_o_expediente():
    """Art. 184, § 1º: ponto facultativo do foro judicial não suspende,
    automaticamente, o expediente extrajudicial."""
    assert eh_dia_util(date(2027, 2, 9))        # terça de Carnaval de 2027
    assert eh_dia_util(date(2027, 5, 27))       # Corpus Christi de 2027


# ====================================================== arts. 188 a 189


def test_art_188_os_tres_livros_administrativos_estao_no_sistema():
    """Art. 188: Visitas e Correições, Diário Auxiliar e Depósito Prévio são
    obrigatórios em toda serventia."""
    todos = {x["chave"]: x for x in LO.LIVROS if x["grupo"] == "TODAS"}
    assert {"ADM_VISITAS", "ADM_DIARIO", "ADM_DEPOSITO"} <= set(todos)
    assert all(todos[c]["situacao"] != LO.FALTA and todos[c]["rotas"]
               for c in ("ADM_VISITAS", "ADM_DIARIO", "ADM_DEPOSITO"))


def test_art_189_visita_no_futuro_ou_sem_termo_nao_entra_no_livro(db):
    """Art. 189: o Livro de Visitas e Correições é escriturado eletronicamente; o
    lançamento é de fato havido, com o termo da autoridade."""
    base = {"natureza": "CORREICAO_ORDINARIA",
            "autoridade": "Juiz corregedor permanente da comarca",
            "termo": "Livros e arquivos examinados; nada a anotar."}
    with db.transaction() as con, pytest.raises(LV.VisitaError):
        LV.lancar(con, hoje=HOJE, agora=AGORA, por=POR, data="2026-12-10", **base)
    with db.transaction() as con, pytest.raises(LV.VisitaError):
        LV.lancar(con, hoje=HOJE, agora=AGORA, por=POR, data="2026-12-01",
                  **dict(base, termo="ok"))


# ====================================================== arts. 190 a 194 — Diário Auxiliar


def test_art_190_II_despesa_sem_comprovante_sem_detalhe_ou_futura_e_recusada(db):
    """Art. 190, II: a despesa se lança no dia do efetivo pagamento, com descrição
    detalhada e espécie e número do documento que a comprova."""
    certa = {"data": "2026-12-02", "descricao": "Conta de energia elétrica da sede",
             "documento_especie": "Fatura", "valor": "350,00"}
    for errada, trecho in ((dict(certa, documento_especie=""), "espécie"),
                           (dict(certa, descricao="luz"), "detalhe"),
                           (dict(certa, data="2026-12-20"), "futuro"),
                           (dict(certa, valor="0,00"), "maior que zero")):
        with db.transaction() as con, pytest.raises(LD.DiarioError, match=trecho):
            LD.lancar_despesa(con, hoje=HOJE, agora=AGORA, por=POR, **errada)


def test_art_190_par2_despesa_lancada_nao_se_apaga_so_se_anula_com_motivo(db):
    """Art. 190, § 2º e art. 206: o lançamento se conserva; a correção mantém o
    histórico."""
    with db.transaction() as con:
        did = LD.lancar_despesa(con, hoje=HOJE, agora=AGORA, por=POR, data="2026-11-10",
                                descricao="Conta de energia elétrica da sede",
                                documento_especie="Fatura", documento_numero="123",
                                valor="350,00")
    with db.transaction() as con, pytest.raises(LD.DiarioError, match="por que"):
        LD.anular_despesa(con, did, agora=AGORA, por=POR, motivo="erro")
    with db.transaction() as con:
        LD.anular_despesa(con, did, agora=AGORA, por=POR,
                          motivo="Lançada em dobro: a fatura já estava no dia 09.")
    with db.connect() as con:
        assert LD.apurar(con, "2026-11")["despesas"] == 0
        historico = LD.despesas_do_mes(con, "2026-11", com_anuladas=True)
    assert [int(x["id"]) for x in historico] == [did] and historico[0]["motivo_anulacao"]


def test_art_191_e_202_deposito_previo_nao_e_receita_e_vira_receita_no_dia_do_ato(db):
    """Art. 191: depósito prévio não é receita; art. 202: praticado o ato, o valor
    entra como receita no Diário, na data da prática."""
    with db.transaction() as con:
        bd = banco(con)
        pid = bd.escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, criado_em)
               VALUES ('2026.08.9', '2026-08-20', 'NOTAS', %s) RETURNING id""",
            (AGORA,))[0]["id"]
        bd.escrever(
            """INSERT INTO cx_depositos (numero, data, depositante, valor, saldo,
                   protocolo_id, criado_em)
               VALUES ('DP2026.08.9', '2026-08-20', 'MARIA EXEMPLO DA SILVA', '500,00',
                       '500,00', %s, %s)""", (pid, AGORA))
    _selo_usado(db, "NORMALEXEMPLO000000000000002", usado_em="2026-09-03T10:00:00",
                referencia="protocolo 2026.08.9")
    with db.connect() as con:
        agosto, setembro = LD.apurar(con, "2026-08"), LD.apurar(con, "2026-09")
    assert agosto["receita_bruta"] == 0 and agosto["atos"] == 0
    assert setembro["receita_bruta"] == 12501
    assert setembro["dias"][0]["dia"] == "2026-09-03"
    linha = setembro["dias"][0]["receitas"][0]
    assert linha["selo"] == "NORMALEXEMPLO000000000000002" and linha["ato"] == "13.23"
    assert linha["fundos"]["FERC"] == 375                # fundo não é receita
    assert linha["fundos"]["FERJ"] is not None           # art. 190, I, k


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 190, III, b a d, e art. 192: o Diário não tem onde lançar "
    "ressarcimento de atos gratuitos, renda mínima nem a receita de serviços "
    "autorizados (`livro_diario.FORA_DO_SISTEMA`)"))
def test_art_190_III_e_192_totais_de_ressarcimento_renda_minima_e_servicos_autorizados(db):
    """Art. 190, III, b a d; art. 192: o Diário totaliza o ressarcimento de
    gratuitos, a renda mínima e os serviços autorizados, lançados à parte."""
    with db.connect() as con:
        livro = LD.apurar(con, "2026-09")
    for chave in ("ressarcimento_gratuitos", "renda_minima", "servicos_autorizados"):
        assert chave in livro, chave


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA arts. 193 e 204: o emolumento diferido não vira receita no pagamento; "
    "o Diário só conta quantos selos diferidos houve"))
def test_art_193_e_204_emolumento_diferido_entra_como_receita_no_pagamento(db):
    """Arts. 193 e 204: o emolumento diferido é escriturado como receita quando
    pago, com as referências do ato."""
    _selo_usado(db, "DIFERIDOEXEMPLO0000000000001", usado_em="2026-09-04T09:00:00",
                marca="Diferido")
    with db.connect() as con:
        livro = LD.apurar(con, "2026-09")
    assert livro["diferidos"] == 1
    assert "diferidos_recebidos" in livro


# ====================================================== arts. 205 a 207


def test_art_205_mes_em_curso_nao_se_gera_e_o_prazo_e_o_5o_dia_util(db):
    """Art. 205: o Diário é gerado mensalmente, até o 5º dia útil do mês seguinte."""
    with db.transaction() as con, pytest.raises(LD.DiarioError, match="ainda não acabou"):
        LD.gerar(con, "2026-12", hoje=HOJE, agora=AGORA, por=POR)
    assert LD.prazo_de_geracao("2026-11") == date(2026, 12, 7)
    with db.connect() as con:
        situacao = LD.situacao_do_mes(con, "2026-10", hoje=HOJE)
    assert situacao["atrasado"] and not situacao["gerado"]


def test_art_206_nova_geracao_so_por_retificacao_circunstanciada_e_a_antiga_fica(db):
    """Art. 206: vedada a nova geração, salvo retificação circunstanciada,
    mantido o histórico; a fotografia gerada acusa mexida posterior."""
    _selo_usado(db, "NORMALEXEMPLO000000000000003", usado_em="2026-11-03T10:00:00")
    with db.transaction() as con:
        v1 = LD.gerar(con, "2026-11", hoje=HOJE, agora=AGORA, por=POR)
    with db.transaction() as con, pytest.raises(LD.DiarioError, match="art. 206"):
        LD.gerar(con, "2026-11", hoje=HOJE, agora=AGORA, por=POR, motivo="refaz")
    with db.transaction() as con:
        v2 = LD.gerar(con, "2026-11", hoje=HOJE, agora=AGORA, por=POR,
                      motivo="Retificação: selo do dia 03 lançado com o ato errado.")
    assert (v1["versao"], v2["versao"]) == (1, 2)
    with db.connect() as con:
        assert [g["versao"] for g in LD.geracoes(con, "2026-11")] == [2, 1]
        assert LD.geracao(con, v1["id"])["integra"]
    with db.transaction() as con:
        banco(con).escrever(
            "UPDATE ld_geracoes SET conteudo = replace(conteudo, '12501', '1') WHERE id = %s",
            (v1["id"],))
    with db.connect() as con:
        assert not LD.geracao(con, v1["id"])["integra"]


def test_art_207_envio_anual_ate_o_primeiro_dia_util_de_maio():
    """Art. 207: até o primeiro dia útil de maio, o Diário do exercício anterior
    vai à Coordenadoria de Análise de Contas e ao juiz corregedor."""
    anual = next(o for o in OO.OBRIGACOES if o["codigo"] == "LIVRO_DIARIO_ANUAL")
    # 1º/05/2027 é sábado (e feriado): o prazo é segunda, 03/05.
    assert OO.proximo_vencimento(anual, date(2026, 12, 4)) == (date(2027, 5, 3),
                                                              "ano de 2026")


# ====================================================== arts. 195 a 202 — Depósito Prévio


def test_art_198_deposito_sem_protocolo_sem_orcamento_e_movimento_sem_rastro_sao_apontados(db):
    """Art. 198: o livro indica protocolo (I), conversão com o ato (IV), devolução
    com justificativa (V) e orçamento completo (VI)."""
    with db.transaction() as con:
        did = banco(con).escrever(
            """INSERT INTO cx_depositos (numero, data, depositante, valor, saldo, criado_em)
               VALUES ('DP2026.11.5', '2026-11-05', 'MARIA EXEMPLO DA SILVA', '300,00',
                       '0,00', %s) RETURNING id""", (AGORA,))[0]["id"]
    db.log(None, "normas-tjma", LDP.USADO, "DEPOSITO", did,
           {"usado": "100,00", "saldo": "200,00"}, None)
    db.log(None, "normas-tjma", LDP.DEVOLVIDO, "DEPOSITO", did, {"valor": "200,00"}, None)
    with db.connect() as con:
        linha = next(x for x in LDP.livro(con)["linhas"] if x["id"] == did)
    incisos = {f.split(" ")[0] for f in linha["faltas"]}
    assert {"I", "IV", "V", "VI"} <= incisos, linha["faltas"]


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 197: `caixa_depositos.criar` grava o depósito sem protocolo, sem "
    "serviço e sem orçamento; o recibo sai sem a discriminação orçamentária (o "
    "livro só aponta a falta depois)"))
def test_art_197_deposito_sem_orcamento_e_recusado(db):
    """Art. 197: o recibo do depósito discrimina o orçamento de todos os valores
    previstos para o serviço requerido."""
    with db.transaction() as con, pytest.raises(ValueError):
        DEP.criar(con, valor_centavos=30000, depositante="MARIA EXEMPLO DA SILVA",
                  agora=AGORA, hoje=date(2026, 12, 4))
