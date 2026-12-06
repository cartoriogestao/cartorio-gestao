"""A tela da conversa do WhatsApp: relatos 171 e 172 do oficial (02/12/2026).

    171 — «opção de salvar anexos e outras informações estão obstando
           completamente de ler o teor da mensagem na tela»
    172 — «preciso que o botão enter do teclado, quando digitada a mensagem,
           envie a mensagem»

O quadro do pedido repetia uma linha de botões por arquivo, aberto e sem limite
de altura, numa coluna de altura fixa: as mensagens ficavam sem lugar. Agora ele
vem fechado, rola por dentro quando aberto, e as mensagens guardam um mínimo de
altura. E o Enter envia (Shift+Enter pula linha), como no WhatsApp.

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
    assert "<summary>" in quadro and "Pedido " in quadro.split("</summary>")[0]
    assert quadro.count("data-wa-anexar") == 4 and "data-wa-pedido-protocolo" in quadro
    assert "data-wa-anexar" not in tela[:abre.start()] + tela[tela.index("</details>", abre.end()):]


def test_o_pedido_aberto_rola_por_dentro_e_a_conversa_guarda_altura():
    assert re.search(r"\.wa-pedidos-corpo\{[^}]*max-height:[^;}]+;[^}]*overflow-y:auto", CSS)
    assert re.search(r"\.wa-mensagens\{flex:1 0 min\(\d+px,\d+vh\)\}", CSS)
    assert re.search(r"\.wa-coluna-conversa\{overflow-y:auto\}", CSS)


def test_o_enter_envia_e_o_shift_enter_pula_linha(casa, tmp_path):
    corpo = JS[JS.index("ENTER ENVIA (relato 172"):]
    corpo = corpo[:corpo.index("});") + 3]
    assert 'evento.key !== "Enter"' in corpo and "evento.shiftKey" in corpo
    assert "evento.isComposing" in corpo and "enfileirar()" in corpo
    assert "ctrlKey" not in corpo, "o Enter sozinho envia; não depende mais do Ctrl"
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=0)
    assert "<strong>Enter</strong> envia; <strong>Shift+Enter</strong> pula linha" in tela
    assert "Ctrl+Enter" not in tela
