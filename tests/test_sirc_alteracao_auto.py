"""O robô da alteração do acervo no SIRC (T075-C, decisões D4 a D7 de 14/12/2026).

O QUE ESTES TESTES GUARDAM
    · o processo RCPN_SIRC_ALTERACAO nasce desligado, sem «pode agir», no
      PILOTO vazio, às 11:00 e às 16:00, até 3 por rodada, 2 h de carência;
    · D4: só vai o nascimento com só atos de CPF, inclusão nossa por arquivo,
      o `.mrc` guardado que abre, e a ÚNICA diferença o par do CPF (o número do
      teor entra, o marcador de ignorado sai), além do bloco do ato e da marca
      do nome especial em false. O resto fica na tela, com o
      motivo: ato que não é de CPF, sem arquivo guardado, outra diferença,
      número que não é o do teor, matrícula mudada (T075-B), tentativa anterior;
    · o envio é o `enviar` da tela: a linha INCERTO existe na hora da chamada,
      o desfecho é o de `ler_desfecho`, e a régua vale de novo no clique;
    · D6 e D7: 2 h depois da lavratura; no máximo 3 por rodada; 60 s entre dois
      envios ao SIRC de qualquer um, contados pelo banco (`sirc_intervalo`),
      também no robô das inclusões;
    · INCERTO para a rodada e as seguintes, e o assento não volta sozinho; a
      recusa antes de sair só acaba a rodada;
    · D5: o «CPF já foi na inclusão» nunca vai nem fecha por aqui; o
      nascimento cujo `.mrc` guardado diz o CPF «ignorado» não entra nessa
      lista; a tela mostra a lista com o botão da dispensa de «Envios às
      Centrais».

**O SIRC nunca é chamado**: `sirc_cliente.enviar` é trocado, e `_bater` estoura
se alguém o alcançar. Nomes, matrículas e CPFs daqui são inventados (o CPF é
montado com o dígito calculado).
"""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import automacao as AU                                           # noqa: E402
import automacao_processos as PROC                               # noqa: E402
import centrais_cred as CRED                                     # noqa: E402
import gestor_conferencia as GC                                  # noqa: E402
import gestor_rotina as GR                                       # noqa: E402
import identidade_do_robo as IDR                                 # noqa: E402
import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_alteracao_auto as AALT                               # noqa: E402
import sirc_carga_arquivo as SCA                                 # noqa: E402
import sirc_envio_auto as INCLUSAO                               # noqa: E402
import sirc_intervalo as SINT                                    # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    CNS, _con, _envio, _matricula, _nascimento, _relatorio, _sirc, _xml_da_inclusao,
    casa)
from test_sirc_alteracao_acervo_cpf_averbado import (            # noqa: E402
    ART_347, _cpf_ficticio, _formatado)

pytestmark = pytest.mark.lento

AGORA = datetime(2026, 12, 14, 11, 0)
CPF = _cpf_ficticio("300000003")
OUTRO_CPF = _cpf_ficticio("400000004")


# ------------------------------------------------ o cenário


def _teor(cpf: str = CPF) -> str:
    return f"Averbo neste assento o CPF n. {_formatado(cpf)}."


def _ato_de_cpf(casa, aid, *, data_ato="2026-12-10T09:00:00", teor=None,
                criado_em="2026-12-10T09:00:00"):
    con = _con(casa)
    con.execute(
        "INSERT INTO rc_atos (assento_id, tipo, data_ato, fundamento, teor, origem, "
        "criado_em) VALUES (?,?,?,?,?,?,?)",
        (aid, "AVERBACAO", data_ato, ART_347, teor or _teor(), "MANUAL", criado_em))
    con.commit()


def _ficha(casa, aid, cpf):
    con = _con(casa)
    con.execute("UPDATE rc_assentos SET cpf_registrado=? WHERE id=?", (cpf, aid))
    con.commit()


def _pela_carga(casa, aid, *, n=1, cpf_na_inclusao="", guardar=True):
    """A inclusão pela carga do acervo, montada com o CPF de então, anotada em
    `ge_envios` (enviada em 04/12) e, se `guardar`, com o `.mrc` guardado."""
    _ficha(casa, aid, cpf_na_inclusao)
    mrc = SIRC.arquivo_mrc(_xml_da_inclusao(casa, aid), cns=CNS)
    h = hashlib.md5(mrc).hexdigest()[:8]
    carga = f"carga-acervo-{n:03d}"
    _envio(casa, f"rc_assentos:{aid}:1980-05-10",
           f"SIRC-Web 04/12/2026, {carga} (arquivo {h}…)")
    if guardar:
        with casa["db"].transaction() as c:
            SCA.guardar(c, mrc, carga=carga, hash_anotado=h, especie="NASCIMENTO",
                        quantos=1, origem=SCA.IMPORTACAO, registrado_por="quem importou")
    return mrc


def _pronto(casa, *, numero=61, n=1, cpf=CPF, **ato):
    """O caso do robô: subiu SEM o CPF, e o CPF foi averbado depois, na ficha."""
    aid = _nascimento(casa, ato=None, numero=numero)
    _pela_carga(casa, aid, n=n)
    _ato_de_cpf(casa, aid, teor=_teor(cpf), **ato)
    _ficha(casa, aid, cpf)
    return aid


@pytest.fixture()
def robo(casa, monkeypatch):
    with casa["db"].transaction() as c:
        AU.semear(c, AGORA)
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)
    return casa


def _candidatos(casa, agora=AGORA):
    with casa["db"].connect() as con:
        return AALT.candidatos(con, agora=agora, cns=CNS)


def _motivo(c, aid) -> str:
    return next((m for m, ids in c["fora"].items() if aid in ids), "")


class Relogio:
    """O relógio da rodada: `dormir` o adianta, como o tempo de verdade."""

    def __init__(self, inicio=AGORA):
        self.agora, self.pausas = inicio, []

    def __call__(self):
        return self.agora

    def dormir(self, segundos):
        self.pausas.append(segundos)
        self.agora += timedelta(seconds=segundos)


def _rodar(casa, *, pode_agir=True, estado=None, alterado_em="2026-12-14T08:00:00",
           relogio=None, **parametros):
    with casa["db"].connect() as con:
        p = dict(AU.por_codigo(con, AALT.CODIGO))
    p.update(pode_agir=pode_agir, estado=estado or {}, alterado_em=alterado_em,
             parametros={**p["parametros"], **parametros})
    ctx = PROC.Contexto(db=casa["db"], agora=AGORA, pasta_dados=RAIZ, raiz=RAIZ, processo=p)
    relogio = relogio or Relogio()
    casa["relogio"] = relogio
    return AALT.rodar(ctx, dormir=relogio.dormir, relogio=relogio)


def _linhas(casa, aid):
    return [dict(r) for r in _con(casa).execute(
        "SELECT * FROM ge_envios WHERE origem=? AND referencia LIKE ? ORDER BY id",
        (ALTA.ORIGEM_DA_TELA, f"rc_atos:{aid}:%")).fetchall()]


def _auditoria(casa, aid):
    return [(r["action"], json.loads(r["details"] or "{}")) for r in _con(casa).execute(
        "SELECT action, details FROM audit_logs WHERE entity_type='rc_assentos' "
        "AND entity_id=? AND action IN (?,?) ORDER BY id",
        (aid, AALT.TENTATIVA, AALT.RESULTADO)).fetchall()]


def _aceita(casa):
    """O SIRC que aceita: o relatório diz sucesso para a matrícula de cada assento."""
    def resposta(xml):
        itens = "".join(
            _relatorio(r["matricula"]).replace("<relatorioProcessamento>", "").replace(
                "</relatorioProcessamento>", "")
            for r in _con(casa).execute("SELECT matricula FROM rc_assentos").fetchall())
        return f"<relatorioProcessamento>{itens}</relatorioProcessamento>"
    return resposta


# ------------------------------------------------ o processo


def test_nasce_desligado_sem_pode_agir_no_piloto_vazio(robo):
    with robo["db"].connect() as con:
        p = AU.por_codigo(con, AALT.CODIGO)
    assert p["ativo"] is False and p["pode_agir"] is False
    assert p["parametros"] == {"modo": "PILOTO", "piloto_ids": [], "limite_por_rodada": 3,
                               "carencia_horas": 2}
    assert p["agenda"]["horarios"] == ["11:00", "16:00"]
    assert p["setor"] == "RCPN" and int(p["max_tentativas"]) == 1
    assert AALT.CODIGO in {s["codigo"] for s in PROC.todas_as_sementes()}


def test_os_limites_nao_passam_das_decisoes():
    par = AALT._parametros({"modo": "geral", "limite_por_rodada": 10, "carencia_horas": 0,
                            "piloto_ids": ["7", "x", 8]})
    assert par == {"modo": "GERAL", "piloto": {7, 8}, "limite": 3, "carencia_h": 2}


def test_nao_ha_segundo_caminho_de_envio():
    texto = Path(AALT.__file__).read_text(encoding="utf-8")
    assert "SC.enviar" not in texto and "import sirc_cliente" not in texto
    assert "ALTA.enviar(" in texto


# ------------------------------------------------ D4: o que vai


def test_o_caso_do_cpf_averbado_vai_pelo_enviar_da_tela(robo, monkeypatch):
    aid = _pronto(robo)
    c = _candidatos(robo)
    assert [p["assento_id"] for p in c["prontos"]] == [aid], c["fora"]
    s = _sirc(robo, monkeypatch, _aceita(robo))
    r = _rodar(robo, piloto_ids=[aid])
    assert r["situacao"] == "OK", r["relato"]
    assert [(a["assento_id"], a["desfecho"]) for a in r["acoes"]] == [(aid, ALTA.ACEITO)]
    # a linha INCERTO já estava lá na hora da chamada, e depois virou ENVIADO
    assert len(s.chamadas) == 1
    assert [x["situacao"] for x in s.linhas_na_hora[0]] == [ALTA.REJEITADO]
    assert s.linhas_na_hora[0][0]["protocolo"].startswith(ALTA.INCERTO + ":")
    linhas = _linhas(robo, aid)
    assert len(linhas) == 1 and linhas[0]["situacao"] == "ENVIADO"
    assert linhas[0]["registrado_por"] == AALT.AGENTE and linhas[0]["canal"] == "API"
    # o XML que foi: o CPF na raiz, sem o marcador
    plano = ALTA.achatar(ALTA._registros(s.chamadas[0][1])[0])
    assert plano["cpf"] == CPF and "cpfIgnorado" not in plano
    assert [a for a, _ in _auditoria(robo, aid)] == [AALT.TENTATIVA, AALT.RESULTADO]
    assert _auditoria(robo, aid)[1][1]["desfecho"] == ALTA.ACEITO
    # aceita, a cobrança fecha: não está mais pendente
    assert aid not in {x["assento_id"] for x in ALTA.pendentes(_con(robo))}


def test_sem_pode_agir_so_mede(robo, monkeypatch):
    aid = _pronto(robo)
    s = _sirc(robo, monkeypatch, _aceita(robo))
    r = _rodar(robo, pode_agir=False, modo="GERAL")
    assert s.chamadas == [] and r["acoes"] == [] and "só medi" in r["relato"]
    assert r["achados"][0]["prontos"] == [aid]


def test_piloto_so_manda_o_escrito(robo, monkeypatch):
    a1 = _pronto(robo, numero=61, n=1)
    _pronto(robo, numero=62, n=2, cpf=OUTRO_CPF)
    s = _sirc(robo, monkeypatch, _aceita(robo))
    assert _rodar(robo)["acoes"] == [] and s.chamadas == []
    r = _rodar(robo, piloto_ids=[a1])
    assert [a["assento_id"] for a in r["acoes"]] == [a1] and len(s.chamadas) == 1


# ------------------------------------------------ D4: o que fica na tela


def test_ato_que_nao_e_de_cpf_fica_na_tela(robo):
    aid = _nascimento(robo, numero=63)            # a averbação de nota administrativa
    _pela_carga(robo, aid, n=3)
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_NAO_SO_CPF


def test_sem_o_arquivo_guardado_fica_na_tela(robo):
    aid = _nascimento(robo, ato=None, numero=64)
    _pela_carga(robo, aid, n=4, guardar=False)
    _ato_de_cpf(robo, aid)
    _ficha(robo, aid, CPF)
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_SEM_ARQUIVO


def test_sem_inclusao_nossa_fica_na_tela(robo):
    aid = _nascimento(robo, ato=None, numero=65)
    _envio(robo, f"rc_assentos:{aid}", "já estava no SIRC", situacao="JA_NO_SIRC")
    _ato_de_cpf(robo, aid)
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_SEM_INCLUSAO


def test_o_cpf_que_nao_e_o_do_teor_fica_na_tela(robo):
    aid = _pronto(robo, numero=66)
    _ficha(robo, aid, OUTRO_CPF)                  # a ficha diz outro número
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_COMPARACAO


def test_outra_diferenca_alem_do_cpf_fica_na_tela(robo):
    aid = _pronto(robo, numero=67)
    con = _con(robo)
    con.execute("UPDATE rc_assentos SET data_fato='1980-05-02' WHERE id=?", (aid,))
    con.commit()
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_COMPARACAO


def _p_bom(**troca):
    """Uma preparação que passa na régua, para mexer num ponto só."""
    p = {"assento": {"id": 1}, "especie": "NASCIMENTO",
         "pendentes": [{"tipo": "AVERBACAO", "natureza": "cpf_347", "teor": _teor()}],
         "atos": [{"tipo": "AVERBACAO", "natureza": "cpf_347", "teor": _teor()}],
         "matricula_mudada": None, "tentativas": [], "inclusao": {"carga": "x"},
         "recusas": [], "retidos": [], "mrc_de_onde": "guardado", "erro_do_mrc": "",
         "comparacao": {"recusas": [], "permitidas": [
             {"campo": "averbacoesNascimento[1]", "porque": "bloco"}],
             "a_confirmar": [
                 {"campo": "cpf", "inclusao": None, "alteracao": CPF,
                  "porque": ALTA.PORQUE_CPF_AVERBADO, "token": "a"},
                 {"campo": "cpfIgnorado", "inclusao": "true", "alteracao": None,
                  "porque": ALTA.PORQUE_MARCA_DO_CPF, "token": "b"}]},
         "cpf_do_ato": {"REGISTRADO": {"numero": CPF, "problema": ""}},
         "pode_enviar": True}
    p.update(troca)
    return p


def test_a_regua_ponto_a_ponto():
    assert AALT.por_que_nao_vai(_p_bom()) == ("", "")
    c = _p_bom()["comparacao"]
    casos = {
        AALT.FORA_NAO_NASCIMENTO: _p_bom(especie="OBITO"),
        AALT.FORA_MATRICULA_MUDADA: _p_bom(matricula_mudada={"assento": 1}),
        AALT.FORA_TENTATIVA_DA_API: _p_bom(tentativas=[{
            "situacao": "REJEITADO", "protocolo": "NÃO CONSTA: conferido",
            "registrado_em": "2026-12-09T10:00:00"}]),
        AALT.FORA_RETIDO: _p_bom(retidos=["o complemento passa de 1.000"]),
        AALT.FORA_SEM_ARQUIVO: _p_bom(mrc_de_onde="enviado"),
        AALT.FORA_ARQUIVO: _p_bom(erro_do_mrc="não abre"),
        AALT.FORA_BLOCO: _p_bom(atos=[{"tipo": "ANOTACAO", "teor": "casou-se"},
                                      *_p_bom()["atos"]]),
        AALT.FORA_CPF_NO_ARQUIVO: _p_bom(comparacao={**c, "a_confirmar": []}),
        # só o número, sem o marcador que sai
        AALT.FORA_OUTRA_DIFERENCA: _p_bom(comparacao={**c, "a_confirmar": c["a_confirmar"][:1]}),
        AALT.FORA_CPF_DO_TEOR: _p_bom(cpf_do_ato={"REGISTRADO": {"numero": OUTRO_CPF,
                                                                 "problema": ""}}),
        AALT.FORA_NAO_PODE: _p_bom(pode_enviar=False),
    }
    for motivo, p in casos.items():
        assert AALT.por_que_nao_vai(p)[0] == motivo, motivo
    # a marca do nome especial que a carga não levava passa só em false (não é dado)
    def especial(valor):
        return {**c, "permitidas": [*c["permitidas"], {
            "campo": "filiacoesNascimento[1]/nomeEspecial", "inclusao": None,
            "alteracao": valor, "porque": "marca"}]}
    assert AALT.por_que_nao_vai(_p_bom(comparacao=especial("false"))) == ("", "")
    assert AALT.por_que_nao_vai(_p_bom(comparacao=especial("true")))[0] == \
        AALT.FORA_OUTRA_DIFERENCA
    a_mais = {**c, "a_confirmar": [*c["a_confirmar"], {
        "campo": "conjuge1[1]/x", "porque": ALTA.PORQUE_DADO_DO_CONJUGE_NOVO, "token": "c"}]}
    assert AALT.por_que_nao_vai(_p_bom(comparacao=a_mais))[0] == AALT.FORA_OUTRA_DIFERENCA


def test_matricula_mudada_depois_do_envio_fica_na_tela(robo, monkeypatch):
    aid = _pronto(robo, numero=68)
    monkeypatch.setattr(ALTA, "_matricula_mudada",
                        lambda con, a, desde: {"assento": aid, "auditoria": 1, "em": "x"})
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_MATRICULA_MUDADA


# ------------------------------------------------ D6: a carência


def test_espera_2_horas_da_lavratura(robo):
    aid = _pronto(robo, numero=69, data_ato="2026-12-14", criado_em="2026-12-14T09:30:00")
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_CARENCIA
    assert [p["assento_id"] for p in _candidatos(robo, AGORA + timedelta(minutes=31))[
        "prontos"]] == [aid]


# ------------------------------------------------ D7: a rodada e o minuto


def test_tres_por_rodada_com_o_minuto_entre_eles(robo, monkeypatch):
    ids = [_pronto(robo, numero=70 + i, n=10 + i, cpf=_cpf_ficticio(f"5000000{i}0"))
           for i in range(4)]
    s = _sirc(robo, monkeypatch, _aceita(robo))
    r = _rodar(robo, modo="GERAL")
    assert [a["desfecho"] for a in r["acoes"]] == [ALTA.ACEITO] * 3
    assert len(s.chamadas) == 3 and len({a["assento_id"] for a in r["acoes"]}) == 3
    assert set(a["assento_id"] for a in r["acoes"]) < set(ids)
    assert robo["relogio"].pausas == [SINT.INTERVALO_SEGUNDOS + 1] * 2


def test_o_minuto_conta_o_robo_das_inclusoes(robo, monkeypatch):
    aid = _pronto(robo, numero=75)
    with robo["db"].transaction() as c:
        IDR.registrar(c, ts=(AGORA - timedelta(seconds=10)).isoformat(timespec="seconds"),
                      user_id=None, username="envio-automatico-sirc",
                      action=INCLUSAO.TENTATIVA, entity_type="rc_assentos", entity_id=1,
                      details="{}", agente=INCLUSAO.AGENTE, a_mando_de=IDR.PELO_RESPONSAVEL)
    s = _sirc(robo, monkeypatch, _aceita(robo))
    r = _rodar(robo, piloto_ids=[aid])
    assert robo["relogio"].pausas == [51] and len(s.chamadas) == 1, r["relato"]


def test_o_relogio_comum(robo):
    assert INCLUSAO.TENTATIVA in SINT.MARCAS_DE_TENTATIVA
    con = _con(robo)
    with robo["db"].connect() as c:
        assert SINT.segundos_que_faltam(c, AGORA) == 0
    # o envio pelo portal (à mão, no SIRC-Web) não conta; o da API, de quem for, conta
    _envio(robo, "rc_assentos:9", "SIRC-Web à mão", registrado_em="2026-12-14T10:59:50")
    with robo["db"].connect() as c:
        assert SINT.segundos_que_faltam(c, AGORA) == 0
    con.execute("UPDATE ge_envios SET canal='API'")
    con.commit()
    with robo["db"].connect() as c:
        assert SINT.segundos_que_faltam(c, AGORA) == 50
        assert ALTA.segundos_que_faltam(c, AGORA) == 50
        assert SINT.segundos_que_faltam(c, AGORA + timedelta(seconds=50)) == 0


def test_o_robo_das_inclusoes_espera_o_minuto_de_todos(monkeypatch):
    """Antes do PRIMEIRO envio da rodada, o das inclusões espera o minuto
    contado pelo banco (a tela ou o robô da alteração acabaram de mandar)."""
    enviados = []
    monkeypatch.setattr(INCLUSAO, "candidatos", lambda con, **k: {
        "prontos": [{"assento_id": 1}, {"assento_id": 2}], "fora": {}})
    monkeypatch.setattr(INCLUSAO, "_enviar_um",
                        lambda db, p, **k: enviados.append(p["assento_id"]) or ("ACEITO", ""))
    monkeypatch.setattr(SINT, "segundos_que_faltam", lambda con, agora: 30)
    monkeypatch.setattr(CRED, "tem", lambda *a, **k: True)

    class Db:
        def connect(self):
            from contextlib import nullcontext
            return nullcontext(None)
    ctx = SimpleNamespace(parametros={"modo": "GERAL"}, pode_agir=True, estado={},
                          processo={}, agora=AGORA, db=Db(), pasta_dados=RAIZ,
                          setting=lambda chave, padrao="": "000000")
    pausas = []
    INCLUSAO.rodar(ctx, dormir=pausas.append, relogio=lambda: AGORA)
    assert enviados == [1, 2] and pausas == [31, SINT.INTERVALO_SEGUNDOS + 1]


# ------------------------------------------------ para na dúvida


def test_incerto_para_a_rodada_e_as_seguintes_e_nao_volta(robo, monkeypatch):
    a1 = _pronto(robo, numero=76, n=21)
    a2 = _pronto(robo, numero=77, n=22, cpf=OUTRO_CPF)
    s = _sirc(robo, monkeypatch, "<html>sem relatório</html>")
    r = _rodar(robo, modo="GERAL")
    assert r["situacao"] == "ERRO" and "PAREI" in r["relato"]
    assert len(s.chamadas) == 1 and len(r["acoes"]) == 1
    primeiro = r["acoes"][0]["assento_id"]
    assert r["acoes"][0]["desfecho"] == ALTA.INCERTO and r["estado"]["parado"]
    linha = _linhas(robo, primeiro)[0]
    assert ALTA.estado(linha) == ALTA.INCERTO        # bloqueia a tela, como o da tela
    # a rodada seguinte não manda nada
    r2 = _rodar(robo, modo="GERAL", estado=r["estado"],
                alterado_em="2026-12-14T08:00:00")
    assert r2["situacao"] == "ERRO" and "PARADO" in r2["relato"] and len(s.chamadas) == 1
    # religado o «pode agir», o do INCERTO não volta sozinho; o outro vai
    s.resposta = _aceita(robo)
    r3 = _rodar(robo, modo="GERAL", estado=r["estado"], alterado_em="2026-12-14T12:00:00")
    assert [a["assento_id"] for a in r3["acoes"]] == [{a1, a2}.difference({primeiro}).pop()]
    assert _motivo(_candidatos(robo), primeiro) == AALT.FORA_JA_TENTADO


def test_recusado_tambem_para(robo, monkeypatch):
    aid = _pronto(robo, numero=78)
    _sirc(robo, monkeypatch, lambda xml: _relatorio(
        _matricula(robo, aid), ok="false", mensagem="registro com erro"))
    r = _rodar(robo, piloto_ids=[aid])
    assert r["situacao"] == "ERRO" and r["acoes"][0]["desfecho"] == ALTA.RECUSADO
    assert r["estado"]["parado"]


def test_a_regua_vale_de_novo_no_clique(robo, monkeypatch):
    """Mudou entre a triagem e o clique: nada sai, nada fica gravado, a marca da
    tentativa se desfaz e só esta rodada acaba."""
    aid = _pronto(robo, numero=79)
    s = _sirc(robo, monkeypatch, _aceita(robo))
    original, chamadas = AALT.por_que_nao_vai, []

    def regua(p):
        chamadas.append(1)
        return original(p) if len(chamadas) == 1 else (AALT.FORA_OUTRA_DIFERENCA, "mudou")
    monkeypatch.setattr(AALT, "por_que_nao_vai", regua)
    r = _rodar(robo, piloto_ids=[aid])
    assert s.chamadas == [] and _linhas(robo, aid) == []
    assert r["situacao"] == "AVISO" and "parou antes de enviar" in r["relato"]
    assert not r["estado"]
    assert [d.get("desfaz") for a, d in _auditoria(robo, aid) if a == AALT.RESULTADO] == [True]
    monkeypatch.setattr(AALT, "por_que_nao_vai", original)
    assert aid not in AALT.ja_tentados(_con(robo))


# ------------------------------------------------ D5: CPF já foi na inclusão


def test_d5_cpf_ja_na_inclusao_nunca_vai(robo, monkeypatch):
    aid = _nascimento(robo, ato=None, numero=80)
    _pela_carga(robo, aid, n=30, cpf_na_inclusao=CPF)
    _ato_de_cpf(robo, aid, data_ato="2026-12-01T10:00:00", criado_em="2026-12-01T10:00:00")
    with robo["db"].connect() as c:
        assert ALTA.cpf_foi_ignorado_na_inclusao(c, aid) is False
        assert aid in AALT._assentos_das_chaves(GC.alteracoes_de_cpf_ja_na_inclusao(c))
    assert _motivo(_candidatos(robo), aid) == AALT.FORA_D5
    s = _sirc(robo, monkeypatch, _aceita(robo))
    _rodar(robo, modo="GERAL")
    assert s.chamadas == [] and _linhas(robo, aid) == []
    assert _con(robo).execute("SELECT COUNT(*) FROM ge_envios WHERE situacao='DISPENSADO'"
                              ).fetchone()[0] == 0


def test_d5_o_que_subiu_com_o_cpf_ignorado_nao_e_ja_na_inclusao(robo):
    """A escrevente averbou o CPF antes da carga, mas a carga subiu sem ele (o
    arquivo guardado diz «ignorado»): é alteração de verdade."""
    aid = _pronto(robo, numero=81, data_ato="2026-12-01T10:00:00",
                  criado_em="2026-12-01T10:00:00")
    with robo["db"].connect() as c:
        assert ALTA.cpf_foi_ignorado_na_inclusao(c, aid) is True
        assert aid not in AALT._assentos_das_chaves(GC.alteracoes_de_cpf_ja_na_inclusao(c))
    assert [p["assento_id"] for p in _candidatos(robo)["prontos"]] == [aid]


def test_d5_sem_o_arquivo_vale_a_regua_das_datas(robo):
    aid = _nascimento(robo, ato=None, numero=82)
    _pela_carga(robo, aid, n=31, guardar=False)
    _ato_de_cpf(robo, aid, data_ato="2026-12-01T10:00:00", criado_em="2026-12-01T10:00:00")
    _ficha(robo, aid, CPF)
    with robo["db"].connect() as c:
        assert ALTA.cpf_foi_ignorado_na_inclusao(c, aid) is None
        assert aid in AALT._assentos_das_chaves(GC.alteracoes_de_cpf_ja_na_inclusao(c))


# ------------------------------------------------ a tela


def test_a_lista_mostra_o_robo_as_rodadas_e_a_d5_com_o_botao(robo, monkeypatch):
    vai = _pronto(robo, numero=83, n=40)
    fica = _nascimento(robo, numero=84)
    _pela_carga(robo, fica, n=41)
    ja = _nascimento(robo, ato=None, numero=85)
    _pela_carga(robo, ja, n=42, cpf_na_inclusao=CPF)
    _ato_de_cpf(robo, ja, data_ato="2026-12-01T10:00:00", criado_em="2026-12-01T10:00:00")
    con = _con(robo)
    with con:
        GR.gravar_achados(con, GC.regra_sirc_alteracao_do_acervo(con, date(2026, 12, 14)),
                          date(2026, 12, 14))
    _sirc(robo, monkeypatch, _aceita(robo))
    r = _rodar(robo, pode_agir=False)
    with robo["db"].transaction() as t:
        AU._criar_execucao(t, AU.por_codigo(t, AALT.CODIGO), disparo="AGENDA",
                           agendada_para=AGORA, quem=None, agora=AGORA, situacao="OK",
                           relato=r["relato"])
    html = " ".join(robo["c"].get("/rcpn/sirc/alteracao-acervo").get_data(as_text=True).split())
    assert "Robô da alteração (CPF averbado do nascimento)" in html
    assert "O que ele mandaria a seguir (0)" in html          # piloto vazio
    assert "1 pronto(s), fora da lista do piloto" in html
    assert AALT.FORA_NAO_SO_CPF in html and AALT.FORA_D5 in html
    assert "Alteração automática (PILOTO): sem «pode agir»: só medi" in html
    assert "CPF que já foi na inclusão (1)" in html
    assert 'action="/administrativo/gestor/envios/' in html
    assert 'name="quantas" value="1"' in html
    assert f"/rcpn/{vai}/sirc-alteracao-acervo" in html


# ------------------------------------------------ revisão do 07 (14/12/2026)


def _achado(casa, chave):
    con = _con(casa)
    con.execute(
        """INSERT INTO ge_achados (chave, regra, gravidade, setor, titulo, primeiro_visto_em,
               ultimo_visto_em) VALUES (?, 'MODELO_NAO_PREENCHIDO', 'CRITICO', 'RCPN', 'T',
               'a', 'a')""", (chave,))
    con.commit()


def test_rodada_que_caiu_no_meio_para_as_seguintes(robo, monkeypatch):
    """A rodada morta entre a TENTATIVA e o RESULTADO não gravou o `parado`: a
    seguinte acha a tentativa sem desfecho e para, sem mandar nada."""
    a1 = _pronto(robo, numero=91, n=31)
    a2 = _pronto(robo, numero=92, n=32, cpf=OUTRO_CPF)
    AALT._auditar(robo["db"], AALT.TENTATIVA, a1, {"referencia": "x"},
                  datetime(2026, 12, 14, 10, 0))
    s = _sirc(robo, monkeypatch, _aceita(robo))
    r = _rodar(robo, modo="GERAL")
    assert r["situacao"] == "ERRO" and "caiu no meio" in r["relato"], r["relato"]
    assert s.chamadas == [] and r["acoes"] == [] and r["estado"]["parado"]
    # a próxima, com o mesmo estado, segue parada
    r2 = _rodar(robo, modo="GERAL", estado=r["estado"])
    assert r2["situacao"] == "ERRO" and s.chamadas == []
    # religado o «pode agir» depois da queda: o da tentativa não volta sozinho
    r3 = _rodar(robo, modo="GERAL", estado=r["estado"], alterado_em="2026-12-14T23:00:00")
    assert [a["assento_id"] for a in r3["acoes"]] == [a2], r3["relato"]
    assert _motivo(_candidatos(robo), a1) == AALT.FORA_JA_TENTADO


def test_achado_critico_no_ato_fica_na_tela(robo):
    aid = _pronto(robo, numero=93, n=33)
    ato = _con(robo).execute("SELECT id FROM rc_atos WHERE assento_id=?", (aid,)).fetchone()[0]
    # a chave do SIRC leva o ASSENTO e a data: não é achado do ato
    _achado(robo, f"SIRC:rc_atos:{ato}:2026-12-10")
    assert [p["assento_id"] for p in _candidatos(robo)["prontos"]] == [aid]
    _achado(robo, f"MARCADOR:rc_atos:{ato}")
    c = _candidatos(robo)
    assert _motivo(c, aid) == AALT.FORA_CRITICO and not c["prontos"]


def test_piloto_escrito_como_texto_nao_vale():
    assert AALT._parametros({"piloto_ids": "4521"})["piloto"] == set()
    assert AALT._parametros({"piloto_ids": [4521]})["piloto"] == {4521}


def test_marca_com_hora_no_futuro_espera_so_o_minuto(monkeypatch):
    monkeypatch.setattr(SINT, "ultimo_envio", lambda con, agora: agora + timedelta(hours=1))
    assert SINT.segundos_que_faltam(None, AGORA) == SINT.INTERVALO_SEGUNDOS
