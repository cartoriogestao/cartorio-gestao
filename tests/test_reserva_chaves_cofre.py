"""O cofre da automação vai à reserva no pacote de chaves (reserva_chaves.py, 08/12/2026)."""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

import reserva_chaves as RCH

COFRE = json.dumps({"versao": 1, "kdf": {"n": 1}, "verificador": "x",
                    "itens": {"banco_parcela": {"bloco": "cifrado"}}}).encode()


def _pasta_do_principal(tmp_path):
    pasta = tmp_path / "windows"
    (pasta / "cofre_automacao").mkdir(parents=True)
    (pasta / "cofre_automacao" / "cofre.json").write_bytes(COFRE)
    (pasta / "cofre_automacao" / "guardiao.json").write_text("{}")      # o canal não viaja
    (pasta / "secret.key").write_bytes(b"s")
    return pasta


def test_o_cofre_entra_no_pacote_e_o_canal_nao(tmp_path, monkeypatch):
    monkeypatch.delenv("CG_COFRE_AUTOMACAO", raising=False)
    arquivos = RCH.juntar(_pasta_do_principal(tmp_path))
    assert sorted(arquivos) == [RCH.COFRE, "secret.key"]
    assert arquivos[RCH.COFRE] == COFRE


def test_a_reserva_grava_o_cofre_restrito(tmp_path, monkeypatch):
    monkeypatch.delenv("CG_COFRE_AUTOMACAO", raising=False)
    privada = tmp_path / "chave"
    publica = RCH.gerar_par(privada)
    pacote = RCH.cifrar(RCH.juntar(_pasta_do_principal(tmp_path)), publica)
    mac = tmp_path / "mac"
    gravados = RCH.gravar(mac, RCH.decifrar(pacote, privada))
    assert sorted(gravados) == [RCH.COFRE, "secret.key"]
    cofre = mac / "cofre_automacao" / "cofre.json"
    assert cofre.read_bytes() == COFRE
    if os.name == "posix":
        assert stat.S_IMODE(cofre.stat().st_mode) == 0o600
        assert stat.S_IMODE(cofre.parent.stat().st_mode) == 0o700
    assert not (mac / "cofre_automacao" / "guardiao.json").exists()


def test_o_mac_que_assumiu_nao_troca_o_cofre_dele(tmp_path, monkeypatch):
    monkeypatch.delenv("CG_COFRE_AUTOMACAO", raising=False)
    mac = tmp_path / "mac"
    (mac / "cofre_automacao").mkdir(parents=True)
    (mac / "cofre_automacao" / "cofre.json").write_bytes(b'{"kdf": {}, "itens": {"do_mac": {}}}')
    gravados = RCH.gravar(mac, {RCH.COFRE: COFRE, "secret.key": b"s"}, com_cofre=False)
    assert gravados == ["secret.key"]
    assert b"do_mac" in (mac / "cofre_automacao" / "cofre.json").read_bytes()


def test_o_que_nao_tem_forma_de_cofre_nao_cobre_o_bom(tmp_path, monkeypatch):
    monkeypatch.delenv("CG_COFRE_AUTOMACAO", raising=False)
    mac = tmp_path / "mac"
    (mac / "cofre_automacao").mkdir(parents=True)
    (mac / "cofre_automacao" / "cofre.json").write_bytes(COFRE)
    assert RCH.gravar(mac, {RCH.COFRE: b"lixo"}) == []
    assert (mac / "cofre_automacao" / "cofre.json").read_bytes() == COFRE


def test_o_cofre_fora_do_lugar_pela_variavel(tmp_path, monkeypatch):
    fora = tmp_path / "em-outro-lugar" / "cofre.json"
    fora.parent.mkdir()
    fora.write_bytes(COFRE)
    monkeypatch.setenv("CG_COFRE_AUTOMACAO", str(fora))
    vazia = tmp_path / "vazia"
    vazia.mkdir()
    assert RCH.juntar(vazia) == {RCH.COFRE: COFRE}


def test_outro_caminho_com_pasta_continua_recusado(tmp_path):
    assert not RCH.e_segredo("cofre_automacao/outra.json")
    assert RCH.gravar(tmp_path, {"../fora.key": b"x", "a/b.cred": b"y"}) == []


# --- `reserva.py chaves` (receber_chaves, #758): quem assumiu fica com o cofre dele ----------
COFRE_DO_MAC = json.dumps({"versao": 1, "kdf": {"n": 2}, "verificador": "y",
                           "itens": {"do_mac": {"bloco": "cifrado"}}}).encode()


class _BancoDoPacote:
    """`with _abrir(dsn) as pg, pg.cursor() as c`: a tabela existe e o pacote está nela."""

    def __init__(self, impressao, pacote):
        self._respostas = [("reserva_pacote",), (impressao, pacote)]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self._linha = self._respostas.pop(0)
        return self

    def fetchone(self):
        return self._linha


@pytest.mark.parametrize("modo, grava_o_cofre", [("0", False), (" 0 ", False),
                                                 ("1", True), ("", True), (None, True)])
def test_receber_chaves_so_troca_o_cofre_de_quem_nao_assumiu(tmp_path, monkeypatch, modo,
                                                             grava_o_cofre):
    ferramentas = str(Path(__file__).resolve().parent.parent / "tools")
    if ferramentas not in sys.path:
        sys.path.insert(0, ferramentas)
    import reserva as R
    monkeypatch.delenv("CG_COFRE_AUTOMACAO", raising=False)
    if modo is None:
        monkeypatch.delenv("CG_MODO_RESERVA", raising=False)
    else:
        monkeypatch.setenv("CG_MODO_RESERVA", modo)
    privada = tmp_path / "reserva-chave.privada"
    publica = RCH.gerar_par(privada)
    arquivos = RCH.juntar(_pasta_do_principal(tmp_path))          # cofre fictício + secret.key
    pacote = RCH.cifrar(arquivos, publica)
    monkeypatch.setattr(R, "_abrir",
                        lambda dsn: _BancoDoPacote(RCH.impressao(arquivos, publica), pacote))
    mac = tmp_path / "mac"
    (mac / "cofre_automacao").mkdir(parents=True)
    (mac / "cofre_automacao" / "cofre.json").write_bytes(COFRE_DO_MAC)
    assert R.receber_chaves("dsn", "producao", privada, mac) == 0
    assert (mac / "secret.key").read_bytes() == b"s"
    esperado = COFRE if grava_o_cofre else COFRE_DO_MAC
    assert (mac / "cofre_automacao" / "cofre.json").read_bytes() == esperado
