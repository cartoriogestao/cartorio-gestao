"""A COBRANÇA POR VOZ — quem se chama, quando e com que palavras. SÓ CALCULA.

    «vamos criar um programa de reprodução de áudio no cartório [...] vai cobrar com
     voz os escreventes para fazerem as coisas que aparecem pendentes nos avisos do
     sistema»                                          — o titular, 22/12/2026

QUATRO PEDAÇOS
    voz_cobranca    a regra (este): configuração, rodadas, limites e o texto da fala;
    voz_pendencias  lê o banco, pelas MESMAS funções que desenham a tela;
    voz_audio       transforma texto em som. É o único que conhece o Windows;
    voz_programa    junta os três a cada minuto e guarda o registro.

O QUE A VOZ DIZ — E O QUE NÃO DIZ
    Diz o primeiro nome do escrevente, o tipo da pendência e a quantidade. O som pode
    ser ouvido por quem está no balcão: não sai nome de parte, CPF, protocolo nem o
    TÍTULO do aviso da gerência, que é texto livre. `Pendencia` não tem campo para
    nada disso, de propósito: o que não chega aqui não se fala.

QUANDO FALA (desenho aceito pelo titular em 22/12/2026)
    - uma rodada por hora dentro do horário, com UMA fala por pessoa, que junta tudo;
    - no fim do expediente, uma rodada só do caixa que ficou aberto: ele só vira aviso
      nessa hora, e a rodada seguinte já cairia fora do horário;
    - o aviso «Imediata» da gerência não espera a rodada: fala e repete a cada 20 min;
    - a mesma pendência, no máximo três vezes por dia para a mesma pessoa.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field, fields
from datetime import date, datetime, timedelta
from typing import Any, Iterable

import wa_horario as HOR
from comunicacao import primeiro_nome

ENSAIO, VOZ = "ENSAIO", "VOZ"
MODOS = (ENSAIO, VOZ)

GERENCIA, TAREFAS, CAIXA = "gerencia", "tarefas", "caixa"
GRATUIDADE, ONR, SELOS = "gratuidade", "onr", "selos"
#: Na ordem em que se falam, com o que cada um diz: (singular, plural, é feminino).
TIPOS: dict[str, tuple[str, str, bool]] = {
    GERENCIA: ("aviso da gerência", "avisos da gerência", False),
    TAREFAS: ("tarefa vencida ou crítica", "tarefas vencidas ou críticas", True),
    CAIXA: ("caixa ainda aberto", "caixas ainda abertos", False),
    GRATUIDADE: ("comprovante de gratuidade atrasado", "comprovantes de gratuidade atrasados", False),
    ONR: ("pedido do ONR parado", "pedidos do ONR parados", False),
    SELOS: ("selo sem pagamento no caixa", "selos sem pagamento no caixa", False),
}

#: A rodada que passou há mais que isto não se recupera: quem ligou o computador às
#: 8h50 começa na das 9h30, e não com a das 8h30 atrasada.
TOLERANCIA = timedelta(minutes=15)

_NUMEROS = ("zero", "um", "dois", "três", "quatro", "cinco", "seis", "sete", "oito", "nove", "dez",
            "onze", "doze", "treze", "quatorze", "quinze", "dezesseis", "dezessete", "dezoito",
            "dezenove", "vinte")


class VozErro(ValueError):
    """O que impede a fala, em frase pronta para quem lê o registro."""


# ------------------------------------------------------------ a configuração

@dataclass(frozen=True)
class Config:
    """O `config.json` da pasta `voz_cobranca`. NASCE EM ENSAIO: escreve o que falaria
    e não toca som, até alguém trocar `modo` para VOZ."""
    modo: str = ENSAIO
    horario: str = "seg-sex 08:30-14:10"
    intervalo_minutos: int = 60
    intervalo_imediata_minutos: int = 20
    maximo_por_dia: int = 3
    papeis: tuple[str, ...] = ("USER", "MANAGER")
    avisos: tuple[str, ...] = tuple(TIPOS)
    falar_nome: bool = True
    chamar_de: dict[str, str] = field(default_factory=dict)   # login -> como se chama em voz alta
    nao_chamar: tuple[str, ...] = ()                          # logins
    voz: str = ""                   # pedaço do nome da voz; vazio = a primeira em português do Brasil
    saida: str = ""                 # pedaço do nome da caixa de som; vazio = a padrão do Windows
    volume: int = 80                # 0 a 100
    velocidade: int = 0             # -10 a 10

    @property
    def regra(self) -> dict[int, list[tuple[int, int]]]:
        return HOR.ler(self.horario)


_LIMITES = {"intervalo_minutos": (5, 720), "intervalo_imediata_minutos": (5, 720),
            "maximo_por_dia": (1, 20), "volume": (0, 100), "velocidade": (-10, 10)}
_LISTAS = ("papeis", "avisos", "nao_chamar")


def ler_config(texto: str) -> Config:
    """O texto do `config.json` conferido campo a campo. O erro diz o campo: a
    configuração torta CALA a voz, em vez de falar com um padrão que ninguém escolheu."""
    try:
        dados = json.loads(texto)
    except ValueError as erro:
        raise VozErro(f"O config.json não se lê: {erro}") from erro
    if not isinstance(dados, dict):
        raise VozErro("O config.json tem de ser um objeto, entre chaves.")
    padrao = {f.name: getattr(Config(), f.name) for f in fields(Config)}
    if sobra := sorted(set(dados) - set(padrao)):
        raise VozErro(f"Campo desconhecido no config.json: {', '.join(sobra)}.")
    for nome, valor in dados.items():
        if nome in _LISTAS:
            if not isinstance(valor, list) or not all(isinstance(v, str) for v in valor):
                raise VozErro(f"«{nome}» tem de ser uma lista de textos.")
            dados[nome] = tuple(v.strip() for v in valor)
        elif type(valor) is not type(padrao[nome]):
            raise VozErro(f"«{nome}» está com o tipo errado (o padrão é {padrao[nome]!r}).")
    for nome, (menor, maior) in _LIMITES.items():
        if nome in dados and not menor <= dados[nome] <= maior:
            raise VozErro(f"«{nome}» vai de {menor} a {maior}.")
    if not all(isinstance(v, str) for v in dados.get("chamar_de", {}).values()):
        raise VozErro("«chamar_de» liga cada login a um texto.")
    cfg = Config(**dados)
    if cfg.modo not in MODOS:
        raise VozErro("«modo» é ENSAIO ou VOZ.")
    if estranhos := sorted(set(cfg.avisos) - set(TIPOS)):
        raise VozErro(f"Aviso desconhecido: {', '.join(estranhos)}. Os que existem: {', '.join(TIPOS)}.")
    try:
        if not cfg.regra:
            raise VozErro("«horario» está vazio (ex.: seg-sex 08:30-14:10).")
    except HOR.HorarioErro as erro:
        raise VozErro(f"«horario»: {erro}") from erro
    return cfg


def texto_da_config(cfg: Config) -> str:
    return json.dumps({f.name: getattr(cfg, f.name) for f in fields(Config)},
                      ensure_ascii=False, indent=2) + "\n"


# ------------------------------------------------------------- quem deve o quê

@dataclass(frozen=True)
class Pendencia:
    """Uma pendência como a voz a conhece: tipo e número, sem texto nenhum do caso.

    `chave` é o que se conta no limite do dia: o aviso da gerência se conta um a um
    («gerencia:12»); os outros, por tipo, porque a tela também só os mostra somados."""
    tipo: str
    quantos: int
    chave: str
    imediata: bool = False


@dataclass(frozen=True)
class Pessoa:
    id: int
    login: str
    chamada: str                       # como se chama em voz alta
    pendencias: tuple[Pendencia, ...] = ()


def nomes_de_chamada(nomes: dict[int, str]) -> dict[int, str]:
    """{id: nome completo} → o primeiro nome; quem tem xará leva também o último."""
    primeiros = {i: primeiro_nome(n) for i, n in nomes.items()}
    vezes = Counter(p.casefold() for p in primeiros.values())
    saida = {}
    for i, nome in nomes.items():
        partes = nome.split()
        xara = vezes[primeiros[i].casefold()] > 1 and len(partes) > 1
        saida[i] = f"{primeiros[i]} {partes[-1].title()}" if xara else primeiros[i]
    return saida


# ------------------------------------------------------------------ as rodadas

@dataclass(frozen=True)
class Rodada:
    chave: str                         # quando devia sair; é o que o registro guarda
    so_caixa: bool = False


def rodada_da_vez(cfg: Config, agora: datetime, fim_do_expediente: tuple[int, int]) -> Rodada | None:
    """A rodada que está na hora, ou None. Quem chama confere se ela já saiu."""
    zero = datetime.combine(agora.date(), datetime.min.time())
    faixas = cfg.regra.get(agora.weekday(), [])
    comuns = {m for ini, fim in faixas for m in range(ini, fim, cfg.intervalo_minutos)}
    caixa = fim_do_expediente[0] * 60 + fim_do_expediente[1]
    todas = comuns | ({caixa} if any(ini <= caixa < fim for ini, fim in faixas) else set())
    passadas = [m for m in todas if zero + timedelta(minutes=m) <= agora]
    if not passadas or not HOR.aberto(cfg.regra, agora):
        return None
    minuto = max(passadas)
    quando = zero + timedelta(minutes=minuto)
    if agora - quando > TOLERANCIA:
        return None
    return Rodada(quando.isoformat(timespec="minutes"), so_caixa=minuto not in comuns)


def eh_feriado(dia: date, locais: set[date]) -> bool:
    from ri_schema import feriados_nacionais
    return dia in locais or dia in feriados_nacionais(dia.year)


@dataclass(frozen=True)
class Fala:
    texto: str
    pessoas: tuple[tuple[int, tuple[str, ...]], ...]      # (id, chaves cobradas)


def escolher(pessoas: Iterable[Pessoa], ditas: Iterable[tuple[int, str, datetime, bool]],
             agora: datetime, cfg: Config, rodada: Rodada | None) -> list[tuple[Pessoa, list[Pendencia]]]:
    """Quem se chama agora, e por quê. `ditas` são as tentativas de hoje: (pessoa, chave,
    quando, saiu som). A que falhou não gasta o limite, mas segura o intervalo — sem isso a
    caixa de som desligada seria tentada a cada minuto."""
    vezes: Counter = Counter()
    ultima: dict[tuple[int, str], datetime] = {}
    for pessoa_id, chave, quando, saiu in ditas:
        vezes[pessoa_id, chave] += int(saiu)
        ultima[pessoa_id, chave] = max(quando, ultima.get((pessoa_id, chave), quando))
    espera = timedelta(minutes=cfg.intervalo_imediata_minutos)

    def cabe(p: Pessoa, x: Pendencia) -> bool:
        if x.tipo not in cfg.avisos or x.quantos < 1 or vezes[p.id, x.chave] >= cfg.maximo_por_dia:
            return False
        if x.imediata:
            antes = ultima.get((p.id, x.chave))
            return antes is None or agora - antes >= espera
        return rodada is not None and (not rodada.so_caixa or x.tipo == CAIXA)

    saida = []
    for p in sorted(pessoas, key=lambda p: (p.chamada.casefold(), p.id)):
        if devidas := [x for x in p.pendencias if cabe(p, x)]:
            saida.append((p, devidas))
    return saida


# -------------------------------------------------------------------- as palavras

def por_extenso(n: int, feminino: bool = False) -> str:
    if feminino and n in (1, 2):
        return ("uma", "duas")[n - 1]
    return _NUMEROS[n] if 0 <= n < len(_NUMEROS) else str(n)


def _lista(partes: list[str]) -> str:
    return partes[0] if len(partes) == 1 else f"{', '.join(partes[:-1])} e {partes[-1]}"


def _o_que(pendencias: Iterable[Pendencia]) -> str:
    soma: Counter = Counter()
    for x in pendencias:
        soma[x.tipo] += x.quantos
    return _lista([f"{por_extenso(soma[t], fem)} {um if soma[t] == 1 else varios}"
                   for t, (um, varios, fem) in TIPOS.items() if soma[t]])


def redigir(escolhidas: list[tuple[Pessoa, list[Pendencia]]], cfg: Config) -> list[Fala]:
    """As falas, prontas. Sem `falar_nome` (caixa de som perto do balcão), uma só, para a
    equipe, com a soma: ninguém é apontado."""
    if not escolhidas:
        return []
    cobradas = [(p.id, tuple(x.chave for x in xs)) for p, xs in escolhidas]
    if not cfg.falar_nome:
        tudo = _o_que(x for _, xs in escolhidas for x in xs)
        return [Fala(f"Atenção, equipe: {tudo}. Cada um confira os seus avisos no sistema.", tuple(cobradas))]
    return [Fala(f"Atenção, {p.chamada}: {_o_que(xs)}. Veja no sistema.", (cobrada,))
            for (p, xs), cobrada in zip(escolhidas, cobradas)]
