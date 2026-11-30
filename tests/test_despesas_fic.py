"""As cotas do FIC/SREI, FIC-RCPN e FIC-RTDPJ (`despesas_fic`).

O QUE SE PROVA AQUI
    - o boleto se reconhece pela marca E pelo CNPJ do cedente, e o ambíguo, o
      de outro cedente e a linha alterada são recusados;
    - a base é o faturamento da especialidade do Portal do Selo: sem ele não há
      cota (e não zero), e o Livro Diário só aparece como comparação;
    - o Pix só se usa quando é o do operador e do mesmo valor;
    - a cota cadastrada à mão é reconhecida, e não se cadastra de novo;
    - o aviso só fica OK com a cota paga ou declarada com zero;
    - o cadastro nasce AGUARDANDO, mesmo com a regra das guias ligada.

Boletos, valores e serventia fictícios. Os CNPJs dos operadores são trocados
aqui pelos fictícios da lista do anti-vazamento.
"""
import io
import zipfile
from contextlib import contextmanager
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree.ElementTree import Element, SubElement, tostring

import pytest

import despesas as DP
import despesas_automacao as DA
import despesas_fic as FIC
import faturamento_portal as FP
import livro_diario as LD


# ------------------------------------------------------------ boleto fictício

CNPJS_FICTICIOS = {"FIC_SREI": ("00000010000127",), "FIC_RCPN": ("00000011000171",),
                   "FIC_RTDPJ": ("00000012000116", "00000013000160")}


@pytest.fixture(autouse=True)
def _operadores_ficticios(monkeypatch):
    fundos = {c: {**f, "cedente_documento": CNPJS_FICTICIOS[c][0],
                  "documentos_no_boleto": CNPJS_FICTICIOS[c]} for c, f in FIC.FUNDOS.items()}
    monkeypatch.setattr(FIC, "FUNDOS", fundos)


def linha_digitavel(valor: int, vencimento: date, banco: str = "001",
                    livre: str = "0000000000000000000000123") -> str:
    fator = (vencimento - DP._BASE_FATOR_NOVA).days
    sem_dv = f"{banco}9{fator:04d}{valor:010d}{livre}"
    barras = sem_dv[:4] + str(DP._mod11_bancario(sem_dv)) + sem_dv[4:]
    c1 = barras[0:4] + barras[19:24]
    c2, c3 = barras[24:34], barras[34:44]
    c1, c2, c3 = (c + str(DP._mod10(c)) for c in (c1, c2, c3))
    return f"{c1[:5]}.{c1[5:]} {c2[:5]}.{c2[5:]} {c3[:5]}.{c3[5:]} {barras[4]} {barras[5:19]}"


VENC = date(2026, 11, 30)


def texto(fundo: str = "FIC_RCPN", valor: int = 13500, venc: date = VENC, comp: str = "10/2026",
          linha: str | None = None) -> str:
    linha = linha or linha_digitavel(valor, venc)
    r = DP.reais(valor)
    v = venc.strftime("%d/%m/%Y")
    if fundo == "FIC_SREI":
        return (f"Operador Nacional do Registro - 00.000.010/0001-27\nVencimento\n{v}\nR$ {r}\n"
                f"COTA MENSAL FIC/SREI, REFERÊNCIA {comp} - CNS 00.000-0.\n{linha}\n"
                "SERVENTIA EXEMPLO DE CIDADE EXEMPLO")
    if fundo == "FIC_RCPN":
        return (f"OPERADOR NACIONAL DO REGISTRO CIVIL DE PESSOAS NAT - 00.000.011/0001-71\n"
                f"Vencimento\n{v}\nR$ {r}\nFIC-RCPN // Competência {comp} // CNS 000000\n{linha}")
    mes, ano = comp.split("/")
    return (f"GIRO PAGAMENTOS E TECNOLOGIA LTDA - 00.000.012/0001-16\nVencimento\n{v}\n"
            f"(=) Valor do Documento\n{r}\nBeneficiário Final ON RTDPJ - 00.000.013/0001-60\n"
            f"IC ON RTDPJ REF  {mes} {ano}\n{linha}")


def pix(valor=13500, nome="OPERADOR NACIONAL DO REGI"):
    def tlv(campo, v):
        return f"{campo}{len(v):02d}{v}"
    corpo = (tlv("00", "01") + tlv("26", tlv("00", "br.gov.bcb.pix")
                                   + tlv("25", "pix.banco-exemplo.test/cobv/1"))
             + tlv("52", "0000") + tlv("53", "986") + tlv("54", f"{valor / 100:.2f}")
             + tlv("58", "BR") + tlv("59", nome) + tlv("60", "CIDADE EXEMPLO")
             + tlv("62", tlv("05", "***")) + "6304")
    return corpo + DP._crc16(corpo.encode())


def pdf(fundo="FIC_RCPN", qrs=(), **kw) -> bytes:
    import fitz
    import segno
    with fitz.open() as d:
        pagina = d.new_page()
        pagina.insert_text((40, 40), texto(fundo, **kw), fontsize=8)
        for n, conteudo in enumerate(qrs):
            png = io.BytesIO()
            segno.make(conteudo, error="m").save(png, kind="png", scale=3, border=4)
            pagina.insert_image(fitz.Rect(40, 200 + 260 * n, 290, 450 + 260 * n),
                                stream=png.getvalue())
        return d.tobytes()


CNS = "999999"
COLUNAS = ["CNS", "Qtde. Atos", "Qtde. Cancelados", "EMOLUMENTO (A)",
           "RECOLHIMENTO DE PROTESTO DIFERIDO (B)", "FATURAMENTO (A+B)", "FERJ", "FADEP",
           "FERC", "FEMP", "FERRFIS", "TOTAL"]


def planilha(especialidade="Registro Civil e de Pessoas Naturais", linha=True, cns=CNS,
             cartorio=None, ato="", bruto="1000.00", ferj="120.00", total="1120.00"):
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    folha = Element("worksheet", xmlns=ns)
    dados = SubElement(folha, "sheetData")
    linhas = [["RELATÓRIO DE FATURAMENTO DAS SERVENTIAS"],
              ["Período: 01/10/2026 até 31/10/2026"],
              ["Cartório", cartorio or f"{CNS} - Serventia Exemplo"],
              ["Especialidade(s)", especialidade], ["Ato(s)", ato], COLUNAS]
    if linha:
        linhas.append([cns, "10", "1", bruto, "0", bruto, ferj, "40.00", "30.00", "40.00",
                       "10.00", total])
    for i, valores in enumerate(linhas, 1):
        row = SubElement(dados, "row", r=str(i))
        for j, v in enumerate(valores):
            c = SubElement(row, "c", r=f"{chr(65 + j)}{i}", t="inlineStr")
            SubElement(SubElement(c, "is"), "t").text = v
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", tostring(folha))
    return buf.getvalue()


# ------------------------------------------------------------------- leitura


@pytest.mark.parametrize("fundo,valor", [("FIC_SREI", 20000), ("FIC_RCPN", 13500),
                                         ("FIC_RTDPJ", 600)])
def test_cada_boleto_se_reconhece_pelo_operador(fundo, valor):
    b = FIC.ler_texto(texto(fundo, valor=valor))
    assert (b["fundo"], b["competencia"], b["valor_centavos"], b["vencimento"]) == \
        (fundo, "2026-10", valor, "2026-11-30")
    assert b["beneficiario_documento"] == FIC.FUNDOS[fundo]["cedente_documento"]


def test_recusa_o_boleto_ambiguo_ou_de_outro_cedente():
    bom = texto("FIC_RCPN")
    outra = linha_digitavel(13500, VENC, livre="0000000000000000000000999")
    for ruim in (bom.replace("00.000.011/0001-71", "00.000.015/0001-50"),   # outro cedente
                 bom + "\n" + texto("FIC_SREI"),                            # dois fundos
                 bom.replace("Competência 10/2026", "Competência 10/2026 Competência 09/2026"),
                 bom + "\n" + outra,                                        # duas linhas
                 bom.replace(linha_digitavel(13500, VENC)[:12],
                             "00190.00008 "),                               # DV alterado
                 bom.replace("30/11/2026", "01/12/2026"),                   # vencimento não escrito
                 texto("FIC_RCPN", linha=linha_digitavel(13501, VENC))):    # valor não escrito
        with pytest.raises(FIC.FicError):
            FIC.ler_texto(ruim)


def test_o_rtdpj_exige_o_intermediador_e_o_beneficiario_final():
    t = texto("FIC_RTDPJ", valor=600)
    with pytest.raises(FIC.FicError):
        FIC.ler_texto(t.replace("00.000.013/0001-60", ""))
    with pytest.raises(FIC.FicError):
        FIC.ler_texto(t.replace("00.000.012/0001-16", ""))


def test_digitos_de_numeros_vizinhos_nao_formam_o_cnpj_do_operador():
    bom = texto("FIC_RCPN")
    ruim = bom.replace("00.000.011/0001-71", "000000110001 71")
    with pytest.raises(FIC.FicError):
        FIC.ler_texto(ruim)


def test_valor_que_e_so_o_fim_de_outro_nao_conta():
    with pytest.raises(FIC.FicError):
        FIC.ler_texto(texto("FIC_RCPN").replace("R$ 135,00", "R$ 1.135,00"))


def test_pdf_que_nao_e_pdf_e_recusado():
    with pytest.raises(FIC.FicError):
        FIC.ler_pdf(b"nao sou pdf")


# --------------------------------------------------- o faturamento do Portal


def test_a_especialidade_se_le_e_o_mes_inteiro_recusa_a_planilha_filtrada():
    r = FP.ler_especialidade(planilha(), cns=CNS)
    assert (r["especialidade"], r["bruto"], r["liquido"], r["total"]) == ("RCPN", 100000, 88000, 112000)
    for nome, sigla in (("Registro de Imóveis", "RI"),
                        ("Registro de Título de Documento de Pessoa Jurídica", "RTD/PJ")):
        assert FP.ler_especialidade(planilha(nome), cns=CNS)["especialidade"] == sigla
    for filtrada in (planilha(), planilha("", ato="14.1")):
        with pytest.raises(DP.DespesaError):
            FP.ler(filtrada, cns=CNS)
    assert FP.ler(planilha(""), cns=CNS)["bruto"] == 100000


@pytest.mark.parametrize("kw", [
    {"especialidade": ""}, {"especialidade": "Tabelionato de Notas"},
    {"especialidade": "Registro de Imóveis Protestos e Letras"}, {"ato": "14.1"},
    {"cartorio": "999998 - Outra"}, {"cns": "999998"}, {"total": "1119.99"},
    {"linha": False, "cartorio": "999998 - Outra"}])
def test_planilha_de_outra_coisa_e_recusada(kw):
    with pytest.raises(DP.DespesaError):
        FP.ler_especialidade(planilha(**kw), cns=CNS)


def test_mes_sem_linha_e_zero_so_nesta_serventia():
    r = FP.ler_especialidade(planilha(linha=False), cns=CNS)
    assert (r["bruto"], r["liquido"], r["total"], r["atos"]) == (0, 0, 0, 0)


# ------------------------------------------------------------------ apuração


def _ref(bruto, ferj, total=None, atos=3):
    return {"bruto": bruto, "ferj": ferj, "liquido": bruto - ferj,
            "total": bruto if total is None else total, "atos": atos}


def _apurar(refs, informado=None, locais=(), **kw):
    with patch.object(FP, "cns_da_casa", return_value=CNS), \
            patch.object(FP, "referencia_especialidade", side_effect=lambda con, comp, e, cns: refs.get(e)), \
            patch.object(FIC, "informado", return_value=informado or {}), \
            patch.object(LD, "receitas_do_mes", return_value=list(locais)):
        return FIC.apurar(None, "2026-10", **kw)["fundos"]


def test_a_regua_arredonda_ao_centavo_meio_para_cima():
    assert FIC._pct(1000033, 150) == 15000 and FIC._pct(1000034, 150) == 15001
    assert FIC._pct(-5, 150) == 0 and FIC._pct(0, 80) == 0


def test_a_conta_de_cada_formulario():
    ap = _apurar({"RI": _ref(1000000, 120000, 1120000), "RCPN": _ref(100000, 12000),
                  "RTD/PJ": _ref(50000, 6000)}, {"ressarcimento": {"centavos": 20000}})
    ri, rc, rt = (ap[c] for c in ("FIC_SREI", "FIC_RCPN", "FIC_RTDPJ"))
    assert ri["campos"] == {"Valor total": 1120000, "Valor oficial": 880000}
    assert ri["cota"] == 7040                       # 0,8% do oficial, e não do total
    assert rc["base"] == 88000 + 20000 and rc["cota"] == 1620
    assert rt["campos"] == {"Arrecadação bruta de RTD e RCPJ": 50000, "Repasses de RTD e RCPJ": 6000}
    assert rt["cota"] == 528 and rt["tarifa_boleto"] == 180
    assert not (ri["pendencias"] or rc["pendencias"] or rt["pendencias"])


def test_sem_o_faturamento_nao_ha_cota_e_o_livro_diario_nao_o_substitui():
    ap = _apurar({}, locais=[{"especialidade": "RI", "receita": 999999}])
    assert all(x["cota"] is None and x["base"] is None and not x["tem_base"] for x in ap.values())
    assert all("Importe o faturamento" in x["pendencias"][0] for x in ap.values())
    assert ap["FIC_SREI"]["receita_no_sistema"] == 999999


def test_o_livro_que_difere_do_portal_aparece_na_memoria():
    ap = _apurar({"RI": _ref(1000000, 120000)}, locais=[{"especialidade": "RI", "receita": 900000}])
    assert any("diferença de R$ 1.000,00" in m for m in ap["FIC_SREI"]["memoria"])


def test_ressarcimento_nao_informado_deixa_a_cota_em_aberto_e_zero_e_resposta():
    refs = {"RCPN": _ref(100000, 12000)}
    assert _apurar(refs)["FIC_RCPN"]["cota"] is None
    assert _apurar(refs, {"ressarcimento": {"centavos": 0}})["FIC_RCPN"]["cota"] == 1320


def test_a_marca_de_zero_cai_quando_entra_base():
    marcado = {"zerados": {"FIC_RTDPJ": {"por": "x", "em": "y"}}}
    assert _apurar({"RTD/PJ": _ref(0, 0)}, marcado)["FIC_RTDPJ"]["zerado"]
    assert not _apurar({"RTD/PJ": _ref(50000, 6000)}, marcado)["FIC_RTDPJ"]["zerado"]
    assert not _apurar({}, marcado)["FIC_RTDPJ"]["zerado"]


# --------------------------------------------------------------- Pix e mão


def test_o_pix_do_operador_se_usa_e_o_de_outro_nome_ou_valor_nao():
    b = FIC.ler_texto(texto("FIC_RCPN"))
    assert FIC.ler_pix(pdf(qrs=[pix()]), b, hoje=VENC) == (pix(), "")
    assert FIC.ler_pix(pdf(), b, hoje=VENC)[0] is None
    codigo, motivo = FIC.ler_pix(pdf(qrs=[pix(nome="OUTRA PESSOA")]), b, hoje=VENC)
    assert codigo is None and "nome" in motivo
    for qrs in ([pix(valor=13501)], [pix(), pix(nome="OPERADOR_NACIONAL_DO_REGI")]):
        with pytest.raises(FIC.FicError):
            FIC.ler_pix(pdf(qrs=qrs), b, hoje=VENC)


def test_a_competencia_escrita_a_mao():
    assert FIC._fala_da_competencia("FIC ONR, referência setembro/2026", "2026-09")
    assert FIC._fala_da_competencia("Cota 09/2026", "2026-09")
    assert not FIC._fala_da_competencia("Cota 10/2026, dia 30/09/2026", "2026-08")
    assert not FIC._fala_da_competencia("Cota 10/2026, dia 30/09/2026", "2026-09")
    assert FIC._fala_da_competencia("MARÇO / 2026", "2026-03")
    apelidos = {c: f["apelidos"] for c, f in FIC.FUNDOS.items()}
    for frase, dono in (("FIC ONR, referência", "FIC_SREI"), ("FIC ONRCPN, referência", "FIC_RCPN"),
                        ("Cota do FIC-RCPN (ON-RCPN)", "FIC_RCPN"), ("FIC ONRTDPJ", "FIC_RTDPJ"),
                        ("Cota do FIC/SREI (ONR)", "FIC_SREI"), ("FIC RTDPJ", "FIC_RTDPJ")):
        assert [c for c, r in apelidos.items() if r.search(frase)] == [dono], frase


# ------------------------------------------------------------- o aviso


class _Db:
    @contextmanager
    def connect(self):
        yield None


def _rodar(hoje, linhas=(), parametros=None, anterior=None):
    ctx = SimpleNamespace(db=_Db(), agora=datetime.combine(hoje, datetime.min.time()),
                          processo={"parametros": parametros or {}, "pode_agir": False})
    with patch.object(FIC, "situacao", return_value=list(linhas)) as sit, \
            patch.object(FIC, "existente", side_effect=anterior or (lambda *a: None)):
        return DA.fic(ctx), sit


def _linha(codigo, despesa=None, cota=1234, zerado=False):
    f = FIC.FUNDOS[codigo]
    return {"codigo": codigo, "sigla": f["sigla"], "operador": f["operador"], "portal": f["portal"],
            "cota": cota, "zerado": zerado, "pendencias": [], "campos": {"Base": 1000, "Nada": None},
            "memoria": ["conta"], "fonte": f["fonte"], "despesa": despesa}


def test_fora_da_antecedencia_o_aviso_so_diz_o_prazo():
    r, sit = _rodar(date(2026, 11, 3))
    assert r["situacao"] == "OK" and "30/11/2026" in r["relato"]
    sit.assert_not_called()


def test_dentro_da_antecedencia_diz_o_que_falta_em_cada_fundo():
    r, sit = _rodar(date(2026, 11, 24), [_linha("FIC_SREI"), _linha("FIC_RCPN", cota=None),
                                         _linha("FIC_RTDPJ", cota=0)])
    assert sit.call_args.args[1] == "2026-10"
    assert r["situacao"] == "AVISO" and r["acoes"] == []
    assert [a["tipo"] for a in r["achados"]] == ["FIC_A_EMITIR", "FIC_SEM_BASE", "FIC_DECLARAR_ZERO"]
    assert r["achados"][0]["campos"] == {"Base": "10,00", "Nada": None}


@pytest.mark.parametrize("situacao,esperado", [
    (DP.AGUARDANDO, "AVISO"), (DP.AUTORIZADA, "AVISO"), (DP.FALHOU, "AVISO"),
    (DP.PAGA, "OK"), (DP.CONCILIADA, "OK"), (DP.PAGA_FORA, "OK")])
def test_cadastrada_nao_e_paga(situacao, esperado):
    r, _ = _rodar(date(2026, 11, 30), [_linha("FIC_SREI", despesa={"id": 9, "situacao": situacao}),
                                       _linha("FIC_RTDPJ", cota=0, zerado=True)])
    assert r["situacao"] == esperado


def test_a_cota_do_mes_anterior_nao_paga_continua_aparecendo_depois_do_prazo():
    def anterior(con, codigo, comp):
        return {"id": 5, "situacao": DP.AGUARDANDO} if (codigo, comp) == ("FIC_SREI", "2026-10") else None
    r, _ = _rodar(date(2026, 12, 1), anterior=anterior)
    assert r["situacao"] == "AVISO" and r["achados"][0]["tipo"] == "FIC_VENCIDA"


def test_cadastro_duplicado_vira_aviso_e_nao_erro_do_processo():
    def dois(*a):
        raise FIC.FicError("Há mais de um cadastro")
    r, _ = _rodar(date(2026, 11, 24), anterior=dois)
    assert r["situacao"] == "AVISO" and "mais de um cadastro" in r["relato"]


def test_o_processo_esta_no_catalogo():
    item = next(i for i in DA.CATALOGO if i["codigo"] == "DESPESAS_FIC")
    assert item["funcao"] == "despesas_automacao.fic"
    assert set(item["parametros"]) == {"fundos", "antecedencia_dias"}


def test_as_categorias_do_fic_sao_despesa_e_nao_autorizam_sozinhas():
    for f in FIC.FUNDOS.values():
        assert DP.CATEGORIAS[f["categoria"]][1] == DP.DESPESA
        assert f["categoria"] not in DP.FUNDOS_AUTORIZACAO_AUTOMATICA


# --------------------------------------------- a tela e o cadastro (PostgreSQL)

BASE = "/administrativo/despesas/fic"


@pytest.fixture()
def casa(cg_casa_logada):
    with cg_casa_logada["db"].transaction() as con:
        FP.banco(con).escrever("INSERT INTO settings(key, value) VALUES ('ri_cns', %s) "
                               "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (CNS,))
        DP.gravar_configuracao(con, {**DP.configuracao(con), "despesas_regra_guias_ligada": "1"})
    return cg_casa_logada


def _post(c, acao="boleto", arquivo=None, **extras):
    from tests.test_despesas_fluidez import _token
    dados = {"csrf_token": _token(c, BASE), "acao": acao, "mes": "2026-10", **extras}
    if arquivo is not None:
        campo, nome = ("documento", "b.pdf") if acao == "boleto" else ("relatorio", "f.xlsx")
        dados[campo] = (io.BytesIO(arquivo), nome)
    return c.post(BASE, data=dados, headers={"Accept": "application/json"})


def _apurado(casa, fundo):
    with casa["db"].connect() as con:
        return FIC.apurar(con, "2026-10")["fundos"][fundo]


def test_do_faturamento_ao_cadastro_pelo_pix(casa):
    c, db = casa["c"], casa["db"]
    assert _post(c, "faturamento", planilha(bruto="10000.00", ferj="1200.00", total="10120.00")).status_code == 302
    assert _apurado(casa, "FIC_RCPN")["cota"] is None
    assert _post(c, "ressarcimento", ressarcimento="").status_code == 400
    assert _post(c, "ressarcimento", ressarcimento="200,00").status_code == 302
    assert _apurado(casa, "FIC_RCPN")["cota"] == 13500
    boleto = pdf(qrs=[pix()])
    lido = _post(c, arquivo=boleto, conferir="1").get_json()
    assert lido["tem_pix"] and lido["diferenca_centavos"] == 0 and lido["existente"] is None
    assert "pix" not in lido and "linha" not in lido
    a, b = _post(c, arquivo=boleto).get_json(), _post(c, arquivo=boleto).get_json()
    assert a["novo"] and not b["novo"] and a["id"] == b["id"]
    with db.connect() as con:
        d = DP.despesa(con, a["id"])
        assert d["situacao"] == DP.AGUARDANDO and not d["autorizada_pela_regra"]
        assert (d["categoria"], d["forma"], d["codigo"]) == ("FIC_RCPN", DP.PIX_COPIA_E_COLA, pix())
        assert d["valor_esperado"] == 13500 and not d["divergencia"]
        assert len(DP.anexos(con, a["id"])) == 1
        assert FP.banco(con).valor("SELECT count(*) FROM audit_logs WHERE action IN "
                                   "('FIC_INFORMADO', 'FATURAMENTO_ESPECIALIDADE_IMPORTADO')") == 2
        assert FP.referencia(con, "2026-10", cns=CNS) is None   # não virou o total do mês
    assert _post(c, arquivo=pdf(valor=14000)).status_code == 400
    assert c.get(BASE + "?mes=2026-10").status_code == 200


def test_sem_pix_do_operador_paga_se_o_boleto(casa):
    r = _post(casa["c"], arquivo=pdf(qrs=[pix(nome="OUTRA PESSOA")])).get_json()
    with casa["db"].connect() as con:
        d = DP.despesa(con, r["id"])
        assert d["forma"] == DP.BOLETO and d["situacao"] == DP.AGUARDANDO
        assert d["valor_esperado"] is None and not d["divergencia"]   # sem base, sem divergência falsa
    assert "nome" in r["motivo_pix"]


def test_a_cota_cadastrada_a_mao_nao_se_repete(casa):
    with casa["db"].transaction() as con:
        mao = DP.cadastrar(con, agora=datetime(2026, 11, 30), por="mario", origem="MANUAL",
                           chave_origem=None, beneficiario_nome="Operador Exemplo",
                           beneficiario_documento="00000011000171", valor_centavos=13500,
                           vencimento="2026-11-30", forma=DP.PIX_COPIA_E_COLA, codigo=pix(),
                           descricao="Cota do FIC-RCPN (ON-RCPN), competência 10/2026",
                           categoria="OUTRAS", documento_especie="Boleto")
    r = _post(casa["c"], arquivo=pdf()).get_json()      # outro meio, mesma cota
    assert not r["novo"] and r["id"] == mao
    assert _post(casa["c"], arquivo=pdf(valor=14000)).status_code == 400


def test_zero_so_se_marca_com_o_faturamento_sem_base(casa):
    c = casa["c"]
    assert _post(c, "zerado", fundo="FIC_RTDPJ").status_code == 400
    nome = "Registro de Título de Documento de Pessoa Jurídica"
    assert _post(c, "faturamento", planilha(nome, linha=False)).status_code == 302
    assert _post(c, "zerado", fundo="FIC_RTDPJ").status_code == 302
    assert _apurado(casa, "FIC_RTDPJ")["zerado"]
    _post(c, "faturamento", planilha("Registro de Imóveis"))
    assert _post(c, "zerado", fundo="FIC_SREI").status_code == 400
    assert _post(c, "zerado", fundo="OUTRO").status_code == 400


def test_mes_ilegivel_e_acao_desconhecida_sao_recusados(casa):
    assert casa["c"].get(BASE + "?mes=abc").status_code == 302
    assert _post(casa["c"], "outra").status_code == 400


def test_csrf_continua_obrigatorio(casa):
    assert casa["c"].post(BASE, data={"documento": (io.BytesIO(b"%PDF"), "b.pdf")}).status_code == 400


def test_o_processo_nasce_desligado_e_sem_poder_de_agir(casa):
    import automacao as AU
    with casa["db"].transaction() as con:
        AU.semear(con)
        p = AU.por_codigo(con, "DESPESAS_FIC")
    assert p["alvo"] == "despesas_automacao:fic"
    assert not p["ativo"] and not p["pode_agir"]
