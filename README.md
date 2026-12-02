# TagSpam FTC reported labels

This repository publishes **labels only**, generated from the FTC Do Not Call reported calls API. Reports are unverified and may contain mistakes or spoofed caller numbers. TagSpam is independent of the FTC. Listing a number does not establish wrongdoing.

## Data and criteria

- Source: https://www.ftc.gov/policy-notices/open-government/data-sets/do-not-call-data
- API: https://www.ftc.gov/developer/api/v0/endpoints/do-not-call-dnc-reported-calls-data-api
- The initial bundled feed was built from official daily CSV downloads and verified API caches across a 30-day window. `coverageStart` states the actual coverage. An API-only first publication defaults to 7 days, then backfills to 30.
- Includes valid NANP originating numbers reported within a rolling 30-day window, deduplicated by number and most recent report date.
- Rejects malformed numbers, N11 service codes, fictional 555-0100…0199 ranges, invalid dates, duplicate pages and incomplete downloads.
- Exports only caller numbers, report dates and aggregate counts. Does not export complainant information.
- A report never creates a block rule. Personal rules take precedence in TagSpam.

## Refresh

The GitHub Actions workflow requests an update daily at **19:23 UTC**, after typical FTC weekday publication. An hourly recovery check at minute **43** resumes only interrupted downloads and makes no API calls when no work is pending. Both schedules are best-effort: GitHub may delay runs. Weekends and holidays may have no new source data. New dates, the newest two days, and empty dates within the last ten days are checked daily for delayed publication. Completed older dates within that ten-day period are checked weekly. Retries reuse work completed within the previous hour. A failed or empty/stale response preserves the last good feed.

`public/ftc-feed.json` is the app endpoint. `cache/` contains only normalized public numbers and counts. The application also ships a copy for offline first launch. Apps schedule daily background checks (weekly is optional), catch up on launch, and keep matching calls offline. iOS controls when background tasks run. Expiry is applied at each app refresh; an app that is never allowed to run cannot update the iOS directory.

## Operations

Store the api.data.gov key only in the encrypted repository Actions secret **FTC_API_KEY**. Never commit the key or include it in a URL. No key is included in the iPhone app. The updater sends it only in the `X-Api-Key` header to `https://api.ftc.gov`.

Manual refresh: Actions → Update FTC reported labels → Run workflow.

Local refresh:

```sh
python3 -m unittest discover -s tests
python3 update_feed.py --key-file /path/to/private/ftc-api-key
```

The downloader uses the FTC's documented offset pagination (50 records per page), validating timestamps, sort order, and unique report identities. It does not trust the API's malformed `record-total` metadata. A reverse-order tail check catches truncated pagination or data changing at the end of a download. Recent dates restart after an interruption; older dates resume from a checkpoint only when the first page still matches. Older time-window checkpoints remain supported so existing progress is not discarded. Only normalized numbers/counts and hashed public report IDs enter recovery checkpoints; no credentials or complainant fields are retained. An empty API recheck cannot replace a previously populated day. Completed dates at least two days old use the weekly correction check to keep routine daily request volume down.

Rate limits and `Retry-After` are honored. A quota pause checkpoints immediately instead of sleeping on a hosted runner for an hour. The runner also checkpoints after a 12-minute work budget, within a 20-minute job limit. The run summary reports **published**, **deferred**, or **idle**; the commit step only runs for **published**. A deferred run does not claim fresh data or change the public feed. Recovery resumes after the saved cooldown. Validation/network errors remain job failures, and a continuously deferred download exceeding 24 hours also fails visibly for maintainer attention. GitHub caches progress even on failure. The feed supports up to 500,000 numbers and refuses truncation.

A maintainer can repair a backlog using `import_csv.py` with complete official FTC daily CSV downloads and verified API caches for missing dates. Validate the whole rolling window before publishing; never infer empty days just from a missing CSV. After replacing the source baseline, increment the workflow's cache-key prefix so an older recovery archive cannot overwrite the verified replacement. On December 1, 2026 this process caught up through November 30 using official CSVs, with fresh API checks for the remaining unpublished dates. The normal scheduled path remains the API updater.

The public feed is downloaded through GitHub HTTPS. GitHub receives ordinary network request metadata (such as IP address); TagSpam sends no personal rules, contacts or call history. Restrict repository write access and protect the GitHub account. To stop publishing, disable the Actions workflow; to stop using labels on a phone, turn off FTC reported labels in TagSpam.
