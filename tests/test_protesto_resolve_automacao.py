"""A INTIMAÇÃO DIGITAL (RESOLVE) SEM O CLIQUE — PR012, fase 4, 22/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina conta, não manda e não pergunta;
      - ligada, manda à Resolve o título do aviso não entregue, uma vez só;
      - a segunda ida não segura o envio, e aparece no relato;
      - pergunta só pelas que ainda não terminaram, e a resposta muda o que
        fica para a pessoa: edital liberado, intimação a lavrar;
      - a recusa (4xx) fica FALHOU; a rede e o erro 5xx ficam INCERTO, e a
        rotina não manda de novo;
      - sustado, com mais de um devedor ou sem endereço não é mandado sozinho;
      - não lavra intimação nem publica edital;
      - não age em dia sem expediente nem sem a chave de produção;
      - o processo nasce no catálogo com o teto.

A RESOLVE É SEMPRE SIMULADA na rede (`resolve_api._bater`): nenhuma chamada sai.
Dado fictício em tudo.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import automacao_processos as PROC  # noqa: E402
import centrais_cred as CRED  # noqa: E402
import protesto as PT  # noqa: E402
import protesto_aviso as AV  # noqa: E402
import protesto_passos as PP  # noqa: E402
import protesto_resolve_automacao as PRSA  # noqa: E402
import resolve_api as API  # noqa: E402
from bd_nativo import banco  # noqa: E402

QUINTA = datetime(2026, 10, 15, 10, 0)        # apontado e tentado neste dia
TERCA = datetime(2026, 10, 20, 10, 0)         # o fim dos 3 dias úteis
QUARTA = datetime(2026, 10, 21, 10, 0)
SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}


@pytest.fixture
def db(cg_casa, monkeypatch):
    base = cg_casa["db"]
    if not base.list_users():
        base.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)
    monkeypatch.setattr(base, "now", lambda: QUINTA.isoformat())
    return base


@pytest.fixture
def rede(monkeypatch):
    """A Resolve simulada. `rede.estado` é o que ela responde à pergunta, e
    `rede.envio` o que faz com o lote (dict de resposta ou exceção)."""
    class Rede:
        estado, envio, lotes, perguntas = "ENVIADO", None, [], []
    r = Rede()
    r.lotes, r.perguntas = [], []

    def bater(ambiente, metodo, caminho, *, corpo=None, **k):
        assert ambiente == CRED.PRODUCAO
        if metodo == "GET":
            r.perguntas.append(caminho)
            return {"status": 200, "json": {"status": r.estado}, "texto": ""}
        lote = json.loads(corpo)
        r.lotes.append(lote)
        if isinstance(r.envio, BaseException):
            raise r.envio
        return r.envio or {"status": 201, "texto": "", "json": {
            "id": f"L{len(r.lotes)}", "intimacoes": [
                {"_id": f"I-{i['identificador']}", "identificador": i["identificador"]}
                for i in lote]}}
    monkeypatch.setattr(API, "_bater", bater)
    return r


def _nao_entregue(db, numero: str, *, motivo=14, endereco="RUA EXEMPLO, 10",
                  chave="21000000000000000000017") -> tuple[int, int]:
    """Um título apontado, com o aviso tentado e não entregue: (título, aviso)."""
    quando = QUINTA.isoformat()
    with db.transaction() as con:
        tid = PT.cadastrar_titulo(con, {
            "apresentante_codigo": "001", "apresentante_nome": "BANCO EXEMPLO",
            "especie": "DMI", "numero_titulo": numero, "nosso_numero": f"NN{numero}",
            "data_emissao": "2026-08-05", "data_vencimento": "2026-09-05",
            "valor": "1.200,00", "saldo": "1.310,45",
            "praca_protesto": "CIDADE EXEMPLO", "motivo_protesto": "1",
            "cedente": {"nome": "LOJA EXEMPLO LTDA", "documento": "00000017000149"},
            "devedores": [{"nome": "FULANO DE TAL", "CPF": "04785512388", "enderecos": [
                {"endereco": endereco, "bairro": "CENTRO", "cep": "65000000",
                 "cidade": "Cidade Exemplo", "uf": "MA"}]}]},
            origem="CRA", origem_chave=f"lote:{numero}", agora=quando)
        PT.lancar_apontamento(con, tid, sv=SV, agora=quando, data_extenso="x")
        banco(con).escrever("UPDATE pt_titulos SET chave_cenprot=%s WHERE id=%s",
                            (chave, tid))
        aviso = AV.emitir(con, tid, hoje=quando[:10], agora=quando)["aviso_id"]
        AV.registrar_entrega(con, aviso, entregue=False, motivo=motivo, agora=quando)
    return tid, aviso


def _ctx(db, tmp_path, *, pode_agir=True, agora=QUINTA, teto=PRSA.TETO_DE_FABRICA):
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PRSA.CODIGO, "pode_agir": pode_agir,
                                   "parametros": {PP.PARAMETRO_DO_TETO: teto}})


def _ler(db, sql: str) -> list[dict]:
    with db.connect() as con:
        return [dict(r) for r in banco(con).ler(sql)]


def _passos(db) -> list[str]:
    return [r["situacao"] for r in _ler(db, "SELECT situacao FROM pt_passos ORDER BY id")]


def test_desligada_so_conta(db, rede, tmp_path):
    _nao_entregue(db, "8101/1")
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "1 aviso(s) não entregue(s) para mandar" in r["relato"]
    assert rede.lotes == [] and rede.perguntas == [] and r["acoes"] == []


def test_ligada_manda_uma_vez_e_nao_lavra_nada(db, rede, tmp_path):
    tid, aviso = _nao_entregue(db, "8101/1")
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    [acao] = r["acoes"]
    assert acao["titulo_id"] == tid and acao["aviso_id"] == aviso
    assert r["situacao"] == "OK" and "Mandado(s) à Resolve" in r["relato"]
    [linha] = _ler(db, "SELECT * FROM rs_intimacoes")
    assert linha["titulo_id"] == tid and linha["enviada_por"] == PRSA.QUEM
    assert linha["intimacao_id"] and _passos(db) == [PP.FEITO]
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert len(rede.lotes) == 1 and len(rede.perguntas) == 1
    assert _ler(db, "SELECT id FROM pt_atos WHERE tipo='INTIMACAO'") == []
    assert _ler(db, "SELECT id FROM pt_editais") == []


def test_ausente_vai_a_resolve_e_a_segunda_ida_aparece(db, rede, tmp_path):
    _nao_entregue(db, "8101/1", motivo=11)
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert len(rede.lotes) == 1
    assert r["situacao"] == "AVISO" and "esperando a segunda ida" in r["relato"]


def test_vencidos_os_3_dias_o_edital_aparece_liberado(db, rede, tmp_path, monkeypatch):
    _nao_entregue(db, "8101/1")
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    rede.estado = "ENTREGUE"
    monkeypatch.setattr(db, "now", lambda: TERCA.isoformat())
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path, agora=TERCA))
    assert "edital liberado" not in r["relato"]
    # na quarta, a rotina pergunta ANTES de dizer que o edital está liberado
    monkeypatch.setattr(db, "now", lambda: QUARTA.isoformat())
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path, agora=QUARTA))
    assert r["situacao"] == "AVISO" and "com o edital liberado" in r["relato"]
    assert _ler(db, "SELECT id FROM pt_editais") == []


def test_a_confirmada_vai_para_lavrar_e_nao_se_pergunta_mais(db, rede, tmp_path):
    _nao_entregue(db, "8101/1")
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    rede.estado = "INTIMADO"
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert "confirmada, a lavrar" in r["relato"] and len(rede.perguntas) == 1
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert len(rede.perguntas) == 1
    assert _ler(db, "SELECT id FROM pt_atos WHERE tipo='INTIMACAO'") == []


def test_pergunta_so_pelas_abertas(db, rede, tmp_path):
    """Com uma encerrada e uma aberta, só a aberta vai à rede."""
    encerrada, _ = _nao_entregue(db, "8101/1")
    _nao_entregue(db, "8102/1", chave="21000000000000000000025")
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    with db.transaction() as con:
        banco(con).escrever("UPDATE rs_intimacoes SET estado='SEM_RESPOSTA' "
                            "WHERE titulo_id=%s", (encerrada,))
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert len(rede.perguntas) == 1
    linhas = _ler(db, "SELECT titulo_id, consultado_em FROM rs_intimacoes")
    assert [bool(r["consultado_em"]) for r in linhas
            if r["titulo_id"] == encerrada] == [False]


@pytest.mark.parametrize("envio, desfecho, frase", [
    (API.ResolveError("a conexão caiu"), PP.INCERTO, "resposta incerta"),
    ({"status": 502, "json": None, "texto": "bad gateway"}, PP.INCERTO, "deu erro"),
    ({"status": 400, "json": {"message": "Body inválido"}, "texto": ""},
     PP.FALHOU, "a Resolve recusou"),
])
def test_a_falha_do_envio(db, rede, tmp_path, envio, desfecho, frase):
    _nao_entregue(db, "8101/1")
    rede.envio = envio
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and frase in r["relato"]
    assert _passos(db) == [desfecho] and _ler(db, "SELECT id FROM rs_intimacoes") == []
    rede.envio = None
    PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert len(rede.lotes) == (1 if desfecho == PP.INCERTO else 2)


def test_sem_endereco_para_antes_da_rede(db, rede, tmp_path):
    tid, _ = _nao_entregue(db, "8101/1")
    with db.transaction() as con:
        banco(con).escrever("UPDATE pt_devedores SET cep='' WHERE titulo_id=%s", (tid,))
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert rede.lotes == [] and "não saiu" in r["relato"] and _passos(db) == [PP.FALHOU]


def test_sustado_e_com_dois_devedores_ficam_com_a_pessoa(db, rede, tmp_path, monkeypatch):
    sustado, _ = _nao_entregue(db, "8101/1")
    dois, _ = _nao_entregue(db, "8102/1")
    monkeypatch.setattr(PT, "sustacao_em_vigor",
                        lambda con, tid: {"id": 1} if int(tid) == sustado else None)
    with db.transaction() as con:
        banco(con).escrever("INSERT INTO pt_devedores (titulo_id, nome) VALUES (%s, %s)",
                            (dois, "BELTRANO DE TAL"))
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert rede.lotes == [] and r["situacao"] == "AVISO"
    assert "o título está sustado" in r["relato"] and "2 devedores" in r["relato"]


def test_o_teto_do_dia_segura_o_resto(db, rede, tmp_path):
    _nao_entregue(db, "8101/1")
    _nao_entregue(db, "8102/1", chave="21000000000000000000025")
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path, teto=1))
    assert len(rede.lotes) == 1 and "teto do dia" in r["relato"]


def test_sabado_e_sem_chave_nao_agem(db, rede, tmp_path, monkeypatch):
    _nao_entregue(db, "8101/1")
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path, agora=datetime(2026, 10, 17, 10, 0)))
    assert "não é dia útil" in r["relato"]
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: False)
    r = PRSA.intimar_pela_resolve(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "chave de produção" in r["relato"]
    assert rede.lotes == [] and rede.perguntas == []


def test_o_processo_nasce_no_catalogo_com_o_teto():
    assert "protesto_resolve_automacao" in PROC.MODULOS_COM_PROCESSOS
    [proc] = PRSA.CATALOGO
    assert proc["codigo"] == PRSA.CODIGO
    assert proc["parametros"][PP.PARAMETRO_DO_TETO] == PRSA.TETO_DE_FABRICA
    assert proc["funcao"].endswith(".intimar_pela_resolve")
