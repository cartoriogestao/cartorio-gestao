"""Os envios ao PGV-CNM com o sistema de pé, banco de teste e uma ONR simulada.

A ONR daqui é um simulador no lugar do transporte HTTP: guarda o que «está lá»
e responde como o manual diz (pág. 12): inserção de quem já está volta «CNM já
registrado na <seq>», atualização de quem não está volta «Registro não
localizado na <seq>». Nada sai da máquina. CNS fictício 999999.

Os riscos que estes testes defendem: a carga inicial sair sem o clique; o ato
cair porque a fila falhou; a matrícula que já estava lá virar falha; a
encerrada que já estava lá ficar ativa no índice nacional; a falha sumir da
tela; e o processo nascer ligado.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import automacao as AU                                           # noqa: E402
import automacao_processos as PROC                               # noqa: E402
import centrais_cred as CRED                                     # noqa: E402
import centrais_http as HTTP                                     # noqa: E402
import ri_pgv_cnm as PGV                                         # noqa: E402
import ri_pgv_cnm_envios as ENV                                  # noqa: E402
from bd_nativo import banco                                      # noqa: E402

CNS = "999999"
AGORA = "2026-12-14T10:00:00"
ROTA = "/registro-imoveis/onr/pgv-cnm"


class OnrSimulada:
    """O PGV-CNM em miniatura, no lugar de `centrais_http.requisitar`."""

    def __init__(self):
        self.la: dict[int, int] = {}        # num → situação
        self.chamadas: list[dict] = []
        self.cargas: dict[str, list] = {}
        self.consultas_em_fila = 0          # quantas consultas da carga respondem 202 antes do resultado
        self.fora_do_ar = 0                 # quantas chamadas seguidas falham no transporte
        self.recusar_cns: set[int] = set()  # nums que voltam «CNS Inválido»

    def _resposta(self, status, corpo):
        texto = json.dumps(corpo)
        return HTTP.Resposta(status=status, cabecalhos={}, corpo=texto.encode(), texto=texto, json=corpo,
                             metodo="POST")

    def _aplicar(self, registros):
        erros, ok = [], 0
        for r in registros:
            n, seq = int(r["num"]), int(r["seq"])
            if n in self.recusar_cns:
                erros.append(f"CNS Inválido para {seq}")
            elif r.get("tipo", "I") == "I" and n in self.la:
                erros.append(f"CNM já registrado na {seq}")
            elif r.get("tipo") == "A" and n not in self.la:
                erros.append(f"Registro não localizado na {seq}")
            else:
                self.la[n] = int(r["situacao"])
                ok += 1
        status = "sucesso" if not erros else ("falhas" if not ok else "sucesso com falhas")
        return {"status": status, "qtdeRegistros": ok, "qtdeFalhas": len(erros), "erros": erros}

    def __call__(self, metodo, url, *, cabecalhos=None, json_corpo=None, **kw):
        assert metodo == "POST" and url.startswith("https://cnm.onr.org.br/")
        assert cabecalhos["clientId"] == "cliente-exemplo" and cabecalhos["hash"] == "segredo-exemplo"
        nome = url.rsplit("/", 1)[1]
        self.chamadas.append({"metodo": nome, "cabecalhos": dict(cabecalhos), "corpo": json_corpo})
        if self.fora_do_ar:
            self.fora_do_ar -= 1
            raise HTTP.CentralHttpError("sem rede")
        if nome == "apiRegistraCNM":
            return self._resposta(200, self._aplicar(json_corpo["lote"]["registro"]))
        if nome == "apiUploadCargaInicial":
            h = f"hash{len(self.cargas) + 1}"
            self.cargas[h] = json_corpo["lote"]["registro"]
            return self._resposta(200, {"cns": CNS, "hashImportacao": h, "qtdeRegistros": len(self.cargas[h])})
        if nome == "apiConsultaCargaInicial":
            h = cabecalhos["HashImportacao"]
            if self.consultas_em_fila:
                self.consultas_em_fila -= 1
                return self._resposta(202, {"status": "Em Fila", "hashImportacao": h})
            return self._resposta(200, self._aplicar(self.cargas[h]))
        if nome == "apiValidaCNM":
            return self._resposta(200, {"valido": PGV.CNM.confere(cabecalhos["cnm"])})
        if nome == "apiConsultaCNM":
            n = int(cabecalhos["cnm"].split(".")[2].split("-")[0])
            if n not in self.la:
                return self._resposta(422, {"status": "erro", "descricaoErro": "CNM Inválido"})
            return self._resposta(200, {"cns": CNS, "numReg": n, "livro": 2,
                                        "situacao": PGV.NOME_DA_SITUACAO[self.la[n]]})
        raise AssertionError(f"método inesperado {nome}")

    def metodos(self):
        return [c["metodo"] for c in self.chamadas]


@pytest.fixture
def casa(cg_casa_logada, monkeypatch, tmp_path):
    db = cg_casa_logada["db"]
    db.set_settings({"ri_cns": CNS})
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))
    onr = OnrSimulada()
    monkeypatch.setattr(HTTP, "requisitar", onr)
    CRED.gravar(CRED.PGVCNM, usuario="cliente-exemplo", senha="segredo-exemplo")
    with db.transaction() as con:
        AU.semear(con, datetime(2026, 12, 14, 8, 0))
    return {**cg_casa_logada, "onr": onr, "pasta": tmp_path / "programdata" / "CartorioGestao"}


def _ficha(db, numero, **mudar):
    campos = {"numero": str(numero), "livro": "2", "livro_norm": "2", "tipo_ficha": "ESTRUTURADA",
              "situacao": "ATIVA", "encerrada": 0, "origem": "TESTE", "criado_em": "2026-01-01T10:00:00"}
    campos.update(mudar)
    with db.transaction() as con:
        return int(banco(con).valor(
            f"INSERT INTO ri_matriculas ({', '.join(campos)}) VALUES ({', '.join(['%s'] * len(campos))}) "
            "RETURNING id", list(campos.values())))


def _encerrar(db, mid):
    with db.transaction() as con:
        banco(con).escrever("UPDATE ri_matriculas SET encerrada=1, situacao='ENCERRADA' WHERE id=%s", (mid,))


def _cliente():
    return PGV.Cliente(PGV.credencial_guardada())


def _fila(db, **onde):
    sql = "SELECT * FROM ri_pgv_cnm_fila"
    if onde:
        sql += " WHERE " + " AND ".join(f"{k} = %s" for k in onde)
    with db.connect() as con:
        return banco(con).ler(sql + " ORDER BY id", list(onde.values()))


def _registrados(db):
    with db.connect() as con:
        return {int(r["num"]): r for r in banco(con).ler("SELECT * FROM ri_pgv_cnm_registrados")}


def _enfileirar(db, mid, evento):
    with db.transaction() as con:
        assert ENV.enfileirar(con, mid, evento, agora=AGORA)


def _token(html):
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _post(casa, caminho, **dados):
    c = casa["c"]
    token = _token(c.get(ROTA).get_data(as_text=True))
    return c.post(caminho, data={"csrf_token": token, **dados}, follow_redirects=True)


# ------------------------------------------------------------------ o ato nunca espera


def test_a_fila_que_falha_nao_derruba_o_ato(casa):
    """Sem a tabela da fila, `enfileirar` devolve False e a transação do ato segue viva."""
    db = casa["db"]
    mid = _ficha(db, 10)
    with db.transaction() as con:
        bd = banco(con)
        bd.escrever("ALTER TABLE ri_pgv_cnm_fila RENAME TO ri_pgv_cnm_fila_fora")
        assert ENV.enfileirar(con, mid, ENV.ABERTURA, agora=AGORA) is False
        bd.escrever("UPDATE ri_matriculas SET observacao = 'o ato continuou' WHERE id = %s", (mid,))
        bd.escrever("ALTER TABLE ri_pgv_cnm_fila_fora RENAME TO ri_pgv_cnm_fila")
    with db.connect() as con:
        assert banco(con).valor("SELECT observacao FROM ri_matriculas WHERE id=%s", (mid,)) == "o ato continuou"


def test_encerrar_e_reabrir_pela_tela_poem_na_fila_sem_chamar_a_onr(casa):
    db = casa["db"]
    mid = _ficha(db, 20)
    c = casa["c"]
    token = _token(c.get(f"/registro-imoveis/{mid}").get_data(as_text=True))
    c.post(f"/registro-imoveis/{mid}/encerrar", data={"csrf_token": token, "motivo": "Unificação de teste"},
           follow_redirects=True)
    c.post(f"/registro-imoveis/{mid}/reabrir", data={"csrf_token": token, "motivo": "Reaberta para o teste"},
           follow_redirects=True)
    assert [f["evento"] for f in _fila(db, matricula_id=mid)] == [ENV.ENCERRAMENTO, ENV.REABERTURA]
    assert casa["onr"].chamadas == []


def test_abrir_matricula_nova_pela_tela_poe_na_fila(casa):
    """Só a matrícula NOVA entra na fila; a ficha de acervo (número antes da primeira do
    sistema) vai com a carga inicial."""
    import ri_schema
    _ficha(casa["db"], ri_schema.PRIMEIRA_MATRICULA_DO_SISTEMA)
    c = casa["c"]
    token = _token(c.get("/registro-imoveis/nova").get_data(as_text=True))
    c.post("/registro-imoveis/nova", data={"csrf_token": token, "logradouro": "RUA DAS FLORES"},
           follow_redirects=True)
    with casa["db"].connect() as con:
        nova = banco(con).um("SELECT id, numero FROM ri_matriculas ORDER BY id DESC LIMIT 1")
    assert int(nova["numero"]) == ri_schema.PRIMEIRA_MATRICULA_DO_SISTEMA + 1
    assert [f["evento"] for f in _fila(casa["db"], matricula_id=nova["id"])] == [ENV.ABERTURA]
    assert casa["onr"].chamadas == []


# ------------------------------------------------------------------ a conta do que falta


def test_a_diferenca_separa_o_que_vai_do_que_fica(casa):
    db = casa["db"]
    _ficha(db, 1)
    _ficha(db, 2, livro="2-A", livro_norm="2A", encerrada=1, situacao="ENCERRADA")
    _ficha(db, PGV.LIMITE_DO_NUMERO + 1, encerrada=1, situacao="ENCERRADA")
    _ficha(db, 3, cnm="999999.2.0000003-00")
    _ficha(db, 4, livro="3", livro_norm="3")
    with db.connect() as con:
        d = ENV.diferenca(con, CNS)
    assert sorted((i["num"], i["tipo"], i["situacao"]) for i in d["falta"]) == [(1, "I", 0), (2, "I", 2)]
    assert sorted(p["numero"] for p in d["pendencias"]) == ["3", str(PGV.LIMITE_DO_NUMERO + 1)]
    assert d["total"] == 4                  # o livro 3 não é deste envio


# ------------------------------------------------------------------ a carga inicial


def test_a_carga_inicial_registra_e_trata_as_que_ja_estavam(casa):
    db, onr = casa["db"], casa["onr"]
    a = _ficha(db, 1)                                         # nova, ativa
    b = _ficha(db, 2, encerrada=1, situacao="ENCERRADA")      # nova, encerrada
    c = _ficha(db, 3)                                         # já lá, ativa
    d = _ficha(db, 4, encerrada=1, situacao="ENCERRADA")      # já lá como ativa, aqui encerrada
    onr.la = {3: 0, 4: 0}
    onr.consultas_em_fila = 1
    feito = ENV.carga_inicial(db, _cliente(), cns=CNS, por="mario", agora=AGORA)
    assert feito["qtde"] == 4 and feito["hash"] == "hash1"
    assert onr.chamadas[-1]["cabecalhos"]["TipoImportacao"] == "RegistraCNM"
    assert {r["tipo"] for r in onr.chamadas[-1]["corpo"]["lote"]["registro"]} == {"I"}

    # Uma carga aberta impede outra.
    with pytest.raises(ENV.EnvioError):
        ENV.carga_inicial(db, _cliente(), cns=CNS, por="mario", agora=AGORA)

    assert ENV.consultar_carga(db, _cliente(), feito["id"], agora=AGORA, por="mario")["situacao"] == ENV.EM_FILA
    r = ENV.consultar_carga(db, _cliente(), feito["id"], agora=AGORA, por="mario")
    assert r["situacao"] == ENV.CONCLUIDO
    reg = _registrados(db)
    assert reg[1]["situacao"] == 0 and reg[2]["situacao"] == 2
    assert reg[3]["situacao"] is None and reg[3]["origem"] == ENV.JA_EXISTIA
    assert reg[4]["situacao"] is None
    # Só a encerrada que já estava lá vai para a fila, como ajuste.
    assert [(f["matricula_id"], f["evento"]) for f in _fila(db, estado=ENV.PENDENTE)] == [(d, ENV.AJUSTE)]
    assert onr.la[4] == 0
    # A fila manda a atualização, e a ONR passa a ter a encerrada.
    feito = ENV.processar_fila(db, _cliente(), cns=CNS, por="teste", agora=AGORA)
    assert feito["registrados"] == 1 and onr.chamadas[-1]["corpo"]["lote"]["registro"][0]["tipo"] == "A"
    assert onr.la[4] == 2 and _registrados(db)[4]["situacao"] == 2
    with db.connect() as con:
        assert ENV.diferenca(con, CNS)["falta"] == []
    assert {a, b, c, d}


def test_a_carga_sem_resposta_fica_escrita_e_libera_nova(casa):
    db, onr = casa["db"], casa["onr"]
    _ficha(db, 1)
    onr.fora_do_ar = 1
    with pytest.raises(ENV.EnvioError):
        ENV.carga_inicial(db, _cliente(), cns=CNS, por="mario", agora=AGORA)
    with db.connect() as con:
        envio = ENV.envios(con)[0]
        assert envio["situacao"] == ENV.SEM_RESPOSTA and ENV.carga_aberta(con) is None
    assert ENV.carga_inicial(db, _cliente(), cns=CNS, por="mario", agora=AGORA)["hash"] == "hash1"


def test_o_xml_e_o_mesmo_lote_e_nao_conta_como_registrado(casa):
    etree = pytest.importorskip("lxml.etree")
    db = casa["db"]
    _ficha(db, 1)
    _ficha(db, 2, encerrada=1, situacao="ENCERRADA")
    envio_id, conteudo = ENV.gerar_xml(db, cns=CNS, por="mario", agora=AGORA)
    esquema = etree.XMLSchema(etree.parse(str(RAIZ / "schemas" / "pgv_cnm_envioLoteModelo.xsd")))
    assert esquema.validate(etree.fromstring(conteudo))
    assert _registrados(db) == {} and casa["onr"].chamadas == []
    with db.connect() as con:
        assert {i["resultado"] for i in ENV.itens_do_envio(con, envio_id)} == {ENV.NO_ARQUIVO}


# ------------------------------------------------------------------ o envio contínuo


def test_abertura_vai_como_insercao_e_encerramento_como_atualizacao(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, 30)
    _enfileirar(db, mid, ENV.ABERTURA)
    assert ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)["registrados"] == 1
    assert onr.chamadas[-1]["corpo"]["lote"]["registro"][0] == {
        "seq": 1, "tipo": "I", "livro": 2, "num": 30, "cnm": PGV.CNM.montar(CNS, 2, 30), "situacao": 0}
    _encerrar(db, mid)
    _enfileirar(db, mid, ENV.ENCERRAMENTO)
    ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)
    enviado = onr.chamadas[-1]["corpo"]["lote"]["registro"][0]
    assert (enviado["tipo"], enviado["situacao"]) == ("A", 2) and onr.la[30] == 2
    assert {f["estado"] for f in _fila(db)} == {ENV.ENVIADO}


def test_aberta_e_encerrada_antes_do_envio_vai_uma_vez_ja_encerrada(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, 31)
    _enfileirar(db, mid, ENV.ABERTURA)
    _encerrar(db, mid)
    _enfileirar(db, mid, ENV.ENCERRAMENTO)
    ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)
    assert len(onr.chamadas) == 1 and onr.chamadas[0]["corpo"]["lote"]["registro"][0]["situacao"] == 2


def test_insercao_de_quem_ja_estava_vira_atualizacao_na_mesma_rodada(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, 32, encerrada=1, situacao="ENCERRADA")
    onr.la = {32: 0}
    _enfileirar(db, mid, ENV.ENCERRAMENTO)
    feito = ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)
    assert [c["corpo"]["lote"]["registro"][0]["tipo"] for c in onr.chamadas] == ["I", "A"]
    assert feito["registrados"] == 1 and onr.la[32] == 2


def test_atualizacao_de_quem_nao_estava_vira_insercao(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, 33, encerrada=1, situacao="ENCERRADA")
    with db.transaction() as con:     # esta casa achava que estava lá
        banco(con).escrever("INSERT INTO ri_pgv_cnm_registrados (livro, num, cnm, situacao, origem, atualizado_em) "
                            "VALUES (2, 33, %s, 0, 'ENVIO', %s)", (PGV.CNM.montar(CNS, 2, 33), AGORA))
    _enfileirar(db, mid, ENV.ENCERRAMENTO)
    ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)
    assert [c["corpo"]["lote"]["registro"][0]["tipo"] for c in onr.chamadas] == ["A", "I"]
    assert onr.la[33] == 2 and _registrados(db)[33]["situacao"] == 2


def test_recusa_de_dado_fica_na_tela_e_volta_pelo_botao(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, 34)
    onr.recusar_cns = {34}
    _enfileirar(db, mid, ENV.ABERTURA)
    assert ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)["falhas"] == 1
    [linha] = _fila(db)
    assert linha["estado"] == ENV.FALHA and "CNS" in linha["ultimo_erro"]
    with db.connect() as con:
        assert [i["num"] for i in ENV.itens_com_falha(con)] == [34]
    onr.recusar_cns = set()
    with db.transaction() as con:
        ENV.reenviar_fila(con, linha["id"], agora=AGORA)
    ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)
    assert onr.la == {34: 0}
    with db.connect() as con:
        assert ENV.itens_com_falha(con) == []


def test_sem_rede_volta_a_fila_e_depois_de_tres_vezes_e_falha(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, 35)
    _enfileirar(db, mid, ENV.ABERTURA)
    onr.fora_do_ar = ENV.MAXIMO_DE_TENTATIVAS
    for n in range(1, ENV.MAXIMO_DE_TENTATIVAS + 1):
        feito = ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)
        assert feito["erro"]
        [linha] = _fila(db)
        assert linha["tentativas"] == n
    assert linha["estado"] == ENV.FALHA
    with db.connect() as con:
        assert ENV.envios(con)[0]["situacao"] == ENV.SEM_RESPOSTA


def test_numero_provisorio_na_fila_e_descartado_com_motivo(casa):
    db, onr = casa["db"], casa["onr"]
    mid = _ficha(db, PGV.LIMITE_DO_NUMERO + 5)
    _enfileirar(db, mid, ENV.ABERTURA)
    assert ENV.processar_fila(db, _cliente(), cns=CNS, por="t", agora=AGORA)["descartadas"] == 1
    assert onr.chamadas == [] and "provisório" in _fila(db)[0]["ultimo_erro"]


def test_conferir_na_onr_le_a_situacao_do_que_ja_estava(casa):
    db, onr = casa["db"], casa["onr"]
    _ficha(db, 40)
    onr.la = {40: 2}           # lá está encerrada; aqui, ativa
    _ficha(db, 41)
    onr.la[41] = 0
    ENV.carga_inicial(db, _cliente(), cns=CNS, por="mario", agora=AGORA)
    ENV.consultar_cargas_abertas(db, _cliente(), agora=AGORA, por="t")
    r = ENV.conferir_na_onr(db, _cliente(), cns=CNS, agora=AGORA, por="t")
    assert r["conferidos"] == 2 and r["divergentes"] == 1
    assert [x["metodo"] for x in onr.chamadas[-2:]] == ["apiConsultaCNM", "apiConsultaCNM"]
    with db.connect() as con:
        falta = ENV.diferenca(con, CNS)["falta"]
    assert [(i["num"], i["tipo"], i["situacao"]) for i in falta] == [(40, "A", 0)]


# ------------------------------------------------------------------ o processo da central


def _rodar(casa, *, pode_agir=True):
    with casa["db"].connect() as con:
        p = dict(AU.por_codigo(con, ENV.CODIGO))
    p.update(pode_agir=pode_agir, estado={})
    ctx = PROC.Contexto(db=casa["db"], agora=datetime(2026, 12, 14, 10, 0), pasta_dados=casa["pasta"],
                        raiz=RAIZ, processo=p)
    return ENV.rodar(ctx)


def test_o_processo_nasce_desligado(casa):
    with casa["db"].connect() as con:
        p = AU.por_codigo(con, ENV.CODIGO)
    assert p is not None and not p["ativo"] and not p["pode_agir"]


def test_sem_pode_agir_o_processo_so_mede(casa):
    db = casa["db"]
    _enfileirar(db, _ficha(db, 50), ENV.ABERTURA)
    r = _rodar(casa, pode_agir=False)
    assert "só medi" in r["relato"] and casa["onr"].chamadas == []


def test_o_processo_manda_a_fila_e_nunca_a_carga_inicial(casa):
    db, onr = casa["db"], casa["onr"]
    _ficha(db, 60)                                   # do acervo, fora da fila
    _enfileirar(db, _ficha(db, 61), ENV.ABERTURA)
    r = _rodar(casa)
    assert r["situacao"] == "OK" and "1 registrada" in r["relato"]
    assert "apiUploadCargaInicial" not in onr.metodos() and onr.la == {61: 0}


def test_o_processo_le_a_carga_aberta(casa):
    db, onr = casa["db"], casa["onr"]
    _ficha(db, 70)
    ENV.carga_inicial(db, _cliente(), cns=CNS, por="mario", agora=AGORA)
    _rodar(casa)
    assert onr.metodos().count("apiUploadCargaInicial") == 1 and "apiConsultaCargaInicial" in onr.metodos()
    with db.connect() as con:
        assert ENV.carga_aberta(con) is None


def test_o_processo_sem_credencial_avisa_e_nao_envia(casa):
    db = casa["db"]
    CRED.apagar(CRED.PGVCNM)
    _enfileirar(db, _ficha(db, 80), ENV.ABERTURA)
    r = _rodar(casa)
    assert r["situacao"] == "AVISO" and casa["onr"].chamadas == []


# ------------------------------------------------------------------ a tela


def test_a_tela_abre_e_mostra_o_que_falta(casa):
    db = casa["db"]
    _ficha(db, 1)
    _ficha(db, PGV.LIMITE_DO_NUMERO + 2)
    html = casa["c"].get(ROTA).get_data(as_text=True)
    assert "Fazer a carga inicial" in html and "Pendências" in html and "cliente-exemplo" in html
    assert "segredo-exemplo" not in html


def test_a_carga_pela_tela_exige_a_confirmacao(casa):
    db, onr = casa["db"], casa["onr"]
    _ficha(db, 1)
    _post(casa, ROTA + "/carga")
    assert onr.chamadas == []
    html = _post(casa, ROTA + "/carga", confirmo="1").get_data(as_text=True)
    assert onr.metodos() == ["apiUploadCargaInicial"] and "hash1" in html


def test_a_credencial_pela_tela_fica_fora_do_banco(casa):
    _post(casa, ROTA + "/credencial", client_id="outro-cliente", hash="outro-segredo")
    assert CRED.credencial(CRED.PGVCNM) == ("outro-cliente", "outro-segredo")
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM settings WHERE value LIKE %s", ("%outro-segredo%",)) == 0
        assert banco(con).valor("SELECT COUNT(*) FROM audit_logs WHERE details LIKE %s", ("%outro-segredo%",)) == 0


def test_o_xml_pela_tela_baixa_o_arquivo(casa):
    _ficha(casa["db"], 1)
    r = _post(casa, ROTA + "/xml")
    assert r.mimetype == "application/xml" and b"<CNM>999999.2.0000001-14</CNM>" in r.data


def test_testar_a_credencial_so_consulta(casa):
    _ficha(casa["db"], 1)
    html = _post(casa, ROTA + "/testar").get_data(as_text=True)
    assert casa["onr"].metodos() == ["apiValidaCNM"] and "Nada foi registrado" in html


def test_quem_nao_e_admin_nem_gerente_nao_entra(casa):
    casa["db"].create_user("balcao", "BALCAO EXEMPLO", "Senha#12345", "USER")
    from conftest import cg_login
    c = casa["app"].test_client()
    cg_login(c, "balcao", "Senha#12345")
    assert c.get(ROTA).status_code in (302, 403)
