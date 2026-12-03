"""Download FAU's public class schedule for one term into a CSV (interface I-6).

The schedule is public: FAU's Banner class search works without logging in.
Run this once per term from your own computer; the CSV it writes is committed
to the repository, so nobody needs to run it again to use ParkWindow.

    python scripts/fetch_schedule.py --list-terms
    python scripts/fetch_schedule.py --term 202701

Polite by design: about a dozen requests per term, 1.5 seconds apart, with a
User-Agent that says who is asking. Instructor names and emails are never
saved; only times, places, and enrollment counts are kept.

Uses only the Python standard library.
"""

from __future__ import annotations

import argparse
import csv
import http.cookiejar
import json
import random
import string
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://bannerxe.fau.edu/StudentRegistrationSsb/ssb"
PAGE_SIZE = 500
PAUSE_SECONDS = 1.5
USER_AGENT = "ParkWindow CEN 4010 course project (one-time public schedule download)"

DAY_LETTERS = (
    ("monday", "M"), ("tuesday", "T"), ("wednesday", "W"), ("thursday", "R"),
    ("friday", "F"), ("saturday", "S"), ("sunday", "U"),
)
COLUMNS = (
    "term", "crn", "subject", "course", "section", "campus", "schedule_type",
    "instructional_method", "days", "begin", "end", "building", "building_name",
    "room", "start_date", "end_date", "enrollment", "max_enrollment",
)


class Banner:
    def __init__(self) -> None:
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.session_id = "".join(random.choices(string.ascii_lowercase, k=5)) + str(
            int(time.time() * 1000)
        )

    def _request(self, path: str, params: dict | None = None, form: dict | None = None) -> bytes:
        url = f"{BASE}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        request = urllib.request.Request(url, data=data, headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json, text/javascript, */*",
            "X-Requested-With": "XMLHttpRequest",
        })
        with self.opener.open(request, timeout=60) as response:
            body = response.read()
        time.sleep(PAUSE_SECONDS)
        return body

    def terms(self) -> list[dict]:
        body = self._request("classSearch/getTerms", {"searchTerm": "", "offset": 1, "max": 30})
        return json.loads(body)

    def sections(self, term: str) -> list[dict]:
        # Same steps the search page takes: open it, choose the term, then search.
        self._request("term/termSelection", {"mode": "search"})
        self._request("term/search", {"mode": "search"}, form={
            "term": term, "studyPath": "", "studyPathText": "",
            "startDatepicker": "", "endDatepicker": "", "uniqueSessionId": self.session_id,
        })
        self._request("classSearch/classSearch")

        sections: list[dict] = []
        offset, total = 0, None
        while total is None or offset < total:
            page = json.loads(self._request("searchResults/searchResults", {
                "txt_term": term, "startDatepicker": "", "endDatepicker": "",
                "uniqueSessionId": self.session_id, "pageOffset": offset,
                "pageMaxSize": PAGE_SIZE, "sortColumn": "subjectDescription",
                "sortDirection": "asc",
            }))
            if not page.get("success", True) or page.get("data") is None:
                raise RuntimeError(f"Banner returned no data at offset {offset}: {str(page)[:300]}")
            total = page.get("totalCount", 0)
            sections.extend(page["data"])
            print(f"  {len(sections)} of {total} sections", flush=True)
            if not page["data"]:
                break
            offset += PAGE_SIZE
        return sections


def meeting_rows(section: dict, term: str) -> list[dict]:
    """One row per scheduled meeting; online or 'arranged' meetings have no time and are skipped."""
    rows = []
    for meeting in section.get("meetingsFaculty") or []:
        mt = meeting.get("meetingTime") or {}
        days = "".join(letter for key, letter in DAY_LETTERS if mt.get(key))
        if not (mt.get("beginTime") and mt.get("endTime") and days):
            continue
        rows.append({
            "term": term,
            "crn": section.get("courseReferenceNumber", ""),
            "subject": section.get("subject", ""),
            "course": section.get("courseNumber", ""),
            "section": section.get("sequenceNumber", ""),
            "campus": section.get("campusDescription", ""),
            "schedule_type": section.get("scheduleTypeDescription", ""),
            "instructional_method": section.get("instructionalMethodDescription") or "",
            "days": days,
            "begin": f"{mt['beginTime'][:2]}:{mt['beginTime'][2:]}",
            "end": f"{mt['endTime'][:2]}:{mt['endTime'][2:]}",
            "building": mt.get("building") or "",
            "building_name": mt.get("buildingDescription") or "",
            "room": mt.get("room") or "",
            "start_date": mt.get("startDate") or "",
            "end_date": mt.get("endDate") or "",
            "enrollment": section.get("enrollment", ""),
            "max_enrollment": section.get("maximumEnrollment", ""),
        })
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--list-terms", action="store_true", help="show term codes and exit")
    parser.add_argument("--term", help="term code from --list-terms, e.g. 202701")
    parser.add_argument("--out", help="output CSV (default: data/schedule/classes_<term>.csv)")
    args = parser.parse_args()

    banner = Banner()
    if args.list_terms or not args.term:
        for term in banner.terms():
            print(f"{term['code']}  {term['description']}")
        if not args.term:
            print("\nRun again with --term CODE to download that term.")
        return 0

    print(f"Downloading term {args.term} from FAU's public class search...")
    sections = banner.sections(args.term)
    rows = [row for section in sections for row in meeting_rows(section, args.term)]

    out = Path(args.out or f"data/schedule/classes_{args.term}.csv")
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    in_person = sum(1 for r in rows if r["building"])
    print(f"Saved {len(rows)} meeting times from {len(sections)} sections to {out}")
    print(f"{in_person} have a building; the rest have no room (online or arranged).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
