"""Validation, time window, status and ranking. No web or AI code here."""
import csv
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

WINDOW = timedelta(minutes=60)
CRITICAL_AT = 60
WARNING_AT = 35
MAX_NUMBER = 1e9  # far above any real reading; keeps the maths from overflowing
# Most urgent first. A silent sensor (NO_DATA) needs a check, so it ranks above OK.
STATUSES = ["CRITICAL", "WARNING", "NO_DATA", "OK"]
NUMERIC_FIELDS = ["vehicle_count", "avg_wait_seconds"]
# By default the csv module raises on a value over 128 KB.
csv.field_size_limit(2**31 - 1)


@dataclass
class Detection:
    event_id: str
    intersection_id: str
    timestamp: datetime  # always UTC
    vehicle_count: float
    avg_wait_seconds: float


@dataclass
class Store:
    intersections: dict = field(default_factory=dict)  # id -> {id, name, city}
    detections: dict = field(default_factory=dict)  # event_id -> Detection
    rejections: list = field(default_factory=list)  # CSV rows only
    csv_accepted: int = 0


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def _parse_timestamp(value):
    text = _text(value)
    if not text:
        raise ValueError("timestamp is missing" if value in (None, "") else "timestamp must be text")
    try:
        if len(text) <= 10:  # a date with no time of day
            raise ValueError
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError(f"invalid timestamp '{text[:50]}'") from None


def _parse_number(name, value):
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"{name} is missing")
    error = ValueError(f"{name} must be a number, got '{str(value)[:50]}'")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise error
    if isinstance(value, str) and "_" in value:  # float() would accept "1_000"
        raise error
    try:
        number = float(value)
    except (ValueError, OverflowError):
        raise error from None
    if not math.isfinite(number):
        raise error
    if number < 0:
        raise ValueError(f"{name} must not be negative, got {number:g}")
    if number > MAX_NUMBER:
        raise ValueError(f"{name} is too large, got {number:g}")
    return number


def add_detection(store, raw):
    """The only way in, for CSV rows and API calls. Raises ValueError listing every problem."""
    problems, values = [], {}

    event_id = _text(raw.get("event_id"))
    if not event_id:
        problems.append("event_id is missing or not text")
    elif event_id in store.detections:
        problems.append(f"duplicate event_id '{event_id[:50]}'")

    intersection_id = _text(raw.get("intersection_id"))
    if not intersection_id:
        problems.append("intersection_id is missing or not text")
    elif intersection_id not in store.intersections:
        problems.append(f"unknown intersection '{intersection_id[:50]}'")

    try:
        values["timestamp"] = _parse_timestamp(raw.get("timestamp"))
    except ValueError as e:
        problems.append(str(e))
    for name in NUMERIC_FIELDS:
        try:
            values[name] = _parse_number(name, raw.get(name))
        except ValueError as e:
            problems.append(str(e))

    if problems:
        raise ValueError("; ".join(problems))
    detection = Detection(event_id, intersection_id, **values)
    store.detections[event_id] = detection
    return detection


def _add_intersection(store, raw):
    row = {key: _text(raw.get(key)) for key in ("id", "name", "city")}
    missing = [key for key, value in row.items() if not value]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")
    if row["id"] in store.intersections:
        raise ValueError(f"duplicate intersection id '{row['id']}'")
    store.intersections[row["id"]] = row


def _load_csv(store, path, id_column, add):
    accepted, header = 0, None
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        for number, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line.strip():
                continue
            if header is None:
                header = next(csv.reader([line]))
                continue
            raw = {}
            try:
                # Each line is parsed on its own, so a stray quote cannot swallow the rows after it
                values = next(csv.reader([line], strict=True))
                raw = dict(zip(header, values))
                if len(values) > len(header):  # columns may have shifted
                    raise ValueError("too many columns")
                add(store, raw)
                accepted += 1
            except (ValueError, csv.Error) as e:
                store.rejections.append({
                    "file": path.name, "line": number, "id": raw.get(id_column, "")[:50],
                    "reason": "unclosed or misplaced quote" if isinstance(e, csv.Error) else str(e),
                })
    return accepted


def load_store(intersections_path, detections_path):
    store = Store()
    _load_csv(store, intersections_path, "id", _add_intersection)
    store.csv_accepted = _load_csv(store, detections_path, "event_id", add_detection)
    return store


def get_now(store):
    return max((d.timestamp for d in store.detections.values()), default=None)


def status_for(average):
    if average is None:
        return "NO_DATA"
    if average >= CRITICAL_AT:
        return "CRITICAL"
    return "WARNING" if average >= WARNING_AT else "OK"


def summarize(store):
    """Every intersection with its current figures, most urgent first."""
    now = get_now(store)
    recent = {key: [] for key in store.intersections}
    for d in store.detections.values():
        if now - d.timestamp <= WINDOW:
            recent[d.intersection_id].append(d)

    results, exact_wait = [], {}
    for key, info in store.intersections.items():
        rows = recent[key]
        vehicles = sum(d.vehicle_count for d in rows)
        if not rows:
            average = None
        elif vehicles == 0:
            average = 0.0  # sensor is reporting, nobody is waiting
        else:
            total_wait = sum(d.avg_wait_seconds * d.vehicle_count for d in rows)
            # round() here only removes float noise such as 59.99999999999999
            average = round(total_wait / vehicles, 9)
        exact_wait[key] = average or 0
        results.append({
            **info,
            "status": status_for(average),
            "average_wait_seconds": None if average is None else round(average, 2),
            "total_vehicles": int(vehicles) if vehicles == int(vehicles) else round(vehicles, 2),
        })
    results.sort(key=lambda r: (
        STATUSES.index(r["status"]), -exact_wait[r["id"]], -r["total_vehicles"], r["id"]))
    return results
