# Requirements extracted from Task.md

## Checklist (1-20 use the same numbers as Task.md; 21-32 are the submission rule and implicit requirements)

**A. Data**
- [ ] 1. Load `intersections.csv` and `detections.csv` at startup
- [ ] 2. Reject invalid rows without crashing. Valid means: unique `event_id`, known intersection, valid timestamp, and non-negative numbers in `vehicle_count` and `avg_wait_seconds`
- [ ] 3. Show accepted count, rejected count, and the reason for each rejection

**B. Logic**
- [ ] 4. "Now" = latest valid detection timestamp (not the system clock); use only the 60 minutes up to and including it
- [ ] 5. Average wait per intersection, weighted by `vehicle_count`
- [ ] 6. Status: `CRITICAL` >= 60; `WARNING` >= 35 and < 60; `OK` < 35; `NO_DATA` = no valid detections in the window

**C. API**
- [ ] 7. `GET /api/intersections`: all intersections with status, average wait, total vehicles; filter by city and status
- [ ] 8. `POST /api/detections`: same validation rules; invalid gives 4xx with a clear message; valid updates results immediately

**D. Dashboard**
- [ ] 9. All intersections, most urgent first, one color per status
- [ ] 10. City and status filters
- [ ] 11. New-detection form; dashboard updates without an app restart

**E. AI**
- [ ] 12. Question box; answers based only on the app's current data
- [ ] 13. Says so when the data does not contain the answer
- [ ] 14. AI slow, failing or without a key: the rest of the app works and the user gets a useful fallback

**F. Quality**
- [ ] 15. At least 6 automated tests covering validation and status logic
- [ ] 16. README: run instructions, decisions, known limitations
- [ ] 17. No secrets in the code

**G. README answers (2-3 sentences each)**
- [ ] 18. How the AI feature is kept from inventing facts
- [ ] 19. One mistake the AI coding tool made, and how you caught it (must be real, so note it while building)
- [ ] 20. What to change before running 1,000 intersections

**Submission and constraints**
- [ ] 21. Git repository that runs by following the README (there are no commits yet)
- 60 minutes; any language or framework; AI tools allowed
- Scored on how many requirements work and how fast
- Unclear points: decide, and document in the README

**Implicit requirements**
- [ ] 22. Compare timestamps in UTC (E07 uses `+02:00`)
- [ ] 23. Handle zero total vehicles without dividing by zero (E12)
- [ ] 24. Reject blank, `NaN` and infinite numbers (E13 is blank)
- [ ] 25. List intersections even when they have no recent data (INT-4)
- [ ] 26. CSV loading and POST share one validation function
- [ ] 27. Malformed JSON or missing fields also return a clear 4xx
- [ ] 28. A POST can move "now", so recalculate every intersection
- [ ] 29. Set a timeout on the AI call, and don't let it block other requests
- [ ] 30. Show form errors to the user, and escape submitted text
- [ ] 31. Tests run without an API key
- [ ] 32. `.gitignore` for `.venv`, `.idea` and `.env`; pinned dependencies

## Expected results from the supplied data
Worked out by hand from the CSVs; use as test expectations.

14 detection rows: **9 accepted, 5 rejected**

| Rejected | Reason |
|---|---|
| E05 (second copy) | duplicate `event_id` |
| E08 | negative `vehicle_count` (-5) |
| E10 | unknown intersection INT-9 |
| E11 | invalid timestamp `not-a-date` |
| E13 | missing `avg_wait_seconds` |

Now = `2026-12-20T09:00:00Z`; window starts at `08:00:00Z`.

| Intersection | City | Avg wait | Vehicles | Status |
|---|---|---|---|---|
| INT-1 | Phoenix | 66.06 | 157 | CRITICAL |
| INT-3 | Austin | 36.69 | 65 | WARNING |
| INT-4 | Austin | none | 0 | NO_DATA |
| INT-5 | Tampa | 0 (see decision 1) | 0 | OK |
| INT-2 | Phoenix | 26.44 | 45 | OK |

Traps in the data:
- **E07** is `10:55+02:00`, which is 08:55 UTC. Ignoring the offset makes "now" wrong.
- **E12** has 0 vehicles, so the weighted average divides by zero.
- **E09** is valid but outside the window: it counts as accepted, yet INT-4 is `NO_DATA`.

## Unclear points and proposed decisions (for the README)
1. **Only zero-vehicle detections in the window:** average 0, status `OK`. It has data, so it is not `NO_DATA`.
2. **Where `NO_DATA` sorts:** CRITICAL, WARNING, NO_DATA, OK, since a silent sensor needs a check. Ties: longer wait first, then more vehicles.
3. **Duplicate `event_id`:** keep the first valid row, reject later ones. Rejected rows do not reserve an ID.
4. **Timestamp without a timezone:** treat as UTC.
5. **Posted timestamp far in the future:** it would move "now" and turn everything else into `NO_DATA`. Accept it, as the stated rules do, and list it as a known limitation.
6. **Posted detections after a restart:** kept in memory only; list as a limitation.
7. **Rounding:** set status from the unrounded average; round only for display.
8. **`NaN` or `Infinity`:** reject as not a valid number.
9. **Fractional `vehicle_count`:** accept; the task only says "non-negative numbers".
10. **Rejected POSTs:** not added to the rejected-row count, which covers the CSV only.
11. **Unknown filter value:** unknown city gives an empty list; unknown status gives a 4xx.
12. **How slow is "slow" for the AI:** 8-second timeout, no retries.

## Build plan
**Stack:** FastAPI, one plain HTML page, in-memory data, pytest. No database or frontend build.

| File | Purpose |
|---|---|
| `logic.py` | validation, time window, status, sorting |
| `app.py` | loads CSVs, API routes, serves the page |
| `ai.py` | Claude call and fallback |
| `static/index.html` | table, filters, form, rejections, question box |
| `test_app.py` | tests |
| `README.md`, `requirements.txt`, `.gitignore` | docs and setup |

1. **Logic and tests:** build `logic.py` and check it against the expected results above.
2. **Working end to end:** API and dashboard, including filters, form and rejections. Commit.
3. **Question box, fallback first:** without AI, return the ranked list for any city named in the question, labeled as a non-AI answer.
4. **Add Claude:** send only the current results, with instructions to say when the answer isn't there. Any error or timeout uses the fallback. Commit.
5. **Finish:** write the README, follow it in a clean environment, test the page. Final commit.

**Skipping:** login, database, maps, charts, live updates, Docker and deployment.
