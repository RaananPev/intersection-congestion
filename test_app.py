import asyncio
import time
from types import SimpleNamespace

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
    monkeypatch.setattr(ai, "ask_claude", unavailable)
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
    response = client.post("/api/detections", content=body)
    assert response.status_code == code
    assert message in response.json()["detail"]
    assert client.get("/api/summary").json()["added"] == 0


def test_question_falls_back_when_ai_fails(client):
    data = client.post("/api/ask", json=QUESTION).json()
    assert data["source"] == "fallback"
    assert "1. Main St & 1st Ave (INT-1, Phoenix): CRITICAL, 66.06s" in data["answer"]
    assert "Austin" not in data["answer"]
    assert client.post("/api/ask", json={"question": " "}).status_code == 400


def test_question_falls_back_when_ai_is_slow(client, monkeypatch):
    async def slow(*args):
        await asyncio.sleep(30)
    monkeypatch.setattr(ai, "ask_claude", slow)
    monkeypatch.setattr(ai, "TIMEOUT_SECONDS", 0.05)
    start = time.monotonic()
    assert client.post("/api/ask", json=QUESTION).json()["source"] == "fallback"
    assert time.monotonic() - start < 5


def fake_claude(monkeypatch, text, stop_reason="end_turn"):
    """Replaces the SDK client; returns the list of requests it receives."""
    calls = []

    class Client:
        def __init__(self, **kwargs):
            self.messages = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])

    monkeypatch.setattr(ai.anthropic, "AsyncAnthropic", Client)
    return calls


@pytest.mark.parametrize("text, stop_reason, source", [
    ("Handle INT-1 first.", "end_turn", "ai"),
    ("INT-9 is not in the data.", "end_turn", "ai"),  # the question names INT-9
    ("Handle INT-77 first.", "end_turn", "fallback"),
    ("Handle INT-1", "max_tokens", "fallback"),
    ("", "refusal", "fallback"),
])
def test_ai_answers_are_checked(monkeypatch, text, stop_reason, source):
    calls = fake_claude(monkeypatch, text, stop_reason)
    client = TestClient(create_app())
    response = client.post("/api/ask", json={"question": "Is INT-9 worse than INT-1?"})
    assert response.json()["source"] == source
    assert '"average_wait_seconds": 66.06' in calls[0]["messages"][0]["content"]
