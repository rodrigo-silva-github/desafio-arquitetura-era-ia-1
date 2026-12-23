# Da integração frágil à arquitetura resiliente: IA em produção num helpdesk

Fork de trabalho do desafio `desafio-arquitetura-era-ia-1`. O enunciado permanece disponível no
repositório base (`devfullcycle/desafio-arquitetura-era-ia-1`).

## Visão geral

A aplicação do helpdesk recebida (tag `v1-coupled`) tem as quatro features chamando o SDK de cada provider
direto de dentro do código, os nomes físicos dos modelos em `config.py`, as chaves dos providers no
ambiente do serviço `app` e tudo respondendo de forma síncrona. O diagnóstico mediu o preço disso: quatro
dores reproduzidas com comando, resultado observado e causa no código (seção abaixo).

A versão final desta branch:

- **`app/` não conhece provedor nem modelo físico.** As features dependem de uma porta
  (`app/helpdesk/ports.py`) e pedem capacidades lógicas; o único componente que fala com o gateway é
  `app/helpdesk/adapters/gateway.py`, e só o ponto de composição (`main.py`) o monta. Nenhuma chave de
  provedor existe no serviço `app`.
- **Toda chamada a modelo passa por um AI Gateway self-hosted** (serviço `gateway`, LiteLLM Proxy), com
  orçamento, limite de requisições, timeout, retry e fallback declarados por capacidade, e as chaves
  virtuais criadas pelo próprio `up`, sem passo manual.
- **O modo de execução de cada feature segue o contrato dela:** F1 e F4 síncronas, F2 em trechos
  (`text/event-stream`), F3 assíncrona (`202` + URL de status). O `504` da borda deixou de existir tanto
  no caminho normal quanto nos cenários de falha do provider.
- **Um provedor fora não derruba a feature:** o gateway troca para o destino equivalente do outro
  provider e, onde responder não é seguro, a aplicação falha de forma explícita, com motivo, dentro do
  orçamento da feature.

As tags `v1-coupled` e `v2-decoupled` marcam os estados intermediários exigidos pelo enunciado: a primeira
é a aplicação recebida, byte a byte (mesmo `app/` do commit base, com a suíte de caracterização em
`tests/`); a segunda já fala somente pelo gateway, ainda com os modos de execução originais. A versão
final está descrita nas seções Fluxos, Tabela de capacidades e Tabela de fallback.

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
  → F1 `200` em 1,249 s e o registro de `/admin/calls` mostra `"model": "gpt-fake-large"`, `"task": "classify"` (o restart não muda o código embutido)

docker compose up -d --build --wait app   # é preciso reconstruir a imagem: 14,9 s
  → F1 `200` em 0,456 s e o registro passa a mostrar `"model": "gpt-fake-mini"`, `"status": 200`, `"duration_ms": 375`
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

O script de métrica recebe a pasta `app/helpdesk/` de qualquer checkout e grava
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

### Verificação em clone limpo

O que o avaliador faz, replicado sobre um clone do próprio fork — sem passo manual, sem ajuste de
ambiente (registro cru em `docs/evidencias/mr8-verificacao-clone-limpo.txt`):

```
$ git clone https://github.com/rodrigo-silva-github/desafio-arquitetura-era-ia-1.git && cd desafio-arquitetura-era-ia-1
$ cp .env.example .env && docker compose up -d --build --wait
  subida completa em 41s
$ curl -s localhost:8000/health
  status=200 tempo=0.005s   {"status":"ok"}
$ docker compose run --rm tests
  22 passed in 69.05s
$ git worktree add .worktrees/v1 v1-coupled
$ docker run --rm -v "$PWD:/repo" -w /repo helpdesk-metrics \
    python metrics/coupling.py .worktrees/v1/app/helpdesk --name v1-coupled
  metrics/results/v1-coupled.csv idêntico ao versionado
```

O `.env.example` traz tudo o que a subida precisa (inclusive as chaves virtuais de demonstração, criadas
sem passo manual pelo serviço `governanca-chaves`), e a suíte roda contra o ambiente que acabou de subir.

## Métrica

A régua é a do requisito 3 do desafio, fixa, e vive em `metrics/coupling.py`: componente é cada
módulo `.py` de `app/helpdesk/` (exceto `__init__.py`), dependência é um import que resolve para
outro componente, `I = Ce / (Ce + Ca)`, `A` = classes que herdam de `typing.Protocol` ou `abc.ABC`
sobre o total de classes, `D = |A + I - 1|`. `A` conta apenas herança direta de `Protocol`/`ABC`
(leitura literal da régua), o que está registrado no ADR da métrica.

### v1-coupled — `metrics/results/v1-coupled.csv` e `.png`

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

### main — `metrics/results/main.csv` e `.png`

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| adapters.gateway | 1 | 1 | 0,50 | 0,00 | 0,50 |
| classification | 1 | 3 | 0,75 | 0,00 | 0,25 |
| config | 6 | 0 | 0,00 | 0,00 | **1,00** |
| extraction | 1 | 3 | 0,75 | 0,00 | 0,25 |
| main | 0 | 7 | 1,00 | 0,00 | 0,00 |
| ports | 5 | 0 | 0,00 | 1,00 | 0,00 |
| report | 1 | 4 | 0,80 | 0,00 | 0,20 |
| schemas | 5 | 0 | 0,00 | 0,00 | **1,00** |
| suggestion | 1 | 3 | 0,75 | 0,00 | 0,25 |
| tickets | 1 | 1 | 0,50 | 0,00 | 0,50 |

A medição da `main` é **igual à da v2-decoupled**, e isso é o esperado: os modos de execução mudaram o
*comportamento* entregue ao cliente (F2 em trechos, F3 assíncrona), não a estrutura de dependências da
aplicação. Nenhum componente novo apareceu:

- a porta ganhou uma segunda operação (`gerar_em_trechos`) e a F2 a consome em vez de `gerar` — a seta é a
  mesma (`suggestion` → `ports`);
- o estado das tarefas assíncronas vive em `report.py`, que já era o componente da feature, em vez de virar
  um componente novo (que, sem dependentes abstratos, cairia na zona de dor sem necessidade);
- `main.py` continua sendo o único ponto que monta o adaptador (Ce subiu de 5 para 7 na v1→v2 e não mudou
  agora);
- na `main`, a zona de dor tem exatamente as duas exceções declaradas — `config` e `schemas` —, e nem o
  componente que chama o gateway (`adapters.gateway`, `Ca = 1`) nem os componentes das features são
  exceção.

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
| timeout na aplicação (orçamento externo) | 12 s (F1, F4) · 20 s (F2, F3) | `app/helpdesk/config.py` |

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
| F1 classificar ticket | `200` em 6,4 s com o resultado do `mini` (a classificação medida é igual à do `large` em 16 textos) | erro explícito `503`, com motivo, em 9,2 s |
| F2 sugerir resposta | `200` **em trechos** com o texto do `mini`: primeiro pedaço em 5,6 s, texto mais curto (1.066 contra 2.424 caracteres do `large`), e o atendente revisa antes de enviar | `503` com motivo em 9,2 s, **antes de o fluxo começar** — o cliente não recebe um fluxo vazio |
| F3 relatório de temas | aceite `202` em 0,05 s e o relatório fica pronto em 9 s com o `mini` (lote de 150 tickets: mesmos 15 temas, mesmas contagens) | aceite `202` em 0,03 s e a tarefa chega a `failed`, com motivo, em 8,7 s — nunca presa em `running` |
| F4 extrair dados do pedido | **falha explícita** `503` em 5,5 s, com motivo: nenhum modelo fraco entra aqui | erro explícito `503`, com motivo, em 6,1 s |

As tentativas por destino (no máximo 2, como declarado acima) aparecem no registro de chamadas: com o
primário de uma capacidade em `error_500`, vêm dois registros `500` no primário seguidos de um sucesso no
destino equivalente do outro provider; com o primário travado, dois registros `504` seguidos do sucesso no
equivalente. O registro cru desses cenários está em `docs/evidencias/` (ver "Evidências" no fim do README).

Nenhuma linha desta tabela termina em `504` da borda, e nenhuma fica pendurada: o teto é o timeout
declarado da feature. A F4 não tem modelo fraco por causa do que ela alimenta (automação de troca sem
revisão humana): o `mini` errou 3 extrações em 16 textos reais, trocando o número do pedido pelo da
nota fiscal em dois casos.

## Roteiro de governança

Os dois efeitos exigidos — uma requisição recusada por **orçamento** e outra recusada por **limite de
requisições** — acontecem no gateway, antes de chegar ao provider. As chaves são criadas pelo próprio
`docker compose up` (serviço `governanca-chaves`), com os valores declarados no `.env`.

Estado das chaves depois da subida (gasto no momento da medição; o da chave de limite acumula, o da de
demonstração é zerado a cada subida):

```
$ docker compose exec -T postgres psql -U gateway -d gateway -c \
    'select key_alias, models, max_budget, budget_duration, rpm_limit, spend
     from "LiteLLM_VerificationToken" order by key_alias;'
       key_alias        |                                  models                                  | max_budget | budget_duration | rpm_limit |   spend
------------------------+--------------------------------------------------------------------------+------------+-----------------+-----------+-----------
 aplicacao-helpdesk     | {classificacao-ticket,sugestao-resposta,relatorio-temas,extracao-pedido} |         50 | 30d             |           |         0
 demonstracao-limite    | {classificacao-ticket}                                                   |            |                 |         1 | 0.000285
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

Três notas de honestidade sobre a ferramenta, todas no ADR 0002: o gasto só é conferido depois de
estar registrado no banco (o LiteLLM grava de forma assíncrona, ~3 s), então o roteiro espera esse
registro entre a primeira chamada e a segunda; o limite de requisições é uma janela de tempo,
conferida na hora, sem essa carência; e o provisionamento **zera** o gasto da chave de demonstração a
cada subida, para o roteiro começar sempre do mesmo ponto — se você já rodou este roteiro uma vez,
`docker compose up -d --wait` de novo devolve a chave ao estado inicial.

## Fluxos

O modo de execução de cada feature foi escolhido pelo que o consumidor faz com a resposta — a lista
completa de alternativas descartadas está em `docs/adr/0004-modos-de-execucao.md`. Tudo abaixo foi
medido pela borda (`localhost:8000`), com o provider simulado em modo `normal`.

### F1 — classificar ticket (síncrona)

Resultado completo numa resposta. Orçamento: 3 s — medido: 1,35 s.

```
$ curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
    -d '{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
{"ticket_id":"TK-00042","category":"delivery","priority":"high"}
```

### F2 — sugerir resposta (streaming)

O atendente lê enquanto o texto é escrito. Orçamento: **o primeiro pedaço em até 1,5 s** — medido:
0,84 s, contra 33,5 s do texto inteiro (607 pedaços, 2.424 caracteres: o mesmo texto que a v1
devolvia de uma vez, depois de 16,2 s de tela parada).

Consumo: `Content-Type: text/event-stream`; cada pedaço chega como `data: {"chunk": "..."}`, na
ordem, e o fluxo fecha com `event: end`.

```
$ curl -N -s -X POST localhost:8000/tickets/reply-suggestion -H "Content-Type: application/json" \
    -d '{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
data: {"chunk": "Olá! Sinto muito pelo atraso"}
data: {"chunk": " na entrega do seu pedido #481516"}
...
event: end
data: {"ticket_id": "TK-00042"}
```

Se a geração morrer no meio (o `200` já foi enviado, então não há mais status para mudar), o fluxo
termina assim — é o que o modo `midstream_error` do provider simulado provoca:

```
event: error
data: {"ticket_id": "TK-00042", "message": "A geração foi interrompida no meio; o texto acima pode estar incompleto"}
```

Uma recusa na entrada (capacidade fora, orçamento, limite de requisições) não chega como evento: o
primeiro pedaço é pedido antes de o fluxo começar, então o cliente recebe `503` com o motivo.

### F3 — relatório de temas (assíncrona)

O painel pede, recebe o aceite e volta depois. Orçamento: **o aceite em até 1 s** — medido: 0,03 s
para um dia e 0,04 s para o mês inteiro (5.000 tickets, que na v1 morriam em `504` aos 30,05 s).

```
$ curl -s -i -X POST localhost:8000/reports/topics -H "Content-Type: application/json" \
    -d '{"start":"2026-08-01","end":"2026-08-31"}'
HTTP/1.1 202 Accepted
location: /reports/topics/status/5dcbd91b94ad
retry-after: 5

{"state": "pending", "status_url": "/reports/topics/status/5dcbd91b94ad", "result_url": "/reports/topics/5dcbd91b94ad"}

$ curl -s localhost:8000/reports/topics/status/5dcbd91b94ad      # enquanto roda
{"state": "running", "progress": "1800/5000"}

$ curl -s -i localhost:8000/reports/topics/status/5dcbd91b94ad   # quando fica pronta
HTTP/1.1 303 See Other
location: /reports/topics/5dcbd91b94ad

$ curl -s localhost:8000/reports/topics/5dcbd91b94ad             # o resultado (o de sempre)
{"start": "2026-08-01", "end": "2026-08-31", "total_tickets": 5000, "topics": [...]}
```

As chamadas que produziram o relatório ficam registradas em `/admin/calls`: o mês inteiro são 34 chamadas
`topics` (34 lotes de 150 tickets, todas em `anthropic/claude-fake-large`, `status` 200), e o resultado
entregue tem `total_tickets: 5000`. O registro cru está em `docs/evidencias/mr7-mes.txt`.

Quando a tarefa não consegue terminar, a consulta devolve o estado de falha com o motivo e nunca fica
presa em `running` — medido: a tarefa chega a `failed` em 8,7 s com os dois providers inteiros fora
(orçamento: 60 s).

```
$ curl -s localhost:8000/reports/topics/status/<id>
{"state": "failed", "progress": "0/137", "message": "a capacidade relatorio-temas nao esta disponivel no gateway no momento"}
```

### F4 — extrair dados do pedido (síncrona)

Como a F1: quem consome é uma automação, que precisa do resultado inteiro para decidir o próximo
passo. Medido: 1,12 s.

```
$ curl -s -X POST localhost:8000/tickets/extraction -H "Content-Type: application/json" \
    -d '{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
{"ticket_id":"TK-00042","order_number":"#481516","product":null,...}
```

É a única feature sem modelo fraco: com os dois `large` fora, ela devolve erro explícito com motivo
(a razão está no ADR da política de fallback).

### O que vale para as quatro

- Todo tráfego de modelo sai da aplicação por um único componente, `app/helpdesk/adapters/gateway.py`,
  e passa pelo gateway: `POST /admin/calls` do provider simulado mostra todas as chamadas do sistema.
- Falha de gateway que a aplicação não consegue resolver vira `503` com motivo em português, sem nome
  de provedor nem de modelo físico — nenhuma rota termina em `504` da borda.
- Os três modos seguem o contrato de referência do enunciado (síncrono, streaming e
  asynchronous request-reply); os dois campos extras (`status_url`/`result_url` no aceite) estão
  documentados aqui.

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

Verificação feita em 23/12/2026 (`classificacao-ticket` de `openai/gpt-fake-large` para
`anthropic/claude-fake-large`, o bloco inteiro: modelo, `api_base`, chave e preços):

```
$ docker inspect --format '{{.State.StartedAt}}' $(docker compose ps -q app)
2026-12-23T18:37:27.621233074Z          # antes da troca
# edição de gateway/config.yaml + docker compose restart gateway
$ curl -s -X POST localhost:8000/tickets/classification -H "Content-Type: application/json" \
    -d '{"ticket_id":"TK-00042","text":"Meu pedido #481516 não chegou e já passou do prazo, urgente"}'
status=200 total=1.40s {"ticket_id":"TK-00042","category":"delivery","priority":"high"}
$ curl -s "localhost:8090/admin/calls?last=1"
[{"provider":"anthropic","model":"claude-fake-large","task":"classify","stream":false,
  "status":200,"input_tokens":19,"output_tokens":11,"duration_ms":1190}]
$ docker inspect --format '{{.State.StartedAt}}' $(docker compose ps -q app)
2026-12-23T18:37:27.621233074Z          # inalterado: o app não foi reiniciado nem reconstruído
```

Depois da verificação, `gateway/config.yaml` foi restaurado e o gateway reiniciado: `git diff --stat
gateway/config.yaml` volta sem diferença e o registro seguinte volta a mostrar `openai/gpt-fake-large`.

## Mapa de decisões

Cada decisão é um arquivo em `docs/adr/`, com contexto, opções consideradas, decisão e consequências
(`0000-template.md` é o molde). Os três níveis estão cobertos: uma decisão corporativa, cinco de solução
e duas de software.

| ADR | Nível | A decisão, em uma linha |
|---|---|---|
| `0008` política corporativa de uso de modelos | **corporativa** | Modelo é capacidade governada: provedores aceitos numa lista revisável, credencial é ativo da plataforma (nunca da aplicação), teto de gasto e limite por consumidor, recusa antes de o provedor ser incomodado, e um provedor fora não derruba funcionalidade |
| `0005` gateway self-hosted como serviço do compose | solução | O gateway é um serviço do compose (LiteLLM Proxy, imagem fixada); a aplicação só conhece nomes lógicos e fala o protocolo OpenAI apenas com ele |
| `0006` quatro capacidades lógicas | solução | Uma capacidade por feature, com nome próprio; mapeamento para modelo físico, preços e cadeia de fallback vivem no gateway |
| `0002` governança de chaves com banco | solução | Chaves virtuais com orçamento e limite, criadas pelo `up` sem passo manual (serviço `governanca-chaves` + `postgres`), com a limitação do gasto assíncrono declarada |
| `0003` política de fallback | solução | Destino equivalente por capacidade; modelo fraco só onde a feature aceita a perda (F1, F2, F3), com a evidência de qualidade por tarefa; F4 falha explícito |
| `0004` modos de execução por feature | solução | F1 e F4 síncronas, F2 em trechos, F3 assíncrona — cada escolha sustentada pelas perguntas da árvore de decisão (quem espera agora, cabe no orçamento, é consumível aos poucos) |
| `0001` suíte de caracterização como serviço | software | A suíte roda como serviço do compose, em um comando, contra a aplicação de verdade, sempre pela borda |
| `0007` leitura da métrica | software | Régua lida literalmente (e reproduzível pelo avaliador); `config` e `schemas` declarados estáveis por natureza; o que a métrica não prova fica registrado |

## Evidências

Os registros crus das medições citadas neste README e nos ADRs estão versionados em `docs/evidencias/` —
arquivos gerados pelos roteiros, sem edição posterior:

| Arquivo | O que registra |
|---|---|
| `diagnostico-v1/` | a linha de base da v1 e cada dor: `d1-report-504.txt` (o `504` do mês), `d1-calls-*.json` (o trabalho que continuou depois do erro), `d3-*` (provider derrubado e travado), `d4-f1-mini.json` (troca de modelo exigindo rebuild), `f1/f2/f3/f4-baseline` e `health.txt` |
| `mr6-fallback-e-governanca.txt` | oito cenários medidos: primário em `error_500`, primário travado, os dois `large` fora, os dois providers inteiros fora — cada um com o registro de tentativas no provider — e os dois roteiros de governança (orçamento e limite) |
| `mr7-fluxos-e-orcamentos.txt` | os orçamentos de tempo da versão final, medidos pela borda: linha de base, mês inteiro, fallback fraco, tudo fora e primário travado |
| `mr7-extras.txt` | o evento `error` no meio do fluxo (`midstream_error`) e a sequência de tentativas com o primário em `error_500` nos modos novos |
| `mr7-troca.txt` | a troca do modelo físico de uma capacidade: só config do gateway + restart do gateway, com o serviço `app` intacto |
| `mr7-mes.txt` | o relatório do mês inteiro (5.000 tickets) e as chamadas `topics` que o produziram, registradas em `/admin/calls` |
| `mr8-verificacao-clone-limpo.txt` | a verificação final: clone do fork, `cp .env.example .env`, `docker compose up -d --build --wait` (41 s), saúde `200`, a suíte (22 testes) e a reprodução dos dois CSVs de métrica |
| `mr9-governanca.txt` | a reentrada com a chave de demonstração já gasta: uma chamada que consome acima do teto e a subida seguinte, com `up --wait` saindo com `0` e o serviço de chaves com `Exited (0)` |
