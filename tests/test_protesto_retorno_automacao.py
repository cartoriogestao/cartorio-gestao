"""O RETORNO À CRA GERADO SOZINHO, SÓ COM ATO SELADO — PR012, fase 2 (PR7), 04/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina só conta: nenhum arquivo nasce;
      - ligada, gera o retorno (e o andamento em par) só com o ato SELADO; o
        sem selo fica na fila, e a rodada diz que ficou;
      - o arquivo NÃO vai à CRA: fica esperando «Enviar à CRA»;
      - se identifica como robô na auditoria, e a rodada seguinte não repete;
      - não gera em dia sem expediente;
      - a recusa de regra não grava nada, o passo fica FALHOU e a rodada é aviso;
      - o rascunho da automação, não enviado, devolve os atos à fila, e a rotina
        não o refaz no mesmo dia; o arquivo gerado por gente continua sem essa saída;
      - a tela mostra o botão de devolver no rascunho da automação;
      - o prazo do ato é 11h30 do dia útil seguinte;
      - o processo nasce no catálogo com o teto de fábrica.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import automacao_processos as PROC  # noqa: E402
import protesto as PT  # noqa: E402
import protesto_passos as PP  # noqa: E402
import protesto_retorno as PRE  # noqa: E402
import protesto_retorno_automacao as PRA  # noqa: E402
from bd_nativo import banco  # noqa: E402
from prova_de_intimacao import juntar_prova  # noqa: E402

#: Sexta, 04/12/2026, 09:00 — o protesto de quinta vence hoje às 11h30.
AGORA = datetime(2026, 12, 4, 9, 0)
LAVRADO = "2026-12-03T15:00:00"
SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
SELO = "PROTIT000000ABCDEF0GHIJK00"


@pytest.fixture
def casa(cg_casa):
    db = cg_casa["db"]
    # O robô responde pelo responsável das rotinas: sem ADMIN, a auditoria
    # acusa «sem mandante».
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    return cg_casa


def _protestado(db, numero: str, *, selo: str | None = SELO,
                apresentante: str = "001") -> int:
    """Um título da CRA até o protesto; com `selo`, o protesto selado."""
    with db.transaction() as con:
        dados = {
            "apresentante_codigo": apresentante, "apresentante_nome": "BANCO EXEMPLO",
            "especie": "DMI", "numero_titulo": numero, "nosso_numero": f"NN{numero}",
            "data_emissao": "2026-10-05", "data_vencimento": "2026-11-05",
            "valor": "1.200,00", "saldo": "1.310,45",
            "praca_protesto": "CIDADE EXEMPLO", "motivo_protesto": "1",
            "cedente": {"nome": "LOJA EXEMPLO LTDA", "documento": "00000017000149"},
            "devedores": [{"nome": "FULANO DE TAL", "CPF": "04785512388",
                           "enderecos": [{"endereco": "RUA EXEMPLO, 10",
                                          "bairro": "CENTRO", "cidade": "Cidade Exemplo",
                                          "uf": "MA"}]}],
        }
        tid = PT.cadastrar_titulo(con, dados, origem="CRA",
                                  origem_chave=f"lote:{numero}", agora=LAVRADO)
        PT.lancar_apontamento(con, tid, sv=SV, agora=LAVRADO, data_extenso="x")
        PT.lancar_intimacao(con, tid, modo="PESSOAL", agora=LAVRADO)
        juntar_prova(con, tid)
        PT.lancar_protesto(con, tid, sv=SV, agora=LAVRADO, data_extenso="x")
        if selo:
            banco(con).escrever(
                "UPDATE pt_atos SET selo=%s WHERE titulo_id=%s AND tipo='PROTESTO'",
                (selo, tid))
    return tid


def _ctx(db, tmp_path, *, pode_agir=True, agora=AGORA, teto=PRA.TETO_DE_FABRICA):
    parametros = {} if teto is None else {PP.PARAMETRO_DO_TETO: teto}
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PRA.CODIGO, "parametros": parametros,
                                   "pode_agir": pode_agir})


def _retornos(db) -> list[dict]:
    with db.connect() as con:
        return [dict(r) for r in banco(con).ler(
            "SELECT id, tipo, gerado_por, cra_enviado_em, titulos FROM pt_retornos "
            "ORDER BY id")]


def _retorno_do_protesto(db, tid: int):
    with db.connect() as con:
        return banco(con).valor(
            "SELECT retorno_id FROM pt_atos WHERE titulo_id=%s AND tipo='PROTESTO'", (tid,))


def test_desligada_so_conta(casa, tmp_path):
    db = casa["db"]
    _protestado(db, "7001/1")
    _protestado(db, "7002/1", selo=None)
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "1 ato(s) selado(s)" in r["relato"] and "1 ato(s) sem selo" in r["relato"]
    assert r["acoes"] == [] and _retornos(db) == []


def test_ligada_gera_so_o_selado_e_nao_envia(casa, tmp_path):
    db = casa["db"]
    selado = _protestado(db, "7001/1")
    sem_selo = _protestado(db, "7002/1", selo=None)
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path))
    [acao] = r["acoes"]
    assert acao["apresentante"] == "001" and acao["atos"] == 1
    assert _retorno_do_protesto(db, selado) == acao["retorno_id"]
    assert _retorno_do_protesto(db, sem_selo) is None
    arquivos = {x["tipo"]: x for x in _retornos(db)}
    assert set(arquivos) == {"SDTBFORTP", "SDTBFOAND"}
    for x in arquivos.values():
        # NADA SAI DA CASA: o arquivo espera o «Enviar à CRA» do escrevente.
        assert x["gerado_por"] == PRE.GERADO_PELA_AUTOMACAO and x["cra_enviado_em"] is None
    assert arquivos["SDTBFORTP"]["titulos"] == 1
    assert r["situacao"] == "AVISO" and "Enviar à CRA" in r["relato"]
    assert "1 ato(s) sem selo ficaram na fila" in r["relato"]
    with db.connect() as con:
        bd = banco(con)
        passo = PP.ler(con, PP.chave_de_operacao(
            PRA.PASSO, None, PRA._versao("001", AGORA.date().isoformat(),
                                         [{"ato_id": bd.valor(
                                             "SELECT id FROM pt_atos WHERE titulo_id=%s "
                                             "AND tipo='PROTESTO'", (selado,))}])))
        assert passo["situacao"] == PP.FEITO
        audit = bd.um("SELECT agente, a_mando_de FROM audit_logs "
                      "WHERE action='PROTESTO_RETORNO'")
        assert audit["agente"] == PRA.AGENTE and audit["a_mando_de"]
    # A rodada seguinte não tem selado para gerar: só o sem selo, que espera.
    de_novo = PRA.gerar_os_retornos(_ctx(db, tmp_path, agora=AGORA.replace(minute=30)))
    assert de_novo["acoes"] == [] and len(_retornos(db)) == 2
    assert de_novo["situacao"] == "AVISO" and "sem selo" in de_novo["relato"]


def test_o_selo_que_chega_depois_entra_no_arquivo_seguinte(casa, tmp_path):
    db = casa["db"]
    _protestado(db, "7001/1")
    depois = _protestado(db, "7002/1", selo=None)
    PRA.gerar_os_retornos(_ctx(db, tmp_path))
    with db.transaction() as con:
        banco(con).escrever(
            "UPDATE pt_atos SET selo=%s WHERE titulo_id=%s AND tipo='PROTESTO'",
            (SELO.replace("ABC", "XYZ"), depois))
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path, agora=AGORA.replace(minute=30)))
    [acao] = r["acoes"]
    assert acao["atos"] == 1 and _retorno_do_protesto(db, depois) == acao["retorno_id"]


def test_nao_gera_em_dia_sem_expediente(casa, tmp_path):
    db = casa["db"]
    _protestado(db, "7001/1")
    sabado = datetime(2026, 12, 5, 9, 0)
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path, agora=sabado))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"]
    assert _retornos(db) == []


def test_sem_nada_na_fila_e_ok(casa, tmp_path):
    r = PRA.gerar_os_retornos(_ctx(casa["db"], tmp_path))
    assert r["situacao"] == "OK" and r["acoes"] == []


def test_so_sem_selo_avisa_e_nao_gera(casa, tmp_path):
    db = casa["db"]
    _protestado(db, "7002/1", selo=None)
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path))
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    assert "sem selo" in r["relato"] and "vencem hoje" in r["relato"]
    assert _retornos(db) == []


def test_a_recusa_de_regra_nao_grava_nada_e_e_aviso(casa, tmp_path):
    # Apresentante sem a letra da posição 566 conhecida: `montar` recusa.
    db = casa["db"]
    tid = _protestado(db, "7003/1", apresentante="ZZZ")
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path))
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    assert "Não gerado(s): apresentante ZZZ" in r["relato"]
    assert _retornos(db) == [] and _retorno_do_protesto(db, tid) is None
    with db.connect() as con:
        assert banco(con).valor(
            "SELECT situacao FROM pt_passos WHERE processo=%s", (PRA.CODIGO,)) == PP.FALHOU


def test_o_rascunho_da_automacao_devolve_e_nao_se_refaz_no_dia(casa, tmp_path):
    db = casa["db"]
    tid = _protestado(db, "7001/1")
    [acao] = PRA.gerar_os_retornos(_ctx(db, tmp_path))["acoes"]
    with db.transaction() as con:
        assert PRE.e_rascunho_da_automacao(PRE.retorno(con, acao["retorno_id"]))
        d = PRE.devolver_atos_do_recusado(con, acao["retorno_id"],
                                          agora="2026-12-04T09:10:00", usuario="escrevente")
    assert d["atos"] and _retorno_do_protesto(db, tid) is None
    # O MESMO ARQUIVO NÃO SE REFAZ NO MESMO DIA: quem devolveu gera à mão.
    r = PRA.gerar_os_retornos(_ctx(db, tmp_path, agora=AGORA.replace(minute=30)))
    assert r["acoes"] == [] and "Não gerado(s)" in r["relato"]
    with db.transaction() as con:
        humano = PRE.gerar(con, apresentante_codigo="001", dia="2026-12-04",
                           agora="2026-12-04T09:40:00", usuario="escrevente")
        # O ARQUIVO DE GENTE, NÃO ENVIADO, CONTINUA SEGURANDO (29/10/2026).
        assert not PRE.e_rascunho_da_automacao(PRE.retorno(con, humano["retorno_id"]))
        with pytest.raises(PRE.RetornoNaoRecusadoError):
            PRE.devolver_atos_do_recusado(con, humano["retorno_id"],
                                          agora="2026-12-04T09:41:00")


def test_a_tela_mostra_o_rascunho_da_automacao(cg_casa_logada, tmp_path):
    db = cg_casa_logada["db"]
    _protestado(db, "7001/1")
    PRA.gerar_os_retornos(_ctx(db, tmp_path))
    html = cg_casa_logada["c"].get("/protesto/retornos").get_data(as_text=True)
    assert "data-rascunho-da-automacao" in html
    assert "Devolver os atos à fila" in html


def test_o_prazo_e_11h30_do_dia_util_seguinte():
    # Sexta → segunda; a véspera de feriado pula o feriado.
    assert PRA.prazo_do_ato("2026-12-04T16:00:00", set()) == datetime(2026, 12, 7, 11, 30)
    feriado = {datetime(2026, 12, 8).date()}
    assert PRA.prazo_do_ato("2026-12-07", feriado) == datetime(2026, 12, 9, 11, 30)


def test_o_processo_nasce_no_catalogo_com_o_teto(casa):
    [semente] = [s for s in PROC.sementes_de_outros_modulos() if s["codigo"] == PRA.CODIGO]
    assert semente["alvo"] == "protesto_retorno_automacao:gerar_os_retornos"
    assert semente["parametros"] == {PP.PARAMETRO_DO_TETO: PRA.TETO_DE_FABRICA}
    assert semente["setor"] == "PROTESTO"
