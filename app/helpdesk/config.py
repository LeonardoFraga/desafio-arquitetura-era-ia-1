import os

ANTHROPIC_API_KEY = os.environ["FAKE_ANTHROPIC_KEY"]

ANTHROPIC_BASE_URL = "http://provider-fake:8090/anthropic"

SUGGESTION_MODEL = "claude-fake-large"
REPORT_MODEL = "claude-fake-large"

MAX_OUTPUT_TOKENS = 2000

TICKETS_FILE = "/data/tickets.jsonl"
TICKETS_PER_CALL = 150
