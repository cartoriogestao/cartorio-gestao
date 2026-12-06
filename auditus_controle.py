"""O CONTROLE DO AUDITUS — o que a serventia já lançou no sistema da COGEX e o que falta.

    «sistema precisa ter controle do que foi enviado e o que está pendente no
     sentinela»                                    — o oficial, 04/12/2026 (A028)

O QUE É O AUDITUS, PARA A SERVENTIA
    O Auditus - COGEX (TJMA) se abre pelo Sentinela, com o login do oficial. A
    INSPEÇÃO de lá (CN-MA, art. 21) é do magistrado e da COGEX, e a serventia não
    a lança. O que a serventia lança são cadastros periódicos, cada um com o seu
    anexo em PDF — o `CATALOGO` abaixo, lido nas telas do Auditus em 04/12/2026.

O QUE ESTE MÓDULO FAZ, E O QUE NÃO FAZ
    Guarda, por obrigação e competência, que o lançamento foi feito (quando, com
    que arquivo e em que situação o Auditus o mostra) e calcula o que falta.
    **Não entra no Auditus**: o login é do oficial, e o envio é dele ou de quem
    ele mandar, um por um. O registro daqui é a prova de que se lançou, e serve
    para cobrar o que falta.

PRAZO QUE NÃO ESTÁ MEDIDO NÃO É INVENTADO
    Os prazos destes cadastros não estão no Código de Normas nem nas telas: vêm
    de circulares da COGEX que a casa não guardou. Por isso `prazo_confirmado`
    nasce falso e a tela diz «a lançar», e não «vencido». O `dia_da_pratica` é só
    a referência de quando a casa costumava lançar, para a fila ter ordem — a
    mesma regra de `oficial_obrigacoes`: o carimbo que mente na agenda de quem
    responde pessoalmente por ela é pior do que a pergunta.

A LISTA DO AUDITUS, COLADA
    `ler_lista_do_auditus` lê o texto copiado da lista de cada cadastro (a tabela
    «Serventia / Ano / Mês / Usuário / Data / Status») e devolve competência, data
    do cadastro e situação. **Nome e CPF de quem cadastrou ficam de fora**: o que
    se guarda é o que prova o lançamento, e não quem digitou.
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import date
from pathlib import Path
from typing import Any, Iterable

from bd_nativo import banco

MENSAL, TRIMESTRAL, ANUAL = "MENSAL", "TRIMESTRAL", "ANUAL"

#: Os cadastros que a serventia lança no Auditus (telas lidas em 04/12/2026).
#: `atraso` é quantos períodos depois da competência ela passa a ser cobrada:
#: 1 = no período seguinte (o mês de outubro se lança a partir de novembro);
#: 0 = no próprio período (a LGPD do ano se declara no ano).
CATALOGO: tuple[dict, ...] = (
    {
        "codigo": "MONITORAMENTO_DOI",
        "titulo": "Monitoramento de Sistemas Obrigatórios — comprovação da DOI",
        "menu": "Cadastro → Monitoramento de Sistemas Obrigatórios",
        "periodicidade": MENSAL, "atraso": 1,
        "o_que_vai": "Uma declaração em PDF por sistema. Desde 12/11/2026 o Auditus pede "
                     "só a DOI (notas, imóveis e títulos e documentos): os recibos de "
                     "entrega do DOI-Web do mês, ou a declaração do mês sem ato.",
        "de_onde_sai": "Registro de Imóveis → DOI (recibos da competência).",
        "fundamento": "Nota de versão do Auditus de 12/11/2026; inspeção ordinária "
                      "(Sistemas específicos 6).",
        "prazo_confirmado": False, "dia_da_pratica": 10,
    },
    {
        "codigo": "FUNDO_SREI",
        "titulo": "Fundo do SREI — comprovante da cota do FIC/SREI",
        "menu": "Cadastro → Fundo do SREI",
        "periodicidade": MENSAL, "atraso": 1,
        "o_que_vai": "O comprovante de pagamento (ou a certidão de quitação) da cota do mês.",
        "de_onde_sai": "Despesas → a cota do FIC/SREI paga.",
        "fundamento": "Circulares mensais da COGEX sobre o FIC.",
        "prazo_confirmado": False, "dia_da_pratica": 10,
    },
    {
        "codigo": "FUNDO_RCPN",
        "titulo": "Fundo do RCPN — comprovante da cota do FIC-RCPN",
        "menu": "Cadastro → Fundo do RCPN",
        "periodicidade": MENSAL, "atraso": 1,
        "o_que_vai": "O comprovante de pagamento (ou a certidão de quitação) da cota do mês.",
        "de_onde_sai": "Despesas → a cota do FIC-RCPN paga.",
        "fundamento": "Circulares mensais da COGEX sobre o FIC.",
        "prazo_confirmado": False, "dia_da_pratica": 10,
    },
    {
        "codigo": "FUNDO_RTDPJ",
        "titulo": "Fundo do RTDPJ — comprovante da cota do FIC-RTDPJ",
        "menu": "Cadastro → Fundo do RTDPJ",
        "periodicidade": MENSAL, "atraso": 1,
        "o_que_vai": "O comprovante de pagamento (ou a certidão de quitação) da cota do mês. "
                     "No mês sem ato de RTD/PJ, o que provar a cota zero.",
        "de_onde_sai": "Despesas → a cota do FIC-RTDPJ paga.",
        "fundamento": "Circulares mensais da COGEX sobre o FIC.",
        "prazo_confirmado": False, "dia_da_pratica": 10,
    },
    {
        "codigo": "CERTIDOES_FISCAIS",
        "titulo": "Juntada de Certidões de Regularidade Fiscal do trimestre",
        "menu": "Cadastro → Juntada de Certidões de Regularidade Fiscal",
        "periodicidade": TRIMESTRAL, "atraso": 1,
        "o_que_vai": "Nove anexos: CND federal (CPF do titular e CNPJ), regularidade do "
                     "CAEPF, ISS municipal (CNPJ e CPF), CRF do FGTS, relatório analítico "
                     "do FGTS e GRF de cada mês, folha de pagamento de cada mês e CNDT "
                     "(CNPJ e CPF). Depois de analisada, a juntada não se altera.",
        "de_onde_sai": "Certidões emitidas nos portais; folha e FGTS da contabilidade.",
        "fundamento": "Ato da COGEX (não guardado na casa).",
        "prazo_confirmado": False, "dia_da_pratica": 10,
    },
    {
        "codigo": "COAF",
        "titulo": "COAF — inexistência de operação suspeita ou comunicação positiva",
        "menu": "Cadastro → COAF",
        "periodicidade": ANUAL, "atraso": 1,
        "o_que_vai": "O tipo (inexistência ou comunicação positiva no Siscoaf), o ano e o "
                     "ofício assinado em PDF. Desde 12/11/2026 o Auditus não pede mais o "
                     "semestre e controla o prazo sozinho.",
        "de_onde_sai": "Administrativo → PLD/COAF e as comunicações feitas no Siscoaf.",
        "fundamento": "Prov. CGJ 51/2021 (revogado pelo Prov. COGEX 49/2026, segundo a "
                      "imprensa; texto do 49/2026 ainda não lido).",
        "prazo_confirmado": False, "dia_da_pratica": 10,
    },
    {
        "codigo": "LGPD",
        "titulo": "LGPD — os seis quesitos do ano",
        "menu": "Cadastro → LGPD",
        "periodicidade": ANUAL, "atraso": 0,
        "o_que_vai": "Encarregado, política de privacidade, treinamento, programa de "
                     "governança (art. 50), inventário e relatório de impacto, com um "
                     "anexo por quesito.",
        "de_onde_sai": "Os documentos da adequação à LGPD.",
        "fundamento": "Ato da COGEX (não guardado na casa).",
        "prazo_confirmado": False, "dia_da_pratica": None,
        # A lista do Auditus pede a LGPD desde 2024 (lida em 04/12/2026).
        "desde": "2024",
    },
    {
        "codigo": "INVESTIMENTO_TI",
        "titulo": "Investimento em TI do ano",
        "menu": "Cadastro → Investimento em TI",
        "periodicidade": ANUAL, "atraso": 1,
        "o_que_vai": "As despesas de TI NÃO dedutíveis do imposto de renda (as dedutíveis "
                     "vão ao SiaferjWeb).",
        "de_onde_sai": "Despesas → as de tecnologia.",
        "fundamento": "Ato da COGEX (não guardado na casa).",
        "prazo_confirmado": False, "dia_da_pratica": None,
    },
)

POR_CODIGO = {ob["codigo"]: ob for ob in CATALOGO}

ENVIADO, DISPENSADO = "ENVIADO", "DISPENSADO"
SITUACOES = (ENVIADO, DISPENSADO)

#: O que o Auditus mostra na coluna «Status» depois do lançamento.
STATUS_DO_AUDITUS = ("Aberto", "Regular", "Deferido", "Indeferido", "Em análise",
                     "Em Reanálise", "Irregular", "Parcialmente regular")

#: A competência mais antiga que a tela cobra, se o oficial não disser outra.
DESDE_PADRAO = "2026-01"

SCHEMA = """
CREATE TABLE IF NOT EXISTS au_envios (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    obrigacao text NOT NULL,
    competencia text NOT NULL,
    situacao text NOT NULL DEFAULT 'ENVIADO',
    status_auditus text,
    cadastrado_no_auditus_em text,
    observacao text,
    arquivo_nome text,
    arquivo_sha256 text,
    arquivo_caminho text,
    origem text NOT NULL DEFAULT 'TELA',
    registrado_em text NOT NULL,
    registrado_por bigint,
    UNIQUE (obrigacao, competencia)
);
"""


class AuditusError(ValueError):
    """Recusa com a mensagem pronta para a tela."""


def init_schema(con: Any) -> None:
    banco(con).escrever(SCHEMA)


# ------------------------------------------------------------ competências

_MESES = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho",
          "agosto", "setembro", "outubro", "novembro", "dezembro")


def _indice(periodicidade: str, competencia: str) -> tuple[int, int]:
    """(ano, número do período no ano) de uma competência já validada."""
    if periodicidade == MENSAL:
        return int(competencia[:4]), int(competencia[5:7])
    if periodicidade == TRIMESTRAL:
        return int(competencia[:4]), int(competencia[-1])
    return int(competencia[:4]), 1


def _por_ano(periodicidade: str) -> int:
    return {MENSAL: 12, TRIMESTRAL: 4, ANUAL: 1}[periodicidade]


def _formatar(periodicidade: str, ano: int, n: int) -> str:
    if periodicidade == MENSAL:
        return f"{ano:04d}-{n:02d}"
    if periodicidade == TRIMESTRAL:
        return f"{ano:04d}-T{n}"
    return f"{ano:04d}"


def validar_competencia(periodicidade: str, competencia: str) -> str:
    """A competência na forma da casa: `AAAA-MM`, `AAAA-Tn` ou `AAAA`."""
    c = (competencia or "").strip().upper()
    padrao = {MENSAL: r"\d{4}-(0[1-9]|1[0-2])", TRIMESTRAL: r"\d{4}-T[1-4]",
              ANUAL: r"\d{4}"}[periodicidade]
    if not re.fullmatch(padrao, c):
        exemplo = {MENSAL: "2026-10", TRIMESTRAL: "2026-T3", ANUAL: "2026"}[periodicidade]
        raise AuditusError(f"Competência «{competencia}» fora do formato (ex.: {exemplo}).")
    return c


def competencia_de(periodicidade: str, dia: date) -> str:
    """A competência em que cai o dia."""
    if periodicidade == MENSAL:
        return _formatar(MENSAL, dia.year, dia.month)
    if periodicidade == TRIMESTRAL:
        return _formatar(TRIMESTRAL, dia.year, (dia.month - 1) // 3 + 1)
    return _formatar(ANUAL, dia.year, 1)


def _andar(periodicidade: str, competencia: str, passos: int) -> str:
    ano, n = _indice(periodicidade, competencia)
    total = ano * _por_ano(periodicidade) + (n - 1) + passos
    return _formatar(periodicidade, total // _por_ano(periodicidade),
                     total % _por_ano(periodicidade) + 1)


def competencias_cobradas(ob: dict, hoje: date, desde: str = DESDE_PADRAO) -> list[str]:
    """As competências que já podem (e devem) estar lançadas, da mais antiga à atual.

    Uma competência é cobrada a partir do período `atraso` depois dela: o mês de
    outubro, de novembro em diante; o trimestre, a partir do trimestre seguinte;
    a LGPD do ano, no próprio ano. `desde` aceita `AAAA-MM` ou `AAAA`.
    """
    per = ob["periodicidade"]
    ultima = _andar(per, competencia_de(per, hoje), -ob["atraso"])
    # A obrigação que o Auditus cobra de antes (a LGPD, desde 2024) ganha do
    # «desde» geral; o resto começa no «desde» da configuração.
    inicio = min(desde, ob.get("desde") or desde)
    primeira = competencia_de(per, date(int(inicio[:4]), int(inicio[5:7] or 1), 1))
    lista, c = [], primeira
    while _indice(per, c) <= _indice(per, ultima):
        lista.append(c)
        c = _andar(per, c, 1)
    return lista


def rotulo(ob: dict, competencia: str) -> str:
    """«outubro/2026», «3º trimestre/2026», «2026»."""
    per = ob["periodicidade"]
    ano, n = _indice(per, competencia)
    if per == MENSAL:
        return f"{_MESES[n - 1]}/{ano}"
    if per == TRIMESTRAL:
        return f"{n}º trimestre/{ano}"
    return str(ano)


# ------------------------------------------------------------ a lista colada

_DATA = re.compile(r"(\d{2})/(\d{2})/(\d{4})(?:\s+(\d{2}):(\d{2}))?")
_STATUS = re.compile("|".join(sorted((re.escape(s) for s in STATUS_DO_AUDITUS),
                                     key=len, reverse=True)), re.IGNORECASE)
_TRIMESTRE = re.compile(r"([1-4])º\s*Trimestre", re.IGNORECASE)
_MES = re.compile(r"\b(" + "|".join(_MESES) + r")\b", re.IGNORECASE)
_ANO = re.compile(r"\b(20\d{2})\b")


def ler_lista_do_auditus(codigo: str, texto: str) -> list[dict]:
    """As linhas da lista copiada do Auditus: competência, data do cadastro e status.

    Cada linha da tabela do Auditus traz, nesta ordem, a serventia, a competência
    (ano e mês, ou trimestre e ano, ou só o ano), quem cadastrou, a data e o status.
    O ANO DA COMPETÊNCIA é o primeiro ano que aparece ANTES da data do cadastro —
    a data também tem ano, e não se confunde com ele. Linha sem data de cadastro
    não é linha da tabela (é cabeçalho ou rodapé) e fica de fora.
    """
    ob = POR_CODIGO.get(codigo)
    if not ob:
        raise AuditusError("Obrigação desconhecida.")
    per = ob["periodicidade"]
    achadas: dict[str, dict] = {}
    for linha in (texto or "").splitlines():
        data = _DATA.search(linha)
        if not data:
            continue
        antes = linha[:data.start()]
        anos = _ANO.findall(antes)
        if not anos:
            continue
        ano = int(anos[-1] if per == TRIMESTRAL else anos[0])
        if per == MENSAL:
            mes = _MES.search(antes)
            if not mes:
                continue
            competencia = _formatar(MENSAL, ano, _MESES.index(mes.group(1).lower()) + 1)
        elif per == TRIMESTRAL:
            tri = _TRIMESTRE.search(antes)
            if not tri:
                continue
            competencia = _formatar(TRIMESTRAL, ano, int(tri.group(1)))
        else:
            competencia = _formatar(ANUAL, ano, 1)
        dd, mm, aaaa, hh, mi = data.groups()
        quando = f"{aaaa}-{mm}-{dd}" + (f"T{hh}:{mi}" if hh else "")
        status = _STATUS.search(linha[data.end():])
        achadas.setdefault(competencia, {
            "competencia": competencia,
            "cadastrado_no_auditus_em": quando,
            "status_auditus": _padronizar_status(status.group(0)) if status else None,
        })
    return sorted(achadas.values(), key=lambda r: _indice(per, r["competencia"]))


def _padronizar_status(s: str) -> str:
    for oficial in STATUS_DO_AUDITUS:
        if oficial.lower() == s.lower():
            return oficial
    return s


# ------------------------------------------------------------ gravação

def registrar(con: Any, codigo: str, competencia: str, *, agora: str,
              usuario_id: int | None = None, situacao: str = ENVIADO,
              status_auditus: str | None = None,
              cadastrado_no_auditus_em: str | None = None,
              observacao: str | None = None, origem: str = "TELA",
              arquivo: tuple[str, bytes] | None = None,
              pasta: Path | None = None) -> int:
    """Grava (ou atualiza) o lançamento de uma competência. Devolve o id.

    Atualizar NÃO apaga o que já se sabia: o campo que vem vazio mantém o valor
    gravado — a conferência colada traz status sem arquivo, e não pode apagar o
    PDF que a tela guardou antes.
    """
    ob = POR_CODIGO.get(codigo)
    if not ob:
        raise AuditusError("Obrigação desconhecida.")
    competencia = validar_competencia(ob["periodicidade"], competencia)
    if situacao not in SITUACOES:
        raise AuditusError("Situação inválida.")
    if situacao == DISPENSADO and not (observacao or "").strip():
        raise AuditusError("Diga por que esta competência não precisa ser lançada.")
    nome = sha = caminho = None
    if arquivo:
        nome, conteudo = arquivo
        if not conteudo:
            raise AuditusError("O arquivo veio vazio.")
        if not nome.lower().endswith(".pdf") or not conteudo.startswith(b"%PDF"):
            raise AuditusError("O Auditus só aceita PDF; guarde o mesmo PDF que foi lançado.")
        if pasta is None:
            raise AuditusError("Sem pasta para guardar o arquivo.")
        sha = hashlib.sha256(conteudo).hexdigest()
        # O caminho não leva o nome que veio do navegador (esse fica só em arquivo_nome): a pasta
        # é a da obrigação e a da competência, já conferidas, e o arquivo se chama pelo sha. E o
        # alvo, com `..` e atalho desfeitos, tem de ficar dentro da pasta (CodeQL).
        base = os.path.realpath(str(pasta))
        alvo = os.path.realpath(os.path.join(base, ob["codigo"].lower(), competencia, f"{sha[:12]}.pdf"))
        if not alvo.startswith(base + os.sep):
            raise AuditusError("Competência inválida.")
        os.makedirs(os.path.dirname(alvo), exist_ok=True)
        Path(alvo).write_bytes(conteudo)
        caminho = alvo
    linha = banco(con).escrever(
        """INSERT INTO au_envios
               (obrigacao, competencia, situacao, status_auditus,
                cadastrado_no_auditus_em, observacao, arquivo_nome, arquivo_sha256,
                arquivo_caminho, origem, registrado_em, registrado_por)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (obrigacao, competencia) DO UPDATE SET
               situacao = excluded.situacao,
               status_auditus = COALESCE(excluded.status_auditus, au_envios.status_auditus),
               cadastrado_no_auditus_em = COALESCE(excluded.cadastrado_no_auditus_em,
                                                   au_envios.cadastrado_no_auditus_em),
               observacao = COALESCE(excluded.observacao, au_envios.observacao),
               arquivo_nome = COALESCE(excluded.arquivo_nome, au_envios.arquivo_nome),
               arquivo_sha256 = COALESCE(excluded.arquivo_sha256, au_envios.arquivo_sha256),
               arquivo_caminho = COALESCE(excluded.arquivo_caminho, au_envios.arquivo_caminho),
               registrado_em = excluded.registrado_em,
               registrado_por = excluded.registrado_por
           RETURNING id""",
        (codigo, competencia, situacao, status_auditus or None,
         cadastrado_no_auditus_em or None, (observacao or "").strip() or None,
         nome, sha, caminho, origem, agora, usuario_id))
    return int(linha[0]["id"])


def conferir(con: Any, codigo: str, texto: str, *, agora: str,
             usuario_id: int | None = None) -> list[dict]:
    """Grava cada linha da lista colada do Auditus. Devolve o que leu."""
    linhas = ler_lista_do_auditus(codigo, texto)
    if not linhas:
        raise AuditusError("Não achei linha da lista do Auditus no texto colado. Copie a "
                           "tabela inteira, com o ano, o período, a data e o status.")
    for r in linhas:
        registrar(con, codigo, r["competencia"], agora=agora, usuario_id=usuario_id,
                  status_auditus=r["status_auditus"],
                  cadastrado_no_auditus_em=r["cadastrado_no_auditus_em"],
                  origem="CONFERENCIA")
    return linhas


# ------------------------------------------------------------ o painel

def _lancados(con: Any) -> dict[str, dict[str, dict]]:
    por: dict[str, dict[str, dict]] = {}
    for r in banco(con).ler("SELECT * FROM au_envios ORDER BY obrigacao, competencia"):
        por.setdefault(r["obrigacao"], {})[r["competencia"]] = r
    return por


def painel(con: Any, hoje: date, desde: str = DESDE_PADRAO) -> list[dict]:
    """Por obrigação: o que já foi lançado e o que falta, desde `desde`."""
    lancados = _lancados(con)
    saida = []
    for ob in CATALOGO:
        feitos = lancados.get(ob["codigo"], {})
        cobradas = competencias_cobradas(ob, hoje, desde)
        faltam = [{"competencia": c, "rotulo": rotulo(ob, c)}
                  for c in cobradas if c not in feitos]
        problemas = [r for r in feitos.values()
                     if (r.get("status_auditus") or "") in ("Indeferido", "Irregular")]
        saida.append({
            **ob,
            "lancados": sorted(({**r, "rotulo": rotulo(ob, r["competencia"])}
                                for r in feitos.values()),
                               key=lambda r: _indice(ob["periodicidade"], r["competencia"]),
                               reverse=True),
            "faltam": faltam,
            "problemas": problemas,
        })
    return saida


# ------------------------------------------------------------ a cobrança

#: A COBRANÇA SÓ QUANDO A ROTINA FALHA — ordem do titular em 04/12/2026 (A028):
#: «garanta que ele so gere tarefa se a automaçao falhar, nao quero tarefa para
#: o que nao precisa ser feito». Por isso o Auditus NÃO entrou nas obrigações
#: recorrentes (elas abrem tarefa todo período, feito ou não). Quem lança é a
#: rotina do agente; a conferência diária do gestor (`regra_auditus`) só abre
#: tarefa quando a competência chega perto da data de referência sem registro
#: aqui — nem «enviado», nem «dispensado».
#:
#: O PASSADO NÃO VIRA TAREFA: competência cuja data de referência é anterior a
#: este corte se põe em dia pela tela («Conferir com a lista do Auditus»).
COBRANCA_DESDE = "2026-12-01"
#: Quantos dias antes da data de referência a falta vira tarefa. Curto de
#: propósito: a rotina lança nos primeiros dias do mês, e a tarefa é para o
#: caso de ela não ter lançado.
AVISO_DIAS = 3
#: Os meses além do período seguinte até a data de referência. Mensal: o FIC do
#: mês M se paga até o fim de M+1 (circular da COGEX) e a DOI de M vence no
#: último dia útil de M+1; o Auditus vem depois, no M+2. Trimestral e anual: no
#: mês seguinte ao período (certidões até ~10 de jan/abr/jul/out; COAF em
#: janeiro).
_FOLGA_EM_MESES = {MENSAL: 1, TRIMESTRAL: 0, ANUAL: 0}


def data_de_referencia(ob: dict, competencia: str) -> date | None:
    """Até quando a casa costuma lançar a competência — ou None, sem prática medida.

    É a prática observada, e não prazo confirmado: sem `dia_da_pratica` (LGPD,
    Investimento em TI) não há data, e a competência fica só na tela.
    """
    dia = ob.get("dia_da_pratica")
    if not dia:
        return None
    per = ob["periodicidade"]
    ano, n = _indice(per, competencia)
    # O primeiro mês depois do período, mais a folga.
    ultimo_mes = {MENSAL: n, TRIMESTRAL: 3 * n, ANUAL: 12}[per]
    total = ano * 12 + (ultimo_mes - 1) + 1 + _FOLGA_EM_MESES[per]
    return date(total // 12, total % 12 + 1, int(dia))


def cobrar(con: Any, hoje: date, desde: str = DESDE_PADRAO) -> list[dict]:
    """As competências que a rotina deixou de lançar e já pedem gente.

    Uma por obrigação e competência, com a data de referência e a gravidade
    («VENCIDO» depois dela, «PRAZO» a até `AVISO_DIAS` dias). O resto — a
    competência ainda longe, a já registrada, a dispensada, a de antes do corte
    e a obrigação sem prática medida — não aparece.
    """
    lancados = _lancados(con)
    saida = []
    for ob in CATALOGO:
        feitos = lancados.get(ob["codigo"], {})
        for c in competencias_cobradas(ob, hoje, desde):
            if c in feitos:
                continue
            ref = data_de_referencia(ob, c)
            if ref is None or ref.isoformat() < COBRANCA_DESDE:
                continue
            if hoje > ref:
                gravidade = "VENCIDO"
            elif (ref - hoje).days <= AVISO_DIAS:
                gravidade = "PRAZO"
            else:
                continue
            saida.append({"codigo": ob["codigo"], "titulo": ob["titulo"],
                          "competencia": c, "rotulo": rotulo(ob, c),
                          "data_de_referencia": ref, "gravidade": gravidade,
                          "fundamento": ob["fundamento"]})
    return saida


def codigos() -> Iterable[str]:
    return POR_CODIGO.keys()
