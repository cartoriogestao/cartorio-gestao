"""A FICHA DO REGISTRO DO LIVRO 3, em papel.

O último item da fila: o Livro 2 imprime a própria ficha (`ri_ficha_odt`) e o
Livro 3 **só emitia certidão**. São papéis diferentes e a diferença importa: a
certidão vai para fora e afirma; **a ficha é o livro**, e serve para ler, levar
à estante e conferir.

**O MODELO VAI AO CATÁLOGO DA CASA** (`RI_LIVRO3_FICHA`), como o da certidão do
Livro 3 — é o relato #28, «preciso ter controle geral sobre os modelos». Sem
linha gravada, o papel sai do padrão daqui; ajustado, sai como o oficial
escreveu, e «voltar ao padrão» é apagar a linha.

**O FORMATO É `CHAVES`, e não Jinja** — a mesma decisão da certidão do Livro 3
e dos termos do civil: o texto se monta de frases inteiras que já vêm prontas,
e quem escreve um papel de cartório não deveria precisar de `{% if %}` para
dizer que um registro não tem averbação.

**ELE NÃO AFIRMA NADA QUE A FICHA NÃO DIGA.** Não há fecho de certidão, não há
«confere com o original» e não há assinatura de oficial — é a ficha impressa, e
um papel que se pareça com certidão sem ser uma é o pior tipo de papel que esta
casa pode pôr no mundo.

**MAS CADA ATO DIZ QUEM O PRATICOU — LH13, 21/10/2026.** O oficial respondeu
«15 a»: o Livro 3 como o Livro 2. O CN-MA art. 458 manda todo registro e
averbação ser «datado e subscrito», e a ficha do Livro 2 fecha cada ato com
«Cidade/UF, data. Dou fé. A Escrevente Autorizada (NOME).». Aqui é o mesmo
fecho, pela mesma regra e o mesmo modelo (`ri_web.fecho_de_quem_praticou`,
`RI_FECHO_DO_ATO`), com o nome e a função gravados no ato na lavratura
(`ra_atos.lavrado_*`). Não é fecho de certidão: é o que o livro diz do ato. O
ato lavrado antes disso sai sem ele — não se deduz quem foi.
"""
from __future__ import annotations

from typing import Any

# `MODELO_FICHA_LIVRO3_PADRAO` — o texto de fábrica do papel RI_LIVRO3_FICHA — saiu daqui no LF06A
# (19/10/2026): mora em `modelos_padrao/ri/RI_LIVRO3_FICHA.txt`, com os mesmos bytes, e
# chega pela base dos padrões (`modelos_da_casa.padrao_de`). O nome antigo
# continua respondendo — ver `__getattr__` no fim deste módulo.


def _texto(valor: Any) -> str:
    return "" if valor is None else str(valor).strip()


def _reais(centavos: Any) -> str:
    try:
        return f"R$ {int(centavos) / 100:,.2f}".replace(",", "X") \
            .replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"



def _natureza_no_papel(valor: Any) -> str:
    """A natureza como o papel a escreve — LT03, 20/10/2026.

    A tela do Livro 3 grava a CHAVE do catálogo (`ra_registro.NATUREZAS`), e o
    papel saía com «PACTO_ANTENUPCIAL» e «CEDULA_CREDITO_RURAL». Chave
    conhecida vira o nome dela, em maiúsculas como o papel sempre escreveu
    («HIPOTECA» continua «HIPOTECA»); o que não é chave (o acervo, que veio
    com o nome por extenso) sai como está.
    """
    texto = _texto(valor)
    import ra_registro as RA
    return RA.NATUREZAS[texto].upper() if texto in RA.NATUREZAS else texto


def _data_no_papel(valor: Any) -> str:
    """Data ISO (`2026-10-01`, `2026-10-20T20:37:36`) vira `01/10/2026` — LT03.

    A tela grava ISO e o papel a imprimia crua; a que já vem na forma do
    papel (o acervo) sai como está.
    """
    texto = _texto(valor)
    import re
    achado = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[T ][\d:.]+)?$", texto)
    return f"{achado.group(3)}/{achado.group(2)}/{achado.group(1)}" if achado else texto


def _momento_no_papel(valor: Any) -> str:
    """`2026-12-15T17:00:24` (o `db.now()` da rota) vira `15/12/2026 às
    17:00` — RI029: o rodapé saía com a hora crua. O que não é ISO sai como
    veio."""
    import re
    texto = _texto(valor)
    achado = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", texto)
    if achado:
        a, m, d, h, mi = achado.groups()
        return f"{d}/{m}/{a} às {h}:{mi}"
    return _data_no_papel(texto)


def _textos_selo(numeros, con=None) -> dict:
    """Etiqueta inteira de sd_selos (so le). Sem texto, fica o numero.

    O carimbo precisa do texto do aparelho para emolumentos. O QR sai do
    numero de qualquer forma (`png_do_qr_do_selo`). Nao reseala e nao grava.

    COM `con`, LÊ O BANCO DE QUEM CHAMA — LT03, 20/10/2026. Sem ele, abre o
    arquivo da pasta padrão da instalação (`CARTORIO_GESTAO_DATA` ou
    `C:\\ProgramData\\CartorioGestao`), que é o caminho de antes: fora dessa
    pasta (outra pasta de dados, o ensaio, os testes) a etiqueta não era
    achada e o carimbo do termo saía sem os emolumentos.
    """
    wanted = []
    visto = set()
    for n in numeros:
        n = _texto(n)
        if n and n not in visto:
            visto.add(n)
            wanted.append(n)
    fora = {n: n for n in wanted}
    if not wanted:
        return fora
    if con is not None:
        from bd_nativo import banco
        bd = banco(con)
        for n in wanted:
            row = bd.um(
                "SELECT texto FROM sd_selos WHERE numero=%s "
                "ORDER BY obtido_em DESC, id DESC LIMIT 1",
                (n,))
            if row and str(row["texto"] or "").strip():
                fora[n] = str(row["texto"]).strip()
        return fora
    try:
        import os
        import banco_pg
        from bd_nativo import banco
        pasta = os.environ.get("CARTORIO_GESTAO_DATA") or r"C:\ProgramData\CartorioGestao"
        caminho = os.path.join(pasta, "cartorio_gestao.sqlite3")
        # `mode=ro`, como antes: no PostgreSQL o servidor recusa a escrita, e
        # no SQLite um arquivo que não existe não nasce vazio.
        uri = "file:" + caminho.replace("\\", "/") + "?mode=ro"
        con = banco_pg.conectar(uri, uri=True)
        try:
            bd = banco(con)
            for n in wanted:
                row = bd.um(
                    "SELECT texto FROM sd_selos WHERE numero=%s "
                    "ORDER BY obtido_em DESC, id DESC LIMIT 1",
                    (n,))
                if row and str(row["texto"] or "").strip():
                    fora[n] = str(row["texto"]).strip()
        finally:
            con.close()
    except Exception:                                          # noqa: BLE001
        return fora
    return fora


def _carimbos_odf_do_ato(a, textos: dict, imagens: dict) -> str:
    """Carimbos do ato (registro/averbacao + arquivamento), com QR.

    Mesmo desenho da ficha do Livro 2 (`carimbo_compacto_odf`): numero,
    emolumentos e QR. A cabeca em texto do ato permanece; isto entra logo
    abaixo, como carimbo, e nao no lugar dela.
    """
    from ri_odt import carimbo_compacto_odf

    pedacos = []
    ato_id = _texto(a.get("id")) or "ato"
    tipo = _texto(a.get("tipo")).upper()
    et_num = _texto(a.get("selo"))
    if et_num:
        rot = ("SELO DE REGISTRO" if tipo == "R"
               else "SELO DE AVERBACAO" if tipo == "AV"
               else "SELO DO ATO")
        pedacos.append(carimbo_compacto_odf(
            textos.get(et_num) or et_num, rotulo=rot, imagens=imagens,
            prefixo_qr=f"qr-l3-{ato_id}"))
    arq_num = _texto(a.get("selo_arquivamento"))
    if arq_num:
        folhas = _texto(a.get("folhas_arquivamento"))
        rot_arq = "SELO DE ARQUIVAMENTO" + (f" ({folhas} fl.)" if folhas else "")
        pedacos.append(carimbo_compacto_odf(
            textos.get(arq_num) or arq_num, rotulo=rot_arq, imagens=imagens,
            prefixo_qr=f"qr-l3-arq-{ato_id}"))
    return "".join(pedacos)


def _carimbos_html_do_ato(a, textos: dict) -> str:
    """Os mesmos carimbos de `_carimbos_odf_do_ato`, em HTML — para a prévia
    da tela de modelos (RI029). Só desenha."""
    from ri_odt import carimbo_compacto_html

    pedacos = []
    tipo = _texto(a.get("tipo")).upper()
    et_num = _texto(a.get("selo"))
    if et_num:
        rot = ("SELO DE REGISTRO" if tipo == "R"
               else "SELO DE AVERBACAO" if tipo == "AV"
               else "SELO DO ATO")
        pedacos.append(carimbo_compacto_html(textos.get(et_num) or et_num,
                                             rotulo=rot))
    arq_num = _texto(a.get("selo_arquivamento"))
    if arq_num:
        folhas = _texto(a.get("folhas_arquivamento"))
        rot_arq = "SELO DE ARQUIVAMENTO" + (f" ({folhas} fl.)" if folhas else "")
        pedacos.append(carimbo_compacto_html(textos.get(arq_num) or arq_num,
                                             rotulo=rot_arq))
    return "".join(pedacos)


def _numero_com_milhar(valor: Any) -> str:
    """`12345` vira `12.345`, como a ficha do Livro 2 escreve o protocolo
    (`ri_web._protocolo_cab`). O que não é só dígito sai como está."""
    texto = _texto(valor)
    if texto.isdigit():
        return f"{int(texto):,}".replace(",", ".")
    return texto


def _documento_no_papel(parte: dict) -> str:
    """«CPF nº 000.000.000-00» / «CNPJ nº 00.000.000/0000-00» — RI029.

    O cadastro grava só os dígitos, e a ficha os imprimia crus. Pontua pelo
    tamanho (`cpf_cnpj.formatar_documento`); documento de outro feitio (RG,
    passaporte) sai como foi gravado, com o tipo que a parte declara.
    """
    import cpf_cnpj

    numero = _texto(parte.get("documento_numero"))
    if not numero:
        return ""
    digitos = cpf_cnpj.so_digitos(numero)
    tipo = _texto(parte.get("documento_tipo")).upper()
    if len(digitos) == 11 and tipo in ("", "CPF"):
        return f"CPF nº {cpf_cnpj.formatar_cpf(digitos)}"
    if len(digitos) == 14 and tipo in ("", "CNPJ"):
        return f"CNPJ nº {cpf_cnpj.formatar_cnpj(digitos)}"
    return f"{tipo} nº {numero}" if tipo else numero


def _partes_em_html(partes: list) -> str:
    """As partes numa linha só, como a ficha do Livro 2 qualifica o
    proprietário: o nome, o papel e o documento pontuado. Só monta."""
    from html import escape

    pedacos = []
    for p in partes:
        nome = _texto(p.get("nome"))
        if not nome:
            continue
        papel = _texto(p.get("papel")) or "parte"
        doc = _documento_no_papel(p)
        pedacos.append(f"{escape(nome)} ({escape(papel)})"
                       + (f", {escape(doc)}" if doc else ""))
    if not pedacos:
        return "(nenhuma parte informada)"
    return "; ".join(pedacos) + "."


def _data_da_prenotacao(con, registro: dict, ato: dict) -> str:
    """A data da prenotação do registro, por extenso e em caixa alta, para a
    cabeça do R — «PROTOCOLO Nº 12.345, DE 10 DE NOVEMBRO DE 2026», como a
    ficha do Livro 2 (`ri_web._data_prenot_cab`). Só lê.

    A mesma régua do Livro 2: o protocolo de mesmo número no ano anterior ao
    ato. Sem banco, sem número ou sem achado, não há data — e a cabeça sai
    só com o número, sem inventar.
    """
    if con is None:
        return ""
    digitos = "".join(c for c in _texto(registro.get("prenotacao")) if c.isdigit())
    data_ato = _texto(ato.get("data_ato"))[:10]
    if not digitos or len(data_ato) != 10:
        return ""
    try:
        from datetime import date, timedelta

        from bd_nativo import banco
        from ri_web import MESES
        dia = date.fromisoformat(data_ato)
        linha = banco(con).um(
            """SELECT data_prenotacao FROM ri_protocolos
                WHERE REPLACE(CAST(numero AS TEXT), '.', '') = %s
                  AND date(data_prenotacao) <= %s
                  AND date(data_prenotacao) >= %s
                ORDER BY data_prenotacao DESC, id DESC LIMIT 1""",
            (digitos.lstrip("0") or "0", dia.isoformat(),
             (dia - timedelta(days=365)).isoformat()))
        if not linha:
            return ""
        pre = date.fromisoformat(str(linha["data_prenotacao"])[:10])
        return f"{pre.day:02d} DE {MESES[pre.month - 1].upper()} DE {pre.year}"
    except Exception:                                          # noqa: BLE001
        return ""


def fecho_do_ato(ato: dict, *, cidade: str, uf: str,
                 lido: dict | None = None) -> str:
    """O fecho do ato na ficha: «Cidade/UF, data. Dou fé. A Escrevente
    Autorizada (NOME).» Só monta.

    A REGRA É A DO LIVRO 2 (`ri_web.fecho_de_quem_praticou`), e não uma cópia:
    sem a data ou sem o nome gravado não há fecho, e o teor que já diz «dou
    fé» não o repete. O nome, a função e o artigo são os CONGELADOS no ato na
    lavratura (`lavrado_*`, LH13) — o ato antigo, sem eles, sai sem fecho.
    A data é a do ato, só o dia: o Livro 3 grava a hora junto (`db.now()`).
    `lido`: as duas frases lidas uma vez pela ficha (ajuste da casa → padrão).
    """
    from ri_web import fecho_de_quem_praticou
    return fecho_de_quem_praticou(
        cidade, uf, _texto(ato.get("data_ato"))[:10] or None, ato.get("teor"),
        _texto(ato.get("lavrado_nome")) or None,
        _texto(ato.get("lavrado_titulo")) or None,
        _texto(ato.get("lavrado_tratamento")) or None, lido=lido)


def contexto(*, registro: dict, atos: list, partes: list, serventia: dict,
             impresso_em: str, con=None) -> dict:
    """Os claros do modelo, já em texto. **Só monta — não grava.** Com `con`,
    lê dele a etiqueta do selo e as frases do fecho (o ajuste da casa).

    **CLARO SEM DADO SAI COMO TRAÇO, e não em branco**: o branco no papel se lê
    como «o registro não diz», e o traço se lê como «não há». A diferença
    aparece quando alguém confere a ficha contra o livro de papel.

    **CADA ATO FECHA COM QUEM O PRATICOU** (LH13, `fecho_do_ato`), depois do
    corpo — como na ficha do Livro 2, em que o fecho vem ao fim do teor.
    """
    cidade = (_texto(serventia.get("ri_cidade"))
              or _texto(serventia.get("cidade")) or "—")
    uf = (_texto(serventia.get("ri_uf"))
          or _texto(serventia.get("uf")) or "—")
    lido = None
    if con is not None:
        import ri_frases
        lido = ri_frases.ler(con, "RI_FECHO_DO_ATO", "RI_FECHO_DO_ATO_SEM_TITULO")
    linhas_partes = [
        f"  {_texto(p.get('nome'))} — {_texto(p.get('papel')) or 'parte'}"
        + (f" ({_texto(p.get('documento_numero'))})"
           if _texto(p.get("documento_numero")) else "")
        for p in partes]
    teor_registro = _texto(registro.get("teor"))
    linhas_atos = []
    atos_ficha: list[dict] = []
    imagens_selo: dict = {}
    carimbos_odf: dict = {}
    carimbos_html: dict = {}
    textos_selo = _textos_selo(
        [a.get("selo") for a in atos]
        + [a.get("selo_arquivamento") for a in atos], con=con)
    for a in atos:
        cabeca = (f"  {_texto(a.get('tipo'))}-{_texto(a.get('numero'))}"
                  f" – {_data_no_papel(a.get('data_ato')) or 'sem data'}"
                  f" – {'selo ' + _texto(a.get('selo')) if _texto(a.get('selo')) else 'SEM SELO'}")
        if _texto(a.get("selo_arquivamento")):
            cabeca += (f" – arquivamento 16.39: "
                       f"{_texto(a.get('selo_arquivamento'))} "
                       f"({_texto(a.get('folhas_arquivamento'))} folha(s))")
        corpo = _texto(a.get("teor")) or _texto(a.get("motivo_cancelamento"))
        # O ato R (registro primario) nao repete o corpo sob ATOS: o bloco
        # TEOR: ja traz ra_registros.teor. Mesma ideia da certidao L3
        # (_bloco_atos_certidao_livro3 pula tipo R). Se o registro ainda nao
        # tiver teor, o corpo do ato R permanece (unica fonte).
        if _texto(a.get("tipo")).upper() == "R" and teor_registro:
            corpo = ""
        frag = _carimbos_odf_do_ato(a, textos_selo, imagens_selo)
        extra = ""
        chave = ""
        if frag:
            chave = f"@@CARIMBO_L3_{_texto(a.get('id')) or len(carimbos_odf)}@@"
            carimbos_odf[chave] = frag
            carimbos_html[chave] = _carimbos_html_do_ato(a, textos_selo)
            extra = "\n" + chave
        fecho = fecho_do_ato(a, cidade=cidade, uf=uf, lido=lido)
        linhas_atos.append(cabeca + extra + ("\n  " + corpo if corpo else "")
                           + ("\n  " + fecho if fecho else ""))
        # O MESMO ATO, EM PEÇAS — RI029 (15/12/2026). A ficha impressa o
        # desenha como a do Livro 2 (`corpo_em_html`): cabeça em negrito,
        # corpo, fecho e carimbo. O texto de cada peça é o mesmo do claro
        # `{atos}`; muda só a forma.
        atos_ficha.append({
            "tipo": _texto(a.get("tipo")).upper(),
            "numero": _texto(a.get("numero")),
            "data": _data_no_papel(a.get("data_ato")),
            "natureza": _natureza_no_papel(a.get("natureza")),
            "corpo": (_texto(a.get("teor"))
                      or _texto(a.get("motivo_cancelamento"))),
            "fecho": fecho,
            "selado": bool(_texto(a.get("selo"))),
            "carimbo": chave,
            "protocolo_data": (_data_da_prenotacao(con, registro, a)
                               if _texto(a.get("tipo")).upper() == "R" else ""),
        })

    folha_bruta = _texto(registro.get("folha"))
    return {
        "cidade": cidade,
        "uf": uf,
        "livro": _texto(registro.get("livro")) or "3",
        "numero": _texto(registro.get("numero")),
        "folha": (f", FLS. {folha_bruta}" if folha_bruta else ""),
        "folha_sozinha": folha_bruta or "—",
        "situacao": _texto(registro.get("situacao")) or "—",
        "natureza": _natureza_no_papel(registro.get("natureza")) or "—",
        "titulo_tipo": _texto(registro.get("titulo_tipo")) or "—",
        "titulo_numero": _texto(registro.get("titulo_numero")) or "—",
        "data_titulo": _data_no_papel(registro.get("data_titulo")) or "—",
        "valor": (_reais(registro.get("valor_centavos"))
                  if registro.get("valor_centavos") else "—"),
        "parcelas": _texto(registro.get("parcelas")) or "—",
        "vencimento_inicial": _data_no_papel(registro.get("vencimento_inicial")) or "—",
        "vencimento": _data_no_papel(registro.get("vencimento_final")) or "—",
        "juros": _texto(registro.get("juros")) or "—",
        "prenotacao": _texto(registro.get("prenotacao")) or "—",
        "cnm": _texto(registro.get("cnm")) or "—",
        "partes": "\n".join(linhas_partes) or "  (nenhuma parte informada)",
        "teor": teor_registro or "  (sem teor)",
        "garantia": _texto(registro.get("garantia")) or "  —",
        "condicoes": _texto(registro.get("condicoes")) or "  —",
        "atos": "\n\n".join(linhas_atos) or "  (nenhum ato lavrado)",
        "impresso_em": _momento_no_papel(impresso_em),
        "_carimbos_odf": carimbos_odf,
        "_carimbos_html": carimbos_html,
        "_imagens_selo": imagens_selo,
        "_atos_ficha": atos_ficha,
        "_partes_html": _partes_em_html(partes),
        "_teor_registro": teor_registro,
        "_prenotacao_no_papel": _numero_com_milhar(registro.get("prenotacao")),
        "_natureza_registro": _natureza_no_papel(registro.get("natureza")),
    }


# --------------------------------------------- a ficha desenhada como a do Livro 2
#
# RI029, 15/12/2026 — o oficial: «arrumar o modelo do livro 3 para ficar
# formatado e bonitinho, condizente com o livro 2. Fizemos um registro agora e
# o teor saiu totalmente desformatado e feio.» O registro daquele dia saiu com
# os rótulos em texto cru, o CPF sem pontos, o número repetido debaixo do
# cabeçalho, uma linha de tracinhos até a metade da folha e o teor solto num
# bloco «TEOR:» longe do R-1 que ele é.
#
# O MODELO CONTINUA `CHAVES` — quem ajusta o papel não precisa de marcação. A
# forma sai do MOTOR: o texto do modelo é preenchido em HTML e passa pelo mesmo
# conversor da ficha da matrícula (`ri_odt.html_para_odf`), com as mesmas
# regras do papel do Livro 2:
#   - rótulo do modelo em caixa alta seguido de dois-pontos («NATUREZA:») sai
#     em negrito; o dado que o preenche, não;
#   - cada ato abre com a risca dupla de largura total e a cabeça em negrito
#     («R-01/905 – CÉDULA DE CRÉDITO BANCÁRIO. PROTOCOLO Nº 12.345, DE …»),
#     e embaixo vêm o corpo, o fecho de quem o praticou e os carimbos;
#   - o `{teor}` do registro É o corpo do R: o claro desenha o R inteiro, e o
#     `{atos}` traz os demais (sem o modelo pedir `{teor}`, o R vai no `{atos}`);
#   - linha em branco do modelo não vira parágrafo vazio; a de tracinhos vira a
#     risca de largura total.
# O texto de cada peça é o mesmo de antes — muda a forma, não o que se diz.

import re as _re

_ROTULO_DO_MODELO = _re.compile(
    r"(?<![0-9A-Za-zÀ-ÿ])([A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ0-9ºª ]*[A-ZÀ-ÖØ-Þºª]:)")
# «REGISTRO Nº {numero}»: o rótulo que acaba no «Nº» e é seguido do claro.
_ROTULO_DE_NUMERO = _re.compile(
    r"(?<![0-9A-Za-zÀ-ÿ])([A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ ]*[A-ZÀ-ÖØ-Þ] Nº)(?=\s*$)")


def _paragrafos_html(texto: str) -> str:
    """Texto (ou HTML guardado no acervo) em parágrafos justificados."""
    from html import escape

    from modelos_motor_html import html_para_texto_impressao

    limpo = html_para_texto_impressao(texto)
    return "".join(f"<p>{escape(linha.strip())}</p>"
                   for linha in limpo.splitlines() if linha.strip())


def _cabeca_do_ato_html(ato: dict, claros: dict) -> str:
    """«R-01/905 – NATUREZA. PROTOCOLO Nº 12.345, DE …» — a `ato-cab` do
    Livro 2 (`ri_odt.rotulo_ato`). Só monta."""
    from html import escape

    tipo = ato.get("tipo") or ""
    numero_reg = _texto(claros.get("numero"))
    try:
        rotulo = f"{tipo}-{int(ato.get('numero')):02d}/{numero_reg}"
    except (TypeError, ValueError):
        rotulo = f"{tipo}-{_texto(ato.get('numero'))}/{numero_reg}"
    natureza = (ato.get("natureza")
                or (claros.get("_natureza_registro") if tipo == "R" else "")
                or ("AVERBAÇÃO" if tipo == "AV" else ""))
    natureza = natureza if natureza not in ("—",) else ""
    negrito = escape(rotulo) + (f" – {escape(natureza.upper())}" if natureza else "")
    prenotacao = _texto(claros.get("_prenotacao_no_papel"))
    resto = ""
    if tipo == "R" and prenotacao and prenotacao != "—":
        negrito += f". PROTOCOLO Nº {escape(prenotacao)}"
        if ato.get("protocolo_data"):
            resto = f", DE {escape(ato['protocolo_data'])}."
        else:
            negrito += "."
    else:
        negrito += "."
    # A data do ato vai na cabeça só quando nada mais a diz: sem o fecho de
    # quem praticou e com um corpo que não se fecha a si mesmo («dou fé»).
    if (not ato.get("fecho") and ato.get("data")
            and "dou fé" not in (ato.get("corpo_no_papel") or "").lower()):
        resto += f" Em {escape(ato['data'])}."
    if not ato.get("selado"):
        resto += " <b>(SEM SELO)</b>"
    return f'<p class="ato-cab"><b>{negrito}</b>{resto}</p>'


def _bloco_do_ato_html(ato: dict, corpo: str, claros: dict,
                       carimbos: str) -> str:
    from html import escape

    from ri_odt import SEPARADOR_DE_ATO_HTML

    pecas = [SEPARADOR_DE_ATO_HTML,
             _cabeca_do_ato_html({**ato, "corpo_no_papel": corpo}, claros)]
    if corpo:
        pecas.append(_paragrafos_html(corpo))
    if ato.get("fecho"):
        pecas.append(f"<p>{escape(ato['fecho'])}</p>")
    chave = ato.get("carimbo")
    if chave:
        if carimbos == "html":
            pecas.append((claros.get("_carimbos_html") or {}).get(chave, ""))
        else:
            # a marca sozinha no parágrafo: `html_para_odf` a troca pela
            # tabela do carimbo (tabela dentro de <text:p> o ODF não admite)
            pecas.append(f"<p>{chave}</p>")
    return "".join(pecas)


def _bloco_do_teor_sem_ato(teor: str, claros: dict) -> str:
    """O teor do registro que não tem R lançado (o acervo traz só o teor e as
    averbações): a risca e a cabeça com o número de ordem e a natureza — sem
    inventar um «R-01» que o livro não escreveu."""
    from html import escape

    from ri_odt import SEPARADOR_DE_ATO_HTML

    if not teor:
        return ""
    numero = escape(_texto(claros.get("numero")))
    natureza = _texto(claros.get("_natureza_registro"))
    cabeca = f"REGISTRO Nº {numero}" + (
        f" – {escape(natureza.upper())}" if natureza and natureza != "—" else "")
    return (SEPARADOR_DE_ATO_HTML + f'<p class="ato-cab"><b>{cabeca}.</b></p>'
            + _paragrafos_html(teor))


def _blocos_dos_atos(claros: dict, *, teor_no_proprio_claro: bool,
                     carimbos: str) -> dict:
    """O `{teor}` e o `{atos}` da ficha desenhada. Só monta.

    O teor do registro é o corpo do R (o primeiro). Com o claro `{teor}` no
    modelo, é ele quem desenha esse R; sem ele, o R vai no `{atos}`, no lugar
    dele — o teor nunca some do papel nem sai duas vezes.
    """
    atos = list(claros.get("_atos_ficha") or [])
    teor = _texto(claros.get("_teor_registro"))
    principal = next((a for a in atos if a.get("tipo") == "R"), None)

    def corpo_de(a):
        if a is principal:
            return teor or a.get("corpo") or ""
        return a.get("corpo") or ""

    if principal is not None:
        bloco_teor = _bloco_do_ato_html(principal, corpo_de(principal),
                                        claros, carimbos)
    else:
        bloco_teor = _bloco_do_teor_sem_ato(teor, claros)
    demais = [a for a in atos if a is not principal]
    blocos_atos = "".join(_bloco_do_ato_html(a, corpo_de(a), claros, carimbos)
                          for a in demais)
    if not teor_no_proprio_claro:
        blocos_atos = bloco_teor + blocos_atos
    elif not bloco_teor:
        bloco_teor = "<p>(sem teor)</p>"
    if not atos:
        blocos_atos += "<p>(nenhum ato lavrado)</p>"
    return {"teor": bloco_teor, "atos": blocos_atos}


def corpo_em_html(modelo: str, claros: dict, *, carimbos: str = "marca") -> str:
    """O modelo `RI_LIVRO3_FICHA` preenchido em HTML, na forma do Livro 2.
    Só monta.

    Os claros são os mesmos de `contexto` e o erro também: claro que o modelo
    pede e a casa não tem sobe como `KeyError`, como no `str.format`.
    `carimbos="marca"` deixa a marca `@@CARIMBO_L3_…@@` para o ODF;
    `carimbos="html"` desenha o carimbo em HTML (a prévia da tela).
    """
    from html import escape
    from string import Formatter

    formatador = Formatter()
    pedacos = list(formatador.parse(modelo or ""))
    campos = {nome for _, nome, _, _ in pedacos if nome}
    blocos = _blocos_dos_atos(claros, teor_no_proprio_claro="teor" in campos,
                              carimbos=carimbos)
    saida: list[str] = []
    linha: list[str] = []
    valor_fechou_com_ponto = False

    def fecha():
        texto = "".join(linha).strip()
        linha.clear()
        if texto:
            saida.append(f"<p>{texto}</p>")

    for literal, nome, especie, conversao in pedacos:
        for i, trecho in enumerate((literal or "").split("\n")):
            if i:
                fecha()
            if i == 0 and valor_fechou_com_ponto and trecho.startswith("."):
                # «1,2% a.m.» seguido do «.» do modelo não vira «a.m..»
                trecho = trecho[1:]
            if i == 0:
                valor_fechou_com_ponto = False
            if trecho:
                trecho = _ROTULO_DO_MODELO.sub(r"<b>\1</b>", escape(trecho))
                if nome is not None and i == len((literal or "").split("\n")) - 1:
                    trecho = _ROTULO_DE_NUMERO.sub(r"<b>\1</b>", trecho)
                linha.append(trecho)
        if nome is None:
            continue
        if nome in ("teor", "atos"):
            fecha()
            saida.append(blocos[nome])
            valor_fechou_com_ponto = False
            continue
        if nome == "partes" and claros.get("_partes_html"):
            linha.append(claros["_partes_html"])
            valor_fechou_com_ponto = claros["_partes_html"].endswith(".")
            continue
        if nome == "prenotacao" and claros.get("_prenotacao_no_papel"):
            valor = claros["_prenotacao_no_papel"]
        else:
            valor, _ = formatador.get_field(nome, (), claros)
            valor = formatador.convert_field(valor, conversao)
        texto = formatador.format_field(valor, especie or "").strip()
        for i, trecho in enumerate(texto.split("\n")):
            if i:
                fecha()
            if trecho.strip():
                linha.append(escape(trecho.strip()))
        valor_fechou_com_ponto = texto.endswith(".")
    fecha()
    return "\n".join(saida)


def cabecalho_ficha_livro3_odf(sv: dict | None, claros: dict,
                             usuario: str = "") -> tuple[str, dict]:
    """Cabeçalho da ficha impressa — **o desenho da ficha do Livro 2**
    (`RI_CABECALHO`): a grade com a serventia, o número do registro e o CNM,
    a ficha (ou a folha), o livro e quem imprimiu.

    RI029 (15/12/2026): o brasão e a linha da serventia por cima da grade
    saíram — a ficha da matrícula não os tem, e a do Livro 3 repetia a
    serventia duas vezes no alto de cada folha. Os títulos do oficial e da
    substituta vêm das mesmas configurações da matrícula
    (`ri_titulo_registrador`, `ri_titulo_substituta`).

    Registro sem folha (o nato-digital) conta a FICHA pela página, frente e
    verso (1, 1v, 2…), como a matrícula; folha numérica do acervo segue a
    face do livro (HOTFIX-FOLHAS-FV).
    """
    from xml.sax.saxutils import escape

    from ri_odt import html_para_odf

    s = sv or {}
    cidade = escape(str(claros.get("cidade") or s.get("ri_cidade") or "")).upper()
    uf = escape(str(claros.get("uf") or s.get("ri_uf") or "")).upper()
    registrador = escape(str(
        s.get("serventia_titular") or s.get("registrador") or "")).upper()
    substituta = escape(str(
        s.get("ri_substituta") or s.get("substituta") or "")).upper()
    titulo_reg = escape(str(s.get("ri_titulo_registrador")
                            or "Tabelião Registrador"))
    titulo_sub = escape(str(s.get("ri_titulo_substituta")
                            or "Tabeliã Registradora Substituta"))
    numero = escape(str(claros.get("numero") or ""))
    livro = escape(str(claros.get("livro") or "3"))
    folha = escape(str(claros.get("folha_sozinha") or ""))
    cnm = escape(str(claros.get("cnm") or ""))
    user = escape(usuario or "—")
    cnm_linha = (f"<br>CNM Nº {cnm}"
                 if cnm and cnm not in ("—", "") else "")
    # HOTFIX-FOLHAS-FV: folha numerica segue a face em cada pagina
    # (12, 12v, 13…) — a pagina-mestre de `gerar_odt` troca a marca.
    if folha.isdigit():
        folha_cel = "<b>FLS. #FOLHA_PAGINA#</b>"
    elif folha and folha != "—":
        folha_cel = f"<b>FLS. {folha}</b>"
    else:
        folha_cel = "<b>FICHA Nº #FICHA#</b>"
    substituta_bloco = (
        f"<br><b>{substituta}</b><br>{titulo_sub}" if substituta else "")
    html = f"""<table border="1" cols="6.5cm,5.8cm,3.7cm">
<tr>
  <td rowspan="2"><b>REGISTRO DE IMÓVEIS</b><br>
    <b>SERVENTIA EXTRAJUDICIAL DO</b><br>
    <b>OFÍCIO ÚNICO DE {cidade}/{uf}</b><br>
    <b>{registrador}</b><br>
    {titulo_reg}{substituta_bloco}</td>
  <td class="matricula-destaque"><b>REGISTRO Nº {numero}</b>{cnm_linha}</td>
  <td>{folha_cel}</td>
</tr>
<tr>
  <td><b>LIVRO Nº {livro} - REGISTRO AUXILIAR</b></td>
  <td>USUÁRIO<br>{user}</td>
</tr>
</table>"""
    return html_para_odf(html, compacto=True), {}


def montar_odt(*, texto_corpo: str = "", sv: dict | None, claros: dict,
               usuario: str = "", titulo: str = "",
               modelo: str | None = None) -> bytes:
    """Monta o `.odt` da ficha: cabeçalho da casa + corpo.

    Com `modelo` (o texto `RI_LIVRO3_FICHA`), o corpo sai desenhado como a
    ficha do Livro 2 (`corpo_em_html` → `html_para_odf`) — RI029. Sem ele,
    `texto_corpo` (já preenchido) vai linha a linha, como antes.
    """
    from ri_odt import gerar_odt, html_para_odf, texto_para_odf

    cab_odf, imagens = cabecalho_ficha_livro3_odf(sv, claros, usuario)
    imagens = dict(imagens or {})
    carimbos = (claros or {}).get("_carimbos_odf") or {}
    if modelo is not None:
        corpo_odf = html_para_odf(corpo_em_html(modelo, claros),
                                  fragmentos=carimbos)
        for chave in carimbos:
            if chave in corpo_odf:
                raise RuntimeError(f"carimbo sem paragrafo: {chave}")
    else:
        corpo_odf = texto_para_odf(texto_corpo)
        # Marcador sozinho no paragrafo vira a tabela do carimbo (nao pode
        # ficar DENTRO de text:p — tabela aninhada o LibreOffice descarta).
        for chave, frag in carimbos.items():
            alvo = f'<text:p text:style-name="P-just">{chave}</text:p>'
            if alvo not in corpo_odf:
                raise RuntimeError(f"carimbo sem paragrafo: {chave}")
            corpo_odf = corpo_odf.replace(alvo, frag)
    for nome, val in ((claros or {}).get("_imagens_selo") or {}).items():
        imagens[nome] = val
    _folha = str((claros or {}).get("folha_sozinha") or "").strip()
    return gerar_odt(corpo_odf, titulo=titulo, cabecalho_odf=cab_odf,
                     imagens=imagens or None,
                     # HOTFIX-FOLHAS-FV: rotulo da face por pagina.
                     folha_livro_inicio=int(_folha) if _folha.isdigit() else None)


def __getattr__(nome: str):
    """Os nomes antigos do texto de fábrica, lidos da base dos padrões.

    O TEXTO SAIU DESTE MÓDULO NO LF06A (19/10/2026) e mora em `modelos_padrao/`.
    Quem ainda importa o nome antigo recebe o padrão da base — o MESMO que o
    papel imprime, e não uma cópia que ficou para trás. Nome que não é de papel
    continua sendo `AttributeError`.
    """
    if nome.startswith("__"):
        raise AttributeError(nome)
    import modelos_da_casa as _MODELOS
    return _MODELOS.constante_antiga(__name__, nome)
