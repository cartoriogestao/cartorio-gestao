"""A régua FECHADA do robô — revisão de segurança dos PRs abertos, 26/10/2026.

Achado transversal 1: a guarda do robô era uma lista de VEDADAS por prefixo
(`selo_robo.ROTAS_VEDADAS_AO_ROBO`) e não cobria rota nova. Agora o robô só
entra no que está em `rotas_do_robo.ROTAS_PERMITIDAS_AO_ROBO`; o resto é 403, e
a vedada vence a permitida.

O VARREDOR é `test_toda_rota_fora_da_lista_e_403_para_o_robo`: ele percorre o
`url_map` INTEIRO, e por isso pega a rota que nascer amanhã sem ninguém
lembrar de escrever teste para ela.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

SENHA = "Senha#12345"


# ------------------------------------------------------------ só a régua


def test_rota_sem_nome_fica_fora():
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(None) is False
    assert SR.rota_permitida_ao_robo("") is False
    assert SR.rota_permitida_ao_robo("   ") is False


def test_rota_que_nao_esta_na_lista_fica_fora():
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo("rota_que_ainda_vai_nascer") is False


def test_rota_da_lista_entra():
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo("dashboard") is True
    assert SR.rota_permitida_ao_robo("notas_reconhecimento") is True


def test_vedada_vence_permitida(monkeypatch):
    """Um nome de gente posto na lista por engano continua barrado."""
    import rotas_do_robo as RR
    import selo_robo as SR
    monkeypatch.setattr(RR, "ROTAS_PERMITIDAS_AO_ROBO",
                        RR.ROTAS_PERMITIDAS_AO_ROBO | {"users", "caixa_abrir"})
    assert SR.rota_permitida_ao_robo("users") is False
    assert SR.rota_permitida_ao_robo("caixa_abrir") is False


def test_nenhuma_permitida_cai_numa_vedada():
    """A lista permitida não carrega nome que as vedadas já barram — se
    carregasse, ela mentiria sobre o que o robô alcança."""
    import rotas_do_robo as RR
    import selo_robo as SR
    em_conflito = sorted(n for n in RR.ROTAS_PERMITIDAS_AO_ROBO
                         if SR.rota_vedada_ao_robo(n))
    assert em_conflito == []


def test_a_lista_e_fechada_e_nao_um_prefixo():
    """A lista é de NOMES inteiros: um prefixo aceitaria a rota nova do mesmo
    módulo, que é exatamente o buraco que esta régua fecha."""
    import rotas_do_robo as RR
    assert isinstance(RR.ROTAS_PERMITIDAS_AO_ROBO, frozenset)
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo("notas_reconhecimento_que_nao_existe") is False


# ------------------------------------------------------ a lista negra

#: Palavras que, no nome de uma rota, dizem que ela desfaz, manda para fora,
#: traz acervo ou mexe na configuração — o que o robô não faz (revisão de
#: segurança de 26/10/2026, sobre a primeira versão desta lista, que trazia
#: `ri_cancelar_ato` e `ri_expurgar_ato`).
LISTA_NEGRA = re.compile(r"cancel|expurg|apagar|excluir|enviar|importar|configuracao|modelo")

#: Exceção à lista negra: rota -> por que o robô precisa dela E qual teste
#: prova que ela recusa o robô por dentro no que é perigoso. Vazia hoje.
EXCECOES_DA_LISTA_NEGRA: dict[str, str] = {
    "ri_nota_excluir": "Ordem do usuario: excluir pelo sistema com conta de robo responsavel; test_robo_sem_responsavel_nao_exclui prova a recusa por dentro."
}


def test_nenhuma_permitida_cai_na_lista_negra_sem_excecao_declarada():
    import rotas_do_robo as RR
    caem = sorted(n for n in RR.ROTAS_PERMITIDAS_AO_ROBO
                  if LISTA_NEGRA.search(n) and n not in EXCECOES_DA_LISTA_NEGRA)
    assert caem == [], f"rotas da lista negra sem exceção declarada: {caem}"


def test_toda_excecao_da_lista_negra_esta_justificada_e_em_uso():
    import rotas_do_robo as RR
    for nome, motivo in EXCECOES_DA_LISTA_NEGRA.items():
        assert LISTA_NEGRA.search(nome), f"{nome} não precisa de exceção"
        assert nome in RR.ROTAS_PERMITIDAS_AO_ROBO, f"{nome} não está na lista"
        assert len(motivo.split()) >= 8 and "test" in motivo, (
            f"{nome}: a exceção diz por quê e cita o teste da recusa por dentro")


@pytest.mark.parametrize("nome", ["ri_cancelar_ato", "ri_expurgar_ato", "ri_expurgo_ata",
                                  "ri_expurgos", "notas_publica_forma_cancelar",
                                  "rascunho_apagar", "notas_ato_apagar_rascunho",
                                  "rcpn_crc_enviar", "protesto_retorno_enviar",
                                  "livro3_importar_acervo", "ri_importacoes",
                                  "notas_veiculo_configuracao", "ri_modelos",
                                  "ri_aplicar_modelo", "ri_preencher_modelo",
                                  "nu_avisos_dispensar_importantes_faixa"])
def test_as_rotas_apontadas_pela_revisao_estao_fora(nome):
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(nome) is False


def test_a_lista_nao_volta_a_ser_o_modulo_inteiro():
    """A primeira versão listava 357 rotas — todas as dos módulos que citavam
    o robô. A medida é o que ele FAZ; crescer muito é sinal de que voltou a
    ser o módulo inteiro, e quem crescer revê este número com o motivo.
    (60 -> 62 em 12/11/2026: `rascunho_salvar` e `rascunhos`, o salvar rascunho do
    assento que o robô precisa — ver `DO_RASCUNHO_DO_ASSENTO`.
    62 -> 67 em 04/12/2026: as cinco de rascunho/minuta do RI —
    ver `DO_RASCUNHO_E_MINUTA_DO_RI`.
    67 -> 69 em 04/12/2026 17h16: `ri_matriculas` e `ri_nova_matricula`, a lista
    e a abertura de matrícula sem selar, por autorização expressa do oficial.)"""
    import rotas_do_robo as RR
    assert len(RR.ROTAS_PERMITIDAS_AO_ROBO) <= 69, len(RR.ROTAS_PERMITIDAS_AO_ROBO)


# ------------------------------------------------- contra o app de verdade


def _robo_logado(cg_casa):
    from conftest import cg_login
    db = cg_casa["db"]
    db.create_user("mario", "MARIO EXEMPLO DOS SANTOS", SENHA, "ADMIN")
    db.create_user("robo_rcpn", "Robo Nascimento RCPN", SENHA, "USER", eh_robo=1)
    c = cg_casa["app"].test_client()
    cg_login(c, "robo_rcpn", SENHA)
    return c


def _endereco(app, regra):
    """Monta um endereço para a regra, com argumentos de mentira. O 403 vem
    antes da tela, e por isso o argumento não precisa existir no banco."""
    from flask import url_for
    with app.test_request_context():
        for valor in (1, "x"):
            try:
                return url_for(regra.endpoint,
                               **{a: valor for a in regra.arguments})
            except Exception:  # noqa: BLE001 — tenta o outro tipo
                continue
    return None


def test_a_lista_so_tem_rota_que_existe(cg_casa):
    """Nome que deixou de existir no `url_map` é carimbo que mente: a lista
    diria que o robô alcança uma tela que não há."""
    import rotas_do_robo as RR
    existentes = set(cg_casa["app"].view_functions)
    sobrando = sorted(RR.ROTAS_PERMITIDAS_AO_ROBO - existentes)
    assert sobrando == [], f"nomes na lista que o app não conhece: {sobrando}"


def test_toda_rota_fora_da_lista_e_403_para_o_robo(cg_casa):
    """O VARREDOR. Toda regra do `url_map` cujo nome não está na lista
    permitida (ou que cai numa vedada) responde 403 ao robô — GET ou POST.
    A rota nova entra aqui sozinha, no dia em que nascer."""
    import selo_robo as SR
    app = cg_casa["app"]
    c = _robo_logado(cg_casa)
    vistas = 0
    abertas: list[str] = []
    for regra in app.url_map.iter_rules():
        if regra.endpoint == "static" or SR.rota_permitida_ao_robo(regra.endpoint):
            continue
        endereco = _endereco(app, regra)
        if endereco is None:
            continue
        metodo = "get" if "GET" in (regra.methods or ()) else "post"
        resposta = getattr(c, metodo)(endereco)
        vistas += 1
        if resposta.status_code != 403:
            abertas.append(f"{regra.endpoint} {metodo.upper()} {endereco} "
                           f"-> {resposta.status_code}")
    # PISO: varredor que deixa de achar passa calado. No main de 26/10/2026
    # havia ~890 rotas e 50 permitidas: sobram mais de 800 fechadas.
    assert vistas >= 700, vistas
    assert abertas == [], "rotas fora da lista que o robô alcança:\n" + "\n".join(abertas)


def test_o_robo_continua_trabalhando_no_que_e_dele(cg_casa):
    """O balcão do robô não fecha: a visão geral e as telas das Notas que o
    teste do selo já usa (`test_selo_travado_para_robos`) abrem."""
    c = _robo_logado(cg_casa)
    for rota in ("/", "/notas/reconhecimento", "/notas/autenticacao", "/notas/cartoes"):
        assert c.get(rota).status_code != 403, rota


@pytest.mark.parametrize("rota,campo,valor", [
    ("/rcpj-rtd/1/lancar", "tipo", "CANCELAMENTO"),
    ("/livro3/1/lancar", "tipo", "CANCELAMENTO"),
    ("/protesto/1/lancar", "ato", "CANCELAMENTO"),
    ("/protesto/1/lancar", "ato", "SUSTACAO"),
    ("/protesto/1/lancar", "ato", "EFEITO_SUSPENSIVO"),
    ("/protesto/1/lancar", "ato", "REVOGACAO_EFEITO_SUSPENSIVO"),
])
def test_o_robo_alcanca_a_rota_de_lancar_mas_nao_cancela(cg_casa, rota, campo, valor):
    """A RECUSA POR DENTRO: o robô entra na rota de lançar (para averbar,
    apontar, intimar), e o cancelamento e as ordens judiciais respondem 403
    antes de abrir transação — o registro nem precisa existir."""
    import re as _re
    c = _robo_logado(cg_casa)
    # O PROTESTO NASCE SÓ DO OFICIAL (`modulo_protesto_alcance`): sem liberar o
    # módulo, o robô é desviado (302) antes da rota, e a recusa por dentro —
    # que é o que se prova aqui — nem chega a ser medida.
    cg_casa["db"].set_settings({"modulo_protesto_alcance": "TODOS"})
    html = c.get("/").get_data(as_text=True)
    token = _re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post(rota, data={"csrf_token": token, campo: valor})
    assert r.status_code == 403, (rota, valor)


def test_o_robo_averba_pela_mesma_rota(cg_casa):
    """O controle do de cima: AVERBACAO não é recusada pela régua (o registro
    inexistente volta com aviso, e não com 403)."""
    import re as _re
    c = _robo_logado(cg_casa)
    html = c.get("/").get_data(as_text=True)
    token = _re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/rcpj-rtd/1/lancar", data={"csrf_token": token, "tipo": "AVERBACAO"})
    assert r.status_code != 403


def test_lancamento_vedado_so_vale_para_robo():
    import selo_robo as SR
    robo = {"eh_robo": 1, "full_name": "Robo Exemplo", "username": "robo_x"}
    gente = {"eh_robo": 0, "full_name": "MARIO EXEMPLO", "username": "mario"}
    assert SR.lancamento_vedado_ao_robo("CANCELAMENTO", robo) is True
    assert SR.lancamento_vedado_ao_robo("cancelamento", robo) is True
    assert SR.lancamento_vedado_ao_robo("AVERBACAO", robo) is False
    assert SR.lancamento_vedado_ao_robo("CANCELAMENTO", gente) is False
    # Ordem do oficial (26/10/2026): desistência e pagamento do Protesto são de gente.
    for tipo in ("DESISTENCIA", "PAGAMENTO"):
        assert SR.lancamento_vedado_ao_robo(tipo, robo) is True
        assert SR.lancamento_vedado_ao_robo(tipo, gente) is False


def test_as_vedadas_continuam_403(cg_casa):
    c = _robo_logado(cg_casa)
    for rota in ("/usuarios", "/configuracoes", "/caixa", "/atualizacoes"):
        assert c.get(rota).status_code == 403, rota


def test_a_regua_nao_alcanca_gente(cg_casa):
    """A régua é do robô: o USER de carne e osso entra em tela fora da lista."""
    from conftest import cg_login
    db = cg_casa["db"]
    db.create_user("beatriz", "BEATRIZ EXEMPLO", SENHA, "USER")
    c = cg_casa["app"].test_client()
    cg_login(c, "beatriz", SENHA)
    import rotas_do_robo as RR
    assert "rcpn_assentos" not in RR.ROTAS_PERMITIDAS_AO_ROBO
    assert c.get("/rcpn").status_code != 403


@pytest.mark.parametrize("vedada", ["users", "settings", "backup", "caixa_abrir",
                                    "agente_configurar", "modelos_editor"])
def test_nome_vedado_nunca_entra(vedada):
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(vedada) is False


# ------------------------------- retificar o cadastro e trabalhar a tarefa
#
# 05/11/2026: pela ordem de 04/11 o robo nao escreve no banco - a alteracao e
# feita DENTRO do sistema, com a conta de robo. A conta de robo recebia 403 na
# retificacao cadastral da matricula e na ficha da tarefa.


@pytest.mark.parametrize("nome", ["ri_editar_matricula", "task_detail", "tasks"])
def test_retificar_o_cadastro_e_a_ficha_da_tarefa_sao_do_robo(nome):
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(nome) is True


@pytest.mark.parametrize("rota", ["/registro-imoveis/999999/editar", "/tarefas/999999"])
def test_o_robo_abre_a_retificacao_e_a_tarefa(cg_casa, rota):
    """A regua deixa passar: o registro que nao existe responde 404 da propria
    tela, e nao o 403 de antes."""
    c = _robo_logado(cg_casa)
    assert c.get(rota).status_code == 404, rota


def test_o_robo_abre_a_tarefa_que_existe(cg_casa):
    c = _robo_logado(cg_casa)
    db = cg_casa["db"]
    joana = db.create_user("joana", "JOANA EXEMPLO", SENHA, "USER")
    tid = db.create_task({"title": "Tarefa de exemplo", "assigned_user_id": int(joana)},
                         int(joana))
    r = c.get(f"/tarefas/{int(tid)}")
    assert r.status_code == 200, r.status_code


def test_o_robo_continua_sem_selar_e_sem_cancelar_no_ri():
    """Abrir a retificacao nao abre o selo: os botoes Selar e o cancelamento
    do RI seguem fora da lista."""
    import selo_robo as SR
    for nome in ("ri_selar_ato", "ri_selar_prenotacao", "ri_selar_arquivamento",
                 "ri_cancelar_ato", "ri_expurgar_ato"):
        assert SR.rota_permitida_ao_robo(nome) is False, nome



def test_robo_lista_e_cria_tarefa_com_autoria_e_csrf(cg_casa):
    from bd_nativo import banco
    c = _robo_logado(cg_casa)
    db = cg_casa["db"]
    dono = db.create_user("beatriz_responsavel", "Beatriz Exemplo de Souza", SENHA, "USER")
    substituto = db.create_user("carla_substituta", "Carla Exemplo", SENHA, "USER")
    with db.transaction() as con:
        banco(con).escrever("UPDATE users SET robo_responsavel_id=%s WHERE username='robo_rcpn'", (dono,))
    resposta = c.get("/tarefas")
    assert resposta.status_code == 200
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', resposta.get_data(as_text=True))[1]
    form = {"title": "Conferir documento de exemplo", "assigned_user_id": str(dono),
            "backup_user_id": str(substituto)}
    assert c.post("/tarefas", data=form).status_code == 400
    resposta = c.post("/tarefas", data={**form, "csrf_token": token})
    assert resposta.status_code == 302
    assert "/tarefas/" in resposta.headers["Location"]
    tid = int(resposta.headers["Location"].rsplit("/", 1)[-1])
    with db.connect() as con:
        task = banco(con).um("SELECT * FROM tasks WHERE id=%s", (tid,))
        robo = banco(con).um("SELECT id FROM users WHERE username='robo_rcpn'")
    assert task["title"] == form["title"]
    assert task["created_by"] == robo["id"]
    assert task["assigned_user_id"] == dono
    assert task["backup_user_id"] == substituto


# ------------------------------- salvar o rascunho do assento (12/11/2026)
#
# O robo que prepara o assento (RCPN) recebia 403 ao clicar em «Salvar rascunho e
# continuar depois». Rascunho nao e ato: nao toma numero, nao sela, nao cobra.
# So o salvar (e a lista para onde ele redireciona) entram; o que apaga, vira
# processo ou abre tarefa continua de gente.


@pytest.mark.parametrize("nome", ["rascunho_salvar", "rascunhos"])
def test_salvar_rascunho_e_a_lista_sao_do_robo(nome):
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(nome) is True


@pytest.mark.parametrize("nome", ["rascunho_apagar", "rascunho_virar_processo",
                                  "rascunho_salvar_e_abrir_processo"])
def test_apagar_e_virar_processo_continuam_de_gente(nome):
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(nome) is False


def test_o_robo_salva_o_rascunho_do_assento_e_nao_cai_no_403(cg_casa):
    """O formulario da macro `salvar_rascunho` (_rascunho.html): POST em
    /rascunhos/salvar com o token. Salva e redireciona para /rascunhos, que
    abre (200) - sem o 403 de antes, no salvar e no redirecionamento."""
    c = _robo_logado(cg_casa)
    html = c.get("/").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/rascunhos/salvar", data={
        "csrf_token": token, "_tela": "rcpn_assento_novo",
        "_volta": "/rcpn/assento/novo", "_titulo": "Assento de exemplo",
        "nome": "Fulano de Exemplo"})
    assert r.status_code == 302, r.status_code
    assert r.headers["Location"].endswith("/rascunhos")
    assert c.get("/rascunhos").status_code == 200


def test_o_robo_nao_apaga_nem_abre_processo_pelo_rascunho(cg_casa):
    c = _robo_logado(cg_casa)
    html = c.get("/").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    for rota in ("/rascunhos/1/apagar", "/rascunhos/1/processo",
                 "/rascunhos/salvar-e-abrir-processo"):
        r = c.post(rota, data={"csrf_token": token})
        assert r.status_code == 403, rota


# ------------------------------- rascunho e minuta do RI (04/12/2026)
#
# Ordem do oficial: o robô da escrevente (login CG «agente») lê a ficha do RI e
# não conseguia incluir nem editar. Liberar guardar rascunho/minuta, sem selo
# e sem descartar. Às 17h16 (UTC-3) o oficial liberou também a lista do RI e
# a abertura de matrícula nova, sem selar.


@pytest.mark.parametrize("nome", [
    "ri_rascunho_guardar", "ri_rascunho_ver", "ri_rascunhos",
    "ri_minuta_criar", "ri_minuta_guardar",
    "ri_matriculas", "ri_nova_matricula",
])
def test_rascunho_minuta_lista_e_nova_do_ri_sao_do_robo(nome):
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(nome) is True


@pytest.mark.parametrize("nome", [
    "ri_selar_ato", "ri_selar_abertura", "ri_cancelar_ato",
    "ri_descartar_minuta",
])
def test_selo_cancelar_e_descartar_continuam_de_gente(nome):
    """A lista negra sem exceção nova: selar, cancelar e descartar seguem fora."""
    import selo_robo as SR
    assert SR.rota_permitida_ao_robo(nome) is False


def test_o_robo_abre_a_lista_e_a_previa_do_rascunho_do_ri(cg_casa):
    """GET das rotas de leitura: a lista abre; a prévia de matrícula inexistente
    responde 404 da própria tela, e não o 403 de antes."""
    c = _robo_logado(cg_casa)
    assert c.get("/registro-imoveis/rascunhos").status_code == 200
    assert c.get("/registro-imoveis/999999/como-ficara").status_code == 404


def test_o_robo_guarda_rascunho_e_minuta_sem_cair_no_403(cg_casa):
    """POST nas rotas de guardar: a régua deixa passar. Matrícula/minuta que
    não existem respondem 404 da própria tela — não o 403 de «área de gente»."""
    c = _robo_logado(cg_casa)
    html = c.get("/").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    for rota in ("/registro-imoveis/999999/rascunho",
                 "/registro-imoveis/999999/minuta",
                 "/registro-imoveis/minuta/999999/guardar"):
        r = c.post(rota, data={"csrf_token": token, "tipo": "AV", "teor": "texto"})
        assert r.status_code == 404, (rota, r.status_code)


def test_o_robo_nao_joga_fora_o_rascunho_do_ri(cg_casa):
    """A ação «Jogar fora» (`acao=apagar_rascunho`) na mesma rota de guardar
    recusa o robô por dentro — o registro nem precisa existir."""
    c = _robo_logado(cg_casa)
    html = c.get("/").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/registro-imoveis/1/rascunho",
               data={"csrf_token": token, "acao": "apagar_rascunho"})
    assert r.status_code == 403


def _token_do_robo(c):
    html = c.get("/").get_data(as_text=True)
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _ler(db, sql, params=()):
    from bd_nativo import banco
    with db.connect() as con:
        return [dict(r) for r in banco(con).ler(sql, params)]


def test_o_robo_abre_a_lista_do_ri_e_a_tela_de_matricula_nova(cg_casa):
    """GET /registro-imoveis e GET /registro-imoveis/nova: 200 para o robô."""
    c = _robo_logado(cg_casa)
    assert c.get("/registro-imoveis").status_code == 200
    assert c.get("/registro-imoveis/nova").status_code == 200


def test_o_robo_abre_matricula_nova_e_ela_nao_sai_selada(cg_casa):
    """POST /registro-imoveis/nova pelo robô abre a matrícula SEM selo de
    abertura, mesmo que o formulário traga `selo_abertura_texto`. O selo fica
    com o escrevente, pelo botão `ri_selar_abertura`."""
    from bd_nativo import banco
    from ri_schema import PRIMEIRA_MATRICULA_DO_SISTEMA as PRIMEIRA
    db = cg_casa["db"]
    with db.transaction() as con:
        bd = banco(con)
        if not bd.um("SELECT 1 AS um FROM ri_numeracao WHERE livro=%s", ("2",)):
            bd.escrever("""INSERT INTO ri_numeracao(livro, proximo_numero, maior_em_uso, fixado_em)
                           VALUES (%s,%s,%s,'2026-12-04')""", ("2", PRIMEIRA, PRIMEIRA - 1))
    c = _robo_logado(cg_casa)
    antes = int(_ler(db, "SELECT COUNT(*) AS n FROM ri_matriculas")[0]["n"])
    r = c.post("/registro-imoveis/nova", data={
        "csrf_token": _token_do_robo(c), "rural_urbano": "U",
        "logradouro": "Rua Exemplo", "cidade": "Cidade Exemplo", "uf": "MA",
        "area_unidade": "m2",
        "selo_abertura_texto": "SELO-QUE-O-ROBO-NAO-PODE-GRAVAR",
    }, follow_redirects=False)
    assert r.status_code in (302, 303), r.status_code
    depois = int(_ler(db, "SELECT COUNT(*) AS n FROM ri_matriculas")[0]["n"])
    assert depois == antes + 1
    m = _ler(db, "SELECT * FROM ri_matriculas ORDER BY id DESC LIMIT 1")[0]
    assert not str(m.get("selo_abertura_texto") or "").strip()
    selos = _ler(db, "SELECT id FROM sd_selos WHERE tabela=%s AND ato_id=%s",
                 ("ri_matriculas", m["id"]))
    assert selos == []


@pytest.mark.parametrize("rota,metodo", [
    ("/registro-imoveis/1/selar-abertura", "POST"),
    ("/registro-imoveis/ato/1/selar", "POST"),
    ("/registro-imoveis/atos/1/cancelar", "POST"),
    ("/registro-imoveis/minuta/1/descartar", "POST"),
])
def test_o_robo_continua_barrado_em_selar_cancelar_e_descartar(cg_casa, rota, metodo):
    c = _robo_logado(cg_casa)
    token = _token_do_robo(c)
    r = c.open(rota, method=metodo, data={"csrf_token": token})
    assert r.status_code == 403, (rota, r.status_code)
