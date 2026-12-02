import json
from datetime import date, datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import update_feed as feed


class RecheckTests(unittest.TestCase):
    def test_completed_day_two_days_old_uses_weekly_correction_check(self):
        item={'date':'2026-11-30','records':100,'fetchedAt':'2026-12-01T20:00:00Z'}
        self.assertTrue(feed.reusable_day(item,date(2026,11,30),date(2026,12,2),
                                        datetime(2026,12,2,20,0,tzinfo=timezone.utc)))
        self.assertFalse(feed.reusable_day(item,date(2026,11,30),date(2026,12,1),
                                         datetime(2026,12,1,22,0,tzinfo=timezone.utc)))

    def test_empty_api_recheck_cannot_erase_a_known_populated_day(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);cache=root/'cache';cache.mkdir()
            stored=cache/'2026-11-30.json'
            stored.write_text(json.dumps({'date':'2026-11-30','records':100,
                                          'numbers':[16785050054],'rejected':0}))
            before=stored.read_bytes()
            output=root/'feed.json';output.write_text('last-good-feed')
            args=['update_feed.py','--today','2026-11-30','--days','1',
                  '--cache',str(cache),'--output',str(output)]
            result={'date':'2026-11-30','records':0,'numbers':[],'rejected':0}
            with patch('sys.argv',args),patch.dict('os.environ',{'FTC_API_KEY':'test'}), \
                 patch('update_feed.fetch_day',return_value=result):
                with self.assertRaisesRegex(RuntimeError,'empty recheck'):feed.main()
            self.assertEqual(stored.read_bytes(),before)
            self.assertEqual(output.read_text(),'last-good-feed')
