"""A porta da capacidade de geracao de texto.

As features dependem desta interface, nunca de um provedor ou de um formato de API:
quem decide qual modelo fisico responde a uma capacidade e o gateway, atras da
infraestrutura. As implementacoes vivem em `adapters/`.

Duas formas de consumir a mesma capacidade: inteira (`gerar`) ou em trechos
(`gerar_em_trechos`), conforme o modo de execucao que a feature assumiu na versao final.
"""

from typing import Iterator, Protocol


class CapacidadeLLM(Protocol):
    """Uma capacidade logica de geracao de texto."""

    def gerar(self, capacidade: str, task: str, conteudo: str) -> str:
        """Devolve a resposta do modelo para a tarefa pedida.

        `capacidade` e o nome logico conhecido pela aplicacao (ex.: `classificacao-ticket`);
        `task` e uma das tarefas do modelo (`classify`, `suggest`, `topics`, `extract`).
        """
        ...

    def gerar_em_trechos(self, capacidade: str, task: str, conteudo: str) -> Iterator[str]:
        """Devolve a resposta em trechos, na ordem, conforme eles chegam.

        Quem consome repassa cada trecho adiante e nao precisa juntar o texto inteiro
        antes: e o que faz a sugestao aparecer para o atendente enquanto e gerada.
        """
        ...
