"""A desistência pendente trava o título — os três furos de 02/12/2026 (T040).

OS FUROS
    1. O pedido de desistência (DP) da CRA só entrava com o clique do dia; a
       rotina `PROTESTO_CRA` não baixa DP. Dia sem clique, DP invisível.
    2. Só a lavratura do protesto olhava o DP pendente: um título com DP aberto
       foi INTIMADO quatro dias depois.
    3. A desistência que chega pelo balcão, por e-mail ou pela CENPROT não
       passava por trava nenhuma até a escrevente aplicá-la.

O QUE ESTES TESTES GUARDAM
    - a régua é UMA (`protesto.desistencia_pendente`), e diz de onde veio;
    - a intimação (ficha, aviso entregue, edital), o aviso, o AR, a Intimação
      Digital e o protesto RECUSAM com desistência pendente — da CRA e da
      ficha — e voltam a poder depois de aplicada, tratada ou recusada;
    - as filas do «a intimar» e do «a protestar» não mostram o título;
    - a rotina nova: sem «pode agir» não chama a CRA; com ele, grava o bruto
      antes de ler; depois de falha incerta, não chama de novo; desistência
      nova abre tarefa do Protesto, que fecha quando a pendência acaba.

A REDE É SEMPRE SIMULADA: nenhuma chamada sai para a CRA nem para a Central da
Intimação Digital. Dados fictícios (LGPD), da lista de documentos fictícios.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from prova_de_intimacao import juntar_prova  # noqa: E402
from test_protesto_aviso import AGORA, EXTENSO, HOJE, SV, con, titulo  # noqa: E402,F401
from test_protesto_cra_pedidos import (NADA_DP, falha_de_rede,  # noqa: E402
                                       xml_de_atributos)

import cra21_api as CRA  # noqa: E402
import protesto as PT  # noqa: E402
import protesto_aviso as AV  # noqa: E402
import protesto_cra_pedidos as PCP  # noqa: E402
import protesto_desistencia_recebida as DSR  # noqa: E402
import protesto_desistencia_rotina as ROT  # noqa: E402
import protesto_lista as PL  # noqa: E402

FRASE = "tem desistência pendente; não se intima"


# ------------------------------------------------------------ os cenários


def _dp(con, titulo_id, *, estado="PENDENTE", tipo="DP") -> int:
    """Um pedido da CRA em aberto, como o clique o grava."""
    c = con.execute(
        """INSERT INTO pt_cra_consultas(tipo, operacao, nome_pedido, pedida_em,
               resultado) VALUES (?, 'Desistencia', 'DP0002508.261', ?,
               'RECEBIDO')""", (tipo, AGORA)).lastrowid
    return con.execute(
        """INSERT INTO pt_cra_pedidos(consulta_id, tipo, chave, protocolo,
               titulo_id, estado, recebido_em)
           VALUES (?, ?, ?, '2608250001', ?, ?, ?)""",
        (c, tipo, f"{tipo}|{titulo_id}|{c}", titulo_id, estado,
         AGORA)).lastrowid


def _da_ficha(con, titulo_id, *, canal="BALCAO") -> int:
    return DSR.registrar(con, titulo_id, recebido_em=HOJE,
                         quem_pediu="LOJA CENTRAL LTDA", canal=canal,
                         agora=AGORA, usuario="escrevente.teste")["pedido_id"]


def _intimar(con, tid):
    return PT.lancar_intimacao(con, tid, modo="PESSOAL", agora=AGORA)


def _intimado(con, numero) -> int:
    tid = titulo(con, numero=numero)
    # o motivo do protesto vem do arquivo da CRA; sem ele o termo não se lavra
    con.execute("UPDATE pt_titulos SET motivo_protesto='1' WHERE id=?", (tid,))
    _intimar(con, tid)
    juntar_prova(con, tid)
    return tid


def _protestar(con, tid):
    return PT.lancar_protesto(con, tid, sv=SV, agora=AGORA,
                              data_extenso=EXTENSO)


# -------------------------------------------------------- a régua única


def test_a_regua_diz_de_onde_veio_e_ignora_o_que_ja_fechou(con):
    a, b, c = (titulo(con, numero=n) for n in ("D-1/1", "D-2/1", "D-3/1"))
    _dp(con, a)
    # A AD NÃO ENTRA NA RÉGUA («Só o DP trava», o titular, 02/12/2026): ela
    # fica pendente até o devedor pagar, e sem pagamento não houve desistência.
    _dp(con, b, tipo="AD")                       # o credor autorizou desistir
    _dp(con, c, estado="TRATADO")                # alguém registrou o motivo
    assert PT.desistencia_pendente(con, a)["origem"] == "CRA"
    assert PT.desistencia_pendente(con, b) is None
    assert PT.desistencia_pendente(con, c) is None
    _da_ficha(con, c, canal="EMAIL")
    d = PT.desistencia_pendente(con, c)
    assert (d["origem"], d["tabela"]) == ("EMAIL", "pt_desistencias_recebidas")
    assert "por e-mail" in d["descricao"]
    todas = PT.desistencias_pendentes(con)
    assert set(todas) == {a, c}
    assert all(x.get("tipo") != "AD" for d in todas.values() for x in [d, *d["todas"]])


# ------------------------------------------------- a intimação (furo 2)


def test_a_intimacao_recusa_com_dp_da_cra_e_volta_depois_de_tratado(con):
    tid = titulo(con, numero="D-10/1")
    pedido = _dp(con, tid)
    with pytest.raises(PT.ProtestoError, match=FRASE) as erro:
        _intimar(con, tid)
    assert "da CRA" in str(erro.value)
    assert con.execute("SELECT COUNT(*) FROM pt_atos WHERE tipo='INTIMACAO'"
                       ).fetchone()[0] == 0
    PCP.tratar_pedido(con, pedido, motivo="Credor confirmou que não desiste",
                      agora=AGORA, usuario="escrevente.teste", papel="USER")
    assert _intimar(con, tid)["ato_id"]


def test_a_intimacao_recusa_com_pedido_da_ficha_e_volta_depois_de_recusado(con):
    tid = titulo(con, numero="D-11/1")
    pedido = _da_ficha(con, tid)
    with pytest.raises(PT.ProtestoError, match=FRASE) as erro:
        _intimar(con, tid)
    assert "no balcão" in str(erro.value)
    DSR.recusar(con, pedido, motivo="Pedido de quem não é o credor do título",
                agora=AGORA, usuario="escrevente.teste")
    assert _intimar(con, tid)["ato_id"]


def test_o_aviso_e_o_edital_recusam_e_saem_das_filas(con):
    tid = titulo(con, numero="D-12/1")
    aviso = AV.emitir(con, tid, hoje=HOJE, agora=AGORA)
    AV.registrar_entrega(con, aviso["aviso_id"], entregue=False, motivo=11,
                         agora=AGORA)
    livre = titulo(con, numero="D-13/1")
    assert {x["titulo_id"] for x in AV.apontados_sem_aviso(con, HOJE)} == {livre}
    assert [a["titulo_id"] for a in AV.esperando_edital(con)] == [tid]
    _da_ficha(con, tid, canal="CENPROT")
    _dp(con, livre)
    # AS FILAS DO «A INTIMAR»: nenhum dos dois aparece.
    assert AV.apontados_sem_aviso(con, HOJE) == []
    assert AV.esperando_edital(con) == []
    with pytest.raises(AV.AvisoError, match=FRASE):
        AV.emitir(con, livre, hoje=HOJE, agora=AGORA)
    with pytest.raises(AV.AvisoError, match=FRASE):
        AV.publicar_edital(con, aviso["aviso_id"], sv=SV, hoje=HOJE,
                           agora=AGORA, justificativa="Devedor não localizado")
    assert con.execute("SELECT COUNT(*) FROM pt_editais").fetchone()[0] == 0


def test_a_entrega_do_aviso_nao_lavra_a_intimacao_com_desistencia(con):
    tid = titulo(con, numero="D-14/1")
    aviso = AV.emitir(con, tid, hoje=HOJE, agora=AGORA)
    _dp(con, tid)
    with pytest.raises(PT.ProtestoError, match=FRASE):
        AV.registrar_entrega(con, aviso["aviso_id"], entregue=True,
                             agora=AGORA, recebido_por="RECEBEDOR DE TESTE",
                             afirmacao="o canhoto voltou assinado e será "
                                       "anexado depois pela escrevente")


def test_o_ar_nao_posta_a_carta_com_desistencia(con):
    import protesto_ar as AR
    AR.init_pt_ar_schema(con)
    tid = titulo(con, numero="D-15/1")
    AV.emitir(con, tid, hoje=HOJE, agora=AGORA)
    _da_ficha(con, tid)
    [linha] = AR.postaveis(con, ambiente="HOMOLOGACAO")
    assert FRASE in linha["porque_nao"]


def test_a_intimacao_digital_nao_vai_e_recusa_antes_da_rede(con, monkeypatch):
    import resolve_api as API
    import resolve_intimacao as RI
    import rs_schema
    rs_schema.init_rs_schema(con)
    tid = titulo(con, numero="D-16/1")
    _dp(con, tid)
    [c] = [x for x in RI.candidatos(con) if x["id"] == tid]
    assert not c["pode_ir"] and FRASE in c["porque_nao"]
    monkeypatch.setattr(API, "criar_lote", lambda *a, **k: pytest.fail(
        "a Intimação Digital foi chamada com desistência pendente"))

    class _Db:
        @contextmanager
        def transaction(self):
            yield con
    with pytest.raises(RI.IntimacaoDigitalError, match=FRASE):
        RI.enviar(_Db(), [tid])


# --------------------------------------------------- o protesto (lavratura)


def test_o_protesto_recusa_com_dp_da_cra_e_volta_depois_de_aplicada(con):
    tid = _intimado(con, "D-20/1")
    _dp(con, tid)
    with pytest.raises(PT.ProtestoError,
                       match="tem desistência pendente; não se protesta"):
        _protestar(con, tid)
    assert PT.esperando_protesto(con, hoje=HOJE) == []
    # APLICADA pelo fluxo que já existe: o título fica DESISTIDO e a régua
    # não o vê mais — o pedido fecha pela situação.
    PT.lancar_desistencia(con, tid, motivo="Desistência do apresentante",
                          agora=AGORA)
    assert PT.desistencia_pendente(con, tid) is None


def test_o_protesto_recusa_com_pedido_da_ficha_e_volta_depois_de_recusado(con):
    tid = _intimado(con, "D-21/1")
    pedido = _da_ficha(con, tid, canal="EMAIL")
    with pytest.raises(PT.ProtestoError, match="não se protesta"):
        _protestar(con, tid)
    assert PT.esperando_protesto(con, hoje=HOJE) == []
    DSR.recusar(con, pedido, motivo="O e-mail não veio do credor do título",
                agora=AGORA, usuario="escrevente.teste")
    assert [x["id"] for x in PT.esperando_protesto(con, hoje=HOJE)] == [tid]
    assert _protestar(con, tid)["ato_id"]


def test_a_desistencia_aplicada_fecha_o_pedido_da_ficha_com_o_ato(con):
    tid = titulo(con, numero="D-22/1")
    pedido = _da_ficha(con, tid)
    r = PT.lancar_desistencia(con, tid, motivo="Pedido do credor no balcão",
                              agora=AGORA, usuario="escrevente.teste")
    linha = con.execute("SELECT estado, ato_id FROM pt_desistencias_recebidas "
                        "WHERE id=?", (pedido,)).fetchone()
    assert (linha[0], int(linha[1])) == ("APLICADO", r["ato_id"])
    assert PT.desistencia_pendente(con, tid) is None


def test_a_lista_do_protesto_mostra_o_passo_da_desistencia(con):
    tid = titulo(con, numero="D-23/1")
    _da_ficha(con, tid)
    passo = PL.proximo_passo(con, {"id": tid, "situacao": "APONTADO"},
                             hoje=HOJE, na_fila=set(), revogados={})
    assert passo["passo"] == "desistencia"
    assert "não se intima nem se protesta" in passo["texto"]


# ------------------------------------------- o registro na ficha (furo 3)


def test_o_registro_confere_o_que_falta_e_nao_duplica(con):
    tid = titulo(con, numero="D-30/1")
    for errado, frase in (({"recebido_em": ""}, "dia"),
                          ({"recebido_em": "2099-01-01"}, "depois de hoje"),
                          ({"quem_pediu": "x"}, "de quem"),
                          ({"canal": "FAX"}, "como o pedido chegou")):
        dados = {"recebido_em": HOJE, "quem_pediu": "LOJA CENTRAL LTDA",
                 "canal": "BALCAO", **errado}
        with pytest.raises(DSR.DesistenciaRecebidaError, match=frase):
            DSR.registrar(con, tid, agora=AGORA, **dados)
    _da_ficha(con, tid)
    with pytest.raises(DSR.DesistenciaRecebidaError, match="já tem"):
        _da_ficha(con, tid)
    with pytest.raises(DSR.DesistenciaRecebidaError, match="15 letras"):
        DSR.recusar(con, DSR.do_titulo(con, tid)["pendentes"][0]["id"],
                    motivo="não", agora=AGORA)


def test_titulo_protestado_nao_recebe_o_registro(con):
    tid = _intimado(con, "D-31/1")
    _protestar(con, tid)
    with pytest.raises(DSR.DesistenciaRecebidaError, match="cancelamento"):
        _da_ficha(con, tid)


# ------------------------------------------------------ a rotina (furo 1)


class _Db:
    """O `db` que a rotina recebe, sobre a conexão de teste."""

    def __init__(self, con):
        self.con, self.rastro, self.tarefas = con, [], []
        con.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
            source_type TEXT, source_ref TEXT, title TEXT, status TEXT,
            completed_at TEXT, updated_at TEXT)""")

    @contextmanager
    def transaction(self):
        try:
            yield self.con
        except BaseException:
            self.con.rollback()
            raise
        self.con.commit()

    @contextmanager
    def connect(self):
        yield self.con

    def log(self, *args, **kwargs):
        self.rastro.append((args, kwargs))

    def create_task(self, dados, user_id):
        self.tarefas.append(dados)
        return self.con.execute(
            "INSERT INTO tasks(source_type, source_ref, title, status) "
            "VALUES (?,?,?,'ABERTA')",
            (dados["source_type"], dados["source_ref"], dados["title"])
        ).lastrowid


def _ctx(con, tmp_path, *, pode_agir, estado=None, db=None):
    return SimpleNamespace(
        db=db or _Db(con), agora=datetime(2026, 8, 25, 11, 0),
        pasta_dados=tmp_path,
        processo={"codigo": ROT.CODIGO, "pode_agir": pode_agir},
        estado=estado or {}, feriados=lambda: set(),
        setting=lambda chave, padrao="": padrao)


def _a_cra(monkeypatch, respostas: list):
    """A CRA simulada: cada chamada consome uma resposta (texto ou exceção).
    Nenhuma credencial é lida e nenhuma chamada sai."""
    chamadas: list = []

    def porta(_ctx):
        def trazer(o_que, nome, com_imagem):
            chamadas.append((o_que, nome))
            r = respostas.pop(0)
            if isinstance(r, BaseException):
                raise r
            return r
        return trazer
    monkeypatch.setattr(ROT, "_porta", porta)
    monkeypatch.setattr(ROT, "_tem_credencial", lambda _ctx: True)
    monkeypatch.setattr(CRA, "desistencias", lambda *a, **k: pytest.fail(
        "a rotina chamou a CRA de verdade"))
    return chamadas


def _dp_do_titulo(con, tid, numero) -> str:
    protocolo = con.execute("SELECT protocolo FROM pt_titulos WHERE id=?",
                            (tid,)).fetchone()[0]
    return xml_de_atributos("sustacao", "DP0012508.261", [
        (protocolo, numero, "JOSÉ DA SILVA", 131045)])


def test_a_rotina_sem_pode_agir_nao_chama_a_cra_e_avisa(con, tmp_path,
                                                        monkeypatch):
    chamadas = _a_cra(monkeypatch, [])
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=False))
    assert chamadas == []
    assert r["situacao"] == "AVISO" and "não consultou a CRA" in r["relato"]
    assert con.execute("SELECT COUNT(*) FROM pt_cra_consultas").fetchone()[0] == 0


def test_a_rotina_com_pode_agir_traz_o_dp_e_avisa_o_protesto(con, tmp_path,
                                                            monkeypatch):
    tid = titulo(con, numero="R-1/1")
    con.commit()
    chamadas = _a_cra(monkeypatch, [_dp_do_titulo(con, tid, "R-1/1")])
    ctx = _ctx(con, tmp_path, pode_agir=True)
    r = ROT.rodar(ctx)
    assert [q for q, _ in chamadas] == ["desistencias"]       # UMA chamada, só DP
    assert chamadas[0][1].startswith("DP000")
    assert r["situacao"] == "AVISO"
    assert PT.desistencia_pendente(con, tid)["origem"] == "CRA"
    # O AVISO NA HORA: uma tarefa do Protesto para a desistência nova.
    [tarefa] = ctx.db.tarefas
    assert tarefa["sector"] == "PROTESTO" and "R-1/1" in tarefa["title"]
    assert tarefa["source_type"] == ROT.TAREFA
    # A AUDITORIA QUE O ROTEIRO LÊ, dizendo que foi a rotina.
    acoes = [a[2] for a, _ in ctx.db.rastro]
    assert "cra_baixar" in acoes
    assert r["estado"]["vistas"]
    # A RODADA SEGUINTE não abre outra tarefa para a mesma desistência...
    _a_cra(monkeypatch, [NADA_DP])
    ctx2 = _ctx(con, tmp_path, pode_agir=True, estado=r["estado"])
    ROT.rodar(ctx2)
    assert ctx2.db.tarefas == []
    # ... e, tratada a desistência, a tarefa fecha sozinha.
    pedido = con.execute("SELECT id FROM pt_cra_pedidos").fetchone()[0]
    PCP.tratar_pedido(con, pedido, motivo="Credor voltou atrás por escrito",
                      agora=AGORA, usuario="escrevente.teste", papel="USER")
    con.commit()
    r3 = ROT.rodar(_ctx(con, tmp_path, pode_agir=False, estado=r["estado"]))
    assert con.execute("SELECT status FROM tasks").fetchone()[0] == "CONCLUIDA"
    assert r3["estado"]["vistas"] == []


def test_a_rotina_grava_o_bruto_antes_de_ler(con, tmp_path, monkeypatch):
    tid = titulo(con, numero="R-2/1")
    con.commit()
    bruto = _dp_do_titulo(con, tid, "R-2/1")
    _a_cra(monkeypatch, [bruto])
    vistos = []

    def leitura_que_quebra(c, recebido, **k):
        # NA HORA DA LEITURA, A RESPOSTA INTEIRA JÁ ESTÁ NO BANCO.
        vistos.append(c.execute("SELECT bruto FROM pt_cra_consultas"
                                ).fetchone()[0])
        raise ValueError("leitura que quebrou")
    monkeypatch.setattr(PCP, "receber_desistencias", leitura_que_quebra)
    r = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert vistos == [bruto]
    assert r["situacao"] == "ERRO"
    linha = con.execute("SELECT resultado, bruto FROM pt_cra_consultas"
                        ).fetchone()
    assert (linha[0], linha[1]) == (PCP.NAO_LIDO, bruto)


def test_depois_de_falha_incerta_a_rotina_nao_chama_de_novo(con, tmp_path,
                                                            monkeypatch):
    chamadas = _a_cra(monkeypatch, [falha_de_rede(), NADA_DP])
    r1 = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert r1["situacao"] == "ERRO" and len(chamadas) == 1
    assert con.execute("SELECT incerta FROM pt_cra_consultas").fetchone()[0] == 1
    r2 = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert len(chamadas) == 1                          # NÃO repetiu
    assert r2["situacao"] == "ERRO" and "NÃO chama a CRA de novo" in r2["relato"]
    # Conferido no portal e registrado, a rotina volta a consultar.
    cid = con.execute("SELECT id FROM pt_cra_consultas").fetchone()[0]
    PCP.tratar_consulta(con, cid, motivo="Conferido no portal da CRA: nada "
                        "marcado como baixado", agora=AGORA, usuario="escrevente.teste")
    con.commit()
    r3 = ROT.rodar(_ctx(con, tmp_path, pode_agir=True))
    assert len(chamadas) == 2 and r3["situacao"] == "OK"


def test_o_processo_nasce_com_os_horarios_e_sem_pode_agir(con):
    import automacao as AU
    import automacao_processos as PROC
    [s] = [s for s in PROC.todas_as_sementes() if s["codigo"] == ROT.CODIGO]
    assert s["alvo"] == "protesto_desistencia_rotina:rodar"
    assert s["agenda"]["horarios"] == ["09:00", "11:00", "13:30", "16:00"]
    assert s["agenda"]["dias"] == [0, 1, 2, 3, 4]
    assert s["alvo"] in AU.funcoes_permitidas()
    AU.semear(con)
    linha = con.execute("SELECT ativo, pode_agir FROM au_processos "
                        "WHERE codigo=?", (ROT.CODIGO,)).fetchone()
    assert (linha[0], linha[1]) == (0, 0)
