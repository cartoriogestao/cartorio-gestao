"""Os campos da DOI que a tela de lavratura do RI exige no registro (R), para os testes.

Desde o #840 a lavratura de transmissão só sai com a DOI conferida antes do número e do
selo (`doi_lavratura.conferir`), e o registro que não transmite só sai com a operação
dispensada por escrito («fora» + justificativa). Os testes que lavram um R e medem outra
coisa (selo, correção, busca, semente do layout) passam por aqui, do mesmo jeito que o
`_lavrar` de `test_fluxo_ri.py`. A trava não se afrouxa: quem quer ver a recusa manda os
próprios campos `doi_*` e este módulo não toca neles. Tudo fictício.
"""
from __future__ import annotations

from cpf_cnpj import cpf_valido
from ri_ctp import _papel, operacao_sugerida


def cpf_de_teste(indice: int) -> str:
    """O mesmo gerador de `test_trava_doi_na_lavratura.cpf_de_teste`: válido e inventado."""
    return next(n for dv in range(100) if cpf_valido(n := f"{indice:09d}{dv:02d}"))


# Quem vende e quem compra, quando o teste lavra a transmissão sem dizer as partes:
# a DOI não sai sem um transmitente e um adquirente com CPF válido.
PARTES_DA_VENDA = {
    "parte_nome": ["ALIENANTE EXEMPLO DOS SANTOS", "ADQUIRENTE EXEMPLO DE SOUZA"],
    "parte_documento": [cpf_de_teste(31), cpf_de_teste(32)],
    "parte_papel": ["transmitente", "adquirente"],
    "parte_qualificacao": ["brasileiro, solteiro, maior", "brasileira, solteira, maior"],
    "parte_documento_tipo": ["CPF", "CPF"],
}

JUSTIFICATIVA = "Ato sem operação imobiliária"


def _lista(valor) -> list:
    if valor is None:
        return []
    return list(valor) if isinstance(valor, (list, tuple)) else [valor]


def fracoes_da_doi(nomes, papeis) -> list[str]:
    """A participação de cada parte, em partes iguais dentro de cada lado.

    Alienantes somam 100 e adquirentes somam 100 (a Receita aceita de 99 a 100); quem
    não é de lado nenhum (cônjuge que só anui, credor) e a linha sem nome ficam vazios.
    """
    lados = [_papel({"papel": p}) if str(n).strip() else "" for n, p in zip(nomes, list(papeis) + [""] * len(nomes))]
    fracoes = []
    for lado in lados:
        n = lados.count(lado)
        fracoes.append(f"{10000 // n // 100},{10000 // n % 100:02d}" if lado else "")
    return fracoes


def com_doi(dados: dict, *, partes_padrao: bool = True) -> dict:
    """Devolve o formulário da lavratura com os campos da DOI que a tela pede.

    Averbação passa intacta. Registro que já traz algum `doi_*` também: o teste decidiu.
    Registro de transmissão (a mesma régua da tela, `operacao_sugerida`) ganha a DOI
    completa — e, quando nenhuma parte do formulário é de um lado da operação, as de
    `PARTES_DA_VENDA` vêm depois das do teste; o que não transmite ganha a dispensa
    justificada. Os blocos de cada parte saem alinhados, como a ficha os manda.
    """
    dados = dict(dados)
    if str(dados.get("tipo") or "").upper() != "R" or any(k.startswith("doi_") for k in dados):
        return dados
    operacao, _ = operacao_sugerida({"modelo_codigo": dados.get("modelo_codigo"),
                                     "natureza_titulo": dados.get("natureza_titulo"),
                                     "teor": dados.get("teor")})
    if not operacao:
        dados.update(doi_operacao="fora", doi_justificativa=JUSTIFICATIVA)
        return dados
    nomes = _lista(dados.get("parte_nome"))
    for campo in PARTES_DA_VENDA:
        valores = _lista(dados.get(campo))
        dados[campo] = (valores + [""] * len(nomes))[:len(nomes)]
    if partes_padrao and not any(
            str(n).strip() and _papel({"papel": p}) for n, p in zip(nomes, dados["parte_papel"])):
        for campo, valores in PARTES_DA_VENDA.items():
            dados[campo] = dados[campo] + list(valores)
    nomes = dados["parte_nome"]
    dados.update(
        doi_operacao=operacao, doi_data_negocio=str(dados.get("data_ato") or "2020-01-02")[:10],
        doi_folha_ato="1v", doi_natureza_titulo="2", doi_doi_anterior="0",
        doi_valor_operacao="100000", doi_valor_base_itbi="100000", doi_tipo_imovel="71",
        doi_tipo_logradouro="Rua", doi_denominacao="Sítio Exemplo",
        doi_localizacao="Estrada Exemplo, km 1", doi_tipo_parte="1", doi_valor_parte="100",
        doi_forma_pagamento="11", doi_pagamento_dinheiro="0",
        doi_descricao_outras=str(dados.get("natureza_titulo") or "Operação de teste")[:30],
        doi_fracao=fracoes_da_doi(nomes, _lista(dados.get("parte_papel"))))
    return dados


IBGE_DE_TESTE = "2198765"


def gravar_ibge_da_casa(con) -> None:
    """O código IBGE do município da casa, que a DOI pede: fictício, e só se faltar. Não faz commit."""
    con.execute("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO NOTHING",
                ("ri_codigo_ibge", IBGE_DE_TESTE))
