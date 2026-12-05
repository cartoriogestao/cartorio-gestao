"""Conferência contra a produção, tirada de `tests/test_ri_selo_do_ato.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_ri_selo_do_ato.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_ri_selo_do_ato_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import json  # noqa: E402
import sqlite3  # noqa: E402
import ato_selado as AS  # noqa: E402


ACERVO = Path("C:/ProgramData/CartorioGestao/acervo_eoficio.sqlite3")


def _envelopes_reais() -> list[dict]:
    """Os 120 selos de verdade que esta casa mandou pelos dois caminhos."""
    if not ACERVO.exists():
        return []
    con = sqlite3.connect(f"file:{ACERVO}?mode=ro", uri=True)
    return [json.loads(m) for (m,) in con.execute(
        "SELECT memJson FROM tbSeloIndividual WHERE strURLAto IN (?,?) "
        "AND memJson IS NOT NULL",
        (AS.CAMINHO_DO_ATO_DO_RI_SEM_VALOR,
         AS.CAMINHO_DO_ATO_DO_RI_COM_VALOR))]


def test_o_envelope_reproduz_os_120_QUE_A_CASA_MANDOU():
    """**A prova é o acervo inteiro, e não a minha ideia do envelope.**

    Remonta cada um dos 120 selos reais e compara. É a lição mais cara deste
    projeto — «teste que aplica a suposição aos dois lados não testa a
    suposição»: 37 testes conferiam o pedido de selo contra a MINHA ideia do
    envelope e passavam todos, com o defeito que impedia a casa inteira de
    selar.

    **E ELE FIXA O QUE AINDA DIFERE, com o número de cada caso**, para
    diferença NOVA ficar vermelha aqui em vez de aparecer no balcão:

      `folha`          a casa mandou `'0'` em 42; daqui sai ausente, que é a
                       forma dos outros 78. Ver o cabeçalho do módulo.
      caixa do texto   `descricaoNatureza` sai em MAIÚSCULAS, como no envelope
                       irmão da prenotação. 115 dos 120 já vinham assim; os
                       outros 5 são a mesma frase noutra caixa.
      valor zero       **um** ato foi por `com-valor` declarando `baseCalculo:
                       0.0` — uma averbação de encerramento de matrícula, que
                       não tem valor econômico. Daqui ele sairia por
                       `sem-valor`, e é o certo: zero não é valor declarado.
      espaço à direita 24 campos vêm preenchidos até a largura da coluna
                       (`'2-Q       '`), porque o E-Ofício usa `char(10)`. É o
                       mesmo artefato que `ri_schema.norm` existe para limpar,
                       e a docstring dela diz por quê: «é por aí que os
                       vínculos se perdem». Daqui sai sem o preenchimento.
    """
    reais = _envelopes_reais()
    if not reais:
        pytest.skip("o acervo do E-Ofício não está nesta máquina")
    assert len(reais) == 120, "o acervo mudou de tamanho — meça de novo"

    iguais = com_folha = so_a_caixa = valor_zero = com_espaco = 0
    diferentes = []
    for real in reais:
        ds = real["dadosSelo"]
        meu = AS.envelope_do_ato_do_ri(
            matricula=real["matricula"],
            numero_do_ato=real["registroAverbacao"],
            escrevente=ds["escrevente"],
            versao_tabela=ds["versaoTabelaDeCustas"],
            descricao_natureza=ds["descricaoNatureza"], livro=ds["livro"],
            codigo_tj=ds["codigoTipoAto"], protocolo=real["protocolo"],
            base_calculo=real.get("baseCalculo"),
            partes=ds["partes"]["parteAto"])
        esperado = json.loads(json.dumps(real))

        if esperado["dadosSelo"].pop("folha", None) is not None:
            com_folha += 1
        if ds["descricaoNatureza"] != ds["descricaoNatureza"].upper():
            so_a_caixa += 1
        # O PREENCHIMENTO DO `char(10)` NÃO É CONTEÚDO — compara-se o que foi
        # escrito, e não até onde a coluna do E-Ofício ia.
        for campo in ("livro", "descricaoNatureza"):
            if esperado["dadosSelo"][campo] != esperado["dadosSelo"][campo].strip():
                com_espaco += 1
        esperado["dadosSelo"]["livro"] = ds["livro"].strip()
        esperado["dadosSelo"]["descricaoNatureza"] = \
            ds["descricaoNatureza"].strip().upper()
        if "baseCalculo" in esperado and float(esperado["baseCalculo"]) == 0:
            esperado.pop("baseCalculo")
            esperado["quantidade"] = 1
            valor_zero += 1

        if meu == esperado:
            iguais += 1
        else:
            diferentes.append((real.get("matricula"), meu, esperado))

    assert not diferentes, (
        f"{len(diferentes)} envelope(s) não se reproduzem — o primeiro é da "
        f"matrícula {diferentes[0][0]}")
    assert iguais == 120
    assert (com_folha, so_a_caixa, valor_zero, com_espaco) == (42, 5, 1, 24), (
        "o que difere mudou de tamanho: meça de novo antes de mexer no teste")
