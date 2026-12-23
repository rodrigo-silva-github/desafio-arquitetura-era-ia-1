"""Adaptador HTTP do AI Gateway: o unico componente da aplicacao que chama modelos.

A aplicacao fala o protocolo OpenAI apenas deste ponto para dentro do gateway; nao
conhece provedor, formato de API nem credencial de provedor. O que chega aqui e o
nome logico da capacidade (`capacidade`) e o gateway decide o modelo fisico, o
timeout por tentativa, o retry e o fallback.
"""

import json
from typing import Iterator

import httpx

from ..ports import CapacidadeLLM

TIMEOUT_PADRAO = 10.0


class FalhaNoStream(RuntimeError):
    """O gateway comecou a responder e falhou no meio (ou encerrou sem declarar o fim)."""


def _trecho_do_evento(evento: dict) -> str:
    escolhas = evento.get("choices") or []
    if not escolhas:
        return ""
    delta = escolhas[0].get("delta") or {}
    return delta.get("content") or ""


class GatewayLLM(CapacidadeLLM):
    """Chama o gateway por nome logico de capacidade."""

    def __init__(self, base_url: str, api_key: str, timeouts: dict[str, float] | None = None,
                 timeout_padrao: float = TIMEOUT_PADRAO) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeouts = timeouts or {}
        self._timeout_padrao = timeout_padrao

    def _corpo(self, capacidade: str, task: str, conteudo: str, em_trechos: bool) -> dict:
        return {
            "model": capacidade,
            "messages": [{"role": "user", "content": f"TASK: {task}\n{conteudo}"}],
            "stream": em_trechos,
        }

    def _prazo(self, capacidade: str) -> float:
        return self._timeouts.get(capacidade, self._timeout_padrao)

    def gerar(self, capacidade: str, task: str, conteudo: str) -> str:
        resposta = httpx.post(
            f"{self._base_url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json=self._corpo(capacidade, task, conteudo, em_trechos=False),
            timeout=self._prazo(capacidade),
        )
        resposta.raise_for_status()
        return resposta.json()["choices"][0]["message"]["content"]

    def gerar_em_trechos(self, capacidade: str, task: str, conteudo: str) -> Iterator[str]:
        with httpx.stream(
            "POST",
            f"{self._base_url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json=self._corpo(capacidade, task, conteudo, em_trechos=True),
            timeout=self._prazo(capacidade),
        ) as resposta:
            resposta.raise_for_status()
            fim_declarado = False
            for linha in resposta.iter_lines():
                if not linha.startswith("data: "):
                    continue
                dado = linha[len("data: "):]
                if dado == "[DONE]":
                    fim_declarado = True
                    break
                evento = json.loads(dado)
                if "error" in evento:
                    raise FalhaNoStream(str((evento.get("error") or {}).get("message", "")))
                trecho = _trecho_do_evento(evento)
                if trecho:
                    yield trecho
            if not fim_declarado:
                raise FalhaNoStream("o gateway encerrou o stream sem declarar o fim")
