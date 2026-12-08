"""O PORTAL DA CRA-MA — entrar, ler os boletos de repasse e gerar o boleto.

Ordem do oficial (29/10/2026): «as guias, configure para a automação emitir.
Posso colocar as senhas no cofre pra entrar.» A API da CRA (o WSDL de 21
operações, `cra21_api`) não tem operação de repasse: o boleto de repasse SÓ
sai do portal, menu Retorno → «Boletos de repasse», botão «GERAR BOLETO».
Este módulo é o transporte e a leitura das páginas — nada de banco aqui. Quem
decide e grava é `protesto_repasse_portal`.

A TÉCNICA: HTTP COM SESSÃO, E NÃO NAVEGADOR SEM TELA
    O portal é PHP que monta a página no servidor: o login é um formulário
    comum (`login`, `senha`, `NTISPOSTBACK`, botão `confirmar` — lido numa
    visita anônima à página de entrada em 29/10/2026, sem CAPTCHA e sem
    script que mexa na senha antes do envio), e cada link do menu é um
    `admin.php?acao=<token>`. Por isso basta o que a casa já tem: a
    biblioteca padrão (`urllib`, com os cookies da sessão) sobre o TLS da casa
    (`centrais_http.contexto_tls`: cadeia normal, TLS 1.2+), a trava do
    sandbox (`centrais_trava_sandbox`) e o `lxml` para ler a página — os dois
    últimos já estão em `requirements.txt`. O navegador sem tela (Playwright)
    existe só entre as dependências de TESTE, precisaria do Chromium no
    servidor e seria a parte mais frágil da rotina.

    O token do `acao=` não se monta: segue-se o link que a página oferece,
    pelo TEXTO do menu. Montar o endereço seria adivinhar o que o portal
    escreveria.

A TELA «BOLETOS DE REPASSE», COMO ELA É (vista em 01/12/2026)
    - O período abre em HOJE ATÉ HOJE e é pela data de GERAÇÃO: quem só abre a
      página não vê o boleto de ontem. `abrir_boletos_de_repasse` preenche o
      período e confere que o portal o devolveu preenchido.
    - «Boletos pendentes de geração» NÃO vem na página: um script a busca
      depois (`LISTA_DE_PENDENTES`, um GET que devolve JSON). A tabela da
      página está sempre vazia — e lê-la como «nada pendente» era errado.
    - Cada boleto tem quatro links: «Ver retornos», «Boleto» e dois
      «Detalhamento do repasse», que são PDF mas não são o boleto.
    - Com mensagem do IEPTB por ler, o portal mostra «Receber mensagens» no
      lugar dos boletos: é `MensagemPorLer`, e quem lê e confirma é gente.

A TELA «GERAR BOLETO» (vista em 04/12/2026, só aberta, sem enviar)
    O «GERAR BOLETO» do alto da lista é um link simples (GET) para a tela
    `CraCadastroBoleto`, sem conta nem movimento no endereço. A tela é um
    formulário POST com UM campo, «Retorno» (`data`, dd/mm/aaaa, obrigatório),
    os ocultos `NTISPOSTBACK` e `NTSUPERIORREF` e os botões «OK»
    (`confirmar`) e «CANCELAR». Não há conta: o boleto se gera pela DATA DO
    RETORNO. `abrir_tela_de_geracao` só lê e confere que a tela é essa —
    campo a mais, a menos ou outro botão é recusa antes de qualquer envio;
    `enviar_geracao` manda a data e o OK, uma vez. O que o OK devolve não
    foi visto: quem confirma é a lista relida, pelo boleto novo.

AS TRÊS RECUSAS
    - CAPTCHA ou segundo fator no login: `DesafioNoLogin`. O robô PARA, e a
      guia vira pendência «emita à mão». Nunca se contorna.
    - Login recusado: `LoginRecusado`. Não se tenta de novo na mesma rodada —
      senha errada repetida bloqueia a conta.
    - Página que não tem o que se espera (o menu, a tabela, o botão):
      `PaginaDesconhecida`, com o que faltou. O portal mudou, e quem confere
      é gente.

A SENHA NÃO SAI DAQUI. Ela chega de `automacao_cofre` pela mão de quem chama,
vai no corpo do POST do login e em nenhum outro lugar: o rastro (`passos`)
guarda o método, o caminho sem a consulta, o status e o tempo — nunca o corpo.
"""
from __future__ import annotations

import http.cookiejar
import io
import json
import re
import secrets
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

import centrais_http as HTTP
import centrais_trava_sandbox as TRAVA

#: A entrada do portal: a raiz redireciona para cá (medido em 29/10/2026).
URL_DO_PORTAL = "https://crama.crabr.com.br/crama/site/admin.php"
#: O item do cofre da automação e os campos dele (Automação → Cofre).
NOME_NO_COFRE = "cra_portal"
CAMPOS_NO_COFRE = ("usuario", "senha")
PRAZO_S = 40
TETO_DA_RESPOSTA = 16 * 1024 * 1024

BOLETOS, PENDENTES, EXCLUIDOS = "BOLETOS", "PENDENTES", "EXCLUIDOS"
#: De onde veio a linha pendente: da lista que o script da página busca.
DA_LISTA = "LISTA"

#: A lista dos pendentes, como o script da página a pede
#: (`CraVisaoCartorioListaBoleto.js`, lido em 01/12/2026): relativa à página,
#: sem token. O endereço não traz nada de adivinhado — é o do script.
LISTA_DE_PENDENTES = "../../cra/site/CraAjaxCartorioListaBoleto.php?funcao=dataTable"
SCRIPT_DOS_PENDENTES = "CraVisaoCartorioListaBoleto"
TABELA_DOS_PENDENTES = "table_movimento_pendencia_repasse"
#: Os campos do período no formulário da página.
CAMPO_DESDE, CAMPO_ATE = "filtroDataInicial", "filtroDataFinal"
#: O que vai no envio da consulta, e só: o mesmo formulário guarda os campos da
#: exclusão de boleto, e nenhum deles sai daqui.
CAMPOS_DA_CONSULTA = {CAMPO_DESDE, CAMPO_ATE, "NTISPOSTBACK", "NTSUPERIORREF",
                      "filtroContacra"}
#: O que cerca a tabela dos boletos (é o que o script da página recarrega).
ID_DOS_BOLETOS = "tabela_boletos_repasse"
#: A tela «Gerar boleto»: o campo da data do retorno e os únicos campos que
#: ela pode ter (vista em 04/12/2026). Outro campo é tela que mudou.
CAMPO_DO_RETORNO = "data"
CAMPOS_DA_GERACAO = {CAMPO_DO_RETORNO, "NTISPOSTBACK", "NTSUPERIORREF"}

#: O que, na página, quer dizer «o portal está pedindo mais que usuário e
#: senha». Comparado sem acento e sem caixa. Frases inteiras, e não «token»
#: solto: a página de entrada tem scripts de certificado digital que não são
#: desafio nenhum.
SINAIS_DE_DESAFIO = (
    "captcha", "g-recaptcha", "hcaptcha", "cf-turnstile",
    "codigo de verificacao", "codigo enviado", "segundo fator",
    "autenticacao em duas etapas", "autenticacao de dois fatores",
    "dois fatores", "two-factor", "verificacao em duas etapas",
)
#: O mesmo, pelo nome do campo do formulário.
CAMPOS_DE_DESAFIO = re.compile(r"captcha|otp|2fa|mfa|totp|codigo_?verifica", re.I)


class PortalError(RuntimeError):
    """O portal não fez o que se esperava. A frase é para a tela."""


class DesafioNoLogin(PortalError):
    """CAPTCHA ou segundo fator: o robô para aqui, sempre."""


class LoginRecusado(PortalError):
    """O portal não aceitou o usuário e a senha do cofre."""


class PaginaDesconhecida(PortalError):
    """A página não tem o que esta rotina espera — o portal mudou."""


class MensagemPorLer(PaginaDesconhecida):
    """O portal mostra as mensagens do IEPTB no lugar dos boletos."""


# ------------------------------------------------------------------ o texto


def normalizar(texto: Any) -> str:
    """Sem acento, sem caixa, espaços juntos — a régua de comparar textos."""
    t = unicodedata.normalize("NFKD", str(texto or ""))
    t = "".join(c for c in t if not unicodedata.combining(c))
    return " ".join(t.casefold().split())


def centavos(texto: Any) -> int | None:
    """«4.321,09» → 432109. None quando não é dinheiro."""
    achado = re.search(r"(\d{1,3}(?:\.\d{3})*|\d+),(\d{2})(?!\d)", str(texto or ""))
    if not achado:
        return None
    return int(achado.group(1).replace(".", "")) * 100 + int(achado.group(2))


def data_iso(texto: Any) -> str | None:
    """«29/10/2026 09:45» → «2026-10-29». None quando não há data."""
    achado = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(texto or ""))
    if not achado:
        return None
    d, m, a = (int(x) for x in achado.groups())
    try:
        return date(a, m, d).isoformat()
    except ValueError:
        return None


def so_digitos(texto: Any) -> str:
    return re.sub(r"\D", "", str(texto or ""))


def nosso_numero(texto: Any) -> str:
    """O nosso número sem pontuação. O dígito do Bradesco pode ser «P», e fica."""
    limpo = re.sub(r"[^0-9A-Z]", "", str(texto or "").upper())
    return limpo if re.fullmatch(r"\d{4,}P", limpo) else so_digitos(texto)


# ------------------------------------------------------------------ a sessão


@dataclass
class Pagina:
    """O que o portal devolveu."""
    url: str
    status: int
    tipo: str
    corpo: bytes = field(repr=False)

    @property
    def texto(self) -> str:
        achado = re.search(r"charset=([\w-]+)", self.tipo or "", re.I)
        try:
            return self.corpo.decode(achado.group(1) if achado else "utf-8",
                                     errors="replace")
        except LookupError:
            return self.corpo.decode("utf-8", errors="replace")

    @property
    def e_pdf(self) -> bool:
        return (self.tipo or "").lower().startswith("application/pdf") or \
            self.corpo[:5] == b"%PDF-"


def _multipart(campos: list[tuple[str, str]]) -> tuple[bytes, str]:
    """O corpo `multipart/form-data` — o `enctype` do formulário do portal."""
    fronteira = "----cg" + secrets.token_hex(12)
    partes = []
    for nome, valor in campos:
        partes.append(
            f"--{fronteira}\r\nContent-Disposition: form-data; "
            f"name=\"{nome}\"\r\n\r\n{valor}\r\n".encode("utf-8"))
    partes.append(f"--{fronteira}--\r\n".encode("utf-8"))
    return b"".join(partes), f"multipart/form-data; boundary={fronteira}"


class Navegador:
    """Uma sessão no portal: cookies, TLS da casa, redirecionamento e prazo.

    `abrir` é a função que faz a requisição (a de `urllib` por padrão); os
    testes passam um portal falso no lugar, e nenhum teste fala com a rede.
    """

    def __init__(self, *, abrir: Callable[..., Any] | None = None,
                 prazo: float = PRAZO_S):
        self.cookies = http.cookiejar.CookieJar()
        if abrir is None:
            abridor = urllib.request.build_opener(
                urllib.request.HTTPCookieProcessor(self.cookies),
                urllib.request.HTTPSHandler(context=HTTP.contexto_tls()))
            abrir = abridor.open
        self._abrir = abrir
        self.prazo = prazo
        self.passos: list[dict] = []

    @staticmethod
    def _url(url: str) -> str:
        try:
            url = TRAVA.proteger_url(url)
        except TRAVA.SandboxTravaRecusou as erro:
            raise PortalError(str(erro)) from erro
        p = urllib.parse.urlsplit(url)
        if p.scheme != "https" and (p.hostname or "") not in HTTP.HOSTS_LOCAIS:
            raise PortalError("O portal da CRA só se abre por https: a senha do "
                              "cartório viaja nesta conexão.")
        return url

    def _pedir(self, pedido: urllib.request.Request) -> Pagina:
        inicio = time.monotonic()
        caminho = urllib.parse.urlsplit(pedido.full_url).path
        try:
            resposta = self._abrir(pedido, timeout=self.prazo)
            status = int(getattr(resposta, "status", None) or resposta.getcode())
        except urllib.error.HTTPError as erro:
            resposta, status = erro, int(erro.code)
        except (urllib.error.URLError, OSError) as erro:
            self.passos.append({"metodo": pedido.get_method(), "caminho": caminho,
                                "status": None, "erro": type(erro).__name__})
            raise PortalError(
                f"Não consegui falar com o portal da CRA: {erro}. Confira a "
                f"internet da serventia; nada foi gerado nesta tentativa."
                if pedido.get_method() == "GET" else
                f"O portal da CRA não respondeu ao envio: {erro}. Confira no "
                f"portal se o pedido chegou antes de repetir.") from erro
        corpo = resposta.read(TETO_DA_RESPOSTA + 1)
        if len(corpo) > TETO_DA_RESPOSTA:
            raise PortalError("A resposta do portal passou do tamanho esperado.")
        final = resposta.geturl() if hasattr(resposta, "geturl") else pedido.full_url
        if urllib.parse.urlsplit(final).scheme != "https" and \
                (urllib.parse.urlsplit(final).hostname or "") not in HTTP.HOSTS_LOCAIS:
            raise PortalError("O portal redirecionou para fora do https.")
        tipo = ""
        cabecalhos = getattr(resposta, "headers", None)
        if cabecalhos is not None:
            tipo = cabecalhos.get("Content-Type", "") or ""
        self.passos.append({"metodo": pedido.get_method(), "caminho": caminho,
                            "status": status,
                            "ms": int((time.monotonic() - inicio) * 1000)})
        return Pagina(url=final, status=status, tipo=tipo, corpo=corpo)

    def abrir(self, url: str) -> Pagina:
        """GET. Ler não muda nada no portal."""
        pedido = urllib.request.Request(
            self._url(url), method="GET",
            headers={"User-Agent": HTTP.USER_AGENT_PADRAO})
        return self._pedir(pedido)

    def enviar(self, url: str, campos: list[tuple[str, str]], *,
               metodo: str = "POST") -> Pagina:
        """O formulário. POST NÃO SE REPETE AQUI: quem chama confere antes."""
        if metodo.upper() == "GET":
            consulta = urllib.parse.urlencode(campos)
            separador = "&" if "?" in url else "?"
            return self.abrir(url + (separador + consulta if consulta else ""))
        corpo, tipo = _multipart(campos)
        pedido = urllib.request.Request(
            self._url(url), data=corpo, method="POST",
            headers={"User-Agent": HTTP.USER_AGENT_PADRAO, "Content-Type": tipo})
        return self._pedir(pedido)


# ------------------------------------------------------------------ a página


def _documento(pagina: Pagina):
    from lxml import html as LH
    texto = pagina.texto.strip() or "<html><body></body></html>"
    # O `lxml` recusa texto com a declaração XML de codificação: ela sai antes.
    texto = re.sub(r"^<\?xml[^>]*\?>", "", texto)
    doc = LH.document_fromstring(texto)
    doc.make_links_absolute(pagina.url, resolve_base_href=True)
    return doc


def _texto_do_controle(el) -> str:
    partes = [el.text_content() or "", el.get("value") or "", el.get("title") or "",
              el.get("data-original-title") or "", el.get("aria-label") or ""]
    for i in el.iter("i", "span"):
        partes.append(i.get("class") or "")
    return normalizar(" ".join(partes))


def desafio(pagina: Pagina) -> str | None:
    """O sinal de CAPTCHA ou de segundo fator, se a página pede. Só lê."""
    texto = normalizar(pagina.texto)
    for sinal in SINAIS_DE_DESAFIO:
        if sinal in texto:
            return sinal
    try:
        doc = _documento(pagina)
    except Exception:  # noqa: BLE001 — página que nem se lê não é desafio
        return None
    for campo in doc.iter("input", "select", "textarea"):
        nome = f"{campo.get('name') or ''} {campo.get('id') or ''}"
        if CAMPOS_DE_DESAFIO.search(nome):
            return f"campo «{nome.strip()}»"
    return None


def _campo_de_senha(doc) -> Any:
    for campo in doc.iter("input"):
        if (campo.get("type") or "").lower() == "password":
            return campo
    return None


def esta_dentro(pagina: Pagina) -> bool:
    """A sessão entrou: a página não pede senha e oferece algum link do sistema."""
    doc = _documento(pagina)
    if _campo_de_senha(doc) is not None:
        return False
    return any((a.get("href") or "").startswith("http") for a in doc.iter("a"))


def _valores_do_formulario(form) -> list[tuple[str, str]]:
    """Os campos que o navegador mandaria, sem os botões (quem chama põe o seu)."""
    campos = []
    for el in form.iter("input", "select", "textarea"):
        nome = el.get("name")
        if not nome or el.get("disabled") is not None:
            continue
        tipo = (el.get("type") or "").lower()
        if el.tag == "input" and tipo in ("submit", "button", "image", "reset", "file"):
            continue
        if el.tag == "input" and tipo in ("checkbox", "radio") and el.get("checked") is None:
            continue
        if el.tag == "select":
            escolhida = [o for o in el.iter("option") if o.get("selected") is not None]
            opcao = (escolhida or list(el.iter("option")) or [None])[0]
            valor = "" if opcao is None else (opcao.get("value")
                                             if opcao.get("value") is not None
                                             else opcao.text_content())
            campos.append((nome, str(valor).strip()))
            continue
        valor = el.text_content() if el.tag == "textarea" else (el.get("value") or "")
        campos.append((nome, valor))
    return campos


def entrar(nav: Navegador, usuario: str, senha: str, *,
           url: str = URL_DO_PORTAL) -> Pagina:
    """O login. ESCREVE no portal só a sessão. Para no desafio; não repete."""
    if not str(usuario or "").strip() or not str(senha or ""):
        raise LoginRecusado("Falta o usuário ou a senha do portal da CRA no cofre "
                            f"(item «{NOME_NO_COFRE}», campos «usuario» e «senha»).")
    pagina = nav.abrir(url)
    sinal = desafio(pagina)
    if sinal:
        raise DesafioNoLogin(f"A entrada do portal pede mais que usuário e senha "
                             f"({sinal}). O robô não contorna: emita à mão.")
    if esta_dentro(pagina):
        return pagina
    doc = _documento(pagina)
    senha_el = _campo_de_senha(doc)
    form = None if senha_el is None else next(
        (a for a in senha_el.iterancestors("form")), None)
    if form is None:
        raise PaginaDesconhecida("Não achei o formulário de entrada do portal.")
    nome_senha = senha_el.get("name") or "senha"
    nome_usuario = None
    for campo in form.iter("input"):
        if (campo.get("type") or "text").lower() in ("text", "email") and campo.get("name"):
            nome_usuario = campo.get("name")
            break
    if not nome_usuario:
        raise PaginaDesconhecida("Não achei o campo do usuário no formulário do portal.")
    campos = [(n, v) for n, v in _valores_do_formulario(form)
              if n not in (nome_usuario, nome_senha)]
    botao = next((b for b in form.iter("button", "input")
                  if (b.get("type") or ("submit" if b.tag == "button" else "text")
                      ).lower() == "submit" and b.get("name")), None)
    if botao is not None:
        campos.append((botao.get("name"), botao.get("value") or ""))
    campos += [(nome_usuario, str(usuario).strip()), (nome_senha, str(senha))]
    resposta = nav.enviar(form.get("action") or pagina.url, campos,
                          metodo=(form.get("method") or "POST"))
    sinal = desafio(resposta)
    if sinal:
        raise DesafioNoLogin(f"Depois do usuário e da senha, o portal pediu mais "
                             f"({sinal}). O robô não contorna: emita à mão.")
    if not esta_dentro(resposta):
        raise LoginRecusado("O portal da CRA não aceitou o usuário e a senha do "
                            f"cofre (item «{NOME_NO_COFRE}»). O robô não tenta de "
                            "novo nesta rodada: confira a senha no cofre.")
    return resposta


def achar_link(pagina: Pagina, texto: str) -> str | None:
    """O endereço do link cujo texto é `texto` (ou o contém). Só lê.

    O link se acha pelo que a página ESCREVE, e o endereço é o que ela
    oferece — o token do `acao=` não se monta.
    """
    alvo = normalizar(texto)
    exatos, parecidos = [], []
    for a in _documento(pagina).iter("a"):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("javascript:", "#")) or href.endswith("#"):
            continue
        t = normalizar(a.text_content())
        if t == alvo:
            exatos.append(href)
        elif alvo in t:
            parecidos.append(href)
    return (exatos or parecidos or [None])[0]


def _titulos(doc) -> list[str]:
    return [normalizar(el.text_content())
            for el in doc.iter("h1", "h2", "h3", "h4", "h5", "title")] + [
        normalizar(el.text_content())
        for el in doc.xpath("//*[contains(concat(' ', normalize-space(@class), ' '),"
                            " ' caption ')]")]


def _formulario_do_periodo(doc):
    for form in doc.iter("form"):
        nomes = {c.get("name") for c in form.iter("input")}
        if {CAMPO_DESDE, CAMPO_ATE} <= nomes:
            return form
    return None


def _valor_do_campo(form, nome: str) -> str:
    campo = next((c for c in form.iter("input") if c.get("name") == nome), None)
    return "" if campo is None else (campo.get("value") or "").strip()


def abrir_boletos_de_repasse(nav: Navegador, inicio: Pagina, *,
                             desde: date, ate: date) -> Pagina:
    """Retorno → «Boletos de repasse», no período pedido. Só lê.

    A página abre em hoje até hoje; o período se preenche e o OK se envia —
    é consulta, não muda nada no portal. O que volta tem de trazer as datas
    pedidas: período ignorado em silêncio seria lista vazia por engano.
    """
    url = achar_link(inicio, "Boletos de repasse")
    if not url:
        retorno = achar_link(inicio, "Retorno")
        if retorno:
            url = achar_link(nav.abrir(retorno), "Boletos de repasse")
    if not url:
        raise PaginaDesconhecida("Não achei o menu Retorno → «Boletos de repasse» "
                                 "no portal da CRA.")
    pagina = nav.abrir(url)
    if pagina.status >= 400:
        raise PaginaDesconhecida(f"A página dos boletos de repasse respondeu "
                                 f"HTTP {pagina.status}.")
    doc = _documento(pagina)
    form = _formulario_do_periodo(doc)
    if form is None:
        if any(t.startswith("receber mensagens") for t in _titulos(doc)):
            raise MensagemPorLer(
                "Há mensagem do IEPTB por ler no portal da CRA, e ele não mostra os "
                "boletos enquanto isso. Leia e confirme a leitura em Mensagens, no "
                "portal; a rodada seguinte retoma.")
        raise PaginaDesconhecida("A página dos boletos de repasse não tem o período "
                                 "(data inicial e final) que se esperava.")
    datas = {CAMPO_DESDE: desde.strftime("%d/%m/%Y"), CAMPO_ATE: ate.strftime("%d/%m/%Y")}
    campos = [(n, datas.get(n, v)) for n, v in _valores_do_formulario(form)
              if n in CAMPOS_DA_CONSULTA]
    if any(b.get("name") == "confirmar" for b in form.iter("button", "input")):
        campos.append(("confirmar", ""))
    pagina = nav.enviar(form.get("action") or pagina.url, campos)
    if pagina.status >= 400:
        raise PaginaDesconhecida(f"A consulta dos boletos de repasse respondeu "
                                 f"HTTP {pagina.status}.")
    form = _formulario_do_periodo(_documento(pagina))
    if form is None or any(_valor_do_campo(form, n) != v for n, v in datas.items()):
        raise PaginaDesconhecida("O portal não aplicou o período pedido aos boletos de "
                                 "repasse: a lista não se lê.")
    return pagina


# ------------------------------------------------------------------ as tabelas

_CHAVES = {"conta": "conta", "geracao": "geracao", "retorno": "retorno",
           "nosso numero": "nosso_numero", "repasse": "repasse", "taxa": "taxa",
           "valor": "valor", "situacao": "situacao", "movimento": "movimento"}


def _chave(cabecalho: str) -> str:
    n = normalizar(cabecalho)
    for prefixo, chave in _CHAVES.items():
        if n.startswith(prefixo):
            return chave
    return n


def _secao(tabela, cabecalhos: list[str]) -> str | None:
    """Qual das três listas é esta tabela: pelos cabeçalhos próprios dela ou,
    na falta, pelo título que vem antes."""
    if any(el.get("id") == ID_DOS_BOLETOS for el in (tabela, *tabela.iterancestors())):
        return BOLETOS
    if "nosso_numero" in cabecalhos and "acoes" in cabecalhos:
        return EXCLUIDOS
    if "movimento" in cabecalhos and "nosso_numero" not in cabecalhos:
        return PENDENTES
    no = tabela
    for _ in range(5):
        irmaos = list(no.itersiblings(preceding=True))[:4]
        for irmao in irmaos:
            if irmao.tag in ("table", "script", "style"):
                continue
            t = normalizar(irmao.text_content())[-200:]
            if "pendentes de geracao" in t:
                return PENDENTES
            if "excluido" in t:
                return EXCLUIDOS
            if "boleto" in t:
                return BOLETOS
        no = no.getparent()
        if no is None:
            break
        legenda = no.find("caption")
        if legenda is not None:
            t = normalizar(legenda.text_content())
            if "pendentes de geracao" in t:
                return PENDENTES
            if "excluido" in t:
                return EXCLUIDOS
    if "nosso_numero" in cabecalhos:
        return BOLETOS
    if "movimento" in cabecalhos:
        return PENDENTES
    return None


def _links_da_linha(tr) -> list[dict]:
    saida = []
    for a in tr.iter("a"):
        href = (a.get("href") or "").strip()
        if href and not href.startswith("javascript:") and not href.endswith("#"):
            rotulos = [normalizar(x) for x in (a.text_content(), a.get("title"),
                                               a.get("data-original-title"))]
            saida.append({"texto": _texto_do_controle(a), "href": href,
                          "rotulos": [r for r in rotulos if r]})
    return saida


def ler_boletos(pagina: Pagina) -> dict[str, list[dict]]:
    """As três listas da página «Boletos de repasse». Só lê.

    Cada linha é um dicionário pelos cabeçalhos da tabela (`conta`,
    `geracao`, `retorno`, `nosso_numero`, `repasse`, `taxa`, `valor`,
    `situacao`, `movimento`), mais os valores lidos (`*_centavos`, `*_em`) e
    os links da linha. A lista que não se reconhece fica de fora — e, se não
    se reconhece a dos boletos, a página não é a que se espera.
    """
    doc = _documento(pagina)
    quadro: dict[str, list[dict]] = {BOLETOS: [], PENDENTES: [], EXCLUIDOS: []}
    achou = False
    for tabela in doc.iter("table"):
        ths = tabela.xpath(".//thead//th") or tabela.xpath(".//tr[1]/th")
        cabecalhos = [_chave(th.text_content()) for th in ths]
        if not ({"conta"} <= set(cabecalhos)
                and ({"nosso_numero"} & set(cabecalhos)
                     or {"movimento"} & set(cabecalhos))):
            continue
        secao = _secao(tabela, cabecalhos)
        if secao is None:
            continue
        achou = achou or secao == BOLETOS
        linhas = tabela.xpath(".//tbody/tr") or tabela.xpath(".//tr[td]")
        for tr in linhas:
            celulas = tr.xpath("./td")
            if len(celulas) < 2:
                continue
            linha = {cabecalhos[i]: " ".join(c.text_content().split())
                     for i, c in enumerate(celulas[:len(cabecalhos)])}
            if not any(linha.values()) or len(celulas) == 1:
                continue
            for k in ("repasse", "taxa", "valor"):
                linha[f"{k}_centavos"] = centavos(linha.get(k))
            for k in ("geracao", "retorno", "movimento"):
                linha[f"{k}_em"] = data_iso(linha.get(k))
            linha["nosso_numero"] = nosso_numero(linha.get("nosso_numero"))
            linha["situacao_norm"] = normalizar(linha.get("situacao"))
            linha["links"] = _links_da_linha(tr)
            quadro[secao].append(linha)
    if not achou:
        raise PaginaDesconhecida("A página dos boletos de repasse não tem as listas "
                                 "que se esperava (boletos e pendentes de geração).")
    return quadro


def _centavos_da_lista(valor: Any) -> int | None:
    """O valor do JSON: «4.321,09», «4321.09» ou número. None quando é outra coisa.

    «4.321» não se lê: tanto pode ser mil e tantos como um e pouco."""
    if isinstance(valor, bool):
        return None
    texto = re.sub(r"^R\$\s*", "", str(valor if valor is not None else "").strip())
    if re.fullmatch(r"\d{1,3}(\.\d{3})*,\d{2}|\d+,\d{2}", texto):
        return centavos(texto)
    if isinstance(valor, (int, float)) or re.fullmatch(r"\d+\.\d{2}", texto):
        try:
            total = Decimal(texto) * 100
        except InvalidOperation:
            return None
        return int(total) if total == total.to_integral_value() and total >= 0 else None
    return None


def _dia_da_lista(valor: Any) -> str | None:
    """A data do movimento: «2026-10-26…» ou «26/10/2026»."""
    achado = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(valor or ""))
    if not achado:
        return data_iso(valor)
    try:
        return date(*(int(x) for x in achado.groups())).isoformat()
    except ValueError:
        return None


def _ler_lista_de_pendentes(pagina: Pagina) -> list[dict]:
    """O JSON da lista dos pendentes. Linha que não se entende é recusa."""
    recusa = PaginaDesconhecida("A lista dos boletos pendentes de geração não veio como "
                                "se esperava: não dá para dizer se há pendente.")
    if pagina.status >= 400:
        raise PaginaDesconhecida(f"A lista dos boletos pendentes de geração respondeu "
                                 f"HTTP {pagina.status}.")
    try:
        dados = json.loads(pagina.texto)
    except ValueError as erro:
        raise recusa from erro
    linhas = (dados.get("data") if isinstance(dados, dict) and not dados.get("error")
              else None)
    if not isinstance(linhas, list):
        raise recusa
    # O CARTÓRIO DA LINHA (`idCartorio`): a lista é a do cartório que entrou, e
    # uma linha de outro cartório seria um boleto de outro cartório gerado por
    # este. O robô não sabe o número do seu, mas sabe que é um só: lista com
    # mais de um é recusa (verificação da 07, 07/12/2026, achado B4).
    cartorios = {str(x.get("idCartorio")).strip() for x in linhas
                 if isinstance(x, dict) and str(x.get("idCartorio") or "").strip()}
    if len(cartorios) > 1:
        raise PaginaDesconhecida("A lista dos boletos pendentes de geração traz linhas de "
                                 "mais de um cartório: o robô não gera nada por ela.")
    saida = []
    for x in linhas:
        if not isinstance(x, dict):
            raise recusa
        conta = " ".join(str(x.get("contaCraNome") or "").split())
        dia, valor = _dia_da_lista(x.get("dataMovimento")), _centavos_da_lista(x.get("valor"))
        if not conta or dia is None or valor is None:
            raise recusa
        aguarda = str(x.get("registroViaRemessa") or "") == "1"
        saida.append({"conta": conta, "movimento": dia, "movimento_em": dia,
                      "repasse": str(x.get("valor")), "repasse_centavos": valor,
                      "situacao": "Aguardando remessa" if aguarda else "BOLETO NÃO GERADO",
                      "aguarda_remessa": aguarda, "origem": DA_LISTA, "links": [],
                      "id_cartorio": str(x.get("idCartorio") or "").strip() or None})
    return saida


def _pendentes_na_tabela(doc) -> bool:
    """A tabela dos pendentes diz alguma coisa (linha ou «não existem resultados»)."""
    for tabela in doc.iter("table"):
        ths = tabela.xpath(".//thead//th") or tabela.xpath(".//tr[1]/th")
        if _secao(tabela, [_chave(th.text_content()) for th in ths]) != PENDENTES:
            continue
        for tr in tabela.xpath(".//tr[td]"):
            if len(tr.xpath("./td")) > 1 or \
                    "nao existem resultados" in normalizar(tr.text_content()):
                return True
    return False


def ler_quadro(nav: Navegador, pagina: Pagina) -> dict[str, list[dict]]:
    """As três listas, com os pendentes da lista que o script buscaria. Só lê.

    É a leitura que vale: `ler_boletos` só enxerga o que a página traz, e a
    tabela dos pendentes chega vazia. Sem a lista e sem linha na tabela,
    recusa: vazio sem resposta não é «nada pendente».
    """
    quadro = ler_boletos(pagina)
    doc = _documento(pagina)
    pelo_script = doc.xpath(f"//*[@id='{TABELA_DOS_PENDENTES}']") or any(
        SCRIPT_DOS_PENDENTES in (s.get("src") or "") for s in doc.iter("script"))
    if pelo_script:
        quadro[PENDENTES] = _ler_lista_de_pendentes(
            nav.abrir(urllib.parse.urljoin(pagina.url, LISTA_DE_PENDENTES)))
    elif not _pendentes_na_tabela(doc):
        raise PaginaDesconhecida("Não achei de onde vem a lista dos boletos pendentes de "
                                 "geração: não dá para dizer se há pendente.")
    return quadro


def em_aberto(boleto: dict) -> bool:
    """«AGUARDANDO PAGAMENTO» — o único que o robô registra como guia nova."""
    return "aguardando" in boleto.get("situacao_norm", "")


def pago(boleto: dict) -> bool:
    """A situação que o portal mostra depois do pagamento: «PAGO» (visto em
    01/12/2026). Vale como palavra inteira — «PAGAMENTO» não conta."""
    return re.search(r"\bpago\b", boleto.get("situacao_norm", "")) is not None


# ------------------------------------------------------------------ gerar


@dataclass
class TelaDeGeracao:
    """O formulário «Gerar boleto», lido e conferido. Nada foi enviado ainda."""
    url: str
    metodo: str
    campos: list[tuple[str, str]]


def _link_de_gerar(doc) -> str:
    hrefs = []
    for a in doc.iter("a"):
        href = (a.get("href") or "").strip()
        if "gerar boleto" not in _texto_do_controle(a):
            continue
        if not href or href.startswith("javascript:") or href.endswith("#"):
            raise PaginaDesconhecida("O «GERAR BOLETO» do portal depende de script; o "
                                     "robô não o aciona.")
        if href not in hrefs:
            hrefs.append(href)
    if not hrefs:
        raise PaginaDesconhecida("Não achei o «GERAR BOLETO» na página dos boletos de "
                                 "repasse.")
    if len(hrefs) > 1:
        raise PaginaDesconhecida("Há mais de um «GERAR BOLETO» na página: o robô não "
                                 "escolhe.")
    return hrefs[0]


def _formulario_de_geracao(doc):
    for form in doc.iter("form"):
        if any(c.get("name") == CAMPO_DO_RETORNO for c in form.iter("input")):
            return form
    return None


def abrir_tela_de_geracao(nav: Navegador, pagina: Pagina) -> TelaDeGeracao:
    """Segue o «GERAR BOLETO» da lista e confere a tela. SÓ LÊ (um GET).

    A tela tem de ser a vista em 04/12/2026: o campo «Retorno» e os dois
    ocultos, nenhum seletor, nenhuma caixa de texto, e o «OK» (`confirmar`)
    como único envio. Qualquer outra coisa é `PaginaDesconhecida` — e nada se
    envia.
    """
    tela = nav.abrir(_link_de_gerar(_documento(pagina)))
    if tela.status >= 400:
        raise PaginaDesconhecida(f"A tela «Gerar boleto» respondeu HTTP {tela.status}.")
    doc = _documento(tela)
    form = _formulario_de_geracao(doc)
    if form is None:
        raise PaginaDesconhecida("A tela «Gerar boleto» não tem o campo «Retorno» que "
                                 "se esperava: o robô não preenche tela que não conhece.")
    nomes = {el.get("name") for el in form.iter("input", "select", "textarea")
             if el.get("name") and (el.get("type") or "").lower()
             not in ("submit", "button", "reset")}
    caixas = [el for el in form.iter("select", "textarea")]
    envios = [el for el in form.iter("button", "input")
              if (el.get("type") or ("submit" if el.tag == "button" else "")).lower()
              in ("submit", "image")]
    if nomes != CAMPOS_DA_GERACAO or caixas or \
            [el.get("name") for el in envios] != ["confirmar"] or \
            (form.get("method") or "").upper() != "POST":
        raise PaginaDesconhecida(
            "A tela «Gerar boleto» mudou (campos: "
            f"{', '.join(sorted(n for n in nomes if n))}): o robô não preenche tela "
            "que não conhece. Gere à mão.")
    return TelaDeGeracao(url=form.get("action") or tela.url,
                         metodo="POST",
                         campos=_valores_do_formulario(form))


def enviar_geracao(nav: Navegador, tela: TelaDeGeracao, *, retorno: date) -> Pagina:
    """Preenche «Retorno» e clica «OK». ESCREVE NO PORTAL. Uma vez, e não repete.

    Quem chama grava a marca da geração ANTES e confere DEPOIS, relendo a
    lista: o que esta resposta diz não basta para dizer que o boleto saiu.
    """
    campos = [(n, retorno.strftime("%d/%m/%Y") if n == CAMPO_DO_RETORNO else v)
              for n, v in tela.campos]
    resposta = nav.enviar(tela.url, campos + [("confirmar", "")])
    if resposta.status >= 400:
        raise PortalError(f"O portal respondeu HTTP {resposta.status} ao «OK» da "
                          f"geração. Confira no portal se o boleto saiu.")
    return resposta


def tela_de_geracao_voltou(resposta: Pagina) -> bool:
    """A resposta do «OK» é a mesma tela, de novo: o portal recusou a data ou
    pede mais um passo. Só lê."""
    try:
        return _formulario_de_geracao(_documento(resposta)) is not None
    except Exception:  # noqa: BLE001 — resposta que nem se lê não é a tela
        return False


def link_do_pdf(boleto: dict) -> str | None:
    """O link do PDF do boleto, na linha dele. Só lê.

    Vale primeiro o rótulo exato «Boleto». Os detalhamentos do repasse são PDF
    também, e os retornos são outra tela: nenhum deles é o boleto. Link que
    escreve no portal (excluir, remover, cancelar, gerar) nunca se abre.
    """
    links = [k for k in (boleto.get("links") or ())
             if not re.search(r"detalhamento|\bretornos?\b|exclu|remov|cancel|gerar",
                              k["texto"])]
    for link in links:
        if {"boleto", "imprimir boleto"} & set(link.get("rotulos") or ()):
            return link["href"]
    preferidos = ("pdf", "imprimir", "print", "segunda via", "2a via", "visualizar",
                  "download", "baixar", "barcode", "boleto")
    for palavra in preferidos:
        for link in links:
            if palavra in link["texto"]:
                return link["href"]
    return None


# ------------------------------------------------------------------ o PDF


_RX_LINHA = re.compile(
    r"(\d{5})\.?\s?(\d{5})\s+(\d{5})\.?\s?(\d{6})\s+(\d{5})\.?\s?(\d{6})\s+(\d)\s+(\d{14})")


def texto_do_pdf(conteudo: bytes) -> str:
    """O texto do PDF, pelo `pypdf` — o leitor de PDF da casa."""
    from pypdf import PdfReader
    try:
        leitor = PdfReader(io.BytesIO(conteudo))
        return "\n".join((p.extract_text() or "") for p in leitor.pages)
    except Exception as erro:  # noqa: BLE001 — PDF que não se lê vira recusa
        raise PortalError(f"O PDF do boleto não se lê: {type(erro).__name__}.") from erro


def ler_boleto_pdf(conteudo: bytes) -> dict:
    """O que o PDF do boleto diz. Só lê.

    A LINHA DIGITÁVEL MANDA: ela se confere pelos dígitos (a régua da casa,
    `despesas.ler_codigo_de_barras`) e traz o valor e o vencimento por dentro.
    O nosso número, o valor e o vencimento IMPRESSOS se leem também, e quem
    chama confere um contra o outro.
    """
    import despesas as DP
    texto = texto_do_pdf(conteudo)
    plano = " ".join(texto.split())
    achado = _RX_LINHA.search(plano)
    linha = "".join(achado.groups()) if achado else ""
    if not linha:
        # O PDF que sai sem espaço entre os blocos: a linha que tem 47 dígitos.
        linha = next((d for d in (so_digitos(x) for x in texto.splitlines())
                      if len(d) == 47), "")
    if not linha:
        raise PortalError("Não achei a linha digitável no PDF do boleto.")
    try:
        lido = DP.ler_codigo_de_barras(linha)
    except DP.DespesaError as erro:
        raise PortalError(f"A linha digitável do PDF não confere: {erro}") from erro
    norm = normalizar(plano)
    # Até 80 letras entre o rótulo e a data: o boleto da CRA-MA imprime
    # «Vencimento Pagável preferencialmente nas agências Bradesco 05/11/2026»
    # (data fictícia).
    venc = re.search(r"vencimento\D{0,80}?(\d{2}/\d{2}/\d{4})", norm)
    valor = re.search(r"valor do documento\D{0,30}?(\d{1,3}(?:\.\d{3})*,\d{2})", norm)
    return {"linha_digitavel": linha, "barras": lido["barras"],
            "valor_centavos": lido["valor_centavos"],
            "vencimentos": lido["vencimentos"],
            "nosso_numero": _nosso_numero_do_pdf(norm),
            "vencimento_impresso": data_iso(venc.group(1)) if venc else None,
            "valor_impresso_centavos": centavos(valor.group(1)) if valor else None,
            "beneficiario": _beneficiario_do_pdf(norm)}


#: Carteira, número e dígito, como o boleto do Bradesco imprime:
#: «09/00000043210-9» (número fictício).
_RX_NOSSO_COM_CARTEIRA = re.compile(r"(?<![\d/])\d{2,3}/(\d{6,17})-\s?([0-9p])\b")

#: Rótulos do boleto que a régua antiga tomava por nome do beneficiário.
_RX_ROTULO = re.compile(r"agencia|codigo|especie|quantidade|nosso numero|data d")


def _nosso_numero_do_pdf(norm: str) -> str:
    """O nosso número impresso, com o dígito, como a lista do portal o mostra.

    O PDF REAL DA CRA-MA (lido em 02/12/2026) imprime «Data do
    processamento» e «Nosso número» lado a lado, e o texto sai «nosso numero
    02/12/2026 00000043210 … 09/00000043210-9» (números fictícios). A régua
    antiga juntava a data com o número (`0212202600000043210`), e a
    conferência com a lista
    (`00000432109`) recusava o boleto verdadeiro. A data é a da impressão e
    muda a cada download: não entra. Vale primeiro a forma carteira/número-
    dígito; sem ela, o número depois do rótulo, sem as datas do caminho.
    """
    achado = _RX_NOSSO_COM_CARTEIRA.search(norm)
    if achado:
        return nosso_numero(achado.group(1) + achado.group(2))
    sem_datas = re.sub(r"\b\d{2}/\d{2}/\d{4}\b", " ", norm)
    achado = re.search(r"nosso numero\D{0,30}?([\d][\d./ -]{4,30}\d(?:\s?-?\s?p\b)?)",
                       sem_datas)
    return nosso_numero(achado.group(1)) if achado else ""


def _beneficiario_do_pdf(norm: str) -> str:
    """O nome do beneficiário, nunca um rótulo do boleto.

    No PDF real (02/12/2026) o cabeçalho «Cedente Agência/Código do cedente
    Espécie Quantidade» vem antes do nome, e a régua antiga devolvia esse
    cabeçalho, que ia para a despesa. Agora o candidato que é rótulo cai, e o
    nome se lê também depois de «código do cedente», até o primeiro número.
    """
    regras = (
        r"(?:beneficiario|cedente)\s*:?\s*([a-z0-9 .&/-]{3,80}?)"
        r"(?:\s+(?:cnpj|cpf|agencia|ag\.|endereco|nosso)\b|$)",
        # Os rótulos que a coluna do lado imprime antes do nome se pulam.
        r"codigo do cedente\s+(?:(?:especie|quantidade|nosso numero)\s+)*"
        r"(\(?[a-z][^\d]{3,90}?)\s+\d",
    )
    for regra in regras:
        nomes = [n for n in (a.group(1).strip(" -") for a in re.finditer(regra, norm))
                 if len(n) >= 3 and not _RX_ROTULO.search(n)]
        if nomes:
            # O PDF real imprime o nome duas vezes, uma cortada pela coluna do
            # lado («… de tit do») e outra inteira: vale a mais longa.
            return max(nomes, key=len).upper()
    return ""
