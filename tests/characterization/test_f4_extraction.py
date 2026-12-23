"""F4 - POST /tickets/extraction (sincrona na v1-coupled)."""

import pytest


def test_extrai_numero_de_pedido(client):
    response = client.post(
        "/tickets/extraction",
        json={"ticket_id": "TK-00042", "text": "Quero trocar o produto do pedido #605065, veio quebrado"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "ticket_id": "TK-00042",
        "order_number": "#605065",
        "product": None,
    }


def test_extrai_nulos_quando_o_ticket_nao_cita_pedido(client):
    response = client.post(
        "/tickets/extraction",
        json={"ticket_id": "TK-00043", "text": "Fui cobrado duas vezes no cartão"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "ticket_id": "TK-00043",
        "order_number": None,
        "product": None,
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
    response = client.post("/tickets/extraction", json=payload)

    assert response.status_code == 422
    assert "detail" in response.json()
