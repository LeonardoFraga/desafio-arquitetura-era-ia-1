import json
import logging
from collections.abc import AsyncIterator

from .ports import LanguageModel, ModelUnavailable
from .schemas import TicketInput

# Cada um fica abaixo dos 30 s sem bytes que a borda tolera.
FIRST_TEXT_DEADLINE_SECONDS = 20
SILENCE_DEADLINE_SECONDS = 8

logger = logging.getLogger(__name__)


async def suggest(ticket: TicketInput, model: LanguageModel) -> AsyncIterator[str]:
    """Só devolve os eventos depois do primeiro texto: antes dele, a falha ainda pode mudar o status HTTP."""
    texts = model.stream("suggest-reply", f"TASK: suggest\n{ticket.text}",
                         FIRST_TEXT_DEADLINE_SECONDS, SILENCE_DEADLINE_SECONDS)
    first = await anext(texts)
    return _events(ticket.ticket_id, first, texts)


async def _events(ticket_id: str, first: str, texts: AsyncIterator[str]) -> AsyncIterator[str]:
    yield _data({"chunk": first})
    try:
        async for text in texts:
            yield _data({"chunk": text})
    except ModelUnavailable:
        yield _error(ticket_id)
    except Exception:
        logger.exception("Falha inesperada na sugestão do ticket %s", ticket_id)
        yield _error(ticket_id)
    else:
        yield "event: end\n" + _data({"ticket_id": ticket_id})


def _error(ticket_id: str) -> str:
    return "event: error\n" + _data({"ticket_id": ticket_id, "message": "A geração foi interrompida"})


def _data(content: dict) -> str:
    return f"data: {json.dumps(content, ensure_ascii=False)}\n\n"
