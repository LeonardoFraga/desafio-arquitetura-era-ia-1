from datetime import date
from typing import Protocol

from .schemas import Ticket


class ModelUnavailable(Exception):
    pass


class LanguageModel(Protocol):
    async def generate(self, capability: str, message: str, deadline: float) -> str: ...


class TicketSource(Protocol):
    def in_period(self, start: date, end: date) -> list[Ticket]: ...
