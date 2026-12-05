"""O protocolo misto paga o selo pelo ITEM, e não pela atribuição (T046, 03/12/2026).

Na casa, um só protocolo reúne todos os atos e certidões do serviço, de
qualquer atribuição: o protocolo de NOTAS da escritura leva também as
certidões do RI (16.24.4) e as folhas acrescidas (16.24.4.1), pagas. Na tela
da certidão do RI esse protocolo era recusado com «atribuição incompatível
(NOTAS; este ato aceita RI)», mesmo com o item pago e com saldo.

Decisão do titular, 03/12/2026 («Aprovo»):
    - o que decide é o item pago, e não a atribuição do protocolo: tendo o
      item pedido (código exato ou família, como «14.*») com saldo, ele serve;
    - continuam fora o encerrado, o sem item do grupo pedido e o sem saldo;
    - a atribuição aparece só como informação na tela («protocolo de NOTAS»).

O QUE ESTES TESTES PROTEGEM
    - o protocolo de NOTAS com o 16.24.4 pago e com saldo é candidato da
      certidão do RI, a cobertura o aceita e a unidade sai do item dele;
    - a família («14.*») num protocolo de outra atribuição também serve;
    - o protocolo de outra atribuição sem o item fica fora com «sem item do
      grupo pedido»; o encerrado e o sem saldo continuam fora;
    - o protocolo de firma aberto como RI (#84) fica fora da certidão do RI
      por «sem item do grupo pedido», e serve à firma pelo item que tem;
    - a tela diz a atribuição como informação, sem aviso de erro.

Dados fictícios, como em todo teste desta casa.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "tests"))

import ato_selado as AS                         # noqa: E402
import caixa_protocolo as CXP                   # noqa: E402
import selo_sinal as SINAL                      # noqa: E402
from bd_nativo import banco as _banco           # noqa: E402
from test_selo_e_caixa import (                 # noqa: E402,F401
    AGORA, ESCREVENTE, _casa, _fechar_as_conexoes, _item, _ligar, _protocolo)

HOJE = AGORA[:10]
#: A certidão do RI de duas folhas: o 16.24.4 e uma folha acrescida.
CERTIDAO_DO_RI = [("16.24.4", 1), ("16.24.4.1", 1)]


def _escritura_com_as_certidoes(con) -> dict:
    """O protocolo de NOTAS do caso: a escritura, três certidões 16.24.4 e
    cinco folhas 16.24.4.1, tudo pago."""
    p = _protocolo(con, atribuicao="NOTAS")
    _item(con, p["protocolo_id"], codigo="13.1", quitado=1)
    p["certidao"] = _item(con, p["protocolo_id"], codigo="16.24.4", quitado=1,
                          quantidade=3)
    p["folhas"] = _item(con, p["protocolo_id"], codigo="16.24.4.1", quitado=1,
                        quantidade=5)
    return p


def _linha_do_protocolo(con, protocolo_id) -> dict:
    return dict(_banco(con).um("SELECT * FROM cx_protocolos WHERE id = %s",
                               (protocolo_id,)))


def _itens(con, protocolo_id) -> list[dict]:
    return [dict(r) for r in _banco(con).ler(
        "SELECT * FROM cx_protocolo_atos WHERE protocolo_id = %s ORDER BY id",
        (protocolo_id,))]


def _usadas(con, item_id) -> int:
    return int(_banco(con).valor(
        "SELECT coalesce(quantidade_usada, 0) FROM cx_protocolo_atos WHERE id = %s",
        (item_id,)) or 0)


def _atender(con, protocolo):
    CXP.atender(con, usuario=ESCREVENTE, protocolo=protocolo["numero"], agora=AGORA)
    con.commit()


# ---------------------------------------- o protocolo de NOTAS na certidão do RI


def test_protocolo_de_notas_com_o_16_24_4_pago_serve_na_certidao_do_ri():
    con = _casa()
    p = _escritura_com_as_certidoes(con)
    lista = AS.candidatos_do_ato(con, tabela="ri_certidoes",
                                 pedidos=CERTIDAO_DO_RI, hoje=HOJE)
    assert [c["protocolo_id"] for c in lista] == [p["protocolo_id"]]
    [c] = lista
    assert c["cobre_tudo"] is True and c["faltam"] == []
    assert c["selecionavel"] is True and c["motivo"] is None
    assert c["atribuicao"] == "NOTAS" and c["outra_atribuicao"] == "NOTAS"
    assert CXP.motivo_de_ficar_fora(
        _linha_do_protocolo(con, p["protocolo_id"]), _itens(con, p["protocolo_id"]),
        CERTIDAO_DO_RI, AS.atribuicoes_do_ato("ri_certidoes")) is None


def test_o_protocolo_de_notas_em_atendimento_e_escolha_e_nao_linha_de_fora():
    con = _casa()
    p = _escritura_com_as_certidoes(con)
    _atender(con, p)
    s = AS.seletor_do_ato(con, tabela="ri_certidoes", usuario=ESCREVENTE,
                          pedidos=CERTIDAO_DO_RI, hoje=HOJE)
    [c] = s["candidatos"]
    assert c["protocolo_id"] == p["protocolo_id"]
    assert c["selecionavel"] is True and c["pre_marcado"] is True
    assert c["outra_atribuicao"] == "NOTAS"


def test_a_cobertura_aceita_o_protocolo_de_notas_e_gasta_o_item_dele():
    """Não basta a lista: o selo da certidão e o da folha acrescida saem
    cobertos pelos itens do protocolo de NOTAS, e a unidade sai deles."""
    con = _casa()
    p = _escritura_com_as_certidoes(con)
    AS.escolher_protocolo_do_selo(con, usuario=ESCREVENTE,
                                  protocolo=str(p["protocolo_id"]), agora=AGORA)
    con.commit()
    certidao = AS.cobrir_o_selo(
        con, tabela="ri_certidoes", ato_id=1, referencia="ri_certidoes:1",
        dados={"ato": {"codigo": "16.24.4"}}, usuario=ESCREVENTE, agora=AGORA)
    assert certidao["coberto"] is True, certidao
    assert certidao["reserva"]["item_id"] == p["certidao"]
    folha = AS.cobrir_o_selo(
        con, tabela="ri_certidoes", ato_id=2, referencia="ri_certidoes:2",
        dados={"ato": {"codigo": "16.24.4.1"}, "quantidade": 1},
        usuario=ESCREVENTE, agora=AGORA)
    assert folha["coberto"] is True, folha
    assert folha["reserva"]["item_id"] == p["folhas"]
    assert _usadas(con, p["certidao"]) == 1 and _usadas(con, p["folhas"]) == 1


def test_o_sinal_fica_verde_e_diz_a_atribuicao_so_como_informacao():
    con = _casa()
    p = _escritura_com_as_certidoes(con)
    s = SINAL.sinal_da_cobertura(con, tabela="ri_certidoes", usuario=ESCREVENTE,
                                 pedidos=[("16.24.4", 1)],
                                 protocolo_id=p["protocolo_id"])
    texto = " ".join(s["linhas"])
    assert s["cor"] == SINAL.VERDE, texto
    assert "Protocolo de NOTAS" in texto
    assert "não serve" not in texto and "incompat" not in texto


def test_a_tela_mostra_protocolo_de_notas_sem_aviso():
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(str(RAIZ / "templates")))
    macro = env.get_template("_protocolo_do_selo.html").module.protocolo_do_selo
    c = {"protocolo_id": 7, "numero": "2099.12.10", "interessado": "CLIENTE DE EXEMPLO",
         "itens": [{"codigo": "16.24.4", "saldo": 3, "pago": True}],
         "cobre_tudo": True, "faltam": [], "pre_marcado": False,
         "selecionavel": True, "motivo": None, "atribuicao": "NOTAS",
         "outra_atribuicao": "NOTAS"}
    html = str(macro([c], [("16.24.4", 1)]))
    assert "protocolo de NOTAS" in html
    assert 'type="radio"' in html and 'value="7"' in html
    assert "não dá para escolher" not in html and "incompat" not in html
    do_ato = dict(c, protocolo_id=8, atribuicao="RI", outra_atribuicao=None)
    assert "protocolo de" not in str(macro([do_ato], [("16.24.4", 1)]))


# ------------------------------------------- a família, noutra atribuição


def test_familia_do_grupo_num_protocolo_de_outra_atribuicao_serve():
    con = _casa()
    ri = _protocolo(con, atribuicao="RI")
    _item(con, ri["protocolo_id"], codigo="16.24.4", quitado=1)
    _item(con, ri["protocolo_id"], codigo="14.5.1", quitado=1)
    lista = AS.candidatos_do_ato(con, tabela="rc_certidoes",
                                 pedidos=[("14.*", 1)], hoje=HOJE)
    assert [c["protocolo_id"] for c in lista] == [ri["protocolo_id"]]
    assert lista[0]["cobre_tudo"] is True and lista[0]["outra_atribuicao"] == "RI"
    # A tela que ainda não sabe o item (a habilitação) pede a família da
    # atribuição dela, e o protocolo do RI com o 14.5.1 pago entra.
    s = AS.seletor_do_ato(con, tabela="hc_habilitacoes", usuario=ESCREVENTE,
                          hoje=HOJE)
    [c] = s["candidatos"]
    assert c["protocolo_id"] == ri["protocolo_id"] and c["selecionavel"] is True
    assert CXP.motivo_de_ficar_fora(
        _linha_do_protocolo(con, ri["protocolo_id"]), _itens(con, ri["protocolo_id"]),
        [("14.*", 1)], AS.atribuicoes_do_ato("rc_certidoes")) is None


# ------------------------------------------------------- o que fica fora


def test_outra_atribuicao_sem_o_item_fica_fora_sem_item_do_grupo_pedido():
    con = _casa()
    protesto = _protocolo(con, atribuicao="PROTESTO")
    _item(con, protesto["protocolo_id"], codigo="17.2", quitado=1)
    _atender(con, protesto)
    assert AS.candidatos_do_ato(con, tabela="ri_certidoes",
                                pedidos=CERTIDAO_DO_RI, hoje=HOJE) == []
    s = AS.seletor_do_ato(con, tabela="ri_certidoes", usuario=ESCREVENTE,
                          pedidos=CERTIDAO_DO_RI, hoje=HOJE)
    [fora] = s["candidatos"]
    assert fora["protocolo_id"] == protesto["protocolo_id"]
    assert fora["selecionavel"] is False
    assert fora["motivo"] == "sem item do grupo pedido"
    sinal = SINAL.sinal_da_cobertura(con, tabela="ri_certidoes", usuario=ESCREVENTE,
                                     pedidos=[("16.24.4", 1)])
    assert sinal["cor"] == SINAL.VERMELHO
    assert "não serve para este ato: sem item do grupo pedido" in " ".join(sinal["linhas"])


def test_protocolo_encerrado_fica_fora_mesmo_com_o_item_pago():
    con = _casa()
    p = _escritura_com_as_certidoes(con)
    _banco(con).escrever("UPDATE cx_protocolos SET situacao='ENTREGUE' WHERE id=%s",
                         (p["protocolo_id"],))
    con.commit()
    assert AS.candidatos_do_ato(con, tabela="ri_certidoes",
                                pedidos=CERTIDAO_DO_RI, hoje=HOJE) == []
    assert CXP.motivo_de_ficar_fora(
        _linha_do_protocolo(con, p["protocolo_id"]), _itens(con, p["protocolo_id"]),
        CERTIDAO_DO_RI, AS.atribuicoes_do_ato("ri_certidoes")) == "encerrado (Entregue)"


def test_protocolo_sem_saldo_do_item_fica_fora():
    con = _casa()
    p = _protocolo(con, atribuicao="NOTAS")
    gasto = _item(con, p["protocolo_id"], codigo="16.24.4", quitado=1)
    _ligar(con, gasto, ato_id=9, tabela="ri_certidoes")
    assert AS.candidatos_do_ato(con, tabela="ri_certidoes",
                                pedidos=[("16.24.4", 1)], hoje=HOJE) == []
    assert CXP.motivo_de_ficar_fora(
        _linha_do_protocolo(con, p["protocolo_id"]), _itens(con, p["protocolo_id"]),
        [("16.24.4", 1)], AS.atribuicoes_do_ato("ri_certidoes")) == "sem saldo do item"


# ---------------------------------------------- o caso do #84, pelo item


def test_firma_aberta_como_ri_fica_fora_da_certidao_do_ri_e_serve_a_firma():
    """O #84: o protocolo de firma aberto como RI. Na certidão do RI ele não
    tem o item do grupo pedido e continua fora — o protocolo errado não vira
    escolha só porque a atribuição bate. Na firma, o item pago decide."""
    con = _casa()
    firma = _protocolo(con, atribuicao="RI")
    _item(con, firma["protocolo_id"], codigo="13.17.2", quitado=1)
    _atender(con, firma)
    assert AS.candidatos_do_ato(con, tabela="ri_certidoes",
                                pedidos=CERTIDAO_DO_RI, hoje=HOJE) == []
    s = AS.seletor_do_ato(con, tabela="ri_certidoes", usuario=ESCREVENTE,
                          pedidos=CERTIDAO_DO_RI, hoje=HOJE)
    [fora] = s["candidatos"]
    assert fora["selecionavel"] is False
    assert fora["motivo"] == "sem item do grupo pedido"
    na_firma = AS.candidatos_do_ato(con, tabela="nt_reconhecimentos",
                                    pedidos=[("13.17.2", 1)],
                                    pre_marcar_protocolo_id=firma["protocolo_id"],
                                    hoje=HOJE)
    assert [c["protocolo_id"] for c in na_firma] == [firma["protocolo_id"]]
    assert na_firma[0]["outra_atribuicao"] == "RI"


def test_a_atribuicao_do_ato_vem_primeiro_entre_os_que_cobrem():
    """A ordem continua dando a frente ao protocolo da atribuição do ato; o de
    outra que cobre vem depois, e antes do que não cobre."""
    con = _casa()
    misto = _escritura_com_as_certidoes(con)
    do_ri = _protocolo(con, atribuicao="RI")
    _item(con, do_ri["protocolo_id"], codigo="16.24.4", quitado=1)
    curto = _protocolo(con, atribuicao="RI")
    _item(con, curto["protocolo_id"], codigo="16.24.4", quitado=0)
    lista = AS.candidatos_do_ato(con, tabela="ri_certidoes",
                                 pedidos=[("16.24.4", 1)], hoje=HOJE)
    assert [c["protocolo_id"] for c in lista] == [
        do_ri["protocolo_id"], misto["protocolo_id"], curto["protocolo_id"]]
    assert CXP.outra_atribuicao("notas", {"RI"}) == "NOTAS"
    assert CXP.outra_atribuicao("RI", {"RI"}) is None
    assert CXP.outra_atribuicao("", {"RI"}) is None
    assert CXP.outra_atribuicao("NOTAS", None) is None
