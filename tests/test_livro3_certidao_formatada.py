"""A certidão do Livro 3 no feitio da do Livro 2 — RI029 (15/12/2026).

    «arrumar o modelo do livro 3 para ficar formatado e bonitinho, condizente
     com o livro 2» … «faz também a certidão do Livro 3»   — o titular

A certidão do Livro 3 saía com os rótulos do modelo corridos num parágrafo só
(«NATUREZA: … SITUAÇÃO: ATIVO»), sem negrito, sem risca entre o teor e os
atos, sem o selo do registro debaixo do teor, com o CPF em dígitos crus e a
hora da emissão em ISO. Estes testes trancam a forma nova — e que o teor
congelado continua o mesmo, letra por letra.

Dados fictícios: o repositório é público.
"""
from __future__ import annotations

import io
import re
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import atrib_certidao as AC  # noqa: E402

SENHA = "Senha#12345"
SELO_DO_R = "REGTOR000000EXEMPLO00000001"
SELO_DA_AV = "AVESVD000000EXEMPLO00000002"
TEOR_DO_R = ("PRENOTAÇÃO nº 12.345 - PENHOR CEDULAR. Pela cédula de exemplo, "
             "a EMITENTE MARIA DE EXEMPLO constituiu penhor em favor do "
             "credor. O referido é verdade, dou fé.")
TEOR_DA_AV = ("AV-01/905 - CANCELAMENTO DO REGISTRO, à vista do instrumento "
              "de baixa do credor. Dou fé.")

# O teor como o molde `RI_LIVRO3_CERTIDAO` o escreve (a forma de fábrica).
TEOR_DA_CERTIDAO = (
    "CERTIFICO E DOU FÉ, que revendo os livros próprios desta Serventia "
    "Imobiliária, a pedido de parte interessada encontrei no Livro 3 Auxiliar "
    "de Registro Geral de Imóveis, no registro n.905 o seguinte:-\n"
    "\n"
    "NATUREZA: CÉDULA DE CRÉDITO BANCÁRIO\n"
    "SITUAÇÃO: ATIVO\n"
    "\n"
    "TÍTULO: título particular, nº 1\n"
    "PRENOTAÇÃO: 12.345\n"
    "VALOR: R$ 1.000,00\n"
    "\n"
    "PARTES:\n"
    "  MARIA DE EXEMPLO — EMITENTE (CPF nº 000.000.001-91)\n"
    "  BANCO DE EXEMPLO S.A. — CREDOR (CNPJ nº 12.345.678/0001-00)\n"
    "\n"
    "TEOR DO REGISTRO:\n"
    "Primeiro parágrafo do registro.\n"
    "\n"
    "Segundo parágrafo do registro. Dou fé.\n"
    "\n"
    "ATOS POSTERIORES AO REGISTRO:\n"
    "  (nenhum ato posterior informado)")

MARCA = f"<p>{AC.MARCA_SELO_DO_REGISTRO}</p>"


def _visivel(html: str) -> str:
    sem_marca = html.replace(AC.MARCA_SELO_DO_REGISTRO, " ")
    return " ".join(re.sub(r"<[^>]+>", " ", sem_marca)
                    .replace("&nbsp;", " ").split())


def csrf(html: str) -> str:
    return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)


class TrechoNoPapelTests(unittest.TestCase):
    """`html_do_trecho_livro3` — só desenha; as letras são as do teor."""

    def test_as_letras_sao_as_do_teor(self):
        html = AC.html_do_trecho_livro3(TEOR_DA_CERTIDAO)
        self.assertEqual(_visivel(html), " ".join(TEOR_DA_CERTIDAO.split()))

    def test_rotulos_em_negrito_e_um_campo_por_paragrafo(self):
        html = AC.html_do_trecho_livro3(TEOR_DA_CERTIDAO)
        for rotulo in ("NATUREZA:", "SITUAÇÃO:", "TÍTULO:", "PRENOTAÇÃO:",
                       "VALOR:", "PARTES:", "TEOR DO REGISTRO:",
                       "ATOS POSTERIORES AO REGISTRO:"):
            self.assertIn(f"<b>{rotulo}</b>", html, rotulo)
        paragrafos = re.findall(r"<p[^>]*>(.*?)</p>", html)
        self.assertFalse([p for p in paragrafos
                          if "NATUREZA:" in p and "SITUAÇÃO:" in p],
                         "os campos não correm juntos")
        # sem <br>: no justificado o LibreOffice estica a linha da quebra
        self.assertNotIn("<br", html)
        self.assertIn("<b>registro n.905</b>", html)

    def test_risca_antes_do_teor_e_dos_atos(self):
        html = AC.html_do_trecho_livro3(TEOR_DA_CERTIDAO)
        self.assertEqual(html.count('class="separa-ato"'), 2)
        pos_risca = html.index('class="separa-ato"')
        self.assertLess(html.index("<b>PARTES:</b>"), pos_risca)
        self.assertLess(pos_risca, html.index("<b>TEOR DO REGISTRO:</b>"))

    def test_o_selo_do_registro_vai_no_fim_do_teor_inteiro(self):
        html = AC.html_do_trecho_livro3(TEOR_DA_CERTIDAO)
        self.assertEqual(html.count(MARCA), 1)
        self.assertLess(html.index("Segundo parágrafo"), html.index(MARCA))
        self.assertLess(html.index(MARCA),
                        html.index("<b>ATOS POSTERIORES AO REGISTRO:</b>"))

    def test_a_cabeca_do_teor_e_da_averbacao_na_linha_do_texto(self):
        html = AC.html_do_trecho_livro3(TEOR_DA_CERTIDAO)
        self.assertIn("<p><b>TEOR DO REGISTRO:</b> Primeiro parágrafo", html)
        av = AC.html_do_trecho_livro3(
            "AV-1 — 16/12/2026:-\n" + TEOR_DA_AV + "\n")
        self.assertTrue(av.startswith(
            "<p><b>AV-1 — 16/12/2026:-</b> AV-01/905 - CANCELAMENTO"), av)
        self.assertNotIn(MARCA, av)

    def test_a_pagina_do_acervo_continua_corrida(self):
        """O que não é do molde sai como saía: corrido, sem negrito."""
        acervo = ("REGISTRO: Nº 905 (Protc. 1)\nDATA: 10.01.2010\n"
                  "CREDOR:- BANCO DE EXEMPLO\nVALOR :- R$ 1,00")
        html = AC.html_do_trecho_livro3(acervo)
        self.assertEqual(html.count("<p>"), 1)
        self.assertNotIn("<b>", html)

    def test_teor_sem_secao_do_registro_nao_ganha_marca(self):
        self.assertNotIn(AC.MARCA_SELO_DO_REGISTRO,
                         AC.html_do_trecho_livro3("texto antigo qualquer"))


class FechoNoPapelTests(unittest.TestCase):

    FECHO = ('<p>Era o que nela continha.</p>'
             '<p align="center">Cidade Exemplo/MA, 16 de dezembro de 2026.</p>'
             '<p align="center">Fulana de Exemplo</p>'
             '<p align="center">Substituta</p>'
             '<p><font size="8">Certidão n. 1/2026, emitida em x. '
             'Autenticidade: abc123</font></p>')

    def test_selo_antes_de_quem_expede_e_autenticidade_centrada(self):
        html = AC.fecho_no_papel_livro3(self.FECHO, quem_html="Fulana de Exemplo",
                                        hash_certidao="abc123")
        marca = f"<p>{AC.MARCA_SELO_DA_CERTIDAO}</p>"
        self.assertLess(html.index("16 de dezembro"), html.index(marca))
        self.assertLess(html.index(marca), html.index("Fulana de Exemplo"))
        self.assertIn('<p align="center"><font size="8">Certidão n. 1/2026', html)

    def test_sem_nome_gravado_o_selo_fica_no_fim(self):
        html = AC.fecho_no_papel_livro3(self.FECHO, quem_html="",
                                        hash_certidao="abc123")
        self.assertTrue(html.endswith(f"<p>{AC.MARCA_SELO_DA_CERTIDAO}</p>"))

    def test_a_hora_da_emissao_legivel(self):
        self.assertEqual(AC.emissao_no_papel("2026-12-16T09:05:07"),
                         "16/12/2026 às 09:05:07")
        self.assertEqual(AC.emissao_no_papel("outra coisa"), "outra coisa")


class ClarosDaCertidaoNovaTests(unittest.TestCase):

    def test_documento_pontuado_e_prenotacao_com_milhar(self):
        claros = AC.claros_certidao_livro3(
            reg={"numero": 905, "prenotacao": "12345", "natureza": "CEDULA"},
            atos=[], teor="teor de exemplo",
            partes=[{"nome": "MARIA DE EXEMPLO", "papel": "EMITENTE",
                     "documento_numero": "00000000191"},
                    {"nome": "BANCO DE EXEMPLO S.A.", "papel": "CREDOR",
                     "documento_numero": "12345678000100"},
                    {"nome": "SEM DOCUMENTO", "papel": ""}])
        self.assertEqual(claros["prenotacao"], "12.345")
        self.assertEqual(claros["partes"].splitlines(), [
            "  MARIA DE EXEMPLO — EMITENTE (CPF nº 000.000.001-91)",
            "  BANCO DE EXEMPLO S.A. — CREDOR (CNPJ nº 12.345.678/0001-00)",
            "  SEM DOCUMENTO — parte"])


class PapelDaCertidaoTests(unittest.TestCase):
    """A rota inteira: emite (no banco de teste) e imprime o `.odt`."""

    def _casa(self, td):
        from app import create_app
        app = create_app({"TESTING": True, "DATA_DIR": td})
        app.extensions["backup_checked"] = True
        app.extensions["cnib_verificado"] = True
        return app, app.extensions["db"]

    def _registro(self, db):
        with db.transaction() as con:
            con.execute(
                """INSERT INTO ra_registros(numero, livro, natureza, situacao,
                                            prenotacao, teor, criado_em)
                   VALUES (905,'3','CEDULA_CREDITO_BANCARIO','ATIVO','12345',?,?)""",
                (TEOR_DO_R, db.now()))
            rid = con.execute("SELECT id FROM ra_registros WHERE numero=905"
                              ).fetchone()[0]
            con.execute(
                """INSERT INTO ra_partes(registro_id, nome, documento_numero, papel)
                   VALUES (?, 'MARIA DE EXEMPLO', '00000000191', 'EMITENTE')""",
                (rid,))
            con.execute(
                """INSERT INTO ra_atos(registro_id, tipo, numero, data_ato,
                                       teor, selo, criado_em)
                   VALUES (?,'R',1,'2026-12-15',?,?,?)""",
                (rid, TEOR_DO_R, SELO_DO_R, db.now()))
            con.execute(
                """INSERT INTO ra_atos(registro_id, tipo, numero, data_ato,
                                       teor, selo, criado_em)
                   VALUES (?,'AV',1,'2026-12-16',?,?,?)""",
                (rid, TEOR_DA_AV, SELO_DA_AV, db.now()))
            for tipo, selo in (("R", SELO_DO_R), ("AV", SELO_DA_AV)):
                ato = con.execute(
                    "SELECT id FROM ra_atos WHERE registro_id=? AND tipo=?",
                    (rid, tipo)).fetchone()[0]
                con.execute(
                    """INSERT INTO sd_selos(numero, texto, caminho, atribuicao,
                                            tabela, ato_id, obtido_em)
                       VALUES (?,?,'/selo/imovel/registro','IMOVEL','ra_atos',?,?)""",
                    (selo, f"SELO DIGITAL DO TJMA {selo} Ato: 16.9", ato,
                     db.now()))
        return rid

    def test_o_papel_no_feitio_do_livro_2_e_o_teor_intacto(self):
        with TemporaryDirectory() as td:
            app, db = self._casa(td)
            rid = self._registro(db)
            with db.transaction() as con:
                r = AC.emitir(con, "LIVRO3", rid, hoje="2026-12-16",
                              agora="2026-12-16T09:05:07",
                              usuario_nome="Fulana de Exemplo",
                              usuario_funcao="Substituta")
            db.create_user("admin", "Administrador", SENHA, "ADMIN")
            cliente = app.test_client()
            entrada = cliente.get("/login").get_data(as_text=True)
            cliente.post("/login", data={"username": "admin", "password": SENHA,
                                         "csrf_token": csrf(entrada)},
                         follow_redirects=True)
            with db.connect() as con:
                antes = tuple(con.execute(
                    "SELECT hash_certidao, teor FROM at_certidoes WHERE id=?",
                    (r["certidao_id"],)).fetchone())
            papel = cliente.get(
                f"/atribuicoes/certidoes/{r['certidao_id']}/odt?formato=odt")
            self.assertEqual(papel.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(papel.data)) as pacote:
                xml = pacote.read("content.xml").decode("utf-8")
            with db.connect() as con:
                depois = tuple(con.execute(
                    "SELECT hash_certidao, teor FROM at_certidoes WHERE id=?",
                    (r["certidao_id"],)).fetchone())

        # A CERTIDÃO NOVA JÁ SAI COM O DOCUMENTO PONTUADO E O MILHAR
        teor = antes[1]
        self.assertIn("MARIA DE EXEMPLO — EMITENTE (CPF nº 000.000.001-91)", teor)
        self.assertIn("PRENOTAÇÃO: 12.345", teor)
        # E A IMPRESSÃO NÃO MUDA O QUE FOI CONGELADO
        self.assertEqual(antes, depois)

        self.assertIn('<text:span text:style-name="T-negrito">NATUREZA:</text:span>',
                      xml)
        paragrafos = re.findall(r"<text:p\b[^>]*>(.*?)</text:p>", xml, re.S)
        self.assertFalse([p for p in paragrafos
                          if "NATUREZA:" in p and "SITUAÇÃO:" in p])
        self.assertGreaterEqual(xml.count("P-separa-ato"), 2)
        self.assertNotIn("@@", xml)
        # A ORDEM DO LIVRO 2: o teor, o selo dele, os atos, o selo de cada um,
        # o fecho, quem expediu, e a autenticidade centrada por último.
        ordem = [xml.index("PENHOR CEDULAR"), xml.index(SELO_DO_R),
                 xml.index("ATOS POSTERIORES AO REGISTRO:"),
                 xml.index("CANCELAMENTO DO REGISTRO"), xml.index(SELO_DA_AV),
                 xml.index("Era o que nela continha."),
                 xml.index("Fulana de Exemplo"), xml.index("Autenticidade")]
        self.assertEqual(ordem, sorted(ordem))
        self.assertIn("emitida em 16/12/2026 às 09:05:07", xml)
        self.assertNotIn("2026-12-16T09:05:07", xml)
        autenticidade = next(p for p in re.findall(
            r'<text:p text:style-name="([^"]+)">((?:(?!</text:p>).)*Autenticidade)',
            xml, re.S))
        self.assertEqual(autenticidade[0], "P-centro")


if __name__ == "__main__":
    unittest.main()
