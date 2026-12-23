"""A porta da capacidade de geracao de texto.

As features dependem desta interface, nunca de um provedor ou de um formato de API:
quem decide qual modelo fisico responde a uma capacidade e o gateway, atras da
infraestrutura. As implementacoes vivem em `adapters/`.
"""

from typing import Protocol


class CapacidadeLLM(Protocol):
    """Uma capacidade logica de geracao de texto."""

    def gerar(self, capacidade: str, task: str, conteudo: str) -> str:
        """Devolve a resposta do modelo para a tarefa pedida.

        `capacidade` e o nome logico conhecido pela aplicacao (ex.: `classificacao-ticket`);
        `task` e uma das tarefas do modelo (`classify`, `suggest`, `topics`, `extract`).
        """
        ...
