"""Assento já lavrado no livro de papel: livro, folha e termo, sem lavrar.

A tela «Digitar … já lavrado» gravava origem ACERVO e passava por
`lavrar_assento`, que consumia a numeração da casa. Agora grava o que foi
digitado, com origem ARQUIVO, sem ato e sem selo.
"""
from __future__ import annotations

import re

import pytest
from bd_nativo import banco

import rc_assento as RC

SENHA = "Senha#12345"


def _token(html: str) -> str:
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)[1]


def _numeracao(casa):
    with casa["db"].connect() as c:
        bd = banco(c)
        nums = tuple((r["serie"], r["proximo"]) for r in bd.ler(
            "SELECT serie, proximo FROM nu_numeracao ORDER BY serie"))
        folhas = tuple((r["id"], r["folha_atual"]) for r in bd.ler(
            "SELECT id, folha_atual FROM nu_livros ORDER BY id"))
        atos = bd.valor("SELECT count(*) FROM rc_atos")
    return nums, folhas, atos


def _post(client, especie, **campos):
    html = client.get(f"/rcpn/novo/{especie}?do_acervo=1").get_data(as_text=True)
    data = {
        "csrf_token": _token(html),
        "do_acervo": "1",
        "acao": "incluir_papel",
        "livro_papel": campos.pop("livro"),
        "folha_papel": campos.pop("folha"),
        "termo_papel": campos.pop("termo"),
    }
    data.update(campos)
    return client.post(f"/rcpn/novo/{especie}?do_acervo=1", data=data,
                       follow_redirects=True)


def test_as_tres_telas_pedem_livro_folha_e_termo(cg_casa_logada):
    c = cg_casa_logada["c"]
    for especie, letra in (("nascimento", "A-12"), ("casamento", "B-3"), ("obito", "C-3")):
        html = c.get(f"/rcpn/novo/{especie}?do_acervo=1").get_data(as_text=True)
        assert "Incluir assento do papel" in html
        assert 'name="livro_papel"' in html
        assert 'name="folha_papel"' in html
        assert 'name="termo_papel"' in html
        assert "48 ou 48v" in html
        assert "saem da lavratura" not in html
        assert "não pede selo" in html or "não há selo" in html or "Não lavra" in html
        assert letra.split("-")[0] in html or especie == "nascimento"


@pytest.mark.parametrize("especie,livro,folha,termo,extras", [
    ("nascimento", "12", "48v", "7", {
        "pessoa_nome": "PESSOA EXEMPLO",
        "naturalidade_declarada": "Cidade Exemplo/MA",
        "registro_tardio": "1",
        "data_ato": "1991-04-02",
    }),
    ("casamento", "B-4", "48", "15", {
        "nubente1_nome": "PESSOA EXEMPLO UM",
        "nubente2_nome": "PESSOA EXEMPLO DOIS",
        "nubente1_naturalidade_cidade": "Cidade Exemplo",
        "nubente1_naturalidade_uf": "MA",
    }),
    ("obito", "3", "048V", "9", {
        "pessoa_nome": "PESSOA EXEMPLO",
        "pessoa_naturalidade_cidade": "Cidade Exemplo",
        "pessoa_naturalidade_uf": "MA",
    }),
])
def test_grava_o_papel_sem_lavrar_nem_andar_a_numeracao(
        cg_casa_logada, monkeypatch, especie, livro, folha, termo, extras):
    def boom(*_a, **_k):
        raise AssertionError("a inclusão do papel não pode lavrar")

    monkeypatch.setattr(RC, "lavrar_assento", boom)
    casa = cg_casa_logada
    antes = _numeracao(casa)
    r = _post(casa["c"], especie, livro=livro, folha=folha, termo=termo, **extras)
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "Assento do livro de papel incluído" in html
    assert "Assento lavrado no Livro" not in html
    assert _numeracao(casa) == antes
    with casa["db"].connect() as c:
        bd = banco(c)
        a = bd.um("SELECT * FROM rc_assentos ORDER BY id DESC LIMIT 1")
        assert a["origem"] == "ARQUIVO"
        assert a["especie"] == especie.upper()
        assert a["numero"] == int(termo)
        assert json_folha(a) == ("48v" if "v" in folha.lower() else "48")
        assert bd.valor("SELECT count(*) FROM rc_atos WHERE assento_id=%s", (a["id"],)) == 0
        aud = bd.um(
            "SELECT username_snapshot FROM audit_logs "
            "WHERE action='RCPN_ACERVO_PAPEL' AND entity_id=%s", (a["id"],))
        assert aud["username_snapshot"] == "MARIO EXEMPLO DOS SANTOS"
        if especie == "nascimento":
            assert a["livro_volume"] == "A-12"
            assert a["registro_tardio"] == 1
            assert a["data_ato"] == "1991-04-02"
            pessoa = bd.um(
                "SELECT naturalidade_cidade, naturalidade_uf FROM rc_pessoas "
                "WHERE assento_id=%s AND papel='REGISTRADO'", (a["id"],))
            assert pessoa["naturalidade_cidade"] == "Cidade Exemplo"
            assert pessoa["naturalidade_uf"] == "MA"
        elif especie == "casamento":
            assert a["livro_volume"] == "B-4"
            nubente = bd.um(
                "SELECT naturalidade_cidade FROM rc_pessoas "
                "WHERE assento_id=%s AND papel='NUBENTE1'", (a["id"],))
            assert nubente["naturalidade_cidade"] == "Cidade Exemplo"
        else:
            assert a["livro_volume"] == "C-3"
            assert json_folha(a) == "48v"
    assert json_folha_na_ficha(html)


def json_folha(assento) -> str:
    import json
    return json.loads(assento["dados_json"])["folha"]


def json_folha_na_ficha(html: str) -> bool:
    assert "48" in html
    return True


def test_recusa_livro_e_termo_repetidos_na_mesma_especie(cg_casa_logada):
    casa = cg_casa_logada
    antes = _numeracao(casa)
    primeiro = _post(casa["c"], "nascimento", livro="A-12", folha="48", termo="7",
                     pessoa_nome="PESSOA EXEMPLO")
    assert "incluído" in primeiro.get_data(as_text=True)
    repetido = _post(casa["c"], "nascimento", livro="12", folha="49v", termo="007",
                     pessoa_nome="OUTRA PESSOA EXEMPLO")
    html = repetido.get_data(as_text=True)
    assert "Já existe um assento de nascimento no Livro A-12, termo 7" in html
    assert "Nada foi incluído" in html
    with casa["db"].connect() as c:
        assert banco(c).valor(
            "SELECT count(*) FROM rc_assentos WHERE especie='NASCIMENTO'") == 1
    # Outra espécie pode usar o mesmo número de termo: o livro é outro.
    obito = _post(casa["c"], "obito", livro="12", folha="48", termo="7",
                  pessoa_nome="PESSOA EXEMPLO")
    assert "incluído" in obito.get_data(as_text=True)
    assert _numeracao(casa) == antes


def test_folha_e_livro_invalidos_nao_gravam(cg_casa_logada):
    casa = cg_casa_logada
    html = _post(casa["c"], "nascimento", livro="B-1", folha="48", termo="1",
                 pessoa_nome="PESSOA EXEMPLO").get_data(as_text=True)
    assert "livro do papel" in html
    html = _post(casa["c"], "nascimento", livro="2", folha="48x", termo="1",
                 pessoa_nome="PESSOA EXEMPLO").get_data(as_text=True)
    assert "48 ou 48v" in html
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 0


def test_robo_inclui_sem_selar_e_a_auditoria_fica_no_responsavel(cg_casa_logada):
    from conftest import cg_login
    casa = cg_casa_logada
    casa["db"].create_user("laura", "LAURA RESPONSAVEL", SENHA, "MANAGER")
    casa["db"].create_user("robo_papel", "Robo Papel RCPN", SENHA, "USER", eh_robo=1)
    with casa["db"].transaction() as c:
        bd = banco(c)
        rid = bd.valor("SELECT id FROM users WHERE username='laura'")
        bd.escrever(
            "UPDATE users SET robo_responsavel_id=%s WHERE username='robo_papel'",
            (rid,))
    antes = _numeracao(casa)
    client = casa["app"].test_client()
    cg_login(client, "robo_papel", SENHA)
    r = _post(client, "nascimento", livro="8", folha="48v", termo="3",
              pessoa_nome="PESSOA EXEMPLO")
    assert r.status_code == 200
    assert "incluído" in r.get_data(as_text=True)
    assert _numeracao(casa) == antes
    with casa["db"].connect() as c:
        bd = banco(c)
        a = bd.um("SELECT id, origem FROM rc_assentos ORDER BY id DESC LIMIT 1")
        assert a["origem"] == "ARQUIVO"
        assert bd.valor("SELECT count(*) FROM rc_atos WHERE assento_id=%s", (a["id"],)) == 0
        aud = bd.um(
            "SELECT username_snapshot FROM audit_logs "
            "WHERE action='RCPN_ACERVO_PAPEL' AND entity_id=%s", (a["id"],))
        assert aud["username_snapshot"] == "LAURA RESPONSAVEL"
        assert "PENDENTE" not in aud["username_snapshot"]


# ------------------------- o agente que inclui: quem pediu e quem fez (D15)

AGORA_D15 = "2026-12-01T14:00:00"


def _com_robo(casa):
    db = casa["db"]
    db.create_user("laura", "LAURA EXEMPLO", SENHA, "USER")
    db.create_user("robo_acervo", "Robo do Acervo", SENHA, "USER", eh_robo=1)
    with db.transaction() as c:
        bd = banco(c)
        bd.escrever("UPDATE users SET robo_responsavel_id=(SELECT id FROM users "
                    "WHERE username='laura') WHERE username='robo_acervo'")
        return bd.valor("SELECT id FROM users WHERE username='robo_acervo'")


def _incluir(casa, robo, **mais):
    import rc_acervo_lote as L
    dados = dict(especie="CASAMENTO", livro="B-6", folha="93", termo=33,
                 nome="PESSOA UM e PESSOA DOIS", usuario_id=robo, agora=AGORA_D15,
                 pedido_por="laura", agente="Agente de Teste")
    dados.update(mais)
    with casa["db"].transaction() as c:
        return L.incluir_avulso(c, **dados)


def test_o_agente_grava_o_nome_de_quem_pediu_e_a_auditoria_diz_o_agente(cg_casa_logada):
    casa = cg_casa_logada
    r = _incluir(casa, _com_robo(casa), extras={"regime_bens": "COMUNHAO_UNIVERSAL"},
                 atos_a_margem=[{"tipo": "AVERBACAO", "natureza": "outra",
                                 "data_ato": "1990-05-01", "teor": "Averbação de divórcio."}])
    assert r["quem"] == "LAURA EXEMPLO" and r["atos_a_margem"] == 1
    with casa["db"].connect() as c:
        bd = banco(c)
        a = bd.um("SELECT * FROM rc_assentos WHERE id=%s", (r["id"],))
        ato = bd.um("SELECT * FROM rc_atos WHERE assento_id=%s", (r["id"],))
        aud = bd.um("SELECT * FROM audit_logs WHERE action='RCPN_ACERVO_PAPEL' "
                    "AND entity_id=%s", (r["id"],))
    assert a["criado_por"] == "LAURA EXEMPLO" and a["origem"] == "ARQUIVO"
    assert a["regime_bens"] == "COMUNHAO_UNIVERSAL"
    assert ato["criado_por"] == "LAURA EXEMPLO" and ato["selo"] is None
    assert aud["a_mando_de"] == "LAURA EXEMPLO (declarado pelo agente)"
    assert aud["agente"] == "Robo do Acervo"
    html = casa["c"].get(f"/rcpn/{r['id']}").get_data(as_text=True)
    assert html.count("declarado pelo agente") == 2     # o assento e a averbação
    assert "LAURA EXEMPLO (laura)" in html               # o login, só na ficha
    assert "laura" not in (a["criado_por"] + ato["criado_por"])
    assert '"pedido_por": "laura"' in aud["details"]
    assert "Agente de Teste" in aud["details"]


@pytest.mark.parametrize("pedido,trecho", [
    ("", "login de quem pediu"), ("6", "Não há usuário"), ("robo_acervo", "não pode pedir")])
def test_o_agente_sem_pessoa_de_verdade_nao_inclui(cg_casa_logada, pedido, trecho):
    import rc_acervo_lote as L
    casa = cg_casa_logada
    robo = _com_robo(casa)
    antes = _numeracao(casa)
    with pytest.raises(L.LoteError, match=trecho):
        _incluir(casa, robo, pedido_por=pedido)
    assert _numeracao(casa) == antes
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 0


def test_a_ferramenta_faz_previa_sem_gravar_e_grava_com_confirmar(cg_casa_logada, tmp_path, capsys):
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import rcpn_incluir_do_papel as T
    casa = cg_casa_logada
    _com_robo(casa)
    arq = tmp_path / "caso.json"
    arq.write_text(json.dumps({"especie": "NASCIMENTO", "livro": "A-9", "folha": "80",
                               "termo": 3052, "nome": "PESSOA EXEMPLO"}), encoding="utf-8")
    banco_do_teste = str(casa["banco"] if "banco" in casa else casa["db"].path)
    base = ["--arquivo", str(arq), "--conta", "robo_acervo", "--pedido-por", "laura",
            "--agente", "Agente de Teste", "--banco", banco_do_teste]
    assert T.main(base) == 0
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 0
    assert "nada gravado" in capsys.readouterr().out
    assert T.main(base + ["--confirmar"]) == 0
    with casa["db"].connect() as c:
        a = banco(c).um("SELECT criado_por, numero FROM rc_assentos")
    assert a["criado_por"] == "LAURA EXEMPLO" and a["numero"] == 3052
    assert T.main(base + ["--confirmar"]) == 2             # livro e termo repetidos
    arq.write_text(json.dumps({"especie": "NASCIMENTO", "livro": "A-9", "folha": "81",
                               "termo": 3053, "nome": "PESSOA EXEMPLO"}), encoding="utf-8")
    # termo novo: a recusa é pela conta de pessoa, e não por repetição
    assert T.main([x if x != "robo_acervo" else "mario" for x in base] + ["--confirmar"]) == 2
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 1


def test_a_ferramenta_recusa_campo_que_a_inclusao_nao_grava(tmp_path):
    import json
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import rcpn_incluir_do_papel as T
    arq = tmp_path / "caso.json"
    for ruim in ({"especie": "OBITO", "criado_por": "6"},
                 {"especie": "OBITO", "extras": {"criado_por": "6"}}):
        arq.write_text(json.dumps(ruim), encoding="utf-8")
        with pytest.raises(T.PedidoError):
            T.ler_pedido(arq)


def _ferramenta():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import rcpn_incluir_do_papel as T
    return T


def _caminho_do_banco(casa):
    return str(casa["banco"] if "banco" in casa else casa["db"].db_path)


def test_a_ferramenta_segura_a_trava_do_acervo_ate_o_fim(cg_casa_logada):
    """G1 da verificação do #602: em autocommit a trava se soltava na hora e o
    lote gravava o mesmo livro e termo."""
    import banco_pg
    T = _ferramenta()
    casa = cg_casa_logada
    _com_robo(casa)
    con = banco_pg.conectar(_caminho_do_banco(casa))
    try:
        T.incluir(con, {"especie": "NASCIMENTO", "livro": "A-9", "folha": "80",
                        "termo": 777, "nome": "PESSOA EXEMPLO"},
                  conta="robo_acervo", pedido_por="laura", agente="Agente de Teste",
                  agora=AGORA_D15)
        presas = banco(con).valor(
            "SELECT count(*) FROM pg_locks WHERE locktype='advisory' "
            "AND pid=pg_backend_pid() AND ((classid::bigint << 32) | objid::bigint) "
            "= hashtextextended('rc_acervo_lote', 0)")
        assert presas == 1
    finally:
        con.rollback()
        con.close()


def test_pessoa_nao_inclui_em_nome_de_outra(cg_casa_logada):
    """G2: conta de pessoa com `pedido_por` de outra gravava a outra como autora."""
    import rc_acervo_lote as L
    casa = cg_casa_logada
    robo = _com_robo(casa)
    with casa["db"].connect() as c:
        mario = banco(c).valor("SELECT id FROM users WHERE username='mario'")
    for mais in ({"usuario_id": mario, "agente": ""},
                 {"usuario_id": mario},                    # agente, mas conta de pessoa
                 {"usuario_id": robo, "agente": ""}):
        with pytest.raises(L.LoteError):
            _incluir(casa, robo, **mais)
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 0


@pytest.mark.parametrize("mudar", ["active=0", "role='AUDITOR'", "full_name=''",
                                   "full_name='6'", "full_name='Sistema'"])
def test_quem_pede_precisa_ser_pessoa_ativa_com_nome(cg_casa_logada, mudar):
    import rc_acervo_lote as L
    casa = cg_casa_logada
    robo = _com_robo(casa)
    with casa["db"].transaction() as c:
        banco(c).escrever(f"UPDATE users SET {mudar} WHERE username='laura'")
    with pytest.raises(L.LoteError):
        _incluir(casa, robo)


def test_averbacao_que_se_perderia_recusa_tudo(cg_casa_logada):
    """G3: de duas averbações, uma contida na outra, gravava uma só em silêncio."""
    import rc_acervo_lote as L
    casa = cg_casa_logada
    robo = _com_robo(casa)
    with pytest.raises(L.LoteError, match="pedidos 2, gravaria 1"):
        _incluir(casa, robo, atos_a_margem=[
            {"tipo": "AVERBACAO", "data_ato": "1990-05-01", "teor": "Averbacao de CPF"},
            {"tipo": "AVERBACAO", "data_ato": "1990-05-02",
             "teor": "Averbacao de CPF do conjuge em 2020"}])
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 0
        assert banco(c).valor("SELECT count(*) FROM rc_atos") == 0


def test_nota_sem_data_nao_ganha_a_data_de_hoje(cg_casa_logada):
    import rc_acervo_lote as L
    casa = cg_casa_logada
    robo = _com_robo(casa)
    nota = [{"tipo": "ANOTACAO", "teor": "Nota do livro."}]
    with pytest.raises(L.LoteError, match="data do registro"):
        _incluir(casa, robo, atos_a_margem=nota)
    r = _incluir(casa, robo, atos_a_margem=nota, extras={"data_ato": "1980-03-04"})
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT data_ato FROM rc_atos WHERE assento_id=%s",
                              (r["id"],)) == "1980-03-04"


def test_o_erro_nao_mostra_o_nome_da_parte(cg_casa_logada, tmp_path, capsys, monkeypatch):
    """M5: o traceback do banco trazia o nome da parte."""
    import json
    T = _ferramenta()
    casa = cg_casa_logada
    _com_robo(casa)

    def quebra(*_a, **_k):
        raise RuntimeError("INSERT ... 'NOME DE PARTE SIGILOSA'")

    monkeypatch.setattr(T, "incluir", quebra)
    arq = tmp_path / "caso.json"
    arq.write_text(json.dumps({"especie": "NASCIMENTO"}), encoding="utf-8")
    codigo = T.main(["--arquivo", str(arq), "--conta", "robo_acervo", "--pedido-por", "laura",
                     "--agente", "Agente de Teste", "--banco", _caminho_do_banco(casa)])
    saida = capsys.readouterr()
    assert codigo == 1
    assert "SIGILOSA" not in saida.out + saida.err


@pytest.mark.parametrize("campo", ["conta", "pedido_por", "agente"])
def test_a_ferramenta_exige_conta_pedido_e_agente(cg_casa_logada, campo):
    T = _ferramenta()
    casa = cg_casa_logada
    _com_robo(casa)
    dados = {"conta": "robo_acervo", "pedido_por": "laura", "agente": "Agente de Teste"}
    dados[campo] = " "
    with casa["db"].connect() as c, pytest.raises(T.PedidoError):
        T.incluir(c, {"especie": "NASCIMENTO", "livro": "A-9", "folha": "80", "termo": 1,
                      "nome": "PESSOA EXEMPLO"}, agora=AGORA_D15, **dados)


def test_so_o_responsavel_do_robo_pode_ser_declarado(cg_casa_logada):
    """Decisão do titular, 01/12/2026."""
    import rc_acervo_lote as L
    casa = cg_casa_logada
    robo = _com_robo(casa)
    with pytest.raises(L.LoteError, match="responsável cadastrado"):
        _incluir(casa, robo, pedido_por="mario")
    with casa["db"].connect() as c:
        assert banco(c).valor("SELECT count(*) FROM rc_assentos") == 0


def test_a_ficha_do_papel_da_tela_nao_diz_declarado(cg_casa_logada):
    casa = cg_casa_logada
    html = _post(casa["c"], "nascimento", livro="12", folha="48", termo="8",
                 pessoa_nome="PESSOA EXEMPLO").get_data(as_text=True)
    assert "declarado pelo agente" not in html
