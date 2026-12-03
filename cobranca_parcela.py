"""A COBRANÇA PELA PARCELA EXPRESS — boleto, Pix e cartão no mesmo link.

O CONTRATO (OpenAPI de parceiros em docs.parcelaexpress.com.br, lida em
05/11/2026)
    Base de teste: https://sandbox.parcelaexpress.com.br
    Base de produção: https://api-prod.parcelaexpress.com.br
    (o portal CartExpress, cartorios.parcelaexpress.com.br, usa essa base)
    Toda chamada depois do login leva `Authorization: Bearer` com JWT.

    - Login: POST /v2/auth/login {email, password} → id_token e refresh_token
      (OpenAPI V2, sandbox.parcelaexpress.com.br/v2-json, lida em 10/11/2026;
      sem expires_in, vale a VIDA_DO_TOKEN). Se a Parcela responder 404, a
      frase traz o caminho: não se troca o endereço em silêncio.
    - Maquininha (OpenAPI V1, v1-json): POST /v1/pos/payments/{seller_id};
      a venda se consulta por GET /v1/sellers/{sellerId}/sales/{saleId} ou,
      sem o id, por GET /v1/sellers/{sellerId}/sales/{serviceId}/service-id.
      A venda recusada volta com status failed, refused ou abort e o motivo
      em refused_reason.
    - Cobrança do protocolo: POST /v1/payment-links
      {amount em centavos, description, expires_in, payer, seller_id,
      payment_methods: pix, billet e card}
      → {id, url, token, status}. Um link só: o cliente escolhe Pix, boleto
      ou cartão. Não se emite um boleto e um Pix separados — seriam duas
      cobranças do mesmo ato.
    - Consultar: GET /v1/sellers/{sellerId}/payment-links (autenticado).
    - Cancelar: POST /v1/payment-links/sellers/{sellerId}/{id}/cancel.

    O PDF do boleto não vem neste link. A tela mostra o endereço. A linha
    digitável e o Pix copia-e-cola entram na ficha quando a consulta os traz
    (billet_data ou o bloco do Pix). Sem eles, o pagamento é o link.

NADA AQUI LANÇA NO CAIXA. A Parcela paga entra no caixa geral em
`cobranca.entrar_no_caixa_geral`, quando a resposta é gravada.
"""
from __future__ import annotations

import json
import re
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

import cobranca as CB
from cobranca_banco import (
    BancoError,
    CredencialAusente,
    CredencialTrancada,
    Indisponivel,
    Recusa,
)
from despesas_inter import Resposta

ENDERECOS = {
    "producao": "https://api-prod.parcelaexpress.com.br",
    "sandbox": "https://sandbox.parcelaexpress.com.br",
}
CAMINHO_DO_TOKEN = "/v2/auth/login"
NOME_NO_COFRE = "banco_parcela"
ARQUIVO_DA_CREDENCIAL = "banco_parcela.cred"
CAMPOS_DA_CREDENCIAL = ("email", "senha", "seller_id")
CAMPO_DA_MAQUININHA = "terminal_id"
ROTULOS_DA_CREDENCIAL = {
    "email": "E-mail do portal Parcela Express",
    "senha": "Senha do portal Parcela Express",
    "seller_id": "sellerId do estabelecimento",
    "terminal_id": "Código da maquininha (terminal_id)",
}
PRAZO_SEGUNDOS = 30
VIDA_DO_TOKEN = 50 * 60
FORMAS = ("pix", "billet", "card")

SITUACAO_PAGA = frozenset({
    "PAID", "SUCCEEDED", "CAPTURED", "PAID_OUT",
})
SITUACAO_CANCELADA = frozenset({"CANCELED", "CANCELLED", "VOIDED", "INACTIVE"})
SITUACAO_BAIXADA = frozenset({"EXPIRED", "EXPIRADO"})
# Só na MAQUININHA: a venda recusada não volta a ser cobrada. No link, a
# tentativa recusada de um cartão não encerra o link: o cliente tenta de novo.
RECUSADA_NA_MAQUINA = frozenset({"FAILED", "REFUSED", "ABORT"})
# HOTFIX-2026-11-12-COBRANCA-BAIXADA: venda ainda esperando o pagamento. Link expirado
# com venda assim (boleto gerado no link) NAO e cobranca baixada.
VENDA_EM_ANDAMENTO = frozenset({
    "PENDING", "PENDING_CAPTURE", "IN_PROGRESS_CAPTURE", "WAITING_CONFIRMATION",
    "WAITING_CASHIN", "CAPTURE_NEAR_EXPIRATION",
})
FORMA = {
    "PIX": "PIX",
    "PIX_POS": "PIX",
    "BILLET": "BOLETO",
    "BOLETO": "BOLETO",
    "CREDIT": "CARTAO",
    "DEBIT": "CARTAO",
    "CARD": "CARTAO",
}

Transporte = Callable[..., Resposta]


def _pasta(pasta: Any = None):
    from pathlib import Path
    if pasta:
        return Path(pasta)
    import centrais_cred
    return centrais_cred.pasta_de_dados()


def _cofre():
    try:
        import automacao_cofre  # type: ignore
    except ImportError:
        return None
    return automacao_cofre


def credencial(pasta: Any = None) -> dict:
    cofre = _cofre()
    if cofre is not None:
        try:
            campos = cofre.ler(NOME_NO_COFRE)
        except Exception as erro:
            if getattr(erro, "cofre_trancado", False) or "Trancad" in type(erro).__name__:
                raise CredencialTrancada(
                    "O cofre está trancado: o oficial precisa desbloqueá-lo "
                    "para a cobrança andar.") from erro
            campos = None
        if campos:
            return dict(campos)
    import cofre_cred
    campos = cofre_cred.ler(_pasta(pasta), ARQUIVO_DA_CREDENCIAL)
    if campos:
        return dict(campos)
    raise CredencialAusente(
        "A credencial da Parcela Express não foi cadastrada "
        "(Cobrança → Configuração).")


def conferir_credencial(campos: Mapping[str, Any]) -> dict:
    limpos = {c: str(campos.get(c) or "").strip() for c in CAMPOS_DA_CREDENCIAL}
    faltam = [ROTULOS_DA_CREDENCIAL[c] for c, v in limpos.items() if not v]
    if faltam:
        raise CB.CobrancaError(
            "Faltam na credencial da Parcela Express: " + "; ".join(faltam) + ".")
    if "@" not in limpos["email"] or len(limpos["email"]) < 6:
        raise CB.CobrancaError("O e-mail da Parcela Express não está completo.")
    if len(limpos["seller_id"]) < 8:
        raise CB.CobrancaError("O sellerId da Parcela Express está curto demais.")
    maquina = str(campos.get(CAMPO_DA_MAQUININHA) or "").strip()
    if maquina and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", maquina):
        raise CB.CobrancaError(
            "O código da maquininha só pode ter letras, números, _ e -.")
    limpos[CAMPO_DA_MAQUININHA] = maquina
    return limpos


def gravar_credencial(campos: Mapping[str, Any], pasta: Any = None) -> dict:
    limpos = conferir_credencial(campos)
    if not limpos.get(CAMPO_DA_MAQUININHA):
        try:
            anterior = credencial(pasta)
        except BancoError:
            anterior = {}
        limpos[CAMPO_DA_MAQUININHA] = str(anterior.get(CAMPO_DA_MAQUININHA) or "").strip()
    cofre = _cofre()
    if cofre is not None:
        try:
            cofre.gravar(NOME_NO_COFRE, limpos, tipo="API", por="cobranca")
        except Exception as erro:
            raise CB.CobrancaError(
                f"O cofre não gravou a credencial da Parcela Express: {erro}") from erro
        return {"onde": "cofre", "terminal_id": limpos.get(CAMPO_DA_MAQUININHA, "")}
    import cofre_cred
    base = _pasta(pasta)
    base.mkdir(parents=True, exist_ok=True)
    try:
        cofre_cred.gravar(base, ARQUIVO_DA_CREDENCIAL, limpos)
        conferido = cofre_cred.ler(base, ARQUIVO_DA_CREDENCIAL)
    except (OSError, cofre_cred.CofreError) as erro:
        raise CB.CobrancaError(
            f"A credencial da Parcela Express não foi gravada: {erro}.") from erro
    if any(conferido.get(k, "") != v for k, v in limpos.items()):
        raise CB.CobrancaError(
            "A credencial da Parcela Express não voltou igual na conferência.")
    return {"onde": "arquivo cifrado da pasta de dados",
            "terminal_id": limpos.get(CAMPO_DA_MAQUININHA, "")}


def resumo_da_credencial(pasta: Any = None) -> dict | None:
    cofre = _cofre()
    if cofre is not None:
        try:
            cofre.metadados(NOME_NO_COFRE)
        except Exception as erro:
            if type(erro).__name__ == "ItemInexistente":
                return None
            return {"erro": str(erro)}
        return {"onde": "cofre"}
    try:
        campos = credencial(pasta)
    except BancoError:
        return None
    return {"onde": "arquivo cifrado", "email": campos.get("email", ""),
            "terminal_id": campos.get(CAMPO_DA_MAQUININHA, "")}


def transporte_https(prazo: int = PRAZO_SEGUNDOS) -> Transporte:
    contexto = ssl.create_default_context()
    contexto.minimum_version = ssl.TLSVersion.TLSv1_2

    def chamar(metodo: str, url: str, *, json_corpo: Any = None,
               cabecalhos: dict | None = None) -> Resposta:
        cab = dict(cabecalhos or {})
        dados = None
        if json_corpo is not None:
            dados = json.dumps(json_corpo).encode("utf-8")
            cab["Content-Type"] = "application/json"
        pedido = urllib.request.Request(url, data=dados, method=metodo, headers=cab)
        try:
            with urllib.request.urlopen(pedido, timeout=prazo, context=contexto) as r:
                status, tipo, bruto = r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as erro:
            status, tipo, bruto = erro.code, erro.headers.get("Content-Type", ""), erro.read()
        except urllib.error.URLError as erro:
            raise Indisponivel(f"A Parcela Express não respondeu: {erro.reason}.") from erro
        if re.search(r"json", tipo or "", re.I) or (bruto[:1:] in (b"{", b"[")):
            try:
                return Resposta(status, json.loads(bruto.decode("utf-8") or "{}"), tipo)
            except ValueError:
                return Resposta(status, bruto, tipo)
        return Resposta(status, bruto, tipo)

    return chamar


def _frase(corpo: Any) -> str:
    """Mensagens de validação, limitadas; não expõe target/value/headers."""
    fila = [corpo]
    partes = []
    for _ in range(40):
        if not fila:
            break
        atual = fila.pop(0)
        if isinstance(atual, dict):
            for chave in ("message", "error", "erro", "detail", "errors"):
                if atual.get(chave):
                    fila.append(atual[chave])
            if isinstance(atual.get("constraints"), dict):
                fila.extend(list(atual["constraints"].values())[:10])
        elif isinstance(atual, list):
            fila.extend(atual[:10])
        elif isinstance(atual, (bytes, bytearray)):
            # Resposta fora do JSON (texto ou HTML de erro): o texto, sem tags.
            texto = bytes(atual[:4000]).decode("utf-8", "replace")
            fila.append(re.sub(r"<[^>]*>", " ", texto))
        elif isinstance(atual, str):
            frase = CB._texto(atual, 300)
            if frase and frase not in partes:
                partes.append(frase)
    return " · ".join(partes)[:600]


def _primeiro(corpo: Mapping[str, Any], *chaves: str) -> str:
    fila: list[Any] = [corpo]
    vistos = 0
    while fila and vistos < 40:
        atual = fila.pop(0)
        vistos += 1
        if not isinstance(atual, dict):
            continue
        for chave in chaves:
            if atual.get(chave) not in (None, ""):
                return str(atual[chave])
        for valor in atual.values():
            if isinstance(valor, dict):
                fila.append(valor)
    return ""


class ClienteCobrancaParcela:
    """A API de links da Parcela Express, por um transporte injetável."""

    banco = CB.PARCELA
    fornece_pdf = False

    def __init__(self, ambiente: str, transporte: Transporte, campos: dict):
        self.ambiente = ambiente if ambiente in ENDERECOS else "sandbox"
        self.base = ENDERECOS[self.ambiente]
        self._transporte = transporte
        self._campos = conferir_credencial(campos)
        self._token = ""
        self._token_ate = 0.0

    def _cab(self) -> dict:
        return {"Authorization": f"Bearer {self._token_de_acesso()}",
                "Accept": "application/json"}

    def _token_de_acesso(self) -> str:
        if self._token and time.time() < self._token_ate:
            return self._token
        r = self._transporte(
            "POST", self.base + CAMINHO_DO_TOKEN,
            json_corpo={"email": self._campos["email"],
                        "password": self._campos["senha"]},
            cabecalhos={"Accept": "application/json"})
        if r.status >= 500 or r.status == 429:
            raise Indisponivel(
                f"A Parcela Express não entregou o token (HTTP {r.status}).")
        if r.status == 404:
            raise Recusa(
                "A Parcela Express não tem o login em "
                f"{CAMINHO_DO_TOKEN} (HTTP 404). Confirme o endereço com a "
                "Parcela Express.")
        if r.status not in (200, 201) or not isinstance(r.corpo, dict):
            raise Recusa(_frase(r.corpo) or
                         f"A Parcela Express recusou o login (HTTP {r.status}).")
        token = str(r.corpo.get("access_token") or r.corpo.get("token")
                    or r.corpo.get("id_token") or "").strip()
        if not token:
            raise Recusa("A Parcela Express aceitou o login sem devolver o token.")
        vida = r.corpo.get("expires_in") or r.corpo.get("expiresIn") or VIDA_DO_TOKEN
        try:
            segundos = min(int(vida), 8 * 3600)
        except (TypeError, ValueError):
            segundos = VIDA_DO_TOKEN
        self._token = token
        self._token_ate = time.time() + max(60, segundos - 60)
        return token

    def _ir(self, metodo: str, caminho: str, **kw) -> Resposta:
        try:
            return self._transporte(metodo, self.base + caminho,
                                    cabecalhos=self._cab(), **kw)
        except Indisponivel:
            raise
        except Recusa:
            raise

    def corpo(self, c: Mapping[str, Any]) -> dict:
        end = CB.endereco(c)
        pagador: dict[str, Any] = {
            "name": CB._texto(c["pagador_nome"], 80),
            "document": c["pagador_documento"],
        }
        if c.get("pagador_email"):
            pagador["email"] = c["pagador_email"]
        if end.get("logradouro") and end.get("cep"):
            pagador["address"] = {
                "street": CB._texto(end.get("logradouro"), 80),
                "number": CB._texto(end.get("numero") or "S/N", 10),
                "zipcode": CB.digitos(end.get("cep"))[:8],
                "city": CB._texto(end.get("cidade"), 40),
                "state": CB._texto(end.get("uf"), 2),
                "district": CB._texto(end.get("bairro"), 40),
                "complement": CB._texto(end.get("complemento"), 40),
            }
        return {
            "amount": int(c["valor"]),
            "description": CB._texto(c.get("mensagem") or f"Protocolo {c.get('seu_numero')}", 180),
            "expires_in": f"{c['vencimento']}T23:59:59Z",
            "payer": pagador,
            "payment_methods": list(FORMAS),
            "seller_id": self._campos["seller_id"],
            "link_title": f"Protocolo {c.get('seu_numero') or ''}".strip(),
        }

    def emitir(self, c: Mapping[str, Any]) -> str:
        if str(c.get("forma_pedida") or "").upper() in CB.FORMAS_NA_MAQUINA:
            return self._emitir_na_maquina(c)
        r = self._ir("POST", "/v1/payment-links", json_corpo=self.corpo(c))
        if r.status in (200, 201) and isinstance(r.corpo, dict):
            achado = str(r.corpo.get("token") or r.corpo.get("id") or "").strip()
            if achado:
                return achado
        if r.status >= 500:
            raise Indisponivel(f"A Parcela Express não emitiu (HTTP {r.status}).")
        raise Recusa(_frase(r.corpo) or
                     f"A Parcela Express recusou a emissão (HTTP {r.status}).")

    def _emitir_na_maquina(self, c: Mapping[str, Any]) -> str:
        """Manda o valor para a maquininha. Pix, crédito ou débito."""
        maquina = str(self._campos.get(CAMPO_DA_MAQUININHA) or "").strip()
        if not maquina:
            raise Recusa(
                "Cadastre o código da maquininha em Pix, boleto e cartão → "
                "Configuração, no campo da Parcela Express.")
        forma = str(c.get("forma_pedida") or "").upper()
        servico = _service_id(c)
        r = self._ir(
            "POST", f"/v1/pos/payments/{urllib_quote(self._campos['seller_id'])}",
            json_corpo={
                "terminal_id": maquina,
                # O banco guarda centavos; a maquininha recebe reais. 5358
                # centavos têm de aparecer como R$ 53,58, não como R$ 5.358.
                # No crédito à vista a Parcela desconta 2,89% do valor enviado.
                # O acréscimo faz o cliente pagar essa taxa; o líquido é o principal.
                "amount": valor_na_maquina(forma, int(c["valor"])) / 100,
                "is_debit": forma == "DEBITO",
                # A Parcela recusa 0 em qualquer forma (HTTP 400 «instalments
                # must not be less than 1», cobrança CG10 de 10/11/2026):
                # Pix, débito e crédito à vista vão com 1.
                "instalments": 1,
                "service_id": servico,
                "is_pix": forma == "PIX",
                "description": CB._texto(c.get("mensagem") or servico, 80),
                "document": CB.digitos(c.get("pagador_documento")),
                "pre_capture": False,
            })
        if r.status in (200, 201):
            ident = ""
            if isinstance(r.corpo, dict):
                ident = str(r.corpo.get("id") or r.corpo.get("sale_id")
                            or r.corpo.get("saleId") or "").strip()
            return "pos:" + (ident or servico)
        if r.status >= 500:
            raise Indisponivel(f"A maquininha não respondeu (HTTP {r.status}).")
        detalhe = _frase(r.corpo)
        raise Recusa(f"A Parcela Express não enviou à maquininha (HTTP {r.status}). {detalhe}".strip())

    def consultar(self, c: Mapping[str, Any]) -> dict | None:
        ident = str(c.get("banco_id") or "").strip()
        if ident.startswith("pos:"):
            return self._consultar_maquina(ident[4:], c)
        corpo = self._link_do_estabelecimento(ident)
        if corpo is None:
            return None
        lido = ler(corpo)
        lido["_evidencia"] = evidencia(corpo)
        if lido.get("situacao") == CB.RECEBIDA and (
                lido.get("valor_recebido") != int(c["valor"]) or _centavos(corpo.get("amount")) != int(c["valor"])):
            venda = corpo.get("sale") or {}
            # Apenas números do link já identificado, para conferir principal e
            # encargos. Nunca registra corpo completo, credencial ou pagador.
            valores = {k: v if isinstance(v, (int, float)) or (
                       isinstance(v, str) and re.fullmatch(r"\d{1,15}(?:\.\d{1,4})?", v)) else None
                       for k, v in {"link_amount": corpo.get("amount"),
                                    "sale_amount": venda.get("amount"),
                                    "sale_original_amount": venda.get("original_amount")}.items()}
            raise Recusa("O valor pago na Parcela difere da cobrança. "
                         f"Esperado {int(c['valor'])} centavos; campos numéricos da API: {json.dumps(valores)}. "
                         "Confira principal e encargos antes de lançar.")
        return lido

    def _link_do_estabelecimento(self, ident: str) -> dict | None:
        """O checkout público recusa links pagos/expirados. Nunca é conciliação.

        A API guarda tanto id como token; instalações antigas guardam token.
        Percorre a paginação inteira, sem escolher por valor/nome ou emitir de novo.
        """
        if not ident:
            return None
        achado = None
        for pagina in range(1, 1001):
            caminho = (f"/v1/sellers/{urllib_quote(self._campos['seller_id'])}/payment-links"
                       f"?limit=100&current_page={pagina}")
            r = self._ir("GET", caminho)
            if r.status >= 500 or r.status == 429:
                raise Indisponivel(f"A Parcela Express não consultou (HTTP {r.status}).")
            if r.status != 200 or not isinstance(r.corpo, dict):
                raise Recusa(_frase(r.corpo) or "A Parcela recusou a consulta do estabelecimento.")
            linhas = r.corpo.get("results")
            if not isinstance(linhas, list) or any(not isinstance(v, dict) for v in linhas):
                raise Recusa("A Parcela devolveu uma lista de cobranças incompleta.")
            for v in linhas:
                if ident not in (str(v.get("id") or ""), str(v.get("token") or "")):
                    continue
                seller = v.get("seller") or {}
                if not isinstance(seller, dict) or (seller.get("id") and
                        str(seller["id"]) != self._campos["seller_id"]):
                    raise Recusa("A cobrança retornada pertence a outro estabelecimento.")
                if achado is not None:
                    raise Recusa("A Parcela retornou cobranças duplicadas. Confira a identificação.")
                achado = v
            if r.corpo.get("has_more") is False:
                return achado
            try:
                total = int(r.corpo["total_pages"])
                atual = int(r.corpo["current_page"])
            except (KeyError, ValueError, TypeError):
                raise Recusa("A Parcela não informou a paginação completa.") from None
            if atual != pagina or total < pagina:
                raise Recusa("A paginação da Parcela está inconsistente.")
            if pagina == total:
                return achado
        raise Recusa("A consulta da Parcela excedeu o limite de páginas; nenhuma baixa foi feita.")

    def procurar(self, c: Mapping[str, Any], *, data_inicial: str, data_final: str) -> str | None:
        """Só a maquininha se procura: pelo service_id que o envio levou."""
        if str(c.get("forma_pedida") or "").upper() not in CB.FORMAS_NA_MAQUINA:
            return None
        venda = self._venda_pelo_servico(c)
        if venda is None:
            return None
        return "pos:" + str(venda["id"])

    def _venda_pelo_servico(self, c: Mapping[str, Any]) -> dict | None:
        """A venda da maquininha pelo service_id. Nunca escolhe às cegas.

        Venda paga ganha; uma em andamento vem depois; só recusadas, a mais
        recente. Duas pagas ou duas em andamento: recusa, para o balcão conferir.
        """
        servico = _service_id(c)
        r = self._ir(
            "GET",
            f"/v1/sellers/{urllib_quote(self._campos['seller_id'])}/sales/"
            f"{urllib_quote(servico)}/service-id")
        if r.status == 404:
            return None
        if r.status >= 500 or r.status == 429:
            raise Indisponivel(f"A Parcela Express não consultou a maquininha (HTTP {r.status}).")
        linhas = r.corpo.get("results") if isinstance(r.corpo, dict) else r.corpo
        if r.status != 200 or not isinstance(linhas, list):
            raise Recusa(_frase(r.corpo) or
                         f"A Parcela Express recusou a busca da venda {servico} (HTTP {r.status}).")
        vendas = []
        for v in linhas:
            if not isinstance(v, dict) or not v.get("id"):
                continue
            if str(v.get("service_id") or servico) != servico:
                continue
            seller = v.get("seller") or {}
            if isinstance(seller, dict) and seller.get("id") and \
                    str(seller["id"]) != self._campos["seller_id"]:
                raise Recusa("A venda retornada pertence a outro estabelecimento.")
            vendas.append(v)
        if not vendas:
            return None
        pagas = [v for v in vendas if str(v.get("status") or "").upper() in SITUACAO_PAGA]
        abertas = [v for v in vendas if str(v.get("status") or "").upper()
                   not in (SITUACAO_PAGA | RECUSADA_NA_MAQUINA | SITUACAO_CANCELADA)]
        for grupo in (pagas, abertas):
            if len(grupo) > 1:
                raise Recusa(f"A Parcela tem mais de uma venda com o service_id {servico}. "
                             "Confira no portal antes de qualquer baixa.")
            if grupo:
                return grupo[0]
        return max(vendas, key=lambda v: str(v.get("updated_at") or v.get("created_at") or ""))

    def _ler_venda_da_maquina(self, venda: Mapping[str, Any]) -> dict:
        lido = ler({"sale": dict(venda), "status": venda.get("status")})
        if venda.get("id"):
            lido["banco_id"] = "pos:" + str(venda["id"])
        else:
            lido.pop("banco_id", None)
        status = str(venda.get("status") or "").upper()
        if status in RECUSADA_NA_MAQUINA:
            motivo = CB._texto(venda.get("refused_reason"), 200) or "sem motivo informado pela Parcela"
            lido["situacao"] = CB.FALHOU
            lido["erro"] = (f"A maquininha recusou o pagamento (status {status.lower()}): "
                            f"{motivo}. Venda {venda.get('id')}.")
            lido["banco_motivo"] = lido["erro"]
        lido.setdefault("banco_motivo", "Pagamento na maquininha.")
        return lido

    def _venda_paga_no_terminal(self, c: Mapping[str, Any]) -> dict | None:
        """A venda que o service_id não achou, nas vendas do dia do estabelecimento.

        O POST do POS pode aceitar o pedido sem criar a venda com o nosso
        service_id. A lista do terminal pede um token interno e responde
        HTTP 400. A lista de vendas do estabelecimento, no dia e no valor,
        confirma quando sobra UMA venda paga da maquininha. Um PIX de link
        no mesmo valor não conta no lugar do PIX da maquininha. Duas da
        maquininha, e não se escolhe.

        A VENDA FEITA ANTES DA COBRANÇA NÃO É DELA (30/11/2026). Pelo dia e
        pelo valor, a cobrança de um cliente tomava a venda de outro, paga
        antes de ela existir: o preço repetido do balcão cai sempre aqui. A
        venda sem hora também não se usa, porque não se confirma por palpite.
        Se a venda já é de outra cobrança, ou se há outra cobrança aberta
        igual, quem decide é `cobranca.gravar_resposta`, que vê o banco.
        """
        dia = str(c.get("criada_em") or "")[:10]
        criada = _hora_local(c.get("criada_em"))
        if len(dia) != 10 or criada is None:
            return None
        try:
            esperado = int(c["valor"])
        except (TypeError, ValueError):
            return None
        r = self._ir(
            "GET",
            f"/v1/sellers/{urllib_quote(self._campos['seller_id'])}/sales"
            f"?limit=50&current_page=1&startDate={dia}&endDate={dia}&amount={esperado}")
        if r.status != 200:
            return None
        linhas = r.corpo.get("results") if isinstance(r.corpo, dict) else r.corpo
        if not isinstance(linhas, list):
            return None
        forma_pedida = str(c.get("forma_pedida") or "").upper()
        pagas = []
        for venda in linhas:
            if not isinstance(venda, dict) or not venda.get("id"):
                continue
            if str(venda.get("status") or "").upper() not in SITUACAO_PAGA:
                continue
            forma = str(venda.get("form_payment") or "").upper()
            if forma_pedida == "PIX" and forma and forma not in ("PIX", "PIX_POS"):
                continue
            if forma_pedida == "DEBITO" and forma and forma != "DEBIT":
                continue
            if forma_pedida == "CREDITO" and forma and forma != "CREDIT":
                continue
            if not _mesmo_centavos(venda, esperado):
                continue
            feita = _hora_da_venda(venda)
            if feita is None or feita < criada - FOLGA_DO_RELOGIO:
                continue
            pagas.append(venda)
        if forma_pedida == "PIX":
            da_maquina = [v for v in pagas if str(v.get("form_payment") or "").upper() == "PIX_POS"]
            if da_maquina:
                pagas = da_maquina
        if len(pagas) != 1:
            return None
        achada = dict(pagas[0])
        if _centavos(achada.get("amount")) != esperado:
            achada["amount"] = esperado
        return achada

    def _da_maquina(self, achada, c, aguardando):
        if achada is not None:
            return self._ler_venda_da_maquina(achada)
        achada = self._venda_paga_no_terminal(c)
        if achada is None:
            return aguardando
        lido = self._ler_venda_da_maquina(achada)
        # Achada pelo dia e pelo valor, e não pelo service_id: quem grava
        # confere se há outra cobrança aberta que também poderia ser a dona.
        lido[CB.ACHADA_POR_DIA_E_VALOR] = True
        feita = _hora_da_venda(achada)
        if feita is not None:
            lido[CB.HORA_DA_VENDA] = feita.isoformat(timespec="seconds")
        return lido

    def pdf(self, c: Mapping[str, Any]) -> bytes:
        raise Recusa(
            "A Parcela Express entrega o pagamento no link, não num PDF. "
            "Abra o link da cobrança.")

    def _consultar_maquina(self, venda: str, c: Mapping[str, Any]) -> dict | None:
        aguardando = {"situacao": CB.ABERTA, "banco_status": "AGUARDANDO_TERMINAL",
                      "banco_motivo": "Pedido enviado à Parcela Express; pagamento ainda "
                                      "não localizado. Confira a tela da maquininha."}
        if not venda:
            return aguardando
        # O POST do POS pode aceitar o pedido sem devolver saleId. Nesse
        # caso emitir() conserva o service_id, que NÃO pertence à rota de
        # saleId. A produção devolve HTTP 400 (não 404) nessa rota errada,
        # e antes a cobrança ficava EMITINDO para sempre (CG21 e CG22).
        if venda == _service_id(c):
            # Sem saleId, a rota de saleId devolve 400 e prendia a cobrança.
            # Não achar pelo service_id ainda pode achar a venda do dia.
            achada = self._venda_pelo_servico(c)
            return self._da_maquina(achada, c, aguardando)
        r = self._ir(
            "GET",
            f"/v1/sellers/{urllib_quote(self._campos['seller_id'])}/sales/"
            f"{urllib_quote(venda)}")
        if r.status == 404 or (r.status == 400 and _frase(r.corpo).strip().lower() == "sale not found"):
            # Sem o id da venda no envio, guardou-se o service_id: este caminho
            # é por saleId. A venda se acha pelo service_id.
            achada = self._venda_pelo_servico(c)
            return self._da_maquina(achada, c, aguardando)
        if r.status == 200 and isinstance(r.corpo, dict):
            corpo = r.corpo.get("sale") if isinstance(r.corpo.get("sale"), dict) else r.corpo
            if str(corpo.get("status") or "").upper() in RECUSADA_NA_MAQUINA:
                # Antes de dar por recusada, uma nova tentativa paga no mesmo service_id?
                outra = self._venda_pelo_servico(c)
                if outra is not None and str(outra.get("status") or "").upper() in SITUACAO_PAGA:
                    corpo = outra
            return self._ler_venda_da_maquina(corpo)
        if r.status >= 500:
            raise Indisponivel(f"A Parcela Express não consultou a maquininha (HTTP {r.status}).")
        raise Recusa(_frase(r.corpo) or
                     f"A Parcela Express recusou a consulta da maquininha (HTTP {r.status}).")

    def cancelar(self, c: Mapping[str, Any], motivo: str) -> str:
        ident = str(c.get("banco_id") or "").strip()
        if ident.startswith("pos:"):
            servico = _service_id(c)
            r = self._ir(
                "POST", f"/v1/pos/cancel_sale/{urllib_quote(self._campos['seller_id'])}",
                json_corpo={
                    "terminal_id": self._campos.get(CAMPO_DA_MAQUININHA) or "",
                    "abort_reason": CB._texto(motivo, 80) or "cancelado no caixa",
                    "service_id": servico,
                    "cancel_sale_id": ident[4:],
                    "cancel_service_id": servico,
                })
            if r.status in (200, 201, 204):
                return ""
            raise Recusa(_frase(r.corpo) or
                         f"A maquininha não cancelou (HTTP {r.status}).")
        atual = self._link_do_estabelecimento(ident)
        if not atual or not atual.get("id"):
            raise Recusa("A Parcela não localizou a cobrança para cancelar.")
        if str(atual.get("status") or "").upper() == "PAID":
            raise Recusa("A cobrança já foi paga; consulte o pagamento antes de qualquer cancelamento.")
        identificador = str(atual["id"])
        caminho = (f"/v1/payment-links/sellers/{self._campos['seller_id']}/"
                   f"{urllib_quote(identificador)}/cancel")
        r = self._ir("POST", caminho, json_corpo={})
        if r.status in (200, 201, 204):
            return ""
        raise Recusa(_frase(r.corpo) or
                     f"A Parcela Express recusou o cancelamento (HTTP {r.status}).")


#: O relógio da casa e o da Parcela não batem ao segundo: a venda até dois
#: minutos «antes» da cobrança ainda pode ser dela. Nos casos de 30/11/2026, a
#: venda alheia era de onze minutos a duas horas mais velha.
FOLGA_DO_RELOGIO = CB.FOLGA_DO_RELOGIO
FUSO_DA_CASA = timezone(timedelta(hours=-3))


def _hora_local(texto: Any) -> datetime | None:
    """A hora no relógio da casa, sem fuso. A Parcela fala em UTC («Z»)."""
    bruto = str(texto or "").strip()
    if not bruto:
        return None
    try:
        dt = datetime.fromisoformat(bruto.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(FUSO_DA_CASA).replace(tzinfo=None)
    return dt.replace(microsecond=0)


def _hora_da_venda(venda: Mapping[str, Any]) -> datetime | None:
    """Quando a venda começou; sem isso, quando ela mudou pela última vez."""
    return _hora_local(venda.get("created_at")) or _hora_local(venda.get("updated_at"))


def _service_id(c: Mapping[str, Any]) -> str:
    """Até 10 letras ou números, como a maquininha exige."""
    bruto = re.sub(r"[^A-Za-z0-9]", "", str(c.get("seu_numero") or "CG"))
    return (bruto or "CG")[:10]


# Plano AA18 da Parcela, lido no nome do plano da venda: débito 0,55%,
# crédito à vista 2,89%, crédito em 2 vezes 4,38%, boleto R$ 1,10, Pix zero.
# Débito, boleto e Pix já somam a taxa ao que o cliente paga. O crédito à
# vista tira a taxa do valor enviado, e sem este acréscimo ela sai dos
# emolumentos.
TAXA_CREDITO_AVISTA_BPS = 289


def _taxa_arredondada(valor: int, basis_points: int) -> int:
    """A taxa em centavos. Meio centavo sobe, como na venda de R$ 224,04."""
    return (int(valor) * int(basis_points) + 5000) // 10000


def valor_na_maquina(forma: str, principal: int) -> int:
    """O que vai para a maquininha. Só o crédito à vista leva a taxa por cima."""
    principal = int(principal)
    if str(forma or "").upper() != "CREDITO" or principal <= 0:
        return principal
    envio = principal
    while envio - _taxa_arredondada(envio, TAXA_CREDITO_AVISTA_BPS) < principal:
        envio += 1
    return envio


def _mesmo_centavos(venda: Mapping[str, Any], esperado: int) -> bool:
    """O inteiro da Parcela é centavo. O portal às vezes mostra o real."""
    for campo in ("amount", "original_amount"):
        if _centavos(venda.get(campo)) == esperado:
            return True
        try:
            numero = float(str(venda.get(campo)).replace(",", "."))
        except (TypeError, ValueError):
            continue
        if esperado > 0 and abs(numero - (esperado / 100)) < 0.001:
            return True
    return False


def _centavos(valor: Any) -> int | None:
    """Inteiro da Parcela Express é centavo. Texto com ponto é real."""
    if valor is None or valor == "":
        return None
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        from decimal import Decimal
        numero = Decimal(str(valor))
        return int(numero) if numero.is_finite() and numero == numero.to_integral_value() else None
    texto = str(valor).strip()
    if texto.isdigit():
        return int(texto)
    return CB.centavos_do_banco(valor)


def urllib_quote(valor: str) -> str:
    import urllib.parse
    return urllib.parse.quote(str(valor or ""), safe="")


def ler(corpo: Mapping[str, Any]) -> dict:
    """A consulta do link → a forma comum de `cobranca.gravar_resposta`."""
    venda = corpo.get("sale") if isinstance(corpo.get("sale"), dict) else {}
    status_venda = str(venda.get("status") or "").upper()
    status_link = str(corpo.get("status") or "").upper()
    forma_bruta = str(venda.get("form_payment") or venda.get("type") or "").upper()
    saida = {
        "banco_status": status_venda or status_link,
        "banco_id": str(corpo.get("token") or corpo.get("id") or ""),
        "link_pagamento": str(corpo.get("url") or ""),
        "linha_digitavel": _primeiro(corpo, "barcode", "linha_digitavel", "linhaDigitavel"),
        "codigo_barras": _primeiro(corpo, "barcode_raw", "codBarras"),
        "pix_copia_e_cola": _primeiro(corpo, "qrcode_data", "qrCodeData", "pixCopiaECola"),
        "nosso_numero": _primeiro(corpo, "nosso_numero", "nossoNumero"),
    }
    if status_venda in SITUACAO_PAGA or status_link == "PAID":
        # Link pago sem venda liquidada, método, data ou valor não é prova
        # suficiente para gerar caixa. Não usar data de consulta nem BOLETO por padrão.
        from datetime import datetime
        forma = FORMA.get(forma_bruta)
        # amount é o valor da venda. original_amount pode incluir acréscimos
        # ao pagador. O link e a venda devem bater com o principal cadastrado.
        valor = _centavos(venda.get("amount"))
        quando = str(venda.get("updated_at") or "")
        try:
            dt = datetime.fromisoformat(quando.replace("Z", "+00:00"))
        except ValueError:
            raise Recusa("A Parcela informou pagamento sem data válida de liquidação.") from None
        if not venda.get("id") or status_venda not in SITUACAO_PAGA or not forma or not valor or valor <= 0:
            raise Recusa("A Parcela informou pagamento sem os dados da venda liquidada. Confira no portal.")
        if dt.tzinfo is not None:
            from datetime import timedelta, timezone
            dt = dt.astimezone(timezone(timedelta(hours=-3)))
        saida["situacao"] = CB.RECEBIDA
        saida["banco_pagamento_id"] = str(venda["id"])
        saida["forma_recebida"] = forma
        saida["valor_recebido"] = valor
        saida["data_pagamento"] = dt.date().isoformat()
        original = _centavos(venda.get("original_amount"))
        if original is not None and original != valor:
            from caixa_schema import reais
            saida["banco_motivo"] = (f"Valor da venda: R$ {reais(valor)}; campo original_amount da Parcela: "
                                     f"R$ {reais(original)}. Diferença fora do principal da cobrança: "
                                     f"R$ {reais(original - valor)}; não somada ao recebimento.")
    elif status_venda in SITUACAO_CANCELADA or status_link in SITUACAO_CANCELADA:
        saida["situacao"] = CB.CANCELADA
    elif status_venda in SITUACAO_BAIXADA or status_link in SITUACAO_BAIXADA:
        if status_venda in VENDA_EM_ANDAMENTO:
            saida["situacao"] = CB.ABERTA
        else:
            saida["situacao"] = CB.BAIXADA
    elif status_link in ("ACTIVE", "PENDING", "") or status_venda in ("PENDING", "WAITING", ""):
        saida["situacao"] = CB.ABERTA
    return saida


def evidencia(corpo: Mapping[str, Any]) -> str:
    """Resumo da resposta da consulta para o historico: so campos de situacao e valor.

    Nada de token, link, pagador, e-mail, telefone, documento ou credencial."""
    venda = corpo.get("sale") if isinstance(corpo.get("sale"), dict) else {}
    link = {k: corpo[k] for k in ("status", "formatted_status", "amount", "created_at",
                                  "updated_at", "expires_in", "billet_payment_is_permitted",
                                  "qrcode_payment_is_permitted", "card_payment_is_permitted")
            if k in corpo}
    v = {k: venda[k] for k in ("id", "status", "type", "form_payment", "amount",
                               "original_amount", "created_at", "updated_at") if k in venda}
    return json.dumps({"link": link, "venda": v}, ensure_ascii=False,
                      separators=(",", ":"), default=str)


def cliente_da_casa(cfg: Mapping[str, str], *, pasta: Any = None,
                    transporte: Transporte | None = None) -> ClienteCobrancaParcela:
    return ClienteCobrancaParcela(cfg.get("cobranca_ambiente") or "sandbox",
                                  transporte or transporte_https(), credencial(pasta))
