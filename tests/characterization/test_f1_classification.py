"""F1 - POST /tickets/classification (sincrona na v1-coupled)."""

import pytest

from conftest import TICKET_DE_ENTREGA


def test_classifica_ticket_de_entrega(client):
    response = client.post("/tickets/classification", json=TICKET_DE_ENTREGA)

    assert response.status_code == 200
    assert response.json() == {
        "ticket_id": "TK-00042",
        "category": "delivery",
        "priority": "high",
    }


@pytest.mark.parametrize(
    "payload",
    [
        {"ticket_id": "TK-00042"},                      # sem texto
        {"ticket_id": "TK-00042", "text": ""},          # texto vazio
        {"text": "ticket sem identificador"},           # sem identificador
    ],
)
def test_entrada_invalida_e_recusada(client, payload):
    response = client.post("/tickets/classification", json=payload)

    assert response.status_code == 422
    assert "detail" in response.json()
