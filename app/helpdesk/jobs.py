import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .ports import ModelUnavailable
from .schemas import JobStatus

Progress = Callable[[int, int], None]
Work = Callable[[Progress], Awaitable[Any]]

logger = logging.getLogger(__name__)


class Jobs:
    """Estado só em memória: exige um único processo e não sobrevive a reinício."""

    def __init__(self):
        self._statuses: dict[str, JobStatus] = {}
        self._results: dict[str, Any] = {}
        # O loop de eventos só guarda referência fraca às tarefas.
        self._tasks: set[asyncio.Task] = set()

    def start(self, work: Work, deadline: float) -> str:
        job_id = uuid.uuid4().hex
        self._statuses[job_id] = JobStatus(state="pending")
        task = asyncio.create_task(self._run(job_id, work, deadline))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job_id

    def status(self, job_id: str) -> JobStatus | None:
        return self._statuses.get(job_id)

    def result(self, job_id: str) -> Any | None:
        return self._results.get(job_id)

    async def _run(self, job_id: str, work: Work, deadline: float) -> None:
        def progress(done: int, total: int) -> None:
            self._statuses[job_id] = JobStatus(state="running", progress=f"{done}/{total}")

        try:
            async with asyncio.timeout(deadline):
                self._results[job_id] = await work(progress)
            self._statuses[job_id] = JobStatus(state="done")
        except ModelUnavailable as error:
            self._fail(job_id, str(error))
        except TimeoutError:
            self._fail(job_id, "O prazo da tarefa terminou antes do resultado.")
        except Exception:
            logger.exception("Falha inesperada na tarefa %s", job_id)
            self._fail(job_id, "Falha inesperada ao processar a tarefa.")

    def _fail(self, job_id: str, reason: str) -> None:
        self._statuses[job_id] = JobStatus(state="failed", reason=reason)
