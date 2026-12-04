"""
O TÍTULO COM MAIS DE UM DEVEDOR É UM TÍTULO SÓ (T049, ordem do titular, 04/12/2026).

A CRA manda uma linha por devedor (posição 297, t22). Desde 30/10/2026 o CG cria
um `pt_titulos` por linha e liga o seguinte ao primeiro (`controle_devedor`,
`titulo_principal_id`). Os atos saíam em dobro. O desenho do T049 («caminho B»):

    - cada devedor tem o seu aviso e a sua intimação, mas o 17.2 e o selo saem
      uma vez por protocolo;
    - o protesto é um: um lugar no Livro, um 17.1, um selo, um instrumento com
      todos os devedores e um devido. O devedor seguinte fica com a CÓPIA do ato;
    - pagamento, desistência e cancelamento valem para o título todo; lançados
      direto no devedor seguinte, são recusados;
    - o par do E-Ofício sem ligação se reconhece pelo protocolo, o número e o
      nosso número; depois do SQL que o liga, continua o mesmo grupo.

SÓ DADO FICTÍCIO: documentos de zeros, «DEVEDOR UM/DOIS», protocolo do dia de
teste (2612040001).
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste  # noqa: E402
from prova_de_intimacao import juntar_prova  # noqa: E402

import protesto as PT                            # noqa: E402
import protesto_arquivo as PA                    # noqa: E402
import protesto_aviso as PAV                     # noqa: E402
import protesto_grupo as PG                      # noqa: E402
import protesto_instrumento as PI                # noqa: E402
import protesto_posteriori as POST               # noqa: E402
import protesto_remessa as PRM                   # noqa: E402
import protesto_selo_intimacao as PSI            # noqa: E402
from bd_nativo import banco                      # noqa: E402
from nucleo_schema import init_nucleo_schema     # noqa: E402
from pt_schema import init_pt_schema             # noqa: E402

AGORA = "2026-12-04T09:00:00"
HOJE = "2026-12-04"
PROTOCOLO = "2612040001"
EXTENSO = "quatro dias do mês de dezembro do ano de dois mil e vinte e seis"
SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
CONFIGURACAO = (("ibge_uf", "12"), ("ibge_municipio", "34567"),
                ("ibge_cartorio", "3"))
DOC_UM = "00000000000"
DOC_DOIS = "00000000000191"

EXEMPLO = (Path(__file__).parent / "cra_remessa_exemplo.txt").read_bytes().decode("latin-1")
_LINHAS = [x for x in EXEMPLO.replace("\r\n", "\n").split("\n") if x.strip()]
CABECALHO = _LINHAS[0]
TITULO = next(x for x in _LINHAS if x[:1] == "1")
RODAPE = _LINHAS[-1]


def _trocar(linha: str, nome: str, valor: str) -> str:
    campo = next(c for c in PA.TITULO_NA_REMESSA if c.nome == nome)
    return (linha[:campo.inicio - 1] + valor.ljust(campo.tamanho)[:campo.tamanho]
            + linha[campo.fim:])


def _linha(controle: str, documento: str, nome: str) -> str:
    linha = _trocar(TITULO, "motivo_do_protesto", controle)
    linha = _trocar(linha, "devedor_documento", documento)
    return _trocar(linha, "devedor_nome", nome)


def _arquivo(*linhas: str) -> bytes:
    numeradas = [x[:596] + f"{i:04d}" for i, x in enumerate(linhas, start=2)]
    return "\r\n".join([CABECALHO, *numeradas, RODAPE]).encode("latin-1")


DOIS_DEVEDORES = _arquivo(_linha("1", DOC_UM, "DEVEDOR UM"),
                          _linha("2", DOC_DOIS, "DEVEDOR DOIS"))
UM_DEVEDOR = _arquivo(_linha("1", DOC_UM, "DEVEDOR UM"))
DOCUMENTO_REPETIDO = _arquivo(_linha("1", DOC_UM, "DEVEDOR UM"),
                              _linha("2", DOC_UM, "DEVEDOR UM"))


@pytest.fixture()
def con():
    c = conexao_de_teste()
    c.row_factory = sqlite3.Row
    init_nucleo_schema(c)
    init_pt_schema(c)
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT)")
    c.executemany("INSERT OR REPLACE INTO settings VALUES (?, ?)", CONFIGURACAO)
    yield c
    c.close()


def receber(con, conteudo=DOIS_DEVEDORES):
    return PRM.receber(con, conteudo, agora=AGORA, data_extenso=EXTENSO, sv=SV)


def titulos(con) -> list:
    return con.execute("SELECT * FROM pt_titulos ORDER BY id").fetchall()


def _atos(con, tid, tipo) -> list:
    return con.execute("SELECT * FROM pt_atos WHERE titulo_id=? AND tipo=? "
                       "ORDER BY id", (tid, tipo)).fetchall()


def _intimar(con, *tids) -> list[dict]:
    feitos = []
    for tid in tids:
        feitos.append(PT.lancar_intimacao(con, tid, modo="PESSOAL", agora=AGORA))
        juntar_prova(con, tid)
    return feitos


def _protestar(con, tid) -> dict:
    return PT.lancar_protesto(con, tid, sv=SV, agora=AGORA, data_extenso=EXTENSO)


def _sem_ligacao(con, a, b) -> None:
    """O par como o E-Ofício o deixou: mesmo protocolo, nenhuma ligação, e a
    marca da carga do acervo (`tbAvisoProtesto:*`)."""
    con.execute("UPDATE pt_titulos SET titulo_principal_id=NULL, "
                "controle_devedor=NULL WHERE id IN (?, ?)", (a, b))
    for tid in (a, b):
        con.execute("UPDATE pt_titulos SET origem_chave=? WHERE id=?",
                    (f"tbAvisoProtesto:9000{tid}", tid))
    con.execute("UPDATE pt_atos SET ato_principal_id=NULL WHERE titulo_id=?", (b,))


def _ligar_como_o_sql_do_titular(con, a, b) -> None:
    con.execute("UPDATE pt_titulos SET controle_devedor='1' WHERE id=?", (a,))
    con.execute("UPDATE pt_titulos SET controle_devedor='2', titulo_principal_id=? "
                "WHERE id=?", (a, b))


# ------------------------------------------------------------- o par de hoje


def test_o_par_tem_um_protocolo_e_cada_devedor_o_seu_aviso(con):
    receber(con)
    a, b = titulos(con)
    assert a["protocolo"] == b["protocolo"] == PROTOCOLO
    g = PG.grupo(con, b["id"])
    assert g["por"] == PG.LIGACAO and g["principal_id"] == a["id"]
    assert g["e_acessorio"] and not PG.grupo(con, a["id"])["e_acessorio"]
    # A fila dos avisos: os dois devedores, o seguinte marcado.
    fila = {x["titulo_id"]: x for x in PAV._apontados(con)}
    assert set(fila) == {a["id"], b["id"]}
    assert fila[a["id"]]["acessorio_de"] is None
    assert fila[b["id"]]["acessorio_de"] == a["id"]


def test_cada_devedor_e_intimado_e_o_172_sai_uma_vez(con):
    receber(con)
    a, b = titulos(con)
    primeira, segunda = _intimar(con, a["id"], b["id"])
    assert primeira["sem_selo_proprio"] is False
    assert segunda["sem_selo_proprio"] is True
    assert segunda["item_no_ato"] == primeira["ato_id"]
    ia, ib = _atos(con, a["id"], "INTIMACAO")[0], _atos(con, b["id"], "INTIMACAO")[0]
    assert ia["ato_principal_id"] is None
    assert ib["ato_principal_id"] == ia["id"]
    # A fila do selo da intimação mostra o ato com o item, e só ele.
    na_fila = [x["ato_id"] for x in PSI._ler_sem_selo(banco(con), None)]
    assert na_fila == [ia["id"]]


def test_o_protesto_e_um_com_a_copia_no_mesmo_lugar(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    feito = _protestar(con, a["id"])
    assert feito["acessorios"] == [b["id"]] and len(feito["copias"]) == 1
    pa, pb = _atos(con, a["id"], "PROTESTO")[0], _atos(con, b["id"], "PROTESTO")[0]
    assert pb["ato_principal_id"] == pa["id"] and pa["ato_principal_id"] is None
    for coluna in ("livro_id", "folha", "verso", "numero_ordem", "rotulo", "teor"):
        assert pa[coluna] == pb[coluna]
    # Um lugar no Livro de Protesto: o do apontamento (1) e o do protesto (1).
    assert con.execute("SELECT COUNT(*) n FROM nu_lugares WHERE tabela='pt_atos'"
                       ).fetchone()["n"] == 2
    assert [t["situacao"] for t in titulos(con)] == ["PROTESTADO", "PROTESTADO"]
    # A fila do selo do protesto só vê o ato do principal.
    import protesto_selo_em_lote as PSL
    assert [x["ato_id"] for x in PSL._ler_sem_selo(banco(con), None)] == [pa["id"]]


def test_o_protesto_no_seguinte_e_recusado_e_nada_se_lanca(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    with pytest.raises(PT.ProtestoError, match="devedor seguinte"):
        _protestar(con, b["id"])
    assert not _atos(con, b["id"], "PROTESTO")


def test_o_protesto_espera_a_intimacao_do_seguinte(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"])
    with pytest.raises(PT.ProtestoError, match="intime-o antes"):
        _protestar(con, a["id"])


def test_a_fila_do_protesto_mostra_o_titulo_uma_vez_com_os_dois(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    fila = PT.esperando_protesto(con, hoje=HOJE)
    assert [x["id"] for x in fila] == [a["id"]]
    assert [d["documento_numero"] for d in fila[0]["devedores"]] == [DOC_UM.zfill(14), DOC_DOIS]


def test_o_instrumento_e_um_com_os_dois_devedores(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    _protestar(con, a["id"])
    nomes = [d["nome"] for d in PI.dados(con, a["id"])["devedores"]]
    assert nomes == ["DEVEDOR UM", "DEVEDOR DOIS"]
    with pytest.raises(PI.InstrumentoError, match="devedor seguinte"):
        PI.emitir(con, b["id"], serventia="SERVENTIA DE TESTE", agora=AGORA)
    assert PI.contagens(con)["protestos"] == 1
    fila = [x["titulo_id"] for x in PI.a_entregar(con)]
    assert fila == [a["id"]]


def test_o_devido_e_um_e_fica_no_principal(con, monkeypatch):
    receber(con)
    a, b = titulos(con)
    _, segunda = _intimar(con, a["id"], b["id"])
    monkeypatch.setattr(POST.AS, "calcular_custas",
                        lambda *_a, **_k: {"total_centavos": 100, "descricao": "item"})
    POST.diferir(con, titulo_id=b["id"], ato_id=segunda["ato_id"],
                 tipo_ato="INTIMACAO", itens=[{"servico": 1}],
                 data_do_ato=HOJE, agora=AGORA)
    assert [d["titulo_id"] for d in POST.pendentes(con, a["id"])] == [a["id"]]
    assert not POST.pendentes(con, b["id"])
    # O devido anulado pela correção do titular fica CANCELADO e não se cobra.
    con.execute("UPDATE pt_emolumentos_diferidos SET situacao='CANCELADO'")
    assert not POST.pendentes(con, a["id"])


# ------------------------------------------------------ o grupo segue junto


def test_o_pagamento_do_principal_quita_o_seguinte(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    feito = PT.lancar_pagamento(con, a["id"], sv=SV, agora=AGORA,
                                data_extenso=EXTENSO, valor_pago="100.00")
    assert feito["acessorios"] == [b["id"]]
    assert [t["situacao"] for t in titulos(con)] == ["PAGO", "PAGO"]
    copia = _atos(con, b["id"], "PAGAMENTO")[0]
    assert copia["ato_principal_id"] == feito["ato_id"]


def test_o_pagamento_no_seguinte_e_recusado(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    with pytest.raises(PT.ProtestoError, match="ficha do título principal"):
        PT.lancar_pagamento(con, b["id"], sv=SV, agora=AGORA, data_extenso=EXTENSO)
    assert [t["situacao"] for t in titulos(con)] == ["INTIMADO", "INTIMADO"]


def test_a_desistencia_do_principal_vale_para_o_seguinte(con):
    receber(con)
    a, b = titulos(con)
    PT.lancar_desistencia(con, a["id"], motivo="Pedido do apresentante", agora=AGORA)
    assert [t["situacao"] for t in titulos(con)] == ["DESISTIDO", "DESISTIDO"]
    with pytest.raises(PT.ProtestoError, match="devedor seguinte"):
        PT.lancar_desistencia(con, b["id"], motivo="Pedido do apresentante",
                              agora=AGORA)


def test_o_cancelamento_do_principal_vale_para_o_seguinte(con):
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    _protestar(con, a["id"])
    with pytest.raises(PT.ProtestoError, match="devedor seguinte"):
        PT.lancar_cancelamento(con, b["id"], hipotese="PAGAMENTO",
                               fundamento="Título apresentado com a prova da quitação.",
                               agora=AGORA)
    PT.lancar_cancelamento(con, a["id"], hipotese="PAGAMENTO",
                           fundamento="Título apresentado com a prova da quitação.",
                           agora=AGORA)
    assert [t["situacao"] for t in titulos(con)] == ["CANCELADO", "CANCELADO"]


# ------------------------------------------------- o par do E-Ofício sem ligação


def test_o_par_sem_ligacao_se_reconhece_pelo_protocolo_numero_e_nosso_numero(con):
    receber(con)
    a, b = titulos(con)
    _sem_ligacao(con, a["id"], b["id"])
    g = PG.grupo(con, b["id"])
    assert g["por"] == PG.PROTOCOLO
    assert (g["principal_id"], g["acessorios"]) == (a["id"], [b["id"]])
    assert PG.acessorios_entre(con, [a["id"], b["id"]]) == {b["id"]: a["id"]}
    _intimar(con, a["id"], b["id"])
    with pytest.raises(PT.ProtestoError, match="devedor seguinte"):
        _protestar(con, b["id"])
    assert _protestar(con, a["id"])["acessorios"] == [b["id"]]


def test_o_par_ligado_depois_pelo_sql_continua_o_mesmo_grupo(con):
    receber(con)
    a, b = titulos(con)
    _sem_ligacao(con, a["id"], b["id"])
    antes = PG.grupo(con, b["id"])
    _ligar_como_o_sql_do_titular(con, a["id"], b["id"])
    depois = PG.grupo(con, b["id"])
    assert depois["por"] == PG.LIGACAO
    assert (antes["principal_id"], antes["acessorios"]) == (
        depois["principal_id"], depois["acessorios"])


def test_o_par_sem_ligacao_recebido_por_este_sistema_nao_se_agrupa(con):
    """A reserva é só do acervo do E-Ofício: o protocolo repetido de títulos
    recebidos aqui é outro caso (`protesto_retorno`) e continua como era."""
    receber(con)
    a, b = titulos(con)
    con.execute("UPDATE pt_titulos SET titulo_principal_id=NULL, "
                "controle_devedor=NULL WHERE id IN (?, ?)", (a["id"], b["id"]))
    assert PG.grupo(con, a["id"]) is None and PG.grupo(con, b["id"]) is None
    assert PG.acessorios_entre(con, [a["id"], b["id"]]) == {}


def test_outro_titulo_com_o_mesmo_protocolo_e_outro_numero_nao_entra(con):
    receber(con)
    a, b = titulos(con)
    _sem_ligacao(con, a["id"], b["id"])
    con.execute("UPDATE pt_titulos SET numero_titulo='OUTRO' WHERE id=?", (b["id"],))
    assert PG.grupo(con, a["id"]) is None and PG.grupo(con, b["id"]) is None


# ----------------------------------------------------- o documento repetido


def test_a_remessa_com_o_documento_repetido_avisa_na_importacao(con):
    lote = PRM.conferir(con, DOCUMENTO_REPETIDO)["lotes"][0]
    primeira, segunda = lote["titulos"]
    assert segunda["principal"] == primeira["sequencial"]
    assert "repete o documento" in segunda["aviso_devedor"]
    assert lote["avisados"] >= 1
    assert any("repete o documento" in x for x in lote["achados"])
    receber(con, DOCUMENTO_REPETIDO)
    a, b = titulos(con)
    assert b["titulo_principal_id"] == a["id"]
    # A mesma pessoa aparece uma vez no que o protesto nomeia.
    assert [d["documento_numero"] for d in PG.devedores(con, a["id"])] == [DOC_UM.zfill(14)]


# ------------------------------------------------- o título de um devedor


def test_o_titulo_de_um_devedor_segue_como_antes(con):
    receber(con, UM_DEVEDOR)
    (a,) = titulos(con)
    assert PG.grupo(con, a["id"]) is None
    (intimacao,) = _intimar(con, a["id"])
    assert intimacao["sem_selo_proprio"] is False
    assert "item_no_ato" not in intimacao
    feito = _protestar(con, a["id"])
    assert feito["acessorios"] == [] and feito["copias"] == []
    assert _atos(con, a["id"], "PROTESTO")[0]["ato_principal_id"] is None
    assert [d["nome"] for d in PI.dados(con, a["id"])["devedores"]] == ["DEVEDOR UM"]
    assert [x["titulo_id"] for x in PI.a_entregar(con)] == [a["id"]]


def test_a_rota_nao_cobra_nem_sela_a_intimacao_sem_o_item():
    rota = (RAIZ / "atribuicoes_web.py").read_text(encoding="utf-8")
    assert "sem_selo_proprio" in rota and "desfazer_copias" in rota


# ------------------------------------------- PIX e boleto: só no principal
#
# Revisão independente do #696, achado 1: o PIX registrado na ficha do devedor
# seguinte travava o título (o pagamento no principal dizia «não é deste
# título», e o protesto era recusado pelo PIX do seguinte).

AFIRMACAO_DO_PIX = ("Afirmo, sob minha responsabilidade, que o crédito de R$ 100,00 "
                    "entrou em 03/12/2026 na conta corrente da serventia, conferida "
                    "no extrato do banco de ensaio")


def _registrar_pix(con, tid, tmp_path):
    import protesto_pix as PIX
    from prova_de_intimacao import garantir_anexos
    garantir_anexos(con)
    return PIX.registrar(con, tid, valor="100,00", data_pix="2026-12-03",
                         nome="comprovante.pdf",
                         conteudo=b"%PDF-1.4\n% comprovante de ensaio\n",
                         pasta_de_arquivos=tmp_path, agora=AGORA,
                         usuario="CARLA EXEMPLO")


def test_o_pix_na_ficha_do_seguinte_e_recusado_e_manda_ao_principal(con, tmp_path):
    import protesto_pix as PIX
    receber(con)
    a, b = titulos(con)
    with pytest.raises(PIX.PixError, match="ficha do título principal"):
        _registrar_pix(con, b["id"], tmp_path)
    assert con.execute("SELECT COUNT(*) n FROM pt_pix").fetchone()["n"] == 0


def test_o_pix_no_principal_paga_o_grupo(con, tmp_path):
    import protesto_pix as PIX
    receber(con)
    a, b = titulos(con)
    _intimar(con, a["id"], b["id"])
    r = _registrar_pix(con, a["id"], tmp_path)
    PIX.confirmar_a_mao(con, r["pix_id"], papel="MANAGER", usuario="BEATRIZ EXEMPLO",
                        usuario_id=None, por_robo=False, afirmo=True,
                        afirmacao=AFIRMACAO_DO_PIX, credito_data="2026-12-03",
                        conta="Banco de ensaio, ag. 0001, cc 1", agora=AGORA)
    feito = PT.lancar_pagamento(con, a["id"], sv=SV, agora=AGORA,
                                data_extenso=EXTENSO, forma_pagamento="PIX",
                                pix_id=r["pix_id"])
    assert feito["acessorios"] == [b["id"]]
    assert [t["situacao"] for t in titulos(con)] == ["PAGO", "PAGO"]
    assert _atos(con, b["id"], "PAGAMENTO")[0]["ato_principal_id"] == feito["ato_id"]


def test_o_credito_do_banco_casa_com_o_principal_e_nao_com_o_seguinte(con):
    import protesto_pix as PIX
    from datetime import date
    receber(con)
    a, b = titulos(con)
    em_aberto = PIX.titulos_em_aberto(con, hoje=date(2026, 12, 4))
    assert [t["id"] for t in em_aberto] == [a["id"]]
    # O documento do devedor seguinte também casa com o principal.
    assert {d["documento"] for d in em_aberto[0]["devedores"]} == {
        DOC_UM.zfill(14), DOC_DOIS}


def test_o_boleto_na_ficha_do_seguinte_e_recusado(con):
    import protesto_boleto as PB
    receber(con)
    a, b = titulos(con)
    porque = PB._porque_nao(banco(con), dict(b), hoje=HOJE)
    assert "devedor seguinte" in porque and "ficha do título principal" in porque
    assert "devedor seguinte" not in PB._porque_nao(banco(con), dict(a), hoje=HOJE)


def test_a_baixa_do_boleto_do_seguinte_vira_pendencia_e_nao_paga(con):
    import protesto_boleto as PB
    import protesto_integracoes as INTEG
    receber(con)
    a, b = titulos(con)
    PB.init_pt_boleto_schema(con)
    con.execute("""INSERT INTO pt_boletos(titulo_id, ambiente, provedor, identificador,
                       situacao, valor_titulo_centavos, emolumentos_centavos,
                       valor_centavos, vencimento, nosso_numero, emitido_em)
                   VALUES (?, ?, 'BANCO_DE_ENSAIO', 'ENSAIO-1', 'EMITIDO', 10000, 0,
                           10000, '2026-12-09', '000123', ?)""",
                (b["id"], INTEG.PRODUCAO, AGORA))
    liq = {"evento_id": "EV-1", "nosso_numero": "000123", "valor": 10000,
           "pago_em": "2026-12-04"}
    with pytest.raises(PB.BoletoDominioError, match="ficha do título principal"):
        PB._assentar(con, liq, cfg={"ambiente": INTEG.PRODUCAO,
                                    "provedor": "BANCO_DE_ENSAIO"},
                     sv=SV, data_extenso=EXTENSO, quem="", agora=AGORA)
    assert [t["situacao"] for t in titulos(con)] == ["APONTADO", "APONTADO"]


# ------------------------------------------ a desistência da CRA (M10)


def test_a_desistencia_da_cra_vai_ao_principal_mesmo_quando_o_seguinte_vem_antes(con):
    """A ligação manda, e não a ordem dos ids: o arquivo de desistência da CRA
    lista os títulos do protocolo pelo id, e aqui o devedor seguinte é o
    primeiro da lista. A desistência se lança uma vez, no principal."""
    import protesto_desistencia as DS
    exemplo = (Path(__file__).parent / "cra_desistencia_exemplo.txt").read_bytes()
    pedido = DS.conferir(con, exemplo)["titulos"][0]
    receber(con)
    seguinte, principal = titulos(con)
    con.execute("UPDATE pt_titulos SET protocolo=?, numero_titulo=? WHERE id IN (?, ?)",
                (pedido["protocolo"], pedido["numero_do_titulo"],
                 seguinte["id"], principal["id"]))
    con.execute("UPDATE pt_titulos SET titulo_principal_id=NULL, controle_devedor='1' "
                "WHERE id=?", (principal["id"],))
    con.execute("UPDATE pt_titulos SET titulo_principal_id=?, controle_devedor='2' "
                "WHERE id=?", (principal["id"], seguinte["id"]))
    r = DS.aplicar(con, exemplo, protocolos=[pedido["protocolo"]], agora=AGORA)
    assert len(r["aplicados"]) == 1 and not r["recusados"]
    [ato] = _atos(con, principal["id"], "DESISTENCIA")
    assert ato["ato_principal_id"] is None
    [copia] = _atos(con, seguinte["id"], "DESISTENCIA")
    assert copia["ato_principal_id"] == ato["id"]
    assert [t["situacao"] for t in titulos(con)] == ["DESISTIDO", "DESISTIDO"]


# ------------------------------- a intimação com o item tornada sem efeito


def test_a_intimacao_com_o_item_sem_efeito_passa_o_item_ao_seguinte(con):
    receber(con)
    a, b = titulos(con)
    primeira, segunda = _intimar(con, a["id"], b["id"])
    con.execute("UPDATE pt_atos SET cancelado=1 WHERE id=?", (primeira["ato_id"],))
    # A do seguinte passa a levar o 17.2 (entra na fila do selo da intimação),
    # e a nova intimação do principal aponta para ela: o 17.2 continua um só.
    na_fila = [x["ato_id"] for x in PSI._ler_sem_selo(banco(con), None)]
    assert na_fila == [segunda["ato_id"]]
    nova = PT.lancar_intimacao(con, a["id"], modo="PESSOAL", agora=AGORA)
    assert nova["sem_selo_proprio"] and nova["item_no_ato"] == segunda["ato_id"]
