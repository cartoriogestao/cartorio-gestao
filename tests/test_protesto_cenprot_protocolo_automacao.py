"""O PROTOCOLO DO PEDIDO DEVOLVIDO À CENPROT SEM O CLIQUE — PR012, fase 4, 16/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina conta e não chama a CENPROT;
      - ligada, devolve o protocolo do pedido cujo título já foi apontado, com
        os cinco campos da tela (código do pedido, chave, protocolo, dia do
        apontamento, retirada sugerida); a pendência fica ENVIADA, decidida
        pelo robô, e a rodada seguinte não manda de novo;
      - manda só a pendência que ela decidiu: a decidida por uma pessoa espera;
      - a recusa da Central fica FALHOU, a pendência fica DECIDIDA com a
        resposta, e a rotina não a manda de novo;
      - a falha de rede fica INCERTO, e a rotina não manda de novo;
      - pedido sem título, sem chave ou sem retirada calculável fica com a
        pessoa, com o motivo, e o prazo vencido aparece no relato;
      - não envia em dia sem expediente nem sem a credencial de produção;
      - o processo nasce no catálogo com o teto.

A CENPROT É SEMPRE SIMULADA (`cenprot_api.protocolar_pedidos`): nenhuma chamada
sai. Dado fictício em tudo.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import automacao_processos as PROC  # noqa: E402
import centrais_cred as CRED  # noqa: E402
import cenprot_api as API  # noqa: E402
import cenprot_pendencias as PEND  # noqa: E402
import cn_schema as CN  # noqa: E402
import protesto as PT  # noqa: E402
import protesto_cenprot_protocolo_automacao as PCPA  # noqa: E402
import protesto_passos as PP  # noqa: E402
from bd_nativo import banco  # noqa: E402

AGORA = datetime(2026, 12, 16, 10, 0)          # quarta-feira
APONTADO = "2026-12-10T09:09:45"
SV = {"unit_name": "SERVENTIA EXTRAJUDICIAL DE CIDADE EXEMPLO",
      "serventia_titular": "MARIO EXEMPLO DOS SANTOS",
      "serventia_titulo": "Tabelião e Oficial de Registro",
      "ri_cns": "000000", "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
CHAVE = "21000000000000000000017"
RETIRADA = {"centavos": 56619, "reais": "566.19", "motivo": "somado da tabela"}


@pytest.fixture
def casa(cg_casa, monkeypatch):
    db = cg_casa["db"]
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")
    monkeypatch.setattr(PEND, "retirada_sugerida", lambda con, p, *, hoje: dict(RETIRADA))
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)
    return cg_casa


def _titulo(db, numero: str, *, chave: str | None = CHAVE) -> tuple[int, str]:
    """Um título da CENPROT apontado. Devolve (id, protocolo)."""
    with db.transaction() as con:
        dados = {
            "apresentante_codigo": "CENPROT", "apresentante_nome": "CREDOR EXEMPLO",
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
        tid = PT.cadastrar_titulo(con, dados, origem="CENPROT",
                                  origem_chave=f"pedido:{numero}", agora=APONTADO)
        PT.lancar_apontamento(con, tid, sv=SV, agora=APONTADO, data_extenso="x",
                              origem="CENPROT")
        banco(con).escrever("UPDATE pt_titulos SET chave_cenprot=%s WHERE id=%s",
                            (chave, tid))
        protocolo = banco(con).valor("SELECT protocolo FROM pt_titulos WHERE id=%s", (tid,))
    return tid, protocolo


def _pedido(db, codigo: int, *, titulo_id: int | None, situacao: str = CN.PENDENTE,
            baixada: str = "2026-12-10T09:09:44") -> int:
    with db.transaction() as con:
        return int(banco(con).valor(
            """INSERT INTO cn_pendencias (especie, ambiente, codigo, titulo_id, teor,
                                          resumo, baixada_em, situacao)
               VALUES (%s, %s, %s, %s, %s, '', %s, %s) RETURNING id""",
            (CN.PEDIDO_PROTESTO, CRED.PRODUCAO, str(codigo), titulo_id,
             json.dumps({"cd_pedido_protesto": codigo}), baixada, situacao)))


def _pendencia(db, pid: int) -> dict:
    with db.connect() as con:
        return dict(banco(con).um("SELECT * FROM cn_pendencias WHERE id=%s", (pid,)))


def _passos(db) -> list[str]:
    with db.connect() as con:
        return [r["situacao"] for r in banco(con).ler(
            "SELECT situacao FROM pt_passos WHERE processo=%s ORDER BY id", (PCPA.CODIGO,))]


def _cenprot(monkeypatch, *respostas) -> list:
    """A CENPROT simulada: cada chamada leva a próxima resposta."""
    chamadas: list = []
    fila = list(respostas)

    def protocolar(itens, ambiente=None, *, pasta=None):
        chamadas.append([dict(i) for i in itens])
        r = fila.pop(0)
        if isinstance(r, BaseException):
            raise r
        return r
    monkeypatch.setattr(API, "protocolar_pedidos", protocolar)
    return chamadas


def _aceito(codigo: int) -> dict:
    return {"successo": True, "menssagem": "Protocolizacao em lote processada com sucesso.",
            "data": {"total": 1, "sucesso": 1, "com_erro": 0,
                     "processados": [{"cd_pedido_protesto": codigo, "successo": True}]}}


def _ctx(db, tmp_path, *, pode_agir=True, agora=AGORA):
    return PROC.Contexto(db=db, agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PCPA.CODIGO, "pode_agir": pode_agir,
                                   "parametros": {PP.PARAMETRO_DO_TETO:
                                                  PCPA.TETO_DE_FABRICA}})


def test_desligada_so_conta(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, _ = _titulo(db, "8001/1")
    pid = _pedido(db, 3925045, titulo_id=tid)
    chamadas = _cenprot(monkeypatch)
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "prazo de 3 dias úteis vencido" in r["relato"]
    assert chamadas == [] and r["acoes"] == []
    assert _pendencia(db, pid)["situacao"] == CN.PENDENTE


def test_ligada_devolve_o_protocolo_com_os_cinco_campos(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, protocolo = _titulo(db, "8001/1")
    pid = _pedido(db, 3925045, titulo_id=tid)
    chamadas = _cenprot(monkeypatch, _aceito(3925045))
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert chamadas == [[{"cd_pedido_protesto": 3925045, "cd_chave_unica": CHAVE,
                          "nm_nr_protocolo": protocolo, "dt_protocolo": "2026-12-10",
                          "vl_retirada": 566.19}]]
    [acao] = r["acoes"]
    assert acao["pendencia_id"] == pid and acao["protocolo"] == protocolo
    assert r["situacao"] == "OK" and "Protocolo devolvido à CENPROT" in r["relato"]
    p = _pendencia(db, pid)
    assert p["situacao"] == CN.ENVIADA
    assert p["decidida_por"] == PCPA.QUEM and p["enviada_por"] == PCPA.QUEM
    assert _passos(db) == [PP.FEITO]
    # A RODADA SEGUINTE NÃO MANDA DE NOVO.
    r2 = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert r2["situacao"] == "OK" and len(chamadas) == 1


def test_manda_so_a_que_ela_decidiu(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, _ = _titulo(db, "8001/1")
    outro, _ = _titulo(db, "8002/1")
    pid = _pedido(db, 3925045, titulo_id=tid)
    da_pessoa = _pedido(db, 4055339, titulo_id=outro)
    with db.transaction() as con:
        PEND.decidir(con, da_pessoa, decisao={"cd_pedido_protesto": 4055339,
                                              "vl_retirada": 1.0},
                     quem="mario", agora="2026-12-16T09:00:00")
    chamadas = _cenprot(monkeypatch, _aceito(3925045))
    PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert [[c["cd_pedido_protesto"] for c in lote] for lote in chamadas] == [[3925045]]
    assert _pendencia(db, pid)["situacao"] == CN.ENVIADA
    assert _pendencia(db, da_pessoa)["situacao"] == CN.DECIDIDA


def test_a_recusa_fica_FALHOU_e_nao_se_repete(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, _ = _titulo(db, "8001/1")
    pid = _pedido(db, 3925045, titulo_id=tid)
    recusa = {"successo": True, "data": {"processados": [
        {"cd_pedido_protesto": 3925045, "successo": False,
         "mensagem": "Pedido já protocolado"}]}}
    chamadas = _cenprot(monkeypatch, recusa)
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "recusou" in r["relato"]
    p = _pendencia(db, pid)
    assert p["situacao"] == CN.DECIDIDA and "já protocolado" in p["resposta"]
    assert _passos(db) == [PP.FALHOU]
    PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert len(chamadas) == 1


def test_a_falha_de_rede_fica_INCERTO_e_nao_se_repete(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, _ = _titulo(db, "8001/1")
    pid = _pedido(db, 3925045, titulo_id=tid)
    chamadas = _cenprot(monkeypatch, API.CenprotError("a conexão caiu"))
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "confira na Gestão de Pedidos" in r["relato"]
    assert _pendencia(db, pid)["situacao"] == CN.DECIDIDA
    assert _passos(db) == [PP.INCERTO]
    PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert len(chamadas) == 1


def test_o_que_falta_fica_com_a_pessoa_com_o_motivo(casa, tmp_path, monkeypatch):
    db = casa["db"]
    sem_chave, _ = _titulo(db, "8001/1", chave=None)
    _pedido(db, 1001, titulo_id=None)
    _pedido(db, 1002, titulo_id=sem_chave)
    chamadas = _cenprot(monkeypatch)
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert r["situacao"] == "AVISO" and chamadas == []
    assert "ainda não virou título" in r["relato"]
    assert "sem a chave única" in r["relato"]
    assert "prazo vencido" in r["relato"]


def test_retirada_que_nao_se_calcula_nao_vira_zero(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, _ = _titulo(db, "8001/1")
    _pedido(db, 3925045, titulo_id=tid)
    monkeypatch.setattr(PEND, "retirada_sugerida", lambda con, p, *, hoje: {
        "centavos": None, "reais": "", "motivo": "fora de faixa"})
    chamadas = _cenprot(monkeypatch)
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert chamadas == [] and "a retirada não se calcula: fora de faixa" in r["relato"]


def test_nao_envia_em_sabado_nem_sem_credencial(casa, tmp_path, monkeypatch):
    db = casa["db"]
    tid, _ = _titulo(db, "8001/1")
    pid = _pedido(db, 3925045, titulo_id=tid)
    chamadas = _cenprot(monkeypatch)
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path, agora=datetime(2026, 12, 19, 10, 0)))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"]
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: False)
    r = PCPA.protocolar_os_pedidos(_ctx(db, tmp_path))
    assert r["situacao"] == "ERRO" and "credencial" in r["relato"]
    assert chamadas == [] and _pendencia(db, pid)["situacao"] == CN.PENDENTE


def test_o_processo_nasce_no_catalogo_com_o_teto():
    assert "protesto_cenprot_protocolo_automacao" in PROC.MODULOS_COM_PROCESSOS
    [proc] = PCPA.CATALOGO
    assert proc["codigo"] == PCPA.CODIGO
    assert proc["parametros"][PP.PARAMETRO_DO_TETO] == PCPA.TETO_DE_FABRICA
    assert proc["funcao"].endswith(".protocolar_os_pedidos")
