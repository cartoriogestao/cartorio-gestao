"""O cadastro fictício da matrícula que recebe registro de transmissão nos testes.

Desde 04/12/2026 o registro de transmissão só se lavra com o cadastro que a DOI e a
CTP pedem (`ri_ctp.faltas_do_cadastro`). Os testes que lavram um R e medem outra coisa
(selo, minuta, correção, busca) completam a ficha com isto. Tudo inventado.
"""
from __future__ import annotations

CADASTRO_RURAL = {"rural_urbano": "RURAL", "cidade": "CIDADE EXEMPLO", "uf": "MA",
                  "incra": "0000000000000", "descricao_perimetro": "GLEBA EXEMPLO",
                  "area_valor": "10,0000", "area_unidade": "ha"}


def completar_cadastro(con, matricula_id: int) -> None:
    """Preenche, com o cadastro rural fictício, só o que a ficha deixou em branco.

    O que o teste já gravou (a cidade do formulário, por exemplo) fica. Não faz commit.
    """
    sets = ", ".join(f"{k}=COALESCE(NULLIF({k}, ''), ?)" for k in CADASTRO_RURAL)
    con.execute(
        f"UPDATE ri_matriculas SET {sets} WHERE id=?",
        (*CADASTRO_RURAL.values(), int(matricula_id)))
