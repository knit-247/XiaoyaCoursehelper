from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock

from browser_adapter import NeedsAttention
from licensing import LicenseError
from models import ENTRY_URL, QueueStore, Task, TaskQueue
from worker import Worker


def video(n=1):
    return Task(f'测试{n}.mp4', '测试课程', kind='自主观看', url=ENTRY_URL + f'/123/resource/456/{n}')


class ReviewSite:
    def __init__(self, pending=(), error=False, account='fixture'):
        self.pending, self.error, self.account = list(pending), error, account
        self.visited = []

    def checkpoint(self):
        pass

    def navigate(self, url):
        self.visited.append(url)

    def account_key(self):
        return self.account

    def read_tasks(self, complete_scope=False):
        if not complete_scope:
            raise AssertionError('review must read the complete pending list')
        if self.error:
            raise NeedsAttention('fixture full-list failure')
        return self.pending


class CompletionReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.worker = Worker(Path(self.temp.name))
        self.task, self.remaining = video(1), video(2)
        self.worker.queue = TaskQueue([self.task, self.remaining], account_key='fixture')

    def tearDown(self):
        self.temp.cleanup()

    def site(self, **options):
        site = ReviewSite(**options)
        self.worker.ensure_browser = lambda: site
        return site

    def test_resource_confirmation_is_staged_until_exit_review_succeeds(self):
        self.worker.complete_task(self.task, 'fixture explicit icon and resource review')
        self.assertFalse(self.task.done)
        self.assertEqual(self.task.state, '待离页复核')
        site = self.site(pending=[self.remaining])
        self.worker.review_after_exit([self.task])
        self.assertEqual(site.visited, [ENTRY_URL])
        self.assertTrue(self.task.done)
        self.assertTrue(self.task.completed_at)
        self.assertTrue(self.task.exit_verified_at)
        self.assertEqual(self.worker.queue.pending(), [self.remaining])
        loaded = self.worker.store.load()
        self.assertTrue(loaded.tasks[0].done)
        self.assertTrue(loaded.tasks[0].exit_verified_at)

    def test_task_still_pending_is_preserved_and_not_archived(self):
        self.worker.complete_task(self.task, 'fixture icon')
        self.site(pending=[self.task, self.remaining])
        with self.assertRaisesRegex(NeedsAttention, '仍在平台待办'):
            self.worker.review_after_exit([self.task])
        self.assertFalse(self.task.done)
        self.assertTrue(self.task.review_error)
        self.assertEqual(self.worker.queue.current_id, self.task.uid)
        self.assertIn(self.task, self.worker.queue.pending())

    def test_unreadable_list_does_not_turn_absence_into_completion(self):
        self.worker.complete_task(self.task, 'fixture icon')
        self.site(error=True)
        with self.assertRaises(NeedsAttention):
            self.worker.review_after_exit([self.task])
        self.assertFalse(self.task.done)
        self.assertEqual(self.task.exit_verified_at, '')

    def test_absence_without_prior_evidence_and_wrong_account_never_archive(self):
        self.site(pending=[])
        with self.assertRaises(NeedsAttention):
            self.worker.review_after_exit([self.task])
        self.worker.complete_task(self.task, 'fixture icon')
        self.site(account='different')
        with self.assertRaises(NeedsAttention):
            self.worker.review_after_exit([self.task])
        self.assertFalse(self.task.done)

    def test_finished_history_reappearing_on_platform_returns_to_pending(self):
        self.worker.queue.mark_done(self.task, 'fixture icon')
        self.task.exit_verified_at = '2026-10-29T00:00:00+00:00'
        self.site(pending=[self.task])
        with self.assertRaises(NeedsAttention):
            self.worker.review_after_exit([self.task])
        self.assertFalse(self.task.done)
        self.assertIn(self.task, self.worker.queue.pending())

    def test_authorization_is_checked_before_browser_work(self):
        self.worker.authorize = Mock(side_effect=LicenseError('fixture unauthorized'))
        self.worker.ensure_browser = Mock()
        with self.assertRaises(LicenseError):
            self.worker.handle('open', None)
        self.worker.ensure_browser.assert_not_called()

    def test_new_pending_read_restores_a_previously_archived_task(self):
        self.worker.queue.mark_done(self.task, 'fixture prior completion')
        self.task.exit_verified_at = '2026-10-29T00:00:00+00:00'
        site = self.site()
        site.read_tasks = lambda: [video(1)]
        self.worker.handle('read', None)
        self.assertFalse(self.task.done)
        self.assertEqual(self.task.state, '待重新核验')
        self.assertTrue(self.task.review_error)


class SourceFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from compatibility.xiaoya_improvements import install
        install()

    def test_two_tasks_complete_exit_review_and_final_batch_review(self):
        from playwright.sync_api import sync_playwright
        from browser_adapter import SiteAdapter
        from fixtures.site import COURSE, DEADLINE, TITLES, FakeSite
        with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
            context = pw.chromium.launch_persistent_context(str(Path(d) / 'browser'), channel='msedge', headless=False, chromium_sandbox=True)
            try:
                fake = FakeSite()
                fake.install(context)
                page = context.new_page()
                page.goto(ENTRY_URL)
                worker = Worker(Path(d) / 'state')
                site = SiteAdapter(context, page, worker.stop_event, worker.log)
                worker.adapter = site
                worker.ensure_browser = lambda: site
                tasks = [Task(title, COURSE, DEADLINE, '自主观看', ENTRY_URL + f'/123/resource/456/{i}') for i, title in enumerate(TITLES[:2], 1)]
                worker.queue = TaskQueue(tasks)
                worker.handle('run', ([t.uid for t in tasks], 4, False, False))
                self.assertTrue(all(t.done and t.exit_verified_at and t.completed_at for t in tasks))
                self.assertFalse(worker.queue.pending())
                self.assertEqual(worker.queue.current_id, '')
                self.assertEqual(fake.done, {'1', '2'})
                self.assertEqual(len(worker.store.load().tasks), 2)
                logs = (worker.data_dir / 'run.log').read_text(encoding='utf-8')
                self.assertIn('本轮执行结束', logs)
            finally:
                context.close()


if __name__ == '__main__':
    unittest.main()
