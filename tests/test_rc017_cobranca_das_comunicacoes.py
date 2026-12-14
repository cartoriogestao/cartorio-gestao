"""RC017 — toda comunicação devida do RCPN é cobrada até a baixa ou a dispensa.

    «pode seguir como está, mas tem que garantir que as pendências sejam
     cobradas» — o titular, 06/12/2026

O QUE ESTES TESTES GUARDAM, OBRIGAÇÃO POR OBRIGAÇÃO
    * NASCE: o ato devido vira achado do gestor, com prazo;
    * VENCE: passado o prazo, o achado é VENCIDO;
    * APARECE: a regra vai ao despacho e à checklist (TI_ADMIN), sem tarefa;
    * SÓ SAI COM BAIXA OU DISPENSA: o achado que apenas some da conferência
      fica aberto (`gestor_conferencia.segue_devida`); a dispensa exige motivo.

    E O PROTOCOLO CONTINUA COMO ESTAVA: onde é opcional (FUNAI, IBGE), continua;
    a baixa sem ele aparece contada no painel das comunicações. O que passou a
    ser exigido é o MEIO (e a data, nos óbitos do mês).
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import gestor_conferencia as GC                                  # noqa: E402
import gestor_destino as GDS                                     # noqa: E402
import gestor_envios as GE                                       # noqa: E402
import gestor_rcpn as GRC                                        # noqa: E402
import gestor_rotina as GR                                       # noqa: E402
import ibge_geracao as IBGE                                      # noqa: E402
import rc_anotacao as RA                                         # noqa: E402
import rc_comunicacoes as CM                                     # noqa: E402
import rc_funai as FUNAI                                         # noqa: E402
import rc_obrigacoes as OBRIG                                    # noqa: E402
import rc_paternidade as RP                                      # noqa: E402
from gestor_schema import init_gestor_schema                     # noqa: E402

AGORA = "2026-12-06T08:00:00"
HOJE = date(2026, 12, 6)


@pytest.fixture()
def casa(cg_casa):
    con = sqlite3.connect(cg_casa["banco"])
    con.row_factory = sqlite3.Row
    init_gestor_schema(con)
    con.commit()
    yield {"con": con, "db": cg_casa["db"]}
    con.close()


def _assento(con, *, especie="NASCIMENTO", numero=100, nome="FULANO DE TAL",
             data_ato="2026-11-20T10:00:00", origem="MANUAL", situacao="ATIVO",
             cor=None) -> int:
    serie = {"NASCIMENTO": "RC_A", "CASAMENTO": "RC_B", "OBITO": "RC_C"}[especie]
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato, data_fato,
               situacao, origem, origem_chave, criado_em, cor_raca)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (serie, especie, numero, nome, data_ato, data_ato[:10], situacao, origem,
         f"t:{especie}:{numero}:{origem}", AGORA, cor))
    con.commit()
    return int(cur.lastrowid)


def _ato(con, assento_id, *, tipo="AVERBACAO", data_ato="2026-11-20T10:00:00",
         origem="MANUAL") -> int:
    cur = con.execute(
        """INSERT INTO rc_atos (assento_id, tipo, data_ato, teor, origem, criado_em)
           VALUES (?,?,?,?,?,?)""",
        (assento_id, tipo, data_ato, "Averbação de teste.", origem, AGORA))
    con.commit()
    return int(cur.lastrowid)


def _incluido(con, assento_id, *, enviado_em="2026-10-01") -> None:
    """A inclusão do assento no SIRC registrada (RC017-B): sem ela, a alteração
    espera a carga do acervo e não é cobrada."""
    GE.registrar(con, "SIRC", protocolo="SIRC-INCLUSAO-1", registrado_por="mario",
                 referencias=[f"rc_assentos:{assento_id}"], enviado_em=enviado_em)


def _aberto(con, chave) -> dict | None:
    r = con.execute("SELECT * FROM ge_achados WHERE chave = ? AND resolvido_em IS NULL",
                    (chave,)).fetchone()
    return dict(r) if r else None


def _gravar(con, achados, hoje=HOJE):
    with con:
        return GR.gravar_achados(con, achados, hoje)


# ================================================ SIRC: ato sobre o acervo

def test_alteracao_sobre_assento_do_acervo_nasce_e_vence(casa):
    con = casa["con"]
    velho = _assento(con, numero=1234, nome="DO LIVRO ANTIGO", data_ato="1985-03-04",
                     origem="ARQUIVO")
    _incluido(con, velho)
    _ato(con, velho, data_ato="2026-11-20T10:00:00")
    _ato(con, velho, tipo="ANOTACAO", data_ato="2026-11-25T10:00:00")
    achados = GC.regra_sirc_alteracao_do_acervo(con, HOJE)
    assert [a["chave"] for a in achados] == [f"SIRC:rc_atos:{velho}:2026-11-25"]
    a = achados[0]
    assert a["regra"] == "SIRC_ALTERACAO_ACERVO"
    assert a["gravidade"] == "VENCIDO"
    assert a["prazo"] == "2026-11-23"          # 1 dia útil do ato mais antigo
    # a regra do ato novo continua sem ele, e a remessa do dia também
    assert velho not in {int(x["chave"].split(":")[2]) for x in GC.regra_sirc(con, HOJE)}


def test_alteracao_do_acervo_antes_do_corte_ou_do_proprio_acervo_nao_nasce(casa):
    con = casa["con"]
    velho = _assento(con, numero=1, origem="IMPORTACAO", data_ato="1990-01-01")
    _ato(con, velho, data_ato="2026-09-01T10:00:00")              # antes do corte
    _ato(con, velho, data_ato="1995-05-05", origem="IMPORTACAO")  # veio do livro
    cancelado = _assento(con, numero=2, origem="ARQUIVO", data_ato="1990-01-01",
                         situacao="CANCELADO")
    _incluido(con, velho)
    _incluido(con, cancelado)
    _ato(con, cancelado, data_ato="2026-11-20T10:00:00")
    assert GC.regra_sirc_alteracao_do_acervo(con, HOJE) == []


def test_alteracao_do_acervo_so_sai_com_envio_ou_dispensa(casa):
    con = casa["con"]
    velho = _assento(con, numero=1234, origem="ARQUIVO", data_ato="1985-03-04")
    _incluido(con, velho)
    _ato(con, velho, data_ato="2026-11-20T10:00:00")
    chave = f"SIRC:rc_atos:{velho}:2026-11-20"
    _gravar(con, GC.regra_sirc_alteracao_do_acervo(con, HOJE))
    assert _aberto(con, chave)
    # some da conferência sem baixa: segue aberto, com a nota
    r = _gravar(con, [])
    assert r["sem_baixa"] == 1 and r["resolvidos"] == 0
    assert GC.NOTA_SEM_BAIXA in _aberto(con, chave)["detalhe"]
    # vai à tela de Envios às Centrais, como SIRC
    assert chave in {i["chave"] for i in GE.pendentes(con)}
    with pytest.raises(GE.EnvioError):
        GE.dispensar_pelas_chaves(con, [chave], motivo="não", registrado_por="mario")
    GE.dispensar_pelas_chaves(con, [chave], registrado_por="mario",
                              motivo="Averbação de CPF: o titular decidiu que não vai ao SIRC.")
    assert GC.regra_sirc_alteracao_do_acervo(con, HOJE) == []
    _gravar(con, GC.regra_sirc_alteracao_do_acervo(con, HOJE))
    assert _aberto(con, chave) is None
    linha = con.execute("SELECT situacao, protocolo, mensagem FROM ge_envios "
                        "WHERE referencia = ?", (chave[5:],)).fetchone()
    assert linha["situacao"] == "DISPENSADO" and linha["protocolo"] is None
    assert "titular decidiu" in linha["mensagem"]


def test_averbacao_nova_depois_do_envio_cobra_de_novo(casa):
    con = casa["con"]
    velho = _assento(con, numero=1234, origem="ARQUIVO", data_ato="1985-03-04")
    _incluido(con, velho)
    _ato(con, velho, data_ato="2026-11-20T10:00:00")
    GE.registrar(con, "SIRC", protocolo="SIRC-123", registrado_por="mario",
                 referencias=[f"rc_atos:{velho}:2026-11-20"], enviado_em="2026-11-21")
    assert GC.regra_sirc_alteracao_do_acervo(con, HOJE) == []
    _ato(con, velho, data_ato="2026-12-01T10:00:00")
    novo = GC.regra_sirc_alteracao_do_acervo(con, HOJE)
    assert [a["chave"] for a in novo] == [f"SIRC:rc_atos:{velho}:2026-12-01"]
    assert novo[0]["prazo"] == "2026-12-02"
    linhas = {x["chave"]: x for x in OBRIG.painel(con, hoje=HOJE.isoformat())}
    assert linhas["SIRC"]["alteracoes_do_acervo"] == 1


# ================================================ averiguação de paternidade

def _termo(con, assento_id, *, assinado=False):
    con.execute(
        """INSERT INTO rc_termos_paternidade (assento_id, tipo, teor, hash_teor,
               criado_em, assinado_anexo_id)
           VALUES (?,?,?,?,?,?)""",
        (assento_id, RP.ALEGACAO, "Termo de teste.", "0" * 64, AGORA,
         1 if assinado else None))
    con.commit()


def test_remessa_da_averiguacao_nasce_vence_e_sai_com_a_remessa(casa):
    con = casa["con"]
    aid = _assento(con, numero=500, data_ato="2026-11-20T10:00:00")
    _termo(con, aid)
    chave = f"RCPN_AVERIG:rc_assentos:{aid}"
    a = GC.regra_averiguacao_remessa(con, HOJE)
    assert [x["chave"] for x in a] == [chave]
    assert a[0]["prazo"] == "2026-12-20" and a[0]["gravidade"] == "PRAZO"
    assert "via ASSINADA" in a[0]["detalhe"]
    assert GC.regra_averiguacao_remessa(con, date(2026, 12, 21))[0]["gravidade"] == "VENCIDO"
    _gravar(con, a)
    assert _gravar(con, [])["sem_baixa"] == 1          # sumir não é remeter
    con.execute("UPDATE rc_termos_paternidade SET remetido_em = ?, remessa_processo = ? "
                "WHERE assento_id = ?", ("2026-12-05", "0800000-00.2026.8.10.0000", aid))
    con.commit()
    assert GC.regra_averiguacao_remessa(con, HOJE) == []
    _gravar(con, [])
    assert _aberto(con, chave) is None


def test_termo_negativo_nao_se_remete(casa):
    con = casa["con"]
    aid = _assento(con, numero=501)
    con.execute("""INSERT INTO rc_termos_paternidade (assento_id, tipo, teor, hash_teor,
                       criado_em) VALUES (?,?,?,?,?)""",
                (aid, RP.NEGATIVO, "Termo.", "0" * 64, AGORA))
    con.commit()
    assert GC.regra_averiguacao_remessa(con, HOJE) == []


# ================================================ CRC

def test_crc_que_some_sem_lote_segue_aberta_e_sai_com_a_dispensa(casa):
    con = casa["con"]
    aid = _assento(con, numero=600, data_ato="2026-11-20T10:00:00")
    chave = f"CRC:rc_assentos:{aid}"
    a = GC.regra_crc(con, HOJE)
    assert [x["chave"] for x in a] == [chave] and a[0]["gravidade"] == "VENCIDO"
    _gravar(con, a)
    assert _gravar(con, [])["sem_baixa"] == 1
    GE.dispensar_pelas_chaves(con, [chave], registrado_por="mario",
                              motivo="Subiu pela CRC no lote do acervo, conferido no portal.")
    assert GC.regra_crc(con, HOJE) == []
    _gravar(con, GC.regra_crc(con, HOJE))
    assert _aberto(con, chave) is None


def test_crc_sai_com_o_lote_registrado(casa):
    import crc_envios
    con = casa["con"]
    aid = _assento(con, numero=601, data_ato="2026-11-20T10:00:00")
    _gravar(con, GC.regra_crc(con, HOJE))
    with con:
        crc_envios.registrar_envio(con, [aid], agora=AGORA, por="mario", canal="MANUAL",
                                   nota="protocolo CRC 999")
    _gravar(con, GC.regra_crc(con, HOJE))
    assert _aberto(con, f"CRC:rc_assentos:{aid}") is None


# ================================================ SIRC registro e cancelamento

def test_sirc_do_ato_novo_que_some_sem_envio_segue_aberto(casa):
    con = casa["con"]
    aid = _assento(con, numero=700, data_ato="2026-11-20T10:00:00")
    a = GC.regra_sirc(con, HOJE)
    chave = a[0]["chave"]
    _gravar(con, a)
    assert _gravar(con, [])["sem_baixa"] == 1
    assert _aberto(con, chave)["gravidade"] == "VENCIDO"
    GE.registrar(con, "SIRC", protocolo="SIRC-9", registrado_por="mario",
                 referencias=[chave[5:]])
    _gravar(con, [])
    assert _aberto(con, chave) is None
    # e o assento cancelado sai do SIRC do registro (o cancelamento é outra regra)
    outro = _assento(con, numero=701, data_ato="2026-11-20T10:00:00")
    b = [x for x in GC.regra_sirc(con, HOJE) if f":{outro}:" in x["chave"]]
    _gravar(con, b)
    con.execute("UPDATE rc_assentos SET situacao='CANCELADO' WHERE id = ?", (outro,))
    con.commit()
    _gravar(con, [])
    assert _aberto(con, b[0]["chave"]) is None


def test_cancelamento_no_sirc_ganha_prazo_da_averbacao(casa):
    con = casa["con"]
    aid = _assento(con, numero=800, data_ato="2026-11-10T10:00:00", situacao="CANCELADO")
    _ato(con, aid, data_ato="2026-11-20T10:00:00")
    a = [x for x in GC.regra_sirc_cancelamentos(con, HOJE)
         if x["chave"] == f"SIRC_CANC:rc_assentos:{aid}"]
    assert a and a[0]["prazo"] == "2026-11-23" and a[0]["gravidade"] == "VENCIDO"


# ================================================ óbitos do mês e IBGE

def test_obito_do_mes_so_fecha_com_registro(casa):
    con = casa["con"]
    _assento(con, especie="OBITO", numero=900, data_ato="2026-10-15T10:00:00")
    achados = [a for a in GC.regra_obitos_do_mes(con, HOJE)
               if a["chave"] == "OBITO_TRE:2026-10"]
    assert achados and achados[0]["gravidade"] == "VENCIDO"
    _gravar(con, achados)
    assert _gravar(con, [])["sem_baixa"] == 1
    GE.registrar(con, "OBITO_TRE", protocolo="INFODIP-1", registrado_por="mario",
                 competencia="2026-10", canal="PORTAL")
    _gravar(con, [])
    assert _aberto(con, "OBITO_TRE:2026-10") is None


def test_comunicacao_de_obito_exige_meio_e_data(casa):
    con = casa["con"]
    _assento(con, especie="OBITO", numero=901, data_ato="2026-10-15T10:00:00")
    with con:
        CM.declarar_mes(con, "2026-10", agora=AGORA)
    cid = int(con.execute("SELECT id FROM rc_comunicacoes WHERE destino='RECEITA'")
              .fetchone()[0])
    serventia = {"nome": "Serventia de Teste", "cidade": "Cidade Exemplo", "uf": "MA"}
    for canal, quando, frase in (("", "2026-11-05", "por onde"),
                                 ("OFICIO", "", "data")):
        with pytest.raises(CM.ComunicacaoError) as erro:
            with con:
                CM.registrar_envio(con, cid, canal=canal, protocolo="OF-1", quando=quando,
                                   agora=AGORA, serventia=serventia)
        assert frase in str(erro.value)


def test_ibge_de_2026_nao_sai_da_conta_em_2028(casa):
    con = casa["con"]
    chaves = {a["chave"] for a in GC.regra_ibge(con, date(2028, 2, 1))}
    assert "IBGE:2026-T3" in chaves and "IBGE:2026-T4" in chaves


def test_ibge_so_fecha_com_a_entrega(casa):
    con = casa["con"]
    _gravar(con, [a for a in GC.regra_ibge(con, HOJE) if a["chave"] == "IBGE:2026-T3"])
    assert _gravar(con, [])["sem_baixa"] == 1
    with con:
        IBGE.registrar_entrega(con, ano=2026, trimestre=3, teor="ABC", quantos=1,
                               agora=AGORA, por="mario", canal="IBGE Coleta")
    _gravar(con, [])
    assert _aberto(con, "IBGE:2026-T3") is None


# ================================================ anotações (art. 106 / 367)

def test_anotacao_some_sem_baixa_segue_e_sai_com_a_dispensa(casa):
    con = casa["con"]
    aid = _assento(con, especie="OBITO", numero=950, data_ato="2026-11-20T10:00:00")
    cur = con.execute("INSERT INTO rc_anotacoes (assento_id, especie_alvo, situacao, "
                      "criado_em) VALUES (?, 'NASCIMENTO', 'PENDENTE', ?)", (aid, AGORA))
    con.commit()
    nid = int(cur.lastrowid)
    achados = GRC.conferir_anotacoes(con, HOJE)
    chave = f"RCPN_ANOT:rc_assentos:{aid}:{nid}"
    assert [a["chave"] for a in achados] == [chave]
    assert achados[0]["gravidade"] == "VENCIDO"
    _gravar(con, achados)
    assert _gravar(con, [])["sem_baixa"] == 1
    with con:
        RA.dispensar(con, nid, motivo="Não há assento anterior nesta nem em outra serventia.",
                     agora=AGORA, usuario="mario")
    _gravar(con, [])
    assert _aberto(con, chave) is None


# ================================================ FUNAI: meio obrigatório

def test_funai_exige_o_meio_e_a_baixa_sem_protocolo_aparece_no_painel(casa):
    con = casa["con"]
    aid = _assento(con, numero=960, cor="Indígena", data_ato="2026-11-20T10:00:00")
    with pytest.raises(FUNAI.FunaiError) as erro:
        with con:
            FUNAI.registrar_envio(con, aid, agora=AGORA, por="mario", teor="Ofício")
    assert "por onde" in str(erro.value)
    with con:
        FUNAI.registrar_envio(con, aid, agora=AGORA, por="mario", teor="Ofício",
                              canal="Malote")
    linhas = {x["chave"]: x for x in OBRIG.painel(con, hoje=HOJE.isoformat())}
    assert linhas["FUNAI"]["sem_protocolo"] == 1
    assert linhas["SIRC"]["sem_protocolo"] == 0
    assert OBRIG.baixas_sem_protocolo(con, "IBGE") == 0


def test_ibge_exige_o_meio(casa):
    con = casa["con"]
    with pytest.raises(ValueError) as erro:
        with con:
            IBGE.registrar_entrega(con, ano=2026, trimestre=3, teor="ABC", quantos=1,
                                   agora=AGORA, por="mario")
    assert "por onde" in str(erro.value)


# ================================================ aparece, sem tarefa

REGRAS_NOVAS = ("SIRC_ALTERACAO_ACERVO", "RCPN_AVERIGUACAO_REMESSA",
                "RCPN_ALTERACAO_PRENOME")


def test_as_regras_novas_vao_ao_despacho_e_a_checklist_sem_tarefa():
    nomes = {n for n, _ in GC.REGRAS}
    for regra in REGRAS_NOVAS:
        assert regra in nomes
        assert regra in GR.REGRAS_DAS_CENTRAIS              # seção 5 do despacho
        assert GDS.destino(regra) == GDS.TI_ADMIN           # checklist do dia
        assert not GDS.abre_tarefa(regra, {"VENCIDO"})      # nunca vira tarefa
        assert regra in GR.ROTULOS
        assert regra in GC.REGRAS_QUE_SO_FECHAM_COM_BAIXA


def test_o_despacho_conta_a_alteracao_do_acervo(casa):
    con = casa["con"]
    velho = _assento(con, numero=1234, origem="ARQUIVO", data_ato="1985-03-04")
    _incluido(con, velho)
    _ato(con, velho, data_ato="2026-11-20T10:00:00")
    _gravar(con, GC.regra_sirc_alteracao_do_acervo(con, HOJE))
    texto = GR.despacho_do_oficial(con, HOJE, {}, None)
    assert GR.ROTULOS["SIRC_ALTERACAO_ACERVO"] + ": 1" in texto


def test_regra_fora_da_lista_fecha_como_antes(casa):
    con = casa["con"]
    _gravar(con, [GC._achado("DISCO:x", "DISCO", "ATENCAO", "TI", "Disco")])
    r = _gravar(con, [])
    assert r["resolvidos"] == 1 and r["sem_baixa"] == 0


# ================================================ alteração de prenome (PR 728)

def test_alteracao_de_prenome_vira_achado_quando_o_procedimento_existe(casa):
    RAP = pytest.importorskip("rc_alteracao_prenome")
    con = casa["con"]
    if not hasattr(RAP, "pendentes"):
        pytest.skip("procedimento da RC015 ainda não instalado")
    from bd_nativo import banco
    if not banco(con).tem_tabela("rc_alteracoes_prenome"):
        pytest.skip("tabela da RC015 ausente nesta base")
    aid = _assento(con, numero=970, data_ato="1990-01-01", origem="ARQUIVO")
    ato = _ato(con, aid, data_ato="2026-11-20T10:00:00")
    cur = con.execute(
        """INSERT INTO rc_alteracoes_prenome (ato_id, assento_id, hipotese, origem,
               registrada_em, sem_passaporte) VALUES (?,?,?,?,?,1)""",
        (ato, aid, "ART56", "LANCAMENTO", AGORA))
    con.commit()
    alt = int(cur.lastrowid)
    achados = GC.regra_alteracao_prenome(con, HOJE)
    assert achados and all(a["regra"] == "RCPN_ALTERACAO_PRENOME" for a in achados)
    assert all(a["gravidade"] == "VENCIDO" for a in achados)
    _gravar(con, achados)
    assert _gravar(con, [])["sem_baixa"] == len(achados)
    destino = achados[0]["chave"].split(":")[3]
    with con:
        RAP.registrar_envio(con, alt, destino, situacao=RAP.DISPENSADA,
                            motivo="A pessoa já atualizou o documento no órgão.",
                            agora=AGORA, usuario="mario")
    _gravar(con, [])
    assert _aberto(con, achados[0]["chave"]) is None
