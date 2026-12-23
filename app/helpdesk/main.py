import os

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse

from . import classification, extraction, report, suggestion
from .gateway import Gateway
from .jobs import Jobs
from .ports import ModelUnavailable
from .schemas import (Classification, JobStatus, OrderData, PeriodInput, TicketInput,
                      TopicsReport)
from .tickets import TicketFile

app = FastAPI(title="Helpdesk")
model = Gateway(os.environ["GATEWAY_URL"], os.environ["GATEWAY_API_KEY"])
tickets = TicketFile(os.environ["TICKETS_FILE"])
jobs = Jobs()


@app.exception_handler(ModelUnavailable)
async def model_unavailable(request, error):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
async def classify_ticket(ticket: TicketInput) -> Classification:
    return await classification.classify(ticket, model)


@app.post("/tickets/reply-suggestion")
async def suggest_reply(ticket: TicketInput) -> StreamingResponse:
    events = await suggestion.suggest(ticket, model)
    return StreamingResponse(events, headers={"Content-Type": "text/event-stream"})


@app.post("/tickets/extraction")
async def extract_order_data(ticket: TicketInput) -> OrderData:
    return await extraction.extract(ticket, model)


@app.post("/reports/topics", status_code=202)
async def request_topics_report(period: PeriodInput) -> Response:
    report.check_period(period)
    job_id = jobs.start(lambda progress: report.topics(period, tickets, model, progress),
                        report.DEADLINE_SECONDS)
    location = app.url_path_for("topics_report_status", job_id=job_id)
    return Response(status_code=202, headers={"Location": location, "Retry-After": "5"})


@app.get("/reports/topics/status/{job_id}", response_model=JobStatus, response_model_exclude_none=True)
async def topics_report_status(job_id: str):
    status = jobs.status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")
    if status.state == "done":
        return RedirectResponse(app.url_path_for("topics_report", job_id=job_id), status_code=303)
    return status


@app.get("/reports/topics/{job_id}")
async def topics_report(job_id: str) -> TopicsReport:
    result = jobs.result(job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado ou ainda não pronto")
    return result
