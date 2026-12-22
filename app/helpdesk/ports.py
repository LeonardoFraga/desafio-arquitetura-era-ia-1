from datetime import date
from typing import Protocol

from .schemas import Ticket


class LanguageModel(Protocol):
    def generate(self, capability: str, message: str) -> str: ...


class TicketSource(Protocol):
    def in_period(self, start: date, end: date) -> list[Ticket]: ...
