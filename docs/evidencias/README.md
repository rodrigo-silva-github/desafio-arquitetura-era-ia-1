# Evidências

Registros crus das medições citadas no `README.md` e nos ADRs. São saídas de roteiros, sem edição: cada
arquivo traz a medição e o que a produziu. As rotas são sempre medidas pela borda (`localhost:8000`).

| Arquivo | O que registra |
|---|---|
| `diagnostico-v1/` | a linha de base da aplicação recebida e cada uma das quatro dores: `d1-report-504.txt` (o pedido do mês em `504`), `d1-calls-{0,60,120,180}.json` (o trabalho que continuou depois do erro, em quatro instantes), `d3-*` (provider em `error_500` e travado), `d4-f1-mini.json` (troca de modelo exigindo rebuild), `f{1,2,3,4}-baseline.json` e `f3-1dia.json`, `health.txt` |
| `mr6-fallback-e-governanca.txt` | os oito cenários de resiliência e governança: primário de F1/F2 em `error_500`, primário travado, os dois `large` fora, os dois providers inteiros fora (cada um com o registro de tentativas em `/admin/calls`) e as duas recusas do gateway (orçamento e limite de requisições) sem incomodar o provider |
| `mr7-fluxos-e-orcamentos.txt` | os orçamentos de tempo da versão final: linha de base (F1, F2 em trechos, F3, F4), mês inteiro, os dois `large` fora, os dois providers fora e o primário travado |
| `mr7-extras.txt` | o erro no meio do fluxo (`midstream_error`) chegando como evento `error`, e a sequência "2 tentativas no primário + sucesso no equivalente" nos modos novos |
| `mr7-troca.txt` | a troca do modelo físico de uma capacidade: só `gateway/config.yaml` + `docker compose restart gateway`, com o serviço `app` sem reinício (horário de início idêntico) |
| `mr7-mes.txt` | o relatório do mês inteiro (5.000 tickets) e as chamadas `topics` que o produziram, registradas em `/admin/calls` |
| `mr8-verificacao-clone-limpo.txt` | a verificação final sobre um clone do fork: `cp .env.example .env` + `docker compose up -d --build --wait` (41 s), `health` `200`, a suíte (22 testes) e os dois CSVs de métrica reproduzidos |
| `mr9-governanca.txt` | a reentrada com a chave de demonstração já gasta: uma chamada que consome acima do teto e a subida seguinte — `up --wait` com `0` e `governanca-chaves` com `Exited (0)` |

Os arquivos são versionados porque cada critério do enunciado aponta para uma medição; sem o registro
cru, a evidência vira afirmação. Os roteiros que os geram estão descritos no README, na seção do
entregável a que pertencem.
