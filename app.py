"""Web app: loads the CSVs at startup and serves the API and dashboard.

Handlers are async and never pause while changing data, so no locks are needed (one process).
"""
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

import ai
import logic

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")  # GEMINI_API_KEY, optional


async def read_json_object(request):
    # Browsers let any website send text/plain here, but not JSON, so this blocks forged requests
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Content-Type must be application/json")
    try:
        body = await request.json()
    except (ValueError, RecursionError):
        raise HTTPException(400, "Request body must be valid JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(400, "Request body must be a JSON object")
    return body


def create_app():
    app = FastAPI(title="Intersection congestion")
    store = logic.load_store(ROOT / "intersections.csv", ROOT / "detections.csv")

    def now_text():
        now = logic.get_now(store)
        return now and now.isoformat().replace("+00:00", "Z")

    @app.get("/")
    async def dashboard():
        return FileResponse(ROOT / "static" / "index.html")

    @app.get("/api/intersections")
    async def intersections(city: str = "", status: str = ""):
        city, status = city.strip().lower(), status.strip().upper()
        if status and status not in logic.STATUSES:
            raise HTTPException(400, f"Unknown status. Use one of: {', '.join(logic.STATUSES)}")
        return [i for i in logic.summarize(store)
                if (not city or i["city"].lower() == city) and (not status or i["status"] == status)]

    @app.get("/api/summary")
    async def summary():
        return {
            "now": now_text(),
            "accepted": store.csv_accepted,
            "rejected": sum(r["file"] == "detections.csv" for r in store.rejections),
            "added": len(store.detections) - store.csv_accepted,
            "rejections": store.rejections,
            "cities": sorted({i["city"] for i in store.intersections.values()}),
            "statuses": logic.STATUSES,
            "thresholds": {"warning": logic.WARNING_AT, "critical": logic.CRITICAL_AT},
        }

    @app.post("/api/detections", status_code=201)
    async def create_detection(request: Request):
        body = await read_json_object(request)
        try:
            detection = logic.add_detection(store, body)
        except ValueError as e:
            # Broken Unicode such as "\ud800" is valid JSON input but cannot be sent back
            message = str(e).encode("utf-8", "replace").decode()
            raise HTTPException(422, message) from None
        return next(i for i in logic.summarize(store) if i["id"] == detection.intersection_id)

    @app.post("/api/ask")
    async def ask(request: Request):
        question = (await read_json_object(request)).get("question")
        if not isinstance(question, str) or not question.strip():
            raise HTTPException(400, "Please type a question")
        if len(question) > 500:
            raise HTTPException(400, "Please keep the question to 500 characters or fewer")
        return await ai.answer(question.strip(), now_text(), logic.summarize(store))

    return app


app = create_app()
