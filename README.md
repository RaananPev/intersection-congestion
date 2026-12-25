# Intersection congestion

A small web app that loads traffic sensor data, works out the status of each intersection,
and helps an operator decide what to handle first.

## What you see

- **Handle first:** the most urgent intersection, for all cities or the one you pick, and why.
- **Ranked list:** every intersection, most urgent first, with its wait drawn against the 35 s and 60 s limits. Filter by city or status.
- **Ask about the current data:** questions such as "Which intersection in Phoenix should I handle first, and why?"
- **Add a detection:** the list updates at once, without a restart.
- **Sensor data quality:** how many CSV rows were accepted and rejected, and the reason for each rejection.

## Run it

Needs Python 3.11 or newer. Clone or download this repository, open a terminal in its folder, then:

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app
```

Open http://127.0.0.1:8000. With the supplied data, INT-1 (Main St & 1st Ave) should be first, with a 66.06 s wait.

**AI answers (optional).** Without a key the question box shows a ranked list instead.
To turn AI answers on, create a free Google Gemini key in [Google AI Studio](https://aistudio.google.com),
put it in a file named `.env` in this folder, and restart the app. Git ignores this file.

```
GEMINI_API_KEY=your-key
```

With AI on, each question and the current results are sent to Google. On the free tier,
Google may use them to improve its products.

**Tests** (no key needed, and they never call the real AI):

```bash
python -m pytest
```

## API

| Endpoint | What it does |
|---|---|
| `GET /api/intersections?city=Phoenix&status=CRITICAL` | Intersections, most urgent first. Both filters are optional. |
| `POST /api/detections` | Adds a detection. Returns 201 with the updated intersection, 400 for malformed JSON, 415 if the `Content-Type` is not JSON, 422 for invalid data. |
| `GET /api/summary` | Row counts, rejection reasons, "now", and the status limits |
| `POST /api/ask` | `{"question": "..."}`. `source` in the reply is `ai` or `fallback`. |

```bash
curl -X POST http://127.0.0.1:8000/api/detections -H 'Content-Type: application/json' \
  -d '{"event_id":"N1","intersection_id":"INT-4","timestamp":"2026-12-20T09:00:00Z","vehicle_count":10,"avg_wait_seconds":90}'
```

## Files

- `logic.py`: validation, time window, status, ranking
- `app.py`: startup and API
- `ai.py`: Gemini call, checks and fallback
- `static/index.html`: dashboard
- `test_logic.py`, `test_app.py`: tests

## Decisions

- **Zero vehicles in the window:** average 0 and `OK`. The sensor is reporting, so it is not `NO_DATA`.
- **Order:** `CRITICAL`, `WARNING`, `NO_DATA`, `OK`. A silent sensor needs a check. Ties go to the longer wait, then more vehicles.
- **Duplicate `event_id`:** the first valid row wins. A rejected row does not reserve its ID.
- **Text fields:** `event_id`, `intersection_id` and `timestamp` must be text. `"7"` is a valid `event_id`, the number `7` is not.
- **Timestamps:** compared in UTC. No timezone means UTC. A date without a time is invalid.
- **Numbers:** fractions are accepted. Blank, `NaN`, infinite, and values above 1,000,000,000 are rejected; the upper limit is our addition, to prevent overflow.
- **Rows with extra columns** are rejected, because the values may have shifted.
- **Quotes in the CSV:** each line is read on its own, so an unclosed quote rejects only that row. A quoted value cannot span lines.
- **Rounding:** status uses the unrounded average, so 59.999 displays as 60.00 but is `WARNING`.
- **Counts:** accepted and rejected cover the CSV. Detections added later are counted separately; rejected API calls are not counted.
- **JSON only:** POST requests need `Content-Type: application/json`, so other websites cannot send forged requests from the operator's browser.
- **Filters:** an unknown city returns an empty list, an unknown status returns 400.
- **Dashboard:** "Handle first" follows the city filter but not the status filter. Bars share one scale, capped at 150 s, so one extreme reading does not flatten the rest.
- **AI model:** `gemini-3.5-flash-lite`. It has a free tier and answered in about a second; `gemini-3.8-flash` and `gemini-3.6-flash` were overloaded or took longer than 8 seconds when tried.
- **AI slow or failing:** after 8 seconds, or on any error, with no retries, the operator gets the ranked list.

## Known limitations

- Added detections are kept in memory and are lost on restart. Run a single server process.
- If a CSV file is missing the app does not start. Only invalid rows are tolerated.
- A valid detection with a far-future timestamp moves "now" and turns the other intersections into `NO_DATA`. The rules define "now" this way, so it is accepted.
- An open dashboard refreshes after its own changes, not when someone else adds a detection.
- There is no login, so anyone who can reach the app can add data and use up the AI key's free quota.
- The automated tests use a stand-in for Gemini. Ten questions were also tried on the live service, including ones the data cannot answer, and all ten answers were correct.
- No automated tests cover the dashboard page. It was checked in Chrome.
- The free tier has request limits and is sometimes overloaded. The operator then gets the ranked list; asking again often works.
- The fallback recognises only city names, intersection names and IDs. It says it may not answer the question.

## Short answers

**How did you make sure the AI feature does not invent facts?**
Gemini receives only the app's current results, already calculated and ranked, and is told to answer only from them and to say when the answer is missing. The app discards cut-off or refused answers and any answer naming an intersection ID (anything shaped like the IDs in the data) that is in neither the data nor the question, and shows the ranked list instead. This lowers the risk but does not remove it: figures and reasoning in the answer are not checked automatically.

**Name one mistake your AI coding tool made, and how you caught it.**
After extending the requirements and plan, the tool gave them only in the chat and left `REQUIREMENTS.md` on the old version. I caught it when I opened the file and the changes were not there. The tool then updated the file.

**What would you change before running this for 1,000 intersections?**
Store detections in a database indexed by intersection and time, and drop old ones from memory, because every request now rescans all detections. Add paging and live updates to the dashboard, plus login and a check on future timestamps so one bad sensor cannot blank the whole board. Send the AI only the relevant intersections instead of the full list.
