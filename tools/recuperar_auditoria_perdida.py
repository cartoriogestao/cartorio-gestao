"""Recupera, da saída das rotinas da central, a auditoria que o banco ocupado recusou.

Até a C005 (22/12/2026) a linha que não entrava em 800 ms virava só a frase
«AUDITORIA NAO GRAVADA (...)», guardada em `au_execucoes.detalhe_tecnico`. Esta
ferramenta lê essas frases e monta, com o que elas dizem e com o que o ato gravou,
a linha que faltou. O que entra traz a marca `gravacao_posterior` em `details`, com a
hora em que entrou e a origem; a corrente de hash não se mexe (`auditoria_pendente`).

    --banco CAMINHO     o cartorio_gestao.sqlite3 da pasta de dados
    --desde AAAA-MM-DD  rodadas desde este dia (padrão: 2026-12-01)
    --execucao ID,ID    só estas rodadas
    --confirmar N       GRAVA, e só se forem exatamente N as linhas a gravar

SEM `--confirmar` SÓ MOSTRA: abre o banco só para ler. Gravar depende do «pode» do
titular. Pode rodar de novo: a linha recuperada não entra duas vezes, nem a que já
existe na auditoria (mesma ação e entidade, dentro da rodada).

O QUE NÃO SE INVENTA
  - o nome de quem agiu: a frase chega com os acentos quebrados; o nome sai da
    auditoria da própria casa, e só se um único nome servir;
  - a hora: é a que o ato gravou na tabela dele; sem ela, vale o fim da rodada, e a
    marca diz `hora_aproximada`;
  - o detalhe que veio cortado do log entra com `detalhe_incompleto`;
  - a frase que não se lê inteira fica de fora, e a ferramenta diz qual.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import auditoria_pendente as AP  # noqa: E402
import banco_pg  # noqa: E402
from bd_nativo import banco as abrir_banco  # noqa: E402

MOTIVO = "lançamento posterior: a linha não entrou na hora (banco ocupado)"

#: Onde cada ato guardou a sua hora. `dp_despesas` não guarda a da conciliação.
HORA_DO_ATO = {
    "pt_avisos": "criado_em",
    "pt_cra_consultas": "pedida_em",
    "pt_remessas": "recebida_em",
    "pt_cra_custas_envios": "enviado_em",
}

_FRASE = re.compile(
    r"AUDITORIA NAO GRAVADA \(\w+\): .*? user=(?P<usuario>.*?) agente=(?P<agente>.*?) "
    r"a_mando_de=(?P<mando>.*?) acao=(?P<acao>\S+) (?P<tipo>\S+)#(?P<id>\S+) (?P<detalhe>.*)$")
_QUEBRADO = "\ufffd"


def _vazio(texto: str) -> str | None:
    return None if texto in ("", "None") else texto


def _padrao(texto: str) -> str:
    """O texto com acento quebrado como padrão de LIKE: cada quebra é uma letra."""
    seguro = re.sub(r"([\\%_])", r"\\\1", texto)
    return seguro.replace(_QUEBRADO, "_")


def _quem(bd, usuario: str | None, agente: str | None, quando: str) -> dict:
    """{"username", "agente", "a_mando_de"} como a casa os grava, ou ValueError."""
    if _QUEBRADO not in (usuario or "") + (agente or "") and agente is None:
        return {"username": usuario, "agente": None, "a_mando_de": None}
    filtro = ("coalesce(username_snapshot,'') LIKE %s AND coalesce(agente,'') LIKE %s")
    args = (_padrao(usuario or ""), _padrao(agente or ""))
    nomes = bd.ler(f"SELECT DISTINCT username_snapshot, agente FROM audit_logs WHERE {filtro}", args)
    if len(nomes) != 1:
        raise ValueError(f"{len(nomes)} nomes na auditoria servem para quem agiu")
    # O mandante da linha mais próxima do mesmo agente, para «PELO_RESPONSAVEL».
    vizinha = bd.um(
        f"""(SELECT a_mando_de, 0 AS depois FROM audit_logs
              WHERE {filtro} AND a_mando_de IS NOT NULL AND ts <= %s ORDER BY ts DESC LIMIT 1)
            UNION ALL
            (SELECT a_mando_de, 1 FROM audit_logs
              WHERE {filtro} AND a_mando_de IS NOT NULL AND ts > %s ORDER BY ts LIMIT 1)
            ORDER BY depois LIMIT 1""", (*args, quando, *args, quando))
    return {"username": nomes[0]["username_snapshot"], "agente": nomes[0]["agente"],
            "a_mando_de": vizinha["a_mando_de"] if vizinha else None}


def _hora(bd, tipo: str, ident: int, rodada: dict) -> tuple[str, dict]:
    """A hora do fato e o que a marca diz dela."""
    inicio, fim = str(rodada["iniciada_em"])[:19], str(rodada["terminada_em"] or rodada["iniciada_em"])[:19]
    coluna = HORA_DO_ATO.get(tipo)
    if coluna and bd.tem_tabela(tipo) and bd.tem_coluna(tipo, coluna):
        valor = str(bd.valor(f"SELECT {coluna} FROM {tipo} WHERE id = %s", (ident,)) or "")[:19]
        if len(valor) == 19 and inicio <= valor <= fim:
            return valor, {"hora_do_fato": f"{tipo}.{coluna}"}
    return fim, {"hora_do_fato": f"fim da rodada (de {inicio} a {fim})", "hora_aproximada": True}


def _cortado(valor) -> bool:
    """`centrais_log.sanitizar` corta o texto em 500 e a lista em 50."""
    if isinstance(valor, dict):
        return any(_cortado(v) for v in valor.values())
    if isinstance(valor, list):
        return len(valor) >= 50 or any(_cortado(v) for v in valor)
    return isinstance(valor, str) and len(valor) > 500 and valor.endswith("…")


def _montar(bd, rodada: dict, n: int, frase: str) -> dict:
    """A pendência de uma frase, com `situacao` GRAVAR, JA_EXISTE ou RECUSADA. Só lê."""
    p = {"id": f"au_execucoes-{rodada['id']}-{n}", "motivo": MOTIVO, "rodada": rodada["id"]}
    m = _FRASE.search(frase)
    if not m:
        return {**p, "situacao": "RECUSADA", "porque": "a frase não chegou inteira"}
    p["acao"], p["tipo"] = m["acao"], _vazio(m["tipo"])
    p["entidade"] = _vazio(m["id"])
    try:
        detalhe = None if m["detalhe"].strip() == "None" else json.loads(m["detalhe"])
        ident = None if p["entidade"] is None else int(p["entidade"])
        ts, extras = _hora(bd, p["tipo"] or "", ident, rodada)
        quem = _quem(bd, _vazio(m["usuario"]), _vazio(m["agente"]), ts)
        mando = _vazio(m["mando"])
        if mando in (None, "PELO_RESPONSAVEL") or _QUEBRADO in mando:
            if mando and not quem["a_mando_de"]:
                raise ValueError("não sei a mando de quem")
            mando = quem["a_mando_de"] if mando else None
    except ValueError as erro:
        return {**p, "situacao": "RECUSADA", "porque": str(erro)[:200]}
    usuario_id = (bd.valor("SELECT id FROM users WHERE username = %s", (quem["username"],))
                  if quem["agente"] is None else None)
    if _cortado(detalhe):
        extras["detalhe_incompleto"] = True
    p["extras"] = {**extras, "origem": f"au_execucoes {rodada['id']}, linha {n}"}
    p["fato"] = {
        "ts": ts, "user_id": usuario_id, "username": quem["username"], "action": p["acao"],
        "entity_type": p["tipo"], "entity_id": ident,
        "details": None if detalhe is None else json.dumps(detalhe, ensure_ascii=False),
        "ip_address": None, "agente": quem["agente"], "a_mando_de": mando}
    # A folga é da auditoria gravada logo depois do fim marcado da rodada.
    ate = (datetime.fromisoformat(str(rodada["terminada_em"] or rodada["iniciada_em"])[:19])
           + timedelta(minutes=5)).isoformat(timespec="seconds")
    ja = bd.valor(
        """SELECT min(id) FROM audit_logs
            WHERE action = %s AND entity_type IS NOT DISTINCT FROM %s
              AND entity_id IS NOT DISTINCT FROM %s::bigint
              AND (ts BETWEEN %s AND %s)""",
        (p["acao"], p["tipo"], ident, str(rodada["iniciada_em"])[:19], ate))
    return {**p, "situacao": "JA_EXISTE" if ja else "GRAVAR",
            "porque": f"audit_logs {ja}" if ja else ""}


def planejar(con, *, desde: str, execucoes: list[int] | None = None) -> list[dict]:
    """O que se gravaria, do fato mais antigo ao mais novo. Só LÊ."""
    bd = abrir_banco(con)
    plano = []
    for rodada in bd.ler(
            """SELECT id, iniciada_em, terminada_em, detalhe_tecnico FROM au_execucoes
                WHERE iniciada_em >= %s AND strpos(detalhe_tecnico, 'AUDITORIA NAO GRAVADA') > 0
                ORDER BY id""", (desde,)):
        if execucoes and int(rodada["id"]) not in execucoes:
            continue
        frases = [x for x in rodada["detalhe_tecnico"].splitlines() if "AUDITORIA NAO GRAVADA" in x]
        plano += [_montar(bd, rodada, n, frase) for n, frase in enumerate(frases, 1)]
    return sorted(plano, key=lambda p: (p.get("fato", {}).get("ts", ""), p["rodada"], p["id"]))


def aplicar(con, *, desde: str, execucoes: list[int] | None, esperadas: int) -> int:
    """Grava as linhas do plano, todas ou nenhuma. ESCREVE; quem chama confirma.

    O plano se refaz com a trava do banco na mão: o que vale é o que está no
    banco agora, e não o que o ensaio viu."""
    bd = abrir_banco(con)
    bd._escrita()
    a_gravar = [p for p in planejar(con, desde=desde, execucoes=execucoes) if p["situacao"] == "GRAVAR"]
    if len(a_gravar) != esperadas:
        raise SystemExit(f"São {len(a_gravar)} linha(s) a gravar, e não {esperadas}. Nada foi gravado.")
    return sum(AP.gravar(bd, p, extras=p["extras"]) == AP.GRAVADA for p in a_gravar)


def mostrar(plano: list[dict]) -> None:
    for p in plano:
        print(f"{p['situacao']:9} {p['id']}  {p.get('acao', '?')} {p.get('tipo')}#{p.get('entidade')}"
              + (f"  ({p['porque']})" if p["porque"] else ""))
        if p["situacao"] == "GRAVAR":
            f = p["fato"]
            print(f"          ts={f['ts']} usuario={f['username']} agente={f['agente']} "
                  f"a_mando_de={f['a_mando_de']}")
            print(f"          details={f['details']}")
            print(f"          marca={json.dumps(p['extras'], ensure_ascii=False)}")


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, OSError):
        pass
    ap = argparse.ArgumentParser(description="Recupera a auditoria perdida das rotinas da central.")
    ap.add_argument("--banco", required=True)
    ap.add_argument("--desde", default="2026-12-01")
    ap.add_argument("--execucao", default="")
    ap.add_argument("--confirmar", type=int, metavar="N")
    a = ap.parse_args(argv)
    caminho = Path(a.banco)
    if not caminho.is_file():
        print(f"Não achei o banco em {caminho}. Nada foi feito.")
        return 2
    execucoes = [int(x) for x in a.execucao.split(",") if x.strip()] or None
    con = banco_pg.conectar(f"file:{caminho.as_posix()}?mode=ro", uri=True)
    try:
        plano = planejar(con, desde=a.desde, execucoes=execucoes)
    finally:
        con.close()
    mostrar(plano)
    n = sum(p["situacao"] == "GRAVAR" for p in plano)
    print(f"\n{n} linha(s) a gravar; "
          f"{sum(p['situacao'] == 'JA_EXISTE' for p in plano)} já na auditoria; "
          f"{sum(p['situacao'] == 'RECUSADA' for p in plano)} recusada(s).")
    if a.confirmar is None:
        print(f"ENSAIO: nada foi gravado. Com o «pode» do titular, repita com --confirmar {n}.")
        return 0
    if banco_pg._reserva():
        print("Este é o servidor reserva, que só lê. Nada foi gravado.")
        return 2
    import automacao
    db = automacao.database_leve(caminho)
    import contingencia
    if contingencia.ativo(db):
        print("Contingência: quem grava é a reserva. Nada foi gravado.")
        return 2
    with db.transaction() as con:
        gravadas = aplicar(con, desde=a.desde, execucoes=execucoes, esperadas=a.confirmar)
    print(f"GRAVADO: {gravadas} linha(s), com a marca «{AP.CHAVE_DA_MARCA}».")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
