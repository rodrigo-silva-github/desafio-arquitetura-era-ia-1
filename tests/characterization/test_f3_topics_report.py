"""F3 - POST /reports/topics (sincrona na v1-coupled).

Um unico dia e o periodo que cabe no contrato da v1: o mes inteiro passa dos 30 s
da borda (ver "Diagnostico da v1" no README). O relatorio fixado em
`expected/f3-2026-08-01.json` e a saida determinista para 2026-08-01: 137 tickets.
"""

import json
from pathlib import Path

import pytest

RELATORIO_ESPERADO = json.loads(
    (Path(__file__).parent / "expected" / "f3-2026-08-01.json").read_text(encoding="utf-8")
)


def test_relatorio_de_um_dia(client):
    response = client.post("/reports/topics", json={"start": "2026-08-01", "end": "2026-08-01"})

    assert response.status_code == 200
    assert response.json() == RELATORIO_ESPERADO


def test_periodo_invertido_e_recusado(client):
    response = client.post("/reports/topics", json={"start": "2026-08-31", "end": "2026-08-01"})

    assert response.status_code == 422
    assert response.json()["detail"] == "A data inicial é posterior à data final"


@pytest.mark.parametrize(
    "payload",
    [
        {"end": "2026-08-31"},                                  # sem data inicial
        {"start": "2026-08-01"},                                # sem data final
        {"start": "primeiro de agosto", "end": "2026-08-31"},    # data invalida
    ],
)
def test_entrada_invalida_e_recusada(client, payload):
    response = client.post("/reports/topics", json=payload)

    assert response.status_code == 422
    assert "detail" in response.json()
