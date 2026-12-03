"""Pipeline and reviewer command line.

Synthetic data follows the Fall 2026 class schedule, so it covers that term:

    python -m parkwindow.pipeline.run ingest --source synthetic   # the whole Fall 2026 term
    python -m parkwindow.pipeline.run ingest --source hand_logged
    python -m parkwindow.pipeline.run forecast --as-of 2026-09-18 # trains on the 4 weeks before
    python -m parkwindow.pipeline.run score   --model m001        # tests on the 7 days after
    python -m parkwindow.pipeline.run approve --model m001 --reviewer "Patrick Belo"
    python -m parkwindow.pipeline.run models
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta

from parkwindow import config, db
from parkwindow.config import Settings
from parkwindow.pipeline.accuracy import ApprovalRefused, approve_model, restrict_model, score_model
from parkwindow.pipeline.forecast import run_forecast
from parkwindow.pipeline.ingestion import run_ingestion
from parkwindow.pipeline.schedule import campus_schedule
from parkwindow.pipeline.sources import HandLoggedCsvSource, SyntheticSource

HELD_OUT_DAYS = 7


def _date(text: str) -> date:
    return date.fromisoformat(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m parkwindow.pipeline.run")
    commands = parser.add_subparsers(dest="command", required=True)

    ingest = commands.add_parser("ingest", help="load occupancy readings into the database")
    ingest.add_argument("--source", choices=["synthetic", "hand_logged"])
    ingest.add_argument("--start", type=_date, help="first day (synthetic; default: term start)")
    ingest.add_argument("--end", type=_date, help="last day, inclusive (synthetic; default: term end)")

    forecast = commands.add_parser("forecast", help="build a Draft model from stored readings")
    forecast.add_argument("--as-of", type=_date,
                          help=f"use readings up to this day (default: {HELD_OUT_DAYS} days before "
                               "today or the term's end, leaving a week for scoring)")

    score = commands.add_parser("score", help="test a model on the days after its data ends")
    score.add_argument("--model", required=True)

    approve = commands.add_parser("approve", help=f"approve a model scoring at least "
                                                  f"{config.APPROVAL_THRESHOLD:.0%}")
    approve.add_argument("--model", required=True)
    approve.add_argument("--reviewer", required=True)

    restrict = commands.add_parser("restrict", help="take a model out of service")
    restrict.add_argument("--model", required=True)
    restrict.add_argument("--reviewer", required=True)
    restrict.add_argument("--reason", required=True)

    commands.add_parser("models", help="list model versions and their status")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = Settings.from_env()
    conn = db.connect(settings.db_path)
    today = date.today()

    if args.command == "ingest":
        if (args.source or settings.occupancy_source) == "synthetic":
            term = campus_schedule()
            start = args.start or term.term_start
            end = args.end or term.term_end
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
        latest = min(today, campus_schedule().term_end)
        model = run_forecast(conn, args.as_of or latest - timedelta(days=HELD_OUT_DAYS))
        print(f"Created {model.id} (draft) from {model.data_start} to {model.data_end}")
        print(f"Next: python -m parkwindow.pipeline.run score --model {model.id}")

    elif args.command == "score":
        report = score_model(conn, args.model, HELD_OUT_DAYS)
        print(f"{args.model} tested on {report.held_out_start} to {report.held_out_end}")
        for facility, (hits, checked) in sorted(report.by_facility.items(), key=lambda kv: kv[0].value):
            print(f"  {facility.value}: {hits}/{checked} = {hits / checked:.1%}")
        print(f"  overall: {report.hits}/{report.checked} = {report.accuracy:.1%} "
              f"(approval needs {config.APPROVAL_THRESHOLD:.0%})")

    elif args.command == "approve":
        try:
            approve_model(conn, args.model, args.reviewer)
        except ApprovalRefused as refused:
            print(f"Refused: {refused}")
            return 1
        print(f"{args.model} approved by {args.reviewer}; commuters now see its forecasts.")

    elif args.command == "restrict":
        restrict_model(conn, args.model, args.reviewer, args.reason)
        print(f"{args.model} restricted; the previous validated model is served instead.")

    elif args.command == "models":
        models = db.list_models(conn)
        if not models:
            print("No model versions yet. Run ingest, then forecast.")
        for model in models:
            accuracy = f"{model.accuracy:.1%}" if model.accuracy is not None else "not scored"
            reviewer = f"  by {model.reviewer}" if model.reviewer else ""
            print(f"{model.id}  {model.status.value:<10}  {model.data_start} to {model.data_end}  "
                  f"accuracy: {accuracy}{reviewer}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
