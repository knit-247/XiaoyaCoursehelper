"""Account isolation and breadcrumb regressions, using synthetic data only."""
import json
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from playwright.sync_api import sync_playwright
from compatibility import test_support as s
from compatibility.xiaoya_improvements import identity_text, resource_header, save_login_settings, insufficient_time, remaining_reading_seconds

ENTRY = s.models.ENTRY_URL
RESOURCE = ENTRY + '/12/resource/_/34'


class AccountTests(unittest.TestCase):
    def test_queue_and_encrypted_credentials_stay_independent_even_for_same_task_uid(self):
        with tempfile.TemporaryDirectory() as directory:
            workers = [s.worker.Worker(Path(directory) / ('instance-%d' % n)) for n in (1, 2)]
            for n, worker in enumerate(workers, 1):
                creds = s.credentials.Credentials('offline-account-%d' % n, 'offline-secret-%d' % n, True)
                save_login_settings(worker.credentials, creds)
                task = s.models.Task(title='同名视频.mp4', course='同名课程', kind='自主观看', progress=n * 20)
                worker.queue.tasks = [task]
                worker.queue.account_key = 'account-%d' % n
                worker.queue.current_id = task.uid
                worker.publish()
                raw = (worker.data_dir / 'login.dat').read_text(encoding='utf-8')
                self.assertNotIn(creds.password, raw)
                self.assertNotIn(creds.username, raw)
            self.assertNotEqual(workers[0].data_dir, workers[1].data_dir)
            self.assertNotEqual(workers[0].data_dir / 'browser', workers[1].data_dir / 'browser')
            self.assertEqual(workers[0].queue.tasks[0].uid, workers[1].queue.tasks[0].uid)
            for n, worker in enumerate(workers, 1):
                self.assertEqual(worker.credentials.load().username, 'offline-account-%d' % n)
                loaded = worker.store.load()
                self.assertEqual(loaded.account_key, 'account-%d' % n)
                self.assertEqual(loaded.tasks[0].progress, n * 20)
            workers[0].credentials.clear()
            workers[0].queue.mark_done(workers[0].queue.tasks[0], '合成平台完成证据')
            workers[0].publish()
            workers[0].stop_event.set()
            self.assertEqual(workers[1].credentials.load().username, 'offline-account-2')
            self.assertEqual(workers[1].store.load().tasks[0].progress, 40)
            self.assertFalse(workers[1].queue.tasks[0].done)
            self.assertFalse(workers[1].stop_event.is_set())

    def test_names_compare_unicode_layout_without_changing_queue_identity(self):
        a = s.models.Task(title='资源.mp4', course='课程（2026）', kind='自主观看')
        obs = s.models.Observation(title='资源.\u200bmp4', course='课 程(2026)')
        self.assertTrue(obs.matches(a))
        self.assertFalse(s.models.Observation(title=a.title, course='其他课程').matches(a))

    def test_breadcrumb_course_is_not_first_chapter_label(self):
        task = s.models.Task(title='中国道路开创人类文明新形态.mp4', course='习近平新时代中国特色社会主义思想概论')
        fields = {'title': task.title, 'crumbs': [
            {'title': '第一章 新时代坚持和发展中国特色社会主义', 'text': '', 'href': ''},
            {'title': task.course, 'text': task.course, 'href': ENTRY + '/12'},
            {'title': '视频资源', 'text': '', 'href': ''}]}
        self.assertEqual(resource_header(fields, task, RESOURCE), (task.title, task.course))

    def test_authoritative_wrong_course_link_is_not_overridden_by_matching_chapter(self):
        task = s.models.Task(title='同名.mp4', course='原课程')
        fields = {'title': task.title, 'crumbs': [
            {'title': '其他课程', 'href': ENTRY + '/12'}, {'title': task.course, 'href': ''}]}
        self.assertEqual(resource_header(fields, task, RESOURCE)[1], '其他课程')

    def test_wrong_logged_in_account_cannot_attach_to_another_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            worker = s.worker.Worker(Path(directory))
            worker.queue.account_key = 'account-A'
            site = Mock()
            site.account_key.return_value = 'account-B'
            with self.assertRaises(s.browser_adapter.NeedsAttention): worker.check_account(site)
            self.assertEqual(worker.queue.account_key, 'account-A')

    def test_note_named_new_note_is_readable_when_tagged_self_viewing(self):
        task = s.models.Task(title='新建笔记', course='创新创业思维与训练', kind='自主观看')
        self.assertTrue(task.playable)
        self.assertTrue(s.models.Task(title='新建笔记.pdf', course=task.course, kind=task.kind).playable)

    def test_insufficient_time_is_a_wait_condition_not_completion(self):
        self.assertTrue(insufficient_time('观看时间不足，还需观看2分钟'))
        self.assertTrue(insufficient_time('尚未达到规定的学习时长'))
        self.assertEqual(remaining_reading_seconds('观看时间不足，还需观看2分钟'), 120)
        self.assertFalse(insufficient_time('已完成'))

    def playback_visibility(self, hidden):
        with tempfile.TemporaryDirectory() as directory:
            worker = s.worker.Worker(Path(directory))
            task = s.models.Task(title='视频.mp4', course='课程', kind='自主观看', url=RESOURCE)
            worker.queue.tasks = [task]
            clock, actions = [100.0], []
            class Site:
                page = types.SimpleNamespace(url=RESOURCE)
                def checkpoint(self):
                    if clock[0] >= 117: raise s.browser_adapter.Stopped()
                def open_task(self, task): pass
                def is_login(self): return False
                def observe(self):
                    visibility = 'hidden' if hidden and 105 <= clock[0] < 109 else 'visible'
                    return s.models.Observation(title=task.title, course=task.course, has_video=True,
                        current=clock[0]-100, duration=100, progress=20, paused=False,
                        visibility=visibility, focused=False)
                def wait_video(self, task): return self.observe()
                def play(self): actions.append(('play', clock[0], self.observe().visibility))
                def pause(self): actions.append(('pause', clock[0], self.observe().visibility))
                def set_speed(self, rate, experimental): return rate
                def wait(self, seconds): clock[0] += seconds
            worker.adapter = Site()
            with patch.object(s.worker.time, 'monotonic', side_effect=lambda: clock[0]):
                with self.assertRaises(s.browser_adapter.Stopped): worker.study(task, 1, False, False)
            self.assertFalse(task.done)
            return actions

    def test_unfocused_but_visible_video_is_not_paused_by_worker(self):
        actions = self.playback_visibility(False)
        self.assertFalse(any(a[0] == 'pause' for a in actions))

    def test_genuinely_hidden_video_pauses_and_resumes_when_visible(self):
        actions = self.playback_visibility(True)
        self.assertTrue(any(a[0] == 'pause' and a[2] == 'hidden' for a in actions))
        self.assertTrue(any(a[0] == 'play' and a[1] >= 109 and a[2] == 'visible' for a in actions))


class BreadcrumbBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel='msedge', headless=True)
    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
    def test_nested_breadcrumb_with_chapter_title_and_course_text_matches(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        task = s.models.Task(title='视频.mp4', course='课程（2026）', kind='自主观看', url=RESOURCE)
        html = '''<div class="group-resource-header"><span class="header-file" title="视频.mp4"></span>
        <div class="header-title-path" title="第一章"><a href="''' + ENTRY + '''/12">课程(2026)</a>
        <span title="第一章">第一章</span><span>视频资源</span></div></div>'''
        context.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html))
        page = context.new_page()
        messages = []
        site = s.browser_adapter.SiteAdapter(context, page, threading.Event(), messages.append)
        obs = site.open_task(task)
        self.assertTrue(obs.matches(task))
        self.assertEqual(obs.course, '课程(2026)')

    def test_late_course_breadcrumb_does_not_immediately_stop_a_valid_task(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        html = '''<div class="group-resource-header"><span class="header-file" title="视频.mp4"></span>
        <span class="header-title-path" title="旧课程">旧课程</span></div>
        <script>setTimeout(()=>{const c=document.querySelector('.header-title-path');
        c.title='新课程';c.innerText='新课程'},700)</script>'''
        context.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html))
        page = context.new_page()
        messages = []
        site = s.browser_adapter.SiteAdapter(context, page, threading.Event(), messages.append)
        task = s.models.Task(title='视频.mp4', course='新课程', kind='自主观看', url=RESOURCE)
        self.assertTrue(site.open_task(task).matches(task))
        self.assertTrue(any('旧课程' in m and '新课程' in m for m in messages))

    def test_reference_note_same_button_rejects_early_then_confirms_after_wait(self):
        context = self.browser.new_context()
        self.addCleanup(context.close)
        course = '创新创业思维与训练'
        html = '''<div class="group-resource-header"><span class="header-file" title="新建笔记">新建笔记</span>
        <div class="header-title-path" title="我的课程"><a href="''' + ENTRY + '''/12">''' + course + '''</a><span>参考资料</span></div>
        <div class="btn_content" onclick="finish()"><i class="xy_btn_task_normal"></i><span>点我完成任务</span></div></div>
        <p>笔记标题</p><p>内容</p><script>
        const started=performance.now();
        function finish() {if(performance.now()-started<1500) {
          const d=document.createElement('div');d.setAttribute('role','dialog');
          d.innerHTML='观看时间不足，还需观看2秒<button onclick="this.parentElement.remove()">确定</button>';
          document.body.appendChild(d);
        } else {document.querySelector('.btn_content').innerHTML='<i class="xy_btn_task_finish"></i>已完成';}}
        </script>'''
        context.route('**/*', lambda route: route.fulfill(status=200, content_type='text/html; charset=utf-8', body=html))
        page = context.new_page()
        site = s.browser_adapter.SiteAdapter(context, page, threading.Event(), lambda message: None)
        task = s.models.Task(title='新建笔记', course=course, kind='自主观看', url=RESOURCE)
        site.open_task(task)
        self.assertTrue(site.confirm_completion())
        feedback = site.completion_feedback()
        self.assertIn('观看时间不足', feedback)
        self.assertFalse(site.observe().completed)
        self.assertEqual(page.get_by_role('dialog').count(), 0)
        site.wait(2)
        self.assertTrue(site.confirm_completion())
        self.assertTrue(site.observe().completed)


if __name__ == '__main__': unittest.main(verbosity=2)
