"""O pente fino do WhatsApp (07/12/2026): o que a IA dizia de errado ao cliente.

- «O código vem impresso no recibo», dito a quem mandou número de protesto (que
  nunca tem código) ou tem papel de antes do código;
- número de processo judicial tratado como protocolo sem código;
- «Até mais!», «Até logo!» a cada «blz» da pessoa que já se despediu;
- seis respostas a um robô de recarga que falava sozinho.

NADA AQUI FALA COM A META NEM COM PROVEDOR DE VERDADE.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import wa_atendente as AT  # noqa: E402
import wa_escrevente as WE  # noqa: E402
from test_wa_atendente import (AGORA, Graph, _entrada, _rodar, _sem_rede,  # noqa: E402,F401
                               _um, casa)
from test_wa_escrevente_conversa import Roteiro, _ligar, _textos  # noqa: E402

MAIS_TARDE = "2026-10-26T10:05:00"
DEPOIS = "2026-10-26T10:10:00"
BEM_DEPOIS = "2026-10-26T10:15:00"
PROCESSO = "0001234-56.2026.8.10.0001"          # número de exemplo, padrão do CNJ


# ---------------------------------------------- as regras sem banco nenhum


def test_o_prompt_diz_quando_o_codigo_existe_e_nao_promete_que_esta_no_papel():
    fixo = WE.instrucao_fixa({"texto_base": "HORÁRIO: das 8h às 14h."})
    assert "Protesto nunca tem código" in fixo
    assert "impresso antes disso não tem o código" in fixo
    assert "Nunca diga que o código «vem sempre» no recibo" in fixo
    assert "impressa no recibo" not in fixo
    assert "Número de processo judicial" in fixo
    assert WE.SILENCIO in fixo


def test_o_numero_de_processo_e_o_protocolo_sem_codigo_viram_aviso_no_estado():
    processo = WE.avisos_de_numero(f"tenho o processo {PROCESSO}, como fica?")
    assert len(processo) == 1 and "PROCESSO JUDICIAL" in processo[0]
    # sem pontos e traço também é processo, e não vira protocolo
    assert "PROCESSO JUDICIAL" in WE.avisos_de_numero("00012345620268100001")[0]
    protocolo = WE.avisos_de_numero("meu protocolo é 2026.10.35")
    assert len(protocolo) == 1 and "sem o código" in protocolo[0]
    assert "protesto" in protocolo[0]
    # identificado (número e código conferidos), não há o que avisar
    assert WE.avisos_de_numero("protocolo 2026.10.35", identificado=True) == []
    # data, valor e telefone não são protocolo
    assert WE.avisos_de_numero("vence 10.12.2026, R$ 2.026,10, fone 2026-1035") == []


def test_o_marcador_de_silencio_nao_sai_misturado_com_texto():
    assert WE.conferir(WE.SILENCIO, "") == ""
    assert "misturou" in WE.conferir(f"Até mais! {WE.SILENCIO}", "")


# ---------------------------------------------- com o banco


def test_o_numero_de_processo_chega_ao_modelo_como_processo(casa):
    db = casa["db"]
    _ligar(db)
    _entrada(db, f"bom dia, é sobre o processo {PROCESSO}", meta_id="wamid.pf1")
    modelo = Roteiro("Do que se trata o processo? É mandado ou ofício?")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    sistema = modelo.idas[0]["sistema"]
    assert "NÚMERO DE PROCESSO JUDICIAL" in sistema
    assert "parece um número de protocolo" not in sistema


def test_o_protocolo_sem_codigo_chega_ao_modelo_sem_prometer_o_codigo(casa):
    db = casa["db"]
    _ligar(db)
    _entrada(db, "quero saber do protocolo 2026.10.35", meta_id="wamid.pf2")
    modelo = Roteiro("Para ver o andamento por aqui preciso do código de acompanhamento.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    sistema = modelo.idas[0]["sistema"]
    assert "parece um número de protocolo, sem o código" in sistema
    assert "não afirme que o código está no papel dela" in sistema


def test_o_horario_sem_dias_nao_vira_hoje_atende(casa):
    db = casa["db"]
    _ligar(db)
    _entrada(db, "vcs abrem hoje?", meta_id="wamid.pf3")
    modelo = Roteiro("O atendimento é das 8h às 14h, nos dias de expediente.")
    _rodar(db, casa["pasta"], conversar=modelo, http_post=Graph())
    assert "nem se abre hoje ou amanhã" in modelo.idas[0]["sistema"]


def test_o_robo_que_fala_sozinho_recebe_uma_resposta_e_depois_silencio(casa):
    db = casa["db"]
    _ligar(db)
    cid = _entrada(db, "Bem-vindo ao canal de recargas! Envie o número com DDD.",
                   meta_id="wamid.pf4")
    graph = Graph()
    _rodar(db, casa["pasta"], conversar=Roteiro("Aqui é o canal do cartório, não fazemos "
                                                "recarga."), http_post=graph)
    assert _textos(graph) == ["Aqui é o canal do cartório, não fazemos recarga."]
    _entrada(db, "O número informado não foi identificado na nossa base.",
             meta_id="wamid.pf4b", quando=AGORA)
    graph2 = Graph()
    AT.rodada(db, agora=MAIS_TARDE, pasta_de_dados=casa["pasta"],
              conversar=Roteiro(WE.SILENCIO), http_post=graph2)
    assert _textos(graph2) == []                       # nada sai, nem o marcador
    reg = _um(db, "SELECT caso, enviado, motivo FROM wa_ia_registro WHERE conversa_id=%s "
                  "ORDER BY id DESC LIMIT 1", (cid,))
    assert (reg["caso"], reg["enviado"], reg["motivo"]) == (
        AT.CASO_CORTESIA, 0, WE.MOTIVO_DO_SILENCIO)
    assert _um(db, "SELECT count(*) AS n FROM wa_pedido WHERE conversa_id=%s", (cid,))["n"] == 0
    msg = _um(db, "SELECT ia_situacao FROM wa_mensagem WHERE meta_id=%s", ("wamid.pf4b",))
    assert msg["ia_situacao"] == AT.WA.IA_CORTESIA


def test_o_silencio_na_primeira_resposta_nao_vale_e_o_marcador_nao_sai(casa):
    db = casa["db"]
    _ligar(db)
    _entrada(db, "preciso de uma certidão", meta_id="wamid.pf5")
    graph = Graph()
    _rodar(db, casa["pasta"], conversar=Roteiro(WE.SILENCIO), http_post=graph)
    assert WE.SILENCIO not in " ".join(_textos(graph))
    assert _textos(graph) == [WE.RESPOSTA_SEM_TEXTO]


def test_a_despedida_repetida_nao_ganha_outro_ate_logo(casa):
    db = casa["db"]
    _ligar(db)
    cid = _entrada(db, "tá bom obrigada", meta_id="wamid.pf6")
    _rodar(db, casa["pasta"], conversar=Roteiro("Por nada! Qualquer coisa, é só chamar."),
           http_post=Graph())
    _entrada(db, "Blz", meta_id="wamid.pf6b", quando=AGORA)
    modelo, graph = Roteiro("Até mais!"), Graph()
    AT.rodada(db, agora=MAIS_TARDE, pasta_de_dados=casa["pasta"], conversar=modelo,
              http_post=graph)
    assert modelo.idas == [] and _textos(graph) == []
    _entrada(db, "Tá bom 👍", meta_id="wamid.pf6c", quando=MAIS_TARDE)
    modelo, graph = Roteiro("Até logo!"), Graph()
    AT.rodada(db, agora=DEPOIS, pasta_de_dados=casa["pasta"], conversar=modelo,
              http_post=graph)
    assert modelo.idas == [] and _textos(graph) == []
    assert (_um(db, "SELECT status FROM wa_conversa WHERE id=%s", (cid,))["status"]
            == AT.WA.AGUARDANDO)
    # a pergunta nova, depois, sobe normalmente
    _entrada(db, "ah, e quanto custa a certidão?", meta_id="wamid.pf6d", quando=DEPOIS)
    modelo = Roteiro("Vou confirmar com o escrevente.")
    AT.rodada(db, agora=BEM_DEPOIS, pasta_de_dados=casa["pasta"], conversar=modelo,
              http_post=Graph())
    assert len(modelo.idas) == 1


def test_o_ok_que_responde_uma_pergunta_sobe_ao_modelo(casa):
    db = casa["db"]
    _ligar(db)
    _entrada(db, "obrigado", meta_id="wamid.pf7")
    _rodar(db, casa["pasta"], conversar=Roteiro("Por nada! Quer que eu já peça a certidão?"),
           http_post=Graph())
    _entrada(db, "ok", meta_id="wamid.pf7b", quando=AGORA)
    modelo = Roteiro("Certo, vou pedir.")
    AT.rodada(db, agora=MAIS_TARDE, pasta_de_dados=casa["pasta"], conversar=modelo,
              http_post=Graph())
    assert len(modelo.idas) == 1
