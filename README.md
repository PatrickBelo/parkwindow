# ParkWindow

**Know when to leave, not just where it's full.** ParkWindow forecasts when blue-permit parking spaces are likely to open in FAU Boca Raton's Garages 1 and 2, then recommends a departure time *before* a commuter leaves home.

> **Working prototype.** Forecasts are driven by FAU's real Fall 2026 class schedule and calibrated against hand-logged garage counts. See [What was built](#what-was-built).

Built for CEN 4010 (Principles of Software Engineering) at Florida Atlantic University, Fall 2026.

- **Solution Design Report:** [docs/ParkWindow-Solution-Design-Report.pdf](docs/ParkWindow-Solution-Design-Report.pdf)

---

## The problem

Commuter students with blue permits routinely leave home 15–30 minutes early just to find a space, and many still arrive late to class or work. The garage entrance signs and the FAU Parking app show only *current* counts, which help only once a commuter is already on campus and circling. Interviews showed that commuters already predict turnover by hand: they watch for students leaving class and ask where they parked.

ParkWindow turns that signal into a forecast. It combines garage occupancy counts with class dismissal times to estimate, for each 10-minute arrival slot, the chance of finding a space within 10 minutes, then works backward to a recommended departure time.

ParkWindow is a **proof of concept**. FAU Parking and Transportation Services has not provided official occupancy data, so the prototype runs on synthetic data shaped by FAU's real Fall 2026 class schedule and calibrated with hand-logged garage counts. Using it with real commuters would require an operator to supply counter data through the occupancy adapter.

## Architecture

ParkWindow is a layered client-server application with a nightly Data Intelligence pipeline. Component IDs match the Solution Architecture section of the Solution Design Report.

| ID | Component | Layer | Module |
| --- | --- | --- | --- |
| C1 | Commuter web app | Presentation | `src/parkwindow/web/` |
| C2 | Reviewer commands | Presentation | `src/parkwindow/pipeline/run.py` (command line) |
| C3 | API layer | Application | `src/parkwindow/api/app.py` |
| C4 | Recommendation service | Application | `src/parkwindow/services/recommendation.py` |
| C5 | Permit rule engine | Application | `src/parkwindow/services/permits.py` |
| C6 | Explanation service | Application | `src/parkwindow/services/explanation.py` |
| C7 | Feedback service | Application | Not built |
| C8 | Ingestion job | Pipeline | `src/parkwindow/pipeline/ingestion.py` |
| C9 | Forecast job | Pipeline | `src/parkwindow/pipeline/forecast.py` |
| C10 | Accuracy monitor | Pipeline | `src/parkwindow/pipeline/accuracy.py` |
| C11 | Database (SQLite) | Data | `src/parkwindow/db.py` |

Supporting modules: `models.py` holds the data records, `config.py` holds every forecasting rule and garage setting with its source, and `pipeline/sources.py` defines the occupancy adapter (interface I-5) that lets real data replace synthetic data without changing anything downstream.

Three control points keep bad output away from commuters:

1. **Model gate.** Forecasts start as Draft; only a reviewer-approved (Validated) model version is served.
2. **Permit filter.** Only facilities the permit allows at the arrival time are ever recommended.
3. **Explanations from forecast values only.** Every explanation is a template filled in from the forecast, so it cannot state a time, number, or garage the forecast does not support.

More detail: [docs/architecture.md](docs/architecture.md) · [docs/traceability.md](docs/traceability.md)

## Prerequisites

- Python 3.11 or newer
- Git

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

Everything works with the defaults below. To change one, copy `.env.example` to `.env` and edit it; `.env` is ignored by Git.

| Variable | Default | Purpose |
| --- | --- | --- |
| `PARKWINDOW_DB_PATH` | `data/parkwindow.db` | SQLite database file |
| `OCCUPANCY_SOURCE` | `synthetic` | `synthetic` or `hand_logged` |
| `HAND_LOG_PATH` | `data/hand_logged/hand_log.csv` | Hand-logged counts, when used |
| `SYNTHETIC_SEED` | `42` | Seed for repeatable synthetic data |

## Run the demo

The demo replays the Fall 2026 semester twice: once from early September, when garages are fullest, and once from late November. Run these from the repository folder with the virtual environment active.

### 1. Load the data

```bash
python -m parkwindow.pipeline.run ingest --source synthetic
python -m parkwindow.pipeline.run ingest --source hand_logged
```

The first command generates the whole Fall 2026 term from FAU's real class schedule. The second loads my hand-logged readings and reports two stuck counters: Garage 1 frozen at 879 on 11/18, and Garage 2 frozen at 705 on 12/03. Both are excluded from every forecast.

### 2. Early semester: build, score, and approve a forecast

```bash
python -m parkwindow.pipeline.run forecast --as-of 2026-09-18
python -m parkwindow.pipeline.run score --model m001
python -m parkwindow.pipeline.run approve --model m001 --reviewer "Your Name"
```

`forecast` trains model `m001` on the four weeks before September 18 and saves it as a **draft**, which commuters never see. `score` tests it on the following week, which it never saw (about 91% for Garage 1). `approve` is refused below 80%.

### 3. Open the web app

```bash
uvicorn parkwindow.api.app:app
```

Open <http://127.0.0.1:8000> and add these classes (Garage 1 preferred, 25-minute drive, 8-minute walk):

| Class | Recommendation | Why |
| --- | --- | --- |
| Thursday 11:00 AM | Garage 2 by 10:40 AM, leave by 10:15 | Garage 1 fills by 9:30 on busy days; Garage 2 lets you leave 1 hour 40 minutes later |
| Wednesday 12:40 PM | Garage 1 by 12:20 PM, leave by 11:55 | Spaces open after the 12:20 class change (from FAU's class schedule) |
| Monday 11:00 AM | Garage 1 by 10:40 AM | Mondays have far fewer classes, so Garage 1 has room |
| Monday 6:30 AM | No recommendation, with the reason | Forecasts cover 7:00 AM to 3:00 PM arrivals |

Recommendations also warn that the forecast's data is weeks old, because the demo replays a past semester.

### 4. Late semester: approve a newer forecast

Stop the server, then:

```bash
python -m parkwindow.pipeline.run forecast --as-of 2026-11-27
python -m parkwindow.pipeline.run score --model m002
python -m parkwindow.pipeline.run approve --model m002 --reviewer "Your Name"
uvicorn parkwindow.api.app:app
```

Reload the page. Thursday 11:00 AM now says **Garage 1 by 10:40 AM**: attendance has dropped, matching my 12/03 readings, when Garage 1 never fell below 95 open spaces.

`python -m parkwindow.pipeline.run models` lists every model and its status. Delete `data/parkwindow.db` to start over.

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

126 tests, each named after the requirement and validation question it checks (for example, `test_fr07_never_recommends_disallowed_facility`). GitHub Actions runs them on every push. [docs/traceability.md](docs/traceability.md) maps every requirement to its code and tests.

## Data

Every number in ParkWindow traces to one of four sources. Only public, synthetic, or my own observed data is used (NFR-12).

| Source | What it provides | File |
| --- | --- | --- |
| FAU public class search, Fall 2026 | When and where 2,272 in-person classes meet, and their enrollment: class change times, busier and lighter weekdays | `data/schedule/classes_202608.csv` (from `scripts/fetch_schedule.py`) |
| FAU campus map | Which garage FAU tells students to use for each building (13 buildings for Garage 1, 6 for Garage 2) | `data/schedule/buildings.csv` |
| My hand log from the FAU Parking app | Real garage counts on 2026-11-18 and 2026-12-03, used to calibrate how full each garage gets late in the term | `data/hand_logged/hand_log.csv` |
| Interview with commuter Adam Hamadeh | How full Garage 1 gets in the first weeks of the term (not measured; stated as an assumption) | `src/parkwindow/config.py` |

The synthetic generator combines them: the schedule decides when garages fill and empty, the hand log and interview decide how full. It is within 14 cars on average of the 13 trustworthy Garage 1 readings and 6 cars of the 4 Garage 2 readings (`tests/test_sources.py`).

**Stuck counters are excluded.** The FAU Parking app's counters froze twice during logging: Garage 1 at 879 for 41 minutes on 11/18, and Garage 2 at 705 for nearly 3 hours on 12/03. ParkWindow detects runs like these and never uses them (FR-13).

**No personal data** is collected or stored: no names, student IDs, license plates, or locations. Commuters are identified only by an anonymous device token. The schedule download keeps no instructor names.

## What was built

| Requirement | Status |
| --- | --- |
| Ingest garage counts; reject bad rows; exclude stuck counters (FR-02, FR-13) | Built |
| Turn FAU's class schedule into demand by garage (FR-03) | Built |
| Forecast each 10-minute arrival slot; flag openings after class changes (FR-04, FR-05) | Built |
| Score on unseen days; approve only at 80%+; only approved forecasts reach commuters (NFR-02, NFR-07) | Built |
| Departure time, backup garage, permit rules, garage switch, usual-buffer fallback (FR-06, FR-07) | Built |
| Plain-language explanation built from forecast values only (FR-08) | Built, as templates |
| Stale-data and early-semester warnings (FR-09) | Built |
| Web app: add classes, see recommendations, delete all data (FR-01, FR-10, NFR-05) | Built |
| Arrival feedback after parking (FR-11) | Not built |
| AI-written explanations (LLM) | Not built, by decision: templates already say everything a commuter needs, with no risk of invented numbers |
| Reviewer web page | Replaced by the `score`, `approve`, and `restrict` commands |
| Public deployment | Replaced by local run instructions (see [Run the demo](#run-the-demo)) |

## Known limitations

- Forecasts are built on synthetic data. Its timing comes from the real class schedule, but its levels rest on two days of hand-logged counts and one interview, so real-world accuracy is unproven.
- Early-semester crowding comes from the interview, not from readings: no counts were logged in the first weeks of the term.
- Garage 2 is calibrated on only 4 readings from one morning; its 12/03 readings came from a stuck counter.
- Students in buildings FAU directs to surface lots are not counted toward either garage, even though some park in a garage anyway.
- The walk time a commuter enters is used for both garages, even though the walk differs by garage.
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
