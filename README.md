# ParkWindow

**Know when to leave, not just where it's full.** ParkWindow forecasts when blue-permit parking spaces are likely to open in FAU Boca Raton's Garages 1 and 2, then recommends a departure time *before* a commuter leaves home.

> **Status: working prototype.** Ingest readings, flag bad data, forecast, score, approve, and get a departure time in the web app. LLM explanations and arrival feedback are in progress. See [Build progress](#build-progress).

Built for CEN 4010 (Principles of Software Engineering) at Florida Atlantic University, Fall 2026.

---

## The problem

Commuter students with blue permits routinely leave home 15–30 minutes early just to find a space, and many still arrive late to class or work. The garage entrance signs and the FAU Parking app show only *current* counts, which help only once a commuter is already on campus and circling. Interviews showed that commuters already predict turnover by hand: they watch for students leaving class and ask where they parked.

ParkWindow turns that signal into a forecast. It combines garage occupancy counts with class dismissal times to estimate, for each 10-minute arrival slot, the chance of finding a space within 10 minutes, then works backward to a recommended departure time.

ParkWindow is a **proof of concept**. FAU Parking and Transportation Services has not provided official occupancy data, so the prototype runs on synthetic data calibrated with hand-logged counts. Using it with real commuters would require an operator to supply counter data through the occupancy adapter.

## Architecture

ParkWindow is a layered client-server application with a nightly Data Intelligence pipeline. Component IDs match Section 7.2 of the Solution Design Report.

| ID | Component | Layer | Module |
| --- | --- | --- | --- |
| C1 | Commuter web app | Presentation | `src/parkwindow/web/` |
| C2 | Reviewer workbench | Presentation | `src/parkwindow/web/` |
| C3 | API layer | Application | `src/parkwindow/api/app.py` |
| C4 | Recommendation service | Application | `src/parkwindow/services/recommendation.py` |
| C5 | Permit rule engine | Application | `src/parkwindow/services/permits.py` |
| C6 | Explanation service | Application | `src/parkwindow/services/explanation.py` |
| C7 | Feedback service | Application | `src/parkwindow/services/feedback.py` |
| C8 | Ingestion job | Pipeline | `src/parkwindow/pipeline/ingestion.py` |
| C9 | Forecast job | Pipeline | `src/parkwindow/pipeline/forecast.py` |
| C10 | Accuracy monitor | Pipeline | `src/parkwindow/pipeline/accuracy.py` |
| C11 | Database (SQLite) | Data | `src/parkwindow/db.py` |

Supporting modules: `models.py` holds the records from Section 7.3, `config.py` holds the forecasting rules from Section 7.5, and `pipeline/sources.py` defines the occupancy adapter (interface I-5) that lets real data replace synthetic data without changing anything downstream.

Three control points keep bad output away from commuters:

1. **Model gate.** Forecasts start as Draft; only a reviewer-approved (Validated) model version is served.
2. **Permit filter.** Only facilities the permit allows at the arrival time are ever recommended.
3. **Claim check.** Every time, number, and facility in an AI-written explanation must appear in the forecast data, or a template sentence is used instead.

More detail: [docs/architecture.md](docs/architecture.md) · [docs/traceability.md](docs/traceability.md)

## Prerequisites

- Python 3.11 or newer
- Git
- An LLM API key is **not** needed until the explanation service (build step 6); without one, ParkWindow uses template explanations.

## Setup

Clone the repository and create a virtual environment.

**Windows (PowerShell)**

```powershell
git clone https://github.com/PatrickBelo/parkwindow.git
cd parkwindow
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
copy .env.example .env
```

**macOS / Linux**

```bash
git clone https://github.com/PatrickBelo/parkwindow.git
cd parkwindow
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

## Configuration

Settings are read from environment variables or a local `.env` file. `.env` is ignored by Git; never commit it.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PARKWINDOW_DB_PATH` | `data/parkwindow.db` | SQLite database file |
| `OCCUPANCY_SOURCE` | `synthetic` | `synthetic` or `hand_logged` |
| `HAND_LOG_PATH` | `data/hand_logged/hand_log.csv` | Hand-logged counts, when used |
| `SYNTHETIC_SEED` | `42` | Seed for repeatable synthetic data |
| `LLM_API_KEY` | *(empty)* | Explanation service; blank means template text only |
| `LLM_MODEL` | *(empty)* | Model name for the explanation service |
| `REVIEWER_PASSWORD` | *(empty)* | Reviewer workbench login |

## Run the demo

Five commands build an approved forecast, then the web app shows departure times. Run them from the repository folder with the virtual environment active. Dates default to today, so this works on any day.

### 1. Build and approve a forecast

```bash
python -m parkwindow.pipeline.run ingest --source synthetic
python -m parkwindow.pipeline.run ingest --source hand_logged
python -m parkwindow.pipeline.run forecast
python -m parkwindow.pipeline.run score --model m001
python -m parkwindow.pipeline.run approve --model m001 --reviewer "Your Name"
```

What each step shows:

| Step | What happens | What to look for |
| --- | --- | --- |
| `ingest synthetic` | 6 weeks of synthetic readings for Garages 1 and 2 | `Stored ... readings` |
| `ingest hand_logged` | Real readings I logged from the FAU Parking app | `Stuck counter: garage_1 at 879 available ... (4 readings excluded)` |
| `forecast` | Builds model `m001` from all but the last 7 days, saved as a **draft** | Drafts are never shown to commuters |
| `score` | Tests `m001` on the 7 days it never saw | Roughly 92–97% for Garage 1 depending on the day you run it; 100% for Garage 2, which always has room |
| `approve` | Reviewer approval; refused below 80% | `m001 approved` |

`python -m parkwindow.pipeline.run models` lists every model and its status. Delete `data/parkwindow.db` to start over; the next model will be `m001` again.

### 2. Open the web app

```bash
uvicorn parkwindow.api.app:app
```

Open <http://127.0.0.1:8000> and add a class. Good examples:

| Class | Expected recommendation | Why |
| --- | --- | --- |
| Wednesday 11:00 AM, Garage 1 | Leave by 9:25 AM, park by 9:50 AM | Garage 1 is full from about 10:00; spaces open right after the 9:50 class change |
| Thursday 1:00 PM, Garage 1 | Leave by 11:55 AM, park by 12:20 PM | Tuesday/Thursday classes let out at 12:20 |
| Monday 6:30 AM | No recommendation, with the reason | Forecasts cover 7:00 AM to 3:00 PM arrivals; it says so instead of guessing |

Times assume the default 25-minute drive and 8-minute walk. Synthetic history moves with today's date, so a time can occasionally shift by one 10-minute slot. **Delete all my data** at the bottom removes everything stored for your browser.

Try the approval gate: skip `approve`, and the app says no approved forecast exists yet.

### Other commands

```bash
python -m parkwindow.pipeline.quality          # check the hand log for bad rows and stuck counters
python -m parkwindow.pipeline.run --help       # all pipeline and reviewer commands
```

API documentation is at <http://127.0.0.1:8000/docs> while the server runs.

## Test

```bash
pytest
```

Tests are named after the validation questions in the Solution Design Report. Tests for features not built yet are marked **skipped** with the build step that will enable them, so the test run doubles as a progress report.

## Data

ParkWindow uses only synthetic, public, or explicitly authorized data (NFR-12).

- **Synthetic occupancy data** is generated from a fixed seed and labeled `source=synthetic`. Its curve for each garage is set in `config.FACILITY_PROFILES`, calibrated against hand-logged readings; each assumption is cited there.
- **Hand-logged counts** are my own observations of Garage 1 and 2 availability, read manually from the public FAU Parking app and labeled `source=hand_logged`. See [data/README.md](data/README.md) for the logging template.
- **Stuck counters are flagged.** On 2026-11-18 the app showed Garage 1 frozen at 879 available for 41 minutes of the weekday peak. Runs like that are detected and flagged before forecasting (FR-13).
- **No personal data** is collected or stored: no names, student IDs, license plates, or locations. Commuters are identified only by an anonymous device token.

## Build progress

Build order follows Section 8.1 of the Solution Design Report.

- [x] Repository skeleton, data models, configuration, health-check API, CI
- [x] 1. Hand-logged counts, synthetic data generator, occupancy adapter, stuck-counter check (FR-13)
- [x] 2. Database schema and ingestion job (FR-02; FR-03 deferred, see limitations)
- [x] 3. Forecast job with Draft model versions (FR-04, FR-05, FR-13)
- [x] 4. Permit rule engine, recommendation service, API (FR-06, FR-07, NFR-01)
- [x] 5. Commuter web app (FR-01, FR-10, NFR-03)
- [x] Scoring and approval gate, moved up from step 7 (NFR-02, NFR-07)
- [ ] 6. Explanation service with claim check (FR-08, NFR-08)
- [ ] 7. Arrival feedback (FR-11)
- [ ] 8. Atypical-period warnings (FR-09); data deletion and audit log already done (NFR-05, NFR-04)

## Known limitations

- Occupancy data is synthetic, calibrated only by a few days of hand-logged counts, so real-world forecast accuracy is unproven.
- The FAU Parking app's Garage 1 counter appeared stuck during testing, so Garage 1's synthetic curve rests on interview evidence rather than readings.
- Class change times are placeholders in `config.DISMISSAL_TIMES`. Loading the Registrar's schedule and counting seats per class change (FR-03) is deferred until guest access is confirmed (Q-3).
- Only Garages 1 and 2 are covered; surface lots without counters are out of scope.
- Garage 2's count may include its resident (green) floors, which would overstate space for blue permits. Its 100% accuracy reflects a garage that rarely fills, so Garage 1's score is the meaningful one.
- The reviewer workbench is a command-line step (`score`, `approve`, `restrict`) rather than a web page.
- A counter frozen at exactly 0 available looks the same as a full garage, so it is not flagged as stuck.
- Forecasts are advisory. ParkWindow never reserves spaces or overrides Parking Services signage or permit rules.

## AI assistance

AI tools were used to help plan, scaffold, and test this project. All AI-generated work is reviewed before it is committed, and material assistance is recorded in [AI_LOG.md](AI_LOG.md).

## Contributing and security

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 Patrick Belo
