"""Os caminhos do Windows no servidor reserva do macOS (caminhos_reserva.py)."""
from __future__ import annotations

import banco_pg
import caminhos_reserva as C

MAPA = r"C:\ProgramData\CartorioGestao\arquivos=/Users/x/Library/Application Support/CartorioGestao/arquivos"
MAC = "/Users/x/Library/Application Support/CartorioGestao/arquivos"


def test_sem_a_variavel_nada_muda(monkeypatch):
    monkeypatch.delenv(C.VARIAVEL, raising=False)
    caminho = r"C:\ProgramData\CartorioGestao\arquivos\rc\a.pdf"
    assert C.do_banco(caminho) == caminho
    assert C.para_o_banco(f"{MAC}/rc/a.pdf") == f"{MAC}/rc/a.pdf"
    assert banco_pg._valor_do_banco(caminho) == caminho


def test_o_caminho_do_windows_vira_o_da_copia_e_volta(monkeypatch):
    monkeypatch.setenv(C.VARIAVEL, MAPA)
    windows = r"C:\ProgramData\CartorioGestao\arquivos\protocolo\2026.10.57\ESCRITURA PÚBLICA.pdf"
    mac = f"{MAC}/protocolo/2026.10.57/ESCRITURA PÚBLICA.pdf"
    assert C.do_banco(windows) == mac
    assert C.para_o_banco(mac) == windows
    # o Windows não diferencia maiúsculas: a pasta gravada de outro jeito também serve
    assert C.do_banco(windows.replace("ProgramData", "PROGRAMDATA")) == mac
    assert C.do_banco(r"C:\ProgramData\CartorioGestao\arquivos") == MAC


def test_o_que_nao_e_da_pasta_mapeada_passa_igual(monkeypatch):
    monkeypatch.setenv(C.VARIAVEL, MAPA)
    for valor in (r"C:\Users\fulano\Proton Drive\x.pdf", r"C:\ProgramData\CartorioGestao\arquivosX\a",
                  "texto qualquer", "/selo/rtdpj/certidao", "/Users/x/outra/a.pdf", 12, None, b"C:\\a"):
        assert C.do_banco(valor) == valor
        assert C.para_o_banco(valor) == valor


def test_a_pasta_mais_longa_ganha(monkeypatch):
    monkeypatch.setenv(C.VARIAVEL, r"C:\A=/m/a;C:\A\B=/m/b")
    assert C.do_banco(r"C:\A\B\x.pdf") == "/m/b/x.pdf"
    assert C.do_banco(r"C:\A\x.pdf") == "/m/a/x.pdf"
    assert C.para_o_banco("/m/b/x.pdf") == r"C:\A\B\x.pdf"


def test_a_camada_do_banco_troca_nos_dois_sentidos(monkeypatch):
    monkeypatch.setenv(C.VARIAVEL, MAPA)
    windows = r"C:\ProgramData\CartorioGestao\arquivos\rc\a.pdf"
    assert banco_pg._valor_do_banco(windows) == f"{MAC}/rc/a.pdf"
    assert banco_pg._valor_para_o_banco(f"{MAC}/rc/a.pdf") == windows
    assert banco_pg._valor_para_o_banco(7) == "7"


def test_o_nativo_troca_linha_e_parametros(monkeypatch):
    monkeypatch.setenv(C.VARIAVEL, MAPA)
    assert C.linha_do_banco({"id": 1, "digi_path": r"C:\ProgramData\CartorioGestao\arquivos\a.pdf"}) == {
        "id": 1, "digi_path": f"{MAC}/a.pdf"}
    assert C.parametros_para_o_banco((f"{MAC}/a.pdf", 3)) == (r"C:\ProgramData\CartorioGestao\arquivos\a.pdf", 3)
    assert C.parametros_para_o_banco({"p": f"{MAC}/a.pdf"}) == {"p": r"C:\ProgramData\CartorioGestao\arquivos\a.pdf"}
    assert C.parametros_para_o_banco(None) is None
