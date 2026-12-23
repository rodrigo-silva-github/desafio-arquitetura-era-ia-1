from . import config
from .ports import CapacidadeLLM
from .schemas import ReplySuggestion, TicketInput


def suggest(ticket: TicketInput, llm: CapacidadeLLM) -> ReplySuggestion:
    text = llm.gerar(config.SUGGESTION_CAPABILITY, "suggest", ticket.text)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
