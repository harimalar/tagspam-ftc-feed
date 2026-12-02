import json
import contextlib
import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import run_refresh
import update_feed


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.original=Path.cwd();os.chdir(self.temp.name)
        self.env=patch.dict(os.environ,{'FTC_RESUME_ONLY':'false','GITHUB_OUTPUT':'outputs','GITHUB_STEP_SUMMARY':'summary'})
        self.env.start()
        self.stdout=contextlib.redirect_stdout(io.StringIO())
        self.stdout.__enter__()
        Path('public').mkdir();Path('public/ftc-feed.json').write_text('last-good-feed')
    def tearDown(self):
        self.stdout.__exit__(None,None,None)
        self.env.stop();os.chdir(self.original);self.temp.cleanup()
    def test_quota_pause_does_not_publish_or_wait_and_preserves_retry(self):
        with patch('update_feed.main',side_effect=update_feed.RateLimited(2400)),patch('time.sleep') as sleep:
            run_refresh.run();sleep.assert_not_called()
        self.assertEqual(Path('public/ftc-feed.json').read_text(),'last-good-feed')
        self.assertIn('status=deferred',Path('outputs').read_text())
        self.assertGreater(json.loads(Path('partial/retry.json').read_text())['retryAfter'],time.time()+2300)
    def test_recovery_does_not_fetch_when_there_is_no_work(self):
        os.environ['FTC_RESUME_ONLY']='true'
        with patch('update_feed.main') as refresh:
            run_refresh.run();refresh.assert_not_called()
        self.assertIn('status=idle',Path('outputs').read_text())
    def test_saved_cooldown_is_honored_without_an_api_call(self):
        update_feed.atomic_json(Path('partial/retry.json'),{'retryAfter':time.time()+600})
        with patch('update_feed.main') as refresh:
            run_refresh.run();refresh.assert_not_called()
        self.assertIn('status=deferred',Path('outputs').read_text())
    def test_successful_recovery_allows_publication_and_clears_retry(self):
        os.environ['FTC_RESUME_ONLY']='true'
        update_feed.atomic_json(Path('partial/retry.json'),{'retryAfter':0,'firstDeferredAt':0})
        with patch('update_feed.main') as refresh:
            run_refresh.run();refresh.assert_called_once()
        self.assertFalse(Path('partial/retry.json').exists())
        self.assertIn('status=published',Path('outputs').read_text())
    def test_persistent_quota_failure_is_not_silenced(self):
        update_feed.atomic_json(Path('partial/retry.json'),{'retryAfter':0,'firstDeferredAt':time.time()-90000})
        with patch('update_feed.main',side_effect=update_feed.RateLimited(60)):
            with self.assertRaisesRegex(SystemExit,'24 hours'):run_refresh.run()
        self.assertIn('status=deferred',Path('outputs').read_text())
    def test_genuine_validation_error_remains_a_failed_job(self):
        with patch('update_feed.main',side_effect=RuntimeError('invalid feed')):
            with self.assertRaisesRegex(RuntimeError,'invalid feed'):run_refresh.run()
        self.assertFalse(Path('outputs').exists())
        self.assertEqual(Path('public/ftc-feed.json').read_text(),'last-good-feed')
