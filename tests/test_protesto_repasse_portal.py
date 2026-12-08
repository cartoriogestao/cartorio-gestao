"""
Testes do robô que emite o boleto de repasse no portal da CRA (29/10/2026).

Ordem do oficial: «as guias, configure para a automação emitir. Posso colocar
as senhas no cofre pra entrar.»

NADA AQUI FALA COM O PORTAL. As páginas são sintéticas, no formato que o
portal tem: o formulário de entrada foi lido numa visita anônima em
29/10/2026 (campos `login`, `senha`, `NTISPOSTBACK`, botão `confirmar`, sem
CAPTCHA); a página dos boletos segue o que o coordenador leu, só lendo (as
três listas e o botão «GERAR BOLETO»). O PDF é gerado aqui, com uma linha
digitável montada pela regra FEBRABAN.

O QUE ELES CONFEREM
      - entrar pelo formulário, sem a senha ir ao rastro nem ao log;
      - CAPTCHA no login PARA o robô, sem enviar nada — e vira «emita à mão»;
      - as três listas se leem pelo título de cada uma;
      - com «pode agir»: confere o pendente contra os pagamentos da casa,
        abre a tela «Gerar boleto» (a vista em 04/12/2026), envia a data do
        retorno e o «OK» uma vez, confirma pela lista relida, baixa o PDF,
        confere a linha digitável e a soma do retorno, registra a guia com o
        nosso número e o PDF anexado, e lança a despesa AGUARDANDO a
        autorização do oficial;
      - valor da casa que não bate, «aguardando remessa» ou boleto do retorno
        já na lista: NÃO gera, e avisa;
      - tela «Gerar boleto» diferente da vista: nada se envia;
      - sem «pode agir»: entra, lê, diz se geraria e por quê, e não clica nem
        grava;
      - boleto gerado à mão com valor que não bate é ERRO, e a guia não se
        registra;
      - gerou e não confirmou: a marca fica, e a rodada seguinte NÃO gera de
        novo;
      - o boleto que o portal mostra «PAGO» concilia a guia;
      - cofre trancado e sandbox são AVISO, sem entrar no portal;
      - o robô nunca paga, e está no catálogo da automação.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.parse
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import cra_portal as CRA                         # noqa: E402
import protesto as PT                            # noqa: E402
import protesto_repasse as REP                   # noqa: E402
import protesto_repasse_portal as PRP            # noqa: E402
from bd_nativo import banco as nativo            # noqa: E402

BASE = CRA.URL_DO_PORTAL
USUARIO = "robo.teste"
SENHA_DE_TESTE = "senha-de-teste-7781"
NOSSO = "000000000123"
CONTA = "Banco de Teste"
CPF = "00000000191"                 # da lista de fictícios
CNPJ = "00000001000055"             # da lista de fictícios
SV = {"unit_name": "SERVENTIA DE TESTE", "serventia_titular": "TABELIÃO DE TESTE",
      "serventia_titulo": "Tabelião", "ri_cns": "000000",
      "ri_cidade": "Cidade Exemplo", "ri_uf": "MA"}
EXTENSO = "vinte e um dias do mês de outubro do ano de dois mil e vinte e seis"
VENCIMENTO = date(2026, 11, 3)


# ------------------------------------------------------------ a linha digitável


def _mod10(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        p = int(d) * peso
        soma += p // 10 + p % 10
        peso = 1 if peso == 2 else 2
    return (10 - soma % 10) % 10


def _mod11(numero: str) -> int:
    soma, peso = 0, 2
    for d in reversed(numero):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    dv = 11 - soma % 11
    return 1 if dv in (0, 10, 11) else dv


def linha_digitavel(valor_centavos: int, vencimento: date = VENCIMENTO) -> str:
    """A linha FORMATADA, como o boleto imprime."""
    fator = (vencimento - date(2025, 2, 22)).days + 1000
    livre = "0000001234567890123456789"
    meio = f"{fator:04d}{valor_centavos:010d}{livre}"
    dv = _mod11("0019" + meio)
    barras = "0019" + str(dv) + meio
    c1 = barras[0:4] + barras[19:24]
    c1 += str(_mod10(c1))
    c2 = barras[24:34]
    c2 += str(_mod10(c2))
    c3 = barras[34:44]
    c3 += str(_mod10(c3))
    return (f"{c1[:5]}.{c1[5:]} {c2[:5]}.{c2[5:]} {c3[:5]}.{c3[5:]} "
            f"{barras[4]} {barras[5:19]}")


def pdf_do_boleto(*, valor: str = "200,00", centavos: int = 20000,
                  linha: str | None = None) -> bytes:
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    pagina = doc.new_page()
    y = 72
    for texto in ("Beneficiario: INSTITUTO DE TESTE", f"Nosso Numero {NOSSO}",
                  f"Vencimento {VENCIMENTO.strftime('%d/%m/%Y')}",
                  f"Valor do Documento {valor}", linha or linha_digitavel(centavos)):
        pagina.insert_text((72, y), texto)
        y += 20
    return doc.tobytes()


# ------------------------------------------------------------ o portal falso

LOGIN = """<html><body>
<form method="post" enctype="multipart/form-data" accept-charset="utf-8">
<input type="hidden" name="NTISPOSTBACK" value="1" />
<input type="hidden" name="NTSUPERIORREF" id="NTSUPERIORREF" value="" />
<input id="login" name="login" placeholder="Usuário" type="text">
<input id="senha" name="senha" placeholder="Senha" type="password">
{desafio}
<button type="submit" id="confirmar" name="confirmar">Enviar</button>
</form><a href="https://exemplo.invalid/ajuda">Ajuda</a></body></html>"""

INICIO = """<html><body><ul class="menu">
<li><a href="admin.php?acao=UmV0b3Jubw==">Retorno</a>
<ul><li><a href="admin.php?acao=Qm9sZXRvcw==">Boletos de repasse</a></li></ul></li>
<li><a href="admin.php?acao=U2Fpcg==">Sair</a></li></ul></body></html>"""


TELA_GERAR = """<html><head><title>Gerar boleto - CRA</title></head><body>
<div class="portlet"><div class="caption">Gerar boleto</div>
<form method="post" enctype="multipart/form-data">
<input type="hidden" name="NTISPOSTBACK" value="1">
<input type="hidden" name="NTSUPERIORREF" id="NTSUPERIORREF" value="ref-de-teste">
<label>Retorno</label>
<input type="text" class="date-pick form-control" id="data" name="data" required>
<button type="submit" id="confirmar" name="confirmar" class="confirmar-step">OK</button>
<button type="button" id="cancelar" name="cancelar"
 onclick="window.location='?acao=Qm9sZXRvcw=='">CANCELAR</button>
</form></div></body></html>"""
"""A tela «Gerar boleto» como o portal a mostrou em 04/12/2026, sem os dados."""


def _linha_do_boleto(b: dict) -> str:
    return (f"<tr><td>{CONTA}</td><td>29/10/2026 09:45</td><td>26/10/2026</td>"
            f"<td>{b['nosso']}</td><td>{b['repasse']}</td><td>0,00</td>"
            f"<td>{b['valor']}</td><td>{b['situacao']}</td>"
            f"<td><a href=\"admin.php?acao=cGRm{b['nosso']}\" title=\"Imprimir boleto\">"
            f"<i class=\"fa fa-print\"></i></a></td></tr>")


def _periodo(desde: str, ate: str) -> str:
    return (f'<input type="text" name="filtroDataInicial" value="{desde}">'
            f'<input type="text" name="filtroDataFinal" value="{ate}">'
            f'<button type="submit" name="confirmar">OK</button>')


HOJE_NO_PORTAL = ("29/10/2026", "29/10/2026")


def pagina_dos_boletos(boletos: list[dict], pendentes: list[dict],
                       periodo: tuple[str, str] = HOJE_NO_PORTAL) -> str:
    cab = ("<tr><th>Conta</th><th>Geração</th><th>Retorno</th><th>Nosso número</th>"
           "<th>Repasse</th><th>Taxa</th><th>Valor</th><th>Situação</th><th></th></tr>")
    pend = "".join(f"<tr><td>{CONTA}</td><td>26/10/2026</td><td>{p['repasse']}</td>"
                   f"<td>PENDENTE</td></tr>" for p in pendentes) or (
        "<tr><td colspan=4>Não existem resultados para o filtro informado.</td></tr>")
    return f"""<html><body><form method="post" enctype="multipart/form-data">
<input type="hidden" name="NTISPOSTBACK" value="1">{_periodo(*periodo)}
<label>Conta <select name="conta"><option value="7">{CONTA}</option></select></label>
<div class="portlet"><div class="caption">Boletos</div>
<table><thead>{cab}</thead><tbody>{"".join(_linha_do_boleto(b) for b in boletos)}</tbody></table></div>
<div class="portlet"><div class="caption">Boletos pendentes de geração</div>
<table><thead><tr><th>Conta</th><th>Movimento</th><th>Repasse</th><th>Situação</th></tr></thead>
<tbody>{pend}</tbody></table>
<button type="submit" name="gerar_boleto" value="1">GERAR BOLETO</button></div>
<div class="portlet"><div class="caption">Boletos excluídos</div>
<table><thead>{cab}</thead><tbody></tbody></table></div>
</form></body></html>"""


def pagina_real(boletos: list[dict], periodo: tuple[str, str] = HOJE_NO_PORTAL,
                conta: str = CONTA) -> str:
    """A estrutura da página como o portal a mostra (vista em 01/12/2026), com
    dados fictícios: os pendentes chegam depois, pelo script."""
    cab = "".join(f"<th>{t}</th>" for t in ("Conta", "Geração", "Retorno", "Nosso número",
                                            "Repasse", "Taxa", "Valor", "Situação", ""))
    exc = "".join(f"<th>{t}</th>" for t in ("Conta", "Geração", "Vencimento", "Retorno",
                                            "Nosso número", "Repasse", "Taxa", "Valor",
                                            "Ações"))
    icones = (("Ver retornos", "UkVU", "fa-eye"), ("Boleto", "Qk9M", "fa-print"),
              ("Detalhamento do repasse - Sintético", "U0lO", "fa-file-pdf-o"),
              ("Detalhamento do repasse - Analitico", "QU5B", "fa-file-pdf-o"))
    linhas = "".join(
        f"<tr><td>{conta}</td><td>29/10/2026 - 09:45</td>"
        f"<td>{b.get('retorno', '26/10/2026')}</td><td>{b['nosso']}</td><td>{b['repasse']}</td><td>0,00</td><td>{b['valor']}</td>"
        f"<td><span class='label'>{b['situacao']}</span></td><td>"
        + "".join(f"<a title=\"{r}\" href=\"?acao={t}{b['nosso']}\" target=\"_blank\">"
                  f"<i class=\"fa fa-lg {i}\"></i></a>" for r, t, i in icones)
        + "</td></tr>" for b in boletos)
    return f"""<html><head><title>Boletos de repasse - CRA</title></head><body>
<form method="post"><input type="hidden" name="NTISPOSTBACK" value="1">
<div class="portlet"><div class="portlet-title"><h3>Boletos de repasse</h3>
{_periodo(*periodo)}<select name="filtroContacra"><option value=""></option>
<option value="7">{CONTA}</option></select>
<a class="btn" title="Gerar boleto" href="?acao=Q0FEQVNUUk8=">GERAR BOLETO</a></div>
<div class="portlet-body"><div class="table-scrollable"><table id="tabela_boletos_repasse">
<thead><tr>{cab}</tr></thead><tbody>{linhas}</tbody></table></div></div></div>
<div class="portlet light bordered"><div class="portlet-body">
<table id="table_movimento_pendencia_repasse"><thead><tr><th>Conta</th><th>Movimento</th>
<th>Repasse</th><th>Situação</th><th></th></tr></thead></table></div></div>
<div class="portlet light bordered"><div class="portlet-body">
<table><thead><tr>{exc}</tr></thead><tbody><tr><td>{CONTA}</td><td>28/10/2026 - 09:00</td>
<td>03/11/2026</td><td>26/10/2026</td><td>000000000999</td><td>1,00</td><td>0,00</td>
<td>1,00</td><td></td></tr></tbody></table></div></div>
<div id="exclusao-boleto" class="modal"><h4>Exclusão do boleto</h4>
<input type="hidden" name="boleto" value=""><textarea name="justificativa"></textarea>
<input type="file" name="imagem_justificativa_exclusao">
<button type="submit" name="confirmar_exclusao">Confirmar</button></div></form>
<script src="/cra/site/js/CraVisaoCartorioListaBoleto.js?v=1"></script></body></html>"""


MENSAGENS = """<html><head><title>CRA</title></head><body><ul><li>
<a href="admin.php?acao=Qm9sZXRvcw==">Boletos de repasse</a></li></ul>
<h3>Receber mensagens</h3><table><thead><tr><th>Data</th><th>Assunto</th><th>De</th></tr>
</thead><tbody><tr><td>27/11/2026</td><td>Aviso</td><td>X</td></tr></tbody></table>
</body></html>"""


class _Resposta:
    def __init__(self, url: str, corpo: bytes, tipo: str = "text/html; charset=UTF-8",
                 status: int = 200):
        self.url, self.corpo, self.status = url, corpo, status
        self.headers = {"Content-Type": tipo}

    def read(self, _n: int = -1) -> bytes:
        return self.corpo

    def geturl(self) -> str:
        return self.url

    def getcode(self) -> int:
        return self.status


class PortalFalso:
    """O portal, em memória. Guarda cada pedido; nenhum sai para a rede."""

    def __init__(self, *, captcha: bool = False, gera: bool = True,
                 repasse: str = "200,00", pdf: bytes = b"", real: bool = False,
                 lista: str | None = None, mensagem: bool = False,
                 ignora_periodo: bool = False, fila: list[dict] | None = None,
                 tela_gerar: str = TELA_GERAR, resposta_ok: str | None = None,
                 valor_gerado: str | None = None, retorno_gerado: str | None = None,
                 consome: bool = True, status_ok: int = 200,
                 conta_na_tabela: str = CONTA):
        self.real, self.lista, self.mensagem = real, lista, mensagem
        self.fila = list(fila or [])
        self.tela_gerar, self.resposta_ok = tela_gerar, resposta_ok
        self.valor_gerado, self.retorno_gerado = valor_gerado, retorno_gerado
        self.consome = consome
        self.status_ok, self.conta_na_tabela = status_ok, conta_na_tabela
        self.ignora_periodo = ignora_periodo
        self.periodo = HOJE_NO_PORTAL
        self.captcha, self.gera, self.pdf = captcha, gera, pdf
        self.logado = False
        self.pedidos: list[tuple[str, str, bytes]] = []
        self.boletos: list[dict] = []
        self.pendentes: list[dict] = [{"repasse": repasse}]

    def html(self, texto: str, url: str = BASE) -> _Resposta:
        return _Resposta(url, texto.encode("utf-8"))

    def posts_da_consulta(self) -> list[list[str]]:
        return [[n.decode() for n in re.findall(rb'name="([^"]+)"', c)]
                for m, _, c in self.pedidos if m == "POST" and b"filtroData" in c]

    def boletos_da_pagina(self) -> str:
        if self.real:
            return pagina_real(self.boletos, self.periodo, self.conta_na_tabela)
        return pagina_dos_boletos(self.boletos, self.pendentes, self.periodo)

    def __call__(self, pedido, timeout=None):
        url, metodo = pedido.full_url, pedido.get_method()
        corpo = pedido.data or b""
        self.pedidos.append((metodo, url, corpo))
        consulta = urllib.parse.urlsplit(url).query
        if metodo == "POST" and b'name="senha"' in corpo:
            self.logado = SENHA_DE_TESTE.encode() in corpo
            return self.html(INICIO if self.logado else LOGIN.format(desafio=""))
        if not self.logado:
            desafio = '<div class="g-recaptcha" data-sitekey="x"></div>' if self.captcha else ""
            return self.html(LOGIN.format(desafio=desafio))
        if metodo == "POST" and b'name="gerar_boleto"' in corpo:
            if self.gera and self.pendentes:
                p = self.pendentes.pop(0)
                self.boletos.append({"nosso": NOSSO, "repasse": p["repasse"],
                                     "valor": p["repasse"],
                                     "situacao": "AGUARDANDO PAGAMENTO"})
            return self.html(self.boletos_da_pagina(), url)
        if metodo == "POST" and b'name="data"' in corpo:
            achado = re.search(rb'name="data"\r\n\r\n([\d/]+)', corpo)
            dia = CRA.data_iso(achado.group(1).decode()) if achado else None
            linha = next((x for x in self.fila
                          if CRA._dia_da_lista(x["dataMovimento"]) == dia), None)
            if self.gera and linha is not None:
                if self.consome:
                    self.fila.remove(linha)
                valor = self.valor_gerado or linha["valor"]
                self.boletos.append({"nosso": NOSSO, "repasse": valor, "valor": valor,
                                     "situacao": "AGUARDANDO PAGAMENTO",
                                     "retorno": (self.retorno_gerado
                                                 or achado.group(1).decode())})
            if self.status_ok >= 400:
                return _Resposta(url, b"erro interno", status=self.status_ok)
            return self.html(self.resposta_ok if self.resposta_ok is not None
                             else self.boletos_da_pagina(), url)
        if metodo == "GET" and "acao=Q0FEQVNUUk8" in consulta:
            return self.html(self.tela_gerar, url)
        if metodo == "POST" and b'name="filtroDataInicial"' in corpo:
            if not self.ignora_periodo:
                datas = re.findall(rb'name="filtroData(?:Inicial|Final)"\r\n\r\n([\d/]+)',
                                   corpo)
                self.periodo = tuple(d.decode() for d in datas)
            return self.html(self.boletos_da_pagina(), url)
        if "acao=Qm9sZXRvcw" in consulta:
            self.periodo = HOJE_NO_PORTAL
            return self.html(MENSAGENS if self.mensagem else self.boletos_da_pagina(), url)
        if "CraAjaxCartorioListaBoleto.php" in url:
            return _Resposta(url, (json.dumps({"data": self.fila}) if self.lista is None
                                    else self.lista).encode("utf-8"))
        if "acao=cGRm" in consulta or "acao=Qk9M" in consulta:
            return _Resposta(url, self.pdf, "application/pdf")
        return self.html(INICIO, url)

    def posts_de_geracao(self) -> int:
        return len(self.envios_de_geracao())

    def envios_de_geracao(self) -> list[bytes]:
        return [c for m, _, c in self.pedidos
                if m == "POST" and (b'name="gerar_boleto"' in c or b'name="data"' in c)]

    def abriu_a_tela_de_geracao(self) -> bool:
        return any("Q0FEQVNUUk8" in u for _, u, _ in self.pedidos)


# ------------------------------------------------------------ o portal, sozinho


def test_entrar_pelo_formulario_sem_a_senha_no_rastro():
    portal = PortalFalso()
    nav = CRA.Navegador(abrir=portal)
    pagina = CRA.entrar(nav, USUARIO, SENHA_DE_TESTE)
    assert CRA.esta_dentro(pagina)
    [(_, _, corpo)] = [p for p in portal.pedidos if p[0] == "POST"]
    for campo in (b'name="NTISPOSTBACK"', b'name="confirmar"', b'name="login"'):
        assert campo in corpo
    assert SENHA_DE_TESTE not in json.dumps(nav.passos)


def test_captcha_no_login_para_sem_enviar_nada():
    portal = PortalFalso(captcha=True)
    with pytest.raises(CRA.DesafioNoLogin, match="não contorna"):
        CRA.entrar(CRA.Navegador(abrir=portal), USUARIO, SENHA_DE_TESTE)
    assert [m for m, _, _ in portal.pedidos] == ["GET"]


def test_senha_errada_e_recusa_sem_tentar_de_novo():
    portal = PortalFalso()
    with pytest.raises(CRA.LoginRecusado):
        CRA.entrar(CRA.Navegador(abrir=portal), USUARIO, "outra-senha")
    assert sum(1 for m, _, _ in portal.pedidos if m == "POST") == 1


def test_o_portal_so_se_abre_por_https():
    with pytest.raises(CRA.PortalError, match="https"):
        CRA.Navegador(abrir=PortalFalso()).abrir("http://crama.crabr.com.br/x")


def test_as_tres_listas_se_leem_pelo_titulo():
    pagina = CRA.Pagina(BASE, 200, "text/html", pagina_dos_boletos(
        [{"nosso": NOSSO, "repasse": "4.321,09", "valor": "4.321,09",
          "situacao": "AGUARDANDO PAGAMENTO"}], [{"repasse": "10,00"}]).encode())
    q = CRA.ler_boletos(pagina)
    [b] = q[CRA.BOLETOS]
    assert (b["nosso_numero"], b["repasse_centavos"], b["retorno_em"]) == (
        NOSSO, 432109, "2026-10-26")
    assert CRA.em_aberto(b) and not CRA.pago(b)
    assert CRA.pago({"situacao_norm": "pago"})
    assert [p["repasse_centavos"] for p in q[CRA.PENDENTES]] == [1000]
    assert q[CRA.EXCLUIDOS] == []
    assert CRA.link_do_pdf(b).endswith("acao=cGRm" + NOSSO)


# ------------------------------------------------------------ a tela de verdade

DE, ATE = date(2026, 7, 31), date(2026, 10, 29)


def _linha_da_lista(**troca) -> dict:
    return {"apresentanteNome": "", "contaCraNome": CONTA, "dataMovimento": "2026-10-26",
            "valor": "200,00", "registroViaRemessa": "0", "idCartorio": "1",
            "idApresentante": "", **troca}


def _quadro(portal: PortalFalso) -> dict:
    nav = CRA.Navegador(abrir=portal)
    inicio = CRA.entrar(nav, USUARIO, SENHA_DE_TESTE)
    return CRA.ler_quadro(nav, CRA.abrir_boletos_de_repasse(nav, inicio, desde=DE, ate=ATE))


def test_o_periodo_vai_preenchido_e_so_consulta():
    portal = PortalFalso(real=True)
    _quadro(portal)
    assert portal.periodo == ("31/07/2026", "29/10/2026")
    [campos] = portal.posts_da_consulta()
    assert sorted(campos) == ["NTISPOSTBACK", "confirmar", "filtroContacra",
                              "filtroDataFinal", "filtroDataInicial"]
    assert not any("Q0FEQVNUUk8" in u or "gerarBoleto" in u for _, u, _ in portal.pedidos)


def test_periodo_que_o_portal_nao_aplica_e_recusa():
    with pytest.raises(CRA.PaginaDesconhecida, match="não aplicou o período"):
        _quadro(PortalFalso(real=True, ignora_periodo=True))


def test_mensagem_por_ler_se_diz_pelo_nome():
    with pytest.raises(CRA.MensagemPorLer, match="confirme a leitura"):
        _quadro(PortalFalso(real=True, mensagem=True))


def test_os_pendentes_vem_da_lista_do_script():
    lista = json.dumps({"data": [_linha_da_lista(), _linha_da_lista(
        dataMovimento="27/10/2026", valor="4321.09", registroViaRemessa="1")]})
    portal = PortalFalso(real=True, lista=lista)
    q = _quadro(portal)
    assert [(p["conta"], p["movimento_em"], p["repasse_centavos"], p["aguarda_remessa"])
            for p in q[CRA.PENDENTES]] == [(CONTA, "2026-10-26", 20000, False),
                                           (CONTA, "2026-10-27", 432109, True)]
    [(metodo, url, _)] = [p for p in portal.pedidos if "CraAjax" in p[1]]
    assert metodo == "GET"
    assert url == ("https://crama.crabr.com.br/cra/site/"
                   "CraAjaxCartorioListaBoleto.php?funcao=dataTable")


@pytest.mark.parametrize("lista", [
    LOGIN, "", "[]", '{"data": [], "error": "falhou"}', '{"data": null}', '{"erro": 1}', '{"data": [1]}',
    json.dumps({"data": [{"contaCraNome": CONTA}]}),
    json.dumps({"data": [{"contaCraNome": CONTA, "dataMovimento": "2026-10-26",
                          "valor": "4.321"}]}),
    json.dumps({"data": [{"contaCraNome": CONTA, "dataMovimento": "2026-13-26",
                          "valor": "1,00"}]}),
])
def test_lista_que_nao_se_entende_e_recusa_e_nao_vazio(lista):
    with pytest.raises(CRA.PaginaDesconhecida, match="não dá para dizer"):
        _quadro(PortalFalso(real=True, lista=lista))


def test_tabela_vazia_sem_a_lista_do_script_e_recusa():
    html = pagina_real([]).replace("table_movimento_pendencia_repasse", "outra").replace(
        "CraVisaoCartorioListaBoleto", "Outro")
    pagina = CRA.Pagina(BASE, 200, "text/html; charset=utf-8", html.encode())
    with pytest.raises(CRA.PaginaDesconhecida, match="de onde vem a lista"):
        CRA.ler_quadro(CRA.Navegador(abrir=PortalFalso()), pagina)


def test_lista_que_responde_erro_http_e_recusa():
    with pytest.raises(CRA.PaginaDesconhecida, match="HTTP 500"):
        CRA._ler_lista_de_pendentes(CRA.Pagina(BASE, 500, "text/html", b'{"data":[]}'))


def test_carregando_nao_e_resposta_da_lista():
    html = pagina_dos_boletos([], []).replace(
        "Não existem resultados para o filtro informado.", "Carregando...")
    pagina = CRA.Pagina(BASE, 200, "text/html; charset=utf-8", html.encode())
    with pytest.raises(CRA.PaginaDesconhecida, match="de onde vem a lista"):
        CRA.ler_quadro(CRA.Navegador(abrir=PortalFalso()), pagina)


def test_sem_a_tabela_dos_boletos_e_recusa_e_nao_vazio():
    html = re.sub(r'<table id="tabela_boletos_repasse">.*?</table>', "", pagina_real([]),
                  flags=re.S)
    pagina = CRA.Pagina(BASE, 200, "text/html; charset=utf-8", html.encode())
    with pytest.raises(CRA.PaginaDesconhecida, match="não tem as listas"):
        CRA.ler_boletos(pagina)


def _pagina_real(html: str | None = None) -> CRA.Pagina:
    return CRA.Pagina(BASE, 200, "text/html; charset=utf-8",
                      (html or pagina_real([])).encode())


def test_a_tela_de_geracao_se_abre_por_get_e_so_pede_o_retorno():
    portal = PortalFalso(real=True)
    portal.logado = True
    tela = CRA.abrir_tela_de_geracao(CRA.Navegador(abrir=portal), _pagina_real())
    assert [(m, "Q0FEQVNUUk8" in u) for m, u, _ in portal.pedidos] == [("GET", True)]
    assert [n for n, _ in tela.campos] == ["NTISPOSTBACK", "NTSUPERIORREF", "data"]
    assert tela.metodo == "POST"


def test_a_geracao_vai_com_a_data_do_retorno_e_o_ok_e_mais_nada():
    portal = PortalFalso(real=True, fila=[_linha_da_lista()])
    portal.logado = True
    nav = CRA.Navegador(abrir=portal)
    tela = CRA.abrir_tela_de_geracao(nav, _pagina_real())
    CRA.enviar_geracao(nav, tela, retorno=date(2026, 10, 26))
    [corpo] = portal.envios_de_geracao()
    assert re.findall(rb'name="([^"]+)"', corpo) == [
        b"NTISPOSTBACK", b"NTSUPERIORREF", b"data", b"confirmar"]
    assert b'name="data"\r\n\r\n26/10/2026\r\n' in corpo
    assert b"ref-de-teste" in corpo
    assert [b["retorno"] for b in portal.boletos] == ["26/10/2026"]


@pytest.mark.parametrize("troca", [
    ('<label>Retorno</label>', '<select name="conta"><option>1</option></select>'),
    ('<label>Retorno</label>', '<textarea name="obs"></textarea>'),
    ('<label>Retorno</label>', '<input type="text" name="valor">'),
    ('<label>Retorno</label>', '<button type="submit" name="gerar_todos">Todos</button>'),
    ('name="data"', 'name="dataRetorno"'),
    ('method="post"', 'method="get"'),
])
def test_tela_de_geracao_diferente_da_vista_nada_se_envia(troca):
    portal = PortalFalso(real=True, tela_gerar=TELA_GERAR.replace(*troca),
                         fila=[_linha_da_lista()])
    portal.logado = True
    nav = CRA.Navegador(abrir=portal)
    with pytest.raises(CRA.PaginaDesconhecida):
        tela = CRA.abrir_tela_de_geracao(nav, _pagina_real())
        CRA.enviar_geracao(nav, tela, retorno=date(2026, 10, 26))
    assert portal.envios_de_geracao() == []


def test_a_tela_que_volta_depois_do_ok_se_reconhece():
    assert CRA.tela_de_geracao_voltou(CRA.Pagina(BASE, 200, "text/html",
                                                 TELA_GERAR.encode()))
    assert not CRA.tela_de_geracao_voltou(_pagina_real())


def test_o_pdf_e_o_boleto_e_nao_o_detalhamento():
    portal = PortalFalso(real=True)
    portal.boletos = [{"nosso": NOSSO, "repasse": "10,00", "valor": "10,00",
                       "situacao": "PAGO"}]
    [b] = _quadro(portal)[CRA.BOLETOS]
    assert CRA.link_do_pdf(b).endswith("acao=Qk9M" + NOSSO)
    assert CRA.pago(b) and not CRA.em_aberto(b)
    so_detalhe = dict(b, links=[k for k in b["links"] if "Qk9M" not in k["href"]])
    assert CRA.link_do_pdf(so_detalhe) is None
    excluir = {"texto": "excluir boleto", "rotulos": ["excluir boleto"], "href": "x"}
    assert CRA.link_do_pdf(dict(b, links=[excluir])) is None


def test_o_excluido_nao_se_le_como_boleto():
    q = _quadro(PortalFalso(real=True))
    assert q[CRA.BOLETOS] == []
    assert [b["nosso_numero"] for b in q[CRA.EXCLUIDOS]] == ["000000000999"]


def test_o_digito_p_do_nosso_numero_fica():
    assert CRA.nosso_numero("0000000123-P") == "0000000123P"
    assert CRA.nosso_numero("09/0000000123-4") == "0900000001234"
    assert CRA.nosso_numero("(Bradesco,") == ""
    portal = PortalFalso(real=True)
    portal.boletos = [{"nosso": "00000000123P", "repasse": "10,00", "valor": "10,00",
                       "situacao": "PAGO"}]
    [b] = _quadro(portal)[CRA.BOLETOS]
    assert b["nosso_numero"] == "00000000123P"


def test_a_guia_se_acha_com_ou_sem_o_p():
    g = {"id": 1}
    for gravado in ("00000000123", "00000000123P"):
        for lido in ("00000000123", "00000000123P"):
            assert PRP.guia_do_boleto({gravado: g}, lido) is g
    assert PRP.guia_do_boleto({"00000000124": g}, "00000000123P") is None


def test_dois_gerar_boleto_diferentes_o_robo_nao_escolhe():
    html = pagina_real([]).replace(
        "</form>", '<a href="?acao=T1VUUk8=">Gerar boleto</a></form>')
    portal = PortalFalso(real=True)
    with pytest.raises(CRA.PaginaDesconhecida, match="não escolhe"):
        CRA.abrir_tela_de_geracao(CRA.Navegador(abrir=portal), _pagina_real(html))
    assert portal.pedidos == []


def test_o_pdf_se_le_pela_linha_digitavel_e_a_errada_e_recusada():
    lido = CRA.ler_boleto_pdf(pdf_do_boleto())
    assert lido["valor_centavos"] == 20000
    assert VENCIMENTO.isoformat() in lido["vencimentos"]
    assert lido["nosso_numero"].endswith("123")
    errada = linha_digitavel(20000)
    errada = errada[:2] + ("1" if errada[2] != "1" else "2") + errada[3:]
    with pytest.raises(CRA.PortalError, match="não confere"):
        CRA.ler_boleto_pdf(pdf_do_boleto(linha=errada))


def pdf_no_leiaute_da_cra(*, centavos: int = 20000) -> bytes:
    """O texto na ordem em que o PDF real da CRA-MA sai (visto em 02/12/2026),
    com dados fictícios: a data da impressão encosta no nosso número, que vem
    como carteira/número-dígito, e o cabeçalho do cedente vem antes do nome."""
    pymupdf = pytest.importorskip("pymupdf")
    doc = pymupdf.open()
    pagina = doc.new_page()
    y = 72
    for texto in ("Local de pagamento Vencimento",
                  "Pagável preferencialmente nas agências do Banco de Teste "
                  + VENCIMENTO.strftime("%d/%m/%Y"),
                  "Cedente Agência/Código do cedente Espécie Quantidade Nosso número",
                  "(IEPTB-XX) INSTITUTO DE TESTE DE PROTESTO 1234-5 / 0012345-6",
                  "Data do documento Espécie doc. Aceite Data do processamento Nosso número",
                  "02/12/2026 00000012345 DS N 02/12/2026 09/00000012345-4",
                  "Valor documento 200,00",
                  linha_digitavel(centavos)):
        pagina.insert_text((72, y), texto)
        y += 20
    return doc.tobytes()


def test_o_pdf_no_leiaute_real_le_o_nosso_numero_sem_a_data_e_o_nome_do_cedente():
    lido = CRA.ler_boleto_pdf(pdf_no_leiaute_da_cra())
    assert lido["nosso_numero"] == "000000123454"
    assert lido["beneficiario"] == "(IEPTB-XX) INSTITUTO DE TESTE DE PROTESTO"
    assert lido["vencimento_impresso"] == VENCIMENTO.isoformat()
    # A lista do portal mostra o número com o dígito, sem um zero à esquerda: confere.
    boleto = {"nosso_numero": "00000123454", "valor_centavos": 20000,
              "repasse_centavos": 20000, "taxa_centavos": 0}
    PRP._conferir_pdf(boleto, lido)


def test_o_nosso_numero_com_digito_p_fica_com_o_p():
    norm = CRA.normalizar("Nosso número 02/12/2026 09/00000004321-P")
    assert CRA._nosso_numero_do_pdf(norm) == "00000004321P"


# ------------------------------------------------------------ o robô, com o banco


def _pago_da_cra(db, *, saldo: str = "200.00", chave: str = "CRAB:1") -> dict:
    d = {"especie": "DMI", "numero_titulo": chave.replace(":", "/"),
         "data_emissao": "2026-07-21", "data_vencimento": "2026-09-05",
         "valor": saldo, "saldo": saldo, "praca_protesto": "CIDADE EXEMPLO",
         "tipo_moeda": "1", "tipo_protesto": "C", "motivo_protesto": "1",
         "apresentante_codigo": "999", "apresentante_nome": "BANCO FICTICIO",
         "cedente": {"nome": "CREDOR FICTICIO", "documento": CNPJ,
                     "cidade": "Cidade Exemplo", "uf": "MA"},
         "devedores": [{"nome": "DEVEDOR FICTICIO", "CPF": CPF,
                        "enderecos": [{"endereco": "Rua X", "bairro": "Centro",
                                       "cidade": "Cidade Exemplo", "uf": "MA"}]}]}
    quando = "2026-10-21T10:00:00"
    with db.transaction() as con:
        tid = PT.cadastrar_titulo(con, d, origem="CRA", origem_chave=chave, agora=quando)
        PT.lancar_apontamento(con, tid, sv=SV, agora=quando, data_extenso=EXTENSO)
        # A forma é incidental aqui, e não pode ser PIX: desde o PR #119 o PIX
        # só é pagamento com o crédito conferido (`pix_id`). Trocado na
        # integração de 29/10/2026.
        ato = PT.lancar_pagamento(con, tid, sv=SV, agora=quando, data_extenso=EXTENSO,
                                  forma_pagamento="TRANSFERENCIA")["ato_id"]
        rid = nativo(con).escrever(
            """INSERT INTO pt_retornos(tipo, apresentante_codigo, dia, nome_arquivo,
                   conteudo, gerado_em, cra_enviado_em)
               VALUES ('SDTBFORTP', '999', '2026-10-23', 'RTESTE.TXT',
                       'arquivo de teste', '2026-10-23T13:40:00',
                       '2026-10-23T13:50:00') RETURNING id""")[0]["id"]
        nativo(con).escrever("UPDATE pt_atos SET retorno_id=%s WHERE id=%s", (rid, ato))
    return {"titulo_id": tid, "ato_id": ato}


def _contexto(db, portal, tmp_path, *, pode_agir: bool = True, estado=None):
    return SimpleNamespace(
        db=db, agora=datetime(2026, 10, 29, 14, 30), pasta_dados=tmp_path,
        processo={"codigo": PRP.CODIGO, "pode_agir": pode_agir, "estado": estado or {},
                  "alterado_por": "mario"},
        navegador=CRA.Navegador(abrir=portal), setting=lambda chave, padrao="": "")


@pytest.fixture()
def robo(cg_casa, monkeypatch):
    monkeypatch.setattr(PRP, "_credencial",
                        lambda contexto: {"usuario": USUARIO, "senha": SENHA_DE_TESTE})
    import centrais_trava_sandbox as TRAVA
    monkeypatch.setattr(TRAVA, "e_sandbox", lambda: False)
    return cg_casa["db"]


def _guias(db):
    with db.connect() as con:
        return nativo(con).ler("SELECT * FROM pt_repasse_guias ORDER BY id")


def _fila(**troca) -> list[dict]:
    return [_linha_da_lista(**troca)]


def test_o_robo_gera_registra_a_guia_e_lanca_a_despesa_sem_pagar(robo, tmp_path):
    p = _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "AVISO", r["relato"]
    [corpo] = portal.envios_de_geracao()
    assert b'name="data"\r\n\r\n26/10/2026\r\n' in corpo
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {}
    assert [a["acao"] for a in r["acoes"]] == ["gerou o boleto no portal",
                                               "registrou a guia do boleto"]
    [g] = _guias(robo)
    assert (g["situacao"], g["identificador"]) == ("REGISTRADA", NOSSO)
    with robo.connect() as con:
        [anexo] = nativo(con).ler("SELECT * FROM attachments WHERE entity_type=%s "
                                  "AND entity_id=%s", ("pt_repasse_guias", g["id"]))
        [despesa] = nativo(con).ler("SELECT * FROM dp_despesas WHERE origem=%s",
                                    (PRP.ORIGEM_DA_DESPESA,))
        linha = REP.pendencias_do_repasse(con, hoje="2026-10-29")
    assert Path(anexo["stored_path"]).name == anexo["sha256"] + ".pdf"
    assert despesa["situacao"] == "AGUARDANDO_AUTORIZACAO"
    assert despesa["categoria"] == PRP.CATEGORIA_DA_DESPESA
    assert int(despesa["valor"]) == 20000
    assert [x["etapa"] for x in linha if x["ato_id"] == p["ato_id"]] == [
        REP.GUIA_REGISTRADA]
    assert "esperando o pagamento" in r["relato"]


def test_sem_pode_agir_o_robo_entra_le_e_nao_clica_nem_grava(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, pode_agir=False))
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    assert portal.posts_de_geracao() == 0 and not portal.abriu_a_tela_de_geracao()
    [achado] = r["achados"]
    assert (achado["tipo"], achado["confere"], achado["titulos"]) == (
        "PENDENTE_DE_GERACAO", True, 1)
    assert "não clicou nem gravou nada" in r["relato"]
    assert _guias(robo) == [] and r["estado"] is None


def test_sem_pode_agir_a_sombra_diz_por_que_nao_geraria(robo, tmp_path):
    _pago_da_cra(robo, saldo="150.00")
    portal = PortalFalso(real=True, fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, pode_agir=False))
    [achado] = r["achados"]
    assert achado["confere"] is False and "somam R$ 150,00" in achado["motivo"]
    assert portal.posts_de_geracao() == 0


def test_valor_da_casa_que_nao_bate_o_robo_nao_gera(robo, tmp_path):
    _pago_da_cra(robo, saldo="150.00")
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    assert [a["tipo"] for a in r["achados"]] == ["VALOR_NAO_CONFERE"]
    assert "não confere com o que a casa recebeu" in r["relato"]
    assert not portal.abriu_a_tela_de_geracao() and portal.posts_de_geracao() == 0
    assert r["estado"] is None and _guias(robo) == []


def test_sem_pagamento_na_casa_o_robo_nao_gera(robo, tmp_path):
    portal = PortalFalso(real=True, fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["tipo"] for a in r["achados"]] == ["VALOR_NAO_CONFERE"]
    assert portal.posts_de_geracao() == 0


def test_aguardando_remessa_o_robo_nao_gera(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, fila=_fila(registroViaRemessa="1"))
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["tipo"] for a in r["achados"]] == ["AGUARDA_REMESSA"]
    assert not portal.abriu_a_tela_de_geracao() and portal.posts_de_geracao() == 0


def test_com_boleto_do_retorno_na_lista_o_robo_nao_gera_outro(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    portal.boletos = [{"nosso": NOSSO, "repasse": "200,00", "valor": "200,00",
                       "situacao": "AGUARDANDO PAGAMENTO"}]
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "JA_HA_BOLETO_DO_RETORNO" in [a["tipo"] for a in r["achados"]]
    assert portal.posts_de_geracao() == 0


def test_tela_de_geracao_que_mudou_e_erro_e_nada_se_envia(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, fila=_fila(), tela_gerar=TELA_GERAR.replace(
        "<label>Retorno</label>", '<select name="conta"><option>1</option></select>'))
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "ERRO" and "Nada foi enviado" in r["relato"]
    assert portal.abriu_a_tela_de_geracao() and portal.posts_de_geracao() == 0
    # A marca foi gravada antes de abrir a tela e saiu: não houve clique.
    assert not (r["estado"] or {}).get(PRP.CHAVE_DO_ESTADO)


def test_o_boleto_gerado_a_mao_na_tela_real_vira_guia(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    portal.boletos = [{"nosso": NOSSO, "repasse": "200,00", "valor": "200,00",
                       "situacao": "AGUARDANDO PAGAMENTO"}]
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["acao"] for a in r["acoes"]] == ["registrou a guia do boleto"], r["relato"]
    [g] = _guias(robo)
    assert (g["situacao"], g["identificador"]) == ("REGISTRADA", NOSSO)


def test_a_rodada_olha_os_ultimos_90_dias(robo, tmp_path):
    portal = PortalFalso(real=True)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, pode_agir=False))
    assert r["situacao"] == "OK", r["relato"]
    assert portal.periodo == ("31/07/2026", "29/10/2026")


def test_guia_registrada_a_mao_e_paga_no_portal_pede_o_dia(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    portal.boletos = [{"nosso": NOSSO, "repasse": "200,00", "valor": "200,00",
                       "situacao": "AGUARDANDO PAGAMENTO"}]
    PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    with robo.transaction() as con:
        nativo(con).escrever("UPDATE dp_despesas SET origem='MANUAL' WHERE origem=%s",
                             (PRP.ORIGEM_DA_DESPESA,))
    portal.boletos[0]["situacao"] = "PAGO"
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["tipo"] for a in r["achados"]] == ["PAGO_SEM_DIA"]
    [g] = _guias(robo)
    assert g["situacao"] == "REGISTRADA" and g["paga_em"] is None


def test_mensagem_por_ler_e_aviso_e_nada_mais(robo, tmp_path):
    portal = PortalFalso(real=True, mensagem=True)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "AVISO"
    assert [a["tipo"] for a in r["achados"]] == ["MENSAGEM_POR_LER"]
    assert not any(m == "POST" and b"senha" not in c for m, _, c in portal.pedidos)


def test_boleto_a_mao_com_valor_que_nao_bate_e_erro_e_nao_se_registra(robo, tmp_path):
    _pago_da_cra(robo, saldo="150.00")
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    portal.boletos = [{"nosso": NOSSO, "repasse": "200,00", "valor": "200,00",
                       "situacao": "AGUARDANDO PAGAMENTO"}]
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "ERRO"
    assert "NÃO foi registrado" in r["relato"] and "somam R$ 150,00" in r["relato"]
    assert [g for g in _guias(robo) if g["situacao"] == "REGISTRADA"] == []


def test_gerou_e_nao_confirmou_a_rodada_seguinte_nao_gera_de_novo(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, gera=False, pdf=pdf_do_boleto(), fila=_fila())
    r1 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "não apareceu na lista" in r1["relato"]
    assert list(r1["estado"][PRP.CHAVE_DO_ESTADO]) == [f"{CRA.normalizar(CONTA)}|2026-10-26"]
    r2 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path,
                                             estado=r1["estado"]))
    assert portal.posts_de_geracao() == 1
    assert "não gera de novo sozinho" in r2["relato"]
    assert [a["tipo"] for a in r2["achados"]] == ["GERACAO_INCERTA"]


def test_a_marca_resolve_quando_o_boleto_aparece_depois(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, gera=False, pdf=pdf_do_boleto(), fila=_fila())
    r1 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    portal.fila = []
    portal.boletos = [{"nosso": NOSSO, "repasse": "200,00", "valor": "200,00",
                       "situacao": "AGUARDANDO PAGAMENTO"}]
    r2 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, estado=r1["estado"]))
    assert r2["estado"][PRP.CHAVE_DO_ESTADO] == {}
    assert [a["acao"] for a in r2["acoes"]] == ["registrou a guia do boleto"]


def test_a_marca_antiga_por_conta_ainda_impede_gerar(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, fila=_fila())
    estado = {PRP.CHAVE_DO_ESTADO: {CONTA: {"desde": "2026-10-28T14:30:00",
                                            "nossos_antes": []}}}
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, estado=estado))
    assert [a["tipo"] for a in r["achados"]] == ["GERACAO_INCERTA"]
    assert portal.posts_de_geracao() == 0


def test_o_portal_devolve_a_tela_e_a_marca_fica(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, gera=False, fila=_fila(), resposta_ok=TELA_GERAR)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "recusou a data ou pede mais um passo" in r["relato"]
    assert len(r["estado"][PRP.CHAVE_DO_ESTADO]) == 1
    assert portal.posts_de_geracao() == 1


def test_gerou_boleto_que_nao_bate_com_o_pedido_e_erro(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila(),
                         valor_gerado="210,00")
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "ERRO" and "não batem com o pedido" in r["relato"]
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {}
    assert portal.posts_de_geracao() == 1
    assert [g for g in _guias(robo) if g["situacao"] == "REGISTRADA"] == []


def test_boleto_de_outro_retorno_com_o_pendente_na_lista_a_marca_fica(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila(),
                         retorno_gerado="27/10/2026", consome=False)
    r1 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r1["situacao"] == "ERRO" and "não batem com o pedido" in r1["relato"]
    assert len(r1["estado"][PRP.CHAVE_DO_ESTADO]) == 1
    r2 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, estado=r1["estado"]))
    assert portal.posts_de_geracao() == 1
    assert "GERACAO_INCERTA" in [a["tipo"] for a in r2["achados"]]


def test_mesma_data_em_duas_contas_o_robo_nao_gera(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, fila=[_linha_da_lista(),
                                          _linha_da_lista(contaCraNome="Outra conta")])
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["tipo"] for a in r["achados"]] == ["RETORNO_EM_MAIS_DE_UM_PENDENTE"] * 2
    assert not portal.abriu_a_tela_de_geracao() and portal.posts_de_geracao() == 0


def test_marca_de_outra_conta_na_mesma_data_trava_a_data(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, fila=_fila())
    estado = {PRP.CHAVE_DO_ESTADO: {"outra conta|2026-10-26": {
        "desde": "2026-10-28T14:30:00", "conta": "Outra conta",
        "movimento": "2026-10-26", "nossos_antes": [], "titulos": []}}}
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, estado=estado))
    assert [a["tipo"] for a in r["achados"]] == ["GERACAO_INCERTA"]
    assert portal.posts_de_geracao() == 0


def test_pagamento_de_marca_incerta_nao_sustenta_outro_boleto(robo, tmp_path):
    p = _pago_da_cra(robo)
    portal = PortalFalso(real=True, fila=_fila())
    estado = {PRP.CHAVE_DO_ESTADO: {f"{CRA.normalizar(CONTA)}|2026-10-24": {
        "desde": "2026-10-28T14:30:00", "conta": CONTA, "movimento": "2026-10-24",
        "nossos_antes": [], "titulos": [p["ato_id"]]}}}
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, estado=estado))
    assert [a["tipo"] for a in r["achados"]] == ["VALOR_NAO_CONFERE"]
    assert portal.posts_de_geracao() == 0


def test_geracao_sem_confirmacao_para_a_rodada(robo, tmp_path):
    _pago_da_cra(robo)
    fila = [_linha_da_lista(), _linha_da_lista(dataMovimento="2026-10-27")]
    portal = PortalFalso(real=True, gera=False, fila=fila)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 1
    assert "nem gera outro nesta rodada" in r["relato"]


def test_boleto_em_aberto_sem_guia_segura_a_geracao(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    portal.boletos = [{"nosso": "000000000777", "repasse": "5,00", "valor": "5,00",
                       "situacao": "AGUARDANDO PAGAMENTO", "retorno": "20/10/2026"}]
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "BOLETO_SEM_GUIA_ANTES" in [a["tipo"] for a in r["achados"]]
    assert portal.posts_de_geracao() == 0


def test_pendente_da_tabela_e_nao_da_lista_o_robo_nao_gera(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(pdf=pdf_do_boleto())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["tipo"] for a in r["achados"]] == ["EMITA_A_MAO"]
    assert portal.posts_de_geracao() == 0


def test_dois_pendentes_cada_um_pela_sua_data(robo, tmp_path):
    _pago_da_cra(robo)
    _pago_da_cra(robo, saldo="50.00", chave="CRAB:2")
    fila = [_linha_da_lista(valor="250,00"), _linha_da_lista(
        dataMovimento="2026-10-27", valor="9,99")]
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=fila)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 1
    assert [a["tipo"] for a in r["achados"] if a["tipo"] != "BOLETO_NAO_CONFERE"] == [
        "VALOR_NAO_CONFERE"]


def test_o_boleto_pago_no_portal_concilia_a_guia(robo, tmp_path):
    p = _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    portal.boletos[0]["situacao"] = "PAGO"
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["acao"] for a in r["acoes"]] == ["conciliou a guia pelo portal"]
    [g] = _guias(robo)
    assert g["situacao"] == "CONCILIADA"
    assert g["comprovante"].startswith("situação no portal: PAGO")
    with robo.connect() as con:
        assert [x for x in REP.pendencias_do_repasse(con, hoje="2026-10-29")
                if x["ato_id"] == p["ato_id"]] == []


def test_captcha_para_o_robo_e_vira_emita_a_mao(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(captcha=True)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "AVISO"
    assert [a["tipo"] for a in r["achados"]] == ["EMITA_A_MAO"]
    assert [m for m, _, _ in portal.pedidos] == ["GET"]


def test_a_senha_nao_vai_ao_log_nem_a_auditoria_nem_ao_relato(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    with robo.connect() as con:
        logs = nativo(con).ler("SELECT * FROM centrais_log WHERE operacao=%s",
                               (PRP.OPERACAO,))
        auditoria = nativo(con).ler("SELECT * FROM audit_logs WHERE agente=%s",
                                    (PRP.AGENTE,))
    assert {x["evento"] for x in logs} >= {"ENTROU", "LEU_BOLETOS", "GERAR_BOLETO",
                                           "GUIA_REGISTRADA"}
    assert auditoria
    tudo = json.dumps([logs, auditoria, r], ensure_ascii=False, default=str)
    assert SENHA_DE_TESTE not in tudo and "DEVEDOR" not in tudo


def test_cofre_trancado_e_aviso_sem_entrar(cg_casa, monkeypatch, tmp_path):
    import automacao_cofre as COFRE
    import centrais_trava_sandbox as TRAVA
    monkeypatch.setattr(TRAVA, "e_sandbox", lambda: False)

    def trancado(_contexto):
        raise COFRE.CofreTrancado("o cofre está trancado")

    monkeypatch.setattr(PRP, "_credencial", trancado)
    portal = PortalFalso()
    r = PRP.emitir_boletos_da_cra(_contexto(cg_casa["db"], portal, tmp_path))
    assert r["situacao"] == "AVISO" and "trancado" in r["relato"]
    assert portal.pedidos == []


def test_no_sandbox_o_robo_nao_entra(cg_casa, monkeypatch, tmp_path):
    import centrais_trava_sandbox as TRAVA
    monkeypatch.setattr(TRAVA, "e_sandbox", lambda: True)
    monkeypatch.setattr(PRP, "_credencial", lambda _c: pytest.fail("leu o cofre"))
    portal = PortalFalso()
    r = PRP.emitir_boletos_da_cra(_contexto(cg_casa["db"], portal, tmp_path))
    assert r["situacao"] == "AVISO" and portal.pedidos == []


# ------------------------------------------------------------ as cercas


def test_o_robo_esta_no_catalogo_e_nasce_desligado():
    import automacao as AU
    import automacao_processos as PROC
    assert "protesto_repasse_portal" in PROC.MODULOS_COM_PROCESSOS
    [semente] = [s for s in PROC.sementes_de_outros_modulos()
                 if s["codigo"] == PRP.CODIGO]
    assert semente["alvo"] == "protesto_repasse_portal:emitir_boletos_da_cra"
    assert semente["alvo"] in AU.funcoes_permitidas()
    assert semente["agenda"]["horarios"] == ["14:30"]


def test_o_robo_nunca_paga():
    for nome in ("protesto_repasse_portal.py", "cra_portal.py"):
        fonte = (RAIZ / nome).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(?:import|from)\s+(despesas_inter|cobranca_banco)\b",
                             fonte, re.MULTILINE), nome
        assert not re.search(r"\b(autorizar|pagar_autorizadas)\s*\(", fonte), nome


# ------------------------------------------------------------ correções da 07
#
# Verificação da 07 (07/12/2026) sobre os PRs #598, #650 e #697, antes de ligar
# «pode agir»: A1 (despesa em dobro), A2 (guia sem despesa), M1 (a marca no
# BANCO antes do «OK»), M2 (o clique na lista do que fez), M3 (trava contra
# outra rodada), B1 (conta escrita de outro jeito), B4 (lista de outro
# cartório) e a janela em dias úteis (decisão do titular de 08/12/2026).


class Queda(BaseException):
    """O processo que morre no meio — nada a apanha no robô."""


CHAVE_26 = f"{CRA.normalizar(CONTA)}|2026-10-26"


def _processo_do_banco(db) -> dict:
    import automacao as AU
    with db.transaction() as con:
        AU.semear(con)
    with db.connect() as con:
        return AU.por_codigo(con, PRP.CODIGO)


def _contexto_do_banco(db, portal, tmp_path, *, pode_agir: bool = True):
    """O contexto como o corredor o monta: o processo lido do banco, com id e
    o `estado` de lá."""
    processo = {**_processo_do_banco(db), "pode_agir": pode_agir, "alterado_por": "mario"}
    return SimpleNamespace(
        db=db, agora=datetime(2026, 10, 29, 14, 30), pasta_dados=tmp_path,
        processo=processo, navegador=CRA.Navegador(abrir=portal),
        setting=lambda chave, padrao="": "")


def _marcas_no_banco(db) -> dict:
    with db.connect() as con:
        estado = PRP._estado_no_banco(con, {"codigo": PRP.CODIGO})
    return dict((estado or {}).get(PRP.CHAVE_DO_ESTADO) or {})


def _gravar_marcas(db, marcas: dict) -> None:
    _processo_do_banco(db)
    with db.transaction() as con:
        nativo(con).escrever("UPDATE au_processos SET estado=%s WHERE codigo=%s",
                             (json.dumps({PRP.CHAVE_DO_ESTADO: marcas}), PRP.CODIGO))


def _despesas(db) -> list[dict]:
    with db.connect() as con:
        return nativo(con).ler("SELECT * FROM dp_despesas WHERE situacao <> 'CANCELADA' "
                               "ORDER BY id")


def _boleto_gerado_a_mao(portal: PortalFalso) -> None:
    portal.boletos = [{"nosso": NOSSO, "repasse": "200,00", "valor": "200,00",
                       "situacao": "AGUARDANDO PAGAMENTO"}]


def test_m1_a_marca_esta_no_banco_antes_do_ok_e_a_queda_depois_nao_repete(
        robo, tmp_path, monkeypatch):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    real = CRA.enviar_geracao

    def cai_depois_do_ok(*args, **kwargs):
        real(*args, **kwargs)
        raise Queda()

    monkeypatch.setattr(CRA, "enviar_geracao", cai_depois_do_ok)
    with pytest.raises(Queda):
        PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert list(_marcas_no_banco(robo)) == [CHAVE_26]
    assert portal.posts_de_geracao() == 1
    monkeypatch.setattr(CRA, "enviar_geracao", real)
    r2 = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 1, "a rodada seguinte não clica de novo"
    assert [a["acao"] for a in r2["acoes"]] == ["registrou a guia do boleto"], r2["relato"]
    assert r2["estado"][PRP.CHAVE_DO_ESTADO] == {}


def test_m1_a_queda_antes_do_ok_deixa_a_marca_e_ninguem_clica(robo, tmp_path, monkeypatch):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())

    def cai_antes_do_ok(*args, **kwargs):
        raise Queda()

    monkeypatch.setattr(CRA, "enviar_geracao", cai_antes_do_ok)
    with pytest.raises(Queda):
        PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert list(_marcas_no_banco(robo)) == [CHAVE_26]
    monkeypatch.undo()
    monkeypatch.setattr(PRP, "_credencial",
                        lambda contexto: {"usuario": USUARIO, "senha": SENHA_DE_TESTE})
    import centrais_trava_sandbox as TRAVA
    monkeypatch.setattr(TRAVA, "e_sandbox", lambda: False)
    r2 = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 0
    assert [a["tipo"] for a in r2["achados"]] == ["GERACAO_INCERTA"]
    assert list(_marcas_no_banco(robo)) == [CHAVE_26]


def test_m1_ok_com_erro_http_a_marca_fica_e_o_ok_nao_se_repete(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila(), gera=False,
                         status_ok=500)
    r1 = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert r1["situacao"] == "ERRO" and "A marca fica" in r1["relato"]
    assert [a["acao"] for a in r1["acoes"]] == ["clicou «OK» em «Gerar boleto» (não confirmado)"]
    assert list(_marcas_no_banco(robo)) == [CHAVE_26]
    r2 = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 1
    assert [a["tipo"] for a in r2["achados"]] == ["GERACAO_INCERTA"]


def test_m2_ok_sem_confirmacao_a_rodada_diz_que_clicou(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, gera=False, pdf=pdf_do_boleto(), fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    [clique] = r["acoes"]
    assert clique["acao"] == "clicou «OK» em «Gerar boleto» (não confirmado)"
    assert (clique["movimento"], clique["repasse"]) == ("2026-10-26", "200,00")
    assert "Feito: clicou «OK»" in r["relato"]


def test_m3_marca_de_outra_rodada_no_banco_o_robo_nao_clica(robo, tmp_path):
    _pago_da_cra(robo)
    outra = {"desde": "2026-10-29T14:29:50", "conta": CONTA, "movimento": "2026-10-26",
             "repasse_centavos": 20000, "nossos_antes": [], "titulos": []}
    _gravar_marcas(robo, {CHAVE_26: outra})
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    contexto = _contexto_do_banco(robo, portal, tmp_path)
    contexto.processo["estado"] = {}          # o que esta rodada leu antes da outra
    r = PRP.emitir_boletos_da_cra(contexto)
    assert portal.posts_de_geracao() == 0
    assert [(a["tipo"], a["desde"]) for a in r["achados"]] == [
        ("GERACAO_INCERTA", "outra rodada")]
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {CHAVE_26: outra}
    assert _marcas_no_banco(robo) == {CHAVE_26: outra}


def test_m3_a_marca_de_outra_rodada_nao_some_no_fim(robo, tmp_path):
    _pago_da_cra(robo)
    chave_20 = f"{CRA.normalizar(CONTA)}|2026-10-20"
    outra = {"desde": "2026-10-29T14:29:50", "conta": CONTA, "movimento": "2026-10-20",
             "repasse_centavos": 999, "nossos_antes": [NOSSO], "titulos": []}
    _gravar_marcas(robo, {chave_20: outra})
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    contexto = _contexto_do_banco(robo, portal, tmp_path)
    contexto.processo["estado"] = {}
    r = PRP.emitir_boletos_da_cra(contexto)
    assert [a["acao"] for a in r["acoes"]][0] == "gerou o boleto no portal", r["relato"]
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {chave_20: outra}
    assert _marcas_no_banco(robo) == {chave_20: outra}


def _despesa_a_mao(db, *, valor: int = 20000, documento: str = "") -> int:
    import despesas as DP
    with db.transaction() as con:
        return DP.cadastrar(
            con, agora=datetime(2026, 10, 29, 10, 0), por="mario", origem="MANUAL",
            chave_origem=None, beneficiario_nome="INSTITUTO DE TESTE",
            beneficiario_documento="", valor_centavos=valor,
            vencimento=VENCIMENTO.isoformat(), forma=DP.BOLETO,
            codigo=linha_digitavel(valor), descricao="repasse lançado à mão",
            categoria=PRP.CATEGORIA_DA_DESPESA, documento_especie="Boleto",
            documento_numero=documento)


def test_a1_despesa_lancada_a_mao_nao_se_duplica(robo, tmp_path):
    _pago_da_cra(robo)
    manual = _despesa_a_mao(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    _boleto_gerado_a_mao(portal)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    [feito] = r["acoes"]
    assert feito["acao"] == "registrou a guia do boleto", r["relato"]
    assert feito["despesa_existente"] == manual and "despesa_id" not in feito
    assert [d["id"] for d in _despesas(robo)] == [manual]
    assert "esperando o pagamento" in r["relato"]


def test_a1_despesa_a_mao_com_outro_valor_e_aviso_e_nao_se_lanca_outra(robo, tmp_path):
    _pago_da_cra(robo)
    manual = _despesa_a_mao(robo, valor=19900, documento=NOSSO)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    _boleto_gerado_a_mao(portal)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "DESPESA_DIFERENTE" in [a["tipo"] for a in r["achados"]]
    assert f"já há a despesa {manual}" in r["relato"]
    assert [d["id"] for d in _despesas(robo)] == [manual]
    assert "esperando o pagamento" not in r["relato"]


def _cadastro_que_falha(monkeypatch):
    import despesas as DP

    def falha(*args, **kwargs):
        raise DP.DespesaError("o cadastro falhou")

    monkeypatch.setattr(DP, "cadastrar", falha)


def test_a2_guia_sem_despesa_avisa_e_a_rodada_seguinte_lanca(robo, tmp_path, monkeypatch):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    _boleto_gerado_a_mao(portal)
    with monkeypatch.context() as m:
        _cadastro_que_falha(m)
        r1 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    [g] = _guias(robo)
    assert g["situacao"] == "REGISTRADA" and _despesas(robo) == []
    assert "GUIA_SEM_DESPESA" in [a["tipo"] for a in r1["achados"]]
    assert "esperando o pagamento" not in r1["relato"]
    r2 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["acao"] for a in r2["acoes"]] == ["lançou a despesa da guia"], r2["relato"]
    [d] = _despesas(robo)
    assert (d["situacao"], int(d["valor"])) == ("AGUARDANDO_AUTORIZACAO", 20000)
    r3 = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r3["acoes"] == [] and len(_despesas(robo)) == 1
    assert "esperando o pagamento" in r3["relato"]


def test_a2_sem_pode_agir_a_guia_sem_despesa_vira_achado_sem_baixar(robo, tmp_path,
                                                                    monkeypatch):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    _boleto_gerado_a_mao(portal)
    with monkeypatch.context() as m:
        _cadastro_que_falha(m)
        PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    antes = len(portal.pedidos)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path, pode_agir=False))
    assert [a["tipo"] for a in r["achados"]] == ["GUIA_SEM_DESPESA"]
    assert not any("acao=Qk9M" in u for _, u, _ in portal.pedidos[antes:])
    assert _despesas(robo) == [] and r["acoes"] == []


def test_o_pdf_com_valor_diferente_da_lista_nao_registra_nada(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(valor="210,00", centavos=21000))
    _boleto_gerado_a_mao(portal)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["situacao"] == "ERRO" and "R$ 210,00" in r["relato"]
    assert [g for g in _guias(robo) if g["situacao"] == "REGISTRADA"] == []
    assert _despesas(robo) == []


@pytest.mark.parametrize(("aceito", "boleto", "cabe"), [
    ("2026-10-23", "2026-10-26", True),    # sexta → segunda: 1 dia útil
    ("2026-10-26", "2026-10-26", True),    # o mesmo dia
    ("2026-10-30", "2026-11-03", True),    # Finados no meio
    ("2027-02-05", "2027-02-10", True),    # carnaval: 5 corridos, 1 útil
    ("2027-02-05", "2027-02-11", True),    # carnaval sem a quarta de cinzas: 2 úteis
    ("2027-05-26", "2027-05-31", True),    # Corpus Christi com ponte: 2 úteis
    ("2026-10-19", "2026-10-22", False),   # 3 dias úteis
    ("2026-10-27", "2026-10-26", False),   # retorno depois do boleto
])
def test_a_janela_do_retorno_conta_dias_uteis(aceito, boleto, cabe):
    assert PRP.na_janela_do_retorno(date.fromisoformat(aceito),
                                    date.fromisoformat(boleto)) is cabe


def test_a_janela_tem_teto_de_dias_corridos():
    # Feriados locais que deixariam 2 dias úteis em 9 corridos: passa do teto.
    locais = {date(2026, 11, d) for d in (3, 4, 5, 6)}
    assert PRP.na_janela_do_retorno(date(2026, 10, 30), date(2026, 11, 9), locais) is False
    assert PRP.na_janela_do_retorno(date(2026, 11, 2), date(2026, 11, 9), locais) is True


def test_o_carnaval_nao_faz_o_robo_recusar_o_boleto():
    candidatos = [{"ato_id": 1, "valor_centavos": 20000, "retorno_em": "2027-02-05"}]
    [ato] = PRP.titulos_do_boleto(candidatos, retorno_em="2027-02-10",
                                  repasse_centavos=20000)
    assert ato["ato_id"] == 1
    with pytest.raises(PRP.BoletoNaoConfere, match="de 04/02/2027 a 10/02/2027"):
        PRP.titulos_do_boleto(candidatos, retorno_em="2027-02-10", repasse_centavos=20001)


def test_b1_conta_escrita_de_outro_jeito_na_tabela_confirma_o_boleto(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila(),
                         conta_na_tabela="BANCO DE TESTE S/A")
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["acao"] for a in r["acoes"]] == ["gerou o boleto no portal",
                                               "registrou a guia do boleto"], r["relato"]
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {}
    assert "não apareceu" not in r["relato"]


def test_b1_boleto_do_retorno_em_outra_conta_trava_a_geracao(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila(),
                         conta_na_tabela="Outra Conta")
    _boleto_gerado_a_mao(portal)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "JA_HA_BOLETO_DO_RETORNO" in [a["tipo"] for a in r["achados"]]
    assert portal.posts_de_geracao() == 0


def test_b4_lista_com_mais_de_um_cartorio_e_recusa():
    lista = json.dumps({"data": [_linha_da_lista(),
                                 _linha_da_lista(dataMovimento="2026-10-27", idCartorio="2")]})
    with pytest.raises(CRA.PaginaDesconhecida, match="mais de um cartório"):
        _quadro(PortalFalso(real=True, lista=lista))


# ------------------------------- revisão das correções da 07 (08/12/2026)

def _todas_as_despesas(db) -> list[dict]:
    with db.connect() as con:
        return nativo(con).ler("SELECT * FROM dp_despesas ORDER BY id")


def test_despesa_do_robo_cancelada_nao_se_relanca(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    _boleto_gerado_a_mao(portal)
    PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    with robo.transaction() as con:
        nativo(con).escrever("UPDATE dp_despesas SET situacao='CANCELADA'")
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert r["acoes"] == [], r["relato"]
    assert "foi cancelada" in r["relato"]
    assert "GUIA_SEM_DESPESA" in [a["tipo"] for a in r["achados"]]
    assert len(_todas_as_despesas(robo)) == 1 and _despesas(robo) == []


class PortalQueMudaAntesDoOk(PortalFalso):
    """Outra rodada gera o boleto entre a leitura desta e o «OK» dela."""

    leituras_da_lista = 0

    def __call__(self, pedido, timeout=None):
        if "CraAjaxCartorioListaBoleto.php" in pedido.full_url:
            self.leituras_da_lista += 1
            if self.leituras_da_lista == 2 and self.fila:
                linha = self.fila.pop(0)
                self.boletos.append({"nosso": NOSSO, "repasse": linha["valor"],
                                     "valor": linha["valor"],
                                     "situacao": "AGUARDANDO PAGAMENTO"})
        return super().__call__(pedido, timeout)


def test_portal_que_muda_entre_a_leitura_e_o_ok_o_robo_nao_clica(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalQueMudaAntesDoOk(real=True, pdf=pdf_do_boleto(), fila=_fila())
    r = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 0, r["relato"]
    assert not portal.abriu_a_tela_de_geracao()
    assert "mudou entre a leitura e o clique" in r["relato"]
    assert _marcas_no_banco(robo) == {}
    assert not (r["estado"] or {}).get(PRP.CHAVE_DO_ESTADO)


def test_falha_inesperada_ao_lancar_a_despesa_nao_derruba_a_rodada(robo, tmp_path,
                                                                   monkeypatch):
    import despesas as DP
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())

    def disco_cheio(*args, **kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(DP, "cadastrar", disco_cheio)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["acao"] for a in r["acoes"]] == ["gerou o boleto no portal",
                                               "registrou a guia do boleto"], r["relato"]
    assert "falha inesperada: OSError: disco cheio" in r["relato"]
    assert "GUIA_SEM_DESPESA" in [a["tipo"] for a in r["achados"]]
    [g] = _guias(robo)
    assert g["situacao"] == "REGISTRADA" and _despesas(robo) == []
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {}


def test_falha_inesperada_ao_registrar_nao_derruba_a_rodada(robo, tmp_path, monkeypatch):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())

    def disco_cheio(*args, **kwargs):
        raise OSError("disco cheio")

    monkeypatch.setattr(PRP, "anexar_pdf", disco_cheio)
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert [a["acao"] for a in r["acoes"]] == ["gerou o boleto no portal"], r["relato"]
    assert "BOLETO_NAO_REGISTRADO" in [a["tipo"] for a in r["achados"]]
    assert _guias(robo) == [] and _despesas(robo) == []
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {}


def test_guia_a_mao_com_a_despesa_paga_a_mao_concilia_com_o_dia_dela(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto())
    _boleto_gerado_a_mao(portal)
    PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    with robo.transaction() as con:
        nativo(con).escrever("UPDATE dp_despesas SET origem='MANUAL', chave_origem=NULL, "
                             "situacao='PAGA_FORA', paga_em='2026-10-29'")
    portal.boletos[0]["situacao"] = "PAGO"
    r = PRP.emitir_boletos_da_cra(_contexto(robo, portal, tmp_path))
    assert "PAGO_SEM_DIA" not in [a["tipo"] for a in r["achados"]], r["relato"]
    assert [a["acao"] for a in r["acoes"]] == ["conciliou a guia pelo portal"]
    [g] = _guias(robo)
    assert str(g["paga_em"])[:10] == "2026-10-29"
    assert "dia do pagamento da despesa" in json.dumps(g, default=str)


# ------------------------------------------------- B2: destravar a marca pela tela
# Verificação da 07 (07/12/2026), achado B2; ordem do titular de 08/12/2026:
# «Destravar a marca». Só o ADMIN, com o motivo, e nunca com rodada em curso.

MARCA_26 = {"desde": "2026-10-29T14:30:00", "conta": CONTA, "movimento": "2026-10-26",
            "repasse_centavos": 20000, "nossos_antes": [], "titulos": []}
MOTIVO = "conferi no portal: o boleto do retorno de 26/10 não saiu"


def _destravar(db, chave: str = CHAVE_26, motivo: str = MOTIVO, *, conferi: bool = True,
               agora: str = "2026-10-30T09:00:00") -> dict:
    with db.transaction() as con:
        return PRP.destravar_marca(con, chave, motivo=motivo, conferi=conferi,
                                   usuario="mario", agora=agora)


def _estado_inteiro(db) -> dict:
    with db.connect() as con:
        return PRP._estado_no_banco(con, {"codigo": PRP.CODIGO}) or {}


def test_b2_destravar_tira_a_marca_e_guarda_quem_quando_e_por_que(robo):
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    with robo.connect() as con:
        [m] = PRP.marcas_da_geracao(con)
    assert (m["chave"], m["movimento_br"], m["repasse_centavos"]) == (
        CHAVE_26, "26/10/2026", 20000)
    r = _destravar(robo)
    assert (r["chave"], r["movimento"]) == (CHAVE_26, "2026-10-26")
    estado = _estado_inteiro(robo)
    assert estado[PRP.CHAVE_DO_ESTADO] == {}
    [d] = estado[PRP.CHAVE_DAS_DESTRAVADAS]
    assert (d["chave"], d["desde"], d["por"], d["em"], d["motivo"]) == (
        CHAVE_26, MARCA_26["desde"], "mario", "2026-10-30T09:00:00", MOTIVO)
    with robo.connect() as con:
        assert PRP.marcas_da_geracao(con) == []


def test_b2_sem_motivo_nao_destrava(robo):
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    with pytest.raises(PRP.MarcaError, match="motivo"):
        _destravar(robo, motivo="  ok   ")
    assert _marcas_no_banco(robo) == {CHAVE_26: MARCA_26}


def test_b2_marca_que_ja_saiu_e_recusa(robo):
    _gravar_marcas(robo, {})
    with pytest.raises(PRP.MarcaError, match="já não existe"):
        _destravar(robo)


def test_b2_com_a_rodada_em_curso_nao_destrava(robo):
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    pid = _processo_do_banco(robo)["id"]
    with robo.transaction() as con:
        nativo(con).escrever(
            "INSERT INTO au_execucoes(processo_id, iniciada_em, situacao) "
            "VALUES (%s, '2026-10-30T08:59:00', 'RODANDO')", (pid,))
    with pytest.raises(PRP.MarcaError, match="rodando agora"):
        _destravar(robo)
    assert _marcas_no_banco(robo) == {CHAVE_26: MARCA_26}


def test_b2_destravada_a_rodada_seguinte_gera_de_novo(robo, tmp_path):
    _pago_da_cra(robo)
    portal = PortalFalso(real=True, gera=False, pdf=pdf_do_boleto(), fila=_fila())
    r1 = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 1
    assert list(_marcas_no_banco(robo)) == [CHAVE_26], r1["relato"]
    _destravar(robo)
    portal.gera = True
    r2 = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 2
    assert [a["acao"] for a in r2["acoes"]] == ["gerou o boleto no portal",
                                                "registrou a guia do boleto"], r2["relato"]
    assert r2["estado"][PRP.CHAVE_DO_ESTADO] == {}
    assert len(r2["estado"][PRP.CHAVE_DAS_DESTRAVADAS]) == 1


def test_b2_destravada_com_boleto_do_retorno_na_lista_o_robo_nao_gera(robo, tmp_path):
    """Destravar não passa por cima da conferência: o boleto que saiu e o portal
    ainda dá o retorno como pendente continua sendo recusa."""
    _pago_da_cra(robo)
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    _destravar(robo)
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    _boleto_gerado_a_mao(portal)
    r = PRP.emitir_boletos_da_cra(_contexto_do_banco(robo, portal, tmp_path))
    assert portal.posts_de_geracao() == 0, r["relato"]


def test_b2_a_rodada_que_tinha_a_marca_na_memoria_nao_a_devolve(robo, tmp_path):
    """A rodada leu o estado com a marca; o ADMIN destravou no meio. A rodada
    não gera (ainda vê a marca), mas no fim não a grava de volta, nem apaga o
    registro de quem destravou."""
    _pago_da_cra(robo)
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    portal = PortalFalso(real=True, pdf=pdf_do_boleto(), fila=_fila())
    contexto = _contexto_do_banco(robo, portal, tmp_path)
    assert contexto.processo["estado"]          # a rodada já tem a marca
    _destravar(robo)
    r = PRP.emitir_boletos_da_cra(contexto)
    assert portal.posts_de_geracao() == 0
    assert r["estado"][PRP.CHAVE_DO_ESTADO] == {}
    assert [d["chave"] for d in r["estado"][PRP.CHAVE_DAS_DESTRAVADAS]] == [CHAVE_26]


def test_b2_marca_nova_da_mesma_data_continua_valendo(robo):
    """A destravada se reconhece pela chave E pelo instante: a marca que nasce
    depois para a mesma data não é apagada pelo registro antigo."""
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    _destravar(robo)
    nova = {**MARCA_26, "desde": "2026-10-30T14:30:00"}
    with robo.connect() as con:
        no_banco = PRP._estado_no_banco(con, {"codigo": PRP.CODIGO})
    assert PRP._juntar_marcas(no_banco, {CHAVE_26: nova}, set()) == {CHAVE_26: nova}
    assert PRP._juntar_marcas(no_banco, {CHAVE_26: MARCA_26}, set()) == {}


def _tela(casa) -> str:
    return casa["c"].get("/protesto/repasses").get_data(as_text=True)


def test_b2_a_tela_mostra_a_marca_e_o_admin_destrava(cg_casa_logada):
    import re as _re
    casa = cg_casa_logada
    casa["db"].set_settings({"modulo_protesto_ligado": "1"})
    _gravar_marcas(casa["db"], {CHAVE_26: MARCA_26})
    html = _tela(casa)
    assert "Gerações não confirmadas" in html and "26/10/2026" in html
    assert 'action="/protesto/repasses/robo/destravar"' in html
    assert "pode ter" in html and "outro\n      boleto do mesmo repasse" in html
    assert 'name="conferi" value="1" required' in html
    token = _re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = casa["c"].post("/protesto/repasses/robo/destravar",
                       data={"csrf_token": token, "chave": CHAVE_26, "motivo": "curto",
                             "conferi": "1"},
                       follow_redirects=True)
    assert "Escreva o motivo" in r.get_data(as_text=True)
    assert _marcas_no_banco(casa["db"]) == {CHAVE_26: MARCA_26}
    r = casa["c"].post("/protesto/repasses/robo/destravar",
                       data={"csrf_token": token, "chave": CHAVE_26, "motivo": MOTIVO},
                       follow_redirects=True)
    assert "Marque que conferiu" in r.get_data(as_text=True)
    assert _marcas_no_banco(casa["db"]) == {CHAVE_26: MARCA_26}
    r = casa["c"].post("/protesto/repasses/robo/destravar",
                       data={"csrf_token": token, "chave": CHAVE_26, "motivo": MOTIVO,
                             "conferi": "1"},
                       follow_redirects=True)
    texto = r.get_data(as_text=True)
    assert "destravada" in texto and "sairá um segundo" in texto
    assert _marcas_no_banco(casa["db"]) == {}
    with casa["db"].connect() as con:
        [a] = nativo(con).ler("SELECT * FROM audit_logs WHERE action=%s",
                              ("PROTESTO_REPASSE_MARCA_DESTRAVADA",))
    assert MOTIVO in a["details"]
    html = _tela(casa)
    assert "Gerações não confirmadas" not in html
    assert "Destravadas por último" in html and MOTIVO in html


def test_b2_quem_nao_e_admin_ve_a_marca_e_nao_destrava(cg_casa):
    import re as _re
    from conftest import cg_login
    casa = cg_casa
    casa["db"].set_settings({"modulo_protesto_ligado": "1"})
    casa["db"].create_user("lucia", "LUCIA EXEMPLO", "Senha#12345", "MANAGER")
    cg_login(casa["c"], "lucia", "Senha#12345")
    _gravar_marcas(casa["db"], {CHAVE_26: MARCA_26})
    html = _tela(casa)
    assert "Gerações não confirmadas" in html
    assert "Só o administrador destrava" in html
    assert 'action="/protesto/repasses/robo/destravar"' not in html
    token = _re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    casa["c"].post("/protesto/repasses/robo/destravar",
                   data={"csrf_token": token, "chave": CHAVE_26, "motivo": MOTIVO,
                         "conferi": "1"})
    assert _marcas_no_banco(casa["db"]) == {CHAVE_26: MARCA_26}


# Verificação da 07 do #752 (08/12/2026): M1 (conferência explícita), M2 (marca de
# há pouco), B1 (letras), B2 (histórico na tela), B3 (marca antiga) e o teto de 30.


def test_b2_sem_marcar_que_conferiu_nao_destrava(robo):
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    with pytest.raises(PRP.MarcaError, match="outro boleto do mesmo repasse"):
        _destravar(robo, conferi=False)
    assert _marcas_no_banco(robo) == {CHAVE_26: MARCA_26}


def test_b2_motivo_sem_letras_nao_passa(robo):
    _gravar_marcas(robo, {CHAVE_26: MARCA_26})
    with pytest.raises(PRP.MarcaError, match="motivo"):
        _destravar(robo, motivo="..... 12345 .....  ////")
    assert _marcas_no_banco(robo) == {CHAVE_26: MARCA_26}


def test_b2_marca_de_ha_pouco_espera_o_prazo_da_rodada(robo):
    """A rodada órfã (corredor morto, filho vivo) pode estar prestes a clicar: a
    marca só se destrava depois do prazo da rodada mais a folga do corredor."""
    import automacao as AU
    recente = {**MARCA_26, "desde": "2026-10-30T08:59:00"}
    _gravar_marcas(robo, {CHAVE_26: recente})
    espera = AU.prazo_total_s(_processo_do_banco(robo)) + AU.FOLGA_DO_PRAZO_S
    assert espera == 420
    with pytest.raises(PRP.MarcaError, match="Espere até 09:06"):
        _destravar(robo, agora="2026-10-30T09:05:59")
    assert _marcas_no_banco(robo) == {CHAVE_26: recente}
    _destravar(robo, agora="2026-10-30T09:06:00")
    assert _marcas_no_banco(robo) == {}


def test_b2_marca_antiga_por_conta_diz_a_conta(robo):
    _gravar_marcas(robo, {CONTA: {"desde": "2026-10-28T14:30:00", "nossos_antes": []}})
    r = _destravar(robo, chave=CONTA)
    assert r["rotulo"] == f"da conta {CONTA}"
    with robo.connect() as con:
        [d] = PRP.destravadas_recentes(con)
    assert (d["retorno"], d["por"], d["motivo"]) == ("—", "mario", MOTIVO)


def test_b2_o_historico_guarda_as_ultimas_30(robo):
    _gravar_marcas(robo, {})
    for i in range(31):
        chave = f"{CRA.normalizar(CONTA)}|2026-09-{i % 28 + 1:02d}"
        estado = _estado_inteiro(robo)
        with robo.transaction() as con:
            nativo(con).escrever(
                "UPDATE au_processos SET estado=%s WHERE codigo=%s",
                (json.dumps({**estado, PRP.CHAVE_DO_ESTADO: {chave: {
                    **MARCA_26, "desde": f"2026-10-01T00:{i:02d}:00"}}}), PRP.CODIGO))
        _destravar(robo, chave=chave, motivo=f"{MOTIVO} número {i}")
    lista = _estado_inteiro(robo)[PRP.CHAVE_DAS_DESTRAVADAS]
    assert len(lista) == PRP.HISTORICO_DE_DESTRAVADAS == 30
    assert lista[0]["motivo"].endswith("número 1") and lista[-1]["motivo"].endswith("número 30")
    with robo.connect() as con:
        assert len(PRP.destravadas_recentes(con)) == 5
