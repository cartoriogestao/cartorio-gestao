"""O certificado do HTTPS na rede da serventia (22/12/2026).

O titular: «vamos implementar o https no sistema para que o usuario possa ficar sempre
conectado no servidor».

NA REDE INTERNA NÃO HÁ CERTIFICADO PÚBLICO: o endereço é um IP ou o nome da máquina. A
serventia tem então a SUA autoridade certificadora, criada aqui, no servidor, e
instalada uma vez em cada computador (`installer/client/instalar_https.ps1`).

A AUTORIDADE SÓ VALE PARA DENTRO DE CASA (`NameConstraints`): endereços de rede local e
o nome deste servidor. Instalar uma autoridade num computador é confiar nela; com a
restrição, nem a chave dela roubada serve para se passar por um banco ou pelo gov.br.

A chave privada fica na pasta de dados, só para o serviço. O que se distribui é o
certificado público.
"""
from __future__ import annotations

import hashlib
import ipaddress
import logging
import os
import re
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

import network_discovery
import permissao_local

LOG = logging.getLogger("cartorio.https")

PASTA = "https"
ANOS_DA_AUTORIDADE = 10
DIAS_DO_SERVIDOR = 397
RENOVAR_FALTANDO_DIAS = 30
REDES_DA_CASA = tuple(ipaddress.ip_network(r) for r in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "100.64.0.0/10"))

_NOME_DE_MAQUINA = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,62})")


def nomes_do_servidor(hostname: str | None = None, ips: list[str] | None = None
                      ) -> tuple[list[str], list[str]]:
    """(nomes, endereços) pelos quais os computadores chegam a este servidor."""
    maquina = (hostname if hostname is not None else socket.gethostname()).split(".")[0]
    nomes = ["localhost"]
    if _NOME_DE_MAQUINA.fullmatch(maquina or "") and maquina.lower() != "localhost":
        nomes += [maquina.lower(), f"{maquina.lower()}.local"]
    enderecos = {"127.0.0.1"}
    for ip in (network_discovery.lan_ipv4_addresses() if ips is None else ips):
        try:
            achado = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if any(achado in rede for rede in REDES_DA_CASA):
            enderecos.add(str(achado))
    return nomes, sorted(enderecos)


def _agora() -> datetime:
    return datetime.now(timezone.utc)


def _gravar(caminho: Path, dados: bytes, *, segredo: bool = False) -> None:
    temporario = caminho.with_suffix(caminho.suffix + ".novo")
    temporario.write_bytes(dados)
    if segredo:
        permissao_local.restringir(temporario, pasta=False)
    os.replace(temporario, caminho)


def _chave_em_bytes(chave) -> bytes:
    return chave.private_bytes(serialization.Encoding.PEM,
                               serialization.PrivateFormat.PKCS8,
                               serialization.NoEncryption())


def _nome(comum: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, comum[:64])])


def _criar_autoridade(pasta: Path, nomes: list[str]):
    chave = ec.generate_private_key(ec.SECP256R1())
    sujeito = _nome(f"Cartorio Gestao - rede interna ({nomes[1] if len(nomes) > 1 else 'servidor'})")
    permitidos = [x509.DNSName(n) for n in nomes]
    permitidos += [x509.IPAddress(rede) for rede in REDES_DA_CASA]
    cert = (x509.CertificateBuilder()
            .subject_name(sujeito).issuer_name(sujeito)
            .public_key(chave.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(_agora() - timedelta(days=2))
            .not_valid_after(_agora() + timedelta(days=365 * ANOS_DA_AUTORIDADE))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(
                digital_signature=False, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True,
                crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.NameConstraints(permitted_subtrees=permitidos,
                                                excluded_subtrees=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(chave.public_key()),
                           critical=False)
            .sign(chave, hashes.SHA256()))
    _gravar(pasta / "autoridade.key", _chave_em_bytes(chave), segredo=True)
    _gravar(pasta / "autoridade.crt", cert.public_bytes(serialization.Encoding.PEM))
    return chave, cert


def _serve(cert: x509.Certificate, nomes: list[str], enderecos: list[str]) -> bool:
    """O certificado do servidor ainda vale para estes nomes e endereços?"""
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return False
    tem_nomes = set(san.get_values_for_type(x509.DNSName))
    tem_ips = {str(i) for i in san.get_values_for_type(x509.IPAddress)}
    return (set(nomes) <= tem_nomes and set(enderecos) <= tem_ips
            and cert.not_valid_after_utc - _agora() > timedelta(days=RENOVAR_FALTANDO_DIAS))


def preparar(pasta_de_dados, *, hostname: str | None = None,
             ips: list[str] | None = None) -> dict:
    """Cria o que faltar e renova o que venceu ou mudou de endereço. ESCREVE na
    pasta de dados. Devolve {"certificado", "chave", "autoridade", "nomes", "ips"}.

    A autoridade só se cria uma vez: trocá-la obrigaria a reinstalar em cada
    computador. O certificado do servidor se refaz sozinho."""
    pasta = Path(pasta_de_dados) / PASTA
    pasta.mkdir(parents=True, exist_ok=True)
    nomes, enderecos = nomes_do_servidor(hostname, ips)
    ca_crt, ca_key = pasta / "autoridade.crt", pasta / "autoridade.key"
    if ca_crt.exists() and ca_key.exists():
        autoridade = x509.load_pem_x509_certificate(ca_crt.read_bytes())
        chave_ca = serialization.load_pem_private_key(ca_key.read_bytes(), password=None)
    else:
        chave_ca, autoridade = _criar_autoridade(pasta, nomes)
    # A MÁQUINA MUDOU DE NOME depois de a autoridade nascer: um nome fora do que ela
    # permite faria o navegador recusar o certificado inteiro, até pelo endereço.
    restricao = autoridade.extensions.get_extension_for_class(x509.NameConstraints).value
    permitidos = {r.value for r in restricao.permitted_subtrees
                  if isinstance(r, x509.DNSName)}
    nomes = [n for n in nomes if n in permitidos]
    crt, key = pasta / "servidor.crt", pasta / "servidor.key"
    saida = {"certificado": crt, "chave": key, "autoridade": ca_crt,
             "nomes": nomes, "ips": enderecos}
    if crt.exists() and key.exists() and _serve(
            x509.load_pem_x509_certificate(crt.read_bytes()), nomes, enderecos):
        return saida
    chave = ec.generate_private_key(ec.SECP256R1())
    cert = (x509.CertificateBuilder()
            .subject_name(_nome(nomes[1] if len(nomes) > 1 else "localhost"))
            .issuer_name(autoridade.subject)
            .public_key(chave.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(_agora() - timedelta(days=2))
            .not_valid_after(_agora() + timedelta(days=DIAS_DO_SERVIDOR))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName(
                [x509.DNSName(n) for n in nomes]
                + [x509.IPAddress(ipaddress.ip_address(i)) for i in enderecos]),
                critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
                           critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                chave_ca.public_key()), critical=False)
            .sign(chave_ca, hashes.SHA256()))
    _gravar(key, _chave_em_bytes(chave), segredo=True)
    _gravar(crt, cert.public_bytes(serialization.Encoding.PEM))
    LOG.info("certificado HTTPS emitido para %s", ", ".join(nomes + enderecos))
    return saida


def autoridade_publica(pasta_de_dados) -> bytes | None:
    """O certificado público da autoridade, em DER (o que o Windows importa)."""
    caminho = Path(pasta_de_dados) / PASTA / "autoridade.crt"
    if not caminho.exists():
        return None
    return x509.load_pem_x509_certificate(caminho.read_bytes()).public_bytes(
        serialization.Encoding.DER)


def impressao_digital(pasta_de_dados) -> str:
    """O SHA-256 da autoridade, para conferir no computador que vai instalá-la."""
    dados = autoridade_publica(pasta_de_dados)
    if not dados:
        return ""
    soma = hashlib.sha256(dados).hexdigest().upper()
    return " ".join(soma[i:i + 4] for i in range(0, len(soma), 4))
