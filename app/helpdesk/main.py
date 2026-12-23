"""Ponto de composicao e entrega: monta o adaptador do gateway e injeta nas features.

So este modulo conhece a infraestrutura; as features recebem a porta. Falha do gateway que
a aplicacao nao consiga resolver (capacidade indisponivel, chave recusada por orcamento ou
por limite de requisicoes, gateway fora, timeout) vira erro explicito para o cliente, com
status proprio, em vez de um 500 generico ou de uma requisicao pendurada ate a borda cortar.

Modos de execucao da versao final (o porque de cada um esta no ADR dos modos de execucao):

  F1 classificar ticket  sincrona    - resultado completo em ate 3 s, o cliente espera na tela
  F2 sugerir resposta    streaming   - o texto sai em trechos enquanto e gerado
  F3 relatorio de temas  assincrona  - aceite na hora (202) e relatorio entregue depois
  F4 extrair pedido      sincrona    - resultado completo em poucos segundos
"""

import json
import logging
from typing import Iterator

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import classification, config, extraction, report, suggestion
from .adapters.gateway import FalhaNoStream, GatewayLLM
from .schemas import Classification, OrderData, PeriodInput, TicketInput, TopicsReport

LOGGER = logging.getLogger("helpdesk")

app = FastAPI(title="Helpdesk")

# Ponto de composicao: a unica montagem do adaptador de gateway da aplicacao.
llm = GatewayLLM(
    base_url=config.GATEWAY_URL,
    api_key=config.GATEWAY_API_KEY,
    timeouts=config.TIMEOUTS,
)


def _motivo_da_falha(capacidade: str, erro: Exception | None) -> str:
    """Motivo visivel ao cliente, sem nome de provedor nem de modelo fisico."""
    if isinstance(erro, httpx.TimeoutException):
        return f"tempo esgotado ao falar com a capacidade {capacidade} no gateway"
    if isinstance(erro, FalhaNoStream):
        return f"a capacidade {capacidade} caiu antes de comecar a responder no gateway"
    if isinstance(erro, httpx.HTTPError):
        return f"a capacidade {capacidade} nao esta disponivel no gateway no momento"
    return f"falha inesperada ao usar a capacidade {capacidade}"


def _erro_de_gateway(capacidade: str, erro: Exception) -> HTTPException:
    LOGGER.warning("falha na capacidade %s: %s", capacidade, erro)
    return HTTPException(status_code=503, detail=_motivo_da_falha(capacidade, erro))


def _chamar_feature(capacidade: str, feature, *argumentos):
    """Executa a feature sincrona e traduz falha de gateway em erro explicito (503)."""
    try:
        return feature(*argumentos)
    except httpx.HTTPError as erro:
        raise _erro_de_gateway(capacidade, erro) from erro


@app.get("/health")
def health():
    return {"status": "ok"}


# --- F1 e F4: sincronas ------------------------------------------------------------------

@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return _chamar_feature(config.CLASSIFICATION_CAPABILITY, classification.classify, ticket, llm)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return _chamar_feature(config.EXTRACTION_CAPABILITY, extraction.extract, ticket, llm)


# --- F2: streaming -----------------------------------------------------------------------
#
# Formato do fluxo (o contrato de referencia do enunciado):
#   data: {"chunk": "..."}                                  um pedaco do texto, na ordem
#   event: end / data: {"ticket_id": "..."}                 fim normal
#   event: error / data: {"ticket_id": ..., "message": ...} falha no meio (o 200 ja foi enviado)


def _dados(dados: dict) -> str:
    return f"data: {json.dumps(dados, ensure_ascii=False)}\n\n"


def _evento(nome: str, dados: dict) -> str:
    return f"event: {nome}\n{_dados(dados)}"


def _fluxo_da_sugestao(ticket: TicketInput, primeiro: str | None,
                       trechos: Iterator[str]) -> Iterator[str]:
    """Repassa cada pedaco ao cliente e fecha com `end` ou com `error`."""
    try:
        if primeiro:
            yield _dados({"chunk": primeiro})
        for trecho in trechos:
            yield _dados({"chunk": trecho})
    except FalhaNoStream as erro:
        LOGGER.warning("sugestao caiu no meio do stream: %s", erro)
        yield _evento("error", {"ticket_id": ticket.ticket_id,
                                "message": "A geração foi interrompida no meio; o texto acima pode estar incompleto"})
        return
    except httpx.HTTPError as erro:
        LOGGER.warning("gateway caiu durante o stream: %s", erro)
        yield _evento("error", {"ticket_id": ticket.ticket_id,
                                "message": "A geração foi interrompida"})
        return
    yield _evento("end", {"ticket_id": ticket.ticket_id})


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    """Sugestao em trechos (`text/event-stream`), sem juntar o texto antes de repassar.

    O primeiro trecho e buscado aqui, antes de a resposta comecar: se o gateway recusar de
    imediato (chave, orcamento, limite, capacidade fora, gateway fora), o cliente recebe o
    status explicito em vez de um fluxo vazio com 200. O que falhar depois disso vira o
    evento `error` dentro do proprio fluxo.
    """
    trechos = suggestion.sugerir_em_trechos(ticket, llm)
    try:
        primeiro = next(trechos)
    except StopIteration:
        primeiro = None
    except (FalhaNoStream, httpx.HTTPError) as erro:
        raise _erro_de_gateway(config.SUGGESTION_CAPABILITY, erro) from erro
    return StreamingResponse(
        _fluxo_da_sugestao(ticket, primeiro, trechos),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


# --- F3: assincrona -----------------------------------------------------------------------
#
# Formato (o contrato de referencia do enunciado): 202 com Location e Retry-After; a consulta
# responde 200 {"state": "pending"|"running", "progress": "feitos/total"} enquanto roda, 200
# {"state": "failed", "message": ...} quando nao consegue terminar, e 303 para o resultado
# quando chega a "done".


@app.post("/reports/topics", status_code=202)
def topics_report(period: PeriodInput) -> JSONResponse:
    """Aceite do pedido: responde agora e entrega o relatorio quando estiver pronto."""
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")
    identificador = report.iniciar(period, llm)
    consulta = f"/reports/topics/status/{identificador}"
    return JSONResponse(
        status_code=202,
        content={"state": report.PENDENTE, "status_url": consulta,
                 "result_url": f"/reports/topics/{identificador}"},
        headers={"Location": consulta, "Retry-After": "5"},
    )


@app.get("/reports/topics/status/{identificador}")
def topics_status(identificador: str):
    """Estado do pedido: 200 enquanto roda (ou falha), 303 para o resultado quando pronto."""
    tarefa = report.estado(identificador)
    if tarefa is None:
        raise HTTPException(status_code=404, detail="pedido de relatorio nao encontrado")
    if tarefa["state"] == report.CONCLUIDA:
        return RedirectResponse(status_code=303, url=f"/reports/topics/{identificador}")
    corpo = {"state": tarefa["state"], "progress": tarefa["progress"]}
    if tarefa["state"] == report.FALHOU:
        corpo["message"] = _motivo_da_falha(config.REPORT_CAPABILITY, tarefa["erro"])
    return JSONResponse(corpo, status_code=200)


@app.get("/reports/topics/{identificador}")
def topics_result(identificador: str) -> TopicsReport:
    """O relatorio completo, para quem pediu."""
    tarefa = report.estado(identificador)
    if tarefa is None:
        raise HTTPException(status_code=404, detail="pedido de relatorio nao encontrado")
    if tarefa["state"] != report.CONCLUIDA:
        raise HTTPException(status_code=409,
                            detail=f"o relatorio ainda nao esta pronto: {tarefa['state']}")
    return tarefa["relatorio"]
