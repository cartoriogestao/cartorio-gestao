"""O ARQUIVO MENSAL DA ITN 003 DO ONR (ACT 32/2025), que o oficial sobe no Mapa do Registro de Imóveis.

DE ONDE VEM O FORMATO — tudo do repositório público do ONR que a página de ITNs do RI Digital aponta
    * Redação v2.0, de 25/08/2026 — art. 3º, § 3º: o JSON vai até o último dia útil do mês seguinte ao
      do ato; § 5º: mês sem ato se declara no Mapa («Declarar ausência de atos»).
    * Anexo I v1.3, «Manual de Importação» urbano e rural: os campos, as tabelas de código e o que é
      obrigatório para cada motivo de envio.
    * Anexo II v1.3.0, o JSON Schema (`onr_itn003_schema`, cópia byte a byte em `schemas/`).
    * Anexo III v1.0, «Modelagem de Dados Estruturados»: QUAIS atos vão — ver `classificar`.
    * Anexo IV v1.4, o validador offline: além do schema, as «regras de registro» que o Mapa aplica na
      importação (CPF/CNPJ repetido com outro nome, CAR do rural em ato novo, regime de bens do casado,
      nome do imóvel) e as do wizard (data que existe, código INCRA). Estão em `regras_do_mapa`.
      O validador também mostra que o Mapa lê **um arquivo só com urbanos e rurais**: cada imóvel é
      conferido pelo schema do seu `tipo_imovel`.

O QUE VAI, PELO ANEXO III
    RURAL: qualquer ato envolvendo imóvel rural (MGI/SICAR), **menos** o que a nota * do Anexo III
    exclui: hipoteca, penhor rural, propriedade fiduciária sobre móveis, constrições, cancelamento de
    garantias e aberturas por duplicidade, sufixo ou unicidade matricial.
    URBANO: só imóvel da União (SPU). O urbano comum não está no Anexo III e não vai.

NÃO INVENTA DADO. Cada campo vem da ficha, do ato, das partes, de um código escrito no teor (CAR e
código SNCR, que têm forma inconfundível e só valem se o teor trouxer um valor só), ou de um
**complemento** que uma pessoa preencheu lendo o título (`complemento`, com a fonte). O que falta vira
pendência, com o campo e o porquê, e o ato não entra no arquivo. Não há valor padrão da casa aqui.

    Campo que o manual pede e o Mapa aceita vazio (CIB, valor da transação e do imposto, área) vai
    vazio, com AVISO na pendência — não barra o ato, porque a importação do ONR não barra.

SÓ CALCULA. Não lê banco, não grava e não transmite nada. Quem lê o banco é `onr_itn003_mes`.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Mapping

import cpf_cnpj as CC
import onr_api as API
import onr_itn003_schema as SCHEMA
from onr_ir_json import Serventia, chave, partir_logradouro

VERSAO = SCHEMA.VERSAO

URBANO, RURAL = 1, 2
MOTIVO_NOVO_ATO = 1
CONTEXTO_PADRAO = 1
REGISTRO, AVERBACAO = 1, 2
MATRICULA = 1

# «Ato» do manual (Glossário).
ABERTURA, ABERTURA_DE_OFICIO, ALTERACAO_DA_RELACAO, TRANSMISSAO, ALTERACAO_DO_IMOVEL, OUTRO = 1, 2, 3, 4, 5, 6
# «Relação jurídica» do manual.
PROPRIETARIO, USUFRUTUARIO, NU_PROPRIETARIO, FIDUCIANTE, FIDUCIARIO = 1, 2, 3, 8, 9
# «Condição da parte».
ALIENANTE, ADQUIRENTE = 1, 2
# «Estado civil»: 7 é «Não se aplica», que é o da pessoa jurídica.
ESTADO_CIVIL_NAO_SE_APLICA = 7
CASADO_OU_UNIAO = (2, 6)
# «Situação da matrícula».
SITUACAO = {"ATIVA": 1, "ATIVO": 1, "ANULADA": 2, "BLOQUEADA": 3, "ENCERRADA": 4, "INEXISTENTE": 5, "CANCELADA": 6}
HECTARE = 2

#: Os campos que uma pessoa pode completar, por ato e por parte. Fora destes, o complemento é recusado:
#: complemento não reescreve o que a ficha já diz por outro caminho.
CAMPOS_DO_ATO = frozenset({
    "ato", "alteracao_titularidade", "alteracao_imovel", "valor_transacao", "valor_imposto", "car",
    "cod_sncr", "ccir", "cib", "certificacao_incra", "codigo_incra", "georreferenciamento",
    "data_protocolo_prenotacao", "contexto",
})
CAMPOS_DA_PARTE = frozenset({
    "estado_civil", "regime_bens", "percentual", "estrangeiro", "nacionalidade", "condicao_parte",
    "relacao_juridica", "data_inicio_rel_juridica",
})

# ------------------------------------------------------------------ o que vai, pelo Anexo III


@dataclass(frozen=True)
class Classe:
    """O destino do ato. `vai` False com `fora`: o Anexo III não o pede. Sem `ato` nem `fora`: pessoa."""
    ato: int | None = None
    alteracao_titularidade: int | None = None
    alteracao_imovel: int | None = None
    fora: str = ""
    pessoa: str = ""

    @property
    def vai(self) -> bool:
        return self.ato is not None


def _tem(texto: str, *padroes: str) -> bool:
    return any(re.search(p, texto) for p in padroes)


# A nota * do Anexo III. Ordem importa: «cancelamento de hipoteca» é cancelamento de garantia.
_FORA_DO_ANEXO_III = (
    (r"\bcancel\w*\b.*\b(hipotec|aliena\w* fiduciari|penhor|penhora|garantia|cedula|onus)", "cancelamento de garantia"),
    (r"\b(baixa|levantamento)\b.*\b(hipotec|penhor|penhora|garantia)", "cancelamento de garantia"),
    (r"\bhipotec", "hipoteca"),
    (r"\bpenhor\b", "penhor"),
    (r"\b(penhora|arresto|sequestro|indisponibilidade|constric)", "constrição"),
)

# Transmissão ou aquisição originária: «alteracao_titularidade» do manual.
_TRANSMISSOES = (
    (r"\bcompra e venda\b", 1),
    (r"\barremata", 2),
    (r"\bdacao em pagamento\b", 5),
    (r"\bdoac", 6),
    (r"\bintegraliza", 8),
    (r"\bpartilha\b.*\b(divorcio)\b", 10),
    (r"\b(partilha|inventario|espolio|formal de partilha|adjudicacao)\b", 9),
    (r"\bpermuta\b", 14),
    (r"\busucapiao\b", 18),
)
# Alteração do imóvel: «alteracao_imovel» do manual.
_ALTERACOES_DO_IMOVEL = (
    (r"\bdesdobro\b", 3),
    (r"\bdesmembramento\b", 4),
    (r"\bestremacao\b", 6),
    (r"\bunificac", 11),
    (r"\bloteamento\b", 8),
    (r"\bretificac\w* de area\b", 10),
)


# Averbação que pode ser transmissão, alteração do imóvel ou da relação jurídica: o código depende de
# quem lê o título. As outras averbações de imóvel rural (cláusula, estado civil, encerramento,
# retificação de qualificação, CNIB…) são o «6: Outro» do manual.
_AVERBACAO_QUE_PEDE_PESSOA = (r"\b(destaque|desmembr|divisao|georref|sigef|retificac\w* de area|usufrut|aliena|"
                              r"transmiss|compra|doac|partilha|aquisic|dominio|consolidac|regulariza|reurb|"
                              r"legitima|abertura|unificac|loteamento|desdobro|estremac)\w*")


def classificar(tipo: str, natureza: Any, teor: Any, *, tipo_imovel: int | None, uniao: bool = False) -> Classe:
    """O que fazer com o ato, pela natureza escrita (e, sem ela, pelo começo do teor).

    A tabela é deliberadamente curta. REGISTRO que ela não reconhece vai para pessoa: título de domínio
    do INCRA, legitimação fundiária, mandado de desapropriação e usufruto pedem quem leia o título,
    porque o manual não tem um código que se escolha sem interpretar. AVERBAÇÃO de imóvel rural que não
    mexe no dono nem no imóvel (cláusula, estado civil, encerramento, retificação de qualificação) é o
    «6: Outro» do manual; a que fala de destaque, desmembramento, georreferenciamento, domínio ou
    abertura vai para pessoa (`_AVERBACAO_QUE_PEDE_PESSOA`).
    """
    if tipo_imovel == URBANO and not uniao:
        return Classe(fora="imóvel urbano que não é da União: o Anexo III não o pede")
    texto = chave(natureza) or chave(_sem_html(teor))[:300]
    if not texto:
        return Classe(pessoa="o ato não tem natureza escrita: classificar à mão")
    for padrao, motivo in _FORA_DO_ANEXO_III:
        if re.search(padrao, texto):
            return Classe(fora=f"{motivo}: excluído pela nota * do Anexo III")
    eh_registro = (tipo or "").upper().startswith("R")
    if eh_registro and re.search(r"\baliena\w* fiduciari", texto):
        return Classe(ato=ALTERACAO_DA_RELACAO)
    if eh_registro:
        for padrao, codigo in _TRANSMISSOES:
            if re.search(padrao, texto):
                return Classe(ato=TRANSMISSAO, alteracao_titularidade=codigo)
    else:
        for padrao, codigo in _ALTERACOES_DO_IMOVEL:
            if re.search(padrao, texto) and not re.search(r"\b(destaque|abertura)\b", texto):
                return Classe(ato=ALTERACAO_DO_IMOVEL, alteracao_imovel=codigo)
    if not eh_registro and not re.search(_AVERBACAO_QUE_PEDE_PESSOA, texto):
        return Classe(ato=OUTRO)
    return Classe(pessoa=f"natureza «{_curto(natureza or _sem_html(teor))}» fora da tabela: classificar à mão")


def parece_da_uniao(*textos: Any) -> bool:
    """Indício de imóvel da União no texto. Só manda o ato para pessoa: nunca decide sozinho."""
    junto = " ".join(chave(_sem_html(t)) for t in textos)
    return _tem(junto, r"\baforamento\b", r"\bterreno de marinha\b", r"\bspu\b", r"\bpatrimonio da uniao\b",
                r"\bdominio da uniao\b", r"\bterreno da uniao\b")


# ------------------------------------------------------------------ códigos lidos do teor

_CAR = re.compile(r"\b([A-Z]{2})-?(\d{7})-?((?:[0-9A-F]{4}\.?){8})\b")
_SNCR = re.compile(r"(?<![\d.])(\d{3}\.\d{3}\.\d{3}\.\d{3}-\d)(?![\d.])")
_MARCA_HTML = re.compile(r"<[^>]+>")


def _sem_html(v: Any) -> str:
    return _MARCA_HTML.sub(" ", "" if v is None else str(v))


def _curto(v: Any, n: int = 70) -> str:
    t = " ".join(str(v or "").split())
    return t if len(t) <= n else t[: n - 1] + "…"


def car_canonico(v: Any) -> str | None:
    """«MA-2107001-87D2…» na forma do schema (UF-7 dígitos-32), ou None se não for CAR."""
    m = _CAR.search(_sem_html(v).upper())
    return f"{m.group(1)}-{m.group(2)}-{m.group(3).replace('.', '')}" if m else None


def sncr_canonico(v: Any) -> str | None:
    """O código do imóvel no SNCR (CCIR) só com os 13 dígitos, ou None."""
    d = re.sub(r"\D", "", str(v or ""))
    return d if len(d) == 13 else None


def codigos_no_teor(*textos: Any) -> dict[str, set[str]]:
    """CAR e código SNCR escritos nos textos. Só se aproveita o código que aparece com UM valor."""
    junto = " ".join(_sem_html(t) for t in textos if t)
    cars = {f"{a}-{b}-{c.replace('.', '')}" for a, b, c in _CAR.findall(junto.upper())}
    sncrs = {re.sub(r"\D", "", x) for x in _SNCR.findall(junto)}
    return {"car": cars, "cod_sncr": sncrs}


# ------------------------------------------------------------------ o item


@dataclass
class Resultado:
    """O item que vai ao arquivo (ou None), o que barra e o que só avisa."""
    item: dict | None
    faltas: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    #: O que uma pessoa pode completar: {"ato": {campo, …}, "partes": {id: {campo, …}}}.
    precisa: dict = field(default_factory=lambda: {"ato": set(), "partes": {}})


_PAPEL_ALIENANTE = re.compile(r"\b(transmitente|outorgante|doador|vendedor|alienante|cedente|expropriado|"
                              r"inventariad|de cujus|falecid)")
_PAPEL_ADQUIRENTE = re.compile(r"\b(adquirente|outorgad|donatari|comprador|herdeir|meeir|cessionari|"
                               r"expropriante|beneficiari)")
_PAPEL_FIDUCIANTE = re.compile(r"\b(fiduciante|devedor|emitente)")
_PAPEL_FIDUCIARIO = re.compile(r"\b(fiduciari|credor)")
_PAPEL_SEM_DIREITO = re.compile(r"\b(conjuge|anuente|interveniente|procurador|advogad|testemunha|representad|"
                                r"renunciante|avalista)")


def _data_br(v: Any) -> str | None:
    t = str(v or "").strip()[:10]
    try:
        d = date.fromisoformat(t)
    except ValueError:
        m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", t)
        if not m:
            return None
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return d.strftime("%d/%m/%Y")


def _numero(v: Any) -> float | None:
    """«50», «50%», «50,00» → 50.0. Fração («1/2») não: quem a escreveu diz o percentual."""
    t = str(v if v is not None else "").strip().replace("%", "").strip()
    if not re.fullmatch(r"\d{1,3}(?:[.,]\d{1,6})?", t):
        return None
    return float(t.replace(",", "."))


def numero_do_ato(tipo: str, numero: Any) -> str:
    """«R.7» e «Av.9», como no exemplo do manual urbano. O rural traz «23»: o schema aceita os dois."""
    return f"{'R' if (tipo or '').upper().startswith('R') else 'Av'}.{int(numero)}"


def _pessoa(p: Mapping[str, Any], comp: Mapping[str, Any], *, relacao: int | None, condicao: int | None,
            data_inicio: str | None, rotulo: str, faltas: list[str], precisa: set[str]) -> dict:
    """A pessoa do leiaute. O que a ficha não diz e ninguém completou vira falta."""
    doc = CC.so_digitos(p.get("documento_numero"))
    nome = " ".join(str(p.get("nome") or "").split())
    pj = len(doc) == 14
    if not nome:
        faltas.append(f"{rotulo}: sem nome")
    if len(nome) > 150:
        faltas.append(f"{rotulo}: nome com mais de 150 caracteres")
    if not doc or CC.documento_valido(doc) is not True:
        faltas.append(f"{rotulo}: CPF/CNPJ ausente ou inválido")
    estrangeiro = comp.get("estrangeiro")
    if estrangeiro is None:
        q = chave(p.get("qualificacao"))
        if pj:
            estrangeiro = False  # CNPJ é pessoa jurídica constituída no Brasil.
        elif "brasileir" in q and "estrangeir" not in q:
            estrangeiro = False
        else:
            faltas.append(f"{rotulo}: nacionalidade (estrangeiro sim/não) não consta")
            precisa.add("estrangeiro")
    estado_civil = comp.get("estado_civil", ESTADO_CIVIL_NAO_SE_APLICA if pj else None)
    if estado_civil is None:
        faltas.append(f"{rotulo}: estado civil não consta")
        precisa.update(("estado_civil", "regime_bens"))
    regime = comp.get("regime_bens")
    if estado_civil in CASADO_OU_UNIAO and regime is None:
        faltas.append(f"{rotulo}: regime de bens não consta (casado ou união estável)")
        precisa.add("regime_bens")
    percentual = comp.get("percentual", _numero(p.get("participacao")))
    if percentual is None:
        faltas.append(f"{rotulo}: percentual do direito não consta")
        precisa.add("percentual")
    relacao = comp.get("relacao_juridica", relacao)
    data_inicio = comp.get("data_inicio_rel_juridica", data_inicio)
    if relacao is not None and not data_inicio:
        faltas.append(f"{rotulo}: data de início da relação jurídica não consta")
        precisa.add("data_inicio_rel_juridica")
    saida = {
        "nome_completo": nome,
        "estrangeiro": estrangeiro,
        "cpf_cnpj": doc or None,
        "estado_civil": estado_civil,
        "regime_bens": regime,
        "relacao_juridica": relacao,
        "data_inicio_rel_juridica": data_inicio if relacao is not None else None,
        "percentual": percentual,
        "condicao_parte": comp.get("condicao_parte", condicao),
    }
    if estrangeiro:
        saida["nacionalidade"] = comp.get("nacionalidade")
    return saida


def _data_ordem(v: Any) -> tuple[str, str, str] | None:
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", str(v or ""))
    return (m.group(3), m.group(2), m.group(1)) if m else None


def _donos_por_documento(donos: Iterable[Mapping[str, Any]], comp_partes: Mapping[str, Mapping[str, Any]],
                         faltas: list[str]) -> list[tuple[dict, dict, str | None, str]]:
    """Uma pessoa por CPF/CNPJ entre os donos ativos.

    O sistema grava uma linha de `ri_partes` por ato para o mesmo dono, e o Mapa recusa o documento repetido.
    Junta as linhas assim: a data de início é a mais antiga; o percentual é o de alguma linha que o tenha
    (não se soma); os outros campos vêm do complemento de qualquer das linhas. Valores diferentes entre as
    linhas, e o mesmo documento com nomes diferentes, viram falta: nada se escolhe por presunção.
    A pessoa juntada fica com o id da primeira linha; o complemento dela vale para todas.
    """
    grupos: dict[str, list[Mapping[str, Any]]] = {}
    for p in donos:
        doc = CC.so_digitos(p.get("documento_numero"))
        grupos.setdefault(doc or f"id:{p.get('id')}", []).append(p)
    saida: list[tuple[dict, dict, str | None, str]] = []
    for linhas in grupos.values():
        base = dict(linhas[0])
        ids = [str(p.get("id")) for p in linhas]
        rotulo = f"proprietário {ids[0]}" + (f" (mesma pessoa nas partes {', '.join(ids[1:])})" if ids[1:] else "")
        comps = [comp_partes.get(i, {}) for i in ids]
        comp: dict[str, Any] = {}
        for campo in sorted({c for k in comps for c in k} - {"percentual", "data_inicio_rel_juridica"}):
            valores = {json.dumps(k[campo], sort_keys=True): k[campo] for k in comps if k.get(campo) is not None}
            if len(valores) == 1:
                comp[campo] = next(iter(valores.values()))
            elif len(valores) > 1:
                faltas.append(f"{rotulo}: o complemento diz {campo} diferente nas linhas da mesma pessoa")
        # O percentual do complemento vale sobre o do banco; só se compara o banco quando ninguém o disse.
        percentuais = {k["percentual"] for k in comps if k.get("percentual") is not None}
        if not percentuais and len(linhas) > 1:
            percentuais = {v for p in linhas if (v := _numero(p.get("participacao"))) is not None}
        if len(percentuais) == 1:
            comp["percentual"] = percentuais.pop()
        elif len(percentuais) > 1:
            faltas.append(f"{rotulo}: percentuais diferentes nas linhas da mesma pessoa "
                          f"({', '.join(f'{v:g}' for v in sorted(percentuais))}); dizer o atual no complemento")
            comp["percentual"] = None
        if len(linhas) > 1:
            if len({chave(p.get("nome")) for p in linhas}) > 1:
                faltas.append(f"{rotulo}: o mesmo CPF/CNPJ com nomes diferentes; corrigir as partes")
            base["qualificacao"] = " ".join(str(p.get("qualificacao") or "") for p in linhas)
        datas = [d for k, p in zip(comps, linhas)
                 if (d := k.get("data_inicio_rel_juridica") or _data_br(p.get("data_aquisicao")))]
        datas.sort(key=lambda d: _data_ordem(d) or ("9999",))
        saida.append((base, comp, datas[0] if datas else None, rotulo))
    return saida


def _partes_do_ato(classe: Classe, partes: Iterable[Mapping[str, Any]], donos: Iterable[Mapping[str, Any]],
                   data_ato: str | None, comp_partes: Mapping[str, Mapping[str, Any]], faltas: list[str],
                   avisos: list[str], precisa: dict) -> list[dict]:
    saida: list[dict] = []
    if classe.ato in (TRANSMISSAO, ALTERACAO_DA_RELACAO):
        alienantes = adquirentes = fiduciarios = 0
        for p in partes:
            papel = chave(p.get("papel"))
            comp = comp_partes.get(str(p.get("id")), {})
            rotulo = f"parte {p.get('id')} ({_curto(p.get('papel') or 'sem papel', 30)})"
            if "condicao_parte" in comp or "relacao_juridica" in comp:
                cond, rel = comp.get("condicao_parte"), comp.get("relacao_juridica")
            elif classe.ato == ALTERACAO_DA_RELACAO and _PAPEL_FIDUCIARIO.search(papel):
                cond, rel = None, FIDUCIARIO
            elif classe.ato == ALTERACAO_DA_RELACAO and _PAPEL_FIDUCIANTE.search(papel):
                cond, rel = None, FIDUCIANTE
            elif _PAPEL_SEM_DIREITO.search(papel):
                avisos.append(f"{rotulo}: não vai (o papel não dá direito sobre o imóvel)")
                continue
            elif classe.ato == TRANSMISSAO and _PAPEL_ALIENANTE.search(papel):
                cond, rel = ALIENANTE, None
            elif classe.ato == TRANSMISSAO and _PAPEL_ADQUIRENTE.search(papel):
                cond, rel = ADQUIRENTE, PROPRIETARIO
            else:
                faltas.append(f"{rotulo}: papel que a tabela não sabe ler; dizer a condição e a relação da parte")
                precisa["partes"].setdefault(str(p.get("id")), set()).update(("condicao_parte", "relacao_juridica"))
                continue
            alienantes += cond == ALIENANTE
            adquirentes += cond == ADQUIRENTE
            fiduciarios += rel == FIDUCIARIO
            saida.append(_pessoa(p, comp, relacao=rel, condicao=cond, data_inicio=data_ato if rel else None,
                                 rotulo=rotulo, faltas=faltas,
                                 precisa=precisa["partes"].setdefault(str(p.get("id")), set())))
        if classe.ato == TRANSMISSAO and not (alienantes and adquirentes):
            faltas.append("a transmissão precisa de ao menos 1 alienante e 1 adquirente (manual, dados_pessoa)")
        if classe.ato == ALTERACAO_DA_RELACAO and not fiduciarios:
            faltas.append("a alienação fiduciária precisa do credor fiduciário entre as partes")
    else:
        # Ato que não troca o dono: vão os proprietários atuais, com a data do ato que os fez donos.
        for p, comp, data_inicio, rotulo in _donos_por_documento(donos, comp_partes, faltas):
            saida.append(_pessoa(p, comp, relacao=PROPRIETARIO, condicao=None, data_inicio=data_inicio,
                                 rotulo=rotulo, faltas=faltas,
                                 precisa=precisa["partes"].setdefault(str(p.get("id")), set())))
    if not saida:
        faltas.append("nenhuma pessoa para dados_pessoa (o leiaute pede ao menos uma)")
    return saida


def montar_item(ato: Mapping[str, Any], m: Mapping[str, Any], partes: Iterable[Mapping[str, Any]],
                donos: Iterable[Mapping[str, Any]], casa: Serventia, *, classe: Classe,
                textos_da_matricula: Iterable[Any] = (), complemento: Mapping[str, Any] | None = None) -> Resultado:
    """O imóvel do leiaute para um ato que o Anexo III pede (motivo 1, «novo ato»).

    `ato` e `m` são linhas de `ri_atos` e `ri_matriculas`; `partes`, as de `ri_partes` do ato; `donos`,
    os proprietários ativos da matrícula com `data_aquisicao`; `textos_da_matricula`, o teor da ficha
    e dos atos até este, para achar CAR e código SNCR; `complemento`, {"ato": {...}, "partes": {id: {...}}}.
    """
    comp_ato = dict((complemento or {}).get("ato") or {})
    comp_partes = {str(k): dict(v) for k, v in ((complemento or {}).get("partes") or {}).items()}
    faltas: list[str] = []
    avisos: list[str] = []
    precisa: dict = {"ato": set(), "partes": {}}
    if comp_ato.get("ato") is not None:
        classe = Classe(ato=comp_ato["ato"], alteracao_titularidade=comp_ato.get("alteracao_titularidade"),
                        alteracao_imovel=comp_ato.get("alteracao_imovel"))
    if not classe.vai:
        return Resultado(None, [classe.pessoa or classe.fora],
                         precisa={"ato": {"ato", "alteracao_titularidade", "alteracao_imovel"} if classe.pessoa else set(),
                                  "partes": {}})

    rural = chave(m.get("rural_urbano")) in ("r", "rural")
    urbano = chave(m.get("rural_urbano")) in ("u", "urbano", "urbana")
    if not (rural or urbano):
        return Resultado(None, ["a ficha não diz se o imóvel é urbano ou rural"])
    if urbano:
        # Só chega aqui o urbano que uma pessoa disse ser da União, e o leiaute da União pede regime
        # de utilização, CAT, área da União, que esta casa não guarda.
        return Resultado(None, ["imóvel urbano da União: o leiaute pede regime de utilização e área da União, "
                                "que o sistema não guarda; enviar pelo formulário do Mapa"])

    numero = str(m.get("numero") or "").strip()
    if not numero.isdigit() or len(numero) > 10 or str(m.get("complemento") or "").strip():
        faltas.append(f"número da matrícula «{numero}{m.get('complemento') or ''}» não é só de dígitos")
    cnm = str(m.get("cnm") or "").strip()
    if not re.fullmatch(r"\d{6}\.\d\.\d{7}-\d{2}|\d{16}", cnm):
        faltas.append("CNM ausente ou fora do formato 000000.0.0000000-00")
    data_matricula = _data_br(m.get("data_abertura"))
    if not data_matricula:
        faltas.append("data de abertura da matrícula não consta")
    data_ato = _data_br(ato.get("data_ato"))
    if not data_ato:
        faltas.append("data do ato não consta")
    situacao = 4 if int(m.get("encerrada") or 0) else SITUACAO.get(str(m.get("situacao") or "").upper())
    if situacao is None:
        faltas.append(f"situação da matrícula «{m.get('situacao')}» fora da tabela do manual")

    municipio = casa.municipios.get(chave(m.get("cidade")))
    if municipio is None:
        faltas.append(f"município «{m.get('cidade') or 'vazio'}» sem código IBGE configurado")
    cep = re.sub(r"\D", "", str(m.get("cep") or ""))
    denominacao = " ".join(str(m.get("logradouro") or "").split())
    sem_nome = not denominacao or re.search(r"\bsem denomina", chave(denominacao))

    # CAR e SNCR: coluna da ficha, complemento ou um valor só no teor.
    no_teor = codigos_no_teor(ato.get("teor"), *textos_da_matricula)
    car = comp_ato.get("car") or car_canonico(m.get("car"))
    if not car and len(no_teor["car"]) == 1:
        car = next(iter(no_teor["car"]))
        avisos.append("CAR lido do teor")
    elif not car and len(no_teor["car"]) > 1:
        faltas.append(f"o teor traz {len(no_teor['car'])} CAR diferentes; dizer qual é o do imóvel")
        precisa["ato"].add("car")
    if not car:
        if not no_teor["car"]:
            faltas.append("CAR não consta (o Mapa exige no rural com ato novo)")
            precisa["ato"].add("car")
    sncr = comp_ato.get("cod_sncr") or sncr_canonico(m.get("incra"))
    if not sncr and len(no_teor["cod_sncr"]) == 1:
        sncr = next(iter(no_teor["cod_sncr"]))
        avisos.append("código SNCR lido do teor")
    elif not sncr and len(no_teor["cod_sncr"]) > 1:
        faltas.append(f"o teor traz {len(no_teor['cod_sncr'])} códigos SNCR diferentes; dizer qual é o do imóvel")
        precisa["ato"].add("cod_sncr")
    if not sncr and not no_teor["cod_sncr"]:
        faltas.append("código do imóvel no SNCR não consta (o schema exige no rural com ato novo)")
        precisa["ato"].add("cod_sncr")
    cib = comp_ato.get("cib") or (re.sub(r"[^0-9A-Za-z]", "", str(m.get("nirf") or "")) or None)
    if cib and len(cib) != 8:
        cib = None
    if not cib:
        avisos.append("CIB/NIRF não consta: vai vazio (o manual o pede; o Mapa aceita)")
    ccir = comp_ato.get("ccir") or (re.sub(r"\D", "", str(m.get("ccir") or "")) or None)
    if ccir and len(ccir) != 11:
        ccir = None  # O campo da ficha às vezes guarda o código SNCR (13 dígitos) no lugar do CCIR.
    sigef = str(m.get("sigef") or "").strip()
    certificacao = comp_ato.get("certificacao_incra", bool(sigef))
    codigo_incra = comp_ato.get("codigo_incra") or (re.sub(r"[^0-9A-Za-z]", "", sigef) or None)
    if certificacao and not (codigo_incra and re.fullmatch(r"\d{14}|[0-9A-Za-z]{32}", codigo_incra)):
        faltas.append("imóvel certificado sem o código SIGEF/SNCI no formato do Mapa")
    metros = API.area_em_metros(m.get("area_valor"), m.get("area_unidade"))
    area = {"valor": round(metros / 10_000, 4), "unidade": HECTARE} if metros else None
    if area is None:
        avisos.append("área não lida da ficha: vai vazia")

    item: dict[str, Any] = {
        "tipo_imovel": RURAL,
        "contexto_rural": CONTEXTO_PADRAO,
        "motivo_envio": MOTIVO_NOVO_ATO,
        "decisao_jud": False,
        "georreferenciamento": bool(comp_ato.get("georreferenciamento", certificacao)),
        "certificacao_incra": bool(certificacao),
        "codigo_incra": codigo_incra if certificacao else None,
        "imovel_possui_nome": not sem_nome,
        "nome_imovel": None if sem_nome else denominacao[:100],
        "tipo_matricula_transcricao": MATRICULA,
        "numero_matricula": numero,
        "data_matricula": data_matricula,
        "cnm": cnm,
        "situacao": situacao,
        "protocolo_prenotacao": _protocolo(ato),
        "data_protocolo_prenotacao": comp_ato.get("data_protocolo_prenotacao"),
        "tipo_ato": REGISTRO if str(ato.get("tipo") or "").upper().startswith("R") else AVERBACAO,
        "numero_ato": numero_do_ato(str(ato.get("tipo") or ""), ato.get("numero") or 0),
        "ato": classe.ato,
        "data_ato": data_ato,
        "ccir": ccir,
        "cod_sncr": sncr,
        "cib": cib,
        "car": car,
        "area_terreno_total": area,
        "dados_imovel": [{
            "logradouro": denominacao[:150] or None,
            "complemento": (str(m.get("complemento_endereco") or "").strip() or None),
            "cep": cep if len(cep) == 8 else None,
            "cod_ibge_municipio": municipio,
            "uf": casa.uf_codigo,
        }],
    }
    if classe.ato == TRANSMISSAO:
        item["alteracao_titularidade"] = classe.alteracao_titularidade
        item["valor_transacao"] = comp_ato.get("valor_transacao")
        item["valor_imposto"] = comp_ato.get("valor_imposto")
        if item["valor_transacao"] is None or item["valor_imposto"] is None:
            avisos.append("valor da transação ou do imposto não consta: vai vazio (o manual o pede; o Mapa aceita)")
    if classe.ato == ALTERACAO_DO_IMOVEL:
        item["alteracao_imovel"] = classe.alteracao_imovel
    item["dados_pessoa"] = _partes_do_ato(classe, partes, donos, data_ato, comp_partes, faltas, avisos, precisa)
    precisa["partes"] = {k: v for k, v in precisa["partes"].items() if v}

    if faltas:
        return Resultado(None, faltas, avisos, precisa)
    erros = conferir_itens([item])
    if erros:
        return Resultado(None, erros, avisos, precisa)
    return Resultado(item, [], avisos, precisa)


def _protocolo(ato: Mapping[str, Any]) -> int | None:
    for campo in ("protocolo", "prenotacao"):
        d = re.sub(r"\D", "", str(ato.get(campo) or ""))
        if d and len(d) <= 10 and int(d) > 0:
            return int(d)
    return None


# ------------------------------------------------------------------ as regras do Mapa e o arquivo


def _data_existe(texto: Any) -> bool:
    return _data_br(texto) is not None or not isinstance(texto, str) or not re.fullmatch(r"\d{2}/\d{2}/\d{4}", texto)


def regras_do_mapa(itens: list[Mapping[str, Any]]) -> list[str]:
    """As regras do Anexo IV que o schema não cobre: as de registro (as da importação) e as do wizard."""
    erros: list[str] = []
    for i, item in enumerate(itens):
        rotulo = f"imóvel {i + 1} (matrícula {item.get('numero_matricula')}, {item.get('numero_ato')})"
        pessoas = [p for p in item.get("dados_pessoa") or [] if isinstance(p, dict)]
        vistos: dict[str, str] = {}
        for p in pessoas:
            doc = re.sub(r"[^0-9A-Za-z]", "", str(p.get("cpf_cnpj") or "")).upper()
            if not doc:
                continue
            nome = chave(p.get("nome_completo"))
            if doc in vistos and vistos[doc] != nome:
                erros.append(f"{rotulo}: o mesmo CPF/CNPJ com outro nome")
            vistos.setdefault(doc, nome)
            if p.get("estado_civil") in CASADO_OU_UNIAO and p.get("regime_bens") in (None, ""):
                erros.append(f"{rotulo}: regime de bens obrigatório para casado ou união estável")
            for campo in ("data_inicio_rel_juridica", "data_fim_rel_juridica"):
                if not _data_existe(p.get(campo)):
                    erros.append(f"{rotulo}: {campo} não existe no calendário")
        simplificado = item.get("decisao_jud") is True or item.get("ato") == ABERTURA_DE_OFICIO
        if (item.get("tipo_imovel") == RURAL and item.get("motivo_envio") == MOTIVO_NOVO_ATO and not simplificado
                and not str(item.get("car") or "").strip()):
            erros.append(f"{rotulo}: CAR obrigatório para imóvel rural com ato novo")
        if item.get("imovel_possui_nome") is True and not str(item.get("nome_imovel") or "").strip():
            erros.append(f"{rotulo}: nome do imóvel obrigatório quando imovel_possui_nome é verdadeiro")
        for campo in ("data_matricula", "data_transcricao", "data_protocolo_prenotacao", "data_ato"):
            if not _data_existe(item.get(campo)):
                erros.append(f"{rotulo}: {campo} não existe no calendário")
        incra = str(item.get("codigo_incra") or "")
        if incra and not re.fullmatch(r"\d{14}|[0-9A-Za-z]{32}", re.sub(r"[^0-9A-Za-z]", "", incra)):
            erros.append(f"{rotulo}: código INCRA com 14 números (SNCI) ou 32 letras e números (SIGEF)")
    return erros


def conferir_itens(itens: list[dict]) -> list[str]:
    """Cada item pelo schema do seu tipo (como o validador oficial faz) e pelas regras do Mapa."""
    erros: list[str] = []
    for i, item in enumerate(itens):
        tipo = SCHEMA.RURAL if item.get("tipo_imovel") == RURAL else SCHEMA.URBANO
        no = SCHEMA.schema(tipo)["properties"]["imoveis"]["items"]
        erros.extend(f"imóvel {i + 1}: {e}" for e in SCHEMA.erros(item, no, "/imoveis/0"))
    return erros + regras_do_mapa(itens)


class ArquivoInvalido(ValueError):
    """O arquivo não sai: algum item contraria o leiaute ou as regras do Mapa."""


def documento(itens: list[dict], casa: Serventia) -> dict:
    return {"version": VERSAO, "cns": casa.cns, "imoveis": itens}


def conferir_documento(doc: Mapping[str, Any]) -> list[str]:
    """O arquivo inteiro: raiz pelo schema (a raiz é a mesma nos dois) e cada item pelo do seu tipo."""
    raiz = dict(SCHEMA.schema(SCHEMA.URBANO))
    raiz["properties"] = dict(raiz["properties"])
    raiz["properties"]["imoveis"] = {k: v for k, v in raiz["properties"]["imoveis"].items() if k != "items"}
    erros = SCHEMA.erros(doc, raiz)
    itens = doc.get("imoveis") if isinstance(doc, Mapping) else None
    if isinstance(itens, list):
        erros += conferir_itens(itens)
    return erros


def arquivo_json(itens: list[dict], casa: Serventia) -> bytes:
    """O arquivo, em UTF-8 sem BOM. Recusa o arquivo inteiro se algo contrariar o leiaute."""
    if not itens:
        raise ArquivoInvalido("Não há ato para o arquivo: o leiaute pede ao menos um imóvel. "
                              "Mês sem ato se declara no Mapa, e não com arquivo vazio.")
    doc = documento(itens, casa)
    erros = conferir_documento(doc)
    if erros:
        raise ArquivoInvalido("; ".join(erros[:5]))
    return (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()
