from .ports import LanguageModel
from .schemas import ReplySuggestion, TicketInput

# Abaixo dos 30 s da borda.
DEADLINE_SECONDS = 25


async def suggest(ticket: TicketInput, model: LanguageModel) -> ReplySuggestion:
    text = await model.generate("suggest-reply", f"TASK: suggest\n{ticket.text}", DEADLINE_SECONDS)
    return ReplySuggestion(ticket_id=ticket.ticket_id, suggestion=text)
