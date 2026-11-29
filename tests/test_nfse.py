"""A NFS-e DOS EMOLUMENTOS — do recibo pago à nota, contra um emissor FALSO.

POR QUE ESTES TESTES (LG01, 19/10/2026)
    A nota vai ao fisco: valor errado é imposto errado, nota em dobro é nota
    a cancelar, e senha em rastro é certificado da serventia exposto. Cada
    teste abaixo prova uma dessas promessas sem abrir rede: o emissor é uma
    SEFIN FALSA, na memória, que faz o que a de verdade faz do lado de lá —
    descomprime a DPS, valida contra o leiaute (um XSD mínimo, escrito aqui,
    com os grupos que a casa manda), confere a assinatura com o certificado
    que vem dentro dela e devolve a chave. A conferência da assinatura é
    escrita de novo aqui, e não emprestada de `nfse_dps`: um teste que confere
    a assinatura com o mesmo código que a fez não prova nada.

    Os documentos são os fictícios do varredor anti-vazamento; o certificado
    A1 é gerado na hora, numa pasta temporária, e não existe fora do teste.
"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from lxml import etree

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import nfse as NFSE  # noqa: E402
import nfse_dps as DPS  # noqa: E402
import ibge_schema as IB  # noqa: E402
import nfse_provedor as PROV  # noqa: E402
from bd_nativo import banco  # noqa: E402
from conftest import cg_login  # noqa: E402

SENHA_DO_A1 = "senha-ficticia-do-a1"
PRESTADOR = "00000010000127"          # 00.000.010/0001-27, fictício
TOMADOR = "00000000272"               # 000.000.002-72, fictício
OUTRO_TOMADOR = "00000000353"         # 000.000.003-53, fictício
MUNICIPIO = "2100055"                 # sete dígitos; não é a serventia
NS = {"n": DPS.NS, "ds": DPS.NS_DS}

# --------------------------------------------------------------- o leiaute
#
# OS ESQUEMAS OFICIAIS DA VERSÃO 1.01 (NFSe-ESQUEMAS_XSD-v1.01-20260209,
# gov.br/nfse), em `tests/xsd_nfse/v1.01`, sem uma vírgula mudada no arquivo.
# Até 24/10/2026 havia aqui um XSD MÍNIMO escrito à mão, da versão 1.00 — e
# ele aceitava o pedido de cancelamento que o esquema oficial recusa (o `Id`
# com 62 caracteres e o `nPedRegEvento`): o teste aprovava o defeito porque
# conferia contra a ideia que o código tinha do leiaute, e não contra ele.
#
# A ÚNICA ADAPTAÇÃO É NA LEITURA: o XSD oficial escreve 53 padrões com `^` e
# `$` (`^0{0,4}\d{1,5}$`). Em XML Schema o padrão já casa a cadeia inteira, e
# o libxml lê `^` e `$` como letras — recusaria toda série «1». Eles saem só
# na cópia temporária que o teste carrega.
PASTA_DOS_XSD = RAIZ / "tests" / "xsd_nfse" / "v1.01"


def _esquemas() -> dict[str, etree.XMLSchema]:
    import tempfile
    with tempfile.TemporaryDirectory(prefix="cg_xsd_nfse_") as nome_da_pasta:
        pasta = Path(nome_da_pasta)
        for arquivo in PASTA_DOS_XSD.glob("*.xsd"):
            texto = arquivo.read_text(encoding="utf-8")
            texto = re.sub(r'(<xs:pattern value=")\^(.*?)\$(")', r"\1\2\3", texto)
            (pasta / arquivo.name).write_text(texto, encoding="utf-8")
        # O esquema carregado guarda tudo o que leu: a pasta pode sumir depois.
        return {nome: etree.XMLSchema(etree.parse(str(pasta / arquivo)))
                for nome, arquivo in (("dps", "DPS_v1.01.xsd"), ("nfse", "NFSe_v1.01.xsd"),
                                      ("evento", "pedRegEvento_v1.01.xsd"))}


ESQUEMAS = _esquemas()
LEIAUTE = ESQUEMAS["dps"]
LEIAUTE_DO_EVENTO = ESQUEMAS["evento"]


def _assinatura_confere(raiz) -> bool:
    """A conferência da Sefin, escrita aqui de novo (e não a de `nfse_dps`)."""
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding

    sig = raiz.find("ds:Signature", NS)
    if sig is None:
        return False
    alvo = raiz[0]
    ref = sig.find("ds:SignedInfo/ds:Reference", NS)
    if ref.get("URI") != "#" + alvo.get("Id"):
        return False
    resumo = hashlib.sha256(etree.tostring(alvo, method="c14n")).digest()
    if base64.b64decode(ref.findtext("ds:DigestValue", namespaces=NS)) != resumo:
        return False
    cert = x509.load_der_x509_certificate(base64.b64decode(
        sig.findtext("ds:KeyInfo/ds:X509Data/ds:X509Certificate", namespaces=NS)))
    try:
        cert.public_key().verify(
            base64.b64decode(sig.findtext("ds:SignatureValue", namespaces=NS)),
            etree.tostring(sig.find("ds:SignedInfo", NS), method="c14n"),
            padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        return False
    return True


def _nfse_falsa(dps, chave: str, numero: int) -> bytes:
    """A NFS-e 1.01 que a Sefin devolveria em volta da DPS — sem a assinatura dela.

    Os valores do ISS e do IBS/CBS são os de uma nota de R$ 105,63 a 5%, com a
    alíquota-teste de 2026 (CBS 0,9% e IBS UF 0,1%). Ela passa no esquema
    oficial da NFS-e em tudo menos na `Signature`, que é da Sefin.
    """
    def sub(pai, nome, texto=None):
        el = etree.SubElement(pai, f"{{{DPS.NS}}}{nome}")
        if texto is not None:
            el.text = texto
        return el
    raiz = etree.Element(f"{{{DPS.NS}}}NFSe", nsmap={None: DPS.NS})
    raiz.set("versao", "1.01")
    inf = sub(raiz, "infNFSe")
    inf.set("Id", f"NFS{chave}")
    for nome, valor in (("xLocEmi", "Municipio Ficticio"), ("xLocPrestacao", "Municipio Ficticio"),
                        ("nNFSe", str(numero)), ("cLocIncid", MUNICIPIO),
                        ("xLocIncid", "Municipio Ficticio"),
                        ("xTribNac", "Serviços de registros públicos, cartorários e notariais."),
                        ("verAplic", "SefinFalsa_1.01"), ("ambGer", "2"), ("tpEmis", "1"),
                        ("procEmi", "1"), ("cStat", "100"),
                        ("dhProc", "2026-10-24T10:00:05-03:00"), ("nDFSe", str(numero))):
        sub(inf, nome, valor)
    emit = sub(inf, "emit")
    sub(emit, "CNPJ", PRESTADOR)
    sub(emit, "xNome", "SERVENTIA FICTICIA")
    end = sub(emit, "enderNac")
    for nome, valor in (("xLgr", "RUA FICTICIA"), ("nro", "1"), ("xBairro", "CENTRO"),
                        ("cMun", MUNICIPIO), ("UF", "MA"), ("CEP", "65000000")):
        sub(end, nome, valor)
    servico = dps.findtext("n:infDPS/n:valores/n:vServPrest/n:vServ", namespaces=NS)
    iss = f"{round(float(servico) * 5) / 100:.2f}"
    val = sub(inf, "valores")
    for nome, valor in (("vBC", servico), ("pAliqAplic", "5.00"), ("vISSQN", iss),
                        ("vTotalRet", "0.00"), ("vLiq", servico)):
        sub(val, nome, valor)
    if dps.find("n:infDPS/n:IBSCBS", NS) is not None:
        ib = sub(inf, "IBSCBS")
        sub(ib, "cLocalidadeIncid", MUNICIPIO)
        sub(ib, "xLocalidadeIncid", "Municipio Ficticio")
        v = sub(ib, "valores")
        sub(v, "vBC", servico)
        for grupo, campos in (("uf", (("pIBSUF", "0.10"), ("pAliqEfetUF", "0.10"))),
                              ("mun", (("pIBSMun", "0.00"), ("pAliqEfetMun", "0.00"))),
                              ("fed", (("pCBS", "0.90"), ("pAliqEfetCBS", "0.90")))):
            g = sub(v, grupo)
            for nome, valor in campos:
                sub(g, nome, valor)
        tot = sub(ib, "totCIBS")
        sub(tot, "vTotNF", f"{float(servico) + 0.12 + 1.08:.2f}")
        gibs = sub(tot, "gIBS")
        sub(gibs, "vIBSTot", "0.12")
        sub(sub(gibs, "gIBSUFTot"), "vIBSUF", "0.12")
        sub(sub(gibs, "gIBSMunTot"), "vIBSMun", "0.00")
        sub(sub(tot, "gCBS"), "vCBS", "1.08")
    inf.append(etree.fromstring(etree.tostring(dps)))
    return etree.tostring(raiz, xml_declaration=True, encoding="UTF-8")


class SefinFalsa:
    """O emissor nacional, na memória. Guarda o que recebeu; nunca abre rede."""

    def __init__(self):
        self.chamadas: list[tuple[str, str]] = []
        # id da DPS -> nota, um cadastro por ambiente: a produção restrita e a
        # produção são sistemas separados, e a mesma DPS nº 1 existe nos dois.
        self.por_ambiente: dict[bool, dict[str, dict]] = {True: {}, False: {}}
        self.emitidas = self.por_ambiente[True]    # o da homologação
        self._agora = self.emitidas
        self.canceladas: set[str] = set()
        self.recusar_com: str | None = None        # código de erro da próxima emissão
        self.perder_a_resposta = False             # emite, e a resposta não chega
        self.fora_do_ar = False
        self.aceita_producao = False               # só o teste da virada liga

    def __call__(self, metodo: str, url: str, corpo=None) -> PROV.Resposta:
        self.chamadas.append((metodo, url))
        homologacao = url.startswith(("https://sefin.producaorestrita.nfse.gov.br/",
                                      "https://adn.producaorestrita.nfse.gov.br/"))
        assert homologacao or self.aceita_producao, \
            "o teste fala com a homologação, e só com ela"
        self._agora = self.por_ambiente[homologacao]
        if self.fora_do_ar:
            raise TimeoutError("timed out")
        caminho = url.split(".gov.br", 1)[1]
        if metodo == "POST" and caminho.endswith("/SefinNacional/nfse"):
            return self._emitir(corpo)
        achado = re.match(r"/SefinNacional/dps/(DPS\d+)$", caminho)
        if metodo == "GET" and achado:
            nota = self._agora.get(achado.group(1))
            return (PROV.Resposta(200, {"chaveAcesso": nota["chave"]}) if nota
                    else PROV.Resposta(404, {}))
        achado = re.match(r"/SefinNacional/nfse/(\d{50})(/eventos)?$", caminho)
        if achado and metodo == "GET":
            nota = next(n for n in self._agora.values() if n["chave"] == achado.group(1))
            return PROV.Resposta(200, {"chaveAcesso": nota["chave"],
                                       "nfseXmlGZipB64": PROV.comprimir(nota["xml"])})
        if achado and metodo == "POST":
            return self._cancelar(achado.group(1), corpo)
        achado = re.match(r"/SefinNacional/parametros_municipais/(\d{7})/(\w+)$", caminho)
        if achado and metodo == "GET":
            return PROV.Resposta(200, {"municipio": achado.group(1),
                                       "consulta": achado.group(2), "ficticio": True})
        # O DANFSe do ADN foi suspenso em 1º/07/2026 (NT 008): a casa não
        # pode mais pedi-lo, e o servidor falso responde como se não existisse.
        return PROV.Resposta(404, {})

    def _emitir(self, corpo) -> PROV.Resposta:
        xml = gzip.decompress(base64.b64decode(corpo["dpsXmlGZipB64"]))
        raiz = etree.fromstring(xml)
        if not LEIAUTE.validate(raiz):
            return PROV.Resposta(400, {"erros": [{"Codigo": "E1235", "Descricao":
                                                  str(LEIAUTE.error_log.last_error)}]})
        if not _assinatura_confere(raiz):
            return PROV.Resposta(400, {"erros": [{"Codigo": "E0714",
                                                  "Descricao": "Assinatura inválida"}]})
        if self.recusar_com:
            codigo, self.recusar_com = self.recusar_com, None
            return PROV.Resposta(400, {"erros": [{"Codigo": codigo,
                                                  "Descricao": "Recusa de teste"}]})
        ident = raiz[0].get("Id")
        if ident in self._agora:
            return PROV.Resposta(400, {"erros": [{"Codigo": "E0014",
                                                  "Descricao": "DPS já convertida em NFS-e"}]})
        numero = len(self._agora) + 1
        tp_amb = raiz.findtext("n:infDPS/n:tpAmb", namespaces=NS)
        chave = f"{MUNICIPIO}{tp_amb}{numero:042d}"
        nfse = _nfse_falsa(raiz, chave, numero)
        self._agora[ident] = {"chave": chave, "numero": numero, "xml": nfse, "dps": raiz}
        if self.perder_a_resposta:
            self.perder_a_resposta = False
            raise TimeoutError("timed out")       # emitiu, e a resposta se perdeu
        return PROV.Resposta(201, {"chaveAcesso": chave,
                                   "nfseXmlGZipB64": PROV.comprimir(nfse)})

    def _cancelar(self, chave: str, corpo) -> PROV.Resposta:
        raiz = etree.fromstring(gzip.decompress(base64.b64decode(
            corpo["pedidoRegistroEventoXmlGZipB64"])))
        if not LEIAUTE_DO_EVENTO.validate(raiz):
            return PROV.Resposta(400, {"erros": [{"Codigo": "E1235", "Descricao":
                                                  str(LEIAUTE_DO_EVENTO.error_log.last_error)}]})
        if not _assinatura_confere(raiz):
            return PROV.Resposta(400, {"erros": [{"Codigo": "E0714",
                                                  "Descricao": "Assinatura inválida"}]})
        if raiz.findtext("n:infPedReg/n:chNFSe", namespaces=NS) != chave:
            return PROV.Resposta(400, {"erros": [{"Codigo": "E1800",
                                                  "Descricao": "Chave diferente"}]})
        self.canceladas.add(chave)
        return PROV.Resposta(201, {})

    def posts_de_dps(self) -> int:
        return sum(1 for m, u in self.chamadas if m == "POST" and u.endswith("/nfse"))


# ----------------------------------------------------------------- a casa

@pytest.fixture(scope="module")
def pfx() -> bytes:
    """Um A1 fictício, autoassinado — gerado uma vez por arquivo."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import (BestAvailableEncryption,
                                                              pkcs12)
    from cryptography.x509.oid import NameOID

    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,
                                         "SERVENTIA FICTICIA DE TESTE")])
    agora = datetime.now(timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
            .public_key(chave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(agora - timedelta(days=1))
            .not_valid_after(agora + timedelta(days=365)).sign(chave, hashes.SHA256()))
    return pkcs12.serialize_key_and_certificates(
        b"a1", chave, cert, None, BestAvailableEncryption(SENHA_DO_A1.encode()))


@pytest.fixture
def sefin(monkeypatch) -> SefinFalsa:
    falsa = SefinFalsa()
    monkeypatch.setattr(PROV, "transporte_https", lambda certificado, prazo=30: falsa)
    return falsa


@pytest.fixture
def credenciais(tmp_path, monkeypatch) -> Path:
    """A pasta fora do banco (o `%PROGRAMDATA%` da máquina), aqui temporária."""
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    return tmp_path / "CartorioGestao"


CONFIG_LIGADA = {
    "nfse_ligada": "1", "nfse_ambiente": "homologacao", "nfse_provedor": "nacional",
    "nfse_municipio": MUNICIPIO, "nfse_prestador_documento": PRESTADOR,
    "nfse_inscricao_municipal": "12345", "nfse_codigo_tributacao": "210101",
    "nfse_aliquota": "5,00", "nfse_optante_simples": "1", "nfse_regime_especial": "4",
    "nfse_serie": "1", "nfse_exige_endereco": "1",
    "nfse_ibscbs_cst": "000", "nfse_ibscbs_classificacao": "000001",
}


@pytest.fixture
def casa(cg_casa_logada, sefin, credenciais, pfx):
    """Casa com NFS-e ligada na homologação, certificado gravado e Sefin falsa."""
    db = cg_casa_logada["db"]
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, CONFIG_LIGADA)
    NFSE.gravar_certificado(pfx, SENHA_DO_A1)
    return {**cg_casa_logada, "sefin": sefin, "pfx": pfx}


def _recibo(db, *, numero: int, documento: str | None = TOMADOR,
            pagador: str = "TOMADORA FICTICIA DE TESTE", total: str = "134,43",
            lancamentos: list[dict] | None = None, data: str = "2026-10-19",
            discriminacao: dict | None = None) -> int:
    """Um recibo pago, com os lançamentos que o pagaram."""
    if lancamentos is None:
        lancamentos = [{"valor": "134,43", "emolumentos": "120,03", "ferc": "3,60",
                        "fadep": "4,80", "femp": "4,80", "ferrfis": "1,20"}]
    disc = discriminacao or {"itens": [{"codigo_ato": "16.3", "descricao":
                                        "Certidão de inteiro teor", "quantidade": 1}]}
    with db.transaction() as con:
        bd = banco(con)
        rid = bd.escrever(
            """INSERT INTO cx_recibos (numero, ano, data_emissao, pagador, pagador_documento,
                   valor_total, discriminacao, corpo, criado_em)
               VALUES (%s, 2026, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (numero, data, pagador, documento, total, json.dumps(disc),
             json.dumps(disc), data + "T10:00:00"))[0]["id"]
        for i, l in enumerate(lancamentos, start=1):
            bd.escrever(
                """INSERT INTO cx_lancamentos (data, natureza, sentido, valor, emolumentos,
                       ferc, fadep, femp, ferrfis, recibo_id, numero, ano, criado_em)
                   VALUES (%s, 'RECEBIMENTO', 'ENTRADA', %s, %s, %s, %s, %s, %s, %s,
                           %s, 2026, %s)""",
                (data, l["valor"], l.get("emolumentos"), l.get("ferc"), l.get("fadep"),
                 l.get("femp"), l.get("ferrfis"), rid, numero * 10 + i, data + "T10:00:00"))
    return int(rid)


def _endereco(db, documento: str = TOMADOR, nome: str = "TOMADORA FICTICIA DE TESTE") -> None:
    """O cadastro do tomador (com NOME: o cadastro sem nome é a pendência «fixe o nome do CPF/CNPJ»)."""
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO nfse_tomadores (documento, nome, cep, municipio, logradouro,
                   numero, bairro) VALUES (%s, %s, '65000000', %s, 'RUA FICTICIA', '10',
                   'CENTRO')""", (documento, nome, MUNICIPIO))


def _token(cliente) -> str:
    cliente.get("/caixa/nfse")
    with cliente.session_transaction() as s:
        return s["csrf_token"]


def _emitir(casa, recibo_id: int):
    c = casa["c"]
    return c.post(f"/caixa/nfse/recibo/{recibo_id}/emitir",
                  data={"csrf_token": _token(c)}, follow_redirects=True)


def _cfg(db) -> dict:
    with db.connect() as con:
        return NFSE.configuracao(con)


def _nota_do_recibo(db, recibo_id: int) -> dict:
    with db.connect() as con:
        notas = NFSE.notas_do_recibo(con, recibo_id)
    assert len(notas) == 1, notas
    return notas[0]


# ------------------------------------------------------------- o XML puro

def test_a_dps_assinada_passa_no_leiaute_e_na_assinatura_do_servidor_falso(pfx):
    cert = DPS.abrir_pfx(pfx, SENHA_DO_A1)
    xml = DPS.assinar(DPS.montar_dps(
        ambiente="homologacao", emitida_em=datetime(2026, 10, 19, 10, 0, tzinfo=timezone(
            timedelta(hours=-3))), serie="1", numero=7,
        prestador=DPS.Prestador(PRESTADOR, "12345", MUNICIPIO),
        tomador=DPS.Tomador(TOMADOR, "TOMADORA FICTICIA", "65000000", MUNICIPIO,
                            "RUA FICTICIA", "10", "", "CENTRO"),
        servico=DPS.Servico("210101", "Emolumentos", 12003, "5,00")), cert)
    raiz = etree.fromstring(xml)
    assert LEIAUTE.validate(raiz), LEIAUTE.error_log
    assert _assinatura_confere(raiz)
    assert raiz[0].get("Id") == f"DPS{MUNICIPIO}2{PRESTADOR}00001{7:015d}"
    assert raiz.findtext("n:infDPS/n:valores/n:vServPrest/n:vServ", namespaces=NS) == "120.03"
    assert raiz.findtext("n:infDPS/n:dhEmi", namespaces=NS) == "2026-10-19T10:00:00-03:00"


@pytest.mark.parametrize("competencia, esperada", [
    (date(2026, 10, 31), "2026-10-31"),   # recibo de 31/10 emitido em 03/11: outubro
    (date(2026, 11, 5), "2026-11-03"),    # nunca depois da emissão
    (None, "2026-11-03"),                 # sem a data do recibo, a da emissão
])
def test_a_competencia_e_a_do_recibo(competencia, esperada):
    # 27/10/2026: a competência saía da data da montagem da DPS.
    xml = DPS.montar_dps(
        ambiente="homologacao", emitida_em=datetime(2026, 11, 3, 10, 0, tzinfo=timezone(
            timedelta(hours=-3))), serie="1", numero=8,
        prestador=DPS.Prestador(PRESTADOR, "12345", MUNICIPIO),
        tomador=DPS.Tomador(TOMADOR, "TOMADORA FICTICIA"),
        servico=DPS.Servico("210101", "Emolumentos", 12003, "5,00"),
        competencia=competencia)
    assert etree.fromstring(xml).findtext("n:infDPS/n:dCompet", namespaces=NS) == esperada


def test_dps_mexida_depois_de_assinada_e_recusada_pela_assinatura(pfx):
    cert = DPS.abrir_pfx(pfx, SENHA_DO_A1)
    xml = DPS.assinar(DPS.montar_dps(
        ambiente="homologacao", emitida_em=datetime.now().astimezone(), serie="1", numero=1,
        prestador=DPS.Prestador(PRESTADOR, "", MUNICIPIO),
        tomador=DPS.Tomador(TOMADOR, "TOMADORA FICTICIA"),
        servico=DPS.Servico("210101", "Emolumentos", 1000)), cert)
    mexido = xml.replace(b"<vServ>10.00</vServ>", b"<vServ>1.00</vServ>")
    assert mexido != xml
    assert DPS.conferir_assinatura(xml) and not DPS.conferir_assinatura(mexido)
    assert not _assinatura_confere(etree.fromstring(mexido))


def test_senha_errada_do_a1_nao_abre_e_a_frase_nao_traz_a_senha(pfx):
    with pytest.raises(DPS.DpsError) as erro:
        DPS.abrir_pfx(pfx, "senha-errada-qualquer")
    assert "senha-errada-qualquer" not in str(erro.value)


# ---------------------------------------------------- a base e a pendência

def test_a_base_e_o_emolumento_menos_o_ferj_e_os_fundos_ficam_fora_da_nota(casa):
    """No Maranhão, a base é o emolumento menos o FERJ de 12% (LC 48/2000, art. 3º, V);
    o FERC (3%) é cobrado por cima e NÃO se desconta (o oficial, 25/10/2026)."""
    db = casa["db"]
    rid = _recibo(db, numero=101)
    _endereco(db)
    resposta = _emitir(casa, rid)
    assert resposta.status_code == 200
    nota = _nota_do_recibo(db, rid)
    assert nota["situacao"] == NFSE.EMITIDA, nota["mensagem"]
    assert nota["valor_servico"] == 10563          # 120,03 − 14,40 (12% de FERJ); não os 134,43
    assert nota["valor_iss"] == 528                # 5% de 105,63 = 5,2815 → 5,28
    dps = casa["sefin"].emitidas[nota["id_dps"]]["dps"]
    assert dps.findtext("n:infDPS/n:valores/n:vServPrest/n:vServ", namespaces=NS) == "105.63"
    descricao = dps.findtext("n:infDPS/n:serv/n:cServ/n:xDescServ", namespaces=NS)
    assert "R$ 28,80" in descricao and "emolumento menos o FERJ" in descricao
    assert NFSE.ferj_do_emolumento(12003, 1200) == 1440   # e o FERC de 3,60 não entra
    assert "TOMADORA" not in descricao             # a descrição não leva o nome


def test_ferj_vazio_vale_12_por_cento_na_nota_como_no_livro():
    """Decisão do oficial em 27/10/2026: «12% para os dois». Até essa data a
    NFS-e lia a chave por conta própria e, vazia, dava 0% — a nota saía com a
    base cheia enquanto o Livro Diário descontava 12%. Agora a leitura é uma
    só: a de `custas`."""
    import custas
    for cfg in ({}, {"nfse_percentual_ferj": ""}, {"nfse_percentual_ferj": "  "},
                {"nfse_percentual_ferj": None}):
        assert NFSE.percentual_ferj(cfg) == 1200 == custas.percentual_ferj(cfg), cfg
    assert NFSE.percentual_ferj({"nfse_percentual_ferj": "10,5"}) == 1050
    with pytest.raises(NFSE.NfseError, match="Gestor → NFS-e"):
        NFSE.percentual_ferj({"nfse_percentual_ferj": "doze"})
    with pytest.raises(NFSE.NfseError, match="entre 0 e 100"):
        NFSE.percentual_ferj({"nfse_percentual_ferj": "100"})
    # E a configuração com o campo apagado é aceita — e vale 12,00.
    assert NFSE.percentual_ferj(NFSE.conferir_configuracao(
        {**NFSE.PADRAO, "nfse_percentual_ferj": ""})) == 1200


def test_ferj_vazio_gravado_desconta_12_por_cento_da_base(casa):
    db = casa["db"]
    rid = _recibo(db, numero=901)
    db.set_settings({"nfse_percentual_ferj": ""})
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
    assert item["base"] == 10563          # 120,03 − 14,40, e não os 120,03 cheios


def test_ferj_ilegivel_gravado_fora_da_tela_vira_pendencia_e_nao_500(casa):
    """Até 27/10/2026 o valor ilegível levantava `NfseError` dentro de
    `avaliar`, e a fila e a ficha do recibo davam HTTP 500."""
    db, c = casa["db"], casa["c"]
    rid = _recibo(db, numero=902)
    _endereco(db)
    db.set_settings({"nfse_percentual_ferj": "doze"})
    cfg = _cfg(db)
    assert any("Percentual do FERJ ilegível" in f
               for f in NFSE.pendencias_da_configuracao(cfg))
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, cfg)
    assert item["base"] is None and item["iss"] is None
    assert any("Gestor → NFS-e" in p for p in item["pendencias"])
    for rota in ("/caixa/nfse", f"/caixa/nfse/recibo/{rid}"):
        resposta = c.get(rota)
        assert resposta.status_code == 200, rota
        assert "Percentual do FERJ ilegível" in resposta.get_data(as_text=True), rota
    assert "Percentual do FERJ ilegível" in _emitir(casa, rid).get_data(as_text=True)
    assert casa["sefin"].chamadas == []


def test_recibo_sem_cpf_vira_pendencia_clara_e_nao_chama_o_emissor(casa):
    db = casa["db"]
    rid = _recibo(db, numero=102, documento=None)
    resposta = _emitir(casa, rid)
    assert "Falta o CPF ou CNPJ do tomador" in resposta.get_data(as_text=True)
    assert casa["sefin"].chamadas == []
    with db.connect() as con:
        assert NFSE.notas_do_recibo(con, rid) == []
        grupos = NFSE.fila(con, _cfg(db))
    assert [i["recibo"]["id"] for i in grupos["pendentes"]] == [rid]


def test_falta_de_endereco_e_pendencia_e_o_balcao_completa_sem_mexer_no_recibo(casa):
    db = casa["db"]
    rid = _recibo(db, numero=103)
    c = casa["c"]
    html = c.get(f"/caixa/nfse/recibo/{rid}").get_data(as_text=True)
    assert "Falta o endereço do tomador" in html
    resposta = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "",
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA",
        "numero": "10", "bairro": "CENTRO"}, follow_redirects=True)
    assert "Dados do tomador gravados" in resposta.get_data(as_text=True)
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
        r = NFSE.recibo(con, rid)
    assert item["pendencias"] == []
    assert r["pagador_documento"] == TOMADOR and r["pagador"] == "TOMADORA FICTICIA DE TESTE"
    # o endereço fica pelo CPF, e o próximo recibo da mesma pessoa já sai pronto
    outro = _recibo(db, numero=104)
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, outro, _cfg(db))["pendencias"] == []


def test_lancamento_que_nao_separa_emolumento_vira_pendencia_e_nao_palpite(casa):
    db = casa["db"]
    rid = _recibo(db, numero=105, total="50,00", lancamentos=[{"valor": "50,00"}])
    _endereco(db)
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
    assert item["base"] == 0
    assert any("não separa o emolumento dos fundos" in p for p in item["pendencias"])
    _emitir(casa, rid)
    assert casa["sefin"].chamadas == []


def test_ato_gratuito_nao_tem_nota_nem_aparece_como_pendencia(casa):
    db = casa["db"]
    rid = _recibo(db, numero=106, total="0,00", lancamentos=[
        {"valor": "0,00", "emolumentos": "0,00", "ferc": "0,00"}])
    with db.connect() as con:
        grupos = NFSE.fila(con, _cfg(db))
    assert rid not in [i["recibo"]["id"] for g in grupos.values() for i in g]


# ------------------------------------------------- a nota e a idempotência

def test_emitir_deixa_rastro_em_audit_logs_e_a_homologacao_nao_marca_o_recibo(casa):
    db = casa["db"]
    rid = _recibo(db, numero=107)
    _endereco(db)
    html = _emitir(casa, rid).get_data(as_text=True)
    assert "NFS-e 1 emitida" in html
    nota = _nota_do_recibo(db, rid)
    with db.connect() as con:
        r = NFSE.recibo(con, rid)
        logs = banco(con).ler(
            "SELECT action, details FROM audit_logs WHERE action LIKE 'NFSE%' ORDER BY id")
    assert len(nota["chave"]) == 50
    # nota de homologação não tem valor fiscal: o recibo não a carrega
    assert (r["nfse_numero"], r["nfse_chave"]) == (None, None)
    assert [l["action"] for l in logs] == ["NFSE_EMITIDA"]
    assert TOMADOR not in logs[0]["details"]          # CPF vai mascarado
    assert "***.000.002-**" in logs[0]["details"]


def test_na_producao_o_numero_e_a_chave_vao_ao_recibo_e_a_nota_de_teste_nao_impede(casa):
    """A virada: o recibo testado na homologação ganha a nota de verdade."""
    db = casa["db"]
    rid = _recibo(db, numero=115)
    _endereco(db)
    _emitir(casa, rid)                                   # a de teste
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_ambiente": "producao"})
    casa["sefin"].aceita_producao = True
    _emitir(casa, rid)
    with db.connect() as con:
        notas = NFSE.notas_do_recibo(con, rid)
        r = NFSE.recibo(con, rid)
    assert [(n["ambiente"], n["situacao"]) for n in notas] == [
        ("homologacao", NFSE.EMITIDA), ("producao", NFSE.EMITIDA)]
    producao = notas[1]
    assert producao["numero_dps"] == 1                  # a numeração é por ambiente
    assert (r["nfse_numero"], r["nfse_chave"]) == (producao["numero_nfse"], producao["chave"])
    assert casa["sefin"].chamadas[-1][1].startswith("https://sefin.nfse.gov.br/")
    # e a DPS de teste que ficou para trás não vai à produção
    with pytest.raises(NFSE.NfseError, match="homologacao"):
        NFSE.cancelar(db, notas[0]["id"], provedor=NFSE.provedor_da_casa(
            _cfg(db), NFSE.ler_certificado()), certificado=NFSE.ler_certificado(),
            cfg=_cfg(db), motivo="1", justificativa="Teste da troca de ambiente",
            usuario="teste")


def test_clicar_duas_vezes_nao_emite_duas_notas(casa):
    db = casa["db"]
    rid = _recibo(db, numero=108)
    _endereco(db)
    _emitir(casa, rid)
    _emitir(casa, rid)
    assert casa["sefin"].posts_de_dps() == 1
    assert _nota_do_recibo(db, rid)["situacao"] == NFSE.EMITIDA


def test_rede_que_cai_deixa_na_fila_e_o_reenvio_recupera_a_mesma_nota(casa):
    """A Sefin emitiu e a resposta se perdeu: reenviar não pode criar a segunda."""
    db = casa["db"]
    rid = _recibo(db, numero=109)
    _endereco(db)
    casa["sefin"].perder_a_resposta = True
    html = _emitir(casa, rid).get_data(as_text=True)
    assert "ficou na fila" in html
    nota = _nota_do_recibo(db, rid)
    assert nota["situacao"] == NFSE.ENVIANDO and nota["tentativas"] == 1
    with db.connect() as con:
        assert [i["recibo"]["id"] for i in NFSE.fila(con, _cfg(db))["enviando"]] == [rid]
    c = casa["c"]
    c.post(f"/caixa/nfse/nota/{nota['id']}/reenviar", data={"csrf_token": _token(c)})
    depois = _nota_do_recibo(db, rid)
    assert depois["situacao"] == NFSE.EMITIDA
    assert depois["chave"] == casa["sefin"].emitidas[nota["id_dps"]]["chave"]
    assert casa["sefin"].posts_de_dps() == 1          # perguntou, não mandou de novo
    assert depois["xml_dps"] == nota["xml_dps"]       # a mesma DPS, byte a byte


def test_resposta_de_dps_ja_emitida_vira_a_chave_e_nao_recusa(casa, pfx):
    db = casa["db"]
    rid = _recibo(db, numero=110)
    _endereco(db)
    cfg = _cfg(db)
    cert = DPS.abrir_pfx(pfx, SENHA_DO_A1)
    with db.transaction() as con:
        nota = NFSE.preparar(con, rid, cfg=cfg, certificado=cert, usuario="teste")
    provedor = NFSE.provedor_da_casa(cfg, cert)
    provedor.emitir(nota["xml_dps"].encode("utf-8"))   # outra máquina mandou antes
    final = NFSE.enviar(db, nota["id"], provedor, usuario="teste")
    assert final["situacao"] == NFSE.EMITIDA
    assert final["chave"] == casa["sefin"].emitidas[nota["id_dps"]]["chave"]


def test_recusa_do_emissor_fica_na_fila_e_o_reenvio_reusa_o_numero_da_dps(casa):
    db = casa["db"]
    rid = _recibo(db, numero=111)
    _endereco(db)
    casa["sefin"].recusar_com = "E0312"
    html = _emitir(casa, rid).get_data(as_text=True)
    assert "recusou a DPS" in html and "E0312" in html
    recusada = _nota_do_recibo(db, rid)
    assert recusada["situacao"] == NFSE.REJEITADA
    c = casa["c"]
    c.post(f"/caixa/nfse/nota/{recusada['id']}/reenviar", data={"csrf_token": _token(c)})
    depois = _nota_do_recibo(db, rid)
    assert depois["situacao"] == NFSE.EMITIDA
    assert depois["numero_dps"] == recusada["numero_dps"]


def test_dois_recibos_pegam_numeros_de_dps_seguidos(casa):
    db = casa["db"]
    _endereco(db)
    a, b = _recibo(db, numero=112), _recibo(db, numero=113)
    _emitir(casa, a)
    _emitir(casa, b)
    assert (_nota_do_recibo(db, a)["numero_dps"], _nota_do_recibo(db, b)["numero_dps"]) == (1, 2)


def test_o_banco_recusa_duas_notas_vivas_do_mesmo_recibo(casa):
    import sqlite3
    db = casa["db"]
    rid = _recibo(db, numero=114)
    _endereco(db)
    _emitir(casa, rid)
    nota = _nota_do_recibo(db, rid)
    with pytest.raises(sqlite3.IntegrityError):
        with db.transaction() as con:
            banco(con).escrever(
                """INSERT INTO nfse_notas (recibo_id, provedor, ambiente, situacao, serie,
                       numero_dps, id_dps, tomador_documento, tomador_nome, valor_servico,
                       xml_dps, criado_em)
                   VALUES (%s, 'nacional', 'homologacao', 'ENVIANDO', '1', 99, 'DPSX',
                           %s, 'X', 1, '<x/>', 'agora')""", (rid, TOMADOR))
    assert _nota_do_recibo(db, rid)["id"] == nota["id"]


def test_lote_do_dia_emite_os_prontos_e_deixa_os_pendentes(casa):
    db = casa["db"]
    _endereco(db)
    prontos = [_recibo(db, numero=n) for n in (120, 121)]
    sem_cpf = _recibo(db, numero=122, documento=None)
    de_outro_dia = _recibo(db, numero=123, data="2026-10-18")
    c = casa["c"]
    html = c.post("/caixa/nfse/lote", data={"csrf_token": _token(c), "data": "2026-10-19"},
                  follow_redirects=True).get_data(as_text=True)
    assert "2 emitida(s)" in html
    for rid in prontos:
        assert _nota_do_recibo(db, rid)["situacao"] == NFSE.EMITIDA
    with db.connect() as con:
        assert NFSE.notas_do_recibo(con, sem_cpf) == []
        assert NFSE.notas_do_recibo(con, de_outro_dia) == []


# ---------------------------------------------- cancelamento e o DANFSe

def test_cancelar_manda_o_evento_assinado_e_limpa_o_recibo(casa):
    db = casa["db"]
    rid = _recibo(db, numero=130)
    _endereco(db)
    _emitir(casa, rid)
    nota = _nota_do_recibo(db, rid)
    c = casa["c"]
    html = c.post(f"/caixa/nfse/nota/{nota['id']}/cancelar", data={
        "csrf_token": _token(c), "motivo": "1",
        "justificativa": "Valor do serviço lançado errado no recibo"},
        follow_redirects=True).get_data(as_text=True)
    assert "NFS-e cancelada" in html
    assert nota["chave"] in casa["sefin"].canceladas
    depois = _nota_do_recibo(db, rid)
    assert depois["situacao"] == NFSE.CANCELADA
    # cancelada por erro, o recibo pode ganhar a nota certa
    _emitir(casa, rid)
    with db.connect() as con:
        assert [n["situacao"] for n in NFSE.notas_do_recibo(con, rid)] == [
            NFSE.CANCELADA, NFSE.EMITIDA]


class ProvedorComClique:
    """O provedor da casa, e outro clique que acontece enquanto ele fala com a rede."""

    def __init__(self, real, *, ao_perguntar=None, ao_emitir=None):
        self.real, self.ao_perguntar, self.ao_emitir = real, ao_perguntar, ao_emitir

    def __getattr__(self, nome):
        return getattr(self.real, nome)

    def consultar_dps(self, id_dps):
        resposta = self.real.consultar_dps(id_dps)
        if self.ao_perguntar:
            self.ao_perguntar()
        return resposta

    def emitir(self, xml):
        if self.ao_emitir:
            self.ao_emitir()
        return self.real.emitir(xml)


def _na_fila(casa, numero: int) -> tuple[int, dict]:
    """Um recibo cuja DPS saiu com a Sefin fora do ar: ENVIANDO, sem chave."""
    db = casa["db"]
    rid = _recibo(db, numero=numero)
    _endereco(db)
    casa["sefin"].fora_do_ar = True
    _emitir(casa, rid)
    casa["sefin"].fora_do_ar = False
    nota = _nota_do_recibo(db, rid)
    assert (nota["situacao"], nota["chave"], nota["tentativas"]) == (NFSE.ENVIANDO, None, 1)
    return rid, nota


def test_cancelar_nao_apaga_a_nota_que_um_reenvio_emitiu_durante_a_pergunta(casa, pfx):
    """O cancelamento lê ENVIANDO e pergunta à Sefin; nesse meio, outro clique
    reenvia e a DPS vira nota. Cancelar só aqui seria NFS-e válida lá sem
    registro na casa — a nota tem de continuar EMITIDA."""
    db = casa["db"]
    rid, nota = _na_fila(casa, 132)
    cfg, cert = _cfg(db), DPS.abrir_pfx(pfx, SENHA_DO_A1)
    real = NFSE.provedor_da_casa(cfg, cert)
    provedor = ProvedorComClique(real, ao_perguntar=lambda: NFSE.enviar(
        db, nota["id"], real, usuario="outro clique"))
    with pytest.raises(NFSE.NfseError, match="A nota mudou enquanto o cancelamento"):
        NFSE.cancelar(db, nota["id"], provedor=provedor, certificado=cert, cfg=cfg,
                      motivo="1", justificativa="Valor do serviço lançado errado",
                      usuario="teste")
    depois = _nota_do_recibo(db, rid)
    assert depois["situacao"] == NFSE.EMITIDA
    assert depois["chave"] == casa["sefin"].emitidas[nota["id_dps"]]["chave"]
    assert casa["sefin"].canceladas == set()


def test_resposta_que_chega_depois_do_cancelamento_e_da_nota_nova_avisa_sem_estourar(casa,
                                                                                      pfx):
    """A DPS em voo vira nota depois de cancelada aqui, e o recibo já tem a nota
    nova: as duas não cabem no índice de uma viva por recibo. Em vez do
    IntegrityError (500 na tela), o balcão lê a chave a cancelar no emissor."""
    db = casa["db"]
    rid, velha = _na_fila(casa, 133)
    cfg, cert = _cfg(db), DPS.abrir_pfx(pfx, SENHA_DO_A1)
    real = NFSE.provedor_da_casa(cfg, cert)

    def cancela_e_emite_outra():
        NFSE.cancelar(db, velha["id"], provedor=real, certificado=cert, cfg=cfg,
                      motivo="1", justificativa="Valor do serviço lançado errado",
                      usuario="teste")
        NFSE.emitir(db, rid, provedor=real, certificado=cert, cfg=cfg, usuario="teste")

    with pytest.raises(NFSE.NfseError, match="Cancele essa chave direto no emissor"):
        NFSE.enviar(db, velha["id"], ProvedorComClique(real, ao_emitir=cancela_e_emite_outra),
                    usuario="teste")
    chave = casa["sefin"].emitidas[velha["id_dps"]]["chave"]
    with db.connect() as con:
        notas = NFSE.notas_do_recibo(con, rid)
        rastro = NFSE.eventos(con, velha["id"])
    assert [n["situacao"] for n in notas] == [NFSE.CANCELADA, NFSE.EMITIDA]
    assert notas[0]["chave"] is None and notas[1]["chave"] != chave
    assert rastro[-1]["resultado"] == "alerta" and chave in rastro[-1]["mensagem"]


def test_danfse_sai_do_xml_da_nota_sem_rede_e_sem_a_api_suspensa(casa, monkeypatch):
    """NT 008/2026: a API do DANFSe do ADN parou em 1º/07/2026; o papel é da casa."""
    import impressao_pdf
    paginas = []
    monkeypatch.setattr(impressao_pdf, "pdf_de_html_chrome",
                        lambda html, **_k: paginas.append(html) or b"%PDF-1.7 ficticio")
    db = casa["db"]
    rid = _recibo(db, numero=131)
    _endereco(db)
    _emitir(casa, rid)
    nota = _nota_do_recibo(db, rid)
    casa["sefin"].fora_do_ar = True
    c = casa["c"]
    pdf = c.get(f"/caixa/nfse/nota/{nota['id']}/danfse")
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF-")
    folha = c.get(f"/caixa/nfse/nota/{nota['id']}/danfse?formato=html").get_data(as_text=True)
    assert paginas and "DANFSe v2.0" in paginas[0]
    for esperado in ("DANFSe v2.0", "Documento Auxiliar da NFS-e", nota["chave"],
                     "NFS-e SEM VALIDADE JURÍDICA",            # homologação (item 2.4.3)
                     "Notário ou Registrador", "R$ 5,28",       # ISS que a Sefin apurou
                     "000 / 000001", "1.1304.00.00",
                     "O DESTINATÁRIO É O PRÓPRIO TOMADOR/ADQUIRENTE DA OPERAÇÃO",
                     "Totais Aproximados dos Tributos cfe. Lei nº 12.741/2012",
                     'class="qr" src="data:image/svg+xml'):
        assert esperado in folha, esperado
    assert "CANCELADA" not in folha
    import nfse_danfse
    assert nfse_danfse.dados(nota["xml_nfse"])["url_consulta"] == (
        "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave=" + nota["chave"])
    assert not [u for _m, u in casa["sefin"].chamadas if "danfse" in u]


def test_danfse_da_nota_cancelada_leva_a_marca_dagua(casa):
    db = casa["db"]
    rid = _recibo(db, numero=132)
    _endereco(db)
    _emitir(casa, rid)
    nota = _nota_do_recibo(db, rid)
    NFSE.cancelar(db, nota["id"], provedor=NFSE.provedor_da_casa(_cfg(db), NFSE.ler_certificado()),
                  certificado=NFSE.ler_certificado(), cfg=_cfg(db), motivo="1",
                  justificativa="Erro de digitação no valor", usuario="teste")
    folha = NFSE.danfse(db, nota["id"], usuario="teste", formato="html")
    assert '<div class="marca"><span>CANCELADA</span></div>' in folha


# ------------------------------------------------- leiaute 1.01 e reforma

def _chave_ficticia() -> str:
    return f"{MUNICIPIO}2{1:042d}"


def test_cancelamento_passa_no_esquema_oficial_e_o_id_tem_59_caracteres(pfx):
    """O `Id` levava um número de pedido (62) e o XML um `nPedRegEvento`; o XSD recusa os dois."""
    cert = DPS.abrir_pfx(pfx, SENHA_DO_A1)
    xml = DPS.assinar(DPS.montar_cancelamento(
        ambiente="homologacao", quando=datetime(2026, 10, 24, 10, 0, tzinfo=timezone(
            timedelta(hours=-3))), autor=PRESTADOR, chave=_chave_ficticia(), motivo="1",
        justificativa="Erro na emissão de teste"), cert)
    raiz = etree.fromstring(xml)
    assert LEIAUTE_DO_EVENTO.validate(raiz), LEIAUTE_DO_EVENTO.error_log
    assert raiz.get("versao") == "1.01"
    assert raiz[0].get("Id") == f"PRE{_chave_ficticia()}101101"
    assert raiz.find("n:infPedReg/n:nPedRegEvento", NS) is None


def test_dps_com_nbs_e_ibscbs_passa_no_esquema_oficial(pfx):
    cert = DPS.abrir_pfx(pfx, SENHA_DO_A1)
    xml = DPS.assinar(DPS.montar_dps(
        ambiente="homologacao", emitida_em=datetime(2026, 10, 24, 10, 0, tzinfo=timezone(
            timedelta(hours=-3))), serie="1", numero=8,
        prestador=DPS.Prestador(PRESTADOR, "12345", MUNICIPIO),
        tomador=DPS.Tomador(TOMADOR, "TOMADORA FICTICIA", "65000000", MUNICIPIO,
                            "RUA FICTICIA", "10", "", "CENTRO"),
        servico=DPS.Servico("210101", "Emolumentos", 12003, "", "001", "113040000"),
        ibscbs=DPS.IbsCbs(cst="000", classificacao="000001", indicador_operacao="100301")),
        cert)
    raiz = etree.fromstring(xml)
    assert LEIAUTE.validate(raiz), LEIAUTE.error_log
    assert raiz.findtext("n:infDPS/n:serv/n:cServ/n:cNBS", namespaces=NS) == "113040000"
    assert raiz.findtext("n:infDPS/n:IBSCBS/n:valores/n:trib/n:gIBSCBS/n:cClassTrib",
                         namespaces=NS) == "000001"
    assert raiz.find("n:infDPS/n:valores/n:trib/n:tribMun/n:pAliq", NS) is None


@pytest.mark.parametrize("grupo, frase", [
    (DPS.IbsCbs("000", "200001", "100301"), "não pertence ao CST"),
    (DPS.IbsCbs("00", "000001", "100301"), "3 dígitos"),
    (DPS.IbsCbs("000", "000001", "1003"), "Anexo C"),
    (DPS.IbsCbs("000", "000001", "100301", destinatario="1"), "Destinatário"),
])
def test_classificacao_do_ibscbs_fora_da_forma_e_recusada_antes_da_rede(grupo, frase):
    with pytest.raises(DPS.DpsError, match=frase):
        DPS.conferir_ibscbs(grupo)


def test_com_convenio_ativo_e_fora_do_simples_a_aliquota_nao_vai_na_nota():
    """Regra E0617 do Anexo I v1.01."""
    base = {"nfse_aliquota": "5,00", "nfse_optante_simples": "1"}
    assert NFSE.aliquota_para_a_dps({**base, "nfse_convenio_ativo": "1"}) == ""
    assert NFSE.aliquota_para_a_dps({**base, "nfse_convenio_ativo": "0"}) == "5,00"
    assert NFSE.aliquota_para_a_dps({**base, "nfse_convenio_ativo": ""}) == "5,00"
    assert NFSE.aliquota_para_a_dps({**base, "nfse_convenio_ativo": "1",
                                     "nfse_optante_simples": "3"}) == "5,00"


def test_a_nota_emitida_leva_o_grupo_do_ibscbs_configurado(casa):
    db = casa["db"]
    rid = _recibo(db, numero=133)
    _endereco(db)
    _emitir(casa, rid)
    nota = _nota_do_recibo(db, rid)
    raiz = etree.fromstring(nota["xml_dps"].encode("utf-8"))
    assert raiz.findtext("n:infDPS/n:IBSCBS/n:cIndOp", namespaces=NS) == "100301"
    assert raiz.findtext("n:infDPS/n:serv/n:cServ/n:cNBS", namespaces=NS) == "113040000"
    sem = {**CONFIG_LIGADA, "nfse_ibscbs_cst": "", "nfse_ibscbs_classificacao": ""}
    assert any("IBS/CBS" in a for a in NFSE.avisos_da_configuracao(sem))
    with pytest.raises(NFSE.NfseError, match="CST"):
        NFSE.conferir_configuracao({**CONFIG_LIGADA, "nfse_ibscbs_classificacao": "200001"})


def test_apuracao_do_mes_soma_o_iss_que_a_sefin_apurou_e_deixa_a_cancelada_de_fora(casa):
    db = casa["db"]
    _endereco(db)
    for numero in (134, 135):
        _emitir(casa, _recibo(db, numero=numero))
    with db.connect() as con:
        notas = banco(con).ler("SELECT id, xml_dps FROM nfse_notas ORDER BY id")
    mes = etree.fromstring(notas[0]["xml_dps"].encode("utf-8")).findtext(
        "n:infDPS/n:dCompet", namespaces=NS)[:7]
    NFSE.cancelar(db, notas[-1]["id"], provedor=NFSE.provedor_da_casa(
        _cfg(db), NFSE.ler_certificado()), certificado=NFSE.ler_certificado(), cfg=_cfg(db),
        motivo="2", justificativa="Serviço não prestado no teste", usuario="teste")
    with db.connect() as con:
        a = NFSE.apuracao_do_mes(con, mes, ambiente="homologacao")
    assert a["quantidade"] == len(notas) - 1 and len(a["canceladas"]) == 1
    assert all(not n["estimado"] for n in a["notas"])
    assert a["total"]["iss"] == sum(n["iss"] for n in a["notas"]) > 0
    csv = casa["c"].get(f"/caixa/nfse/apuracao?mes={mes}&ambiente=homologacao&formato=csv")
    assert csv.status_code == 200 and b"TOTAL" in csv.data
    tela = casa["c"].get(f"/caixa/nfse/apuracao?mes={mes}&ambiente=homologacao")
    assert tela.status_code == 200 and "guia do ISS não sai daqui" in tela.get_data(as_text=True)


def test_o_csv_da_apuracao_desarma_a_formula_no_nome_do_tomador():
    """Revisão de segurança de 26/10/2026: o nome do tomador vem do cadastro
    do cliente, digitado no balcão; no CSV que o contador abre no Excel, um
    nome que começa com «=», «+», «-» ou «@» viraria fórmula. Ele tem de sair
    com o apóstrofo na frente, entre aspas, e o «;» dentro dele não pode
    deslocar as colunas."""
    import csv
    import io
    perigosos = ['=HYPERLINK("http://x/?"&A1;"ver")', "+1+1", "-2+3", "@SUM(A1:A2)",
                 "\t=1+1", "MARIO; DA SILVA"]
    nota = {"competencia": "2026-10-01", "numero": "1", "dps": "1/1", "chave": "=CHAVE",
            "tomador_documento": "***.000.002-**", "base": 10000, "aliquota": "2.00",
            "iss": 200, "estimado": False, "ibs": 0, "cbs": 0}
    apuracao = {"notas": [{**nota, "tomador": nome} for nome in perigosos],
                "total": {"base": 60000, "iss": 1200, "estimadas": 0, "ibs": 0, "cbs": 0}}
    import csv_seguro as CSVS
    texto = CSVS.gerar(NFSE.CABECALHO_DA_APURACAO, NFSE.linhas_da_apuracao(apuracao))
    linhas = list(csv.reader(io.StringIO(texto), delimiter=";"))
    assert len(linhas) == 2 + len(perigosos)
    assert all(len(linha) == 12 for linha in linhas)
    corpo = linhas[1:-1]
    assert [linha[4] for linha in corpo] == ["'" + perigosos[0], "'+1+1", "'-2+3",
                                             "'@SUM(A1:A2)", "'\t=1+1", "MARIO; DA SILVA"]
    assert all(linha[3] == "'=CHAVE" for linha in corpo)
    # nenhuma célula de texto começa como fórmula; os valores continuam números
    for linha in corpo:
        assert not any(c.startswith(("=", "+", "@", "\t", "\r")) for c in linha)
        assert linha[6] == "100,00" and linha[8] == "2,00"
    # QUOTE_ALL: toda célula sai entre aspas no arquivo
    assert texto.splitlines()[0].startswith('"competencia";"numero_nfse"')
    assert linhas[-1][0] == "TOTAL"


def test_parametros_do_municipio_sao_consultados_e_mostrados_como_vieram(casa):
    c = casa["c"]
    r = c.post("/administrativo/gestor/nfse", data={"csrf_token": _token(c),
                                                    "acao": "parametros"},
               follow_redirects=True)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "convenio" in html and MUNICIPIO in html
    caminhos = [u for _m, u in casa["sefin"].chamadas if "parametros_municipais" in u]
    assert any(u.endswith(f"/{MUNICIPIO}/convenio") for u in caminhos)
    assert any(u.endswith(f"/{MUNICIPIO}/210101") for u in caminhos)


# ------------------------------------------- desligada, papéis e segredo

def test_emissao_nasce_desligada_e_na_homologacao_e_nao_toca_a_rede(cg_casa_logada, sefin,
                                                                     credenciais):
    db = cg_casa_logada["db"]
    cfg = _cfg(db)
    assert (cfg["nfse_ligada"], cfg["nfse_ambiente"]) == ("0", "homologacao")
    rid = _recibo(db, numero=140)
    html = _emitir(cg_casa_logada, rid).get_data(as_text=True)
    assert "desligada" in html
    assert sefin.chamadas == []


def test_certificado_e_senha_ficam_fora_do_banco_e_do_rastro(cg_casa_logada, credenciais, pfx):
    c = cg_casa_logada["c"]
    from io import BytesIO
    html = c.post("/administrativo/gestor/nfse", data={
        "csrf_token": _token(c), "acao": "certificado", "senha": SENHA_DO_A1,
        "pfx": (BytesIO(pfx), "a1.pfx")}, content_type="multipart/form-data",
        follow_redirects=True).get_data(as_text=True)
    assert "SERVENTIA FICTICIA DE TESTE gravado" in html
    assert SENHA_DO_A1 not in html
    assert (credenciais / NFSE.ARQUIVO_DO_CERTIFICADO).read_bytes() == pfx
    with cg_casa_logada["db"].connect() as con:
        bd = banco(con)
        settings = json.dumps(bd.ler("SELECT key, value FROM settings ORDER BY key"))
        rastro = json.dumps(bd.ler("SELECT action, details FROM audit_logs ORDER BY id"))
    assert SENHA_DO_A1 not in settings and SENHA_DO_A1 not in rastro
    assert "NFSE_CERTIFICADO_GRAVADO" in rastro


def test_a_configuracao_e_do_admin_e_vai_ao_rastro(cg_casa_logada, credenciais):
    c = cg_casa_logada["c"]
    c.post("/administrativo/gestor/nfse", data={
        "csrf_token": _token(c), "acao": "configuracao", **CONFIG_LIGADA})
    db = cg_casa_logada["db"]
    assert _cfg(db)["nfse_ligada"] == "1"
    with db.connect() as con:
        rastro = banco(con).um("SELECT details FROM audit_logs WHERE action = %s "
                               "ORDER BY id DESC LIMIT 1", ("NFSE_CONFIGURACAO_ALTERADA",))
    assert '"nfse_ligada": {"de": "0", "para": "1"}' in rastro["details"]


def test_configuracao_com_aliquota_acima_de_cinco_por_cento_e_recusada(cg_casa_logada):
    with pytest.raises(NFSE.NfseError, match="máximo 5%"):
        NFSE.conferir_configuracao({**CONFIG_LIGADA, "nfse_aliquota": "6"})


def test_quem_nao_e_admin_nao_configura_e_o_auditor_nao_emite(casa):
    db, app = casa["db"], casa["app"]
    db.create_user("escrevente", "ESCREVENTE FICTICIA", "Senha#12345", "USER")
    db.create_user("auditora", "AUDITORA FICTICIA", "Senha#12345", "AUDITOR")
    rid = _recibo(db, numero=150)
    usuario = app.test_client()
    cg_login(usuario, "escrevente", "Senha#12345")
    assert usuario.get("/administrativo/gestor/nfse").status_code == 403
    assert usuario.get("/caixa/nfse").status_code == 200
    auditora = app.test_client()
    cg_login(auditora, "auditora", "Senha#12345")
    assert auditora.get(f"/caixa/nfse/recibo/{rid}").status_code == 200
    assert auditora.post(f"/caixa/nfse/recibo/{rid}/emitir",
                         data={"csrf_token": _token(auditora)}).status_code == 403
    assert casa["sefin"].chamadas == []


def test_post_sem_o_token_do_formulario_e_recusado(casa):
    rid = _recibo(casa["db"], numero=151)
    assert casa["c"].post(f"/caixa/nfse/recibo/{rid}/emitir").status_code == 400
    assert casa["sefin"].chamadas == []


def test_as_telas_abrem_e_a_fila_diz_o_que_falta(casa):
    db = casa["db"]
    _recibo(db, numero=160, documento=None)
    c = casa["c"]
    fila = c.get("/caixa/nfse")
    assert fila.status_code == 200
    assert "Falta o CPF ou CNPJ do tomador" in fila.get_data(as_text=True)
    assert c.get("/administrativo/gestor/nfse").status_code == 200
    assert "Emitir NFS-e" in c.get("/caixa/recibos").get_data(as_text=True)


# ------------------------------------------- F003 (23/11/2026): a trava no balcão
#
# P1 a P4 da proposta ao agente 07. Nenhum destes testes abre rede nem chama o
# emissor: o que se prova é o aviso, a marca do recibo e a leitura da fila.

def _lancamento_do_balcao(db, *, documento=None, pagador="PAGADORA FICTICIA DE TESTE",
                          valor="134,43", forma="PIX", **parcelas) -> int:
    """Um lançamento do balcão, ainda sem recibo, para o POST de «emitir recibo»."""
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO cx_lancamentos (data, natureza, sentido, forma_pagamento, valor,
                   pagador, pagador_documento, emolumentos, ferc, fadep, femp, ferrfis,
                   numero, ano, criado_em)
               VALUES (%s, 'RECEBIMENTO', 'ENTRADA', %s, %s, %s, %s, %s, %s, %s, %s, %s,
                       901, 2026, %s) RETURNING id""",
            (date.today().isoformat(), forma, valor, pagador, documento,
             parcelas.get("emolumentos"), parcelas.get("ferc"), parcelas.get("fadep"),
             parcelas.get("femp"), parcelas.get("ferrfis"),
             date.today().isoformat() + "T10:00:00"))[0]["id"])


def _emitir_recibo_do_balcao(casa, lancamento_id: int) -> dict:
    c = casa["c"]
    resposta = c.post(f"/caixa/recibo/{lancamento_id}", data={"csrf_token": _token(c)})
    assert resposta.status_code == 302, resposta.status_code
    with casa["db"].connect() as con:
        return dict(banco(con).um(
            "SELECT * FROM cx_recibos ORDER BY id DESC LIMIT 1"))


PARCELAS = {"emolumentos": "120,03", "ferc": "3,60", "fadep": "4,80", "femp": "4,80",
            "ferrfis": "1,20"}


_DADOS_DA_NOTA = {"tomador_documento": TOMADOR, "tomador_nome": "TOMADORA FICTICIA DE TESTE",
                  "tomador_cep": "65000-000", "tomador_municipio": MUNICIPIO,
                  "tomador_logradouro": "RUA FICTICIA", "tomador_numero": "10", "tomador_bairro": "CENTRO"}


def test_recibo_sem_cpf_com_emolumento_e_recusado_e_o_formulario_volta_pedindo_o_cpf(casa):
    # A regra de 23/11 (o recibo saía marcado) foi trocada em 29/11 pela decisão do titular:
    # NFS-e ligada + emolumento a tributar + pagador sem CPF/CNPJ = recibo recusado.
    db, c = casa["db"], casa["c"]
    lid = _lancamento_do_balcao(db, **PARCELAS)
    resposta = c.post(f"/caixa/recibo/{lid}", data={"csrf_token": _token(c)})
    pagina = resposta.get_data(as_text=True)
    assert resposta.status_code == 200 and "O recebimento está guardado no caixa" in pagina        # não é redirect
    assert "Falta o CPF ou CNPJ do tomador." in pagina
    assert 'name="tomador_documento"' in pagina
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM cx_recibos") == 0            # nada gravado
        assert banco(con).valor("SELECT recibo_id FROM cx_lancamentos WHERE id = %s", (lid,)) is None
    # só o CPF não basta (a regra agora é a da abertura: CPF, nome e endereço); com tudo, o recibo sai
    resposta = c.post(f"/caixa/recibo/{lid}", data={"csrf_token": _token(c),
                                                    "pagador_documento_informado": TOMADOR})
    assert resposta.status_code == 200 and "Falta o endereço do tomador" in resposta.get_data(as_text=True)
    resposta = c.post(f"/caixa/recibo/{lid}", data={"csrf_token": _token(c), **_DADOS_DA_NOTA})
    assert resposta.status_code == 302
    with db.connect() as con:
        r = dict(banco(con).um("SELECT * FROM cx_recibos"))
    assert r["numero"] == 1 and r["pagador_documento"] == TOMADOR
    assert not r["nfse_sem_condicao"]                       # veio completo: nada a avisar
    # o teor congelado não ganhou nada
    assert "nfse" not in (r["corpo"] or "").lower() and "sem_condicao" not in r["discriminacao"]
    assert casa["sefin"].chamadas == []


def test_recibo_com_cpf_que_nao_fecha_o_digito_e_recusado_e_o_cpf_volta_no_formulario(casa):
    db, c = casa["db"], casa["c"]
    lid = _lancamento_do_balcao(db, documento="00000000271", **PARCELAS)
    resposta = c.post(f"/caixa/recibo/{lid}", data={"csrf_token": _token(c)})
    pagina = resposta.get_data(as_text=True)
    assert resposta.status_code == 200 and "não confere (dígito verificador)" in pagina
    resposta = c.post(f"/caixa/recibo/{lid}", data={"csrf_token": _token(c),
                                                    "pagador_documento_informado": "000.000.002-71"})
    assert 'value="000.000.002-71"' in resposta.get_data(as_text=True)       # o formulário volta com o que se digitou
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM cx_recibos") == 0


def test_recibo_com_cpf_valido_e_endereco_no_cadastro_nasce_sem_marca(casa):
    db = casa["db"]
    _endereco(db, nome="PAGADORA FICTICIA DE TESTE")   # o endereço que o cadastro já guarda por CPF
    lid = _lancamento_do_balcao(db, documento=TOMADOR, **PARCELAS)
    r = _emitir_recibo_do_balcao(casa, lid)
    assert not r["nfse_sem_condicao"]
    assert "sem condição de gerar nota" not in casa["c"].get("/caixa/recibos").get_data(as_text=True)


def test_com_a_emissao_desligada_o_recibo_nao_ganha_marca(casa):
    db = casa["db"]
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_ligada": "0"})
    r = _emitir_recibo_do_balcao(casa, _lancamento_do_balcao(db, **PARCELAS))
    assert not r["nfse_sem_condicao"]


def test_completar_o_tomador_tira_a_marca_do_recibo_e_dos_outros_do_mesmo_cpf(casa):
    db = casa["db"]
    # recibo de antes da regra (carga), marcado «sem condição»: sem endereço ainda
    primeiro = {"id": _recibo(db, numero=169)}
    with db.transaction() as con:
        NFSE.marcar_condicao_do_recibo(con, primeiro["id"])
    with db.connect() as con:
        assert banco(con).valor("SELECT nfse_sem_condicao FROM cx_recibos WHERE id = %s", (primeiro["id"],))
    outro = _recibo(db, numero=170)                         # mesmo CPF, de carga
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_recibos SET nfse_sem_condicao = 'velha' WHERE id = %s",
                            (outro,))
    c = casa["c"]
    c.post(f"/caixa/nfse/recibo/{primeiro['id']}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "", "cep": "65000-000",
        "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
        "bairro": "CENTRO"})
    with db.connect() as con:
        marcas = {r["id"]: r["nfse_sem_condicao"] for r in banco(con).ler(
            "SELECT id, nfse_sem_condicao FROM cx_recibos WHERE id = ANY(%s) ORDER BY id",
            ([primeiro["id"], outro],))}
    assert marcas == {primeiro["id"]: None, outro: None}


def test_ato_gratuito_nao_ganha_marca_de_sem_condicao(casa):
    db = casa["db"]
    lid = _lancamento_do_balcao(db, forma="GRATUITO", valor="10,00")     # sem parcelas
    r = _emitir_recibo_do_balcao(casa, lid)
    assert not r["nfse_sem_condicao"]


# P3 — a separação do emolumento no lançamento

def test_lancamento_sem_parcelas_avisa_e_o_gratuito_nao_e_pendencia(casa):
    c, db = casa["c"], casa["db"]
    token = _token(c)
    c.post("/caixa", data={"csrf_token": token, "acao": "abrir", "saldo_inicial": "0"})
    dados = {"csrf_token": token, "acao": "lancar", "natureza": "RECEBIMENTO",
             "valor": "50,00", "forma_pagamento": "PIX", "descricao": "ato"}
    sem = c.post("/caixa", data=dados, follow_redirects=True).get_data(as_text=True)
    assert "não separa o emolumento dos fundos" in sem        # avisa; o lançamento foi gravado
    com = c.post("/caixa", data={**dados, "emolumentos": "40,00", "ferc": "10,00"},
                 follow_redirects=True).get_data(as_text=True)
    assert "não separa o emolumento dos fundos" not in com
    gratis = c.post("/caixa", data={**dados, "forma_pagamento": "GRATUITO"},
                    follow_redirects=True).get_data(as_text=True)
    assert "não separa o emolumento dos fundos" not in gratis
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM cx_lancamentos") == 3


def test_a_regra_da_separacao_so_pega_ato_pago_sem_parcela_nenhuma():
    sem = {"emolumentos": None, "ferc": "", "fadep": None, "femp": None, "ferrfis": None}
    assert NFSE.lancamento_sem_separacao("RECEBIMENTO", "PIX", sem)
    assert NFSE.lancamento_sem_separacao("COMPLEMENTO", "DINHEIRO", sem)
    assert not NFSE.lancamento_sem_separacao("RECEBIMENTO", "GRATUITO", sem)
    assert not NFSE.lancamento_sem_separacao("DEPOSITO_PREVIO", "PIX", sem)
    assert not NFSE.lancamento_sem_separacao("DESPESA", "PIX", sem)
    assert not NFSE.lancamento_sem_separacao("RECEBIMENTO", "PIX", {**sem, "emolumentos": "0,00"})
    assert not NFSE.lancamento_sem_separacao("RECEBIMENTO", "PIX", {**sem, "femp": "1,00"})


def test_lancamento_gratuito_sem_parcelas_tem_base_zero_e_nao_pendencia_de_corrigir(casa):
    db = casa["db"]
    rid = _recibo(db, numero=180, total="10,00", lancamentos=[{"valor": "10,00"}])
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_lancamentos SET forma_pagamento = 'GRATUITO' "
                            "WHERE recibo_id = %s", (rid,))
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
    assert item["base"] == 0 and item["gratuito"]
    assert not any("não separa" in p for p in item["pendencias"])


# P4 — ISS vazio como pendência de configuração

def test_aliquota_vazia_e_convenio_nao_conferido_sao_pendencia_de_configuracao(casa):
    db = casa["db"]
    assert NFSE.pendencias_do_iss(_cfg(db)) != []           # convênio não conferido (padrão)
    em_ordem = {**_cfg(db), "nfse_convenio_ativo": "1"}
    assert NFSE.pendencias_do_iss(em_ordem) == []
    sem_aliquota = {**em_ordem, "nfse_aliquota": "", "nfse_optante_simples": "2"}
    assert any("alíquota do ISS está vazia" in f for f in NFSE.pendencias_do_iss(sem_aliquota))
    # optante pelo padrão da casa com convênio ativo: a alíquota é a da Sefin, não é falta
    assert NFSE.pendencias_do_iss({**em_ordem, "nfse_aliquota": ""}) == []


def test_a_tela_do_admin_mostra_a_pendencia_do_iss_e_a_trava_de_emitir_segue_igual(casa):
    db = casa["db"]
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_aliquota": "",
                                       "nfse_optante_simples": "2"})
    rid = _recibo(db, numero=190)
    _endereco(db)
    c = casa["c"]
    fila = c.get("/caixa/nfse").get_data(as_text=True)
    gestor = c.get("/administrativo/gestor/nfse").get_data(as_text=True)
    assert "Pendência de configuração: ISS" in fila and "Pendência de configuração: ISS" in gestor
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
        grupos = NFSE.fila(con, _cfg(db))
    assert item["iss"] is None and item["configuracao_pendente"]
    assert item["pendencias"] == []                          # a trava de `preparar` não mudou
    assert [i["recibo"]["id"] for i in grupos["prontos"]] == [rid]


# P2 — o aviso diário, só leitura

def _contexto(db, agora=datetime(2026, 11, 24, 8, 30)):
    from types import SimpleNamespace
    return SimpleNamespace(db=db, agora=agora, processo={"pode_agir": True, "parametros": {}},
                           parametros={})


def test_o_aviso_diario_conta_o_que_ficou_sem_nota_e_nao_chama_o_emissor(casa):
    import nfse_aviso as AVISO
    db = casa["db"]
    _recibo(db, numero=200, documento=None, data="2026-11-23")      # de ontem, sem os dados
    pronto = _recibo(db, numero=201, data="2026-11-20")
    _endereco(db)                                                  # o 201 fica pronto
    enviando = _recibo(db, numero=202, data="2026-11-21")
    rejeitada = _recibo(db, numero=203, data="2026-11-21")
    with db.transaction() as con:
        bd = banco(con)
        for rid, situacao, quando in ((enviando, "ENVIANDO", "2026-11-23T10:00:00"),
                                      (rejeitada, "REJEITADA", "2026-11-23T10:00:00")):
            bd.escrever(
                """INSERT INTO nfse_notas (recibo_id, provedor, ambiente, situacao, serie,
                       numero_dps, id_dps, tomador_documento, tomador_nome, valor_servico,
                       xml_dps, mensagem, criado_em)
                   VALUES (%s, 'nacional', 'homologacao', %s, '1', %s, %s, %s, 'X', 100,
                           '<x/>', 'recusa de teste', %s)""",
                (rid, situacao, rid, f"DPS{rid}", TOMADOR, quando))
    antes = _cfg(db)
    r = AVISO.verificar(_contexto(db))
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    # 200 (sem dados) + 201 (pronto) sem nota; 202 ENVIANDO parada; 203 recusada
    assert (r["recibos_sem_nota"], r["de_ontem"], r["enviando_paradas"], r["recusadas"],
            r["total"]) == (2, 1, 1, 1, 4)
    assert {a["tipo"] for a in r["achados"]} == {"RECIBO_SEM_NOTA", "NOTA_ENVIANDO_PARADA",
                                                 "NOTA_REJEITADA"}
    assert TOMADOR not in str(r) and "TOMADORA" not in str(r)       # sem dado pessoal
    assert casa["sefin"].chamadas == [] and _cfg(db) == antes
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM nfse_notas") == 2
        assert pronto and NFSE.notas_do_recibo(con, pronto) == []


def test_o_aviso_diario_nao_acusa_enviando_recente_e_diz_ok_sem_pendencia(casa):
    import nfse_aviso as AVISO
    db = casa["db"]
    assert AVISO.verificar(_contexto(db))["situacao"] == "OK"
    rid = _recibo(db, numero=210, data="2026-11-24")
    _endereco(db)
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO nfse_notas (recibo_id, provedor, ambiente, situacao, serie,
                   numero_dps, id_dps, tomador_documento, tomador_nome, valor_servico,
                   xml_dps, criado_em)
               VALUES (%s, 'nacional', 'homologacao', 'ENVIANDO', '1', 1, 'DPS1', %s, 'X',
                       100, '<x/>', '2026-11-24T08:10:00')""", (rid, TOMADOR))
    r = AVISO.verificar(_contexto(db))
    assert r["enviando_paradas"] == 0 and r["recibos_sem_nota"] == 0 and r["situacao"] == "OK"


def test_o_aviso_diario_desligado_nao_inventa_pendencia_e_o_banco_ruim_vira_erro(casa):
    import nfse_aviso as AVISO
    db = casa["db"]
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_ligada": "0"})
    assert "desligada" in AVISO.verificar(_contexto(db))["relato"]

    class BancoQuebrado:
        def connect(self):
            raise RuntimeError("sem banco")
    erro = AVISO.verificar(_contexto(BancoQuebrado()))
    assert erro["situacao"] == "ERRO"                        # «não mediu» não é «zero»


def test_o_processo_do_aviso_nasce_desligado_e_sem_poder_de_agir(casa):
    import automacao as AU
    import nfse_aviso as AVISO
    db = casa["db"]
    with db.transaction() as con:
        AU.semear(con, datetime(2026, 11, 24, 8, 0))
        p = AU.por_codigo(con, AVISO.CODIGO)
    assert p and not p["ativo"] and not p["pode_agir"]
    assert p["alvo"] == "nfse_aviso:verificar" and p["robo_oficial"] == "FINANCEIRO"


def test_o_aviso_nao_importa_o_provedor_nem_chama_escrita_da_nfse():
    import ast
    arvore = ast.parse((RAIZ / "nfse_aviso.py").read_text(encoding="utf-8"))
    nomes = {n.attr for n in ast.walk(arvore) if isinstance(n, ast.Attribute)}
    nomes |= {n.id for n in ast.walk(arvore) if isinstance(n, ast.Name)}
    importados = {a.name for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
    importados |= {n.module for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom)}
    assert "nfse_provedor" not in importados
    assert not nomes & {"emitir", "enviar", "cancelar", "preparar", "emitir_lote",
                        "ler_certificado", "provedor_da_casa", "conferir_no_emissor",
                        "transporte_https"}


# ------------------------- 29/11/2026: os dados da nota são obrigatórios ao salvar o protocolo
#
# O balcão não abre o protocolo sem CPF/CNPJ válido, nome e endereço do tomador (as regras
# de `pendencias_do_tomador`), o cadastro `nfse_tomadores` preenche e é gravado, e ficam
# de fora o «só cálculo», a dispensa com motivo e a NFS-e desligada. Nenhum teste abre rede.

ENDERECO_DO_FORM = {"tomador_cep": "65000-000", "tomador_municipio": MUNICIPIO,
                    "tomador_logradouro": "RUA FICTICIA", "tomador_numero": "10",
                    "tomador_bairro": "CENTRO"}


def _abrir_protocolo(casa, **campos):
    """O POST de «Abrir protocolo» do balcão. Devolve a resposta e a quantidade de protocolos."""
    c = casa["c"]
    dados = {"csrf_token": _token(c), "acao": "novo", "atribuicao": "NOTAS",
             "interessado": "CLIENTE FICTICIO DE TESTE", "telefone": "(99) 99999-9999",
             **campos}
    resposta = c.post("/caixa/protocolos", data=dados, follow_redirects=False)
    casa["ultima"] = resposta.get_data(as_text=True)
    with casa["db"].connect() as con:
        n = banco(con).valor("SELECT count(*) FROM cx_protocolos")
    return resposta, int(n)


def _mensagem_de_recusa(casa) -> str:
    """A recusa devolve a tela na própria resposta (200), e não um redirect."""
    return casa["ultima"]


def test_protocolo_com_todos_os_dados_da_nota_abre_e_grava_o_cadastro(casa):
    resposta, n = _abrir_protocolo(casa, interessado_documento=TOMADOR, **ENDERECO_DO_FORM)
    assert resposta.status_code == 302 and n == 1
    with casa["db"].connect() as con:
        c = banco(con).um("SELECT * FROM nfse_tomadores WHERE documento = %s", (TOMADOR,))
        p = banco(con).um("SELECT interessado_documento FROM cx_protocolos")
    assert p["interessado_documento"] == TOMADOR            # o protocolo guarda como sempre
    assert (c["cep"], c["municipio"], c["logradouro"], c["numero"], c["bairro"]) == (
        "65000000", MUNICIPIO, "RUA FICTICIA", "10", "CENTRO")
    assert c["nome"] == "CLIENTE FICTICIO DE TESTE"


@pytest.mark.parametrize("campo, rotulo", [
    ("interessado_documento", "CPF/CNPJ"), ("tomador_cep", "CEP"),
    ("tomador_municipio", "município"), ("tomador_logradouro", "logradouro"),
    ("tomador_numero", "número"), ("tomador_bairro", "bairro")])
def test_falta_de_qualquer_campo_da_nota_recusa_o_protocolo_no_servidor(casa, campo, rotulo):
    dados = {"interessado_documento": TOMADOR, **ENDERECO_DO_FORM}
    dados[campo] = ""
    resposta, n = _abrir_protocolo(casa, **dados)
    assert resposta.status_code == 200 and n == 0           # a tela volta; nada foi gravado
    pagina = _mensagem_de_recusa(casa)
    assert "O protocolo não foi salvo" in pagina and "Preencha:" in pagina
    assert rotulo in pagina.split("Preencha:")[1][:200]
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT count(*) FROM nfse_tomadores") == 0


def test_cpf_que_nao_fecha_o_digito_recusa_o_protocolo(casa):
    resposta, n = _abrir_protocolo(casa, interessado_documento="00000000271",
                                   **ENDERECO_DO_FORM)
    assert n == 0
    assert "não confere (dígito verificador)" in _mensagem_de_recusa(casa)


def test_cep_ou_municipio_de_tamanho_errado_recusa_o_protocolo(casa):
    _, n = _abrir_protocolo(casa, interessado_documento=TOMADOR,
                            **{**ENDERECO_DO_FORM, "tomador_cep": "650"})
    assert n == 0
    assert "8 dígitos" in _mensagem_de_recusa(casa)


def test_o_cadastro_preenche_o_endereco_e_o_balcao_nao_digita_de_novo(casa):
    db = casa["db"]
    _endereco(db, nome="CLIENTE FICTICIO DE TESTE")    # o que `nfse_tomadores` já guarda
    resposta, n = _abrir_protocolo(casa, interessado_documento=TOMADOR)   # sem endereço no form
    assert resposta.status_code == 302 and n == 1
    # e o formulário se preenche pelo CPF/CNPJ (o que o JavaScript chama)
    c = casa["c"]
    dados = c.get(f"/caixa/protocolos/tomador-nfse?documento={TOMADOR}").get_json()
    assert dados["logradouro"] == "RUA FICTICIA" and dados["municipio"] == MUNICIPIO
    # dado pessoal não sai para documento que não fecha o dígito, nem sem cadastro
    assert c.get("/caixa/protocolos/tomador-nfse?documento=00000000271").get_json() == {}
    assert c.get(f"/caixa/protocolos/tomador-nfse?documento={OUTRO_TOMADOR}").get_json() == {}


def test_o_que_o_balcao_digita_atualiza_o_cadastro_e_o_recibo_nasce_sem_marca(casa):
    db = casa["db"]
    _endereco(db, nome="CLIENTE FICTICIO DE TESTE")
    _abrir_protocolo(casa, interessado_documento=TOMADOR,
                     **{**ENDERECO_DO_FORM, "tomador_logradouro": "RUA NOVA", "email": "a@b.com"})
    with db.connect() as con:
        c = banco(con).um("SELECT * FROM nfse_tomadores WHERE documento = %s", (TOMADOR,))
    assert c["logradouro"] == "RUA NOVA" and c["email"] == "a@b.com"
    r = _emitir_recibo_do_balcao(casa, _lancamento_do_balcao(
        db, documento=TOMADOR, pagador="CLIENTE FICTICIO DE TESTE", **PARCELAS))
    assert not r["nfse_sem_condicao"]                        # o balcão já deixou a nota possível


def test_so_exame_e_calculo_nao_exige_os_dados_da_nota(casa):
    resposta, n = _abrir_protocolo(casa, tipo="ORCAMENTO")   # sem CPF nem endereço
    assert resposta.status_code == 302 and n == 1


def test_atendimento_sem_emolumento_abre_com_motivo_e_so_com_motivo(casa):
    _, n = _abrir_protocolo(casa, nfse_dispensa="1", nfse_dispensa_motivo="curto")
    assert n == 0
    assert "escreva por que o atendimento não tem emolumento" in _mensagem_de_recusa(casa)
    resposta, n = _abrir_protocolo(
        casa, nfse_dispensa="1", nfse_dispensa_motivo="Registro de nascimento: ato gratuito.")
    assert resposta.status_code == 302 and n == 1
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT count(*) FROM nfse_tomadores") == 0
        a = banco(con).um("SELECT details FROM audit_logs WHERE action = 'PROTOCOLO_ABERTO'")
    assert "nfse_dispensada" in str(a["details"])


def test_com_a_nfse_desligada_o_protocolo_abre_como_sempre(casa):
    with casa["db"].transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_ligada": "0"})
    resposta, n = _abrir_protocolo(casa)                     # fluxo antigo: sem CPF, sem endereço
    assert resposta.status_code == 302 and n == 1
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT count(*) FROM nfse_tomadores") == 0
    pagina = casa["c"].get("/caixa/protocolos").get_data(as_text=True)
    assert "tomador_cep" not in pagina                       # nem aparece o bloco


def test_a_tela_mostra_os_campos_da_nota_como_obrigatorios_quando_a_nfse_esta_ligada(casa):
    pagina = casa["c"].get("/caixa/protocolos").get_data(as_text=True)
    for campo in ("tomador_cep", "tomador_municipio", "tomador_logradouro", "tomador_numero",
                  "tomador_bairro", "tomador_complemento"):
        assert f'name="{campo}"' in pagina
    assert pagina.count("data-nfse-obrig") >= 5


def test_sem_exigir_endereco_so_documento_e_nome_sao_exigidos(casa):
    with casa["db"].transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_exige_endereco": "0"})
    assert _abrir_protocolo(casa, interessado_documento=TOMADOR)[1] == 1   # sem endereço: abre
    assert _abrir_protocolo(casa)[1] == 1                    # sem CPF/CNPJ: recusado


def test_editar_ficha_antiga_sem_mexer_nos_dados_da_nota_nao_trava(casa):
    db = casa["db"]
    with db.transaction() as con:                            # protocolo de antes da regra
        pid = int(banco(con).escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado,
                   situacao, criado_em) VALUES ('2026.10.900', '2026-10-19', 'NOTAS',
                   'ANTIGO FICTICIO', 'ABERTO', '2026-10-19T10:00:00') RETURNING id""")[0]["id"])
    c = casa["c"]
    r = c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "telefone": "(99) 98888-7777"})
    assert r.status_code == 302
    with db.connect() as con:
        assert banco(con).valor("SELECT telefone FROM cx_protocolos WHERE id = %s", (pid,)) \
            == "(99) 98888-7777"
        assert banco(con).valor("SELECT count(*) FROM nfse_tomadores") == 0
    # mas o que se digita não entra pela metade: CPF novo sem endereço é recusado
    r = c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "interessado_documento": TOMADOR})
    assert r.status_code == 200                              # recusada: a tela volta
    with db.connect() as con:
        assert banco(con).valor(
            "SELECT interessado_documento FROM cx_protocolos WHERE id = %s", (pid,)) is None
    # e completo, entra e atualiza o cadastro
    c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "interessado_documento": TOMADOR,
        **ENDERECO_DO_FORM})
    with db.connect() as con:
        assert banco(con).valor(
            "SELECT interessado_documento FROM cx_protocolos WHERE id = %s", (pid,)) == TOMADOR
        assert banco(con).um("SELECT bairro FROM nfse_tomadores")["bairro"] == "CENTRO"


def test_a_gravacao_do_cadastro_no_protocolo_nao_apaga_o_email_de_quem_ja_tinha(casa):
    db = casa["db"]
    with db.transaction() as con:
        NFSE.gravar_tomador_do_protocolo(
            con, {"documento": TOMADOR, "nome": "FULANA", "email": "a@b.com",
                  **{k[8:]: v for k, v in ENDERECO_DO_FORM.items()}},
            por="teste", agora="2026-11-29T10:00:00")
    with db.transaction() as con:
        NFSE.gravar_tomador_do_protocolo(
            con, {"documento": TOMADOR, "nome": "FULANA"}, por="teste",
            agora="2026-11-29T11:00:00")
    with db.connect() as con:
        c = banco(con).um("SELECT * FROM nfse_tomadores WHERE documento = %s", (TOMADOR,))
    assert c["email"] == "a@b.com" and c["logradouro"] == "RUA FICTICIA"


# ------------------- consertos do #570: a recusa devolve a tela, o CPF trocado não herda, a grade

DIGITADO = {"interessado": "JOANA DIGITADA FICTICIA", "telefone": "(99) 91111-2222",
            "email": "joana@exemplo.invalid", "assunto": "ASSUNTO-DIGITADO-123",
            "observacao": "OBS-DIGITADA-456", "documento_numero": "DOC-789",
            "documento_descricao": "DESCRICAO-DIGITADA", "previsao_entrega": "2026-12-30",
            "atribuicao": "RTD", "tomador_complemento": "APTO 9"}


def _postar_novo(casa, **campos):
    c = casa["c"]
    dados = {"csrf_token": _token(c), "acao": "novo", "atribuicao": "NOTAS",
             "interessado": "CLIENTE FICTICIO DE TESTE", "telefone": "(99) 99999-9999", **campos}
    return c.post("/caixa/protocolos", data=dados)


def test_a_recusa_devolve_a_tela_com_tudo_o_que_foi_digitado_e_sem_redirect(casa):
    r = _postar_novo(casa, **{**DIGITADO, "interessado_documento": "00000000271",   # dígito errado
                              **ENDERECO_DO_FORM, "tomador_bairro": "BAIRRO-DIGITADO-321"})
    assert r.status_code == 200                              # a tela, e não um redirect
    pagina = r.get_data(as_text=True)
    assert "não confere (dígito verificador)" in pagina
    for valor in ("JOANA DIGITADA FICTICIA", "(99) 91111-2222", "joana@exemplo.invalid",
                  "ASSUNTO-DIGITADO-123", "OBS-DIGITADA-456", "DOC-789", "DESCRICAO-DIGITADA",
                  "2026-12-30", "00000000271", "RUA FICTICIA", "BAIRRO-DIGITADO-321", "APTO 9"):
        assert f'value="{valor}"' in pagina, valor
    assert '<option value="RTD" selected>' in pagina
    # nada de dado pessoal na sessão (cookie): só a mensagem vai pela via normal do flash
    with casa["c"].session_transaction() as s:
        assert "JOANA" not in str(dict(s)) and "00000000271" not in str(dict(s))
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT count(*) FROM cx_protocolos") == 0


def test_a_recusa_de_so_calculo_e_da_dispensa_curta_tambem_devolve_o_que_foi_digitado(casa):
    r = _postar_novo(casa, **DIGITADO, nfse_dispensa="1", nfse_dispensa_motivo="curto")
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "escreva por que o atendimento" in pagina
    assert 'name="nfse_dispensa" value="1" id="nfse-dispensa" style="width:16px;height:16px;'\
        'min-height:0;margin-top:2px" checked' in pagina
    assert 'value="curto"' in pagina and 'value="ASSUNTO-DIGITADO-123"' in pagina
    r = _postar_novo(casa, tipo="ORCAMENTO", **DIGITADO, interessado_documento="1")
    # só cálculo abre; e o formulário recusado por outro motivo mantém o tipo escolhido
    assert r.status_code == 302


def test_a_recusa_antiga_do_contato_tambem_devolve_a_tela(casa):
    r = _postar_novo(casa, **{**DIGITADO, "telefone": "", "email": ""})
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and 'value="ASSUNTO-DIGITADO-123"' in pagina


def test_cpf_trocado_depois_do_preenchimento_nao_grava_o_endereco_do_outro_no_cadastro(casa):
    db = casa["db"]
    _endereco(db)                                            # cadastro do CPF A (TOMADOR)
    # a tela foi preenchida pelo CPF A e o balcão trocou para B sem a tela limpar
    r = _postar_novo(casa, interessado_documento=OUTRO_TOMADOR, tomador_origem=TOMADOR,
                     **{**ENDERECO_DO_FORM, "tomador_logradouro": "RUA FICTICIA",
                        "tomador_cep": "65000000"}, interessado="NOME DE B")
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "ainda estão na tela dados do cadastro do outro CPF/CNPJ" in pagina
    assert "logradouro" in pagina.split("do outro CPF/CNPJ")[1][:120]
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM cx_protocolos") == 0
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = %s",
                             (OUTRO_TOMADOR,)) is None
    # a tela devolvida não leva a origem: quem confere e salva de novo é aceito
    assert 'name="tomador_origem" value=""' in pagina
    r = _postar_novo(casa, interessado_documento=OUTRO_TOMADOR,
                     **{**ENDERECO_DO_FORM, "tomador_logradouro": "RUA FICTICIA"},
                     interessado="NOME DE B")
    assert r.status_code == 302


def test_origem_igual_ao_documento_ou_vazia_nao_atrapalha(casa):
    _endereco(casa["db"], nome="CLIENTE FICTICIO DE TESTE")
    assert _postar_novo(casa, interessado_documento=TOMADOR, tomador_origem=TOMADOR,
                        **ENDERECO_DO_FORM).status_code == 302
    assert _postar_novo(casa, interessado_documento=TOMADOR, tomador_origem="",
                        **ENDERECO_DO_FORM).status_code == 302


def test_ficha_recusada_devolve_a_tela_na_aba_dos_dados_com_o_que_foi_digitado(casa):
    db = casa["db"]
    with db.transaction() as con:
        pid = int(banco(con).escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado,
                   situacao, criado_em) VALUES ('2026.10.901', '2026-10-19', 'NOTAS',
                   'ANTIGO FICTICIO', 'ABERTO', '2026-10-19T10:00:00') RETURNING id""")[0]["id"])
    c = casa["c"]
    r = c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "telefone": "(99) 93333-4444",
        "interessado_documento": "00000000271", "documento_numero": "NUM-FICHA-1",
        "tomador_cep": "65000000", "tomador_municipio": MUNICIPIO,
        "tomador_logradouro": "RUA DA FICHA", "tomador_numero": "3", "tomador_bairro": "B"})
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "não confere (dígito verificador)" in pagina
    for v in ("(99) 93333-4444", "00000000271", "NUM-FICHA-1", "RUA DA FICHA"):
        assert f'value="{v}"' in pagina, v
    assert f'action="/caixa/protocolos/{pid}#dados"' in pagina
    with db.connect() as con:
        assert banco(con).valor("SELECT telefone FROM cx_protocolos WHERE id = %s", (pid,)) is None


def test_o_bloco_da_nota_ocupa_as_duas_colunas_e_a_ficha_nao_marca_asterisco_indevido(casa):
    c, db = casa["c"], casa["db"]
    abertura = c.get("/caixa/protocolos").get_data(as_text=True)
    assert "grid-column:1/-1" in abertura.split('class="cx-nfse"')[1][:200]
    assert "CEP * <input" in abertura or "CEP * " in abertura
    with db.transaction() as con:
        pid = int(banco(con).escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado,
                   situacao, criado_em) VALUES ('2026.10.902', '2026-10-19', 'NOTAS',
                   'ANTIGO FICTICIO', 'ABERTO', '2026-10-19T10:00:00') RETURNING id""")[0]["id"])
    ficha = c.get(f"/caixa/protocolos/{pid}").get_data(as_text=True)
    bloco = ficha.split('class="cx-nfse"')[1].split("</fieldset>")[0]
    assert "grid-column:1/-1" in bloco[:200]
    assert "<label>CEP <input" in bloco and "CEP *" not in bloco   # não é obrigatório ali


# ------------- 2ª rodada dos consertos: a ficha nasce com a origem, «mexeu» pelo cadastro, município por nome

def _ficha_com(db, *, documento=None, interessado="ANTIGO FICTICIO", numero="2026.10.910") -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado,
                   interessado_documento, situacao, criado_em)
               VALUES (%s, '2026-10-19', 'NOTAS', %s, %s, 'ABERTO', '2026-10-19T10:00:00')
               RETURNING id""", (numero, interessado, documento))[0]["id"])


def _municipios(db, linhas=(("2111300", "MA", "São Luís"), ("2100055", "MA", "Açailândia"),
                            ("3550308", "SP", "São Paulo"))) -> None:
    with db.transaction() as con:
        for cod, uf, nome in linhas:
            banco(con).escrever(
                """INSERT INTO ib_municipios (codigo_ibge, codigo_uf, codigo_mun, uf, nome, nome_norm)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (int(cod), int(cod[:2]), cod[2:], uf, nome, IB.normalizar_nome(nome)))


def test_a_ficha_com_cadastro_nasce_com_a_origem_e_com_o_que_veio_dele(casa):
    db = casa["db"]
    _endereco(db)
    pid = _ficha_com(db, documento=TOMADOR)
    pagina = casa["c"].get(f"/caixa/protocolos/{pid}").get_data(as_text=True)
    assert f'name="tomador_origem" value="{TOMADOR}"' in pagina
    assert '"logradouro": "RUA FICTICIA"' in pagina and '"bairro": "CENTRO"' in pagina
    # sem cadastro (ou sem documento), nasce vazia
    outra = _ficha_com(db, documento=OUTRO_TOMADOR, numero="2026.10.911")
    pagina = casa["c"].get(f"/caixa/protocolos/{outra}").get_data(as_text=True)
    assert 'name="tomador_origem" value=""' in pagina


def test_ficha_com_cpf_trocado_para_b_nao_leva_o_endereco_de_a(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)
    with db.transaction() as con:                            # o nome do cadastro de A é o do protocolo
        banco(con).escrever("UPDATE nfse_tomadores SET nome = 'ANTIGO FICTICIO' WHERE documento = %s",
                            (TOMADOR,))
    pid = _ficha_com(db, documento=TOMADOR)
    r = c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "interessado_documento": OUTRO_TOMADOR,
        "tomador_origem": TOMADOR, **ENDERECO_DO_FORM, "tomador_logradouro": "RUA FICTICIA"})
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "dados do cadastro do outro CPF/CNPJ" in pagina
    aviso = pagina.split("dados do cadastro do outro CPF/CNPJ")[1][:80]
    assert "logradouro" in aviso and "nome" not in aviso     # o nome da ficha é do protocolo
    assert 'name="tomador_origem" value=""' in pagina        # salvar de novo vale
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = %s", (OUTRO_TOMADOR,)) is None
        assert banco(con).valor("SELECT interessado_documento FROM cx_protocolos WHERE id = %s", (pid,)) == TOMADOR


def test_recusa_na_abertura_devolve_a_origem_e_o_que_veio_do_cadastro(casa):
    _endereco(casa["db"])
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE nfse_tomadores SET nome = 'CADASTRADA FICTICIA' WHERE documento = %s",
                            (TOMADOR,))
    # a recusa é de outro assunto (sem telefone/e-mail): a origem e o preenchido voltam
    r = _postar_novo(casa, interessado="CADASTRADA FICTICIA", interessado_documento=TOMADOR,
                     tomador_origem=TOMADOR, telefone="", **ENDERECO_DO_FORM)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200
    assert f'name="tomador_origem" value="{TOMADOR}"' in pagina
    assert '"logradouro": "RUA FICTICIA"' in pagina and '"nome": "CADASTRADA FICTICIA"' in pagina
    # a recusa por dado do outro CPF/CNPJ devolve a origem vazia (senão salvar de novo nunca valeria)
    r = _postar_novo(casa, interessado="NOME", interessado_documento=OUTRO_TOMADOR,
                     tomador_origem=TOMADOR, **ENDERECO_DO_FORM)
    assert 'name="tomador_origem" value=""' in r.get_data(as_text=True)


def test_ficha_com_cadastro_incompleto_troca_so_o_telefone_sem_ser_recusada(casa):
    db, c = casa["db"], casa["c"]
    with db.transaction() as con:                            # cadastro só com o CEP
        banco(con).escrever("INSERT INTO nfse_tomadores (documento, cep) VALUES (%s, '65000000')",
                            (TOMADOR,))
    pid = _ficha_com(db, documento=TOMADOR)
    r = c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "telefone": "(99) 94444-5555",
        "interessado_documento": TOMADOR, "tomador_origem": TOMADOR,
        "tomador_cep": "65000-000"})                          # o que a ficha mostrou, intacto
    assert r.status_code == 302
    with db.connect() as con:
        assert banco(con).valor("SELECT telefone FROM cx_protocolos WHERE id = %s", (pid,)) == "(99) 94444-5555"
    # mexer no endereço, aí sim, exige o conjunto
    r = c.post(f"/caixa/protocolos/{pid}", data={
        "csrf_token": _token(c), "acao": "contato", "interessado_documento": TOMADOR,
        "tomador_cep": "65000-001"})
    assert r.status_code == 200 and "Falta o endereço do tomador" in r.get_data(as_text=True)


def test_mudou_o_tomador_compara_com_o_cadastro_e_nao_com_o_vazio(casa):
    db = casa["db"]
    _endereco(db)
    with db.connect() as con:
        igual = {"documento": TOMADOR, "cep": "65000-000", "municipio": MUNICIPIO,
                 "logradouro": "RUA FICTICIA", "numero": "10", "bairro": "CENTRO"}
        assert not NFSE.mudou_o_tomador(con, igual, TOMADOR)
        assert NFSE.mudou_o_tomador(con, {**igual, "numero": "11"}, TOMADOR)
        assert NFSE.mudou_o_tomador(con, {**igual, "documento": OUTRO_TOMADOR}, TOMADOR)
        assert not NFSE.mudou_o_tomador(con, {"documento": ""}, "")      # sem nada, nada mudou


def test_municipio_por_nome_so_aparece_com_a_tabela_povoada(casa):
    db, c = casa["db"], casa["c"]
    with db.connect() as con:
        assert not NFSE.municipios_carregados(con) and NFSE.buscar_municipios(con, "sao luis") == []
    pagina = c.get("/caixa/protocolos").get_data(as_text=True)
    assert 'id="nfse-municipio-busca"' not in pagina and 'name="tomador_municipio"' in pagina  # como hoje
    assert c.get("/caixa/protocolos/municipios?q=sao").get_json() == []
    _municipios(db)
    with db.connect() as con:
        assert NFSE.municipios_carregados(con)
    assert 'id="nfse-municipio-busca"' in c.get("/caixa/protocolos").get_data(as_text=True)
    assert 'name="tomador_municipio"' in c.get("/caixa/protocolos").get_data(as_text=True)


def test_busca_de_municipio_por_nome_uf_e_codigo(casa):
    db, c = casa["db"], casa["c"]
    _municipios(db)
    achou = c.get("/caixa/protocolos/municipios?q=sao lu").get_json()
    assert achou == [{"codigo": "2111300", "nome": "São Luís", "uf": "MA"}]       # sem acento, prefixo
    assert [m["uf"] for m in c.get("/caixa/protocolos/municipios?q=são").get_json()] == ["MA", "SP"]
    assert c.get("/caixa/protocolos/municipios?q=sao/SP").get_json()[0]["codigo"] == "3550308"
    assert c.get("/caixa/protocolos/municipios?q=sao pa MA").get_json() == []     # UF filtra
    assert c.get("/caixa/protocolos/municipios?q=a").get_json() == []             # curto demais
    assert c.get("/caixa/protocolos/municipios?codigo=2100055").get_json()[0]["nome"] == "Açailândia"
    assert c.get("/caixa/protocolos/municipios?codigo=2100").get_json() == []


def test_com_a_tabela_povoada_o_codigo_digitado_continua_valendo_e_grava(casa):
    _municipios(casa["db"])
    r = _postar_novo(casa, interessado_documento=TOMADOR, **{**ENDERECO_DO_FORM,
                                                              "tomador_municipio": "2111300"})
    assert r.status_code == 302
    with casa["db"].connect() as con:
        assert banco(con).um("SELECT municipio FROM nfse_tomadores WHERE documento = %s",
                             (TOMADOR,))["municipio"] == "2111300"


# ------------- 29/11/2026, «Sim, recusar»: recibo com emolumento e sem CPF/CNPJ do pagador não sai
#
# NFS-e ligada + base tributável > 0 + pagador sem CPF/CNPJ (ou dígito que não fecha) = recibo recusado
# na própria transação: sem número gasto, sem efeito parcial; a tela pede o documento e o recibo sai.

def _recibos(db) -> list[dict]:
    with db.connect() as con:
        return [dict(r) for r in banco(con).ler("SELECT * FROM cx_recibos ORDER BY id")]


def _recibo_do_lancamento(casa, lancamento_id: int, **extra):
    c = casa["c"]
    return c.post(f"/caixa/recibo/{lancamento_id}", data={"csrf_token": _token(c), **extra})


def test_recibo_com_emolumento_e_sem_cpf_e_recusado_sem_gastar_numero_nem_desfazer_o_recebimento(casa):
    db = casa["db"]
    lid = _lancamento_do_balcao(db, **PARCELAS)              # sem CPF
    r = _recibo_do_lancamento(casa, lid)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "O recebimento está guardado no caixa" in pagina
    assert "Falta o CPF ou CNPJ do tomador." in pagina and 'name="tomador_documento"' in pagina
    assert _recibos(db) == []                                # nada gravado
    with db.connect() as con:                                # o recebimento está lá, sem recibo
        l = banco(con).um("SELECT recibo_id, valor FROM cx_lancamentos WHERE id = %s", (lid,))
    assert l["recibo_id"] is None and l["valor"] == "134,43"
    # a tela devolve o formulário; informado só o CPF, falta o endereço: segue recusado
    r = _recibo_do_lancamento(casa, lid, pagador_documento_informado="000.000.002-72")
    assert r.status_code == 200 and "Falta o endereço do tomador" in r.get_data(as_text=True)
    assert _recibos(db) == []
    # com os dados da nota, o recibo sai com o PRIMEIRO número (nenhum foi gasto)
    r = _recibo_do_lancamento(casa, lid, **{**_DADOS_DA_NOTA, "tomador_documento": "000.000.002-72"})
    assert r.status_code == 302
    (rec,) = _recibos(db)
    assert rec["numero"] == 1 and rec["pagador_documento"] == "000.000.002-72"


def test_cpf_informado_com_digito_errado_continua_recusado_e_volta_preenchido(casa):
    db = casa["db"]
    lid = _lancamento_do_balcao(db, **PARCELAS)
    r = _recibo_do_lancamento(casa, lid, pagador_documento_informado="000.000.002-71")
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "não confere (dígito verificador)" in pagina
    assert 'value="000.000.002-71"' in pagina and _recibos(db) == []


def test_cpf_do_lancamento_com_digito_errado_tambem_e_recusado(casa):
    lid = _lancamento_do_balcao(casa["db"], documento="00000000271", **PARCELAS)
    r = _recibo_do_lancamento(casa, lid)
    assert r.status_code == 200 and "não confere" in r.get_data(as_text=True)
    assert _recibos(casa["db"]) == []


def test_recibo_gratuito_so_de_fundos_nfse_desligada_e_anterior_ao_inicio_seguem_saindo_sem_cpf(casa):
    db = casa["db"]
    # ato gratuito
    r = _recibo_do_lancamento(casa, _lancamento_do_balcao(db, forma="GRATUITO", valor="10,00"))
    assert r.status_code == 302
    # só de fundos (sem emolumento a tributar)
    r = _recibo_do_lancamento(casa, _lancamento_do_balcao(db, ferc="3,60", valor="3,60"))
    assert r.status_code == 302
    # recibo que a nota não alcança (nfse_inicio no futuro)
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_inicio": "2999-01-01"})
    assert _recibo_do_lancamento(casa, _lancamento_do_balcao(db, **PARCELAS)).status_code == 302
    # NFS-e desligada
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_ligada": "0"})
    assert _recibo_do_lancamento(casa, _lancamento_do_balcao(db, **PARCELAS)).status_code == 302
    assert len(_recibos(db)) == 4


def _protocolo_pago(db, *, interessado_doc=None, pagador="PAGADORA DO PROTOCOLO", pagador_doc=None,
                    numero="2026.11.920") -> int:
    with db.transaction() as con:
        bd = banco(con)
        pid = int(bd.escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado,
                   interessado_documento, situacao, criado_em)
               VALUES (%s, %s, 'NOTAS', 'INTERESSADO FICTICIO', %s, 'PAGO', %s) RETURNING id""",
            (numero, date.today().isoformat(), interessado_doc,
             date.today().isoformat() + "T09:00:00"))[0]["id"])
        lid = int(bd.escrever(
            """INSERT INTO cx_lancamentos (data, natureza, sentido, forma_pagamento, valor, pagador,
                   pagador_documento, emolumentos, ferc, fadep, femp, ferrfis, protocolo_id,
                   numero, ano, criado_em)
               VALUES (%s, 'RECEBIMENTO', 'ENTRADA', 'PIX', '134,43', %s, %s, '120,03', '3,60', '4,80',
                       '4,80', '1,20', %s, 902, 2026, %s) RETURNING id""",
            (date.today().isoformat(), pagador, pagador_doc, pid,
             date.today().isoformat() + "T10:00:00"))[0]["id"])
        bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato, quantidade,
                   valor_total, emolumentos, ferc, fadep, femp, ferrfis, quitado, quitado_em, lancamento_id)
               VALUES (%s, 'Certidão', '16.3', 1, '134,43', '120,03', '3,60', '4,80', '4,80', '1,20', 1, %s, %s)""",
            (pid, date.today().isoformat() + "T10:00:00", lid))
    return pid


def test_recibo_do_protocolo_sem_cpf_e_recusado_e_sai_com_o_cpf_informado_na_tela(casa):
    db, c = casa["db"], casa["c"]
    pid = _protocolo_pago(db)
    r = c.post(f"/caixa/protocolos/{pid}/recibo", data={"csrf_token": _token(c)})
    assert r.status_code == 200 and "Escolha quem é o tomador" in r.get_data(as_text=True)
    assert _recibos(db) == []
    with db.connect() as con:                                # as marcas dos itens foram desfeitas
        assert banco(con).valor("SELECT count(*) FROM cx_protocolo_atos WHERE recibo_id IS NOT NULL") == 0
        assert banco(con).valor("SELECT count(*) FROM cx_lancamentos WHERE recibo_id IS NOT NULL") == 0
    r = c.post(f"/caixa/protocolos/{pid}/recibo", data={
        "csrf_token": _token(c), "tomador_escolha": "pagador", **_DADOS_DA_NOTA})
    assert r.status_code == 302
    (rec,) = _recibos(db)
    assert rec["numero"] == 1 and rec["pagador_documento"] == TOMADOR


def test_recibo_do_protocolo_com_o_interessado_escolhido_nao_vira_documento_do_pagador_no_cadastro(casa):
    db = casa["db"]
    _endereco(db, nome="INTERESSADO FICTICIO")         # o cadastro do interessado (TOMADOR)
    pid = _protocolo_pago(db, interessado_doc=TOMADOR)
    c = casa["c"]
    r = c.post(f"/caixa/protocolos/{pid}/recibo", data={
        "csrf_token": _token(c), "tomador_escolha": "interessado",
        "tomador_documento": TOMADOR, "tomador_nome": "INTERESSADO FICTICIO"})
    assert r.status_code == 302
    with db.connect() as con:
        linha = banco(con).um("SELECT * FROM nfse_tomador_do_recibo")
    assert linha["escolha"] == "interessado" and linha["documento"] == TOMADOR


def test_pagador_diferente_do_interessado_o_documento_que_vale_e_o_do_pagador(casa):
    db, c = casa["db"], casa["c"]
    # o interessado tem CPF válido, mas quem pagou informou um CPF que não fecha: recusa
    pid = _protocolo_pago(db, interessado_doc=TOMADOR, pagador="OUTRA PESSOA", pagador_doc="00000000271")
    r = c.post(f"/caixa/protocolos/{pid}/recibo", data={
        "csrf_token": _token(c), "tomador_escolha": "pagador"})
    assert r.status_code == 200 and "OUTRA PESSOA" in r.get_data(as_text=True)
    assert "não confere" in r.get_data(as_text=True)
    r = c.post(f"/caixa/protocolos/{pid}/recibo", data={
        "csrf_token": _token(c), "tomador_escolha": "pagador",
        **{**_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR, "tomador_nome": "OUTRA PESSOA"}})
    assert r.status_code == 302
    (rec,) = _recibos(db)
    assert rec["pagador"] == "OUTRA PESSOA" and rec["pagador_documento"] == OUTRO_TOMADOR


def test_o_que_a_nota_nao_alcanca_nao_exige_o_tomador(casa):
    db = casa["db"]
    rid = _recibo(db, numero=180, documento=None)            # recibo de carga, sem CPF, com emolumento
    with db.connect() as con:
        assert NFSE._recibo_que_exige_tomador(con, rid, _cfg(db)) is not None
        assert NFSE._recibo_que_exige_tomador(con, rid, {**_cfg(db), "nfse_ligada": "0"}) is None
        assert NFSE._recibo_que_exige_tomador(con, rid, {**_cfg(db), "nfse_inicio": "2999-01-01"}) is None


# --------------------- o tomador do recibo: interessado ou pagador, uma pessoa inteira (29/11/2026)

CNPJ_DO_PAGADOR = "00000010000127"      # fictício (o do prestador dos testes, aqui como pagador)


def test_relacao_entre_pessoas_mesmo_documento_com_nomes_diferentes_e_duvida_nao_certeza():
    R = NFSE.relacao_entre_pessoas
    assert R({"nome": "A", "documento": TOMADOR}, {"nome": "B", "documento": "000.000.002-72"}) == "duvida"
    assert R({"nome": "Ana  TESTE.", "documento": TOMADOR}, {"nome": "ANA TESTE", "documento": TOMADOR}) == "sim"
    assert R({"nome": "JOAO SILVA", "documento": TOMADOR}, {"nome": "JOAO SILVA", "documento": OUTRO_TOMADOR}) == "nao"
    assert R({"nome": "João  Silva", "documento": ""}, {"nome": "JOAO SILVA", "documento": TOMADOR}) == "sim"   # atendimento comum
    assert R({"nome": "João", "documento": ""}, {"nome": "Maria", "documento": TOMADOR}) == "nao"
    assert R({"nome": "Maria", "documento": ""}, {"nome": "MARIA", "documento": ""}) == "sim"
    assert R({"nome": "", "documento": OUTRO_TOMADOR}, {"nome": "ANA", "documento": TOMADOR}) == "nao"    # lançamento só com CPF
    assert not NFSE.mesma_pessoa({"nome": "A", "documento": TOMADOR}, {"nome": "B", "documento": TOMADOR})


def _protocolo_e_lancamento(db, *, interessado, interessado_doc, pagador, pagador_doc, numero="2026.11.930") -> int:
    """O recibo do protocolo vem de `_protocolo_pago`; aqui só muda quem é quem."""
    with db.transaction() as con:
        banco(con).escrever("DELETE FROM cx_protocolo_atos WHERE 1=0")
    pid = _protocolo_pago(db, interessado_doc=interessado_doc, pagador=pagador, pagador_doc=pagador_doc,
                          numero=numero)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_protocolos SET interessado = %s WHERE id = %s", (interessado, pid))
    return pid


def _emitir_protocolo(casa, pid, **extra):
    c = casa["c"]
    return c.post(f"/caixa/protocolos/{pid}/recibo", data={"csrf_token": _token(c), **extra})


def _linha_do_tomador(db, recibo_id=None):
    with db.connect() as con:
        return banco(con).um("SELECT * FROM nfse_tomador_do_recibo ORDER BY recibo_id DESC LIMIT 1")


def test_pagador_igual_ao_interessado_nao_pergunta_nada(casa):
    db = casa["db"]
    _endereco(db, nome="JOAO DA SILVA")
    # mesmo documento, nomes escritos diferente: é a mesma pessoa
    pid = _protocolo_e_lancamento(db, interessado="JOAO DA SILVA", interessado_doc=TOMADOR,
                                  pagador="João da Silva", pagador_doc=TOMADOR)
    r = _emitir_protocolo(casa, pid, tomador_nome="JOAO DA SILVA")
    assert r.status_code == 302
    assert (_linha_do_tomador(db) or {}).get("escolha") is None        # sem pergunta, sem escolha


def test_diferente_escolhendo_o_interessado_a_nota_leva_o_nome_e_o_documento_dele(casa):
    db = casa["db"]
    _endereco(db, nome="INTERESSADO FICTICIO")          # cadastro do interessado
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR)
    r = _emitir_protocolo(casa, pid)
    assert r.status_code == 200 and "Escolha quem é o tomador" in r.get_data(as_text=True)
    assert _recibos(db) == []
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_documento=TOMADOR,
                          tomador_nome="INTERESSADO FICTICIO")
    assert r.status_code == 302
    (rec,) = _recibos(db)
    assert rec["pagador"] == "PAGADORA FICTICIA" and rec["pagador_documento"] == OUTRO_TOMADOR  # o recibo não muda
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rec["id"], _cfg(db))
    t = item["tomador"]
    assert (t.nome, t.documento) == ("INTERESSADO FICTICIO", TOMADOR)   # uma pessoa inteira
    assert not item["pendencias"] or all("tomador" not in p for p in item["pendencias"])


def test_diferente_escolhendo_o_pagador_a_nota_leva_o_pagador(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR)
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
        **_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR, "tomador_nome": "PAGADORA FICTICIA"})
    assert r.status_code == 302
    (rec,) = _recibos(db)
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, rec["id"], _cfg(db))["tomador"]
    assert (t.nome, t.documento) == ("PAGADORA FICTICIA", OUTRO_TOMADOR)
    assert _linha_do_tomador(db)["escolha"] == "pagador"


def test_documento_so_de_um_dos_dois_ainda_pergunta_e_a_pessoa_sem_documento_e_recusada(casa):
    db = casa["db"]
    _endereco(db)
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA SEM DOCUMENTO", pagador_doc=None)
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", tomador_nome="PAGADORA SEM DOCUMENTO")
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "Falta o CPF ou CNPJ do tomador." in pagina
    assert _recibos(db) == []                  # o documento do interessado NÃO é emprestado ao pagador
    assert 'value="PAGADORA SEM DOCUMENTO"' in pagina


def test_nome_igual_e_documento_diferente_sao_pessoas_diferentes(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="MARIA SOUZA", interessado_doc=TOMADOR,
                                  pagador="Maria  Souza", pagador_doc=OUTRO_TOMADOR)
    r = _emitir_protocolo(casa, pid)
    assert r.status_code == 200 and "Escolha quem é o tomador" in r.get_data(as_text=True)


def test_pagador_empresa_com_cnpj_escolhido_emite(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="PESSOA FICTICIA", interessado_doc=TOMADOR,
                                  pagador="EMPRESA FICTICIA LTDA", pagador_doc=CNPJ_DO_PAGADOR)
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
        **_DADOS_DA_NOTA, "tomador_documento": CNPJ_DO_PAGADOR, "tomador_nome": "EMPRESA FICTICIA LTDA"})
    assert r.status_code == 302
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))["tomador"]
    assert t.documento == CNPJ_DO_PAGADOR and t.nome == "EMPRESA FICTICIA LTDA"


def test_a_escolha_fica_na_auditoria_sem_dado_pessoal_a_mais(casa):
    db = casa["db"]
    _endereco(db, nome="INTERESSADO FICTICIO")
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR)
    _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_documento=TOMADOR,
                      tomador_nome="INTERESSADO FICTICIO")
    with db.connect() as con:
        linhas = banco(con).ler("SELECT details FROM audit_logs WHERE action = 'NFSE_TOMADOR_ESCOLHIDO'")
    assert len(linhas) == 1
    detalhe = linhas[0]["details"]
    assert '"interessado"' in detalhe and TOMADOR not in detalhe and "INTERESSADO" not in detalhe


def _recibo_de_protocolo_diferente(db, numero=190):
    """Recibo de carga ligado a um protocolo cujo interessado não é o pagador."""
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR,
                                  numero=f"2026.11.{numero}")
    rid = _recibo(db, numero=numero, documento=OUTRO_TOMADOR, pagador="PAGADORA FICTICIA")
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
        banco(con).escrever("UPDATE cx_lancamentos SET recibo_id = %s WHERE protocolo_id = %s", (rid, pid))
    return rid


def test_na_fila_o_escrevente_troca_o_tomador_enquanto_nao_ha_nota(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)
    rid = _recibo_de_protocolo_diferente(db)
    pagina = c.get(f"/caixa/nfse/recibo/{rid}").get_data(as_text=True)
    assert "O pagador é outra pessoa que o interessado" in pagina
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, rid, _cfg(db))["tomador"]
    assert t.documento == TOMADOR and t.nome == "INTERESSADO FICTICIO" and t.tem_endereco
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "pagador"})
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, rid, _cfg(db))["tomador"]
    assert t.documento == OUTRO_TOMADOR and t.nome == "PAGADORA FICTICIA"
    assert not t.tem_endereco                                           # o endereço é de quem se escolhe


def test_nota_emitida_nao_troca_de_tomador(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db, nome="INTERESSADO FICTICIO")
    _endereco(db, OUTRO_TOMADOR, nome="PAGADORA FICTICIA")
    rid = _recibo_de_protocolo_diferente(db)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    assert _emitir(casa, rid).status_code == 200
    antes = _linha_do_tomador(db)
    r = c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "pagador"},
               follow_redirects=True)
    assert "já foi emitida" in r.get_data(as_text=True)
    assert _linha_do_tomador(db)["documento"] == antes["documento"] == TOMADOR


def test_sem_pessoas_diferentes_a_fila_nao_oferece_escolha(casa):
    rid = _recibo(casa["db"], numero=191)
    pagina = casa["c"].get(f"/caixa/nfse/recibo/{rid}").get_data(as_text=True)
    assert "O pagador é outra pessoa" not in pagina


# ------------- consertos do tomador do recibo: o recibo comum só CONFERE, e o que escreve preserva o cadastro

def _cadastro_completo(db, documento=TOMADOR, nome="NOME DO CADASTRO"):
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO nfse_tomadores (documento, nome, cep, municipio, logradouro, numero, bairro,
                   complemento, email) VALUES (%s, %s, '65000000', %s, 'RUA FICTICIA', '10', 'CENTRO',
                   'APTO 1', 'cadastro@exemplo.invalid')""", (documento, nome, MUNICIPIO))


def _cadastro(db, documento=TOMADOR) -> dict:
    with db.connect() as con:
        return dict(banco(con).um("SELECT * FROM nfse_tomadores WHERE documento = %s", (documento,)))


def test_recibo_comum_nao_apaga_complemento_email_nem_troca_o_nome_do_cadastro(casa):
    db = casa["db"]
    _cadastro_completo(db)
    antes = _cadastro(db)
    # pagador = interessado (mesmo CPF, nome escrito de outro jeito no caixa), nada digitado, sem escolha
    pid = _protocolo_e_lancamento(db, interessado="Nome do Cadastro", interessado_doc=TOMADOR,
                                  pagador=" nome  do  CADASTRO. ", pagador_doc=TOMADOR)     # só caixa, espaço e pontuação
    assert _emitir_protocolo(casa, pid).status_code == 302
    depois = _cadastro(db)
    assert depois == antes                                   # nem uma coluna mudou (nem atualizado_em)


def test_dois_recibos_do_mesmo_cpf_com_nomes_diferentes_nao_trocam_o_nome_do_cadastro(casa):
    db = casa["db"]
    _cadastro_completo(db)
    for n, nome in enumerate(("Nome  do Cadastro", "NOME DO CADASTRO."), start=1):
        pid = _protocolo_e_lancamento(db, interessado=nome, interessado_doc=TOMADOR, pagador=nome,
                                      pagador_doc=TOMADOR, numero=f"2026.11.94{n}")
        assert _emitir_protocolo(casa, pid).status_code == 302
    assert _cadastro(db)["nome"] == "NOME DO CADASTRO"


def test_a_escolha_e_o_que_se_digita_no_recibo_preservam_complemento_e_email_em_branco(casa):
    db = casa["db"]
    _cadastro_completo(db, nome="INTERESSADO FICTICIO")
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR)
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_documento=TOMADOR,
                          tomador_nome="INTERESSADO FICTICIO", tomador_cep="65000000",
                          tomador_municipio=MUNICIPIO, tomador_logradouro="RUA NOVA", tomador_numero="10",
                          tomador_bairro="CENTRO")             # complemento e e-mail não vêm
    assert r.status_code == 302
    c = _cadastro(db)
    assert c["logradouro"] == "RUA NOVA"                     # o que se digitou vale
    assert c["complemento"] == "APTO 1" and c["email"] == "cadastro@exemplo.invalid"


def test_a_escolha_na_fila_nao_mexe_no_cadastro(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db)
    antes = _cadastro(db)
    rid = _recibo_de_protocolo_diferente(db)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    assert _cadastro(db) == antes


def test_a_tela_caixa_nfse_continua_podendo_apagar_complemento_e_email_de_proposito(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, nome="TOMADORA FICTICIA DE TESTE")
    rid = _recibo(db, numero=195)
    c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "TOMADORA FICTICIA DE TESTE", "cep": "65000-000",
        "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10", "bairro": "CENTRO",
        "complemento": "", "email": ""})
    cad = _cadastro(db)
    assert cad["complemento"] == "" and cad["email"] == ""


def test_deposito_previo_o_pagador_e_o_depositante_e_o_documento_herdado_nao_e_dele(casa):
    db, c = casa["db"], casa["c"]
    # recibo pago só por depósito prévio: nenhum lançamento próprio; o recibo herdou o CPF do interessado
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="X", pagador_doc=None, numero="2026.11.950")
    rid = _recibo(db, numero=196, documento=TOMADOR, pagador="DEPOSITANTE FICTICIO")
    with db.transaction() as con:
        banco(con).escrever("DELETE FROM cx_lancamentos WHERE protocolo_id = %s", (pid,))
        banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
        banco(con).escrever(
            "UPDATE cx_protocolo_atos SET recibo_id = %s, lancamento_id = NULL WHERE protocolo_id = %s",
            (rid, pid))
    with db.connect() as con:
        pessoas = NFSE.pessoas_do_recibo(con, rid)
    assert pessoas["deposito"] and pessoas["diferente"]
    assert pessoas["pagador"] == {"nome": "DEPOSITANTE FICTICIO", "documento": ""}   # o CPF herdado não é dele
    pagina = c.get(f"/caixa/nfse/recibo/{rid}").get_data(as_text=True)
    assert "foi paga por depósito prévio: o «pagador» é o depositante" in pagina


def test_protocolo_com_lancamentos_de_pagadores_diferentes_vale_o_primeiro_e_a_tela_diz(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PRIMEIRO PAGADOR", pagador_doc=OUTRO_TOMADOR, numero="2026.11.951")
    with db.transaction() as con:                            # um segundo item, pago por OUTRA pessoa
        bd = banco(con)
        lid = int(bd.escrever(
            """INSERT INTO cx_lancamentos (data, natureza, sentido, forma_pagamento, valor, pagador,
                   pagador_documento, emolumentos, ferc, fadep, femp, ferrfis, protocolo_id, numero, ano, criado_em)
               VALUES (%s, 'RECEBIMENTO', 'ENTRADA', 'PIX', '134,43', 'SEGUNDO PAGADOR', %s, '120,03', '3,60',
                       '4,80', '4,80', '1,20', %s, 903, 2026, %s) RETURNING id""",
            (date.today().isoformat(), "00000000434", pid, date.today().isoformat() + "T11:00:00"))[0]["id"])
        bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato, quantidade, valor_total,
                   emolumentos, ferc, fadep, femp, ferrfis, quitado, quitado_em, lancamento_id)
               VALUES (%s, 'Outro', '16.3', 1, '134,43', '120,03', '3,60', '4,80', '4,80', '1,20', 1, %s, %s)""",
            (pid, date.today().isoformat() + "T11:00:00", lid))
    r = _emitir_protocolo(casa, pid)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "reúne pagamentos de mais de uma pessoa" in pagina
    assert "PRIMEIRO PAGADOR" in pagina and "SEGUNDO PAGADOR" not in pagina.split("<form")[1]
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
        **_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR, "tomador_nome": "PRIMEIRO PAGADOR"})
    assert r.status_code == 302
    with db.connect() as con:
        pessoas = NFSE.pessoas_do_recibo(con, _recibos(db)[0]["id"])
    assert pessoas["varios_pagadores"]
    assert pessoas["pagador"] == {"nome": "PRIMEIRO PAGADOR", "documento": OUTRO_TOMADOR}   # nome e documento do mesmo


def test_o_alter_da_coluna_escolha_em_banco_ja_existente(casa):
    db = casa["db"]
    rid = _recibo(db, numero=197)
    with db.transaction() as con:
        bd = banco(con)
        bd.escrever("ALTER TABLE nfse_tomador_do_recibo DROP COLUMN escolha")   # tabela de antes da coluna
        bd.escrever("INSERT INTO nfse_tomador_do_recibo (recibo_id, documento, nome, atualizado_por, "
                    "atualizado_em) VALUES (%s, %s, 'LINHA ANTIGA', 'x', 'y')", (rid, TOMADOR))
        assert not bd.tem_coluna("nfse_tomador_do_recibo", "escolha")
        NFSE.init_nfse_schema(con)
        NFSE.init_nfse_schema(con)                                               # idempotente
        assert bd.tem_coluna("nfse_tomador_do_recibo", "escolha")
        linha = bd.um("SELECT * FROM nfse_tomador_do_recibo WHERE recibo_id = %s", (rid,))
    assert linha["nome"] == "LINHA ANTIGA" and linha["escolha"] is None          # a linha antiga segue valendo
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, rid, _cfg(db))["tomador"].nome == "LINHA ANTIGA"


# ------------- a tela do tomador do recibo: o CPF trocado não herda, a pessoa escolhida não vira outra

def test_recibo_com_cpf_trocado_de_a_para_b_nao_grava_o_endereco_de_a_no_cadastro_de_b(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db)                                   # cadastro de A (TOMADOR)
    lid = _lancamento_do_balcao(db, **PARCELAS)              # pagador sem CPF
    dados = {"csrf_token": _token(c), "tomador_documento": OUTRO_TOMADOR, "tomador_origem": TOMADOR,
             "tomador_nome": "PAGADORA FICTICIA DE TESTE", "tomador_cep": "65000-000",
             "tomador_municipio": MUNICIPIO, "tomador_logradouro": "RUA FICTICIA",
             "tomador_numero": "10", "tomador_bairro": "CENTRO", "tomador_complemento": "APTO 1"}
    r = c.post(f"/caixa/recibo/{lid}", data=dados)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "dados do cadastro de outra pessoa" in pagina
    assert 'name="tomador_origem" value=""' in pagina        # a tela volta com a origem limpa
    assert _recibos(db) == []
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = %s", (OUTRO_TOMADOR,)) is None
    # quem confere e salva de novo (sem origem) é aceito
    dados.pop("tomador_origem")
    assert c.post(f"/caixa/recibo/{lid}", data=dados).status_code == 302


def test_a_tela_devolve_a_origem_e_o_que_veio_do_cadastro_quando_a_recusa_e_de_outro_assunto(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db)
    with db.transaction() as con:                            # o cadastro não sabe o bairro
        banco(con).escrever("UPDATE nfse_tomadores SET bairro = '' WHERE documento = %s", (TOMADOR,))
    lid = _lancamento_do_balcao(db, **PARCELAS)
    r = c.post(f"/caixa/recibo/{lid}", data={
        "csrf_token": _token(c), "tomador_documento": TOMADOR, "tomador_origem": TOMADOR,
        "tomador_nome": "PAGADORA FICTICIA DE TESTE", "tomador_cep": "65000000",
        "tomador_municipio": MUNICIPIO, "tomador_logradouro": "RUA FICTICIA", "tomador_numero": "10",
        "tomador_bairro": ""})                               # falta o bairro
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "Falta o endereço do tomador" in pagina
    assert f'name="tomador_origem" value="{TOMADOR}"' in pagina
    assert '"logradouro": "RUA FICTICIA"' in pagina


def test_a_pessoa_escolhida_nao_vira_outra_documento_e_nome_validos_nao_mudam(casa):
    db = casa["db"]
    _endereco(db, nome="INTERESSADO FICTICIO")
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR)
    # digitou o CPF e o nome de um terceiro: valem os da pessoa escolhida
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_documento="00000000434",
                          tomador_nome="TERCEIRO FICTICIO")
    assert r.status_code == 302
    linha = _linha_do_tomador(db)
    assert (linha["escolha"], linha["documento"], linha["nome"]) == ("interessado", TOMADOR, "INTERESSADO FICTICIO")
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = '00000000434'") is None
    with db.connect() as con:
        det = banco(con).valor("SELECT details FROM audit_logs WHERE action = 'NFSE_TOMADOR_ESCOLHIDO'")
    assert "interessado" in det and "00000000434" not in det


def test_documento_invalido_da_pessoa_escolhida_pode_ser_corrigido_na_tela(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc="00000000271")
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
        **_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR, "tomador_nome": "OUTRO NOME DIGITADO"})
    assert r.status_code == 302
    assert _linha_do_tomador(db)["documento"] == OUTRO_TOMADOR
    assert _linha_do_tomador(db)["nome"] == "PAGADORA FICTICIA"      # o nome que ela já tinha não muda


def test_o_nome_do_cadastro_nunca_troca_nem_quando_o_escrevente_confirma_a_mesma_pessoa(casa):
    db = casa["db"]
    _cadastro_completo(db, nome="NOME DO CADASTRO")
    pid = _protocolo_e_lancamento(db, interessado="", interessado_doc=TOMADOR, pagador="PAGADORA FICTICIA",
                                  pagador_doc=OUTRO_TOMADOR, numero="2026.11.961")
    base = dict(tomador_escolha="interessado", tomador_documento=TOMADOR, tomador_cep="65000000",
                tomador_municipio=MUNICIPIO, tomador_logradouro="RUA FICTICIA", tomador_numero="10",
                tomador_bairro="CENTRO")
    # outro nome para um CPF que o cadastro já conhece: conflito, e o cadastro não é tocado
    r = _emitir_protocolo(casa, pid, tomador_nome="NOME EDITADO PELA PESSOA", **base)
    assert r.status_code == 200 and "O cadastro do CPF/CNPJ" in r.get_data(as_text=True)
    assert _cadastro(db)["nome"] == "NOME DO CADASTRO" and _recibos(db) == []
    # confirmando «é a mesma pessoa»: o recibo sai, o nome da nota é o confirmado e o cadastro NÃO muda
    r = _emitir_protocolo(casa, pid, tomador_nome="NOME EDITADO PELA PESSOA", tomador_mesma_pessoa="1", **base)
    assert r.status_code == 302
    assert _cadastro(db)["nome"] == "NOME DO CADASTRO"
    assert _linha_do_tomador(db)["nome"] == "NOME DO CADASTRO"          # a nota leva o nome do DONO do documento


# ------------- a tela do tomador do recibo: o CPF trocado não herda, a pessoa escolhida não vira outra

def test_recibo_com_cpf_trocado_de_a_para_b_nao_grava_o_endereco_de_a_no_cadastro_de_b(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db)                                   # cadastro de A (TOMADOR)
    lid = _lancamento_do_balcao(db, **PARCELAS)              # pagador sem CPF
    dados = {"csrf_token": _token(c), "tomador_documento": OUTRO_TOMADOR, "tomador_origem": TOMADOR,
             "tomador_nome": "PAGADORA FICTICIA DE TESTE", "tomador_cep": "65000-000",
             "tomador_municipio": MUNICIPIO, "tomador_logradouro": "RUA FICTICIA",
             "tomador_numero": "10", "tomador_bairro": "CENTRO", "tomador_complemento": "APTO 1"}
    r = c.post(f"/caixa/recibo/{lid}", data=dados)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "dados do cadastro de outra pessoa" in pagina
    assert 'name="tomador_origem" value=""' in pagina        # a tela volta com a origem limpa
    assert _recibos(db) == []
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = %s", (OUTRO_TOMADOR,)) is None
    # quem confere e salva de novo (sem origem) é aceito
    dados.pop("tomador_origem")
    assert c.post(f"/caixa/recibo/{lid}", data=dados).status_code == 302


def test_a_tela_devolve_a_origem_e_o_que_veio_do_cadastro_quando_a_recusa_e_de_outro_assunto(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db)
    with db.transaction() as con:                            # o cadastro não sabe o bairro
        banco(con).escrever("UPDATE nfse_tomadores SET bairro = '' WHERE documento = %s", (TOMADOR,))
    lid = _lancamento_do_balcao(db, **PARCELAS)
    r = c.post(f"/caixa/recibo/{lid}", data={
        "csrf_token": _token(c), "tomador_documento": TOMADOR, "tomador_origem": TOMADOR,
        "tomador_nome": "PAGADORA FICTICIA DE TESTE", "tomador_cep": "65000000",
        "tomador_municipio": MUNICIPIO, "tomador_logradouro": "RUA FICTICIA", "tomador_numero": "10",
        "tomador_bairro": ""})                               # falta o bairro
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "Falta o endereço do tomador" in pagina
    assert f'name="tomador_origem" value="{TOMADOR}"' in pagina
    assert '"logradouro": "RUA FICTICIA"' in pagina


def test_a_pessoa_escolhida_nao_vira_outra_documento_e_nome_validos_nao_mudam(casa):
    db = casa["db"]
    _endereco(db, nome="INTERESSADO FICTICIO")
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR)
    # digitou o CPF e o nome de um terceiro: valem os da pessoa escolhida
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_documento="00000000434",
                          tomador_nome="TERCEIRO FICTICIO")
    assert r.status_code == 302
    linha = _linha_do_tomador(db)
    assert (linha["escolha"], linha["documento"], linha["nome"]) == ("interessado", TOMADOR, "INTERESSADO FICTICIO")
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = '00000000434'") is None
    with db.connect() as con:
        det = banco(con).valor("SELECT details FROM audit_logs WHERE action = 'NFSE_TOMADOR_ESCOLHIDO'")
    assert "interessado" in det and "00000000434" not in det


def test_documento_invalido_da_pessoa_escolhida_pode_ser_corrigido_na_tela(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc="00000000271")
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
        **_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR, "tomador_nome": "OUTRO NOME DIGITADO"})
    assert r.status_code == 302
    assert _linha_do_tomador(db)["documento"] == OUTRO_TOMADOR
    assert _linha_do_tomador(db)["nome"] == "PAGADORA FICTICIA"      # o nome que ela já tinha não muda


# ------------- A INVARIANTE (F003, verificação de 29/11): o par (documento, nome) é de uma pessoa só
#
# Cadeia: protocolo -> recibo -> fila -> XML (Sefin FALSA). Nenhum teste chama o provedor de verdade.

def _protocolo_simples(db, interessado, documento, numero="2026.11.970") -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado, interessado_documento,
                   situacao, criado_em) VALUES (%s, %s, 'NOTAS', %s, %s, 'PAGO', %s) RETURNING id""",
            (numero, date.today().isoformat(), interessado, documento,
             date.today().isoformat() + "T09:00:00"))[0]["id"])


def _recibo_de_nome_de_um_e_cpf_de_outro(db, numero=200) -> int:
    """O recibo antigo (D4a): BRUNO paga, o recibo herdou o CPF da ANA, interessada do protocolo."""
    pid = _protocolo_simples(db, "ANA TESTE", TOMADOR, numero=f"2026.11.{numero}")
    rid = _recibo(db, numero=numero, documento=TOMADOR, pagador="BRUNO TESTE")
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
    return rid


def _sem_chamadas(casa):
    assert casa["sefin"].chamadas == []


def test_conflito_do_tomador_as_regras_e_a_normalizacao_do_nome(casa):
    db = casa["db"]
    pessoas = {"interessado": {"nome": "ANA TESTE", "documento": TOMADOR},
               "pagador": {"nome": "BRUNO TESTE", "documento": OUTRO_TOMADOR}}
    F = lambda doc, nome, **kw: NFSE.conflito_do_tomador(con, doc, nome, pessoas=pessoas, **kw)
    with db.connect() as con:
        assert F(TOMADOR, "ana  TESTE.") == ""                 # só caixa, espaço e pontuação
        assert F(TOMADOR, "Ánã Têste") == ""                   # só acento
        assert "é de «ANA TESTE»" in F(TOMADOR, "BRUNO TESTE")      # R1: o documento é do outro
        assert "é de «ANA TESTE»" in F(TOMADOR, "ANA TESTE JUNIOR")
        assert F(TOMADOR, "ANA TESTE JUNIOR", confirmada=True) == ""    # confirmada: vale
        assert "tem outro CPF/CNPJ" in F(OUTRO_TOMADOR, "ANA TESTE")  # R2: o nome é do outro
        assert "tem outro CPF/CNPJ" in F(OUTRO_TOMADOR, "ANA TESTE", confirmada=True)   # R2 não se confirma
        assert F("00000000434", "CARLA") == ""                 # pessoa nova: nada a conferir
        assert F("", "") == "" and F(TOMADOR, "") == ""        # faltar é outra pendência
        assert F(TOMADOR, "ANA TESTE", escolha="interessado") == ""     # a própria pessoa não se compara a si
    _cadastro_completo(db, TOMADOR, nome="ANA DO CADASTRO")
    with db.connect() as con:
        assert "O cadastro do CPF/CNPJ" in NFSE.conflito_do_tomador(con, TOMADOR, "ANA TESTE", pessoas={})
        assert NFSE.conflito_do_tomador(con, TOMADOR, "ana do cadastro", pessoas={}) == ""
        assert NFSE.conflito_do_tomador(con, "00000000434", "QUALQUER", pessoas={}) == ""   # cadastro vazio


def test_taxa_de_conflito_por_grafia_com_nomes_ficticios_comuns(casa):
    """Variações COMUNS de escrita do mesmo nome não podem virar enxurrada de conflitos."""
    mesmos = [("JOSÉ DA SILVA", "Jose da Silva"), ("MARIA  APARECIDA", "maria aparecida"),
              ("João D'Ávila", "JOAO DAVILA"), ("ANA PAULA S. LIMA", "Ana Paula S Lima"),
              ("FRANCISCO DAS CHAGAS", "francisco  das chagas."), ("LUÍS", "LUIS"),
              ("M. J. SOUZA", "m j souza"), ("CONCEIÇÃO", "CONCEICAO"), ("PEDRO-HENRIQUE", "Pedro Henrique"),
              ("RAIMUNDO NONATO", "Raimundo Nonato "), ("EMPRESA X LTDA", "Empresa X Ltda."),
              ("AÇAÍ & CIA", "ACAI CIA")]
    iguais = sum(1 for a, b in mesmos if NFSE._nome_normal(a) == NFSE._nome_normal(b))
    assert iguais == len(mesmos)                              # 12 de 12: nenhuma grafia comum vira conflito
    diferentes = [("JOSE DA SILVA", "JOSE SILVA"), ("ANA LIMA", "ANA P LIMA"), ("MARIA", "MARIA JOSE")]
    assert all(NFSE._nome_normal(a) != NFSE._nome_normal(b) for a, b in diferentes)    # nome de fato diferente


def test_recibo_antigo_com_nome_de_um_e_cpf_do_outro_fica_pendente_e_nao_emite_nem_pela_ficha(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db)
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
        grupos = NFSE.fila(con, _cfg(db))
    assert "ANA TESTE" in item["conflito"] and any("Conflito no tomador" in p for p in item["pendencias"])
    assert rid in [i["recibo"]["id"] for i in grupos["pendentes"]]
    assert "Conflito no tomador" in c.get("/caixa/nfse").get_data(as_text=True)
    _emitir(casa, rid)                                         # a ficha: «Emitir NFS-e» (HTTP)
    with db.connect() as con:
        assert NFSE.notas_do_recibo(con, rid) == []
    _sem_chamadas(casa)


def test_o_lote_pula_o_recibo_em_conflito_e_diz_quantos(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)
    pronto = _recibo(db, numero=201)
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db, numero=202)
    html = c.post("/caixa/nfse/lote", data={"csrf_token": _token(c), "data": "2026-10-19"},
                  follow_redirects=True).get_data(as_text=True)
    assert "1 emitida(s)" in html and "1 pulada(s) por conflito no tomador" in html
    with db.connect() as con:
        assert NFSE.notas_do_recibo(con, rid) == []
        assert len(NFSE.notas_do_recibo(con, pronto)) == 1


def test_o_reenvio_de_dps_guardada_com_conflito_nao_sai(casa, pfx):
    db = casa["db"]
    _endereco(db)
    pid = _protocolo_simples(db, "TOMADORA FICTICIA DE TESTE", TOMADOR, numero="2026.11.203")
    rid = _recibo(db, numero=203)                              # pagador e interessado: a mesma pessoa
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
    cfg, cert = _cfg(db), DPS.abrir_pfx(pfx, SENHA_DO_A1)
    with db.transaction() as con:
        nota = NFSE.preparar(con, rid, cfg=cfg, certificado=cert, usuario="teste")
    with db.transaction() as con:                              # a DPS guardada passou a ter o nome de outro
        banco(con).escrever("UPDATE nfse_notas SET tomador_nome = 'BRUNO TESTE' WHERE id = %s", (nota["id"],))
    final = NFSE.enviar(db, nota["id"], NFSE.provedor_da_casa(cfg, cert), usuario="teste")
    assert final["situacao"] == NFSE.REJEITADA and "conflito no tomador" in final["mensagem"]
    assert casa["sefin"].posts_de_dps() == 0


def test_confirmar_a_mesma_pessoa_na_ficha_libera_so_aquele_recibo_e_nao_troca_o_cadastro(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db)
    dados = {"csrf_token": _token(c), "documento": TOMADOR, "nome": "BRUNO TESTE", "origem": TOMADOR,
             "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
             "bairro": "CENTRO"}
    r = c.post(f"/caixa/nfse/recibo/{rid}", data=dados, follow_redirects=True)     # sem confirmar
    assert "Conflito" in r.get_data(as_text=True) or "é de" in r.get_data(as_text=True)
    assert _cadastro(db)["nome"] == "ANA TESTE"
    c.post(f"/caixa/nfse/recibo/{rid}", data={**dados, "mesma_pessoa": "1"})
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
    assert item["conflito"] == "" and item["tomador"].nome == "ANA TESTE"     # o nome do dono do documento
    assert _cadastro(db)["nome"] == "ANA TESTE"                # confirmar não troca o nome do cadastro
    # a confirmação é deste documento e deste nome: outro nome, outro conflito
    with db.transaction() as con:
        banco(con).escrever("UPDATE nfse_tomador_do_recibo SET nome = 'OUTRO NOME' WHERE recibo_id = %s", (rid,))
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, rid, _cfg(db))["conflito"] != ""


def test_a_ficha_nao_grava_o_cpf_de_b_com_o_nome_e_o_endereco_da_ana(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    _cadastro_completo(db, OUTRO_TOMADOR, nome="BRUNO TESTE")
    antes = _cadastro(db, OUTRO_TOMADOR)
    rid = _recibo_de_protocolo_diferente(db, numero=204)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": OUTRO_TOMADOR, "nome": "INTERESSADO FICTICIO", "origem": TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA DA ANA", "numero": "1", "bairro": "X"},
        follow_redirects=True)
    assert _cadastro(db, OUTRO_TOMADOR) == antes                # o cadastro do B não foi tocado
    assert _linha_do_tomador(db)["documento"] != OUTRO_TOMADOR


def test_a_ficha_nao_leva_o_endereco_de_a_para_um_cpf_novo_sem_cadastro(casa):
    """Só a rede de `herdados_de_outro_cadastro` pega: o CPF novo não tem cadastro nem dono conhecido."""
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="INTERESSADO FICTICIO")
    rid = _recibo_de_protocolo_diferente(db, numero=205)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": "00000000434", "nome": "INTERESSADO FICTICIO", "origem": TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
        "bairro": "CENTRO", "complemento": "APTO 1", "email": "cadastro@exemplo.invalid"}, follow_redirects=True)
    assert "dados do cadastro de outro CPF/CNPJ" in r.get_data(as_text=True)
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = '00000000434'") is None


# ------------- achados do Atualizador sobre a barreira (9ab27056): cada um com teste que falha sem o conserto

def test_pagador_novo_da_mesma_cidade_do_interessado_nao_e_barrado_por_cep_e_municipio_iguais(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)                                              # o interessado (TOMADOR): CEP 65000000, município MUNICIPIO
    rid = _recibo_de_protocolo_diferente(db, numero=210)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "pagador"})
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": OUTRO_TOMADOR, "nome": "PAGADORA FICTICIA", "origem": OUTRO_TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA DIFERENTE", "numero": "7", "bairro": "OUTRO"},
        follow_redirects=True)
    assert "Dados do tomador gravados" in r.get_data(as_text=True)
    assert _cadastro(db, OUTRO_TOMADOR)["logradouro"] == "RUA DIFERENTE"


def test_mesmo_endereco_de_outra_pessoa_so_passa_com_a_saida_explicita(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)
    rid = _recibo_de_protocolo_diferente(db, numero=211)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "pagador"})
    dados = {"csrf_token": _token(c), "documento": OUTRO_TOMADOR, "nome": "PAGADORA FICTICIA", "origem": TOMADOR,
             "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
             "bairro": "CENTRO"}                               # o mesmo endereço do cadastro de A (cônjuge, p. ex.)
    r = c.post(f"/caixa/nfse/recibo/{rid}", data=dados, follow_redirects=True)
    assert "dados do cadastro de outro CPF/CNPJ" in r.get_data(as_text=True)
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={**dados, "origem_confere": "1"}, follow_redirects=True)
    assert "Dados do tomador gravados" in r.get_data(as_text=True)


def _nota_enviando_com_tentativa(casa, pfx, numero, *, sefin_ja_aceitou: bool, tentativas: int = 1):
    db = casa["db"]
    _endereco(db)
    pid = _protocolo_simples(db, "TOMADORA FICTICIA DE TESTE", TOMADOR, numero=f"2026.11.{numero}")
    rid = _recibo(db, numero=numero)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
    cfg, cert = _cfg(db), DPS.abrir_pfx(pfx, SENHA_DO_A1)
    with db.transaction() as con:
        nota = NFSE.preparar(con, rid, cfg=cfg, certificado=cert, usuario="teste")
    provedor = NFSE.provedor_da_casa(cfg, cert)
    if sefin_ja_aceitou:
        provedor.emitir(nota["xml_dps"].encode("utf-8"))      # a Sefin aceitou e a resposta se perdeu
    with db.transaction() as con:                              # queda no meio: já saiu uma vez; o tomador está em conflito
        banco(con).escrever("UPDATE nfse_notas SET tentativas = %s, tomador_nome = 'BRUNO TESTE' WHERE id = %s",
                            (tentativas, nota["id"]))
        banco(con).escrever("UPDATE cx_protocolos SET interessado = 'TOMADORA FICTICIA DE TESTE', "
                            "interessado_documento = %s WHERE id = %s", (TOMADOR, pid))
        banco(con).escrever("UPDATE cx_recibos SET pagador = 'BRUNO TESTE' WHERE id = %s", (rid,))
    return rid, nota, cfg, cert, provedor


def test_nota_que_a_sefin_ja_aceitou_e_recuperada_pela_chave_mesmo_com_conflito_no_tomador(casa, pfx):
    rid, nota, cfg, cert, provedor = _nota_enviando_com_tentativa(casa, pfx, 220, sefin_ja_aceitou=True)
    final = NFSE.enviar(casa["db"], nota["id"], provedor, usuario="teste")
    assert final["situacao"] == NFSE.EMITIDA and final["chave"]          # consulta primeiro; a nota existe lá
    assert casa["sefin"].posts_de_dps() == 1


def test_conflito_barra_so_o_envio_novo_e_deixa_a_nota_corrigivel_sem_perder_o_numero(casa, pfx):
    db = casa["db"]
    rid, nota, cfg, cert, provedor = _nota_enviando_com_tentativa(casa, pfx, 221, sefin_ja_aceitou=False)
    final = NFSE.enviar(db, nota["id"], provedor, usuario="teste")
    assert final["situacao"] == NFSE.REJEITADA and "conflito" in final["mensagem"].lower() or \
        "Conflito" in final["mensagem"] or "é de" in final["mensagem"]
    assert casa["sefin"].posts_de_dps() == 0                              # nada saiu
    with db.transaction() as con:                                         # o escrevente corrige o tomador
        NFSE.escolher_tomador(con, rid, "interessado", por="teste", agora="2026-11-29T10:00:00", cfg=cfg)
        refeita = NFSE.preparar(con, rid, cfg=cfg, certificado=cert, usuario="teste")
    assert refeita["numero_dps"] == nota["numero_dps"]                    # o mesmo número de DPS, sem nota em dobro


def test_homonimos_com_documentos_diferentes_se_confirmam_como_pessoas_diferentes(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="MARIA SOUZA", interessado_doc=TOMADOR,
                                  pagador="Maria  Souza", pagador_doc=OUTRO_TOMADOR, numero="2026.11.980")
    base = dict(tomador_escolha="pagador", **{**_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR,
                                              "tomador_nome": "Maria Souza"})
    r = _emitir_protocolo(casa, pid, **base)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and 'name="tomador_pessoas_diferentes"' in pagina
    r = _emitir_protocolo(casa, pid, tomador_pessoas_diferentes="1", **base)
    assert r.status_code == 302
    with db.connect() as con:
        linha = banco(con).um("SELECT * FROM nfse_tomador_do_recibo")
        det = banco(con).valor("SELECT details FROM audit_logs WHERE action = 'NFSE_TOMADOR_CONFIRMACAO'")
        item = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))
    assert linha["homonimo"] and item["conflito"] == ""
    assert "pessoas_diferentes" in det and OUTRO_TOMADOR not in det and "Souza" not in det
    # vale só para estes documentos e este nome
    with db.transaction() as con:
        banco(con).escrever("UPDATE nfse_tomador_do_recibo SET documento = '00000000434' WHERE recibo_id = %s",
                            (linha["recibo_id"],))
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, linha["recibo_id"], _cfg(db))["conflito"] != ""


def test_confirmada_a_mesma_pessoa_a_nota_leva_o_nome_do_dono_do_documento_ate_o_xml(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db, numero=230)           # BRUNO TESTE com o CPF da ANA
    c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "BRUNO TESTE", "origem": TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
        "bairro": "CENTRO", "mesma_pessoa": "1"})
    _emitir(casa, rid)
    nota = _nota_do_recibo(db, rid)
    assert "<xNome>ANA TESTE</xNome>" in nota["xml_dps"] and "BRUNO" not in nota["xml_dps"]
    assert nota["tomador_nome"] == "ANA TESTE"


def test_a_fila_le_o_banco_em_lote_e_nao_uma_vez_por_recibo(casa):
    """MEDIDO (1000 recibos fictícios): 5009 consultas e 0,67 s por recibo-a-recibo; 13 consultas e 0,06 s em lote."""
    import bd_nativo
    db = casa["db"]
    contagens = {}
    for n in (5, 40):
        with db.transaction() as con:
            bd = banco(con)
            bd.escrever("DELETE FROM nfse_tomador_do_recibo")
            bd.escrever("UPDATE cx_lancamentos SET recibo_id = NULL")
            bd.escrever("DELETE FROM cx_recibos")
        for i in range(n):
            rid = _recibo(db, numero=3000 + i, documento=OUTRO_TOMADOR, pagador=f"PAGADOR {i}")
            pid = _protocolo_simples(db, f"INTERESSADO {n}-{i}", TOMADOR, numero=f"2026.12.{n}{i:03d}")
            with db.transaction() as con:
                banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
        vistas = {"n": 0}
        originais = {nome: getattr(bd_nativo.Banco, nome) for nome in ("ler", "um", "valor")}

        def contar(nome):
            def f(self, *a, **k):
                vistas["n"] += 1
                return originais[nome](self, *a, **k)
            return f
        for nome in originais:
            setattr(bd_nativo.Banco, nome, contar(nome))
        try:
            with db.connect() as con:
                NFSE.fila(con, _cfg(db), limite=1000)
        finally:
            for nome, f in originais.items():
                setattr(bd_nativo.Banco, nome, f)
        contagens[n] = vistas["n"]
    assert contagens[40] == contagens[5] and contagens[5] < 30, contagens


def test_cep_e_municipio_iguais_ao_da_origem_sozinhos_nao_provam_heranca(casa):
    db, c = casa["db"], casa["c"]
    _endereco(db)
    rid = _recibo_de_protocolo_diferente(db, numero=212)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "pagador"})
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={       # a origem É o interessado (A), mas só CEP e município coincidem
        "csrf_token": _token(c), "documento": OUTRO_TOMADOR, "nome": "PAGADORA FICTICIA", "origem": TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA DIFERENTE", "numero": "7",
        "bairro": "OUTRO"}, follow_redirects=True)
    assert "Dados do tomador gravados" in r.get_data(as_text=True)


def test_avaliar_mostra_o_nome_do_dono_do_documento_quando_a_confirmacao_vale(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db, numero=231)
    with db.transaction() as con:        # a linha guarda o nome do pagador, com a confirmação desse par
        banco(con).escrever(
            """INSERT INTO nfse_tomador_do_recibo (recibo_id, documento, nome, confirmada, atualizado_por, atualizado_em)
               VALUES (%s, %s, 'BRUNO TESTE', %s, 'x', 'y')""", (rid, TOMADOR, NFSE._par_confirmado(TOMADOR, "BRUNO TESTE")))
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
    assert item["conflito"] == "" and item["tomador"].nome == "ANA TESTE"


# ------------- o atendimento COMUM não pergunta nada nem escreve no cadastro (regra do Atualizador)

def _comum(casa, numero, *, pagador, pagador_doc):
    """Protocolo da ANA (CPF A, cadastro completo) com o lançamento na forma pedida; emite o recibo do atendimento."""
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador=pagador, pagador_doc=pagador_doc, numero=f"2026.11.{numero}")
    return _emitir_protocolo(casa, pid)


@pytest.mark.parametrize("pagador, pagador_doc", [
    (None, None),                        # lançamento sem pagador (o mais comum)
    ("ANA TESTE", None),                 # pagador igual, sem CPF
    ("ana  Teste.", TOMADOR),            # pagador igual, com o mesmo CPF
    ("", TOMADOR)])                      # sem nome, com o mesmo CPF
def test_recibo_comum_zero_perguntas_e_zero_escritas_no_cadastro(casa, pagador, pagador_doc):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    antes = _cadastro(db)
    r = _comum(casa, 940, pagador=pagador, pagador_doc=pagador_doc)
    assert r.status_code == 302                                  # saiu, sem tela de pergunta
    assert _cadastro(db) == antes                                # nem uma coluna (nem a data) mudou
    with db.connect() as con:
        assert banco(con).valor("SELECT count(*) FROM nfse_tomador_do_recibo WHERE escolha IS NOT NULL") == 0
        item = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))
    assert item["conflito"] == "" and item["tomador"].documento == TOMADOR
    assert NFSE._nome_normal(item["tomador"].nome) == "ana teste"


def test_recibo_so_de_fundos_e_gratuito_nao_perguntam_nem_escrevem(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    antes = _cadastro(db)
    assert _recibo_do_lancamento(casa, _lancamento_do_balcao(db, ferc="3,60", valor="3,60")).status_code == 302
    assert _recibo_do_lancamento(casa, _lancamento_do_balcao(db, forma="GRATUITO", valor="10,00")).status_code == 302
    assert _cadastro(db) == antes


def test_a_pessoa_inteira_do_recibo_comum_e_a_que_tem_o_documento(casa):
    db = casa["db"]
    # o interessado SEM documento e o pagador (mesmo nome) COM documento: a nota leva o nome e o CPF do pagador
    pid = _protocolo_e_lancamento(db, interessado="BRUNO TESTE", interessado_doc=None,
                                  pagador="Bruno  Teste", pagador_doc=OUTRO_TOMADOR, numero="2026.11.941")
    _cadastro_completo(db, OUTRO_TOMADOR, nome="BRUNO TESTE")
    r = _emitir_protocolo(casa, pid)
    assert r.status_code == 302
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))["tomador"]
    assert t.documento == OUTRO_TOMADOR and NFSE._nome_normal(t.nome) == "bruno teste"


def test_estimativa_de_recibos_que_perguntam_com_dados_ficticios_na_proporcao_do_balcao(casa):
    """Mil recibos fictícios: 76% sem CPF no lançamento (a maioria de novembro), 24% com. Só os de pessoa
    de fato diferente (e o mesmo CPF com nome diferente) perguntam; o comum, nunca."""
    db = casa["db"]
    formas = ([("sem_pagador", None, None)] * 530 + [("igual_sem_cpf", "IGUAL", None)] * 230 +
              [("igual_com_cpf", "IGUAL", TOMADOR)] * 190 +                      # 24% com CPF: 19% iguais
              [("outra_pessoa", "OUTRA PESSOA", OUTRO_TOMADOR)] * 30 +            # pessoa diferente (pergunta)
              [("mesmo_cpf_outro_nome", "OUTRO NOME", TOMADOR)] * 10 +            # dúvida (pergunta)
              [("so_cpf", "", OUTRO_TOMADOR)] * 10)                               # lançamento só com CPF (pergunta)
    assert len(formas) == 1000
    contagem = {}
    with db.transaction() as con:
        bd = banco(con)
        for i, (nome_da_forma, pagador, doc) in enumerate(formas):
            pid = int(bd.escrever(
                """INSERT INTO cx_protocolos (numero, data_abertura, atribuicao, interessado, interessado_documento,
                       situacao, criado_em) VALUES (%s, '2026-11-20', 'NOTAS', 'IGUAL', %s, 'PAGO', '2026-11-20T09:00:00')
                   RETURNING id""", (f"2026.11.{6000 + i}", TOMADOR if nome_da_forma != "igual_sem_cpf" else TOMADOR))[0]["id"])
            rid = int(bd.escrever(
                """INSERT INTO cx_recibos (numero, ano, data_emissao, protocolo_id, pagador, pagador_documento,
                       valor_total, discriminacao, corpo, criado_em)
                   VALUES (%s, 2026, '2026-11-20', %s, %s, %s, '134,43', '{}', '{}', '2026-11-20T10:00:00') RETURNING id""",
                (4000 + i, pid, pagador or "IGUAL", doc or TOMADOR))[0]["id"])      # o recibo herda o CPF do interessado
            bd.escrever(
                """INSERT INTO cx_lancamentos (data, natureza, sentido, valor, emolumentos, recibo_id, protocolo_id,
                       pagador, pagador_documento, numero, ano, criado_em) VALUES ('2026-11-20', 'RECEBIMENTO', 'ENTRADA',
                       '134,43', '120,03', %s, %s, %s, %s, %s, 2026, '2026-11-20T10:00:00')""",
                (rid, pid, pagador, doc, 8000 + i))
    with db.connect() as con:
        recs = [dict(r) for r in banco(con).ler("SELECT * FROM cx_recibos ORDER BY id")]
        por = NFSE._pessoas_dos_recibos(banco(con), recs)
    for (nome_da_forma, _, _), r in zip(formas, recs):
        contagem.setdefault(nome_da_forma, [0, 0])[0] += 1
        contagem[nome_da_forma][1] += 1 if por[int(r["id"])]["diferente"] else 0
    perguntam = sum(v[1] for v in contagem.values())
    print("ESTIMATIVA", contagem, "perguntam", perguntam, "de 1000")
    assert contagem["sem_pagador"][1] == contagem["igual_sem_cpf"][1] == contagem["igual_com_cpf"][1] == 0
    assert perguntam == 50                                    # 5% (só os realmente duvidosos)


# ------------- D1, D2, D6, D7, D8, D9 e o protocolo (verificação independente de 29/11)

def _lancamento_extra(db, pid, pagador, doc, numero):
    with db.transaction() as con:
        bd = banco(con)
        lid = int(bd.escrever(
            """INSERT INTO cx_lancamentos (data, natureza, sentido, forma_pagamento, valor, pagador,
                   pagador_documento, emolumentos, ferc, fadep, femp, ferrfis, protocolo_id, numero, ano, criado_em)
               VALUES (%s, 'RECEBIMENTO', 'ENTRADA', 'PIX', '134,43', %s, %s, '120,03', '3,60', '4,80', '4,80',
                       '1,20', %s, %s, 2026, %s) RETURNING id""",
            (date.today().isoformat(), pagador, doc, pid, numero, date.today().isoformat() + "T11:00:00"))[0]["id"])
        bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato, quantidade, valor_total,
                   emolumentos, ferc, fadep, femp, ferrfis, quitado, quitado_em, lancamento_id)
               VALUES (%s, 'Outro', '16.3', 1, '134,43', '120,03', '3,60', '4,80', '4,80', '1,20', 1, %s, %s)""",
            (pid, date.today().isoformat() + "T11:00:00", lid))


def test_d1_o_cpf_da_outra_pessoa_digitado_para_quem_nao_tem_cpf_e_recusado_sem_tocar_no_cadastro(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    antes = _cadastro(db)
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="BRUNO TESTE", pagador_doc=None, numero="2026.11.950")
    for campo in ("tomador_documento", "pagador_documento_informado"):          # o campo novo e o antigo
        r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
            campo: TOMADOR, "tomador_nome": "BRUNO TESTE", "tomador_cep": "65000000",
            "tomador_municipio": MUNICIPIO, "tomador_logradouro": "RUA DO BRUNO", "tomador_numero": "1",
            "tomador_bairro": "X"})
        assert r.status_code == 200 and "é de «ANA TESTE»" in r.get_data(as_text=True), campo
    assert _recibos(db) == [] and _cadastro(db) == antes


def test_d2_lancamento_so_com_cpf_vira_pagador_de_nome_desconhecido_e_pergunta(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="", pagador_doc=OUTRO_TOMADOR, numero="2026.11.951")
    r = _emitir_protocolo(casa, pid)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "Escolha quem é o tomador" in pagina and "nome não informado" in pagina
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado")           # a ANA: pessoa inteira
    assert r.status_code == 302
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))["tomador"]
    assert (t.nome, t.documento) == ("ANA TESTE", TOMADOR) and "BRUNO" not in t.nome


def test_d6_varios_pagadores_cada_um_e_oferecido_e_a_escolha_de_um_deles_vale(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="ANA TESTE", pagador_doc=TOMADOR, numero="2026.11.952")
    _lancamento_extra(db, pid, "BRUNO TESTE", OUTRO_TOMADOR, 951)
    _lancamento_extra(db, pid, "CARLA TESTE", "00000000434", 952)
    r = _emitir_protocolo(casa, pid)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200
    for valor in ("interessado", "pagador2", "pagador3"):
        assert f'name="tomador_escolha" value="{valor}"' in pagina
    assert "CARLA TESTE" in pagina and "BRUNO TESTE" in pagina
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador3", **{
        **_DADOS_DA_NOTA, "tomador_documento": "00000000434", "tomador_nome": "CARLA TESTE"})
    assert r.status_code == 302
    (rec,) = _recibos(db)
    assert rec["pagador_documento"] == TOMADOR            # o recibo (impresso) segue com o pagador do primeiro item
    with db.connect() as con:
        t = NFSE.avaliar_recibo(con, rec["id"], _cfg(db))["tomador"]
    assert (t.nome, t.documento) == ("CARLA TESTE", "00000000434")
    assert _linha_do_tomador(db)["escolha"] == "pagador3"


def test_d7_o_cpf_do_depositante_e_o_digitado_no_recibo_nao_se_perdem(casa):
    db, c = casa["db"], casa["c"]
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="PAGADOR DIGITADO", pagador_doc=None, numero="2026.11.953")
    _endereco(db, OUTRO_TOMADOR, nome="PAGADOR DIGITADO")
    # (b) o CPF do pagador, digitado no recibo, sobrevive à troca na fila (interessado e volta)
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", **{
        **_DADOS_DA_NOTA, "tomador_documento": OUTRO_TOMADOR, "tomador_nome": "PAGADOR DIGITADO"})
    assert r.status_code == 302
    rid = _recibos(db)[0]["id"]
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "pagador"})
    with db.connect() as con:
        assert NFSE.pessoas_do_recibo(con, rid)["pagador"]["documento"] == OUTRO_TOMADOR
    # (a) item pago por depósito do BRUNO (CPF B): o pagador do recibo vem do depósito, com o CPF dele
    pid2 = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR, pagador="X",
                                   pagador_doc=None, numero="2026.11.954")
    rid2 = _recibo(db, numero=240, documento=None, pagador="BRUNO DEPOSITANTE")
    with db.transaction() as con:
        bd = banco(con)
        bd.escrever("DELETE FROM cx_lancamentos WHERE protocolo_id = %s", (pid2,))
        bd.escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid2, rid2))
        ato = int(bd.escrever(
            """INSERT INTO cx_protocolo_atos (protocolo_id, descricao, codigo_ato, quantidade, valor_total,
                   quitado, quitado_em, recibo_id) VALUES (%s, 'Item', '16.3', 1, '10,00', 1, %s, %s) RETURNING id""",
            (pid2, date.today().isoformat(), rid2))[0]["id"])
        dep = int(bd.escrever(
            """INSERT INTO cx_depositos (numero, data, depositante, depositante_documento, valor, saldo, criado_em)
               VALUES (1, %s, 'BRUNO DEPOSITANTE', %s, '10,00', '0,00', %s) RETURNING id""",
            (date.today().isoformat(), OUTRO_TOMADOR, date.today().isoformat() + "T08:00:00"))[0]["id"])
        bd.escrever("INSERT INTO cx_deposito_usos (deposito_id, item_id, valor_centavos, saldo_depois_centavos, "
                    "criado_em) VALUES (%s, %s, 1000, 0, %s)", (dep, ato, date.today().isoformat() + "T08:30:00"))
    with db.connect() as con:
        pessoas = NFSE.pessoas_do_recibo(con, rid2)
    assert pessoas["pagador"] == {"nome": "BRUNO DEPOSITANTE", "documento": OUTRO_TOMADOR}
    assert pessoas["deposito"] and "pagador" in pessoas["candidatos"]


def test_d8_municipio_invalido_e_barrado_pelo_digito_e_o_inexistente_pela_tabela_quando_ela_existe(casa):
    db = casa["db"]
    assert NFSE.municipio_ibge_valido("2111300") and NFSE.municipio_ibge_valido("2105302")
    assert not NFSE.municipio_ibge_valido("9999999") and not NFSE.municipio_ibge_valido("2100000")
    dados = {**ENDERECO_DO_FORM, "tomador_municipio": "9999999"}
    resposta, n = _abrir_protocolo(casa, interessado_documento=TOMADOR, **dados)    # sem tabela: o dígito já barra
    assert n == 0 and "não é um código IBGE válido" in casa["ultima"]
    _municipios(db)
    # código que FECHA o dígito mas não está na tabela: barrado pela tabela
    resposta, n = _abrir_protocolo(casa, interessado_documento=OUTRO_TOMADOR, **{**dados, "tomador_municipio": "2100105"})
    assert n == 0 and "não existe na tabela do IBGE" in casa["ultima"]
    assert _abrir_protocolo(casa, interessado_documento=OUTRO_TOMADOR, **{**dados, "tomador_municipio": "2111300"})[1] == 1
    # a ficha da fila também recusa, e a fila mostra o que já está gravado errado
    c = casa["c"]
    rid = _recibo(db, numero=241)
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "TOMADORA FICTICIA DE TESTE", "origem": TOMADOR,
        "cep": "65000-000", "municipio": "9999999", "logradouro": "RUA", "numero": "1", "bairro": "B"},
        follow_redirects=True)
    assert "não é um código IBGE válido" in r.get_data(as_text=True)
    with db.transaction() as con:
        banco(con).escrever("INSERT INTO nfse_tomadores (documento, nome, cep, municipio, logradouro, numero, bairro) "
                            "VALUES (%s, 'TOMADORA FICTICIA DE TESTE', '65000000', '9999999', 'R', '1', 'B') "
                            "ON CONFLICT (documento) DO UPDATE SET municipio = '9999999'", (TOMADOR,))
    with db.connect() as con:
        assert any("não é um código IBGE válido" in p for p in NFSE.avaliar_recibo(con, rid, _cfg(db))["pendencias"])


def test_d9_o_cpf_de_terceiro_nao_muda_o_documento_do_recibo(casa):
    db = casa["db"]
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="BRUNO TESTE", pagador_doc=OUTRO_TOMADOR, numero="2026.11.955")
    _cadastro_completo(db, OUTRO_TOMADOR, nome="BRUNO TESTE")
    r = _emitir_protocolo(casa, pid, tomador_escolha="pagador", tomador_documento="00000000434")   # POST direto
    assert r.status_code == 302
    (rec,) = _recibos(db)
    assert rec["pagador_documento"] == OUTRO_TOMADOR                         # documento firme: nada muda no recibo
    assert "00000000434" not in (rec["corpo"] or "")


def test_protocolo_nao_grava_nome_de_um_com_o_cpf_de_outro_no_cadastro(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    antes = _cadastro(db)
    resposta, n = _abrir_protocolo(casa, interessado="BRUNO TESTE", interessado_documento=TOMADOR, **ENDERECO_DO_FORM)
    assert n == 0 and "O cadastro do CPF/CNPJ" in casa["ultima"] and _cadastro(db) == antes
    resposta, n = _abrir_protocolo(casa, interessado="BRUNO TESTE", interessado_documento=TOMADOR,
                                   nfse_mesma_pessoa="1", **ENDERECO_DO_FORM)
    assert n == 1 and _cadastro(db)["nome"] == "ANA TESTE"       # confirmado, e o cadastro não muda o nome


def test_d3_mesmo_cpf_com_nomes_diferentes_pergunta_uma_vez_so_com_a_confirmacao_na_mesma_tela(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="OUTRA PESSOA COM O MESMO CPF", pagador_doc=TOMADOR, numero="2026.11.956")
    r = _emitir_protocolo(casa, pid)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "mesmo CPF/CNPJ com nomes diferentes" in pagina
    assert 'name="tomador_mesma_pessoa"' in pagina                 # a confirmação vem na MESMA tela da pergunta
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_mesma_pessoa="1")
    assert r.status_code == 302                                    # uma pergunta só, e o recibo sai
    with db.connect() as con:
        det = banco(con).valor("SELECT details FROM audit_logs WHERE action = 'NFSE_TOMADOR_CONFIRMACAO'")
        t = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))["tomador"]
    assert "mesma_pessoa" in det and (t.nome, t.documento) == ("ANA TESTE", TOMADOR)


# ------------- R1 (reverificação): a Sefin é consultada ANTES de barrar, mesmo sem tentativa registrada

class ProvedorQueNaoSabe:
    """Embrulha o provedor: a consulta da DPS falha (rede fora do ar, ou resposta que não diz se existe)."""

    def __init__(self, real, erro):
        self._real, self._erro = real, erro

    def consultar_dps(self, id_dps):
        raise self._erro

    def __getattr__(self, nome):
        return getattr(self._real, nome)


def test_r1_queda_depois_do_aceite_sem_tentativa_registrada_recupera_a_nota_e_mostra_o_tomador_da_sefin(casa, pfx):
    db = casa["db"]
    rid, nota, cfg, cert, provedor = _nota_enviando_com_tentativa(casa, pfx, 250, sefin_ja_aceitou=True, tentativas=0)
    final = NFSE.enviar(db, nota["id"], provedor, usuario="teste")
    assert final["situacao"] == NFSE.EMITIDA and final["chave"]
    assert casa["sefin"].posts_de_dps() == 1                              # a DPS não foi mandada de novo
    assert "Sefin" in final["mensagem"] and "TOMADORA FICTICIA DE TESTE" in final["mensagem"]
    assert final["tomador_nome"] == "TOMADORA FICTICIA DE TESTE"          # o que está na Sefin, e a casa mostra


def test_r1_queda_antes_do_aceite_so_vira_rejeitada_com_a_certeza_de_que_a_sefin_nao_tem_a_dps(casa, pfx):
    db = casa["db"]
    rid, nota, cfg, cert, provedor = _nota_enviando_com_tentativa(casa, pfx, 251, sefin_ja_aceitou=False, tentativas=0)
    final = NFSE.enviar(db, nota["id"], provedor, usuario="teste")
    assert final["situacao"] == NFSE.REJEITADA and casa["sefin"].posts_de_dps() == 0


@pytest.mark.parametrize("erro", [PROV.Indisponivel("fora do ar"), PROV.Recusa("não sei", [])])
def test_r1_consulta_que_nao_responde_deixa_a_nota_em_enviando_e_nao_a_rejeita(casa, pfx, erro):
    db = casa["db"]
    rid, nota, cfg, cert, provedor = _nota_enviando_com_tentativa(casa, pfx, 252, sefin_ja_aceitou=True, tentativas=0)
    final = NFSE.enviar(db, nota["id"], ProvedorQueNaoSabe(provedor, erro), usuario="teste")
    assert final["situacao"] == NFSE.ENVIANDO and casa["sefin"].posts_de_dps() == 1     # nada novo saiu


def test_r1_cancelar_a_rejeitada_por_bloqueio_consulta_antes_e_nao_gera_nota_em_dobro(casa, pfx):
    db = casa["db"]
    rid, nota, cfg, cert, provedor = _nota_enviando_com_tentativa(casa, pfx, 253, sefin_ja_aceitou=True, tentativas=0)
    with db.transaction() as con:      # o estado do relatório: já REJEITADA pelo código anterior, mas a Sefin a tem
        banco(con).escrever("UPDATE nfse_notas SET situacao = 'REJEITADA' WHERE id = %s", (nota["id"],))
    with pytest.raises(NFSE.NfseError, match="virou nota no emissor"):
        NFSE.cancelar(db, nota["id"], provedor=provedor, certificado=cert, cfg=cfg, motivo="1",
                      justificativa="Tomador lançado errado no recibo", usuario="teste")
    with db.connect() as con:
        n = NFSE.nota(con, nota["id"])
    assert n["situacao"] == NFSE.EMITIDA and n["chave"]                  # recuperada, não cancelada à toa
    assert casa["sefin"].posts_de_dps() == 1


# ------------- R2, R3, R5, R7 e D5 da reverificação: o nome só entra e só muda por ação explícita

def _auditoria(db, acao):
    with db.connect() as con:
        return [r["details"] for r in banco(con).ler("SELECT details FROM audit_logs WHERE action = %s", (acao,))]


def test_r2_a_ficha_nao_apaga_o_nome_do_cadastro_nem_aceita_outro_nome_para_a_pessoa_escolhida(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="INTERESSADO FICTICIO")
    rid = _recibo_de_protocolo_diferente(db, numero=260)
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    campos = {"csrf_token": _token(c), "documento": TOMADOR, "origem": TOMADOR, "cep": "65000-000",
              "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10", "bairro": "CENTRO",
              "complemento": "APTO 1", "email": "cadastro@exemplo.invalid"}
    c.post(f"/caixa/nfse/recibo/{rid}", data={**campos, "nome": ""})               # nome em branco
    assert _cadastro(db)["nome"] == "INTERESSADO FICTICIO"                          # não se apaga
    assert _linha_do_tomador(db)["nome"] == "INTERESSADO FICTICIO"                  # nem o da linha do recibo
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={**campos, "nome": "BRUNO TESTE"}, follow_redirects=True)
    assert "é de" in r.get_data(as_text=True) or "escolhido é" in r.get_data(as_text=True)
    assert _cadastro(db)["nome"] == "INTERESSADO FICTICIO"
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, rid, _cfg(db))["tomador"].nome == "INTERESSADO FICTICIO"


def test_r3_nome_errado_no_cadastro_nao_emite_e_se_corrige_em_um_passo_com_motivo_e_auditoria(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="BRUNO TESTE")                              # o cadastro está errado
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR, pagador="ANA TESTE",
                                  pagador_doc=TOMADOR, numero="2026.11.960")
    r = _emitir_protocolo(casa, pid)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "o nome do cadastro é que está errado" in pagina and _recibos(db) == []
    assert 'name="tomador_corrigir_nome"' in pagina
    r = _emitir_protocolo(casa, pid, tomador_corrigir_nome="1", tomador_motivo="curto")      # motivo curto
    assert r.status_code == 200 and _recibos(db) == [] and _cadastro(db)["nome"] == "BRUNO TESTE"
    r = _emitir_protocolo(casa, pid, tomador_corrigir_nome="1", tomador_motivo="Nome digitado errado no primeiro cadastro")
    assert r.status_code == 302 and _cadastro(db)["nome"] == "ANA TESTE"
    (det,) = _auditoria(db, "NFSE_CADASTRO_NOME_CORRIGIDO")
    assert "Nome digitado errado" in det and TOMADOR not in det
    _emitir(casa, _recibos(db)[0]["id"])
    assert "<xNome>ANA TESTE</xNome>" in _nota_do_recibo(db, _recibos(db)[0]["id"])["xml_dps"]


def test_corrigir_nome_do_cadastro_nao_aceita_nome_em_branco_motivo_curto_nem_cadastro_inexistente(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    with db.transaction() as con:
        for nome, motivo, doc in (("", "motivo bem escrito", TOMADOR), ("X", "curto", TOMADOR),
                                  ("X", "motivo bem escrito", OUTRO_TOMADOR)):
            with pytest.raises(NFSE.NfseError):
                NFSE.corrigir_nome_do_cadastro(con, doc, nome, motivo, por="t", agora="2026-11-29T10:00:00")
    assert _cadastro(db)["nome"] == "ANA TESTE"


def test_r5_recibo_antigo_com_cadastro_sem_nome_nao_depende_do_protocolo_e_pede_fixar_o_nome(casa):
    db, c = casa["db"], casa["c"]
    with db.transaction() as con:                 # o cadastro existe, com endereço, e SEM nome
        banco(con).escrever(
            """INSERT INTO nfse_tomadores (documento, nome, cep, municipio, logradouro, numero, bairro)
               VALUES (%s, '', '65000000', %s, 'RUA FICTICIA', '10', 'CENTRO')""", (TOMADOR, MUNICIPIO))
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db, numero=261)                      # BRUNO TESTE com o CPF A
    with db.transaction() as con:                 # o protocolo muda de dono: a prova de hoje some
        banco(con).escrever("UPDATE cx_protocolos SET interessado = 'OUTRA PESSOA', interessado_documento = %s "
                            "WHERE id = (SELECT protocolo_id FROM cx_recibos WHERE id = %s)", (OUTRO_TOMADOR, rid))
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, rid, _cfg(db))
    assert "está no cadastro sem nome" in item["conflito"]                          # não emite: o nome é ação explícita
    _emitir(casa, rid)
    with db.connect() as con:
        assert NFSE.notas_do_recibo(con, rid) == []
    c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "BRUNO TESTE", "origem": TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
        "bairro": "CENTRO", "fixar_nome": "1"})
    assert _cadastro(db)["nome"] == "BRUNO TESTE" and _auditoria(db, "NFSE_CADASTRO_NOME_FIXADO")
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, rid, _cfg(db))["conflito"] == ""


def test_recibo_comum_com_cadastro_sem_nome_fixa_o_nome_sozinho_pelo_dado_da_abertura(casa):
    db = casa["db"]
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO nfse_tomadores (documento, nome, cep, municipio, logradouro, numero, bairro)
               VALUES (%s, '', '65000000', %s, 'RUA FICTICIA', '10', 'CENTRO')""", (TOMADOR, MUNICIPIO))
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR, pagador=None,
                                  pagador_doc=None, numero="2026.11.962")
    assert _emitir_protocolo(casa, pid).status_code == 302                          # zero pergunta
    assert _cadastro(db)["nome"] == "ANA TESTE"


def test_r7_confirmar_a_mesma_pessoa_so_preenche_o_vazio_e_nao_sobrescreve_endereco_complemento_nem_email(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    antes = _cadastro(db)
    rid = _recibo_de_nome_de_um_e_cpf_de_outro(db, numero=262)
    c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "BRUNO TESTE", "origem": TOMADOR,
        "cep": "65000-999", "municipio": MUNICIPIO, "logradouro": "RUA DO BRUNO", "numero": "99",
        "bairro": "OUTRO", "complemento": "", "email": "", "mesma_pessoa": "1"})
    depois = _cadastro(db)
    for k in ("cep", "logradouro", "numero", "bairro", "complemento", "email", "nome"):
        assert depois[k] == antes[k], k                      # nada do que o cadastro tinha foi sobrescrito ou apagado


def test_d5_escolha_sem_mudanca_nao_regrava_o_cadastro_nem_troca_autor_e_data(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="INTERESSADO FICTICIO")
    antes = _cadastro(db)
    pid = _protocolo_e_lancamento(db, interessado="INTERESSADO FICTICIO", interessado_doc=TOMADOR,
                                  pagador="PAGADORA FICTICIA", pagador_doc=OUTRO_TOMADOR, numero="2026.11.963")
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_documento=TOMADOR,
                          tomador_nome="INTERESSADO FICTICIO", tomador_cep="65000000", tomador_municipio=MUNICIPIO,
                          tomador_logradouro="RUA FICTICIA", tomador_numero="10", tomador_bairro="CENTRO",
                          tomador_complemento="APTO 1", tomador_email="cadastro@exemplo.invalid")
    assert r.status_code == 302 and _cadastro(db) == antes         # o que a tela manda é o que já estava: não grava


def test_r2_a_pessoa_escolhida_nao_vira_outra_nem_sem_cadastro_que_a_denuncie(casa):
    db, c = casa["db"], casa["c"]
    rid = _recibo_de_protocolo_diferente(db, numero=263)                            # sem cadastro nenhum
    c.post(f"/caixa/nfse/recibo/{rid}/tomador", data={"csrf_token": _token(c), "escolha": "interessado"})
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "BRUNO TESTE", "origem": TOMADOR,
        "cep": "65000-000", "municipio": MUNICIPIO, "logradouro": "RUA FICTICIA", "numero": "10",
        "bairro": "CENTRO"}, follow_redirects=True)
    assert "O tomador escolhido é" in r.get_data(as_text=True)
    with db.connect() as con:
        assert banco(con).um("SELECT 1 FROM nfse_tomadores WHERE documento = %s", (TOMADOR,)) is None


# ------------- R4, R6, D9 e R9 da reverificação

def test_r4_o_envio_usa_o_mesmo_criterio_da_fila_e_a_dps_desatualizada_e_refeita_sem_laco(casa, pfx):
    db = casa["db"]
    _endereco(db)
    pid = _protocolo_simples(db, "TOMADORA FICTICIA DE TESTE", TOMADOR, numero="2026.11.270")
    rid = _recibo(db, numero=270)
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_recibos SET protocolo_id = %s WHERE id = %s", (pid, rid))
    cfg, cert = _cfg(db), DPS.abrir_pfx(pfx, SENHA_DO_A1)
    with db.transaction() as con:
        nota = NFSE.preparar(con, rid, cfg=cfg, certificado=cert, usuario="teste")
    with db.transaction() as con:      # o nome do cadastro é corrigido DEPOIS da DPS montada
        NFSE.corrigir_nome_do_cadastro(con, TOMADOR, "TOMADORA MARIA FICTICIA", "Nome completo da certidão",
                                       por="t", agora="2026-11-29T10:00:00")
        banco(con).escrever("UPDATE cx_protocolos SET interessado = 'TOMADORA MARIA FICTICIA' WHERE id = %s", (pid,))
        banco(con).escrever("UPDATE cx_recibos SET pagador = 'TOMADORA MARIA FICTICIA' WHERE id = %s", (rid,))
    provedor = NFSE.provedor_da_casa(cfg, cert)
    barrada = NFSE.enviar(db, nota["id"], provedor, usuario="teste")
    assert barrada["situacao"] == NFSE.REJEITADA and "já não é o do recibo" in barrada["mensagem"]
    assert casa["sefin"].posts_de_dps() == 0
    with db.transaction() as con:
        refeita = NFSE.preparar(con, rid, cfg=cfg, certificado=cert, usuario="teste")     # sem laço: monta com o de agora
    final = NFSE.enviar(db, refeita["id"], provedor, usuario="teste")
    assert final["situacao"] == NFSE.EMITIDA and refeita["numero_dps"] == nota["numero_dps"]
    assert "<xNome>TOMADORA MARIA FICTICIA</xNome>" in final["xml_dps"]


def test_r6_varias_confirmacoes_aparecem_todas_de_uma_vez_e_uma_so_rodada_resolve(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA T")                                   # nome abreviado no cadastro
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="ANA TESTE", pagador_doc=OUTRO_TOMADOR, numero="2026.11.971")
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado")
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200
    assert 'name="tomador_pessoas_diferentes"' in pagina and 'name="tomador_mesma_pessoa"' in pagina   # as DUAS
    assert "mesmo nome" in pagina and "O cadastro do CPF/CNPJ" in pagina                                # as duas frases
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_pessoas_diferentes="1",
                          tomador_mesma_pessoa="1")
    assert r.status_code == 302                                                    # uma rodada, e sai
    with db.connect() as con:
        item = NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))
    assert item["conflito"] == "" and item["tomador"].documento == TOMADOR


def test_d9_cpf_de_terceiro_nao_vai_ao_recibo_gratuito_nem_com_a_nfse_desligada(casa):
    db, c = casa["db"], casa["c"]
    lid = _lancamento_do_balcao(db, forma="GRATUITO", valor="10,00", pagador="PAGADOR GRATUITO")
    r = _recibo_do_lancamento(casa, lid, tomador_documento=OUTRO_TOMADOR, tomador_escolha="pagador")
    assert r.status_code == 302
    assert _recibos(db)[0]["pagador_documento"] in (None, "")                       # o recibo gratuito não ganha CPF
    with db.transaction() as con:
        NFSE.gravar_configuracao(con, {**CONFIG_LIGADA, "nfse_ligada": "0"})
    lid2 = _lancamento_do_balcao(db, pagador="PAGADOR DESLIGADO", **PARCELAS)
    r = _recibo_do_lancamento(casa, lid2, tomador_documento=OUTRO_TOMADOR, tomador_escolha="pagador")
    assert r.status_code == 302 and _recibos(db)[-1]["pagador_documento"] in (None, "")


def test_d9_sem_javascript_o_endereco_da_outra_pessoa_nao_vai_para_o_tomador_sem_a_saida_explicita(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="BRUNO TESTE", pagador_doc=OUTRO_TOMADOR, numero="2026.11.972")
    dados = dict(tomador_escolha="pagador", tomador_documento=OUTRO_TOMADOR, tomador_nome="BRUNO TESTE",
                 tomador_cep="65000-000", tomador_municipio=MUNICIPIO, tomador_logradouro="RUA FICTICIA",
                 tomador_numero="10", tomador_bairro="CENTRO")             # o endereço da ANA, sem tomador_origem
    r = _emitir_protocolo(casa, pid, **dados)
    pagina = r.get_data(as_text=True)
    assert r.status_code == 200 and "dados do cadastro de outra pessoa" in pagina and _recibos(db) == []
    assert 'name="tomador_origem_confere"' in pagina
    r = _emitir_protocolo(casa, pid, tomador_origem_confere="1", **dados)       # a mesma casa: a saída explícita
    assert r.status_code == 302


def test_r9_confirmar_sem_mandar_campos_grava_a_confirmacao_e_a_ficha_nao_troca_nota_emitida(casa):
    db, c = casa["db"], casa["c"]
    _cadastro_completo(db, TOMADOR, nome="ANA TESTE")
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR,
                                  pagador="ANA TESTE", pagador_doc=TOMADOR, numero="2026.11.973")
    with db.transaction() as con:
        banco(con).escrever("UPDATE cx_lancamentos SET pagador = 'ANA MARIA TESTE' WHERE protocolo_id = %s", (pid,))
    assert _emitir_protocolo(casa, pid).status_code == 200                          # nomes diferentes: conflito
    r = _emitir_protocolo(casa, pid, tomador_escolha="interessado", tomador_mesma_pessoa="1")   # sem campos de dados
    assert r.status_code == 302
    rid = _recibos(db)[0]["id"]
    assert _linha_do_tomador(db)["confirmada"]                                      # gravada: o recibo não sai «sem condição»
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, rid, _cfg(db))["conflito"] == ""
    _emitir(casa, rid)                                                              # a nota sai
    r = c.post(f"/caixa/nfse/recibo/{rid}", data={
        "csrf_token": _token(c), "documento": TOMADOR, "nome": "ANA TESTE", "origem": TOMADOR, "cep": "65000-000",
        "municipio": MUNICIPIO, "logradouro": "OUTRA RUA", "numero": "1", "bairro": "X"}, follow_redirects=True)
    assert "já foi emitida" in r.get_data(as_text=True)
    assert _cadastro(db)["logradouro"] == "RUA FICTICIA"


def test_r9_confirmar_no_recibo_comum_sem_campos_tambem_grava_a_confirmacao(casa):
    db = casa["db"]
    _cadastro_completo(db, TOMADOR, nome="ANA T")                                   # só o cadastro conflita
    pid = _protocolo_e_lancamento(db, interessado="ANA TESTE", interessado_doc=TOMADOR, pagador=None,
                                  pagador_doc=None, numero="2026.11.974")
    assert _emitir_protocolo(casa, pid).status_code == 200
    assert _emitir_protocolo(casa, pid, tomador_mesma_pessoa="1").status_code == 302
    assert _linha_do_tomador(db)["confirmada"]
    with db.connect() as con:
        assert NFSE.avaliar_recibo(con, _recibos(db)[0]["id"], _cfg(db))["conflito"] == ""
