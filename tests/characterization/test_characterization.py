import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest

BASE_URL = os.environ.get("HELPDESK_URL", "http://localhost:8000")
PROVIDER_URL = os.environ.get("PROVIDER_URL", "http://localhost:8090")
# Maior que os 30 s da borda: um 504 dela aparece como 504, não como timeout do teste.
TIMEOUT_SECONDS = 60


def load_cases():
    cases = {}
    for file in sorted((Path(__file__).parent / "cases").glob("*.json")):
        feature = json.loads(file.read_text(encoding="utf-8"))
        for case in feature["cases"]:
            cases[f"{file.stem}: {case['name']}"] = (feature["path"], case)
    return cases


CASES = load_cases()
CONCURRENT_CASE = "reply-suggestion: entrega, em texto com quebra de linha"


def without_pydantic_wording(body):
    """Dos erros de validação, fixa tipo, campo, valor recusado e tamanho mínimo; da mensagem, só que ela existe."""
    if isinstance(body, dict) and isinstance(body.get("detail"), list):
        errors = []
        for error in body["detail"]:
            fixed = {"type": error["type"], "loc": error["loc"], "input": error["input"],
                     "msg": "<texto>" if error["msg"] else ""}
            if error["type"] == "string_too_short":
                fixed["ctx"] = {"min_length": error["ctx"]["min_length"]}
            errors.append(fixed)
        return {**body, "detail": errors}
    return body


@pytest.fixture(scope="session")
def helpdesk():
    with httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError as error:
            pytest.exit(f"A aplicação não está no ar em {BASE_URL}: {error}\n"
                        "Suba o ambiente com: docker compose up -d --build --wait", returncode=2)
        yield client


def check(helpdesk, path, case):
    request = case["request"]
    # Um request em texto vai como está: é o caso do JSON malformado.
    if isinstance(request, str):
        body = {"content": request, "headers": {"Content-Type": "application/json"}}
    else:
        body = {"json": request}
    response = helpdesk.post(path, **body)

    assert response.status_code == case["status"], response.text
    assert response.headers["content-type"] == "application/json"
    assert without_pydantic_wording(response.json()) == case["response"]


def suggestion_calls():
    calls = httpx.get(f"{PROVIDER_URL}/admin/calls").raise_for_status().json()
    return {call["id"] for call in calls if call["task"] == "suggest"}


@pytest.mark.parametrize("name", [CONCURRENT_CASE])
def test_slow_request_does_not_hold_a_fast_one(helpdesk, name):
    previous_calls = suggestion_calls()
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(check, helpdesk, *CASES[name])
        deadline = time.monotonic() + 10
        while not suggestion_calls() - previous_calls:
            assert time.monotonic() < deadline, "a sugestão não chegou ao provider"
            time.sleep(0.05)

        check(helpdesk, *CASES["classification: entrega com prioridade média"])
        suggestion_finished_first = pending.done()
        pending.result()
    assert not suggestion_finished_first, "a classificação esperou a sugestão terminar"


@pytest.mark.parametrize("name", [name for name in CASES if name != CONCURRENT_CASE])
def test_response_is_unchanged(helpdesk, name):
    check(helpdesk, *CASES[name])
