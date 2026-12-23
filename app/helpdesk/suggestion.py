from typing import Iterator

from . import config
from .ports import CapacidadeLLM
from .schemas import ReplySuggestion, TicketInput


def suggest(ticket: TicketInput, llm: CapacidadeLLM) -> ReplySuggestion:
    text = llm.gerar(config.SUGGESTION_CAPABILITY, "suggest", ticket.text)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)


def sugerir_em_trechos(ticket: TicketInput, llm: CapacidadeLLM) -> Iterator[str]:
    """Sugestao em trechos: cada pedaco segue para o atendente assim que chega.

    Nada aqui junta o texto inteiro: o trecho que chega e o trecho que sai.
    """
    return llm.gerar_em_trechos(config.SUGGESTION_CAPABILITY, "suggest", ticket.text)
