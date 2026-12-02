"""O documento que o cliente manda: ler os números e achar o ato (02/12/2026).

    «ler o documento enviado (foto/PDF) e dizer se o ato existe no sistema, só
     com dados gerais» — o titular

A leitura devolve só identificadores (sem nome), a busca só lê o banco e a linha do
ESTADO não traz dado pessoal. O interruptor nasce desligado. Protesto não se procura.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import caixa_protocolo as CP  # noqa: E402
import wa_documento as DOC  # noqa: E402
import wa_schema as SCH  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_wa_atendente import AGORA, Graph, _cfg, _entrada, _rodar, _um, casa  # noqa: E402,F401
from test_wa_escrevente_conversa import Roteiro, _ligar  # noqa: E402

SELO = "CERTID000000ABCDEFGH12345678"


def _vazio(**mais):
    return DOC.limpar({"tipo": "outro", **mais})


def _buscar(db, **mais):
    with db.connect() as con:
        return DOC.buscar(con, _vazio(**mais))


def test_a_leitura_fica_so_com_os_numeros():
    lido = DOC.limpar({"tipo": "escritura", "nome": "BEATRIZ EXEMPLO", "cpf": "000",
                       "livro": "12-a", "folha": "fls. 034", "data_do_ato": "2019-03-01",
                       "selo": "certid000000abcdefgh12345678", "deste_cartorio": "sim"})
    assert set(lido) == set(DOC.CAMPOS)
    assert lido["livro"] == "12-A" and lido["folha"] == "034"
    assert lido["selo"] == SELO and lido["deste_cartorio"] is None
    assert "BEATRIZ" not in json.dumps(lido)
    assert DOC.limpar({"tipo": "carta de amor"})["tipo"] == "outro"


def test_pelo_selo_o_ato_esta_no_sistema(casa):
    db = casa["db"]
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO sd_selos (numero, atribuicao, tabela, ato_id, data_geracao,
                                     obtido_em, usado_em)
               VALUES (%s, 'IMOVEL', 'ri_certidoes', 7, '2026-10-01', '2026-10-01',
                       '2026-10-02T09:00:00')""", (SELO,))
    achado = _buscar(db, selo=SELO)
    assert achado["achou"] is True and achado["data"] == "02/10/2026"
    assert "Certidão" in achado["o_que"] and "Registro de Imóveis" in achado["o_que"]
    linha = DOC.descrever(_vazio(tipo="certidao_matricula"), achado)
    assert "ESTÁ no sistema" in linha and "02/10/2026" in linha


def test_selo_do_protesto_nao_se_consulta(casa):
    db = casa["db"]
    with db.transaction() as con:
        banco(con).escrever("""INSERT INTO sd_selos (numero, atribuicao, obtido_em)
                               VALUES ('PROTIT000000ABCDEFGH12345678', 'PROTESTO',
                                       '2026-10-01')""")
    achado = _buscar(db, selo="PROTIT000000ABCDEFGH12345678")
    assert achado.get("protesto") and "sigilo" in DOC.descrever(_vazio(), achado)


def test_nao_achado_nao_afirma_que_nao_existe(casa):
    achado = _buscar(casa["db"], selo="CERTID000000ZZZZZZZZ99999999")
    assert achado["achou"] is False
    assert "Não afirme que não existe" in DOC.descrever(_vazio(), achado)


def test_pela_matricula_do_imovel(casa):
    db = casa["db"]
    with db.transaction() as con:
        banco(con).escrever("""INSERT INTO ri_matriculas (numero, data_abertura, criado_em)
                               VALUES ('4.015', '2001-05-10', '2026-01-01')""")
    achado = _buscar(db, tipo="certidao_matricula", matricula_ri="4015")
    assert achado["achou"] is True and achado["data"] == "10/05/2001"


def test_o_protocolo_existe_mas_o_andamento_pede_a_chave(casa):
    db = casa["db"]
    with db.transaction() as con:
        feito = CP.abrir(con, data_abertura=AGORA[:10], agora=AGORA, atribuicao="RI",
                         interessado="BEATRIZ EXEMPLO", telefone="(00) 98888-7777")
    achado = _buscar(db, tipo="recibo_protocolo", protocolo=feito["numero"])
    linha = DOC.descrever(_vazio(tipo="recibo_protocolo"), achado)
    assert achado["achou"] is True and "chave do recibo" in linha
    assert "BEATRIZ" not in linha


def test_documento_de_outro_cartorio_nao_e_procurado():
    linha = DOC.descrever(_vazio(tipo="certidao_nascimento", deste_cartorio=False),
                          {"achou": None})
    assert "OUTRO cartório" in linha


def _foto(db, pasta, cid_meta):
    from PIL import Image
    arquivo = Path(pasta) / "certidao.jpg"
    Image.new("RGB", (40, 40), "white").save(arquivo, "JPEG")
    dados = arquivo.read_bytes()
    cid = _entrada(db, "", meta_id=cid_meta, msg={
        "from": "5500900000001", "id": cid_meta, "type": "image",
        "image": {"id": "midia-1", "mime_type": "image/jpeg"}})
    with db.transaction() as con:
        banco(con).escrever(
            """UPDATE wa_mensagem SET arquivo_caminho=%s, arquivo_sha256=%s,
                      arquivo_mime='image/jpeg' WHERE meta_id=%s""",
            (str(arquivo), hashlib.sha256(dados).hexdigest(), cid_meta))
    return cid


class Leitor:
    """O provedor falso: a leitura devolve o JSON; o resto vai ao roteiro."""

    def __init__(self, roteiro, lido):
        self.roteiro, self.lido, self.leituras = roteiro, lido, []

    def __call__(self, pasta, **k):
        if str(k.get("sistema") or "").startswith("Você lê a foto"):
            self.leituras.append(k)
            return {"texto": json.dumps(self.lido), "parou": "end_turn", "entrada": 900,
                    "saida": 60, "modelo": k.get("modelo"), "chamadas": []}
        return self.roteiro(pasta, **k)


def test_desligado_a_foto_nao_sobe(casa):
    db = casa["db"]
    _ligar(db)
    _foto(db, casa["pasta"], "wamid.doc1")
    leitor = Leitor(Roteiro("Recebi, o escrevente confere."), {"tipo": "outro"})
    _rodar(db, casa["pasta"], conversar=leitor, http_post=Graph())
    assert leitor.leituras == []


def test_ligado_a_ia_sabe_se_o_ato_esta_no_sistema(casa):
    db = casa["db"]
    _ligar(db)
    _cfg(db, **{SCH.CHAVE_IA_ESCREVENTE: "1", SCH.CHAVE_IA_LER_DOCUMENTO: "1"})
    with db.transaction() as con:
        banco(con).escrever("""INSERT INTO ri_matriculas (numero, data_abertura, criado_em)
                               VALUES ('4015', '2001-05-10', '2026-01-01')""")
    _foto(db, casa["pasta"], "wamid.doc2")
    roteiro = Roteiro("É a certidão da matrícula, e ela consta no sistema.")
    leitor = Leitor(roteiro, {"tipo": "certidao_matricula", "matricula_ri": "4015",
                              "nome": "BEATRIZ EXEMPLO", "deste_cartorio": True})
    _rodar(db, casa["pasta"], conversar=leitor, http_post=Graph())
    (leitura,) = leitor.leituras
    assert leitura["mascarado"] is False and leitura["conversa"][0]["imagens"]
    sistema = roteiro.idas[0]["sistema"]
    assert "certidão de matrícula de imóvel" in sistema and "ESTÁ no sistema" in sistema
    assert "10/05/2001" in sistema and "BEATRIZ" not in sistema
    assert _um(db, "SELECT valor FROM wa_config WHERE chave=%s",
               (SCH.CHAVE_IA_LER_DOCUMENTO,))["valor"] == "1"


def test_a_tela_diz_quantas_paginas_sobem_sem_mascara():
    """O oficial liga a leitura sabendo o que sai da casa: o texto acompanha o código."""
    tela = (RAIZ / "templates" / "whatsapp_atendente.html").read_text("utf-8")
    por_extenso = {1: "uma página", 2: "duas páginas", 3: "três páginas"}
    assert f"Até {por_extenso[DOC.PAGINAS]} de cada arquivo" in tela
    assert {1: "um arquivo", 2: "dois arquivos"}[DOC.ARQUIVOS] in tela
