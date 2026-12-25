# Junior AI Builder: Practical Assessment

> Practice exercise. Not an official NoTraffic test.

Time: 60 minutes. Any language or framework. AI tools are allowed.
We evaluate how many requirements work, and how fast you got there.
If something is unclear, make a decision and document it in the README.

## Background

Cities need to see which intersections are congested right now.
Build a small web app that loads sensor data, calculates the status
of each intersection, and helps an operator decide what to handle first.

You get two files: `intersections.csv` and `detections.csv`.
The data comes from real-world sensors and may contain problems.

## Part A: Data

1. Load both files when the app starts.
2. Reject invalid rows without crashing. A valid detection has a unique
   `event_id`, a known intersection, a valid timestamp, and non-negative
   numbers in all numeric fields.
3. Show the number of accepted and rejected rows, and the reason
   for each rejection.

## Part B: Logic

4. "Now" is the latest timestamp among the valid detections.
   Use only detections from the 60 minutes up to and including "now".
5. For each intersection, calculate the average wait time,
   weighted by `vehicle_count`.
6. Set a status:
   - `CRITICAL`: average wait of 60 seconds or more
   - `WARNING`: 35 seconds or more, and below 60
   - `OK`: below 35
   - `NO_DATA`: no valid detections in the time window

## Part C: API

7. `GET /api/intersections` returns all intersections with their status,
   average wait and total vehicles. Support filtering by city and status.
8. `POST /api/detections` adds a detection using the same validation rules.
   Invalid input returns a 4xx response with a clear message.
   A valid detection updates the results immediately.

## Part D: Dashboard

9. Show all intersections, most urgent first, with a color per status.
10. Add filters for city and status.
11. Add a form for submitting a new detection. The dashboard updates
    without restarting the app.

## Part E: AI feature

12. Add a question box where an operator can ask, for example,
    "Which intersection in Phoenix should I handle first, and why?"
    Answers must be based only on the app's current data.
13. If the data does not contain the answer, the app must say so.
14. If the AI service is slow, fails or has no API key,
    the rest of the app keeps working and the user gets a useful fallback.

## Part F: Quality

15. At least 6 automated tests, covering validation and status logic.
16. A README with run instructions, your decisions and known limitations.
17. No secrets in the code.

## Part G: Short answers (in the README, 2-3 sentences each)

18. How did you make sure the AI feature does not invent facts?
19. Name one mistake your AI coding tool made, and how you caught it.
20. What would you change before running this for 1,000 intersections?

## Submission

A Git repository that runs by following the README.