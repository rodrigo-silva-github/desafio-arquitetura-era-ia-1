# 0002. Governança de chaves com banco e provisionamento automático

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

O requisito 5 pede pelo menos uma chave com orçamento (budget) e uma com limite de requisições, e
pede que uma requisição fora do limite seja **recusada pelo gateway antes de chegar ao provider**.
Pede também que a aplicação use uma chave do próprio gateway, e que as chaves sejam criadas **sem
passo manual** — o fluxo do avaliador é `cp .env.example .env` e `docker compose up`.

O gateway escolhido (LiteLLM Proxy) faz orçamento e limite por chave virtual, e guarda as chaves e o
gasto acumulado de cada uma **no banco**. Sem banco, o gateway só aceita a chave mestra: não existe
chave por aplicação, nem teto de gasto, nem limite de requisições. E as chaves virtuais são criadas
pela API administrativa do gateway (`POST /key/generate`), normalmente à mão no painel — o que
contraria "sem passo manual".

## Opções consideradas

1. **Sem banco, só com a chave mestra.** Nada a operar; mas não há orçamento nem limite por chave, e
   a chave que a aplicação usa teria que ser a mestra. Não atende ao requisito.
2. **Banco, com as chaves criadas à mão** (painel ou `curl` no README). Atende o efeito observável,
   mas exige um passo manual depois do `up` — e a primeira requisição poderia chegar antes da chave
   existir. Não atende ao "sem passo manual".
3. **Banco, com um serviço de provisionamento que cria as chaves a partir do `.env` no `up`**
   (escolhida). O efeito acontece dentro do `docker compose up`, com os valores declarados no
   `.env`, sem ninguém abrir o painel; a aplicação só atende depois que as chaves existem.

## Decisão

Adotar a opção 3, com dois serviços a mais no compose, além de `postgres`:

- **`postgres`** — estado da governança: as chaves virtuais e o gasto acumulado de cada uma. É o que
  permite existir orçamento e limite de requisições (requisito 5). É um banco local do compose, com
  volume próprio; não é um serviço externo.
- **`governanca-chaves`** — cria as chaves virtuais a partir do `.env`
  (`GATEWAY_API_KEY`, `GOVERNANCE_BUDGET_KEY`, `GOVERNANCE_RATE_KEY`), com o valor fixo declarado, e
  sai. É idempotente: rodar de novo não duplica nada; o que já existe é mantido.

O serviço `app` declara `depends_on: governanca-chaves: condition: service_completed_successfully`,
para que a primeira requisição nunca chegue antes da governança estar aplicada. O `DATABASE_URL` do
gateway e a senha do banco saem do `.env` (`POSTGRES_PASSWORD`), como as outras configurações.

Lugar de cada mecanismo (o requisito pede que o ADR diga onde ele está):

| Mecanismo | Onde mora |
|---|---|
| Orçamento por chave | gateway (LiteLLM, com o gasto no banco) |
| Limite de requisições por chave | gateway (LiteLLM) |
| Recusa antes de chegar ao provider | gateway |
| Provisionamento das chaves | serviço `governanca-chaves` |
| Chave da aplicação | `app/` só recebe `GATEWAY_API_KEY`; não conhece chave de provider |

## Consequências

- Dois serviços e um volume a mais para operar. O volume é a única peça com estado que sobrevive ao
  `down`/`up`; um `docker compose down -v` recria tudo do zero (e o serviço de chaves repõe as
  chaves na próxima subida).
- O gateway passa a depender do banco para subir: banco fora do ar impede o gateway de atender. É
  dependência dura, aceita e limitada ao que o requisito exige.
- As chaves têm valor fixo declarado no `.env`. É o que permite o roteiro do README demonstrar a
  recusa com `curl` e, ao mesmo tempo, a criação automática (o avaliador não precisa copiar chave
  nenhuma do painel).
- O LiteLLM exige `LITELLM_SALT_KEY` para cifrar as chaves no banco; ela passa a existir no `.env`,
  com valor local.
- Preços declarados no `model_list` são obrigatórios: sem eles o gateway calcula custo zero para os
  modelos simulados e nenhum orçamento estoura.

## Limitação da ferramenta e como foi resolvida

O LiteLLM registra o **gasto de forma assíncrona**: depois de uma chamada, o valor gasto leva segundos
para aparecer no banco, e o orçamento é conferido contra o gasto **já registrado**. Consequência
medida: com a chave de demonstração zerada, a primeira chamada passa e consome mais que o teto, mas
uma segunda chamada logo em seguida **também passa** (o gasto ainda não chegou ao banco). Quando o
gasto alcança o banco, a recusa acontece como esperado:

```
HTTP 429 {"error":{"message":"Budget has been exceeded! Key=demonstracao-orcamento ..., Current cost: 0.0001375, Max budget: 0.00013","type":"budget_exceeded","code":"429"}}
```

O efeito exigido — requisição fora do limite recusada pelo gateway, antes de chegar ao provider —
acontece; o que não é determinístico é o *momento* do registro. Resolução na nossa parte, sem desistir
do efeito: o serviço `governanca-chaves` **zera o gasto** da chave de demonstração a cada subida
(`POST /key/{chave}/reset_spend` com `reset_to: 0.0`, aceito porque o valor é menor ou igual ao gasto
corrente), de modo que a chave nasce zerada e o roteiro do README fica determinístico: a primeira
chamada passa (200) e consome acima do teto, o roteiro espera o registro (~3 s) e a segunda é recusada.

Duas consequências medidas da escolha: o gasto zerado vale para a próxima subida — o registro
assíncrono de uma chamada anterior pode chegar ao banco depois do reset; e o provisionamento é
idempotente, inclusive nesse cenário: subir de novo com a chave já gasta continua subindo, com o
serviço saindo com `0` (evidência em `docs/evidencias/mr9-governanca.txt`). Zerar é o caminho seguro:
pedir um `reset_to` **acima** do gasto corrente é recusado pelo gateway e derrubaria a subida.

O limite de requisições não tem esse problema: é uma janela de tempo conferida na hora — a segunda
chamada no mesmo minuto devolve `429` com `Limit type: requests`, e nenhuma das chamadas recusadas
(por orçamento ou por limite) chega ao provider.

## Evidência

- Log do serviço de chaves (`docker compose logs governanca-chaves`): as três chaves criadas (e, nas
  subidas seguintes, reconciliadas, com o gasto da chave de demonstração zerado).
- `GET /key/list` no gateway: as três chaves com `max_budget`/`budget_duration`, `rpm_limit` e os
  modelos permitidos.
- Roteiro de governança do README: com a chave de orçamento, a segunda chamada é recusada; com a
  chave de limite (rpm = 1), a segunda chamada no mesmo minuto é recusada — e em nenhum dos dois
  casos a contagem de chamadas em `/admin/calls` aumenta.
- Reentrada com o gasto já registrado (`docs/evidencias/mr9-governanca.txt`): uma chamada com a chave
  de demonstração, e uma subida em seguida — `docker compose up -d --wait` sai com `0`,
  `governanca-chaves` sai com `Exited (0)` e a aplicação continua respondendo (`health` 200).
