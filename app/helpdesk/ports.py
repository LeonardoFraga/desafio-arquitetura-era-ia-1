from typing import Protocol


class LanguageModel(Protocol):
    def generate(self, capability: str, message: str) -> str: ...
