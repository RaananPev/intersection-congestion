import asyncio
import json
import time
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient

import ai
from app import create_app

NEW = {"event_id": "N1", "intersection_id": "INT-4", "timestamp": "2026-12-20T09:00:00Z",
       "vehicle_count": 10, "avg_wait_seconds": 90}
QUESTION = {"question": "Which intersection in Phoenix should I handle first, and why?"}


@pytest.fixture
def client(monkeypatch):
    async def unavailable(*args):
        raise RuntimeError("tests never call the real AI")
    monkeypatch.setattr(ai, "ask_gemini", unavailable)
    return TestClient(create_app())


def ids(response):
    assert response.status_code == 200
    return [i["id"] for i in response.json()]


def test_list_and_filters(client):
    url = "/api/intersections"
    assert ids(client.get(url)) == ["INT-1", "INT-3", "INT-4", "INT-2", "INT-5"]
    assert ids(client.get(url, params={"city": "phoenix"})) == ["INT-1", "INT-2"]
    assert ids(client.get(url, params={"status": "OK"})) == ["INT-2", "INT-5"]
    assert ids(client.get(url, params={"city": "Austin", "status": "warning"})) == ["INT-3"]
    assert ids(client.get(url, params={"city": "Nowhere"})) == []
    assert client.get(url, params={"status": "BAD"}).status_code == 400


def test_summary(client):
    data = client.get("/api/summary").json()
    assert (data["accepted"], data["rejected"], data["added"]) == (9, 5, 0)
    assert len(data["rejections"]) == 5
    assert data["thresholds"] == {"warning": 35, "critical": 60}


def test_valid_detection_updates_results_immediately(client):
    response = client.post("/api/detections", json=NEW)
    assert response.status_code == 201
    assert response.json()["status"] == "CRITICAL"
    assert ids(client.get("/api/intersections"))[0] == "INT-4"
    again = client.post("/api/detections", json=NEW)
    assert again.status_code == 422 and "duplicate" in again.json()["detail"]


def test_new_detection_can_move_now_for_everyone(client):
    client.post("/api/detections", json={**NEW, "timestamp": "2026-12-20T12:00:00Z"})
    statuses = {i["id"]: i["status"] for i in client.get("/api/intersections").json()}
    assert statuses.pop("INT-4") == "CRITICAL"
    assert set(statuses.values()) == {"NO_DATA"}


@pytest.mark.parametrize("body, code, message", [
    (b"{oops", 400, "valid JSON"), (b"", 400, "valid JSON"), (b"\xff", 400, "valid JSON"),
    (b"[]", 400, "JSON object"), (b"{}", 422, "event_id is missing"),
    (b'{"event_id":"X","intersection_id":"INT-1","timestamp":"2026-12-20T09:00:00Z",'
     b'"vehicle_count":NaN,"avg_wait_seconds":1}', 422, "vehicle_count must be a number"),
    (rb'{"event_id":"X","intersection_id":"\ud800"}', 422, "unknown intersection '?'"),
])
def test_bad_input_gets_a_clear_4xx(client, body, code, message):
    response = client.post("/api/detections", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == code
    assert message in response.json()["detail"]
    assert client.get("/api/summary").json()["added"] == 0


@pytest.mark.parametrize("content_type", ["text/plain", "application/x-www-form-urlencoded", None])
def test_other_websites_cannot_send_forged_requests(client, content_type):
    headers = {"Content-Type": content_type} if content_type else {}
    for path, body in [("/api/detections", NEW), ("/api/ask", QUESTION)]:
        assert client.post(path, content=json.dumps(body), headers=headers).status_code == 415
    assert client.get("/api/summary").json()["added"] == 0


def test_question_falls_back_when_ai_fails(client):
    data = client.post("/api/ask", json=QUESTION).json()
    assert data["source"] == "fallback"
    assert "1. Main St & 1st Ave (INT-1, Phoenix): CRITICAL, 66.06s" in data["answer"]
    assert "Austin" not in data["answer"]
    assert client.post("/api/ask", json={"question": " "}).status_code == 400
    assert client.post("/api/ask", json={"question": "x" * 500}).status_code == 200
    assert client.post("/api/ask", json={"question": "x" * 501}).status_code == 400


@pytest.mark.parametrize("question, listed, missing", [
    ("Why is int-3 a warning?", ["INT-3"], None),
    ("Is Oak St & 5th Ave busy?", ["INT-2"], None),
    ("Compare INT-4 with Phoenix", ["INT-1", "INT-4", "INT-2"], None),
    ("Is INT-9 worse than INT-1?", ["INT-1"], "INT-9"),
    ("What about INT-12?", ["INT-1", "INT-3", "INT-4", "INT-2", "INT-5"], "INT-12"),
])
def test_fallback_lists_what_the_question_names(client, question, listed, missing):
    answer = client.post("/api/ask", json={"question": question}).json()["answer"]
    rows = [line for line in answer.splitlines() if line[0].isdigit()]
    assert [next(f"INT-{n}" for n in range(1, 6) if f"(INT-{n}," in row) for row in rows] == listed
    assert (f"Not in the data: {missing}." in answer) if missing else ("Not in the data" not in answer)


def test_question_falls_back_when_ai_is_slow(client, monkeypatch):
    async def slow(*args):
        await asyncio.sleep(30)
    monkeypatch.setattr(ai, "ask_gemini", slow)
    monkeypatch.setattr(ai, "TIMEOUT_SECONDS", 0.05)
    start = time.monotonic()
    assert client.post("/api/ask", json=QUESTION).json()["source"] == "fallback"
    assert time.monotonic() - start < 5


def fake_gemini(monkeypatch, *responses):
    """Answers the app's web requests with the given responses; returns the requests it receives."""
    calls, queue = [], list(responses)

    def handle(request):
        calls.append(request)
        return queue.pop(0)

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(ai.httpx, "AsyncClient",
                        partial(httpx.AsyncClient, transport=httpx.MockTransport(handle)))
    return calls


def gemini_reply(text, reason="STOP"):
    parts = [{"text": "Thinking about INT-88", "thought": True}, {"text": text}]
    return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}, "finishReason": reason}]})


@pytest.mark.parametrize("response, source", [
    (gemini_reply("Handle INT-1 first."), "ai"),
    (gemini_reply("INT-9 is not in the data."), "ai"),  # the question names INT-9
    (gemini_reply("Handle INT-77 first."), "fallback"),
    (gemini_reply("Handle INT-1", "MAX_TOKENS"), "fallback"),
    (gemini_reply(""), "fallback"),
    (httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}), "fallback"),
    (httpx.Response(200, text="<html>"), "fallback"),
    (httpx.Response(200, json=[]), "fallback"),
    (httpx.Response(400), "fallback"),  # wrong key
    (httpx.Response(429), "fallback"),  # free limit reached
    (httpx.Response(503), "fallback"),
])
def test_ai_answers_are_checked(monkeypatch, response, source):
    calls = fake_gemini(monkeypatch, response)
    client = TestClient(create_app())
    data = client.post("/api/ask", json={"question": "Is INT-9 worse than INT-1?"}).json()
    assert data["source"] == source
    assert "INT-88" not in data["answer"]
    sent = json.loads(calls[0].content)["contents"][0]["parts"][0]["text"]
    assert '"average_wait_seconds": 66.06' in sent
    assert "test-key" not in str(calls[0].url)


def test_invented_ids_are_found_in_any_id_format():
    data = [{"id": "PHX-1"}, {"id": "Loop7b"}, {"id": "12"}]
    assert ai._ids("Handle phx-99, then LOOP8B. Wait is 66.06 s.", data) == {"PHX-99", "LOOP8B"}


def test_without_a_key_nothing_is_sent(monkeypatch):
    calls = fake_gemini(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", " ")
    client = TestClient(create_app())
    assert client.post("/api/ask", json=QUESTION).json()["source"] == "fallback"
    assert calls == []
