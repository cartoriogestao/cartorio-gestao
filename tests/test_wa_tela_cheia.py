"""A tela cheia do WhatsApp (09/12/2026).

O oficial: «não tem espaço pra ver as mensagens. Preciso ter uma experiência de
tela grande, quero ver toda conversa, assim como seria num aplicativo de
mensagem». A lista e a conversa passam a cobrir a janela inteira, como o
WhatsApp no computador: sem o menu, a faixa vermelha e as abas do sistema por
cima; a lista estreita, de linhas baixas; a conversa com o resto. É o padrão; o
«⤡» volta à tela com o menu, e a escolha fica guardada no navegador. O «⌂» leva
de volta ao sistema.

Conferido num navegador de verdade, com a tela servida pela fixture: em
1920×1080 a área das mensagens foi de cerca de 720 para 949 px de altura; em
1366×768 a faixa vermelha, o topo e as abas do módulo deixaram de comer metade
da tela. Aqui fica a régua do que a tela entrega.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "tests"))

from test_wa_tela_relatos_171_172 import (  # noqa: E402,F401
    CSS, JS, _tela_com_pedido_e_arquivos, casa,
)


def _regra(seletor):
    achou = re.search(r"(?m)^" + re.escape(seletor) + r"\{([^}]*)\}", CSS)
    assert achou, f"falta a regra {seletor}"
    return achou.group(1)


def test_a_conversa_cobre_a_janela_inteira(casa, tmp_path):
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=1)
    assert re.search(r'<div class="wa-chat wa-tela-cheia wa-com-conversa"', tela)
    cheia = _regra(".wa-chat.wa-tela-cheia")
    assert "position:fixed" in cheia and "inset:0" in cheia and "100dvh" in cheia
    assert "minmax(0,1fr)" in cheia, "a conversa leva o que sobra da lista"
    # os botões flutuantes do sistema cobririam o Enviar
    assert re.search(r"html\.wa-em-tela-cheia \.wa-atalho[^{]*\.prod-rapida[^{]*\.ajuda-caixa\{display:none!important\}", CSS)


def test_da_para_sair_da_tela_cheia_e_voltar_ao_sistema(casa, tmp_path):
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=1)
    assert "data-wa-tela-cheia" in tela, "falta o botão de alternar"
    assert re.search(r'<a class="wa-icone wa-sair-do-whatsapp" href="/"', tela), "falta o «⌂» ao sistema"
    assert "display:none" in _regra(".wa-sair-do-whatsapp")
    assert "display:inline-grid" in _regra(".wa-tela-cheia .wa-sair-do-whatsapp")
    # a escolha fica no navegador, e o padrão é a tela cheia
    assert '"wa-tela-cheia"' in JS and "localStorage.setItem(CHAVE_DA_TELA" in JS
    assert 'aplicarTela(lembrarTela() !== "0")' in JS


def test_a_lista_fica_estreita_e_as_mensagens_largas(casa):
    assert "clamp(290px,24vw,380px)" in _regra(".wa-chat.wa-tela-cheia")
    item = _regra(".wa-tela-cheia .wa-item")
    assert "padding:8px 12px" in item and "box-shadow:none" in item
    assert "max-width:min(65%,760px)" in _regra(".wa-tela-cheia .wa-balao")


def test_a_ajuda_da_caixa_so_aparece_quando_avisa_de_algo(casa, tmp_path):
    # sem o token da Meta, a nota diz o que falta: fica visível
    tela = _tela_com_pedido_e_arquivos(casa, tmp_path, arquivos=1)
    nota = re.search(r'<p class="small muted wa-escrever-nota[^"]*"', tela).group(0)
    assert ("wa-nota-de-ajuda" in nota) == ("Falta token" not in tela)
    assert "display:none" in _regra(".wa-tela-cheia .wa-nota-de-ajuda")


def test_no_celular_continua_uma_coluna(casa):
    celular = CSS[CSS.index("@media(max-width:768px){\n  /* No celular"):]
    celular = celular[:celular.index("\n}\n")]
    assert ".wa-chat.wa-tela-cheia{grid-template-columns:minmax(0,1fr);height:100dvh}" in celular
    assert ".wa-tela-cheia .wa-guardar{font-size:0" in celular
