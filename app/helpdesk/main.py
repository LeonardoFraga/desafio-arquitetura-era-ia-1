import os

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import classification, extraction, report, suggestion
from .gateway import Gateway
from .ports import ModelUnavailable
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)
from .tickets import TicketFile

app = FastAPI(title="Helpdesk")
model = Gateway(os.environ["GATEWAY_URL"], os.environ["GATEWAY_API_KEY"])
tickets = TicketFile(os.environ["TICKETS_FILE"])


@app.exception_handler(ModelUnavailable)
async def model_unavailable(request, error):
    return JSONResponse({"detail": "Serviço de IA indisponível no momento. Tente novamente."}, status_code=503)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
async def classify_ticket(ticket: TicketInput) -> Classification:
    return await classification.classify(ticket, model)


@app.post("/tickets/reply-suggestion")
async def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return await suggestion.suggest(ticket, model)


@app.post("/tickets/extraction")
async def extract_order_data(ticket: TicketInput) -> OrderData:
    return await extraction.extract(ticket, model)


@app.post("/reports/topics")
async def topics_report(period: PeriodInput) -> TopicsReport:
    return await report.topics(period, tickets, model)
