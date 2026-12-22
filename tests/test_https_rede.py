"""O HTTPS na rede da serventia (22/12/2026): certificado próprio, porta segura com
o IP do cliente preservado e a sessão que sobrevive ao navegador fechado."""
import http.client
import ipaddress
import socket
import ssl
import threading
import time
from datetime import datetime

import pytest
from cryptography import x509
from waitress.server import create_server

import https_certificado as CERT
import https_frente as FRENTE
from app import create_app

IPS = ["192.168.1.10", "8.8.8.8"]


def _ler(caminho):
    return x509.load_pem_x509_certificate(caminho.read_bytes())


def _san(cert):
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return (set(san.get_values_for_type(x509.DNSName)),
            {str(i) for i in san.get_values_for_type(x509.IPAddress)})


def test_certificado_so_para_dentro_de_casa(tmp_path):
    saida = CERT.preparar(tmp_path, hostname="SERVIDOR-CG", ips=IPS)
    nomes, ips = _san(_ler(saida["certificado"]))
    assert nomes == {"localhost", "servidor-cg", "servidor-cg.local"}
    assert ips == {"127.0.0.1", "192.168.1.10"}          # o endereço público fica de fora
    restricao = _ler(saida["autoridade"]).extensions.get_extension_for_class(
        x509.NameConstraints)
    assert restricao.critical
    redes = [r.value for r in restricao.value.permitted_subtrees
             if isinstance(r, x509.IPAddress)]
    assert ipaddress.ip_network("192.168.0.0/16") in redes
    assert not any(ipaddress.ip_address("8.8.8.8") in r for r in redes)


def test_autoridade_fica_e_o_certificado_se_refaz_quando_o_ip_muda(tmp_path):
    um = CERT.preparar(tmp_path, hostname="cg", ips=["192.168.1.10"])
    autoridade, servidor = um["autoridade"].read_bytes(), um["certificado"].read_bytes()
    dois = CERT.preparar(tmp_path, hostname="cg", ips=["192.168.1.10"])
    assert dois["certificado"].read_bytes() == servidor
    tres = CERT.preparar(tmp_path, hostname="cg", ips=["192.168.1.77"])
    assert tres["autoridade"].read_bytes() == autoridade
    assert "192.168.1.77" in _san(_ler(tres["certificado"]))[1]


def test_maquina_renomeada_nao_leva_nome_que_a_autoridade_nao_permite(tmp_path):
    CERT.preparar(tmp_path, hostname="antigo", ips=["192.168.1.10"])
    saida = CERT.preparar(tmp_path, hostname="novo", ips=["192.168.1.20"])
    assert _san(_ler(saida["certificado"]))[0] == {"localhost"}


@pytest.fixture
def aplicacao(tmp_path):
    app = create_app({"TESTING": True, "DATA_DIR": str(tmp_path)})
    app.extensions["db"].create_user("admin", "Admin Teste", "SenhaForte123!", role="ADMIN")
    return app


def _entrar(app, base):
    """Abre a sessão como o login faz, pelo endereço `base`."""
    with app.extensions["db"].connect() as con:
        linha = con.execute("SELECT id, username FROM users WHERE username = 'admin'").fetchone()
    with app.test_request_context("/", base_url=base):
        from flask import session
        app.extensions["abrir_sessao"](linha)
        resposta = app.response_class()
        app.session_interface.save_session(app, session, resposta)
    return resposta.headers.get("Set-Cookie", "")


def test_pelo_https_a_sessao_sobrevive_ao_navegador(aplicacao):
    cookie = _entrar(aplicacao, "https://192.168.1.10:8443")
    assert cookie.startswith("__Host-cg_sessao=")
    assert "Secure" in cookie and "HttpOnly" in cookie and "Expires=" in cookie


def test_pelo_http_fica_como_antes(aplicacao):
    cookie = _entrar(aplicacao, "http://192.168.1.10:8765")
    assert cookie.startswith("session=")
    assert "Secure" not in cookie and "Expires=" not in cookie


def test_certificado_publico_sem_login_e_saude_conta_a_porta(aplicacao, tmp_path):
    c = aplicacao.test_client()
    assert c.get("/https/certificado.crt").status_code == 404
    assert "https_port" not in c.get("/saude").get_json()
    CERT.preparar(aplicacao.config["DATA_DIR"], hostname="cg", ips=["192.168.1.10"])
    aplicacao.extensions["db"].set_settings({"https_enabled": "1", "https_port": "8443"})
    r = c.get("/https/certificado.crt")
    assert r.status_code == 200 and x509.load_der_x509_certificate(r.data)
    assert b"PRIVATE" not in r.data
    assert c.get("/saude").get_json()["https_port"] == 8443


def _quem(environ, start_response):
    corpo = "|".join((environ["wsgi.url_scheme"], environ["REMOTE_ADDR"],
                      environ.get("REQUEST_METHOD"),
                      str(len(environ["wsgi.input"].read())))).encode()
    start_response("200 OK", [("Content-Type", "text/plain"),
                              ("Content-Length", str(len(corpo)))])
    return [corpo]


@pytest.fixture
def no_ar(tmp_path):
    """A frente e o waitress de verdade, em portas livres desta máquina."""
    montado = FRENTE.montar(_quem, tmp_path, host="127.0.0.1", porta_http=0, porta_https=0)
    servidor = create_server(montado["aplicacao"], sockets=montado["sockets"], threads=2)
    threading.Thread(target=servidor.run, daemon=True).start()
    contexto = ssl.create_default_context(cafile=str(tmp_path / "https" / "autoridade.crt"))
    yield montado, contexto
    montado["frente"].parar()          # o waitress fica na thread de fundo até a suíte sair


def test_https_de_ponta_a_ponta(no_ar):
    montado, contexto = no_ar
    c = http.client.HTTPSConnection("127.0.0.1", montado["porta"], context=contexto, timeout=10)
    c.request("GET", "/")
    assert c.getresponse().read() == b"https|127.0.0.1|GET|0"
    c.request("POST", "/", body=b"x" * 3_000_000)          # anexo grande, mesma conexão
    assert c.getresponse().read() == b"https|127.0.0.1|POST|3000000"
    c.close()


def test_http_continua_e_porta_interna_recusa_quem_nao_veio_da_frente(no_ar):
    montado, _ = no_ar
    publico, interno = (s.getsockname()[1] for s in montado["sockets"])
    for porta, status in ((publico, 200), (interno, 403)):
        c = http.client.HTTPConnection("127.0.0.1", porta, timeout=10)
        c.request("GET", "/")
        r = c.getresponse()
        assert r.status == status
        if status == 200:
            assert r.read() == b"http|127.0.0.1|GET|0"
        c.close()


def test_ip_do_cliente_chega_a_aplicacao():
    visto = {}

    def app(environ, start_response):
        visto.update(environ)
        return [b""]

    FRENTE.marcar(app, porta_interna=5000, origens={4000: "192.168.1.55"})(
        {"SERVER_PORT": "5000", "REMOTE_PORT": "4000", "REMOTE_ADDR": "127.0.0.1"}, None)
    assert visto["REMOTE_ADDR"] == "192.168.1.55" and visto["wsgi.url_scheme"] == "https"


def test_login_pelas_duas_portas_uma_nao_atrapalha_a_outra(aplicacao):
    c = aplicacao.test_client()
    segura, comum = "https://192.168.1.10:8443", "http://192.168.1.10:8765"
    for base in (segura, comum, segura):
        assert c.get("/login", base_url=base).status_code in (200, 302)
        with c.session_transaction(base_url=base) as s:
            token = s.get("csrf_token")
        if token:
            r = c.post("/login", base_url=base, data={
                "csrf_token": token, "username": "admin", "password": "SenhaForte123!"})
            assert r.status_code == 302 and "/login" not in r.headers["Location"]
        with c.session_transaction(base_url=base) as s:
            assert s["user_id"]
    assert c.get_cookie("__Host-cg_sessao", domain="192.168.1.10")
    assert c.get_cookie("session", domain="192.168.1.10")


def test_sair_pelo_https_apaga_o_cookie_seguro(aplicacao):
    c = aplicacao.test_client()
    base = "https://192.168.1.10:8443"
    c.get("/login", base_url=base)
    with c.session_transaction(base_url=base) as s:
        token = s["csrf_token"]
    c.post("/login", base_url=base, data={
        "csrf_token": token, "username": "admin", "password": "SenhaForte123!"})
    assert c.get_cookie("__Host-cg_sessao", domain="192.168.1.10")
    with c.session_transaction(base_url=base) as s:
        token = s["csrf_token"]
    c.post("/logout", base_url=base, data={"csrf_token": token})
    with c.session_transaction(base_url=base) as s:
        assert "user_id" not in s


@pytest.mark.parametrize("ligado", ["0", "1"])
def test_o_arranque_do_servidor(aplicacao, monkeypatch, ligado):
    """O `main()` de verdade, sem abrir porta nem sair para a rede."""
    import ajuda
    import app as APP
    import wa_vigia
    servido = {}
    for alvo, nome in ((wa_vigia, "iniciar"), (APP.ATUGH, "iniciar_vigia"),
                       (ajuda, "fotografar")):
        monkeypatch.setattr(alvo, nome, lambda *a, **k: None)
    monkeypatch.setattr("recursos_da_maquina.reservar", lambda: None)
    monkeypatch.setattr("recursos_da_maquina.linha_do_arranque", lambda _r: "")
    monkeypatch.setattr("reserva_chaves.iniciar_vigia", lambda *a, **k: None)

    class SemDescoberta:
        def __init__(self, *a, **k):
            pass

        def start(self):
            pass

    monkeypatch.setattr(APP, "DiscoveryResponder", SemDescoberta)
    monkeypatch.setattr(APP, "create_app", lambda: aplicacao)
    monkeypatch.setattr(APP, "serve", lambda alvo, **k: servido.update(k, alvo=alvo))
    monkeypatch.setattr(FRENTE, "montar", lambda *a, **k: {
        "aplicacao": "marcada", "sockets": ["publico", "interno"], "porta": k["porta_https"]})
    monkeypatch.setattr("sys.argv", ["app.py", "--service"])
    aplicacao.extensions["db"].set_settings({"https_enabled": ligado})
    APP.main()
    if ligado == "1":
        assert servido["alvo"] == "marcada" and servido["sockets"] == ["publico", "interno"]
    else:
        assert servido["alvo"] is aplicacao and servido["port"] == 8765
