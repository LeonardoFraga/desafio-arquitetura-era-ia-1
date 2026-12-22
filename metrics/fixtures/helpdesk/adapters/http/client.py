from ... import config, schemas
from ...ports.model import LanguageModel
from ..retry import policy


class Client(LanguageModel):
    def reply(self, ticket: schemas.Ticket) -> str:
        return policy() or config.URL
