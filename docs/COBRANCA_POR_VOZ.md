# Cobrança por voz dos avisos pendentes

Um programa que chama em voz alta, pelo primeiro nome, o escrevente que tem pendência nos avisos do
sistema: «Atenção, Beatriz: três tarefas vencidas ou críticas e um aviso da gerência. Veja no sistema.»

Desenho aceito pelo titular em 22/12/2026. Ele só lê as pendências: não dá baixa nem altera registro, e a
conexão com o banco é aberta como somente leitura. **Nasce em modo de ensaio**, que não toca som.

## O que cobra

| No `config.json` | O que é | De onde vem |
|---|---|---|
| `gerencia` | aviso da gerência que já virou faixa ou cartão | `comunicacao_avisos.da_pessoa` |
| `tarefas` | tarefa crítica ou vencida; a suspensa fica fora | `tarefa_processo.contagem_tier_critico_tarefas` |
| `caixa` | caixa aberto depois do expediente ou de dia anterior | `caixa_aviso.situacao` |
| `gratuidade` | comprovante de gratuidade fora do prazo | `gratuidade_comprovante.pendentes` |
| `onr` | pedido do ONR parado, já em faixa vermelha | `onr_pedidos_avisos.avisos_de` |
| `selos` | selo liberado sem pagamento no caixa | `gratuidade_comprovante_web.quantos_a_pagar` |

São as funções que desenham a tela: resolvida a pendência no sistema, a cobrança para sozinha. O aviso da
gerência continua contando depois do «estou fazendo», como na faixa, até o «feito».

Ficam fora os avisos sem escrevente responsável: digitalização atrasada do RI e do RCPN, malote, FERJ/FERC,
selos a comunicar e rotinas paradas.

**A voz não diz** nome de parte, CPF, protocolo nem o título do aviso: o programa nem os recebe.

## Quem e quando

- Escreventes e gerentes que fizeram login no dia. Administrador, TI, auditor e robô ficam fora.
- De segunda a sexta, das 8h30 às 14h10, menos nos feriados nacionais e nos cadastrados em Configurações.
- Uma rodada por hora (8h30, 9h30…), com uma fala por pessoa. A rodada atrasada mais de 15 minutos se pula.
- Na hora do fim do expediente (`caixa_fim_do_expediente`, de fábrica 14h), uma rodada só do caixa aberto.
  Se essa hora mudar, ajuste também o `horario` do `config.json`: fora dele nada se fala.
- O aviso «Imediata» não espera a rodada e repete a cada 20 minutos.
- A mesma pendência, no máximo três vezes por dia para a mesma pessoa. O aviso da gerência conta um a um; os
  outros contam por tipo.

## Onde pôr a caixa de som

Numa área interna, longe do balcão. Chamar alguém pelo nome por atraso, diante do público, pode constranger.
Se a caixa tiver de ficar no balcão, ponha `"falar_nome": false`: sai uma fala só, para a equipe, com a soma.

## Instalar

O servidor precisa estar na versão que traz este programa. Num PowerShell aberto **como administrador**, na pasta
do sistema:

```powershell
powershell -ExecutionPolicy Bypass -File installer\instalar_voz.ps1
```

A tarefa `CartorioGestao-Voz` roda a cada minuto na sessão de quem está usando a tela. Para outra conta, use
`-Conta MAQUINA\usuario`. Sem ninguém com a sessão aberta, não há fala: o som do Windows pertence à sessão.

Depois, pelos atalhos da pasta «Cobranca por voz», na área de trabalho:

1. **Vozes e caixas de som:** tem de haver uma voz em português do Brasil. Se não houver, instale em
   Configurações → Hora e idioma → Fala.
2. **Testar o som:** fala uma frase fixa, sem ler o banco. Repita com a tela bloqueada.
3. **Ensaio (sem som):** mostra o que uma rodada diria agora.
4. **Configuração:** quando o ensaio estiver bom, troque `"modo": "ENSAIO"` por `"modo": "VOZ"`. Vale no
   minuto seguinte.

## Calar

«Silenciar por 1 hora», «Pausar» e «Retomar», nos mesmos atalhos. Vale já para a próxima fala.

## Configuração

`C:\ProgramData\CartorioGestao\voz_cobranca\config.json`:

| Campo | De fábrica | O que muda |
|---|---|---|
| `modo` | `ENSAIO` | `VOZ` liga o som |
| `horario` | `seg-sex 08:30-14:10` | dias e um ou mais intervalos (`seg-sex 08:00-12:00 13:00-17:00`) |
| `intervalo_minutos` | 60 | de quanto em quanto tempo há rodada |
| `intervalo_imediata_minutos` | 20 | repetição do aviso «Imediata» |
| `maximo_por_dia` | 3 | vezes que a mesma pendência se fala à mesma pessoa |
| `papeis` | `USER`, `MANAGER` | quem pode ser chamado |
| `avisos` | os seis da tabela acima | o que se cobra |
| `falar_nome` | `true` | `false` fala à equipe, sem nomes |
| `chamar_de` | `{}` | como chamar em voz alta: `{"login": "Duda"}` |
| `nao_chamar` | `[]` | logins que nunca se chamam |
| `voz`, `saida` | vazio | pedaço do nome da voz e da caixa de som; vazio é a primeira voz e a saída padrão |
| `volume`, `velocidade` | 80, 0 | 0 a 100; -10 a 10 |

Configuração com erro cala a voz, e o motivo vai para o registro. Voz ou caixa de som pedida que não existe
também: o programa não troca por outra, porque a padrão pode ser a do balcão.

## O registro

`falas-AAAA-MM.jsonl`, na mesma pasta, uma linha por acontecimento: `FALA` (texto, pessoa e hora), `RODADA` e
`ERRO`. `"modo": "ENSAIO"` quer dizer que não houve som. O que se ensaiou não gasta o limite do que se fala.

## Desinstalar

```powershell
powershell -ExecutionPolicy Bypass -File installer\desinstalar_voz.ps1
```

Tira a tarefa e os atalhos. A configuração e o registro ficam; com `-ApagarRegistro`, saem também.

## Por dentro

- `voz_cobranca.py`: a regra e o texto. Só calcula.
- `voz_pendencias.py`: a leitura do banco.
- `voz_audio.py`: o som, isolado. Outra máquina ou outro motor de voz é outra classe com `falar(texto)`.
- `voz_programa.py` e `tools/cobrar_por_voz.py`: o tique, o registro e os comandos.

Em outra máquina da casa falta a leitura pela rede: hoje o programa fala direto com o banco do servidor, e o
endereço do banco não deve sair dele.

## O que só se confere no servidor

O desenvolvimento foi feito fora do Windows. Falta ver lá: o som saindo, a voz em português instalada, a escolha
da caixa de som, a fala com a tela bloqueada, e a tarefa voltando sozinha depois de reiniciar o computador e
entrar na conta.
