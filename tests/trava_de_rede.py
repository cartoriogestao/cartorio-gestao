"""A trava de rede da suíte: só o loopback — 04/12/2026.

POR QUE EXISTE
    A CI roda a suíte num contêiner sem rede (`--network none`), e lá nenhum
    teste fala com o mundo. No Mac da reserva e no servidor do cartório não
    havia guarda nenhuma: o `test_selador_web.py` abria TLS com o selador de
    verdade da rede da casa, e um teste novo que esquecesse o falso falaria com
    a central de verdade. Esta trava faz a máquina da casa se comportar, na
    rede, como o contêiner da CI.

O QUE ELA BARRA, E COMO
    Um gancho de auditoria (`sys.addaudithook`, o mesmo mecanismo da trava do
    ensaio do layout, `layout_ensaio.py`) olha `socket.connect`,
    `socket.sendto`/`sendmsg` e a resolução de nomes. Conexão fora do loopback
    recebe o erro que o contêiner sem rede daria («rede inalcançável», um
    `OSError`), e o nome que não é da própria máquina recebe o `gaierror` de
    DNS fora do ar. Assim o código que já trata «sem rede» se comporta igual
    à CI, e nada sai da máquina.

O QUE FICA LIBERADO
    - o loopback (`127.0.0.0/8`, `::1`, `localhost`): o PostgreSQL de teste, os
      servidores falsos (selador, centrais) e o servidor do teste de navegador;
    - o socket Unix (o endereço é um caminho, e não sai da máquina);
    - resolver número IP escrito (não consulta DNS nenhum; a consulta reversa,
      `gethostbyaddr`, só no loopback) e o nome da própria
      máquina (`socket.gethostname()`, que o `smtplib` consulta ao montar o
      `EHLO`).
    O libpq (psycopg) conecta em C, por fora do gancho, e o Chromium do
    Playwright é outro processo: nenhum dos dois passa por aqui.

QUANDO A TRAVA DO ENSAIO DO LAYOUT ESTÁ LIGADA, ELA MANDA: é mais estrita (barra
até o loopback) e tem o erro dela, que os testes dela conferem.

O QUE FOI BARRADO FICA EM `TENTATIVAS`, e o resumo do fim da suíte o mostra:
erro engolido pelo código não esconde a tentativa.
"""
from __future__ import annotations

import errno
import ipaddress
import socket
import sys

TENTATIVAS: list[str] = []
_ligada = [False]
_EVENTOS_DE_CONEXAO = {"socket.connect", "socket.sendto", "socket.sendmsg"}
_EVENTOS_DE_NOME = {"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyname_ex",
                    "socket.gethostbyaddr"}
_NOMES_DO_LOOPBACK = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"})


class RedeBarrada(OSError):
    """A conexão sairia da máquina. É o erro de uma máquina sem rede."""


class NomeBarrado(socket.gaierror):
    """O nome pediria DNS. É o erro de uma máquina sem rede."""


def _texto(host) -> str:
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return str(host or "").strip().strip("[]").lower()


def _ip(host: str):
    try:
        return ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        return None


def loopback(host) -> bool:
    nome = _texto(host)
    if nome in _NOMES_DO_LOOPBACK or nome.endswith(".localhost"):
        return True
    ip = _ip(nome)
    return bool(ip and (ip.is_loopback or ip.is_unspecified
                        or (getattr(ip, "ipv4_mapped", None) and ip.ipv4_mapped.is_loopback)))


def _nome_desta_maquina(nome: str) -> bool:
    try:
        proprio = socket.gethostname().lower()
    except OSError:
        return False
    return bool(nome) and (nome == proprio or nome.split(".", 1)[0] == proprio.split(".", 1)[0])


def _conexao_liberada(endereco) -> bool:
    if endereco is None or isinstance(endereco, (str, bytes)):
        return True                       # socket Unix: um caminho, não sai da máquina
    if isinstance(endereco, tuple) and endereco:
        return loopback(endereco[0])
    return False


def _nome_liberado(evento: str, host) -> bool:
    nome = _texto(host)
    if not nome or loopback(nome) or _nome_desta_maquina(nome):
        return True
    # Número IP escrito não consulta DNS — menos no `gethostbyaddr`, que é a consulta reversa.
    return _ip(nome) is not None and evento != "socket.gethostbyaddr"


def _trava_do_ensaio_ligada() -> bool:
    for nome in ("layout_ensaio", "tests.layout_ensaio"):
        modulo = sys.modules.get(nome)
        trava = getattr(modulo, "_trava", None) if modulo else None
        if trava and trava.get("ligada"):
            return True
    return False


def _gancho(evento, args) -> None:
    if evento in _EVENTOS_DE_CONEXAO:
        endereco = args[1] if len(args) > 1 else None
        if _conexao_liberada(endereco) or _trava_do_ensaio_ligada():
            return
        TENTATIVAS.append(f"{evento} {str(endereco)[:120]}")
        raise RedeBarrada(errno.ENETUNREACH,
                          f"trava de rede da suíte: {evento} {str(endereco)[:120]} fora do loopback")
    if evento in _EVENTOS_DE_NOME:
        host = args[0] if args else None
        if _nome_liberado(evento, host) or _trava_do_ensaio_ligada():
            return
        TENTATIVAS.append(f"{evento} {_texto(host)[:120]}")
        raise NomeBarrado(socket.EAI_NONAME,
                          f"trava de rede da suíte: o nome {_texto(host)[:120]} pediria DNS")


def ligar() -> None:
    """Uma vez por processo: o gancho de auditoria não se desliga."""
    if _ligada[0]:
        return
    sys.addaudithook(_gancho)
    _ligada[0] = True


def resumo() -> str:
    if not TENTATIVAS:
        return ""
    vistas = sorted(set(TENTATIVAS))
    return (f"trava de rede da suíte: {len(TENTATIVAS)} tentativa(s) fora do loopback barrada(s):\n  "
            + "\n  ".join(vistas[:30]) + ("\n  …" if len(vistas) > 30 else ""))
