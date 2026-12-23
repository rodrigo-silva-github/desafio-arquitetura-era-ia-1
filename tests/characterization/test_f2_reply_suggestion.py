"""F2 - POST /tickets/reply-suggestion (sincrona na v1-coupled).

O texto fixado em `expected/f2-suggestion.txt` e a saida determinista do modelo
`large` para o ticket abaixo. E o que o atendente recebe hoje, e o que a
refatoracao nao pode mudar.
"""

from pathlib import Path

import pytest

from conftest import TICKET_DE_ENTREGA

SUGESTAO_ESPERADA = (Path(__file__).parent / "expected" / "f2-suggestion.txt").read_text(encoding="utf-8")


def test_sugere_resposta(client):
    response = client.post("/tickets/reply-suggestion", json=TICKET_DE_ENTREGA)

    assert response.status_code == 200
    corpo = response.json()
    assert corpo == {"ticket_id": "TK-00042", "suggestion": SUGESTAO_ESPERADA}


@pytest.mark.parametrize(
    "payload",
    [
        {"ticket_id": "TK-00042"},                      # sem texto
        {"ticket_id": "TK-00042", "text": ""},          # texto vazio
        {"text": "ticket sem identificador"},           # sem identificador
    ],
)
def test_entrada_invalida_e_recusada(client, payload):
    response = client.post("/tickets/reply-suggestion", json=payload)

    assert response.status_code == 422
    assert "detail" in response.json()
