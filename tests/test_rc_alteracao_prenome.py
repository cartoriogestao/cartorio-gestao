"""A alteração de prenome a pedido e as comunicações que ela deve (RC015, 06/12/2026).

    «vamos resolver o procedimento para essas omissoes nao acontecerem mais»
     — o titular, depois do relatório RC015 (nove alterações, nenhuma das 45
       comunicações devidas com rastro no sistema)

O QUE ESTES TESTES GUARDAM (dados fictícios)
    - teor de alteração de prenome com outra natureza não se lança, salvo a
      declaração de que não é a pedido;
    - a averbação do art. 56 exige os dados do art. 515-F (RG, CPF, título e
      passaporte, ou a declaração de que não tem) e que o teor os traga;
    - lançada, nascem as comunicações devidas: pendentes na ficha, na lista e
      no painel das comunicações; a do passaporte se dispensa sozinha quando a
      pessoa declarou não ter;
    - o art. 56 só se faz uma vez;
    - a de prenome e gênero muda o sexo do registrado e não se publica;
    - o envio só se registra com meio, data e protocolo ou comprovante; a
      dispensa, com motivo;
    - o ofício sai por órgão, pelo papel da casa;
    - a averbação antiga se marca pela ficha, e as comunicações dela aparecem.
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import rc_alteracao_prenome as ALT  # noqa: E402
import rc_obrigacoes as OB  # noqa: E402
from bd_nativo import banco  # noqa: E402
from test_fluxo_rcpn import (FOLHAS, _avisos, _form_nascimento,  # noqa: E402,F401
                             _lavrar, _post, _um, balcao)

CPF = "111.444.777-35"          # CPF de exemplo, válido no dígito, de ninguém
RG = "0000001 SSP/MA"
TITULO = "0000 0000 0000"

TEOR_ART56 = ("Em virtude de requerimento do próprio registrado, faço constar o "
              "prenome do registrado como sendo LUANA EXEMPLO DOS SANTOS, em "
              "substituição ao anteriormente adotado, PEDRO EXEMPLO DOS SANTOS, "
              f"RG {RG}, CPF {CPF}, título de eleitor {TITULO}, declarando não "
              "possuir passaporte (LRP art. 56).")

GRATUITO = {"ato_gratuito": "1", "gratuidade_codigo": "HIPOSSUFICIENCIA",
            "motivo_gratuidade": "declaração de hipossuficiência assinada"}


def _assento(balcao) -> int:
    assento, _ato, _ = _lavrar(balcao, "NASCIMENTO", _form_nascimento(),
                               folha=FOLHAS[0])
    return int(assento["id"])


def _averbar(balcao, assento_id: int, **campos):
    dados = {"tipo": "AVERBACAO", **GRATUITO, **campos}
    return _post(balcao, f"/rcpn/{assento_id}/averbar",
                 f"/rcpn/{assento_id}/lancar", **dados)


def _art56(balcao, assento_id: int, **mais):
    campos = {"teor": TEOR_ART56, "natureza_averbacao": "prenome_art56",
              "novo_nome": "LUANA EXEMPLO DOS SANTOS", "alt_rg": RG,
              "alt_cpf": CPF, "alt_titulo": TITULO, "alt_sem_passaporte": "1"}
    campos.update(mais)
    return _averbar(balcao, assento_id, **campos)


def _averbacoes(balcao, assento_id: int) -> list[dict]:
    with balcao["db"].connect() as con:
        return banco(con).ler("SELECT * FROM rc_atos WHERE assento_id = %s AND "
                              "tipo = 'AVERBACAO' ORDER BY id", (assento_id,))


# ------------------------------------------------------- reconhecer o teor


def test_reconhece_o_teor_das_alteracoes_a_pedido():
    for teor in (TEOR_ART56,
                 "AV.02 - ALTERAÇÃO EXTRAJUDICIAL DE PRENOME/NOME: a registrada "
                 "passa a adotar o nome MARIA EXEMPLO",
                 "averbação de alteração de prenome e gênero, CNN art. 516",
                 "nos termos do Provimento 149, art. 515-F, faço constar"):
        assert ALT.parece_alteracao_de_prenome(teor), teor


def test_nao_confunde_com_casamento_nem_retificacao_do_sexo():
    for teor in ("Averbação de divórcio: a divorciada voltou a usar o nome de "
                 "solteira; alteração do nome da cônjuge.",
                 "Retificação do sexo: faço constar o sexo correto, por erro de "
                 "grafia, nos termos do art. 110 da LRP.",
                 "Inclusão de CPF (art. 347)."):
        assert not ALT.parece_alteracao_de_prenome(teor), teor


# ---------------------------------------------- a trava no lançamento


def test_teor_de_prenome_com_outra_natureza_nao_se_lanca(balcao):
    assento_id = _assento(balcao)
    r = _averbar(balcao, assento_id, teor=TEOR_ART56, natureza_averbacao="outra")
    assert "natureza" in _avisos(r.get_data(as_text=True))
    assert _averbacoes(balcao, assento_id) == []
    # Com a declaração de que não é a pedido, passa — e não gera comunicação.
    _averbar(balcao, assento_id, teor=TEOR_ART56, natureza_averbacao="outra",
             nao_e_prenome_a_pedido="1")
    assert len(_averbacoes(balcao, assento_id)) == 1
    assert _um(balcao, "SELECT count(*) AS n FROM rc_alteracoes_prenome")["n"] == 0


def test_o_art_56_exige_os_dados_do_515_f(balcao):
    assento_id = _assento(balcao)
    r = _art56(balcao, assento_id, alt_rg="", alt_sem_passaporte="")
    aviso = _avisos(r.get_data(as_text=True))
    assert "o RG" in aviso and "passaporte" in aviso
    assert _averbacoes(balcao, assento_id) == []
    # O número informado tem de estar no teor.
    r = _art56(balcao, assento_id, alt_passaporte="AB987654", alt_sem_passaporte="")
    assert "o passaporte" in _avisos(r.get_data(as_text=True))
    assert _averbacoes(balcao, assento_id) == []


def test_lancado_o_art_56_as_comunicacoes_ficam_pendentes(balcao):
    assento_id = _assento(balcao)
    r = _art56(balcao, assento_id)
    assert "comunicações aos órgãos" in _avisos(r.get_data(as_text=True))
    ato = _averbacoes(balcao, assento_id)[-1]
    assert ato["natureza"] == "prenome_art56" and ato["selo"]
    alt = _um(balcao, "SELECT * FROM rc_alteracoes_prenome WHERE ato_id = %s",
              (ato["id"],))
    assert alt["hipotese"] == ALT.ART56 and alt["cpf"] == CPF
    assert alt["nome_anterior"] == "PEDRO EXEMPLO DOS SANTOS"
    # O nome novo vai ao assento e ao registrado.
    assert _um(balcao, "SELECT nome FROM rc_assentos WHERE id = %s",
               (assento_id,))["nome"] == "LUANA EXEMPLO DOS SANTOS"
    # Seis destinos no art. 56; o passaporte saiu dispensado pela declaração.
    with balcao["db"].connect() as con:
        pend = ALT.pendentes(con, hoje="2026-12-06")
        assert ALT.quantas_pendentes(con) == 5
        painel = {x["chave"]: x for x in OB.painel(con)}
    assert {p["destino"] for p in pend} == {"IDENTIFICACAO", "RECEITA", "TSE",
                                           "PUBLICACAO", "ANOTACAO"}
    assert painel["ALTERACAO_PRENOME"]["quantas"] == 5
    assert painel["ALTERACAO_PRENOME"]["erro"] == ""
    c = balcao["cliente"]
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    assert 'id="alteracao-prenome"' in ficha and "5 comunicação(ões) pendente(s)" in ficha
    # E no quadro «o que espera» da ficha (rc_abas).
    assert "com 5 comunicação(ões) aos órgãos sem registro de envio" in ficha
    lista = c.get("/rcpn/alteracoes-prenome").get_data(as_text=True)
    assert lista.count("abrir a ficha") == 5


def test_o_art_56_so_se_faz_uma_vez(balcao):
    assento_id = _assento(balcao)
    _art56(balcao, assento_id)
    teor = TEOR_ART56.replace("LUANA EXEMPLO", "LUA EXEMPLO").replace(
        "PEDRO EXEMPLO", "LUANA EXEMPLO")
    r = _art56(balcao, assento_id, teor=teor, novo_nome="LUA EXEMPLO DOS SANTOS")
    assert "uma vez" in _avisos(r.get_data(as_text=True))
    assert len(_averbacoes(balcao, assento_id)) == 1


def test_prenome_e_genero_muda_o_sexo_e_nao_se_publica(balcao):
    assento_id = _assento(balcao)
    teor = ("Averbação de alteração de prenome e gênero, a pedido da pessoa "
            "registrada (CNN arts. 516 a 523): passa a chamar-se LUANA EXEMPLO "
            "DOS SANTOS, do gênero feminino.")
    _averbar(balcao, assento_id, teor=teor, natureza_averbacao="prenome_genero",
             novo_nome="LUANA EXEMPLO DOS SANTOS", alt_sexo_novo="F", alt_rg=RG,
             alt_cpf=CPF, alt_titulo=TITULO, alt_sem_passaporte="1")
    sexo = _um(balcao, "SELECT sexo FROM rc_pessoas WHERE assento_id = %s AND "
                       "papel = 'REGISTRADO'", (assento_id,))["sexo"]
    assert sexo == "F"
    with balcao["db"].connect() as con:
        destinos = {p["destino"] for p in ALT.pendentes(con)}
    assert "PUBLICACAO" not in destinos
    assert {"IDENTIFICACAO", "RECEITA", "TSE", "ANOTACAO"} == destinos


# ------------------------------------------------ registrar o envio


def _alteracao_id(balcao) -> int:
    return int(_um(balcao, "SELECT max(id) AS n FROM rc_alteracoes_prenome")["n"])


def test_o_envio_exige_meio_data_e_protocolo_ou_comprovante(balcao):
    assento_id = _assento(balcao)
    _art56(balcao, assento_id)
    alt_id = _alteracao_id(balcao)
    # O envio é do dia da averbação (o relógio da casa): data escrita à mão
    # ficava «anterior à averbação» no dia seguinte.
    dia = str(_averbacoes(balcao, assento_id)[-1]["data_ato"])[:10]
    with balcao["db"].transaction() as con:
        for erro, campos in (
                ("protocolo", {"meio": "CRC", "feita_em": dia}),
                ("futura", {"meio": "CRC", "feita_em": "2099-01-01",
                            "protocolo": "P-1"}),
                ("por onde", {"feita_em": dia, "protocolo": "P-1"})):
            try:
                ALT.registrar_envio(con, alt_id, "RECEITA", situacao=ALT.FEITA,
                                    agora=f"{dia}T10:00", **campos)
            except ALT.AlteracaoError as e:
                assert erro in str(e)
            else:
                raise AssertionError(f"aceitou sem {erro}")
        try:
            ALT.registrar_envio(con, alt_id, "RECEITA", situacao=ALT.DISPENSADA,
                                motivo="não", agora=f"{dia}T10:00")
        except ALT.AlteracaoError as e:
            assert "por que" in str(e)
        else:
            raise AssertionError("dispensou sem motivo")
    # Pela ficha, com o comprovante anexado.
    c = balcao["cliente"]
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', ficha).group(1)
    r = c.post(f"/rcpn/alteracao-prenome/{alt_id}/envio", data={
        "csrf_token": token, "destino": "RECEITA", "situacao": "FEITA",
        "meio": "CRC", "feita_em": dia,
        "comprovante": (io.BytesIO(b"%PDF-1.4 comprovante ficticio"), "rec.pdf")},
        content_type="multipart/form-data", follow_redirects=True)
    assert "registrada como feita" in _avisos(r.get_data(as_text=True))
    envio = _um(balcao, "SELECT * FROM rc_alteracao_prenome_envios WHERE "
                        "alteracao_id = %s AND destino = 'RECEITA'", (alt_id,))
    assert envio["situacao"] == "FEITA" and envio["anexo_id"]
    anexo = _um(balcao, "SELECT entity_type, entity_id FROM attachments WHERE id = %s",
                (envio["anexo_id"],))
    assert (anexo["entity_type"], int(anexo["entity_id"])) == (
        "rc_alteracao_prenome", assento_id)
    # Dispensa com motivo; e a mesma não se registra duas vezes.
    _post(balcao, f"/rcpn/{assento_id}", f"/rcpn/alteracao-prenome/{alt_id}/envio",
          destino="ANOTACAO", situacao="DISPENSADA",
          motivo="não há outro assento da pessoa em nenhuma serventia")
    r = _post(balcao, f"/rcpn/{assento_id}", f"/rcpn/alteracao-prenome/{alt_id}/envio",
              destino="ANOTACAO", situacao="DISPENSADA",
              motivo="não há outro assento da pessoa em nenhuma serventia")
    assert "já está registrada" in _avisos(r.get_data(as_text=True))
    with balcao["db"].connect() as con:
        assert ALT.quantas_pendentes(con) == 3


def test_o_oficio_sai_por_orgao_pelo_papel_da_casa(balcao):
    assento_id = _assento(balcao)
    _art56(balcao, assento_id)
    alt_id = _alteracao_id(balcao)
    c = balcao["cliente"]
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', ficha).group(1)
    # O NÚMERO SAI DA SÉRIE DA CASA (14/12/2026), e não do formulário: um por
    # destino, e reimprimir devolve o mesmo.
    r = c.post(f"/rcpn/alteracao-prenome/{alt_id}/oficio", data={
        "csrf_token": token, "destino": "TSE", "formato": "odt",
        "oficio_numero": "7/2026"})
    assert r.status_code == 200, _avisos(r.get_data(as_text=True))
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        xml = z.read("content.xml").decode("utf-8")
    serie = _ler_serie(balcao)
    assert [(x["origem"], x["origem_id"], x["destinatario"]) for x in serie] == [
        ("rc_alteracoes_prenome/TSE", alt_id, "Justiça Eleitoral (título de eleitor)")]
    numero = serie[0]["numero"]
    assert re.fullmatch(r"\d{3}/\d{4}", numero) and serie[0]["hash"]
    assert numero in xml and "7/2026" not in xml and "LUANA EXEMPLO DOS SANTOS" in xml
    de_novo = c.post(f"/rcpn/alteracao-prenome/{alt_id}/oficio", data={
        "csrf_token": token, "destino": "TSE", "formato": "odt"})
    assert de_novo.status_code == 200 and len(_ler_serie(balcao)) == 1
    c.post(f"/rcpn/alteracao-prenome/{alt_id}/oficio", data={
        "csrf_token": token, "destino": "RECEITA", "formato": "odt"})
    assert [x["origem"] for x in _ler_serie(balcao)] == [
        "rc_alteracoes_prenome/TSE", "rc_alteracoes_prenome/RECEITA"]
    assert "PEDRO EXEMPLO DOS SANTOS" in xml and CPF in xml
    assert "revisão dos seus dados eleitorais" in xml
    assert "Justiça Eleitoral" in xml
    # Gerar não é enviar: continua pendente.
    with balcao["db"].connect() as con:
        assert "TSE" in {p["destino"] for p in ALT.pendentes(con)}
    # A publicação na CRC não tem ofício.
    r = c.post(f"/rcpn/alteracao-prenome/{alt_id}/oficio", data={
        "csrf_token": token, "destino": "PUBLICACAO", "formato": "odt"},
        follow_redirects=True)
    assert "não sai por ofício" in _avisos(r.get_data(as_text=True))
    assert len(_ler_serie(balcao)) == 2                  # a recusa não gasta número


def _ler_serie(balcao) -> list[dict]:
    with balcao["db"].connect() as con:
        return banco(con).ler("SELECT * FROM oficios_expedidos ORDER BY sequencial")


# ------------------------------------------- a averbação antiga, pela ficha


def test_a_averbacao_antiga_se_marca_pela_ficha(balcao):
    import rc_assento as RC
    assento_id = _assento(balcao)
    with balcao["db"].transaction() as con:
        r = RC.averbar(con, assento_id, teor=TEOR_ART56, agora="2026-08-25T10:00",
                       natureza="cpf_347", origem="IMPORTACAO")
    ato_id = int(r["ato_id"])
    c = balcao["cliente"]
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    assert f"/rcpn/ato/{ato_id}/alteracao-prenome" in ficha
    _post(balcao, f"/rcpn/{assento_id}", f"/rcpn/ato/{ato_id}/alteracao-prenome",
          hipotese="ART56", novo_nome="LUANA EXEMPLO DOS SANTOS",
          alt_cpf=CPF)
    alt = _um(balcao, "SELECT * FROM rc_alteracoes_prenome WHERE ato_id = %s",
              (ato_id,))
    assert alt and alt["origem"] == ALT.ORIGEM_ATO_ANTERIOR
    # Nada muda no ato: nem a natureza, nem o teor.
    ato = _um(balcao, "SELECT natureza, teor FROM rc_atos WHERE id = %s", (ato_id,))
    assert ato["natureza"] == "cpf_347" and ato["teor"] == TEOR_ART56
    with balcao["db"].connect() as con:
        assert ALT.quantas_pendentes(con) == 6
    ficha = c.get(f"/rcpn/{assento_id}").get_data(as_text=True)
    assert f"/rcpn/ato/{ato_id}/alteracao-prenome" not in ficha
    # E o lançamento novo do art. 56 neste assento passa a ser recusado.
    teor = TEOR_ART56.replace("LUANA EXEMPLO", "LUA EXEMPLO")
    r = _art56(balcao, assento_id, teor=teor, novo_nome="LUA EXEMPLO DOS SANTOS")
    assert "uma vez" in _avisos(r.get_data(as_text=True))
