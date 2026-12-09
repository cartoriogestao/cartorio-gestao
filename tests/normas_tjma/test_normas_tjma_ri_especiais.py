"""CÓDIGO DE NORMAS DO TJMA (Provimento COGEX 28/2026), ARTS. 610 A 773 × O SISTEMA.

Registro de Imóveis, segunda metade: georreferenciamento, estrangeiro, incorporação e
condomínio, adjudicação compulsória, alienação fiduciária, usucapião extrajudicial e cédulas.

Cada teste TENTA DESCUMPRIR uma regra pela camada de serviço e confere que o sistema recusa,
avisa ou corrige. Onde o sistema não coíbe, o teste está marcado
`xfail(strict=True, reason="LACUNA art. N: ...")` e afirma o comportamento CORRETO: falha hoje
e passa no dia em que a trava existir.

Regras de emolumento decididas pelo titular, usadas só como referência (não se contestam aqui):
a base só se divide entre garantias da mesma espécie; a tabela rural só se a cédula se declara
rural; o teto de 0,3% do crédito rural não se aplica no MA.

Dados fictícios: Maria Exemplo da Silva, Cidade Exemplo, Banco Exemplo.
"""
from __future__ import annotations

from datetime import date

import pytest

import emolumentos as EMOL
import livros_obrigatorios as LIVROS
import ra_registro as RA
import retificacao as RT
import ri_cnib as CNIB
import ri_onus as ONUS
import ri_intimacao_fiduciaria as INT
import ri_prenotacao_prazo as PRAZO
import rt_tjma as NORMA_RT
import us_tjma as US_TJMA
import usucapiao as US
from banco_de_teste import conexao_de_teste
from bd_nativo import banco
from ri_web import clausula_html_prenotacoes_abertas, prenotacoes_abertas_da_matricula

AGORA = "2026-11-24T10:00:00"
HOJE = date(2026, 11, 24)
HOJE_ISO = "2026-11-24"
COMUM = {"agora": AGORA, "usuario": "mario"}
SV = {"ri_cidade": "Cidade Exemplo", "ri_uf": "MA",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Oficial de Registro"}
FUNDAMENTO = "Cumpridos todos os requisitos do rito, conforme os autos."
TEOR = "DECISÃO. Reconheço o pedido nos termos do fundamento."


@pytest.fixture()
def db(cg_casa):
    return cg_casa["db"]


# ============================================================ ajudantes de montagem


def _matricula(con, numero="7001") -> int:
    return int(banco(con).escrever(
        """INSERT INTO ri_matriculas (numero, livro, livro_norm, situacao, tipo_ficha, origem, criado_em,
               logradouro, numero_predial, bairro, cidade, uf, cep)
           VALUES (%s,'2','2','ATIVA','ESTRUTURADA','MANUAL',%s,'Rua das Flores','120','Centro',
                   'Cidade Exemplo','MA','65000-000') RETURNING id""", (numero, AGORA))[0]["id"])


def _ato(con, mid, *, tipo="R", numero=2, natureza="Alienação Fiduciária", teor=None) -> int:
    return int(banco(con).escrever(
        """INSERT INTO ri_atos (matricula_id, tipo, numero, data_ato, natureza_titulo, teor, hash_ato, lavrado_em)
           VALUES (%s,%s,%s,'2024-03-10',%s,%s,'h',%s) RETURNING id""",
        (mid, tipo, numero, natureza, teor or f"{tipo}-{numero} {natureza.upper()}", AGORA))[0]["id"])


# ============================================================ GEORREFERENCIAMENTO (610 a 620)


def _retificacao_geo(con, *, numero="G-1/2026", matricula=None, **extras) -> tuple[int, int]:
    mid = matricula or _matricula(con, numero="7101")
    pid = RT.autuar(con, numero=numero, especie=NORMA_RT.GEORREFERENCIADA,
                    fundamento=NORMA_RT.A_REQUERIMENTO, matricula_id=mid, rural=True,
                    agora=AGORA, requerente_nome="Maria Exemplo da Silva", usuario="mario", **extras)
    return pid, mid


def _atender_tudo_rt(con, pid):
    for item in RT.conferencia(con, pid):
        RT.marcar_item(con, pid, item["item"], situacao="ATENDIDO", agora=AGORA, usuario="mario")


def test_art_612_613_georreferenciamento_nao_se_julga_sem_os_documentos_do_incra(db):
    """Art. 612, I a III, e 613: o requerimento de georreferenciamento vem com planta e memorial
    certificados pelo INCRA, ART/RRT quitada e declarações dos confinantes; o memorial é o do INCRA,
    sem alteração. O sistema põe esses itens na conferência e recusa julgar procedente sem eles."""
    with db.transaction() as con:
        pid, _ = _retificacao_geo(con)
        artigos = {x["artigo"] for x in RT.conferencia(con, pid)}
    assert {"art. 612, I", "art. 612, II", "art. 612, III", "art. 613"} <= artigos
    with db.transaction() as con, pytest.raises(RT.RetificacaoError, match="pendentes"):
        RT.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, agora=AGORA, hoje=HOJE_ISO)


@pytest.mark.xfail(strict=True, reason="LACUNA art. 612, I: a retificação georreferenciada se julga "
                                       "procedente sem o número da certificação do INCRA gravado")
def test_art_612_I_sem_o_numero_da_certificacao_do_incra_nao_se_julga_procedente(db):
    """Art. 612, I, e 620: a planta e o memorial vêm certificados pelo INCRA, «com o número da
    certificação expedida», e a matrícula nova o traz. Sem o número, não há o que averbar."""
    with db.transaction() as con:
        pid, _ = _retificacao_geo(con)          # sem certificacao_incra
        _atender_tudo_rt(con, pid)
    with db.transaction() as con, pytest.raises(RT.RetificacaoError):
        RT.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, agora=AGORA, hoje=HOJE_ISO)


def test_art_617_credor_real_da_matricula_tem_de_ser_notificado(db):
    """Art. 617: havendo ônus ou direito real na matrícula (servidão, hipoteca, usufruto), os
    credores reais serão notificados do processo de retificação, desmembramento ou unificação."""
    with db.transaction() as con:
        mid = _matricula(con, numero="7102")
        _ato(con, mid, numero=3, natureza="Hipoteca")
        pid, _ = _retificacao_geo(con, matricula=mid, certificacao_incra="CERT-0001-EXEMPLO")
        _atender_tudo_rt(con, pid)
    with db.transaction() as con, pytest.raises(RT.RetificacaoError):
        RT.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, agora=AGORA, hoje=HOJE_ISO)


def _georref_decidido(db, numero="G-3/2026", matricula_numero="7103"):
    with db.transaction() as con:
        mid = _matricula(con, numero=matricula_numero)
        pid, _ = _retificacao_geo(con, numero=numero, matricula=mid, certificacao_incra="CERT-0002-EXEMPLO")
        _atender_tudo_rt(con, pid)
        RT.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, agora=AGORA, hoje=HOJE_ISO)
        ato = _ato(con, mid, tipo="AV", numero=5, natureza="Averbação de Retificação de Área")
    return pid, mid, ato


@pytest.mark.xfail(strict=True, reason="LACUNA art. 620: a averbação do georreferenciamento se amarra ao "
                                       "processo sem matrícula nova aberta (e a anterior não se encerra)")
def test_art_620_averbado_o_georreferenciamento_abre_se_matricula_nova(db):
    """Art. 620 e § 1º: averbada a retificação e a certificação, em ato contínuo se abre matrícula
    nova (com o número da certificação) e se encerra a anterior, transportando os ônus."""
    pid, _, ato = _georref_decidido(db)
    with db.transaction() as con, pytest.raises(RT.RetificacaoError):
        RT.registrar_averbacao(con, pid, ato_id=ato, agora=AGORA, usuario="mario")


def test_art_620_par2_o_prazo_do_sigef_e_da_serventia_e_nao_se_cumpre_sem_protocolo(db):
    """Art. 620, § 2º: averbada a poligonal certificada, a serventia tem 30 dias para requerer o
    registro no SIGEF. O sistema só conta depois da averbação, lista o pendente e exige o protocolo."""
    pid, mid, ato = _georref_decidido(db, numero="G-4/2026", matricula_numero="7104")
    with db.transaction() as con, pytest.raises(RT.RetificacaoError, match="ainda não foi averbado"):
        RT.registrar_sigef(con, pid, protocolo="SIGEF-1", quando=HOJE_ISO, agora=AGORA)
    with db.transaction() as con:
        RT.registrar_averbacao(con, pid, ato_id=ato, matricula_nova_id=mid, agora=AGORA, usuario="mario")
    assert NORMA_RT.prazo("SIGEF")["dias"] == 30 and not NORMA_RT.prazo("SIGEF")["uteis"]
    with db.connect() as con:
        assert [p["id"] for p in RT.sigef_a_vencer(con)] == [pid]
        passos = RT.proximos_passos(con, pid, hoje=HOJE_ISO)
    assert passos[0]["artigo"] == "art. 620, § 2º" and passos[0]["urgente"]
    with db.transaction() as con, pytest.raises(RT.RetificacaoError, match="protocolo"):
        RT.registrar_sigef(con, pid, protocolo="", quando=HOJE_ISO, agora=AGORA)
    with db.transaction() as con:
        RT.registrar_sigef(con, pid, protocolo="SIGEF-2026-EXEMPLO", quando=HOJE_ISO, agora=AGORA)
        assert RT.sigef_a_vencer(con) == []


# ============================================================ ESTRANGEIRO (621 a 629)


@pytest.mark.xfail(strict=True, reason="LACUNA art. 627: não há Livro de Registro de Aquisição de Imóveis "
                                       "Rurais por Estrangeiros (o próprio catálogo diz FALTA)")
def test_art_627_livro_de_aquisicao_de_imovel_rural_por_estrangeiro(db):
    """Art. 627 (e 621, 624, 629): os contratos de aquisição e arrendamento de imóvel rural por
    estrangeiro se inscrevem no Livro de Registro de Aquisição de Imóveis Rurais por Estrangeiros,
    base dos relatórios trimestrais à Corregedoria e ao INCRA."""
    livro = next(x for x in LIVROS.LIVROS if x["chave"] == "RI_ESTRANGEIROS")
    assert livro["situacao"] != LIVROS.FALTA


# ============================================================ INCORPORAÇÃO (630 a 702)


def test_art_643_incorporacao_se_recusa_com_penhora_averbada(db):
    """Art. 643: será recusado o registro da incorporação quando houver ônus impeditivo da
    construção ou da alienação, inclusive penhora. A hipoteca não está entre eles; a penhora
    cancelada não conta."""
    with db.transaction() as con:
        mid = _matricula(con, numero="7151")
        _ato(con, mid, tipo="R", numero=1, natureza="Compra e Venda")
        _ato(con, mid, tipo="R", numero=2, natureza="Hipoteca", teor="R-2 HIPOTECA. Banco Exemplo S.A.")
        pen = _ato(con, mid, tipo="AV", numero=3, natureza="Penhora",
                   teor="AV-3 PENHORA. Execução movida por Maria Exemplo da Silva.")
    with db.connect() as con:
        r = ONUS.conferir_onus_impeditivo(con, mid, "Incorporações de Condomínio")
        bens = ONUS.conferir_onus_impeditivo(con, mid, "Incorporação de Bens")
    assert r is not None and r["barra"] is True and "643" in r["mensagem"]
    assert bens is None, "a incorporação de bens (capital social) não é a incorporação imobiliária"
    with db.transaction() as con:
        banco(con).escrever("UPDATE ri_atos SET cancelado = 1 WHERE id = %s", (pen,))
    with db.connect() as con:
        assert ONUS.conferir_onus_impeditivo(con, mid, "Incorporações de Condomínio") is None


# ============================================================ ADJUDICAÇÃO COMPULSÓRIA (703 a 715)


def _com_indisponibilidade(con, numero) -> int:
    mid = _matricula(con, numero=numero)
    _ato(con, mid, tipo="R", numero=1, natureza="Compra e Venda")
    _ato(con, mid, tipo="AV", numero=2, natureza="Averbação de Indisponibilidade de Bens",
         teor="AV-2 INDISPONIBILIDADE DE BENS. Ordem da CNIB, protocolo exemplo.")
    return mid


def test_art_710_adjudicacao_compulsoria_com_indisponibilidade_de_pe_nao_se_registra(db):
    """Art. 710: a indisponibilidade não impede o processamento da adjudicação compulsória, mas o
    pedido será indeferido se ela não for cancelada até a decisão — o registro não se lavra."""
    with db.transaction() as con:
        mid = _com_indisponibilidade(con, "7201")
    with db.connect() as con:
        r = CNIB.conferir_indisponibilidade_averbada(con, mid, "Adjudicação Compulsória Extrajudicial")
    assert r is not None and r["barra"] is True
    with db.connect() as con:
        judicial = CNIB.conferir_indisponibilidade_averbada(con, mid, "Carta de Adjudicação")
    assert judicial and judicial["barra"] is False, "a adjudicação judicial só leva aviso (decisão de 03/11)"


ADJ = "Adjudicação Compulsória Extrajudicial"


@pytest.mark.parametrize("numero, tipo, natureza, teor", [
    ("7211", "AV", "Averbação de Cláusulas de Inalienabilidade",
     "AV-2 INALIENABILIDADE. Cláusula vitalícia de inalienabilidade."),
    ("7212", "R", "Bem de Família", "R-2 BEM DE FAMÍLIA. Instituído pelos proprietários."),
    ("7213", "R", "Hipoteca", "R-2 HIPOTECA. Em favor do Banco Exemplo S.A., no âmbito do Sistema "
                              "Financeiro da Habitação (SFH)."),
    ("7214", "AV", "Penhora", "AV-2 PENHORA. Execução fiscal movida pela Fazenda Nacional."),
])
def test_art_713_onus_que_impedem_a_adjudicacao_compulsoria(db, numero, tipo, natureza, teor):
    """Art. 713: impedem a ata notarial de adjudicação compulsória (e, sem ela, o registro) a
    cláusula de inalienabilidade, o bem de família voluntário, a hipoteca do SFH e a penhora da
    Fazenda Nacional."""
    with db.transaction() as con:
        mid = _matricula(con, numero=numero)
        _ato(con, mid, tipo="R", numero=1, natureza="Compra e Venda")
        _ato(con, mid, tipo=tipo, numero=2, natureza=natureza, teor=teor)
    with db.connect() as con:
        r = ONUS.conferir_onus_impeditivo(con, mid, ADJ)
        pela_ata = ONUS.conferir_onus_impeditivo(
            con, mid, "Adjudicação", "R-3 ADJUDICAÇÃO. Por força da ata notarial de adjudicação "
                                     "compulsória lavrada em 01/12/2026 no Tabelionato Exemplo.")
        judicial = ONUS.conferir_onus_impeditivo(con, mid, "Carta de Adjudicação")
    assert r is not None and r["barra"] is True and "713" in r["mensagem"]
    assert pela_ata is not None and pela_ata["barra"] is True
    assert judicial is None, "o art. 713 é da adjudicação compulsória extrajudicial"


def test_art_712_onus_que_nao_impedem_a_adjudicacao_compulsoria(db):
    """Art. 712: hipoteca fora do SFH, penhora que não é da Fazenda Nacional, usufruto e servidão
    não impedem a adjudicação compulsória — o sistema só pede para conferir."""
    with db.transaction() as con:
        mid = _matricula(con, numero="7215")
        _ato(con, mid, tipo="R", numero=1, natureza="Compra e Venda")
        _ato(con, mid, tipo="R", numero=2, natureza="Hipoteca",
             teor="R-2 HIPOTECA. Em favor do Banco Exemplo S.A., cédula de crédito bancário.")
        _ato(con, mid, tipo="AV", numero=3, natureza="Penhora",
             teor="AV-3 PENHORA. Execução movida por Maria Exemplo da Silva.")
        _ato(con, mid, tipo="R", numero=4, natureza="Usufruto")
    with db.connect() as con:
        r = ONUS.conferir_onus_impeditivo(con, mid, ADJ)
    assert r is not None and r["barra"] is False


# ============================================================ ALIENAÇÃO FIDUCIÁRIA (716 a 728-A)

TODOS = [r["chave"] for r in INT.REQUISITOS if r["chave"] != "pj"]


def _matricula_af(con, numero="7301") -> int:
    mid = _matricula(con, numero=numero)
    ato = _ato(con, mid, numero=2, natureza="Alienação Fiduciária", teor="R-2 ALIENAÇÃO FIDUCIÁRIA")
    b = banco(con)
    b.escrever(
        """INSERT INTO ri_partes (matricula_id, ato_id, nome, nome_norm, documento_numero, qualificacao, papel,
               proprietario, proprietario_ativo)
           VALUES (%s,%s,'MARIA EXEMPLO DA SILVA','MARIA EXEMPLO DA SILVA','11122233344',
                   'brasileira, solteira, residente e domiciliada na Rua do Contrato, 45, Cidade Exemplo/MA; e',
                   'DEVEDOR',1,1)""", (mid, ato))
    b.escrever(
        """INSERT INTO ri_partes (matricula_id, ato_id, nome, nome_norm, documento_numero, papel, proprietario,
               proprietario_ativo) VALUES (%s,NULL,'JOSE PROPRIETARIO EXEMPLO','JOSE PROPRIETARIO EXEMPLO',
               '55566677788','PROPRIETARIO',1,1)""", (mid,))
    return mid


def _prenotacao(con, mid, numero=17001, matricula_numero="7301") -> int:
    return int(banco(con).escrever(
        """INSERT INTO ri_protocolos (numero, livro, data_prenotacao, data_limite, situacao, natureza_titulo,
               matricula_id, matricula_numero, criado_em)
           VALUES (%s,'1A','2026-11-20','2026-12-10','ABERTO','Requerimento de intimação',%s,%s,%s)
           RETURNING id""", (numero, mid, matricula_numero, AGORA))[0]["id"])


def _af(db, *, ate="autuado", numero="7301", prenot=17001, **kw):
    with db.transaction() as con:
        mid = _matricula_af(con, numero=numero)
        pid = _prenotacao(con, mid, numero=prenot, matricula_numero=numero)
        iid = INT.autuar(con, protocolo_id=pid, credor_nome="BANCO EXEMPLO S.A.", ano=2026, hoje=HOJE,
                         contrato="CT-EX-001", demonstrativo_valor="3.000,00", demonstrativo_data="2026-11-15",
                         projecao="31/12/2026; 3.500,00", **COMUM, **kw)["id"]
        if ate == "autuado":
            return iid, pid, mid
        INT.adicionar_intimando(con, iid, nome="Maria Exemplo da Silva", documento="111.222.333-44",
                                papel="DEVEDOR", enderecos="Rua Indicada, 10, Cidade Exemplo/MA", **COMUM)
        if ate == "com_devedor":
            return iid, pid, mid
        INT.qualificar(con, iid, resultado="POSITIVA", itens=TODOS, dia=HOJE_ISO, **COMUM)
    return iid, pid, mid


def _end(x, origem=INT.CREDOR):
    return next(e["id"] for e in x["enderecos"] if e["origem"] == origem)


def _intimar_todos(db, iid, dia="2026-12-01"):
    with db.transaction() as con:
        for x in INT.intimandos_de(con, iid):
            INT.diligencia(con, iid, x["id"], meio="PESSOAL", dia=dia, resultado="INTIMADO",
                           endereco_id=_end(x), quem_recebeu="O próprio", **COMUM)


def test_art_721_722_requerimento_sem_os_requisitos_nao_se_qualifica_positivo(db):
    """Arts. 721 e 722, I a III e § 1º: o requerimento do credor traz a qualificação dos devedores
    e cônjuges, endereço, planilha do débito e prova da representação, sobre contrato registrado
    nesta serventia; e ao menos o devedor fiduciante tem de estar na lista."""
    iid, _, _ = _af(db)
    with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="Faltam"):
        INT.qualificar(con, iid, resultado="POSITIVA", itens=[c for c in TODOS if c != "planilha"],
                       dia=HOJE_ISO, **COMUM)
    with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="devedor fiduciante"):
        INT.qualificar(con, iid, resultado="POSITIVA", itens=TODOS, dia=HOJE_ISO, **COMUM)


def test_art_722_par5_avalista_e_fiador_so_se_intimam_a_pedido_expresso(db):
    """Art. 722, § 5º: avalistas e fiadores somente serão intimados a pedido expresso do credor."""
    iid, _, _ = _af(db)
    for papel in ("AVALISTA", "FIADOR"):
        with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="722, § 5º"):
            INT.adicionar_intimando(con, iid, nome="Avalista Exemplo", papel=papel,
                                    enderecos="Rua A, 1, Cidade Exemplo/MA", **COMUM)


def test_art_723_a_prenotacao_do_requerimento_nao_vence_e_consta_das_certidoes(db):
    """Art. 723, caput e § 3º: os efeitos da prenotação cessam só com a certidão de purgação ou não
    da mora, e enquanto vigente ela consta de todas as certidões da matrícula."""
    iid, pid, mid = _af(db)
    with db.connect() as con:
        p = dict(banco(con).um("SELECT * FROM ri_protocolos WHERE id=%s", (pid,)))
        abertas = prenotacoes_abertas_da_matricula(con, mid, "7301")
    assert p["situacao"] == "ABERTO" and p["prazo_suspenso_motivo"] == PRAZO.INTIMACAO_FIDUCIARIA
    assert "17001" in clausula_html_prenotacoes_abertas(abertas)
    # e a mão não a retoma (o prazo não volta a correr enquanto o procedimento existe)
    with db.transaction() as con, pytest.raises(PRAZO.PrazoError):
        PRAZO.retomar(con, pid, quem="mario", hoje=HOJE)


def test_art_723_par1_a_purga_conta_da_intimacao_do_ultimo_devedor(db):
    """Art. 723, § 1º: havendo mais de um devedor, o prazo conta da certidão de intimação do último."""
    iid, _, _ = _af(db, ate="qualificado")
    with db.transaction() as con:
        INT.adicionar_intimando(con, iid, nome="João Exemplo da Silva", papel="CONJUGE",
                                enderecos="Rua Indicada, 10, Cidade Exemplo/MA", **COMUM)
        a, b = INT.intimandos_de(con, iid)
        INT.diligencia(con, iid, a["id"], meio="PESSOAL", dia="2026-12-01", resultado="INTIMADO",
                       endereco_id=_end(a), quem_recebeu="A própria", **COMUM)
        assert INT.um(con, iid)["situacao"] == INT.INTIMANDO, "com um só intimado o prazo não corre"
        INT.diligencia(con, iid, b["id"], meio="PESSOAL", dia="2026-12-10", resultado="INTIMADO",
                       endereco_id=_end(b), quem_recebeu="O próprio", **COMUM)
        i = INT.um(con, iid)
    # 15 corridos de 11/12 acabam no Natal; passa ao dia útil seguinte
    assert i["situacao"] == INT.PRAZO_PURGA and i["prazo_ate"] == "2026-12-28"


def test_art_724_par2_pelo_correio_a_negativa_pede_as_tres_tentativas(db):
    """Art. 724, § 2º: a intimação pelo correio só falha depois de recusa ou de 3 tentativas do
    carteiro; antes disso não se passa aos outros meios."""
    iid, _, _ = _af(db, ate="qualificado")
    with db.connect() as con:
        x = INT.intimandos_de(con, iid)[0]
    with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="3 do carteiro"):
        INT.diligencia(con, iid, x["id"], meio="CORREIO", dia="2026-11-25", resultado="AUSENTE_3",
                       endereco_id=_end(x), tentativas_carteiro=2, **COMUM)


def test_art_724_par4_pessoa_juridica_se_intima_pelo_representante(db):
    """Art. 724, § 4º: a pessoa jurídica se intima pelo representante legal, com certidão do
    contrato ou estatuto social para aferir a representação."""
    iid, _, _ = _af(db, ate="com_devedor")
    with db.transaction() as con:
        INT.adicionar_intimando(con, iid, nome="Empresa Exemplo Ltda", papel="TERCEIRO_FIDUCIANTE",
                                pessoa_juridica=True, enderecos="Av. B, 2, Cidade Exemplo/MA", **COMUM)
    with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="724, § 4º"):
        INT.qualificar(con, iid, resultado="POSITIVA", itens=TODOS + ["pj"], dia=HOJE_ISO, **COMUM)


def test_art_724_proprietario_diverso_do_devedor_e_apontado_para_intimar(db):
    """Art. 724, §§ 3º e 4º: sendo diversos o devedor e o proprietário, ambos se intimam. O sistema
    aponta o proprietário da matrícula que não está na lista (aviso)."""
    iid, _, _ = _af(db, ate="com_devedor")
    with db.connect() as con:
        assert [s["nome"] for s in INT.sugerir_proprietarios(con, iid)] == ["JOSE PROPRIETARIO EXEMPLO"]


def test_art_725_purga_abaixo_da_projecao_e_recusada_e_o_credor_se_avisa_em_3_uteis(db):
    """Art. 725: purgada a mora com os valores do demonstrativo e da projeção, o oficial dá recibo e
    comunica o credor em até 3 dias úteis."""
    iid, _, _ = _af(db, ate="qualificado")
    _intimar_todos(db, iid)
    with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="projeção"):
        INT.purgar(con, iid, dia="2026-12-03", valor="3.000,00", forma="TRANSFERENCIA", **COMUM)
    with db.transaction() as con:
        feito = INT.purgar(con, iid, dia="2026-12-03", valor="3.500,00", forma="TRANSFERENCIA",
                           conta="Conta exemplo", **COMUM)
    assert feito["avisar_ate"] == "2026-12-08"   # 04, 07 e 08/12


def test_art_726_par1_par2_os_marcos_da_consolidacao_depois_da_nao_purgacao(db):
    """Art. 726, §§ 1º e 2º: no habitacional, a consolidação só 30 dias úteis depois de expirada a
    purga; e, sem os documentos em 120 dias corridos da certidão de não purgação, novo
    procedimento. A certidão não sai antes de vencido o prazo, e mostra os dois marcos."""
    iid, _, _ = _af(db, ate="qualificado", habitacional=True)
    _intimar_todos(db, iid, dia="2026-12-02")
    with db.transaction() as con, pytest.raises(INT.IntimacaoError, match="dia seguinte"):
        INT.certificar(con, iid, tipo="NAO_PURGACAO", dia="2026-12-17", hoje="2026-12-17", **COMUM)
    with db.transaction() as con:
        INT.certificar(con, iid, tipo="NAO_PURGACAO", dia="2026-12-18", hoje="2026-12-18",
                       sv={"serventia_titular": "MARIO EXEMPLO"}, **COMUM)
        i = INT.um(con, iid)
    marcos = INT.depois_da_nao_purgacao(i)
    assert marcos["pedir_ate"] == "2027-04-17"
    assert marcos["averbar_desde"] > "2027-01-28"


def test_art_726_par3_indisponibilidade_nao_obsta_a_consolidacao(db):
    """Art. 726, § 3º: a consolidação da propriedade no credor fiduciário não é obstada por
    penhoras, bloqueios e indisponibilidades sobre o direito do fiduciante."""
    with db.transaction() as con:
        mid = _com_indisponibilidade(con, "7302")
    with db.connect() as con:
        r = CNIB.conferir_indisponibilidade_averbada(
            con, mid, "Averbação de Consolidação da Propriedade Fiduciária")
        venda = CNIB.conferir_indisponibilidade_averbada(con, mid, "Compra e Venda")
    assert r is None or r["barra"] is False
    assert venda and venda["barra"] is True, "a régua da indisponibilidade está ligada"


# ============================================================ USUCAPIÃO EXTRAJUDICIAL (747 a 761)


def _usucapiao(con, numero="US-1/2026", **kw) -> int:
    return US.autuar(con, numero=numero, modalidade="EXTRAORDINARIA", agora=AGORA,
                     requerente_nome="Maria Exemplo da Silva", imovel_descricao="Lote 10, Cidade Exemplo",
                     imovel_municipio="Cidade Exemplo", usuario="mario", **kw)


def _cumprir_tudo_us(con, pid, menos=()):
    for item in US.conferir(con, pid)["itens"]:
        if item["item"] not in menos:
            US.marcar_item(con, pid, item["item"], estado="CUMPRIDO", agora=AGORA, usuario="mario")


def test_art_747_o_rito_nao_pula_etapa(db):
    """Art. 747 (LRP, art. 216-A): o reconhecimento se processa pelo rito da lei; registro com
    fase pulada (notificação, ciência dos entes, edital) nasce nulo."""
    with db.transaction() as con:
        pid = _usucapiao(con)
    with db.transaction() as con, pytest.raises(US.UsucapiaoError, match="pular"):
        US.avancar(con, pid, etapa="NOTIFICACAO", agora=AGORA)


def test_art_748_sem_a_justificacao_do_obice_nao_se_reconhece(db):
    """Art. 748: deve ser justificado o óbice à escrituração (para a usucapião não servir de burla
    ao ITBI), com o alerta de falsidade; sem isso o pedido não se defere."""
    with db.transaction() as con:
        pid = _usucapiao(con, numero="US-2/2026")
        _cumprir_tudo_us(con, pid, menos=("JUSTIFICACAO_OBICE",))
    with db.transaction() as con, pytest.raises(US.UsucapiaoError, match="pendente"):
        US.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, teor=TEOR, agora=AGORA)


def test_art_749_garantia_do_sfh_e_vedacao_absoluta_e_nao_se_dispensa(db):
    """Art. 749: é vedado o reconhecimento de usucapião de imóvel objeto de garantia no SFH. É a
    única vedação absoluta da Seção: não cabe dispensa."""
    with db.transaction() as con:
        pid = _usucapiao(con, numero="US-3/2026")
    with db.transaction() as con, pytest.raises(US.UsucapiaoError):
        US.marcar_item(con, pid, "NAO_E_GARANTIA_SFH", estado="DISPENSADO", agora=AGORA,
                       motivo="Imóvel hipotecado ao SFH, mas a posse é antiga.")


@pytest.mark.xfail(strict=True, reason="LACUNA art. 754 c/c 598: a notificação do confrontante sai por "
                                       "EDITAL sem nenhuma tentativa anterior")
def test_art_754_notificacao_por_edital_so_depois_de_frustradas_as_outras_formas(db):
    """Art. 754 (c/c art. 598): a notificação do confrontante segue a da retificação — pessoal, RTD,
    correio, e o edital só depois de frustradas as tentativas anteriores."""
    with db.transaction() as con:
        pid = _usucapiao(con, numero="US-4/2026")
    with db.transaction() as con, pytest.raises(US.UsucapiaoError):
        US.notificar(con, pid, destinatario="José Vizinho Exemplo", destinatario_papel="Confrontante",
                     endereco="Rua Lateral, 5, Cidade Exemplo/MA", forma="EDITAL", prazo_chave="CONFRONTANTE",
                     agora=AGORA, serventia=SV)


def test_art_755_par1_publicacao_e_inicio_do_prazo_sao_dois_saltos_de_dia_util():
    """Art. 755, § 1º: publica-se no primeiro dia útil seguinte à disponibilização na Central, e o
    prazo conta do primeiro dia útil seguinte à publicação."""
    def util(d):
        return date.fromisoformat(d).weekday() < 5
    # disponibilizado na sexta: publicação na segunda, prazo a partir da terça
    assert US_TJMA.data_da_publicacao("2026-08-28", util) == "2026-08-31"
    assert US_TJMA.inicio_do_prazo("2026-08-28", util) == "2026-09-01"


def test_art_755_par1_o_edital_publicado_abre_o_prazo_dos_terceiros(db):
    """Art. 755, § 1º: o edital lançado no processo tem o prazo contado do primeiro dia útil depois
    da data da publicação — e o processo precisa desse fim para não decidir antes dele."""
    with db.transaction() as con:
        pid = _usucapiao(con, numero="US-5/2026")
        US.publicar_edital(con, pid, agora=AGORA, serventia=SV, disponibilizado_em="2026-08-28")
        mov = [m for m in US.movimentos(con, pid) if m["tipo"] == "EDITAL"][0]
    assert mov["prazo_inicio"] == "2026-09-01"
    assert mov["prazo_fim"]


def _impugnado(db, numero):
    with db.transaction() as con:
        pid = _usucapiao(con, numero=numero)
        _cumprir_tudo_us(con, pid)
        US.movimentar(con, pid, tipo="IMPUGNACAO", descricao="Impugnação do confrontante, sem acordo.",
                      agora=AGORA, destinatario="José Vizinho Exemplo", destinatario_papel="Confrontante",
                      resposta="IMPUGNOU", resposta_teor="A divisa invade o meu lote.")
    return pid


def test_art_756_impugnacao_poe_a_remessa_ao_juizo_nos_proximos_passos(db):
    """Arts. 739 e 756: havendo impugnação, o oficial tenta a conciliação e, sem ela, remete os
    autos ao juízo. O sistema põe a remessa como passo urgente (aviso)."""
    pid = _impugnado(db, "US-6/2026")
    with db.connect() as con:
        passos = US.proximos_passos(con, pid, HOJE_ISO)
    assert any("Remeter os autos" in p["passo"] and p["urgencia"] == 3 for p in passos)


def test_art_756_com_impugnacao_sem_desfecho_nao_se_julga_procedente(db):
    """Arts. 739 e 756: com impugnação, ou há conciliação, ou ela é afastada por injustificada, ou
    os autos vão ao juízo — não se defere o pedido com ela pendente."""
    pid = _impugnado(db, "US-7/2026")
    with db.transaction() as con, pytest.raises(US.UsucapiaoError):
        US.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, teor=TEOR, agora=AGORA)


def test_art_739_756_o_desfecho_da_impugnacao_libera_a_decisao(db):
    """Arts. 739 e 756: afastada a impugnação injustificada, com fundamento, a decisão sai; o
    desfecho sem fundamento não se grava."""
    pid = _impugnado(db, "US-9/2026")
    with db.connect() as con:
        mov = US.impugnacoes_sem_desfecho(con, pid)[0]
    with db.transaction() as con, pytest.raises(US.UsucapiaoError, match="fundamento"):
        US.dar_desfecho_a_impugnacao(con, pid, mov["id"], desfecho="INJUSTIFICADA",
                                     fundamento="curto", agora=AGORA)
    with db.transaction() as con:
        US.dar_desfecho_a_impugnacao(
            con, pid, mov["id"], desfecho="INJUSTIFICADA", agora=AGORA,
            fundamento="A divisa alegada não confronta com o lote, conforme a planta e o memorial.")
        US.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, teor=TEOR, agora=AGORA)
        assert US.proximos_passos(con, pid, HOJE_ISO)[0]["passo"].startswith("Registrar")


def test_art_755_par1_a_decisao_nao_sai_antes_do_fim_do_prazo_do_edital(db):
    """Art. 755, § 1º (LRP, art. 216-A, § 4º): os terceiros têm até o fim do prazo do edital; a
    decisão de deferimento só sai depois dele."""
    with db.transaction() as con:
        pid = _usucapiao(con, numero="US-10/2026")
        _cumprir_tudo_us(con, pid)
        r = US.publicar_edital(con, pid, agora=AGORA, serventia=SV, disponibilizado_em="2026-11-23")
    # disponibilizado na segunda 23/11: publicação 24/11, prazo de 25/11 a 09/12
    assert (r["prazo_inicio"], r["prazo_fim"]) == ("2026-11-25", "2026-12-09")
    with db.transaction() as con, pytest.raises(US.UsucapiaoError, match="edital"):
        US.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, teor=TEOR,
                   agora="2026-12-09T17:00:00")
    with db.transaction() as con:
        US.decidir(con, pid, sentido="PROCEDENTE", fundamento=FUNDAMENTO, teor=TEOR,
                   agora="2026-12-10T09:00:00")


def test_art_757_o_registro_so_vem_da_decisao_procedente(db):
    """Art. 757: a decisão fundamentada de deferimento é o título do registro; sem ela não se
    registra."""
    with db.transaction() as con:
        pid = _usucapiao(con, numero="US-8/2026")
        mid = _matricula(con, numero="7401")
        ato = _ato(con, mid, tipo="R", numero=1, natureza="Usucapião Extrajudicial")
    with db.transaction() as con, pytest.raises(US.UsucapiaoError, match="procedente"):
        US.registrar_reconhecimento(con, pid, ato_id=ato, agora=AGORA)
    with db.transaction() as con:
        US.decidir(con, pid, sentido="EXIGENCIA", fundamento="Falta a planta com as coordenadas SIRGAS.",
                   teor=TEOR, agora=AGORA)
    with db.transaction() as con, pytest.raises(US.UsucapiaoError, match="procedente"):
        US.registrar_reconhecimento(con, pid, ato_id=ato, agora=AGORA)


def test_art_760_indisponibilidade_posterior_nao_impede_a_usucapiao(db):
    """Art. 760: a indisponibilidade averbada não impede o reconhecimento da usucapião — o sistema
    avisa e não barra a lavratura."""
    with db.transaction() as con:
        mid = _com_indisponibilidade(con, "7402")
    with db.connect() as con:
        r = CNIB.conferir_indisponibilidade_averbada(con, mid, "Usucapião Extrajudicial")
    assert r is not None and r["barra"] is False and "INDISPONIBILIDADE" in r["mensagem"]


# ============================================================ CÉDULAS DE CRÉDITO (762 a 773)


def test_art_762_o_livro_3_so_recebe_os_titulos_que_lhe_cabem(db):
    """Art. 762 (LRP, art. 178): no Livro 3 se registram as cédulas e garantias que a norma manda;
    título de outra natureza não entra no Registro Auxiliar."""
    with db.transaction() as con, pytest.raises(RA.RaError, match="não é do Livro 3"):
        RA.registrar(con, natureza="COMPRA_E_VENDA", agora=AGORA, titulo_tipo="Escritura de compra e venda")
    with db.transaction() as con:
        r = RA.registrar(con, natureza="CEDULA_CREDITO_INDUSTRIAL", agora=AGORA,
                         titulo_tipo="Cédula de Crédito Industrial", titulo_numero="CCI-EX-1",
                         valor="50000,00", garantia="Penhor de máquinas")
    assert r["rotulo"] == "R-1"


@pytest.mark.xfail(strict=True, reason="LACUNA art. 762, § 2º: o penhor se registra no Livro 3 sem o imóvel "
                                       "de localização dos bens e sem a averbação de localização no Livro 2")
def test_art_762_par2_penhor_no_livro_3_menciona_o_imovel_de_localizacao(db):
    """Art. 762, § 2º: o registro do penhor rural no Livro 3 menciona expressamente o imóvel de
    localização dos bens, com averbação de localização, sem valor, no Livro 2."""
    with db.transaction() as con, pytest.raises(RA.RaError):
        RA.registrar(con, natureza="CONTRATO_PENHOR_RURAL", agora=AGORA,
                     titulo_tipo="Cédula Rural Pignoratícia", titulo_numero="CRP-EX-1",
                     valor="100000,00", garantia="Penhor de 100 cabeças de gado bovino")


# Faixas reais da 16.45 (vigência 10022) e a última da 16.3, onde mora o teto do art. 37.
FAIXAS_16_45 = (
    ("16.45.18", "207.832,92", "259.791,14", "3.797,50", "113,93", "151,90", "151,90", "37,98", "4.253,21"),
    ("16.45.20", "324.738,93", "405.923,67", "5.932,47", "177,97", "237,30", "237,30", "59,32", "6.644,36"),
    ("16.45.23", "634.255,73", "792.819,67", "11.586,44", "347,59", "463,46", "463,46", "115,86", "12.976,81"),
)
TETO = "21.380,93"


def _tabela():
    con = conexao_de_teste()
    con.execute("CREATE TABLE cx_vigencias (codigo INTEGER PRIMARY KEY, vigente INTEGER NOT NULL DEFAULT 0)")
    con.execute("""CREATE TABLE cx_faixas (id INTEGER PRIMARY KEY AUTOINCREMENT, tabela INTEGER, vigencia INTEGER,
                   de TEXT, ate TEXT, codigo_tj TEXT, emolumentos TEXT, ferc TEXT, femp TEXT, fadep TEXT,
                   ferrfis TEXT, total TEXT)""")
    con.execute("INSERT INTO cx_vigencias (codigo, vigente) VALUES (10022, 1)")
    for codigo_tj, de, ate, emol, ferc, femp, fadep, ferrfis, total in FAIXAS_16_45:
        con.execute("""INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, emolumentos, ferc, femp,
                       fadep, ferrfis, total) VALUES (9, 10022, ?,?,?,?,?,?,?,?,?)""",
                    (de, ate, codigo_tj, emol, ferc, femp, fadep, ferrfis, total))
    con.execute("""INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, emolumentos, ferc, femp, fadep,
                   ferrfis, total) VALUES (5, 10022, '8.068.892,64', '999.999.999.999,99', '16.3.36', ?,
                   '0,00','0,00','0,00','0,00', '23.946,65')""", (TETO,))
    con.commit()
    return con


def test_art_763_par1_a_base_se_divide_pelos_imoveis_da_mesma_garantia_e_so_dela():
    """Art. 763, caput e § 1º: cada garantia é independente para registro e cobrança; a que recai
    sobre vários imóveis tem a base dividida pelo número deles. Pela regra do titular, a divisão é
    só entre garantias da mesma espécie: hipoteca num imóvel e penhor em dois — a hipoteca cobra a
    base cheia, o penhor metade em cada imóvel."""
    con = _tabela()
    hipoteca = EMOL.calcular_item(con, tabela=9, base="695.404,50", imoveis=1)
    penhor = EMOL.calcular_item(con, tabela=9, base="695.404,50", imoveis=2)
    assert hipoteca["base_calculo"] == "695.404,50" and hipoteca["quantidade"] == 1
    assert hipoteca["codigo_tj"] == "16.45.23"
    assert penhor["base_calculo"] == "347.702,25" and penhor["quantidade"] == 2
    assert penhor["codigo_tj"] == "16.45.20"


def test_art_763_par2_o_teto_e_um_so_para_todas_as_garantias_do_mesmo_titulo():
    """Art. 763, § 2º: a soma dos registros das garantias do mesmo instrumento não excede o teto da
    Lei de Emolumentos, vedado um teto por espécie. O sistema soma as espécies juntas e avisa."""
    con = _tabela()
    teto = EMOL.teto_geral(con)
    itens = [{"codigo_ato": "16.45.23", "emolumentos": "11.586,44"},   # hipoteca da cédula
             {"codigo_ato": "16.13.1", "emolumentos": "11.586,44"}]    # penhor da mesma cédula
    # cada espécie sozinha fica abaixo do teto; só a soma das duas passa
    assert EMOL.garantias_acima_do_teto(itens[:1], teto) is None
    assert EMOL.garantias_acima_do_teto(itens[1:], teto) is None
    aviso = EMOL.garantias_acima_do_teto(itens, teto)
    assert aviso["registros"] == 2 and aviso["teto"] == TETO and aviso["excesso"] == "1.791,95"
