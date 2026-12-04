"""O controle do Auditus (A028) — o que foi lançado no Auditus da COGEX e o que falta.

O QUE ESTES TESTES PROVAM
    - a competência só entra na forma da casa (AAAA-MM, AAAA-Tn, AAAA);
    - o que se cobra: o mês a partir do mês seguinte, o trimestre a partir do
      seguinte, a LGPD no próprio ano e desde 2024;
    - a lista colada do Auditus vira competência, data e status — e o nome e o
      CPF de quem cadastrou não passam;
    - registrar guarda o MESMO PDF, com o SHA-256, e recusa o que não é PDF;
    - a conferência colada não apaga o PDF que a tela guardou antes;
    - «dispensado» exige o porquê;
    - o painel mostra o que falta e o que está indeferido;
    - a tela abre, grava com auditoria, e o AUDITOR vê mas não grava.

Tudo aqui é fictício: a serventia, a pessoa e os números.
"""
from __future__ import annotations

import hashlib
import io
import re
import sys
from datetime import date
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import auditus_controle as AU  # noqa: E402
import banco_pg  # noqa: E402
from bd_nativo import banco  # noqa: E402

so_no_postgres = pytest.mark.skipif(
    not banco_pg.ativo(), reason="módulo nativo: precisa do PostgreSQL (CG_PG_DSN)")

SENHA = "Senha#12345"
AGORA = "2026-12-04 13:30:00"
PDF = b"%PDF-1.4\n% recibo ficticio\n%%EOF\n"

# A lista como sai do Auditus ao copiar a tabela: serventia, ano, mês, quem
# cadastrou (nome e CPF fictícios), data e status. Cabeçalho e rodapé no meio.
LISTA_MENSAL = """Serventia\tAno\tMês\tUsuário\tData de Cadastro\tStatus
Ofício Único de Cidade Exemplo\t2026\tOutubro\tFULANO EXEMPLO (000.000.001-91)\t04/12/2026 13:25\tAberto
Ofício Único de Cidade Exemplo\t2026\tSetembro\tFULANO EXEMPLO (000.000.001-91)\t24/10/2026 09:10\tRegular
Ofício Único de Cidade Exemplo\t2025\tDezembro\tFULANO EXEMPLO (000.000.001-91)\t15/01/2026\tIndeferido
Exibindo 1 a 3 de 3 registros
"""

LISTA_TRIMESTRAL = """Serventia\tTrimestre\tAno\tUsuário\tData\tStatus
Ofício Único de Cidade Exemplo\t3º Trimestre\t2026\tFULANO EXEMPLO\t10/10/2026\tDeferido
Ofício Único de Cidade Exemplo\t3º Trimestre\t2025\tFULANO EXEMPLO\t09/10/2025\tIndeferido
"""


# ------------------------------------------------------------ sem banco

@pytest.mark.parametrize("per,entrada,saida", [
    (AU.MENSAL, "2026-10", "2026-10"), (AU.TRIMESTRAL, "2026-t3", "2026-T3"),
    (AU.ANUAL, " 2025 ", "2025"),
])
def test_competencia_na_forma_da_casa(per, entrada, saida):
    assert AU.validar_competencia(per, entrada) == saida


@pytest.mark.parametrize("per,entrada", [
    (AU.MENSAL, "2026-13"), (AU.MENSAL, "10/2026"), (AU.TRIMESTRAL, "2026-T5"),
    (AU.ANUAL, "26"), (AU.MENSAL, ""),
])
def test_competencia_fora_da_forma_e_recusada(per, entrada):
    with pytest.raises(AU.AuditusError, match="fora do formato"):
        AU.validar_competencia(per, entrada)


def test_o_mes_se_cobra_a_partir_do_mes_seguinte():
    ob = AU.POR_CODIGO["MONITORAMENTO_DOI"]
    cobradas = AU.competencias_cobradas(ob, date(2026, 12, 4), "2026-09")
    assert cobradas == ["2026-09", "2026-10", "2026-11"]


def test_o_trimestre_se_cobra_no_trimestre_seguinte():
    ob = AU.POR_CODIGO["CERTIDOES_FISCAIS"]
    assert AU.competencias_cobradas(ob, date(2026, 12, 4), "2026-01") == [
        "2026-T1", "2026-T2", "2026-T3"]


def test_a_lgpd_se_cobra_no_ano_e_desde_2024():
    ob = AU.POR_CODIGO["LGPD"]
    assert AU.competencias_cobradas(ob, date(2026, 12, 4), "2026-01") == [
        "2024", "2025", "2026"]


def test_o_anual_com_atraso_espera_o_ano_seguinte():
    ob = AU.POR_CODIGO["COAF"]
    assert AU.competencias_cobradas(ob, date(2026, 12, 4), "2025-01") == ["2025"]


def test_rotulos():
    assert AU.rotulo(AU.POR_CODIGO["FUNDO_SREI"], "2026-10") == "outubro/2026"
    assert AU.rotulo(AU.POR_CODIGO["CERTIDOES_FISCAIS"], "2026-T3") == "3º trimestre/2026"
    assert AU.rotulo(AU.POR_CODIGO["LGPD"], "2025") == "2025"


def test_a_lista_mensal_colada_vira_competencia_data_e_status():
    lidas = AU.ler_lista_do_auditus("MONITORAMENTO_DOI", LISTA_MENSAL)
    assert lidas == [
        {"competencia": "2025-12", "cadastrado_no_auditus_em": "2026-01-15",
         "status_auditus": "Indeferido"},
        {"competencia": "2026-09", "cadastrado_no_auditus_em": "2026-10-24T09:10",
         "status_auditus": "Regular"},
        {"competencia": "2026-10", "cadastrado_no_auditus_em": "2026-12-04T13:25",
         "status_auditus": "Aberto"},
    ]


def test_nome_e_cpf_de_quem_cadastrou_nao_passam():
    texto = repr(AU.ler_lista_do_auditus("MONITORAMENTO_DOI", LISTA_MENSAL))
    assert "FULANO" not in texto and "000.000.001-91" not in texto


def test_a_lista_trimestral_pega_o_ano_depois_do_trimestre():
    lidas = AU.ler_lista_do_auditus("CERTIDOES_FISCAIS", LISTA_TRIMESTRAL)
    assert [(r["competencia"], r["status_auditus"]) for r in lidas] == [
        ("2025-T3", "Indeferido"), ("2026-T3", "Deferido")]


def test_obrigacao_desconhecida_e_recusada():
    with pytest.raises(AU.AuditusError, match="desconhecida"):
        AU.ler_lista_do_auditus("INVENTADA", LISTA_MENSAL)


# ------------------------------------------------------------ com banco

@pytest.fixture
def con():
    from banco_de_teste import conexao_de_teste
    c = conexao_de_teste()
    AU.init_schema(c)
    yield c
    c.close()


@so_no_postgres
def test_registrar_guarda_o_mesmo_pdf_com_o_sha(con, tmp_path):
    novo = AU.registrar(con, "MONITORAMENTO_DOI", "2026-10", agora=AGORA, usuario_id=1,
                        status_auditus="Aberto", cadastrado_no_auditus_em="2026-12-04T13:25",
                        arquivo=("DOI-Web_outubro_2026.pdf", PDF), pasta=tmp_path)
    r = banco(con).um("SELECT * FROM au_envios WHERE id=%s", (novo,))
    assert r["arquivo_sha256"] == hashlib.sha256(PDF).hexdigest()
    assert Path(r["arquivo_caminho"]).read_bytes() == PDF
    assert Path(r["arquivo_caminho"]).is_relative_to(tmp_path / "monitoramento_doi" / "2026-10")


@so_no_postgres
def test_o_que_nao_e_pdf_e_recusado(con, tmp_path):
    with pytest.raises(AU.AuditusError, match="só aceita PDF"):
        AU.registrar(con, "FUNDO_SREI", "2026-10", agora=AGORA,
                     arquivo=("comprovante.png", b"\x89PNG..."), pasta=tmp_path)
    assert banco(con).valor("SELECT count(*) FROM au_envios") == 0


@so_no_postgres
def test_dispensado_exige_o_porque(con):
    with pytest.raises(AU.AuditusError, match="por que"):
        AU.registrar(con, "FUNDO_RTDPJ", "2026-10", agora=AGORA, situacao=AU.DISPENSADO)
    AU.registrar(con, "FUNDO_RTDPJ", "2026-10", agora=AGORA, situacao=AU.DISPENSADO,
                 observacao="mês sem ato (fictício)")
    assert banco(con).valor("SELECT situacao FROM au_envios") == AU.DISPENSADO


@so_no_postgres
def test_a_conferencia_nao_apaga_o_pdf_guardado(con, tmp_path):
    AU.registrar(con, "MONITORAMENTO_DOI", "2026-10", agora=AGORA,
                 arquivo=("doi.pdf", PDF), pasta=tmp_path)
    lidas = AU.conferir(con, "MONITORAMENTO_DOI", LISTA_MENSAL, agora=AGORA)
    assert len(lidas) == 3
    r = banco(con).um("SELECT * FROM au_envios WHERE competencia='2026-10'")
    assert r["arquivo_sha256"] == hashlib.sha256(PDF).hexdigest()
    assert r["status_auditus"] == "Aberto"
    assert banco(con).valor("SELECT count(*) FROM au_envios") == 3


@so_no_postgres
def test_texto_sem_linha_da_lista_e_recusado(con):
    with pytest.raises(AU.AuditusError, match="Não achei linha"):
        AU.conferir(con, "MONITORAMENTO_DOI", "Nenhum registro encontrado", agora=AGORA)


@so_no_postgres
def test_o_painel_mostra_o_que_falta_e_o_indeferido(con):
    AU.conferir(con, "MONITORAMENTO_DOI", LISTA_MENSAL, agora=AGORA)
    item = next(p for p in AU.painel(con, date(2026, 12, 4), "2026-09")
                if p["codigo"] == "MONITORAMENTO_DOI")
    assert [f["competencia"] for f in item["faltam"]] == ["2026-11"]
    assert [p["competencia"] for p in item["problemas"]] == ["2025-12"]
    assert item["lancados"][0]["competencia"] == "2026-10"


# ------------------------------------------------------------ a tela

def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


@so_no_postgres
def test_a_tela_abre_e_grava_com_auditoria(cg_casa_logada):
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    r = c.get("/administrativo/auditus")
    assert r.status_code == 200
    html = r.get_data(as_text=True)
    assert "Monitoramento de Sistemas Obrigatórios" in html
    r = c.post("/administrativo/auditus/lancamento", data={
        "csrf_token": _token(html), "obrigacao": "MONITORAMENTO_DOI",
        "competencia": "2026-10", "situacao": "ENVIADO", "status_auditus": "Aberto",
        "arquivo": (io.BytesIO(PDF), "doi-outubro.pdf"),
    }, content_type="multipart/form-data")
    assert r.status_code == 302
    with db.connect() as con:
        linha = banco(con).um("SELECT * FROM au_envios WHERE competencia='2026-10'")
        assert linha and linha["arquivo_sha256"] == hashlib.sha256(PDF).hexdigest()
        assert banco(con).valor(
            "SELECT count(*) FROM audit_logs WHERE action='AUDITUS_LANCAMENTO_REGISTRADO'") == 1
    r = c.get(f"/administrativo/auditus/{linha['id']}/arquivo")
    assert r.status_code == 200 and r.data == PDF


@so_no_postgres
def test_o_auditor_ve_mas_nao_grava(cg_casa):
    from conftest import cg_login
    c, db = cg_casa["c"], cg_casa["db"]
    db.create_user("auditora", "AUDITORA EXEMPLO", SENHA, "AUDITOR")
    cg_login(c, "auditora", SENHA)
    r = c.get("/administrativo/auditus")
    assert r.status_code == 200
    r = c.post("/administrativo/auditus/conferencia", data={
        "csrf_token": _token(r.get_data(as_text=True)), "obrigacao": "MONITORAMENTO_DOI",
        "texto": LISTA_MENSAL})
    assert r.status_code in (302, 403)
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM au_envios") == 0


# ------------------------------------------------------------ a cobrança só na falha
#
# Ordem do titular, 04/12/2026: «garanta que ele so gere tarefa se a automaçao
# falhar, nao quero tarefa para o que nao precisa ser feito».

def test_data_de_referencia_da_pratica():
    P = AU.POR_CODIGO
    # O mês M se lança no M+2: o FIC e a DOI de M fecham no fim de M+1.
    assert AU.data_de_referencia(P["FUNDO_SREI"], "2026-11") == date(2027, 1, 10)
    assert AU.data_de_referencia(P["MONITORAMENTO_DOI"], "2026-10") == date(2026, 12, 10)
    # O trimestre, no mês seguinte a ele; o COAF do ano, em janeiro.
    assert AU.data_de_referencia(P["CERTIDOES_FISCAIS"], "2026-T3") == date(2026, 10, 10)
    assert AU.data_de_referencia(P["CERTIDOES_FISCAIS"], "2026-T4") == date(2027, 1, 10)
    assert AU.data_de_referencia(P["COAF"], "2026") == date(2027, 1, 10)
    # Sem prática medida, sem data — e sem tarefa.
    assert AU.data_de_referencia(P["LGPD"], "2026") is None
    assert AU.data_de_referencia(P["INVESTIMENTO_TI"], "2026") is None


@so_no_postgres
def test_longe_da_data_nada_e_cobrado(con):
    # 04/12: outubro vence em 10/12 (faltam 6 dias, mais que o aviso), e
    # setembro para trás é de antes do corte — o passado não vira tarefa.
    assert AU.cobrar(con, date(2026, 12, 4)) == []


@so_no_postgres
def test_so_o_que_a_rotina_nao_lancou_e_cobrado(con):
    for codigo in ("MONITORAMENTO_DOI", "FUNDO_SREI", "FUNDO_RCPN"):
        AU.registrar(con, codigo, "2026-10", agora=AGORA)
    AU.registrar(con, "FUNDO_RTDPJ", "2026-10", agora=AGORA, situacao=AU.DISPENSADO,
                 observacao="mês sem ato (fictício)")
    assert AU.cobrar(con, date(2026, 12, 8)) == []
    assert AU.cobrar(con, date(2026, 12, 20)) == []


@so_no_postgres
def test_a_falta_vira_prazo_e_depois_vencido(con):
    AU.registrar(con, "MONITORAMENTO_DOI", "2026-10", agora=AGORA)
    AU.registrar(con, "FUNDO_SREI", "2026-10", agora=AGORA)
    AU.registrar(con, "FUNDO_RTDPJ", "2026-10", agora=AGORA)
    perto = AU.cobrar(con, date(2026, 12, 7))
    assert [(p["codigo"], p["competencia"], p["gravidade"]) for p in perto] == [
        ("FUNDO_RCPN", "2026-10", "PRAZO")]
    depois = AU.cobrar(con, date(2026, 12, 11))
    assert [(p["codigo"], p["gravidade"]) for p in depois] == [("FUNDO_RCPN", "VENCIDO")]
    # Registrado o lançamento, a cobrança some (e a tarefa fecha sozinha).
    AU.registrar(con, "FUNDO_RCPN", "2026-10", agora=AGORA)
    assert AU.cobrar(con, date(2026, 12, 11)) == []


@so_no_postgres
def test_lgpd_e_investimento_em_ti_nunca_viram_tarefa(con):
    cobradas = AU.cobrar(con, date(2027, 6, 30))
    assert cobradas, "o resto, sem registro nenhum, aparece"
    assert not {p["codigo"] for p in cobradas} & {"LGPD", "INVESTIMENTO_TI"}
    assert min(p["data_de_referencia"] for p in cobradas).isoformat() >= AU.COBRANCA_DESDE


@so_no_postgres
def test_a_regra_do_gestor_devolve_o_achado_para_a_gestao(con):
    import gestor_conferencia as GC
    # A tabela da configuração é do sistema; aqui, só o que a regra lê.
    banco(con).escrever("CREATE TABLE IF NOT EXISTS settings (key text PRIMARY KEY, value text)")
    AU.registrar(con, "MONITORAMENTO_DOI", "2026-10", agora=AGORA)
    AU.registrar(con, "FUNDO_SREI", "2026-10", agora=AGORA)
    AU.registrar(con, "FUNDO_RCPN", "2026-10", agora=AGORA)
    achados = GC.regra_auditus(con, date(2026, 12, 11))
    assert [(a["chave"], a["regra"], a["gravidade"], a["setor"], a["prazo"])
            for a in achados] == [
        ("AUDITUS:FUNDO_RTDPJ:2026-10", "AUDITUS", "VENCIDO", "GESTAO", "2026-12-10")]
    assert GC.regra_auditus(con, date(2026, 12, 4)) == []


def test_a_regra_esta_ligada_e_gera_tarefa():
    import gestor_conferencia as GC
    import gestor_destino as GDS
    import gestor_didatica as GD
    import gestor_rotina as GR
    assert ("AUDITUS", GC.regra_auditus) in GC.REGRAS
    assert "AUDITUS" in GR.ROTULOS and "AUDITUS" in GDS.DESTINO
    assert "AUDITUS" in GD.GUIA and GD.onde_da_regra("AUDITUS")[1] == "/administrativo/auditus"
    # É a falha da rotina: vira tarefa (não está entre as que só vão ao relatório).
    assert "AUDITUS" not in GR.REGRAS_SEM_TAREFA
