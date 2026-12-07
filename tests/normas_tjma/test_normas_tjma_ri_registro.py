"""CÓDIGO DE NORMAS DO TJMA × SISTEMA — Registro de Imóveis, arts. 424 a 609 (C004).

A norma é o Provimento COGEX/TJMA nº 28/2026 (`base_normativa/estadual_ma/
codigo_de_normas_tjma.md`). Cada teste TENTA DESCUMPRIR uma regra da faixa pela
camada de serviço (ou pela tela, quando a regra só mora nela) e confere que o
sistema RECUSA, AVISA ou CORRIGE.

Onde o sistema não coíbe, o teste está `xfail(strict=True)` com «LACUNA art. N»
e o corpo afirma o comportamento CORRETO: falha hoje e passa quando a trava
existir. Nenhum teste foi afrouxado para passar.

O mapa artigo a artigo (no alcance / fora, onde cumpre, lacuna, gravidade)
acompanha este arquivo no relatório da tarefa C004.

DADOS: só os fictícios da casa — «Maria Exemplo da Silva», «Cidade Exemplo»,
CNS 000000 e os documentos de `tests/fixtures/anti_vazamento/
documentos_ficticios.txt`. O CNPJ de filial é montado aqui, com o dígito
calculado, a partir de uma raiz fictícia daquela lista.
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from datetime import date, datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

from bd_nativo import banco  # noqa: E402

import onr_certidoes_prazo as OCP  # noqa: E402
import retificacao as RT  # noqa: E402
import ri_certidao_negativa as RINEG  # noqa: E402
import ri_cnib as CNIB  # noqa: E402
import ri_cnm as CNM  # noqa: E402
import ri_nota_devolutiva as RND  # noqa: E402
import ri_pedidos as PED  # noqa: E402
import ri_prenotacao_encerrar as ENCERRAR  # noqa: E402
import ri_prenotacao_prazo as PRAZO  # noqa: E402
import rt_tjma as NORMA_RT  # noqa: E402
from ri_schema import (PRAZO_PRENOTACAO, consultar_cnib, dias_uteis_entre,  # noqa: E402
                       ler_feriados_locais, soma_dias_uteis)

SENHA = "Senha#12345"
APRESENTANTE = "MARIA EXEMPLO DA SILVA"
CPF_1, CPF_2 = "000.000.001-91", "000.000.002-72"
AGORA = "2026-08-03T10:00"


# =============================================================== ajudantes


def _token(html: str) -> str:
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _so_digitos(texto: str) -> str:
    return "".join(c for c in str(texto) if c.isdigit())


def _cnpj_com_dv(base12: str) -> str:
    """CNPJ completo (14 dígitos) a partir dos 12 primeiros — conta pública."""
    def dv(nums: str, pesos: list[int]) -> str:
        resto = sum(int(n) * p for n, p in zip(nums, pesos)) % 11
        return "0" if resto < 2 else str(11 - resto)
    d1 = dv(base12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    d2 = dv(base12 + d1, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])
    return base12 + d1 + d2


def _ler(db, sql: str, params=()) -> list[dict]:
    with db.connect() as con:
        return [dict(r) for r in banco(con).ler(sql, params)]


def _um(db, sql: str, params=()) -> dict | None:
    linhas = _ler(db, sql, params)
    return linhas[0] if linhas else None


def _contar(db, tabela: str) -> int:
    return int(_ler(db, f"SELECT COUNT(*) AS n FROM {tabela}")[0]["n"])


def _prenotar(casa, **extra):
    """A prenotação pela tela, como o balcão a faz (o mesmo POST do formulário)."""
    html = casa["c"].get("/registro-imoveis/protocolo").get_data(as_text=True)
    dados = {"apresentante": APRESENTANTE,
             "apresentante_documento": _so_digitos(CPF_1),
             "natureza_titulo": "COMPRA E VENDA",
             "livro_destino": "2", "csrf_token": _token(html),
             "telefone": "(99) 98888-7777"}
    dados.update(extra)
    return casa["c"].post("/registro-imoveis/protocolo", data=dados,
                          follow_redirects=True)


def _prenotacoes(db) -> list[dict]:
    return _ler(db, "SELECT * FROM ri_protocolos ORDER BY id")


def _protocolo_direto(db, *, numero: int, data: str, limite: str,
                      situacao: str = "ABERTO", matricula_id: int | None = None) -> dict:
    """Uma prenotação gravada direto — o que a casa já tem antes do teste."""
    with db.transaction() as con:
        pid = banco(con).escrever(
            """INSERT INTO ri_protocolos (numero, livro, data_prenotacao, hora,
                   apresentante, natureza_titulo, data_limite, situacao,
                   matricula_id, criado_em)
               VALUES (%s,'1A',%s,'09:00',%s,'COMPRA E VENDA',%s,%s,%s,%s)
               RETURNING id""",
            (numero, data, APRESENTANTE, limite, situacao, matricula_id,
             f"{data}T09:00"))[0]["id"]
    return _um(db, "SELECT * FROM ri_protocolos WHERE id=%s", (int(pid),))


def _matricula(db, numero: str = "4100") -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO ri_matriculas (numero, livro, situacao, criado_em)
               VALUES (%s, '2', 'ATIVA', %s) RETURNING id""",
            (numero, AGORA))[0]["id"])


def _ato(db, matricula_id: int, *, tipo: str, numero: int, natureza: str,
         data_ato: str, teor: str = "") -> int:
    with db.transaction() as con:
        return int(banco(con).escrever(
            """INSERT INTO ri_atos (matricula_id, tipo, numero, data_ato,
                   natureza_titulo, teor, hash_ato, lavrado_em)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (matricula_id, tipo, numero, data_ato, natureza,
             teor or natureza, f"hash-{matricula_id}-{tipo}-{numero}",
             f"{data_ato}T10:00"))[0]["id"])


def _ordem_cnib(db, *, nome: str, documento: str) -> None:
    from ri_schema import normalizar_busca
    with db.transaction() as con:
        bd = banco(con)
        oid = bd.escrever(
            """INSERT INTO ri_cnib_ordens (protocolo_cnib, data_pedido, processo,
                   instituicao, ativa)
               VALUES ('202611000000001', '2026-11-01', '0000000-00.2026.8.10.0000',
                       'JUÍZO DE CIDADE EXEMPLO', 1) RETURNING id""")[0]["id"]
        bd.escrever(
            """INSERT INTO ri_cnib_pessoas (ordem_id, nome, documento, nome_norm)
               VALUES (%s,%s,%s,%s)""",
            (int(oid), nome, documento, normalizar_busca(nome)))


@pytest.fixture()
def casa(cg_casa_logada):
    return cg_casa_logada


@pytest.fixture()
def db(cg_casa):
    # O calendário destes testes é só o nacional, salvo quando o teste põe um.
    cg_casa["db"].set_settings({"ri_feriados_locais": ""})
    return cg_casa["db"]


# ====================================================== prazos (art. 436)


def test_art_436_prazo_conta_so_dias_uteis_e_exclui_o_dia_do_comeco():
    """Art. 436, caput e § 2º: os prazos do RI correm em dias úteis, excluído o
    dia do começo. A prenotação de sexta 13/02/2026 não pode contar o próprio
    dia nem a segunda e a terça de carnaval (16 e 17/02)."""
    sexta = date(2026, 2, 13)
    assert soma_dias_uteis(sexta, 1) == date(2026, 2, 18)
    assert dias_uteis_entre(sexta, date(2026, 2, 18)) == 1
    # E o feriado local de Configurações também não conta.
    assert soma_dias_uteis(date(2026, 8, 3), 1, {date(2026, 8, 4)}) == date(2026, 8, 5)


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 436, § 3º: o começo do prazo que cai em fim de semana não é "
    "protraído — a prenotação de sábado conta a segunda-feira como 1º dia útil"))
def test_art_436_comeco_em_dia_nao_util_e_protraido_para_o_primeiro_util():
    """Art. 436, § 3º: «os dias do começo e do vencimento do prazo serão
    protraídos para o primeiro dia útil seguinte, se coincidirem com finais de
    semana». Começo num sábado vira segunda (excluída, § 2º): o 1º dia útil do
    prazo é a terça."""
    sabado = date(2026, 11, 7)
    assert soma_dias_uteis(sabado, 1) == date(2026, 11, 10)


# ======================================= protocolo e prenotação (443 a 452)


def test_art_452_prenotacao_nasce_com_20_dias_uteis(casa):
    """Art. 452 (e 436): a prenotação vale 20 dias úteis do lançamento no
    Livro 1. A tela grava o limite pela conta dos dias úteis com os feriados
    da casa — e não por dias corridos."""
    _prenotar(casa)
    p = _prenotacoes(casa["db"])[-1]
    hoje = date.fromisoformat(p["data_prenotacao"][:10])
    feriados = ler_feriados_locais(casa["db"].get_setting("ri_feriados_locais", ""))
    assert PRAZO_PRENOTACAO == 20
    assert p["data_limite"] == soma_dias_uteis(hoje, 20, feriados).isoformat()
    assert dias_uteis_entre(hoje, date.fromisoformat(p["data_limite"]), feriados) == 20


def test_art_444_numero_de_ordem_segue_sem_interrupcao_e_nao_se_escolhe(casa):
    """Art. 444, II: o número de ordem começa de 1 e segue sem interrupção; e o
    protocolo assegura a precedência pela ordem de apresentação (art. 443,
    § 2º). Um POST forjado com número e data escolhidos não pode furar a fila
    nem retroagir a prioridade."""
    _prenotar(casa)
    _prenotar(casa, numero="9999", data_prenotacao="2020-01-01",
              data_limite="2099-12-31")
    a, b = _prenotacoes(casa["db"])[-2:]
    assert int(b["numero"]) == int(a["numero"]) + 1
    assert b["data_prenotacao"][:10] == a["data_prenotacao"][:10] != "2020-01-01"
    assert b["data_limite"] != "2099-12-31"
    assert a["livro"] == b["livro"] == "1A"


def test_art_447_cada_titulo_recebe_numero_proprio_ainda_que_do_mesmo_imovel(casa):
    """Art. 447, §§ 2º e 3º: títulos apresentados recebem número diferente,
    ainda que se refiram à mesma pessoa ou ao mesmo imóvel."""
    _prenotar(casa, matricula_numero="4100", natureza_titulo="COMPRA E VENDA")
    _prenotar(casa, matricula_numero="4100", natureza_titulo="HIPOTECA")
    linhas = [p for p in _prenotacoes(casa["db"]) if p["matricula_numero"] == "4100"]
    assert len(linhas) == 2
    assert len({p["numero"] for p in linhas}) == 2


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 444, IV: a prenotação sem o nome do apresentante entra no "
    "Livro 1 (a rota grava apresentante NULL)"))
def test_art_444_prenotacao_sem_nome_do_apresentante_e_recusada(casa):
    """Art. 444, IV (LRP art. 175, III): o nome do apresentante é grafado por
    extenso no protocolo. Sem ele, o lançamento não identifica quem detém a
    prioridade (art. 446) nem a quem se entrega o título (art. 448, § 4º)."""
    _prenotar(casa, apresentante="")
    assert _contar(casa["db"], "ri_protocolos") == 0


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 444, V: a prenotação sem a natureza formal do título entra no "
    "Livro 1 (natureza_titulo NULL)"))
def test_art_444_prenotacao_sem_natureza_do_titulo_e_recusada(casa):
    """Art. 444, V: na coluna NATUREZA FORMAL DO TÍTULO indica-se a forma
    (escritura, instrumento particular, título judicial) e o ato que encerra."""
    _prenotar(casa, natureza_titulo="")
    assert _contar(casa["db"], "ri_protocolos") == 0


def _comprovante(casa) -> str:
    pid = _prenotacoes(casa["db"])[-1]["id"]
    bruto = casa["c"].get(f"/registro-imoveis/protocolo/{pid}/comprovante").get_data()
    with zipfile.ZipFile(io.BytesIO(bruto)) as z:
        xml = z.read("content.xml").decode("utf-8")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", xml))


def test_art_447_e_452_comprovante_traz_numero_data_prazo_e_o_alerta(casa):
    """Art. 447, § 4º, e art. 448, § 2º: o comprovante declara a data da
    apresentação e o número de ordem. Art. 452, § 2º: o alerta de que a
    prenotação cai, vencido o prazo, tem de constar do comprovante."""
    _prenotar(casa)
    p = _prenotacoes(casa["db"])[-1]
    texto = _comprovante(casa)
    assert f"Protocolo nº {p['numero']}" in texto
    data_br = date.fromisoformat(p["data_prenotacao"][:10]).strftime("%d/%m/%Y")
    limite_br = date.fromisoformat(p["data_limite"][:10]).strftime("%d/%m/%Y")
    assert f"Prenotado em {data_br}" in texto
    assert limite_br in texto
    assert "Vencido o prazo" in texto and "cessam os seus efeitos" in texto


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 447, § 4º: o comprovante não indica o dia em que o título será "
    "entregue registrado ou com a nota de exigências — só o limite da prenotação"))
def test_art_447_comprovante_indica_o_dia_da_entrega_ou_da_nota(casa):
    """Art. 447, § 4º: o recibo traz «a indicação do dia em que deverá ser
    entregue o título devidamente registrado/averbado ou apresentada nota de
    exigências» — o prazo do registro (LRP art. 188: 10 dias úteis), que é
    outro, e mais curto, que o da prenotação."""
    _prenotar(casa)
    p = _prenotacoes(casa["db"])[-1]
    hoje = date.fromisoformat(p["data_prenotacao"][:10])
    feriados = ler_feriados_locais(casa["db"].get_setting("ri_feriados_locais", ""))
    entrega = soma_dias_uteis(hoje, 10, feriados).strftime("%d/%m/%Y")
    assert entrega in _comprovante(casa)


def test_art_425_prenotacao_deixa_trilha_de_auditoria_com_quem_e_quando(casa):
    """Art. 425, § 1º, I: o protocolo eletrônico exige trilha de auditoria que
    identifique o responsável pelo lançamento, a data e a hora."""
    _prenotar(casa)
    p = _prenotacoes(casa["db"])[-1]
    rastro = _ler(casa["db"],
                  """SELECT * FROM audit_logs WHERE action='RI_PRENOTACAO'
                      AND entity_id=%s""", (int(p["id"]),))
    assert rastro, "a prenotação não deixou trilha"
    assert rastro[0]["user_id"] and rastro[0]["ts"]


def test_art_452_titulo_de_prenotacao_vencida_nao_se_qualifica_para_registro(db):
    """Art. 452, caput: vencidos os 20 dias úteis sem o registro, a prenotação
    cai. O sistema marca a vencida e recusa a qualificação positiva — registrar
    por ela seria registrar com uma prioridade que já não existe."""
    p = _protocolo_direto(db, numero=101, data="2026-08-03", limite="2026-08-31")
    assert PED.etapa(p, None, "2026-09-01") == "VENCIDA"
    with db.transaction() as con, pytest.raises(PED.PedidoError, match="venceu"):
        PED.qualificar_positiva(con, int(p["id"]), fundamentacao="apto",
                                quem="MARIO", usuario_id=None,
                                agora="2026-09-01T10:00")


def test_art_452_par3_suspensao_so_nas_hipoteses_da_norma(db):
    """Art. 452, § 3º: o prazo só se prorroga nas hipóteses do rol (dúvida,
    retificação, usucapião, editais, saldo de emolumentos, nova nota...).
    Motivo fora do rol não suspende."""
    p = _protocolo_direto(db, numero=102, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con, pytest.raises(PRAZO.PrazoError, match="452"):
        PRAZO.suspender(con, int(p["id"]), motivo="FERIAS_DO_ESCREVENTE",
                        quem="MARIO", hoje=date(2026, 8, 10))
    assert _um(db, "SELECT prazo_suspenso_desde FROM ri_protocolos WHERE id=%s",
               (int(p["id"]),))["prazo_suspenso_desde"] is None


def test_art_452_par3_retomar_devolve_os_dias_uteis_suspensos(db):
    """Art. 452, § 3º, I: suscitada a dúvida, o prazo fica prorrogado; ao
    retomar, o limite anda os dias úteis em que ficou parado (10 a 14/08 = 4)."""
    p = _protocolo_direto(db, numero=103, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con:
        PRAZO.suspender(con, int(p["id"]), motivo="DUVIDA", quem="MARIO",
                        hoje=date(2026, 8, 10))
    assert PED.etapa(_um(db, "SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),)),
                     None, "2026-09-15") != "VENCIDA"
    with db.transaction() as con:
        feito = PRAZO.retomar(con, int(p["id"]), quem="MARIO",
                              hoje=date(2026, 8, 14), feriados=set())
    assert feito["dias"] == 4
    assert feito["data_limite"] == "2026-09-04"


def test_art_452_par1_nota_devolutiva_nao_para_o_prazo(db):
    """Art. 452, § 1º: o cumprimento parcial das exigências não afeta a
    contagem — a nota devolutiva não suspende a prenotação, que continua
    correndo e vence no mesmo dia."""
    p = _protocolo_direto(db, numero=104, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con:
        RND.emitir(con, p, exigencias=["Apresentar a guia do ITBI quitada."],
                   fundamentacao="CN-MA art. 475, I.", data_nota="2026-08-10",
                   quem="MARIO", usuario_id=None, agora="2026-08-10T10:00")
    depois = _um(db, "SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),))
    assert depois["situacao"] == "DEVOLVIDO"
    assert depois["data_limite"] == "2026-08-31"
    assert depois["prazo_suspenso_desde"] is None
    assert PED.etapa(depois, None, "2026-09-01") == "VENCIDA"


def test_art_451_nota_devolutiva_sem_exigencia_escrita_nao_se_emite(db):
    """Art. 451, § 1º: as exigências se formulam de uma só vez, por escrito, de
    maneira clara. Nota sem exigência (e sem o arquivo da nota) é recusada."""
    p = _protocolo_direto(db, numero=105, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con, pytest.raises(RND.NotaError, match="exigência"):
        RND.emitir(con, p, exigencias=["   "], fundamentacao=None,
                   data_nota="2026-08-10", quem="MARIO", usuario_id=None,
                   agora="2026-08-10T10:00")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 451, §§ 2º e 3º: a nova nota de exigências, depois de a "
    "primeira ter sido cumprida, sai sem fundamentação escrita"))
def test_art_451_nova_nota_apos_cumprimento_exige_fundamentacao(db):
    """Art. 451, §§ 2º e 3º: cumprida integralmente a primeira nota, a nova só
    cabe por pendência revelada pelos novos documentos, e «deverá ser
    fundamentada por escrito, indicando especificamente as pendências» — para
    não ser protelatória (§ 5º)."""
    p = _protocolo_direto(db, numero=106, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con:
        RND.emitir(con, p, exigencias=["Apresentar a certidão de casamento."],
                   fundamentacao="CN-MA art. 540.", data_nota="2026-08-04",
                   quem="MARIO", usuario_id=None, agora="2026-08-04T10:00")
        nota = RND.nota_aberta(con, int(p["id"]))
        p2 = banco(con).um("SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),))
        assert RND.reingresso(con, nota, p2, quando="2026-08-06", observacao=None,
                              hoje="2026-08-06", papel="USER")
    with db.transaction() as con, pytest.raises(RND.NotaError):
        p3 = banco(con).um("SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),))
        RND.emitir(con, p3, exigencias=["Outra exigência qualquer."],
                   fundamentacao=None, data_nota="2026-08-07", quem="MARIO",
                   usuario_id=None, agora="2026-08-07T10:00")


def test_art_452_reingresso_fora_da_vigencia_nao_volta_ao_mesmo_numero(db):
    """Art. 452, caput e § 3º, XIII: só o reingresso DURANTE a vigência do
    protocolo conserva o número de ordem. Fora dela, o título precisa de nova
    prenotação."""
    p = _protocolo_direto(db, numero=107, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con:
        RND.emitir(con, p, exigencias=["Apresentar a guia do ITBI quitada."],
                   fundamentacao=None, data_nota="2026-08-10", quem="MARIO",
                   usuario_id=None, agora="2026-08-10T10:00")
    with db.transaction() as con:
        nota = RND.nota_aberta(con, int(p["id"]))
        p2 = banco(con).um("SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),))
        dentro = RND.reingresso(con, nota, p2, quando="2026-09-02",
                                observacao=None, hoje="2026-09-02", papel="USER")
    assert dentro is False
    depois = _um(db, "SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),))
    assert depois["situacao"] == "DEVOLVIDO"
    assert _um(db, "SELECT situacao FROM ri_notas_devolutivas WHERE protocolo_id=%s",
               (int(p["id"]),))["situacao"] == "FORA_DO_PRAZO"


def test_art_452_escrevente_nao_retroage_reingresso_para_salvar_prioridade(db):
    """Art. 452: a vigência decide a prioridade. Registrar hoje um reingresso
    com data passada (dentro da vigência de uma prenotação já vencida) salvaria
    a prioridade perdida — o escrevente não pode; só o oficial/gerente, e com
    justificativa escrita."""
    p = _protocolo_direto(db, numero=108, data="2026-08-03", limite="2026-08-31")
    with db.transaction() as con:
        RND.emitir(con, p, exigencias=["Apresentar a guia do ITBI quitada."],
                   fundamentacao=None, data_nota="2026-08-10", quem="MARIO",
                   usuario_id=None, agora="2026-08-10T10:00")
    with db.connect() as con:
        nota = RND.nota_aberta(con, int(p["id"]))
        p2 = banco(con).um("SELECT * FROM ri_protocolos WHERE id=%s", (int(p["id"]),))
    with pytest.raises(RND.NotaError, match="venceu"):
        RND.conferir_data_do_reingresso(nota, p2, quando="2026-08-20",
                                        hoje="2026-09-10", papel="USER")
    with pytest.raises(RND.NotaError, match="observação"):
        RND.conferir_data_do_reingresso(nota, p2, quando="2026-08-20",
                                        hoje="2026-09-10", papel="ADMIN",
                                        observacao="")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 455: a prenotação se cancela por «desistência» sem o "
    "requerimento escrito do apresentante — nem observação se exige"))
def test_art_455_desistencia_sem_requerimento_escrito_nao_cancela(db):
    """Art. 455: o cancelamento voluntário do protocolo pede requerimento de
    desistência por escrito, com firma reconhecida, assinado na presença do
    oficial ou eletronicamente. Sem referência a esse papel, não se cancela —
    e é dele que sai a devolução do depósito (art. 454)."""
    with pytest.raises(ENCERRAR.EncerrarError):
        ENCERRAR.resolver(ENCERRAR.MOTIVO_DESISTENCIA, observacao="")


# ============================================ matrícula (428, 479 e 480)


def test_art_428_cnm_com_digito_trocado_nao_confere():
    """Art. 428, IV: o Código Nacional de Matrícula vai em cada ficha. O dígito
    é conta (ISO 7064 MOD 97-10): um CNM com o dígito trocado não confere."""
    certo = CNM.montar("000000", 2, 4100)
    assert CNM.confere(certo)
    dv = certo[-2:]
    errado = certo[:-2] + f"{(int(dv) + 1) % 100:02d}"
    assert not CNM.confere(errado)


def _numeracao_do_livro_2(db) -> None:
    from ri_schema import PRIMEIRA_MATRICULA_DO_SISTEMA as PRIMEIRA
    with db.transaction() as con:
        bd = banco(con)
        if not bd.um("SELECT 1 AS um FROM ri_numeracao WHERE livro=%s", ("2",)):
            bd.escrever("""INSERT INTO ri_numeracao(livro, proximo_numero, maior_em_uso,
                               fixado_em) VALUES (%s,%s,%s,'2026-11-26')""",
                        ("2", PRIMEIRA, PRIMEIRA - 1))


def _abrir_matricula(casa, **dono) -> str:
    _numeracao_do_livro_2(casa["db"])
    html = casa["c"].get("/registro-imoveis/nova").get_data(as_text=True)
    r = casa["c"].post("/registro-imoveis/nova", data={
        "csrf_token": _token(html), "rural_urbano": "U", "logradouro": "Rua Exemplo",
        "cidade": "Cidade Exemplo", "uf": "MA", "area_unidade": "m2",
        "proprietario_qualificacao": "brasileira, solteira, professora, residente "
                                     "na Rua Exemplo, 20, Cidade Exemplo/MA",
        **dono}, follow_redirects=True)
    return r.get_data(as_text=True)


def test_art_479_matricula_nova_grava_o_cpf_valido_do_proprietario(casa):
    """Art. 479, I, «e»: a qualificação do proprietário pessoa física traz o
    CPF. Aberta a matrícula com o CPF, ele fica gravado e conferido."""
    _abrir_matricula(casa, proprietario_nome=APRESENTANTE, proprietario_documento=CPF_1)
    m = _ler(casa["db"], "SELECT * FROM ri_matriculas ORDER BY id DESC LIMIT 1")
    assert m, "a matrícula não abriu"
    dono = _um(casa["db"], "SELECT * FROM ri_partes WHERE matricula_id=%s", (m[0]["id"],))
    assert dono["documento_numero"] == _so_digitos(CPF_1)
    assert dono["documento_valido"] == 1


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA arts. 479, I, e 480: a matrícula nova abre com proprietário pessoa "
    "física SEM CPF, sem recusa e sem aviso"))
def test_art_480_matricula_nova_sem_cpf_do_proprietario_e_recusada(casa):
    """Art. 480: é obrigatória a inscrição no CPF de toda pessoa física titular
    de direitos em operação imobiliária; art. 479, I, «e»: o CPF compõe a
    qualificação do proprietário na matrícula."""
    _abrir_matricula(casa, proprietario_nome=APRESENTANTE, proprietario_documento="")
    assert _contar(casa["db"], "ri_matriculas") == 0


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA arts. 479, I, e 480: a matrícula nova abre com CPF de dígito "
    "inválido (grava documento_valido=0 e segue)"))
def test_art_480_matricula_nova_com_cpf_invalido_e_recusada(casa):
    """Art. 480 e art. 479, I, «e»: CPF com dígito verificador errado não é
    inscrição no CPF — a matrícula não pode nascer com ele."""
    _abrir_matricula(casa, proprietario_nome=APRESENTANTE,
                     proprietario_documento="000.000.001-90")
    assert _contar(casa["db"], "ri_matriculas") == 0


# ============================================= CNIB (arts. 505, 506 e 510)


def test_art_506_alienacao_e_oneracao_exigem_consulta_a_cnib():
    """Art. 506: antes da alienação ou oneração, consulta-se a CNIB. A régua
    do sistema reconhece a compra e venda e a hipoteca como atos que pedem a
    consulta; a averbação de construção, não."""
    assert CNIB.exige_consulta("Compra e Venda", "R")
    assert CNIB.exige_consulta("Hipoteca", "R")
    assert not CNIB.exige_consulta("Averbação de Construção", "AV")


def test_art_506_consulta_fica_gravada_para_transmitente_e_adquirente(db):
    """Art. 506: a consulta à CNIB é feita «tanto para os transmitentes, como
    para os adquirentes, mantendo registro eletrônico da consulta». O ato grava
    a consulta com os dois documentos, e o achado sai POSITIVO."""
    mid = _matricula(db)
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO ri_partes (matricula_id, nome, nome_norm, documento_numero,
                   papel, proprietario, proprietario_ativo)
               VALUES (%s,'PEDRO EXEMPLO DOS SANTOS','PEDRO EXEMPLO DOS SANTOS',%s,
                       'proprietario',1,1)""", (mid, _so_digitos(CPF_1)))
    ato = _ato(db, mid, tipo="R", numero=1, natureza="Compra e Venda",
               data_ato="2026-11-20")
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO ri_partes (matricula_id, ato_id, nome, nome_norm,
                   documento_numero, papel)
               VALUES (%s,%s,%s,%s,%s,'adquirente')""",
            (mid, ato, APRESENTANTE, APRESENTANTE, _so_digitos(CPF_2)))
    _ordem_cnib(db, nome=APRESENTANTE, documento=_so_digitos(CPF_2))
    with db.transaction() as con:
        CNIB.gravar_consulta_do_ato(con, ato_id=ato, matricula_id=mid,
                                    ato_rotulo="R-1", base_ate="2026-11-20",
                                    protocolo_consulta=None, quem="MARIO",
                                    agora="2026-11-20T10:00")
    linha = _um(db, "SELECT * FROM ri_atos_cnib WHERE ato_id=%s", (ato,))
    assert linha, "a consulta não ficou gravada"
    assert linha["resultado"] == CNIB.POSITIVO
    docs = str(linha["documentos"])
    assert _so_digitos(CPF_1) in docs and _so_digitos(CPF_2) in docs


def test_art_510_indisponibilidade_acha_a_pessoa_pelo_documento(db):
    """Art. 510: os nomes das pessoas com bens indisponíveis constam do
    Indicador Pessoal; a consulta pelo documento exato acha a ordem."""
    cnpj_matriz = _cnpj_com_dv("000000100001")
    _ordem_cnib(db, nome="EMPRESA EXEMPLO LTDA", documento=cnpj_matriz)
    with db.connect() as con:
        assert consultar_cnib(con, [cnpj_matriz])


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 510, parágrafo único: a consulta à CNIB compara o CNPJ inteiro "
    "— a filial da empresa indisponível passa como «nada consta»"))
def test_art_510_indisponibilidade_atinge_filial_pela_raiz_do_cnpj(db):
    """Art. 510, parágrafo único: «a indisponibilidade atingirá matriz e filiais
    da pessoa jurídica, com pesquisa baseada nos primeiros oito dígitos do
    CNPJ». A ordem contra a matriz tem de aparecer na consulta pela filial."""
    cnpj_matriz = _cnpj_com_dv("000000100001")
    cnpj_filial = _cnpj_com_dv("000000100002")
    assert cnpj_matriz[:8] == cnpj_filial[:8] and cnpj_matriz != cnpj_filial
    _ordem_cnib(db, nome="EMPRESA EXEMPLO LTDA", documento=cnpj_matriz)
    with db.connect() as con:
        assert consultar_cnib(con, [cnpj_filial])


def test_art_505_indisponibilidade_averbada_barra_a_venda_voluntaria(db):
    """Controle do art. 505: sem prenotação anterior, a indisponibilidade
    averbada barra o ato voluntário de alienação — o sistema recusa antes de
    gastar número."""
    mid = _matricula(db)
    _ato(db, mid, tipo="AV", numero=1, natureza=CNIB.NATUREZA_DA_MINUTA,
         data_ato="2026-11-20", teor="INDISPONIBILIDADE DE BENS — CNIB.")
    with db.connect() as con:
        r = CNIB.conferir_indisponibilidade_averbada(con, mid, "Compra e Venda")
    assert r and r["barra"] is True


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 505: a trava da indisponibilidade averbada não olha a data da "
    "prenotação — barra também o título prenotado ANTES da ordem"))
def test_art_505_indisponibilidade_posterior_nao_barra_titulo_prenotado_antes(db):
    """Art. 505: «a superveniência de ordem de indisponibilidade (...) não
    impede o registro de título anteriormente prenotado», cabendo ao
    registrador comunicar ao juiz. A venda prenotada em 10/11 não pode ser
    barrada pela indisponibilidade averbada em 20/11."""
    mid = _matricula(db)
    _protocolo_direto(db, numero=110, data="2026-11-10", limite="2026-12-09",
                      matricula_id=mid)
    _ato(db, mid, tipo="AV", numero=1, natureza=CNIB.NATUREZA_DA_MINUTA,
         data_ato="2026-11-20", teor="INDISPONIBILIDADE DE BENS — CNIB.")
    with db.connect() as con:
        r = CNIB.conferir_indisponibilidade_averbada(con, mid, "Compra e Venda")
    assert not (r and r["barra"])


# ============================================ certidões (547, 549, 553)


def test_art_507_indisponibilidade_averbada_nao_barra_constricao_judicial(db):
    """Art. 507: a indisponibilidade na matrícula não impede a inscrição de
    constrições judiciais. A penhora só leva o aviso; não é barrada."""
    mid = _matricula(db)
    _ato(db, mid, tipo="AV", numero=1, natureza=CNIB.NATUREZA_DA_MINUTA,
         data_ato="2026-11-20", teor="INDISPONIBILIDADE DE BENS — CNIB.")
    with db.connect() as con:
        r = CNIB.conferir_indisponibilidade_averbada(con, mid, "Penhora")
    assert r is not None and r["barra"] is False


def test_art_437_rodada_do_onr_com_buraco_de_2_horas_e_apontada():
    """Art. 437: verificar a plataforma do SREI (títulos para prenotação e
    pedidos de certidão) na abertura, no encerramento e, no máximo, a cada
    hora. A agenda que roda de 2 em 2 horas é apontada como descumprimento."""
    exp = OCP.expediente("das 08h às 14h", ())
    a_cada_2h = {"dias": [0, 1, 2, 3, 4], "janela": ["08:00", "14:00"],
                 "intervalo_min": 120}
    problemas = OCP.conferir_agenda(a_cada_2h, exp)
    assert any("min sem rodada" in p for p in problemas)
    a_cada_hora = dict(a_cada_2h, intervalo_min=60)
    assert OCP.conferir_agenda(a_cada_hora, exp) == []


def test_art_547_inteiro_teor_com_numero_da_matricula_sai_em_2_horas_uteis():
    """Art. 547: a certidão de inteiro teor digital pedida no expediente, com o
    número da matrícula, sai em no máximo 2 horas — contadas em horas úteis
    (art. 436). Pedida às 13h30 de um expediente que fecha às 14h, vence às
    9h30 do dia útil seguinte."""
    r = OCP.regra({"tipo_certidao": "3", "pesquisa_por": "4",
                   "matricula_numero": "4100"})
    assert r["codigo"] == OCP.CNN_327 and r["horas"] == 2
    exp = OCP.expediente("das 08h às 14h", ())
    assert exp.configurado
    assert OCP.vencimento(datetime(2026, 12, 4, 13, 30), r, exp) == \
        datetime(2026, 12, 7, 9, 30)


def test_art_553_certidao_vale_30_dias():
    """Art. 553: a certidão consigna a validade de 30 dias."""
    assert RINEG.validade_ate(date(2026, 12, 7)) == "2027-01-06"


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA arts. 549, III, e 551: a certidão por busca no Indicador Pessoal "
    "sai sem a identificação do requerente e sem a finalidade"))
def test_art_549_certidao_por_indicador_pessoal_exige_requerente_e_finalidade(casa):
    """Art. 549, III: a busca fundada exclusivamente no indicador pessoal
    depende de identificação segura do requerente e da indicação da
    finalidade; art. 551: formulário com nome, documento e o motivo do pedido
    (proteção de dados — LGPD)."""
    html = casa["c"].get("/registro-imoveis/indicador-pessoal").get_data(as_text=True)
    casa["c"].post("/registro-imoveis/certidao-negativa", data={
        "csrf_token": _token(html), "modo": "PESSOA",
        "busca": "MARIA EXEMPLO DA SILVA", "requerente": "",
        "requerente_documento": "", "finalidade": ""}, follow_redirects=True)
    assert _contar(casa["db"], "ri_certidoes") == 0


# ================================= retificação administrativa (592 a 604)


def _retificacao(db, *, notificar: bool = True, prazo_ate: str = "2026-08-31",
                 forma: str = "PESSOAL") -> tuple[int, int]:
    mid = _matricula(db, "4101")
    with db.transaction() as con:
        pid = RT.autuar(con, numero="1/2026", especie=NORMA_RT.GEORREFERENCIADA,
                        fundamento=NORMA_RT.A_REQUERIMENTO, matricula_id=mid,
                        rural=True, agora=AGORA, requerente_nome=APRESENTANTE,
                        usuario="MARIO")
        cid = RT.anotar_confrontante(con, pid, nome="VIZINHO EXEMPLO", agora=AGORA,
                                     endereco="Rua Exemplo, 1")
        if notificar:
            RT.notificar(con, cid, forma=forma, quando="2026-08-10",
                         agora="2026-08-10T10:00", prazo_ate=prazo_ate)
    return pid, cid


def test_art_599_prazo_de_impugnacao_e_de_15_dias_uteis(db):
    """Art. 599: o prazo de impugnação é de 15 dias úteis do recebimento da
    notificação. Recebida em 10/08/2026, vence em 31/08/2026."""
    assert NORMA_RT.prazo("IMPUGNAR")["dias"] == 15
    with db.connect() as con:
        assert RT.prazo_ate(con, "2026-08-10", "IMPUGNAR") == "2026-08-31"


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 599: a notificação aceita qualquer data-limite vinda de fora — "
    "um prazo de 3 dias para impugnar é gravado sem conferência"))
def test_art_599_notificacao_com_prazo_menor_que_15_dias_uteis_e_recusada(db):
    """Art. 599: «o prazo para apresentação de impugnação (...) é de 15 (quinze)
    dias úteis». Gravar a notificação com limite menor encurta o direito do
    confrontante — e o silêncio dele vira anuência (§ 1º) antes da hora."""
    with pytest.raises(RT.RetificacaoError):
        _retificacao(db, prazo_ate="2026-08-13")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 599, § 1º: o «silêncio — anuência presumida» se registra "
    "antes de o prazo de impugnação acabar"))
def test_art_599_silencio_antes_do_prazo_nao_vale_anuencia(db):
    """Art. 599, § 1º: presume-se a anuência de quem deixar de impugnar NO
    PRAZO. Antes de ele vencer, não há silêncio — e marcá-lo tira o
    confrontante da lista dos que ainda estão no prazo (o que destrava a
    decisão do art. 604)."""
    pid, cid = _retificacao(db)
    with db.transaction() as con, pytest.raises(RT.RetificacaoError):
        RT.responder(con, cid, resposta=RT.SILENCIO, agora="2026-08-12T10:00")


@pytest.mark.xfail(strict=True, reason=(
    "LACUNA art. 598: a notificação por EDITAL se grava como a primeira e única, "
    "sem tentativa pessoal, por RTD ou por correio frustrada antes"))
def test_art_598_edital_so_depois_de_frustradas_as_outras_formas(db):
    """Art. 598 e § 2º: o confrontante se notifica pessoalmente, pelo RTD ou
    pelo correio com AR — e por edital só «caso frustradas as tentativas
    anteriores», com o fato certificado."""
    with pytest.raises(RT.RetificacaoError):
        _retificacao(db, forma="EDITAL")


def test_art_593_impugnacao_sem_fundamento_nao_se_registra(db):
    """Art. 593: a impugnação tem de ser fundamentada quanto às divisas ou à
    área, «não bastando mera alegação de prejuízo»."""
    _pid, cid = _retificacao(db)
    with db.transaction() as con, pytest.raises(RT.RetificacaoError, match="593"):
        RT.responder(con, cid, resposta=RT.IMPUGNOU, agora="2026-08-12T10:00",
                     impugnacao="prejuízo")


def test_art_599_par3_impugnacao_tardia_entra_antes_da_averbacao(db):
    """Art. 599, § 3º: mesmo fora do prazo, a impugnação apresentada antes da
    averbação da retificação é recebida e processada."""
    pid, cid = _retificacao(db)
    with db.transaction() as con:
        RT.responder(con, cid, resposta=RT.IMPUGNOU, agora="2026-09-10T10:00",
                     impugnacao="A cerca do lado norte avança três metros sobre o lote.")
    with db.connect() as con:
        prazos = RT.situacao_dos_prazos(con, pid, hoje="2026-09-10")
    assert prazos["porta_aberta"] is True
    assert [c["id"] for c in prazos["impugnaram"]] == [cid]


def test_art_604_procedente_com_confrontante_no_prazo_e_recusada(db):
    """Arts. 599 e 604: a decisão do oficial vem «encerrado o procedimento».
    Com confrontante ainda dentro do prazo de impugnação, não se julga
    procedente."""
    pid, _cid = _retificacao(db)
    with db.transaction() as con, pytest.raises(RT.RetificacaoError,
                                                match="dentro do prazo"):
        RT.decidir(con, pid, sentido=RT.PROCEDENTE,
                   fundamento="As divisas foram conferidas no memorial.",
                   agora="2026-08-20T10:00", hoje="2026-08-20", usuario="MARIO")
