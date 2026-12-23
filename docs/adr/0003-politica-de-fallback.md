# 0003. Política de fallback: destino equivalente para toda capacidade, modelo fraco por feature

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

O requisito 5 pede, para toda capacidade, **fallback técnico** para um destino equivalente em outro
provider — os dois modelos `large` são equivalentes entre si, o que torna o fallback seguro por
construção do provider simulado. Pede também uma decisão **de produto**, feature por feature: sem
nenhum modelo `large` disponível, vale responder com um `mini` ou falhar explicitamente? A decisão
precisa estar no ADR **com a evidência que a sustenta**.

O número máximo de tentativas por destino é declarado na "Tabela de capacidades" do README: 2 por
destino, no gateway, e nenhuma na aplicação.

## Evidência levantada (antes de decidir)

Método: chamadas diretas ao provider simulado, nos dois tamanhos e nos dois providers, para cada
tarefa — que é o que a fricção "O modelo barato não é tão bom" pede ("chame cada tarefa nos dois
tamanhos e compare as saídas").

| Tarefa | Amostra | `large` vs `mini` | O que a diferença significa |
|---|---|---|---|
| `classify` (F1) | 16 textos, incluindo os do contrato | **0 divergências** | o `mini` devolveu a mesma categoria e prioridade |
| `extract` (F4) | 16 textos | **3 divergências** | o `mini` trocou o número do pedido pelo número da nota fiscal em 2 casos e devolveu `product: null` em 1 |
| `topics` (F3) | 1 lote real de 150 tickets (a unidade que o relatório usa) | **iguais** | 15 temas, mesmos rótulos, mesmas contagens, mesma soma |
| `suggest` (F2) | 2 tickets reais | **mais curto, não igual** | 2.402 → 1.066 e 2.451 → 1.099 caracteres (menos da metade) |

Exemplos concretos da divergência da F4 (`large` → `mini`):

- `Tenho aqui a nota fiscal 530720. O produto veio quebrado…` → `{"order_number": "#605065"}` → `{"order_number": "#530720"}` (número errado)
- `Tenho aqui a nota fiscal 197527. Preciso fazer a troca do pedido 97260…` → `{"order_number": "#972600"}` → `{"order_number": "#197527"}` (número errado)
- `…rastreio da entrega de o notebook 14 polegadas…` → `{"product": "notebook 14 polegadas"}` → `{"product": null}` (campo perdido)

Uma leitura anterior, feita durante o diagnóstico, sugeria que o `mini` degradava a F1; foi conferida e
**não se confirmou** — o que mudava a saída era o texto do ticket, não o tamanho do modelo (a correção
está registrada no README, na Dor 4).

## Decisão

**Fallback técnico (toda capacidade, sem exceção).** Cada capacidade tem um destino equivalente: o
modelo `large` do outro provider. É seguro porque os dois `large` são equivalentes entre si e porque o
formato da mensagem enviada não muda (é o mesmo contrato `TASK: <tarefa>\n<conteúdo>`) — medido: a
sugestão devolvida pelo caminho do fallback tem **sha256 idêntico** ao texto fixado na suíte de
caracterização.

**Fallback com modelo fraco, por feature:**

| Feature | Decisão | Justificativa de produto |
|---|---|---|
| F1 classificar ticket | **aceitar `mini`** | a saída é curta e de valores fixos (validados pelo schema) e a amostra de 16 tickets não mostrou divergência nenhuma. O risco residual é uma categoria errada, que desvia o atendimento — erro visível ao atendente e reversível, não irreversível. |
| F2 sugerir resposta | **aceitar `mini`** | o consumidor é o atendente, que lê e edita o rascunho antes de enviar: uma sugestão mais curta (1.066 caracteres em vez de 2.402) ainda economiza tempo. Aqui uma resposta pior é melhor que nenhuma resposta. |
| F3 relatório de temas | **aceitar `mini`** | no lote real de 150 tickets a saída foi idêntica à do `large` (mesmos 15 temas, mesmas contagens). O relatório é um painel interno, não dispara ação automática. |
| F4 extrair dados do pedido | **falhar explicitamente** | a extração alimenta uma automação de troca e devolução **sem revisão humana**: um número de pedido errado gera troca errada e custa frete, estoque e cliente. A evidência mostra 3 erros em 16 textos, todos silenciosos e plausíveis (`#530720` no lugar de `#605065`). Sem `large`, a feature responde `503` com motivo. |

Consequência direta dessa última linha: a capacidade `extracao-pedido` **não tem** destino
`<capacidade>-fraco` na configuração do gateway. Exigir esse comportamento só na aplicação seria uma
promessa; a configuração não conseguir chamar o `mini` é uma garantia.

## Onde cada mecanismo mora

| Mecanismo | Onde está |
|---|---|
| Fallback técnico e cadeia de destinos | gateway (`router_settings.fallbacks` em `gateway/config.yaml`) |
| Retry limitado com backoff | gateway (`num_retries: 1`, `retry_after: 1`) |
| Timeout por tentativa e por capacidade | gateway (`litellm_params.timeout`, `stream_timeout`) |
| Timeout externo (orçamento da feature) | aplicação (`app/helpdesk/config.py`) |
| Tradução da falha em erro explícito para o cliente | aplicação (`app/helpdesk/main.py` → `503` com motivo) |

Não há retry na aplicação: os SDKs dos providers saíram de `app/` na `v2-decoupled`, e o cliente HTTP
não repete por padrão. Retry em um único lugar é o que evita tentativas multiplicadas — foi a fricção
medida no diagnóstico (3 registros em `/admin/calls` para uma única chamada, por causa dos padrões dos
SDKs).

## Consequências

- Pior caso de tentativas: 6 na F1/F2/F3 e 4 na F4 (2 por destino). Está declarado no README.
- Um `large` fora do ar custa latência do failover: medido em 4,49 s para a F1 (2 tentativas falhas no
  primário + sucesso no equivalente) e 19,08 s para a F2 não-streamed, que já nasce com o texto
  completo; com a F2 em streaming (ADR de execução) a espera cai para poucos segundos.
- A resposta da F2 vinda do `mini` é visivelmente mais curta. Isso é aceito de propósito, e a tabela de
  fallback do README diz exatamente isso a quem opera.
- A F4 passa a ter um modo de falha novo e explícito (`503`), que não existia na v1 — é evolução
  deliberada do contrato, feita depois da tag `v2-decoupled`.

## Evidência

Cenários medidos contra o compose, com `/admin/calls` mostrando cada tentativa (registro completo em
`/admin/calls` e no roteiro de resiliência do README):

- primário em `error_500` → sucesso no destino equivalente, com as 2 tentativas falhas no primário
  registradas antes;
- os dois `large` em `error_500` → F1, F2 e F3 respondem `200` pelo `mini`; F4 responde `503` com
  motivo (nenhum destino `fraco` existe para ela);
- os dois providers inteiros em `error_500` → as quatro features respondem erro explícito, sem
  requisição pendurada e sem `504` da borda.
