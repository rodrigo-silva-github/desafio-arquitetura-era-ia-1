"""Ponto de composicao da aplicacao: monta o adaptador do gateway e injeta nas features.

So este modulo conhece a infraestrutura; as features recebem a porta. Qualquer falha do
gateway que a aplicacao nao consiga resolver (capacidade indisponivel, chave recusada por
orcamento ou por limite de requisicoes, gateway fora, timeout) vira um erro explicito
para o cliente, com status proprio, em vez de um 500 generico ou de uma requisicao
pendurada ate a borda cortar.
"""

import httpx
from fastapi import FastAPI, HTTPException

from . import classification, config, extraction, report, suggestion
from .adapters.gateway import GatewayLLM
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)

app = FastAPI(title="Helpdesk")

# Ponto de composicao: a unica montagem do adaptador de gateway da aplicacao.
llm = GatewayLLM(
    base_url=config.GATEWAY_URL,
    api_key=config.GATEWAY_API_KEY,
    timeouts=config.TIMEOUTS,
)


def _chamar_feature(capacidade: str, feature, *argumentos):
    """Executa a feature e traduz falha de gateway em erro explicito (503)."""
    try:
        return feature(*argumentos)
    except httpx.TimeoutException as erro:
        raise HTTPException(
            status_code=503,
            detail=f"tempo esgotado ao falar com a capacidade {capacidade} no gateway",
        ) from erro
    except httpx.HTTPError as erro:
        raise HTTPException(
            status_code=503,
            detail=f"a capacidade {capacidade} nao esta disponivel no gateway no momento",
        ) from erro


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return _chamar_feature(config.CLASSIFICATION_CAPABILITY, classification.classify, ticket, llm)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return _chamar_feature(config.SUGGESTION_CAPABILITY, suggestion.suggest, ticket, llm)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return _chamar_feature(config.EXTRACTION_CAPABILITY, extraction.extract, ticket, llm)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return _chamar_feature(config.REPORT_CAPABILITY, report.topics, period, llm)
