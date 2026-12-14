"""O mapa no topo da matrícula — `ri_geo_mapa.py` (RI025).

O QUE ESTES TESTES PROTEGEM

    sem polígono conferido, sem mapa   sem vigente, sem conferência, conferência pendente ou «não georreferenciado»:
                                       recusa com a frase do que fazer, e nada é gravado
    guardar com data e fonte           PNG, SHA-256, polígono, conferência, fonte, data da base, quem e quando
    nada se reescreve                  gerar de novo é linha nova; a ficha imprime a mais nova
    os dados da ITN 003                coordenadas «[lat,lon],…» em SIRGAS 2000, número do polígono no Mapa, categoria 1–3
    o QR é do Mapa do ONR              link de outro domínio é recusado
    na ficha                           o `.odt` leva o PNG no alto; a ficha sem mapa sai como saía
    na tela                            quem grava gera; o auditor vê e não gera; o PNG sai pela rota
    ao selar a abertura                gera se pode, avisa se não pode, e nunca levanta

Geometria FICTÍCIA, perto de uma latitude do Nordeste; nenhum dado de imóvel real. Nenhum teste fala com o ONR.
"""
from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(Path(__file__).resolve().parent))

pytest.importorskip("geographiclib")
pytest.importorskip("PIL")

import ri_geo_mapa as M
import ri_georref as RGF
from bd_nativo import banco
from test_ri_geo import (AGORA, QUEM, SENHA, _matricula, _quadrado, _token, _vigente,  # noqa: F401
                         db, usuarios)

LINK = "https://app.onr.org.br/mapa/share?code=exemplo-0001"


def _conferir(db, mid, situacao=RGF.SEM_OCORRENCIA, observacao=""):
    with db.transaction() as con:
        return RGF.registrar(con, matricula_id=mid, ocasiao=RGF.OCASIAO_AVULSA, situacao=situacao,
                             observacao=observacao, quem="Maria Exemplo", quem_id=7, agora=AGORA)


def _gerar(db, mid, **extra):
    with db.transaction() as con:
        return M.gerar(con, mid, **{"quem": "Maria Exemplo", "quem_id": 7, "agora": AGORA, **extra})


def _mapas(db, mid) -> int:
    with db.connect() as con:
        return int(banco(con).um("SELECT count(*) AS n FROM ri_geo_mapas WHERE matricula_id = %s", (mid,))["n"])


# ------------------------------------------------------------------ sem polígono conferido, sem mapa

def test_sem_poligono_vigente_nao_ha_mapa_e_nada_se_grava(db):
    mid = _matricula(db, 4015)
    with pytest.raises(M.MapaError) as erro:
        _gerar(db, mid)
    assert "não tem polígono vigente" in str(erro.value) and "sem polígono conferido não há mapa" in str(erro.value)
    assert _mapas(db, mid) == 0


def test_vigente_sem_conferencia_ou_com_ela_pendente_nao_gera(db):
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    with pytest.raises(M.MapaError) as erro:
        _gerar(db, mid)
    assert "não foi conferido" in str(erro.value) and "343-F" in str(erro.value)
    _conferir(db, mid, RGF.PENDENTE)
    with pytest.raises(M.MapaError) as erro:
        _gerar(db, mid)
    assert "PENDENTE" in str(erro.value)
    _conferir(db, mid, RGF.NAO_GEORREFERENCIADO)
    with pytest.raises(M.MapaError) as erro:
        _gerar(db, mid)
    assert "não é georreferenciado" in str(erro.value)
    assert _mapas(db, mid) == 0


# ------------------------------------------------------------------ gerar e guardar

def test_gera_e_guarda_o_png_com_data_fonte_e_quem(db):
    from PIL import Image
    mid, gid = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    conferencia = _conferir(db, mid)
    feito = _gerar(db, mid, numero_poligono="101", categoria="2", link=LINK)
    assert feito["matricula"] == "4015" and feito["geometria_id"] == gid and feito["avisos"] == []
    with db.connect() as con:
        linha = M.ultimo(con, mid, com_png=True)
    png = bytes(linha["png"])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    import hashlib
    assert hashlib.sha256(png).hexdigest() == linha["png_sha256"] == feito["png_sha256"]
    imagem = Image.open(io.BytesIO(png))
    assert imagem.size == (M.LARGURA_PX, M.ALTURA_PX) == (linha["largura_px"], linha["altura_px"])
    assert round(imagem.info["dpi"][0]) == M.DPI
    assert linha["conferencia_id"] == conferencia["id"] and linha["ocasiao"] == M.OCASIAO_AVULSA
    assert linha["gerado_por"] == "Maria Exemplo" and linha["gerado_em"] == AGORA
    assert "sem imagem de satélite" in linha["fonte"] and linha["data_da_base"] == AGORA[:10]
    assert (linha["numero_poligono_mapa"], linha["categoria_poligono"], linha["link_mapa_onr"]) == (101, 2, LINK)
    assert linha["vertices"] == 4 and linha["area_m2"] == pytest.approx(1_222_000, rel=0.01)


def test_coordenadas_no_formato_da_itn_003_lat_lon_sem_repetir_o_fecho(db):
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)
    _gerar(db, mid)
    with db.connect() as con:
        texto = M.ultimo(con, mid)["coordenadas_itn003"]
    pares = re.findall(r"\[(-?\d+\.\d{8}),(-?\d+\.\d{8})\]", texto)
    assert len(pares) == 4, "quatro vértices, sem repetir o que fecha"
    assert pares[0] == ("-7.20000000", "-45.50000000"), "latitude primeiro, como no exemplo da ITN 003"
    assert len(texto) <= 15_000


def test_gerar_de_novo_e_linha_nova_e_repete_o_numero_e_o_link(db):
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)
    primeiro = _gerar(db, mid, numero_poligono="101", categoria="1", link=LINK)
    segundo = _gerar(db, mid)
    assert _mapas(db, mid) == 2 and segundo["id"] > primeiro["id"]
    assert (segundo["numero_poligono_mapa"], segundo["categoria_poligono"], segundo["link_mapa_onr"]) == \
        (101, 1, LINK)
    with db.connect() as con:
        assert M.ultimo(con, mid)["id"] == segundo["id"]
        assert M.png_do_mapa(con, primeiro["id"])["png"][:4] == b"\x89PNG", "o de antes continua guardado"


def test_link_de_fora_do_onr_e_categoria_que_a_itn_nao_tem_sao_recusados(db):
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)
    for link in ("http://app.onr.org.br/mapa/share?code=x", "https://exemplo.invalid/onr.org.br",
                 "https://onr.org.br.exemplo.invalid/x"):
        with pytest.raises(M.MapaError) as erro:
            _gerar(db, mid, link=link)
        assert "Mapa do Registro de Imóveis" in str(erro.value)
    with pytest.raises(M.MapaError) as erro:
        _gerar(db, mid, categoria="4")
    assert "ITN 003" in str(erro.value)
    with pytest.raises(M.MapaError):
        _gerar(db, mid, numero_poligono="abc")
    assert _mapas(db, mid) == 0


def test_conferencia_com_ocorrencia_gera_com_aviso(db):
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid, RGF.COM_OCORRENCIA, "sobreposicao pequena com a vizinha, ja comunicada")
    feito = _gerar(db, mid)
    assert feito["avisos"] and "ocorrência" in feito["avisos"][0]


def test_nomes_dos_vertices_vem_do_memorial_quando_ha():
    anel = [(-45.5, -7.2), (-45.49, -7.2), (-45.49, -7.19)]
    vigente = {"origem_atributos": '{"vertices": [{"nome": "XYZ-M-0001", "lon": -45.5, "lat": -7.2}]}'}
    assert M._nomes_dos_vertices(vigente, anel) == ["XYZ-M-0001", "2", "3"]
    assert M._nomes_dos_vertices({"origem_atributos": None}, anel) == ["1", "2", "3"]


# ------------------------------------------------------------------ na ficha

def _ficha_odt(c, mid) -> zipfile.ZipFile:
    r = c.get(f"/registro-imoveis/{mid}/ficha.odt?formato=odt")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    return zipfile.ZipFile(io.BytesIO(r.data))


def test_a_ficha_leva_o_mapa_no_alto_e_a_sem_mapa_sai_como_saia(usuarios):
    db = usuarios["db"]
    c = usuarios["clientes"]["balcao"]
    sem, _ = _vigente(db, 4016, _quadrado(-45.4, -7.2))
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)
    feito = _gerar(db, mid)
    pacote = _ficha_odt(c, mid)
    nome = f"Pictures/mapa-{feito['png_sha256'][:16]}.png"
    assert nome in pacote.namelist()
    conteudo = pacote.read("content.xml").decode("utf-8")
    assert nome in conteudo and "Planta do polígono conferido" in conteudo
    assert conteudo.index(nome) < conteudo.index("IMÓVEL"), "o mapa vem antes do texto da matrícula"
    manifesto = pacote.read("META-INF/manifest.xml").decode("utf-8")
    assert nome in manifesto
    sem_mapa = _ficha_odt(c, sem)
    assert not any(n.startswith("Pictures/mapa-") for n in sem_mapa.namelist())
    assert "Planta do polígono" not in sem_mapa.read("content.xml").decode("utf-8")


# ------------------------------------------------------------------ na tela

def test_pela_tela_quem_grava_gera_e_o_png_sai(usuarios):
    db = usuarios["db"]
    c = usuarios["clientes"]["gerente"]
    mid, gid = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    html = c.get(f"/registro-imoveis/mapa/{gid}").get_data(as_text=True)
    assert "Mapa no topo da ficha" in html and "Sem mapa:" in html and "não foi conferido" in html
    r = c.post(f"/registro-imoveis/mapa/matricula/{mid}/gerar-mapa", follow_redirects=True,
               data={"csrf_token": _token(c), "numero_poligono": "101", "categoria": "1", "link": LINK})
    assert "não foi conferido" in r.get_data(as_text=True)
    _conferir(db, mid)
    r = c.post(f"/registro-imoveis/mapa/matricula/{mid}/gerar-mapa", follow_redirects=True,
               data={"csrf_token": _token(c), "numero_poligono": "101", "categoria": "1", "link": LINK})
    html = r.get_data(as_text=True)
    assert "Mapa da matrícula 4015 gerado e guardado" in html and "Polígono no Mapa do ONR: nº 101" in html
    with db.connect() as con:
        mapa_id = M.ultimo(con, mid)["id"]
    imagem = c.get(f"/registro-imoveis/mapa/imagem/{mapa_id}.png")
    assert imagem.status_code == 200 and imagem.mimetype == "image/png" and imagem.data[:4] == b"\x89PNG"
    log = [l for l in db.list_logs(10) if l["action"] == "RI_GEO_MAPA_GERADO"]
    assert log and '"com_qr": true' in log[0]["details"]


def test_o_auditor_ve_o_mapa_e_nao_gera(usuarios):
    db = usuarios["db"]
    mid, gid = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)
    _gerar(db, mid)
    c = usuarios["clientes"]["auditor"]
    html = c.get(f"/registro-imoveis/mapa/{gid}").get_data(as_text=True)
    assert "Mapa no topo da ficha" in html and "Gerar de novo" not in html
    r = c.post(f"/registro-imoveis/mapa/matricula/{mid}/gerar-mapa", data={"csrf_token": _token(c)})
    assert r.status_code in (302, 403)
    assert _mapas(db, mid) == 1


# ------------------------------------------------------------------ ao selar a abertura

def test_depois_da_abertura_gera_se_pode_avisa_se_nao_e_nao_repete(db):
    sem = _matricula(db, 4016)
    with db.transaction() as con:
        r = M.depois_da_abertura(con, sem, quem="Maria Exemplo", quem_id=7, agora=AGORA)
    assert not r["gerado"] and r["nivel"] == "warning" and "sai sem o mapa" in r["mensagem"]
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)
    with db.transaction() as con:
        banco(con).escrever("UPDATE ri_matriculas SET selo_abertura_texto = %s WHERE id = %s",
                            ("SELO EXEMPLO 000", mid))
        r = M.depois_da_abertura(con, mid, quem="Maria Exemplo", quem_id=7, agora=AGORA)
    assert r["gerado"] and "topo da ficha" in r["mensagem"]
    with db.connect() as con:
        linha = M.ultimo(con, mid)
    assert linha["ocasiao"] == M.OCASIAO_ABERTURA and linha["selo_abertura"] == "SELO EXEMPLO 000"
    with db.transaction() as con:
        assert M.depois_da_abertura(con, mid, quem="x", quem_id=1, agora=AGORA)["gerado"] is False
    assert _mapas(db, mid) == 1


def test_depois_da_abertura_nunca_levanta(db, monkeypatch):
    mid, _ = _vigente(db, 4015, _quadrado(-45.5, -7.2))
    _conferir(db, mid)

    def quebra(*_a, **_k):
        raise RuntimeError("disco cheio de exemplo")
    monkeypatch.setattr(M, "desenhar", quebra)
    with db.transaction() as con:
        r = M.depois_da_abertura(con, mid, quem="Maria Exemplo", quem_id=7, agora=AGORA)
    assert not r["gerado"] and "disco cheio de exemplo" in r["mensagem"]
