"""Exercise the installed source video flow without an account or live site."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import browser_adapter as browser
from compatibility.xiaoya_improvements import install
from models import ENTRY_URL, Observation, Task, TaskQueue, completion_confirmed
from worker import Worker


class ResumeSite:
    def __init__(self, clock):
        self.clock = clock
        self.page = SimpleNamespace(url=ENTRY_URL)
        self.opened = []
        self.navigations = []
        self.play_rates = []
        self.replay_rates = []
        self.speed_changes = []
        self.account_id = 'fixture-account'
        self.readiness_failures = 0
        self.duration = 20
        self.position = 0
        self.rate = 1.0
        self.progress = 86
        self.paused = True
        self.relogin = False
        self.logged_in_again = False
        self.document_hidden = False
        self.hidden_window = None
        self.hidden_url = None
        self.media_gap = None
        self.progress_ready_at = None
        self.verified = False
        self.stop_when_played = 1
        self.stop_at = None
        self.advance_media = False
        self.reset_rate_at = None
        self.reset_rate_samples = []

    def checkpoint(self):
        if self.clock[0] > 400:
            raise AssertionError('video flow exceeded the synthetic time limit')

    def navigate(self, url):
        self.page.url = url
        self.navigations.append(url)

    def account_key(self):
        return self.account_id

    def open_task(self, task):
        self.task = task
        self.page.url = task.url
        self.opened.append(task.uid)
        return self.observe()

    def observe(self):
        now = self.clock[0]
        if self.reset_rate_at is not None and now >= self.reset_rate_at:
            if not self.reset_rate_samples:
                self.rate = 1.0
            if self.rate == 1:
                self.reset_rate_samples.append(now)
        if self.hidden_window and self.hidden_window[0] <= now < self.hidden_window[1]:
            self.document_hidden = True
            if self.hidden_url:
                self.page.url = self.hidden_url
            return Observation(visibility='hidden')
        if self.document_hidden:
            self.document_hidden = False
            self.position = self.duration - 4
            self.paused = True
        if self.media_gap and self.media_gap[0] <= now < self.media_gap[1]:
            return Observation(title=self.task.title, course=self.task.course, progress=self.progress)
        complete = self.progress_ready_at is not None and now >= self.progress_ready_at
        return Observation(title=self.task.title, course=self.task.course,
                           has_video=True, duration=self.duration, current=self.position,
                           rate=self.rate, paused=self.paused, ended=self.position >= self.duration,
                           progress=100 if complete else self.progress, completed=complete,
                           complete_evidence='合成平台完成标志' if complete else '')

    def wait_video(self, task):
        if self.readiness_failures:
            self.readiness_failures -= 1
            raise browser.NotVideo('fixture player metadata has not loaded')
        return self.observe()

    def is_login(self):
        return self.relogin and not self.logged_in_again and self.clock[0] >= 101

    def wait_login(self, url):
        self.logged_in_again = True
        self.navigate(url)
        self.position = self.duration - 4
        self.paused = True

    def play(self):
        self.play_rates.append(self.rate)
        self.paused = False

    def pause(self):
        self.paused = True

    def set_speed(self, rate, experimental):
        self.rate = rate
        self.speed_changes.append(rate)
        return rate

    def replay_video(self, task):
        self.replay_rates.append(self.rate)
        if self.rate > 2:
            # The simulated very short clip ends before the replay probe.
            return False
        self.position = 0
        self.paused = False
        return True

    def recover(self, task):
        raise AssertionError('transient fixture metadata should not reopen the video')

    def verify_finished(self, task, samples):
        assert all(obs.progress == 100 for obs in samples)
        evidence = completion_confirmed(task, samples)
        assert evidence
        self.verified = True
        return evidence

    def read_tasks(self, *, complete_scope=False):
        assert complete_scope
        return []

    def wait(self, seconds):
        if self.advance_media and not self.paused:
            self.position = min(self.duration, self.position + seconds * self.rate)
        self.clock[0] += seconds
        if (len(self.play_rates) >= self.stop_when_played or self.replay_rates
                or self.stop_at is not None and self.clock[0] >= self.stop_at):
            raise browser.Stopped()


class ShortVideoResumeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        install()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.clock = [100.0]
        self.worker = Worker(Path(temporary.name))
        self.tasks = [Task(f'视频{i}.mp4', '合成课程', kind='自主观看', progress=86,
                           url=f'{ENTRY_URL}/12/resource/_/{i}') for i in (1, 2)]
        self.worker.queue = TaskQueue(self.tasks, current_id=self.tasks[0].uid, account_key='fixture-account')
        self.site = ResumeSite(self.clock)
        self.worker.adapter = self.site
        self.worker.ensure_browser = lambda: self.site

    def run_tasks(self, count=2, rate=4):
        with patch('compatibility.xiaoya_improvements.time.monotonic', side_effect=lambda: self.clock[0]):
            self.worker.handle('run', ([task.uid for task in self.tasks[:count]], rate, False, False))

    def test_wait_retry_can_resume_first_video_before_advancing(self):
        self.site.readiness_failures = 1
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertEqual(set(self.site.opened), {self.tasks[0].uid})
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)
        self.assertEqual(self.site.rate, 2)
        self.assertFalse(self.tasks[0].done)

    def test_player_not_ready_holds_first_video_and_its_saved_progress(self):
        self.site.readiness_failures = 50
        with self.assertRaises(browser.NeedsAttention):
            self.run_tasks()
        self.assertEqual(set(self.site.opened), {self.tasks[0].uid})
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)
        self.assertEqual(self.worker.store.load().tasks[0].progress, 86)
        self.assertFalse(self.tasks[0].done)

    def test_relogin_recalculates_speed_for_restored_tail(self):
        self.site.duration = 400
        self.site.progress = self.tasks[0].progress = 20
        self.site.relogin = True
        self.site.stop_when_played = 2
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertTrue(self.site.logged_in_again)
        self.assertIn(4, self.site.speed_changes)
        self.assertEqual(self.site.rate, 2)
        self.assertEqual(self.site.play_rates[-1], 2)
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)
        self.assertEqual(set(self.site.opened), {self.tasks[0].uid})

    def test_resuming_a_four_times_tail_applies_two_times_speed_before_play(self):
        self.site.duration = 400
        self.site.position = 399
        self.site.rate = 4.0
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertEqual(self.site.play_rates, [2.0])
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_short_video_already_ended_replays_at_two_times_speed(self):
        self.site.duration = self.site.position = 1
        self.site.rate = 4.0
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertEqual(self.site.replay_rates, [2.0])
        self.assertFalse(self.tasks[0].done)
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_hidden_same_resource_with_missing_metadata_waits_then_resumes_tail_at_two_times_speed(self):
        self.site.duration = 400
        self.site.progress = self.tasks[0].progress = 20
        self.site.hidden_window = (101, 104)
        self.site.stop_when_played = 2
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertEqual(self.site.navigations, [ENTRY_URL])
        self.assertEqual(self.site.opened, [self.tasks[0].uid])
        self.assertIn(4, self.site.speed_changes)
        self.assertEqual(self.site.rate, 2)
        self.assertEqual(self.site.play_rates[-1], 2)
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_hidden_different_resource_still_stops(self):
        self.site.hidden_window = (101, 104)
        self.site.hidden_url = self.tasks[1].url
        self.site.stop_when_played = 2
        with self.assertRaises(browser.ResourceMismatch):
            self.run_tasks()
        self.assertEqual(self.site.opened, [self.tasks[0].uid])
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_video_element_can_disappear_while_waiting_for_delayed_eof_progress(self):
        self.site.duration = self.site.position = 1
        self.site.rate = 4.0
        self.site.media_gap = (101, 111)
        self.site.progress_ready_at = 111
        self.run_tasks(count=1)
        self.assertTrue(self.site.verified)
        self.assertTrue(self.tasks[0].done)
        self.assertEqual(self.site.opened, [self.tasks[0].uid])
        self.assertFalse(self.site.replay_rates)

    def test_four_times_eof_gives_late_platform_progress_time_to_arrive(self):
        self.site.duration = self.site.position = 1
        self.site.rate = 4.0
        self.site.progress_ready_at = 146
        self.run_tasks(count=1)
        self.assertGreaterEqual(self.clock[0], 146)
        self.assertTrue(self.site.verified)
        self.assertTrue(self.tasks[0].done)
        self.assertFalse(self.site.replay_rates)

    def test_background_longer_than_playback_timeout_resumes_without_recovery(self):
        self.site.duration = 400
        self.site.progress = self.tasks[0].progress = 20
        self.site.hidden_window = (101, 205)
        self.site.stop_when_played = 2
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertGreaterEqual(self.clock[0], 205)
        self.assertEqual(self.site.navigations, [ENTRY_URL])
        self.assertEqual(self.site.opened, [self.tasks[0].uid])
        self.assertEqual(self.site.play_rates[-1], 2)
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def prepare_midplay_reset(self):
        self.site.duration = 400
        self.site.progress = self.tasks[0].progress = 20
        self.site.stop_when_played = 2
        self.site.stop_at = 112
        self.site.advance_media = True
        self.site.reset_rate_at = 105

    def test_four_times_player_reset_to_one_times_is_corrected_to_two_times(self):
        self.prepare_midplay_reset()
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertEqual(set(self.site.reset_rate_samples), {105, 106})
        self.assertEqual(self.site.speed_changes, [4, 2])
        self.assertEqual(self.site.rate, 2)
        self.assertEqual(self.site.navigations, [ENTRY_URL])
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_player_that_repeatedly_refuses_two_times_is_not_reopened(self):
        self.prepare_midplay_reset()
        self.site.stop_at = 128
        set_speed = self.site.set_speed

        def capped_speed(rate, experimental):
            applied = set_speed(rate, experimental)
            if rate == 2:
                self.site.rate = 1
                return 1
            return applied

        self.site.set_speed = capped_speed
        with self.assertRaises(browser.Stopped):
            self.run_tasks()
        self.assertEqual(self.site.speed_changes, [4, 2, 2])
        self.assertEqual(self.site.opened, [self.tasks[0].uid])
        self.assertEqual(self.site.navigations, [ENTRY_URL])
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_explicit_one_times_speed_is_not_automatically_increased(self):
        self.prepare_midplay_reset()
        with self.assertRaises(browser.Stopped):
            self.run_tasks(rate=1)
        self.assertGreater(len(self.site.reset_rate_samples), 2)
        self.assertEqual(self.site.speed_changes, [1])
        self.assertEqual(self.site.rate, 1)
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_different_stable_account_cannot_resume_an_existing_checkpoint(self):
        self.worker.queue.account_key = 'uid:fixture-original-account'
        self.site.account_id = 'uid:fixture-different-account'
        with self.assertRaises(browser.NeedsAttention):
            self.run_tasks()
        self.assertEqual(self.worker.queue.account_key, 'uid:fixture-original-account')
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)
        self.assertFalse(self.site.opened)
        self.assertFalse(self.site.play_rates)

    def test_adapter_waits_for_late_dom_metadata_on_the_known_resource(self):
        task = self.tasks[0]
        adapter = object.__new__(browser.SiteAdapter)
        adapter.page = SimpleNamespace(url=task.url)
        valid = Observation(title=task.title, course=task.course, has_video=True, duration=20, progress=86)
        frames = iter([Observation(), Observation(title=task.title), valid])
        adapter.observe = lambda: next(frames)
        adapter.wait = self.site.wait
        adapter.checkpoint = self.site.checkpoint
        adapter.emit = lambda _: None
        with patch('compatibility.xiaoya_improvements.time.monotonic', side_effect=lambda: self.clock[0]):
            self.assertEqual(adapter.wait_video(task, seconds=3), valid)


if __name__ == '__main__':
    unittest.main()
