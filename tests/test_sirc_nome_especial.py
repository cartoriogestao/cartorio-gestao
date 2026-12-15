"""O nome que não é nome, e o nome especial — recusa do SIRC-Web, 12/2026.

    O SIRC recusou um nascimento com termo de paternidade negativo: «Filiação
    1: O nome deve ser marcado como especial.||Filiação 1: Nome Especial foi
    encontrado: DECLARADO, NÃO.» O pai estava gravado «NÃO DECLARADO» e saía
    em `<nome>`, sem `nomeEspecial`.

O QUE ESTES TESTES GUARDAM
    · a ausência declarada («NÃO DECLARADO», «IGNORADO», «DESCONHECIDO»,
      «NÃO CONSTA», «PAI DESCONHECIDO»...) sai com `nomeIgnorado` e a
      filiação ignorada por inteiro (manual do SIRC, 5.1 e 10.4) — nas
      filiações do nascimento, do casamento e do óbito e no falecido;
    · nome de gente sai com `nomeEspecial`: true quando cai numa regra
      especial do manual (4.1), false quando não;
    · só `sirc_remessa._tag_nome_especial` escreve a tag.

Todos os nomes e matrículas daqui são inventados.
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_remessa import (                                  # noqa: E402,F401
    AGORA, _assento, _assento_casamento, _assento_obito, _con, _matricula,
    _registro_obito, casa)

MAE_FICTICIA = "JOANA FICTICIA SOUZA"

# As formas que o livro traz para «não informado» — inclusive as que a régua
# de 30/11/2026 (`rc_assento.e_declarado_ausente`) ainda não pegava.
AUSENCIAS = [
    "NÃO DECLARADO", "Não Declarado", "nao declarado", "NÃO  DECLARADO ",
    "NÃO DECLARADA", "Não Declarado.", "IGNORADO", "Ignorada.", "IGNORADO. —",
    "DESCONHECIDO", "desconhecida", "PAI DESCONHECIDO", "MÃE DESCONHECIDA",
    "NÃO CONSTA", "Não consta no termo", "NÃO INFORMADO", "Não tem",
    "Nome do pai: não declarado",
]
# Gente de verdade (inventada), sem nenhuma regra especial do manual.
COMUNS = ["JOSE CARLOS SOUZA", "Ana Oliveira Lima", "RAIMUNDA FICTICIA",
          "JOÃO BATISTA DA CONCEIÇÃO", "LUCAS INVENTADO ROCHA"]
# Gente de verdade (inventada) que cai numa regra especial do manual, 4.1.
ESPECIAIS = ["MARIA DA SILVA FALECIDA",        # palavra solta, no fim
             "FALECIDAMARIA DA SILVA",         # colada no início
             "IGNACIO DECLARADO EXEMPLO",      # nome de gente, e especial
             "NAO",                            # «não» sozinho não é ausência
             "ROSA MESMA COSTA",               # o feminino conta
             "MARIAAA SOUZA"]                  # letra três vezes


# ------------------------------------------------ o caso da recusa


def _nascimento_com_pai_nao_declarado(con):
    """O caso recusado, com dados inventados: pai «NÃO DECLARADO» (termo de
    paternidade negativo), sem sexo nem mais nada; a mãe completa."""
    aid = _assento(con, nome="LUCAS INVENTADO ROCHA", numero=4242,
                   matricula=_matricula(termo=4242, folha=12, livro=7))
    con.execute(
        """INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm,
               criado_em) VALUES (?,'PAI','NÃO DECLARADO','nao declarado',?)""",
        (aid, AGORA))
    con.execute(
        """INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, sexo,
               nacionalidade, idade_no_fato, criado_em)
           VALUES (?,'MAE',?,?,'F','brasileira','17',?)""",
        (aid, MAE_FICTICIA, MAE_FICTICIA.lower(), AGORA))
    con.commit()
    return aid


def test_o_pai_nao_declarado_sai_como_filiacao_ignorada(casa):
    con = _con(casa)
    aid = _nascimento_com_pai_nao_declarado(con)
    xml = SIRC._filiacoes_nascimento(con, aid)
    pai, mae = re.findall(r"<filiacoesNascimento>.*?</filiacoesNascimento>",
                          xml)
    assert pai == (
        "<filiacoesNascimento>"
        "<codigoOcupacaoSDCIgnorado>true</codigoOcupacaoSDCIgnorado>"
        "<dataNascimentoIgnorada>true</dataNascimentoIgnorada>"
        "<cpfIgnorado>true</cpfIgnorado>"
        "<documentosIgnorado>true</documentosIgnorado>"
        "<idadeIgnorada>true</idadeIgnorada>"
        "<nacionalidadeIgnorada>true</nacionalidadeIgnorada>"
        "<nomeIgnorado>true</nomeIgnorado>"
        "<sexoIgnorado>true</sexoIgnorado>"
        "</filiacoesNascimento>")
    assert "DECLARADO" not in xml.upper()
    # A mãe continua com o nome, e o nome dela não é especial.
    assert (f"<nome>{MAE_FICTICIA}</nome>"
            "<nomeEspecial>false</nomeEspecial>") in mae
    assert "<sexo>FEMININO</sexo>" in mae
    assert SIRC.conferir_marcadores(xml) == []


def test_o_registro_inteiro_do_caso_sai_sem_o_texto_e_confere(casa):
    con = _con(casa)
    aid = _nascimento_com_pai_nao_declarado(con)
    registro = dict(con.execute(
        "SELECT id, id assento_id, especie tipo, numero, nome, data_ato, "
        "data_fato, matricula, hora_fato, dnv FROM rc_assentos WHERE id=?",
        (aid,)).fetchone())
    xml = SIRC._registro(con, registro)
    assert xml.count("<filiacoesNascimento>") == 2
    assert "DECLARADO" not in xml.upper()
    assert SIRC.conferir_marcadores(xml) == []


# ------------------------------------------------ a regra, sozinha


@pytest.mark.parametrize("texto", AUSENCIAS)
def test_as_variacoes_da_ausencia_nao_sao_nome(texto):
    assert SIRC.nome_ausente(texto)


@pytest.mark.parametrize("texto", COMUNS + ESPECIAIS + [
    "", None, "(NÃO CONSTA NO TERMO; RECONHECIDO DEPOIS: FULANO EXEMPLO)"])
def test_a_regra_da_ausencia_nao_engole_nome_de_gente(texto):
    assert not SIRC.nome_ausente(texto)


@pytest.mark.parametrize("nome", COMUNS)
def test_nome_comum_nao_e_especial(nome):
    assert not SIRC.nome_especial(nome)
    assert SIRC._tag_nome_especial(nome) == "<nomeEspecial>false</nomeEspecial>"


@pytest.mark.parametrize("nome", ESPECIAIS + AUSENCIAS)
def test_a_palavra_do_manual_faz_o_nome_especial(nome):
    """As variações da ausência também são especiais pelo manual — se uma
    escapasse de `nome_ausente` e saísse como nome, iria marcada."""
    assert SIRC.nome_especial(nome)


def test_sem_nome_nao_sai_nome_especial():
    assert SIRC._tag_nome_especial("") == ""
    assert SIRC._tag_nome_especial(None) == ""


# ------------------------------------------------ T080: a chave curta inteira
#
# De 09/12 a 15/12/2026 toda chave era procurada dentro da palavra, e PAI, MAE
# e AVO marcavam sobrenome comum. Decisão do titular (T080): chave com menos
# de 6 letras só como palavra inteira (com o plural -S/-ES); a de 6 ou mais
# continua achada também colada, como nos métodos i a iv do manual (4.1).

# Sobrenome/prenome (inventados) com chave curta DENTRO da palavra: false.
CHAVE_CURTA_DENTRO = [
    "ANA PAIXÃO FICTICIA",          # PAI
    "TEREZA SAMPAIO INVENTADA",     # PAI no meio
    "JOSE AVOLINE INVENTADO",       # AVO
    "LUCIA MAEDALA EXEMPLO",        # MAE
    "RITA FICTICIA ROMAEL",         # MAE no meio
    "VIVALDINO FICTICIO ROCHA",     # VIVA, 4 letras
    "MARCOS NUNCARIO EXEMPLO",      # NUNCA, 5 letras
]
# Chave curta como PALAVRA INTEIRA, e o plural: true.
CHAVE_CURTA_INTEIRA = [
    "PAI", "MÃE", "AVÔ", "AVÓ",
    "JOSE PAI FICTICIO", "ANA MÃE FICTICIA", "AVÓ FICTICIA",
    "PAIS FICTICIOS", "MÃES FICTICIAS", "AVÓS FICTICIOS",   # plural -S
    "JUIZES FICTICIOS",                                     # plural -ES
    "ORDENS FICTICIAS",                                     # radical muda
    "Pai-Fictício Rocha",               # hífen separa a palavra
]
# Métodos de pesquisa do manual (4.1, i a v), com a chave de 6+ letras: true.
CHAVE_LONGA_COLADA = [
    "FALECIDAMARIA DA SILVA",           # i. no início
    "MARIAFALECIDA DA SILVA",           # ii. no fim
    "MARIAFALECIDAJOSE DA SILVA",       # iii/iv. no meio
    "MARIA FALECIDA DA SILVA",          # v. como expressão
    "MARIA DA SILVA FALECIDA",          # v.
    "RECEMNASCIDO FICTICIO",            # RECEM (5) não; NASCIDO (7) sim
    "JUDICIALMENTE FICTICIO",           # JUDICIAL, 8
]
APOSTROFO_E_TRES_LETRAS = [
    "JOANA D' FICTICIA",                # apóstrofo seguido de espaço
    "MARIA FICTICIA D'",                # apóstrofo terminando o nome
    "JOSE FICTICIO D'.",
    "JOSEEE FICTICIO",                  # letra três vezes
    "MARIAAA SOUZA",
]


@pytest.mark.parametrize("nome", CHAVE_CURTA_DENTRO)
def test_t080_chave_curta_dentro_do_sobrenome_nao_e_especial(nome):
    assert not SIRC.nome_especial(nome)
    assert SIRC._tag_nome_especial(nome) == "<nomeEspecial>false</nomeEspecial>"


@pytest.mark.parametrize("nome", CHAVE_CURTA_INTEIRA)
def test_t080_chave_curta_inteira_ou_plural_e_especial(nome):
    assert SIRC.nome_especial(nome)


@pytest.mark.parametrize("nome", CHAVE_LONGA_COLADA)
def test_t080_chave_longa_colada_continua_especial(nome):
    assert SIRC.nome_especial(nome)


@pytest.mark.parametrize("nome", APOSTROFO_E_TRES_LETRAS)
def test_t080_apostrofo_e_letra_tres_vezes_continuam(nome):
    assert SIRC.nome_especial(nome)


def test_t080_o_corte_e_de_6_letras_e_toda_chave_curta_tem_plural():
    """O corte é o que a nota T080 diz, e a régua usa a lista do manual
    inteira: toda chave, longa ou curta, vale inteira e no plural."""
    assert SIRC.TAMANHO_MINIMO_DENTRO_DA_PALAVRA == 6
    for chave in SIRC.PALAVRAS_ESPECIAIS_SIRC:
        for forma in (chave, chave + "S", chave + "ES"):
            assert SIRC.nome_especial(f"JOSE {forma} FICTICIO"), forma
        colada = SIRC.nome_especial(f"JOSE X{chave}X FICTICIO")
        assert colada == (len(chave) >= 6), chave


# ------------------------------------------------ a guarda: todo ponto


def test_so_uma_funcao_escreve_nome_especial():
    """Nenhum ponto de emissão decide `true`/`false` por conta própria: a
    tag `nomeEspecial` só aparece como texto de código dentro de
    `_tag_nome_especial` (comentário e docstring não contam)."""
    arvore = ast.parse((RAIZ / "sirc_remessa.py").read_text(encoding="utf-8"))
    donos = set()
    for funcao in ast.walk(arvore):
        if not isinstance(funcao, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for no in ast.walk(funcao):
            if (isinstance(no, ast.Constant) and isinstance(no.value, str)
                    and re.fullmatch(r"<?/?nomeEspecial>?.*", no.value)):
                donos.add(funcao.name)
    assert donos == {"_tag_nome_especial"}
    # E nada fora de função (constante de módulo) escreve a tag.
    fora = [n.value for n in arvore.body
            if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
            and "nomeEspecial" in str(n.value.value)]
    assert fora == []


def _pai_do_nascimento(con, nome):
    aid = _assento(con, nome="LUCAS INVENTADO ROCHA", numero=11)
    con.execute(
        """INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, sexo,
               criado_em) VALUES (?,'PAI',?,?,'M',?)""",
        (aid, nome, nome.lower(), AGORA))
    con.commit()
    xml = SIRC._filiacoes_nascimento(con, aid)
    return re.findall(r"<filiacoesNascimento>.*?</filiacoesNascimento>",
                      xml)[0]


def _pai_do_casamento(con, nome):
    aid = _assento_casamento(con, numero=12)
    con.execute("UPDATE rc_pessoas SET nome=? WHERE assento_id=? AND "
                "papel='PAI_NUBENTE1'", (nome, aid))
    con.commit()
    xml = SIRC._filiacoes_casamento(con, aid, 1)
    # MAE_NUBENTE1 primeiro, PAI_NUBENTE1 depois.
    return re.findall(r"<filiacoesConjuge>.*?</filiacoesConjuge>", xml)[1]


def _pai_do_obito(con, nome):
    aid = _assento_obito(con, numero=13)
    con.execute("UPDATE rc_pessoas SET nome=? WHERE assento_id=? AND "
                "papel='PAI'", (nome, aid))
    con.commit()
    xml = SIRC._filiacoes_obito(con, aid)
    return re.findall(r"<filiacoesObito>.*?</filiacoesObito>", xml)[0]


def _falecido(con, nome):
    """O nível do falecido, sem as filiações (que têm `nome` também)."""
    aid = _assento_obito(con, numero=14)
    con.execute("UPDATE rc_pessoas SET nome=? WHERE assento_id=? AND "
                "papel='FALECIDO'", (nome, aid))
    con.commit()
    xml = SIRC._registro_obito(con, _registro_obito(con, aid))
    return re.sub(r"<filiacoesObito>.*?</filiacoesObito>", "", xml)


PONTOS = {"filiação do nascimento": _pai_do_nascimento,
          "filiação do casamento": _pai_do_casamento,
          "filiação do óbito": _pai_do_obito,
          "falecido": _falecido}


@pytest.mark.parametrize("ponto", PONTOS)
@pytest.mark.parametrize("nome", ["JOSE CARLOS SOUZA",
                                  "LUCAS INVENTADO ROCHA"])
def test_nome_comum_sai_com_nome_especial_false(casa, ponto, nome):
    bloco = PONTOS[ponto](_con(casa), nome)
    assert f"<nome>{nome}</nome><nomeEspecial>false</nomeEspecial>" in bloco
    assert "<nomeIgnorado>" not in bloco


@pytest.mark.parametrize("ponto", PONTOS)
@pytest.mark.parametrize("nome", ["MARIA DA SILVA FALECIDA",
                                  "IGNACIO DECLARADO EXEMPLO"])
def test_nome_especial_sai_com_nome_especial_true(casa, ponto, nome):
    bloco = PONTOS[ponto](_con(casa), nome)
    assert f"<nome>{nome}</nome><nomeEspecial>true</nomeEspecial>" in bloco
    assert "<nomeIgnorado>" not in bloco


@pytest.mark.parametrize("ponto", PONTOS)
@pytest.mark.parametrize("texto", ["NÃO DECLARADO", "Ignorado.",
                                   "PAI DESCONHECIDO", "NÃO CONSTA",
                                   "DESCONHECIDO"])
def test_a_ausencia_sai_ignorada_em_todo_ponto(casa, ponto, texto):
    bloco = PONTOS[ponto](_con(casa), texto)
    assert "<nomeIgnorado>true</nomeIgnorado>" in bloco
    assert "<nome>" not in bloco
    assert "<nomeEspecial>" not in bloco
    assert SIRC.conferir_marcadores(bloco) == []
