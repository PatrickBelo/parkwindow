# Requirements Traceability

Each requirement from the Solution Design Report, where it is implemented, and the test that validates it. Update the **Status** column as build steps are completed; this table feeds the implementation summary in the final report.

Status values: Planned · In progress · Implemented · Validated · Deferred

| Requirement | Priority | Component | Module | Test | Status |
| --- | --- | --- | --- | --- | --- |
| FR-01 Schedule entry | Should | C1, C3 | `api/app.py`, `web/static/` | `test_fr01_*` | Implemented |
| FR-02 Ingest occupancy | Must | C8, C11 | `pipeline/sources.py`, `pipeline/ingestion.py`, `db.py` | `test_fr02_*` | Implemented |
| FR-03 Dismissal slots | Should | C8 | `pipeline/schedule.py`, `data/schedule/` | `test_fr03_*` | Implemented |
| FR-04 Slot forecasts | Must | C9 | `pipeline/forecast.py` | `test_fr04_*` | Implemented |
| FR-05 Turnover flags | Must | C9 | `pipeline/forecast.py` | `test_fr05_*` | Implemented |
| FR-06 Departure recommendation | Must | C4 | `services/recommendation.py` | `test_fr06_*` | Implemented (switches garage when another lets you leave 30+ minutes later) |
| FR-07 Permit filter | Must | C5 | `services/permits.py` | `test_fr07_*` | Implemented |
| FR-08 Explanation claim check | Must | C6 | `services/explanation.py` | `test_fr08_*` | Planned |
| FR-09 Stale and atypical warnings | Must | C4, C9 | `services/recommendation.py` | `test_fr09_*` | In progress (stale done) |
| FR-10 Recommendation view | Must | C1 | `web/static/` | `test_fr10_*` | Implemented |
| FR-11 Feedback | Must | C1, C7 | `services/feedback.py` | `test_fr11_*` | Planned |
| FR-12 Accuracy report and approval | Should | C2, C10 | `pipeline/accuracy.py`, `pipeline/run.py` | `test_fr12_*` | Implemented |
| FR-13 Stuck-counter detection | Must | C8, C9 | `pipeline/quality.py`, `pipeline/forecast.py` | `test_fr13_*` | Implemented |
| NFR-01 Response time | Must | C3, C4 | `api/app.py` | `test_nfr01_*` | Implemented |
| NFR-02 Forecast accuracy | Must | C9, C10 | `pipeline/accuracy.py` | `test_nfr02_*` | Implemented |
| NFR-04 Source traceability | Must | C4, C9, C11 | `models.py`, `pipeline/sources.py`, `db.py` | `test_nfr04_*` | Implemented |
| NFR-05 Privacy | Must | C3, C11 | `api/app.py`, `db.py` | `test_nfr05_*` | Implemented |
| NFR-06 Security | Must | Deployment | `.gitignore`, `.env.example` | Repository check | In progress |
| NFR-07 Review status | Should | C2, C10 | `pipeline/accuracy.py` | `test_nfr07_*` | Implemented |
| NFR-08 AI operating conditions | Should | C6 | `services/explanation.py` | `test_nfr08_*` | Planned |
| NFR-09 Human authority | Must | C4, C5 | `services/recommendation.py`, `web/static/` | Advisory label in every response | Implemented |
| NFR-12 Data origin labels | Must | C8 | `models.py`, `pipeline/sources.py` | `test_nfr12_*` | Implemented |

NFR-03 (readability) and NFR-10 (driver safety) are checked by UI review rather than automated tests.

FR-13 was added during build step 1 from field evidence: on 2026-11-18 the FAU Parking app showed Garage 1 frozen at 879 available for 41 minutes of the weekday peak.

NFR-02 is measured as: on held-out days, the forecast's more likely outcome (space if probability is at least 0.5) matches whether at least 5 spaces were actually free within 10 minutes of the slot.

FR-03 was deferred until FAU's class search was confirmed public (Q-3, resolved 2026-12-03). The schedule is downloaded once with `scripts/fetch_schedule.py`; buildings are matched to garages using the parking guidance on FAU's campus map.
