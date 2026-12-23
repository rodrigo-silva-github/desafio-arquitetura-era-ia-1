# 0004. Modos de execução por feature: F1 e F4 síncronas, F2 em trechos, F3 assíncrona

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

O requisito 6 dá orçamentos de tempo por feature e exige que nenhuma requisição termine em 504. Os
orçamentos não são arbitrários: cada um responde a uma dor medida no diagnóstico da v1.

| Dor medida na v1 | O que o orçamento cobra |
| --- | --- |
| F1 responde em 1,22 s na tela do cadastro | `classificacao-ticket` ≤ 3 s |
| F2 fica 16,2 s sem enviar nada (ttfb == total) | `sugestao-resposta`: primeiro trecho ≤ 1,5 s |
| F3 do mês inteiro morre em **504 aos 30,05 s** e o servidor segue consumindo (4 → 22 chamadas `topics` em 3 min) | o pedido do mês é aceito em ≤ 1 s e o relatório completo chega depois |
| nenhuma rota pode pendurar quando o provider cai | qualquer resposta ou erro explícito dentro do orçamento da feature |

A decisão desta etapa é justamente que **cada feature tem um modo de execução diferente**, escolhido
pelo que o consumidor faz com a resposta — não por uniformidade técnica.

## O que cada feature faz, e por quê

### F1 e F4 são síncronas

As perguntas da árvore de decisão, para as duas: *alguém está esperando agora?* **sim** — na F1 é o
atendente que abriu o ticket, na F4 é uma automação que precisa do resultado inteiro para decidir o
próximo passo; *cabe no orçamento de latência?* **sim** (a resposta é uma chamada de ~1,2 s); *é
consumível aos poucos?* **não** — a saída é curta e de valores fixos (uma categoria e uma prioridade;
sete campos de pedido), e mostrar metade não ajuda ninguém.

Uma consulta de status para um resultado de 1,3 s cobraria mais coordenação do que espera.

Medido: F1 em 1,33–1,79 s; F4 em 1,12–1,24 s (orçamento de 3 s e de 15 s).

### F2 responde em trechos

Perguntas da árvore, na F2: *alguém está esperando agora?* **sim**, o atendente — e o que ele precisa é
começar a trabalhar antes de o texto terminar; *é consumível aos poucos?* **sim**, e é isso que muda a
experiência: o valor está em ler enquanto é escrito (16,2 s de tela parada passam a 0,84 s até o primeiro
pedaço).

A restrição que fecha a decisão não é só a experiência: com o provider primário travado (5 min), uma
resposta síncrona **não consegue trocar de destino dentro dos 30 s da borda** — a chamada normal leva
16,2 s no provider, e o failover somaria ~16 s + 1 s de espera + tentativa do equivalente, ou seja, o
cliente veria o `504` que o requisito proíbe. Em trechos, o gateway corta a espera do primeiro pedaço em
3 s e troca para o destino equivalente, que entrega o primeiro trecho dentro do orçamento — medido:
10,75 s com o primário travado, contra o `504` que a versão síncrona produziria.

Contrato: `200 text/event-stream` com quadros `data: {"chunk": "..."}` (o pedaço do texto, na
ordem), fechando com `event: end` / `{"ticket_id": "..."}` — ou, quando a falha acontece no meio,
com `event: error` / `{"ticket_id": "...", "message": "..."}`. O texto final é **idêntico** ao da v1
— mesma concatenação dos pedaços, `sha256` conferido contra o texto fixado na suíte.

O primeiro trecho é pedido **antes** de a resposta de fluxo começar: recusa na entrada (chave,
orçamento, limite de requisições, capacidade fora) vira `503` com motivo, em vez de um `200` de fluxo
vazio. Medido: primeiro pedaço em 0,84–1,35 s (orçamento: 1,5 s) e, no pior caso do primário travado,
10,75 s.

### F3 é assíncrona

Perguntas da árvore, na F3: *alguém está esperando agora?* **não** — quem pede é um painel, que quer o
relatório quando ele existir; *cabe no orçamento de latência?* **não** — o mês inteiro são 5.000 tickets
em 34 lotes, minutos de trabalho; *é consumível aos poucos?* **não** — o relatório é um objeto JSON
agregado, não um texto que se lê enquanto sai, e manter uma conexão aberta por minutos é exatamente o
que a v1 fazia, terminando em `504` com o trabalho continuando (gasto depois do erro).

Contrato: `202` com `Location` da consulta (`/reports/topics/status/<id>`) e `Retry-After`; a consulta
devolve `200` com `{"state": "pending" | "running", "progress": "feitos/total"}` enquanto roda, `200`
com `{"state": "failed", "message": ...}` quando não consegue terminar, e `303` para o resultado
quando chega a `done`; o resultado é **o mesmo objeto** de relatório da v1.

Medido: aceite em 0,03–0,09 s para um dia e 0,04–0,09 s para o mês inteiro (orçamento: 1 s). O relatório
de um dia fica pronto em 9 s (com o `mini`, no cenário de fallback) e o do mês em 5,6 min (336 s,
34 lotes de 150 tickets), entregues na URL de resultado.

A primeira falha de lote encerra a tarefa com motivo: em vez de gastar os outros 33 lotes num caminho
que já sabe quebrado (na v1, o pedido do mês continuou por minutos depois do `504`), o estado vai para
`failed` bem dentro dos 60 s — medido: 8,7 s com os dois providers inteiros em `error_500`.

### O que ficou de fora, e por quê

- **Retry na aplicação.** O gateway já repete (2 tentativas por destino, com espera) e troca de destino.
  Repetir aqui multiplicaria tentativas e custo — é o aviso do próprio enunciado. A aplicação só carrega
  o timeout por capacidade, explícito em `app/helpdesk/config.py`.
- **Fila ou banco de tarefas.** Nenhum requisito pede durabilidade de tarefa; o que se cobra é que a
  tarefa que não pode terminar chegue a `falhou` com motivo e não fique presa. O estado vive no processo
  e isso é uma limitação declarada: reiniciar a aplicação perde as tarefas em voo, e a consulta responde
  `404`. Uma fila exigiria um ADR próprio para existir.

## Consequências

- Duas rotas passam a ter contrato de *transporte* diferente do da v1 (F2 em trechos, F3 em
  `202` + consulta). O contrato de *conteúdo* é o mesmo, e é o que a suíte fixa: o texto da F2 e o objeto
  da F3 continuam os valores medidos na v1.
- As tags `v1-coupled` e `v2-decoupled` seguem com a suíte antiga, sem diferença entre elas — é o que o
  requisito compara. A suíte da `main` ganha os testes dos modos novos.
- A aplicação passa a ter estado (as tarefas em segundo plano), coisa que a v1 não tinha. O custo é o
  limite declarado acima.
- O tempo total da F2 em trechos (medido 33,5–35,5 s) é maior que os 16,2 s da v1, porque o gateway
  entrega os pedaços em ritmo menor. O orçamento que importa para o atendente — o primeiro trecho —
  melhorou ~14×.

## Evidência

Medições pela borda, com o provider simulado no modo normal e depois armando cada falha; o registro cru
está em `docs/evidencias/mr7-fluxos-e-orcamentos.txt` e `docs/evidencias/mr7-extras.txt`.

- linha de base: F1 1,79 s | F2 primeiro pedaço em 1,35 s (de 31,8 s no total), 606 pedaços, 2.424
  caracteres, fechando com `event: end` | F3 aceite em 0,03 s com `Location` e `Retry-After: 5` | F4 1,12 s;
- mês inteiro: aceite `202` em 0,09 s (na v1: `504` aos 30,05 s) e, 336 s depois, o relatório com
  `total_tickets: 5000` e 15 temas, com as chamadas `topics` da tarefa registradas em `/admin/calls`;
- os dois `large` fora: F1 `200` em 6,4 s pelo `mini`, F2 `200` em trechos (primeiro pedaço em 5,6 s, 1.066
  caracteres), F3 pronta em 9 s pelo `mini` (mesmos 15 temas, 137 tickets) e F4 `503` em 5,5 s;
- os dois providers inteiros fora: F1 `503` em 9,2 s, F4 `503` em 6,1 s, F2 `503` em 9,2 s antes de o fluxo
  começar, e F3 `failed` em 8,7 s com motivo — nenhuma requisição terminou em `504`;
- primário travado: F1 `200` em 10,3 s e F2 em trechos com o primeiro pedaço em 10,8 s (2.424 caracteres,
  o texto do equivalente);
- erro no meio do fluxo (`midstream_error` no primário da F2): chega como `event: error` com `ticket_id` e
  `message`, e nada depois dele.
