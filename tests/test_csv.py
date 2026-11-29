import json
from datetime import date, timedelta
from pathlib import Path
import tempfile
import unittest
from import_csv import import_files


class CSVTests(unittest.TestCase):
    def test_bootstrap_deduplicates_and_exports_only_normalized_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cache = root / 'cache'
            cache.mkdir()
            today = date(2026,11,28)
            for ago in range(1,30):
                day = (today - timedelta(days=ago)).isoformat()
                (cache / (day + '.json')).write_text(json.dumps({'date':day,'numbers':[],'records':0,'rejected':0}))
            source = root / 'official.csv'
            source.write_text('Company_Phone_Number,Created_Date,Consumer_City\n'
                '6785050054,2026-11-28 01:00:00,EXCLUDED\n'
                '6785050054,2026-11-28 02:00:00,EXCLUDED\n'
                'bad,2026-11-28 03:00:00,EXCLUDED\n')
            output = root / 'feed.json'
            import_files([source], cache, output, today)
            feed = json.loads(output.read_text())
            self.assertEqual(feed['numbers'], [16785050054])
            self.assertEqual(feed['coverageStart'], '2026-10-30')
            self.assertNotIn('EXCLUDED', output.read_text())
            self.assertEqual(json.loads((cache/'2026-11-28.json').read_text())['rejected'], 1)
    def test_missing_days_and_bad_schema_preserve_last_feed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = root / 'feed.json'
            output.write_text('last good feed')
            source = root / 'source.csv'
            source.write_text('Company_Phone_Number,Created_Date\n6785050054,2026-11-28 00:00:00\n')
            with self.assertRaises(ValueError):
                import_files([source], root/'cache', output, date(2026,11,28))
            self.assertEqual(output.read_text(), 'last good feed')
            source.write_text('unexpected,columns\n1,2\n')
            with self.assertRaises(ValueError):
                import_files([source], root/'cache', output, date(2026,11,28))
            self.assertEqual(output.read_text(), 'last good feed')
