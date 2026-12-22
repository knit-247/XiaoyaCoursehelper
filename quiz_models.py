"""Quiz identities and validated suggestions, separate from the study queue."""
from dataclasses import asdict, dataclass, field
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from schools import get_active_school

KINDS = {'single_choice', 'multiple_choice', 'true_false', 'fill_blank'}
PAPER_PATH = re.compile(r'^/app/jx-web/course_paper/mycourse/(\d+)/(\d+)/(\d+)/(\d+)/?$')


class QuizError(Exception):
    pass


def paper_identity(url):
    try:
        p = urlsplit(url)
        match = PAPER_PATH.fullmatch(p.path)
        if (p.scheme == 'https' and p.hostname == get_active_school().learning_host and p.port in (None, 443)
                and not p.username and not p.password and match):
            return p.path.rstrip('/')
    except (TypeError, ValueError):
        pass
    raise QuizError('请先打开本实例内的正式答题页；资源预览页不能填写。')


@dataclass(frozen=True)
class Option:
    id: str
    text: str


@dataclass(frozen=True)
class Question:
    id: str
    ordinal: int
    kind: str
    stem: str
    options: tuple[Option, ...] = ()
    blank_count: int = 0
    selected: tuple[str, ...] = ()
    blanks: tuple[str, ...] = ()
    editable: bool = True
    issue: str = ''

    @property
    def fingerprint(self):
        value = [self.id, self.kind, self.stem, [asdict(o) for o in self.options], self.blank_count]
        return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]

    @property
    def supported(self):
        return self.kind in KINDS and self.editable and not self.issue and bool(self.stem.strip())

    @property
    def answered(self):
        if self.kind == 'fill_blank':
            return self.blank_count > 0 and len(self.blanks) == self.blank_count and all(v.strip() for v in self.blanks)
        return bool(self.selected)

    def prompt_data(self):
        return {'question_id': self.id, 'content_fingerprint': self.fingerprint,
                'type': self.kind, 'stem': self.stem,
                'options': [asdict(o) for o in self.options], 'blank_count': self.blank_count}

    @classmethod
    def from_dict(cls, row):
        row = dict(row)
        row['options'] = tuple(Option(**o) for o in row.get('options', []))
        row['selected'] = tuple(row.get('selected', []))
        row['blanks'] = tuple(row.get('blanks', []))
        return cls(**row)


@dataclass(frozen=True)
class Answer:
    question_id: str
    content_fingerprint: str
    selected_option_ids: tuple[str, ...] = ()
    blank_answers: tuple[str, ...] = ()
    needs_review: bool = False

    @classmethod
    def validate(cls, data, question):
        if not isinstance(data, dict) or data.get('question_id') != question.id or data.get('content_fingerprint') != question.fingerprint:
            raise QuizError('AI返回的题号或题面版本不一致，未填写。')
        selected, blanks = data.get('selected_option_ids', []), data.get('blank_answers', [])
        review = data.get('needs_review', False)
        if (not isinstance(selected, list) or not isinstance(blanks, list) or not isinstance(review, bool)
                or not all(isinstance(v, str) for v in selected + blanks)
                or len(set(selected)) != len(selected)):
            raise QuizError('AI返回的答案结构不正确，未填写。')
        if review:
            return cls(question.id, question.fingerprint, needs_review=True)
        if not question.supported:
            raise QuizError('此题型或控件暂不能自动填写。')
        if question.kind == 'fill_blank':
            if selected or len(blanks) != question.blank_count or not all(0 < len(v.strip()) <= 4000 for v in blanks):
                raise QuizError('填空答案与当前空位数量不一致，未填写。')
        elif (blanks or not selected or not set(selected) <= {o.id for o in question.options}
              or question.kind in ('single_choice', 'true_false') and len(selected) != 1):
            raise QuizError('选择题答案与当前选项不一致，未填写。')
        return cls(question.id, question.fingerprint, tuple(selected), tuple(v.strip() for v in blanks))

    def as_response(self):
        value = asdict(self)
        value['selected_option_ids'] = list(self.selected_option_ids)
        value['blank_answers'] = list(self.blank_answers)
        return value


@dataclass
class Paper:
    url: str
    title: str
    account_key: str
    questions: list[Question]
    state: str = '已读取'
    results: dict[str, str] = field(default_factory=dict)
    model: str = ''

    @property
    def identity(self):
        return paper_identity(self.url)

    @property
    def signature(self):
        return tuple((q.id, q.fingerprint) for q in self.questions)


class QuizStore:
    def __init__(self, path):
        self.path = Path(path)

    def save(self, paper, answers):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {'schema': 1, 'paper': asdict(paper),
                'answers': {k: a.as_response() for k, a in answers.items()}}
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.path)

    def load(self, account_key, aliases=()):
        if not self.path.exists():
            return None, {}
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            row = data['paper']
            if data['schema'] != 1 or row['account_key'] not in {account_key, *aliases}:
                raise QuizError('本机答题记录属于另一账号，请使用原实例或明确切换账号。')
            row['account_key'] = account_key
            paper_identity(row['url'])
            row['questions'] = [Question.from_dict(q) for q in row['questions']]
            paper = Paper(**row)
            questions = {q.id: q for q in paper.questions}
            answers = {k: Answer.validate(a, questions[k]) for k, a in data.get('answers', {}).items()}
            return paper, answers
        except QuizError:
            raise
        except Exception:
            raise QuizError('本机答题记录无法读取，原文件已保留。') from None
