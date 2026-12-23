from collections.abc import AsyncIterator
from datetime import date
from typing import Protocol

from .schemas import Ticket


class ModelUnavailable(Exception):
    def __init__(self):
        super().__init__("Serviço de IA indisponível no momento. Tente novamente.")


class LanguageModel(Protocol):
    async def generate(self, capability: str, message: str, deadline: float) -> str: ...

    def stream(self, capability: str, message: str, first_text_deadline: float,
               silence_deadline: float) -> AsyncIterator[str]: ...


class TicketSource(Protocol):
    def in_period(self, start: date, end: date) -> list[Ticket]: ...
