import abc
import typing as t
from abc import ABC
from typing import Protocol as P

from ..schemas import Ticket

T = t.TypeVar("T")


class LanguageModel(P):
    def reply(self, ticket: Ticket) -> str: ...


class Repository(t.Protocol[T]):
    def get(self, id: str) -> T: ...


class Clock(abc.ABC):
    pass


class FixedClock(Clock):
    pass


class Job(ABC):
    class Options:
        pass
