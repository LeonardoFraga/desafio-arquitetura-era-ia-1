import json
import os
import re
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
SUGGESTION_CASE = "reply-suggestion: entrega, em texto com quebra de linha"
REPORT_CASE = "topics-report: um dia com mais de um lote"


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


def reset_providers():
    httpx.post(f"{PROVIDER_URL}/admin/reset").raise_for_status()


@pytest.fixture(scope="session")
def helpdesk():
    with httpx.Client(base_url=BASE_URL, timeout=TIMEOUT_SECONDS) as client:
        try:
            client.get("/health").raise_for_status()
        except httpx.HTTPError as error:
            pytest.exit(f"A aplicação não está no ar em {BASE_URL}: {error}\n"
                        "Suba o ambiente com: docker compose up -d --build --wait", returncode=2)
        reset_providers()
        yield client


def post(helpdesk, path, request):
    # Um request em texto vai como está: é o caso do JSON malformado.
    if isinstance(request, str):
        return helpdesk.post(path, content=request, headers={"Content-Type": "application/json"})
    return helpdesk.post(path, json=request)


def json_body(response, status):
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/json"
    return without_pydantic_wording(response.json())


def read_events(response):
    """Devolve o texto recebido e o evento final, conferindo o formato de cada evento."""
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream"
    *chunks, final, rest = "".join(response.iter_text()).split("\n\n")
    assert rest == ""
    text = ""
    for chunk in chunks:
        assert chunk.startswith("data: "), chunk
        data = json.loads(chunk.removeprefix("data: "))
        assert list(data) == ["chunk"]
        text += data["chunk"]
    event, data = re.fullmatch(r"event: (\w+)\ndata: (.+)", final).groups()
    return text, event, json.loads(data)


def follow_report(helpdesk, request):
    """Acompanha a tarefa até ela terminar e devolve a última resposta do status."""
    started = time.monotonic()
    accepted = post(helpdesk, "/reports/topics", request)
    assert accepted.status_code == 202, accepted.text
    assert accepted.elapsed.total_seconds() <= 1
    assert int(accepted.headers["retry-after"]) > 0
    location = accepted.headers["location"]
    while time.monotonic() - started <= 60:
        status = helpdesk.get(location)
        if status.status_code == 303 or json_body(status, 200)["state"] == "failed":
            return status
        body = status.json()
        if body["state"] == "running":
            assert re.fullmatch(r"\d+/\d+", body.pop("progress"))
        assert body in ({"state": "pending"}, {"state": "running"})
        time.sleep(0.5)
    pytest.fail("a tarefa não terminou em 60 s")


def result_path(status_path):
    return status_path.replace("/status/", "/")


def check(helpdesk, path, case):
    """O corpo esperado é o mesmo da v1; só muda como ele chega nas features em streaming e assíncronas."""
    if case["status"] != 200:
        assert json_body(post(helpdesk, path, case["request"]), case["status"]) == case["response"]
    elif path == "/tickets/reply-suggestion":
        with helpdesk.stream("POST", path, json=case["request"]) as response:
            text, event, data = read_events(response)
        assert event == "end"
        assert list(data) == ["ticket_id"]
        assert {**data, "suggestion": text} == case["response"]
    elif path == "/reports/topics":
        finished = follow_report(helpdesk, case["request"])
        assert finished.status_code == 303, finished.text
        assert json_body(helpdesk.get(finished.headers["location"]), 200) == case["response"]
    else:
        assert json_body(post(helpdesk, path, case["request"]), 200) == case["response"]


@pytest.fixture(scope="session")
def checks(request, helpdesk):
    """Dispara de uma vez os casos selecionados: quase todo o tempo deles é latência do provider."""
    names = [item.callspec.params["name"] for item in request.session.items if "checks" in item.fixturenames]
    with ThreadPoolExecutor(len(names)) as pool:
        yield {name: pool.submit(check, helpdesk, *CASES[name]) for name in names}


@pytest.fixture
def fail_providers():
    """O modo é global no provider: os testes que o usam ficam no fim do arquivo, depois dos casos simultâneos."""
    def fail(mode):
        for provider in ("openai", "anthropic"):
            httpx.post(f"{PROVIDER_URL}/admin/failures", json={"provider": provider, "mode": mode}).raise_for_status()

    yield fail
    reset_providers()


@pytest.mark.parametrize("name", CASES)
def test_response_is_unchanged(checks, name):
    checks[name].result()


def test_streaming_suggestion_does_not_hold_a_fast_request(helpdesk):
    path, case = CASES[SUGGESTION_CASE]
    started = time.monotonic()
    with helpdesk.stream("POST", path, json=case["request"]) as response:
        assert next(response.iter_lines()).startswith('data: {"chunk": ')
        assert time.monotonic() - started <= 1.5

        started = time.monotonic()
        check(helpdesk, *CASES["classification: entrega com prioridade média"])
        assert time.monotonic() - started <= 3


@pytest.mark.parametrize("path", ["/reports/topics/status/desconhecido", "/reports/topics/desconhecido"])
def test_unknown_report_is_not_found(helpdesk, path):
    assert "detail" in json_body(helpdesk.get(path), 404)


def test_report_is_not_found_until_it_is_ready(helpdesk):
    accepted = post(helpdesk, "/reports/topics", CASES[REPORT_CASE][1]["request"])
    assert "detail" in json_body(helpdesk.get(result_path(accepted.headers["location"])), 404)


def test_failure_after_the_first_text_becomes_an_event(helpdesk, fail_providers):
    fail_providers("midstream_error")
    path, case = CASES[SUGGESTION_CASE]
    with helpdesk.stream("POST", path, json=case["request"]) as response:
        text, event, data = read_events(response)
    assert event == "error"
    assert data == {"ticket_id": case["request"]["ticket_id"], "message": "A geração foi interrompida"}
    assert text and case["response"]["suggestion"].startswith(text)


def test_suggestion_without_any_provider_fails_before_streaming(helpdesk, fail_providers):
    fail_providers("error_500")
    path, case = CASES[SUGGESTION_CASE]
    assert "detail" in json_body(post(helpdesk, path, case["request"]), 503)


def test_report_without_any_provider_reaches_failed(helpdesk, fail_providers):
    fail_providers("error_500")
    finished = follow_report(helpdesk, CASES[REPORT_CASE][1]["request"])
    status = json_body(finished, 200)
    assert status["state"] == "failed"
    assert status["reason"]
    assert "detail" in json_body(helpdesk.get(result_path(finished.url.path)), 404)
