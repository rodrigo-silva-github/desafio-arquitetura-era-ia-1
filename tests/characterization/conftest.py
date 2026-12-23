"""Base comum da suite de caracterizacao.

A suite fixa o comportamento observado da aplicacao recebida (a `v1-coupled`) e e
a mesma nas tags `v1-coupled` e `v2-decoupled`: ela so fala HTTP pela borda, contra
a aplicacao que estiver no compose, e nao conhece nada de dentro dela.

Variaveis de ambiente (com os valores usados pelo compose de fabrica):
  BASE_URL            http://edge:80              a borda, porta de entrada oficial
  PROVIDER_ADMIN_URL  http://provider-fake:8090  so para devolver o provider ao modo normal
  HTTP_TIMEOUT        90                         segundos por requisicao
"""

import os

import httpx
import pytest

BASE_URL = os.environ.get("BASE_URL", "http://edge:80")
PROVIDER_ADMIN_URL = os.environ.get("PROVIDER_ADMIN_URL", "http://provider-fake:8090")
HTTP_TIMEOUT = float(os.environ.get("HTTP_TIMEOUT", "90"))

TICKET_DE_ENTREGA = {
    "ticket_id": "TK-00042",
    "text": "Meu pedido #481516 não chegou e já passou do prazo, urgente",
}


@pytest.fixture(scope="session")
def client():
    with httpx.Client(base_url=BASE_URL, timeout=HTTP_TIMEOUT) as http:
        yield http


@pytest.fixture(scope="session", autouse=True)
def provider_simulado_em_modo_normal():
    """Volta tudo ao modo normal antes de fixar o comportamento observado."""
    try:
        httpx.post(f"{PROVIDER_ADMIN_URL}/admin/reset", timeout=10.0)
    except httpx.HTTPError as exc:
        pytest.exit(f"provider simulado inacessivel em {PROVIDER_ADMIN_URL}: {exc}")
