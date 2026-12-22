"""Conferência da DOI antes de consumir número, emitir selo ou gravar o ato."""
from datetime import date
import json
import re

import notas_doi as notas
import ri_ctp as ctp
import ri_doi as doi
from ri_schema import valida_cpf_cnpj


CAMPOS = (
    "operacao natureza_titulo folha_ato doi_anterior data_negocio forma_pagamento "
    "valor_operacao valor_operacao_nao_consta valor_base_itbi valor_base_itbi_nao_consta "
    "tipo_parte valor_parte descricao_outras tipo_imovel tipo_logradouro "
    "denominacao localizacao pagamento_dinheiro valor_especie valor_pago_ate_ato "
    "ultima_parcela alienacao_fiduciaria permuta"
).split()


def ler(form):
    return {k: form["doi_" + k].strip() for k in CAMPOS if form.get("doi_" + k)}


def partes_com_fracoes(form, partes):
    nomes = form.getlist("parte_nome")
    grupos = [form.getlist(c) for c in ("parte_documento", "parte_papel", "doi_fracao")]
    if any(len(g) != len(nomes) for g in grupos):
        return None
    fracoes = [v.strip() for n, v in zip(nomes, grupos[2]) if n.strip()]
    if len(fracoes) != len(partes):
        return None
    return [dict(p, participacao=v) for p, v in zip(partes, fracoes)]


def positivo(texto, zero=False):
    valor = str(texto or "").strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]{1,2})?|[0-9]+\.[0-9]{1,2}", valor):
        return False
    # O conversor da CTP só interpreta o ponto como milhar se houver vírgula.
    if "." in valor and "," not in valor and len(valor.split(".")[-1]) == 3:
        return False
    n = ctp._decimal(valor)
    return n is not None and (n >= 0 if zero else n > 0)


def data_valida(texto):
    try:
        return date.fromisoformat(texto).isoformat() == texto
    except (TypeError, ValueError):
        return False


def conferir(ato, m, partes, dados, cns, ibge):
    """Recebe apenas escolhas expressas. Não completa lacunas com palpites do teor."""
    erros = ctp.faltas_do_cadastro(m)
    if not re.fullmatch(r"[0-9]{7}", ibge or ""):
        erros.append("confira o código IBGE do município")
    op = dados.get("operacao")
    if op not in ctp.TIPO_OPERACAO:
        erros.append("selecione a operação da DOI")
    if op == "39" and not 1 <= len(dados.get("descricao_outras", "")) <= 30:
        erros.append("descreva a outra operação em até 30 caracteres")
    if dados.get("natureza_titulo") not in doi.NATUREZA_TITULO:
        erros.append("confirme a natureza do título")
    if dados.get("doi_anterior") not in ("0", "1"):
        erros.append("informe se o título menciona DOI anterior")
    if not re.fullmatch(r"(?=.{1,7}$)(?=.*[1-9])[0-9vV ./-]+", dados.get("folha_ato", "")):
        erros.append("informe a ficha do ato, inclusive verso quando aplicável")
    if not data_valida(ato["data_ato"]) or not data_valida(dados.get("data_negocio")):
        erros.append("confira as datas do ato e do negócio")
    elif dados["data_negocio"] > ato["data_ato"]:
        erros.append("o negócio é posterior ao ato")
    if dados.get("tipo_imovel") not in ctp.TIPO_IMOVEL:
        erros.append("selecione o tipo do imóvel")
    if dados.get("tipo_parte") not in ctp.TIPO_PARTE_TRANSACIONADA or not positivo(
            dados.get("valor_parte")) or (dados.get("tipo_parte") == "1" and
                                         ctp._decimal(dados["valor_parte"]) > 100):
        erros.append("confira a parcela transacionada e sua unidade")
    if str(m.get("rural_urbano") or "").upper().startswith("U"):
        if not 1 <= len(str(m.get("numero_predial") or "").strip()) <= 10:
            erros.append("confirme o número predial em Editar cadastro, inclusive S/N se comprovado")
        if not dados.get("tipo_logradouro"):
            erros.append("informe o tipo do logradouro")
    elif not dados.get("denominacao") or not dados.get("localizacao"):
        erros.append("confirme a denominação e a localização rural")
    for chave, rotulo in (("valor_operacao", "valor do negócio"), ("valor_base_itbi", "base tributária")):
        valor = dados.get(chave)
        ausente = ctp._bool(dados.get(chave + "_nao_consta"))
        if (ausente and valor) or (not ausente and not positivo(valor)):
            erros.append(f"confira {rotulo} ou marque somente ‘não consta’")
    if dados.get("pagamento_dinheiro") not in ("0", "1"):
        erros.append("informe se houve pagamento em espécie")
    if dados.get("pagamento_dinheiro") == "1" and not positivo(dados.get("valor_especie")):
        erros.append("informe o valor em espécie")
    if dados.get("forma_pagamento") == "7":
        if not positivo(dados.get("valor_pago_ate_ato"), zero=True) or not dados.get("ultima_parcela"):
            erros.append("confira o valor pago até o ato e o vencimento final")
    if dados.get("forma_pagamento") == "7" and not data_valida(
            doi._data_da_ultima_parcela(dados.get("ultima_parcela"))):
        erros.append("confira o mês e o ano da última parcela")
    if dados.get("pagamento_dinheiro") == "0" and dados.get("valor_especie"):
        erros.append("valor em espécie informado com resposta negativa")
    if dados.get("pagamento_dinheiro") == "1" and dados.get("forma_pagamento") == "9":
        erros.append("pagamento em espécie incompatível com a forma escolhida")
    for i, p in enumerate(partes, 1):
        if ctp._papel(p) and not valida_cpf_cnpj(ctp.so_digitos(p.get("documento_numero"))):
            erros.append(f"parte {i} sem CPF/CNPJ válido")
        if not str(p.get("papel") or "").strip():
            erros.append(f"informe o papel da parte {i}")
    erros.extend(x.motivo for x in notas.conferir_do_ctp(ato, m, partes, dados))
    if not erros:
        erros.extend(doi.pendencias(ato, m, dados))
    if not erros:
        reg = doi.montar(ato, m, partes, dados, cns, ibge)
        erros.extend(doi.conferir_layout(reg))
    return list(dict.fromkeys(erros))


def guardar(bd, competencia, ato_id, matricula_id, dados, agora):
    bd.escrever("""INSERT INTO ri_ctp_itens
        (competencia, ato_id, matricula_id, operacao, dados, incluir, atualizado_em)
        VALUES (%s,%s,%s,%s,%s,%s,%s)""",
        (competencia, ato_id, matricula_id, dados["operacao"],
         json.dumps(dict(dados, origem_lavratura=True), ensure_ascii=False), int(bool(dados["operacao"])), agora))
