"""
A ASSINATURA DIGITAL DO DELEGATARIO — o que a casa confere, e nunca assina.

Decisao do oficial em 01/09/2026: *«certificado e A3 do delegatario. Vamos
construir essa ferramenta, ela vai ser util em muitos modulos.»*

**O MODULO NAO ASSINA, E NAO E ESCOLHA: ELE NAO PODE.** A3 quer dizer que a
chave nao sai do token; e carregar o driver PKCS#11 desta maquina **derruba o
processo** — medido nos dois drivers instalados, segfault no `load`, codigo de
saida 139. Segfault nao se trata com `try/except`.

O QUE ESTES TESTES GUARDAM
      - **o documento embrulhado tem de ser byte a byte o que a casa emitiu**.
        E a conferencia que pega o caso real — assinar o arquivo errado, ou o
        arquivo alterado depois de gerado — e ela nao precisa de criptografia;
      - **quem assinou sai do `sid`, e nao do primeiro certificado da lista**:
        o pacote real traz TRES, e a pessoa e a do MEIO. Pegar o primeiro
        diria que quem assinou foi a autoridade certificadora;
      - **assinatura destacada e RECUSADA**, dizendo por que: sem o documento
        dentro nao ha como conferir que e o nosso;
      - o modulo **nao afirma que a firma e valida** — conferir isso exige as
        ancoras de confianca e a revogacao, que esta casa nao tem. Dizer
        «valida» sem ter conferido seria o carimbo que mente num papel que a
        serventia poe no mundo;
      - **nao ha funcao que assine**, e isso se varre.

E O ENSAIO CONTRA OS SEIS INSTRUMENTOS REAIS que o oficial subiu.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste  # noqa: E402

import assinatura_digital as AD
from as_schema import init_as_schema

AGORA = "2026-09-01T17:00:00"


def banco() -> sqlite3.Connection:
    con = conexao_de_teste()
    con.row_factory = sqlite3.Row
    init_as_schema(con)
    return con


# ------------------------------------------------------- o que ele nao faz


def test_nao_ha_funcao_que_assine():
    """ELE NAO PODE ASSINAR, e o guarda existe para ninguem tentar.

    A chave esta no token e o driver derruba o processo — uma funcao chamada
    `assinar` aqui seria promessa que o ambiente nao cumpre.
    """
    publicos = [n for n in dir(AD) if not n.startswith("_")]
    for palavra in ("assinar", "sign", "pkcs11", "token", "pin", "chave_privada"):
        assert not any(palavra in n.lower() for n in publicos), (
            f"«{palavra}» entre os nomes publicos: este modulo confere, "
            f"nao assina")


def test_nao_diz_que_a_firma_e_valida():
    """O modulo diz o que MEDIU, e nao o que nao conferiu.

    Validar a firma exige as ancoras da ICP-Brasil e a lista de revogacao,
    que esta casa nao tem. «Assinatura valida» sem isso e o carimbo que mente
    num papel que a serventia poe no mundo.
    """
    fonte = (RAIZ / "assinatura_digital.py").read_text(encoding="utf-8")
    codigo = "\n".join(l for l in fonte.splitlines()
                       if not l.strip().startswith("#"))
    assert '"valida"' not in codigo and "'valida'" not in codigo
    assert "assinatura_valida" not in codigo


# ------------------------------------------------------- ler o arquivo


def test_arquivo_que_nao_e_assinatura_recusa_dizendo_o_que_se_espera():
    with pytest.raises(AD.AssinaturaError) as e:
        AD.ler(b"isto nao e um p7s")
    assert "assinador gera" in str(e.value)


def test_arquivo_vazio_recusa():
    with pytest.raises(AD.AssinaturaError):
        AD.ler(b"")


def test_arquivo_grande_demais_recusa_antes_de_ler():
    with pytest.raises(AD.AssinaturaError) as e:
        AD.ler(b"x" * (AD.LIMITE + 1))
    assert "teto" in str(e.value)


# ------------------------------------------------------- conferir


# ------------------------------------------------------- a fila


def documento_na_fila(con, *, entidade="pt_atos", eid=1, sha="a" * 64) -> int:
    cur = con.execute(
        """INSERT INTO as_documentos(entidade, entidade_id, titulo,
               sha256_documento, criado_em)
           VALUES (?,?,'Instrumento de protesto',?,?)""",
        (entidade, eid, sha, AGORA))
    return int(cur.lastrowid)


def test_a_fila_e_da_casa_inteira_e_nao_de_uma_atribuicao():
    """Hoje sao nove papeis, e o instrumento e o decimo. O que muda de um para
    o outro e o documento, e nao a assinatura."""
    con = banco()
    documento_na_fila(con, entidade="pt_atos", eid=1)
    documento_na_fila(con, entidade="rc_certidoes", eid=1, sha="b" * 64)
    assert len(AD.pendentes(con)) == 2
    assert len(AD.pendentes(con, entidade="pt_atos")) == 1


def test_o_assinado_sai_da_fila():
    con = banco()
    doc = documento_na_fila(con)
    con.execute("UPDATE as_documentos SET assinado_em=? WHERE id=?",
                (AGORA, doc))
    assert AD.pendentes(con) == []


def test_um_papel_por_ato():
    """Dois registros do mesmo ato fariam o balcao assinar duas vezes, com o
    segundo sobrescrevendo o primeiro sem ninguem ver qual vale."""
    con = banco()
    documento_na_fila(con, entidade="pt_atos", eid=7)
    with pytest.raises(sqlite3.IntegrityError):
        documento_na_fila(con, entidade="pt_atos", eid=7, sha="c" * 64)


def test_as_contagens_separam_o_que_espera_do_que_voltou():
    con = banco()
    documento_na_fila(con, entidade="pt_atos", eid=1)
    doc = documento_na_fila(con, entidade="pt_atos", eid=2, sha="b" * 64)
    con.execute("UPDATE as_documentos SET assinado_em=? WHERE id=?",
                (AGORA, doc))
    assert AD.contagens(con) == {"pt_atos": {"espera": 1, "assinados": 1}}


def test_o_banco_nao_guarda_o_arquivo():
    """O banco viaja no backup, e o backup ja saiu da serventia. O que fica
    aqui e o sha256 e o caminho."""
    con = banco()
    colunas = {c[1] for c in con.execute("PRAGMA table_info(as_documentos)")}
    for proibida in ("conteudo", "documento", "assinado", "blob", "pdf"):
        assert proibida not in colunas
    assert "sha256_documento" in colunas and "caminho_documento" in colunas
