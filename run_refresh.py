#!/usr/bin/env python3
"""Retry a quota-limited publishing job within a bounded runner budget."""
from datetime import datetime, timezone
from pathlib import Path
import time
import update_feed


def run():
    deadline = time.monotonic() + 80 * 60
    while True:
        try:
            update_feed.main()
            return
        except update_feed.RateLimited as error:
            retry_at = time.time() + error.seconds
            update_feed.atomic_json(Path('partial/retry.json'), {'retryAfter': retry_at})
            if time.monotonic() + error.seconds > deadline:
                raise SystemExit('FTC quota wait exceeds this job’s time budget. Progress will resume on the next run.') from None
            print('FTC quota wait; resuming after ' + datetime.fromtimestamp(retry_at, timezone.utc).isoformat(), flush=True)
            while True:
                remaining = retry_at - time.time()
                if remaining <= 0:
                    break
                time.sleep(min(30, remaining))

if __name__ == '__main__':
    run()
