"""O lote da carga do acervo registrado PELO RELATÓRIO de transmissão (T063-B).

O lote que o SIRC-Web aceitou só em parte não se registrava, e a montagem
seguinte o trazia inteiro de novo. Aqui se prova que, pelo relatório:
    · o inserido fica ENVIADO, com o protocolo da carga que a alteração do
      acervo reconhece como inclusão por arquivo;
    · «mais de um registro com mesma matrícula» e «indicador de repetição»
      ficam JA_NO_SIRC, com a mensagem do SIRC;
    · o resto não se registra, aparece na tela com a mensagem e volta na
      montagem seguinte;
    · matrícula de fora do lote, relatório que não cobre o lote, matrícula
      repetida, identificação de outro arquivo e lote já registrado se recusam,
      sem gravar nada;
    · tudo entra numa transação só, e só o ADMIN registra.

Matrículas, CNS e nomes daqui são inventados.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import gestor_envios as GENV                                     # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
import sirc_carga_relatorio as SCREL                             # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402

AGORA = "2026-08-20T09:00"
CNS = "000000"
ROTA = "/rcpn/sirc/carga/arquivo/1/registrar-pelo-relatorio"

MSG_OK = "O registro foi inserido com sucesso."
MSG_DUP = ("O registro civil não pode ser inserido no sistema. Não pode existir "
           "mais de um registro com mesma matrícula.")
MSG_REP1 = ("Já existe registro civil com a mesma matrícula no sistema com "
            "indicador de repetição 1")
MSG_ERRO = "Cônjuge 1: o logradouro não pode ter marcador de ignorado."


def _matricula(termo: int) -> str:
    return RCM.compor(cns=CNS, ano=1980, livro_tipo="1", livro=3,
                      folha=10 + termo, termo=termo)


def _no_sirc(termo: int) -> str:
    """Na forma da tabela do SIRC-Web, com os hífens."""
    return SCREL.forma_do_sirc(_matricula(termo))


def _con(casa):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    return con


def _acervo(con, termo: int) -> int:
    data_ato = f"1980-05-0{termo}"
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato,
               data_fato, situacao, origem, criado_em, matricula,
               ibge_local_nascimento)
           VALUES ('RC_A','NASCIMENTO',?,?,?,?,'ATIVO','IMPORTACAO',?,?,1)""",
        (termo, "ANA INVENTADA", data_ato, data_ato, AGORA, _matricula(termo)))
    aid = int(cur.lastrowid)
    for papel, quem, sexo in (("REGISTRADO", "ANA INVENTADA", "F"),
                              ("PAI", "JOSE INVENTADO", "M"),
                              ("MAE", "MARIA INVENTADA", "F")):
        con.execute(
            """INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, sexo,
                   criado_em) VALUES (?,?,?,?,?,?)""",
            (aid, papel, quem, quem.lower(), sexo, AGORA))
    return aid


def _abrir(casa, url="/rcpn/sirc?carga=montar"):
    r = casa["c"].get(url)
    assert r.status_code == 200, f"{url} não abriu ({r.status_code})"
    return " ".join(r.get_data(as_text=True).split())


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _assinatura(html: str) -> str:
    return re.search(r'name="assinatura" value="([0-9a-f]{12})"', html).group(1)


def _lote_na_tela(casa, termos=(1, 2, 3, 4)):
    """Os assentos, a carga anterior (até o 066) e o lote 1 na tela, com o MD5
    do `.mrc` que a tela baixa."""
    con = _con(casa)
    ids = {t: _acervo(con, t) for t in termos}
    con.commit()
    GENV.registrar(con, "SIRC", registrado_por="teste",
                   protocolo="SIRC-Web 04/12/2026, carga-acervo-066 "
                             "(arquivo 0123abcd…)",
                   referencias=["rc_assentos:999999:1970-01-01"])
    html = _abrir(casa)
    token, assinatura = _token(html), _assinatura(html)
    mrc = casa["c"].post("/rcpn/sirc/carga/arquivo/1/mrc",
                         data={"csrf_token": token,
                               "assinatura": assinatura}).data
    return ids, token, assinatura, hashlib.md5(mrc).hexdigest()


def _postar(casa, token, assinatura, relatorio, identificacao):
    return casa["c"].post(ROTA, data={"csrf_token": token,
                                      "assinatura": assinatura,
                                      "relatorio": relatorio,
                                      "identificacao": identificacao})


def _ref(aid, termo):
    return f"rc_assentos:{aid}:1980-05-0{termo}"


def _envios(casa, ids):
    refs = ",".join(f"'{_ref(aid, t)}'" for t, aid in ids.items())
    return {x["referencia"]: dict(x) for x in _con(casa).execute(
        "SELECT referencia, protocolo, situacao, canal, mensagem FROM ge_envios "
        f"WHERE referencia IN ({refs}) ORDER BY referencia").fetchall()}


def _auditorias(casa):
    return _con(casa).execute(
        "SELECT details, username_snapshot FROM audit_logs WHERE action=? "
        "ORDER BY id", ("SIRC_CARGA_LOTE_REGISTRADO_PELO_RELATORIO",)).fetchall()


def _tabela(linhas):
    """O texto copiado da tabela do SIRC-Web: cabeçalho e uma linha por
    registro, com tabulação entre as células."""
    return "Resultado\tMatrícula\tMensagem\n" + "\n".join(
        f"{'Sucesso' if m == MSG_OK else 'Erro'}\t{_no_sirc(t)}\t{m}"
        for t, m in linhas)


MISTO = [(1, MSG_OK), (2, MSG_DUP), (3, MSG_REP1), (4, MSG_ERRO)]


# ------------------------------------------------ a leitura do relatório

@pytest.mark.parametrize("mensagem, classe", [
    (MSG_OK, SCREL.OK), (MSG_DUP, SCREL.DUP), (MSG_REP1, SCREL.REP1),
    (MSG_ERRO, SCREL.ERRO),
    ("O registro civil não pode ser inserido no sistema.", SCREL.ERRO),
    ("Já existe registro civil com a mesma matrícula", SCREL.REP1),
    ("", SCREL.ERRO)])
def test_a_mensagem_do_sirc_vira_a_classe(mensagem, classe):
    assert SCREL.classificar(mensagem) == classe


def test_le_a_tabela_copiada_e_o_csv():
    m1, m2, m3 = _matricula(1), _matricula(2), _matricula(3)
    texto = ("Relatório de transmissão\n"
             f"Sucesso\t{SCREL.forma_do_sirc(m1)}\t{MSG_OK}\n"
             f"{m2};dup\n"
             f'"{SCREL.forma_do_sirc(m3)}";ERRO;Cônjuge 2: documento inválido\n')
    lido = SCREL.ler_relatorio(texto)
    assert lido["ignoradas"] == 1
    assert [(x["matricula"], x["classe"]) for x in lido["linhas"]] == [
        (m1, SCREL.OK), (m2, SCREL.DUP), (m3, SCREL.ERRO)]
    assert lido["linhas"][2]["mensagem"] == "Cônjuge 2: documento inválido"
    assert "mesma matrícula" in lido["linhas"][1]["mensagem"]


def test_a_mensagem_na_linha_de_baixo_vale_para_a_matricula():
    lido = SCREL.ler_relatorio(f"{_no_sirc(1)}\n{MSG_DUP}\n{_no_sirc(2)}\t{MSG_OK}")
    assert [x["classe"] for x in lido["linhas"]] == [SCREL.DUP, SCREL.OK]


def test_a_matricula_do_xml_e_a_do_assento(cg_casa):
    con = _con(cg_casa)
    ids = {t: _acervo(con, t) for t in (1, 2)}
    con.commit()
    lote = SIRC.carga_do_acervo(con, cns=CNS)["lotes"][0]
    with cg_casa["db"].connect() as nativa:
        mapa = SCREL.matriculas_do_lote(nativa, lote)
    assert mapa == {_matricula(t): _ref(aid, t) for t, aid in ids.items()}


# ------------------------------------------------ o caso misto, pela tela

def test_caso_misto_grava_enviado_e_ja_no_sirc_e_lista_o_erro(cg_casa_logada):
    import sirc_alteracao_acervo as ALT
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    r = _postar(casa, token, assinatura, _tabela(MISTO), md5.upper())
    assert r.status_code == 200
    html = " ".join(r.get_data(as_text=True).split())
    assert "1 ENVIADO, 2 JA_NO_SIRC" in html and "1 não registrado(s)" in html
    assert _no_sirc(4) in html and "marcador de ignorado" in html

    envios = _envios(casa, ids)
    assert set(envios) == {_ref(ids[t], t) for t in (1, 2, 3)}
    ok = envios[_ref(ids[1], 1)]
    assert (ok["situacao"], ok["canal"]) == (GENV.ENVIADO, "PORTAL")
    assert re.fullmatch(rf"SIRC-Web \d{{2}}/\d{{2}}/\d{{4}}, carga-acervo-067 "
                        rf"\(arquivo {md5}\)", ok["protocolo"])
    assert md5 in ok["mensagem"]          # a Identificação do Arquivo
    for t, msg in ((2, "mais de um registro com mesma matrícula"),
                   (3, "indicador de repetição 1")):
        e = envios[_ref(ids[t], t)]
        assert e["situacao"] == GENV.JA_NO_SIRC
        assert msg in e["mensagem"] and _no_sirc(t) in e["mensagem"]
        assert ALT.inclusao_da_carga(e["protocolo"]) is None
    # o ENVIADO é a inclusão por arquivo da carga, como na rota do lote inteiro
    assert ALT.inclusao_da_carga(ok["protocolo"]) == {"carga": "carga-acervo-067",
                                                       "hash": md5}
    with casa["db"].connect() as con:
        assert ALT.elegibilidade(con, ids[1])["inclusao"]["hash"] == md5
        assert ALT.elegibilidade(con, ids[2])["inclusao"] is None
        assert SIRC.lote_ja_registrado(con, md5)

    feito = _auditorias(casa)
    assert len(feito) == 1 and feito[0]["username_snapshot"] == "mario"
    for pedaco in ('"lote": 1', '"enviado": 1', '"ja_no_sirc": 2',
                   '"nao_registrados": 1', md5, "carga-acervo-067"):
        assert pedaco in feito[0]["details"]


def test_os_registrados_saem_da_montagem_e_o_erro_continua(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    assert _postar(casa, token, assinatura, _tabela(MISTO), md5).status_code == 200
    con = _con(casa)
    con.commit()
    c = SIRC.carga_do_acervo(con, cns=CNS)
    assert (c["ja_enviados"], c["faltam"]) == (3, 1)
    assert [lote["referencias"] for lote in c["lotes"]] == [[_ref(ids[4], 4)]]


def test_o_csv_registra_igual(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa, termos=(1, 2))
    csv = f"matricula;resultado\n{_matricula(1)};OK\n{_no_sirc(2)};REP1\n"
    assert _postar(casa, token, assinatura, csv, md5).status_code == 200
    envios = _envios(casa, ids)
    assert [envios[_ref(ids[t], t)]["situacao"] for t in (1, 2)] == [
        GENV.ENVIADO, GENV.JA_NO_SIRC]


# ------------------------------------------------ as recusas

def _nada_gravado(casa, ids):
    assert _envios(casa, ids) == {}
    assert not _auditorias(casa)


def test_recusa_matricula_de_fora_do_lote(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    r = _postar(casa, token, assinatura,
                _tabela(MISTO[:3] + [(9, MSG_ERRO)]), md5)
    assert r.status_code == 302 and "carga=montar" in r.headers["Location"]
    _nada_gravado(casa, ids)
    html = _abrir(casa)
    assert "não são deste lote" in html and _no_sirc(9) in html


def test_recusa_relatorio_que_nao_cobre_o_lote(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    r = _postar(casa, token, assinatura, _tabela(MISTO[:3]), md5)
    assert r.status_code == 302
    _nada_gravado(casa, ids)
    html = _abrir(casa)
    assert "o lote tem 4" in html and _no_sirc(4) in html


def test_recusa_matricula_repetida(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    r = _postar(casa, token, assinatura,
                _tabela(MISTO[:3] + [(1, MSG_OK)]), md5)
    assert r.status_code == 302
    _nada_gravado(casa, ids)
    assert "mais de uma vez" in _abrir(casa)


@pytest.mark.parametrize("identificacao", ["", "abc", "f" * 32])
def test_recusa_identificacao_que_nao_e_a_do_arquivo(cg_casa_logada,
                                                     identificacao):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    assert _postar(casa, token, assinatura, _tabela(MISTO),
                   identificacao).status_code == 302
    _nada_gravado(casa, ids)
    assert "Identificação do Arquivo" in _abrir(casa)


def test_recusa_registrar_duas_vezes(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    assert _postar(casa, token, assinatura, _tabela(MISTO), md5).status_code == 200
    antes = _envios(casa, ids)
    r = _postar(casa, token, assinatura, _tabela(MISTO), md5)
    assert r.status_code == 302
    assert _envios(casa, ids) == antes
    assert len(_auditorias(casa)) == 1


def test_o_mesmo_arquivo_nao_se_registra_de_novo_nem_so_com_ja_no_sirc(cg_casa):
    """A régua é `lote_ja_registrado`: o «já estava» leva o mesmo «(arquivo
    md5)», e o lote sem nenhum inserido também fica registrado."""
    con = _con(cg_casa)
    ids = {t: _acervo(con, t) for t in (1, 2)}
    con.commit()
    lote = SIRC.carga_do_acervo(con, cns=CNS)["lotes"][0]
    md5 = SIRC.md5_do_mrc(lote["xml"], cns=CNS)
    texto = _tabela([(1, MSG_DUP), (2, MSG_ERRO)])

    def gravar():
        with cg_casa["db"].transaction() as nativa:
            return SCREL.gravar(nativa, lote, md5=md5, texto=texto,
                                identificacao_do_sirc=md5,
                                registrado_por="teste", dia=date(2026, 12, 11),
                                numero_na_tela=1)

    r = gravar()
    assert r["contagens"] == {"enviado": 0, "ja_no_sirc": 1,
                              "nao_registrados": 1}
    with pytest.raises(SCREL.RelatorioError, match="já tem envio registrado"):
        gravar()
    assert len(_envios(cg_casa, ids)) == 1


def test_tudo_numa_transacao_so(cg_casa_logada, monkeypatch):
    """O ENVIADO entra primeiro; se o JA_NO_SIRC falha depois, nada fica."""
    casa = cg_casa_logada
    ids, token, assinatura, md5 = _lote_na_tela(casa)
    original = GENV.registrar

    def quebra_no_ja_no_sirc(*a, **k):
        if k.get("situacao") == GENV.JA_NO_SIRC:
            raise GENV.EnvioError("falha de teste")
        return original(*a, **k)

    monkeypatch.setattr(GENV, "registrar", quebra_no_ja_no_sirc)
    r = _postar(casa, token, assinatura, _tabela(MISTO), md5)
    assert r.status_code == 302
    _nada_gravado(casa, ids)


# ------------------------------------------------ só o ADMIN

def test_so_o_admin_registra_pelo_relatorio(cg_casa):
    from conftest import cg_login
    con = _con(cg_casa)
    ids = {1: _acervo(con, 1)}
    con.commit()
    cg_casa["db"].create_user("balcao", "BALCAO INVENTADO", "Senha#12345",
                              "USER")
    cg_login(cg_casa["c"], "balcao", "Senha#12345")
    html = _abrir(cg_casa)
    assert "Registrar pelo relatório" not in html
    lote = SIRC.carga_do_acervo(_con(cg_casa), cns=CNS)["lotes"][0]
    md5 = SIRC.md5_do_mrc(lote["xml"], cns=CNS)
    r = _postar(cg_casa, _token(html), _assinatura(html),
                _tabela([(1, MSG_OK)]), md5)
    assert r.status_code == 403
    _nada_gravado(cg_casa, ids)


def test_o_admin_ve_o_formulario_ao_lado_do_lote(cg_casa_logada):
    con = _con(cg_casa_logada)
    _acervo(con, 1)
    con.commit()
    html = _abrir(cg_casa_logada)
    assert ("Registrar pelo relatório de transmissão (lote 1 com erro)"
            in html)
    assert 'action="/rcpn/sirc/carga/arquivo/1/registrar-pelo-relatorio"' in html
