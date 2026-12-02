"""A COMUNICAÇÃO DA CASA (T028, 28/11/2026) — conversas de todos e avisos que insistem.

O PEDIDO (R1–R12 em `ti/relatorios/2026-11-28-T028-pedido.md`) e a decisão do titular
na rodada 2: admin, gerente e TI mandam aviso; todo usuário conversa com qualquer outro;
destino do aviso é toda a equipe, um grupo ou uma pessoa.

O QUE SE PROVA AQUI
    - a regra dos graus (sinal → faixa → cartão) nas bordas de cada urgência;
    - quem manda aviso (ADMIN, MANAGER, TI) e quem não manda (USER, AUDITOR: 403);
    - a tela de quem recebe em cada grau, nos dois layouts;
    - que no grau máximo o trabalho continua (sem modal, sem `inert`, a tela grava);
    - «estou fazendo» NÃO tira o aviso da tela: só o «feito», com o que foi feito, e quem mandou
      confere ou devolve; tudo fica na trilha e no `audit_logs`;
    - «recolher», «feito», «encerrar» e o «vi» (que só o POST grava);
    - o mensageiro: conversa direta entre quaisquer dois, grupo, «vista», resposta,
      edição de 15 min, anexo só para quem participa, busca sem acento, texto escapado.

NOMES: todos fictícios, «de teste», como manda a regra da casa.
"""
from __future__ import annotations

import io
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import comunicacao as CM            # noqa: E402
import comunicacao_avisos as CA     # noqa: E402
from bd_nativo import banco         # noqa: E402

SENHA = "Senha#12345"
ISO = "%Y-%m-%dT%H:%M:%S"
T0 = datetime(2026, 11, 28, 9, 0, 0)


def _t(minutos: float = 0, base: datetime = T0) -> str:
    return (base + timedelta(minutes=minutos)).strftime(ISO)


# =============================================================== a regra (só calcula)

@pytest.mark.parametrize("minutos, esperado", [
    (0, CA.SINAL), (14.98, CA.SINAL), (15, CA.FAIXA), (59.98, CA.FAIXA), (60, CA.CARTAO), (600, CA.CARTAO),
])
def test_normal_sinal_faixa_aos_15_cartao_aos_60(minutos, esperado):
    assert CA.grau(CA.NORMAL, _t(), _t(minutos)) == esperado


@pytest.mark.parametrize("minutos, esperado", [(0, CA.FAIXA), (9.98, CA.FAIXA), (10, CA.CARTAO)])
def test_urgente_faixa_na_hora_cartao_aos_10(minutos, esperado):
    assert CA.grau(CA.URGENTE, _t(), _t(minutos)) == esperado


def test_imediata_e_cartao_desde_o_envio():
    assert CA.grau(CA.IMEDIATA, _t(), _t()) == CA.CARTAO


def test_o_grau_nunca_desce_com_o_tempo():
    graus = [CA.grau(CA.NORMAL, _t(), _t(m)) for m in range(0, 180, 3)]
    assert graus == sorted(graus)


def test_o_cartao_recolhido_fica_faixa_e_volta_sozinho():
    ate = _t(65)
    assert CA.grau(CA.NORMAL, _t(), _t(61), recolhido_ate=ate) == CA.FAIXA
    assert CA.grau(CA.NORMAL, _t(), _t(65), recolhido_ate=ate) == CA.CARTAO
    # recolher não rebaixa a faixa a sinal
    assert CA.grau(CA.NORMAL, _t(), _t(20), recolhido_ate=_t(25)) == CA.FAIXA


def test_quando_sobe_de_grau():
    assert CA.proximo_grau_em(CA.NORMAL, _t(), _t(3)) == _t(15)
    assert CA.proximo_grau_em(CA.NORMAL, _t(), _t(20)) == _t(60)
    assert CA.proximo_grau_em(CA.NORMAL, _t(), _t(61)) is None


def test_o_texto_da_mensagem_e_escapado_e_os_links_ligados():
    import comunicacao_web as W
    html = str(W._texto_html('<script>alert(1)</script>\nveja http://casa:5000/ri/1, e https://fora.example/x.',
                             "casa:5000"))
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert '<a href="http://casa:5000/ri/1" target="_top">' in html
    assert 'href="https://fora.example/x" target="_blank" rel="noopener noreferrer"' in html
    assert "<br>" in html and html.endswith(".")


# =============================================================== a casa de teste

PAPEIS = {"mario": "ADMIN", "gina": "MANAGER", "tiago": "TI", "ester": "USER",
          "ana": "USER", "carla": "AUDITOR"}


@pytest.fixture()
def casa(cg_casa):
    db = cg_casa["db"]
    ids = {}
    for login, papel in PAPEIS.items():
        db.create_user(login, f"{login.upper()} DE TESTE", SENHA, papel)
    with db.connect() as con:
        for linha in banco(con).ler("SELECT id, username FROM users"):
            ids[linha["username"]] = int(linha["id"])
    cg_casa["ids"] = ids
    return cg_casa


def _entrar(casa, login: str, layout: str | None = None):
    from conftest import cg_login
    c = casa["app"].test_client()
    cg_login(c, login, SENHA)
    if layout:
        r = _post(c, "/preferencias/layout", layout=layout, next="/minha-rotina")
        assert r.status_code == 302
    return c


def _token(c) -> str:
    with c.session_transaction() as s:
        token = s.get("csrf_token")
    if token:
        return token
    html = c.get("/minha-rotina").get_data(as_text=True)
    return re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)


def _post(c, url: str, *, fetch: bool = False, **dados):
    cabecalhos = {"X-Requested-With": "fetch"} if fetch else {}
    dados.setdefault("csrf_token", _token(c))
    return c.post(url, data=dados, headers=cabecalhos)


def _aviso(casa, de: str = "gina", **campos) -> int:
    c = _entrar(casa, de)
    dados = {"titulo": "Conferir os selos do lote de ontem",
             "texto": "Antes de fechar o caixa, conferir se os 40 selos do lote 3 saíram.",
             "urgencia": CA.NORMAL, "destino_tipo": CA.TODOS}
    dados.update(campos)
    r = _post(c, "/comunicacao/avisos/novo", **dados)
    assert r.status_code == 302, r.get_data(as_text=True)[:400]
    return int(re.search(r"/comunicacao/avisos/(\d+)", r.headers["Location"]).group(1))


def _envelhecer(casa, aviso_id: int, minutos: float) -> None:
    """Faz de conta que o aviso saiu há `minutos` (o grau é calculado pelo envio)."""
    quando = (datetime.now() - timedelta(minutes=minutos)).replace(microsecond=0).strftime(ISO)
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE cm_avisos SET criado_em=%s WHERE id=%s", (quando, aviso_id))


def _destino(casa, aviso_id: int, login: str) -> dict:
    with casa["db"].connect() as con:
        return banco(con).um("SELECT * FROM cm_aviso_destinos WHERE aviso_id=%s AND user_id=%s",
                             (aviso_id, casa["ids"][login]))


def _eventos(casa, aviso_id: int, login: str | None = None) -> list[str]:
    with casa["db"].connect() as con:
        if login:
            linhas = banco(con).ler("SELECT evento FROM cm_aviso_eventos WHERE aviso_id=%s AND user_id=%s "
                                    "ORDER BY id", (aviso_id, casa["ids"][login]))
        else:
            linhas = banco(con).ler("SELECT evento FROM cm_aviso_eventos WHERE aviso_id=%s ORDER BY id",
                                    (aviso_id,))
    return [x["evento"] for x in linhas]


def _tela(c, url: str = "/minha-rotina") -> str:
    r = c.get(url)
    assert r.status_code == 200, (url, r.status_code)
    return r.get_data(as_text=True)


def _tem_cartao(html: str) -> bool:
    return 'class="cm-cartao' in html


def _tem_faixa(html: str) -> bool:
    return 'class="cm-faixa"' in html


# =============================================================== R3: quem manda aviso

@pytest.mark.parametrize("login", ["mario", "gina", "tiago"])
def test_admin_gerente_e_ti_mandam_aviso(casa, login):
    aid = _aviso(casa, de=login)
    assert _destino(casa, aid, "ester")["situacao"] == CA.ESPERANDO


@pytest.mark.parametrize("login", ["ester", "carla"])
def test_escrevente_e_auditor_nao_mandam_aviso(casa, login):
    c = _entrar(casa, login)
    assert c.get("/comunicacao/avisos/novo").status_code == 403
    r = _post(c, "/comunicacao/avisos/novo", titulo="X", urgencia="NORMAL", destino_tipo="TODOS")
    assert r.status_code == 403
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM cm_avisos") == 0


def test_a_regra_recusa_quem_nao_manda_mesmo_sem_a_rota(casa):
    with casa["db"].transaction() as con, pytest.raises(PermissionError):
        CA.criar(con, titulo="X", texto="", urgencia=CA.NORMAL, destino_tipo=CA.TODOS, destino_ref=None,
                 por=casa["ids"]["ester"], papel="USER", agora=_t())


def test_o_auditor_confere_os_avisos_e_o_escrevente_nao(casa):
    aid = _aviso(casa)
    assert _entrar(casa, "carla").get(f"/comunicacao/avisos/{aid}").status_code == 200
    assert _entrar(casa, "ester").get("/comunicacao/avisos").status_code == 403


def test_destino_toda_equipe_tira_quem_mandou_inativo_e_robo(casa):
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE users SET active=0 WHERE username='ana'")
        banco(con).escrever("UPDATE users SET eh_robo=1 WHERE username='tiago'")
    aid = _aviso(casa)
    with casa["db"].connect() as con:
        quem = {x["user_id"] for x in banco(con).ler("SELECT user_id FROM cm_aviso_destinos WHERE aviso_id=%s", (aid,))}
    ids = casa["ids"]
    assert ids["ester"] in quem and ids["mario"] in quem and ids["carla"] in quem
    assert ids["gina"] not in quem and ids["ana"] not in quem and ids["tiago"] not in quem


def test_destino_uma_pessoa_e_um_grupo_por_atribuicao(casa):
    ids = casa["ids"]
    aid = _aviso(casa, destino_tipo=CA.DESTINO_PESSOA, pessoa_id=str(ids["ana"]))
    assert _destino(casa, aid, "ana") and not _destino(casa, aid, "ester")
    # o grupo «Registro de Imóveis», criado por um escrevente, serve de destino
    with casa["db"].transaction() as con:
        gid = CM.criar_grupo(con, nome="Registro de Imóveis", membros_ids=[ids["ana"]],
                             criado_por=ids["ester"], agora=_t())
    aid2 = _aviso(casa, destino_tipo=CA.DESTINO_GRUPO, grupo_id=str(gid))
    assert _destino(casa, aid2, "ana") and _destino(casa, aid2, "ester") and not _destino(casa, aid2, "mario")
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT destino_rotulo FROM cm_avisos WHERE id=%s", (aid2,)) == "Grupo Registro de Imóveis"


# ---------------------------------------- o destino marcado é o destino preenchido

@pytest.mark.parametrize("tipo, grupo, pessoa, frase", [
    (CA.TODOS, False, True, "«Toda a equipe» está marcado, mas há uma pessoa na lista"),
    (CA.TODOS, True, False, "«Toda a equipe» está marcado, mas há um grupo na lista"),
    (CA.DESTINO_GRUPO, True, True, "«Um grupo» está marcado, mas há uma pessoa na lista"),
    (CA.DESTINO_PESSOA, True, True, "«Uma pessoa» está marcado, mas há um grupo na lista"),
])
def test_destino_que_nao_combina_e_recusado_e_nada_sai(casa, tipo, grupo, pessoa, frase):
    """Escolher a pessoa sem marcar «Uma pessoa» mandava a toda a equipe (verificação de
    29/11/2026). O POST direto é também o caso de quem está sem script."""
    gina = _entrar(casa, "gina")
    _post(gina, "/comunicacao/grupos/novo", nome="Balcão", membros=str(casa["ids"]["ester"]))
    with casa["db"].connect() as con:
        gid = banco(con).valor("SELECT id FROM cm_conversas WHERE tipo='GRUPO'")
    r = _post(gina, "/comunicacao/avisos/novo", titulo="Ligar para o cliente", texto="",
              urgencia=CA.NORMAL, destino_tipo=tipo, grupo_id=str(gid) if grupo else "",
              pessoa_id=str(casa["ids"]["ana"]) if pessoa else "")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and frase in html and "não foi enviado" in html
    assert 'value="Ligar para o cliente"' in html       # o que foi digitado fica
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM cm_avisos") == 0


def test_destino_que_combina_vai_so_a_quem_foi_escolhido(casa):
    aid = _aviso(casa, destino_tipo=CA.DESTINO_PESSOA, pessoa_id=str(casa["ids"]["ana"]), grupo_id="")
    with casa["db"].connect() as con:
        assert [d["user_id"] for d in CA.detalhe(con, aid, agora=_t())["destinos"]] == [casa["ids"]["ana"]]


def test_a_lista_marca_o_botao_dela_no_script(casa):
    html = _tela(_entrar(casa, "gina"), "/comunicacao/avisos/novo")
    assert "data-cm-aviso-form" in html and 'name="pessoa_id"' in html and 'name="grupo_id"' in html
    js = (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    assert 'querySelectorAll("[data-cm-aviso-form]").forEach(ligarDestino)' in js
    for pedaco in ('select[name="grupo_id"]', 'select[name="pessoa_id"]', ".checked = true", "limparOutras"):
        assert pedaco in js[js.index("function ligarDestino"):js.index("O MENSAGEIRO */")]


# --------------------------------------------- as perguntas automáticas e a sessão

def _atividade(c, marca: str | None = None) -> str | None:
    with c.session_transaction() as s:
        if marca:
            s["last_activity"] = marca
        return s.get("last_activity")


def _automaticas(casa) -> tuple:
    ana, ester = _entrar(casa, "ana"), _entrar(casa, "ester")
    _post(ana, f"/comunicacao/para/{casa['ids']['ester']}/enviar", texto="Bom dia", token="t-sessao")
    with casa["db"].connect() as con:
        cid = banco(con).valor("SELECT id FROM cm_conversas WHERE tipo='DIRETA'")
    _token(ester)
    return ester, (
        lambda: ester.get("/comunicacao/estado.json"),
        lambda: ester.get(f"/comunicacao/c/{cid}/novas?depois=0"),
        lambda: _post(ester, "/comunicacao/avisos/visto", fetch=True, ids="1"),
        lambda: _post(ester, f"/comunicacao/c/{cid}/lida", fetch=True, ate="1"),
    )


def test_a_chamada_automatica_nao_renova_a_sessao_e_a_tela_comum_renova(casa):
    _envelhecer(casa, _aviso(casa), 70)
    c, chamadas = _automaticas(casa)
    marca = (datetime.now() - timedelta(minutes=50)).isoformat(timespec="seconds")
    _atividade(c, marca)
    for chamar in chamadas:
        assert chamar().status_code == 200
        assert _atividade(c) == marca, "a chamada automática renovou a sessão"
    assert c.get("/minha-rotina").status_code == 200
    assert _atividade(c) > marca, "a tela comum deixou de renovar a sessão"


@pytest.mark.parametrize("qual", range(4))
def test_a_sessao_vencida_e_encerrada_tambem_na_chamada_automatica(casa, qual):
    c, chamadas = _automaticas(casa)
    _atividade(c, (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"))
    r = chamadas[qual]()
    assert r.status_code in (302, 303) and "login" in r.headers["Location"]
    with c.session_transaction() as s:
        assert not s.get("user_id")


# =============================================================== R4–R8: a tela de quem recebe

@pytest.mark.parametrize("layout", ["novo", "antigo"])
def test_grau_1_so_o_sinal_na_coluna_da_direita(casa, layout):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 5)
    html = _tela(_entrar(casa, "ester", layout))
    assert re.search(r'class="cm-atalho cm-com-aviso"', html)
    assert re.search(r"data-cm-conta[^>]*>1<", html)
    assert not _tem_faixa(html) and not _tem_cartao(html)


@pytest.mark.parametrize("layout", ["novo", "antigo"])
def test_grau_2_a_faixa_sem_botao_de_fechar(casa, layout):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 20)
    html = _tela(_entrar(casa, "ester", layout))
    assert _tem_faixa(html) and not _tem_cartao(html)
    faixa = html[html.index('class="cm-faixa"'):]
    faixa = faixa[:faixa.index("</section>")]
    assert "Conferir os selos do lote de ontem" in faixa and "Estou fazendo" in faixa
    assert "Fechar" not in faixa and "×" not in faixa and "data-aviso" not in faixa
    assert "vira cartão às" in faixa


@pytest.mark.parametrize("layout", ["novo", "antigo"])
def test_grau_3_o_cartao_completo_no_canto_superior_direito(casa, layout):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 70)
    html = _tela(_entrar(casa, "ester", layout))
    assert _tem_cartao(html) and not _tem_faixa(html)
    cartao = html[html.index('class="cm-cartao'):]
    cartao = cartao[:cartao.index("</section>")]
    assert "Antes de fechar o caixa, conferir se os 40 selos do lote 3 saíram." in cartao
    assert "GINA DE TESTE" in cartao and "Estou fazendo" in cartao and "Recolher por 5 min" in cartao
    css = (RAIZ / "static" / "comunicacao.css").read_text(encoding="utf-8")
    regra = re.search(r"\.cm-cartao\{([^}]*)\}", css).group(1)
    assert "margin:8px 16px 8px auto" in regra     # encostado à direita
    # no alto: gruda no alto da janela (antigo e tela estreita), e no novo vem logo depois das
    # barras e das abas, antes da área que rola; em nenhum dos dois nasce depois do conteúdo
    assert re.search(r"position:sticky;top:[0-8]px", regra)
    assert re.search(r'\[data-layout="novo"\] \.cm-cartao\{position:static;order:1;', css)
    assert ".cg-area:has(.cm-cartao)>.cg-rolagem{order:2;" in css
    casca = (RAIZ / "static" / "casca.css").read_text(encoding="utf-8")
    assert re.search(r"\.cg-area\{display:flex;flex-direction:column;", casca)
    conteudo = html.index('id="conteudo"' if layout == "novo" else '<header class="topbar">')
    assert html.index('class="cm-cartao') < conteudo
    # nada o empurra para baixo nem o tira do fluxo
    for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if re.search(r"\.cm-cartao(?![\w-])[^ >]*$", seletor.strip()):
            assert not re.search(r"(?:^|;)(?:bottom|left|right|inset|transform|float):|margin[^:;]*:[^;]*-\d", corpo), seletor


def test_quando_falta_altura_o_cartao_vira_barra_com_os_botoes(casa):
    """N1 (reverificação de 29/11/2026): letra 150% e janela baixa deixavam 0 a 39 px para
    trabalhar. O contrato é o do estilo e do script; a medição é na tela."""
    css = (RAIZ / "static" / "comunicacao.css").read_text(encoding="utf-8")
    js = (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    # a área de trabalho pede 240 px da tela (a letra grande não os aumenta) e o cartão cede antes
    assert "flex:1 1 calc(240px / var(--cg-escala,1))" in css and "flex:0 999 auto" in css
    assert "MINIMO_DE_TRABALHO = 240" in js and 'classList.add("cm-curto")' in js
    assert "MINIMO_COM_A_BARRA = 130" in js and 'classList.add("cm-minimo")' in js
    # N3: nunca mais baixa que a faixa do grau 2, e de cor cheia
    faixa = int(re.search(r"\.cm-faixa\{[^}]*min-height:(\d+)px", css).group(1))
    for seletor in (r"html \.cm-cartao\.cm-curto\.cm-curto\.cm-curto", r"html \.cm-cartao\.cm-curto\.cm-minimo\.cm-minimo"):
        barra = re.search(seletor + r"\{([^}]*)\}", css).group(1)
        assert int(re.search(r"min-height:(\d+)px", barra).group(1)) > faixa
        assert "position:" not in barra and "display:none" not in barra
    assert "background:var(--cm-barra,var(--cm-cartao));color:#fff" in css
    assert ".cm-cartao.cm-imediata{--cm-barra:var(--cm-imediata)}" in css
    # decide ao abrir, ao mudar o aviso e ao mudar o tamanho de qualquer coisa do alto
    corpo = js[js.index("function ligarMoldura"):js.index("O AVISO NOVO */")]
    assert corpo.count("caberNaTela();") >= 2 and "ResizeObserver" in corpo and '"resize"' in corpo
    # na barra ficam «Aviso da gerência», quem mandou, o título, «Estou fazendo», «Recolher» e
    # «Ler»; some só o que se lê na gaveta
    _envelhecer(casa, _aviso(casa), 70)
    html = _tela(_entrar(casa, "ester", "novo"))
    cartao = html[html.index('class="cm-cartao'):].split("</section>")[0]
    assert re.search(r'class="button cm-ler" href="/comunicacao\?[^"]*aba=avisos[^"]*" data-cm-ver-aviso', cartao)
    some = "".join(s for s, c in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
                   if "cm-curto" in s and "display:none" in c and ":not(.cm-curto)" not in s)
    assert "form" not in some and "button" not in some and ".cm-cartao-acoes>a:not(.cm-ler)" in some
    for fica in ("cm-cartao-topo", "cm-cartao-de", "cm-cartao-t{", "cm-cartao-t,"):
        assert fica not in some
    assert re.search(r'class="cm-cartao-de">De <strong>GINA DE TESTE</strong><span class="cm-so-inteiro">', cartao)


def test_o_campo_em_uso_continua_a_vista_quando_o_cartao_chega():
    """N2: no alto da área, o campo em que se digitava sumia até a próxima tecla."""
    js = (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    semPular = js[js.index("function semPular"):js.index("function faltaDoCampo")]
    assert "var campoEstava = faltaDoCampo(rolagem) === 0" in semPular
    assert semPular.index("rolagem.scrollTop +=") < semPular.index("if (campoEstava) { campoAVista(rolagem); }")


def test_o_cartao_ocupa_espaco_proprio_e_nao_flutua_sobre_a_tela(casa):
    """R7: flutuando, cobria busca, filtros e abas da direita, e rolar não os trazia de
    volta (verificação de 29/11/2026). O contrato é o do estilo; a medição é na tela."""
    css = (RAIZ / "static" / "comunicacao.css").read_text(encoding="utf-8")
    regras = [corpo for seletor, corpo in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
              if re.search(r"\.cm-cartao(?![\w-])", seletor)]
    assert regras
    for regra in regras:
        assert "position:fixed" not in regra and "position:absolute" not in regra, regra
    # layout novo: no fluxo da coluna, entre as barras do alto e a área que rola
    assert re.search(r'\[data-layout="novo"\] \.cm-cartao\{position:static;order:1;', css)
    assert ".cg-area:has(.cm-cartao)>.cg-rolagem{order:2;" in css
    # a janela que a casa abre fica por cima dele
    assert int(re.search(r"\.cm-cartao\{[^}]*z-index:(\d+)", css).group(1)) < 30
    # o script não volta a pôr posição no cartão
    assert "--cm-topo" not in css + (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    # nos dois layouts ele nasce dentro da área de trabalho, antes do conteúdo
    _envelhecer(casa, _aviso(casa), 70)
    for layout, abre, conteudo in (("novo", '<div class="cg-area">', 'id="conteudo"'),
                                   ("antigo", '<main class="main">', '<header class="topbar">')):
        html = _tela(_entrar(casa, "ester", layout))
        assert html.index(abre) < html.index('class="cm-cartao') < html.index(conteudo), layout
        assert "Fechar" not in html[html.index('class="cm-cartao'):].split("</section>")[0]


def test_no_grau_maximo_o_trabalho_continua(casa):
    """R7: o cartão não é modal — a tela segue inteira, clicável, e grava."""
    aid = _aviso(casa, urgencia=CA.IMEDIATA)
    c = _entrar(casa, "ester")
    html = _tela(c, "/caixa/protocolos")
    assert _tem_cartao(html)
    cartao = html[html.index('class="cm-cartao'):]
    cartao = cartao[:cartao.index("</section>")]
    assert 'role="region"' in cartao
    assert "aria-modal" not in cartao and "alertdialog" not in cartao and "<dialog" not in cartao
    assert " inert" not in html
    # a tela de trabalho continua lá, com os formulários dela
    assert html.count("<form") > 4
    # e grava: com o cartão na tela, outra ação do sistema passa normalmente
    r = _post(c, "/comunicacao/grupos/novo", nome="Balcão", membros=str(casa["ids"]["ana"]))
    assert r.status_code == 302
    assert _destino(casa, aid, "ester")["situacao"] == CA.ESPERANDO
    # nem o estilo nem o script travam a página
    css = (RAIZ / "static" / "comunicacao.css").read_text(encoding="utf-8")
    js = (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    assert "pointer-events:none" not in css.replace(" ", "")
    for proibido in ("showModal", ".inert", "aria-modal", "overflow = \"hidden\"", "preventDefault();\n      return false"):
        assert proibido not in js


def test_harmonicamente_sem_som_sem_piscar_e_com_menos_movimento(casa):
    css = (RAIZ / "static" / "comunicacao.css").read_text(encoding="utf-8")
    js = (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    tpl = "".join(p.read_text(encoding="utf-8") for p in (RAIZ / "templates").glob("*comunicacao*.html"))
    reduzido = css[css.index("@media (prefers-reduced-motion:reduce)"):]
    assert ".cm-cartao{animation:none" in reduzido.replace(" ", "")
    assert "45s" in re.search(r"\.cm-cartao\{[^}]*\}", css).group(0)
    assert "<audio" not in tpl and "Audio(" not in js and "AudioContext" not in js
    assert "blink" not in css
    assert 'aria-live="polite"' in tpl


FEITO_TEXTO = "Conferi os 40 selos do lote 3."


def _por(casa, aviso_id: int, login: str, **campos) -> None:
    """Muda a linha da pessoa (o tempo, sem esperar por ele)."""
    with casa["db"].transaction() as con:
        for campo, valor in campos.items():
            banco(con).escrever(f"UPDATE cm_aviso_destinos SET {campo}=%s WHERE aviso_id=%s AND user_id=%s",
                                (valor, aviso_id, casa["ids"][login]))


def _ha(minutos: float) -> str:
    return (datetime.now() - timedelta(minutes=minutos)).strftime(ISO)


def _cartao(html: str) -> str:
    return html[html.index('class="cm-cartao'):].split("</section>")[0]


def test_estou_fazendo_nao_tira_o_aviso_da_tela(casa):
    """O titular, 30/11/2026: «é possível a escrevente dizer que está fazendo e simplesmente
    esquecer». O aviso fica na faixa, o botão continua âmbar, e tudo fica na trilha."""
    aid = _aviso(casa)
    _envelhecer(casa, aid, 70)
    c = _entrar(casa, "ester")
    assert _tem_cartao(_tela(c))
    r = _post(c, f"/comunicacao/avisos/{aid}/fazendo", next="/minha-rotina")
    assert r.status_code == 302 and r.headers["Location"].endswith("/minha-rotina")
    html = _tela(c)
    assert not _tem_cartao(html) and _tem_faixa(html)
    faixa = html[html.index('class="cm-faixa"'):].split("</section>")[0]
    assert "Fazendo há" in faixa and "o cartão volta às" in faixa and "Já fiz" in faixa
    assert "Fechar" not in faixa and "Estou fazendo" not in faixa
    assert re.search(r'class="cm-atalho cm-com-aviso"', html)
    d = _destino(casa, aid, "ester")
    assert d["situacao"] == CA.FAZENDO and d["fazendo_em"] and d["visto_em"] and d["volta_em"]
    assert "FAZENDO" in _eventos(casa, aid, "ester")
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT COUNT(*) FROM audit_logs WHERE action='COMUNICACAO_AVISO_FAZENDO' "
                                "AND entity_id=%s AND user_id=%s", (str(aid), casa["ids"]["ester"])) == 1
    # o outro escrevente continua sendo cobrado
    assert _tem_cartao(_tela(_entrar(casa, "ana")))
    # repetir não grava outra vez nem renova o prazo
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    assert _eventos(casa, aid, "ester").count("FAZENDO") == 1
    assert _destino(casa, aid, "ester")["volta_em"] == d["volta_em"]


@pytest.mark.parametrize("urgencia, prazos", [
    (CA.NORMAL, [60, 30, 15, 10, 10]), (CA.URGENTE, [30, 15, 10, 10]), (CA.IMEDIATA, [15, 10, 10])])
def test_cada_ainda_estou_fazendo_vale_metade_ate_dez_minutos(urgencia, prazos):
    assert [CA.prazo_da_volta(urgencia, n) for n in range(len(prazos))] == prazos


def test_o_cartao_volta_perguntando_se_ja_fez(casa):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 200)
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    _por(casa, aid, "ester", fazendo_em=_ha(61), volta_em=_ha(1))
    html = _tela(c)
    cartao = _cartao(html)
    assert "Você disse que está fazendo há 1 h 01. Já fez?" in cartao
    assert "Já fiz" in cartao and "Ainda estou fazendo" in cartao and ">Estou fazendo<" not in cartao
    # o «vi» grava a volta uma vez só
    for _ in range(3):
        _post(c, "/comunicacao/avisos/visto", fetch=True, ids=str(aid))
    assert _eventos(casa, aid, "ester").count("VOLTOU") == 1
    # «ainda»: desce à faixa por um prazo menor; clique repetido não ganha outro
    assert _post(c, f"/comunicacao/avisos/{aid}/ainda", fetch=True).get_json() == {"ok": True}
    _post(c, f"/comunicacao/avisos/{aid}/ainda", fetch=True)
    d = _destino(casa, aid, "ester")
    assert d["aindas"] == 1 and _eventos(casa, aid, "ester").count("AINDA_FAZENDO") == 1
    falta = (CM._dt(d["volta_em"]) - datetime.now()).total_seconds() / 60
    assert 28 < falta <= 30.1
    html = _tela(c)
    assert _tem_faixa(html) and not _tem_cartao(html)
    # e volta de novo, quantas vezes for, até o «feito»
    _por(casa, aid, "ester", volta_em=_ha(0.5))
    assert "Ainda estou fazendo" in _cartao(_tela(c))
    _post(c, "/comunicacao/avisos/visto", fetch=True, ids=str(aid))
    assert _eventos(casa, aid, "ester").count("VOLTOU") == 2


def test_quem_ja_estava_fazendo_antes_da_mudanca_volta_a_ser_cobrado(casa):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 3000)
    _por(casa, aid, "ester", situacao="FAZENDO", fazendo_em=_ha(2900))
    assert "há 2 dias. Já fez?" in _cartao(_tela(_entrar(casa, "ester")))


def test_o_recolher_tambem_vale_para_o_cartao_que_voltou(casa):
    aid = _aviso(casa)
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    _por(casa, aid, "ester", volta_em=_ha(1))
    assert _post(c, f"/comunicacao/avisos/{aid}/recolher", fetch=True).get_json() == {"ok": True}
    assert not _tem_cartao(_tela(c))
    _por(casa, aid, "ester", recolhido_ate=_ha(0.1))
    assert _tem_cartao(_tela(c))


def test_feito_pede_o_que_foi_feito_e_so_ele_tira_da_tela(casa):
    aid = _aviso(casa, urgencia=CA.IMEDIATA)
    c = _entrar(casa, "ester")
    for vazio in ({}, {"feito_texto": ""}, {"feito_texto": "   ok    "}, {"feito_texto": "feito"}):
        r = _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True, **vazio)
        assert r.status_code == 400 and "o que foi feito" in r.get_json()["erro"]
    assert _destino(casa, aid, "ester")["situacao"] == CA.ESPERANDO and _tem_cartao(_tela(c))
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    r = _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    assert r.get_json() == {"ok": True}
    html = _tela(c)
    assert not _tem_cartao(html) and not _tem_faixa(html) and "cm-com-aviso" not in html
    d = _destino(casa, aid, "ester")
    assert d["situacao"] == CA.FEITO and d["feito_texto"] == FEITO_TEXTO and not d["conferido_em"]
    # direto, sem passar por «fazendo», vale: grava os dois momentos
    ana = _entrar(casa, "ana")
    _post(ana, f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    d = _destino(casa, aid, "ana")
    assert d["situacao"] == CA.FEITO and d["fazendo_em"] and d["feito_em"]
    assert _eventos(casa, aid, "ana") == ["FAZENDO", "FEITO"]
    # o formulário está na gaveta, com o campo obrigatório
    _aviso(casa, titulo="Outro aviso")
    html = _tela(_entrar(casa, "ester"), "/comunicacao/painel?aba=avisos")
    assert 'name="feito_texto"' in html and "required" in html and "esperando conferência" in html


def test_quem_mandou_confere_ou_devolve_e_o_devolvido_volta_na_hora(casa):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 5)                     # ainda seria só o sinal
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    gina = _entrar(casa, "gina")
    assert "1 a conferir</span>" in _tela(gina, "/comunicacao?aba=avisos")
    html = _tela(gina, f"/comunicacao/avisos/{aid}")
    assert FEITO_TEXTO in html and "Conferido</button>" in html and "Devolver" in html
    ester = casa["ids"]["ester"]
    # sem motivo não devolve
    _post(gina, f"/comunicacao/avisos/{aid}/devolver/{ester}", motivo="  ")
    assert _destino(casa, aid, "ester")["situacao"] == CA.FEITO
    r = _post(gina, f"/comunicacao/avisos/{aid}/devolver/{ester}", motivo="Falta o selo 17 <b>do lote</b>")
    assert r.status_code == 302
    d = _destino(casa, aid, "ester")
    assert d["situacao"] == CA.ESPERANDO and d["devolucoes"] == 1
    cartao = _cartao(_tela(c))
    assert "GINA DE TESTE devolveu:" in cartao and "Falta o selo 17 &lt;b&gt;do lote&lt;/b&gt;" in cartao
    assert "DEVOLVIDA" in _eventos(casa, aid)
    # fez de novo; agora confere
    _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto="Achei o selo 17 e conferi.")
    _post(gina, f"/comunicacao/avisos/{aid}/conferir", pessoa=str(ester))
    d = _destino(casa, aid, "ester")
    assert d["conferido_em"] and d["conferido_por_nome"] == "GINA DE TESTE"
    _post(gina, f"/comunicacao/avisos/{aid}/conferir", pessoa=str(ester))
    assert _eventos(casa, aid).count("CONFERIDA") == 1
    assert not re.search(r"\d a conferir</span>", _tela(gina, "/comunicacao?aba=avisos"))
    html = _tela(gina, f"/comunicacao/avisos/{aid}")
    assert "devolveu" in html and "devolvido 1×" in html and "conferido por GINA DE TESTE" in html
    with casa["db"].connect() as con:
        for acao in ("COMUNICACAO_AVISO_DEVOLVIDO", "COMUNICACAO_AVISO_CONFERIDO"):
            assert banco(con).valor("SELECT COUNT(*) FROM audit_logs WHERE action=%s", (acao,)) == 1


@pytest.mark.parametrize("login, esperado", [("ester", 403), ("carla", 403), ("tiago", 302), ("mario", 302)])
def test_so_quem_mandou_ou_o_administrador_confere_e_devolve(casa, login, esperado):
    aid = _aviso(casa)
    ana = casa["ids"]["ana"]
    _post(_entrar(casa, "ana"), f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    c = _entrar(casa, login)
    assert _post(c, f"/comunicacao/avisos/{aid}/devolver/{ana}", motivo="Falta conferir").status_code == esperado
    assert _post(c, f"/comunicacao/avisos/{aid}/conferir", pessoa=str(ana)).status_code == esperado
    assert (_destino(casa, aid, "ana")["situacao"] == CA.ESPERANDO) == (esperado == 302)


def test_gerente_nao_confere_o_aviso_de_outro(casa):
    aid = _aviso(casa, de="mario")
    ana = casa["ids"]["ana"]
    _post(_entrar(casa, "ana"), f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    gina = _entrar(casa, "gina")
    assert _post(gina, f"/comunicacao/avisos/{aid}/conferir", pessoa=str(ana)).status_code == 403
    assert "Conferido</button>" not in _tela(gina, f"/comunicacao/avisos/{aid}")


def test_so_ciencia_encerra_com_ciente_e_nao_se_confere(casa):
    aid = _aviso(casa, tipo=CA.CIENCIA, urgencia=CA.IMEDIATA)
    c = _entrar(casa, "ester")
    cartao = _cartao(_tela(c))
    assert ">Ciente<" in cartao and "Estou fazendo" not in cartao
    r = _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    assert r.status_code == 400 and "ciência" in r.get_json()["erro"]
    assert _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True).get_json() == {"ok": True}
    html = _tela(c)
    assert not _tem_cartao(html) and not _tem_faixa(html)
    assert _eventos(casa, aid, "ester") == ["CIENTE"]
    gina = _entrar(casa, "gina")
    assert not re.search(r"\d a conferir</span>", _tela(gina, "/comunicacao?aba=avisos"))
    _post(gina, f"/comunicacao/avisos/{aid}/devolver/{casa['ids']['ester']}", motivo="Leia de novo")
    assert _destino(casa, aid, "ester")["situacao"] == CA.FEITO


def test_o_mais_urgente_vem_primeiro_no_cartao(casa):
    """Defeito 4 da verificação: o imediato ficava escondido atrás do normal mais antigo."""
    _envelhecer(casa, _aviso(casa), 200)
    _aviso(casa, titulo="Atender o balcão agora", urgencia=CA.IMEDIATA)
    cartao = _cartao(_tela(_entrar(casa, "ester")))
    assert "Atender o balcão agora" in cartao and "1 de 2" in cartao


def test_a_gestao_ve_quem_esta_adiando(casa):
    aid = _aviso(casa)
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    _por(casa, aid, "ester", volta_em=_ha(1))
    _post(c, f"/comunicacao/avisos/{aid}/ainda", fetch=True)
    gina = _entrar(casa, "gina")
    assert "1 adiando" in _tela(gina, "/comunicacao/avisos")
    html = _tela(gina, f"/comunicacao/avisos/{aid}")
    assert "«ainda estou fazendo» 1×" in html and "cartão às" in html


@pytest.mark.parametrize("texto", [
    "aaaaaaaaaa", "..........", "\u200b" * 12, "feito", "feitooooooooo", "ok ok ok ok", "1234567890", "a b c d e f", "fiz tudo",
    "x" + "\u200b" * 20 + "y", "          "])
def test_o_feito_que_nao_diz_nada_e_recusado(texto):
    with pytest.raises(CM.ComunicacaoErro):
        CA.texto_do_feito(texto)


@pytest.mark.parametrize("texto", ["Conferi os selos", "já está conferido", "Liguei e remarquei p/ terça",
                                   "Nota 123 emitida"])
def test_o_feito_curto_que_diz_algo_passa(texto):
    assert CA.texto_do_feito(f"  {texto}\u200b ") == texto


def test_quem_mandou_e_cobrado_a_conferir(casa):
    """Verificação de 30/11/2026: o feito que ninguém confere é o mesmo esquecimento, com outro botão."""
    aid = _aviso(casa)
    _post(_entrar(casa, "ester"), f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    gina = _entrar(casa, "gina")
    j = gina.get("/comunicacao/estado.json").get_json()
    assert j["conferir"] == 1 and j["esperando"] == 0 and "cm-faixa-conferir" not in j["html"]
    html = _tela(gina)
    assert re.search(r'class="cm-atalho cm-com-aviso"', html) and re.search(r"data-cm-conta[^>]*>1<", html)
    # passou de uma hora: vira faixa, sem fechar, até conferir ou devolver
    _por(casa, aid, "ester", feito_em=_ha(61))
    j2 = gina.get("/comunicacao/estado.json").get_json()
    assert j2["versao"] != j["versao"] and "1 feito espera sua conferência" in j2["html"]
    faixa = _tela(gina).split("cm-faixa-conferir")[1].split("</section>")[0]
    assert f'href="/comunicacao/avisos/{aid}"' in faixa and "Fechar" not in faixa and "há 1 h 01" in faixa
    # quem não mandou não é cobrado, nem o administrador, com quem mandou na casa
    for login in ("ester", "mario", "carla"):
        assert "cm-faixa-conferir" not in _tela(_entrar(casa, login))
    # quem mandou saiu da casa: fica com o administrador
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE users SET active=0 WHERE username='gina'")
    assert "cm-faixa-conferir" in _tela(_entrar(casa, "mario"))
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE users SET active=1 WHERE username='gina'")
    _post(_entrar(casa, "gina"), f"/comunicacao/avisos/{aid}/conferir", pessoa=str(casa["ids"]["ester"]))
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "gina"))


def test_o_feito_sem_conferir_nao_some_do_painel_de_quem_fez(casa):
    aid = _aviso(casa)
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    _por(casa, aid, "ester", feito_em=_ha(60 * 24 * 30))
    assert "esperando conferência" in _tela(c, "/comunicacao/painel?aba=avisos")
    _por(casa, aid, "ester", conferido_em=_ha(60 * 24 * 29))
    assert "Conferir os selos do lote de ontem" not in _tela(c, "/comunicacao/painel?aba=avisos")


@pytest.mark.parametrize("login", ["mario", "tiago"])
def test_ninguem_confere_devolve_nem_encerra_o_proprio(casa, login):
    aid = _aviso(casa)                             # gina manda a todos; o administrador também recebe
    c = _entrar(casa, login)
    eu = casa["ids"][login]
    # sem fazer, não encerra o aviso para se livrar dele
    _post(c, f"/comunicacao/avisos/{aid}/encerrar")
    with casa["db"].connect() as con:
        assert not banco(con).valor("SELECT encerrado_em FROM cm_avisos WHERE id=%s", (aid,))
    _post(c, f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    assert f'devolver/{eu}"' not in _tela(c, f"/comunicacao/avisos/{aid}")
    _post(c, f"/comunicacao/avisos/{aid}/conferir", pessoa=str(eu))
    _post(c, f"/comunicacao/avisos/{aid}/devolver/{eu}", motivo="Eu mesmo devolvo")
    _post(c, f"/comunicacao/avisos/{aid}/encerrar")
    d = _destino(casa, aid, login)
    assert d["situacao"] == CA.FEITO and not d["conferido_em"]
    with casa["db"].connect() as con:
        assert not banco(con).valor("SELECT encerrado_em FROM cm_avisos WHERE id=%s", (aid,))
    # conferido por quem mandou, o administrador volta a poder encerrar
    _post(_entrar(casa, "gina"), f"/comunicacao/avisos/{aid}/conferir", pessoa=str(eu))
    _post(c, f"/comunicacao/avisos/{aid}/encerrar")
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT encerrado_em FROM cm_avisos WHERE id=%s", (aid,))


def _feito(casa, aviso_id: int, login: str, minutos: float = 0) -> None:
    _post(_entrar(casa, login), f"/comunicacao/avisos/{aviso_id}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    if minutos:
        _por(casa, aviso_id, login, feito_em=_ha(minutos))


def _usuario(casa, login: str, **campos) -> None:
    with casa["db"].transaction() as con:
        for campo, valor in campos.items():
            banco(con).escrever(f"UPDATE users SET {campo}=%s WHERE username=%s", (valor, login))


@pytest.mark.parametrize("mudou", [{"role": "USER"}, {"role": "AUDITOR"}, {"active": 0}])
def test_quem_mandou_perdeu_o_papel_ou_saiu_e_a_cobranca_sobe(casa, mudou):
    aid = _aviso(casa)
    _feito(casa, aid, "ester", 61)
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "mario"))
    _usuario(casa, "gina", **mudou)
    for login in ("mario", "tiago"):
        html = _tela(_entrar(casa, login))
        assert "cm-faixa-conferir" in html and "mandado por GINA DE TESTE" in html
    _post(_entrar(casa, "tiago"), f"/comunicacao/avisos/{aid}/conferir", pessoa=str(casa["ids"]["ester"]))
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "mario"))


def test_um_dia_sem_conferir_sobe_aos_administradores(casa):
    aid = _aviso(casa)
    _feito(casa, aid, "ester", 60 * 24 - 5)
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "mario"))
    _por(casa, aid, "ester", feito_em=_ha(60 * 24 + 1))
    j = _entrar(casa, "mario").get("/comunicacao/estado.json").get_json()
    assert j["conferir"] == 1 and "cm-faixa-conferir" in j["html"]
    assert "cm-faixa-conferir" in _tela(_entrar(casa, "gina"))          # e continua com quem mandou
    for login in ("ester", "ana", "carla"):
        assert "cm-faixa-conferir" not in _tela(_entrar(casa, login))


def test_o_feito_do_administrador_e_cobrado_de_outro(casa):
    """Quem mandou saiu: o feito de um administrador é com o outro, e nunca com ele mesmo."""
    aid = _aviso(casa)
    _feito(casa, aid, "mario", 61)
    _usuario(casa, "gina", active=0)
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "mario"))
    assert "cm-faixa-conferir" in _tela(_entrar(casa, "tiago"))


def test_quem_recebeu_nao_encerra_sem_fazer_nem_com_quem_mandou_fora(casa):
    aid = _aviso(casa)
    _usuario(casa, "gina", active=0)
    mario = _entrar(casa, "mario")

    def encerrado():
        with casa["db"].connect() as con:
            return banco(con).valor("SELECT encerrado_em FROM cm_avisos WHERE id=%s", (aid,))

    _post(mario, f"/comunicacao/avisos/{aid}/encerrar")
    assert not encerrado()
    _feito(casa, aid, "mario")
    _post(mario, f"/comunicacao/avisos/{aid}/encerrar")
    assert not encerrado()                      # o TI pode conferir: não encerra antes
    # sozinho na casa para conferir, e com a parte dele feita: pode encerrar
    _usuario(casa, "tiago", active=0)
    _post(mario, f"/comunicacao/avisos/{aid}/encerrar")
    assert encerrado()


def _encerrado(casa, aid: int):
    with casa["db"].connect() as con:
        return banco(con).valor("SELECT encerrado_em FROM cm_avisos WHERE id=%s", (aid,))


def test_robo_nao_conta_como_quem_confere(casa):
    """F1: com o robô administrador na conta, o aviso do único administrador ficava preso."""
    aid = _aviso(casa)
    _usuario(casa, "gina", active=0)
    _usuario(casa, "tiago", eh_robo=1, role="ADMIN")
    _feito(casa, aid, "mario")
    _post(_entrar(casa, "mario"), f"/comunicacao/avisos/{aid}/encerrar")
    assert _encerrado(casa, aid)


def test_com_quem_mandou_na_casa_o_unico_administrador_espera_a_conferencia(casa):
    aid = _aviso(casa)
    _usuario(casa, "tiago", active=0)
    _feito(casa, aid, "mario")
    _post(_entrar(casa, "mario"), f"/comunicacao/avisos/{aid}/encerrar")
    assert not _encerrado(casa, aid)            # a gina, que mandou, pode conferir
    _usuario(casa, "gina", role="USER")
    _post(_entrar(casa, "mario"), f"/comunicacao/avisos/{aid}/encerrar")
    assert _encerrado(casa, aid)                # perdeu o papel: não há mais quem confira


def test_a_cobranca_que_sobe_nao_vai_a_outro_gerente(casa):
    casa["db"].create_user("gilda", "GILDA DE TESTE", SENHA, "MANAGER")
    aid = _aviso(casa)
    _feito(casa, aid, "ester", 60 * 24 * 3)
    assert "cm-faixa-conferir" in _tela(_entrar(casa, "mario"))
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "gilda"))
    _usuario(casa, "gina", active=0)
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "gilda"))


def test_o_aviso_do_ti_nao_sobe_antes_da_hora(casa):
    aid = _aviso(casa, de="tiago")
    _feito(casa, aid, "ester", 61)
    assert "cm-faixa-conferir" in _tela(_entrar(casa, "tiago"))
    assert "cm-faixa-conferir" not in _tela(_entrar(casa, "mario"))


def test_a_versao_do_estado_muda_com_o_aviso_a_conferir(casa):
    um, dois = _aviso(casa), _aviso(casa, titulo="Segundo aviso")
    _feito(casa, um, "ester", 120)
    gina = _entrar(casa, "gina")
    v1 = gina.get("/comunicacao/estado.json").get_json()["versao"]
    _feito(casa, dois, "ester", 90)
    _post(gina, f"/comunicacao/avisos/{um}/conferir", pessoa=str(casa["ids"]["ester"]))
    j = gina.get("/comunicacao/estado.json").get_json()
    assert j["conferir"] == 1 and j["versao"] != v1 and "Segundo aviso" in j["html"]


def test_nao_se_devolve_em_aviso_encerrado(casa):
    aid = _aviso(casa)
    _feito(casa, aid, "ester")
    gina = _entrar(casa, "gina")
    _post(gina, f"/comunicacao/avisos/{aid}/encerrar")
    _post(gina, f"/comunicacao/avisos/{aid}/devolver/{casa['ids']['ester']}", motivo="Falta conferir")
    d = _destino(casa, aid, "ester")
    assert d["situacao"] == CA.FEITO and d["devolucoes"] == 0


@pytest.mark.parametrize("rota", ["devolver", "conferir"])
def test_a_propria_rota_barra_quem_nao_manda_aviso(casa, monkeypatch, rota):
    aid = _aviso(casa)
    chamadas = []
    monkeypatch.setattr(CA, rota, lambda *a, **k: chamadas.append(1))
    url = f"/comunicacao/avisos/{aid}/{rota}" + (f"/{casa['ids']['ana']}" if rota == "devolver" else "")
    for login in ("ester", "carla"):
        assert _post(_entrar(casa, login), url, motivo="Falta conferir").status_code == 403
    assert not chamadas


def test_o_feito_de_antes_da_mudanca_nao_prende_quem_encerra(casa):
    """E6: o feito da 3.7.23 não tem texto; não há o que conferir."""
    aid = _aviso(casa)
    _por(casa, aid, "mario", situacao="FEITO", feito_em=_ha(5000))
    _post(_entrar(casa, "mario"), f"/comunicacao/avisos/{aid}/encerrar")
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT encerrado_em FROM cm_avisos WHERE id=%s", (aid,))


def test_o_motivo_da_devolucao_fica_no_cartao_depois_de_estou_fazendo(casa):
    aid = _aviso(casa)
    _feito(casa, aid, "ester")
    _post(_entrar(casa, "gina"), f"/comunicacao/avisos/{aid}/devolver/{casa['ids']['ester']}", motivo="Falta o selo 17")
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    _por(casa, aid, "ester", volta_em=_ha(1))
    cartao = _cartao(_tela(c))
    assert "Já fez?" in cartao and "Falta o selo 17" in cartao


def test_o_script_nao_recarrega_a_gaveta_com_texto_comecado_e_o_tempo_anda(casa):
    """Contrato do script (visto na tela)."""
    js = (RAIZ / "static" / "comunicacao.js").read_text(encoding="utf-8")
    assert "&& !escrevendoNoQuadro())" in js and "else { andarOTempo(j.html); }" in js
    # a frase começada fica na memória da moldura, e a recusa não recarrega a gaveta (F4)
    acao = js[js.index('if (f.matches("[data-cm-acao]")) {'):]
    assert acao.index("if (!j.ok) {") < acao.index("window.location.reload();")
    trecho = js[js.index("function memoria()"):js.index("avisos abertos na gaveta contam")]
    assert "window.parent.cmFeitos" in trecho and "Storage" not in trecho
    aid = _aviso(casa)
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    assert f'data-cm-ha="f{aid}"' in c.get("/comunicacao/estado.json").get_json()["html"]


def test_encerrar_diz_quem_ainda_nao_fez(casa):
    aid = _aviso(casa)
    _post(_entrar(casa, "ester"), f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    _post(_entrar(casa, "ana"), f"/comunicacao/avisos/{aid}/feito", fetch=True, feito_texto=FEITO_TEXTO)
    gina = _entrar(casa, "gina")
    html = _tela(gina, f"/comunicacao/avisos/{aid}")
    frase = "3 sem começar, 1 fazendo, 1 feito sem conferir"
    assert f"AINDA FALTA: {frase}" in html and f"Ainda falta: {frase}" in html
    _post(gina, f"/comunicacao/avisos/{aid}/encerrar")
    with casa["db"].connect() as con:
        assert banco(con).valor("SELECT detalhe FROM cm_aviso_eventos WHERE aviso_id=%s AND evento='ENCERRADA'",
                                (aid,)) == frase
    assert "cm-faixa-conferir" not in _tela(gina)


def test_ha_quanto_tempo():
    assert CA.ha_quanto(_t(0), _t(5)) == "5 min"
    assert CA.ha_quanto(_t(0), _t(61)) == "1 h 01"
    assert CA.ha_quanto(_t(0), _t(60 * 24)) == "1 dia"
    assert CA.ha_quanto(_t(0), _t(60 * 50)) == "2 dias"
    assert CA.ha_quanto(None, _t(5)) == ""


def test_a_mudanca_do_esquema_entra_numa_base_da_3_7_23(casa):
    """A casa já tem as tabelas e linhas: as colunas e a régua nova dos eventos entram sem perder."""
    aid = _aviso(casa)
    with casa["db"].transaction() as con:
        bd = banco(con)
        bd.escrever("ALTER TABLE cm_aviso_eventos DROP CONSTRAINT cm_aviso_eventos_evento_v2")
        bd.escrever("ALTER TABLE cm_aviso_eventos ADD CONSTRAINT cm_aviso_eventos_evento_check CHECK (evento IN "
                    "('CRIADA','VISTA','SUBIU_GRAU','RECOLHIDA','FAZENDO','FEITO','ENCERRADA'))")
        for tabela, coluna in (("cm_avisos", "tipo"), ("cm_aviso_destinos", "volta_em"),
                               ("cm_aviso_destinos", "aindas"), ("cm_aviso_destinos", "feito_texto"),
                               ("cm_aviso_eventos", "detalhe")):
            bd.escrever(f"ALTER TABLE {tabela} DROP COLUMN {coluna}")
        for _ in range(2):
            CA.init_avisos_schema(con)
    c = _entrar(casa, "ester")
    _post(c, f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    _por(casa, aid, "ester", volta_em=_ha(1))
    assert _post(c, f"/comunicacao/avisos/{aid}/ainda", fetch=True).get_json() == {"ok": True}
    assert _eventos(casa, aid)[0] == "CRIADA"


def test_recolher_desce_o_cartao_a_faixa_e_ele_volta(casa):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 70)
    c = _entrar(casa, "ester")
    r = _post(c, f"/comunicacao/avisos/{aid}/recolher", fetch=True)
    assert r.get_json()["ok"]
    html = _tela(c)
    assert _tem_faixa(html) and not _tem_cartao(html) and "recolhido até" in html
    assert _destino(casa, aid, "ester")["recolhidas"] == 1
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE cm_aviso_destinos SET recolhido_ate=%s WHERE aviso_id=%s",
                            ((datetime.now() - timedelta(seconds=1)).strftime(ISO), aid))
    assert _tem_cartao(_tela(c))
    assert "RECOLHIDA" in _eventos(casa, aid, "ester")


def test_so_o_cartao_se_recolhe(casa):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 20)
    r = _post(_entrar(casa, "ester"), f"/comunicacao/avisos/{aid}/recolher", fetch=True)
    assert r.status_code == 400 and "cartão" in r.get_json()["erro"]


def test_o_vi_e_as_subidas_de_grau_ficam_gravados_so_pelo_post(casa):
    aid = _aviso(casa)
    _envelhecer(casa, aid, 20)
    c = _entrar(casa, "ester")
    _tela(c)
    c.get("/comunicacao/estado.json")
    assert _eventos(casa, aid, "ester") == []          # GET não grava
    _post(c, "/comunicacao/avisos/visto", fetch=True, ids=str(aid))
    assert _eventos(casa, aid, "ester") == ["VISTA", "SUBIU_GRAU"]
    _post(c, "/comunicacao/avisos/visto", fetch=True, ids=str(aid))
    assert _eventos(casa, aid, "ester") == ["VISTA", "SUBIU_GRAU"]   # o mesmo grau não grava de novo
    _envelhecer(casa, aid, 70)
    _post(c, "/comunicacao/avisos/visto", fetch=True, ids=str(aid))
    assert _eventos(casa, aid, "ester") == ["VISTA", "SUBIU_GRAU", "SUBIU_GRAU"]
    assert _destino(casa, aid, "ester")["grau_max"] == CA.CARTAO
    # quem não recebeu o aviso não grava nada nele
    _post(_entrar(casa, "gina"), "/comunicacao/avisos/visto", fetch=True, ids=str(aid))
    assert not _eventos(casa, aid, "gina")[1:]


def test_o_estado_redesenha_a_insistencia_sem_recarregar(casa):
    aid = _aviso(casa)
    c = _entrar(casa, "ester")
    j = c.get("/comunicacao/estado.json").get_json()
    assert j["esperando"] == 1 and j["grau"] == CA.SINAL and "cm-cartao" not in j["html"]
    _envelhecer(casa, aid, 70)
    j2 = c.get("/comunicacao/estado.json").get_json()
    assert j2["grau"] == CA.CARTAO and 'class="cm-cartao' in j2["html"] and j2["versao"] != j["versao"]


def test_encerrar_tira_da_tela_de_todos(casa):
    aid = _aviso(casa, de="mario")
    gerente = _entrar(casa, "gina")
    assert _post(gerente, f"/comunicacao/avisos/{aid}/encerrar").status_code == 403
    aid2 = _aviso(casa, de="gina", urgencia=CA.IMEDIATA)
    assert _post(gerente, f"/comunicacao/avisos/{aid2}/encerrar").status_code == 302
    assert _post(_entrar(casa, "mario"), f"/comunicacao/avisos/{aid}/encerrar").status_code == 302
    html = _tela(_entrar(casa, "ester"))
    assert not _tem_cartao(html) and not _tem_faixa(html)
    assert "ENCERRADA" in _eventos(casa, aid2)


def test_o_acompanhamento_mostra_quem_viu_fazendo_e_feito(casa):
    aid = _aviso(casa)
    _post(_entrar(casa, "ester"), f"/comunicacao/avisos/{aid}/fazendo", fetch=True)
    html = _tela(_entrar(casa, "gina"), f"/comunicacao/avisos/{aid}")
    assert "ESTER DE TESTE" in html and "Fazendo" in html and "Esperando" in html
    lista = _tela(_entrar(casa, "gina"), "/comunicacao/avisos")
    assert "Conferir os selos do lote de ontem" in lista


# =============================================================== R2: a coluna da direita

def test_o_botao_esta_na_coluna_da_direita_acima_do_whatsapp():
    base = (RAIZ / "templates" / "base_novo.html").read_text(encoding="utf-8")
    apoio = base[base.index('class="cg-apoio"'):base.index("</aside>", base.index('class="cg-apoio"'))]
    assert apoio.index("_comunicacao_atalho.html") < apoio.index("_whatsapp_atalho.html")


def test_a_tela_mostra_o_botao_e_a_gaveta_nos_dois_layouts(casa):
    novo = _tela(_entrar(casa, "ester", "novo"))
    apoio = novo[novo.index('class="cg-apoio"'):]
    assert "data-cm-abrir" in apoio[:apoio.index("</aside>")]
    assert 'data-cm-endereco="/comunicacao/painel"' in novo
    antigo = _tela(_entrar(casa, "ana", "antigo"))
    assert "data-cm-atalho-caixa" in antigo and 'data-layout="novo"' not in antigo


def test_a_gaveta_abre_sem_moldura_e_sem_insistencia_em_dobro(casa):
    _aviso(casa, urgencia=CA.IMEDIATA)
    html = _tela(_entrar(casa, "ester"), "/comunicacao/painel")
    assert "data-cm-app" in html and "cm-corpo-embutido" in html
    assert "data-cm-insistencia" not in html and 'class="cg-apoio"' not in html


# =============================================================== o mensageiro

def test_todo_usuario_conversa_com_qualquer_outro(casa):
    ids = casa["ids"]
    ester, carla = _entrar(casa, "ester"), _entrar(casa, "carla")
    r = _post(ester, f"/comunicacao/para/{ids['carla']}/enviar", fetch=True, texto="Oi, Carla! <b>teste</b>")
    j = r.get_json()
    assert j["ok"] and "/comunicacao/painel" not in j["url"]
    cid = j["conversa_id"]
    assert carla.get("/comunicacao/estado.json").get_json()["nao_lidas"] == 1
    html = _tela(carla, f"/comunicacao?c={cid}")
    assert "Oi, Carla! &lt;b&gt;teste&lt;/b&gt;" in html and "Novas mensagens" in html
    # a resposta, pela mesma conversa (a direta é sempre a mesma)
    r2 = _post(carla, f"/comunicacao/para/{ids['ester']}/enviar", fetch=True, texto="Oi!")
    assert r2.get_json()["conversa_id"] == cid
    # o «li até aqui» só pelo POST
    assert carla.get("/comunicacao/estado.json").get_json()["nao_lidas"] == 0   # respondeu: leu
    novas = ester.get(f"/comunicacao/c/{cid}/novas?depois={j['mensagem_id']}").get_json()
    assert "Oi!" in novas["html"] and "Vista" in novas["recibo"]


def test_quem_nao_participa_nao_le_nem_escreve(casa):
    ids = casa["ids"]
    r = _post(_entrar(casa, "ester"), f"/comunicacao/para/{ids['ana']}/enviar", fetch=True, texto="segredo")
    cid = r.get_json()["conversa_id"]
    intruso = _entrar(casa, "mario")
    assert intruso.get(f"/comunicacao?c={cid}").status_code == 404
    assert intruso.get(f"/comunicacao/c/{cid}/novas?depois=0").status_code == 404
    assert _post(intruso, f"/comunicacao/c/{cid}/enviar", texto="oi").status_code == 404
    busca = _tela(intruso, "/comunicacao/buscar?q=segredo")
    assert "Nada encontrado" in busca and 'class="cm-achados"' not in busca


def test_a_lista_de_conversas_tem_previa_e_nao_lidas(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    _post(ester, f"/comunicacao/para/{ids['ana']}/enviar", fetch=True, texto="Primeira")
    _post(ester, f"/comunicacao/para/{ids['ana']}/enviar", fetch=True, texto="Segunda mensagem")
    html = _tela(_entrar(casa, "ana"), "/comunicacao/painel")
    item = html[html.index('class="cm-item'):]
    assert "ESTER DE TESTE" in item[:600] and "Segunda mensagem" in item[:900]
    assert re.search(r'aria-label="2 não lida\(s\)">2<', html)


def test_o_mesmo_envio_repetido_nao_sai_em_dobro(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    a = _post(ester, f"/comunicacao/para/{ids['ana']}/enviar", fetch=True, texto="uma vez", token="tok-1").get_json()
    b = _post(ester, f"/comunicacao/c/{a['conversa_id']}/enviar", fetch=True, texto="uma vez", token="tok-1").get_json()
    assert a["mensagem_id"] == b["mensagem_id"]


def test_grupo_vista_por_n_de_m_e_resposta(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    r = _post(ester, "/comunicacao/grupos/novo", nome="Protesto", membros=[str(ids["ana"]), str(ids["carla"])])
    cid = int(re.search(r"c=(\d+)", r.headers["Location"]).group(1))
    m1 = _post(ester, f"/comunicacao/c/{cid}/enviar", fetch=True, texto="Bom dia, grupo").get_json()["mensagem_id"]
    ana = _entrar(casa, "ana")
    _post(ana, f"/comunicacao/c/{cid}/lida", fetch=True, ate=str(m1))
    recibo = ester.get(f"/comunicacao/c/{cid}/novas?depois={m1}").get_json()["recibo"]
    assert "Vista por 1 de 2" in recibo and "ANA DE TESTE" in recibo
    _post(ana, f"/comunicacao/c/{cid}/enviar", fetch=True, texto="Bom dia!", resposta_a=str(m1))
    novas = ester.get(f"/comunicacao/c/{cid}/novas?depois={m1}").get_json()["html"]
    assert 'class="cm-citacao"' in novas and "Bom dia, grupo" in novas and "ANA DE TESTE" in novas


def test_quem_gere_o_grupo_e_quem_sai(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    r = _post(ester, "/comunicacao/grupos/novo", nome="Notas", membros=str(ids["ana"]))
    cid = int(re.search(r"c=(\d+)", r.headers["Location"]).group(1))
    ana = _entrar(casa, "ana")
    assert _post(ana, f"/comunicacao/grupos/{cid}", acao="renomear", nome="Outro").status_code == 403
    assert _post(_entrar(casa, "gina"), f"/comunicacao/grupos/{cid}", acao="renomear",
                 nome="Tabelionato de Notas").status_code == 302
    assert _post(ana, f"/comunicacao/grupos/{cid}", acao="sair").status_code == 302
    assert ana.get(f"/comunicacao?c={cid}").status_code == 404
    # nome de grupo não se repete
    r2 = _post(ester, "/comunicacao/grupos/novo", nome="tabelionato de notas", membros=str(ids["carla"]))
    assert r2.status_code == 200 and "Já existe um grupo" in r2.get_data(as_text=True)


def test_editar_e_apagar_so_a_propria_e_so_por_15_minutos(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    j = _post(ester, f"/comunicacao/para/{ids['ana']}/enviar", fetch=True, texto="texto com erro").get_json()
    mid = j["mensagem_id"]
    assert _post(_entrar(casa, "ana"), f"/comunicacao/m/{mid}/editar", fetch=True, texto="x").status_code == 400
    assert _post(ester, f"/comunicacao/m/{mid}/editar", fetch=True, texto="texto certo").get_json()["ok"]
    with casa["db"].connect() as con:
        hist = banco(con).ler("SELECT evento, texto_antes FROM cm_mensagens_historico WHERE mensagem_id=%s", (mid,))
    assert hist == [{"evento": "EDITADA", "texto_antes": "texto com erro"}]
    with casa["db"].transaction() as con:
        banco(con).escrever("UPDATE cm_mensagens SET criada_em=%s WHERE id=%s",
                            ((datetime.now() - timedelta(minutes=16)).strftime(ISO), mid))
    r = _post(ester, f"/comunicacao/m/{mid}/apagar", fetch=True)
    assert r.status_code == 400 and "15 minutos" in r.get_json()["erro"]
    j2 = _post(ester, f"/comunicacao/c/{j['conversa_id']}/enviar", fetch=True, texto="esta sai").get_json()
    assert _post(ester, f"/comunicacao/m/{j2['mensagem_id']}/apagar", fetch=True).get_json()["ok"]
    html = _tela(_entrar(casa, "ana"), f"/comunicacao?c={j['conversa_id']}")
    assert "Mensagem apagada" in html and "esta sai" not in html and "texto certo" in html


def test_anexo_so_para_quem_participa_e_so_tipos_seguros(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64
    r = ester.post(f"/comunicacao/para/{ids['ana']}/enviar",
                   data={"csrf_token": _token(ester), "texto": "o print",
                         "anexo": (io.BytesIO(png), "tela.png")},
                   headers={"X-Requested-With": "fetch"}, content_type="multipart/form-data")
    assert r.get_json()["ok"], r.get_data(as_text=True)
    with casa["db"].connect() as con:
        aid = banco(con).valor("SELECT id FROM cm_anexos")
    baixado = _entrar(casa, "ana").get(f"/comunicacao/anexo/{aid}")
    assert baixado.status_code == 200 and baixado.data == png and baixado.mimetype == "image/png"
    assert _entrar(casa, "mario").get(f"/comunicacao/anexo/{aid}").status_code == 404
    ruim = ester.post(f"/comunicacao/para/{ids['ana']}/enviar",
                      data={"csrf_token": _token(ester), "texto": "x",
                            "anexo": (io.BytesIO(b"<script>"), "pagina.html")},
                      headers={"X-Requested-With": "fetch"}, content_type="multipart/form-data")
    assert ruim.status_code == 400 and "tipo de arquivo" in ruim.get_json()["erro"]


def test_a_busca_acha_sem_acento_so_nas_proprias_conversas(casa):
    ids = casa["ids"]
    _post(_entrar(casa, "ester"), f"/comunicacao/para/{ids['ana']}/enviar", fetch=True,
          texto="Certidão de ônus pronta no balcão")
    html = _tela(_entrar(casa, "ana"), "/comunicacao/buscar?q=certidao onus")
    assert "Certidão de ônus pronta no balcão" in html


def test_o_esquema_roda_de_novo_sem_erro(casa):
    with casa["db"].transaction() as con:
        CM.init_comunicacao_schema(con)
        CM.init_comunicacao_schema(con)


# =============================================================== toda tela abre

def test_toda_tela_da_comunicacao_abre_nas_duas_molduras(casa):
    ids = casa["ids"]
    ester = _entrar(casa, "ester")
    r = _post(ester, "/comunicacao/grupos/novo", nome="Caixa", membros=str(ids["ana"]))
    cid = int(re.search(r"c=(\d+)", r.headers["Location"]).group(1))
    _post(ester, f"/comunicacao/c/{cid}/enviar", fetch=True, texto="oi, grupo")
    aid = _aviso(casa, destino_tipo=CA.DESTINO_GRUPO, grupo_id=str(cid))
    for url in ("/comunicacao", f"/comunicacao?c={cid}", f"/comunicacao?para={ids['carla']}",
                "/comunicacao?aba=avisos", f"/comunicacao?aba=avisos&aviso={aid}",
                "/comunicacao/painel", f"/comunicacao/painel?c={cid}", "/comunicacao/painel?aba=avisos",
                "/comunicacao/grupos/novo", "/comunicacao/grupos/novo?embutido=1",
                f"/comunicacao/grupos/{cid}", f"/comunicacao/grupos/{cid}?embutido=1",
                "/comunicacao/buscar?q=grupo", "/comunicacao/buscar?q=grupo&embutido=1"):
        html = _tela(ester, url)
        assert "Traceback" not in html, url
    assert "Registro de Imóveis" in _tela(ester, "/comunicacao/grupos/novo")   # sugestão por atribuição
    gina = _entrar(casa, "gina")
    for url in ("/comunicacao/avisos", "/comunicacao/avisos/novo", f"/comunicacao/avisos/{aid}"):
        _tela(gina, url)
    # a gestão abre o grupo de que não participa, para gerir
    assert "Mudar o grupo" in _tela(gina, f"/comunicacao/grupos/{cid}")
    assert _entrar(casa, "carla").get(f"/comunicacao/grupos/{cid}").status_code == 404


def test_o_voltar_nao_leva_para_fora_da_casa(casa):
    aid = _aviso(casa)
    c = _entrar(casa, "ester")
    for fora in ("//fora.example/x", "/\\fora.example", "https://fora.example/"):
        r = _post(c, f"/comunicacao/avisos/{aid}/abri", next=fora)
        assert "fora.example" not in r.headers["Location"], fora
