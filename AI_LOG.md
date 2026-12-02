# AI Assistance Log

This log records material AI assistance during development, as required by the CEN 4010 Final Project. Each entry states what the AI produced and what I did with it. AI output is treated as a candidate until I have reviewed and validated it.

| Date | Task | AI contribution | My review and decision | Validation |
| --- | --- | --- | --- | --- |
| 2026-11-17 | Repository skeleton | Claude (Anthropic) generated the folder structure, README, LICENSE, CONTRIBUTING, SECURITY, data models, configuration, health-check API, CI workflow, and placeholder tests from the Solution Design Report | Checked the module layout against components C1–C11 (Section 7.2) and the README against the Final Project's README requirements. Kept the MIT license and the FastAPI/SQLite stack. Fixed the placeholder GitHub username in the clone commands. | `pytest` passes locally and in CI |
| 2026-11-22 | Build step 1: occupancy sources and data quality | Claude (Anthropic) implemented the hand-log CSV reader with row rejection, the seeded synthetic generator and its garage profiles, stuck-counter detection, the Garage 3 to Garage 2 switch, and their tests | Switched the second facility from Garage 3 to Garage 2 after finding Garage 3 isn't listed in the FAU Parking app. FR-13 came from my own field observation that Garage 1 stayed at exactly 879 for 41 minutes on 11/18 while Garage 2 kept changing. Confirmed the Garage 2 profile in config.py is based on my 11/18 readings. | 48 tests pass; synthetic Garage 2 is within 8-22 spaces of the 2026-11-18 readings; `python -m parkwindow.pipeline.quality` flags the stuck Garage 1 counter |
| 2026-12-02 | Build steps 2-3: storage, ingestion, forecast | Claude (Anthropic) implemented the SQLite schema and helpers, the ingestion job, the forecast job with Draft model versions, the pipeline command, and their tests. Its first run exposed two defects it then fixed: stuck-counter flags also hid synthetic readings at the same times, and a genuinely full garage (0 available) was mistaken for a stuck counter. Garage 1 peak demand was raised to 1.02 so the synthetic garage is full except after class changes, matching the interview | Ran the pipeline locally and confirmed only my 4 stuck Garage 1 readings are excluded. Accepted raising Garage 1's peak demand to 1.02 because it reproduces what Adam described: full except right after class changes. Accepted that 0 available counts as full rather than stuck, with a known limitation: a counter frozen at exactly 0 would go undetected. | 67 tests pass; forecast shows Garage 1 openings only after the 9:50, 10:50, and 11:50 class changes on Wednesdays; only the real stuck readings are excluded |

## How to add an entry

- **Task:** the build step or problem.
- **AI contribution:** what the tool generated or suggested, in a sentence.
- **My review and decision:** what you kept, what you changed and why, and anything you rejected.
- **Validation:** the test, check, or observation that confirmed it works.
