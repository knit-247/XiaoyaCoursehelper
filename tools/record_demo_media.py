"""Automated high-DPI demo GIF & screenshot recorder for README and download portal.

Drives the real WebView2 desktop frontend (LocalDesktopServer + DesktopController) in
headless Microsoft Edge with 100% synthetic demo courses, synthetic quiz papers, and an
ephemeral in-memory Ed25519 keypair. Never touches real user data, credentials, or keys.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import Mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from desktop_controller import DesktopController
from desktop_server import LocalDesktopServer
from licensing import LicenseManager, issue_lease
from local_data import LocalDataStore
from models import VERSION
from worker import Worker

DOCS_MEDIA = ROOT / 'docs' / 'media'
SITE_PREVIEWS = ROOT / 'site' / 'previews'
TZ_CN = timezone(timedelta(hours=8))

DEMO_MACHINE = 'XYA-2A9F-4C81-7E3D-9B10-F6A2-5D4E'

CURSOR_SCRIPT = """() => {
  if (document.getElementById('__demo-cursor')) return;
  const style = document.createElement('style');
  style.textContent = `
    #__demo-cursor {
      position: fixed;
      left: -60px;
      top: -60px;
      width: 24px;
      height: 24px;
      margin-left: -12px;
      margin-top: -12px;
      border-radius: 50%;
      border: 2.5px solid #2563EB;
      background: rgba(37, 99, 235, 0.16);
      box-shadow: 0 2px 10px rgba(37, 99, 235, 0.35);
      pointer-events: none;
      z-index: 99999;
      transition: left 160ms ease, top 160ms ease, transform 120ms ease, opacity 160ms ease;
    }
    #__demo-cursor.clicking {
      transform: scale(0.74);
      background: rgba(37, 99, 235, 0.36);
    }
    #__demo-ripple {
      position: fixed;
      left: -60px;
      top: -60px;
      width: 38px;
      height: 38px;
      margin-left: -19px;
      margin-top: -19px;
      border-radius: 50%;
      border: 2px solid rgba(37, 99, 235, 0.72);
      pointer-events: none;
      z-index: 99998;
      opacity: 0;
      transform: scale(0.5);
    }
    #__demo-ripple.pop {
      opacity: 0.9;
      transform: scale(1.15);
    }
  `;
  document.head.appendChild(style);
  const c = document.createElement('div');
  c.id = '__demo-cursor';
  const r = document.createElement('div');
  r.id = '__demo-ripple';
  document.body.appendChild(r);
  document.body.appendChild(c);
  window.__demoMove = (x, y) => {
    c.style.left = x + 'px';
    c.style.top = y + 'px';
    r.style.left = x + 'px';
    r.style.top = y + 'px';
  };
  window.__demoHideCursor = () => {
    c.style.display = 'none';
    c.style.opacity = '0';
    r.classList.remove('pop');
  };
  window.__demoShowCursor = () => {
    c.style.display = 'block';
    c.style.opacity = '1';
  };
  window.__demoClickFx = (down) => {
    c.classList.toggle('clicking', down);
    r.classList.toggle('pop', down);
  };
}"""


def _demo_tasks_initial() -> list[dict]:
    now = datetime.now(TZ_CN)
    return [
        {
            'uid': 'demo-v1',
            'title': '4.2 二叉树遍历与线索化.mp4',
            'course': '数据结构与算法',
            'kind': '自主观看',
            'deadline': '2026-12-28 23:59',
            'progress': 32.0,
            'state': '待处理',
            'playable': True,
            'ambiguous': False,
            'done': False,
            'removed': False,
            'evidence': '',
            'completed_at': '',
            'exit_verified_at': '',
            'review_error': '',
        },
        {
            'uid': 'demo-v2',
            'title': '3.3 TCP 拥塞控制与滑动窗口.mp4',
            'course': '计算机网络',
            'kind': '自主观看',
            'deadline': '2026-12-30 23:59',
            'progress': 15.0,
            'state': '待处理',
            'playable': True,
            'ambiguous': False,
            'done': False,
            'removed': False,
            'evidence': '',
            'completed_at': '',
            'exit_verified_at': '',
            'review_error': '',
        },
        {
            'uid': 'demo-doc1',
            'title': '第5章 敏捷开发与迭代实践.pptx',
            'course': '软件工程导论',
            'kind': '自主观看',
            'deadline': '2027-01-04 23:59',
            'progress': 0.0,
            'state': '待处理',
            'playable': True,
            'ambiguous': False,
            'done': False,
            'removed': False,
            'evidence': '',
            'completed_at': '',
            'exit_verified_at': '',
            'review_error': '',
        },
        {
            'uid': 'demo-v3',
            'title': '2.4 连续型随机变量与正态分布.mp4',
            'course': '概率论与数理统计',
            'kind': '自主观看',
            'deadline': '2027-01-05 23:59',
            'progress': 42.0,
            'state': '待处理',
            'playable': True,
            'ambiguous': False,
            'done': False,
            'removed': False,
            'evidence': '',
            'completed_at': '',
            'exit_verified_at': '',
            'review_error': '',
        },
        {
            'uid': 'demo-hw1',
            'title': '实验报告三：进程调度算法仿真',
            'course': '操作系统原理',
            'kind': '作业',
            'deadline': '2027-01-08 23:59',
            'progress': None,
            'state': '需手动处理',
            'playable': False,
            'ambiguous': False,
            'done': False,
            'removed': False,
            'evidence': '',
            'completed_at': '',
            'exit_verified_at': '',
            'review_error': '',
        },
        {
            'uid': 'demo-done1',
            'title': '4.1 树的基本概念与存储结构.mp4',
            'course': '数据结构与算法',
            'kind': '自主观看',
            'deadline': '2026-12-24 23:59',
            'progress': 100.0,
            'state': '已完成',
            'playable': True,
            'ambiguous': False,
            'done': True,
            'removed': False,
            'evidence': '平台进度 100% · 资源页完成标记确认 · 离页复查通过',
            'completed_at': (now - timedelta(hours=2, minutes=15)).isoformat(timespec='seconds'),
            'exit_verified_at': (now - timedelta(hours=2, minutes=14)).isoformat(timespec='seconds'),
            'review_error': '',
        },
        {
            'uid': 'demo-done2',
            'title': '3.1 传输层多路复用与 UDP 协议.mp4',
            'course': '计算机网络',
            'kind': '自主观看',
            'deadline': '2026-12-25 23:59',
            'progress': 100.0,
            'state': '已完成',
            'playable': True,
            'ambiguous': False,
            'done': True,
            'removed': False,
            'evidence': '平台进度 100% · 资源页完成标记确认 · 离页复查通过',
            'completed_at': (now - timedelta(hours=5, minutes=40)).isoformat(timespec='seconds'),
            'exit_verified_at': (now - timedelta(hours=5, minutes=39)).isoformat(timespec='seconds'),
            'review_error': '',
        },
    ]


def _demo_quiz_tasks() -> list[dict]:
    return [
        {
            'uid': 'quiz-os-3',
            'title': '第三章 进程调度与死锁随堂测验',
            'course': '操作系统原理',
            'kind': '在线测验',
            'deadline': '2026-12-29 23:59',
            'ambiguous': False,
        },
        {
            'uid': 'quiz-net-4',
            'title': '计算机网络 TCP/IP 协议单元练习',
            'course': '计算机网络',
            'kind': '在线测验',
            'deadline': '2027-01-02 23:59',
            'ambiguous': False,
        },
        {
            'uid': 'quiz-db-5',
            'title': '关系数据库范式与 SQL 查询作业',
            'course': '数据库系统概论',
            'kind': '章节作业',
            'deadline': '2027-01-06 23:59',
            'ambiguous': False,
        },
    ]


def _demo_quiz_paper(stage: str = 'read') -> dict:
    """stage: 'read' | 'suggested' | 'filled'"""
    state_map = {
        'read': ('待处理', ''),
        'suggested': ('已生成建议', 'suggested'),
        'filled': ('已填写并回读', 'filled'),
    }
    q_state, has_ans = state_map[stage]
    paper_state = {
        'read': '已读取 4 题 · 等待生成建议',
        'suggested': '已生成 4 题建议 · 待回填核对',
        'filled': '已回填并回读 4/4 题 · 请人工核对后交卷',
    }[stage]
    return {
        'paper_id': 'paper-os-3',
        'title': '第三章 进程调度与死锁随堂测验',
        'state': paper_state,
        'questions': [
            {
                'id': 'q1',
                'ordinal': 1,
                'kind': 'single_choice',
                'stem': '关于时间片轮转（Round-Robin）调度算法，下列说法正确的是？',
                'options': [
                    'A. 时间片越大，系统交互响应速度越快',
                    'B. 时间片过大时会退化为先来先服务（FCFS）算法',
                    'C. 该算法无法支持多道分时系统',
                    'D. 短作业总是严格优先于长作业完成',
                ],
                'blank_count': 0,
                'state': q_state,
                'answer': 'B. 时间片过大时会退化为先来先服务（FCFS）算法' if has_ans else '',
            },
            {
                'id': 'q2',
                'ordinal': 2,
                'kind': 'multiple_choice',
                'stem': '系统发生死锁必须同时满足的四个必要条件包括以下哪些？',
                'options': [
                    'A. 互斥条件',
                    'B. 请求并保持条件',
                    'C. 不可剥夺条件',
                    'D. 循环等待条件',
                ],
                'blank_count': 0,
                'state': q_state,
                'answer': 'A. 互斥条件；B. 请求并保持条件；C. 不可剥夺条件；D. 循环等待条件' if has_ans else '',
            },
            {
                'id': 'q3',
                'ordinal': 3,
                'kind': 'true_false',
                'stem': '在分页存储管理系统中，页表用于建立逻辑页号与物理内存块号之间的映射关系。',
                'options': ['正确', '错误'],
                'blank_count': 0,
                'state': q_state,
                'answer': '正确' if has_ans else '',
            },
            {
                'id': 'q4',
                'ordinal': 4,
                'kind': 'fill_blank',
                'stem': '银行家算法在分配资源前先检查系统是否处于____状态以避免死锁，所有共享资源的分配与回收由____统一协调。',
                'options': [],
                'blank_count': 2,
                'state': q_state,
                'answer': '安全；操作系统' if has_ans else '',
            },
        ],
    }


class DemoController(DesktopController):
    """DesktopController subclass with safe in-memory demo login & DeepSeek summaries."""

    def get_login_settings(self) -> dict:
        return {
            'has_saved': True,
            'username': '13900001208',
            'enabled': True,
            'can_switch': True,
            'notice': '',
        }

    def _build_deepseek_summary(self) -> dict:
        return {
            'configured': True,
            'masked_key': 'sk-d••••9f2a',
            'model': 'deepseek-flash',
            'batch_size': 12,
            'concurrency': 2,
            'timeout': 35,
            'status_text': 'DeepSeek 已配置',
        }

    def get_license_info(self) -> dict:
        info = super().get_license_info()
        info['data_dir'] = r'%LOCALAPPDATA%\XiaoyaCourseHelper\data'
        return info


class GifRecorder:
    def __init__(self, page, *, gif_width: int = 960):
        self.page = page
        self.gif_width = gif_width
        self.frames: list[tuple[Image.Image, int]] = []

    def snap(self, duration_ms: int = 900) -> None:
        raw = self.page.screenshot(type='png')
        img = Image.open(io.BytesIO(raw)).convert('RGB')
        if img.width != self.gif_width:
            h = round(img.height * (self.gif_width / img.width))
            img = img.resize((self.gif_width, h), Image.Resampling.LANCZOS)
        self.frames.append((img, int(duration_ms)))

    def move_and_click(self, selector: str, *, hold_before: int = 240, hold_after: int = 650, click: bool = True) -> None:
        loc = self.page.locator(selector).first
        box = loc.bounding_box()
        if not box:
            raise RuntimeError(f'Selector not visible for demo click: {selector}')
        cx = box['x'] + box['width'] / 2
        cy = box['y'] + box['height'] / 2
        self.page.evaluate('([x, y]) => { window.__demoShowCursor(); window.__demoMove(x, y); }', [cx, cy])
        self.page.wait_for_timeout(190)
        self.snap(hold_before)
        if click:
            self.page.evaluate('() => window.__demoClickFx(true)')
            self.snap(150)
            loc.click()
            self.page.wait_for_timeout(120)
            self.page.evaluate('() => window.__demoClickFx(false)')
            self.page.wait_for_timeout(120)
            self.snap(hold_after)

    def save_gif(self, target: Path) -> dict:
        if not self.frames:
            raise RuntimeError('No frames captured')
        target.parent.mkdir(parents=True, exist_ok=True)
        palettized: list[Image.Image] = []
        durations: list[int] = []
        for img, dur in self.frames:
            p = img.quantize(colors=256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
            palettized.append(p)
            durations.append(dur)
        palettized[0].save(
            target,
            save_all=True,
            append_images=palettized[1:],
            duration=durations,
            loop=0,
            optimize=True,
            disposal=2,
        )
        kb = round(target.stat().st_size / 1024, 1)
        return {'path': str(target), 'frames': len(palettized), 'size_kb': kb}


def _save_png(page, target: Path) -> dict:
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = page.screenshot(type='png')
    img = Image.open(io.BytesIO(raw)).convert('RGB')
    img.save(target, format='PNG', optimize=True)
    return {'path': str(target), 'size': f'{img.width}x{img.height}', 'size_kb': round(target.stat().st_size / 1024, 1)}


def record_all() -> dict:
    DOCS_MEDIA.mkdir(parents=True, exist_ok=True)
    SITE_PREVIEWS.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix='xiaoya-demo-') as tmp:
        root = Path(tmp)
        priv = Ed25519PrivateKey.generate()
        pub_path = root / 'license-public.pem'
        pub_path.write_bytes(
            priv.public_key().public_bytes(
                serialization.Encoding.PEM,
                serialization.PublicFormat.SubjectPublicKeyInfo,
            )
        )
        store = LocalDataStore(root / 'localappdata', machine_provider=lambda: DEMO_MACHINE, public_key_path=pub_path)
        data_dir = store.use_default()

        now_utc = datetime.now(timezone.utc).replace(microsecond=0)
        lease = issue_lease(
            priv,
            machine=DEMO_MACHINE,
            key_id='lic_demo01',
            key_masked='XYAK-7K9P-••••-M4QX',
            plan='学期卡 · 120天',
            note='演示设备',
            max_devices=2,
            bound_devices=1,
            activated_at=(now_utc - timedelta(days=3)).strftime('%Y-%m-%dT%H:%M:%SZ'),
            expires_at=(now_utc + timedelta(days=117)).strftime('%Y-%m-%dT%H:%M:%SZ'),
            lease_until=(now_utc + timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ'),
            server_time=now_utc.strftime('%Y-%m-%dT%H:%M:%SZ'),
        )
        (data_dir / 'authorization.lic').write_text(lease, encoding='utf-8')
        (data_dir / 'authorization.state.json').write_text(
            json.dumps({'allow_self_unbind': True, 'last_refresh_at': now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')}),
            encoding='utf-8',
        )

        def make_worker(d: Path):
            w = Worker(d)
            w.start = Mock()
            return w

        def make_license(program_dir, *, data_dir=None):
            return LicenseManager(
                program_dir,
                pub_path,
                lambda: DEMO_MACHINE,
                data_dir=data_dir,
                license_api_url='https://xiaoya.xyaflow.top/api/license',
            )

        ctrl = DemoController(
            instance=1,
            data_dir=data_dir,
            program_dir=root,
            local_store=store,
            worker_factory=make_worker,
            license_factory=make_license,
            auto_check_updates=False,
            auto_refresh_license=False,
            auto_send_telemetry=False,
            access_mode='open',
        )
        ctrl.update_info = {
            'status': 'up_to_date',
            'current_version': VERSION,
            'latest_version': VERSION,
            'released_at': datetime.now(TZ_CN).strftime('%Y-%m-%d'),
            'installer_name': f'XiaoyaCourseHelper-Setup-v{VERSION}.exe',
            'download_url': f'https://xiaoya.xyaflow.top/downloads/XiaoyaCourseHelper-Setup-v{VERSION}.exe',
            'portal_url': 'https://xiaoya.xyaflow.top/',
            'sha256': 'a4f8c2d9e1b30764f5129c8e3d7041a6b9e2c5f80147d3a9e6b2c8f4105d9a3e',
            'size_mb': 41.2,
            'announcement': '',
            'changelog': [
                '默认开启开源免激活直入模式，安装后有小雅账号即可直接使用',
                '新增多高校 JSON 配置体系，支持 3 分钟 PR 适配更多小雅高校',
                '新增可一键关闭的透明匿名统计与软件内脱敏反馈弹窗',
            ],
            'message': f'当前已是最新版本 v{VERSION}。',
        }
        tasks = _demo_tasks_initial()
        ctrl.process_worker_event('queue', {'tasks': tasks, 'current_id': 'demo-v1'})
        ctrl.process_worker_event('quiz_tasks', _demo_quiz_tasks())
        ctrl.process_worker_event('log', '14:20:01  已安全载入本机 DPAPI 加密凭据（不上传服务器）')
        ctrl.process_worker_event('log', '14:20:05  已同步 4 项自主观看任务与 3 项可完成测验')

        server = LocalDesktopServer(ctrl)
        url = server.start()
        results: dict = {'gifs': [], 'pngs': []}

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel='msedge', headless=True)
                context = browser.new_context(viewport={'width': 1180, 'height': 740}, device_scale_factor=1)
                page = context.new_page()
                page.goto(url, wait_until='networkidle')
                page.wait_for_selector('#stage-workspace:not(.hidden)')
                page.evaluate(CURSOR_SCRIPT)

                # Ensure clean light mode & select playable items for crisp hero screenshot
                page.click('#btn-select-playable')
                page.wait_for_timeout(150)
                page.evaluate('() => window.__demoHideCursor()')
                results['pngs'].append(_save_png(page, DOCS_MEDIA / 'preview-queue-light.png'))
                shutil.copy2(DOCS_MEDIA / 'preview-queue-light.png', SITE_PREVIEWS / 'preview-queue-light.png')

                # Dark mode static preview
                page.click('#btn-theme-toggle')
                page.wait_for_timeout(200)
                results['pngs'].append(_save_png(page, DOCS_MEDIA / 'preview-queue-dark.png'))
                shutil.copy2(DOCS_MEDIA / 'preview-queue-dark.png', SITE_PREVIEWS / 'preview-queue-dark.png')
                # Switch back to light for GIF 1
                page.click('#btn-theme-toggle')
                page.wait_for_timeout(200)

                # ==========================================================
                # GIF 1: Learning Queue 4x playback -> verified archive -> Dark Theme
                # ==========================================================
                rec1 = GifRecorder(page, gif_width=960)
                rec1.snap(1200)

                # Click "开始所选自主观看" (simulated smooth 4x progression via real SSE events)
                rec1.move_and_click('#btn-start-selected', hold_before=280, hold_after=200, click=False)
                page.evaluate('() => window.__demoClickFx(true)')
                rec1.snap(160)
                page.evaluate('() => window.__demoClickFx(false)')
                ctrl.process_worker_event('busy', True)
                tasks[0]['state'] = '正在播放'
                ctrl.process_worker_event('queue', {'tasks': tasks, 'current_id': 'demo-v1'})

                for pct, note in [
                    (52.0, '14:20:14  4.2 二叉树遍历与线索化.mp4 · 平台已观看 52% · 实际 4×'),
                    (78.0, '14:20:26  4.2 二叉树遍历与线索化.mp4 · 平台已观看 78% · 实际 4×'),
                    (100.0, '14:20:38  平台进度 100%，连续捕获资源页完成标记 ✅，返回待办离页复查…'),
                ]:
                    tasks[0]['progress'] = pct
                    ctrl.process_worker_event('task_progress', ('demo-v1', pct))
                    ctrl.process_worker_event('observation', {'title': tasks[0]['title'], 'progress': pct, 'rate': 4.0})
                    ctrl.process_worker_event('log', note)
                    page.wait_for_timeout(120)
                    rec1.snap(520)

                # Archive item 1 as verified completed!
                now_done = datetime.now(TZ_CN).isoformat(timespec='seconds')
                tasks[0]['done'] = True
                tasks[0]['state'] = '已完成'
                tasks[0]['evidence'] = '平台进度 100% · 资源页完成标记确认 · 离页复查通过'
                tasks[0]['completed_at'] = now_done
                tasks[0]['exit_verified_at'] = now_done
                ctrl.process_worker_event('busy', False)
                ctrl.process_worker_event('queue', {'tasks': tasks, 'current_id': 'demo-v2'})
                ctrl.process_worker_event('log', '14:20:42  离页复查通过：已归档「4.2 二叉树遍历与线索化.mp4」')
                page.wait_for_timeout(150)
                rec1.snap(950)

                # Click "已完成" tab to showcase exit-verified records
                rec1.move_and_click('button.nav-link[data-page="history"]', hold_before=260, hold_after=1500)

                # Return to "学习队列" & toggle Obsidian Dark theme
                rec1.move_and_click('button.nav-link[data-page="pending"]', hold_before=240, hold_after=450)
                rec1.move_and_click('#btn-theme-toggle', hold_before=260, hold_after=1700)
                results['gifs'].append(rec1.save_gif(DOCS_MEDIA / 'demo-queue-and-theme.gif'))

                # Switch back to light mode for GIF 2
                page.click('#btn-theme-toggle')
                page.wait_for_timeout(180)
                page.evaluate('() => window.__demoHideCursor()')

                # ==========================================================
                # GIF 2: AI Quiz Studio (Split-Pane Review + DeepSeek Fill + Read-back)
                # ==========================================================
                rec2 = GifRecorder(page, gif_width=960)
                rec2.move_and_click('button.nav-link[data-page="quiz"]', hold_before=220, hold_after=1100)

                # Click "打开所选" -> load paper in split-pane view
                rec2.move_and_click('#btn-quiz-open', hold_before=260, hold_after=180, click=False)
                page.evaluate('() => window.__demoClickFx(true)')
                rec2.snap(150)
                page.evaluate('() => window.__demoClickFx(false)')
                ctrl.process_worker_event('quiz', _demo_quiz_paper('read'))
                page.wait_for_timeout(160)
                rec2.snap(1100)

                # Click "快速答题（生成并填写）" -> show suggested -> filled & read-back
                rec2.move_and_click('#btn-quiz-fast', hold_before=280, hold_after=180, click=False)
                page.evaluate('() => window.__demoClickFx(true)')
                rec2.snap(150)
                page.evaluate('() => window.__demoClickFx(false)')
                ctrl.process_worker_event('busy', True)
                ctrl.process_worker_event('log', '14:21:03  已向 DeepSeek 发送 4 题脱敏题面（不含账号与 Cookie）…')
                page.wait_for_timeout(120)
                rec2.snap(480)

                ctrl.process_worker_event('quiz', _demo_quiz_paper('suggested'))
                ctrl.process_worker_event('log', '14:21:05  已收到 DeepSeek 结构化建议，正在逐题回填并回读核对…')
                page.wait_for_timeout(120)
                rec2.snap(650)

                ctrl.process_worker_event('quiz', _demo_quiz_paper('filled'))
                ctrl.process_worker_event('busy', False)
                ctrl.process_worker_event('log', '14:21:08  4/4 题已填写并回读确认；不自动交卷，请人工检查后提交')
                page.wait_for_timeout(140)
                rec2.snap(1300)

                # Capture crisp static AI Quiz Studio preview PNG here!
                page.evaluate('() => window.__demoHideCursor()')
                page.wait_for_timeout(80)
                results['pngs'].append(_save_png(page, DOCS_MEDIA / 'preview-quiz-studio.png'))
                shutil.copy2(DOCS_MEDIA / 'preview-quiz-studio.png', SITE_PREVIEWS / 'preview-quiz-studio.png')

                # Click Question 2 (multiple choice) and Question 4 (multi-blank fill-in)
                rec2.move_and_click('.q-nav-item[data-qid="q2"]', hold_before=240, hold_after=1350)
                rec2.move_and_click('.q-nav-item[data-qid="q4"]', hold_before=240, hold_after=1500)
                results['gifs'].append(rec2.save_gif(DOCS_MEDIA / 'demo-ai-quiz.gif'))

                # ==========================================================
                # GIF 3: Privacy Trust Modal + Feedback & Telemetry + Update Check
                # ==========================================================
                page.click('button.nav-link[data-page="pending"]')
                page.wait_for_timeout(150)
                page.evaluate('() => window.__demoHideCursor()')
                rec3 = GifRecorder(page, gif_width=960)
                rec3.snap(700)

                # 1) Open Trust & Privacy modal
                rec3.move_and_click('#btn-open-trust', hold_before=240, hold_after=1700)
                page.keyboard.press('Escape')
                page.wait_for_timeout(140)

                # 2) Open Feedback & Opt-out Anonymous Telemetry modal
                rec3.move_and_click('#btn-feedback-modal', hold_before=240, hold_after=2000)
                page.keyboard.press('Escape')
                page.wait_for_timeout(140)

                # 3) Open Update Check modal (with version & SHA-256)
                rec3.move_and_click('#btn-update-modal', hold_before=240, hold_after=1800)
                results['gifs'].append(rec3.save_gif(DOCS_MEDIA / 'demo-security-and-license.gif'))

                browser.close()
        finally:
            ctrl.shutdown()
            server.stop()

    return results


if __name__ == '__main__':
    report = record_all()
    print(json.dumps(report, ensure_ascii=False, indent=2))
