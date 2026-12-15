"""T069 (PRJ-06 fase 5) — a declaração de mês sem movimento do SIRC.

    Art. 225, § 3º, do Código de Normas do TJMA: o mês sem registro de
    nascimento, natimorto, casamento ou óbito se declara ao SIRC até o 5º dia
    útil do mês seguinte.

O QUE ESTES TESTES GUARDAM
    * NASCE: o mês acabado sem registro nenhum vira achado da conferência
      (`SIRC_SEM_MOVIMENTO`), PRAZO até o 5º dia útil do mês seguinte e
      VENCIDO depois — pelo calendário que o projeto já tem;
    * NÃO NASCE: o mês com registro (inclusive o casamento religioso e o
      natimorto) não cobra nada — e não deixa declarar;
    * FECHA: a declaração registrada em Envios às Centrais — mandada pela API ou
      subida à mão no SIRC-Web e registrada na tela — fecha a cobrança; sumir
      da conferência sem ela não fecha;
    * SÓ O ACEITE EXPLÍCITO REGISTRA (titular, 14/12/2026): a mandada pela API
      só vai a Envios às Centrais com o relatório do SIRC dizendo sucesso; texto
      solto, forma desconhecida, resposta vazia e queda no meio da chamada não
      registram, e a tela manda conferir no SIRC-Web antes de mandar de novo;
    * A DISPENSA FECHA: a dispensa com motivo, em Envios às Centrais, fecha a
      cobrança do mês e guarda quem dispensou e por quê;
    * APARECE: no painel das comunicações do Registro Civil e na tela do SIRC,
      e o erro de medida aparece como «não deu para medir», nunca zero.

Nenhum teste fala com o SIRC: o envio é trocado por `monkeypatch`.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import gestor_conferencia as GC                                  # noqa: E402
import gestor_destino as GDS                                     # noqa: E402
import gestor_envios as GE                                       # noqa: E402
import gestor_rotina as GR                                       # noqa: E402
import rc_obrigacoes as OBRIG                                    # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from gestor_schema import init_gestor_schema                     # noqa: E402
from ri_schema import eh_dia_util                                # noqa: E402

AGORA = "2026-12-03T08:00:00"
HOJE = date(2026, 12, 3)          # novembro já acabou; o prazo dele é 07/12


@pytest.fixture()
def casa(cg_casa_logada):
    con = sqlite3.connect(cg_casa_logada["banco"])
    con.row_factory = sqlite3.Row
    init_gestor_schema(con)
    con.commit()
    yield {**cg_casa_logada, "con": con}
    con.close()


_SERIE = {"NASCIMENTO": "RC_A", "NATIMORTO": "RC_C_AUXILIAR", "CASAMENTO": "RC_B",
          "CASAMENTO_RELIGIOSO": "RC_B_AUXILIAR", "OBITO": "RC_C",
          "INTERDICAO": "RC_E"}


def _assento(con, *, especie="NASCIMENTO", numero=100, data_ato="2026-10-15T10:00:00",
             origem="MANUAL", situacao="ATIVO") -> int:
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato, data_fato,
               situacao, origem, origem_chave, criado_em)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (_SERIE[especie], especie, numero, "FULANO DE TESTE", data_ato, data_ato[:10],
         situacao, origem, f"t069:{especie}:{numero}:{data_ato}", AGORA))
    con.commit()
    return int(cur.lastrowid)


def _movimento_em_setembro_e_outubro(con):
    _assento(con, numero=1, data_ato="2026-09-20T10:00:00")
    _assento(con, especie="OBITO", numero=2, data_ato="2026-10-02T10:00:00")


def _chaves(achados):
    return [a["chave"] for a in achados]


def _aberto(con, chave):
    r = con.execute("SELECT * FROM ge_achados WHERE chave = ? AND resolvido_em IS NULL",
                    (chave,)).fetchone()
    return dict(r) if r else None


def _gravar(con, achados, hoje=HOJE):
    with con:
        return GR.gravar_achados(con, achados, hoje)


def _quinto_dia_util_contado_aqui(ano, mes):
    dia, contados = date(ano, mes, 1), 0
    while True:
        if eh_dia_util(dia):
            contados += 1
            if contados == 5:
                return dia
        dia += timedelta(days=1)


def _token(html: str) -> str:
    import re
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _liso(t: str) -> str:
    return " ".join((t or "").split())


def _post(casa, rota, **campos):
    html = casa["cliente"].get("/rcpn/sirc").get_data(as_text=True)
    return casa["cliente"].post(rota, data={"csrf_token": _token(html), **campos},
                                follow_redirects=True)


def _declaracoes(con, competencia):
    return [dict(r) for r in con.execute(
        "SELECT * FROM ge_envios WHERE central = 'SIRC_SEM_MOVIMENTO' "
        "AND competencia = ? ORDER BY id", (competencia,)).fetchall()]


# ================================================ o prazo: 5º dia útil

def test_o_prazo_e_o_quinto_dia_util_do_mes_seguinte():
    assert SIRC.PRAZO_DA_INEXISTENCIA_DIAS_UTEIS == 5
    # dezembro de 2026: 1º (terça) a 7 (segunda) — o fim de semana não conta
    assert SIRC.prazo_da_declaracao("2026-11") == date(2026, 12, 7)
    # novembro de 2026: o dia 2 é Finados, feriado que o calendário já conhece
    assert SIRC.prazo_da_declaracao("2026-10") == date(2026, 11, 9)
    # janeiro de 2027: o dia 1º é feriado; e a virada do ano não quebra a conta
    assert SIRC.prazo_da_declaracao("2026-12") == date(2027, 1, 8)
    for ano, mes in ((2026, 9), (2027, 1), (2027, 2), (2027, 3), (2027, 10)):
        seguinte = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
        assert SIRC.prazo_da_declaracao(f"{ano}-{mes:02d}") == \
            _quinto_dia_util_contado_aqui(*seguinte)


def test_competencia_torta_recusa_com_frase_de_balcao(casa):
    for torta in ("", "2026-13", "11/2026", "ontem"):
        with pytest.raises(SIRC.SircError, match="AAAA-MM"):
            SIRC.registros_do_mes(casa["con"], torta)


# ================================================ nasce, vence, e o mês com registro

def test_mes_sem_registro_gera_a_cobranca_no_prazo(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    achados = GC.regra_sirc_mes_sem_movimento(con, HOJE)
    assert _chaves(achados) == ["SIRC_SEM_MOVIMENTO:2026-11"]
    a = achados[0]
    assert a["regra"] == "SIRC_SEM_MOVIMENTO"
    assert a["gravidade"] == "PRAZO"
    assert a["prazo"] == "2026-12-07"
    assert a["setor"] == "RCPN"
    assert "art. 225, § 3º" in a["fundamento"]


def test_no_quinto_dia_util_ainda_e_prazo_e_depois_vence(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    no_dia = GC.regra_sirc_mes_sem_movimento(con, date(2026, 12, 7))
    assert [a["gravidade"] for a in no_dia] == ["PRAZO"]
    depois = GC.regra_sirc_mes_sem_movimento(con, date(2026, 12, 8))
    assert [a["gravidade"] for a in depois] == ["VENCIDO"]


def test_o_mes_que_ainda_nao_acabou_nao_cobra(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    # em 30/11 novembro ainda corre: nada a declarar
    assert GC.regra_sirc_mes_sem_movimento(con, date(2026, 11, 30)) == []


def test_mes_com_registro_nao_cobra(casa):
    """Cada espécie do § 3º dá movimento ao mês — o casamento religioso e o
    natimorto também."""
    con = casa["con"]
    meses = {"NASCIMENTO": "2026-09", "NATIMORTO": "2026-10",
             "CASAMENTO_RELIGIOSO": "2026-11"}
    for i, (especie, comp) in enumerate(meses.items()):
        _assento(con, especie=especie, numero=10 + i, data_ato=f"{comp}-12T09:00:00")
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []
    for comp in meses.values():
        assert SIRC.registros_do_mes(con, comp) == 1


def test_o_que_nao_e_registro_do_mes_nao_tira_a_cobranca(casa):
    """O Livro E não é espécie do § 3º; o lançado do livro de papel tem a data
    da digitação; o cancelado sem número nunca foi lavrado."""
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    _assento(con, especie="INTERDICAO", numero=50, data_ato="2026-11-10T10:00:00")
    _assento(con, numero=51, data_ato="2026-11-11T10:00:00", origem="ACERVO")
    _assento(con, numero=None, data_ato="2026-11-12T10:00:00", situacao="CANCELADO")
    assert SIRC.registros_do_mes(con, "2026-11") == 0
    assert _chaves(GC.regra_sirc_mes_sem_movimento(con, HOJE)) == [
        "SIRC_SEM_MOVIMENTO:2026-11"]


def test_na_duvida_o_mes_tem_movimento(casa):
    """Declarar vazio o mês que não foi é informação inexata (§ 4º): o termo
    cancelado com número e o assento ainda sem número contam."""
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    _assento(con, numero=60, data_ato="2026-11-05T10:00:00", situacao="CANCELADO")
    assert SIRC.registros_do_mes(con, "2026-11") == 1
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []


def test_a_regra_esta_na_conferencia_e_vai_ao_despacho_sem_tarefa(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    assert ("SIRC_SEM_MOVIMENTO", GC.regra_sirc_mes_sem_movimento) in GC.REGRAS
    assert "SIRC_SEM_MOVIMENTO:2026-11" in _chaves(GC.conferir(con, HOJE))
    assert "SIRC_SEM_MOVIMENTO" in GR.REGRAS_DAS_CENTRAIS
    assert GDS.destino("SIRC_SEM_MOVIMENTO") == GDS.TI_ADMIN
    assert not GDS.abre_tarefa("SIRC_SEM_MOVIMENTO", {"VENCIDO"})
    assert "SIRC_SEM_MOVIMENTO" in GR.ROTULOS
    assert "SIRC_SEM_MOVIMENTO" in GC.REGRAS_QUE_SO_FECHAM_COM_BAIXA


# ================================================ a declaração gravada fecha

def test_some_sem_declaracao_segue_aberta_e_fecha_com_ela(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    chave = "SIRC_SEM_MOVIMENTO:2026-11"
    _gravar(con, GC.regra_sirc_mes_sem_movimento(con, HOJE))
    assert _aberto(con, chave)
    r = _gravar(con, [])
    assert r["sem_baixa"] == 1 and r["resolvidos"] == 0
    # a tela de Envios às Centrais a mostra e a registra pela competência
    assert chave in {i["chave"] for i in GE.pendentes(con)}
    GE.registrar_pelas_chaves(con, [chave], protocolo="PROTOCOLO-FICTICIO-1",
                              registrado_por="mario", canal="PORTAL")
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []
    _gravar(con, GC.regra_sirc_mes_sem_movimento(con, HOJE))
    assert _aberto(con, chave) is None


def test_mes_que_ganhou_registro_fecha_a_cobranca_aberta(casa):
    """O registro lançado depois com a data certa tira a dívida: o mês não era
    sem movimento."""
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    chave = "SIRC_SEM_MOVIMENTO:2026-11"
    _gravar(con, GC.regra_sirc_mes_sem_movimento(con, HOJE))
    _assento(con, numero=70, data_ato="2026-11-20T10:00:00")
    _gravar(con, GC.regra_sirc_mes_sem_movimento(con, HOJE))
    assert _aberto(con, chave) is None


def test_declaracao_manual_do_sirc_web_fecha(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    r = _post(casa, "/rcpn/sirc/inexistencia/registrar", competencia="2026-11",
              protocolo="RECIBO-FICTICIO-123", enviado_em="2026-12-02")
    assert "Registrada em Envios às Centrais" in _liso(r.get_data(as_text=True))
    linhas = _declaracoes(con, "2026-11")
    assert len(linhas) == 1
    d = linhas[0]
    assert d["protocolo"] == "RECIBO-FICTICIO-123"
    assert d["canal"] == "PORTAL" and d["situacao"] == "ENVIADO"
    assert d["registrado_por"] == "MARIO EXEMPLO DOS SANTOS"
    assert str(d["enviado_em"])[:10] == "2026-12-02"
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []
    # a segunda vez não duplica
    r = _post(casa, "/rcpn/sirc/inexistencia/registrar", competencia="2026-11",
              protocolo="RECIBO-FICTICIO-124")
    assert "já está registrada" in _liso(r.get_data(as_text=True))
    assert len(_declaracoes(con, "2026-11")) == 1


def test_declaracao_manual_sem_protocolo_nao_registra(casa):
    r = _post(casa, "/rcpn/sirc/inexistencia/registrar", competencia="2026-10",
              protocolo="   ")
    assert "não foi registrada" in _liso(r.get_data(as_text=True))
    assert _declaracoes(casa["con"], "2026-10") == []


def test_mes_com_registro_nao_se_declara_em_nenhum_dos_botoes(casa, monkeypatch):
    import sirc_cliente as SC
    chamado = []
    monkeypatch.setattr(SC, "declarar_inexistencia",
                        lambda *a, **k: chamado.append(1) or "Recebido")
    _assento(casa["con"], numero=80, data_ato="2026-10-15T10:00:00")
    for rota in ("/rcpn/sirc/inexistencia", "/rcpn/sirc/inexistencia/enviar",
                 "/rcpn/sirc/inexistencia/registrar"):
        r = _post(casa, rota, competencia="2026-10", protocolo="RECIBO-FICTICIO-9")
        texto = _liso(r.get_data(as_text=True))
        assert "teve 1 registro(s)" in texto, rota
    assert chamado == []
    assert _declaracoes(casa["con"], "2026-10") == []


def test_o_mes_corrente_nao_se_declara(casa):
    hoje = date.today()
    r = _post(casa, "/rcpn/sirc/inexistencia/registrar",
              competencia=f"{hoje.year:04d}-{hoje.month:02d}",
              protocolo="RECIBO-FICTICIO-7")
    assert "ainda não acabou" in _liso(r.get_data(as_text=True))


#: O aceite que o sistema sabe ler: o `relatorioProcessamento` com
#: `operacaoSucesso` `true` (`sirc_cliente.ler_relatorio`). A forma da resposta
#: à declaração NÃO foi medida: a `operacao` e a `mensagem` daqui são inventadas.
_RELATORIO_DE_SUCESSO = (
    "<relatorioProcessamento><item><matricula></matricula>"
    "<mensagem>Declaração recebida</mensagem><operacao>DECLARACAO</operacao>"
    "<operacaoSucesso>true</operacaoSucesso></item></relatorioProcessamento>")


def test_declaracao_pela_api_fica_registrada_e_fecha(casa, monkeypatch):
    import sirc_cliente as SC
    recebido = {}

    def _fake(conteudo, *, cns, prazo=120, pasta=None):
        recebido["conteudo"] = conteudo
        return _RELATORIO_DE_SUCESSO

    monkeypatch.setattr(SC, "declarar_inexistencia", _fake)
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-11")
    assert ("Registrada em Envios às Centrais a declaração mandada pela API"
            in _liso(r.get_data(as_text=True)))
    assert "<competencia>11/2026</competencia>" in recebido["conteudo"]
    linhas = _declaracoes(con, "2026-11")
    assert len(linhas) == 1
    assert linhas[0]["canal"] == "API" and linhas[0]["origem"] == "SISTEMA"
    assert "<operacaoSucesso>true</operacaoSucesso>" in linhas[0]["mensagem"]
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []
    # já registrada: não manda de novo
    recebido.clear()
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-11")
    assert "já está registrada" in _liso(r.get_data(as_text=True))
    assert recebido == {}


def test_recusa_do_sirc_nao_registra(casa, monkeypatch):
    import sirc_cliente as SC

    def _recusa(conteudo, *, cns, prazo=120, pasta=None):
        raise SC.SircRecusou("O SIRC recusou ao declarar: competência inválida")

    monkeypatch.setattr(SC, "declarar_inexistencia", _recusa)
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-10")
    assert "competência inválida" in _liso(r.get_data(as_text=True))
    assert _declaracoes(casa["con"], "2026-10") == []


def test_relatorio_com_recusa_nao_registra(casa, monkeypatch):
    import sirc_cliente as SC
    relatorio = ("<relatorioProcessamento><item><matricula></matricula>"
                 "<mensagem>Competência já declarada</mensagem><operacao>DECLARACAO"
                 "</operacao><operacaoSucesso>false</operacaoSucesso></item>"
                 "</relatorioProcessamento>")
    monkeypatch.setattr(SC, "declarar_inexistencia", lambda *a, **k: relatorio)
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-10")
    texto = _liso(r.get_data(as_text=True))
    assert "O SIRC recusou a declaração de 10/2026" in texto
    assert "Competência já declarada" in texto
    assert _declaracoes(casa["con"], "2026-10") == []


# ======================= só o aceite explícito registra (titular, 14/12/2026, «3b»)

@pytest.mark.parametrize("resposta", [
    "Recebido com sucesso",                                       # texto solto
    "Declaração em processamento",                                # «em processamento»
    "",                                                           # vazia
    "<resposta><status>OK</status></resposta>",                   # forma desconhecida
    ("<relatorioProcessamento><item><mensagem>Recebida</mensagem>"
     "<operacao>DECLARACAO</operacao></item></relatorioProcessamento>"),  # sem a marca
    ("<relatorioProcessamento><item><matricula>12345</matricula>"
     "<mensagem>ok</mensagem><operacao>INSERCAO</operacao>"
     "<operacaoSucesso>true</operacaoSucesso></item></relatorioProcessamento>"),  # de registro
])
def test_resposta_sem_aceite_explicito_nao_registra_e_mostra_como_veio(
        casa, monkeypatch, resposta):
    import sirc_cliente as SC
    monkeypatch.setattr(SC, "declarar_inexistencia", lambda *a, **k: resposta)
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-11")
    texto = _liso(r.get_data(as_text=True))
    assert "NÃO diz que ela foi aceita" in texto
    assert "NÃO ficou registrada em Envios às Centrais e segue cobrada" in texto
    assert "ANTES de mandar de novo" in texto
    assert "Registrar a declaração subida no SIRC-Web" in texto
    from markupsafe import escape
    assert f"Resposta do SIRC, como veio: {_liso(str(escape(resposta))) or '(vazia)'}" in texto
    assert "O SIRC aceitou a declaração" not in texto
    assert _declaracoes(con, "2026-11") == []
    assert _chaves(GC.regra_sirc_mes_sem_movimento(con, HOJE)) == [
        "SIRC_SEM_MOVIMENTO:2026-11"]


def test_sem_aceite_o_registro_a_mao_com_o_protocolo_fecha(casa, monkeypatch):
    """O caminho que a tela aponta: conferido no SIRC-Web, registra-se à mão."""
    import sirc_cliente as SC
    monkeypatch.setattr(SC, "declarar_inexistencia",
                        lambda *a, **k: "Recebido com sucesso")
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-11")
    assert _declaracoes(con, "2026-11") == []
    r = _post(casa, "/rcpn/sirc/inexistencia/registrar", competencia="2026-11",
              protocolo="RECIBO-FICTICIO-55")
    assert "Registrada em Envios às Centrais" in _liso(r.get_data(as_text=True))
    assert [d["protocolo"] for d in _declaracoes(con, "2026-11")] == ["RECIBO-FICTICIO-55"]
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []


def test_queda_no_meio_da_chamada_nao_registra_e_manda_conferir(casa, monkeypatch):
    """INCERTO: a declaração pode ter chegado. Nada se registra, e a tela não diz
    «tente de novo»: diz para conferir no SIRC-Web antes."""
    import centrais_http
    import sirc_cliente as SC

    def _cai(conteudo, *, cns, prazo=120, pasta=None):
        try:
            raise centrais_http.CentralHttpError("O prazo de resposta estourou.")
        except centrais_http.CentralHttpError as erro:
            raise SC.SircClienteError(
                "Não consegui falar com o SIRC: o prazo estourou. Tente de novo; "
                "nada foi considerado enviado.") from erro

    monkeypatch.setattr(SC, "declarar_inexistencia", _cai)
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-11")
    texto = _liso(r.get_data(as_text=True))
    assert "Não dá para saber se ela chegou" in texto
    assert "O prazo de resposta estourou." in texto
    assert "ANTES de mandar de novo" in texto
    assert "Tente de novo" not in texto
    assert _declaracoes(con, "2026-11") == []
    assert _chaves(GC.regra_sirc_mes_sem_movimento(con, HOJE)) == [
        "SIRC_SEM_MOVIMENTO:2026-11"]


def test_erro_antes_da_chamada_segue_como_era(casa, monkeypatch):
    """O erro que não é queda de conexão (o minuto entre envios, a credencial)
    continua com a frase dele."""
    import sirc_cliente as SC

    def _minuto(conteudo, *, cns, prazo=120, pasta=None):
        raise SC.SircClienteError("Espere mais 30 segundo(s) e tente de novo; "
                                  "nada foi enviado agora.")

    monkeypatch.setattr(SC, "declarar_inexistencia", _minuto)
    r = _post(casa, "/rcpn/sirc/inexistencia/enviar", competencia="2026-10")
    texto = _liso(r.get_data(as_text=True))
    assert "Espere mais 30 segundo(s)" in texto
    assert "Não dá para saber se ela chegou" not in texto
    assert _declaracoes(casa["con"], "2026-10") == []


# ======================= a dispensa fecha a cobrança (titular, 14/12/2026, «4a»)

def test_a_dispensa_do_admin_com_motivo_fecha_a_cobranca_do_mes(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    chave = "SIRC_SEM_MOVIMENTO:2026-11"
    _gravar(con, GC.regra_sirc_mes_sem_movimento(con, HOJE))
    assert _aberto(con, chave)
    motivo = "Declaração feita por outro meio; conferida no SIRC-Web."
    html = casa["cliente"].get("/administrativo/gestor/envios").get_data(as_text=True)
    r = casa["cliente"].post("/administrativo/gestor/envios/registrar", data={
        "csrf_token": _token(html), "acao": "dispensar", "chave": chave,
        "motivo": motivo}, follow_redirects=True)
    assert "dispensada(s), com o motivo" in _liso(r.get_data(as_text=True))
    linhas = _declaracoes(con, "2026-11")
    assert len(linhas) == 1
    d = linhas[0]
    assert d["situacao"] == GE.DISPENSADO and d["canal"] == GE.CANAL_DA_DISPENSA
    assert d["registrado_por"] == "MARIO EXEMPLO DOS SANTOS"
    assert d["mensagem"] == motivo
    assert not d["protocolo"]
    # a cobrança fecha: a regra não a gera mais, e o achado aberto se resolve
    assert GC.regra_sirc_mes_sem_movimento(con, HOJE) == []
    _gravar(con, GC.regra_sirc_mes_sem_movimento(con, HOJE))
    assert _aberto(con, chave) is None
    # e a tela do SIRC não deixa mandar nem registrar de novo o mês dispensado
    r = _post(casa, "/rcpn/sirc/inexistencia/registrar", competencia="2026-11",
              protocolo="RECIBO-FICTICIO-77")
    assert "já está registrada" in _liso(r.get_data(as_text=True))
    assert len(_declaracoes(con, "2026-11")) == 1


def test_a_dispensa_sem_motivo_nao_fecha(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    chave = "SIRC_SEM_MOVIMENTO:2026-11"
    html = casa["cliente"].get("/administrativo/gestor/envios").get_data(as_text=True)
    r = casa["cliente"].post("/administrativo/gestor/envios/registrar", data={
        "csrf_token": _token(html), "acao": "dispensar", "chave": chave,
        "motivo": "não"}, follow_redirects=True)
    assert "escreva o motivo" in _liso(r.get_data(as_text=True))
    assert _declaracoes(con, "2026-11") == []
    assert _chaves(GC.regra_sirc_mes_sem_movimento(con, HOJE)) == [chave]


# ================================================ aparece: painel e tela

def test_o_painel_das_comunicacoes_conta_o_mes_sem_movimento(casa):
    con = casa["con"]
    _movimento_em_setembro_e_outubro(con)
    linha = [x for x in OBRIG.painel(con, hoje="2026-12-08") if x["chave"] == "SIRC"][0]
    assert linha["meses_sem_movimento"] == 1
    assert linha["meses_sem_movimento_vencidos"] == 1
    assert linha["meses_sem_movimento_lista"] == [
        {"competencia": "2026-11", "prazo": "2026-12-07", "gravidade": "VENCIDO"}]
    # o destino continua um só: o SIRC
    assert OBRIG.quantos_destinos() == 13


def test_o_painel_nao_engole_o_erro(casa, monkeypatch):
    def _quebra(con, hoje):
        raise RuntimeError("coluna sumiu")

    monkeypatch.setattr(GC, "regra_sirc_mes_sem_movimento", _quebra)
    linha = [x for x in OBRIG.painel(casa["con"], hoje="2026-12-08")
             if x["chave"] == "SIRC"][0]
    assert linha["meses_sem_movimento"] is None
    assert "não deu para medir" in linha["erro_meses_sem_movimento"]
    html = _liso(casa["cliente"].get("/rcpn/comunicacoes-painel").get_data(as_text=True))
    assert "mês sem movimento: não deu para medir" in html
    html = _liso(casa["cliente"].get("/rcpn/sirc").get_data(as_text=True))
    assert "Não deu para medir os meses sem movimento" in html


def test_a_tela_do_sirc_mostra_o_mes_devido_e_o_registro_manual(casa):
    """Casa sem registro nenhum: outubro de 2026 já acabou e não tem a
    declaração."""
    html = _liso(casa["cliente"].get("/rcpn/sirc").get_data(as_text=True))
    assert "esperando a declaração" in html
    assert "2026-10 — até 2026-11-09" in html
    assert "Registrar a declaração subida no SIRC-Web" in html
    painel = _liso(casa["cliente"].get("/rcpn/comunicacoes-painel")
                   .get_data(as_text=True))
    assert "mês(es) sem movimento sem a declaração" in painel
