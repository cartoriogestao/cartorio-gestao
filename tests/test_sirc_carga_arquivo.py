"""O arquivo da carga guardado no banco, cifrado (T075, decisões D1, D2 e D3).

O QUE ESTES TESTES GUARDAM
    · D1: «Registrar o envio deste lote» e «registrar pelo relatório» guardam o
      `.mrc` do lote — o mesmo que a tela baixou —, cifrado, com o MD5 do
      protocolo; o relatório sem inserido não guarda nada;
    · a cifra: o arquivo não fica em claro no banco, a cifra copiada para outra
      linha não abre, a chave perdida faz o guardado não abrir (e a tela volta a
      pedir o upload); o MD5 que não bate com o protocolo recusa;
    · D2: a importação do ADMIN só guarda o arquivo de um lote registrado, que
      abre com o CNS da casa e tem dentro todos os assentos do lote; o resto
      recusa; nada vai a disco; só o ADMIN;
    · D3: a carga «digo» só vale como inclusão desta casa com o arquivo guardado;
    · a tela da alteração compara e envia com o arquivo guardado, sem upload; e,
      sem arquivo guardado, o upload segue como antes.

**O SIRC nunca é chamado** (`sirc_cliente._bater` e `enviar` trocados). Nomes,
matrículas e CNS daqui são inventados; o `.mrc` é montado pelo próprio montador.
"""
from __future__ import annotations

import hashlib
import io
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import cofre_cred as COFRE                                       # noqa: E402
import sirc_alteracao_acervo as ALTA                             # noqa: E402
import sirc_carga_arquivo as SCA                                 # noqa: E402
import sirc_remessa as SIRC                                      # noqa: E402
from test_sirc_alteracao_acervo import (                         # noqa: E402,F401
    CNS, SENHA, _con, _envio, _linhas_da_tela, _matricula, _nascimento,
    _preparar, _relatorio, _sirc, _token, _xml_da_inclusao, casa)

pytestmark = pytest.mark.lento

DIGO = "SIRC carga-digo-001, arquivo {h}…, 06/12/2026 14h16: 1 inseridos, 0 erros"


def _lote(casa, aid, *outros, protocolo=None, cns=CNS):
    """O `.mrc` do lote com `aid` (e `outros`), e a inclusão anotada em
    `ge_envios` para cada um, com o hash curto, como nas cargas de 04/12."""
    xml = _xml_da_inclusao(casa, aid, *outros)
    mrc = SIRC.arquivo_mrc(xml, cns=cns)
    h = hashlib.md5(mrc).hexdigest()[:8]
    texto = (protocolo or "SIRC-Web 04/12/2026, carga-acervo-001 (arquivo {h}…)").format(h=h)
    for x in (aid, *outros):
        _envio(casa, f"rc_assentos:{x}:1980-05-10", texto)
    return mrc


def _importar(casa, *arquivos, cliente=None):
    c = cliente or casa["c"]
    return c.post("/rcpn/sirc/carga/arquivos",
                  data={"csrf_token": _token(casa),
                        "mrc": [(io.BytesIO(m), f"carga-{i}.mrc")
                                for i, m in enumerate(arquivos, 1)]},
                  content_type="multipart/form-data", follow_redirects=True)


def _texto(r) -> str:
    return " ".join(r.get_data(as_text=True).split())


def _guardados(casa):
    with casa["db"].connect() as con:
        return SCA.guardados(con)


def _guardar(casa, mrc, *, carga="carga-acervo-001", hash_anotado=None):
    with casa["db"].transaction() as con:
        return SCA.guardar(con, mrc, carga=carga,
                           hash_anotado=(hashlib.md5(mrc).hexdigest()[:8]
                                         if hash_anotado is None else hash_anotado),
                           especie="NASCIMENTO", quantos=1, origem=SCA.IMPORTACAO,
                           registrado_por="quem importou")


# ------------------------------------------------ a cifra


def test_guarda_cifrado_e_le_de_volta(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    md5 = hashlib.md5(mrc).hexdigest()
    feito = _guardar(casa, mrc)
    assert feito == {"md5": md5, "carga": "carga-acervo-001", "ja_estava": False}
    linha = dict(_con(casa).execute(
        "SELECT * FROM sirc_carga_arquivos WHERE md5=?", (md5,)).fetchone())
    assert linha["cifra"].startswith("v1:") and linha["tamanho"] == len(mrc)
    assert mrc.hex() not in linha["cifra"] and mrc[:32].hex() not in linha["cifra"]
    import base64
    assert mrc[:32] not in base64.b64decode(linha["cifra"][3:])
    with casa["db"].connect() as con:
        assert SCA.ler(con, "carga-acervo-001", md5[:8]) == mrc
        assert SCA.ler(con, "carga-acervo-002", md5[:8]) is None
    assert COFRE.situacao(casa["dados"], COFRE.SIRC_CARGA) == "ok"
    # o mesmo arquivo de novo não grava outra vez
    assert _guardar(casa, mrc)["ja_estava"] is True


def test_recusa_o_arquivo_que_nao_e_o_do_protocolo(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    with pytest.raises(SCA.ArquivoDaCargaError, match="não é o do lote"):
        _guardar(casa, mrc, hash_anotado="0123abcd")
    with pytest.raises(SCA.ArquivoDaCargaError, match="não é o do lote"):
        _guardar(casa, mrc, hash_anotado="")
    assert _guardados(casa) == {}


def test_outro_arquivo_para_a_mesma_carga_recusa(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    _guardar(casa, mrc)
    outro = SIRC.arquivo_mrc(_xml_da_inclusao(casa, aid) + "\n", cns=CNS)
    with pytest.raises(SCA.ArquivoDaCargaError, match="já tem outro arquivo"):
        _guardar(casa, outro)


def test_a_cifra_copiada_para_outra_linha_nao_abre(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    md5 = hashlib.md5(mrc).hexdigest()
    _guardar(casa, mrc)
    con = _con(casa)
    cifra = con.execute("SELECT cifra FROM sirc_carga_arquivos").fetchone()["cifra"]
    falso = "f" * 32
    con.execute("INSERT INTO sirc_carga_arquivos (md5, carga, hash_anotado, tamanho, "
                "cifra, origem, registrado_por, registrado_em) VALUES "
                "(?, 'carga-acervo-009', 'ffffffff', 1, ?, ?, 'x', '2026-12-14')",
                (falso, cifra, SCA.IMPORTACAO))
    con.commit()
    with casa["db"].connect() as nativa:
        assert SCA.ler(nativa, "carga-acervo-009", "ffffffff") is None
        assert SCA.ler(nativa, "carga-acervo-001", md5[:8]) == mrc


def test_chave_perdida_volta_a_pedir_o_upload(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    _guardar(casa, mrc)
    assert _preparar(casa, aid)["mrc_de_onde"] == "guardado"
    (Path(casa["dados"]) / COFRE.SIRC_CARGA).unlink()
    p = _preparar(casa, aid)
    assert p["mrc_de_onde"] == "" and p["mrc_guardado"] is None
    assert any("não abriu" in x for x in p["avisos"]), p["avisos"]
    # o upload continua valendo
    assert _preparar(casa, aid, mrc)["pode_enviar"]


# ------------------------------------------------ D1: o registro do lote guarda


def _lote_da_tela(casa, ids):
    html = _texto(casa["c"].get("/rcpn/sirc?carga=montar"))
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    assinatura = re.search(r'name="assinatura" value="([0-9a-f]{12})"', html).group(1)
    mrc = casa["c"].post("/rcpn/sirc/carga/arquivo/1/mrc",
                         data={"csrf_token": token, "assinatura": assinatura}).data
    return token, assinatura, mrc


def test_registrar_o_lote_guarda_o_mrc_baixado(casa):
    ids = [_nascimento(casa, numero=n, nome=f"PESSOA INVENTADA {n}") for n in (51, 52)]
    token, assinatura, mrc = _lote_da_tela(casa, ids)
    r = casa["c"].post("/rcpn/sirc/carga/arquivo/1/registrar",
                       data={"csrf_token": token, "assinatura": assinatura,
                             "inseridos": "2"}, follow_redirects=True)
    assert "O .mrc do lote ficou guardado, cifrado." in _texto(r)
    md5 = hashlib.md5(mrc).hexdigest()
    g = _guardados(casa)
    assert list(g) == ["carga-acervo-001"]
    assert g["carga-acervo-001"]["md5"] == md5
    assert (g["carga-acervo-001"]["origem"], g["carga-acervo-001"]["quantos"],
            g["carga-acervo-001"]["especie"]) == (SCA.REGISTRO, 2, "NASCIMENTO")
    with casa["db"].connect() as con:
        assert SCA.ler(con, "carga-acervo-001", md5) == mrc
    # e a alteração do acervo compara com ele, sem upload
    p = _preparar(casa, ids[0])
    assert p["mrc_de_onde"] == "guardado" and p["erro_do_mrc"] == ""
    assert p["comparacao"] is not None


def test_o_cofre_que_falha_nao_desfaz_o_registro(casa, monkeypatch):
    """O registro do envio vale sem o arquivo guardado; a tela manda importar."""
    ids = [_nascimento(casa, numero=n, nome=f"PESSOA INVENTADA {n}") for n in (55, 56)]
    token, assinatura, _ = _lote_da_tela(casa, ids)

    def _quebrado(*a, **k):
        raise COFRE.CofreError("pasta de dados sem permissão (teste)")
    monkeypatch.setattr(SCA, "_chave_da_cifra", _quebrado)
    r = casa["c"].post("/rcpn/sirc/carga/arquivo/1/registrar",
                       data={"csrf_token": token, "assinatura": assinatura,
                             "inseridos": "2"}, follow_redirects=True)
    html = _texto(r)
    assert "Registrado em Envios às Centrais" in html
    assert "NÃO ficou guardado" in html and "Arquivos da carga" in html
    assert _guardados(casa) == {}
    with casa["db"].connect() as con:
        assert ALTA.elegibilidade(con, ids[0])["inclusao"]["carga"] == "carga-acervo-001"


def test_registrar_pelo_relatorio_guarda_so_com_inserido(casa):
    import sirc_carga_relatorio as SCREL
    ids = [_nascimento(casa, numero=n, nome=f"PESSOA INVENTADA {n}") for n in (61, 62)]
    token, assinatura, mrc = _lote_da_tela(casa, ids)
    md5 = hashlib.md5(mrc).hexdigest()

    def _tabela(*linhas):
        return "Resultado\tMatrícula\tMensagem\n" + "\n".join(
            f"Erro\t{SCREL.forma_do_sirc(_matricula(casa, a))}\t{m}" for a, m in linhas)
    dup = ("O registro civil não pode ser inserido no sistema. Não pode existir "
           "mais de um registro com mesma matrícula.")
    # nenhum inserido: os dois já estavam lá — nada desta casa entrou
    r = casa["c"].post("/rcpn/sirc/carga/arquivo/1/registrar-pelo-relatorio",
                       data={"csrf_token": token, "assinatura": assinatura,
                             "relatorio": _tabela((ids[0], dup), (ids[1], dup)),
                             "identificacao": md5})
    assert r.status_code == 200 and "ficou guardado" not in _texto(r)
    assert _guardados(casa) == {}


def test_registrar_pelo_relatorio_guarda_o_mrc(casa):
    import sirc_carga_relatorio as SCREL
    ids = [_nascimento(casa, numero=n, nome=f"PESSOA INVENTADA {n}") for n in (71, 72)]
    token, assinatura, mrc = _lote_da_tela(casa, ids)
    md5 = hashlib.md5(mrc).hexdigest()
    tabela = ("Resultado\tMatrícula\tMensagem\n"
              f"Sucesso\t{SCREL.forma_do_sirc(_matricula(casa, ids[0]))}\t"
              "O registro foi inserido com sucesso.\n"
              f"Erro\t{SCREL.forma_do_sirc(_matricula(casa, ids[1]))}\t"
              "Cônjuge 1: o logradouro não pode ter marcador de ignorado.")
    r = casa["c"].post("/rcpn/sirc/carga/arquivo/1/registrar-pelo-relatorio",
                       data={"csrf_token": token, "assinatura": assinatura,
                             "relatorio": tabela, "identificacao": md5})
    assert r.status_code == 200 and "O .mrc do lote ficou guardado" in _texto(r)
    g = _guardados(casa)
    assert g["carga-acervo-001"]["md5"] == md5
    assert _preparar(casa, ids[0])["mrc_de_onde"] == "guardado"


# ------------------------------------------------ D2: a importação do ADMIN


def test_importa_o_arquivo_do_lote_registrado(casa):
    aid = _nascimento(casa)
    outro = _nascimento(casa, nome="OUTRO EXEMPLO DE TAL", numero=42, ato=None)
    mrc = _lote(casa, aid, outro)
    html = _texto(casa["c"].get("/rcpn/sirc/carga/arquivos"))
    assert "sem arquivo guardado: 1" in html and "carga-acervo-001" in html
    r = _importar(casa, mrc)
    html = _texto(r)
    assert "guardado como o arquivo da carga-acervo-001" in html
    assert "os 2 assento(s) do lote conferidos" in html
    assert "sem arquivo guardado: 0" in html
    g = _guardados(casa)["carga-acervo-001"]
    assert (g["origem"], g["quantos"], g["especie"]) == (SCA.IMPORTACAO, 2, "NASCIMENTO")
    auditoria = _con(casa).execute(
        "SELECT details FROM audit_logs WHERE action=?",
        ("SIRC_CARGA_ARQUIVO_IMPORTADO",)).fetchall()
    assert len(auditoria) == 1 and "carga-acervo-001" in auditoria[0]["details"]
    # de novo: já estava
    assert "já estava guardado" in _texto(_importar(casa, mrc))
    assert len(_con(casa).execute("SELECT 1 FROM audit_logs WHERE action=?",
                                  ("SIRC_CARGA_ARQUIVO_IMPORTADO",)).fetchall()) == 1


def test_a_importacao_nao_grava_o_arquivo_em_disco(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    _importar(casa, mrc)
    assert _guardados(casa)
    pedaco = mrc[16:80]
    for arquivo in Path(casa["dados"]).rglob("*"):
        if arquivo.is_file() and arquivo.stat().st_size < 8 * 1024 * 1024:
            assert pedaco not in arquivo.read_bytes(), arquivo.name


def test_recusa_o_arquivo_sem_lote_registrado(casa):
    aid = _nascimento(casa)
    _lote(casa, aid)
    estranho = SIRC.arquivo_mrc(_xml_da_inclusao(casa, aid) + "\n", cns=CNS)
    html = _texto(_importar(casa, estranho))
    assert "recusado: Nenhum lote da carga registrado" in html
    assert _guardados(casa) == {}


def test_recusa_o_arquivo_que_nao_abre_com_o_cns_da_casa(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid, cns="999999")          # o MD5 bate com o protocolo
    html = _texto(_importar(casa, mrc))
    assert "não abriu com o CNS da casa" in html
    assert _guardados(casa) == {}


def test_recusa_o_arquivo_sem_um_assento_do_lote(casa):
    aid = _nascimento(casa)
    fora = _nascimento(casa, nome="FORA DO ARQUIVO EXEMPLO", numero=43, ato=None)
    mrc = _lote(casa, aid)
    h = hashlib.md5(mrc).hexdigest()[:8]
    _envio(casa, f"rc_assentos:{fora}:1980-05-10",
           f"SIRC-Web 04/12/2026, carga-acervo-001 (arquivo {h}…)")
    html = _texto(_importar(casa, mrc))
    assert "não estão nele uma vez só" in html and f"assento {fora}" in html
    assert _guardados(casa) == {}


def test_recusa_o_que_nao_e_mrc(casa):
    aid = _nascimento(casa)
    _lote(casa, aid)
    html = _texto(_importar(casa, b"isto nao e um arquivo da carga"))
    assert "recusado" in html and _guardados(casa) == {}


def test_a_importacao_e_so_do_admin(casa):
    from conftest import cg_login
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    casa["db"].create_user("gerente", "GERENTE EXEMPLO", SENHA, "MANAGER")
    c = casa["app"].test_client()
    cg_login(c, "gerente", SENHA)
    assert c.get("/rcpn/sirc/carga/arquivos").status_code == 403
    html = c.get("/rcpn/sirc").get_data(as_text=True)
    token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html).group(1)
    r = c.post("/rcpn/sirc/carga/arquivos",
               data={"csrf_token": token, "mrc": (io.BytesIO(mrc), "x.mrc")},
               content_type="multipart/form-data")
    assert r.status_code == 403 and _guardados(casa) == {}


# ------------------------------------------------ D3: a carga «digo»


def test_a_carga_digo_vale_com_o_arquivo_guardado(casa):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid, protocolo=DIGO)
    sem = _preparar(casa, aid)
    assert sem["inclusao"] is None
    assert any("não há inclusão" in x for x in sem["recusas"])
    assert "guardado como o arquivo da carga-digo-001" in _texto(_importar(casa, mrc))
    com = _preparar(casa, aid)
    assert com["recusas"] == [], com["recusas"]
    assert com["inclusao"]["carga"] == "carga-digo-001"
    assert com["mrc_de_onde"] == "guardado" and com["pode_enviar"]


def test_o_protocolo_digo_nao_e_inclusao_sem_arquivo():
    h = "0a1b2c3d"
    assert ALTA.inclusao_da_carga(DIGO.format(h=h)) is None
    assert ALTA.lote_do_protocolo(DIGO.format(h=h)) == {"carga": "carga-digo-001",
                                                         "hash": h}


# ------------------------------------------------ a tela da alteração


def test_a_tela_compara_e_envia_com_o_arquivo_guardado(casa, monkeypatch):
    aid = _nascimento(casa)
    mrc = _lote(casa, aid)
    _guardar(casa, mrc)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    html = _texto(casa["c"].get(f"/rcpn/{aid}/sirc-alteracao-acervo"))
    assert "guardado no sistema" in html and "campo(s) iguais" in html
    assert "Enviar ao SIRC</button>" in html and 'name="mrc"' not in html
    r = casa["c"].post(f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
                       data={"csrf_token": _token(casa), "confirmo": "1",
                             "matricula_digitada": str(aid)},
                       follow_redirects=True)
    assert "O SIRC aceitou a alteração" in _texto(r)
    assert len(s.chamadas) == 1
    linhas = _linhas_da_tela(casa, aid)
    assert len(linhas) == 1 and linhas[0]["situacao"] == "ENVIADO"
    assert hashlib.md5(mrc).hexdigest() in linhas[0]["mensagem"]


def test_sem_arquivo_guardado_o_envio_pede_o_upload(casa, monkeypatch):
    aid = _nascimento(casa)
    _lote(casa, aid)
    s = _sirc(casa, monkeypatch, lambda xml: _relatorio(_matricula(casa, aid)))
    html = _texto(casa["c"].get(f"/rcpn/{aid}/sirc-alteracao-acervo"))
    assert "não está guardado no sistema" in html and 'name="mrc"' in html
    r = casa["c"].post(f"/rcpn/{aid}/sirc-alteracao-acervo/enviar",
                       data={"csrf_token": _token(casa), "confirmo": "1",
                             "matricula_digitada": str(aid)},
                       follow_redirects=True)
    assert "não há arquivo guardado desta carga" in _texto(r)
    assert s.chamadas == [] and _linhas_da_tela(casa, aid) == []


def test_o_arquivo_guardado_passa_pelas_mesmas_conferencias(casa):
    """Guardado para outra carga que não tem este assento, ele não serve."""
    aid = _nascimento(casa)
    outro = _nascimento(casa, nome="OUTRO EXEMPLO DE TAL", numero=42, ato=None)
    mrc_outro = SIRC.arquivo_mrc(_xml_da_inclusao(casa, outro), cns=CNS)
    h = hashlib.md5(mrc_outro).hexdigest()[:8]
    # a inclusão deste assento aponta (por engano) para o arquivo do outro
    _envio(casa, f"rc_assentos:{aid}:1980-05-10",
           f"SIRC-Web 04/12/2026, carga-acervo-001 (arquivo {h}…)")
    _guardar(casa, mrc_outro)
    p = _preparar(casa, aid)
    assert p["mrc_de_onde"] == "guardado"
    assert "não está nele" in p["erro_do_mrc"] and not p["pode_enviar"]


def test_sem_nada_guardado_a_leitura_e_vazia(casa):
    with casa["db"].connect() as con:
        assert SCA.guardados(con) == {}
        assert SCA.do_lote(con, "carga-acervo-001", "0123abcd") is None
        assert SCA.ler(con, "carga-acervo-001", "0123abcd") is None
        assert SCA.do_lote(con, "carga-acervo-001", "0123") is None   # hash curto demais
