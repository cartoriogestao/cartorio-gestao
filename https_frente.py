"""A porta HTTPS do servidor (22/12/2026).

O waitress não fala TLS. Em vez de uma dependência ou de um programa a mais no Windows,
esta frente abre o TLS com a biblioteca padrão e entrega os bytes ao próprio waitress,
numa segunda porta que só escuta em 127.0.0.1.

O ENDEREÇO DE QUEM PEDIU NÃO SE PERDE. Para o waitress, toda conexão vinda daqui é de
127.0.0.1 — e há tela que só abre para o próprio servidor, e auditoria que grava o IP.
A frente anota, pela porta de origem de cada conexão interna, quem é o cliente de
verdade, e `marcar` devolve isso ao pedido. Conexão na porta interna que a frente não
anotou é recusada.
"""
from __future__ import annotations

import logging
import select
import socket
import ssl
import threading

from flask import has_request_context, request
from flask.sessions import SecureCookieSessionInterface

import https_certificado

LOG = logging.getLogger("cartorio.https")

PEDACO = 64 * 1024
PRAZO_DO_APERTO_S = 15
PARADA_S = 180          # acima do `channel_timeout` do waitress, que fecha antes
CONEXOES = 256


class Frente:
    def __init__(self, certificado, chave, *, host: str, porta: int, porta_interna: int):
        self.contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.contexto.minimum_version = ssl.TLSVersion.TLSv1_2
        self.contexto.load_cert_chain(str(certificado), str(chave))
        self.porta_interna = int(porta_interna)
        self.origens: dict[int, str] = {}
        self._vagas = threading.BoundedSemaphore(CONEXOES)
        self._escuta = socket.create_server((host, int(porta)), backlog=128)
        self.porta = self._escuta.getsockname()[1]

    def iniciar(self) -> None:
        threading.Thread(target=self._aceitar, name="https-frente", daemon=True).start()

    def parar(self) -> None:
        self._escuta.close()

    def _aceitar(self) -> None:
        while True:
            try:
                cliente, endereco = self._escuta.accept()
            except OSError:
                if self._escuta.fileno() < 0:
                    return
                continue
            if not self._vagas.acquire(blocking=False):
                cliente.close()
                continue
            threading.Thread(target=self._atender, args=(cliente, endereco[0]),
                             daemon=True).start()

    def _atender(self, cliente: socket.socket, ip: str) -> None:
        seguro = interno = None
        origem = 0
        try:
            cliente.settimeout(PRAZO_DO_APERTO_S)
            seguro = self.contexto.wrap_socket(cliente, server_side=True)
            seguro.settimeout(PARADA_S)
            interno = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            interno.bind(("127.0.0.1", 0))
            origem = interno.getsockname()[1]
            self.origens[origem] = ip       # antes do primeiro byte chegar ao waitress
            interno.settimeout(PARADA_S)
            interno.connect(("127.0.0.1", self.porta_interna))
            self._passar(seguro, interno)
        except (OSError, ssl.SSLError, ValueError) as falha:
            # navegador sem a autoridade instalada, aba fechada, rede caída
            LOG.debug("conexão HTTPS de %s encerrada: %s", ip, type(falha).__name__)
        finally:
            # antes de fechar: com a porta ainda presa, nenhuma conexão nova a toma
            if origem:
                self.origens.pop(origem, None)
            for s in (interno, seguro, cliente):
                if s is not None:
                    try:
                        s.close()
                    except OSError:
                        pass
            self._vagas.release()

    @staticmethod
    def _passar(seguro: ssl.SSLSocket, interno: socket.socket) -> None:
        while True:
            # o que o TLS já decifrou não aparece no `select`
            prontos = ([seguro] if seguro.pending()
                       else select.select([seguro, interno], [], [], PARADA_S)[0])
            if not prontos:
                return
            for de in prontos:
                dados = de.recv(PEDACO)
                if not dados:
                    return
                (interno if de is seguro else seguro).sendall(dados)


def marcar(app, *, porta_interna: int, origens: dict[int, str]):
    """O WSGI que devolve ao pedido vindo da frente o IP do cliente e o `https`."""
    interna = str(int(porta_interna))

    def aplicacao(environ, start_response):
        if environ.get("SERVER_PORT") == interna:
            try:
                ip = origens.get(int(environ.get("REMOTE_PORT") or 0))
            except ValueError:
                ip = None
            if not ip:
                start_response("403 Forbidden", [("Content-Type", "text/plain")])
                return [b"Recusado."]
            environ["REMOTE_ADDR"] = environ["REMOTE_HOST"] = ip
            environ["wsgi.url_scheme"] = "https"
        return app(environ, start_response)

    return aplicacao


class SessaoPorEsquema(SecureCookieSessionInterface):
    """Um cookie para cada porta de entrada.

    O navegador separa cookie por nome de máquina, não por porta: o `Secure` do
    https e o sem `Secure` do http, com o mesmo nome, se atrapalham — o navegador
    não deixa o http gravar por cima, e o login por ele passaria a falhar."""

    def get_cookie_name(self, app):
        if has_request_context() and request.is_secure:
            return "__Host-cg_sessao"
        return super().get_cookie_name(app)

    def get_cookie_secure(self, app):
        if has_request_context() and request.is_secure:
            return True
        return super().get_cookie_secure(app)


def montar(app, pasta_de_dados, *, host: str, porta_http: int, porta_https: int) -> dict:
    """Liga a porta segura e devolve o que o `waitress.serve` precisa: a aplicação
    marcada e os dois sockets (o público do HTTP e o interno da frente)."""
    cert = https_certificado.preparar(pasta_de_dados)
    interno = socket.create_server(("127.0.0.1", 0))
    porta_interna = interno.getsockname()[1]
    publico = frente = None
    try:
        frente = Frente(cert["certificado"], cert["chave"], host=host, porta=porta_https,
                        porta_interna=porta_interna)
        publico = socket.create_server((host, porta_http))
    except OSError:
        interno.close()
        if frente is not None:
            frente.parar()
        raise
    frente.iniciar()
    return {"aplicacao": marcar(app, porta_interna=porta_interna, origens=frente.origens),
            "sockets": [publico, interno], "porta": frente.porta, "frente": frente}
