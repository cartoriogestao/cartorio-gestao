# RTD e RCPJ: NNP, MN-RTDPJ, acervo e CNG (T035, 01/12/2026)

Fontes lidas: Provimento CN/CNJ 242/2026 (CNN, arts. 256-A a 256-Z), ITN ON-RTDPJ 01/2026
(republicada em 27/11/2026, com os Anexos I a III), Portaria ON-RTDPJ 1/2026, manual «API de
Índices de Atos de RTD e RCPJ» (26/11/2026) e o contrato público da Central
(`centralinside.rtdbrasil.org.br/swagger/docs/v1`, lido em 01/12/2026). **Falta o manual** «API para
Integração – Manual do Cartório» e o «Resumo das novas implementações»: ficam na área restrita.

## O que este lote traz, e o que não traz

| Arquivo | O que é |
|---|---|
| `tools/rtdpj_identificadores.py` | confere NNP e MN (Módulo 97 Base 10), contra os exemplos oficiais. Não gera |
| `tools/rtdpj_acervo.py` | o acervo na forma do Anexo II, como consulta de só leitura |
| `docs/tecnico/RTDPJ_NNP_PROPOSTA.sql` | o modelo das tabelas. Nada o carrega; só o teste |

Nada aqui toca o protocolo, a lavratura, o selo ou a Central, e nenhuma tela muda.

## O contrato da Central mudou

O módulo `onrtdpj_api` foi medido em 03/09/2026 com 81 caminhos; em 01/12/2026 são 101. O que afeta a casa:

- `POST /api/pedidoprotocolo/protocolar` é o passo novo: recebe o número do protocolo interno e a data de
  expiração, e devolve `NNP` e `NNM`. Pedido que exige protocolo e não foi protocolado vem com `PrecisaProtocolar`.
- `POST /api/pedido/registrar` ganhou `LivroRegistro` e `ProtocoloInterno`, descritos como obrigatórios nos
  serviços que protocolam. `onrtdpj_api.CAMPOS_DO_REGISTRO` não os tem.
- há confirmação de partes e de bens, `/api/parte` e `/api/bens`, e expiração com cancelamento por decurso de prazo.

O contrato público não mostra como obter NNP para título em papel (art. 256-K, § 7º, III): **falta o manual**.

## Divergências entre as fontes (decisão do oficial)

1. **Classe invertida.** Provimento, art. 6º, § 1º: classe 3 em 180 dias, classe 1 em 300. ITN, Anexo III: classe I em
   180, classe III em 300. `tools/rtdpj_acervo.py prazos` mostra as duas.
2. **Fim do lote 1.** Provimento, art. 5º, e ITN, art. 3º, § 1º: 23/07/2026. Portaria e Anexo III: 23/05/2027.
3. **Data do NNP.** O Anexo I fala em 17/05/2027; a Portaria, em 23/05/2027.
4. **Quando o NNP nasce.** CNN: no protocolo. ITN, art. 4º, § 2º: na apresentação do título eletrônico. API de Índices:
   o NNP só aparece na resposta do envio do índice, que é posterior ao registro.
5. **Tabelas de domínio.** Os códigos de tipo de ato, natureza e bem do Anexo I não são os da API de Índices.
6. **Extrato eletrônico.** A ITN (art. 2º, parágrafo único) remete a transmissão e a recepção a uma ITN própria, não achada.
7. **Lotes 2 em diante.** O Provimento (art. 6º, § 3º) pede cronograma com 30 dias de antecedência; o Anexo III já
   os encadeia em dias corridos.
8. **Declaração do acervo.** A Portaria fixa 26/05/2027, «seis meses da data desta Portaria», que é de 27/11/2026.

## O Anexo II e a casa

| Coluna | De onde sai | O que falta |
|---|---|---|
| Especialidade | `rg_registros.atribuicao` | — |
| Livro | `rg_registros.serie` (`TD_B` 1.1, `TD_C` 1.2, `TD_F` 1.3, `PJ_A` 2.1, `PJ_B` 2.2) | o sistema anterior não guardava a letra: o acervo do RTD veio todo em `TD_B` |
| N. do registro | `rg_registros.numero` | o livro numerado mais de uma vez: o Anexo não tem volume |
| N. da averbação | `rg_atos` | a Nota 3 não diz se é o número no livro ou a ordem no registro |
| Data da lavratura | `rg_atos.data_ato` | — |

O que não está no sistema se declara do livro físico. A MN pede número «sem reinício» em cada livro
(art. 256-L, § 1º, IV): livro que reiniciou a contagem precisa de regra do ON-RTDPJ antes do NNP.

## Etapas

1. **Fontes:** manuais da área restrita, classe da serventia, resposta às divergências.
2. **Central de hoje:** pôr `onrtdpj_api` no contrato atual (protocolar, livro, protocolo interno, partes e bens).
3. **NNP:** migração das tabelas, obtenção no protocolo, Livro A, recibo, registro, certidão.
4. **Envio diário dos índices** até as 12h do dia útil seguinte, com fila, recibo e pendências.
5. **Acervo:** levantamento físico, digitação, conferência e declaração.
6. **Lotes:** carga retroativa pelos campos do Anexo I, por fração de 25%.
7. **CNG e extratos:** quando sair a ITN própria.

Cada etapa que toca protocolo, ato ou Central entra com o «pode» do oficial, ensaio e verificação independente.
