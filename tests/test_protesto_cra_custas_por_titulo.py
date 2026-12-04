"""CustasTitulo: a recusa de um título não derruba o arquivo (T048, 04/12/2026).

Na resposta real, a CRA devolve o arquivo com a `<mensagem>` DENTRO de cada
`<titulo>`, ao lado do `<protocolo>` (e não o protocolo dentro da mensagem).
Num envio de 306 títulos, 303 voltaram 2318 «Custas atualizadas.» e 3 voltaram
2324 «Apresentante TAB não cadastrado na CRA.» — e nada foi gravado, porque o
protocolo não era achado e a resposta parecia «do arquivo».

Aqui a resposta tem a forma da real (as tags e a ordem delas, inclusive os
nomes diferentes do bloco do TAB), com dados FICTÍCIOS: protocolos 2611170001…,
documentos zerados, números e valores de exemplo. A rede é simulada.
"""
from __future__ import annotations

import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from banco_de_teste import conexao_de_teste  # noqa: E402

import centrais_cred as CRED  # noqa: E402
import cra21_api as API  # noqa: E402
import protesto_cra_custas as CC  # noqa: E402
from nucleo_schema import init_nucleo_schema  # noqa: E402
from pt_schema import init_pt_schema  # noqa: E402

AGORA = "2026-11-18T09:00:00"
HOJE = date(2026, 11, 18)
CABECALHO = '<?xml version="1.0" encoding="ISO-8859-1" standalone="no"?>'
ATUALIZADAS = "Custas atualizadas."
TAB_NAO_CADASTRADO = "Apresentante TAB não cadastrado na CRA."


def protocolo(n: int) -> str:
    """Protocolo fictício AAMMDD + sequencial (é dele que sai a data do
    protocolo do título sem apontamento): 2611170001…"""
    return f"261117{n:04d}"


def bloco_do_banco(n: int, codigo: str = "2318", descricao: str = ATUALIZADAS) -> str:
    """O `<titulo>` de um banco, na ordem da resposta real."""
    return ("<titulo>"
            f"<protocolo>{protocolo(n)}</protocolo>"
            "<data_protocolo>17/11/2026</data_protocolo>"
            f"<numero_titulo>DM-{n}</numero_titulo>"
            f"<nosso_numero>{n:015d}</nosso_numero>"
            "<documento_devedor>00000000000</documento_devedor>"
            "<valor>100.00</valor>"
            f"<mensagem><codigo>{codigo}</codigo><descricao>{descricao}</descricao></mensagem>"
            "</titulo>")


def bloco_do_tab(n: int, codigo: str = "2324", descricao: str = TAB_NAO_CADASTRADO) -> str:
    """O `<titulo>` do TAB: outros nomes de campo, e o protocolo depois deles."""
    return ("<titulo>"
            "<valor>100.00</valor>"
            f"<numero>{n:06d}/26</numero>"
            f"<nossoNumero>{n:015d}</nossoNumero>"
            f"<protocolo>{protocolo(n)}</protocolo>"
            "<documentoDevedor>00000000000000</documentoDevedor>"
            f"<mensagem><codigo>{codigo}</codigo><descricao>{descricao}</descricao></mensagem>"
            "</titulo>")


def resposta(grupos: list[tuple[str, list[str]]]) -> str:
    """`<custas_titulo><apresentantes><apresentante>…` como a CRA devolve."""
    partes = [CABECALHO, "<custas_titulo><apresentantes>"]
    for codigo, blocos in grupos:
        partes += ["<apresentante>", f"<codigo>{codigo}</codigo>", "<titulos>",
                   *blocos, "</titulos></apresentante>"]
    partes.append("</apresentantes></custas_titulo>")
    return "".join(partes)


#: Os 303 do banco e os 3 do TAB, como no envio de 03/12 (dados fictícios).
BANCO = list(range(1, 304))
TAB = [901, 902, 903]


def resposta_303_e_3() -> str:
    return resposta([("001", [bloco_do_banco(n) for n in BANCO]),
                     ("TAB", [bloco_do_tab(n) for n in TAB])])


def banco():
    from fixtures.emolumentos_cenprot import carregar
    con = conexao_de_teste()
    con.row_factory = sqlite3.Row
    init_nucleo_schema(con)
    init_pt_schema(con)
    carregar(con)
    con.commit()
    return con


def titulos(con, numeros: list[int], apresentante: str) -> dict[int, int]:
    """Um título APONTADO da CRA por número; devolve `{n: titulo_id}`."""
    ids = {}
    for n in numeros:
        cur = con.execute(
            """INSERT INTO pt_titulos(especie, numero_titulo, nosso_numero,
                   valor_centavos, saldo_centavos, situacao, protocolo,
                   apresentante_codigo, origem, criado_em)
               VALUES ('DMI',?,?,10000,10000,'APONTADO',?,?,'CRA',?)""",
            (f"DM-{n}", f"{n:015d}", protocolo(n), apresentante, AGORA))
        tid = int(cur.lastrowid)
        con.execute(
            "INSERT INTO pt_devedores(titulo_id, nome, documento_numero) VALUES (?,?,?)",
            (tid, "DEVEDOR EXEMPLO", "000.000.000-00"))
        ids[n] = tid
    con.commit()
    return ids


def transacao_de(con):
    @contextmanager
    def transacao():
        yield con
        con.commit()
    return transacao


class _Db:
    def __init__(self, con):
        self.con = con
        self.logs = []

    @contextmanager
    def connect(self):
        yield self.con

    def transaction(self):
        return transacao_de(self.con)()

    def log(self, *a, **k):
        self.logs.append((a, k))


class _Ctx:
    def __init__(self, con):
        self.db = _Db(con)
        self.agora = datetime(2026, 11, 18, 12, 0)
        self.pasta_dados = None
        self.processo = {"pode_agir": True,
                         "parametros": {"limite_por_rodada": 400}}


@pytest.fixture()
def credencial(monkeypatch):
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)


def informados(con) -> set[int]:
    return {int(x["titulo_id"]) for x in con.execute(
        "SELECT titulo_id FROM pt_cra_custas_informadas").fetchall()}


def retidos(con) -> dict[int, dict]:
    return {int(x["titulo_id"]): dict(x) for x in con.execute(
        "SELECT * FROM pt_cra_custas_retidos").fetchall()}


# ------------------------------------------------------------------ a leitura


def test_o_protocolo_do_titulo_e_lido_fora_da_mensagem():
    lido = CC.interpretar_resposta(resposta_303_e_3())
    assert not lido["ok"] and lido["codigo"] == "2318"
    assert lido["protocolos_aceitos"] == {protocolo(n) for n in BANCO}
    assert [m["protocolo"] for m in lido["recusados"]] == [protocolo(n) for n in TAB]
    assert {m["codigo"] for m in lido["recusados"]} == {"2324"}
    assert len(lido["recusas"]) == 3
    assert protocolo(901) in lido["recusas"][0] and TAB_NAO_CADASTRADO in lido["recusas"][0]


def test_o_codigo_do_apresentante_nao_se_confunde_com_o_da_mensagem():
    """`<apresentante><codigo>001</codigo>` fica fora de `<titulo>` e de
    `<mensagem>`: não é resposta nenhuma."""
    lido = CC.interpretar_resposta(resposta([("001", [bloco_do_banco(1)])]))
    assert lido["ok"] and lido["codigo"] == "2318"
    assert lido["protocolos_aceitos"] == {protocolo(1)}


def test_so_2324_por_titulo_e_recusa_com_os_recusados_no_erro():
    with pytest.raises(API.CraRecusou) as e:
        CC.interpretar_resposta(resposta([("TAB", [bloco_do_tab(n) for n in TAB])]))
    assert e.value.codigo == "2324" and e.value.por_titulo
    assert [m["protocolo"] for m in e.value.recusados] == [protocolo(n) for n in TAB]
    assert TAB_NAO_CADASTRADO in str(e.value)


def test_a_mensagem_geral_sem_titulo_continua_derrubando_tudo():
    """Mensagem do arquivo (fora de `<titulo>`, sem protocolo) com recusa:
    CraRecusou, mesmo com títulos aceitos ao lado."""
    geral = ("<mensagem><codigo>2292</codigo>"
             "<descricao>Campos inválidos ou não informados.</descricao></mensagem>")
    with pytest.raises(API.CraRecusou) as e:
        CC.interpretar_resposta(CABECALHO + geral)
    assert e.value.codigo == "2292" and not getattr(e.value, "por_titulo", False)
    com_titulos = resposta([("001", [bloco_do_banco(1)])]).replace(
        "</custas_titulo>", geral + "</custas_titulo>")
    with pytest.raises(API.CraRecusou) as e:
        CC.interpretar_resposta(com_titulos)
    assert e.value.codigo == "2292" and not getattr(e.value, "por_titulo", False)


def test_titulo_sem_protocolo_na_resposta_nao_se_casa_com_nenhum():
    """O `<titulo>` sem protocolo não se atribui a título nenhum: nem aceito,
    nem retido; só aparece na frase."""
    sem = bloco_do_tab(904).replace(f"<protocolo>{protocolo(904)}</protocolo>", "")
    lido = CC.interpretar_resposta(resposta([("001", [bloco_do_banco(1)]),
                                             ("TAB", [sem])]))
    assert lido["protocolos_aceitos"] == {protocolo(1)}
    assert lido["recusados"] == []
    assert len(lido["recusas"]) == 1 and "sem protocolo" in lido["recusas"][0]
    aceito_sem = bloco_do_banco(2).replace(f"<protocolo>{protocolo(2)}</protocolo>", "")
    lido = CC.interpretar_resposta(resposta([("001", [bloco_do_banco(1), aceito_sem])]))
    assert lido["protocolos_aceitos"] == {protocolo(1)}


# ------------------------------------------------------------------ o envio e a rotina


def test_303_aceitos_e_3_recusados_gravam_os_303_e_a_rodada_e_aviso(monkeypatch, credencial):
    import identidade_do_robo  # noqa: F401 — a auditoria do robô o usa
    con = banco()
    do_banco = titulos(con, BANCO, "001")
    do_tab = titulos(con, TAB, "TAB")
    chamadas = []
    monkeypatch.setattr(API, "enviar_custas_titulo",
                        lambda nome, xml, *a, **k: chamadas.append(xml) or resposta_303_e_3())
    ctx = _Ctx(con)
    r = CC.rodar(ctx)
    assert r["situacao"] == "AVISO", r
    assert r["acoes"][0]["titulos"] == 306 and r["acoes"][0]["informados"] == 303
    for n in TAB:
        assert protocolo(n) in r["relato"]
    assert TAB_NAO_CADASTRADO in r["relato"] and "retidos" in r["relato"]
    assert informados(con) == set(do_banco.values())
    presos = retidos(con)
    assert set(presos) == set(do_tab.values())
    assert {p["codigo"] for p in presos.values()} == {"2324"}
    assert {p["apresentante_codigo"] for p in presos.values()} == {"TAB"}
    linha = con.execute("SELECT * FROM pt_cra_custas_envios").fetchone()
    assert linha["enviado_em"] and linha["codigo"] == "2318"
    assert "2324" in linha["erro"]

    # A RODADA SEGUINTE NÃO MANDA O 2324 DE NOVO: nada a enviar, e o AVISO
    # continua dizendo quais estão retidos e por quê.
    segunda = CC.rodar(ctx)
    assert len(chamadas) == 1, "o 2324 não volta à CRA"
    assert segunda["situacao"] == "AVISO" and segunda["acoes"] == []
    assert protocolo(901) in segunda["relato"] and "2324" in segunda["relato"]
    with ctx.db.connect() as c:
        p = CC.pendentes(c, hoje=HOJE.isoformat())
    assert p["itens"] == [] and len(p["retidos"]) == 3 and p["em_dia"] == 303


def test_so_2324_nada_e_gravado_e_os_tres_ficam_retidos(monkeypatch, credencial):
    con = banco()
    do_tab = titulos(con, TAB, "TAB")
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: resposta([("TAB", [bloco_do_tab(n) for n in TAB])]))
    with pytest.raises(API.CraRecusou):
        CC.enviar(transacao_de(con), hoje=HOJE)
    assert informados(con) == set(), "nada se dá por informado"
    linha = con.execute("SELECT * FROM pt_cra_custas_envios").fetchone()
    assert linha["codigo"] == "2324" and not linha["enviado_em"]
    assert TAB_NAO_CADASTRADO in linha["erro"]
    assert set(retidos(con)) == set(do_tab.values())


def test_so_2324_pela_rotina_e_aviso_com_o_motivo_e_nao_repete(monkeypatch, credencial):
    """Escolha: AVISO, e não ERRO. A rodada correu, a CRA disse por que não,
    título a título, e o 2324 já ficou retido — não há o que a TI conserte na
    rotina; há o que o cartório resolva no cadastro do apresentante."""
    con = banco()
    titulos(con, TAB, "TAB")
    chamadas = []
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: chamadas.append(1) or resposta([("TAB", [bloco_do_tab(n) for n in TAB])]))
    r = CC.rodar(_Ctx(con))
    assert r["situacao"] == "AVISO", r
    assert "nada foi gravado" in r["relato"] and TAB_NAO_CADASTRADO in r["relato"]
    assert protocolo(902) in r["relato"]
    assert r["achados"][0]["retidos_agora"] == 3
    assert informados(con) == set()
    segunda = CC.rodar(_Ctx(con))
    assert len(chamadas) == 1 and segunda["situacao"] == "AVISO"
    assert "retido" in segunda["relato"]


def test_a_recusa_geral_na_rotina_continua_erro_e_nao_retem(monkeypatch, credencial):
    con = banco()
    titulos(con, TAB, "TAB")
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: (CABECALHO + "<mensagem><codigo>2324</codigo>"
                         f"<descricao>{TAB_NAO_CADASTRADO}</descricao></mensagem>"))
    r = CC.rodar(_Ctx(con))
    assert r["situacao"] == "ERRO", r
    assert retidos(con) == {}, "sem título na resposta, não se retém nenhum"


def test_outra_recusa_por_titulo_nao_retem_e_vai_de_novo(monkeypatch, credencial):
    """Só o 2324 retém. O 2196 por título fica pendente, como antes."""
    con = banco()
    ids = titulos(con, [1, 2], "001")
    chamadas = []

    def falso(nome, xml, *a, **k):
        chamadas.append(xml)
        return resposta([("001", [bloco_do_banco(1),
                                  bloco_do_banco(2, "2196", "Título não encontrado.")])])

    monkeypatch.setattr(API, "enviar_custas_titulo", falso)
    r = CC.enviar(transacao_de(con), hoje=HOJE)
    assert r["informados"] == 1 and informados(con) == {ids[1]}
    assert retidos(con) == {}
    assert [c["retido"] for c in r["recusados"]] == [False]
    CC.enviar(transacao_de(con), hoje=HOJE)
    assert len(chamadas) == 2 and protocolo(2) in chamadas[1]
    assert protocolo(1) not in chamadas[1]


def test_protocolo_que_nao_estava_no_envio_nao_grava_nada(monkeypatch, credencial):
    con = banco()
    ids = titulos(con, [1], "001")
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: resposta([("001", [bloco_do_banco(1), bloco_do_banco(555)]),
                                  ("TAB", [bloco_do_tab(901)])]))
    r = CC.enviar(transacao_de(con), hoje=HOJE)
    assert r["informados"] == 1 and informados(con) == {ids[1]}
    assert retidos(con) == {}, "o 2324 de um protocolo de fora não retém nada"
    assert r["recusados"] == []


def test_o_retido_volta_se_mudar_o_apresentante_ou_for_liberado(monkeypatch, credencial):
    con = banco()
    do_tab = titulos(con, TAB, "TAB")
    respostas = [resposta([("TAB", [bloco_do_tab(n) for n in TAB])])]
    enviados = []
    monkeypatch.setattr(API, "enviar_custas_titulo",
                        lambda nome, xml, *a, **k: enviados.append(xml) or respostas[-1])
    with pytest.raises(API.CraRecusou):
        CC.enviar(transacao_de(con), hoje=HOJE)
    assert not CC.enviar(transacao_de(con), hoje=HOJE)["enviado"]

    # O apresentante do título mudou (cadastro corrigido): ele volta sozinho.
    con.execute("UPDATE pt_titulos SET apresentante_codigo='237' WHERE id=?",
                (do_tab[901],))
    con.commit()
    # Liberado à mão: volta também, e a linha fica com quem liberou.
    assert CC.liberar_retido(con, do_tab[902], usuario="OFICIAL")
    assert not CC.liberar_retido(con, do_tab[902], usuario="OFICIAL")
    con.commit()
    respostas.append(resposta([("237", [bloco_do_banco(901)]),
                               ("TAB", [bloco_do_tab(902)])]))
    r = CC.enviar(transacao_de(con), hoje=HOJE)
    assert r["titulos"] == 2 and r["informados"] == 1
    assert protocolo(903) not in enviados[-1], "o que segue retido não vai"
    presos = retidos(con)
    # 902 recusado de novo: retido outra vez, sem a marca de liberado.
    assert presos[do_tab[902]]["liberado_em"] is None
    assert informados(con) == {do_tab[901]}


# ------------------------------------------------------------------ revisão do #687


def test_varias_mensagens_no_mesmo_titulo_vale_a_recusa():
    """Com mais de uma `<mensagem>` no `<titulo>`, vale a primeira RECUSA —
    não a primeira mensagem. Gravar uma custa que a CRA não aceitou seria o
    pior erro possível aqui."""
    dupla = bloco_do_banco(1).replace(
        "</mensagem></titulo>",
        "</mensagem><mensagem><codigo>2324</codigo>"
        f"<descricao>{TAB_NAO_CADASTRADO}</descricao></mensagem></titulo>")
    lido = CC.interpretar_resposta(resposta([("001", [dupla, bloco_do_banco(2)])]))
    assert lido["protocolos_aceitos"] == {protocolo(2)}
    assert [(m["protocolo"], m["codigo"]) for m in lido["recusados"]] == [
        (protocolo(1), "2324")]
    invertida = bloco_do_banco(3, "2292", "Campos inválidos.").replace(
        "</mensagem></titulo>",
        f"</mensagem><mensagem><codigo>2318</codigo><descricao>{ATUALIZADAS}"
        "</descricao></mensagem></titulo>")
    lido = CC.interpretar_resposta(resposta([("001", [invertida, bloco_do_banco(2)])]))
    assert lido["protocolos_aceitos"] == {protocolo(2)}
    assert [m["codigo"] for m in lido["recusados"]] == ["2292"]


def dois_do_mesmo_protocolo(con, n: int) -> list[int]:
    """Dois títulos do mesmo protocolo (um por devedor), como no acervo."""
    ids = []
    for devedor in (1, 2):
        cur = con.execute(
            """INSERT INTO pt_titulos(especie, numero_titulo, nosso_numero,
                   valor_centavos, saldo_centavos, situacao, protocolo,
                   apresentante_codigo, origem, criado_em)
               VALUES ('DMI',?,?,10000,10000,'APONTADO',?,'TAB','CRA',?)""",
            (f"DM-{n}", f"{n:015d}", protocolo(n), AGORA))
        tid = int(cur.lastrowid)
        con.execute(
            "INSERT INTO pt_devedores(titulo_id, nome, documento_numero) VALUES (?,?,?)",
            (tid, f"DEVEDOR EXEMPLO {devedor}", "000.000.000-00"))
        ids.append(tid)
    con.commit()
    return ids


def test_protocolo_repetido_aceito_e_recusado_a_recusa_vence(monkeypatch, credencial):
    lido = CC.interpretar_resposta(resposta([
        ("001", [bloco_do_banco(1)]),
        ("TAB", [bloco_do_tab(901, "2318", ATUALIZADAS), bloco_do_tab(901)])]))
    assert lido["protocolos_aceitos"] == {protocolo(1)}
    assert [m["protocolo"] for m in lido["recusados"]] == [protocolo(901)]

    con = banco()
    um = titulos(con, [1], "001")
    par = dois_do_mesmo_protocolo(con, 901)
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: resposta([
            ("001", [bloco_do_banco(1)]),
            ("TAB", [bloco_do_tab(901, "2318", ATUALIZADAS), bloco_do_tab(901)])]))
    r = CC.enviar(transacao_de(con), hoje=HOJE)
    assert informados(con) == {um[1]}, "nenhum dos dois do protocolo recusado"
    assert set(retidos(con)) == set(par), "o 2324 retém os dois"
    assert r["informados"] == 1


def test_protocolo_repetido_com_recusa_que_nao_retem_fica_pendente(monkeypatch, credencial):
    con = banco()
    um = titulos(con, [1], "001")
    par = dois_do_mesmo_protocolo(con, 901)
    chamadas = []

    def falso(nome, xml, *a, **k):
        chamadas.append(xml)
        return resposta([
            ("001", [bloco_do_banco(1)]),
            ("TAB", [bloco_do_tab(901, "2196", "Título não encontrado."),
                     bloco_do_tab(901, "2318", ATUALIZADAS)])])

    monkeypatch.setattr(API, "enviar_custas_titulo", falso)
    CC.enviar(transacao_de(con), hoje=HOJE)
    assert informados(con) == {um[1]} and retidos(con) == {}
    CC.enviar(transacao_de(con), hoje=HOJE)
    assert len(chamadas) == 2 and protocolo(901) in chamadas[1]
    assert {i["titulo_id"] for i in CC.pendentes(con, hoje=HOJE.isoformat())["itens"]} == set(par)


def test_todos_recusados_com_codigo_que_nao_retem_e_erro(monkeypatch, credencial):
    con = banco()
    titulos(con, [1, 2], "001")
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: resposta([("001", [bloco_do_banco(n, "2292", "Campos inválidos.")
                                           for n in (1, 2)])]))
    r = CC.rodar(_Ctx(con))
    assert r["situacao"] == "ERRO", r
    assert "2292" in r["relato"] and protocolo(1) in r["relato"]
    assert retidos(con) == {} and informados(con) == set()


def test_todos_recusados_misturando_2324_e_outro_codigo_e_erro(monkeypatch, credencial):
    con = banco()
    titulos(con, [1], "001")
    do_tab = titulos(con, [901], "TAB")
    monkeypatch.setattr(
        API, "enviar_custas_titulo",
        lambda *a, **k: resposta([("001", [bloco_do_banco(1, "9999", "Código de exemplo.")]),
                                  ("TAB", [bloco_do_tab(901)])]))
    r = CC.rodar(_Ctx(con))
    assert r["situacao"] == "ERRO", r
    assert set(retidos(con)) == {do_tab[901]}, "o 2324 retém mesmo na rodada em ERRO"


def test_aceitos_sem_protocolo_legivel_e_erro_e_nao_diz_que_recusou(monkeypatch, credencial):
    """Todos 2318, mas sem protocolo legível: nada se grava (seguro), a rodada
    é ERRO, e a frase não diz que a CRA recusou."""
    con = banco()
    titulos(con, [1, 2], "001")
    sem = [bloco_do_banco(n).replace(f"<protocolo>{protocolo(n)}</protocolo>", "")
           for n in (1, 2)]
    monkeypatch.setattr(API, "enviar_custas_titulo",
                        lambda *a, **k: resposta([("001", sem)]))
    with pytest.raises(API.CraRecusou) as e:
        CC.enviar(transacao_de(con), hoje=HOJE)
    assert "recusou" not in str(e.value) and "protocolo" in str(e.value)
    r = CC.rodar(_Ctx(con))
    assert r["situacao"] == "ERRO", r
    assert "recusou todos" not in r["relato"] and "Nenhum título" in r["relato"]
    assert informados(con) == set() and retidos(con) == {}


def test_titulo_do_envio_sem_resposta_deixa_a_rodada_em_aviso(monkeypatch, credencial):
    con = banco()
    ids = titulos(con, [1, 2], "001")
    monkeypatch.setattr(API, "enviar_custas_titulo",
                        lambda *a, **k: resposta([("001", [bloco_do_banco(1)])]))
    r = CC.rodar(_Ctx(con))
    assert r["situacao"] == "AVISO", r
    assert "1 título(s) sem resposta" in r["relato"]
    assert informados(con) == {ids[1]}


def test_o_filtro_com_titulo_retido_diz_que_esta_retido(monkeypatch, credencial):
    con = banco()
    do_tab = titulos(con, TAB, "TAB")
    monkeypatch.setattr(API, "enviar_custas_titulo",
                        lambda *a, **k: resposta([("TAB", [bloco_do_tab(n) for n in TAB])]))
    with pytest.raises(API.CraRecusou):
        CC.enviar(transacao_de(con), hoje=HOJE)
    alvo = do_tab[902]
    p = CC.rodada(con, hoje=HOJE.isoformat(), so_titulos=str(alvo))
    assert [r["titulo_id"] for r in p["filtro_retidos"]] == [alvo]
    assert p["filtro_sem_pendencia"] == []
    r = CC.enviar(transacao_de(con), hoje=HOJE, so_titulos=str(alvo))
    assert not r["enviado"]
    assert "Retido" in r["motivo"] and "2324" in r["motivo"]
    assert protocolo(902) in r["motivo"] and "liber" in r["motivo"]
    assert "recusado em" in r["motivo"]


def test_a_tela_com_filtro_de_titulo_retido_diz_codigo_data_e_como_liberar(cg_casa, monkeypatch):
    from test_cra21_web import _sessao
    s = _sessao(cg_casa)
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)
    retido = {"titulo_id": 77, "protocolo": protocolo(901), "numero_titulo": "DM",
              "situacao": "APONTADO", "codigo": "2324",
              "motivo": f"2324 {TAB_NAO_CADASTRADO}",
              "recusado_em": "2026-11-18T12:00:00", "recusado_dia": "18/11/2026",
              "envio_id": 1}
    monkeypatch.setattr(CC, "pendentes", lambda con, *, hoje: {
        "itens": [], "fora": [], "retidos": [retido], "vigencia": 1, "fim": "",
        "erro": None, "em_dia": 0})
    html = s["c"].get("/protesto/cra/api?custas_titulos=77").get_data(as_text=True)
    assert 'data-custas-filtro-retidos="1"' in html
    assert "2324" in html and "18/11/2026" in html and "libere" in html
    assert "Do filtro, sem custa a informar" not in html
