"""CÓDIGO DE NORMAS DO TJMA (Prov. COGEX 28/2026) × SISTEMA — RCPJ, RTD e contratos marítimos.

Faixa: arts. 398 a 423 (Registro Civil das Pessoas Jurídicas), 953 a 994 (Registro de
Títulos e Documentos) e 995 a 1020 (contratos marítimos e disposições finais).

CADA TESTE TENTA DESCUMPRIR A REGRA pela camada de serviço (`rg_titulo`, `rg_registro`,
`rg_notificacao`, `rg_fiduciaria`, `rg_livros`, `rg_doi`) e confere que o sistema RECUSA,
AVISA ou CORRIGE. Onde ele ainda deixa passar, o teste está `xfail(strict=True)` com
«LACUNA art. N» e o corpo afirma o comportamento CORRETO: falha hoje, passa no dia em que a
trava existir (e aí o `strict` avisa para tirar a marca).

Contratos marítimos (arts. 995 a 1018) não têm teste: a casa não pratica a atribuição no
sistema (`atribuicoes.ATRIBUICOES` tem seis, sem marítimo; só o catálogo de caminhos de
selo do `selador` cita «/selo/maritimo»).

Dados fictícios: Cidade Exemplo, CNS 000000, «Maria Exemplo da Silva».
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

from banco_de_teste import conexao_de_teste  # noqa: E402

import livro_nucleo as LN  # noqa: E402
import rg_doi as RDOI  # noqa: E402
import rg_fiduciaria as FID  # noqa: E402
import rg_livros as RGL  # noqa: E402
import rg_normas as NORMAS  # noqa: E402
import rg_notificacao as N  # noqa: E402
import rg_registro as RG  # noqa: E402
import rg_schema as RGS  # noqa: E402
import rg_titulo as TIT  # noqa: E402
from bd_nativo import banco  # noqa: E402
from nucleo_schema import init_nucleo_schema  # noqa: E402

AGORA = "2026-10-20T10:00:00"
HOJE = "2026-10-20"
EXTENSO = "vinte de outubro de dois mil e vinte e seis"
SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO/MA",
      "ri_cidade": "Cidade Exemplo", "ri_uf": "MA", "ri_cns": "000000",
      "serventia_titular": "FULANO DE EXEMPLO",
      "serventia_titulo": "Oficial de Registro"}
CNPJ_FICTICIO = "00000010000127"
LISTA_OK = {"enquadramento": "ART410", "lista_presenca": "APRESENTADA",
            "referencia_doc": "fls. 3 do processo"}
SEDE_COMPLETA = "Rua de Exemplo, 100, Centro, Cidade Exemplo/MA, CEP 65000-000"


# ------------------------------------------------------------------ o preparo


@pytest.fixture()
def con():
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    init_nucleo_schema(c)
    c.executescript("""
        CREATE TABLE IF NOT EXISTS cx_protocolos (
            id INTEGER PRIMARY KEY AUTOINCREMENT, numero TEXT);
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT);
    """)
    RGS.init_rg_schema(c)
    N.init_rg_notificacao_schema(c)
    return c


def _receber(con, **kw) -> dict:
    padrao = {"atribuicao": TIT.RTD, "sv": SV, "agora": AGORA,
              "data_extenso": EXTENSO, "data_apresentacao": HOJE,
              "apresentante": "MARIA EXEMPLO DA SILVA",
              "apresentante_documento": "00000000191",
              "natureza": "Contrato de locação de bem móvel",
              "especie_lancamento": "INTEGRAL",
              "previsao_entrega": "2026-10-27", "usuario": "teste"}
    padrao.update(kw)
    return TIT.receber(con, **padrao)


def _positiva(con, titulo_id: int) -> None:
    TIT.qualificar(con, titulo_id, resultado=TIT.POSITIVA, agora=AGORA,
                   usuario="teste")


def _titulo_pronto(con, **kw) -> int:
    tid = _receber(con, **kw)["titulo_id"]
    _positiva(con, tid)
    return tid


def _registrar(con, titulo_id: int, serie: str, **kw) -> dict:
    return TIT.registrar(con, titulo_id, serie=serie, sv=SV, agora=AGORA,
                         data_extenso=EXTENSO, teor="Teor de exemplo do registro.",
                         usuario="teste", **kw)


def _pj(con, nome: str, **kw) -> dict:
    """Registra uma pessoa jurídica no Livro A pelo caminho da tela (com conferência)."""
    tid = _titulo_pronto(con, atribuicao=TIT.RCPJ, apresentante=nome,
                         apresentante_documento=CNPJ_FICTICIO,
                         natureza=kw.pop("natureza", "Estatuto de associação"))
    padrao = {"conferir_denominacao": True, "forma_pj": "ASSOCIACAO",
              "lista_presenca": dict(LISTA_OK),
              "declaracoes": {"denominacao": nome, "sede": SEDE_COMPLETA,
                              "fins": "Fins de exemplo"}}
    padrao.update(kw)
    return _registrar(con, tid, "PJ_A", **padrao)


def _quantos_registros(con) -> int:
    return int(banco(con).valor("SELECT count(*) AS n FROM rg_registros"))


# ===================================================================== RCPJ


def test_art_402_par1_denominacao_identica_no_livro_a_e_recusada(con):
    """Art. 402, § 1º: é vedado registrar pessoa jurídica com denominação idêntica a outra
    já existente. A segunda associação com o mesmo nome não se lavra."""
    _pj(con, "ASSOCIAÇÃO DE EXEMPLO DO BAIRRO NOVO")
    antes = _quantos_registros(con)
    with pytest.raises(TIT.TituloError, match="mesma denominação|esta denominação"):
        _pj(con, "Associação de Exemplo do Bairro Novo")
    assert _quantos_registros(con) == antes


def test_art_402_par1_denominacao_semelhante_exige_fundamentacao(con):
    """Art. 402, § 1º: também é vedada a denominação SEMELHANTE que cause dúvida. A
    parecida só passa com a fundamentação escrita de quem qualifica."""
    _pj(con, "ASSOCIAÇÃO DE EXEMPLO DO BAIRRO NOVO")
    with pytest.raises(TIT.TituloError, match="parecida"):
        _pj(con, "BAIRRO NOVO EXEMPLO ASSOCIAÇÃO")


def test_art_403_titulo_do_rcpj_entra_no_livro_de_protocolo_proprio(con):
    """Art. 403: o RCPJ usa Livro de Protocolo, de 300 folhas, para apontar todo título
    apresentado. O título do RCPJ não pode cair no protocolo do RTD."""
    feito = _receber(con, atribuicao=TIT.RCPJ)
    livro = banco(con).um("SELECT serie FROM nu_livros WHERE id=%s", (feito["livro_id"],))
    assert livro["serie"] == "PJ_PROTOCOLO"
    assert LN.serie("PJ_PROTOCOLO").folhas == 300


def test_art_404_indicador_pessoal_acha_a_parte_do_registro(con):
    """Art. 404: índices eletrônicos com as partes e intervenientes de todos os registros.
    A parte incluída no registro aparece no indicador pessoal."""
    feito = _pj(con, "ASSOCIAÇÃO DE EXEMPLO DO INDICADOR")
    RGL.incluir_parte(con, feito["registro_id"], nome="MARIA EXEMPLO DA SILVA",
                      documento="00000000191", papel="PRESIDENTE", agora=AGORA,
                      usuario="teste")
    achados = RGL.indicador_pessoal(con, atribuicao=TIT.RCPJ, busca="maria exemplo")
    assert any("MARIA EXEMPLO DA SILVA" in str(dict(a).values()) for a in achados)


@pytest.mark.xfail(strict=True, reason="LACUNA art. 407, I: registro de cooperativa, "
                   "factoring ou firma individual é lavrado; rg_normas só lembra na tela")
@pytest.mark.parametrize("natureza", ["Estatuto de sociedade cooperativa de exemplo",
                                      "Contrato social de empresa de factoring",
                                      "Requerimento de firma individual"])
def test_art_407_i_registro_de_cooperativa_factoring_ou_firma_individual_vedado(con, natureza):
    """Art. 407, I: é vedado o registro de sociedades cooperativas, empresas de factoring
    e firmas individuais. O registro dessas naturezas no Livro A tem de ser recusado."""
    with pytest.raises((TIT.TituloError, RG.RgError)):
        _pj(con, "ENTIDADE DE EXEMPLO", natureza=natureza, forma_pj="OUTRA")


def test_art_407_vii_palavra_reservada_na_denominacao_levanta_aviso(con):
    """Art. 407, VII: denominação com «cartório», «registro», «tribunal» etc. é vedada. O
    sistema ao menos acusa a palavra reservada no nome (aviso)."""
    assert "cartorio" in NORMAS.avisos_do_nome("Associação Cartório do Povo de Exemplo")


@pytest.mark.xfail(strict=True, reason="LACUNA art. 407, VII: denominação com palavra "
                   "reservada é registrada; o aviso de rg_normas não trava a lavratura")
def test_art_407_vii_denominacao_com_palavra_reservada_e_recusada(con):
    """Art. 407, VII: é vedado o registro de pessoa jurídica cuja denominação contenha
    «cartório», «tabelionato», «ofício»… A lavratura tem de ser recusada."""
    with pytest.raises((TIT.TituloError, RG.RgError)):
        _pj(con, "ASSOCIAÇÃO CARTÓRIO DO POVO DE EXEMPLO")


@pytest.mark.xfail(strict=True, reason="LACUNA art. 407, IV: estatuto sem visto de "
                   "advogado (OAB) é registrado; não há campo nem conferência")
def test_art_407_iv_estatuto_sem_visto_de_advogado_e_recusado(con):
    """Art. 407, IV: o contrato ou estatuto leva a participação de advogado, com a OAB
    (ressalvada a LC 123/2006, art. 9º, § 2º). Sem a OAB declarada, não se lavra."""
    with pytest.raises((TIT.TituloError, RG.RgError), match="(?i)OAB|advogad"):
        _pj(con, "ASSOCIAÇÃO DE EXEMPLO SEM ADVOGADO")


def test_art_407_v_averbacao_sem_registro_constitutivo_na_serventia_recusada(con):
    """Art. 407, V: é vedado registrar ato de pessoa jurídica cujos atos constitutivos
    não estejam registrados na própria serventia. Averbar num registro que não existe
    aqui é recusado."""
    with pytest.raises(RG.RgError, match="não encontrado"):
        RG.lancar_averbacao(con, 999999, teor="Ata de eleição de diretoria de exemplo",
                            sv=SV, agora=AGORA, data_extenso=EXTENSO)


@pytest.mark.xfail(strict=True, reason="LACUNA art. 407, IX: o Livro A é lavrado com a "
                   "sede só com a cidade (ou sem sede): a declaração não é conferida")
def test_art_407_ix_sede_so_com_a_cidade_e_recusada(con):
    """Art. 407, IX: a sede tem de ter endereço completo; não basta a comarca ou a
    cidade. O registro com sede «Cidade Exemplo/MA» tem de ser recusado."""
    with pytest.raises((TIT.TituloError, RG.RgError)):
        _pj(con, "ASSOCIAÇÃO DE EXEMPLO DA SEDE VAGA",
            declaracoes={"denominacao": "ASSOCIAÇÃO DE EXEMPLO DA SEDE VAGA",
                         "sede": "Cidade Exemplo/MA"})


def test_art_409_registros_numerados_em_sequencia_com_data_e_especie(con):
    """Art. 409: o registro recebe número de ordem sequencial, a data da apresentação e
    a espécie do ato constitutivo."""
    a = _pj(con, "ASSOCIAÇÃO PRIMEIRA DE EXEMPLO")
    b = _pj(con, "FUNDAÇÃO SEGUNDA DE EXEMPLO", forma_pj="FUNDACAO",
            natureza="Estatuto de fundação")
    ra, rb = RG.registro(con, a["registro_id"]), RG.registro(con, b["registro_id"])
    assert (ra["numero"], rb["numero"]) == (1, 2)
    assert ra["natureza"] and rb["natureza"]
    assert TIT.titulo_do_registro(con, a["registro_id"])["data_apresentacao"][:10] == HOJE


def test_art_410_iii_constituicao_sem_lista_de_presenca_nem_certidao_recusada(con):
    """Art. 410, III: a constituição de entidade sem fins econômicos traz a lista de
    presença (ou, por ordem da inspeção, a certidão de não apresentação). Sem nenhuma das
    duas, nada se lavra — e nenhum número de livro é gasto."""
    with pytest.raises(RG.RgError, match="410"):
        _pj(con, "ASSOCIAÇÃO DE EXEMPLO SEM LISTA",
            lista_presenca={"enquadramento": "ART410"})
    assert _quantos_registros(con) == 0


def test_art_412_iii_averbacao_de_eleicao_com_lista_sem_documento_recusada(con):
    """Art. 412, III: a averbação da eleição de diretoria traz a lista de presença. Marcar
    «apresentada» sem a folha nem o anexo não basta."""
    feito = _pj(con, "ASSOCIAÇÃO DE EXEMPLO DA ELEIÇÃO")
    with pytest.raises(RG.RgError, match="412"):
        RG.lancar_averbacao(con, feito["registro_id"],
                            teor="Ata de eleição e posse da diretoria de exemplo",
                            sv=SV, agora=AGORA, data_extenso=EXTENSO,
                            lista_presenca={"enquadramento": "ART412",
                                            "lista_presenca": "APRESENTADA"})


def test_art_413_iii_ato_fora_dos_tres_artigos_exige_justificativa(con):
    """Arts. 410, 412 e 413, III: quem enquadra o ato como «não se aplica» escreve por quê;
    sem a justificativa, a averbação não se lavra."""
    feito = _pj(con, "ASSOCIAÇÃO DE EXEMPLO DA REFORMA")
    with pytest.raises(RG.RgError, match="justificativa"):
        RG.lancar_averbacao(con, feito["registro_id"],
                            teor="Alteração do estatuto social de exemplo",
                            sv=SV, agora=AGORA, data_extenso=EXTENSO,
                            lista_presenca={"enquadramento": "NAO_SE_APLICA"})


@pytest.mark.xfail(strict=True, reason="LACUNA art. 415: fundação é registrada sem "
                   "anuência do Ministério Público; não há campo nem trava")
def test_art_415_fundacao_sem_anuencia_do_ministerio_publico_e_recusada(con):
    """Art. 415: o registro e as alterações de fundação exigem anuência do Ministério
    Público. O Livro A de uma fundação sem essa anuência não se lavra."""
    with pytest.raises((TIT.TituloError, RG.RgError), match="(?i)minist[ée]rio p[úu]blico"):
        _pj(con, "FUNDAÇÃO DE EXEMPLO SEM ANUÊNCIA", forma_pj="FUNDACAO",
            natureza="Estatuto de fundação")


@pytest.mark.xfail(strict=True, reason="LACUNA arts. 419 e 423: matrícula de periódico "
                   "(Livro B do RCPJ) é lavrada sem as declarações do art. 123 da LRP")
def test_art_419_423_matricula_de_periodico_sem_declaracoes_e_recusada(con):
    """Arts. 419 e 423: o pedido de matrícula traz as informações do art. 123 da LRP
    (título, sede da redação, oficinas, diretor, proprietário). Sem elas, não se lavra."""
    tid = _titulo_pronto(con, atribuicao=TIT.RCPJ, natureza="Matrícula de jornal de exemplo")
    with pytest.raises((TIT.TituloError, RG.RgError)):
        _registrar(con, tid, "PJ_B", declaracoes={})


def test_art_420_ii_breve_relato_exige_sede_objeto_e_diretoria(con):
    """Art. 420, II: a certidão em breve relato diz denominação, sede, objeto e sócios ou
    diretoria. A leitura que os sustenta não se grava pela metade."""
    feito = _pj(con, "ASSOCIAÇÃO DE EXEMPLO DO RELATO")
    with pytest.raises(RG.RgError, match="420"):
        RG.gravar_dados_da_pj(con, feito["registro_id"], sede=None, objeto="Objeto de exemplo",
                              capital=None, socios=None, diretoria=None, agora=AGORA,
                              usuario="teste")


def test_art_420_ii_dados_da_pessoa_juridica_so_no_livro_a(con):
    """Art. 420, II: o breve relato é da pessoa jurídica (Livro A). Gravar os dados dela
    num registro do RTD é recusado."""
    tid = _titulo_pronto(con)
    feito = _registrar(con, tid, "TD_B")
    with pytest.raises(RG.RgError, match="Livro A"):
        RG.gravar_dados_da_pj(con, feito["registro_id"], sede=SEDE_COMPLETA,
                              objeto="Objeto de exemplo", capital="1000", socios=None,
                              diretoria="MARIA EXEMPLO DA SILVA", agora=AGORA,
                              usuario="teste")


# ====================================================================== RTD


def _processo_fiduciario(con, ano: int = 2026) -> dict:
    tid = _receber(con, natureza="Requerimento de consolidação fiduciária")["titulo_id"]
    return FID.autuar(con, titulo_id=tid, credor_nome="BANCO DE EXEMPLO S.A.",
                      devedor_nome="MARIA EXEMPLO DA SILVA",
                      bem_descricao="Motocicleta de exemplo", ano=ano, agora=AGORA,
                      usuario="teste")


def test_art_956_i_procedimento_fiduciario_autuado_com_numeracao_propria(con):
    """Art. 956, I: o requerimento do credor fiduciário é autuado com numeração própria —
    e um título não abre dois processos."""
    a = _processo_fiduciario(con)
    b = _processo_fiduciario(con)
    assert (a["rotulo"], b["rotulo"]) == ("1/2026", "2/2026")
    titulo = FID.um(con, a["id"])["titulo_id"]
    with pytest.raises(FID.FiduciariaError, match="já tem processo"):
        FID.autuar(con, titulo_id=titulo, credor_nome="BANCO DE EXEMPLO S.A.",
                   devedor_nome="MARIA EXEMPLO DA SILVA", bem_descricao="Moto",
                   ano=2026, agora=AGORA)


def test_art_956_i_qualificacao_positiva_sem_requisitos_recusada(con):
    """Art. 956, I: o oficial faz a qualificação registral do pedido. Positiva sem os
    requisitos obrigatórios do requerimento não passa."""
    pid = _processo_fiduciario(con)["id"]
    with pytest.raises(FID.FiduciariaError, match="Faltam itens"):
        FID.qualificar(con, pid, resultado="POSITIVA", itens=["competencia"],
                       dia=HOJE, agora=AGORA)


def test_art_956_iii_busca_e_apreensao_antes_do_prazo_do_devedor_recusada(con):
    """Art. 956, III: o oficial controla rigorosamente o transcurso dos prazos. A busca
    e apreensão não se requer antes de vencer o prazo do devedor."""
    pid = _processo_fiduciario(con)["id"]
    tudo = [r["chave"] for r in FID.REQUISITOS if r["obrigatorio"]]
    FID.qualificar(con, pid, resultado="POSITIVA", itens=tudo, dia="2026-10-05", agora=AGORA)
    FID.notificar(con, pid, forma="PESSOAL", dia="2026-10-05", agora=AGORA)
    FID.ciencia(con, pid, dia="2026-10-06", agora=AGORA)
    with pytest.raises(FID.FiduciariaError, match="397-AG"):
        FID.requerer_busca(con, pid, dia="2026-10-07", valor="1000,00", tem_planilha=True,
                           hoje="2026-10-07", agora=AGORA)


def test_art_957_par2_ato_do_rcpj_nao_se_lanca_no_rtd(con):
    """Art. 957, § 2º: os atos do RCPJ não podem ser lançados no RTD, ainda que os ofícios
    sejam acumulados. Título do RTD não entra nem se registra no Livro A do RCPJ."""
    with pytest.raises(TIT.TituloError, match="não é do"):
        _receber(con, serie="PJ_A")
    tid = _titulo_pronto(con)
    with pytest.raises(TIT.TituloError, match="não é do"):
        _registrar(con, tid, "PJ_A")


@pytest.mark.xfail(strict=True, reason="LACUNA art. 958, §§ 4º e 5º: título apresentado "
                   "depois dos 20 dias da assinatura entra sem nenhum aviso de que só tem "
                   "efeito contra terceiros desde a apresentação")
def test_art_958_par4_apresentacao_depois_dos_vinte_dias_e_sinalizada(con):
    """Art. 958, §§ 4º e 5º: o título se apresenta em 20 dias da assinatura; depois disso
    ainda se registra, mas o efeito contra terceiros conta da apresentação. O sistema tem
    a data da assinatura e tem de sinalizar o atraso."""
    feito = _receber(con, data_assinatura="2026-09-01", data_apresentacao=HOJE)
    titulo = TIT.um(con, feito["titulo_id"])
    sinal = " ".join(str(v) for v in list(feito.values()) + list(dict(titulo).values()))
    assert "958" in sinal


def test_art_962_doi_do_rtd_nao_se_grava_em_registro_de_outra_atribuicao(con):
    """Art. 962: a DOI é a do registro do RTD que envolve imóvel por instrumento
    particular. Marcar DOI num registro do RCPJ é recusado."""
    feito = _pj(con, "ASSOCIAÇÃO DE EXEMPLO DA DOI")
    with pytest.raises(RDOI.DoiDoRegistroError, match="RTD"):
        RDOI.gravar(con, feito["registro_id"], operacao="11", matricula="123",
                    valor="1000,00", agora=AGORA)


def test_art_963_livros_do_rtd_existem_com_trezentas_folhas(con):
    """Art. 963 e § 1º: o RTD usa Livro A (Protocolo), B (Registro) e C (Inscrição), de
    trezentas folhas; o D (indicador) pode ser eletrônico (§ 5º)."""
    for serie in ("TD_PROTOCOLO", "TD_B", "TD_C"):
        livro = LN.serie(serie)
        assert livro.atribuicao == TIT.RTD
        assert livro.folhas == 300, serie
    feito = _receber(con)
    livro = banco(con).um("SELECT serie FROM nu_livros WHERE id=%s", (feito["livro_id"],))
    assert livro["serie"] == "TD_PROTOCOLO"


def test_art_966_i_numero_de_ordem_imediatamente_subsequente(con):
    """Art. 966, I, e art. 973: cada título recebe número próprio, o imediatamente
    seguinte, ainda que da mesma pessoa."""
    numeros = [_receber(con)["numero_ordem"] for _ in range(3)]
    assert numeros == [1, 2, 3]


def test_art_966_iii_especie_de_lancamento_fora_das_tres_e_recusada(con):
    """Art. 966, III: a espécie de lançamento é registro integral, por extrato ou
    averbação. Outra palavra não entra no Protocolo."""
    with pytest.raises(TIT.TituloError, match="espécie de lançamento"):
        _receber(con, especie_lancamento="PRENOTACAO")


@pytest.mark.xfail(strict=True, reason="LACUNA art. 966, II a IV: título registrado sem "
                   "natureza, sem espécie de lançamento e sem apresentante no Protocolo")
def test_art_966_registro_sem_natureza_especie_e_apresentante_e_recusado(con):
    """Art. 966, II a IV: o Protocolo leva obrigatoriamente a natureza, a espécie de
    lançamento e o nome do apresentante. O título pode entrar só com a data (LRP art. 12),
    mas não pode ser registrado com esses campos vazios."""
    tid = TIT.receber(con, atribuicao=TIT.RTD, sv=SV, agora=AGORA, data_extenso=EXTENSO,
                      data_apresentacao=HOJE)["titulo_id"]
    _positiva(con, tid)
    with pytest.raises(TIT.TituloError):
        _registrar(con, tid, "TD_B")


def test_art_966_par1_anotacao_no_titulo_traz_numero_data_e_especie(con):
    """Art. 966, §§ 1º e 2º: reproduz-se no título o número de ordem, a data e a espécie
    de lançamento."""
    feito = _receber(con, especie_lancamento="EXTRATO")
    texto = RGL.anotacao_no_titulo(TIT.um(con, feito["titulo_id"]))
    assert "20/10/2026" in texto
    assert f"n. {feito['numero_ordem']}" in texto
    assert "extrato" in texto


def test_art_968_protocolo_anota_o_numero_do_registro(con):
    """Art. 968: concluído o lançamento, anota-se no Protocolo o número de ordem do
    registro."""
    tid = _titulo_pronto(con)
    feito = _registrar(con, tid, "TD_B")
    linha = next(t for t in RGL.linhas_do_protocolo(con, TIT.RTD) if t["id"] == tid)
    assert f"Registro n. {feito['numero_ordem']}" in linha["lancamento"]


def test_art_969_numeracao_do_protocolo_e_continua_entre_os_dias(con):
    """Art. 969 (e 966, I): o apontamento é contínuo e sequencial. O livro do Protocolo se
    encerra todo dia, mas o número do dia seguinte continua o do anterior."""
    a = _receber(con, data_apresentacao="2026-10-19")
    b = _receber(con, data_apresentacao="2026-10-20")
    assert b["numero_ordem"] == a["numero_ordem"] + 1


def test_art_970_termo_diario_relaciona_os_pendentes_com_o_motivo(con):
    """Art. 970: o termo de encerramento diário relaciona, pelo número, os títulos que
    ficaram pendentes, com o motivo do adiamento."""
    pendente = _receber(con)
    exigencia = _receber(con)
    TIT.qualificar(con, exigencia["titulo_id"], resultado=TIT.NEGATIVA, agora=AGORA,
                   exigencias="Apresentar o reconhecimento de firma do locador.")
    frase = RGL.frase_dos_pendentes(con, "TD_PROTOCOLO", HOJE)
    assert f"n. {pendente['numero_ordem']} (" in frase
    assert f"n. {exigencia['numero_ordem']} (com exigência" in frase


def test_art_971_sobrestado_nao_se_registra_e_o_seguinte_anda(con):
    """Art. 971 e parágrafo único: suspenso o lançamento por dúvida ou ordem judicial, os
    títulos seguintes se lançam, preservados a data e o número do que ficou."""
    primeiro = _titulo_pronto(con)
    segundo = _titulo_pronto(con)
    TIT.sobrestar(con, primeiro, tipo="DUVIDA", motivo="Dúvida suscitada ao juízo de exemplo",
                  agora=AGORA)
    with pytest.raises(TIT.TituloError, match="sobrestado"):
        _registrar(con, primeiro, "TD_B")
    _registrar(con, segundo, "TD_B")
    t = TIT.um(con, primeiro)
    assert (t["numero"], t["data_apresentacao"][:10]) == (1, HOJE)


@pytest.mark.xfail(strict=True, reason="LACUNA art. 971: o título de número maior é "
                   "registrado antes do anterior, sem suspensão, e nada avisa")
def test_art_971_registro_fora_da_ordem_de_prioridade_e_recusado(con):
    """Art. 971 (e 974): os registros se lançam em sequência, respeitada a prioridade do
    Protocolo. O título 2 não se registra antes do 1 quando o 1 não está suspenso."""
    _titulo_pronto(con)
    segundo = _titulo_pronto(con)
    with pytest.raises(TIT.TituloError):
        _registrar(con, segundo, "TD_B")


@pytest.mark.xfail(strict=True, reason="LACUNA art. 974, § 1º: título entra sem a data "
                   "prevista de entrega, e o recibo sai sem ela")
def test_art_974_par1_recibo_sem_data_prevista_de_entrega(con):
    """Art. 974, § 1º: o recibo traz a data da apresentação, o número de ordem e a data
    prevista para a entrega. O título não pode ficar sem a previsão."""
    feito = TIT.receber(con, atribuicao=TIT.RTD, sv=SV, agora=AGORA, data_extenso=EXTENSO,
                        data_apresentacao=HOJE, apresentante="MARIA EXEMPLO DA SILVA",
                        natureza="Contrato de exemplo", especie_lancamento="INTEGRAL")
    assert TIT.um(con, feito["titulo_id"])["previsao_entrega"]


def test_art_975_negativa_sem_nota_devolutiva_fundamentada_recusada(con):
    """Art. 975: a recusa vai em nota devolutiva que indique, de modo claro, o vício.
    Qualificação negativa sem exigência escrita não passa."""
    tid = _receber(con)["titulo_id"]
    with pytest.raises(TIT.TituloError, match="exigência"):
        TIT.qualificar(con, tid, resultado=TIT.NEGATIVA, agora=AGORA, exigencias="falta")


def test_art_975_par1_a_3_suspeita_de_falsificacao_sobresta_e_remessa_ao_juizo_cancela(con):
    """Art. 975, §§ 1º a 3º: com suspeita de falsificação, sobresta-se depois de
    protocolar; não se qualifica nem registra sobrestado; o fim pede motivo escrito; e a
    remessa ao juízo encerra o título sem registro."""
    tid = _receber(con)["titulo_id"]
    TIT.sobrestar(con, tid, tipo="SUSPEITA_FALSIFICACAO",
                  motivo="Assinatura divergente do documento de exemplo", agora=AGORA)
    with pytest.raises(TIT.TituloError, match="sobrestado"):
        _positiva(con, tid)
    with pytest.raises(TIT.TituloError, match="dez letras"):
        TIT.retomar(con, tid, forma="REMETIDO_AO_JUIZO", motivo="ok", agora=AGORA)
    TIT.retomar(con, tid, forma="REMETIDO_AO_JUIZO",
                motivo="Falsificação evidente, remetido ao juízo de exemplo", agora=AGORA)
    assert TIT.um(con, tid)["situacao"] == TIT.CANCELADO


def test_art_980_par2_registro_fora_do_domicilio_das_partes_gera_aviso(con):
    """Art. 980, § 2º (e 958, § 4º): o registro, para os efeitos da LRP, faz-se no
    domicílio das partes. Partes todas domiciliadas fora desta circunscrição acendem o
    aviso de competência; domiciliadas aqui, não."""
    fora = [{"nome": "MARIA EXEMPLO DA SILVA", "papel": "Locador",
             "domicilio_cidade": "Outra Cidade de Exemplo", "domicilio_uf": "PI"},
            {"nome": "JOSÉ EXEMPLO DE SOUZA", "papel": "Locatário",
             "domicilio_cidade": "Outra Cidade de Exemplo", "domicilio_uf": "PI"}]
    assert "130" in RGL.aviso_do_domicilio(fora, cidade="Cidade Exemplo", uf="MA")
    aqui = [{**p, "domicilio_cidade": "Cidade Exemplo", "domicilio_uf": "MA"} for p in fora]
    assert RGL.aviso_do_domicilio(aqui, cidade="Cidade Exemplo", uf="MA") == ""


@pytest.mark.xfail(strict=True, reason="LACUNA art. 981: registro por extrato no Livro C "
                   "é lavrado sem nenhum dos elementos essenciais declarados")
def test_art_981_extrato_no_livro_c_sem_elementos_essenciais_e_recusado(con):
    """Art. 981: o registro resumido no Livro C indica natureza, valor, prazo, lugar,
    partes, apresentante, datas e imposto. Sem as declarações, não se lavra."""
    tid = _titulo_pronto(con, especie_lancamento="EXTRATO")
    with pytest.raises((TIT.TituloError, RG.RgError)):
        _registrar(con, tid, "TD_C", declaracoes={})


def test_art_983_994_registro_cancelado_nao_recebe_averbacao(con):
    """Arts. 983 e 994: averba-se à margem do registro o que o modifica; cancelado o
    registro, não há o que modificar. Averbar depois do cancelamento é recusado."""
    feito = _registrar(con, _titulo_pronto(con), "TD_B")
    RG.lancar_cancelamento(con, feito["registro_id"],
                           motivo="Quitação do credor apresentada com firma reconhecida",
                           sv=SV, agora=AGORA, data_extenso=EXTENSO)
    with pytest.raises(RG.RgError, match="ativo"):
        RG.lancar_averbacao(con, feito["registro_id"], teor="Aditivo de prazo de exemplo",
                            sv=SV, agora=AGORA, data_extenso=EXTENSO)


def test_art_994_cancelamento_sem_causa_escrita_recusado(con):
    """Art. 994, § 1º: o oficial certifica o cancelamento e a sua causa, mencionando o
    documento que o autorizou. Cancelamento sem causa escrita não se lavra."""
    feito = _registrar(con, _titulo_pronto(con), "TD_B")
    with pytest.raises(RG.RgError, match="motivo"):
        RG.lancar_cancelamento(con, feito["registro_id"], motivo="quitado", sv=SV,
                               agora=AGORA, data_extenso=EXTENSO)
    assert RG.registro(con, feito["registro_id"])["situacao"] == "ATIVO"


# ------------------------------------------------------------ a notificação

APRESENTADO = "2026-10-05"           # segunda-feira


def _notificacao(con, *, registrar: bool = False) -> int:
    tid = _titulo_pronto(con, natureza="Notificação extrajudicial",
                         data_apresentacao=APRESENTADO)
    if registrar:
        _registrar(con, tid, "TD_B")
    return N.abrir(con, titulo_id=tid, destinatario_nome="MARIA EXEMPLO DA SILVA",
                   endereco="Rua de Exemplo, 100, Centro", agora=AGORA, usuario="teste")


def _ida(con, nid, dia, hora, resultado="NAO_LOCALIZADO", **kw):
    return N.registrar_ida(con, nid, data=dia, hora=hora, resultado=resultado,
                           agora=AGORA, usuario="teste", **kw)


@pytest.mark.parametrize("dia,hora,motivo", [
    ("2026-10-06", "21:30", "6h"),          # terça, depois das 20h
    ("2026-10-06", "05:45", "6h"),          # terça, antes das 6h
    ("2026-10-11", "10:00", "domingo"),     # domingo
    ("2026-10-12", "10:00", "feriado"),     # feriado nacional
])
def test_art_986_par4_diligencia_fora_do_horario_domingo_ou_feriado_recusada(con, dia, hora, motivo):
    """Art. 986, § 4º: a diligência se faz entre 6h e 20h, exceto domingos e feriados."""
    nid = _notificacao(con)
    with pytest.raises(N.NotificacaoError, match=motivo):
        _ida(con, nid, dia, hora)


def test_art_987_primeira_diligencia_fora_dos_dez_dias_gera_alerta(con):
    """Art. 987, caput: a primeira diligência em até 10 dias da apresentação. Passado o
    prazo sem ida, a notificação acusa o atraso."""
    nid = _notificacao(con)
    n = N.notificacao(con, nid)
    assert n["prazo_primeira"] == "2026-10-15"
    alertas = N.alertas({**dict(n), "primeira_ida": None}, hoje="2026-10-16")
    assert any("987" in a for a in alertas)


def test_art_987_par1_resultado_nao_averbado_em_trinta_dias_gera_alerta(con):
    """Art. 987, § 1º: decorridos 30 dias, averba-se o resultado, positivo ou negativo.
    O resultado sem averbação depois disso aparece como atraso."""
    nid = _notificacao(con)
    _ida(con, nid, "2026-10-06", "09:00", resultado="ENTREGUE")
    n = dict(N.notificacao(con, nid))
    alertas = N.alertas({**n, "primeira_ida": "2026-10-06"}, hoje="2026-11-10")
    assert any("§ 1º" in a for a in alertas)


def test_art_987_par2_negativa_com_menos_de_tres_idas_alternadas_recusada(con):
    """Art. 987, § 2º: o resultado negativo só se certifica depois de no mínimo três
    diligências, em dias e horários alternados."""
    nid = _notificacao(con)
    _ida(con, nid, "2026-10-06", "09:00")
    _ida(con, nid, "2026-10-07", "09:30")
    with pytest.raises(N.NotificacaoError, match="987"):
        N.certificar_negativa(con, nid, agora=AGORA)
    _ida(con, nid, "2026-10-08", "14:00")
    with pytest.raises(N.NotificacaoError, match="horários alternados"):
        N.certificar_negativa(con, nid, agora=AGORA)


def test_art_987_par3_quarta_diligencia_so_a_pedido_do_apresentante(con):
    """Art. 987, § 3º: depois de três diligências sem êxito, outra só a requerimento do
    apresentante, e cobrada à parte."""
    nid = _notificacao(con)
    for dia, hora in (("2026-10-06", "09:00"), ("2026-10-07", "14:00"),
                      ("2026-10-08", "19:00")):
        _ida(con, nid, dia, hora)
    with pytest.raises(N.NotificacaoError, match="pedido"):
        _ida(con, nid, "2026-10-09", "10:00")
    extra = _ida(con, nid, "2026-10-09", "10:00", a_pedido=True)
    assert extra["diligencia_id"] is not None


def test_art_988_par2_certidao_de_notificacao_antes_do_registro_recusada(con):
    """Art. 988, § 2º: não se fornece certidão de notificação antes da efetivação do
    registro correspondente."""
    nid = _notificacao(con, registrar=False)
    _ida(con, nid, "2026-10-06", "09:00", resultado="ENTREGUE")
    with pytest.raises(N.NotificacaoError, match="988"):
        N.emitir_certidao(con, nid, agora=AGORA, sv=SV, data_extenso=EXTENSO)


def test_art_992_entrega_a_procurador_exige_os_poderes_especificos(con):
    """Art. 992: a via entregue a procurador vale como notificação só se ele tem poderes
    específicos para receber notificações; quem registra diz de onde vêm os poderes."""
    nid = _notificacao(con)
    with pytest.raises(N.NotificacaoError, match="992"):
        _ida(con, nid, "2026-10-06", "09:00", resultado="ENTREGUE_PROCURADOR")
    assert N.notificacao(con, nid)["situacao"] == "EM_DILIGENCIA"


def test_art_993_cada_diligencia_fica_registrada_com_dia_hora_e_quem_fez(con):
    """Art. 993: sistema de controle que comprove, com rastreabilidade, a entrega das
    notificações. Cada ida guarda dia, hora, resultado e quem a fez; data futura não
    entra."""
    nid = _notificacao(con)
    with pytest.raises(N.NotificacaoError, match="futura"):
        _ida(con, nid, "2026-10-22", "09:00")
    _ida(con, nid, "2026-10-06", "09:00", resultado="ENTREGUE")
    ida = dict(N.idas(con, nid)[0])
    assert (ida["data"][:10], ida["hora"], ida["resultado"], ida["feita_por"]) == (
        "2026-10-06", "09:00", "ENTREGUE", "teste")
