# 0001. Rodar a suite de caracterizacao como servico `tests` sob demanda

- Status: aceita
- Data: 2026-12-23
- Nivel: software

_(Numeracao dos ADRs por ordem de criacao; o conjunto completo e mapeado no README.)_

## Contexto

O requisito 2 pede uma suite de caracterizacao em `tests/characterization/` que exercite as 4 features
pela API HTTP e "rode com um unico comando documentado no README, contra a aplicacao no compose". A
suite precisa funcionar tanto na `v1-coupled` quanto na `v2-decoupled`, e o avaliador clona o fork num
diretorio qualquer, em Docker Compose v2.

As alternativas fora do compose nao se sustentam:
- `pytest` no host: o Python do host e 3.14 e as dependencias da suite teriam de ser instaladas fora do
  ambiente do desafio (PEP 668); quem avalia nao tem esse ambiente garantido.
- `docker run` avulso: para falar com `edge`/`app` seria preciso fixar o nome da rede do compose ou usar
  `--network host`, que nao funciona igual em Linux, macOS e Windows, e o nome da rede depende do
  diretorio do clone.

A decisao tambem tem de respeitar a restricao "cada servico que voce adicionar ao compose alem de `app`
e `gateway` precisa de um ADR que justifique sua existencia a partir de um requisito" — este ADR.

## Opcoes consideradas

1. Um servico `tests` no compose, com `profiles: ["tests"]`, imagem propria em `tests/Dockerfile`, falando
   com a borda pelo nome do servico (`http://edge:80`).
2. Servico `tests` sem perfil, entrando no `docker compose up`: a suite rodaria junto da subida normal.
3. Nenhum servico: `docker run` avulso em container efemero, apontando para `localhost:8000`.

## Decisao

A opcao 1. O servico existe porque o requisito 2 exige uma suite executavel contra a aplicacao no
compose, e `profiles: ["tests"]` mantem `docker compose up -d --build --wait` entregando apenas
`provider-fake`, `edge`, `app` (e, mais tarde, `gateway`) — que e o que o criterio de subida cobra. O
comando da suite fica `docker compose run --rm tests`, sem depender do sistema operacional do host nem
do diretorio do clone; as dependencias de teste ficam em `tests/requirements.txt`, longe da imagem da
aplicacao.

A opcao 2 foi descartada porque a subida normal passaria a executar testes e falharia se o provider
estivesse em modo de falha — o `up` tem de ser deterministico. A opcao 3 foi descartada pela
portabilidade descrita no contexto.

## Consequencias

Fica melhor: um unico comando reproduzivel, independente de host e de diretorio; dependencias de teste
isoladas da aplicacao; o `up` continua enxuto.
Fica pior: um servico a mais para manter no `compose.yaml` e uma imagem a mais para construir (pequena,
`python:3.12-slim` + `pytest`/`httpx`).
Passa a ser necessario: `docker compose run --rm tests` sobe as dependencias do servico (borda e
provider simulado) antes de rodar, e a suite devolve o provider ao modo `normal` via `POST /admin/reset`
antes de fixar o comportamento.

## Evidencia

```
docker compose up -d --build --wait
docker compose run --rm tests
```

A suite passa contra a `v1-coupled` e (depois do MR de refatoracao) contra a `v2-decoupled`, com o
conteudo de `tests/characterization/` identico nas duas tags
(`git diff v1-coupled v2-decoupled -- tests/characterization/` vazio).
