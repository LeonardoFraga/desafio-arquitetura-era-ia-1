from .ports import LanguageModel
from .schemas import ReplySuggestion, TicketInput


def suggest(ticket: TicketInput, model: LanguageModel) -> ReplySuggestion:
    text = model.generate("suggest-reply", f"TASK: suggest\n{ticket.text}")
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
