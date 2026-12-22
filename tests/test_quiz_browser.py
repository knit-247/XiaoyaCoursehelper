from pathlib import Path
import tempfile
import threading
import unittest

from playwright.sync_api import sync_playwright

from browser_adapter import SiteAdapter
from deepseek_client import AISettings, DeepSeekClient
from fixtures.quiz import HTML, PAPER_URL, response_for
from models import ENTRY_URL, Task
from quiz_browser import QuizPage, open_task_paper
from quiz_models import Answer, QuizError
from quiz_workflow import QuizWorkflow
from worker import Worker


class QuizBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.pw = sync_playwright().start()
        cls.context = cls.pw.chromium.launch_persistent_context(cls.temp.name, channel='msedge', headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.context.close()
        cls.pw.stop()
        cls.temp.cleanup()

    def setUp(self):
        self.context.route('**/*', lambda route: route.fulfill(content_type='text/html; charset=utf-8', body=HTML))
        self.page = self.context.new_page()
        self.addCleanup(self.page.close)
        self.page.goto(PAPER_URL)
        self.stop = threading.Event()
        self.browser = QuizPage(self.page, self.stop, lambda _: None)
        self.paper = self.browser.read('fixture-account')

    def tearDown(self):
        self.context.unroute('**/*')

    def answers(self):
        client = DeepSeekClient(AISettings('fixture'), self.stop, response_for)
        return client.solve([q for q in self.paper.questions if q.supported])

    def test_reads_four_supported_types_and_leaves_upload_unsupported(self):
        self.assertEqual([q.kind for q in self.paper.questions],
                         ['single_choice', 'multiple_choice', 'true_false', 'fill_blank', 'unsupported'])
        self.assertEqual(self.paper.questions[3].blank_count, 2)
        self.assertEqual(sum(q.supported for q in self.paper.questions), 4)

    def test_fills_single_multiple_true_false_and_blanks_and_never_submits(self):
        filled = self.browser.fill(self.paper, self.answers())
        self.assertEqual(len(filled), 4)
        current = self.browser.read('fixture-account')
        self.assertEqual(current.questions[0].selected, ('o1',))
        self.assertEqual(current.questions[1].selected, ('o0', 'o1'))
        self.assertEqual(current.questions[2].selected, ('o0',))
        self.assertEqual(current.questions[3].blanks, ('杭州', '北京'))
        self.assertFalse(self.page.evaluate('window.submitted'))
        self.assertGreater(self.page.evaluate('window.inputs'), 0)

    def test_stem_or_option_change_prevents_all_filling(self):
        answers = self.answers()
        self.page.locator('.stem_title').first.evaluate('(e)=>e.textContent="另一道题"')
        with self.assertRaisesRegex(QuizError, '题面已改变'):
            self.browser.fill(self.paper, answers)
        self.assertEqual(self.page.locator('input:checked').count(), 0)

    def test_manual_answer_is_not_overwritten(self):
        answers = self.answers()
        self.page.locator('#question_1 input').first.check()
        with self.assertRaisesRegex(QuizError, '保留人工输入'):
            self.browser.fill(self.paper, answers)
        self.assertTrue(self.page.locator('#question_1 input').first.is_checked())

    def test_image_question_is_left_for_manual_review(self):
        self.page.locator('.stem_title').first.evaluate("(e)=>{const img=document.createElement('img');img.alt='示意图';e.append(img);}")
        current = self.browser.read('fixture-account')
        self.assertFalse(current.questions[0].supported)
        self.assertIn('图片', current.questions[0].issue)

    def test_preview_controls_not_sent_for_ai_and_different_paper_rejected(self):
        self.page.locator('input,textarea').evaluate_all('(xs)=>xs.forEach(x=>x.disabled=true)')
        preview = self.browser.read('fixture-account')
        self.assertFalse(any(q.supported for q in preview.questions))
        self.page.goto(PAPER_URL.replace('/100', '/101'))
        with self.assertRaises(QuizError):
            self.browser.verify_paper(self.paper)

    def test_new_popup_is_bound_to_exact_resource(self):
        source = self.context.new_page()
        self.addCleanup(source.close)
        url = ENTRY_URL + '/123/resource/_/456'
        self.context.route(url, lambda route: route.fulfill(content_type='text/html; charset=utf-8', body='''
          <div class="group-resource-header"><span class="header-file" title="合成测试题卷"></span>
          <span class="header-title-path" title="合成课程"></span></div>
          <button class="entry_task_btn" onclick="window.open(''' + repr(PAPER_URL) + ''')">点击进入任务</button>'''))
        site = SiteAdapter(self.context, source, self.stop, lambda _: None)
        task = Task('合成测试题卷', '合成课程', kind='测验', url=url)
        popup = open_task_paper(site, task)
        try:
            self.assertEqual(popup.url, PAPER_URL)
            self.assertIsNot(popup, self.page)
        finally:
            popup.close()
            self.context.unroute(url)

    def test_full_worker_flow_uses_existing_browser_and_preserves_video_queue(self):
        with tempfile.TemporaryDirectory() as d:
            home = self.context.new_page()
            self.addCleanup(home.close)
            self.context.route(ENTRY_URL, lambda route: route.fulfill(content_type='text/html; charset=utf-8', body='''
              <div class="user_info"><span class="name">测试用户</span></div>
              <div title="点击查看/刷新待完成学习任务"></div>'''))
            try:
                home.goto(ENTRY_URL)
                worker = Worker(Path(d) / 'data' / 'instance-1')
                worker.context = self.context
                worker.adapter = SiteAdapter(self.context, home, worker.stop_event, worker.log)
                video = Task('视频.mp4', '原课程', kind='自主观看', progress=37)
                worker.queue.tasks = [video]
                worker.queue.current_id = video.uid
                workflow = worker.quiz = QuizWorkflow(worker)
                workflow.page = self.page
                workflow.settings.save(AISettings('fixture-no-real-key'))
                workflow.client_factory = lambda settings, stop: DeepSeekClient(settings, stop, response_for)
                worker.handle('quiz_read', None)
                worker.handle('quiz_fast', None)
                self.assertEqual(workflow.paper.state, '待人工核对与提交')
                self.assertEqual(sum(v == '已填写并回读' for v in workflow.paper.results.values()), 4)
                self.assertEqual(worker.queue.current_id, video.uid)
                self.assertEqual(video.progress, 37)
                self.assertFalse(video.done)
                self.assertFalse(self.page.evaluate('window.submitted'))
                loaded, answers = workflow.store.load(worker.queue.account_key)
                self.assertEqual(len(answers), 4)
                self.assertEqual(loaded.state, '待人工核对与提交')
            finally:
                self.context.unroute(ENTRY_URL)

    def test_server_identity_migrates_legacy_name_then_survives_changed_display(self):
        import hashlib
        endpoint = 'https://auth.ai-augmented.com/api/oauth2/info'
        self.context.route(endpoint, lambda route: route.fulfill(json={'success': True, 'data': {'info': {'id': 'stable-test-user'}}},
                                                                      headers={'Access-Control-Allow-Origin': '*'}))
        name = ['张三']
        def home(route):
            route.fulfill(content_type='text/html; charset=utf-8', body='''
              <div class="user_info"><span class="name">加载中</span></div><div title="点击查看/刷新待完成学习任务"></div>
              <script>setTimeout(async()=>{await fetch("''' + endpoint + '''");document.querySelector('.name').textContent=''' + repr(name[0]) + ''';},50)</script>''')
        self.context.route(ENTRY_URL, home)
        try:
            with tempfile.TemporaryDirectory() as d:
                worker = Worker(Path(d))
                worker.queue.account_key = hashlib.sha256('张三'.encode()).hexdigest()
                site = SiteAdapter(self.context, self.page, self.stop, lambda _: None)
                self.page.goto(ENTRY_URL)
                worker.check_account(site)
                stable = worker.queue.account_key
                self.assertTrue(stable.startswith('uid:'))
                name[0] = '张三（欢迎回来）'
                self.page.goto(ENTRY_URL)
                worker.check_account(site)
                self.assertEqual(worker.queue.account_key, stable)
        finally:
            self.context.unroute(ENTRY_URL)
            self.context.unroute(endpoint)


class SourceQuizBrowserTests(QuizBrowserTests):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from compatibility.xiaoya_improvements import install
        install()


if __name__ == '__main__':
    unittest.main()
