"""Adaptador HTTP do AI Gateway: o unico componente da aplicacao que chama modelos.

A aplicacao fala o protocolo OpenAI apenas deste ponto para dentro do gateway; nao
conhece provedor, formato de API nem credencial de provedor. O que chega aqui e o
nome logico da capacidade (`capacidade`) e o gateway decide o modelo fisico.
"""

import httpx

from ..ports import CapacidadeLLM


class GatewayLLM(CapacidadeLLM):
    """Chama o gateway por nome logico de capacidade."""

    def __init__(self, base_url: str, api_key: str, timeout: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._timeout = timeout

    def gerar(self, capacidade: str, task: str, conteudo: str) -> str:
        resposta = httpx.post(
            f"{self._base_url}/v1/chat/completions",
            headers={"Authorization": f"Bearer {self._api_key}"},
            json={
                "model": capacidade,
                "messages": [{"role": "user", "content": f"TASK: {task}\n{conteudo}"}],
            },
            timeout=self._timeout,
        )
        resposta.raise_for_status()
        return resposta.json()["choices"][0]["message"]["content"]
