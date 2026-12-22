"""Per-resource continuous timing for PPTs without a percentage indicator."""
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from playwright.sync_api import sync_playwright
from compatibility import test_support as s
from compatibility.xiaoya_improvements import reading_feedback, required_reading_seconds, insufficient_time

ENTRY = s.models.ENTRY_URL


class TimedReadingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.worker = s.worker.Worker(Path(self.directory.name))
        self.clock, self.actions = [100.0], []
        clock, actions, worker = self.clock, self.actions, self.worker
        class Site:
            page = types.SimpleNamespace(url=ENTRY)
            task = None
            generation = 1
            feedback = ''
            hidden_interval = None
            reload_at = None
            force_insufficient = False
            def checkpoint(self):
                if clock[0] >= 400 or worker.stop_event.is_set(): raise s.browser_adapter.Stopped()
            def open_task(self, task):
                self.task, self.started, self.done = task, clock[0], False
                self.page.url = task.url
                actions.append(('open', task.title, clock[0]))
                return self.observe()
            def visibility(self):
                if self.hidden_interval and self.hidden_interval[0] <= clock[0] < self.hidden_interval[1]:
                    self.started = clock[0]
                    return 'hidden'
                return 'visible'
            def observe(self):
                return s.models.Observation(title=self.task.title, course=self.task.course, progress=None,
                    completed=self.done, complete_evidence='平台✅' if self.done else '', visibility=self.visibility())
            def checked_resource(self, task): return self.observe()
            def reading_status(self): return '点我完成任务'
            def reading_session(self):
                if self.reload_at and clock[0] >= self.reload_at:
                    self.generation += 1
                    self.started = clock[0]
                    self.reload_at = None
                return str(self.generation)
            def prepare_reading(self): actions.append(('preview', self.task.title, clock[0])); return True
            def is_login(self): return False
            def completion_available(self): return True
            def confirm_completion(self):
                actions.append(('click', self.task.title, clock[0]))
                elapsed = clock[0] - self.started
                required = self.requirements[self.task.title]
                if elapsed < required or self.force_insufficient:
                    self.feedback = ('已学习%g秒，连续观看时间未达要求，至少观看%g秒。刷新或离开页面将会重置任务计时。'
                                     % (elapsed, required))
                else:
                    self.done, self.feedback = True, ''
                return True
            def completion_feedback(self):
                text, self.feedback = self.feedback, ''
                return text
            def verify_finished(self, task, samples):
                if not s.models.completion_confirmed(task, samples): raise AssertionError('Missing checkmarks')
                actions.append(('verified', task.title, clock[0]))
                return '平台✅复核通过'
            def navigate(self, url):
                actions.append(('navigate', url, clock[0]))
                self.page.url = url
            def wait(self, seconds): clock[0] += seconds
            def account_key(self): return 'synthetic-account'
        self.site = Site()
        self.site.requirements = {'课件A.pptx':7, '课件B.pptx':13}
        self.tasks = [s.models.Task(title=name, course='课程', kind='自主观看', url=ENTRY+'/12/resource/_/'+str(i))
                      for i, name in enumerate(self.site.requirements, 1)]
        self.worker.queue.tasks = self.tasks
        self.worker.adapter = self.site
        self.worker.ensure_browser = lambda: self.site
        self.timer = patch.object(s.worker.time, 'monotonic', side_effect=lambda: self.clock[0])
        self.timer.start()
        self.addCleanup(self.timer.stop)

    def test_each_ppt_uses_its_own_requirement_without_refresh_during_wait(self):
        self.worker.handle('run', ([t.uid for t in self.tasks], 4, False, False))
        self.assertTrue(all(t.done for t in self.tasks))
        for task in self.tasks:
            clicks = [at for action, title, at in self.actions if action == 'click' and title == task.title]
            started = next(at for action, title, at in self.actions if action == 'open' and title == task.title)
            self.assertGreaterEqual(len(clicks), 2)
            self.assertLess(clicks[0]-started, self.site.requirements[task.title])
            self.assertGreaterEqual(clicks[-1]-started, self.site.requirements[task.title])
            verified = next(at for action, title, at in self.actions if action == 'verified' and title == task.title)
            self.assertFalse(any(action == 'navigate' and started < at < verified for action, _, at in self.actions))
        first_done = next(i for i, (action, title, at) in enumerate(self.actions) if action == 'verified' and title == self.tasks[0].title)
        second_open = next(i for i, (action, title, at) in enumerate(self.actions) if action == 'open' and title == self.tasks[1].title)
        self.assertLess(first_done, second_open)

    def test_hidden_page_starts_a_new_continuous_wait(self):
        self.site.hidden_interval = (104, 108)
        self.worker.study(self.tasks[0], 4, False, False)
        verified = next(at for action, _, at in self.actions if action == 'verified')
        self.assertGreaterEqual(verified, 108 + self.site.requirements[self.tasks[0].title])

    def test_reload_starts_a_new_continuous_wait(self):
        self.site.reload_at = 105
        self.worker.study(self.tasks[0], 4, False, False)
        verified = next(at for action, _, at in self.actions if action == 'verified')
        self.assertGreaterEqual(verified, 105 + self.site.requirements[self.tasks[0].title])

    def test_expired_local_timer_does_not_advance_without_platform_checkmark(self):
        self.site.force_insufficient = True
        with self.assertRaises(s.browser_adapter.Stopped): self.worker.study(self.tasks[0], 4, False, False)
        self.assertFalse(any(t.done for t in self.tasks))
        self.assertEqual(sum(action == 'open' for action, _, _ in self.actions), 1)

    def test_screenshot_feedback_uses_studied_seconds_and_resource_minimum(self):
        text = '已学习 5 秒，连续观看时间未达要求，至少观看 2\n分钟\n刷新或离开页面将会重置任务计时。'
        policy = reading_feedback(text)
        self.assertTrue(insufficient_time(text))
        self.assertEqual(policy, {'required':120,'studied':5,'remaining':115,'resets':True})
        other = reading_feedback('已学习 12 秒，连续观看时间未达要求，至少观看 5 分钟')
        self.assertEqual(other['required'], 300)
        self.assertEqual(other['remaining'], 288)

    def test_multiple_units_and_missing_duration(self):
        self.assertEqual(required_reading_seconds('至少观看1分钟30秒'), 90)
        self.assertEqual(reading_feedback('观看时间不足，还需观看1分钟20秒')['remaining'], 80)
        self.assertIsNone(reading_feedback('观看时间不足，请继续学习')['required'])
        self.assertIsNone(required_reading_seconds('当前课件没有进度条'))


class PptBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='msedge', headless=True)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
    def setUp(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        self.page = context.new_page()
        url = ENTRY + '/12/resource/_/34'
        self.task = s.models.Task(title='第八章 发展全过程人民民主.pptx', course='课程', kind='自主观看', url=url)
        html = '''<div class="group-resource-header"><span class="header-file" title="第八章 发展全过程人民民主.pptx"></span>
        <span class="header-title-path" title="课程">课程</span>
        <div class="ta_icon_btn" onclick="finish()"><div class="btn_content"><i class="xy_btn_task_normal"></i>点我完成任务</div></div></div>
        <div class="ant-result"><div class="ant-result-title">文件预览确认</div><div>第八章 发展全过程人民民主.pptx</div>
        <button onclick="window.previewConfirmed=true;this.parentElement.style.display='none'">确定</button></div>
        <script>window.studied=5;window.minimum=2;
        function finish() {
          if(window.studied>=window.minimum*60) {
            document.querySelector('.btn_content').innerHTML='<i class="xy_btn_task_finish"></i>已完成'; return;
          }
          const d=document.createElement('div');d.setAttribute('role','dialog');d.className='ant-modal';
          d.innerHTML='提示<p>已学习 '+window.studied+' 秒，连续观看时间未达要求，至少观看 '+window.minimum+
            ' 分钟</p><p>刷新或离开页面将会重置任务计时。</p><button onclick="this.parentElement.remove()">知道了</button>';
          document.body.appendChild(d);
        }</script>'''
        context.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html))
        self.site = s.browser_adapter.SiteAdapter(context, self.page, threading.Event(), lambda message: None)
        self.site.open_task(self.task)

    def test_screenshot_popup_and_preview_confirmation_preserve_resource_session(self):
        before = self.site.reading_session()
        self.assertIsNone(self.site.observe().progress)
        self.site.confirm_completion()
        feedback = self.site.completion_feedback()
        self.assertEqual(reading_feedback(feedback)['remaining'], 115)
        self.assertEqual(self.page.get_by_role('dialog').count(), 0)
        self.assertTrue(self.site.prepare_reading())
        self.assertFalse(self.site.prepare_reading())
        self.assertTrue(self.page.evaluate('window.previewConfirmed'))
        self.assertEqual(self.site.reading_session(), before)
        self.assertEqual(self.page.url, self.task.url)
        self.page.evaluate('window.minimum=7')
        self.site.confirm_completion()
        self.assertEqual(reading_feedback(self.site.completion_feedback())['required'], 420)

    def test_completed_continuous_ppt_verifies_without_reloading(self):
        self.page.evaluate('window.studied=120')
        self.site.confirm_completion()
        obs = self.site.observe()
        self.assertTrue(obs.completed)
        self.site._continuous_reading_task = self.task.uid
        self.site.navigate = Mock(side_effect=AssertionError('Continuous PPT must not refresh'))
        self.assertIn('当前页连续复核', self.site.verify_finished(self.task, [obs, obs]))
        self.site.navigate.assert_not_called()


if __name__ == '__main__': unittest.main(verbosity=2)
