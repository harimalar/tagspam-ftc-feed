import io
import json
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch
import update_feed as feed

DAY = date(2026, 11, 1)


def rows(start, count):
    return [{'id':f'report-{n}', 'attributes':{'created-date':'2026-11-01 12:00:00',
            'company-phone-number':'6785050054', 'consumer-city':'MUST-NOT-BE-SAVED'}}
            for n in range(start, start + count)]


class PaginationTests(unittest.TestCase):
    def test_three_requests_cover_53_reports_and_validate_the_tail(self):
        with patch('update_feed.get_page', side_effect=[rows(0,50), rows(50,3), rows(3,50)]) as request:
            result = feed.fetch_day('test', DAY)
        self.assertEqual(result['records'], 53)
        self.assertEqual(result['numbers'], [16785050054])
        self.assertEqual([c.args[2] for c in request.call_args_list], [0,50,0])
        self.assertEqual(request.call_args_list[-1].kwargs, {'sort_order':'DESC'})

    def test_exact_page_multiple_requests_empty_end_and_checks_tail(self):
        with patch('update_feed.get_page', side_effect=[rows(0,50), [], rows(0,50)]):
            self.assertEqual(feed.fetch_day('test',DAY)['records'],50)

    def test_duplicate_page_is_rejected_instead_of_counted(self):
        with patch('update_feed.get_page', side_effect=[rows(0,50), rows(0,50)]):
            with self.assertRaisesRegex(RuntimeError, 'pagination repeated'):
                feed.fetch_day('test',DAY)

    def test_short_response_with_missing_tail_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'partial.json'
            with patch('update_feed.get_page', side_effect=[rows(0,2),rows(20,1)]):
                with self.assertRaisesRegex(RuntimeError,'final reports'):
                    feed.fetch_day('test',DAY,path)
            self.assertFalse(path.exists())

    def test_quota_resume_keeps_completed_pages_without_complainant_details(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'partial.json'
            with patch('update_feed.get_page', side_effect=[rows(0,50),feed.RateLimited(60)]):
                with self.assertRaises(feed.RateLimited): feed.fetch_day('test',DAY,path)
            saved=path.read_text()
            self.assertNotIn('MUST-NOT-BE-SAVED', saved)
            self.assertNotIn('report-', saved)
            with patch('update_feed.get_page', side_effect=[rows(0,50),rows(50,3),rows(3,50)]) as request:
                result=feed.fetch_day('test',DAY,path)
            self.assertEqual(request.call_args_list[1].args[2],50)
            self.assertEqual(result['records'],53)
            self.assertFalse(path.exists())

    def test_changed_first_page_restarts_instead_of_reusing_old_offset(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'partial.json'
            with patch('update_feed.get_page', side_effect=[rows(0,50),feed.RateLimited(60)]):
                with self.assertRaises(feed.RateLimited): feed.fetch_day('test',DAY,path)
            with patch('update_feed.get_page', side_effect=[rows(100,2)]*3) as request:
                result=feed.fetch_day('test',DAY,path)
            self.assertEqual(request.call_args_list[1].args[2],0)
            self.assertEqual(result['records'],2)

    def test_legacy_checkpoint_is_finished_without_throwing_away_progress(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'partial.json';path.write_text('{"strategy":"time"}')
            with patch('update_feed.fetch_day_by_time',return_value={'records':12}) as legacy:
                self.assertEqual(feed.fetch_day('test',DAY,path),{'records':12})
                legacy.assert_called_once_with('test',DAY,path)

    def test_bad_ids_dates_and_order_fail_validation(self):
        bounds=('2026-11-01 00:00:00','2026-11-01 23:59:59')
        for invalid in [[{'attributes':{}}],rows(0,1)*2,
                        [{'id':'x','attributes':{'created-date':'2026-11-02 00:00:00'}}]]:
            with self.assertRaises(RuntimeError): feed.page_records(invalid,bounds)
        unordered=rows(0,2)
        unordered[1]['attributes']['created-date']='2026-11-01 00:00:00'
        with self.assertRaises(RuntimeError):feed.page_records(unordered,bounds)

    def test_last_valid_quota_page_is_saved_before_pause(self):
        response=MagicMock();response.__enter__.return_value=response
        response.headers={'X-RateLimit-Remaining':'1'}
        response.read.return_value=b'{"data":[]}'
        with patch('update_feed.NEXT_REQUEST_AT',0), patch('update_feed.QUOTA_RETRY_AT',0), \
             patch('update_feed.API_OPENER.open',return_value=response) as request:
            self.assertEqual(feed.get_page('test',DAY,0),[])
            with self.assertRaises(feed.RateLimited): feed.get_page('test',DAY,50)
            self.assertEqual(request.call_count,1)

    def test_work_budget_defers_before_starting_another_request(self):
        with patch('update_feed.REQUEST_DEADLINE',time.monotonic()-1), \
             patch('update_feed.API_OPENER.open') as request:
            with self.assertRaises(feed.RefreshDeferred):feed.get_page('test',DAY,0)
            request.assert_not_called()

    def test_retry_after_supports_seconds_and_http_dates(self):
        self.assertEqual(feed.retry_seconds('120'),120)
        with patch('update_feed.time.time',return_value=0):
            self.assertEqual(feed.retry_seconds('Thu, 01 Jan 1970 00:10:00 GMT'),601)
        self.assertEqual(feed.retry_seconds('invalid'),3600)
