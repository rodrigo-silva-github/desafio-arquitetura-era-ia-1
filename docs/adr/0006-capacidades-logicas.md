# 0006. Quatro capacidades lógicas, uma por feature

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

A fronteira entre a aplicação e o modelo precisa de um vocabulário próprio: a aplicação não pode
conhecer nome físico de modelo (critério do requisito 5), e a política de infraestrutura (provedor,
modelo, timeout, tentativas, fallback, preço) precisa caber em um lugar só.

A pergunta de arquitetura é quantas capacidades existem e a que cada uma corresponde. O helpdesk tem
quatro features com exigências diferentes: uma que o cliente espera na tela (F1), uma cujo texto o
atendente lê enquanto é escrito (F2), uma que agrega milhares de tickets em minutos (F3) e uma que
alimenta automação sem revisão humana (F4).

## Opções

1. **Uma capacidade por feature (quatro):** `classificacao-ticket`, `sugestao-resposta`,
   `relatorio-temas` e `extracao-pedido`. Escolhida.
2. **Uma capacidade genérica (`texto`) para tudo.** Rejeitada: impede política por feature — fallback
   com modelo fraco só onde ele é aceitável (F4 não aceita), modelo maior onde a qualidade decide
   (F2, F3) e menor onde a saída é curta e de valores fixos (F1), além de orçamento e limite por
   capacidade.
3. **Uma capacidade por task do protocolo do modelo (`classify`, `suggest`, `topics`, `extract`).**
   Rejeitada: são detalhes de como falamos com o modelo, não nomes do negócio; mudar a tarefa não é
   mudar a capacidade, e o mesmo conjunto de tarefas poderia servir a duas capacidades.

## Decisão

Quatro capacidades, uma por feature, com nomes próprios em português. A aplicação só conhece o nome
lógico (vive em `app/helpdesk/config.py`); o mapeamento para modelo físico, os preços, o destino
equivalente, o modelo fraco e os timeouts por tentativa vivem em `gateway/config.yaml`. A tabela de
capacidades do README é a vista pública dessa decisão, e a política de fallback de cada uma está no
ADR 0003.

O contrato da porta aceita qualquer implementação que saiba responder `gerar` (texto inteiro) e
`gerar_em_trechos` (texto em pedaços): capacidade lógica não é o mesmo que modo de execução, e a F2 usa
as duas formas da mesma capacidade em recortes diferentes do caminho.

## Consequências

- Quatro grupos de modelo no gateway, cada um com até três destinos (primário, equivalente, fraco);
  a troca de modelo físico é uma linha em `config.yaml`, sem tocar em `app/`.
- A aplicação não sabe se por trás de `sugestao-resposta` responde um `large` do provedor A, um `large`
  do provedor B ou um `mini` — e não precisa saber.
- Orçamento, limite de requisições e telemetria de custo passam a ser por capacidade, não por feature
  espalhada no código.

## Evidência

- `grep -rE "gpt-fake|claude-fake" app/`: nenhum resultado (nenhum nome físico na aplicação).
- `POST /admin/calls` do provider simulado: o nome lógico é o que a aplicação pede, e o registro mostra
  o modelo físico que respondeu por trás.
- `metrics/results/*.csv`: nenhum componente de feature importa o adaptador do gateway — só `main.py`,
  o ponto de composição.
