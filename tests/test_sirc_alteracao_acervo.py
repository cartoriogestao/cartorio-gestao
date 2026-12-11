"""A alteração do acervo pela API, um assento por vez (`sirc_alteracao_acervo`).

O QUE ESTES TESTES GUARDAM
    · cada recusa de elegibilidade: origem, situação, sem ato pendente, sem a
      inclusão por arquivo, outra entrada no SIRC (CRC, «já constava», já no
      SIRC, alteração anterior) e a tentativa sem desfecho;
    · a régua do complemento (OUTROS vazio, menos de 10, mais de 1.000, texto
      inventado) retém, sem cortar nem completar; e os blocos na ordem do XSD;
    · o `.mrc` abre (o inverso de `arquivo_mrc`) só com o hash do envio;
    · a comparação recusa campo a menos, a mais e valor diferente, e deixa só o
      bloco dos atos e o `nomeEspecial` que a inclusão não levava;
    · ACEITO fecha a cobrança do #738; RECUSADO e INCERTO não; o INCERTO nasce
      antes da chamada e bloqueia até um ADMIN conferir; 60 s entre envios;
    · só o ADMIN, e a tela mostra a comparação antes do botão;
    · a régua da pendência e a lista, escritas no módulo porque a produção não
      tem o #738, são as MESMAS do gestor (`test_a_regua_e_a_do_gestor`).

SÓ NA MAIN: `test_a_regua_e_a_do_gestor` (e a conferência cruzada de
`_cobrado`, que se cala onde o gestor não tem o #738) leem
`gestor_conferencia.regra_sirc_alteracao_do_acervo`, `_ultimo_envio_da_alteracao`
e `segue_devida`. O resto roda também sobre os arquivos da produção.

**O SIRC nunca é chamado**: `sirc_cliente.enviar` é trocado em todo teste que
envia. Nomes e matrículas daqui são inventados.
"""
from __future__ import annotations

import hashlib
import io
import re
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import gestor_conferencia as GC                                  # noqa: E402
import rc_matricula as RCM                                       # noqa: E402
import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_cliente as SC                                        # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from gestor_schema import init_gestor_schema                     # noqa: E402

pytestmark = pytest.mark.lento

CNS = "000000"
SENHA = "Senha#12345"
AGORA = "2026-08-20T09:00"
# O ATO PADRÃO NÃO MUDA DADO (09/12/2026): administrativo, motivo OUTROS, com o
# complemento. O que muda dado (art. 110) tem régua própria — ver
# `test_sirc_alteracao_acervo_muda_dado.py`.
TEXTO_DO_ATO = ("Averbação de nota administrativa à margem do termo, a "
                "requerimento do registrado, sem alteração dos dados do registro")


@pytest.fixture()
def casa(cg_casa_logada, monkeypatch):
    con = _con(cg_casa_logada)
    con.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('ri_cns', ?)", (CNS,))
    init_gestor_schema(con)
    con.commit()
    monkeypatch.setattr(SC, "_ULTIMO_ENVIO", None)

    def _nunca(*a, **k):
        raise AssertionError("o teste chamou o SIRC de verdade")
    monkeypatch.setattr(SC, "_bater", _nunca)
    return cg_casa_logada


def _con(casa):
    con = sqlite3.connect(casa["banco"])
    con.row_factory = sqlite3.Row
    return con


def _nascimento(casa, *, nome="LUCAS INVENTADO ROCHA", numero=41,
                origem="IMPORTACAO", ato=TEXTO_DO_ATO, data_do_ato="2026-10-20"):
    """Um nascimento do acervo, com pai e mãe e (se `ato`) uma averbação."""
    con = _con(casa)
    matricula = RCM.compor(cns=CNS, ano=1980, livro_tipo="1", livro=7,
                           folha=100 + numero, termo=5000 + numero)
    cur = con.execute(
        """INSERT INTO rc_assentos (serie, especie, numero, nome, data_ato,
               data_fato, situacao, origem, criado_em, matricula,
               ibge_local_nascimento)
           VALUES ('RC_A','NASCIMENTO',?,?,'1980-05-10','1980-05-01','ATIVO',?,?,?,1)""",
        (numero, nome, origem, AGORA, matricula))
    aid = int(cur.lastrowid)
    for papel, pessoa, sexo in (("REGISTRADO", nome, "M"),
                                ("PAI", "JOSE CARLOS EXEMPLO", "M"),
                                ("MAE", "ANA FICTICIA LIMA", "F")):
        con.execute("INSERT INTO rc_pessoas (assento_id, papel, nome, nome_norm, "
                    "sexo, criado_em) VALUES (?,?,?,?,?,?)",
                    (aid, papel, pessoa, pessoa.lower(), sexo, AGORA))
    if ato is not None:
        _ato(con, aid, fundamento=ato, data_ato=data_do_ato)
    con.commit()
    return aid


def _ato(con, aid, *, tipo="AVERBACAO", data_ato="2026-10-20",
         fundamento=TEXTO_DO_ATO, origem="MANUAL"):
    con.execute("INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, "
                "origem, criado_em) VALUES (?,?,?,?,?,?)",
                (aid, tipo, data_ato, fundamento, origem, AGORA))


def _xml_da_inclusao(casa, *ids) -> str:
    """O lote da carga do acervo como subiu em 04/12 — antes do #770, sem a
    marca do nome especial."""
    con = _con(casa)
    carga = [{**dict(con.execute(
        "SELECT id, id AS assento_id, especie AS tipo, numero, nome, data_ato, "
        "data_fato, matricula, hora_fato, dnv, cpf_registrado, regime_bens "
        "FROM rc_assentos WHERE id=?", (i,)).fetchone()), "onde": "rc_assentos"}
        for i in ids]
    m = SIRC.montar(con, carga, cns=CNS)
    assert not m["retidos"], m["retidos"]
    return re.sub(r"<nomeEspecial>[^<]*</nomeEspecial>", "", m["lotes"][0]["xml"])


def _subiu(casa, aid, xml=None, *, protocolo=None, outros=()):
    """Anota a inclusão por arquivo em `ge_envios` e devolve o `.mrc`."""
    mrc = SIRC.arquivo_mrc(xml or _xml_da_inclusao(casa, aid, *outros), cns=CNS)
    h = hashlib.md5(mrc).hexdigest()[:8]
    _envio(casa, f"rc_assentos:{aid}:1980-05-10",
           protocolo or f"SIRC-Web 04/12/2026, carga-acervo-001 (arquivo {h}…)")
    return mrc


def _envio(casa, referencia, protocolo, *, situacao="ENVIADO", origem="BALCAO",
           registrado_em="2026-12-04T20:25:03"):
    con = _con(casa)
    con.execute(
        """INSERT INTO ge_envios (central, referencia, canal, situacao, protocolo,
               quantos, enviado_em, registrado_em, registrado_por, origem)
           VALUES ('SIRC',?,'PORTAL',?,?,1,?,?,'quem subiu',?)""",
        (referencia, situacao, protocolo, registrado_em, registrado_em, origem))
    con.commit()


def _preparar(casa, aid, mrc=None):
    with casa["db"].connect() as con:
        return ALTA.preparar(con, aid, cns=CNS, mrc=mrc)


def _linhas_da_tela(casa, aid):
    return [dict(r) for r in _con(casa).execute(
        "SELECT * FROM ge_envios WHERE origem=? AND referencia LIKE ? ORDER BY id",
        (ALTA.ORIGEM_DA_TELA, f"rc_atos:{aid}:%")).fetchall()]


def _cobrado_pelo_gestor(con, aid) -> bool:
    return any(x["chave"].startswith(f"SIRC:rc_atos:{aid}:")
               for x in GC.regra_sirc_alteracao_do_acervo(con, date(2026, 12, 9)))


def _cobrado(casa, aid) -> bool:
    """A pendência como a tela a vê. Onde há o #738 (a main), o gestor tem de
    dizer o mesmo; na produção ele não existe, e a tela vale pela régua dela."""
    con = _con(casa)
    aqui = any(x["assento_id"] == aid for x in ALTA.pendentes(con))
    if hasattr(GC, "regra_sirc_alteracao_do_acervo"):
        assert aqui == _cobrado_pelo_gestor(con, aid)
    return aqui


def _relatorio(matricula, ok="true", operacao="ALTERACAO", mensagem=""):
    return ("<relatorioProcessamento><resultadoAlteracaoRegistroCivil>"
            f"<matricula>{matricula}</matricula><mensagem>{mensagem}</mensagem>"
            f"<operacao>{operacao}</operacao><operacaoSucesso>{ok}</operacaoSucesso>"
            "</resultadoAlteracaoRegistroCivil></relatorioProcessamento>")


def _matricula(casa, aid):
    return _con(casa).execute("SELECT matricula FROM rc_assentos WHERE id=?",
                              (aid,)).fetchone()["matricula"]


def _token(casa):
    html = casa["c"].get("/rcpn/sirc/alteracao-acervo").get_data(as_text=True)
    achado = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert achado, "a tela não trouxe csrf_token"
    return achado.group(1)


def _postar_envio(casa, aid, mrc, *, confirmo="1", digitado=None):
    return casa["c"].post(
        f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
        data={"csrf_token": _token(casa), "confirmo": confirmo,
              "matricula_digitada": digitado if digitado is not None else str(aid),
              "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
        content_type="multipart/form-data", follow_redirects=True)


class Sirc:
    """O SIRC de mentira: guarda o que recebeu e responde o que mandarem."""

    def __init__(self, casa, resposta):
        self.casa, self.resposta, self.chamadas, self.linhas_na_hora = casa, resposta, [], []

    def enviar(self, especie, conteudo, *, cns, prazo=120, pasta=None):
        self.chamadas.append((especie, conteudo, cns))
        self.linhas_na_hora.append([dict(r) for r in _con(self.casa).execute(
            "SELECT situacao, protocolo FROM ge_envios WHERE origem=?",
            (ALTA.ORIGEM_DA_TELA,)).fetchall()])
        if isinstance(self.resposta, Exception):
            raise self.resposta
        return self.resposta(conteudo) if callable(self.resposta) else self.resposta


def _sirc(casa, monkeypatch, resposta):
    s = Sirc(casa, resposta)
    monkeypatch.setattr(SC, "enviar", s.enviar)
    return s


# ------------------------------------------------ o caminho bom, e a tela


def test_o_assento_elegivel_monta_compara_e_so_entao_pode_ir(casa):
    aid = _nascimento(casa)
    outro = _nascimento(casa, nome="OUTRO EXEMPLO DE TAL", numero=42, ato=None)
    mrc = _subiu(casa, aid, outros=(outro,))
    sem = _preparar(casa, aid)
    assert sem["recusas"] == [] and sem["retidos"] == [], (sem["recusas"], sem["retidos"])
    assert sem["xml"] and not sem["pode_enviar"]          # falta a conferência
    assert sem["referencia"] == f"rc_atos:{aid}:2026-10-20"
    assert ALTA.fora_do_xsd("NASCIMENTO", sem["xml"]) == []
    com = _preparar(casa, aid, mrc)
    assert com["erro_do_mrc"] == ""
    assert com["comparacao"]["recusas"] == [], com["comparacao"]["recusas"]
    assert com["comparacao"]["iguais"] > 20
    permitidas = [x["campo"] for x in com["comparacao"]["permitidas"]]
    assert "averbacoesNascimento[1]" in permitidas
    assert "nomeEspecial" in permitidas
    assert com["pode_enviar"]


def test_a_tela_mostra_a_comparacao_antes_do_botao(casa):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    c = casa["c"]
    antes = " ".join(c.get(f"/rcpn/{aid}/sirc-alteracao-acervo").get_data(as_text=True).split())
    assert "Conferir contra o arquivo da inclusão" in antes
    assert "Enviar ao SIRC</button>" not in antes
    assert TEXTO_DO_ATO in antes                           # o complemento que vai
    r = c.post(f"/rcpn/{aid}/sirc-alteracao-acervo",
               data={"csrf_token": _token(casa),
                     "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
               content_type="multipart/form-data")
    html = " ".join(r.get_data(as_text=True).split())
    assert r.status_code == 200
    assert "campo(s) iguais" in html
    assert "Diferenças permitidas (" in html and "nomeEspecial" in html
    assert "Diferenças que recusam (0)" in html
    assert html.index("A comparação") < html.index("Enviar ao SIRC</button>")


def test_a_lista_traz_o_assento_cobrado(casa):
    aid = _nascimento(casa)
    html = casa["c"].get("/rcpn/sirc/alteracao-acervo").get_data(as_text=True)
    assert f"/rcpn/{aid}/sirc-alteracao-acervo" in html


# ------------------------------------------------ a régua é a do gestor (SÓ NA MAIN)


def test_a_regua_e_a_do_gestor(casa):
    """A pendência (`_pendentes`) e a lista (`pendentes`) moram no módulo porque a
    produção não tem o #738 — e não podem se separar do gestor. Cada cenário num
    assento: o ato antes do corte, o ato de origem do acervo, o ato depois da
    alteração registrada, a dispensa, o REJEITADO que não conta, o assento que
    não é do acervo e o que não está ativo."""
    caso = {}
    caso["cobrado"] = _nascimento(casa, numero=51)
    caso["antes_do_corte"] = _nascimento(casa, numero=52, ato=None)
    caso["origem_do_acervo"] = _nascimento(casa, numero=53, ato=None)
    caso["depois_da_alteracao"] = _nascimento(casa, numero=54)
    caso["so_o_enviado"] = _nascimento(casa, numero=55)
    caso["duas_alteracoes"] = _nascimento(casa, numero=60)
    caso["dispensado"] = _nascimento(casa, numero=56)
    caso["rejeitado"] = _nascimento(casa, numero=57)
    caso["fora_do_acervo"] = _nascimento(casa, numero=58, origem="SISTEMA")
    caso["cancelado"] = _nascimento(casa, numero=59)
    con = _con(casa)
    _ato(con, caso["antes_do_corte"], data_ato="2026-08-01")
    _ato(con, caso["origem_do_acervo"], origem="ARQUIVO")
    _ato(con, caso["depois_da_alteracao"], tipo="ANOTACAO", data_ato="2026-11-05")
    _ato(con, caso["duas_alteracoes"], data_ato="2026-11-05")
    _ato(con, caso["duas_alteracoes"], tipo="RETIFICACAO", data_ato="2026-11-20")
    con.execute("UPDATE rc_assentos SET situacao='CANCELADO' WHERE id=?",
                (caso["cancelado"],))
    con.commit()
    for k in ("depois_da_alteracao", "so_o_enviado", "duas_alteracoes"):
        _envio(casa, f"rc_atos:{caso[k]}:2026-10-20", "SIRC-Web 05/12/2026: alterada")
    _envio(casa, f"rc_atos:{caso['duas_alteracoes']}:2026-11-05", "SIRC-Web 06/12/2026")
    _envio(casa, f"rc_atos:{caso['dispensado']}:2026-10-20", None,
           situacao=ALTA.DISPENSADO)
    _envio(casa, f"rc_atos:{caso['rejeitado']}:2026-10-20", "SIRC API, recusado",
           situacao="REJEITADO", origem="SISTEMA")
    # O GESTOR SÓ COBRA A ALTERAÇÃO DO ASSENTO QUE O SIRC TEM (RC017-B): todos
    # foram na carga do acervo. Sem a inclusão, a tela lista e o gestor espera.
    sem_inclusao = _nascimento(casa, numero=61)
    con = _con(casa)
    assert sem_inclusao in {x["assento_id"] for x in ALTA.pendentes(con)}
    assert sem_inclusao not in {int(x["chave"].split(":")[2]) for x in
                                GC.regra_sirc_alteracao_do_acervo(con, date(2026, 12, 9))}
    con.execute("DELETE FROM rc_atos WHERE assento_id = ?", (sem_inclusao,))
    con.commit()
    for aid in caso.values():
        _envio(casa, f"rc_assentos:{aid}:1980-05-10",
               "SIRC-Web 04/12/2026, carga-acervo-001 (arquivo 0123abcd)")

    con = _con(casa)
    gestor = {int(x["chave"].split(":")[2]): x
              for x in GC.regra_sirc_alteracao_do_acervo(con, date(2026, 12, 9))}
    tela = {x["assento_id"]: x for x in ALTA.pendentes(con)}
    assert set(tela) == set(gestor) == {caso["cobrado"], caso["depois_da_alteracao"],
                                        caso["rejeitado"], caso["duas_alteracoes"]}
    refs = GC._referencias_enviadas(con, "SIRC")
    for nome, aid in caso.items():
        assert (ALTA._ultimo_envio_da_alteracao(refs, aid)
                == GC._ultimo_envio_da_alteracao(refs, aid)), nome
        datas = [GC._dia(a["data_ato"]) for a in
                 ALTA._pendentes(con, aid, ALTA.atos_do_assento(con, aid))]
        if aid in gestor:
            x, g = tela[aid], gestor[aid]
            assert g["chave"] == f"SIRC:rc_atos:{aid}:{x['ultima']}", nome
            assert g["detalhe"].startswith(x["detalhe"]), nome   # quantos e desde
            assert datas == x["datas"], nome
            assert GC.segue_devida(con, "SIRC_ALTERACAO_ACERVO", g["chave"], set())
        elif nome not in ("fora_do_acervo", "cancelado"):  # esses a elegibilidade recusa
            assert datas == [], nome
    # o ato novo depois da alteração registrada: só ele está pendente
    assert tela[caso["depois_da_alteracao"]]["datas"] == [date(2026, 11, 5)]
    assert tela[caso["duas_alteracoes"]]["datas"] == [date(2026, 11, 20)]
    # e a linha ACEITA desta tela fecha a baixa do RC017, como a do balcão
    _envio(casa, f"rc_atos:{caso['cobrado']}:2026-10-20", "SIRC API, alteração aceita",
           origem=ALTA.ORIGEM_DA_TELA)
    assert not GC.segue_devida(_con(casa), "SIRC_ALTERACAO_ACERVO",
                               gestor[caso["cobrado"]]["chave"], set())
    assert caso["cobrado"] not in {x["assento_id"] for x in ALTA.pendentes(_con(casa))}


# ------------------------------------------------ elegibilidade


def test_recusa_o_assento_que_nao_e_do_acervo(casa):
    aid = _nascimento(casa, origem="SISTEMA")
    _subiu(casa, aid)
    assert any("não do acervo" in x for x in _preparar(casa, aid)["recusas"])


def test_recusa_o_assento_que_nao_esta_ativo(casa):
    aid = _nascimento(casa)
    _subiu(casa, aid)
    con = _con(casa)
    con.execute("UPDATE rc_assentos SET situacao='CANCELADO' WHERE id=?", (aid,))
    con.commit()
    assert "o assento não está ativo" in _preparar(casa, aid)["recusas"]


@pytest.mark.parametrize("data, origem", [("2026-08-01", "MANUAL"),  # antes do corte
                                          ("2026-10-20", "ARQUIVO")])  # do acervo
def test_recusa_sem_ato_lavrado_aqui_pendente(casa, data, origem):
    aid = _nascimento(casa, ato=None)
    con = _con(casa)
    _ato(con, aid, data_ato=data, origem=origem)
    con.commit()
    _subiu(casa, aid)
    assert any("pendente de envio" in x for x in _preparar(casa, aid)["recusas"])


def test_recusa_sem_a_inclusao_por_arquivo(casa):
    aid = _nascimento(casa)
    assert any("não há inclusão" in x for x in _preparar(casa, aid)["recusas"])


@pytest.mark.parametrize("protocolo", [
    "SIRC API, aceito: matrícula 00000001",
    "SIRC: já constava (recusado no carga-acervo-060, arquivo 067e381b…, 04/12/2026)",
    "SIRC carga-digo-002, arquivo 0a1b2c3d…, 06/12/2026 14h16: 1 inseridos, 0 erros",
])
def test_recusa_a_inclusao_que_nao_e_carga_desta_casa(casa, protocolo):
    aid = _nascimento(casa)
    _subiu(casa, aid, protocolo=protocolo)
    recusas = _preparar(casa, aid)["recusas"]
    assert any("não há inclusão" in x for x in recusas), recusas


def test_aceita_o_protocolo_da_carga_do_nome_atual(casa):
    aid = _nascimento(casa)
    xml = _xml_da_inclusao(casa, aid)
    h = hashlib.md5(SIRC.arquivo_mrc(xml, cns=CNS)).hexdigest()[:8]
    _subiu(casa, aid, xml, protocolo=(f"SIRC carga-nome-atual-001, arquivo {h}…, "
                                      "06/12/2026 14h16: 120 inseridos, 0 erros"))
    p = _preparar(casa, aid)
    assert p["recusas"] == [] and p["inclusao"]["carga"] == "carga-nome-atual-001"


@pytest.mark.parametrize("referencia, protocolo, situacao, trecho", [
    ("rc_assentos:{aid}", "CRC 01/12/2026 15h — Enviar Registros Inclusão (SIRC pela CRC)",
     "ENVIADO", "outra entrada"),
    ("rc_assentos:{aid}", "SIRC API: já estava no SIRC (mesma matrícula)",
     "JA_NO_SIRC", "já estava lá"),
    ("rc_atos:{aid}:2026-10-20", "SIRC-Web 05/12/2026: matrícula alterada",
     "ENVIADO", "já há alteração"),
    ("rc_atos:{aid}:2026-10-20", None, "DISPENSADO", "há dispensa registrada"),
])
def test_recusa_outra_entrada_no_sirc(casa, referencia, protocolo, situacao, trecho):
    aid = _nascimento(casa)
    _subiu(casa, aid)
    _envio(casa, referencia.format(aid=aid), protocolo, situacao=situacao)
    recusas = _preparar(casa, aid)["recusas"]
    assert any(trecho in x for x in recusas), recusas


def test_o_rejeitado_de_outra_origem_nao_conta(casa):
    aid = _nascimento(casa)
    _subiu(casa, aid)
    _envio(casa, f"rc_atos:{aid}:2026-10-20", "SIRC API, recusado", situacao="REJEITADO",
           origem="SISTEMA")
    assert _preparar(casa, aid)["recusas"] == []


def test_a_carga_da_crc_so_avisa(casa):
    aid = _nascimento(casa)
    _subiu(casa, aid)
    con = _con(casa)
    lote = con.execute("INSERT INTO rc_crc_lotes (canal, quantos, enviado_em) "
                       "VALUES ('MANUAL', 1, '2026-11-27T10:00')").lastrowid
    con.execute("INSERT INTO rc_crc_lote_assentos (lote_id, assento_id) VALUES (?,?)",
                (lote, aid))
    con.commit()
    p = _preparar(casa, aid)
    assert p["recusas"] == [] and any("carga da CRC" in x for x in p["avisos"])


# ------------------------------------------------ a régua do complemento


@pytest.mark.parametrize("tipo, texto, trecho", [
    ("AVERBACAO", "", "motivo OUTROS sem complemento"),
    ("AVERBACAO", "Curto", "o mínimo é 10"),
    ("AVERBACAO", "x" * 1001, "o máximo é 1000"),
    ("ANOTACAO", "", "não se inventa"),
    ("RETIFICACAO", "", "não se inventa"),
])
def test_a_regua_do_complemento_retem(casa, tipo, texto, trecho):
    aid = _nascimento(casa, ato=None)
    con = _con(casa)
    _ato(con, aid, tipo=tipo, fundamento=texto)
    con.commit()
    _subiu(casa, aid)
    p = _preparar(casa, aid)
    assert any(trecho in x for x in p["retidos"]), p["retidos"]
    assert not p["pode_enviar"]
    # T061, autorizado pelo titular em 10/12/2026: o curto (menos de 10) fica
    # retido já na remessa (`o_que_falta`), e o XML nem se monta.
    if texto and len(texto) < 10:
        assert p["xml"] == ""
    elif texto:                     # não cortou: o texto inteiro está no XML
        assert texto in p["xml"]


@pytest.mark.parametrize("texto", ["x" * 10, "y" * 1000])
def test_a_regua_aceita_os_dois_limites(casa, texto):
    aid = _nascimento(casa, ato=texto)
    _subiu(casa, aid)
    assert _preparar(casa, aid)["retidos"] == []


def test_a_averbacao_do_cpf_vai_sem_complemento(casa):
    aid = _nascimento(casa, ato="art. 347 do Código de Normas do TJMA")
    _subiu(casa, aid)
    p = _preparar(casa, aid)
    assert p["retidos"] == []
    assert p["blocos"][0]["motivo"] == "ANOTACAO_CPF"
    assert p["blocos"][0]["complemento"] is None


def test_a_referencia_interna_no_complemento_so_avisa(casa):
    # T061, autorizado pelo titular em 10/12/2026: «(assento N)» e «; pendência
    # rc_anotacoes N» saem na montagem (tests/test_sirc_complemento_t061.py);
    # o resto do texto vai ao XML, e o que sobra com cara de referência
    # interna continua só avisando.
    texto = ("Anotação de óbito, art. 106 da Lei 6.015/1973, termo 99 do livro C-1 "
             "(assento 9999); pendência rc_averbacoes 7")
    aid = _nascimento(casa, ato=None)
    con = _con(casa)
    _ato(con, aid, tipo="ANOTACAO", fundamento=texto)
    con.commit()
    _subiu(casa, aid)
    p = _preparar(casa, aid)
    sobra = texto.replace(" (assento 9999)", "")
    assert p["retidos"] == [] and sobra in p["xml"]           # não tira mais nada
    assert any("referência interna" in x for x in p["avisos"])


def test_os_blocos_vao_na_ordem_do_xsd(casa):
    aid = _nascimento(casa, ato=None)
    con = _con(casa)
    _ato(con, aid, tipo="RETIFICACAO", data_ato="2026-09-20",
         fundamento="Retificação do nome da mãe, art. 110 da Lei 6.015/1973")
    _ato(con, aid, tipo="ANOTACAO", data_ato="2026-11-01",
         fundamento="Anotação do casamento do registrado, livro B-03")
    _ato(con, aid, tipo="AVERBACAO", data_ato="2026-10-16",
         fundamento="Averbação de reconhecimento de paternidade")
    con.commit()
    _subiu(casa, aid)
    p = _preparar(casa, aid)
    assert p["retidos"] == [], p["retidos"]
    assert [b["tipo"] for b in p["blocos"]] == ["AVERBACAO", "ANOTACAO", "RETIFICACAO"]
    assert p["referencia"] == f"rc_atos:{aid}:2026-11-01"      # o ato mais novo


# ------------------------------------------------ o .mrc


def test_o_mrc_abre_e_volta_o_mesmo_xml():
    xml = '<?xml version="1.0" encoding="utf-8"?><movimentoNascimentoTO>ÁÉ</movimentoNascimentoTO>'
    mrc = SIRC.arquivo_mrc(xml, cns="999999")
    h = hashlib.md5(mrc).hexdigest()
    assert ALTA.abrir_mrc(mrc, cns="999999", hash_anotado=h[:8]) == xml


def test_o_mrc_que_nao_bate_com_o_hash_e_recusado():
    mrc = SIRC.arquivo_mrc("<x/>", cns="999999")
    errado = "0" * 8 if not hashlib.md5(mrc).hexdigest().startswith("0" * 8) else "f" * 8
    with pytest.raises(ALTA.AlteracaoAcervoError, match="não é o arquivo da inclusão"):
        ALTA.abrir_mrc(mrc, cns="999999", hash_anotado=errado)


def test_o_mrc_com_outro_cns_nao_abre():
    mrc = SIRC.arquivo_mrc("<x/>", cns="999999")
    with pytest.raises(ALTA.AlteracaoAcervoError, match="não abriu"):
        ALTA.abrir_mrc(mrc, cns="999998", hash_anotado=hashlib.md5(mrc).hexdigest()[:8])


def test_o_mrc_de_outra_inclusao_nao_serve(casa):
    aid = _nascimento(casa)
    _subiu(casa, aid)
    outro = SIRC.arquivo_mrc(_xml_da_inclusao(casa, aid) + " ", cns=CNS)
    p = _preparar(casa, aid, outro)
    assert "não é o arquivo da inclusão" in p["erro_do_mrc"] and not p["pode_enviar"]


# ------------------------------------------------ a comparação


def test_comparar_recusa_campo_a_menos_a_mais_e_valor_diferente():
    inc = {"nome": "A", "sexo": "MASCULINO", "dataRegistro": "x"}
    alt = {"nome": "B", "sexo": "MASCULINO", "cpfRegistrado": "1"}
    r = ALTA.comparar(inc, alt)
    porques = {x["campo"]: x["porque"] for x in r["recusas"]}
    assert porques == {"nome": "valor diferente",
                       "cpfRegistrado": "campo a mais: a inclusão não tinha",
                       "dataRegistro": "campo a menos: o SIRC o apagaria"}
    assert r["iguais"] == 1


def test_comparar_deixa_so_o_bloco_e_o_nome_especial():
    inc = {"nome": "A", "filiacoesNascimento[1]/nome": "P"}
    alt = {"nome": "A", "nomeEspecial": "false", "filiacoesNascimento[1]/nome": "P",
           "filiacoesNascimento[1]/nomeEspecial": "false",
           "averbacoesNascimento[1]/dataAverbacao": "d",
           "averbacoesNascimento[1]/motivoAverbacao": "OUTROS"}
    r = ALTA.comparar(inc, alt)
    assert r["recusas"] == [] and r["iguais"] == 2
    assert [x["campo"] for x in r["permitidas"]] == [
        "nomeEspecial", "filiacoesNascimento[1]/nomeEspecial", "averbacoesNascimento[1]"]


def test_o_nome_especial_diferente_da_inclusao_recusa():
    r = ALTA.comparar({"nomeEspecial": "false"}, {"nomeEspecial": "true"})
    assert [x["porque"] for x in r["recusas"]] == ["valor diferente"]


def test_a_inclusao_diferente_da_ficha_recusa(casa):
    aid = _nascimento(casa)
    xml = _xml_da_inclusao(casa, aid).replace("ANA FICTICIA LIMA", "ANA FICTICIA LIMAS")
    mrc = _subiu(casa, aid, xml)
    p = _preparar(casa, aid, mrc)
    assert [x["porque"] for x in p["comparacao"]["recusas"]] == ["valor diferente"]
    assert not p["pode_enviar"]


def test_a_inclusao_com_campo_que_a_alteracao_nao_leva_recusa(casa):
    aid = _nascimento(casa)
    xml = _xml_da_inclusao(casa, aid).replace(
        "</registroNascimentoInclusao>",
        "<observacoes2>algo</observacoes2></registroNascimentoInclusao>")
    mrc = _subiu(casa, aid, xml)
    p = _preparar(casa, aid, mrc)
    assert any(x["porque"].startswith("campo a menos") for x in p["comparacao"]["recusas"])
    assert not p["pode_enviar"]


# ------------------------------------------------ o envio e o desfecho


def test_aceito_grava_a_referencia_e_fecha_a_cobranca(casa, monkeypatch):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    assert _cobrado(casa, aid)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    html = _postar_envio(casa, aid, mrc).get_data(as_text=True)
    assert "O SIRC aceitou a alteração" in html
    assert len(s.chamadas) == 1
    especie, xml, cns = s.chamadas[0]
    assert especie == "NASCIMENTO" and cns == CNS and "<registroNascimentoAlteracao>" in xml
    # o INCERTO já estava gravado quando o SIRC foi chamado
    assert [x["situacao"] for x in s.linhas_na_hora[0]] == ["REJEITADO"]
    assert s.linhas_na_hora[0][0]["protocolo"].startswith("INCERTO:")
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["situacao"] == "ENVIADO" and linha["canal"] == "API"
    assert linha["referencia"] == f"rc_atos:{aid}:2026-10-20"
    assert linha["registrado_por"] == "MARIO EXEMPLO DOS SANTOS"
    assert linha["protocolo"].startswith("SIRC API, alteração aceita")
    assert "<registro" not in (linha["mensagem"] or "")      # o lido, e não o cru
    assert not _cobrado(casa, aid)
    auditoria = _con(casa).execute(
        "SELECT action FROM audit_logs WHERE action=?",
        ("RCPN_SIRC_ALTERACAO_ACERVO_ENVIO",)).fetchall()
    assert len(auditoria) == 1
    # e a tela não manda de novo: há alteração registrada
    assert any("já foi aceita" in x for x in _preparar(casa, aid)["recusas"])


def test_recusado_nao_fecha_e_so_volta_com_outro_xml(casa, monkeypatch):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(
        _matricula(casa, aid), ok="false", mensagem="Motivo de averbação inválido"))
    html = _postar_envio(casa, aid, mrc).get_data(as_text=True)
    assert "O SIRC RECUSOU" in html and len(s.chamadas) == 1
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["situacao"] == "REJEITADO" and linha["protocolo"].startswith("RECUSADO:")
    assert "Motivo de averbação inválido" in linha["mensagem"]
    assert _cobrado(casa, aid)
    assert any("já recusou este mesmo XML" in x for x in _preparar(casa, aid, mrc)["recusas"])
    con = _con(casa)
    con.execute("UPDATE rc_atos SET fundamento=? WHERE assento_id=?",
                (TEXTO_DO_ATO + ", conforme o requerimento", aid))
    con.commit()
    assert _preparar(casa, aid, mrc)["pode_enviar"]


@pytest.mark.parametrize("resposta", [
    SC.SircClienteError("Não consegui falar com o SIRC"),
    SC.SircRecusou("O SIRC recusou ao enviar: falha SOAP"),
    TimeoutError("caiu"),
    "<html>erro</html>",
    "LOTE_RECEBIDO",
])
def test_incerto_nao_fecha_e_bloqueia(casa, monkeypatch, resposta):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    _sirc(casa, monkeypatch, resposta)
    html = _postar_envio(casa, aid, mrc).get_data(as_text=True)
    assert "NÃO SE SABE se o SIRC recebeu" in html
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["situacao"] == "REJEITADO" and linha["protocolo"].startswith("INCERTO:")
    assert _cobrado(casa, aid)
    p = _preparar(casa, aid, mrc)
    assert p["incerto"]["id"] == linha["id"] and not p["pode_enviar"]
    assert any("SEM DESFECHO" in x for x in p["recusas"])


@pytest.mark.parametrize("relatorio", [
    lambda m: _relatorio(m, operacao="INSERCAO"),                 # operação de outra coisa
    lambda m: _relatorio("0" * 32),                               # outra matrícula
    lambda m: _relatorio(m) .replace("</relatorioProcessamento>",
                                     "<r><matricula>" + m + "</matricula><operacao>ALTERACAO"
                                     "</operacao><operacaoSucesso>false</operacaoSucesso>"
                                     "</r></relatorioProcessamento>"),  # contradiz
])
def test_o_relatorio_que_nao_se_le_e_incerto(relatorio):
    m = "12345678901234567890123456789012"
    desfecho, _ = ALTA.ler_desfecho(relatorio(m), matricula=m, referencia="rc_atos:1:2026-10-20")
    assert desfecho == ALTA.INCERTO


def test_a_tentativa_sem_desfecho_se_resolve(casa, monkeypatch):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    _sirc(casa, monkeypatch, SC.SircClienteError("caiu"))
    _postar_envio(casa, aid, mrc)
    [linha] = _linhas_da_tela(casa, aid)
    c = casa["c"]
    url = f"/rcpn/{aid}/sirc-alteracao-acervo/resolver"
    # sem nota, não resolve
    c.post(url, data={"csrf_token": _token(casa), "envio_id": linha["id"],
                      "desfecho": "NAO_CONSTA", "matricula_digitada": str(aid)})
    assert _linhas_da_tela(casa, aid)[0]["protocolo"].startswith("INCERTO:")
    c.post(url, data={"csrf_token": _token(casa), "envio_id": linha["id"],
                      "desfecho": "NAO_CONSTA", "nota": "O SIRC-Web não mostra a averbação",
                      "matricula_digitada": str(aid)})
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["protocolo"].startswith("NÃO CONSTA:") and linha["situacao"] == "REJEITADO"
    assert _cobrado(casa, aid)
    assert _preparar(casa, aid, mrc)["pode_enviar"]          # destravou


def test_a_tentativa_que_consta_fecha_a_cobranca(casa, monkeypatch):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    _sirc(casa, monkeypatch, SC.SircClienteError("caiu"))
    _postar_envio(casa, aid, mrc)
    [linha] = _linhas_da_tela(casa, aid)
    casa["c"].post(f"/rcpn/{aid}/sirc-alteracao-acervo/resolver",
                   data={"csrf_token": _token(casa), "envio_id": linha["id"],
                         "desfecho": "CONSTA", "nota": "A averbação aparece no SIRC-Web",
                         "matricula_digitada": str(aid)})
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["situacao"] == "ENVIADO"
    assert not _cobrado(casa, aid)


def test_sem_credencial_nada_vai_e_nao_bloqueia(casa, monkeypatch):
    import centrais_cred as CRED
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    _sirc(casa, monkeypatch, CRED.CredencialError("sem senha do SIRC"))
    _postar_envio(casa, aid, mrc)
    [linha] = _linhas_da_tela(casa, aid)
    assert linha["protocolo"].startswith("NÃO ENVIADO:")
    assert _preparar(casa, aid, mrc)["incerto"] is None


def test_sem_a_confirmacao_nada_vai(casa, monkeypatch):
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    _postar_envio(casa, aid, mrc, confirmo="")
    _postar_envio(casa, aid, mrc, digitado="999999")
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []


def test_sessenta_segundos_entre_envios_desta_tela(casa, monkeypatch):
    a1 = _nascimento(casa)
    a2 = _nascimento(casa, nome="PEDRO INVENTADO SOUSA", numero=43)
    mrc1, mrc2 = _subiu(casa, a1), _subiu(casa, a2)
    s = _sirc(casa, monkeypatch, "<html>sem relatório</html>")
    agora = datetime(2026, 12, 9, 10, 0, 0)
    db = casa["db"]

    def manda(aid, mrc, quando):
        return ALTA.enviar(db, aid, mrc=mrc, cns=CNS, marcado="1", digitado=str(aid),
                           registrado_por="MARIO EXEMPLO DOS SANTOS", agora=quando)
    manda(a1, mrc1, agora)
    with pytest.raises(ALTA.AlteracaoAcervoError, match="Faltam 1 s"):
        manda(a2, mrc2, agora + timedelta(seconds=59))
    assert len(s.chamadas) == 1
    manda(a2, mrc2, agora + timedelta(seconds=60))
    assert len(s.chamadas) == 2


def test_o_minuto_do_processo_tambem_vale(casa, monkeypatch):
    import time
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    s = _sirc(casa, monkeypatch, "<x/>")
    monkeypatch.setattr(SC, "_ULTIMO_ENVIO", time.monotonic())
    with pytest.raises(ALTA.AlteracaoAcervoError, match="entre dois envios"):
        ALTA.enviar(casa["db"], aid, mrc=mrc, cns=CNS, marcado="1", digitado=str(aid),
                    registrado_por="MARIO EXEMPLO DOS SANTOS")
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []


def test_so_o_admin(casa, monkeypatch):
    from conftest import cg_login
    aid = _nascimento(casa)
    mrc = _subiu(casa, aid)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    casa["db"].create_user("gerente", "GERENTE EXEMPLO", SENHA, "MANAGER")
    c = casa["app"].test_client()
    cg_login(c, "gerente", SENHA)
    assert c.get(f"/rcpn/{aid}/sirc-alteracao-acervo").status_code == 403
    assert c.get("/rcpn/sirc/alteracao-acervo").status_code == 403
    html = c.get("/rcpn/sirc").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert token, "o gerente não abriu a remessa do SIRC"
    r = c.post(f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
               data={"csrf_token": token.group(1), "confirmo": "1",
                     "matricula_digitada": str(aid),
                     "mrc": (io.BytesIO(mrc), "carga-acervo-001.mrc")},
               content_type="multipart/form-data")
    assert r.status_code == 403
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []


def test_nao_entra_na_rotina_automatica():
    import sirc_envio_auto
    texto = Path(sirc_envio_auto.__file__).read_text(encoding="utf-8")
    assert "sirc_alteracao_acervo" not in texto
