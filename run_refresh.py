#!/usr/bin/env python3
"""Checkpoint interrupted downloads and let a later workflow resume them."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
import update_feed


def report(status, message):
    print(message, flush=True)
    if output := os.environ.get('GITHUB_OUTPUT'):
        with open(output, 'a') as destination:
            destination.write(f'status={status}\n')
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(summary, 'a') as destination:
            destination.write(f'## FTC update: {status}\n\n{message}\n')


def defer(error, previous):
    now = time.time()
    retry_at = now + error.seconds
    first = previous.get('firstDeferredAt', now)
    update_feed.atomic_json(Path('partial/retry.json'),
        {'retryAfter':retry_at, 'firstDeferredAt':first})
    retry_time = datetime.fromtimestamp(retry_at, timezone.utc).isoformat()
    message = f'{error} Next recovery is eligible after {retry_time}. No feed was published.'
    report('deferred', message)
    if now - first >= 24 * 60 * 60:
        raise SystemExit('FTC download has been deferred for over 24 hours; maintainer attention required.')
    print('::warning::' + message, flush=True)


def run():
    retry = Path('partial/retry.json')
    previous = json.loads(retry.read_text()) if retry.exists() else {}
    pending = any(Path('partial').glob('????-??-??.json'))
    if os.environ.get('FTC_RESUME_ONLY') == 'true' and not previous and not pending:
        report('idle', 'No interrupted FTC download to resume. The daily update remains scheduled.')
        return
    remaining = previous.get('retryAfter', 0) - time.time()
    if remaining > 0:
        defer(update_feed.RefreshDeferred(remaining + 1, 'Waiting for the saved FTC retry window.'), previous)
        return
    original_deadline = update_feed.REQUEST_DEADLINE
    update_feed.REQUEST_DEADLINE = time.monotonic() + 12 * 60
    try:
        update_feed.main()
    except update_feed.RefreshDeferred as error:
        defer(error, previous)
    else:
        retry.unlink(missing_ok=True)
        report('published', 'The complete FTC feed passed validation and is ready to publish.')
    finally:
        update_feed.REQUEST_DEADLINE = original_deadline


if __name__ == '__main__':
    run()
