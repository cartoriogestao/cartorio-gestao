"""Os canais eletrônicos oficiais que o atendimento do WhatsApp pode indicar.

    «canais CRC, ONR, ON-RTDPJ, e-Notariado e CENPROT com passo a passo, ou a
     opção de esperar o atendente» — o titular, 02/12/2026

POR QUE UM MÓDULO, E NÃO O MANUAL
    O manual (`wa_manual`) é o texto da casa, que o oficial aprova na tela; até lá a
    IA não o usa. Os canais não são da casa: são as centrais nacionais criadas por
    lei e pelo CNJ (Lei 14.382/2022 e Provimento CNJ 139/2023 para o SERP e os
    operadores; Provimento CNJ 100/2020 para o e-Notariado; Lei 9.492/1997, art.
    41-A, para a central do protesto). O titular mandou que a IA os ofereça, então
    eles vão na instrução fixa desde já, com o mesmo cuidado do manual.

O QUE A IA FAZ COM ELES
    Quando o que a pessoa quer se resolve pela internet, a IA oferece as duas
    saídas: o passo a passo do canal, ou deixar o pedido com o escrevente e
    esperar o atendimento. A pessoa escolhe. Endereço de site só destes: nenhum
    outro link sai da IA (golpe com boleto e Pix falso é comum).

OS ENDEREÇOS
    Os domínios são os mesmos que as integrações do sistema já usam (`crc_*`,
    `onr_*`, `onrcpn_*`, `eprotocolo*`, `cenprot_*`, `centrais_trava_sandbox`).
    Para a pessoa vai só o endereço de entrada do site, sem caminho interno: o menu
    dos sites muda, a entrada não.
"""
from __future__ import annotations

from typing import NamedTuple


class Canal(NamedTuple):
    sigla: str
    nome: str
    site: str
    serve_para: str
    passos: tuple[str, ...]
    cuidado: str = ""


CANAIS: tuple[Canal, ...] = (
    Canal(
        "CRC", "Central do Registro Civil", "registrocivil.org.br",
        "segunda via de certidão de nascimento, casamento ou óbito de qualquer cartório "
        "do Brasil, em PDF ou impressa",
        ("Entrar em registrocivil.org.br e escolher o tipo de certidão.",
         "Informar o nome de quem está no registro, a data, a cidade e, se souber, o "
         "cartório.",
         "Pagar pelo próprio site e escolher como receber: arquivo digital ou certidão "
         "impressa."),
        "a certidão digital vale como a de papel quando é usada no meio eletrônico"),
    Canal(
        "ONR", "Registro de Imóveis Eletrônico (ONR)", "registradores.onr.org.br",
        "certidão da matrícula (inteiro teor, ônus e ações), pesquisa de imóveis pelo CPF "
        "ou CNPJ e envio de título eletrônico para registro",
        ("Entrar em registradores.onr.org.br e acessar com a conta gov.br.",
         "Escolher o serviço (certidão digital, pesquisa ou protocolo eletrônico), o "
         "estado, a cidade e o cartório.",
         "Informar o número da matrícula ou o CPF do dono, pagar e baixar quando ficar "
         "pronto."),
        "título enviado por aqui ganha a prioridade quando é protocolado no cartório"),
    Canal(
        "ON-RTDPJ", "Central de Títulos e Documentos (ON-RTDPJ)", "rtdbrasil.org.br",
        "registro de contrato ou documento eletrônico, notificação extrajudicial "
        "eletrônica e certidões de Títulos e Documentos",
        ("Entrar em rtdbrasil.org.br e fazer o cadastro, ou acessar com a conta gov.br.",
         "Escolher o serviço e o cartório, e enviar o documento em PDF assinado "
         "eletronicamente.",
         "Pagar pelo próprio site e acompanhar por lá até o registro ou a entrega."),
        "empresa se registra na Junta Comercial; associação, fundação e sociedade "
        "simples, no Registro Civil de Pessoas Jurídicas desta serventia"),
    Canal(
        "e-Notariado", "e-Notariado", "e-notariado.org.br",
        "certificado digital notarizado gratuito e atos de notas por videoconferência "
        "(procuração, escritura, divórcio e inventário consensuais, entre outros)",
        ("Entrar em e-notariado.org.br e pedir o certificado digital notarizado: é "
         "gratuito e sai numa chamada de vídeo com um cartório de notas, com documento "
         "de identidade com foto.",
         "Com o certificado no celular, pedir o ato ao cartório de notas e marcar a "
         "videoconferência.",
         "Na videoconferência o tabelião confere a vontade de cada um, e todos assinam "
         "pelo aplicativo."),
        "se esta serventia faz o ato por videoconferência, quem confirma é o escrevente"),
    Canal(
        "CENPROT", "Central Nacional de Protesto (CENPROT)", "pesquisaprotesto.com.br",
        "consulta gratuita de protesto pelo CPF ou CNPJ; certidão e cancelamento com "
        "anuência eletrônica pela Central, em site.cenprotnacional.org.br",
        ("Para saber se há protesto: entrar em pesquisaprotesto.com.br e informar o CPF "
         "ou o CNPJ. É gratuito e mostra em que cartório está.",
         "Para cancelar: pagar a dívida a quem cobrou e pedir ao credor a anuência "
         "eletrônica, que ele manda pela Central.",
         "Com a anuência lançada, pedir o cancelamento em site.cenprotnacional.org.br e "
         "pagar as custas do cancelamento por lá."),
        "o cartório não cobra por boleto ou Pix mandado por mensagem: na dúvida, confirme "
        "com o escrevente antes de pagar"),
)

SITES = frozenset(c.site for c in CANAIS) | {"site.cenprotnacional.org.br"}


def para_o_modelo() -> str:
    """O bloco dos canais como vai na instrução fixa. Só calcula; sempre o mesmo."""
    blocos = []
    for c in CANAIS:
        linhas = [f"{c.sigla} — {c.nome} — {c.site}", f"Serve para: {c.serve_para}."]
        linhas += [f"- {p}" for p in c.passos]
        if c.cuidado:
            linhas.append(f"Atenção: {c.cuidado}.")
        blocos.append("\n".join(linhas))
    return "\n\n".join(blocos)
