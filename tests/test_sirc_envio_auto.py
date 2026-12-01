"""O envio automático ao SIRC (A025, 30/11/2026): as travas, antes do envio."""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import automacao as AU                                           # noqa: E402
import automacao_processos as PROC                               # noqa: E402
import centrais_cred as CRED                                     # noqa: E402
import rc_centrais_na_lavratura as LAV                           # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
import sirc_cliente as SC                                        # noqa: E402
import sirc_envio_auto as AUTO                                   # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from gestor_schema import init_gestor_schema                     # noqa: E402

AGORA = datetime(2026, 11, 30, 15, 30)
REGUAS = {(LAV, "o_que_falta"): LAV.o_que_falta, (SIRC, "o_que_falta"): SIRC.o_que_falta,
          (SIRC, "faltas_so_da_remessa"): SIRC.faltas_so_da_remessa}


def _mat(termo, tipo):
    return RCM.compor(cns="000000", ano=2026, livro_tipo=tipo, livro=5,
                      folha=290, termo=termo)


def _relatorio(m, ok="true", mensagem=""):
    return ("<relatorioProcessamento><resultadoInclusaoRegistroCivil>"
            f"<matricula>{m}</matricula><mensagem>{mensagem}</mensagem>"
            f"<operacao>INSERCAO</operacao><operacaoSucesso>{ok}</operacaoSucesso>"
            "</resultadoInclusaoRegistroCivil></relatorioProcessamento>")


class Sirc:
    """O SIRC de mentira: guarda o que recebeu e responde o que mandarem."""
    def __init__(self):
        self.chamadas, self.resposta = [], None

    def enviar(self, especie, conteudo, *, cns, prazo=120, pasta=None):
        m = self.matriculas[len(self.chamadas)]
        self.chamadas.append(m)
        r = self.resposta or _relatorio
        if isinstance(r, Exception):
            raise r
        return r(m) if callable(r) else r


@pytest.fixture()
def casa(cg_casa, monkeypatch, tmp_path):
    con = sqlite3.connect(cg_casa["banco"])
    con.row_factory = sqlite3.Row
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('ri_cns','000000')")
    init_gestor_schema(con)
    con.commit()
    db = cg_casa["db"]
    with db.transaction() as c:
        AU.semear(c, AGORA)
    sirc = Sirc()
    monkeypatch.setattr(SC, "enviar", sirc.enviar)
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)
    monkeypatch.setattr(LAV, "o_que_falta", lambda con, i, **k: [])
    monkeypatch.setattr(SIRC, "o_que_falta", lambda con, r: [])
    monkeypatch.setattr(SIRC, "faltas_so_da_remessa", lambda con, r: [])
    yield {"con": con, "db": db, "sirc": sirc, "pasta": tmp_path}
    con.close()


def _assento(casa, termo, *, especie="NASCIMENTO", data="2026-11-27",
             criado="2026-11-27T10:00", matricula=None, **extra):
    tipo = {"NASCIMENTO": "1", "OBITO": "4"}[especie]
    m = _mat(termo, tipo) if matricula is None else matricula
    campos = {"serie": {"NASCIMENTO": "RC_A", "OBITO": "RC_C"}[especie], "especie": especie,
              "numero": termo, "nome": f"PESSOA {termo}", "data_ato": data,
              "data_fato": "2026-11-20", "situacao": "ATIVO", "origem": "MANUAL",
              "criado_em": criado, "matricula": m, "ibge_local_nascimento": 1, **extra}
    cur = casa["con"].execute(
        f"INSERT INTO rc_assentos({', '.join(campos)}) VALUES({', '.join('?' * len(campos))})",
        tuple(campos.values()))
    casa["con"].commit()
    casa["sirc"].matriculas = getattr(casa["sirc"], "matriculas", []) + [m]
    return int(cur.lastrowid)


def _rodar(casa, *, pode_agir=True, estado=None, agora=AGORA, alterado_em="2026-11-30T08:00:00",
           **parametros):
    with casa["db"].connect() as con:
        p = dict(AU.por_codigo(con, AUTO.CODIGO))
    p.update(pode_agir=pode_agir, estado=estado or {}, alterado_em=alterado_em,
             parametros={**p["parametros"], **parametros})
    ctx = PROC.Contexto(db=casa["db"], agora=agora, pasta_dados=casa["pasta"], raiz=RAIZ,
                        processo=p)
    casa["pausas"] = []
    return AUTO.rodar(ctx, dormir=casa["pausas"].append)


def _envios(casa):
    return casa["con"].execute("SELECT * FROM ge_envios WHERE central='SIRC'").fetchall()


def test_nasce_desligado_sem_pode_agir_e_no_piloto_vazio(casa):
    with casa["db"].connect() as con:
        p = AU.por_codigo(con, AUTO.CODIGO)
    assert p["ativo"] is False and p["pode_agir"] is False
    assert p["parametros"]["modo"] == "PILOTO" and p["parametros"]["piloto_ids"] == []
    assert int(p["max_tentativas"]) == 1


def test_sem_pode_agir_so_mede(casa):
    i = _assento(casa, 1)
    r = _rodar(casa, pode_agir=False, modo="GERAL", piloto_ids=[i])
    assert casa["sirc"].chamadas == [] and _envios(casa) == []
    assert r["acoes"] == [] and "só medi" in r["relato"]


def test_piloto_so_manda_o_id_escrito(casa):
    i, _ = _assento(casa, 1), _assento(casa, 2)
    assert _rodar(casa)["acoes"] == []
    r = _rodar(casa, piloto_ids=[i])
    assert [a["assento_id"] for a in r["acoes"]] == [i]
    assert len(casa["sirc"].chamadas) == 1 and len(_envios(casa)) == 1


def test_modo_desconhecido_e_piloto(casa):
    _assento(casa, 1)
    assert _rodar(casa, modo="tudo")["acoes"] == []


def test_aceito_tem_baixa_e_o_relato_nao_traz_nome(casa):
    i = _assento(casa, 1)
    r = _rodar(casa, modo="GERAL")
    assert r["situacao"] == "OK" and len(_envios(casa)) == 1
    assert _envios(casa)[0]["referencia"].startswith(f"rc_assentos:{i}:")
    assert "PESSOA" not in str(r)


def test_recusado_nao_tem_baixa_e_nao_volta_sozinho(casa):
    _assento(casa, 1)
    casa["sirc"].resposta = lambda m: _relatorio(m, "false", "Motivo")
    r = _rodar(casa, modo="GERAL")
    assert r["situacao"] == "AVISO" and _envios(casa) == []
    assert _rodar(casa, modo="GERAL")["acoes"] == []
    assert len(casa["sirc"].chamadas) == 1


@pytest.mark.parametrize("resposta", [SC.SircClienteError("rede caiu"), "PROTOCOLO 123"])
def test_incerto_para_e_nao_repete_nem_depois_de_retomar(casa, resposta):
    _assento(casa, 1)
    _assento(casa, 2)
    casa["sirc"].resposta = resposta
    r = _rodar(casa, modo="GERAL")
    assert r["situacao"] == "ERRO" and len(casa["sirc"].chamadas) == 1 and _envios(casa) == []
    parado = _rodar(casa, modo="GERAL", estado=r["estado"])
    assert parado["situacao"] == "ERRO" and len(casa["sirc"].chamadas) == 1
    casa["sirc"].resposta = None
    depois = _rodar(casa, modo="GERAL", estado=r["estado"], alterado_em="2026-11-30T16:00:00")
    assert len(depois["acoes"]) == 1
    assert len(casa["sirc"].chamadas) == 2 and casa["sirc"].chamadas[0] != casa["sirc"].chamadas[1]


def test_falha_soap_para_mas_nao_gasta_a_tentativa(casa):
    i = _assento(casa, 1)
    casa["sirc"].resposta = SC.SircRecusou("Usuário/senha inválido")
    r = _rodar(casa, modo="GERAL")
    assert r["situacao"] == "ERRO" and "parado" in r["estado"]
    with casa["db"].connect() as con:
        assert i not in AUTO.ja_tentados(con)
    _rodar(casa, modo="GERAL", estado=r["estado"])
    assert len(casa["sirc"].chamadas) == 1


def test_a_tentativa_fica_escrita_antes_de_sair(casa, monkeypatch):
    i = _assento(casa, 1)

    def _cai(*a, **k):
        raise KeyboardInterrupt

    monkeypatch.setattr(SC, "enviar", _cai)
    with pytest.raises(KeyboardInterrupt):
        _rodar(casa, modo="GERAL")
    with casa["db"].connect() as con:
        assert i in AUTO.ja_tentados(con)


def test_obito_primeiro_um_por_minuto_e_limite(casa):
    _assento(casa, 1)
    o = _assento(casa, 2, especie="OBITO")
    casa["sirc"].matriculas.reverse()
    r = _rodar(casa, modo="GERAL", limite_por_rodada=2)
    assert [a["assento_id"] for a in r["acoes"]][0] == o and len(r["acoes"]) == 2
    assert casa["pausas"] == [SIRC.INTERVALO_MINIMO_SEGUNDOS + 1]
    assert _rodar(casa, modo="GERAL", limite_por_rodada=1)["acoes"] == []


def test_o_que_foi_a_crc_nao_vai_por_aqui(casa):
    i = _assento(casa, 1)
    casa["con"].execute("INSERT INTO rc_crc_lotes (canal, ambiente, quantos, resposta, nota, "
                        "enviado_em, enviado_por) VALUES ('MANUAL','',1,'','','2026-11-28','X')")
    casa["con"].execute("INSERT INTO rc_crc_lote_assentos (lote_id, assento_id) VALUES "
                        "((SELECT MAX(id) FROM rc_crc_lotes), ?)", (i,))
    casa["con"].commit()
    assert _rodar(casa, modo="GERAL")["acoes"] == []


def test_matricula_repetida_antigo_carencia_e_acervo_nao_vao(casa):
    m = _mat(9, "1")
    _assento(casa, 1, matricula=m)
    _assento(casa, 2, matricula=m)
    _assento(casa, 3, data="2026-11-01")
    _assento(casa, 4, criado="2026-11-30T14:30")
    _assento(casa, 5, origem="ACERVO")
    r = _rodar(casa, modo="GERAL")
    assert r["acoes"] == [] and casa["sirc"].chamadas == []


def test_achado_critico_aberto_segura(casa):
    i = _assento(casa, 1)
    casa["con"].execute(
        """INSERT INTO ge_achados (chave, regra, gravidade, setor, titulo, primeiro_visto_em,
               ultimo_visto_em) VALUES (?, 'RCPN_X', 'CRITICO', 'RCPN', 'T', 'a', 'a')""",
        (f"RCPN_X:rc_assentos:{i}",))
    casa["con"].commit()
    assert _rodar(casa, modo="GERAL")["acoes"] == []


def test_ficha_incompleta_nao_vai(casa, monkeypatch):
    _assento(casa, 1)
    monkeypatch.setattr(LAV, "o_que_falta", lambda con, i, **k: [{"central": "CRC", "falta": "x"}])
    assert _rodar(casa, modo="GERAL")["acoes"] == []


def test_as_reguas_de_verdade_seguram_o_obito_sem_natureza(casa, monkeypatch):
    """Sem os dublês: o óbito sem natureza e sem estado civil nem é candidato."""
    for (modulo, nome), funcao in REGUAS.items():
        monkeypatch.setattr(modulo, nome, funcao)
    i = _assento(casa, 1, especie="OBITO")
    r = _rodar(casa, modo="GERAL")
    assert r["acoes"] == [] and casa["sirc"].chamadas == []
    assert r["achados"][0]["fora"] == {"ficha incompleta": [i]}


def test_alteracao_nao_vai(casa, monkeypatch):
    i = _assento(casa, 1)
    p = {"assento_id": i, "onde": "rc_atos", "atos": [{"data_ato": "2026-11-28"}],
         "data_ato": "2026-11-27", "tipo": "NASCIMENTO", "matricula": _mat(1, "1")}
    monkeypatch.setattr(SIRC, "pendentes_de_remessa", lambda con: [p])
    assert _rodar(casa, modo="GERAL")["acoes"] == []


def test_sem_credencial_avisa_e_nao_tenta(casa, monkeypatch):
    i = _assento(casa, 1)
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: False)
    r = _rodar(casa, modo="GERAL")
    assert r["situacao"] == "AVISO" and casa["sirc"].chamadas == []
    with casa["db"].connect() as con:
        assert i not in AUTO.ja_tentados(con)
