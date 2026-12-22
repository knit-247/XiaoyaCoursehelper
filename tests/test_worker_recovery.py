from pathlib import Path
import tempfile
import threading
import unittest

from browser_adapter import LoginBlocked, NeedsAttention
from models import ENTRY_URL, Observation, Task, TaskQueue
from worker import Worker


class BrokenPage:
    url = ENTRY_URL + '/123/resource/456/789'


class BrokenSite:
    def __init__(self, task):
        self.page = BrokenPage()
        self.task = task
        self.recovered = 0
        self.waits = []
        self.expected_account = ''

    def checkpoint(self):
        pass

    def wait(self, seconds):
        self.waits.append(seconds)

    def open_task(self, task):
        pass

    def wait_video(self, task):
        return Observation(title=task.title, course=task.course, has_video=True, duration=300)

    def observe(self):
        raise RuntimeError('synthetic disconnected page')

    def is_login(self):
        return False

    def recover(self, task):
        self.recovered += 1
        return self.wait_video(task)

    def play(self):
        pass

    def set_speed(self, *args):
        return 2


class RecoveryTests(unittest.TestCase):
    def test_login_rejection_is_not_retried_as_a_page_failure(self):
        task = Task('视频.mp4', '课程', kind='自主观看', url=BrokenPage.url)

        class RejectedSite(BrokenSite):
            attempts = 0

            def is_login(self):
                return True

            def wait_login(self, url):
                self.attempts += 1
                raise LoginBlocked('fixture rejected')

        with tempfile.TemporaryDirectory() as d:
            w = Worker(Path(d))
            w.queue = TaskQueue([task])
            site = RejectedSite(task)
            w.adapter = site
            w.ensure_browser = lambda: site
            with self.assertRaises(LoginBlocked):
                w.study(task, 2, False, False)
            self.assertEqual(site.attempts, 1)
            self.assertEqual(site.recovered, 0)
            self.assertFalse(task.done)
            self.assertEqual(w.queue.current_id, task.uid)

    def test_hidden_page_waits_without_reloading_or_skipping_and_resumes_when_visible(self):
        task = Task('视频.mp4', '课程', kind='自主观看', url=BrokenPage.url)

        class BackgroundSite(BrokenSite):
            hidden = True
            observations = 0
            plays = 0
            pauses = 0

            def wait_video(self, task):
                return Observation(title=task.title, course=task.course, has_video=True, duration=300, visibility='hidden')

            def observe(self):
                self.observations += 1
                self.hidden = self.observations < 4
                finished = self.observations >= 6
                return Observation(title=task.title, course=task.course, has_video=True, duration=300,
                                   visibility='hidden' if self.hidden else 'visible', completed=finished,
                                   current=0 if self.hidden else 5 * (self.observations - 3),
                                   complete_evidence='fixture confirmed' if finished else '')

            def play(self):
                if self.hidden:
                    raise AssertionError('must not override the hidden-page pause')
                self.plays += 1

            def pause(self):
                self.pauses += 1

            def verify_finished(self, task, samples):
                return 'fixture durable completion'

            def navigate(self, url):
                pass

        with tempfile.TemporaryDirectory() as d:
            w = Worker(Path(d))
            w.queue = TaskQueue([task])
            site = BackgroundSite(task)
            w.adapter = site
            w.study(task, 2, False, False)
            self.assertEqual(site.recovered, 0)
            self.assertEqual(site.pauses, 1)
            self.assertTrue(task.done)
            self.assertGreater(site.plays, 0)
            self.assertEqual(site.observations, 7)

    def test_failures_are_bounded_and_never_complete_or_skip_current_task(self):
        task = Task('视频.mp4', '课程', kind='自主观看', url=BrokenPage.url)
        with tempfile.TemporaryDirectory() as d:
            w = Worker(Path(d))
            w.queue = TaskQueue([task])
            site = BrokenSite(task)
            w.adapter = site
            w.ensure_browser = lambda: site
            with self.assertRaises(NeedsAttention):
                w.study(task, 2, False, False)
            self.assertEqual(site.recovered, 2)
            self.assertEqual(w.queue.current_id, task.uid)
            self.assertFalse(task.done)
            self.assertTrue((Path(d) / 'queue.json').exists())

    def test_account_switch_does_not_overwrite_bound_queue(self):
        class Account:
            def account_key(self):
                return 'new'
        with tempfile.TemporaryDirectory() as d:
            w = Worker(Path(d))
            w.queue.account_key = 'old'
            with self.assertRaises(NeedsAttention):
                w.check_account(Account())
            self.assertEqual(w.queue.account_key, 'old')


if __name__ == '__main__':
    unittest.main()
