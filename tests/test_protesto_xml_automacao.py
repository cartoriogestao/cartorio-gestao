"""O XML DIÁRIO DA CENPROT GERADO SEM O CLIQUE — PR012, fase 2, 09/12/2026.

O QUE ESTES TESTES GUARDAM
      - desligada («pode agir» apagado), a rotina só conta: nenhum arquivo nasce;
      - ligada, gera o P do protesto pronto pela mesma `gerar` da tela, marca o
        ato, diz quem gerou e se identifica como robô na auditoria; a rodada
        seguinte não repete;
      - o protesto sem o instrumento assinado fica fora com o motivo, e nada se
        gera;
      - sem os códigos da casa, não gera e a rodada é ERRO;
      - não gera em dia sem expediente;
      - o processo nasce no catálogo.

Dado fictício em tudo, o mesmo título «pronto» dos testes da tela do XML.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import automacao_processos as PROC
import protesto_xml_automacao as PXA
from bd_nativo import banco
from test_protesto_aviso_web import s  # noqa: F401
from test_protesto_cenprot_xml_tela import (_codigos_da_casa, chave_e_cert,  # noqa: F401
                                            pronto)
from test_protesto_emissao_lote import _db

RAIZ = Path(__file__).resolve().parent.parent

#: Quinta, 15/10/2026, 11:00; o protesto foi lavrado na quarta.
AGORA = datetime(2026, 10, 15, 11, 0)


def _com_responsavel(s) -> None:
    """O robô responde pelo responsável das rotinas: sem ADMIN, a auditoria
    acusa «sem mandante»."""
    db = _db(s)
    if not db.list_users():
        db.create_user("mario", "Mario Exemplo", "Senha#12345", "ADMIN")


def _ctx(s, tmp_path, *, pode_agir=True, agora=AGORA):
    return PROC.Contexto(db=_db(s), agora=agora, pasta_dados=tmp_path, raiz=RAIZ,
                         processo={"codigo": PXA.CODIGO, "parametros": {},
                                   "pode_agir": pode_agir})


def _arquivos(s) -> list[dict]:
    with _db(s).connect() as con:
        return [dict(r) for r in banco(con).ler(
            "SELECT id, letra, dia, nome_arquivo, titulos, gerado_por "
            "FROM pt_cenprot_xml ORDER BY id")]


def test_desligada_so_conta(pronto, s, tmp_path):
    _codigos_da_casa(s)
    r = PXA.gerar_os_xml(_ctx(s, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and "só conta" in r["relato"]
    assert "1 protesto(s) prontos para o P" in r["relato"]
    assert r["acoes"] == [] and _arquivos(s) == []


def test_ligada_gera_o_p_marca_e_nao_repete(pronto, s, tmp_path):
    _codigos_da_casa(s)
    _com_responsavel(s)
    r = PXA.gerar_os_xml(_ctx(s, tmp_path))
    [arq] = _arquivos(s)
    assert arq["letra"] == "P" and arq["dia"] == "2026-10-15" and arq["titulos"] == 1
    assert arq["nome_arquivo"] == "MA-2199999-01-P-20261015-01.xml"
    assert arq["gerado_por"] == PXA.GERADO_PELA_AUTOMACAO
    [acao] = r["acoes"]
    assert acao["xml_id"] == arq["id"] and acao["titulos"] == 1
    assert r["situacao"] == "AVISO" and "subir no portal" in r["relato"]
    with _db(s).connect() as con:
        bd = banco(con)
        assert bd.valor("SELECT cenprot_xml_id FROM pt_atos WHERE titulo_id = %s "
                        "AND tipo = 'PROTESTO'", (pronto,)) == arq["id"]
        audit = bd.um("SELECT agente, a_mando_de FROM audit_logs "
                      "WHERE action = 'PROTESTO_CENPROT_XML_GERADO'")
        assert audit["agente"] == PXA.AGENTE and audit["a_mando_de"]
    de_novo = PXA.gerar_os_xml(_ctx(s, tmp_path, agora=AGORA.replace(hour=16)))
    assert de_novo["situacao"] == "OK" and de_novo["acoes"] == []
    assert len(_arquivos(s)) == 1


def test_sem_instrumento_assinado_fica_fora_com_o_motivo(pronto, s, tmp_path):
    _codigos_da_casa(s)
    with _db(s).transaction() as con:
        banco(con).escrever("UPDATE as_documentos SET caminho_assinado = NULL")
    r = PXA.gerar_os_xml(_ctx(s, tmp_path))
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    assert "1 ato(s) do P esperam o que falta" in r["relato"]
    assert "instrumento" in r["relato"]
    assert _arquivos(s) == []


def test_sem_os_codigos_da_casa_nao_gera(pronto, s, tmp_path):
    r = PXA.gerar_os_xml(_ctx(s, tmp_path))
    assert r["situacao"] == "ERRO" and "Não gerou" in r["relato"]
    assert _arquivos(s) == []


def test_nao_gera_em_dia_sem_expediente(pronto, s, tmp_path):
    _codigos_da_casa(s)
    r = PXA.gerar_os_xml(_ctx(s, tmp_path, agora=datetime(2026, 10, 17, 11, 0)))
    assert r["situacao"] == "AVISO" and "não é dia útil" in r["relato"]
    assert _arquivos(s) == []


def test_sem_ato_e_ok(s, tmp_path):
    r = PXA.gerar_os_xml(_ctx(s, tmp_path))
    assert r["situacao"] == "OK" and r["acoes"] == []


def test_o_processo_nasce_no_catalogo():
    [semente] = [x for x in PROC.sementes_de_outros_modulos() if x["codigo"] == PXA.CODIGO]
    assert semente["alvo"] == "protesto_xml_automacao:gerar_os_xml"
    assert semente["setor"] == "PROTESTO"
