"""A tela do SIRC (T057): o «Validar» não testa a senha, e o «já estava no SIRC».

    · As `validar*` são as funções de TESTE do SIRC (manual, Anexo VIII, p.
      105). A tela tratava a recusa do validar como se a senha estivesse
      errada; agora diz que ela não prova isso.
    · «Já existe registro civil com a mesma matrícula», no envio pela tela,
      fica em `ge_envios` como `JA_NO_SIRC`, sai da lista e avisa.

Nomes e matrículas daqui são inventados; nenhuma credencial é usada.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gestor_envios as GENV                                     # noqa: E402
import sirc_cliente as SC                                        # noqa: E402
from test_sirc_remessa_tela import (                             # noqa: E402,F401
    _abrir, _assento_pronto, _enviar_com, _liso, _matricula_do, _relatorio,
    _token, casa)


# ------------------------------------------------ o «Validar»


def test_a_tela_diz_que_validar_e_teste_e_nao_testa_a_senha(casa):
    _assento_pronto(casa, nome="LOTE PARA VALIDAR", numero=21)
    html = _abrir(casa)
    assert "«Validar» é a operação de TESTE do SIRC" in html
    assert "NÃO testa a senha real" in html
    assert "p. 105" in html


def test_a_recusa_do_validar_nao_vira_senha_errada(casa, monkeypatch):
    """A recusa vem com o motivo do SIRC — e com a frase que diz que ela não
    prova senha errada, em vez de ficar sozinha como «senha inválida»."""
    _assento_pronto(casa, nome="LOTE RECUSADO NO VALIDAR", numero=22)

    def _recusa(especie, conteudo, *, cns, prazo=120, pasta=None):
        raise SC.SircRecusou("O SIRC recusou ao validar o lote de nascimento: "
                             "Usuário ou senha inválidos")

    monkeypatch.setattr(SC, "validar", _recusa)
    html = casa["cliente"].get("/rcpn/sirc").get_data(as_text=True)
    r = casa["cliente"].post("/rcpn/sirc/arquivo/1/validar",
                             data={"csrf_token": _token(html)},
                             follow_redirects=True)
    texto = _liso(r.get_data(as_text=True))
    assert "Usuário ou senha inválidos" in texto
    assert "não quer dizer que a senha cadastrada esteja errada" in texto
    assert _liso(SC.AVISO_DO_VALIDAR) in texto


# ------------------------------------------------ «já estava no SIRC»


def test_ja_no_sirc_pela_tela_tem_baixa_propria_e_sai_da_lista(casa, monkeypatch):
    _assento_pronto(casa, nome="JA ESTAVA LA", numero=23)
    matricula = _matricula_do(casa, "JA ESTAVA LA")
    texto, linhas = _enviar_com(casa, monkeypatch, _relatorio(
        (matricula, "false", "Ja existe registro civil com a MESMA MATRICULA")))
    assert len(linhas) == 1
    assert linhas[0]["situacao"] == GENV.JA_NO_SIRC
    assert linhas[0]["canal"] == "API" and matricula in linhas[0]["protocolo"]
    assert "já estava(m) no SIRC" in texto and "SIRC-Web" in texto
    assert "recusou" not in texto
    assert "JA ESTAVA LA" not in _abrir(casa)


def test_no_lote_misto_so_o_ja_no_sirc_sai_e_a_recusa_fica(casa, monkeypatch):
    _assento_pronto(casa, nome="JA LA DO LOTE", numero=24)
    _assento_pronto(casa, nome="RECUSA DO LOTE", numero=25)
    texto, linhas = _enviar_com(casa, monkeypatch, _relatorio(
        (_matricula_do(casa, "JA LA DO LOTE"), "false",
         "Já existe registro civil com a mesma matrícula"),
        (_matricula_do(casa, "RECUSA DO LOTE"), "false", "Outro motivo")))
    assert [x["situacao"] for x in linhas] == [GENV.JA_NO_SIRC]
    assert "recusou 1" in texto and "Outro motivo" in texto
    pagina = _abrir(casa)
    assert "JA LA DO LOTE" not in pagina and "RECUSA DO LOTE" in pagina
