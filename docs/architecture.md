# Architecture

ParkWindow is a layered client-server application with a nightly Data Intelligence pipeline. This page maps the design in the Solution Design Report (Solution Architecture and Solution design) onto the code.

## Layers and components

| ID | Component | Module | Responsibility |
| --- | --- | --- | --- |
| C1 | Commuter web app | `web/static/` | Schedule entry, recommendation view, data deletion |
| C2 | Reviewer workbench | `pipeline/run.py` (command line) | Accuracy report; approve or restrict model versions |
| C3 | API layer | `api/app.py` | Validates requests, checks the anonymous device token, routes |
| C4 | Recommendation service | `services/recommendation.py` | Arrival slot, depart-by time, backup facility, warnings |
| C5 | Permit rule engine | `services/permits.py` | Filters facilities by permit color and time of day |
| C6 | Explanation service | `services/explanation.py` | Template explanation built only from forecast values |
| C7 | Feedback service | Not built | Arrival feedback (FR-11) was cut from the prototype |
| C8 | Ingestion job | `pipeline/ingestion.py`, `pipeline/sources.py`, `pipeline/quality.py`, `pipeline/schedule.py` | Loads occupancy through the adapter; turns the class schedule into demand by garage; rejects bad rows; flags stuck counters |
| C9 | Forecast job | `pipeline/forecast.py` | Slot probabilities, confidence, turnover flags; saves a Draft model |
| C10 | Accuracy monitor | `pipeline/accuracy.py` | Held-out accuracy; approval gate at 80%; restrict |
| C11 | Database | `db.py` | SQLite storage and audit log |

All modules live under `src/parkwindow/`.

## Interfaces

| ID | Interface | Type | Where |
| --- | --- | --- | --- |
| I-1 | `POST /v1/schedule-entries` | Sync | `api/app.py` |
| I-2 | `GET /v1/recommendations/{entry}` | Sync | `api/app.py` |
| I-3 | `POST /v1/feedback` | Not built | |
| I-4 | `DELETE /v1/me` | Sync | `api/app.py` |
| I-5 | `OccupancySource.fetch(start, end)` | Async, nightly | `pipeline/sources.py` |
| I-6 | `scripts/fetch_schedule.py --term`, then `CampusSchedule` | Once per term | `scripts/`, `pipeline/schedule.py` |
| I-7 | `explain(data)` | Sync, in process | `services/explanation.py` |
| I-8 | `run score`, `run approve`, `run restrict` | Command line | `pipeline/run.py` |

## Rules of the road

- The API layer never touches the database directly; it calls services, and services call `db.py`.
- The recommendation service reads only **Validated** model versions.
- The permit filter runs before any recommendation is built.
- Explanations use only forecast values, never schedule entries or tokens.
- Swapping data sources means writing a new `OccupancySource`; nothing downstream changes.

## Forecasting rules

The numeric rules from the report's Solution design section live in `config.py` so they can be tuned in one place: slot length, forecast window, the 5-space margin, 4 weeks of history, the 80% target likelihood and approval threshold, and the stale-data limit.
