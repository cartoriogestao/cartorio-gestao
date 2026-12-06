"""Conferência contra a produção, tirada de `tests/test_acervo_carga.py` em 04/12/2026.

Estes testes leem dado real da casa (o acervo do E-Ofício em `C:\\ProgramData\\CartorioGestao`),
só para leitura, e por isso saíram da suíte: na CI e no Mac eles pulavam, e no servidor do cartório liam o
acervo e os arquivos de verdade a cada rodada (relatório de adequação da suíte,
achado S3). O código é o mesmo; os testes da regra, com dado de mentira,
continuam em `tests/test_acervo_carga.py`, e é de lá que vêm os ajudantes importados abaixo.

COMO RODAR, À MÃO, NA MÁQUINA QUE TEM OS DADOS:
    python -m pytest tools/conferencias_de_producao/test_acervo_carga_contra_a_producao.py -q -p no:cacheprovider
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(RAIZ), str(RAIZ / "tests")]

import sqlite3  # noqa: E402
import acervo_carga as AC  # noqa: E402
from test_acervo_carga import AGORA, _so_as_cargas, banco  # noqa: E402


ACERVO_REAL = Path(r"C:\ProgramData\CartorioGestao") / AC.NOME_ACERVO


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_contra_o_acervo_real():
    con = banco()
    acervo = AC.abrir_acervo(ACERVO_REAL)
    r = AC.carregar_tudo(con, acervo, agora=AGORA)

    for nome, d in _so_as_cargas(r).items():
        assert "erro" not in d, (nome, d)
        assert d["lidos"] == d["inseridos"] + d["rejeitados"], nome
        assert d["inseridos"] > 0, nome

    # OS NUMEROS FORAM MEDIDOS DE NOVO EM 14/09/2026 — nove linhas a mais que
    # em 24/08/2026. **O ACERVO CRESCEU; A CARGA NAO MUDOU**, e a prova nao e
    # a leitura de quem mediu: e o que NAO se moveu junto.
    #
    #   - os oito protestos novos sao todos de pessoa fisica (CPF 980 -> 988) e
    #     nenhum tem cedente em `tbPessoa` (sem cedente 458 -> 466) — por isso
    #     CNPJ (386) e títulos com cedente (908) ficaram PARADOS (e o cedente
    #     NAO e de `tbPessoa`: ver a correcao de 29/10/2026, mais abaixo);
    #   - o mesmo-cedente-e-devedor (28), os devedores sem endereço (16), as
    #     intimações (1.176) e as quatro series de numeração que nao sao do
    #     protesto (RC_A, RC_C, PJ_A, TD_B) também ficaram parados.
    #
    # Mapeamento errado de coluna mexeria em TUDO isso de uma vez. O que se
    # moveu foi so o que o E-Ofício acrescentou no dia a dia: o acervo tem
    # `dtmE_Cartorio` até 10/09/2026, e a serventia trabalhou depois da data em
    # que este teste foi escrito. A nona linha a mais e a vazia do fim, que o
    # E-Ofício deixa e a carga rejeita pelo mesmo motivo de sempre.
    #
    # **E `PT_APONTAMENTO` CONFIRMA POR FORA:** o contador do protesto foi de
    # 2.156 para 2.164 — exatamente os oito que entraram —, e as outras quatro
    # series nao se moveram. Soma que fecha por dois caminhos.
    #
    # QUEM VIER ATUALIZAR ISTO DE NOVO: dois numeros congelados moram dentro
    # de NOME de chave (`protocolos ... (1373)` e `sem intimação ... (198)`).
    # Subir so os `assert` deixa o teste vermelho pela chave, e a mensagem
    # aponta para o lugar errado.
    assert r["protesto"]["lidos"] == 1379
    assert r["protesto"]["inseridos"] == 1374
    assert r["protesto"]["rejeitados"] == 5      # linhas sem nada
    assert r["protesto"]["avisados"] == 7        # sem número, entraram marcados
    # O DEVEDOR, medido em 25/08/2026 e remedido em 14/09/2026. Antes da
    # primeira data a carga nao o trazia, e sem ele a certidao de protesto nao
    # acha ninguem por nome nem por CPF.
    #
    # **OS OITO DEVEDORES NOVOS SAO OITO, E NAO NOVE**: um dos protestos que
    # entraram nao tem `intCodigoPessoa` que resolva em `tbPessoa`, e a carga
    # nao inventa devedor sem nome. E o CNPJ nao se moveu — quem chegou foi
    # pessoa fisica.
    assert con.execute("SELECT COUNT(*) FROM pt_devedores").fetchone()[0] == 1374
    por_tipo = dict(con.execute(
        """SELECT documento_tipo, COUNT(*) FROM pt_devedores
            GROUP BY documento_tipo"""))
    assert por_tipo == {"CPF": 988, "CNPJ": 386}   # nenhum sem documento
    # O CEDENTE, CORRIGIDO EM 29/10/2026. Os «908 com cedente» e os «466 sem
    # cedente em `tbPessoa`» que estavam aqui mediam o ENGANO: a carga lia o
    # cedente em `tbPessoa`, e o `intCodigoCedente` e chave de `tbCedente`.
    # Saiu tambem «o mesmo cedente e devedor» (28), que comparava numeros de
    # duas tabelas diferentes. A conferencia agora e a REGRA contra o proprio
    # acervo, e nao um numero congelado: o nome e o do registro da CRA
    # (primeira linha de `tbSDT` do protocolo), e sem ele a razao social de
    # `tbCedente` — o que o E-Oficio imprimia no aviso e na certidao.
    def _t(v):
        return (str(v).strip() or None) if v is not None else None
    regra = {
        f"tbAvisoProtesto:{chave}": _t(cra) or _t(razao)
        for chave, razao, cra in acervo.execute(
            """SELECT a.intChave, c.strRazaoSocial, s.Campo04
                 FROM tbAvisoProtesto a
                 LEFT JOIN tbCedente c ON c.intCodigoCedente = a.intCodigoCedente
                 LEFT JOIN (SELECT intProtocolo, MIN(intChave) chave FROM tbSDT
                             GROUP BY intProtocolo) sp
                        ON sp.intProtocolo = a.intProtocolo
                 LEFT JOIN tbSDT s ON s.intChave = sp.chave""")}
    gravado = {k: v for k, v in con.execute(
        """SELECT origem_chave, cedente_nome FROM pt_titulos
            WHERE origem_chave LIKE 'tbAvisoProtesto:%'""")}
    assert gravado
    assert {k: v for k, v in gravado.items() if regra[k] != v} == {}
    # A VIDA DOS TÍTULOS (14/10/2026, virada do protesto) acrescenta as suas
    # contagens — pagamentos, desistências, situações acertadas, o motivo da
    # remessa da CRA —, e elas são medidas em `test_vida_dos_titulos_*`. Aqui
    # se confere que as de antes continuam IGUAIS, e não que não há outras.
    esperado = {
        "devedores trazidos do acervo": 1374,
        "devedores sem endereço no acervo": 16,
        "protestos sem livro e folha no acervo": 1,
        # O QUE O RETORNO À CRA PRECISA, acrescentado em 01/09/2026 — e o que
        # o **ensaio contra a produção** achou, depois de todo o módulo passar
        # em teste de mesa:
        #
        #   `pendentes()` devolvia 1.211 atos, e **os 1.211 sem protocolo**;
        #   `apresentantes_pendentes()` devolvia **um grupo de código vazio**;
        #   e havia **zero** atos de INTIMACAO em 1.366 títulos.
        #
        # Ou seja: **nenhum retorno saía**, para nenhum título do acervo. O
        # sistema já recusava com a mensagem certa; ninguém tinha medido que a
        # recusa alcança todos.
        "protocolos trazidos do acervo (1373)": 1,
        "apresentantes trazidos do acervo (1357)": 1,
        # 1.115 por edital e 61 em mãos — **o edital é a rotina desta casa**,
        # e não a exceção.
        "intimações trazidas do acervo (1176)": 1,
        # E ESTES NÃO SE INVENTAM: sem edital publicado e sem entrega
        # confirmada, o ato não entra. Quase todos foram pagos ou desistidos
        # antes da intimação; 8 deles estão protestados, e são buraco do
        # próprio E-Ofício.
        "títulos sem intimação no acervo do E-Ofício (198) — a maioria foi "
        "paga ou desistida antes dela": 1,
    }
    contagens = r["protesto"]["contagens"]
    assert {k: contagens.get(k) for k in esperado} == esperado

    # OS ATOS DE PROTESTO E DE CANCELAMENTO, que a carga passou a trazer em
    # 25/08/2026 porque a CERTIDAO os cobrou: certidao positiva diz
    # "protestado no Livro X, fl. Y", e ate essa data so o apontamento entrava.
    # E A CONFERENCIA SE REPETE AQUI, nos atos: sete protestos a mais
    # (1.160 -> 1.167) e um cancelamento a mais (56 -> 57). **A DIFERENCA NAO E
    # A MESMA, e nao precisa ser**: o protesto novo e o cancelamento novo sao
    # fatos diferentes do acervo, e a carga le os dois da mesma tabela sem
    # tratar um como consequencia do outro.
    assert con.execute(
        "SELECT COUNT(*) FROM pt_atos WHERE tipo='PROTESTO'").fetchone()[0] == 1167
    assert con.execute(
        """SELECT COUNT(*) FROM pt_atos
            WHERE tipo='PROTESTO' AND folha IS NOT NULL""").fetchone()[0] == 1166
    assert con.execute(
        "SELECT COUNT(*) FROM pt_atos WHERE tipo='CANCELAMENTO'").fetchone()[0] == 57
    # Os 57 cancelamentos do acervo tem selo, todos.
    assert con.execute(
        """SELECT COUNT(*) FROM pt_atos
            WHERE tipo='CANCELAMENTO' AND selo IS NOT NULL""").fetchone()[0] == 57
    # E todo devedor entra com o nome de busca preenchido, senao a certidao
    # nao acha a pessoa pelo nome.
    assert con.execute(
        "SELECT COUNT(*) FROM pt_devedores WHERE nome_norm IS NULL").fetchone()[0] == 0

    assert r["rcpn"]["inseridos"] == 244         # 192+1 nasc., 20 cas., 31 ób.
    assert r["rcpj_rtd"]["inseridos"] == 72      # 41 RTD + 31 RCPJ
    assert r["registro_auxiliar"]["inseridos"] == 14

    # O Livro 3 vem de LivroAuxiliar. Se alguem trocar para tbRI_Auxiliar,
    # entram 1.273 atos do Livro 2 e este teste cai.
    numeros = [x[0] for x in con.execute(
        "SELECT numero FROM ra_registros ORDER BY numero")]
    assert numeros == [1315, 1332, 1409, 1468, 1531, 1549, 1550, 1551,
                       1552, 1553, 1554, 1560, 1628, 1636]

    # O CONTADOR FICA À FRENTE DO ACERVO. Estes números são os mesmos que
    # `tbPropriedadeRCPN` e `tbTD_Propriedade` declaram, e foi o ensaio contra
    # o banco de produção que mostrou que sem semear o primeiro ato novo
    # nasceria com o número 1.
    semeadas = {x["serie"]: x for x in r["numeracao"]["semeadas"]}
    # **Este e o numero que fecha a conta do acervo crescido**: 2.156 -> 2.164
    # sao EXATAMENTE os oito protestos que entraram acima. Contador do nucleo e
    # carga lendo a mesma coisa por dois caminhos — e por isso os dois servem de
    # prova um do outro.
    assert semeadas["PT_APONTAMENTO"]["maior_em_uso"] == 2164
    assert semeadas["RC_A"]["maior_em_uso"] == 19552
    assert semeadas["RC_C"]["maior_em_uso"] == 1976
    assert semeadas["PJ_A"]["maior_em_uso"] == 372
    assert semeadas["TD_B"]["maior_em_uso"] == 1508
    for x in semeadas.values():
        assert x["proximo"] == x["maior_em_uso"] + 1


@pytest.mark.skipif(not ACERVO_REAL.exists(),
                    reason="o acervo do E-Ofício não está nesta máquina")
def test_o_acervo_real_e_aberto_so_para_leitura():
    acervo = AC.abrir_acervo(ACERVO_REAL)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        acervo.execute("DELETE FROM tbAvisoProtesto")
