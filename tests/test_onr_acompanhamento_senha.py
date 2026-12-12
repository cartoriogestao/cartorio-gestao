"""A senha de consulta do título no ONR — o `CodigoVerificador` (27/11/2026).

    A primeira chamada real ao Acompanhamento de Títulos voltou com «código 36
    — Código Verificador não foi informado»: o manual o dá como opcional, e o
    serviço o exige. É a senha com que o apresentante abre, com o número do
    protocolo, o andamento no Acompanhamento Registral Online (API REST do ONR,
    `protocoloRequest.senha`). Estes testes cobrem: nasce com o «prenotado»,
    sobe no `InsertTituloAT`, fica cifrada, não aparece na prévia nem no erro,
    e sai na ficha e no comprovante. Dados inventados.
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import onr_acompanhamento as A                                     # noqa: E402
import onr_wsoficio as W                                           # noqa: E402
from bd_nativo import banco                                        # noqa: E402
from test_onr_acompanhamento import (AGORA, CERT, ONRDeMentira, _Db,  # noqa: E402,F401
                                     _cofre, _eventos, _soap, _token, con, pasta)


def _enviar(con, pasta, onr, **k):
    return A.enviar_pendentes(
        _Db(con), lambda: W.Sessao(ambiente=W.HOMOLOGACAO, pasta=pasta, transporte=onr,
                                   certificado=CERT),
        amb=W.HOMOLOGACAO, quem="beatriz", agora=lambda: AGORA, **k)


class Recusa(ONRDeMentira):
    def __call__(self, url, corpo, acao):
        metodo = acao.rsplit("/", 1)[-1]
        if metodo == "InsertTituloAT":
            self.chamadas.append((url, metodo, corpo.decode("utf-8")))
            return 200, _soap(metodo, "<RETORNO>false</RETORNO><CODIGOERRO>15</CODIGOERRO>"
                                      "<ERRODESCRICAO>O CPF/CNPJ do apresentante é inválido."
                                      "</ERRODESCRICAO>")
        return super().__call__(url, corpo, acao)


def test_a_senha_nasce_com_o_prenotado_e_sobe_no_insert_titulo(con, pasta):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    senha = A.senha_ja_gravada(con, 10)
    assert A.senha_valida(senha) and len(senha) == 8
    onr = ONRDeMentira()
    assert _enviar(con, pasta, onr)["enviados"] == 1
    (titulo,) = onr.de("InsertTituloAT")
    assert f"<CodigoVerificador>{senha}</CodigoVerificador>" in titulo
    # na ordem do contrato: depois da natureza, antes do tipo da solicitação
    nomes = re.findall(r"<(\w+)>", titulo.split("<oRequest>")[1].split("</oRequest>")[0])
    assert nomes.index("NaturezaTitulo") < nomes.index("CodigoVerificador") \
        < nomes.index("TipoSolicitacao")
    assert A.senha_ja_gravada(con, 10) == senha               # a mesma, sempre


def test_o_titulo_antigo_ganha_a_senha_na_hora_do_envio(con, pasta):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    banco(con).escrever("DELETE FROM onr_at_senhas")
    con.commit()
    assert A.senha_ja_gravada(con, 10) is None
    onr = ONRDeMentira()
    assert _enviar(con, pasta, onr)["enviados"] == 1
    senha = A.senha_ja_gravada(con, 10)
    assert senha and f"<CodigoVerificador>{senha}</CodigoVerificador>" in onr.de("InsertTituloAT")[0]


def test_a_senha_fica_cifrada_e_presa_ao_titulo(con, pasta, _cofre):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    senha = A.senha_ja_gravada(con, 10)
    cifra = banco(con).valor("SELECT cifra FROM onr_at_senhas WHERE protocolo_id=10")
    assert senha not in cifra and cifra.startswith("v1:")
    assert A._decifrar(con, 11, cifra) is None                # copiada para outro título, não abre
    assert (_cofre / A.ARQUIVO_DO_COFRE).is_file()            # a chave mora no cofre, fora do banco
    assert not (_cofre / "portal.cred").exists()              # e não no do portal da casa
    import cofre_cred as COFRE
    assert A.ARQUIVO_DO_COFRE == COFRE.ONR_ACOMPANHAMENTO in COFRE.ARQUIVOS


def test_senha_que_nao_abre_e_trocada_so_antes_de_subir(con, pasta, _cofre):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    (_cofre / A.ARQUIVO_DO_COFRE).unlink()                    # o cofre perdeu a chave
    assert A.senha_ja_gravada(con, 10) is None
    nova = A.senha_do_titulo(con, 10, agora=AGORA)
    assert A.senha_valida(nova) and A.senha_ja_gravada(con, 10) == nova
    banco(con).escrever("""INSERT INTO onr_at_titulos (ambiente, protocolo_id, protocolo_numero,
        id_titulo_onr, como, cadastrado_em) VALUES ('HOMOLOGACAO', 10, '11600', 900,
        'CADASTRADO', %s)""", (AGORA,))
    (_cofre / A.ARQUIVO_DO_COFRE).unlink()
    with pytest.raises(A.AcompanhamentoError, match="UpdateTituloAT"):
        A.senha_do_titulo(con, 10, agora=AGORA)


def test_cofre_fora_do_ar_para_a_rodada_sem_mandar(con, pasta, monkeypatch):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    banco(con).escrever("DELETE FROM onr_at_senhas")
    con.commit()

    def quebra(con):
        raise OSError("disco cheio")
    monkeypatch.setattr(A, "_pasta_do_cofre", quebra)
    onr = ONRDeMentira()
    feito = _enviar(con, pasta, onr)
    assert feito["enviados"] == 0 and "senha de consulta" in feito["parou"]
    assert onr.de("InsertTituloAT") == []
    assert _eventos(con)[0]["situacao"] == "PENDENTE"


def test_a_senha_nao_aparece_na_previa_nem_no_erro(con, pasta):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    senha = A.senha_ja_gravada(con, 10)
    previa = A.previa_da_prova(con, 10, amb=W.HOMOLOGACAO)
    campos = dict(previa["vai"]["campos"])
    assert campos["CodigoVerificador"] == A.MASCARA_DA_SENHA
    assert senha not in previa["vai"]["envelope"]
    onr = Recusa()
    feito = _enviar(con, pasta, onr)
    assert feito["recusados"] == 1 and senha in onr.de("InsertTituloAT")[0]
    ev = _eventos(con)[0]
    assert senha not in (ev["ultimo_erro"] or "") and senha not in str(feito)


def test_a_ficha_e_o_comprovante_mostram_a_senha(cg_casa_logada):
    c, db = cg_casa_logada["c"], cg_casa_logada["db"]
    html = c.get("/registro-imoveis/protocolo").get_data(as_text=True)
    c.post("/registro-imoveis/protocolo", data={
        "apresentante": "MARIO DE TESTE", "natureza_titulo": "COMPRA E VENDA",
        "objeto": "escritura", "livro_destino": "2", "telefone": "(99) 90000-0000",
        "csrf_token": _token(html)}, follow_redirects=True)
    with db.connect() as cx:
        pid = banco(cx).valor("SELECT MAX(id) FROM ri_protocolos")
        senha = A.senha_ja_gravada(cx, pid)
    assert A.senha_valida(senha)
    ficha = c.get(f"/registro-imoveis/protocolo/{pid}").get_data(as_text=True)
    assert "data-senha-onr" in ficha and senha in ficha

    def texto(resposta):
        with zipfile.ZipFile(io.BytesIO(resposta.data)) as z:
            return re.sub(r"<[^>]+>", " ", z.read("content.xml").decode("utf-8"))

    # envio desligado: o comprovante não fala do ONR
    assert senha not in texto(c.get(f"/registro-imoveis/protocolo/{pid}/comprovante"))
    db.set_settings({A.CHAVE_LIGADO: "1"})
    papel = texto(c.get(f"/registro-imoveis/protocolo/{pid}/comprovante"))
    assert senha in papel and "Acompanhamento Registral Online" in papel


# ------------------------------------------------ os valores (09/12/2026)

def test_os_valores_vao_sempre_no_insert_titulo(con, pasta):
    """Duas provas sem `ValorDeposito`/`ValorEmolumentos` voltaram com «código 0».
    O WSDL os declara `decimal` com minOccurs=1: vão sempre, com ponto e duas
    casas, na ordem do contrato. Sem depósito, zero."""
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    onr = ONRDeMentira()
    assert _enviar(con, pasta, onr)["enviados"] == 1
    (titulo,) = onr.de("InsertTituloAT")
    assert "<ValorDeposito>0.00</ValorDeposito>" in titulo
    assert "<ValorEmolumentos>0.00</ValorEmolumentos>" in titulo
    nomes = re.findall(r"<(\w+)>", titulo.split("<oRequest>")[1].split("</oRequest>")[0])
    assert nomes.index("ApresentanteCPFCNPJ") < nomes.index("ValorDeposito") \
        < nomes.index("ValorEmolumentos") < nomes.index("DataProtocolo")


def test_o_deposito_previo_da_prenotacao_vai_no_valor(con, pasta):
    banco(con).escrever("""CREATE TABLE cx_depositos (id bigint PRIMARY KEY, valor TEXT,
                           ri_protocolo_id INTEGER)""")
    banco(con).escrever("""INSERT INTO cx_depositos VALUES (1, '1.234,56', 10), (2, '15,00', 10),
                           (3, '999,00', 11)""")
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    assert A.deposito_do_titulo(banco(con), 10) == 124956
    previa = A.previa_da_prova(con, 10, amb=W.HOMOLOGACAO)
    assert dict(previa["vai"]["campos"])["ValorDeposito"] == "1249.56"
    onr = ONRDeMentira()
    _enviar(con, pasta, onr)
    assert "<ValorDeposito>1249.56</ValorDeposito>" in onr.de("InsertTituloAT")[0]


def test_valor_do_onr():
    assert A.valor_do_onr(0) == "0.00" and A.valor_do_onr(5) == "0.05"
    assert A.valor_do_onr(123456) == "1234.56" and A.valor_do_onr(-10) == "0.00"


# ---------------------------------------------- as variantes da prova (09/12)

def _sessao_de(pasta, onr):
    return lambda: W.Sessao(ambiente=W.HOMOLOGACAO, pasta=pasta, transporte=onr,
                            certificado=CERT)


def test_variante_senha_numerica_troca_e_grava_a_que_sobe(con, pasta):
    banco(con).escrever("UPDATE ri_protocolos SET natureza_titulo='AVERBAÇÃO nº 1' WHERE id=10")
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    ev = _eventos(con)[0]
    onr = ONRDeMentira()
    feito = A.enviar_prova(_Db(con), _sessao_de(pasta, onr), amb=W.HOMOLOGACAO,
                           quem="oficial", agora=lambda: AGORA, protocolo_id=10,
                           evento_id=ev["id"], variantes=["SENHA_NUMERICA"])
    assert feito["enviados"] == 1 and feito["variantes"] == ["SENHA_NUMERICA"]
    senha = A.senha_ja_gravada(con, 10)
    assert senha.isdigit() and len(senha) == 8 and A.senha_valida(senha)
    (titulo,) = onr.de("InsertTituloAT")
    assert f"<CodigoVerificador>{senha}</CodigoVerificador>" in titulo
    assert "AVERBAÇÃO nº 1" in titulo                          # sem a outra variante, com acento


def test_variante_texto_sem_acento_so_neste_envio(con, pasta):
    banco(con).escrever("UPDATE ri_protocolos SET natureza_titulo='AVERBAÇÕES – nº 1' WHERE id=10")
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    antes = A.senha_ja_gravada(con, 10)
    ev = _eventos(con)[0]
    onr = ONRDeMentira()
    A.enviar_prova(_Db(con), _sessao_de(pasta, onr), amb=W.HOMOLOGACAO, quem="oficial",
                   agora=lambda: AGORA, protocolo_id=10, evento_id=ev["id"],
                   variantes=["TEXTO_SEM_ACENTO"])
    (titulo,) = onr.de("InsertTituloAT")
    corpo = titulo.split("<oRequest>")[1]
    assert "<NaturezaTitulo>AVERBACOES - no 1</NaturezaTitulo>" in corpo
    assert all(ord(c) < 128 for c in corpo)
    assert A.senha_ja_gravada(con, 10) == antes                # a senha não muda
    assert "Título prenotado" in _eventos(con)[0]["descricao"]  # a fila guarda o original


def test_variante_desconhecida_e_recusada_sem_enviar(con, pasta):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    con.commit()
    onr = ONRDeMentira()
    with pytest.raises(A.AcompanhamentoError, match="desconhecida"):
        A.enviar_prova(_Db(con), _sessao_de(pasta, onr), amb=W.HOMOLOGACAO, quem="oficial",
                       agora=lambda: AGORA, protocolo_id=10, evento_id=_eventos(con)[0]["id"],
                       variantes=["APAGAR_TUDO"])
    assert onr.chamadas == []


def test_senha_numerica_nao_troca_a_de_titulo_que_ja_esta_no_onr(con, pasta):
    A.anotar_prenotacao(con, 10, agora=AGORA)
    banco(con).escrever("""INSERT INTO onr_at_titulos (ambiente, protocolo_id, protocolo_numero,
        id_titulo_onr, como, cadastrado_em) VALUES ('HOMOLOGACAO', 10, '11600', 900,
        'CADASTRADO', %s)""", (AGORA,))
    con.commit()
    antes = A.senha_ja_gravada(con, 10)
    assert A.senha_do_titulo(con, 10, agora=AGORA, numerica=True) == antes


def test_sem_acento_ascii():
    assert A.sem_acento_ascii("AVERBAÇÕES nº 2 – «às» 1ª") == 'AVERBACOES no 2 - "as" 1a'


# ------------------------------------------- a hora da previsão (09/12/2026)

def _titulo_de_prova(**mais) -> dict:
    p = {"numero": "11600", "apresentante": "Mário de Teste", "natureza_titulo": "COMPRA E VENDA",
         "data_prenotacao": "2026-10-20", "hora": "09:15", "data_limite": "2026-11-17",
         "email": "mario@exemplo.org", "telefone": "", "apresentante_documento": ""}
    p.update(mais)
    return p


_EV = {"id_tipo_status": 4, "data_status": "2026-10-20 09:15:00", "descricao": "Título prenotado."}


@pytest.mark.parametrize("limite", ["2026-11-17", "2026-11-17 23:59:59", "2026-11-17T00:00:00"])
def test_previsao_de_entrega_vai_no_expediente_do_portal(limite):
    """O portal só aceita horas de 07 a 19: a previsão vai às 19:00 do último dia."""
    campos = A.campos_do_titulo(_titulo_de_prova(data_limite=limite), _EV)
    assert campos["DataPrevisaoEntrega"] == "2026-11-17 19:00:00"
    hora = int(campos["DataPrevisaoEntrega"][11:13])
    assert 7 <= hora <= 19
