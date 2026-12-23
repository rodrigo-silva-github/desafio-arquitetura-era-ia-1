"""Cria (ou confere) as chaves virtuais do gateway, sem passo manual.

Roda como o servico `governanca-chaves` no compose: espera o gateway atender, cria o que
falta e sai. E idempotente — subir o compose de novo nao duplica nada.

A governanca (orcamento e limite de requisicoes) mora no gateway, que guarda o gasto por
chave no banco. Este servico existe so para que `cp .env.example .env` seguido de
`docker compose up -d --build --wait` seja suficiente: as chaves nascem dos valores do
.env, com o valor fixo declarado na variavel, sem ninguem abrir o painel do gateway.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request

GATEWAY = os.environ.get("GATEWAY_URL", "http://gateway:4000")
CHAVE_MESTRA = os.environ["LITELLM_MASTER_KEY"]


def pedido(metodo: str, caminho: str, corpo: dict | None = None) -> tuple[int, dict]:
    """Chama a API administrativa do gateway com a chave mestra."""
    dados = json.dumps(corpo).encode() if corpo is not None else None
    requisicao = urllib.request.Request(
        f"{GATEWAY}{caminho}",
        data=dados,
        method=metodo,
        headers={"Authorization": f"Bearer {CHAVE_MESTRA}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(requisicao, timeout=20) as resposta:
            return resposta.status, json.loads(resposta.read() or b"{}")
    except urllib.error.HTTPError as erro:
        return erro.code, json.loads(erro.read() or b"{}")


def esperar_gateway(limite_segundos: int = 180) -> None:
    """Espera o gateway responder antes de tentar criar chave."""
    prazo = time.monotonic() + limite_segundos
    while time.monotonic() < prazo:
        try:
            with urllib.request.urlopen(f"{GATEWAY}/health/liveliness", timeout=5):
                return
        except Exception:
            time.sleep(2)
    sys.exit(f"gateway nao respondeu em {limite_segundos}s em {GATEWAY}")


def chaves_desejadas() -> list[dict]:
    """As chaves virtuais do sistema, com os valores vindos do .env."""
    capacidades = ["classificacao-ticket", "sugestao-resposta", "relatorio-temas",
                   "extracao-pedido"]
    return [
        {
            # A chave que a aplicacao usa: so as quatro capacidades, com teto de gasto.
            "key": os.environ["GATEWAY_API_KEY"],
            "key_alias": "aplicacao-helpdesk",
            "models": capacidades,
            "max_budget": float(os.environ.get("ORCAMENTO_APLICACAO_USD", "50")),
            "budget_duration": "30d",
        },
        {
            # Chave de demonstracao do orcamento: cabe menos que uma unica chamada
            # (0,0001375). O provisionamento zera o gasto dela a cada subida (zerar_gasto),
            # porque o gateway grava o gasto de forma assincrona e a recusa dependeria do
            # momento do registro. Ver o ADR 0002.
            "key": os.environ["GOVERNANCE_BUDGET_KEY"],
            "key_alias": "demonstracao-orcamento",
            "models": ["classificacao-ticket"],
            "max_budget": float(os.environ.get("ORCAMENTO_DEMO_USD", "0.00013")),
            "budget_duration": "30d",
            "zerar_gasto": True,
        },
        {
            # Chave de demonstracao do limite de requisicoes.
            "key": os.environ["GOVERNANCE_RATE_KEY"],
            "key_alias": "demonstracao-limite",
            "models": ["classificacao-ticket"],
            "rpm_limit": int(os.environ.get("LIMITE_DEMO_RPM", "1")),
        },
    ]


def main() -> None:
    esperar_gateway()
    for chave in chaves_desejadas():
        desejo = dict(chave)
        zerar_gasto = desejo.pop("zerar_gasto", False)
        status, _ = pedido("GET", f"/key/info?key={desejo['key']}")
        if status == 200:
            # Reconcilia: o .env e a fonte da verdade, e a chave que ja existe e ajustada
            # para o que ele declara (modelos, teto, janela e limite).
            status, corpo = pedido("POST", "/key/update", desejo)
            if status != 200:
                sys.exit(f"falhou reconciliar {desejo['key_alias']}: HTTP {status} {corpo}")
            print(f"chave ja existia, reconciliada: {desejo['key_alias']}")
        else:
            status, corpo = pedido("POST", "/key/generate", desejo)
            if status != 200:
                sys.exit(f"falhou criar {desejo['key_alias']}: HTTP {status} {corpo}")
            print(f"chave criada: {desejo['key_alias']}")
        if zerar_gasto:
            status, corpo = pedido("POST", f"/key/{desejo['key']}/reset_spend", {"reset_to": 0.0})
            if status != 200:
                sys.exit(f"falhou zerar o gasto de {desejo['key_alias']}: HTTP {status} {corpo}")
            print(f"gasto de {desejo['key_alias']} zerado (teto {desejo['max_budget']})")
    print("governanca de chaves aplicada")


if __name__ == "__main__":
    main()
