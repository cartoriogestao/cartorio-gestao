"""A tela da conversa do WhatsApp: relatos 171 e 172 do oficial (02/12/2026).

    171 — «opção de salvar anexos e outras informações estão obstando
           completamente de ler o teor da mensagem na tela»
    172 — «preciso que o botão enter do teclado, quando digitada a mensagem,
           envie a mensagem»

O quadro do pedido repetia uma linha de botões por arquivo, aberto e sem limite
de altura, numa coluna de altura fixa: as mensagens ficavam sem lugar. E o Enter
envia (Shift+Enter pula linha), como no WhatsApp.

A SEGUNDA VOLTA (06/12/2026, o oficial: «tem que ficar mexendo pra cima e pra
baixo, não aproveita toda a página, faz um layout compatível com o app de
mensagem»): a tela vira a de um aplicativo de mensagem. Cabeçalho de uma faixa,
as mensagens com todo o meio (a única coisa que rola), a caixa de escrever numa
linha que cresce com o texto; o pedido, o «quem é», o clipe e os detalhes abrem
por cima das mensagens, sem empurrar nada; a tela vai até o pé da janela.

O comportamento do teclado e da altura foi conferido num navegador de verdade, com
a tela servida pela fixture; aqui fica a régua do que a tela entrega.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tests"))

from test_wa_atendente import _entrar, casa  # noqa: E402,F401
from test_wa_escrevente_conversa import _ligar  # noqa: E402
from test_wa_pedido_do_escrevente import _arquivo, _pedido, _usuario  # noqa: E402

JS = (RAIZ / "static" / "whatsapp_chat.js").read_text("utf-8")
CSS = (RAIZ / "static" / "app.css").read_text("utf-8")


def _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=4):
    db, app = casa["db"], casa["app"]
    _ligar(db)
    _usuario(db, "beatriz", "BEATRIZ EXEMPLO")
    cid, _ = _pedido(db, casa)
    for n in range(arquivos):
        _arquivo(db, cid, tmp_path, nome=f"documento-{n}.pdf")
    return _entrar(app, "beatriz").get(f"/whatsapp/{cid}").get_data(as_text=True)


def test_o_pedido_vem_fechado_e_os_anexos_ficam_dentro_dele(casa, tmp_path):
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path)
    abre = re.search(r"<details[^>]*data-wa-pedidos[^>]*>", tela)
    assert abre and " open" not in abre.group(0), "o pedido tem de vir fechado"
    quadro = tela[abre.start():tela.index("</details>", abre.end())]
    assert "<summary" in quadro and "Pedido " in quadro.split("</summary>")[0]
    assert quadro.count("data-wa-anexar") == 4 and "data-wa-pedido-protocolo" in quadro
    assert "data-wa-anexar" not in tela[:abre.start()] + tela[tela.index("</details>", abre.end()):]


def _regra(seletor):
    achou = re.search(r"(?m)^" + re.escape(seletor) + r"\{([^}]*)\}", CSS)
    assert achou, f"falta a regra {seletor}"
    return achou.group(1)


def test_so_as_mensagens_rolam_e_a_tela_vai_ate_o_pe(casa, tmp_path):
    mensagens = _regra(".wa-mensagens")
    assert "flex:1 1 0" in mensagens and "min-height:0" in mensagens and "overflow-y:auto" in mensagens
    assert "overflow-y:auto" not in _regra(".wa-coluna-conversa"), "a coluna não rola: só as mensagens"
    assert "minmax(0,1fr)" in _regra(".wa-chat") and "var(--wa-alto" in _regra(".wa-chat")
    assert "flex:none" in _regra(".wa-cabecalho") and "flex:none" in _regra(".wa-rodape")
    assert "function ajustarAltura()" in JS and '"--wa-alto"' in JS
    # a ordem da coluna é a de um aplicativo: cabeçalho, faixas, mensagens, rodapé
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=1)
    ordem = [tela.index(m) for m in ('<header class="wa-cabecalho">', 'class="wa-faixas"',
                                     "data-wa-mensagens", 'class="wa-rodape"')]
    assert ordem == sorted(ordem)


def test_o_que_nao_e_conversa_abre_por_cima(casa, tmp_path):
    corpo = _regra(".wa-pop-corpo")
    assert "position:absolute" in corpo and "max-height:" in corpo and "overflow:auto" in corpo
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=1)
    for marca in ("data-wa-pedidos", "wa-quem-e", "wa-anexar", "wa-mais"):
        abre = re.search(r'<details class="wa-pop[^"]*"[^>]*>', tela[tela.index(marca) - 60:])
        assert abre and " open" not in abre.group(0), f"{marca}: vem fechado e é um wa-pop"
    # o arquivo segue num formulário próprio, fora do formulário de enviar
    envio = tela[tela.index('class="wa-escrever"'):]
    envio = envio[:envio.index("</form>")]
    assert "wa-anexar-form" not in envio and "multipart" not in envio


def test_a_caixa_de_escrever_e_uma_linha_que_cresce(casa, tmp_path):
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=0)
    assert re.search(r'<textarea name="rascunho" rows="1" data-wa-caixa', tela)
    caixa = _regra(".wa-caixa-campo textarea")
    assert "max-height:" in caixa and "resize:none" in caixa
    assert "function crescerACaixa()" in JS
    sugestao = JS[JS.index("function mostrarSugestao()"):]
    assert "crescerACaixa();" in sugestao[:sugestao.index("\n  }\n")]


def test_o_enter_envia_e_o_shift_enter_pula_linha(casa, tmp_path):
    corpo = JS[JS.index("ENTER ENVIA (relato 172"):]
    corpo = corpo[:corpo.index("});") + 3]
    assert 'evento.key !== "Enter"' in corpo and "evento.shiftKey" in corpo
    assert "evento.isComposing" in corpo and "enfileirar()" in corpo
    assert "ctrlKey" not in corpo, "o Enter sozinho envia; não depende mais do Ctrl"
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=0)
    assert "<strong>Enter</strong> envia; <strong>Shift+Enter</strong> pula linha" in tela
    assert "Ctrl+Enter" not in tela
