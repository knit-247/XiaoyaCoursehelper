"""Read and fill normal quiz controls; never access the platform answer objects."""
import json
import time
from urllib.parse import urlsplit

from licensing import asset_path
from quiz_models import Answer, Paper, Question, QuizError, paper_identity


class QuizPage:
    def __init__(self, page, stop, emit):
        self.page, self.stop, self.emit = page, stop, emit
        self.reader = asset_path('quiz-reader.js').read_text(encoding='utf-8')

    def checkpoint(self):
        from browser_adapter import Stopped
        if self.stop.is_set():
            raise Stopped()
        if self.page.is_closed():
            raise QuizError('答题标签已关闭，请重新打开同一份题卷；已生成建议保留在本机。')
        paper_identity(self.page.url)

    def read(self, account_key):
        self.checkpoint()
        identity = paper_identity(self.page.url)
        data = self.page.evaluate(self.reader)
        self.checkpoint()
        if paper_identity(self.page.url) != identity:
            raise QuizError('读取时题卷已切换，请重新读取。')
        if data.get('error'):
            raise QuizError(data['error'])
        questions = [Question.from_dict(row) for row in data.get('questions', [])]
        if not questions or len({q.id for q in questions}) != len(questions):
            raise QuizError('尚未读取到唯一完整的题目，请等待正式答题页加载后重读。')
        if len(questions) > 240:
            raise QuizError('当前题卷超过单轮240题上限，请分卷处理。')
        return Paper(self.page.url, data['title'], account_key, questions)

    def verify_paper(self, expected):
        current = self.read(expected.account_key)
        if current.identity != expected.identity or current.signature != expected.signature:
            raise QuizError('题卷或题面已改变，已停止填写，请重新读取题卷。')
        return current

    @staticmethod
    def matches(question, answer):
        if question.kind == 'fill_blank':
            return question.blanks == answer.blank_answers
        return set(question.selected) == set(answer.selected_option_ids)

    def fill(self, paper, answers, after_each=None):
        self.verify_paper(paper)
        expected = {q.id: q for q in paper.questions}
        filled = []
        for key, answer in answers.items():
            self.checkpoint()
            if key not in expected:
                raise QuizError('答案不属于当前题卷，未填写。')
            original = expected[key]
            answer = Answer.validate(answer.as_response(), original)
            if answer.needs_review:
                continue
            current = self.verify_paper(paper)
            question = next(q for q in current.questions if q.id == key)
            if self.matches(question, answer):
                filled.append(key)
                if after_each:
                    after_each(key)
                continue
            if question.selected != original.selected or question.blanks != original.blanks:
                raise QuizError('检测到你已修改当前答案，保留人工输入；请重读后再继续。')
            if not question.supported:
                raise QuizError('当前控件已不可编辑，可能已交卷或进入预览，已停止。')
            section = self.page.locator('[id=' + json.dumps(question.id) + ']')
            if section.count() != 1:
                raise QuizError('题目控件已变化，请重读题卷。')
            if question.kind == 'fill_blank':
                controls = section.locator('textarea[placeholder="答题区"], input[type="text"]')
                if controls.count() != len(answer.blank_answers):
                    raise QuizError('填空控件数量发生变化，未填写。')
                for i, value in enumerate(answer.blank_answers):
                    self.checkpoint()
                    controls.nth(i).fill(value, timeout=5000)
                    controls.nth(i).blur(timeout=3000)
            else:
                controls = section.locator('input[type="radio"], input[type="checkbox"]')
                for i, option in enumerate(question.options):
                    self.checkpoint()
                    selected = option.id in answer.selected_option_ids
                    if question.kind == 'multiple_choice' or selected:
                        controls.nth(i).set_checked(selected, timeout=5000)
            # Poll real control state; no fixed sleep per option or global keys.
            deadline = time.monotonic() + 3
            while True:
                latest = self.verify_paper(paper)
                checked = next(q for q in latest.questions if q.id == key)
                if self.matches(checked, answer):
                    break
                if time.monotonic() >= deadline:
                    raise QuizError('填写后的页面答案未通过回读，请检查此题；没有自动交卷。')
                self.page.wait_for_timeout(100)
            filled.append(key)
            if after_each:
                after_each(key)
        return filled


def open_task_paper(site, task):
    """Bind the popup created by this exact task entry; never take the last tab."""
    from models import resource_identity, normalized
    site.open_task(task, complete_scope=True)
    source = site.page
    resource = resource_identity(source.url)
    if not resource:
        raise QuizError('未能核对测验资源身份。')
    entry = source.locator('.entry_task_btn').filter(visible=True)
    if entry.count() != 1:
        raise QuizError('未找到唯一的“点击进入任务”入口，请手动进入答题页后读取当前题卷。')
    from playwright.sync_api import TimeoutError as PlaywrightTimeout
    try:
        with site.context.expect_page(timeout=8000) as popup:
            entry.click(timeout=5000)
        page = popup.value
    except PlaywrightTimeout:
        try:
            paper_identity(source.url)
        except QuizError:
            raise QuizError('答题新标签未就绪，请检查页面；没有重复点击入口。') from None
        page = source
    page.wait_for_load_state('domcontentloaded', timeout=25000)
    identity = paper_identity(page.url)
    ids = identity.split('/')[-4:]
    if (ids[0], ids[1]) != resource:
        raise QuizError('新标签与所选课程资源不一致，已停止。')
    page.bring_to_front()
    return page
