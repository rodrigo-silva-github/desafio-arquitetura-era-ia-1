# Da integração frágil à arquitetura resiliente: IA em produção num helpdesk

Fork de trabalho do desafio `desafio-arquitetura-era-ia-1`. O enunciado permanece disponível no
repositório base (`devfullcycle/desafio-arquitetura-era-ia-1`).

## Visão geral

Estado atual: a aplicação recebida (`app/`) ainda é a `v1-coupled`, com o SDK de cada provider chamado
direto dentro de cada feature, os nomes físicos dos modelos em `config.py`, as chaves dos providers no
ambiente do serviço `app` e as quatro features respondendo de forma síncrona. Esta é a versão medida
como ponto de partida do diagnóstico.

O trabalho em andamento leva essa aplicação, com decisões registradas e evidência medida, até a versão
final: `app/` chamando os modelos apenas por um AI Gateway self-hosted (capacidades lógicas, credenciais
fora da aplicação, troca de modelo por configuração), timeout/retry/fallback decididos por feature e o
modo de execução de cada feature escolhido a partir do contrato — F2 em streaming, F3 assíncrona.
Quando um provider cai, o sistema passa a responder pelo destino equivalente do outro provider, e o que
não pode ser respondido com segurança falha de forma explícita, nunca pendurado.

> Seções marcadas como *(em construção)* são preenchidas nos MRs seguintes; cada MR fecha um entregável
> verificável.

## Diagnóstico da v1

Todas as medições foram feitas pela borda (`localhost:8000`), com o provider simulado em modo `normal`,
salvo onde indicado. Ambiente: `cp .env.example .env && docker compose up -d --build --wait` (56 s de
build/subida na primeira vez), `curl -s localhost:8000/health` → `200` em 41 ms.

Linha de base da aplicação recebida:

| Chamada | Rota | Status | primeiro byte | total | Observação |
|---|---|---|---|---|---|
| F1 | `POST /tickets/classification` | 200 | 1,220 s | 1,226 s | `{"category":"delivery","priority":"high"}` |
| F4 | `POST /tickets/extraction` | 200 | 1,130 s | 1,130 s | `{"order_number":"#605065","product":null}` |
| F2 | `POST /tickets/reply-suggestion` | 200 | 16,229 s | 16,229 s | 2.424 caracteres; **nada antes do fim** |
| F3 | `POST /reports/topics` (1 dia) | 200 | 9,838 s | 9,838 s | 137 tickets, 15 temas, 1 lote |

### Dor 1 — o relatório do mês inteiro nunca chega

Comando:

```
curl -s -o /dev/null -w 'status=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s\n' \
  -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
  -d '{"start":"2026-08-01","end":"2026-08-31"}'
```

Observado: `status=504 ttfb=30.049000s total=30.049000s`, corpo
`<h1>504 Gateway Time-out</h1> ... nginx/1.27.5`. Nenhum byte da aplicação chegou antes dos 30 s.

Desistir não é cancelar: com `curl -s "localhost:8090/admin/calls?last=200"` acompanhado depois do 504, a
tarefa `topics` continuou sendo executada no servidor.

| Tempo após o 504 | chamadas `topics` | concluídas | tokens de entrada | tokens de saída |
|---|---|---|---|---|
| +0 s | 4 | 3 | 19.975 | 1.083 |
| +60 s | 10 | 9 | 59.870 | 3.214 |
| +120 s | 16 | 15 | 99.924 | 5.372 |
| +180 s | 22 | 21 | 139.943 | 7.529 |

Ou seja, depois que o cliente já tinha recebido `504`, o servidor concluiu 18 lotes adicionais,
consumindo **+119.968 tokens de entrada e +6.446 de saída**. Pelos preços declarados no README do
provider (`claude-fake-large`: US$ 3,00/1M de entrada e US$ 15,00/1M de saída), são cerca de
**US$ 0,46 gastos** numa resposta que ninguém recebeu — e o mês inteiro são 34 lotes de 150 tickets.
O trabalho remanescente foi interrompido com `docker compose restart app`.

Causa em `app/`:
- `app/helpdesk/report.py:15-18` — laço sequencial, um lote de 150 tickets por vez, com a resposta
  montada apenas no fim; nada é enviado ao cliente enquanto isso.
- `app/helpdesk/llm.py:20-26` — a chamada ao provider é feita sem timeout explícito, então nada
  interrompe o trabalho quando o cliente desiste.
- A borda (`edge/nginx.conf:21`, `proxy_read_timeout 30s`) é quem corta, e ela não pode ser alterada:
  a correção tem de acontecer na aplicação e no gateway.

### Dor 2 — o atendente olha uma tela parada

Comando:

```
curl -s -o /dev/null -w 'status=%{http_code} ttfb=%{time_starttransfer}s total=%{time_total}s\n' \
  -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
  -d '{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
```

Observado: `status=200 ttfb=16.229000s total=16.229000s` — o primeiro byte chega junto com o último,
ou seja, o atendente fica 16,2 s sem ver nada; depois recebe a sugestão inteira (2.424 caracteres) de
uma vez. `/admin/calls` registra uma chamada `suggest` com 606 tokens de saída e 16.204 ms.

Causa em `app/`:
- `app/helpdesk/suggestion.py:6` e `app/helpdesk/llm.py:20-26` — a chamada não usa streaming: o texto
  completo só existe quando a geração termina (800 ms até o primeiro token + 606 tokens a 40 tokens/s).
- `app/helpdesk/main.py:20-22` — a rota é síncrona e devolve tudo de uma vez no corpo da resposta.

### Dor 3 — a instabilidade de um provider derruba metade do helpdesk

Comandos e resultados:

```
curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider":"anthropic","mode":"error_500"}'
  → F2 `500` em 1,478 s | F3 `500` em 1,407 s | F1 `200` em 1,098 s (intacta: é do openai)

curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider":"openai","mode":"error_500"}'
  → F1 `500` em 1,432 s | F4 `500` em 1,574 s | F2 e F3 seguem respondendo

curl -s -X POST localhost:8090/admin/failures -H "Content-Type: application/json" \
  -d '{"provider":"anthropic","mode":"timeout"}'
  → F2 `504` em 30,081 s (a borda desistiu; o SDK continua esperando)
```

`/admin/calls` mostra o padrão de tentativas que os SDKs fazem por conta própria: 3 registros `500` para
uma única chamada de `suggest` e 3 para uma de `topics` — os padrões dos SDKs repetem falhas antes de
estourar a exceção, o que multiplica o custo e ainda cabe, por acidente, dentro dos 30 s da borda.

Causa em `app/`:
- `app/helpdesk/llm.py:8-9` — um cliente de SDK por provider, com base URL fixa e nenhuma noção de
  fallback; fora do ar, o provider é um caminho único.
- Cada feature está presa ao seu provider: `app/helpdesk/classification.py:11` e
  `app/helpdesk/extraction.py:12` (openai), `app/helpdesk/suggestion.py:6` e
  `app/helpdesk/report.py:18` (anthropic).
- Sem timeout explícito em nenhuma chamada, o modo `timeout` do provider só termina porque a borda corta.

### Dor 4 — trocar o modelo de uma feature exige deploy

Comandos e resultados:

```
grep -n "MODEL" app/helpdesk/config.py
  → 10:CLASSIFICATION_MODEL = "gpt-fake-large"  (e as linhas 11-13 com os outros três)

# troca do modelo físico da F1, apenas no código:
sed -i 's/CLASSIFICATION_MODEL = "gpt-fake-large"/CLASSIFICATION_MODEL = "gpt-fake-mini"/' app/helpdesk/config.py
docker compose restart app        # reiniciar o serviço não basta
  → F1 `200` em 1,249 s e /admin/calls mostra "gpt-fake-large classify"

docker compose up -d --build --wait app   # é preciso reconstruir a imagem: 14,9 s
  → F1 `200` em 0,456 s e /admin/calls mostra "gpt-fake-mini classify 200 375ms"
```

> **Correção registrada no MR6.** A primeira leitura desses dois resultados sugeria que o modelo menor
> havia mudado a classificação. Não muda. Chamando o provider simulado direto, três vezes, nos dois
> tamanhos, o texto usado aqui — `Meu pedido #481516 nao chegou`, sem acentos e sem `urgente` — devolve
> `{"category":"other","priority":"medium"}` **nos dois tamanhos**; com o texto completo do contrato
> (`Meu pedido #481516 não chegou e já passou do prazo, urgente`) os dois devolvem
> `delivery`/`high`. O que muda a saída é o texto, não o tamanho do modelo. A evidência de qualidade que
> sustenta a decisão de fallback com modelo fraco foi levantada à parte e está no ADR da política de
> fallback.

A alteração foi desfeita antes de qualquer tag (`git checkout -- app/helpdesk/config.py` + rebuild);
neste ponto `app/` está idêntico ao do repositório base.

Causa em `app/`:
- `app/helpdesk/config.py:10-13` — o nome físico do modelo de cada feature está no código da aplicação.
- `app/Dockerfile:6` — o código é copiado para a imagem (`COPY helpdesk ./helpdesk`), então qualquer
  mudança de modelo obriga a reconstruir e reiniciar a aplicação inteira.

### Outras fricções medidas

- Retries dos SDKs: cada chamada que falha aparece **3 vezes** em `/admin/calls` (o SDK repete duas vezes
  por padrão). É o número que o README final precisa declarar por destino, e o motivo de configurar retry
  em um único lugar.
- A resposta ao usuário não é cancelada quando o cliente desiste (`504` da borda), como mostra a Dor 1.

## Como rodar

```
cp .env.example .env
docker compose up -d --build --wait
curl -s localhost:8000/health
```

Com o ambiente no ar, a suíte de caracterização roda com um único comando, contra a aplicação do
compose, pela borda:

```
docker compose run --rm tests
```

O script de métrica (MR3) recebe a pasta `app/helpdesk/` de qualquer checkout e grava
`metrics/results/<nome>.csv` (cabeçalho `component,ca,ce,i,a,d`) e o gráfico A × I:

```
docker build -t helpdesk-metrics metrics
docker run --rm -v "$PWD:/repo" -w /repo helpdesk-metrics \
  python metrics/coupling.py app/helpdesk --name main
```

Para medir uma tag, faça o checkout dela num worktree e aponte o script para lá:

```
git worktree add .worktrees/v1 v1-coupled
docker run --rm -v "$PWD:/repo" -w /repo helpdesk-metrics \
  python metrics/coupling.py .worktrees/v1/app/helpdesk --name v1-coupled
```

Sem Docker, `python3 metrics/coupling.py <caminho> --name <nome>` grava o CSV com a biblioteca
padrão e avisa caso o matplotlib não esteja disponível para o gráfico.

## Métrica

A régua é a do requisito 3 do desafio, fixa, e vive em `metrics/coupling.py`: componente é cada
módulo `.py` de `app/helpdesk/` (exceto `__init__.py`), dependência é um import que resolve para
outro componente, `I = Ce / (Ce + Ca)`, `A` = classes que herdam de `typing.Protocol` ou `abc.ABC`
sobre o total de classes, `D = |A + I - 1|`. `A` conta apenas herança direta de `Protocol`/`ABC`
(leitura literal da régua), o que está registrado no ADR da métrica.

### v1-coupled — `/home/user/workspace/desafio-arquitetura-era-ia-1/metrics/results/v1-coupled.csv` e `.png`

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| classification | 1 | 3 | 0,75 | 0,00 | 0,25 |
| config | 6 | 0 | 0,00 | 0,00 | **1,00** |
| extraction | 1 | 3 | 0,75 | 0,00 | 0,25 |
| llm | 4 | 1 | 0,20 | 0,00 | **0,80** |
| main | 0 | 5 | 1,00 | 0,00 | 0,00 |
| report | 1 | 4 | 0,80 | 0,00 | 0,20 |
| schemas | 5 | 0 | 0,00 | 0,00 | **1,00** |
| suggestion | 1 | 3 | 0,75 | 0,00 | 0,25 |
| tickets | 1 | 1 | 0,50 | 0,00 | 0,50 |

Leitura — três componentes na zona de dor (`A < 0,5`, `I < 0,5` e `D ≥ 0,5`) e nenhuma classe
abstrata em toda a aplicação:

- **`llm` (D = 0,80)** é a dor real: é o ponto de instabilidade do sistema (I = 0,20, importado por
  quatro features) e, ao mesmo tempo, o mais concreto de todos (A = 0). É onde a aplicação decide
  provider, formato de API e credencial — exatamente onde a inversão de dependência vai entrar.
- **`config` (D = 1,00)** e **`schemas` (D = 1,00)** caem na zona de dor pela fórmula por serem
  estáveis e concretos (I = 0, A = 0): são tipos de valor e constantes que quase nunca mudam. Ficam
  declarados no ADR da métrica como estáveis por natureza, com justificativa. Não são os
  componentes que chamam o gateway nem componentes de feature.
- `tickets` (I = 0,50, D = 0,50) fica exatamente no limite e não é zona de dor, porque a régua
  exige `I < 0,5`.
- `main` (I = 1,00) é o ponto de composição: instável de propósito, sem dependentes.

### v2-decoupled — `metrics/results/v2-decoupled.csv` e `.png`

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| **adapters.gateway** | 1 | 1 | 0,50 | 0,00 | 0,50 |
| classification | 1 | 3 | 0,75 | 0,00 | 0,25 |
| config | 6 | 0 | 0,00 | 0,00 | **1,00** |
| extraction | 1 | 3 | 0,75 | 0,00 | 0,25 |
| main | 0 | 7 | 1,00 | 0,00 | 0,00 |
| **ports** | 5 | 0 | 0,00 | 1,00 | 0,00 |
| report | 1 | 4 | 0,80 | 0,00 | 0,20 |
| schemas | 5 | 0 | 0,00 | 0,00 | **1,00** |
| suggestion | 1 | 3 | 0,75 | 0,00 | 0,25 |
| tickets | 1 | 1 | 0,50 | 0,00 | 0,50 |

Leitura da diferença em relação à v1:

- **`llm` deixou de existir** — era o componente com D = 0,80 e o único ponto que conhecia provedor,
  formato de API e credencial de provedor.
- **`ports` (A = 1,00, D = 0,00)** é a porta que as features consomem: abstrata e sem dependentes
  instáveis (I = 0, Ca = 5).
- **`adapters.gateway` (Ca = 1, I = 0,50, D = 0,50)** é o único componente que chama o gateway, e o
  único que o importa é `main` — o ponto de composição. O `Ca = 1` é a prova de que ninguém de
  feature o importa. Ele não está na zona de dor porque a régua exige `I < 0,5` (fica exatamente no
  limite).
- `config` perdeu chave, base URL de provedor e nome físico de modelo: virou configuração da
  aplicação (nome lógico de cada capacidade, endereço do gateway), estável por natureza.
- Na v2, nenhum componente está na zona de dor, exceto as exceções declaradas (`config` e `schemas`).

## Tabela de capacidades

Uma capacidade lógica por feature. A aplicação só conhece o nome lógico; o mapeamento para modelo
físico, os preços, os timeouts por tentativa e a cadeia de fallback vivem em `gateway/config.yaml`.

| Feature | Capacidade lógica | Destino primário | Destino equivalente (fallback técnico) | Modelo fraco (fallback de produto) |
|---|---|---|---|---|
| F1 classificar ticket | `classificacao-ticket` | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | `openai/gpt-fake-mini` |
| F2 sugerir resposta | `sugestao-resposta` | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `anthropic/claude-fake-mini` |
| F3 relatório de temas | `relatorio-temas` | `anthropic/claude-fake-large` | `openai/gpt-fake-large` | `anthropic/claude-fake-mini` |
| F4 extrair pedido | `extracao-pedido` | `openai/gpt-fake-large` | `anthropic/claude-fake-large` | — (falha explícita) |

Número máximo de tentativas por destino. **A aplicação não repete nada** (httpx não repete por padrão e
os SDKs dos providers não existem mais em `app/`): o retry é único e mora no gateway, somando
**no máximo 2 tentativas por destino** — 6 tentativas no pior caso da F1/F2/F3 (2 no primário, 2 no
equivalente, 2 no fraco) e 4 no pior caso da F4 (2 no primário, 2 no equivalente).

| Mecanismo | Valor | Onde está |
|---|---|---|
| tentativas por destino | 2 | `gateway/config.yaml` → `router_settings.num_retries: 1` |
| espera antes de repetir (backoff) | mínimo 1 s | `router_settings.retry_after: 1` |
| timeout por tentativa | 3 s (F1, F4) · 25 s (F2, resposta inteira) · 15 s (F3, um lote de 150) | `litellm_params.timeout` de cada destino |
| timeout de streaming | 3 s sem trecho novo (o primeiro trecho chega em ~0,8 s no modo normal) | `litellm_params.stream_timeout` (F2) |
| destino em cooldown | depois de 2 falhas, 15 s fora da rotação | `router_settings.allowed_fails` / `cooldown_time` |
| retry na aplicação | nenhum | `app/helpdesk/adapters/gateway.py` |
| timeout na aplicação (orçamento externo) | 10 s (F1, F4) · 20 s (F2, F3) | `app/helpdesk/config.py` |

O timeout da aplicação é sempre maior que o pior caso de sucesso do gateway para a mesma capacidade e
menor que os 30 s da borda: quando o gateway inteiro está fora, a feature corta na aplicação e responde
erro explícito, sem chegar ao 504 da borda.

Chaves virtuais do sistema, criadas pelo serviço `governanca-chaves` a partir do `.env` (sem passo
manual — ver o roteiro de governança):

| Chave (`key_alias`) | Uso | Modelos permitidos | Orçamento | Limite de requisições |
|---|---|---|---|---|
| `aplicacao-helpdesk` | a aplicação (`GATEWAY_API_KEY`) | as quatro capacidades | US$ 50 / 30 dias | — |
| `demonstracao-orcamento` | roteiro de orçamento | `classificacao-ticket` | US$ 0,0002 / 30 dias | — |
| `demonstracao-limite` | roteiro de limite | `classificacao-ticket` | — | 1 req/min |

## Tabela de fallback

A decisão de produto (qual política por feature, com a evidência de qualidade de cada tarefa nos dois
tamanhos de modelo) está no ADR 0003 — `docs/adr/0003-politica-de-fallback.md`. O que está declarado
aqui é o efeito observável, e o requisito 5 cobra exatamente isto: **com os dois modelos `large` em
`error_500`, cada feature se comporta como esta tabela diz.**

| Feature | Com os dois `large` fora | Com os dois providers inteiros fora |
|---|---|---|
| F1 classificar ticket | responde `200` em 7,2 s com o resultado do `mini` (a classificação medida é igual à do `large` em 16 textos) | erro explícito `503`, com motivo, em 8,1 s |
| F2 sugerir resposta | responde `200` em 7,4 s com o texto do `mini` — mesma estrutura, mais curto (1.066 contra 2.402 caracteres do `large`), e o atendente revisa antes de enviar | erro explícito `503`, com motivo, em 9,1 s |
| F3 relatório de temas | responde `200` em 8,7 s com o relatório do `mini` (medido em lote de 150 tickets: mesmos 15 temas, mesmas contagens) | erro explícito `503`, com motivo, em 9,5 s |
| F4 extrair dados do pedido | **falha explícita** `503` em 6,1 s, com motivo: nenhum modelo fraco entra aqui | erro explícito `503`, com motivo, em 6,6 s |

Nenhuma linha desta tabela termina em `504` da borda, e nenhuma fica pendurada: o teto é o timeout
declarado da feature. A F4 não tem modelo fraco por causa do que ela alimenta (automação de troca sem
revisão humana): o `mini` errou 3 extrações em 16 textos reais, trocando o número do pedido pelo da
nota fiscal em dois casos.

## Roteiro de governança

Os dois efeitos exigidos — uma requisição recusada por **orçamento** e outra recusada por **limite de
requisições** — acontecem no gateway, antes de chegar ao provider. As chaves são criadas pelo próprio
`docker compose up` (serviço `governanca-chaves`), com os valores declarados no `.env`.

Estado das chaves depois da subida:

```
$ docker compose exec -T postgres psql -U gateway -d gateway -c \
    'select key_alias, models, max_budget, budget_duration, rpm_limit, spend
     from "LiteLLM_VerificationToken" order by key_alias;'
       key_alias        |                                  models                                  | max_budget | budget_duration | rpm_limit |   spend
------------------------+--------------------------------------------------------------------------+------------+-----------------+-----------+-----------
 aplicacao-helpdesk     | {classificacao-ticket,sugestao-resposta,relatorio-temas,extracao-pedido} |         50 | 30d             |           |         0
 demonstracao-limite    | {classificacao-ticket}                                                   |            |                 |         1 | 0.0001475
 demonstracao-orcamento | {classificacao-ticket}                                                   |    0.00013 | 30d             |           |         0
```

**Orçamento.** A chave `demonstracao-orcamento` tem teto de US$ 0,00013, e uma classificação custa
US$ 0,0001375 (preços do `provider-fake`). O roteiro:

```
$ export M="Authorization: Bearer $LITELLM_MASTER_KEY"
$ curl -s -H "Authorization: Bearer $GOVERNANCE_BUDGET_KEY" -H 'Content-Type: application/json' \
    -d '{"model":"classificacao-ticket","messages":[{"role":"user","content":"TASK: classify\npedido"}]}' \
    localhost:4000/v1/chat/completions -o /dev/null -w '1a chamada: %{http_code}\n'
1a chamada: 200                      # passou e consumiu 0,0001375, acima do teto
$ sleep 6                            # o gateway grava o gasto de forma assíncrona (medido: ~3 s)
$ curl -s -H "Authorization: Bearer $GOVERNANCE_BUDGET_KEY" -H 'Content-Type: application/json' \
    -d '{"model":"classificacao-ticket","messages":[{"role":"user","content":"TASK: classify\npedido"}]}' \
    localhost:4000/v1/chat/completions
{"error":{"message":"Budget has been exceeded! Key=demonstracao-orcamento (sk-...fake) Current cost: 0.0001375, Max budget: 0.00013","type":"budget_exceeded","code":"429"}}
```

**Limite de requisições.** A chave `demonstracao-limite` aceita uma requisição por minuto:

```
$ curl -s ... -H "Authorization: Bearer $GOVERNANCE_RATE_KEY" ... -o /dev/null -w '1a chamada: %{http_code}\n'
1a chamada: 200
$ curl -s ... -H "Authorization: Bearer $GOVERNANCE_RATE_KEY" ...
{"error":{"message":"Rate limit exceeded ... rpm_limit: 1","type":"rate_limit_exceeded","code":"429"}}
```

**E o provider não é incomodado.** O registro de chamadas do `provider-fake` não cresce com as
requisições recusadas: medido no mesmo roteiro, uma chamada ao provider antes e uma depois da
recusa, tanto no orçamento quanto no limite de requisições. As recusas são do gateway, antes de
qualquer chamada a modelo.

Duas notas de honestidade sobre a ferramenta, ambas no ADR 0002: o gasto só é conferido depois de
estar registrado no banco (o LiteLLM grava de forma assíncrona, ~3 s), então o roteiro espera esse
registro entre a primeira chamada e a segunda; e o limite de requisições é uma janela de tempo,
conferida na hora, sem essa carência.

## Fluxos

*(em construção)* — MR7.

## Troca de modelo

O modelo físico por trás de uma capacidade lógica vive em `gateway/config.yaml`, no bloco
`litellm_params` da capacidade. Para trocar:

1. edite a capacidade em `gateway/config.yaml` (por exemplo, em `classificacao-ticket`, troque
   `model: openai/gpt-fake-large` + `api_base: http://provider-fake:8090/openai/v1` +
   `api_key: os.environ/FAKE_OPENAI_KEY` pelos equivalentes de `anthropic/claude-fake-large`, com os
   preços da tabela do provider simulado);
2. reinicie só o gateway: `docker compose restart gateway`;
3. confirme na chamada seguinte:
   `curl -s "localhost:8090/admin/calls?last=1"` mostra o novo modelo físico.

Nada em `app/` é alterado, e o serviço `app` não é reconstruído nem reiniciado — `docker inspect`
no container do `app` mantém o mesmo horário de início.

Verificação feita em 23/12/2026 (`classificacao-ticket` de `gpt-fake-large` para `claude-fake-large`):

```
$ docker inspect --format '{{.State.StartedAt}}' $(docker compose ps -q app)
2026-12-23T17:45:08.501940155Z          # antes da troca
# edição de gateway/config.yaml + docker compose restart gateway
$ curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
    -d '{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
status=200 total=1.869s {"ticket_id":"TK-00042","category":"delivery","priority":"high"}
$ curl -s "localhost:8090/admin/calls?last=1"
anthropic claude-fake-large classify 200
$ docker inspect --format '{{.State.StartedAt}}' $(docker compose ps -q app)
2026-12-23T17:45:08.501940155Z          # inalterado: o app não foi reiniciado
```

## Roteiro de governança

*(em construção)* — MR6.

## Mapa de decisões

*(em construção)* — MR8.
