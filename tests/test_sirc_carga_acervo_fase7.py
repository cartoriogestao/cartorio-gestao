"""A carga do acervo ao SIRC, fase 7 do PRJ-06 (aprovada pelo titular em 10/12/2026).

O QUE MUDOU, E O QUE ESTES TESTES PROVAM
    · a carga desconta o que já está em Envios às Centrais (a regra da remessa);
    · não tem teto: a lista não para no 20.000º;
    · a limpeza da v2 (04/12/2026) virou regra por conteúdo — nome com marca de
      transcrição, CPF incerto, DNV anotada — e o CPF com nota sai só com os
      dígitos;
    · a matrícula que outro assento ATIVO também tem fica de fora, com o id dele;
    · os óbitos ficam seguros até a conferência no SIRC-Web, e se liberam pela
      configuração, sem PR;
    · os lotes saem óbito, casamento, nascimento, e cada espécie pela data;
    · a tela só conta na abertura e monta no botão; a «Lista para conferir» é
      só do ADMIN, sem nome e sem CPF, e deixa a auditoria.

Nomes, matrículas, CPFs e DNVs daqui são inventados.
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.lento
RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import gestor_envios as GENV                                     # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402

AGORA = "2026-08-20T09:00"
LIVRO = {"NASCIMENTO": "1", "CASAMENTO": "2", "OBITO": "4"}


def _cpf(base9: str) -> str:
    """Um CPF inventado que fecha o dígito (módulo 11)."""
    n = base9
    for corte in (9, 10):
        soma = sum(int(n[i]) * ((corte + 1) - i) for i in range(corte))
        n += str((soma * 10) % 11 % 10)
    return n


CPF_BOM = _cpf("123450789")
CPF_RUIM = CPF_BOM[:9] + str((int(CPF_BOM[9]) + 1) % 10) + CPF_BOM[10]


def _matricula(especie: str, termo: int, ano: int = 1980) -> str:
    return RCM.compor(cns="000000", ano=ano, livro_tipo=LIVRO[especie],
                      livro=3, folha=10 + termo, termo=termo)


def _con(casa):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    return con


def _acervo(con, *, especie="NASCIMENTO", termo=1, data_ato="1980-05-02",
            nome="ANA INVENTADA", pai="JOSE INVENTADO", mae="MARIA INVENTADA",
            cpf="", dnv="", matricula=None, situacao="ATIVO",
            origem="IMPORTACAO") -> int:
    """Um assento do acervo pronto para o SIRC, salvo o que o teste mudar."""
    if matricula is None:
        matricula = _matricula(especie, termo, int(data_ato[:4]))
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato,
               data_fato, situacao, origem, criado_em, matricula,
               ibge_local_nascimento, cpf_registrado, dnv, regime_bens)
           VALUES ('RC_A',?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (especie, termo, nome, data_ato, data_ato, situacao, origem, AGORA,
         matricula, 1 if especie == "NASCIMENTO" else None, cpf or None,
         dnv or None,
         "Comunhão Parcial de Bens" if especie == "CASAMENTO" else None))
    aid = int(cur.lastrowid)
    if especie == "NASCIMENTO":
        pessoas = [("REGISTRADO", nome, "F"), ("PAI", pai, "M"),
                   ("MAE", mae, "F")]
    elif especie == "OBITO":
        pessoas = [("FALECIDO", nome, "M"), ("PAI", pai, "M"),
                   ("MAE", mae, "F")]
    else:
        pessoas = [("NUBENTE1", "PEDRO INVENTADO", "M"),
                   ("NUBENTE2", "LUCIA INVENTADA", "F"),
                   ("PAI_NUBENTE1", pai, "M"), ("MAE_NUBENTE1", mae, "F"),
                   ("PAI_NUBENTE2", "ANTONIO INVENTADO", "M"),
                   ("MAE_NUBENTE2", "ROSA INVENTADA", "F")]
    for papel, quem, sexo in pessoas:
        con.execute(
            """INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, sexo,
                   criado_em) VALUES (?,?,?,?,?,?)""",
            (aid, papel, quem, quem.lower(), sexo, AGORA))
    return aid


def _carga(con, conferidos=""):
    con.commit()
    return SIRC.carga_do_acervo(con, cns="000000", obitos_conferidos=conferidos)


def _ids(lista):
    return [x.get("assento_id") for x in lista]


def _retido(carga, aid):
    return next(x for x in carga["retidos"] if x["assento_id"] == aid)


# ------------------------------------------------ a regra da limpeza da v2

@pytest.mark.parametrize("nome", [
    "MARIA [ilegível] DA SILVA", "JOAO[?] PEREIRA", "ANA, digo, ANA PAULA",
    "JOSE DIGO JOSUE", "PEDRO SOUSA (averbado)", "ANA LIMA (já falecida)",
    "RITA COSTA; LIMA"])
def test_nome_com_marca_de_transcricao_e_anotado(nome):
    assert SIRC.nome_anotado(nome)


@pytest.mark.parametrize("nome", [
    "MARIA DA SILVA", "JOANA D'ARC LIMA", "ANA: LIMA", 'JOSE "ZEZINHO" LIMA',
    "RODRIGO DIGOVANI", "", None])
def test_nome_sem_marca_nao_e_anotado(nome):
    """Dois pontos, aspas e o «digo» dentro de outra palavra a v2 deixou
    passar."""
    assert not SIRC.nome_anotado(nome)


def test_cpf_com_nota_sai_so_com_os_digitos():
    f = f"{CPF_BOM[:3]}.{CPF_BOM[3:6]}.{CPF_BOM[6:9]}-{CPF_BOM[9:]}"
    assert SIRC.cpf_do_texto(f) == CPF_BOM
    assert SIRC.cpf_do_texto(f + " (averbado)") == CPF_BOM
    assert SIRC.cpf_do_texto(CPF_BOM) == CPF_BOM
    assert not SIRC.cpf_incerto(f + " (averbado em 2010)")
    assert not SIRC.cpf_incerto("")


@pytest.mark.parametrize("texto", [
    CPF_RUIM, CPF_BOM + "[?]", f"{CPF_BOM[:9]}-[ilegível]",
    f"[{CPF_BOM[0]}]{CPF_BOM[1:]}", CPF_BOM[:10], CPF_BOM[:10] + " (averbado)",
    "00000000000", "não consta"])
def test_cpf_incerto(texto):
    assert SIRC.cpf_incerto(texto) and SIRC.cpf_do_texto(texto) == ""


def test_dnv_anotada():
    assert SIRC.dnv_anotada("12345678[?]")
    assert not SIRC.dnv_anotada("30-12345678-9") and not SIRC.dnv_anotada("")


def test_o_cpf_com_nota_vai_ao_xml_so_com_os_digitos(cg_casa):
    con = _con(cg_casa)
    aid = _acervo(con, cpf=f"{CPF_BOM[:3]}.{CPF_BOM[3:6]}.{CPF_BOM[6:9]}-"
                           f"{CPF_BOM[9:]} (averbado)")
    c = _carga(con)
    assert _ids(c["prontos"]) == [aid]
    assert f"<cpf>{CPF_BOM}</cpf>" in c["lotes"][0]["xml"]
    assert "averbado" not in c["lotes"][0]["xml"]


def test_na_remessa_do_dia_o_cpf_com_nota_tambem_vai_so_com_os_digitos(cg_casa):
    """Decisão do titular (10/12/2026): também na remessa do dia. A nota fica
    na ficha."""
    con = _con(cg_casa)
    nota = (f"{CPF_BOM[:3]}.{CPF_BOM[3:6]}.{CPF_BOM[6:9]}-{CPF_BOM[9:]}"
            " (averbado)")
    aid = _acervo(con, cpf=nota, origem="SISTEMA", data_ato="2026-08-20")
    con.commit()
    pendentes = SIRC.pendentes_de_remessa(con)
    assert [r["assento_id"] for r in pendentes] == [aid]
    xml = SIRC.montar(con, pendentes, cns="000000")["lotes"][0]["xml"]
    assert f"<cpf>{CPF_BOM}</cpf>" in xml and "averbado" not in xml
    assert con.execute("SELECT cpf_registrado FROM rc_assentos WHERE id=?",
                       (aid,)).fetchone()[0] == nota


def test_a_limpeza_da_v2_deixa_de_fora_com_o_motivo(cg_casa):
    con = _con(cg_casa)
    bom = _acervo(con, termo=1)
    filiacao = _acervo(con, termo=2, mae="MARIA [ilegível] INVENTADA")
    nome = _acervo(con, termo=3, nome="ANA, digo, ANA PAULA INVENTADA")
    cpf = _acervo(con, termo=4, cpf=CPF_RUIM)
    dnv = _acervo(con, termo=5, dnv="1234567[?]")
    c = _carga(con)
    # Etapa 7A, regra 2 (titular, 14/12/2026): o nascimento de CPF incerto não
    # fica mais de fora — sobe com `cpfIgnorado` true, sem o `<cpf>`.
    assert sorted(_ids(c["prontos"])) == sorted([bom, cpf])
    assert _retido(c, filiacao)["categoria"] == SIRC.V2_FILIACAO
    assert _retido(c, nome)["categoria"] == SIRC.V2_NOME
    assert cpf not in _ids(c["retidos"])
    assert _retido(c, dnv)["categoria"] == SIRC.V2_DNV
    assert "marca de transcrição" in _retido(c, filiacao)["faltas"][0]
    xml = c["lotes"][0]["xml"]
    assert xml.count("<registroNascimentoInclusao>") == 2
    do_cpf = next(b for b in xml.split("<registroNascimentoInclusao>")[1:]
                  if "<termo>4</termo>" in b)
    do_cpf = re.sub(r"<filiacoesNascimento>.*?</filiacoesNascimento>", "",
                    do_cpf)
    assert "<cpfIgnorado>true</cpfIgnorado>" in do_cpf
    assert "<cpf>" not in do_cpf and CPF_RUIM not in xml


def test_pai_nao_declarado_nao_e_nome_anotado(cg_casa):
    """«NÃO DECLARADO» já sai como filiação ignorada (`nome_ausente`); não é
    marca de transcrição."""
    con = _con(cg_casa)
    aid = _acervo(con, pai="(NÃO DECLARADO)")
    assert SIRC.nome_ausente("(NÃO DECLARADO)") is True
    assert _ids(_carga(con)["prontos"]) == [aid]


# ------------------------------------------------ o que já foi, e o teto

def test_o_que_ja_esta_no_sirc_nao_volta_aos_lotes(cg_casa):
    con = _con(cg_casa)
    ja = _acervo(con, termo=1, data_ato="1980-05-02")
    falta = _acervo(con, termo=2, data_ato="1980-05-03")
    con.commit()
    GENV.registrar(con, "SIRC", protocolo="SIRC-Web, carga de teste",
                   registrado_por="teste", referencias=[
                       f"rc_assentos:{ja}:1980-05-02"])
    c = _carga(con)
    assert (c["escopo"], c["ja_enviados"], c["faltam"]) == (2, 1, 1)
    assert _ids(c["prontos"]) == [falta]
    assert ja not in _ids(c["retidos"])
    assert SIRC.resumo_da_carga(con) == {"escopo": 2, "ja_enviados": 1,
                                         "faltam": 1}


def test_a_carga_nao_tem_teto(cg_casa):
    """O teto de 20.000 cortava em silêncio. Sem `limite`, vem tudo; com ele,
    corta só quem pediu."""
    con = _con(cg_casa)
    for termo in range(1, 6):
        _acervo(con, termo=termo, data_ato=f"1980-05-0{termo}")
    con.commit()
    assert len(SIRC.pendentes_de_carga_do_acervo(con)) == 5
    assert len(SIRC.pendentes_de_carga_do_acervo(con, limite=2)) == 2
    fonte = (RAIZ / "sirc_remessa.py").read_text(encoding="utf-8")
    inicio = fonte.index("def pendentes_de_carga_do_acervo(")
    assert "20_000" not in fonte[inicio:fonte.index("\ndef ", inicio + 10)]


# ------------------------------------------------ a matrícula repetida

def test_a_matricula_de_outro_assento_ativo_fica_de_fora_com_o_id(cg_casa):
    con = _con(cg_casa)
    m = _matricula("NASCIMENTO", 7)
    eoficio = _acervo(con, termo=7, matricula=m, origem="EOFICIO")
    importado = _acervo(con, termo=7, matricula=m)
    cancelado_m = _matricula("NASCIMENTO", 8)
    _acervo(con, termo=8, matricula=cancelado_m, situacao="CANCELADO",
            origem="EOFICIO")
    so_com_cancelado = _acervo(con, termo=8, matricula=cancelado_m)
    c = _carga(con)
    r = _retido(c, importado)
    assert r["categoria"] == SIRC.MATRICULA_REPETIDA
    assert f"assento {eoficio}" in r["faltas"][0]
    assert _ids(c["prontos"]) == [so_com_cancelado]
    assert SIRC.matriculas_repetidas(con) == {m: sorted([eoficio, importado])}


# ------------------------------------------------ os óbitos e a ordem

def test_os_obitos_ficam_seguros_ate_a_conferencia(cg_casa):
    con = _con(cg_casa)
    obito = _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO")
    nasc = _acervo(con, termo=2)
    c = _carga(con)
    assert _ids(c["prontos"]) == [nasc]
    r = _retido(c, obito)
    assert r["categoria"] == SIRC.OBITO_A_CONFERIR
    assert "SIRC-Web" in r["faltas"][0]
    assert _ids(c["obitos_a_conferir"]) == [obito]
    assert [x["especie"] for x in c["lotes"]] == ["NASCIMENTO"]


@pytest.mark.parametrize("valor", ["{id}", "1,{id},99"])
def test_o_obito_marcado_entra_no_lote(cg_casa, valor):
    con = _con(cg_casa)
    obito = _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO")
    c = _carga(con, valor.format(id=obito))
    assert _ids(c["prontos"]) == [obito] and not c["obitos_a_conferir"]
    assert _ids(c["obitos_liberados"]) == [obito]
    assert c["lotes"][0]["especie"] == "OBITO"


def test_marcar_e_desmarcar_so_calcula_o_valor():
    assert SIRC.com_o_obito_liberado("", 7) == "7"
    assert SIRC.com_o_obito_liberado("3,7", 5) == "3,5,7"
    assert SIRC.com_o_obito_liberado("3,5,7", 5, False) == "3,7"
    assert SIRC.obitos_liberados("TODOS") == set()


def test_o_obito_com_falta_fica_pela_falta_e_nao_vai_a_lista(cg_casa):
    con = _con(cg_casa)
    obito = _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO")
    con.execute("DELETE FROM rc_pessoas WHERE assento_id=? AND papel='FALECIDO'",
                (obito,))
    c = _carga(con)
    assert _retido(c, obito)["categoria"] == SIRC.OUTRAS_FALTAS
    assert not c["obitos_a_conferir"]


def test_a_ordem_dos_lotes_e_obito_casamento_nascimento_e_a_data(cg_casa):
    con = _con(cg_casa)
    n2 = _acervo(con, termo=1, data_ato="1990-01-01")
    n1 = _acervo(con, termo=2, data_ato="1970-01-01")
    cas = _acervo(con, especie="CASAMENTO", termo=1, data_ato="2000-01-01")
    ob = _acervo(con, especie="OBITO", termo=1, data_ato="2010-01-01",
                 nome="FULANO INVENTADO")
    c = _carga(con, str(ob))
    assert [x["especie"] for x in c["lotes"]] == ["OBITO", "CASAMENTO",
                                                  "NASCIMENTO"]
    assert _ids(c["prontos"]) == [ob, cas, n1, n2]
    assert c["lotes"][2]["referencias"] == [
        f"rc_assentos:{n1}:1970-01-01", f"rc_assentos:{n2}:1990-01-01"]
    assert all(len(x["assinatura"]) == 12 for x in c["lotes"])


def test_quem_fica_de_fora_pelo_montador_continua_com_o_motivo(cg_casa):
    con = _con(cg_casa)
    aid = _acervo(con)
    con.execute("UPDATE rc_assentos SET ibge_local_nascimento=NULL WHERE id=?",
                (aid,))
    c = _carga(con)
    assert _retido(c, aid)["categoria"] == SIRC.SEM_LOCAL
    assert c["por_motivo"] == {SIRC.SEM_LOCAL: 1}


# ------------------------------------------------ a lista para conferir

def test_a_lista_para_conferir_nao_tem_nome_nem_cpf(cg_casa):
    con = _con(cg_casa)
    nasc = _acervo(con, termo=2, cpf=CPF_BOM, nome="NOME QUE NAO PODE SAIR")
    ob = _acervo(con, especie="OBITO", termo=1, nome="OUTRO NOME QUE NAO SAI")
    _acervo(con, termo=3, mae="MAE [?] INVENTADA")
    c = _carga(con)
    texto = SIRC.lista_para_conferir(c)
    # Sai pelo `csv_seguro` (tudo entre aspas): lê-se como a planilha lê.
    linhas = list(csv.reader(io.StringIO(texto), delimiter=";"))
    assert linhas[0] == list(SIRC.COLUNAS_DA_LISTA)
    assert [ln[0] for ln in linhas[1:]] == [str(ob), str(nasc)]
    assert "NOME" not in texto and CPF_BOM not in texto
    assert "óbito a conferir" in linhas[1] and "pronto" in linhas[2]
    campos = dict(zip(SIRC.COLUNAS_DA_LISTA, linhas[2]))
    assert campos["livro"] == "3" and campos["termo"] == "2"
    assert campos["data_registro"] == "02/05/1980"
    assert re.fullmatch(r"\d{10}-\d{4}-\d-\d{5}-\d{3}-\d{7}-\d{2}",
                        campos["matricula"])
    assert SIRC.lista_para_conferir(c, "OBITO").count("\r\n") == 2


# ------------------------------------------------ a tela

def _abrir(casa, url="/rcpn/sirc"):
    r = casa["c"].get(url)
    assert r.status_code == 200, f"{url} não abriu ({r.status_code})"
    return " ".join(r.get_data(as_text=True).split())


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def test_a_abertura_so_conta_e_nao_monta(cg_casa_logada, monkeypatch):
    con = _con(cg_casa_logada)
    _acervo(con)
    con.commit()

    def nao_monta(*a, **k):
        raise AssertionError("a abertura não monta a carga")

    monkeypatch.setattr(SIRC, "carga_do_acervo", nao_monta)
    html = _abrir(cg_casa_logada)
    assert "Montar os lotes" in html
    assert "1 assento(s) do acervo faltam no SIRC" in html
    assert "sirc-carga-acervo" not in html


def test_montar_os_lotes_mostra_os_lotes_e_os_motivos(cg_casa_logada):
    con = _con(cg_casa_logada)
    _acervo(con, termo=1)
    _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO")
    con.commit()
    html = _abrir(cg_casa_logada, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote 1 — Nascimento" in html
    assert ".mrc do lote 1" in html
    assert SIRC.OBITO_A_CONFERIR in html
    assert "Lista para conferir" in html


def test_baixar_confere_a_assinatura(cg_casa_logada):
    con = _con(cg_casa_logada)
    _acervo(con, termo=1)
    con.commit()
    html = _abrir(cg_casa_logada, "/rcpn/sirc?carga=montar")
    assinatura = re.search(r'name="assinatura" value="([0-9a-f]{12})"',
                           html).group(1)
    c = cg_casa_logada["c"]
    r = c.post("/rcpn/sirc/carga/arquivo/1",
               data={"csrf_token": _token(html), "assinatura": assinatura})
    assert r.status_code == 200 and b"<movimentoNascimentoTO>" in r.data
    r = c.post("/rcpn/sirc/carga/arquivo/1/mrc",
               data={"csrf_token": _token(html), "assinatura": assinatura})
    assert r.status_code == 200 and r.headers["Content-Disposition"].endswith(
        '.mrc"')
    r = c.post("/rcpn/sirc/carga/arquivo/1",
               data={"csrf_token": _token(html), "assinatura": "000000000000"})
    assert r.status_code == 302 and "carga=montar" in r.headers["Location"]


def test_a_lista_para_conferir_e_do_admin_e_deixa_auditoria(cg_casa_logada):
    con = _con(cg_casa_logada)
    _acervo(con, termo=1, nome="NOME QUE NAO PODE SAIR")
    con.commit()
    html = _abrir(cg_casa_logada, "/rcpn/sirc?carga=montar")
    r = cg_casa_logada["c"].post("/rcpn/sirc/carga/conferir.csv",
                                 data={"csrf_token": _token(html),
                                       "especie": "NASCIMENTO"})
    assert r.status_code == 200 and r.mimetype == "text/csv"
    texto = r.data.decode("utf-8-sig")
    assert texto.startswith('"assento_id";') and "NOME" not in texto
    con = _con(cg_casa_logada)
    linha = con.execute(
        "SELECT details FROM audit_logs WHERE action=? ORDER BY id DESC",
        ("SIRC_CARGA_LISTA_PARA_CONFERIR",)).fetchone()
    assert linha is not None and '"linhas": 1' in linha["details"]


def test_a_lista_para_conferir_recusa_quem_nao_e_admin(cg_casa):
    from conftest import cg_login
    cg_casa["db"].create_user("balcao", "BALCAO INVENTADO", "Senha#12345",
                              "USER")
    c = cg_casa["c"]
    cg_login(c, "balcao", "Senha#12345")
    html = _abrir(cg_casa)
    r = c.post("/rcpn/sirc/carga/conferir.csv",
               data={"csrf_token": _token(html)})
    assert r.status_code in (302, 403)
    assert r.mimetype != "text/csv"


# ------------------------------------------------ a conferência dos óbitos na tela

def _obito_na_tela(casa):
    con = _con(casa)
    aid = _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO")
    con.commit()
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    return aid, _token(html), html


def _auditorias(casa, acao):
    return _con(casa).execute(
        "SELECT entity_id, details, username_snapshot FROM audit_logs "
        "WHERE action=? "
        "ORDER BY id", (acao,)).fetchall()


def test_a_tela_mostra_as_duas_acoes_no_obito_seguro(cg_casa_logada):
    aid, _, html = _obito_na_tela(cg_casa_logada)
    assert "Já estava no SIRC" in html
    assert "Não está no SIRC — pode mandar" in html
    assert f"/rcpn/sirc/carga/obito/{aid}/conferido" in html
    assert "settings" not in SIRC.TEXTO_DO_OBITO_A_CONFERIR
    assert SIRC.CHAVE_DOS_OBITOS_CONFERIDOS not in SIRC.TEXTO_DO_OBITO_A_CONFERIR


def test_pode_mandar_poe_no_lote_e_desmarcar_tira(cg_casa_logada):
    casa = cg_casa_logada
    aid, token, _ = _obito_na_tela(casa)
    r = casa["c"].post(f"/rcpn/sirc/carga/obito/{aid}/conferido",
                       data={"csrf_token": token, "acao": "liberar"})
    assert r.status_code == 302
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote 1 — Obito" in html and "desmarcar" in html
    with casa["db"].connect() as con:
        c = SIRC.carga_do_acervo(con, cns="000000", obitos_conferidos=casa[
            "db"].get_setting(SIRC.CHAVE_DOS_OBITOS_CONFERIDOS, ""))
    assert _ids(c["prontos"]) == [aid]
    r = casa["c"].post(f"/rcpn/sirc/carga/obito/{aid}/conferido",
                       data={"csrf_token": token, "acao": "desmarcar"})
    assert r.status_code == 302
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assert "Baixar o lote" not in html and SIRC.OBITO_A_CONFERIR in html
    assert casa["db"].get_setting(SIRC.CHAVE_DOS_OBITOS_CONFERIDOS, "") == ""
    marcou = _auditorias(casa, "SIRC_CARGA_OBITO_CONFERIDO")
    desmarcou = _auditorias(casa, "SIRC_CARGA_OBITO_DESMARCADO")
    assert [x["entity_id"] for x in marcou] == [aid]
    assert [x["entity_id"] for x in desmarcou] == [aid]
    assert marcou[0]["username_snapshot"] == "mario"
    assert f"rc_assentos:{aid}:" in marcou[0]["details"]


def test_ja_estava_no_sirc_vira_envio_e_sai_da_carga(cg_casa_logada):
    casa = cg_casa_logada
    aid, token, _ = _obito_na_tela(casa)
    r = casa["c"].post(f"/rcpn/sirc/carga/obito/{aid}/ja-no-sirc",
                       data={"csrf_token": token})
    assert r.status_code == 302
    con = _con(casa)
    envio = con.execute(
        "SELECT central, referencia, situacao, protocolo, mensagem, canal "
        "FROM ge_envios WHERE referencia LIKE ?",
        (f"rc_assentos:{aid}:%",)).fetchone()
    assert envio is not None
    assert (envio["central"], envio["situacao"]) == ("SIRC", GENV.JA_NO_SIRC)
    assert envio["mensagem"] == "Já estava no SIRC (conferido no SIRC-Web)"
    assert envio["protocolo"] == envio["mensagem"]
    c = _carga(con)
    assert (c["ja_enviados"], c["faltam"]) == (1, 0)
    assert aid not in _ids(c["retidos"]) and not c["obitos_a_conferir"]
    feito = _auditorias(casa, "SIRC_CARGA_OBITO_JA_NO_SIRC")
    assert [x["entity_id"] for x in feito] == [aid]
    # já saiu: a segunda vez não acha o óbito e não grava de novo
    casa["c"].post(f"/rcpn/sirc/carga/obito/{aid}/ja-no-sirc",
                   data={"csrf_token": token})
    assert con.execute("SELECT COUNT(*) FROM ge_envios WHERE referencia LIKE ?",
                       (f"rc_assentos:{aid}:%",)).fetchone()[0] == 1


def test_as_acoes_nao_valem_para_o_que_nao_e_obito(cg_casa_logada):
    casa = cg_casa_logada
    con = _con(casa)
    nasc = _acervo(con, termo=1)
    con.commit()
    token = _token(_abrir(casa, "/rcpn/sirc?carga=montar"))
    for acao in ("conferido", "ja-no-sirc"):
        casa["c"].post(f"/rcpn/sirc/carga/obito/{nasc}/{acao}",
                       data={"csrf_token": token, "acao": "liberar"})
    assert casa["db"].get_setting(SIRC.CHAVE_DOS_OBITOS_CONFERIDOS, "") == ""
    assert _con(casa).execute("SELECT COUNT(*) FROM ge_envios").fetchone()[0] == 0


@pytest.mark.parametrize("rota", ["conferido", "ja-no-sirc"])
def test_quem_nao_e_admin_recebe_403(cg_casa, rota):
    from conftest import cg_login
    con = _con(cg_casa)
    aid = _acervo(con, especie="OBITO", termo=1, nome="FULANO INVENTADO")
    con.commit()
    cg_casa["db"].create_user("balcao", "BALCAO INVENTADO", "Senha#12345",
                              "USER")
    c = cg_casa["c"]
    cg_login(c, "balcao", "Senha#12345")
    token = _token(_abrir(cg_casa))
    r = c.post(f"/rcpn/sirc/carga/obito/{aid}/{rota}",
               data={"csrf_token": token, "acao": "liberar"})
    assert r.status_code == 403
    assert cg_casa["db"].get_setting(SIRC.CHAVE_DOS_OBITOS_CONFERIDOS, "") == ""
    assert _con(cg_casa).execute("SELECT COUNT(*) FROM ge_envios").fetchone()[0] == 0


# ------------------------------------------------ o registro do envio do lote

def _lote_na_tela(casa, termos=(1, 2)):
    con = _con(casa)
    ids = [_acervo(con, termo=t, data_ato=f"1980-05-0{t}") for t in termos]
    # a carga de antes, de outro assento, chegou ao 066
    con.commit()
    GENV.registrar(con, "SIRC", registrado_por="teste",
                   protocolo="SIRC-Web 04/12/2026, carga-acervo-066 "
                             "(arquivo 0123abcd…)",
                   referencias=["rc_assentos:999999:1970-01-01"])
    html = _abrir(casa, "/rcpn/sirc?carga=montar")
    assinatura = re.search(r'name="assinatura" value="([0-9a-f]{12})"',
                           html).group(1)
    return ids, _token(html), assinatura


def _registrar(casa, token, assinatura, inseridos):
    return casa["c"].post("/rcpn/sirc/carga/arquivo/1/registrar",
                          data={"csrf_token": token, "assinatura": assinatura,
                                "inseridos": str(inseridos)})


def _envios_da_carga(casa, ids):
    return _con(casa).execute(
        "SELECT referencia, protocolo, situacao, canal FROM ge_envios "
        "WHERE referencia IN (%s) ORDER BY referencia" % ",".join(
            f"'rc_assentos:{i}:1980-05-0{n}'" for n, i in enumerate(ids, 1))
    ).fetchall()


def test_registrar_o_lote_grava_o_protocolo_da_carga_e_tira_da_montagem(
        cg_casa_logada):
    import sirc_alteracao_acervo as ALT
    casa = cg_casa_logada
    ids, token, assinatura = _lote_na_tela(casa)
    mrc = casa["c"].post("/rcpn/sirc/carga/arquivo/1/mrc",
                         data={"csrf_token": token,
                               "assinatura": assinatura}).data
    r = _registrar(casa, token, assinatura, 2)
    assert r.status_code == 302
    envios = _envios_da_carga(casa, ids)
    assert len(envios) == 2
    protocolos = {e["protocolo"] for e in envios}
    assert len(protocolos) == 1
    protocolo = protocolos.pop()
    md5 = __import__("hashlib").md5(mrc).hexdigest()
    assert re.fullmatch(r"SIRC-Web \d{2}/\d{2}/\d{4}, carga-acervo-067 "
                        rf"\(arquivo {md5}\)", protocolo)
    assert all((e["situacao"], e["canal"]) == (GENV.ENVIADO, "PORTAL")
               for e in envios)
    # a alteração do acervo reconhece a inclusão, com o hash do .mrc baixado
    assert ALT.inclusao_da_carga(protocolo) == {"carga": "carga-acervo-067",
                                                 "hash": md5}
    with casa["db"].connect() as con:
        inclusao = ALT.elegibilidade(con, ids[0])["inclusao"]
    assert inclusao and inclusao["hash"] == md5
    # e a próxima montagem não oferece de novo
    c = _carga(_con(casa))
    assert (c["ja_enviados"], c["faltam"], c["lotes"]) == (2, 0, [])
    feito = _auditorias(casa, "SIRC_CARGA_LOTE_REGISTRADO")
    assert len(feito) == 1 and "carga-acervo-067" in feito[0]["details"]
    assert feito[0]["username_snapshot"] == "mario"


def test_registrar_duas_vezes_e_recusado(cg_casa_logada):
    casa = cg_casa_logada
    ids, token, assinatura = _lote_na_tela(casa)
    assert _registrar(casa, token, assinatura, 2).status_code == 302
    r = _registrar(casa, token, assinatura, 2)
    assert r.status_code == 302 and "carga=montar" in r.headers["Location"]
    assert len(_envios_da_carga(casa, ids)) == 2
    assert len(_auditorias(casa, "SIRC_CARGA_LOTE_REGISTRADO")) == 1


def test_o_mesmo_arquivo_nao_se_registra_de_novo(cg_casa):
    con = _con(cg_casa)
    _acervo(con, termo=1)
    c = _carga(con)
    md5 = SIRC.md5_do_mrc(c["lotes"][0]["xml"], cns="000000")
    assert not SIRC.lote_ja_registrado(con, md5)
    GENV.registrar(con, "SIRC", registrado_por="teste",
                   protocolo=SIRC.protocolo_do_lote(5, md5,
                                                    __import__("datetime").date(2026, 12, 10)),
                   referencias=["rc_assentos:999999:1970-01-01"])
    assert SIRC.lote_ja_registrado(con, md5)
    assert SIRC.proximo_numero_da_carga(con) == 6


@pytest.mark.parametrize("inseridos", ["1", "", "3"])
def test_so_se_registra_o_lote_aceito_inteiro(cg_casa_logada, inseridos):
    casa = cg_casa_logada
    ids, token, assinatura = _lote_na_tela(casa)
    assert _registrar(casa, token, assinatura, inseridos).status_code == 302
    assert _envios_da_carga(casa, ids) == []
    assert not _auditorias(casa, "SIRC_CARGA_LOTE_REGISTRADO")


def test_registrar_o_lote_pede_admin(cg_casa):
    from conftest import cg_login
    con = _con(cg_casa)
    ids = [_acervo(con, termo=1, data_ato="1980-05-01")]
    con.commit()
    cg_casa["db"].create_user("balcao", "BALCAO INVENTADO", "Senha#12345",
                              "USER")
    cg_login(cg_casa["c"], "balcao", "Senha#12345")
    html = _abrir(cg_casa, "/rcpn/sirc?carga=montar")
    assert "Registrar o envio" not in html
    assinatura = re.search(r'name="assinatura" value="([0-9a-f]{12})"',
                           html).group(1)
    r = _registrar(cg_casa, _token(html), assinatura, 1)
    assert r.status_code == 403
    assert _envios_da_carga(cg_casa, ids) == []
