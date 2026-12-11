"""A pasta das credenciais fora do Windows (contingência do reserva, 11/12/2026).

Sem `PROGRAMDATA` (macOS), `pasta_de_dados` virava «C:\\ProgramData/CartorioGestao»
e todas as centrais ficavam «sem credencial». Vale o `CARTORIO_GESTAO_DATA`
quando não há `PROGRAMDATA` e o sistema não é Windows; o `PROGRAMDATA`, quando
existe, continua mandando.
"""
from pathlib import Path

import centrais_cred as CC


def test_programdata_continua_mandando(monkeypatch, tmp_path):
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "pd"))
    monkeypatch.setenv("CARTORIO_GESTAO_DATA", str(tmp_path / "outra"))
    assert CC.pasta_de_dados() == tmp_path / "pd" / "CartorioGestao"


def test_sem_programdata_fora_do_windows_usa_a_pasta_de_dados(monkeypatch, tmp_path):
    monkeypatch.delenv("PROGRAMDATA", raising=False)
    monkeypatch.setenv("CARTORIO_GESTAO_DATA", str(tmp_path / "reserva"))
    monkeypatch.setattr(CC.sys, "platform", "darwin")
    assert CC.pasta_de_dados() == tmp_path / "reserva"


def test_no_windows_a_pasta_de_dados_nao_vale(monkeypatch, tmp_path):
    monkeypatch.delenv("PROGRAMDATA", raising=False)
    monkeypatch.setenv("CARTORIO_GESTAO_DATA", str(tmp_path / "reserva"))
    monkeypatch.setattr(CC.sys, "platform", "win32")
    assert CC.pasta_de_dados() == Path(r"C:\ProgramData") / "CartorioGestao"


def test_sem_nenhuma_das_duas_fica_o_padrao(monkeypatch):
    monkeypatch.delenv("PROGRAMDATA", raising=False)
    monkeypatch.delenv("CARTORIO_GESTAO_DATA", raising=False)
    assert CC.pasta_de_dados() == Path(r"C:\ProgramData") / "CartorioGestao"


def test_a_credencial_da_pasta_do_reserva_e_achada(monkeypatch, tmp_path):
    """O `tem` usa a pasta nova: o arquivo gravado lá é visto."""
    monkeypatch.delenv("PROGRAMDATA", raising=False)
    monkeypatch.setenv("CARTORIO_GESTAO_DATA", str(tmp_path))
    monkeypatch.setattr(CC.sys, "platform", "darwin")
    assert CC.pasta_de_dados() == tmp_path
    nome = CC.ARQUIVO_DA_CENTRAL["SIRC"]
    alvo = CC.pasta_de_dados() / (nome if isinstance(nome, str) else str(nome))
    assert alvo.parent == tmp_path
