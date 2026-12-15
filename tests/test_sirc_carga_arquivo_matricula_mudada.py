"""O lote com a matrícula refeita depois do envio (T075-B, decisão do titular de
14/12/2026, «Aceitar e marcar»).

O QUE ESTES TESTES GUARDAM
    · a importação aceita o arquivo do lote em que um assento está pela
      matrícula que tinha no envio, com a troca registrada na auditoria DEPOIS
      do envio (`RCPN_ASSENTO_CORRIGIDO`, «matricula» nos campos e o de/para);
      o assento fica marcado no arquivo guardado, e a tela mostra;
    · sem a auditoria, com a troca de antes do envio, com o «de» que não está
      no arquivo, ou com o registro de antes que é o de outro assento do lote,
      recusa o arquivo inteiro, como antes;
    · os termos que andaram juntos: a matrícula de agora de um é a de antes do
      outro — o registro achado pela de agora seria o do outro, e não vale;
    · a importação de novo continua idempotente, e a marca não muda;
    · a coluna nova nasce na tabela que o T075-A já criou, e a leitura da
      tabela sem ela não quebra;
    · na tela da alteração, só o assento da matrícula mudada não compara nem
      envia; o outro do lote segue com o mesmo arquivo guardado.

**O SIRC nunca é chamado**. Nomes e matrículas daqui são inventados.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_matricula as RCM                                       # noqa: E402
import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_carga_arquivo as SCA                                 # noqa: E402
from bd_nativo import banco                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    CNS, _con, _matricula, _nascimento, _preparar, _relatorio, _sirc, _token,
    casa)
from test_sirc_carga_arquivo import (                            # noqa: E402
    _guardados, _importar, _lote, _texto)

pytestmark = pytest.mark.lento

#: Depois do envio das cargas de teste (`_envio`: 04/12/2026 20h25).
DEPOIS = "2026-12-14T15:00:00"


def _outra_matricula(termo: int) -> str:
    return RCM.compor(cns=CNS, ano=1980, livro_tipo="1", livro=7, folha=190,
                      termo=termo)


def _trocar_matricula(casa, aid, nova, *, ts=DEPOIS, de=None, auditar=True):
    """Refaz a matrícula do assento como «Editar informações»: a ficha e a
    linha da auditoria, com o de/para (só os dígitos, como na produção)."""
    antes = re.sub(r"\D", "", _matricula(casa, aid))
    con = _con(casa)
    con.execute("UPDATE rc_assentos SET matricula=? WHERE id=?", (nova, aid))
    if auditar:
        con.execute(
            "INSERT INTO audit_logs (ts, action, entity_type, entity_id, details) "
            "VALUES (?, ?, 'rc_assentos', ?, ?)",
            (ts, ALTA.ACAO_DA_CORRECAO, aid, json.dumps({
                "motivo": "termo corrigido no livro (exemplo)",
                "campos": ["matricula"],
                "de_para": {"matricula": {"de": de or antes,
                                          "para": re.sub(r"\D", "", nova)}}})))
    con.commit()


def _dois(casa):
    a = _nascimento(casa)
    b = _nascimento(casa, nome="OUTRO EXEMPLO DE TAL", numero=42)
    return a, b, _lote(casa, a, b)


# ------------------------------------------------ a importação


def test_aceita_e_marca_o_assento_com_a_matricula_refeita(casa):
    a, b, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001))
    html = _texto(_importar(casa, mrc))
    assert "guardado como o arquivo da carga-acervo-001" in html
    assert "1 assento(s) do lote estão no arquivo pela matrícula de antes" in html
    g = _guardados(casa)["carga-acervo-001"]
    assert [x["assento"] for x in g["matricula_mudada"]] == [a]
    assert g["matricula_mudada"][0]["em"] == DEPOIS
    auditoria = _con(casa).execute(
        "SELECT details FROM audit_logs WHERE action=?",
        ("SIRC_CARGA_ARQUIVO_IMPORTADO",)).fetchall()
    assert json.loads(auditoria[0]["details"])["matricula_mudada"] == [a]
    # a lista dos lotes mostra o assento marcado
    lista = _texto(casa["c"].get("/rcpn/sirc/carga/arquivos"))
    assert "1 pela matrícula de antes" in lista
    assert f"/rcpn/{a}/sirc-alteracao-acervo" in lista
    # de novo: idempotente, e a marca não muda
    assert "já estava guardado" in _texto(_importar(casa, mrc))
    assert _guardados(casa)["carga-acervo-001"]["matricula_mudada"] == g["matricula_mudada"]


def test_o_lote_sem_troca_nao_marca_nada(casa):
    _, _, mrc = _dois(casa)
    html = _texto(_importar(casa, mrc))
    assert "guardado como o arquivo" in html
    assert "estão no arquivo pela matrícula de antes" not in html
    assert _guardados(casa)["carga-acervo-001"]["matricula_mudada"] == []
    linha = _con(casa).execute("SELECT matricula_mudada FROM sirc_carga_arquivos").fetchone()
    assert linha["matricula_mudada"] is None


def test_sem_a_auditoria_recusa_como_antes(casa):
    a, _, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001), auditar=False)
    html = _texto(_importar(casa, mrc))
    assert "não estão nele uma vez só" in html and f"assento {a}" in html
    assert _guardados(casa) == {}


def test_a_troca_antes_do_envio_nao_vale(casa):
    a, _, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001), ts="2026-12-01T10:00:00")
    assert "não estão nele uma vez só" in _texto(_importar(casa, mrc))
    assert _guardados(casa) == {}


def test_o_de_que_nao_esta_no_arquivo_recusa(casa):
    a, _, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001),
                      de=re.sub(r"\D", "", _outra_matricula(7002)))
    assert "não estão nele uma vez só" in _texto(_importar(casa, mrc))
    assert _guardados(casa) == {}


def test_a_auditoria_sem_o_campo_matricula_nao_prova(casa):
    a, _, mrc = _dois(casa)
    antes = re.sub(r"\D", "", _matricula(casa, a))
    _trocar_matricula(casa, a, _outra_matricula(7001), auditar=False)
    con = _con(casa)
    con.execute("INSERT INTO audit_logs (ts, action, entity_type, entity_id, details) "
                "VALUES (?, ?, 'rc_assentos', ?, ?)",
                (DEPOIS, ALTA.ACAO_DA_CORRECAO, a, json.dumps({
                    "campos": ["pessoa:MAE"],
                    "de_para": {"matricula": {"de": antes, "para": "x"}}})))
    con.commit()
    assert "não estão nele uma vez só" in _texto(_importar(casa, mrc))


def test_o_registro_de_antes_que_e_de_outro_assento_recusa(casa):
    """A auditoria diz que a matrícula de antes era a do OUTRO assento do lote,
    que continua com ela: o registro não pode valer para os dois."""
    a, b, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001),
                      de=re.sub(r"\D", "", _matricula(casa, b)))
    html = _texto(_importar(casa, mrc))
    assert "não estão nele uma vez só" in html
    assert _guardados(casa) == {}


def test_termos_que_andaram_juntos(casa):
    """A matrícula de agora de A é a de antes de B. Achar A pela de agora seria
    achar o registro de B: os dois valem pela matrícula do envio, e os dois
    ficam marcados."""
    a, b, mrc = _dois(casa)
    de_b = _matricula(casa, b)
    _trocar_matricula(casa, b, _outra_matricula(7003))
    _trocar_matricula(casa, a, de_b, ts="2026-12-14T15:01:00")
    html = _texto(_importar(casa, mrc))
    assert "guardado como o arquivo da carga-acervo-001" in html
    marcados = sorted(x["assento"] for x in
                      _guardados(casa)["carga-acervo-001"]["matricula_mudada"])
    assert marcados == sorted([a, b])
    # e a tela da alteração não compara A com o registro de B
    p = _preparar(casa, a)
    assert ALTA.MATRICULA_MUDADA in p["recusas"]
    assert p["comparacao"] is None and not p["pode_enviar"]


def test_vale_a_primeira_troca_depois_do_envio(casa):
    """Duas trocas depois do envio: a matrícula do envio é o «de» da primeira."""
    a, _, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001))
    _trocar_matricula(casa, a, _outra_matricula(7002), ts="2026-12-14T16:00:00")
    assert "guardado como o arquivo" in _texto(_importar(casa, mrc))
    g = _guardados(casa)["carga-acervo-001"]["matricula_mudada"]
    assert [x["assento"] for x in g] == [a] and g[0]["em"] == DEPOIS


# ------------------------------------------------ a coluna nova


def test_a_coluna_nasce_na_tabela_de_antes(casa):
    """A tabela criada pelo T075-A, sem a coluna: a leitura não quebra, e a
    primeira gravação a cria; o esquema roda de novo sem erro."""
    with casa["db"].transaction() as con:
        bd = banco(con)
        # o banco de teste fica entre um teste e outro: a tabela volta a ser a
        # do T075-A
        bd.escrever(f"DROP TABLE IF EXISTS {SCA.TABELA}")
        bd.escrever(SCA.SCHEMA)
        assert not bd.tem_coluna(SCA.TABELA, SCA.MATRICULA_MUDADA)
        bd.escrever(
            "INSERT INTO sirc_carga_arquivos (md5, carga, hash_anotado, tamanho, "
            "cifra, origem, registrado_por, registrado_em) VALUES "
            "(%s, 'carga-acervo-009', 'ffffffff', 1, 'v1:x', %s, 'x', '2026-12-14')",
            ("f" * 32, SCA.IMPORTACAO))
    with casa["db"].connect() as con:
        assert SCA.guardados(con)["carga-acervo-009"]["matricula_mudada"] == []
    with casa["db"].transaction() as con:
        SCA.init_schema(con)
        SCA.init_schema(con)
        assert banco(con).tem_coluna(SCA.TABELA, SCA.MATRICULA_MUDADA)
    with casa["db"].connect() as con:
        assert SCA.guardados(con)["carga-acervo-009"]["matricula_mudada"] == []


# ------------------------------------------------ a tela da alteração


def test_a_alteracao_segura_so_o_assento_da_matricula_mudada(casa, monkeypatch):
    a, b, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001))
    assert "guardado como o arquivo" in _texto(_importar(casa, mrc))
    p = _preparar(casa, a)
    assert ALTA.MATRICULA_MUDADA in p["recusas"]
    assert p["matricula_mudada"]["assento"] == a
    assert p["comparacao"] is None and p["erro_do_mrc"] == "" and not p["pode_enviar"]
    # o outro do lote compara e pode ir, com o mesmo arquivo guardado
    q = _preparar(casa, b)
    assert q["matricula_mudada"] is None and q["recusas"] == [], q["recusas"]
    assert q["mrc_de_onde"] == "guardado" and q["pode_enviar"]
    # a tela diz o porquê, e o envio não vai
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, a)))
    html = _texto(casa["c"].get(f"/rcpn/{a}/sirc-alteracao-acervo"))
    assert ALTA.MATRICULA_MUDADA in html and "Enviar ao SIRC</button>" not in html
    r = casa["c"].post(f"/rcpn/{a}/sirc-alteracao-acervo/enviar",
                       data={"csrf_token": _token(casa), "confirmo": "1",
                             "matricula_digitada": str(a)},
                       follow_redirects=True)
    assert "a matrícula mudou depois do envio" in _texto(r)
    assert s.chamadas == []


def test_a_alteracao_com_o_upload_tambem_segura(casa):
    a, _, mrc = _dois(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001))
    p = _preparar(casa, a, mrc)
    assert ALTA.MATRICULA_MUDADA in p["recusas"] and p["comparacao"] is None
    assert not p["pode_enviar"]


def test_a_troca_antes_do_envio_nao_segura_a_alteracao(casa):
    """A matrícula refeita antes do envio já subiu nova: nada muda na tela."""
    a = _nascimento(casa)
    _trocar_matricula(casa, a, _outra_matricula(7001), ts="2026-12-01T10:00:00")
    mrc = _lote(casa, a)
    p = _preparar(casa, a, mrc)
    assert p["matricula_mudada"] is None and ALTA.MATRICULA_MUDADA not in p["recusas"]
    assert p["pode_enviar"], (p["recusas"], p["erro_do_mrc"])
    assert hashlib.md5(mrc).hexdigest() == p["mrc_md5"]
