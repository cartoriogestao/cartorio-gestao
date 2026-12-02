"""INCLUI UM ASSENTO DO LIVRO DE PAPEL, dizendo quem fez e a mando de quem.

POR QUE EXISTE
    Um agente que grava assento antigo direto no banco deixava o número «6» no
    lugar do nome, escrevia a própria linha da auditoria e não dizia quem
    mandou (D15 do compliance, 01/12/2026). Aqui ele passa pela função da casa,
    `rc_acervo_lote.incluir_avulso`: sem lavrar, sem selo, sem mexer na
    numeração, com as recusas dela (livro e termo repetidos, papel inválido).

COMO SE USA
    python tools/rcpn_incluir_do_papel.py --arquivo caso.json \\
        --conta agente --pedido-por login_da_pessoa --agente "Nome do agente"

    Sem `--confirmar` é PRÉVIA: grava numa transação que é desfeita e mostra o
    resultado. Com `--confirmar` grava de verdade.

    O JSON: `especie` (NASCIMENTO, CASAMENTO ou OBITO), `livro`, `folha`,
    `termo`, `nome` e, se houver, `extras`, `pessoas` e `atos_a_margem` (lista
    de {tipo: AVERBACAO|ANOTACAO, teor, data_ato, natureza}).

    A `--conta` tem de ser de robô, com responsável cadastrado: robô com a conta
    de uma pessoa é proibido (docs/IDENTIDADE_DOS_ROBOS.md). Quem mandou é
    declarado pelo agente, e não provado por este programa.

O QUE NÃO FAZ
    Não altera nem completa assento que já existe, não lavra, não sela, não
    grava casamento religioso e não lê o papel.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import banco_pg  # noqa: E402
import rc_acervo_lote as ACLOTE  # noqa: E402
from bd_nativo import banco as abrir_banco  # noqa: E402

CAMPOS_DO_ARQUIVO = frozenset({"especie", "livro", "folha", "termo", "nome", "extras",
                               "pessoas", "atos_a_margem"})


class PedidoError(ValueError):
    pass


def ler_pedido(caminho: Path) -> dict:
    """O pedido do arquivo, conferido: campo desconhecido é recusa. Só lê."""
    try:
        pedido = json.loads(Path(caminho).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as erro:
        raise PedidoError(f"Não li o arquivo do pedido: {erro}") from None
    if not isinstance(pedido, dict):
        raise PedidoError("O pedido precisa ser um objeto JSON.")
    estranhos = set(pedido) - CAMPOS_DO_ARQUIVO
    if estranhos:
        raise PedidoError("Campo desconhecido no pedido: " + ", ".join(sorted(estranhos)))
    extras = pedido.get("extras") or {}
    if not isinstance(extras, dict):
        raise PedidoError("«extras» precisa ser um objeto.")
    sobra = set(extras) - (ACLOTE.CAMPOS_DO_AVULSO - {"nome"})
    if sobra:
        raise PedidoError("Campo de «extras» que a inclusão não grava: "
                          + ", ".join(sorted(sobra)))
    return pedido


def conta_do_robo(bd, login: str) -> int:
    u = bd.um("SELECT id, active, eh_robo FROM users WHERE username=%s",
              (str(login or "").strip(),))
    if not u or not u["active"] or not u["eh_robo"]:
        raise PedidoError("A --conta precisa ser de robô, ativa: agente não usa "
                          "conta de pessoa.")
    return int(u["id"])


def incluir(con, pedido: dict, *, conta: str, pedido_por: str, agente: str,
            agora: str) -> dict:
    """Chama a função da casa. ESCREVE na transação de quem chama."""
    if not str(agente or "").strip():
        raise PedidoError("Diga o nome do agente (--agente).")
    if not str(pedido_por or "").strip():
        raise PedidoError("Diga o login de quem pediu (--pedido-por).")
    return ACLOTE.incluir_avulso(
        con, especie=pedido.get("especie"), livro=pedido.get("livro"),
        folha=pedido.get("folha"), termo=pedido.get("termo"),
        nome=pedido.get("nome"), usuario_id=conta_do_robo(abrir_banco(con), conta),
        agora=agora, extras=pedido.get("extras"), pessoas=pedido.get("pessoas"),
        atos_a_margem=pedido.get("atos_a_margem"), pedido_por=pedido_por,
        agente=agente)


def _desfazer(con) -> None:
    try:
        if con is not None:
            con.rollback()
    except Exception:  # noqa: BLE001 — a conexão pode já ter caído
        pass


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--arquivo", required=True, type=Path)
    p.add_argument("--conta", required=True, help="login da conta de robô")
    p.add_argument("--pedido-por", required=True, help="login da pessoa que pediu")
    p.add_argument("--agente", required=True, help="nome do agente")
    p.add_argument("--banco",
                   default=r"C:\ProgramData\CartorioGestao\cartorio_gestao.sqlite3")
    p.add_argument("--confirmar", action="store_true",
                   help="grava. Sem isto, só mostra a prévia.")
    a = p.parse_args(argv)
    con = None
    try:
        con = banco_pg.conectar(str(a.banco))
        r = incluir(con, ler_pedido(a.arquivo), conta=a.conta, pedido_por=a.pedido_por,
                    agente=a.agente, agora=datetime.now().isoformat(timespec="seconds"))
        if a.confirmar:
            con.commit()
        else:
            con.rollback()
    except (PedidoError, ACLOTE.LoteError) as erro:
        _desfazer(con)
        print(f"RECUSADO: {erro}")
        return 2
    except Exception as erro:  # noqa: BLE001
        # A mensagem do banco traz o que se ia gravar, inclusive o nome da
        # parte: só o tipo do erro aparece.
        _desfazer(con)
        print(f"ERRO ({type(erro).__name__}): gravação não confirmada. Confira na ficha "
              "antes de repetir.")
        return 1
    finally:
        if con is not None:
            con.close()
    print(f"{'GRAVADO' if a.confirmar else 'PRÉVIA (nada gravado)'}: Livro {r['livro']}, "
          f"folha {r['folha']}, termo {r['numero']}; autor {r['quem']}; "
          f"atos à margem: {r['atos_a_margem']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
