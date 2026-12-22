from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from browser_adapter import NeedsAttention, SiteAdapter, Stopped
from fixtures.site import COURSE, DEADLINE, TITLES, FakeSite
from models import ENTRY_URL, Task, TaskQueue
from worker import Worker


class QueueScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(channel='msedge', headless=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        self.fake = FakeSite()
        self.fake.install(context)
        self.page = context.new_page()
        self.site = SiteAdapter(context, self.page, threading.Event(), lambda text: None)

    def make_worker(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        worker = Worker(Path(folder.name) / 'instance-1')
        worker.ensure_browser = lambda: self.site
        return worker

    def test_combined_and_quiz_refresh_exclude_finished_and_unavailable_tasks(self):
        self.fake.completable_filter_checked = False
        self.fake.extra_tasks = [('已交作业', '作业'), ('不可完成作业', '作业'), ('未完成作业', '作业')]
        self.fake.done.add('5')
        self.fake.finished_in_full_scope.add('5')
        self.fake.unavailable.update(('2', '6'))
        worker = self.make_worker()
        history = Task('历史课程.mp4', COURSE, kind='自主观看', state='已完成', evidence='合成完成证据')
        worker.queue.tasks.append(history)

        with patch.object(self.site, '_read_task_cards', wraps=self.site._read_task_cards) as read_cards:
            worker.read_queues()
        self.assertEqual([task.title for task in worker.quiz.tasks], [TITLES[2], '未完成作业'])
        self.assertEqual([task.title for task in worker.queue.tasks if not task.done], [TITLES[0], TITLES[3]])
        self.assertTrue(worker.store.load().tasks[0].done)
        read_cards.assert_called_once()
        self.assertTrue(self.site.task_dialog().get_by_role('checkbox').is_checked())

        worker.handle('quiz_tasks', None)
        self.assertEqual([task.title for task in worker.quiz.tasks], [TITLES[2], '未完成作业'])
        self.assertTrue(self.site.task_dialog().get_by_role('checkbox').is_checked())
        self.assertEqual([task.title for task in worker.queue.tasks if not task.done], [TITLES[0], TITLES[3]])
        self.assertTrue(worker.store.load().tasks[0].done)

    def test_successful_empty_completable_list_replaces_quiz_rows_only(self):
        worker = self.make_worker()
        worker.read_queues()
        self.assertEqual([task.title for task in worker.quiz.tasks], [TITLES[2]])
        playback_ids = [task.uid for task in worker.queue.tasks]
        self.fake.completable_filter_checked = False
        self.fake.unavailable.update(('1', '2', '3', '4'))
        worker.handle('quiz_tasks', None)
        self.assertEqual(worker.quiz.tasks, [])
        events = []
        while not worker.events.empty():
            events.append(worker.events.get_nowait())
        self.assertEqual([data for event, data in events if event == 'quiz_tasks'][-1], [])
        self.assertEqual([task.uid for task in worker.queue.tasks], playback_ids)

    def test_full_scope_can_still_be_used_to_open_a_task(self):
        self.fake.unavailable.add('3')
        self.page.goto(ENTRY_URL)
        quiz = next(task for task in self.site.read_tasks(complete_scope=True) if task.kind == '测验')
        self.site.task_dialog().get_by_role('checkbox').check()
        opened = self.site.open_task(quiz, complete_scope=True)
        self.assertTrue(opened.matches(quiz))


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()

    @classmethod
    def tearDownClass(cls):
        cls.pw.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.context = self.pw.chromium.launch_persistent_context(
            self.temp.name, channel='msedge', headless=False, chromium_sandbox=True,
            viewport={'width': 1000, 'height': 800})
        self.fake = FakeSite()
        self.fake.install(self.context)
        self.page = self.context.new_page()
        self.stop = threading.Event()
        self.site = SiteAdapter(self.context, self.page, self.stop, lambda text: None)
        self.page.goto(ENTRY_URL)

    def tearDown(self):
        self.context.close()
        self.temp.cleanup()

    def task(self, n=1):
        return Task(TITLES[n - 1], COURSE, DEADLINE, '自主观看', ENTRY_URL + f'/123/resource/456/{n}')

    def test_read_hidden_dialog_filter_and_types(self):
        tasks = self.site.read_tasks(complete_scope=True)
        self.assertEqual(len(tasks), 4)
        self.assertEqual(sum(t.playable for t in tasks), 2)
        self.assertFalse(self.site.task_dialog().get_by_role('checkbox').is_checked())
        self.assertTrue(self.site.account_key())

    def test_dom_open_video_rates_and_real_task_icon(self):
        task = self.site.read_tasks()[0]
        self.site.open_task(task)
        self.assertTrue(self.site.wait_video(task).matches(task))
        self.assertEqual(self.site.set_speed(2), 2)
        self.assertEqual(self.site.set_speed(4, True), 4)
        self.site.play()
        self.page.wait_for_timeout(1000)
        obs = self.site.observe()
        self.assertTrue(obs.ended)
        self.assertEqual(obs.progress, 100)
        self.assertFalse(obs.completed)
        self.site.confirm_completion()
        self.page.wait_for_function("document.querySelector('.xy_btn_task_finish') !== null")
        self.assertTrue(self.site.observe().completed)

    def test_missing_task_alone_is_not_completion(self):
        task = self.task()
        self.fake.done.add('1')
        with self.assertRaises(NeedsAttention):
            self.site.verify_finished(task, [])

    def test_unfiltered_incomplete_list_rejected(self):
        self.fake.incomplete_list = True
        self.page.reload()
        with self.assertRaises(NeedsAttention):
            self.site.read_tasks(complete_scope=True)

    def test_worker_verifies_two_tasks_and_switches_in_queue_order(self):
        with tempfile.TemporaryDirectory() as d:
            w = Worker(Path(d))
            w.adapter = self.site
            a, b = self.task(), self.task(2)
            w.queue = TaskQueue([b, a])
            w.study(b, 2, False, False)
            self.assertTrue(b.done)
            self.assertFalse(a.done)
            self.assertEqual(self.page.url, ENTRY_URL)
            w.study(a, 2, False, False)
            self.assertTrue(a.done)
            self.assertEqual(self.fake.done, {'1', '2'})
            self.assertEqual(w.queue.current_id, '')

    def test_fallback_rechecks_full_pending_list_after_explicit_icon(self):
        with tempfile.TemporaryDirectory() as d:
            self.fake.reset_header = True
            w = Worker(Path(d))
            w.adapter = self.site
            task = self.task()
            w.queue = TaskQueue([task])
            w.study(task, 2, False, False)
            self.assertTrue(task.done)
            self.assertIn('已移出待办', task.evidence)

    def test_closed_page_recovery_returns_exact_resource(self):
        task = self.task(2)
        self.page.close()
        observation = self.site.recover(task)
        self.assertTrue(observation.matches(task))
        self.assertEqual(self.site.page.url, task.url)

    def test_relogin_returns_same_task_and_checks_account(self):
        task = self.task()
        expected = self.site.account_key()
        self.site.expected_account = expected
        self.context.route('https://infra.ai-augmented.com/**', lambda r: r.fulfill(
            content_type='text/html; charset=utf-8',
            body=f'<script>setTimeout(()=>location.href={ENTRY_URL!r}, 500)</script>'))
        self.page.goto('https://infra.ai-augmented.com/app/auth/test-login')
        self.site.wait_login(task.url, seconds=10)
        self.assertTrue(self.site.wait_video(task).matches(task))
        self.assertEqual(self.page.url, task.url)

    def test_relogin_different_account_stops_before_resuming(self):
        self.site.expected_account = 'different-account-key'
        with self.assertRaises(NeedsAttention):
            self.site.wait_login(self.task().url, seconds=3)
        self.assertEqual(self.page.url, ENTRY_URL)

    def test_stop_interrupts_login_wait(self):
        self.context.route('https://infra.ai-augmented.com/**', lambda r: r.fulfill(body='Login'))
        self.page.goto('https://infra.ai-augmented.com/app/auth/test-login')
        self.stop.set()
        with self.assertRaises(Stopped):
            self.site.wait_login(self.task().url, seconds=10)

    def test_observer_matches_browser_visibility_and_focus_across_tabs(self):
        self.site.open_task(self.task())
        other = self.context.new_page()
        try:
            other.goto('about:blank')
            other.bring_to_front()
            # Automated Edge may keep background tabs visible. Verify the real
            # values instead of assuming that activating another tab hides it;
            # the worker's hidden/wait/resume branch is tested separately.
            actual = self.page.evaluate('({visibility:document.visibilityState,focused:document.hasFocus()})')
            observed = self.site.observe()
            self.assertIn(actual['visibility'], ('hidden', 'visible'))
            self.assertEqual(observed.visibility, actual['visibility'])
            self.assertEqual(observed.focused, actual['focused'])
            self.page.bring_to_front()
            actual = self.page.evaluate('({visibility:document.visibilityState,focused:document.hasFocus()})')
            observed = self.site.observe()
            self.assertEqual(observed.visibility, actual['visibility'])
            self.assertEqual(observed.focused, actual['focused'])
        finally:
            other.close()

    def test_instances_do_not_share_cookies_or_pages(self):
        self.context.add_cookies([{'name': 'account_marker', 'value': 'one', 'url': ENTRY_URL}])
        with tempfile.TemporaryDirectory() as d:
            other = self.pw.chromium.launch_persistent_context(d, channel='msedge', headless=False, chromium_sandbox=True)
            try:
                self.assertFalse(any(c['name'] == 'account_marker' for c in other.cookies()))
                self.assertEqual(next(c['value'] for c in self.context.cookies() if c['name'] == 'account_marker'), 'one')
                self.assertTrue(all(p is not self.page for p in other.pages))
            finally:
                other.close()


if __name__ == '__main__':
    unittest.main()
