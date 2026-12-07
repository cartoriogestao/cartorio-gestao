"""C004 — Código de Normas do TJMA (Prov. COGEX 28/2026), arts. 881 a 952: o
Tabelionato de Protesto contra o sistema.

O QUE ESTES TESTES FAZEM
    Cada teste TENTA DESCUMPRIR uma regra da faixa pela camada de serviço
    (`protesto`, `protesto_triduo`, `protesto_certidao`, `protesto_aviso`,
    `protesto_repasse`, `protesto_relacao`, `gestor_protesto`) e confere que o
    sistema RECUSA, AVISA ou CORRIGE. O artigo está no nome e na docstring.

    Onde o sistema não coíbe, o teste está marcado
    `xfail(strict=True, reason="LACUNA art. N: ...")` e afirma o comportamento
    CORRETO: falha hoje, e passa quando a trava existir — e aí o `strict`
    obriga a tirar a marca.

DECISÕES DO TITULAR QUE ESTES TESTES NÃO CONTESTAM
    - a desistência do banco é cobrada normalmente (o § 2º do art. 881 foi
      afastado: a CRA recusa custa 0);
    - protesto sem comprovante da intimação não se vence por afirmação;
    - o robô não sela nem paga;
    - o protesto se lavra no dia útil SEGUINTE ao prazo-limite do devedor
      (decisão do oficial de 27/10/2026, `protesto_triduo`).

DADOS
    Só fictícios: «Maria Exemplo da Silva», Cidade Exemplo, CNS 000000. Os
    CPF/CNPJ são gerados aqui, com o dígito calculado.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))
from banco_de_teste import conexao_de_teste  # noqa: E402
from prova_de_intimacao import garantir_anexos, juntar_prova  # noqa: E402

import protesto as PT  # noqa: E402
from as_schema import init_as_schema  # noqa: E402
from bd_nativo import banco as nativo  # noqa: E402
from nucleo_schema import init_nucleo_schema  # noqa: E402
from pt_schema import init_pt_schema  # noqa: E402

SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "TITULAR EXEMPLO",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
EXTENSO = "data por extenso de teste"

# Semana de 09 a 13/11/2026, segunda a sexta, sem feriado nacional; depois do
# corte de implantação (10/09/2026), para o gestor e o repasse contarem.
SEGUNDA = "2026-11-09"
TERCA = "2026-11-10"
QUARTA = "2026-11-11"
QUINTA = "2026-11-12"
SEXTA = "2026-11-13"
SEGUNDA_SEGUINTE = "2026-11-16"


# ------------------------------------------------------------ documentos fictícios


def _dv(numeros: list[int], pesos: list[int]) -> int:
    resto = sum(n * p for n, p in zip(numeros, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def cpf_ficticio(base: str = "390533447") -> str:
    n = [int(c) for c in base]
    n.append(_dv(n, list(range(10, 1, -1))))
    n.append(_dv(n, list(range(11, 1, -1))))
    return "".join(map(str, n))


def cnpj_ficticio(base: str = "112223330001") -> str:
    n = [int(c) for c in base]
    n.append(_dv(n, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]))
    n.append(_dv(n, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]))
    return "".join(map(str, n))


def cpf_de_digito_errado() -> str:
    bom = cpf_ficticio()
    return bom[:-1] + str((int(bom[-1]) + 1) % 10)


# ------------------------------------------------------------------- montagem


@pytest.fixture()
def con():
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    init_nucleo_schema(c)
    init_pt_schema(c)
    init_as_schema(c)
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    c.executemany("INSERT INTO settings(key, value) VALUES (?, ?)",
                  [("ibge_uf", "21"), ("ibge_municipio", "98765")])
    garantir_anexos(c)
    yield c
    c.close()


def dados_titulo(numero: str = "NT-001", **mudar) -> dict:
    d = {
        "apresentante_codigo": "", "apresentante_nome": "CREDORA EXEMPLO LTDA",
        "apresentante_documento": cnpj_ficticio(),
        "apresentante_endereco": "Rua Exemplo, 100, Centro, Cidade Exemplo/MA",
        "especie": "DMI", "numero_titulo": numero, "nosso_numero": f"NN{numero}",
        "data_emissao": "2026-09-01", "data_vencimento": "2026-10-01",
        "valor": "1.000,00", "saldo": "1.000,00",
        "praca_protesto": "CIDADE EXEMPLO", "tipo_protesto": "C",
        "motivo_protesto": "1",
        "cedente": {"nome": "CREDORA EXEMPLO LTDA", "documento": cnpj_ficticio(),
                    "cidade": "Cidade Exemplo", "uf": "MA"},
        "devedores": [{"nome": "MARIA EXEMPLO DA SILVA", "CPF": cpf_ficticio(),
                       "enderecos": [{"endereco": "Rua das Flores, 10",
                                      "bairro": "Centro", "cep": "65000000",
                                      "cidade": "Cidade Exemplo", "uf": "MA"}]}],
    }
    d.update(mudar)
    return d


def cadastrar(con, numero="NT-001", *, dia=SEGUNDA, **mudar) -> int:
    return PT.cadastrar_titulo(con, dados_titulo(numero, **mudar), origem="MANUAL",
                               agora=f"{dia}T09:00:00")


def apontar(con, tid, dia=SEGUNDA):
    return PT.lancar_apontamento(con, tid, sv=SV, agora=f"{dia}T09:00:00",
                                 data_extenso=EXTENSO, usuario="TESTE")


def intimar(con, tid, dia=TERCA, *, modo="PESSOAL", prova=True):
    PT.lancar_intimacao(con, tid, modo=modo, agora=f"{dia}T10:00:00",
                        codigo_edital="ED-0001" if modo == "EDITAL" else None,
                        comprovante="AR de teste" if modo == "PESSOAL" else None)
    if prova:
        juntar_prova(con, tid)


def intimado(con, numero="NT-001", **mudar) -> int:
    tid = cadastrar(con, numero, **mudar)
    apontar(con, tid)
    intimar(con, tid)
    return tid


def protestar(con, tid, dia=SEXTA, **kw):
    return PT.lancar_protesto(con, tid, sv=SV, agora=f"{dia}T15:00:00",
                              data_extenso=EXTENSO, usuario="TESTE", **kw)


def protestado(con, numero="NT-001", **mudar) -> int:
    tid = intimado(con, numero, **mudar)
    protestar(con, tid)
    return tid


def pagar(con, tid, dia=QUARTA, **kw):
    return PT.lancar_pagamento(con, tid, sv=SV, agora=f"{dia}T11:00:00",
                               data_extenso=EXTENSO, usuario="TESTE", **kw)


# ======================================================= Seção I — apresentação


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 881, § 4º e art. 909: o apontamento não confere a praça de "
    "pagamento contra a comarca da serventia; título pagável em outra praça se "
    "protocoliza e se protesta"))
def test_art_881_p4_e_909_titulo_de_outra_praca_nao_se_protocoliza(con):
    """Art. 881, § 4º / art. 909: só se protocolizam títulos pagáveis ou indicados
    para aceite na praça de competência territorial do Tabelionato."""
    tid = cadastrar(con, praca_protesto="OUTRA CIDADE DISTANTE")
    with pytest.raises(PT.ProtestoError, match=r"(?i)pra[çc]a|compet[eê]ncia|comarca"):
        apontar(con, tid)


@pytest.mark.parametrize("motivo", ["20", "25", "28", "30", "35"])
def test_art_883_p1_cheque_devolvido_por_furto_ou_fraude_nao_se_aponta(con, motivo):
    """Art. 883, § 1º (e art. 911): é vedado o apontamento de cheque devolvido
    pelos motivos 20, 25, 28, 30 e 35 do BACEN."""
    dados = dados_titulo("CH-1", especie="CH", cheque={
        "banco_sacado": "001", "motivo_devolucao": motivo,
        "apresentado_em": "2026-10-05"})
    with pytest.raises(PT.ProtestoError, match=r"não se\s+aponta"):
        PT.cadastrar_titulo(con, dados, origem="MANUAL", agora=f"{SEGUNDA}T09:00:00")
    assert nativo(con).valor("SELECT COUNT(*) AS n FROM pt_titulos") == 0


def test_art_910_cheque_sem_prova_da_apresentacao_ao_banco_e_recusado(con):
    """Art. 910: o cheque deve conter prova da apresentação ao banco sacado e o
    motivo da recusa, salvo medida contra o próprio banco."""
    dados = dados_titulo("CH-2", especie="CH", cheque={"banco_sacado": "001"})
    with pytest.raises(PT.ProtestoError, match="motivo da devolução"):
        PT.cadastrar_titulo(con, dados, origem="MANUAL", agora=f"{SEGUNDA}T09:00:00")


def test_art_884_III_e_902_devedor_sem_endereco_e_recusado(con):
    """Art. 884, II e III, e art. 902, par. único: o apresentante informa o
    endereço completo do devedor — sem ele não há como intimar."""
    dados = dados_titulo()
    dados["devedores"][0]["enderecos"] = []
    with pytest.raises(PT.ProtestoError, match="sem endereço"):
        PT.cadastrar_titulo(con, dados, origem="MANUAL", agora=f"{SEGUNDA}T09:00:00")


def test_art_884_I_apresentante_com_cnpj_que_nao_fecha_o_digito_e_recusado(con):
    """Art. 884, I: o apresentante informa o número do CPF ou CNPJ — número que
    não fecha o dígito não identifica ninguém."""
    ruim = cnpj_ficticio()[:-1] + str((int(cnpj_ficticio()[-1]) + 1) % 10)
    with pytest.raises(PT.ProtestoError, match="apresentante"):
        cadastrar(con, apresentante_documento=ruim)


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 884, I: o título do balcão (MANUAL) entra sem o CPF/CNPJ e "
    "sem o endereço do apresentante; vazio não é recusado"))
def test_art_884_I_titulo_do_balcao_sem_documento_do_apresentante_e_recusado(con):
    """Art. 884, I: no requerimento a protesto o apresentante informa nome,
    endereço completo e CPF/CNPJ, sob sua responsabilidade."""
    with pytest.raises(PT.ProtestoError, match=r"(?i)apresentante"):
        cadastrar(con, apresentante_documento="", apresentante_endereco="")


def test_art_885_titulo_em_moeda_estrangeira_sem_traducao_e_recusado(con):
    """Art. 885: título emitido no exterior em moeda estrangeira só se protesta
    com tradução por tradutor público juramentado."""
    with pytest.raises(PT.ProtestoError, match="tradutor público"):
        cadastrar(con, moeda_estrangeira="USD", valor_na_moeda="200,00")


def test_art_889_p3_gratuidade_17_8_sem_mandado_e_recusada():
    """Art. 889, § 3º, e art. 890, § 7º: só a decisão judicial para beneficiário
    de assistência judiciária afasta os emolumentos (item 17.8, «Ato Isento»)."""
    with pytest.raises(PT.ProtestoError, match="mandado"):
        PT.conferir_gratuidade("17.8", marcado=True, tem_mandado=False)
    with pytest.raises(PT.ProtestoError, match="não há gratuidade"):
        PT.conferir_gratuidade("OUTRA", marcado=True, tem_mandado=True)
    PT.conferir_gratuidade("17.8", marcado=True, tem_mandado=True)


# ============================================================ Seção II — livros


def test_art_893_livros_de_protocolo_registro_e_pagamentos_existem():
    """Art. 893, I, II e IV: Livro de Protocolo, de Registro de Protestos e de
    Registro de Pagamentos são obrigatórios — e as séries existem no núcleo."""
    import livro_nucleo as LN
    import livros_obrigatorios as LO
    por_chave = {x["chave"]: x for x in LO.LIVROS if x["grupo"] == "PROTESTO"}
    for chave in ("PT_PROTOCOLO", "PT_REGISTRO", "PT_PAGAMENTOS"):
        assert por_chave[chave]["situacao"] == LO.TEM, chave
    for serie in (PT.SERIE_APONTAMENTO, PT.SERIE_PROTESTO, PT.SERIE_PAGAMENTO):
        assert serie in LN.SERIES, serie


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 893, III e art. 896: não há Livro de Índices do Protesto "
    "(livros_obrigatorios declara FALTA)"))
def test_art_893_III_e_896_livro_de_indices_existe():
    """Art. 893, III / art. 896: o Livro de Índices, com devedores, protestantes
    e livro e folha do protesto, do cancelamento e do pagamento, é obrigatório."""
    import livros_obrigatorios as LO
    indices = next(x for x in LO.LIVROS if x["chave"] == "PT_INDICES")
    assert indices["situacao"] == LO.TEM


def test_art_895_e_915_protesto_falimentar_vai_ao_mesmo_livro_de_registro(con):
    """Arts. 895 e 915: o Livro de Registro de Protestos é único, inclusive para
    os protestos especiais para fins falimentares."""
    comum = protestado(con, "NT-C")
    falimentar = intimado(con, "NT-F", tipo_protesto="F",
                          devedores=[{"nome": "EMPRESA EXEMPLO LTDA",
                                      "CNPJ": cnpj_ficticio("998887770001"),
                                      "enderecos": [{"endereco": "Av. Exemplo, 1",
                                                     "cidade": "Cidade Exemplo",
                                                     "uf": "MA"}]}])
    protestar(con, falimentar)
    livros = {a["livro_id"] for t in (comum, falimentar)
              for a in PT.atos_do(con, t) if a["tipo"] == "PROTESTO"}
    assert len(livros) == 1 and None not in livros


# =================================================== Seção IV — registro do protocolo


def test_art_906_devedor_sem_cpf_nem_cnpj_nao_se_protocoliza(con):
    """Art. 906 e § 1º: o título só se protocoliza com o devedor identificado
    pelo CPF ou CNPJ; ausente, devolve-se ao apresentante."""
    dados = dados_titulo()
    del dados["devedores"][0]["CPF"]
    with pytest.raises(PT.ProtestoError, match="sem CPF nem CNPJ"):
        PT.cadastrar_titulo(con, dados, origem="MANUAL", agora=f"{SEGUNDA}T09:00:00")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 906: o CPF/CNPJ do devedor não é conferido pelo dígito; um "
    "número que não identifica ninguém se protocoliza e vai ao livro, à "
    "intimação e à certidão"))
def test_art_906_devedor_com_cpf_de_digito_errado_nao_se_protocoliza(con):
    """Art. 906: o devedor deve estar «devidamente identificado» pelo CPF/CNPJ,
    e esse número consta do protocolo, dos registros e das certidões."""
    dados = dados_titulo()
    dados["devedores"][0]["CPF"] = cpf_de_digito_errado()
    with pytest.raises(PT.ProtestoError, match=r"(?i)CPF"):
        tid = PT.cadastrar_titulo(con, dados, origem="MANUAL",
                                  agora=f"{SEGUNDA}T09:00:00")
        apontar(con, tid)


def test_art_906_p2_certidao_nao_traz_o_livro_de_protocolo_sem_pedido_do_devedor(con):
    """Art. 906, § 2º (e art. 934): informações do Livro de Protocolo só a
    requerimento escrito do devedor ou por ordem judicial."""
    import protesto_certidao as PC
    tid = cadastrar(con)
    apontar(con, tid)
    doc = cpf_ficticio()
    sem = PC.protocolo_a_certificar(con, nome=None, documento=doc, desde=None,
                                    achados=[], autorizacao=None)
    assert sem == []
    com = PC.protocolo_a_certificar(con, nome=None, documento=doc, desde=None,
                                    achados=[], autorizacao="DEVEDOR_ESCRITO")
    assert [int(x["titulo_id"]) for x in com] == [tid]


def test_art_913_I_protesto_antes_do_termo_inicial_e_recusado(con):
    """Art. 913, I e § 2º, com o art. 925, § 4º: o devedor paga até o prazo-
    limite; antes dele o protesto não se lavra, e não há motivo que destrave."""
    import protesto_triduo as TRI
    tid = intimado(con)
    with pytest.raises(TRI.TriduoError, match="Ainda não é dia de protestar"):
        protestar(con, tid, dia=QUINTA, conferir_triduo=True,
                  motivo_atraso="motivo qualquer bem comprido")
    assert PT.titulo(con, tid)["situacao"] == "INTIMADO"


def test_art_913_p1_protesto_depois_do_triduo_exige_o_motivo_do_atraso(con):
    """Art. 913, § 1º: ultrapassado o tríduo, o instrumento menciona o atraso e o
    motivo que o justificou."""
    import protesto_triduo as TRI
    tid = intimado(con)
    with pytest.raises(TRI.TriduoError, match="motivo do atraso"):
        protestar(con, tid, dia=SEGUNDA_SEGUINTE, conferir_triduo=True)
    protestar(con, tid, dia=SEGUNDA_SEGUINTE, conferir_triduo=True,
              motivo_atraso="Expediente suspenso por falta de energia")
    ato = next(a for a in PT.atos_do(con, tid) if a["tipo"] == "PROTESTO")
    mencao = TRI.mencao_no_instrumento(ato["detalhe_json"])
    assert mencao and "energia" in mencao["motivo"]


def test_art_914_instrumento_nao_sai_sem_protesto_e_aponta_o_que_falta(con):
    """Art. 914: o registro e o instrumento trazem, entre outros, o nome e o
    endereço do apresentante; sem protesto lavrado não há instrumento."""
    import protesto_instrumento as PI
    tid = intimado(con, apresentante_endereco="")
    with pytest.raises(PI.InstrumentoError, match="não tem protesto lavrado"):
        PI.emitir(con, tid, serventia="Serventia de Cidade Exemplo",
                  agora=f"{SEXTA}T16:00:00")
    protestar(con, tid)
    conferido = PI.conferir(con, tid)
    faltam = {a["inciso"] for a in conferido["faltando"]}
    assert "II" in faltam


def test_art_916_vencido_por_falta_de_aceite_se_protesta_por_falta_de_pagamento(con):
    """Art. 916, § 1º: sempre que o título estiver vencido, o protesto é lavrado
    pelo motivo de falta de pagamento."""
    tid = intimado(con, motivo_protesto="2")
    r = protestar(con, tid)
    assert r["motivo_trocado"]["para"] == "1"
    assert PT.titulo(con, tid)["motivo_protesto"] == "1"


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 917: o protesto para fins falimentares se lavra contra "
    "devedor pessoa física (CPF), que não está sujeito ao regime da falência"))
def test_art_917_protesto_falimentar_contra_pessoa_fisica_e_recusado(con):
    """Art. 917: o protesto para fins falimentares só se lavra quando o devedor
    estiver sujeito ao regime jurídico da falência."""
    with pytest.raises(PT.ProtestoError, match=r"(?i)fal[eê]ncia|falimentar"):
        tid = intimado(con, tipo_protesto="F")
        protestar(con, tid)


# ============================================================ Seção V — intimação


def test_art_919_intimacao_depois_do_primeiro_dia_util_e_apontada(con):
    """Art. 919: a intimação é expedida até o primeiro dia útil após o
    apontamento; a tardia vira achado do agente do Protesto."""
    from datetime import date
    import gestor_protesto as GP
    tid = cadastrar(con)
    apontar(con, tid, dia=SEGUNDA)
    intimar(con, tid, dia=QUINTA)
    achados = GP._regras_do_sistema(con, date(2026, 11, 13), set())
    assert any(a["regra"] == "PROTESTO_INTIMACAO_TARDIA" for a in achados)


def test_art_921_p6_protesto_sem_comprovante_da_intimacao_e_recusado(con):
    """Art. 921, caput e § 6º: a intimação se considera cumprida quando
    comprovado o recebimento; sem a prova o protesto não se lavra."""
    import protesto_prova as PROVA
    tid = cadastrar(con)
    apontar(con, tid)
    intimar(con, tid, prova=False)
    with pytest.raises(PROVA.ProvaError):
        protestar(con, tid)
    assert PT.titulo(con, tid)["situacao"] == "INTIMADO"


def test_art_921_p9_intimacao_por_chamada_de_voz_e_recusada(con):
    """Art. 921, § 9º: é vedada a intimação exclusivamente por chamada de voz."""
    tid = cadastrar(con)
    apontar(con, tid)
    with pytest.raises(PT.ProtestoError, match="Modo de intimação desconhecido"):
        PT.lancar_intimacao(con, tid, modo="CHAMADA_DE_VOZ", agora=f"{TERCA}T10:00:00")


def test_art_920_aviso_de_intimacao_sem_horario_do_tabelionato_nao_sai(con):
    """Art. 920: a intimação contém obrigatoriamente o endereço e o horário de
    funcionamento do tabelionato."""
    import protesto_aviso as AV
    tid = cadastrar(con)
    apontar(con, tid)
    r = AV.emitir(con, tid, hoje=SEGUNDA, agora=f"{SEGUNDA}T12:00:00")
    with pytest.raises(AV.AvisoError, match="horário de funcionamento"):
        AV.montar_teor_do_aviso(con, AV.ler(con, r["aviso_id"]), sv=SV)


def test_art_922_edital_sem_tentativa_de_intimacao_pessoal_e_recusado(con):
    """Art. 922: o edital só cabe quando o devedor não é localizado ou ninguém
    recebe, esgotados os meios de localização — e não no lugar da tentativa."""
    import protesto_aviso as AV
    tid = cadastrar(con)
    apontar(con, tid)
    r = AV.emitir(con, tid, hoje=SEGUNDA, agora=f"{SEGUNDA}T12:00:00")
    with pytest.raises(AV.AvisoError, match="não foi entregue"):
        AV.publicar_edital(con, r["aviso_id"], sv=SV, hoje=SEGUNDA,
                           agora=f"{SEGUNDA}T13:00:00")


def test_art_922_p1_protesto_por_edital_so_depois_do_primeiro_dia_util(con):
    """Art. 922, § 1º: por edital, o protesto se lavra do final do primeiro dia
    útil subsequente à publicação — antes disso é recusado."""
    import protesto_triduo as TRI
    tid = cadastrar(con)
    apontar(con, tid, dia=SEGUNDA)
    intimar(con, tid, dia=QUINTA, modo="EDITAL")
    # publicado na quinta: o devedor paga até a sexta; o protesto, só na segunda
    with pytest.raises(TRI.TriduoError, match="Ainda não é dia"):
        protestar(con, tid, dia=SEXTA, conferir_triduo=True)
    protestar(con, tid, dia=SEGUNDA_SEGUINTE, conferir_triduo=True)
    assert PT.titulo(con, tid)["situacao"] == "PROTESTADO"


# ============================================================ Seção VI — pagamento


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 925, § 1º: o pagamento em espécie se lança em qualquer valor; "
    "não há teto de dois salários-mínimos"))
def test_art_925_p1_pagamento_em_especie_acima_de_dois_salarios_minimos_e_recusado(con):
    """Art. 925, § 1º: o pagamento em dinheiro só é facultado quando o título
    não ultrapassa o equivalente a dois salários-mínimos."""
    tid = cadastrar(con, valor="20.000,00", saldo="20.000,00")
    apontar(con, tid)
    with pytest.raises(PT.ProtestoError, match=r"(?i)sal[áa]rio|esp[ée]cie"):
        pagar(con, tid, valor_pago="20.000,00", forma_pagamento="ESPECIE")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 925, §§ 9º e 10: o valor pago não se confere contra o saldo; "
    "recebe-se acima do principal (juros) sem recusa nem aviso"))
def test_art_925_p10_valor_recebido_acima_do_principal_e_recusado(con):
    """Art. 925, §§ 9º e 10: não compete ao tabelião receber juros; o valor
    recebido se limita ao principal indicado no título, mais emolumentos."""
    tid = cadastrar(con, valor="1.000,00", saldo="1.000,00")
    apontar(con, tid)
    with pytest.raises(PT.ProtestoError, match=r"(?i)saldo|principal|juros"):
        pagar(con, tid, valor_pago="1.250,00", forma_pagamento="TRANSFERENCIA",
              forma_identificacao="TED de teste")


def test_art_926_p1_repasse_em_especie_acima_de_300_reais_e_recusado(con):
    """Art. 926, § 1º: o repasse ao apresentante acima de R$ 300,00 só se faz
    por cheque ou depósito bancário."""
    import protesto_repasse as PR
    tid = cadastrar(con, valor="500,00", saldo="500,00")
    apontar(con, tid)
    r = pagar(con, tid, valor_pago="500,00", forma_pagamento="TRANSFERENCIA",
              forma_identificacao="TED de teste")
    with pytest.raises(PR.RepasseError, match="R\\$ 300,00"):
        PR.registrar_direto(con, r["ato_id"], forma="ESPECIE",
                            comprovante="recibo assinado", repassado_em=QUINTA,
                            hoje=QUINTA, agora=f"{QUINTA}T10:00:00", feriados=set())
    feito = PR.registrar_direto(con, r["ato_id"], forma="DEPOSITO",
                                comprovante="depósito de teste", repassado_em=QUINTA,
                                hoje=QUINTA, agora=f"{QUINTA}T10:00:00",
                                feriados=set())
    assert feito["no_prazo"] is True


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 927, par. único: o pagamento em cheque dá o título por PAGO na "
    "hora; a quitação não fica condicionada à compensação, como fica o PIX"))
def test_art_927_pagamento_em_cheque_so_quita_depois_da_compensacao(con):
    """Art. 927, par. único: pago por cheque, emite-se recibo e a quitação fica
    condicionada à efetiva liquidação; só então o título é devolvido."""
    tid = cadastrar(con)
    apontar(con, tid)
    pagar(con, tid, valor_pago="1.000,00", forma_pagamento="CHEQUE",
          forma_identificacao="Banco 001, cheque 000123")
    assert PT.titulo(con, tid)["situacao"] != "PAGO"


def test_art_929_repasse_fica_a_disposicao_no_primeiro_dia_util_seguinte():
    """Art. 929: o valor do apresentante fica à sua disposição no primeiro dia
    útil subsequente ao recebimento — o recebido na sexta vence na segunda."""
    import protesto_repasse as PR
    assert PR.prazo_do_repasse(SEXTA, set()) == SEGUNDA_SEGUINTE


def test_art_930_pagamento_em_cheque_sem_identificacao_e_recusado(con):
    """Art. 930, III: no Livro de Pagamentos, as ocorrências dizem se o
    pagamento foi em espécie ou cheque, com a identificação; e o pagamento
    ocupa lugar no livro (art. 930, caput)."""
    tid = cadastrar(con)
    apontar(con, tid)
    with pytest.raises(PT.ProtestoError, match="identificação"):
        pagar(con, tid, valor_pago="1.000,00", forma_pagamento="CHEQUE")
    r = pagar(con, tid, valor_pago="1.000,00", forma_pagamento="ESPECIE")
    assert r["livro_id"] and r["folha"] and r["numero_ordem"]


# ============================================ Seção VII — desistência e sustação


@pytest.mark.parametrize("ato", ["PROTESTO", "PAGAMENTO", "DESISTENCIA"])
def test_art_937_titulo_sustado_nao_se_paga_protesta_nem_retira(con, ato):
    """Art. 937: sustado por ordem judicial, o título só pode ser pago, protestado
    ou retirado mediante autorização judicial expressa."""
    tid = intimado(con)
    PT.lancar_sustacao(con, tid, juizo="Vara Única de Cidade Exemplo",
                       processo="0000001-00.2026.8.10.0000",
                       agora=f"{QUARTA}T09:00:00")
    with pytest.raises(PT.ProtestoError, match="SUSTADO"):
        if ato == "PROTESTO":
            protestar(con, tid)
        elif ato == "PAGAMENTO":
            pagar(con, tid, valor_pago="1.000,00", forma_pagamento="ESPECIE")
        else:
            PT.lancar_desistencia(con, tid, motivo="Pedido do apresentante",
                                  agora=f"{QUARTA}T10:00:00")
    assert PT.titulo(con, tid)["situacao"] == "INTIMADO"


def test_art_936_retirada_depois_do_protesto_ou_sem_pedido_escrito_e_recusada(con):
    """Arts. 935 e 936: a retirada (desistência) cabe ANTES da lavratura, a
    requerimento escrito do apresentante."""
    tid = intimado(con, "NT-A")
    with pytest.raises(PT.ProtestoError, match="motivo"):
        PT.lancar_desistencia(con, tid, motivo="", agora=f"{QUARTA}T10:00:00")
    outro = protestado(con, "NT-B")
    with pytest.raises(PT.ProtestoError, match="antes do protesto"):
        PT.lancar_desistencia(con, outro, motivo="Pedido do apresentante",
                              agora=f"{SEXTA}T16:00:00")


def test_art_938_revogada_a_sustacao_protesta_sem_nova_intimacao(con):
    """Art. 938 (e art. 913, IV): revogada a sustação, não há nova intimação, e o
    protesto se lavra no primeiro dia útil seguinte ao recebimento."""
    import protesto_triduo as TRI
    tid = intimado(con)
    PT.lancar_sustacao(con, tid, juizo="Vara Única de Cidade Exemplo",
                       processo="0000001-00.2026.8.10.0000",
                       agora=f"{QUARTA}T09:00:00")
    PT.lancar_revogacao_sustacao(con, tid, agora=f"{SEXTA}T09:00:00",
                                 recebido_em=SEXTA)
    assert [s["id"] for s in PT.sustacao_revogada(con, hoje=SEXTA)] == [tid]
    # sem lançar outra intimação, e no dia útil seguinte ao recebimento: no prazo
    protestar(con, tid, dia=SEGUNDA_SEGUINTE, conferir_triduo=True)
    intimacoes = [a for a in PT.atos_do(con, tid) if a["tipo"] == "INTIMACAO"]
    assert len(intimacoes) == 1
    ato = next(a for a in PT.atos_do(con, tid) if a["tipo"] == "PROTESTO")
    assert json.loads(ato["detalhe_json"])["triduo"]["situacao"] == TRI.NO_PRAZO


def test_art_939_ordem_de_sustacao_sem_juizo_e_processo_e_recusada(con):
    """Arts. 937 e 939: a ordem judicial se cumpre e se arquiva — sem o juízo e o
    número do processo não há o que arquivar nem a quem pedir autorização."""
    tid = intimado(con)
    with pytest.raises(PT.ProtestoError, match="juízo e o número do processo"):
        PT.lancar_sustacao(con, tid, juizo="Vara Única", processo="",
                           agora=f"{QUARTA}T09:00:00")


# ============================================ Seção VIII — averbações e cancelamento


def test_art_940_averbacao_de_retificacao_nao_sela_nem_cobra():
    """Art. 940: a averbação de retificação de erro material se faz de ofício e
    não são devidos emolumentos."""
    import protesto_averbacao as PAV
    import protesto_selo_previo as PSP
    assert PAV.TIPO in PSP.ATOS_SEM_SELO_PROPRIO


def test_art_943_cancelamento_por_motivo_diverso_do_pagamento_sem_ordem_e_recusado(con):
    """Art. 943: o cancelamento fundado em motivo diverso do pagamento só se faz
    por ordem judicial — «erro do apresentante» não é hipótese."""
    tid = protestado(con)
    with pytest.raises(PT.ProtestoError, match="desconhecida"):
        PT.lancar_cancelamento(con, tid, hipotese="ERRO_DO_APRESENTANTE",
                               fundamento="O apresentante disse que errou o valor",
                               agora=f"{SEGUNDA_SEGUINTE}T10:00:00")
    assert PT.titulo(con, tid)["situacao"] == "PROTESTADO"


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 942, § 2º: o cancelamento pela anuência do credor se lavra sem "
    "a declaração anexada nem a identificação do anuente e a firma reconhecida; "
    "basta escrever o fundamento"))
def test_art_942_p2_cancelamento_por_anuencia_sem_a_declaracao_e_recusado(con):
    """Art. 942, § 2º: a anuência é firmada pelo credor originário (ou
    endossatário), com identificação completa e firma reconhecida."""
    tid = protestado(con)
    with pytest.raises(PT.ProtestoError, match=r"(?i)anu[êe]ncia|firma|declara"):
        PT.lancar_cancelamento(con, tid, hipotese="ANUENCIA_CREDOR",
                               fundamento="Devedor disse que pagou ao credor",
                               agora=f"{SEGUNDA_SEGUINTE}T10:00:00")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 943, par. único: o cancelamento por ordem judicial se lavra sem "
    "identificar o juízo, o processo e o trânsito em julgado (a sustação exige "
    "juízo e processo; o cancelamento, não)"))
def test_art_943_p_unico_cancelamento_por_ordem_sem_identificar_a_ordem_e_recusado(con):
    """Art. 943, par. único: o cancelamento judicial se instrui com certidão do
    juízo, com o teor da decisão e o trânsito em julgado."""
    tid = protestado(con)
    with pytest.raises(PT.ProtestoError, match=r"(?i)ju[íi]zo|processo|tr[âa]nsito"):
        PT.lancar_cancelamento(con, tid, hipotese="ORDEM_JUDICIAL",
                               fundamento="Mandado recebido no balcão hoje",
                               agora=f"{SEGUNDA_SEGUINTE}T10:00:00")


def test_art_944_e_948_certidao_a_terceiro_nao_traz_protesto_cancelado(con):
    """Arts. 944 e 948 (e art. 950): a certidão não inclui o registro cujo
    cancelamento foi averbado, salvo requerimento escrito do devedor ou ordem
    judicial; o protesto em pé sai a quem pedir."""
    import protesto_certidao as PC
    tid = protestado(con)
    doc = cpf_ficticio()
    assert [a["titulo_id"] for a in PC.buscar(con, documento=doc)] == [tid]
    PT.lancar_cancelamento(con, tid, hipotese="PAGAMENTO",
                           fundamento="Título original quitado apresentado",
                           agora=f"{SEGUNDA_SEGUINTE}T10:00:00")
    assert PC.buscar(con, documento=doc) == []
    assert PC.tipo_para(PC.buscar(con, documento=doc)) == "NEGATIVA"
    com = PC.buscar(con, documento=doc, autorizacao="DEVEDOR_ESCRITO")
    assert [a["cancelado"] for a in com] == [True]


def test_art_934_certidao_nao_traz_titulo_pago_antes_do_protesto(con):
    """Art. 934: não se fornecem certidões a terceiros de pagamentos efetuados
    ou títulos retirados antes da lavratura do protesto."""
    import protesto_certidao as PC
    pago = cadastrar(con, "NT-P")
    apontar(con, pago)
    pagar(con, pago, valor_pago="1.000,00", forma_pagamento="ESPECIE")
    retirado = intimado(con, "NT-R")
    PT.lancar_desistencia(con, retirado, motivo="Pedido do apresentante",
                          agora=f"{QUARTA}T10:00:00")
    assert PC.buscar(con, documento=cpf_ficticio()) == []


def test_art_946_protesto_cancelado_nao_se_restabelece_pelo_balcao(con):
    """Art. 946: o protesto cancelado só se restabelece por ordem judicial — não
    há caminho que o lavre de novo ou o descancele pela ficha."""
    tid = protestado(con)
    PT.lancar_cancelamento(con, tid, hipotese="PAGAMENTO",
                           fundamento="Título original quitado apresentado",
                           agora=f"{SEGUNDA_SEGUINTE}T10:00:00")
    with pytest.raises(PT.ProtestoError):
        protestar(con, tid, dia=SEGUNDA_SEGUINTE)
    with pytest.raises(PT.ProtestoError):
        PT.lancar_cancelamento(con, tid, hipotese="PAGAMENTO",
                               fundamento="Segundo cancelamento por engano",
                               agora=f"{SEGUNDA_SEGUINTE}T11:00:00")
    assert PT.titulo(con, tid)["situacao"] == "CANCELADO"


# ============================================= Seção IX — disposições especiais


def _entidade(con, **mudar) -> int:
    import protesto_relacao as REL
    kw = {"nome": "ENTIDADE DE PROTEÇÃO AO CRÉDITO EXEMPLO",
          "documento": cnpj_ficticio("445556660001"), "canal": next(iter(REL.CANAIS)),
          "habilitacao": "Pedido de habilitação nº 1/2026",
          "habilitada_em": "2026-10-01", "agora": f"{SEGUNDA}T08:00:00"}
    kw.update(mudar)
    return REL.habilitar_entidade(con, **kw)


def test_art_949_p1_entidade_sem_habilitacao_previa_nao_se_cadastra(con):
    """Art. 949, § 1º: as entidades interessadas na certidão diária em relação
    devem habilitar-se previamente."""
    import protesto_relacao as REL
    with pytest.raises(REL.RelacaoError, match="habilitação"):
        _entidade(con, habilitacao="")


def test_art_949_p3_entidade_suspensa_nao_recebe_a_relacao(con):
    """Art. 949, § 3º: descumprido o sigilo, o tabelião suspende o fornecimento
    das certidões à entidade."""
    import protesto_relacao as REL
    ent = _entidade(con)
    REL.suspender_entidade(con, ent, motivo="Divulgou protesto já cancelado",
                           agora=f"{SEGUNDA}T09:00:00")
    with pytest.raises(REL.RelacaoError, match="suspenso"):
        REL.gerar_relacao(con, dia=SEGUNDA, entidade_id=ent, hoje=TERCA,
                          agora=f"{TERCA}T08:00:00", sv=SV)
