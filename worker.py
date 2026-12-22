"""All Playwright objects live on one worker thread; GUI only sends commands."""
from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
import queue
import threading
import time

from browser_adapter import LoginBlocked, NeedsAttention, NotVideo, SiteAdapter, Stopped
from credentials import CredentialError, CredentialStore
from models import (Observation, QueueStore, Task, TaskQueue,
                    completion_confirmed, current_entry_url, normalized, resource_identity, valid_url)


class Worker(threading.Thread):
    def __init__(self, data_dir: Path):
        super().__init__(daemon=True, name='XiaoyaBrowserWorker')
        self.data_dir = Path(data_dir)
        self.commands = queue.Queue()
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.quit_event = threading.Event()
        self.context = self.browser = self.pw = self.adapter = None
        self.store = QueueStore(self.data_dir / 'queue.json')
        self.credentials = CredentialStore(self.data_dir / 'login.dat')
        self.queue = TaskQueue()
        self.authorize = None

    def log(self, text: str):
        entry = f'{datetime.now():%H:%M:%S}  {text}'
        self.events.put(('log', entry))
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with (self.data_dir / 'run.log').open('a', encoding='utf-8') as f:
            f.write(entry + '\n')

    def publish(self):
        if not (self.data_dir / 'account-switch.pending').exists():
            self.store.save(self.queue)
        self.events.put(('queue', {'tasks': [dict(asdict(t), uid=t.uid, playable=t.playable, done=t.done)
                                             for t in self.queue.tasks], 'current_id': self.queue.current_id}))

    def ensure_browser(self):
        from playwright.sync_api import sync_playwright
        if self.context:
            try:
                if self.context.pages:
                    if not self.adapter or self.adapter.page.is_closed():
                        self.adapter = SiteAdapter(self.context, self.context.pages[0], self.stop_event, self.log, self.credentials.load)
                    self.adapter.expected_account = self.queue.account_key
                    return self.adapter
            except Exception:
                pass
            try:
                self.context.close()
            except Exception:
                pass
            self.context = None
        if not self.pw:
            self.pw = sync_playwright().start()
        profile = self.data_dir / 'browser'
        profile.mkdir(parents=True, exist_ok=True)
        try:
            self.context = self.pw.chromium.launch_persistent_context(
                user_data_dir=str(profile), channel='msedge', headless=False,
                viewport=None, locale='zh-CN', no_viewport=True,
                chromium_sandbox=True,
                args=['--start-maximized', '--disable-background-timer-throttling',
                      '--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding'], accept_downloads=False,
            )
        except Exception as exc:
            raise NeedsAttention('专用浏览器无法启动。请确认已安装 Edge，并关闭同一实例的旧浏览器后重试。') from exc
        page = self.context.pages[0] if self.context.pages else self.context.new_page()
        self.adapter = SiteAdapter(self.context, page, self.stop_event, self.log, self.credentials.load)
        self.adapter.expected_account = self.queue.account_key
        return self.adapter

    def run(self):
        try:
            try:
                self.check_switch_recovery()
                self.queue = self.store.load()
                self.publish()
            except Exception as exc:
                self.events.put(('error', f'本机队列未能读取，文件已保留：{exc}'))
                return
            while not self.quit_event.is_set():
                try:
                    command, payload = self.commands.get(timeout=.5)
                except queue.Empty:
                    continue
                if command == 'quit':
                    break
                self.stop_event.clear()
                self.events.put(('busy', True))
                quiz_command = command.startswith('quiz_')
                try:
                    self.execute_with_recovery(command, payload)
                except Stopped:
                    if quiz_command:
                        self.report_quiz_interruption('已暂停，可重读当前题卷继续', '已停止答题。')
                    else:
                        self.mark_interrupted('已暂停')
                        self.log('已停止，当前任务与已确认完成项已保存。')
                except Exception as exc:
                    # Never serialize credentials, cookie contents, response bodies or stack dumps to GUI.
                    from playwright.sync_api import Error as PlaywrightError
                    msg = ('网页操作未成功；请检查专用浏览器页面或网络后继续，当前断点已保留。'
                           if isinstance(exc, PlaywrightError) else str(exc))
                    if quiz_command:
                        if isinstance(exc, OSError):
                            msg = '读取或保存本机答题资料失败，请检查资料目录。'
                        self.report_quiz_interruption('需恢复，请重读当前题卷', msg, error=True)
                    else:
                        self.mark_interrupted('待恢复')
                        self.log(msg)
                        self.events.put(('error', msg))
                finally:
                    if command == 'run' and self.adapter:
                        try:
                            self.adapter.pause()
                        except Exception:
                            pass
                    try:
                        self.publish()
                    except OSError:
                        event = 'quiz_error' if quiz_command else 'error'
                        self.events.put((event, '本机队列保存失败，请检查软件目录是否可写。'))
                    finally:
                        self.events.put(('busy', False))
        finally:
            if self.context:
                try:
                    self.context.close()
                except Exception:
                    pass
            if self.pw:
                self.pw.stop()
            self.events.put(('closed', None))

    def report_quiz_interruption(self, state, message, *, error=False):
        quiz = getattr(self, 'quiz', None)
        if quiz and quiz.paper and quiz.paper.state in ('正在生成建议', '正在填写'):
            quiz.paper.state = state
            try:
                quiz.save()
            except OSError:
                self.events.put(('quiz_error', '本机答题记录保存失败，请检查软件目录是否可写。'))
        try:
            self.log(message)
        except OSError:
            pass  # log() has already sent its status event to the UI.
        if error:
            self.events.put(('quiz_error', message))

    def quiz_workflow(self):
        if not hasattr(self, 'quiz'):
            from quiz_workflow import QuizWorkflow
            self.quiz = QuizWorkflow(self)
        return self.quiz

    def merge_read_tasks(self, tasks):
        incoming_ids = {t.uid for t in tasks}
        for task in self.queue.tasks:
            if task.done and task.uid in incoming_ids:
                task.state = '待重新核验'
                task.exit_verified_at = ''
                task.review_error = '平台待办重新出现此任务，已移回待办等待核实。'
        added = self.queue.merge(tasks)
        self.publish()
        self.log(f'当前列表读取 {len(tasks)} 项，新增 {added} 项；可自动播放视频 {sum(t.playable for t in tasks)} 项。')

    def read_queues(self):
        quiz = self.quiz_workflow()
        self.log('步骤1/2：打开本实例浏览器并检查登录。')
        with quiz.course_home(quiz.page, foreground=True) as site:
            self.log('步骤2/2：读取待办，更新自主观看与测验队列。')
            tasks = site.read_completable_tasks()
            self.check_account(site)

        # Older releases could save assignments in the playback queue.
        self.queue.tasks[:] = [task for task in self.queue.tasks if normalized(task.kind) == '自主观看']
        if self.queue.current_id not in {task.uid for task in self.queue.tasks}:
            self.queue.current_id = ''
        self.merge_read_tasks([task for task in tasks if normalized(task.kind) == '自主观看'])
        count = quiz.update_tasks(tasks)
        self.log(f'队列已就绪：已选中未完成自主观看任务。AI 答题已更新 {count} 项测验或作业。')

    def handle(self, command: str, payload):
        self.check_switch_recovery()
        if command.startswith('quiz_'):
            if callable(self.authorize):
                self.authorize()
            return self.quiz_workflow().handle(command, payload)
        if command in ('open', 'read', 'run', 'review', 'switch_account', 'account_rebind') and callable(self.authorize):
            self.authorize()
        if command == 'account_rebind':
            site = self.ensure_browser()
            previous = self.queue.account_key
            site.expected_account = ''
            try:
                site.navigate(current_entry_url())
                current = site.account_key()
                if previous.startswith('uid:') and current != previous:
                    raise LoginBlocked('平台确认是另一账号，不能用修复绑定覆盖原队列；请核对原账号。')
                if previous and previous != current:
                    backup = self.data_dir / ('queue-before-rebind-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.json')
                    QueueStore(backup).save(self.queue)
                    self.account_aliases = getattr(self, 'account_aliases', set()) | {previous}
                self.queue.account_key = current
                site.expected_account = current
                self.publish()
                self.log('本机账号绑定已核验，原任务、已完成记录和播放断点均保留；可以继续上次任务。')
            except Exception:
                site.expected_account = previous
                raise
        elif command == 'switch_account':
            self.switch_account(payload)
        elif command == 'open':
            site = self.ensure_browser()
            site.navigate(current_entry_url())
            site.page.bring_to_front()
            self.log('专用浏览器已就绪，可以读取待办队列。')
        elif command == 'read':
            site = self.ensure_browser()
            tasks = site.read_tasks()
            self.check_account(site)
            self.merge_read_tasks(tasks)
        elif command == 'edit':
            action, ids = payload
            if action in ('up', 'down'):
                self.queue.move(ids, -1 if action == 'up' else 1)
            elif action == 'remove':
                for t in self.queue.tasks:
                    if t.uid in ids:
                        t.removed = True
            elif action == 'restore':
                for t in self.queue.tasks:
                    t.removed = False
            elif action == 'reset':
                for t in self.queue.tasks:
                    if t.uid in ids:
                        t.state, t.evidence = '待处理', ''
            self.publish()
        elif command == 'run':
            ids, rate, experimental, preview = payload
            tasks = self.queue.pending(ids)
            if not tasks:
                raise NeedsAttention('所选队列没有待播放的视频。请读取任务并选择未完成视频。')
            if preview:
                tasks = tasks[:1]
            site = self.ensure_browser()
            site.navigate(current_entry_url())
            self.check_account(site)
            for task in tasks:
                site.checkpoint()
                self.study(task, rate, experimental, preview)
            if not preview:
                completed = [t for t in tasks if t.done and t.exit_verified_at]
                if completed:
                    self.log('本轮执行结束，正在从平台待办再次复查已完成任务。')
                    self.review_after_exit(completed)
                self.queue.current_id = ''
                self.log(f'本轮结束：{len(completed)}项已核实归档；未完成或未选择的任务继续保留在待办。')
        elif command == 'review':
            ids = set(payload or [])
            tasks = [t for t in self.queue.tasks if (not ids or t.uid in ids)
                     and (t.done or t.state in ('待离页复核', '待重新核验')) and t.evidence]
            if not tasks:
                raise NeedsAttention('没有可复查的完成记录。')
            self.review_after_exit(tasks)
        elif command == 'current':
            site = self.ensure_browser()
            obs = site.observe()
            self.events.put(('observation', asdict(obs)))
            self.log(f'当前：{obs.title or "未打开视频任务"}；平台已观看 {obs.progress if obs.progress is not None else "未知"}%。')

    def check_account(self, site):
        verify = getattr(type(site), 'verify_account', None)
        if callable(verify):
            previous = self.queue.account_key
            key = site.verify_account(self.queue.account_key)
            if previous and previous != key:
                self.account_aliases = getattr(self, 'account_aliases', set()) | {previous}
            self.queue.account_key = key
            site.expected_account = key
            return
        key = site.account_key()
        if self.queue.account_key and key != self.queue.account_key:
            raise NeedsAttention('当前登录资料与这个实例保存的队列不一致。请在“登录设置”中点击“切换账号并登录”（会备份旧记录），或在另一个实例中登录新账号。')
        self.queue.account_key = key
        site.expected_account = key

    def execute_with_recovery(self, command, payload):
        from browser_adapter import AccountNotReady
        from playwright.sync_api import Error as PlaywrightError
        for attempt in range(3):
            try:
                return self.handle(command, payload)
            except (AccountNotReady, PlaywrightError):
                if command not in ('run', 'read', 'open', 'login_read', 'review') or attempt == 2:
                    raise
                if self.stop_event.is_set():
                    raise Stopped()
                self.publish()
                self.log('页面或登录资料暂未就绪，正在恢复（%d/2）；核对账号后继续原任务。' % (attempt + 1))
                # Re-enter the original command with its original selected IDs.
                # Pending() excludes completed tasks and retains the current one.
                if self.adapter:
                    self.adapter.wait(1)

    def check_switch_recovery(self):
        if (self.data_dir / 'account-switch.pending').exists():
            raise NeedsAttention('上次账号切换未完成，已暂停以保护旧资料。请从account-backups还原完整备份后移除account-switch.pending；不要混用两个账号的文件。')

    def switch_account(self, credentials):
        from account_switch import prepare_switch
        self.check_switch_recovery()

        def close_browser():
            if self.context is not None:
                try:
                    self.context.close()
                except Exception:
                    raise NeedsAttention('旧专用浏览器未能关闭，原队列和登录资料已保留；关闭此实例浏览器后重试。') from None
            self.context = self.browser = self.adapter = None

        # Preserve in-memory removals/history/checkpoints before the backup.
        self.store.save(self.queue)
        backup = prepare_switch(self.data_dir, credentials, close_browser)
        self.queue = TaskQueue()
        self.account_aliases = set()
        if hasattr(self, 'quiz'):
            del self.quiz
            self.events.put(('quiz_tasks', []))
            self.events.put(('quiz', {'questions': []}))
        self.publish()
        self.log('已切换为新的独立登录会话；原队列、登录资料和浏览器已备份到account-backups/' + backup.name + '。')

    def complete_task(self, task: Task, evidence: str):
        if not evidence or not evidence.strip():
            raise NeedsAttention('没有平台完成证据，不能归入已完成。')
        task.evidence = evidence
        task.state = '待离页复核'
        task.exit_verified_at = ''
        task.review_error = ''
        self.publish()

    def review_after_exit(self, tasks: list[Task]):
        """Require prior explicit evidence AND a fresh, full platform pending list."""
        if not tasks:
            return
        for task in tasks:
            if not task.evidence.strip() or not valid_url(task.url, resource=True):
                raise NeedsAttention('缺少完成证据或资源地址，保留原任务，不能仅凭待办缺失归档。')
        site = self.ensure_browser()
        try:
            site.checkpoint()
            site.navigate(current_entry_url())
            self.check_account(site)
            pending = site.read_tasks(complete_scope=True)
            self.check_account(site)
        except Exception:
            for task in tasks:
                task.review_error = '平台完整待办未能读取，完成记录尚未通过本次离页复查。'
            self.publish()
            raise
        pending_ids = {t.uid for t in pending}
        failed = []
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        for task in tasks:
            if task.uid in pending_ids:
                task.state = '待重新核验'
                task.exit_verified_at = ''
                task.review_error = '离开资源后复查时，平台待办仍包含此任务。'
                failed.append(task)
            else:
                completed_at = task.completed_at or now
                evidence = task.evidence
                if '离页复核' not in evidence:
                    evidence += '；离页复核：已核对平台全部待办，目标任务已移出'
                self.queue.mark_done(task, evidence)
                task.completed_at = completed_at
                task.exit_verified_at = now
                task.review_error = ''
                self.log('离页复查通过，已移入“已完成”：' + task.title)
        if failed:
            self.queue.current_id = failed[0].uid
        self.publish()
        if failed:
            raise NeedsAttention(f'{len(failed)}项任务仍在平台待办，已保留到待办队列，未继续下一项。')

    def mark_interrupted(self, state):
        for task in self.queue.tasks:
            if task.uid == self.queue.current_id and not task.done:
                task.state = '待重新核验' if task.review_error else state

    def study(self, task: Task, rate: float, experimental: bool, preview: bool):
        site = self.adapter
        self.queue.current_id = task.uid
        task.state = '正在进入'
        self.publish()
        self.log(f'进入：{task.title}')
        site.open_task(task)
        self.publish()  # Persist the exact resource URL immediately for recovery.
        try:
            obs = site.wait_video(task)
        except NotVideo as exc:
            task.state = '需手动处理'
            self.publish()
            self.log(str(exc))
            return
        if not obs.completed and obs.visibility != 'hidden':
            site.play()
            site.wait(.5)
            actual_rate = site.set_speed(rate, experimental)
        else:
            actual_rate = obs.rate
        task.state = '正在播放'
        self.publish()
        start = last_motion = last_progress = time.monotonic()
        prev_time = obs.current
        prev_percent = obs.progress
        samples: list[Observation] = []
        recoveries = 0
        last_confirm = -1000.
        ended_since = None
        preview_started = None
        hidden_since = None
        while True:
            site.checkpoint()
            now = time.monotonic()
            if now - start - (now - hidden_since if hidden_since is not None else 0) > 6 * 3600:
                raise NeedsAttention('单个任务运行超过6小时，已保留断点并停止，请检查平台。')
            try:
                if site.is_login():
                    site.wait_login(task.url)
                    resumed = site.wait_video(task)
                    if not resumed.completed and resumed.visibility != 'hidden':
                        site.play()
                        site.wait(.5)
                        actual_rate = site.set_speed(rate, experimental)
                    samples.clear()
                    last_motion = last_progress = now = time.monotonic()
                obs = site.observe()
                if not obs.matches(task) or resource_identity(site.page.url) != resource_identity(task.url):
                    raise NeedsAttention('当前页面与队列任务不一致。')
                if not obs.has_video and not obs.completed:
                    raise NeedsAttention('视频播放器未就绪。')
                if obs.error:
                    raise NeedsAttention(obs.error)
            except (Stopped, LoginBlocked, CredentialError):
                raise
            except Exception:
                site.checkpoint()
                if recoveries >= 2:
                    raise NeedsAttention('页面或播放器连续恢复失败，已暂停队列；修复后从当前任务继续。')
                recoveries += 1
                site.wait(2 * recoveries)
                site = self.ensure_browser()
                site.expected_account = self.queue.account_key
                obs = site.recover(task)
                self.adapter = site
                if not obs.completed and obs.visibility != 'hidden':
                    site.play()
                    site.wait(.5)
                    actual_rate = site.set_speed(rate, experimental)
                samples.clear()
                last_motion = last_progress = now = time.monotonic()
            if obs.visibility == 'hidden':
                if hidden_since is None:
                    hidden_since = now
                    task.state = '后台等待（切回后续播）'
                    self.publish()
                    self.log('平台页面已隐藏，保留当前任务等待窗口可见；不会抢占其他账号窗口。')
                    site.pause()
                samples.clear()
                site.wait(2)
                continue
            if hidden_since is not None:
                waiting = now - hidden_since
                start += waiting
                if preview_started is not None:
                    preview_started += waiting
                hidden_since = None
                last_motion = last_progress = now
                prev_time = obs.current
                prev_percent = obs.progress
                ended_since = None
                task.state = '正在播放'
                self.publish()
                self.log('窗口已恢复可见，继续刚才的任务。')
                if not obs.completed and not obs.ended:
                    site.play()
                    site.wait(.5)
                    actual_rate = site.set_speed(rate, experimental)
            if obs.current > prev_time + .1:
                last_motion = now
                if preview_started is None:
                    preview_started = now
            if obs.progress is not None and (prev_percent is None or obs.progress > prev_percent):
                last_progress = now
                prev_percent = obs.progress
            prev_time = obs.current
            task.progress = obs.progress
            self.events.put(('observation', asdict(obs)))
            self.events.put(('task_progress', (task.uid, obs.progress)))
            if preview and preview_started is not None and now - preview_started >= 10:
                site.pause()
                task.state = '测试结束（未记完成）'
                self.publish()
                self.log('10秒测试已结束并暂停视频；已保存任务位置，不改变平台完成状态。')
                return
            samples.append(obs)
            samples = samples[-2:]
            evidence = completion_confirmed(task, samples)
            if evidence:
                task.state = '正在核实'
                self.publish()
                evidence = site.verify_finished(task, samples)
                if preview:
                    task.state = '测试结束（平台原已完成）'
                    return
                self.queue.mark_done(task, evidence)
                self.publish()
                self.log(f'已确认平台完成并刷新核实：{task.title}')
                site.navigate(current_entry_url())
                return
            if not preview and (obs.ended or (obs.progress is not None and obs.progress >= 99.5)):
                if now - last_confirm >= 30:
                    site.confirm_completion()
                    last_confirm = now
                    self.log('正在通过页面“点我完成任务”核实平台是否已允许完成。')
                if obs.ended:
                    ended_since = ended_since or now
                    if now - ended_since > 150:
                        raise NeedsAttention('视频已结束，但平台尚未确认任务完成；当前项保留，未进入下一项。')
            if obs.paused and not obs.ended and not obs.completed:
                site.play()
            if not obs.ended and not obs.completed and now - last_motion > 90:
                if recoveries >= 2:
                    raise NeedsAttention('播放长时间没有推进，恢复次数已用完，请检查网络或平台提示。')
                recoveries += 1
                site = self.ensure_browser()
                site.expected_account = self.queue.account_key
                recovered = site.recover(task)
                if not recovered.completed and recovered.visibility != 'hidden':
                    site.play()
                    site.wait(.5)
                    actual_rate = site.set_speed(1, False)
                last_motion = now
                samples.clear()
            if actual_rate > 2 and now - last_progress > 150 and obs.current > 10 and not obs.completed:
                self.log('实验倍速下平台进度长时间未增长，回退到1倍播放。')
                actual_rate = site.set_speed(1, False)
                last_progress = now
            if int(now - start) % 20 < 2:
                self.publish()
            site.wait(2)
