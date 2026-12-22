from typing import TYPE_CHECKING

import config
from helpdesk import schemas
from helpdesk.ports import LanguageModel
from helpdesk.schemas import Order, Ticket

if TYPE_CHECKING:
    from helpdesk.ports import model


def run():
    from ..adapters import retry
    return retry.policy()
