"""Task identity, queue persistence and completion evidence (no browser dependency)."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import hashlib
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

from schools import get_active_school

VERSION = '0.9.1'
ENTRY_URL = get_active_school().entry_url
LEARNING_HOST = get_active_school().learning_host
AUTH_HOST = get_active_school().auth_host
RESOURCE_PATH = re.compile(r'^/app/jx-web/mycourse/(\d+)/resource/(\d+|_)/(\d+)/?$')


def current_entry_url() -> str:
    return get_active_school().entry_url


def current_learning_host() -> str:
    return get_active_school().learning_host


def current_auth_host() -> str:
    return get_active_school().auth_host


def valid_url(url: str, resource: bool = False) -> bool:
    try:
        p = urlsplit(url)
        host = get_active_school().learning_host
        if (p.scheme != 'https' or p.hostname != host or p.username
                or p.password or p.port not in (None, 443)):
            return False
        return bool(RESOURCE_PATH.fullmatch(p.path)) if resource else p.path.startswith('/app/jx-web/')
    except (ValueError, TypeError):
        return False


def resource_identity(url: str) -> tuple[str, str] | None:
    if not valid_url(url, resource=True):
        return None
    m = RESOURCE_PATH.fullmatch(urlsplit(url).path)
    return (m[1], m[3]) if m else None


def normalized(text: str) -> str:
    return ' '.join(text.split())


@dataclass
class Task:
    title: str
    course: str
    deadline: str = ''
    kind: str = ''
    url: str = ''
    removed: bool = False
    state: str = '待处理'
    evidence: str = ''
    progress: float | None = None
    ambiguous: bool = False
    completed_at: str = ''
    exit_verified_at: str = ''
    review_error: str = ''

    @property
    def uid(self) -> str:
        key = '\0'.join(normalized(v) for v in (self.course, self.title, self.deadline, self.kind))
        return hashlib.sha256(key.encode('utf-8')).hexdigest()[:24]

    @property
    def playable(self) -> bool:
        return (not self.ambiguous and self.kind == '自主观看'
                and bool(re.search(r'\.(?:mp4|m4v|webm|mov|mkv|avi)(?:\s|$)', self.title, re.I)))

    @property
    def done(self) -> bool:
        return self.state == '已完成' and bool(self.evidence)


@dataclass(frozen=True)
class Observation:
    title: str = ''
    course: str = ''
    progress: float | None = None
    completed: bool = False
    complete_evidence: str = ''
    has_video: bool = False
    current: float = 0
    duration: float = 0
    paused: bool = True
    ended: bool = False
    rate: float = 1
    error: str = ''
    visibility: str = 'visible'
    focused: bool = True

    def matches(self, task: Task) -> bool:
        return normalized(self.title) == normalized(task.title) and normalized(self.course) == normalized(task.course)


def completion_confirmed(task: Task, samples: list[Observation]) -> str:
    """Require repeated explicit platform evidence for this task; playback isn't proof."""
    if len(samples) < 2:
        return ''
    last = samples[-2:]
    if all(s.matches(task) and s.completed and s.complete_evidence for s in last):
        return last[-1].complete_evidence
    return ''


@dataclass
class TaskQueue:
    tasks: list[Task] = field(default_factory=list)
    current_id: str = ''
    account_key: str = ''

    def merge(self, incoming: list[Task]) -> int:
        """Preserve order, removals and verified completions. Missing != complete."""
        known = {t.uid: t for t in self.tasks}
        counts: dict[str, int] = {}
        for task in incoming:
            counts[task.uid] = counts.get(task.uid, 0) + 1
        added = 0
        for task in incoming:
            task.ambiguous = counts[task.uid] > 1
            previous = known.get(task.uid)
            if previous:
                previous.ambiguous = task.ambiguous
                if task.url and valid_url(task.url, resource=True):
                    previous.url = task.url
                continue
            task.url = task.url if valid_url(task.url, resource=True) else ''
            self.tasks.append(task)
            known[task.uid] = task
            added += 1
        return added

    def move(self, ids: list[str], direction: int) -> None:
        chosen = set(ids)
        visible = [i for i, task in enumerate(self.tasks) if not task.removed]
        indexes = range(len(visible)) if direction < 0 else range(len(visible) - 1, -1, -1)
        for pos in indexes:
            other = pos + (-1 if direction < 0 else 1)
            if 0 <= other < len(visible):
                i, j = visible[pos], visible[other]
                if self.tasks[i].uid in chosen and self.tasks[j].uid not in chosen:
                    self.tasks[i], self.tasks[j] = self.tasks[j], self.tasks[i]

    def mark_done(self, task: Task, evidence: str) -> None:
        if not evidence.strip():
            raise ValueError('缺少平台完成证据')
        task.state, task.evidence = '已完成', evidence
        self.current_id = ''

    def pending(self, ids: list[str] | None = None) -> list[Task]:
        selected = set(ids) if ids is not None else None
        return [t for t in self.tasks if not t.removed and t.playable and not t.done
                and (selected is None or t.uid in selected)]


class QueueStore:
    def __init__(self, path: Path):
        self.path = Path(path)

    def save(self, queue: TaskQueue) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {'schema': 1, 'tasks': [asdict(t) for t in queue.tasks],
                   'current_id': queue.current_id, 'account_key': queue.account_key}
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')
        os.replace(temp, self.path)

    def load(self) -> TaskQueue:
        if not self.path.exists():
            return TaskQueue()
        data = json.loads(self.path.read_text(encoding='utf-8'))
        if data.get('schema') != 1 or not isinstance(data.get('tasks'), list):
            raise ValueError('队列文件版本或结构不正确，原文件已保留')
        tasks = []
        fields = Task.__dataclass_fields__
        seen = set()
        for item in data['tasks']:
            task = Task(**{k: v for k, v in item.items() if k in fields})
            if not all(isinstance(v, str) for v in (task.title, task.course, task.deadline, task.kind, task.url,
                                                   task.state, task.evidence, task.completed_at, task.exit_verified_at, task.review_error)):
                raise ValueError('队列中存在无效文本字段')
            if task.url and not valid_url(task.url, resource=True):
                raise ValueError('队列中存在非本站课程链接')
            if task.progress is not None and (not isinstance(task.progress, (int, float))
                    or not math.isfinite(task.progress) or not 0 <= task.progress <= 100):
                raise ValueError('队列中存在无效进度')
            if task.state == '已完成' and not task.evidence:
                task.state = '待核实'
            if task.state in ('正在播放', '正在进入', '正在核实'):
                task.state = '待恢复'
            if task.uid in seen:
                raise ValueError('队列中存在重复标识')
            seen.add(task.uid)
            tasks.append(task)
        return TaskQueue(tasks, str(data.get('current_id', '')), str(data.get('account_key', '')))
