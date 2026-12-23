"""F2 - POST /tickets/reply-suggestion.

Na `v1-coupled` e na `v2-decoupled` esta rota devolvia a sugestao inteira em JSON. Na versao
final ela responde em trechos (`text/event-stream`), por causa do orcamento de primeiro
trecho: o atendente olhava 16 s para uma tela parada (ver "Diagnostico da v1" no README).

O texto final e exatamente o mesmo que ele recebia antes — o valor fixado em
`expected/f2-suggestion.txt` nao mudou —, e o erro no meio do fluxo chega como evento
`error`, nunca como um 200 truncado.
"""

import time
from pathlib import Path

import pytest

from conftest import TICKET_DE_ENTREGA, eventos_sse

SUGESTAO_ESPERADA = (Path(__file__).parent / "expected" / "f2-suggestion.txt").read_text(encoding="utf-8")


def test_sugestao_chega_em_trechos_e_o_texto_final_e_o_mesmo(client):
    inicio = time.monotonic()
    primeiro_trecho_em = None
    trechos: list[str] = []
    eventos: list[str | None] = []

    with client.stream("POST", "/tickets/reply-suggestion", json=TICKET_DE_ENTREGA) as resposta:
        assert resposta.status_code == 200
        assert resposta.headers["content-type"].startswith("text/event-stream")
        for nome, dados in eventos_sse(resposta):          # nenhum nome = um pedaco do texto
            eventos.append(nome)
            if nome is None:
                if primeiro_trecho_em is None:
                    primeiro_trecho_em = time.monotonic() - inicio
                trechos.append(dados["chunk"])
        total = time.monotonic() - inicio

    assert primeiro_trecho_em is not None, "nenhum trecho chegou"
    assert primeiro_trecho_em < 1.5, f"o primeiro trecho levou {primeiro_trecho_em:.2f}s"
    assert primeiro_trecho_em < total / 2, "o primeiro trecho nao chegou antes da metade da resposta"
    assert len(trechos) > 1, "o texto chegou de uma vez so: nao foi em trechos"
    assert eventos[-1] == "end", f"eventos recebidos: {eventos}"
    assert "error" not in eventos
    assert "".join(trechos) == SUGESTAO_ESPERADA


def test_erro_no_meio_do_fluxo_chega_como_evento_error(client, provider):
    """Nem todo erro acontece no modo timeout: aqui a queda e no meio da resposta."""
    provider.falha("anthropic", "midstream_error", "claude-fake-large")

    eventos: list[tuple[str | None, dict]] = []
    with client.stream("POST", "/tickets/reply-suggestion", json=TICKET_DE_ENTREGA) as resposta:
        assert resposta.status_code == 200
        eventos = list(eventos_sse(resposta))

    nomes = [nome for nome, _ in eventos]
    assert "error" in nomes, f"eventos recebidos: {nomes}"
    assert "end" not in nomes, "o fluxo declarou fim depois de falhar no meio"
    erro = next(dados for nome, dados in eventos if nome == "error")
    assert erro["ticket_id"] == TICKET_DE_ENTREGA["ticket_id"]
    assert erro["message"], "o evento de erro chegou sem motivo"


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
