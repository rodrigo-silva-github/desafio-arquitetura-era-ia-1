# Plano de refatoração

Da `v1-coupled` (tudo acoplado ao SDK do provedor, nomes físicos de modelo no código) para uma
aplicação que pede capacidades lógicas ao AI Gateway, com as features dependendo de uma porta e a
métrica como critério de pronto.

Medições citadas aqui: `metrics/results/v1-coupled.csv` (estado inicial) e a medição do estado do
piloto, registrada nesta página. A régua é a de `metrics/coupling.py`.

## 1. Componentes-alvo e estratégia

| Componente | Situação na v1 | Estratégia | Por quê |
|---|---|---|---|
| `llm` (D = 0,80) | O único que fala com provedor: dois clientes de SDK, chave e base URL fixos; importado por quatro features | **Inverter a dependência**: tirar do meio. Vira uma porta (`ports`) mais um adaptador (`adapters.gateway`) | É o ponto de instabilidade do sistema (I = 0,20 com Ca = 4) e, ao mesmo tempo, o mais concreto (A = 0). Enquanto ele existir, cada feature depende do formato de API e da credencial de um provedor |
| `classification`, `suggestion`, `extraction`, `report` (features) | Cada uma importa `llm` e `config` | Passam a depender de `ports.CapacidadeLLM` (recebido por injeção) e a pedir a capacidade pelo **nome lógico** | Aumentar A sem inventar classe abstrata onde não há: a abstração real é a porta que elas consomem (composição, não herança) |
| `config` (D = 1,00) | Chaves dos provedores, base URLs, nomes de modelo físico | Perde chave de provedor, base URL de provedor e nome físico. Mantém só o nome lógico de cada capacidade e o endereço do gateway | O que é volátil (credencial, provedor, modelo) sai; o que é decisão da aplicação (qual capacidade cada feature usa) fica |
| `schemas` (D = 1,00) e `tickets` (D = 0,50) | Tipos de valor e leitura local de arquivo | **Não mexer** | São estáveis por natureza: caem na zona de dor pela fórmula, não por problema real. Declarados como exceção no ADR da métrica, com justificativa |
| `main` (I = 1,00) | Monta as features | Vira o **ponto de composição**: é o único que conhece `adapters.gateway` | O critério pede que o código que chama o gateway fique em um componente só e que nenhuma feature o importe; montar é papel de quem compõe |

**Critério de pronto (baseado na métrica e nos testes):**

1. nenhum componente na zona de dor (`A < 0,5`, `I < 0,5`, `D ≥ 0,5`), exceto `config` e `schemas`,
   declarados estáveis por natureza no ADR da métrica;
2. `llm` deixa de existir; as features dependem de `ports` e nenhuma importa `adapters.gateway`;
3. o código que chama o gateway existe em um componente só (`adapters.gateway`), com `Ca = 1`
   vindo de `main`;
4. a suíte de caracterização passa sem alteração em toda etapa intermediária.

## 2. Plano original (escrito antes do piloto)

Ordem prevista: extrair a porta e o adaptador e, no mesmo passo, migrar as quatro features e apagar
`llm`; depois disto, medir e marcar a tag `v2-decoupled`. O piloto seria em `llm`, com a medição
antes (a da `v1-coupled`) e depois.

## 3. Piloto — o componente escolhido: `llm`

Feito antes de escalar, porque é o componente que a métrica aponta como o problema real e o que
todas as features importam.

O que foi entregue no piloto:

- `app/helpdesk/ports.py`: `CapacidadeLLM(Protocol)`, com `gerar(capacidade, task, conteudo) -> str`.
- `app/helpdesk/adapters/gateway.py`: `GatewayLLM`, que implementa a porta falando o protocolo
  OpenAI **apenas** com o gateway (uma chave do gateway, nome lógico de capacidade), com timeout
  explícito.
- `gateway/config.yaml` + serviço `gateway` no compose: quatro capacidades lógicas
  (`classificacao-ticket`, `sugestao-resposta`, `relatorio-temas`, `extracao-pedido`), chaves dos
  provedores só no gateway, preços por token declarados.
- `llm` **não foi apagado** nesta etapa: as features continuam nele até a migração escalar.

### Medição antes (v1) e depois (piloto)

Antes — `metrics/results/v1-coupled.csv`:

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| llm | 4 | 1 | 0,20 | 0,00 | 0,80 |
| config | 6 | 0 | 0,00 | 0,00 | 1,00 |
| schemas | 5 | 0 | 0,00 | 0,00 | 1,00 |
| tickets | 1 | 1 | 0,50 | 0,00 | 0,50 |
| classification / extraction / suggestion | 1 | 3 | 0,75 | 0,00 | 0,25 |
| report | 1 | 4 | 0,80 | 0,00 | 0,20 |
| main | 0 | 5 | 1,00 | 0,00 | 0,00 |

Zona de dor: `llm`, `config`, `schemas`.

Depois do piloto (mesma régua, sobre o código do piloto):

| componente | Ca | Ce | I | A | D |
|---|---|---|---|---|---|
| **ports** (novo) | 1 | 0 | 0,00 | 1,00 | **0,00** |
| **adapters.gateway** (novo) | 0 | 1 | 1,00 | 0,00 | **0,00** |
| llm | 4 | 1 | 0,20 | 0,00 | 0,80 |
| config | 6 | 0 | 0,00 | 0,00 | 1,00 |
| schemas | 5 | 0 | 0,00 | 0,00 | 1,00 |
| demais | — | — | — | 0,00 | inalterado |

O piloto provou o caminho de dependência (porta com A = 1 e D = 0; adaptador sem ninguém na zona de
dor), e ainda assim `llm` segue com D = 0,80: enquanto as features não mudarem, a dor continua lá.

### Como o piloto foi aceito (verificação, não opinião)

- **Comportamento externo intacto**: `docker compose run --rm tests` → `18 passed in 29.50s`.
- **Paridade byte a byte**: a sugestão devolvida pela capacidade `sugestao-resposta` pelo caminho
  novo (`GatewayLLM` dentro do container da aplicação) tem `sha256`
  `8c7cdf1b6346f0aecf30cc1d8afb0e0dcf63702a07dceba43524a8024ae78c8d`, **idêntico** ao texto fixado
  pela suíte de caracterização em `tests/characterization/expected/f2-suggestion.txt` (2.424
  caracteres). A F1 pela capacidade `classificacao-ticket` devolveu
  `{"category": "delivery", "priority": "high"}`, igual à v1.
- **A chamada foi mesmo pelo gateway**: `POST /admin/calls` mostra
  `openai gpt-fake-large classify 200` e `anthropic claude-fake-large suggest 200` chegando ao
  provider simulado a partir do gateway (nada de SDK direto na aplicação).

## 4. Revisão 1 do plano (o que mudou depois do piloto)

1. **Não apagar `llm` no mesmo passo.** O plano original extraía a porta e já migrava tudo. O piloto
   mostrou que a medição não se mexe enquanto as features não mudarem (`llm` continua com D = 0,80
   com o adaptador já pronto). Então a remoção de `llm` vira o último passo da migração, não o
   primeiro — e a suíte de caracterização acompanha cada passo.
2. **O critério de pronto ganhou o `Ca` do adaptador.** No piloto, `adapters.gateway` tem
   `Ca = 0` (ninguém o importa) e `I = 1,00`: pronto por fórmula, mas ainda inútil. Passa a valer
   "`adapters.gateway` com `Ca = 1`, vindo de `main`", exatamente o que o critério de aceite do
   desafio pede.
3. **Orçamento de latência medido, não suposto.** A chamada pela capacidade leva ~2,49 s de ponta a
   ponta (contra 1,09 s do mesmo pedido direto no provedor, medido em `/admin/calls`): o gateway
   acrescenta cerca de 1,4 s de sobrecarga. Como a F1 tem 3 s de orçamento, o timeout explícito do
   adaptador fica abaixo disso (8 s para as features longas, menor para a F1) e o número de
   tentativas por destino tem de continuar em uma — retry a mais estouraria o orçamento da F1 antes
   de chegar ao fallback.
4. **Gate novo para aceitar cada passo**: além da suíte de caracterização, comparar o `sha256` das
   saídas longas com o que está fixado na suíte. O formato do prompt (`TASK: <task>\n<conteúdo>`) é
   parte do contrato observável, porque é ele que faz o provedor determinístico devolver o mesmo
   texto.

## 5. Handoff para o agente de IA (escalar a refatoração)

O piloto **não** é entregue ao agente como crédito: a partir dele, o agente recebe o trabalho
repetitivo de migrar as quatro features e limpar a configuração, com o juiz já pronto.

O que vai para o agente (MR `refactor/desacoplar-app`):

- os arquivos-alvo (`classification.py`, `suggestion.py`, `extraction.py`, `report.py`, `main.py`,
  `config.py`, `llm.py`) e as portas/adaptador já existentes;
- a ordem dos passos e o critério de pronto da seção 1, com os números a atingir;
- a suíte de caracterização como rede de segurança, e a instrução explícita de **não** tocar em
  `tests/characterization/` (a suíte tem de ser idêntica entre `v1-coupled` e `v2-decoupled`);
- as restrições não negociáveis: nenhum nome físico de modelo em `app/`, nenhuma chave de provedor
  em `app/` nem no ambiente do serviço `app`, toda chamada de modelo pelo gateway.

Como o que o agente produzir será aceito ou rejeitado:

1. `docker compose run --rm tests` tem de passar sem nenhuma alteração na suíte;
2. a medição com `metrics/coupling.py` tem de bater com o critério de pronto (nenhuma zona de dor
   com exceção de `config` e `schemas`; `llm` removido; `adapters.gateway` com `Ca = 1`; nenhuma
   feature importando o adaptador);
3. `grep -rE "gpt-fake|claude-fake" app/` e `grep -rE "FAKE_OPENAI_KEY|FAKE_ANTHROPIC_KEY" app/`
   têm de voltar vazios;
4. `sha256` das saídas longas igual ao que a suíte fixa.

O resultado do handoff (o que o agente produziu, o que foi rejeitado e por quê) é registrado na
seção 6 deste documento, no MR de escalada.

## 6. Registro do handoff (a preencher no MR de escalada)

*(em construção)* — MR5.
