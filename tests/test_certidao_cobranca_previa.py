# -*- coding: utf-8 -*-
"""A cobrança da certidão conferida ANTES de numerar (T093, 31/12/2026).

O QUE ESTES TESTES GUARDAM, em cada livro:
    - falta pagar a certidão, a busca ou a folha: não numera, não grava, e a
      tela diz o código, a descrição e a quantidade do que falta;
    - passam a isenta com motivo, a 1ª via com o selo do registro, o pedido que
      a rotina da ONR está emitindo e o que o selo de hoje já aceitaria;
    - a mesma unidade não paga duas coisas;
    - folhas corrigidas com justificativa; liberação prévia do oficial, uma vez
      só, sem duas emissões gastarem a mesma;
    - sem certeza (e com erro na própria conferência): passa, avisa, registra;
    - cada livro tem a sua chave, e a trava geral do selo desligada desliga tudo.

O aparelho é o `selador_falso` (servidor local), e o protocolo pago é o que cada
teste monta: a cobertura do selo roda de verdade depois da conferência.
"""
from __future__ import annotations

import html as HTML
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
for _p in (RAIZ, RAIZ / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import ato_selado as AS                                         # noqa: E402
import certidao_cobranca_previa as CCP                          # noqa: E402
import certidao_folhas as CF                                    # noqa: E402
from bd_nativo import banco                                     # noqa: E402
from conftest import cg_login                                   # noqa: E402
from protocolo_de_teste import _protocolo_pago                  # noqa: E402
from selador_de_bancada import ligar_o_selador                  # noqa: E402

SENHA = "Senha#12345"
AGORA = "2026-12-30T10:00:00"
OFICIAL, ESCREVENTE, TECNICO = "OFICIAL DE EXEMPLO", "ANA DE EXEMPLO", "TI DE EXEMPLO"
POR_QUE = "Conferido no balcão com o oficial da serventia"

#: livro da chave -> (tabela, item da certidão, item da busca)
LIVROS = {
    "RI": ("ri_certidoes", "16.24.4", "16.25.3"),
    "LIVRO3": ("at_certidoes", "16.24.4", "16.25.3"),
    "NOTAS": ("nt_certidoes", "13.12.1", "13.13.3"),
    "PROTESTO": ("pt_certidoes", "17.5.1", "17.6.2"),
    "RCPN": ("rc_certidoes", "14.5.1", "14.6.3"),
    "RCPJ_RTD": ("at_certidoes", "15.10.1", "15.11.3"),
}
TODOS = sorted(LIVROS)
#: Os que cobram folha acrescida contada pelo sistema.
COM_FOLHAS = {"RI": "16.24.4.1", "LIVRO3": "16.24.4.1", "NOTAS": "13.12.3"}


class Casa:
    def __init__(self, cg_casa, aparelho):
        self.db, self.app, self.aparelho = cg_casa["db"], cg_casa["app"], aparelho
        self.folhas, self.estimada = 1, False
        self.clientes: dict[str, object] = {}
        self.fichas: dict[str, int] = {}

    def c(self, quem="ana"):
        if quem not in self.clientes:
            self.clientes[quem] = self.app.test_client()
            cg_login(self.clientes[quem], quem, SENHA)
        return self.clientes[quem]

    def ler(self, sql, args=()):
        with self.db.connect() as con:
            return banco(con).ler(sql, args)

    def escrever(self, sql, args=()):
        with self.db.transaction() as con:
            return banco(con).escrever(sql, args)

    def pagar(self, *codigos, quantidade=1, quitado=1, gratuito=0) -> int:
        """Um protocolo do balcão com uma linha por código. Devolve o id."""
        with self.db.transaction() as con:
            p = _protocolo_pago(con, codigos=codigos, quantidade=quantidade,
                                atribuicao=None)
            if not quitado or gratuito:
                banco(con).escrever(
                    "UPDATE cx_protocolo_atos SET quitado=%s, gratuito=%s "
                    "WHERE protocolo_id=%s",
                    (quitado, gratuito, p["protocolo_id"]))
        return int(p["protocolo_id"])

    def linhas(self, livro):
        return self.ler(f"SELECT * FROM {LIVROS[livro][0]} ORDER BY id")

    def usos(self, pid):
        import caixa_protocolo as CXP
        return {r["codigo_ato"]: int(r["quantidade"]) - CXP.saldo_do_item(r)
                for r in self.ler(
            "SELECT * FROM cx_protocolo_atos WHERE protocolo_id=%s", (pid,))}

    def auditada(self, acao):
        return self.ler("SELECT * FROM audit_logs WHERE action=%s ORDER BY id", (acao,))


@pytest.fixture()
def casa(cg_casa, monkeypatch):
    db = cg_casa["db"]
    db.set_settings({"modulo_protesto_alcance": "TODOS"})
    db.create_user("oficial", OFICIAL, SENHA, "ADMIN")
    db.create_user("ana", ESCREVENTE, SENHA, "USER")
    db.create_user("bia", "BIA DE EXEMPLO", SENHA, "USER")
    db.create_user("tecnico", TECNICO, SENHA, "TI")
    with ligar_o_selador(cg_casa, protocolo_pago=False) as aparelho:
        k = Casa(cg_casa, aparelho)

        def decidir(*, rastro=None, folhas_informadas=None, **_):
            if rastro is not None:
                rastro["estimada"] = k.estimada
            return max(k.folhas, int(folhas_informadas or 1))
        monkeypatch.setattr(CF, "decidir_folhas_antes_de_emitir", decidir)
        yield k


# ------------------------------------------------------- uma ficha por livro

def _ficha(k: Casa, livro: str) -> int:
    if livro in k.fichas:
        return k.fichas[livro]
    if livro == "RI":
        r = k.escrever(
            """INSERT INTO ri_matriculas (numero, livro, livro_norm, situacao, tipo_ficha,
                   origem, criado_em, data_abertura, cidade, uf, teor, teor_formato)
               VALUES ('4099','2','2','ATIVA','ESTRUTURADA','MANUAL',%s,'2016-01-10',
                       'Cidade Exemplo','MA','<p>IMÓVEL: lote de exemplo.</p>','html')
               RETURNING id""", (AGORA,))
    elif livro == "LIVRO3":
        r = k.escrever(
            """INSERT INTO ra_registros (numero, livro, natureza, situacao, teor, criado_em)
               VALUES (1243,'3','CEDULA','ATIVO','Cédula de exemplo.',%s) RETURNING id""",
            (AGORA,))
    elif livro == "NOTAS":
        r = k.escrever(
            """INSERT INTO nt_atos (tipo, livro, folha, data, situacao, teor, natureza,
                   criado_em)
               VALUES ('ESCRITURA','12','30','2015-03-10','LAVRADO',
                       '<p>Escritura de exemplo.</p>','COMPRA E VENDA',%s) RETURNING id""",
            (AGORA,))
        k.escrever("""INSERT INTO nt_ato_partes (ato_id, nome, documento, qualificacao,
                          testemunha, criado_em)
                      VALUES (%s,'FULANO DE EXEMPLO','00000000191','OUTORGANTE',0,%s)""",
                   (r[0]["id"], AGORA))
    elif livro == "RCPN":
        r = k.escrever(
            """INSERT INTO rc_assentos (serie, especie, numero, matricula, nome, data_ato, data_fato,
                   dados_json, situacao, origem, criado_em)
               VALUES ('RC_A','NASCIMENTO',19552,
                       '000000015519971000111270010385 01','CRIANÇA DE EXEMPLO','2020-01-20',
                       '2020-01-15','{"strSexo": "Masculino"}','ATIVO','EOFICIO',%s)
               RETURNING id""", (AGORA,))
        k.escrever("""INSERT INTO rc_atos (assento_id, tipo, folha, numero_ordem, rotulo,
                          data_ato, origem, criado_em)
                      VALUES (%s,'REGISTRO',127,19552,'127','2020-01-20','EOFICIO',%s)""",
                   (r[0]["id"], AGORA))
        k.escrever("""INSERT INTO rc_pessoas (assento_id, papel, nome, ordem, origem,
                          criado_em) VALUES (%s,'MAE','MÃE DE EXEMPLO',1,'EOFICIO',%s)""",
                   (r[0]["id"], AGORA))
        import papel_seguranca as PP
        with k.db.transaction() as con:
            PP.receber_remessa(con, fornecedor="ARPENBRASIL", serie="HA",
                               codigo_de="900001", codigo_ate="900020", agora=AGORA,
                               nota_fiscal="NF 1", usuario="ANA")
    elif livro == "RCPJ_RTD":
        r = k.escrever(
            """INSERT INTO rg_registros (atribuicao, serie, numero, requerente_nome,
                   situacao, origem, criado_em, teor)
               VALUES (4,'TD_B',1508,'EMPRESA DE EXEMPLO','ATIVO','MANUAL',%s,
                       'Teor do registro de exemplo.') RETURNING id""", (AGORA,))
        k.escrever("""INSERT INTO rg_atos (registro_id, tipo, data_ato, teor, folha, origem,
                          criado_em)
                      VALUES (%s,'REGISTRO','2026-09-17','Teor do registro de exemplo.',
                              '10','MANUAL',%s)""", (r[0]["id"], AGORA))
    else:
        r = [{"id": 0}]
    k.fichas[livro] = int(r[0]["id"])
    return k.fichas[livro]


def _avisos(resposta) -> str:
    texto = " | ".join(re.findall(r'class="flash[^"]*"[^>]*>(.*?)</',
                                  resposta.get_data(as_text=True), re.S))
    return HTML.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", texto))).strip()


def _emitir(k: Casa, livro: str, pid=None, *, busca=None, quem="ana", **mais) -> str:
    """Emite pela tela do livro e devolve os avisos."""
    ficha = _ficha(k, livro)
    tela, rota, dados = {
        "RI": (f"/registro-imoveis/{ficha}", f"/registro-imoveis/{ficha}/certidao",
               {"tipo": "INTEIRO_TEOR"}),
        "LIVRO3": (f"/livro3/{ficha}", f"/atribuicoes/certidoes/LIVRO3/{ficha}", {}),
        "NOTAS": (f"/notas/certidoes?ato_id={ficha}", "/notas/certidoes/emitir",
                  {"ato_id": str(ficha)}),
        "PROTESTO": ("/protesto/certidoes?nome=FULANO&documento=000.000.001-91&anos=5",
                     "/protesto/certidoes/emitir",
                     {"nome": "FULANO DE EXEMPLO", "documento": "000.000.001-91",
                      "anos": "5"}),
        "RCPN": (f"/rcpn/{ficha}", f"/rcpn/{ficha}/certidao",
                 {"folha_seguranca": f"9000{len(k.linhas('RCPN')) + 1:02d}"}),
        "RCPJ_RTD": (f"/rcpj-rtd/{ficha}", f"/atribuicoes/certidoes/RCPJ_RTD/{ficha}", {}),
    }[livro]
    dados = {"requerente": "REQUERENTE DE EXEMPLO",
             "requerente_documento": "000.000.002-72", **dados}
    if pid is not None:
        # como as telas mandam: o do quadro (e o do RI) vira o «em atendimento»
        dados |= ({"protocolo_selo": str(pid)} if livro == "RI" else
                  {"protocolo_id": str(pid), "protocolo_do_quadro": "1"})
    if busca is not None:
        dados |= {"busca_formulario": "1", "busca_item": busca}
    c = k.c(quem)
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                       c.get(tela).get_data(as_text=True))
    assert achado, (tela, c.get(tela).status, c.get(tela).headers.get("Location"))
    r = c.post(rota, data=dados | {"csrf_token": achado.group(1)} | mais,
               follow_redirects=True)
    assert r.status_code == 200
    return _avisos(r)


def _barrou(k: Casa, livro: str, avisos: str, *codigos: str) -> None:
    assert "nenhum número foi usado" in avisos, avisos
    for codigo in codigos:
        assert f"{codigo} " in avisos, avisos
    assert k.linhas(livro) == []
    assert not k.ler("SELECT id FROM sd_selos WHERE tabela=%s", (LIVROS[livro][0],))
    assert k.auditada("CERTIDAO_BARRADA_SEM_COBRANCA")


def _saiu(k: Casa, livro: str, avisos: str, numero: int = 1) -> dict:
    linhas = k.linhas(livro)
    assert linhas, avisos
    assert int(linhas[-1]["numero"]) == numero, avisos
    assert not _cancelada(linhas[-1]), avisos
    return linhas[-1]


def _cancelada(linha) -> bool:
    return bool(linha.get("cancelada") or linha.get("cancelada_em"))


def _quantos_selos(k: Casa, livro: str) -> int:
    return len(k.ler("SELECT id FROM sd_selos WHERE tabela=%s", (LIVROS[livro][0],)))


# ------------------------------------------ 1. falta pagar: não numera

@pytest.mark.parametrize("livro", TODOS)
def test_sem_a_certidao_paga_nao_numera_e_paga_sai_com_o_numero_1(casa, livro):
    _t, base, _b = LIVROS[livro]
    _barrou(casa, livro, _emitir(casa, livro), base)
    aberto = casa.pagar(base, quitado=0)
    avisos = _emitir(casa, livro, aberto)
    _barrou(casa, livro, avisos, base)
    # o número não se gastou nas duas recusas
    _saiu(casa, livro, _emitir(casa, livro, casa.pagar(base)))
    assert _quantos_selos(casa, livro) == 1


@pytest.mark.parametrize("livro", TODOS)
def test_a_busca_sem_pagar_barra_e_paga_sela_as_duas(casa, livro):
    _t, base, busca = LIVROS[livro]
    pid = casa.pagar(base)
    avisos = _emitir(casa, livro, pid, busca=busca)
    _barrou(casa, livro, avisos, busca)
    assert "1 unidade" in avisos and "busca" in avisos
    assert casa.usos(pid) == {base: 0}, "a conferência só lê"
    _saiu(casa, livro, _emitir(casa, livro, casa.pagar(base, busca), busca=busca))
    assert _quantos_selos(casa, livro) == 2


@pytest.mark.parametrize("livro", sorted(COM_FOLHAS))
def test_a_folha_acrescida_sem_pagar_barra(casa, livro):
    base, folha = LIVROS[livro][1], COM_FOLHAS[livro]
    casa.folhas = 4
    avisos = _emitir(casa, livro, casa.pagar(base))
    _barrou(casa, livro, avisos, folha)
    assert "3 unidades" in avisos
    pid = casa.pagar(base, folha, quantidade=3)
    _saiu(casa, livro, _emitir(casa, livro, pid))
    usos = casa.usos(pid)
    assert usos[base] == 1
    # nas Notas o selo das folhas gasta uma unidade só, qualquer que seja o
    # número delas: é o que `_marcar_itens_do_protocolo_como_usados` já fazia
    assert usos[folha] == (1 if livro == "NOTAS" else 3)


@pytest.mark.parametrize("livro", sorted(COM_FOLHAS))
def test_folha_paga_em_parte_barra_e_diz_so_o_que_falta(casa, livro):
    base, folha = LIVROS[livro][1], COM_FOLHAS[livro]
    casa.folhas = 5
    avisos = _emitir(casa, livro, casa.pagar(base, folha, quantidade=1))
    _barrou(casa, livro, avisos, folha)
    assert "3 unidades" in avisos


def test_a_recusa_diz_a_descricao_do_item(casa):
    casa.escrever("""INSERT INTO cx_servicos (codigo, codigo_tj, descricao, ativo)
                     VALUES (990001, '16.25.3', 'Busca de exemplo até dez anos', 1)
                     ON CONFLICT (codigo) DO NOTHING""")
    casa.escrever("UPDATE cx_servicos SET descricao='Busca de exemplo até dez anos' "
                  "WHERE codigo_tj='16.25.3'")
    avisos = _emitir(casa, "RI", casa.pagar("16.24.4"), busca="16.25.3")
    assert "16.25.3 — Busca de exemplo até dez anos" in avisos


def test_a_de_onus_pede_as_duas_unidades(casa):
    avisos = _emitir(casa, "RI", casa.pagar("16.24.4"), tipo="ONUS")
    _barrou(casa, "RI", avisos, "16.24.4")
    assert "ações" in avisos
    pid = casa.pagar("16.24.4", quantidade=2)
    _saiu(casa, "RI", _emitir(casa, "RI", pid, tipo="ONUS"))
    assert _quantos_selos(casa, "RI") == 2
    assert casa.usos(pid) == {"16.24.4": 2}


@pytest.mark.parametrize("livro", TODOS)
def test_item_gratuito_e_unidade_ja_usada_nao_pagam(casa, livro):
    base = LIVROS[livro][1]
    _barrou(casa, livro, _emitir(casa, livro, casa.pagar(base, gratuito=1)), base)
    pid = casa.pagar(base)
    _saiu(casa, livro, _emitir(casa, livro, pid))
    antes = len(casa.linhas(livro))
    avisos = _emitir(casa, livro, pid)
    assert "nenhum número foi usado" in avisos, avisos
    assert len(casa.linhas(livro)) == antes


def _negativa_do_ri(k: Casa, pid=None, busca=None, **mais) -> str:
    c = k.c()
    tela = c.get("/registro-imoveis/indicador-pessoal").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', tela).group(1)
    dados = {"csrf_token": token, "modo": "PESSOA", "busca": "NINGUEM DE EXEMPLO",
             "requerente": "REQUERENTE DE EXEMPLO",
             "requerente_documento": "000.000.002-72"}
    if pid is not None:
        dados["protocolo_selo"] = str(pid)
    if busca:
        dados |= {"busca_formulario": "1", "busca_item": busca}
    return _avisos(c.post("/registro-imoveis/certidao-negativa", data=dados | mais,
                          follow_redirects=True))


def test_a_negativa_do_indicador_segue_a_mesma_regra(casa):
    _barrou(casa, "RI", _negativa_do_ri(casa), "16.24.1")
    _barrou(casa, "RI", _negativa_do_ri(casa, casa.pagar("16.24.1"), "16.25.3"),
            "16.25.3")
    avisos = _negativa_do_ri(casa, casa.pagar("16.24.1", "16.25.3"), "16.25.3")
    _saiu(casa, "RI", avisos)
    assert _quantos_selos(casa, "RI") == 2


# ------------------------------------------ as coberturas que o selo aceita

@pytest.mark.parametrize("livro", TODOS)
def test_o_protocolo_em_atendimento_tambem_paga(casa, livro):
    """Sem protocolo no formulário, o selo olha o que o escrevente atende — menos
    no Protesto e no RTD/PJ, que só selam pelos itens do formulário: lá barra."""
    import caixa_protocolo as CXP
    pid = casa.pagar(LIVROS[livro][1])
    with casa.db.transaction() as con:
        CXP.atender(con, usuario=ESCREVENTE, protocolo=pid, agora=AGORA)
    avisos = _emitir(casa, livro)
    if livro in ("PROTESTO", "RCPJ_RTD"):
        assert casa.linhas(livro) == [] and "nenhum número foi usado" in avisos, avisos
    else:
        _saiu(casa, livro, avisos)


def test_o_deposito_paga_um_item_e_nao_paga_dois(casa):
    """A carteira tira do saldo do depósito o que o primeiro item levou."""
    pid = casa.pagar("16.24.4", "16.25.3", quitado=0)
    casa.escrever("UPDATE cx_protocolo_atos SET valor_total='10,00' "
                  "WHERE protocolo_id=%s", (pid,))
    casa.escrever(
        """INSERT INTO cx_depositos (protocolo_id, data, depositante, valor, saldo, criado_em)
           VALUES (%s,'2026-12-30','CLIENTE DE EXEMPLO','10,00','10,00',%s)""",
        (pid, AGORA))
    exigidos = CCP.exigidos_do_ri("INTEIRO_TEOR", 1, busca="16.25.3")
    with casa.db.connect() as con:
        faltas, _d = CCP.avaliar(exigidos, CCP.Carteira(con, [pid], tabela="ri_certidoes"))
        assert [f["codigo"] for f in faltas] == ["16.25.3"]
        so_uma, _d = CCP.avaliar(exigidos[:1],
                                 CCP.Carteira(con, [pid], tabela="ri_certidoes"))
        assert so_uma == []


def test_a_mesma_unidade_nao_paga_duas_exigencias(casa):
    pid = casa.pagar("16.24.4")
    dois = [CCP.Exigido("16.24.4"), CCP.Exigido("16.24.4", papel="acoes")]
    with casa.db.connect() as con:
        # o mesmo protocolo no formulário e em atendimento conta uma vez
        faltas, _d = CCP.avaliar(dois, CCP.Carteira(con, [pid, pid],
                                                    tabela="ri_certidoes"))
    assert [(f["papel"], f["faltam"]) for f in faltas] == [("acoes", 1)]


# ------------------------------------------ 2 e 3. 1ª via e isenta

@pytest.mark.parametrize("livro", TODOS)
def test_a_isenta_com_motivo_passa(casa, livro):
    marca = ({"isento": "1", "motivo_isencao": "Justiça gratuita de exemplo"}
             if livro != "PROTESTO" else {})
    if livro == "PROTESTO":
        with casa.db.connect() as con:
            previa = CCP.conferir(con, livro=livro, alvo="x", usuario=ESCREVENTE,
                                  exigidos=CCP.exigidos_do_protesto(), isento=True)
        assert previa.situacao == CCP.PASSA
        return
    avisos = _emitir(casa, livro, **marca)
    assert "nenhum número foi usado" not in avisos, avisos
    assert casa.linhas(livro), avisos
    assert not casa.auditada("CERTIDAO_BARRADA_SEM_COBRANCA")


@pytest.mark.parametrize("livro", ["LIVRO3", "NOTAS", "RCPN", "RCPJ_RTD"])
def test_a_isenta_sem_motivo_nao_numera(casa, livro):
    avisos = _emitir(casa, livro, isento="1")
    assert "motivo" in avisos.lower(), avisos
    assert casa.linhas(livro) == []


def test_a_primeira_via_do_registro_civil_passa(casa):
    """O selo da 1ª via é o do registro: não há item a pagar."""
    aid = _ficha(casa, "RCPN")
    casa.escrever("UPDATE rc_atos SET selo='REGNAS000000TESTE0000001' WHERE assento_id=%s",
                  (aid,))
    avisos = _emitir(casa, "RCPN", via="1")
    assert "nenhum número foi usado" not in avisos, avisos
    _saiu(casa, "RCPN", avisos)


# ------------------------------------------ 4 e 5. a central

def _pedido_onr(k: Casa, etapa: str) -> str:
    marca = AS.PREFIXO_DA_FINALIDADE_ONR + " S1"
    k.escrever("DELETE FROM onr_cert_auto")
    k.escrever(
        """INSERT INTO onr_cert_auto (pedido_id, etapa, finalidade_marca, criado_em,
               atualizado_em) VALUES (1, %s, %s, %s, %s)""", (etapa, marca, AGORA, AGORA))
    return marca


def test_a_rotina_da_onr_nao_para_e_o_pedido_a_mao_segue_o_balcao(casa):
    exigidos = CCP.exigidos_do_ri("INTEIRO_TEOR", 1)
    for etapa, situacao in (("EMITINDO", CCP.PASSA), ("REVISAR", CCP.BARRA)):
        marca = _pedido_onr(casa, etapa)
        with casa.db.connect() as con:
            previa = CCP.conferir(con, livro="RI", alvo="x", usuario=ESCREVENTE,
                                  exigidos=exigidos, finalidade=marca)
        assert previa.situacao == situacao, etapa


def test_a_emissao_da_rotina_da_onr_passa_pela_rota(casa):
    """A rotina emite pela mesma rota da ficha: com o pedido em EMITINDO não há
    recusa, ainda que o caixa não tenha nada; o selo segue a regra da central."""
    avisos = _emitir(casa, "RI", finalidade=_pedido_onr(casa, "EMITINDO"))
    assert "nenhum número foi usado" not in avisos, avisos
    _saiu(casa, "RI", avisos)
    assert not casa.ler("SELECT id FROM cx_certidao_barradas")


def test_a_digital_da_onr_nao_pede_folha():
    papel = CCP.exigidos_do_ri("INTEIRO_TEOR", 7)
    digital = CCP.exigidos_do_ri("INTEIRO_TEOR", 7, digital=True)
    assert [(e.codigo, e.quantidade) for e in papel] == [("16.24.4", 1),
                                                         ("16.24.4.1", 6)]
    assert [(e.codigo, e.quantidade) for e in digital] == [("16.24.4", 1)]


def test_quem_nao_sela_nao_e_barrado(casa):
    """O robô e o TI emitem sem pedir selo; a certidão fica pendente, como hoje."""
    with casa.db.connect() as con:
        previa = CCP.conferir(con, livro="RI", alvo="x", usuario="ROBO",
                              exigidos=CCP.exigidos_do_ri("INTEIRO_TEOR", 1), sela=False)
    assert previa.situacao == CCP.PASSA


# ------------------------------------------ 6. a contagem de folhas errada

@pytest.mark.parametrize("livro", sorted(COM_FOLHAS))
def test_folhas_corrigidas_com_justificativa_valem_e_vao_a_auditoria(casa, livro):
    base = LIVROS[livro][1]
    casa.folhas = 9
    pid = casa.pagar(base)
    avisos = _emitir(casa, livro, pid, folhas_corrigidas="1")
    assert casa.linhas(livro) == [], "sem justificativa não corrige"
    avisos = _emitir(casa, livro, pid, folhas_corrigidas="zero",
                     folhas_justificativa=POR_QUE)
    assert "inteiro" in avisos and casa.linhas(livro) == []
    avisos = _emitir(casa, livro, pid, folhas_corrigidas="1",
                     folhas_justificativa=POR_QUE)
    linha = _saiu(casa, livro, avisos)
    assert _quantos_selos(casa, livro) == 1
    guardado = casa.ler("SELECT * FROM cx_certidao_folhas")
    assert [(g["tabela"], g["ato_id"], g["contadas"], g["corrigidas"])
            for g in guardado] == [(LIVROS[livro][0], linha["id"], 9, 1)]
    detalhe = casa.auditada("CERTIDAO_FOLHAS_CORRIGIDAS")[0]["details"]
    assert POR_QUE in detalhe


def test_o_selar_de_novo_usa_as_folhas_corrigidas(casa, monkeypatch):
    """A certidão que ficou esperando o selo não volta a cobrar a contagem errada."""
    casa.folhas = 9
    with monkeypatch.context() as m:
        m.setattr(CCP, "avaliar", lambda *a: ([], []))      # ficou sem cobertura
        _emitir(casa, "RI", folhas_corrigidas="1", folhas_justificativa=POR_QUE)
    linha = casa.linhas("RI")[-1]
    assert _quantos_selos(casa, "RI") == 0 and not linha["cancelada"]
    c = casa.c()
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"',
                      c.get(f"/registro-imoveis/{_ficha(casa, 'RI')}").get_data(
                          as_text=True)).group(1)
    pid = casa.pagar("16.24.4")
    c.post(f"/registro-imoveis/certidoes/{linha['id']}/selar",
           data={"csrf_token": token, "protocolo_selo": str(pid)})
    selos = casa.ler("SELECT referencia FROM sd_selos WHERE tabela='ri_certidoes'")
    assert [x["referencia"] for x in selos] == [f"ri_certidoes:{linha['id']}"]


# ------------------------------------------ 7. a liberação prévia

def _liberar(k: Casa, quem="oficial", justificativa=POR_QUE) -> str:
    barrada = k.ler("SELECT id FROM cx_certidao_barradas ORDER BY id DESC LIMIT 1")
    c = k.c(quem)
    tela = c.get("/selo/conferencia").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', tela)
    if not token:
        return "sem acesso"
    r = c.post("/selo/conferencia",
               data={"csrf_token": token.group(1), "acao": "liberar_certidao",
                     "barrada_id": str(barrada[0]["id"]),
                     "justificativa": justificativa}, follow_redirects=True)
    return _avisos(r)


@pytest.mark.parametrize("livro", TODOS)
def test_a_liberacao_do_oficial_vale_uma_vez(casa, livro):
    _barrou(casa, livro, _emitir(casa, livro), LIVROS[livro][1])
    _liberar(casa, justificativa="curta")
    assert not casa.ler("SELECT id FROM cx_certidao_barradas WHERE liberada_em IS NOT NULL")
    _liberar(casa)
    avisos = _emitir(casa, livro)
    linha = _saiu(casa, livro, avisos)
    assert "liberação do oficial" in avisos
    assert _quantos_selos(casa, livro) == 1
    # o selo saiu pela liberação, com o nome de quem liberou
    dada = casa.ler("SELECT * FROM cx_selo_liberacoes")
    assert [(d["tabela"], d["ato_id"], d["liberado_por"]) for d in dada] == [
        (LIVROS[livro][0], linha["id"], OFICIAL)]
    assert casa.auditada("CERTIDAO_LIBERADA_ANTES_DE_NUMERAR")
    assert casa.auditada("CERTIDAO_LIBERACAO_PREVIA_USADA")
    # a segunda não pega carona
    avisos = _emitir(casa, livro)
    assert "nenhum número foi usado" in avisos, avisos
    assert len(casa.linhas(livro)) == 1


def test_a_liberacao_cobre_os_dois_selos_da_de_onus(casa):
    _barrou(casa, "RI", _emitir(casa, "RI", tipo="ONUS"), "16.24.4")
    _liberar(casa)
    _saiu(casa, "RI", _emitir(casa, "RI", tipo="ONUS"))
    assert _quantos_selos(casa, "RI") == 2


def test_so_quem_libera_selo_libera_a_certidao(casa):
    _emitir(casa, "RI")
    bid = casa.ler("SELECT id FROM cx_certidao_barradas")[0]["id"]
    for papel in ("USER", "MANAGER", "AUDITOR", "TI", "", None):
        with pytest.raises(AS.AtoError), casa.db.transaction() as con:
            CCP.liberar_antes_de_numerar(con, bid, justificativa=POR_QUE, papel=papel,
                                         usuario="X", usuario_id=1, agora=AGORA)
    assert not casa.ler("SELECT id FROM cx_certidao_barradas WHERE liberada_em IS NOT NULL")


def test_a_liberacao_e_do_pedido_do_escrevente_e_do_que_faltava(casa):
    _barrou(casa, "RI", _emitir(casa, "RI"), "16.24.4")
    _liberar(casa)
    # outro escrevente, e a mesma certidão que passou a dever a busca
    assert "nenhum número" in _emitir(casa, "RI", quem="bia")
    assert "nenhum número" in _emitir(casa, "RI", busca="16.25.3")
    assert casa.linhas("RI") == []
    _saiu(casa, "RI", _emitir(casa, "RI"))


def test_duas_emissoes_nao_gastam_a_mesma_liberacao(casa):
    """A corrida: as duas leram a liberação aberta; a segunda volta atrás."""
    _emitir(casa, "RI")
    _liberar(casa)
    exigidos = CCP.exigidos_do_ri("INTEIRO_TEOR", 1)
    alvo = casa.ler("SELECT alvo FROM cx_certidao_barradas")[0]["alvo"]
    previas = []
    for _ in range(2):
        with casa.db.connect() as con:
            previas.append(CCP.conferir(con, livro="RI", alvo=alvo, usuario=ESCREVENTE,
                                        exigidos=exigidos))
    assert [p.situacao for p in previas] == [CCP.LIBERADA] * 2
    with casa.db.transaction() as con:
        CCP.confirmar(con, previas[0], tabela="ri_certidoes", ato_id=1, agora=AGORA)
    with pytest.raises(CCP.CobrancaFaltando), casa.db.transaction() as con:
        CCP.confirmar(con, previas[1], tabela="ri_certidoes", ato_id=2, agora=AGORA)
    assert len(casa.ler("SELECT * FROM cx_selo_liberacoes")) == 1


@pytest.mark.parametrize("livro", TODOS)
def test_o_aparelho_que_recusa_devolve_a_liberacao(casa, livro):
    _emitir(casa, livro)
    _liberar(casa)
    casa.aparelho.recusar_com = (400, {"message": "recusado"})
    _emitir(casa, livro)
    assert _cancelada(casa.linhas(livro)[-1]), "o número saiu e o aparelho recusou"
    casa.aparelho.recusar_com = None
    _saiu(casa, livro, _emitir(casa, livro), numero=2)


# ------------------------------------------ a corrida pela unidade paga

def test_a_unidade_gasta_no_meio_ainda_encontra_a_segunda_barreira(casa, monkeypatch):
    """Duas certidões leram a mesma unidade. A conferência só lê; quem decide é o
    selo, com a trava dele: a segunda não sela."""
    pid = casa.pagar("16.24.4")
    _saiu(casa, "RI", _emitir(casa, "RI", pid))
    monkeypatch.setattr(CCP, "avaliar", lambda *a: ([], []))
    _emitir(casa, "RI", pid)
    assert _quantos_selos(casa, "RI") == 1
    assert casa.usos(pid) == {"16.24.4": 1}


# ------------------------------------------ 8. sem certeza: passa e registra

@pytest.mark.parametrize("livro", TODOS)
def test_erro_na_conferencia_passa_avisa_e_registra(casa, livro, monkeypatch):
    pid = casa.pagar(LIVROS[livro][1])

    class Quebrada:
        def __init__(self, con, *a, **k):
            banco(con).ler("SELECT coluna_que_nao_existe FROM cx_protocolos")
    monkeypatch.setattr(CCP, "Carteira", Quebrada)
    avisos = _emitir(casa, livro, pid)
    linha = _saiu(casa, livro, avisos)
    assert "ficou para conferência" in avisos
    ficou = casa.ler("SELECT * FROM cx_certidao_conferir")
    assert [(f["livro"], f["ato_id"]) for f in ficou] == [(livro, linha["id"])]
    assert casa.auditada("CERTIDAO_COBRANCA_PARA_CONFERIR")


@pytest.mark.parametrize("livro", sorted(COM_FOLHAS))
def test_folhas_so_estimadas_nao_barram(casa, livro):
    casa.folhas, casa.estimada = 4, True
    avisos = _emitir(casa, livro, casa.pagar(LIVROS[livro][1]))
    assert casa.linhas(livro) and "nenhum número foi usado" not in avisos, avisos
    detalhe = casa.auditada("CERTIDAO_COBRANCA_PARA_CONFERIR")[0]["details"]
    assert COM_FOLHAS[livro] in detalhe
    if livro != "LIVRO3":
        # no Livro 3 a folha sem selo já cancelava a certidão, e continua assim
        _saiu(casa, livro, avisos)
        assert "ficou para conferência" in avisos


def test_pagamento_sem_o_item_da_tabela_e_duvida(casa):
    pid = casa.pagar("16.24.4")
    casa.escrever("UPDATE cx_protocolo_atos SET codigo_ato=NULL WHERE protocolo_id=%s",
                  (pid,))
    with casa.db.connect() as con:
        previa = CCP.conferir(con, livro="RI", alvo="x", usuario=ESCREVENTE,
                              protocolo_id=pid,
                              exigidos=CCP.exigidos_do_ri("INTEIRO_TEOR", 1))
    assert previa.situacao == CCP.DUVIDA


def test_a_lista_de_conferencia_se_baixa_na_tela(casa):
    casa.folhas, casa.estimada = 4, True
    _emitir(casa, "RI", casa.pagar("16.24.4"))
    c = casa.c("oficial")
    tela = c.get("/selo/conferencia").get_data(as_text=True)
    assert "certidao-conferir" in tela
    fid = casa.ler("SELECT id FROM cx_certidao_conferir")[0]["id"]
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', tela).group(1)
    c.post("/selo/conferencia", data={"csrf_token": token, "acao": "certidao_conferida",
                                      "conferir_id": str(fid)})
    assert casa.ler("SELECT conferido_por FROM cx_certidao_conferir")[0][
        "conferido_por"] == OFICIAL
    assert casa.auditada("CERTIDAO_COBRANCA_CONFERIDA")


# ------------------------------------------ 9. as chaves

def _chave(k: Casa, livro: str, ligada: bool, papel="ADMIN", justificativa=POR_QUE):
    with k.db.transaction() as con:
        return CCP.ligar_livro(con, livro=livro, ligada=ligada, papel=papel,
                               usuario=OFICIAL, usuario_id=1,
                               justificativa=justificativa, agora=AGORA)


@pytest.mark.parametrize("livro", TODOS)
def test_a_chave_desligada_e_o_comportamento_de_hoje(casa, livro):
    """Nasce ligada; desligada, a certidão é numerada e o selo decide, como antes."""
    with casa.db.connect() as con:
        assert all(x["ligada"] for x in CCP.situacao_dos_livros(con))
    _chave(casa, livro, False)
    avisos = _emitir(casa, livro)
    assert "nenhum número foi usado" not in avisos, avisos
    if livro != "PROTESTO":            # lá a recusa anterior já existia
        assert casa.linhas(livro), avisos
    assert not casa.ler("SELECT id FROM cx_certidao_barradas")
    _chave(casa, livro, True)
    antes = len(casa.linhas(livro))
    assert "nenhum número foi usado" in _emitir(casa, livro)
    assert len(casa.linhas(livro)) == antes


def test_a_chave_de_um_livro_nao_mexe_no_outro(casa):
    _chave(casa, "RI", False)
    assert "nenhum número foi usado" in _emitir(casa, "NOTAS")


@pytest.mark.parametrize("livro", TODOS)
def test_a_trava_geral_desligada_desliga_esta(casa, livro):
    with casa.db.transaction() as con:
        AS.ligar_trava(con, ligada=False, papel="ADMIN", usuario=OFICIAL, usuario_id=1,
                       justificativa=POR_QUE, agora=AGORA)
        assert not CCP.ativa(con, livro)
    avisos = _emitir(casa, livro)
    assert "nenhum número foi usado" not in avisos, avisos
    assert not casa.ler("SELECT id FROM cx_certidao_barradas")


def test_so_o_oficial_mexe_na_chave_e_desligar_pede_justificativa(casa):
    for papel in ("USER", "MANAGER", "TI"):
        with pytest.raises(AS.AtoError):
            _chave(casa, "RI", False, papel=papel)
    with pytest.raises(AS.AtoError):
        _chave(casa, "RI", False, justificativa="")
    with pytest.raises(AS.AtoError):
        _chave(casa, "LIVRO_QUE_NAO_HA", False)
    with casa.db.connect() as con:
        assert CCP.livro_ligado(con, "RI")
    _chave(casa, "RI", False)
    assert casa.auditada("CERTIDAO_COBRANCA_PREVIA_DESLIGADA")


def test_as_telas_mostram_as_chaves_e_as_barradas(casa):
    _emitir(casa, "RI")
    tela = casa.c("oficial").get("/selo/conferencia").get_data(as_text=True)
    assert "certidao-livros" in tela and "certidao-barradas" in tela
    for nome, _t, _b in CCP.LIVROS.values():
        assert HTML.escape(nome) in tela or nome in tela
    assert "/selo/conferencia" in casa.c("oficial").get("/configuracoes").get_data(as_text=True)


# ------------------------------------------ a negativa do RTD e do RCPJ

def test_a_negativa_do_rtd_sem_a_busca_paga_passa_e_fica_para_conferir(casa):
    """A tela dela não pergunta a faixa da busca: sem certeza, não barra."""
    def emitir(pid):
        c = casa.c()
        tela = c.get("/atribuicoes/certidoes").get_data(as_text=True)
        token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', tela).group(1)
        return _avisos(c.post(
            "/atribuicoes/certidoes/RCPJ_RTD/negativa",
            data={"csrf_token": token, "nome_pesquisado": "NINGUEM DE EXEMPLO",
                  "documento_pesquisado": "000.000.001-91",
                  "requerente": "REQUERENTE DE EXEMPLO",
                  "atribuicao_da_busca": "RTD", "protocolo_id": str(pid)}, follow_redirects=True))
    _barrou(casa, "RCPJ_RTD", emitir(casa.pagar("15.10.1", quitado=0)), "15.10.1")
    avisos = emitir(casa.pagar("15.10.1"))
    _saiu(casa, "RCPJ_RTD", avisos)
    assert "ficou para conferência" in avisos
