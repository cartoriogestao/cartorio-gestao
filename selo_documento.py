"""O CPF/CNPJ da parte, conferido ANTES de pedir o selo. Só calcula e só LÊ.

O QUE ACONTECIA (P011, 24/11 a 22/12/2026): 12 pedidos de selo voltaram do TJ
por causa do documento da parte, e a pessoa só sabia depois — a certidão já
com número (e cancelada), o ato já de volta à minuta. As causas, caso a caso:

| Causa | Pedidos |
|---|---|
| certidão do RI sem o CPF/CNPJ do requerente (o envelope ia com onze zeros) | 4 |
| CPF com o último dígito faltando, em ato do RI | 3 |
| CPF com um dígito trocado (certidão do RI) ou recusado (cartão de firma) | 2 |
| arquivamento do RI com parte sem CPF: o campo ia vazio, `""` | 3 |

A MESMA RÉGUA EM DOIS LUGARES: a trava (`ato_selado.obter_selo`, por onde todo
selo passa) e o sinal da tela (`selo_sinal`, antes de lavrar).

O QUE É RECUSADO, e só isto:
- número que não é CPF nem CNPJ: tamanho errado ou dígito que não fecha. Em
  mais de 900 partes seladas de 27/08 a 22/12/2026, nenhuma era assim;
- parte sem documento SÓ na certidão do RI (`CAMINHOS_QUE_EXIGEM_DOCUMENTO`):
  de 16/09 a 07/12/2026 o TJ recusou as 13 pedidas sem ele («O documento da
  parte é invalido»). No sistema antigo há selo com onze zeros; hoje não sai.

O QUE CONTINUA PASSANDO: a parte sem documento em todo o resto (o estrangeiro
sem CPF, a parte antiga). O campo vazio não vai ao aparelho (`sem_campo_vazio`)
— o TJ mede o tamanho do `""` e recusa, e aceita a parte só com o nome.

O ZERO À ESQUERDA NÃO SE COMPLETA SOZINHO: nos três CPF de dez dígitos faltava
o ÚLTIMO, e um deles, com zero na frente, vira outro CPF que fecha a conta.
"""
from __future__ import annotations

import re
from typing import Any

import cpf_cnpj

#: Onde o TJ não aceita a parte sem documento. Medido, e não suposto: caminho
#: novo só entra aqui com recusa vista.
CAMINHOS_QUE_EXIGEM_DOCUMENTO = frozenset({"/selo/imovel/certidao"})

#: O que a casa manda quando não há documento (certidões e buscas).
SEM_DOCUMENTO = "00000000000"

#: O CNPJ com letras (12 letras ou números e 2 dígitos). O sistema ainda não o
#: trata: o envelope só leva os números, e o TJ recebe um documento pela metade.
_CNPJ_COM_LETRAS = re.compile(r"^(?=.*[A-Z])[A-Z0-9]{12}[0-9]{2}$")

#: Onde se corrige, por tabela do ato. Fim da frase «Corrija ...».
ONDE_CORRIGIR = {
    "ri_certidoes": "no campo CPF/CNPJ do requerente",
    "at_certidoes": "no campo CPF ou CNPJ do requerente",
    "ri_atos": "no campo CPF/CNPJ da parte, na ficha da matrícula",
    "ri_protocolos": "no documento do apresentante, na prenotação",
    "ri_matriculas": "na parte (proprietário) da matrícula",
    "nt_cartoes": "no campo CPF/CNPJ do cartão",
    "nt_reconhecimentos": "no cartão de assinatura da pessoa",
    "nt_atos": "na parte do ato",
    "pt_atos": "no devedor do título",
}


class DocumentoDaParteInvalido(ValueError):
    """O selo não foi pedido: o TJ recusaria o documento da parte."""


def _pessoa(nome: Any) -> str:
    return " ".join(str(nome or "").split()) or "parte sem nome"


def defeito(nome: Any, documento: Any, *, exige: bool = False) -> str:
    """O que o TJ recusaria no documento desta parte, ou "". Só calcula.

    A frase não repete o número: ela vai também para a auditoria e para o
    motivo do cancelamento, e quem corrige o tem na tela.
    """
    digitos = cpf_cnpj.so_digitos(documento)
    quem = _pessoa(nome)
    texto = re.sub(r"[\s./-]", "", str(documento or "")).upper()
    if _CNPJ_COM_LETRAS.match(texto):
        return (f"{quem}: CNPJ com letras. O sistema ainda só manda números ao "
                f"Tribunal, e o selo não sai com ele. Avise o suporte")
    if not digitos and texto:
        return f"{quem}: o que está no campo do CPF/CNPJ não tem números"
    if not digitos or digitos == SEM_DOCUMENTO:
        return (f"{quem}: falta o CPF ou CNPJ, e o Tribunal não sela esta "
                f"certidão sem ele" if exige else "")
    if len(digitos) not in (11, 14):
        dica = (" Confira no documento e não complete com zero na frente"
                if len(digitos) == 10 else "")
        return (f"{quem}: o documento tem {len(digitos)} "
                f"{'dígito' if len(digitos) == 1 else 'dígitos'}, e o CPF tem "
                f"11 e o CNPJ, 14.{dica}").rstrip(".")
    if not cpf_cnpj.documento_valido(digitos):
        qual = "CPF" if len(digitos) == 11 else "CNPJ"
        return (f"{quem}: o {qual} não passa no dígito verificador — há número "
                f"trocado")
    return ""


def partes_do_envelope(dados: Any) -> list[dict]:
    """As pessoas do envelope, em qualquer das formas do contrato. Só calcula.

    `parteAto` mora em `partes`, `nomesReconhecido`, `nomesPartes` ou dentro de
    `dadosSelo`; a habilitação leva `primeiroNubente` e `segundoNubente`.
    """
    achadas: list[dict] = []

    def descer(valor: Any, chave: str = "") -> None:
        if isinstance(valor, dict):
            if chave in ("parteAto", "primeiroNubente", "segundoNubente"):
                achadas.append(valor)
                return
            for k, v in valor.items():
                descer(v, k)
        elif isinstance(valor, (list, tuple)):
            for v in valor:
                descer(v, chave)

    descer(dados)
    return achadas


def recusa_do_envelope(caminho: Any, dados: Any, tabela: Any = None) -> str:
    """Por que o TJ recusaria as partes deste pedido, ou "". Só calcula."""
    exige = str(caminho or "").strip() in CAMINHOS_QUE_EXIGEM_DOCUMENTO
    defeitos = [d for d in (defeito(p.get("nome"), p.get("documento"), exige=exige)
                            for p in partes_do_envelope(dados)) if d]
    if not defeitos:
        return ""
    onde = ONDE_CORRIGIR.get(str(tabela or "").strip().lower(),
                             "no cadastro da parte")
    return (f"O selo NÃO foi pedido: o Tribunal recusaria o documento da parte. "
            f"{'; '.join(dict.fromkeys(defeitos))}. Corrija {onde} e peça de novo.")


def sem_campo_vazio(dados: Any) -> Any:
    """O envelope sem `documento` vazio nas partes; o original não muda. Só calcula.

    O arquivamento do RI (16.39) com parte sem CPF foi recusado três vezes em
    11/12/2026 por mandar `documento: ""`, e o ato da mesma parte, que omite o
    campo, tinha selado no mesmo minuto.
    """
    if isinstance(dados, dict):
        return {k: sem_campo_vazio(v) for k, v in dados.items()
                if not (k == "documento" and "nome" in dados
                        and not str(v or "").strip())}
    if isinstance(dados, list):
        return [sem_campo_vazio(v) for v in dados]
    return dados


# ------------------------------------------------------ o que a tela mostra


def _partes_da_tela(con, tabela: str, form) -> tuple[list[tuple[Any, Any]], bool]:
    """(nome, documento) de quem vai no selo, como está no formulário, e se o
    TJ exige o documento. Só LÊ. A tela que não está aqui fica com a trava."""
    if tabela == "ri_certidoes" and "requerente_documento" in form:
        return [(form.get("requerente") or "requerente",
                 form.get("requerente_documento"))], True
    if tabela == "ri_atos" and "parte_nome" in form:
        nomes, docs = form.getlist("parte_nome"), form.getlist("parte_documento")
        return [(n, docs[i] if i < len(docs) else "")
                for i, n in enumerate(nomes) if str(n or "").strip()], False
    if tabela == "ri_protocolos" and "apresentante_documento" in form:
        return [(form.get("apresentante") or "apresentante",
                 form.get("apresentante_documento"))], False
    if tabela == "nt_cartoes" and "documento" in form and "nome" in form:
        return [(form.get("nome"), form.get("documento"))], False
    if tabela == "nt_reconhecimentos":
        from bd_nativo import banco
        ids = [int(i) for i in form.getlist("cartao_id") if str(i).strip().isdigit()]
        bd = banco(con)
        if ids and bd.tem_tabela("nt_cartoes"):
            marcas = ",".join(["%s"] * len(ids))
            return [(c["nome"], c["documento"]) for c in bd.ler(
                f"SELECT nome, documento FROM nt_cartoes WHERE id IN ({marcas}) "
                f"ORDER BY id", ids)], False
    return [], False


def defeitos_da_tela(con, tabela: Any, form) -> list[str]:
    """Uma linha por parte que o TJ recusaria, com o lugar de corrigir. Só LÊ.

    Com o selo digitado à mão (`selo_texto`) nada se pede ao aparelho.
    """
    tabela = str(tabela or "").strip().lower()
    if str(form.get("selo_texto") or "").strip():
        return []
    partes, exige = _partes_da_tela(con, tabela, form)
    onde = ONDE_CORRIGIR.get(tabela, "no cadastro da parte")
    return [f"{d}. Corrija {onde}." for d in dict.fromkeys(
        defeito(nome, doc, exige=exige) for nome, doc in partes) if d]
