"""Video EOF is not task completion; retry through normal playback only."""
import base64
import io
import tempfile
import threading
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from compatibility import test_support as s

ENTRY = s.models.ENTRY_URL
RESOURCE = ENTRY + '/12/resource/_/34'


class VideoRetryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.worker = s.worker.Worker(Path(self.directory.name))
        self.clock, self.actions = [100.0], []
        worker, clock, actions = self.worker, self.clock, self.actions
        class Site:
            page = types.SimpleNamespace(url=ENTRY)
            mode = 'replay'
            duration = 20
            fail_read_once = False
            wrong_resource = False
            replay_success = True
            force_icon = False
            tail_progress = 79.64
            def checkpoint(self):
                if worker.stop_event.is_set() or clock[0] >= 2000: raise s.browser_adapter.Stopped()
            def account_key(self): return 'synthetic-video-account'
            def open_task(self, task):
                self.task, self.position, self.progress = task, 0., 0.
                self.paused, self.done, self.rate, self.round = True, False, 1., 1
                self.tick, self.ended_at = clock[0], None
                self.page.url = task.url
                actions.append(('open', task.uid, clock[0]))
            def observe(self):
                if self.fail_read_once and clock[0] >= 102:
                    self.fail_read_once = False
                    raise s.browser_adapter.NeedsAttention('合成页面暂时断连')
                if not self.paused: self.position = min(self.duration, self.position + (clock[0]-self.tick)*self.rate)
                self.tick = clock[0]
                ended = self.position >= self.duration
                if self.mode == 'stream': self.progress = self.position / self.duration * 100
                if ended:
                    self.paused = True
                    if self.ended_at is None: self.ended_at = clock[0]
                    self.progress = (100 if (self.mode == 'stream' or self.mode == 'replay' and self.round >= 2
                                     or self.mode == 'late' and clock[0]-self.ended_at >= 15) else self.tail_progress)
                if self.wrong_resource and clock[0] >= 102: self.page.url = RESOURCE.replace('/34', '/999')
                return s.models.Observation(title=self.task.title, course=self.task.course,
                    has_video=True, duration=self.duration, current=self.position, paused=self.paused,
                    ended=ended, rate=self.rate, progress=self.progress, completed=self.done or self.force_icon,
                    complete_evidence='平台完成图标✅' if self.done or self.force_icon else '')
            def wait_video(self, task): return self.observe()
            def is_login(self): return False
            def play(self): self.paused=False; self.tick=clock[0]; actions.append(('play', self.task.uid, clock[0]))
            def pause(self): self.paused=True; actions.append(('pause', self.task.uid, clock[0]))
            def set_speed(self, rate, experimental):
                self.rate=rate; actions.append(('speed', rate, clock[0])); return rate
            def replay_video(self, task):
                actions.append(('replay', task.uid, clock[0]))
                if not self.replay_success: return False
                self.round += 1
                self.position, self.paused, self.ended_at, self.tick = 0., False, None, clock[0]
                return True
            def confirm_completion(self):
                actions.append(('confirm', self.progress, clock[0]))
                if self.progress >= 100: self.done=True
                return True
            def completion_feedback(self): return ''
            def verify_finished(self, task, samples):
                assert all(o.progress >= 100 for o in samples)
                assert s.models.completion_confirmed(task, samples)
                actions.append(('verified', task.uid, clock[0]))
                return '平台100%且✅已复核'
            def navigate(self, url): self.page.url=url; actions.append(('navigate', url, clock[0]))
            def recover(self, task):
                self.page.url=task.url;self.tick=clock[0]
                actions.append(('recover', task.uid, clock[0]))
            def wait(self, seconds): clock[0] += seconds
        self.site = Site()
        self.tasks = [s.models.Task(title='视频%d.mp4' % n, course='课程', kind='自主观看',
                                   url=RESOURCE.replace('/34', '/%d' % n)) for n in (1, 2)]
        self.worker.queue.tasks = self.tasks
        self.worker.adapter = self.site
        self.worker.ensure_browser = lambda: self.site
        self.timer = patch.object(s.worker.time, 'monotonic', side_effect=lambda: self.clock[0])
        self.timer.start()
        self.addCleanup(self.timer.stop)

    def run_tasks(self, count=1, speed=4, preview=False):
        return self.worker.handle('run', ([t.uid for t in self.tasks[:count]], speed, False, preview))

    def test_short_video_uses_two_times_then_replays_until_platform_progress_completes(self):
        self.run_tasks()
        self.assertTrue(self.tasks[0].done)
        self.assertEqual([value for action, value, _ in self.actions if action == 'speed'], [2, 2])
        self.assertEqual(sum(action == 'replay' for action, _, _ in self.actions), 1)
        self.assertTrue(all(value == 100 for action, value, _ in self.actions if action == 'confirm'))
        self.assertEqual(sum(action == 'open' for action, _, _ in self.actions), 1)

    def test_delayed_platform_update_finishes_without_unnecessary_replay(self):
        self.site.mode = 'late'
        self.run_tasks()
        self.assertTrue(self.tasks[0].done)
        self.assertFalse(any(action == 'replay' for action, _, _ in self.actions))
        confirm_at = next(at for action, _, at in self.actions if action == 'confirm')
        self.assertGreaterEqual(confirm_at, self.site.ended_at + 15)

    def test_replay_limit_holds_first_task_and_never_opens_next(self):
        self.site.mode = 'stuck'
        with self.assertRaises(s.browser_adapter.VideoProgressHold): self.run_tasks(count=2)
        self.assertEqual(sum(action == 'replay' for action, _, _ in self.actions), 2)
        self.assertEqual(sum(action == 'open' for action, _, _ in self.actions), 1)
        self.assertFalse(any(action == 'recover' for action, _, _ in self.actions))
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)
        self.assertEqual(self.tasks[0].progress, 79.64)
        self.assertFalse(any(t.done for t in self.tasks))

    def test_complete_icon_without_full_platform_progress_does_not_advance(self):
        self.site.mode, self.site.force_icon = 'stuck', True
        # A paused completed-icon fixture can already be at EOF.
        original = self.site.open_task
        def open_at_end(task): original(task); self.site.position=self.site.duration
        self.site.open_task = open_at_end
        with self.assertRaises(s.browser_adapter.VideoProgressHold): self.run_tasks()
        self.assertFalse(self.tasks[0].done)
        self.assertFalse(any(action == 'confirm' for action, _, _ in self.actions))

    def test_ninety_nine_point_five_is_not_full_progress(self):
        self.site.mode, self.site.tail_progress = 'stuck', 99.5
        with self.assertRaises(s.browser_adapter.VideoProgressHold): self.run_tasks()
        self.assertFalse(any(action == 'confirm' for action, _, _ in self.actions))

    def test_next_video_starts_only_after_first_platform_progress_and_checkmark_verified(self):
        self.run_tasks(count=2)
        self.assertTrue(all(t.done for t in self.tasks))
        first = next(i for i, a in enumerate(self.actions) if a[:2] == ('verified', self.tasks[0].uid))
        second = next(i for i, a in enumerate(self.actions) if a[:2] == ('open', self.tasks[1].uid))
        self.assertLess(first, second)
        self.assertEqual(sum(action == 'replay' for action, _, _ in self.actions), 2)

    def test_replay_start_failure_does_not_enter_an_unbounded_recovery_loop(self):
        self.site.replay_success=False
        with self.assertRaises(s.browser_adapter.VideoProgressHold): self.run_tasks()
        self.assertEqual(sum(action == 'replay' for action, _, _ in self.actions), 1)
        self.assertFalse(any(action == 'recover' for action, _, _ in self.actions))

    def test_wrong_resource_never_replays_or_recovers_another_task(self):
        self.site.wrong_resource=True
        with self.assertRaises(s.browser_adapter.ResourceMismatch): self.run_tasks()
        self.assertFalse(any(action in ('replay','recover') for action, _, _ in self.actions))

    def test_temporary_read_failure_recovers_same_task(self):
        self.site.mode, self.site.fail_read_once = 'stream', True
        self.run_tasks()
        self.assertTrue(self.tasks[0].done)
        self.assertEqual(sum(action == 'recover' for action, _, _ in self.actions), 1)

    def test_short_preview_ends_without_confirming_or_replaying(self):
        self.site.duration=5
        self.run_tasks(preview=True)
        self.assertFalse(self.tasks[0].done)
        self.assertFalse(any(action in ('replay','confirm') for action, _, _ in self.actions))

    def test_long_video_keeps_requested_speed_when_platform_progress_advances(self):
        self.site.duration, self.site.mode = 400, 'stream'
        self.run_tasks()
        self.assertTrue(self.tasks[0].done)
        self.assertEqual([value for action, value, _ in self.actions if action == 'speed'], [4])

    def test_resuming_near_end_uses_live_remaining_position_for_speed_protection(self):
        self.site.duration, self.site.mode = 400, 'stream'
        original = self.site.open_task
        def near_end(task): original(task); self.site.position = 390
        self.site.open_task = near_end
        self.run_tasks()
        self.assertTrue(self.tasks[0].done)
        self.assertEqual([value for action, value, _ in self.actions if action == 'speed'], [2])

    def test_playing_progress_is_saved_periodically_before_end(self):
        self.site.duration, self.site.mode = 400, 'stream'
        original = self.site.wait
        def stop_during_play(seconds):
            original(seconds)
            if self.clock[0] >= 125: self.worker.stop_event.set()
        self.site.wait = stop_during_play
        with self.assertRaises(s.browser_adapter.Stopped): self.run_tasks()
        saved = self.worker.store.load()
        self.assertGreater(saved.tasks[0].progress, 0)
        self.assertLess(saved.tasks[0].progress, 100)
        self.assertFalse(saved.tasks[0].done)


class NormalReplayBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='msedge', headless=True)
        data=io.BytesIO()
        with wave.open(data,'wb') as wav:
            wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(8000)
            wav.writeframes(b'\0\0' * 12000)
        cls.media='data:audio/wav;base64,'+base64.b64encode(data.getvalue()).decode('ascii')
    @classmethod
    def tearDownClass(cls): cls.browser.close(); cls.pw.stop()
    def replay(self, controls):
        context=self.browser.new_context()
        self.addCleanup(context.close)
        page=context.new_page()
        html='''<div class="group-resource-header"><span class="header-file" title="视频.mp4"></span>
        <span class="header-title-path" title="课程"></span><span class="progress_container">已观看：79.64%</span></div>
        <div class="ali_player_wrapper prism-player"><video muted src="'''+self.media+'''"></video>
        <button class="prism-big-play-btn" onclick="document.querySelector('video').play()">播放</button></div>'''
        context.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html))
        site=s.browser_adapter.SiteAdapter(context,page,threading.Event(),lambda message:None)
        task=s.models.Task(title='视频.mp4',course='课程',kind='自主观看',url=RESOURCE)
        site.open_task(task)
        page.locator('button').click()
        page.wait_for_function('document.querySelector("video").ended',timeout=6000)
        if not controls: page.locator('button').evaluate('(b)=>b.remove()')
        self.assertTrue(site.replay_video(task))
        obs=site.observe()
        self.assertFalse(obs.ended)
        self.assertFalse(obs.paused)
        self.assertEqual(obs.progress,79.64)
    def test_player_button_normally_replays_without_writing_platform_progress(self): self.replay(True)
    def test_standard_media_replay_fallback_keeps_platform_progress_untouched(self): self.replay(False)

    def test_replay_catches_playing_event_for_clip_shorter_than_dom_poll_interval(self):
        clip = io.BytesIO()
        with wave.open(clip, 'wb') as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(8000)
            wav.writeframes(b'\0\0' * 800)
        media = 'data:audio/wav;base64,' + base64.b64encode(clip.getvalue()).decode('ascii')
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        html = f'''<div class="group-resource-header"><span class="header-file" title="视频.mp4"></span>
          <span class="header-title-path" title="课程"></span><span class="progress_container">已观看：79.64%</span></div>
          <div class="ali_player_wrapper prism-player"><video muted src="{media}"></video>
          <button class="prism-big-play-btn" onclick="document.querySelector('video').play()">播放</button></div>'''
        context.route('**/*', lambda route: route.fulfill(content_type='text/html; charset=utf-8', body=html))
        site = s.browser_adapter.SiteAdapter(context, page, threading.Event(), lambda _: None)
        task = s.models.Task(title='视频.mp4', course='课程', kind='自主观看', url=RESOURCE)
        site.open_task(task)
        page.locator('button').click()
        page.wait_for_function('document.querySelector("video").ended', timeout=6000)
        self.assertTrue(site.replay_video(task))
        self.assertTrue(site.observe().ended)
        self.assertEqual(site.observe().progress, 79.64)


if __name__=='__main__': unittest.main(verbosity=2)
