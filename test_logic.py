import time
from pathlib import Path

import pytest

from logic import Store, add_detection, get_now, load_store, status_for, summarize

ROOT = Path(__file__).parent


def make_store(*ids):
    return Store(intersections={i: {"id": i, "name": i, "city": "X"} for i in ids or ("A",)})


def row(**changes):
    return {"event_id": "1", "intersection_id": "A", "timestamp": "2026-01-01T10:00:00Z",
            "vehicle_count": 10, "avg_wait_seconds": 20, **changes}


def test_supplied_files():
    store = load_store(ROOT / "intersections.csv", ROOT / "detections.csv")
    assert store.csv_accepted == 9
    assert [(r["line"], r["id"], r["reason"]) for r in store.rejections] == [
        (7, "E05", "duplicate event_id 'E05'"),
        (10, "E08", "vehicle_count must not be negative, got -5"),
        (12, "E10", "unknown intersection 'INT-9'"),
        (13, "E11", "invalid timestamp 'not-a-date'"),
        (15, "E13", "avg_wait_seconds is missing"),
    ]
    assert get_now(store).isoformat() == "2026-12-20T09:00:00+00:00"
    assert [(r["id"], r["status"], r["average_wait_seconds"], r["total_vehicles"])
            for r in summarize(store)] == [
        ("INT-1", "CRITICAL", 66.06, 157),
        ("INT-3", "WARNING", 36.69, 65),
        ("INT-4", "NO_DATA", None, 0),
        ("INT-2", "OK", 26.44, 45),
        ("INT-5", "OK", 0.0, 0),
    ]


@pytest.mark.parametrize("changes, reason", [
    ({"event_id": " "}, "event_id is missing"),
    ({"event_id": 5}, "event_id is missing or not text"),
    ({"intersection_id": "Z"}, "unknown intersection"),
    ({"timestamp": None}, "timestamp is missing"),
    ({"timestamp": "2026-13-01T00:00:00Z"}, "invalid timestamp"),
    ({"timestamp": "2026-01-01"}, "invalid timestamp"),
    ({"timestamp": 1700000000}, "timestamp must be text"),
    ({"timestamp": "0001-01-01T00:00:00+05:00"}, "invalid timestamp"),
    ({"vehicle_count": -1}, "vehicle_count must not be negative"),
    ({"avg_wait_seconds": -0.1}, "avg_wait_seconds must not be negative"),
    ({"avg_wait_seconds": ""}, "avg_wait_seconds is missing"),
    ({"avg_wait_seconds": "abc"}, "avg_wait_seconds must be a number"),
    ({"avg_wait_seconds": "NaN"}, "avg_wait_seconds must be a number"),
    ({"vehicle_count": "1_000"}, "vehicle_count must be a number"),
    ({"vehicle_count": float("inf")}, "vehicle_count must be a number"),
    ({"vehicle_count": True}, "vehicle_count must be a number"),
    ({"vehicle_count": 10 ** 400}, "vehicle_count must be a number"),
    ({"vehicle_count": 1e300}, "vehicle_count is too large"),
])
def test_invalid_detection_is_rejected(changes, reason):
    store = make_store()
    with pytest.raises(ValueError, match=reason):
        add_detection(store, row(**changes))
    assert store.detections == {}


def test_all_problems_are_reported_together():
    with pytest.raises(ValueError, match="unknown intersection 'Z'; .*negative"):
        add_detection(make_store(), row(intersection_id="Z", vehicle_count=-1))


def test_rejected_row_does_not_reserve_its_event_id():
    store = make_store()
    with pytest.raises(ValueError):
        add_detection(store, row(vehicle_count=-1))
    add_detection(store, row())
    with pytest.raises(ValueError, match="duplicate"):
        add_detection(store, row())


@pytest.mark.parametrize("average, status", [
    (None, "NO_DATA"), (0, "OK"), (34.999, "OK"), (35, "WARNING"),
    (59.999, "WARNING"), (60, "CRITICAL"),
])
def test_status_boundaries(average, status):
    assert status_for(average) == status


def test_window_includes_exactly_60_minutes_ago_but_not_earlier():
    store = make_store("A", "B", "C")
    add_detection(store, row(event_id="now", intersection_id="A", timestamp="2026-01-01T12:00:00+02:00"))
    add_detection(store, row(event_id="edge", intersection_id="B", timestamp="2026-01-01T09:00:00Z"))
    add_detection(store, row(event_id="old", intersection_id="C", timestamp="2026-01-01T08:59:59Z"))
    assert {r["id"]: r["status"] for r in summarize(store)} == {"A": "OK", "B": "OK", "C": "NO_DATA"}


@pytest.fixture
def far_from_utc(monkeypatch):
    """Without this, reading a timestamp as local time would go unnoticed on a UTC machine."""
    if not hasattr(time, "tzset"):
        pytest.skip("needs time.tzset")
    monkeypatch.setenv("TZ", "TEST-3")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_timestamp_without_a_timezone_is_utc(far_from_utc):
    store = make_store()
    add_detection(store, row(timestamp="2026-01-01T10:00:00"))
    assert get_now(store).isoformat() == "2026-01-01T10:00:00+00:00"


def test_average_is_weighted_by_vehicle_count():
    store = make_store()
    add_detection(store, row(event_id="1", vehicle_count=1, avg_wait_seconds=100))
    add_detection(store, row(event_id="2", vehicle_count=9, avg_wait_seconds=10))
    assert summarize(store)[0]["average_wait_seconds"] == 19


def test_float_noise_does_not_change_the_status():
    store = make_store()
    add_detection(store, row(event_id="1", vehicle_count=0.1, avg_wait_seconds=60))
    add_detection(store, row(event_id="2", vehicle_count=0.2, avg_wait_seconds=60))
    assert summarize(store)[0]["status"] == "CRITICAL"


def test_no_detections_at_all():
    assert summarize(make_store())[0]["status"] == "NO_DATA"


def test_messy_csv_does_not_crash(tmp_path):
    (tmp_path / "i.csv").write_text("id,name,city\nA,Main,X\nA,Again,X\nB,,X\n")
    (tmp_path / "d.csv").write_bytes(
        b"event_id,intersection_id,timestamp,vehicle_count,avg_wait_seconds\n"
        b"1,A\n\n2,A,2026-01-01T10:00:00Z,1,234,20\n\xff,A,bad,1,1\n3,A,2026-01-01T10:00:00Z,1,1\n")
    store = load_store(tmp_path / "i.csv", tmp_path / "d.csv")
    assert store.csv_accepted == 1
    assert len(store.rejections) == 5


def test_oversized_csv_value_does_not_crash(tmp_path):
    (tmp_path / "i.csv").write_text("id,name,city\nA,Main,X\n")
    (tmp_path / "d.csv").write_text(
        "event_id,intersection_id,timestamp,vehicle_count,avg_wait_seconds\n"
        "1,A,2026-01-01T10:00:00Z,1,1\n"
        f"2,{'x' * 200_000},2026-01-01T10:00:00Z,1,1\n"
        "3,A,2026-01-01T10:00:00Z,1,1\n")
    store = load_store(tmp_path / "i.csv", tmp_path / "d.csv")
    assert store.csv_accepted == 2
    assert [r["id"] for r in store.rejections] == ["2"]
    assert len(store.rejections[0]["reason"]) < 100


def test_earliest_possible_timestamp_does_not_crash():
    store = make_store()
    add_detection(store, row(timestamp="0001-01-01T00:30:00Z"))
    assert summarize(store)[0]["status"] == "OK"


def test_ranking_uses_the_unrounded_average():
    store = make_store("A", "B")
    add_detection(store, row(event_id="1", intersection_id="A", vehicle_count=50, avg_wait_seconds=70.001))
    add_detection(store, row(event_id="2", intersection_id="B", vehicle_count=1, avg_wait_seconds=70.004))
    assert [r["id"] for r in summarize(store)] == ["B", "A"]


@pytest.mark.parametrize("other_count, average, vehicles", [(2, 10, 2), (0, 0, 0)])
def test_zero_vehicle_detection_has_no_weight(other_count, average, vehicles):
    store = make_store()
    add_detection(store, row(event_id="1", vehicle_count=0, avg_wait_seconds=500))
    add_detection(store, row(event_id="2", vehicle_count=other_count, avg_wait_seconds=10))
    result = summarize(store)[0]
    assert (result["status"], result["average_wait_seconds"], result["total_vehicles"]) == ("OK", average, vehicles)


def test_rejected_detection_does_not_move_now():
    store = make_store()
    add_detection(store, row())
    before = get_now(store)
    with pytest.raises(ValueError):
        add_detection(store, row(event_id="2", timestamp="2030-01-01T10:00:00Z", vehicle_count=-1))
    assert get_now(store) == before


def test_stray_quote_rejects_only_its_own_row(tmp_path):
    (tmp_path / "i.csv").write_text('id,name,city\nA,"Main St, North",X\n')
    (tmp_path / "d.csv").write_text(
        "event_id,intersection_id,timestamp,vehicle_count,avg_wait_seconds\n"
        '"1,A,2026-01-01T10:00:00Z,1,1\n'
        "2,A,2026-01-01T10:00:00Z,1,1\n"
        '"3",A,2026-01-01T10:00:00Z,1,1\n')
    store = load_store(tmp_path / "i.csv", tmp_path / "d.csv")
    assert store.intersections["A"]["name"] == "Main St, North"
    assert list(store.detections) == ["2", "3"]
    assert [(r["line"], r["reason"]) for r in store.rejections] == [(2, "unclosed or misplaced quote")]
