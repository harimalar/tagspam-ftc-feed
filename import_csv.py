#!/usr/bin/env python3
"""Bootstrap from official FTC daily CSV files downloaded through its website."""
import argparse
import csv
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
from update_feed import WINDOW, atomic_json, build_feed, normalize_number


def import_files(paths, cache, output, today):
    start = today - timedelta(days=WINDOW - 1)
    days = {}
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not {"Company_Phone_Number", "Created_Date"}.issubset(reader.fieldnames or []):
                raise ValueError("Not an FTC complaint CSV; nothing published.")
            for row in reader:
                reported = datetime.strptime(row["Created_Date"], "%Y-%m-%d %H:%M:%S").date()
                if reported > today:
                    raise ValueError("FTC CSV contains a future report; nothing published.")
                if reported < start:
                    continue
                item = days.setdefault(reported, {"date": reported.isoformat(), "records":0,
                    "rejected":0, "numbers":set(), "fetchedAt":stamp})
                item["records"] += 1
                number = normalize_number(row["Company_Phone_Number"])
                if number is None:
                    item["rejected"] += 1
                else:
                    item["numbers"].add(number)
    complete = []
    for ago in range(WINDOW):
        day = today - timedelta(days=ago)
        if day in days:
            item = days[day]
            item["numbers"] = sorted(item["numbers"])
        else:
            path = cache / (day.isoformat() + ".json")
            if not path.exists():
                raise ValueError(f"No CSV or verified API cache for {day}; nothing published.")
            item = json.loads(path.read_text())
            if item.get("date") != day.isoformat():
                raise ValueError("Cache date mismatch; nothing published.")
        complete.append(item)
    feed = build_feed(complete, today)
    # Validate the whole collection before making any publication changes.
    for item in complete:
        atomic_json(cache / (item["date"] + ".json"), item)
    atomic_json(output, feed)
    print(f'Published {len(feed["numbers"])} unique labels from official CSV/API sources; '
          f'{feed["coverageStart"]} through {feed["throughDate"]}.')


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    parser.add_argument("--output", type=Path, default=Path("public/ftc-feed.json"))
    parser.add_argument("--today", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    args = parser.parse_args()
    import_files(args.files, args.cache, args.output, args.today)
