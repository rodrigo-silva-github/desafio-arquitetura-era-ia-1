# 0008. Política corporativa de uso de modelos: fronteira única, provedores aceitos e teto de gasto

- Status: aceita
- Data: 2026-12-23
- Nível: corporativa

## Contexto

Esta é a decisão que vale *além* deste repositório — a que diz qual problema a empresa resolve com IA,
quem participa dela e quanto tempo ela deve durar. Ela é o molde das decisões de solução registradas nos
ADRs 0002, 0003, 0005 e 0006.

O diagnóstico mostrou o custo de não tê-la. Na aplicação recebida, cada feature escolhia o seu provedor
dentro do código (`config.py` com os nomes físicos, um cliente de SDK por provedor): quatro pontos de
decisão de infraestrutura, nenhuma política. O resultado medido:

- **não havia teto de gasto visível.** O pedido do mês inteiro morreu em `504` aos 30,05 s e o servidor
  continuou trabalhando: 18 lotes depois do erro, ~US$ 0,46 gastos numa resposta que ninguém recebeu
  (139.943 tokens de entrada a mais). Ninguém foi avisado; nada recusou.
- **a instabilidade de um provedor derrubava metade do produto.** Com um provedor em `error_500`, as
  features daquele provedor passaram a responder `500`; com ele travado, `504` na borda. Não havia
  política de continuar por outro caminho, nem de falhar com clareza.
- **a credencial do provedor estava na aplicação**, replicada em cada serviço que precisasse dela.

## Opções

1. **Cada aplicação decide seu provedor, com a própria credencial.** Status quo. Rejeitada: sem
   inventário, sem teto e sem política de indisponibilidade, o custo é invisível e cada feature tem um
   modo diferente de falhar.
2. **Não usar IA em produção até haver controle total de custo.** Rejeitada: o produto do cenário é um
   helpdesk que já usa IA nas quatro features; prender a funcionalidade não é a decisão de arquitetura
   que o problema pede.
3. **Capacidade de IA governada numa fronteira única e self-hosted.** Escolhida.

## Decisão

1. **Lista de provedores aceitos.** Somente provedores declarados numa lista revisável podem atender
   capacidades, e todos são alcançados por uma fronteira de governança self-hosted — nenhuma aplicação
   fala com provedor de modelo diretamente, nem guarda o nome físico do modelo.
2. **Credencial de provedor é ativo da plataforma, não da aplicação.** Chave de provedor existe apenas
   na fronteira; serviço de aplicação não recebe chave de provedor por variável, `env_file` ou arquivo.
3. **Teto e limite por consumidor.** Toda capacidade é consumida com uma chave virtual com orçamento e
   limite de requisições. A recusa por teto ou por limite acontece **antes** de o provedor ser
   incomodado, e é visível para quem chamou.
4. **Teto inicial desta fase: US$ 50 por mês para a aplicação do helpdesk**, revisável; estourado o teto,
   a chamada é recusada, nunca silenciada.
5. **Um provedor fora não pode derrubar uma funcionalidade.** Continuar por um destino equivalente é
   política declarada por capacidade; onde continuar não é seguro (o que alimenta automação sem revisão
   humana), a resposta é erro explícito com motivo — nunca uma espera que termina em `504`.
6. **Retry acontece num lugar só** (a fronteira). Repetir em mais de uma camada multiplica custo, como o
   registro de chamadas mostrou (3 registros por chamada única, com os SDKs repetindo por conta própria).

## Consequências

- As decisões de solução passam a ser consequência desta: um gateway self-hosted existe por causa dela
  (ADR 0005), a governança de chaves e orçamento precisa de estado durável (ADR 0002), a política de
  fallback é decisão de produto por feature (ADR 0003) e a aplicação conhece apenas capacidades lógicas,
  nunca modelos físicos (ADR 0006).
- Mudar de provedor, ou aposentar um deles, deixa de ser um projeto de código: é uma linha na lista e um
  reinício da fronteira.
- Custo e inventário de modelos passam a ter um dono único e um número conferível; a discussão de gasto
  com IA deixa de ser caso a caso em cada time.
- Custo assumido: uma peça de infraestrutura a operar (a fronteira) e a dependência dela para toda
  chamada de modelo — mitigada por ela ser self-hosted, versionada no repositório e declarada no compose.

## Evidência

- O que acontece sem esta política está medido na seção "Diagnóstico da v1" do README (custo depois do
  `504`; um provedor fora derruba features; nome físico e credencial dentro da aplicação).
- O efeito observável da política está no "Roteiro de governança" do README: uma requisição recusada por
  orçamento e outra por limite de requisições, **sem** que o número de chamadas registradas em
  `/admin/calls` aumente — a recusa é da fronteira, antes do provedor.
- `grep -rE "gpt-fake|claude-fake" app/` sem resultado e o serviço `app` sem chave de provedor: a
  aplicação não conhece provedor nem modelo físico.
