# Todo robô diz quem é e a mando de quem age

Ordem do oficial, 26/10/2026: «obrigação de todo robô se identificar e dizer a
mando de quem está agindo».

## A regra

1. **Robô entra com conta própria de robô.** Em Administrativo → Usuários, o
   ADMIN cria a conta com a marca «Conta de robô» (`users.eh_robo = 1`) e
   escolhe a **pessoa responsável** por ela (`users.robo_responsavel_id`: uma
   pessoa com cadastro ativo, de qualquer perfil **menos AUDITOR** — quem
   confere não manda —, nunca outro robô). Conta de robô só tem perfil USER ou
   AUDITOR. **A única exceção** é o superusuário (ordem do oficial,
   12/11/2026): a conta `superusuario`, robô com perfil ADMIN, que só o
   oficial aciona e que responde a ele — ver [`SUPERUSUARIO.md`](SUPERUSUARIO.md).
   Nenhum outro robô administra.
2. **Robô com a senha de uma pessoa é proibido.** Isto não se impede por
   programa — nenhum programa distingue a mão da pessoa da mão do robô que tem
   a senha dela. É regra escrita, e quem a descumpre responde por ela.
3. **Quem grava sem usuário diz quem é.** Rotina, agente e script que gravam
   na auditoria fora de uma tela com login passam `agente=` (o próprio nome) e
   `a_mando_de=` (a pessoa que responde pela ordem). Para rotina agendada, a
   ordem é do **responsável pelas rotinas automáticas** — configuração em
   Usuários, **só ADMIN ou MANAGER**; vazia, vale o primeiro ADMIN ativo que
   não é robô.
4. **O que o servidor registra sem ninguém ter mandado não tem mandante.** O
   login recusado e a tela aberta sem ninguém logado saem com `agente` = o
   servidor e `a_mando_de` vazio («evento do servidor»): ninguém mandou um
   login falhar. Não é falta, não avisa e não entra na conferência.
   `PELO_RESPONSAVEL` é só para rotina de verdade (backup, CNIB do dia, envio
   automático à CENSEC, malote, scripts).
5. **Não se procura robô no texto.** Nada no sistema lê a auditoria atrás de
   «bot», nome de IA ou cadência. A identidade é a declarada: a conta ou o
   `agente=`.

## Como gravar

```python
import identidade_do_robo as IDR

# fora da transação (rotina com o Database)
db.log(None, "SISTEMA", "MINHA_ACAO", "ENTIDADE", None, detalhes,
       agente="nome da rotina", a_mando_de=IDR.PELO_RESPONSAVEL)

# dentro da transação de quem chama
IDR.registrar(con, ts=agora, user_id=None, username="nome da rotina",
              action="MINHA_ACAO", entity_type="ENTIDADE", entity_id=None,
              details=detalhes, agente="nome da rotina",
              a_mando_de=IDR.PELO_RESPONSAVEL)
```

Ninguém escreve `INSERT INTO audit_logs` à mão: `tests/test_identidade_do_robo.py`
varre o repositório e recusa.

## Script de fora do repositório (suporte, correção pontual)

O varredor só enxerga o repositório. O script de suporte que roda no servidor
e grava direto no banco ficava sem identidade — em dezembro de 2026 era a
única origem ainda ativa na conferência. Em ordem de preferência:

1. **Use a ferramenta da casa.** Incluir assento do papel:
   `tools/rcpn_incluir_do_papel.py`. Corrigir dado do assento do acervo: a
   fila de correções de ofício. Elas já gravam com a conta de robô e o
   mandante.
2. **Script em Python com conexão própria:** chame `IDR.registrar(...)` com
   `agente=` e `a_mando_de=`, ou declare uma vez na conexão e grave como
   quiser:

   ```python
   IDR.declarar_na_sessao(con, "nome do script", "quem pediu")  # some no COMMIT
   ```

3. **SQL cru (`psql`, arquivo `.sql`):** declare no começo da transação.

   ```sql
   SELECT set_config('cg.agente', 'nome do script', true),
          set_config('cg.a_mando_de', 'quem pediu', true);
   ```

   Ou no processo inteiro: `PGOPTIONS` com `IDR.opcoes_do_processo(...)`.

O gatilho da corrente (`cg_auditoria_encadear`) preenche `agente` e
`a_mando_de` da linha **sem usuário e sem `agente`** com o que a sessão
declarou, antes do hash. Ele não sobrescreve o que a linha trouxe e não toca
linha de pessoa. Sem declaração, a linha continua sem identidade e entra na
conferência, que agora mostra também o nome com que ela se gravou
(`username_snapshot`), para se saber de quem é o script.

**Nunca declare no processo do servidor**: o pool reaproveita a conexão e a
declaração passaria para a linha de outra rotina. O operador (`op sql`,
`op rodar`) declara sozinho: superusuário, a mando do oficial.

## Agente que inclui assento do livro de papel

Agente não grava assento direto no banco. Ele usa
`tools/rcpn_incluir_do_papel.py`, que chama `rc_acervo_lote.incluir_avulso` com a
conta de robô, o login de quem pediu e o nome do agente: a autoria gravada é o
nome da pessoa, e a auditoria traz o agente e a mando de quem. O login é
declarado pelo agente e conferido no cadastro (pessoa ativa, que não é robô nem
auditor, e só o responsável cadastrado da conta de robô); isto não prova quem fez o pedido, e o `a_mando_de` diz «(declarado pelo
agente)». Conta de pessoa não inclui em nome de outra.

## A corrente de hash

`agente` e `a_mando_de` entram no hash da corrente da auditoria (fórmula 2,
revisão de segurança de 26/10/2026): mexer neles à mão é acusado pela
conferência da casa como «conteúdo mudou». Cada linha leva a versão da
fórmula em `audit_logs.hash_versao`, escrita pelo gatilho
`cg_auditoria_encadear`; as linhas de antes da migração (versão vazia)
continuam conferindo pela fórmula de 22/10 (`auditoria_cadeia.hash_da_linha`).

## As duas etapas

- **Etapa 1 (esta):** a linha sem usuário e sem identificação **grava** e é
  contada. A conferência do gestor («Robôs e rotinas que não dizem quem são»)
  vira tarefa da Gestão, e a tela Usuários mostra o quadro por origem.
- **Etapa 2 (depois, noutro PR):** a mesma linha é **recusada**. A troca é
  uma linha só: `identidade_do_robo.MODO = MODO_RECUSAR`. Quem decide «avisar
  ou recusar» é só `identidade_do_robo.decidir`.
- **A régua para passar à etapa 2:** quando a conferência
  `IDENTIDADE_DOS_ROBOS` do gestor der **zero por 7 dias seguidos** (nenhuma
  linha sem identidade, nenhum robô sem responsável, nenhum agente sem
  mandante), troca-se `MODO` para recusar — num PR próprio, com a data
  combinada com o oficial.
