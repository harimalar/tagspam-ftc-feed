import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch
# Valid-number examples are from the public FTC API documentation.
from update_feed import normalize_number, fetch_day_by_time as fetch_day, build_feed, reusable_day

class FeedTests(unittest.TestCase):
    def test_quota_retry_reuses_recent_completed_days_but_daily_run_rechecks(self):
        day = date(2026, 11, 28)
        item = {"date":"2026-11-28", "fetchedAt":"2026-11-28T20:00:00Z"}
        self.assertTrue(reusable_day(item, day, day, datetime(2026,11,28,20,30,tzinfo=timezone.utc)))
        self.assertFalse(reusable_day(item, day, day, datetime(2026,11,29,20,0,tzinfo=timezone.utc)))
        self.assertFalse(reusable_day(item, day, day, datetime(2026,11,28,19,30,tzinfo=timezone.utc)))
        self.assertFalse(reusable_day({"date":day.isoformat()}, day, day, datetime.now(timezone.utc)))
    def test_completed_older_days_recheck_weekly_and_empty_days_recheck_daily(self):
        item = {"date":"2026-11-24", "records":100, "fetchedAt":"2026-11-25T20:00:00Z"}
        now = datetime(2026,11,28,20,0,tzinfo=timezone.utc)
        self.assertTrue(reusable_day(item, date(2026,11,24), date(2026,11,28), now))
        item["records"] = 0
        self.assertFalse(reusable_day(item, date(2026,11,24), date(2026,11,28), now))
        item["records"] = 100
        self.assertFalse(reusable_day(item, date(2026,11,24), date(2026,12,2), datetime(2026,12,2,20,0,tzinfo=timezone.utc)))
    def test_normalization_rejects_bad_source_fields(self):
        self.assertEqual(normalize_number('+1 (678) 505-0054'), 16785050054)
        for value in ['2026-11-23', '20261235', '2025550147', '0000000000', '１２３４５６７８９０', None, 'call 6785050054']:
            self.assertIsNone(normalize_number(value))
    def test_duplicate_reports_keep_latest_date(self):
        feed = build_feed([{'date':'2026-11-27','records':2,'numbers':[16785050054]},
            {'date':'2026-11-28','records':1,'numbers':[16785050054]}], date(2026,11,28))
        self.assertEqual(feed['numbers'], [16785050054])
        self.assertEqual(len(feed['reportedDays']), 1)
    def test_empty_and_stale_feed_do_not_publish(self):
        with self.assertRaises(RuntimeError): build_feed([], date(2026,11,28))
        with self.assertRaises(RuntimeError): build_feed([{'date':'2026-11-01','records':1,'numbers':[16785050054]}], date(2026,11,28))
    def test_throttling_honors_retry_after_without_retry_storm(self):
        import io
        import urllib.error
        from update_feed import get_page, RateLimited
        error = urllib.error.HTTPError('https://api.ftc.gov/v0/dnc-complaints', 429, 'rate limit', {'Retry-After':'2485'}, io.BytesIO(b''))
        with patch('update_feed.API_OPENER.open', side_effect=error) as request:
            with self.assertRaises(RateLimited) as result: get_page('test', date(2026,11,28), 0)
            self.assertEqual(result.exception.seconds, 2485)
            self.assertEqual(request.call_count, 1)
    def test_time_windows_split_without_gaps_or_overlap(self):
        rows = [{'attributes':{'created-date':'2026-11-01 12:00:00','company-phone-number':str(6785050000+i)}} for i in range(50)]
        left = [{'attributes':{'created-date':'2026-11-01 00:00:00','company-phone-number':'6785050054'}}]
        right = [{'attributes':{'created-date':'2026-11-01 23:59:59','company-phone-number':'5162681355'}}]
        with patch('update_feed.get_page', side_effect=[rows,left,right]) as request:
            result = fetch_day('test', date(2026,11,1))
            self.assertEqual(result['numbers'], [15162681355,16785050054])
            self.assertEqual(request.call_args_list[1].args[3], ('2026-11-01 00:00:00','2026-11-01 11:59:59'))
            self.assertEqual(request.call_args_list[2].args[3], ('2026-11-01 12:00:00','2026-11-01 23:59:59'))
    def test_time_filter_failure_does_not_publish(self):
        rows = [{'attributes':{'created-date':'20261235'}}]
        with patch('update_feed.get_page', return_value=rows):
            with self.assertRaises(RuntimeError): fetch_day('test', date(2026,11,1))
    def test_time_progress_survives_quota_reset(self):
        import tempfile
        from pathlib import Path
        from update_feed import RateLimited
        row = {'attributes':{'created-date':'2026-11-01 12:00:00','company-phone-number':'6785050054'}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'partial.json'
            with patch('update_feed.get_page', side_effect=[[row]*50, [], RateLimited(60)]):
                with self.assertRaises(RateLimited): fetch_day('test', date(2026,11,1), path)
            with patch('update_feed.get_page', return_value=[row]) as request:
                result = fetch_day('test', date(2026,11,1), path)
                self.assertEqual(request.call_args.args[3][0], '2026-11-01 12:00:00')
                self.assertEqual(result['numbers'], [16785050054])

    def test_full_one_second_response_refuses_unverifiable_truncation(self):
        import tempfile, json
        from pathlib import Path
        row = {'attributes':{'created-date':'2026-11-01 12:00:00','company-phone-number':'6785050054'}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'partial.json'
            path.write_text(json.dumps({'strategy':'time','numbers':[],'records':0,'rejected':0,'pending':[[43200,43200]]}))
            with patch('update_feed.get_page', return_value=[row]*50):
                with self.assertRaises(RuntimeError): fetch_day('test', date(2026,11,1), path)
    def test_key_is_header_only_and_window_parameters_are_encoded(self):
        import io, urllib.parse
        from update_feed import get_page
        from unittest.mock import MagicMock
        response = MagicMock()
        response.headers = {'X-RateLimit-Remaining':'1000'}
        response.read.return_value = b'{"data":[]}'
        response.__enter__.return_value = response
        with patch('update_feed.API_OPENER.open', return_value=response) as opener:
            get_page('test-secret', date(2026,11,1), 0, ('2026-11-01 00:00:00','2026-11-01 01:00:00'))
            request = opener.call_args.args[0]
            self.assertNotIn('test-secret',request.full_url)
            self.assertEqual(request.get_header('X-api-key'), 'test-secret')
            query = urllib.parse.parse_qs(urllib.parse.urlparse(request.full_url).query)
            self.assertEqual(query['created_date_from'], ['"2026-11-01 00:00:00"'])

    def test_api_credentials_never_follow_redirects(self):
        from update_feed import NoRedirect
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, 'redirect', {}, 'https://example.com'))
