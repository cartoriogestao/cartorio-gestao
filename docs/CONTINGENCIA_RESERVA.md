# Contingência da reserva

O botão para o dia em que o servidor Windows cai, e a volta para quando ele
voltar. Nada disto roda sozinho: o oficial aprova e só então liga.

## Antes de ligar (uma vez, no Windows, com superusuário)

1. Ler `installer/sql/travas_da_producao.sql`.
2. Conferir que `producao.nu_ferj_ferc_aviso_dispensa` não existe.
   `nu_avisos_gestao.py` ainda roda `DROP TABLE IF EXISTS` dessa tabela ao
   preparar o banco. Se ela existir, a trava recusa o comando e a preparação
   para. Apague-a antes do SQL. Se já não existir, o `IF EXISTS` não apaga
   nada e a trava não dispara.
3. Rodar esse arquivo no PostgreSQL da casa. Ele liga o log de DDL e de
   conexões, cria a marca de somente leitura, impede apagar o schema
   `producao`, apagar tabela dele e esvaziá-la. O esvaziamento não cabe num
   gatilho de evento: cada tabela da casa ganha um gatilho, e tabela criada
   depois também. A publicação, à parte, não leva esvaziamento. Se uma
   tentativa anterior parou em `filter value "TRUNCATE" not recognized`,
   rode o arquivo de novo: ele completa o que faltou.
4. No Mac, o `reserva.env` continua com `CG_MODO_RESERVA=1`. Sem isso, o
   `montar` recusa a porta 5434 — no Windows essa porta é a produção; no Mac,
   com o modo reserva, é a cópia.

## Quando o principal cair

No Mac:

```bash
installer/macos/emergencia.sh ASSUMIR
```

O que acontece, nesta ordem:

1. Se o Windows ainda responde, o aplicativo e as automações de lá ficam
   somente leitura. A marca fica em `public`, fora da réplica.
2. A assinatura `cg_reserva` é desligada (`DISABLE SUBSCRIPTION`).
3. Um `pg_dump` da reserva é gravado em `contingencia/reserva.dump`, dentro
   da pasta de dados do Mac.
4. As sequências sobem ao maior id, as pastas apontam para as cópias do Mac,
   o `reserva.env` passa a modo principal e o serviço reinicia.

`assumir.sh ASSUMIR` faz o mesmo: ele chama o botão. No Mac, o aplicativo **Servidor
reserva** (em `/Applications`) faz os dois lados — ligar e desligar — com confirmação
(`docs/SERVIDOR_RESERVA_MACOS.md`).

Não ligue o Windows para gravar enquanto o Mac estiver lançando.

## A volta

O caminho de agora é o **Desligar…** do aplicativo (`reserva.py desligar`): mostra
a prévia e, com o «sim» na tela, leva ao Windows só o que o Mac gravou, linha a
linha; o que o Windows gravou depois da queda fica lá, e a mesma linha mudada nos
dois, ou um número repetido, para tudo (`docs/SERVIDOR_RESERVA_MACOS.md`, «A volta
do principal»). O `voltar` abaixo leva só as linhas de id novo; serve quando o
Mac só acrescentou.

### A volta automática (ordem do oficial, 11/12/2026)

Não precisa do botão. Com o Mac principal, a sincronia (de 5 em 5 minutos) testa o
Windows: o banco pela conexão da réplica e o psql de lá pelo ssh. Quando ele responde
**10 minutos seguidos**, o Mac roda o desligar com gravação sozinho
(`reserva.py volta-automatica`): fica só lendo, leva ao Windows o que gravou, confere
e refaz a réplica. Uma falha no meio é tentada de novo na rodada seguinte; o macOS
avisa na tela quando termina ou para.

As tabelas da automação que os dois servidores gravam não param a volta: o WhatsApp
(`wa_*`), a contagem da IA (`ia_*`) e o código de dois fatores ficam como estão no
Windows; nas dispensas de aviso e nas tarefas vai o que só o Mac mexeu, e a linha que
os dois mexeram fica a do Windows. Conflito nos atos, no caixa ou nos envios para a
volta: o Mac fica só lendo, o plano fica em `contingencia/plano-da-volta-*.txt`, e
`contingencia/volta-parada-por-conflito.txt` segura a sincronia até o oficial decidir
(apagar o arquivo libera). `CG_RESERVA_VOLTA_AUTOMATICA=0` no `reserva.env` desliga a
volta automática.

Com os dois bancos no ar e o Windows ainda somente leitura, no Mac, com as
variáveis do `reserva.env`:

```bash
python tools/reserva.py voltar --confirmo VOLTAR --remontar
```

O comando copia as linhas novas (id maior do que o do Windows), confere
contagem, maior id e hash, acerta as sequências no Windows e só então solta
a somente leitura. `--remontar` recria a assinatura `cg_reserva` sem copiar
de novo o que já foi conferido. É o caminho de quando as tabelas do principal
foram recriadas e a assinatura antiga não serve mais.

Se a conferência não fecha, a assinatura não religa e o Windows continua
somente leitura. O comando diz quais tabelas divergiram.

Se a publicação não existir mais no Windows, rode antes, no Windows, o SQL
que `reserva.py sql-do-principal` imprime.

## Ensaio mensal

Fora do horário de balcão, numa máquina que **não** tenha
`CG_PG_SCHEMA=producao` nem a conexão local na porta 5434 da produção:

```bash
python tools/ensaio_contingencia.py
```

Não abre banco. Prova a ordem do botão e a recusa do `montar` contra a
produção. Se o ambiente apontar para a casa, sai sem fazer nada.

## O que a suíte não faz mais

Pytest com `CG_PG_SCHEMA=producao` recusa a partida, antes de conectar.
Apagar ou recriar schema que não seja `cg_…` também. `montar` e a migração
com `--recriar` recusam o schema `producao` e a porta 5434 do principal.
A reserva no Mac, com `CG_MODO_RESERVA=1` e destino no loopback, continua
podendo ser montada.
