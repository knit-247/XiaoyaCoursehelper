"""Additive compatibility layer for XiaoyaCourseHelper 0.2.0.

Normal form sign-in and playback only. Existing completion evidence, visibility
handling, account checks and queue persistence remain authoritative.
"""
import re
import time
import unicodedata
from dataclasses import asdict, replace
from urllib.parse import urlsplit

VERSION = '0.9.1'
EXECUTABLE = 'XiaoyaCourseHelper-v%s.exe' % VERSION


def visible_unique(locator):
    matches = [locator.nth(index) for index in range(locator.count()) if locator.nth(index).is_visible()]
    return matches[0] if len(matches) == 1 else None


VIDEO_NAME = re.compile(r'\.(mp4|m4v|webm|mov|mkv|avi)(?:$|[\s?#])', re.I)


def identity_text(value):
    """Compare presentation variants without changing persisted queue IDs."""
    text = unicodedata.normalize('NFKC', value or '')
    return ''.join(c for c in text if not c.isspace() and unicodedata.category(c) != 'Cf')


def save_login_settings(store, credentials):
    """Verify persistence in this instance without logging any credentials."""
    from credentials import CredentialError
    store.save(credentials)
    saved = store.load()
    if (saved is None or saved.username != credentials.username.strip()
            or saved.password != credentials.password or saved.enabled != credentials.enabled):
        raise CredentialError('登录资料保存后校验失败，请重新保存。')


def resource_header(fields, expected, page_url):
    titles = [fields.get('title', ''), fields.get('titleText', '')]
    title = next((t for t in titles if expected and identity_text(t) == identity_text(expected.title)), None)
    title = title or next((t for t in titles if t), '')
    course_path = '/'.join(urlsplit(page_url).path.split('/')[:5])
    links = [c for c in fields.get('crumbs', [])
             if c.get('href') and urlsplit(c['href']).hostname == urlsplit(page_url).hostname
             and urlsplit(c['href']).path.rstrip('/') == course_path]
    candidates = [v for c in links for v in (c.get('title', ''), c.get('text', '')) if v]
    # A link explicitly identifying this course outranks other breadcrumb
    # titles (chapter, resource category, or resource name).
    if not candidates:
        candidates = [v for c in fields.get('crumbs', []) for v in (c.get('title', ''), c.get('text', '')) if v]
        candidates += fields.get('labels', [])
    course = next((c for c in candidates if expected and identity_text(c) == identity_text(expected.course)), None)
    return title, course or (candidates[0] if candidates else '')


def install_resources(models, browser, workers):
    """Use platform task type and completion evidence, independent of file type."""
    Site = browser.SiteAdapter
    old_observe, old_speed, old_wait_video = Site.observe, Site.set_speed, Site.wait_video
    old_read = Site.read_tasks
    old_verify = Site.verify_finished

    class ResourceMismatch(browser.NeedsAttention):
        pass
    class VideoProgressHold(browser.NeedsAttention):
        pass
    browser.ResourceMismatch = ResourceMismatch
    browser.VideoProgressHold = VideoProgressHold
    models.Observation.matches = lambda obs, task: (identity_text(obs.title) == identity_text(task.title)
                                                   and identity_text(obs.course) == identity_text(task.course))
    models.Task.playable = property(lambda task: models.normalized(task.kind) == models.normalized('自主观看')
                                   and not task.ambiguous)

    def read_tasks(self, complete_scope=False):
        tasks = old_read(self, complete_scope=complete_scope)
        # Full-scope reads are also used by the original video's refresh
        # verification; keep that coverage check intact.
        if complete_scope: return tasks
        selected = [t for t in tasks if models.normalized(t.kind) == models.normalized('自主观看')]
        self.emit('已读取自主观看%d项；其余%d项作业、测验等不加入播放队列。' % (len(selected), len(tasks) - len(selected)))
        return selected

    def observe(self):
        obs = old_observe(self)
        fields = self.page.evaluate('''() => {
                const h = document.querySelector('.group-resource-header');
                const t = h?.querySelector('.header-file');
                const crumbs = [...(h?.querySelectorAll('.header-title-path, .header-title-path [title], .header-title-path a, a[href]') || [])];
                const labels = [];
                if (h) {
                    const walker = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
                    let n; while (n = walker.nextNode()) {
                        const value = n.textContent.trim(); if (value) labels.push(value);
                    }
                }
                return {title: t?.getAttribute('title') || t?.innerText?.trim() || '',
                        titleText: t?.innerText?.trim() || '', labels,
                        crumbs: crumbs.map(c => ({title: c.getAttribute('title') || '',
                          text: c.innerText?.trim() || '', href: c.href || ''}))};
            }''')
        title, course = resource_header(fields, getattr(self, '_resource_expected', None), self.page.url)
        return replace(obs, title=title or obs.title, course=course or obs.course)

    def checked(self, task):
        if self.page.context is not self.context:
            raise ResourceMismatch('资源窗口不属于本实例的独立浏览器，已停止跨窗口操作。')
        obs = self.observe()
        if not obs.title or not obs.course:
            raise browser.NeedsAttention('资源标题或课程尚未读取到，等待页面恢复。')
        if not models.valid_url(self.page.url, resource=True) or not obs.matches(task):
            detail = ('课程不一致' if identity_text(obs.course) != identity_text(task.course) else '资源名称不一致')
            signature = (task.uid, obs.title, obs.course)
            if getattr(self, '_last_mismatch', None) != signature:
                self._last_mismatch = signature
                self.emit('匹配核查：队列课程[%s]，页面课程[%s]；队列资源[%s]，页面资源[%s]。' %
                          tuple(v[:180] for v in (task.course, obs.course, task.title, obs.title)))
            raise ResourceMismatch(detail + '；本实例队列已保留，请核对页面。')
        if task.url and models.resource_identity(task.url) != models.resource_identity(self.page.url):
            raise ResourceMismatch('当前资源地址与本任务断点不一致，已停止。')
        return obs

    def baseline(self, task, obs=None):
        if obs is None:
            self.wait(.5)
            obs = checked(self, task)
        cached = task.progress
        if obs.progress is not None:
            task.progress = obs.progress
        progress = '平台未显示百分比' if obs.progress is None else '%g%%' % obs.progress
        position = '；视频位置%g/%g秒' % (obs.current, obs.duration) if obs.has_video else '；非视频资源'
        self.emit('起始核实：课程和资源一致；观看进度%s%s；完成图标%s。' % (
            progress, position, '✅' if obs.completed else '未完成'))
        if cached is not None and obs.progress is not None and cached != obs.progress:
            self.emit('本地旧进度为%g%%，已采用当前页面实际进度；已有进度不会清零。' % cached)
        return obs

    def open_task(self, task, *, complete_scope=False):
        self.checkpoint()
        if self.page.context is not self.context:
            raise ResourceMismatch('资源窗口不属于本实例的独立浏览器，已停止跨窗口操作。')
        self._resource_expected = task
        if getattr(self, '_resource_preopened', None) == task.uid:
            self._resource_preopened = None
            return checked(self, task)
        previous = set(self.context.pages)
        origin = self.page
        if task.url:
            self.navigate(task.url)
        else:
            dialog = self.open_tasks(complete_scope=True) if complete_scope else self.open_tasks()
            cards = dialog.locator('.gutter-row').filter(has=self.page.locator('.ta_cardheader'))
            matches = []
            for index in range(cards.count()):
                self.checkpoint()
                row = cards.nth(index)
                title, course = row.locator('a.group-resource-link'), row.locator('a.group_link')
                if title.count() != 1 or course.count() != 1: continue
                if (identity_text(title.inner_text()) == identity_text(task.title)
                    and identity_text(course.get_attribute('title') or course.inner_text()) == identity_text(task.course)
                    and models.normalized(row.locator('.xy_taskCard_bottom span').inner_text()) == models.normalized(task.deadline)):
                    matches.append(title)
            if len(matches) != 1:
                raise ResourceMismatch('待办中匹配到%d项目标资源，请重新读取并核对；没有把缺失视为完成。' % len(matches))
            matches[0].click(timeout=15000, no_wait_after=True)
        deadline = time.monotonic() + 45
        login_resumed = False
        mismatch_since = None
        while time.monotonic() < deadline:
            self.checkpoint()
            # Only inspect newly opened tabs in this instance's own context.
            # Do not steal existing tabs or attach another instance's browser.
            candidates = [p for p in self.context.pages if p not in previous and not p.is_closed()
                          and models.valid_url(p.url, resource=True)]
            ready = []
            for page in candidates:
                header = page.locator('.group-resource-header .header-file')
                if header.count() == 1 and identity_text(header.get_attribute('title') or header.inner_text()) == identity_text(task.title):
                    ready.append(page)
            if len(ready) > 1:
                raise ResourceMismatch('本实例出现多个同名资源标签页，请保留正确的一页后重试。')
            if ready:
                self.page = ready[0]
                self.emit('已接续本次点击新开的资源标签页。')
            if self.is_login():
                if login_resumed: raise browser.NeedsAttention('登录返回后仍未打开任务，请检查平台登录状态。')
                self.wait_login(task.url or models.ENTRY_URL)
                login_resumed = True
                if not task.url: return open_task(self, task, complete_scope=complete_scope)
            if not self.page.is_closed() and models.valid_url(self.page.url, resource=True):
                header = self.page.locator('.group-resource-header .header-file')
                if header.count() and identity_text(header.first.get_attribute('title') or header.first.inner_text()) == identity_text(task.title):
                    try: obs = checked(self, task)
                    except ResourceMismatch:
                        if mismatch_since is None: mismatch_since = time.monotonic()
                        if time.monotonic() - mismatch_since >= getattr(self, '_identity_wait_seconds', 8): raise
                        self.wait(.5)
                        continue
                    task.url = self.page.url
                    result = baseline(self, task, obs if VIDEO_NAME.search(task.title) else None)
                    if origin is not self.page and not origin.is_closed() and origin.url == models.ENTRY_URL:
                        origin.close()
                    return result
            self.wait(.5)
        raise browser.NeedsAttention('45秒内未识别目标资源；请核对页面标题和课程。进入重试最多两次。')

    def set_speed(self, rate, experimental):
        # 4x is available without the advanced-speed checkbox. Read back the
        # applied playback rate; the platform's progress remains authoritative.
        current = self.observe()
        # Apply standard 2× and 4× rates even when the player menu is hidden.
        actual = current.rate if current.has_video and abs(current.rate - rate) < .001 else old_speed(
            self, rate, experimental or rate in (2, 4) or (current.has_video and current.rate > 1 and rate == 1))
        if rate == 4:
            self.emit('请求4倍速；播放器实际速度为%g倍，完成仍以平台进度为准。' % actual)
        return actual

    def wait_video(self, task, *args, **kwargs):
        return baseline(self, task, old_wait_video(self, task, *args, **kwargs))

    def replay_video(self, task):
        obs = checked(self, task)
        if not obs.has_video or not obs.ended: return False
        videos = self.page.locator('.ali_player_wrapper video')
        if videos.count() != 1:
            return False
        play_event = videos.evaluate_handle('''v => {
            const flag = {started: false, controller: new AbortController()};
            v.addEventListener('playing', () => {flag.started = true;},
                {once: true, signal: flag.controller.signal});
            return flag;
        }''')

        def started():
            self.wait(.5)
            latest = checked(self, task)
            return (latest.has_video and not latest.ended and not latest.paused
                    or play_event.evaluate('flag => flag.started'))

        try:
            player = visible_unique(self.page.locator('.prism-player'))
            if player is not None: player.hover(timeout=3000)
            for selector in ('.prism-replay-btn', '.prism-big-play-btn', '.prism-play-btn'):
                control = visible_unique(self.page.locator(selector))
                if control is None: continue
                control.click(timeout=5000)
                if started(): return True
            # Normal HTML media replay starts another playback cycle at EOF.
            videos.evaluate_all('''videos => {
                const v = videos[0]; if (v.ended) v.play().catch(() => {});
            }''')
            return started()
        finally:
            from playwright.sync_api import Error as PlaywrightError
            try:
                play_event.evaluate('flag => flag.controller.abort()')
                play_event.dispose()
            except PlaywrightError:
                pass

    def verify(self, task, samples):
        if samples and (samples[-1].has_video or VIDEO_NAME.search(task.title)):
            return old_verify(self, task, samples)
        if not models.completion_confirmed(task, samples):
            raise browser.NeedsAttention('缺少连续的平台✅证据，当前任务保留。')
        continuous = getattr(self, '_continuous_reading_task', None) == task.uid
        if continuous:
            self.emit('连续阅读任务已显示✅，保持当前页面复核，避免刷新重置计时。')
        else:
            self.emit('非视频任务已显示✅，正在刷新复核。')
            self.navigate(task.url)
        confirmed = []
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            self.checkpoint()
            obs = checked(self, task)
            confirmed.append(obs)
            if models.completion_confirmed(task, confirmed):
                return ('当前页连续复核：' if continuous else '刷新后确认：') + obs.complete_evidence
            self.wait(1)
        raise browser.NeedsAttention('平台未稳定显示✅，保留本任务，暂不进入下一项。')

    def reading_status(self):
        # Article/PPT contents can mention arbitrary durations. Only platform
        # controls are a source of timing requirements.
        return self.page.locator('.group-resource-header').inner_text(timeout=3000)

    def reading_session(self):
        return self.page.evaluate('String(performance.timeOrigin)')

    def prepare_reading(self):
        self.checkpoint()
        panel = visible_unique(self.page.locator('.ant-result').filter(has_text='文件预览确认'))
        if panel is None:
            title = visible_unique(self.page.get_by_text('文件预览确认', exact=True))
            if title is not None:
                candidate = title
                for _ in range(4):
                    candidate = candidate.locator('..')
                    if candidate.evaluate('(el)=>el===document.body || el===document.documentElement'): break
                    if candidate.get_by_role('button', name='确定', exact=True).count() == 1:
                        panel = candidate
                        break
        if panel is None: return False
        button = visible_unique(panel.get_by_role('button', name='确定', exact=True))
        if button is None or not button.is_enabled(): return False
        button.click(timeout=5000)
        self.emit('已确认当前文件预览；继续在本资料页面核验平台要求的观看时长。')
        return True

    def completion_available(self):
        button = visible_unique(self.page.locator('.btn_content').filter(has_text='点我完成任务'))
        return (button is not None and button.is_enabled()
                and button.get_attribute('aria-disabled') != 'true'
                and not re.search(r'(^|[\s_-])disabled([\s_-]|$)', button.get_attribute('class') or ''))

    def confirm_completion(self):
        self.checkpoint()
        header = self.page.locator('.group-resource-header')
        control = visible_unique(header.locator('.ta_icon_btn').filter(has_text='点我完成任务'))
        if control is None:
            control = visible_unique(header.locator('.btn_content').filter(has_text='点我完成任务'))
        if (control is None or not control.is_enabled() or control.get_attribute('aria-disabled') == 'true'
                or re.search(r'(^|[\s_-])disabled([\s_-]|$)', control.get_attribute('class') or '')):
            return False
        control.click(timeout=5000)
        self.emit('已点击页面完成按钮，等待平台确认；时间不足会留在当前资料继续等待。')
        return True

    def completion_feedback(self):
        notices = self.page.locator('[role="dialog"]:visible, .ant-modal:visible, .ant-message-notice-content:visible, .ant-notification-notice:visible')
        for index in range(notices.count()):
            notice = notices.nth(index)
            text = notice.inner_text(timeout=2000)
            if insufficient_time(text):
                # Dismiss only this time-limit notice, using its normal button.
                button = visible_unique(notice.get_by_role('button', name=re.compile(r'^(确定|知道了|我知道了|好的|关闭)$')))
                if button is not None: button.click(timeout=3000)
                return text[:1200]
        return ''

    Site.observe, Site.open_task, Site.set_speed = observe, open_task, set_speed
    Site.read_tasks = read_tasks
    Site.wait_video = wait_video
    Site.replay_video = replay_video
    Site.checked_resource, Site.verify_finished, Site.reading_status = checked, verify, reading_status
    Site.completion_available = completion_available
    Site.confirm_completion = confirm_completion
    Site.completion_feedback = completion_feedback
    Site.prepare_reading, Site.reading_session = prepare_reading, reading_session
    old_log = workers.Worker.log
    def log(self, text):
        return old_log(self, text.replace('可自动播放视频', '可自动处理自主观看'))
    workers.Worker.log = log


DURATION = r'(?:\d+(?:\.\d+)?\s*(?:小时|分钟|分|秒)\s*)+'


def duration_seconds(text):
    parts = re.findall(r'(\d+(?:\.\d+)?)\s*(小时|分钟|分|秒)', text)
    return sum(float(n) * {'小时':3600, '分钟':60, '分':60, '秒':1}[unit] for n, unit in parts) if parts else None


def required_reading_seconds(text):
    """Parse explicit required-time labels only; percentages never imply time."""
    text = unicodedata.normalize('NFKC', text)
    match = re.search(r'(?:至少|需要|需|要求|规定|最低|时长要求)[^\n。；]{0,16}?(' + DURATION + ')', text)
    return duration_seconds(match[1]) if match else None


def insufficient_time(text):
    return bool(re.search(r'(?:观看|学习|阅读).{0,20}(?:不足|不够|未满|未达)|(?:不足|不够|未满|未达).{0,20}(?:观看|学习|阅读)', text))


def remaining_reading_seconds(text):
    match = re.search(r'(?:还需|剩余|还差|还要)[^\n。；]{0,12}?(' + DURATION + ')', unicodedata.normalize('NFKC', text))
    return duration_seconds(match[1]) if match else None


def reading_feedback(text):
    text = unicodedata.normalize('NFKC', text)
    studied = re.search(r'已(?:学习|观看|阅读)(?:时长|时间)?\s*[:：]?\s*(' + DURATION + ')', text)
    required = required_reading_seconds(text)
    remaining = remaining_reading_seconds(text)
    if remaining is not None and not re.search(r'至少|最低|规定|时长要求', text): required = None
    studied = duration_seconds(studied[1]) if studied else None
    if remaining is None and required is not None and studied is not None:
        remaining = max(0, required - studied)
    return {'required':required, 'studied':studied, 'remaining':remaining,
            'resets':bool(re.search(r'(刷新|离开).{0,24}重置|连续(?:观看|学习|阅读)', text))}


def study_video(worker, task, rate, experimental, preview):
    """Play normally; wait for real platform progress and bounded replay."""
    import models
    import browser_adapter as browser
    from playwright.sync_api import Error as PlaywrightError
    site = worker.adapter or worker.ensure_browser()
    worker.queue.current_id = task.uid
    task.state = '正在进入'
    worker.publish()
    worker.log('进入：' + task.title)
    site.open_task(task)
    worker.publish()
    try:
        obs = site.wait_video(task)
    except browser.NotVideo as exc:
        raise browser.NeedsAttention('视频播放器暂未就绪，保留当前断点并重试本项。') from exc
    fallback_rate = min(rate, 2.0)
    effective = rate
    actual_rate = obs.rate
    started = last_motion = last_progress = time.monotonic()
    previous_position, previous_progress = obs.current, obs.progress
    last_video = obs if obs.has_video else None
    samples = []
    eof_since = None
    replays = recoveries = 0
    hidden = False
    metadata_missing_since = None
    rate_guard_until = started
    slow_samples = rate_corrections = 0
    next_rate_correction = started
    preview_elapsed = 0
    last_tick = started
    last_save = started
    next_confirm = 0

    def validate_identity(current):
        if models.resource_identity(site.page.url) != models.resource_identity(task.url) or not models.valid_url(site.page.url, resource=True):
            raise browser.ResourceMismatch('视频页面与当前实例任务不一致；已保留队列。')
        if current.title and current.course and not current.matches(task):
            raise browser.ResourceMismatch('视频标题或课程与当前任务不一致；已保留队列。')

    def protect_short_tail(current):
        nonlocal effective
        remaining = current.duration - current.current
        if effective > fallback_rate and 0 < remaining / effective < 60:
            worker.log('当前剩余画面按所选倍速约%g秒，使用%g倍续播，给平台留出记录时间。'
                       % (remaining / effective, fallback_rate))
            effective = fallback_rate
            return True
        return False

    def start_visible(current):
        nonlocal actual_rate, rate_guard_until, eof_since, slow_samples
        validate_identity(current)
        if (not current.matches(task) or not current.has_video or current.visibility == 'hidden'
                or current.ended or current.progress == 100):
            return
        protect_short_tail(current)
        rate_guard_until = time.monotonic() + 5
        slow_samples = 0
        if effective == fallback_rate and current.rate > fallback_rate:
            actual_rate = site.set_speed(fallback_rate, False)
        play_started = time.monotonic()
        try:
            site.play()
            actual_rate = site.set_speed(effective, experimental or effective == 4)
        except (browser.NeedsAttention, PlaywrightError):
            # The player may finish in the time needed to open its settings.
            latest = site.observe()
            validate_identity(latest)
            elapsed = time.monotonic() - play_started
            tail_could_end = current.duration - current.current <= max(current.rate, effective) * elapsed + .25
            if not (latest.ended or latest.progress == 100 or (not latest.has_video and tail_could_end)):
                raise
            if not latest.has_video:
                eof_since = time.monotonic()

    def maintain_speed(current, now):
        nonlocal actual_rate, effective, slow_samples, rate_corrections, next_rate_correction
        actual_rate = current.rate
        if now <= rate_guard_until and protect_short_tail(current):
            actual_rate = site.set_speed(fallback_rate, False)
        if fallback_rate < 2 or actual_rate >= fallback_rate - .05:
            slow_samples = 0
            return
        slow_samples += 1
        if rate_corrections >= 2:
            if slow_samples == 2:
                worker.log('播放器仍把速度降到2倍以下，继续按页面实际速度播放。')
            return
        if slow_samples < 2 or now < next_rate_correction:
            return
        slow_samples = 0
        rate_corrections += 1
        next_rate_correction = now + 10
        effective = fallback_rate
        try:
            actual_rate = site.set_speed(fallback_rate, False)
        except (browser.NeedsAttention, PlaywrightError):
            worker.log('播放器暂未接受2倍速，按实际速度继续当前项。')
        else:
            worker.log('检测到播放器降速，自动尝试恢复2倍，当前实际倍速为%g倍。' % actual_rate)

    def may_be_finishing(current, seconds_since_sample):
        if current.ended or current.progress == 100:
            return True
        if current.has_video or not last_video:
            return False
        return (last_video.ended or eof_since is not None
                or last_video.duration > 0 and last_video.current > 0
                and last_video.duration - last_video.current <= last_video.rate * min(seconds_since_sample, 2) + .25)

    def publish_state(state):
        if task.state != state:
            task.state = state
            worker.publish()

    start_visible(obs)
    while time.monotonic() - started < 21600:
        site.checkpoint()
        now = time.monotonic()
        elapsed, last_tick = max(0, now - last_tick), now
        try:
            if site.is_login():
                samples.clear()
                site.wait_login(task.url)
                obs = site.wait_video(task)
                eof_since = None
                start_visible(obs)
                last_motion = last_progress = last_tick = time.monotonic()
                previous_position, previous_progress = obs.current, obs.progress
                last_video = obs if obs.has_video else None
                metadata_missing_since = None
                continue
            obs = site.observe()
            validate_identity(obs)
            if obs.visibility == 'hidden':
                if not hidden:
                    if obs.has_video and obs.matches(task):
                        site.pause()
                    worker.log('视频标签在后台，保留当前任务，切回后续播。')
                hidden = True
                metadata_missing_since = None
                samples.clear()
                publish_state('后台等待（切回后续播）')
                site.wait(1)
                continue
            finishing = may_be_finishing(obs, elapsed)
            if not obs.matches(task) or ((not obs.has_video or obs.error) and not finishing):
                if metadata_missing_since is None:
                    metadata_missing_since = now
                if now - metadata_missing_since < 5:
                    site.wait(1)
                    continue
                raise browser.NeedsAttention('视频页面资料仍未加载，重新核对当前任务。')
            metadata_missing_since = None
            if hidden:
                hidden = False
                last_motion = last_progress = now
                previous_position, previous_progress = obs.current, obs.progress
                worker.log('视频页已恢复可见，继续当前任务。')
                if eof_since is not None:
                    eof_since = now
                start_visible(obs)
                elapsed = 0
            if obs.current > previous_position + .1:
                last_motion = now
                preview_elapsed += elapsed
            if obs.progress is not None:
                if previous_progress is None or obs.progress > previous_progress:
                    last_progress = now
                previous_progress = obs.progress
                task.progress = obs.progress
            if obs.has_video:
                previous_position = obs.current
                last_video = obs
            worker.events.put(('observation', asdict(obs)))
            worker.events.put(('task_progress', (task.uid, task.progress)))
            if now - last_save >= 20:
                worker.publish()
                last_save = now
            progress_ready = obs.progress is not None and obs.progress >= 100
            if preview and (preview_elapsed >= 10 or obs.ended or obs.completed or (finishing and not obs.has_video)):
                site.pause()
                publish_state('测试结束（未记完成）')
                worker.log('试播已结束并暂停；未提交完成，未推进队列。')
                return
            samples.append(obs)
            samples = samples[-2:]
            if not progress_ready:
                samples.clear()
            if progress_ready and models.completion_confirmed(task, samples):
                publish_state('正在核实')
                evidence = site.verify_finished(task, samples)
                if callable(getattr(worker, 'complete_task', None)):
                    worker.complete_task(task, evidence)
                else:
                    worker.queue.mark_done(task, evidence)
                worker.publish()
                site.pause()
                worker.log('平台观看进度100%，完成状态复核通过：' + task.title)
                site.navigate(models.ENTRY_URL)
                return
            if progress_ready and not obs.completed and now >= next_confirm:
                site.confirm_completion()
                next_confirm = now + 15
                feedback = getattr(site, 'completion_feedback', None)
                if callable(feedback):
                    site.wait(.5)
                    if feedback(): worker.log('平台暂未允许完成，保持本项等待平台确认。')
            if obs.ended or (finishing and not obs.has_video) or (progress_ready and (obs.paused or obs.error)):
                if eof_since is None:
                    eof_since = now
                    worker.log('播放器结束或暂不可见，平台进度%s，正在等待回传。' %
                               ('%g%%' % task.progress if task.progress is not None else '暂未读取到'))
                publish_state('等待平台进度回传')
                grace = 60 if last_video and last_video.rate > 2 else 30
                settled = now - max(eof_since, last_progress) >= grace or now - eof_since >= 120
                if settled and not progress_ready and obs.ended:
                    if replays >= 2:
                        raise browser.VideoProgressHold('平台观看进度仍未到100%，本项已正常重播2次；断点已保留，请检查网络或平台。')
                    replays += 1
                    worker.log('平台进度未补齐，按%g倍重播当前视频（%d/2）。' % (fallback_rate, replays))
                    if abs(obs.rate - fallback_rate) >= .05:
                        actual_rate = site.set_speed(fallback_rate, False)
                    if not site.replay_video(task):
                        raise browser.VideoProgressHold('未能通过正常播放器启动重播；当前任务已保留，请检查播放页。')
                    effective = fallback_rate
                    fresh = site.observe()
                    validate_identity(fresh)
                    if fresh.has_video:
                        actual_rate = site.set_speed(effective, False)
                    last_video = fresh if fresh.has_video else last_video
                    previous_position, previous_progress = fresh.current, fresh.progress
                    eof_since = None
                    last_motion = last_progress = now
                    samples.clear()
                    publish_state('重播补传（%d/2）' % replays)
                elif progress_ready and now - eof_since >= 120:
                    raise browser.VideoProgressHold('平台进度已到100%，但完成图标仍未确认；保留本项等待检查。')
                elif not obs.has_video and now - eof_since >= 120:
                    raise browser.VideoProgressHold('平台进度尚未补齐，播放器仍未恢复。已保留当前断点。')
            else:
                eof_since = None
                publish_state('正在播放' if not replays else '重播补传（%d/2）' % replays)
                maintain_speed(obs, now)
                if obs.paused and not (obs.completed and progress_ready): site.play()
                if effective > fallback_rate and actual_rate > fallback_rate and now - last_progress >= 60:
                    effective = fallback_rate
                    actual_rate = site.set_speed(effective, False)
                    last_progress = now
                    worker.log('播放器在推进，但平台进度长时间未更新，已调整为%g倍。' % actual_rate)
                if now - last_motion >= 90:
                    raise browser.NeedsAttention('视频播放长时间没有推进，需要恢复当前任务。')
            site.wait(1)
        except (browser.ResourceMismatch, browser.LoginBlocked, browser.Stopped, browser.VideoProgressHold):
            raise
        except (browser.NeedsAttention, browser.NotVideo, PlaywrightError):
            # Exhausted EOF/replay is a terminal hold, not a reason to start
            # another enter/reload cycle and accidentally defeat the limit.
            if recoveries >= 2: raise
            recoveries += 1
            worker.log('视频页面读取或播放异常，恢复本项（%d/2），队列和平台进度保留。' % recoveries)
            site = worker.ensure_browser()
            site.navigate(models.ENTRY_URL)
            worker.check_account(site)
            fresh = site.recover(task) or site.wait_video(task)
            eof_since = None
            start_visible(fresh)
            last_motion = last_progress = last_tick = time.monotonic()
            previous_position, previous_progress = fresh.current, fresh.progress
            last_video = fresh if fresh.has_video else None
            metadata_missing_since = None
            samples.clear()
    raise browser.NeedsAttention('单个视频运行已达6小时，平台尚未完成；当前项与进度已保留。')


def study_resource(worker, task, rate, experimental, preview, video_study):
    import models
    import browser_adapter as browser
    if not task.playable:
        raise browser.NeedsAttention('仅自动处理平台标为“自主观看”的任务，请重新选择。')
    if VIDEO_NAME.search(task.title):
        return study_video(worker, task, rate, experimental, preview)
    site = worker.adapter or worker.ensure_browser()
    worker.queue.current_id = task.uid
    task.state = '正在进入'
    worker.publish()
    obs = site.open_task(task)
    worker.publish()
    if obs.has_video:
        site._resource_preopened = task.uid
        return study_video(worker, task, rate, experimental, preview)
    initial_feedback = site.completion_feedback() if not obs.completed else ''
    if not obs.completed: site.prepare_reading()
    session = site.reading_session()
    timed_reading = obs.progress is None
    continuous = timed_reading
    site._continuous_reading_task = task.uid if continuous else None
    reading_state = '连续阅读等待（无进度条）' if timed_reading else '正在观看资料'
    task.state = reading_state
    worker.publish()
    worker.log('等待自主观看资料：%s；单独读取本项时长要求，平台✅并复核后才继续。' % task.title)
    started = last = time.monotonic()
    visible_seconds = 0
    previously_visible = False
    samples = []
    read_errors = recoveries = 0
    requirement = None
    next_submit_visible = 2 if timed_reading else 0
    probed = False

    def apply_feedback(text):
        nonlocal requirement, next_submit_visible, probed, continuous
        policy = reading_feedback(text)
        if policy['required'] is not None: requirement = policy['required']
        continuous = continuous or policy['resets']
        if continuous: site._continuous_reading_task = task.uid
        remaining = policy['remaining']
        if remaining is None and requirement is not None and policy['studied'] is not None:
            remaining = max(0, requirement - policy['studied'])
        delay = remaining if remaining is not None else policy['required']
        # A missing duration only chooses a retry interval, never an assumed
        # task duration. Explicit platform time is specific to this resource.
        next_submit_visible = visible_seconds + (max(1, delay) + 1 if delay is not None else 30)
        probed = True
        samples.clear()
        worker.log('平台时长核验：最低%s；已学习%s；继续等待%s。保持当前资料，刷新或离开后重新计时。' % (
            '%g秒' % requirement if requirement is not None else '未给出',
            '%g秒' % policy['studied'] if policy['studied'] is not None else '未给出',
            '%g秒后核验' % delay if delay is not None else '30秒后再通过页面核验'))

    if initial_feedback: apply_feedback(initial_feedback)
    while time.monotonic() - started < 21600:
        site.checkpoint()
        now = time.monotonic()
        elapsed, last = max(0, now - last), now
        if site.is_login():
            samples.clear()
            site.wait_login(task.url)
            worker.check_account(site)
            site.navigate(task.url)
            last = time.monotonic()
            previously_visible = False
            visible_seconds = 0
            next_submit_visible, probed = (requirement if requirement is not None else 2), False
            session = site.reading_session()
            worker.log('登录恢复会重置资料计时，已从本页重新等待。')
            continue
        try:
            obs = site.checked_resource(task)
            current_session = site.reading_session()
            if current_session != session:
                session = current_session
                visible_seconds, previously_visible = 0, False
                next_submit_visible, probed = (requirement if requirement is not None else 2), False
                samples.clear()
                worker.log('检测到资料页面重新加载，连续观看计时已重新开始。')
            read_errors = 0
        except (browser.ResourceMismatch, browser.Stopped, browser.LoginBlocked):
            raise
        except Exception:
            previously_visible = False
            read_errors += 1
            samples.clear()
            if read_errors >= 3:
                if recoveries >= 2:
                    raise browser.NeedsAttention('资料页面连续读取失败；已保留当前任务和队列，等待你检查。') from None
                recoveries += 1
                worker.log('资料页面心跳失败，重新检查登录并恢复本任务（%d/2）。' % recoveries)
                site = worker.ensure_browser()
                site.navigate(models.ENTRY_URL)
                worker.check_account(site)
                site.open_task(task)
                last = time.monotonic()
                read_errors = 0
                visible_seconds = 0
                next_submit_visible, probed = (requirement if requirement is not None else 2), False
                session = site.reading_session()
            site.wait(1)
            continue
        if obs.visibility == 'hidden':
            if continuous and previously_visible:
                visible_seconds = 0
                next_submit_visible, probed = (requirement if requirement is not None else 2), False
                worker.log('资料页已隐藏，本项要求连续停留；重新可见后从零等待本次连续时长。')
            previously_visible = False
            samples.clear()
            if task.state != '后台等待：切回资料页':
                task.state = '后台等待：切回资料页'
                worker.publish()
            site.wait(1)
            continue
        if previously_visible: visible_seconds += elapsed
        previously_visible = True
        if obs.has_video and obs.duration > 0:
            worker.log('已识别到延迟加载的视频播放器，继续核实视频起始进度。')
            site._resource_preopened = task.uid
            return study_video(worker, task, rate, experimental, preview)
        if task.state != reading_state:
            task.state = reading_state
            worker.publish()
        task.progress = obs.progress
        worker.events.put(('observation', asdict(obs)))
        worker.events.put(('task_progress', (task.uid, obs.progress)))
        samples.append(obs)
        samples = samples[-2:]
        if not preview and models.completion_confirmed(task, samples):
            evidence = site.verify_finished(task, samples)
            if callable(getattr(worker, 'complete_task', None)):
                worker.complete_task(task, evidence)
            else:
                worker.queue.mark_done(task, evidence)
            worker.publish()
            site.navigate(models.ENTRY_URL)
            return
        if preview and visible_seconds >= 10:
            task.state = '试运行已暂停'
            worker.publish()
            worker.log('资料试运行结束；未改变任务完成状态。')
            return
        if requirement is None:
            try: requirement = required_reading_seconds(site.reading_status())
            except browser.Stopped: raise
            except Exception: requirement = None
            if requirement is not None:
                worker.log('页面要求本资料观看/阅读至少%g秒，完成以平台✅为准。' % requirement)
        # The timer only permits using the ordinary completion control. It
        # never supplies completion evidence or advances the queue by itself.
        eligible = ((obs.progress is not None and obs.progress >= 99.5)
                    or (requirement is not None and visible_seconds >= requirement)
                    or (probed and visible_seconds >= next_submit_visible)
                    or (timed_reading and requirement is None and not probed and visible_seconds >= 2 and site.completion_available())
                    or (requirement is None and visible_seconds >= 30 and site.completion_available()))
        if not preview and not obs.completed and eligible and visible_seconds >= next_submit_visible:
            if site.confirm_completion():
                probed = True
                next_submit_visible = visible_seconds + 30
                site.wait(.5)
                feedback = site.completion_feedback()
                if feedback: apply_feedback(feedback)
            else:
                next_submit_visible = visible_seconds + 5
        site.wait(1)
    raise browser.NeedsAttention('本资料等待已达6小时，平台仍未确认✅；保留当前项，请核实页面要求。')


def install(app_namespace=None):
    import models
    import login
    import browser_adapter as browser
    import worker as workers
    from credentials import CredentialError

    models.VERSION = VERSION
    if not getattr(workers.Worker, '_xiaoya_improvements', False):
        Worker, Site, Form = workers.Worker, browser.SiteAdapter, login.LoginForm
        old_ensure, old_handle, old_study = Worker.ensure_browser, Worker.handle, Worker.study
        old_wait, old_wait_login = Site.wait, Site.wait_login
        old_confirm, old_verify = Site.confirm_completion, Site.verify_finished

        def attempt(self, credentials):
            page = self.page
            if not credentials.enabled or not login.trusted_login_url(page.url):
                return 'untrusted'
            notice = visible_unique(page.get_by_role('dialog').filter(has_text='当前页面显示区域较小'))
            if notice is not None:
                dismiss = visible_unique(notice.get_by_role('button', name=re.compile(r'^(知道了|我知道了)$')))
                if dismiss is not None:
                    dismiss.click(timeout=3000)
            tabs = page.get_by_role('tab', name=re.compile(r'^(手机号\/账号登录|账号密码登录|密码登录|账号登录)$'))
            tab = visible_unique(tabs)
            if tab is None:
                tab = visible_unique(page.get_by_text(re.compile(r'^(手机号\/账号登录|账号密码登录|密码登录|账号登录)$'), exact=True))
            if tab is not None and tab.get_attribute('aria-selected') != 'true':
                tab.click(timeout=3000)
            username = visible_unique(page.locator(
                'input[placeholder*="手机号"]:visible, input[placeholder*="账号"]:visible, '
                'input[placeholder*="用户名"]:visible, input[autocomplete="username"]:visible'))
            password = visible_unique(page.locator('input[type="password"]:visible'))
            if username is None or password is None:
                return 'not_ready'
            try:
                if not login.trusted_login_url(page.url): return 'untrusted'
                username.fill(credentials.username, timeout=5000)
                if not login.trusted_login_url(page.url): return 'untrusted'
                password.fill(credentials.password, timeout=5000)
                if self.challenge_visible(): return 'challenge'
                submit = visible_unique(page.get_by_role('button', name=re.compile(r'^登\s*录$')))
                if submit is None: return 'not_ready'
                if not login.trusted_login_url(page.url): return 'untrusted'
                try:
                    submit.click(timeout=5000)
                except Exception:
                    # Dispatch may already have happened. Never submit again
                    # merely because the post-click navigation timed out.
                    return 'submitted'
                return 'submitted'
            except Exception:
                raise RuntimeError('登录表单操作未成功；请查看本实例浏览器，登录资料不会写入日志。') from None

        def wait(self, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                self.checkpoint()
                delay = min(.25, max(0, deadline - time.monotonic()))
                if self.page.is_closed():
                    old_wait(self, delay)
                else:
                    # Pump Playwright events instead of sleeping through SSO
                    # redirects/player events on the owning sync-client thread.
                    self.page.wait_for_timeout(delay * 1000)
            self.checkpoint()

        def wait_login(self, resume=None, seconds=None):
            if resume is None: resume = models.ENTRY_URL
            if seconds is None: seconds = old_wait_login.__defaults__[-1]
            deadline = time.monotonic() + seconds
            submitted = False
            credential_notice = challenge_notice = untrusted_notice = False
            form_ready_at = time.monotonic()
            credentials = None
            self.emit('正在检查登录状态；登录成功后继续当前操作，不重置队列。')
            while time.monotonic() < deadline:
                self.checkpoint()
                if self.page.is_closed():
                    raise browser.NeedsAttention('专用登录页面已关闭；请重新点击一键登录，队列和断点已保留。')
                ready = visible_unique(self.page.locator('[title="点击查看/刷新待完成学习任务"]'))
                resource = visible_unique(self.page.locator('.group-resource-header .header-file'))
                if models.valid_url(self.page.url) and not self.is_login() and (ready is not None or resource is not None):
                    if self.expected_account:
                        if not self.page.locator('.user_info .name').count():
                            self.navigate(models.ENTRY_URL, allow_login=False)
                        verify = getattr(self, 'verify_account', None)
                        if callable(verify):
                            self.expected_account = verify(self.expected_account)
                        elif self.account_key() != self.expected_account:
                            raise browser.LoginBlocked('登录账号与当前队列不一致，请核对本机登录设置。')
                    if resume and resume != self.page.url:
                        self.navigate(resume, allow_login=False)
                    self.emit('登录已就绪，继续原操作。')
                    return
                if login.trusted_login_url(self.page.url):
                    form = Form(self.page)
                    if credentials is None and self.credentials:
                        try:
                            credentials = self.credentials()
                        except CredentialError:
                            raise CredentialError('本机无法读取登录资料；从其他电脑复制的资料不能通用，请重新打开登录设置并保存。') from None
                    if not submitted and credentials and credentials.enabled and credentials.username and credentials.password:
                        result = form.attempt(credentials)
                        if result in ('submitted', 'challenge'):
                            submitted = True
                            self.emit('已提交登录，等待平台返回。' if result == 'submitted' else '已填好账号密码，请在本实例浏览器完成验证并登录。')
                        elif result == 'not_ready' and time.monotonic() - form_ready_at > 25:
                            raise browser.NeedsAttention('登录表单仍未就绪，请在浏览器切换到账号密码登录后重试；没有反复提交密码。')
                    elif not submitted and not credential_notice:
                        credential_notice = True
                        self.emit('尚未保存并启用本实例的自动登录资料。请停止后打开登录设置，或直接在本浏览器手动登录。')
                    if submitted and form.failed():
                        raise browser.LoginBlocked('平台提示账号、密码或登录状态异常，已停止重复提交；请核对登录设置。')
                    if form.challenge_visible() and not challenge_notice:
                        challenge_notice = True
                        self.emit('请在本实例浏览器完成验证码或安全验证；完成后程序会继续。')
                elif self.is_login() and not untrusted_notice:
                    untrusted_notice = True
                    self.emit('正在等待学校登录跳转；只在已核实的学校登录页填写资料。')
                self.wait(.5)
            raise browser.NeedsAttention('等待登录超时；当前队列和任务已保留，可以一键登录后继续。')

        def ensure_browser(self):
            if self.context is not None and self.adapter is not None:
                if self.adapter.page.context is not self.context:
                    raise browser.NeedsAttention('任务页面不属于本实例的专用浏览器，已停止跨窗口操作。')
                if self.adapter.page.is_closed():
                    try:
                        page = self.context.new_page()
                    except Exception:
                        pass  # The original launcher can reopen this profile.
                    else:
                        self.adapter = Site(self.context, page, self.stop_event, self.log, self.credentials.load)
                        self.adapter.expected_account = self.queue.account_key
                        return self.adapter
            return old_ensure(self)

        def handle(self, command, payload):
            recovery_check = getattr(self, 'check_switch_recovery', None)
            if callable(recovery_check):
                recovery_check()
            if command == 'switch_login_read':
                self.handle('switch_account', payload)
                return self.handle('login_read', None)
            if command == 'login_read':
                if callable(getattr(self, 'authorize', None)):
                    self.authorize()
                read_queues = getattr(self, 'read_queues', None)
                if callable(read_queues):
                    return read_queues()
                self.log('步骤1/2：打开本实例浏览器并检查登录。')
                site = self.ensure_browser()
                site.navigate(models.ENTRY_URL)
                site.page.bring_to_front()
                self.check_account(site)
                self.log('步骤2/2：读取自主观看待办，保留原顺序、移除项和已确认完成项。')
                result = self.handle('read', None)
                self.log('队列已就绪：已选中未完成自主观看任务（含视频、PPT、参考书等），核对后点击开始。')
                return result
            if command == 'read':
                result = old_handle(self, command, payload)
                # Earlier releases mixed assignments into the local queue.
                # Keep self-viewing history/order and remove only that stale
                # out-of-scope queue metadata after a successful platform read.
                self.queue.tasks[:] = [t for t in self.queue.tasks
                                       if models.normalized(t.kind) == models.normalized('自主观看')]
                if self.queue.current_id not in {t.uid for t in self.queue.tasks}:
                    self.queue.current_id = ''
                self.publish()
                return result
            if command == 'run':
                ids, rate, experimental, preview = payload
                self._fix_run_total = min(1, len(self.queue.pending(ids))) if preview else len(self.queue.pending(ids))
                self._fix_run_index = 0
            return old_handle(self, command, payload)

        def study(self, task, rate, experimental, preview):
            if callable(getattr(self, 'authorize', None)):
                self.authorize()
            self._fix_run_index = getattr(self, '_fix_run_index', 0) + 1
            self.log('[%d/%d] 准备进入：%s' % (self._fix_run_index, getattr(self, '_fix_run_total', 1), task.title))
            for attempt_no in range(3):
                try:
                    result = study_resource(self, task, rate, experimental, preview, old_study)
                    if not preview and task.state == '待离页复核' and callable(getattr(self, 'review_after_exit', None)):
                        self.review_after_exit([task])
                    return result
                except (browser.Stopped, browser.LoginBlocked, CredentialError, browser.NotVideo, browser.ResourceMismatch):
                    raise
                except Exception as error:
                    from playwright.sync_api import Error as PlaywrightError
                    if (attempt_no == 2 or task.done or task.state != '正在进入'
                            or not isinstance(error, (browser.NeedsAttention, PlaywrightError))):
                        raise
                    reason = str(error) if isinstance(error, browser.NeedsAttention) else type(error).__name__
                    self.log('进入失败：%s；重试当前任务（%d/2），保留进度。' % (reason, attempt_no + 1))
                    site = self.ensure_browser()
                    site.navigate(models.ENTRY_URL)
                    self.check_account(site)
                    site.wait(1)

        def confirm(self):
            result = old_confirm(self)
            if result: self.emit('已通过页面提交完成核验，等待平台确认。')
            return result

        def verify(self, task, samples):
            self.emit('正在复核平台完成状态；复核通过后进入下一项。')
            return old_verify(self, task, samples)

        Form.attempt, Site.wait_login, Site.wait = attempt, wait_login, wait
        Site.confirm_completion, Site.verify_finished = confirm, verify
        Worker.ensure_browser, Worker.handle, Worker.study = ensure_browser, handle, study
        install_resources(models, browser, workers)
        Worker._xiaoya_improvements = True

    if app_namespace is not None:
        app_namespace['VERSION'] = VERSION
        App = app_namespace['App']
        if getattr(App, '_xiaoya_improvements', False): return
        original_button, original_send = App.button, App.send
        original_settings, original_append_log = App.login_settings, App.append_log
        original_init = App.__init__

        def button(self, parent, text, command):
            if text == '1 打开专用浏览器':
                text, command = '1 一键登录并读取队列', lambda: self.send('login_read')
            text = text.replace('未完成视频', '未完成自主观看').replace('所选视频', '所选自主观看').replace('当前视频', '当前资源')
            return original_button(self, parent, text, command)

        def init(self, *args, **kwargs):
            original_init(self, *args, **kwargs)
            def labels(widget):
                try:
                    text = str(widget.cget('text'))
                    if text == '实验倍速（超过2倍）': widget.configure(text='实验倍速（超过4倍）')
                    elif '只自动处理名称明确的视频' in text:
                        widget.configure(text='自动处理“自主观看”：视频、PPT、参考书等。开始时核实已有进度，平台显示✅并复核后才进入下一项。')
                except Exception: pass
                for child in widget.winfo_children(): labels(child)
            labels(self.root)

        def start_selected(self, preview=False, ids=None):
            ids = ids if ids is not None else self.selected()
            if not ids:
                self.status.set('请先选择自主观看任务，或点击“选中未完成自主观看”。')
                return
            try: speed = float(self.rate.get())
            except ValueError:
                self.status.set('请选择有效倍速。')
                return
            if speed > 4 and not self.experimental.get():
                self.status.set('4倍速可直接使用；超过4倍需要勾选实验倍速。')
                return
            if not .5 <= speed <= 8:
                self.status.set('倍速应在0.5至8之间。')
                return
            self.send('run', (ids, speed, self.experimental.get(), preview))

        def send(self, command, payload=None):
            if command == 'switch_login_read' and not self.busy and not self.closing:
                self._fix_select_pending = True
            if command == 'login_read' and not self.busy and not self.closing:
                try:
                    saved = self.worker.credentials.load()
                except CredentialError:
                    saved = None
                if not saved or not saved.enabled or not saved.username or not saved.password:
                    self.status.set('请先填写本实例账号密码，勾选自动登录并保存；保存后继续读取队列。')
                    self._fix_after_settings = True
                    self.login_settings()
                    return
                self._fix_select_pending = True
            return original_send(self, command, payload)

        def settings(self):
            if self.busy:
                self.status.set('请先停止当前任务，再修改本实例登录设置。')
                return
            import tkinter as tk
            from tkinter import ttk
            from credentials import Credentials
            existing = getattr(self, '_login_dialog', None)
            if existing is not None and existing.winfo_exists():
                existing.lift()
                return
            notice = ''
            try: saved = self.worker.credentials.load()
            except CredentialError:
                saved = None
                notice = '原资料无法在本机读取，请重新填写并保存。'
            dialog = tk.Toplevel(self.root)
            from ui_theme import set_icon
            set_icon(dialog)
            self._login_dialog = dialog
            dialog.title('账号实例%d · 登录设置' % self.instance)
            dialog.transient(self.root)
            dialog.resizable(False, False)
            frame = ttk.Frame(dialog, padding=18)
            frame.pack(fill='both', expand=True)
            can_switch = callable(getattr(self.worker, 'switch_account', None))
            ttk.Label(frame, text=('修改密码请保存；更换账号请点“切换账号并登录”。' if can_switch
                                  else '仅保存到本实例；其他账号使用另一个实例。')).grid(row=0, column=0, columnspan=2, sticky='w')
            username = tk.StringVar(value=saved.username if saved else '')
            password = tk.StringVar(value=saved.password if saved else '')
            enabled = tk.BooleanVar(value=saved.enabled if saved else True)
            ttk.Label(frame, text='账号').grid(row=1, column=0, sticky='w', pady=8)
            user_entry = ttk.Entry(frame, textvariable=username, width=38)
            user_entry.grid(row=1, column=1)
            ttk.Label(frame, text='密码').grid(row=2, column=0, sticky='w', pady=8)
            password_entry = ttk.Entry(frame, textvariable=password, show='●', width=38)
            password_entry.grid(row=2, column=1)
            ttk.Checkbutton(frame, text='启用自动登录', variable=enabled).grid(row=3, column=0, columnspan=2, sticky='w')
            message = tk.StringVar(value=notice or ('切换时关闭本实例浏览器，备份原队列和登录状态后登录新账号。其他实例保持独立。'
                                                  if can_switch else '密码按当前Windows用户加密保存；保存后会重新读取校验。'))
            ttk.Label(frame, textvariable=message, wraplength=410).grid(row=4, column=0, columnspan=2, sticky='w', pady=10)
            def cancel():
                self._fix_after_settings = False
                password.set('')
                dialog.destroy()
            def save():
                creds = Credentials(username.get().strip(), password.get(), enabled.get())
                if can_switch and saved and saved.username.strip() != creds.username:
                    message.set('账号已更改，请点击“切换账号并登录”；旧队列和浏览器资料会先备份。')
                    return
                try: save_login_settings(self.worker.credentials, creds)
                except CredentialError as error:
                    message.set(str(error))
                    return
                resume = getattr(self, '_fix_after_settings', False)
                self._fix_after_settings = False
                self.status.set('账号实例%d登录资料已加密保存并校验；该实例队列独立保留。' % self.instance)
                password.set('')
                dialog.destroy()
                if resume and creds.enabled:
                    self.root.after(100, lambda: self.send('login_read'))
            def switch():
                creds = Credentials(username.get().strip(), password.get(), enabled.get())
                if not creds.username or not creds.password:
                    message.set('请填写新账号和密码。')
                    return
                self._fix_after_settings = False
                password.set('')
                dialog.destroy()
                self.send('switch_login_read', creds)
            def clear():
                try: self.worker.credentials.clear()
                except CredentialError as error:
                    message.set(str(error))
                    return
                self.status.set('已清除本实例保存的登录资料；队列和浏览器现有登录状态保留。')
                cancel()
            buttons = ttk.Frame(frame)
            buttons.grid(row=5, column=0, columnspan=2, sticky='e')
            ttk.Button(buttons, text='清除保存资料', command=clear).pack(side='left', padx=5)
            ttk.Button(buttons, text='取消', command=cancel).pack(side='left', padx=5)
            ttk.Button(buttons, text='保存', command=save).pack(side='left', padx=5)
            if can_switch:
                ttk.Button(buttons, text='切换账号并登录', command=switch).pack(side='left', padx=5)
            dialog.protocol('WM_DELETE_WINDOW', cancel)
            dialog.bind('<Return>', lambda event: save())
            dialog.bind('<Escape>', lambda event: cancel())
            dialog.grab_set()
            user_entry.focus_set()
            # Expose only widget references for temporary-data GUI regression
            # checks, never credentials in files or logs.
            self._login_widgets = (user_entry, password_entry, enabled, save, cancel)
            return dialog

        def append_log(self, text):
            result = original_append_log(self, text)
            # Queue/render events precede this final log event in the FIFO.
            # A delayed startup publish must not consume the selection flag.
            if getattr(self, '_fix_select_pending', False) and '队列已就绪：' in text:
                self._fix_select_pending = False
                self.select_pending()
            return result

        App.button, App.send, App.login_settings, App.append_log = button, send, settings, append_log
        App.__init__, App.start_selected = init, start_selected
        App._xiaoya_improvements = True
