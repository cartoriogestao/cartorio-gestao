"""PARA ONDE VAI CADA REGRA DO GESTOR — a checklist, a tarefa do escrevente ou o compliance.

    «limpar o checklist do dia e deixar apenas tarefas que podem ser feitas pela
    TI ou por admin. Checklist do dia nao serve para pratica de atos do
    cartorio, nem para atos materiais que necessitam estar fisicamente no
    cartorio. [...] As tarefas dos escreventes devem ficar no campo de
    processos com tarefas para resolverem. [...] A aba projetos serve para
    projetos maiores» — o oficial, 25/11/2026 (G007)

    «minha ideia para o modulo de conformidade e projetos eh conseguir
    delimitar exatamente o que precisa ser acompanhado e regularizado no dia a
    dia [...] sem lidar com debito passado, que cabe ao agente de compliance e
    tarefas aos escreventes» — o oficial, 25/11/2026 (G007, segunda ordem)

OS QUATRO LUGARES
    TI_ADMIN    a Checklist do dia (`gestor_checklist`). O que a TI ou o
                administrador resolvem em lote, por mudança no sistema, por IA
                ou por rotina geral: as cargas das centrais em dia (SIRC, CRC,
                CENSEC, DOI, CTP, IBGE, óbitos, ONR), cópia de segurança, robô
                parado, conciliação do selo com o TJ, decisão do oficial, visto
                no caixa, regra que mede errado.
    ESCREVENTE  a tarefa no processo (Processos e Malote). A prática do ato, a
                retificação, a digitalização, o que pede livro, papel, balcão ou
                dinheiro contado, e a conferência física. O gestor já abre uma
                tarefa por regra e setor (`gestor_rotina.sincronizar_tarefas`);
                a checklist só diz quantos saíram dela e onde está a tarefa.
    COMPLIANCE  o débito passado: o acervo de antes do corte, a carga inicial
                numa central, a decisão sobre o acervo inteiro. Quem acompanha é
                o agente de compliance; não é rotina do dia a dia, e por isso
                também não vai a Projetos (que só guarda o que destrava a
                rotina). Até a segunda ordem do G007 este destino se chamava
                PROJETO.
    AVISO       a rotina que o sistema faz sozinho (A006, 26/11/2026: o CNIB).
                O achado não entra na lista: a faixa das cadeias automáticas
                (`cadeias_automaticas`) avisa a TI, o gestor e o administrador
                quando um elo para, e com tudo funcionando ninguém confere à mão.

UMA TABELA SÓ, E ELA NÃO MEXE NA COR
    `DESTINO` é o único lugar que diz o destino de uma regra. Ele muda o que a
    checklist LISTA, e só: o semáforo (`conformidade.medir`) continua contando
    todos os achados abertos, de qualquer destino. Ninguém pinta área de verde
    tirando achado da lista.

REGRA QUE A TABELA NÃO CONHECE FICA NA CHECKLIST
    Regra nova sem destino aparece na checklist (TI_ADMIN), para a TI ver e
    classificar — sumir com ela seria esconder o que ninguém decidiu. O teste
    (`tests/test_gestor_destino.py`) cobra que toda regra com rótulo no gestor
    esteja aqui.

TODA REGRA DE ESCREVENTE VIRA TAREFA («pode» do titular, 25/11/2026)
    Treze regras de escrevente estavam em `gestor_rotina.REGRAS_SEM_TAREFA` por
    ordens anteriores (06/10, 13/10 e 18/11/2026: só vira tarefa o que pode dar
    responsabilidade civil): a digitalização, o caixa do balcão, o PDF e o
    rascunho das Notas, o Livro de Pagamentos do Protesto, três do RCPN e dois
    livros do RTD/PJ. Fora da checklist e sem tarefa, ninguém as veria. O
    titular mandou tirá-las de lá (P1 do G007), e o teste cobra que nenhuma
    regra de escrevente volte a `REGRAS_SEM_TAREFA` calada.

AVISO NÃO VIRA TAREFA — SÓ O QUE PEDE ATO (S012, ordem do titular de 04/12/2026)
    «Quero uma revisão e baixa de tudo que não é efetivamente uma tarefa
    necessária. Avisos e possíveis falhas futuras caso alguma conduta vá errado
    [...] e várias tarefas que a própria IA poderia resolver não deveriam estar
    lá» — o titular, 04/12/2026. O que fica de fora não volta a
    `REGRAS_SEM_TAREFA` (o teste acima continua valendo): é um conceito próprio,
    `abre_tarefa`, que olha a regra E a gravidade do grupo. Um grupo (regra,
    setor) só vira tarefa se:
      a) a regra é de ESCREVENTE, ou é de TI_ADMIN e está em
         `REGRAS_TI_ADMIN_COM_TAREFA` (a gratuidade indeferida, que tem prazo
         de recurso, e o caixa com ponto, por decisão do titular de
         30/11/2026); e
      b) algum achado do grupo pede ato (`GRAVIDADES_DE_ATO`: CRITICO, VENCIDO,
         PRAZO ou NAO_MEDIU). O grupo só com ATENCAO é aviso — salvo em
         `REGRAS_EM_QUE_ATENCAO_PEDE_ATO` (o caixa com ponto só sai ATENCAO).
    E `REGRAS_DE_AVISO` nunca vira tarefa, por grave que seja: é a possível
    falha futura cujo defeito de origem é pego antes, na revisão (o rascunho
    das Notas com data de quinzena da CENSEC já fechada é pego na lavratura).
    O resto de TI_ADMIN (infraestrutura, conciliação, cópia de segurança, a
    regra que a tabela não conhece) fica na Checklist do dia, que é onde a TI
    vê. A conferência continua medindo e gravando tudo em `ge_achados`, e a
    cor não muda: só a tarefa deixa de existir.

SÓ CALCULA
    Nada aqui grava. `tarefas_do_gestor` só lê `tasks`.
"""
from __future__ import annotations

from bd_nativo import banco

TI_ADMIN, ESCREVENTE, COMPLIANCE = "TI_ADMIN", "ESCREVENTE", "COMPLIANCE"
#: A006 (26/11/2026): a rotina que o sistema faz sozinho. O achado não entra na
#: lista; quem avisa é a faixa das cadeias automáticas (`cadeias_automaticas`),
#: e só quando um elo para.
AVISO = "AVISO"
DESTINOS = (TI_ADMIN, ESCREVENTE, COMPLIANCE, AVISO)
ROTULO_DO_DESTINO = {
    TI_ADMIN: "TI e administração (checklist do dia)",
    ESCREVENTE: "Escreventes (tarefa no processo)",
    COMPLIANCE: "Débito passado (agente de compliance)",
    AVISO: "Rotina automática (aviso na tela quando para)",
}

#: Os motivos que se repetem, para a tabela caber na tela.
_CARGA = "carga ou comunicação a central: envio em lote pela TI ou por agente"
_INFRA = "infraestrutura, robô ou configuração do sistema"
_CONCILIA = "conciliação do selo com o TJ: em lote, pelo administrador"
_DECIDE = "decisão do oficial"
_CONTROLE = "controle do que já passou: medir e corrigir a regra, sem ato a praticar"
_ATO = "prática ou correção do ato, por quem lavrou"
_LIVRO = "livro, folha ou termo: precisa estar no cartório"
_CAIXA = "dinheiro contado no balcão: quem fechou o caixa"
_DIGI = "digitalização: só quem está no cartório (ordem de 25/11/2026)"
_TEXTO = "texto do ato lavrado: retificação por quem qualifica"
_PASSIVO = "débito passado (acervo de antes do corte ou carga inicial): agente de compliance"
_AUTOMATICA = ("rotina automática: a faixa avisa a TI, o gestor e o administrador quando um "
               "elo para (A006)")

#: A TABELA: regra → (destino, motivo). Uma linha por regra do gestor.
DESTINO: dict[str, tuple[str, str]] = {
    # ---- as centrais e as cargas (ordem de 13/10/2026: centralizadas por agentes)
    "SIRC": (TI_ADMIN, _CARGA),
    "SIRC_CANCELAMENTO": (TI_ADMIN, _CARGA),
    "SIRC_SEM_MOVIMENTO": (TI_ADMIN, _CARGA),     # T069: mês sem movimento (§ 3º)
    "CRC": (TI_ADMIN, _CARGA),
    "FUNAI": (TI_ADMIN, _CARGA),
    "IBGE": (TI_ADMIN, _CARGA),
    "OBITO_MENSAL": (TI_ADMIN, _CARGA),
    # RC017 (06/12/2026): comunicações do RCPN que não tinham cobrança. Aviso no
    # despacho e na checklist, sem tarefa (ordem de 04/12/2026).
    "SIRC_ALTERACAO_ACERVO": (TI_ADMIN, _CARGA),
    "RCPN_AVERIGUACAO_REMESSA": (TI_ADMIN, "comunicação a órgão (remessa ao juiz): aviso "
                                           "no despacho e na checklist, sem tarefa"),
    "RCPN_ALTERACAO_PRENOME": (TI_ADMIN, "comunicação a órgão (RG, CPF, TSE, PF): aviso "
                                         "no despacho e na checklist, sem tarefa"),
    "CENSEC": (TI_ADMIN, _CARGA),
    "CENSEC_AUTOMATICO": (TI_ADMIN, _CARGA),
    "RCDUV": (TI_ADMIN, _CARGA),
    "DOI": (TI_ADMIN, _CARGA),
    # A028 (04/12/2026): o lançamento é da rotina do agente; o achado só existe
    # quando ela falha, e quem resolve é o oficial (o login do Auditus é dele).
    "AUDITUS": (TI_ADMIN, "lançamento no Auditus que a rotina do agente não fez: "
                          "login do oficial"),
    "CARGAS_RCPN_AGENTE_PARADO": (TI_ADMIN, _INFRA),
    "CARGAS_RCPN_DECISAO": (TI_ADMIN, _DECIDE),
    "CARGAS_RCPN_FALTA": (TI_ADMIN, "dado que falta para montar a carga: completar em lote"),
    "CARGAS_RCPN_INVALIDA": (TI_ADMIN, _CARGA),
    "CARGAS_RCPN_PRONTA": (TI_ADMIN, _CARGA),
    "ONR_AGENTE_PARADO": (TI_ADMIN, _INFRA),
    "ONR_CREDENCIAL": (TI_ADMIN, _DECIDE),
    "ONR_ENVIO_DESLIGADO": (TI_ADMIN, _DECIDE),
    "ONR_ENVIO_FALHOU": (TI_ADMIN, _CARGA),
    "ONR_FILA_PARADA": (TI_ADMIN, _CARGA),
    "ONR_IMAGEM_PROBLEMA": (TI_ADMIN, _CARGA),
    "ONR_INDICADOR_INCOMPLETO": (TI_ADMIN, "dado da matrícula para o Indicador Real: IA ou lote"),
    "ONR_INDICADOR_RECUSADO": (TI_ADMIN, _CARGA),
    "ONR_IPS_NAO_LEVOU": (TI_ADMIN, _CARGA),
    "ONR_PAINEL_DIVERGENCIA": (TI_ADMIN, _CARGA),
    "ONR_PAINEL_OBRIGACAO": (TI_ADMIN, _DECIDE),
    "ONR_PAINEL_PENDENCIA": (TI_ADMIN, _CARGA),
    "ONR_PASTA": (TI_ADMIN, _INFRA),
    "RTDPJ_CENTRAL_NAO_LIDA": (TI_ADMIN, _INFRA),
    # ---- infraestrutura, robôs e o próprio sistema
    "BACKUP": (TI_ADMIN, _INFRA),
    "DISCO": (TI_ADMIN, _INFRA),
    "PASTA_DO_BANCO": (TI_ADMIN, _INFRA),
    "DADO_DE_TESTE": (TI_ADMIN, _INFRA),
    "CNIB_PARADO": (AVISO, _AUTOMATICA),
    "CORRENTE_RI": (TI_ADMIN, _INFRA),
    "IDENTIDADE_DOS_ROBOS": (TI_ADMIN, _INFRA),
    "RCPN_AGENTE_PARADO": (TI_ADMIN, _INFRA),
    "PROTESTO_CRA": (TI_ADMIN, _INFRA),
    "PROTESTO_PASTA_CRA": (TI_ADMIN, _INFRA),
    "PROTESTO_MODELO_DO_TERMO": (TI_ADMIN, "modelo do termo: mudança no sistema, com o oficial"),
    "RTDPJ_REGISTRO_REPETIDO": (TI_ADMIN, "dado repetido na base: correção em lote"),
    "RTDPJ_CORRIGIDO": (TI_ADMIN, "revisar o que o agente corrigiu sozinho"),
    "ATO_POR_FORA": (TI_ADMIN, "trilha do sistema: apurar quem lavrou por fora"),
    "SELO_ORFAO": (TI_ADMIN, _CONCILIA),
    # ---- selo, fundos e caixa — o que se faz pela tela, em lote
    "SELO_CANCELADO_LOCAL": (TI_ADMIN, _CONCILIA),
    "SELO_TOTAL_DIVERGE_DO_COBRADO": (TI_ADMIN, _CONCILIA),
    "SELO_RETIFICADOR_PENDENTE": (TI_ADMIN, _CONCILIA),
    "CREDITO_SELO_CANCELADO": (TI_ADMIN, _CAIXA),
    "FISCAL_CANCELADO_SO_NO_SISTEMA": (TI_ADMIN, _CONCILIA),
    "FISCAL_ISENCAO_DIVERGENTE": (TI_ADMIN, _CONCILIA),
    "FISCAL_ISENTOS_DO_DIA": (TI_ADMIN, _CONCILIA),
    "FISCAL_PORTAL_SEM_RESPOSTA": (TI_ADMIN, _CONCILIA),
    "FISCAL_SELO_FORA_DO_PORTAL": (TI_ADMIN, _CONCILIA),
    "FISCAL_VALOR_DIVERGENTE": (TI_ADMIN, _CONCILIA),
    "FISCAL_SELOS_FORA_DO_SISTEMA": (TI_ADMIN, _CONCILIA),
    "FISCAL_GRATUIDADE_EM_ANALISE": (TI_ADMIN, "acompanhar a análise do TJ"),
    "FISCAL_GRATUIDADE_SEM_MOTIVO": (TI_ADMIN, _CONCILIA),
    "FISCAL_GRATUIDADE_INDEFERIDA": (TI_ADMIN, _DECIDE + ": recorrer ou recolher"),
    "CAIXA_PRONTO_PARA_VISTO": (TI_ADMIN, "visto do oficial no caixa fechado"),
    "CAIXA_COM_PONTOS": (TI_ADMIN, "visto do oficial no caixa fechado"),
    "FECHAMENTO_DO_MES": (TI_ADMIN, "fechamento do mês: selos × caixa, pelo administrador"),
    "REPASSE_DE_TERCEIRO": (TI_ADMIN, "saldo de repasse da CRC: recarregar é decisão do oficial"),
    "PLD_COAF": (TI_ADMIN, _DECIDE + " (sigiloso)"),
    "RTDPJ_SEM_PAGAMENTO": (TI_ADMIN, "cobrança e dinheiro da casa: administrador"),
    "PROTESTO_CRA_A_RECEBER": (TI_ADMIN, "dinheiro que a CRA deve à casa: o oficial ou o "
                               "gerente cobram a Central e dão a baixa"),
    # ---- o que já passou do prazo e não tem ato a praticar: controle
    "PROTESTO_FORA_DO_TRIDUO": (TI_ADMIN, _CONTROLE),
    "PROTESTO_INTIMACAO_TARDIA": (TI_ADMIN, _CONTROLE),
    "PROTESTO_PROTOCOLO_TARDIO": (TI_ADMIN, _CONTROLE),
    "PROTESTO_RETORNO_TARDIO": (TI_ADMIN, _CONTROLE),
    # «Só o DP trava» (o titular, 02/12/2026): a AD aberta é aviso, sem ato a
    # praticar até o devedor pagar as custas.
    "PROTESTO_AUTORIZACAO_DE_DESISTENCIA": (
        TI_ADMIN, "acompanhar: a desistência autorizada depende de o devedor pagar "
                  "as custas (Lei 9.492/1997, art. 16); não trava o título"),
    "PROTESTO_FORA_DO_SISTEMA": (TI_ADMIN, "processo de trabalho fora do sistema: administrador"),
    # ---- COMPLIANCE: o débito passado
    "ONR_ACERVO_DECISAO": (COMPLIANCE, _PASSIVO),
    "ONR_CARGA_INICIAL": (COMPLIANCE, _PASSIVO),
    "PROTESTO_ANTES_DO_CORTE": (COMPLIANCE, _PASSIVO),
    # ---- ESCREVENTE: digitalização
    "DIGITALIZACAO_DA_FICHA": (ESCREVENTE, _DIGI),
    "DIGITALIZACAO_ATRASADA": (ESCREVENTE, _DIGI),
    # ---- ESCREVENTE: caixa do balcão
    "CAIXA_DO_DIA_ABERTO": (ESCREVENTE, _CAIXA),
    "CAIXA_ABERTO": (ESCREVENTE, _CAIXA),
    "CAIXA_DIFERENCA": (ESCREVENTE, _CAIXA),
    # ---- ESCREVENTE: o ato, o texto e o livro
    "ATO_SEM_SELO": (ESCREVENTE, _ATO),
    "FISCAL_CANCELADO_NO_PORTAL": (ESCREVENTE, "selo novo no ato vivo: por quem lavrou"),
    "NUMERACAO": (ESCREVENTE, _LIVRO),
    "DOCUMENTO_INVALIDO": (ESCREVENTE, _ATO),
    "TEXTO_CONTRA_CADASTRO": (ESCREVENTE, _TEXTO),
    "LEITURA_DO_TEXTO": (ESCREVENTE, _TEXTO),
    "MODELO_NAO_PREENCHIDO": (ESCREVENTE, _TEXTO),
    "REVISAO_DO_AGENTE": (ESCREVENTE, _TEXTO),
    "MINUTA_EM_FICHA_ENCERRADA": (ESCREVENTE, _ATO),
    "PRENOTACAO_VENCIDA": (ESCREVENTE, _ATO),
    "PRENOTACAO_A_VENCER": (ESCREVENTE, _ATO),
    "REGISTRO_SEM_CNIB": (ESCREVENTE, _ATO),
    "REGISTRO_SEM_PRENOTACAO": (ESCREVENTE, _LIVRO),
    # Notas
    "NOTAS_ANOTACAO": (ESCREVENTE, _ATO),
    "NOTAS_CENSEC": (ESCREVENTE, "cadastro do ato que a carga recusaria: por quem lavrou"),
    "NOTAS_IMOVEL": (ESCREVENTE, _ATO),
    "NOTAS_LIVRO": (ESCREVENTE, _LIVRO),
    "NOTAS_MINUTA": (ESCREVENTE, _ATO),
    "NOTAS_PDF": (ESCREVENTE, "PDF assinado do ato: papel e assinatura no cartório"),
    "NOTAS_PDF_30_DIAS": (ESCREVENTE, "PDF assinado do ato: papel e assinatura no cartório"),
    "NOTAS_RASCUNHO": (ESCREVENTE, "rascunho: quem lavra decide se completa ou apaga"),
    "NOTAS_RASCUNHO_QUINZENA_FECHADA": (ESCREVENTE, _ATO),
    # Protesto
    "PROTESTO_ATO_SEM_SELO": (ESCREVENTE, _ATO),
    "PROTESTO_CERTIDAO_NEGATIVA_INDEVIDA": (ESCREVENTE, _ATO),
    "PROTESTO_DESISTENCIA_SEM_BAIXA": (ESCREVENTE, _ATO),
    "PROTESTO_DESISTENCIA_DA_FICHA": (ESCREVENTE, _ATO),
    "PROTESTO_DOCUMENTO_DO_DEVEDOR": (ESCREVENTE, _ATO),
    "PROTESTO_EDITAL_SEM_DILIGENCIA": (ESCREVENTE, _ATO),
    "PROTESTO_INDEVIDO": (ESCREVENTE, "levantar o caso; o oficial decide cada um"),
    "PROTESTO_PAGAMENTO_SEM_LIVRO": (ESCREVENTE, _LIVRO),
    "PROTESTO_REMESSA_SEM_CONFIRMACAO": (ESCREVENTE, _ATO),
    "PROTESTO_SEM_RESPOSTA": (ESCREVENTE, _ATO),
    "PROTESTO_SUSTACAO_REVOGADA": (ESCREVENTE, _ATO),
    "PROTESTO_TITULO_PARADO": (ESCREVENTE, _ATO),
    # Registro Civil
    "RCPN_ANOTACAO": (ESCREVENTE, "anotação e comunicação do art. 367: ato do registrador"),
    "RCPN_ANOTACAO_DE_CANCELADO": (ESCREVENTE, _ATO),
    "RCPN_DADOS_A_CONFERIR": (ESCREVENTE, "conferir o assento contra o livro: no cartório"),
    "RCPN_DADOS_CONTRADITORIOS": (ESCREVENTE, _ATO),
    "RCPN_DADO_COMPLEMENTAR": (ESCREVENTE, "conferir o assento contra o livro: no cartório"),
    "RCPN_DADO_OBRIGATORIO": (ESCREVENTE, _ATO),
    "RCPN_DUPLICIDADE": (ESCREVENTE, _ATO),
    "RCPN_FOLHA_SEGURANCA": (ESCREVENTE, "folha de segurança: estoque físico no cartório"),
    "RCPN_HABILITACAO": (ESCREVENTE, _ATO),
    "RCPN_INACABADO": (ESCREVENTE, _ATO),
    "RCPN_PEDIDO_CENTRAL": (ESCREVENTE, "certidão pedida pela central: ato a praticar"),
    "RCPN_RETIFICACAO": (ESCREVENTE, _ATO),
    "RCPN_SEM_TERMO": (ESCREVENTE, _LIVRO),
    "RCPN_TERMO_ALTERADO": (ESCREVENTE, _ATO),
    # RTD e PJ
    "RTDPJ_CENTRAL_PENDENTE": (ESCREVENTE, "pedido da central: ato a praticar"),
    "RTDPJ_CERTIDAO_SEM_SELO": (ESCREVENTE, _ATO),
    "RTDPJ_ENCERRAMENTO_DIARIO": (ESCREVENTE, _LIVRO),
    "RTDPJ_LIVRO": (ESCREVENTE, _LIVRO),
    "RTDPJ_SELO_DA_ETIQUETA": (ESCREVENTE, _ATO),
    "RTDPJ_TITULO_ATENDIDO": (ESCREVENTE, _ATO),
    "RTDPJ_TITULO_PARADO": (ESCREVENTE, _ATO),
}


def destino(regra: str | None) -> str:
    """O destino de uma regra. A que a tabela não conhece fica na checklist."""
    return DESTINO.get(str(regra or "").upper(), (TI_ADMIN, ""))[0]


def motivo(regra: str | None) -> str:
    """Por que a regra vai para onde vai. Vazio para a regra não classificada."""
    return DESTINO.get(str(regra or "").upper(), (TI_ADMIN, ""))[1]


# --------------------------------------------- o aviso não vira tarefa (S012)

#: As gravidades que pedem ato (`gestor_conferencia.GRAVIDADES` menos ATENCAO).
#: Grupo só com ATENCAO é aviso: a conferência mede, a checklist e o relatório
#: mostram, e ninguém recebe tarefa por isso (ordem do titular, 04/12/2026).
GRAVIDADES_DE_ATO = frozenset({"CRITICO", "VENCIDO", "PRAZO", "NAO_MEDIU"})

#: As regras de TI_ADMIN que ainda viram tarefa:
#:   - FISCAL_GRATUIDADE_INDEFERIDA: decisão do oficial COM PRAZO, que não pode
#:     esperar alguém abrir a checklist (recorrer ou recolher; setor Gestão);
#:   - CAIXA_COM_PONTOS: decisão do titular de 30/11/2026 — sem a revisão
#:     manual do caixa, a tarefa é justamente o aviso de problema que ele pediu
#:     («quero receber aviso só se aparecer algum problema da verificação
#:     automática»). O S012 não desfaz essa decisão sem ele.
REGRAS_TI_ADMIN_COM_TAREFA = frozenset({"FISCAL_GRATUIDADE_INDEFERIDA", "CAIXA_COM_PONTOS"})

#: As regras em que ATENCAO já pede ato. A verificação do caixa só grava
#: CAIXA_COM_PONTOS como ATENCAO (`gestor_conferencia`), e o caixa que fecha
#: não gera achado: todo achado dela é o problema que o titular quer ver como
#: tarefa (30/11/2026). Sem isto, o critério b a calaria.
REGRAS_EM_QUE_ATENCAO_PEDE_ATO = frozenset({"CAIXA_COM_PONTOS"})

#: As regras que são só aviso, por graves que sejam (S012, 04/12/2026): a
#: possível falha futura cujo defeito de origem é pego antes, na revisão.
#: O rascunho das Notas com data de quinzena da CENSEC já fechada não é ato
#: errado — é rascunho parado; a data é conferida pela revisão antes da
#: lavratura. A conferência continua medindo-o.
REGRAS_DE_AVISO = frozenset({"NOTAS_RASCUNHO_QUINZENA_FECHADA"})

#: A nota de quem fecha a tarefa que virou aviso. Não diz «não há mais
#: pendência»: a pendência pode continuar, medida pela conferência. A de
#: `REGRAS_DE_AVISO` diz também onde o defeito é pego (`nota_do_aviso`).
NOTA_DO_AVISO = ("Fechada por ordem do titular (04/12/2026): é aviso, não tarefa — a "
                 "conferência continua medindo isto (achados, tela da Checklist do dia e "
                 "relatório).")
NOTA_DA_REGRA_DE_AVISO = NOTA_DO_AVISO + " O defeito de origem é pego antes, na revisão."


def nota_do_aviso(regra: str | None) -> str:
    """A nota verdadeira de quem fecha a tarefa que virou aviso."""
    return (NOTA_DA_REGRA_DE_AVISO if str(regra or "").upper() in REGRAS_DE_AVISO
            else NOTA_DO_AVISO)


def regra_com_tarefa(regra: str | None) -> bool:
    """A regra PODE virar tarefa? (o critério a do S012). Só calcula.

    ESCREVENTE pode; TI_ADMIN só a de `REGRAS_TI_ADMIN_COM_TAREFA`; COMPLIANCE,
    AVISO e `REGRAS_DE_AVISO` nunca. A regra que a tabela não conhece é
    TI_ADMIN: fica na checklist, sem tarefa.
    """
    r = str(regra or "").upper()
    if r in REGRAS_DE_AVISO:
        return False
    d = destino(r)
    return d == ESCREVENTE or (d == TI_ADMIN and r in REGRAS_TI_ADMIN_COM_TAREFA)


def pede_ato(gravidades) -> bool:
    """Algum achado do grupo pede ato? (o critério b do S012). Só ATENCAO é aviso."""
    return any(str(g or "").upper() in GRAVIDADES_DE_ATO for g in gravidades)


def abre_tarefa(regra: str | None, gravidades) -> bool:
    """O grupo (regra, setor) com estas gravidades abre ou mantém tarefa? Só calcula.

    `gestor_rotina.sincronizar_tarefas` pergunta isto a cada grupo, depois de
    tirar `REGRAS_SEM_TAREFA` (as ordens antigas continuam valendo). O que
    responde não é aviso: não abre, não reabre, e a aberta fecha com
    `nota_do_aviso`. Em `REGRAS_EM_QUE_ATENCAO_PEDE_ATO`, todo achado pede ato.
    """
    gravidades = list(gravidades)
    if str(regra or "").upper() in REGRAS_EM_QUE_ATENCAO_PEDE_ATO:
        return regra_com_tarefa(regra) and bool(gravidades)
    return regra_com_tarefa(regra) and pede_ato(gravidades)


def tarefas_do_gestor(con) -> dict[str, list[dict]]:
    """As tarefas ABERTAS que o gestor mantém, por regra: {regra: [{id, setor}]}. SÓ LÊ.

    A referência da tarefa é `GESTOR:<regra>:<setor ou PESSOA:n>`
    (`gestor_rotina.sincronizar_tarefas`).
    """
    saida: dict[str, list[dict]] = {}
    for r in banco(con).ler(
            """SELECT id, source_ref FROM tasks
                WHERE source_type = 'GESTOR' AND status NOT IN ('CONCLUIDA', 'CANCELADA')
                ORDER BY id"""):
        partes = str(r["source_ref"] or "").split(":", 2)
        if len(partes) < 3 or partes[0] != "GESTOR":
            continue
        saida.setdefault(partes[1], []).append({"id": r["id"], "setor": partes[2]})
    return saida


def fora_da_checklist(achados: dict[str, list[dict]],
                      tarefas: dict[str, list[dict]] | None,
                      rotulos: dict[str, str] | None = None) -> dict[str, list[dict]]:
    """O que saiu da checklist, por destino e regra, com a tarefa que o leva. Só calcula.

    `achados` é o de `gestor_checklist.achados_por_area` (cada achado com
    `destino`). Devolve `{ESCREVENTE: [...], COMPLIANCE: [...], AVISO: [...]}`, uma linha por
    regra e área: quantos, quantos fazem a cor, e as tarefas abertas da regra
    (`tarefas=None` quer dizer «não deu para ler as tarefas», e a linha diz
    isso em vez de «sem tarefa»).

    `aviso` (S012, 04/12/2026) diz que a linha é aviso e não vai virar tarefa
    (`abre_tarefa` com as gravidades da linha): a tela diz «aviso, sem tarefa»
    em vez de «a tarefa nasce na próxima rodada», que seria promessa falsa.
    """
    rotulos = rotulos or {}
    linhas: dict[tuple[str, str, str], dict] = {}
    for area, lista in achados.items():
        for a in lista:
            d = a.get("destino") or destino(a["regra"])
            if d == TI_ADMIN:
                continue
            chave = (d, a["regra"], area)
            linha = linhas.setdefault(chave, {
                "regra": a["regra"], "area": area,
                "rotulo": rotulos.get(a["regra"], a["regra"]), "motivo": motivo(a["regra"]),
                "n": 0, "fazem_a_cor": 0, "gravidades": set(),
                "tarefas": None if tarefas is None else tarefas.get(a["regra"], [])})
            linha["n"] += 1
            linha["fazem_a_cor"] += 1 if a.get("faz_a_cor") else 0
            linha["gravidades"].add(a.get("gravidade"))
    for linha in linhas.values():
        linha["aviso"] = not abre_tarefa(linha["regra"], linha.pop("gravidades"))
    saida: dict[str, list[dict]] = {ESCREVENTE: [], COMPLIANCE: [], AVISO: []}
    for (d, _, _), linha in sorted(linhas.items(), key=lambda kv: (kv[0][0], -kv[1]["n"],
                                                                     kv[0][1], kv[0][2])):
        saida[d].append(linha)
    return saida
