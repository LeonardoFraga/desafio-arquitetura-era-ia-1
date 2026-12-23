import json
import re

from fastapi import HTTPException

from .ports import LanguageModel
from .schemas import OrderData, TicketInput

ORDER_FORMAT = re.compile(r"^#\d{6}$")

# Abaixo dos 15 s aceitos para uma resposta síncrona.
DEADLINE_SECONDS = 14


async def extract(ticket: TicketInput, model: LanguageModel) -> OrderData:
    text = await model.generate("extract-order", f"TASK: extract\n{ticket.text}", DEADLINE_SECONDS)
    data = json.loads(text)
    order_number = data.get("order_number")
    if order_number is not None and not ORDER_FORMAT.match(order_number):
        raise HTTPException(status_code=502, detail="Número de pedido em formato inválido")
    return OrderData(ticket_id=ticket.ticket_id, order_number=order_number, product=data.get("product"))
