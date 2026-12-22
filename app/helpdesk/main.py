import os

from fastapi import FastAPI

from . import classification, extraction, report, suggestion
from .gateway import Gateway
from .schemas import (Classification, OrderData, PeriodInput, ReplySuggestion, TicketInput,
                      TopicsReport)
from .tickets import TicketFile

app = FastAPI(title="Helpdesk")
model = Gateway(os.environ["GATEWAY_URL"], os.environ["GATEWAY_API_KEY"])
tickets = TicketFile(os.environ["TICKETS_FILE"])


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tickets/classification")
def classify_ticket(ticket: TicketInput) -> Classification:
    return classification.classify(ticket, model)


@app.post("/tickets/reply-suggestion")
def suggest_reply(ticket: TicketInput) -> ReplySuggestion:
    return suggestion.suggest(ticket, model)


@app.post("/tickets/extraction")
def extract_order_data(ticket: TicketInput) -> OrderData:
    return extraction.extract(ticket, model)


@app.post("/reports/topics")
def topics_report(period: PeriodInput) -> TopicsReport:
    return report.topics(period, tickets, model)
