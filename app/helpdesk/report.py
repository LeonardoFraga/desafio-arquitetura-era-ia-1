import asyncio
import json
from collections.abc import Callable
from itertools import batched

from fastapi import HTTPException

from .ports import LanguageModel, TicketSource
from .schemas import PeriodInput, Ticket, Topic, TopicsReport

TICKETS_PER_CALL = 150
# Abaixo dos 60 s em que uma tarefa sem saída precisa chegar a failed.
DEADLINE_SECONDS = 55
# Com os dois primeiros destinos travados, o terceiro só responde perto dos 31 s.
BATCH_DEADLINE_SECONDS = 45


def check_period(period: PeriodInput) -> None:
    if period.start > period.end:
        raise HTTPException(status_code=422, detail="A data inicial é posterior à data final")


async def topics(period: PeriodInput, tickets: TicketSource, model: LanguageModel,
                 progress: Callable[[int, int], None]) -> TopicsReport:
    selected = await asyncio.to_thread(tickets.in_period, period.start, period.end)
    processed = 0
    progress(processed, len(selected))

    async def analyze(batch: tuple[Ticket, ...]) -> list[dict]:
        nonlocal processed
        content = "\n".join(f"[{t.id}] {t.text}" for t in batch)
        text = await model.generate("topics-report", f"TASK: topics\n{content}", BATCH_DEADLINE_SECONDS)
        found = json.loads(text)["topics"]
        processed += len(batch)
        progress(processed, len(selected))
        return found

    # O mês inteiro não cabe numa chamada: processa em lotes, todos de uma vez.
    try:
        async with asyncio.TaskGroup() as group:
            batches = [group.create_task(analyze(batch)) for batch in batched(selected, TICKETS_PER_CALL)]
    except ExceptionGroup as failures:
        raise failures.exceptions[0]

    # Soma na ordem dos lotes, não na de chegada: os exemplos são os três primeiros.
    totals: dict[str, dict] = {}
    for batch in batches:
        for item in batch.result():
            current = totals.setdefault(item["topic"], {"count": 0, "examples": []})
            current["count"] += item["count"]
            current["examples"] = (current["examples"] + item["examples"])[:3]

    items = [Topic(topic=name, **data) for name, data in totals.items()]
    items.sort(key=lambda t: (-t.count, t.topic))
    return TopicsReport(start=period.start, end=period.end, total_tickets=len(selected), topics=items)
