import json
import threading
import time
from uuid import uuid4

from fastapi import HTTPException

from . import config, tickets
from .ports import CapacidadeLLM
from .schemas import PeriodInput, Topic, TopicsReport


def topics(period: PeriodInput, llm: CapacidadeLLM, ao_progredir=None) -> TopicsReport:
    """Relatorio de temas do periodo.

    `ao_progredir(feitos, total)`, quando informado, e chamado depois de cada lote: e o que
    alimenta o `progress` da consulta de estado no modo assincrono.
    """
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")

    selected = tickets.in_period(period.start, period.end)
    total = len(selected)

    # O mes inteiro nao cabe numa chamada: processa em lotes, um depois do outro.
    totals: dict[str, dict] = {}
    for first in range(0, total, config.TICKETS_PER_CALL):
        batch = selected[first:first + config.TICKETS_PER_CALL]
        content = "\n".join(f"[{t['id']}] {t['text']}" for t in batch)
        answer = json.loads(llm.gerar(config.REPORT_CAPABILITY, "topics", content))
        for item in answer["topics"]:
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]
        if ao_progredir is not None:
            ao_progredir(min(first + config.TICKETS_PER_CALL, total), total)

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=total, topics=items)


# --------------------------------------------------------------------------------------
# Execucao assincrona: e o modo que a F3 assumiu na versao final.
#
# O pedido do mes inteiro nao cabe numa requisicao sincrona (leva minutos), entao o aceite
# responde na hora e o relatorio roda em segundo plano. O estado vive no processo: reiniciar
# a aplicacao perde as tarefas em voo — esta declarado no ADR dos modos de execucao, junto
# com o motivo de nao haver fila nem banco de tarefas aqui.
#
# A primeira falha de um lote encerra a tarefa como `failed`, com o motivo: continuar os
# outros 33 lotes depois de o gateway ja ter tentado, repetido e trocado de destino seria
# gastar dinheiro para produzir um relatorio que ninguem pode usar — foi exatamente o que a
# v1 fez depois do 504 (ver a Dor 1 do diagnostico).
# --------------------------------------------------------------------------------------

PENDENTE = "pending"
EM_ANDAMENTO = "running"
CONCLUIDA = "done"
FALHOU = "failed"

_tarefas: dict[str, dict] = {}
_trava = threading.Lock()


def iniciar(period: PeriodInput, llm: CapacidadeLLM) -> str:
    """Aceita o pedido e devolve o identificador; o relatorio roda em segundo plano."""
    identificador = uuid4().hex[:8]
    total = len(tickets.in_period(period.start, period.end))
    with _trava:
        _tarefas[identificador] = {
            "state": PENDENTE,
            "progress": f"0/{total}",
            "relatorio": None,
            "erro": None,
        }
    threading.Thread(target=_executar, args=(identificador, period, llm), daemon=True).start()
    return identificador


def estado(identificador: str) -> dict | None:
    """Copia do estado da tarefa, ou None se o identificador nao existe."""
    with _trava:
        tarefa = _tarefas.get(identificador)
        return dict(tarefa) if tarefa else None


def _marcar(identificador: str, **campos) -> None:
    with _trava:
        _tarefas[identificador].update(campos)


def _executar(identificador: str, period: PeriodInput, llm: CapacidadeLLM) -> None:
    _marcar(identificador, state=EM_ANDAMENTO)
    try:
        relatorio = topics(
            period,
            llm,
            ao_progredir=lambda feitos, total: _marcar(identificador, progress=f"{feitos}/{total}"),
        )
    except Exception as erro:  # qualquer falha vira `failed`, com o motivo
        _marcar(identificador, state=FALHOU, erro=erro)
        return
    _marcar(identificador, state=CONCLUIDA, relatorio=relatorio, erro=None)
