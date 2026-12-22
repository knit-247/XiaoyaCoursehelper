"""Regression checks for real tab navigation and evidence-driven documents."""
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from playwright.sync_api import sync_playwright
from compatibility import test_support as s
from compatibility.xiaoya_improvements import required_reading_seconds
from compatibility.prepare_source import prepare
from compatibility.xiaoya_improvements import VERSION

ENTRY = s.models.ENTRY_URL
RESOURCE = ENTRY + '/12/resource/_/34'


class ResourceBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='msedge', headless=True)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
    def setUp(self):
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.messages = []
        self.task = s.models.Task(title='实验参考书.pdf', course='合成课程', kind='自主观看', progress=0)
        self.completed = False
        self.wrong_course = False
        self.count = 0
        def route(req):
            if req.request.url == ENTRY:
                html = '''<div id="tasks"><div class="gutter-row"><div class="ta_cardheader"></div>
                <a class="group-resource-link" target="_blank" href="''' + RESOURCE + '''">实验参考书.pdf</a>
                <a class="group_link" title="合成课程">合成课程</a>
                <div class="ta_taskType"><span class="ant-tag">自主观看</span></div>
                <div class="xy_taskCard_bottom"><span></span></div></div></div>'''
            elif req.request.url.startswith(RESOURCE):
                self.count += 1
                course = '其他课程' if self.wrong_course else '合成课程'
                icon = 'xy_btn_task_finish' if self.completed else 'xy_btn_task_normal'
                html = f'''<div class="group-resource-header"><span class="header-file">实验参考书.pdf</span>
                <span class="header-title-path">{course}</span><span class="progress_container">已观看：42%</span>
                <div class="btn_content"><i class="{icon}"></i>任务</div></div>'''
            else:
                req.abort()
                return
            req.fulfill(status=200, content_type='text/html; charset=utf-8', body=html)
        self.context.route('**/*', route)
        self.page.goto(ENTRY)
        self.site = s.browser_adapter.SiteAdapter(self.context, self.page, threading.Event(), self.messages.append)
        self.site.open_tasks = lambda complete_scope=False: self.page.locator('#tasks')

    def test_reading_queue_reads_only_self_viewing_cards(self):
        self.page.locator('#tasks').evaluate('''el => el.insertAdjacentHTML('beforeend',
            '<div class="gutter-row"><div class="ta_cardheader"></div>'+
            '<a class="group-resource-link">实验报告.pdf</a><a class="group_link" title="合成课程">课程</a>'+
            '<div class="ta_taskType"><span class="ant-tag">作业</span></div>'+
            '<div class="xy_taskCard_bottom"><span></span></div></div>')''')
        tasks = self.site.read_tasks()
        self.assertEqual([(t.title, t.kind) for t in tasks], [('实验参考书.pdf', '自主观看')])

    def test_popup_text_only_headers_and_nonzero_start_progress(self):
        existing = self.context.new_page()
        obs = self.site.open_task(self.task)
        self.assertIsNot(self.site.page, self.page)
        self.assertIsNot(self.site.page, existing)
        self.assertEqual(self.task.url, RESOURCE)
        self.assertEqual(obs.progress, 42)
        self.assertEqual(self.task.progress, 42)
        self.assertFalse(self.task.done)
        self.assertTrue(any('42%' in message and '起始核实' in message for message in self.messages))

    def test_same_resource_name_in_wrong_course_is_never_accepted(self):
        self.wrong_course = True
        self.site._identity_wait_seconds = 0
        with self.assertRaises(s.browser_adapter.ResourceMismatch): self.site.open_task(self.task)
        self.assertEqual(self.task.url, '')
        self.assertFalse(self.task.done)

    def test_nonvideo_done_is_refreshed_without_waiting_for_video(self):
        self.completed = True
        obs = self.site.open_task(self.task)
        self.site.wait_video = Mock(side_effect=AssertionError('Document must not wait for a video'))
        evidence = self.site.verify_finished(self.task, [obs, obs])
        self.assertIn('刷新后确认', evidence)
        self.assertGreaterEqual(self.count, 2)
        self.site.wait_video.assert_not_called()

    def test_four_times_uses_actual_player_rate_without_checkbox(self):
        self.page.set_content('<div class="ali_player_wrapper"><video></video></div>')
        self.assertEqual(self.site.set_speed(4, False), 4)
        self.assertEqual(self.page.locator('video').evaluate('(v)=>v.playbackRate'), 4)

    def test_video_start_checks_nonzero_percentage_and_actual_position_without_seeking(self):
        self.page.goto(RESOURCE)
        self.page.set_content('''<div class="group-resource-header"><span class="header-file" title="视频.mp4"></span>
            <span class="header-title-path" title="合成课程"></span><span class="progress_container">已观看：42%</span></div>
            <div class="ali_player_wrapper"><video></video></div>
            <script>const v=document.querySelector('video');
            Object.defineProperty(v,'duration',{value:100});
            Object.defineProperty(v,'currentTime',{value:37,writable:true});</script>''')
        task = s.models.Task(title='视频.mp4', course='合成课程', kind='自主观看', url=RESOURCE, progress=0)
        obs = self.site.wait_video(task)
        self.assertEqual((obs.progress, obs.current, obs.duration), (42, 37, 100))
        self.assertEqual(task.progress, 42)
        self.assertEqual(self.page.locator('video').evaluate('(v)=>v.currentTime'), 37)
        self.assertTrue(any('42%' in msg and '37/100秒' in msg for msg in self.messages))


class ReadingFlowTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.worker = s.worker.Worker(Path(self.temporary.name))
        self.clock = [100.0]
        self.actions = []
        self.tasks = [s.models.Task(title=name, course='课程', kind='自主观看', url=RESOURCE.replace('/34', '/' + str(i)))
                      for i, name in enumerate(['课件.pptx', '参考书.pdf', '自主观看实验报告.docx'], 1)]
        worker, clock, actions = self.worker, self.clock, self.actions
        class Site:
            page = types.SimpleNamespace(url=ENTRY)
            visible = True
            fail_refresh = False
            force_no_completion = False
            def checkpoint(self):
                if worker.stop_event.is_set(): raise s.browser_adapter.Stopped()
            def open_task(self, task):
                self.task, self.start = task, clock[0]
                self.page.url = task.url
                actions.append(('open', task.uid, clock[0]))
                return self.observe()
            def observe(self):
                done = clock[0] - self.start >= 6 and not self.force_no_completion
                return s.models.Observation(title=self.task.title, course=self.task.course,
                    progress=42, completed=done, complete_evidence='平台完成图标：xy_btn_task_finish' if done else '',
                    visibility='visible' if self.visible else 'hidden')
            def checked_resource(self, task):
                if getattr(self, 'bad_reads', 0):
                    self.bad_reads -= 1
                    raise s.browser_adapter.NeedsAttention('合成页面读取失败')
                return self.observe()
            def reading_status(self): return '需观看至少5秒'
            def prepare_reading(self): return False
            def reading_session(self): return 'synthetic-session'
            def completion_available(self): return True
            def completion_feedback(self): return ''
            def is_login(self): return False
            def navigate(self, url): self.page.url = url; actions.append(('navigate', url, clock[0]))
            def account_key(self): return 'account'
            def verify_finished(self, task, samples):
                if not s.models.completion_confirmed(task, samples) or self.fail_refresh:
                    raise s.browser_adapter.NeedsAttention('刷新后未完成')
                actions.append(('verified', task.uid, clock[0]))
                return '刷新后平台✅证据'
            def wait(self, seconds):
                clock[0] += seconds
                if clock[0] >= 180: worker.stop_event.set()
            def confirm_completion(self): actions.append(('confirm', self.task.uid, clock[0])); return True
            def pause(self): pass
        self.site = Site()
        self.worker.adapter = self.site
        self.worker.ensure_browser = lambda: self.site
        self.worker.queue.tasks = self.tasks
        self.timer = patch.object(s.worker.time, 'monotonic', side_effect=lambda: self.clock[0])
        self.timer.start()
        self.addCleanup(self.timer.stop)

    def test_all_self_viewing_types_and_only_self_viewing_are_eligible(self):
        for task in self.tasks: self.assertTrue(task.playable)
        for kind in ['作业', '测验', '课堂练习']:
            self.assertFalse(s.models.Task(title='实验报告.pdf', course='课程', kind=kind).playable)
        self.tasks[0].ambiguous = True
        self.assertFalse(self.tasks[0].playable)

    def test_read_removes_old_out_of_scope_queue_rows_but_keeps_viewing_order(self):
        self.worker.queue.tasks.append(s.models.Task(title='旧作业', course='课程', kind='作业'))
        expected = [t.uid for t in self.tasks if t.kind == '自主观看']
        self.site.read_tasks = lambda: [self.tasks[0]]
        self.worker.handle('read', None)
        self.assertEqual([t.uid for t in self.worker.queue.tasks], expected)

    def test_three_document_types_wait_for_checkmark_before_next(self):
        self.worker.handle('run', ([t.uid for t in self.tasks], 4, False, False))
        self.assertTrue(all(t.done for t in self.tasks))
        for task in self.tasks:
            opened = next(t for action, uid, t in self.actions if action == 'open' and uid == task.uid)
            verified = next(t for action, uid, t in self.actions if action == 'verified' and uid == task.uid)
            self.assertGreaterEqual(verified - opened, 7)
        self.assertEqual(self.worker.queue.current_id, '')

    def test_required_time_does_not_replace_platform_evidence(self):
        self.site.force_no_completion = True
        with self.assertRaises(s.browser_adapter.Stopped): self.worker.study(self.tasks[0], 4, False, False)
        self.assertTrue(any(action == 'confirm' for action, _, _ in self.actions))
        self.assertFalse(any(t.done for t in self.tasks))
        self.assertEqual(self.worker.queue.current_id, self.tasks[0].uid)

    def test_time_insufficient_feedback_keeps_current_item_and_waits_reported_remaining_time(self):
        self.site.force_no_completion = True
        self.site.completion_feedback = lambda: ('观看时间不足，还需观看2分钟'
            if any(action == 'confirm' for action, _, _ in self.actions) else '')
        with self.assertRaises(s.browser_adapter.Stopped): self.worker.study(self.tasks[0], 4, False, False)
        self.assertEqual(sum(action == 'confirm' for action, _, _ in self.actions), 1)
        self.assertFalse(any(t.done for t in self.tasks))
        self.assertEqual(sum(action == 'open' for action, _, _ in self.actions), 1)

    def test_refresh_failure_keeps_current_document_and_does_not_open_next(self):
        self.site.fail_refresh = True
        with self.assertRaises(s.browser_adapter.NeedsAttention):
            self.worker.handle('run', ([t.uid for t in self.tasks], 4, False, False))
        self.assertFalse(any(t.done for t in self.tasks))
        self.assertEqual(sum(a == 'open' for a, _, _ in self.actions), 1)

    def test_hidden_document_does_not_use_timer_or_advance(self):
        self.site.visible = False
        with self.assertRaises(s.browser_adapter.Stopped): self.worker.study(self.tasks[0], 4, False, False)
        self.assertFalse(self.tasks[0].done)
        self.assertFalse(any(a == 'confirm' for a, _, _ in self.actions))

    def test_preview_does_not_mark_documents_complete(self):
        self.worker.study(self.tasks[0], 4, False, True)
        self.assertFalse(self.tasks[0].done)
        self.assertFalse(any(a == 'verified' for a, _, _ in self.actions))

    def test_heartbeat_recovers_same_document(self):
        self.site.bad_reads = 3
        self.worker.study(self.tasks[0], 4, False, False)
        self.assertTrue(self.tasks[0].done)
        self.assertEqual([uid for a, uid, _ in self.actions if a == 'open'], [self.tasks[0].uid] * 2)

    def test_required_time_parser_does_not_read_existing_percentage_as_seconds(self):
        self.assertEqual(required_reading_seconds('至少阅读3分钟'), 180)
        self.assertEqual(required_reading_seconds('需观看至少5秒'), 5)
        self.assertIsNone(required_reading_seconds('已观看42% 当前10秒'))

    def test_four_times_ui_does_not_require_experimental_checkbox(self):
        app = object.__new__(s.app_namespace['App'])
        app.rate, app.experimental, app.send = Mock(), Mock(), Mock()
        app.rate.get.return_value, app.experimental.get.return_value = '4', False
        app.start_selected(ids=['task'])
        app.send.assert_called_once_with('run', (['task'], 4.0, False, False))

    def test_source_bridge_upgrades_previously_imported_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ['worker.py', 'browser_adapter.py', 'login.py', 'credentials.py']:
                (root / name).write_text('# synthetic module\n', encoding='utf-8')
            (root / 'models.py').write_text("VERSION = '0.2.1-fix1'\n", encoding='utf-8')
            source = '# Xiaoya compatibility bridge\n# existing bridge is preserved\n'
            (root / 'app.py').write_text(source, encoding='utf-8')
            prepare(root)
            self.assertEqual((root / 'app.py').read_text(encoding='utf-8'), source)
            self.assertIn(VERSION, (root / 'models.py').read_text(encoding='utf-8'))
            self.assertIn(VERSION, (root / 'compatibility/xiaoya_improvements.py').read_text(encoding='utf-8'))


if __name__ == '__main__': unittest.main(verbosity=2)

