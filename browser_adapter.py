"""DOM adapter for Ningli Xiaoya. No progress requests or app state are modified."""
from __future__ import annotations

import hashlib
import re
import time
from typing import Callable
from urllib.parse import urlsplit

from login import LoginForm, trusted_login_url

from models import (Observation, Task, completion_confirmed, current_auth_host, current_entry_url,
                    normalized, resource_identity, valid_url)


class Stopped(Exception):
    pass


class NeedsAttention(Exception):
    pass


class LoginBlocked(NeedsAttention):
    """Login/account rejection needs user action, never a page-retry loop."""


class AccountNotReady(NeedsAttention):
    """Temporary missing identity; bounded same-task recovery is allowed."""


class NotVideo(Exception):
    pass


class SiteAdapter:
    def __init__(self, context, page, stop, emit: Callable[[str], None], credentials=None):
        self.context, self.page, self.stop, self.emit = context, page, stop, emit
        self.expected_account = ''
        self.credentials = credentials
        from account_identity import observer
        self._identity = observer(context)

    def checkpoint(self):
        if self.stop.is_set():
            raise Stopped()

    def wait(self, seconds: float):
        if self.stop.wait(seconds):
            raise Stopped()

    def is_login(self):
        if self.page.is_closed():
            return False
        p = urlsplit(self.page.url)
        return p.hostname == current_auth_host() or '/auth/' in p.path

    def wait_login(self, resume: str | None = None, seconds: int = 600):
        resume = resume or current_entry_url()
        self.emit('正在检查登录；队列与当前任务已保留。未设置自动登录或遇到验证时，请在本实例浏览器完成。')
        deadline = time.monotonic() + seconds
        attempted = notified_challenge = False
        notified_challenge_error = False
        loaded_credentials = False
        credentials = None
        while time.monotonic() < deadline:
            self.checkpoint()
            if self.page.is_closed():
                raise NeedsAttention('专用页面被关闭；请重新打开浏览器后继续。')
            # The sync Playwright event loop must be pumped while the human logs
            # in. page.url alone is cached and would never receive navigation.
            ready = self.page.locator('[title="点击查看/刷新待完成学习任务"], .group-resource-header .header-file').count()
            if trusted_login_url(self.page.url):
                form = LoginForm(self.page)
                if not attempted and self.credentials:
                    if not loaded_credentials:
                        credentials = self.credentials()
                        loaded_credentials = True
                    if credentials and credentials.enabled:
                        result = form.attempt(credentials)
                        if result in ('submitted', 'challenge', 'manual'):
                            attempted = True
                            credentials = None
                            if result == 'submitted':
                                self.emit('已提交登录，请稍候。')
                            elif result == 'manual':
                                self.emit('登录表单需要手动操作。请在专用浏览器核对资料并完成登录。')
                                self._focus_login_page()
                account_error, challenge_error = form.issues() if attempted else (False, False)
                if account_error:
                    raise LoginBlocked('平台提示登录失败或账号受限，已停止自动重试；请检查登录设置或在浏览器手动登录。')
                if challenge_error and not notified_challenge_error:
                    self.emit('验证码错误或已过期。请在专用浏览器查看新的验证码，重新输入并点击登录。')
                    notified_challenge_error = True
                elif not challenge_error:
                    notified_challenge_error = False
                if (challenge_error or form.challenge_visible()) and not notified_challenge:
                    notified_challenge = True
                    self._focus_login_page()
                    if not challenge_error:
                        self.emit('请在已打开的 Edge 登录页完成字母验证码或安全验证，再点击登录。登录后将继续原任务。')
            if valid_url(self.page.url) and not self.is_login():
                if ready:
                    if self.expected_account:
                        if not self.page.locator('.user_info .name').count():
                            self.navigate(current_entry_url(), allow_login=False)
                        self.expected_account = self.verify_account(self.expected_account)
                    if resume != self.page.url:
                        self.navigate(resume, allow_login=False)
                    self.emit('登录已恢复，返回刚才的任务。')
                    return
            self.wait(1)
        if notified_challenge:
            raise NeedsAttention('等待验证码超时。请在专用浏览器完成验证并登录，再从断点继续。')
        raise NeedsAttention('等待登录超时。登录后可以从断点继续。')

    def _focus_login_page(self):
        try:
            self.page.bring_to_front()
        except Exception:
            # The handoff still works if Windows denies foreground activation.
            pass

    def navigate(self, url: str, allow_login: bool = True):
        if not valid_url(url):
            raise NeedsAttention('拒绝打开非本站课程地址。')
        self.checkpoint()
        for attempt in range(3):
            try:
                self.page.goto(url, wait_until='domcontentloaded', timeout=35000)
                break
            except Exception:
                self.checkpoint()
                if attempt == 2:
                    raise NeedsAttention('页面连接失败，已保留当前任务；检查网络后继续。')
                self.emit(f'页面连接失败，正在重试（{attempt + 1}/2）。')
                self.wait(2 * (attempt + 1))
        self.wait_ready(url, allow_login)

    def wait_ready(self, resume: str, allow_login: bool = True):
        deadline = time.monotonic() + 100
        refreshed = False
        while time.monotonic() < deadline:
            self.checkpoint()
            if self.is_login():
                if allow_login:
                    return self.wait_login(resume)
                raise NeedsAttention('登录尚未完成。')
            if self.page.is_closed():
                raise NeedsAttention('专用页面已关闭。')
            if (self.page.get_by_title('点击查看/刷新待完成学习任务').count()
                    or self.page.locator('.group-resource-header .header-file').count()):
                return
            failed = self.page.get_by_text('程序加载失败', exact=False)
            if failed.count() and not refreshed:
                self.emit('网页资源加载失败，正在刷新一次。')
                self.page.reload(wait_until='domcontentloaded', timeout=35000)
                refreshed = True
            self.wait(1)
        raise NeedsAttention('网页未能加载课程内容；当前任务已保留。')

    def task_dialog(self):
        return self.page.get_by_role('dialog').filter(has=self.page.get_by_role('radio', name='显示全部任务', exact=True))

    def account_key(self) -> str:
        return self.verify_account('')

    def verify_account(self, expected: str) -> str:
        from account_identity import name_keys
        previous = None
        stable = 0
        valid_name = False
        for _ in range(40):
            self.checkpoint()
            if self.page.is_closed():
                raise AccountNotReady('专用页面已关闭，正在保留断点恢复登录资料。')
            name = self.page.locator('.user_info .name')
            canonical, aliases = ('', set())
            if name.count() == 1 and name.is_visible():
                canonical, aliases = name_keys(name.inner_text())
            # Locator calls pump response events. Read the identity afterwards,
            # otherwise a just-observed ID can be missed for this decision.
            identity = getattr(getattr(self, '_identity', None), 'key', '')
            signature = identity, canonical
            stable = stable + 1 if signature == previous else 1
            previous = signature
            valid_name = bool(canonical)
            if expected.startswith('uid:'):
                if identity == expected:
                    return identity
                if identity and identity != expected and stable >= 3:
                    raise LoginBlocked('平台确认当前为另一账号，原队列和断点已保留。请在登录设置核对原账号。')
            elif expected:
                if expected in aliases and stable >= 2:
                    return identity or canonical
            elif identity or canonical and stable >= 2:
                return identity or canonical
            self.wait(.25)
        if expected and not expected.startswith('uid:') and valid_name:
            raise LoginBlocked('当前登录资料与这个实例保存的队列不一致，已保留原记录。请先在登录设置核对账号；确认换号时再使用备份切换。')
        raise AccountNotReady('登录资料尚未稳定加载，保留当前任务并尝试恢复，不清空队列。')

    def _show_task_dialog(self):
        self.checkpoint()
        dialog = self.task_dialog()
        if not dialog.count() or not dialog.is_visible():
            if not self.page.get_by_title('点击查看/刷新待完成学习任务').count():
                self.navigate(current_entry_url())
            self.page.get_by_title('点击查看/刷新待完成学习任务').click(timeout=10000)
            dialog = self.task_dialog()
        dialog.wait_for(state='visible', timeout=15000)
        radio = dialog.get_by_role('radio', name='显示全部任务', exact=True)
        radio.check(timeout=10000)
        return dialog

    def _wait_task_cards(self, dialog, *, completable_scope=False):
        deadline = time.monotonic() + 30
        stable = 0
        previous = None
        while time.monotonic() < deadline:
            self.checkpoint()
            cards = dialog.locator('.ta_cardheader')
            signature = tuple(cards.all_text_contents())
            empty = dialog.get_by_text('暂无任务', exact=True).count() > 0
            if (signature or empty) and (
                not completable_scope or len(signature) == self._completable_task_count(dialog)
            ):
                stable = stable + 1 if signature == previous else 0
                if stable >= 3:
                    return
            else:
                stable = 0
            previous = signature
            self.wait(.5)
        raise NeedsAttention('任务列表仍在加载，未覆盖本机已有队列，请稍后重读。')

    def open_tasks(self, complete_scope: bool = False):
        dialog = self._show_task_dialog()
        if complete_scope:
            dialog.get_by_role('checkbox', name='仅显示可完成任务', exact=True).uncheck(timeout=10000)
        self._wait_task_cards(dialog)
        return dialog

    def _read_task_cards(self, dialog) -> list[Task]:
        data = dialog.locator('.gutter-row').filter(has=self.page.locator('.ta_cardheader')).evaluate_all('''cards => cards.map(el => ({
            title: el.querySelector('a.group-resource-link')?.textContent?.trim() || '',
            course: el.querySelector('a.group_link')?.getAttribute('title') || el.querySelector('a.group_link')?.textContent?.trim() || '',
            deadline: el.querySelector('.xy_taskCard_bottom span')?.textContent?.trim() || '',
            kind: el.querySelector('.ta_taskType .ant-tag')?.textContent?.trim() || ''
        }))''')
        return [Task(**row) for row in data if row['title'] and row['course']]

    @staticmethod
    def _completable_task_count(dialog) -> int | None:
        label = dialog.get_by_role('tab', selected=True).inner_text(timeout=10000)
        total = re.search(r'【\s*(\d+)', label)
        return int(total[1]) if total else None

    def read_tasks(self, complete_scope: bool = False) -> list[Task]:
        dialog = self.open_tasks(complete_scope)
        tasks = self._read_task_cards(dialog)
        if complete_scope:
            # The tab counts completable tasks. The full list may include closed tasks.
            total = self._completable_task_count(dialog)
            if total is None or total > len(tasks):
                raise NeedsAttention('全部待办尚未覆盖平台可完成任务总数，旧队列和完成记录已保留，请稍后重读。')
        return tasks

    def read_completable_tasks(self) -> list[Task]:
        """Read the platform's actionable tasks regardless of the previous filter."""
        dialog = self._show_task_dialog()
        dialog.get_by_role('checkbox', name='仅显示可完成任务', exact=True).check(timeout=10000)
        self._wait_task_cards(dialog, completable_scope=True)
        tasks = self._read_task_cards(dialog)
        if len(tasks) != self._completable_task_count(dialog):
            raise NeedsAttention('可完成待办范围发生变化，旧队列已保留，请稍后重读。')
        return tasks

    def open_task(self, task: Task, *, complete_scope: bool = False):
        self.checkpoint()
        if task.url:
            self.navigate(task.url)
        else:
            dialog = self.open_tasks(complete_scope=True) if complete_scope else self.open_tasks()
            cards = dialog.locator('.gutter-row').filter(has=self.page.locator('.ta_cardheader'))
            matches = []
            for i in range(cards.count()):
                row = cards.nth(i)
                title = row.locator('a.group-resource-link')
                course = row.locator('a.group_link')
                if not title.count() or not course.count():
                    continue
                if (normalized(title.inner_text()) == normalized(task.title)
                        and normalized(course.get_attribute('title') or course.inner_text()) == normalized(task.course)
                        and normalized(row.locator('.xy_taskCard_bottom span').inner_text()) == normalized(task.deadline)):
                    matches.append(row)
            if len(matches) != 1:
                raise NeedsAttention(f'此任务在当前待办列表中匹配到{len(matches)}项；请重新读取或手动打开核实，未把缺失任务记为完成。')
            matches[0].locator('a.group-resource-link').click(timeout=15000)
            self.wait_ready(current_entry_url())
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            self.checkpoint()
            if self.is_login():
                self.wait_login(task.url or current_entry_url())
                if not task.url:
                    return self.open_task(task, complete_scope=complete_scope)
            header = self.page.locator('.group-resource-header .header-file')
            if header.count() and normalized(header.get_attribute('title') or '') == normalized(task.title):
                if valid_url(self.page.url, resource=True):
                    task.url = self.page.url
                    obs = self.observe()
                    if not obs.matches(task):
                        raise NeedsAttention('当前课程或任务名称不匹配，已停止，避免操作其他课程。')
                    return obs
            self.wait(.5)
        raise NeedsAttention('目标课程页面未能就绪；任务与播放断点已保留。')

    def observe(self) -> Observation:
        self.checkpoint()
        if self.page.is_closed():
            raise NeedsAttention('专用页面已关闭。')
        data = self.page.evaluate(r'''() => {
            const h = document.querySelector('.group-resource-header');
            const v = document.querySelector('.ali_player_wrapper video');
            const label = h?.querySelector('.progress_container')?.innerText || '';
            const m = label.match(/已观看\s*[:：]?\s*(\d+(?:\.\d+)?)\s*%/);
            const control = h?.querySelector('.btn_content .xy_btn_task_normal, .btn_content .xy_btn_task_finish')?.parentElement
                || [...(h?.querySelectorAll('.btn_content') || [])].find(e => /任务/.test(e.innerText));
            return {
                title: h?.querySelector('.header-file')?.getAttribute('title') || '',
                course: h?.querySelector('.header-title-path[title]')?.getAttribute('title') || '',
                progress: m ? Number(m[1]) : null,
                controlText: control?.innerText?.trim() || '',
                controlClass: control?.querySelector('i')?.className || '',
                has_video: !!v, current: v?.currentTime || 0,
                duration: Number.isFinite(v?.duration) ? v.duration : 0,
                paused: v?.paused ?? true, ended: v?.ended ?? false,
                rate: v?.playbackRate || 1,
                visibility: document.visibilityState, focused: document.hasFocus(),
                error: v?.error ? ('播放器错误代码 ' + v.error.code) : ''
            };
        }''')
        # The public resource component renders this exact class only when task.finished is true.
        completed = bool(re.search(r'(^|\s)xy_btn_task_finish(\s|$)', data['controlClass']))
        evidence = f'平台任务图标：{data["controlClass"]}；{data["controlText"]}' if completed else ''
        return Observation(**{k: v for k, v in data.items() if k in Observation.__dataclass_fields__},
                           completed=completed, complete_evidence=evidence)

    def wait_video(self, task: Task, seconds: int = 45) -> Observation:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.checkpoint()
            obs = self.observe()
            if not obs.title or not obs.course:
                self.wait(.5)
                continue
            if not obs.matches(task):
                raise NeedsAttention('页面已切换到其他任务，请回到目标任务或点击停止。')
            if (obs.has_video and obs.duration > 0 and not obs.error) or obs.completed or obs.progress == 100:
                return obs
            self.wait(.5)
        raise NotVideo('该任务未出现视频播放器，已标记为需手动处理。')

    def play(self):
        obs = self.observe()
        if obs.has_video and obs.paused and not obs.ended:
            self.page.locator('.prism-player').hover(timeout=3000)
            big = self.page.locator('.prism-big-play-btn')
            if big.count() and big.is_visible():
                big.click(timeout=8000)
            else:
                self.page.locator('.prism-play-btn').click(timeout=8000)

    def pause(self):
        # Pausing is scoped to this page's player, no desktop keys or global windows.
        if not self.page.is_closed():
            self.page.locator('.ali_player_wrapper video').evaluate_all('vs => vs.forEach(v => v.pause())')

    def set_speed(self, rate: float, experimental: bool = False) -> float:
        self.checkpoint()
        if not .5 <= rate <= 8:
            raise ValueError('倍速应在0.5到8之间')
        if experimental:
            actual = self.page.locator('.ali_player_wrapper video').evaluate('(v, r) => {v.playbackRate=r; return v.playbackRate;}', rate)
        else:
            self.page.locator('.prism-player').hover(timeout=3000)
            if not self.page.locator('.prism-setting-list').is_visible():
                self.page.locator('.prism-setting-btn').click(timeout=5000)
            self.page.locator('.prism-setting-speed').click(timeout=5000)
            label = '正常' if rate == 1 else f'{rate:g}X'
            option = self.page.locator('.prism-speed-selector li').filter(has_text=re.compile(r'^' + re.escape(label) + r'$'))
            if option.count() != 1:
                raise NeedsAttention('播放器没有提供此倍速，请选择页面支持的速度或启用实验倍速。')
            option.click(timeout=5000)
            actual = self.page.locator('.ali_player_wrapper video').evaluate('v => v.playbackRate')
        self.emit(f'请求倍速 {rate:g}×，实际播放倍速 {actual:g}×。')
        return actual

    def confirm_completion(self):
        """Only called at the video's end or near-full watch progress."""
        h = self.page.locator('.group-resource-header')
        control = h.locator('.ta_icon_btn').filter(has_text='点我完成任务')
        if control.count() == 1:
            control.click(timeout=5000)

    def verify_finished(self, task: Task, samples: list[Observation]) -> str:
        prior = completion_confirmed(task, samples)
        if not prior:
            raise NeedsAttention('尚未捕获目标任务的稳定完成图标，不能把待办缺失记为完成。')
        self.pause()
        self.navigate(task.url)
        self.wait_video(task)
        fresh = []
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            obs = self.observe()
            if not obs.matches(task):
                raise NeedsAttention('刷新后课程不匹配，未记为完成。')
            fresh.append(obs)
            fresh = fresh[-2:]
            if completion_confirmed(task, fresh):
                return '刷新后确认：' + completion_confirmed(task, fresh)
            self.wait(2)
        # Live site can reset the resource icon after refresh despite a saved completion.
        # Require the earlier explicit finish icon plus a freshly loaded, unfiltered,
        # count-checked full pending list with the exact task absent.
        self.emit('刷新后任务图标未保持，正在复核平台全部待办。')
        self.navigate(current_entry_url())
        tasks = self.read_tasks(complete_scope=True)
        if any(t.uid == task.uid for t in tasks):
            raise NeedsAttention('目标任务仍在平台待办列表中，已保留当前项，请稍后继续。')
        return f'{prior}；刷新后全部待办{len(tasks)}项已核对，目标任务已移出待办'

    def recover(self, task: Task):
        if not task.url:
            raise NeedsAttention('任务入口尚未确定；重新读取后可继续。')
        self.emit('页面心跳异常，正在恢复当前任务。')
        if self.page.is_closed():
            self.page = self.context.new_page()
        self.navigate(task.url)
        return self.wait_video(task)
