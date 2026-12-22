"""A IA do WhatsApp responde pela norma (07/12/2026).

Ordem do titular: «a IA consiga efetivamente responder todas as questões que
podem ser respondidas diretamente pelo código de normas, do TJMA e Nacional,
ou pela lei 6015. O resto pode passar para escrevente».

- a busca do atendimento vai primeiro ao CN-MA, ao CNN e à LRP, sem os artigos
  que casam com tudo e não respondem nada;
- a ferramenta lê o artigo pelo número;
- o prompt manda consultar a norma antes de chamar o escrevente.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import normativa as N  # noqa: E402
import wa_escrevente as WE  # noqa: E402
import wa_ferramentas as FERR  # noqa: E402
from test_wa_atendente import Graph, _entrada, _rodar, _sem_rede, casa  # noqa: E402,F401
from test_wa_escrevente_conversa import Roteiro, _ligar, _textos  # noqa: E402

DO_BALCAO = {"CN-MA (Prov. COGEX/TJMA 28/2026)", "CNN (Prov. CNJ 149/2023)",
             "Lei 6.015/1973 (LRP)"}


@pytest.mark.parametrize("termo, norma, artigo", [
    ("habilitação para casamento documentos", "CN-MA (Prov. COGEX/TJMA 28/2026)", "259"),
    ("registro de nascimento fora do prazo", "Lei 6.015/1973 (LRP)", "52"),
    ("mudança de prenome maior de idade", "Lei 6.015/1973 (LRP)", "56"),
    ("reconhecimento de firma por semelhança", "CN-MA (Prov. COGEX/TJMA 28/2026)", "861"),
    ("autenticação de cópia documento digital", "CN-MA (Prov. COGEX/TJMA 28/2026)", "838"),
    ("usucapião extrajudicial", "CNN (Prov. CNJ 149/2023)", "401"),
])
def test_a_busca_do_balcao_traz_o_artigo_que_responde(termo, norma, artigo):
    achados = N.busca_do_balcao(termo)
    assert (norma, artigo) in {(a["norma"], a["artigo"]) for a in achados}
    # as três normas do balcão vêm na frente
    assert achados[0]["norma"] in DO_BALCAO


def test_a_busca_do_balcao_nao_traz_os_artigos_que_casam_com_tudo():
    for termo in ("alteração de nome no cartório", "certidão de inteiro teor",
                  "registro de associação documentos", "cancelamento de protesto"):
        achados = N.busca_do_balcao(termo)
        pares = {(a["norma"], a["artigo"]) for a in achados}
        assert ("Lei 14.382/2022 (SERP)", "11") not in pares
        assert ("Lei estadual MA 9.109/2009 (Emolumentos)", "40") not in pares
        assert all(a["norma"] in DO_BALCAO for a in achados)


def test_sem_achado_nas_tres_a_busca_vai_as_outras_leis():
    achados = N.busca_do_balcao("duplicata escritural")
    normas = [a["norma"] for a in achados]
    assert sum(n in DO_BALCAO for n in normas) < 2       # as três quase não falam disso
    assert "Lei 13.775/2018" in normas                    # e a lei própria completa


def test_a_ferramenta_le_o_artigo_pelo_numero_e_explica_como_usar():
    texto, erro = FERR.consultar_norma(None, {"norma": "CN-MA", "artigo": "259"})
    assert not erro and "Art. 259" in texto and "habilitação" in texto
    assert texto.startswith("=== DA BASE NORMATIVA DA CASA")
    assert "responda você" in texto
    texto, erro = FERR.consultar_norma(None, {"artigo": "259"})
    assert erro and "diga a norma" in texto
    texto, erro = FERR.consultar_norma(None, {"norma": "CN-MA", "artigo": "99999"})
    assert erro and "não tem art." in texto
    texto, erro = FERR.consultar_norma(None, {"termo": "zzqx wwyk"})
    assert not erro and "Busque de novo com outras" in texto


def test_o_prompt_manda_responder_pela_norma_antes_de_dizer_nao_sei():
    fixo = WE.instrucao_fixa({"texto_base": "HORÁRIO: das 8h às 14h."})
    assert "consultar_norma ANTES de chamar o escrevente" in fixo
    assert "Código de Normas do TJMA, o Código Nacional de Normas e a Lei 6.015" in fixo
    assert WE.IDAS >= 5          # duas buscas, a resposta e uma correção
    descricao = next(f["descricao"] for f in FERR.definicoes() if f["nome"] == FERR.CONSULTAR_NORMA)
    assert "CN-MA" in descricao and "LRP" in descricao


def test_a_resposta_pela_norma_sai_com_o_artigo(casa):
    db = casa["db"]
    _ligar(db)
    _entrada(db, "quais documentos pra casar?", meta_id="wamid.norma-1")
    resposta = ("Pelo art. 259 do Código de Normas do TJMA, cada noivo leva documento de "
                "identidade e certidão de nascimento (ou de casamento com averbação do "
                "divórcio, para quem é divorciado).")
    modelo = Roteiro([{"nome": FERR.CONSULTAR_NORMA,
                       "argumentos": {"termo": "habilitação casamento documentos"}}],
                     resposta)
    graph = Graph()
    _rodar(db, casa["pasta"], conversar=modelo, http_post=graph)
    devolvido = modelo.idas[1]["conversa"][-1]["resultados"][0]["conteudo"]
    assert "Art. 259" in devolvido
    assert _textos(graph) and _textos(graph)[0].startswith("Pelo art. 259")


def test_a_ia_nao_recusa_registro_de_associacao():
    """07/12/2026: a IA disse a um cliente que a casa não registrava associação,
    porque o prompt dizia «esta serventia não registra pessoa jurídica». A casa
    registra (Registro Civil de Pessoas Jurídicas); empresa é que vai à Junta."""
    import wa_atendente as AT
    import wa_canais as CANAIS
    import wa_manual as MANUAL
    import wa_oficio as OFICIO
    import inspect
    fixo = WE.instrucao_fixa({"texto_base": ""})
    fontes = [fixo, inspect.getsource(AT), inspect.getsource(CANAIS),
              inspect.getsource(MANUAL), inspect.getsource(OFICIO)]
    for texto in fontes:
        assert "não registra pessoa jurídica" not in texto
        assert "não registra empresa nem pessoa jurídica" not in texto
    assert "Associação, fundação, organização religiosa e sociedade simples" in fixo
    assert "Junta Comercial" in fixo
