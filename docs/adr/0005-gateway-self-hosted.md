# 0005. Gateway de IA self-hosted como serviço do compose

- Status: aceita
- Data: 2026-12-23
- Nível: solução

## Contexto

O requisito 5 exige que toda chamada a modelo passe pelo gateway, com a aplicação conhecendo apenas
nomes lógicos e uma chave do próprio gateway; e exige três efeitos observáveis: recusa por orçamento e
por limite de requisições antes de chegar ao provider, timeout explícito, retry limitado com backoff e
fallback técnico. O enunciado restringe as alternativas: a aplicação não pode chamar provedor nenhum
diretamente e a solução não pode depender de um serviço de gateway externo, nem de chave real.

O diagnóstico mostrou por que a fronteira precisa existir: as quatro features importavam o módulo que
criava os SDKs, `config.py` guardava os nomes físicos, a queda de um provider derrubava as features
daquele provider (dor 3) e trocar de modelo exigia reconstruir a aplicação (dor 4, 15 s de rebuild).

## Opções

1. **Chamar os SDKs direto e implementar orçamento, limite, timeout e fallback na aplicação.** Rejeitada:
   o requisito diz explicitamente que a recusa acontece *no gateway, antes de chegar ao provider*, e
   cada mecanismo reimplementado dentro do código da aplicação vira política de infraestrutura no lugar
   errado, replicada em cada feature.
2. **Gateway como API pública.** Rejeitada: exigiria serviço externo e chave real, o que o enunciado
   proíbe, e o fluxo de avaliação tem de subir com `docker compose up` e nada mais.
3. **Gateway self-hosted no próprio compose (LiteLLM Proxy).** Escolhida.
4. **Escrever um proxy próprio.** Rejeitada: seria reimplementar chaves virtuais, orçamento, limite de
   requisições, contagem de tokens por preço, retry e fallback — mais código para manter, mais risco, e
   nenhum requisito ganha com isso.

## Decisão

O `gateway` é um serviço do compose, com a imagem pública `ghcr.io/berriai/litellm:v1.102.1` (versão
fixada, para não medir uma coisa hoje e outra amanhã), configuração versionada em `gateway/config.yaml`
e as chaves dos provedores existindo apenas nesse contêiner. A aplicação fala o protocolo OpenAI
somente com ele, por nome lógico de capacidade, autenticada por chave do próprio gateway.

Essa fronteira é o que faz o efeito ser observável: `POST /admin/calls` do provider simulado mostra
**toda** chamada de modelo que existe no sistema passando pelo gateway, com o provedor e o modelo
físico que responderam — é a prova que o README usa em cada roteiro.

## Consequências

- Um serviço a mais para operar, justificado pelo requisito (o ADR do serviço de testes já segue a
  mesma regra: peça do compose existe por causa de um requisito).
- O gateway guarda estado de governança, o que obrigou banco e provisionamento de chaves — decisão
  separada, no ADR 0002.
- O provedor simulado deixa de ser a única coisa entre a aplicação e o modelo: a latência medida do
  caminho normal passou a incluir o gateway (medido: F1 em 1,33 s contra 1,22 s da v1).
- Limitação conhecida da ferramenta, registrada no ADR 0002: o gasto é conferido depois de registrado
  no banco (gravação assíncrona de ~3 s).
- Mensagens de erro do gateway citam o provedor por trás (ex.: `AnthropicException`). A aplicação não
  repassa isso ao cliente: `main.py` traduz qualquer falha de gateway em erro explícito com motivo
  próprio, sem nome de provedor nem de modelo físico.

## Evidência

- `docker compose ps` com `gateway` saudável e a aplicação dependendo dele.
- Os cenários de resiliência registrados em `docs/evidencias/mr6-fallback-e-governanca.txt`, mostrando as
  tentativas e o destino que respondeu.
- A troca de modelo físico sem deploy: mudar só `gateway/config.yaml` e `docker compose restart
  gateway`, com o contêiner da aplicação intacto.
- `grep -rE "gpt-fake|claude-fake" app/` sem resultado.
