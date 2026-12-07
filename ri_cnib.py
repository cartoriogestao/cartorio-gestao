"""A indisponibilidade da CNIB: avisar, PREPARAR a averbacao, e esperar o okay.

DE ONDE VEIO
    O oficial relatou, em 27/08/2026, que faltava a CNIB averbar sozinha a
    indisponibilidade. Perguntei em 28/08 se ela devia averbar automatico, e
    ele respondeu com uma terceira coisa, que e melhor que as duas que eu
    tinha oferecido:

        «avisar e preparar a averbacao, ficando pendente okay do cartorio»

    O trabalho fica pronto; a decisao continua sendo de quem assina.

POR QUE NAO SE AVERBA SOZINHO — e o numero decide
    Medido em 28/08/2026, entre as 50.054 pessoas das ordens do CNIB e as
    partes das 1.701 matriculas desta casa:

        por CPF/CNPJ ....... 0 pessoas batem
        por nome ........... 6 pessoas, em 10 matriculas

    E os seis sao «ANTONIO ALVES DOS SANTOS», «ANTONIO PEREIRA DA SILVA»,
    «ULISSES ALVES DOS SANTOS», «MAURO LUIZ DA SILVA» e dois «JOAO PEREIRA
    DA SILVA» — e as ordens vem do TJSC, do TJPR, do TRF6 e de vara do Rio
    Grande do Sul. Homonimo nao e a excecao: e a regra.

    Averbar indisponibilidade na matricula do homonimo tira de um inocente o
    direito de dispor do imovel dele — e nao se desfaz sozinho: para sair,
    precisa de ordem de cancelamento pela mesma via. E a mesma razao pela qual
    a lista de atencao para fraudes avisa e nao trava.

    > **E EU MEDI ESSE NUMERO ERRADO ANTES.** Na primeira contagem, feita a mao
    > comparando `nome.strip().upper()` dos dois lados, deram QUATRO. Sao seis:
    > a comparacao certa e a normalizada, sem acento e sem espaco sobrando, que
    > e a que o sistema faz. Contar de um jeito e o programa comparar de outro
    > da um numero que parece medicao e nao e.

O QUE ESTAVA DESLIGADO, E CALADO
    Enquanto se construia isto apareceram DOIS defeitos em `consultar_cnib`,
    que e a funcao que a ficha da matricula usa para avisar. Cada um sozinho ja
    bastava para o aviso por nome nunca sair; ver o comentario dela, em
    `ri_schema.py`. Com os dois de pe o alerta desta casa nunca apareceu para
    ninguem, porque por documento o numero de achados e zero.

O QUE ESTE MODULO NAO FAZ
    Nao lavra ato. Ele prepara o TEOR e devolve; quem lavra e a tela de ato do
    Registro de Imoveis, que ja existe, ja tem a corrente de hash, o selo, os
    emolumentos e o delegatario. Um atalho de um clique pularia os quatro.

DECISAO SE GRAVA, E POR ISSO A LISTA DIMINUI
    «Aviso sem saida e aviso que fica para sempre»: na terceira vez que a
    mesma linha aparece, ninguem le mais. Quem decidir que nao e a mesma
    pessoa escreve o porque, e aquela linha nao volta.
"""
from __future__ import annotations

import re

import ri_modelos_atos as MOD
import ri_frases
import ri_numeros_do_teor as NUMT
from bd_nativo import banco
from ri_odt import rotulo_ato
from ri_schema import consultar_cnib, matricula_de_acervo

CODIGO_DO_MODELO = "AV-INDISPONIBILIDADE"

# O marcador Jinja do modelo — `{{ rotulo }}`, `{{ protocolo_frase }}`.
_MARCA_JINJA = re.compile(r"\{\{\s*(\w+)\s*\}\}")

# As duas saidas possiveis. Nao ha uma terceira chamada «depois»: pendencia
# que se pode adiar num clique e pendencia que se adia para sempre.
AVERBADA = "AVERBADA"
NAO_E_A_PESSOA = "NAO_E_A_PESSOA"
ORDEM_BAIXADA = "ORDEM_BAIXADA"


class CnibError(ValueError):
    """Erro de regra, com mensagem pronta para o balcao."""


def _dia(iso) -> str:
    """`2023-03-19` -> `19/03/2023`.

    A DATA NAO SAI EM FORMA ISO NUM TEXTO DE AVERBACAO. O banco guarda em ISO
    porque assim ela ordena; o livro le em portugues. Data que nao se sabe ler
    fica como esta — inventar formato para o que nao e data seria esconder o
    problema dentro do ato.
    """
    from datetime import date as _date
    cru = str(iso or "").strip()
    try:
        d = _date.fromisoformat(cru[:10])
    except ValueError:
        return cru
    # A data se monta a mao, e nao com o formatador da biblioteca. O varredor
    # de portabilidade (`tests/test_portabilidade.py`) procura o NOME da funcao
    # no texto do arquivo, e nao sabe distinguir a do Python da do SQL — modulo
    # novo entra com teto zero, e um falso positivo aqui obrigaria a subir o
    # teto por um uso que nao e acoplamento nenhum. Tres campos formatados sao
    # mais baratos que uma excecao mal explicada.
    return f"{d.day:02d}/{d.month:02d}/{d.year:04d}"


def _documento(cru) -> str:
    """`00012345678` -> `000.123.456-78`; `00000012000116` -> CNPJ pontuado.

    O NUMERO NAO MUDA — muda so a pontuacao, que e como ele se le no livro. E
    o que nao tiver onze nem quatorze digitos sai como esta: pontuar o que nao
    se reconhece daria a um numero errado a aparencia de um CPF.
    """
    d = "".join(c for c in str(cru or "") if c.isdigit())
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    return str(cru or "").strip()


def parte_fixa(con=None, matricula_id: int | None = None, *,
               numero: int | None = None) -> dict:
    """O que o modelo deixa em Jinja: `{{ rotulo }}` e `{{ protocolo_frase }}`.

    O DEFEITO QUE ISTO FECHA — 06/10/2026, achado pela conferência diária do
    gestor (regra MODELO_NAO_PREENCHIDO). `teor_preparado` passava o modelo
    só por `ri_modelos_atos.preencher`, que troca os `[COLCHETES]` e deixa o
    Jinja de propósito — quem resolve o Jinja nas telas é `render_modelo`, em
    `ri_web`, com o contexto da matrícula. Aqui ninguém o resolvia: as 11
    minutas de 04 e 06/10 nasceram com `{{ rotulo }}` e `{{ protocolo_frase }}`
    crus, e a rota de lavrar grava o teor como vem — o marcador iria ao livro
    e à corrente de hash.

    A RÉGUA É A DA ROTA DE LAVRAR, e não uma parecida:
      - o NÚMERO, em ficha estruturada, é `ri_numeros_do_teor.piso_do_proximo`
        — o mesmo que `ri_lavrar_ato` usa; em ficha de ACERVO o número vem do
        livro físico (a rota o exige à mão), e por isso aqui ele NÃO se
        calcula: fica `[NUMERO DO ATO]` visível, como todo campo que o
        sistema não sabe. `numero` explícito (o pretendido, ou o que o oficial
        informou do livro) ganha dos dois;
      - o RÓTULO sai de `ri_odt.rotulo_ato`, a forma da ficha (AV-06/1840);
      - a FRASE DO PROTOCOLO é a da prenotação ABERTA mais recente da
        matrícula, a mesma consulta de `ri_web._contexto_modelo`; sem ela,
        `[INFORMAR O PROTOCOLO].`, o mesmo texto que a tela usa.

    SÓ LÊ. Não consome número, não toma prenotação.
    """
    m = None
    if con is not None and matricula_id is not None:
        m = banco(con).um(
            "SELECT id, numero, tipo_ficha FROM ri_matriculas WHERE id=%s",
            (int(matricula_id),))
    n = int(numero) if numero else None
    if n is None and m is not None and not (
            m["tipo_ficha"] == "ACERVO" or matricula_de_acervo(m["numero"])):
        n = NUMT.piso_do_proximo(con, int(m["id"]))["proximo"]
    if m is None:
        rotulo = "[ROTULO DO ATO]"
    elif n:
        rotulo = rotulo_ato("AV", n, m["numero"])
    else:
        rotulo = f"AV-[NUMERO DO ATO]/{m['numero']}"

    protocolo = None
    if m is not None:
        protocolo = banco(con).um(
            """SELECT numero, data_prenotacao FROM ri_protocolos
                WHERE matricula_id=%s AND situacao='ABERTO'
                ORDER BY numero DESC LIMIT 1""", (int(m["id"]),))
    # O TEXTO SAIU DAQUI — LF06B: a frase do protocolo é o papel
    # RI_MINUTA_PROTOCOLO (tela de Modelos) — o MESMO das minutas da ficha
    # (`ri_web._contexto_modelo`), como este comentário sempre pediu; vai
    # ao livro com a averbação e lá
    # fica. O `[INFORMAR O PROTOCOLO].`, o rótulo e o «órgão — vara» ficam:
    # são marcador de campo que falta e junção de dado, não frase.
    frase = (ri_frases.frase("RI_MINUTA_PROTOCOLO", con,
                             numero=protocolo["numero"],
                             data=_dia(protocolo["data_prenotacao"]))
             if protocolo else "[INFORMAR O PROTOCOLO].")
    return {"rotulo": rotulo, "protocolo_frase": frase, "numero": n,
            "protocolo": (protocolo["numero"] if protocolo else None)}


def teor_preparado(ordem: dict, con=None, matricula_id: int | None = None, *,
                   numero: int | None = None) -> str:
    """O texto da averbacao, com o que a ordem da CNIB traz ja no lugar.

    O QUE NAO SE SOUBER CONTINUA APARECENDO COMO `[CAMPO]`, e isso e de
    proposito — e o que `ri_modelos_atos.preencher` faz com todo modelo desta
    casa. Campo vazio tem de saltar aos olhos de quem confere, e nao sumir do
    texto: uma averbacao que diz «nos autos n. » sem numero e pior que uma que
    diz «nos autos n. [PROCESSO]», porque a primeira parece pronta.

    E O JINJA DO MODELO SAI RESOLVIDO, nunca cru — ver `parte_fixa`. A troca é
    feita no MODELO, antes de os dados da ordem entrarem: o que vem da CNIB é
    texto de fora e não passa por motor de modelo nenhum. Marcador que esta
    função não conhece recusa, em vez de seguir para a minuta.
    """
    modelo = MOD.por_codigo(CODIGO_DO_MODELO)
    if not modelo:
        raise CnibError(
            f"O modelo {CODIGO_DO_MODELO} não está no cadastro de modelos do "
            f"Registro de Imóveis. Sem ele não dá para preparar a averbação.")
    fixo = parte_fixa(con, matricula_id, numero=numero)

    def troca(achado):
        chave = achado.group(1)
        if chave not in ("rotulo", "protocolo_frase"):
            raise CnibError(
                f"O modelo {CODIGO_DO_MODELO} passou a usar «{{{{ {chave} }}}}», "
                f"que a preparação da CNIB não sabe preencher. A averbação não "
                f"foi preparada — corrija o modelo ou esta função.")
        return fixo[chave]

    corpo = _MARCA_JINJA.sub(troca, modelo["corpo"])
    if "{{" in corpo or "{%" in corpo:
        raise CnibError(
            f"O modelo {CODIGO_DO_MODELO} tem marcação de modelo que a "
            f"preparação da CNIB não sabe preencher. A averbação não foi "
            f"preparada.")
    return MOD.preencher(dict(modelo, corpo=corpo), {
        "protocolo_cnib": (ordem.get("protocolo_cnib") or "").strip(),
        "data": _dia(ordem.get("data_pedido")),
        "orgao_juizo": " — ".join(
            x for x in ((ordem.get("instituicao") or "").strip(),
                        (ordem.get("forum_vara") or "").strip()) if x),
        "processo": (ordem.get("processo") or "").strip(),
        "nome_do_atingido": (ordem.get("nome") or "").strip(),
        "cpf_cnpj": _documento(ordem.get("documento")),
    })


def chave_da_minuta(matricula_id: int, ordem: dict) -> str:
    return f"CNIB:{int(matricula_id)}:{ordem.get('protocolo_cnib') or ''}:{ordem.get('documento') or ''}"


def filtrar_pendentes(con, matricula_id: int, ordens: list[dict]) -> list[dict]:
    """Ocorrencias ainda sem decisao ou minuta efetivamente lavrada."""
    bd = banco(con)
    decisoes = {(r['protocolo_cnib'], r['pessoa_documento'] or '', r['pessoa_nome'] or '')
                for r in bd.ler('SELECT * FROM ri_cnib_decisoes WHERE matricula_id=%s ORDER BY id',
                                (int(matricula_id),))}
    lavradas = {r['origem_chave'] for r in bd.ler(
        """SELECT m.origem_chave FROM ri_minutas m JOIN ri_atos a ON a.id=m.ato_id
           WHERE m.matricula_id=%s AND m.situacao='LAVRADA' ORDER BY m.id""",
        (int(matricula_id),))}
    return [o for o in ordens
            if (o.get('protocolo_cnib'), o.get('documento') or '', o.get('nome') or '') not in decisoes
            and chave_da_minuta(matricula_id, o) not in lavradas]


def resolver_ocorrencia(con, *, matricula_id: int, protocolo: str,
                        pessoa_nome: str, pessoa_documento: str,
                        decisao: str, motivo: str, quem: str, agora: str) -> int:
    """Resolve somente a ocorrencia desta ficha, com dados conferidos no banco."""
    if decisao not in (NAO_E_A_PESSOA, ORDEM_BAIXADA):
        raise CnibError("Escolha se nao e a mesma pessoa ou se a ordem foi baixada.")
    if len((motivo or '').strip()) < 10:
        raise CnibError("Descreva a conferencia e sua evidencia com pelo menos 10 caracteres.")
    bd = banco(con)
    if not bd.um('SELECT 1 FROM ri_matriculas WHERE id=%s',
                 (int(matricula_id),)):
        raise CnibError("Matricula nao encontrada.")
    identidade = (str(protocolo or '').strip(), str(pessoa_nome or '').strip(),
                  str(pessoa_documento or '').strip())
    partes = bd.ler('SELECT nome,documento_numero FROM ri_partes WHERE matricula_id=%s ORDER BY id',
                    (int(matricula_id),))
    ordens = consultar_cnib(con, [p['documento_numero'] for p in partes],
                           [p['nome'] for p in partes])
    ordem = next((o for o in ordens if
                  (str(o.get('protocolo_cnib') or '').strip(),
                   str(o.get('nome') or '').strip(),
                   str(o.get('documento') or '').strip()) == identidade), None)
    if ordem is None:
        raise CnibError("Esta ocorrencia nao esta mais ativa para as partes desta matricula. Atualize a ficha.")
    existente = bd.um(
        """SELECT id,decisao FROM ri_cnib_decisoes WHERE matricula_id=%s AND protocolo_cnib=%s
           AND COALESCE(pessoa_nome,'')=%s AND COALESCE(pessoa_documento,'')=%s
           ORDER BY id LIMIT 1""",
        (int(matricula_id), *identidade))
    if existente:
        if existente['decisao'] != decisao:
            raise CnibError('Ja existe outra decisao registrada para esta ocorrencia. Consulte o historico.')
        return int(existente['id'])
    decisao_id = decidir(con, matricula_id=matricula_id, ordem=ordem,
                        decisao=decisao, motivo=motivo, ato_id=None, quem=quem, agora=agora)
    # Uma minuta da ocorrencia resolvida continua preservada para o historico,
    # mas sai da fila de lavratura. Atos lavrados e outras minutas nao mudam.
    import ri_minuta as MIN
    chave = chave_da_minuta(matricula_id, ordem)
    for m in bd.ler("SELECT id FROM ri_minutas WHERE origem_chave=%s AND situacao='A_REVISAR' ORDER BY id",
                    (chave,)):
        MIN.descartar(con, m['id'], motivo=f"CNIB {decisao}: {motivo}", agora=agora, usuario=quem)
    for t in bd.ler("SELECT id FROM tasks WHERE source_ref=%s ORDER BY id", (chave,)):
        bd.escrever('INSERT INTO task_history(task_id,ts,action,note) VALUES (%s,%s,%s,%s)',
                    (t['id'], agora, 'NOTA', f"CNIB: {decisao}. Conferencia por {quem}: {motivo}. Consulte a decisao na matricula."))
    return decisao_id


# ---------------------------------------------------------------- DEVIDA OU AVISO
#
# ORDEM DO OFICIAL, 24/11/2026 (tarefa 486, 1.669 casos sem decisão): «só
# prepara a minuta de averbação nos casos devidos, e nos demais segue o padrão
# do sistema e cria apenas um aviso para o escrevente verificar quando abrir a
# matrícula se corresponde».
#
# DEVIDA é a ocorrência que bate PELO DOCUMENTO com quem é DONO HOJE, numa
# matrícula que não está ENCERRADA. Só ela ganha minuta, e a minuta continua
# sendo o que sempre foi: texto à espera de quem revisa, confere a ordem na
# Central e lavra. Matrícula encerrada fica de fora porque a averbação vai na
# que a sucedeu, e isso o sistema não sabe ligar sozinho.
#
# TODO O RESTO É AVISO: o quadro vermelho da ficha, que já existia. Achado por
# nome é quase sempre homônimo, e dono antigo não tem mais o imóvel. Nenhum dos
# dois vira decisão em lote: quem abre a matrícula confere se corresponde.
#
# MINUTA DESCARTADA NÃO SE REFAZ SOZINHA. Descartar foi decisão de gente
# (matrícula transferida, unificada); a tela de pendências tem o botão para
# preparar de novo, uma a uma.

ORIGEM_DA_MINUTA = "CNIB"
NATUREZA_DA_MINUTA = "Indisponibilidade de bens — CNIB"


def donos_de_hoje(con, matricula_id: int, partes: list[dict] | None = None) -> set[int]:
    """Os ids de `ri_partes` de quem é dono hoje. SÓ LÊ.

    A marca da ficha (`proprietario_ativo`) e, sem ela, a mesma regra que o
    arquivo do ONR usa (`onr_indicador_xml.donos_presumidos`): os adquirentes do
    último registro, ou os proprietários da abertura. Uma segunda regra «parecida»
    diria um dono diferente na mesma ficha.
    """
    import onr_indicador_xml as XML
    bd = banco(con)
    if partes is None or any("qualificacao" not in p or "id" not in p for p in partes):
        partes = [dict(p) for p in bd.ler(
            "SELECT * FROM ri_partes WHERE matricula_id=%s ORDER BY id", (int(matricula_id),))]
    atos = {int(a["id"]): (str(a["tipo"] or "").upper(), int(a["numero"] or 0))
            for a in bd.ler("SELECT id, tipo, numero FROM ri_atos WHERE matricula_id=%s",
                            (int(matricula_id),))}
    donos, _ = XML.donos_presumidos([dict(p) for p in partes], atos)
    return {int(p["id"]) for p in donos if p.get("id") is not None}


def _so_digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def marcar(con, matricula: dict, ordens: list[dict]) -> list[dict]:
    """Diz, em cada ocorrência, se a averbação é DEVIDA e qual minuta ela já tem. SÓ LÊ.

    Acrescenta `devida` (bool), `motivo_do_aviso` (texto curto, quando não é
    devida) e `minuta` (a mais recente com a chave desta ocorrência, ou None).
    """
    if not ordens:
        return ordens
    bd = banco(con)
    mid = int(matricula["id"])
    partes = [dict(p) for p in bd.ler(
        "SELECT * FROM ri_partes WHERE matricula_id=%s ORDER BY id", (mid,))]
    donos = donos_de_hoje(con, mid, partes)
    docs_dos_donos = {_so_digitos(p.get("documento_numero")) for p in partes
                      if int(p["id"]) in donos} - {""}
    encerrada = str(matricula.get("situacao") or "").upper() == "ENCERRADA"
    minutas = {}
    for m in bd.ler("""SELECT id, situacao, origem_chave, observacao FROM ri_minutas
                        WHERE matricula_id=%s AND origem_chave LIKE %s ORDER BY id""",
                    (mid, "CNIB:%")):
        minutas[m["origem_chave"]] = dict(m)
    for o in ordens:
        doc = _so_digitos(o.get("documento"))
        if o.get("criterio") != "documento":
            o["devida"], o["motivo_do_aviso"] = False, "coincidência apenas por nome — conferir possível homônimo"
        elif encerrada:
            o["devida"], o["motivo_do_aviso"] = False, "matrícula encerrada: a averbação, se couber, vai na que a sucedeu"
        elif o.get("raiz_cnpj"):
            o["devida"], o["motivo_do_aviso"] = False, ("ordem contra outro estabelecimento da mesma empresa "
                                                        "(raiz do CNPJ — TJMA 510, parágrafo único): confira "
                                                        "e prepare a averbação à mão")
        elif not doc or doc not in docs_dos_donos:
            o["devida"], o["motivo_do_aviso"] = False, "o documento é de parte que não é dona hoje: confira se ainda tem direito sobre o imóvel"
        else:
            o["devida"], o["motivo_do_aviso"] = True, None
        o["minuta"] = minutas.get(chave_da_minuta(mid, o))
    return ordens


def preparar_minuta(con, *, matricula_id: int, ordem: dict, agora: str,
                    usuario: str | None, refazer_descartada: bool = False) -> int | None:
    """Prepara a minuta de UMA ocorrência devida. ESCREVE. Devolve o id, ou None se já havia.

    Não lavra, não numera, não sela: o número fica para a lavratura, como nas
    minutas 20 a 35, que foram feitas à mão em outubro.
    """
    import ri_minuta as MIN
    if not ordem.get("devida"):
        raise CnibError("Esta ocorrência não é de averbação devida: ela fica como aviso na ficha.")
    atual = ordem.get("minuta")
    if atual and (atual["situacao"] != MIN.DESCARTADA or not refazer_descartada):
        return None
    teor = teor_preparado(ordem, con, matricula_id)
    return MIN.criar(
        con, matricula_id=int(matricula_id), tipo="AV", teor=teor, agora=agora,
        natureza_titulo=NATUREZA_DA_MINUTA, modelo_codigo=CODIGO_DO_MODELO,
        origem=ORIGEM_DA_MINUTA, origem_chave=chave_da_minuta(matricula_id, ordem),
        observacao=(f"Preparada pelo sistema: o CPF/CNPJ da ordem CNIB "
                    f"{(ordem.get('protocolo_cnib') or '').strip()} é o de quem é dono hoje. "
                    f"Conferir a ordem na Central, a titularidade e os campos antes da lavratura."),
        usuario=usuario)


def ocorrencia(con, *, matricula_id: int, protocolo: str, pessoa_nome: str,
               pessoa_documento: str) -> dict | None:
    """Uma ocorrência ainda pendente desta matrícula, já marcada. SÓ LÊ.

    Recalcula pela mesma busca da ficha, em vez de confiar no que veio do
    formulário: o que se prepara é a ordem que o banco tem.
    """
    bd = banco(con)
    m = bd.um("SELECT id, numero, livro, situacao FROM ri_matriculas WHERE id=%s",
              (int(matricula_id),))
    if not m:
        return None
    partes = bd.ler("SELECT nome, documento_numero FROM ri_partes WHERE matricula_id=%s ORDER BY id",
                    (int(matricula_id),))
    ordens = consultar_cnib(con, [p["documento_numero"] for p in partes],
                            [p["nome"] for p in partes])
    alvo = (str(protocolo or "").strip(), str(pessoa_nome or "").strip(),
            str(pessoa_documento or "").strip())
    for o in marcar(con, dict(m), filtrar_pendentes(con, int(matricula_id), ordens)):
        if (str(o.get("protocolo_cnib") or "").strip(), str(o.get("nome") or "").strip(),
                str(o.get("documento") or "").strip()) == alvo:
            return o
    return None


def preparar_minutas_devidas(con, *, agora: str, usuario: str | None) -> dict:
    """Prepara a minuta de toda ocorrência devida que ainda não tem nenhuma. ESCREVE.

    Devolve `{"preparadas": [ids], "ja_tinham": n, "descartadas": n}`. Minuta
    descartada não se refaz aqui (ver o comentário do bloco).
    """
    import ri_minuta as MIN
    saida = {"preparadas": [], "ja_tinham": 0, "descartadas": 0}
    for p in pendentes(con, com_teor=False):
        if not p["devida"]:
            continue
        m = p["ordem"].get("minuta")
        if m:
            saida["descartadas" if m["situacao"] == MIN.DESCARTADA else "ja_tinham"] += 1
            continue
        novo = preparar_minuta(con, matricula_id=p["matricula_id"], ordem=p["ordem"],
                               agora=agora, usuario=usuario)
        if novo:
            saida["preparadas"].append(novo)
    return saida


def pendentes(con, *, com_teor: bool = True) -> list[dict]:
    """As matriculas cujas partes batem com ordem ATIVA, e ainda sem decisao.

    A BUSCA E A MESMA DA FICHA — `consultar_cnib`, matricula por matricula.
    Uma segunda consulta «parecida», escrita aqui em SQL proprio, divergiria da
    da ficha no primeiro conserto, e as duas telas passariam a dizer coisas
    diferentes sobre a mesma pessoa. Custa uma consulta por matricula, e esta
    tela se abre uma vez por semana — nao e o laco do balcao.
    """
    bd = banco(con)
    ja = {(r["matricula_id"], r["protocolo_cnib"], (r["pessoa_documento"] or ""),
           (r["pessoa_nome"] or "")) for r in bd.ler(
        "SELECT * FROM ri_cnib_decisoes ORDER BY id")}

    achados = []
    # A MATRICULA ENCERRADA TAMBEM ENTRA, e isso e deliberado. Medido em
    # 28/08/2026: das 1.701, 1.700 estao ATIVA e 1 ENCERRADA. Encerrada quer
    # dizer que o imovel virou outra coisa — foi unificado, desmembrado —, e a
    # indisponibilidade acompanha o imovel, nao a ficha. Filtrar por situacao
    # esconderia justamente o caso em que ninguem esta olhando.
    # `fetchall` E NAO O CURSOR PREGUICOSO, e isso nao e estilo: o SQLite recusa
    # registrar funcao (`create_function`) enquanto ha comando em andamento, e
    # `consultar_cnib` registra a `nome_da_casa()` a cada chamada. Percorrendo
    # o cursor aberto, a primeira matricula ja estourava com «Error creating
    # function». Lendo as 1.701 de uma vez o laco fica livre — e 1.701 linhas
    # de tres colunas cabem na memoria sem pensar duas vezes.
    for m in bd.ler("""SELECT id, numero, livro, situacao FROM ri_matriculas
                        ORDER BY id"""):
        partes = bd.ler(
            """SELECT nome, documento_numero FROM ri_partes
                WHERE matricula_id = %s ORDER BY id""", (m["id"],))
        if not partes:
            continue
        ordens = consultar_cnib(
                con,
                [x.get("documento_numero") for x in partes],
                [x.get("nome") for x in partes])
        for ordem in marcar(con, m, filtrar_pendentes(con, m["id"], ordens)):
            chave = (m["id"], ordem.get("protocolo_cnib"),
                     ordem.get("documento") or "", ordem.get("nome") or "")
            if chave in ja:
                continue
            achados.append({
                "devida": ordem["devida"],
                "matricula_id": m["id"],
                "matricula_numero": m["numero"],
                "matricula_livro": m["livro"],
                "matricula_situacao": m["situacao"],
                "ordem": ordem,
                "criterio": ordem.get("criterio"),
                # O ALERTA POR DOCUMENTO VEM ANTES DO ALERTA POR NOME: documento
                # nao tem homonimo, nome tem. Sem essa ordem, os homonimos
                # afogam o achado que importa. Mesma regra da lista de fraudes.
                # A DEVIDA VEM ANTES DE TUDO: é a que espera minuta ou lavratura.
                "peso": 0 if ordem["devida"] else (1 if ordem.get("criterio") == "documento" else 2),
                "teor": teor_preparado(ordem, con, m["id"]) if com_teor else None,
            })
    achados.sort(key=lambda x: (x["peso"], x["matricula_numero"] or ""))
    return achados


def decidir(con, *, matricula_id: int, ordem: dict, decisao: str,
            motivo: str | None, ato_id: int | None, quem: str | None,
            agora: str) -> int:
    """Guarda o okay do cartorio sobre uma pendencia. Devolve o id da decisao.

    MOTIVO ESCRITO E OBRIGATORIO PARA DIZER «NAO E A PESSOA» — a mesma regra
    do usucapiao e da dispensa de item do rito. Dispensar e decisao de quem
    assina; ignorar nao e. E daqui a dois anos, numa correicao, a pergunta vai
    ser exatamente por que aquela ordem nao foi averbada.
    """
    if decisao not in (AVERBADA, NAO_E_A_PESSOA, ORDEM_BAIXADA):
        raise CnibError(f"«{decisao}» não é uma decisão que eu saiba registrar.")
    limpo = (motivo or "").strip()
    if decisao == NAO_E_A_PESSOA and len(limpo) < 10:
        raise CnibError(
            "Escreva por que esta ordem não atinge esta matrícula — o nome de "
            "quem confirmou, o documento conferido, o que separa as duas "
            "pessoas. Daqui a dois anos essa frase é a única coisa que vai "
            "explicar por que a indisponibilidade não foi averbada.")
    if decisao == ORDEM_BAIXADA and len(limpo) < 10:
        raise CnibError("Informe a evidencia da baixa da ordem, com pelo menos 10 caracteres.")
    novo = banco(con).escrever(
        """INSERT INTO ri_cnib_decisoes
              (matricula_id, protocolo_cnib, pessoa_nome, pessoa_documento,
               criterio, decisao, motivo, ato_id, decidido_por, decidido_em)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (int(matricula_id), (ordem.get("protocolo_cnib") or "").strip(),
         (ordem.get("nome") or "").strip(),
         (ordem.get("documento") or "").strip(),
         ordem.get("criterio"), decisao, limpo or None, ato_id, quem, agora))
    return int(novo[0]["id"])


COPIA_LOCAL = "COPIA_LOCAL"
CENTRAL = "CENTRAL"
NADA_CONSTA = "NADA_CONSTA"
POSITIVO = "POSITIVO"

# Configuracao da casa: "1" exige o protocolo da consulta na Central antes de
# lavrar alienacao/oneracao. Desligada, a consulta a copia local e gravada do
# mesmo jeito — so nao se trava o balcao.
CHAVE_EXIGIR_PROTOCOLO = "ri_cnib_exigir_protocolo_na_lavratura"


#: O ATO PELO NOME DO MODELO DA CASA, E NÃO SÓ PELO DA TABELA (decisão do oficial, 05/11/2026, «t»: «podem
#: seguir... mas não necessariamente» — o nome do modelo continua livre, e a régua não pode depender de ele
#: bater). Os modelos escrevem «Arrematação», «Adjudicação», «Partilha», «Usucapião»; a tabela de
#: naturezas (`ri_naturezas`), «Carta de Arrematação», «Carta de Adjudicação», «Formal de Partilha»,
#: «Sentenças Declaratórias de Usucapião». Pela palavra, o código da tabela. A ordem importa: a
#: extrajudicial antes da usucapião em geral.
NATUREZAS_PELA_PALAVRA: tuple[tuple[tuple[str, ...], int], ...] = (
    (("arremat",), 31),
    (("partilha",), 32),
    (("adjudic",), 33),
    (("usucap", "extrajudicial"), 35),
    (("usucap",), 34),
    (("desapropr",), 41),
)


def codigo_reconhecido(natureza_titulo) -> int | None:
    """O código de `ri_naturezas` do ato: pelo nome exato da tabela e, sem ele, pela palavra. Só calcula.

    Para as duas réguas que o oficial nomeou («t», 05/11/2026): a consulta obrigatória à CNIB
    (`exige_consulta`) e a trava da indisponibilidade averbada. O cancelamento não é o ato: «Cancelamento
    de Penhora» casa pelo nome exato, e a palavra não se usa para ele.
    """
    import ri_onus as ONUS
    codigo = ONUS.codigo_da_natureza(natureza_titulo)
    if codigo is not None:
        return codigo
    texto = _sem_acento(natureza_titulo)
    if "cancel" in texto:
        return None
    for palavras, codigo in NATUREZAS_PELA_PALAVRA:
        if all(p in texto for p in palavras):
            return codigo
    return None


def exige_consulta(natureza_titulo, tipo: str) -> bool:
    """Alienacao ou oneracao do imovel (TJMA 506): transmissao ou onus."""
    import ri_naturezas as NAT
    import ri_onus as ONUS
    codigo = codigo_reconhecido(natureza_titulo)
    if codigo is None:
        return False
    if codigo in ONUS.CODIGOS_DE_ONUS:
        return True
    return bool(NAT.POR_CODIGO[codigo][2])


# A INDISPONIBILIDADE AVERBADA NA PRÓPRIA MATRÍCULA (decisão do oficial, 03/11/2026, ensaio de atos do
# RI, defeito 3, «b1»). A lavratura só consultava a cópia local da CNIB, e a venda sobre imóvel com a AV de
# indisponibilidade de pé ia ao livro com «nada consta». O ATO VOLUNTÁRIO de disposição ou oneração se
# BARRA; o resto que pede a consulta (a arrematação e a adjudicação, a partilha, a usucapião, a
# desapropriação, as constrições) só AVISA — a indisponibilidade não impede o ato judicial.
#: Os códigos de `ri_naturezas` do ato voluntário: alienação, oneração e os direitos reais que o dono
#: constitui por vontade própria.
NATUREZAS_VOLUNTARIAS: frozenset[int] = frozenset({
    1, 2, 7, 8, 11, 12, 13, 14, 16, 17, 18, 19, 20, 26, 27, 36, 37, 38, 39, 40, 44, 53,
})


def _sem_acento(texto) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(texto or ""))
                   if unicodedata.category(c) != "Mn").lower()


def indisponibilidades_averbadas(con, matricula_id: int) -> list[dict]:
    """As averbações de indisponibilidade em vigor na matrícula: as que a régua do ônus ainda oferece (o
    cancelamento pelo botão as tira) e cuja natureza diz «indisponibilidade». Só LÊ."""
    import ri_onus as ONUS
    bd = banco(con)
    m = bd.um("SELECT numero FROM ri_matriculas WHERE id = %s", (int(matricula_id),))
    atos = [dict(a) for a in bd.ler(
        "SELECT * FROM ri_atos WHERE matricula_id = %s ORDER BY numero, id", (int(matricula_id),))]
    saida = []
    for a in atos:
        natureza = _sem_acento(a.get("natureza_titulo"))
        if "indisponib" not in natureza or "cancel" in natureza:
            continue
        if ONUS.classificar(a) is None:
            continue
        saida.append({**a, "rotulo": rotulo_ato(a["tipo"], a["numero"], (m or {}).get("numero"))})
    return saida


#: As situações em que a prenotação ainda guarda a prioridade do título (a devolvida ainda corre).
_PRENOTACAO_VIVA = ("ABERTO", "DEVOLVIDO")


def _prenotacao_do_titulo(bd, matricula_id: int, protocolo) -> dict | None:
    """A prenotação viva de que o ato sai. Só LÊ.

    `protocolo` é o número que a lavratura escreveu; vazio, o ato não diz de qual prenotação vem, e
    não há prioridade a guardar. None é o chamador que não sabe (serviço, script): vale a prenotação
    viva mais antiga da matrícula ainda sem ato, que é a que tem a prioridade (Lei 6.015, art. 186).
    """
    from seguranca_web import numero_digitado
    m = bd.um("SELECT numero FROM ri_matriculas WHERE id = %s", (int(matricula_id),)) or {}
    mnum = "".join(c for c in str(m.get("numero") or "") if c.isdigit())
    da_matricula = ("(matricula_id = %s OR REPLACE(COALESCE(matricula_numero, ''), '.', '') = %s)")
    if protocolo is None:
        return bd.um(
            f"""SELECT * FROM ri_protocolos
                 WHERE situacao IN ('ABERTO', 'DEVOLVIDO') AND ato_id IS NULL AND {da_matricula}
                 ORDER BY numero LIMIT 1""", (int(matricula_id), mnum))
    numero = numero_digitado(protocolo)
    if numero is None:
        return None
    p = bd.um("SELECT * FROM ri_protocolos WHERE numero = %s ORDER BY id DESC LIMIT 1", (int(numero),))
    return dict(p) if p and p["situacao"] in _PRENOTACAO_VIVA else None


def _chegada_da_ordem(bd, averbada: dict) -> str:
    """O dia em que a ordem de indisponibilidade chegou, o mais cedo que o banco sabe: o pedido da CNIB
    (pela minuta que preparou a AV), a prenotação da própria AV e a data da AV. Só LÊ."""
    datas = [str(averbada.get("data_ato") or "")[:10]]
    minuta = bd.um("SELECT origem_chave FROM ri_minutas WHERE ato_id = %s ORDER BY id LIMIT 1",
                   (int(averbada["id"]),)) if bd.tem_tabela("ri_minutas") else None
    chave = str((minuta or {}).get("origem_chave") or "")
    if chave.startswith("CNIB:") and chave.count(":") >= 3:
        protocolo_cnib = chave.split(":")[2]
        if protocolo_cnib:
            datas.append(str(bd.valor("SELECT MIN(data_pedido) FROM ri_cnib_ordens WHERE protocolo_cnib = %s",
                                      (protocolo_cnib,)) or "")[:10])
    from seguranca_web import numero_digitado
    numero = numero_digitado(averbada.get("protocolo"))
    if numero is not None:
        datas.append(str(bd.valor("SELECT MIN(data_prenotacao) FROM ri_protocolos WHERE numero = %s",
                                  (int(numero),)) or "")[:10])
    datas = [d for d in datas if len(d) == 10]
    return min(datas) if datas else ""


def conferir_indisponibilidade_averbada(con, matricula_id: int, natureza_titulo,
                                        protocolo=None) -> dict | None:
    """O que a lavratura faz diante da indisponibilidade averbada: `{"barra": True|False, "mensagem"}`,
    ou None quando não há indisponibilidade ou o ato não é de disposição. Só LÊ.

    TJMA 505: a ordem que chega DEPOIS da prenotação não impede o registro do título prenotado antes
    (salvo decisão judicial em contrário), e o registrador comunica o juiz. O título prenotado em dia
    anterior ao da chegada de TODAS as ordens averbadas não se barra: leva o aviso de comunicar o
    juízo. Prenotado no mesmo dia ou depois, a trava continua. `protocolo`: ver
    `_prenotacao_do_titulo`."""
    import ri_onus as ONUS
    # A ADJUDICAÇÃO COMPULSÓRIA EXTRAJUDICIAL SE BARRA (Código TJMA, art. 710; C004, 06/12/2026):
    # a indisponibilidade não impede o processo, mas o pedido se indefere se ela não for cancelada
    # até a decisão final do oficial — e o registro não se lavra. A judicial segue a régua abaixo.
    if ONUS.e_adjudicacao_compulsoria_extrajudicial(natureza_titulo):
        averbadas = indisponibilidades_averbadas(con, matricula_id)
        if not averbadas:
            return None
        return {"barra": True, "mensagem": (
            f"A matrícula tem INDISPONIBILIDADE averbada "
            f"({', '.join(a['rotulo'] for a in averbadas)}). A adjudicação compulsória "
            f"extrajudicial se processa, mas o pedido se indefere se a indisponibilidade não for "
            f"cancelada até a decisão final do oficial (Código TJMA, art. 710): o registro só se "
            f"lavra depois da averbação do cancelamento.")}
    codigo = codigo_reconhecido(natureza_titulo)
    voluntario = codigo in NATUREZAS_VOLUNTARIAS
    if not voluntario and not exige_consulta(natureza_titulo, ""):
        return None
    averbadas = indisponibilidades_averbadas(con, matricula_id)
    if not averbadas:
        return None
    quais = ", ".join(a["rotulo"] for a in averbadas)
    if voluntario:
        bd = banco(con)
        titulo = _prenotacao_do_titulo(bd, matricula_id, protocolo)
        prenotado = str((titulo or {}).get("data_prenotacao") or "")[:10]
        chegadas = [_chegada_da_ordem(bd, a) for a in averbadas]
        if len(prenotado) == 10 and all(c and prenotado < c for c in chegadas):
            return {"barra": False, "mensagem": (
                f"Atenção: a matrícula tem INDISPONIBILIDADE averbada ({quais}), mas o título foi "
                f"prenotado antes (protocolo {titulo['numero']}, de {_dia(prenotado)}) e se registra "
                f"(TJMA 505). Confira se não há decisão judicial em sentido contrário e, feito o "
                f"registro, comunique-o ao juízo da ordem.")}
        return {"barra": True, "mensagem": (
            f"A matrícula tem INDISPONIBILIDADE averbada ({quais}), e o imóvel indisponível não se aliena "
            f"nem se onera por vontade do dono (Prov. CNJ 149/2023, CNIB). O ato só se lavra depois da "
            f"averbação do cancelamento da indisponibilidade, pela ordem que a levantou.")}
    return {"barra": False, "mensagem": (
        f"Atenção: a matrícula tem INDISPONIBILIDADE averbada ({quais}). Este ato não é de disposição "
        f"voluntária e se lavra, mas confira a ordem do juízo e comunique-o, se a CNIB pedir.")}


def gravar_consulta_do_ato(con, *, ato_id: int, matricula_id: int,
                              ato_rotulo: str, base_ate,
                              protocolo_consulta: str | None,
                              quem: str | None, agora: str) -> dict:
    """Consulta a CNIB pelas partes do ato e pelos titulares ativos, e grava.

    Chamar DEPOIS de inserir as partes do ato, na mesma transacao: assim o
    transmitente (titular ativo) e o adquirente (parte do ato) entram juntos.
    Positivo nao trava — homonimo e a regra aqui (ver o topo do modulo).
    """
    import json
    bd = banco(con)
    partes = bd.ler(
        """SELECT nome, documento_numero FROM ri_partes
            WHERE matricula_id = %s AND (ato_id = %s OR proprietario_ativo = 1)
            ORDER BY id""",
        (int(matricula_id), int(ato_id)))
    documentos = sorted({"".join(c for c in str(p["documento_numero"] or "") if c.isdigit())
                         for p in partes} - {""})
    nomes = sorted({(p["nome"] or "").strip() for p in partes} - {""})
    ordens = consultar_cnib(con, documentos, nomes)
    protocolo = (protocolo_consulta or "").strip() or None
    linha = {
        "ato_id": int(ato_id), "matricula_id": int(matricula_id),
        "ato_rotulo": ato_rotulo,
        "fonte": CENTRAL if protocolo else COPIA_LOCAL,
        "base_ate": str(base_ate)[:10] if base_ate else None,
        "protocolo_consulta": protocolo,
        "documentos": documentos, "nomes": nomes,
        "resultado": POSITIVO if ordens else NADA_CONSTA,
        "ordens": [{"protocolo_cnib": o.get("protocolo_cnib"),
                    "nome": o.get("nome"), "documento": o.get("documento"),
                    "criterio": o.get("criterio")} for o in ordens],
        "consultado_por": quem, "consultado_em": agora,
    }
    novo = bd.escrever(
        """INSERT INTO ri_atos_cnib
              (ato_id, matricula_id, ato_rotulo, fonte, base_ate,
               protocolo_consulta, documentos, nomes, resultado, ordens,
               consultado_por, consultado_em)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           RETURNING id""",
        (linha["ato_id"], linha["matricula_id"], ato_rotulo, linha["fonte"],
         linha["base_ate"], protocolo,
         json.dumps(documentos, ensure_ascii=False),
         json.dumps(nomes, ensure_ascii=False), linha["resultado"],
         json.dumps(linha["ordens"], ensure_ascii=False), quem, agora))
    linha["id"] = int(novo[0]["id"])
    return linha


def soltar_do_ato(con, ato_id: int) -> None:
    """O ato saiu do livro (suspenso ou expurgado): a consulta fica na ficha."""
    banco(con).escrever("UPDATE ri_atos_cnib SET ato_id = NULL WHERE ato_id = %s",
                        (int(ato_id),))


def consultas_da_matricula(con, matricula_id: int) -> dict[int, dict]:
    """Ultima consulta gravada por ato, para a ficha mostrar ao lado do ato."""
    saida: dict[int, dict] = {}
    for linha in banco(con).ler(
            """SELECT * FROM ri_atos_cnib
                WHERE matricula_id = %s AND ato_id IS NOT NULL
                ORDER BY id""", (int(matricula_id),)):
        saida[int(linha["ato_id"])] = linha
    return saida


def recado_da_consulta(linha: dict) -> str:
    """Frase curta para o flash depois de lavrar."""
    if not linha:
        return ""
    base = (f"protocolo da Central {linha['protocolo_consulta']}"
            if linha["fonte"] == CENTRAL
            else f"cópia local até {_dia(linha['base_ate'])}"
            if linha["base_ate"] else "cópia local (sem data de base)")
    if linha["resultado"] == POSITIVO:
        return (f" CNIB: {len(linha['ordens'])} ordem(ns) ativa(s) coincidem "
                f"com as partes ({base}) — confira em «CNIB — o que espera seu "
                f"okay»; a consulta ficou gravada no ato.")
    return f" CNIB consultada e gravada no ato: nada consta ({base})."


def decisoes_da_matricula(con, matricula_id: int) -> list[dict]:
    """O que ja se decidiu sobre esta matricula — para a ficha mostrar.

    A ficha avisa que ha ordem; quem ja resolveu precisa ver que resolveu, e
    quem resolveu, e quando. Sem isso o proximo abre a ficha, ve o mesmo aviso
    vermelho e vai conferir de novo o que ja foi conferido.
    """
    return banco(con).ler(
        """SELECT * FROM ri_cnib_decisoes WHERE matricula_id = %s
            ORDER BY id DESC""", (int(matricula_id),))
