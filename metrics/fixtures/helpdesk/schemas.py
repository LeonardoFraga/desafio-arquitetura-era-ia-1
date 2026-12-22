from dataclasses import dataclass


@dataclass
class Ticket:
    id: str


class Order:
    class Item:
        pass
