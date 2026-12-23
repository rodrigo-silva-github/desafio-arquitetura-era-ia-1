"""Base comum da suite.

Nas duas tags (`v1-coupled` e `v2-decoupled`) esta suite e a mesma: fixa o comportamento
observado da aplicacao recebida, falando HTTP pela borda e sem conhecer nada de dentro dela.
Na `main` ela cresce: ganha os testes dos modos de execucao que a versao final assumiu (F2
em trechos, F3 assincrona) e das degradacoes declaradas, mantendo fixados os mesmos valores
de texto e de relatorio — o contrato nao muda, so o modo de entrega.

Variaveis de ambiente (com os valores usados pelo compose de fabrica):
  BASE_URL            http://edge:80              a borda, porta de entrada oficial
  PROVIDER_ADMIN_URL  http://provider-fake:8090  so para armar falhas e voltar ao normal
  HTTP_TIMEOUT        90                         segundos por requisicao
"""

import json
import os
from typing import Iterator

import httpx
import pytest

BASE_URL = os.environ.get("BASE_URL", "http://edge:80")
PROVIDER_ADMIN_URL = os.environ.get("PROVIDER_ADMIN_URL", "http://provider-fake:8090")
HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "90"))

TICKET_DE_ENTREGA = {
    "ticket_id": "TK-00042",
    "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente",
}


def eventos_sse(resposta: httpx.Response) -> Iterator[tuple[str, dict]]:
    """Le um fluxo `text/event-stream` e devolve (nome do evento, dados) na ordem."""
    nome = None
    for linha in resposta.iter_lines():
        if linha.startswith("event: "):
            nome = linha[len("event: "):]
        elif linha.startswith("data: "):
            yield nome, json.loads(linha[len("data: "):])
            nome = None


class ProviderSimulado:
    """Controle do provider simulado: armar falhas e voltar ao modo normal."""

    def __init__(self, base_url: str) -> None:
        self._base_url = base_url.rstrip("/")

    def reset(self) -> None:
        httpx.post(f"{self._base_url}/admin/reset", timeout=10.0)

    def falha(self, provider: str, modo: str, modelo: str | None = None) -> None:
        corpo = {"provider": provider, "mode": modo}
        if modelo:
            corpo["model"] = modelo
        httpx.post(f"{self._base_url}/admin/failures", json=corpo, timeout=10.0)


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=BASE_URL, timeout=HTTP_TIMEOUT) as http:
        yield http


@pytest.fixture
def provider():
    """Deixa o provider simulado no modo normal ao fim de cada teste que o usa."""
    simulado = ProviderSimulado(PROVIDER_ADMIN_URL)
    yield simulado
    simulado.reset()


@pytest.fixture(scope="session", autouse=True)
def provider_simulado_em_modo_normal():
    """Volta tudo ao modo normal antes de fixar o comportamento observado."""
    try:
        httpx.post(f"{PROVIDER_ADMIN_URL}/admin/reset", timeout=10.0)
    except httpx.HTTPError as exc:
        pytest.exit(f"provider simulado inacessivel em {PROVIDER_ADMIN_URL}: {exc}")
