"""Pipeline command line.

    python -m parkwindow.pipeline.run ingest  --source synthetic --start 2026-10-26 --end 2026-12-05
    python -m parkwindow.pipeline.run ingest  --source hand_logged
    python -m parkwindow.pipeline.run forecast --as-of 2026-11-27
    python -m parkwindow.pipeline.run models
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta

from parkwindow import db
from parkwindow.config import Settings
from parkwindow.pipeline.forecast import run_forecast
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.sources import HandLoggedCsvSource, SyntheticSource


def _date(text: str) -> date:
    return date.fromisoformat(text)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m parkwindow.pipeline.run")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="load occupancy readings into the database")
    ingest.add_argument("--source", choices=["synthetic", "hand_logged"])
    ingest.add_argument("--start", type=_date, help="first day (synthetic only)")
    ingest.add_argument("--end", type=_date, help="last day, inclusive (synthetic only)")

    forecast = commands.add_parser("forecast", help="build a Draft model from stored readings")
    forecast.add_argument("--as-of", type=_date, default=date.today(),
                          help="use readings up to this day (default: today)")

    commands.add_parser("models", help="list model versions and their status")

    args = parser.parse_args(argv)
    settings = Settings.from_env()
    conn = db.connect(settings.db_path)

    if args.command == "ingest":
        source_name = args.source or settings.occupancy_source
        if source_name == "synthetic":
            end = args.end or date.today()
            start = args.start or end - timedelta(weeks=6)
            source = SyntheticSource(settings.synthetic_seed)
            window = (datetime.combine(start, datetime.min.time()),
                      datetime.combine(end + timedelta(days=1), datetime.min.time()))
        else:
            source = HandLoggedCsvSource(settings.hand_log_path)
            window = (datetime.min, datetime.max)
        report = run_ingestion(conn, source, *window)
        print(f"Stored {report.stored} readings from {source.dataset_version}")
        print(f"Rejected rows: {report.rejected}")
        for run in report.stuck_runs:
            print(f"Stuck counter: {run.facility.value} at {run.available} available, "
                  f"{run.start:%Y-%m-%d %H:%M}-{run.end:%H:%M} ({run.readings} readings excluded)")

    elif args.command == "forecast":
        model = run_forecast(conn, args.as_of)
        print(f"Created {model.id} (draft) from {model.data_start} to {model.data_end}")
        print("Commuters will not see it until a reviewer approves it.")

    elif args.command == "models":
        models = db.list_models(conn)
        if not models:
            print("No model versions yet. Run ingest, then forecast.")
        for model in models:
            accuracy = f"{model.accuracy:.0%}" if model.accuracy is not None else "not scored"
            print(f"{model.id}  {model.status.value:<10}  {model.data_start} to {model.data_end}  "
                  f"accuracy: {accuracy}")


if __name__ == "__main__":
    main()
