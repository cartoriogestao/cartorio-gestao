"""Valores pelo jeito que o sistema cobra cada ato, e os canais oficiais (02/12/2026).

    «valores da tabela devem ser informados usando a metodologia que o sistema
     costuma cobrar para cada tipo de ato» — o titular

Contra a tabela de 2026 do acervo (`tests/custas_reais.json`): a certidão de ônus
são dois selos e a folha acrescida; o registro vem com a prenotação; o
cancelamento do protesto é o preço que a casa publica na Central. E a IA só indica
site dos canais oficiais.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import protesto_cenprot as PC  # noqa: E402
import wa_canais as CANAIS  # noqa: E402
import wa_escrevente as WE  # noqa: E402
import wa_ferramentas as FERR  # noqa: E402
import wa_valores as VALORES  # noqa: E402
from bd_nativo import banco  # noqa: E402
from caixa_schema import reais  # noqa: E402
from test_wa_atendente import AGORA, Graph, _entrada, _rodar, casa  # noqa: E402,F401
from test_wa_escrevente_conversa import Roteiro, _ligar  # noqa: E402

REAIS = json.loads((RAIZ / "tests" / "custas_reais.json").read_text("utf-8"))
VIGENCIA = 10022
HOJE = AGORA[:10]


def _c(x) -> int:
    return int(round(float(x or 0) * 100))


def _preco(tj: str) -> int:
    """O total do item com os fundos, em centavos, lido do acervo — não do código."""
    e = next(e for e in REAIS["valores_2026"] if e["tj"] == tj)
    return sum(_c(e[k]) for k in ("emol", "ferc", "femp", "fadp", "ferrfis"))


def _faixa(bd, tabela: int, codigo_tj: str, total_reais: float):
    bd.escrever(
        """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, emolumentos,
                                  ferc, femp, fadep, ferrfis, total)
           VALUES (%s, %s, '0,00', '9.999.999,99', %s, %s, '0,00', '0,00', '0,00',
                   '0,00', %s)""",
        (tabela, VIGENCIA, codigo_tj, reais(_c(total_reais)), reais(_c(total_reais))))


@pytest.fixture
def tabela(casa):
    """A tabela de 2026 do acervo, e duas faixas que o acervo não traz (16.3, 17.1)."""
    with casa["db"].transaction() as con:
        bd = banco(con)
        for v in REAIS["vigencias"]:
            bd.escrever(
                """INSERT INTO cx_vigencias (codigo, descricao, vigente, inicio, fim,
                                             importado_em)
                   VALUES (%s, %s, %s, %s, %s, '2026-08-21') ON CONFLICT DO NOTHING""",
                (v["codigo"], v["descricao"], 1 if v["codigo"] == VIGENCIA else 0,
                 v["inicio"], v["fim"]))
        for e in REAIS["valores_2026"]:
            bd.escrever("""INSERT INTO cx_servicos (codigo, codigo_tj, descricao, ativo)
                           VALUES (%s, %s, %s, 1) ON CONFLICT DO NOTHING""",
                        (int(e["s"]), e["tj"], e["descricao"]))
            total = sum(_c(e[k]) for k in ("emol", "ferc", "femp", "fadp", "ferrfis"))
            bd.escrever(
                """INSERT INTO cx_servico_valores (servico, vigencia, emolumentos, ferc,
                       femp, fadep, ferrfis, total)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                (int(e["s"]), int(e["v"]), reais(_c(e["emol"])), reais(_c(e["ferc"])),
                 reais(_c(e["femp"])), reais(_c(e["fadp"])), reais(_c(e["ferrfis"])),
                 reais(total)))
        for f in REAIS["faixas_2026"]:
            valores = [_c(f[k]) for k in ("curValor", "curFERMOJUPI", "curValor_MP",
                                          "curValor_DP", "curvalor_ferrfis")]
            bd.escrever(
                """INSERT INTO cx_faixas (tabela, vigencia, de, ate, codigo_tj, emolumentos,
                                          ferc, femp, fadep, ferrfis, total)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (int(f["intCodigoTabela"]), int(f["intCodigoVigencia"]),
                 reais(_c(f["curDe"])), reais(_c(f["curAte"])), f["strCodigoTJ"],
                 *(reais(v) for v in valores), reais(sum(valores))))
        _faixa(bd, 5, "16.3.1", 500.00)
        _faixa(bd, 1, "17.1.1", 50.00)
    return casa


def _estimar(db, chave, **k):
    with db.connect() as con:
        return VALORES.estimar(con, chave, hoje=HOJE, **k)


def test_a_certidao_de_onus_sao_dois_selos_e_a_folha_acrescida(tabela):
    texto, porque = _estimar(tabela["db"], "certidao_onus", folhas=3)
    assert not porque
    esperado = 2 * _preco("16.24.4") + 2 * _preco("16.24.4.1")
    assert f"R$ {reais(esperado)}" in texto and "3 folhas" in texto


def test_firma_conta_as_assinaturas_e_o_cartao_nao(tabela):
    texto, _ = _estimar(tabela["db"], "firma", quantidade=3)
    assert f"R$ {reais(3 * _preco('13.17.2'))}" in texto
    texto, _ = _estimar(tabela["db"], "cartao_assinatura", quantidade=3)
    assert f"R$ {reais(_preco('13.17.1'))}" in texto


def test_o_registro_vem_com_a_prenotacao(tabela):
    texto, porque = _estimar(tabela["db"], "registro_com_valor", valor_do_negocio=100000)
    assert not porque
    assert f"R$ {reais(_preco('16.1') + 50000)}" in texto
    assert "R$ 100.000,00" in texto and "prenotação" in texto


def test_a_escritura_vai_pela_faixa_do_valor(tabela):
    faixa = next(f for f in REAIS["faixas_2026"] if int(f["intCodigoTabela"]) == 3
                 and f["curDe"] <= 10000 <= f["curAte"])
    total = sum(_c(faixa[k]) for k in ("curValor", "curFERMOJUPI", "curValor_MP",
                                       "curValor_DP", "curvalor_ferrfis"))
    texto, _ = _estimar(tabela["db"], "escritura_com_valor", valor_do_negocio=10000)
    assert f"R$ {reais(total)}" in texto and "imposto de transmissão" in texto


def test_ato_de_valor_sem_valor_pergunta_antes(tabela):
    texto, porque = _estimar(tabela["db"], "escritura_com_valor")
    assert texto == "" and "valor do negócio" in porque


def test_o_cancelamento_do_protesto_e_o_preco_da_central(tabela):
    texto, porque = _estimar(tabela["db"], "cancelamento_protesto", valor_do_negocio=800)
    assert not porque
    assert f"R$ {reais(PC.CONSTANTE_CANCELAMENTO_MEDIDA + 5000)}" in texto
    assert "título de R$ 800,00" in texto


def test_todo_ato_da_lista_acha_os_seus_itens_na_tabela(tabela):
    for ato in VALORES.ATOS:
        texto, porque = _estimar(tabela["db"], ato.chave, valor_do_negocio=1000,
                                 quantidade=1, folhas=1)
        assert texto and not porque, (ato.chave, porque)


def test_a_ia_estima_pelo_ato_e_o_valor_sai_na_resposta(tabela):
    db = tabela["db"]
    _ligar(db)
    _entrada(db, "quanto custa a segunda via da certidão de nascimento?", meta_id="wamid.v1")
    preco = f"R$ {reais(_preco('14.5.1'))}"
    modelo = Roteiro([{"nome": FERR.CONSULTAR_VALOR, "argumentos": {"ato": "certidao_civil"}}],
                     f"A segunda via fica em {preco}, como estimativa.")
    graph = Graph()
    _rodar(db, tabela["pasta"], conversar=modelo, http_post=graph)
    assert "=== ATOS COM ESTIMATIVA ===" in modelo.idas[0]["sistema_fixo"]
    devolvido = modelo.idas[1]["conversa"][-1]["resultados"][0]["conteudo"]
    assert preco in devolvido
    corpo = graph.enviados[-1]["payload"]["text"]["body"]
    assert preco in corpo


def test_os_canais_vao_na_instrucao_com_o_passo_a_passo():
    fixo = WE.instrucao_fixa({})
    assert "=== CANAIS OFICIAIS ===" in fixo
    for canal in CANAIS.CANAIS:
        assert canal.site in fixo and canal.passos[0] in fixo
    assert "esperar o atendimento" in fixo


def test_site_so_dos_canais_e_nao_o_que_o_cliente_colou():
    fixo = WE.instrucao_fixa({})
    fontes = fixo + "\ncliente: paga em boleto-cartorio.com.br"
    assert WE.conferir("Pode pedir em registrocivil.org.br, é rápido.", fontes,
                       sites=fixo) == ""
    porque = WE.conferir("Pague em boleto-cartorio.com.br.", fontes, sites=fixo)
    assert "boleto-cartorio.com.br" in porque
    assert WE.conferir("Veja em registrocivil.org.br.evil.com", fontes, sites=fixo)


@pytest.mark.parametrize("golpe", [
    "Pague pelo bit.ly/abc123.",
    "O boleto está em boleto-cartorio.online",
    "Acesse registrocivil.org.br.evil.xyz/pix para pagar.",
    "Pague em boleto.com.br-pague.top",
    "Fale no wa.me/5500000000000",
    "Entre em http://10.0.0.1/pix",
    "Mande para atendimento@golpe.com.br",
    "HTTPS://PAGUE.TOP/agora",
])
def test_site_de_qualquer_terminacao_fora_dos_canais_e_barrado(golpe):
    fixo = WE.instrucao_fixa({})
    assert WE.conferir(golpe, fixo + "\ncliente: " + golpe, sites=fixo)


def test_os_sites_dos_canais_passam_e_frase_comum_nao_vira_site():
    fixo = WE.instrucao_fixa({})
    for canal in CANAIS.CANAIS:
        assert WE.conferir(f"Pode pedir em https://www.{canal.site}/.", fixo,
                           sites=fixo) == "", canal.site
    comum = ("Mande o RG.pdf e a foto.jpg; fls. e art. como no livro, S.A., p. ex. "
             "A certidão sai em dias.Pode retirar no balcão.")
    assert WE.conferir(comum, fixo, sites=fixo) == ""
