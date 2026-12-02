#!/usr/bin/env python3
"""Build a label-only rolling 30-day FTC feed, without complainant details."""
import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
from email.utils import parsedate_to_datetime

class RefreshDeferred(RuntimeError):
    def __init__(self, seconds, message="Refresh work budget reached; progress saved."):
        self.seconds = max(60, int(seconds))
        super().__init__(message)


class RateLimited(RefreshDeferred):
    def __init__(self, seconds):
        super().__init__(seconds, "FTC request quota paused the download; progress saved and feed unchanged.")

import urllib.error
import urllib.parse
import urllib.request

SOURCE = "https://www.ftc.gov/policy-notices/open-government/data-sets/do-not-call-data"
API = "https://api.ftc.gov/v0/dnc-complaints"
EPOCH = date(1970, 1, 1)
WINDOW = 30
MAX_NUMBERS = 500_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward the developer credential to a redirect destination.
        return None


API_OPENER = urllib.request.build_opener(NoRedirect)
NEXT_REQUEST_AT = 0.0
REQUEST_DEADLINE = None
QUOTA_RETRY_AT = 0.0


def retry_seconds(value, default=3600):
    try:
        return max(60, int(value))
    except (TypeError, ValueError):
        try:
            return max(60, int(parsedate_to_datetime(value).timestamp() - time.time()) + 1)
        except (TypeError, ValueError, OverflowError):
            return default


def normalize_number(raw):
    if not isinstance(raw, str) or not re.fullmatch(r"\+?[\d ()-]+", raw, flags=re.ASCII):
        return None
    digits = re.sub(r"[^0-9]", "", raw)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if not re.fullmatch(r"[2-9][0-9]{2}[2-9][0-9]{6}", digits, flags=re.ASCII):
        return None
    if digits[1:3] == "11" or digits[4:6] == "11" or digits[3:8] == "55501":
        return None
    return int("1" + digits)


def get_page(key, day, offset, bounds=None, sort_order="ASC"):
    global NEXT_REQUEST_AT, QUOTA_RETRY_AT
    params = {"created_date": '"' + day.isoformat() + '"',
        "items_per_page": 50, "offset": offset, "sort_order": sort_order}
    if bounds is not None:
        params.pop("created_date")
        params["created_date_from"] = '"' + bounds[0] + '"'
        params["created_date_to"] = '"' + bounds[1] + '"'
    query = urllib.parse.urlencode(params)
    request = urllib.request.Request(API + "?" + query, headers={"X-Api-Key": key, "Accept": "application/json"})
    for attempt in range(5):
        try:
            if QUOTA_RETRY_AT > time.time():
                raise RateLimited(QUOTA_RETRY_AT - time.time() + 1)
            delay = max(0, NEXT_REQUEST_AT - time.monotonic())
            if REQUEST_DEADLINE is not None and time.monotonic() + delay >= REQUEST_DEADLINE:
                raise RefreshDeferred(60)
            if delay > 0:
                time.sleep(delay)
            NEXT_REQUEST_AT = time.monotonic() + 1.0
            with API_OPENER.open(request, timeout=45) as response:
                if int(response.headers.get("X-RateLimit-Remaining", "100")) < 20:
                    # Keep this valid page; pause before the next request.
                    QUOTA_RETRY_AT = time.time() + retry_seconds(response.headers.get("Retry-After"))
                payload = json.load(response)
            rows = payload.get("data")
            if not isinstance(rows, list) or len(rows) > 50:
                raise RuntimeError("FTC returned an invalid page; preserving last good feed.")
            return rows
        except urllib.error.HTTPError as error:
            if error.code == 429:
                raise RateLimited(retry_seconds(error.headers.get("Retry-After"))) from None
            if error.code not in (500, 502, 503, 504) or attempt == 4:
                raise RuntimeError(f"FTC API returned HTTP {error.code}; preserving last good feed.") from None
            wait = retry_seconds(error.headers.get("Retry-After"), 2 ** attempt) if error.headers.get("Retry-After") else 2 ** attempt
            if wait > 30:
                raise RefreshDeferred(wait, "FTC requested a retry later; progress saved.") from None
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError):
            if attempt == 4:
                raise RuntimeError("FTC API unavailable; preserving last good feed.") from None
            time.sleep(2 ** attempt)


def fetch_day_by_time(key, day, partial=None):
    """Partition closed timestamp windows; don't depend on unreliable record-total metadata.

    A full 50-row response might be truncated, so split it. Adjacent windows have
    nonoverlapping second boundaries. Refuse publication if even one second is full.
    """
    numbers, count, rejected = set(), 0, 0
    pending = [[0, 86399]]
    if partial and partial.exists():
        saved = json.loads(partial.read_text())
        if saved.get("strategy") == "time" and day < datetime.now(timezone.utc).date() - timedelta(days=3):
            numbers, count, rejected, pending = set(saved["numbers"]), saved["records"], saved["rejected"], saved["pending"]
    def timestamp(second):
        return (datetime.combine(day, datetime.min.time()) + timedelta(seconds=second)).strftime("%Y-%m-%d %H:%M:%S")
    requests = 0
    while pending:
        low, high = pending[-1]
        bounds = (timestamp(low), timestamp(high))
        rows = get_page(key, day, 0, bounds)
        requests += 1
        if requests > 4000:
            raise RuntimeError(f"FTC response volume exceeded the safe limit for {day}; feed unchanged.")
        for row in rows:
            created = str(row.get("attributes", {}).get("created-date", "")).replace("T", " ")[:19]
            if not bounds[0] <= created <= bounds[1]:
                raise RuntimeError(f"FTC timestamp filter failed for {day}; feed unchanged.")
        pending.pop()
        if len(rows) == 50:
            if low == high:
                raise RuntimeError(f"FTC returned a full second of reports for {day}; cannot verify completeness.")
            mid = (low + high) // 2
            pending.extend([[mid + 1, high], [low, mid]])
        else:
            count += len(rows)
            for row in rows:
                number = normalize_number(row.get("attributes", {}).get("company-phone-number"))
                if number is not None: numbers.add(number)
                else: rejected += 1
        if partial:
            atomic_json(partial, {"strategy":"time", "numbers":sorted(numbers), "records":count,
                "rejected":rejected, "pending":pending})
        if requests % 50 == 0:
            print(f"{day}: {count} reports checked; {len(pending)} time windows remaining", flush=True)
    if partial: partial.unlink(missing_ok=True)
    return {"date":day.isoformat(), "numbers":sorted(numbers), "records":count, "rejected":rejected}


def page_records(rows, bounds, descending=False):
    """Validate source ordering/identity without retaining complainant fields."""
    result = []
    for row in rows:
        identifier = row.get("id")
        created = str(row.get("attributes", {}).get("created-date", "")).replace("T", " ")[:19]
        if not isinstance(identifier, str) or not identifier or not bounds[0] <= created <= bounds[1]:
            raise RuntimeError("FTC page identity or timestamp is invalid; feed unchanged.")
        result.append((created, hashlib.sha256(identifier.encode()).hexdigest(),
                       normalize_number(row.get("attributes", {}).get("company-phone-number"))))
    dates = [r[0] for r in result]
    if dates != sorted(dates, reverse=descending):
        raise RuntimeError("FTC page ordering changed; feed unchanged.")
    if len({r[1] for r in result}) != len(result):
        raise RuntimeError("FTC returned duplicate report IDs; feed unchanged.")
    return result


def fetch_day(key, day, partial=None):
    """Read documented 50-record offset pages, ignoring malformed total metadata.

    Verify IDs and timestamps on every page, then check the opposite end of the
    date range to catch truncated pagination. Retain old time-window checkpoints.
    """
    saved = json.loads(partial.read_text()) if partial and partial.exists() else {}
    if saved.get("strategy") == "time":
        return fetch_day_by_time(key, day, partial)
    bounds = (day.isoformat() + " 00:00:00", day.isoformat() + " 23:59:59")
    numbers, seen, count, rejected, last, head = set(), set(), 0, 0, bounds[0], []
    resume = (saved.get("strategy") == "offset-v1" and saved.get("date") == day.isoformat()
              and day < datetime.now(timezone.utc).date() - timedelta(days=3))
    if resume:
        head_check = page_records(get_page(key, day, 0, bounds), bounds)
        if [r[1] for r in head_check] == saved["head"]:
            numbers, seen = set(saved["numbers"]), set(saved["seen"])
            count, rejected, last, head = saved["records"], saved["rejected"], saved["last"], saved["head"]
    while True:
        rows = page_records(get_page(key, day, count, bounds), bounds)
        if (rows and rows[0][0] < last) or any(r[1] in seen for r in rows):
            raise RuntimeError("FTC pagination repeated or reordered reports; feed unchanged.")
        if count == 0:
            head = [r[1] for r in rows]
        for created, identifier, number in rows:
            seen.add(identifier)
            if number is None:
                rejected += 1
            else:
                numbers.add(number)
            last = created
        count += len(rows)
        if count > 200_000:
            raise RuntimeError(f"FTC daily volume exceeded the safe limit for {day}; feed unchanged.")
        if partial:
            atomic_json(partial, {"strategy":"offset-v1", "date":day.isoformat(),
                "numbers":sorted(numbers), "seen":sorted(seen), "records":count,
                "rejected":rejected, "last":last, "head":head})
        if len(rows) < 50:
            tail = page_records(get_page(key, day, 0, bounds, sort_order="DESC"), bounds, descending=True)
            if (bool(tail) != bool(count) or (tail and tail[0][0] != last)
                    or any(r[1] not in seen for r in tail)):
                # Start this date over if the dataset changed during pagination.
                if partial:
                    partial.unlink(missing_ok=True)
                raise RuntimeError("FTC pagination could not verify the final reports; feed unchanged.")
            break
        if count % 2500 == 0:
            print(f"{day}: {count} reports checked with offset pagination", flush=True)
    if partial:
        partial.unlink(missing_ok=True)
    return {"date":day.isoformat(), "numbers":sorted(numbers), "records":count, "rejected":rejected}


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, separators=(",", ":")) + "\n")
    temp.replace(path)


def reusable_day(item, day, today, now):
    if item.get("date") != day.isoformat():
        return False
    if (today - day).days >= 10:
        return True
    # A retry should spend its quota on unfinished work, not repeat completed days.
    # Normal daily runs still recheck the last ten days for delayed publication.
    try:
        checked = datetime.fromisoformat(item["fetchedAt"].replace("Z", "+00:00"))
        age = now - checked
        return timedelta(0) <= age < timedelta(hours=1) or (
            item.get("records", 0) > 0 and (today - day).days >= 2
            and timedelta(0) <= age < timedelta(days=7))
    except (KeyError, ValueError, TypeError):
        return False


def build_feed(days, today, now=None, coverage_days=WINDOW):
    start = today - timedelta(days=coverage_days - 1)
    latest, source_dates = {}, []
    for item in days:
        reported = date.fromisoformat(item["date"])
        if not start <= reported <= today:
            continue
        if item["records"]:
            source_dates.append(reported)
        for number in item["numbers"]:
            latest[number] = max(latest.get(number, 0), (reported - EPOCH).days)
    if not latest or not source_dates or max(source_dates) < today - timedelta(days=10):
        raise RuntimeError("FTC feed is empty or source data is stale; preserving last good feed.")
    if len(latest) > MAX_NUMBERS:
        raise RuntimeError("FTC feed exceeds the app limit; refusing truncation.")
    numbers = sorted(latest)
    return {"version": 1, "source": SOURCE, "generatedAt": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "coverageStart": start.isoformat(), "throughDate": max(source_dates).isoformat(), "windowDays": WINDOW,
        "numbers": numbers, "reportedDays": [latest[n] for n in numbers]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--key-file", type=Path)
    parser.add_argument("--output", type=Path, default=Path("public/ftc-feed.json"))
    parser.add_argument("--cache", type=Path, default=Path("cache"))
    parser.add_argument("--today", type=date.fromisoformat, default=datetime.now(timezone.utc).date())
    parser.add_argument("--days", type=int, choices=range(1, WINDOW + 1), help="Default: 7 for first publication, then 30.")
    args = parser.parse_args()
    coverage_days = args.days or (WINDOW if args.output.exists() else 7)
    key = args.key_file.read_text().strip() if args.key_file else os.environ.get("FTC_API_KEY", "").strip()
    if not key:
        raise SystemExit("FTC_API_KEY or --key-file is required.")
    retry = Path("partial/retry.json")
    if retry.exists():
        remaining = json.loads(retry.read_text())["retryAfter"] - time.time()
        if remaining > 0:
            raise RateLimited(int(remaining))
        retry.unlink()
    days, pending = [], []
    args.cache.mkdir(parents=True, exist_ok=True)
    for ago in range(coverage_days):
        day = args.today - timedelta(days=ago)
        path = args.cache / (day.isoformat() + ".json")
        # Capture weekend/holiday publication and late corrections.
        cached = json.loads(path.read_text()) if path.exists() else None
        if cached and reusable_day(cached, day, args.today, datetime.now(timezone.utc)):
            days.append(cached)
        else:
            pending.append(day)
    for day in sorted(pending):
        result = fetch_day(key, day, Path("partial") / (day.isoformat() + ".json"))
        existing_path = args.cache / (day.isoformat() + ".json")
        if existing_path.exists() and result["records"] == 0:
            existing = json.loads(existing_path.read_text())
            if existing.get("records", 0) > 0:
                raise RuntimeError(f"FTC returned an empty recheck for previously populated {day}; preserving last good feed.")
        result["fetchedAt"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        days.append(result)
        atomic_json(args.cache / (result["date"] + ".json"), result)
        print(f'{result["date"]}: {result["records"]} reports, {len(result["numbers"])} valid unique numbers', flush=True)
    feed = build_feed(days, args.today, coverage_days=coverage_days)
    atomic_json(args.output, feed)
    cutoff = args.today - timedelta(days=WINDOW - 1)
    for path in args.cache.glob("*.json"):
        if date.fromisoformat(path.stem) < cutoff:
            path.unlink()
    print(f'Published {len(feed["numbers"])} labels; source through {feed["throughDate"]}.', flush=True)

if __name__ == "__main__":
    try:
        main()
    except RateLimited as error:
        atomic_json(Path("partial/retry.json"), {"retryAfter":time.time() + error.seconds})
        raise SystemExit(str(error)) from None
