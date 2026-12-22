"""Quiz commands executed on the existing dedicated browser worker thread."""
from contextlib import contextmanager
from dataclasses import asdict
import hashlib
import re
import time

from browser_adapter import SiteAdapter
from deepseek_client import AISettingsStore, DeepSeekClient
from models import TaskQueue, current_entry_url, normalized
from quiz_browser import QuizPage, open_task_paper
from quiz_models import QuizError, QuizStore, paper_identity


class QuizWorkflow:
    def __init__(self, worker):
        self.worker = worker
        self.tasks = []
        self.paper = self.page = self.store = None
        self.answers = {}
        self.client_factory = DeepSeekClient

    @property
    def settings(self):
        return AISettingsStore(self.worker.data_dir.parent / 'deepseek.dat')

    @contextmanager
    def course_home(self, protected_page=None, *, foreground=False):
        w = self.worker
        site = w.ensure_browser()
        temporary = site.page is protected_page
        if temporary:
            page = w.context.new_page()
            site = SiteAdapter(w.context, page, w.stop_event, w.log, w.credentials.load)
            site.expected_account = w.queue.account_key
        try:
            site.navigate(current_entry_url())
            if foreground:
                site.page.bring_to_front()
            w.check_account(site)
            yield site
        finally:
            if temporary:
                page.close()

    def account(self, protected_page=None):
        with self.course_home(protected_page):
            return self.worker.queue.account_key

    def browser(self):
        if (self.page is None or self.worker.context is None
                or self.page.context is not self.worker.context):
            raise QuizError('请先在本实例打开测验并读取题卷。')
        return QuizPage(self.page, self.worker.stop_event, self.worker.log)

    def save(self):
        if self.paper is not None and self.store is not None:
            self.store.save(self.paper, self.answers)
        self.publish()

    def publish(self):
        rows = []
        if self.paper:
            for q in self.paper.questions:
                answer = self.answers.get(q.id)
                text = ''
                if answer and not answer.needs_review:
                    options = {o.id: o.text for o in q.options}
                    text = '；'.join(answer.blank_answers) if q.kind == 'fill_blank' else '；'.join(options[k] for k in answer.selected_option_ids)
                state = self.paper.results.get(q.id) or (q.issue or ('已有答案（保留）' if q.answered else '待读取建议'))
                if not q.editable:
                    state = '只读或已提交，请核对平台'
                if q.kind == 'unsupported':
                    state = '暂不支持的题型'
                rows.append({'id': q.id, 'ordinal': q.ordinal, 'kind': q.kind,
                             'stem': q.stem, 'answer': text, 'state': state,
                             'options': [option.text for option in q.options], 'blank_count': q.blank_count})
        paper_id = hashlib.sha256(self.paper.identity.encode()).hexdigest()[:24] if self.paper else ''
        self.worker.events.put(('quiz', {'title': self.paper.title if self.paper else '',
                                        'state': self.paper.state if self.paper else '', 'questions': rows,
                                        'paper_id': paper_id}))

    def read(self, *, use_bound_page=False):
        w = self.worker
        w.ensure_browser()
        if not use_bound_page or self.page is None or self.page.is_closed():
            pages = []
            for page in w.context.pages:
                if page.is_closed():
                    continue
                try:
                    paper_identity(page.url)
                    pages.append(page)
                except QuizError:
                    continue
            if len(pages) != 1:
                raise QuizError('请通过“打开所选测验”绑定目标；手动进入时请只保留一个答题标签。')
            self.page = pages[0]
        account = self.account(self.page)
        self.page.bring_to_front()
        paper = self.browser().read(account)
        key = hashlib.sha256(paper.identity.encode()).hexdigest()[:24]
        store = QuizStore(w.data_dir / 'quizzes' / (key + '.json'))
        old, answers = store.load(account, getattr(w, 'account_aliases', ()))
        valid = {q.id: q.fingerprint for q in paper.questions}
        self.answers = {k: a for k, a in answers.items() if valid.get(k) == a.content_fingerprint}
        if old:
            paper.model = old.model
            paper.results = {k: v for k, v in old.results.items() if k in self.answers}
            for q in paper.questions:
                answer = self.answers.get(q.id)
                if answer and paper.results.get(q.id) == '已填写并回读' and not QuizPage.matches(q, answer):
                    paper.results[q.id] = '平台内容与本机记录不同，请核对'
        self.paper, self.store = paper, store
        self.save()
        w.log('已读取当前题卷%d题，可处理%d题；已有答案保留，填写后由你检查并提交。' %
              (len(paper.questions), sum(q.supported and not q.answered for q in paper.questions)))

    def generate(self, selected=None):
        if not self.paper:
            raise QuizError('请先读取当前题卷。')
        settings = self.settings.load()
        settings.validate()
        account = self.account(self.page)
        if account != self.paper.account_key and self.paper.account_key not in getattr(self.worker, 'account_aliases', ()):
            raise QuizError('当前账号与题卷记录不一致，请重新读取。')
        self.paper.account_key = account
        browser = self.browser()
        current = browser.verify_paper(self.paper)
        ids = set(selected or [])
        questions = [q for q in current.questions if q.supported and not q.answered and (not ids or q.id in ids)]
        if not questions:
            raise QuizError('没有可处理的未答题；已有答案保留，不支持的题型请人工处理。')
        if self.paper.model != settings.model:
            self.answers = {}
            self.paper.results = {}
        cached = self.answers
        # The new snapshot records current human answers for overwrite protection.
        self.paper.questions = current.questions
        self.paper.model = settings.model
        self.paper.state = '正在生成建议'
        self.save()
        started = time.monotonic()
        client = self.client_factory(settings, self.worker.stop_event)

        def on_batch(batch):
            self.answers.update(batch)
            for key, answer in batch.items():
                self.paper.results[key] = '待人工复核' if answer.needs_review else '已生成建议'
            self.save()

        def pump():
            browser.checkpoint()
            self.page.wait_for_timeout(1)

        result = client.solve(questions, cached=cached, pump=pump, on_batch=on_batch)
        browser.verify_paper(self.paper)
        on_batch(result)
        self.paper.state = '建议已就绪'
        self.save()
        self.worker.log('本轮%d题建议已就绪，API批次%d，缓存复用%d题，用时%.1f秒。' %
                        (len(questions), client.request_count, sum(k in cached for k in result), time.monotonic() - started))
        return {q.id for q in questions}

    def fill(self, selected=None):
        if not self.paper:
            raise QuizError('请先读取当前题卷并生成建议。')
        account = self.account(self.page)
        if account != self.paper.account_key and self.paper.account_key not in getattr(self.worker, 'account_aliases', ()):
            raise QuizError('当前账号与题卷不一致，未填写。')
        self.paper.account_key = account
        ids = set(selected or [])
        answers = {k: a for k, a in self.answers.items() if not a.needs_review and (not ids or k in ids)}
        if not answers:
            raise QuizError('当前没有可填写的已验证建议。')
        self.page.bring_to_front()
        self.paper.state = '正在填写'
        self.save()

        def after_each(key):
            self.paper.results[key] = '已填写并回读'
            self.save()

        filled = self.browser().fill(self.paper, answers, after_each=after_each)
        self.paper.state = '待人工核对与提交'
        self.save()
        self.worker.log('已填写并回读%d题；请检查平台保存情况后手动提交，未将本机填写当作交卷完成。' % len(filled))

    def update_tasks(self, tasks):
        queue = TaskQueue()
        queue.merge([task for task in tasks if normalized(task.kind) != '自主观看'
                     and re.search('测验|考试|作业|测试', task.kind + ' ' + task.title)])
        self.tasks = queue.tasks
        self.worker.events.put(('quiz_tasks', [dict(asdict(task), uid=task.uid) for task in self.tasks]))
        ambiguous = sum(task.ambiguous for task in self.tasks)
        hint = f'，其中{ambiguous}项标记为重名，请手动打开。' if ambiguous else '。'
        self.worker.log(f'已读取{len(self.tasks)}项测验/作业{hint}')
        return len(self.tasks)

    def handle(self, command, payload):
        w = self.worker
        if command == 'quiz_tasks':
            with self.course_home(self.page) as site:
                tasks = site.read_completable_tasks()
                w.check_account(site)
            self.update_tasks(tasks)
        elif command == 'quiz_open':
            matches = [t for t in self.tasks if t.uid == payload]
            if len(matches) != 1:
                raise QuizError('请先读取测验队列并选中唯一任务。')
            if matches[0].ambiguous:
                raise QuizError('平台返回重名测验。请在专用浏览器中手动打开目标题卷，再点“读取当前题卷”。')
            self.account(self.page)
            self.page = open_task_paper(w.ensure_browser(), matches[0])
            self.read(use_bound_page=True)
        elif command == 'quiz_read':
            self.read(use_bound_page=payload == 'bound')
        elif command == 'quiz_generate':
            self.generate(payload)
        elif command == 'quiz_fill':
            self.fill(payload)
        elif command == 'quiz_fast':
            ids = self.generate(payload)
            self.fill(ids)
