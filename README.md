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

Observado também, de brinde para a decisão de fallback: a saída mudou com o modelo menor. Para o mesmo
ticket, `gpt-fake-large` devolveu `{"category":"delivery","priority":"high"}` e `gpt-fake-mini` devolveu
`{"category":"other","priority":"medium"}`.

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

O script de métrica entra no MR3.

## Métrica

*(em construção)* — MR3.

## Tabela de capacidades

*(em construção)* — MR4/MR5.

## Tabela de fallback

*(em construção)* — MR6.

## Fluxos

*(em construção)* — MR7.

## Troca de modelo

*(em construção)* — MR4/MR5.

## Roteiro de governança

*(em construção)* — MR6.

## Mapa de decisões

*(em construção)* — MR8.
