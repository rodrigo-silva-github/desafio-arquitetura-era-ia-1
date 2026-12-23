# 0007. Como a métrica de acoplamento é lida (e o que ela não prova)

- Status: aceita
- Data: 2026-12-23
- Nível: software

## Contexto

O requisito 3 fixa a régua: componente é cada módulo de `app/helpdesk/`, dependência é um import entre
componentes, `I = Ce / (Ce + Ca)`, `A` é a fração de classes abstratas e `D = |A + I − 1|`. A zona de dor
é `A < 0,5`, `I < 0,5` e `D ≥ 0,5` ao mesmo tempo, e o critério de aceite exige que na `main` nenhum
componente esteja nela, **exceto os declarados neste ADR como estáveis por natureza, com justificativa**
— e deixa explícito que o componente que chama o gateway e os componentes das features não podem ser
exceção.

Ou seja: a régua é dada; o que se decide aqui é a *leitura* dela, e onde ela mente.

## Decisões

### 1. A régua é lida literalmente

- Componente: cada módulo `.py` de `app/helpdesk/` (recursivo, para pegar `adapters/gateway.py`), exceto
  `__init__.py`.
- Dependência: um `import` que **resolve para um componente** — módulo, membro ou uso de pacote
  (`from .adapters.gateway import GatewayLLM` conta uma aresta, não várias), em qualquer nível do
  arquivo (imports relativos também contam; a primeira versão do script perdia `from .schemas import X`
  e foi corrigida).
- `A`: herança **direta** de `typing.Protocol` ou `abc.ABC` sobre o total de classes do componente.
  Herança de uma classe abstrata *que herda de `Protocol`* conta; uma classe só decorada, não. A leitura
  literal está aqui para que a métrica da v1 possa ser reconferida pelo avaliador e chegue ao mesmo CSV.
- Determinismo: a medição é por análise estática (AST), sem executar a aplicação, e o CSV sai ordenado e
  com o cabeçalho exato `component,ca,ce,i,a,d`. Isso é o que permite reproduzir o CSV da tag `v1-coupled`
  rodando o script da `main` sobre um worktree daquela tag.

### 2. As exceções declaradas, e por quê

Duas ficam na zona de dor pela fórmula, em todas as medições — inclusive na `main`:

| Componente | Ca | Ce | I | A | D | Por que é exceção |
| --- | --- | --- | --- | --- | --- | --- |
| `config` | 6 | 0 | 0,00 | 0,00 | 1,00 | Constantes da aplicação (nome lógico das capacidades, endereço do gateway, timeouts por capacidade). É estável por natureza: muda quando a aplicação muda de configuração, e é importado por quem precisa dela. |
| `schemas` | 5 | 0 | 0,00 | 0,00 | 1,00 | Modelos de dados da borda (entrada e saída das quatro features). Mesma razão: tipo de valor, estável, sem dependência de infraestrutura. |

Nenhum dos dois é o componente que chama o gateway, nem componente de feature, e nenhum tem classe que
deveria ser abstrata: são dados e constantes. `A = 0` neles é a leitura correta, não um defeito a
corrigir — e transformá-los em classes abstratas só para sair da zona de dor seria maquiagem da métrica.

Ficam de fora da exceção, e continuam observados normalmente: `adapters.gateway` (o único que chama o
gateway, `I = 0,50`), `ports` (`A = 1,00`) e as quatro features.

### 3. O que a métrica mostra, e o que ela não prova

A leitura que sustenta as decisões:

- `llm` (na v1: `I = 0,20`, `A = 0,00`, `D = 0,80`) era a dor real — o ponto instável que as quatro
  features importavam e o único que conhecia provedor, formato de API e credencial. Ele deixou de
  existir na `main`, substituído por `ports` (`A = 1,00`) e `adapters.gateway` (`Ca = 1`).
- `adapters.gateway` tem `Ca = 1` porque **só o ponto de composição o importa**: a métrica prova o
  critério "nenhum componente de feature importa o chamador de gateway" por contagem de dependentes.
- `tickets` (`I = 0,50`) fica no limite e **não** é zona de dor, porque a régua exige `I < 0,5`; está
  registrado para que ninguém "arredonde" de propósito.
- `main` (`I = 1,00`, `A = 0`, `D = 0`) é o ponto de composição: instável de propósito, sem dependentes.

O que ela **não** prova, e ficou registrado para não virar dogma:

- A métrica conta import, não intenção: dois módulos que conversam por arquivo ou por HTTP sem import
  apareceriam descoplados. Por isso a prova de que "todo tráfego de modelo passa pelo gateway" é outra —
  o registro de `/admin/calls` do provider simulado, não o CSV.
- `A` mede a fração de classes abstratas; um módulo pode ser bem desenhado com `A = 0` (é o caso de
  `tickets`). A métrica é um mapa de onde procurar, não um veredito de qualidade.
- A métrica não mede desempenho: a passagem pelo gateway tem custo, e ele está medido onde importa
  (o ADR 0004 e a seção Fluxos do README), não aqui.

## Evidência

- `metrics/results/{v1-coupled,v2-decoupled,main}.csv` (e os `.png` correspondentes), gerados pelo script
  `metrics/coupling.py`, que é o mesmo para as três medições.
- O CSV da v1 é reproduzível pelo script da `main`: `git worktree add .worktrees/v1 v1-coupled` e
  `docker run ... python metrics/coupling.py .worktrees/v1/app/helpdesk --name v1-coupled`.
- Na `main`, a zona de dor contém exatamente `config` e `schemas` — as duas exceções desta decisão.
