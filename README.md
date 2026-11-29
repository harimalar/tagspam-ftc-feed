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

The GitHub Actions workflow requests an update daily at **19:23 UTC**, after typical FTC weekday publication. GitHub may delay scheduled runs; weekends and holidays may have no new source data. New dates, the newest two days, and empty dates within the last ten days are checked daily for delayed publication. Completed older dates within that ten-day period are checked weekly. Retries reuse work completed within the previous hour. A failed or empty/stale response preserves the last good feed. Workflow failures appear in Actions and use the account's GitHub notification settings.

`public/ftc-feed.json` is the app endpoint. `cache/` contains only normalized public numbers and counts. The application also ships a copy for offline first launch. Apps schedule daily background checks (weekly is optional), catch up on launch, and keep matching calls offline. iOS controls when background tasks run. Expiry is applied at each app refresh; an app that is never allowed to run cannot update the iOS directory.

## Operations

Store the api.data.gov key only in the encrypted repository Actions secret **FTC_API_KEY**. Never commit the key or include it in a URL. No key is included in the iPhone app. The updater sends it only in the `X-Api-Key` header to `https://api.ftc.gov`.

Manual refresh: Actions → Update FTC reported labels → Run workflow.

Local refresh:

```sh
python3 -m unittest discover -s tests
python3 update_feed.py --key-file /path/to/private/ftc-api-key
```

Rate limits are honored; network/HTTP failures retry up to five times, then fail without publishing. Timestamp windows are recursively split to avoid truncated API pages. Every returned timestamp is checked against its requested window. Full one-second responses fail rather than silently truncate. Partial progress resumes after quota resets. GitHub caches normalized source progress on failure; no credentials enter that cache. The runner waits up to its 80-minute retry budget, then preserves progress for the next run. The feed supports up to 500,000 numbers, and refuses truncation. An API schema change or sustained failure requires maintainer attention.

The public feed is downloaded through GitHub HTTPS. GitHub receives ordinary network request metadata (such as IP address); TagSpam sends no personal rules, contacts or call history. Restrict repository write access and protect the GitHub account. To stop publishing, disable the Actions workflow; to stop using labels on a phone, turn off FTC reported labels in TagSpam.
