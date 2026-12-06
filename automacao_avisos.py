"""Os avisos da automação — quem fica sabendo quando um processo dá problema.

    «painel e sino, tarefa para o responsável, WhatsApp e e-mail; sem spam a
     cada minuto» — as decisões do oficial (24/10/2026)

OS QUATRO CANAIS
    PAINEL    um aviso da gestão (`nu_avisos_gestao`) e o contador no painel
              inicial. Some quando o processo volta ao normal.
    TAREFA    UMA tarefa por processo para o responsável (`source_type =
              'AUTOMACAO'`), que se FECHA SOZINHA quando o processo volta a
              rodar bem. O pedido repetido vira nota na mesma tarefa
              (`create_task` já desduplica) — é o lembrete. **Só quando o
              alerta pede gente** (S012, abaixo).
    EMAIL     pelo SMTP configurado na tela; a SENHA mora em `avisos.cred`
              (`cofre_cred`: cifrado, fora do banco, só o sistema lê), nunca
              em `au_config` — e não no cofre da senha-mestra, que trancado
              calaria o e-mail que avisa que ele está trancado.
    WHATSAPP  declarado e NÃO configurado: nesta fase não existe envio de
              WhatsApp, e inventar uma API seria pior que esperar. O aviso que
              iria fica registrado como PENDENTE_CONFIG — ninguém conclui que
              mandou o que não mandou.

SEM SPAM — A REGRA DA TRANSIÇÃO
    Avisa quando o processo PASSA de bem para problema (ALERTA), quando o
    problema PIORA (aviso → erro), e lembra no máximo a cada N horas
    (LEMBRETE; N na tela, por processo ou geral). Quando volta a rodar bem,
    fecha a tarefa, apaga o aviso do painel e diz por e-mail que normalizou.
    Um processo que falha a cada minuto manda UM e-mail, e não sessenta.

UM E-MAIL POR DIA, E NÃO UM POR AVISO — 28/10/2026
    «não gostei de receber tantos e-mails dos robôs; não precisa me avisar
     cada detalhe» — o oficial, no primeiro dia com a automação ligada.
    Medido na produção: **21 e-mails em 13 horas**, de 13 processos. A regra
    da transição segurava cada processo; o que ela não segurava era a SOMA:
    vinte processos, cada um com o seu alerta, lembrete e normalizou. Desde
    então o processo NOVO nasce sem o canal e-mail (`CANAIS_PADRAO`), e o que
    sai é o RESUMO DO DIA (`enviar_resumo`): um e-mail, a partir da hora da
    tela, com tudo o que segue com problema — e nenhum quando nada está. O
    painel e a tarefa continuam avisando na hora. Quem quiser o e-mail na hora
    de um processo marca o canal nele.

O RESUMO DIZ O QUE PAROU, E NÃO QUE TUDO QUEBROU — 11/11/2026
    O e-mail único virou outra parede: cada aviso aberto, lado a lado, com o
    mesmo peso. Falta de credencial, caminho não configurado e cofre trancado
    saíam como «N processos pedem atenção», e a leitura era «está tudo errado
    e nada funcionando». O resumo agora separa quatro coisas e agrupa pelo
    robô (`automacao_processos.robo_que_responde`):
      parou        ERRO, prazo estourado ou parou no meio — isto não funcionou;
      pede gente   AVISO de trabalho do dia (remessa, pendência, disco);
      cofre        o processo não mediu porque a senha-mestra não foi digitada;
      sem arranjo  credencial ou caminho ainda não cadastrados.
    Sem arranjo NÃO entra no e-mail: alarme todo dia deixa de ser alarme. Fica
    na central. Cofre sozinho vira um assunto só («o cofre está trancado»),
    e não uma lista de panes.

AVISO FICA NO PAINEL; TAREFA SÓ QUANDO PEDE GENTE — S012, 04/12/2026
    «avisos e possíveis falhas futuras [...] não deveriam estar lá» — o
    titular, sobre a lista de tarefas. Na produção havia 19 tarefas
    «[Automação] …» abertas, quase todas relatos do robô que já estavam no
    painel e no resumo do dia. Desde então:
      - o processo NOVO nasce sem o canal tarefa (`CANAIS_PADRAO`); quem quiser
        tarefa de um processo marca o canal na tela dele. Os processos que já
        existiam não são convertidos pelo código: na produção, o canal tarefa
        dos que tinham tarefa-aviso aberta foi desmarcado pela configuração,
        com auditoria, na própria S012;
      - mesmo com o canal marcado, só abre tarefa a classe que pede um ato de
        alguém (`CLASSES_QUE_ABREM_TAREFA`): PAROU (o robô não fez o serviço, e
        alguém precisa fazê-lo ou consertá-lo) e PEDE GENTE (há trabalho do dia
        esperando uma pessoa). COFRE e SEM ARRANJO NUNCA viram tarefa: são
        configuração (digitar a senha-mestra, cadastrar credencial ou caminho),
        e moram no painel e na central — tarefa diária de «falta cadastrar» é
        o aviso que o titular mandou tirar da lista;
      - o alerta que não pede gente, ou o processo cujo canal foi desmarcado,
        CANCELA a tarefa que tinha aberto (o aviso segue no painel);
      - UMA tarefa por processo, ainda que o responsável mude: a aberta passa
        ao responsável novo, com nota no histórico, e as duplicadas se cancelam
        (`create_task` desduplica por responsável, e a velha ficava aberta
        para sempre);
      - processo desligado na tela cancela a tarefa e apaga o aviso do painel
        (`encerrar_por_desligamento`): desligado não roda, não normaliza, e o
        alerta dele deixou de valer.

O QUE VAI NA MENSAGEM
    O relato, que fala em números («3 comunicações vencidas»), o nome do
    processo e onde ver o relatório. **Nome de parte, CPF e teor não vão** —
    ficam nos achados, dentro do sistema. O e-mail sai da casa.
"""
from __future__ import annotations

import smtplib
import ssl
from datetime import datetime, timedelta
from email.message import EmailMessage
from typing import Any

import automacao_schema as SCH
from bd_nativo import banco

SOURCE_TYPE = "AUTOMACAO"
PRAZO_DO_SMTP_S = 20


def _iso(quando: datetime) -> str:
    return quando.replace(microsecond=0).isoformat()


def _dt(texto: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(texto)[:19]) if texto else None
    except ValueError:
        return None


# ------------------------------------------------------------------ a decisão


def decidir(processo: dict, execucao: dict, *, agora: datetime, lembrar_h: int) -> str | None:
    """O motivo do aviso desta rodada, ou None (nada a avisar). **SÓ DECIDE.**"""
    situacao = execucao.get("situacao")
    if situacao in (SCH.PULADA, SCH.RODANDO):
        return None
    if situacao in SCH.PROBLEMAS:
        if not processo.get("alerta_desde"):
            return SCH.ALERTA
        if SCH.PESO.get(situacao, 0) > SCH.PESO.get(processo.get("alerta_situacao"), 0):
            return SCH.PIOROU
        ultimo = _dt(processo.get("alertado_em"))
        if ultimo is None or agora - ultimo >= timedelta(hours=lembrar_h):
            return SCH.LEMBRETE
        return None
    return SCH.NORMALIZOU if processo.get("alerta_desde") else None


def responsavel(con, processo: dict) -> int | None:
    """O responsável do processo; o que os `parametros` do processo apontam
    (`responsavel_chave`, `responsavel_setor`); ou o oficial: o titular da
    Gestão, senão o 1º ADMIN."""
    if processo.get("responsavel_user_id"):
        return int(processo["responsavel_user_id"])
    bd = banco(con)
    robo = "AND COALESCE(eh_robo,0)=0" if bd.tem_coluna("users", "eh_robo") else ""
    # O PROCESSO QUE DIZ DE QUEM É O TRABALHO (A008, 26/11/2026): o do
    # acompanhamento do ONR aponta a configuração do responsável do ONR (a da
    # A005, `onr_pedidos_responsavel_id`) e o setor RI. Usuário inativo, robô
    # ou chave vazia seguem para o próximo — nunca para ninguém.
    par = processo.get("parametros") if isinstance(processo.get("parametros"), dict) else {}
    chave = str(par.get("responsavel_chave") or "").strip()
    if chave and bd.tem_tabela("settings"):
        linha = bd.um("SELECT value FROM settings WHERE key=%s", (chave,))
        bruto = str((linha or {}).get("value") or "").strip()
        if bruto.isdigit():
            achado = bd.um(f"SELECT id FROM users WHERE id=%s AND active=1 {robo}", (int(bruto),))
            if achado:
                return int(achado["id"])
    setor = str(par.get("responsavel_setor") or "").strip()
    if setor and bd.tem_tabela("ge_responsaveis"):
        linha = bd.um("SELECT user_id FROM ge_responsaveis WHERE setor=%s LIMIT 1", (setor,))
        if linha and linha["user_id"]:
            return int(linha["user_id"])
    if bd.tem_tabela("ge_responsaveis"):
        linha = bd.um("SELECT user_id FROM ge_responsaveis WHERE setor='GESTAO' LIMIT 1")
        if linha and linha["user_id"]:
            return int(linha["user_id"])
    linha = bd.um(f"SELECT id FROM users WHERE role='ADMIN' AND active=1 {robo} ORDER BY id LIMIT 1")
    return int(linha["id"]) if linha else None


def _registrar(db, *, execucao_id, processo_id, canal, motivo, destino, situacao, agora, erro=None):
    with db.transaction() as con:
        banco(con).escrever(
            """INSERT INTO au_avisos (execucao_id, processo_id, canal, motivo, destino, situacao,
                   criado_em, enviado_em, erro) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (execucao_id, processo_id, canal, motivo, destino, situacao, _iso(agora),
             _iso(agora) if situacao == SCH.ENVIADO else None, (erro or None) and str(erro)[:500]))
    return {"canal": canal, "situacao": situacao, "destino": destino, "erro": erro}


def _texto(processo: dict, execucao: dict, motivo: str) -> tuple[str, str]:
    selo = SCH.selo(execucao.get("situacao"))
    cabeca = {SCH.ALERTA: "deu problema", SCH.PIOROU: "piorou", SCH.LEMBRETE: "continua com problema",
              SCH.NORMALIZOU: "voltou ao normal", SCH.TESTE: "teste"}[motivo]
    assunto = f"[Automação] {processo['nome']}: {cabeca}"
    corpo = (f"Processo: {processo['nome']} ({processo['codigo']})\n"
             f"Situação da rodada #{execucao['id']}: {selo['texto']}\n"
             f"Quando: {str(execucao.get('terminada_em') or execucao.get('iniciada_em'))[:16].replace('T', ' ')}\n\n"
             f"{execucao.get('relato') or '(sem relato)'}\n\n"
             "O relatório completo está no sistema, em Administrativo → Automação"
             + (f" (/automacao/execucoes/{execucao['id']})." if execucao.get("id") else "."))
    return assunto, corpo


# ------------------------------------------------------------------ o e-mail


def configuracao_de_email(con) -> dict:
    return {"host": SCH.ler_config(con, SCH.CHAVE_SMTP_HOST).strip(),
            "porta": SCH.ler_config(con, SCH.CHAVE_SMTP_PORTA).strip(),
            "usuario": SCH.ler_config(con, SCH.CHAVE_SMTP_USUARIO).strip(),
            "remetente": SCH.ler_config(con, SCH.CHAVE_SMTP_REMETENTE).strip(),
            "seguranca": SCH.ler_config(con, SCH.CHAVE_SMTP_SEGURANCA).strip().upper() or "STARTTLS",
            "destinos": [d.strip() for d in SCH.ler_config(con, SCH.CHAVE_EMAIL_DESTINO).replace(";", ",").split(",")
                         if d.strip()]}


def remetente(cfg: dict) -> Any:
    """O cabeçalho From. Só calcula.

    O CAMPO «REMETENTE» ACEITA UM NOME — 27/10/2026, na configuração da
    produção: o oficial escreveu ali o nome da serventia (com acento e sem
    «@»), o sistema o usou como ENDEREÇO, e o Proton recusou com
    `SMTPNotSupportedError` (endereço com caractere fora do ASCII). Sem «@», o
    campo é o NOME a mostrar, e o endereço é o do usuário do SMTP.
    """
    from email.headerregistry import Address
    nome = str(cfg.get("remetente") or "").strip()
    usuario = str(cfg.get("usuario") or "").strip()
    if "@" in nome or not nome:
        return nome or usuario
    if not usuario:
        raise ValueError("O remetente é um nome, e falta o endereço: preencha o "
                         "usuário do SMTP (o e-mail que envia).")
    return Address(display_name=nome, addr_spec=usuario)


def mandar_email(cfg: dict, senha: str, *, assunto: str, corpo: str,
                 smtp_classe: Any = None, anexos: Any = ()) -> None:
    """Manda pelo SMTP. Levanta em falha — quem chama registra FALHOU."""
    msg = EmailMessage()
    msg["Subject"] = assunto
    msg["From"] = remetente(cfg)
    msg["To"] = ", ".join(cfg["destinos"])
    msg.set_content(corpo)
    for nome, dados, mime in anexos:
        principal, _, secundario = mime.partition("/")
        msg.add_attachment(dados, maintype=principal, subtype=secundario, filename=nome)
    porta = int(cfg["porta"] or (465 if cfg["seguranca"] == "SSL" else 587))
    if smtp_classe is None:
        smtp_classe = smtplib.SMTP_SSL if cfg["seguranca"] == "SSL" else smtplib.SMTP
    kwargs = {"timeout": PRAZO_DO_SMTP_S}
    if cfg["seguranca"] == "SSL" and smtp_classe is smtplib.SMTP_SSL:
        kwargs["context"] = ssl.create_default_context()
    with smtp_classe(cfg["host"], porta, **kwargs) as smtp:
        if cfg["seguranca"] == "STARTTLS":
            smtp.starttls(context=ssl.create_default_context())
        if cfg["usuario"]:
            smtp.login(cfg["usuario"], senha)
        smtp.send_message(msg)


def _pasta(pasta_dados: Any):
    from pathlib import Path

    import automacao_cofre as AC
    return Path(pasta_dados or AC.pasta_de_dados())


def _senha_do_smtp(pasta_dados: Any, cfg: dict) -> str:
    if not cfg["usuario"]:
        return ""
    import cofre_cred
    return cofre_cred.ler(_pasta(pasta_dados), SCH.ARQUIVO_SMTP).get(SCH.CHAVE_SENHA_SMTP, "")


def tem_senha_do_smtp(pasta_dados: Any) -> bool:
    """Se há senha do SMTP guardada — para a tela dizer, sem devolvê-la."""
    import cofre_cred
    return bool(cofre_cred.ler(_pasta(pasta_dados), SCH.ARQUIVO_SMTP).get(SCH.CHAVE_SENHA_SMTP))


def gravar_senha_do_smtp(pasta_dados: Any, senha: str) -> None:
    """Grava a senha do SMTP em `avisos.cred`. ESCREVE EM DISCO. Vazio não grava."""
    if not (senha or "").strip():
        return
    import cofre_cred
    cofre_cred.gravar(_pasta(pasta_dados), SCH.ARQUIVO_SMTP, {SCH.CHAVE_SENHA_SMTP: senha})


#: Quem manda o e-mail. O teste troca por um falso.
ENVIO = {"email": mandar_email}


def _enviar_email(db, assunto, corpo, *, motivo, execucao_id, processo_id, agora, pasta_dados) -> dict:
    """Manda um e-mail e registra o que houve em `au_avisos`. Não levanta."""
    with db.connect() as con:
        cfg = configuracao_de_email(con)
    destino = ", ".join(cfg["destinos"])
    if not cfg["host"] or not cfg["destinos"]:
        return _registrar(db, execucao_id=execucao_id, processo_id=processo_id, canal=SCH.EMAIL,
                          motivo=motivo, destino=destino or None, situacao=SCH.PENDENTE_CONFIG,
                          agora=agora, erro="o e-mail não está configurado (servidor SMTP e destino)")
    try:
        senha = _senha_do_smtp(pasta_dados, cfg)
        ENVIO["email"](cfg, senha, assunto=assunto, corpo=corpo)
    except Exception as erro:                 # noqa: BLE001 — registra e segue
        return _registrar(db, execucao_id=execucao_id, processo_id=processo_id, canal=SCH.EMAIL,
                          motivo=motivo, destino=destino, situacao=SCH.FALHOU, agora=agora,
                          erro=f"{type(erro).__name__}: {erro}")
    return _registrar(db, execucao_id=execucao_id, processo_id=processo_id, canal=SCH.EMAIL,
                      motivo=motivo, destino=destino, situacao=SCH.ENVIADO, agora=agora)


def _canal_email(db, processo, execucao, motivo, *, agora, pasta_dados) -> dict:
    assunto, corpo = _texto(processo, execucao, motivo)
    return _enviar_email(db, assunto, corpo, motivo=motivo, execucao_id=execucao.get("id"),
                         processo_id=processo.get("id"), agora=agora, pasta_dados=pasta_dados)


# ------------------------------------------------------------------ o resumo do dia

#: Quanto do relato de cada processo vai no resumo. O relato fala em números;
#: o teto é para um relato comprido não virar um e-mail de dez páginas.
TETO_DO_RELATO_NO_RESUMO = 300

PAROU, PEDE_GENTE, COFRE, SEM_ARRANJO = "parou", "pede_gente", "cofre", "sem_arranjo"
CLASSES = (PAROU, PEDE_GENTE, COFRE, SEM_ARRANJO)

#: As classes que viram tarefa, quando o processo tem o canal marcado (S012,
#: ordem do titular de 04/12/2026: tarefa só para o que pede ato ou decisão
#: humana). PAROU: o serviço do robô não aconteceu, e alguém faz ou conserta.
#: PEDE GENTE: há trabalho esperando uma pessoa (remessa, pendência, disco).
#: COFRE e SEM ARRANJO ficam FORA de propósito: são configuração, e vão ao
#: painel e à central — nunca à lista de tarefas.
CLASSES_QUE_ABREM_TAREFA = (PAROU, PEDE_GENTE)

#: Frases que a verificação já usa quando o que falta é cadastro, e não uma pane.
#: «não está configurad» pega configurado e configurada.
_MARCAS_DE_SEM_ARRANJO = (
    "credencial não está cadastrada",
    "credencial não cadastrada",
    "credencial indisponível",
    "não está configurad",
    "caminho não configurado",
    "caminho fora das pastas",
)


def classe_do_alerta(situacao: Any, relato: Any, erro: Any) -> str:
    """parou, pede gente, cofre ou sem arranjo. **SÓ CLASSIFICA.**

    Erro, prazo estourado e parada no meio são pane mesmo que o texto fale em
    credencial. Cofre vem antes de «sem arranjo»: a senha-mestra destrava
    vários processos de uma vez, e não é um defeito de cada um.
    """
    if str(situacao or "").upper() in (SCH.ERRO, SCH.TEMPO_ESGOTADO, SCH.INTERROMPIDA):
        return PAROU
    texto = f"{erro or ''}\n{relato or ''}".casefold()
    if "cofre trancado" in texto or "cofre está trancado" in texto:
        return COFRE
    if any(marca in texto for marca in _MARCAS_DE_SEM_ARRANJO):
        return SEM_ARRANJO
    return PEDE_GENTE


def _relato_curto(texto: Any) -> str:
    relato = " ".join(str(texto or "(sem relato)").split())
    if len(relato) > TETO_DO_RELATO_NO_RESUMO:
        return relato[:TETO_DO_RELATO_NO_RESUMO - 1].rstrip() + "…"
    return relato


def quadros(con, *, so_ligados: bool = False) -> dict[str, list[dict]]:
    """Os alertas abertos, separados e agrupáveis pelo robô. **SÓ LÊ.**

    Cada item traz o processo, a classe, o robô, o relato da última rodada
    que não está rodando e o id dela (para o link). A ordem é a do quadro
    dos robôs, e dentro do robô o pior primeiro.
    """
    import automacao_processos as PROC
    filtro = "AND ativo = 1" if so_ligados else ""
    bd = banco(con)
    abertos = bd.ler(
        f"""SELECT id, codigo, nome, robo_oficial, alerta_situacao, alerta_desde, ativo
              FROM au_processos WHERE alerta_desde IS NOT NULL {filtro}""")
    saida: dict[str, list[dict]] = {classe: [] for classe in CLASSES}
    for p in abertos:
        ultima = bd.um("""SELECT id, relato, erro FROM au_execucoes WHERE processo_id = %s
                           AND situacao <> %s ORDER BY id DESC LIMIT 1""", (p["id"], SCH.RODANDO)) or {}
        robo = PROC.robo_que_responde(p)
        classe = classe_do_alerta(p.get("alerta_situacao"), ultima.get("relato"), ultima.get("erro"))
        saida[classe].append({
            "id": p["id"], "codigo": p["codigo"], "nome": p["nome"],
            "robo": robo, "robo_nome": PROC.nome_do_robo(robo),
            "situacao": p.get("alerta_situacao"),
            "selo": SCH.selo(p.get("alerta_situacao"))["texto"],
            "desde": str(p.get("alerta_desde") or "")[:16].replace("T", " "),
            "relato": _relato_curto(ultima.get("relato")),
            "execucao_id": ultima.get("id"),
            "ordem": PROC.ordem_do_robo(robo),
            "peso": SCH.PESO.get(p.get("alerta_situacao"), 0),
        })
    for classe in CLASSES:
        saida[classe].sort(key=lambda item: (item["ordem"], -item["peso"], item["nome"]))
    return saida


def _bloco(titulo: str, itens: list[dict]) -> str:
    if not itens:
        return ""
    linhas = [titulo]
    robo = None
    for item in itens:
        if item["robo_nome"] != robo:
            robo = item["robo_nome"]
            linhas.append(f"\n{robo}")
        linha = (f"• {item['nome']} — {item['selo']}, desde {item['desde']}\n"
                 f"  {item['relato']}")
        if item.get("execucao_id"):
            linha += f"\n  /automacao/execucoes/{item['execucao_id']}"
        linhas.append(linha)
    return "\n".join(linhas)


def _assunto(agora: datetime, q: dict[str, list[dict]]) -> str:
    data = f"{agora:%d/%m}"
    n_parou, n_gente, n_cofre = len(q[PAROU]), len(q[PEDE_GENTE]), len(q[COFRE])
    if not n_parou and not n_gente and n_cofre:
        return (f"[Automação] Resumo de {data}: o cofre está trancado"
                + (f" ({n_cofre} processos esperando)" if n_cofre != 1 else ""))
    pedacos = []
    if n_parou:
        pedacos.append("1 parou" if n_parou == 1 else f"{n_parou} pararam")
    if n_gente:
        pedacos.append("1 pendência" if n_gente == 1 else f"{n_gente} pendências")
    if n_cofre:
        pedacos.append("cofre trancado")
    return f"[Automação] Resumo de {data}: " + ", ".join(pedacos)


def resumo_do_dia(con, *, agora: datetime) -> tuple[str, str] | None:
    """O assunto e o corpo do resumo, ou None quando o e-mail não tem o que dizer. **SÓ MONTA.**

    Entra quem está LIGADO e com alerta aberto. Quem rodou bem não aparece.
    Quem só está sem credencial ou sem caminho também não: isso fica na central.
    """
    q = quadros(con, so_ligados=True)
    if not q[PAROU] and not q[PEDE_GENTE] and not q[COFRE]:
        return None
    partes = [f"Resumo dos robôs em {agora:%d/%m/%Y, %H:%M}."]
    bloco = _bloco("Parou — isto não funcionou", q[PAROU])
    if bloco:
        partes.append(bloco)
    bloco = _bloco("Pede gente hoje — o robô rodou e achou trabalho", q[PEDE_GENTE])
    if bloco:
        partes.append(bloco)
    if q[COFRE]:
        nomes = "\n".join(f"• {item['robo_nome']} — {item['nome']}" for item in q[COFRE])
        partes.append("O cofre está trancado. Estes processos não mediram; "
                      "não é uma pane de cada um. Abra o cofre na máquina do servidor "
                      "(Automação → Cofre → Desbloquear).\n" + nomes)
    if q[SEM_ARRANJO]:
        n = len(q[SEM_ARRANJO])
        fora = ("1 processo ainda sem credencial ou caminho não entra neste e-mail."
                if n == 1 else
                f"{n} processos ainda sem credencial ou caminho não entram neste e-mail.")
        partes.append(fora + " Estão em Administrativo → Automação.")
    partes.append("Os que rodaram bem não aparecem. Este é o único e-mail da automação no dia; "
                  "o painel e as tarefas continuam mostrando cada problema na hora.")
    return _assunto(agora, q), "\n\n".join(partes)


def enviar_resumo(db, *, agora: datetime | None = None, pasta_dados: Any = None) -> dict | None:
    """Manda o resumo do dia, se houver o que dizer. None = nada com problema, nada sai."""
    agora = agora or datetime.now()
    with db.connect() as con:
        montado = resumo_do_dia(con, agora=agora)
    if montado is None:
        return None
    assunto, corpo = montado
    return _enviar_email(db, assunto, corpo, motivo=SCH.RESUMO, execucao_id=None, processo_id=None,
                         agora=agora, pasta_dados=pasta_dados)


def _canal_whatsapp(db, processo, execucao, motivo, *, agora) -> dict:
    with db.connect() as con:
        destino = SCH.ler_config(con, SCH.CHAVE_WHATSAPP_DESTINO).strip()
    return _registrar(db, execucao_id=execucao.get("id"), processo_id=processo.get("id"),
                      canal=SCH.WHATSAPP, motivo=motivo, destino=destino or None,
                      situacao=SCH.PENDENTE_CONFIG, agora=agora,
                      erro="o envio de WhatsApp ainda não existe nesta instalação (fase 2)")


# ------------------------------------------------------------------ painel e tarefa


def _canal_painel(db, processo, execucao, motivo, *, agora) -> tuple[dict, int | None]:
    import nu_avisos_gestao as NU
    assunto, corpo = _texto(processo, execucao, motivo)
    with db.transaction() as con:
        if processo.get("aviso_id") and motivo == SCH.PIOROU:
            try:
                NU.desativar(con, int(processo["aviso_id"]), agora=_iso(agora))
            except NU.AvisoGestaoError:
                pass
        if processo.get("aviso_id") and motivo == SCH.LEMBRETE:
            aviso_id = int(processo["aviso_id"])
        else:
            aviso_id = NU.criar(con, titulo=assunto[:150], corpo=corpo[:2000], ativo=True, prioridade=0,
                                vigencia_inicio=agora.date().isoformat(), vigencia_fim=None,
                                agora=_iso(agora), criado_por=SOURCE_TYPE)
    return (_registrar(db, execucao_id=execucao.get("id"), processo_id=processo.get("id"),
                       canal=SCH.PAINEL, motivo=motivo, destino="painel",
                       situacao=SCH.ENVIADO, agora=agora), aviso_id)


def _titulo_da_tarefa(processo: dict) -> str:
    return f"[Automação] {processo['nome']}"[:200]


def _referencia_da_tarefa(processo: dict) -> str:
    return f"{SOURCE_TYPE}:{processo['codigo']}"


def _abertas(bd, processo: dict) -> list[dict]:
    """As tarefas da automação deste processo que ainda pedem trabalho. Só LÊ.

    A régua de «aberta» é a da lista e de `create_task`
    (`tarefa_processo.condicao_aberta`): as duas contas têm de ver a mesma
    tarefa, senão a reaproveitada aqui não seria a que `create_task` acha.
    """
    import tarefa_processo as TP
    cond, params = TP.condicao_aberta("status")
    return bd.ler(f"""SELECT id, status, title, assigned_user_id FROM tasks
                       WHERE source_type=%s AND source_ref=%s AND {cond.replace('?', '%s')}
                       ORDER BY id""",
                  (SOURCE_TYPE, _referencia_da_tarefa(processo), *params))


def _encerrar(bd, tarefa: dict, *, status: str, nota: str, agora: datetime) -> None:
    """Conclui ou cancela uma tarefa, com a nota no histórico. ESCREVE.

    Só a conclusão carimba `completed_at` (`tarefa_processo.carimba_o_status`):
    a cancelada não terminou serviço nenhum.
    """
    import tarefa_processo as TP
    if TP.carimba_o_status(status):
        bd.escrever("UPDATE tasks SET status=%s, completed_at=%s, updated_at=%s WHERE id=%s",
                    (status, _iso(agora), _iso(agora), tarefa["id"]))
    else:
        bd.escrever("UPDATE tasks SET status=%s, updated_at=%s WHERE id=%s",
                    (status, _iso(agora), tarefa["id"]))
    bd.escrever("""INSERT INTO task_history (task_id, ts, user_id, action, old_value, new_value, note)
                   VALUES (%s,%s,NULL,'ALTEROU_STATUS',%s,%s,%s)""",
                (tarefa["id"], _iso(agora), tarefa["status"], status, nota))


def _uma_tarefa_so(db, processo: dict, *, dono: int, agora: datetime) -> None:
    """A tarefa aberta do processo passa ao responsável de agora. ESCREVE.

    S012, 04/12/2026: `create_task` reconhece a mesma tarefa pelo título, pela
    referência E pelo responsável. Quando o responsável do processo mudava,
    nascia outra tarefa e a velha ficava aberta para sempre (só o NORMALIZOU a
    fechava). Agora a mais antiga aberta — a que o processo aponta, se ainda
    está aberta — é reaproveitada: passa ao responsável novo, com nota, e o
    título volta ao do processo; as outras abertas da mesma referência são
    duplicadas e se cancelam. Depois disso `create_task` a acha e põe a nota.
    """
    with db.transaction() as con:
        bd = banco(con)
        abertas = _abertas(bd, processo)
        if not abertas:
            return
        apontada = processo.get("tarefa_id")
        fica = next((t for t in abertas if apontada and int(t["id"]) == int(apontada)), abertas[0])
        if fica.get("assigned_user_id") != dono or fica.get("title") != _titulo_da_tarefa(processo):
            bd.escrever("UPDATE tasks SET assigned_user_id=%s, title=%s, updated_at=%s WHERE id=%s",
                        (dono, _titulo_da_tarefa(processo), _iso(agora), fica["id"]))
        if fica.get("assigned_user_id") != dono:
            bd.escrever("""INSERT INTO task_history (task_id, ts, user_id, action, old_value, new_value, note)
                           VALUES (%s,%s,NULL,'ALTEROU_ASSIGNED_USER_ID',%s,%s,%s)""",
                        (fica["id"], _iso(agora), fica.get("assigned_user_id"), dono,
                         "O responsável do processo da automação mudou: a mesma tarefa passou ao "
                         "responsável novo, em vez de abrir outra (S012)."))
        for t in abertas:
            if int(t["id"]) != int(fica["id"]):
                _encerrar(bd, t, status="CANCELADA", agora=agora,
                          nota=f"Duplicada da tarefa #{fica['id']} do mesmo processo da automação "
                               "— cancelada; o acompanhamento segue lá (S012).")


def _canal_tarefa(db, processo, execucao, motivo, *, agora, dono) -> tuple[dict, int | None]:
    if dono is None:
        return (_registrar(db, execucao_id=execucao.get("id"), processo_id=processo.get("id"),
                           canal=SCH.TAREFA, motivo=motivo, destino=None, situacao=SCH.FALHOU,
                           agora=agora, erro="não há responsável nem ADMIN ativo para receber a tarefa"),
                None)
    _assunto, corpo = _texto(processo, execucao, motivo)
    grave = execucao.get("situacao") in (SCH.ERRO, SCH.TEMPO_ESGOTADO, SCH.INTERROMPIDA)
    _uma_tarefa_so(db, processo, dono=dono, agora=agora)
    tarefa_id = db.create_task({
        "source_type": SOURCE_TYPE, "source_ref": _referencia_da_tarefa(processo),
        # O TÍTULO NÃO MUDA COM A SITUAÇÃO: é por ele (mais a referência e o
        # responsável) que `create_task` reconhece a MESMA tarefa e põe nota
        # nela em vez de abrir outra.
        "title": _titulo_da_tarefa(processo),
        "description": corpo, "sector": processo.get("setor") or "GESTAO",
        "system_name": "Automação", "priority": "ALTA" if grave else "MEDIA",
        "status": "ABERTA", "start_date": agora.date().isoformat(),
        "due_date": agora.date().isoformat(), "assigned_user_id": dono,
        "evidence_required": 0}, None)
    return (_registrar(db, execucao_id=execucao.get("id"), processo_id=processo.get("id"),
                       canal=SCH.TAREFA, motivo=motivo, destino=f"tarefa #{tarefa_id}",
                       situacao=SCH.ENVIADO, agora=agora), tarefa_id)


def _fechar_tarefas(db, processo, *, agora, status: str = "CONCLUIDA",
                    nota: str = "O processo da automação voltou a rodar bem — fechada sozinha.") -> list[int]:
    """Fecha as tarefas abertas da automação deste processo. ESCREVE.

    Concluída quando o problema acabou (NORMALIZOU); cancelada quando a tarefa
    deixou de valer — o alerta não pede gente, o canal foi desmarcado (S012).
    """
    with db.transaction() as con:
        return _fechar_na_transacao(banco(con), processo, status=status, nota=nota, agora=agora)


def _fechar_na_transacao(bd, processo: dict, *, status: str, nota: str, agora: datetime) -> list[int]:
    """O laço de `_fechar_tarefas` e de `encerrar_por_desligamento`. ESCREVE."""
    fechadas = []
    for t in bd.ler("""SELECT id, status FROM tasks WHERE source_type=%s AND source_ref=%s
                        AND status NOT IN ('CONCLUIDA','CANCELADA') ORDER BY id""",
                    (SOURCE_TYPE, _referencia_da_tarefa(processo))):
        _encerrar(bd, t, status=status, nota=nota, agora=agora)
        fechadas.append(int(t["id"]))
    return fechadas


#: A nota da tarefa cancelada porque o processo foi desligado (S012).
NOTA_DO_DESLIGADO = "processo desligado na tela — o alerta deixou de valer"

#: A nota da tarefa cancelada porque o alerta não pede gente, ou porque o canal
#: tarefa foi desmarcado (S012). O aviso continua no painel.
NOTA_DO_AVISO = ("O alerta deste processo é aviso, e não pede ato de ninguém: segue no painel "
                 "e no resumo do dia, e não na lista de tarefas (ordem do titular, 04/12/2026).")


def encerrar_por_desligamento(con, processo: dict, *, agora: datetime) -> list[int]:
    """O processo foi desligado: o alerta dele deixou de valer. ESCREVE, na
    transação de quem chama (`automacao.definir_ativo`).

    S012, 04/12/2026: desligado não roda, e por isso nunca NORMALIZA — a
    tarefa e o aviso do painel do alerta ficavam abertos para sempre. Aqui as
    tarefas da automação do processo se cancelam com a nota
    «processo desligado na tela — o alerta deixou de valer», o aviso do painel
    se apaga e o alerta se zera: religado, o problema que voltar é um alerta
    novo, contado do zero.
    """
    bd = banco(con)
    canceladas = (_fechar_na_transacao(bd, processo, status="CANCELADA", nota=NOTA_DO_DESLIGADO,
                                       agora=agora) if bd.tem_tabela("tasks") else [])
    if processo.get("aviso_id"):
        import nu_avisos_gestao as NU
        try:
            NU.desativar(con, int(processo["aviso_id"]), agora=_iso(agora))
        except NU.AvisoGestaoError:
            pass
    bd.escrever("""UPDATE au_processos SET alerta_desde=NULL, alerta_situacao=NULL, alertado_em=NULL,
                       aviso_id=NULL, tarefa_id=NULL WHERE id=%s""", (processo["id"],))
    return canceladas


# ------------------------------------------------------------------ o que o corredor chama


def pede_tarefa(processo: dict, execucao: dict, pior: Any, canal_marcado: bool) -> bool:
    """Este alerta vira tarefa? **SÓ DECIDE.** S012, ordem do titular de 04/12/2026.

    Sim só quando as três coisas valem: o canal tarefa está marcado no
    processo (o processo novo nasce sem ele), o processo está LIGADO (a rodada
    à mão de um desligado é conferência antes de ligar, e quem a pediu está
    olhando a tela) e a classe do alerta pede gente (`CLASSES_QUE_ABREM_TAREFA`:
    PAROU ou PEDE GENTE; nunca COFRE nem SEM ARRANJO). A classe é a mesma régua
    do resumo do dia e da central (`classe_do_alerta`), com a pior situação do
    alerta aberto e o relato desta rodada.
    """
    if not canal_marcado or not processo.get("ativo"):
        return False
    classe = classe_do_alerta(pior, execucao.get("relato"), execucao.get("erro"))
    return classe in CLASSES_QUE_ABREM_TAREFA


def tratar(db, processo: dict, execucao: dict, *, agora: datetime | None = None,
           pasta_dados: Any = None) -> dict:
    """Decide e manda os avisos desta rodada. Devolve o motivo e o que saiu por canal."""
    agora = agora or datetime.now()
    with db.connect() as con:
        geral = SCH.lembrar_a_cada_h(con)
    lembrar = int(processo.get("lembrar_a_cada_h") or geral)
    motivo = decidir(processo, execucao, agora=agora, lembrar_h=lembrar)
    if not motivo:
        return {"motivo": None, "canais": []}
    canais_marcados = processo.get("canais") or {}
    if not canais_marcados:
        # Sem canais gravados vale o padrão do processo novo — que, desde a
        # S012, não abre tarefa (antes, vazio era «todos os canais»).
        import automacao as AU
        canais_marcados = AU.CANAIS_PADRAO
    usar = lambda c: bool(canais_marcados.get(c))  # noqa: E731
    saidas, aviso_id, tarefa_id = [], processo.get("aviso_id"), processo.get("tarefa_id")
    if motivo == SCH.NORMALIZOU:
        fechadas = _fechar_tarefas(db, processo, agora=agora)
        if fechadas:
            saidas.append(_registrar(db, execucao_id=execucao["id"], processo_id=processo["id"],
                                     canal=SCH.TAREFA, motivo=motivo,
                                     destino=", ".join(f"#{t}" for t in fechadas),
                                     situacao=SCH.ENVIADO, agora=agora))
        if aviso_id:
            import nu_avisos_gestao as NU
            with db.transaction() as con:
                try:
                    NU.desativar(con, int(aviso_id), agora=_iso(agora))
                except NU.AvisoGestaoError:
                    pass
        if usar(SCH.EMAIL):
            saidas.append(_canal_email(db, processo, execucao, motivo, agora=agora, pasta_dados=pasta_dados))
        with db.transaction() as con:
            banco(con).escrever(
                """UPDATE au_processos SET alerta_desde=NULL, alerta_situacao=NULL, alertado_em=NULL,
                       aviso_id=NULL, tarefa_id=NULL WHERE id=%s""", (processo["id"],))
        return {"motivo": motivo, "canais": saidas}
    with db.connect() as con:
        dono = responsavel(con, processo)
    pior = execucao["situacao"]
    if processo.get("alerta_situacao") and SCH.PESO.get(processo["alerta_situacao"], 0) > SCH.PESO.get(pior, 0):
        pior = processo["alerta_situacao"]
    if usar(SCH.PAINEL):
        registro, aviso_id = _canal_painel(db, processo, execucao, motivo, agora=agora)
        saidas.append(registro)
    if pede_tarefa(processo, execucao, pior, usar(SCH.TAREFA)):
        registro, novo = _canal_tarefa(db, processo, execucao, motivo, agora=agora, dono=dono)
        tarefa_id = novo or tarefa_id
        saidas.append(registro)
    else:
        # S012: o alerta é aviso (ou o canal foi desmarcado, ou o processo está
        # desligado): a tarefa que ele tinha aberto antes deixa de valer.
        canceladas = _fechar_tarefas(db, processo, agora=agora, status="CANCELADA", nota=NOTA_DO_AVISO)
        if canceladas:
            saidas.append(_registrar(db, execucao_id=execucao["id"], processo_id=processo["id"],
                                     canal=SCH.TAREFA, motivo=motivo,
                                     destino="canceladas " + ", ".join(f"#{t}" for t in canceladas),
                                     situacao=SCH.ENVIADO, agora=agora))
        tarefa_id = None
    if usar(SCH.EMAIL):
        saidas.append(_canal_email(db, processo, execucao, motivo, agora=agora, pasta_dados=pasta_dados))
    if usar(SCH.WHATSAPP):
        saidas.append(_canal_whatsapp(db, processo, execucao, motivo, agora=agora))
    with db.transaction() as con:
        banco(con).escrever(
            """UPDATE au_processos SET alerta_desde=COALESCE(alerta_desde, %s), alerta_situacao=%s,
                   alertado_em=%s, aviso_id=%s, tarefa_id=%s WHERE id=%s""",
            (_iso(agora), pior, _iso(agora), aviso_id, tarefa_id, processo["id"]))
    return {"motivo": motivo, "canais": saidas}


def enviar_teste(db, *, agora: datetime | None = None, pasta_dados: Any = None,
                 pedido_por: str = "") -> dict:
    """O e-mail de teste pedido na tela de configuração (roda no despachante)."""
    agora = agora or datetime.now()
    processo = {"id": None, "nome": "Teste do e-mail", "codigo": "TESTE"}
    execucao = {"id": None, "situacao": SCH.OK, "terminada_em": _iso(agora),
                "relato": f"E-mail de teste da automação, pedido por {pedido_por or 'alguém'} na tela "
                          "de configuração. Se chegou, o envio funciona."}
    return _canal_email(db, processo, execucao, SCH.TESTE, agora=agora, pasta_dados=pasta_dados)
