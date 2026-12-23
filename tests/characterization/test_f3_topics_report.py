"""F3 - POST /reports/topics.

Na `v1-coupled` e na `v2-decoupled` o relatorio vinha inteiro na resposta (sincrono), e o mes
inteiro estourava os 30 s da borda: 504 com o servidor continuando a gastar (ver "Diagnostico
da v1" no README). Na versao final o pedido e aceito na hora (202 + URL de status) e o
relatorio e entregue depois.

O objeto do relatorio e exatamente o mesmo de antes: `expected/f3-2026-08-01.json` continua
sendo o valor fixado para 2026-08-01 (137 tickets), so o modo de entrega mudou.
"""

import json
import time
from pathlib import Path

import pytest

RELATORIO_ESPERADO = json.loads(
    (Path(__file__).parent / "expected" / "f3-2026-08-01.json").read_text(encoding="utf-8")
)

UM_DIA = {"start": "2026-08-01", "end": "2026-08-01"}
MES_INTEIRO = {"start": "2026-08-01", "end": "2026-08-31"}


def _destino_do_resultado(client, aceite) -> str:
    """Consulta a URL de status ate ela redirecionar (303) para o resultado."""
    consulta = aceite.headers["location"]
    limite = time.monotonic() + 60
    while time.monotonic() < limite:
        resposta = client.get(consulta, follow_redirects=False)
        if resposta.status_code == 303:
            return resposta.headers["location"]
        assert resposta.status_code == 200, resposta.text
        assert resposta.json()["state"] in {"pending", "running"}, resposta.json()
        assert "progress" in resposta.json(), resposta.json()
        time.sleep(0.5)
    pytest.fail("o relatorio nao ficou pronto em 60 s")


def test_aceite_do_relatorio_responde_na_hora(client):
    inicio = time.monotonic()
    aceite = client.post("/reports/topics", json=UM_DIA)
    levou = time.monotonic() - inicio

    assert aceite.status_code == 202
    assert levou < 1.0, f"o aceite levou {levou:.2f}s"
    assert aceite.headers["location"] == aceite.json()["status_url"]
    assert aceite.headers["location"].startswith("/reports/topics/status/")
    assert aceite.headers["retry-after"].isdigit()
    assert aceite.json()["state"] == "pending"


def test_relatorio_do_dia_e_entregue_como_antes(client):
    aceite = client.post("/reports/topics", json=UM_DIA)
    assert aceite.status_code == 202

    destino = _destino_do_resultado(client, aceite)
    resultado = client.get(destino)

    assert resultado.status_code == 200
    assert resultado.json() == RELATORIO_ESPERADO


def test_mes_inteiro_e_aceito_sem_estourar_a_borda(client):
    """O pedido que era o 504 da v1 agora e aceito na hora."""
    inicio = time.monotonic()
    aceite = client.post("/reports/topics", json=MES_INTEIRO)

    assert aceite.status_code == 202
    assert time.monotonic() - inicio < 1.0


def test_relatorio_que_nao_pode_terminar_falha_com_motivo(client, provider):
    """Sem nenhum modelo disponivel, a tarefa chega a `failed` com motivo, e nao fica presa."""
    provider.falha("openai", "error_500")
    provider.falha("anthropic", "error_500")

    aceite = client.post("/reports/topics", json=UM_DIA)
    assert aceite.status_code == 202
    consulta = aceite.headers["location"]

    limite = time.monotonic() + 60
    while time.monotonic() < limite:
        resposta = client.get(consulta, follow_redirects=False)
        if resposta.status_code == 200 and resposta.json()["state"] == "failed":
            assert resposta.json()["message"], "a falha chegou sem motivo"
            return
        time.sleep(0.5)
    pytest.fail("a tarefa nao chegou a falhar em 60 s")


def test_periodo_invertido_e_recusado(client):
    resposta = client.post("/reports/topics", json={"start": "2026-08-31", "end": "2026-08-01"})

    assert resposta.status_code == 422
    assert resposta.json()["detail"] == "A data inicial é posterior à data final"


@pytest.mark.parametrize(
    "payload",
    [
        {"end": "2026-08-31"},                                  # sem data inicial
        {"start": "2026-08-01"},                                # sem data final
        {"start": "primeiro de agosto", "end": "2026-08-31"},    # data invalida
    ],
)
def test_entrada_invalida_e_recusada(client, payload):
    resposta = client.post("/reports/topics", json=payload)

    assert resposta.status_code == 422
    assert "detail" in resposta.json()
